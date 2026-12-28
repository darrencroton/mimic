/**
 * @file    test_unit_sage26rate_reincorporation.c
 * @brief   Unit tests for the reincorporation rate law
 *
 * The law is called directly and both coefficients are compared with values worked out by hand
 * from the law: (Vvir / Vcrit - 1) / (Rvir / Vvir) above Vcrit = 354.53 km/s *
 * ReIncorporationFactor, into the reservoir the central's Regime names. The factor is 0.5
 * throughout, so Vcrit is 177.265 km/s.
 *
 * Test cases:
 *   - test_law_values: for each Regime, haloes above, at and below Vcrit, and the rows the law
 *     leaves alone; the reservoir the Regime does not name gets exactly 0
 *   - test_coefficients_are_finite: every kind of degenerate row gives finite coefficients of at
 *     least 0
 *   - test_startup_refuses_a_zero_factor: module_system_init() refuses a ReIncorporationFactor of
 *     0, or outside (0, 10], and names it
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

/* Shared sage26rate test fixtures (counters, config reset, module registration, integrator) */
#include "modules/_tests/conservation_fixture.h"
#include "modules/_tests/sage_test_fixtures.h"
#include "modules/_tests/rate_group_fixture.h"

extern int sage26rate_reincorporation_init(void);
extern int sage26rate_reincorporation_rates(const struct RateContext *ctx, const struct Halo *halo,
                                            double *coefficients);

#define TO_HOT SAGE26RATE_REINCORPORATION_TRANSFER_TO_HOT
#define TO_CGM SAGE26RATE_REINCORPORATION_TRANSFER_TO_CGM

int test_law_values(void) {
  static const struct {
    const char *name;
    int type;
    double vvir, rvir;
    double expected;
  } rows[] = {
      /* t_dyn = 0.35453 / 354.53 = 0.001 */
      {"twice Vcrit: (2 - 1) / 0.001", 0, 354.53, 0.35453, 1000.0},
      /* t_dyn = 0.531795 / 265.8975 = 0.002 */
      {"1.5 Vcrit: (1.5 - 1) / 0.002", 0, 265.8975, 0.531795, 250.0},
      {"at Vcrit", 0, 177.265, 0.3, 0.0},
      {"below Vcrit", 0, 150.0, 0.2, 0.0},
      {"no radius", 0, 354.53, 0.0, 0.0},
      {"a satellite above Vcrit", 1, 354.53, 0.35453, 0.0},
      {"an orphan above Vcrit", 2, 354.53, 0.35453, 0.0},
  };
  /* -1 is the Regime of a galaxy no module has classified: its diffuse gas is the hot gas */
  static const int regimes[] = {0, 1, -1};
  const struct RateContext ctx = {0};
  reset_config();
  sage26rate_test_append_model_parameter("ReIncorporationFactor", "0.5");
  TEST_ASSERT(sage26rate_reincorporation_init() == 0, "init should succeed");

  for (size_t i = 0; i < sizeof(rows) / sizeof(rows[0]); i++) {
    for (size_t r = 0; r < sizeof(regimes) / sizeof(regimes[0]); r++) {
      struct GalaxyData galaxy = {0};
      galaxy.Regime = regimes[r];
      galaxy.EjectedGas = 2.0;
      const struct Halo halo = {.Type = rows[i].type,
                                .dT = 0.5,
                                .Vvir = rows[i].vvir,
                                .Rvir = rows[i].rvir,
                                .galaxy = &galaxy};
      double c[SAGE26RATE_REINCORPORATION_NUM_TRANSFERS] = {0.0};
      TEST_ASSERT(sage26rate_reincorporation_rates(&ctx, &halo, c) == 0, "the law should succeed");
      const int named = regimes[r] == 0 ? TO_CGM : TO_HOT;
      const int other = regimes[r] == 0 ? TO_HOT : TO_CGM;
      CASE_ASSERT(fabs(c[named] - rows[i].expected) <= 1e-12 * rows[i].expected, rows[i].name,
                  "the rate");
      CASE_ASSERT(c[other] == 0.0, rows[i].name, "nothing goes where the Regime does not point");
    }
  }
  return TEST_PASS;
}

int test_coefficients_are_finite(void) {
  const double velocities[] = {0.0, 100.0, 1000.0};
  const double radii[] = {0.0, 0.3};
  const double intervals[] = {0.5, 0.0, -1.0};
  const double contents[] = {0.0, 2.0};
  const struct RateContext ctx = {0};
  reset_config();
  sage26rate_test_append_model_parameter("ReIncorporationFactor", "0.5");
  TEST_ASSERT(sage26rate_reincorporation_init() == 0, "init should succeed");

  for (int n = 0; n < 3 * 3 * 2 * 3 * 2 * 2; n++) {
    struct GalaxyData galaxy = {0};
    galaxy.EjectedGas = contents[(n / 54) % 2];
    galaxy.Regime = n / 108;
    const double vvir = velocities[(n / 3) % 3];
    const double rvir = radii[(n / 9) % 2];
    /* Mvir is 0 on every row */
    const struct Halo halo = {.Type = n % 3,
                              .dT = intervals[(n / 18) % 3],
                              .Vvir = vvir,
                              .Rvir = rvir,
                              .galaxy = &galaxy};
    double c[SAGE26RATE_REINCORPORATION_NUM_TRANSFERS] = {0.0};
    TEST_ASSERT(sage26rate_reincorporation_rates(&ctx, &halo, c) == 0, "the law should succeed");
    for (int i = 0; i < SAGE26RATE_REINCORPORATION_NUM_TRANSFERS; i++) {
      TEST_ASSERT(isfinite(c[i]) && c[i] >= 0.0, "coefficients must be finite and >= 0");
      if (vvir <= 0.0 || rvir <= 0.0) {
        TEST_ASSERT(c[i] == 0.0, "a halo without a velocity or radius returns nothing");
      }
    }
  }
  return TEST_PASS;
}

int test_startup_refuses_a_zero_factor(void) {
  static const struct {
    const char *value;
    int accepted;
  } rows[] = {{"0", 0}, {"-0.1", 0}, {"10.5", 0}, {"1e-3", 1}, {"0.19", 1}, {"10", 1}};

  for (size_t i = 0; i < sizeof(rows) / sizeof(rows[0]); i++) {
    rate_pipeline_reset();
    sage26rate_test_append_model_parameter("ReIncorporationFactor", rows[i].value);
    test_phase_add("flows", "sage26rate_reincorporation", PROCESSING_MODE_RATES);

    FILE *capture = tmpfile();
    TEST_ASSERT(capture != NULL, "a temporary file should open");
    FILE *old_out = set_log_output(capture);
    const int rc = module_system_init();
    set_log_output(old_out);
    const char *log = read_captured_log(capture);
    fclose(capture);

    if (rows[i].accepted) {
      TEST_ASSERT(rc == 0, "start-up should accept the factor");
      module_system_cleanup();
    } else {
      TEST_ASSERT(rc != 0, "start-up should refuse the factor");
      TEST_ASSERT(strstr(log, "ReIncorporationFactor") != NULL &&
                      strstr(log, "out of valid range (0, 10]") != NULL,
                  "the message should name the parameter and its range");
      test_free_substep_phases();
    }
    check_memory_leaks();
  }
  return TEST_PASS;
}

int main(void) {
  initialize_error_handling(LOG_LEVEL_WARNING, NULL);
  printf("============================================================\n");
  printf("UNIT TEST: Reincorporation Rate Law\n");
  printf("============================================================\n");

  TEST_RUN(test_law_values);
  TEST_RUN(test_coefficients_are_finite);
  TEST_RUN(test_startup_refuses_a_zero_factor);

  TEST_SUMMARY();

  return TEST_RESULT();
}
