"""When the frame estimates the block energy better than a repetition code,
and when it does not: the packet-energy concentration and the kurtosis rule.

Both codes are unit-norm tight frames of redundancy two at the same 64 B, and
both are read by the same rescaled estimator. For one block x, with packet
energies T_p = x' G_p x and k of the P packets surviving uniformly at random,
the relative mean-square error of the estimate is exactly

    (P - k) / (k (P - 1)) * kappa(x),   kappa(x) = P sum_p T_p^2 / (A E)^2 - 1,

the squared coefficient of variation of the packet energies. The survivor
count enters through the first factor alone, so the code that has the smaller
mean kappa on a family of blocks has the smaller error at every count.

  A  The per-block law against direct enumeration of every packet pattern,
     for the frame and for the repetition code, on every family.
  B  The repetition code in closed form. Its kappa is a quadratic form in the
     energy shares w_i = x_i^2 / E of the samples, (P / A^2) w' N w - 1, with
     N_ij the number of packets that carry both sample i and sample j. Its
     maximum over all blocks is P / A - 1, attained by a block with one
     nonzero sample. When the shares are exchangeable its mean is
     (n - g) / (g (n - 1)) * (gamma - 1), with gamma = n sum_i x_i^4 / E^2 the
     sample kurtosis of the block.
  C  The frame. Mean kappa under the isotropic model, and the range of kappa
     over the unit sphere. The range is a numerical search (projected
     gradient ascent and descent from many random starts), so each end is
     the best value found and not a certified optimum.
  D  Impulsive families, which the main validation does not contain: blocks
     with j nonzero samples at random positions, a unit spike in white noise
     at a stated signal-to-noise ratio, and a decaying resonance that starts
     at a random sample.
  E  The rule. The threshold kurtosis at which the two codes tie, and for
     every family the measured mean kappa of each code, the error of each at
     every packet count and the code the rule selects.
  F  A sweep across the tie. A unit spike in white noise, with the
     signal-to-noise ratio stepped from -10 to 25 dB, moves the mean block
     kurtosis continuously from the Gaussian value to its maximum.
  G  The departure of the frame's measured error from the count-only law of
     the manuscript, sqrt(2 (n-1)(m-s) / ((n+2) s (m-1))), on every family.

No data enter beyond the nine pools of the main validation, which are rebuilt
with its seeds, and the synthetic impulsive families, which carry their own.

Output: results/concentration_rule.json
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
IMPULSIVE_SEED = 20261224
SEARCH_SEED = 4242
SEARCH_STARTS = 4000
SEARCH_STEPS = 3000
SEARCH_STEP = 0.1       # a step of 0.5 overshoots on the ascent and never settles

F = eqnorm_tight_frame(m, n, FRAME_SEED).T
PK = [np.asarray(p, dtype=int) for p in packet_map(m, P, "stride")]
G_p = np.array([F[:, p] @ F[:, p].T for p in PK])
assert np.allclose(G_p.sum(axis=0), A * np.eye(n))

REP_PK = [[p, p + 8, (p + REP_OFFSET) % 8, (p + REP_OFFSET) % 8 + 8] for p in range(P)]
N_co = np.zeros((n, n))
for q in REP_PK:
    for i in q:
        for j in q:
            N_co[i, j] += 1
assert np.all(np.diag(N_co) == A)

PATTERNS = {k: list(itertools.combinations(range(P), k)) for k in range(1, P)}


def count_factor(k: int) -> float:
    return (P - k) / (k * (P - 1))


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


def sparse_blocks(j: int, rs) -> np.ndarray:
    """j nonzero Gaussian samples at positions drawn without replacement."""
    X = np.zeros((n, N_SIGNALS))
    for b in range(N_SIGNALS):
        X[rs.choice(n, j, replace=False), b] = rs.standard_normal(j)
    return X


def spike_in_noise(snr_db: float, rs) -> np.ndarray:
    """A unit spike at a random sample, in white noise whose total energy
    over the block is the spike energy divided by the stated ratio."""
    sigma = math.sqrt(10 ** (-snr_db / 10) / n)
    X = sigma * rs.standard_normal((n, N_SIGNALS))
    pos = rs.integers(0, n, N_SIGNALS)
    X[pos, np.arange(N_SIGNALS)] += rs.choice([-1.0, 1.0], N_SIGNALS)
    return X


def ringdown(tau: float, rs) -> np.ndarray:
    """A decaying resonance exp(-t / tau) cos(w t + phase) that starts at a
    random sample of the block, with the resonance between 0.15 and 0.45 of
    the sampling rate. tau is the decay time in samples."""
    X = np.zeros((n, N_SIGNALS))
    t = np.arange(n)
    for b in range(N_SIGNALS):
        t0 = rs.integers(0, n)
        w = 2 * math.pi * rs.uniform(0.15, 0.45)
        ph = rs.uniform(0, 2 * math.pi)
        d = t[t0:] - t0
        X[t0:, b] = np.exp(-d / tau) * np.cos(w * d + ph)
    return drop_zero_energy(X)


MAIN = ([("corpus", f) for f in ("white", "smooth", "step", "ar1")]
        + [("cwru", f) for f in ("all", "normal", "inner_race", "ball", "outer_race")])
LABEL = {"white": "White", "smooth": "Low-pass", "step": "Piecewise-constant",
         "ar1": "Autoregressive", "all": "Bearing, pooled", "normal": "Bearing, normal",
         "inner_race": "Bearing, inner race", "ball": "Bearing, ball",
         "outer_race": "Bearing, outer race"}


def law(s: int) -> float:
    return math.sqrt(2 * (n - 1) * (m - s) / ((n + 2) * s * (m - 1)))


def kappa_of(T, E):
    return P * np.sum(T ** 2, axis=0) / (A * E) ** 2 - 1


def enumerate_rrms(T, E, k):
    ms = [np.mean(((P / (A * k)) * T[list(S)].sum(axis=0) / E - 1) ** 2) for S in PATTERNS[k]]
    return math.sqrt(float(np.mean(ms)))


out = {"geometry": {"n": n, "m": m, "P": P, "g": g, "A": A, "frame_seed": FRAME_SEED,
                    "n_signals": N_SIGNALS, "repetition_packets": REP_PK,
                    "impulsive_seed": IMPULSIVE_SEED}}

# ----------------------------------------------- B. repetition, closed form --
kap_rep_max = P / A - 1
e1 = np.zeros((n, n))
np.fill_diagonal(e1, 1.0)
T1 = np.array([np.sum(e1[q] ** 2, axis=0) for q in REP_PK])
kap_one_sample = kappa_of(T1, np.ones(n))
slope = (n - g) / (g * (n - 1))
gamma_gauss = 3 * n / (n + 2)
out["B_repetition"] = {
    "kappa_max_closed_form": kap_rep_max,
    "kappa_one_nonzero_sample_min": float(kap_one_sample.min()),
    "kappa_one_nonzero_sample_max": float(kap_one_sample.max()),
    "exchangeable_slope": slope,
    "gaussian_block_kurtosis": gamma_gauss,
    "kappa_isotropic": slope * (gamma_gauss - 1),
    "rrms_worst_by_k": {str(k): math.sqrt(count_factor(k) * kap_rep_max) for k in range(1, P)}}

# ------------------------------------------------------------ C. the frame --
c_frame = float(np.sum(G_p ** 2))
kap_frame_iso = (P / A ** 2) * (P * g ** 2 + 2 * c_frame) / (n * (n + 2)) - 1


def kappa_unit(U):
    """kappa of the frame for unit columns U, and the packet energies."""
    T = np.einsum("ib,pij,jb->pb", U, G_p, U)
    return P * np.sum(T ** 2, axis=0) / A ** 2 - 1, T


def search(sign: float, rs):
    """Projected gradient ascent (sign = +1) or descent (sign = -1) of
    sum_p (u' G_p u)^2 over the unit sphere, from random starts."""
    U = rs.standard_normal((n, SEARCH_STARTS))
    U /= np.linalg.norm(U, axis=0)
    for _ in range(SEARCH_STEPS):
        _, T = kappa_unit(U)
        grad = 4 * np.einsum("pb,pij,jb->ib", T, G_p, U)
        grad -= U * np.sum(U * grad, axis=0)
        U = U + sign * SEARCH_STEP * grad
        U /= np.linalg.norm(U, axis=0)
    kap, _ = kappa_unit(U)
    return kap


_ev = [np.linalg.eigh(G) for G in G_p]
_pstar = int(np.argmax([w[-1] for w, _ in _ev]))
lam_star, v_star = float(_ev[_pstar][0][-1]), _ev[_pstar][1][:, -1]
rs_search = np.random.default_rng(SEARCH_SEED)
kap_hi = search(+1.0, rs_search)
kap_lo = search(-1.0, rs_search)
out["C_frame"] = {
    "c": c_frame,
    "kappa_isotropic": kap_frame_iso,
    "search_starts": SEARCH_STARTS, "search_steps": SEARCH_STEPS, "search_seed": SEARCH_SEED,
    # A certificate: T_p <= lambda* E and sum_p T_p = A E give
    # kappa <= P lambda* / A - 1, lambda* the largest eigenvalue of any G_p.
    "largest_packet_eigenvalue": lam_star,
    "kappa_upper_bound": P * lam_star / A - 1,
    "kappa_at_top_packet_eigenvector": float(kappa_unit(v_star[:, None])[0][0]),
    "kappa_largest_found": float(kap_hi.max()),
    "share_of_starts_above_repetition_maximum": float(np.mean(kap_hi > P / A - 1)),
    "kappa_smallest_found": float(kap_lo.min()),
    "starts_within_1e-6_of_largest": int(np.sum(kap_hi > kap_hi.max() - 1e-6)),
    "starts_within_1e-6_of_smallest": int(np.sum(kap_lo < kap_lo.min() + 1e-6)),
    "rrms_largest_found_by_k": {str(k): math.sqrt(count_factor(k) * float(kap_hi.max()))
                                for k in range(1, P)}}

# ------------------------------------------------------------- E. the rule --
gamma_tie_iso = 1 + kap_frame_iso / slope
out["E_rule"] = {"gamma_at_tie_with_isotropic_frame": gamma_tie_iso,
                 "gamma_at_tie_with_orthonormal_packets": gamma_gauss}

# ---------------------------------------------------------------- families --
rs_imp = np.random.default_rng(IMPULSIVE_SEED)
pools = [(f, LABEL[f], "main", pool(src, f)) for src, f in MAIN]
for j in (1, 2, 4, 8):
    pools.append((f"sparse_{j}", f"{j} nonzero of 16", "impulsive", sparse_blocks(j, rs_imp)))
for snr in (20, 10, 0):
    pools.append((f"spike_{snr}dB", f"Spike in noise, {snr} dB", "impulsive", spike_in_noise(snr, rs_imp)))
for tau in (1, 2, 4, 8):
    pools.append((f"ringdown_tau{tau}", f"Decaying resonance, decay {tau} samples", "impulsive", ringdown(tau, rs_imp)))

fam = {}
worst_law_gap = 0.0
worst_quad_gap = 0.0
largest_block_kappa_frame = 0.0
for key, label, group, X in pools:
    E = np.sum(X ** 2, axis=0)
    Y = F.T @ X
    Tf = np.array([np.sum(Y[p] ** 2, axis=0) for p in PK])
    Tr = np.array([np.sum(X[q] ** 2, axis=0) for q in REP_PK])
    kf, kr = kappa_of(Tf, E), kappa_of(Tr, E)
    W = X ** 2 / E
    kr_quad = (P / A ** 2) * np.einsum("ib,ij,jb->b", W, N_co, W) - 1
    worst_quad_gap = max(worst_quad_gap, float(np.max(np.abs(kr - kr_quad))))
    gamma = n * np.sum(X ** 4, axis=0) / E ** 2
    by_k = []
    for k in range(1, P):
        fr, rp = enumerate_rrms(Tf, E, k), enumerate_rrms(Tr, E, k)
        fr_law = math.sqrt(count_factor(k) * float(kf.mean()))
        rp_law = math.sqrt(count_factor(k) * float(kr.mean()))
        worst_law_gap = max(worst_law_gap, abs(fr - fr_law), abs(rp - rp_law))
        by_k.append({"packets_surviving": k, "frame_rrms": fr, "repetition_rrms": rp})
    largest_block_kappa_frame = max(largest_block_kappa_frame, float(kf.max()))
    kap_exch = slope * (float(gamma.mean()) - 1)
    dep = [by_k[k - 1]["frame_rrms"] / law(g * k) - 1 for k in range(1, P)]
    fam[key] = {
        "label": label, "group": group, "blocks": int(X.shape[1]),
        "mean_block_kurtosis": float(gamma.mean()),
        "kappa_frame": float(kf.mean()), "kappa_frame_block_max": float(kf.max()),
        "kappa_repetition": float(kr.mean()), "kappa_repetition_block_max": float(kr.max()),
        "kappa_repetition_exchangeable_formula": kap_exch,
        "ratio_repetition_to_frame_rrms": math.sqrt(float(kr.mean()) / float(kf.mean())),
        "more_accurate_code": "frame" if kf.mean() < kr.mean() else "repetition",
        "kurtosis_rule_selects": "frame" if gamma.mean() > gamma_tie_iso else "repetition",
        "frame_departure_from_count_only_law_half_loss": dep[P // 2 - 1],
        "frame_departure_from_count_only_law_max_abs": max(abs(d) for d in dep),
        "by_k": by_k}

# ---------------------------------------------------- F. sweep across the tie --
rs_sweep = np.random.default_rng(IMPULSIVE_SEED + 1)
sweep = []
for snr in np.arange(-10.0, 25.1, 2.5):
    X = spike_in_noise(float(snr), rs_sweep)
    E = np.sum(X ** 2, axis=0)
    Y = F.T @ X
    Tf = np.array([np.sum(Y[p] ** 2, axis=0) for p in PK])
    Tr = np.array([np.sum(X[q] ** 2, axis=0) for q in REP_PK])
    gamma = float(np.mean(n * np.sum(X ** 4, axis=0) / E ** 2))
    kf, kr = float(kappa_of(Tf, E).mean()), float(kappa_of(Tr, E).mean())
    sweep.append({"snr_db": float(snr), "mean_block_kurtosis": gamma,
                  "kappa_frame": kf, "kappa_repetition": kr,
                  "frame_rrms_half_loss": math.sqrt(count_factor(P // 2) * kf),
                  "repetition_rrms_half_loss": math.sqrt(count_factor(P // 2) * kr),
                  "repetition_rrms_half_loss_exchangeable_formula":
                      math.sqrt(count_factor(P // 2) * slope * (gamma - 1))})
out["F_sweep"] = sweep
cross = [(a, b) for a, b in zip(sweep, sweep[1:])
         if (a["kappa_repetition"] - a["kappa_frame"]) * (b["kappa_repetition"] - b["kappa_frame"]) <= 0]
if cross:
    a, b = cross[0]
    da, db = a["kappa_repetition"] - a["kappa_frame"], b["kappa_repetition"] - b["kappa_frame"]
    t = da / (da - db)
    out["E_rule"]["sweep_crossing_kurtosis"] = a["mean_block_kurtosis"] + t * (b["mean_block_kurtosis"] - a["mean_block_kurtosis"])
    out["E_rule"]["sweep_crossing_snr_db"] = a["snr_db"] + t * (b["snr_db"] - a["snr_db"])

out["A_per_block_law"] = {"max_abs_rrms_gap_law_vs_enumeration": worst_law_gap,
                          "max_abs_gap_quadratic_form_vs_packet_energies": worst_quad_gap}
out["C_frame"]["kappa_largest_over_all_blocks_of_all_families"] = largest_block_kappa_frame
out["families"] = fam
rule_ok = [k for k, r in fam.items() if r["more_accurate_code"] == r["kurtosis_rule_selects"]]
out["E_rule"]["families_where_rule_selects_the_more_accurate_code"] = len(rule_ok)
out["E_rule"]["families_total"] = len(fam)
out["E_rule"]["families_where_rule_fails"] = [k for k in fam if k not in rule_ok]
imp = [r for r in fam.values() if r["group"] == "impulsive"]
h = P // 2 - 1
out["summary_half_loss"] = {
    "frame_rrms_range_all_families": [min(r["by_k"][h]["frame_rrms"] for r in fam.values()),
                                      max(r["by_k"][h]["frame_rrms"] for r in fam.values())],
    "repetition_rrms_range_all_families": [min(r["by_k"][h]["repetition_rrms"] for r in fam.values()),
                                           max(r["by_k"][h]["repetition_rrms"] for r in fam.values())],
    "frame_rrms_range_impulsive": [min(r["by_k"][h]["frame_rrms"] for r in imp),
                                   max(r["by_k"][h]["frame_rrms"] for r in imp)],
    "repetition_rrms_range_impulsive": [min(r["by_k"][h]["repetition_rrms"] for r in imp),
                                        max(r["by_k"][h]["repetition_rrms"] for r in imp)],
    "frame_departure_from_law_range_impulsive": [min(r["frame_departure_from_count_only_law_half_loss"] for r in imp),
                                                 max(r["frame_departure_from_count_only_law_half_loss"] for r in imp)],
    "frame_departure_from_law_max_abs_all_families_all_counts":
        max(r["frame_departure_from_count_only_law_max_abs"] for r in fam.values()),
    "kappa_frame_range_all_families": [min(r["kappa_frame"] for r in fam.values()),
                                       max(r["kappa_frame"] for r in fam.values())],
    "kappa_repetition_range_all_families": [min(r["kappa_repetition"] for r in fam.values()),
                                            max(r["kappa_repetition"] for r in fam.values())]}

(HERE / "results").mkdir(exist_ok=True)
(HERE / "results" / "concentration_rule.json").write_text(json.dumps(out, indent=1), encoding="utf-8")

print(f"per-block law vs enumeration: max gap {worst_law_gap:.1e}; quadratic form: {worst_quad_gap:.1e}")
print(f"repetition: kappa max {kap_rep_max:.4f} (one nonzero sample gives "
      f"{kap_one_sample.min():.4f}..{kap_one_sample.max():.4f}), isotropic {slope * (gamma_gauss - 1):.4f}")
print(f"frame: c {c_frame:.4f}, kappa isotropic {kap_frame_iso:.4f}, search range "
      f"{kap_lo.min():.4f}..{kap_hi.max():.4f}, largest over data blocks {largest_block_kappa_frame:.4f}")
print(f"tie kurtosis: {gamma_tie_iso:.4f} (orthonormal packets {gamma_gauss:.4f})")
print(f"{'family':40s} {'kurt':>6s} {'k_frame':>8s} {'k_rep':>8s} {'k_rep_ex':>8s} {'frame@4':>8s} {'rep@4':>8s}  better / rule")
for key, r in fam.items():
    print(f"{r['label']:40s} {r['mean_block_kurtosis']:6.2f} {r['kappa_frame']:8.4f} {r['kappa_repetition']:8.4f}"
          f" {r['kappa_repetition_exchangeable_formula']:8.4f} {100 * r['by_k'][h]['frame_rrms']:7.1f}% {100 * r['by_k'][h]['repetition_rrms']:7.1f}%"
          f"  {r['more_accurate_code']} / {r['kurtosis_rule_selects']}")
print("sweep:", " ".join(f"{r['snr_db']:+.1f}dB:{r['mean_block_kurtosis']:.2f}/{100 * r['frame_rrms_half_loss']:.1f}/{100 * r['repetition_rrms_half_loss']:.1f}" for r in sweep))
print("crossing at kurtosis", out["E_rule"].get("sweep_crossing_kurtosis"), "snr", out["E_rule"].get("sweep_crossing_snr_db"))
print("summary", json.dumps(out["summary_half_loss"]))
print(f"rule agrees on {len(rule_ok)} of {len(fam)} families; fails on {out['E_rule']['families_where_rule_fails']}")
