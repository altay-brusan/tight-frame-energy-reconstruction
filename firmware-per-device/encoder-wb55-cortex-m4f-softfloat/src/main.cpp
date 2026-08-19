/* GENERATED FILE -- DO NOT EDIT.
 * Copy of code/encoder-energy/firmware/main.cpp,
 * with the fixed-phase / fixed-arm branches removed so that only the
 * marker-pulse path remains.
 * Device: NUCLEO-WB55RG, same silicon, software float (build A2)
 * Regenerate: py code/firmware-per-device/generate.py
 * Verify:     py code/firmware-per-device/generate.py --check
 */
/* ============================================================================
 * main.cpp — Experiment 1, encoder-plane energy.  THE SHARED FIRMWARE ENTRY.
 *
 * Artifact component: code/firmware-per-device/encoder-wb55-cortex-m4f-softfloat/src/ (GENERATED).
 *
 * ONE SOURCE, MANY TARGETS.  This file is a mechanical copy of
 * code/encoder-energy/firmware/main.cpp, with the `-D FIXED_PHASE` branches removed so that
 * only the marker-pulse path survives.  It is produced by
 * code/firmware-per-device/generate.py and must not be hand-edited: edit
 * the shared source and regenerate.  `generate.py --check` fails if this
 * copy has drifted, which is what keeps it comparable with the hard-float and Cortex-M3 builds.
 * A published measurement round was already voided, on 14 Aug 2026, by two
 * builds drifting apart in source.
 *
 * Input:   nothing external.  A deterministic test signal is generated below;
 *          no sensor, no radio, no link is involved anywhere in Experiment 1.
 * Output:  (1) a cycle-count table over serial at 115200, printed once at boot;
 *          (2) a current staircase on the marker GPIO, forever, for the scope.
 * Invoke:  pio run -t upload -t monitor   from this directory.
 *          See ./platformio.ini and ./README.md.
 *
 * Targets (per ROADMAP.md, 13 Aug 2026): NUCLEO-WB55RG (Cortex-M4F) and
 * Blue Pill F103 (Cortex-M3, no FPU). Runs unchanged on any STM32duino board
 * with a DWT cycle counter (M3/M4/M7); the F407 remains an optional cross-check.
 *
 * Produces two things:
 *   1. CYCLE COUNTS over serial  (no instruments needed)
 *   2. A CURRENT STAIRCASE on GPIO  (scope + shunt: each codec is a plateau)
 *
 * Wiring for the scope:
 *   - shunt resistor (1-10 ohm) in series with the board's 3V3 supply
 *   - scope CH1 across the shunt   -> current  = V_shunt / R
 *   - scope CH2 on MARKER_PIN      -> tells you which phase you are in
 *   - trigger on CH2 rising edge, timebase long enough to see the staircase
 *
 * The marker pin emits N short pulses to identify the phase, then goes HIGH for
 * the whole measurement window. Count the pulses, then measure mean current
 * across the HIGH plateau that follows.
 *   1 pulse = idle baseline    2 = frame_f32    3 = frame_q15
 *   4 = rs_8_4                 5 = repetition
 */

#include <Arduino.h>
#include "codecs.h"

#define MARKER_PIN        PA8      /* change if PA8 is taken on your board */
#define CYCLE_REPS        200      /* repetitions per cycle measurement    */
#define WINDOW_MS         5000     /* plateau length, ms — long enough for a DMM to settle */
#define IDLE_MS           2000     /* gap between plateaus, ms             */

static float   x_f32[FRAME_N], y_f32[FRAME_M];
static int16_t x_q15[FRAME_N], y_q15[FRAME_M];
static uint8_t data_b[PAYLOAD_BYTES], parity_b[RS_M * RS_PKT], rep_b[2 * PAYLOAD_BYTES];
static uint8_t parity32_b[RS_M * RS32_PKT];   /* equal-bytes RS control */
static volatile uint32_t sink;     /* volatile: stops the optimiser removing work */

/* ---- DWT cycle counter (present on Cortex-M3/M4/M7) --------------------- */
static void dwt_setup(void)
{
    CoreDebug->DEMCR |= CoreDebug_DEMCR_TRCENA_Msk;
    DWT->CYCCNT = 0;
    DWT->CTRL  |= DWT_CTRL_CYCCNTENA_Msk;
}
static inline uint32_t dwt_now(void) { return DWT->CYCCNT; }

static void marker_phase(uint8_t id)
{
    for (uint8_t i = 0; i < id; i++) {            /* identify the phase */
        digitalWrite(MARKER_PIN, HIGH); delay(30);
        digitalWrite(MARKER_PIN, LOW);  delay(30);
    }
    delay(200);
}

/* ---- cycle measurement --------------------------------------------------
 * Reported statistic is the MINIMUM over 5 trials of the mean over CYCLE_REPS
 * calls.  Minimum, not mean: every perturbation available to this loop (a
 * missed interrupt, a flash prefetch stall, a cache-line boundary) can only ADD
 * cycles, so the minimum is the best estimate of the code's own cost.  The
 * measured region is interrupt-free, and the values reproduce to the digit
 * across flash and reset cycles.
 *
 * `sink` is volatile and the encoders' return values are accumulated into it.
 * That is now belt-and-braces only: the real dead-code guard is the zero-cost
 * asm barrier inside each encoder (see the SINK comment in codecs.c), and the
 * returns are all 0. */
static uint32_t measure_cycles(uint8_t which)
{
    uint32_t best = 0xFFFFFFFFu;
    for (uint8_t trial = 0; trial < 5; trial++) {   /* min of 5: rejects jitter */
        noInterrupts();
        uint32_t t0 = dwt_now();
        for (uint32_t r = 0; r < CYCLE_REPS; r++) {
            switch (which) {
                case 2: sink += enc_frame_f32(x_f32, y_f32);      break;
                case 3: sink += enc_frame_q15(x_q15, y_q15);      break;
                case 4: sink += enc_rs_8_4  (data_b, parity_b);   break;
                case 5: sink += enc_repeat  (data_b, rep_b);      break;
                case 6: sink += enc_rs_8_4_32b(data_b, parity32_b); break;
                default: break;
            }
        }
        uint32_t dt = dwt_now() - t0;
        interrupts();
        if (dt < best) best = dt;
    }
    return best / CYCLE_REPS;
}

/* ---- sustained window for the scope -------------------------------------
 * Phase 1 is the IDLE BASELINE and is not optional: the quantity wanted is the
 * DIFFERENCE between a codec's plateau and idle, because the board's own
 * consumption (regulator, LEDs, peripherals) is far larger than the encoder's.
 * The loop of 50 calls between millis() checks keeps the plateau arithmetic-
 * dense rather than timer-dense. */
static void power_window(uint8_t which)
{
    marker_phase(which);
    digitalWrite(MARKER_PIN, HIGH);
    uint32_t t_end = millis() + WINDOW_MS;
    while (millis() < t_end) {
        for (uint32_t r = 0; r < 50; r++) {
            switch (which) {
                case 1: __asm__ volatile("nop");                  break;  /* idle baseline */
                case 2: sink += enc_frame_f32(x_f32, y_f32);      break;
                case 3: sink += enc_frame_q15(x_q15, y_q15);      break;
                case 4: sink += enc_rs_8_4  (data_b, parity_b);   break;
                case 5: sink += enc_repeat  (data_b, rep_b);      break;
                case 6: sink += enc_rs_8_4_32b(data_b, parity32_b); break;
            }
        }
    }
    digitalWrite(MARKER_PIN, LOW);
    delay(IDLE_MS);
}

/* Deterministic test data. Identical in every mode and on every target, so a
 * codec is always fed the same bytes -- otherwise cycle counts and currents
 * would not be comparable across builds. */
static void init_test_vectors(void)
{
    for (uint32_t i = 0; i < FRAME_N; i++) {
        x_f32[i] = 0.7f * sinf(0.3f * (float)i) + 0.2f;
        x_q15[i] = (int16_t)(x_f32[i] * 16384.0f);
    }
    for (uint32_t i = 0; i < PAYLOAD_BYTES; i++) data_b[i] = (uint8_t)(i * 37u + 11u);
}

void setup(void)
{

    Serial.begin(115200);
    while (!Serial && millis() < 3000) { }
    pinMode(MARKER_PIN, OUTPUT);
    digitalWrite(MARKER_PIN, LOW);
    dwt_setup();
    codecs_init();

    init_test_vectors();

    if (dwt_now() == 0u) {
        Serial.println(F("*** WARNING: DWT cycle counter not running. Attach a debugger"));
        Serial.println(F("*** once, or check TRCENA. All cycle numbers will read 0."));
    }

    Serial.println(F("\n=== ENCODER-PLANE BENCHMARK (Claim 2) ==="));
    Serial.print (F("SystemCoreClock Hz : ")); Serial.println(SystemCoreClock);
    Serial.print (F("frame n,m          : ")); Serial.print(FRAME_N);
    Serial.print (F(",")); Serial.println(FRAME_M);
    Serial.print (F("payload bytes      : ")); Serial.println(PAYLOAD_BYTES);
#if defined(__ARM_FP) && (__ARM_FP > 0)
    Serial.println(F("FPU                : HARDWARE (-mfloat-abi=hard)"));
#else
    Serial.println(F("FPU                : NONE - software float emulation"));
#endif
    Serial.println(F("\ncodec        cycles/call   us/call   ops   cycles/op"));
    Serial.println(F("---------------------------------------------------"));

    const char *names[] = { "", "", "frame_f32", "frame_q15", "rs_8_4  ", "repeat  ", "rs_8_4_32b" };
    const uint32_t ops[] = { 0, 0, FRAME_M * FRAME_N, FRAME_M * FRAME_N,
                             RS_M * RS_PKT * RS_K, 2u * PAYLOAD_BYTES,
                             RS_M * RS32_PKT * RS_K };
    for (uint8_t w = 2; w <= 6; w++) {
        uint32_t c = measure_cycles(w);
        Serial.print(names[w]); Serial.print(F("     "));
        Serial.print(c); Serial.print(F("        "));
        Serial.print((float)c * 1.0e6f / (float)SystemCoreClock, 2); Serial.print(F("     "));
        Serial.print(ops[w]); Serial.print(F("    "));
        Serial.println((float)c / (float)ops[w], 2);
    }
    Serial.println(F("\nRecord these numbers, then measure the scope staircase."));
    Serial.println(F("Phases: 1=idle 2=frame_f32 3=frame_q15 4=rs_8_4 5=repeat 6=rs_8_4_32b"));
    Serial.println(F("SANITY: every cycles/call must be >> 50, or the optimiser won."));
    Serial.println(F("CONTROL: on a soft-float build, q15/rs/repeat/rs32 must be"));
    Serial.println(F("         IDENTICAL to the hard-float build. If not, STOP.\n"));
}

void loop(void)
{
    for (uint8_t w = 1; w <= 6; w++) power_window(w);
}
