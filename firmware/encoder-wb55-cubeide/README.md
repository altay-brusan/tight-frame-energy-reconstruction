# NUCLEO-WB55RG via **STM32CubeIDE** — the float-ABI route

Same board and same six phases as `../encoder-wb55-cortex-m4f-hardfloat/`,
reached a different way. **There is no `platformio.ini` here, and that is the
point:** the A1-vs-A2 cell — same silicon, same clock, only the floating-point
ABI changes — is switched cleanly in CubeIDE project settings, where the
PlatformIO route has to fight the Arduino core's own flags.

Use this folder if the PlatformIO `wb55_softfloat` environment misbehaves, or if
you want the ABI switch to be a project setting you can see rather than a
`build_unflags` line.

---

## What is in `src/`, and where it came from

Six files, all **generated** by `../generate.py`, gathered here so you copy from
one place:

| File | Derived from |
|---|---|
| `bench_core.c`, `bench_core.h` | `../../encoder-energy/cubeide/` — the HAL-free driver this route needs |
| `codecs.c`, `codecs.h` | `../../encoder-energy/firmware/` — the encoders under test |
| `frame_table.c`, `frame_table.h` | `../../encoder-energy/firmware/` — the generated frame table |

`bench_core` is portable C behind three caller-supplied callbacks — marker GPIO,
serial print, millisecond tick — so nothing in it knows your pin names, your
UART instance or your clock tree. It prints the cycle table once, then drives
the six-phase marker staircase forever.

Copy these into the CubeIDE project, never back. If you re-copy after any edit,
re-copy *all six* and re-run the integer-codec control before believing the
result.

---

## Steps

1. **New project.** File → New → STM32 Project → board selector →
   **NUCLEO-WB55RG**, name it `encbench_wb55`, targeted language **C**. Accept
   the "initialise all peripherals" prompt.

2. **Configure the `.ioc`.**
   - Clock Configuration: HCLK to the maximum (WB55 = **64 MHz**). Write the
     value down — it enters the energy calculation.
   - Connectivity → USART1 (routed to the ST-Link VCP) → Asynchronous,
     115200 8N1.
   - Pinout → **PA8** → `GPIO_Output`, push-pull, no pull, high speed. This is
     the scope marker.
   - **The FPU, which is the point:** Project → Properties → C/C++ Build →
     Settings → MCU/MPU Settings → floating-point unit `FPv4-SP-D16`, ABI
     `Hardware`. You flip this in step 6.
   - Optimisation **`-O2`** (MCU GCC Compiler → Optimization). Identical on
     every build — write it down.
   - Save the `.ioc` so code regenerates.

3. **Add the files.** Copy the three `.c` from `src/` into `Core/Src/` and the
   three `.h` into `Core/Inc/`. Refresh (F5).

4. **Call it from `main.c`**, after HAL init:

   ```c
   static void mk(int high){ HAL_GPIO_WritePin(GPIOA, GPIO_PIN_8,
                                high ? GPIO_PIN_SET : GPIO_PIN_RESET); }
   static void pr(const char *s){ HAL_UART_Transmit(&huart1,(uint8_t*)s,
                                strlen(s), 1000); }
   static uint32_t ms(void){ return HAL_GetTick(); }

   bench_io_t io = { mk, pr, ms, HAL_RCC_GetHCLKFreq() };
   bench_run_cycles(&io);      /* prints the table once  */
   bench_run_power(&io);       /* never returns: the staircase */
   ```

5. **Build A1**, flash, record the cycle table, close the terminal, take the
   staircase. Wiring, shunt and phase table are in
   `../encoder-wb55-cortex-m4f-hardfloat/README.md` §2–§3 — 99.2 Ω at JP3,
   marker on PA8.

6. **Build A2.** Change **only** the FPU setting: ABI `Software`
   (`-mfloat-abi=soft`). Nothing else, ever. Rebuild, reflash, repeat.

7. **Run the control.** Phases 3–6 contain no floating point, so they must come
   out identical across A1 and A2 to the digit. Report that they do. This is the
   check that would have caught the 14 Aug fault immediately, and without it the
   FPU cell is not evidence of anything.

---

## A note on the clock

The published WB55 figures were taken at **32 MHz**, against this part's 64 MHz
maximum. Cycle counts are clock-independent; absolute energy scales with the
operating point. If you run at 64 MHz here, say so — the cycles will match the
published ones and the joules will not.
