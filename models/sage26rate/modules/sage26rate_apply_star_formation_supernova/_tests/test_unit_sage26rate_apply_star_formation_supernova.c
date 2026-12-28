/**
 * @file    test_unit_sage26rate_apply_star_formation_supernova.c
 * @brief   Unit test of the reservoirs that star formation and supernovae empty
 *
 * test_commits_empty_reservoirs: the stars lock up all the cold gas, the reheating takes all that
 * the stars leave, and the ejection takes all of the central's hot-phase gas. Each time all of the
 * metals leave with the gas, though they are chosen so that removing them at the gas's metallicity
 * rounds above zero, and none are lost. A fourth case takes part of each reservoir.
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

extern int sage26rate_apply_star_formation_supernova_init(void);
extern int sage26rate_apply_star_formation_supernova_process(struct ModuleContext *ctx,
                                                             struct Halo *halos, int ngal);
extern int sage26rate_apply_star_formation_supernova_cleanup(void);

/** @test A satellite's transport fields committed, for a central of either Regime */
static int test_commits_empty_reservoirs(void) {
  const struct {
    const char *name;
    const char *recycle_fraction;
    double stars, reheated, ejected;
    int empties_cold, empties_selected;
  } cases[] = {
      {"the stars lock up all the cold gas", "0.0", RESIDUE_GAS, 0.0, 0.0, 1, 0},
      {"the reheating takes the cold gas", "0.43", 0.0, RESIDUE_GAS, 0.0, 1, 0},
      {"the ejection takes the central's gas", "0.43", 0.0, 0.0, 100.0, 0, 1},
      {"part of each", "0.43", 0.5, 0.75, 1.0, 0, 0},
  };
  TEST_ASSERT(residue_rounds_above_zero(), "the metals must be ones a plain removal leaves behind");

  for (size_t run = 0; run < 2 * sizeof(cases) / sizeof(cases[0]); run++) {
    const size_t k = run / 2;
    const int regime = (int)(run % 2);
    char name[96];
    snprintf(name, sizeof(name), "%s, central Regime %d", cases[k].name, regime);
    init_memory_system(0);
    reset_config();
    sage26rate_test_append_model_parameter("RecycleFraction", cases[k].recycle_fraction);
    test_phase_add("galaxy_physics", "sage26rate_calculate_supernova_feedback",
                   PROCESSING_MODE_BY_GALAXY);
    test_phase_add("galaxy_physics", "sage26rate_apply_star_formation_supernova",
                   PROCESSING_MODE_BY_GALAXY);
    CASE_ASSERT(sage26rate_apply_star_formation_supernova_init() == 0, name, "init succeeds");

    struct GalaxyData gal[2];
    struct Halo halos[2];
    memset(gal, 0, sizeof(gal));
    memset(halos, 0, sizeof(halos));
    for (int i = 0; i < 2; i++) {
      halos[i].Type = i;
      halos[i].dT = 0.1;
      halos[i].galaxy = &gal[i];
    }
    gal[0].Regime = regime;
    gal[0].HotGas = gal[0].CGMgas = RESIDUE_GAS;
    gal[0].MetalsHotGas = gal[0].MetalsCGMgas = RESIDUE_METALS;
    gal[1].ColdGas = RESIDUE_GAS;
    gal[1].MetalsColdGas = RESIDUE_METALS;
    gal[1].NewStellarMass = cases[k].stars;
    gal[1].SupernovaReheatedMass = cases[k].reheated;
    gal[1].SupernovaEjectedMass = cases[k].ejected;
    struct ModuleContext ctx;
    memset(&ctx, 0, sizeof(ctx));
    ctx.snapshot_number = MIMIC_SNAPSHOT_ARRAY_LENGTH - 1;
    ctx.num_substeps = 1;
    ctx.params = &MimicConfig;
    ctx.central_galaxy = &halos[0];

    const double baryons = group_baryons(halos, 2);
    const double metals = group_metals(halos, 2);
    CASE_ASSERT(sage26rate_apply_star_formation_supernova_process(&ctx, &halos[1], 1) == 0, name,
                "the module runs");
    const double selected_gas = regime == 0 ? gal[0].CGMgas : gal[0].HotGas;
    const double selected_metals = regime == 0 ? gal[0].MetalsCGMgas : gal[0].MetalsHotGas;
    CASE_ASSERT((gal[1].ColdGas == 0.0) == cases[k].empties_cold &&
                    (gal[1].MetalsColdGas == 0.0) == cases[k].empties_cold,
                name, "the cold gas is emptied of gas and metals together");
    CASE_ASSERT((selected_gas == 0.0) == cases[k].empties_selected &&
                    (selected_metals == 0.0) == cases[k].empties_selected,
                name, "the central's selected gas is emptied of gas and metals together");
    CASE_ASSERT(conserved(group_baryons(halos, 2), baryons), name, "no baryons are lost");
    CASE_ASSERT(conserved(group_metals(halos, 2), metals), name, "no metals are lost");
    CASE_ASSERT(tracers_within_parents(&gal[0]) && tracers_within_parents(&gal[1]), name,
                "no tracer is above its parent");
    sage26rate_apply_star_formation_supernova_cleanup();
    test_free_substep_phases();
    check_memory_leaks();
  }
  return TEST_PASS;
}

int main(void) {
  printf("============================================================\n");
  printf("UNIT TEST: sage26rate_apply_star_formation_supernova\n");
  printf("============================================================\n");

  initialize_error_handling(LOG_LEVEL_WARNING, NULL);

  TEST_RUN(test_commits_empty_reservoirs);

  TEST_SUMMARY();
  return TEST_RESULT();
}
