/* GENERATED FILE -- DO NOT EDIT.
 * Copy of code/encoder-energy/cubeide/bench_core.c,
 * with the fixed-phase / fixed-arm branches removed so that only the
 * marker-pulse path remains.
 * Device: NUCLEO-WB55RG via STM32CubeIDE, float ABI switched in project settings
 * Regenerate: py code/firmware-per-device/generate.py
 * Verify:     py code/firmware-per-device/generate.py --check
 */
/* bench_core.c -- CubeIDE variant driver: cycle table, then scope staircase.
 *
 * Artifact component: code/encoder-energy/cubeide/.  Contract and the reason
 * this variant exists: bench_core.h.  The codecs it calls come from
 * ../firmware/codecs.c -- the SAME source the PlatformIO builds use; copy that
 * file and frame_table.c into the CubeIDE project's Core/Src as README.md
 * describes, rather than keeping a second copy here.
 *
 * Input:   bench_io_t callbacks from the caller's main.c.
 * Output:  a serial cycle-count table, then the five-phase marker staircase.
 * Invoke:  bench_run_cycles(&io); bench_run_power(&io); from main.c.
 */
#include "bench_core.h"
#include "codecs.h"

/* CMSIS gives us DWT/CoreDebug. CubeIDE always has one of these on the path. */
#if defined(STM32WB) || defined(STM32WB55xx)
#  include "stm32wbxx.h"          /* NUCLEO-WB55RG — the primary board (ROADMAP.md) */
#elif defined(STM32F4) || defined(STM32F407xx) || defined(STM32F429xx) || defined(STM32F446xx)
#  include "stm32f4xx.h"
#elif defined(STM32F1) || defined(STM32F103xB) || defined(STM32F103xE)
#  include "stm32f1xx.h"
#elif defined(STM32F7)
#  include "stm32f7xx.h"
#elif defined(STM32L4)
#  include "stm32l4xx.h"
#elif defined(STM32G4)
#  include "stm32g4xx.h"
#elif defined(STM32H7)
#  include "stm32h7xx.h"
#else
#  include "main.h"          /* fallback: CubeIDE's main.h pulls in the right CMSIS */
#endif

#define CYCLE_REPS 200
#define WINDOW_MS  3000
#define IDLE_MS    2000

static float   x_f32[FRAME_N], y_f32[FRAME_M];
static int16_t x_q15[FRAME_N], y_q15[FRAME_M];
static uint8_t data_b[PAYLOAD_BYTES], parity_b[RS_M * RS_PKT], rep_b[2 * PAYLOAD_BYTES];
static volatile uint32_t sink;      /* volatile: stops -O2 deleting the work */

/* ---------- tiny integer-only formatting -------------------------------- */
/* newlib-nano omits %f by default, so we never use it. */
static char *u32_to_str(uint32_t v, char *p)
{
    char tmp[12]; int n = 0;
    if (v == 0u) tmp[n++] = '0';
    while (v) { tmp[n++] = (char)('0' + (v % 10u)); v /= 10u; }
    while (n) *p++ = tmp[--n];
    *p = '\0';
    return p;
}
static char *pad_to(char *start, char *p, int col)
{
    while ((int)(p - start) < col) *p++ = ' ';
    *p = '\0';
    return p;
}
/* print v/1000 with three decimals, without floating point */
static char *milli_to_str(uint32_t milli, char *p)
{
    p = u32_to_str(milli / 1000u, p);
    *p++ = '.';
    uint32_t f = milli % 1000u;
    *p++ = (char)('0' + (f / 100u));
    *p++ = (char)('0' + ((f / 10u) % 10u));
    *p++ = (char)('0' + (f % 10u));
    *p = '\0';
    return p;
}

/* ---------- DWT cycle counter ------------------------------------------- */
static void dwt_init(void)
{
    CoreDebug->DEMCR |= CoreDebug_DEMCR_TRCENA_Msk;
#ifdef DWT_LAR_KEY
    DWT->LAR = 0xC5ACCE55;            /* unlock, needed on some Cortex-M7 */
#endif
    DWT->CYCCNT = 0u;
    DWT->CTRL  |= DWT_CTRL_CYCCNTENA_Msk;
}

static uint32_t run_once(uint8_t which)
{
    switch (which) {
        case 2: return enc_frame_f32(x_f32, y_f32);
        case 3: return enc_frame_q15(x_q15, y_q15);
        case 4: return enc_rs_8_4  (data_b, parity_b);
        case 5: return enc_repeat  (data_b, rep_b);
        default: return 0u;
    }
}

static uint32_t measure_cycles(uint8_t which)
{
    uint32_t best = 0xFFFFFFFFu;
    for (uint8_t trial = 0u; trial < 5u; trial++) {   /* min of 5 rejects jitter */
        __disable_irq();
        uint32_t t0 = DWT->CYCCNT;
        for (uint32_t r = 0u; r < CYCLE_REPS; r++) sink += run_once(which);
        uint32_t dt = DWT->CYCCNT - t0;
        __enable_irq();
        if (dt < best) best = dt;
    }
    return best / CYCLE_REPS;
}

static void seed_inputs(void)
{
    /* deterministic, no libm: a simple bounded ramp/zigzag */
    for (uint32_t i = 0u; i < FRAME_N; i++) {
        int32_t z = (int32_t)((i * 37u) % 41u) - 20;         /* -20..20 */
        x_f32[i] = (float)z * 0.05f;                          /* -1.0..1.0 */
        x_q15[i] = (int16_t)(z * 800);
    }
    for (uint32_t i = 0u; i < PAYLOAD_BYTES; i++) data_b[i] = (uint8_t)(i * 37u + 11u);
}

/* ---------- public: cycle table ----------------------------------------- */
void bench_run_cycles(const bench_io_t *io)
{
    char line[128], *p;
    dwt_init();
    codecs_init();
    seed_inputs();

    io->print("\r\n=== ENCODER-PLANE BENCHMARK (Claim 2) ===\r\n");

    p = line; p = u32_to_str(io->core_clock_hz, p);
    io->print("core clock Hz : "); io->print(line); io->print("\r\n");

    p = line; p = u32_to_str(FRAME_N, p); io->print("frame n       : ");
    io->print(line); io->print("\r\n");
    p = line; p = u32_to_str(FRAME_M, p); io->print("frame m       : ");
    io->print(line); io->print("\r\n");
    p = line; p = u32_to_str(PAYLOAD_BYTES, p); io->print("payload bytes : ");
    io->print(line); io->print("\r\n");

#if defined(__ARM_FP) && (__ARM_FP > 0)
    io->print("FPU           : HARDWARE (-mfloat-abi=hard)\r\n");
#else
    io->print("FPU           : NONE - software float emulation\r\n");
#endif

    if (DWT->CYCCNT == 0u)
        io->print("\r\n*** WARNING: DWT cycle counter not running - attach a debugger once,\r\n"
                  "*** or check that TRCENA was set. All cycle numbers will read 0.\r\n");

    io->print("\r\ncodec        cycles/call   ns/call    ops   cycles/op\r\n");
    io->print(  "-----------------------------------------------------\r\n");

    static const char *names[] = { "", "", "frame_f32", "frame_q15", "rs_8_4   ", "repeat   " };
    const uint32_t ops[] = { 0u, 0u, FRAME_M * FRAME_N, FRAME_M * FRAME_N,
                             RS_M * RS_PKT * RS_K, 2u * PAYLOAD_BYTES };

    for (uint8_t w = 2u; w <= 5u; w++) {
        uint32_t c  = measure_cycles(w);
        /* ns/call = c * 1e9 / f  — done in 64-bit to avoid overflow */
        uint32_t ns = (uint32_t)(((uint64_t)c * 1000000000ull) / (uint64_t)io->core_clock_hz);
        /* cycles per op, as milli-units so we can show 3 decimals */
        uint32_t cpo_milli = (uint32_t)(((uint64_t)c * 1000ull) / (uint64_t)ops[w]);

        p = line;
        for (const char *s = names[w]; *s; s++) *p++ = *s;
        p = pad_to(line, p, 13);
        p = u32_to_str(c, p);            p = pad_to(line, p, 27);
        p = u32_to_str(ns, p);           p = pad_to(line, p, 38);
        p = u32_to_str(ops[w], p);       p = pad_to(line, p, 45);
        p = milli_to_str(cpo_milli, p);
        *p++ = '\r'; *p++ = '\n'; *p = '\0';
        io->print(line);
    }

    io->print("\r\nSanity: cycles/call must be >> 50. If any row is tiny, the optimiser\r\n"
              "deleted the encoder as dead code - check that 'sink' is still volatile.\r\n");
    io->print("\r\nNow close the terminal and measure the scope staircase.\r\n"
              "Phases: 1=idle 2=frame_f32 3=frame_q15 4=rs_8_4 5=repeat\r\n\r\n");
}

/* ---------- public: scope staircase ------------------------------------- */
void bench_run_power(const bench_io_t *io)
{
    for (;;) {
        for (uint8_t w = 1u; w <= 5u; w++) {
            /* announce the phase: w short pulses */
            for (uint8_t i = 0u; i < w; i++) {
                io->marker(1); { uint32_t t = io->millis(); while (io->millis() - t < 30u) { } }
                io->marker(0); { uint32_t t = io->millis(); while (io->millis() - t < 30u) { } }
            }
            { uint32_t t = io->millis(); while (io->millis() - t < 200u) { } }

            /* measurement window */
            io->marker(1);
            uint32_t t0 = io->millis();
            while (io->millis() - t0 < WINDOW_MS) {
                for (uint32_t r = 0u; r < 50u; r++) {
                    if (w == 1u) { __NOP(); } else { sink += run_once(w); }
                }
            }
            io->marker(0);

            { uint32_t t = io->millis(); while (io->millis() - t < IDLE_MS) { } }
        }
    }
}
