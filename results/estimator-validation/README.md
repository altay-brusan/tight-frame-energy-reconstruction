# The decode-free estimator — numerical validation

**What this establishes.** A gateway can compute the energy of a signal from
*whatever coefficients happened to arrive*, without reconstructing the signal and
without needing enough of them to reconstruct it at all. The estimator is

```
Ehat = (m / (A s)) * ||y_S||^2 = (n/s) * ||y_S||^2
```

where `S` is the survivor set, `s = |S|`, and `A = r = m/n` is the frame bound.
Reconstruction needs `s >= n`; this needs `s >= 1`.

This is the one part of the study that involves no hardware. It is a numerical
argument, and it is presented as such: everything here is reproducible from this
folder with no bench, no boards and no broker.

---

## Files

| File | What it is |
|---|---|
| `claim3_parseval_validation.py` | the validation itself — eight blocks, three signal sources |
| `cwru_loader.py` | loads the CWRU bearing-vibration benchmark (the real-signal source) |
| `packet_erasure_audit.py` | what the estimate is compared *against*: conditioning per surviving-packet count, the 255/163 pattern bookkeeping, the pseudo-inverse footprint, the 16-bit decode measured, and the equal-bytes systematic MDS arm |
| `make_family_figure.py` | renders the per-family figure from the shipped JSONs; recomputes nothing |
| `erasure_bias_bound.py` | what happens when erasures are **not** uniform: the worst-case bias per pattern over all blocks, the exact pattern-conditional bias as a function of the pool's direction second moment, the rank test that makes equal per-packet survival necessary as well as sufficient, and exact Gilbert-Elliott burst-loss enumeration with the packets sent in index order and in a per-block random order. Rebuilds the ten pools with the validation's own seeds and checks that they match |
| `equal_bytes_and_correction.py` | the energy estimate of the frame against an interleaved repetition code at the same 64 B and the raw samples at 32 B, at every packet count; the exact packet-level error law with its frame constant c; the packet-level error scale per family; the pattern-aware correction Ehat / tr(M_S Rhat), within a condition and transferred from the normal baseline; and the energy-weighted bias of a level. Rebuilds the nine pools with the validation's seeds |
| `paderborn_validation.py` | the same estimators on the Paderborn bearing data (`data/paderborn/`), two healthy and four damaged bearings under four operating settings that vary speed, load torque and radial force one at a time, at 64 kHz and decimated to 16 kHz: error and departure from the law, scale ratio, fixed-pattern bias, the correction within a pool and transferred across settings and from healthy to damaged, the repetition code, and the energy-weighted level bias |
| `trace_driven_loss.py` | the estimate under losses measured on an industrial IEEE 802.15.4g network (`data/wisun/`): the 255 survivor patterns weighted by their measured frequency, per node and pooled, with the packets in index order and in a random order, and a Gilbert channel fitted to each node. Its header states the three assumptions made about the trace |
| `lora_trace_loss.py` | the same evaluation under losses recorded by nine LoRaWAN gateways (`data/loed/`), with each loss inferred from a gap in a device's frame counter. Its header states the assumptions that inference rests on |
| `concentration_rule.py` | when the frame estimates the energy better than a repetition code of equal size: the exact error of one block as a count factor times the squared coefficient of variation of the packet energies, the closed form of that quantity for a repetition code and its link to the sample kurtosis of a block, the kurtosis at which the two codes tie, the numerical range of the quantity for the frame, and both codes on the nine pools and on eleven impulsive families with their own seed |
| `make_concentration_figure.py` | renders the kurtosis figure from `results/concentration_rule.json`; recomputes nothing |
| `make_block_shape_figure.py` | renders the three opening figures: a smooth block, a block with a peak and three example loss patterns; then the two codes as projections of a two-sample block, and the share of the signal energy of the peak block in each packet for the repetition code and for the frame |
| `results/` | one JSON per signal family — ten in all — plus `packet_erasure_audit.json`, `erasure_bias_bound.json`, `equal_bytes_and_correction.json`, `paderborn_validation.json`, `trace_driven_loss.json`, `lora_trace_loss.json`, `concentration_rule.json` and `integration_check.json` |

`packet_erasure_audit.py` is a **separate file on purpose**. The validation's rng
stream is a reproducibility contract (see its header), so nothing that merely
needs new numbers may be appended to it; the audit draws from its own private
seed and writes its own JSON. Its five blocks answer questions the validation
does not:

- **A, conditioning.** Worst `cond(A_S)` per surviving-packet count. Invertible
  and well-conditioned are different properties, and at the minimum surviving
  count the sub-frame is square and badly conditioned.
- **B, arbitrary subsets.** The sampled maximal-robustness check, reported and
  never gated, so the manuscript can say in one place what was enumerated and
  what was sampled.
- **C, bookkeeping.** 255 non-empty *loss* patterns and 163 *decodable* ones are
  different counts and are separate fields so they cannot be crossed.
- **D, what a decode really delivers.** The least-squares decode run on 16-bit
  quantised coefficients, reporting the relative RMS error of the recovered
  block *energy*. It is exact in exact arithmetic and it is not exact on a wire.
- **E, the equal-bytes systematic MDS arm.** `rs_8_4_32b` is systematic, so its
  surviving data packets are raw samples and the same rescaled estimator prices
  them. Exact above its threshold; below it, defined on all but 14 of the 255
  patterns.

The frame under test is **imported from the shared codec library**, not
reimplemented here:

- `../library/c/frame_table_gen.py` → `eqnorm_tight_frame`, the shipped
  equal-norm tight frame at the same seed (1234) the C table was generated from.
  The estimator is validated against the frame that is actually on the wire.
- `../library/frametest/frame_codec.py` → `make_tight_frame`, a frame that
  is tight but *not* equal-norm. This is the **control** in block 2.
- `../library/host/experiment_offline.py` → `make_corpus`, the declared
  transport corpora, for `--signals corpus`.

---

## The eight blocks

1. **Frame sanity.** Unit-norm columns, `F Fᵀ = r I`, Parseval. If this fails,
   nothing downstream means anything.
2. **Unbiasedness, in two senses — and why both are needed.**
   *Tightness* alone gives unbiasedness over random `S` for every fixed `x`.
   *Equal (unit) norms* alone give unbiasedness over isotropic `x` for every
   fixed `S`. Both are measured separately, and a **tight-but-not-equal-norm
   control frame** is run to show the second half is load-bearing rather than
   decorative.
3. **The exact relative-RMS law.**
   `RRMS(S)^2 = 2(xi(S) - 1)/(n+2)`, with `xi(S) := n * sum_i lambda_i^2 / s^2`
   the flatness defect of the sub-frame spectrum, plus its closed form averaged
   over uniform `s`-subsets, `E_S[xi] = (n/s)[1 + (s-1)(r-1)/(m-1)]`, against
   Monte Carlo.
4. **Packet erasure.** The same law under the stride map `j -> j mod P`
   (`P = 8`, `g = 4`), enumerated **exhaustively over all 255 non-empty packet
   subsets**. This is the erasure event that actually happens on a network; a
   packet loss is not an arbitrary coefficient loss. (Why the stride map spreads
   coefficients the way it does: see the long comment in
   `../library/host/wire.py`.)

   **Both marginals of that enumeration are reported, and they are different
   numbers.** The deviations form an array of patterns by blocks.
   `max_abs_fixed_signal_bias` averages each *column* over all patterns: that is
   unbiasedness over erasures, it needs tightness alone, and it stays at machine
   precision for every family. `max_abs_fixed_pattern_bias`, with the signed
   range in `fixed_pattern_bias_min` / `_max`, averages each *row* over all
   blocks: that is unbiasedness over signals at a fixed pattern, it needs the
   isotropic model, and on the structured and recorded pools it does not vanish
   — 12 to 33 percent at half loss, up to 77 percent at one surviving packet.
   The two are summarised in `packet_level_summary`. The Gaussian and white rows
   of the second are the *sampling error* of a 4000-block pool, not a residual
   bias, and must never be quoted as a floor.

   The same block also runs the **minimum-norm projection estimator** over the
   same patterns and the same blocks, at the survivor counts below the
   reconstruction threshold, into `packet_level_min_norm`. It exists so that the
   manuscript's one concession to a more accurate rival is measured on both
   sides rather than closed form on one and enumerated on the other, and so that
   the rival's own fixed-pattern bias is on the record beside the estimator's.
5. **Threshold alarm accuracy versus `s`.** The practical corollary: can a
   gateway raise an alarm on `||x||^2 > theta` from `Ehat` alone? The threshold
   is placed at the median epoch power — the hardest placement.
6. **Quantisation bias**, and its closed-form correction.
7. **The contrast against a systematic real parity code**, which is equal-norm
   but not tight. The estimator acquires a signal-dependent bias. This is the
   negative control for the whole claim.
8. **Arithmetic cost**, decode-free (`s+1` MACs) against a least-squares decode
   (`n²s + n³/3 + ns`).

---

## The three signal modes

Assumption A1 (isotropic `x`) is what makes the RRMS law a statement about a
*number* rather than about a *direction*, so the law is run against three kinds
of signal rather than one.

```
py -3 claim3_parseval_validation.py
py -3 claim3_parseval_validation.py --signals corpus --family white
py -3 claim3_parseval_validation.py --signals corpus --family smooth
py -3 claim3_parseval_validation.py --signals corpus --family step
py -3 claim3_parseval_validation.py --signals corpus --family ar1
py -3 claim3_parseval_validation.py --signals cwru --family all
py -3 claim3_parseval_validation.py --signals cwru --family normal
py -3 claim3_parseval_validation.py --signals cwru --family inner_race
py -3 claim3_parseval_validation.py --signals cwru --family ball
py -3 claim3_parseval_validation.py --signals cwru --family outer_race
```

| Mode | What it is | A1? |
|---|---|---|
| `gaussian` | i.i.d. `N(0, I_n)` | holds exactly |
| `corpus` | the declared transport corpora from `../library/host/experiment_offline.py`, seed 20260810: `white` is A1 again; `smooth` is genuinely coloured (Hanning-17 low pass); `step` is piecewise constant and strongly non-Gaussian; `ar1` is `rho = 0.9` | varies deliberately |
| `cwru` | real machine-condition vibration: CWRU 12 kHz drive-end bearings, 0 hp / ~1797 rpm, in non-overlapping 16-sample blocks | not by construction |

**Two claims must be told apart when reading the output.** Unbiasedness over
erasure patterns for a fixed `x` follows from tightness alone (`E_S[G_S] =
(s/n) I`), so it *cannot* depend on the signal family. The error *magnitude* is
an average over signal direction, so a family whose blocks concentrate in a few
directions of `R^n` may depart from the law. The runs measure both separately.

The estimator ratio `Ehat/||x||^2` is scale invariant, so no per-block gain
normalisation is applied to any source; only the direction distribution matters.

---

## What each output means

Each run writes `results/claim3_parseval_results[_<source>_<family>].json`
containing, per block: the sanity residuals, the two unbiasedness means and
their standard errors (including the control frame's), the measured-versus-
predicted RRMS curve against `s`, the exhaustive packet-erasure curve, the alarm
accuracy table, the quantisation bias with and without correction, the parity-
code contrast, and the MAC counts.

`gaussian` mode additionally renders **`../../report/figures-out/parseval_validation.png`**.
Other modes skip the figure so they cannot clobber the paper's gaussian one.

Once all ten JSONs exist:

```
py -3 make_family_figure.py
```

which writes **`../../report/figures-out/error_vs_survivors_families.png`** —
panel (a) overlays all ten measured packet-level curves on the *single*
closed-form curve, and panel (b) is the residual (measured / predicted), one
number per family, which is constant in `s` and is therefore the whole of the
family effect.

---

## The reproducibility contract

**`--signals gaussian` must reproduce `results/claim3_parseval_results.json` bit
for bit.** That file is what the paper's Figures 2–4 are drawn from, and the
gaussian run is the artifact's self-check that this code and those figures still
describe the same experiment. Re-running it and diffing the JSON is the fastest
way for a reader to confirm the numerical half of the paper.

Two things guarantee it, and both are fragile:

- the fixed seeds — frame seed 1234, rng seed 20260814;
- **the discarded gaussian draw** at `X_iso`, which is made in *every* signal
  mode and then thrown away in the non-gaussian ones. Its only purpose is to
  leave the rng stream in an identical state before the erasure-pattern draws.
  That buys two things at once: gaussian reproduces the original numbers exactly,
  and every family meets the *same sequence* of survivor sets, which is what
  makes the family comparison paired rather than merely similar.

Any edit that adds, removes or reorders a draw from `rng` breaks this silently.
If you change one, re-run gaussian and diff before committing.

---

## Getting the CWRU data

The `--signals cwru` mode needs ten `.mat` recordings, ~29 MB, which are **not
in this tree**. They live at the repository root in `data/cwru/`, deliberately
outside the code, and are fetched from Case Western Reserve University:

```
curl -L -o data/cwru/97.mat  https://engineering.case.edu/sites/default/files/97.mat
curl -L -o data/cwru/105.mat https://engineering.case.edu/sites/default/files/105.mat
curl -L -o data/cwru/169.mat https://engineering.case.edu/sites/default/files/169.mat
curl -L -o data/cwru/209.mat https://engineering.case.edu/sites/default/files/209.mat
curl -L -o data/cwru/118.mat https://engineering.case.edu/sites/default/files/118.mat
curl -L -o data/cwru/185.mat https://engineering.case.edu/sites/default/files/185.mat
curl -L -o data/cwru/222.mat https://engineering.case.edu/sites/default/files/222.mat
curl -L -o data/cwru/130.mat https://engineering.case.edu/sites/default/files/130.mat
curl -L -o data/cwru/197.mat https://engineering.case.edu/sites/default/files/197.mat
curl -L -o data/cwru/234.mat https://engineering.case.edu/sites/default/files/234.mat
```

Run those from the repository root. The exact id → condition mapping (normal
baseline, inner race / ball / outer race at 0.007, 0.014 and 0.021 inch) is the
`CWRU_FILES` table in `cwru_loader.py`, which is the authority; check it against
the list above if a URL 404s.

Scope: the 12 kHz **drive-end** set at motor load 0 hp (~1797 rpm), which is the
configuration every bearing-diagnosis paper reports. Only the drive-end
accelerometer channel is used — that is where the fault signatures are
strongest. A single global scaling to unit RMS is applied so the quantiser step
and the alarm threshold sit in the same numerical range as the synthetic
corpora; no per-block normalisation is applied, and none is needed, because the
estimator is scale invariant.

The ten `results/claim3_parseval_results_cwru_*.json` files are shipped, so
**the CWRU download is only needed to re-run those modes**, not to read the
result or to rebuild the family figure.

---

## Requirements

`numpy`, and `scipy` for `--signals cwru` (the `.mat` loader). `matplotlib` for
the figures. Python is invoked as `py -3` on this machine — `python` is not on
PATH. See the top-level [`../README.md`](../README.md) for the full toolchain.
