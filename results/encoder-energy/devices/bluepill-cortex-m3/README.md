# Blue Pill STM32F103C8 — Cortex-M3, Experiment 1

The real-world no-FPU arm. The WB55's soft-float build (A2) shows what happens
when the FPU is taken away from a given core; this board shows what happens on a
core that never had one, on genuinely different silicon at a different clock.
The two answer different questions and the paper needs both.

**There is no firmware in this folder, and there must not be.** The firmware is
`../../../../firmware/shared/encoder-energy/`, one source built for three targets. This folder holds only
the build invocation, the wiring, the procedure, and the numbers obtained. The
reasoning is in `../wb55-cortex-m4f/README.md` §5 and is worth reading: two
builds drifting apart in source already voided one round of published results.

---

## 1. Build

| Build | Env | Core | Float |
|---|---|---|---|
| A3 | `bluepill` | Cortex-M3 @ 72 MHz | none exists — software emulation, no choice to make |

From `code/firmware/shared/encoder-energy/`:

```
pio run -e bluepill -t upload
```

Same `-O2`, same source, same everything as the WB55 builds. The env adds
`-D PIO_FRAMEWORK_ARDUINO_ENABLE_CDC -D USBCON` because of how results come
back from this board — see "Serial", below.

---

## 2. Wiring

### Flashing: through the F407 Discovery's ST-Link

The Blue Pill has no debug probe of its own. It is flashed here using the
**ST-Link built into an STM32F407 Discovery board**, wired as an external probe:

1. **Remove both CN3 jumpers** on the Discovery. This is what disconnects the
   on-board ST-Link from the Discovery's own F407 and frees it to drive an
   external target. Leaving them on is the usual reason nothing is found.
2. Wire **CN2** on the Discovery to the Blue Pill's SWD header:

   | Discovery CN2 pin | Blue Pill |
   |---|---|
   | 2 | TCK / SWCLK |
   | 4 | TMS / SWDIO |
   | 3 | GND |
   | 1 | VCC (3.3 V) |
   | 5 | RST |

3. **Power the Blue Pill from its own USB connector as well.** The SWD VCC line
   is a reference, not a supply; the board needs its own power or the probe will
   connect intermittently or not at all. This is the single most common failure
   on this setup.

The upload target is pinned to the Discovery's probe serial in
`../../platformio.ini`:

```
upload_protocol = stlink
upload_flags = -c;adapter serial 37FF6F06504E343415451643
```

Two ST-Link probes are attached to this machine — this one and the Nucleo's.
Pinning the serial is what guarantees a Blue Pill build cannot land on the WB55
(or vice versa). An unpinned upload takes whichever probe is enumerated first,
and the resulting measurement is of an image you did not think you flashed.
Confirm the target on connect: device ID should read **0x410**.

### Serial: the target's own USB, not the probe

The F407 Discovery's ST-Link is an older revision with **no Virtual COM Port**,
so results cannot come back over the debug probe. Instead the firmware is built
with USB-CDC enabled and prints over the **Blue Pill's own USB connector**,
which enumerates as a serial port (COM9 on this machine). 115200 8N1.

That is the reason for `PIO_FRAMEWORK_ARDUINO_ENABLE_CDC` and `USBCON` in the
env, and it is also why the Blue Pill needs its own USB cable regardless of the
power question above.

**Close the terminal before taking any current reading.** USB traffic adds
current directly to the rail being measured.

### Marker GPIO

**PA8**, the same pin as on the WB55 — the firmware is the same source. Scope
CH2, 1 V/div, trigger rising. Pulse counts identify the phase:

| Pulses | Phase |
|---|---|
| 1 | idle baseline (mandatory) |
| 2 | `frame_f32` |
| 3 | `frame_q15` |
| 4 | `rs_8_4` |
| 5 | `repeat` |
| 6 | `rs_8_4_32b` |

### The shunt — and which one

**1 Ω** on this board, in the 3V3 supply line, not the 99.2 Ω used on the WB55.
The F103 draws about **31 mA** at 72 MHz — roughly 45× the WB55's current — so
1 Ω gives a comfortable ~31 mV, while 99.2 Ω would drop over three volts and
brown the board out. Match the shunt to the plane: 99.2 Ω for the sub-milliamp
MCU rail, 1 Ω for the tens-of-milliamps rails.

As measured: a donor 3V3 supply → 1 Ω shunt → the Blue Pill's **3.3 V pin**,
with USB disconnected so the board is back-powered through its 3.3 rail. Fluke
179 across the shunt in DC mV. Note that the donor sags to **2.93 V** at the
board under ~35 mA; that is within the F103's 2.0–3.6 V spec, and cycle counts
are voltage-independent, but the measured 2.93 V is what must enter the power
calculation, not a nominal 3.3.

Note the board's always-on power LED draws roughly 2 mA. It is constant across
phases and cancels in phase-to-phase differences, but it is in the absolute
figures — say so when quoting them.

---

## 3. What to record

The serial cycle table verbatim (the `SystemCoreClock Hz` and `FPU` lines
identify the build), the shunt voltage in each plateau by mean-over-window, the
measured shunt value, and the measured supply voltage at the board.

```
I_net  = (V_phase - V_idle) / R_shunt
t_call = cycles_per_call / 72e6
E_call = V_supply * I_net * t_call
```

### Sanity checks that catch a bad run

1. **Every `cycles/call` must be far above 50.** Below that the optimiser
   deleted the encode and the benchmark is timing nothing. On this board
   `frame_f32` runs to tens of thousands of cycles, so a small number here is
   unmistakable.
2. **All zeros** → the DWT counter is not running; flash once via the debugger.
   The firmware prints a warning.
3. **The cross-build integer control.** This board has only one build, so the
   control cannot be run *within* it. Run it on the WB55 instead
   (`../wb55-cortex-m4f/README.md`, check 3) and only then trust that the
   firmware in `../../../../firmware/shared/encoder-energy/` is behaving; this board inherits that evidence.
   What can be checked here: `frame_q15`, `rs_8_4`, `repeat` and `rs_8_4_32b`
   should stand in roughly the same *ratios* to one another as on the WB55,
   since none of them touches the FPU. A wildly different ratio pattern means
   something other than the core changed.
4. **Reproduce it.** Reflash, reset, re-read.

---

## 4. Results actually obtained

In `results/`:

| File | What it holds |
|---|---|
| `cycles_2026-08-17.txt` | **The current cycle counts.** Barrier-guarded firmware, includes the `rs_8_4_32b` arm, plus a second-board reproduction. Read this one first — it supersedes the 14 Aug figures entirely |
| `energy_2026-08-17.txt` | **The current energy figures.** Per-phase current staircase, power, and E = P x t recomputed against the 17 Aug cycles. This is the file Fig. 7 reads |

The 14 Aug records (`results_bluepill.txt`, `results_bluepill_runB_energy.txt`)
are **VOID** — they multiplied valid power readings by cycle counts from a
different build — and are not shipped with this artifact. `energy_2026-08-17.txt`
opens with the full post-mortem of why.

### Cycle counts — 17 Aug 2026, barrier-guarded firmware, 72 MHz, `-O2`

| Codec | cycles/call | µs/call | cycles/op |
|---|---|---|---|
| `frame_f32` | 84719 | 1176.65 | 165.47 |
| `frame_q15` | 10285 | 142.85 | 20.09 |
| `rs_8_4` | 12139 | 168.60 | 47.42 |
| `repeat` | 630 | 8.75 | 4.92 |
| `rs_8_4_32b` | 5985 | 83.12 | 46.76 |

Every count is far above 50, so nothing was optimised away. The cross-ABI
integer control does not apply on this board — there is no FPU and therefore no
second ABI to compare against; it applies to the WB55 pair, where it passes.

**Reproduced on a second board.** A second Blue Pill was flashed from the same
firmware and measured by the same procedure (USB CDC readout throughout, to keep
the comparison free of the readout-method confound that voided an earlier
round). The result was identical on every codec, to the digit. That is the
expected outcome rather than a surprise: cycle counts are deterministic for one
binary on one core at one clock, and the F103 has no cache and no frequency
scaling, so there is no mechanism by which two parts of the same device could
differ. What the agreement buys is the assurance that the measurement is a
property of the *part* rather than of an individual board, and a check that the
whole procedure survives a full disconnect, rewire and reflash.

⚠ **Provenance gap.** The second board's 96-bit unique device ID was logged
(`066B0033 36375930 43052836`, read from `0x1FFFF7E8`); the first board's was
not, so the two runs cannot be *proven* after the fact to come from different
silicon. **Protocol fix, applied from now on: read and log the UID with every
board measurement.** It is one command:

```
STM32_Programmer_CLI -c port=SWD sn=<probe> mode=UR -r32 0x1FFFF7E8 0x0C
```

### How much the correction moved things

The 14 Aug figures were `frame_f32` 85027, `frame_q15` 9492, `rs_8_4` 7217,
`repeat` 1096. Those came from a session in which the dead-code guard was a
checksum and the two WB55 builds had drifted apart in source. `rs_8_4` is
**68 percent adrift** from today's value and `repeat`, the floor every ratio is
taken against, was inflated by three quarters. Do not use them.

The correction also **reverses a reported finding**. The 14 Aug write-up
recorded an ordering inversion between the two integer codecs — RS cheaper than
the q15 frame on the M3 (7217 against 9492) while the frame won on the M4. With
the corrected firmware the M3 gives `rs_8_4` 12139 against `frame_q15` 10285, so
the q15 frame is cheaper on this board too, and that particular inversion does
not survive. The equal-bytes comparison is a separate question and goes the
other way on both boards: `rs_8_4_32b` 5985 against `frame_q15` 10285 here
(RS 1.72× cheaper) and 4022 against 5141 on the WB55 (RS 1.28× cheaper), neither
of which involves the FPU.

### Power staircase (14 Aug; 1 Ω shunt, 2.93 V at the board)

| Phase | V_shunt | I | P |
|---|---|---|---|
| idle | 31.2 mV | 31.2 mA | 91.4 mW |
| `frame_f32` | 31.3 mV | 31.3 mA | 91.7 mW (= idle; soft-float is register-bound) |
| `frame_q15` | 32.4 mV | 32.4 mA | 94.9 mW (+3.8%) |
| `rs_8_4` | 34.1 mV | 34.1 mA | 99.9 mW (+9.3%; GF table lookups are bus traffic) |
| `repeat` | 35.1 mV | 35.1 mA | 102.8 mW (+12.5%; pure memory streaming) |

⚠ The 14 Aug energy figures (`frame_f32` 108.3 µJ, `frame_q15` 12.5 µJ,
`rs_8_4` 10.0 µJ, `repeat` 1.57 µJ) were computed as `P × t` from the **14 Aug
cycle counts**, which are superseded, so every one of them is void. The per-phase
*power* readings above were never in doubt — they are a direct measurement of the
same five phases — and the energy column was recomputed from the 17 Aug cycles
on 17 Aug. Those recomputed figures, not these, are what the paper publishes;
they are in `results/energy_2026-08-17.txt`.

Two findings from the power data are robust either way: the platform gap dwarfs
every codec-vs-codec difference (the same encode costs about two orders of
magnitude more here than on the low-power M4), and the *power signature* differs
by microarchitecture — on the WB55 the only measurable bump is the FPU itself,
whereas here power tracks memory and bus activity, which is why `repeat` is the
*highest*-power phase despite being the cheapest in energy. Rankings are set by
time on both boards.

---

## 5. Status

**Cycle counts: current.** Re-measured 17 Aug 2026 with the barrier-guarded
firmware, including the `rs_8_4_32b` arm, and reproduced on a second board.

**Energy: needs recomputation.** The power staircase (14 Aug) stands, but the
energy figures derived from it used the superseded cycle counts. Recompute
`E = P × t` with `t = cycles / 72e6` from `cycles_2026-08-17.txt` before
publishing the encoder-plane energy table.

**Optional, not blocking:** re-run the current staircase itself with the current
firmware, so that the power and cycle measurements come from one session and one
image. The codecs' *power* is not expected to move — the correction removed a
checksum, not arithmetic the codecs perform — but measuring both together closes
the last gap between the two halves of the number.

---

## 6. Reproducing the measured run

**Firmware: `../../../../firmware/shared/encoder-energy/`, the only copy** — the same source the WB55 builds,
so the M3 is a third target and not a third program.

**One phase per binary, selected at compile time.** Run from `encoder-energy/`:

| Phase | Codec | Build and flash |
|---|---|---|
| 1 | idle baseline (`nop`) | `PLATFORMIO_BUILD_FLAGS="-D FIXED_PHASE=1" pio run -e bluepill -t upload` |
| 2 | `enc_frame_f32` | `PLATFORMIO_BUILD_FLAGS="-D FIXED_PHASE=2" pio run -e bluepill -t upload` |
| 3 | `enc_frame_q15` | `PLATFORMIO_BUILD_FLAGS="-D FIXED_PHASE=3" pio run -e bluepill -t upload` |
| 4 | `enc_rs_8_4` | `PLATFORMIO_BUILD_FLAGS="-D FIXED_PHASE=4" pio run -e bluepill -t upload` |
| 5 | `enc_repeat` | `PLATFORMIO_BUILD_FLAGS="-D FIXED_PHASE=5" pio run -e bluepill -t upload` |
| 6 | `enc_rs_8_4_32b` | `PLATFORMIO_BUILD_FLAGS="-D FIXED_PHASE=6" pio run -e bluepill -t upload` |

Phase 1 is the idle baseline every net figure is measured against. Results:
`results/cycles_2026-08-17.txt` and `results/energy_2026-08-17.txt`.

`pio` is not on PATH on the author's machine; invoke it as
`~/.platformio/penv/Scripts/pio.exe`, or work in the PlatformIO IDE terminal.
