# CubeIDE build — step by step (WB55 primary, Blue Pill second)

This variant exists for one reason: the **A1-vs-A2 FPU cell** — same silicon,
same clock, only the floating-point ABI changes — is switched cleanly in
CubeIDE project settings, where the PlatformIO route has to fight the Arduino
core's own flags. Tick each box; repeat for each build.

## The files, and where they come from

Six files go into the CubeIDE project, and **all six are already gathered in
`src/`** so you copy them from one place:

| File | Derived from | Why |
|---|---|---|
| `bench_core.c`, `bench_core.h` | `../../shared/cubeide/` | the HAL-free driver this route needs; the PlatformIO route uses `../../shared/encoder-energy/main.cpp` instead |
| `codecs.c`, `codecs.h` | `../../shared/encoder-energy/` | the encoders under test |
| `frame_table.c`, `frame_table.h` | `../../shared/encoder-energy/` | the generated frame table |

`src/` is written by `../../generate.py` and is **not** a second authored copy:
run `py ../../generate.py --check` and it fails if anything there has drifted
from the shared source. Copies used to be kept by hand, byte-identically, and
that is exactly the arrangement that let the hard-float and soft-float builds
drift apart in source on 14 Aug 2026 and void a published FPU comparison. One
source, many targets; the device and IDE folders describe how to build it, never
what it is. See `../../README.md` and the `SINK` comment in
`../../shared/encoder-energy/codecs.c`.

Copy from `src/` into the CubeIDE project in step 3 below. The copies live
inside the CubeIDE project, never back here. If you re-copy after any edit,
re-copy *all six* and re-run the integer-codec control (step 7) before believing
the result.

## 1. Create the project

- [ ] CubeIDE → **File → New → STM32 Project**
- [ ] Board selector → **NUCLEO-WB55RG** (or MCU STM32WB55RG), name it
      `encbench_wb55`, Targeted Language **C**
- [ ] Accept the default "initialise all peripherals" prompt

## 2. Configure in the .ioc

- [ ] **Clock Configuration**: HCLK to the maximum (WB55 = **64 MHz**,
      Blue Pill F103 = **72 MHz**). Write the value down — it enters the
      energy calculation.
- [ ] **Connectivity → USART1 (WB55: LPUART1/USART1 route to the ST-Link VCP)
      → Asynchronous**, 115200 8N1. On the Nucleo the VCP means no external
      adapter is needed; on the Blue Pill use USART2/PA2 + a USB-serial adapter.
- [ ] Pinout view → click **PA8** → **GPIO_Output** (the scope marker).
      System Core → GPIO → PA8: Push Pull, no pull, High speed.
- [ ] **FPU (the point of the exercise):** Project → Properties → C/C++ Build →
      Settings → MCU/MPU Settings → Floating-point unit `FPv4-SP-D16`,
      ABI `Hardware`. You flip this in step 7.
- [ ] **Optimisation `-O2`** (MCU GCC Compiler → Optimization). Identical on
      every build — write it down.
- [ ] Save the .ioc → code regenerates.

## 3. Add the files

- [ ] Copy `codecs.c`, `codecs.h`, `frame_table.c`, `frame_table.h` out of
      `src/`: the three `.c` files → `Core/Src/`, the three `.h` →
      `Core/Inc/`. The copies live inside the CubeIDE project, never back here.
- [ ] Right-click project → Refresh (F5)

## 4. Wire into `main.c`

`/* USER CODE BEGIN Includes */`:

```c
#include "bench_core.h"
#include <string.h>
```

`/* USER CODE BEGIN 0 */` (change `huart1` to your handle):

```c
static void bench_marker(int high)
{
    HAL_GPIO_WritePin(GPIOA, GPIO_PIN_8, high ? GPIO_PIN_SET : GPIO_PIN_RESET);
}
static void bench_print(const char *s)
{
    HAL_UART_Transmit(&huart1, (uint8_t *)s, (uint16_t)strlen(s), 1000);
}
static uint32_t bench_millis(void) { return HAL_GetTick(); }
```

`/* USER CODE BEGIN 2 */` (after the `MX_..._Init()` calls):

```c
bench_io_t bench_io = { bench_marker, bench_print, bench_millis, HAL_RCC_GetHCLKFreq() };
bench_run_cycles(&bench_io);     /* prints the table once  */
bench_run_power (&bench_io);     /* never returns: scope staircase */
```

## 5. Build, flash, read

- [ ] Build (0 errors), flash via **Run → Debug** at least once — the DWT
      cycle counter needs the debug block enabled; the firmware prints a
      warning if it is dead.
- [ ] Terminal at 115200, press reset, save the output into
      `../../../results/encoder-energy/devices/wb55-cortex-m4f/results/`
      as `results_wb55_hardfpu_cubeide.txt`.
      Check every `cycles/call` ≫ 50 — anything of order ten means the optimiser
      deleted the encode and you are timing an empty loop.

## 6. Scope staircase

As in `../encoder-wb55-cortex-m4f-hardfloat/README.md`: count marker pulses,
mean-over-window on each 3 s HIGH
plateau, serial terminal closed. On the Nucleo, put the shunt in series at the
**IDD jumper** (UM2819) to exclude ST-Link and LEDs.

## 7. The A2 build — flip only the ABI

- [ ] MCU/MPU Settings → Floating-point unit **None**, ABI **Software**
- [ ] Project → Clean, Build, flash. The `FPU:` line must now say
      `NONE - software float emulation`.
- [ ] Save alongside the A1 file in
      `../../../results/encoder-energy/devices/wb55-cortex-m4f/results/` as
      `results_wb55_softfpu_cubeide.txt`.
- [ ] **Run the control**: `frame_q15`, `rs_8_4`, `repeat` and `rs_8_4_32b`
      must be IDENTICAL to the A1 build, to within a cycle or two. Integer
      code cannot know whether floats are done in hardware. If they differ,
      the two builds are not the same source and the comparison is void.

The difference between these two files is the cost of the FPU with every other
variable held constant.

## 8. Blue Pill (A3)

New project `encbench_f103`, MCU STM32F103C8, 72 MHz, USART2/PA2, PA8 marker,
same `-O2`, same files, same edits → save into
`../../../results/encoder-energy/devices/bluepill-cortex-m3/results/`.
(No FPU exists, so there is no
hard/soft choice.) Board-specific wiring — the F407 Discovery ST-Link, the CN3
jumpers, the shunt value — is in that folder's README, not here.

## Troubleshooting

| Symptom | Fix |
|---|---|
| All cycle counts 0 + warning | DWT off — flash once via Run → Debug |
| Nothing on terminal | On the Nucleo use the ST-Link VCP COM port; on Blue Pill check adapter RX ← PA2 and GND, 115200 |
| `huart1 undeclared` | Different UART instance — change `bench_print` |
| `undefined reference to enc_frame_f32` | `.c` files not in `Core/Src/`, or no Refresh |
| `cycles/call` tiny | Optimiser deleted the work. The guard is the zero-cost asm barrier in `codecs.c`; check it survived the copy, and that `sink` is still `volatile`. **Do not "fix" this by adding a checksum** — see the SINK comment in `../../shared/encoder-energy/codecs.c` |
| Integer codecs differ between the A1 and A2 builds | The two builds are not the same source. Re-copy all six files from `src/` and rebuild both. Do not publish the comparison until they match |
| CMSIS include error | `bench_core.c` falls back to `#include "main.h"` — delete the `#if` chain if your part isn't listed |
