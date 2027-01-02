/**
 * @file    test_unit_sage16rate_infall.c
 * @brief   Unit tests for the infall rate law
 *
 * The law is called directly and every coefficient is compared with a value worked out by hand
 * from the law: gain max(0, I) / dT; with L = max(0, -I) / dT, a loss of L / Ejected from the
 * ejected gas, or 1 / dT where L * dT >= Ejected; and what that leaves of L asked of the hot gas in
 * the same way.
 *
 * Test cases:
 *   - test_law_values: a gain, a loss the ejected gas can meet, can meet in part or cannot meet, no
 *     budget, and the rows the law leaves alone
 *   - test_met_loss_demands_no_hot_gas: where the ejected gas meets the loss the hot loss is 0 to
 *     the last bit, though the ejected flux rounds to less than the loss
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
    double gain, ejected_loss, hot_loss;
  } rows[] = {
      {"gain: 3 / 0.5", 0, 0.5, 3.0, 4.0, 2.0, 6.0, 0.0, 0.0},
      {"gain into an empty halo", 0, 0.5, 3.0, 0.0, 0.0, 6.0, 0.0, 0.0},
      {"loss of 1, all from 2 ejected: 2 / 2", 0, 0.5, -1.0, 4.0, 2.0, 0.0, 1.0, 0.0},
      {"loss of 2, just met by 2 ejected: 1 / dT", 0, 0.5, -2.0, 4.0, 2.0, 0.0, 2.0, 0.0},
      {"loss of 3, met in part: 1 / dT, then (6 - 4) / 4", 0, 0.5, -3.0, 4.0, 2.0, 0.0, 2.0, 0.5},
      {"loss of 18, more than all the gas: 1 / dT", 0, 0.5, -18.0, 4.0, 2.0, 0.0, 2.0, 2.0},
      {"loss of 1 without ejected gas: 2 / 4", 0, 0.5, -1.0, 4.0, 0.0, 0.0, 2.0, 0.5},
      {"loss of 1 without hot gas: 2 / 2", 0, 0.5, -1.0, 0.0, 2.0, 0.0, 1.0, 0.0},
      {"loss from an empty halo: 1 / dT", 0, 0.5, -2.0, 0.0, 0.0, 0.0, 2.0, 2.0},
      {"no budget", 0, 0.5, 0.0, 4.0, 2.0, 0.0, 0.0, 0.0},
      {"a satellite gains nothing", 1, 0.5, 3.0, 4.0, 2.0, 0.0, 0.0, 0.0},
      {"a satellite loses nothing", 1, 0.5, -2.0, 4.0, 2.0, 0.0, 0.0, 0.0},
      {"an orphan gains nothing", 2, 0.5, 3.0, 4.0, 2.0, 0.0, 0.0, 0.0},
      {"no interval, no gain", 0, -1.0, 3.0, 4.0, 2.0, 0.0, 0.0, 0.0},
      {"no interval, no loss", 0, 0.0, -2.0, 4.0, 2.0, 0.0, 0.0, 0.0},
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
    TEST_ASSERT(fabs(c[EJECTED_LOSS] - rows[i].ejected_loss) <= 1e-15, rows[i].name);
    TEST_ASSERT(fabs(c[HOT_LOSS] - rows[i].hot_loss) <= 1e-15, rows[i].name);
  }
  return TEST_PASS;
}

/* A loss of 1 over a dT of 0.5 is L = 2, and 1.9 of ejected gas can meet it. In double precision
 * (2 / 1.9) * 1.9 is 2 - 2^-52, so L less the ejected flux would leave a demand on the hot gas. */
int test_met_loss_demands_no_hot_gas(void) {
  const struct RateContext ctx = {0};
  struct GalaxyData galaxy = {0};
  galaxy.InfallingGas = -1.0;
  galaxy.EjectedGas = 1.9;
  galaxy.HotGas = 4.0;
  const struct Halo halo = {.Type = 0, .dT = 0.5, .galaxy = &galaxy};
  double c[SAGE16RATE_INFALL_NUM_TRANSFERS] = {0.0};

  TEST_ASSERT(sage16rate_infall_rates(&ctx, &halo, c) == 0, "the law should succeed");
  TEST_ASSERT(c[EJECTED_LOSS] == 2.0 / 1.9, "the ejected gas should meet the loss");
  const volatile double ejected_flux = c[EJECTED_LOSS] * galaxy.EjectedGas;
  TEST_ASSERT(ejected_flux < 2.0, "the ejected flux should round to less than the loss");
  TEST_ASSERT(c[HOT_LOSS] == 0.0, "no hot gas should be demanded");
  return TEST_PASS;
}

int test_coefficients_are_finite(void) {
  const double budgets[] = {3.0, -2.0, -1.0e-30, 0.0};
  const double contents[] = {0.0, 1.0e-30, 4.0};
  const double intervals[] = {0.5, 0.0, -1.0};
  const struct RateContext ctx = {0};

  for (int type = 0; type <= 2; type++) {
    for (int b = 0; b < 4; b++) {
      for (int g = 0; g < 9; g++) {
        for (int t = 0; t < 3; t++) {
          struct GalaxyData galaxy = {0};
          galaxy.InfallingGas = budgets[b];
          galaxy.HotGas = contents[g % 3];
          galaxy.EjectedGas = contents[g / 3];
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
  TEST_RUN(test_met_loss_demands_no_hot_gas);
  TEST_RUN(test_coefficients_are_finite);
  TEST_RUN(test_init_needs_the_budget);

  TEST_SUMMARY();

  return TEST_RESULT();
}
