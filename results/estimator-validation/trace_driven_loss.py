"""Trace-driven packet loss: the decode-free estimate under losses measured on
an industrial IEEE 802.15.4g network, and a Gilbert channel fitted to them.

Source of the losses: data/wisun (fetched by data/wisun/fetch.py), eleven
nodes in an industrial warehouse over 99 days (Tuset-Peiro et al., Data 5(3)
64, 2020). Every minute each node transmits nine packets without
acknowledgment within an active period of 1750 ms: three transmit cycles,
each sending one packet on SUN-FSK, SUN-OQPSK and SUN-OFDM in that order, 50
ms apart within a cycle. A transmission is received when its RSSI value is
present in the trace.

Each minute of each node becomes one block of eight packets: the first eight
of the nine transmissions in time order carry packets 1 to 8 of the block.
That is the shortest measured time scale in the trace, and it carries the
two departures from uniform loss a real link presents: correlation between
neighbouring transmissions, and a survival probability that differs from
slot to slot (here because the slots alternate between physical layers).
Minutes in which no transmission of a node was received cannot be told from
node outages and are excluded, as a block with no survivor is in every
other campaign.

Three evaluations per signal family, with the frame the codec ships:
  A  empirical: the 255 survivor patterns weighted by their measured
     frequency, packets in index order and in a per-block random order;
  B  fitted: a two-state Gilbert channel (bad state loses every packet) whose
     two transition probabilities are fitted per node to the same sequences,
     enumerated over the 256 slot patterns, in index order;
  C  link statistics: per-slot survival, loss rate, conditional loss after a
     loss, and the survivor-count distribution.

Output: results/trace_driven_loss.json
"""
from __future__ import annotations

import glob
import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
LIB = HERE.parent.parent / "library"
RAW = HERE.parent.parent / "data" / "wisun" / "raw"
sys.path.insert(0, str(LIB / "c"))
sys.path.insert(0, str(LIB / "host"))
sys.path.insert(0, str(HERE))

from frame_table_gen import eqnorm_tight_frame, packet_map     # noqa: E402

n, m, P = 16, 32, 8
g = m // P
A = m / n
N_SIGNALS = 4000
F = eqnorm_tight_frame(m, n, 1234).T
PK = [np.asarray(p, dtype=int) for p in packet_map(m, P, "stride")]
PHY = ["fsk_rssi", "oqpsk_rssi", "ofdm_rssi"]
MASKS = np.array([[(b >> p) & 1 for p in range(P)] for b in range(2 ** P)], dtype=bool)
K = MASKS.sum(axis=1)
MIN_MASS = 0.01          # survivor counts carrying less probability are not reported


def law(s):
    return math.sqrt(2 * (n - 1) * (m - s) / ((n + 2) * s * (m - 1)))


# --------------------------------------------------------------- the traces --
def node_sequences(path):
    d = pd.read_csv(path, index_col=0)
    pn = d["pkt_number"].to_numpy(dtype=np.int64)
    wrap = np.concatenate([[0], np.cumsum(np.diff(pn) < -30000)])   # 16-bit counter wraps
    codes, _ = pd.factorize(wrap * 65536 + pn, sort=True)
    bits = np.zeros((codes.max() + 1, 9), dtype=bool)
    slot0 = d["pkt_retry"].to_numpy(dtype=int) * 3
    for j, c in enumerate(PHY):
        ok = d[c].notna().to_numpy()
        bits[codes[ok], slot0[ok] + j] = True
    return bits


def pattern_index(B):
    return (B[:, :P].astype(int) * (1 << np.arange(P))).sum(axis=1)


def gilbert_fit(B):
    """Two-state Gilbert channel, bad state = loss, fitted to consecutive
    transmissions within each minute (nine per minute, eight transitions)."""
    lost = ~B[:, :9]
    a, b = lost[:, :-1].ravel(), lost[:, 1:].ravel()
    p_gb = float(np.mean(b[~a]))          # receive -> loss
    p_bg = float(np.mean(~b[a]))          # loss -> receive
    return p_gb, p_bg


def gilbert_probs(p_gb, p_bg):
    pi_b = p_gb / (p_gb + p_bg)
    probs = np.empty(2 ** P)
    for i, mk in enumerate(MASKS):
        lost = ~mk
        pr = pi_b if lost[0] else 1 - pi_b
        for t in range(1, P):
            if lost[t - 1]:
                pr *= (1 - p_bg) if lost[t] else p_bg
            else:
                pr *= p_gb if lost[t] else (1 - p_gb)
        probs[i] = pr
    return probs


# ------------------------------------------------------------ signal pools --
def take(Xp, count, rs):
    have = Xp.shape[1]
    if have == count:
        return Xp
    if have > count:
        return Xp[:, np.linspace(0, have - 1, count).round().astype(int)]
    return Xp[:, rs.integers(0, have, count)]


def pool(source, family):
    rs = np.random.default_rng(90210)
    if source == "corpus":
        from corpora import make_corpus
        X = make_corpus(family, n, N_SIGNALS, seed=20260810).T
    else:
        from cwru_loader import load_group
        X, _ = load_group(family, n=n, count=N_SIGNALS)
    X = np.ascontiguousarray(X, dtype=float)
    X = X[:, np.sum(X ** 2, axis=0) > 0]
    return take(X, N_SIGNALS, rs)


FAMILIES = ([("corpus", f) for f in ("white", "smooth", "step", "ar1")]
            + [("cwru", f) for f in ("all", "normal", "inner_race", "ball", "outer_race")])


def evaluate(ratios, E, probs):
    """ratios: (256, N) estimate/energy per pattern (row 0 unused);
    probs: (256,) pattern probabilities. Bias given the count, per block and
    pooled, the level bias, the RRMS against the law, and the random order."""
    probs = probs.copy()
    probs[0] = 0.0
    probs /= probs.sum()
    out = {"by_k": []}
    level_num = level_den = 0.0
    worst_block = worst_mean = worst_gap = worst_perm = 0.0
    for k in range(1, P + 1):
        idx = np.where(K == k)[0]
        w = probs[idx]
        mass = float(w.sum())
        if mass <= 0:
            continue
        cond = (w[:, None] * ratios[idx]).sum(axis=0) / mass        # per block
        perm = ratios[idx].mean(axis=0)                             # random order
        rr = math.sqrt(float((w[:, None] * (ratios[idx] - 1) ** 2).sum(axis=0).mean() / mass))
        level_num += float((w[:, None] * ratios[idx] * E).sum())
        level_den += mass * float(E.sum())
        row = {"packets_surviving": k, "probability": mass,
               "max_block_bias_index_order": float(np.max(np.abs(cond - 1))),
               "pool_mean_bias_index_order": float(cond.mean() - 1),
               "rrms_index_order": rr,
               "gap_to_law": (rr / law(g * k) - 1) if k < P else 0.0,
               "max_block_bias_random_order": float(np.max(np.abs(perm - 1)))}
        out["by_k"].append(row)
        if mass >= MIN_MASS and k < P:
            worst_block = max(worst_block, row["max_block_bias_index_order"])
            worst_mean = max(worst_mean, abs(row["pool_mean_bias_index_order"]))
            worst_gap = max(worst_gap, abs(row["gap_to_law"]))
        worst_perm = max(worst_perm, row["max_block_bias_random_order"])
    out["level_bias_index_order"] = level_num / level_den - 1
    out["worst_block_bias_index_order"] = worst_block
    out["worst_pool_mean_bias_index_order"] = worst_mean
    out["worst_gap_to_law_index_order"] = worst_gap
    out["worst_block_bias_random_order"] = worst_perm
    return out


def main():
    files = sorted(glob.glob(str(RAW / "data_*.csv")))
    assert len(files) == 11, "run data/wisun/fetch.py first"
    links, seqs = {}, {}
    for f in files:
        node = Path(f).stem.split("_")[1]
        B = node_sequences(f)
        seqs[node] = B
        B8 = B[:, :P]
        keep = B8.any(axis=1)
        p_gb, p_bg = gilbert_fit(B)
        lost = ~B[:, :9]
        links[node] = {"minutes": int(len(B)), "minutes_with_a_survivor_in_8": int(keep.sum()),
                       "slot_survival": B8[keep].mean(axis=0).tolist(),
                       "loss_rate_8": float(1 - B8[keep].mean()),
                       "p_loss_after_loss": float(np.mean(lost[:, 1:][lost[:, :-1]])),
                       "p_loss_after_receive": float(np.mean(lost[:, 1:][~lost[:, :-1]])),
                       "gilbert_p_gb": p_gb, "gilbert_p_bg": p_bg,
                       "gilbert_loss_rate": p_gb / (p_gb + p_bg), "gilbert_mean_burst": 1 / p_bg,
                       "count_distribution": np.bincount(B8[keep].sum(axis=1), minlength=P + 1).tolist()}
        print(f"node {node}: minutes {len(B)}, loss {links[node]['loss_rate_8']:.3f}, "
              f"P(loss|loss) {links[node]['p_loss_after_loss']:.3f} vs P(loss|rx) {links[node]['p_loss_after_receive']:.3f}, "
              f"slot survival {np.round(links[node]['slot_survival'], 2).tolist()}", flush=True)
    allB = np.vstack([seqs[k][:, :P] for k in seqs])
    allB = allB[allB.any(axis=1)]
    emp_all = np.bincount(pattern_index(allB), minlength=2 ** P).astype(float)
    emp_node = {}
    for node, B in seqs.items():
        B8 = B[:, :P][B[:, :P].any(axis=1)]
        emp_node[node] = np.bincount(pattern_index(B8), minlength=2 ** P).astype(float)

    res = {"geometry": {"n": n, "m": m, "P": P, "frame_seed": 1234, "n_signals": N_SIGNALS,
                        "block_slots": "first eight of nine transmissions per minute, time order",
                        "min_mass_for_worst_case": MIN_MASS},
           "links": links,
           "pooled_slot_survival": allB.mean(axis=0).tolist(),
           "pooled_loss_rate": float(1 - allB.mean()),
           "pooled_count_distribution": np.bincount(allB.sum(axis=1), minlength=P + 1).tolist(),
           "families": {}}
    for src, fam in FAMILIES:
        X = pool(src, fam)
        E = np.sum(X ** 2, axis=0)
        Y = F.T @ X
        T = np.array([np.sum(Y[p] ** 2, axis=0) for p in PK])
        ratios = np.ones((2 ** P, X.shape[1]))
        for i in range(1, 2 ** P):
            S = np.where(MASKS[i])[0]
            ratios[i] = (n / (g * len(S))) * T[S].sum(axis=0) / E
        fr = {"empirical_pooled": evaluate(ratios, E, emp_all)}
        per_node = {nd: evaluate(ratios, E, p) for nd, p in emp_node.items()}
        fr["empirical_per_node_worst"] = {
            "worst_block_bias_index_order": max(v["worst_block_bias_index_order"] for v in per_node.values()),
            "worst_pool_mean_bias_index_order": max(v["worst_pool_mean_bias_index_order"] for v in per_node.values()),
            "worst_level_bias_index_order": max(abs(v["level_bias_index_order"]) for v in per_node.values()),
            "worst_gap_to_law_index_order": max(v["worst_gap_to_law_index_order"] for v in per_node.values()),
            "worst_block_bias_random_order": max(v["worst_block_bias_random_order"] for v in per_node.values())}
        fit = {nd: evaluate(ratios, E, gilbert_probs(links[nd]["gilbert_p_gb"], links[nd]["gilbert_p_bg"])) for nd in links}
        fr["gilbert_fitted_per_node_worst"] = {
            "worst_block_bias_index_order": max(v["worst_block_bias_index_order"] for v in fit.values()),
            "worst_pool_mean_bias_index_order": max(v["worst_pool_mean_bias_index_order"] for v in fit.values()),
            "worst_level_bias_index_order": max(abs(v["level_bias_index_order"]) for v in fit.values()),
            "worst_gap_to_law_index_order": max(v["worst_gap_to_law_index_order"] for v in fit.values())}
        res["families"][f"{src}_{fam}"] = fr
        e, pn, gf = fr["empirical_pooled"], fr["empirical_per_node_worst"], fr["gilbert_fitted_per_node_worst"]
        print(f"{fam:11s} emp pooled: block {e['worst_block_bias_index_order']:.3f} mean {e['worst_pool_mean_bias_index_order']:.3f} "
              f"level {e['level_bias_index_order']:+.4f} gap {e['worst_gap_to_law_index_order']:.3f} perm {e['worst_block_bias_random_order']:.1e} | "
              f"per node: block {pn['worst_block_bias_index_order']:.3f} mean {pn['worst_pool_mean_bias_index_order']:.3f} level {pn['worst_level_bias_index_order']:.4f} | "
              f"fitted: block {gf['worst_block_bias_index_order']:.3f} mean {gf['worst_pool_mean_bias_index_order']:.3f}", flush=True)
    (HERE / "results" / "trace_driven_loss.json").write_text(json.dumps(res, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
