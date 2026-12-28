/**
 * @file    test_unit_sage26rate_satellite_stripping.c
 * @brief   Unit test of the gas a satellite loses to its central
 *
 * test_part_and_all_of_the_gas: a satellite without a dynamical time (Rvir 0) loses its whole
 * baryon excess, part of its gas or all of it, from the reservoir its own Regime names to the one
 * the central's names. The metals follow the gas; all of them when it all leaves, though they are
 * chosen so that removing them at the gas's metallicity rounds above zero.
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

extern int sage26rate_satellite_stripping_init(void);
extern int sage26rate_satellite_stripping_process(struct ModuleContext *ctx, struct Halo *halos,
                                                  int ngal);
extern int sage26rate_satellite_stripping_cleanup(void);

/** @test The four pairs of Regimes, with an excess of half the gas, of all of it and of more */
static int test_part_and_all_of_the_gas(void) {
  const double excess[] = {0.5 * RESIDUE_GAS, RESIDUE_GAS, 2.0 * RESIDUE_GAS};
  TEST_ASSERT(residue_rounds_above_zero(), "the metals must be ones a plain removal leaves behind");
  reset_config();
  sage26rate_test_append_model_parameter("GlobalBaryonFraction", "0.17");
  TEST_ASSERT(sage26rate_satellite_stripping_init() == 0, "init succeeds");

  for (int run = 0; run < 12; run++) {
    const int sat_regime = run % 2, cen_regime = (run / 2) % 2, k = run / 4;
    char name[96];
    snprintf(name, sizeof(name), "excess %g of the gas, satellite Regime %d, central Regime %d",
             excess[k] / RESIDUE_GAS, sat_regime, cen_regime);
    struct GalaxyData sat, cen;
    memset(&sat, 0, sizeof(sat));
    memset(&cen, 0, sizeof(cen));
    sat.Regime = sat_regime;
    cen.Regime = cen_regime;
    double *const sat_gas = sat_regime == 0 ? &sat.CGMgas : &sat.HotGas;
    double *const sat_metals = sat_regime == 0 ? &sat.MetalsCGMgas : &sat.MetalsHotGas;
    const double *const cen_gas = cen_regime == 0 ? &cen.CGMgas : &cen.HotGas;
    const double *const cen_metals = cen_regime == 0 ? &cen.MetalsCGMgas : &cen.MetalsHotGas;
    *sat_gas = RESIDUE_GAS;
    *sat_metals = RESIDUE_METALS;
    /* With no halo mass every baryon is excess, so the stars bring it to the amount wanted; an
     * excess of half the gas takes a halo that may keep the other half */
    sat.StellarMass = fmax(excess[k] - RESIDUE_GAS, 0.0);
    sat.HaloBaryonFraction = k == 0 ? 0.5 * RESIDUE_GAS : 0.0;
    struct Halo halo, central;
    memset(&halo, 0, sizeof(halo));
    memset(&central, 0, sizeof(central));
    halo.Type = 1;
    halo.Mvir = 1.0;
    halo.dT = 0.1;
    halo.galaxy = &sat;
    central.galaxy = &cen;
    struct ModuleContext ctx;
    memset(&ctx, 0, sizeof(ctx));
    ctx.num_substeps = 1;
    ctx.params = &MimicConfig;
    ctx.central_galaxy = &central;

    CASE_ASSERT(sage26rate_satellite_stripping_process(&ctx, &halo, 1) == 0, name,
                "the module runs");
    if (k == 0) {
      CASE_ASSERT(conserved(*sat_gas, 0.5 * RESIDUE_GAS) &&
                      conserved(*sat_metals, 0.5 * RESIDUE_METALS),
                  name, "half of the gas and of its metals leave");
      CASE_ASSERT(conserved(*cen_gas + *sat_gas, RESIDUE_GAS) &&
                      conserved(*cen_metals + *sat_metals, RESIDUE_METALS),
                  name, "nothing is lost");
    } else {
      CASE_ASSERT(*sat_gas == 0.0 && *sat_metals == 0.0, name,
                  "the emptied reservoir holds no metals");
      CASE_ASSERT(*cen_gas == RESIDUE_GAS && *cen_metals == RESIDUE_METALS, name,
                  "all of its gas and metals arrive");
    }
    CASE_ASSERT(tracers_within_parents(&sat) && tracers_within_parents(&cen), name,
                "no tracer is above its parent");
  }
  sage26rate_satellite_stripping_cleanup();
  return TEST_PASS;
}

int main(void) {
  printf("============================================================\n");
  printf("UNIT TEST: sage26rate_satellite_stripping\n");
  printf("============================================================\n");

  initialize_error_handling(LOG_LEVEL_WARNING, NULL);

  TEST_RUN(test_part_and_all_of_the_gas);

  TEST_SUMMARY();
  return TEST_RESULT();
}
