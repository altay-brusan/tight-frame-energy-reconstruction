#!/usr/bin/env python3
"""
drop_schedule.py -- seeded, replayable packet-loss schedules.

WHY THIS FILE IS THE MOST IMPORTANT ONE IN host/
------------------------------------------------
The comparison between arms A, B, C and D is only meaningful if every arm meets THE SAME
loss.  If arm A is run under one random realisation and arm B under another, the
difference between them contains the difference between two loss samples, and at 30 or 50
epochs per cell that difference is not small.  The design in protocol/test_plan.md 4.1 is
therefore PAIRED: one schedule S[epoch][packet] is generated once, written to disk with
its seed and SHA-256, and REPLAYED identically for every arm.  Statistical analysis is
then paired (per-epoch differences), which also removes signal-to-signal variance.

Requirements this file implements, from test_plan.md 4.1:
  1. drop decisions are indexed by (epoch, packet_index), never by arrival order, so an
     arm that sends a different number of packets still meets the same pattern;
  2. uplink and downlink schedules come from DIFFERENT seeds, so lost-data and lost-ACK
     retransmissions are both exercised and can be separated in the analysis;
  3. the generator is a named, reproducible PRNG -- numpy Generator(PCG64(seed));
  4. schedules are saved with seed, numpy version and SHA-256 in a sidecar manifest;
  5. the Gilbert-Elliott chain RUNS ACROSS EPOCH BOUNDARIES, because bursts that straddle
     epochs are physically real and excluding them would understate burst damage.

P IS HELD AT 8 FOR EVERY ARM (test_plan.md 1.4).  Arms that would naturally send a
different number of packets index into the same schedule by `j mod P`.  That is what
makes "the same loss pattern" well defined across arms.

CLI
---
  python3 drop_schedule.py --make --epochs 200 --p 0.2 --out sched_p20.npz
  python3 drop_schedule.py --make --model gilbert --mean-burst 5 --p 0.2 --out g.npz
  python3 drop_schedule.py --verify sched_p20.npz
  python3 drop_schedule.py --sweep --epochs 200 --out-dir schedules/
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from dataclasses import dataclass, asdict

import numpy as np

DEFAULT_P_PACKETS = 8
UPLINK_SEED_BASE = 20260810
DOWNLINK_SEED_OFFSET = 0xD0_D0_D0   # different stream, same provenance


# ============================================================== construction ====
def bernoulli_schedule(seed: int, n_epochs: int, P: int, p: float) -> np.ndarray:
    """S[e, j] = 1 iff packet j of epoch e is dropped.  i.i.d. Bernoulli(p)."""
    g = np.random.Generator(np.random.PCG64(seed))
    return (g.random((n_epochs, P)) < p).astype(np.uint8)


def gilbert_schedule(seed: int, n_epochs: int, P: int,
                     p_gb: float, p_bg: float,
                     loss_bad: float = 1.0, loss_good: float = 0.0) -> np.ndarray:
    """Two-state Gilbert-Elliott chain, packet-indexed, running ACROSS epochs.

    p_gb = P(good -> bad) per packet, p_bg = P(bad -> good) per packet.
    Steady-state bad fraction = p_gb / (p_gb + p_bg); mean burst length = 1 / p_bg.
    The chain state is NOT reset at an epoch boundary -- see the module docstring.
    """
    g = np.random.Generator(np.random.PCG64(seed))
    S = np.zeros((n_epochs, P), dtype=np.uint8)
    bad = False
    for e in range(n_epochs):
        for j in range(P):
            S[e, j] = 1 if g.random() < (loss_bad if bad else loss_good) else 0
            bad = (g.random() > p_bg) if bad else (g.random() < p_gb)
    return S


def gilbert_params_for(mean_loss: float, mean_burst: float):
    """Solve for (p_gb, p_bg) giving a target mean loss and mean burst length.

    With loss_bad = 1 and loss_good = 0 the mean loss equals the stationary bad
    probability pi_b = p_gb/(p_gb+p_bg), and the mean burst length is 1/p_bg.  So
        p_bg = 1/mean_burst,   p_gb = p_bg * pi_b/(1-pi_b).
    Returned so the paper can state the parameters rather than the knob settings.
    """
    if not (0.0 < mean_loss < 1.0):
        raise ValueError("mean_loss must be in (0,1)")
    if mean_burst < 1.0:
        raise ValueError("mean_burst must be >= 1")
    p_bg = 1.0 / mean_burst
    p_gb = p_bg * mean_loss / (1.0 - mean_loss)
    if p_gb >= 1.0:
        raise ValueError(f"infeasible: mean_loss={mean_loss} with mean_burst={mean_burst}")
    return p_gb, p_bg


# =================================================================== container ==
@dataclass
class Schedule:
    S_up: np.ndarray        # (n_epochs, P) uint8, 1 = dropped, uplink
    S_dn: np.ndarray        # (n_epochs, P) uint8, downlink (ACKs); independent seed
    meta: dict

    @property
    def n_epochs(self) -> int: return int(self.S_up.shape[0])

    @property
    def P(self) -> int: return int(self.S_up.shape[1])

    def alive_up(self, epoch: int, n_packets: int | None = None) -> np.ndarray:
        """Boolean survivor mask for the uplink packets of one epoch.

        An arm sending n_packets != P indexes by j mod P (test_plan.md 4.1 item 3).
        """
        P = self.P
        k = P if n_packets is None else n_packets
        return np.array([self.S_up[epoch % self.n_epochs, j % P] == 0
                         for j in range(k)], dtype=bool)

    def alive_dn(self, epoch: int, n_packets: int | None = None) -> np.ndarray:
        P = self.P
        k = P if n_packets is None else n_packets
        return np.array([self.S_dn[epoch % self.n_epochs, j % P] == 0
                         for j in range(k)], dtype=bool)

    # -------- persistence -------------------------------------------------
    def sha256(self) -> str:
        h = hashlib.sha256()
        h.update(self.S_up.tobytes(order="C"))
        h.update(self.S_dn.tobytes(order="C"))
        return h.hexdigest()

    def save(self, path: str) -> str:
        meta = dict(self.meta)
        meta["sha256"] = self.sha256()
        meta["numpy_version"] = np.__version__
        np.savez_compressed(path, S_up=self.S_up, S_dn=self.S_dn,
                            meta=np.array(json.dumps(meta)))
        with open(os.path.splitext(path)[0] + ".manifest.json", "w") as fh:
            json.dump(meta, fh, indent=2)
        return meta["sha256"]

    @staticmethod
    def load(path: str) -> "Schedule":
        d = np.load(path, allow_pickle=False)
        meta = json.loads(str(d["meta"]))
        sch = Schedule(S_up=d["S_up"], S_dn=d["S_dn"], meta=meta)
        if "sha256" in meta and sch.sha256() != meta["sha256"]:
            raise ValueError(f"{path}: SHA-256 mismatch -- the schedule has been altered")
        return sch

    # -------- reporting ---------------------------------------------------
    def summary(self) -> dict:
        up = self.S_up
        runs = _run_lengths(up.reshape(-1))
        return {
            "n_epochs": self.n_epochs, "P": self.P,
            "measured_loss_up": float(up.mean()),
            "measured_loss_dn": float(self.S_dn.mean()),
            "target_loss": self.meta.get("p"),
            "model": self.meta.get("model"),
            "mean_burst_measured": float(np.mean(runs)) if len(runs) else 0.0,
            "max_burst_measured": int(np.max(runs)) if len(runs) else 0,
            "epochs_with_ge4_survivors": int(np.sum((self.P - up.sum(1)) >= 4)),
            "sha256": self.sha256(),
        }


def _run_lengths(v: np.ndarray) -> np.ndarray:
    """Lengths of maximal runs of 1s in a 0/1 vector."""
    v = np.asarray(v).astype(np.int8)
    if v.size == 0 or v.max() == 0:
        return np.array([], dtype=int)
    d = np.diff(np.concatenate(([0], v, [0])))
    return np.flatnonzero(d == -1) - np.flatnonzero(d == 1)


# ================================================================== factory =====
def make_schedule(n_epochs: int, p: float, *, P: int = DEFAULT_P_PACKETS,
                  model: str = "bernoulli", mean_burst: float = 5.0,
                  seed: int = UPLINK_SEED_BASE,
                  downlink_p: float | None = None) -> Schedule:
    """Build a paired uplink/downlink schedule.

    downlink_p defaults to p (a symmetric channel).  Set it to 0.0 to isolate the cost of
    lost DATA from the cost of lost ACKs -- the two produce the same retransmission in arm
    A but for different reasons, and the paper should be able to separate them.
    """
    dn_p = p if downlink_p is None else downlink_p
    if model == "bernoulli":
        S_up = bernoulli_schedule(seed, n_epochs, P, p)
        S_dn = bernoulli_schedule(seed + DOWNLINK_SEED_OFFSET, n_epochs, P, dn_p)
        params = {"p": p, "downlink_p": dn_p}
    elif model == "gilbert":
        p_gb, p_bg = gilbert_params_for(max(p, 1e-6), mean_burst)
        S_up = gilbert_schedule(seed, n_epochs, P, p_gb, p_bg)
        if dn_p <= 0:
            S_dn = np.zeros_like(S_up)
        else:
            q_gb, q_bg = gilbert_params_for(max(dn_p, 1e-6), mean_burst)
            S_dn = gilbert_schedule(seed + DOWNLINK_SEED_OFFSET, n_epochs, P, q_gb, q_bg)
        params = {"p": p, "downlink_p": dn_p, "mean_burst": mean_burst,
                  "p_good_to_bad": p_gb, "p_bad_to_good": p_bg}
    else:
        raise ValueError(f"unknown loss model {model!r}")

    meta = {"model": model, "seed": seed,
            "downlink_seed": seed + DOWNLINK_SEED_OFFSET,
            "n_epochs": n_epochs, "P": P, "generator": "numpy PCG64", **params}
    return Schedule(S_up=S_up, S_dn=S_dn, meta=meta)


# ===================================================================== CLI ======
def _cmd_make(a):
    sch = make_schedule(a.epochs, a.p, P=a.P, model=a.model,
                        mean_burst=a.mean_burst, seed=a.seed,
                        downlink_p=a.downlink_p)
    sha = sch.save(a.out)
    s = sch.summary()
    print(f"wrote {a.out}")
    for k, v in s.items():
        print(f"  {k:28s} {v}")
    print(f"  manifest -> {os.path.splitext(a.out)[0]}.manifest.json")
    return sha


def _cmd_sweep(a):
    os.makedirs(a.out_dir, exist_ok=True)
    rows = []
    for p in [0.0, 0.05, 0.10, 0.20, 0.30, 0.40, 0.50]:
        for model, burst in [("bernoulli", 0.0), ("gilbert", 2.0),
                             ("gilbert", 5.0), ("gilbert", 10.0)]:
            if p == 0.0 and model == "gilbert":
                continue
            tag = (f"p{int(p*100):02d}_bernoulli" if model == "bernoulli"
                   else f"p{int(p*100):02d}_gilbert_b{int(burst)}")
            path = os.path.join(a.out_dir, tag + ".npz")
            if p == 0.0:
                sch = Schedule(np.zeros((a.epochs, a.P), np.uint8),
                               np.zeros((a.epochs, a.P), np.uint8),
                               {"model": "none", "p": 0.0, "seed": a.seed,
                                "n_epochs": a.epochs, "P": a.P})
            else:
                sch = make_schedule(a.epochs, p, P=a.P, model=model,
                                    mean_burst=max(burst, 1.0), seed=a.seed)
            sch.save(path)
            s = sch.summary()
            rows.append((tag, s["measured_loss_up"], s["mean_burst_measured"],
                         s["max_burst_measured"], s["epochs_with_ge4_survivors"]))
    print(f"{'schedule':<28}{'loss':>8}{'meanburst':>11}{'maxburst':>10}"
          f"{'epochs s>=4':>13}")
    for r in rows:
        print(f"{r[0]:<28}{r[1]:>8.3f}{r[2]:>11.2f}{r[3]:>10d}{r[4]:>13d}")
    print(f"\n{len(rows)} schedules in {a.out_dir}/  "
          "-- commit these with the dataset (test_plan.md 4.1 item 4)")


def _cmd_verify(a):
    sch = Schedule.load(a.verify)
    print(json.dumps(sch.summary(), indent=2))
    print("\nSHA-256 verified on load: the schedule matches its manifest.")


def _selftest():
    """Determinism, replay identity, and the pairing property."""
    ok = True

    a1 = make_schedule(50, 0.2, seed=1234)
    a2 = make_schedule(50, 0.2, seed=1234)
    same = np.array_equal(a1.S_up, a2.S_up) and np.array_equal(a1.S_dn, a2.S_dn)
    print(f"  determinism (same seed -> same schedule)          : {'PASS' if same else 'FAIL'}")
    ok &= same

    b = make_schedule(50, 0.2, seed=1235)
    diff = not np.array_equal(a1.S_up, b.S_up)
    print(f"  seed sensitivity (different seed -> different)    : {'PASS' if diff else 'FAIL'}")
    ok &= diff

    indep = not np.array_equal(a1.S_up, a1.S_dn)
    print(f"  uplink and downlink are independent streams       : {'PASS' if indep else 'FAIL'}")
    ok &= indep

    # replay identity: two "arms" reading the same schedule see identical masks
    m1 = [a1.alive_up(e) for e in range(50)]
    m2 = [a1.alive_up(e) for e in range(50)]
    rep = all(np.array_equal(u, v) for u, v in zip(m1, m2))
    print(f"  replay identity across arms                       : {'PASS' if rep else 'FAIL'}")
    ok &= rep

    # arms with fewer packets index by j mod P and still agree on the shared prefix
    short = a1.alive_up(3, n_packets=4)
    agree = np.array_equal(short, a1.alive_up(3)[:4])
    print(f"  j mod P indexing for arms with fewer packets      : {'PASS' if agree else 'FAIL'}")
    ok &= agree

    # loss rate accuracy
    big = make_schedule(4000, 0.3, seed=99)
    err = abs(big.S_up.mean() - 0.3)
    print(f"  Bernoulli rate accuracy (|meas - 0.30| = {err:.4f})   : "
          f"{'PASS' if err < 0.02 else 'FAIL'}")
    ok &= err < 0.02

    # Gilbert burstiness really is burstier at the same mean loss
    gb = make_schedule(4000, 0.3, model="gilbert", mean_burst=5.0, seed=99)
    r_i = _run_lengths(big.S_up.reshape(-1)).mean()
    r_g = _run_lengths(gb.S_up.reshape(-1)).mean()
    err_g = abs(gb.S_up.mean() - 0.3)
    burstier = r_g > 1.8 * r_i and err_g < 0.05
    print(f"  Gilbert: mean burst {r_g:.2f} vs i.i.d. {r_i:.2f}, "
          f"loss {gb.S_up.mean():.3f}     : {'PASS' if burstier else 'FAIL'}")
    ok &= burstier

    # variance inflation of the survivor count -- the reason bursty loss hurts frames
    s_i = (big.P - big.S_up.sum(1))
    s_g = (gb.P - gb.S_up.sum(1))
    infl = s_g.var() / max(s_i.var(), 1e-12)
    print(f"  survivor-count variance inflation, bursty/i.i.d.  : {infl:.2f}x "
          f"(expected > 1; this is why C fails hard under bursts)")

    # round-trip through disk, including the SHA-256 guard
    tmp = "/tmp/_sched_selftest.npz"
    a1.save(tmp)
    c = Schedule.load(tmp)
    rt = np.array_equal(a1.S_up, c.S_up) and np.array_equal(a1.S_dn, c.S_dn)
    print(f"  save/load round-trip with SHA-256 guard           : {'PASS' if rt else 'FAIL'}")
    ok &= rt

    tampered = Schedule(c.S_up.copy(), c.S_dn, c.meta)
    tampered.S_up[0, 0] ^= 1
    np.savez_compressed(tmp, S_up=tampered.S_up, S_dn=tampered.S_dn,
                        meta=np.array(json.dumps(c.meta)))
    try:
        Schedule.load(tmp)
        caught = False
    except ValueError:
        caught = True
    print(f"  tampering is detected on load                     : {'PASS' if caught else 'FAIL'}")
    ok &= caught
    os.remove(tmp)
    return ok


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--make", action="store_true")
    ap.add_argument("--sweep", action="store_true")
    ap.add_argument("--verify", metavar="FILE")
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--epochs", type=int, default=200)
    ap.add_argument("--p", type=float, default=0.2)
    ap.add_argument("--downlink-p", type=float, default=None)
    ap.add_argument("--P", type=int, default=DEFAULT_P_PACKETS)
    ap.add_argument("--model", default="bernoulli", choices=["bernoulli", "gilbert"])
    ap.add_argument("--mean-burst", type=float, default=5.0)
    ap.add_argument("--seed", type=int, default=UPLINK_SEED_BASE)
    ap.add_argument("--out", default="schedule.npz")
    ap.add_argument("--out-dir", default="schedules")
    a = ap.parse_args(argv)

    if a.self_test:
        print("drop_schedule self-test")
        ok = _selftest()
        print(f"\n{'PASS' if ok else '**FAIL**'}")
        return 0 if ok else 1
    if a.verify:
        _cmd_verify(a); return 0
    if a.sweep:
        _cmd_sweep(a); return 0
    if a.make:
        _cmd_make(a); return 0
    ap.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
