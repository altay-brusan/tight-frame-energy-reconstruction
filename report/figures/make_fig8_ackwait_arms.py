"""Fig. 8 -- the five acknowledgement-wait arms, on two Wi-Fi system-on-chips.

WHY THIS SCRIPT EXISTS
----------------------
Like Fig. 7, the PNG this replaces was rendered on 14 Aug from estimates taken
before the arms were measured.  It showed ONE chip where the study reports two,
and every ESP8266 value in it disagreed with Table IV: 26 against 20 mA at the
floor, 78 against 74.00 idling with power save off, 45 against 40.84 waiting.
It also quoted "approximately 195 mJ per wait" where the measurement gives 188.

Numbers are PARSED from the two arm files so the figure cannot drift from the
table again.  A chip whose five arms do not all parse is a hard failure.

Input:   ../../results/ackwait-energy/devices/esp8266/results/arms_2026-08-17.txt
         ../../results/ackwait-energy/devices/esp32/results/arms_2026-08-17.txt
Output:  <artifact root>/report/figures-out/F8_ackwait_arms.png   (where FIGMAP looks)
Invoke:  py -3 make_fig8_ackwait_arms.py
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
OUT = _MS / "v4_figures" if _MS.is_dir() else CODE / "report" / "figures-out"
OUT.mkdir(parents=True, exist_ok=True)

SOURCES = [
    ("ESP8266", CODE / "results/ackwait-energy/devices/esp8266/results/arms_2026-08-17.txt"),
    ("ESP32",   CODE / "results/ackwait-energy/devices/esp32/results/arms_2026-08-17.txt"),
]

INK, MUTED, LIGHT = "#202124", "#5f6368", "#9aa0a6"
GRID, SURF = "#dcdfe3", "#ffffff"
# blue against orange: the pair that survives both CVD and normal-vision floors.
CHIP_C = ["#1a56db", "#e8710a"]

plt.rcParams.update({
    "font.family": "DejaVu Sans",
    "font.size": 7,
    "axes.linewidth": 0.7,
    "savefig.facecolor": SURF,
    "figure.facecolor": SURF,
})

W = 3.5
VOLTS = 5.00
WINDOW_S = 0.5

ARM_LABEL = {
    1: "radio off",
    2: "associated idle,\npower save on",
    3: "associated idle,\npower save off",
    4: "wait,\npower save on",
    5: "wait,\npower save off",
}


def parse_arms(path):
    """Take the first 'N  <state>  <current> mA' row for each arm 1..5."""
    found = {}
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        m = re.match(r"^\s*([1-5])\s{2,}\S.*?([\d]+(?:\.[\d]+)?)\s*mA", line)
        if not m:
            continue
        arm = int(m.group(1))
        if arm not in found:
            found[arm] = float(m.group(2))
    return found


data = {}
for chip, path in SOURCES:
    if not path.exists():
        sys.exit("missing results file: %s" % path)
    arms = parse_arms(path)
    absent = [a for a in range(1, 6) if a not in arms]
    if absent:
        sys.exit("%s: arms %s did not parse from %s" % (chip, absent, path.name))
    data[chip] = arms

# ------------------------------------------------------------------ drawing --
fig = plt.figure(figsize=(W, 2.55))
ax = fig.add_axes([0.325, 0.145, 0.66, 0.775])

arms = list(range(1, 6))
y = np.arange(len(arms))[::-1]          # arm 1 at the top
bh = 0.36

for ci, (chip, _) in enumerate(SOURCES):
    vals = [data[chip][a] for a in arms]
    pos = y + (0.5 - ci) * bh
    ax.barh(pos, vals, bh * 0.9, color=CHIP_C[ci], edgecolor=INK,
            linewidth=0.4, label=chip, zorder=3)
    for py, v in zip(pos, vals):
        ax.annotate("%.5g" % v, (v, py), textcoords="offset points",
                    xytext=(2.5, 0), ha="left", va="center",
                    fontsize=5.6, color=MUTED, zorder=4)

ax.set_yticks(y)
ax.set_yticklabels([ARM_LABEL[a] for a in arms], fontsize=6.0, color=INK)
ax.set_xlabel("node current at %.2f V  (mA)" % VOLTS, fontsize=7,
              color=INK, labelpad=2)
ax.set_xlim(0, 168)
ax.tick_params(axis="x", labelsize=6.4, colors=MUTED, length=2.4, pad=1.6)
ax.tick_params(axis="y", length=0, pad=2.5)
ax.xaxis.grid(True, color=GRID, linewidth=0.55, zorder=0)
ax.set_axisbelow(True)
for side in ("top", "right"):
    ax.spines[side].set_visible(False)
for side in ("left", "bottom"):
    ax.spines[side].set_color(LIGHT)

# upper right: the only quadrant no bar reaches into.  Lower right collides
# with the longest bar's value label.
ax.legend(loc="upper right", frameon=False, fontsize=6.2, ncol=1,
          handlelength=1.2, handletextpad=0.5, labelspacing=0.28,
          borderaxespad=0.2)

path = OUT / "F8_ackwait_arms.png"
fig.savefig(path, dpi=300, facecolor=SURF)
plt.close(fig)

print("wrote %s" % path)
print("  %-34s %10s %10s" % ("arm", SOURCES[0][0], SOURCES[1][0]))
for a in arms:
    lab = ARM_LABEL[a].replace("\n", " ")
    e8, e3 = data["ESP8266"][a], data["ESP32"][a]
    print("  %-34s %8.2f mA %8.2f mA   (%5.0f / %5.0f mJ over %.0f ms)"
          % (lab, e8, e3, e8 * VOLTS * WINDOW_S, e3 * VOLTS * WINDOW_S,
             WINDOW_S * 1e3))
