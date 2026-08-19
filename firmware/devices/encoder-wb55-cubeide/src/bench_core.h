/* GENERATED FILE -- DO NOT EDIT.
 * Copy of code/firmware/shared/cubeide/bench_core.h,
 * with the fixed-phase / fixed-arm branches removed so that only the
 * marker-pulse path remains.
 * Device: NUCLEO-WB55RG via STM32CubeIDE, float ABI switched in project settings
 * Regenerate: py code/firmware/generate.py
 * Verify:     py code/firmware/generate.py --check
 */
/* ============================================================================
 * bench_core.h -- the CubeIDE variant's driver, in portable C.
 *
 * Artifact component: code/firmware/shared/cubeide/.  This directory holds ONLY
 * what the CubeIDE route needs on top of the shared firmware: this driver and
 * a step-by-step README.  The codecs and the frame table are NOT duplicated
 * here -- copy them in from ../encoder-energy/ as instructed in
 * ../../devices/encoder-wb55-cubeide/README.md.  Two
 * copies of an encoder is precisely the fault that invalidated an earlier
 * measurement round (see the SINK comment in ../encoder-energy/codecs.c).
 *
 * Why this variant exists at all: the A1-vs-A2 cell (same silicon, same clock,
 * only the float ABI changes) is switched cleanly in CubeIDE project settings,
 * where the PlatformIO route has to fight the Arduino core's own flags.
 *
 * Input:   a bench_io_t of three caller-supplied callbacks (marker GPIO, serial
 *          print, millisecond tick) plus the core clock in Hz.  Nothing here
 *          knows your pin names, UART instance or clock tree.
 * Output:  bench_run_cycles() prints one cycle-count table over your print
 *          callback; bench_run_power() then drives the marker GPIO through the
 *          five-phase current staircase forever.
 * Invoke:  from CubeIDE main.c -- see the snippet below and README.md step 4.
 *
 * ---------------------------------------------------------------------------
 *
 * You supply three tiny functions; this file does the rest. Nothing here knows
 * your pin names, your UART instance, or your clock tree.
 *
 * Usage in main.c, after HAL init:
 *
 *     static void mk(int high){ HAL_GPIO_WritePin(GPIOA, GPIO_PIN_8,
 *                                  high ? GPIO_PIN_SET : GPIO_PIN_RESET); }
 *     static void pr(const char *s){ HAL_UART_Transmit(&huart2,(uint8_t*)s,
 *                                  strlen(s), 1000); }
 *     static uint32_t ms(void){ return HAL_GetTick(); }
 *
 *     bench_io_t io = { mk, pr, ms, HAL_RCC_GetHCLKFreq() };
 *     bench_run_cycles(&io);      // prints the table once
 *     bench_run_power(&io);       // never returns: drives the scope staircase
 */
#ifndef BENCH_CORE_H
#define BENCH_CORE_H
#include <stdint.h>

typedef struct {
    void     (*marker)(int high);     /* drive the marker GPIO high/low   */
    void     (*print )(const char *); /* send a NUL-terminated string      */
    uint32_t (*millis)(void);         /* milliseconds since boot           */
    uint32_t core_clock_hz;           /* HAL_RCC_GetHCLKFreq()             */
} bench_io_t;

void bench_run_cycles(const bench_io_t *io);
void bench_run_power (const bench_io_t *io);   /* does not return */

#endif
