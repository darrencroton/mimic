/**
 * @file    test_unit_sage26rate_reincorporation.c
 * @brief   Unit test of the ejected gas a central takes back
 *
 * test_part_and_all_of_the_ejected_gas: a central above the critical velocity takes back part of
 * its ejected gas in a short substep and all of it in a long one, into the reservoir its Regime
 * names. The metals follow the gas; all of them when it all leaves, though they are chosen so that
 * removing them at the ejected gas's metallicity rounds above zero.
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

extern int sage26rate_reincorporation_init(void);
extern int sage26rate_reincorporation_process(struct ModuleContext *ctx, struct Halo *halos,
                                              int ngal);
extern int sage26rate_reincorporation_cleanup(void);

/** @test With Vcrit 177.265 km/s and Vvir twice that, the rate is the ejected gas over Rvir / Vvir
 */
static int test_part_and_all_of_the_ejected_gas(void) {
  const double vvir = 354.53, rvir = 0.5;
  const double fractions[] = {0.25, 1.0, 50.0}; /* of the ejected gas, before the cap */
  TEST_ASSERT(residue_rounds_above_zero(), "the metals must be ones a plain removal leaves behind");
  reset_config();
  sage26rate_test_append_model_parameter("ReIncorporationFactor", "0.5");
  TEST_ASSERT(sage26rate_reincorporation_init() == 0, "init succeeds");

  for (int regime = 0; regime < 2; regime++) {
    for (int k = 0; k < 3; k++) {
      char name[96];
      snprintf(name, sizeof(name), "%g of the ejected gas, Regime %d", fractions[k], regime);
      struct GalaxyData gal;
      memset(&gal, 0, sizeof(gal));
      gal.Regime = regime;
      gal.EjectedGas = RESIDUE_GAS;
      gal.MetalsEjectedGas = RESIDUE_METALS;
      struct Halo halo;
      memset(&halo, 0, sizeof(halo));
      halo.Vvir = vvir;
      halo.Rvir = rvir;
      halo.dT = fractions[k] * rvir / vvir;
      halo.galaxy = &gal;
      struct ModuleContext ctx;
      memset(&ctx, 0, sizeof(ctx));
      ctx.num_substeps = 1;
      ctx.params = &MimicConfig;
      ctx.central_galaxy = &halo;

      CASE_ASSERT(sage26rate_reincorporation_process(&ctx, &halo, 1) == 0, name, "the module runs");
      const double gas = regime == 0 ? gal.CGMgas : gal.HotGas;
      const double metals = regime == 0 ? gal.MetalsCGMgas : gal.MetalsHotGas;
      if (k == 2) {
        CASE_ASSERT(gal.EjectedGas == 0.0 && gal.MetalsEjectedGas == 0.0, name,
                    "the emptied reservoir holds no metals");
        CASE_ASSERT(gas == RESIDUE_GAS && metals == RESIDUE_METALS, name,
                    "all of its gas and metals arrive");
      } else {
        /* The float Vvir of the module moves the amount by up to 1e-7 of itself */
        CASE_ASSERT(fabs(gas - fractions[k] * RESIDUE_GAS) <= 1e-6 * RESIDUE_GAS, name,
                    "the amount follows the rate");
        CASE_ASSERT(conserved(metals * RESIDUE_GAS, gas * RESIDUE_METALS), name,
                    "the metals leave at the ejected gas's metallicity");
      }
      CASE_ASSERT(conserved(gas + gal.EjectedGas, RESIDUE_GAS) &&
                      conserved(metals + gal.MetalsEjectedGas, RESIDUE_METALS),
                  name, "nothing is lost");
      CASE_ASSERT(tracers_within_parents(&gal), name, "no tracer is above its parent");
    }
  }
  sage26rate_reincorporation_cleanup();
  return TEST_PASS;
}

int main(void) {
  printf("============================================================\n");
  printf("UNIT TEST: sage26rate_reincorporation\n");
  printf("============================================================\n");

  initialize_error_handling(LOG_LEVEL_WARNING, NULL);

  TEST_RUN(test_part_and_all_of_the_ejected_gas);

  TEST_SUMMARY();
  return TEST_RESULT();
}
