# NUCLEO-WB55RG — Cortex-M4F, Experiment 1

The primary board of the encoder-energy experiment, and the only one that can
answer the question the experiment was designed around, because it is the only
one where the *same silicon at the same clock* can be run with and without
hardware floating point.

**There is no firmware in this folder, and there must not be.** The firmware is
`../../../../firmware/shared/encoder-energy/`, one source built for three targets. This folder holds only
what is specific to this board: how to build for it, how to wire it, what to
record, and what was recorded. See "Why the firmware is not here", below.

---

## 1. The board and its two builds

| Build | Env | Core | Float ABI | What it is for |
|---|---|---|---|---|
| A1 | `wb55` | Cortex-M4F @ 32 MHz (STM32duino) | **Hardware** (`-mfloat-abi=hard`, FPv4-SP-D16) | the FPU present |
| A2 | `wb55_softfloat` | the same chip, the same clock | **Software** (`-mfloat-abi=soft`) | the FPU absent |

A1 versus A2 is the most rigorous cell in the project. Identical chip, identical
clock, identical flash, identical `-O2`, identical source — only the float ABI
moves. No reviewer can attribute the difference to the board.

### Exact build commands

Run from `code/firmware/shared/encoder-energy/` (the directory holding `platformio.ini`):

```
pio run -e wb55           -t upload      # A1, hardware float
pio run -e wb55_softfloat -t upload      # A2, software float
```

`pio` is PlatformIO Core 6.1.19 at
`%USERPROFILE%\.platformio\penv\Scripts\pio.exe`. Compile-only (no board
attached) is `pio run -e wb55`.

Verify the ABI actually changed rather than trusting the flag — the Arduino core
has been known to re-add it:

```
arm-none-eabi-readelf -A .pio/build/wb55/firmware.elf | grep -i vfp
arm-none-eabi-readelf -A .pio/build/wb55_softfloat/firmware.elf | grep -i vfp
```

A1 must show `Tag_ABI_VFP_args: VFP registers`; A2 must show no `Tag_FP_arch`
and no `Tag_ABI_VFP_args` at all. The firmware also prints the answer at boot
(`FPU : HARDWARE` / `FPU : NONE - software float emulation`), which is the
quicker check and the one to paste into the results file.

### Flashing, and why the ST-Link serial is pinned

`upload_flags = -c;adapter serial 066DFF485648756687033119` in
`../../../../firmware/shared/encoder-energy/platformio.ini` is **this board's own on-board ST-Link**. Two ST-Link
probes are attached to this machine (this one and the F407 Discovery's, which is
used to flash the Blue Pill). Without the pin, an upload picks whichever probe
OpenOCD finds first, and a WB55 build can land on the wrong target — or worse, a
Blue Pill build can land here and you measure the previous image without knowing
it. Pin the serial; do not remove it.

To trigger a run without re-flashing (a fresh reset restarts the cycle table):

```
"C:\Program Files\STMicroelectronics\STM32Cube\STM32CubeProgrammer\bin\STM32_Programmer_CLI.exe" ^
    -c port=SWD sn=066DFF485648756687033119 -rst
```

---

## 2. Wiring

### Serial

The ST-Link on the Nucleo provides a **Virtual COM Port** (it was COM8 on this
machine). 115200 8N1. No external USB-serial adapter is needed on this board.

```
pio device monitor -e wb55        # or any terminal at 115200
```

**Close the terminal before taking any current reading.** USB traffic adds
current, and it lands inside the measurement window.

### Marker GPIO

**PA8**, exposed as `D6` on the Nucleo's Arduino header. Scope CH2 here, 1 V/div,
trigger on the rising edge. The pin pulses N times to announce phase N, then
holds HIGH for the whole 5 s measurement window.

| Pulses | Phase |
|---|---|
| 1 | idle baseline — **mandatory**, the encoder's cost is the *difference* |
| 2 | `frame_f32` |
| 3 | `frame_q15` |
| 4 | `rs_8_4` |
| 5 | `repeat` |
| 6 | `rs_8_4_32b` (the equal-bytes control arm) |

### The shunt — and which one

Put the shunt in series with the MCU supply at the **IDD jumper JP3**
(`VDD_MCU`), per UM2819. Measuring there excludes the ST-Link, the LEDs and the
board's other rails, which is the difference between measuring an MCU and
measuring a development board.

Use the **99.2 Ω** shunt on this board, not the 1 Ω one. The WB55 draws about
**0.69 mA** in these phases; across 1 Ω that is 0.7 mV, which is at the noise
floor of the meter and was in fact the source of a spurious reading in the
first session. Across 99.2 Ω the same current gives 68 mV, comfortably readable.
(The 1 Ω shunt belongs on the ESP node in Experiment 2, where the current is
tens of milliamps.) Measure the shunt's true resistance before use and record
it — 99.2 Ω is a measured value, not a nominal one.

```
3V3 ──[ 99.2 Ω ]── JP3 / VDD_MCU
        │      │
      CH1+   CH1-        DC coupled; or a Fluke 179 across the shunt in DC mV
```

`V_supply` is measured at the **board side** of the shunt (3.32 V measured on
the 3V3 rail; ~3.25 V at V_MCU under load).

---

## 3. What to record

1. The full serial cycle table, verbatim, with the `SystemCoreClock Hz` and
   `FPU` lines — those two are what make the file self-identifying.
2. The shunt voltage in each of the six plateaus, read with the meter's or the
   scope's **mean-over-window** function. Never by eye.
3. The measured shunt resistance and the measured `V_supply`.
4. The clock. STM32duino clocks this board at **32 MHz**, not the part's 64 MHz
   maximum. Cycles per call are clock-independent; microseconds and joules are
   not. Whichever clock is used, A1 and A2 must use the same one.

Then compute:

```
I_net  = (V_phase - V_idle) / R_shunt
t_call = cycles_per_call / core_clock_hz
E_call = V_supply * I_net * t_call            (x 1e6 for uJ)
```

### Sanity checks that catch a bad run

Apply all four. Each one has caught a real fault in this experiment.

1. **Every `cycles/call` must be far above 50.** A figure of order ten means the
   optimiser deleted the encode and you are timing an empty loop. (The guard
   against this is the zero-cost asm barrier in `../../../../firmware/shared/encoder-energy/codecs.c`; read
   its comment before touching it.)

2. **All cycle counts zero.** The DWT counter is not running. Flash once through
   the debugger to enable the debug block. The firmware prints a warning.

3. **THE CONTROL — the integer codecs must be identical across the two float
   ABI builds.** `frame_q15`, `rs_8_4`, `repeat` and `rs_8_4_32b` use no
   floating point at all, so they cannot know whether floats are done in
   hardware. If they differ by more than a cycle or two, **the two builds are
   not the same source and the FPU comparison is void — stop and find out why.**
   This is not a formality. On 14 Aug 2026 they differed by up to 63 percent,
   that was published as an unexplained "anomaly", and the cause turned out to
   be that the two builds had been compiled with different dead-code guards.
   Reporting this control is the evidence that the builds differ only as
   claimed.

4. **Reproduce it.** Reflash, reset, re-read. These numbers are deterministic to
   the digit; anything that moves between runs is a fault in the setup, not
   noise to be averaged.

---

## 4. Results actually obtained

In `results/`:

| File | What it holds |
|---|---|
| `cycles_2026-08-17.txt` | **The definitive table.** Both builds from identical source with the zero-cost barrier, plus the `rs_8_4_32b` control arm, plus the full post-mortem of what went wrong on 14 Aug. Read this one first. |
| `energy_2026-08-17.txt` | **The current energy figures.** Shunt method, both float ABIs, E = P x t against the cycles above. This is the file Fig. 7 reads |

The 14 Aug records (`results_wb55_hardfpu_arduino.txt`,
`results_wb55_softfpu_arduino.txt`, `results_wb55_runB_energy.txt`) are **VOID**
— that round multiplied a valid power reading by cycle counts from a different
build, and had no equal-bytes control arm — and are not shipped with this
artifact. Both 17 Aug files open with the post-mortem, including the probe-fault
lesson: an early 7.1 mV plateau reading was spurious, and two independent shunt
values (1 Ω and 99.2 Ω) were used to cross-validate 0.69 mA.

The definitive cycle table (identical source, zero-cost barrier, 17 Aug):

| Codec | hard-FPU | soft-float | ratio | cycles/op |
|---|---|---|---|---|
| `frame_f32` | 4708 | 52462 | 11.14 | 9.20 → 102.5 |
| `frame_q15` | 5141 | 5141 | 1.000 | 10.04 |
| `rs_8_4` | 7957 | 7959 | 1.000 | 31.08 |
| `repeat` | 422 | 421 | 0.998 | 3.30 |
| `rs_8_4_32b` | 4022 | 4023 | 1.000 | 31.42 |

The control passes: every integer codec is identical across the float ABI to
within two cycles.

Power was flat across codecs on this board to about 1.5 percent (≈0.69 mA,
≈21 µA/MHz at 32 MHz), so energy follows cycles directly. The one exception is
`frame_f32` in the hard-float build, which is +2.8 percent — that is the FPU's
own power signature.

The Blue Pill arm was re-measured with the same firmware on the same day, so the
cross-board rows of the encoder-plane table are now built from one image
throughout. See `../bluepill-cortex-m3/README.md` — including the one item still
outstanding there, its energy column.

---

## 5. Why the firmware is not here

Because a published measurement was already invalidated by exactly the failure
this structure prevents.

A1 and A2 are only comparable if they are the same source. On 14 Aug 2026 they
were not: the two builds carried different versions of the dead-code-elimination
guard, and the resulting table was reported as a controlled FPU comparison when
it was nothing of the kind. "One source, many targets" is therefore a
**correctness property of this experiment**, not a convenience or a matter of
taste, and the layout of this artifact enforces it: there is exactly one copy of
the encoder, at `../../../../firmware/shared/encoder-energy/`, and `../../../../firmware/shared/encoder-energy/platformio.ini` aims it at each
target. Device folders describe devices. If you ever find yourself copying a
`.c` file into one of them, you are recreating the fault.

The same applies to `../../cubeide/`, which holds only the HAL-free driver its
route needs and instructs you to copy the codecs in from `../../../../firmware/shared/encoder-energy/`.

---

## 6. Reproducing the measured run

**Firmware: `../../../../firmware/shared/encoder-energy/`, the only copy.** Both builds on this board come
from it unchanged — that is what makes A1 against A2 a controlled comparison, and
it is not negotiable: a round was already voided by two builds that had drifted
apart in source.

**One phase per binary, selected at compile time**, so the shunt voltage is
constant and a DMM reading replaces a scope session. Run from `encoder-energy/`,
once with `-e wb55` (A1, hardware FPU) and again with `-e wb55_softfloat` (A2,
software float, the same silicon and clock):

| Phase | Codec | Build and flash |
|---|---|---|
| 1 | idle baseline (`nop`) | `PLATFORMIO_BUILD_FLAGS="-D FIXED_PHASE=1" pio run -e wb55 -t upload` |
| 2 | `enc_frame_f32` | `PLATFORMIO_BUILD_FLAGS="-D FIXED_PHASE=2" pio run -e wb55 -t upload` |
| 3 | `enc_frame_q15` | `PLATFORMIO_BUILD_FLAGS="-D FIXED_PHASE=3" pio run -e wb55 -t upload` |
| 4 | `enc_rs_8_4` | `PLATFORMIO_BUILD_FLAGS="-D FIXED_PHASE=4" pio run -e wb55 -t upload` |
| 5 | `enc_repeat` | `PLATFORMIO_BUILD_FLAGS="-D FIXED_PHASE=5" pio run -e wb55 -t upload` |
| 6 | `enc_rs_8_4_32b` | `PLATFORMIO_BUILD_FLAGS="-D FIXED_PHASE=6" pio run -e wb55 -t upload` |

Phase 1 is mandatory, not optional: every net figure is measured against it. Free
running without `FIXED_PHASE`, the same firmware walks all six as a marked
staircase and prints the cycle table. Results: `results/cycles_2026-08-17.txt`
and `results/energy_2026-08-17.txt`.

`pio` is not on PATH on the author's machine; invoke it as
`~/.platformio/penv/Scripts/pio.exe`, or work in the PlatformIO IDE terminal.
