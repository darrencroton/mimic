/**
 * @file    test_unit_sage_halo_concentration.c
 * @brief   Tests of shared/sage_halo_concentration.h (SAGE26's
 *          concentration_from_vmax_vvir, the ConcentrationOn 3 dispatch and the validator)
 *
 * Each expectation is derived independently of the helpers: a literal where the input makes the
 * result exact, or SAGE26's own loop written here (sage26_inline_inversion), never by calling a
 * helper under test.
 *
 * Test cases:
 *   - test_velocity_guards: Vvir +0, -0 and negative, and Vmax +0, -0 and negative, each on its
 *     own, return +0 with nothing formed
 *   - test_ratio_below_one: Vmax < Vvir returns +0 after forming ratio_sq
 *   - test_ratio_exactly_one: Vmax == Vvir returns SAGE26's inline result after exactly 60
 *     steps, the root of A c / mu(c) = 1 on the bracket's rising branch, about 2.1906: above the
 *     lower bound 2.1626 (where f is below 1, so c_lo leaves it) and the smallest result for
 *     finite velocities
 *   - test_continuous_near_lower_bound: two adjacent ratios near f(2.5546875), about 1.00503,
 *     each give SAGE26's inline result and concentrations within 1e-9 of each other, both
 *     between the ratio-1 result and 2.6
 *   - test_tie_at_visited_midpoint: a ratio_sq equal, at run time, to f at a midpoint the
 *     bisection visits (step 3 or later): the strict f_mid < ratio_sq moves c_hi (the final c_hi
 *     is at most the midpoint, where <= ends with c_lo at least it), and the helper equals
 *     SAGE26's inline loop
 *   - test_typical_and_saturated_ratios: a table of Vmax / Vvir ratios, each equal to SAGE26's
 *     inline loop bit for bit: 1.5 (typical), 10 (saturates at exactly 200, c_hi at its bound)
 *     and a NaN Vmax (it passes the guards, so ratio_sq is NaN, c_hi falls at every step and the
 *     result is the double just above the lower bound 2.1626)
 *   - test_mode3_pair_is_current: the pair is the galaxy's current float Vmax and Vvir, each
 *     widened exactly
 *   - test_get_halo_concentration: mode 0 returns 0 forming nothing; mode 3 inverts the current
 *     pair (SAGE26's inline result); an unsupported mode (1, 2, -1 or 4) returns NaN
 *   - test_validator: 0 and 3 accepted; 1, 2, -1 and 4 refused naming ConcentrationOn
 */

#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "../../../../tests/framework/test_framework.h"

#include "include/globals.h"
#include "include/types.h"
#include "util/error.h"

#include "modules/_tests/sage_test_fixtures.h"
#include "shared/sage_halo_concentration.h"

// ============================================================================
// SAGE26'S LOOP, WRITTEN INLINE
// ============================================================================

#if defined(__GNUC__) || defined(__clang__)
#define CONCENTRATION_TEST_NOINLINE __attribute__((noinline))
#else
#define CONCENTRATION_TEST_NOINLINE
#endif

/** The bracket and step count of the inline loop */
struct inline_result {
  double c_lo;
  double c_hi;
  int steps;
  int first_tie_step; /* the first step whose f_mid equals ratio_sq, -1 for none */
};

/**
 * @brief SAGE26's concentration_from_vmax_vvir, statement by statement
 *
 * Compared with the helper bit for bit, so it must run with the runtime libm: never inlined, and
 * its inputs pass through volatile locals, so log is evaluated at run time.
 */
static CONCENTRATION_TEST_NOINLINE double
sage26_inline_inversion(const double vmax_in, const double vvir_in, struct inline_result *r) {
  volatile double vmax_runtime = vmax_in;
  volatile double vvir_runtime = vvir_in;
  const double Vmax = vmax_runtime;
  const double Vvir = vvir_runtime;
  r->c_lo = NAN;
  r->c_hi = NAN;
  r->steps = 0;
  r->first_tie_step = -1;

  if (Vvir <= 0.0 || Vmax <= 0.0)
    return 0.0;
  const double ratio_sq = (Vmax / Vvir) * (Vmax / Vvir);
  const double A = 0.21621;
  const double NFW_C_MIN = 2.1626;
  double c_lo = NFW_C_MIN, c_hi = 200.0;
  if (ratio_sq < 1.0)
    return 0.0;
  for (int iter = 0; iter < 60; iter++) {
    const double c_mid = 0.5 * (c_lo + c_hi);
    const double mu = log(1.0 + c_mid) - c_mid / (1.0 + c_mid);
    const double f_mid = A * c_mid / mu;
    if (f_mid == ratio_sq && r->first_tie_step < 0) {
      r->first_tie_step = iter;
    }
    if (f_mid < ratio_sq) {
      c_lo = c_mid;
    } else {
      c_hi = c_mid;
    }
    r->steps++;
  }
  r->c_lo = c_lo;
  r->c_hi = c_hi;
  return 0.5 * (c_lo + c_hi);
}

/** @brief The helper under test, its inputs passed through volatile locals as above */
static double helper(const double vmax_in, const double vvir_in,
                     struct MimicSageConcentrationLocals *locals) {
  volatile double vmax_runtime = vmax_in;
  volatile double vvir_runtime = vvir_in;
  return mimic_sage_concentration_from_vmax_vvir(vmax_runtime, vvir_runtime, locals);
}

/**
 * @brief Compare the helper with the inline loop bit for bit: return, final bracket, 60 steps
 * @return 0 when everything agrees; otherwise the number of disagreements (each printed)
 */
static int differs_from_inline(const double vmax, const double vvir, const char *what) {
  struct inline_result r;
  struct MimicSageConcentrationLocals l;
  const double expected = sage26_inline_inversion(vmax, vvir, &r);
  const double got = helper(vmax, vvir, &l);
  printf("\n  %s: Vmax %.17g Vvir %.17g -> %.17g (inline %.17g), bracket [%a, %a] (inline [%a, "
         "%a]), steps %d (inline %d), first tie step %d",
         what, vmax, vvir, got, expected, l.c_lo, l.c_hi, r.c_lo, r.c_hi, l.iterations, r.steps,
         r.first_tie_step);
  int problems = 0;
  problems += double_bits(got) != double_bits(expected);
  problems += l.iterations != 60 || r.steps != 60;
  problems += l.bracket_absent != 0;
  problems +=
      double_bits(l.c_lo) != double_bits(r.c_lo) || double_bits(l.c_hi) != double_bits(r.c_hi);
  return problems;
}

#define INLINE_MESSAGE                                                                             \
  "the helper must equal SAGE26's inline loop: return, final bracket and exactly 60 steps"

// ============================================================================
// THE INVERSION
// ============================================================================

/**
 * @test    test_velocity_guards
 * @brief   Each side of Vvir <= 0.0 || Vmax <= 0.0 on its own returns +0, forming nothing
 */
int test_velocity_guards(void) {
  const double pairs[6][2] = {{300.0, 0.0}, {300.0, -0.0}, {300.0, -150.0},
                              {0.0, 200.0}, {-0.0, 200.0}, {-300.0, 200.0}};
  for (int k = 0; k < 6; k++) {
    struct MimicSageConcentrationLocals l;
    const double c = helper(pairs[k][0], pairs[k][1], &l);
    printf("\n  Vmax %g Vvir %g -> %a (guard %d)", pairs[k][0], pairs[k][1], c, l.guard_returned);
    TEST_ASSERT(double_bits(c) == double_bits(0.0), "a non-positive velocity must return +0");
    TEST_ASSERT(l.guard_returned == 1 && l.below_one == -1, "the velocity guard must return");
    TEST_ASSERT(l.ratio_sq_absent == 1 && l.bracket_absent == 1 && l.iterations == 0,
                "nothing must be formed after the guard");
  }
  return TEST_PASS;
}

/**
 * @test    test_ratio_below_one
 * @brief   Vmax < Vvir (180 / 200): ratio_sq (0.9 * 0.9) is formed, is below 1, and returns +0
 */
int test_ratio_below_one(void) {
  struct MimicSageConcentrationLocals l;
  const double c = helper(180.0, 200.0, &l);
  printf("\n  Vmax 180 Vvir 200: %a, ratio_sq %.17g, below_one %d", c, l.ratio_sq, l.below_one);
  TEST_ASSERT(double_bits(c) == double_bits(0.0), "a ratio below 1 must return +0");
  TEST_ASSERT(l.guard_returned == 0 && l.below_one == 1, "the ratio test must return");
  TEST_ASSERT(l.ratio_sq_absent == 0 && l.ratio_sq == (0.9 * 0.9),
              "ratio_sq must be (180 / 200) squared");
  TEST_ASSERT(l.bracket_absent == 1 && l.iterations == 0, "the bisection must not run");
  return TEST_PASS;
}

/**
 * @test    test_ratio_exactly_one
 * @brief   Vmax == Vvir: f at the lower bound 2.1626 is below 1 (about 0.99997), so c_lo leaves
 *          the bound and the bisection converges in exactly 60 steps on the root of
 *          A c / mu(c) = 1, about 2.1906, SAGE26's inline result bit for bit: the smallest
 *          concentration finite velocities produce
 */
int test_ratio_exactly_one(void) {
  const double vv[2] = {200.0, 1.0};
  const double c_min = 2.1626;
  const double f_at_c_min = 0.21621 * c_min / (log(1.0 + c_min) - c_min / (1.0 + c_min));
  TEST_ASSERT(f_at_c_min < 1.0, "f at the lower bound must be below 1, so a ratio of 1 has a root");
  for (int k = 0; k < 2; k++) {
    struct MimicSageConcentrationLocals l;
    const double c = helper(vv[k], vv[k], &l);
    printf("\n  Vmax = Vvir = %g: %.17g, ratio_sq %a, bracket [%a, %a], steps %d", vv[k], c,
           l.ratio_sq, l.c_lo, l.c_hi, l.iterations);
    TEST_ASSERT(l.ratio_sq == 1.0 && l.below_one == 0, "ratio_sq must be exactly 1");
    TEST_ASSERT(MIMIC_SAGE_CONCENTRATION_C_LO == c_min, "the lower bound must be 2.1626");
    TEST_ASSERT(c > 2.19 && c < 2.191, "Vmax == Vvir must return about 2.1906");
    TEST_ASSERT(l.c_lo > c_min, "c_lo must leave its bound");
    const double f_c = 0.21621 * c / (log(1.0 + c) - c / (1.0 + c));
    TEST_ASSERT(fabs(f_c - 1.0) < 1e-12, "the result must be the root of A c / mu(c) = 1");
    TEST_ASSERT(l.iterations == 60, "the bisection must take exactly 60 steps");
    TEST_ASSERT(differs_from_inline(vv[k], vv[k], "ratio 1") == 0, INLINE_MESSAGE);
  }
  return TEST_PASS;
}

/**
 * @test    test_continuous_near_lower_bound
 * @brief   Two adjacent ratios near f(2.5546875), about 1.00503, with Vvir 1: each gives SAGE26's
 *          inline result, and the two concentrations lie within 1e-9 of each other and between the
 *          ratio-1 result and 2.6, as the bracket holds only the rising branch of the relation
 */
int test_continuous_near_lower_bound(void) {
  const double q_low = 1.0025106939461708;
  const double q_high = nextafter(q_low, 2.0);
  struct MimicSageConcentrationLocals l;
  const double at_one = helper(1.0, 1.0, &l);
  const double low = helper(q_low, 1.0, &l);
  printf("\n  Vmax %.17g: %.17g (ratio_sq %.17g)", q_low, low, l.ratio_sq);
  const double high = helper(q_high, 1.0, &l);
  printf("\n  Vmax %.17g: %.17g (ratio_sq %.17g)", q_high, high, l.ratio_sq);
  TEST_ASSERT(low > at_one && low < 2.6 && high > at_one && high < 2.6,
              "both ratios must give a concentration between the ratio-1 result and 2.6");
  TEST_ASSERT(fabs(high - low) < 1e-9, "adjacent ratios must give adjacent concentrations");
  TEST_ASSERT(differs_from_inline(q_low, 1.0, "the lower ratio") == 0, INLINE_MESSAGE);
  TEST_ASSERT(differs_from_inline(q_high, 1.0, "the higher ratio") == 0, INLINE_MESSAGE);
  return TEST_PASS;
}

/**
 * @brief SAGE26's loop with <= in place of its strict f_mid < ratio_sq: where a tie moves c_lo, for
 *        test_tie_at_visited_midpoint; reports the final bracket
 */
static CONCENTRATION_TEST_NOINLINE void inline_inversion_tie_moves_c_lo(const double vmax_in,
                                                                        const double vvir_in,
                                                                        double *c_lo_out,
                                                                        double *c_hi_out) {
  volatile double vmax_runtime = vmax_in;
  volatile double vvir_runtime = vvir_in;
  const double ratio_sq = (vmax_runtime / vvir_runtime) * (vmax_runtime / vvir_runtime);
  const double A = 0.21621;
  double c_lo = 2.1626, c_hi = 200.0;
  for (int iter = 0; iter < 60; iter++) {
    const double c_mid = 0.5 * (c_lo + c_hi);
    const double f_mid = A * c_mid / (log(1.0 + c_mid) - c_mid / (1.0 + c_mid));
    if (f_mid <= ratio_sq) {
      c_lo = c_mid;
    } else {
      c_hi = c_mid;
    }
  }
  *c_lo_out = c_lo;
  *c_hi_out = c_hi;
}

/** @brief SAGE26's f(c) = A c / mu(c) at c, evaluated at run time with the runtime libm */
static CONCENTRATION_TEST_NOINLINE double runtime_f(const double c_in) {
  volatile double c_runtime = c_in;
  const double c = c_runtime;
  return 0.21621 * c / (log(1.0 + c) - c / (1.0 + c));
}

/**
 * @test    test_tie_at_visited_midpoint
 * @brief   ratio_sq equal to f at a midpoint the bisection visits: the strict f_mid < ratio_sq
 *          moves c_hi, and the helper equals SAGE26's inline loop bit for bit
 *
 * The tie is constructed at run time, so it holds on any libm. The bisection whose c_hi moves at
 * every step visits the midpoints m_k = 0.5 * (2.1626 + c_hi) with c_hi halving towards 2.1626;
 * from step 3 on, the first m_k whose f(m_k), formed with the runtime log, is the exact square of
 * a double Vmax (Vvir 1) gives ratio_sq == f(m_k). The inline loop must report its first tie at
 * step k; the helper must equal the inline loop (return, final bracket, 60 steps); and the
 * helper's final c_hi must be at most m_k (the tie moved c_hi to m_k and nothing later moved it
 * above), where the same loop with <= (the tie moving c_lo) ends with c_lo at least m_k. The final
 * bracket is asserted, not the returned midpoint: once c_hi sits at m_k, c_lo climbs to within an
 * ulp of it and their midpoint can round to m_k itself.
 */
int test_tie_at_visited_midpoint(void) {
  double c_hi = MIMIC_SAGE_CONCENTRATION_C_HI;
  int tie_step = -1;
  double tie_mid = NAN, tie_vmax = NAN;
  for (int k = 0; k < 40 && tie_step < 0; k++) {
    const double c_mid = 0.5 * (MIMIC_SAGE_CONCENTRATION_C_LO + c_hi);
    if (k >= 3) {
      const double f = runtime_f(c_mid);
      double v = sqrt(f);
      for (int n = 0; n < 64; n++) {
        v = nextafter(v, 0.0);
      }
      for (int n = 0; n < 129; n++, v = nextafter(v, INFINITY)) {
        if (v * v == f) {
          tie_step = k;
          tie_mid = c_mid;
          tie_vmax = v;
          break;
        }
      }
    }
    c_hi = c_mid;
  }
  printf("\n  tie at step %d: midpoint %.17g, Vmax %.17g", tie_step, tie_mid, tie_vmax);
  TEST_ASSERT(tie_step >= 3, "a visited midpoint whose f is the square of a double must exist");

  struct inline_result r;
  (void)sage26_inline_inversion(tie_vmax, 1.0, &r);
  TEST_ASSERT(r.first_tie_step == tie_step, "the inline loop must tie f at that step's midpoint");
  TEST_ASSERT(differs_from_inline(tie_vmax, 1.0, "tie at a visited midpoint") == 0, INLINE_MESSAGE);
  struct MimicSageConcentrationLocals l;
  (void)helper(tie_vmax, 1.0, &l);
  double le_c_lo, le_c_hi;
  inline_inversion_tie_moves_c_lo(tie_vmax, 1.0, &le_c_lo, &le_c_hi);
  printf("\n  strict bracket [%.17g, %.17g], <= bracket [%.17g, %.17g]", l.c_lo, l.c_hi, le_c_lo,
         le_c_hi);
  TEST_ASSERT(l.bracket_absent == 0 && l.c_hi <= tie_mid,
              "the strict comparison must move c_hi at the tie: the final c_hi is at most the "
              "midpoint");
  TEST_ASSERT(le_c_lo >= tie_mid, "with <= the tie moves c_lo: its final c_lo is the midpoint or "
                                  "more, so the case separates the two comparisons");
  return TEST_PASS;
}

/**
 * @test    test_typical_and_saturated_ratios
 * @brief   Each ratio equals SAGE26's inline loop bit for bit; the rows with a literal result
 *          also pin it
 *
 * Vmax / Vvir 1.5 is the typical path. Vmax / Vvir 10 (ratio_sq 100, far beyond f(200) ~ 10.04)
 * has no upper rejection: c_lo rises every step, c_hi stays at its bound 200 and the return is
 * exactly 200. A NaN Vmax passes both velocity guards (every comparison with NaN is false), so
 * ratio_sq is NaN, f_mid < ratio_sq never holds and c_hi falls onto c_lo = 2.1626: the result is
 * the double just above 2.1626. Neither literal depends on how log rounds: every f_mid on [2.1626,
 * 200] lies far below 100, and no comparison with NaN holds, so both follow from the bracket's
 * arithmetic alone; the typical row is compared with the inline loop only.
 */
int test_typical_and_saturated_ratios(void) {
  static const struct {
    const char *name;
    double vmax;
    double vvir;
    double ratio_sq;     /* the literal ratio_sq (NaN for a NaN ratio) */
    double exact_return; /* the literal result, or 0 when only the inline loop gives it */
  } rows[] = {
      {"typical ratio 1.5", 300.0, 200.0, 2.25, 0.0},
      {"ratio 10 saturates at 200", 2000.0, 200.0, 100.0, 200.0},
      {"a NaN Vmax passes the guards and returns just above 2.1626", NAN, 200.0, NAN,
       2.1626000000000003},
  };
  for (size_t i = 0; i < sizeof(rows) / sizeof(rows[0]); i++) {
    struct MimicSageConcentrationLocals l;
    const double c = helper(rows[i].vmax, rows[i].vvir, &l);
    printf("\n  %s: %.17g, bracket [%a, %a]", rows[i].name, c, l.c_lo, l.c_hi);
    TEST_ASSERT(isnan(rows[i].ratio_sq) ? isnan(l.ratio_sq) : l.ratio_sq == rows[i].ratio_sq,
                rows[i].name);
    if (rows[i].exact_return != 0.0) {
      TEST_ASSERT(c == rows[i].exact_return, rows[i].name);
    }
    if (rows[i].exact_return == MIMIC_SAGE_CONCENTRATION_C_HI) {
      TEST_ASSERT(l.c_hi == MIMIC_SAGE_CONCENTRATION_C_HI, "a saturated c_hi stays at its bound");
    }
    TEST_ASSERT(differs_from_inline(rows[i].vmax, rows[i].vvir, rows[i].name) == 0, INLINE_MESSAGE);
  }
  return TEST_PASS;
}

// ============================================================================
// THE DISPATCH AND THE VALIDATOR
// ============================================================================

/**
 * @test    test_mode3_pair_is_current
 * @brief   The mode-3 pair is the galaxy's current float Vmax and Vvir, each widened exactly
 */
int test_mode3_pair_is_current(void) {
  const float vmax = 220.3f, vvir = 180.7f;
  const struct MimicSageConcentrationPair p = mimic_sage_concentration_mode3_pair(vmax, vvir);
  printf("\n  pair %.9g / %.9g", p.vmax, p.vvir);
  TEST_ASSERT(p.vmax == (double)vmax && p.vvir == (double)vvir,
              "the pair must be the current float pair, widened");
  return TEST_PASS;
}

/**
 * @test    test_get_halo_concentration
 * @brief   Mode 0 returns 0 forming nothing; mode 3 inverts the current pair; an unsupported mode
 *          returns NaN
 */
int test_get_halo_concentration(void) {
  struct MimicSageHaloConcentrationLocals l;
  /* ratio 1.5 */
  const float vmax = 300.0f, vvir = 200.0f;
  struct inline_result r;
  const double current = sage26_inline_inversion((double)vmax, (double)vvir, &r);

  double c = mimic_sage_get_halo_concentration(0, vmax, vvir, &l);
  printf("\n  mode 0: %a, pair absent %d", c, l.pair_absent);
  TEST_ASSERT(double_bits(c) == double_bits(0.0) && l.pair_absent == 1,
              "mode 0 must return 0 with no pair formed");
  TEST_ASSERT(l.inversion.ratio_sq_absent == 1 && l.inversion.bracket_absent == 1,
              "mode 0 must form nothing");

  c = mimic_sage_get_halo_concentration(3, vmax, vvir, &l);
  printf("\n  mode 3: %.17g (inline %.17g)", c, current);
  TEST_ASSERT(double_bits(c) == double_bits(current) && l.pair_absent == 0 &&
                  l.pair.vmax == (double)vmax && l.pair.vvir == (double)vvir,
              "mode 3 must invert the current pair");

  const int unsupported[4] = {1, 2, -1, 4};
  for (int k = 0; k < 4; k++) {
    c = mimic_sage_get_halo_concentration(unsupported[k], vmax, vvir, &l);
    TEST_ASSERT(isnan(c), "an unsupported mode must return NaN");
  }
  return TEST_PASS;
}

/**
 * @test    test_validator
 * @brief   ConcentrationOn 0 and 3 accepted; 1, 2, -1 and 4 refused with an error naming it
 */
int test_validator(void) {
  TEST_ASSERT(mimic_sage_validate_concentration_on("test", 0) == 0, "0 must be accepted");
  TEST_ASSERT(mimic_sage_validate_concentration_on("test", 3) == 0, "3 must be accepted");
  const int refused[4] = {1, 2, -1, 4};
  for (int k = 0; k < 4; k++) {
    FILE *capture = tmpfile();
    FILE *old_out = capture != NULL ? set_log_output(capture) : NULL;
    const int status = mimic_sage_validate_concentration_on("test", refused[k]);
    const char *log = "";
    if (capture != NULL) {
      set_log_output(old_out);
      log = read_captured_log(capture);
      fclose(capture);
    }
    printf("\n  ConcentrationOn %d: %d", refused[k], status);
    TEST_ASSERT(status != 0, "an unsupported ConcentrationOn must be refused");
    TEST_ASSERT(strstr(log, "ConcentrationOn") != NULL, "the error must name ConcentrationOn");
  }
  return TEST_PASS;
}

// ============================================================================
// MAIN TEST RUNNER
// ============================================================================

int main(void) {
  printf("%s", BLUE);
  printf("============================================================\n");
  printf("Test Suite: shared/sage_halo_concentration.h\n");
  printf("============================================================\n");
  printf("%s", NC);

  initialize_error_handling(LOG_LEVEL_WARNING, NULL);

  printf("\n%s--- The Inversion ---%s\n", BLUE, NC);
  TEST_RUN(test_velocity_guards);
  TEST_RUN(test_ratio_below_one);
  TEST_RUN(test_ratio_exactly_one);
  TEST_RUN(test_continuous_near_lower_bound);
  TEST_RUN(test_tie_at_visited_midpoint);
  TEST_RUN(test_typical_and_saturated_ratios);

  printf("\n%s--- The Dispatch and the Validator ---%s\n", BLUE, NC);
  TEST_RUN(test_mode3_pair_is_current);
  TEST_RUN(test_get_halo_concentration);
  TEST_RUN(test_validator);

  TEST_SUMMARY();
  return TEST_RESULT();
}
