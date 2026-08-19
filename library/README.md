# `library/` — the codec itself

The verified tight-frame payload codec: the C encoder that runs on a node, the
Python reference that the C is checked against, the host-side receiver and
decoder, and the MQTT library that carries it. Everything in this artifact that
needs a frame gets it from here — the two hardware experiments, the estimator
validation and the paper's figures all import from this one tree rather than
carrying their own construction.

**This is a payload codec, not a protocol.** Every packet it produces is an
ordinary opaque MQTT / MQTT-SN PUBLISH payload. No control packet is added,
extended or reinterpreted; no broker plugin is needed; a stock Mosquitto forwards
these bytes without knowing what they are.

---

## Layout

| Folder | What it is |
|---|---|
| `c/` | node-side C encoder (float32 + q15), the frame-table generator, the wire format, and the C self-test |
| `host/` | Python host side: reference codec, the signal corpora, the test runner — and the crossover study's simulators |
| `frametest/` | just `frame_codec.py` — the compact reference codec that `framemqtt` imports |
| `framemqtt/` | MQTT publisher/subscriber over paho-mqtt: `FramePublisher.publish()`, `FrameSubscriber.subscribe()` |

### Two studies live here, and only one of them is published

This folder is sized for two papers. Roughly half of it is on the published
paper's critical path; the other half belongs to the retransmission-versus-
redundancy crossover study, which the paper's Conclusion pre-registers and
defers to a separate report. Nothing in the published results imports anything
in the second column.

| Used by the published paper | For the deferred crossover study |
|---|---|
| `c/frame_table_gen.py` — **the shipped frame** `F`; also generates the firmware's table | `host/arq_sim.py` — MQTT-SN QoS 1, ACK and retry |
| `c/frame_codec.c`, `.h` + `c/test_frame_codec.c` — the node-side encoder and its self-test | `host/rs_baseline.py` — the Reed-Solomon arm |
| `frametest/frame_codec.py` — `make_tight_frame`, the tight-but-**not**-equal-norm control frame | `host/energy_model.py` — the parametric model and predicted crossover |
| `host/corpora.py` — the four synthetic signal families of Fig. 6 | `host/drop_schedule.py` — seeded, replayable loss schedules |
| `host/framecodec.py`, `host/wire.py` — the reference codec the C code is checked against | `host/experiment_offline.py` — the paired A/B/C/D sweep |
| `host/tests/` — the self-test suite, the artifact's own verdict | `host/node_sim.py`, `host/receiver.py`, `framemqtt/` — the live MQTT link |

`host/corpora.py` exists because of that split. `make_corpus` used to live in
`experiment_offline.py`, so importing four signal families pulled in the entire
crossover stack. It is a move, not a copy: `experiment_offline.py` imports it
from there, so the two studies cannot drift onto different corpora.

The right-hand column also carries the only third-party dependencies the
artifact does not otherwise need — `paho-mqtt` and `reedsolo`. Nothing in the
left-hand column requires either.

The protocol those modules will be run under, and the seeded loss schedules that
make the comparison paired, are in `../preregistration/`.

**The folder names are load-bearing. Do not rename them.** Two relative paths are
resolved at runtime and will break silently:

- `host/tests/run_all.py` resolves the C sources as `../c`;
- `framemqtt/*.py` add `../frametest` to `sys.path`.

These relationships were preserved exactly when this tree was moved into
the artifact root, which is why `c/` is called `c/` and sits beside `host/`.

---

## Running the tests

```
py -3 host/tests/run_all.py            # everything
py -3 host/tests/run_all.py --quick    # skip the slow end-to-end sweep
py -3 framemqtt/test_recovery.py       # broker-free framemqtt self-test
```

`run_all.py` exits 0 only if every stage passes. It is the thing to run before
flashing hardware and the thing to run again after changing anything.

**One stage cannot run on this machine.** "C codec build + self-test" shells out
to `make -s test` in `c/`, which needs `make` and a host `gcc` on PATH; neither
is installed here. Every Python stage passes without them. On a machine with a
toolchain, that stage builds `c/frame_codec.c` natively and runs its 338
assertions.

---

## Verification status

| Component | Status |
|---|---|
| `c/` | compiles clean under a full warning set; 338 assertions; matches numpy to 1.36e-7; the q15 path is exact |
| `host/` | 13/13 test stages pass; the Reed-Solomon baseline is verified MDS against `reedsolo` across all 65,536 GF products; end-to-end over live Mosquitto is identical to offline replay |
| `frametest/` | exercised by the framemqtt self-test |
| `framemqtt/` | broker-free self-test 228/228 exact; live over Mosquitto 50/50 exact at 30% loss, mean relative error 3e-8 |
| `framemqtt/integration_check.py` | **the manuscript's end-to-end result.** 20 000 blocks over live Mosquitto, 90 179 packets transmitted and all delivered, 43.6% of packets omitted at the source; the decode-free estimate is inside 3.3% of the closed-form law at every survivor count |

**`demo_framemqtt.py` and `integration_check.py` are not the same experiment,
and only the second one is reportable in the manuscript.** The demo predates the
study's arrangement: it *reconstructs* with `lstsq` and scores decode fidelity,
publishes **one coefficient per message** (which hard-won lesson 1 rules out),
and runs on a sinusoid. `integration_check.py` runs what Section II describes —
the shipped equal-norm frame, one 16-bit scale per block, the 32 coefficients
bundled by stride into **eight** packets, whole packets omitted *at the source*,
and a subscriber that forms the decode-free estimate while holding no frame table
and solving nothing.

Because the omitted packets are never transmitted, that run is an
**implementation check and not a channel measurement**. It does not weaken the
standing position that software loss injection on 802.11 is invalid, and the
manuscript labels it as such.

The cross-language check is the important one: `host/tests/test_c_vs_numpy.py`
compares the C encoder and the numpy reference **byte for byte**, not "within a
code or two". That is only possible because the Python mirror reproduces the C
quantiser's rounding exactly (round half *away* from zero, in float32 — not
`np.rint`, which rounds half to even). If you change one side of the wire format,
that test tells you immediately that you did not change the other.

---

## Two design points worth reading before using it

**The stride packet map.** Packet `p` carries coefficients `p, p+P, p+2P, ...`
rather than a contiguous run, so losing a packet deletes an evenly spread coset
of the coefficient set instead of a consecutive block. The surviving sub-frame
stays closer to tight, which is what keeps both reconstruction and the
decode-free estimator well behaved under realistic packet loss. The full argument
is the comment above `coeff_indices_for_packet` in `host/wire.py`; the C mirror
is `fc_packet_indices()` in `c/frame_codec.c` and the two must agree exactly.

**One quantiser scale per epoch, replicated in every packet header.** The scale
is one number for the whole epoch — a per-packet scale would make surviving
coefficients mutually inconsistent, and the least-squares solve would be solving
a different system than the one that was encoded. It is nevertheless copied into
all `P` headers, so that any single packet is independently decodable: if the
scale travelled in one designated packet, losing that packet would render every
survivor meaningless, and the scheme would have manufactured exactly the single
point of failure it exists to remove. Four bytes × P per epoch, charged
identically to every arm of the experiment. See the header table in
`host/wire.py`.

---

## Where the pieces are used

| Consumer | What it imports |
|---|---|
| `../results/estimator-validation/claim3_parseval_validation.py` | `c/frame_table_gen.py` (the shipped frame), `frametest/frame_codec.py` (the tight-but-not-equal-norm control), `host/corpora.py` (the signal corpora) |
| `../report/figures/make_frame_figures.py` | `c/frame_table_gen.py`, so the diagrams draw the same `F` the firmware uses |
| `../firmware/shared/encoder-energy/` | **nothing at runtime** — its `frame_table.c/h` is a *generated* n=16, m=32 table from `c/frame_table_gen.py`, compiled into the benchmark. Regenerate it with that script; do not hand-edit it |

---

## Provenance

Copied verbatim on 13 Aug 2026 from the project's verified reference
implementations and from the second-generation transmission testbed, then moved
here on 17 Aug 2026 as part of assembling the publication artifact. This is now
the **only** copy anywhere: the earlier locations it passed through -- the
project's `workspace/impl/`, `bench/lib/`, and the testbed archive -- have all
been removed. The testbed's one surviving piece, an ESP32 that encodes and
transmits coefficients, is at `../preregistration/esp32-udp-sender/`.

The `out/` result files were deliberately not brought along: they belong to the
offline experiment runs rather than to the library. The seeded loss
`schedules/` are an experiment asset rather than library code and live in
`../preregistration/schedules/`, beside the protocol that declares them; that
study has not been run and is not part of the published paper.

## Requirements

`numpy` for everything, `paho-mqtt` for `framemqtt` against a live broker, and
`make` + `gcc` for the one C stage. Mosquitto runs as a Windows service on port
1883 on this machine. Python is `py -3`; `python` is not on PATH. See
[`../README.md`](../README.md).
