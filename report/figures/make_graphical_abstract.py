"""Graphical abstract for IEEE Sensors Journal submission (mandatory).

One landscape panel that carries the whole study to a reader who has not read it:
encode -> send without waiting -> lose packets -> compute the statistic on the
survivors with no decoder, and the two costs that were metered.
All numbers are the measured ones.

Artifact component: report/figures/.
Input:   none read programmatically.  The two headline figures on the panel are
         transcribed from the hardware results and must be kept in step with them
         by hand:
           "encoding a block: 0.37 - 12.5 uJ"
               <- ../../results/encoder-energy/devices/*/results/*runB_energy.txt
           "one avoided ACK wait: 42 - 195 mJ"
               <- ../../results/ackwait-energy/devices/esp8266/results/results_esp8266_ackwait.txt
         If either result is re-measured, edit the strings below.
Output:  <artifact root>/report/figures-out/graphical_abstract.png       (1200x675, 100 dpi)
         <artifact root>/report/figures-out/graphical_abstract_300dpi.png
Invoke:  py -3 make_graphical_abstract.py     (needs matplotlib only)
"""
import os
import pathlib

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch

INK = "#202124"
MUTED = "#5f6368"
BLUE_F, BLUE_E = "#e8f0fe", "#1a56db"
GREEN_F, GREEN_E = "#e6f4ea", "#137333"
RED_F, RED_E = "#fdece8", "#d93025"
SURF = "white"

plt.rcParams.update({"font.family": "DejaVu Sans"})

W, H = 12.0, 6.75                      # 16:9, renders 1200x675 at 100 dpi
fig = plt.figure(figsize=(W, H))
ax = fig.add_axes([0, 0, 1, 1])
ax.set_xlim(0, W); ax.set_ylim(H, 0); ax.axis("off")
ax.set_facecolor(SURF)


def box(x, y, w, h, title, sub, fc, ec, ts=15, ss=11.5):
    ax.add_patch(FancyBboxPatch((x, y), w, h,
                                boxstyle="round,pad=0.10,rounding_size=0.14",
                                fc=fc, ec=ec, lw=2.0))
    ax.text(x + w / 2, y + h * 0.36, title, ha="center", va="center",
            fontsize=ts, fontweight="bold", color=INK)
    if sub:
        ax.text(x + w / 2, y + h * 0.70, sub, ha="center", va="center",
                fontsize=ss, color=MUTED, linespacing=1.45)


def arrow(x1, y1, x2, y2, color=MUTED, lw=2.4):
    ax.add_patch(FancyArrowPatch((x1, y1), (x2, y2), arrowstyle="-|>",
                                 mutation_scale=20, lw=lw, color=color,
                                 shrinkA=0, shrinkB=0))


# ---- headline -------------------------------------------------------------
ax.text(W / 2, 0.62, "Statistics without reconstruction",
        ha="center", va="center", fontsize=21, fontweight="bold", color=INK)
ax.text(W / 2, 1.30,
        "The gateway device needs a statistic, not the waveform — so it never runs a decoder",
        ha="center", va="center", fontsize=13, color=MUTED)

# ---- pipeline -------------------------------------------------------------
y, h = 2.05, 1.95
box(0.35, y, 3.05, h, "SENSOR NODE",
    "16 samples → 32 tight-frame\ncoefficients, sent in 8 packets\nfire-and-forget, no acknowledgement",
    BLUE_F, BLUE_E)
box(4.20, y, 2.35, h, "LOSSY CHANNEL",
    "whole packets\nvanish", RED_F, RED_E)
box(7.35, y, 4.30, h, "GATEWAY DEVICE",
    "adds the squares of whatever arrived\n"
    r"$\hat{E}=\frac{m}{As}\,\|y_S\|^2$" "\n17 MACs, no matrix inversion",
    GREEN_F, GREEN_E)
arrow(3.40, y + h / 2, 4.20, y + h / 2, BLUE_E)
arrow(6.55, y + h / 2, 7.35, y + h / 2, RED_E)

# ---- what it delivers -----------------------------------------------------
ax.text(0.35, 4.55, "WHAT IT DELIVERS", fontsize=12, fontweight="bold", color=INK)
for i, (k, v) in enumerate([
        ("Unbiased", "exact error law, matched to 0.71 %"),
        ("Pattern-blind", "worst loss pattern 24.4 % vs 23.1 % typical"),
        ("Always defined", "still answers where a decoder cannot run")]):
    ax.text(0.35, 5.10 + i * 0.52, "▪  " + k + " — " + v,
            fontsize=12.5, color=MUTED, va="center")

# ---- measured cost --------------------------------------------------------
ax.add_patch(FancyBboxPatch((7.05, 4.30), 4.60, 2.10,
                            boxstyle="round,pad=0.10,rounding_size=0.14",
                            fc="#f8f9fa", ec=MUTED, lw=1.6))
ax.text(9.35, 4.78, "MEASURED ON HARDWARE", ha="center", fontsize=12,
        fontweight="bold", color=INK)
ax.text(9.35, 5.42, "encoding a block:  0.37 – 12.5 µJ",
        ha="center", fontsize=13, color=GREEN_E, fontweight="bold")
ax.text(9.35, 5.98, "one avoided ACK wait:  42 – 195 mJ",
        ha="center", fontsize=13, color=BLUE_E, fontweight="bold")
ax.text(9.35, 6.42, "the radio, not the arithmetic, holds the joules",
        ha="center", fontsize=11, color=MUTED, style="italic")

# Absolute, derived from this file's location, so the PNG lands in the paper tree
# whatever directory the script is invoked from.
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

ROOT = _artifact_root(pathlib.Path(__file__).resolve().parent)
_MS = pathlib.Path(os.environ.get("TIGHT_FRAME_PAPER")
                   or ROOT.parent / "paper")
FIGDIR = _MS / "v8_figures" if _MS.is_dir() else ROOT / "report" / "figures-out"
FIGDIR.mkdir(parents=True, exist_ok=True)
out = FIGDIR / "graphical_abstract.png"
fig.savefig(out, dpi=100, facecolor=SURF, bbox_inches=None)
fig.savefig(FIGDIR / "graphical_abstract_300dpi.png", dpi=300, facecolor=SURF)
print("wrote", out)
