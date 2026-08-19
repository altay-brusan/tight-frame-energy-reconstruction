# `data/ar1/` — first-order autoregressive, rho = 0.9

Correlated but always moving. The middle case between smooth and white.

One of the **five synthetic families** the paper tests its error law against,
alongside the five recorded bearing conditions in `../cwru/`. Ten families in
total, one law.

![preview](preview.png)

*Left: four example blocks. Right: the direction spectrum of the whole pool —
flat at 1.0 means isotropic, and the further it departs the harder this family
is on a law derived under isotropy.*

## The file

`ar1.npz`, one array plus its metadata.

| | |
|---|---|
| `blocks` | 16 x 4000 float64 — 4000 blocks of 16 samples, one per column |
| RMS | 1.0000 |
| range | -3.985 to +4.238 |
| isotropic? | **no** — direction-eigenvalue ratio 72.62 (1.0 would be perfectly isotropic) |
| excess kurtosis | -0.0123 |

```python
import numpy as np
X = np.load("ar1.npz")["blocks"]      # (16, 4000)
```

## How it behaved in the paper

At half loss — 16 of 32 coefficients surviving — the measured error departs
from the closed-form law by **-7.35 percent**.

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
`../../results/estimator-validation/results/claim3_parseval_results_corpus_ar1.json`, so this file is tied to the
published numbers rather than merely to the script that wrote it.
