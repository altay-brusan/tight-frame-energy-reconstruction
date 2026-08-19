"""Packet-erasure audit of the shipped frame, at the paper's running geometry.

The main validation (`claim3_parseval_validation.py`) measures what the
DECODE-FREE ESTIMATE does.  This script measures the things the estimate is
compared AGAINST, and the pattern bookkeeping those comparisons rest on.  It is
a separate file for one reason: the validation's rng stream is a contract (see
its header), and nothing here may perturb it.  This script draws from its own
private generator and writes its own JSON.

Five blocks:

  A  CONDITIONING.  Worst cond(A_S) over every packet-erasure pattern that
     leaves at least n coefficients, broken out by surviving-packet count.
     This is the number behind "algebraically recoverable, numerically
     fragile": at the minimum surviving-packet count the sub-frame is square
     and badly conditioned, and one packet more is the honest operating
     threshold.

  B  ARBITRARY SUBSETS.  The classic maximal-robustness check over random
     n-subsets of coefficients, which a packetized link cannot produce.
     REPORTED, NOT GATED, exactly as the generator says.  It is here so the
     manuscript can say in one place what was enumerated and what was sampled.

  C  PATTERN BOOKKEEPING.  How many patterns are decodable, and what a gateway
     that precomputes every pseudo-inverse would have to store.  255 non-empty
     LOSS patterns and 163 DECODABLE patterns are different counts and are
     reported as different fields so they cannot be crossed.

  D  WHAT THE DECODE ACTUALLY DELIVERS.  A least-squares decode is exact in
     exact arithmetic wherever the sub-frame is invertible.  It is not exact on
     the wire, because the coefficients arrive 16-bit quantised and the
     surviving sub-frame amplifies that rounding by its condition number.  This
     block runs the decode on quantised coefficients over every decodable
     pattern and reports the relative RMS error of the RECOVERED BLOCK ENERGY,
     which is the quantity the decode-free estimate is charged against.

  E  THE EQUAL-BYTES SYSTEMATIC MDS ARM.  The Reed-Solomon arm metered for
     encoder energy (`rs_8_4_32b`: 4 data + 4 parity packets of 8 B, 32 B in
     and 64 B out) is systematic, so its surviving DATA packets are exact raw
     samples and the same rescaled estimator applies to them.  At or above its
     threshold it returns the energy exactly; below it, it returns an estimate
     from whichever data packets survived, and nothing at all when every
     survivor is parity.  This block prices that arm over the same 255
     patterns, so the "degrades with the survivor count instead of collapsing
     at a threshold" contrast is made against a computed baseline.

Run:  py packet_erasure_audit.py
Out:  results/packet_erasure_audit.json
"""
from __future__ import annotations

import itertools
import json
import math
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent / "library" / "c"))
sys.path.insert(0, str(HERE.parent.parent / "library" / "host"))

from frame_table_gen import (                                  # noqa: E402
    eqnorm_tight_frame, exhaustive_packet_erasure_check, packet_map,
    random_subset_check,
)
from wire import Dtype, quantize_coeffs, dequantize_codes      # noqa: E402

# ----------------------------------------------------------------- geometry --
n, m, P = 16, 32, 8            # the paper's running example
g = m // P                     # 4 coefficients per packet
FRAME_SEED = 1234              # the seed the shipped table was generated from
MODE = "stride"
N_SIGNALS = 4000               # matches the main validation's pool size
AUDIT_SEED = 20260819          # private to this script; touches no other stream

A = eqnorm_tight_frame(m, n, FRAME_SEED)     # (m, n): rows are coefficients
F = A.T                                      # (n, m): columns are frame vectors
idx = packet_map(m, P, MODE)

rng = np.random.default_rng(AUDIT_SEED)
X = rng.normal(size=(n, N_SIGNALS))          # isotropic blocks, assumption A1
E_true = np.sum(X * X, axis=0)               # each block's own energy

out: dict = {
    "geometry": {"n": n, "m": m, "P": P, "g": g, "mode": MODE,
                 "frame_seed": FRAME_SEED, "audit_seed": AUDIT_SEED,
                 "n_signals": N_SIGNALS},
}

print(f"frame: eqnorm tight, n={n}, m={m}, P={P}, seed={FRAME_SEED}")

# ============================================================ A  conditioning
chk = exhaustive_packet_erasure_check(A, P, MODE)
out["conditioning"] = {
    "by_surviving_packets": {
        str(k): {"surviving_coefficients": k * g,
                 "worst_cond": v["cond"],
                 "n_patterns": v["n_patterns"],
                 "n_singular": v["n_singular"]}
        for k, v in sorted(chk["by_s"].items())},
    "n_patterns_checked": chk["n_patterns_checked"],
    "n_singular": chk["n_singular"],
    "min_surviving_packets": chk["min_surviving_packets"],
    "usable_surviving_packets": chk["usable_surviving_packets"],
    "worst_cond_at_min": chk["cond_at_s_min"],
    "worst_cond_at_usable": chk["cond_at_s_usable"],
}
print("A  conditioning, worst cond(A_S) by surviving packets:")
for k, v in sorted(chk["by_s"].items()):
    print(f"     {k}/{P} packets (s={k*g:2d}): {v['cond']:12.4f} "
          f"over {v['n_patterns']:3d} patterns, {v['n_singular']} singular")
print(f"   total patterns checked {chk['n_patterns_checked']}, "
      f"singular {chk['n_singular']}")

# ======================================================== B  arbitrary subsets
N_SUB = 20000
sub = random_subset_check(A, N_SUB, FRAME_SEED)
clean = {}
for k, v in sub.items():
    if isinstance(v, float) and math.isinf(v):
        clean[k] = "inf"
    else:
        clean[k] = v
out["arbitrary_subsets"] = {"n_sampled": N_SUB, **clean}
print(f"B  arbitrary {n}-of-{m} subsets, {N_SUB} sampled: {sub}")

# ==================================================== C  pattern bookkeeping
non_empty_loss_patterns = 2 ** P - 1
rows = []
total_bytes = 0
for k in range(chk["min_surviving_packets"], P + 1):
    npat = math.comb(P, k)
    s = k * g
    b = n * s * 4                      # float32 pseudo-inverse, n x s
    total_bytes += npat * b
    rows.append({"surviving_packets": k, "s": s, "n_patterns": npat,
                 "pinv_bytes": b, "subtotal_bytes": npat * b})
decodable = sum(r["n_patterns"] for r in rows)
out["pattern_bookkeeping"] = {
    "non_empty_loss_patterns": non_empty_loss_patterns,
    "decodable_patterns": decodable,
    "rank_deficient_patterns": non_empty_loss_patterns - decodable,
    "pinv_table": rows,
    "pinv_table_bytes": total_bytes,
    "pinv_table_kB": total_bytes / 1000.0,
    "pinv_table_KiB": total_bytes / 1024.0,
    "decode_macs_looked_up": n * n,
    "decode_free_macs_at_half": n + 1,
}
print(f"C  {non_empty_loss_patterns} non-empty loss patterns, {decodable} "
      f"decodable; pseudo-inverse table {total_bytes} B "
      f"= {total_bytes/1000:.1f} kB")

# ============================================ D  the decode on quantised wire
# One scale for the whole block, largest coefficient filling the 16-bit range:
# this is fc_quantize_coeffs(), the quantiser the firmware ships.
Y = F.T @ X                                        # (m, N) coefficients
Yq = np.empty_like(Y)
for i in range(N_SIGNALS):
    codes, scale, _ = quantize_coeffs(Y[:, i], Dtype.I16)
    Yq[:, i] = dequantize_codes(codes, Dtype.I16, scale)

dec_rows = []
for k in range(chk["min_surviving_packets"], P + 1):
    sq_exact, sq_quant = [], []
    worst_pat, worst_val = None, -1.0
    best_val = float("inf")
    for surv in itertools.combinations(range(P), k):
        cols = np.sort(np.concatenate([idx[j] for j in surv]))
        Fs = F[:, cols]                            # (n, s)
        pinv = np.linalg.pinv(Fs.T)                # (n, s)
        for src, acc in ((Y, sq_exact), (Yq, sq_quant)):
            Xh = pinv @ src[cols, :]
            acc.append((np.sum(Xh * Xh, axis=0) - E_true) / E_true)
        r_last = float(np.sqrt(np.mean(sq_quant[-1] ** 2)))
        if r_last > worst_val:
            worst_val, worst_pat = r_last, list(surv)
        best_val = min(best_val, r_last)
    dec_rows.append({
        "surviving_packets": k, "s": k * g,
        "rel_rms_energy_float64": float(np.sqrt(np.mean(
            np.concatenate(sq_exact) ** 2))),
        "rel_rms_energy_16bit": float(np.sqrt(np.mean(
            np.concatenate(sq_quant) ** 2))),
        "best_pattern_rel_rms_16bit": best_val,
        "worst_pattern_rel_rms_16bit": worst_val,
        "worst_pattern": worst_pat,
    })
out["quantised_decode"] = {
    "wire_format": "int16, one mid-tread scale per block (fc_quantize_coeffs)",
    "by_surviving_packets": dec_rows,
}
print("D  least-squares decode, relative RMS error of the recovered energy:")
for r in dec_rows:
    print(f"     {r['surviving_packets']}/{P} packets (s={r['s']:2d}): "
          f"exact arithmetic {r['rel_rms_energy_float64']:.3e}, "
          f"16-bit wire {r['rel_rms_energy_16bit']:.6f}, "
          f"best {r['best_pattern_rel_rms_16bit']:.6f}, "
          f"worst {r['worst_pattern_rel_rms_16bit']:.6f}")

# ================================== E  the equal-bytes systematic MDS baseline
# rs_8_4_32b: 4 systematic data packets carrying 4 int16 samples each, plus 4
# parity packets, 32 B in and 64 B out -- the same 8 packets and the same 64 B
# as the frame.  Any 4 of the 8 packets recover the block exactly (MDS).  Below
# that, the surviving DATA packets are exact raw samples and the same rescaled
# estimator of Eq. (6) applies to them; the parity packets carry nothing a sum
# of squares can use, because GF(256) arithmetic is not the real field.
#
# The standard basis is a unit-norm tight frame of redundancy one, so the
# estimator's error on k surviving samples depends on k alone and not on WHICH
# samples survived; the data-packet layout therefore does not enter.
K_DATA = 4
data_pkts = list(range(K_DATA))
sample_of = [np.arange(d * g, (d + 1) * g) for d in range(K_DATA)]

mds_rows = []
for k in range(1, P + 1):
    n_pat = math.comb(P, k)
    exact_pats, undefined_pats = 0, 0
    per_pattern, sq = [], []
    for surv in itertools.combinations(range(P), k):
        if k >= K_DATA:
            # MDS: any 4 packets recover the TRANSMITTED samples exactly, so
            # the ERASURE error is zero.  What remains is the int16 quantiser
            # floor, which both arms pay and which is measured in block D.
            exact_pats += 1
            per_pattern.append(0.0)
            sq.append(np.zeros(N_SIGNALS))
            continue
        d = [j for j in surv if j in data_pkts]
        if not d:
            undefined_pats += 1
            continue
        cols = np.sort(np.concatenate([sample_of[j] for j in d]))
        kk = cols.size
        rel = ((n / kk) * np.sum(X[cols, :] ** 2, axis=0) - E_true) / E_true
        sq.append(rel)
        per_pattern.append(float(np.sqrt(np.mean(rel ** 2))))
    row = {"surviving_packets": k, "n_patterns": n_pat,
           "n_exact": exact_pats, "n_undefined": undefined_pats,
           "n_defined": n_pat - undefined_pats}
    if sq:
        row["rel_rms_over_defined"] = float(np.sqrt(np.mean(
            np.concatenate(sq) ** 2)))
        row["best_pattern"] = min(per_pattern)
        row["worst_pattern"] = max(per_pattern)
    mds_rows.append(row)
out["systematic_mds_arm"] = {
    "arm": "rs_8_4_32b: 4 systematic data packets + 4 parity, 32 B in, 64 B out",
    "threshold_packets": K_DATA,
    "by_surviving_packets": mds_rows,
    "n_patterns_returning_nothing": sum(r["n_undefined"] for r in mds_rows),
    "n_non_empty_patterns": non_empty_loss_patterns,
}
print("E  equal-bytes systematic MDS arm over the same 255 patterns:")
for r in mds_rows:
    if "rel_rms_over_defined" in r:
        print(f"     {r['surviving_packets']}/{P} packets: "
              f"{r['n_defined']:3d} defined ({r['n_exact']} exact), "
              f"{r['n_undefined']:2d} return nothing, "
              f"RRMS {100*r['rel_rms_over_defined']:.2f}% "
              f"(best {100*r['best_pattern']:.2f}%, "
              f"worst {100*r['worst_pattern']:.2f}%)")
    else:
        print(f"     {r['surviving_packets']}/{P} packets: "
              f"{r['n_defined']} defined, {r['n_undefined']} return nothing")

dest = HERE / "results" / "packet_erasure_audit.json"
dest.write_text(json.dumps(out, indent=1), encoding="utf-8")
print(f"\nwrote {dest}")
