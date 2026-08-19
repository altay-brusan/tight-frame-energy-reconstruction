/* GENERATED FILE -- DO NOT EDIT.
 * Copy of code/firmware/shared/encoder-energy/codecs.c,
 * with the fixed-phase / fixed-arm branches removed so that only the
 * marker-pulse path remains.
 * Device: NUCLEO-WB55RG via STM32CubeIDE, float ABI switched in project settings
 * Regenerate: py code/firmware/generate.py
 * Verify:     py code/firmware/generate.py --check
 */
/* ============================================================================
 * codecs.c -- the five encoders whose cost Experiment 1 measures.
 *
 * Artifact component: code/firmware/shared/encoder-energy/ -- THE SHARED SOURCE.
 * This file is compiled unchanged into all three builds of the experiment
 * (WB55 hard-float, WB55 soft-float, Blue Pill Cortex-M3).  It is not copied
 * per device and must not be: see ../README.md.
 *
 * Input:   nothing external.  Each encoder is handed caller-owned buffers of
 *          fixed size (see codecs.h) filled by main.cpp with a deterministic
 *          test signal.  codecs_init() must be called once first -- it builds
 *          the GF(256) log/exp tables and the RS generator matrix, and that
 *          setup cost is deliberately OUTSIDE every measured region.
 * Output:  the encoded buffer supplied by the caller.  The uint32_t return
 *          value is a historical artefact and is now always 0 (see SINK below).
 * Invoke:  not standalone; built by ../platformio.ini, driven by main.cpp.
 *
 * Read the SINK comment before touching anything in this file.  The single
 * largest measurement error in this project's history was introduced there.
 * ==========================================================================*/
#include "codecs.h"

/* ---------------- GF(256), primitive polynomial 0x11D (as in RS codes) ---- */
static uint8_t gf_exp[512];
static uint8_t gf_log[256];
static uint8_t rs_gen[RS_M][RS_K];   /* Vandermonde generator, systematic */

static uint8_t gf_mul(uint8_t a, uint8_t b)
{
    if (a == 0u || b == 0u) return 0u;
    return gf_exp[(uint16_t)gf_log[a] + (uint16_t)gf_log[b]];
}

void codecs_init(void)
{
    uint16_t x = 1u;
    for (uint16_t i = 0u; i < 255u; i++) {
        gf_exp[i] = (uint8_t)x;
        gf_log[(uint8_t)x] = (uint8_t)i;
        x <<= 1;
        if (x & 0x100u) x ^= 0x11Du;
    }
    for (uint16_t i = 255u; i < 512u; i++) gf_exp[i] = gf_exp[i - 255u];

    /* Vandermonde: rs_gen[r][c] = (r+1)^c in GF(256). Any RS-like MDS matrix
     * has the same arithmetic cost; we only benchmark the cost. */
    for (uint8_t r = 0u; r < RS_M; r++) {
        uint8_t base = (uint8_t)(r + 1u), acc = 1u;
        for (uint8_t c = 0u; c < RS_K; c++) { rs_gen[r][c] = acc; acc = gf_mul(acc, base); }
    }
}

/* ---------------------------------------------------------------------------
 * SINK -- the zero-cost guard against dead-code elimination.  THE MOST
 * IMPORTANT FIVE LINES IN THIS FILE.  Read all of this before changing them.
 *
 * WHY A GUARD AT ALL.  At -O2 the compiler is entitled to delete any encode
 * whose output is never observed.  Without a guard the benchmark would be
 * timing an empty loop, and the giveaway -- a cycles/call figure of order ten
 * rather than thousands -- is exactly what main.cpp's ">> 50 cycles" sanity
 * check exists to catch.
 *
 * WHY AN EMPTY asm STATEMENT.  __asm__ volatile("" :: "r"(ptr) : "memory")
 * emits NO instructions at all.  The "r" input constraint tells the compiler
 * the pointer's value is needed here, and the "memory" clobber tells it that
 * anything reachable through memory may be read here.  Together they force
 * every store feeding the output buffer to be committed and forbid removing
 * the work upstream of them.  Cost: exactly zero cycles.
 *
 * WHY THE CHECKSUM THAT USED TO BE HERE WAS REMOVED.  Earlier revisions
 * defeated the optimiser by folding the output into a checksum and returning
 * it.  That works, but a checksum is ARITHMETIC THE ALGORITHM DOES NOT
 * PERFORM, and it is charged to whichever codec is being timed:
 *   - measured at 1.83-2.13 cycles per OUTPUT byte, so it taxed each codec in
 *     proportion to how much it emits, not to how much it computes;
 *   - it inflated `repeat` from 422 to 656 cycles, i.e. by 55 PERCENT, and
 *     `repeat` is the zero-arithmetic FLOOR that every other codec's ratio is
 *     taken against.  Every such ratio was wrong by that factor.
 *
 * WHY THE GUARD IS A CORRECTNESS PROPERTY AND NOT A DETAIL.  On 14 Aug 2026 the
 * hard-float and soft-float builds were compiled with DIFFERENT versions of this
 * guard (a byte-wise s*31+b hash in one, a word-wise rotate-XOR in the other).
 * The two builds were then compared as "same silicon, only the float ABI
 * changes".  They were not the same source, and the comparison was void.  The
 * fault was visible in the data all along -- integer codecs, which cannot know
 * whether floats are done in hardware, differed by up to 63 percent across the
 * two builds -- and it was published as an unexplained "anomaly" instead of
 * being chased.  See ../../../results/encoder-energy/devices/wb55-cortex-m4f/results/
 * cycles_2026-08-17.txt for the full post-mortem.
 *
 * The standing consequence: the integer codecs are reported as a CONTROL.  They
 * must come out identical across the two float-ABI builds, and stating that they
 * do is the evidence that the builds differ only as claimed.
 * -------------------------------------------------------------------------*/
#define SINK(ptr) __asm__ volatile("" :: "r"(ptr) : "memory")

/* ---------------- 1. Frame, float32: y = Ft * x, 512 float MACs ----------- */
uint32_t enc_frame_f32(const float *x, float *y)
{
    for (uint32_t j = 0u; j < FRAME_M; j++) {
        const float *row = frame_Ft_f32[j];
        float acc = 0.0f;
        for (uint32_t i = 0u; i < FRAME_N; i++) acc += row[i] * x[i];
        y[j] = acc;
    }
    SINK(y);
    return 0u;
}

/* ---------------- 2. Frame, q15 fixed point: 512 int16 MACs --------------
 * On Cortex-M3 this is what an engineer would actually write: no FPU, so the
 * float version is emulated in software.  int32 accumulation maps to MLA/SMLABB.
 *
 * THE Q15 SCALING, AND WHY THE ACCUMULATOR CANNOT OVERFLOW.
 * The table is generated as  frame_Ft_q15[j][i] = round(Ft[j][i] * S)  with
 * S = FRAME_Q15_SCALE = 11453.365197 (frame_table.h).  S is not 32768: it is
 * chosen so that the LARGEST magnitude in this particular frame lands on 2^13,
 *     max|Ft| = 0.715226  ->  S * max|Ft| = 8191.75  ~ 2^13,
 * which leaves TWO BITS of headroom in every table entry rather than none.
 * The accumulator is int32 and takes 16 products of (13-bit table) x (16-bit
 * sample) before any shift.  The bound that matters is the row's L1 norm, since
 *     |acc| <= S * (max_j sum_i |Ft[j][i]|) * 32767 ,
 * and the largest row L1 norm in this table is 4.054, giving
 *     |acc| <= 11453.365 * 4.054 * 32767 = 1.52e9  <  2^31 = 2.147e9.
 * So a full-scale int16 input cannot overflow the int32 accumulator, with about
 * 29 percent margin.  The row L1 norm is the quantity to re-check if the frame
 * table is ever regenerated -- NOT the entry maximum, which is the easy mistake:
 * L1 grows like sqrt(n) with the dimension while the entry maximum does not.
 * The saturation below is therefore a belt-and-braces guard on the >>15 OUTPUT
 * range, not the overflow protection; the scaling above is the protection.
 *
 * NOTE on payload normalisation: one call encodes one n=16 SIGNAL VECTOR,
 * exactly like frame_f32 -- but its wire size is 16 int16 = 32 B, not 64 B.
 * Compare codecs per SIGNAL, not per byte (see the experiment README), or use
 * the rs_8_4_32b arm below, which was added precisely to make an equal-bytes
 * comparison possible. */
uint32_t enc_frame_q15(const int16_t *x, int16_t *y)
{
    for (uint32_t j = 0u; j < FRAME_M; j++) {
        const int16_t *row = frame_Ft_q15[j];
        int32_t acc = 0;
        for (uint32_t i = 0u; i < FRAME_N; i++) acc += (int32_t)row[i] * (int32_t)x[i];
        acc >>= 15;   /* Q15 renormalisation: product of two Q15 numbers is Q30 */
        if (acc >  32767) acc =  32767;
        if (acc < -32768) acc = -32768;
        y[j] = (int16_t)acc;
    }
    SINK(y);
    return 0u;
}

/* ---------------- 3. Reed-Solomon RS(8,4) at packet level ---------------- */
/* 4 data packets -> 4 parity packets, byte-wise across packets.
 * Cost: RS_M * RS_PKT * RS_K = 256 GF multiply-accumulates. */
uint32_t enc_rs_8_4(const uint8_t *data, uint8_t *parity)
{
    for (uint32_t r = 0u; r < RS_M; r++) {
        const uint8_t *g = rs_gen[r];
        uint8_t *out = &parity[r * RS_PKT];
        for (uint32_t b = 0u; b < RS_PKT; b++) {
            uint8_t acc = 0u;
            for (uint32_t c = 0u; c < RS_K; c++)
                acc ^= gf_mul(g[c], data[c * RS_PKT + b]);   /* GF add == XOR */
            out[b] = acc;
        }
    }
    SINK(parity);
    return 0u;
}

/* ------- 5. RS(8,4) equal-bytes control: 32 B payload, 8 B packets -------
 * Identical arithmetic to enc_rs_8_4, half the payload, so it protects the
 * same 32 bytes at the same 2x redundancy as frame_q15. Cost:
 * RS_M * RS32_PKT * RS_K = 128 GF multiply-accumulates (half of rs_8_4).
 * This is the arm that decides the q15-vs-RS ranking. */
uint32_t enc_rs_8_4_32b(const uint8_t *data, uint8_t *parity)
{
    for (uint32_t r = 0u; r < RS_M; r++) {
        const uint8_t *g = rs_gen[r];
        uint8_t *out = &parity[r * RS32_PKT];
        for (uint32_t b = 0u; b < RS32_PKT; b++) {
            uint8_t acc = 0u;
            for (uint32_t c = 0u; c < RS_K; c++)
                acc ^= gf_mul(g[c], data[c * RS32_PKT + b]);
            out[b] = acc;
        }
    }
    SINK(parity);
    return 0u;
}

/* ---------------- 4. Repetition: the zero-arithmetic floor --------------- */
uint32_t enc_repeat(const uint8_t *data, uint8_t *out)
{
    for (uint32_t i = 0u; i < PAYLOAD_BYTES; i++) { out[i] = data[i]; out[PAYLOAD_BYTES + i] = data[i]; }
    SINK(out);
    return 0u;
}
