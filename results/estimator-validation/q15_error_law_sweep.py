"""Does the closed-form error law survive the FIXED-POINT encoder?

WHY THIS EXISTS
---------------
The estimator validation in `claim3_parseval_validation.py` runs the error sweep
against the shipped FLOATING-POINT table in float64.  The energy figure that
carries the encoder-plane comparison in the manuscript is the Q15 arm, and the
host test suite verifies that arm by EXACT INTEGER AGREEMENT between the C
encoder and a NumPy fixed-point model (`library/host/tests/test_c_vs_numpy.py`,
stage 4).  That is the right test for two integer implementations, and it cannot
detect a numerical error the two share.  So the open question is not whether the
C code matches the model -- it does, bit for bit -- but whether the estimator's
closed-form error law still holds once the table has been rounded to Q15 and the
accumulator has been shifted back down.

This script answers exactly that and nothing more.  Host-side arithmetic on the
seeded signal pool already on disk: no bench time, no new geometry, no hardware.

WHAT IS MODELLED
----------------
The node's fixed-point path, end to end, in the same order the firmware runs it:

  1. the 16-sample block is quantised to int16 sample codes, one scale per block
     (`quantize_signal`, the host mirror of the node's input stage);
  2. the frame table is rounded to Q15 exactly as `frame_table_gen.py` writes it
     into flash -- q15_one a power of two, values clipped into int16;
  3. `Frame.encode_q15` runs, which is the bit-exact model of `fc_encode_q15()`:
     int64 multiply-accumulate, rounded arithmetic shift, saturation to int16;
  4. the gateway dequantises and forms the decode-free estimate of Eq. (6),
     Ehat = (n/s) * sum of squares of whichever coefficients arrived.

Against that, the same signals and the SAME survivor sets are run through the
float64 reference path, so every comparison below is paired and the Monte-Carlo
noise cancels.

WHAT IS REPORTED
----------------
  * `coefficient_level` -- paired float64 and Q15 sweeps over survivor counts,
    each against the parameter-free law of Eq. (12);
  * `packet_level`      -- the exhaustive enumeration of all 255 non-empty loss
    patterns of the eight stride-mapped packets, which carries no sampling error
    at all, float64 and Q15 side by side;
  * `full_survival`     -- what the Q15 path costs when nothing is lost, which
    is the fixed-point floor and is not an erasure effect.

Run:  py q15_error_law_sweep.py
Out:  results/q15_error_law.json
"""
from __future__ import annotations

import itertools
import json
import math
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent                       # repo/
sys.path.insert(0, str(ROOT / "library" / "c"))
sys.path.insert(0, str(ROOT / "library" / "host"))

from frame_table_gen import eqnorm_tight_frame                      # noqa: E402
from framecodec import Frame, quantize_signal                       # noqa: E402
from wire import MapMode                                            # noqa: E402

# --------------------------------------------------------------- parameters --
n, m = 16, 32
r = m / n
P, g = 8, 4
FRAME_SEED = 1234              # the shipped table's seed, as claim3 uses
N_SUBSETS = 400                # survivor sets per s, as claim3 uses
N_SIGNALS = 4000               # isotropic blocks, as claim3 uses
SIG_BITS = 16                  # the node's input word length
OUT_SHIFT = 2                  # fc_encode_q15()'s output shift


def law(s: int) -> float:
    """Eq. (12), the parameter-free closed-form error law."""
    return math.sqrt(2 * (n - 1) * (m - s) / ((n + 2) * s * (m - 1)))


# ------------------------------------------------------------------- table ---
A = eqnorm_tight_frame(m, n, FRAME_SEED)            # (m, n), unit-norm rows
F = A.T                                             # (n, m), unit-norm columns

# Q15 table, written exactly as frame_table_gen.py writes it into flash.
amax = float(np.abs(A).max())
q15_one = 1 << int(np.floor(np.log2(32767.0 / max(amax, 1e-12))))
q15_one = min(q15_one, 32768)
A_q15 = np.clip(np.rint(A * q15_one), -32768, 32767).astype(np.int16)
q15_table_rel_err = float(np.abs(A_q15.astype(np.float64) / q15_one - A).max()
                          / max(amax, 1e-12))

frame = Frame(A=np.ascontiguousarray(A, dtype=np.float32),
              A_q15=np.ascontiguousarray(A_q15),
              q15_one=q15_one, P=P, map_mode=int(MapMode.STRIDE),
              kind="eqnorm", seed=FRAME_SEED)

print("=" * 78)
print("Does the closed-form error law survive the Q15 encoder?")
print("=" * 78)
print(f"frame   : equal-norm tight frame, n={n}, m={m}, seed={FRAME_SEED}")
print(f"Q15     : q15_one = {q15_one} (2^{int(round(math.log2(q15_one)))}), "
      f"max relative table error {q15_table_rel_err:.3e}")

# ------------------------------------------------------------------ signals --
# Replay claim3_parseval_validation.py's rng stream exactly: the 2000-column
# sanity draw first, then the 4000-block isotropic pool.  Same blocks, so this
# is the existing seeded sweep and not a new one.
rng = np.random.default_rng(20260814)
_sanity = rng.normal(size=(n, 2000))
X = rng.normal(size=(n, N_SIGNALS))
true_E = np.sum(X ** 2, axis=0)                     # each block's own energy

# ------------------------------------------------------- the two encode paths --
Y_ref = F.T @ X                                     # float64 reference, (m, N)

Y_q15 = np.empty((m, N_SIGNALS), dtype=np.float64)
n_sat_total = 0
for k in range(N_SIGNALS):
    _, codes, scale = quantize_signal(X[:, k], SIG_BITS)
    yq, n_sat = frame.encode_q15(codes.astype(np.int64), out_shift=OUT_SHIFT)
    n_sat_total += n_sat
    Y_q15[:, k] = yq.astype(np.float64) * (2 ** OUT_SHIFT) * scale
print(f"signals : {N_SIGNALS} isotropic blocks, quantised to {SIG_BITS} bits; "
      f"{n_sat_total} saturated coefficients in {N_SIGNALS * m}")

Y2_ref = Y_ref ** 2
Y2_q15 = Y_q15 ** 2

# --------------------------------------------------- 1. coefficient-level sweep
sub_rng = np.random.default_rng(90210)
rows_coeff = []
print("\n" + "-" * 78)
print("A. Coefficient-level sweep, paired: the SAME subsets through both paths")
print("-" * 78)
print(f"{'s':>3} | {'law':>8} {'float64':>9} {'gap':>8} | "
      f"{'Q15':>9} {'gap':>8} | {'Q15 bias':>11}")
for s in range(1, m + 1):
    idxs = [sub_rng.choice(m, size=s, replace=False) for _ in range(N_SUBSETS)]
    rel_ref, rel_q15 = [], []
    for idx in idxs:
        e_ref = (n / s) * Y2_ref[idx].sum(axis=0)
        e_q15 = (n / s) * Y2_q15[idx].sum(axis=0)
        rel_ref.append((e_ref - true_E) / true_E)
        rel_q15.append((e_q15 - true_E) / true_E)
    a = np.concatenate(rel_ref)
    b = np.concatenate(rel_q15)
    L = law(s)
    rec = {"s": s, "law": L,
           "rel_rms_f64": float(np.sqrt(np.mean(a ** 2))),
           "rel_rms_q15": float(np.sqrt(np.mean(b ** 2))),
           "rel_bias_f64": float(a.mean()),
           "rel_bias_q15": float(b.mean())}
    rec["gap_to_law_f64"] = (rec["rel_rms_f64"] - L) / L if L > 0 else None
    rec["gap_to_law_q15"] = (rec["rel_rms_q15"] - L) / L if L > 0 else None
    rows_coeff.append(rec)
    if s in (1, 2, 4, 8, 12, 16, 20, 24, 28, 31, 32):
        gf = "" if L == 0 else f"{100*rec['gap_to_law_f64']:+7.3f}%"
        gq = "" if L == 0 else f"{100*rec['gap_to_law_q15']:+7.3f}%"
        print(f"{s:>3} | {100*L:>7.3f}% {100*rec['rel_rms_f64']:>8.4f}% {gf:>8} | "
              f"{100*rec['rel_rms_q15']:>8.4f}% {gq:>8} | "
              f"{rec['rel_bias_q15']:>+11.3e}")

worst_q15 = max((abs(x["gap_to_law_q15"]) for x in rows_coeff
                 if x["gap_to_law_q15"] is not None))
worst_f64 = max((abs(x["gap_to_law_f64"]) for x in rows_coeff
                 if x["gap_to_law_f64"] is not None))
print(f"\nlargest gap from Eq. (12): float64 {100*worst_f64:.3f}%, "
      f"Q15 {100*worst_q15:.3f}%")

# ------------------------------------------------- 2. packet-level enumeration
# Stride mapping: coefficient j rides in packet j mod P.  Enumerate all 255
# non-empty subsets of the eight packets, so there is no sampling error at all.
pkt_of = np.arange(m) % P
rows_pkt = []
print("\n" + "-" * 78)
print("B. Packet-level enumeration, all 255 non-empty patterns, no sampling")
print("-" * 78)
print(f"{'pkts':>4} {'patterns':>9} | {'law':>8} {'float64':>9} {'gap':>8} | "
      f"{'Q15':>9} {'gap':>8} | {'Q15 bias':>11}")
for k in range(1, P + 1):
    s = k * g
    L = law(s)
    acc_ref, acc_q15 = [], []
    n_pat = 0
    for alive in itertools.combinations(range(P), k):
        idx = np.flatnonzero(np.isin(pkt_of, alive))
        e_ref = (n / s) * Y2_ref[idx].sum(axis=0)
        e_q15 = (n / s) * Y2_q15[idx].sum(axis=0)
        acc_ref.append((e_ref - true_E) / true_E)
        acc_q15.append((e_q15 - true_E) / true_E)
        n_pat += 1
    a = np.concatenate(acc_ref)
    b = np.concatenate(acc_q15)
    rec = {"surviving_packets": k, "s": s, "n_patterns": n_pat, "law": L,
           "rel_rms_f64": float(np.sqrt(np.mean(a ** 2))),
           "rel_rms_q15": float(np.sqrt(np.mean(b ** 2))),
           "rel_bias_f64": float(a.mean()),
           "rel_bias_q15": float(b.mean())}
    rec["gap_to_law_f64"] = (rec["rel_rms_f64"] - L) / L if L > 0 else None
    rec["gap_to_law_q15"] = (rec["rel_rms_q15"] - L) / L if L > 0 else None
    rows_pkt.append(rec)
    gf = "" if L == 0 else f"{100*rec['gap_to_law_f64']:+7.3f}%"
    gq = "" if L == 0 else f"{100*rec['gap_to_law_q15']:+7.3f}%"
    print(f"{k:>4} {n_pat:>9} | {100*L:>7.3f}% {100*rec['rel_rms_f64']:>8.4f}% {gf:>8} | "
          f"{100*rec['rel_rms_q15']:>8.4f}% {gq:>8} | {rec['rel_bias_q15']:>+11.3e}")
assert sum(x["n_patterns"] for x in rows_pkt) == 255

half = next(x for x in rows_pkt if x["surviving_packets"] == 4)
full = next(x for x in rows_pkt if x["surviving_packets"] == P)

print(f"\nat half loss : float64 {100*half['rel_rms_f64']:.3f}%, "
      f"Q15 {100*half['rel_rms_q15']:.3f}%")
print(f"at full survival: Q15 relative RMS {100*full['rel_rms_q15']:.5f}% "
      f"-- the fixed-point floor, not an erasure effect")

# ------------------------------------------------------------------- verdict --
# The law survives if the Q15 path's gap from Eq. (12) is of the same size as
# the reference path's at every survivor count where erasure error dominates.
survives = all(
    abs(x["gap_to_law_q15"]) <= max(abs(x["gap_to_law_f64"]) + 0.01, 0.02)
    for x in rows_coeff if x["gap_to_law_q15"] is not None and x["s"] < m)
print(f"\nVERDICT: the closed-form error law {'SURVIVES' if survives else 'DOES NOT SURVIVE'} "
      f"the Q15 encoder.")

out = {
    "what_this_is": "the seeded estimator sweep re-run through the bit-exact "
                    "fixed-point encoder model, to test whether the closed-form "
                    "error law survives table and accumulator rounding; "
                    "host-side arithmetic, no hardware",
    "geometry": {"n": n, "m": m, "r": r, "P": P, "g": g,
                 "frame_seed": FRAME_SEED, "n_signals": N_SIGNALS,
                 "n_subsets_per_s": N_SUBSETS,
                 "signal_bits": SIG_BITS, "out_shift": OUT_SHIFT},
    "q15_table": {"q15_one": q15_one,
                  "max_relative_table_error": q15_table_rel_err,
                  "saturated_coefficients": n_sat_total,
                  "coefficients_encoded": N_SIGNALS * m},
    "coefficient_level": rows_coeff,
    "packet_level": rows_pkt,
    "full_survival": {"rel_rms_q15": full["rel_rms_q15"],
                      "rel_bias_q15": full["rel_bias_q15"],
                      "note": "the fixed-point floor with nothing lost"},
    "summary": {"largest_gap_to_law_f64": worst_f64,
                "largest_gap_to_law_q15": worst_q15,
                "half_loss_rel_rms_f64": half["rel_rms_f64"],
                "half_loss_rel_rms_q15": half["rel_rms_q15"],
                "law_survives_q15": bool(survives)},
}
dest = HERE / "results" / "q15_error_law.json"
dest.write_text(json.dumps(out, indent=1), encoding="utf-8")
print(f"wrote {dest}")
