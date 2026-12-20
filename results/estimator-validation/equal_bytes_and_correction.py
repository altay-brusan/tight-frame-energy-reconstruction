"""Equal-bytes baselines, the exact packet-level error law, the pattern-aware
correction and the energy-weighted level bias of the decode-free estimate.

Answers the independent referee review of draft v22 (20 Dec 2026), findings
R1, R3, R4, R7 and R8. Everything is computed on the frame the codec ships and
on the nine signal pools of the main validation, rebuilt with its seeds
exactly as erasure_bias_bound.py rebuilds them. No new data enter.

  A  Equal-bytes baselines at every packet count. The frame (64 B) against
     an interleaved repetition code at the same 64 B, in which every sample
     rides in two different packets (packet p carries samples p, p+8, q, q+8
     with q = (p + 3) mod 8), and against the raw samples at 32 B (packet p
     carries samples p and p+8). The same rescaled estimator is applied to
     each, which is Eq. (6) with the standard basis or its repetition as the
     frame. Reported per family: RRMS error over all patterns and blocks,
     the worst bias at a fixed pattern over blocks, and how many patterns
     still determine the waveform.
  B  The exact packet-level error law. Under uniform packet loss
     E tr(G_S^2) = (k/P) c + k(k-1)/(P(P-1)) (A^2 n - c), c = sum_p ||G_p||_F^2,
     which is Eq. (11) with the pair-inclusion probability of whole packets.
     Checked against direct enumeration of the 255 patterns.
  C  The packet-level scale of the error. For one block, sampling k of P
     packet totals T_p without replacement gives the relative mean-square
     error (P-k)/(k(P-1)) * (P sum_p T_p^2 / (A E)^2 - 1) exactly, so the
     family scale is kappa = mean over blocks of the bracket.
  D  The pattern-aware correction Ehat / tr(M_S Rhat), Rhat the second moment
     of the block direction estimated from the even-indexed blocks and
     tested on the odd-indexed ones, and Rhat taken from the normal baseline
     and applied to the three faulted conditions.
  E  The bias of a level (a ratio of sums) at a fixed pattern, which is
     tr((M_S - I) (R_x - I/n)) with the energy-weighted R_x.

Output: results/equal_bytes_and_correction.json
"""
from __future__ import annotations

import itertools
import json
import math
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
LIB = HERE.parent.parent / "library"
sys.path.insert(0, str(LIB / "c"))
sys.path.insert(0, str(LIB / "host"))
sys.path.insert(0, str(HERE))

from frame_table_gen import eqnorm_tight_frame, packet_map     # noqa: E402

n, m, P = 16, 32, 8
g = m // P
A = m / n
FRAME_SEED = 1234
N_SIGNALS = 4000
REP_OFFSET = 3

F = eqnorm_tight_frame(m, n, FRAME_SEED).T
PK = [np.asarray(p, dtype=int) for p in packet_map(m, P, "stride")]
G_p = [F[:, p] @ F[:, p].T for p in PK]
assert np.allclose(sum(G_p), A * np.eye(n))

REP_PK = [[p, p + 8, (p + REP_OFFSET) % 8, (p + REP_OFFSET) % 8 + 8] for p in range(P)]
RAW_PK = [[p, p + 8] for p in range(P)]
cnt = np.zeros(n)
for q in REP_PK:
    cnt[q] += 1
assert np.all(cnt == 2)

PATTERNS = {k: list(itertools.combinations(range(P), k)) for k in range(1, P + 1)}


def law(s: int) -> float:
    return math.sqrt(2 * (n - 1) * (m - s) / ((n + 2) * s * (m - 1)))


# ------------------------------------------------------------ signal pools --
def drop_zero_energy(Xp):
    return Xp[:, np.sum(Xp ** 2, axis=0) > 0]


def take(Xp, count, rs):
    have = Xp.shape[1]
    if have == count:
        return Xp
    if have > count:
        return Xp[:, np.linspace(0, have - 1, count).round().astype(int)]
    return Xp[:, rs.integers(0, have, count)]


def pool(source: str, family: str) -> np.ndarray:
    rs = np.random.default_rng(90210)
    if source == "corpus":
        from corpora import make_corpus
        X = make_corpus(family, n, N_SIGNALS, seed=20260810).T
    else:
        from cwru_loader import load_group
        X, _ = load_group(family, n=n, count=N_SIGNALS)
    return take(drop_zero_energy(np.ascontiguousarray(X, dtype=float)), N_SIGNALS, rs)


FAMILIES = ([("corpus", f) for f in ("white", "smooth", "step", "ar1")]
            + [("cwru", f) for f in ("all", "normal", "inner_race", "ball", "outer_race")])
LABEL = {"white": "White", "smooth": "Low-pass", "step": "Piecewise-constant",
         "ar1": "Autoregressive", "all": "Bearing, pooled", "normal": "Bearing, normal",
         "inner_race": "Bearing, inner race", "ball": "Bearing, ball",
         "outer_race": "Bearing, outer race"}


def scheme_stats(T, E, k, n_kept_per_packet, n_total):
    """RRMS over all patterns and blocks, and worst |pattern bias| over blocks.
    T: (P, N) packet energies. Estimator (n_total / kept) * sum of survivors."""
    ms, worst = [], 0.0
    for S in PATTERNS[k]:
        est = (n_total / (n_kept_per_packet * k)) * T[list(S)].sum(axis=0)
        ratio = est / E - 1.0
        ms.append(float(np.mean(ratio ** 2)))
        worst = max(worst, abs(float(ratio.mean())))
    return math.sqrt(float(np.mean(ms))), worst


def iso_rrms_diag(counts_per_pattern, s):
    """Isotropic RRMS of the rescaled estimator for a diagonal M_S."""
    xi = n * np.sum(counts_per_pattern ** 2) / s ** 2
    return math.sqrt(2 * (xi - 1) / (n + 2))


def iso_rrms_frame(S):
    s = g * len(S)
    lam = np.linalg.eigvalsh(sum(G_p[p] for p in S))
    xi = n * np.sum(lam ** 2) / s ** 2
    return math.sqrt(2 * (xi - 1) / (n + 2))


out = {"geometry": {"n": n, "m": m, "P": P, "g": g, "frame_seed": FRAME_SEED,
                    "n_signals": N_SIGNALS, "repetition_offset": REP_OFFSET,
                    "repetition_packets": REP_PK, "raw_packets": RAW_PK}}

# ------------------------------------------- A0. isotropic, closed form --
iso = []
for k in range(1, P):
    fr = np.array([iso_rrms_frame(S) for S in PATTERNS[k]])
    rp, lost = [], 0
    for S in PATTERNS[k]:
        c = np.zeros(n)
        for p in S:
            c[REP_PK[p]] += 1
        rp.append(iso_rrms_diag(c, 4 * k))
        lost += int((c == 0).any())
    rp = np.array(rp)
    iso.append({"packets_surviving": k,
                "frame_typical": math.sqrt(float(np.mean(fr ** 2))),
                "frame_best": float(fr.min()), "frame_worst": float(fr.max()),
                "repetition_typical": math.sqrt(float(np.mean(rp ** 2))),
                "repetition_best": float(rp.min()), "repetition_worst": float(rp.max()),
                "raw_law": math.sqrt(2 * (n - 2 * k) / ((n + 2) * 2 * k)),
                "n_patterns": len(PATTERNS[k]),
                "repetition_patterns_losing_a_sample": lost,
                "frame_patterns_not_invertible": 0 if k >= 4 else len(PATTERNS[k])})
out["A0_isotropic"] = iso

# ------------------------------------------------ B. exact packet-level law --
c_frame = float(sum(np.linalg.norm(Gp, "fro") ** 2 for Gp in G_p))
rowsB = []
for k in range(1, P + 1):
    s = g * k
    t_formula = (k / P) * c_frame + k * (k - 1) / (P * (P - 1)) * (A * A * n - c_frame)
    t_enum = float(np.mean([np.sum(np.linalg.eigvalsh(sum(G_p[p] for p in S)) ** 2)
                            for S in PATTERNS[k]]))
    xi = n * t_formula / s ** 2
    exact = math.sqrt(max(0.0, 2 * (xi - 1) / (n + 2)))
    rowsB.append({"packets_surviving": k, "s": s, "E_trGS2_formula": t_formula,
                  "E_trGS2_enumerated": t_enum, "rrms_exact_packet": exact,
                  "rrms_eq12": law(s),
                  "eq12_rel_gap": (law(s) - exact) / exact if exact > 0 else 0.0})
out["B_packet_law"] = {"c": c_frame,
                       "rows": rowsB,
                       "max_abs_formula_minus_enum": max(abs(r["E_trGS2_formula"] - r["E_trGS2_enumerated"]) for r in rowsB),
                       "max_eq12_rel_gap": max(abs(r["eq12_rel_gap"]) for r in rowsB[:-1])}
kappa_iso = (P / A ** 2) * (P * g ** 2 + 2 * c_frame) / (n * (n + 2)) - 1
out["B_packet_law"]["kappa_isotropic"] = kappa_iso

# --------------------------------------------------------------- families --
fam_rows = {}
X_by = {}
for src, fam in FAMILIES:
    X = pool(src, fam)
    X_by[fam] = X
    E = np.sum(X ** 2, axis=0)
    Y = F.T @ X
    Tf = np.array([np.sum(Y[p] ** 2, axis=0) for p in PK])
    Tr = np.array([np.sum(X[q] ** 2, axis=0) for q in REP_PK])
    Tw = np.array([np.sum(X[q] ** 2, axis=0) for q in RAW_PK])
    row = {"label": LABEL[fam], "by_k": []}
    for k in range(1, P):
        fr = scheme_stats(Tf, E, k, g, m / A)
        rp = scheme_stats(Tr, E, k, 4, n)
        rw = scheme_stats(Tw, E, k, 2, n)
        row["by_k"].append({"packets_surviving": k,
                            "frame_rrms": fr[0], "frame_worst_pattern_bias": fr[1],
                            "repetition_rrms": rp[0], "repetition_worst_pattern_bias": rp[1],
                            "raw_rrms": rw[0], "raw_worst_pattern_bias": rw[1]})
    # C. packet-level scale
    kap = float(np.mean(P * np.sum(Tf ** 2, axis=0) / (A * E) ** 2 - 1))
    kap_coef = float(np.mean(A ** 2 * np.sum(Y ** 4, axis=0) / np.sum(Y ** 2, axis=0) ** 2))
    pred = [math.sqrt((P - k) / (k * (P - 1)) * kap) for k in range(1, P)]
    meas = [r["frame_rrms"] for r in row["by_k"]]
    row["C_scale"] = {"kappa_packet": kap, "kappa_packet_over_isotropic": kap / kappa_iso,
                      "coefficient_quantity_printed_in_v22": kap_coef,
                      "max_rel_gap_prediction_vs_enumeration":
                          max(abs(a / b - 1) for a, b in zip(pred, meas))}
    # D/E at half loss, plus the block-ratio and energy-weighted biases
    U = X / np.sqrt(E)
    ev, od = U[:, 0::2], U[:, 1::2]
    R_tr = ev @ ev.T / ev.shape[1]
    R_x = (X @ X.T) / np.sum(E)
    R_blk = U @ U.T / U.shape[1]
    E_od, Tf_od = E[1::2], Tf[:, 1::2]
    worst_raw = worst_cor = 0.0
    ms_raw, ms_cor = [], []
    worst_level = worst_block = 0.0
    k = P // 2
    s = g * k
    for S in PATTERNS[k]:
        M = (n / s) * sum(G_p[p] for p in S)
        ratio = ((m / (A * s)) * Tf_od[list(S)].sum(axis=0)) / E_od
        cor = ratio / float(np.trace(M @ R_tr))
        worst_raw = max(worst_raw, abs(float(ratio.mean()) - 1))
        worst_cor = max(worst_cor, abs(float(cor.mean()) - 1))
        ms_raw.append(float(np.mean((ratio - 1) ** 2)))
        ms_cor.append(float(np.mean((cor - 1) ** 2)))
        worst_level = max(worst_level, abs(float(np.trace(M @ R_x)) - 1))
        worst_block = max(worst_block, abs(float(np.trace(M @ R_blk)) - 1))
    row["D_correction_half_loss"] = {
        "test_worst_pattern_bias_uncorrected": worst_raw,
        "test_worst_pattern_bias_corrected": worst_cor,
        "test_rrms_uncorrected": math.sqrt(float(np.mean(ms_raw))),
        "test_rrms_corrected": math.sqrt(float(np.mean(ms_cor)))}
    row["E_level_bias_half_loss"] = {"worst_block_ratio_bias": worst_block,
                                     "worst_energy_weighted_bias": worst_level}
    fam_rows[fam] = row

# D. transfer of Rhat from the normal baseline to the faulted conditions
Xn = X_by["normal"]
Un = Xn / np.sqrt(np.sum(Xn ** 2, axis=0))
R_base = Un[:, 0::2] @ Un[:, 0::2].T / Un[:, 0::2].shape[1]
for fam in ("inner_race", "ball", "outer_race"):
    X = X_by[fam]
    E = np.sum(X ** 2, axis=0)
    Y = F.T @ X
    Tf = np.array([np.sum(Y[p] ** 2, axis=0) for p in PK])
    k = P // 2
    s = g * k
    worst = 0.0
    for S in PATTERNS[k]:
        M = (n / s) * sum(G_p[p] for p in S)
        ratio = ((m / (A * s)) * Tf[:, 1::2][list(S)].sum(axis=0)) / E[1::2]
        worst = max(worst, abs(float((ratio / float(np.trace(M @ R_base))).mean()) - 1))
    fam_rows[fam]["D_correction_half_loss"]["test_worst_pattern_bias_with_baseline_Rhat"] = worst

out["families"] = fam_rows

# Burst per-block bias, read from the record erasure_bias_bound.py wrote.
eb = json.loads((HERE / "results" / "erasure_bias_bound.json").read_text(encoding="utf-8"))
for key, fe in eb["families"].items():
    fam = key.split("_", 1)[1]
    ch = fe["channels"]
    fam_rows[fam]["F_burst_from_erasure_bias_bound"] = {
        "max_block_bias_index_order": max(c["max_abs_block_bias_fixed"] for c in ch),
        "max_pool_mean_bias_at_count_index_order": max(c["max_abs_k_mean_bias_fixed"] for c in ch),
        "max_block_bias_random_order": max(c["max_abs_block_bias_permuted"] for c in ch)}

half = [r["by_k"][P // 2 - 1] for r in fam_rows.values()]
nonwhite = [r["by_k"][P // 2 - 1] for f, r in fam_rows.items() if f != "white"]
out["summary_half_loss"] = {
    "frame_rrms_range_nonwhite": [min(h["frame_rrms"] for h in nonwhite), max(h["frame_rrms"] for h in nonwhite)],
    "repetition_rrms_range_nonwhite": [min(h["repetition_rrms"] for h in nonwhite), max(h["repetition_rrms"] for h in nonwhite)],
    "frame_worst_bias_range_nonwhite": [min(h["frame_worst_pattern_bias"] for h in nonwhite), max(h["frame_worst_pattern_bias"] for h in nonwhite)],
    "repetition_worst_bias_max": max(h["repetition_worst_pattern_bias"] for h in half),
    "corrected_worst_bias_range": [min(r["D_correction_half_loss"]["test_worst_pattern_bias_corrected"] for r in fam_rows.values()),
                                   max(r["D_correction_half_loss"]["test_worst_pattern_bias_corrected"] for r in fam_rows.values())],
    "max_scale_prediction_gap": max(r["C_scale"]["max_rel_gap_prediction_vs_enumeration"] for r in fam_rows.values())}

(HERE / "results").mkdir(exist_ok=True)
(HERE / "results" / "equal_bytes_and_correction.json").write_text(json.dumps(out, indent=1), encoding="utf-8")

print("c =", round(c_frame, 6), " kappa_iso =", round(kappa_iso, 6),
      " max |formula-enum| =", out["B_packet_law"]["max_abs_formula_minus_enum"],
      " max Eq.(12) gap =", round(out["B_packet_law"]["max_eq12_rel_gap"], 5))
for r in iso:
    print(f"iso k={r['packets_surviving']} frame {r['frame_typical']:.4f} [{r['frame_best']:.4f},{r['frame_worst']:.4f}]"
          f"  rep {r['repetition_typical']:.4f} [{r['repetition_best']:.4f},{r['repetition_worst']:.4f}]"
          f" raw {r['raw_law']:.4f}  rep loses a sample on {r['repetition_patterns_losing_a_sample']}/{r['n_patterns']}")
for f, r in fam_rows.items():
    h = r["by_k"][P // 2 - 1]
    d, e, b, cs = r["D_correction_half_loss"], r["E_level_bias_half_loss"], r["F_burst_from_erasure_bias_bound"], r["C_scale"]
    print(f"{f:11s} frame {h['frame_rrms']:.3f}/{h['frame_worst_pattern_bias']:.3f} rep {h['repetition_rrms']:.3f}/{h['repetition_worst_pattern_bias']:.3f}"
          f" raw {h['raw_rrms']:.3f}/{h['raw_worst_pattern_bias']:.3f} | cor {d['test_worst_pattern_bias_uncorrected']:.3f}->{d['test_worst_pattern_bias_corrected']:.4f}"
          f" rrms {d['test_rrms_uncorrected']:.3f}->{d['test_rrms_corrected']:.3f}"
          + (f" base {d['test_worst_pattern_bias_with_baseline_Rhat']:.3f}" if 'test_worst_pattern_bias_with_baseline_Rhat' in d else "")
          + f" | lvl {e['worst_block_ratio_bias']:.3f}/{e['worst_energy_weighted_bias']:.3f} | burst blk {b['max_block_bias_index_order']:.3f}"
          f" | kappa/iso {cs['kappa_packet_over_isotropic']:.3f} gap {cs['max_rel_gap_prediction_vs_enumeration']:.1e}")
