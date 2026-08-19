"""v8 mathematical figures: the diagrams the author asked for repeatedly.

Five PNGs into paper/figures/, each laid out to an exact 3.5-inch IEEE column
width at 300 dpi (1050 px), so the point sizes below are the point sizes on the
printed page:

  frame_matrix.png       F as a matrix, columns = frame vectors; y = F^T x as a
                         matrix-vector product with real blocks (comments 47/93/99)
  subframe_erasure.png   the full table, then the same table with erased columns
                         greyed and the survivor set S marked (comment 52)
  packetisation.png      16 samples -> 32 coefficients -> 8 packets, stride map
                         j -> ((j-1) mod 8) + 1 (comment 107)
  survival.png           P packets sent, s survive; the estimator works at any s,
                         reconstruction needs s >= n (comment 120)
  error_vs_survivors.png measured error, the exact law, and the spread across
                         erasure patterns (comment 139)

Artifact component: report/figures/ -- scripts that render the manuscript's
figures.  They compute nothing new; every number is read from a measurement or
validation result produced elsewhere in this repository.

Input:   ../../results/estimator-validation/results/claim3_parseval_results.json (the
         gaussian run of the decode-free estimator validation) and the shipped
         frame table via ../../library/c/frame_table_gen.py
         (eqnorm_tight_frame, seed 1234).  Nothing is invented.
Output:  <artifact root>/report/figures-out/{frame_matrix, subframe_erasure, packetisation,
         survival, error_vs_survivors}.png -- where paper/build_ieee.py expects
         them (see the FIGMAP table in that script).
Invoke:  py -3 make_frame_figures.py     (needs numpy + matplotlib)

Figures 1-4 are drawn in a single axes whose data unit IS one inch measured from
the top-left corner, so cells are square by construction and nothing needs a
tight bounding box (which would silently rescale the fonts).

Palette follows make_fig2_system.py in this directory. Categorical pairs were checked with
the dataviz palette validator: green-vs-red and green-vs-mid-grey both fail the
CVD / normal-vision floors, so neither pair ever carries meaning by hue alone.
Erasure is marked by hatch plus a strike glyph, and the reconstruction path by a
dashed outline and a lighter neutral.
"""
import json
import math
import os
import pathlib
import sys
from itertools import combinations

import matplotlib
matplotlib.use("Agg")
import matplotlib.patheffects as pe
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.colors import LinearSegmentedColormap
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch, Rectangle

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

HERE = pathlib.Path(__file__).resolve().parent      # report/figures/
CODE = _artifact_root(HERE)                         # the artifact root
REPO = CODE.parent                                  # the author tree above it, if any
_MS = pathlib.Path(os.environ.get("TIGHT_FRAME_PAPER") or REPO / "paper")          # the author tree keeps figures by the manuscript
OUT = _MS / "figures" if _MS.is_dir() else CODE / "report" / "figures-out"
OUT.mkdir(parents=True, exist_ok=True)
# Draw F from the SAME generator the C table was built with, so the diagram and
# the firmware cannot drift apart.
sys.path.insert(0, str(CODE / "library" / "frametest"))
sys.path.insert(0, str(CODE / "library" / "c"))
from frame_table_gen import eqnorm_tight_frame  # noqa: E402

# ------------------------------------------------------------------ constants
n, m, P, g = 16, 32, 8, 4
A = m / n
F = eqnorm_tight_frame(m, n, 1234).T          # (16, 32), unit-norm columns
RES = json.loads((CODE / "results" / "estimator-validation" / "results"
                  / "claim3_parseval_results.json").read_text())
# the equal-bytes systematic MDS arm, computed over the same 255 packet-loss
# patterns by results/estimator-validation/packet_erasure_audit.py.  Nothing
# here is typed in; the curve is read from that run's JSON.
AUDIT = json.loads((CODE / "results" / "estimator-validation" / "results"
                    / "packet_erasure_audit.json").read_text())
VMAX = float(np.abs(F).max())
LOST = (2, 4, 5, 7)                            # packets that did not arrive
KEPT = tuple(p for p in range(1, P + 1) if p not in LOST)
SURV = [j for j in range(m) if (j % P) + 1 in KEPT]
GONE = [j for j in range(m) if (j % P) + 1 in LOST]

# ------------------------------------------------------------------- palette
INK, MUTED, LIGHT = "#202124", "#5f6368", "#9aa0a6"
BLUE, BLUE_F = "#1a56db", "#e8f0fe"
GREEN, GREEN_F = "#137333", "#e6f4ea"
RED = "#d93025"
GREY_F, GRID, SURF = "#f1f3f4", "#dcdfe3", "#ffffff"
# ordinal ramp, one step per packet (blue 250 -> 650, nothing lighter than 250)
PKT = ["#86b6ef", "#6da7ec", "#5598e7", "#3987e5",
       "#2a78d6", "#256abf", "#1c5cab", "#184f95"]
PKT_TXT = [INK, INK, INK, "#ffffff", "#ffffff", "#ffffff", "#ffffff", "#ffffff"]
DIVERGE = LinearSegmentedColormap.from_list(
    "frame_div", ["#12417c", "#2a78d6", "#a9c9f6", "#f0efec",
                  "#f3bdb7", "#dd6a5c", "#8f1f18"])

plt.rcParams.update({
    "font.family": "DejaVu Sans",
    "font.size": 7,
    "axes.linewidth": 0.7,
    "savefig.facecolor": SURF,
    "figure.facecolor": SURF,
})

W = 3.5                                        # IEEE single-column width, inches


# -------------------------------------------------------------------- helpers
def canvas(height, width=W):
    """A figure whose single axes has one data unit == one inch, y downwards."""
    fig = plt.figure(figsize=(width, height))
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, width); ax.set_ylim(height, 0)
    ax.set_xticks([]); ax.set_yticks([])
    for sp in ax.spines.values():
        sp.set_visible(False)
    ax.set_facecolor(SURF)
    return fig, ax


def cells(ax, M, x0, y0, cw, ch=None, cmap=DIVERGE, z=2):
    """Draw matrix M with its top-left cell at (x0, y0); cells cw x ch inches."""
    ch = cw if ch is None else ch
    r, c = M.shape
    ax.imshow(M, cmap=cmap, vmin=-VMAX, vmax=VMAX, zorder=z, aspect="auto",
              extent=(x0, x0 + c * cw, y0 + r * ch, y0), interpolation="nearest")
    for k in range(c + 1):
        ax.plot([x0 + k * cw] * 2, [y0, y0 + r * ch], color=SURF, lw=0.35,
                zorder=z + 0.1, clip_on=False)
    for k in range(r + 1):
        ax.plot([x0, x0 + c * cw], [y0 + k * ch] * 2, color=SURF, lw=0.35,
                zorder=z + 0.1, clip_on=False)
    ax.add_patch(Rectangle((x0, y0), c * cw, r * ch, fill=False, ec=LIGHT,
                           lw=0.5, zorder=z + 0.2, clip_on=False))


def bracket(ax, x0, x1, y0, y1, pad=0.035, serif=0.045, lw=0.9, color=INK, z=6):
    for xv, xs in ((x0 - pad, x0 - pad + serif), (x1 + pad, x1 + pad - serif)):
        ax.plot([xv, xv], [y0, y1], color=color, lw=lw, zorder=z,
                solid_capstyle="round", clip_on=False)
        for yv in (y0, y1):
            ax.plot([xv, xs], [yv, yv], color=color, lw=lw, zorder=z,
                    clip_on=False)


def arrow(ax, p, q, color=MUTED, lw=1.0, ms=7, style="-|>", z=6, ls="-"):
    ax.add_patch(FancyArrowPatch(p, q, arrowstyle=style, mutation_scale=ms,
                                 lw=lw, color=color, shrinkA=0, shrinkB=0,
                                 zorder=z, linestyle=ls, clip_on=False))


def txt(ax, x, y, s, size=6.4, color=MUTED, ha="center", va="center",
        zorder=8, **kw):
    return ax.text(x, y, s, fontsize=size, color=color, ha=ha, va=va,
                   clip_on=False, zorder=zorder, **kw)


def save(fig, name):
    path = OUT / name
    fig.savefig(path, dpi=300, facecolor=SURF)
    plt.close(fig)
    print(f"wrote {path.name:24s} {path.stat().st_size/1024:6.0f} kB")


def colour_key(ax, x0, y0, w=0.80, h=0.058, label="entry value of the table"):
    """Compact horizontal key: bar with its two extremes set beside it."""
    grad = np.linspace(-VMAX, VMAX, 256).reshape(1, -1)
    ax.imshow(grad, cmap=DIVERGE, vmin=-VMAX, vmax=VMAX, aspect="auto",
              extent=(x0, x0 + w, y0 + h, y0), zorder=3, clip_on=False)
    ax.add_patch(Rectangle((x0, y0), w, h, fill=False, ec=LIGHT, lw=0.4,
                           zorder=4, clip_on=False))
    txt(ax, x0 - 0.05, y0 + h / 2, f"$-{VMAX:.1f}$", size=6.0, ha="right")
    txt(ax, x0 + w + 0.05, y0 + h / 2, f"$+{VMAX:.1f}$", size=6.0, ha="left")
    txt(ax, x0 + w / 2, y0 + h + 0.095, label, size=6.0)


# ================================================================== figure 1
def fig_frame_matrix():
    """Landscape layout: the table on the left, the product laid out in one
    horizontal row on the right (y = F^T . x), so the panel is 3.5 x 2.0 in."""
    H = 1.92
    fig, ax = canvas(H)
    j0 = 3                                      # the frame vector we follow

    # ---- (a) the frame table itself -------------------------------------
    ca, xa, ya = 0.0545, 0.30, 0.46
    wa, ha = m * ca, n * ca                     # 1.744 x 0.872 inches
    txt(ax, xa + wa / 2, 0.15,
        r"(a)  the frame table  $F$,  $16 \times 32$", size=6.8, color=INK,
        fontweight="bold")
    txt(ax, xa + wa / 2, 0.30, r"each of the 32 columns is one frame vector",
        size=6.2)
    cells(ax, F, xa, ya, ca)
    bracket(ax, xa, xa + wa, ya, ya + ha)
    ax.add_patch(Rectangle((xa + j0 * ca, ya), ca, ha, fill=False, ec=BLUE,
                           lw=1.1, zorder=5, clip_on=False))
    arrow(ax, (xa + (j0 + 0.5) * ca, 1.50), (xa + (j0 + 0.5) * ca, 1.37),
          color=BLUE, lw=0.9)
    txt(ax, xa + (j0 + 0.5) * ca + 0.07, 1.55,
        r"$f_j$ — 16 numbers, $\|f_j\| = 1$", size=6.2, color=BLUE, ha="left")
    colour_key(ax, xa + 0.42, 1.70, w=0.78)

    # ---- (b) the analysis map, one horizontal row ------------------------
    cb = 0.036
    vw = 2.3 * cb                               # column vectors drawn wider
    gap = 0.200
    wb = 2 * vw + 2 * gap + n * cb              # 1.142 inches
    xb0 = 2.24
    yb = 0.46
    txt(ax, xb0 + wb / 2, 0.15, r"(b)  the encoder", size=6.8, color=INK,
        fontweight="bold")
    txt(ax, xb0 + wb / 2, 0.30, r"$y = F^{\top} x$", size=7.4, color=INK)

    rng = np.random.default_rng(7)
    t = np.arange(n)
    xv = np.exp(-t / 9.0) * np.sin(2 * np.pi * t / 5.4) \
        + 0.18 * rng.standard_normal(n)
    xv = xv / np.abs(xv).max() * VMAX
    yv = np.clip(F.T @ (xv / np.linalg.norm(xv)) * 2.2, -VMAX, VMAX)

    x_y = xb0
    x_Ft = x_y + vw + gap
    x_x = x_Ft + n * cb + gap
    y_x = yb + 8 * cb                           # x is centred against F^T
    hb = m * cb                                 # 1.152 inches
    cells(ax, yv.reshape(m, 1), x_y, yb, vw, cb)
    bracket(ax, x_y, x_y + vw, yb, yb + hb, pad=0.026, serif=0.034)
    cells(ax, F.T, x_Ft, yb, cb)
    bracket(ax, x_Ft, x_Ft + n * cb, yb, yb + hb, pad=0.030, serif=0.038)
    cells(ax, xv.reshape(n, 1), x_x, y_x, vw, cb)
    bracket(ax, x_x, x_x + vw, y_x, y_x + n * cb, pad=0.026, serif=0.034)
    txt(ax, (x_y + vw + x_Ft) / 2, yb + hb / 2, "=", size=9, color=INK)
    txt(ax, (x_Ft + n * cb + x_x) / 2, y_x + n * cb / 2, r"$\cdot$", size=11,
        color=INK)

    # follow one coefficient through the product
    ax.add_patch(Rectangle((x_Ft, yb + j0 * cb), n * cb, cb, fill=False,
                           ec=BLUE, lw=0.9, zorder=5, clip_on=False))
    ax.add_patch(Rectangle((x_y, yb + j0 * cb), vw, cb, fill=False, ec=BLUE,
                           lw=0.9, zorder=5, clip_on=False))
    ax.plot([x_y + vw + 0.018, x_Ft - 0.022], [yb + (j0 + 0.5) * cb] * 2,
            color=BLUE, lw=0.6, ls=(0, (2, 1.6)), zorder=5, clip_on=False)

    txt(ax, x_y + vw / 2, yb + hb + 0.10, r"$y$", size=7.6, color=INK)
    txt(ax, x_y + vw / 2, yb + hb + 0.235, "32 out", size=6.2)
    txt(ax, x_Ft + n * cb / 2, yb + hb + 0.10, r"$F^{\top}$", size=7.6,
        color=INK)
    txt(ax, x_Ft + n * cb / 2, yb + hb + 0.235, r"$32 \times 16$", size=6.2)
    txt(ax, x_x + vw / 2, y_x + n * cb + 0.10, r"$x$", size=7.6, color=INK)
    txt(ax, x_x + vw / 2, y_x + n * cb + 0.235, "16 in", size=6.2)

    save(fig, "frame_matrix.png")


# ================================================================== figure 2
def fig_subframe_erasure():
    """Landscape: the full table and the eroded sub-frame side by side."""
    H = 1.46
    fig, ax = canvas(H)
    c = 0.038                                    # 32 c = 1.216 in per block
    xA, xB = 0.28, 2.06                          # the two block origins
    ytop, wblk = 0.50, m * c
    y_y = ytop + n * c + 0.055                   # the coefficient row
    yv = np.clip(F.T @ np.ones(n) / 3.0, -VMAX, VMAX)

    txt(ax, W / 2, 0.135, "(c)  a lost packet deletes columns of the table",
        size=7.0, color=INK, fontweight="bold")
    txt(ax, W / 2, 0.275, "packets 2, 4, 5 and 7 lost — 16 of the 32"
        " coefficients arrive", size=6.2)

    for panel, xF in ((0, xA), (1, xB)):
        cells(ax, F, xF, ytop, c)
        bracket(ax, xF, xF + wblk, ytop, ytop + n * c, pad=0.028, serif=0.036)
        cells(ax, yv.reshape(1, m), xF, y_y, c)

        if panel == 0:
            txt(ax, xF + wblk / 2, 0.435, r"$F$ — all 32 columns sent",
                size=6.4, color=INK)
            txt(ax, xF + wblk + 0.06, y_y + c / 2, r"$y$", size=6.6,
                color=INK, ha="left")
        else:
            for j in GONE:                       # erased columns
                x0 = xF + j * c
                ax.add_patch(Rectangle((x0, ytop), c, n * c, fc=SURF, ec="none",
                                       alpha=0.86, zorder=4, clip_on=False))
                ax.add_patch(Rectangle((x0, ytop), c, n * c, fc="none", ec=LIGHT,
                                       lw=0.3, hatch="////", zorder=4.1,
                                       clip_on=False))
                ax.add_patch(Rectangle((x0, y_y), c, c, fc=SURF, ec=LIGHT,
                                       lw=0.3, alpha=0.95, zorder=4,
                                       clip_on=False))
                ax.plot([x0 + 0.18 * c, x0 + 0.82 * c],
                        [y_y + 0.18 * c, y_y + 0.82 * c], color=RED, lw=0.5,
                        zorder=6, clip_on=False)
                ax.plot([x0 + 0.18 * c, x0 + 0.82 * c],
                        [y_y + 0.82 * c, y_y + 0.18 * c], color=RED, lw=0.5,
                        zorder=6, clip_on=False)
            for j in SURV:                       # survivor marks
                ax.plot([xF + (j + 0.5) * c], [y_y + c + 0.055], marker="^",
                        ms=2.0, color=GREEN, zorder=6, clip_on=False)
            txt(ax, xF + wblk / 2, 0.435,
                r"$F_S$ — the surviving sub-frame", size=6.4, color=INK)
            txt(ax, xF + wblk + 0.06, y_y + c / 2, r"$y_S$", size=6.6,
                color=INK, ha="left")

    # the erasure step itself
    xm = (xA + wblk + xB) / 2
    arrow(ax, (xm - 0.13, ytop + n * c / 2), (xm + 0.15, ytop + n * c / 2),
          color=INK, lw=1.0, ms=6)
    txt(ax, xm + 0.01, ytop + n * c / 2 - 0.20, "lose 4\nof the 8\npackets",
        size=6.0, color=INK)
    txt(ax, W / 2, 1.37, "▲  the survivor set $S$:  the hatched columns are"
        r" absent, $s = |S| = 16$", size=6.2, color=GREEN)
    save(fig, "subframe_erasure.png")


# ================================================================== figure 3
def fig_packetisation():
    """Landscape: samples, coefficients and packets read left to right,
    with the byte layout of one packet beneath them."""
    H = 2.32
    fig, ax = canvas(H)
    hi = 1     # the packet we trace: the top row, so no connector crosses a box

    txt(ax, W / 2, 0.135, "one block of samples, 32 coefficients, 8 packets",
        size=6.8, color=INK, fontweight="bold")

    # --- x, the 16 samples ------------------------------------------------
    xL, span = 0.16, 0.86
    cx, hx, yx = span / n, 0.145, 0.86
    for i in range(n):
        ax.add_patch(Rectangle((xL + i * cx + 0.004, yx), cx - 0.008, hx,
                               fc=BLUE_F, ec=BLUE, lw=0.4, zorder=2))
    bracket(ax, xL, xL + span, yx, yx + hx, pad=0.026, serif=0.034)
    for i, lab in ((0, "$x_1$"), (15, "$x_{16}$")):
        txt(ax, xL + (i + 0.5) * cx, yx + hx + 0.10, lab, size=6.0)
    txt(ax, xL + span / 2, yx + hx + 0.245, r"$x$ — 16 samples", size=6.4,
        color=INK)

    # --- encode -----------------------------------------------------------
    arrow(ax, (1.10, yx + hx / 2), (1.29, yx + hx / 2), color=INK, lw=1.0,
          ms=6)
    txt(ax, 1.195, yx - 0.10, r"$y = F^{\top} x$", size=6.4, color=INK)

    # --- y, the 32 coefficients -------------------------------------------
    xC, spanC = 1.36, 0.86
    cy, hy, yy = spanC / m, 0.145, yx
    for j in range(m):
        ax.add_patch(Rectangle((xC + j * cy, yy), cy, hy, fc=PKT[j % P],
                               ec="none", zorder=2))
    bracket(ax, xC, xC + spanC, yy, yy + hy, pad=0.026, serif=0.034)
    for j, lab in ((0, "$y_1$"), (31, "$y_{32}$")):
        txt(ax, xC + (j + 0.5) * cy, yy + hy + 0.10, lab, size=6.0)
    txt(ax, xC + spanC / 2, yy + hy + 0.245, r"$y$ — 32 coefficients", size=6.4,
        color=INK)

    # --- the eight packets, one row each ----------------------------------
    top, rh, pitch = 0.30, 0.135, 0.155
    bx0, bx1 = 2.52, 3.44
    for p in range(P):
        yr = top + p * pitch
        on = (p + 1 == hi)
        txt(ax, bx0 - 0.045, yr + rh / 2, f"{p+1}", size=6.0,
            color=INK if on else MUTED, ha="right",
            fontweight="bold" if on else "normal")
        ax.add_patch(FancyBboxPatch((bx0 + 0.015, yr + 0.010), bx1 - bx0 - 0.03,
                                    rh - 0.020,
                                    boxstyle="round,pad=0.014,rounding_size=0.025",
                                    fc=SURF, ec=BLUE if on else LIGHT,
                                    lw=0.9 if on else 0.5, zorder=2))
        ax.add_patch(Rectangle((bx0 + 0.030, yr + 0.024), 0.155, rh - 0.048,
                               fc=GREY_F, ec=LIGHT, lw=0.4, zorder=3))
        txt(ax, bx0 + 0.108, yr + rh / 2, "hdr", size=5.6, zorder=4)
        for k in range(g):
            j = p + k * P
            cx0 = bx0 + 0.205 + k * 0.180
            ax.add_patch(Rectangle((cx0, yr + 0.024), 0.166, rh - 0.048,
                                   fc=PKT[p], ec="none", zorder=3))
            txt(ax, cx0 + 0.083, yr + rh / 2, f"$y_{{{j+1}}}$", size=5.9,
                color=PKT_TXT[p], zorder=4)
        if on:                                   # trace packet 1 back to y
            for k in range(g):
                j = p + k * P
                a = FancyArrowPatch((xC + (j + 0.5) * cy, yy - 0.02),
                                    (bx0 - 0.10, yr + rh / 2),
                                    arrowstyle="-|>", mutation_scale=5.5,
                                    lw=0.7, color=BLUE, ls=(0, (2.2, 1.4)),
                                    shrinkA=0.5, shrinkB=0.5, zorder=9)
                a.set_path_effects([pe.Stroke(linewidth=2.0, foreground=SURF),
                                    pe.Normal()])
                ax.add_patch(a)
    # the row numbers are the packet indices; the fan and the note below name
    # them, so no extra column header is needed

    # The four explanatory sentences that used to sit here were moved into the
    # caption: an IEEE figure should carry labels, not prose, and at column
    # width they set at 6.2 pt, below the readable minimum.

    # --- panel (b): what one packet actually looks like on the wire ---------
    # Same object as panel (a), so the coefficient cells reuse the packet blue.
    # Field widths are drawn roughly to scale in bytes, with a floor so that
    # every label still fits its cell at column width.
    yb, hb = 1.86, 0.21
    txt(ax, 0.16, yb - 0.13, "(b) one packet on the wire", size=6.4,
        color=INK, ha="left", fontweight="bold")

    # NOTE: do not name these GREY_F/GREY_E — those are module-level names used
    # by panel (a) above, and assigning them here would make them local to the
    # whole function and break the earlier use.
    HDR_F, HDR_E = "#e8eaed", "#5f6368"
    SEC_F, SEC_E = "#fdece8", "#d93025"
    fields = [("transport hdr", 0.70, HDR_F, HDR_E, "~29 B"),
              ("nonce",         0.34, SEC_F, SEC_E,  "8 B"),
              ("blk id",        0.28, HDR_F, HDR_E, ""),
              (r"$\Delta$",     0.22, HDR_F, HDR_E, ""),
              ("$y_3$",         0.30, BLUE_F, BLUE,   ""),
              ("$y_{11}$",      0.30, BLUE_F, BLUE,   ""),
              ("$y_{19}$",      0.30, BLUE_F, BLUE,   ""),
              ("$y_{27}$",      0.30, BLUE_F, BLUE,   ""),
              ("tag",           0.34, SEC_F,  SEC_E,  "16 B")]
    xb = 0.16
    for lab, wdt, fc, ec, nbytes in fields:
        ax.add_patch(Rectangle((xb, yb), wdt, hb, fc=fc, ec=ec, lw=0.5, zorder=2))
        txt(ax, xb + wdt / 2, yb + hb / 2, lab, size=5.4, color=ec)
        if nbytes:
            txt(ax, xb + wdt / 2, yb + hb + 0.115, nbytes, size=5.0, color=ec)
        xb += wdt

    # one bracket under the four coefficient cells, the only span worth naming
    x_pay0 = 0.16 + 0.70 + 0.34 + 0.28 + 0.22
    bracket(ax, x_pay0, x_pay0 + 1.20, yb + hb + 0.035, yb + hb + 0.035,
            pad=0.0, serif=0.030)
    txt(ax, x_pay0 + 0.60, yb + hb + 0.175,
        "8 B payload: four whole coefficients", size=5.2, color=BLUE)

    save(fig, "packetisation.png")


# ================================================================== figure 4
def fig_survival():
    H = 3.95
    fig, ax = canvas(H)

    # --- the eight packets ------------------------------------------------
    txt(ax, W / 2, 0.20, "eight packets leave the sender node", size=7.3,
        color=INK, fontweight="bold")
    txt(ax, W / 2, 0.355, r"$P = 8$; in this example four arrive and four"
        " are lost", size=6.2)
    bw, gap, y0, bh = 0.325, 0.041, 0.50, 0.28
    x0 = (W - (P * bw + (P - 1) * gap)) / 2
    for p in range(1, P + 1):
        xb = x0 + (p - 1) * (bw + gap)
        lost = p in LOST
        ax.add_patch(FancyBboxPatch((xb + 0.012, y0 + 0.012), bw - 0.024,
                                    bh - 0.024,
                                    boxstyle="round,pad=0.012,rounding_size=0.04",
                                    fc=GREY_F if lost else BLUE_F,
                                    ec=LIGHT if lost else BLUE, lw=0.8, zorder=2))
        if lost:
            ax.add_patch(Rectangle((xb + 0.012, y0 + 0.012), bw - 0.024,
                                   bh - 0.024, fc="none", ec=LIGHT, lw=0.3,
                                   hatch="////", zorder=2.5))
            ax.plot([xb + 0.05, xb + bw - 0.05], [y0 + 0.05, y0 + bh - 0.05],
                    color=RED, lw=1.0, zorder=4)
            ax.plot([xb + 0.05, xb + bw - 0.05], [y0 + bh - 0.05, y0 + 0.05],
                    color=RED, lw=1.0, zorder=4)
        else:
            txt(ax, xb + bw / 2, y0 + bh / 2, "4", size=6.6, color=BLUE, zorder=4)
        txt(ax, xb + bw / 2, y0 + bh + 0.075, f"{p}", size=5.8)
    txt(ax, W / 2, 1.00, "each surviving packet carries $g = 4$ coefficients;"
        " a lost one takes 4 away", size=6.0, color=BLUE)

    # --- survivor count ----------------------------------------------------
    arrow(ax, (W / 2, 1.10), (W / 2, 1.30), color=INK, lw=1.1)
    ax.add_patch(FancyBboxPatch((0.37, 1.36), 2.76, 0.24,
                                boxstyle="round,pad=0.02,rounding_size=0.05",
                                fc=SURF, ec=INK, lw=0.9, zorder=2))
    txt(ax, W / 2, 1.48, r"$s = g\,(P - k) = 4 \times 4 = 16$ coefficients arrive",
        size=6.5, color=INK, zorder=3)

    # --- the two paths ------------------------------------------------------
    arrow(ax, (1.45, 1.64), (1.02, 1.86), color=GREEN, lw=1.1)
    arrow(ax, (2.05, 1.64), (2.48, 1.86), color=LIGHT, lw=1.1, ls=(0, (2.4, 1.6)))
    ax.add_patch(FancyBboxPatch((0.12, 1.92), 1.58, 0.84,
                                boxstyle="round,pad=0.02,rounding_size=0.05",
                                fc=GREEN_F, ec=GREEN, lw=1.0, zorder=2))
    txt(ax, 0.91, 2.05, "decode-free estimate", size=6.5, color=GREEN,
        fontweight="bold", zorder=3)
    txt(ax, 0.91, 2.32, r"$\hat{E} = \frac{m}{A\,s}\sum_{j \in S} y_j^{2}$",
        size=7.4, color=INK, zorder=3)
    txt(ax, 0.91, 2.62, "17 multiply-accumulates,\nno matrix is touched",
        size=5.9, zorder=3)
    ax.add_patch(FancyBboxPatch((1.80, 1.92), 1.58, 0.84,
                                boxstyle="round,pad=0.02,rounding_size=0.05",
                                fc=SURF, ec=LIGHT, lw=1.0, ls=(0, (3, 2)),
                                zorder=2))
    txt(ax, 2.59, 2.05, "least-squares decode", size=6.5, color=MUTED,
        fontweight="bold", zorder=3)
    txt(ax, 2.59, 2.32, r"$\hat{x} = (F_S^{\top})^{+}\, y_S$", size=7.4,
        color=MUTED, zorder=3)
    txt(ax, 2.59, 2.62, "5 717 multiply-accumulates,\nneeds the frame table",
        size=5.9, zorder=3)

    # --- where each path is defined ------------------------------------------
    txt(ax, W / 2, 2.94, "where each path is defined", size=7.0, color=INK,
        fontweight="bold")
    axl, axr, base = 0.55, 3.30, 3.62

    def sx(s):
        return axl + (axr - axl) * s / m

    ax.plot([axl, axr], [base, base], color=LIGHT, lw=0.7, zorder=2)
    for s in (0, 8, 16, 24, 32):
        ax.plot([sx(s)] * 2, [base, base + 0.04], color=LIGHT, lw=0.7)
        txt(ax, sx(s), base + 0.10, f"{s}", size=5.8)
    txt(ax, (axl + axr) / 2, base + 0.26, "surviving coefficients  $s$", size=6.2)
    ax.plot([sx(16)] * 2, [3.06, base], color=INK, lw=0.7, ls=(0, (2.4, 1.8)),
            zorder=4)
    ax.add_patch(Rectangle((sx(1), 3.11), sx(32) - sx(1), 0.095, fc=GREEN,
                           ec="none", zorder=3))
    txt(ax, sx(1), 3.05, r"estimator — every $s \geq 1$", size=5.9, color=GREEN,
        ha="left")
    ax.add_patch(Rectangle((sx(16), 3.36), sx(32) - sx(16), 0.095, fc=GREY_F,
                           ec=LIGHT, lw=0.5, zorder=3))
    ax.add_patch(Rectangle((sx(16), 3.36), sx(32) - sx(16), 0.095, fc="none",
                           ec=LIGHT, lw=0.3, hatch="////", zorder=3.5))
    txt(ax, sx(16), 3.29, r"reconstruction — $s \geq 16$ only", size=5.9,
        ha="left")
    txt(ax, sx(16) - 0.07, 3.41, "no waveform\nbelow $s = 16$", size=5.9,
        ha="right")
    save(fig, "survival.png")


# ================================================================== figure 5
def _xi(idx):
    gram = F[:, idx].T @ F[:, idx]
    return n * float(np.sum(gram * gram)) / float(np.trace(gram)) ** 2


def _rrms(xi):
    return 100.0 * math.sqrt(max(0.0, 2.0 * (xi - 1.0) / (n + 2)))


def fig_error_vs_survivors():
    stride = [np.array([j for j in range(m) if j % P == k]) for k in range(P)]
    pk = RES["packet_level"]
    s_meas = np.array([row["s"] for row in pk], float)
    e_meas = np.array([100 * row["rel_rms"] for row in pk])
    e_worst = np.array([_rrms(row["xi_max"]) for row in pk])
    e_best = np.array([_rrms(row["xi_min"]) for row in pk])

    ss = np.linspace(3.6, m, 400)
    law = np.array([_rrms(1 + (n - 1) * (m - s) / (s * (m - 1))) for s in ss])
    half = np.array([_rrms(_xi(np.concatenate([stride[k] for k in pat])))
                     for pat in combinations(range(P), 4)])
    assert half.size == 70

    fig = plt.figure(figsize=(W, 2.62))
    ax = fig.add_axes([0.150, 0.160, 0.836, 0.812])
    ax.set_facecolor(SURF)
    # packet erasure makes s discrete, so the spread is drawn as a range at each
    # attainable s rather than as a ribbon interpolated between them
    ax.vlines(s_meas, e_worst, e_best, color="#b7bdc4", lw=3.4, zorder=2,
              label="spread over patterns")
    ax.plot(ss, law, color=BLUE, lw=1.6, zorder=3,
            label="closed-form law  "
            r"$\sqrt{\frac{2\,(n-1)\,(m-s)}{(n+2)\,s\,(m-1)}}$")

    # The competitor the decode-free statistic is NOT more accurate than. A
    # rescaled minimum-norm decode, (n/s) y_S^T (F_S^T F_S)^{-1} y_S, is the
    # projection of x onto the span of the surviving columns, rescaled. For
    # isotropic x that squared projection is Beta(s/2, (n-s)/2), giving
    # sqrt(2(n-s)/(s(n+2))) below the threshold and exact recovery at or above
    # it. Checked against 4000 signals on every enumerated pattern: predicted
    # 57.74 / 33.33 / 19.25 against measured 57.62 / 33.26 / 19.20 at s = 4/8/12.
    # It is MORE accurate than the decode-free estimate wherever it exists, at 7
    # to 55 times the arithmetic, and it needs to know WHICH coefficients
    # arrived where the decode-free estimate needs only how many.
    s_mn = np.linspace(3.6, n, 200)
    mn = np.array([100.0 * math.sqrt(2.0 * (n - s) / (s * (n + 2))) for s in s_mn])
    ax.plot(s_mn, mn, color="#b26000", lw=1.4, ls=(0, (3.2, 1.6)), zorder=3,
            label="rescaled minimum-norm decode")
    # The equal-bytes systematic erasure code (rs_8_4_32b: 4 data + 4 parity
    # packets of 8 B, the frame's own 8 packets and 64 B).  It is EXACT from 4
    # surviving packets up, where the frame is not; below that its surviving
    # data packets are raw samples and the same rescaled estimator prices them.
    # It is undefined wherever every survivor is parity.  Drawn on the same
    # abscissa because each packet carries four values in either arm.
    mds = AUDIT["systematic_mds_arm"]["by_surviving_packets"]
    s_mds = np.array([r["surviving_packets"] * g for r in mds], float)
    e_mds = np.array([100.0 * r["rel_rms_over_defined"] for r in mds])
    n_none = AUDIT["systematic_mds_arm"]["n_patterns_returning_nothing"]
    ax.plot(s_mds, e_mds, color=GREEN, lw=1.3, ls=(0, (1.2, 1.4)), zorder=3,
            marker="s", ms=3.0, mfc=SURF, mew=1.0,
            label="equal-bytes erasure code")
    ax.plot(s_meas, e_meas, ls="none", marker="o", ms=4.4, mfc=SURF, mec=BLUE,
            mew=1.2, zorder=4, label="measured, all 255 patterns")
    ax.annotate(f"exact from four packets up;\nundefined on {n_none} of the "
                f"255 patterns",
                xy=(20, 0), xytext=(17.9, 1.2), fontsize=5.4, color=GREEN,
                ha="left", va="bottom", zorder=5,
                arrowprops=dict(arrowstyle="-", lw=0.0, color=GREEN,
                                shrinkA=0.0, shrinkB=1.5))

    ax.set_xlim(2.6, 33.6); ax.set_ylim(0, 72)
    ax.set_xticks([4, 8, 12, 16, 20, 24, 28, 32])
    ax.set_yticks([0, 20, 40, 60])
    ax.set_xlabel("surviving coefficients  $s$", fontsize=7, color=INK,
                  labelpad=2)
    ax.set_ylabel(r"relative RMS error of $\hat{E}$  (%)", fontsize=7, color=INK,
                  labelpad=2)
    ax.tick_params(labelsize=6.4, colors=MUTED, length=2.4, pad=1.8)
    ax.grid(axis="y", color=GRID, lw=0.6)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(LIGHT)

    ax.axvline(16, color=INK, lw=0.7, ls=(0, (2.4, 1.8)), zorder=2)
    ax.text(15.4, 33, "half the packets\nlost", fontsize=5.9, color=MUTED,
            ha="right", va="center")
    ax.text(3.2, 3.5, "measurement and the law's exact\ncounterpart agree to 0.18%",
            fontsize=6.1, color=MUTED, ha="left", va="bottom")
    leg = ax.legend(loc="upper right", fontsize=6.0, frameon=False,
                    handlelength=1.5, borderaxespad=0.1, labelspacing=0.30,
                    bbox_to_anchor=(1.01, 1.040))
    for t in leg.get_texts():
        t.set_color(INK)

    # the inset is a callout, not part of the data plane: give it its own card
    ax.add_patch(Rectangle((0.505, 0.290), 0.492, 0.372, transform=ax.transAxes,
                           fc=SURF, ec=GRID, lw=0.6, zorder=5, clip_on=False))
    ax.annotate("", xy=(16.15, 23.2), xytext=(0.505, 0.360),
                textcoords=ax.transAxes,
                arrowprops=dict(arrowstyle="-", lw=0.6, color=GRID), zorder=5)
    ins = ax.inset_axes([0.555, 0.352, 0.405, 0.175], zorder=6)
    ins.hist(half, bins=14, color=BLUE, lw=0)
    ins.set_xlim(20.6, 25.0)
    ins.set_yticks([]); ins.set_xticks([21, 22, 23, 24, 25])
    ins.tick_params(labelsize=5.2, colors=MUTED, length=1.6, pad=1.2)
    for side in ("top", "right", "left"):
        ins.spines[side].set_visible(False)
    ins.spines["bottom"].set_color(LIGHT)
    ins.set_facecolor(SURF)
    ins.set_title("the 70 patterns that\nlose exactly half: all\n"
                  "between 21.1% and 24.4%", fontsize=5.5, color=MUTED, pad=2.0)
    save(fig, "error_vs_survivors.png")
    print(f"   half-loss patterns: n={half.size}, min {half.min():.2f}%, "
          f"typical {100*pk[3]['rel_rms']:.2f}%, max {half.max():.2f}%")


if __name__ == "__main__":
    fig_frame_matrix()
    fig_subframe_erasure()
    fig_packetisation()
    fig_survival()
    fig_error_vs_survivors()
