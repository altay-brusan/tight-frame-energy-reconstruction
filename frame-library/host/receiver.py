#!/usr/bin/env python3
"""
receiver.py -- gateway-side receiver/decoder.  Subscribes to an ORDINARY MQTT topic,
collects whichever coefficient packets survived, reconstructs by least squares, and logs
NMSE, kappa(A_S) and the decode-free energy estimate, one row per epoch.

IT SUBSCRIBES.  IT DOES NOT MODIFY ANYTHING.
--------------------------------------------
This connects to a stock broker as a stock client.  There is no plugin, no patched
broker, no new control packet.  Everything the scheme needs travels inside the PUBLISH
payload (see wire.py).  That is the design rule for the whole project and it is what
makes the result adoptable and un-arguable at review.

THREE WAYS TO RUN IT
--------------------
  live      subscribe to a broker and decode as packets arrive
              python3 receiver.py --broker localhost --topic 'sensors/+/frame'
  replay    decode a captured JSONL of packets, offline, deterministically
              python3 receiver.py --replay capture.jsonl
  loopback  self-test with no broker and no network at all
              python3 receiver.py --self-test

EPOCH ASSEMBLY, AND WHY IT NEEDS A TIMEOUT
------------------------------------------
Packets are self-describing (stream_id, epoch, pkt_idx), so assembly is just bucketing.
The subtlety is knowing when an epoch is FINISHED: with fire-and-forget QoS 0 the missing
packets never arrive and nothing announces their absence.  The assembler therefore closes
an epoch when either (a) all P packets have arrived, or (b) `epoch_timeout` seconds have
passed since its first packet, or (c) a packet from a LATER epoch of the same stream
arrives.  Rule (c) is what makes the common case prompt; rule (b) is what stops a stream
that goes silent from leaving an epoch open forever.  Both thresholds are logged, because
an epoch closed by timeout and an epoch closed by completion are not the same event and
the latency metric (test_plan.md 3.5) depends on which happened.

The decoder here is the SVD pseudo-inverse of framecodec.py -- the decoder of record.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import time
from collections import OrderedDict
from dataclasses import dataclass, field

import numpy as np

from framecodec import Frame, nmse
from wire import HDR_BYTES, Header, Scheme, WireError, parse_packet


# ========================================================== epoch assembly ======
@dataclass
class OpenEpoch:
    stream_id: int
    epoch: int
    y: np.ndarray
    seen: np.ndarray
    pkt_mask: int = 0
    t_first: float = 0.0
    t_last: float = 0.0
    n_dup: int = 0


class EpochAssembler:
    """Transport-agnostic. Feed it payload bytes; it hands back completed epochs.

    Deliberately free of any MQTT dependency so that the same object serves the live
    receiver, the offline replayer and the unit tests.  Nothing here does I/O.
    """

    def __init__(self, frame: Frame, epoch_timeout: float = 2.0,
                 reference: np.ndarray | None = None, closed_memory: int = 256):
        self.fr = frame
        self.epoch_timeout = epoch_timeout
        self.reference = reference     # (n_epochs, n) ground truth, if known
        self.open: dict[tuple[int, int], OpenEpoch] = {}
        # Bounded memory of already-closed epochs.  Without it, a packet that arrives
        # after its epoch closed -- a duplicate, a reordered datagram, or a retransmit --
        # opens a SECOND epoch record with one coefficient in it, which then gets decoded
        # and logged as a catastrophic-NMSE epoch that never happened.  That would
        # silently corrupt the fidelity statistics, so late arrivals are counted and
        # discarded instead.
        self._closed: "OrderedDict[tuple[int, int], float]" = OrderedDict()
        self._closed_memory = closed_memory
        self.n_packets = 0
        self.n_bad = 0
        self.n_late = 0

    # -------------------------------------------------------------- ingest ----
    def push(self, payload: bytes, now: float | None = None):
        """Returns a list of completed epoch records (usually empty)."""
        now = time.monotonic() if now is None else now
        done = []
        try:
            h, idx, vals = parse_packet(payload)
        except WireError:
            self.n_bad += 1
            return done
        if h.m != self.fr.m or h.n != self.fr.n:
            self.n_bad += 1
            return done
        self.n_packets += 1

        key = (h.stream_id, h.epoch)
        if key in self._closed:
            self.n_late += 1          # arrived after its epoch was closed: discard
            return done
        oe = self.open.get(key)
        if oe is None:
            oe = OpenEpoch(h.stream_id, h.epoch,
                           np.zeros(self.fr.m, np.float32),
                           np.zeros(self.fr.m, bool), t_first=now)
            self.open[key] = oe
            # rule (c): a later epoch of the same stream closes the earlier ones
            for k in [k for k in self.open
                      if k[0] == h.stream_id and k[1] < h.epoch]:
                done.append(self._close(k, "superseded", now))
        fresh = ~oe.seen[idx]
        if not fresh.all():
            oe.n_dup += 1
        oe.y[idx[fresh]] = vals[fresh]
        oe.seen[idx] = True
        oe.pkt_mask |= (1 << h.pkt_idx)
        oe.t_last = now

        if oe.seen.all():
            done.append(self._close(key, "complete", now))
        done.extend(self.tick(now))
        return [d for d in done if d is not None]

    def tick(self, now: float | None = None):
        """Close epochs that have timed out.  Call periodically when idle."""
        now = time.monotonic() if now is None else now
        out = []
        for k in [k for k, v in self.open.items()
                  if now - v.t_first >= self.epoch_timeout]:
            out.append(self._close(k, "timeout", now))
        return [o for o in out if o is not None]

    def flush(self, now: float | None = None):
        now = time.monotonic() if now is None else now
        return [o for o in (self._close(k, "flush", now) for k in list(self.open))
                if o is not None]

    # --------------------------------------------------------------- close ----
    def _close(self, key, reason: str, now: float):
        oe = self.open.pop(key, None)
        if oe is None:
            return None
        self._closed[key] = now
        while len(self._closed) > self._closed_memory:
            self._closed.popitem(last=False)
        x_hat, info = self.fr.decode(oe.y, oe.seen)
        e_hat, rms_hat = self.fr.energy_estimate(oe.y, oe.seen)
        rec = {
            "stream_id": oe.stream_id,
            "epoch": oe.epoch,
            "close_reason": reason,
            "n_packets_arrived": bin(oe.pkt_mask).count("1"),
            "n_packets_expected": self.fr.P,
            "survivor_mask_hex": f"0x{oe.pkt_mask:02x}",
            "n_coeff_survivors": int(oe.seen.sum()),
            "n_duplicate_packets": oe.n_dup,
            "determined": bool(info["determined"]),
            "kappa_subframe": info["kappa"],
            "energy_estimate_decode_free": e_hat,
            "rms_estimate_decode_free": rms_hat,
            "rms_from_reconstruction": float(np.sqrt(np.mean(
                np.asarray(x_hat, np.float64) ** 2))),
            "t_first": oe.t_first,
            "t_last": oe.t_last,
            "t_close": now,
            "latency_to_close_s": now - oe.t_first,
            "x_hat": x_hat,
        }
        if self.reference is not None and oe.epoch < len(self.reference):
            x = self.reference[oe.epoch]
            rec["nmse"] = nmse(x, x_hat)
            for tau in (1e-2, 1e-3, 1e-4):
                rec[f"delivered_{tau:g}"] = int(rec["nmse"] <= tau)
        return rec


# =============================================================== CSV logging ====
CSV_FIELDS = ["stream_id", "epoch", "close_reason", "n_packets_arrived",
              "n_packets_expected", "survivor_mask_hex", "n_coeff_survivors",
              "n_duplicate_packets", "determined", "kappa_subframe",
              "energy_estimate_decode_free", "rms_estimate_decode_free",
              "rms_from_reconstruction", "latency_to_close_s",
              "nmse", "delivered_0.01", "delivered_0.001", "delivered_0.0001"]


class CsvLogger:
    def __init__(self, path: str | None):
        self.path = path
        self.fh = None
        self.w = None
        if path:
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
            self.fh = open(path, "w", newline="")
            self.w = csv.DictWriter(self.fh, fieldnames=CSV_FIELDS,
                                    extrasaction="ignore")
            self.w.writeheader()

    def write(self, rec):
        if self.w:
            self.w.writerow(rec)
            self.fh.flush()

    def close(self):
        if self.fh:
            self.fh.close()


def print_rec(rec):
    k = rec.get("kappa_subframe", float("inf"))
    ks = f"{k:9.3g}" if np.isfinite(k) else "      inf"
    nm = rec.get("nmse")
    nms = f"{nm:10.3e}" if nm is not None else "         -"
    print(f"  epoch {rec['epoch']:6d}  pkts {rec['n_packets_arrived']}/"
          f"{rec['n_packets_expected']}  mask {rec['survivor_mask_hex']}  "
          f"coeff {rec['n_coeff_survivors']:3d}  kappa {ks}  NMSE {nms}  "
          f"RMS_free {rec['rms_estimate_decode_free']:7.4f} vs "
          f"{rec['rms_from_reconstruction']:7.4f}  [{rec['close_reason']}]")


# ==================================================================== live ======
def run_live(a, fr: Frame, reference):
    try:
        import paho.mqtt.client as mqtt
    except ImportError:
        print("paho-mqtt is not installed.  `pip install paho-mqtt`, or use --replay / "
              "--self-test, which need no broker.", file=sys.stderr)
        return 2

    asm = EpochAssembler(fr, epoch_timeout=a.epoch_timeout, reference=reference)
    log = CsvLogger(a.csv)
    stop_at = time.time() + a.duration if a.duration > 0 else float("inf")

    try:
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                             client_id=a.client_id, protocol=mqtt.MQTTv311)
    except AttributeError:                       # paho-mqtt 1.x
        client = mqtt.Client(client_id=a.client_id, protocol=mqtt.MQTTv311)

    def on_connect(cl, userdata, flags, rc, properties=None):
        cl.subscribe(a.topic, qos=a.qos)
        print(f"  connected, subscribed to {a.topic!r} at QoS {a.qos}")

    def on_message(cl, userdata, msg):
        for rec in asm.push(bytes(msg.payload)):
            print_rec(rec)
            log.write(rec)

    client.on_connect = on_connect
    client.on_message = on_message
    print(f"receiver: broker {a.broker}:{a.port}, frame {fr.kind} m={fr.m} n={fr.n} "
          f"P={fr.P}")
    print("  NOTE: subscribing at QoS 0 by default.  The node's publish QoS is what the")
    print("  experiment varies; the receiver's subscribe QoS is a separate setting and")
    print("  must be recorded in the run manifest (test_plan.md 9.2).")
    client.connect(a.broker, a.port, keepalive=60)
    client.loop_start()
    try:
        while time.time() < stop_at:
            time.sleep(0.2)
            for rec in asm.tick():
                print_rec(rec)
                log.write(rec)
    except KeyboardInterrupt:
        pass
    finally:
        for rec in asm.flush():
            print_rec(rec)
            log.write(rec)
        client.loop_stop()
        client.disconnect()
        log.close()
    print(f"  {asm.n_packets} packets accepted, {asm.n_bad} rejected "
          f"(bad magic/version/dimensions), {asm.n_late} arrived after their epoch closed")
    if a.csv:
        print(f"  per-epoch log -> {a.csv}")
    return 0


# ================================================================== replay ======
def run_replay(a, fr: Frame, reference):
    """Decode a JSONL capture: one object per line, {'payload_hex': ..., 't': ...}.

    This is the offline half of the fidelity plane (test_plan.md 2.3): capture once at
    the gateway, then replay against any number of frames, decoders and taus without
    spending bench time.
    """
    asm = EpochAssembler(fr, epoch_timeout=a.epoch_timeout, reference=reference)
    log = CsvLogger(a.csv)
    n = 0
    with open(a.replay) as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            obj = json.loads(line)
            t = float(obj.get("t", n * 1e-3))
            for rec in asm.push(bytes.fromhex(obj["payload_hex"]), now=t):
                print_rec(rec)
                log.write(rec)
            n += 1
    for rec in asm.flush(now=float("inf")):
        print_rec(rec)
        log.write(rec)
    log.close()
    print(f"  replayed {n} packets, {asm.n_bad} rejected, {asm.n_late} late")
    return 0


# ================================================================ self-test =====
def _selftest(fr: Frame) -> bool:
    """No broker, no network: feed the assembler bytes directly."""
    ok = True
    rng = np.random.default_rng(20260810)
    n_epochs = 40
    X = rng.standard_normal((n_epochs, fr.n)).astype(np.float32)
    asm = EpochAssembler(fr, epoch_timeout=1e9, reference=X)

    # 1. no loss -> every epoch complete and exact
    recs = []
    for e in range(n_epochs):
        pkts, _ = fr.packetize(fr.encode(X[e]), epoch=e)
        for p in pkts:
            recs.extend(asm.push(p, now=e))
    recs.extend(asm.flush(now=n_epochs))
    c1 = len(recs) == n_epochs and all(r["close_reason"] == "complete" for r in recs)
    print(f"  no loss: {len(recs)}/{n_epochs} epochs closed as 'complete'   : "
          f"{'PASS' if c1 else 'FAIL'}")
    ok &= c1
    worst = max(r["nmse"] for r in recs)
    c2 = worst < 1e-10
    print(f"  no loss: worst NMSE = {worst:.2e}                          : "
          f"{'PASS' if c2 else 'FAIL'}")
    ok &= c2

    # 2. out-of-order and duplicated delivery must not change the answer
    asm2 = EpochAssembler(fr, epoch_timeout=1e9, reference=X)
    pkts, _ = fr.packetize(fr.encode(X[0]), epoch=0)
    order = [3, 1, 1, 7, 0, 5, 2, 6, 4, 4]
    out = []
    for j in order:
        out.extend(asm2.push(pkts[j], now=0.0))
    out.extend(asm2.flush(now=1.0))
    c3 = (len(out) == 1 and out[0]["nmse"] < 1e-10
          and out[0]["n_duplicate_packets"] == 1 and asm2.n_late == 1)
    print(f"  out-of-order + duplicate delivery is idempotent          : "
          f"{'PASS' if c3 else 'FAIL'}  "
          f"({len(out)} epoch, {out[0]['n_duplicate_packets']} in-epoch dup, "
          f"{asm2.n_late} late dup discarded)")
    ok &= c3

    # 3. packet loss: reconstruct from survivors, kappa reported, degradation smooth
    print(f"  {'lost':>5} {'survivors':>10} {'kappa':>10} {'NMSE':>11}   regime")
    prev = -1.0
    mono = True
    for lost in range(0, fr.P):
        asm3 = EpochAssembler(fr, epoch_timeout=1e9, reference=X)
        pkts, _ = fr.packetize(fr.encode(X[1]), epoch=1)
        got = []
        for j, p in enumerate(pkts):
            if j >= lost:
                got.extend(asm3.push(p, now=0.0))
        got.extend(asm3.flush(now=1.0))
        if not got:
            continue
        r = got[0]
        # epoch 1 of the reference; the assembler indexes reference by epoch
        nm = r["nmse"]
        reg = "recovered" if r["determined"] else "min-norm, degrading"
        ks = f"{r['kappa_subframe']:10.3g}" if np.isfinite(r["kappa_subframe"]) else "       inf"
        print(f"  {lost:>5} {r['n_coeff_survivors']:>10} {ks} {nm:>11.3e}   {reg}")
        if nm + 1e-15 < prev:
            mono = False
        prev = nm
    print(f"  NMSE is non-decreasing as packets are removed            : "
          f"{'PASS' if mono else 'FAIL'}")
    ok &= mono

    # 4. a corrupt packet is rejected, not decoded
    asm4 = EpochAssembler(fr, epoch_timeout=1e9)
    bad = bytearray(pkts[0]); bad[0] = 0x00
    asm4.push(bytes(bad), now=0.0)
    asm4.push(pkts[1][:5], now=0.0)
    c5 = asm4.n_bad == 2 and asm4.n_packets == 0
    print(f"  corrupt / truncated packets rejected ({asm4.n_bad} of 2)          : "
          f"{'PASS' if c5 else 'FAIL'}")
    ok &= c5

    # 5. decode-free energy estimate tracks the reconstruction
    asm5 = EpochAssembler(fr, epoch_timeout=1e9, reference=X)
    pkts, _ = fr.packetize(fr.encode(X[2]), epoch=2)
    got = []
    for p in pkts[:6]:
        got.extend(asm5.push(p, now=0.0))
    got.extend(asm5.flush(now=1.0))
    r = got[0]
    rel = abs(r["rms_estimate_decode_free"] - r["rms_from_reconstruction"]) / \
        r["rms_from_reconstruction"]
    c6 = rel < 0.25
    print(f"  decode-free RMS within {rel:.1%} of the reconstructed RMS  : "
          f"{'PASS' if c6 else 'FAIL'}  (Claim 3: no matrix solve needed)")
    ok &= c6

    # 6. timeout closes a stalled epoch
    asm6 = EpochAssembler(fr, epoch_timeout=0.5, reference=X)
    got = asm6.push(pkts[0], now=100.0)
    got += asm6.tick(now=100.4)
    n_before = len(got)
    got += asm6.tick(now=100.6)
    c7 = n_before == 0 and len(got) == 1 and got[0]["close_reason"] == "timeout"
    print(f"  a stalled epoch is closed by timeout, not left open      : "
          f"{'PASS' if c7 else 'FAIL'}")
    ok &= c7
    return ok


# ==================================================================== main ======
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--broker", default="localhost")
    ap.add_argument("--port", type=int, default=1883)
    ap.add_argument("--topic", default="mqttframe/+/coeff")
    ap.add_argument("--qos", type=int, default=0, choices=[0, 1, 2])
    ap.add_argument("--client-id", default="mqttframe-rx")
    ap.add_argument("--duration", type=float, default=0.0,
                    help="seconds to run; 0 = until Ctrl-C")
    ap.add_argument("--epoch-timeout", type=float, default=2.0)
    ap.add_argument("--table", default=None, help="path to frame_table.npz")
    ap.add_argument("--reference", default=None,
                    help=".npy of shape (n_epochs, n): ground truth, enables NMSE")
    ap.add_argument("--csv", default=None, help="per-epoch CSV log")
    ap.add_argument("--replay", default=None, help="JSONL capture to decode offline")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args(argv)

    fr = Frame.load(a.table) if a.table else Frame.load()
    reference = np.load(a.reference) if a.reference else None

    if a.self_test:
        print("receiver self-test (no broker, no network)")
        ok = _selftest(fr)
        print(f"\n{'PASS' if ok else '**FAIL**'}")
        return 0 if ok else 1
    if a.replay:
        return run_replay(a, fr, reference)
    return run_live(a, fr, reference)


if __name__ == "__main__":
    raise SystemExit(main())
