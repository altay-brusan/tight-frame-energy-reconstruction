# `frame-library/` — the codec itself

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
| `host/` | Python host side: reference codec, receiver/decoder, Reed-Solomon baseline, ARQ simulator, energy model, loss-schedule generator, and the test runner |
| `frametest/` | just `frame_codec.py` — the compact reference codec that `framemqtt` imports |
| `framemqtt/` | MQTT publisher/subscriber over paho-mqtt: `FramePublisher.publish()`, `FrameSubscriber.subscribe()` |

**The folder names are load-bearing. Do not rename them.** Two relative paths are
resolved at runtime and will break silently:

- `host/tests/run_all.py` resolves the C sources as `../c`;
- `framemqtt/*.py` add `../frametest` to `sys.path`.

These relationships were preserved exactly when this tree was moved into
`code/`, which is why `c/` is called `c/` and sits beside `host/`.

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
| `../estimator-validation/claim3_parseval_validation.py` | `c/frame_table_gen.py` (the shipped frame), `frametest/frame_codec.py` (the tight-but-not-equal-norm control), `host/experiment_offline.py` (the signal corpora) |
| `../figures/make_v8_figures.py` | `c/frame_table_gen.py`, so the diagrams draw the same `F` the firmware uses |
| `../firmware/shared/encoder-energy/` | **nothing at runtime** — its `frame_table.c/h` is a *generated* n=16, m=32 table from `c/frame_table_gen.py`, compiled into the benchmark. Regenerate it with that script; do not hand-edit it |

---

## Provenance

Copied verbatim on 13 Aug 2026 from the project's verified reference
implementations (`workspace/impl/c`, `workspace/impl/host`, and the
`frame-transmission-testbed` archive), then moved here on 17 Aug 2026 as part of
assembling the publication artifact. This is now the **only** copy in the
repository; the `bench/lib/` location it lived in no longer exists.

Two things were deliberately not brought along: the `out/` result files, which
belong to the offline experiment runs rather than to the library, and the seeded
loss `schedules/`, which are an experiment asset and remain in
`bench/exp3-loss-sweep/schedules/` (Experiment 3 is not part of this artifact —
it has not been run).

## Requirements

`numpy` for everything, `paho-mqtt` for `framemqtt` against a live broker, and
`make` + `gcc` for the one C stage. Mosquitto runs as a Windows service on port
1883 on this machine. Python is `py -3`; `python` is not on PATH. See
[`../README.md`](../README.md).
