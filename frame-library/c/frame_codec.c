/* =============================================================================
 * frame_codec.c -- implementation.  See frame_codec.h for the contract and the
 * layering argument.  C99, no dynamic allocation, no globals except const tables.
 *
 * Build knobs
 *   -DFC_WITH_BUILTIN_TABLE   compile fc_frame_builtin() against the generated
 *                             frame_table.h and instantiate the const tables here.
 *   -DFC_USE_CMSIS            route fc_encode_f32_cmsis() to arm_mat_mult_f32.
 *   -DFC_NO_MATH              drop <math.h> (only sqrtf is used, in fc_energy_estimate
 *                             and fc_nmse); those two routines then return FC_ERR_ARG.
 * =============================================================================
 */

#include "frame_codec.h"

#include <string.h>

#ifndef FC_NO_MATH
#include <math.h>
#endif

#ifdef FC_WITH_BUILTIN_TABLE
/* Exactly one translation unit must define the tables.  This is it. */
#define FC_FRAME_TABLE_DEFINE
#include "frame_table.h"
#endif

#ifdef FC_USE_CMSIS
#include "arm_math.h"
#endif

/* ------------------------------------------------------------------ helpers -- */

static void be_put_u16(uint8_t *p, uint16_t v)
{
    p[0] = (uint8_t)(v >> 8);
    p[1] = (uint8_t)(v & 0xFFu);
}

static uint16_t be_get_u16(const uint8_t *p)
{
    return (uint16_t)(((uint16_t)p[0] << 8) | (uint16_t)p[1]);
}

static void be_put_u32(uint8_t *p, uint32_t v)
{
    p[0] = (uint8_t)(v >> 24);
    p[1] = (uint8_t)(v >> 16);
    p[2] = (uint8_t)(v >> 8);
    p[3] = (uint8_t)(v & 0xFFu);
}

static uint32_t be_get_u32(const uint8_t *p)
{
    return ((uint32_t)p[0] << 24) | ((uint32_t)p[1] << 16)
         | ((uint32_t)p[2] << 8)  | (uint32_t)p[3];
}

/* Bit-cast float <-> uint32 through memcpy: defined behaviour, no strict-aliasing
 * violation, and every compiler at -O1 and above turns it into a register move. */
static uint32_t f32_bits(float f)
{
    uint32_t u;
    memcpy(&u, &f, sizeof u);
    return u;
}

static float bits_f32(uint32_t u)
{
    float f;
    memcpy(&f, &u, sizeof f);
    return f;
}

static void be_put_f32(uint8_t *p, float v) { be_put_u32(p, f32_bits(v)); }
static float be_get_f32(const uint8_t *p)   { return bits_f32(be_get_u32(p)); }

static int16_t sat_i16(int64_t v, uint16_t *n_sat)
{
    if (v > 32767) { if (n_sat) (*n_sat)++; return (int16_t)32767; }
    if (v < -32768) { if (n_sat) (*n_sat)++; return (int16_t)(-32768); }
    return (int16_t)v;
}

/* Round-half-away-from-zero without libm, so the quantizer is identical on every
 * toolchain (and identical to numpy's np.rint? NO -- numpy rounds half to EVEN.  The
 * host reference in framecodec.py implements THIS rule explicitly; do not "fix" either
 * side to match the other without changing both.) */
static int64_t round_half_away(float v)
{
    return (v >= 0.0f) ? (int64_t)(v + 0.5f) : -(int64_t)(-v + 0.5f);
}

/* ------------------------------------------------------------------- frame --- */

int fc_frame_init(fc_frame_t *fr, const float *a_f32, const int16_t *a_q15,
                  int32_t q15_one, uint16_t m, uint16_t n, uint8_t p, fc_map_t map)
{
    if (!fr || m == 0u || n == 0u || p == 0u) return FC_ERR_ARG;
    if (m <= n) return FC_ERR_ARG;                 /* redundancy requires m > n       */
    if ((m % (uint16_t)p) != 0u) return FC_ERR_ARG; /* test_plan 1.4: m divisible by P */
    if (!a_f32 && !a_q15) return FC_ERR_ARG;
    if (a_q15 && q15_one <= 0) return FC_ERR_ARG;
    if (p > 8u) return FC_ERR_ARG;                 /* pkt_seen_mask is 8 bits          */
    fr->a_f32 = a_f32;
    fr->a_q15 = a_q15;
    fr->q15_one = q15_one;
    fr->m = m;
    fr->n = n;
    fr->p = p;
    fr->map = map;
    return FC_OK;
}

int fc_frame_builtin(fc_frame_t *fr)
{
#ifdef FC_WITH_BUILTIN_TABLE
    fc_map_t map = FC_MAP_STRIDE;
    /* FC_FRAME_MAP_MODE is a string literal in the generated header. */
    if (FC_FRAME_MAP_MODE[0] == 'c') map = FC_MAP_CONTIGUOUS;
    return fc_frame_init(fr, fc_frame_f32, fc_frame_q15, FC_FRAME_Q15_ONE,
                         (uint16_t)FC_FRAME_M, (uint16_t)FC_FRAME_N,
                         (uint8_t)FC_FRAME_P, map);
#else
    (void)fr;
    return FC_ERR_ARG;
#endif
}

int fc_frame_check_tight(const fc_frame_t *fr, float *work, size_t work_len,
                         float *residual)
{
    uint16_t i, j, k;
    double target, acc, num;

    if (!fr || !fr->a_f32 || !work || !residual) return FC_ERR_ARG;
    if (work_len < (size_t)fr->n * (size_t)fr->n) return FC_ERR_BUF;

    /* G = A^T A, n x n.  O(m n^2) -- power-on self-test only, never the hot path. */
    for (i = 0; i < fr->n; ++i) {
        for (j = i; j < fr->n; ++j) {
            acc = 0.0;
            for (k = 0; k < fr->m; ++k) {
                acc += (double)fr->a_f32[(size_t)k * fr->n + i]
                     * (double)fr->a_f32[(size_t)k * fr->n + j];
            }
            work[(size_t)i * fr->n + j] = (float)acc;
            work[(size_t)j * fr->n + i] = (float)acc;
        }
    }
    target = (double)fr->m / (double)fr->n;
    num = 0.0;
    for (i = 0; i < fr->n; ++i) {
        for (j = 0; j < fr->n; ++j) {
            double d = (double)work[(size_t)i * fr->n + j] - ((i == j) ? target : 0.0);
            num += d * d;
        }
    }
#ifdef FC_NO_MATH
    /* crude but monotone: report the squared residual instead */
    *residual = (float)(num / (target * target));
#else
    *residual = (float)(sqrt(num) / target);
#endif
    return FC_OK;
}

/* ------------------------------------------------------------------ encode --- */

int fc_encode_f32(const fc_frame_t *fr, const float *x, float *y)
{
    uint16_t k, i;
    const float *row;

    if (!fr || !fr->a_f32 || !x || !y) return FC_ERR_ARG;

    /* y_k = <f_k, x>.  Exactly m*n MACs, sequential, one pass over the table.  Written
     * so that a compiler with -ffast-math or an FPU with FMA can fuse, but correct
     * without either.  Do NOT reorder into an x-outer loop: the row-inner order is what
     * makes the flash table a single linear read, which matters on parts with a small
     * instruction/data cache and on XIP flash. */
    for (k = 0; k < fr->m; ++k) {
        float acc = 0.0f;
        row = &fr->a_f32[(size_t)k * fr->n];
        for (i = 0; i < fr->n; ++i) {
            acc += row[i] * x[i];
        }
        y[k] = acc;
    }
    return FC_OK;
}

int fc_encode_f32_cmsis(const fc_frame_t *fr, const float *x, float *y)
{
#ifdef FC_USE_CMSIS
    arm_matrix_instance_f32 mA, mX, mY;
    if (!fr || !fr->a_f32 || !x || !y) return FC_ERR_ARG;
    /* CMSIS-DSP takes non-const float* in its instance struct but never writes through
     * the source pointers in arm_mat_mult_f32.  The cast is confined to these lines. */
    mA.numRows = (uint16_t)fr->m; mA.numCols = (uint16_t)fr->n;
    mA.pData   = (float32_t *)(uintptr_t)fr->a_f32;
    mX.numRows = (uint16_t)fr->n; mX.numCols = 1u; mX.pData = (float32_t *)(uintptr_t)x;
    mY.numRows = (uint16_t)fr->m; mY.numCols = 1u; mY.pData = (float32_t *)y;
    return (arm_mat_mult_f32(&mA, &mX, &mY) == ARM_MATH_SUCCESS) ? FC_OK : FC_ERR_ARG;
#else
    /* Deliberate: callers never branch on whether CMSIS exists. */
    return fc_encode_f32(fr, x, y);
#endif
}

int fc_encode_q15(const fc_frame_t *fr, const int16_t *x, int16_t *y,
                  uint8_t out_shift, uint16_t *n_saturated)
{
    uint16_t k, i;
    uint8_t shift;
    const int16_t *row;
    int32_t one;

    if (!fr || !fr->a_q15 || !x || !y) return FC_ERR_ARG;
    if (n_saturated) *n_saturated = 0u;

    /* q15_one is a power of two by construction (frame_table_gen.py), so the descaling
     * is a shift.  Recover its log2 without libm. */
    one = fr->q15_one;
    shift = 0u;
    while ((one >>= 1) != 0) shift++;
    if (((int32_t)1 << shift) != fr->q15_one) return FC_ERR_ARG;  /* not a power of 2 */
    if ((uint32_t)shift + out_shift > 62u) return FC_ERR_ARG;

    /* Pure integer, no FPU touched.  On Cortex-M3/M4 the inner statement is one SMLAL
     * (signed 32x32 -> 64 multiply-accumulate), so this is the intended path for the
     * STM32F103 and the direct competitor to Reed-Solomon's GF(256) table lookups in the
     * paper's Claim 2 (encoder-cost ranking should differ between M3 and M4F). */
    for (k = 0; k < fr->m; ++k) {
        int64_t acc = 0;
        row = &fr->a_q15[(size_t)k * fr->n];
        for (i = 0; i < fr->n; ++i) {
            acc += (int64_t)((int32_t)row[i] * (int32_t)x[i]);
        }
        /* Arithmetic right shift with round-to-nearest (add half an LSB first). */
        {
            const uint8_t s = (uint8_t)(shift + out_shift);
            const int64_t half = (int64_t)1 << (s - 1);
            acc = (acc >= 0) ? (acc + half) : (acc - half);
            y[k] = sat_i16(acc >> s, n_saturated);
        }
    }
    return FC_OK;
}

/* -------------------------------------------------------- coefficient quant -- */

int fc_quantize_coeffs(const float *y, uint16_t m, fc_dtype_t dtype,
                       void *codes, size_t codes_len, float *q_scale,
                       uint16_t *n_saturated)
{
    uint16_t k;
    float peak = 0.0f, scale, inv;
    int32_t qmax;

    if (!y || !codes || !q_scale) return FC_ERR_ARG;
    if (n_saturated) *n_saturated = 0u;

    if (dtype == FC_DTYPE_F32) {
        if (codes_len < (size_t)m * 4u) return FC_ERR_BUF;
        *q_scale = 1.0f;
        for (k = 0; k < m; ++k) be_put_f32(&((uint8_t *)codes)[(size_t)k * 4u], y[k]);
        return FC_OK;
    }

    qmax = (dtype == FC_DTYPE_I16) ? 32767 : 127;
    if (codes_len < (size_t)m * ((dtype == FC_DTYPE_I16) ? 2u : 1u)) return FC_ERR_BUF;

    for (k = 0; k < m; ++k) {
        float a = y[k] < 0.0f ? -y[k] : y[k];
        if (a > peak) peak = a;
    }
    /* Uniform mid-tread over [-peak, peak].  One scale per EPOCH, shared by every packet:
     * a per-packet scale would make surviving coefficients mutually inconsistent and the
     * least-squares solve would be solving the wrong system. */
    scale = (peak > 0.0f) ? (peak / (float)qmax) : 1.0f;
    *q_scale = scale;
    inv = 1.0f / scale;

    for (k = 0; k < m; ++k) {
        int64_t q = round_half_away(y[k] * inv);
        if (q > qmax) { q = qmax; if (n_saturated) (*n_saturated)++; }
        if (q < -qmax) { q = -qmax; if (n_saturated) (*n_saturated)++; }
        if (dtype == FC_DTYPE_I16) {
            be_put_u16(&((uint8_t *)codes)[(size_t)k * 2u], (uint16_t)(int16_t)q);
        } else {
            ((uint8_t *)codes)[k] = (uint8_t)(int8_t)q;
        }
    }
    return FC_OK;
}

/* ----------------------------------------------------------------- packets --- */

int fc_packet_indices(const fc_frame_t *fr, uint8_t pkt_idx,
                      uint16_t *out, size_t max_out)
{
    uint16_t c, i;

    if (!fr || !out) return FC_ERR_ARG;
    if (pkt_idx >= fr->p) return FC_ERR_ARG;
    c = (uint16_t)(fr->m / fr->p);
    if (max_out < c) return FC_ERR_BUF;

    if (fr->map == FC_MAP_STRIDE) {
        /* packet j carries k = j, j+P, j+2P, ...  BASELINE: spreads a burst loss over
         * the whole coefficient index range, which keeps sub-frame conditioning closer
         * to the i.i.d. case (protocol/test_plan.md 1.4). */
        for (i = 0; i < c; ++i) out[i] = (uint16_t)(pkt_idx + (uint16_t)i * fr->p);
    } else {
        for (i = 0; i < c; ++i) out[i] = (uint16_t)((uint16_t)pkt_idx * c + i);
    }
    return (int)c;
}

size_t fc_packet_max_bytes(const fc_frame_t *fr, fc_dtype_t dtype)
{
    size_t c, w;
    if (!fr) return 0u;
    c = (size_t)(fr->m / fr->p);
    w = (dtype == FC_DTYPE_F32) ? 4u : ((dtype == FC_DTYPE_I16) ? 2u : 1u);
    return (size_t)FC_HDR_BYTES + c * w;
}

int fc_hdr_pack(const fc_hdr_t *h, uint8_t *buf, size_t buf_len)
{
    if (!h || !buf) return FC_ERR_ARG;
    if (buf_len < FC_HDR_BYTES) return FC_ERR_BUF;
    buf[0]  = FC_MAGIC;
    buf[1]  = (uint8_t)((FC_WIRE_VERSION << 4) | (h->scheme & 0x0Fu));
    buf[2]  = h->dtype;
    buf[3]  = h->map;
    buf[4]  = h->pkt_idx;
    buf[5]  = h->pkt_count;
    buf[6]  = h->n;
    buf[7]  = h->coeff_count;
    be_put_u16(&buf[8],  h->m);
    be_put_u16(&buf[10], h->stream_id);
    be_put_u32(&buf[12], h->epoch);
    be_put_f32(&buf[16], h->q_scale);
    return FC_HDR_BYTES;
}

int fc_hdr_unpack(const uint8_t *buf, size_t buf_len, fc_hdr_t *h)
{
    if (!buf || !h) return FC_ERR_ARG;
    if (buf_len < FC_HDR_BYTES) return FC_ERR_TRUNC;
    if (buf[0] != FC_MAGIC) return FC_ERR_MAGIC;
    if ((buf[1] >> 4) != FC_WIRE_VERSION) return FC_ERR_VERSION;
    h->magic       = buf[0];
    h->version     = (uint8_t)(buf[1] >> 4);
    h->scheme      = (uint8_t)(buf[1] & 0x0Fu);
    h->dtype       = buf[2];
    h->map         = buf[3];
    h->pkt_idx     = buf[4];
    h->pkt_count   = buf[5];
    h->n           = buf[6];
    h->coeff_count = buf[7];
    h->m           = be_get_u16(&buf[8]);
    h->stream_id   = be_get_u16(&buf[10]);
    h->epoch       = be_get_u32(&buf[12]);
    h->q_scale     = be_get_f32(&buf[16]);
    return FC_HDR_BYTES;
}

int fc_build_packet(const fc_frame_t *fr, const float *y, uint8_t pkt_idx,
                    fc_scheme_t scheme, fc_dtype_t dtype, float q_scale,
                    uint16_t stream_id, uint32_t epoch,
                    uint8_t *out, size_t out_len)
{
    uint16_t idx[64];
    fc_hdr_t h;
    int c, rc, i;
    size_t need, w, off;

    if (!fr || !y || !out) return FC_ERR_ARG;
    c = fc_packet_indices(fr, pkt_idx, idx, sizeof idx / sizeof idx[0]);
    if (c < 0) return c;

    w = (dtype == FC_DTYPE_F32) ? 4u : ((dtype == FC_DTYPE_I16) ? 2u : 1u);
    need = (size_t)FC_HDR_BYTES + (size_t)c * w;
    if (out_len < need) return FC_ERR_BUF;
    if (dtype != FC_DTYPE_F32 && !(q_scale > 0.0f)) return FC_ERR_ARG;

    h.magic = FC_MAGIC;
    h.version = FC_WIRE_VERSION;
    h.scheme = (uint8_t)scheme;
    h.dtype = (uint8_t)dtype;
    h.map = (uint8_t)fr->map;
    h.pkt_idx = pkt_idx;
    h.pkt_count = fr->p;
    h.n = (uint8_t)fr->n;
    h.coeff_count = (uint8_t)c;
    h.m = fr->m;
    h.stream_id = stream_id;
    h.epoch = epoch;
    h.q_scale = (dtype == FC_DTYPE_F32) ? 1.0f : q_scale;

    rc = fc_hdr_pack(&h, out, out_len);
    if (rc < 0) return rc;

    off = FC_HDR_BYTES;
    for (i = 0; i < c; ++i) {
        float v = y[idx[i]];
        if (dtype == FC_DTYPE_F32) {
            be_put_f32(&out[off], v);
        } else {
            int32_t qmax = (dtype == FC_DTYPE_I16) ? 32767 : 127;
            int64_t q = round_half_away(v / q_scale);
            if (q > qmax) q = qmax;
            if (q < -qmax) q = -qmax;
            if (dtype == FC_DTYPE_I16) be_put_u16(&out[off], (uint16_t)(int16_t)q);
            else out[off] = (uint8_t)(int8_t)q;
        }
        off += w;
    }
    return (int)need;
}

/* ----------------------------------------------------------------- receive --- */

int fc_rx_init(fc_rx_t *rx, float *y_acc, uint8_t *seen, uint16_t m, uint16_t n)
{
    if (!rx || !y_acc || !seen || m == 0u || n == 0u) return FC_ERR_ARG;
    rx->y_acc = y_acc;
    rx->seen = seen;
    rx->m = m;
    rx->n = n;
    rx->n_seen = 0u;
    rx->epoch = 0u;
    rx->stream_id = 0u;
    rx->pkt_seen_mask = 0u;
    rx->started = 0u;
    memset(y_acc, 0, (size_t)m * sizeof(float));
    memset(seen, 0, (size_t)m);
    return FC_OK;
}

int fc_rx_reset(fc_rx_t *rx, uint32_t epoch, uint16_t stream_id)
{
    if (!rx) return FC_ERR_ARG;
    memset(rx->y_acc, 0, (size_t)rx->m * sizeof(float));
    memset(rx->seen, 0, (size_t)rx->m);
    rx->n_seen = 0u;
    rx->epoch = epoch;
    rx->stream_id = stream_id;
    rx->pkt_seen_mask = 0u;
    rx->started = 1u;
    return FC_OK;
}

int fc_rx_push(fc_rx_t *rx, const fc_frame_t *fr, const uint8_t *pkt, size_t pkt_len)
{
    fc_hdr_t h;
    uint16_t idx[64];
    int c, rc, i;
    size_t w, off;

    if (!rx || !fr || !pkt) return FC_ERR_ARG;
    rc = fc_hdr_unpack(pkt, pkt_len, &h);
    if (rc < 0) return rc;

    if (h.m != rx->m || h.n != rx->n) return FC_ERR_ARG;
    if (!rx->started) fc_rx_reset(rx, h.epoch, h.stream_id);
    if (h.epoch != rx->epoch || h.stream_id != rx->stream_id) return FC_OK; /* not ours */
    if (h.pkt_idx >= fr->p) return FC_ERR_ARG;

    w = (h.dtype == FC_DTYPE_F32) ? 4u : ((h.dtype == FC_DTYPE_I16) ? 2u : 1u);
    if (pkt_len < (size_t)FC_HDR_BYTES + (size_t)h.coeff_count * w) return FC_ERR_TRUNC;

    c = fc_packet_indices(fr, h.pkt_idx, idx, sizeof idx / sizeof idx[0]);
    if (c < 0) return c;
    if ((uint8_t)c != h.coeff_count) return FC_ERR_ARG;

    off = FC_HDR_BYTES;
    for (i = 0; i < c; ++i) {
        float v;
        if (h.dtype == FC_DTYPE_F32) {
            v = be_get_f32(&pkt[off]);
        } else if (h.dtype == FC_DTYPE_I16) {
            v = (float)(int16_t)be_get_u16(&pkt[off]) * h.q_scale;
        } else {
            v = (float)(int8_t)pkt[off] * h.q_scale;
        }
        if (!rx->seen[idx[i]]) {          /* duplicates are idempotent, not additive */
            rx->y_acc[idx[i]] = v;
            rx->seen[idx[i]] = 1u;
            rx->n_seen++;
        }
        off += w;
    }
    rx->pkt_seen_mask |= (uint8_t)(1u << h.pkt_idx);
    return FC_OK;
}

/* ------------------------------------------------------------------ decode --- */

int fc_decode_tight(const fc_frame_t *fr, const float *y, const uint8_t *seen,
                    float *x_hat)
{
    uint16_t k, i;
    double g;

    if (!fr || !fr->a_f32 || !y || !x_hat) return FC_ERR_ARG;
    if (seen) {
        for (k = 0; k < fr->m; ++k) if (!seen[k]) return FC_ERR_INSUFFICIENT;
    }
    /* x = (n/m) A^T y.  The tight-frame synthesis: no inverse, no solve, O(mn). */
    for (i = 0; i < fr->n; ++i) x_hat[i] = 0.0f;
    g = (double)fr->n / (double)fr->m;
    for (k = 0; k < fr->m; ++k) {
        const float *row = &fr->a_f32[(size_t)k * fr->n];
        float yk = y[k];
        for (i = 0; i < fr->n; ++i) x_hat[i] += row[i] * yk;
    }
    for (i = 0; i < fr->n; ++i) x_hat[i] = (float)((double)x_hat[i] * g);
    return FC_OK;
}

/* In-place Cholesky of a symmetric n x n stored row-major in G.  Returns 0 on success,
 * -1 if a pivot is non-positive (not positive definite in this precision). */
static int cholesky_inplace(double *G, uint16_t n)
{
    uint16_t i, j, k;
    for (i = 0; i < n; ++i) {
        for (j = 0; j <= i; ++j) {
            double s = G[(size_t)i * n + j];
            for (k = 0; k < j; ++k) s -= G[(size_t)i * n + k] * G[(size_t)j * n + k];
            if (i == j) {
                if (!(s > 0.0)) return -1;
#ifdef FC_NO_MATH
                {   /* Newton sqrt, so the decoder still builds with -DFC_NO_MATH */
                    double r = s, prev = 0.0; int it;
                    if (r < 1.0) r = 1.0;
                    for (it = 0; it < 60 && r != prev; ++it) { prev = r; r = 0.5 * (r + s / r); }
                    G[(size_t)i * n + j] = r;
                }
#else
                G[(size_t)i * n + j] = sqrt(s);
#endif
            } else {
                G[(size_t)i * n + j] = s / G[(size_t)j * n + j];
            }
        }
        for (j = (uint16_t)(i + 1u); j < n; ++j) G[(size_t)i * n + j] = 0.0;
    }
    return 0;
}

static void cholesky_solve(const double *L, uint16_t n, double *b)
{
    uint16_t i;
    int32_t k;
    for (i = 0; i < n; ++i) {                     /* forward: L z = b */
        double s = b[i];
        for (k = 0; k < (int32_t)i; ++k) s -= L[(size_t)i * n + (uint16_t)k] * b[k];
        b[i] = s / L[(size_t)i * n + i];
    }
    for (k = (int32_t)n - 1; k >= 0; --k) {       /* back: L^T x = z */
        double s = b[k];
        for (i = (uint16_t)(k + 1); i < n; ++i) s -= L[(size_t)i * n + (uint16_t)k] * b[i];
        b[k] = s / L[(size_t)k * n + (uint16_t)k];
    }
}

int fc_decode_ls(const fc_frame_t *fr, const float *y, const uint8_t *seen,
                 float *x_hat, double *work, size_t work_len,
                 double ridge, double *out_cond, int *used_ridge)
{
    uint16_t i, j, k, n, m, n_seen = 0u;
    double *G, *b, trace = 0.0, dmax;

    if (!fr || !fr->a_f32 || !y || !x_hat || !work) return FC_ERR_ARG;
    n = fr->n;
    m = fr->m;
    if (work_len < (size_t)n * n + 3u * n) return FC_ERR_BUF;
    if (used_ridge) *used_ridge = 0;

    G = work;
    b = work + (size_t)n * n;

    for (k = 0; k < m; ++k) if (!seen || seen[k]) n_seen++;
    if (n_seen < n) return FC_ERR_INSUFFICIENT;

    /* G = A_S^T A_S and b = A_S^T y_S, accumulated in double.  O(s n^2 / 2). */
    for (i = 0; i < (uint16_t)((size_t)n * n); ++i) G[i] = 0.0;
    for (i = 0; i < n; ++i) b[i] = 0.0;
    for (k = 0; k < m; ++k) {
        const float *row;
        if (seen && !seen[k]) continue;
        row = &fr->a_f32[(size_t)k * n];
        for (i = 0; i < n; ++i) {
            double ri = (double)row[i];
            b[i] += ri * (double)y[k];
            for (j = i; j < n; ++j) G[(size_t)i * n + j] += ri * (double)row[j];
        }
    }
    for (i = 0; i < n; ++i)
        for (j = i; j < n; ++j) G[(size_t)j * n + i] = G[(size_t)i * n + j];

    for (i = 0; i < n; ++i) trace += G[(size_t)i * n + i];

    if (out_cond) {
        /* lambda_max of G by power iteration.  A Gershgorin bracket was tried first and
         * is worthless here: G is dense with strong off-diagonals, so the lower Gershgorin
         * bound is negative for every realistic sub-frame and the "estimate" degenerates.
         * Power iteration costs 12 * n^2 flops and actually converges.  lambda_min follows
         * below from inverse iteration through the Cholesky factor. */
        double *v = work + (size_t)n * n + n;
        double *z = v + n;
        double nrm;
        for (i = 0; i < n; ++i) v[i] = 1.0 + 0.01 * (double)i;   /* deterministic start */
        for (j = 0; j < 12u; ++j) {
            for (i = 0; i < n; ++i) {
                double s = 0.0;
                for (k = 0; k < n; ++k) s += G[(size_t)i * n + k] * v[k];
                z[i] = s;
            }
            nrm = 0.0;
            for (i = 0; i < n; ++i) nrm += z[i] * z[i];
#ifdef FC_NO_MATH
            { double r = nrm > 1.0 ? nrm : 1.0, pv = 0.0; int it;
              for (it = 0; it < 60 && r != pv; ++it) { pv = r; r = 0.5 * (r + nrm / r); }
              nrm = r; }
#else
            nrm = sqrt(nrm);
#endif
            if (!(nrm > 0.0)) break;
            for (i = 0; i < n; ++i) v[i] = z[i] / nrm;
        }
        dmax = 0.0;
        for (i = 0; i < n; ++i) {                    /* Rayleigh quotient, ||v|| = 1 */
            double s = 0.0;
            for (k = 0; k < n; ++k) s += G[(size_t)i * n + k] * v[k];
            dmax += v[i] * s;
        }
        *out_cond = dmax;      /* completed after the factorisation, below */
    }

    if (ridge > 0.0)
        for (i = 0; i < n; ++i) G[(size_t)i * n + i] += ridge;

    if (cholesky_inplace(G, n) != 0) {
        /* Not PD in double: rebuild G and retry once with a Tikhonov ridge scaled to the
         * matrix.  Reported through *used_ridge -- the analysis must be able to exclude
         * ridge-rescued epochs, because a ridged solve is a biased estimator and lumping
         * it in with clean solves would flatter the frame arm. */
        double lam;
        for (i = 0; i < (uint16_t)((size_t)n * n); ++i) G[i] = 0.0;
        for (i = 0; i < n; ++i) b[i] = 0.0;
        for (k = 0; k < m; ++k) {
            const float *row;
            if (seen && !seen[k]) continue;
            row = &fr->a_f32[(size_t)k * n];
            for (i = 0; i < n; ++i) {
                double ri = (double)row[i];
                b[i] += ri * (double)y[k];
                for (j = i; j < n; ++j) G[(size_t)i * n + j] += ri * (double)row[j];
            }
        }
        for (i = 0; i < n; ++i)
            for (j = i; j < n; ++j) G[(size_t)j * n + i] = G[(size_t)i * n + j];
        lam = 1e-6 * (trace / (double)n);
        if (!(lam > 0.0)) lam = 1e-12;
        for (i = 0; i < n; ++i) G[(size_t)i * n + i] += lam;
        if (cholesky_inplace(G, n) != 0) return FC_ERR_SINGULAR;
        if (used_ridge) *used_ridge = 1;
    }

    if (out_cond) {
        /* lambda_min by inverse iteration through the Cholesky factor now sitting in G.
         * Each step is two triangular solves, O(n^2).  The Rayleigh quotient of the
         * converged vector is lambda_min, so cond(G) = dmax/dmin and cond(A_S) ~
         * sqrt(cond(G)).  Note the estimate is computed on the RIDGED matrix when the
         * ridge path was taken; *used_ridge tells the caller to distrust it. */
        double *v = work + (size_t)n * n + n;
        double *z = v + n;
        double nrm, dmin_est = 0.0;
        dmax = *out_cond;
        for (i = 0; i < n; ++i) v[i] = 1.0 + 0.01 * (double)i;
        for (j = 0; j < 12u; ++j) {
            for (i = 0; i < n; ++i) z[i] = v[i];
            cholesky_solve(G, n, z);                 /* z <- G^-1 v */
            nrm = 0.0;
            for (i = 0; i < n; ++i) nrm += z[i] * z[i];
#ifdef FC_NO_MATH
            { double r = nrm > 1.0 ? nrm : 1.0, pv = 0.0; int it;
              for (it = 0; it < 60 && r != pv; ++it) { pv = r; r = 0.5 * (r + nrm / r); }
              nrm = r; }
#else
            nrm = sqrt(nrm);
#endif
            if (!(nrm > 0.0)) break;
            for (i = 0; i < n; ++i) v[i] = z[i] / nrm;
        }
        for (i = 0; i < n; ++i) z[i] = v[i];
        cholesky_solve(G, n, z);
        for (i = 0; i < n; ++i) dmin_est += v[i] * z[i];   /* = 1/lambda_min */
        *out_cond = (dmin_est > 0.0) ? (dmax * dmin_est) : 1e300;
    }

    cholesky_solve(G, n, b);
    for (i = 0; i < n; ++i) x_hat[i] = (float)b[i];
    return FC_OK;
}

/* --------------------------------------------------- decode-free statistics -- */

int fc_energy_estimate(const fc_frame_t *fr, const float *y, const uint8_t *seen,
                       float *energy_hat, float *rms_hat)
{
#ifdef FC_NO_MATH
    (void)fr; (void)y; (void)seen; (void)energy_hat; (void)rms_hat;
    return FC_ERR_ARG;
#else
    uint16_t k, s = 0u;
    double acc = 0.0, e;

    if (!fr || !y) return FC_ERR_ARG;
    for (k = 0; k < fr->m; ++k) {
        if (seen && !seen[k]) continue;
        acc += (double)y[k] * (double)y[k];
        s++;
    }
    if (s == 0u) return FC_ERR_INSUFFICIENT;

    /* Unbiased over uniformly random erasure patterns:  ||x||^2 = (n/s) sum_S y_k^2.
     * With all m present this collapses to the exact Parseval identity (n/m)||y||^2. */
    e = ((double)fr->n / (double)s) * acc;
    if (energy_hat) *energy_hat = (float)e;
    if (rms_hat) *rms_hat = (float)sqrt(e / (double)fr->n);
    return FC_OK;
#endif
}

float fc_nmse(const float *x, const float *x_hat, uint16_t n)
{
    uint16_t i;
    double num = 0.0, den = 0.0;
    if (!x || !x_hat || n == 0u) return -1.0f;
    for (i = 0; i < n; ++i) {
        double d = (double)x[i] - (double)x_hat[i];
        num += d * d;
        den += (double)x[i] * (double)x[i];
    }
    if (den <= 0.0) return (num <= 0.0) ? 0.0f : -1.0f;
    return (float)(num / den);
}

const char *fc_strerror(int status)
{
    switch (status) {
    case FC_OK:               return "ok";
    case FC_ERR_ARG:          return "bad argument";
    case FC_ERR_BUF:          return "buffer too small";
    case FC_ERR_MAGIC:        return "not a frame-codec packet";
    case FC_ERR_VERSION:      return "unsupported wire version";
    case FC_ERR_TRUNC:        return "packet truncated";
    case FC_ERR_SINGULAR:     return "sub-frame singular in working precision";
    case FC_ERR_INSUFFICIENT: return "fewer than n surviving coefficients";
    default:                  return "unknown status";
    }
}
