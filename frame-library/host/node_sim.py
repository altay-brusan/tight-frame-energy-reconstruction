#!/usr/bin/env python3
"""
node_sim.py -- a software stand-in for the sensor node: publishes frame-coded epochs to
an ORDINARY MQTT broker.

It exists so the whole gateway pipeline (receiver.py, the epoch assembler, the decoder,
the CSV log, the analysis) can be exercised and debugged against a real broker before any
firmware is flashed.  It is NOT a measurement instrument and produces no energy numbers.

WHERE THE LOSS IS INJECTED HERE, AND WHY THAT IS NOT GOOD ENOUGH FOR ARM A
--------------------------------------------------------------------------
This tool can simply not publish the packets the schedule marks as dropped.  For the
fire-and-forget arms (B, C, D, E2) that is EXACTLY equivalent to a proxy dropping them:
the node cannot observe loss, so its behaviour and its energy are identical either way.

For ARM A IT IS NOT EQUIVALENT AND MUST NOT BE USED.  If the node declines to publish,
the gateway never sees the message and never emits a PUBACK -- but the node also never
paid for the transmission.  The real experiment needs the loss-injector proxy of
protocol/test_plan.md 4.1: the packet is transmitted, costs energy, and is dropped
BEFORE the gateway can acknowledge it.  Requirement 1 of 4.1 exists for precisely this
reason.  node_sim.py refuses to simulate arm A for that reason: use the proxy.

Usage:
    python3 node_sim.py --broker localhost --epochs 50 --p 0.2
    python3 node_sim.py --dry-run --epochs 5 --capture cap.jsonl   # no broker needed
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time

import numpy as np

from drop_schedule import make_schedule
from experiment_offline import make_corpus
from framecodec import Frame, quantize_signal
from wire import Dtype, Scheme


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--broker", default="localhost")
    ap.add_argument("--port", type=int, default=1883)
    ap.add_argument("--topic", default="mqttframe/node1/coeff")
    ap.add_argument("--qos", type=int, default=0, choices=[0, 1, 2],
                    help="0 for the fire-and-forget arms; 1 only for a QoS study "
                         "(and see the docstring about arm A)")
    ap.add_argument("--epochs", type=int, default=50)
    ap.add_argument("--period", type=float, default=0.05, help="seconds between epochs")
    ap.add_argument("--p", type=float, default=0.0, help="publisher-side drop rate")
    ap.add_argument("--model", default="bernoulli", choices=["bernoulli", "gilbert"])
    ap.add_argument("--mean-burst", type=float, default=5.0)
    ap.add_argument("--seed", type=int, default=20260810)
    ap.add_argument("--signal", default="smooth",
                    choices=["white", "smooth", "step", "ar1"])
    ap.add_argument("--dtype", default="f32", choices=["f32", "i16", "i8"])
    ap.add_argument("--quant-bits", type=int, default=0,
                    help="0 = no signal-domain quantization; 16 or 8 to match the arms")
    ap.add_argument("--stream-id", type=int, default=1)
    ap.add_argument("--table", default=None)
    ap.add_argument("--save-reference", default=None,
                    help=".npy to write the ground-truth signals to, for receiver --reference")
    ap.add_argument("--capture", default=None,
                    help="JSONL of every published packet, for receiver --replay")
    ap.add_argument("--dry-run", action="store_true", help="do not connect to a broker")
    a = ap.parse_args(argv)

    fr = Frame.load(a.table) if a.table else Frame.load()
    dtype = {"f32": Dtype.F32, "i16": Dtype.I16, "i8": Dtype.I8}[a.dtype]
    corpus = make_corpus(a.signal, fr.n, a.epochs, seed=a.seed)
    sch = make_schedule(a.epochs, a.p, P=fr.P, model=a.model,
                        mean_burst=a.mean_burst, seed=a.seed)

    if a.save_reference:
        np.save(a.save_reference, corpus.astype(np.float32))
        print(f"  reference signals -> {a.save_reference}")

    client = None
    if not a.dry_run:
        try:
            import paho.mqtt.client as mqtt
        except ImportError:
            print("paho-mqtt is not installed; use --dry-run --capture instead",
                  file=sys.stderr)
            return 2
        try:
            client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                                 client_id=f"mqttframe-node{a.stream_id}")
        except AttributeError:
            client = mqtt.Client(client_id=f"mqttframe-node{a.stream_id}")
        client.connect(a.broker, a.port, keepalive=60)
        client.loop_start()

    cap = open(a.capture, "w") if a.capture else None
    n_pub = n_drop = 0
    t0 = time.time()
    try:
        for e in range(a.epochs):
            x = corpus[e]
            if a.quant_bits:
                x, _, _ = quantize_signal(x, a.quant_bits)
            y = fr.encode(x)
            pkts, q_scale = fr.packetize(y, dtype=int(dtype), scheme=int(Scheme.FRAME),
                                         stream_id=a.stream_id, epoch=e)
            alive = sch.alive_up(e)
            for j, p in enumerate(pkts):
                if not alive[j]:
                    n_drop += 1
                    continue
                if client is not None:
                    client.publish(a.topic, p, qos=a.qos)
                if cap is not None:
                    cap.write(json.dumps({"t": time.time() - t0,
                                          "epoch": e, "pkt": j,
                                          "payload_hex": p.hex()}) + "\n")
                n_pub += 1
            time.sleep(a.period)
    except KeyboardInterrupt:
        pass
    finally:
        if cap:
            cap.close()
        if client is not None:
            time.sleep(0.3)
            client.loop_stop()
            client.disconnect()

    print(f"node_sim: {a.epochs} epochs, {n_pub} packets published, {n_drop} dropped "
          f"({n_drop / max(n_pub + n_drop, 1):.1%}), dtype={a.dtype}, QoS {a.qos}")
    if a.capture:
        print(f"  capture -> {a.capture}  (decode with: "
              f"python3 receiver.py --replay {a.capture})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
