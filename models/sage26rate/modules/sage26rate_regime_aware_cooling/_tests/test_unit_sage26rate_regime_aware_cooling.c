/**
 * @file    test_unit_sage26rate_regime_aware_cooling.c
 * @brief   Unit test of the hot-phase reservoirs that cooling empties
 *
 * test_cooling_takes_all_the_gas: over an interval far longer than any cooling time the CGM and the
 * hot gas cool entirely, with all of their metals, though these are chosen so that removing them at
 * the gas's metallicity rounds above zero. With a black hole, the radio mode first takes its share
 * of the hot gas and of the metals in it. A short interval cools part of each reservoir at its
 * metallicity.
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

#include "modules/_tests/conservation_fixture.h"
#include "modules/_tests/sage_test_fixtures.h"

extern int sage26rate_regime_aware_cooling_init(void);
extern int sage26rate_regime_aware_cooling_process(struct ModuleContext *ctx, struct Halo *halos,
                                                   int ngal);
extern int sage26rate_regime_aware_cooling_cleanup(void);

static int init_module(void) {
  init_memory_system(0);
  reset_config();
  MimicConfig.Omega = 0.25;
  MimicConfig.OmegaLambda = 0.75;
  MimicConfig.Hubble_h = 0.73;
  MimicConfig.G = 43.0071;
  MimicConfig.Snaplistlen = 64;
  MimicConfig.UnitLength_in_cm = 3.08568e24;
  MimicConfig.UnitMass_in_g = 1.989e43;
  MimicConfig.UnitVelocity_in_cm_per_s = 1.0e5;
  MimicConfig.UnitTime_in_s = 3.08568e19;
  MimicConfig.UnitDensity_in_cgs = 1.989e43 / pow(3.08568e24, 3.0);
  MimicConfig.UnitEnergy_in_cgs = 1.989e53;
  sage26rate_test_append_model_parameter("MShockMsun", "6.0e11");
  sage26rate_test_append_model_parameter("RadioModeEfficiency", "0.0584");
  test_pre_timestep_add("sage26rate_determine_regime", PROCESSING_MODE_FULL_HALO);
  test_phase_add("galaxy_physics", "sage26rate_regime_aware_cooling", PROCESSING_MODE_BY_GALAXY);
  return sage26rate_regime_aware_cooling_init();
}

/** @test Both Regimes, both reservoirs filled, without and with a black hole */
static int test_cooling_takes_all_the_gas(void) {
  const struct {
    const char *name;
    int regime;
    double black_hole;
    double interval;
    int cools_hot; /* the CGM Regime leaves the hot gas alone */
    int empties;
  } cases[] = {
      {"CGM Regime, long interval", 0, 0.0, 1.0e3, 0, 1},
      {"hot Regime, long interval", 1, 0.0, 1.0e3, 1, 1},
      {"hot Regime, long interval, black hole", 1, 0.01, 1.0e3, 1, 1},
      {"CGM Regime, short interval", 0, 0.0, 1.0e-6, 0, 0},
      {"hot Regime, short interval, black hole", 1, 0.01, 1.0e-6, 1, 0},
  };
  TEST_ASSERT(residue_rounds_above_zero(), "the metals must be ones a plain removal leaves behind");
  TEST_ASSERT(init_module() == 0, "init succeeds");

  for (size_t k = 0; k < sizeof(cases) / sizeof(cases[0]); k++) {
    const char *name = cases[k].name;
    struct GalaxyData gal;
    memset(&gal, 0, sizeof(gal));
    gal.Regime = cases[k].regime;
    gal.HotGas = gal.CGMgas = RESIDUE_GAS;
    gal.MetalsHotGas = gal.MetalsCGMgas = RESIDUE_METALS;
    gal.BlackHoleMass = cases[k].black_hole;
    struct Halo halo;
    memset(&halo, 0, sizeof(halo));
    halo.Mvir = 100.0;
    halo.Rvir = 0.2;
    halo.Vvir = 150.0;
    halo.dT = cases[k].interval;
    halo.galaxy = &gal;
    struct ModuleContext ctx;
    memset(&ctx, 0, sizeof(ctx));
    ctx.snapshot_number = 63;
    ctx.num_substeps = 1;
    ctx.params = &MimicConfig;
    ctx.central_galaxy = &halo;

    CASE_ASSERT(sage26rate_regime_aware_cooling_process(&ctx, &halo, 1) == 0, name,
                "the module runs");
    const double accreted = gal.BlackHoleMass - cases[k].black_hole;
    CASE_ASSERT((accreted > 0.0) == (cases[k].black_hole > 0.0), name, "the radio mode accretes");
    if (cases[k].empties) {
      CASE_ASSERT(gal.CGMgas == 0.0 && gal.MetalsCGMgas == 0.0, name,
                  "the emptied CGM holds no metals");
      CASE_ASSERT(!cases[k].cools_hot || (gal.HotGas == 0.0 && gal.MetalsHotGas == 0.0), name,
                  "the emptied hot gas holds no metals");
    } else {
      CASE_ASSERT(gal.ColdGas > 0.0 && gal.CGMgas > 0.0 && gal.HotGas > 0.0, name,
                  "part of the gas cools");
      CASE_ASSERT(conserved(gal.MetalsCGMgas * RESIDUE_GAS, gal.CGMgas * RESIDUE_METALS) &&
                      conserved(gal.MetalsHotGas * RESIDUE_GAS, gal.HotGas * RESIDUE_METALS),
                  name, "each reservoir keeps its metallicity");
    }
    CASE_ASSERT(cases[k].cools_hot ||
                    (gal.HotGas == RESIDUE_GAS && gal.MetalsHotGas == RESIDUE_METALS),
                name, "the CGM Regime leaves the hot gas alone");
    CASE_ASSERT(conserved(gal.ColdGas + gal.CGMgas + gal.HotGas + accreted, 2.0 * RESIDUE_GAS),
                name, "no gas is lost");
    CASE_ASSERT(conserved(gal.MetalsColdGas + gal.MetalsCGMgas + gal.MetalsHotGas +
                              accreted * RESIDUE_METALS / RESIDUE_GAS,
                          2.0 * RESIDUE_METALS),
                name, "no metals are lost but those the black hole took");
    CASE_ASSERT(tracers_within_parents(&gal), name, "no tracer is above its parent");
  }
  sage26rate_regime_aware_cooling_cleanup();
  test_free_pre_timestep();
  test_free_substep_phases();
  check_memory_leaks();
  return TEST_PASS;
}

int main(void) {
  printf("============================================================\n");
  printf("UNIT TEST: sage26rate_regime_aware_cooling\n");
  printf("============================================================\n");

  initialize_error_handling(LOG_LEVEL_WARNING, NULL);

  TEST_RUN(test_cooling_takes_all_the_gas);

  TEST_SUMMARY();
  return TEST_RESULT();
}
