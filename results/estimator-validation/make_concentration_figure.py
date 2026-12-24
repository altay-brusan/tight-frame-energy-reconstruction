"""The frame against the repetition code as the block turns impulsive.

One panel. The abscissa is the mean sample kurtosis of the blocks of a
family, gamma = n sum_i x_i^4 / E^2; the ordinate is the relative RMS error of
the energy estimate with four of the eight packets surviving. Each of the
twenty families of concentration_rule.py contributes one marker for each code,
the sweep of a spike in white noise joins them with a thin line, and the
dashed curve is the closed form for a repetition code on blocks whose sample
energy shares are exchangeable. The vertical rule marks the kurtosis at which
the two codes tie.

Every number is read from results/concentration_rule.json; nothing is
recomputed here.

Palette and type follow make_family_figure.py: blue for the frame, amber for
the comparison, identity repeated by marker shape and by a direct label so
that nothing depends on colour alone.

Input:   results/concentration_rule.json  (py -3 concentration_rule.py)
Output:  error_vs_kurtosis.png, into the paper figures directory when the
         artifact sits inside the author's project tree, otherwise into
         report/figures-out/.
Invoke:  py -3 make_concentration_figure.py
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
    for _p in (start, *start.parents):
        if (_p / "firmware").is_dir() and (_p / "results").is_dir():
            return _p
    raise SystemExit("cannot find the artifact root above " + str(start))


HERE = pathlib.Path(__file__).resolve().parent
ROOT = _artifact_root(HERE)
_MS = pathlib.Path(os.environ.get("TIGHT_FRAME_PAPER") or ROOT.parent / "paper")
OUT = _MS / "figures" if _MS.is_dir() else ROOT / "report" / "figures-out"
OUT.mkdir(parents=True, exist_ok=True)

INK, MUTED = "#202124", "#5f6368"
BLUE, AMBER = "#1a56db", "#b26000"
GRID, SURF, LAW = "#dcdfe3", "#ffffff", "#8e949c"

plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 7,
                     "axes.linewidth": 0.7, "savefig.facecolor": SURF,
                     "figure.facecolor": SURF})
W = 3.5                                        # IEEE single-column width, inches

d = json.loads((HERE / "results" / "concentration_rule.json").read_text(encoding="utf-8"))
geo = d["geometry"]
n, P, g = geo["n"], geo["P"], geo["g"]
h = P // 2 - 1
half_factor = (P - P // 2) / ((P // 2) * (P - 1))
slope = d["B_repetition"]["exchangeable_slope"]
tie = d["E_rule"]["gamma_at_tie_with_isotropic_frame"]
iso = math.sqrt(half_factor * d["C_frame"]["kappa_isotropic"])

fig, ax = plt.subplots(figsize=(W, 2.35))
ax.set_axisbelow(True)
ax.grid(True, color=GRID, linewidth=0.5)

gam = np.linspace(1.0, n, 300)
ax.plot(gam, 100 * np.sqrt(half_factor * slope * (gam - 1)), color=AMBER,
        linewidth=0.9, linestyle=(0, (4, 2)), zorder=2)
ax.axhline(100 * iso, color=BLUE, linewidth=0.9, linestyle=(0, (4, 2)), zorder=2)
ax.axvline(tie, color=LAW, linewidth=0.8, linestyle=(0, (1, 1.5)), zorder=1)

sw = d["F_sweep"]
ax.plot([r["mean_block_kurtosis"] for r in sw], [100 * r["frame_rrms_half_loss"] for r in sw],
        color=BLUE, linewidth=0.6, alpha=0.6, zorder=3)
ax.plot([r["mean_block_kurtosis"] for r in sw], [100 * r["repetition_rrms_half_loss"] for r in sw],
        color=AMBER, linewidth=0.6, alpha=0.6, zorder=3)

for r in d["families"].values():
    filled = r["group"] == "impulsive"
    x = r["mean_block_kurtosis"]
    ax.plot(x, 100 * r["by_k"][h]["frame_rrms"], marker="o", markersize=3.6,
            markerfacecolor=BLUE if filled else SURF, markeredgecolor=BLUE,
            markeredgewidth=0.8, linestyle="none", zorder=5)
    ax.plot(x, 100 * r["by_k"][h]["repetition_rrms"], marker="s", markersize=3.4,
            markerfacecolor=AMBER if filled else SURF, markeredgecolor=AMBER,
            markeredgewidth=0.8, linestyle="none", zorder=5)

ax.set_xlim(1.0, n + 0.4)
ax.set_ylim(0, 70)
ax.set_xticks([1, 2, 4, 6, 8, 10, 12, 14, 16])
ax.set_xlabel("Mean sample kurtosis of a block, $\\gamma$", color=INK)
ax.set_ylabel("RRMS error at half loss (%)", color=INK)
ax.tick_params(colors=MUTED, length=2.5, width=0.6)
for s in ("top", "right"):
    ax.spines[s].set_visible(False)

ax.text(10.4, 60.5, "repetition code", color=AMBER, ha="right", va="bottom", fontsize=7)
ax.text(15.9, 24.6, "tight frame", color=BLUE, ha="right", va="bottom", fontsize=7)
ax.text(tie + 0.25, 66.5, f"tie at $\\gamma$ = {tie:.2f}", color=MUTED, ha="left", va="center", fontsize=6.3)
ax.plot([], [], marker="o", markersize=3.6, markerfacecolor=SURF, markeredgecolor=MUTED,
        markeredgewidth=0.8, linestyle="none", label="stationary and bearing families")
ax.plot([], [], marker="o", markersize=3.6, markerfacecolor=MUTED, markeredgecolor=MUTED,
        markeredgewidth=0.8, linestyle="none", label="impulsive families")
ax.plot([], [], color=MUTED, linewidth=0.9, linestyle=(0, (4, 2)), label="closed form")
ax.legend(loc="lower right", bbox_to_anchor=(1.0, 0.02), frameon=False, fontsize=6.3,
          handlelength=2.0, labelspacing=0.25, borderpad=0.1)

fig.tight_layout(pad=0.4)
dst = OUT / "error_vs_kurtosis.png"
fig.savefig(dst, dpi=600)
print("wrote", dst)
