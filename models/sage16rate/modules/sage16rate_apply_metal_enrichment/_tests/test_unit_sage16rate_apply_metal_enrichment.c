/**
 * @file    test_unit_sage16rate_apply_metal_enrichment.c
 * @brief   Unit tests for the stepped metal yield of disc star formation
 *
 * 2 stars at a Yield of 0.03 give 0.06 of metals. The central's Mvir is 0, so the share that leaves
 * the disc is FracZleaveDisk itself, 0.3: 0.042 for the cold gas and 0.018 for the central's hot
 * gas. When the cold gas is used up all 0.06 goes to the hot gas.
 *
 * Test cases:
 *   - test_yield_needs_a_carrier: where the yield goes when the gas can carry all of it, part of it
 *     or none, against hand-worked masses; no tracer ends above its gas
 *   - test_yield_of_the_central_itself: the central's own cold and hot gas take the two shares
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

extern int sage16rate_apply_metal_enrichment_init(void);
extern int sage16rate_apply_metal_enrichment_process(struct ModuleContext *ctx, struct Halo *halos,
                                                     int ngal);

static int init_module(void) {
  reset_config();
  set_test_model_parameters(); /* Yield 0.03, FracZleaveDisk 0.3 */
  return sage16rate_apply_metal_enrichment_init();
}

int test_yield_needs_a_carrier(void) {
  static const struct {
    const char *name;
    double cold, metals_cold;                    /* of the satellite */
    double hot, metals_hot;                      /* of the central */
    double ejected, metals_ejected;              /* of the central */
    double cold_after, hot_after, ejected_after; /* metals */
  } rows[] = {
      {"both carry their share", 5.0, 1.0, 4.0, 0.5, 2.0, 0.1, 1.042, 0.518, 0.1},
      {"no cold gas left: all to the hot gas", 0.0, 0.0, 4.0, 0.5, 2.0, 0.1, 0.0, 0.56, 0.1},
      {"the cold gas carries 0.01, the rest is ejected", 1.0, 0.99, 4.0, 0.5, 2.0, 0.1, 1.0, 0.518,
       0.132},
      {"the hot gas carries 0.01, the rest is ejected", 5.0, 1.0, 0.5, 0.49, 2.0, 0.1, 1.042, 0.5,
       0.108},
      {"no cold gas, the hot gas carries part", 0.0, 0.0, 0.02, 0.0, 2.0, 0.1, 0.0, 0.02, 0.14},
      {"the hot gas is empty: its share is ejected", 5.0, 1.0, 0.0, 0.0, 2.0, 0.1, 1.042, 0.0,
       0.118},
      {"no cold or hot gas: all is ejected", 0.0, 0.0, 0.0, 0.0, 2.0, 0.1, 0.0, 0.0, 0.16},
      {"the ejected gas carries part, the rest is not made", 0.0, 0.0, 0.0, 0.0, 0.05, 0.03, 0.0,
       0.0, 0.05},
      {"no carrier anywhere: no metal is made", 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0},
  };
  TEST_ASSERT(init_module() == 0, "init should succeed");

  for (size_t i = 0; i < sizeof(rows) / sizeof(rows[0]); i++) {
    struct GalaxyData central = {0};
    struct GalaxyData satellite = {0};
    satellite.ColdGas = rows[i].cold;
    satellite.MetalsColdGas = rows[i].metals_cold;
    satellite.NewStellarMass = 2.0;
    central.HotGas = rows[i].hot;
    central.MetalsHotGas = rows[i].metals_hot;
    central.EjectedGas = rows[i].ejected;
    central.MetalsEjectedGas = rows[i].metals_ejected;
    struct Halo halos[2] = {{.Type = 0, .galaxy = &central}, {.Type = 1, .galaxy = &satellite}};
    const double baryons = live_baryons(halos, 2);
    struct ModuleContext ctx = {0};
    ctx.num_substeps = 1;
    ctx.params = &MimicConfig;
    ctx.central_galaxy = &halos[0];

    TEST_ASSERT(sage16rate_apply_metal_enrichment_process(&ctx, &halos[1], 1) == 0, rows[i].name);
    TEST_ASSERT(fabs(satellite.MetalsColdGas - rows[i].cold_after) <= 1e-15, rows[i].name);
    TEST_ASSERT(fabs(central.MetalsHotGas - rows[i].hot_after) <= 1e-15, rows[i].name);
    TEST_ASSERT(fabs(central.MetalsEjectedGas - rows[i].ejected_after) <= 1e-15, rows[i].name);
    TEST_ASSERT(tracers_within_parents(&central) && tracers_within_parents(&satellite),
                "no tracer may exceed its gas");
    TEST_ASSERT(live_baryons(halos, 2) == baryons, "the yield must not change the baryons");
    TEST_ASSERT(satellite.NewStellarMass == 0.0, "the stars must be consumed");
  }
  return TEST_PASS;
}

int test_yield_of_the_central_itself(void) {
  TEST_ASSERT(init_module() == 0, "init should succeed");
  struct GalaxyData central = {0};
  central.ColdGas = 5.0;
  central.HotGas = 4.0;
  central.NewStellarMass = 2.0;
  struct Halo halo = {.Type = 0, .galaxy = &central};
  struct ModuleContext ctx = {0};
  ctx.num_substeps = 1;
  ctx.params = &MimicConfig;
  ctx.central_galaxy = &halo;

  TEST_ASSERT(sage16rate_apply_metal_enrichment_process(&ctx, &halo, 1) == 0,
              "process should succeed");
  TEST_ASSERT(fabs(central.MetalsColdGas - 0.042) <= 1e-15, "the disc keeps 0.042");
  TEST_ASSERT(fabs(central.MetalsHotGas - 0.018) <= 1e-15, "the hot gas receives 0.018");
  return TEST_PASS;
}

int main(void) {
  initialize_error_handling(LOG_LEVEL_WARNING, NULL);
  printf("============================================================\n");
  printf("UNIT TEST: Metal Yield of Disc Star Formation\n");
  printf("============================================================\n");

  TEST_RUN(test_yield_needs_a_carrier);
  TEST_RUN(test_yield_of_the_central_itself);

  TEST_SUMMARY();

  return TEST_RESULT();
}
