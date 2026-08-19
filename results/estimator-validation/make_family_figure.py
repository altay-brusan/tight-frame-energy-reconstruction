"""Does the closed-form error law survive contact with structured and real signals?

Two figures: the synthetic corpora (Fig. 6) and the recorded bearing conditions
(Fig. 7). They were one chart until 19 Aug 2026, when the IEEE page limit stopped
being the binding constraint -- they answer two different questions and the
application half was buried inside the validation half.

Panel (a) overlays the measured packet-level relative RMS error of the
decode-free estimator, for ten signal families, on the SINGLE closed-form curve
sqrt(2(n-1)(m-s)/((n+2) s (m-1))), which is Eq. (12) of the draft.  Panel
(b) is the residual: measured / predicted, one number per family, which is
exactly constant in s (see SIGNAL_FAMILY_VALIDATION.md) and is therefore the
whole of the family effect.

Every number is read from claim3_parseval_results*.json; nothing is recomputed.

Palette: the v8 figure palette (make_frame_figures.py) with amber #b26000 added for
the real-data group.  The categorical pair blue/amber was checked with the dataviz
validator: PASS on all six checks, CVD dE 30.1 (protan) / 25.0 (tritan), normal
dE 34.8.  The v8 file's green would have failed tritan at dE 6.9, so it is not
used here.  Group identity is carried by marker shape as well as hue, and every
row in panel (b) is directly labelled, so nothing depends on colour alone.

Artifact component: results/estimator-validation/.  It lives beside the validation
script rather than in report/figures/ because it renders nothing but that script's
own output -- it is the estimator experiment's figure, not a paper diagram.

Input:   results/claim3_parseval_results*.json -- one per signal family, produced
         by claim3_parseval_validation.py.  All ten must exist first:
             py -3 claim3_parseval_validation.py
             py -3 claim3_parseval_validation.py --signals corpus --family white
             ... (smooth, step, ar1)
             py -3 claim3_parseval_validation.py --signals cwru --family all
             ... (normal, inner_race, ball, outer_race)
Output:  error_vs_survivors_synthetic.png  (Fig. 6) and
         error_vs_survivors_bearing.png    (Fig. 7), into the paper figures
         directory; build_ieee.py picks both up from there.
Invoke:  py -3 make_family_figure.py
"""
import json
import math
import os
import pathlib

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

HERE = pathlib.Path(__file__).resolve().parent          # results/estimator-validation/
ROOT = _artifact_root(HERE)                             # the artifact root
RESULTS = HERE / "results"
# Figures go into the paper tree: paper/build_ieee.py assembles the manuscript from
# paper/figures/, so that is where every rendering script writes.
_MS = pathlib.Path(os.environ.get("TIGHT_FRAME_PAPER")
                   or ROOT.parent / "paper")
OUT = _MS / "figures" if _MS.is_dir() else ROOT / "report" / "figures-out"
OUT.mkdir(parents=True, exist_ok=True)

n, m, P, g = 16, 32, 8, 4
r = m / n

# --------------------------------------------------------------------- palette
INK, MUTED, LIGHT = "#202124", "#5f6368", "#9aa0a6"
BLUE, AMBER = "#1a56db", "#b26000"

# One colour and one marker per family, so a single trace can be followed
# through panel (a). The hues are the validated categorical order and pass
# every check on this surface (worst adjacent CVD dE 9.1, protan); marker
# shape repeats the identity without colour, for greyscale print.
SERIES = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4"]
MARKERS = ["o", "s", "^", "D", "v"]
GRID, SURF, BAND = "#dcdfe3", "#ffffff", "#f1f3f4"
LAW = "#8e949c"

plt.rcParams.update({
    "font.family": "DejaVu Sans",
    "font.size": 7,
    "axes.linewidth": 0.7,
    "savefig.facecolor": SURF,
    "figure.facecolor": SURF,
})
W = 3.5                                        # IEEE single-column width, inches

# ------------------------------------------------------------------ the data
FAMILIES = [
    # tag, short label, group
    ("gaussian",         "i.i.d. Gaussian",   "syn"),
    ("corpus_white",     "white",             "syn"),
    ("corpus_smooth",    "smooth (low-pass)", "syn"),
    ("corpus_step",      "step (piecewise)",  "syn"),
    ("corpus_ar1",       "AR(1), $\\rho$=0.9", "syn"),
    ("cwru_all",         "all conditions",    "real"),
    ("cwru_normal",      "normal baseline",   "real"),
    ("cwru_inner_race",  "inner race",        "real"),
    ("cwru_ball",        "ball",              "real"),
    ("cwru_outer_race",  "outer race",        "real"),
]


def load(tag):
    p = (RESULTS / "claim3_parseval_results.json" if tag == "gaussian"
         else RESULTS / f"claim3_parseval_results_{tag}.json")
    return json.loads(p.read_text())


DATA = {t: load(t) for t, _, _ in FAMILIES}

# packet-level: s = 4, 8, ..., 32; drop s = 32 (no erasure, error identically 0)
S_PKT = np.array([row["s"] for row in DATA["gaussian"]["packet_level"]][:-1], float)


def curve(tag):
    return np.array([100 * row["rel_rms"]
                     for row in DATA[tag]["packet_level"]][:-1])


def _law_at(s):
    """Eq. (12) itself, at survivor count s."""
    return math.sqrt(2 * (n - 1) * (m - s) / ((n + 2) * s * (m - 1)))


def ratio(tag):
    """Measured error over the LAW, Eq. (12).

    Referenced to the law itself and NOT to its exact counterpart, Eq. (10)
    evaluated on the enumerated patterns.  The two differ by 0.548 % at this
    geometry, so which one the residual is taken against has to be stated: the
    axis says "law", so the law is what it divides by.  Until 19 Aug 2026 this
    divided by rel_rms_exact while the axis and the manuscript both said "law",
    which is the conflation the v15 referee round closed.
    """
    rows = DATA[tag]["packet_level"][:-1]
    v = [row["rel_rms"] / _law_at(row["s"]) for row in rows]
    assert max(v) - min(v) < 1e-9, tag         # constant in s, exactly
    return float(v[0])


ss = np.linspace(3.6, m, 400)
law = np.array([100 * math.sqrt(2 * ((1 + (n - 1) * (m - s) / (s * (m - 1))) - 1)
                                / (n + 2)) for s in ss])

# ==================================================================== figures
#
# TWO figures, not one. Until 19 Aug 2026 all ten families shared a single chart
# because the IEEE page limit left no room for a second one. They answer two
# different questions, and fusing them buried the second inside the first:
#
#   Fig. 6  the synthetic corpora    -- does the closed-form law survive contact
#                                       with signal statistics? A validation claim.
#   Fig. 7  the CWRU bearing set     -- what does an installation actually get?
#                                       The application claim.
#
# Both are rendered by one function against the same JSONs, so the two cannot
# drift apart in axes, scaling or palette.

SYNTHETIC = [f for f in FAMILIES if f[2] == "syn"]
RECORDED = [f for f in FAMILIES if f[2] == "real"]


def render(families, path, head_a, head_b, group_label):
    """One figure for one group of families. Nothing here is recomputed.

    Colour and marker are bound to the family by its position in `families`, not
    by its rank in panel (b): that panel sorts by ratio, and a sort must never
    repaint the series it reorders.
    """
    style = {tag: (SERIES[i], MARKERS[i]) for i, (tag, _l, _g) in enumerate(families)}
    fig = plt.figure(figsize=(W, 2.80))
    ax = fig.add_axes([0.150, 0.590, 0.835, 0.350])
    bx = fig.add_axes([0.335, 0.150, 0.650, 0.270])

    # --------------------------------------------- panel (a): law vs measured
    ax.set_facecolor(SURF)
    ax.plot(ss, law, color=LAW, lw=4.4, solid_capstyle="round", zorder=2,
            label="closed-form law  "
            r"$\sqrt{\frac{2\,(n-1)\,(m-s)}{(n+2)\,s\,(m-1)}}$")
    for tag, lab, _grp in families:
        col, mk = style[tag]
        ax.plot(S_PKT, curve(tag), color=col, lw=0.85, zorder=3,
                marker=mk, ms=2.6, mfc=SURF, mew=0.7, label=lab)

    ax.set_xlim(2.6, 33.6)
    ax.set_ylim(0, 78)
    ax.set_xticks([4, 8, 12, 16, 20, 24, 28, 32])
    ax.set_yticks([0, 20, 40, 60])
    ax.set_xlabel("surviving coefficients  $s$", fontsize=7, color=INK, labelpad=2)
    ax.set_ylabel(r"rel. RMS error of $\hat{E}$  (%)", fontsize=7, color=INK,
                  labelpad=2)
    ax.tick_params(labelsize=6.4, colors=MUTED, length=2.4, pad=1.8)
    ax.grid(axis="y", color=GRID, lw=0.6)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(LIGHT)
    leg = ax.legend(loc="upper right", fontsize=5.0, frameon=False, ncol=2,
                    handlelength=1.2, borderaxespad=0.0, labelspacing=0.26,
                    handletextpad=0.4, columnspacing=0.8,
                    bbox_to_anchor=(1.005, 1.045))
    for t in leg.get_texts():
        t.set_color(INK)
    # aligned with the axes, not the figure edge: the y-axis label is nearly as
    # tall as this panel and collides with a heading set at x = 0.015
    fig.text(0.150, 0.952, head_a, fontsize=7, color=INK, ha="left", va="bottom")

    # ------------------------------------- panel (b): the residual, measured/law
    bx.set_facecolor(SURF)
    order = sorted(families, key=lambda f: ratio(f[0]))
    ys = np.arange(len(order))[::-1]
    bx.axvspan(0.90, 1.10, color=BAND, zorder=0, lw=0)
    bx.axvline(1.0, color=LIGHT, lw=0.8, ls=(0, (2.4, 1.8)), zorder=1)
    for y, (tag, lab, _grp) in zip(ys, order):
        col, mk = style[tag]
        v = ratio(tag)
        bx.plot([1.0, v], [y, y], color=col, lw=0.9, zorder=2)
        bx.plot(v, y, marker=mk, ms=4.0, color=col, mfc=SURF, mew=1.1, zorder=3)

    bx.set_yticks(ys)
    bx.set_yticklabels([lab for _, lab, _ in order], fontsize=6.0)
    for tick, (tag, _l, _g) in zip(bx.get_yticklabels(), order):
        tick.set_color(style[tag][0])
    bx.set_ylim(-0.85, len(order) - 0.05)
    bx.set_xlim(0.845, 1.115)
    bx.set_xticks([0.85, 0.90, 0.95, 1.00, 1.05, 1.10])
    bx.set_xticklabels(["0.85", "0.90", "0.95", "1.00", "1.05", "1.10"])
    bx.set_xlabel("measured error  /  law", fontsize=7, color=INK, labelpad=2)
    bx.tick_params(axis="x", labelsize=6.4, colors=MUTED, length=2.4, pad=1.8)
    bx.tick_params(axis="y", length=0, pad=2.0)
    bx.grid(axis="x", color=GRID, lw=0.6)
    bx.set_axisbelow(True)
    for side in ("top", "right", "left"):
        bx.spines[side].set_visible(False)
    bx.spines["bottom"].set_color(LIGHT)
    fig.text(0.015, 0.455, head_b, fontsize=7, color=INK, ha="left", va="bottom")
    bx.text(0.852, -0.68, "law conservative", fontsize=5.6, color=MUTED, ha="left")
    bx.text(1.111, -0.68, "law optimistic", fontsize=5.6, color=MUTED, ha="right")
    bx.text(1.108, len(order) - 0.50, "shaded: $\\pm$10%", fontsize=5.6,
            color=MUTED, ha="right", va="center")

    fig.savefig(path, dpi=400)
    print("wrote", path)
    for tag, lab, _grp in order:
        print(f"  {lab:<20} ratio {ratio(tag):.4f}")
    return path


render(SYNTHETIC,
       OUT / "error_vs_survivors_synthetic.png",
       "(a)  one law, five synthetic families",
       "(b)  the whole family effect: one factor, the same at every $s$",
       "synthetic corpora")

render(RECORDED,
       OUT / "error_vs_survivors_bearing.png",
       "(a)  one law, recorded bearing vibration",
       "(b)  the whole condition effect: one factor, the same at every $s$",
       "CWRU bearing vibration")
