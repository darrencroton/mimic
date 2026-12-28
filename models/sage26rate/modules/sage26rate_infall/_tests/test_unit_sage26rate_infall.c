/**
 * @file    test_unit_sage26rate_infall.c
 * @brief   Unit tests for the infall rate law
 *
 * The law is called directly and every coefficient is compared with a value worked out by hand
 * from the law: the gain max(0, I) / dT into the reservoir the central's Regime names, and on all
 * three donors L / (Hot + CGM + Ejected + L * dT) with L = max(0, -I) / dT.
 *
 * Test cases:
 *   - test_law_values: for each Regime, a gain, a loss smaller than the gas, a loss larger than it,
 *     no budget, and the rows the law leaves alone; the reservoir the Regime does not name gains
 *     exactly 0
 *   - test_coefficients_are_finite: a gain and a loss on every kind of degenerate row give finite
 *     coefficients of at least 0
 *   - test_init_needs_the_budget: init() refuses to start without sage26rate_prepare_infall_budget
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

/* Shared sage26rate test fixture boilerplate (counters, config reset, phases) */
#include "modules/_tests/conservation_fixture.h"
#include "modules/_tests/sage_test_fixtures.h"

extern int sage26rate_infall_init(void);
extern int sage26rate_infall_rates(const struct RateContext *ctx, const struct Halo *halo,
                                   double *coefficients);

#define GAIN_HOT SAGE26RATE_INFALL_TRANSFER_GAIN_HOT
#define GAIN_CGM SAGE26RATE_INFALL_TRANSFER_GAIN_CGM
#define HOT_LOSS SAGE26RATE_INFALL_TRANSFER_HOT_LOSS
#define CGM_LOSS SAGE26RATE_INFALL_TRANSFER_CGM_LOSS
#define EJECTED_LOSS SAGE26RATE_INFALL_TRANSFER_EJECTED_LOSS

int test_law_values(void) {
  static const struct {
    const char *name;
    int type;
    double dt, infalling, hot, cgm, ejected;
    double gain, loss_rate;
  } rows[] = {
      {"gain: 3 / 0.5", 0, 0.5, 3.0, 3.0, 1.0, 2.0, 6.0, 0.0},
      {"gain into an empty halo", 0, 0.5, 3.0, 0.0, 0.0, 0.0, 6.0, 0.0},
      {"loss of 2 from 6: 4 / (6 + 2)", 0, 0.5, -2.0, 3.0, 1.0, 2.0, 0.0, 0.5},
      {"loss of 18 from 6: 36 / (6 + 18)", 0, 0.5, -18.0, 3.0, 1.0, 2.0, 0.0, 1.5},
      {"loss of 2 from hot gas alone: 4 / (2 + 2)", 0, 0.5, -2.0, 2.0, 0.0, 0.0, 0.0, 1.0},
      {"loss of 2 from CGM alone: 4 / (6 + 2)", 0, 0.5, -2.0, 0.0, 6.0, 0.0, 0.0, 0.5},
      {"loss of 2 from ejected gas alone: 4 / (14 + 2)", 0, 0.5, -2.0, 0.0, 0.0, 14.0, 0.0, 0.25},
      {"loss from an empty halo: 1 / dT", 0, 0.5, -2.0, 0.0, 0.0, 0.0, 0.0, 2.0},
      {"no budget", 0, 0.5, 0.0, 3.0, 1.0, 2.0, 0.0, 0.0},
      {"a satellite gains nothing", 1, 0.5, 3.0, 3.0, 1.0, 2.0, 0.0, 0.0},
      {"a satellite loses nothing", 1, 0.5, -2.0, 3.0, 1.0, 2.0, 0.0, 0.0},
      {"an orphan gains nothing", 2, 0.5, 3.0, 3.0, 1.0, 2.0, 0.0, 0.0},
      {"no interval, no gain", 0, -1.0, 3.0, 3.0, 1.0, 2.0, 0.0, 0.0},
      {"no interval, no loss", 0, 0.0, -2.0, 3.0, 1.0, 2.0, 0.0, 0.0},
  };
  /* -1 is the Regime of a galaxy no module has classified: its diffuse gas is the hot gas */
  static const int regimes[] = {0, 1, -1};
  const struct RateContext ctx = {0};

  for (size_t i = 0; i < sizeof(rows) / sizeof(rows[0]); i++) {
    for (size_t r = 0; r < sizeof(regimes) / sizeof(regimes[0]); r++) {
      struct GalaxyData galaxy = {0};
      galaxy.Regime = regimes[r];
      galaxy.InfallingGas = rows[i].infalling;
      galaxy.HotGas = rows[i].hot;
      galaxy.CGMgas = rows[i].cgm;
      galaxy.EjectedGas = rows[i].ejected;
      const struct Halo halo = {.Type = rows[i].type, .dT = rows[i].dt, .galaxy = &galaxy};
      double c[SAGE26RATE_INFALL_NUM_TRANSFERS] = {0.0};

      TEST_ASSERT(sage26rate_infall_rates(&ctx, &halo, c) == 0, "the law should succeed");
      const int named = regimes[r] == 0 ? GAIN_CGM : GAIN_HOT;
      const int other = regimes[r] == 0 ? GAIN_HOT : GAIN_CGM;
      CASE_ASSERT(fabs(c[named] - rows[i].gain) <= 1e-15, rows[i].name, "the gain");
      CASE_ASSERT(c[other] == 0.0, rows[i].name, "no gain where the Regime does not point");
      CASE_ASSERT(fabs(c[HOT_LOSS] - rows[i].loss_rate) <= 1e-15, rows[i].name, "the hot loss");
      CASE_ASSERT(fabs(c[CGM_LOSS] - rows[i].loss_rate) <= 1e-15, rows[i].name, "the CGM loss");
      CASE_ASSERT(fabs(c[EJECTED_LOSS] - rows[i].loss_rate) <= 1e-15, rows[i].name,
                  "the ejected loss");
    }
  }
  return TEST_PASS;
}

int test_coefficients_are_finite(void) {
  const double budgets[] = {3.0, -2.0, -1.0e-30, 0.0};
  const double contents[] = {0.0, 1.0e-30, 4.0};
  const double intervals[] = {0.5, 0.0, -1.0};
  const struct RateContext ctx = {0};

  for (int n = 0; n < 3 * 2 * 4 * 3 * 3; n++) {
    struct GalaxyData galaxy = {0};
    galaxy.Regime = (n / 3) % 2;
    galaxy.InfallingGas = budgets[(n / 6) % 4];
    galaxy.HotGas = galaxy.Regime == 0 ? 0.0 : contents[(n / 24) % 3];
    galaxy.CGMgas = galaxy.Regime == 0 ? contents[(n / 24) % 3] : 0.0;
    /* Mvir, Rvir and Vvir are 0 on every row */
    const struct Halo halo = {.Type = n % 3, .dT = intervals[n / 72], .galaxy = &galaxy};
    double c[SAGE26RATE_INFALL_NUM_TRANSFERS] = {0.0};
    TEST_ASSERT(sage26rate_infall_rates(&ctx, &halo, c) == 0, "the law should succeed");
    for (int i = 0; i < SAGE26RATE_INFALL_NUM_TRANSFERS; i++) {
      TEST_ASSERT(isfinite(c[i]) && c[i] >= 0.0, "coefficients must be finite and >= 0");
    }
  }
  return TEST_PASS;
}

int test_init_needs_the_budget(void) {
  reset_config();
  init_memory_system(0);

  FILE *capture = tmpfile();
  TEST_ASSERT(capture != NULL, "a temporary file should open");
  FILE *old_out = set_log_output(capture);
  const int without = sage26rate_infall_init();
  set_log_output(old_out);
  const char *log = read_captured_log(capture);
  fclose(capture);
  TEST_ASSERT(without == -1, "init should fail without the budget");
  TEST_ASSERT(strstr(log, "requires sage26rate_prepare_infall_budget in pre_timestep") != NULL,
              "the message should name the missing module");

  test_pre_timestep_add("sage26rate_prepare_infall_budget", PROCESSING_MODE_FULL_HALO);
  TEST_ASSERT(sage26rate_infall_init() == 0, "init should succeed with the budget");
  test_free_pre_timestep();
  check_memory_leaks();
  return TEST_PASS;
}

int main(void) {
  initialize_error_handling(LOG_LEVEL_WARNING, NULL);
  printf("============================================================\n");
  printf("UNIT TEST: Infall Rate Law\n");
  printf("============================================================\n");

  TEST_RUN(test_law_values);
  TEST_RUN(test_coefficients_are_finite);
  TEST_RUN(test_init_needs_the_budget);

  TEST_SUMMARY();

  return TEST_RESULT();
}
