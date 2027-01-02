/**
 * @file    test_unit_sage26rate_infall.c
 * @brief   Unit tests for the infall rate law
 *
 * The law is called directly and every coefficient is compared with a value worked out by hand
 * from the law: the gain max(0, I) / dT into the reservoir the central's Regime names; with
 * L = max(0, -I) / dT, a loss of L / Ejected from the ejected gas, or 1 / dT where
 * L * dT >= Ejected; and what that leaves of L asked of the hot gas and the CGM together in the
 * same way.
 *
 * Test cases:
 *   - test_law_values: for a central that holds CGM (Regime 0) and one that holds hot gas, a gain,
 *     a loss the ejected gas can meet, can meet in part or cannot meet, no gas at all, no budget,
 *     and the rows the law leaves alone; the reservoir the Regime does not name gains exactly 0
 *   - test_met_loss_demands_nothing_of_the_halo: where the ejected gas meets the loss the other two
 *     losses are 0 to the last bit, though the ejected flux rounds to less than the loss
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
  /* The gas in the reservoir the Regime names, and in the other. The loss counts them together. */
  static const struct {
    const char *name;
    int type;
    double dt, infalling, named, other, ejected;
    double gain, ejected_loss, halo_loss;
  } rows[] = {
      {"gain: 3 / 0.5", 0, 0.5, 3.0, 4.0, 0.0, 2.0, 6.0, 0.0, 0.0},
      {"gain into an empty halo", 0, 0.5, 3.0, 0.0, 0.0, 0.0, 6.0, 0.0, 0.0},
      {"loss of 1, all from 2 ejected: 2 / 2", 0, 0.5, -1.0, 4.0, 0.0, 2.0, 0.0, 1.0, 0.0},
      {"loss of 2, just met by 2 ejected: 1 / dT", 0, 0.5, -2.0, 4.0, 0.0, 2.0, 0.0, 2.0, 0.0},
      {"loss of 3, met in part: 1 / dT, then (6 - 4) / 4", 0, 0.5, -3.0, 4.0, 0.0, 2.0, 0.0, 2.0,
       0.5},
      {"the same with gas in both reservoirs", 0, 0.5, -3.0, 3.0, 1.0, 2.0, 0.0, 2.0, 0.5},
      {"loss of 6, all the gas: 1 / dT", 0, 0.5, -6.0, 4.0, 0.0, 2.0, 0.0, 2.0, 2.0},
      {"loss of 18, more than all the gas: 1 / dT", 0, 0.5, -18.0, 4.0, 0.0, 2.0, 0.0, 2.0, 2.0},
      {"loss of 1 without ejected gas: 2 / 4", 0, 0.5, -1.0, 4.0, 0.0, 0.0, 0.0, 2.0, 0.5},
      {"loss of 1 from ejected gas alone: 2 / 2", 0, 0.5, -1.0, 0.0, 0.0, 2.0, 0.0, 1.0, 0.0},
      {"loss without any gas: 1 / dT", 0, 0.5, -2.0, 0.0, 0.0, 0.0, 0.0, 2.0, 2.0},
      {"no budget", 0, 0.5, 0.0, 4.0, 0.0, 2.0, 0.0, 0.0, 0.0},
      {"a satellite gains nothing", 1, 0.5, 3.0, 4.0, 0.0, 2.0, 0.0, 0.0, 0.0},
      {"a satellite loses nothing", 1, 0.5, -3.0, 4.0, 0.0, 2.0, 0.0, 0.0, 0.0},
      {"an orphan gains nothing", 2, 0.5, 3.0, 4.0, 0.0, 2.0, 0.0, 0.0, 0.0},
      {"no interval, no gain", 0, -1.0, 3.0, 4.0, 0.0, 2.0, 0.0, 0.0, 0.0},
      {"no interval, no loss", 0, 0.0, -3.0, 4.0, 0.0, 2.0, 0.0, 0.0, 0.0},
  };
  /* -1 is the Regime of a galaxy no module has classified: its diffuse gas is the hot gas */
  static const int regimes[] = {0, 1, -1};
  const struct RateContext ctx = {0};

  for (size_t i = 0; i < sizeof(rows) / sizeof(rows[0]); i++) {
    for (size_t r = 0; r < sizeof(regimes) / sizeof(regimes[0]); r++) {
      const int holds_cgm = regimes[r] == 0;
      struct GalaxyData galaxy = {0};
      galaxy.Regime = regimes[r];
      galaxy.InfallingGas = rows[i].infalling;
      galaxy.HotGas = holds_cgm ? rows[i].other : rows[i].named;
      galaxy.CGMgas = holds_cgm ? rows[i].named : rows[i].other;
      galaxy.EjectedGas = rows[i].ejected;
      const struct Halo halo = {.Type = rows[i].type, .dT = rows[i].dt, .galaxy = &galaxy};
      double c[SAGE26RATE_INFALL_NUM_TRANSFERS] = {0.0};
      char name[128];
      snprintf(name, sizeof(name), "%s, Regime %d", rows[i].name, regimes[r]);

      TEST_ASSERT(sage26rate_infall_rates(&ctx, &halo, c) == 0, "the law should succeed");
      CASE_ASSERT(fabs(c[holds_cgm ? GAIN_CGM : GAIN_HOT] - rows[i].gain) <= 1e-15, name,
                  "the gain");
      CASE_ASSERT(c[holds_cgm ? GAIN_HOT : GAIN_CGM] == 0.0, name,
                  "no gain where the Regime does not point");
      CASE_ASSERT(fabs(c[EJECTED_LOSS] - rows[i].ejected_loss) <= 1e-15, name, "the ejected loss");
      CASE_ASSERT(fabs(c[HOT_LOSS] - rows[i].halo_loss) <= 1e-15, name, "the hot loss");
      CASE_ASSERT(fabs(c[CGM_LOSS] - rows[i].halo_loss) <= 1e-15, name, "the CGM loss");
    }
  }
  return TEST_PASS;
}

/* A loss of 1 over a dT of 0.5 is L = 2, and 1.9 of ejected gas can meet it. In double precision
 * (2 / 1.9) * 1.9 is 2 - 2^-52, so L less the ejected flux would leave a demand on the halo's gas.
 */
int test_met_loss_demands_nothing_of_the_halo(void) {
  const struct RateContext ctx = {0};
  for (int regime = 0; regime <= 1; regime++) {
    const char *name = regime == 0 ? "a central that holds CGM" : "a central that holds hot gas";
    struct GalaxyData galaxy = {0};
    galaxy.Regime = regime;
    galaxy.InfallingGas = -1.0;
    galaxy.EjectedGas = 1.9;
    galaxy.HotGas = regime == 0 ? 0.0 : 4.0;
    galaxy.CGMgas = regime == 0 ? 4.0 : 0.0;
    const struct Halo halo = {.Type = 0, .dT = 0.5, .galaxy = &galaxy};
    double c[SAGE26RATE_INFALL_NUM_TRANSFERS] = {0.0};

    TEST_ASSERT(sage26rate_infall_rates(&ctx, &halo, c) == 0, "the law should succeed");
    CASE_ASSERT(c[EJECTED_LOSS] == 2.0 / 1.9, name, "the ejected gas should meet the loss");
    const volatile double ejected_flux = c[EJECTED_LOSS] * galaxy.EjectedGas;
    CASE_ASSERT(ejected_flux < 2.0, name, "the ejected flux should round to less than the loss");
    CASE_ASSERT(c[HOT_LOSS] == 0.0 && c[CGM_LOSS] == 0.0, name, "no other gas is demanded");
  }
  return TEST_PASS;
}

int test_coefficients_are_finite(void) {
  const double budgets[] = {3.0, -2.0, -1.0e-30, 0.0};
  const double contents[] = {0.0, 1.0e-30, 4.0};
  const double intervals[] = {0.5, 0.0, -1.0};
  const struct RateContext ctx = {0};

  for (int n = 0; n < 3 * 2 * 4 * 3 * 3 * 3; n++) {
    struct GalaxyData galaxy = {0};
    galaxy.Regime = (n / 3) % 2;
    galaxy.InfallingGas = budgets[(n / 6) % 4];
    galaxy.HotGas = galaxy.Regime == 0 ? 0.0 : contents[(n / 24) % 3];
    galaxy.CGMgas = galaxy.Regime == 0 ? contents[(n / 24) % 3] : 0.0;
    galaxy.EjectedGas = contents[(n / 72) % 3];
    /* Mvir, Rvir and Vvir are 0 on every row */
    const struct Halo halo = {.Type = n % 3, .dT = intervals[n / 216], .galaxy = &galaxy};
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
  TEST_RUN(test_met_loss_demands_nothing_of_the_halo);
  TEST_RUN(test_coefficients_are_finite);
  TEST_RUN(test_init_needs_the_budget);

  TEST_SUMMARY();

  return TEST_RESULT();
}
