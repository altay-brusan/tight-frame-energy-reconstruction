/* GENERATED FILE -- DO NOT EDIT.
 * Copy of code/encoder-energy/firmware/frame_table.h,
 * with the fixed-phase / fixed-arm branches removed so that only the
 * marker-pulse path remains.
 * Device: NUCLEO-WB55RG via STM32CubeIDE, float ABI switched in project settings
 * Regenerate: py code/firmware-per-device/generate.py
 * Verify:     py code/firmware-per-device/generate.py --check
 */
/* ============================================================================
 * frame_table.h -- the analysis operator Ft used by the Experiment 1 encoders.
 *
 * Artifact component: code/encoder-energy/firmware/ -- shared source, compiled
 * unchanged into all three builds.  GENERATED, n=16, m=32.  DO NOT EDIT BY HAND.
 * The generator is code/frame-library/c/frame_table_gen.py; the table used on
 * the wire (the n=32, m=64 shipped codec table) is a different, larger instance
 * from the same generator and lives in code/frame-library/c/frame_table.h.
 *
 * Input to the encoders: nothing -- these are const tables in flash, so no part
 * of the measured region touches RAM to fetch a coefficient.
 * Output: none; consumed by enc_frame_f32 and enc_frame_q15 in codecs.c.
 *
 * FRAME_Q15_SCALE is the fixed-point scale S: frame_Ft_q15[j][i] =
 * round(frame_Ft_f32[j][i] * S).  It is NOT 32768; it is set so the largest
 * entry lands near 2^13, leaving headroom against int32 accumulator overflow.
 * The full argument, including the row-L1-norm bound that is the thing to
 * re-check if the table is regenerated, is in enc_frame_q15 in codecs.c.
 * ==========================================================================*/
#ifndef FRAME_TABLE_H
#define FRAME_TABLE_H
#include <stdint.h>
#define FRAME_N 16
#define FRAME_M 32
#define FRAME_Q15_SCALE 11453.365197f
/* Ft[m][n], row-major: y[j] = sum_i Ft[j][i] * x[i] */
extern const float   frame_Ft_f32[FRAME_M][FRAME_N];
extern const int16_t frame_Ft_q15[FRAME_M][FRAME_N];
#endif
