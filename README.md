# Reconstruction-free signal energy estimation from tight-frame telemetry

Measurement and analysis artifact for the manuscript *Decode-Free Energy
Estimation From Erased Tight-Frame Coefficients: A Count-Only Error Law Under
Nonuniform Packet Loss* by Altay Brusan and Cengizhan Öztürk, of which an
earlier version was titled *Reconstruction-Free Signal Energy Estimation From
Tight-Frame Telemetry Under Packet Erasures*. Released under the MIT licence
(`LICENSE`); third-party data are fetched from their sources and keep their own
terms.

Archived release 1.0.0: <https://doi.org/10.5281/zenodo.25657083>.

A sensor node expands each 16-sample block into 32 equal-norm tight-frame
coefficients, bundles them into eight packets and publishes them **without
waiting for an acknowledgement**. The gateway adds the squares of whichever
coefficients arrived, rescales by the surviving fraction, and reads the block
energy off that sum. Nothing between the channel and the statistic reconstructs
the waveform, so there is no decoder and no threshold number of survivors.

This repository holds everything the paper's numbers come from: the codec, the
firmware for two hardware experiments, the measurement records those experiments
produced, the numerical validation and its results, and the scripts that draw
every figure.

**Everything here is the version the final draft was written against.**
Superseded measurement sessions and earlier versions of the code have been left
out rather than archived, so nothing in this tree needs a date check before you
trust it.

---

## What is measured, in three parts

| | Question | Where |
|---|---|---|
| **Estimator** | Is the decode-free estimate unbiased, and does its closed-form error law hold on real signals? | `results/estimator-validation/` |
| **Experiment 1** | What does *computing* the redundancy cost the sender, and does the ranking between schemes change with the processor? | `results/encoder-energy/` |
| **Experiment 2** | When the sender blocks on an acknowledgement that never comes, does the radio stay powered or doze? | `results/ackwait-energy/` |

## The layout, in one screen

Three folders carry the work, split by what a thing *is* rather than which
experiment it belongs to. Code that runs on a board is in one place; everything
a board produced is in another; everything the manuscript needs is in a third.

```
firmware/     everything that runs on a microcontroller, and nothing else
  shared/       THE sources: encoder-energy/, ackwait-energy/, cubeide/
  devices/      seven standalone per-board builds, generated from shared/
  instruments/  logger-wb55 — a measuring device, not a device under test
  generate.py   derives devices/ from shared/; --check fails on drift

results/      what the experiments produced, and the scripts that read it
  encoder-energy/        cycle and energy tables per board, staircase_energy.py
  ackwait-energy/        arm tables, scope captures, figures, capture + plot
  estimator-validation/  the numerical validation and its shipped JSON

report/       everything downstream of the numbers
  figures/      the renderers that draw the manuscript's figures
  figures-out/  where they write in a standalone checkout
  build/        markdown to .docx/.pdf, and the reference checker

library/      the codec in C and Python — the one copy, imported by both sides
preregistration/  the protocol and loss schedules for the deferred crossover study,
                  declared in advance and not yet run
data/         the ten signal families the error law is tested against
  cwru/         five recorded bearing conditions (third-party, fetched and checksummed)
  gaussian/ white/ smooth/ step/ ar1/   five synthetic, generated + checkable
  generate.py   rewrites the synthetic five; --check fails on drift
```

**No firmware lives under `results/`, and no results live under `firmware/`.**
That is the whole rule.

---

## The map — what every item is

### `library/` — the codec everything else imports

The frame itself, in C and in Python, plus the host-side simulation of the whole
link. This is the only copy; the firmware and the validation both build on it.

**Two studies live here and only one is published.** The rows marked *paper 2*
below belong to the retransmission-versus-redundancy crossover study, which the
Conclusion pre-registers and defers to a separate report. Nothing in the
published results imports them, and they carry the only dependencies the rest of
the artifact does not need (`paho-mqtt`, `reedsolo`). `library/README.md`
gives the split as a two-column table.

| Item | What it does |
|---|---|
| `c/frame_codec.c`, `.h` | the node-side encoder in C99: no dynamic allocation, no globals beyond the constant table |
| `c/frame_table.h`, `.json`, `.npz` | the fixed frame, as a C const table and in the two forms the host tools read |
| `c/frame_table_gen.py` | generates all three from one construction, so the C table and the Python reference cannot drift |
| `c/test_frame_codec.c`, `Makefile` | the C codec's own self-test (`make && ./test_frame_codec`) |
| `frametest/frame_codec.py` | the frame maths on its own — build a tight frame, analyse, synthesise. numpy only |
| `host/framecodec.py` | the reference encoder/decoder for the wire payload, the thing the C code is checked against |
| `host/wire.py` | the on-the-wire packet format: header fields, the stride map from coefficient to packet |
| `host/corpora.py` | the four synthetic signal families — white, smooth, step, ar1 — that Fig. 6 tests the error law on |
| `host/receiver.py` | *paper 2* — gateway side: subscribes, collects survivors, reconstructs by least squares, logs |
| `host/node_sim.py` | *paper 2* — a software stand-in for the sensor node, publishing to an ordinary MQTT broker |
| `host/arq_sim.py` | *paper 2* — the retransmission arm: MQTT-SN QoS 1, application-layer ACK and retry |
| `host/rs_baseline.py` | *paper 2* — the Reed-Solomon arm: systematic MDS erasure coding over GF(256) |
| `host/energy_model.py` | *paper 2* — the parametric energy model and the predicted crossover curve |
| `host/drop_schedule.py` | *paper 2* — seeded, replayable packet-loss schedules, so two arms meet the *same* losses |
| `host/experiment_offline.py` | *paper 2* — the paired A/B/C/D comparison end to end, with no hardware and no broker |
| `host/tests/run_all.py` | runs every self-test and prints one verdict — **start here** |
| `host/tests/test_c_vs_numpy.py` | validates the C codec against the numpy reference, byte for byte |
| `framemqtt/framemqtt.py` | *paper 2* — frame-coded redundancy inside ordinary MQTT payloads, as a library |
| `framemqtt/demo_framemqtt.py` | *paper 2* — end-to-end demo against a live Mosquitto broker, with injectable loss |
| `framemqtt/test_recovery.py` | *paper 2* — broker-free check of both recovery strategies over many random drop patterns |

### `results/estimator-validation/` — the numerical half

| Item | What it does |
|---|---|
| `claim3_parseval_validation.py` | the whole validation: frame sanity, unbiasedness, the exact error law under exhaustive packet erasure, quantisation, the threshold alarm, arithmetic cost |
| `cwru_loader.py` | reads the ten bearing recordings, picks the drive-end channel, groups them into the five conditions the paper reports |
| `make_family_figure.py` | draws Fig. 6 — one closed-form law against ten signal families, and the residual that is the whole of the family effect |
| `results/*.json` | the shipped results, one per signal source. The Gaussian run must reproduce `claim3_parseval_results.json` **bit for bit**: that is the artifact's own self-check |

### `results/encoder-energy/` — Experiment 1

Five codecs at matched 2× redundancy, built for three targets **from one
source**. No radio, no link: one board, scope on the supply.

The firmware for it is in `firmware/shared/encoder-energy/`; what follows is
what the boards produced.

| Item | What it does |
|---|---|
| `analysis/staircase_energy.py` | turns the bench readings into the energy-per-block table |
| `devices/wb55-cortex-m4f/` | Cortex-M4F, both float ABIs — wiring, procedure, and `results/{cycles,energy}_2026-08-17.txt` |
| `devices/bluepill-cortex-m3/` | Cortex-M3, no FPU exists — same |

### `results/ackwait-energy/` — Experiment 2

Five arms — radio off, idle with and without power-save, send-and-wait with and
without — each announced on a marker GPIO. There is deliberately **no peer
node**: the firmware publishes to a destination that will never answer, because
a working receiver would end the wait and destroy the measurement.

The firmware is in `firmware/shared/ackwait-energy/`; what follows is what the
boards produced.

| Item | What it does |
|---|---|
| `scope_capture.py` | drives the Rigol MSO8104 over USBTMC and writes a gated `.npz` record — the gates are the point, see the traps below |
| `plot_arms.py` | renders every saved record as a figure |
| `figures/` | those rendered traces, per arm and per chip |
| `devices/esp8266/`, `devices/esp32/` | wiring, procedure, and `results/arms_2026-08-17.txt` — the numbers in the paper, with the exact `.npz` behind each one |
| `devices/*/results/scope/` | fourteen captures, named `<board>_arm<N>_<stamp>.npz`. **Not one per arm:** arm 1 was never scoped on either chip and arm 3 was not on the ESP8266, both being flat DC read off the supply; arm 4 has repeats because its current oscillates on the beacon schedule |

The 802.15.4 leg has no folder here, because it has never been measured. Its
scaffold is `firmware/devices/ackwait-wb55-802154/`.

### `firmware/` — one folder, one board, one flash

For anyone who wants to pick up a single board and run it without reading a
build matrix. Seven folders, one per device, each with its own `platformio.ini`,
its own copy of the source, and a README carrying that board's wiring, shunt,
arm table and sanity targets.

Every build here uses the **marker-pulse** method: one binary walks all of that
device's arms in order, announcing each as *N* pulses on a GPIO pin before
holding it HIGH for the measurement window. Because the pin says where you are,
the reading is taken with USB unplugged — which matters, since a live USB cable
is a second supply that bypasses the current path.

| Item | What it does |
|---|---|
| `generate.py` | derives every folder from the shared source; `--check` fails on drift |
| `encoder-wb55-cortex-m4f-hardfloat/`, `-softfloat/`, `encoder-bluepill-cortex-m3/` | the three PlatformIO encoder builds |
| `encoder-wb55-cubeide/` | the CubeIDE route, where the float ABI is a project setting |
| `ackwait-nodemcu-esp8266/`, `ackwait-esp32-devkit/` | the two measured radio legs |
| `ackwait-wb55-802154/` | hand-authored scaffold for the unmeasured 802.15.4 leg |

**These folders are generated, not authored** — see the organising principle
below. Note also that Tables III and IV were measured in the fixed-phase /
fixed-arm mode, which these builds do not carry; `firmware/README.md` says what
that means for a number you take with them.

### `preregistration/` — declared in advance, not yet run

**Nothing here contributes to the published paper**: no test, no result, no
measurement. It holds the protocol for the retransmission-versus-redundancy
crossover study the Conclusion defers, and the 25 seeded loss schedules that
study will use — fixed in advance so the loss model cannot be tuned after the
answer is known.

It lives in this repository so the date is on the record. A protocol fixed in
advance is only worth something if it can be shown to have been fixed in
advance. Its simulators are the *paper 2* rows of `library/README.md`.

All 25 schedules verify against their manifests, and all regenerate
byte-identically from `library/host/drop_schedule.py` — checked across a numpy
version change, so PCG64 stability is demonstrated rather than assumed.

### `report/figures/` — the renderers

These compute nothing. They read results produced elsewhere in this tree and
write PNGs for the manuscript.

| Item | Draws |
|---|---|
| `make_fig1_conventional.py` | Fig. 1 — the conventional pipeline, the baseline this study replaces |
| `make_fig2_system.py` | Fig. 2 — the decode-free pipeline |
| `make_frame_figures.py` | Figs. 3–5 — the frame table, the packetisation, the survival plot, and the error law against the enumerated loss patterns |
| `../../results/estimator-validation/make_family_figure.py` | Fig. 6 — the same law across all ten signal families |
| `make_fig7_encoder_energy.py` | Fig. 7 — encoder energy per block, five codecs on three builds |
| `make_fig8_ackwait_arms.py` | Fig. 8 — the five acknowledgement-wait arms on both chips |
| `make_graphical_abstract.py` | the graphical abstract |

### `data/cwru/` — the bearing recordings

Ten recordings from the Case Western Reserve University Bearing Data Center, the
public benchmark the estimator is validated against alongside synthetic signals.
Third-party data with no stated licence, so the files are not redistributed:
`py -3 data/cwru/fetch.py` downloads them and checks their checksums. Source,
citation and per-file details: `data/cwru/README.md`.

### `report/build/` — manuscript production

These build the manuscript, whose markdown sources live in the author's paper
tree, not in this artifact. They look for it beside the artifact root and take
`TIGHT_FRAME_PAPER` as an override; without one they exit saying so rather than
failing obscurely.

| Item | What it does |
|---|---|
| `build_ieee.py` | markdown → IEEE two-column .docx: equation numbering, table rules, figure relocation, cross-reference fields |
| `build_elsevier.py` | the same source → an Elsevier "Your Paper Your Way" manuscript: single column, double spaced, continuous line numbers |
| `export_pdf.py` | exports a .docx to PDF through Word, unwatermarked and read-only |
| `paper_config.py` | the title, the slug and every path the build reads or writes |
| `publish.py` | one command: both journal folders, .docx and .pdf, plus the manifest |
| `verify_references.py` | resolves every DOI in the reference list through CrossRef and compares title and year against what the list claims |

---

## Start here

Nothing below needs hardware, a broker, or an instrument.

```bash
# 1. does the codec do what it claims?  one verdict line.
py -3 library/host/tests/run_all.py

# 2. the estimator, against the shipped result JSON, bit for bit
py -3 results/estimator-validation/claim3_parseval_validation.py

# 3. the same law on recorded bearing vibration (fetches about 30 MB once)
py -3 data/cwru/fetch.py
py -3 results/estimator-validation/claim3_parseval_validation.py --signals cwru --family normal
```

Those three are the published paper. A fourth runs the *deferred* crossover
study, whose results are not reported here and whose code is flagged
throughout as paper 2:

```bash
py -3 library/host/experiment_offline.py   # not part of this paper
```

`py -3`, not `python` — see the environment note below.

## Full reproduction

The numerical results need Python 3.10 or later and the four packages in
`requirements.txt` (`py -3 -m pip install -r requirements.txt`). No script needs an
account, a key or a password.

```bash
# numerical results
py -3 results/estimator-validation/claim3_parseval_validation.py
py -3 results/estimator-validation/claim3_parseval_validation.py --signals corpus --family white
#   ... repeat for smooth, step, ar1, and --signals cwru for each condition
py -3 results/estimator-validation/make_family_figure.py

# nonuniform loss, the codes of equal size and the kurtosis rule (no data to fetch)
py -3 results/estimator-validation/erasure_bias_bound.py
py -3 results/estimator-validation/equal_bytes_and_correction.py
py -3 results/estimator-validation/concentration_rule.py
py -3 results/estimator-validation/make_concentration_figure.py

# third-party data, fetched on demand and never redistributed here
py -3 data/paderborn/fetch.py && py -3 results/estimator-validation/paderborn_validation.py
py -3 data/wisun/fetch.py     && py -3 results/estimator-validation/trace_driven_loss.py
py -3 data/loed/fetch.py      && py -3 results/estimator-validation/lora_trace_loss.py

# codec self-tests (the C stage needs make + gcc)
py -3 library/host/tests/run_all.py

# firmware — compiles, flashes nothing
py -3 firmware/generate.py --check                     # per-board copies match shared/
cd firmware/shared/encoder-energy && pio run           # all three encoder targets
cd ../ackwait-energy && pio run -e esp8266
cd ../../devices/encoder-wb55-cortex-m4f-hardfloat && pio run   # or one board alone

# figures
py -3 report/figures/make_frame_figures.py
py -3 report/figures/make_fig1_conventional.py
py -3 report/figures/make_fig2_system.py
py -3 report/figures/make_fig7_encoder_energy.py
py -3 report/figures/make_fig8_ackwait_arms.py
```

Figures land in `report/figures-out/` in a standalone checkout, and in the
author's `paper/` tree when one is found beside the artifact.

The hardware measurements need the bench. `firmware/devices/*/README.md` carries
the wiring, the shunt and the procedure for flashing one board;
`results/*/devices/*/README.md` carries what that board produced and the traps
found along the way.

---

## The organising principle: one source, many targets

**Firmware is never duplicated per device by hand.** Each experiment has exactly
one source directory — `encoder-energy/firmware/` and `ackwait-energy/firmware/`
— and one `platformio.ini` aiming it at every target. Device folders under
`*/devices/` hold the build invocation, the wiring, the shunt, what to record,
and the results obtained. They hold no code.

(The top-level `firmware/` is a different thing: the generated one-folder-per-
board tree described below. When this README says "the shared source" it means
the two `*-energy/firmware/` directories, never the top-level one.)

This is a **correctness property, not tidiness**. Experiment 1's central
comparison is between two builds of the same chip at the same clock differing
only in the floating-point ABI. That comparison means something only if the
source is byte-identical. On 14 Aug 2026 it was not — the two builds carried
different dead-code-elimination guards — and a table published as a controlled
FPU comparison was nothing of the kind. The fault is documented in full in
`results/encoder-energy/devices/wb55-cortex-m4f/results/cycles_2026-08-17.txt`
and in the `SINK` comment in `encoder-energy/firmware/codecs.c`.

The standing defence is the **integer-codec control**: codecs that use no
floating point must produce identical cycle counts in both float-ABI builds.
Reporting that they do is the evidence that the builds differ only as claimed.

### The one place a per-device copy exists, and how it stays honest

The top-level `firmware/` does hold a copy of the source under each board's
folder, because a reader should be able to open one folder and flash one board.
Those copies are **derived, never authored**: `firmware/generate.py` writes them
from the shared source, and

```
py firmware/generate.py --check
```

exits non-zero if any of them has drifted from it. Run that before believing any
comparison drawn across two of those folders — on the FPU cell above, A1 against
A2 is evidence only once `--check` has passed. Every generated file says
`GENERATED FILE -- DO NOT EDIT` on its first line and names the shared file it
came from. Fixes go to the shared source, then regenerate.

---

## Environment

Versions are the ones the measurements were taken with, checked 17 Aug 2026.

**Python is invoked as `py -3`.** On the measurement machine `python` resolves
to the Windows Store app-execution alias, which prints "Python was not found"
and exits non-zero. Version 3.14.2, CPython, MSVC 64-bit.

| Package | Version | Needed for |
|---|---|---|
| `numpy` | 2.4.2 | everything |
| `scipy` | 1.17.1 | `loadmat` for the CWRU recordings |
| `matplotlib` | 3.10.8 | every figure |
| `pyvisa`, `pyvisa-py`, `pyusb` | 1.16.2 / 0.8.1 / 1.3.1 | scope capture only |
| `paho-mqtt` | 2.1.0 | the deferred crossover study only (`framemqtt/`, `node_sim.py`, `receiver.py`); nothing in this paper needs it |
| `python-docx`, `pywin32` | 1.1.2 / 312 | `report/build/` only |
| `reedsolo` | not installed | the deferred crossover study only — optional cross-check of the GF(256) arithmetic; `rs_baseline.py` is self-validating without it |

Only `numpy` is needed by everything. Offline work needs no broker and no
instruments.

**PlatformIO Core 6.1.19**, not on PATH — use the full path or the PlatformIO
IDE terminal. **STM32CubeProgrammer 2.23.0** flashes and, more often, triggers
the hardware reset that starts a run. **Mosquitto** on port 1883 is needed only
by the live-broker paths.

Instruments: Fluke 179 multimeter, Rigol MSO8104 oscilloscope (USBTMC, needs the
WinUSB driver bound with Zadig), bench PSU, and two shunts — **99.2 Ω measured**
for the sub-milliamp MCU rail, **1 Ω** for the tens-of-milliamps planes. Match
the shunt to the plane: across 1 Ω the WB55's 0.69 mA gives 0.7 mV, at the
meter's noise floor, which is exactly how a spurious plateau once got recorded.

---

## Traps, each of which cost a session or a result

1. **`python` is the Store stub.** Use `py -3`.
2. **A stray `PLATFORM` environment variable breaks every PlatformIO build** with
   `No platform named 'win32'`. Clear it: `$env:PLATFORM = $null`.
3. **Cycle counts far below 50 mean the optimiser deleted the code**, not that
   the codec is fast. The guard is a zero-cost asm barrier; do not "fix" it with
   a checksum. See the `SINK` comment in `encoder-energy/firmware/codecs.c`.
4. **Pin the ST-Link serials.** With two probes attached, an unpinned upload
   takes whichever OpenOCD enumerates first, and the failure is silent: a Blue
   Pill image can land on the WB55 while you measure the previous image.
5. **Close the serial terminal during any current measurement.** USB traffic adds
   current to the rail being measured, inside the window being averaged.
6. **Use a 2.4 GHz AP, and force the band.** A phone hotspot inherits its own
   upstream channel; joined to a 5 GHz network it comes up on 5 GHz, where an
   ESP8266 has no radio at all. From the node's side that is indistinguishable
   from a switched-off AP.
7. **The scope can lie about memory depth.** It will accept `:ACQ:MDEP 1M`,
   report 1M when queried, and return 100k points. `*RST` restores it; the
   record is verified on `npts*dt` rather than on what the instrument claims.
8. **16-bit waveform transfer wedges the Rigol** under `pyvisa-py` and leaves the
   USBTMC endpoint dead until the cable is replugged. Use `BYTE`.
9. **Measure every shunt before use, and cross-check the scope against the PSU.**
   Any shunt value yields a plausible current; only an independent instrument
   catches a wrong one.
10. **The Blue Pill needs its own USB power** as well as the SWD wiring, and it is
    how results come back — the F407 Discovery's ST-Link has no virtual COM port.

---

## What is not here

- **Experiment 3, the loss sweep**, has not been run.
- **The 802.15.4 leg** of Experiment 2 has logger firmware only.
- **Superseded measurement sessions.** The 14 Aug 2026 encoder and ACK-wait runs
  were replaced in full on 17 Aug and are not included; the 17 Aug records state
  what they supersede and why.
- One open item carried in the paper: the Blue Pill's **energy** column was
  computed from the superseded 14 Aug cycle counts and needs recomputing from
  `devices/bluepill-cortex-m3/results/cycles_2026-08-17.txt`. Its power
  staircase is unaffected.

## Citing

Cite the paper. The CWRU recordings are third-party data and carry their own
citation — K. A. Loparo, *Bearing data center seeded fault test data*, Case
Western Reserve University — reproduced in `data/cwru/README.md`.
