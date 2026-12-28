/**
 * @file    test_unit_sage16rate_infall.c
 * @brief   Unit tests for the infall rate law
 *
 * The law is called directly and every coefficient is compared with a value worked out by hand
 * from the law: gain max(0, I) / dT, and on both reservoirs L / (Hot + Ejected + L * dT) with
 * L = max(0, -I) / dT.
 *
 * Test cases:
 *   - test_law_values: a gain, a loss smaller than the gas, a loss larger than it, no budget, and
 *     the rows the law leaves alone
 *   - test_coefficients_are_finite: a gain and a loss on every kind of degenerate row give finite
 *     coefficients of at least 0
 *   - test_init_needs_the_budget: init() refuses to start without sage16rate_prepare_infall_budget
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

#include "../../../../tests/framework/test_phase_config.h"

/* Shared SAGE16RATE test fixture boilerplate (counters, config reset) */
#include "modules/_tests/sage_test_fixtures.h"

extern int sage16rate_infall_init(void);
extern int sage16rate_infall_rates(const struct RateContext *ctx, const struct Halo *halo,
                                   double *coefficients);

#define GAIN SAGE16RATE_INFALL_TRANSFER_GAIN
#define HOT_LOSS SAGE16RATE_INFALL_TRANSFER_HOT_LOSS
#define EJECTED_LOSS SAGE16RATE_INFALL_TRANSFER_EJECTED_LOSS

int test_law_values(void) {
  /* dT is 0.5 unless a row says otherwise */
  static const struct {
    const char *name;
    int type;
    double dt, infalling, hot, ejected;
    double gain, loss_rate;
  } rows[] = {
      {"gain: 3 / 0.5", 0, 0.5, 3.0, 4.0, 2.0, 6.0, 0.0},
      {"gain into an empty halo", 0, 0.5, 3.0, 0.0, 0.0, 6.0, 0.0},
      {"loss of 2 from 6: 4 / (6 + 2)", 0, 0.5, -2.0, 4.0, 2.0, 0.0, 0.5},
      {"loss of 18 from 6: 36 / (6 + 18)", 0, 0.5, -18.0, 4.0, 2.0, 0.0, 1.5},
      {"loss from ejected gas alone: 4 / (2 + 2)", 0, 0.5, -2.0, 0.0, 2.0, 0.0, 1.0},
      {"loss from an empty halo: 1 / dT", 0, 0.5, -2.0, 0.0, 0.0, 0.0, 2.0},
      {"no budget", 0, 0.5, 0.0, 4.0, 2.0, 0.0, 0.0},
      {"a satellite gains nothing", 1, 0.5, 3.0, 4.0, 2.0, 0.0, 0.0},
      {"a satellite loses nothing", 1, 0.5, -2.0, 4.0, 2.0, 0.0, 0.0},
      {"an orphan gains nothing", 2, 0.5, 3.0, 4.0, 2.0, 0.0, 0.0},
      {"no interval, no gain", 0, -1.0, 3.0, 4.0, 2.0, 0.0, 0.0},
      {"no interval, no loss", 0, 0.0, -2.0, 4.0, 2.0, 0.0, 0.0},
  };
  const struct RateContext ctx = {0};

  for (size_t i = 0; i < sizeof(rows) / sizeof(rows[0]); i++) {
    struct GalaxyData galaxy = {0};
    galaxy.InfallingGas = rows[i].infalling;
    galaxy.HotGas = rows[i].hot;
    galaxy.EjectedGas = rows[i].ejected;
    const struct Halo halo = {.Type = rows[i].type, .dT = rows[i].dt, .galaxy = &galaxy};
    double c[SAGE16RATE_INFALL_NUM_TRANSFERS] = {0.0};

    TEST_ASSERT(sage16rate_infall_rates(&ctx, &halo, c) == 0, "the law should succeed");
    TEST_ASSERT(fabs(c[GAIN] - rows[i].gain) <= 1e-15, rows[i].name);
    TEST_ASSERT(fabs(c[HOT_LOSS] - rows[i].loss_rate) <= 1e-15, rows[i].name);
    TEST_ASSERT(fabs(c[EJECTED_LOSS] - rows[i].loss_rate) <= 1e-15, rows[i].name);
  }
  return TEST_PASS;
}

int test_coefficients_are_finite(void) {
  const double budgets[] = {3.0, -2.0, -1.0e-30, 0.0};
  const double contents[] = {0.0, 1.0e-30, 4.0};
  const double intervals[] = {0.5, 0.0, -1.0};
  const struct RateContext ctx = {0};

  for (int type = 0; type <= 2; type++) {
    for (int b = 0; b < 4; b++) {
      for (int g = 0; g < 3; g++) {
        for (int t = 0; t < 3; t++) {
          struct GalaxyData galaxy = {0};
          galaxy.InfallingGas = budgets[b];
          galaxy.HotGas = contents[g];
          /* Mvir, Rvir and Vvir are 0 on every row */
          const struct Halo halo = {.Type = type, .dT = intervals[t], .galaxy = &galaxy};
          double c[SAGE16RATE_INFALL_NUM_TRANSFERS] = {0.0};
          TEST_ASSERT(sage16rate_infall_rates(&ctx, &halo, c) == 0, "the law should succeed");
          for (int i = 0; i < SAGE16RATE_INFALL_NUM_TRANSFERS; i++) {
            TEST_ASSERT(isfinite(c[i]) && c[i] >= 0.0, "coefficients must be finite and >= 0");
          }
        }
      }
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
  const int without = sage16rate_infall_init();
  set_log_output(old_out);
  const char *log = read_captured_log(capture);
  fclose(capture);
  TEST_ASSERT(without == -1, "init should fail without the budget");
  TEST_ASSERT(strstr(log, "requires sage16rate_prepare_infall_budget in pre_timestep") != NULL,
              "the message should name the missing module");

  test_pre_timestep_add("sage16rate_prepare_infall_budget", PROCESSING_MODE_FULL_HALO);
  TEST_ASSERT(sage16rate_infall_init() == 0, "init should succeed with the budget");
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
