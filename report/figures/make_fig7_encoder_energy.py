"""Fig. 7 -- encoder energy per 16-sample block, five codecs on three builds.

WHY THIS SCRIPT EXISTS
----------------------
The PNG this replaces was rendered on 14 Aug and never regenerated.  It plotted
the run that both results files declare VOID: that run multiplied valid power
readings by cycle counts taken from a different build (the word-XOR checksum
firmware), and it predated phase 6 entirely, so it showed four codecs where the
study reports five.  Its bars disagreed with Table III by up to 2.5x.  A figure
that contradicts its own table is worse than a wrong number, because the
manuscript's closing claim is that every value is traceable to its record.

So the numbers are PARSED from the measurement files rather than typed here.
If a results file is re-measured, this figure follows it; if a file cannot be
parsed the script fails loudly rather than drawing something plausible.

Input:   ../../results/encoder-energy/devices/wb55-cortex-m4f/results/energy_2026-08-17.txt
         ../../results/encoder-energy/devices/bluepill-cortex-m3/results/energy_2026-08-17.txt
Output:  <artifact root>/report/figures-out/F7_encoder_energy.png   (where FIGMAP looks)
Invoke:  py -3 make_fig7_encoder_energy.py
"""
import os
import pathlib
import re
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

def _artifact_root(start):
    """The directory holding firmware/ and results/.

    That is the repository root -- `repo/` inside the author's project tree,
    the checkout root anywhere else. Located by marker rather than by counting parents, so moving this
    script one level up or down cannot silently redirect every path below.
    """
    for _p in (start, *start.parents):
        if (_p / "firmware").is_dir() and (_p / "results").is_dir():
            return _p
    raise SystemExit("cannot find the artifact root above " + str(start))

HERE = pathlib.Path(__file__).resolve().parent
CODE = _artifact_root(HERE)          # the artifact root
REPO = CODE.parent                   # the author tree above it, if any
_MS = pathlib.Path(os.environ.get("TIGHT_FRAME_PAPER") or REPO / "paper")
OUT = _MS / "figures" if _MS.is_dir() else CODE / "report" / "figures-out"
OUT.mkdir(parents=True, exist_ok=True)

WB55 = CODE / "results/encoder-energy/devices/wb55-cortex-m4f/results/energy_2026-08-17.txt"
BLUE_PILL = CODE / "results/encoder-energy/devices/bluepill-cortex-m3/results/energy_2026-08-17.txt"

# palette and page geometry follow make_frame_figures.py
INK, MUTED, LIGHT = "#202124", "#5f6368", "#9aa0a6"
GRID, SURF = "#dcdfe3", "#ffffff"
# an ordinal ramp: hardware float -> software float -> no FPU at all is an
# ordering, so a sequential scale carries meaning and stays CVD-safe.
BUILD_C = ["#86b6ef", "#3987e5", "#184f95"]
BUILD_T = [INK, "#ffffff", "#ffffff"]

plt.rcParams.update({
    "font.family": "DejaVu Sans",
    "font.size": 7,
    "axes.linewidth": 0.7,
    "savefig.facecolor": SURF,
    "figure.facecolor": SURF,
})

W = 3.5                                   # IEEE single-column width, inches

CODECS = [                                # order matches Table III
    ("frame_f32",  "frame\nfloat32"),
    ("frame_q15",  "frame\nQ15"),
    ("rs_8_4",     "RS(8,4)\nGF(256)"),
    ("rs_8_4_32b", "RS(8,4)\n32 B in"),
    ("repeat",     "repetition"),
]
BUILDS = ["Cortex-M4F, hardware FPU",
          "Cortex-M4F, software float",
          "Cortex-M3, no FPU"]


def parse_wb55(path):
    """Both float ABIs. Rows read: codec cycles t E_hard cycles t E_soft."""
    hard, soft = {}, {}
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        m = re.match(r"^\s*([a-z0-9_]+)\s+((?:[-\d.]+\s+){5}[-\d.]+)\s*$", line)
        if not m:
            continue
        tag, nums = m.group(1), m.group(2).split()
        if tag not in dict(CODECS):
            continue
        hard[tag], soft[tag] = float(nums[2]), float(nums[5])
    return hard, soft


def parse_bluepill(path):
    """Rows read: codec cycles t P E."""
    m3 = {}
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        m = re.match(r"^\s*([a-z0-9_]+)\s+((?:[-\d.]+\s+){3}[-\d.]+)\s*$", line)
        if not m:
            continue
        tag, nums = m.group(1), m.group(2).split()
        if tag not in dict(CODECS):
            continue
        m3[tag] = float(nums[3])
    return m3


hard, soft = parse_wb55(WB55)
m3 = parse_bluepill(BLUE_PILL)

missing = [t for t, _ in CODECS if not (t in hard and t in soft and t in m3)]
if missing:
    sys.exit("could not parse these codecs from the results files: %s" % missing)

series = [hard, soft, m3]

# ------------------------------------------------------------------ drawing --
fig = plt.figure(figsize=(W, 2.45))
ax = fig.add_axes([0.135, 0.235, 0.855, 0.60])

n_b = len(BUILDS)
bw = 0.26
x = np.arange(len(CODECS))

for bi, (blab, data) in enumerate(zip(BUILDS, series)):
    vals = [data[t] for t, _ in CODECS]
    pos = x + (bi - (n_b - 1) / 2) * bw
    ax.bar(pos, vals, bw * 0.92, color=BUILD_C[bi], edgecolor=INK,
           linewidth=0.4, label=blab, zorder=3)
    for px, v in zip(pos, vals):
        ax.annotate("%.4g" % v, (px, v), textcoords="offset points",
                    xytext=(0, 2.2), ha="center", va="bottom", rotation=90,
                    fontsize=5.0, color=MUTED, zorder=4)

ax.set_yscale("log")
ax.set_ylim(0.012, 900)
ax.set_ylabel("energy per 16-sample block  ($\\mu$J)", fontsize=7,
              color=INK, labelpad=2)
ax.set_xticks(x)
ax.set_xticklabels([lab for _, lab in CODECS], fontsize=6.2, color=INK)
ax.tick_params(axis="y", labelsize=6.4, colors=MUTED, length=2.4, pad=1.6)
ax.tick_params(axis="x", length=0, pad=2.5)
ax.yaxis.grid(True, color=GRID, linewidth=0.55, zorder=0)
ax.set_axisbelow(True)
for side in ("top", "right"):
    ax.spines[side].set_visible(False)
for side in ("left", "bottom"):
    ax.spines[side].set_color(LIGHT)

ax.legend(loc="lower center", bbox_to_anchor=(0.5, 1.005), ncol=1,
          frameon=False, fontsize=6.0, labelspacing=0.26,
          handlelength=1.25, handletextpad=0.5, borderaxespad=0.0)

path = OUT / "F7_encoder_energy.png"
fig.savefig(path, dpi=300, facecolor=SURF)
plt.close(fig)

print("wrote %s" % path)
print("  %-12s %10s %10s %10s" % ("codec", "M4F hard", "M4F soft", "M3"))
for t, _ in CODECS:
    print("  %-12s %10.4f %10.4f %10.4f" % (t, hard[t], soft[t], m3[t]))
