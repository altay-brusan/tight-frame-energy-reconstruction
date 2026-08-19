/* GENERATED FILE -- DO NOT EDIT.
 * Copy of code/encoder-energy/firmware/codecs.h,
 * with the fixed-phase / fixed-arm branches removed so that only the
 * marker-pulse path remains.
 * Device: NUCLEO-WB55RG via STM32CubeIDE, float ABI switched in project settings
 * Regenerate: py code/firmware-per-device/generate.py
 * Verify:     py code/firmware-per-device/generate.py --check
 */
/* ============================================================================
 * codecs.h -- the contract for the five benchmark encoders of Experiment 1.
 *
 * Artifact component: code/encoder-energy/firmware/ -- THE SHARED SOURCE,
 * compiled unchanged into all three builds (WB55 hard-float, WB55 soft-float,
 * Blue Pill M3).  Implementation and the reasoning behind the dead-code
 * barrier: codecs.c.  Build invocations: ../platformio.ini.
 *
 * Encoder-plane benchmark: five schemes, matched payload and redundancy.
 *
 * Four take 64 bytes of sensor data and emit 128 bytes (2x redundancy):
 *   frame_f32   16 float32 -> 32 float32   (512 float MACs)
 *   frame_q15   16 int16   -> 32 int16     (512 int16 MACs, SMLAL-friendly)
 *   rs_8_4      64 bytes as 4 packets of 16 -> 4 parity packets (256 GF(256) mults)
 *   repetition  64 bytes -> 2 copies       (zero arithmetic; the floor)
 *
 * The fifth is the EQUAL-BYTES CONTROL for frame_q15, and it is the arm that
 * decides the q15-vs-RS ranking:
 *   rs_8_4_32b  32 bytes as 4 packets of 8 -> 4 parity packets (128 GF mults)
 *
 * Why it exists: frame_q15 encodes one 16-sample vector as 16 int16 = 32 B in,
 * 64 B out. Comparing it against rs_8_4 (64 B in) charges RS for twice the
 * payload, so a per-byte reading of that pair is invalid. rs_8_4_32b protects
 * the SAME 32 bytes at the SAME 2x redundancy, making the comparison exact.
 * Until this arm is measured, no q15-vs-RS ranking may be stated in either
 * direction (referee item E3).
 *
 * Fairness matters here: RS is applied at PACKET level (the realistic erasure
 * setting), not byte level, so both schemes protect against the same event -
 * loss of whole packets - at the same rate.
 */
#ifndef CODECS_H
#define CODECS_H
#include <stdint.h>
#include "frame_table.h"

#ifdef __cplusplus
extern "C" {
#endif

#define RS_K 4                 /* data packets   */
#define RS_M 4                 /* parity packets */
#define RS_PKT 16              /* bytes per packet */
#define PAYLOAD_BYTES (RS_K * RS_PKT)   /* 64 */

/* Equal-bytes control arm: same k/m, half-size packets -> 32 B payload,
 * matching frame_q15's wire footprint exactly. */
#define RS32_PKT 8
#define RS32_PAYLOAD_BYTES (RS_K * RS32_PKT)  /* 32 */

void codecs_init(void);

/* Each encoder writes its result into the caller's buffer and returns 0.
 *
 * The return value is VESTIGIAL.  It used to carry a checksum of the output,
 * which is how the compiler was once stopped from eliminating the encode as
 * dead code.  That checksum was removed because it was arithmetic the algorithm
 * does not perform and it inflated the `repeat` floor by 55 percent; the guard
 * is now a zero-instruction asm barrier inside each function.  The signature is
 * kept only so the caller can keep assigning into a `volatile` sink without
 * churn.  Do not reintroduce a checksum -- read the SINK comment in codecs.c
 * for what that cost the project. */
uint32_t enc_frame_f32(const float   *x, float   *y);
uint32_t enc_frame_q15(const int16_t *x, int16_t *y);
uint32_t enc_rs_8_4  (const uint8_t *data, uint8_t *parity);
uint32_t enc_rs_8_4_32b(const uint8_t *data, uint8_t *parity);
uint32_t enc_repeat  (const uint8_t *data, uint8_t *out);

#ifdef __cplusplus
}
#endif

#endif
