/* =============================================================================
 * test_frame_codec.c -- host unit test + cross-language vector dump.
 *
 * Two jobs:
 *
 *  1. --selftest   Self-contained assertions that need no Python: header round-trip,
 *                  packet build/parse, tight synthesis, least-squares decode, the
 *                  decode-free energy identity, q15 encode, erasure behaviour.
 *                  Exit 0 iff every assertion passes.
 *
 *  2. --dump       Emit a machine-readable vector dump on stdout for
 *                  host/tests/test_c_vs_numpy.py, which recomputes everything in numpy
 *                  from the SAME frame_table.npz and requires agreement to <= 1e-5
 *                  relative.  This is the C-vs-reference test the brief asks for.
 *
 * The test signals come from a 32-bit LCG whose recurrence is reproduced exactly in
 * Python (see host/tests/test_c_vs_numpy.py:lcg_signal), so both languages see bit-
 * identical inputs and any disagreement is genuinely in the codec, not in the stimulus.
 *
 * Build:  see Makefile.  gcc -std=c99 -Wall -Wextra -Wpedantic -O2
 * =============================================================================
 */

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>

#include "frame_codec.h"

/* ------------------------------------------------------------ test harness -- */
static int g_fail = 0;
static int g_checks = 0;

#define CHECK(cond, ...)                                                              \
    do {                                                                              \
        g_checks++;                                                                   \
        if (!(cond)) {                                                                \
            g_fail++;                                                                 \
            printf("  FAIL  %s:%d  ", __FILE__, __LINE__);                            \
            printf(__VA_ARGS__);                                                      \
            printf("\n");                                                             \
        }                                                                             \
    } while (0)

#define CHECK_NEAR(a, b, tol, ...)                                                    \
    do {                                                                              \
        double _d = fabs((double)(a) - (double)(b));                                  \
        g_checks++;                                                                   \
        if (!(_d <= (tol))) {                                                         \
            g_fail++;                                                                 \
            printf("  FAIL  %s:%d  |%.9g - %.9g| = %.3g > %.3g  ",                    \
                   __FILE__, __LINE__, (double)(a), (double)(b), _d, (double)(tol));  \
            printf(__VA_ARGS__);                                                      \
            printf("\n");                                                             \
        }                                                                             \
    } while (0)

/* ------------------------------------------------------ deterministic input -- */
/* Numerical Recipes LCG.  Exactly reproduced in Python; do not "improve" it. */
static uint32_t lcg_state;
static void lcg_seed(uint32_t s) { lcg_state = s; }
static float lcg_next(void)
{
    lcg_state = lcg_state * 1664525u + 1013904223u;
    return (float)((double)(lcg_state >> 8) / 8388608.0 - 1.0);  /* [-1, 1) */
}

/* ------------------------------------------------------------------ buffers -- */
#define MAXN 64
#define MAXM 256
#define MAXPKT 512

static float   x[MAXN], y[MAXM], x_hat[MAXN];
static int16_t xq[MAXN], yq[MAXM];
static float   y_acc[MAXM];
static uint8_t seen[MAXM];
static double  work[MAXN * MAXN + 3 * MAXN];
static uint8_t pktbuf[MAXPKT];

/* ================================================================= self-test == */
static void t_frame(const fc_frame_t *fr)
{
    float resid;
    static float w2[MAXN * MAXN];
    int rc = fc_frame_check_tight(fr, w2, sizeof w2 / sizeof w2[0], &resid);
    printf("[frame ] m=%u n=%u P=%u map=%s  tightness residual = %.3e\n",
           (unsigned)fr->m, (unsigned)fr->n, (unsigned)fr->p,
           fr->map == FC_MAP_STRIDE ? "stride" : "contiguous", (double)resid);
    CHECK(rc == FC_OK, "fc_frame_check_tight -> %s", fc_strerror(rc));
    /* float32 table, O(m) accumulation per entry: 1e-5 is the honest bar here. */
    CHECK(resid < 1e-5f, "frame is not tight: residual %.3e", (double)resid);
}

static void t_header_roundtrip(void)
{
    fc_hdr_t h, g;
    int rc;
    memset(&h, 0, sizeof h);
    h.scheme = FC_SCHEME_FRAME; h.dtype = FC_DTYPE_I16; h.map = FC_MAP_STRIDE;
    h.pkt_idx = 5; h.pkt_count = 8; h.n = 32; h.coeff_count = 8;
    h.m = 64; h.stream_id = 0xBEEF; h.epoch = 0xDEADBEEFu; h.q_scale = 1.2345e-3f;

    rc = fc_hdr_pack(&h, pktbuf, sizeof pktbuf);
    CHECK(rc == (int)FC_HDR_BYTES, "pack returned %d", rc);
    rc = fc_hdr_unpack(pktbuf, FC_HDR_BYTES, &g);
    CHECK(rc == (int)FC_HDR_BYTES, "unpack returned %d", rc);
    CHECK(g.scheme == h.scheme && g.dtype == h.dtype && g.map == h.map, "enum fields");
    CHECK(g.pkt_idx == h.pkt_idx && g.pkt_count == h.pkt_count, "packet fields");
    CHECK(g.n == h.n && g.m == h.m && g.coeff_count == h.coeff_count, "dimensions");
    CHECK(g.stream_id == h.stream_id && g.epoch == h.epoch, "ids");
    CHECK(g.q_scale == h.q_scale, "q_scale exact bit round-trip");

    /* truncation and corruption are rejected, not silently accepted */
    CHECK(fc_hdr_unpack(pktbuf, FC_HDR_BYTES - 1u, &g) == FC_ERR_TRUNC, "truncation");
    pktbuf[0] = 0x00;
    CHECK(fc_hdr_unpack(pktbuf, FC_HDR_BYTES, &g) == FC_ERR_MAGIC, "bad magic");
    pktbuf[0] = FC_MAGIC; pktbuf[1] = (uint8_t)((15u << 4) | 1u);
    CHECK(fc_hdr_unpack(pktbuf, FC_HDR_BYTES, &g) == FC_ERR_VERSION, "bad version");
    printf("[hdr   ] round-trip, truncation, magic, version: checked\n");
}

static void t_packet_map(const fc_frame_t *fr)
{
    uint16_t idx[MAXM];
    int counts[9];
    uint8_t j;
    int i, c, total = 0;
    static uint8_t hit[MAXM];

    memset(hit, 0, sizeof hit);
    memset(counts, 0, sizeof counts);
    for (j = 0; j < fr->p; ++j) {
        c = fc_packet_indices(fr, j, idx, MAXM);
        CHECK(c > 0, "fc_packet_indices(%u) -> %d", (unsigned)j, c);
        counts[j] = c;
        total += c;
        for (i = 0; i < c; ++i) {
            CHECK(idx[i] < fr->m, "index %u out of range", (unsigned)idx[i]);
            CHECK(hit[idx[i]] == 0u, "coefficient %u carried twice", (unsigned)idx[i]);
            hit[idx[i]] = 1u;
        }
    }
    CHECK(total == (int)fr->m, "packets cover %d of %u coefficients", total, (unsigned)fr->m);
    for (i = 0; i < (int)fr->m; ++i) CHECK(hit[i] == 1u, "coefficient %d never sent", i);
    CHECK(fc_packet_indices(fr, fr->p, idx, MAXM) == FC_ERR_ARG, "out-of-range packet");
    printf("[map   ] %u packets partition all %u coefficients exactly once\n",
           (unsigned)fr->p, (unsigned)fr->m);
}

static void t_tight_synthesis(const fc_frame_t *fr)
{
    uint16_t i;
    float nm;
    lcg_seed(12345u);
    for (i = 0; i < fr->n; ++i) x[i] = lcg_next();
    CHECK(fc_encode_f32(fr, x, y) == FC_OK, "encode");
    memset(seen, 1, fr->m);
    CHECK(fc_decode_tight(fr, y, seen, x_hat) == FC_OK, "tight decode");
    nm = fc_nmse(x, x_hat, fr->n);
    printf("[tight ] x = (n/m) A^T A x  round-trip NMSE = %.3e\n", (double)nm);
    /* This is the tightness identity itself, in float32.  Anything above ~1e-10 means
     * the table is not tight, not that float32 is imprecise. */
    CHECK(nm < 1e-10f, "tight synthesis NMSE %.3e", (double)nm);

    /* And the least-squares decoder must agree with it when nothing is lost. */
    CHECK(fc_decode_ls(fr, y, seen, x_hat, work, sizeof work / sizeof work[0],
                       0.0, NULL, NULL) == FC_OK, "ls decode, no loss");
    nm = fc_nmse(x, x_hat, fr->n);
    printf("[ls    ] full-survivor least-squares NMSE  = %.3e\n", (double)nm);
    CHECK(nm < 1e-10f, "ls decode with all coefficients NMSE %.3e", (double)nm);
}

static void t_erasures(const fc_frame_t *fr)
{
    uint16_t idx[MAXM];
    uint16_t i;
    uint8_t drop, j;
    int c, rc, used_ridge;
    double cond_est;
    float nm;

    lcg_seed(999u);
    for (i = 0; i < fr->n; ++i) x[i] = lcg_next();
    fc_encode_f32(fr, x, y);

    /* Drop packets one at a time, from 0 up to P - s_min, and watch NMSE.
     * Below the threshold we require essentially exact recovery; at and past it we only
     * require that the decoder degrades instead of exploding or refusing. */
    for (drop = 0; drop + 1u < fr->p; ++drop) {
        memset(seen, 1, fr->m);
        for (j = 0; j < drop; ++j) {
            c = fc_packet_indices(fr, j, idx, MAXM);
            for (i = 0; i < (uint16_t)c; ++i) seen[idx[i]] = 0u;
        }
        rc = fc_decode_ls(fr, y, seen, x_hat, work, sizeof work / sizeof work[0],
                          0.0, &cond_est, &used_ridge);
        {
            uint16_t s = 0;
            for (i = 0; i < fr->m; ++i) if (seen[i]) s++;
            if (s >= fr->n) {
                CHECK(rc == FC_OK, "ls decode with %u survivors -> %s",
                      (unsigned)s, fc_strerror(rc));
                nm = fc_nmse(x, x_hat, fr->n);
                printf("[erase ] dropped %u/%u packets, %2u/%2u coeff survive,"
                       " NMSE = %.3e  sqrt(condEst(G)) = %.3g%s\n",
                       (unsigned)drop, (unsigned)fr->p, (unsigned)s, (unsigned)fr->m,
                       (double)nm, sqrt(cond_est), used_ridge ? "  [RIDGED]" : "");
                /* 1e-6 not 1e-12: at the exactly-determined survivor count the normal
                 * equations square a condition number of ~800, and float32 coefficients
                 * carry ~7 digits.  This is the documented precision limit, not a bug. */
                CHECK(nm < 1e-6f, "recovery above threshold: NMSE %.3e at %u survivors",
                      (double)nm, (unsigned)s);
            } else {
                CHECK(rc == FC_ERR_INSUFFICIENT,
                      "expected FC_ERR_INSUFFICIENT with %u survivors, got %s",
                      (unsigned)s, fc_strerror(rc));
                printf("[erase ] dropped %u/%u packets, %2u/%2u coeff survive,"
                       " below n -> %s (host decoder falls back to min-norm)\n",
                       (unsigned)drop, (unsigned)fr->p, (unsigned)s, (unsigned)fr->m,
                       fc_strerror(rc));
            }
        }
    }
}

static void t_energy_identity(const fc_frame_t *fr)
{
    uint16_t i, k;
    double e_true = 0.0;
    float e_hat, rms_hat;

    lcg_seed(4242u);
    for (i = 0; i < fr->n; ++i) { x[i] = lcg_next(); e_true += (double)x[i] * x[i]; }
    fc_encode_f32(fr, x, y);

    memset(seen, 1, fr->m);
    CHECK(fc_energy_estimate(fr, y, seen, &e_hat, &rms_hat) == FC_OK, "energy, full");
    printf("[energy] full survivors : ||x||^2 = %.9g, (n/m)||y||^2 = %.9g\n",
           e_true, (double)e_hat);
    CHECK_NEAR(e_hat, e_true, 1e-4 * e_true, "Parseval identity");

    /* Decode-free estimate with half the coefficients gone.  Unbiased, not exact: the
     * assertion is on the ESTIMATOR, so the tolerance is statistical, and the paper must
     * report its variance rather than pretending it is exact. */
    for (k = 0; k < fr->m; ++k) seen[k] = (uint8_t)((k % 2u) == 0u);
    CHECK(fc_energy_estimate(fr, y, seen, &e_hat, &rms_hat) == FC_OK, "energy, half");
    printf("[energy] 50%% survivors  : estimate  = %.9g  (rel err %.3g, no decode)\n",
           (double)e_hat, fabs((double)e_hat - e_true) / e_true);
    CHECK(fabs((double)e_hat - e_true) < 0.5 * e_true, "energy estimator within 50%%");
}

static void t_q15(const fc_frame_t *fr)
{
    uint16_t i, n_sat = 0;
    double num = 0.0, den = 0.0;
    const uint8_t out_shift = 2u;
    const float gain = 32767.0f;

    lcg_seed(777u);
    for (i = 0; i < fr->n; ++i) {
        x[i] = lcg_next() * 0.5f;                 /* half scale: realistic headroom */
        xq[i] = (int16_t)lrintf(x[i] * gain);
    }
    CHECK(fc_encode_f32(fr, x, y) == FC_OK, "f32 encode");
    CHECK(fc_encode_q15(fr, xq, yq, out_shift, &n_sat) == FC_OK, "q15 encode");

    for (i = 0; i < fr->m; ++i) {
        double ref = (double)y[i];
        double got = (double)yq[i] * (double)fc_q15_out_gain(out_shift) / (double)gain;
        num += (got - ref) * (got - ref);
        den += ref * ref;
    }
    printf("[q15   ] integer encoder vs float encoder: NMSE = %.3e, saturated = %u\n",
           num / den, (unsigned)n_sat);
    CHECK(n_sat == 0u, "%u coefficients saturated at out_shift=%u", (unsigned)n_sat,
          (unsigned)out_shift);
    /* Expected error is dominated by the 2^out_shift resolution loss on a 15-bit code:
     * roughly (2^out_shift/32767)^2/12 relative to unit-scale coefficients. */
    CHECK(num / den < 1e-6, "q15 vs f32 NMSE %.3e too large", num / den);
}

static void t_packet_roundtrip(const fc_frame_t *fr, fc_dtype_t dtype, const char *name)
{
    fc_rx_t rx;
    uint16_t i;
    int rc, nb;
    uint8_t j;
    float nm, q_scale = 1.0f;
    static uint8_t codes[MAXM * 4];
    uint16_t n_sat = 0;

    lcg_seed(31337u);
    for (i = 0; i < fr->n; ++i) x[i] = lcg_next();
    fc_encode_f32(fr, x, y);
    CHECK(fc_quantize_coeffs(y, fr->m, dtype, codes, sizeof codes, &q_scale, &n_sat)
          == FC_OK, "quantize %s", name);

    CHECK(fc_rx_init(&rx, y_acc, seen, fr->m, fr->n) == FC_OK, "rx init");
    fc_rx_reset(&rx, 7u, 1u);

    for (j = 0; j < fr->p; ++j) {
        nb = fc_build_packet(fr, y, j, FC_SCHEME_FRAME, dtype, q_scale, 1u, 7u,
                             pktbuf, sizeof pktbuf);
        CHECK(nb > 0, "build packet %u -> %d", (unsigned)j, nb);
        CHECK((size_t)nb <= fc_packet_max_bytes(fr, dtype),
              "packet larger than fc_packet_max_bytes advertises");
        if (j == 1u) {  /* deliver one packet twice: must be idempotent */
            rc = fc_rx_push(&rx, fr, pktbuf, (size_t)nb);
            CHECK(rc == FC_OK, "rx push dup -> %s", fc_strerror(rc));
        }
        rc = fc_rx_push(&rx, fr, pktbuf, (size_t)nb);
        CHECK(rc == FC_OK, "rx push %u -> %s", (unsigned)j, fc_strerror(rc));
    }
    CHECK(rx.n_seen == fr->m, "rx saw %u of %u coefficients",
          (unsigned)rx.n_seen, (unsigned)fr->m);
    CHECK(rx.pkt_seen_mask == (uint8_t)((1u << fr->p) - 1u), "packet mask");

    /* a packet from a different epoch must be ignored, not merged */
    nb = fc_build_packet(fr, y, 0u, FC_SCHEME_FRAME, dtype, q_scale, 1u, 8u,
                         pktbuf, sizeof pktbuf);
    CHECK(fc_rx_push(&rx, fr, pktbuf, (size_t)nb) == FC_OK, "foreign epoch accepted quietly");
    CHECK(rx.epoch == 7u, "epoch changed by a foreign packet");

    CHECK(fc_decode_ls(fr, rx.y_acc, rx.seen, x_hat, work,
                       sizeof work / sizeof work[0], 0.0, NULL, NULL) == FC_OK, "decode");
    nm = fc_nmse(x, x_hat, fr->n);
    printf("[wire  ] %-4s  bytes/packet = %2d  epoch NMSE after full delivery = %.3e\n",
           name, nb, (double)nm);
    if (dtype == FC_DTYPE_F32)      CHECK(nm < 1e-10f, "f32 wire NMSE %.3e", (double)nm);
    else if (dtype == FC_DTYPE_I16) CHECK(nm < 1e-7f,  "i16 wire NMSE %.3e", (double)nm);
    else                            CHECK(nm < 1e-3f,  "i8 wire NMSE %.3e",  (double)nm);
}

static int selftest(void)
{
    fc_frame_t fr;
    int rc = fc_frame_builtin(&fr);
    if (rc != FC_OK) {
        printf("fc_frame_builtin failed (%s).  Build with -DFC_WITH_BUILTIN_TABLE and"
               " generate frame_table.h first.\n", fc_strerror(rc));
        return 1;
    }
    printf("================ frame_codec self-test ================\n");
    t_frame(&fr);
    t_header_roundtrip();
    t_packet_map(&fr);
    t_tight_synthesis(&fr);
    t_erasures(&fr);
    t_energy_identity(&fr);
    t_q15(&fr);
    t_packet_roundtrip(&fr, FC_DTYPE_F32, "f32");
    t_packet_roundtrip(&fr, FC_DTYPE_I16, "i16");
    t_packet_roundtrip(&fr, FC_DTYPE_I8,  "i8");
    printf("=======================================================\n");
    printf("%d checks, %d failures -> %s\n", g_checks, g_fail, g_fail ? "FAIL" : "PASS");
    return g_fail ? 1 : 0;
}

/* ==================================================================== dump ==== */
/* Machine-readable, one record per line, so the Python side can parse it without a
 * JSON dependency and diff it against numpy.  Floats printed with %.9e, which
 * round-trips IEEE-754 binary32 exactly. */
static void dump_vectors(int n_signals)
{
    fc_frame_t fr;
    int s, rc, nb;
    uint16_t i, n_sat;
    uint8_t j;
    float q_scale;
    static uint8_t codes[MAXM * 4];

    rc = fc_frame_builtin(&fr);
    if (rc != FC_OK) { printf("# ERROR %s\n", fc_strerror(rc)); exit(1); }

    printf("# frame_codec vector dump v1\n");
    printf("M %u\nN %u\nP %u\nMAP %u\nQ15ONE %ld\nHDR %u\n",
           (unsigned)fr.m, (unsigned)fr.n, (unsigned)fr.p, (unsigned)fr.map,
           (long)fr.q15_one, (unsigned)FC_HDR_BYTES);

    for (s = 0; s < n_signals; ++s) {
        const uint8_t out_shift = 2u;
        lcg_seed((uint32_t)(1000u + (uint32_t)s));
        for (i = 0; i < fr.n; ++i) x[i] = lcg_next();
        for (i = 0; i < fr.n; ++i) xq[i] = (int16_t)lrintf(x[i] * 16383.0f);

        printf("SIG %d\n", s);
        printf("X");
        for (i = 0; i < fr.n; ++i) printf(" %.9e", (double)x[i]);
        printf("\n");
        printf("XQ");
        for (i = 0; i < fr.n; ++i) printf(" %d", (int)xq[i]);
        printf("\n");

        fc_encode_f32(&fr, x, y);
        printf("Y");
        for (i = 0; i < fr.m; ++i) printf(" %.9e", (double)y[i]);
        printf("\n");

        fc_encode_f32_cmsis(&fr, x, y);           /* same result path, or CMSIS if built */
        printf("YCMSIS");
        for (i = 0; i < fr.m; ++i) printf(" %.9e", (double)y[i]);
        printf("\n");

        n_sat = 0;
        fc_encode_q15(&fr, xq, yq, out_shift, &n_sat);
        printf("YQ15 %u %u", (unsigned)out_shift, (unsigned)n_sat);
        for (i = 0; i < fr.m; ++i) printf(" %d", (int)yq[i]);
        printf("\n");

        fc_encode_f32(&fr, x, y);
        n_sat = 0;
        fc_quantize_coeffs(y, fr.m, FC_DTYPE_I16, codes, sizeof codes, &q_scale, &n_sat);
        printf("QSCALE16 %.9e %u\n", (double)q_scale, (unsigned)n_sat);

        for (j = 0; j < fr.p; ++j) {
            nb = fc_build_packet(&fr, y, j, FC_SCHEME_FRAME, FC_DTYPE_F32, 1.0f,
                                 0x1234u, (uint32_t)s, pktbuf, sizeof pktbuf);
            printf("PKT32 %u %d", (unsigned)j, nb);
            for (i = 0; i < (uint16_t)nb; ++i) printf(" %02x", pktbuf[i]);
            printf("\n");

            nb = fc_build_packet(&fr, y, j, FC_SCHEME_FRAME, FC_DTYPE_I16, q_scale,
                                 0x1234u, (uint32_t)s, pktbuf, sizeof pktbuf);
            printf("PKT16 %u %d", (unsigned)j, nb);
            for (i = 0; i < (uint16_t)nb; ++i) printf(" %02x", pktbuf[i]);
            printf("\n");
        }

        /* A least-squares decode from a fixed survivor pattern, so the Python side can
         * check the C solver against its SVD pseudo-inverse, not just the encoder. */
        memset(seen, 1, fr.m);
        for (j = 0; j < 3u; ++j) {
            uint16_t idx[MAXM];
            int c = fc_packet_indices(&fr, j, idx, MAXM);
            for (i = 0; i < (uint16_t)c; ++i) seen[idx[i]] = 0u;
        }
        rc = fc_decode_ls(&fr, y, seen, x_hat, work, sizeof work / sizeof work[0],
                          0.0, NULL, NULL);
        printf("DROP3 %d", rc);
        for (i = 0; i < fr.n; ++i) printf(" %.9e", (double)x_hat[i]);
        printf("\n");
    }
    printf("# end\n");
}

int main(int argc, char **argv)
{
    if (argc > 1 && strcmp(argv[1], "--dump") == 0)
        { dump_vectors(argc > 2 ? atoi(argv[2]) : 4); return 0; }
    return selftest();
}
