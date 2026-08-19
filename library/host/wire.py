#!/usr/bin/env python3
"""
wire.py -- the on-the-wire packet format of the frame payload codec.

THE SINGLE SOURCE OF TRUTH FOR THE FORMAT IS c/frame_codec.h.  This module is the
Python mirror; host/tests/test_c_vs_numpy.py compares the two byte for byte, so if you
change one you will find out immediately that you did not change the other.

WHY A PAYLOAD CODEC AND NOT A PROTOCOL CHANGE
---------------------------------------------
Every packet produced here is an ordinary opaque MQTT / MQTT-SN PUBLISH payload.  No
MQTT control packet is added, extended or reinterpreted; no broker plugin is needed; a
stock Mosquitto or a stock MQTT-SN gateway forwards these bytes without knowing what
they are.  That is a deliberate design constraint: it keeps the contribution at the
application layer where it belongs, it makes the scheme adoptable without touching
anyone's infrastructure, and it removes protocol-compliance objections from the review.

HEADER: 20 bytes, fixed, big-endian, self-describing
----------------------------------------------------
    off  size  field         notes
      0   1    magic         0xF3
      1   1    ver|scheme    high nibble = wire version (1), low nibble = fc_scheme_t
      2   1    dtype         0 f32 / 1 i16 / 2 i8
      3   1    map           0 stride / 1 contiguous
      4   1    pkt_idx       0 .. pkt_count-1
      5   1    pkt_count     P
      6   1    n             signal dimension
      7   1    coeff_count   items in THIS packet
      8   2    m             total coefficients this epoch
     10   2    stream_id     sensor / topic instance
     12   4    epoch         epoch counter
     16   4    q_scale       float32; 1.0 when dtype == f32

WHY q_scale IS REPLICATED IN EVERY PACKET HEADER
-------------------------------------------------
It is one number per EPOCH, and it is copied into all P packet headers of that
epoch.  Four bytes are spent P times over to carry a value that never varies
within the epoch, and that is deliberate:

  * A packet must be independently decodable.  The whole premise of the scheme
    is that an arbitrary subset of packets arrives and the receiver works with
    whatever it has.  If the scale travelled in one designated packet, losing
    that packet would render every other surviving packet meaningless -- the
    scheme would have manufactured exactly the single point of failure it exists
    to remove, and it would be the packet loss the method claims to tolerate
    that triggers it.
  * There is no session state to fall back on.  Nothing here negotiates; a
    receiver that joins mid-stream, or a captured trace replayed offline weeks
    later, must decode from the bytes alone.
  * It must be ONE scale for the whole epoch (see quantize_coeffs below): a
    per-packet scale would make surviving coefficients mutually inconsistent and
    the least-squares solve would be solving a different system than the one
    that was encoded.  Replicating the epoch scale is what makes "one scale,
    independently readable" possible at the same time.

Cost: 4 bytes x P per epoch, charged identically to every arm of the experiment,
so it cannot bias the comparison.

The header is IDENTICAL for every arm of the experiment (frame, Reed-Solomon, raw,
repetition, ARQ).  That is not laziness, it is the equal-bytes-on-air constraint of
protocol/test_plan.md 3.4: if the arms had different header sizes, part of any measured
energy difference would be header accounting rather than the mechanism under test.

Twenty bytes is more than a deployment needs -- epoch could be u16, and n/m/map/dtype
could be implied by a session setup message, which would get the header to about 8 B.
It is fixed at 20 here so that every packet is independently decodable with no session
state, which is what makes replaying a captured trace offline possible.  Report the
header size in the paper and note the 8-byte variant as an engineering remark.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from enum import IntEnum

import numpy as np

MAGIC = 0xF3
WIRE_VERSION = 1
HDR_BYTES = 20
_HDR_FMT = ">BBBBBBBBHHIf"
assert struct.calcsize(_HDR_FMT) == HDR_BYTES


class Scheme(IntEnum):
    RAW = 0    # arm D  : plain samples, no protection
    FRAME = 1  # arm B  : tight-frame coefficients
    RS = 2     # arm C  : systematic Reed-Solomon / MDS erasure code
    REP = 3    # arm E2 : packet repetition
    ARQ = 4    # arm A  : plain samples, reliability from MQTT QoS 1/2


class Dtype(IntEnum):
    F32 = 0
    I16 = 1
    I8 = 2

    @property
    def nbytes(self) -> int:
        return {Dtype.F32: 4, Dtype.I16: 2, Dtype.I8: 1}[self]

    @property
    def qmax(self) -> int:
        return {Dtype.F32: 0, Dtype.I16: 32767, Dtype.I8: 127}[self]


class MapMode(IntEnum):
    STRIDE = 0
    CONTIGUOUS = 1


class WireError(ValueError):
    pass


@dataclass
class Header:
    scheme: int = int(Scheme.FRAME)
    dtype: int = int(Dtype.F32)
    map: int = int(MapMode.STRIDE)
    pkt_idx: int = 0
    pkt_count: int = 8
    n: int = 32
    coeff_count: int = 8
    m: int = 64
    stream_id: int = 0
    epoch: int = 0
    q_scale: float = 1.0

    def pack(self) -> bytes:
        return struct.pack(
            _HDR_FMT, MAGIC, (WIRE_VERSION << 4) | (self.scheme & 0x0F),
            self.dtype, self.map, self.pkt_idx, self.pkt_count, self.n,
            self.coeff_count, self.m, self.stream_id, self.epoch,
            float(np.float32(self.q_scale)),
        )

    @staticmethod
    def unpack(buf: bytes) -> "Header":
        if len(buf) < HDR_BYTES:
            raise WireError("packet truncated below the header")
        (magic, vs, dtype, mp, pkt_idx, pkt_count, n, cc, m,
         sid, epoch, qs) = struct.unpack(_HDR_FMT, buf[:HDR_BYTES])
        if magic != MAGIC:
            raise WireError(f"bad magic 0x{magic:02X}: not a frame-codec packet")
        if (vs >> 4) != WIRE_VERSION:
            raise WireError(f"unsupported wire version {vs >> 4}")
        return Header(scheme=vs & 0x0F, dtype=dtype, map=mp, pkt_idx=pkt_idx,
                      pkt_count=pkt_count, n=n, coeff_count=cc, m=m,
                      stream_id=sid, epoch=epoch, q_scale=qs)


# ------------------------------------------------------ coefficient <-> packet ---
# THE STRIDE MAPPING, AND WHY IT IS THE DEFAULT
# ---------------------------------------------
# Packet p carries coefficients p, p+P, p+2P, ...  -- every P-th coefficient --
# rather than a contiguous run.  Both maps are implemented and the choice is
# carried in the header (byte 3), but stride is the default and contiguous
# exists mainly as a control.
#
# The reason is what a lost packet does to the SUB-FRAME that survives.  The
# reconstruction quality is governed by the conditioning of F_S, the frame
# vectors that arrived, and the estimator's error law is driven by the flatness
# of that sub-frame's spectrum.  Under the contiguous map, losing one packet
# deletes a whole consecutive block of the analysis operator: the survivors are
# a structured, correlated chunk, and the spectrum of F_S can be badly
# unbalanced.  Under the stride map, losing one packet deletes an evenly spread
# coset of the coefficient index set (the residue class p mod P), so the
# survivors remain spread across the frame and F_S stays closer to tight.
#
# Consequence for the experiment: a packet erasure is not an arbitrary erasure.
# The estimator validation therefore does NOT stop at uniform coefficient
# erasure -- it re-runs the whole error law under this stride map, enumerated
# exhaustively over all 255 non-empty packet subsets, because that is the
# erasure event that actually happens on a network.  See block 4 of
# code/results/estimator-validation/claim3_parseval_validation.py.
#
# NOTE: this function and fc_packet_indices() in ../c/frame_codec.c must agree
# exactly.  host/tests/test_c_vs_numpy.py compares the resulting packets byte
# for byte, so a divergence is caught rather than silently decoded around.
def coeff_indices_for_packet(m: int, P: int, pkt_idx: int,
                             mode: int = MapMode.STRIDE) -> np.ndarray:
    """Mirror of fc_packet_indices() in c/frame_codec.c.  Keep them identical."""
    if m % P:
        raise WireError(f"m={m} must be divisible by P={P}")
    if not (0 <= pkt_idx < P):
        raise WireError(f"pkt_idx {pkt_idx} out of range for P={P}")
    c = m // P
    if mode == MapMode.STRIDE:
        return np.arange(pkt_idx, m, P, dtype=np.int64)
    return np.arange(pkt_idx * c, (pkt_idx + 1) * c, dtype=np.int64)


def packet_of_coeff(m: int, P: int, mode: int = MapMode.STRIDE) -> np.ndarray:
    """Inverse map: for each coefficient k, which packet carries it."""
    owner = np.empty(m, dtype=np.int64)
    for j in range(P):
        owner[coeff_indices_for_packet(m, P, j, mode)] = j
    return owner


# ------------------------------------------------------------------ quantizer ---
def round_half_away_f32(v: np.ndarray) -> np.ndarray:
    """Round half AWAY from zero, in float32, exactly as c/frame_codec.c does it.

    This is NOT np.rint (which rounds half to EVEN) and it is NOT Python's round().
    The C encoder computes  (int64)(v + 0.5f)  for v >= 0 and the mirror for v < 0, in
    float32.  Reproducing that here is what lets test_c_vs_numpy.py compare quantized
    packets byte for byte instead of "within a code or two".
    """
    v = np.asarray(v, dtype=np.float32)
    out = np.where(v >= 0,
                   np.trunc(v + np.float32(0.5)),
                   -np.trunc(-v + np.float32(0.5)))
    return out.astype(np.int64)


def quantize_coeffs(y: np.ndarray, dtype: int):
    """Mirror of fc_quantize_coeffs(): one uniform mid-tread scale for the WHOLE epoch.

    Returns (codes:int64, q_scale:float32, n_saturated:int).

    One scale per epoch, not per packet: a per-packet scale would make surviving
    coefficients mutually inconsistent and the least-squares solve would be solving a
    different system than the one that was encoded.
    """
    y = np.asarray(y, dtype=np.float32)
    if dtype == Dtype.F32:
        return y.copy(), np.float32(1.0), 0
    qmax = Dtype(dtype).qmax
    peak = np.float32(np.abs(y).max())
    scale = np.float32(peak / np.float32(qmax)) if peak > 0 else np.float32(1.0)
    codes = round_half_away_f32(y * np.float32(1.0 / scale))
    n_sat = int(np.count_nonzero(np.abs(codes) > qmax))
    return np.clip(codes, -qmax, qmax), scale, n_sat


def dequantize_codes(codes: np.ndarray, dtype: int, q_scale: float) -> np.ndarray:
    if dtype == Dtype.F32:
        return np.asarray(codes, dtype=np.float32)
    return (np.asarray(codes, dtype=np.float32) * np.float32(q_scale)).astype(np.float32)


# -------------------------------------------------------------------- packets ---
def build_packet(y: np.ndarray, pkt_idx: int, *, m: int, n: int, P: int,
                 scheme: int = Scheme.FRAME, dtype: int = Dtype.F32,
                 q_scale: float = 1.0, stream_id: int = 0, epoch: int = 0,
                 mode: int = MapMode.STRIDE) -> bytes:
    """Mirror of fc_build_packet().  Returns header + payload as bytes."""
    idx = coeff_indices_for_packet(m, P, pkt_idx, mode)
    vals = np.asarray(y, dtype=np.float32)[idx]
    h = Header(scheme=int(scheme), dtype=int(dtype), map=int(mode), pkt_idx=pkt_idx,
               pkt_count=P, n=n, coeff_count=len(idx), m=m, stream_id=stream_id,
               epoch=epoch, q_scale=q_scale)
    if dtype == Dtype.F32:
        payload = vals.astype(">f4").tobytes()
    else:
        qmax = Dtype(dtype).qmax
        q = np.clip(round_half_away_f32(vals * np.float32(1.0 / np.float32(q_scale))),
                    -qmax, qmax)
        payload = q.astype(">i2" if dtype == Dtype.I16 else ">i1").tobytes()
    return h.pack() + payload


def parse_packet(pkt: bytes):
    """Returns (Header, coefficient_indices, dequantized_values)."""
    h = Header.unpack(pkt)
    w = Dtype(h.dtype).nbytes
    need = HDR_BYTES + h.coeff_count * w
    if len(pkt) < need:
        raise WireError(f"packet truncated: {len(pkt)} B, header claims {need} B")
    body = pkt[HDR_BYTES:need]
    if h.dtype == Dtype.F32:
        vals = np.frombuffer(body, dtype=">f4").astype(np.float32)
    elif h.dtype == Dtype.I16:
        vals = np.frombuffer(body, dtype=">i2").astype(np.float32) * np.float32(h.q_scale)
    else:
        vals = np.frombuffer(body, dtype=">i1").astype(np.float32) * np.float32(h.q_scale)
    idx = coeff_indices_for_packet(h.m, h.pkt_count, h.pkt_idx, h.map)
    if len(idx) != h.coeff_count:
        raise WireError("coeff_count disagrees with the packet map")
    return h, idx, vals


def packet_bytes(m: int, P: int, dtype: int) -> int:
    """Exact on-application-wire size of one packet.  Used by the energy model."""
    return HDR_BYTES + (m // P) * Dtype(dtype).nbytes


if __name__ == "__main__":
    # tiny smoke test so `python3 wire.py` is meaningful
    m, n, P = 64, 32, 8
    y = np.arange(m, dtype=np.float32) / m - 0.5
    codes, qs, nsat = quantize_coeffs(y, Dtype.I16)
    got = np.zeros(m, np.float32)
    seen = np.zeros(m, bool)
    for j in range(P):
        h, idx, vals = parse_packet(
            build_packet(y, j, m=m, n=n, P=P, dtype=Dtype.I16, q_scale=qs, epoch=5))
        got[idx] = vals
        seen[idx] = True
    err = float(np.abs(got - y).max())
    print(f"wire.py smoke test: all {seen.sum()}/{m} coefficients recovered, "
          f"max i16 error {err:.3e}, packet = {packet_bytes(m, P, Dtype.I16)} B, "
          f"header = {HDR_BYTES} B")
    assert seen.all() and err < 2e-5
