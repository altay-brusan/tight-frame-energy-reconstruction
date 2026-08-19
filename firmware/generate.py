#!/usr/bin/env python3
"""
generate.py -- build one self-contained, marker-pulse firmware folder per device.

Artifact component: code/firmware/.

WHAT THIS SOLVES.  Two things are wanted at once and they pull against each
other.  A reader wants to pick up ONE folder, open it, and flash ONE board
without reading a build matrix.  The experiment wants exactly ONE copy of every
encoder, because on 14 Aug 2026 two builds of the same chip drifted apart in
source and voided a published FPU comparison (see the SINK comment in
shared/encoder-energy/codecs.c).

The resolution is that the per-device folders are DERIVED, never authored.
This script copies the shared source, removes the `-D FIXED_PHASE` / `-D
FIXED_ARM` branches so that only the marker-pulse path survives, and writes a
per-device platformio.ini.  Nothing under a device folder's src/ is hand-edited.

    py generate.py            regenerate every device folder
    py generate.py --check    exit 1 if any generated file has drifted
    py generate.py --list     print the device table and exit

--check is the guard.  Run it before believing any comparison across two of
these folders.  If it fails, the fix is to edit the SHARED source under
shared/encoder-energy/ or shared/ackwait-energy/ and regenerate --
never to patch a generated copy.

WHAT IS NOT GENERATED.  ackwait-wb55-802154/ is hand-authored: the 802.15.4 leg
has no shared source to derive from because it has never been measured.  This
script leaves that folder alone.  Every README.md is hand-written too.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent          # firmware/
DEVICE_DIR = ROOT / "devices"                   # where the per-board folders go
ENC_FW = ROOT / "shared" / "encoder-energy"
ACK_FW = ROOT / "shared" / "ackwait-energy"
CUBE = ROOT / "shared" / "cubeide"

# Folders this script does not own.  Hand-authored, left untouched.
HAND_AUTHORED = {"ackwait-wb55-802154"}


# --------------------------------------------------------------------------
# Preprocessor surgery
# --------------------------------------------------------------------------
# Only the named symbols are treated as undefined.  Every other directive --
# ESP32/ESP8266, STM32F1xx/STM32WBxx, __has_include, the include guards -- is
# passed through untouched, because those select the platform and the generated
# copy must stay a faithful excerpt in every respect but the stripped mode.

_IFDEF = re.compile(r"^\s*#\s*ifdef\s+(\w+)\s*$")
_IFDEFINED = re.compile(r"^\s*#\s*if\s+defined\s*\(\s*(\w+)\s*\)\s*$")
_ANY_IF = re.compile(r"^\s*#\s*if")
_ELSE = re.compile(r"^\s*#\s*else\b")
_ELIF = re.compile(r"^\s*#\s*elif\b")
_ENDIF = re.compile(r"^\s*#\s*endif\b")


def _opened_symbol(line):
    for rx in (_IFDEF, _IFDEFINED):
        m = rx.match(line)
        if m:
            return m.group(1)
    return None


def strip_undefined(text, symbols, where):
    """Delete the true-branch of every `#ifdef SYM` for SYM in `symbols`,
    keeping the `#else` branch when there is one.  Nesting-aware."""
    lines = text.split("\n")
    out = []
    i, n = 0, len(lines)

    while i < n:
        sym = _opened_symbol(lines[i])
        if sym is None or sym not in symbols:
            out.append(lines[i])
            i += 1
            continue

        # Scan for this block's own #else / #endif, skipping nested blocks.
        depth, j = 0, i + 1
        else_at = end_at = None
        while j < n:
            ln = lines[j]
            if _ANY_IF.match(ln):
                depth += 1
            elif _ENDIF.match(ln):
                if depth == 0:
                    end_at = j
                    break
                depth -= 1
            elif depth == 0 and _ELIF.match(ln):
                raise SystemExit(
                    "%s: #elif inside `#ifdef %s` at line %d. This stripper does "
                    "not handle #elif; simplify the shared source." % (where, sym, j + 1)
                )
            elif depth == 0 and _ELSE.match(ln):
                else_at = j
            j += 1
        if end_at is None:
            raise SystemExit("%s: unterminated `#ifdef %s` at line %d" % (where, sym, i + 1))

        if else_at is not None:
            kept = "\n".join(lines[else_at + 1 : end_at])
            out.extend(strip_undefined(kept, symbols, where).split("\n"))

        i = end_at + 1
        # Collapse the blank-line pair the excision leaves behind.
        while i < n and not lines[i].strip() and out and not out[-1].strip():
            i += 1

    return "\n".join(out)


def substitute(text, subs, where):
    """Apply declared rewrites.  Each must match exactly once.

    Matching exactly once is the point: if the shared source is reworded, the
    rewrite stops matching and this script fails loudly rather than emitting a
    per-device copy whose header describes an arrangement that no longer holds.
    """
    for old, new in subs:
        hits = text.count(old)
        if hits != 1:
            head = old.strip().split("\n")[0][:70]
            raise SystemExit(
                "%s: expected 1 occurrence of %r, found %d.\n"
                "The shared source changed. Update SUBSTITUTIONS in generate.py."
                % (where, head, hits)
            )
        text = text.replace(old, new)
    return text


def banner(dev, shared_rel):
    return (
        "/* GENERATED FILE -- DO NOT EDIT.\n"
        " * Copy of %s,\n"
        " * with the fixed-phase / fixed-arm branches removed so that only the\n"
        " * marker-pulse path remains.\n"
        " * Device: %s\n"
        " * Regenerate: py code/firmware/generate.py\n"
        " * Verify:     py code/firmware/generate.py --check\n"
        " */\n" % (shared_rel, dev["title"])
    )


# --------------------------------------------------------------------------
# Declared rewrites, per shared source
# --------------------------------------------------------------------------

ENC_OLD_ONESOURCE = """ * Artifact component: code/firmware/shared/encoder-energy/.
 *
 * ONE SOURCE, THREE TARGETS.  This file, codecs.c and frame_table.c are
 * compiled UNCHANGED into all three builds of the experiment:
 *     wb55            NUCLEO-WB55RG, Cortex-M4F, hardware float   (A1)
 *     wb55_softfloat  NUCLEO-WB55RG, same silicon, software float (A2)
 *     bluepill        Blue Pill F103, Cortex-M3, no FPU exists    (A3)
 * The per-device folders under results/encoder-energy/devices/ hold the wiring,
 * the procedure and the measured numbers, and nothing else.  They hold NO code,
 * and must not: A1 and A2 are only comparable if the source is byte-identical,
 * and a published round was already voided by two builds drifting apart.
"""

ENC_OLD_INVOKE = """ * Invoke:  pio run -e <wb55|wb55_softfloat|bluepill> -t upload -t monitor
 *          from code/firmware/shared/encoder-energy/.  See ./platformio.ini.
"""

ACK_OLD_ONESOURCE = """ * Artifact component: code/firmware/shared/ackwait-energy/.
 *
 * ONE SOURCE, TWO TARGETS.  This file is compiled unchanged for both WiFi
 * boards; the only thing that varies is what the platform makes available, and
 * every such difference is bracketed by #if and justified in a comment where it
 * appears.  results/ackwait-energy/devices/{esp8266,esp32}/ hold the wiring, the
 * procedure and the measured results — no firmware.  As in Experiment 1, a
 * per-device copy of the source would make the two legs incomparable.
"""

ACK_OLD_INVOKE = """ * Invoke:  pio run -e esp8266 -t upload -t monitor   (from this directory)
 *          pio run -e esp32   -t upload -t monitor
"""

ACK_OLD_LED = """/* ---- status LED, per platform -------------------------------------------
 * Used by FIXED_ARM mode to report which arm is running and whether the node
 * associated, because the measurement is taken with USB unplugged and there is
 * no serial to report on.
 *
"""

ACK_NEW_LED = """/* ---- status LED, per platform -------------------------------------------
 * Unused in this build.  The marker-pulse path announces every arm on the
 * marker GPIO, which a scope reads with USB unplugged, so no LED code is
 * needed to tell the arms apart.  The definitions are kept so that this file
 * stays a mechanical excerpt of the shared source, and because the pin-and-
 * polarity trap described below is worth carrying to anyone who adds one.
 *
"""


def derived_header(dev, shared, mode_flag, others):
    return (
        " * Artifact component: code/firmware/devices/%s/src/ (GENERATED).\n"
        " *\n"
        " * ONE SOURCE, MANY TARGETS.  This file is a mechanical copy of\n"
        " * %s, with the `-D %s` branches removed so that\n"
        " * only the marker-pulse path survives.  It is produced by\n"
        " * code/firmware/generate.py and must not be hand-edited: edit\n"
        " * the shared source and regenerate.  `generate.py --check` fails if this\n"
        " * copy has drifted, which is what keeps it comparable with %s.\n"
        " * A published measurement round was already voided, on 14 Aug 2026, by two\n"
        " * builds drifting apart in source.\n" % (dev["id"], shared, mode_flag, others)
    )


# --------------------------------------------------------------------------
# The device table
# --------------------------------------------------------------------------

DEVICES = [
    {
        "id": "encoder-wb55-cortex-m4f-hardfloat",
        "title": "NUCLEO-WB55RG, Cortex-M4F, hardware float (build A1)",
        "exp": "encoder",
        "board": "nucleo_wb55rg_p",
        "platform": "ststm32",
        "extra_ini": "upload_flags = -c;adapter serial 066DFF485648756687033119\n",
        "build_flags": "-O2",
        "build_unflags": None,
        "others": "the soft-float and Cortex-M3 builds",
    },
    {
        "id": "encoder-wb55-cortex-m4f-softfloat",
        "title": "NUCLEO-WB55RG, same silicon, software float (build A2)",
        "exp": "encoder",
        "board": "nucleo_wb55rg_p",
        "platform": "ststm32",
        "extra_ini": "upload_flags = -c;adapter serial 066DFF485648756687033119\n",
        "build_flags": "-O2 -mfloat-abi=soft",
        "build_unflags": "-mfloat-abi=hard -mfpu=fpv4-sp-d16",
        "others": "the hard-float and Cortex-M3 builds",
    },
    {
        "id": "encoder-bluepill-cortex-m3",
        "title": "Blue Pill STM32F103C8, Cortex-M3, no FPU (build A3)",
        "exp": "encoder",
        "board": "bluepill_f103c8",
        "platform": "ststm32",
        "extra_ini": (
            "upload_protocol = stlink\n"
            "; Two ST-Links are attached here (Nucleo + F407 Discovery); pinning the\n"
            "; Discovery's serial stops a Blue Pill upload landing on the WB55.\n"
            "upload_flags = -c;adapter serial 37FF6F06504E343415451643\n"
        ),
        "build_flags": "-O2 -D PIO_FRAMEWORK_ARDUINO_ENABLE_CDC -D USBCON",
        "build_unflags": None,
        "others": "the two WB55 builds",
    },
    {
        "id": "ackwait-nodemcu-esp8266",
        "title": "NodeMCU ESP8266, Wi-Fi acknowledgement wait",
        "exp": "ackwait",
        "board": "nodemcuv2",
        "platform": "espressif8266",
        "extra_ini": "",
        "build_flags": "-Wall",
        "build_unflags": None,
        "others": "the ESP32 leg",
    },
    {
        "id": "ackwait-esp32-devkit",
        "title": "ESP32-D0WD-V3 devkit, Wi-Fi acknowledgement wait",
        "exp": "ackwait",
        "board": "esp32dev",
        "platform": "espressif32",
        "extra_ini": "",
        "build_flags": "-Wall",
        "build_unflags": None,
        "others": "the ESP8266 leg",
    },
    {
        "id": "encoder-wb55-cubeide",
        "title": "NUCLEO-WB55RG via STM32CubeIDE, float ABI switched in project settings",
        "exp": "cubeide",
        "board": None,
        "platform": None,
        "extra_ini": "",
        "build_flags": None,
        "build_unflags": None,
        "others": "the PlatformIO builds",
    },
]


def render_ini(dev):
    shared_dir = (
        "../../shared/encoder-energy/"
        if dev["exp"] == "encoder"
        else "../../shared/ackwait-energy/"
    )
    lines = [
        "; ============================================================================",
        "; %s" % dev["title"],
        ";",
        "; GENERATED by ../generate.py -- do not edit.  This folder is one device's",
        "; standalone build of the marker-pulse firmware; everything under src/ is a",
        "; derived copy of %s" % shared_dir,
        ";",
        "; Invoke, from THIS directory:",
        ";   pio run                          compile",
        ";   pio run -t upload                flash",
        ";   pio run -t upload -t monitor     flash, then watch the serial output",
        ";",
        "; Read README.md in this directory for the wiring and the procedure.",
        "; ============================================================================",
        "",
        "[platformio]",
        "src_dir = src",
        "",
        "[env:%s]" % dev["id"].replace("-", "_"),
        "platform = %s" % dev["platform"],
        "board = %s" % dev["board"],
        "framework = arduino",
        "monitor_speed = 115200",
        "build_flags = %s" % dev["build_flags"],
    ]
    if dev["build_unflags"]:
        lines.append("build_unflags = %s" % dev["build_unflags"])
    ini = "\n".join(lines) + "\n"
    if dev["extra_ini"]:
        ini += dev["extra_ini"]
    return ini


def build_files(dev):
    """Return {relative path: content} for one device folder."""
    files = {}

    if dev["exp"] == "encoder":
        shared = "code/firmware/shared/encoder-energy/main.cpp"
        src = (ENC_FW / "main.cpp").read_text(encoding="utf-8")
        src = substitute(
            src,
            [
                (ENC_OLD_ONESOURCE, derived_header(dev, shared, "FIXED_PHASE", dev["others"])),
                (
                    ENC_OLD_INVOKE,
                    " * Invoke:  pio run -t upload -t monitor   from this directory.\n"
                    " *          See ./platformio.ini and ./README.md.\n",
                ),
            ],
            "%s/src/main.cpp" % dev["id"],
        )
        src = strip_undefined(src, {"FIXED_PHASE"}, "%s/src/main.cpp" % dev["id"])
        files["src/main.cpp"] = banner(dev, shared) + src
        for name in ("codecs.c", "codecs.h", "frame_table.c", "frame_table.h"):
            body = (ENC_FW / name).read_text(encoding="utf-8")
            files["src/" + name] = banner(dev, "code/firmware/shared/encoder-energy/" + name) + body
        files["platformio.ini"] = render_ini(dev)

    elif dev["exp"] == "ackwait":
        shared = "code/firmware/shared/ackwait-energy/main.cpp"
        src = (ACK_FW / "main.cpp").read_text(encoding="utf-8")
        src = substitute(
            src,
            [
                (ACK_OLD_ONESOURCE, derived_header(dev, shared, "FIXED_ARM", dev["others"])),
                (
                    ACK_OLD_INVOKE,
                    " * Invoke:  pio run -t upload -t monitor   from this directory.\n"
                    " *          See ./platformio.ini and ./README.md.\n",
                ),
                (ACK_OLD_LED, ACK_NEW_LED),
            ],
            "%s/src/main.cpp" % dev["id"],
        )
        src = strip_undefined(src, {"FIXED_ARM"}, "%s/src/main.cpp" % dev["id"])
        files["src/main.cpp"] = banner(dev, shared) + src
        files["src/wifi_credentials.h.example"] = (
            ACK_FW / "wifi_credentials.h.example"
        ).read_text(encoding="utf-8")
        files["platformio.ini"] = render_ini(dev)

    elif dev["exp"] == "cubeide":
        # No PlatformIO here: the whole point of this route is that the float
        # ABI is switched in CubeIDE project settings.  The six files CubeIDE
        # wants are gathered so the operator copies them from ONE place.
        for name in ("bench_core.c", "bench_core.h"):
            body = (CUBE / name).read_text(encoding="utf-8")
            files["src/" + name] = banner(dev, "code/firmware/shared/cubeide/" + name) + body
        for name in ("codecs.c", "codecs.h", "frame_table.c", "frame_table.h"):
            body = (ENC_FW / name).read_text(encoding="utf-8")
            files["src/" + name] = banner(dev, "code/firmware/shared/encoder-energy/" + name) + body

    else:
        raise SystemExit("unknown experiment kind %r" % dev["exp"])

    return files


def main():
    ap = argparse.ArgumentParser(description="regenerate the per-device firmware folders")
    ap.add_argument("--check", action="store_true", help="verify, write nothing")
    ap.add_argument("--list", action="store_true", help="print the device table")
    args = ap.parse_args()

    if args.list:
        for d in DEVICES:
            print("%-38s %s" % (d["id"], d["title"]))
        for d in sorted(HAND_AUTHORED):
            print("%-38s (hand-authored, not generated)" % d)
        return 0

    drift = []
    written = 0
    for dev in DEVICES:
        out = DEVICE_DIR / dev["id"]
        for rel, content in build_files(dev).items():
            path = out / rel
            if args.check:
                if not path.exists():
                    drift.append("missing: %s/%s" % (dev["id"], rel))
                elif path.read_text(encoding="utf-8") != content:
                    drift.append("drifted: %s/%s" % (dev["id"], rel))
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                with open(path, "w", encoding="utf-8", newline="\n") as fh:
                    fh.write(content)
                written += 1

    if args.check:
        if drift:
            print("FAIL -- generated firmware is not what the shared source produces:")
            for d in drift:
                print("  " + d)
            print("\nFix the SHARED source, then re-run `py generate.py`.")
            return 1
        print("OK -- %d device folders match the shared source." % len(DEVICES))
        return 0

    print("wrote %d files across %d device folders" % (written, len(DEVICES)))
    print("READMEs are hand-written and were not touched.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
