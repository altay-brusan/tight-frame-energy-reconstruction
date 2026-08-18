# Experiment 1 — encoder-plane energy

**What this measures.** How much energy the sender node spends *computing* its
redundancy, per scheme, and whether the ranking between schemes changes with the
processor. No transmission is involved anywhere: one board on the bench, radio
off, scope on the supply. Nothing can go wrong with a link that does not exist,
which is why this experiment is done first.

> This is a hypothesis under test, not a prediction being confirmed. Several
> plausible theoretical arguments in this project have already been falsified by
> measurement. If the ranking does not invert, report that.

---

## Layout, and the one rule that governs it

```
encoder-energy/
  platformio.ini        THE build file: one source -> three targets
  firmware/             THE SHARED SOURCE. Compiled unchanged for all three.
  cubeide/              the STM32CubeIDE route: its driver + instructions only
  devices/
    wb55-cortex-m4f/    build A1 + A2: wiring, procedure, results
    bluepill-cortex-m3/ build A3:      wiring, procedure, results
```

**The encoder exists exactly once, in `firmware/`.** The device folders hold
device-specific material — the build invocation, the wiring, the shunt, what to
record, what was recorded — and point back here for the code. `cubeide/` holds
only the HAL-free driver that route needs and tells you to copy the codecs in
from `firmware/`.

This is a correctness property of the experiment, not tidiness. Build A1 and
build A2 are the same chip at the same clock with only the float ABI changed;
that claim is true only if the source is byte-identical. On 14 Aug 2026 it was
not — the two builds carried different dead-code-elimination guards — and a
published table described as a controlled FPU comparison was nothing of the
kind. The fault is documented in
`devices/wb55-cortex-m4f/results/results_wb55_REMEASURED_2026-08-17.txt` and in
the `SINK` comment in `firmware/codecs.c`. Do not reintroduce a second copy of
the encoder under any circumstances.

The standing defence against a recurrence is the **integer-codec control**: the
codecs that use no floating point must produce identical cycle counts in both
float-ABI builds. Reporting that they do is the evidence that the builds differ
only as claimed.

---

## The five codecs

All at 2× redundancy, all encoding the same 16-sample signal vector per call.

| Scheme | Arithmetic | Ops/call | Wire size |
|---|---|---|---|
| `frame_f32` | float32 MAC, `y = Fᵀx`, n=16 → m=32 | 512 | 64 B → 128 B |
| `frame_q15` | int16 MAC, int32 accumulate, same dims | 512 | 32 B → 64 B |
| `rs_8_4` | GF(256) MAC, 4 data → 4 parity packets of 16 B | 256 | 64 B → 128 B |
| `repeat` | byte copy — the zero-arithmetic floor | 128 | 64 B → 128 B |
| `rs_8_4_32b` | GF(256) MAC, 4 data → 4 parity packets of 8 B | 128 | 32 B → 64 B |

**Normalise per SIGNAL VECTOR, not per byte.** All five process the same
16-sample signal; `frame_q15` simply represents it in 2 bytes per sample instead
of 4, so its wire size is half. A per-byte comparison of `frame_q15` against
`rs_8_4` charges RS for twice the payload and is invalid. `rs_8_4_32b` exists to
make the equal-bytes comparison exact: it protects the same 32 bytes at the same
2× redundancy as `frame_q15`.

**On the dead-code guard.** Each encoder ends in a zero-instruction asm barrier
that stops `-O2` deleting work whose output is never observed. It costs exactly
zero cycles. It replaced a checksum, which cost 1.83–2.13 cycles per *output*
byte and therefore taxed each codec in proportion to how much it emitted rather
than how much it computed — inflating `repeat`, the floor every ratio is taken
against, by 55 percent. Read the comment in `firmware/codecs.c` before touching
it.

---

## The three builds

| Build | Board | Float ABI | Command (from this directory) |
|---|---|---|---|
| A1 | NUCLEO-WB55RG | hardware | `pio run -e wb55 -t upload` |
| A2 | NUCLEO-WB55RG | **software — same silicon, same clock** | `pio run -e wb55_softfloat -t upload` |
| A3 | Blue Pill F103 | none exists | `pio run -e bluepill -t upload` |

`pio run` with no `-e` compiles all three and flashes nothing — the quick check
that the shared source still builds everywhere. `-O2` throughout; record it.

Two ways to build, both from the same `firmware/`:

- **PlatformIO** (`platformio.ini`) — the route used for every result in
  `devices/*/results/`. The sketch also opens directly in the Arduino IDE with
  the STM32duino core.
- **`cubeide/`** — the same codecs behind a HAL-free driver, for when the
  Arduino core fights the soft-float flags. This is where the A1/A2 ABI switch
  can be made in project settings instead. See `cubeide/README.md`.

---

## Running it

### Run A — cycle counts (no instruments needed)

Flash, open the serial monitor at 115200, press reset, save the printed table
into the relevant `devices/*/results/`. The firmware prints its own clock and
FPU status, which is what makes a results file self-identifying.

### Run B — current staircase (shunt + scope or DMM)

After printing, the firmware loops forever: the marker GPIO (PA8) pulses N times
to announce phase N, holds HIGH for a 5 s measurement window, then idles 2 s.
Phase 1 is the **idle baseline and is mandatory** — the encoder's cost is the
difference from it, and the board's own consumption is far larger than the
encoder's.

```
I_net  = (V_phase - V_idle) / R_shunt
t_call = cycles_per_call / core_clock_hz
E_call = V_supply * I_net * t_call            (x 1e6 for uJ)
```

Read every plateau with the instrument's **mean-over-window** function, never by
eye, and **close the serial terminal first** — USB traffic adds current.

Which shunt goes where, and why: **99.2 Ω on the WB55** (it draws ~0.69 mA, so
1 Ω would give 0.7 mV, at the noise floor — this caused a spurious reading in
the first session), **1 Ω on the Blue Pill** (~31 mA, where 99.2 Ω would brown
the board out). Measure the shunt before use; 99.2 Ω is a measured value.

Per-board wiring, jumpers, probe serials and sanity checks are in the device
READMEs — they differ substantially and the differences matter:

- [`devices/wb55-cortex-m4f/README.md`](devices/wb55-cortex-m4f/README.md)
- [`devices/bluepill-cortex-m3/README.md`](devices/bluepill-cortex-m3/README.md)

---

## Where the results stand

**WB55 (A1/A2)** — re-measured 17 Aug 2026 from identical source with the
zero-cost barrier. The control passes. Definitive table:

| Codec | hard-FPU | soft-float | ratio |
|---|---|---|---|
| `frame_f32` | 4708 | 52462 | 11.14 |
| `frame_q15` | 5141 | 5141 | 1.000 |
| `rs_8_4` | 7957 | 7959 | 1.000 |
| `repeat` | 422 | 421 | 0.998 |
| `rs_8_4_32b` | 4022 | 4023 | 1.000 |

Active power is codec-invariant on this board to ~1.5 percent, so energy follows
cycles directly and every ratio above is also an energy ratio.

**Blue Pill (A3)** — re-measured 17 Aug 2026 with the same corrected firmware,
and reproduced on a second board to the digit:

| Codec | cycles/call | cycles/op |
|---|---|---|
| `frame_f32` | 84719 | 165.47 |
| `frame_q15` | 10285 | 20.09 |
| `rs_8_4` | 12139 | 47.42 |
| `repeat` | 630 | 4.92 |
| `rs_8_4_32b` | 5985 | 46.76 |

Two things the correction changed on this board. `repeat`, the floor every ratio
is taken against, drops from 1096 to 630, and `rs_8_4` moves by 68 percent
(7217 → 12139). And the 14 Aug write-up's reported integer-codec inversion —
RS cheaper than the q15 frame on the M3 but not on the M4 — **does not survive**:
`frame_q15` (10285) is now cheaper than `rs_8_4` (12139) here as well. The
equal-bytes comparison is a different question and goes to RS on both boards
(`rs_8_4_32b` 5985 vs `frame_q15` 10285 here; 4022 vs 5141 on the WB55), which
is an FPU-independent result since neither codec uses one.

⚠ **Outstanding: the Blue Pill energy column.** Its power staircase was measured
on 14 Aug and stands, but the µJ figures published from it were computed against
the superseded cycle counts. Recompute `E = P × t` from the 17 Aug cycles before
publishing the encoder-plane energy table. Details:
[`devices/bluepill-cortex-m3/README.md`](devices/bluepill-cortex-m3/README.md) §5.
