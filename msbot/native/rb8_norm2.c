/* R-B8 native normalisation, robustness version (2026-12-02) - OFFLINE, standalone, not part of the product.
 *
 * Same arithmetic, in the same order, as the accepted prototype (rb8_native/rb8_norm.c) and as OpenCV's
 * common_matchTemplate for TM_CCOEFF_NORMED on one-channel 8-bit images. What is new is the BOUNDARY:
 *   - every entry point validates its arguments and returns a status; on any error NOTHING is read or written;
 *   - the caller states the capacity of every buffer, sizes are computed here in 64 bits, and a call that would
 *     touch one element outside a stated capacity is refused;
 *   - no global or static state: every function is a pure function of its arguments (re-entrant, thread-safe as long
 *     as two threads do not pass the same OUTPUT buffer).
 * Baseline x86-64 only (SSE2); unaligned loads and stores only, so no alignment is required of any buffer.
 *   build:  cl /nologo /O2 /W4 /LD rb8_norm2.c /Fe:rb8_norm2.dll
 */
#include <emmintrin.h>
#include <float.h>
#include <math.h>
#include <stddef.h>

#ifdef RB8N_STATIC
#define EXPORT
#else
#define EXPORT __declspec(dllexport)
#endif

#define RB8N_OK 0
#define RB8N_E_NULL 1          /* a required pointer is NULL */
#define RB8N_E_DIMS 2          /* image / template dimensions are not positive or the template does not fit */
#define RB8N_E_CAPACITY 3      /* a buffer is smaller than the call needs */
#define RB8N_E_VALUE 4         /* a scalar is not usable (NaN, infinite, not positive where required) */
#define RB8N_E_EXACT 5         /* template too large for the exact float window sum (>= 2^24) */

#define RB8N_MAX_SIDE 32768    /* far above any game frame; keeps every product below 2^31 * 2^31 */
#define RB8N_EXACT_SUM 16777216LL

static int finite_d(double v) { return v == v && v - v == 0.0; }

/* Number of score positions for an image and a template, or 0 when the pair is not valid. */
EXPORT long long rb8n2_positions(int img_rows, int img_cols, int th, int tw)
{
    if (img_rows < 1 || img_cols < 1 || th < 1 || tw < 1) return 0;
    if (img_rows > RB8N_MAX_SIDE || img_cols > RB8N_MAX_SIDE || th > img_rows || tw > img_cols) return 0;
    return (long long)(img_rows - th + 1) * (long long)(img_cols - tw + 1);
}

/* sum, sq: the image's integral images, (img_rows + 1) x (img_cols + 1) doubles each; integral_capacity = number of
 * doubles each of them holds. wsum / rt receive one value per score position; out_capacity = number of elements each
 * of them holds. */
EXPORT int rb8n2_prepare(const double *sum, const double *sq, long long integral_capacity, int img_rows, int img_cols,
                         int th, int tw, float *wsum, double *rt, long long out_capacity)
{
    long long n, need;
    ptrdiff_t rows, cols, step, i;
    double invArea;
    __m128d vinv, zero, half, veps;
    const double keps = 10 * FLT_EPSILON;                 /* float product, as in OpenCV, then used as a double */

    if (!sum || !sq || !wsum || !rt) return RB8N_E_NULL;
    n = rb8n2_positions(img_rows, img_cols, th, tw);
    if (n <= 0) return RB8N_E_DIMS;
    need = ((long long)img_rows + 1) * ((long long)img_cols + 1);
    if (integral_capacity < need || out_capacity < n) return RB8N_E_CAPACITY;
    if ((long long)th * (long long)tw * 255LL >= RB8N_EXACT_SUM) return RB8N_E_EXACT;

    rows = (ptrdiff_t)img_rows - th + 1; cols = (ptrdiff_t)img_cols - tw + 1; step = (ptrdiff_t)img_cols + 1;
    invArea = 1. / ((double)th * tw);
    vinv = _mm_set1_pd(invArea); zero = _mm_setzero_pd(); half = _mm_set1_pd(0.5); veps = _mm_set1_pd(keps);
    for (i = 0; i < rows; i++) {
        const double *p0 = sum + i * step, *p1 = p0 + tw, *p2 = p0 + (ptrdiff_t)th * step, *p3 = p2 + tw;
        const double *q0 = sq + i * step, *q1 = q0 + tw, *q2 = q0 + (ptrdiff_t)th * step, *q3 = q2 + tw;
        float *w = wsum + i * cols;
        double *r = rt + i * cols;
        ptrdiff_t j = 0;
        for (; j + 2 <= cols; j += 2) {
            __m128d t = _mm_add_pd(_mm_sub_pd(_mm_sub_pd(_mm_loadu_pd(p0 + j), _mm_loadu_pd(p1 + j)), _mm_loadu_pd(p2 + j)),
                                   _mm_loadu_pd(p3 + j));
            __m128d mean2 = _mm_mul_pd(_mm_mul_pd(t, t), vinv);
            __m128d sum2 = _mm_add_pd(_mm_sub_pd(_mm_sub_pd(_mm_loadu_pd(q0 + j), _mm_loadu_pd(q1 + j)), _mm_loadu_pd(q2 + j)),
                                      _mm_loadu_pd(q3 + j));
            __m128d diff2 = _mm_max_pd(_mm_sub_pd(sum2, mean2), zero);          /* MAX(wndSum2 - wndMean2, 0) */
            __m128d lim = _mm_min_pd(_mm_mul_pd(veps, sum2), half);             /* std::min(0.5, 10*FLT_EPSILON*wndSum2) */
            __m128d res = _mm_andnot_pd(_mm_cmple_pd(diff2, lim), _mm_sqrt_pd(diff2));
            _mm_storeu_pd(r + j, res);
            _mm_store_sd((double *)(w + j), _mm_castps_pd(_mm_cvtpd_ps(t)));    /* exactly two floats */
        }
        for (; j < cols; j++) {
            double t = p0[j] - p1[j] - p2[j] + p3[j];
            double mean2 = t * t * invArea;
            double sum2 = q0[j] - q1[j] - q2[j] + q3[j];
            double diff2 = sum2 - mean2, lim = keps * sum2;
            diff2 = diff2 > 0 ? diff2 : 0;
            lim = lim < 0.5 ? lim : 0.5;
            w[j] = (float)t;
            r[j] = diff2 <= lim ? 0.0 : _mm_cvtsd_f64(_mm_sqrt_sd(zero, _mm_set_sd(diff2)));
        }
    }
    return RB8N_OK;
}

/* res: n raw correlation values, replaced in place by the normalised scores. res_capacity / stat_capacity = number
 * of elements res and each of wsum, rt hold.
 * OpenCV: num = corr - windowSum * templMean;  t = sqrt(diff2) * templNorm;
 *         |num| < t -> num / t;  else |num| < t * 1.125 -> +-1;  else 0. */
EXPORT int rb8n2_apply(float *res, long long res_capacity, const float *wsum, const double *rt, long long stat_capacity,
                       long long n, double templMean, double templNorm)
{
    __m128d vmean, vnorm, v1125, sign, one, mone, zero;
    ptrdiff_t k = 0, cnt;

    if (!res || !wsum || !rt) return RB8N_E_NULL;
    if (n < 1 || n > (long long)RB8N_MAX_SIDE * RB8N_MAX_SIDE) return RB8N_E_DIMS;
    if (res_capacity < n || stat_capacity < n) return RB8N_E_CAPACITY;
    if (!finite_d(templMean) || !finite_d(templNorm) || !(templNorm > 0.0)) return RB8N_E_VALUE;

    cnt = (ptrdiff_t)n;
    vmean = _mm_set1_pd(templMean); vnorm = _mm_set1_pd(templNorm); v1125 = _mm_set1_pd(1.125);
    sign = _mm_set1_pd(-0.0); one = _mm_set1_pd(1.0); mone = _mm_set1_pd(-1.0); zero = _mm_setzero_pd();
    for (; k + 2 <= cnt; k += 2) {
        __m128d raw = _mm_cvtps_pd(_mm_castpd_ps(_mm_load_sd((const double *)(res + k))));     /* exactly two floats */
        __m128d ws = _mm_cvtps_pd(_mm_castpd_ps(_mm_load_sd((const double *)(wsum + k))));
        __m128d num = _mm_sub_pd(raw, _mm_mul_pd(ws, vmean));
        __m128d t = _mm_mul_pd(_mm_loadu_pd(rt + k), vnorm);
        __m128d a = _mm_andnot_pd(sign, num);
        __m128d m1 = _mm_cmplt_pd(a, t);
        __m128d m2 = _mm_cmplt_pd(a, _mm_mul_pd(t, v1125));
        __m128d q = _mm_div_pd(num, t);
        __m128d pos = _mm_cmpgt_pd(num, zero);
        __m128d pm1 = _mm_or_pd(_mm_and_pd(pos, one), _mm_andnot_pd(pos, mone));
        __m128d out = _mm_or_pd(_mm_and_pd(m1, q), _mm_andnot_pd(m1, _mm_and_pd(m2, pm1)));
        _mm_store_sd((double *)(res + k), _mm_castps_pd(_mm_cvtpd_ps(out)));
    }
    for (; k < cnt; k++) {
        double num = (double)res[k] - (double)wsum[k] * templMean;
        double t = rt[k] * templNorm;
        double a = num < 0 ? -num : num;
        if (a < t) num /= t;
        else if (a < t * 1.125) num = num > 0 ? 1 : -1;
        else num = 0;
        res[k] = (float)num;
    }
    return RB8N_OK;
}

EXPORT int rb8n2_version(void) { return 2; }
