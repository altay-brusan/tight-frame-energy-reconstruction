#!/usr/bin/env python3
"""
test_c_vs_numpy.py -- validate the C codec against the numpy reference.

This is the test that makes the firmware trustworthy.  It builds impl/c/, runs
`test_frame_codec --dump`, and compares EVERY output against a numpy recomputation from
the same frame_table.npz:

  1. float32 encode              y = A x           vs numpy float64, relative <= 1e-5
  2. float32 encode, bit-level   vs a numpy model of the C loop's float32 sequential
                                 accumulation -- expected to agree to the last bit
  3. CMSIS-path encode           identical to the plain path when CMSIS is absent
  4. int16 (q15) encode          EXACT integer agreement (both are integer arithmetic,
                                 so "close" is not good enough; any mismatch is a bug)
  5. coefficient quantizer scale exact float32 equality
  6. packet bytes                BYTE-FOR-BYTE, float32 and int16 wire formats
  7. least-squares decode        C normal-equations solver vs numpy SVD pseudo-inverse,
                                 on an erasure pattern with 5 of 8 packets

Point 6 is the one that catches the errors that matter in practice: header field order,
endianness, the coefficient-to-packet map, and the rounding rule of the quantizer.  A
codec that is numerically right and byte-wrong still does not interoperate.
"""

from __future__ import annotations

import os
import subprocess
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
HOST = os.path.dirname(HERE)
CDIR = os.path.abspath(os.path.join(HOST, "..", "c"))
sys.path.insert(0, HOST)

from framecodec import Frame                                    # noqa: E402
from wire import (Dtype, HDR_BYTES, MapMode, Scheme, build_packet,  # noqa: E402
                  quantize_coeffs)

TOL_REL = 1e-5          # the bar set in the brief


# ---------------------------------------------------------------- stimulus -----
def lcg_signal(seed: int, n: int) -> np.ndarray:
    """Bit-exact reproduction of lcg_seed/lcg_next in c/test_frame_codec.c.

    state = state * 1664525 + 1013904223  (mod 2^32);  value = (state >> 8)/2^23 - 1,
    computed in double then rounded to float32, exactly as the C does.
    """
    s = np.uint32(seed)
    out = np.empty(n, dtype=np.float32)
    for i in range(n):
        s = np.uint32((np.uint64(s) * np.uint64(1664525) + np.uint64(1013904223))
                      & np.uint64(0xFFFFFFFF))
        out[i] = np.float32(float(int(s) >> 8) / 8388608.0 - 1.0)
    return out


# ------------------------------------------------------------------- build -----
def build_and_dump(n_signals: int = 4):
    # This stage needs `make` and a host `gcc` on PATH.  Neither is installed on
    # every machine (they are not on the Windows box these measurements were
    # taken on), so say so plainly rather than dying in CreateProcess with a
    # bare WinError 2 that reads like a broken path.  Every other stage of
    # run_all.py is independent of this one.
    try:
        r = subprocess.run(["make", "test_frame_codec"], cwd=CDIR,
                           capture_output=True, text=True)
    except FileNotFoundError:
        print("`make` is not on PATH, so the C codec cannot be built and the "
              "C-vs-numpy byte comparison cannot run.")
        print("Install make + a host gcc (MSYS2/MinGW or WSL on Windows) and "
              "re-run.  The C sources are in " + CDIR)
        # Exit 77: the autotools convention for "skipped, not failed".
        # tests/run_all.py maps this to SKIP so a missing toolchain does not
        # masquerade as a codec that failed its own byte-for-byte check.
        raise SystemExit(77)
    if r.returncode != 0:
        print(r.stdout)
        print(r.stderr, file=sys.stderr)
        raise SystemExit("C build FAILED")
    warn = [l for l in (r.stderr or "").splitlines()
            if "warning:" in l or "error:" in l]
    if warn:
        print("  C build emitted warnings (the Makefile uses -Wall -Wextra -Wpedantic "
              "-Wconversion):")
        for l in warn[:20]:
            print("    " + l)
    r = subprocess.run([os.path.join(CDIR, "test_frame_codec"), "--dump",
                        str(n_signals)], capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit("C dump FAILED:\n" + r.stderr)
    return r.stdout, bool(warn)


def parse_dump(text: str):
    meta, sigs, cur = {}, [], None
    for line in text.splitlines():
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        tag = parts[0]
        if tag in ("M", "N", "P", "MAP", "Q15ONE", "HDR"):
            meta[tag] = int(parts[1])
        elif tag == "SIG":
            cur = {"id": int(parts[1]), "PKT32": {}, "PKT16": {}}
            sigs.append(cur)
        elif tag in ("X", "Y", "YCMSIS", "DROP3"):
            vals = parts[1:]
            if tag == "DROP3":
                cur["DROP3_rc"] = int(vals[0])
                vals = vals[1:]
            cur[tag] = np.array([float(v) for v in vals], dtype=np.float32)
        elif tag == "XQ":
            cur[tag] = np.array([int(v) for v in parts[1:]], dtype=np.int64)
        elif tag == "YQ15":
            cur["q15_shift"] = int(parts[1])
            cur["q15_nsat"] = int(parts[2])
            cur["YQ15"] = np.array([int(v) for v in parts[3:]], dtype=np.int64)
        elif tag == "QSCALE16":
            cur["q_scale16"] = np.float32(float(parts[1]))
            cur["q_scale16_nsat"] = int(parts[2])
        elif tag in ("PKT32", "PKT16"):
            j, nb = int(parts[1]), int(parts[2])
            cur[tag][j] = bytes(int(h, 16) for h in parts[3:])
            assert len(cur[tag][j]) == nb, f"{tag} {j}: length disagrees with the count"
    return meta, sigs


# -------------------------------------------------------------------- test -----
def main():
    print("=" * 78)
    print("C  vs  numpy   (impl/c/frame_codec.c  vs  impl/host/framecodec.py)")
    print("=" * 78)
    text, had_warnings = build_and_dump(4)
    meta, sigs = parse_dump(text)
    fr = Frame.load()

    fails = []

    def check(name, cond, detail=""):
        print(f"  {'PASS' if cond else 'FAIL'}  {name}{('  ' + detail) if detail else ''}")
        if not cond:
            fails.append(name)

    check("geometry agrees (m, n, P, header size, q15 scale)",
          meta["M"] == fr.m and meta["N"] == fr.n and meta["P"] == fr.P
          and meta["HDR"] == HDR_BYTES and meta["Q15ONE"] == fr.q15_one,
          f"m={meta['M']} n={meta['N']} P={meta['P']} hdr={meta['HDR']} "
          f"q15one={meta['Q15ONE']}")
    check("packet map mode agrees", meta["MAP"] == int(fr.map_mode))

    worst_enc = worst_seq = worst_dec = 0.0
    q15_mismatch = pkt32_mismatch = pkt16_mismatch = 0
    stim_mismatch = 0

    for s in sigs:
        x_ref = lcg_signal(1000 + s["id"], fr.n)
        if not np.array_equal(x_ref, s["X"]):
            stim_mismatch += 1

        # 1 -- float encode vs the float64 reference
        y_ref = fr.encode(s["X"])
        scale = max(float(np.abs(y_ref).max()), 1e-30)
        worst_enc = max(worst_enc, float(np.abs(s["Y"] - y_ref).max()) / scale)

        # 2 -- float encode vs a bit-level model of the C loop
        y_seq = fr.encode_f32_sequential(s["X"])
        worst_seq = max(worst_seq, float(np.abs(s["Y"] - y_seq).max()) / scale)

        # 3 -- CMSIS path
        if not np.array_equal(s["Y"], s["YCMSIS"]):
            fails.append("cmsis path differs from the plain path")

        # 4 -- q15 encode, exact integers
        yq_ref, _ = fr.encode_q15(s["XQ"], out_shift=s["q15_shift"])
        q15_mismatch += int(np.count_nonzero(yq_ref.astype(np.int64) - s["YQ15"]))

        # From here on, feed the PYTHON serializer the C's OWN coefficient vector.
        # Comparing packets built from a float64-computed y against packets built from
        # the MCU's float32 y would fail on 1-ulp encoder differences and tell us nothing
        # about the serializer.  The encoder was already checked, twice, above; these
        # checks isolate the quantizer, the packet map, the header layout and the byte
        # order.  This distinction is the difference between a test that localises a bug
        # and a test that merely goes red.
        y_c = s["Y"]

        # 5 -- coefficient quantizer scale
        _, qs_ref, _ = quantize_coeffs(y_c, Dtype.I16)
        if np.float32(qs_ref) != s["q_scale16"]:
            fails.append(f"q_scale mismatch on signal {s['id']}")

        # 6 -- packet bytes, byte for byte
        for j in range(fr.P):
            p32 = build_packet(y_c, j, m=fr.m, n=fr.n, P=fr.P,
                               scheme=Scheme.FRAME, dtype=Dtype.F32, q_scale=1.0,
                               stream_id=0x1234, epoch=s["id"], mode=fr.map_mode)
            if p32 != s["PKT32"][j]:
                pkt32_mismatch += 1
            p16 = build_packet(y_c, j, m=fr.m, n=fr.n, P=fr.P,
                               scheme=Scheme.FRAME, dtype=Dtype.I16,
                               q_scale=float(s["q_scale16"]),
                               stream_id=0x1234, epoch=s["id"], mode=fr.map_mode)
            if p16 != s["PKT16"][j]:
                pkt16_mismatch += 1

        # 7 -- least-squares decode with packets 0,1,2 dropped
        seen = np.ones(fr.m, dtype=bool)
        for j in range(3):
            seen[np.arange(j, fr.m, fr.P) if fr.map_mode == int(MapMode.STRIDE)
                 else np.arange(j * fr.c, (j + 1) * fr.c)] = False
        x_hat_ref, _ = fr.decode(y_c, seen)
        den = max(float(np.abs(x_hat_ref).max()), 1e-30)
        worst_dec = max(worst_dec, float(np.abs(s["DROP3"] - x_hat_ref).max()) / den)

    check("stimulus LCG reproduced bit-exactly in Python", stim_mismatch == 0,
          f"{stim_mismatch} of {len(sigs)} signals differ")
    check(f"float32 encode agrees with numpy float64 (<= {TOL_REL:g})",
          worst_enc <= TOL_REL, f"worst relative error {worst_enc:.3e}")
    check("float32 encode matches a bit-level model of the C loop",
          worst_seq <= 1e-7, f"worst relative error {worst_seq:.3e}")
    check("q15 integer encode is EXACT", q15_mismatch == 0,
          f"{q15_mismatch} coefficient mismatches")
    check("float32 packets are byte-identical", pkt32_mismatch == 0,
          f"{pkt32_mismatch} of {len(sigs)*fr.P} packets differ")
    check("int16 packets are byte-identical", pkt16_mismatch == 0,
          f"{pkt16_mismatch} of {len(sigs)*fr.P} packets differ")
    check(f"C normal-equations decode vs numpy SVD pinv (<= {TOL_REL:g})",
          worst_dec <= TOL_REL, f"worst relative error {worst_dec:.3e}, "
          f"5 of 8 packets surviving")
    check("C build is warning-free at -Wall -Wextra -Wpedantic -Wconversion",
          not had_warnings)

    print("-" * 78)
    if fails:
        print(f"**FAIL**  {len(fails)} check(s) failed:")
        for f in dict.fromkeys(fails):
            print(f"    - {f}")
        return 1
    print("PASS  the C codec and the numpy reference agree on numbers AND on bytes.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
