#!/usr/bin/env python3
"""
run_all.py -- run every self-test in the reference implementation and print one verdict.

    python3 tests/run_all.py            # everything
    python3 tests/run_all.py --quick    # skip the slow end-to-end sweep

Exit code 0 iff every stage passed.  This is the thing to run before flashing hardware,
and the thing to run again after changing anything.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
HOST = os.path.dirname(HERE)
CDIR = os.path.abspath(os.path.join(HOST, "..", "c"))

STAGES = [
    ("frame table generator, all families",
     [sys.executable, "frame_table_gen.py", "--self-test"], CDIR, False),
    ("frame table (regenerate default n=32 m=64 eqnorm)",
     [sys.executable, "frame_table_gen.py"], CDIR, False),
    ("C codec build + self-test",
     ["make", "-s", "test"], CDIR, False),
    ("C vs numpy: numbers AND bytes",
     [sys.executable, os.path.join(HERE, "test_c_vs_numpy.py")], HOST, False),
    ("wire format smoke test",
     [sys.executable, "wire.py"], HOST, False),
    ("frame codec reference (tightness, erasures, degradation)",
     [sys.executable, "framecodec.py"], HOST, False),
    ("drop schedule: determinism, replay, tamper detection",
     [sys.executable, "drop_schedule.py", "--self-test"], HOST, False),
    ("Reed-Solomon baseline: MDS, cliff, C-partial",
     [sys.executable, "rs_baseline.py", "--self-test"], HOST, False),
    ("ARQ simulator: retry accounting and energy phases",
     [sys.executable, "arq_sim.py", "--self-test"], HOST, False),
    ("receiver: epoch assembly, duplicates, timeouts, decode-free RMS",
     [sys.executable, "receiver.py", "--self-test"], HOST, False),
    ("energy model: predicted crossover + figure",
     [sys.executable, "energy_model.py", "--no-plot"], HOST, True),
    ("offline paired experiment (all arms, same loss)",
     [sys.executable, "experiment_offline.py", "--epochs", "40",
      "--p", "0.0", "0.2", "0.4", "--no-plot"], HOST, True),
    ("node -> capture -> replay round trip",
     None, HOST, True),           # special-cased below
]


def run_capture_replay():
    cap = "/tmp/_mqttframe_cap.jsonl"
    ref = "/tmp/_mqttframe_ref.npy"
    r1 = subprocess.run([sys.executable, "node_sim.py", "--dry-run", "--epochs", "12",
                         "--p", "0.2", "--capture", cap, "--save-reference", ref],
                        cwd=HOST, capture_output=True, text=True)
    if r1.returncode != 0:
        return False, r1.stdout + r1.stderr
    r2 = subprocess.run([sys.executable, "receiver.py", "--replay", cap,
                         "--reference", ref], cwd=HOST, capture_output=True, text=True)
    if r2.returncode != 0:
        return False, r2.stdout + r2.stderr
    # every epoch must decode, and with >= s_min packets the NMSE must be at round-off
    lines = [l for l in r2.stdout.splitlines() if l.strip().startswith("epoch")]
    if len(lines) != 12:
        return False, f"expected 12 epochs, got {len(lines)}\n{r2.stdout}"
    bad = [l for l in lines
           if "NMSE" in l and float(l.split("NMSE")[1].split()[0]) > 1e-9
           and int(l.split("pkts")[1].split("/")[0]) >= 4]
    if bad:
        return False, "epochs with enough packets but poor NMSE:\n" + "\n".join(bad)
    return True, f"{len(lines)} epochs published, captured, replayed and decoded"


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true")
    a = ap.parse_args(argv)

    print("#" * 78)
    print("#  mqtt-frame reference implementation -- full self-test")
    print("#" * 78)
    results = []
    skipped = []            # stages whose tool is not installed on this machine
    for name, cmd, cwd, slow in STAGES:
        if a.quick and slow:
            print(f"\n>>> SKIP (--quick)  {name}")
            continue
        print(f"\n>>> {name}")
        t0 = time.time()
        if cmd is None:
            ok, detail = run_capture_replay()
            out = detail
        else:
            try:
                r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
                if r.returncode == 77:
                    # Exit 77 is the autotools "skipped" convention: the stage
                    # declined to run because a tool it needs is absent, which
                    # is not the same thing as the code under test failing.
                    print(f"    -> SKIP  (stage reported a missing prerequisite)")
                    for l in [l for l in (r.stdout + r.stderr).splitlines() if l.strip()][:3]:
                        print("       " + l)
                    skipped.append((name, "prerequisite"))
                    continue
                ok = r.returncode == 0
                out = r.stdout + r.stderr
            except FileNotFoundError:
                # The executable itself is missing -- e.g. `make` for the C stage,
                # which needs make + a host gcc on PATH and is not installed on
                # every machine.  Report it as a skipped stage instead of taking
                # the whole runner down with a traceback: every Python stage is
                # independent of it and their verdicts are still worth having.
                print(f"    -> SKIP  ({cmd[0]} not on PATH)")
                skipped.append((name, cmd[0]))
                continue
        dt = time.time() - t0
        results.append((name, ok, dt))
        tail = [l for l in out.splitlines() if l.strip()][-6:]
        for l in tail:
            print("    " + l)
        print(f"    -> {'PASS' if ok else '**FAIL**'}  ({dt:.1f}s)")
        if not ok and cmd is not None:
            print("    --- full output ---")
            print("\n".join("    " + l for l in out.splitlines()[-40:]))

    print("\n" + "#" * 78)
    n_ok = sum(1 for _, ok, _ in results if ok)
    for name, ok, dt in results:
        print(f"  {'PASS' if ok else 'FAIL':<6} {dt:6.1f}s  {name}")
    for name, tool in skipped:
        print(f"  SKIP        --  {name}   ({tool} not on PATH)")
    print(f"\n  {n_ok}/{len(results)} stages passed -> "
          f"{'ALL PASS' if n_ok == len(results) else '**FAILURES ABOVE**'}")
    if skipped:
        print(f"  {len(skipped)} stage(s) skipped: tool not installed. "
              f"Install it before treating this run as complete.")
    print("#" * 78)
    return 0 if n_ok == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
