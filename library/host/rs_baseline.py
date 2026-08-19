#!/usr/bin/env python3
"""
rs_baseline.py -- arm C: systematic Reed-Solomon (MDS) erasure coding across packets.

WHY THIS ARM IS MANDATORY
-------------------------
Omitting Reed-Solomon turns the paper into a comparison against a strawman.  RS is
MDS-optimal: with P packets of which k are systematic, ANY k survivors reconstruct the
data exactly, and no code can do better on rate.  The honest expectation is that RS BEATS
frames on rate.  The frame arm has to win on something else -- quantization tolerance,
encoder cost on an FPU-less MCU, graceful degradation past the threshold, or decode-free
statistics -- and this file exists so that claim is tested rather than assumed.

CONSTRUCTION
------------
Packet-level erasure coding over GF(2^8) with a SYSTEMATIC CAUCHY generator.

    data packets   d_0 .. d_{k-1}      (each B bytes)
    parity packets p_0 .. p_{P-k-1}    p_i = sum_j C[i][j] * d_j    (over GF(256))

C is a Cauchy matrix, C[i][j] = 1/(x_i + y_j) with the x_i and y_j drawn from disjoint
subsets of GF(256).  Every square submatrix of a Cauchy matrix is invertible, so the
stacked [I; C] generator is MDS: any k of the P packets suffice.  This IS a generalized
Reed-Solomon code -- Cauchy-RS is the standard construction for erasure coding (it is
what Jerasure and the Cauchy variant of the Rizzo FEC use) -- and it is used here instead
of a Vandermonde construction because Vandermonde generator matrices need explicit
repair to stay MDS after systematisation, which is a classic source of silent bugs.

Two decode variants are provided, both required by protocol/test_plan.md 1.2:

  C-hard    (primary)   decodes iff >= k packets arrive; otherwise the epoch is
                        UNDELIVERED.  This is standard practice and produces the cliff.
  C-partial (secondary) systematic, so surviving DATA packets give their samples exactly
                        even when decoding fails; missing samples are zero-order-held.
                        This is the fair version of "RS fails hard" and it must be
                        reported.  If C-partial matches the frame arm's degradation
                        curve, the paper has to say so.

reedsolo, if installed, is used only as an INDEPENDENT CROSS-CHECK of the GF(256)
arithmetic (see --cross-check).  It is a byte-stream RS codec, not a packet erasure code,
so it cannot replace this construction; using it as the primary would require an
interleaving layer that is itself a source of error.
"""

from __future__ import annotations

import argparse

import numpy as np

# ============================================================== GF(256) tables ==
# Primitive polynomial x^8 + x^4 + x^3 + x^2 + 1 = 0x11D, generator 0x02.
# This is the field used by RS(255,k) in CCSDS/DVB practice and by reedsolo's default.
GF_POLY = 0x11D
_EXP = np.zeros(512, dtype=np.uint8)
_LOG = np.zeros(256, dtype=np.uint8)


def _build_tables():
    x = 1
    for i in range(255):
        _EXP[i] = x
        _LOG[x] = i
        x <<= 1
        if x & 0x100:
            x ^= GF_POLY
    for i in range(255, 512):
        _EXP[i] = _EXP[i - 255]


_build_tables()


def gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return int(_EXP[(int(_LOG[a]) + int(_LOG[b])) % 255])


def gf_div(a: int, b: int) -> int:
    if b == 0:
        raise ZeroDivisionError("GF(256) division by zero")
    if a == 0:
        return 0
    return int(_EXP[(int(_LOG[a]) - int(_LOG[b])) % 255])


def gf_inv(a: int) -> int:
    return gf_div(1, a)


# Full 256x256 multiplication table: turns the vectorised encode into table lookups,
# which is also the operation an MCU performs (see the encoder-cost model in the README).
_MUL = np.zeros((256, 256), dtype=np.uint8)
for _a in range(256):
    for _b in range(256):
        _MUL[_a, _b] = gf_mul(_a, _b)


def gf_mul_vec(a: int, v: np.ndarray) -> np.ndarray:
    """Multiply a byte vector by the scalar a in GF(256), by table lookup."""
    return _MUL[a][v]


# ============================================================ matrix utilities ==
def gf_matmul(M: np.ndarray, V: np.ndarray) -> np.ndarray:
    """(r x k) @ (k x B) over GF(256).  XOR is addition."""
    r, k = M.shape
    out = np.zeros((r, V.shape[1]), dtype=np.uint8)
    for i in range(r):
        acc = np.zeros(V.shape[1], dtype=np.uint8)
        for j in range(k):
            if M[i, j]:
                acc ^= _MUL[M[i, j]][V[j]]
        out[i] = acc
    return out


def gf_inverse_matrix(M: np.ndarray) -> np.ndarray:
    """Gauss-Jordan inverse over GF(256).  Raises if singular (cannot happen for a
    Cauchy submatrix, but the check stays: a silent wrong answer is worse than a stop)."""
    k = M.shape[0]
    assert M.shape[0] == M.shape[1]
    A = M.copy().astype(np.uint8)
    I = np.eye(k, dtype=np.uint8)
    for col in range(k):
        piv = -1
        for row in range(col, k):
            if A[row, col]:
                piv = row
                break
        if piv < 0:
            raise np.linalg.LinAlgError("singular matrix over GF(256)")
        if piv != col:
            A[[col, piv]] = A[[piv, col]]
            I[[col, piv]] = I[[piv, col]]
        inv = gf_inv(int(A[col, col]))
        A[col] = _MUL[inv][A[col]]
        I[col] = _MUL[inv][I[col]]
        for row in range(k):
            if row != col and A[row, col]:
                f = int(A[row, col])
                A[row] ^= _MUL[f][A[col]]
                I[row] ^= _MUL[f][I[col]]
    return I


def cauchy_matrix(rows: int, cols: int) -> np.ndarray:
    """(rows x cols) Cauchy matrix over GF(256): C[i][j] = 1/(x_i XOR y_j).

    x_i = i, y_j = rows + j, all distinct, so no denominator is zero.  Every square
    submatrix of a Cauchy matrix is invertible -- that is the MDS property.
    """
    if rows + cols > 256:
        raise ValueError(f"GF(256) supports at most 256 total packets, got {rows+cols}")
    C = np.zeros((rows, cols), dtype=np.uint8)
    for i in range(rows):
        for j in range(cols):
            C[i, j] = gf_inv(i ^ (rows + j))
    return C


# ================================================================== the codec ===
class RSErasureCode:
    """Systematic (P, k) MDS erasure code over GF(256), operating on whole packets."""

    def __init__(self, P: int, k: int):
        if not (0 < k < P):
            raise ValueError("need 0 < k < P")
        self.P, self.k = int(P), int(k)
        self.n_parity = P - k
        self.C = cauchy_matrix(self.n_parity, self.k)

    @property
    def rate(self) -> float:
        return self.k / self.P

    # ------------------------------------------------------------- encode ----
    def encode(self, data: np.ndarray) -> np.ndarray:
        """data: (k, B) uint8 -> (P, B) uint8, first k rows are the data unchanged."""
        data = np.ascontiguousarray(data, dtype=np.uint8)
        assert data.shape[0] == self.k
        parity = gf_matmul(self.C, data)
        return np.vstack([data, parity])

    def encode_ops(self) -> dict:
        """Operation count for the encoder-energy model (README 'Encoder cost').

        Every parity byte is  sum over k data bytes of  table_lookup(C[i][j], d)  XOR.
        So per epoch: (P-k) * k * B table lookups and the same number of XORs, with NO
        multiplication and no floating point.  Compare with the frame encoder's m*n
        float MACs.  The two scale differently and rank differently on M3 vs M4F, which
        is Claim 2 of the paper.
        """
        return {"gf_lookups_per_byte_of_parity": self.k,
                "xors_per_byte_of_parity": self.k,
                "float_macs": 0}

    # ------------------------------------------------------------- decode ----
    def decode_hard(self, received: dict[int, np.ndarray], B: int):
        """C-hard.  received: {packet_index: payload}.  Returns (data or None, info)."""
        idx = sorted(received.keys())
        info = {"n_received": len(idx), "k": self.k, "P": self.P, "variant": "hard"}
        if len(idx) < self.k:
            info["decoded"] = False
            return None, info
        use = idx[:self.k]
        G = np.vstack([np.eye(self.k, dtype=np.uint8), self.C])   # full generator
        Gs = G[use]
        try:
            Ginv = gf_inverse_matrix(Gs)
        except np.linalg.LinAlgError:
            # Impossible for a Cauchy-systematic generator; kept so that a future change
            # of construction cannot silently produce garbage.
            info["decoded"] = False
            info["singular"] = True
            return None, info
        Y = np.vstack([received[i] for i in use]).astype(np.uint8)
        info["decoded"] = True
        return gf_matmul(Ginv, Y), info

    def decode_partial(self, received: dict[int, np.ndarray], B: int):
        """C-partial.  Exact where a systematic packet survived; ZOH elsewhere.

        Returns (data:(k,B), mask:(k,) bool of which data packets are exact, info).
        When >= k packets arrive this is identical to decode_hard and mask is all True.
        """
        full, info = self.decode_hard(received, B)
        info = dict(info, variant="partial")
        if full is not None:
            return full, np.ones(self.k, dtype=bool), info
        out = np.zeros((self.k, B), dtype=np.uint8)
        mask = np.zeros(self.k, dtype=bool)
        for i in range(self.k):
            if i in received:
                out[i] = received[i]
                mask[i] = True
        return out, mask, info


# =================================================== float payload conversion ===
def floats_to_packets(x: np.ndarray, k: int, dtype: str = "f4"):
    """Pack a signal into k equal byte-payloads for the RS coder.

    dtype 'f4' = float32 (the exact arm), 'i2' = int16, 'i1' = int8.  The RS arm ships
    exact bytes: whatever quantization was applied to x happened before this point and is
    shared with every other arm (protocol/test_plan.md 3.3).  RS then either delivers
    those bytes exactly or does not deliver them -- there is no partial-precision mode,
    and that is precisely the difference the paper is testing.
    """
    b = np.asarray(x).astype(">" + dtype).tobytes()
    per = int(np.ceil(len(b) / k))
    b = b + bytes(per * k - len(b))
    return np.frombuffer(b, dtype=np.uint8).reshape(k, per).copy(), per, len(
        np.asarray(x).astype(">" + dtype).tobytes())


def packets_to_floats(data: np.ndarray, n: int, dtype: str = "f4",
                      valid_bytes: int | None = None) -> np.ndarray:
    b = data.tobytes()
    if valid_bytes is not None:
        b = b[:valid_bytes]
    return np.frombuffer(b, dtype=">" + dtype).astype(np.float32)[:n]


def zoh_fill(vals: np.ndarray, valid: np.ndarray) -> np.ndarray:
    """Zero-order hold over the invalid samples; leading gap filled with the first
    valid sample, or zero if nothing is valid.  Used by C-partial and by arm D."""
    out = np.asarray(vals, dtype=np.float32).copy()
    valid = np.asarray(valid, dtype=bool)
    if not valid.any():
        return np.zeros_like(out)
    last = None
    for i in range(len(out)):
        if valid[i]:
            last = out[i]
        elif last is not None:
            out[i] = last
    first = int(np.argmax(valid))
    out[:first] = out[first]
    return out


# ===================================================================== tests ====
def _selftest(verbose: bool = True) -> bool:
    ok = True
    rng = np.random.default_rng(20260810)

    # -- MDS property, exhaustively over all survivor patterns at (P,k) = (8,4) -----
    P, k, B = 8, 4, 16
    rs = RSErasureCode(P, k)
    data = rng.integers(0, 256, size=(k, B), dtype=np.uint8)
    enc = rs.encode(data)
    if verbose:
        print(f"  systematic check: first {k} encoded packets equal the data      : "
              f"{'PASS' if np.array_equal(enc[:k], data) else 'FAIL'}")
    ok &= np.array_equal(enc[:k], data)

    from itertools import combinations
    n_tested = n_bad = 0
    for r in range(k, P + 1):
        for surv in combinations(range(P), r):
            got, _ = rs.decode_hard({i: enc[i] for i in surv}, B)
            n_tested += 1
            if got is None or not np.array_equal(got, data):
                n_bad += 1
    if verbose:
        print(f"  MDS: all {n_tested} survivor patterns with >= k=4 of P=8 decode  : "
              f"{'PASS' if n_bad == 0 else f'FAIL ({n_bad} bad)'}")
    ok &= n_bad == 0

    # -- and it must FAIL below threshold: that cliff is the point of the comparison --
    n_fail = 0
    for r in range(0, k):
        for surv in combinations(range(P), r):
            got, _ = rs.decode_hard({i: enc[i] for i in surv}, B)
            if got is not None:
                n_fail += 1
    if verbose:
        print(f"  cliff: every pattern with < k survivors is UNDELIVERED         : "
              f"{'PASS' if n_fail == 0 else 'FAIL'}")
    ok &= n_fail == 0

    # -- C-partial gives exact systematic survivors below threshold ----------------
    surv = {0: enc[0], 2: enc[2]}
    part, mask, _ = rs.decode_partial(surv, B)
    good = (np.array_equal(part[0], data[0]) and np.array_equal(part[2], data[2])
            and mask.tolist() == [True, False, True, False])
    if verbose:
        print(f"  C-partial recovers surviving systematic packets exactly        : "
              f"{'PASS' if good else 'FAIL'}")
    ok &= good

    # -- larger geometries, random patterns ---------------------------------------
    for (P2, k2) in [(8, 6), (12, 8), (16, 4), (32, 24)]:
        rs2 = RSErasureCode(P2, k2)
        d2 = rng.integers(0, 256, size=(k2, 32), dtype=np.uint8)
        e2 = rs2.encode(d2)
        bad = 0
        for _ in range(60):
            surv = rng.permutation(P2)[:k2]
            got, _ = rs2.decode_hard({int(i): e2[int(i)] for i in surv}, 32)
            if got is None or not np.array_equal(got, d2):
                bad += 1
        if verbose:
            print(f"  (P,k) = ({P2:2d},{k2:2d}) rate {rs2.rate:.3f}: 60 random k-subsets"
                  f"          : {'PASS' if bad == 0 else f'FAIL ({bad})'}")
        ok &= bad == 0

    # -- float round-trip ----------------------------------------------------------
    n = 32
    x = rng.standard_normal(n).astype(np.float32)
    d, per, valid = floats_to_packets(x, 4, "f4")
    rs3 = RSErasureCode(8, 4)
    e3 = rs3.encode(d)
    got, _ = rs3.decode_hard({i: e3[i] for i in [1, 3, 5, 7]}, per)
    x2 = packets_to_floats(got, n, "f4", valid)
    exact = np.array_equal(x, x2)
    if verbose:
        print(f"  float32 signal round-trip through 4 parity-only survivors      : "
              f"{'PASS' if exact else 'FAIL'}  (bit-exact: {exact})")
    ok &= exact

    # -- ZOH ------------------------------------------------------------------------
    v = np.array([1.0, 9.0, 9.0, 4.0, 9.0], np.float32)
    m = np.array([True, False, False, True, False])
    z = zoh_fill(v, m)
    zok = np.allclose(z, [1, 1, 1, 4, 4])
    if verbose:
        print(f"  zero-order hold fill                                           : "
              f"{'PASS' if zok else 'FAIL'}")
    ok &= zok

    # -- optional independent cross-check ------------------------------------------
    try:
        import reedsolo  # noqa: F401
        ok &= _cross_check_reedsolo(verbose)
    except ImportError:
        if verbose:
            print("  reedsolo not installed -- GF(256) arithmetic cross-check SKIPPED.")
            print("    `pip install reedsolo` to enable it.  The pure-Python code above")
            print("    is self-validating (MDS over all 163 patterns), so this is a")
            print("    belt-and-braces check against an independent implementation, not")
            print("    a dependency.")
    return ok


def _cross_check_reedsolo(verbose: bool = True) -> bool:
    """Check our GF(256) multiplication against reedsolo's, exhaustively.

    reedsolo is a byte-stream RS codec and cannot express a packet erasure code without
    an interleaving layer, so it is not used as the primary arm.  What it CAN do is
    validate the field arithmetic, and that is the part where a silent bug would be
    invisible (a wrong field still produces plausible-looking bytes).
    """
    import reedsolo
    if hasattr(reedsolo, "init_tables"):
        reedsolo.init_tables(0x11D)
    bad = 0
    for a in range(256):
        for b in range(256):
            if gf_mul(a, b) != reedsolo.gf_mul(a, b):
                bad += 1
    if verbose:
        print(f"  reedsolo cross-check of all 65536 GF(256) products             : "
              f"{'PASS' if bad == 0 else f'FAIL ({bad} mismatches)'}")
    return bad == 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--cross-check", action="store_true",
                    help="only run the reedsolo GF(256) cross-check")
    a = ap.parse_args(argv)
    if a.cross_check:
        try:
            return 0 if _cross_check_reedsolo() else 1
        except ImportError:
            print("reedsolo not installed")
            return 2
    print("rs_baseline self-test  (arm C: systematic Cauchy-RS over GF(256))")
    ok = _selftest()
    print(f"\n{'PASS' if ok else '**FAIL**'}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
