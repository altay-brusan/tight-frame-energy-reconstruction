#!/usr/bin/env python3
"""
generate.py -- materialise the five synthetic signal families as data files.

Artifact component: code/data/.

WHY THESE FILES EXIST AT ALL.  Unlike data/cwru/, which is recorded third-party
data that could not be regenerated if lost, these five families are produced
from a seed by a few lines of numpy. Writing them to disk therefore creates a
SECOND copy of something a generator already defines, which is normally a thing
to avoid: two copies drift.

They are here because the paper tests one error law against ten signal
families, five synthetic and five recorded, and only the recorded half was
visible in the tree. Anyone auditing the claim had to read Python to find out
what "step" or "ar1" actually means. Now each family is a file you can load, a
picture you can look at, and a README that says what it is and how it behaved.

DRIFT IS PREVENTED THE SAME WAY THE FIRMWARE PREVENTS IT.

    py generate.py            (re)write every family
    py generate.py --check    verify what is on disk, and exit 1 if it moved
    py generate.py --list     print the family table

--check does two independent things. It regenerates each array and compares it
byte for byte with the .npz on disk; and it recomputes the two pool statistics
that the shipped result JSONs record -- the direction-eigenvalue ratio and the
excess kurtosis -- and compares those too. The second check is the one that
matters: it ties these files to the published numbers rather than merely to
this script. If someone changes a seed or a generator, --check fails and names
the family.

WHAT IS REPLAYED.  claim3_parseval_validation.py draws its blocks in a fixed
order, and the order is load-bearing: a Gaussian pool is drawn in EVERY mode and
then discarded in the non-Gaussian ones, so that the random stream reaches the
erasure-pattern draws in the same state whatever the signal source is. That is
what makes the family comparison paired. This script reproduces that sequence
exactly -- see _replay() -- rather than drawing the families independently.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import sys

import numpy as np

HERE = pathlib.Path(__file__).resolve().parent          # <artifact root>/data
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "library" / "host"))
from corpora import make_corpus                          # noqa: E402

# Every constant below is copied from claim3_parseval_validation.py. They are
# duplicated rather than imported because that script runs a full validation on
# import; --check is what keeps the two in step.
N = 16                      # samples per block
N_SIGNALS = 4000            # blocks per family
MAIN_SEED = 20260814        # the main stream, which decides the Gaussian pool
SANITY_DRAW = 2000          # the Parseval sanity draw made before it
CORPUS_SEED = 20260810      # make_corpus default, used by the published runs

FAMILIES = [
    ("gaussian", "isotropic Gaussian control",
     "i.i.d. N(0, I). The one family that satisfies the isotropy assumption "
     "the error law is derived under, so it is the control rather than a test."),
    ("white", "i.i.d. Gaussian, unit RMS",
     "The same shape as the control, but drawn through the transport corpus "
     "and rescaled to unit RMS. The adversarial case for zero-order hold."),
    ("smooth", "low-pass random process",
     "A plausible temperature or humidity trace. Zero-order hold does well "
     "here, which is exactly why it must be reported."),
    ("step", "piecewise-constant with jumps",
     "An event-driven sensor. Long constant runs make the block direction "
     "concentrate hard, and this is the family the error law fits worst."),
    ("ar1", "first-order autoregressive, rho = 0.9",
     "Correlated but always moving. The middle case between smooth and white."),
]

# The published statistics are READ from the shipped result JSONs, never copied
# in here. An earlier version of this file carried them as literals and got them
# wrong -- transcribed from a four-significant-figure printout with the trailing
# digits invented, which made --check fail against correct data. A number that
# has one authoritative home should be read from it.
RESULTS = ROOT / "results" / "estimator-validation" / "results"
JSON_OF = {
    "gaussian": "claim3_parseval_results.json",
    "white":    "claim3_parseval_results_corpus_white.json",
    "smooth":   "claim3_parseval_results_corpus_smooth.json",
    "step":     "claim3_parseval_results_corpus_step.json",
    "ar1":      "claim3_parseval_results_corpus_ar1.json",
}


def published(family):
    """(dir_eig_ratio, kurtosis_excess, signed gap vs the law at half loss)."""
    with open(RESULTS / JSON_OF[family], encoding="utf-8") as fh:
        d = json.load(fh)
    pool = d["signal_source"]["pool"]
    return (pool["dir_eig_ratio"], pool["kurtosis_excess"],
            100.0 * d["family_summary"]["rrms_signed_gap_s16"])


def _replay(family):
    """Reproduce one family exactly as claim3_parseval_validation.py sees it."""
    rng = np.random.default_rng(MAIN_SEED)
    rng.normal(size=(N, SANITY_DRAW))          # the Parseval sanity draw
    x_iso = rng.normal(size=(N, N_SIGNALS))    # drawn in every mode, kept only here
    if family == "gaussian":
        X = x_iso
    else:
        X = make_corpus(family, N, N_SIGNALS, seed=CORPUS_SEED).T
    X = np.ascontiguousarray(X, dtype=float)
    # drop_zero_energy() and take() are no-ops for these five: every block has
    # energy and every pool is already exactly N_SIGNALS wide. Asserted, not
    # assumed, so that a change to the generators cannot slip past silently.
    energy = np.sum(X ** 2, axis=0)
    assert X.shape == (N, N_SIGNALS), "%s: pool is %s" % (family, (X.shape,))
    assert np.all(energy > 0), "%s: a zero-energy block would be dropped" % family
    return X


def _stats(X):
    """The two pool statistics the shipped result JSONs record."""
    U = X / np.sqrt(np.sum(X ** 2, axis=0))
    ev = np.linalg.eigvalsh(U @ U.T / X.shape[1])
    return (float(ev.max() / ev.min()),
            float(np.mean(X ** 4) / np.mean(X ** 2) ** 2 - 3.0))


def _preview(X, family, blurb, path):
    """Four example blocks and the pool's direction spectrum, at a glance."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    INK, MUTED, GRID = "#202124", "#5f6368", "#dcdfe3"
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(9.0, 2.9),
                                   gridspec_kw={"width_ratios": [1.7, 1]})
    for k in range(4):
        ax1.plot(X[:, k], marker="o", ms=2.6, lw=1.1, alpha=0.85)
    ax1.set_title("four blocks of %d samples" % N, fontsize=9, color=INK)
    ax1.set_xlabel("sample within the block", fontsize=8)
    ax1.set_ylabel("amplitude", fontsize=8)

    U = X / np.sqrt(np.sum(X ** 2, axis=0))
    ev = np.sort(np.linalg.eigvalsh(U @ U.T / X.shape[1]))[::-1] * N
    ax2.semilogy(range(1, N + 1), ev, marker="o", ms=3, lw=1.1, color="#1a56db")
    ax2.axhline(1.0, color=MUTED, lw=0.9, ls="--")
    ax2.set_title("direction spectrum (flat = isotropic)", fontsize=9, color=INK)
    ax2.set_xlabel("eigenvalue index", fontsize=8)
    ax2.set_ylabel(r"$n \cdot \lambda$", fontsize=8)

    for ax in (ax1, ax2):
        ax.grid(True, color=GRID, lw=0.6)
        ax.set_axisbelow(True)
        ax.tick_params(labelsize=7, colors=MUTED)
        for s in ax.spines.values():
            s.set_color(GRID)
    fig.suptitle("%s — %s" % (family, blurb), fontsize=10, color=INK, y=1.02)
    fig.tight_layout()
    fig.savefig(path, dpi=150, bbox_inches="tight")
    plt.close(fig)


def _readme(family, blurb, note, X, ratio, kurt, gap, path):
    """Write the family's README. Every number is READ from the shipped result
    JSON or computed from the array here -- none is transcribed by hand."""
    rms = float(np.sqrt(np.mean(X ** 2)))
    amin, amax = float(X.min()), float(X.max())
    iso = "yes" if ratio < 2 else "no"
    text = """# `data/{fam}/` — {blurb}

{note}

One of the **five synthetic families** the paper tests its error law against,
alongside the five recorded bearing conditions in `../cwru/`. Ten families in
total, one law.

![preview](preview.png)

*Left: four example blocks. Right: the direction spectrum of the whole pool —
flat at 1.0 means isotropic, and the further it departs the harder this family
is on a law derived under isotropy.*

## The file

`{fam}.npz`, one array plus its metadata.

| | |
|---|---|
| `blocks` | {n} x {cnt} float64 — {cnt} blocks of {n} samples, one per column |
| RMS | {rms:.4f} |
| range | {amin:+.3f} to {amax:+.3f} |
| isotropic? | **{iso}** — direction-eigenvalue ratio {ratio:.4g} (1.0 would be perfectly isotropic) |
| excess kurtosis | {kurt:+.4f} |

```python
import numpy as np
X = np.load("{fam}.npz")["blocks"]      # (16, 4000)
```

## How it behaved in the paper

At half loss — 16 of 32 coefficients surviving — the measured error departs
from the closed-form law by **{gap:+.2f} percent**.

Unbiasedness holds to machine precision here regardless, because it follows
from the tightness of the frame and not from how the blocks are distributed.
What the family changes is the *scale* of the error, never its shape: the ratio
of measured to predicted error is constant in the survivor count to one part in
10^15. That is the finding these ten families exist to establish.

## Provenance — and why it is not just a data file

Generated, not recorded. It is written by `../generate.py`, which replays the
exact draw sequence of
`../../results/estimator-validation/claim3_parseval_validation.py`, including a
Gaussian pool that script draws in every mode and discards in most, so that all
families meet the same sequence of erasure patterns and the comparison is
paired.

```
py ../generate.py --check     # regenerate and compare, exit 1 if it moved
```

`--check` also recomputes the two statistics above and compares them against
`../../results/estimator-validation/results/{js}`, so this file is tied to the
published numbers rather than merely to the script that wrote it.
""".format(fam=family, blurb=blurb, note=note, n=N, cnt=X.shape[1], rms=rms,
           amin=amin, amax=amax, iso=iso, ratio=ratio, kurt=kurt, gap=gap,
           js=JSON_OF[family])
    with open(path, "w", encoding="utf-8", newline=chr(10)) as fh:
        fh.write(text)


def main():
    ap = argparse.ArgumentParser(description="materialise the synthetic signal families")
    ap.add_argument("--check", action="store_true", help="verify, write nothing")
    ap.add_argument("--list", action="store_true", help="print the family table")
    ap.add_argument("--no-preview", action="store_true", help="skip the PNGs")
    args = ap.parse_args()

    if args.list:
        for name, blurb, _ in FAMILIES:
            print("%-10s %s" % (name, blurb))
        return 0

    problems = []
    for name, blurb, note in FAMILIES:
        X = _replay(name)
        ratio, kurt = _stats(X)
        want_ratio, want_kurt, _gap = published(name)
        # Tolerances are for the last bits of float arithmetic, not for drift:
        # a changed seed or generator moves these by orders of magnitude.
        if not np.isclose(ratio, want_ratio, rtol=1e-9):
            problems.append("%s: dir_eig_ratio %.12g, published %.12g"
                            % (name, ratio, want_ratio))
        if not np.isclose(kurt, want_kurt, rtol=1e-9, atol=1e-12):
            problems.append("%s: kurtosis_excess %.12g, published %.12g"
                            % (name, kurt, want_kurt))

        out = HERE / name
        npz = out / ("%s.npz" % name)
        if args.check:
            if not npz.exists():
                problems.append("%s: missing %s" % (name, npz.name))
                continue
            on_disk = np.load(npz)["blocks"]
            if on_disk.shape != X.shape or not np.array_equal(on_disk, X):
                problems.append("%s: %s does not match the generator" % (name, npz.name))
        else:
            out.mkdir(parents=True, exist_ok=True)
            np.savez_compressed(
                npz, blocks=X,
                family=name, n=N, n_blocks=N_SIGNALS,
                main_seed=MAIN_SEED, corpus_seed=CORPUS_SEED,
                dir_eig_ratio=ratio, kurtosis_excess=kurt,
                generator=("code/library/host/corpora.make_corpus" if name != "gaussian"
                           else "numpy.random.default_rng(20260814).normal"),
            )
            if not args.no_preview:
                _preview(X, name, blurb, out / "preview.png")
            _readme(name, blurb, note, X, ratio, kurt, _gap, out / "README.md")
            digest = hashlib.sha256(X.tobytes()).hexdigest()[:16]
            print("%-10s %s  sha256:%s  dir_eig %.4g  kurt %+.4f"
                  % (name, X.shape, digest, ratio, kurt))

    if problems:
        print("\nFAIL -- the materialised families no longer match:")
        for p in problems:
            print("  " + p)
        print("\nIf a generator changed on purpose, re-run `py generate.py`, then\n"
              "re-run the affected validations so the published JSONs agree again.")
        return 1

    print("\nOK -- five families match the generator and the published statistics."
          if args.check else "\nwrote five families")
    return 0


if __name__ == "__main__":
    sys.exit(main())
