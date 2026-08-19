# Criteria fixed before the measurements, quoted verbatim

Two commitments were written down before the experiments ran. Both were made in
`ROADMAP.md` and `PROJECT_STATUS.md` on 13 August 2026, files that described the
abandoned three-claim framing and were deleted on 19 August during a
reorganisation. These two sections survived the deletion because the published
paper leans on one of them and the deferred study is governed by the other.

**The wording below is unedited.** A criterion rewritten after the result is not
a criterion.

---

## 1. Encoder plane — what counts as the result

*From `ROADMAP.md` §1.5, "Phase 1 — Encoder plane", written 13 Aug 2026.*

> ### 1.5 What counts as the result
>
> A table of **µJ per encode**, per scheme, per build. The headline is whether
> the ordering of `frame_f32` and `rs_8_4` **inverts** between A1 and A2/A3.
>
> > **This is a hypothesis, not a prediction.** Five plausible theoretical
> > arguments have already been falsified by measurement in this project. If the
> > ranking does not invert, that is equally publishable — report it and do not
> > adjust anything to force an outcome.

### Why this one matters to the published paper

`draft_v11.md` §IV states:

> *"The **pre-registered question** was whether removing that unit inverts the
> ordering of the two encoders, and it does: with the FPU the float frame
> encoder sits below Reed-Solomon in energy, and without it above, so the ratio
> crosses unity rather than merely widening."*

This section is that pre-registration. Without it the paper claims a
pre-registered question with nothing behind it.

**Outcome: positive.** 0.61 with the FPU against 6.62 without — the ratio
crosses unity. Measured 17 Aug 2026; see
`../results/encoder-energy/devices/*/results/energy_2026-08-17.txt`.

One correction belongs on the record. The 14 August addendum to the adversarial
review recorded this as **negative** — no inversion. That reading came from data
later declared VOID, which multiplied valid power readings by cycle counts from
a different build. The corrected 17 August round reversed it. The voided data is
kept at `../data/superseded-2026-08-14/`.

---

## 2. Crossover study — the falsification criterion

*From `PROJECT_STATUS.md` §6, written 13 Aug 2026. Governs the deferred study
whose protocol is `protocol.md` in this folder.*

> ## 6. Falsification criterion (pre-registered — do not move it afterwards)
>
> > H1 is falsified if, at every loss rate 0–50%, on every platform, under both
> > loss models, and at every τ, the BCa 95% confidence interval of the paired
> > difference E_B − E_A2 lies entirely above zero.
>
> If falsified, the paper reports **ARQ dominance as a negative result** and
> falls back to the methodology plus Claim 2 and Claim 3. **No post-hoc retuning
> of T_ack, τ, or the arm set.**

### Status

**Not yet tested.** H1 is the crossover hypothesis — that the frame arm becomes
cheaper than retransmission above some loss rate. Arms B and A2 are defined in
`protocol.md`; the loss models and the τ grid are the `schedules/` in this
folder.

Experiment 2 has already complicated the ground beneath it. The criterion
assumes one energy cost for an acknowledgement wait. The measurement found two
regimes on the same silicon, selected by one stack parameter: 39–61 mJ above
idle with power save on, nothing measurable with it off. So "E_A2" is not a
single quantity, and the study must carry the power-save mode as an explicit
factor. See `predicted/README.md`, where the same assumption shows up in the
predicted crossover curve.

The criterion is **not** amended here to account for that. Amending a
pre-registered criterion in the light of a later measurement is the failure it
exists to prevent. It is recorded as written; when the study runs, report the
measurement against it and state plainly where the framing had to change.
