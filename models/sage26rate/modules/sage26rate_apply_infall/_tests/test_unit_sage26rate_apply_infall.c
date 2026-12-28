/**
 * @file    test_unit_sage26rate_apply_infall.c
 * @brief   Unit tests of the infall and of the reservoirs a mass loss empties
 *
 * test_gain_and_loss: the central of each Regime receives one substep's share. A gain is pristine
 * gas for the reservoir its Regime names. A loss takes the ejected gas first and then that
 * reservoir, each with its share of the metals; a reservoir it empties keeps no metals, though its
 * metals are chosen so that removing them at the reservoir's metallicity rounds above zero; and a
 * loss beyond both is dropped. The other hot-phase reservoir is never touched.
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

extern int sage26rate_apply_infall_process(struct ModuleContext *ctx, struct Halo *halos, int ngal);

/** @test Every sign and size of the share, for a central of either Regime */
static int test_gain_and_loss(void) {
  const double g = RESIDUE_GAS, m = RESIDUE_METALS;
  const struct {
    const char *name;
    double share;
    double ejected, metals_ejected, gas, metals; /* expected */
  } cases[] = {
      {"gain", 1.5, g, m, g + 1.5, m},
      {"no change", 0.0, g, m, g, m},
      {"loss of half the ejected gas", -0.5 * g, 0.5 * g, 0.5 * m, g, m},
      {"loss of exactly the ejected gas", -g, 0.0, 0.0, g, m},
      {"loss of the ejected gas and half the other", -1.5 * g, 0.0, 0.0, 0.5 * g, 0.5 * m},
      {"loss of exactly both", -2.0 * g, 0.0, 0.0, 0.0, 0.0},
      {"loss beyond both", -3.0 * g, 0.0, 0.0, 0.0, 0.0},
  };
  TEST_ASSERT(residue_rounds_above_zero(), "the metals must be ones a plain removal leaves behind");

  for (int regime = 0; regime < 2; regime++) {
    for (size_t k = 0; k < sizeof(cases) / sizeof(cases[0]); k++) {
      char name[96];
      snprintf(name, sizeof(name), "%s, Regime %d", cases[k].name, regime);
      struct GalaxyData gal;
      memset(&gal, 0, sizeof(gal));
      gal.Regime = regime;
      gal.EjectedGas = gal.HotGas = gal.CGMgas = g;
      gal.MetalsEjectedGas = gal.MetalsHotGas = gal.MetalsCGMgas = m;
      gal.InfallingGas = 2.0 * cases[k].share;
      struct Halo halo;
      memset(&halo, 0, sizeof(halo));
      halo.dT = 0.1;
      halo.galaxy = &gal;
      struct ModuleContext ctx;
      memset(&ctx, 0, sizeof(ctx));
      ctx.num_substeps = 2;
      ctx.params = &MimicConfig;
      ctx.central_galaxy = &halo;

      CASE_ASSERT(sage26rate_apply_infall_process(&ctx, &halo, 1) == 0, name, "the module runs");
      const double gas = regime == 0 ? gal.CGMgas : gal.HotGas;
      const double metals = regime == 0 ? gal.MetalsCGMgas : gal.MetalsHotGas;
      const double other_gas = regime == 0 ? gal.HotGas : gal.CGMgas;
      const double other_metals = regime == 0 ? gal.MetalsHotGas : gal.MetalsCGMgas;
      CASE_ASSERT(conserved(gal.EjectedGas, cases[k].ejected) &&
                      conserved(gal.MetalsEjectedGas, cases[k].metals_ejected),
                  name, "the ejected gas and its metals");
      CASE_ASSERT(conserved(gas, cases[k].gas) && conserved(metals, cases[k].metals), name,
                  "the selected gas and its metals");
      CASE_ASSERT(other_gas == g && other_metals == m, name, "the other reservoir is untouched");
    }
  }
  return TEST_PASS;
}

int main(void) {
  printf("============================================================\n");
  printf("UNIT TEST: sage26rate_apply_infall\n");
  printf("============================================================\n");

  initialize_error_handling(LOG_LEVEL_WARNING, NULL);

  TEST_RUN(test_gain_and_loss);

  TEST_SUMMARY();
  return TEST_RESULT();
}
