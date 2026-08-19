#!/usr/bin/env python3
"""
arq_sim.py -- arm A simulator: MQTT-SN QoS 1 (application-layer ACK + retry).

This is the comparator the paper's central claim is about.  It is a SIMULATOR, not a
model: it consumes the same seeded drop schedule as every other arm (drop_schedule.py)
and replays it packet by packet, so arm A meets exactly the loss pattern arms B, C and D
meet.  That is what makes the comparison paired.

WHAT IS BEING MODELLED, PRECISELY
---------------------------------
Retry policy, fixed and identical in every cell (protocol/test_plan.md 1.2):
    T_ack       ACK timeout, radio ON for the whole window
    R_max       maximum retries, so up to 1 + R_max transmissions
    no backoff  fixed timeout.  Exponential backoff is a separate factor, deferred to
                future work, and must be NAMED as deferred in the limitations.
After R_max the epoch is declared UNDELIVERED and the node sleeps.  Its energy is still
counted -- that is the whole point of joules-per-delivered-signal.

Two independent loss streams, from two different seeds:
    uplink   a dropped PUBLISH means the gateway never sees it, so no PUBACK is emitted;
    downlink a dropped PUBACK means the gateway DID receive and publish the data, but the
             node does not know, so it retransmits anyway.
Both cause a retry.  They are separated in the output (`n_retx_lost_data` vs
`n_retx_lost_ack`) because they have different fixes in a real deployment and a referee
will ask.

WHY THIS IS WHERE THE ENERGY GOES
---------------------------------
Look at the returned phase breakdown.  On any plausible constant set the term that grows
with loss is `e_rxwin` + `e_timeout` -- receiver-on time -- not `e_tx`.  The extra BYTES
of a retransmission are nearly free; the extra MICROSECONDS OF POWERED RECEIVER are not.
State the claim that way in the paper, because "retransmission costs bytes" is easy to
refute and is not what is being claimed.

MQTT QoS 2 and MQTT-over-TCP (arm A1) are NOT simulated here: QoS 2 is a four-way
handshake and TCP retransmits invisibly below the application, so neither can be
faithfully reproduced by an erasure replay.  A1 must be MEASURED, and the test plan says
so (4.1, 6.3).  This file refuses to pretend otherwise.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass, asdict

import numpy as np

from drop_schedule import Schedule, make_schedule
from energy_model import HardwareModel, PROFILES


@dataclass
class ArqConfig:
    n: int = 32                 # samples per epoch
    bytes_per_sample: int = 2   # int16 on the wire, shared with every other arm
    fragments: int = 1          # PUBLISHes per epoch; 1 = ARQ-favourable (see below)
    max_retries: int = 3
    t_ack_timeout: float = 60e-3


@dataclass
class EpochResult:
    epoch: int
    delivered: bool
    n_tx: int                    # total transmissions, including retries
    n_retx_lost_data: int
    n_retx_lost_ack: int
    e_total: float
    e_tx: float
    e_rxwin: float               # listening while the ACK actually arrives
    e_timeout: float             # listening through a full timeout that expired
    e_wake: float
    t_radio_on: float
    t_epoch: float               # wall time of the active burst (latency proxy)


def simulate_epoch(hw: HardwareModel, cfg: ArqConfig, sch: Schedule,
                   epoch: int) -> EpochResult:
    """Replay one epoch of arm A against the schedule.

    Packet j of attempt a consults the schedule at index (epoch, j) for the uplink and
    the same index for the downlink.  Retries of the SAME packet re-read the same slot:
    that is deliberate and must be understood.  The schedule is a per-(epoch, packet)
    channel state, i.e. a slow-fading model in which a retry within one epoch sees the
    same channel.  It is the pessimistic assumption for ARQ.  The optimistic alternative
    -- fresh loss draw per attempt -- is available via `independent_retries=True` in
    simulate_run(), and the paper should report which was used.  Do not silently pick one.
    """
    return _simulate_epoch(hw, cfg, sch, epoch, independent_retries=False, rng=None)


def _simulate_epoch(hw, cfg, sch, epoch, independent_retries, rng) -> EpochResult:
    payload = int(np.ceil(cfg.n / cfg.fragments)) * cfg.bytes_per_sample
    e_tx1 = hw.e_tx_packet(payload)
    t_tx1 = hw.t_air(payload)
    p_to = hw.p_rx * cfg.t_ack_timeout
    p_rtt = hw.p_rx * hw.t_ack_rtt

    up = sch.S_up[epoch % sch.n_epochs]
    dn = sch.S_dn[epoch % sch.n_epochs]
    P = sch.P

    n_tx = n_lost_data = n_lost_ack = 0
    e_tx = e_rxwin = e_timeout = 0.0
    t_on = 0.0
    all_ok = True

    for j in range(cfg.fragments):
        slot = j % P
        ok = False
        for attempt in range(cfg.max_retries + 1):
            n_tx += 1
            e_tx += e_tx1
            t_on += t_tx1 + hw.t_turnaround
            if independent_retries and attempt > 0:
                up_lost = rng.random() < float(up.mean() if up.size else 0.0)
                dn_lost = rng.random() < float(dn.mean() if dn.size else 0.0)
            else:
                up_lost = bool(up[slot])
                dn_lost = bool(dn[slot])
            if not up_lost and not dn_lost:
                e_rxwin += p_rtt
                t_on += hw.t_ack_rtt
                ok = True
                break
            # No ACK: the receiver stays powered for the whole timeout window.
            e_timeout += p_to
            t_on += cfg.t_ack_timeout
            if up_lost:
                n_lost_data += 1
            else:
                n_lost_ack += 1      # data got through; only the PUBACK was lost
        all_ok &= ok

    e_wake = hw.e_radio_wake
    total = hw.e_sense + e_wake + e_tx + e_rxwin + e_timeout
    return EpochResult(epoch=epoch, delivered=all_ok, n_tx=n_tx,
                       n_retx_lost_data=n_lost_data, n_retx_lost_ack=n_lost_ack,
                       e_total=total, e_tx=e_tx, e_rxwin=e_rxwin,
                       e_timeout=e_timeout, e_wake=e_wake,
                       t_radio_on=hw.t_radio_wake + t_on,
                       t_epoch=hw.t_radio_wake + t_on)


def simulate_run(hw: HardwareModel, cfg: ArqConfig, sch: Schedule,
                 n_epochs: int | None = None, independent_retries: bool = False,
                 seed: int = 20260810):
    rng = np.random.default_rng(seed)
    N = sch.n_epochs if n_epochs is None else n_epochs
    return [_simulate_epoch(hw, cfg, sch, e, independent_retries, rng)
            for e in range(N)]


def summarise(results, quant_floor_nmse: float, taus=(1e-2, 1e-3, 1e-4)) -> dict:
    """Aggregate to the paper's primary metric.

    Arm A delivers the quantized vector exactly or not at all, so its NMSE on success is
    the shared quantization floor.  A tau BELOW that floor is infeasible for every arm
    and must be reported as infeasible, not as infinite energy (test_plan.md 3.1).
    """
    E = float(sum(r.e_total for r in results))
    n_ok = sum(1 for r in results if r.delivered)
    out = {
        "n_epochs": len(results),
        "n_delivered": n_ok,
        "delivery_rate": n_ok / max(len(results), 1),
        "e_total_J": E,
        "e_mean_J": E / max(len(results), 1),
        "mean_tx_per_epoch": float(np.mean([r.n_tx for r in results])),
        "mean_radio_on_s": float(np.mean([r.t_radio_on for r in results])),
        "frac_energy_tx": float(sum(r.e_tx for r in results) / E) if E else 0.0,
        "frac_energy_rxwin": float(sum(r.e_rxwin for r in results) / E) if E else 0.0,
        "frac_energy_timeout": float(sum(r.e_timeout for r in results) / E) if E else 0.0,
        "n_retx_lost_data": int(sum(r.n_retx_lost_data for r in results)),
        "n_retx_lost_ack": int(sum(r.n_retx_lost_ack for r in results)),
    }
    for tau in taus:
        if quant_floor_nmse > tau:
            out[f"J_per_delivered_tau{tau:g}"] = float("nan")
            out[f"feasible_tau{tau:g}"] = False
        else:
            out[f"J_per_delivered_tau{tau:g}"] = E / n_ok if n_ok else float("inf")
            out[f"feasible_tau{tau:g}"] = True
    return out


def _selftest() -> bool:
    ok = True
    hw = PROFILES["lowpower_802154"]
    cfg = ArqConfig()

    # 0 % loss: exactly one transmission per fragment, everything delivered.
    sch0 = make_schedule(200, 0.0, seed=1)
    r0 = simulate_run(hw, cfg, sch0)
    c1 = all(r.delivered for r in r0) and all(r.n_tx == cfg.fragments for r in r0)
    print(f"  0% loss  -> all delivered, one TX per fragment      : {'PASS' if c1 else 'FAIL'}")
    ok &= c1

    # 100 % uplink loss: never delivered, exactly 1+R_max transmissions.
    sch1 = Schedule(np.ones((50, 8), np.uint8), np.zeros((50, 8), np.uint8),
                    {"model": "all-lost", "p": 1.0, "P": 8, "n_epochs": 50})
    r1 = simulate_run(hw, cfg, sch1)
    c2 = (not any(r.delivered for r in r1)
          and all(r.n_tx == cfg.fragments * (1 + cfg.max_retries) for r in r1))
    print(f"  100% loss -> never delivered, exactly 1+R_max TX     : {'PASS' if c2 else 'FAIL'}")
    ok &= c2

    # A lost ACK is charged as a retransmission even though the data arrived.
    sch2 = Schedule(np.zeros((10, 8), np.uint8), np.ones((10, 8), np.uint8),
                    {"model": "ack-lost", "p": 0.0, "P": 8, "n_epochs": 10})
    r2 = simulate_run(hw, cfg, sch2)
    c3 = (sum(r.n_retx_lost_ack for r in r2) > 0
          and sum(r.n_retx_lost_data for r in r2) == 0)
    print(f"  lost PUBACK is attributed to the ACK, not the data  : {'PASS' if c3 else 'FAIL'}")
    ok &= c3

    # Energy is monotone in loss and dominated by receiver-on time when loss is high.
    means = []
    for p in (0.0, 0.1, 0.2, 0.3, 0.4, 0.5):
        s = make_schedule(500, p, seed=7)
        rr = simulate_run(hw, cfg, s)
        means.append(float(np.mean([r.e_total for r in rr])))
    mono = all(b >= a for a, b in zip(means, means[1:]))
    print(f"  epoch energy is monotone non-decreasing in loss     : {'PASS' if mono else 'FAIL'}")
    ok &= mono

    s = make_schedule(500, 0.3, seed=7)
    rr = simulate_run(hw, cfg, s)
    summ = summarise(rr, 1e-9)
    dom = summ["frac_energy_timeout"] > summ["frac_energy_tx"]
    print(f"  at 30% loss, timeout listening > transmit energy     : "
          f"{'PASS' if dom else 'FAIL'}  "
          f"(tx {summ['frac_energy_tx']:.1%}, timeout {summ['frac_energy_timeout']:.1%},"
          f" ack-listen {summ['frac_energy_rxwin']:.1%})")
    ok &= dom

    # Replaying the same schedule twice must give identical results (pairing).
    a = simulate_run(hw, cfg, s)
    b = simulate_run(hw, cfg, s)
    det = all(x == y for x, y in zip(a, b))
    print(f"  deterministic replay of one schedule                : {'PASS' if det else 'FAIL'}")
    ok &= det

    # Fragmenting costs more, which is why fragments=1 is the fair default.
    cfg8 = ArqConfig(fragments=8)
    e1 = np.mean([r.e_total for r in simulate_run(hw, cfg, s)])
    e8 = np.mean([r.e_total for r in simulate_run(hw, cfg8, s)])
    frag = e8 > e1
    print(f"  fragmenting into 8 PUBLISHes costs more ({e8/e1:.1f}x)      : "
          f"{'PASS' if frag else 'FAIL'}  [why fragments=1 is the fair default]")
    ok &= frag
    return ok


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--profile", default="lowpower_802154", choices=list(PROFILES))
    ap.add_argument("--p", type=float, default=0.2)
    ap.add_argument("--epochs", type=int, default=500)
    ap.add_argument("--fragments", type=int, default=1)
    ap.add_argument("--ack-timeout-ms", type=float, default=60.0)
    ap.add_argument("--max-retries", type=int, default=3)
    a = ap.parse_args(argv)

    if a.self_test:
        print("arq_sim self-test  (arm A2: MQTT-SN QoS 1)")
        ok = _selftest()
        print(f"\n{'PASS' if ok else '**FAIL**'}")
        return 0 if ok else 1

    hw = PROFILES[a.profile]
    cfg = ArqConfig(fragments=a.fragments, max_retries=a.max_retries,
                    t_ack_timeout=a.ack_timeout_ms * 1e-3)
    sch = make_schedule(a.epochs, a.p, seed=20260810)
    res = simulate_run(hw, cfg, sch)
    summ = summarise(res, 1.24e-9)
    print(f"arm A2  profile={hw.name}  loss={a.p:.0%}  fragments={cfg.fragments}  "
          f"T_ack={cfg.t_ack_timeout*1e3:.0f} ms  R_max={cfg.max_retries}")
    for k, v in summ.items():
        print(f"  {k:28s} {v}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
