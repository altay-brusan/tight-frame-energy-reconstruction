"""Figure 1 — the CONVENTIONAL telemetry pipeline, drawn as the baseline.

Artifact component: report/figures/.

WHY THIS FIGURE EXISTS. The contribution is easiest to see against what it
replaces, so this figure draws the arrangement every reader already knows: the
sender digitizes and filters a block and publishes it, the channel drops
packets, and the gateway must run an erasure decoder and REBUILD THE WAVEFORM
before any statistic can be computed. The statistic sits at the end of that
chain, downstream of a reconstruction that exists only to serve it.

The next figure removes the middle of this chain. Read side by side, the
difference is which box the statistic hangs off.

LAYOUT. Two bands, sender above and gateway below, deliberately mirroring the
next figure so the pair reads as a set — and so that the aspect ratio survives
reduction to a 3.5 in IEEE column. A single wide row was tried first and set at
0.9 in tall, which made every label illegible.

Kept simpler than its sibling: no mathematics, no sub-labels, no colour beyond
what distinguishes the reconstruction step from the rest.

Output:  <artifact root>/report/figures-out/F1_conventional.png
Invoke:  py -3 make_fig1_conventional.py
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
GREY_F, GREY_E = "#f1f3f4", "#5f6368"
GREY = "#5f6368"
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 9})

fig, ax = plt.subplots(figsize=(11.2, 5.2))
ax.set_xlim(0, 112)
ax.set_ylim(0, 55)
ax.axis("off")


def box(x, y, w, h, title, fc=BLUE_F, ec=BLUE_E, tsize=11):
    ax.add_patch(FancyBboxPatch((x, y), w, h,
                                boxstyle="round,pad=0.6,rounding_size=1.2",
                                fc=fc, ec=ec, lw=1.7))
    ax.text(x + w / 2, y + h / 2, title, ha="center", va="center",
            fontsize=tsize, fontweight="bold", color="#202124")


def arrow(x1, y1, x2, y2, color=GREY, lw=1.9):
    ax.add_patch(FancyArrowPatch((x1, y1), (x2, y2), arrowstyle="-|>",
                                 mutation_scale=14, lw=lw, color=color,
                                 shrinkA=0, shrinkB=0))


def group(x, y, w, h, label, sub=""):
    ax.add_patch(Rectangle((x, y), w, h, fill=False, ec="#9aa0a6",
                           lw=1.3, ls=(0, (5, 3))))
    ax.text(x + 0.6, y + h + 1.8, label, fontsize=11.5, fontweight="bold",
            color="#202124", va="center")
    if sub:
        ax.text(x + 0.6 + len(label) * 2.05, y + h + 1.8, sub, fontsize=9.2,
                color=GREY, va="center")


# ---- sender band ------------------------------------------------------------
group(1, 34, 108, 15, "SENDER NODE", "  (waits for acknowledgements)")
ys, hs, w = 37, 9.5, 22
for i, t in enumerate(("Sense", "Filter", "Publish")):
    box(4 + i * 26, ys, w, hs, t)
    if i < 2:
        arrow(26 + i * 26, ys + hs / 2, 30 + i * 26, ys + hs / 2)

# ---- channel ----------------------------------------------------------------
arrow(93, ys, 93, 30.2, color=ORANGE_E)
box(79, 21, 28, 9, "Lossy channel", ORANGE_F, ORANGE_E, tsize=10.5)
ax.text(93, 25.5, "", ha="center")
ax.text(72, 25.5, "packet erasures", ha="right", va="center",
        fontsize=9.4, color=ORANGE_E)

# ---- gateway band -----------------------------------------------------------
group(1, 3, 108, 15, "GATEWAY DEVICE")
arrow(93, 21, 93, 18.2, color=ORANGE_E)
yg = 6
box(84, yg, 23, 9.5, "Collect")
arrow(84, yg + 4.75, 80, yg + 4.75)
box(57, yg, 23, 9.5, "Decode\n(e.g. RS)", tsize=10)
arrow(57, yg + 4.75, 53, yg + 4.75)
box(30, yg, 23, 9.5, "Rebuild\nwaveform", GREY_F, GREY_E, tsize=10)
arrow(30, yg + 4.75, 26, yg + 4.75)
box(3, yg, 23, 9.5, "Statistic", GREEN_F, GREEN_E)

ax.text(55, 0.6,
        "the statistic exists only after the waveform has been rebuilt,"
        " and only if enough packets arrived",
        ha="center", fontsize=9.6, color=ORANGE_E, style="italic")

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
out = _OUTDIR / "F1_conventional.png"
out.parent.mkdir(parents=True, exist_ok=True)
plt.savefig(out, dpi=300, bbox_inches="tight", facecolor="white")
print("wrote", out)
