"""Rigol MSO8104 capture tool for the ACK-wait experiment.

Artifact component: code/results/ackwait-energy/.  It sits at the experiment level, not
under devices/, because it is the same instrument procedure for every node: the
board under test is whatever is on the other end of the shunt.

Configures CH1 (shunt voltage) + CH2 (marker), records a full arm cycle in roll
mode, downloads both channels, saves the raw arrays, and prints per-arm
statistics.  Arm boundaries are recovered from the marker channel: each arm is
announced by N short pulses and then held HIGH for the plateau, so the pulse
count identifies the arm and the plateau is the region to average over.

Input:   a Rigol MSO8104 on USB.  Discovery is by USBTMC through pyvisa +
         pyvisa-py ("@py" backend), matching the first resource whose id
         contains "DS8A"; the WinUSB driver must be bound to the scope with
         Zadig first or the device will not enumerate for pyvisa-py.
         CH1 across the shunt (1 ohm for the ESP node — tens of mA), CH2 on the
         node's marker GPIO.
Output:  <outdir>/ackwait_<YYYYmmdd_HHMMSS>.npz holding the raw CH1/CH2 traces
         and the time base, plus a printed per-arm summary.
Invoke:  py -3 scope_capture.py [--seconds 115] [--outdir data]
         The captures shipped with this artifact are in
         devices/esp8266/results/scope/ -- see that folder's README for their
         status (the automation path works end to end; the session's captures
         were spoiled by bench faults and one clean capture is still wanted).
"""
import argparse, time, sys, os
import numpy as np
import pyvisa

def connect():
    rm = pyvisa.ResourceManager("@py")
    for r in rm.list_resources():
        if "USB" in r and "DS8A" in r:
            inst = rm.open_resource(r)
            inst.timeout = 60000
            inst.chunk_size = 1024 * 1024
            print("connected:", inst.query("*IDN?").strip())
            return inst
    sys.exit("scope not found on USB")

def setup(inst):
    inst.write(":CHAN1:DISP ON")
    inst.write(":CHAN1:COUP DC")
    inst.write(":CHAN1:PROB 1")
    inst.write(":CHAN1:SCAL 0.05")      # 50 mV/div: 300 mV TX spikes must not clip
    inst.write(":CHAN1:OFFS -0.15")     # window roughly -0.05 .. +0.35 V
    inst.write(":CHAN1:BWL 20M")
    inst.write(":CHAN2:DISP ON")
    inst.write(":CHAN2:COUP DC")
    inst.write(":CHAN2:PROB 1")
    inst.write(":CHAN2:SCAL 1")
    inst.write(":CHAN2:OFFS -1.5")
    inst.write(":TIM:MAIN:SCAL 10")     # 10 s/div -> 100 s screen (roll mode)
    inst.write(":ACQ:MDEP 1M")

def capture(inst, seconds):
    inst.write(":RUN")
    print(f"recording {seconds} s ...")
    time.sleep(seconds)
    inst.write(":STOP")
    time.sleep(1)

def read_channel(inst, chan, fmt="BYTE", expect_s=None):
    """Download one channel.

    fmt="BYTE" is 8-bit and is what BOTH capture paths use.

    DO NOT USE fmt="WORD" on this instrument. 16-bit transfer would be the way
    to keep the extra effective bits High-Res puts in acquisition memory, but on
    this MSO8104 under pyvisa-py it hangs every :WAV:DATA? and leaves the USBTMC
    endpoint unresponsive to control requests until the USB cable is physically
    replugged. Reproduced at 10M and at 1M depth. The parameter is kept only to
    document the finding; see the note at the call site for why 8 bits is
    sufficient for a mean.

    The scaling formula is unchanged either way -- yinc/yorig/yref come from the
    preamble and already describe whichever format was requested.
    """
    inst.write(f":WAV:SOUR CHAN{chan}")
    inst.write(":WAV:MODE RAW")
    inst.write(f":WAV:FORM {fmt}")
    dtype = np.uint16 if fmt == "WORD" else np.uint8
    vcode = "H" if fmt == "WORD" else "B"
    pre = inst.query(":WAV:PRE?").strip().split(",")
    npts = int(pre[2])
    xinc, xorig = float(pre[4]), float(pre[5])
    yinc, yorig, yref = float(pre[7]), float(pre[8]), float(pre[9])
    print(f"CH{chan}: preamble reports {npts} pts, dt={xinc:g}s, "
          f"{fmt}, span={npts*xinc:.1f}s — downloading...")

    # SANITY GATE. A preamble whose npts*dt bears no relation to the window we
    # asked for means the scope did not accept the configuration, and every byte
    # that follows is garbage. Downloading it wastes minutes and, worse, yields
    # a number that looks like a measurement. Caught the 10M/roll-mode failure.
    if expect_s is not None and not (0.25 * expect_s < npts * xinc < 4.0 * expect_s):
        sys.exit(f"ABORT: preamble span {npts*xinc:.1f}s is inconsistent with "
                 f"the {expect_s:.1f}s window requested. The scope did not "
                 f"accept the acquisition setup — do not trust this record.")

    data = np.empty(npts, dtype=dtype)
    CH = 100_000
    got = 0
    while got < npts:
        a, b = got + 1, min(got + CH, npts)
        for attempt in range(3):
            try:
                inst.write(f":WAV:STAR {a}")
                inst.write(f":WAV:STOP {b}")
                chunk = inst.query_binary_values(":WAV:DATA?", datatype=vcode,
                                                 is_big_endian=False,
                                                 container=np.array)
                break
            except Exception as e:
                print(f"  chunk {a}-{b} attempt {attempt+1} failed: {e}")
                time.sleep(1)
        else:
            sys.exit("chunk download failed 3x — aborting")
        data[got:got + len(chunk)] = chunk
        got += len(chunk)
        if (got // CH) % 3 == 0:
            print(f"  {got}/{npts}")
    volts = (data.astype(np.float64) - yref - yorig) * yinc
    t = xorig + np.arange(npts) * xinc
    print(f"CH{chan}: {npts} pts, dt={xinc:g}s")
    return t, volts

def analyze(t, v_shunt, v_mark, shunt_ohms=1.0):
    # The scope may return the two channels at different record lengths;
    # both span the same screen, so align the marker by record fraction.
    if len(v_mark) != len(v_shunt):
        idx = (np.arange(len(v_shunt), dtype=np.int64) * len(v_mark)) // len(v_shunt)
        v_mark = v_mark[np.minimum(idx, len(v_mark) - 1)]
    if np.median(v_shunt) < -0.002:
        print("NOTE: CH1 polarity inverted (tip/clip swapped) — auto-negating."
              " Fix at the bench: negative excursions clip against the window.")
        v_shunt = -v_shunt
    if v_mark.max() - v_mark.min() < 1.5:
        print("WARNING: CH2 shows no logic swings — marker probe not on D1?"
              " Arm identification will fail.")
    hi = v_mark > (v_mark.min() + v_mark.max()) / 2
    # segment marker into high-blocks; plateau = high >= 5 s, blip = high < 1 s
    edges = np.flatnonzero(np.diff(hi.astype(np.int8)))
    blocks = []                                     # (start_idx, end_idx, dur)
    prev = 0
    for e in edges:
        blocks.append((prev, e, t[e] - t[prev], bool(hi[prev])))
        prev = e + 1
    blocks.append((prev, len(hi) - 1, t[-1] - t[prev], bool(hi[prev])))
    arms, blip_run = [], 0
    for (a, b, dur, level) in blocks:
        if level and dur < 1.0:
            blip_run += 1
        elif level and dur >= 5.0:
            arms.append((blip_run + 1, a, b))       # blips precede the plateau
            blip_run = 0
        elif not level and dur > 1.5:
            blip_run = 0                            # long low gap resets count
    print(f"\n{'arm':>3} {'mean mA':>9} {'floor mA':>9} {'p99.9 mA':>9} {'dur s':>6}")
    results = {}
    for (arm_id, a, b) in arms:
        seg = v_shunt[a:b] / shunt_ohms * 1000.0    # mA
        trim = int(0.02 * len(seg))                  # trim edges
        seg = seg[trim:-trim] if trim else seg
        mean, floor, p999 = seg.mean(), np.percentile(seg, 10), np.percentile(seg, 99.9)
        print(f"{arm_id:>3} {mean:9.2f} {floor:9.2f} {p999:9.2f} {t[b]-t[a]:6.1f}")
        results.setdefault(arm_id, []).append((mean, floor, p999))
    return results

def pick_vertical(shunt_ohms, i_max_a=0.35):
    """Choose CH1 scale/offset from the SHUNT VALUE rather than hand-tuning.

    The ESP8266's TX bursts reach roughly 300 mA, so the volts the scope must
    accommodate scale with the shunt: 300 mV at 1 ohm, but 450 mV at 1.5 ohm.
    A window tuned for one shunt CLIPS the bursts on a larger one, and clipping
    biases the mean LOW -- silently, in the direction that would make waiting
    look cheaper than it is, which is precisely the claim under test.

    i_max_a carries headroom above the ~300 mA datasheet burst figure.
    Returns (scale_per_div, offset) for a Rigol 8-division screen, choosing from
    the instrument's 1-2-5 sequence and leaving 50 mV of room below zero so a
    small negative offset or inverted probe stays visible instead of clipping.
    """
    v_max = i_max_a * shunt_ohms
    for scale in (0.01, 0.02, 0.05, 0.1, 0.2, 0.5, 1.0):
        if 8.0 * scale >= v_max + 0.05:
            break
    centre = 8.0 * scale / 2.0 - 0.05
    return scale, -centre


def acquire_single(inst, seconds, shunt_ohms, probe, i_max_a=0.35):
    """Configure, acquire, and VERIFY the record spans the window; escalate if not.

    This instrument accepts :ACQ:MDEP 1M, reports 1M when queried, and then
    intermittently hands back a 100k RAW record covering a tenth of the screen.
    The identical command sequence has produced both a full 20 s/1M record and a
    2 s/100k one. :SINGle made it worse -- without a trigger event the
    acquisition never completes and :STOP yields a partial buffer every time.

    So: free-running :RUN with AUTO sweep (self-triggers, keeps re-acquiring),
    waited out for well over one full screen period so at least one acquisition
    completes, then verified on npts*dt -- the only honest statement of what was
    captured, since :ACQ:MDEP? agrees with the request regardless.

    If a window will not fill, the window is ENLARGED rather than retried
    identically: a longer record is strictly better for a mean, and 10 s/div was
    the setting the original rotating capture used successfully.
    """
    # *RST FIRST, EVERY TIME. This instrument can enter a state in which it
    # accepts :ACQ:MDEP 1M, reports 1M when queried, and still delivers exactly
    # 100k points -- one tenth of the window, at whatever timebase. It happened
    # after the scope crashed during an earlier deep read, and NO command
    # sequence recovered it: a bare sequence that had worked minutes before
    # failed identically. *RST restored full depth immediately.
    #
    # So the reset is not a retry tactic, it is the only way to know what the
    # instrument is actually configured to do. It costs ~8 s per capture, which
    # is nothing against re-taking a whole arm.
    print("resetting scope to a known state (*RST) ...")
    inst.write("*RST")
    time.sleep(8.0)

    for window in (seconds, seconds * 2.5, 100.0):
        inst.write(":STOP"); time.sleep(0.3)
        setup_single(inst, window, shunt_ohms, probe, i_max_a)
        inst.write(":RUN")
        wait = window * 1.6 + 15.0
        print(f"acquiring {window:g} s window (waiting {wait:.0f} s so at least "
              f"one full acquisition completes) ...")
        time.sleep(wait)
        inst.write(":STOP"); time.sleep(1.0)

        inst.write(":WAV:SOUR CHAN1"); inst.write(":WAV:MODE RAW")
        inst.write(":WAV:FORM BYTE")
        pre = inst.query(":WAV:PRE?").strip().split(",")
        npts, dt = int(pre[2]), float(pre[4])
        span = npts * dt
        print(f"  -> RAW {npts} pts, dt={dt*1e6:.1f} us, span={span:.2f} s")
        if span > 0.8 * window:
            print(f"  record fills the window - accepting")
            return read_channel(inst, 1, fmt="BYTE", expect_s=window)
        print(f"  short record; enlarging the window")
    sys.exit("ABORT: no configuration produced a full-window record. "
             "Do not trust any partial capture.")


def capture_single(inst, seconds):
    """Record without re-issuing :RUN, then stop.

    setup_single() has already started acquisition -- that is required, because
    :ACQ:MDEP is rejected while the scope is stopped. Issuing a SECOND :RUN here
    (which the rotating capture() does) restarts acquisition from scratch, so at
    2 s/div the scope had only the nominal window to fill 20 s of memory and
    never finished: RAW came back as 100k points spanning 2.0 s while :ACQ:MDEP?
    still cheerfully reported 1M.

    The 25% margin exists for the same reason -- the acquisition must COMPLETE
    before :STOP, not merely start.
    """
    wait = seconds * 1.25 + 1.0
    print(f"recording {seconds:g} s (waiting {wait:.1f} s so memory fills) ...")
    time.sleep(wait)
    inst.write(":STOP")
    time.sleep(1.0)


def setup_single(inst, seconds, shunt_ohms=1.0, probe=1.0, i_max_a=0.35):
    """CH1 only, one arm, long record at fine resolution.

    Used with a FIXED_ARM firmware build, where the board runs ONE arm forever.
    That makes the marker channel unnecessary: there are no arm boundaries to
    recover, so the whole record is the measurement. Dropping CH2 also removes
    the marker-probe contact fault that spoiled the 14 Aug captures.

    CH1 scaling is kept identical to setup() so single-arm and rotating captures
    remain comparable: 50 mV/div with -0.15 V offset gives a -0.05..+0.35 V
    window, which holds the ESP8266's ~300 mA TX spikes (300 mV across 1 ohm)
    without clipping while still resolving a 26 mA floor.

    Memory depth is raised to 10M. A pulsed waveform's MEAN is only as good as
    the sample rate: at the 1M/100 s of setup() each point spans 100 us and a
    ~1 ms TX burst is represented by ~10 samples. 10M over 20 s gives 2 us per
    point, so bursts are properly weighted in the average.
    """
    inst.write(":CHAN1:DISP ON")
    inst.write(":CHAN1:COUP DC")
    # PROBE ATTENUATION MUST MATCH THE PHYSICAL PROBE. It scales BOTH the
    # vertical scale AND the offset. Telling the scope 1x while a 10x probe is
    # fitted does not merely misreport amplitude by 10x -- it multiplies the
    # offset by 10 as well, so the acquisition window lands nowhere near the
    # signal. That produced a fully clipped record on the first attempt and a
    # 2-code trace on the second, both of which looked like wiring faults.
    inst.write(f":CHAN1:PROB {probe:g}")
    scale, offs = pick_vertical(shunt_ohms, i_max_a)
    inst.write(f":CHAN1:SCAL {scale:g}")
    inst.write(f":CHAN1:OFFS {offs:g}")
    print(f"CH1: probe {probe:g}x, {scale*1000:g} mV/div, offset {offs:g} V -> window "
          f"{-offs - 4*scale:+.2f}..{-offs + 4*scale:+.2f} V "
          f"= {(-offs + 4*scale)/shunt_ohms*1000:.0f} mA full scale "
          f"(shunt {shunt_ohms} ohm)")
    inst.write(":CHAN1:BWL 20M")
    inst.write(":CHAN2:DISP OFF")        # not needed: the build IS the arm
    # Memory depth stays at the 1M the rotating capture has always used. Deep
    # memory is NOT needed here, and asking for 10M wedged the scope's USBTMC
    # endpoint outright: at these slow timebases the instrument is in roll mode,
    # where it will not serve a 10M RAW download and reports a preamble
    # inconsistent with the window (10M points at 500 us = 5000 s for a 20 s
    # capture) before timing out.
    #
    # The reason deep memory is unnecessary is that High-Res decimation is a
    # BOXCAR AVERAGE: each stored point is the true mean of the interval it
    # covers. So the mean of the record equals the mean of the signal no matter
    # how coarse dt is, and coarse dt costs us only burst SHAPE -- not the
    # integral, which is the quantity being measured. 1M over 20 s is 20 us per
    # point, still two orders finer than the 100-300 ms wake spacing we want to
    # resolve.
    # :ACQ:MDEP is REJECTED WHILE THE SCOPE IS STOPPED on this instrument, and
    # every capture ends with :STOP -- so on the second and later runs of a
    # session the depth silently stayed at whatever it was, giving 100k points
    # over 2 s instead of 1M over 20 s. Issue :RUN first, then set it, then
    # VERIFY, because a silently-ignored depth produces a short record that
    # still looks like a valid measurement.
    inst.write(":RUN")
    time.sleep(0.3)
    inst.write(f":TIM:MAIN:SCAL {seconds / 10.0:g}")
    time.sleep(0.3)
    inst.write(":ACQ:MDEP 1M")
    time.sleep(0.3)
    got_depth = inst.query(":ACQ:MDEP?").strip()
    print(f"memory depth: {got_depth}")
    if got_depth.upper() not in ("1M", "1000000", "1.000000E+06"):
        print(f"  WARNING: asked for 1M, scope reports {got_depth}. The preamble "
              f"gate downstream will abort if the record is too short.")

    # NORMal acquisition, set EXPLICITLY so the state is known rather than
    # inherited from whatever the front panel was last left on.
    #
    # High-Res was tried here and abandoned. The reasoning for it was sound --
    # the vertical window is forced wide by the ~300 mA TX bursts, which must
    # not clip because they are part of the energy being measured, leaving 8-bit
    # codes a couple of mA apart -- but it delivered nothing and cost stability:
    #
    #   1. Its extra effective bits only survive a 16-bit WORD transfer, and
    #      WORD hangs this scope's USBTMC endpoint until the cable is replugged.
    #      Through BYTE the extra bits are truncated away, measured at 2.578 mA
    #      per code with HRES on -- i.e. plain 8-bit behaviour.
    #   2. With HRES engaged, a deep-memory RAW download crashed the instrument.
    #
    # And it was never needed. The quantity measured is the MEAN of ~10^6
    # samples, to which quantisation contributes LSB/sqrt(12N) ~ 0.0008 mA.
    # Resolution is five orders of magnitude from being the limiting factor;
    # BIAS is what matters, which is why the clipping and polarity checks below
    # are the ones worth having.
    inst.write(":ACQ:TYPE NORM")
    time.sleep(0.2)
    print(f"acquisition mode: {inst.query(':ACQ:TYPE?').strip()}")


def analyze_single(t, v_shunt, arm, shunt_ohms=1.0, v_supply=5.0):
    """Statistics for one arm from a single-channel record.

    Reports the MEAN as the headline, because energy is the integral of power:
    for an oscillating waveform the mean is the only figure that multiplies
    correctly by time. Peak and floor are reported alongside so a reader can see
    how far from constant the arm is -- arm 4 on the ESP8266 swings roughly
    26-70 mA and its mean is meaningless without that context.

    Also estimates the WAKE INTERVAL from the spacing of current excursions.
    With power-save on, the radio wakes on the AP's DTIM schedule, so this
    recovers the AP's DTIM period -- a parameter that must be reported with the
    result, since it sets the doze duty cycle the whole arm is measuring.
    """
    if np.median(v_shunt) < -0.002:
        print("NOTE: CH1 polarity inverted (tip/clip swapped) — auto-negating.")
        v_shunt = -v_shunt

    ma = v_shunt / shunt_ohms * 1000.0
    trim = int(0.02 * len(ma))                       # drop RUN/STOP edge effects
    ma = ma[trim:-trim] if trim else ma
    ts = t[trim:len(t) - trim] if trim else t

    mean = float(ma.mean())
    floor = float(np.percentile(ma, 10))
    p50 = float(np.percentile(ma, 50))
    peak = float(np.percentile(ma, 99.9))
    span = ts[-1] - ts[0]

    # Effective resolution, MEASURED rather than assumed: the smallest nonzero
    # gap between distinct sample values is the quantisation step actually
    # present in the record. Plain 8-bit at 50 mV/div gives ~1.6 mA per code;
    # High-Res should show a step several times smaller. If it does not, HRES
    # did not really engage (or WORD format was not used) and the extra bits
    # were thrown away somewhere in the path.
    uniq = np.unique(ma)
    lsb_ma = float(np.min(np.diff(uniq))) if len(uniq) > 1 else float("nan")

    # CLIPPING GATE. A record that ran into the top of the window still yields a
    # confident-looking mean -- one that is biased LOW, in the direction that
    # makes waiting look cheaper than it is. Detect it by how much of the record
    # sits pinned at the extreme code rather than by eye.
    top = uniq[-1]
    pinned = float(np.mean(ma >= top - 1e-12))
    if pinned > 0.001:
        print(f"\n  *** CLIPPED: {pinned*100:.2f}% of samples sit at the ceiling "
              f"({top:.1f} mA). The mean is biased LOW and this record must not "
              f"be used. Widen CH1 (raise --shunt if it is wrong, or lower "
              f"i_max_a in pick_vertical) and recapture. ***")

    print(f"\n=== ARM {arm} — single-arm capture, {span:.1f} s, "
          f"{len(ma)} pts, {span/len(ma)*1e6:.2f} us/pt ===")
    print(f"  resolution     {lsb_ma:8.3f} mA per code "
          f"({len(uniq)} distinct levels)")
    if lsb_ma > 1.0:
        print("                 ^ that is 8-bit behaviour: High-Res did NOT "
              "take effect.")
    print(f"  MEAN current   {mean:8.2f} mA   <- the figure that integrates")
    print(f"  median         {p50:8.2f} mA")
    print(f"  floor  (p10)   {floor:8.2f} mA")
    print(f"  peak   (p99.9) {peak:8.2f} mA")
    print(f"  mean power     {mean * v_supply:8.2f} mW   at {v_supply} V")
    if peak - floor > 5.0:
        print(f"  NOT CONSTANT: {peak - floor:.0f} mA peak-to-floor swing. "
              f"The mean is the only valid summary.")

    # Wake-interval estimate: rising crossings of a threshold set between the
    # floor and the peak, so it triggers on excursions rather than on noise.
    thr = floor + 0.3 * (peak - floor)
    above = ma > thr
    rising = np.flatnonzero(np.diff(above.astype(np.int8)) == 1)
    if len(rising) >= 4:
        iv = np.diff(ts[rising]) * 1000.0            # ms
        iv = iv[iv > 1.0]                            # ignore intra-burst ripple
        if len(iv) >= 3:
            print(f"  wake interval  {np.median(iv):8.1f} ms median "
                  f"(IQR {np.percentile(iv,25):.0f}-{np.percentile(iv,75):.0f}, "
                  f"n={len(iv)})")
            print(f"                 -> report as the AP's DTIM period; it sets "
                  f"the doze schedule this arm measures.")
    else:
        print("  wake interval  not resolvable (few threshold crossings) — "
              "consistent with a constant-current arm.")
    return {"arm": arm, "mean_ma": mean, "floor_ma": floor, "peak_ma": peak,
            "median_ma": p50, "seconds": float(span)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--arm", type=int,
                    help="single-arm mode: CH1 only, whole record is arm N "
                         "(use with a -D FIXED_ARM=N firmware build)")
    ap.add_argument("--imax", type=float, default=0.35,
                    help="peak current the window must hold, amps. 0.35 suits an "
                         "ESP8266 NodeMCU (~300 mA TX bursts); use ~0.8 for an "
                         "ESP32, whose bursts reach 500 mA and beyond. Too low "
                         "and the bursts CLIP, which biases the mean LOW")
    ap.add_argument("--probe", type=float, default=1.0,
                    help="probe attenuation actually fitted (1 or 10). MUST match "
                         "the hardware: it scales the offset as well as the gain")
    ap.add_argument("--shunt", type=float, default=1.0,
                    help="shunt resistance in ohms (MEASURE it, do not assume)")
    ap.add_argument("--supply", type=float, default=5.0,
                    help="supply voltage at the board (default 5 V into Vin)")
    ap.add_argument("--seconds", type=float, default=115)
    ap.add_argument("--outdir", default=os.path.join(os.path.dirname(__file__), "data"))
    ap.add_argument("--no-capture", action="store_true",
                    help="skip RUN/STOP, just read what is on screen")
    args = ap.parse_args()
    os.makedirs(args.outdir, exist_ok=True)
    inst = connect()

    if args.arm is not None:
        secs = args.seconds if args.seconds != 115 else 20.0
        if not args.no_capture:
            # Configures, acquires and VERIFIES the span, retrying on the
            # intermittent short-record failure. Returns the trace itself.
            t1, v1 = acquire_single(inst, secs, args.shunt, args.probe, args.imax)
        else:
            t1, v1 = read_channel(inst, 1, fmt="BYTE", expect_s=secs)
        # BYTE, NOT WORD. 16-bit transfer WEDGES this scope's USBTMC endpoint
        # under pyvisa-py: every :WAV:DATA? in WORD format times out three times
        # and leaves the device unable to answer even control requests until the
        # USB cable is replugged. Reproduced at both 10M and 1M depth, so it is
        # the format, not the size.
        #
        # It costs nothing that matters here. 8 bits over the 800 mV window is
        # ~3.1 mV = ~2.1 mA per code, which sounds coarse against a 26 mA floor
        # -- but the quantity being measured is the MEAN of 1M samples, and
        # quantisation contributes about LSB/sqrt(12N) = 2.1/sqrt(1.2e7) ~
        # 0.0006 mA to it. That is four orders of magnitude below the mA-level
        # differences between arms. Fine resolution would only matter for
        # reading a single sample, which no result here depends on.
        stamp = time.strftime("%Y%m%d_%H%M%S")
        out = os.path.join(args.outdir, f"arm{args.arm}_{stamp}.npz")
        np.savez_compressed(out, t=t1, shunt_v=v1, arm=args.arm,
                            shunt_ohms=args.shunt, v_supply=args.supply)
        print("saved:", out)
        analyze_single(t1, v1, args.arm, args.shunt, args.supply)
        inst.close()
        return 0

    if not args.no_capture:
        setup(inst)
        capture(inst, args.seconds)
    t1, v1 = read_channel(inst, 1)
    t2, v2 = read_channel(inst, 2)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    out = os.path.join(args.outdir, f"ackwait_{stamp}.npz")
    np.savez_compressed(out, t=t1, shunt_v=v1, marker_v=v2)
    print("saved:", out)
    analyze(t1, v1, v2)
    inst.close()

if __name__ == "__main__":
    main()
