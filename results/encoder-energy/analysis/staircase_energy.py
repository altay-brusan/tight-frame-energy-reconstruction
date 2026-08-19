#!/usr/bin/env python3
"""
staircase_energy.py -- turn bench readings into the encoder-plane energy table.

WHAT THIS IS FOR
----------------
Experiment 1 measures two different things on two different instruments, and
they have to be multiplied together to get the number the manuscript quotes:

    cycles   <- DWT cycle counter, read over serial      (firmware/main.cpp)
    power    <- shunt voltage, read on a DMM or scope    (the "staircase")

    E_encode = P_plateau * (cycles / f_clk)

Doing that multiplication by hand is how the wrong number gets published.  It
happened once already in this project: the 14 Aug table multiplied a valid
power reading by a cycle count that came from a DIFFERENT BUILD, and every
ratio derived from it was wrong.  So the multiplication lives here, the inputs
are declared as data with their provenance attached, and the script refuses to
produce a headline number from mismatched inputs.

WHAT THE STAIRCASE IS
---------------------
The firmware drives six 5-second constant-work plateaus separated by 2-second
idle gaps, with a marker GPIO (PA8 / D6) blipped N times to identify phase N:

    1 idle   2 frame_f32   3 frame_q15   4 rs_8_4   5 repeat   6 rs_8_4_32b

Phase 1 is not optional.  The board's own consumption (regulator, LEDs, unused
peripherals) dominates the encoder's, so the quantity of interest is always the
DIFFERENCE between a codec plateau and idle -- see `--net` below.

THE TWO ENERGY CONVENTIONS
--------------------------
gross  E = P_plateau        * t     what the node's battery actually pays while
                                    the encoder runs.  This is the manuscript's
                                    number: a real node cannot switch off its
                                    own regulator to encode.
net    E = (P_plateau-P_idle)* t    the encoder's marginal cost, isolated from
                                    the platform.  Useful for attributing cost
                                    to arithmetic, useless as a battery figure.

They differ by orders of magnitude here because these MCUs idle far above their
own arithmetic cost.  Report gross, and say plainly that it is platform-bound.

USAGE
-----
    py -3 staircase_energy.py                  # all targets, gross
    py -3 staircase_energy.py --net            # marginal (codec minus idle)
    py -3 staircase_energy.py --target wb55_hardfpu
    py -3 staircase_energy.py --check          # validate inputs only, exit 1 on problems

Update MEASUREMENTS below after a bench session.  Every entry carries the date
and the firmware build it was taken on; `--check` fails if a target mixes
builds, which is the specific error that invalidated the 14 Aug table.
"""

import argparse
import sys

# Codec order == staircase phase order.  Phase 1 is idle.
PHASES = ["idle", "frame_f32", "frame_q15", "rs_8_4", "repeat", "rs_8_4_32b"]
CODECS = PHASES[1:]

# Build identifiers.  Two readings may only be combined if their `build` agrees.
# "barrier"  = SINK() zero-cost asm barrier, encoders return 0   (17 Aug onward)
# "checksum" = word-XOR sink_words() accumulator                 (14 Aug, VOID)
BUILD_BARRIER = "barrier-2026-08-17"
BUILD_CHECKSUM = "checksum-2026-08-14"

# NRST-held baselines: CPU stopped, everything else as it was. Measured 17 Aug.
# These license the cross-device comparison, so they are recorded as data:
#
#   WB55      14.1 mV / 99.2 ohm = 0.142 mA in reset, vs 0.689 mA running.
#             A 79% drop when the CPU stops, which establishes that JP3 really
#             does carry core current -- the specific worry this test settled.
#   Blue Pill 0 mA, i.e. below the PSU's 1 mA resolution. So the board's
#             parasitic load (power LED + quiescent) is not a term worth
#             subtracting: the whole-board readings ARE MCU current to within
#             the +/-1-2 mA uncertainty already carried. On many Blue Pill
#             builds the power LED sits on the USB 5 V input ahead of the
#             regulator, so with USB unplugged and VCC3_3V fed directly it is
#             not lit at all.
RESET_BASELINE_MA = {"wb55_hardfpu": 0.142, "wb55_softfloat": 0.142,
                     "bluepill": None}   # None = below instrument resolution

MEASUREMENTS = {
    # ---------------------------------------------------------------- WB55 A1
    "wb55_hardfpu": {
        "label": "STM32WB55RG, Cortex-M4F, hardware FPU",
        "f_clk_hz": 32_000_000,
        "v_mcu": 3.25,          # board side of the shunt, measured
        "r_shunt_ohm": 99.2,    # measured, not nominal -- see results file
        "cycles": {
            "frame_f32": 4708, "frame_q15": 5141, "rs_8_4": 7957,
            "repeat": 422, "rs_8_4_32b": 4022,
        },
        "cycles_build": BUILD_BARRIER,
        "cycles_date": "2026-08-17",
        # Plateau shunt voltages in mV, one FIXED_PHASE build per codec.
        # Reproduces 14 Aug to <=0.1 mV on every phase the two sessions share,
        # including the +1.9 mV FPU signature on frame_f32.
        "mv": {
            "idle": 68.4, "frame_f32": 70.3, "frame_q15": 69.2,
            "rs_8_4": 68.2, "repeat": 68.4, "rs_8_4_32b": 68.2,
        },
        "mv_build": BUILD_BARRIER,
        "mv_date": "2026-08-17",
        "instrument": "Fluke 179, DC mV across shunt; FIXED_PHASE manual mode",
    },
    # ---------------------------------------------------------------- WB55 A2
    "wb55_softfloat": {
        "label": "STM32WB55RG, Cortex-M4F, software float (same silicon as A1)",
        "f_clk_hz": 32_000_000,
        "v_mcu": 3.25,
        "r_shunt_ohm": 99.2,
        "cycles": {
            "frame_f32": 52462, "frame_q15": 5141, "rs_8_4": 7959,
            "repeat": 421, "rs_8_4_32b": 4023,
        },
        "cycles_build": BUILD_BARRIER,
        "cycles_date": "2026-08-17",
        # THE CONTROL, and it passed: the four codecs containing no floating
        # point (q15, rs_8_4, repeat, rs_8_4_32b) read within 0.1 mV of the
        # hard-FPU build, as they must -- changing the float ABI cannot alter
        # what integer code executes. Only frame_f32 was free to move.
        "mv": {
            "idle": 68.3, "frame_f32": 68.5, "frame_q15": 69.1,
            "rs_8_4": 68.2, "repeat": 68.5, "rs_8_4_32b": 68.2,
        },
        "mv_build": BUILD_BARRIER,
        "mv_date": "2026-08-17",
        "instrument": "Fluke 179, DC mV across shunt; FIXED_PHASE manual mode",
    },
    # ------------------------------------------------------------- Blue Pill
    "bluepill": {
        "label": "STM32F103C8, Cortex-M3, no FPU exists",
        "f_clk_hz": 72_000_000,
        # No shunt at all this session: the Blue Pill has no IDD jumper, so a
        # shunt would have to be inserted in the supply line by hand -- and the
        # board would then need USB for serial, giving it a SECOND supply that
        # bypasses the shunt.  The bench PSU's own readout avoids both problems
        # and costs no rail sag, so V is a clean 3.3 V rather than 2.93 V.
        "v_mcu": 3.3,
        "r_shunt_ohm": None,
        "cycles": {
            "frame_f32": 84719, "frame_q15": 10285, "rs_8_4": 12139,
            "repeat": 630, "rs_8_4_32b": 5985,
        },
        "cycles_build": BUILD_BARRIER,
        "cycles_date": "2026-08-17",
        # Whole-board current in mA, direct from the PSU display.
        # SECOND RUN, on the corrected rig: the first run had the Discovery's
        # SWD 3.3 V line still attached, so two supplies shared the rail and
        # the PSU saw only its own share. This run has a single supply, and the
        # firmware additionally silences USB, SysTick and all unused GPIOs.
        "ma": {
            "idle": 26.0, "frame_f32": 28.0, "frame_q15": 29.0,
            "rs_8_4": 30.0, "repeat": 35.0, "rs_8_4_32b": 30.0,
        },
        "mv_build": BUILD_BARRIER,
        "mv_date": "2026-08-17",
        "instrument": "bench PSU current readout, 1 mA resolution, USB disconnected, "
                      "peripherals quiesced (FIXED_PHASE quiet_peripherals)",
        "resolution_note": (
            "UNCERTAINTY +/-1 to 2 mA, established by measurement rather than "
            "assumed from the 1 mA display step: across the two runs idle and "
            "frame_f32 held exactly, while frame_q15 moved 27->29 with both "
            "readings reported steady. That shift is unexplained. Consequence: "
            "gaps below ~3 mA are not resolved, so the frame_f32 / frame_q15 / "
            "rs_8_4 orderings by CURRENT carry no weight. The repeat step "
            "(+9 mA) is far outside it and is real. Energy ratios on this board "
            "are dominated by cycles (84719 vs 12139), not by current, and "
            "survive treating all middle currents as one flat value."
        ),
    },
}


def phase_current_a(spec, phase):
    """Current in amps for one phase, from whichever instrument was used.

    Two rigs appear in this study and they are not interchangeable:

      "mv" + r_shunt_ohm : shunt in the supply line, voltage read on a DMM.
                           Required on the Nucleo, where JP3 breaks the
                           VDD_MCU rail and lets MCU current be isolated from
                           the ST-Link and LEDs.
      "ma"               : bench PSU's own current readout, read directly.
                           Used on the Blue Pill, which has no IDD jumper --
                           so this is WHOLE-BOARD current (MCU + power LED +
                           USB PHY), not MCU current.  Absolute values are
                           therefore NOT comparable with a JP3 measurement.
                           Within-device codec ratios are unaffected: the LED
                           draws the same current in every phase and cancels.
    """
    if "ma" in spec:
        return spec["ma"][phase] / 1000.0
    return spec["mv"][phase] / 1000.0 / spec["r_shunt_ohm"]


def analyse(target, spec, net=False):
    """Return per-codec rows plus a list of problems found in the inputs."""
    problems = []
    readings = spec.get("ma", spec.get("mv"))

    if spec["cycles_build"] != spec["mv_build"]:
        problems.append(
            f"BUILD MISMATCH: cycles from {spec['cycles_build']}, "
            f"power from {spec['mv_build']}. Energy is provisional until the "
            f"staircase is re-run on {spec['cycles_build']}."
        )
    if "ma" not in spec and spec["r_shunt_ohm"] == 1.0:
        problems.append(
            "Shunt value is NOMINAL 1.0 ohm, not measured. Project rule after "
            "the 14 Aug probe fault: measure every shunt before use."
        )
    missing = [c for c in CODECS if c not in readings]
    if missing:
        problems.append(
            f"NO POWER READING for: {', '.join(missing)} -- these phases did "
            f"not exist in the firmware the staircase was taken on."
        )
    if spec.get("resolution_note"):
        problems.append(spec["resolution_note"])

    p_idle = phase_current_a(spec, "idle") * spec["v_mcu"]

    rows = []
    for codec in CODECS:
        cyc = spec["cycles"][codec]
        t_s = cyc / spec["f_clk_hz"]
        if codec not in readings:
            rows.append({"codec": codec, "cycles": cyc, "t_us": t_s * 1e6,
                         "mw": None, "uj": None})
            continue
        p_w = phase_current_a(spec, codec) * spec["v_mcu"]
        p_use = (p_w - p_idle) if net else p_w
        rows.append({"codec": codec, "cycles": cyc, "t_us": t_s * 1e6,
                     "mw": p_w * 1e3, "uj": p_use * t_s * 1e6})
    return rows, problems, p_idle * 1e3


def cross_device():
    """Blue Pill / WB55 energy ratio per codec -- the 'platform factor'.

    This comparison is only legitimate because of the NRST test above: the WB55
    shunt was shown to track core current (79% drop with the CPU stopped), and
    the Blue Pill's parasitic load was shown to be below instrument resolution,
    so both columns measure MCU supply energy rather than two different things.

    What to look for is AGREEMENT ACROSS CODECS. Nothing forces three codecs
    with different arithmetic and different memory behaviour to yield the same
    platform factor, so if they cluster, the two measurements are commensurate.
    A codec that sits apart from the cluster is flagging a weak reading, not a
    property of the platform.

    Each codec is compared against the WB55 build in the SAME arithmetic
    situation: frame_f32 against the soft-float build (both emulate), every
    integer codec against either (they are identical across the two ABIs).
    Comparing M3 frame_f32 against the HARD-FPU build instead would fold the
    FPU factor into the platform factor -- that product is reported separately
    and is arithmetic, not an independent measurement.
    """
    m3 = {r["codec"]: r for r in analyse("bluepill", MEASUREMENTS["bluepill"])[0]}
    soft = {r["codec"]: r
            for r in analyse("wb55_softfloat", MEASUREMENTS["wb55_softfloat"])[0]}
    hard = {r["codec"]: r
            for r in analyse("wb55_hardfpu", MEASUREMENTS["wb55_hardfpu"])[0]}

    print("Platform factor: Blue Pill M3 @72 MHz / WB55 @32 MHz, same arithmetic\n")
    print(f"  {'codec':<12} {'M3 (uJ)':>10} {'WB55 (uJ)':>10} {'ratio':>8}")
    print(f"  {'-'*12} {'-'*10} {'-'*10} {'-'*8}")
    ratios = []
    for codec in CODECS:
        if m3[codec]["uj"] is None or soft[codec]["uj"] is None:
            continue
        ratio = m3[codec]["uj"] / soft[codec]["uj"]
        ratios.append((codec, ratio))
        print(f"  {codec:<12} {m3[codec]['uj']:>10.4f} "
              f"{soft[codec]['uj']:>10.4f} {ratio:>7.1f}x")

    tight = [r for _, r in ratios if r < 32.0]
    if tight:
        lo, hi = min(tight), max(tight)
        print(f"\n  Cluster: {len(tight)} codecs within {lo:.1f}x-{hi:.1f}x "
              f"({100*(hi-lo)/lo:.1f}% spread) -- the platform factor.")
        print("  Codecs outside it are weak readings, not platform behaviour:")
        for c, r in ratios:
            if r >= 32.0:
                print(f"    {c}: {r:.1f}x")

    # ---- FLAT-CURRENT SENSITIVITY -------------------------------------------
    # The cluster width above is NOT a robust quantity and must never be cited
    # as evidence of anything.  The Blue Pill's middle currents (frame_f32 28,
    # frame_q15 29, rs_8_4 30, rs_8_4_32b 30 mA) sit inside the rig's own
    # +/-1 to 2 mA uncertainty, so the record requires every ratio here to
    # survive treating them as ONE flat value.  The ratios do survive that --
    # they stay platform factors near thirty.  Their SPREAD does not: priced at
    # one flat current the codec-to-codec variation is the time ratio alone,
    # which is the cycle ratio scaled by the two clocks and is what actually
    # reproduces on this board.  Both numbers are printed so that no reader has
    # to divide two rounded figures to get them.
    m3_spec = MEASUREMENTS["bluepill"]
    flat_ma = max(m3_spec["ma"][c] for c in CODECS if c != "repeat")
    print("")
    print(f"  Flat-current sensitivity (all Blue Pill middle currents at "
          f"{flat_ma:.0f} mA):")
    flat = []
    for codec, ratio in ratios:
        scale = flat_ma / m3_spec["ma"][codec]
        flat.append((codec, ratio * scale))
    tight_flat = [(c, r) for c, r in flat if dict(ratios)[c] < 32.0]
    for c, r in tight_flat:
        print(f"    {c:<12} {dict(ratios)[c]:>6.2f}x  ->  {r:>6.2f}x")
    if tight_flat:
        lo_f = min(r for _, r in tight_flat)
        hi_f = max(r for _, r in tight_flat)
        print(f"    cluster {lo_f:.2f}x-{hi_f:.2f}x, "
              f"{100*(hi_f-lo_f)/lo_f:.1f}% spread")
    # The same spread read off the cycles, with no current in it at all.
    tcyc = {c: (m3[c]["cycles"] / m3_spec["f_clk_hz"])
               / (soft[c]["cycles"] / MEASUREMENTS["wb55_softfloat"]["f_clk_hz"])
            for c, r in tight_flat}
    lo_c, hi_c = min(tcyc.values()), max(tcyc.values())
    print(f"    same three by ELAPSED TIME alone (no current): "
          f"{100*(hi_c-lo_c)/lo_c:.1f}% spread")
    print("    So the 2.5% agreement above is what an unresolved 2 mA step does")
    print("    to an 8%-wide cycle spread. It is consistent with commensurate")
    print("    measurements; it is not evidence of them.")

    fpu = soft["frame_f32"]["uj"] / hard["frame_f32"]["uj"]
    prod = m3["frame_f32"]["uj"] / hard["frame_f32"]["uj"]
    print(f"\n  FPU factor (WB55 soft/hard on frame_f32): {fpu:.2f}x")
    print(f"  M3 vs WB55 hard-FPU on frame_f32:         {prod:.0f}x")
    print("  NOTE: that last figure is the product of the two above by "
          "construction.\n  It is arithmetic, NOT an independent measurement, "
          "and must not be cited as one.")
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--target", choices=list(MEASUREMENTS), help="one target only")
    ap.add_argument("--net", action="store_true",
                    help="marginal energy (codec minus idle) instead of gross")
    ap.add_argument("--check", action="store_true",
                    help="validate inputs and exit non-zero if any problem found")
    ap.add_argument("--cross", action="store_true",
                    help="Blue Pill / WB55 energy ratio per codec (platform factor)")
    args = ap.parse_args()

    if args.cross:
        return cross_device()

    targets = [args.target] if args.target else list(MEASUREMENTS)
    any_problem = False
    convention = "NET (codec - idle)" if args.net else "GROSS (full plateau)"

    print(f"Encoder-plane energy -- {convention}\n")

    for name in targets:
        spec = MEASUREMENTS[name]
        rows, problems, p_idle_mw = analyse(name, spec, net=args.net)

        print("=" * 74)
        print(f"{name}  --  {spec['label']}")
        print(f"  {spec['f_clk_hz']/1e6:.0f} MHz | V_mcu {spec['v_mcu']} V | "
              f"R_shunt {spec['r_shunt_ohm']} ohm | idle {p_idle_mw:.2f} mW")
        print(f"  cycles: {spec['cycles_build']} ({spec['cycles_date']})")
        print(f"  power : {spec['mv_build']} ({spec['mv_date']})")
        print()
        print(f"  {'codec':<12} {'cycles':>8} {'t (us)':>10} {'P (mW)':>9} {'E (uJ)':>10}")
        print(f"  {'-'*12} {'-'*8} {'-'*10} {'-'*9} {'-'*10}")
        for r in rows:
            p = f"{r['mw']:.3f}" if r["mw"] is not None else "--"
            e = f"{r['uj']:.4f}" if r["uj"] is not None else "NO DATA"
            print(f"  {r['codec']:<12} {r['cycles']:>8} {r['t_us']:>10.2f} "
                  f"{p:>9} {e:>10}")

        # The manuscript's headline comparison: the frame encoder against the
        # erasure code it competes with, at equal recovery capability.
        by = {r["codec"]: r for r in rows}
        f32, rs = by["frame_f32"], by["rs_8_4"]
        if f32["uj"] and rs["uj"]:
            ratio = f32["uj"] / rs["uj"]
            verdict = (f"frame_f32 is {1/ratio:.2f}x CHEAPER than rs_8_4"
                       if ratio < 1 else
                       f"frame_f32 costs {ratio:.2f}x rs_8_4")
            print(f"\n  frame_f32 vs rs_8_4: {verdict}")
        q15 = by["frame_q15"]
        if q15["uj"] and rs["uj"]:
            r2 = q15["uj"] / rs["uj"]
            print(f"  frame_q15 vs rs_8_4: "
                  + (f"{1/r2:.2f}x cheaper" if r2 < 1 else f"{r2:.2f}x dearer"))

        # The EQUAL-BYTES comparison. rs_8_4 and the frame do not send the same
        # number of bytes, so a ranking against it is not a like-for-like
        # answer to "what does redundancy cost".  rs_8_4_32b is the control
        # that fixes the payload at the frame's 32 B.  Reported separately and
        # explicitly because the two comparisons can disagree -- and do.
        eq = by["rs_8_4_32b"]
        if eq["uj"]:
            for c in ("frame_f32", "frame_q15"):
                r3 = by[c]["uj"] / eq["uj"]
                print(f"  {c} vs rs_8_4_32b (EQUAL BYTES): "
                      + (f"{1/r3:.2f}x cheaper" if r3 < 1 else f"{r3:.2f}x dearer"))

        if problems:
            any_problem = True
            print("\n  PROBLEMS WITH THESE INPUTS:")
            for p in problems:
                print(f"    ! {p}")
        print()

    if args.check:
        print("FAIL: inputs incomplete or mismatched." if any_problem
              else "OK: all inputs consistent.")
        return 1 if any_problem else 0
    if any_problem:
        print("NOTE: numbers above are PROVISIONAL -- see problems listed per target.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
