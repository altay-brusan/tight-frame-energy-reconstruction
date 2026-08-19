# Blue Pill STM32F103C8, Cortex-M3, **no FPU exists** — build A3

Encoder-plane energy on a part that has no floating-point unit at all. Against
the two WB55 builds this separates *the platform* from *the float ABI*: the WB55
soft-float build emulates float on silicon that could have done it in hardware,
while this part has no choice.

---

## 1. Build

```
pio run -t upload -t monitor
```

Serial is **USB-CDC on the Blue Pill's own USB connector** — the F407
Discovery's older ST-Link has no VCP, so the cycle table comes over the target's
USB, not the probe's. Hence the `-D PIO_FRAMEWORK_ARDUINO_ENABLE_CDC -D USBCON`
in `platformio.ini`.

`upload_flags` pin the Discovery's ST-Link by serial (`37FF6F06…`) so a Blue
Pill upload never lands on the WB55.

---

## 2. Wiring — and why this board is the awkward one

**There is no shunt.** The Blue Pill has no IDD jumper: unlike the Nucleo's JP3,
there is nowhere to break the MCU rail. Inserting a shunt by hand forces the
board onto USB for serial, which puts a **second supply** on the rail that
bypasses the shunt *and* back-feeds the regulator output.

So: power the board from a bench PSU at **3.3 V**, take the current from the
**PSU's own readout**, and leave USB unplugged. One supply, no shunt, nothing to
bypass.

This is exactly what the marker-pulse build buys you here. You need USB only
once, at the start, to read the cycle table; after that the marker pin tells you
which phase you are in, so you can unplug USB and let the staircase run. The
alternative mode needs a reflash per phase to achieve the same thing.

> **Read the cycle table first, over USB, on a separate run.** Then unplug USB,
> power from the PSU alone, and let the staircase run. Do not try to do both at
> once: the numbers from a run with two supplies attached are wrong, and the
> first run of 17 Aug had to be discarded for exactly that — the F407's SWD
> 3.3 V line was still attached while the PSU also fed the rail, so the PSU
> readout showed only its own share of the load.

### The marker

**PA8** → scope CH2. Trigger CH2 rising. A scope ground is not a supply, so the
probe can stay attached during the measurement; a USB cable cannot.

---

## 3. The six phases

Identical to the WB55 builds — 1 `idle`, 2 `frame_f32`, 3 `frame_q15`,
4 `rs_8_4`, 5 `repeat`, 6 `rs_8_4_32b`. See
`../encoder-wb55-cortex-m4f-hardfloat/README.md` §3.

---

## 4. Sanity targets, not values to reproduce

From `../../../results/encoder-energy/devices/bluepill-cortex-m3/results/`, 17 Aug 2026, at
**72 MHz**, 3.3 V, whole board via the PSU readout. Taken in fixed-phase mode
with peripherals quieted — see `../README.md`.

| Phase | cycles/call | current (mA) | energy (µJ) |
|---|---|---|---|
| 1 idle | — | 26 | — |
| 2 `frame_f32` | 84 719 | 28 | 108.72 |
| 3 `frame_q15` | 10 285 | 29 | 13.67 |
| 4 `rs_8_4` | 12 139 | 30 | 16.69 |
| 5 `repeat` | 630 | 35 | 1.01 |
| 6 `rs_8_4_32b` | 5 985 | 30 | 8.23 |

Note the boundary: these are **whole-board** figures, because there is nowhere
to isolate the MCU rail. The WB55 figures are MCU-rail figures at JP3. The two
are not the same quantity and must not be tabulated as though they were — which
is why the platform factor is taken from the *cycle counts*, not from the
currents.

**Two things in this table look wrong and are not:**

- `repeat` draws the **most** current of any phase (+9 mA over idle) and costs
  the **least** energy, because it finishes in 630 cycles. Ranking by current
  and ranking by energy give opposite answers here. Energy is the quantity that
  matters. The leading explanation — a tight load/store loop keeping the bus
  busy — is still a hypothesis, not a finding.
- The 1 mA display step is coarse relative to the +2 to +4 mA steps, so the
  `frame_f32` / `frame_q15` / `rs_8_4` ordering **by current** carries no
  weight. `frame_q15` in particular moved 27→29 mA between two runs that were
  both reported steady, and that shift is unexplained. Only the `repeat` step is
  comfortably outside the uncertainty.

Cycle counts, by contrast, reproduce to the digit across two boards.

---

## 5. What is not here

The `-D FIXED_PHASE=n` mode, which is what produced the published Table III on
this board. It remains in `../../shared/encoder-energy/main.cpp`. See
`../README.md`.
