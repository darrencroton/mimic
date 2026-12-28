/**
 * @file    test_unit_sage16rate_apply_star_formation_supernova.c
 * @brief   Unit tests for the step that applies star formation and supernova feedback
 *
 * Test cases:
 *   - test_emptied_reservoirs_leave_no_metals: star formation, reheating and ejection that each
 *     take all the gas of a reservoir take all of its metals too, and hand them on whole
 */

#include "../../../../tests/framework/test_framework.h"
#include "core/module_interface.h"
#include "core/module_registry.h"
#include "include/globals.h"
#include "include/types.h"
#include "util/error.h"
#include "util/memory.h"

#include <math.h>
#include <stdio.h>
#include <string.h>

/* Shared SAGE16RATE test fixture boilerplate (counters, config reset) */
#include "modules/_tests/sage_test_fixtures.h"

extern int sage16rate_apply_star_formation_supernova_init(void);
extern int sage16rate_apply_star_formation_supernova_process(struct ModuleContext *ctx,
                                                             struct Halo *halos, int ngal);

/** Initialise the module with one parameter, RecycleFraction */
static int init_module(const char *recycle_fraction) {
  reset_config();
  MimicConfig.NumModelParams = 1;
  snprintf(MimicConfig.ModelParams[0].param_name, MAX_STRING_LEN, "RecycleFraction");
  snprintf(MimicConfig.ModelParams[0].value, MAX_STRING_LEN, "%s", recycle_fraction);
  return sage16rate_apply_star_formation_supernova_init();
}

/**
 * @test    test_emptied_reservoirs_leave_no_metals
 * @brief   Metals never stay behind in a reservoir whose gas has all gone
 *
 * A satellite forms stars beside its central. Each pair of gas and metals is one where taking the
 * metals' share by a plain subtraction leaves a small positive mass. With RecycleFraction 0 the
 * stars lock up all the cold gas. With RecycleFraction 1 they lock up none, and the reheating takes
 * it all. An ejection that asks for more than the hot gas takes all of that. The reservoir that
 * receives the gas starts empty, so it must end with exactly the gas and metals that left.
 */
int test_emptied_reservoirs_leave_no_metals(void) {
  static const struct {
    double gas, metals;
  } rows[] = {{0.4, 0.0156}, {0.7, 0.0131}, {1.7, 0.0549}};

  for (size_t i = 0; i < sizeof(rows) / sizeof(rows[0]); i++) {
    const double gas = rows[i].gas;
    const double metals = rows[i].metals;
    TEST_ASSERT(plain_subtraction_leaves_metals(gas, metals), "the pair must round above zero");

    for (int stage = 0; stage < 3; stage++) {
      struct GalaxyData central = {0};
      struct GalaxyData satellite = {0};
      struct Halo halos[2] = {{.Type = 0, .dT = 0.5, .galaxy = &central},
                              {.Type = 1, .dT = 0.5, .galaxy = &satellite}};
      struct ModuleContext ctx = {0};
      ctx.num_substeps = 1;
      ctx.params = &MimicConfig;
      ctx.central_galaxy = &halos[0];

      double *from[2];
      double *to[2];
      TEST_ASSERT(init_module(stage == 0 ? "0" : "1") == 0, "init should succeed");
      if (stage < 2) {
        satellite.ColdGas = gas;
        satellite.MetalsColdGas = metals;
        from[0] = &satellite.ColdGas;
        from[1] = &satellite.MetalsColdGas;
      } else {
        satellite.ColdGas = 1.0;
        central.HotGas = gas;
        central.MetalsHotGas = metals;
        from[0] = &central.HotGas;
        from[1] = &central.MetalsHotGas;
      }
      if (stage == 0) {
        satellite.NewStellarMass = gas;
        to[0] = &satellite.StellarMass;
        to[1] = &satellite.MetalsStellarMass;
      } else if (stage == 1) {
        satellite.NewStellarMass = 0.1 * gas;
        satellite.SupernovaReheatedMass = gas;
        to[0] = &central.HotGas;
        to[1] = &central.MetalsHotGas;
      } else {
        satellite.NewStellarMass = 0.1;
        satellite.SupernovaEjectedMass = 2.0 * gas;
        to[0] = &central.EjectedGas;
        to[1] = &central.MetalsEjectedGas;
      }
      const double baryons = live_baryons(halos, 2);

      TEST_ASSERT(sage16rate_apply_star_formation_supernova_process(&ctx, &halos[1], 1) == 0,
                  "process should succeed");
      TEST_ASSERT(*from[0] == 0.0, "the reservoir should be empty");
      TEST_ASSERT(*from[1] == 0.0, "no metals should stay without gas");
      TEST_ASSERT(*to[0] == gas && *to[1] == metals, "the gas and all its metals should arrive");
      TEST_ASSERT(live_metals(halos, 2) == metals, "the metals should be conserved");
      TEST_ASSERT(live_baryons(halos, 2) == baryons, "the baryons should be conserved");
    }
  }
  return TEST_PASS;
}

int main(void) {
  initialize_error_handling(LOG_LEVEL_ERROR, NULL);
  printf("============================================================\n");
  printf("UNIT TEST: Star Formation and Supernova Apply Step\n");
  printf("============================================================\n");

  TEST_RUN(test_emptied_reservoirs_leave_no_metals);

  TEST_SUMMARY();

  return TEST_RESULT();
}
