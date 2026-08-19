#!/usr/bin/env python3
"""
frame_table_gen.py -- generate a tight frame as a C const table + a host-side .npz.

Paper: "Joules per signal at fixed fidelity: real-valued frame redundancy versus
retransmission for MQTT-SN telemetry on commodity microcontrollers."
(Brusan & Aliyari Shorehdeli)

WHAT THIS EMITS
---------------
  frame_table.h    C99 header:  const float  FC_FRAME_F[m*n]   (row-major, m rows = m frame vectors)
                                const int16_t FC_FRAME_Q15[m*n]
                   plus FC_FRAME_M / FC_FRAME_N / FC_FRAME_Q15_ONE / FC_FRAME_KIND / seed.
  frame_table.npz  the EXACT float32 values written into the C header, so the Python
                   reference encoder is bit-comparable with the C encoder.
  frame_table.json small human-readable manifest (checks, hashes, footprint).

CONVENTIONS (must match frame_codec.h and host/framecodec.py)
-------------------------------------------------------------
  * The analysis operator is stored as an m x n row-major matrix A whose rows are the
    frame vectors f_k^T.  Encoding is  y = A x,  y in R^m,  exactly m*n MACs.
    In the paper's notation the frame F is n x m with the f_k as COLUMNS, so A = F^T
    and y = F^T x.  Same object, same arithmetic; only the storage order differs.
  * Tightness convention:  A^T A = (m/n) I_n   (frame bound A_f = m/n).
  * Rows are unit norm for the harmonic families, so each coefficient has roughly the
    same dynamic range as one sample -> the int16/int8 wire quantizers are directly
    comparable to sample-domain quantizers (protocol/test_plan.md 3.3).
  * Parseval / decode-free energy estimate:  ||x||^2 = (n/m) ||y||^2  exactly, and
    ||x||^2 ~= (n/s) * sum_{k in S} y_k^2  for a surviving subset S of size s.

FRAME FAMILIES
--------------
  eqnorm        DEFAULT.  Equal-norm tight frame built by alternating projection
                (Tropp/Dhillon/Heath/Strohmer-style; the object named in
                protocol/test_plan.md 1.2 as "maximally-robust equal-norm tight frame"):
                repeat  A <- (U V^T) sqrt(m/n)  [nearest tight frame, from the SVD]
                then    A <- rows rescaled to unit norm  [nearest equal-norm frame].
                Converges to machine precision on both constraints for the geometries
                used here.  Rows are exactly unit-norm, A^T A = (m/n) I to ~1e-7 in
                float32, and the row geometry is generic, so it inherits the a.s.
                maximal robustness of a random frame while keeping equal coefficient
                dynamic range (which is what makes the quantization comparison fair).
  harmonic      Real harmonic frame, m x n (n even, m > n).  Row k, pair j = 1..n/2:
                    [ cos(2*pi*k*j/m), sin(2*pi*k*j/m) ] * sqrt(2/n)
                Exactly tight, exactly unit-norm, deterministic, zero seed dependence.
                ** NOT maximally robust at these geometries. **  With the stride packet
                map the surviving rows form a union of cosets mod P, which for
                (m, n, P) = (64, 32, 8) yields genuinely SINGULAR exactly-determined
                survivor patterns (see the self-test table).  Above threshold it is the
                BEST-conditioned family we tested.  Kept because that contrast is a
                result worth reporting, not because it is the recommended default.
  harmonic_rot  harmonic frame times a seeded random orthogonal Q (n x n).  Preserves
                tightness and row norms exactly.  ** It does NOT improve erasure
                robustness, and it is a trap: ** for any row subset S,
                A_S Q has the same singular values as A_S, so cond(A_S Q) = cond(A_S)
                identically.  Right-multiplying by an orthogonal matrix can never fix a
                singular sub-frame.  Included so the paper can state that explicitly.
  gaussian      QR of a seeded m x n Gaussian, scaled by sqrt(m/n).  Exactly tight,
                a.s. maximally robust, but rows are NOT equal-norm (spread of ~2x at
                m=64, n=32), so coefficient dynamic range varies packet to packet.
                Contrast family.
  repetition    m = R*n stack of R copies of I_n.  Tight, equal-norm, and deliberately
                NOT maximally robust -- the negative control, and the frame analogue of
                arm E2 (packet repetition).

THE EROSION CHECK (why this file exists)
----------------------------------------
"Tight" alone does not buy erasure robustness; *well-conditioned n-subsets* do.  This
script reports, and the generated C header records:
  (a) tightness residual  ||A^T A - (m/n) I||_F / (m/n), computed on the float32 table
      that the MCU actually executes, not on the float64 construction
  (b) worst-case cond(A_S) BROKEN OUT BY NUMBER OF SURVIVING PACKETS, over ALL
      packet-erasure patterns consistent with the stride/contiguous coefficient->packet
      mapping (exhaustive: at most 2^P patterns)
  (c) worst-case cond(A_S) over sampled random n-subsets of rows
  (d) tightness defect eta(S) at the worst pattern (see math/verify_foundation.py C2-C4)

READ (b) CAREFULLY -- IT IS THE MOST USEFUL NUMBER THIS SCRIPT PRODUCES.
At R = m/n = 2 with P = 8 packets, s_min = 4 surviving packets is *exactly determined*
(4 packets x 8 coeff = 32 = n).  A square submatrix of a generic frame is a square
random-ish matrix, whose condition number has a heavy tail: at n = 32 the worst case
over all 70 four-packet patterns is O(10^3) even for the best family.  So the honest
operating point is s_min + 1 surviving packets, where cond drops to O(10).  The gate
below therefore enforces the limit at s_min + 1 and *reports* s_min without gating on
it.  State this in the paper: the recovery threshold is an algebraic statement, the
usable threshold is a numerical one, and they differ by one packet.

USAGE
-----
  python3 frame_table_gen.py                       # default n=32 m=64 eqnorm
  python3 frame_table_gen.py --n 16 --m 32 --P 8
  python3 frame_table_gen.py --kind gaussian --seed 7 --out-prefix frame_g
  python3 frame_table_gen.py --self-test           # run every family, print the table
"""

from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import os
import sys
from datetime import datetime, timezone

import numpy as np

DEFAULT_SEED = 20260810  # same seed epoch as math/verify_foundation.py


# --------------------------------------------------------------------- frames ---
def harmonic_frame(m: int, n: int) -> np.ndarray:
    """Real harmonic frame, m x n, exactly tight (A^T A = (m/n) I), unit-norm rows."""
    if n % 2 != 0:
        raise ValueError("harmonic frame requires even n")
    if m <= n:
        raise ValueError("need m > n")
    if n // 2 >= m // 2:
        raise ValueError("need n/2 < m/2 for the cos/sin pairs to stay orthogonal")
    k = np.arange(m)[:, None].astype(np.float64)
    j = np.arange(1, n // 2 + 1)[None, :].astype(np.float64)
    th = 2.0 * np.pi * k * j / m
    A = np.empty((m, n), dtype=np.float64)
    A[:, 0::2] = np.cos(th)
    A[:, 1::2] = np.sin(th)
    return A * np.sqrt(2.0 / n)


def random_orthogonal(n: int, rs: np.random.Generator) -> np.ndarray:
    """Haar-ish orthogonal n x n via QR with the sign fix (deterministic given rs)."""
    Z = rs.standard_normal((n, n))
    Q, R = np.linalg.qr(Z)
    Q = Q * np.sign(np.diag(R))          # make QR unique -> reproducible
    if np.linalg.det(Q) < 0:             # force SO(n) so the table is canonical
        Q[:, 0] = -Q[:, 0]
    return Q


def harmonic_rot_frame(m: int, n: int, seed: int) -> np.ndarray:
    rs = np.random.default_rng(seed)
    return harmonic_frame(m, n) @ random_orthogonal(n, rs)


def gaussian_tight_frame(m: int, n: int, seed: int) -> np.ndarray:
    rs = np.random.default_rng(seed)
    Q, _ = np.linalg.qr(rs.standard_normal((m, n)))   # Q^T Q = I_n
    return Q * np.sqrt(m / n)                          # A^T A = (m/n) I


def eqnorm_tight_frame(m: int, n: int, seed: int, iters: int = 4000,
                       tol: float = 1e-15) -> np.ndarray:
    """Equal-norm tight frame by alternating projection.  Deterministic given seed.

    Projection 1 (nearest tight frame with bound m/n): if A = U S V^T is the thin SVD,
    the nearest matrix with all singular values equal to sqrt(m/n) is U V^T sqrt(m/n).
    Projection 2 (nearest equal-norm frame): rescale each row to unit norm.
    The two sets are closed; alternating projection converges to a point in (or very
    near) their intersection, which is nonempty for m > n.  We finish on projection 1
    so that tightness -- the property the reconstruction identity depends on -- is exact
    up to float rounding, and we assert the residual row-norm spread afterwards.
    """
    rs = np.random.default_rng(seed)
    A = rs.standard_normal((m, n))
    A /= np.linalg.norm(A, axis=1, keepdims=True)
    prev = np.inf
    for _ in range(iters):
        U, _, Vt = np.linalg.svd(A, full_matrices=False)
        A = (U @ Vt) * np.sqrt(m / n)                      # -> tight
        r = np.linalg.norm(A, axis=1, keepdims=True)
        spread = float(r.max() - r.min())
        A = A / r                                          # -> equal norm (unit)
        if abs(prev - spread) < tol:
            break
        prev = spread
    U, _, Vt = np.linalg.svd(A, full_matrices=False)
    return (U @ Vt) * np.sqrt(m / n)                       # finish tight


def repetition_frame(m: int, n: int) -> np.ndarray:
    if m % n:
        raise ValueError("repetition frame needs m to be a multiple of n")
    return np.vstack([np.eye(n)] * (m // n))


def build_frame(kind: str, m: int, n: int, seed: int) -> np.ndarray:
    if kind == "eqnorm":
        return eqnorm_tight_frame(m, n, seed)
    if kind == "harmonic":
        return harmonic_frame(m, n)
    if kind == "harmonic_rot":
        return harmonic_rot_frame(m, n, seed)
    if kind == "gaussian":
        return gaussian_tight_frame(m, n, seed)
    if kind == "repetition":
        return repetition_frame(m, n)
    raise ValueError(f"unknown frame kind {kind!r}")


# ------------------------------------------------------- packet <-> coefficient ---
def packet_map(m: int, P: int, mode: str) -> list[np.ndarray]:
    """Return, for each packet index j, the array of coefficient indices it carries.

    Must match wire.py:coeff_indices_for_packet() and frame_codec.c:fc_packet_indices().
    """
    if m % P:
        raise ValueError(f"m={m} must be divisible by P={P} (protocol/test_plan.md 1.4)")
    c = m // P
    if mode == "stride":
        return [np.arange(j, m, P) for j in range(P)]
    if mode == "contiguous":
        return [np.arange(j * c, (j + 1) * c) for j in range(P)]
    raise ValueError("mode must be 'stride' or 'contiguous'")


# ---------------------------------------------------------------------- checks ---
def tightness_residual(A: np.ndarray) -> float:
    m, n = A.shape
    G = A.T @ A
    target = (m / n) * np.eye(n)
    return float(np.linalg.norm(G - target, "fro") / (m / n))


def row_norm_spread(A: np.ndarray) -> tuple[float, float]:
    r = np.linalg.norm(A, axis=1)
    return float(r.min()), float(r.max())


# A sub-frame is called SINGULAR when sigma_min/sigma_max falls below this.  The value
# is float32 machine epsilon (1.19e-7) rounded up: the table is float32 and the MCU
# encoder accumulates in float32, so a sub-frame conditioned worse than 1/eps32 is not
# invertible *in the arithmetic that will actually be used*, whatever exact algebra says.
# Using a float64-scale tolerance here would let an exactly-singular frame pass merely
# because rounding the table to float32 perturbed the zero singular value.
SINGULAR_REL_TOL = 1e-6


def cond_of(A_S: np.ndarray) -> float:
    if A_S.shape[0] < A_S.shape[1]:
        return np.inf
    sv = np.linalg.svd(A_S, compute_uv=False)
    return np.inf if sv[-1] <= SINGULAR_REL_TOL * sv[0] else float(sv[0] / sv[-1])


def eta_of(A_S: np.ndarray, n: int) -> float:
    """Tightness defect eta(S) >= 1, = 1 iff the sub-frame is itself tight."""
    s = A_S.shape[0]
    lam = np.linalg.eigvalsh(A_S.T @ A_S)
    if lam.min() <= 1e-13:
        return np.inf
    return float((s / n ** 2) * np.sum(1.0 / lam))


def exhaustive_packet_erasure_check(A: np.ndarray, P: int, mode: str):
    """Worst cond()/eta() over EVERY packet-survivor pattern, broken out by survivor count.

    Coefficients are erased in packet-sized blocks, not one at a time, so this -- not the
    random n-subset check -- is the operationally relevant conditioning statistic.  There
    are at most 2^P patterns, so we enumerate all of them rather than sampling.

    Returns a dict with 'by_s': {s_packets: {cond, eta, pattern, n_patterns, n_singular}}
    plus the overall worst and the two thresholds s_min (algebraic) and s_min+1 (usable).
    """
    m, n = A.shape
    idx = packet_map(m, P, mode)
    c = m // P
    s_min = int(np.ceil(n / c))
    by_s = {}
    for r in range(s_min, P + 1):
        worst_cond, worst_eta, worst_pat, n_sing, n_pat = 0.0, 0.0, None, 0, 0
        for surv in itertools.combinations(range(P), r):
            rows = np.concatenate([idx[j] for j in surv])
            if rows.size < n:
                continue
            n_pat += 1
            A_S = A[np.sort(rows)]
            k = cond_of(A_S)
            if not np.isfinite(k):
                n_sing += 1
                worst_cond, worst_eta, worst_pat = np.inf, np.inf, list(surv)
                continue
            if k > worst_cond:
                worst_cond, worst_eta, worst_pat = k, eta_of(A_S, n), list(surv)
        if n_pat:
            by_s[r] = {"cond": worst_cond, "eta": worst_eta, "pattern": worst_pat,
                       "n_patterns": n_pat, "n_singular": n_sing}
    overall = max((v["cond"] for v in by_s.values()), default=np.inf)
    return {
        "by_s": by_s,
        "cond": overall,
        "eta": by_s[s_min]["eta"] if s_min in by_s else np.inf,
        "pattern": by_s[s_min]["pattern"] if s_min in by_s else None,
        "s_pkts": s_min,
        "n_patterns_checked": sum(v["n_patterns"] for v in by_s.values()),
        "n_singular": sum(v["n_singular"] for v in by_s.values()),
        "min_surviving_packets": s_min,
        "usable_surviving_packets": s_min + 1,
        "cond_at_s_min": by_s[s_min]["cond"] if s_min in by_s else np.inf,
        "cond_at_s_usable": by_s.get(s_min + 1, {}).get("cond", np.nan),
        "n_singular_at_s_min": by_s[s_min]["n_singular"] if s_min in by_s else -1,
    }


def random_subset_check(A: np.ndarray, n_samples: int, seed: int):
    """Distribution of cond(A_S) over random n-subsets of rows (the classic MR check).

    REPORTED, NOT GATED.  For s = n the sub-frame is square, and the condition number of
    a square generic matrix has a heavy tail: P(cond > t) decays like n/t, so at n = 32
    roughly one subset in 3e4 exceeds 1e6 no matter which frame you pick.  Observing such
    a subset says nothing bad about the frame; gating on it would reject every frame that
    exists.  What matters operationally is the exhaustive packet-erasure table, because
    erasures arrive in packet-sized blocks and only ~2^P patterns can ever occur.
    """
    m, n = A.shape
    rs = np.random.default_rng(seed ^ 0x5EED)
    total = 1
    for i in range(n):                      # C(m, n) without overflow for our sizes
        total = total * (m - i) // (i + 1)
    exhaustive = total <= n_samples
    it = (itertools.combinations(range(m), n) if exhaustive
          else (rs.choice(m, size=n, replace=False) for _ in range(n_samples)))
    conds, n_sing = [], 0
    for S in it:
        k = cond_of(A[np.sort(np.asarray(S))])
        if not np.isfinite(k):
            n_sing += 1
            k = np.inf
        conds.append(k)
    conds = np.asarray(conds)
    finite = conds[np.isfinite(conds)]
    q = (lambda p: float(np.quantile(finite, p))) if finite.size else (lambda p: float("nan"))
    return {
        "worst_cond": float(conds.max()),
        "median_cond": q(0.5), "p90_cond": q(0.90), "p99_cond": q(0.99),
        "frac_cond_gt_1e3": float(np.mean(conds > 1e3)),
        "n_singular": n_sing,
        "n_subsets_checked": int(conds.size),
        "exhaustive": bool(exhaustive),
        "total_subsets": int(total),
    }


# ----------------------------------------------------------------- C emission ---
def f32_literal(v: float) -> str:
    """9 significant decimal digits round-trips float32 exactly (IEEE-754 binary32)."""
    x = np.float32(v)
    if x == 0:
        x = np.float32(0.0)          # normalise -0.0 out of the table
    return "%.9ef" % float(x)


def emit_header(path: str, A32: np.ndarray, Q15: np.ndarray, q15_one: int,
                meta: dict) -> None:
    m, n = A32.shape
    guard = "MQTT_FRAME_TABLE_H"
    L = []
    ap = L.append
    ap("/* frame_table.h -- GENERATED by frame_table_gen.py.  DO NOT EDIT BY HAND. */")
    ap("/*")
    ap(f" * generated_utc     : {meta['generated_utc']}")
    ap(f" * frame kind        : {meta['kind']}   seed {meta['seed']}")
    ap(f" * dimensions        : m = {m} rows (coefficients), n = {n} cols (signal dim)")
    ap(f" * redundancy R = m/n: {m / n:.6g}")
    ap(f" * tightness residual: {meta['tightness_residual']:.3e}   (A^T A = (m/n) I)")
    ap(f" * row norms         : [{meta['row_norm_min']:.9f}, {meta['row_norm_max']:.9f}]")
    ap(f" * packet map        : P = {meta['P']} packets, {m // meta['P']} coeff/packet,"
       f" mode = {meta['map_mode']}")
    ap(f" * min surviving pkts: {meta['packet_erasure']['min_surviving_packets']}")
    ap(f" * worst cond(A_S) over ALL {meta['packet_erasure']['n_patterns_checked']}"
       f" packet-erasure patterns, by surviving-packet count:")
    for _s, _v in sorted(meta['packet_erasure']['by_s'].items()):
        _flag = ""
        if _s == meta['packet_erasure']['min_surviving_packets']:
            _flag = "   <- s_min, EXACTLY DETERMINED: algebraically recoverable, numerically fragile"
        elif _s == meta['packet_erasure']['usable_surviving_packets']:
            _flag = "   <- s_usable, the honest operating threshold"
        ap(f" *     s = {_s}/{meta['P']} packets:  worst cond = {_v['cond']:11.5g}"
           f"  (over {_v['n_patterns']:3d} patterns, {_v['n_singular']} singular){_flag}")
    ap(f" * worst cond(A_S) over {meta['random_subsets']['n_subsets_checked']}"
       f" n-subsets{' (exhaustive)' if meta['random_subsets']['exhaustive'] else ''}:"
       f" {meta['random_subsets']['worst_cond']:.6g}")
    ap(f" * sha256(float table): {meta['sha256_f32']}")
    ap(" *")
    ap(" * FOOTPRINT (this table only; add frame_codec.o text, see README):")
    ap(f" *   float32 table : {m * n * 4:6d} B .rodata (flash)")
    ap(f" *   int16   table : {m * n * 2:6d} B .rodata (flash)")
    ap(f" *   encoder RAM   : n*4 = {n * 4} B input + m*4 = {m * 4} B output, no heap")
    ap(" */")
    ap(f"#ifndef {guard}")
    ap(f"#define {guard}")
    ap("")
    ap("#include <stdint.h>")
    ap("")
    ap(f'#define FC_FRAME_KIND      "{meta["kind"]}"')
    ap(f"#define FC_FRAME_SEED      {meta['seed']}u")
    ap(f"#define FC_FRAME_M         {m}")
    ap(f"#define FC_FRAME_N         {n}")
    ap(f"#define FC_FRAME_P         {meta['P']}          /* packets per signal */")
    ap(f"#define FC_FRAME_C         {m // meta['P']}          /* coefficients per packet */")
    ap(f'#define FC_FRAME_MAP_MODE  "{meta["map_mode"]}"')
    ap("")
    ap("/* Erasure thresholds.  S_MIN is algebraic (enough coefficients for a determined")
    ap(" * system); S_USABLE is the numerically honest one -- see frame_table_gen.py. */")
    ap(f"#define FC_FRAME_S_MIN     {meta['packet_erasure']['min_surviving_packets']}"
       f"   /* worst cond(A_S) = {meta['packet_erasure']['cond_at_s_min']:.4g} */")
    ap(f"#define FC_FRAME_S_USABLE  {meta['packet_erasure']['usable_surviving_packets']}"
       f"   /* worst cond(A_S) = {meta['packet_erasure']['cond_at_s_usable']:.4g} */")
    ap("")
    ap("/* Q15 table scale:  FC_FRAME_Q15[i] == round(A[i] * FC_FRAME_Q15_ONE). */")
    ap(f"#define FC_FRAME_Q15_ONE   {q15_one}")
    ap(f"#define FC_FRAME_Q15_SHIFT {int(round(np.log2(q15_one)))}"
       "   /* log2(FC_FRAME_Q15_ONE), exact power of two */")
    ap("")
    ap("/* Analysis operator, row-major: A[k*FC_FRAME_N + i] = f_k[i].  y = A x. */")
    ap(f"extern const float   fc_frame_f32[{m} * {n}];")
    ap(f"extern const int16_t fc_frame_q15[{m} * {n}];")
    ap("")
    ap("#ifdef FC_FRAME_TABLE_DEFINE")
    ap(f"const float fc_frame_f32[{m} * {n}] = {{")
    for k in range(m):
        row = ", ".join(f32_literal(v) for v in A32[k])
        ap(f"  /* f_{k:<3d} */ {row}{',' if k + 1 < m else ''}")
    ap("};")
    ap("")
    ap(f"const int16_t fc_frame_q15[{m} * {n}] = {{")
    for k in range(m):
        row = ", ".join(str(int(v)) for v in Q15[k])
        ap(f"  /* f_{k:<3d} */ {row}{',' if k + 1 < m else ''}")
    ap("};")
    ap("#endif /* FC_FRAME_TABLE_DEFINE */")
    ap("")
    ap(f"#endif /* {guard} */")
    with open(path, "w") as fh:
        fh.write("\n".join(L) + "\n")


# ------------------------------------------------------------------------ main ---
def generate(n: int, m: int, kind: str, seed: int, P: int, map_mode: str,
             out_prefix: str, out_dir: str, n_subset_samples: int,
             cond_limit: float, quiet: bool = False):
    A = build_frame(kind, m, n, seed)

    # Round to float32 FIRST, then run every check on the float32 table, because the
    # float32 table is what the MCU actually executes.  Checking float64 and shipping
    # float32 would be checking a different matrix.
    A32 = A.astype(np.float32)
    A_chk = A32.astype(np.float64)

    tr = tightness_residual(A_chk)
    rn_min, rn_max = row_norm_spread(A_chk)
    pe = exhaustive_packet_erasure_check(A_chk, P, map_mode)
    rsub = random_subset_check(A_chk, n_subset_samples, seed)

    amax = float(np.abs(A32).max())
    # Q15 scale is a power of two so the C decode is a shift, not a divide.
    q15_one = 1 << int(np.floor(np.log2(32767.0 / max(amax, 1e-12))))
    q15_one = min(q15_one, 32768)
    Q15 = np.clip(np.rint(A_chk * q15_one), -32768, 32767).astype(np.int16)
    q15_rel_err = float(np.abs(Q15.astype(np.float64) / q15_one - A_chk).max()
                        / max(amax, 1e-12))

    sha_f32 = hashlib.sha256(A32.tobytes(order="C")).hexdigest()
    sha_q15 = hashlib.sha256(Q15.tobytes(order="C")).hexdigest()

    meta = {
        "generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "generator": "frame_table_gen.py",
        "numpy_version": np.__version__,
        "kind": kind, "seed": seed, "m": m, "n": n, "R": m / n,
        "P": P, "c": m // P, "map_mode": map_mode,
        "frame_bound_convention": "A^T A = (m/n) I_n",
        "tightness_residual": tr,
        "row_norm_min": rn_min, "row_norm_max": rn_max,
        "packet_erasure": pe,
        "random_subsets": rsub,
        "q15_one": q15_one, "q15_max_rel_err": q15_rel_err,
        "sha256_f32": sha_f32, "sha256_q15": sha_q15,
        "flash_bytes_f32": m * n * 4, "flash_bytes_q15": m * n * 2,
    }

    os.makedirs(out_dir, exist_ok=True)
    h_path = os.path.join(out_dir, out_prefix + ".h")
    npz_path = os.path.join(out_dir, out_prefix + ".npz")
    json_path = os.path.join(out_dir, out_prefix + ".json")

    emit_header(h_path, A32, Q15, q15_one, meta)
    np.savez(npz_path, A_f32=A32, A_q15=Q15, q15_one=np.int32(q15_one),
             m=np.int32(m), n=np.int32(n), P=np.int32(P),
             kind=np.array(kind), map_mode=np.array(map_mode), seed=np.int64(seed))
    with open(json_path, "w") as fh:
        json.dump(meta, fh, indent=2, default=float)

    if not quiet:
        report(meta, h_path, npz_path, json_path)

    # GATE.  Enforced at s_usable = s_min + 1 surviving packets, not at s_min: the
    # exactly-determined case is a square submatrix whose condition number has a heavy
    # tail for every family, so gating there would reject every frame that exists.
    # cond at s_min is reported (and lands in the C header) but does not gate.
    cu = pe["cond_at_s_usable"]
    ok = (tr < 1e-5
          and pe["n_singular_at_s_min"] == 0            # no *algebraic* failure allowed
          and (np.isnan(cu) or (np.isfinite(cu) and cu <= cond_limit)))
    meta["gate"] = {"cond_limit": cond_limit, "gated_at_s": pe["usable_surviving_packets"],
                    "passed": bool(ok)}
    return meta, ok


def report(meta, h_path, npz_path, json_path):
    m, n, P = meta["m"], meta["n"], meta["P"]
    pe, rs = meta["packet_erasure"], meta["random_subsets"]
    print("=" * 78)
    print(f"FRAME  kind={meta['kind']}  m={m}  n={n}  R={m/n:.4g}  seed={meta['seed']}")
    print("=" * 78)
    print(f"  tightness residual ||A^T A - (m/n)I||_F/(m/n) = {meta['tightness_residual']:.3e}"
          f"   {'PASS' if meta['tightness_residual'] < 1e-5 else '**FAIL**'}")
    eqn = meta["row_norm_max"] - meta["row_norm_min"] < 1e-5
    print(f"  row norms in [{meta['row_norm_min']:.9f}, {meta['row_norm_max']:.9f}]"
          f"   equal-norm: {'yes' if eqn else 'NO (unequal coefficient dynamic range)'}")
    print(f"  packet map: P={P}, c={meta['c']} coeff/packet, mode={meta['map_mode']}")
    print()
    print(f"  EXHAUSTIVE packet-erasure conditioning ({pe['n_patterns_checked']} patterns):")
    print(f"      {'s pkts':>7} {'patterns':>9} {'singular':>9} {'worst cond(A_S)':>17}"
          f" {'eta':>9}   note")
    for sv, v in sorted(pe["by_s"].items()):
        note = ""
        if sv == pe["min_surviving_packets"]:
            note = "s_min: determined, fragile"
        elif sv == pe["usable_surviving_packets"]:
            note = "s_usable: operating point"
        print(f"      {sv:>7} {v['n_patterns']:>9} {v['n_singular']:>9}"
              f" {v['cond']:>17.6g} {v['eta']:>9.4g}   {note}")
    print()
    print(f"  RANDOM n-subset check ({rs['n_subsets_checked']} of {rs['total_subsets']}"
          f"{', exhaustive' if rs['exhaustive'] else ', sampled'}):")
    print(f"      cond quantiles    : median {rs['median_cond']:.4g} | p90 {rs['p90_cond']:.4g}"
          f" | p99 {rs['p99_cond']:.4g} | worst {rs['worst_cond']:.4g}")
    print(f"      frac cond > 1e3   : {rs['frac_cond_gt_1e3']:.3%}"
          f"   ({rs['n_singular']} beyond float32 invertibility)")
    print("      [reported, not gated: square subsets have a heavy cond tail by nature]")
    print(f"  Q15 table: one = {meta['q15_one']} (2^{int(round(np.log2(meta['q15_one'])))}),"
          f" max rel err {meta['q15_max_rel_err']:.3e}")
    print(f"  flash: float32 {meta['flash_bytes_f32']} B | int16 {meta['flash_bytes_q15']} B")
    print(f"  sha256(f32) = {meta['sha256_f32'][:32]}...")
    print(f"  wrote {h_path}")
    print(f"        {npz_path}")
    print(f"        {json_path}")


def self_test():
    """Run every family at the default geometry and print the comparison table.

    This is the evidence for the default choice.  It also demonstrates two claims the
    paper makes and a referee will check:
      * a tight frame need not be erasure-robust (harmonic, repetition);
      * right-multiplication by an orthogonal matrix cannot change subset conditioning
        (harmonic_rot has cond identical to harmonic, row for row).
    """
    n, m, P = 32, 64, 8
    rows = []
    for kind in ("eqnorm", "harmonic", "harmonic_rot", "gaussian", "repetition"):
        meta, ok = generate(n, m, kind, DEFAULT_SEED, P, "stride",
                            out_prefix=f"_selftest_{kind}", out_dir="/tmp/fc_selftest",
                            n_subset_samples=5000, cond_limit=50.0, quiet=True)
        pe = meta["packet_erasure"]
        rows.append((kind, meta["tightness_residual"],
                     meta["row_norm_max"] - meta["row_norm_min"],
                     pe["n_singular_at_s_min"], pe["cond_at_s_min"],
                     pe["cond_at_s_usable"], ok))
    print(f"\nSELF-TEST  n={n} m={m} R=2 P={P} stride mapping; s_min=4, s_usable=5")
    print("-" * 96)
    print(f"{'kind':<14}{'tight resid':>13}{'norm spread':>13}"
          f"{'sing @s=4':>11}{'worst K @s=4':>15}{'worst K @s=5':>15}{'gate':>10}")
    print("-" * 96)
    for k, tr, ns, sing, c4, c5, ok in rows:
        print(f"{k:<14}{tr:>13.2e}{ns:>13.2e}{sing:>11d}{c4:>15.4g}{c5:>15.4g}"
              f"{'PASS' if ok else 'FAIL':>10}")
    print("-" * 96)
    print("Readings:")
    print("  * eqnorm  : exactly equal-norm AND tight AND no singular erasure pattern -> DEFAULT.")
    print("  * harmonic: SINGULAR at s_min under the stride map (structured coset degeneracy),")
    print("              yet the best-conditioned family once one extra packet survives.")
    print("  * harmonic_rot: identical conditioning to harmonic. Rotation cannot help.")
    print("  * repetition  : the negative control; fails as designed.")
    expect_pass = {"eqnorm", "gaussian"}
    expect_fail = {"harmonic", "harmonic_rot", "repetition"}
    got_pass = {r[0] for r in rows if r[-1]}
    ok_all = (expect_pass <= got_pass) and not (expect_fail & got_pass)
    print(f"\nself-test verdict: {'PASS' if ok_all else '**FAIL**'}"
          f"  (expected pass: {sorted(expect_pass)}; expected fail: {sorted(expect_fail)};"
          f" actually passed: {sorted(got_pass)})")
    return ok_all


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--n", type=int, default=32, help="signal dimension (even)")
    p.add_argument("--m", type=int, default=64, help="number of frame coefficients, m > n")
    p.add_argument("--kind", default="eqnorm",
                   choices=["eqnorm", "harmonic", "harmonic_rot", "gaussian", "repetition"])
    p.add_argument("--seed", type=int, default=DEFAULT_SEED)
    p.add_argument("--P", type=int, default=8, help="packets per signal (test_plan 1.4)")
    p.add_argument("--map-mode", default="stride", choices=["stride", "contiguous"])
    p.add_argument("--out-prefix", default="frame_table")
    p.add_argument("--out-dir", default=os.path.dirname(os.path.abspath(__file__)))
    p.add_argument("--subset-samples", type=int, default=20000)
    p.add_argument("--cond-limit", type=float, default=50.0,
                   help="fail the build if worst cond(A_S) at s_usable packets exceeds this")
    p.add_argument("--self-test", action="store_true")
    a = p.parse_args(argv)

    if a.self_test:
        return 0 if self_test() else 1

    _, ok = generate(a.n, a.m, a.kind, a.seed, a.P, a.map_mode,
                     a.out_prefix, a.out_dir, a.subset_samples, a.cond_limit)
    if not ok:
        print("\n*** FRAME REJECTED: it is not erasure-robust at this geometry. ***")
        print("    Diagnosis: read the per-s table above.  Singular patterns at s_min mean a")
        print("    structured degeneracy (try --map-mode contiguous or --kind eqnorm); a large")
        print("    cond at s_usable means the geometry is too tight (raise m, or lower P so")
        print("    each packet carries fewer coefficients and erasures are finer-grained).")
    return 0 if ok else 2


if __name__ == "__main__":
    sys.exit(main())
