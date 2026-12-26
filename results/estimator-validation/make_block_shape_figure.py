"""The three opening figures: what the channel does, and what the two codes do.

block_shape_and_loss.png, three panels in one column.

(a) A smooth block of 16 samples: block 0 of the low-pass family, the same
    pool concentration_rule.py evaluates.
(b) A block with a peak: a unit spike in white noise at a spike-to-noise
    energy ratio of 15 dB, drawn with the seed below.
(c) Three examples of a loss pattern over three consecutive blocks of eight
    packets: independent loss, loss in bursts, and loss fixed in position.
    The patterns are illustrations drawn with the seed below, not records.

code_mechanisms.png, two panels side by side.

(a) A block of two samples, with a peak in the second, under a repetition
    code: the block is drawn once as it is and twice as it is sent, so the
    four transmitted numbers are the two samples, each twice. The four boxes
    give the share of the signal energy each number carries.
(b) The same block under a tight frame of four unit vectors, 45 degrees
    apart and turned 22.5 degrees from the sample axes. Every transmitted
    number is the projection of the block on one frame vector; the dashed
    lines meet the vectors at a right angle, which the script asserts.

code_packet_shares.png, two panels side by side on one scale: (a) the
repetition code, (b) the frame.

The share of the signal energy of block (b) of the first figure that each of
the eight packets carries, for the repetition code and for the frame. Both
layouts are those of concentration_rule.py: the frame table and stride packet
map of the library, and the repetition layout that puts the two copies of a
sample three packets apart. The shares of either code sum to one, and the
dotted rule marks the equal share.

The two-sample panels are a diagram of the mechanism at the same redundancy
of two; their numbers are computed here from the vectors drawn. The packet
shares are computed in the geometry the study evaluates.

Output:  the three files, into the paper figures directory when the artifact sits
         inside the author's project tree, otherwise into report/figures-out/.
Invoke:  py -3 make_block_shape_figure.py
"""
import math
import os
import pathlib
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np


def _artifact_root(start):
    for _p in (start, *start.parents):
        if (_p / "firmware").is_dir() and (_p / "results").is_dir():
            return _p
    raise SystemExit("cannot find the artifact root above " + str(start))


HERE = pathlib.Path(__file__).resolve().parent
ROOT = _artifact_root(HERE)
LIB = ROOT / "library"
sys.path.insert(0, str(LIB / "c"))
sys.path.insert(0, str(LIB / "host"))

from corpora import make_corpus                                # noqa: E402
from frame_table_gen import eqnorm_tight_frame, packet_map     # noqa: E402

_MS = pathlib.Path(os.environ.get("TIGHT_FRAME_PAPER") or ROOT.parent / "paper")
OUT = _MS / "figures" if _MS.is_dir() else ROOT / "report" / "figures-out"
OUT.mkdir(parents=True, exist_ok=True)

# geometry and layouts, as in concentration_rule.py
n, m, P = 16, 32, 8
A = m / n
FRAME_SEED = 1234
REP_OFFSET = 3
CORPUS_SEED, CORPUS_SIZE = 20260810, 4000
PEAK_SEED, PEAK_SNR_DB = 20261225, 15.0
LOSS_SEED, LOSS_BLOCKS = 7, 3

F = eqnorm_tight_frame(m, n, FRAME_SEED).T
PK = [np.asarray(p, dtype=int) for p in packet_map(m, P, "stride")]
REP_PK = [[p, p + 8, (p + REP_OFFSET) % 8, (p + REP_OFFSET) % 8 + 8] for p in range(P)]


def shares(x):
    """Share of the signal energy of x in each packet, repetition then frame."""
    E = float(x @ x)
    rep = np.array([np.sum(x[q] ** 2) for q in REP_PK]) / (A * E)
    y = F.T @ x
    frm = np.array([np.sum(y[p] ** 2) for p in PK]) / (A * E)
    assert abs(rep.sum() - 1) < 1e-12 and abs(frm.sum() - 1) < 1e-12
    return rep, frm


smooth = np.asarray(make_corpus("smooth", n, CORPUS_SIZE, seed=CORPUS_SEED)[0], dtype=float)
rs = np.random.default_rng(PEAK_SEED)
peak = math.sqrt(10 ** (-PEAK_SNR_DB / 10) / n) * rs.standard_normal(n)
peak[9] += 1.0
rep_share, frm_share = shares(peak)

# loss patterns: True marks a received packet
rl = np.random.default_rng(LOSS_SEED)
slots = P * LOSS_BLOCKS
independent = rl.random(slots) < 0.5
bursty = np.empty(slots, dtype=bool)
state = True
for i in range(slots):
    bursty[i] = state
    state = (rl.random() < 0.75) if state else (rl.random() < 0.25)
fixed = np.tile(np.array([1, 0, 1, 1, 0, 1, 0, 1], dtype=bool), LOSS_BLOCKS)

INK, MUTED = "#202124", "#5f6368"
BLUE, AMBER = "#1a56db", "#b26000"
GRID, SURF, LAW = "#dcdfe3", "#ffffff", "#8e949c"
# the first figure concerns neither code, so it keeps off their two colours
TEAL, RED = "#0f766e", "#c62828"

plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 7,
                     "axes.linewidth": 0.7, "savefig.facecolor": SURF,
                     "figure.facecolor": SURF})
W = 3.5                                        # IEEE single-column width, inches


def tidy(ax):
    ax.tick_params(colors=MUTED, length=2.5, width=0.6)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)


# ------------------------------------------------ block shape and loss ----
fig = plt.figure(figsize=(W, 2.3))
gs = fig.add_gridspec(2, 2, height_ratios=[1.0, 0.8], hspace=0.75, wspace=0.28,
                      left=0.12, right=0.985, top=0.93, bottom=0.0)
for col, (x, tag) in enumerate(((smooth, "(a) smooth block"), (peak, "(b) block with a peak"))):
    ax = fig.add_subplot(gs[0, col])
    ax.bar(np.arange(1, n + 1), x / np.max(np.abs(x)), width=0.7, color=TEAL)
    ax.axhline(0, color=INK, linewidth=0.5)
    ax.set_ylim(-0.3, 1.1)
    ax.set_xlim(0.2, n + 0.8)
    ax.set_xticks([1, 8, 16])
    ax.set_yticks([0, 1])
    ax.set_xlabel("Sample", color=INK, labelpad=1)
    if col == 0:
        ax.set_ylabel("Amplitude", color=INK)
    ax.set_title(tag, fontsize=7, color=INK, loc="left", pad=3)
    tidy(ax)

ax = fig.add_subplot(gs[1, :])
rows = (("independent", independent), ("bursty", bursty), ("fixed position", fixed))
for r, (name, pat) in enumerate(rows):
    y = len(rows) - 1 - r
    for i, ok in enumerate(pat):
        x0 = i + 0.35 * (i // P)
        ax.add_patch(plt.Rectangle((x0 + 0.08, y + 0.14), 0.84, 0.72,
                                   facecolor=TEAL if ok else SURF,
                                   edgecolor=TEAL if ok else RED, linewidth=0.6))
    ax.text(-0.5, y + 0.5, name, ha="right", va="center", color=INK, fontsize=6.3)
ax.set_xlim(-6.6, slots + 0.35 * (LOSS_BLOCKS - 1) + 0.1)
ax.set_ylim(-0.6, len(rows))
for b in range(LOSS_BLOCKS):
    ax.text(b * (P + 0.35) + P / 2, -0.1, f"block {b + 1}", ha="center", va="top",
            color=MUTED, fontsize=6.3)
ax.set_title("(c) loss patterns: filled = received, open = lost", fontsize=7, color=INK,
             loc="left", pad=3)
ax.axis("off")
dst = OUT / "block_shape_and_loss.png"
fig.savefig(dst, dpi=600)
plt.close(fig)
print("wrote", dst)

# ------------------------------------------------------ code mechanisms ----
# two samples with a peak in the second; shorter than the unit frame vectors,
# and on the side of them all, so that every projection falls on its arrow
toy = 0.85 * np.array([0.25, 1.0]) / np.hypot(0.25, 1.0)
ang_rep = np.radians([0.0, 90.0, 0.0, 90.0])
ang_frm = np.radians([22.5, 67.5, 112.5, 157.5])


def toy_code(angles):
    V = np.stack([np.cos(angles), np.sin(angles)])          # 2 x 4, unit columns
    assert np.allclose(V @ V.T, 2 * np.eye(2))              # tight, A = 2
    y = V.T @ toy
    return V, y, y ** 2 / (2 * float(toy @ toy))


fig = plt.figure(figsize=(W, 1.72))
gs = fig.add_gridspec(2, 2, height_ratios=[0.86, 0.2], hspace=0.12, wspace=0.1,
                      left=0.03, right=0.985, top=0.9, bottom=0.02)
for col, (angles, colour, tag, sent) in enumerate((
        (ang_rep, AMBER, "(a) repetition code", ("$x_1$", "$x_2$", "$x_1$", "$x_2$")),
        (ang_frm, BLUE, "(b) tight frame", ("$y_1$", "$y_2$", "$y_3$", "$y_4$")))):
    V, y, share = toy_code(angles)
    ax = fig.add_subplot(gs[0, col])
    ax.set_aspect("equal")
    ax.set_xlim(-1.3, 1.3)
    ax.set_ylim(-0.42, 1.2)
    ax.set_title(tag, fontsize=7, color=INK, loc="left", pad=2)
    ax.axis("off")
    if col == 0:
        # the block, then the block again: what is sent is the samples, twice
        groups = ((-1.08, INK, "block $x$"), (0.02, colour, "copy 1"), (0.78, colour, "copy 2"))
        for x0, c, name in groups:
            ax.plot([x0 - 0.08, x0 + 0.5], [0, 0], color=MUTED, linewidth=0.5)
            for k in range(2):
                xb = x0 + 0.3 * k
                ax.add_patch(plt.Rectangle((xb, 0), 0.2, toy[k] / toy.max(), facecolor=c, edgecolor="none"))
                ax.text(xb + 0.1, -0.06, f"$x_{k + 1}$", color=c, fontsize=6.3, ha="center", va="top")
            ax.text(x0 + 0.25, -0.26, name, color=c, fontsize=6.3, ha="center", va="top")
        ax.annotate("", xy=(-0.1, 0.45), xytext=(-0.48, 0.45),
                    arrowprops=dict(arrowstyle="-|>", color=MUTED, linewidth=1.2,
                                    mutation_scale=8, shrinkA=0, shrinkB=0))
    else:
        ax.plot([-1.2, 1.2], [0, 0], color=GRID, linewidth=0.6, zorder=1)
        ax.plot([0, 0], [-0.2, 1.15], color=GRID, linewidth=0.6, zorder=1)
        for j in range(4):
            v = V[:, j]
            ax.annotate("", xy=v, xytext=(0, 0), zorder=3,
                        arrowprops=dict(arrowstyle="-|>", color=colour, linewidth=1.0,
                                        mutation_scale=6, shrinkA=0, shrinkB=0))
            ax.text(1.17 * v[0], 1.17 * v[1], f"$f_{j + 1}$", color=colour, fontsize=6.3,
                    ha="center", va="center")
            foot = y[j] * v
            ax.plot([toy[0], foot[0]], [toy[1], foot[1]], color=MUTED, linewidth=0.6,
                    linestyle=(0, (2, 1.5)), zorder=4)
            ax.plot(*foot, marker="o", markersize=2.2, color=colour, zorder=5)
            # the right angle between the dashed line and the frame vector
            w = (toy - foot) / np.linalg.norm(toy - foot)
            c0, c1, c2 = foot - 0.07 * v, foot - 0.07 * v + 0.07 * w, foot + 0.07 * w
            ax.plot([c0[0], c1[0], c2[0]], [c0[1], c1[1], c2[1]], color=MUTED,
                    linewidth=0.5, zorder=4)
            assert abs(float((toy - foot) @ v)) < 1e-12 and 0 < y[j] < 1
        ax.annotate("", xy=toy, xytext=(0, 0), zorder=6,
                    arrowprops=dict(arrowstyle="-|>", color=INK, linewidth=1.3,
                                    mutation_scale=7, shrinkA=0, shrinkB=0))
        ax.text(toy[0] - 0.02, toy[1] + 0.05, "$x$", color=INK, fontsize=7, ha="center", va="bottom")
        ax.text(-1.2, 0.04, "sample 1", color=MUTED, fontsize=5.6, ha="left", va="bottom")
        ax.text(0.05, -0.08, "sample 2", color=MUTED, fontsize=5.6, ha="left", va="top")

    bx = fig.add_subplot(gs[1, col])
    for j in range(4):
        shade = 0.12 + 0.88 * share[j] / 0.5
        bx.add_patch(plt.Rectangle((j + 0.06, 0.0), 0.88, 1.0, facecolor=colour,
                                   alpha=min(shade, 1.0), edgecolor=colour, linewidth=0.6))
        bx.text(j + 0.5, 0.5, f"{100 * share[j]:.0f}%", ha="center", va="center",
                color=SURF if share[j] > 0.2 else INK, fontsize=6.3)
        bx.text(j + 0.5, 1.12, sent[j], ha="center", va="bottom", color=MUTED, fontsize=6.3)
    bx.set_xlim(0, 4)
    bx.set_ylim(0, 1.6)
    bx.axis("off")
    print(tag, "coefficients", np.round(y, 3), "shares (%)", np.round(100 * share, 1))

dst = OUT / "code_mechanisms.png"
fig.savefig(dst, dpi=600)
plt.close(fig)
print("wrote", dst)

# ------------------------------------------------------- packet shares ----
fig, axes = plt.subplots(1, 2, figsize=(W, 1.6), sharey=True)
fig.subplots_adjust(left=0.12, right=0.985, top=0.88, bottom=0.21, wspace=0.1)
pk = np.arange(1, P + 1)
for ax, share, colour, tag in ((axes[0], rep_share, AMBER, "(a) repetition code"),
                               (axes[1], frm_share, BLUE, "(b) tight frame")):
    ax.set_axisbelow(True)
    ax.grid(True, axis="y", color=GRID, linewidth=0.5)
    ax.bar(pk, 100 * share, width=0.7, color=colour)
    ax.axhline(100 / P, color=LAW, linewidth=0.8, linestyle=(0, (1, 1.5)))
    ax.set_xticks(pk)
    ax.set_xlim(0.4, P + 0.6)
    ax.set_ylim(0, 55)
    ax.set_xlabel("Packet", color=INK, labelpad=1)
    ax.set_title(tag, fontsize=7, color=INK, loc="left", pad=3)
    tidy(ax)
axes[0].set_ylabel("Energy share (%)", color=INK)
axes[0].text(4.5, 100 / P + 1.5, "equal share", color=MUTED, ha="center", va="bottom",
             fontsize=6.3)
dst = OUT / "code_packet_shares.png"
fig.savefig(dst, dpi=600)
print("wrote", dst)
print("repetition shares (%):", np.round(100 * rep_share, 1))
print("frame shares (%):     ", np.round(100 * frm_share, 1))
