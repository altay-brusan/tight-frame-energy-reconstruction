"""What decides a signal energy reading under packet loss: one figure.

Four panels in one column.

(a) A smooth block of 16 samples: block 0 of the low-pass family, the same
    pool concentration_rule.py evaluates.
(b) A block with a peak: a unit spike in white noise at a spike-to-noise
    energy ratio of 15 dB, drawn with the seed below.
(c) The share of the signal energy of block (b) that each of the eight
    packets carries, for the repetition code and for the frame. Both layouts
    are those of concentration_rule.py: the frame table and stride packet
    map of the library, and the repetition layout that puts the two copies of
    a sample three packets apart. The shares of either code sum to one, and
    the dotted rule marks the equal share of one eighth.
(d) Three examples of a loss pattern over three consecutive blocks of eight
    packets: independent loss, loss in bursts, and loss fixed in position.
    The patterns are illustrations drawn with the seed below, not records.

Output:  block_shape_and_loss.png, into the paper figures directory when the
         artifact sits inside the author's project tree, otherwise into
         report/figures-out/.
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

plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 7,
                     "axes.linewidth": 0.7, "savefig.facecolor": SURF,
                     "figure.facecolor": SURF})
W = 3.5                                        # IEEE single-column width, inches

fig = plt.figure(figsize=(W, 3.6))
gs = fig.add_gridspec(3, 2, height_ratios=[1.0, 1.15, 0.8], hspace=0.62, wspace=0.28,
                      left=0.12, right=0.985, top=0.955, bottom=0.0)


def tidy(ax):
    ax.tick_params(colors=MUTED, length=2.5, width=0.6)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)


for col, (x, tag) in enumerate(((smooth, "(a) smooth block"), (peak, "(b) block with a peak"))):
    ax = fig.add_subplot(gs[0, col])
    ax.bar(np.arange(1, n + 1), x / np.max(np.abs(x)), width=0.7, color=MUTED)
    ax.axhline(0, color=INK, linewidth=0.5)
    ax.set_ylim(-1.1, 1.1)
    ax.set_xlim(0.2, n + 0.8)
    ax.set_xticks([1, 8, 16])
    ax.set_yticks([-1, 0, 1])
    ax.set_xlabel("Sample", color=INK, labelpad=1)
    if col == 0:
        ax.set_ylabel("Amplitude", color=INK)
    ax.set_title(tag, fontsize=7, color=INK, loc="left", pad=3)
    tidy(ax)

ax = fig.add_subplot(gs[1, :])
ax.set_axisbelow(True)
ax.grid(True, axis="y", color=GRID, linewidth=0.5)
pk = np.arange(1, P + 1)
ax.bar(pk - 0.19, 100 * rep_share, width=0.36, color=AMBER, label="repetition code")
ax.bar(pk + 0.19, 100 * frm_share, width=0.36, color=BLUE, label="tight frame")
ax.axhline(100 / P, color=LAW, linewidth=0.8, linestyle=(0, (1, 1.5)))
ax.text(5.5, 100 / P + 1.0, "equal share", color=MUTED, ha="center", va="bottom", fontsize=6.3)
ax.set_xticks(pk)
ax.set_xlim(0.4, P + 0.6)
ax.set_ylim(0, 62)
ax.set_xlabel("Packet", color=INK, labelpad=1)
ax.set_ylabel("Energy share (%)", color=INK)
ax.set_title("(c) signal energy of block (b) in each packet", fontsize=7, color=INK,
             loc="left", pad=3)
ax.legend(loc="upper right", frameon=False, fontsize=6.3, ncol=2, handlelength=1.2,
          columnspacing=1.0, borderpad=0.1)
tidy(ax)

ax = fig.add_subplot(gs[2, :])
rows = (("independent", independent), ("bursty", bursty), ("fixed position", fixed))
for r, (name, pat) in enumerate(rows):
    y = len(rows) - 1 - r
    for i, ok in enumerate(pat):
        x0 = i + 0.35 * (i // P)
        ax.add_patch(plt.Rectangle((x0 + 0.08, y + 0.14), 0.84, 0.72,
                                   facecolor=MUTED if ok else SURF,
                                   edgecolor=MUTED, linewidth=0.6))
    ax.text(-0.5, y + 0.5, name, ha="right", va="center", color=INK, fontsize=6.3)
ax.set_xlim(-6.6, slots + 0.35 * (LOSS_BLOCKS - 1) + 0.1)
ax.set_ylim(-0.6, len(rows))
for b in range(LOSS_BLOCKS):
    ax.text(b * (P + 0.35) + P / 2, -0.1, f"block {b + 1}", ha="center", va="top",
            color=MUTED, fontsize=6.3)
ax.set_title("(d) loss patterns: filled = received, open = lost", fontsize=7, color=INK,
             loc="left", pad=3)
ax.axis("off")
ax.title.set_visible(True)

dst = OUT / "block_shape_and_loss.png"
fig.savefig(dst, dpi=600)
print("wrote", dst)
print("repetition shares (%):", np.round(100 * rep_share, 1))
print("frame shares (%):     ", np.round(100 * frm_share, 1))
