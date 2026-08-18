#!/usr/bin/env python3
"""
energy_model.py -- parametric energy model and the PREDICTED crossover curve.

PURPOSE.  This gives the author a Figure-1 prototype today, before any hardware is
wired, and -- more usefully -- a FALSIFIABLE PREDICTION.  Every number it emits is a
consequence of the constants at the top of the HardwareModel dataclass.  When the PPK2
measurements arrive, replace the constants, re-run, and the paper reports how far the
prediction was from the measurement.  A model that merely fits the data afterwards is
worth nothing; this one is written down first.

EVERY HARDWARE CONSTANT BELOW IS MARKED [?] AND IS A PLACEHOLDER.
Nothing here is a reported measurement.  The values are order-of-magnitude figures of
the right shape for the class of radio, chosen so the curves are legible.  Do not put a
single one of them in the paper without replacing it with a datasheet value or a PPK2
measurement, and do not let a reader mistake the output of this file for data.

THE METRIC IS EQUAL-FIDELITY (protocol/test_plan.md 3.1--3.2)
------------------------------------------------------------
Arms A and C deliver the vector exactly or not at all; arm B delivers an approximation.
Energy per packet or per byte across them is a category error.  The only well-posed
comparison holds the DELIVERED PRODUCT constant:

    J(tau) = ( sum over epochs of E_act ) / ( number of epochs with NMSE <= tau )

Energy of failed epochs stays in the numerator; only successes count in the denominator.
tau is swept over three decades so no single arbitrary choice carries the conclusion.

HOW DELIVERY PROBABILITY IS COMPUTED -- EXACTLY, NOT BY MONTE CARLO
-------------------------------------------------------------------
With P = 8 packets there are only 2^8 = 256 survivor patterns.  This module enumerates
ALL of them, computes each pattern's probability under the loss model and each arm's
NMSE for that pattern, and sums.  No sampling noise, no seed dependence, and the
threshold behaviour (RS's cliff, the frame's smooth decay) appears exactly rather than
approximately.

For the frame arm the per-pattern NMSE is the analytic MSE of the least-squares estimate,
which is the identity checked numerically in math/verify_foundation.py (C2, C5):

    s >= n :  E||x - x_hat||^2 = sigma_q^2 * tr( (A_S^T A_S)^-1 )
    s <  n :  E||x - x_hat||^2 = ((n-s)/n) * E||x||^2  +  sigma_q^2 * tr( (A_S A_S^T)^-1 )
                                 \__ min-norm truncation __/   \__ noise on the s dims __/

so the frame arm's degradation past its threshold is *derived*, not asserted.

Run:
    python3 energy_model.py                    # figure + CSV into ./out/
    python3 energy_model.py --profile wifi_esp8266
    python3 energy_model.py --tau 1e-4 --no-plot
"""

from __future__ import annotations

import argparse
import itertools
import json
import os
from dataclasses import dataclass, field, asdict

import numpy as np

from framecodec import Frame
from wire import Dtype, HDR_BYTES

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "out")


# ============================================================ hardware model ====
@dataclass
class HardwareModel:
    """Editable hardware constants.  EVERY VALUE IS [?] -- see the module docstring.

    Replace with datasheet values (cite the datasheet revision and the exact table) or
    with PPK2 measurements (cite the run manifest), then re-run.  The three [?] classes
    are marked in the comments: DATASHEET, MEASURE, DERIVED.
    """
    name: str = "generic_2g4_placeholder"

    # ---- supply and currents -------------------------------------------- [?] ----
    v_dd: float = 3.3            # V     DATASHEET
    i_tx: float = 33e-3          # A     DATASHEET  radio transmitting
    i_rx: float = 22e-3          # A     DATASHEET  radio receiving / listening
    i_cpu: float = 12e-3         # A     MEASURE    MCU active, radio off
    i_idle: float = 2e-3         # A     MEASURE    MCU idle, radio off
    i_sleep: float = 5e-6        # A     DATASHEET  deep sleep

    # ---- radio timing ---------------------------------------------------- [?] ----
    r_bit: float = 250e3         # bit/s DATASHEET  PHY rate
    t_radio_wake: float = 1.5e-3 # s     DATASHEET  oscillator + PLL settle, radio drawing i_rx
    t_turnaround: float = 0.2e-3 # s     DATASHEET  TX -> RX switch

    # ---- lower-layer header bytes below the codec payload ---------------- [?] ----
    # IPv4 20 + UDP 8 + MQTT-SN PUBLISH header.  The MQTT-SN header size MUST be
    # confirmed against the v1.2 spec AND a packet capture (test_plan.md 1.3); it is
    # NOT taken from memory here, which is why the default is a round number.
    net_overhead_bytes: int = 35  # B    MEASURE (sniffer)

    # ---- ARQ (arm A) ------------------------------------------------------ [?] ----
    t_ack_timeout: float = 60e-3  # s    SETTING  radio ON for the whole window
    t_ack_rtt: float = 4e-3       # s    MEASURE  listen time when the ACK does arrive
    max_retries: int = 3          # -    SETTING  up to 1 + max_retries transmissions

    # ---- MCU ------------------------------------------------------------- [?] ----
    f_cpu: float = 72e6           # Hz   SETTING  common clock across platforms
    cycles_per_float_mac: float = 3.0   # MEASURE  M4F with FPU, incl. loads
    cycles_per_int_mac: float = 4.0     # MEASURE  M3 SMLAL path, incl. loads
    cycles_per_gf_op: float = 6.0       # MEASURE  GF(256) table lookup + XOR + loads
    has_fpu: bool = True

    # ---- sensing (common to every arm; cancels in comparisons) ----------- [?] ----
    e_sense: float = 0.0          # J    MEASURE

    # ---- signal statistics ------------------------------------------------ [?] ----
    sigma_x: float = 1.0          # signal RMS per sample, arbitrary units
    quant_bits: int = 16          # word length on the wire for every arm
    zoh_error_factor: float = 1.0 # MEASURE.  NMSE contributed per zero-order-held
                                  # sample, relative to sigma_x^2.  1.0 = a missing
                                  # sample is as wrong as a random one (white signal);
                                  # a smooth signal gives much less.  MEASURE THIS on
                                  # the real corpus -- it is what decides how good arms
                                  # D and C-partial look, and assuming 1.0 flatters the
                                  # frame arm.

    @property
    def p_tx(self) -> float: return self.v_dd * self.i_tx

    @property
    def p_rx(self) -> float: return self.v_dd * self.i_rx

    @property
    def p_cpu(self) -> float: return self.v_dd * self.i_cpu

    def t_air(self, payload_bytes: int) -> float:
        """Time on air for one packet carrying payload_bytes of codec payload."""
        return 8.0 * (self.net_overhead_bytes + payload_bytes) / self.r_bit

    def e_tx_packet(self, payload_bytes: int) -> float:
        return self.p_tx * self.t_air(payload_bytes)

    @property
    def e_radio_wake(self) -> float:
        return self.p_rx * self.t_radio_wake

    def e_cpu(self, cycles: float) -> float:
        return self.p_cpu * cycles / self.f_cpu


PROFILES = {
    # 802.15.4-class node.  All values [?].
    "lowpower_802154": HardwareModel(name="lowpower_802154"),
    # WiFi node (ESP8266 class).  All values [?]: WiFi TX current is roughly an order of
    # magnitude higher and the PHY rate is much faster, which moves the crossover a lot.
    # This profile exists to show the model is sensitive to the radio, not to claim a
    # number for the ESP8266.
    "wifi_esp8266": HardwareModel(
        name="wifi_esp8266_PLACEHOLDER",
        i_tx=140e-3, i_rx=56e-3, i_cpu=20e-3, i_idle=15e-3, i_sleep=20e-6,
        r_bit=1e6, t_radio_wake=2.0e-3, net_overhead_bytes=60,
        t_ack_timeout=100e-3, t_ack_rtt=6e-3, f_cpu=80e6,
    ),
    # FPU-less contrast: same radio, Cortex-M3 arithmetic costs.
    "lowpower_802154_m3": HardwareModel(
        name="lowpower_802154_m3", has_fpu=False,
        cycles_per_float_mac=40.0,   # soft-float MAC [?] MEASURE -- this is the number
                                     # that decides Claim 2 and it must be measured, not
                                     # guessed; 40 is a placeholder of the right order.
        cycles_per_int_mac=4.0,
    ),
}


# ================================================================ arm configs ===
@dataclass
class ArmConfig:
    """Packetization of one arm.  P is held at 8 for every arm (test_plan.md 1.4)."""
    n: int = 32
    P: int = 8
    frame_m: int = 64            # arm B coefficients
    rs_k: int = 4                # arm C systematic packets out of P
    dtype: int = int(Dtype.I16)
    rep_factor: int = 2          # arm E2

    # HOW MANY PACKETS ARM A SENDS PER EPOCH.  This is a fairness decision, not a
    # detail, and it must be argued in the paper.
    #
    #   arq_fragments = 1  (DEFAULT)  ARQ ships the whole n-vector in ONE PUBLISH and
    #       waits for ONE PUBACK.  This is the configuration MOST FAVOURABLE TO ARM A:
    #       fewest ACK windows, fewest headers, least on-air time.  It is also what a
    #       real deployment would do, because ARQ has no reason to fragment -- only the
    #       erasure-coded arms need P packets, to make the erasure granularity fine.
    #   arq_fragments = P             ARQ fragments like everybody else.  This is what
    #       protocol/test_plan.md 1.4 pre-registers ("P = 8 for all arms, so on-air
    #       packet COUNT is constant"), and it costs arm A P ACK windows.
    #
    # Default to 1.  Beating a strawman is worse than losing honestly: if the frame arm
    # cannot beat a single-packet, single-ACK ARQ, the paper needs to say so.  Report
    # both variants (energy_model.py prints both).
    arq_fragments: int = 1

    @property
    def bytes_per_item(self) -> int: return Dtype(self.dtype).nbytes

    # ---- payload bytes per packet, per arm --------------------------------------
    def payload_B(self) -> int:                    # frame
        return (self.frame_m // self.P) * self.bytes_per_item

    def payload_C(self) -> int:                    # RS: k data packets carry n samples
        return int(np.ceil(self.n / self.rs_k)) * self.bytes_per_item

    def payload_D(self) -> int:                    # raw, spread over P packets
        return int(np.ceil(self.n / self.P)) * self.bytes_per_item

    def payload_A(self) -> int:                    # ARQ
        return int(np.ceil(self.n / self.arq_fragments)) * self.bytes_per_item

    def payload_E2(self) -> int:                   # repetition: P/R distinct payloads
        base = max(self.P // self.rep_factor, 1)
        return int(np.ceil(self.n / base)) * self.bytes_per_item

    def onair_bytes(self, hw: HardwareModel, payload: int, n_packets: int) -> int:
        return n_packets * (hw.net_overhead_bytes + HDR_BYTES + payload)


# ===================================================== per-pattern fidelity =====
def frame_nmse_table(fr: Frame, sigma_x: float, sigma_q: float) -> dict[int, float]:
    """NMSE of the frame arm for every one of the 2^P packet-survivor patterns.

    Key = bitmask of SURVIVING packets.  Analytic, from the least-squares MSE identity;
    see the module docstring.  Computed once and reused across every loss rate, which is
    what makes the exhaustive enumeration cheap.
    """
    out: dict[int, float] = {}
    n = fr.n
    denom = n * sigma_x ** 2
    for mask in range(1 << fr.P):
        alive = np.array([(mask >> j) & 1 for j in range(fr.P)], dtype=bool)
        seen = fr.packet_survivor_mask(alive)
        s = int(seen.sum())
        if s == 0:
            out[mask] = 1.0
            continue
        A_S = fr.A[seen].astype(np.float64)
        if s >= n:
            G = A_S.T @ A_S
            try:
                tr = float(np.trace(np.linalg.inv(G)))
            except np.linalg.LinAlgError:
                out[mask] = 1.0
                continue
            mse = sigma_q ** 2 * tr
        else:
            H = A_S @ A_S.T
            try:
                tr = float(np.trace(np.linalg.inv(H)))
            except np.linalg.LinAlgError:
                out[mask] = 1.0
                continue
            mse = ((n - s) / n) * denom + sigma_q ** 2 * tr
        out[mask] = mse / denom
    return out


def rs_nmse(mask: int, P: int, k: int, n: int, floor: float, zoh: float,
            partial: bool) -> float:
    """NMSE of the RS arm for a survivor bitmask.

    C-hard: the quantization floor if at least k packets survive, else 'undelivered',
    reported here as NMSE = inf so that no tau can ever count it as delivered.
    C-partial: exact on surviving SYSTEMATIC packets, zero-order hold elsewhere.
    """
    n_alive = bin(mask).count("1")
    if n_alive >= k:
        return floor
    if not partial:
        return float("inf")
    per_pkt = int(np.ceil(n / k))
    n_exact = 0
    for j in range(k):
        if (mask >> j) & 1:
            n_exact += per_pkt
    n_exact = min(n_exact, n)
    return floor + zoh * (n - n_exact) / n


def raw_nmse(mask: int, P: int, n: int, floor: float, zoh: float) -> float:
    """Arm D: samples in surviving packets exact, missing samples zero-order-held."""
    per_pkt = int(np.ceil(n / P))
    n_exact = min(sum(per_pkt for j in range(P) if (mask >> j) & 1), n)
    return floor + zoh * (n - n_exact) / n


def rep_nmse(mask: int, P: int, n: int, R: int, floor: float, zoh: float) -> float:
    """Arm E2: P packets = R copies of P/R distinct payloads; a sample survives if any
    copy of its packet arrived."""
    base = P // R
    got = np.zeros(base, dtype=bool)
    for j in range(P):
        if (mask >> j) & 1:
            got[j % base] = True
    per_pkt = int(np.ceil(n / base))
    n_exact = min(int(got.sum()) * per_pkt, n)
    return floor + zoh * (n - n_exact) / n


# ============================================================ pattern weights ===
def pattern_probs(P: int, p_loss: float) -> np.ndarray:
    """P(survivor bitmask) for i.i.d. Bernoulli loss.  Length 2^P, sums to 1."""
    w = np.empty(1 << P)
    for mask in range(1 << P):
        alive = bin(mask).count("1")
        w[mask] = ((1.0 - p_loss) ** alive) * (p_loss ** (P - alive))
    return w


def pattern_probs_gilbert(P: int, p_loss: float, mean_burst: float,
                          n_mc: int = 200000, seed: int = 20260810) -> np.ndarray:
    """Same thing for a Gilbert channel.  No closed form per pattern, so this one IS
    Monte Carlo; the sample count is large enough that the resulting J curve is smooth,
    and the seed is fixed so the figure is reproducible."""
    from drop_schedule import make_schedule
    n_ep = max(n_mc // P, 1000)
    sch = make_schedule(n_ep, p_loss, P=P, model="gilbert",
                        mean_burst=mean_burst, seed=seed)
    w = np.zeros(1 << P)
    for e in range(sch.n_epochs):
        mask = 0
        for j in range(P):
            if sch.S_up[e, j] == 0:
                mask |= (1 << j)
        w[mask] += 1.0
    return w / w.sum()


# ================================================================ arm energies ==
def energy_fire_and_forget(hw: HardwareModel, payload_bytes: int, n_packets: int,
                           encode_cycles: float) -> dict:
    """Arms B, C, D, E2: one burst, radio off immediately, energy INDEPENDENT of loss.

    That independence is the 'energy separability' claim of test_plan.md 2.3 and it must
    be VERIFIED on the bench (measure arm B at 0 % and 50 % loss; if the CIs differ by
    more than 2 % the claim is false and something in the stack is loss-coupled).  The
    model assumes it; the experiment tests it.
    """
    e_enc = hw.e_cpu(encode_cycles)
    e_tx = n_packets * hw.e_tx_packet(payload_bytes)
    total = hw.e_sense + e_enc + hw.e_radio_wake + e_tx
    return {"e_sense": hw.e_sense, "e_encode": e_enc, "e_wake": hw.e_radio_wake,
            "e_tx": e_tx, "e_rx": 0.0, "e_total": total,
            "t_radio_on": hw.t_radio_wake + n_packets * hw.t_air(payload_bytes)}


def energy_arq(hw: HardwareModel, payload_bytes: int, n_packets: int,
               p_up: float, p_dn: float) -> dict:
    """Arm A2: MQTT-SN QoS 1, per-packet ACK with a fixed timeout and bounded retries.

    Per packet, per attempt the node transmits and then LISTENS.  If the PUBACK arrives
    (needs the uplink AND the downlink to survive) it listens for t_ack_rtt; otherwise it
    holds the receiver on for the full t_ack_timeout and retries.  The receiver-on time,
    not the extra bytes, is what makes retransmission expensive -- that is the paper's
    central energy claim and it is why t_ack_timeout appears linearly below.

    Exact expectation over the geometric attempt count, no simulation.
    """
    q = (1.0 - p_up) * (1.0 - p_dn)          # P(attempt succeeds end to end)
    A = 1 + hw.max_retries                    # attempts allowed
    e_tx1 = hw.e_tx_packet(payload_bytes)
    e_to = hw.p_rx * hw.t_ack_timeout
    e_rtt = hw.p_rx * hw.t_ack_rtt
    t_tx1 = hw.t_air(payload_bytes)

    e_pkt = 0.0
    t_pkt = 0.0
    for a in range(1, A + 1):                 # success on attempt a
        pr = q * (1.0 - q) ** (a - 1)
        e_pkt += pr * (a * e_tx1 + (a - 1) * e_to + e_rtt
                       + a * hw.p_rx * hw.t_turnaround)
        t_pkt += pr * (a * t_tx1 + (a - 1) * hw.t_ack_timeout + hw.t_ack_rtt)
    pr_fail = (1.0 - q) ** A                  # never acknowledged
    e_pkt += pr_fail * (A * e_tx1 + A * e_to + A * hw.p_rx * hw.t_turnaround)
    t_pkt += pr_fail * (A * t_tx1 + A * hw.t_ack_timeout)

    p_pkt_ok = 1.0 - pr_fail
    total = hw.e_sense + hw.e_radio_wake + n_packets * e_pkt
    return {"e_sense": hw.e_sense, "e_encode": 0.0, "e_wake": hw.e_radio_wake,
            "e_tx": n_packets * e_tx1, "e_rx": total - hw.e_sense - hw.e_radio_wake
                                               - n_packets * e_tx1,
            "e_total": total,
            "t_radio_on": hw.t_radio_wake + n_packets * t_pkt,
            "p_epoch_delivered": p_pkt_ok ** n_packets,
            "p_packet_delivered": p_pkt_ok}


# ==================================================================== the model =
class CrossoverModel:
    def __init__(self, hw: HardwareModel, cfg: ArmConfig, frame: Frame | None = None):
        self.hw = hw
        self.cfg = cfg
        self.fr = frame if frame is not None else Frame.load()
        if self.fr.n != cfg.n or self.fr.m != cfg.frame_m or self.fr.P != cfg.P:
            raise ValueError(
                f"frame table is m={self.fr.m} n={self.fr.n} P={self.fr.P} but the arm "
                f"config asks for m={cfg.frame_m} n={cfg.n} P={cfg.P}.  Regenerate with "
                f"  python3 ../c/frame_table_gen.py --n {cfg.n} --m {cfg.frame_m} "
                f"--P {cfg.P}")

        # Quantization floor shared by every arm (test_plan.md 3.3).  Uniform mid-tread
        # over +-4 sigma: step = 8 sigma / 2^b, MSE = step^2/12.
        b = hw.quant_bits
        step = 8.0 * hw.sigma_x / (2 ** b)
        self.sigma_q = step / np.sqrt(12.0)
        self.floor = (self.sigma_q ** 2) / (hw.sigma_x ** 2)

        self.frame_nmse = frame_nmse_table(self.fr, hw.sigma_x, self.sigma_q)

        # encode costs
        self.cyc_frame = (cfg.n * cfg.frame_m
                          * (hw.cycles_per_float_mac if hw.has_fpu
                             else hw.cycles_per_int_mac))
        parity_bytes = (cfg.P - cfg.rs_k) * cfg.payload_C()
        self.cyc_rs = parity_bytes * cfg.rs_k * hw.cycles_per_gf_op
        self.cyc_raw = 0.0

    # -------------------------------------------------------------- energies ---
    def energies(self, p_loss: float) -> dict:
        hw, cfg = self.hw, self.cfg
        e = {
            "B": energy_fire_and_forget(hw, cfg.payload_B(), cfg.P, self.cyc_frame),
            "C": energy_fire_and_forget(hw, cfg.payload_C(), cfg.P, self.cyc_rs),
            "D": energy_fire_and_forget(hw, cfg.payload_D(), cfg.P, self.cyc_raw),
            "E2": energy_fire_and_forget(hw, cfg.payload_E2(), cfg.P, self.cyc_raw),
            "A2": energy_arq(hw, cfg.payload_A(), cfg.arq_fragments, p_loss, p_loss),
        }
        e["C_partial"] = e["C"]
        return e

    # ------------------------------------------------------------- fidelities --
    def delivery_probs(self, p_loss: float, tau: float, weights=None) -> dict:
        cfg = self.cfg
        w = pattern_probs(cfg.P, p_loss) if weights is None else weights
        acc = {k: 0.0 for k in ("B", "C", "C_partial", "D", "E2")}
        for mask in range(1 << cfg.P):
            pw = w[mask]
            if pw <= 0.0:
                continue
            if self.frame_nmse[mask] <= tau:
                acc["B"] += pw
            if rs_nmse(mask, cfg.P, cfg.rs_k, cfg.n, self.floor,
                       self.hw.zoh_error_factor, False) <= tau:
                acc["C"] += pw
            if rs_nmse(mask, cfg.P, cfg.rs_k, cfg.n, self.floor,
                       self.hw.zoh_error_factor, True) <= tau:
                acc["C_partial"] += pw
            if raw_nmse(mask, cfg.P, cfg.n, self.floor,
                        self.hw.zoh_error_factor) <= tau:
                acc["D"] += pw
            if rep_nmse(mask, cfg.P, cfg.n, cfg.rep_factor, self.floor,
                        self.hw.zoh_error_factor) <= tau:
                acc["E2"] += pw
        return acc

    # ------------------------------------------------------- the primary metric -
    def joules_per_delivered(self, p_loss: float, tau: float, weights=None) -> dict:
        E = self.energies(p_loss)
        D = self.delivery_probs(p_loss, tau, weights)
        D["A2"] = E["A2"]["p_epoch_delivered"] if self.floor <= tau else 0.0
        out = {}
        for arm in ("A2", "B", "C", "C_partial", "D", "E2"):
            p = D[arm]
            out[arm] = (E[arm]["e_total"] / p) if p > 0 else float("inf")
        out["_delivery"] = D
        out["_energy"] = {k: v["e_total"] for k, v in E.items()}
        return out

    # --------------------------------------------------------------- sweeping --
    def sweep(self, p_grid, tau: float, model: str = "bernoulli",
              mean_burst: float = 5.0):
        rows = []
        for p in p_grid:
            w = (None if model == "bernoulli" or p <= 0
                 else pattern_probs_gilbert(self.cfg.P, p, mean_burst))
            j = self.joules_per_delivered(p, tau, w)
            rows.append({"p_loss": p, **{k: j[k] for k in
                                         ("A2", "B", "C", "C_partial", "D", "E2")},
                         **{f"deliv_{k}": v for k, v in j["_delivery"].items()},
                         **{f"E_{k}": v for k, v in j["_energy"].items()}})
        return rows

    def crossover(self, tau: float, arm_a: str = "A2", arm_b: str = "B",
                  lo: float = 0.0, hi: float = 0.6, n: int = 601):
        """First loss rate at which arm_b becomes cheaper than arm_a, or None.

        Reported as an interval, because the curves can cross more than once: the ARQ arm
        is cheaper at low loss (no redundancy overhead) and can become cheaper AGAIN at
        very high loss if the redundant arm's own delivery probability collapses.  That
        two-crossing band is check C9 in math/verify_foundation.py; do not report a
        single p* without checking whether a second crossing exists.
        """
        grid = np.linspace(lo, hi, n)
        sign = []
        for p in grid:
            j = self.joules_per_delivered(p, tau)
            a, b = j[arm_a], j[arm_b]
            if not np.isfinite(a) and not np.isfinite(b):
                sign.append(0)
            elif not np.isfinite(a):
                sign.append(1)
            elif not np.isfinite(b):
                sign.append(-1)
            else:
                sign.append(1 if b < a else -1)
        xs = []
        for i in range(1, len(grid)):
            if sign[i] != 0 and sign[i - 1] != 0 and sign[i] != sign[i - 1]:
                xs.append(float(0.5 * (grid[i] + grid[i - 1])))
        return xs


# ====================================================================== output ==
def write_csv(rows, path):
    import csv
    if not rows:
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    keys = list(rows[0].keys())
    with open(path, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=keys)
        w.writeheader()
        w.writerows(rows)


def make_figure(model: CrossoverModel, taus, p_grid, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    cols = {"A2": "#000000", "B": "#1f77b4", "C": "#d62728",
            "C_partial": "#ff9896", "D": "#7f7f7f", "E2": "#2ca02c"}
    lbl = {"A2": "A2  MQTT-SN QoS1 (ACK + retry)",
           "B": "B   QoS0 + tight frame",
           "C": "C   QoS0 + Reed-Solomon (hard)",
           "C_partial": "C   RS, partial/systematic + ZOH",
           "D": "D   QoS0, no protection",
           "E2": "E2  QoS0 + packet repetition"}

    fig, axes = plt.subplots(2, 2, figsize=(13.5, 9.5))

    # --- panel 1..2: J per delivered signal vs loss, at two taus ------------------
    for ax, tau in zip(axes.flat[:2], taus[:2]):
        rows = model.sweep(p_grid, tau)
        for arm in ("A2", "B", "C", "C_partial", "D", "E2"):
            yv = np.array([r[arm] for r in rows], float)
            ax.plot([r["p_loss"] * 100 for r in rows], yv * 1e6,
                    label=lbl[arm], color=cols[arm],
                    ls="--" if arm == "C_partial" else "-", lw=1.9)
        for xc in model.crossover(tau):
            ax.axvline(xc * 100, color="0.6", ls=":", lw=1)
            ax.annotate(f"p* = {xc*100:.1f}%", (xc * 100, ax.get_ylim()[1]),
                        rotation=90, va="top", ha="right", fontsize=8, color="0.35")
        ax.set_yscale("log")
        ax.set_xlabel("injected uplink packet loss (%)")
        ax.set_ylabel(r"predicted $\mu$J per signal delivered at NMSE $\leq \tau$")
        ax.set_title(rf"$\tau$ = {tau:g}   ({model.hw.name})")
        ax.grid(alpha=0.3, which="both")
        ax.legend(fontsize=7.5, loc="upper left")

    # --- panel 3: how the A2/B energy ratio depends on the ACK-listen window -----
    # Plotting the RATIO rather than the crossover location, because the crossover may
    # not exist at all for a given constant set -- and when it does not, a panel full of
    # NaNs hides the result instead of reporting it.  The horizontal line at 1 is the
    # crossover: above it the frame arm is cheaper, below it ARQ is.
    ax = axes.flat[2]
    base_to = model.hw.t_ack_timeout
    tos = np.array([5, 10, 20, 50, 100, 200, 500, 1000]) * 1e-3
    tau0 = taus[min(1, len(taus) - 1)]
    for p_show, mk in [(0.05, "o-"), (0.20, "s-"), (0.40, "^-")]:
        ys = []
        for t in tos:
            model.hw.t_ack_timeout = float(t)
            j = model.joules_per_delivered(p_show, tau0)
            ys.append(j["A2"] / j["B"] if np.isfinite(j["B"]) and j["B"] > 0 else np.nan)
        ax.plot(tos * 1e3, ys, mk, lw=1.8, label=f"loss = {p_show*100:.0f} %")
    model.hw.t_ack_timeout = base_to
    ax.axhline(1.0, color="0.4", ls="--", lw=1)
    ax.annotate("frame arm cheaper above this line", (5.5, 1.06), fontsize=8, color="0.35")
    ax.set_xscale("log"); ax.set_yscale("log")
    ax.set_xlabel("ARQ ACK timeout (ms) -- the receiver is powered for this window")
    ax.set_ylabel(rf"$J_{{A2}} / J_B$ at $\tau$ = {tau0:g}")
    ax.set_title("The mechanism: cost scales with receiver-on time, not with bytes")
    ax.grid(alpha=0.3, which="both")
    ax.legend(fontsize=8)

    # --- panel 4: energy phase decomposition at one loss level -------------------
    ax = axes.flat[3]
    p_show = 0.20
    E = model.energies(p_show)
    arms = ["A2", "B", "C", "D"]
    phases = ["e_encode", "e_wake", "e_tx", "e_rx"]
    pcol = {"e_encode": "#9467bd", "e_wake": "#8c564b",
            "e_tx": "#1f77b4", "e_rx": "#d62728"}
    bottom = np.zeros(len(arms))
    for ph in phases:
        vals = np.array([E[a].get(ph, 0.0) for a in arms]) * 1e6
        ax.bar(arms, vals, bottom=bottom, label=ph.replace("e_", ""), color=pcol[ph])
        bottom += vals
    ax.set_ylabel(r"predicted $\mu$J per epoch (active burst)")
    ax.set_title(f"Where the energy goes at {p_show*100:.0f} % loss\n"
                 "(arm A2's bar is dominated by the ACK-listen window)")
    ax.grid(alpha=0.3, axis="y")
    ax.legend(fontsize=8)

    fig.suptitle("PREDICTED energy crossover -- ALL HARDWARE CONSTANTS ARE PLACEHOLDERS [?].\n"
                 "This is a pre-registered prediction to be confirmed or refuted by PPK2 "
                 "measurement, not data.", fontsize=10.5)
    fig.tight_layout(rect=(0, 0, 1, 0.94))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fig.savefig(path, dpi=150)
    plt.close(fig)
    return path


# ======================================================================== main ==
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--profile", default="lowpower_802154", choices=list(PROFILES))
    ap.add_argument("--tau", type=float, nargs="*", default=[1e-2, 1e-3, 1e-4])
    ap.add_argument("--rs-k", type=int, default=4)
    ap.add_argument("--quant-bits", type=int, default=16)
    ap.add_argument("--ack-timeout-ms", type=float, default=None)
    ap.add_argument("--zoh-error", type=float, default=None)
    ap.add_argument("--arq-fragments", type=int, default=1,
                    help="packets per epoch for arm A: 1 = ARQ-favourable (default), "
                         "P = the constant-packet-count rule of test_plan 1.4")
    ap.add_argument("--no-plot", action="store_true")
    ap.add_argument("--out-dir", default=OUT)
    a = ap.parse_args(argv)

    hw = PROFILES[a.profile]
    hw.quant_bits = a.quant_bits
    if a.ack_timeout_ms is not None:
        hw.t_ack_timeout = a.ack_timeout_ms * 1e-3
    if a.zoh_error is not None:
        hw.zoh_error_factor = a.zoh_error

    fr = Frame.load()
    cfg = ArmConfig(n=fr.n, P=fr.P, frame_m=fr.m, rs_k=a.rs_k,
                    dtype=int(Dtype.I16 if a.quant_bits == 16 else Dtype.I8),
                    arq_fragments=a.arq_fragments)
    model = CrossoverModel(hw, cfg, fr)

    print("=" * 78)
    print(f"PREDICTED CROSSOVER  profile={hw.name}   [ALL CONSTANTS ARE PLACEHOLDERS]")
    print("=" * 78)
    print(f"  frame  : kind={fr.kind} m={fr.m} n={fr.n} R={fr.R:.3g} P={fr.P}")
    print(f"  arm B  : {cfg.payload_B():3d} B payload/packet x {cfg.P} packets"
          f"  -> {cfg.onair_bytes(hw, cfg.payload_B(), cfg.P):5d} B on air")
    print(f"  arm C  : {cfg.payload_C():3d} B payload/packet x {cfg.P} packets,"
          f" (P,k) = ({cfg.P},{cfg.rs_k}), rate {cfg.rs_k/cfg.P:.3g}"
          f"  -> {cfg.onair_bytes(hw, cfg.payload_C(), cfg.P):5d} B on air")
    print(f"  arm D  : {cfg.payload_D():3d} B payload/packet x {cfg.P} packets"
          f"  -> {cfg.onair_bytes(hw, cfg.payload_D(), cfg.P):5d} B on air")
    print(f"  arm A2 : {cfg.payload_A():3d} B payload/packet x {cfg.arq_fragments}"
          f" packet(s) + ACK window(s)"
          f"  -> {cfg.onair_bytes(hw, cfg.payload_A(), cfg.arq_fragments):5d} B on air"
          + ("   [ARQ-FAVOURABLE: one PUBLISH, one PUBACK]" if cfg.arq_fragments == 1
             else "   [fragmented per test_plan 1.4]"))
    bB = cfg.onair_bytes(hw, cfg.payload_B(), cfg.P)
    bC = cfg.onair_bytes(hw, cfg.payload_C(), cfg.P)
    print(f"  equal-bytes-on-air check (test_plan 3.4): |B - C| / B = "
          f"{abs(bB - bC) / bB:.1%}"
          f"{'   OK (<=2%)' if abs(bB-bC)/bB <= 0.02 else '   *** MISMATCH: retune m or k ***'}")
    print(f"  encode : frame {model.cyc_frame:,.0f} cycles"
          f" ({'float' if hw.has_fpu else 'int'} MACs, m*n = {cfg.n*cfg.frame_m}),"
          f"  RS {model.cyc_rs:,.0f} cycles (GF ops)")
    print(f"  quantization floor at {hw.quant_bits} bits: NMSE = {model.floor:.3e}"
          f"   -> tau below this is INFEASIBLE for every arm")

    p_grid = np.linspace(0, 0.6, 61)
    os.makedirs(a.out_dir, exist_ok=True)

    for tau in a.tau:
        if model.floor > tau:
            print(f"\n  tau = {tau:g}: INFEASIBLE at {hw.quant_bits} bits "
                  f"(floor {model.floor:.2e} > tau).  Skipping -- report it as "
                  f"infeasible, not as infinite J.")
            continue
        rows = model.sweep(p_grid, tau)
        csv_path = os.path.join(a.out_dir, f"energy_model_tau{tau:g}.csv")
        write_csv(rows, csv_path)
        xs = model.crossover(tau)
        print(f"\n  tau = {tau:g}   -> {csv_path}")
        print(f"    crossover(s) A2 vs B : "
              f"{', '.join(f'{x*100:.1f}%' for x in xs) if xs else 'none in 0-60%'}")
        print(f"    crossover(s) C  vs B : "
              f"{', '.join(f'{x*100:.1f}%' for x in model.crossover(tau, 'C', 'B')) or 'none'}")
        print(f"    {'loss':>6} {'A2':>12} {'B':>12} {'C':>12} {'C-part':>12} {'D':>12}"
              "   (uJ per delivered signal)")
        for r in rows[::10]:
            def f(v): return f"{v*1e6:12.3f}" if np.isfinite(v) else f"{'inf':>12}"
            print(f"    {r['p_loss']*100:5.0f}% {f(r['A2'])}{f(r['B'])}{f(r['C'])}"
                  f"{f(r['C_partial'])}{f(r['D'])}")

    with open(os.path.join(a.out_dir, "energy_model_constants.json"), "w") as fh:
        json.dump({"WARNING": "ALL VALUES ARE PLACEHOLDERS [?] -- replace with datasheet "
                              "or PPK2 measurements before publication",
                   "hardware": asdict(hw), "arms": asdict(cfg),
                   "quantization_floor_nmse": model.floor}, fh, indent=2)

    if not a.no_plot:
        feasible = [t for t in a.tau if model.floor <= t]
        if feasible:
            p = make_figure(model, feasible, p_grid,
                            os.path.join(a.out_dir, "predicted_crossover.png"))
            print(f"\n  figure -> {p}")
    print("\n  constants -> " + os.path.join(a.out_dir, "energy_model_constants.json"))
    print("\n  REMINDER: this is a PREDICTION.  Replace the constants with measurements,")
    print("  re-run, and report how far the prediction was off.  Do not present these")
    print("  curves as results.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
