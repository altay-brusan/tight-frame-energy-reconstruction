# NUCLEO-WB55RG, Cortex-M4F, **hardware float** — build A1

Encoder-plane energy. No radio, no link, no sensor: the board generates its own
deterministic test block and encodes it forever.

This is one half of the experiment's most rigorous cell. The other half is
`../encoder-wb55-cortex-m4f-softfloat/` — **same silicon, same clock, same
`-O2`, only the floating-point ABI differs.** That comparison is meaningful only
if the two sources are identical, which is why both folders are generated from
one shared source and why `py ../generate.py --check` must pass before you
believe any A1-vs-A2 ratio.

---

## 1. Build

```
pio run -t upload -t monitor
```

The `upload_flags` in `platformio.ini` pin the Nucleo's own ST-Link by serial
(`066DFF48…`). Two ST-Links are attached to the author's machine; without the
pin, an upload can land on the wrong board and silently mix builds across
devices.

At boot the firmware prints a cycle-count table once, then begins the staircase.
**Record the table, then close the terminal** — USB traffic adds current, and it
lands inside the measurement window.

---

## 2. Wiring

### The shunt: 99.2 Ω at JP3

Put the shunt in series with the MCU supply at the **IDD jumper JP3**
(`VDD_MCU`), per UM2819. Measuring there excludes the ST-Link, the LEDs and the
board's other rails — the difference between measuring an MCU and measuring a
development board.

```
3V3 ──[ 99.2 Ω ]── JP3 / VDD_MCU
        │      │
      CH1+   CH1-      DC coupled; or a Fluke 179 across the shunt in DC mV
```

Use **99.2 Ω here, not 1 Ω.** This part draws about 0.69 mA in these phases;
across 1 Ω that is 0.7 mV, at the meter's noise floor, and it was the source of
a spurious reading in the first session. Across 99.2 Ω the same current reads
68 mV. Measure your shunt's true resistance and record it — 99.2 Ω is a measured
value, not a nominal one.

`V_supply` is taken at the **board side** of the shunt: 3.32 V on the 3V3 rail,
about 3.25 V at V_MCU under load.

### The marker

**PA8** → scope CH2. Trigger CH2 rising, timebase long enough for all six
plateaus (6 × 5 s window + 6 × 2 s gap ≈ 42 s per staircase).

---

## 3. The six phases

The marker emits *N* short pulses, then sits HIGH for a 5 s plateau. Count the
pulses; measure the mean current across the plateau that follows.

| Pulses | Phase | What it is |
|---|---|---|
| 1 | `idle` | **baseline — not optional** |
| 2 | `frame_f32` | float32 frame encoder |
| 3 | `frame_q15` | Q15 fixed-point frame encoder |
| 4 | `rs_8_4` | Reed–Solomon (8,4) over GF(256) |
| 5 | `repeat` | repetition |
| 6 | `rs_8_4_32b` | Reed–Solomon at the frame's own 32-byte payload |

Phase 1 is mandatory. The quantity wanted is the *difference* between a codec's
plateau and idle, because the board's own consumption dwarfs the encoder's.

Phase 6 is the equal-bytes control, and it is the one that decides whether a
frame-versus-erasure-code ranking means anything: charged the same bytes on air,
the Reed–Solomon arm is the cheaper encoder on every build measured.

---

## 4. Sanity targets, not values to reproduce

From `../../../results/encoder-energy/devices/wb55-cortex-m4f/results/`, 17 Aug 2026, at
**32 MHz**, shunt 99.2 Ω, V_MCU 3.25 V. Those readings were taken in fixed-phase
mode (see `../README.md`), so treat these as a check that your rig works, not as
digits to match.

| Phase | cycles/call | plateau (mV) | energy (µJ) |
|---|---|---|---|
| 1 idle | — | 68.4 | — |
| 2 `frame_f32` | 4 708 | 70.3 | 0.3389 |
| 3 `frame_q15` | 5 141 | 69.2 | 0.3642 |
| 4 `rs_8_4` | 7 957 | 68.2 | 0.5556 |
| 5 `repeat` | 422 | 68.4 | 0.0296 |
| 6 `rs_8_4_32b` | 4 022 | 68.2 | 0.2808 |

Only `frame_f32` moves the rail measurably (+1.9 mV), and only because the FPU
runs. Everything else sits within 1 mV of idle.

**Two checks before you believe a run:**

1. Every `cycles/call` must be far greater than 50. If one collapses, the
   optimiser removed the work and the number is meaningless.
2. Phases 3–6 must come out **identical** to the soft-float build's, to the
   digit. They contain no floating point, so changing the ABI cannot alter what
   they execute. This is the control that would have caught the 14 Aug fault
   immediately. If it fails, stop and find out why before recording anything.

Do not hand-multiply power by time. Use
`../../../results/encoder-energy/analysis/staircase_energy.py`.

---

## 5. What is not here

The `-D FIXED_PHASE=n` mode, which runs one codec per binary and lets you read a
constant off a meter with no scope at all. It is still in the shared source at
`../../shared/encoder-energy/main.cpp`, and it is what produced the published
Table III. See `../README.md`.
