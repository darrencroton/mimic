/**
 * @file    test_unit_sage26rate_ffb_star_formation.c
 * @brief   Unit tests of the feedback-free burst's emptied reservoirs and of its yield's carriers
 *
 * A satellite in the burst regime forms stars from its cold gas at 0.2 of it per dynamical time,
 * which at Vvir 60 km/s and redshift 0 (a FIRE scaling of 1) is 1.0e-3 in code units.
 *
 * Test cases:
 *   - test_burst_empties_reservoirs: with nothing recycled a long substep locks up all the cold
 * gas, and the supernovae eject all of the central's hot-phase gas; or a strong reheating takes the
 *     cold gas the stars leave. All of the metals leave with the gas, though they are chosen so
 * that removing them at the gas's metallicity rounds above zero, and none are lost
 *   - test_yield_carriers: the new metals fill the cold gas, the reservoir the central's Regime
 *     names and then the central's ejected gas, each only as far as its metal-free gas can carry
 *     them, and what finds no carrier is not made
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

extern int sage26rate_ffb_star_formation_init(void);
extern int sage26rate_ffb_star_formation_process(struct ModuleContext *ctx, struct Halo *halos,
                                                 int ngal);
extern int sage26rate_ffb_star_formation_cleanup(void);

#define DYNAMICAL_TIME 1.0e-3

/** @brief Initialise the module in the run files' placement; `overrides` replaces parameters */
static int init_module(const char *const (*overrides)[2], const size_t n_overrides) {
  init_memory_system(0);
  reset_config();
  MimicConfig.UnitMass_in_g = 1.989e43;
  MimicConfig.UnitEnergy_in_cgs = 1.989e53;
  MimicConfig.Hubble_h = 0.73;
  MimicConfig.Snaplistlen = MIMIC_SNAPSHOT_ARRAY_LENGTH;
  sage26rate_test_load_run_file_parameters(overrides, n_overrides);
  test_pre_timestep_add("sage26rate_determine_ffb_regime", PROCESSING_MODE_FULL_HALO);
  test_phase_add("galaxy_physics", "sage26rate_ffb_star_formation", PROCESSING_MODE_BY_GALAXY);
  test_phase_add("galaxy_physics", "sage26rate_calculate_star_formation",
                 PROCESSING_MODE_BY_GALAXY);
  return sage26rate_ffb_star_formation_init();
}

static void cleanup_module(void) {
  sage26rate_ffb_star_formation_cleanup();
  test_free_pre_timestep();
  test_free_substep_phases();
  check_memory_leaks();
}

/** @brief A central of the given Regime (row 0) and a bursting satellite of the other (row 1) */
static void build_group(struct Halo halos[2], struct GalaxyData gal[2], struct ModuleContext *ctx,
                        const int regime, const double dt) {
  memset(halos, 0, 2 * sizeof(halos[0]));
  memset(gal, 0, 2 * sizeof(gal[0]));
  memset(ctx, 0, sizeof(*ctx));
  for (int i = 0; i < 2; i++) {
    halos[i].Type = i;
    halos[i].dT = dt;
    halos[i].Vvir = 60.0;
    halos[i].galaxy = &gal[i];
  }
  gal[0].Regime = regime;
  gal[1].Regime = 1 - regime;
  gal[1].FFBRegime = 1;
  gal[1].DiskScaleRadius = (float)(DYNAMICAL_TIME * 60.0 / 3.0);
  ctx->snapshot_number = MIMIC_SNAPSHOT_ARRAY_LENGTH - 1;
  ctx->num_substeps = 1;
  ctx->params = &MimicConfig;
  ctx->central_galaxy = &halos[0];
}

/** @test The cold gas emptied by stars or by reheating, the central's by the ejection */
static int test_burst_empties_reservoirs(void) {
  const struct {
    const char *name;
    const char *recycle_fraction, *reheating, *ejection;
    int empties_selected;
  } cases[] = {
      {"stars and ejection", "0.0", "0.0", "0.3", 1},
      {"reheating", "0.43", "2.9", "0.0", 0},
  };
  TEST_ASSERT(residue_rounds_above_zero(), "the metals must be ones a plain removal leaves behind");
  for (size_t run = 0; run < 2 * sizeof(cases) / sizeof(cases[0]); run++) {
    const size_t k = run / 2;
    const int regime = (int)(run % 2);
    char name[96];
    snprintf(name, sizeof(name), "%s, central Regime %d", cases[k].name, regime);
    const char *const overrides[][2] = {{"RecycleFraction", cases[k].recycle_fraction},
                                        {"FeedbackReheatingEpsilon", cases[k].reheating},
                                        {"FeedbackEjectionEfficiency", cases[k].ejection},
                                        {"Yield", "0.0"}};
    CASE_ASSERT(init_module(overrides, 4) == 0, name, "init succeeds");
    struct Halo halos[2];
    struct GalaxyData gal[2];
    struct ModuleContext ctx;
    build_group(halos, gal, &ctx, regime, 100.0 * DYNAMICAL_TIME);
    gal[0].HotGas = gal[0].CGMgas = RESIDUE_GAS;
    gal[0].MetalsHotGas = gal[0].MetalsCGMgas = RESIDUE_METALS;
    gal[1].ColdGas = RESIDUE_GAS;
    gal[1].MetalsColdGas = RESIDUE_METALS;
    const double baryons = group_baryons(halos, 2);
    const double metals = group_metals(halos, 2);

    CASE_ASSERT(sage26rate_ffb_star_formation_process(&ctx, &halos[1], 1) == 0, name,
                "the module runs");
    CASE_ASSERT(gal[1].StellarMass > 0.0, name, "the burst forms stars");
    CASE_ASSERT(gal[1].ColdGas == 0.0 && gal[1].MetalsColdGas == 0.0, name,
                "the emptied cold gas holds no metals");
    const double selected_gas = regime == 0 ? gal[0].CGMgas : gal[0].HotGas;
    const double selected_metals = regime == 0 ? gal[0].MetalsCGMgas : gal[0].MetalsHotGas;
    CASE_ASSERT((selected_gas == 0.0) == cases[k].empties_selected &&
                    (selected_metals == 0.0) == cases[k].empties_selected,
                name, "the ejection leaves no metals in the gas it empties");
    CASE_ASSERT(conserved(group_baryons(halos, 2), baryons), name, "no baryons are lost");
    CASE_ASSERT(conserved(group_metals(halos, 2), metals), name, "no metals are lost");
    CASE_ASSERT(tracers_within_parents(&gal[0]) && tracers_within_parents(&gal[1]), name,
                "no tracer is above its parent");
    cleanup_module();
  }
  return TEST_PASS;
}

/**
 * @test The same yield offered to gas with room for all, for part and for none of it
 *
 * No feedback, half of the stars recycled, a Yield of 0.5 and a quarter of it leaving the disk.
 * From 1 of cold gas the substep of 2.5 dynamical times forms 0.5 of stars and locks 0.25, so 0.75
 * of cold gas is left at its first metallicity, and 0.1875 of new metals go to it and 0.0625 to the
 * central. The float disk radius moves the stars, and so each amount, by up to 1e-7 of itself.
 */
static int test_yield_carriers(void) {
  const struct {
    const char *name;
    double metals_cold, gas, metals, ejected, metals_ejected; /* before */
    double metals_cold_out, metals_out, metals_ejected_out;   /* expected */
    double made;
  } cases[] = {
      {"room for all", 0.25, 2.0, 0.25, 1.0, 0.125, 0.375, 0.3125, 0.125, 0.25},
      {"cold gas with room for part", 0.875, 2.0, 0.25, 1.0, 0.125, 0.75, 0.3125, 0.21875, 0.25},
      {"no central gas", 0.25, 0.0, 0.0, 1.0, 0.125, 0.375, 0.0, 0.1875, 0.25},
      {"ejected gas with room for part", 1.0, 2.0, 2.0, 1.0, 0.875, 0.75, 2.0, 1.0, 0.125},
      {"no carrier", 1.0, 0.0, 0.0, 0.0, 0.0, 0.75, 0.0, 0.0, 0.0},
  };
  const char *const overrides[][2] = {{"RecycleFraction", "0.5"},
                                      {"FeedbackReheatingEpsilon", "0.0"},
                                      {"FeedbackEjectionEfficiency", "0.0"},
                                      {"Yield", "0.5"},
                                      {"FracZleaveDisk", "0.25"}};
  TEST_ASSERT(init_module(overrides, 5) == 0, "init succeeds");
  for (size_t run = 0; run < 2 * sizeof(cases) / sizeof(cases[0]); run++) {
    const size_t k = run / 2;
    const int regime = (int)(run % 2);
    char name[96];
    snprintf(name, sizeof(name), "%s, central Regime %d", cases[k].name, regime);
    struct Halo halos[2];
    struct GalaxyData gal[2];
    struct ModuleContext ctx;
    build_group(halos, gal, &ctx, regime, 2.5 * DYNAMICAL_TIME);
    gal[1].ColdGas = 1.0;
    gal[1].MetalsColdGas = cases[k].metals_cold;
    *(regime == 0 ? &gal[0].CGMgas : &gal[0].HotGas) = cases[k].gas;
    *(regime == 0 ? &gal[0].MetalsCGMgas : &gal[0].MetalsHotGas) = cases[k].metals;
    gal[0].EjectedGas = cases[k].ejected;
    gal[0].MetalsEjectedGas = cases[k].metals_ejected;
    const double metals_before = group_metals(halos, 2);

    CASE_ASSERT(sage26rate_ffb_star_formation_process(&ctx, &halos[1], 1) == 0, name,
                "the module runs");
    const double metals_out = regime == 0 ? gal[0].MetalsCGMgas : gal[0].MetalsHotGas;
    CASE_ASSERT(fabs(gal[1].StellarMass - 0.25) <= 1e-7, name, "the stars locked");
    CASE_ASSERT(fabs(gal[1].MetalsColdGas - cases[k].metals_cold_out) <= 1e-7, name,
                "the cold gas's metals");
    CASE_ASSERT(fabs(metals_out - cases[k].metals_out) <= 1e-7, name,
                "the metals of the central's selected gas");
    CASE_ASSERT(fabs(gal[0].MetalsEjectedGas - cases[k].metals_ejected_out) <= 1e-7, name,
                "the metals of the central's ejected gas");
    CASE_ASSERT(fabs(group_metals(halos, 2) - metals_before - cases[k].made) <= 1e-7, name,
                "the metals made");
    CASE_ASSERT(tracers_within_parents(&gal[0]) && tracers_within_parents(&gal[1]), name,
                "no tracer is above its parent");
  }
  cleanup_module();
  return TEST_PASS;
}

int main(void) {
  printf("============================================================\n");
  printf("UNIT TEST: sage26rate_ffb_star_formation\n");
  printf("============================================================\n");

  initialize_error_handling(LOG_LEVEL_WARNING, NULL);

  TEST_RUN(test_burst_empties_reservoirs);
  TEST_RUN(test_yield_carriers);

  TEST_SUMMARY();
  return TEST_RESULT();
}
