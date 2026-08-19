/* =============================================================================
 * frame_codec.h -- tight-frame analog-redundancy PAYLOAD CODEC for MQTT / MQTT-SN
 *
 * Paper: "Joules per signal at fixed fidelity: real-valued frame redundancy versus
 *         retransmission for MQTT-SN telemetry on commodity microcontrollers."
 *         A. Brusan, M. Aliyari Shorehdeli.
 *
 * WHAT THIS IS, AND WHAT IT DELIBERATELY IS NOT
 * ---------------------------------------------
 * This is a PAYLOAD CODEC.  It turns one signal vector x in R^n into P self-describing
 * byte blobs, each of which you hand to an UNMODIFIED MQTT or MQTT-SN client as the
 * payload of an ordinary PUBLISH.  It does not touch, extend, subclass, fork or
 * reinterpret the MQTT or MQTT-SN protocol, it defines no new control packet, it needs
 * no broker plugin, and it works against any stock broker (Mosquitto, EMQX, HiveMQ,
 * RSMB) and any stock MQTT-SN gateway.  Everything below the payload is somebody else's
 * business and stays that way.  See impl/README.md, section "Why a payload codec".
 *
 * LAYERING (the argument the paper makes, in the order it must be made)
 * --------------------------------------------------------------------
 * Link-layer FEC -- 802.15.4 CRC, LoRa FEC, 802.11 LDPC -- protects against BIT errors
 * INSIDE a packet.  When a packet is lost OUTRIGHT (collision, buffer overflow, deep
 * fade, or a CRC failure that makes the receiver discard the frame), link-layer FEC has
 * already done its job and failed, and the whole packet is gone.  Nothing below the
 * application layer can recover it.  Redundancy spread ACROSS packets is what survives
 * whole-packet loss, and for real-valued sensor data a tight frame provides it.  So this
 * codec lives at the APPLICATION layer, ABOVE existing link-layer FEC, and is
 * complementary to it, never a replacement for it.
 *
 * MATH, IN THE STORAGE CONVENTION USED HERE
 * -----------------------------------------
 * The analysis operator is an m x n row-major matrix A whose k-th row is the frame
 * vector f_k^T.  Encoding is
 *
 *     y = A x,     y in R^m,     m > n,     exactly m*n multiply-accumulates.
 *
 * In the paper's notation the frame F is n x m with the f_k as COLUMNS, so A = F^T and
 * y = F^T x.  Identical object, identical arithmetic; only the memory layout differs.
 * The frame is TIGHT with bound m/n:
 *
 *     A^T A = (m/n) I_n
 *
 * which gives three things this codec relies on:
 *   1. reconstruction from all m coefficients is the transpose, x = (n/m) A^T y, with no
 *      matrix inverse anywhere;
 *   2. every coefficient carries equal weight, so no packet is critical and the
 *      quantizer sees the same dynamic range on every coefficient (the frame families
 *      used by default also have exactly unit-norm rows);
 *   3. the decode-free energy identity  ||x||^2 = (n/m) ||y||^2  holds exactly, and
 *      ||x||^2 ~= (n/s) * sum_{k in S} y_k^2  for any surviving subset S of size s --
 *      i.e. RMS/energy statistics can be computed on survivors WITHOUT reconstruction.
 *
 * ERASURE BEHAVIOUR.  Any s >= n well-conditioned surviving coefficients determine x by
 * least squares, x_hat = A_S^+ y_S.  Below s = n the estimate degrades smoothly rather
 * than failing (the min-norm solution keeps the component of x in range(A_S^T)); it does
 * not fall off a cliff the way a Reed-Solomon block does.  Read the per-survivor-count
 * condition-number table in the generated frame_table.h before believing any of this at
 * a particular geometry -- "tight" does not imply "well conditioned on every subset".
 *
 * PORTABILITY / RESOURCE RULES (these are hard constraints, not preferences)
 * -------------------------------------------------------------------------
 *   * C99, freestanding-friendly.  <stdint.h>, <string.h>, <math.h> only.
 *   * NO dynamic allocation anywhere.  Every routine writes into caller-owned buffers.
 *   * No float required on the encode path if you use the q15 variant: the q15 encoder
 *     is pure integer (int64 accumulator -> SMLAL on Cortex-M3) and is the intended path
 *     for the STM32F103 (Cortex-M3, no FPU).
 *   * No recursion, no VLAs, no setjmp, no globals except the const tables in flash.
 *   * Endianness: all multi-byte wire fields are BIG-ENDIAN, serialised byte by byte, so
 *     the code is correct on any host without needing <endian.h>.
 *   * Strict aliasing: never type-punned; floats go through a memcpy-based bit cast.
 *
 * FOOTPRINT (measured on the host build; MCU numbers must be confirmed with
 * arm-none-eabi-size, see README "Footprint")
 *   flash .rodata : frame table, m*n*4 B float32  or  m*n*2 B int16.
 *                   n=32,m=64 -> 8192 B (f32) / 4096 B (q15).
 *                   n=16,m=32 -> 2048 B (f32) / 1024 B (q15).
 *   RAM           : caller's x[n] and y[m] only.  n=32,m=64 -> 128 B + 256 B.
 *                   Encoder stack frame is a handful of registers; no arrays.
 *   Host decode   : caller-provided workspace of (n*n + 3n) doubles. n=32 -> 8960 B.
 *                   This is the ONLY routine here that is not meant for a sensor node.
 * =============================================================================
 */

#ifndef FRAME_CODEC_H
#define FRAME_CODEC_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* --------------------------------------------------------------- versioning --- */
#define FC_WIRE_VERSION   1u
#define FC_HDR_BYTES      20u   /* fixed-size, self-describing packet header */
#define FC_MAGIC          0xF3u

/* --------------------------------------------------------------- enums ------- */
/* Scheme identifier carried on the wire, so one receiver decodes every arm of the
 * experiment without out-of-band configuration.  Values are frozen: do not renumber. */
typedef enum {
    FC_SCHEME_RAW   = 0,  /* arm D  : plain samples, no protection                     */
    FC_SCHEME_FRAME = 1,  /* arm B  : tight-frame coefficients                          */
    FC_SCHEME_RS    = 2,  /* arm C  : systematic Reed-Solomon / MDS erasure code        */
    FC_SCHEME_REP   = 3,  /* arm E2 : packet repetition                                 */
    FC_SCHEME_ARQ   = 4   /* arm A  : plain samples, reliability delegated to QoS 1/2   */
} fc_scheme_t;

typedef enum {
    FC_DTYPE_F32 = 0,     /* IEEE-754 binary32, big-endian on the wire */
    FC_DTYPE_I16 = 1,     /* int16, big-endian, value = code * q_scale */
    FC_DTYPE_I8  = 2      /* int8,               value = code * q_scale */
} fc_dtype_t;

typedef enum {
    FC_MAP_STRIDE     = 0, /* packet j carries coefficients j, j+P, j+2P, ...  (BASELINE) */
    FC_MAP_CONTIGUOUS = 1  /* packet j carries coefficients [j*c, (j+1)*c)   (adversarial) */
} fc_map_t;

/* Return codes.  Negative = failure; 0 = success. */
typedef enum {
    FC_OK              =  0,
    FC_ERR_ARG         = -1,  /* NULL pointer or nonsensical dimension            */
    FC_ERR_BUF         = -2,  /* caller buffer too small                          */
    FC_ERR_MAGIC       = -3,  /* not a frame-codec packet                         */
    FC_ERR_VERSION     = -4,  /* wire version this build does not understand      */
    FC_ERR_TRUNC       = -5,  /* packet shorter than its own header says          */
    FC_ERR_SINGULAR    = -6,  /* sub-frame not invertible in the working precision*/
    FC_ERR_INSUFFICIENT= -7   /* fewer than n surviving coefficients              */
} fc_status_t;

/* ---------------------------------------------------------------- frame ------ */
/* A frame descriptor points at const tables in flash.  Either table may be NULL if the
 * corresponding encode path is not used; the float table is required for fc_decode_ls. */
typedef struct {
    const float   *a_f32;   /* m*n row-major, or NULL                                  */
    const int16_t *a_q15;   /* m*n row-major, a_q15[i] = round(a_f32[i] * q15_one)      */
    int32_t        q15_one; /* scale of a_q15; a power of two (32768 for true Q15)      */
    uint16_t       m;       /* number of coefficients (rows)                            */
    uint16_t       n;       /* signal dimension (columns)                               */
    uint8_t        p;       /* packets per signal; m must be divisible by p             */
    fc_map_t       map;     /* coefficient -> packet mapping                            */
} fc_frame_t;

/* Fill fr from the compile-time table in frame_table.h.  Defined in frame_codec.c and
 * compiled only when FC_WITH_BUILTIN_TABLE is defined (the default for the host build
 * and for firmware that uses the generated table). */
int fc_frame_builtin(fc_frame_t *fr);

/* Fill fr from caller-supplied tables (e.g. one loaded over the air, or several frames
 * selected at run time).  Validates dimensions.  No allocation, no copying: fr keeps the
 * caller's pointers, which must outlive fr. */
int fc_frame_init(fc_frame_t *fr, const float *a_f32, const int16_t *a_q15,
                  int32_t q15_one, uint16_t m, uint16_t n, uint8_t p, fc_map_t map);

/* Cheap runtime sanity check of a frame table: verifies A^T A ~= (m/n) I to a relative
 * Frobenius tolerance, using O(n^2) accumulators of the caller's workspace.
 * work must hold n*n floats.  Returns FC_OK and writes the residual to *residual.
 * Intended for a power-on self-test, not for the hot path. */
int fc_frame_check_tight(const fc_frame_t *fr, float *work, size_t work_len,
                         float *residual);

/* ---------------------------------------------------------------- encode ----- */
/* y = A x.  m*n MACs, float32 throughout.  x[n] in, y[m] out.  No allocation.
 * Plain C99; compiles for every target including the Cortex-M3 (where it will be
 * emulated in software and is therefore SLOW -- use fc_encode_q15 there instead). */
int fc_encode_f32(const fc_frame_t *fr, const float *x, float *y);

/* Same result via CMSIS-DSP arm_mat_mult_f32, when built with -DFC_USE_CMSIS.
 * Falls back to fc_encode_f32 when CMSIS is not available, so calling code never has to
 * branch.  On Cortex-M4F this is the fast path (VMLA + loop unrolling in CMSIS).
 * NOTE: arm_mat_mult_f32 wants non-const float* in its instance structs; the casts are
 * confined to this function and the tables are never written. */
int fc_encode_f32_cmsis(const fc_frame_t *fr, const float *x, float *y);

/* Integer encode for FPU-less parts (Cortex-M3 / STM32F103), and for the int16 arm of
 * the quantization sweep on every part.
 *
 *   acc_k  = sum_i a_q15[k*n+i] * x[i]                     (int64; SMLAL on ARM)
 *   y[k]   = sat16( acc_k >> (log2(q15_one) + out_shift) )
 *
 * so y is in the SAME LSB units as x, divided by 2^out_shift.  The host multiplies by
 * 2^out_shift to undo it; see fc_q15_out_gain() and host/framecodec.py.
 *
 * WHY out_shift EXISTS.  With unit-norm frame rows, y_k = <x, f_k> has |y_k| <= ||x||_2
 * <= sqrt(n) * max|x|, so a full-scale x can overflow int16 by up to sqrt(n).  out_shift
 * buys headroom at the cost of that many bits of resolution.  Pick the smallest value
 * that keeps *n_saturated at zero on your signal corpus; 2 (headroom 4x) is a sane
 * default for n <= 64 and real sensor data, which is nowhere near worst case.
 *
 * *n_saturated (may be NULL) returns how many coefficients clipped.  A nonzero value on
 * real data is a measurement you must report, not a warning you may ignore. */
int fc_encode_q15(const fc_frame_t *fr, const int16_t *x, int16_t *y,
                  uint8_t out_shift, uint16_t *n_saturated);

/* Multiply a q15-encoded coefficient by this to get back into x's LSB units. */
static inline float fc_q15_out_gain(uint8_t out_shift)
{
    return (float)(1u << out_shift);
}

/* --------------------------------------------------- quantize coefficients --- */
/* Uniform mid-tread quantization of the coefficient vector for the wire, with the scale
 * chosen from the observed peak so that the codes use the full range.  Applied AFTER
 * encoding (protocol/test_plan.md 3.3: quantize x once, encode, then re-quantize the
 * coefficients to the same width -- the coefficient re-quantization is the thing whose
 * tolerance the paper claims frames have and RS does not).
 *
 * fc_quantize_coeffs writes *q_scale, the value the receiver multiplies codes by. */
int fc_quantize_coeffs(const float *y, uint16_t m, fc_dtype_t dtype,
                       void *codes, size_t codes_len, float *q_scale,
                       uint16_t *n_saturated);

/* ---------------------------------------------------------------- packets ---- */
/* Which coefficient indices does packet j carry?  Writes up to max_out indices into out
 * and returns the count, or a negative fc_status_t.  Deterministic and shared by encoder,
 * receiver and the offline analysis -- keep this the single source of truth. */
int fc_packet_indices(const fc_frame_t *fr, uint8_t pkt_idx,
                      uint16_t *out, size_t max_out);

/* The 20-byte wire header, host-side representation.  Serialised big-endian. */
typedef struct {
    uint8_t  magic;        /* FC_MAGIC                                              */
    uint8_t  version;      /* high nibble: FC_WIRE_VERSION; low nibble: fc_scheme_t  */
    uint8_t  scheme;       /* fc_scheme_t                                            */
    uint8_t  dtype;        /* fc_dtype_t                                             */
    uint8_t  map;          /* fc_map_t                                               */
    uint8_t  pkt_idx;      /* 0 .. pkt_count-1                                       */
    uint8_t  pkt_count;    /* P                                                      */
    uint8_t  n;            /* signal dimension                                       */
    uint8_t  coeff_count;  /* payload items in THIS packet                            */
    uint16_t m;            /* total coefficients in the epoch                         */
    uint16_t stream_id;    /* sensor / topic instance                                 */
    uint32_t epoch;        /* monotonically increasing epoch counter                  */
    float    q_scale;      /* 1.0 for FC_DTYPE_F32                                    */
} fc_hdr_t;

/* Serialise / parse the header.  buf must hold FC_HDR_BYTES. */
int fc_hdr_pack(const fc_hdr_t *h, uint8_t *buf, size_t buf_len);
int fc_hdr_unpack(const uint8_t *buf, size_t buf_len, fc_hdr_t *h);

/* Build ONE ready-to-publish packet for packet index pkt_idx from the coefficient vector
 * y (length m).  Writes header + payload into out and returns the byte count written, or
 * a negative fc_status_t.
 *
 * dtype == FC_DTYPE_F32 : q_scale is ignored, coefficients go out as big-endian binary32.
 * dtype == FC_DTYPE_I16/I8 : the caller supplies the q_scale from fc_quantize_coeffs so
 * that every packet of an epoch shares one scale (a per-packet scale would make the
 * surviving coefficients inconsistent with each other and break the least-squares solve). */
int fc_build_packet(const fc_frame_t *fr, const float *y, uint8_t pkt_idx,
                    fc_scheme_t scheme, fc_dtype_t dtype, float q_scale,
                    uint16_t stream_id, uint32_t epoch,
                    uint8_t *out, size_t out_len);

/* Worst-case bytes for one packet at this geometry and dtype -- size your TX buffer with
 * this at compile time and you will never call malloc. */
size_t fc_packet_max_bytes(const fc_frame_t *fr, fc_dtype_t dtype);

/* ---------------------------------------------------------------- receive ---- */
/* Accumulator for one epoch.  Caller owns the storage; nothing here allocates.
 * y_acc must hold m floats, seen must hold m uint8_t. */
typedef struct {
    float    *y_acc;      /* dequantized coefficients, index by global coefficient k */
    uint8_t  *seen;       /* 1 if coefficient k arrived                              */
    uint16_t  m;
    uint16_t  n;
    uint16_t  n_seen;
    uint32_t  epoch;
    uint16_t  stream_id;
    uint8_t   pkt_seen_mask; /* bit j set if packet j arrived (P <= 8)                */
    uint8_t   started;
} fc_rx_t;

int fc_rx_init(fc_rx_t *rx, float *y_acc, uint8_t *seen, uint16_t m, uint16_t n);
int fc_rx_reset(fc_rx_t *rx, uint32_t epoch, uint16_t stream_id);

/* Feed one received packet.  Ignores (returns FC_OK) packets belonging to another epoch
 * or stream so the caller can point a single accumulator at a live topic.  Duplicate
 * packets are idempotent. */
int fc_rx_push(fc_rx_t *rx, const fc_frame_t *fr, const uint8_t *pkt, size_t pkt_len);

/* ---------------------------------------------------------------- decode ----- */
/* HOST-SIDE least-squares decode.  Not intended for a sensor node -- it is the gateway's
 * job -- but it is plain C99 with a caller-provided workspace, so it will run on a
 * Cortex-M4F gateway if you want it to.
 *
 * Solves  min_x || A_S x - y_S ||  via the normal equations with Cholesky:
 *     G = A_S^T A_S  (n x n, symmetric positive definite when S is well conditioned)
 *     b = A_S^T y_S
 *     G x = b
 *
 * PRECISION WARNING, STATED HERE BECAUSE IT MATTERS FOR THE PAPER'S NUMBERS.  Forming
 * the normal equations SQUARES the condition number: the solve behaves like cond(A_S)^2.
 * At the exactly-determined survivor count that is genuinely dangerous (see the per-s
 * table in frame_table.h -- cond ~ 800 at s_min means ~6e5 amplification).  This routine
 * therefore accumulates in DOUBLE, applies Tikhonov ridge lambda*I if the Cholesky is not
 * positive definite, and reports what it did.  The reference decoder used for every
 * published number is the SVD pseudo-inverse in host/framecodec.py; this C routine is
 * validated against it and is for embedded gateways.
 *
 *   work      : caller-owned array of at least (n*n + 3n) doubles
 *               (n*n for the Gram matrix, n for the RHS, 2n for the condition
 *                estimator's iteration vectors)
 *   ridge     : 0.0 for a plain solve; a small positive value (e.g. 1e-9 * m/n) to
 *               regularise.  If the plain solve fails the routine retries once with
 *               ridge = 1e-6 * trace(G)/n and returns FC_OK, setting *used_ridge.
 *   out_cond  : optional; condition-number ESTIMATE of G (not of A_S), from power
 *               iteration for lambda_max plus inverse iteration through the Cholesky
 *               factor for lambda_min, 12 steps each.  cond(A_S) ~ sqrt(*out_cond).
 *               Agrees with the SVD to a few percent on well-conditioned sub-frames
 *               and degrades gracefully on bad ones; it is a per-epoch log value for
 *               an embedded gateway, NOT a substitute for the SVD in the analysis.
 *               Pass NULL to skip and save ~24 n^2 flops. */
int fc_decode_ls(const fc_frame_t *fr, const float *y, const uint8_t *seen,
                 float *x_hat, double *work, size_t work_len,
                 double ridge, double *out_cond, int *used_ridge);

/* Exact synthesis when every coefficient survived: x = (n/m) A^T y.  O(mn), no solve.
 * Returns FC_ERR_INSUFFICIENT if any coefficient is missing. */
int fc_decode_tight(const fc_frame_t *fr, const float *y, const uint8_t *seen,
                    float *x_hat);

/* ------------------------------------------------- decode-free statistics ---- */
/* Claim 3 of the paper: useful statistics without reconstructing the signal.
 *
 * Tight-frame identity:  ||x||^2 = (n/m) ||y||^2  exactly.  With only s of m surviving
 * and coefficients of equal weight, E[ sum_{k in S} y_k^2 ] = (s/m) ||y||^2, so
 *
 *     ||x||^2_hat = (n/s) * sum_{k in S} y_k^2
 *
 * is unbiased over uniformly random erasure patterns.  RMS is sqrt(that / n).  Costs s
 * multiply-accumulates and no matrix at all, so a gateway can run a threshold/alarm on
 * every epoch and only pay for the least-squares solve when the alarm fires.
 * Returns FC_ERR_INSUFFICIENT if nothing survived. */
int fc_energy_estimate(const fc_frame_t *fr, const float *y, const uint8_t *seen,
                       float *energy_hat, float *rms_hat);

/* -------------------------------------------------------------- diagnostics -- */
/* NMSE = ||x - x_hat||^2 / ||x||^2.  Host/test use. */
float fc_nmse(const float *x, const float *x_hat, uint16_t n);

/* Human-readable status string; never NULL. */
const char *fc_strerror(int status);

#ifdef __cplusplus
}
#endif

#endif /* FRAME_CODEC_H */
