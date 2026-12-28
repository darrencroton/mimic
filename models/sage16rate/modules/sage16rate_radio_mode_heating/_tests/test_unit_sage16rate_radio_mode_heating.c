/**
 * @file    test_unit_sage16rate_radio_mode_heating.c
 * @brief   Unit tests for the radio mode's accretion of hot gas
 *
 * Test cases:
 *   - test_emptied_hot_gas_leaves_no_metals: accretion that takes all the hot gas takes all of its
 *     metals too, out of the galaxy, and adds the gas to the black hole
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

/* Shared SAGE16RATE test fixture boilerplate (counters, config reset, parameters) */
#include "modules/_tests/sage_test_fixtures.h"

extern int sage16rate_radio_mode_heating_init(void);
extern int sage16rate_radio_mode_heating_process(struct ModuleContext *ctx, struct Halo *halos,
                                                 int ngal);

/**
 * @test    test_emptied_hot_gas_leaves_no_metals
 * @brief   Metals never stay behind in hot gas that has all been accreted
 *
 * Accretion is limited to what offsets the cooling, so it takes all the hot gas only when all of it
 * is cooling and a unit accreted heats no more than a unit. That needs a Vvir of 1.34e5 km/s, the
 * velocity equivalent of the accretion energy, which no halo has. The black hole of 1 (1e10 Msun/h)
 * could accrete thousands of times the hot gas. Each pair of gas and metals is one where taking
 * the metals' share by a plain subtraction leaves a small positive mass.
 */
int test_emptied_hot_gas_leaves_no_metals(void) {
  static const struct {
    double gas, metals;
  } rows[] = {{0.4, 0.0156}, {0.7, 0.0131}, {1.7, 0.0549}};

  reset_config();
  set_test_model_parameters();
  MimicConfig.Hubble_h = 0.73;
  MimicConfig.G = 43007.1;
  MimicConfig.UnitDensity_in_cgs = 6.77e-31;
  MimicConfig.UnitTime_in_s = 3.0857e19;
  MimicConfig.UnitEnergy_in_cgs = 1.989e53;
  TEST_ASSERT(sage16rate_radio_mode_heating_init() == 0, "init should succeed");

  for (size_t i = 0; i < sizeof(rows) / sizeof(rows[0]); i++) {
    TEST_ASSERT(plain_subtraction_leaves_metals(rows[i].gas, rows[i].metals),
                "the pair must round above zero");
    struct GalaxyData galaxy = {0};
    galaxy.HotGas = rows[i].gas;
    galaxy.MetalsHotGas = rows[i].metals;
    galaxy.CoolingGas = rows[i].gas;
    galaxy.Rcool = 1.0;
    galaxy.CoolingLambda = 1.0e-23;
    galaxy.BlackHoleMass = 1.0;
    galaxy.ColdGas = 2.0;
    galaxy.MetalsColdGas = 0.25;
    struct Halo halo = {.Type = 0, .dT = 0.5, .Vvir = 1.34e5, .galaxy = &galaxy};
    struct ModuleContext ctx = {0};
    ctx.num_substeps = 1;
    ctx.params = &MimicConfig;
    ctx.central_galaxy = &halo;

    TEST_ASSERT(sage16rate_radio_mode_heating_process(&ctx, &halo, 1) == 0,
                "process should succeed");
    TEST_ASSERT(galaxy.HotGas == 0.0, "the hot gas should be used up");
    TEST_ASSERT(galaxy.MetalsHotGas == 0.0, "no metals should stay without gas");
    TEST_ASSERT(galaxy.BlackHoleMass == 1.0 + rows[i].gas, "the black hole should gain the gas");
    TEST_ASSERT(live_metals(&halo, 1) == 0.25, "only the metals of the hot gas should leave");
  }
  return TEST_PASS;
}

int main(void) {
  initialize_error_handling(LOG_LEVEL_WARNING, NULL);
  printf("============================================================\n");
  printf("UNIT TEST: Radio Mode Accretion\n");
  printf("============================================================\n");

  TEST_RUN(test_emptied_hot_gas_leaves_no_metals);

  TEST_SUMMARY();

  return TEST_RESULT();
}
