/**
 * @file    test_unit_sage26rate_apply_metal_enrichment.c
 * @brief   Unit test of the gas that carries the disk's new metals
 *
 * test_yield_carriers: a satellite forms 1 of stars with a Yield of 0.25, a quarter of it leaving
 * the disk (FracZleaveDisk 0.25 and a central of no mass), so 0.1875 of new metals go to its cold
 * gas and 0.0625 to the reservoir the central's Regime names. Each takes them only as far as its
 * metal-free gas can carry them, the central's ejected gas is offered the rest, and what finds no
 * carrier is not made. Every value is a binary fraction, so each expectation is exact.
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

extern int sage26rate_apply_metal_enrichment_init(void);
extern int sage26rate_apply_metal_enrichment_process(struct ModuleContext *ctx, struct Halo *halos,
                                                     int ngal);
extern int sage26rate_apply_metal_enrichment_cleanup(void);

/** @test Carriers with room for all, for part and for none of the metals */
static int test_yield_carriers(void) {
  const struct {
    const char *name;
    double cold, metals_cold, gas, metals, ejected, metals_ejected; /* before */
    double metals_cold_out, metals_out, metals_ejected_out;         /* expected */
  } cases[] = {
      {"room for all", 1.0, 0.5, 2.0, 0.25, 1.0, 0.125, 0.6875, 0.3125, 0.125},
      {"cold gas with room for part", 1.0, 0.875, 2.0, 0.25, 1.0, 0.125, 1.0, 0.3125, 0.1875},
      {"central gas with room for part", 1.0, 0.5, 2.0, 1.96875, 1.0, 0.125, 0.6875, 2.0, 0.15625},
      {"cold gas that is all metals", 1.0, 1.0, 2.0, 0.25, 1.0, 0.125, 1.0, 0.3125, 0.3125},
      {"no central gas", 1.0, 0.5, 0.0, 0.0, 1.0, 0.125, 0.6875, 0.0, 0.1875},
      {"no cold gas", 0.0, 0.0, 2.0, 0.25, 1.0, 0.125, 0.0, 0.5, 0.125},
      {"no cold gas and no central gas", 0.0, 0.0, 0.0, 0.0, 1.0, 0.125, 0.0, 0.0, 0.375},
      {"ejected gas with room for part", 1.0, 1.0, 2.0, 2.0, 1.0, 0.875, 1.0, 2.0, 1.0},
      {"no carrier: all of the gas is metals", 1.0, 1.0, 2.0, 2.0, 1.0, 1.0, 1.0, 2.0, 1.0},
      {"no carrier: no gas", 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0},
  };
  reset_config();
  sage26rate_test_append_model_parameter("Yield", "0.25");
  sage26rate_test_append_model_parameter("FracZleaveDisk", "0.25");
  TEST_ASSERT(sage26rate_apply_metal_enrichment_init() == 0, "init succeeds");

  for (size_t run = 0; run < 2 * sizeof(cases) / sizeof(cases[0]); run++) {
    const size_t k = run / 2;
    const int regime = (int)(run % 2);
    char name[96];
    snprintf(name, sizeof(name), "%s, central Regime %d", cases[k].name, regime);
    struct GalaxyData gal, cen;
    memset(&gal, 0, sizeof(gal));
    memset(&cen, 0, sizeof(cen));
    gal.ColdGas = cases[k].cold;
    gal.MetalsColdGas = cases[k].metals_cold;
    gal.NewStellarMass = 1.0;
    gal.Regime = 1 - regime;
    cen.Regime = regime;
    *(regime == 0 ? &cen.CGMgas : &cen.HotGas) = cases[k].gas;
    *(regime == 0 ? &cen.MetalsCGMgas : &cen.MetalsHotGas) = cases[k].metals;
    cen.EjectedGas = cases[k].ejected;
    cen.MetalsEjectedGas = cases[k].metals_ejected;
    struct GalaxyData want_gal = gal, want_cen = cen;
    want_gal.NewStellarMass = 0.0;
    want_gal.MetalsColdGas = cases[k].metals_cold_out;
    *(regime == 0 ? &want_cen.MetalsCGMgas : &want_cen.MetalsHotGas) = cases[k].metals_out;
    want_cen.MetalsEjectedGas = cases[k].metals_ejected_out;
    struct Halo halo, central;
    memset(&halo, 0, sizeof(halo));
    memset(&central, 0, sizeof(central));
    halo.Type = 1;
    halo.dT = 0.1;
    halo.galaxy = &gal;
    central.galaxy = &cen;
    struct ModuleContext ctx;
    memset(&ctx, 0, sizeof(ctx));
    ctx.num_substeps = 1;
    ctx.params = &MimicConfig;
    ctx.central_galaxy = &central;

    CASE_ASSERT(sage26rate_apply_metal_enrichment_process(&ctx, &halo, 1) == 0, name,
                "the module runs");
    CASE_ASSERT(memcmp(&gal, &want_gal, sizeof(gal)) == 0, name,
                "the galaxy gains its share of the metals and nothing else");
    CASE_ASSERT(memcmp(&cen, &want_cen, sizeof(cen)) == 0, name,
                "the central gains the rest that its gas can carry and nothing else");
    CASE_ASSERT(tracers_within_parents(&gal) && tracers_within_parents(&cen), name,
                "no tracer is above its parent");
  }
  sage26rate_apply_metal_enrichment_cleanup();
  return TEST_PASS;
}

int main(void) {
  printf("============================================================\n");
  printf("UNIT TEST: sage26rate_apply_metal_enrichment\n");
  printf("============================================================\n");

  initialize_error_handling(LOG_LEVEL_WARNING, NULL);

  TEST_RUN(test_yield_carriers);

  TEST_SUMMARY();
  return TEST_RESULT();
}
