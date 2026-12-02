/* Native test driver for rb8_norm2.c (2026-12-02) - OFFLINE. Built WITH AddressSanitizer:
 *   cl /nologo /Od /Zi /W4 /fsanitize=address test_native.c /Fe:test_native_asan_od.exe
 *   cl /nologo /O2 /Zi /W4 /fsanitize=address test_native.c /Fe:test_native_asan_o2.exe
 * Every buffer is a malloc of EXACTLY the size the call needs, so one element read or written outside any of them is
 * reported by AddressSanitizer. Results are compared bit for bit with a plain scalar transcription of OpenCV's loop.
 *   test_native_asan.exe          all tests; exit code 0 = everything passed
 *   test_native_asan.exe oob      deliberately states a wrong capacity: AddressSanitizer MUST stop the program
 */
#define RB8N_STATIC
#include "rb8_norm2.c"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static unsigned long long rng_state = 0x9E3779B97F4A7C15ULL;
static unsigned rnd(void) { rng_state ^= rng_state << 13; rng_state ^= rng_state >> 7; rng_state ^= rng_state << 17; return (unsigned)(rng_state >> 32); }
static double urnd(void) { return (double)rnd() / 4294967296.0; }

static long long g_cases, g_values, g_mismatch, g_neg, g_neg_fail, g_branch_div, g_branch_one, g_branch_zero, g_flat;

/* content: 0 random, 1 constant, 2 two adjacent values, 3 black/white, 4 horizontal gradient, 5 saturated white */
static void fill_image(unsigned char *img, int H, int W, int content)
{
    int base = (int)(rnd() % 255);
    for (int i = 0; i < H * W; i++) {
        switch (content) {
        case 0: img[i] = (unsigned char)(rnd() & 255); break;
        case 1: img[i] = (unsigned char)base; break;
        case 2: img[i] = (unsigned char)(base + (rnd() % 16 == 0)); break;
        case 3: img[i] = (unsigned char)((rnd() & 1) ? 255 : 0); break;
        case 4: img[i] = (unsigned char)((i % W) * 255 / (W > 1 ? W - 1 : 1)); break;
        default: img[i] = 255; break;
        }
    }
}

static void integrals(const unsigned char *img, int H, int W, double *sum, double *sq)
{
    int step = W + 1;
    for (int j = 0; j <= W; j++) sum[j] = sq[j] = 0.0;
    for (int i = 1; i <= H; i++) {
        double rs = 0.0, rq = 0.0;
        sum[(size_t)i * step] = sq[(size_t)i * step] = 0.0;
        for (int j = 1; j <= W; j++) {
            double v = img[(size_t)(i - 1) * W + (j - 1)];
            rs += v; rq += v * v;
            sum[(size_t)i * step + j] = sum[(size_t)(i - 1) * step + j] + rs;
            sq[(size_t)i * step + j] = sq[(size_t)(i - 1) * step + j] + rq;
        }
    }
}

/* Plain transcription of OpenCV's common_matchTemplate inner loop (TM_CCOEFF_NORMED, one channel). */
static void ref_norm(const double *sum, const double *sq, int H, int W, int th, int tw, const float *raw,
                     double templMean, double templNorm, float *out, double *ws_out, double *t_out)
{
    int rows = H - th + 1, cols = W - tw + 1, step = W + 1;
    double invArea = 1. / ((double)th * tw);
    for (int i = 0; i < rows; i++) {
        const double *p0 = sum + (size_t)i * step, *p1 = p0 + tw, *p2 = p0 + (size_t)th * step, *p3 = p2 + tw;
        const double *q0 = sq + (size_t)i * step, *q1 = q0 + tw, *q2 = q0 + (size_t)th * step, *q3 = q2 + tw;
        for (int j = 0; j < cols; j++) {
            size_t k = (size_t)i * cols + j;
            double num = raw ? raw[k] : 0.0, t, wndMean2 = 0, wndSum2 = 0, diff2, lim;
            t = p0[j] - p1[j] - p2[j] + p3[j];
            if (ws_out) ws_out[k] = t;
            wndMean2 += t * t; num -= t * templMean; wndMean2 *= invArea;
            t = q0[j] - q1[j] - q2[j] + q3[j]; wndSum2 += t;
            diff2 = wndSum2 - wndMean2; diff2 = diff2 > 0 ? diff2 : 0;
            lim = 10 * FLT_EPSILON * wndSum2; lim = lim < 0.5 ? lim : 0.5;
            if (diff2 <= lim) t = 0; else t = sqrt(diff2) * templNorm;
            if (t_out) t_out[k] = t;
            if (!raw) continue;
            if (fabs(num) < t) { num /= t; g_branch_div++; }
            else if (fabs(num) < t * 1.125) { num = num > 0 ? 1 : -1; g_branch_one++; }
            else { num = 0; g_branch_zero++; }
            out[k] = (float)num;
        }
    }
}

static void one_case(int H, int W, int th, int tw, int content)
{
    long long n = rb8n2_positions(H, W, th, tw), ni = ((long long)H + 1) * (W + 1);
    unsigned char *img = malloc((size_t)H * W), *tpl = malloc((size_t)th * tw);
    double *sum = malloc((size_t)ni * sizeof(double)), *sq = malloc((size_t)ni * sizeof(double));
    float *wsum = malloc((size_t)n * sizeof(float)), *res = malloc((size_t)n * sizeof(float)), *raw = malloc((size_t)n * sizeof(float));
    float *expect = malloc((size_t)n * sizeof(float));
    double *rt = malloc((size_t)n * sizeof(double)), *ws_ref = malloc((size_t)n * sizeof(double)), *t_ref = malloc((size_t)n * sizeof(double));
    double mean = 0, var = 0, norm, invArea = 1. / ((double)th * tw);
    int rc;
    fill_image(img, H, W, content);
    for (int i = 0; i < th * tw; i++) { tpl[i] = (unsigned char)(rnd() & 255); mean += tpl[i]; }
    mean /= (double)th * tw;
    for (int i = 0; i < th * tw; i++) var += (tpl[i] - mean) * (tpl[i] - mean);
    var /= (double)th * tw;
    norm = sqrt(var); norm /= sqrt(invArea);
    integrals(img, H, W, sum, sq);
    ref_norm(sum, sq, H, W, th, tw, NULL, mean, norm > 0 ? norm : 1.0, NULL, ws_ref, t_ref);
    for (long long k = 0; k < n; k++)            /* raw correlations placed to exercise all three result branches */
        raw[k] = (float)(ws_ref[k] * mean + (urnd() * 2.0 - 1.0) * 1.3 * t_ref[k]);
    rc = rb8n2_prepare(sum, sq, ni, H, W, th, tw, wsum, rt, n);
    g_cases++;
    if ((long long)th * tw * 255LL >= RB8N_EXACT_SUM) { if (rc != RB8N_E_EXACT) g_mismatch++; goto done; }
    if (rc != RB8N_OK) { g_mismatch++; goto done; }
    for (long long k = 0; k < n; k++) if ((double)wsum[k] != ws_ref[k]) g_mismatch++;
    if (!(norm > 0)) {                            /* flat template: apply must refuse and leave res untouched */
        memcpy(res, raw, (size_t)n * sizeof(float)); g_flat++;
        if (rb8n2_apply(res, n, wsum, rt, n, n, mean, norm) != RB8N_E_VALUE || memcmp(res, raw, (size_t)n * sizeof(float))) g_mismatch++;
        goto done;
    }
    ref_norm(sum, sq, H, W, th, tw, raw, mean, norm, expect, NULL, NULL);
    memcpy(res, raw, (size_t)n * sizeof(float));
    rc = rb8n2_apply(res, n, wsum, rt, n, n, mean, norm);
    if (rc != RB8N_OK || memcmp(res, expect, (size_t)n * sizeof(float))) g_mismatch++;
    g_values += n;
done:
    free(img); free(tpl); free(sum); free(sq); free(wsum); free(res); free(raw); free(expect); free(rt); free(ws_ref); free(t_ref);
}

#define NEG(expr, code) do { g_neg++; if ((expr) != (code)) { g_neg_fail++; printf("NEGATIVE TEST FAILED line %d\n", __LINE__); } } while (0)

static void negative(void)
{
    enum { H = 9, W = 11, TH = 3, TW = 4 };
    long long n = rb8n2_positions(H, W, TH, TW), ni = (H + 1) * (W + 1);
    double *sum = calloc((size_t)ni, sizeof(double)), *sq = calloc((size_t)ni, sizeof(double));
    float *wsum = malloc((size_t)n * sizeof(float)), *res = malloc((size_t)n * sizeof(float)), *keep = malloc((size_t)n * sizeof(float));
    double *rt = malloc((size_t)n * sizeof(double));
    float *w_short = malloc((size_t)(n - 1) * sizeof(float)); double *r_short = malloc((size_t)(n - 1) * sizeof(double));
    double *sum_short = calloc((size_t)(ni - 1), sizeof(double));
    for (long long k = 0; k < n; k++) { wsum[k] = 7.0f; rt[k] = 3.0; res[k] = keep[k] = (float)k; }

    NEG(rb8n2_positions(0, W, 1, 1), 0); NEG(rb8n2_positions(H, W, H + 1, 1), 0); NEG(rb8n2_positions(H, W, 1, W + 1), 0);
    NEG(rb8n2_positions(H, W, 0, 1), 0); NEG(rb8n2_positions(H, W, 1, -3), 0); NEG(rb8n2_positions(RB8N_MAX_SIDE + 1, W, 1, 1), 0);
    NEG(rb8n2_positions(H, W, H, W), 1);

    NEG(rb8n2_prepare(NULL, sq, ni, H, W, TH, TW, wsum, rt, n), RB8N_E_NULL);
    NEG(rb8n2_prepare(sum, NULL, ni, H, W, TH, TW, wsum, rt, n), RB8N_E_NULL);
    NEG(rb8n2_prepare(sum, sq, ni, H, W, TH, TW, NULL, rt, n), RB8N_E_NULL);
    NEG(rb8n2_prepare(sum, sq, ni, H, W, TH, TW, wsum, NULL, n), RB8N_E_NULL);
    NEG(rb8n2_prepare(sum, sq, ni, 0, W, TH, TW, wsum, rt, n), RB8N_E_DIMS);
    NEG(rb8n2_prepare(sum, sq, ni, H, -1, TH, TW, wsum, rt, n), RB8N_E_DIMS);
    NEG(rb8n2_prepare(sum, sq, ni, H, W, 0, TW, wsum, rt, n), RB8N_E_DIMS);
    NEG(rb8n2_prepare(sum, sq, ni, H, W, H + 1, TW, wsum, rt, n), RB8N_E_DIMS);
    NEG(rb8n2_prepare(sum, sq, ni, H, W, TH, W + 1, wsum, rt, n), RB8N_E_DIMS);
    NEG(rb8n2_prepare(sum, sq, ni, 2147483647, 2147483647, TH, TW, wsum, rt, n), RB8N_E_DIMS);
    NEG(rb8n2_prepare(sum_short, sq, ni - 1, H, W, TH, TW, wsum, rt, n), RB8N_E_CAPACITY);       /* integral one short */
    NEG(rb8n2_prepare(sum, sq, ni, H, W, TH, TW, w_short, r_short, n - 1), RB8N_E_CAPACITY);      /* outputs one short */
    NEG(rb8n2_prepare(sum, sq, ni, H, W, TH, TW, wsum, rt, 0), RB8N_E_CAPACITY);
    NEG(rb8n2_prepare(sum, sq, ni, H, W, TH, TW, wsum, rt, -5), RB8N_E_CAPACITY);
    for (long long k = 0; k < n; k++) if (wsum[k] != 7.0f || rt[k] != 3.0) { g_neg_fail++; break; }   /* nothing was written */

    NEG(rb8n2_apply(NULL, n, wsum, rt, n, n, 1.0, 1.0), RB8N_E_NULL);
    NEG(rb8n2_apply(res, n, NULL, rt, n, n, 1.0, 1.0), RB8N_E_NULL);
    NEG(rb8n2_apply(res, n, wsum, NULL, n, n, 1.0, 1.0), RB8N_E_NULL);
    NEG(rb8n2_apply(res, n, wsum, rt, n, 0, 1.0, 1.0), RB8N_E_DIMS);
    NEG(rb8n2_apply(res, n, wsum, rt, n, -1, 1.0, 1.0), RB8N_E_DIMS);
    NEG(rb8n2_apply(res, n, wsum, rt, n, 9223372036854775807LL, 1.0, 1.0), RB8N_E_DIMS);
    NEG(rb8n2_apply(res, n - 1, wsum, rt, n, n, 1.0, 1.0), RB8N_E_CAPACITY);
    NEG(rb8n2_apply(res, n, w_short, r_short, n - 1, n, 1.0, 1.0), RB8N_E_CAPACITY);
    NEG(rb8n2_apply(res, n, wsum, rt, n, n, 1.0, 0.0), RB8N_E_VALUE);
    NEG(rb8n2_apply(res, n, wsum, rt, n, n, 1.0, -2.0), RB8N_E_VALUE);
    NEG(rb8n2_apply(res, n, wsum, rt, n, n, 1.0, NAN), RB8N_E_VALUE);
    NEG(rb8n2_apply(res, n, wsum, rt, n, n, 1.0, INFINITY), RB8N_E_VALUE);
    NEG(rb8n2_apply(res, n, wsum, rt, n, n, NAN, 1.0), RB8N_E_VALUE);
    NEG(rb8n2_apply(res, n, wsum, rt, n, n, -INFINITY, 1.0), RB8N_E_VALUE);
    if (memcmp(res, keep, (size_t)n * sizeof(float))) g_neg_fail++;                                 /* nothing was written */

    free(sum); free(sq); free(wsum); free(res); free(keep); free(rt); free(w_short); free(r_short); free(sum_short);
}

int main(int argc, char **argv)
{
    static const int sides[] = {1, 2, 3, 4, 5, 7, 8, 9, 16, 17, 31, 33, 64, 65};
    int ns = (int)(sizeof(sides) / sizeof(sides[0]));
    if (argc > 1 && !strcmp(argv[1], "oob")) {       /* a caller that LIES about a capacity: ASan must catch the read */
        long long n = 64;
        float *res = malloc((size_t)n * sizeof(float)), *wsum = malloc((size_t)(n - 2) * sizeof(float));
        double *rt = malloc((size_t)n * sizeof(double));
        for (long long k = 0; k < n; k++) { res[k] = 1.0f; rt[k] = 1.0; }
        for (long long k = 0; k < n - 2; k++) wsum[k] = 1.0f;
        printf("deliberate out-of-bounds read follows\n"); fflush(stdout);
        printf("rc=%d (NOT expected to be reached under AddressSanitizer)\n", rb8n2_apply(res, n, wsum, rt, n, n, 1.0, 1.0));
        return 0;
    }
    negative();
    for (int a = 0; a < ns; a++) for (int b = 0; b < ns; b++) {
        int H = sides[a], W = sides[b];
        int ths[] = {1, 2, 3, H / 2, H - 1, H}, tws[] = {1, 2, 3, W / 2, W - 1, W};
        for (int x = 0; x < 6; x++) for (int y = 0; y < 6; y++) {
            int th = ths[x], tw = tws[y];
            if (th < 1 || tw < 1 || th > H || tw > W) continue;
            for (int content = 0; content < 6; content++) one_case(H, W, th, tw, content);
        }
    }
    {   /* realistic and large sizes: the game frame, the catalog's largest reference, the exact-sum guard */
        static const int big[][4] = {{600, 800, 33, 33}, {600, 800, 49, 42}, {600, 800, 69, 156}, {600, 800, 1, 1}, {600, 800, 600, 1},
                                     {600, 800, 1, 800}, {600, 800, 255, 258}, {600, 800, 256, 257}, {600, 800, 257, 257}, {600, 800, 600, 800}, {601, 799, 34, 35}};
        for (int i = 0; i < (int)(sizeof(big) / sizeof(big[0])); i++)
            for (int content = 0; content < 6; content++) one_case(big[i][0], big[i][1], big[i][2], big[i][3], content);
    }
    printf("cases %lld, values compared %lld, mismatches %lld, flat-template refusals %lld\n", g_cases, g_values, g_mismatch, g_flat);
    printf("result branches: divide %lld, clamp to +-1 %lld, zero %lld\n", g_branch_div, g_branch_one, g_branch_zero);
    printf("negative tests %lld, failed %lld\n", g_neg, g_neg_fail);
    printf(g_mismatch == 0 && g_neg_fail == 0 ? "ALL OK\n" : "FAILED\n");
    return g_mismatch == 0 && g_neg_fail == 0 ? 0 : 1;
}
