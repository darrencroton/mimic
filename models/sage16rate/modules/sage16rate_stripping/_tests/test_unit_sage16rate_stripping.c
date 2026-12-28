/**
 * @file    test_unit_sage16rate_stripping.c
 * @brief   Unit tests for the stripping rate law
 *
 * The law is called directly and its coefficient is compared with a value worked out by hand from
 * the law: D / (Hot + D * dT) with D = max(0, E) / dT and E the satellite's six reservoirs less
 * f_b * Mvir. GlobalBaryonFraction is 0.17.
 *
 * Test cases:
 *   - test_law_values: an excess, no excess, an unset HaloBaryonFraction, an empty hot reservoir,
 *     and the rows the law leaves alone
 *   - test_every_reservoir_counts: each of the six reservoirs enters the excess
 *   - test_coefficients_are_finite: every kind of degenerate row gives a finite coefficient of at
 *     least 0
 */

#include "../../../../tests/framework/test_framework.h"
#include "core/module_interface.h"
#include "core/module_registry.h"
#include "include/globals.h"
#include "include/types.h"
#include "module_system/generated/rate_contracts.h"
#include "util/error.h"
#include "util/memory.h"

#include <math.h>
#include <stdio.h>
#include <string.h>

/* Shared SAGE16RATE test fixture boilerplate (counters, config reset, parameters) */
#include "modules/_tests/sage_test_fixtures.h"

extern int sage16rate_stripping_init(void);
extern int sage16rate_stripping_rates(const struct RateContext *ctx, const struct Halo *halo,
                                      double *coefficients);

#define STRIPPING SAGE16RATE_STRIPPING_TRANSFER_STRIPPING

static int init_law(void) {
  reset_config();
  set_test_model_parameters(); /* GlobalBaryonFraction 0.17 */
  return sage16rate_stripping_init();
}

/** The coefficient of one row, or NaN when the law fails */
static double stripping_rate(int type, double dt, double mvir, const struct GalaxyData *galaxy) {
  const struct RateContext ctx = {0};
  struct GalaxyData copy = *galaxy;
  const struct Halo halo = {.Type = type, .dT = dt, .Mvir = mvir, .galaxy = &copy};
  double c[SAGE16RATE_STRIPPING_NUM_TRANSFERS] = {0.0};
  return sage16rate_stripping_rates(&ctx, &halo, c) == 0 ? c[STRIPPING] : NAN;
}

int test_law_values(void) {
  /* Beside its hot gas every satellite holds 2 cold, 1 ejected, 5 in stars, 0.25 in the black hole
   * and 0.75 in ICS: 9 in all */
  static const struct {
    const char *name;
    int type;
    double dt, mvir, baryon_fraction, hot;
    double expected;
  } rows[] = {
      {"E = 13 - 0.1 * 100 = 3: 6 / (4 + 3)", 1, 0.5, 100.0, 0.1, 4.0, 6.0 / 7.0},
      {"E above the hot gas, 13 - 0.1 * 50 = 8: 16 / (4 + 8)", 1, 0.5, 50.0, 0.1, 4.0, 4.0 / 3.0},
      {"E = 13 - 0.1 * 200 below 0", 1, 0.5, 200.0, 0.1, 4.0, 0.0},
      {"unset fraction, E = 13 - 0.17 * 50 = 4.5: 9 / (4 + 4.5)", 1, 0.5, 50.0, -1.0, 4.0,
       18.0 / 17.0},
      {"unset fraction, E = 13 - 0.17 * 100 below 0", 1, 0.5, 100.0, -1.0, 4.0, 0.0},
      {"a fraction of 0 counts as unset", 1, 0.5, 50.0, 0.0, 4.0, 18.0 / 17.0},
      {"no hot gas left, E = 9 - 0.1 * 20: 1 / dT", 1, 0.5, 20.0, 0.1, 0.0, 2.0},
      {"no halo mass, E = 13: 26 / (4 + 13)", 1, 0.5, 0.0, 0.1, 4.0, 26.0 / 17.0},
      {"a central is not stripped", 0, 0.5, 100.0, 0.1, 4.0, 0.0},
      {"an orphan is not stripped", 2, 0.5, 0.0, 0.1, 4.0, 0.0},
      {"no interval", 1, -1.0, 100.0, 0.1, 4.0, 0.0},
  };
  TEST_ASSERT(init_law() == 0, "init should succeed");

  for (size_t i = 0; i < sizeof(rows) / sizeof(rows[0]); i++) {
    struct GalaxyData galaxy = {0};
    galaxy.HaloBaryonFraction = rows[i].baryon_fraction;
    galaxy.HotGas = rows[i].hot;
    galaxy.ColdGas = 2.0;
    galaxy.EjectedGas = 1.0;
    galaxy.StellarMass = 5.0;
    galaxy.BlackHoleMass = 0.25;
    galaxy.ICS = 0.75;
    const double rate = stripping_rate(rows[i].type, rows[i].dt, rows[i].mvir, &galaxy);
    TEST_ASSERT(fabs(rate - rows[i].expected) <= 1e-14, rows[i].name);
  }
  return TEST_PASS;
}

/* 1 of hot gas and 10 of halo at a fraction of 0.1 leave no excess, so 3 more in any one other
 * reservoir is the excess: 6 / (1 + 3) = 1.5. In the hot gas itself it is 6 / (4 + 3). */
int test_every_reservoir_counts(void) {
  TEST_ASSERT(init_law() == 0, "init should succeed");
  struct GalaxyData base = {0};
  base.HaloBaryonFraction = 0.1;
  base.HotGas = 1.0;
  TEST_ASSERT(stripping_rate(1, 0.5, 10.0, &base) == 0.0, "there is no excess to start with");

  struct GalaxyData g[6] = {base, base, base, base, base, base};
  g[0].ColdGas = 3.0;
  g[1].EjectedGas = 3.0;
  g[2].StellarMass = 3.0;
  g[3].BlackHoleMass = 3.0;
  g[4].ICS = 3.0;
  g[5].HotGas = 4.0;
  const char *names[] = {"ColdGas", "EjectedGas", "StellarMass", "BlackHoleMass", "ICS", "HotGas"};
  for (int i = 0; i < 6; i++) {
    const double expected = i < 5 ? 1.5 : 6.0 / 7.0;
    TEST_ASSERT(fabs(stripping_rate(1, 0.5, 10.0, &g[i]) - expected) <= 1e-14, names[i]);
  }
  return TEST_PASS;
}

int test_coefficients_are_finite(void) {
  const double masses[] = {0.0, 100.0};
  const double contents[] = {0.0, 1.0e-30, 4.0};
  const double stars[] = {0.0, 50.0};
  const double intervals[] = {0.5, 0.0, -1.0};
  TEST_ASSERT(init_law() == 0, "init should succeed");

  for (int n = 0; n < 3 * 3 * 3 * 2 * 2; n++) {
    struct GalaxyData galaxy = {0};
    galaxy.HaloBaryonFraction = 0.1;
    galaxy.HotGas = contents[(n / 9) % 3];
    galaxy.StellarMass = stars[n / 54];
    /* Rvir and Vvir are 0 on every row */
    const double rate =
        stripping_rate(n % 3, intervals[(n / 3) % 3], masses[(n / 27) % 2], &galaxy);
    TEST_ASSERT(isfinite(rate) && rate >= 0.0, "the coefficient must be finite and >= 0");
  }
  return TEST_PASS;
}

int main(void) {
  initialize_error_handling(LOG_LEVEL_WARNING, NULL);
  printf("============================================================\n");
  printf("UNIT TEST: Stripping Rate Law\n");
  printf("============================================================\n");

  TEST_RUN(test_law_values);
  TEST_RUN(test_every_reservoir_counts);
  TEST_RUN(test_coefficients_are_finite);

  TEST_SUMMARY();

  return TEST_RESULT();
}
