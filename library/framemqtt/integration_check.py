"""End-to-end implementation check: does the decode-free estimate come out of a
real broker?

WHAT THIS IS.  Every other result in the study is either a numerical
enumeration or a bench energy reading.  Neither shows a coefficient leaving a
publisher, crossing a broker, and an energy estimate coming out the far side.
This script does exactly that and nothing more.

WHAT THIS IS NOT.  It is NOT a channel measurement and must never be reported
as one.  Packets are omitted AT THE SOURCE -- they are never transmitted -- so
no loss is injected above a medium access control layer that would retransmit
it.  The standing position that software loss injection on IEEE 802.11 is
invalid is untouched: this measures the software path, not the link.

THE ARRANGEMENT, exactly as Section II of the manuscript describes it:

  * the shipped equal-norm tight frame, n = 16 -> m = 32, seed 1234, from
    library/c/frame_table_gen.py -- the same table the estimator validation and
    the C encoder use;
  * one 16-bit quantiser scale per block, the largest coefficient filling the
    range, replicated in every packet header (library/host/wire.py, the mirror
    of fc_quantize_coeffs / fc_build_packet);
  * the 32 coefficients bundled by stride into EIGHT packets, four to a packet
    -- not one coefficient per message;
  * whole packets omitted at the source; the number omitted per block is drawn
    uniformly from 0 to P-1 so that every survivor count is exercised;
  * the subscriber forms Ehat = (n/s) * sum of the squares of whichever
    coefficients arrived.  It never solves anything, never forms a Gram matrix
    and never holds the frame table.

Reported: the estimate against each block's own true energy, grouped by
surviving-packet count, against the closed-form law of Eq. (12).

ALSO REPORTED, added 19 Aug 2026: the WINDOW statistic.  An installation does
not consume one 16-sample block; it consumes a level formed over a reporting
interval.  The window estimate is the sum of K consecutive block estimates
against the sum of those K blocks' true energies -- which is what the rescaled
sum of squares gives for the window, since the estimator is linear in the block
energies.  Two groupings are reported and they answer different questions:

  * `windows_mixed`   -- K consecutive blocks of the run as published, so the
    survivor count varies block to block exactly as the run drew it (uniform on
    0..P-1 packets omitted, 43.6 percent overall).
  * `windows_at_half` -- K consecutive occurrences of the half-loss case, four
    surviving packets, so that the manuscript's 23.1 percent at half loss can be
    read at the window level directly.

THE ERASURE ASSUMPTION IS PART OF THE RESULT and must be reported with it: the
run draws each block's omission independently of every other block's, so the
window figures below are the independent-erasure case.  A link whose losses are
correlated across blocks would average less of the error away.  This remains an
implementation check and not a channel measurement, for the same reason as
everything else in this file.

Run:   py integration_check.py                    (needs a broker on 1883)
       py integration_check.py --broker HOST --port 1883 --blocks 1000
Out:   ../../results/estimator-validation/results/integration_check.json
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path

import numpy as np
import paho.mqtt.client as mqtt

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "c"))
sys.path.insert(0, str(HERE.parent / "host"))

from frame_table_gen import eqnorm_tight_frame                 # noqa: E402
from wire import (Dtype, MapMode, Scheme, build_packet,        # noqa: E402
                  parse_packet, quantize_coeffs)

n, m, P = 16, 32, 8
g = m // P
FRAME_SEED = 1234
RUN_SEED = 20260819
TOPIC = "plant/frame7/pkt"


def law(s: int) -> float:
    """Eq. (12): the parameter-free closed-form error law."""
    return math.sqrt(2 * (n - 1) * (m - s) / ((n + 2) * s * (m - 1)))


def make_client():
    """paho-mqtt 1.x / 2.x, v1 callback signatures."""
    try:
        return mqtt.Client(mqtt.CallbackAPIVersion.VERSION1)
    except AttributeError:
        return mqtt.Client()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--broker", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=1883)
    ap.add_argument("--blocks", type=int, default=1000)
    ap.add_argument("--settle", type=float, default=3.0,
                    help="seconds of quiescence to wait after the last publish")
    a = ap.parse_args()

    F = eqnorm_tight_frame(m, n, FRAME_SEED).T          # (n, m)
    rng = np.random.default_rng(RUN_SEED)

    # ---------------------------------------------------------- subscriber --
    got: dict[int, dict[int, np.ndarray]] = {}

    def on_message(_c, _u, msg):
        h, idx, vals = parse_packet(msg.payload)
        got.setdefault(h.epoch, {})[h.pkt_idx] = np.asarray(vals, float)

    sub = make_client()
    sub.on_message = on_message
    sub.connect(a.broker, a.port)
    sub.subscribe(TOPIC, qos=0)
    sub.loop_start()

    pub = make_client()
    pub.connect(a.broker, a.port)
    pub.loop_start()
    time.sleep(0.5)

    # ----------------------------------------------------------- publisher --
    truth: dict[int, float] = {}
    omitted_plan: dict[int, int] = {}
    n_sent = n_omitted = 0
    t0 = time.time()
    for epoch in range(a.blocks):
        x = rng.normal(size=n)
        truth[epoch] = float(x @ x)
        y = F.T @ x
        codes, q_scale, _ = quantize_coeffs(y, Dtype.I16)
        k_drop = int(rng.integers(0, P))                # 0 .. P-1 omitted
        drop = set(rng.choice(P, size=k_drop, replace=False).tolist())
        omitted_plan[epoch] = k_drop
        for j in range(P):
            if j in drop:
                n_omitted += 1
                continue                                # never transmitted
            pkt = build_packet(y, j, m=m, n=n, P=P, scheme=Scheme.FRAME,
                               dtype=Dtype.I16, q_scale=float(q_scale),
                               stream_id=7, epoch=epoch, mode=MapMode.STRIDE)
            pub.publish(TOPIC, pkt, qos=0)
            n_sent += 1
        if epoch % 50 == 49:
            time.sleep(0.02)                            # let the broker drain
    elapsed = time.time() - t0

    time.sleep(a.settle)
    pub.loop_stop(); pub.disconnect()
    sub.loop_stop(); sub.disconnect()

    # ------------------------------------------------------- the estimate --
    by_s: dict[int, list[float]] = {}
    n_blocks_seen = 0
    n_pkts_received = 0
    lost_in_transit = 0
    per_block: list[tuple[int, int, float, float]] = []   # epoch, s, Ehat, Etrue
    for epoch, pkts in got.items():
        n_blocks_seen += 1
        n_pkts_received += len(pkts)
        expected = P - omitted_plan[epoch]
        if len(pkts) != expected:
            lost_in_transit += expected - len(pkts)
        vals = np.concatenate([pkts[j] for j in sorted(pkts)])
        s = vals.size
        # the whole of the gateway's arithmetic:
        e_hat = (n / s) * float(vals @ vals)
        by_s.setdefault(s, []).append((e_hat - truth[epoch]) / truth[epoch])
        per_block.append((epoch, s, e_hat, truth[epoch]))

    # ------------------------------------------------------ the window level --
    # An installation reads a level over a reporting interval, not over one
    # 16-sample block.  Sum K consecutive block estimates and compare against
    # the sum of those K blocks' own energies.  Theorem 1 makes each term
    # unbiased, so the sum is unbiased for the window whatever K is; what falls
    # is the spread.
    per_block.sort(key=lambda r: r[0])                    # publication order
    K_LIST = (1, 10, 50, 250, 750)

    def window_rows(recs, k_list):
        out_rows = []
        eh = np.asarray([r[2] for r in recs], float)
        et = np.asarray([r[3] for r in recs], float)
        for K in k_list:
            nwin = eh.size // K
            if nwin < 2:
                continue
            a = eh[: nwin * K].reshape(nwin, K).sum(axis=1)
            b = et[: nwin * K].reshape(nwin, K).sum(axis=1)
            rel = (a - b) / b
            out_rows.append({
                "K_blocks": K,
                "n_windows": int(nwin),
                "window_ms_at_12kHz": round(K * n / 12000.0 * 1000.0, 4),
                "rel_bias": float(rel.mean()),
                "rel_rms": float(np.sqrt(np.mean(rel ** 2))),
            })
        # what the 1/sqrt(K) argument predicts, referenced to the K = 1 row
        if out_rows and out_rows[0]["K_blocks"] == 1:
            base = out_rows[0]["rel_rms"]
            for r in out_rows:
                pred = base / math.sqrt(r["K_blocks"])
                r["rel_rms_over_sqrtK_prediction"] = (
                    (r["rel_rms"] - pred) / pred if pred > 0 else None)
        return out_rows

    win_mixed = window_rows(per_block, K_LIST)
    half = [r for r in per_block if r[1] == 4 * g]        # four surviving packets
    win_half = window_rows(half, K_LIST)

    rows = []
    for s in sorted(by_s):
        r = np.asarray(by_s[s])
        rows.append({"s": s, "surviving_packets": s // g, "n_blocks": int(r.size),
                     "rel_bias": float(r.mean()),
                     "rel_rms": float(np.sqrt(np.mean(r ** 2))),
                     "law": law(s) if s < m else 0.0,
                     "rel_gap_to_law": (float(np.sqrt(np.mean(r ** 2))) - law(s))
                                       / law(s) if s < m else None})

    out = {
        "what_this_is": "implementation check over a live broker, source-side "
                        "packet omission; NOT a channel measurement",
        "transport": {"protocol": "MQTT over TCP", "broker": a.broker,
                      "port": a.port, "qos": 0, "topic": TOPIC},
        "geometry": {"n": n, "m": m, "P": P, "g": g, "frame_seed": FRAME_SEED,
                     "wire": "int16, one scale per block, 20 B codec header"},
        "run": {"blocks_published": a.blocks, "blocks_received": n_blocks_seen,
                "packets_transmitted": n_sent, "packets_omitted": n_omitted,
                "omission_rate": n_omitted / (a.blocks * P),
                "packets_received": n_pkts_received,
                "packets_lost_in_transit": lost_in_transit,
                "publish_seconds": elapsed, "run_seed": RUN_SEED},
        "by_survivor_count": rows,
        "window_statistic": {
            "what_this_is": "the level an installation reads: the sum of K "
                            "consecutive block estimates against the sum of "
                            "those K blocks' own energies",
            "erasure_assumption": "each block's omission drawn independently of "
                                  "every other block's, as the run draws it; "
                                  "correlated loss across blocks would average "
                                  "less of the error away",
            "sample_rate_hz_for_interval_column": 12000,
            "mixed_loss": win_mixed,
            "at_half_loss": win_half,
        },
    }
    ok = (n_blocks_seen == a.blocks and lost_in_transit == 0)
    out["all_transmitted_packets_delivered"] = bool(ok)

    dest = (HERE.parent.parent / "results" / "estimator-validation" / "results"
            / "integration_check.json")
    dest.write_text(json.dumps(out, indent=1), encoding="utf-8")

    print(f"blocks {n_blocks_seen}/{a.blocks}, packets {n_pkts_received} "
          f"received of {n_sent} transmitted ({n_omitted} omitted at the "
          f"source, {100*n_omitted/(a.blocks*P):.1f}%), lost in transit "
          f"{lost_in_transit}")
    print(" s  pkts  blocks   rel bias      RRMS      law   gap")
    for r in rows:
        gap = "" if r["rel_gap_to_law"] is None else f"{100*r['rel_gap_to_law']:+6.2f}%"
        print(f"{r['s']:2d}  {r['surviving_packets']:4d}  {r['n_blocks']:6d}  "
              f"{r['rel_bias']:+.3e}  {100*r['rel_rms']:7.3f}%  "
              f"{100*r['law']:6.2f}%  {gap}")
    for tag, wr in (("mixed loss, as published", win_mixed),
                    ("half loss only (4 of 8 packets)", win_half)):
        print()
        print(f"window statistic - {tag}")
        print("   K  windows   ms@12kHz    rel bias      RRMS   vs 1/sqrt(K)")
        for r in wr:
            g2 = r.get("rel_rms_over_sqrtK_prediction")
            g2s = "" if g2 is None else f"{100*g2:+7.2f}%"
            print(f"{r['K_blocks']:4d}  {r['n_windows']:7d}  {r['window_ms_at_12kHz']:9.2f}  "
                  f"{r['rel_bias']:+.3e}  {100*r['rel_rms']:7.4f}%  {g2s}")
    print(f"wrote {dest}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
