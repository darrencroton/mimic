/**
 * @file    test_unit_sage16rate_reincorporation.c
 * @brief   Unit tests for the reincorporation rate law
 *
 * The law is called directly and its coefficient is compared with a value worked out by hand from
 * the law: (Vvir / Vcrit - 1) / (Rvir / Vvir) above Vcrit = 445.48 km/s * ReIncorporationFactor.
 * The factor is 0.5 throughout, so Vcrit is 222.74 km/s.
 *
 * Test cases:
 *   - test_law_values: haloes above, at and below Vcrit, and the rows the law leaves alone
 *   - test_coefficients_are_finite: every kind of degenerate row gives a finite coefficient of at
 *     least 0
 *   - test_startup_refuses_a_zero_factor: module_system_init() refuses a ReIncorporationFactor of
 *     0, or outside (0, 10], and names it
 */

#include "../../../../tests/framework/test_framework.h"
#include "core/module_interface.h"
#include "core/module_registry.h"
#include "core/rate_integrator.h"
#include "include/globals.h"
#include "include/types.h"
#include "module_system/generated/rate_contracts.h"
#include "util/error.h"
#include "util/memory.h"

#include <math.h>
#include <stdio.h>
#include <string.h>

#include "../../../../tests/framework/test_phase_config.h"

/* Shared SAGE16RATE test fixture boilerplate (counters, config reset, module registration) */
#include "modules/_tests/sage_test_fixtures.h"

extern int sage16rate_reincorporation_init(void);
extern int sage16rate_reincorporation_rates(const struct RateContext *ctx, const struct Halo *halo,
                                            double *coefficients);

#define REINCORPORATION SAGE16RATE_REINCORPORATION_TRANSFER_REINCORPORATION

/** Make ReIncorporationFactor the configuration's one parameter */
static void set_factor(const char *value) {
  reset_config();
  MimicConfig.NumModelParams = 1;
  snprintf(MimicConfig.ModelParams[0].param_name, MAX_STRING_LEN, "ReIncorporationFactor");
  snprintf(MimicConfig.ModelParams[0].value, MAX_STRING_LEN, "%s", value);
}

int test_law_values(void) {
  static const struct {
    const char *name;
    int type;
    double vvir, rvir;
    double expected;
  } rows[] = {
      /* t_dyn = 0.44548 / 445.48 = 0.001 */
      {"twice Vcrit: (2 - 1) / 0.001", 0, 445.48, 0.44548, 1000.0},
      /* t_dyn = 0.66822 / 334.11 = 0.002 */
      {"1.5 Vcrit: (1.5 - 1) / 0.002", 0, 334.11, 0.66822, 250.0},
      {"at Vcrit", 0, 222.74, 0.3, 0.0},
      {"below Vcrit", 0, 150.0, 0.2, 0.0},
      {"a satellite above Vcrit", 1, 445.48, 0.44548, 0.0},
      {"an orphan above Vcrit", 2, 445.48, 0.44548, 0.0},
  };
  const struct RateContext ctx = {0};
  set_factor("0.5");
  TEST_ASSERT(sage16rate_reincorporation_init() == 0, "init should succeed");

  for (size_t i = 0; i < sizeof(rows) / sizeof(rows[0]); i++) {
    struct GalaxyData galaxy = {0};
    galaxy.EjectedGas = 2.0;
    const struct Halo halo = {.Type = rows[i].type,
                              .dT = 0.5,
                              .Vvir = rows[i].vvir,
                              .Rvir = rows[i].rvir,
                              .galaxy = &galaxy};
    double c[SAGE16RATE_REINCORPORATION_NUM_TRANSFERS] = {0.0};
    TEST_ASSERT(sage16rate_reincorporation_rates(&ctx, &halo, c) == 0, "the law should succeed");
    TEST_ASSERT(fabs(c[REINCORPORATION] - rows[i].expected) <= 1e-12 * rows[i].expected,
                rows[i].name);
  }
  return TEST_PASS;
}

int test_coefficients_are_finite(void) {
  const double velocities[] = {0.0, 100.0, 1000.0};
  const double radii[] = {0.0, 0.3};
  const double intervals[] = {0.5, 0.0, -1.0};
  const double contents[] = {0.0, 2.0};
  const struct RateContext ctx = {0};
  set_factor("0.5");
  TEST_ASSERT(sage16rate_reincorporation_init() == 0, "init should succeed");

  for (int n = 0; n < 3 * 3 * 2 * 3 * 2; n++) {
    struct GalaxyData galaxy = {0};
    galaxy.EjectedGas = contents[n / 54];
    const double vvir = velocities[(n / 3) % 3];
    const double rvir = radii[(n / 9) % 2];
    /* Mvir is 0 on every row */
    const struct Halo halo = {.Type = n % 3,
                              .dT = intervals[(n / 18) % 3],
                              .Vvir = vvir,
                              .Rvir = rvir,
                              .galaxy = &galaxy};
    double c[SAGE16RATE_REINCORPORATION_NUM_TRANSFERS] = {0.0};
    TEST_ASSERT(sage16rate_reincorporation_rates(&ctx, &halo, c) == 0, "the law should succeed");
    TEST_ASSERT(isfinite(c[REINCORPORATION]) && c[REINCORPORATION] >= 0.0,
                "the coefficient must be finite and >= 0");
    if (vvir <= 0.0 || rvir <= 0.0) {
      TEST_ASSERT(c[REINCORPORATION] == 0.0, "a halo without a velocity or radius returns nothing");
    }
  }
  return TEST_PASS;
}

int test_startup_refuses_a_zero_factor(void) {
  static const struct {
    const char *value;
    int accepted;
  } rows[] = {{"0", 0}, {"-0.1", 0}, {"10.5", 0}, {"1e-3", 1}, {"0.15", 1}, {"10", 1}};
  ensure_modules_registered();

  for (size_t i = 0; i < sizeof(rows) / sizeof(rows[0]); i++) {
    set_factor(rows[i].value);
    init_memory_system(0);
    MimicConfig.SubSteps = 1;
    MimicConfig.RateIntegration = (struct MimicRateIntegration){.scheme = RATE_SCHEME_EXPLICIT,
                                                                .relative_tolerance = 1.0e-4,
                                                                .absolute_tolerance = 1.0e-7,
                                                                .max_steps_per_segment = 100000,
                                                                .max_rejections_per_step = 30};
    test_phase_add("flows", "sage16rate_reincorporation", PROCESSING_MODE_RATES);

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
