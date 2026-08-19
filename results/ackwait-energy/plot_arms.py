#!/usr/bin/env python3
"""plot_arms.py — render every saved ACK-wait scope record as a figure.

Artifact component: code/results/ackwait-energy/.

WHY THIS EXISTS. The scope was driven over SCPI, which downloads the waveform as
data rather than saving a screenshot on the instrument. That is the better
outcome: a 10^6-sample record can be re-plotted at any size, re-analysed with a
different statistic, and archived, none of which a bitmap of the screen allows.
This script turns those records back into pictures.

Input:   devices/*/results/scope/<device>_arm<N>_<stamp>.npz
         (t, shunt_v, arm, shunt_ohms, v_supply)
Output:  <outdir>/<device>_arm<N>_<stamp>.png  — one per record, named for its source
         <outdir>/compare_<device>.png         — arms overlaid on shared axes
Invoke:  py -3 plot_arms.py [--outdir figures] [--dpi 200]

Each single-arm panel shows the full record plus a zoomed window, because the
two timescales carry different information: the whole record shows the duty
cycle and the mean, while a 1.5 s zoom resolves individual wakes and TX bursts.
The mean is drawn as a horizontal line because it is the only summary that
integrates correctly for an oscillating waveform -- a point the results files
make repeatedly.

Records that FAILED are labelled as such rather than silently plotted: a clipped
or mis-scaled capture is still a valid picture of a broken measurement, and
keeping them visible is how the failure modes stay documented.
"""

import argparse, glob, json, os, re
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = os.path.dirname(os.path.abspath(__file__))

# Records known to be invalid, with the reason. See the results files.
FAILED = {
    "esp8266_arm2_20260817_130503": "CLIPPED — probe declared 1x, was 10x",
    "esp8266_arm2_20260817_130930": "PINNED at window edge — same cause",
    "esp8266_arm2_20260817_134239": "PROBE NOT ACROSS SHUNT — median 0",
}

ARM_NAME = {
    1: "WiFi off (floor)",
    2: "associated idle, power-save ON",
    3: "associated idle, power-save OFF",
    4: "send + 500 ms wait, power-save ON",
    5: "send + 500 ms wait, power-save OFF",
}


def load(f):
    d = np.load(f)
    v = d["shunt_v"].astype(float)
    if np.median(v) < -0.002:            # same polarity fix the analyser applies
        v = -v
    R = float(d["shunt_ohms"]); vs = float(d["v_supply"])
    ma = v / R * 1000.0
    t = d["t"].astype(float); t = t - t[0]
    trim = int(0.02 * len(ma))           # drop RUN/STOP edge effects
    if trim:
        ma, t = ma[trim:-trim], t[trim:-trim]
    return t, ma, int(d["arm"]), R, vs


def panel(ax, t, ma, title, zoom=None):
    ax.plot(t, ma, lw=0.35, color="#1f4e79")
    m = ma.mean()
    ax.axhline(m, color="#c00000", lw=1.2, ls="--",
               label=f"mean {m:.2f} mA")
    ax.axhline(np.percentile(ma, 10), color="#7f7f7f", lw=0.9, ls=":",
               label=f"floor {np.percentile(ma,10):.2f} mA")
    ax.set_xlabel("time (s)"); ax.set_ylabel("current (mA)")
    ax.set_title(title, fontsize=9)
    ax.legend(fontsize=7, loc="upper right")
    ax.grid(alpha=0.25, lw=0.4)
    if zoom:
        ax.set_xlim(*zoom)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--outdir", default=os.path.join(HERE, "figures"))
    ap.add_argument("--dpi", type=int, default=200)
    args = ap.parse_args()
    os.makedirs(args.outdir, exist_ok=True)

    files = sorted(glob.glob(os.path.join(HERE, "devices", "*", "results",
                                          "scope", "*_arm*.npz")))
    if not files:
        raise SystemExit("no .npz records found under devices/*/results/scope/")

    per_device = {}
    for f in files:
        stem = os.path.splitext(os.path.basename(f))[0]
        device = f.split(os.sep)[-4]        # devices/<device>/results/scope/x.npz
        t, ma, arm, R, vs = load(f)
        bad = FAILED.get(stem)

        fig, axes = plt.subplots(2, 1, figsize=(7.2, 5.0))
        head = f"{device}  arm {arm} — {ARM_NAME.get(arm,'?')}"
        if bad:
            head += f"\n*** INVALID: {bad} ***"
        panel(axes[0], t, ma, f"{head}\nfull record, {t[-1]:.1f} s "
                              f"(shunt {R} Ω, {vs} V)")
        mid = t[len(t)//2]
        panel(axes[1], t, ma, "zoom: 1.5 s window", zoom=(mid, mid + 1.5))
        fig.tight_layout()
        # the stem already carries the device, so the figure name matches its source
        out = os.path.join(args.outdir, f"{stem}.png")
        fig.savefig(out, dpi=args.dpi); plt.close(fig)
        print(f"{'SKIP-INVALID' if bad else 'ok':13} {out}")

        if not bad:
            per_device.setdefault(device, {})[arm] = (t, ma)

    # One comparison figure per device: arms on shared axes, valid records only.
    for device, arms in per_device.items():
        fig, ax = plt.subplots(figsize=(7.2, 4.2))
        colours = {1:"#7f7f7f", 2:"#1f4e79", 3:"#c55a11", 4:"#c00000", 5:"#548235"}
        for arm in sorted(arms):
            t, ma = arms[arm]
            mid = t[len(t)//2]
            sel = (t >= mid) & (t <= mid + 2.0)
            ax.plot(t[sel] - mid, ma[sel], lw=0.5, color=colours.get(arm),
                    label=f"arm {arm}: {ARM_NAME.get(arm,'')} — mean {ma.mean():.1f} mA")
        ax.set_xlabel("time (s)"); ax.set_ylabel("current (mA)")
        ax.set_title(f"{device} — ACK-wait arms, 2 s window", fontsize=10)
        ax.legend(fontsize=7); ax.grid(alpha=0.25, lw=0.4)
        fig.tight_layout()
        out = os.path.join(args.outdir, f"compare_{device}.png")
        fig.savefig(out, dpi=args.dpi); plt.close(fig)
        print(f"{'ok':13} {out}")


if __name__ == "__main__":
    main()
