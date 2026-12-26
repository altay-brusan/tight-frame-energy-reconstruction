# `data/` — the ten signal families the error law is tested against

The paper derives one closed-form error law under an **isotropy assumption**:
that a block's direction, once its length is scaled out, is spread uniformly
over the sphere. Real signals are not isotropic. These ten families are how far
that assumption is pushed before the law is believed.

| | Families | What they are |
|---|---|---|
| `gaussian/` `white/` `smooth/` `step/` `ar1/` | five **synthetic** | generated from a seed; the control plus four shapes a sensor plausibly produces |
| `cwru/` | five **recorded** | third-party bearing vibration: normal, inner race, ball, outer race, and all pooled |

One folder here is not a signal family at all. `superseded-2026-08-14/` holds the
**voided bench round** — the encoder and radio records that 17 August replaced.
No number in the paper comes from it; it is kept because the live records name
those files when explaining why they were wrong, and a claim of that kind is only
checkable if the voided data still exists. See its own README.

## What the ten families establish

Two things, and they behave completely differently.

**Unbiasedness transfers exactly.** Averaged over erasure patterns, the estimate
departs from the block's own energy by 1.3e-15 to 2.0e-15 on *every* family —
machine precision — across families whose directional concentration differs by
six orders of magnitude and whose excess kurtosis differs by 28.6 units. It
holds because it follows from the tightness of the frame, not from how the
blocks are distributed.

**The error magnitude transfers only approximately, and by a bounded amount.**
Measured against the law at half loss:

| Family | Direction-eigenvalue ratio | Excess kurtosis | Gap vs the law at half loss |
|---|---|---|---|
| `gaussian` (control) | 1.22 | −0.019 | **+0.18 %** |
| `white` | 1.25 | −0.026 | −0.31 % |
| `smooth` | 6.08e6 | −0.009 | −4.93 % |
| `ar1` | 72.6 | −0.012 | −7.35 % |
| `step` | 249 | −0.018 | **−13.27 %** (worst) |
| `cwru` normal | 2.79e4 | −0.238 | −7.66 % |
| `cwru` ball | 955 | +6.40 | +0.53 % |
| `cwru` outer race | 212 | +16.4 | +2.36 % |
| `cwru` inner race | 671 | +9.43 | +6.95 % |
| `cwru` all pooled | 322 | +28.6 | +1.96 % |

About ten percent throughout, 13.3 percent at worst. And critically, what the
family changes is **one number, not a curve**: the ratio of measured to
predicted error is constant in the survivor count to one part in 10^15. The
*shape* of the law is a property of the frame; only its *scale* is a property
of the signal, and that scale is fixed by one calibration per installation.

The direction-eigenvalue ratio in the table is the thing to look at. 1.0 is
perfectly isotropic. `gaussian` sits at 1.22 by construction and is therefore
the control rather than a test; `smooth` reaches six million, and still the law
holds to five percent.

## Real versus generated, and why the distinction matters

`cwru/` is **recorded** third-party data with no stated licence. The `.mat`
files are not redistributed: `cwru/fetch.py` downloads them and checks each
against its recorded SHA-256.

The other five are **generated** from a seed. Files that a generator already
defines are normally a thing to avoid checking in, because two copies drift.
They are here because a reviewer auditing "ten signal families" should not have
to read Python to find out what `step` means, and because a picture of each one
answers the question faster than any prose. Drift is prevented mechanically:

```
py generate.py            rewrite every family, its preview and its README
py generate.py --check    verify, and exit 1 if anything moved
py generate.py --list     print the family table
```

`--check` does two independent things. It regenerates each array and compares it
byte for byte against the `.npz` on disk; and it recomputes the two pool
statistics that the shipped result JSONs record, comparing against those. The
second check is the one that matters — it ties these files to the **published
numbers**, not merely to the script that wrote them.

Every per-family README is generated too, and every number in one is read from
`../results/estimator-validation/results/*.json` rather than transcribed. An
earlier draft of `generate.py` carried those statistics as hand-typed literals,
got the trailing digits wrong, and failed its own check against correct data.

## How the pools are built

`generate.py` replays the draw sequence of
`../results/estimator-validation/claim3_parseval_validation.py` exactly, rather
than drawing the families independently. That order is load-bearing: a Gaussian
pool is drawn in **every** mode and then discarded in the non-Gaussian ones, so
that the random stream reaches the erasure-pattern draws in the same state
whatever the signal source is. That is what makes the comparison across families
paired — every family meets the same sequence of survivor sets.

Verified: the arrays in `gaussian/`, `white/` and `step/` are byte-identical to
the pools the validator itself builds at run time.

| | |
|---|---|
| block size | 16 samples |
| blocks per family | 4000 |
| main stream seed | 20260814 |
| corpus seed | 20260810 |
| generators | `../library/host/corpora.py`, and `numpy.random.default_rng` for the control |
