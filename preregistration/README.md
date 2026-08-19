# `preregistration/` — a study declared in advance, not yet run

> **Nothing here contributes to the published paper.** No test, no test result,
> no measurement. What it holds is a protocol and a set of loss schedules,
> fixed in advance so that the study they describe cannot be tuned after the
> answer is known.

## What the study is

The paper this repository accompanies deliberately does **not** compare
retransmission against coded redundancy. Its Conclusion says so and defers it:

> *A system-level comparison of retransmission against coded redundancy under a
> fidelity-normalized metric, in joules per delivered signal at a stated
> normalized mean-square error, is pre-registered and will be reported
> separately, carrying the power-save mode as an explicit factor.*

That is paper 2, and this folder is the "pre-registered" part of that sentence.
It sits inside this repository rather than beside it for one reason: **so the
date is on the record.** A protocol fixed in advance is only worth something if
it can be shown to have been fixed in advance, and a commit does that in a way a
folder on a disk does not.

## Why the schedules exist at all

Paper 2's metric is joules per delivered signal *at a stated fidelity*, which is
an average over a loss process. That makes the loss process part of the result
rather than a nuisance, and it has to be **the same for every arm**. Retransmit,
frame, Reed-Solomon, repetition and unprotected must all meet the identical
pattern of dropped packets, or the comparison measures luck of the draw.

Hence seeded, replayable schedules rather than a random draw per arm. Uplink and
downlink use **different seeds**, so a lost acknowledgement is never correlated
with the lost data that provoked it — the two produce the same retransmission in
the acknowledged arm but for different reasons, and the study has to be able to
separate them.

## What is in `schedules/`

25 schedules, `.npz` plus a sidecar manifest each, 500 epochs of 8 packets:

| | |
|---|---|
| `p00_bernoulli` | the zero-loss control |
| `p05` … `p50`, `_bernoulli` | independent loss at 5, 10, 20, 30, 40, 50 % |
| `p05` … `p50`, `_gilbert_b2/b5/b10` | Gilbert-Elliott bursty loss at the same rates, mean burst 2, 5 and 10 packets |

Each manifest records the model, both seeds, the epoch count, the packet count,
the generator (`numpy PCG64`), the parameters, a SHA-256 of the schedule and the
numpy version it was made under.

## They reproduce — checked, not assumed

Verified 19 Aug 2026:

- All **25** stored `.npz` verify against the SHA-256 in their own manifest.
- All **24** stochastic schedules regenerate byte-identically from
  `../library/host/drop_schedule.py` given nothing but the manifest, and the
  zero-loss control reproduces as `bernoulli` at `p = 0`.
- That regeneration ran under **numpy 2.4.2** against schedules recorded under
  **2.4.4**, so PCG64 output is stable across the version change in practice and
  not merely by policy.

```python
import json, sys
sys.path.insert(0, "../library/host")
from drop_schedule import make_schedule, Schedule

d = json.load(open("schedules/p20_gilbert_b5.manifest.json"))
Schedule.load("schedules/p20_gilbert_b5.npz").sha256() == d["sha256"]      # stored
make_schedule(n_epochs=d["n_epochs"], p=d["p"], P=d["P"], model=d["model"],
              mean_burst=d["mean_burst"], seed=d["seed"]).sha256() == d["sha256"]
```

The `.npz` files are therefore a convenience. The manifests are the asset, and
the commit date is what makes them pre-registration rather than a note.

## `predicted/`

What the parametric model said would happen, recorded before it did: the
predicted crossover at about 7.35 % loss, with every hardware constant a
placeholder and the figure saying so in its own title. Rescued into version
control on 19 Aug 2026 from a git-ignored output folder. Experiment 2 has
already complicated it -- the acknowledgement wait turns out to have two
regimes, not one -- which is the point of having recorded it.

## `esp32-udp-sender/`

The only code in this repository that encodes a block **and** transmits the
coefficients. Rescued on 19 Aug 2026 from the project's second-generation
testbed when that archive was deleted, because `protocol.md` names it as an asset
and nothing else does what it does. Not measured, not maintained, and wrong in
three specific ways that its own README sets out.

## `protocol.md`

The protocol: what is measured, the topology, the design constraints that each
trace back to a falsified assumption, and the falsification criterion fixed
before running. It was written on 13 Aug 2026 under the old three-claim framing,
where this was "Experiment 3" and "Claim 1". **The wording is left as it was
written.** Editing a pre-registered protocol after the fact would defeat its
purpose; only the paths in it were corrected when this repository was
reorganised.

## Where the rest of its code lives

`esp32-udp-sender/` aside, not here. Paper 2's simulators are in
`../library/host/`, marked *paper 2* throughout `../library/README.md`:

| | |
|---|---|
| `arq_sim.py` | MQTT-SN QoS 1, acknowledge and retry |
| `rs_baseline.py` | the Reed-Solomon arm |
| `energy_model.py` | the parametric model and the predicted crossover |
| `drop_schedule.py` | the generator for everything in `schedules/` |
| `experiment_offline.py` | the paired A/B/C/D sweep |
| `node_sim.py`, `receiver.py`, `../library/framemqtt/` | the live MQTT link |

Those carry the only dependencies the published results do not need,
`paho-mqtt` and `reedsolo`.

## Before it can run

`protocol.md` lists the gating items. The one that matters most is already settled:
Experiment 2 answered whether the radio stays powered through an acknowledgement
wait, and the answer — that it depends entirely on the power-save mode — is why
paper 2 must carry that mode as an explicit factor rather than a footnote.
