#!/usr/bin/env python3
"""
framecodec.py -- host-side reference encoder/decoder for the tight-frame payload codec.

This is the REFERENCE implementation.  Every published number comes from here; the C
code in impl/c/ is the thing that runs on the node and is validated against this
(host/tests/test_c_vs_numpy.py).  When the two disagree, this file is right unless the
disagreement is a bug in this file.

The decode of record is the SVD pseudo-inverse, x_hat = pinv(A_S) y_S, NOT the normal
equations.  Forming A_S^T A_S squares the condition number, and at the exactly-determined
survivor count cond(A_S) is already ~10^2--10^3 (see the per-survivor table printed by
c/frame_table_gen.py), so the normal equations would lose most of a float32 mantissa
there.  The C decoder uses the normal equations with a double accumulator because an
embedded gateway cannot afford an SVD; it is validated against this one and its extra
error is reported, not hidden.

Conventions, identical to c/frame_codec.h:
    A is m x n, row k = frame vector f_k^T.        y = A x        (m*n MACs)
    A^T A = (m/n) I_n                              (tight, bound m/n)
    x = (n/m) A^T y                                (synthesis when nothing is lost)
    ||x||^2 = (n/m) ||y||^2                        (Parseval; decode-free statistics)
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass

import numpy as np

from wire import (Dtype, MapMode, Scheme, build_packet, coeff_indices_for_packet,
                  parse_packet, quantize_coeffs)

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_TABLE = os.path.join(HERE, "..", "c", "frame_table.npz")


# =============================================================================== #
@dataclass
class Frame:
    """A tight frame plus its packetization, loaded from what the C build compiled in.

    Loading the .npz that frame_table_gen.py wrote -- rather than reconstructing the
    frame from its parameters -- guarantees the host uses the EXACT float32 values that
    are in the MCU's flash.  Reconstructing would introduce float64-vs-float32
    differences that would then be misattributed to the codec.
    """
    A: np.ndarray          # (m, n) float32, the analysis operator
    A_q15: np.ndarray      # (m, n) int16
    q15_one: int
    P: int
    map_mode: int
    kind: str = "?"
    seed: int = -1

    # ---------------------------------------------------------------- loading ---
    @staticmethod
    def load(path: str = DEFAULT_TABLE) -> "Frame":
        d = np.load(path, allow_pickle=False)
        mode = str(d["map_mode"])
        return Frame(A=np.ascontiguousarray(d["A_f32"], dtype=np.float32),
                     A_q15=np.ascontiguousarray(d["A_q15"], dtype=np.int16),
                     q15_one=int(d["q15_one"]), P=int(d["P"]),
                     map_mode=int(MapMode.STRIDE if mode.startswith("s")
                                  else MapMode.CONTIGUOUS),
                     kind=str(d["kind"]), seed=int(d["seed"]))

    @property
    def m(self) -> int: return int(self.A.shape[0])

    @property
    def n(self) -> int: return int(self.A.shape[1])

    @property
    def R(self) -> float: return self.m / self.n

    @property
    def c(self) -> int: return self.m // self.P

    @property
    def s_min_packets(self) -> int:
        """Smallest packet count that is algebraically sufficient (s*c >= n)."""
        return int(np.ceil(self.n / self.c))

    # ----------------------------------------------------------------- checks ---
    def tightness_residual(self) -> float:
        G = self.A.astype(np.float64).T @ self.A.astype(np.float64)
        t = self.m / self.n
        return float(np.linalg.norm(G - t * np.eye(self.n), "fro") / t)

    def subframe_cond(self, seen: np.ndarray) -> float:
        """cond(A_S) by SVD.  This is the kappa the paper logs for every epoch."""
        A_S = self.A[np.asarray(seen, dtype=bool)]
        if A_S.shape[0] < self.n:
            return float("inf")
        sv = np.linalg.svd(A_S.astype(np.float64), compute_uv=False)
        return float("inf") if sv[-1] <= 0 else float(sv[0] / sv[-1])

    def tightness_defect(self, seen: np.ndarray) -> float:
        """eta(S) >= 1, equal to 1 iff the surviving sub-frame is itself tight.

        eta = (s/n^2) * sum_i 1/lambda_i(A_S^T A_S).  Matches math/verify_foundation.py.
        """
        A_S = self.A[np.asarray(seen, dtype=bool)].astype(np.float64)
        s = A_S.shape[0]
        if s < self.n:
            return float("inf")
        lam = np.linalg.eigvalsh(A_S.T @ A_S)
        if lam.min() <= 0:
            return float("inf")
        return float((s / self.n ** 2) * np.sum(1.0 / lam))

    # ---------------------------------------------------------------- encoding ---
    def encode(self, x: np.ndarray) -> np.ndarray:
        """y = A x in float64, then rounded to float32.  The accuracy reference."""
        return (self.A.astype(np.float64) @ np.asarray(x, np.float64)).astype(np.float32)

    def encode_f32_sequential(self, x: np.ndarray) -> np.ndarray:
        """Bit-level model of fc_encode_f32(): float32 accumulation in ROW ORDER.

        numpy's `A @ x` uses BLAS with pairwise/blocked summation, so it does not
        reproduce the MCU's sequential float32 accumulation bit for bit.  This routine
        does, which is why the C-vs-Python test can assert near-exact agreement instead
        of hand-waving about "float noise".  It is slow on purpose; do not use it for
        bulk experiments.
        """
        x32 = np.asarray(x, dtype=np.float32)
        y = np.empty(self.m, dtype=np.float32)
        for k in range(self.m):
            acc = np.float32(0.0)
            row = self.A[k]
            for i in range(self.n):
                acc = np.float32(acc + np.float32(row[i] * x32[i]))
            y[k] = acc
        return y

    def encode_q15(self, xq: np.ndarray, out_shift: int = 2):
        """Bit-exact model of fc_encode_q15(): int64 MACs, rounded arithmetic shift.

        Returns (y_q15:int16, n_saturated:int).  Multiply the result by
        2**out_shift to get back into xq's LSB units.
        """
        xq = np.asarray(xq, dtype=np.int64)
        shift = int(np.log2(self.q15_one))
        assert 2 ** shift == self.q15_one, "q15_one must be a power of two"
        s = shift + out_shift
        acc = self.A_q15.astype(np.int64) @ xq            # exact integer arithmetic
        half = np.int64(1) << (s - 1)
        acc = np.where(acc >= 0, acc + half, acc - half)
        # C uses >> on a signed int64, i.e. an ARITHMETIC shift (floor division by 2^s).
        # numpy's >> on int64 is also arithmetic, so this matches; // 2**s would too.
        out = acc >> s
        n_sat = int(np.count_nonzero((out > 32767) | (out < -32768)))
        return np.clip(out, -32768, 32767).astype(np.int16), n_sat

    # --------------------------------------------------------------- packetize ---
    def packetize(self, y: np.ndarray, *, dtype: int = Dtype.F32,
                  scheme: int = Scheme.FRAME, stream_id: int = 0, epoch: int = 0):
        """One signal -> P ready-to-publish payloads.  Returns (list[bytes], q_scale)."""
        _, q_scale, _ = quantize_coeffs(y, dtype)
        pkts = [build_packet(y, j, m=self.m, n=self.n, P=self.P, scheme=scheme,
                             dtype=dtype, q_scale=float(q_scale),
                             stream_id=stream_id, epoch=epoch, mode=self.map_mode)
                for j in range(self.P)]
        return pkts, float(q_scale)

    def depacketize(self, pkts):
        """Surviving payloads -> (y_acc, seen).  Duplicates are idempotent."""
        y = np.zeros(self.m, dtype=np.float32)
        seen = np.zeros(self.m, dtype=bool)
        for p in pkts:
            _, idx, vals = parse_packet(p)
            fresh = ~seen[idx]
            y[idx[fresh]] = vals[fresh]
            seen[idx] = True
        return y, seen

    def packet_survivor_mask(self, pkt_alive: np.ndarray) -> np.ndarray:
        """Boolean packet mask (length P) -> boolean coefficient mask (length m)."""
        seen = np.zeros(self.m, dtype=bool)
        for j, alive in enumerate(np.asarray(pkt_alive, dtype=bool)):
            if alive:
                seen[coeff_indices_for_packet(self.m, self.P, j, self.map_mode)] = True
        return seen

    # ------------------------------------------------------------------ decode ---
    def decode(self, y: np.ndarray, seen: np.ndarray, rcond: float | None = None):
        """x_hat = pinv(A_S) y_S.  THE decoder of record.

        Works for ANY survivor count:
          * s > n : overdetermined least squares, the redundancy is doing its job;
          * s = n : exactly determined -- correct in exact arithmetic, but see the
                    condition number, it can be O(10^3);
          * s < n : underdetermined -- pinv returns the MINIMUM-NORM solution, which is
                    the graceful-degradation regime.  x_hat keeps the component of x in
                    row-space(A_S) and sets the rest to zero, so NMSE tends to (n-s)/n
                    rather than to a decode failure.  This is exactly the behaviour a
                    Reed-Solomon block does not have, and the reason this returns a
                    result instead of raising.

        Returns (x_hat, info) where info carries the diagnostics the analysis needs.
        """
        seen = np.asarray(seen, dtype=bool)
        s = int(seen.sum())
        A_S = self.A[seen].astype(np.float64)
        y_S = np.asarray(y, dtype=np.float64)[seen]
        info = {"n_survivors": s, "determined": s >= self.n,
                "kappa": self.subframe_cond(seen) if s >= self.n else float("inf")}
        if s == 0:
            return np.zeros(self.n, dtype=np.float32), info
        x_hat = np.linalg.pinv(A_S, rcond=(rcond if rcond is not None else 1e-12)) @ y_S
        return x_hat.astype(np.float32), info

    def decode_tight(self, y: np.ndarray) -> np.ndarray:
        """x = (n/m) A^T y.  Valid only when every coefficient survived."""
        return ((self.n / self.m)
                * (self.A.astype(np.float64).T @ np.asarray(y, np.float64))
                ).astype(np.float32)

    # ------------------------------------------------- decode-free statistics ---
    def energy_estimate(self, y: np.ndarray, seen: np.ndarray):
        """||x||^2 ~= (n/s) sum_{k in S} y_k^2 -- no reconstruction, s MACs.

        Exact when s = m (the Parseval identity), unbiased over uniformly random erasure
        patterns otherwise.  Returns (energy_hat, rms_hat).  This is the paper's Claim 3:
        a gateway can run threshold/alarm logic on every epoch and only pay for the
        least-squares solve when the alarm fires.
        """
        seen = np.asarray(seen, dtype=bool)
        s = int(seen.sum())
        if s == 0:
            return float("nan"), float("nan")
        acc = float(np.sum(np.asarray(y, np.float64)[seen] ** 2))
        e = (self.n / s) * acc
        return e, float(np.sqrt(e / self.n))


# ---------------------------------------------------------------------- helpers ---
def nmse(x: np.ndarray, x_hat: np.ndarray) -> float:
    """||x - x_hat||^2 / ||x||^2.  The paper's fidelity metric (test_plan 3.1)."""
    x = np.asarray(x, dtype=np.float64)
    x_hat = np.asarray(x_hat, dtype=np.float64)
    den = float(x @ x)
    if den <= 0:
        return 0.0 if float((x - x_hat) @ (x - x_hat)) <= 0 else float("inf")
    return float((x - x_hat) @ (x - x_hat) / den)


def quantize_signal(x: np.ndarray, bits: int, full_scale: float | None = None):
    """Uniform mid-tread quantization of the SIGNAL, applied identically to every arm.

    protocol/test_plan.md 3.3: quantize x once, at the node, before encoding, so that the
    fidelity floor is common to A, B, C and D and the (quantization x loss) interaction
    is interpretable.  Returns (x_q_reals, codes, scale).
    """
    x = np.asarray(x, dtype=np.float64)
    if bits <= 0:
        return x.astype(np.float32), None, 1.0
    fs = float(np.abs(x).max()) if full_scale is None else float(full_scale)
    if fs <= 0:
        return x.astype(np.float32), np.zeros_like(x, dtype=np.int64), 1.0
    qmax = 2 ** (bits - 1) - 1
    scale = fs / qmax
    codes = np.clip(np.trunc(np.abs(x) / scale + 0.5) * np.sign(x), -qmax, qmax)
    return (codes * scale).astype(np.float32), codes.astype(np.int64), scale


def quantization_floor_nmse(x: np.ndarray, bits: int) -> float:
    """The NMSE no arm can beat at this word length.  Report it; do not model it."""
    xq, _, _ = quantize_signal(x, bits)
    return nmse(x, xq)


# ------------------------------------------------------------------------- main ---
def _main():
    fr = Frame.load()
    print(f"frame: kind={fr.kind} m={fr.m} n={fr.n} R={fr.R:.3g} P={fr.P} "
          f"c={fr.c} seed={fr.seed}")
    print(f"tightness residual = {fr.tightness_residual():.3e}")
    print(f"s_min = {fr.s_min_packets} of {fr.P} packets "
          f"({fr.s_min_packets * fr.c} of {fr.m} coefficients)")

    rng = np.random.default_rng(20260810)
    x = rng.standard_normal(fr.n).astype(np.float32)
    y = fr.encode(x)

    print(f"\nParseval check: ||x||^2 = {float(x @ x):.9g}, "
          f"(n/m)||y||^2 = {(fr.n / fr.m) * float(y @ y):.9g}")
    print(f"full-synthesis NMSE = {nmse(x, fr.decode_tight(y)):.3e}")

    print(f"\n{'pkts lost':>10} {'survivors':>10} {'kappa(A_S)':>12} {'eta(S)':>10} "
          f"{'NMSE':>12}  regime")
    for lost in range(fr.P):
        alive = np.ones(fr.P, dtype=bool)
        alive[:lost] = False
        seen = fr.packet_survivor_mask(alive)
        x_hat, info = fr.decode(y, seen)
        s = int(seen.sum())
        reg = ("exact" if s > fr.n else
               "exactly determined" if s == fr.n else "min-norm, degrading")
        k = info["kappa"]
        eta = fr.tightness_defect(seen) if s >= fr.n else float("inf")
        print(f"{lost:>10} {s:>10} {k:>12.4g} {eta:>10.4g} "
              f"{nmse(x, x_hat):>12.3e}  {reg}")
    print("\n(Above the threshold NMSE is at float round-off; below it the estimate "
          "degrades smoothly instead of failing -- that is the property being claimed.)")


if __name__ == "__main__":
    _main()
