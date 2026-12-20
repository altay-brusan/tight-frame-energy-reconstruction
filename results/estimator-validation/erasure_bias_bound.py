"""Bias of the decode-free estimate when erasures are NOT uniform.

Answers the referee question (TIM-26-10279, Reviewer 3, item 7): how robust is
the unbiasedness and the closed-form error law under nonuniform or correlated
packet loss, and where are the applicability limits?

Theorem 1 of the paper averages over survivor sets drawn uniformly at a given
size. A real link need not do that. This script bounds, enumerates and repairs
what happens when it does not, at the paper's running geometry, on the shipped
frame and on the same ten signal pools the main validation uses. It draws no
new data: every block comes from the pools `claim3_parseval_validation.py`
builds, rebuilt here with the same seeds and the same trimming.

Four blocks:

  A  WORST-CASE BIAS PER PATTERN.  For a fixed survivor set S the ratio of the
     estimate to the truth is u' M_S u (Eq. (7) of the paper), so the bias of
     ANY block at that pattern is bounded by beta(S) = ||M_S - I||_2
     = max_i |(n/s) lambda_i(G_S) - 1|.  The bound is attained by an
     eigenvector of G_S, so it is the exact worst case over all signals.
     Enumerated over all 255 non-empty packet-loss patterns.

  B  SIGNAL-CLASS BIAS.  Averaged over a pool of blocks with direction second
     moment R = E[u u'] (trace 1), the bias at pattern S is exactly
     tr((M_S - I)(R - I/n)), because tr(M_S - I) = 0.  Hoelder's inequality
     factors it: |bias(S)| <= beta(S) * alpha, alpha = ||R - I/n||_* (nuclear
     norm), a pattern factor times a signal anisotropy factor.  alpha = 0 for
     an isotropic pool.  The exact identity is checked against the directly
     measured pattern-conditional bias of every family.

  C  NONUNIFORM PACKET SURVIVAL.  Given k surviving packets, let pi_p be the
     probability that packet p is among them.  The conditional bias of a block
     is (n/(g k)) x'(sum_p (pi_p - k/P) G_p) x / ||x||^2, G_p the Gram matrix
     of packet p's columns.  Uniform marginals (pi_p = k/P) make it vanish for
     every block.  The rank of the P matrices G_p decides whether that is also
     NECESSARY: if they are linearly independent, no other marginals make the
     estimate unbiased for every block.

  D  BURSTY LOSS, EXACTLY.  A two-state Gilbert-Elliott channel (loss certain
     in the bad state, absent in the good one) runs over the eight transmission
     slots of each block, started in its stationary state.  All 256 slot
     patterns are enumerated with their exact probabilities, so nothing here
     carries sampling error from the channel.  Reported per family: the
     survivor-count-conditional bias and RRMS against Eq. (12), with the
     packets sent in index order, and with the transmission order of each
     block permuted uniformly at random.  The permutation makes the survivor
     set uniform given its size for ANY slot-loss process, so Theorem 1 and
     Eq. (12) hold exactly again; the gateway already knows which packet is
     which from the packet index in every header, so the permutation costs
     nothing on the wire.  A persistent loss of the same slots, the worst case
     for a fixed order, is reported as well.

Run:  py -3 erasure_bias_bound.py
Out:  results/erasure_bias_bound.json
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

# ----------------------------------------------------------------- geometry --
n, m, P = 16, 32, 8
g = m // P
r = m / n
FRAME_SEED = 1234
N_SIGNALS = 4000

F = eqnorm_tight_frame(m, n, FRAME_SEED).T          # (n, m), unit-norm columns
pk = packet_map(m, P, "stride")                     # coefficient indices per packet
pk = [np.asarray(p, dtype=int) for p in pk]
assert all(len(p) == g for p in pk)
G_p = [F[:, p] @ F[:, p].T for p in pk]             # packet Gram matrices
assert np.allclose(sum(G_p), r * np.eye(n))

# All 255 non-empty survivor patterns, as boolean masks over packets.
MASKS = np.array([[(b >> p) & 1 for p in range(P)]
                  for b in range(1, 2 ** P)], dtype=bool)
KSURV = MASKS.sum(axis=1)


def law(s: int) -> float:
    """Eq. (12) of the paper: the parameter-free RRMS at s survivors."""
    return math.sqrt(2 * (n - 1) * (m - s) / ((n + 2) * s * (m - 1)))


out = {"geometry": {"n": n, "m": m, "P": P, "g": g, "frame_seed": FRAME_SEED,
                    "packet_map": "stride", "n_signals": N_SIGNALS}}

# ---------------------------------------------- A. worst-case bound per pattern
beta = np.empty(len(MASKS))
for i, mk in enumerate(MASKS):
    k = int(mk.sum())
    s = g * k
    G_S = sum(G_p[p] for p in range(P) if mk[p])
    lam = np.linalg.eigvalsh(G_S)
    beta[i] = np.max(np.abs((n / s) * lam - 1.0))

A_rows = []
for k in range(1, P + 1):
    b = beta[KSURV == k]
    A_rows.append({"packets_surviving": k, "s": g * k, "n_patterns": int(b.size),
                   "beta_min": float(b.min()), "beta_median": float(np.median(b)),
                   "beta_max": float(b.max())})
out["A_worst_case_bound"] = {
    "definition": "beta(S) = ||M_S - I||_2, exact worst case of |Ehat/E - 1| over all blocks at pattern S",
    "rows": A_rows}
print("A  worst-case |bias| over ALL blocks, per pattern (beta = ||M_S - I||_2)")
for row in A_rows:
    print(f"   k={row['packets_surviving']}  s={row['s']:2d}  patterns={row['n_patterns']:3d}"
          f"  beta min/median/max = {row['beta_min']:.4f} / {row['beta_median']:.4f}"
          f" / {row['beta_max']:.4f}")


# ------------------------------------------------------------ signal pools --
def drop_zero_energy(Xp):
    e = np.sum(Xp ** 2, axis=0)
    return Xp[:, e > 0]


def take(Xp, count, rs):
    """Identical to claim3_parseval_validation.take, so the pools match."""
    have = Xp.shape[1]
    if have == count:
        return Xp
    if have > count:
        sel = np.linspace(0, have - 1, count).round().astype(int)
        return Xp[:, sel]
    return Xp[:, rs.integers(0, have, count)]


def pool(source: str, family: str) -> np.ndarray:
    rs = np.random.default_rng(90210)       # the validation's private pool rng
    if source == "corpus":
        from corpora import make_corpus
        X = make_corpus(family, n, N_SIGNALS, seed=20260810).T
    else:
        from cwru_loader import load_group
        X, _ = load_group(family, n=n, count=N_SIGNALS)
    return take(drop_zero_energy(np.ascontiguousarray(X, dtype=float)), N_SIGNALS, rs)


FAMILIES = ([("corpus", f) for f in ("white", "smooth", "step", "ar1")]
            + [("cwru", f) for f in ("all", "normal", "inner_race", "ball", "outer_race")])
RESULT_FILE = {("corpus", f): f"claim3_parseval_results_corpus_{f}.json"
               for f in ("white", "smooth", "step", "ar1")}
RESULT_FILE.update({("cwru", f): f"claim3_parseval_results_cwru_{f}.json"
                    for f in ("all", "normal", "inner_race", "ball", "outer_race")})


# --------------------------------------------- C. nonuniform packet survival
vecG = np.array([Gp.ravel() for Gp in G_p])          # P x n^2
rank_G = int(np.linalg.matrix_rank(vecG))
out["C_packet_marginals"] = {
    "rank_of_packet_grams": rank_G, "P": P,
    "uniform_marginals_necessary": bool(rank_G == P),
    "packet_gram_spectral_norms": [float(np.linalg.norm(Gp, 2)) for Gp in G_p],
    "statement": ("bias_k(x) = (n/(g k)) x'(sum_p (pi_p - k/P) G_p) x / ||x||^2; "
                  "zero for every block iff pi_p = k/P for all p when the G_p are "
                  "linearly independent")}
print(f"\nC  rank of the {P} packet Gram matrices = {rank_G}"
      f"  -> uniform packet marginals are {'necessary and sufficient' if rank_G == P else 'sufficient'}"
      f" for unbiasedness of every block")


# ------------------------------------------------ D. Gilbert-Elliott channel
def ge_pattern_probs(loss: float, burst: float | None) -> np.ndarray:
    """Exact probability of each of the 2^P slot-loss vectors (1 = lost).

    burst=None gives independent loss.  Otherwise a two-state chain with loss
    certain in B, absent in G, mean bad-run length `burst`, stationary loss rate
    `loss`, started in its stationary distribution."""
    if burst is None:
        p_gb, p_bg = loss, 1.0 - loss
    else:
        p_bg = 1.0 / burst
        p_gb = loss * p_bg / (1.0 - loss)
        if not 0.0 <= p_gb <= 1.0:
            raise ValueError(f"loss={loss}, burst={burst} is not a valid chain")
    T = np.array([[1 - p_gb, p_gb], [p_bg, 1 - p_bg]])      # rows: from G, B
    pi0 = np.array([1 - loss, loss])
    probs = np.empty(2 ** P)
    for b in range(2 ** P):
        st = [(b >> p) & 1 for p in range(P)]                  # 1 = bad = lost
        pr = pi0[st[0]]
        for a, c in zip(st[:-1], st[1:]):
            pr *= T[a, c]
        probs[b] = pr
    assert abs(probs.sum() - 1.0) < 1e-12
    return probs


CHANNELS = [(loss, burst) for loss in (0.1, 0.3, 0.5) for burst in (None, 4.0, 8.0)]

# survivor masks indexed like the slot-loss integer b: survivor = not lost
SURV_ALL = np.array([[1 - ((b >> p) & 1) for p in range(P)] for b in range(2 ** P)],
                    dtype=bool)
K_ALL = SURV_ALL.sum(axis=1)

fam_out = {}
print("\nB/D  per family")
for src, fam in FAMILIES:
    X = pool(src, fam)
    E = np.sum(X ** 2, axis=0)
    Y = F.T @ X
    Pp = np.stack([np.sum(Y[p, :] ** 2, axis=0) for p in pk], axis=1)   # blocks x P
    Rn = Pp / E[:, None]                                                # normalised
    # ratio Ehat/E for every block and every slot pattern (fixed order: slot = packet)
    with np.errstate(divide="ignore", invalid="ignore"):
        RATIO = (n / (g * np.maximum(K_ALL, 1)))[None, :] * (Rn @ SURV_ALL.T.astype(float))
    RATIO[:, K_ALL == 0] = np.nan

    # B. exact identity and the factored bound at every non-empty pattern
    U = X / np.sqrt(E)
    Rdir = U @ U.T / X.shape[1]
    alpha = float(np.sum(np.abs(np.linalg.eigvalsh(Rdir - np.eye(n) / n))))
    meas = []
    for i, mk in enumerate(MASKS):
        b = int(sum((0 if mk[p] else 1) << p for p in range(P)))       # slot-loss int
        meas.append(np.nanmean(RATIO[:, b]) - 1.0)
    meas = np.array(meas)
    pred = []
    for mk in MASKS:
        s = g * int(mk.sum())
        M_S = (n / s) * sum(G_p[p] for p in range(P) if mk[p])
        pred.append(np.trace((M_S - np.eye(n)) @ (Rdir - np.eye(n) / n)))
    pred = np.array(pred)
    half = KSURV == P // 2
    rec = {"alpha_anisotropy": alpha,
           "identity_max_abs_gap": float(np.max(np.abs(meas - pred))),
           "bound_holds_every_pattern": bool(np.all(np.abs(meas) <= beta * alpha + 1e-12)),
           "half_loss_max_abs_bias_measured": float(np.max(np.abs(meas[half]))),
           "half_loss_max_bound_beta_alpha": float(np.max(beta[half] * alpha)),
           "max_abs_bias_measured_by_k": {int(k): float(np.max(np.abs(meas[KSURV == k])))
                                          for k in range(1, P + 1)}}
    # cross-check against the main validation's own number
    ref = json.loads((HERE / "results" / RESULT_FILE[(src, fam)]).read_text())
    ref_half = ref["packet_level_summary"]["max_abs_fixed_pattern_bias_half_loss"]
    rec["main_validation_half_loss_bias"] = float(ref_half)
    rec["pool_matches_main_validation"] = bool(abs(ref_half - rec["half_loss_max_abs_bias_measured"]) < 1e-9)

    # D. Gilbert-Elliott, fixed order and randomised order
    ch_rows = []
    for loss, burst in CHANNELS:
        pr = ge_pattern_probs(loss, burst)
        rows_k = []
        for k in range(1, P + 1):
            sel = K_ALL == k
            pk_k = pr[sel].sum()
            if pk_k <= 0:
                continue
            w = pr[sel] / pk_k
            dev = RATIO[:, sel] - 1.0                        # blocks x patterns
            bias_block = dev @ w                             # conditional bias per block
            rrms_fixed = float(np.sqrt(np.mean((dev ** 2) @ w)))
            # randomised order: survivor set uniform among the C(P,k) patterns
            rrms_perm = float(np.sqrt(np.mean(np.mean(dev ** 2, axis=1))))
            bias_perm = float(np.max(np.abs(np.mean(dev, axis=1))))
            rows_k.append({"k": k, "s": g * k, "p_k": float(pk_k),
                           "mean_bias_fixed": float(np.mean(bias_block)),
                           "max_abs_block_bias_fixed": float(np.max(np.abs(bias_block))),
                           "rrms_fixed": rrms_fixed,
                           "rrms_fixed_vs_law": (rrms_fixed / law(g * k) - 1.0) if k < P else 0.0,
                           "max_abs_block_bias_permuted": bias_perm,
                           "rrms_permuted": rrms_perm,
                           "rrms_permuted_vs_law": (rrms_perm / law(g * k) - 1.0) if k < P else 0.0})
        # level over many blocks: ratio of expected sums, channel-averaged
        num_fixed = sum(r_["p_k"] * r_["mean_bias_fixed"] for r_ in rows_k)
        p_any = sum(r_["p_k"] for r_ in rows_k)
        ch_rows.append({"loss": loss, "mean_burst": burst if burst else "iid",
                        "p_block_empty": float(1 - p_any),
                        "level_bias_fixed": float(num_fixed / p_any),
                        "max_abs_k_mean_bias_fixed": float(max(abs(r_["mean_bias_fixed"]) for r_ in rows_k)),
                        "max_abs_block_bias_fixed": float(max(r_["max_abs_block_bias_fixed"] for r_ in rows_k)),
                        "max_abs_rrms_fixed_vs_law": float(max(abs(r_["rrms_fixed_vs_law"]) for r_ in rows_k)),
                        "max_abs_block_bias_permuted": float(max(r_["max_abs_block_bias_permuted"] for r_ in rows_k)),
                        "by_k": rows_k})
    # persistent loss of the same slots, worst over the 70 half-loss patterns
    worst_persistent = float(np.max(np.abs(meas[half])))
    rec["persistent_half_loss_worst_level_bias_fixed"] = worst_persistent
    rec["persistent_half_loss_level_bias_permuted"] = float(
        np.max(np.abs(np.mean(RATIO[:, K_ALL == P // 2] - 1.0, axis=1).mean())))
    rec["channels"] = ch_rows
    fam_out[f"{src}_{fam}"] = rec
    print(f"   {src}_{fam:11s} alpha={alpha:.3f}  identity gap={rec['identity_max_abs_gap']:.1e}"
          f"  half-loss |bias| measured={rec['half_loss_max_abs_bias_measured']:.4f}"
          f" bound={rec['half_loss_max_bound_beta_alpha']:.4f}"
          f"  pool==main:{rec['pool_matches_main_validation']}")
    for c in ch_rows:
        print(f"      loss={c['loss']:.1f} burst={str(c['mean_burst']):>4s}"
              f"  level bias fixed={c['level_bias_fixed']:+.4f}"
              f"  max|k-bias| fixed={c['max_abs_k_mean_bias_fixed']:.4f}"
              f"  max|rrms/law-1| fixed={c['max_abs_rrms_fixed_vs_law']:.4f}"
              f"  max|block bias| permuted={c['max_abs_block_bias_permuted']:.1e}")

out["families"] = fam_out
out["channels_note"] = ("Gilbert-Elliott: loss certain in the bad state, none in the good; "
                        "stationary start; 'iid' = independent loss at the same rate; "
                        "all 256 slot patterns enumerated with exact probabilities")
dst = HERE / "results" / "erasure_bias_bound.json"
dst.write_text(json.dumps(out, indent=1))
print(f"\nwrote {dst}")
