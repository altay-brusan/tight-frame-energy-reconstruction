"""Figure 2: system diagram, the decode-free pipeline this study meters.

The v5 figure drew only the reconstruct path. In the reframed paper the
decode-free estimator is the headline, so the gateway now shows BOTH branches:
the estimator (always available, O(s), statistics) and the decode
(requires s >= n, O(n^2 s), waveform).

Artifact component: report/figures/.
Input:   none -- this is a hand-laid diagram, no data is read.  It is the one
         figure script that computes nothing; the labels are prose about the
         system, and the numbers they quote are stated in the manuscript.
Output:  <artifact root>/report/figures-out/F2_system.png  (Fig. 2; report/build/build_ieee.py FIGMAP)
Invoke:  py -3 make_fig2_system.py     (needs matplotlib only)
"""
import os
import pathlib

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch, Rectangle

BLUE_F, BLUE_E = "#e8f0fe", "#1a56db"
GREEN_F, GREEN_E = "#e6f4ea", "#137333"
ORANGE_F, ORANGE_E = "#fdece8", "#d93025"
GREY = "#5f6368"
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 9})

fig, ax = plt.subplots(figsize=(11.2, 5.6))
ax.set_xlim(0, 112); ax.set_ylim(0, 59); ax.axis("off")


def box(x, y, w, h, title, sub, fc, ec, tsize=10, ssize=10):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.6,rounding_size=1.2",
                                fc=fc, ec=ec, lw=1.6))
    ax.text(x + w / 2, y + h * 0.62, title, ha="center", va="center",
            fontsize=tsize, fontweight="bold", color="#202124")
    if sub:
        ax.text(x + w / 2, y + h * 0.26, sub, ha="center", va="center",
                fontsize=ssize, color=ec)


def arrow(x1, y1, x2, y2, color=GREY, lw=1.8, style="-|>"):
    ax.add_patch(FancyArrowPatch((x1, y1), (x2, y2), arrowstyle=style,
                                 mutation_scale=13, lw=lw, color=color,
                                 shrinkA=0, shrinkB=0))


def group(x, y, w, h, label, sub=""):
    ax.add_patch(Rectangle((x, y), w, h, fill=False, ec="#9aa0a6",
                           lw=1.3, ls=(0, (5, 3))))
    ax.text(x + 0.4, y + h + 1.3, label, fontsize=10.5, fontweight="bold",
            color="#202124", va="center")
    if sub:
        ax.text(x + 0.4 + len(label) * 1.18, y + h + 1.3, sub, fontsize=8.8,
                color=GREY, va="center")


# ---- node -----------------------------------------------------------------
group(1, 37, 108, 16.5, "NODE", " (battery-powered, transmit-only)")
xs, w, h, y = [4.0, 25.0, 46.0, 67.0, 88.0], 17, 8.6, 40.4
box(xs[0], y, w, h, "Sense", r"$x \in \mathbb{R}^{16}$", BLUE_F, BLUE_E)
box(xs[1], y, w, h, "Encode", r"$y = F^{\top}x \in \mathbb{R}^{32}$", BLUE_F, BLUE_E)
box(xs[2], y, w, h, "Quantize", "float32 / q15", BLUE_F, BLUE_E)
box(xs[3], y, w, h, "Bundle  $P=8$", r"stride $j$ mod 8", BLUE_F, BLUE_E)
box(xs[4], y, w, h, "MQTT PUBLISH", "QoS 0, no ACK", BLUE_F, BLUE_E)
for i in range(4):
    arrow(xs[i] + w, y + h / 2, xs[i + 1], y + h / 2)

# ---- channel --------------------------------------------------------------
arrow(xs[4] + w / 2, y, xs[4] + w / 2, 34.2, color=ORANGE_E)
box(78, 25, 28, 9, "Lossy channel", "packet erasures, rate $p$", ORANGE_F, ORANGE_E)
# The "dropped packets" label that used to sit here was removed with the two
# cross glyphs it annotated: on its own it floated unanchored in white space,
# and the channel box already states "packet erasures, rate p".

# ---- gateway --------------------------------------------------------------
group(1, 8.5, 108, 14.5, "GATEWAY DEVICE", " (mains-powered)")
arrow(92, 25, 92, 19.7, color=ORANGE_E)
box(74, 10, 32, 9.5, "Collect survivors",
    r"$S \subseteq \{1..32\},\; s = |S|$", GREEN_F, GREEN_E)

# estimator branch — the headline path
box(38, 10, 32, 9.5, "Decode-free estimate",
    r"$\hat{E} = \frac{m}{A s}\,\|y_S\|^2$   (17 MACs)", GREEN_F, GREEN_E)
arrow(74, 14.75, 70, 14.75, color=GREEN_E, lw=2.2)
box(3.5, 10, 31, 9.5, "STATISTICS  — any $s$",
    "energy, RMS, alarms", GREEN_F, GREEN_E)
arrow(38, 14.75, 34.5, 14.75, color=GREEN_E, lw=2.2)
ax.text(53.8, 20.4, "no inversion — defined below $s=n$", ha="center",
        fontsize=8.8, color=GREEN_E, fontweight="bold")


# No sentence is set inside the frame: the caption carries the explanation, and
# a figure that repeats its own caption cannot be relied on to match it.

plt.tight_layout()
# Absolute, derived from this file's location: the figure must land in the paper
# tree whatever directory the script is invoked from.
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
_OUTDIR = _MS / "v4_figures" if _MS.is_dir() else ROOT / "report" / "figures-out"
_OUTDIR.mkdir(parents=True, exist_ok=True)
out = _OUTDIR / "F2_system.png"
out.parent.mkdir(parents=True, exist_ok=True)
plt.savefig(out, dpi=300, bbox_inches="tight", facecolor="white")
print("wrote", out)
