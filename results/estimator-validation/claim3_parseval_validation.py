"""Claim 3 -- decode-free gateway statistics via Parseval: numerical validation.

Setting (notation of Sec. III of the paper):
    F in R^{n x m}, unit-norm columns f_j, F F^T = (m/n) I_n = r I_n   (UNTF)
    y = F^T x in R^m,  survivor set S, s = |S|,  F_S in R^{n x s}
    G_S := F_S F_S^T = sum_{j in S} f_j f_j^T,  eigenvalues lambda_1..lambda_n >= 0

Decode-free energy estimator (rescale the surviving squared norm by the
survival fraction; the frame bound is A = r):

    Ehat = ( m / (A s) ) ||y_S||^2 = (n/s) ||y_S||^2 .

What this script checks:
  1. Parseval and the UNTF normalisation hold for the shipped construction.
  2. Ehat is unbiased in BOTH senses, and each sense needs a different half of
     the UNTF property:
       - tightness      => unbiased over random S for EVERY fixed x;
       - equal (unit) norm => unbiased over isotropic x for EVERY fixed S.
     Both are measured, and a tight-but-not-equal-norm control frame is run to
     show the second half is load-bearing.
  3. The exact relative-RMS law
         RRMS(S)^2 = 2 (xi(S) - 1) / (n + 2),   xi(S) := n * sum_i lambda_i^2 / s^2,
     and its closed form averaged over uniform s-subsets,
         E_S[xi] = (n/s) [ 1 + (s-1)(r-1)/(m-1) ]   (exact for any UNTF),
     against Monte Carlo.  xi is the flatness defect (QM/AM)^2 of the sub-frame
     spectrum -- the quadratic-mean twin of the tightness defect
     eta(S) = AM/HM of Prop. 6; both are bounded by kappa(F_S)^2.
  4. The same curve under *packet-level* erasure with the stride mapping
     j -> j mod P (P = 8, g = 4), enumerated exhaustively over all 255 non-empty
     packet subsets.
  5. Threshold-alarm accuracy versus s (the practical corollary).
  6. Quantisation bias and its closed-form correction.
  7. The contrast against a systematic real parity code, which is equal-norm but
     not tight, so the estimator acquires a signal-dependent bias.
  8. Arithmetic cost, decode-free versus least-squares decode.

SIGNAL SOURCES.  Assumption A1 (isotropic x) is what makes the RRMS law a
statement about a *number* rather than about a direction, so the law is run
against three kinds of signal rather than one:

    --signals gaussian          i.i.d. N(0, I_n).  A1 holds exactly.
    --signals corpus --family {white|smooth|step|ar1}
                                the declared transport corpora of
                                library/host/corpora.py: white is
                                A1 again, smooth is genuinely coloured (Hanning-17
                                low pass), step is piecewise constant and strongly
                                non-Gaussian, ar1 is rho = 0.9.
    --signals cwru --family {all|normal|inner_race|ball|outer_race}
                                real machine-condition vibration: CWRU 12 kHz
                                drive-end bearing benchmark, 0 hp / ~1797 rpm,
                                windowed into non-overlapping 16-sample blocks.

Two claims must be told apart when reading the output:
  (i)  unbiasedness over erasure patterns for a FIXED x follows from tightness
       alone (E_S[G_S] = (s/n) I), so it cannot depend on the signal family;
  (ii) the error MAGNITUDE is an average over signal DIRECTION, so a family whose
       blocks concentrate in a few directions of R^n may depart from the law.
The runs below measure both separately.

The estimator ratio Ehat/||x||^2 is scale invariant, so no per-block gain
normalisation is applied to any source; only the direction distribution matters.

WHAT THIS FILE IS, WHERE IT SITS
--------------------------------
Artifact component:  results/estimator-validation/  -- the numerical half of the
paper.  Nothing here touches hardware; the two hardware experiments are
results/encoder-energy/ (Experiment 1) and results/ackwait-energy/
(Experiment 2).

Inputs
  * the frame construction itself, imported from the shared codec library:
      library/c/frame_table_gen.py   -> eqnorm_tight_frame  (the SHIPPED
          equal-norm tight frame; the same seed 1234 the C table was generated from,
          so the numbers below describe the frame that is actually on the wire)
      library/frametest/frame_codec.py -> make_tight_frame  (tight but NOT
          equal-norm: the control frame of block 2, which must FAIL the second
          unbiasedness sense)
      library/host/corpora.py        -> make_corpus (--signals corpus)
  * for --signals cwru only: data/cwru/*.mat, ~29 MB, NOT in this tree.  See
    cwru_loader.py and this folder's README for the download URLs.

Outputs
  * results/claim3_parseval_results.json                  (--signals gaussian)
    results/claim3_parseval_results_<source>_<family>.json (every other mode)
  * <artifact root>/report/figures-out/parseval_validation.png    (gaussian mode only)
  The JSONs are read, never recomputed, by make_family_figure.py (this folder)
  and by ../../report/figures/make_frame_figures.py.

Invocation (Python is `py -3` on this machine; `python` is not on PATH)
      py -3 claim3_parseval_validation.py                       (gaussian)
      py -3 claim3_parseval_validation.py --signals corpus --family smooth
      py -3 claim3_parseval_validation.py --signals cwru --family all

THE EIGHT BLOCKS, AND WHY EACH ONE IS HERE
------------------------------------------
  1  frame sanity        unit-norm columns, F F^T = r I, Parseval.  If this block
                         fails, nothing after it means anything.
  2  unbiasedness x2     the two senses above, plus the tight-but-not-equal-norm
                         CONTROL frame.  The control is the evidence that equal
                         norms are load-bearing and not decoration.
  3  the exact RRMS law  RRMS(S)^2 = 2(xi(S)-1)/(n+2) against Monte Carlo, and the
                         closed form E_S[xi] averaged over uniform s-subsets.
  4  packet erasure      the same law under the stride map j -> j mod P, enumerated
                         exhaustively over all 255 non-empty packet subsets -- this
                         is the realistic erasure event, not coefficient erasure.
  5  threshold alarm     the practical corollary: can a gateway raise an alarm on
                         ||x||^2 > theta without decoding?
  6  quantisation        the bias the wire quantiser introduces, and its closed-form
                         correction.
  7  parity contrast     a systematic real parity code: equal-norm but NOT tight, so
                         the estimator acquires a signal-dependent bias.  The
                         negative control for the whole claim.
  8  arithmetic cost     decode-free (s+1 MACs) versus a least-squares decode.

REPRODUCIBILITY CONTRACT -- READ BEFORE EDITING
-----------------------------------------------
`--signals gaussian` MUST reproduce results/claim3_parseval_results.json BIT FOR
BIT.  That file is the one the paper's Figures 2-4 are drawn from, and the
gaussian run is the artifact's self-check that this code and those figures still
describe the same experiment.  Two things guarantee it and both are fragile:

  * the fixed seeds (frame seed 1234, rng seed 20260814), and
  * the discarded gaussian draw at `X_iso` below, which is made in EVERY signal
    mode precisely so that the rng stream arrives at the erasure-pattern draws in
    an identical state whatever the signal source is.

Any edit that adds, removes or reorders a draw from `rng` breaks the contract
silently.  If you change one, re-run gaussian and diff the JSON before committing.
"""
import argparse
import json
import math
import os
import pathlib
import sys
from itertools import combinations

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

HERE = pathlib.Path(__file__).resolve().parent      # results/estimator-validation/
CODE = _artifact_root(HERE)                         # the artifact root
REPO = CODE.parent                                  # the author tree above it, if any
LIB = CODE / "library"                        # the ONE copy of the codec
RESULTS = HERE / "results"
# The frame under test is imported from the shared library rather than
# reimplemented here: the estimator must be validated against the frame that is
# actually shipped in the C table, not against a second construction that happens
# to agree today.
sys.path.insert(0, str(LIB / "frametest"))
sys.path.insert(0, str(LIB / "c"))
sys.path.insert(0, str(LIB / "host"))
from frame_codec import make_tight_frame            # noqa: E402  (tight, NOT equal-norm)
from frame_table_gen import eqnorm_tight_frame      # noqa: E402  (the shipped UNTF)

# --------------------------------------------------------------------- CLI
CORPUS_FAMILIES = ("white", "smooth", "step", "ar1")
CWRU_GROUPS = ("all", "normal", "inner_race", "ball", "outer_race")

ap = argparse.ArgumentParser(description=__doc__,
                             formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("--signals", default="gaussian",
                choices=("gaussian", "corpus", "cwru"),
                help="where the signal blocks come from (default: gaussian)")
ap.add_argument("--family", default=None,
                help="corpus family (white|smooth|step|ar1) or CWRU group "
                     "(all|normal|inner_race|ball|outer_race)")
ap.add_argument("--out", default=None, help="override the output JSON path")
ap.add_argument("--no-figure", action="store_true",
                help="skip the F6 figure (it is only meaningful for gaussian)")
args = ap.parse_args()

if args.signals == "gaussian":
    if args.family not in (None, "gaussian"):
        ap.error("--family does not apply to --signals gaussian")
    SRC_FAMILY = "gaussian"
elif args.signals == "corpus":
    SRC_FAMILY = args.family or "white"
    if SRC_FAMILY not in CORPUS_FAMILIES:
        ap.error(f"--family must be one of {CORPUS_FAMILIES} for --signals corpus")
else:
    SRC_FAMILY = args.family or "all"
    if SRC_FAMILY not in CWRU_GROUPS:
        ap.error(f"--family must be one of {CWRU_GROUPS} for --signals cwru")
SRC_TAG = ("gaussian" if args.signals == "gaussian"
           else f"{args.signals}_{SRC_FAMILY}")

# ----------------------------------------------------------------- parameters
n, m = 16, 32
r = m / n                     # frame bound A = r = 2
P, g = 8, 4                   # packetisation of Sec. III-B: stride j mod P
SEED = 1234                   # same seed as the shipped table generator
N_SUBSETS = 400               # random survivor sets per s
N_SIGNALS = 4000              # isotropic signals, shared across subsets
rng = np.random.default_rng(20260814)

out = {"geometry": {"n": n, "m": m, "r": r, "P": P, "g": g,
                    "frame_seed": SEED, "n_subsets_per_s": N_SUBSETS,
                    "n_signals": N_SIGNALS,
                    "construction": "eqnorm_tight_frame (alternating projection)"},
       "signal_source": {"source": args.signals, "family": SRC_FAMILY,
                         "tag": SRC_TAG}}

# ------------------------------------------------------- 1. frame sanity check
F = eqnorm_tight_frame(m, n, SEED).T          # (n, m): unit-norm columns
col_norms = np.linalg.norm(F, axis=0)
norm_dev = float(np.abs(col_norms - 1).max())
tight_err = float(np.linalg.norm(F @ F.T - r * np.eye(n)))
print("=" * 78)
print("Claim 3 - decode-free gateway statistics via Parseval  (numerical, not hardware)")
print("=" * 78)
print(f"frame: equal-norm tight frame, n={n}, m={m}, r={r:g}, seed={SEED}")
print(f"  unit-norm columns : max | ||f_j|| - 1 |          = {norm_dev:.2e}")
print(f"  tightness         : ||F F^T - r I_n||_F          = {tight_err:.2e}")

Xs = rng.normal(size=(n, 2000))
Ys = F.T @ Xs
parseval_err = float(np.abs(np.sum(Ys**2, axis=0) / (r * np.sum(Xs**2, axis=0)) - 1).max())
print(f"  Parseval          : max | ||y||^2/(r||x||^2) - 1 | = {parseval_err:.2e}")
out["sanity"] = {"max_col_norm_dev": norm_dev, "tightness_fro_err": tight_err,
                 "parseval_max_rel_err": parseval_err}

# ----------------------------------------------------------- shared signal pool
# The gaussian draw is made in EVERY mode, and only then discarded, so that the
# rng stream reaches the erasure-pattern draws in an identical state whatever the
# source is.  That buys two things at once: --signals gaussian reproduces the
# original numbers bit for bit, and every family meets the SAME sequence of
# survivor sets, making the family comparison paired.
X_iso = rng.normal(size=(n, N_SIGNALS))      # A1: E[x x^T] = sigma_x^2 I_n


def drop_zero_energy(Xp, label):
    """Discard blocks with (essentially) no energy: they would divide by zero."""
    e = np.sum(Xp ** 2, axis=0)
    med = float(np.median(e))
    keep = e > max(1e-12 * med, np.finfo(float).tiny * 1e3)
    if keep.all():
        return Xp                            # no copy: keeps the BLAS path identical
    print(f"  {label}: dropped {int((~keep).sum())} zero-energy blocks "
          f"of {keep.size}")
    return np.ascontiguousarray(Xp[:, keep])


def take(Xp, count, rs):
    """Trim or resample a pool to exactly `count` columns, using a private rng
    so the main stream (and therefore the erasure patterns) is untouched."""
    have = Xp.shape[1]
    if have == count:
        return Xp
    if have > count:
        sel = np.linspace(0, have - 1, count).round().astype(int)
        return Xp[:, sel]
    return Xp[:, rs.integers(0, have, count)]


pool_rng = np.random.default_rng(90210)      # private: never touches `rng`
source_meta = {}

if args.signals == "gaussian":
    X = X_iso
elif args.signals == "corpus":
    from corpora import make_corpus                                  # noqa: E402
    X = make_corpus(SRC_FAMILY, n, N_SIGNALS, seed=20260810).T       # (n, count)
    source_meta = {"generator": "library/host/corpora.make_corpus",
                   "corpus_seed": 20260810, "unit_rms": True}
else:
    from cwru_loader import load_group                               # noqa: E402
    X, source_meta = load_group(SRC_FAMILY, n=n, count=N_SIGNALS)

X = take(drop_zero_energy(np.ascontiguousarray(X, dtype=float), SRC_TAG),
         N_SIGNALS, pool_rng)
Y = F.T @ X
Y2 = Y**2
true_pow = np.sum(X**2, axis=0)              # ||x||^2 per signal
assert np.all(true_pow > 0), "zero-energy block survived the guard"

# How far the pool departs from A1: eigenvalue spread of the direction second
# moment E[u u^T], u = x/||x||.  Isotropic <=> all eigenvalues 1/n.
U = X / np.sqrt(true_pow)
ev_dir = np.linalg.eigvalsh(U @ U.T / X.shape[1])
aniso = {"dir_eig_min_x_n": float(ev_dir.min() * n),
         "dir_eig_max_x_n": float(ev_dir.max() * n),
         "dir_eig_ratio": float(ev_dir.max() / ev_dir.min()),
         "kurtosis_excess": float(np.mean(X**4) / np.mean(X**2) ** 2 - 3.0)}
out["signal_source"].update(source_meta)
out["signal_source"]["pool"] = dict(
    n_blocks=int(X.shape[1]), **aniso)
print(f"\nsignal source: {SRC_TAG}   blocks={X.shape[1]}")
print(f"  direction second moment n*eig(E[uu^T]) in "
      f"[{aniso['dir_eig_min_x_n']:.3f}, {aniso['dir_eig_max_x_n']:.3f}]  "
      f"(isotropic = 1.000);  excess kurtosis {aniso['kurtosis_excess']:+.2f}")


def xi_of(Fm, idx):
    """Flatness defect xi(S) = n * sum_i lambda_i^2 / (sum_i lambda_i)^2 * ... ;
    for a unit-norm frame sum_i lambda_i = s, and sum_i lambda_i^2 = ||F_S^T F_S||_F^2."""
    Fs = Fm[:, idx]
    gram = Fs.T @ Fs
    tr = float(np.trace(gram))
    return n * float(np.sum(gram * gram)) / (tr ** 2)


def rrms_from_xi(xi):
    return math.sqrt(max(0.0, 2.0 * (xi - 1.0) / (n + 2)))


def xi_closed_form(s):
    """E_S[xi(S)] over uniform s-subsets -- exact for any UNTF."""
    return (n / s) * (1.0 + (s - 1) * (r - 1) / (m - 1))


# ---------------------- 2-3. coefficient-level sweep, s = 1..m
print("\n" + "-" * 78)
print("A. Coefficient-level erasure: uniform random survivor sets, s = 1..32")
print("   (400 subsets x 4000 isotropic signals per s = 1.6e6 estimates per row)")
print("-" * 78)
print(f"{'s':>3} {'s/n':>5} | {'rel.bias':>10} {'2SE':>8} | {'relRMS':>8} "
      f"{'theory':>8} {'gap':>7} | {'E[xi]':>8} {'closed':>8} | {'p95|err|':>8}")

coef = []
for s in range(1, m + 1):
    ratios = np.empty((N_SUBSETS, N_SIGNALS))
    xis = np.empty(N_SUBSETS)
    subset_bias = np.empty(N_SUBSETS)          # per-subset bias over isotropic x
    for t in range(N_SUBSETS):
        idx = rng.choice(m, size=s, replace=False)
        ratios[t] = (n / s) * Y2[idx].sum(axis=0) / true_pow
        xis[t] = xi_of(F, idx)
        subset_bias[t] = float(np.trace(F[:, idx].T @ F[:, idx])) / s - 1.0
    dev = ratios - 1.0
    bias = float(dev.mean())
    se = float(dev.mean(axis=1).std(ddof=1) / math.sqrt(N_SUBSETS)) if s < m else 0.0
    rrms = float(np.sqrt((dev**2).mean()))
    xi_mc, xi_cf = float(xis.mean()), xi_closed_form(s)
    th = rrms_from_xi(xi_cf)
    coef.append({"s": s, "s_over_n": s / n, "rel_bias": bias, "bias_se": se,
                 "rel_rms": rrms, "rel_rms_theory": th,
                 "xi_mc": xi_mc, "xi_closed_form": xi_cf,
                 "max_abs_per_subset_bias": float(np.abs(subset_bias).max()),
                 "p95_abs_rel_err": float(np.percentile(np.abs(dev), 95))})
    if s in (1, 2, 4, 8, 12, 16, 20, 24, 28, 31, 32):
        gap = abs(rrms - th) / th if th > 0 else 0.0
        print(f"{s:>3} {s/n:>5.2f} | {bias:>+10.5f} {2*se:>8.5f} | "
              f"{rrms:>8.4f} {th:>8.4f} {gap:>6.2%} | {xi_mc:>8.4f} {xi_cf:>8.4f} | "
              f"{coef[-1]['p95_abs_rel_err']:>8.4f}")
out["coefficient_level"] = coef

worst_bias = max(abs(c["rel_bias"]) for c in coef)
worst_ratio = max(abs(c["rel_bias"]) / (2 * c["bias_se"])
                  for c in coef if c["bias_se"] > 0)
th_gap = max(abs(c["rel_rms"] - c["rel_rms_theory"]) / c["rel_rms_theory"]
             for c in coef if c["rel_rms_theory"] > 0)
worst_subset_bias = max(c["max_abs_per_subset_bias"] for c in coef)
print(f"\n  worst |relative bias| over all s      : {worst_bias:.5f}")
print(f"  worst |bias| in units of its own 2SE  : {worst_ratio:.2f}   (<1 = consistent with 0)")
print(f"  worst per-subset bias tr(G_S)/s - 1   : {worst_subset_bias:.2e}")
print(f"  worst theory-vs-measured RRMS gap     : {th_gap:.2%}")
out["coefficient_level_summary"] = {
    "worst_abs_rel_bias": worst_bias, "worst_abs_bias_over_2se": worst_ratio,
    "worst_abs_per_subset_bias": worst_subset_bias, "worst_rrms_theory_rel_gap": th_gap}

# ---- control: tight but NOT equal-norm -> per-subset bias no longer vanishes
Fc = make_tight_frame(n, m, seed=SEED)
cn = np.linalg.norm(Fc, axis=0)
ctrl = {"col_norm_min": float(cn.min()), "col_norm_max": float(cn.max()),
        "tightness_fro_err": float(np.linalg.norm(Fc @ Fc.T - r * np.eye(n)))}
for s in (8, 16, 24):
    b = [float(np.trace(Fc[:, i].T @ Fc[:, i])) / s - 1.0
         for i in (rng.choice(m, size=s, replace=False) for _ in range(2000))]
    ctrl[f"per_subset_bias_s{s}"] = [float(np.min(b)), float(np.max(b))]
print(f"\n  control frame (tight, NOT equal-norm; column norms "
      f"{ctrl['col_norm_min']:.3f}-{ctrl['col_norm_max']:.3f}):")
for s in (8, 16, 24):
    lo, hi = ctrl[f"per_subset_bias_s{s}"]
    print(f"    per-subset bias at s={s:>2}: [{lo:+.4f}, {hi:+.4f}]  "
          f"(equal-norm frame: {worst_subset_bias:.1e})")
out["control_non_equal_norm"] = ctrl

# ---------------- per-subset check of the exact RRMS law (not just its average)
print("\n  per-subset check of RRMS(S)^2 = 2(xi(S)-1)/(n+2), 6 random subsets:")
persub = []
for s in (4, 10, 16, 22, 28, 31):
    idx = rng.choice(m, size=s, replace=False)
    d = (n / s) * Y2[idx].sum(axis=0) / true_pow - 1.0
    meas, pred = float(np.sqrt((d**2).mean())), rrms_from_xi(xi_of(F, idx))
    persub.append({"s": s, "measured": meas, "predicted": pred})
    print(f"    s={s:>2}: measured {meas:.4f}   predicted {pred:.4f}   "
          f"gap {abs(meas-pred)/pred:.2%}")
out["per_subset_rrms_check"] = persub

# ---------------- 4. packet-level erasure, exhaustive over all 255 patterns
print("\n" + "-" * 78)
print("B. Packet-level erasure (stride j mod P, P=8, g=4): all 255 patterns enumerated")
print("-" * 78)
print(f"{'pkts':>4} {'s':>3} {'pat':>4} | {'rel.bias':>10} | {'relRMS':>8} {'exact':>8} "
      f"{'gap':>7} | {'xi mean':>8} {'xi max':>8}")
stride = [np.array([j for j in range(m) if j % P == k]) for k in range(P)]
pkt = []
for kpk in range(1, P + 1):
    s = kpk * g
    pats = list(combinations(range(P), kpk))
    ratios = np.empty((len(pats), N_SIGNALS))
    xis = np.empty(len(pats))
    for t, pat in enumerate(pats):
        idx = np.concatenate([stride[k] for k in pat])
        ratios[t] = (n / s) * Y2[idx].sum(axis=0) / true_pow
        xis[t] = xi_of(F, idx)
    dev = ratios - 1.0
    xi_mean = float(xis.mean())
    exact = rrms_from_xi(xi_mean)
    # The enumeration is EXHAUSTIVE, so dev.mean(axis=0) is the exact average of
    # Ehat/||x||^2 - 1 over erasure patterns for each FIXED signal.  Tightness
    # alone forces it to vanish for every x -- no distributional assumption --
    # so this number must stay at machine precision for every signal family.
    fixed_signal_bias = float(np.abs(dev.mean(axis=0)).max())
    # The OTHER marginal of the same array, and the one Theorem 1 does NOT cover.
    # dev.mean(axis=1) averages over the signal pool at a FIXED erasure pattern,
    # which is the quantity Corollary 1 makes zero -- but only under the isotropic
    # signal model.  On a structured or recorded pool it does not vanish, and it is
    # what a link that keeps losing the SAME packets leaves behind.  Averaging over
    # the enumeration removes it (that is fixed_signal_bias above); averaging over
    # blocks does not.  Reported per packet count as a signed range, because at
    # half loss complementary patterns force it to be symmetric about zero.
    fixed_pattern_bias = dev.mean(axis=1)
    fpb_lo, fpb_hi = float(fixed_pattern_bias.min()), float(fixed_pattern_bias.max())
    rec = {"packets": kpk, "s": s, "n_patterns": len(pats),
           "rel_bias": float(dev.mean()), "rel_rms": float(np.sqrt((dev**2).mean())),
           "rel_rms_exact": exact, "xi_mean": xi_mean,
           "xi_min": float(xis.min()), "xi_max": float(xis.max()),
           "max_abs_fixed_signal_bias": fixed_signal_bias,
           "fixed_pattern_bias_min": fpb_lo, "fixed_pattern_bias_max": fpb_hi,
           "max_abs_fixed_pattern_bias": float(np.abs(fixed_pattern_bias).max()),
           "p95_abs_rel_err": float(np.percentile(np.abs(dev), 95))}
    pkt.append(rec)
    gap = abs(rec["rel_rms"] - exact) / exact if exact > 0 else 0.0
    print(f"{kpk:>4} {s:>3} {len(pats):>4} | {rec['rel_bias']:>+10.5f} | "
          f"{rec['rel_rms']:>8.4f} {exact:>8.4f} {gap:>6.2%} | "
          f"{xi_mean:>8.4f} {rec['xi_max']:>8.4f}")
out["packet_level"] = pkt

# ---- the rival estimator, on the SAME patterns and the SAME pool -------------
# Below the reconstruction threshold (s < n) the minimum-norm solution still
# returns a block: it projects x onto span(F_S).  The energy of that projection,
# rescaled by n/s, is a second estimator, and under the isotropic model its RRMS
# is the closed form [2(n-s)/(s(n+2))]^{1/2}.  That closed form is what the
# manuscript quoted against the ENUMERATED decode-free figures, which left one
# side analytic and the other measured.  Measuring it here on the same patterns
# and the same blocks puts both on one footing -- and, like the decode-free
# statistic, it carries a fixed-pattern bias on a pool that is not isotropic.
#
# Computed only for s < n.  At s >= n the surviving sub-frame spans R^n (maximal
# robustness), the projector is the identity and the min-norm solution is the
# exact decode, so there is nothing to rescale.
print("")
print("  minimum-norm projection estimator, same patterns, same blocks:")
print(f"    {'pkts':>4} {'s':>3} | {'relRMS':>8} {'isotropic':>10} {'gap':>7} |"
      f"  fixed-pattern bias")
minnorm = []
for kpk in range(1, P + 1):
    s = kpk * g
    if s >= n:
        continue
    pats = list(combinations(range(P), kpk))
    ratios = np.empty((len(pats), N_SIGNALS))
    for t, pat in enumerate(pats):
        idx = np.concatenate([stride[k] for k in pat])
        Q, _ = np.linalg.qr(F[:, idx])          # orthonormal basis of span(F_S)
        ratios[t] = (n / s) * np.sum((Q.T @ X) ** 2, axis=0) / true_pow
    dev = ratios - 1.0
    iso = float(np.sqrt(2.0 * (n - s) / (s * (n + 2))))
    fpb = dev.mean(axis=1)
    rec = {"packets": kpk, "s": s, "n_patterns": len(pats),
           "rel_bias": float(dev.mean()),
           "rel_rms": float(np.sqrt((dev ** 2).mean())),
           "rel_rms_isotropic": iso,
           "max_abs_fixed_signal_bias": float(np.abs(dev.mean(axis=0)).max()),
           "fixed_pattern_bias_min": float(fpb.min()),
           "fixed_pattern_bias_max": float(fpb.max()),
           "max_abs_fixed_pattern_bias": float(np.abs(fpb).max())}
    minnorm.append(rec)
    print(f"    {kpk:>4} {s:>3} | {rec['rel_rms']:>8.4f} {iso:>10.4f} "
          f"{abs(rec['rel_rms'] - iso) / iso:>6.2%} | "
          f"[{rec['fixed_pattern_bias_min']:+.4f}, "
          f"{rec['fixed_pattern_bias_max']:+.4f}]")
out["packet_level_min_norm"] = minnorm

pkt_fixed = max(p["max_abs_fixed_signal_bias"] for p in pkt)
pkt_gap = max(abs(p["rel_rms"] - p["rel_rms_exact"]) / p["rel_rms_exact"]
              for p in pkt if p["rel_rms_exact"] > 0)
print(f"\n  exact bias over ALL patterns, worst single signal : {pkt_fixed:.2e}")
print("    (tightness forces this to 0 for every fixed x, whatever the family)")
print(f"  worst exact-law vs measured RRMS gap              : {pkt_gap:.2%}")
pkt_fpb_half = next(p["max_abs_fixed_pattern_bias"] for p in pkt if p["s"] == n)
pkt_fpb_worst = max(p["max_abs_fixed_pattern_bias"] for p in pkt)
print(f"  worst fixed-PATTERN bias, half loss / anywhere    : "
      f"{pkt_fpb_half:.4f} / {pkt_fpb_worst:.4f}")
print("    (Corollary 1 forces this to 0 only under the isotropic signal model;")
print("     the enumeration averages it away, a persistent loss pattern does not)")
out["packet_level_summary"] = {"max_abs_fixed_signal_bias": pkt_fixed,
                               "worst_rrms_exact_rel_gap": pkt_gap,
                               "max_abs_fixed_pattern_bias_half_loss": pkt_fpb_half,
                               "max_abs_fixed_pattern_bias_any_count": pkt_fpb_worst}

# --------------------------------------- compact per-family comparison record
_c16 = next(c for c in coef if c["s"] == 16)
_p16 = next(p for p in pkt if p["s"] == 16)
out["family_summary"] = {
    "source": args.signals, "family": SRC_FAMILY, "tag": SRC_TAG,
    "n_blocks": int(X.shape[1]),
    "dir_eig_ratio": aniso["dir_eig_ratio"],
    "kurtosis_excess": aniso["kurtosis_excess"],
    "coef_worst_abs_rel_bias": worst_bias,
    "coef_worst_abs_bias_over_2se": worst_ratio,
    "coef_worst_rrms_rel_gap": th_gap,
    "coef_rrms_s16": _c16["rel_rms"], "coef_rrms_s16_theory": _c16["rel_rms_theory"],
    "pkt_worst_rrms_rel_gap": pkt_gap,
    "pkt_max_abs_fixed_signal_bias": pkt_fixed,
    "pkt_max_abs_fixed_pattern_bias_s16": _p16["max_abs_fixed_pattern_bias"],
    "pkt_fixed_pattern_bias_s16": [_p16["fixed_pattern_bias_min"],
                                   _p16["fixed_pattern_bias_max"]],
    "pkt_max_abs_fixed_pattern_bias_any_count": pkt_fpb_worst,
    "pkt_rel_bias_s16": _p16["rel_bias"],
    "pkt_rrms_s16": _p16["rel_rms"], "pkt_rrms_s16_exact": _p16["rel_rms_exact"],
    "per_subset_bias_max": worst_subset_bias,
    "xi_min_over_patterns": min(p["xi_min"] for p in pkt),
    "xi_max_over_patterns": max(p["xi_max"] for p in pkt),
    "rrms_signed_gap_s16": (_p16["rel_rms"] - _p16["rel_rms_exact"]) / _p16["rel_rms_exact"],
}

# ---------------------------------------------- 5. threshold-alarm accuracy
print("\n" + "-" * 78)
print("C. Threshold alarm: decide ||x||^2 > theta from Ehat alone, no reconstruction")
print("-" * 78)
N_AL, AL_SUBSETS = 20000, 200


def alarm_sweep(Xa, label):
    powa = np.sum(Xa**2, axis=0)
    Ya2 = (F.T @ Xa) ** 2
    theta = float(np.median(powa))            # hardest placement: half the epochs alarm
    truth = powa > theta
    rows = []
    for s in range(1, m + 1):
        acc = np.empty(AL_SUBSETS); fa = np.empty(AL_SUBSETS); ms = np.empty(AL_SUBSETS)
        for t in range(AL_SUBSETS):
            idx = rng.choice(m, size=s, replace=False)
            dec = (n / s) * Ya2[idx].sum(axis=0) > theta
            acc[t] = np.mean(dec == truth)
            fa[t] = np.mean(dec[~truth])
            ms[t] = np.mean(~dec[truth])
        rows.append({"s": s, "accuracy": float(acc.mean()),
                     "false_alarm": float(fa.mean()), "miss": float(ms.mean())})
    out.setdefault("alarm", {})[label] = {"theta": theta, "rows": rows}
    return rows


def alarm_pool(iso, corpus_seed):
    """A fresh N_AL-block pool from the active source.  `iso` is drawn by the
    caller in every mode so the rng stream advances identically."""
    if args.signals == "gaussian":
        return iso
    if args.signals == "corpus":
        P_ = make_corpus(SRC_FAMILY, n, N_AL, seed=corpus_seed).T
    else:
        P_, _ = load_group(SRC_FAMILY, n=n, count=N_AL)
    return drop_zero_energy(np.ascontiguousarray(P_, dtype=float),
                            SRC_TAG + " alarm")


# The draw order below is the original one and must not be rearranged: the rng
# stream continues into section D, so any extra or missing draw shifts it.
rows_hard = alarm_sweep(alarm_pool(rng.normal(size=(n, N_AL)), 20260811),
                        "fixed_scale")
_iso2 = rng.normal(size=(n, N_AL))
_gain = np.exp(rng.normal(0, 0.35, N_AL))
_A2 = alarm_pool(_iso2, 20260812)
rows_typ = alarm_sweep(_A2 * _gain[:_A2.shape[1]], "lognormal_scale")
print(f"{'s':>3} | {'acc':>7} {'FA':>7} {'miss':>7}  (fixed scale, hardest) "
      f"| {'acc':>7} {'FA':>7} {'miss':>7}  (~6 dB power spread)")
for i, s in enumerate(range(1, m + 1)):
    if s in (1, 2, 4, 8, 12, 16, 20, 24, 28, 32):
        a, b = rows_hard[i], rows_typ[i]
        print(f"{s:>3} | {a['accuracy']:>7.3f} {a['false_alarm']:>7.3f} {a['miss']:>7.3f}"
              f"{'':>23}| {b['accuracy']:>7.3f} {b['false_alarm']:>7.3f} {b['miss']:>7.3f}")

# ---------------------------------------------- 6. quantisation bias correction
print("\n" + "-" * 78)
print("D. Quantisation: raw estimator carries a +n sigma_q^2 bias; the correction removes it")
print("   (paired against the same subsets/signals unquantised, so MC noise cancels)")
print("-" * 78)
print(f"{'b':>3} {'s':>3} | {'measured d_raw':>15} {'predicted':>10} | {'measured d_corr':>16}")
qrows = []
for b in (12, 8, 6, 4):
    for s in (32, 16, 8):
        d_raw, d_cor, pred = [], [], []
        for _ in range(300):
            idx = rng.choice(m, size=s, replace=False)
            base = (n / s) * Y2[idx].sum(axis=0)                  # unquantised
            c = np.abs(Y).max(axis=0)                             # one scale per epoch
            step = c / (2 ** (b - 1) - 1)                         # Algorithm 1
            q = np.round(Y[idx] / step) * step
            raw = (n / s) * np.sum(q**2, axis=0)
            sigq2 = step**2 / 12.0
            d_raw.append(np.mean((raw - base) / true_pow))
            d_cor.append(np.mean((raw - n * sigq2 - base) / true_pow))
            pred.append(np.mean(n * sigq2 / true_pow))
        rec = {"bits": b, "s": s, "delta_raw": float(np.mean(d_raw)),
               "delta_corrected": float(np.mean(d_cor)), "predicted": float(np.mean(pred))}
        qrows.append(rec)
        print(f"{b:>3} {s:>3} | {rec['delta_raw']:>+15.6f} {rec['predicted']:>+10.6f} | "
              f"{rec['delta_corrected']:>+16.6f}")
out["quantisation"] = qrows

# -------------------------------- 7. contrast: systematic real parity code
print("\n" + "-" * 78)
print("E. Contrast: same estimator on a systematic real parity code (equal-norm, NOT tight)")
print("-" * 78)
tt = np.arange(n) + 1.0
uu = np.arange(m - n) + n + 1.0                       # standard interleaved Cauchy nodes
V = 1.0 / (tt[:, None] - uu[None, :])                 # Cauchy block: MDS over the reals
V /= np.linalg.norm(V, axis=0, keepdims=True)
Gsys = np.hstack([np.eye(n), V])                      # n x m, every column unit norm


def signal_bias_range(Fm):
    """Bias of Ehat over random S for a FIXED x, worst/best over unit x:
       Ehat/||x||^2 -> (n/m) x^T (F F^T) x / ||x||^2  in [(n/m)lmin, (n/m)lmax]."""
    ev = np.linalg.eigvalsh(Fm @ Fm.T)
    return (n / m) * float(ev.min()) - 1.0, (n / m) * float(ev.max()) - 1.0


fr_lo, fr_hi = signal_bias_range(F)
sy_lo, sy_hi = signal_bias_range(Gsys)
print(f"  tightness residual ||G G^T - r I||_F : frame {tight_err:.2e}   "
      f"systematic {np.linalg.norm(Gsys@Gsys.T - r*np.eye(n)):.3f}")
print(f"  bias over random S, worst-case over signal direction:")
print(f"    equal-norm tight frame : [{fr_lo:+.2e}, {fr_hi:+.2e}]")
print(f"    systematic parity code : [{sy_lo:+.4f}, {sy_hi:+.4f}]")
# Monte Carlo confirmation on the worst direction of the systematic code
ev, EV = np.linalg.eigh(Gsys @ Gsys.T)
worst_dir = EV[:, int(np.argmax(ev))]
mc = []
for _ in range(4000):
    s = 16
    idx = rng.choice(m, size=s, replace=False)
    mc.append((n / s) * np.sum((Gsys[:, idx].T @ worst_dir) ** 2))
print(f"    MC on that worst direction (s=16, 4000 patterns): "
      f"mean Ehat/||x||^2 - 1 = {np.mean(mc)-1:+.4f}")
out["systematic_contrast"] = {
    "frame_signal_bias_range": [fr_lo, fr_hi],
    "systematic_signal_bias_range": [sy_lo, sy_hi],
    "systematic_tightness_fro_err": float(np.linalg.norm(Gsys@Gsys.T - r*np.eye(n))),
    "systematic_mc_worst_direction_bias": float(np.mean(mc) - 1)}

# ---------------------------------------------------------- 8. arithmetic cost
print("\n" + "-" * 78)
print("F. Arithmetic cost per epoch (multiply-accumulates), decode-free vs least squares")
print("-" * 78)
print(f"{'s':>3} | {'decode-free':>12} | {'least squares':>14} | {'ratio':>7} | reconstruction possible?")
costs = []
for s in (4, 8, 12, 16, 20, 24, 32):
    free = s + 1                                     # s squares + one scaling
    if s == n:
        # SQUARE SYSTEM.  F_S^T x = y_S has exactly as many equations as
        # unknowns, so it is solved directly and no Gram matrix is formed. The
        # over-determined route below is wasted work at exactly this point, and
        # this is the point the manuscript foregrounds -- quoting the
        # over-determined cost here overstated the decode by a factor of 3.5.
        # Corrected 19 Aug 2026 after the v13 review.
        ls = n**3 // 3 + n * n                        # LU + forward/back substitution
    else:
        ls = n * n * s + n**3 // 3 + n * s            # Gram + Cholesky + rhs
    costs.append({"s": s, "decode_free_macs": free, "least_squares_macs": ls,
                  "ratio": ls / free, "decodable": s >= n})
    print(f"{s:>3} | {free:>12d} | {ls:>14d} | {ls/free:>6.0f}x | "
          f"{'yes' if s >= n else 'NO - rank deficient'}")
out["cost"] = costs

RESULTS.mkdir(exist_ok=True)
if args.out:
    jp = pathlib.Path(args.out)
elif args.signals == "gaussian":
    # The file ../figures/make_frame_figures.py reads.  Re-running gaussian must
    # leave it byte-identical -- see the REPRODUCIBILITY CONTRACT at the top.
    jp = RESULTS / "claim3_parseval_results.json"
else:
    jp = RESULTS / f"claim3_parseval_results_{SRC_TAG}.json"
jp.write_text(json.dumps(out, indent=1), encoding="utf-8")
print("\nwrote", jp)

# The F6 figure is the paper's gaussian figure; other sources must not clobber it.
if args.no_figure or args.signals != "gaussian":
    print("(figure skipped)")
    sys.exit(0)

# ============================================================ figure F6 (300 dpi)
# Palette matches the existing v4 figures and passes the categorical checks
# (blue vs aqua: CVD dE 23.1, normal-vision dE 24.0). The aqua step sits below
# 3:1 contrast on white, so both series carry visible direct labels.
BLUE, AQUA, INK, MUTED = "#2a78d6", "#1baf7a", "#52514e", "#898781"
GRID, BAND = "#e8e7e2", "#f0efe9"

import matplotlib                                                   # noqa: E402
matplotlib.use("Agg")
import matplotlib.pyplot as plt                                     # noqa: E402

plt.rcParams.update({"font.size": 9.5, "axes.edgecolor": GRID,
                     "axes.labelcolor": INK, "text.color": INK,
                     "xtick.color": MUTED, "ytick.color": MUTED,
                     "axes.grid": True, "grid.color": GRID,
                     "grid.linewidth": 0.8, "axes.axisbelow": True})

fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(9.4, 3.9))

ss = [c["s"] for c in coef]
meas = [100 * c["rel_rms"] for c in coef]
theo = [100 * c["rel_rms_theory"] for c in coef]
pk_s = [p["s"] for p in pkt]
pk_v = [100 * p["rel_rms"] for p in pkt]

for ax in (ax1, ax2):
    ax.axvspan(0.4, n, color=BAND, zorder=0, lw=0)
    ax.axvline(n, color=MUTED, lw=1.0, ls=(0, (4, 3)), zorder=1)
    for sp in ("top", "right"):
        ax.spines[sp].set_visible(False)
    ax.set_xlim(0.4, m + 0.6)
    ax.set_xticks([1, 4, 8, 12, 16, 20, 24, 28, 32])
    ax.set_xlabel("surviving coefficients  $s$")

# ---- panel (a): relative error of the decode-free energy estimate
ax1.plot(ss, theo, color="#c3c2b7", lw=5.0, solid_capstyle="round", zorder=3,
         label="exact law $\\sqrt{2(\\mathbb{E}\\xi-1)/(n{+}2)}$")
ax1.plot(ss, meas, color=BLUE, lw=1.8, zorder=4, label="measured — coefficient erasure")
ax1.plot(ss[::3], meas[::3], "o", color=BLUE, ms=4.2, mec="white", mew=1.0, zorder=5)
ax1.plot(pk_s, pk_v, "s", color=AQUA, ms=6.0, mec="white", mew=1.2, ls="none", zorder=6,
         label="measured — packet erasure, all 255 patterns")
ax1.set_ylabel("relative RMS error of $\\hat{E}$  (%)")
ax1.set_ylim(-5, 142)
ax1.text(1.6, 24, "$s<n$: no reconstruction\npossible — the decoder returns\n"
         "nothing, $\\hat{E}$ does not", color=MUTED, fontsize=8.5, ha="left", va="top")
ax1.text(16.6, 46, "$s=n=16$", color=MUTED, fontsize=8.5, ha="left", va="bottom")
ax1.legend(loc="upper right", frameon=False, fontsize=8.0,
           handlelength=2.0, borderaxespad=0.1, labelcolor=INK)
ax1.set_title("(a)  decode-free energy estimate: unbiased at every $s$;\n"
              "error set by sub-frame flatness $\\xi(S)$", fontsize=9.5, loc="left", pad=8)

# ---- panel (b): threshold-alarm accuracy
acc_t = [100 * rw["accuracy"] for rw in rows_typ]
acc_h = [100 * rw["accuracy"] for rw in rows_hard]
ax2.axhline(50, color=MUTED, lw=1.0, ls=(0, (1, 3)), zorder=2)
ax2.plot(ss, acc_t, color=BLUE, lw=1.8, zorder=4, label="epoch power varies $\\approx$6 dB")
ax2.plot(ss[::3], acc_t[::3], "o", color=BLUE, ms=4.2, mec="white", mew=1.0, zorder=5)
ax2.plot(ss, acc_h, color=AQUA, lw=1.8, zorder=3,
         label="fixed scale — hardest case")
ax2.plot(ss[1::3], acc_h[1::3], "s", color=AQUA, ms=4.2, mec="white", mew=1.0, zorder=5)
ax2.set_ylabel("threshold-alarm accuracy  (%)")
ax2.set_ylim(44, 106)
ax2.text(11.5, 98.5, "epoch power varies $\\approx$6 dB", color=BLUE, fontsize=9,
         ha="left", va="center")
ax2.text(16.4, 71.5, "fixed scale — hardest case:\nonly $\\chi^2_{16}$ fluctuation separates",
         color=AQUA, fontsize=8.5, ha="left", va="top")
ax2.text(1.2, 51.5, "chance", color=MUTED, fontsize=8.5, ha="left", va="bottom")
ax2.text(16.6, 46.0, "$s=n=16$", color=MUTED, fontsize=8.5, ha="left", va="bottom")
ax2.set_title("(b)  alarm on $\\|x\\|^2>\\theta$ decided from $\\hat{E}$ alone,\n"
              "$\\theta$ at the median epoch power", fontsize=9.5, loc="left", pad=8)

fig.tight_layout()
# The figure lands in the paper tree, not here: paper/build_ieee.py assembles the
# manuscript from paper/figures/, so every figure-
# rendering script in report/figures/ writes into those two directories.
# The author's tree keeps the figures next to the manuscript; a standalone
# checkout has no manuscript, so it writes inside itself instead of walking
# up out of the repository. build_ieee.py is the marker for the author layout.
_MS = pathlib.Path(os.environ.get("TIGHT_FRAME_PAPER") or REPO / "paper")
_OUTDIR = _MS / "figures" if _MS.is_dir() else CODE / "report" / "figures-out"
_OUTDIR.mkdir(parents=True, exist_ok=True)
figpath = _OUTDIR / "parseval_validation.png"
figpath.parent.mkdir(parents=True, exist_ok=True)
fig.savefig(figpath, dpi=300, facecolor="white")
print("wrote", figpath)
