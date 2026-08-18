#!/usr/bin/env python3
"""
experiment_offline.py -- the paired A/B/C/D comparison, end to end, with no hardware.

WHAT IT DOES
------------
For every epoch it draws one signal from a seeded corpus, quantizes it once (shared
fidelity floor), runs all arms through THE SAME replayed loss pattern, reconstructs,
measures NMSE, and reports joules per signal delivered at a stated fidelity.  Energies
come from energy_model.py (parametric, placeholders); fidelities come from actually
encoding, dropping and decoding real bytes, not from a model.

That split is deliberate and must be preserved when the bench data arrives:
    FIDELITY  is computed here, exactly, from real packets -- and stays valid.
    ENERGY    is predicted here and MEASURED on the bench -- swap it in, rerun, done.
This is the "fidelity plane is free, energy plane is expensive" decomposition of
protocol/test_plan.md 2.3.

Arms implemented:
    A2         MQTT-SN QoS 1, ACK + retry (arq_sim.py).  Exact or undelivered.
    B          QoS 0 + tight frame.  Approximate, degrades smoothly.
    C-hard     QoS 0 + systematic Reed-Solomon.  Exact if >= k packets, else undelivered.
    C-partial  same encoder, systematic survivors exact + zero-order hold.
    D          QoS 0, no protection.  Surviving samples exact, missing held.
    E2         QoS 0 + packet repetition.

Every arm meets the identical drop schedule, so the comparison is paired and the
statistics can be paired too (test_plan.md 6.10, 7.3).

Run:
    python3 experiment_offline.py                        # full sweep + figure
    python3 experiment_offline.py --epochs 100 --p 0.2 --verbose
    python3 experiment_offline.py --signal smooth --quant-bits 8
"""

from __future__ import annotations

import argparse
import json
import os
from dataclasses import asdict

import numpy as np

from arq_sim import ArqConfig, simulate_run, summarise as arq_summarise
from drop_schedule import make_schedule
from energy_model import (ArmConfig, CrossoverModel, HardwareModel, PROFILES,
                          energy_fire_and_forget)
from framecodec import Frame, nmse, quantize_signal
from rs_baseline import (RSErasureCode, floats_to_packets, packets_to_floats, zoh_fill)
from wire import Dtype

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "out")


# ============================================================== signal corpus ===
def make_corpus(kind: str, n: int, n_epochs: int, seed: int = 20260810) -> np.ndarray:
    """Seeded signal corpus.  The choice of corpus CHANGES THE ANSWER, so it is a
    declared factor (test_plan.md 9.1), not an implementation detail.

    white   i.i.d. Gaussian.  The adversarial case for zero-order hold, and therefore
            the case most favourable to any redundancy scheme.  Do not report only this.
    smooth  low-pass random process (a plausible temperature/humidity trace).  Zero-order
            hold does WELL here, which is exactly why arm D and C-partial must be run on
            it: "just interpolate at the gateway" is a real objection.
    step    piecewise-constant with occasional jumps (an event-driven sensor).
    ar1     first-order autoregressive, rho = 0.9.
    """
    rs = np.random.default_rng(seed)
    if kind == "white":
        X = rs.standard_normal((n_epochs, n))
    elif kind == "smooth":
        X = rs.standard_normal((n_epochs, n + 32))
        k = np.hanning(17)
        k /= k.sum()
        X = np.array([np.convolve(row, k, mode="same")[16:16 + n] for row in X])
    elif kind == "step":
        X = np.zeros((n_epochs, n))
        for e in range(n_epochs):
            v = rs.standard_normal()
            for i in range(n):
                if rs.random() < 0.08:
                    v = rs.standard_normal()
                X[e, i] = v
    elif kind == "ar1":
        X = np.zeros((n_epochs, n))
        for e in range(n_epochs):
            v = rs.standard_normal()
            for i in range(n):
                v = 0.9 * v + np.sqrt(1 - 0.81) * rs.standard_normal()
                X[e, i] = v
    else:
        raise ValueError(f"unknown corpus {kind!r}")
    X = X / np.std(X)                       # unit RMS, so sigma_x = 1 as the model assumes
    return X.astype(np.float64)


# ================================================================= arm decoders =
def run_arm_B(fr: Frame, x_q: np.ndarray, alive_pkts: np.ndarray, dtype: int):
    """Encode -> quantize coefficients -> drop packets -> least-squares decode."""
    y = fr.encode(x_q)
    pkts, q_scale = fr.packetize(y, dtype=dtype, epoch=0)
    survivors = [p for j, p in enumerate(pkts) if alive_pkts[j]]
    y_rx, seen = fr.depacketize(survivors)
    x_hat, info = fr.decode(y_rx, seen)
    return x_hat, info


def run_arm_C(rs_code: RSErasureCode, codes: np.ndarray, scale: float,
              alive_pkts: np.ndarray, n: int, np_dtype: str, partial: bool):
    """Arm C ships the INTEGER QUANTIZER CODES, not dequantized reals.

    This distinction is load-bearing and easy to get wrong: casting a real-valued vector
    straight to int16 truncates it and destroys the signal, which would make arm C look
    catastrophic at zero loss.  Every arm quantizes x once with the same quantizer
    (test_plan.md 3.3); arm C then transmits those codes as exact bytes and the receiver
    multiplies by the shared scale.  The scale travels in the session header, once, and
    is charged to every arm equally.
    """
    data, per, valid = floats_to_packets(codes.astype(np.int64), rs_code.k, np_dtype)
    enc = rs_code.encode(data)
    recv = {j: enc[j] for j in range(rs_code.P) if alive_pkts[j]}
    if not partial:
        got, info = rs_code.decode_hard(recv, per)
        if got is None:
            return None, info
        return packets_to_floats(got, n, np_dtype, valid) * np.float32(scale), info
    got, mask, info = rs_code.decode_partial(recv, per)
    vals = packets_to_floats(got, n, np_dtype, valid) * np.float32(scale)
    per_samples = int(np.ceil(n / rs_code.k))
    valid_s = np.zeros(n, dtype=bool)
    for i in range(rs_code.k):
        if mask[i]:
            valid_s[i * per_samples:min((i + 1) * per_samples, n)] = True
    return zoh_fill(vals, valid_s), info


def run_arm_D(x_q: np.ndarray, alive_pkts: np.ndarray, P: int, n: int):
    per = int(np.ceil(n / P))
    valid = np.zeros(n, dtype=bool)
    for j in range(P):
        if alive_pkts[j]:
            valid[j * per:min((j + 1) * per, n)] = True
    return zoh_fill(np.asarray(x_q, np.float32), valid), {"n_survivors": int(valid.sum())}


def run_arm_E2(x_q: np.ndarray, alive_pkts: np.ndarray, P: int, n: int, R: int):
    base = max(P // R, 1)
    per = int(np.ceil(n / base))
    got = np.zeros(base, dtype=bool)
    for j in range(P):
        if alive_pkts[j]:
            got[j % base] = True
    valid = np.zeros(n, dtype=bool)
    for b in range(base):
        if got[b]:
            valid[b * per:min((b + 1) * per, n)] = True
    return zoh_fill(np.asarray(x_q, np.float32), valid), {"n_survivors": int(valid.sum())}


# ==================================================================== the run ===
def run_cell(fr: Frame, hw: HardwareModel, cfg: ArmConfig, corpus: np.ndarray,
             p_loss: float, *, quant_bits: int, model: str = "bernoulli",
             mean_burst: float = 5.0, seed: int = 20260810, verbose: bool = False):
    """One (loss rate x loss model) cell: every arm, every epoch, the same schedule."""
    n_epochs, n = corpus.shape
    sch = make_schedule(n_epochs, p_loss, P=cfg.P, model=model,
                        mean_burst=mean_burst, seed=seed)
    dtype = int(Dtype.I16 if quant_bits == 16 else Dtype.I8)
    np_dtype = "i2" if quant_bits == 16 else "i1"
    rs_code = RSErasureCode(cfg.P, cfg.rs_k)

    rows = []
    for e in range(n_epochs):
        x = corpus[e]
        x_q, codes, scale = quantize_signal(x, quant_bits)   # ONE quantizer, every arm
        alive = sch.alive_up(e)

        xb, ib = run_arm_B(fr, x_q, alive, dtype)
        xc, ic = run_arm_C(rs_code, codes, scale, alive, n, np_dtype, partial=False)
        xcp, _ = run_arm_C(rs_code, codes, scale, alive, n, np_dtype, partial=True)
        xd, _ = run_arm_D(x_q, alive, cfg.P, n)
        xe, _ = run_arm_E2(x_q, alive, cfg.P, n, cfg.rep_factor)

        rows.append({
            "epoch": e,
            "n_alive_pkts": int(alive.sum()),
            "kappa_B": ib["kappa"],
            "nmse_floor": nmse(x, x_q),
            "nmse_B": nmse(x, xb),
            "nmse_C": nmse(x, xc) if xc is not None else float("inf"),
            "nmse_C_partial": nmse(x, xcp),
            "nmse_D": nmse(x, xd),
            "nmse_E2": nmse(x, xe),
        })

    # ---- energies -------------------------------------------------------------
    cm = CrossoverModel(hw, cfg, fr)
    E = cm.energies(p_loss)
    arq_cfg = ArqConfig(n=n, bytes_per_sample=Dtype(dtype).nbytes,
                        fragments=cfg.arq_fragments,
                        max_retries=hw.max_retries, t_ack_timeout=hw.t_ack_timeout)
    arq = simulate_run(hw, arq_cfg, sch, n_epochs=n_epochs)
    for r, a in zip(rows, arq):
        r["nmse_A2"] = r["nmse_floor"] if a.delivered else float("inf")
        r["e_A2"] = a.e_total
        r["n_tx_A2"] = a.n_tx
        for arm in ("B", "C", "C_partial", "D", "E2"):
            r[f"e_{arm}"] = E[arm]["e_total"]
    return rows, sch


def aggregate(rows, taus=(1e-2, 1e-3, 1e-4)) -> dict:
    """Joules per signal delivered at fidelity tau -- the paper's primary metric."""
    arms = ("A2", "B", "C", "C_partial", "D", "E2")
    out = {"n_epochs": len(rows),
           "mean_alive_pkts": float(np.mean([r["n_alive_pkts"] for r in rows])),
           "median_nmse_floor": float(np.median([r["nmse_floor"] for r in rows])),
           "median_kappa_B": float(np.median([r["kappa_B"] for r in rows
                                              if np.isfinite(r["kappa_B"])] or [np.inf])),
           }
    floor = out["median_nmse_floor"]
    for arm in arms:
        E = float(sum(r[f"e_{arm}"] for r in rows))
        out[f"E_total_{arm}"] = E
        out[f"median_nmse_{arm}"] = float(np.median([r[f"nmse_{arm}"] for r in rows]))
        for tau in taus:
            key = f"J_{arm}_tau{tau:g}"
            if floor > tau:
                out[key] = float("nan")          # infeasible at this word length
                continue
            k = sum(1 for r in rows if r[f"nmse_{arm}"] <= tau)
            out[f"deliv_{arm}_tau{tau:g}"] = k / len(rows)
            out[key] = E / k if k else float("inf")
    return out


# ===================================================================== figure ===
def make_figure(sweep, taus, path, title):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    cols = {"A2": "#000000", "B": "#1f77b4", "C": "#d62728",
            "C_partial": "#ff9896", "D": "#7f7f7f", "E2": "#2ca02c"}
    fig, axes = plt.subplots(1, 3, figsize=(16, 4.8))
    ps = [s["p_loss"] * 100 for s in sweep]

    ax = axes[0]
    tau = taus[min(1, len(taus) - 1)]
    for arm in cols:
        ax.plot(ps, [s[f"J_{arm}_tau{tau:g}"] * 1e6 for s in sweep], "o-",
                color=cols[arm], ms=3.5, lw=1.7,
                ls="--" if arm == "C_partial" else "-", label=arm)
    ax.set_yscale("log")
    ax.set_xlabel("packet loss (%)")
    ax.set_ylabel(r"$\mu$J per signal delivered")
    ax.set_title(rf"primary metric, $\tau$ = {tau:g}")
    ax.grid(alpha=0.3, which="both"); ax.legend(fontsize=8)

    ax = axes[1]
    for arm in cols:
        ax.plot(ps, [s[f"deliv_{arm}_tau{tau:g}"] for s in sweep], "o-",
                color=cols[arm], ms=3.5, lw=1.7,
                ls="--" if arm == "C_partial" else "-", label=arm)
    ax.set_xlabel("packet loss (%)")
    ax.set_ylabel(rf"fraction of epochs with NMSE $\leq$ {tau:g}")
    ax.set_title("delivery at fidelity: the cliff vs the slope")
    ax.grid(alpha=0.3); ax.legend(fontsize=8)

    ax = axes[2]
    for arm in cols:
        ax.plot(ps, [max(s[f"median_nmse_{arm}"], 1e-12) for s in sweep], "o-",
                color=cols[arm], ms=3.5, lw=1.7,
                ls="--" if arm == "C_partial" else "-", label=arm)
    ax.axhline(sweep[0]["median_nmse_floor"], color="0.5", ls=":",
               label="quantization floor")
    ax.set_yscale("log")
    ax.set_xlabel("packet loss (%)")
    ax.set_ylabel("median NMSE")
    ax.set_title("graceful degradation, measured not asserted")
    ax.grid(alpha=0.3, which="both"); ax.legend(fontsize=8)

    fig.suptitle(title + "   [fidelity: MEASURED from real packets | "
                 "energy: PREDICTED from placeholder constants]", fontsize=10)
    fig.tight_layout(rect=(0, 0, 1, 0.92))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fig.savefig(path, dpi=150)
    plt.close(fig)
    return path


# ======================================================================= main ===
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--epochs", type=int, default=200)
    ap.add_argument("--signal", default="smooth",
                    choices=["white", "smooth", "step", "ar1"])
    ap.add_argument("--quant-bits", type=int, default=16, choices=[8, 16])
    ap.add_argument("--profile", default="lowpower_802154", choices=list(PROFILES))
    ap.add_argument("--rs-k", type=int, default=4)
    ap.add_argument("--arq-fragments", type=int, default=1)
    ap.add_argument("--model", default="bernoulli", choices=["bernoulli", "gilbert"])
    ap.add_argument("--mean-burst", type=float, default=5.0)
    ap.add_argument("--p", type=float, nargs="*",
                    default=[0.0, 0.05, 0.10, 0.20, 0.30, 0.40, 0.50])
    ap.add_argument("--tau", type=float, nargs="*", default=[1e-2, 1e-3, 1e-4])
    ap.add_argument("--seed", type=int, default=20260810)
    ap.add_argument("--out-dir", default=OUT)
    ap.add_argument("--no-plot", action="store_true")
    ap.add_argument("--verbose", action="store_true")
    a = ap.parse_args(argv)

    fr = Frame.load()
    hw = PROFILES[a.profile]
    hw.quant_bits = a.quant_bits
    cfg = ArmConfig(n=fr.n, P=fr.P, frame_m=fr.m, rs_k=a.rs_k,
                    dtype=int(Dtype.I16 if a.quant_bits == 16 else Dtype.I8),
                    arq_fragments=a.arq_fragments)
    corpus = make_corpus(a.signal, fr.n, a.epochs, seed=a.seed)

    print("=" * 92)
    print(f"OFFLINE PAIRED EXPERIMENT   corpus={a.signal}  n={fr.n}  m={fr.m}  P={fr.P}"
          f"  (P,k)=({cfg.P},{cfg.rs_k})  {a.quant_bits}-bit  {a.epochs} epochs/cell")
    print(f"  loss model = {a.model}"
          + (f" (mean burst {a.mean_burst})" if a.model == "gilbert" else "")
          + f"   frame = {fr.kind}, seed {fr.seed}")
    print("=" * 92)

    sweep = []
    for p in a.p:
        rows, sch = run_cell(fr, hw, cfg, corpus, p, quant_bits=a.quant_bits,
                             model=a.model, mean_burst=a.mean_burst, seed=a.seed)
        agg = aggregate(rows, tuple(a.tau))
        agg["p_loss"] = p
        agg["schedule_sha256"] = sch.sha256()
        sweep.append(agg)
        tau = a.tau[min(1, len(a.tau) - 1)]
        print(f"\n  loss = {p:5.0%}   mean surviving packets = "
              f"{agg['mean_alive_pkts']:.2f}/{cfg.P}   "
              f"median kappa(A_S) = {agg['median_kappa_B']:.3g}")
        print(f"    {'arm':<11}{'median NMSE':>13}{'deliv@tau':>11}{'uJ/delivered':>15}")
        for arm in ("A2", "B", "C", "C_partial", "D", "E2"):
            j = agg[f"J_{arm}_tau{tau:g}"]
            d = agg.get(f"deliv_{arm}_tau{tau:g}", float("nan"))
            js = f"{j*1e6:15.2f}" if np.isfinite(j) else f"{'inf':>15}"
            print(f"    {arm:<11}{agg[f'median_nmse_{arm}']:>13.3e}{d:>11.2%}{js}")

    os.makedirs(a.out_dir, exist_ok=True)
    tag = f"{a.signal}_{a.quant_bits}bit_{a.model}"
    jpath = os.path.join(a.out_dir, f"offline_{tag}.json")
    with open(jpath, "w") as fh:
        json.dump({"config": {"signal": a.signal, "quant_bits": a.quant_bits,
                              "epochs": a.epochs, "model": a.model,
                              "mean_burst": a.mean_burst, "seed": a.seed,
                              "frame": {"kind": fr.kind, "m": fr.m, "n": fr.n,
                                        "P": fr.P, "seed": fr.seed},
                              "rs_k": a.rs_k, "arq_fragments": a.arq_fragments,
                              "hw_profile": hw.name,
                              "hw_constants_are_placeholders": True},
                   "sweep": sweep}, fh, indent=2, default=float)
    print(f"\n  results -> {jpath}")

    if not a.no_plot:
        p = make_figure(sweep, a.tau,
                        os.path.join(a.out_dir, f"offline_{tag}.png"),
                        f"{a.signal} corpus, {a.quant_bits}-bit, {a.model} loss")
        print(f"  figure  -> {p}")

    # ---- the honest verdict ---------------------------------------------------
    tau = a.tau[min(1, len(a.tau) - 1)]
    print("\n  " + "-" * 88)
    print(f"  VERDICT at tau = {tau:g} (read this before believing anything above)")
    for s in sweep:
        best = min(("A2", "B", "C", "C_partial", "D", "E2"),
                   key=lambda k: s[f"J_{k}_tau{tau:g}"]
                   if np.isfinite(s[f"J_{k}_tau{tau:g}"]) else np.inf)
        jb, jc = s[f"J_B_tau{tau:g}"], s[f"J_C_tau{tau:g}"]
        if np.isfinite(jb) and np.isfinite(jc) and jc > 0:
            rel = f"{jb / jc:.3f}"
        else:
            rel = "n/a"
        print(f"    loss {s['p_loss']:5.0%}: cheapest = {best:<10}"
              f" frame/RS energy ratio = {rel:>7}"
              f"   deliv B {s.get(f'deliv_B_tau{tau:g}', float('nan')):.1%}"
              f" vs C {s.get(f'deliv_C_tau{tau:g}', float('nan')):.1%}")
    print("  " + "-" * 88)
    print("  If C beats B everywhere on this metric, that is the expected outcome and the")
    print("  paper must report it: RS is MDS-optimal on rate.  The frame arm's case rests")
    print("  on the OTHER axes -- coefficient quantization (--quant-bits 8), encoder cost")
    print("  on an FPU-less MCU (see README 'Encoder cost'), degradation past threshold")
    print("  (the middle panel of the figure), and decode-free statistics.  Run those.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
