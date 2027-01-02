/**
 * @file    test_unit_sage16rate_rate_phase.c
 * @brief   The six rate laws integrated together by the core, on one hand-built group
 *
 * The laws' own tests call each callback and check its coefficients. This runs the infall budget,
 * the heating radius and the whole rate phase on a central and a satellite. The purity probe is on.
 *
 * Test cases:
 *   - test_ejection_from_a_filling_halo: a satellite's supernovae eject from a central that starts
 *     with nothing, which takes more retries of a step than Mimic's default allows
 */

#include "../../../../tests/framework/test_framework.h"
#include "../../../../tests/framework/child_capture.h"
#include "core/module_interface.h"
#include "core/module_registry.h"
#include "include/globals.h"
#include "include/types.h"
#include "util/error.h"
#include "util/memory.h"

#include <math.h>
#include <stdio.h>
#include <string.h>

#include "../../../../tests/framework/test_phase_config.h"

#include "modules/_tests/sage_test_fixtures.h"
#include "modules/_tests/rate_group_fixture.h"

/** The retries of one step that the package's run files allow */
#define RUN_FILE_REJECTIONS 200

/** Whether two sums agree to 1e-12 of the expected one */
static int same_total(const double actual, const double expected) {
  return fabs(actual - expected) <= 1.0e-12 * expected;
}

/** What a segment of the filling halo starts and ends with */
struct FillingHalo {
  double ejected;                    /* the central's ejected gas at the end */
  double baryons_start, baryons_end; /* the group's baryons */
  double metals_start, metals_end;   /* the group's metals */
  double infall;                     /* the budget the central gains */
};

/**
 * One segment of all six laws for a central that holds nothing and gains 0.5 of gas, while the
 * supernovae of a satellite eject about a millionth of that. SfrEfficiency sets how much they call
 * for. Yield is 0, so the group's metals are conserved.
 */
static int run_filling_halo(const int max_rejections, const double relative_tolerance,
                            const double absolute_tolerance, struct FillingHalo *result) {
  static const double segment = 2.0e-5;
  rate_pipeline_reset();
  set_test_model_parameters();
  set_test_parameter("SfrEfficiency", "2.1e-5");
  set_test_parameter("Yield", "0.0");
  MimicConfig.RateIntegration.max_rejections_per_step = max_rejections;
  MimicConfig.RateIntegration.relative_tolerance = relative_tolerance;
  MimicConfig.RateIntegration.absolute_tolerance = absolute_tolerance;
  test_pre_timestep_add("sage16rate_prepare_infall_budget", PROCESSING_MODE_FULL_HALO);
  test_phase_add("before", "sage16rate_remember_heating", PROCESSING_MODE_BY_GALAXY);
  test_phase_add("flows", "sage16rate_infall", PROCESSING_MODE_RATES);
  test_phase_add("flows", "sage16rate_reincorporation", PROCESSING_MODE_RATES);
  test_phase_add("flows", "sage16rate_stripping", PROCESSING_MODE_RATES);
  test_phase_add("flows", "sage16rate_cooling", PROCESSING_MODE_RATES);
  test_phase_add("flows", "sage16rate_star_formation", PROCESSING_MODE_RATES);
  test_phase_add("flows", "sage16rate_metal_yield", PROCESSING_MODE_RATES);
  test_phase_add("after", "sage16rate_remember_heating", PROCESSING_MODE_BY_GALAXY);
  if (module_system_init() != 0) {
    return -1;
  }
  struct RateGroup group;
  rate_group_create(&group, 2, 1);
  group.ctx.redshift = 2.0;
  struct Halo *halos = group.ws.halos;
  struct GalaxyData *central = halos[0].galaxy;
  struct GalaxyData *satellite = halos[1].galaxy;

  halos[0].dT = segment;
  halos[0].Mvir = 4.0;
  halos[0].Rvir = 0.1;
  halos[0].Vvir = 100.0;
  central->HaloBaryonFraction = 0.17;

  halos[1].dT = segment;
  halos[1].Mvir = 4.0;
  halos[1].Rvir = 0.05;
  halos[1].Vvir = 50.0;
  satellite->HaloBaryonFraction = 0.17;
  satellite->DiskScaleRadius = 0.002;
  satellite->ColdGas = 0.1;
  satellite->MetalsColdGas = 0.001;
  satellite->StellarMass = 0.08;
  satellite->MetalsStellarMass = 0.0008;

  result->baryons_start = live_baryons(halos, 2);
  result->metals_start = live_metals(halos, 2);
  rate_group_run_snapshot(&group);
  result->ejected = central->EjectedGas;
  result->infall = central->InfallingGas;
  result->baryons_end = live_baryons(halos, 2);
  result->metals_end = live_metals(halos, 2);
  rate_group_destroy(&group);
  return 0;
}

/** The segment at the default tolerances and Mimic's default of 30 retries, for a forked child */
static void run_with_default_rejections(const char *arg) {
  (void)arg;
  struct FillingHalo result;
  run_filling_halo(RATE_DEFAULT_MAX_REJECTIONS_PER_STEP, RATE_DEFAULT_RELATIVE_TOLERANCE,
                   RATE_DEFAULT_ABSOLUTE_TOLERANCE, &result);
}

/**
 * @test    test_ejection_from_a_filling_halo
 * @brief   The segment needs more than the default retries, and with the run files' it is right
 *
 * Ejection starts at 0 with the empty central and meets its demand D once the hot gas holds D times
 * the wind's crossing time. For a longer step the error is a fixed fraction of the gas the step
 * ejects, so the retries shrink the step slowly until it is shorter than that. With this demand
 * about 50 of them are needed.
 */
int test_ejection_from_a_filling_halo(void) {
  TEST_ASSERT(expect_fatal(NULL, run_with_default_rejections, "cause rejection_budget",
                           "transfer 'ejection'") == 1,
              "the default retries should not be enough");

  struct FillingHalo result, reference;
  TEST_ASSERT(run_filling_halo(RUN_FILE_REJECTIONS, RATE_DEFAULT_RELATIVE_TOLERANCE,
                               RATE_DEFAULT_ABSOLUTE_TOLERANCE, &result) == 0,
              "start-up should succeed");
  TEST_ASSERT(run_filling_halo(RUN_FILE_REJECTIONS, 1.0e-7, 1.0e-10, &reference) == 0,
              "start-up should succeed");
  printf("  infall %.6g, ejected %.9e, at the tight tolerances %.9e\n", result.infall,
         result.ejected, reference.ejected);
  TEST_ASSERT(result.infall > 0.0 && reference.ejected > 0.0, "gas should enter and be ejected");
  TEST_ASSERT(reference.ejected < 1.0e-5 * result.infall, "the demand should be small");
  TEST_ASSERT(fabs(result.ejected - reference.ejected) <= 1.0e-3 * reference.ejected,
              "the ejected gas should agree with the tight tolerances");
  TEST_ASSERT(same_total(result.baryons_end, result.baryons_start + result.infall),
              "the baryons should grow by the infall");
  TEST_ASSERT(same_total(result.metals_end, result.metals_start), "the metals should be conserved");
  check_memory_leaks();
  return TEST_PASS;
}

int main(void) {
  initialize_error_handling(LOG_LEVEL_WARNING, NULL);
  printf("============================================================\n");
  printf("UNIT TEST: The Rate Laws Integrated Together\n");
  printf("============================================================\n");

  TEST_RUN(test_ejection_from_a_filling_halo);

  TEST_SUMMARY();

  return TEST_RESULT();
}
