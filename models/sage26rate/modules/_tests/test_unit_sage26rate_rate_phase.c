/**
 * @file    test_unit_sage26rate_rate_phase.c
 * @brief   The rate laws integrated by the core: every transfer joins the reservoirs it names
 *
 * The laws' own tests call each callback and check its coefficients. These run the infall budget
 * and the rate phase on a hand-built group, for a central of either Regime, and compare the masses
 * with the exact solution, so they check what the declarations say: which reservoir of which record
 * each transfer leaves and joins, and on whose clock. The purity probe is on.
 *
 * Test cases:
 *   - test_gain_return_and_stripping: infall, reincorporation and stripping together
 *   - test_loss: a negative budget, from the central's diffuse and ejected gas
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
#include "modules/_tests/rate_group_fixture.h"

/** The integrator's error over an interval, well above what its default tolerance leaves */
#define SOLUTION_TOLERANCE 1e-3

/** Start the three laws. ReIncorporationFactor 0.5 makes Vcrit 177.265 km/s. */
static int start_laws(void) {
  rate_pipeline_reset();
  sage26rate_test_append_model_parameter("GlobalBaryonFraction", "0.17");
  sage26rate_test_append_model_parameter("ReIncorporationFactor", "0.5");
  test_pre_timestep_add("sage26rate_prepare_infall_budget", PROCESSING_MODE_FULL_HALO);
  test_phase_add("flows", "sage26rate_infall", PROCESSING_MODE_RATES);
  test_phase_add("flows", "sage26rate_reincorporation", PROCESSING_MODE_RATES);
  test_phase_add("flows", "sage26rate_stripping", PROCESSING_MODE_RATES);
  return module_system_init();
}

/** A galaxy's hot gas and CGM and their metals */
static void set_diffuse(struct GalaxyData *g, const double hot, const double metals_hot,
                        const double cgm, const double metals_cgm) {
  g->HotGas = hot;
  g->MetalsHotGas = metals_hot;
  g->CGMgas = cgm;
  g->MetalsCGMgas = metals_cgm;
}

static int near(const double value, const double expected) {
  return fabs(value - expected) <= SOLUTION_TOLERANCE * expected;
}

/**
 * @test    test_gain_return_and_stripping
 * @brief   The three laws together, with an exact solution
 *
 * The group holds 25: the central 6 hot, 4 CGM and 2 ejected, a satellite 3 hot, 1 CGM and 9 in
 * stars. Every HaloBaryonFraction is 0.1.
 *   - Infall: 0.1 * 280 - 25 = 3 joins the central's diffuse gas.
 *   - Reincorporation: Vvir is twice Vcrit and t_dyn 1, so k = 1 and the ejected gas falls to
 *     2 exp(-1) over the central's dT of 1.
 *   - Stripping: 0.1 * 90 = 9 is the satellite's stars, so its excess is its diffuse gas D and
 *     k = 1 / (2 t_dyn) = 1 with t_dyn = 0.5. D falls to 4 exp(-0.5) over the satellite's dT of
 * 0.5.
 */
int test_gain_return_and_stripping(void) {
  for (int regime = 0; regime <= 1; regime++) {
    const char *name = regime == 0 ? "a central labelled 0" : "a central labelled 1";
    TEST_ASSERT(start_laws() == 0, "start-up should succeed");
    struct RateGroup group;
    rate_group_create(&group, 2, 2);
    struct Halo *halos = group.ws.halos;
    struct GalaxyData *central = halos[0].galaxy;
    struct GalaxyData *satellite = halos[1].galaxy;

    halos[0].dT = 1.0;
    halos[0].Mvir = 280.0;
    halos[0].Rvir = halos[0].Vvir = 354.53;
    central->Regime = regime;
    central->HaloBaryonFraction = 0.1;
    set_diffuse(central, 6.0, 0.12, 4.0, 0.04);
    central->EjectedGas = 2.0;
    central->MetalsEjectedGas = 0.1;

    halos[1].dT = 0.5;
    halos[1].Mvir = 90.0;
    halos[1].Rvir = 0.5;
    halos[1].Vvir = 1.0;
    satellite->Regime = 1 - regime;
    satellite->HaloBaryonFraction = 0.1;
    set_diffuse(satellite, 3.0, 0.06, 1.0, 0.01);
    satellite->StellarMass = 9.0;

    const double baryons = group_baryons(halos, 2);
    const double metals = group_metals(halos, 2);
    execute_module_pipeline(&group.ctx, &group.ws);

    const double named = regime == 0 ? central->CGMgas : central->HotGas;
    const double other = regime == 0 ? central->HotGas : central->CGMgas;
    const double other_metals = regime == 0 ? central->MetalsHotGas : central->MetalsCGMgas;
    CASE_ASSERT(near(central->EjectedGas, 2.0 * exp(-1.0)), name, "ejected gas returns");
    CASE_ASSERT(near(satellite->HotGas, 3.0 * exp(-0.5)), name, "the hot gas is stripped");
    CASE_ASSERT(near(satellite->CGMgas, exp(-0.5)), name, "the CGM is stripped");
    CASE_ASSERT(near(named, 10.0 + 3.0 + 2.0 * (1.0 - exp(-1.0)) + 4.0 * (1.0 - exp(-0.5))), name,
                "all three join the reservoir the central's Regime names");
    CASE_ASSERT(other == 0.0 && other_metals == 0.0, name, "nothing joins the other");
    CASE_ASSERT(conserved(group_baryons(halos, 2), baryons + 3.0), name, "the budget is gained");
    CASE_ASSERT(conserved(group_metals(halos, 2), metals), name, "it brings no metals");
    CASE_ASSERT(conserved(satellite->MetalsHotGas, 0.02 * satellite->HotGas) &&
                    conserved(satellite->MetalsCGMgas, 0.01 * satellite->CGMgas),
                name, "stripped gas takes its share of the metals");
    rate_group_destroy(&group);
    check_memory_leaks();
  }
  return TEST_PASS;
}

/**
 * @test    test_loss
 * @brief   A halo that should lose 5 of its 10 of gas
 *
 * The central holds 8 of diffuse gas and 2 ejected, and 0.1 * 50 - 10 = -5. Its gas G falls as
 * dG/dt = -L G / (G + L dT) with L = 5 and dT = 1, so L ln(G / 10) + G - 10 + 5 = 0 at the end:
 * G is about 6.87, more than the 5 a loss without a limit would leave. Vvir is below Vcrit.
 */
int test_loss(void) {
  for (int regime = 0; regime <= 1; regime++) {
    const char *name = regime == 0 ? "a central labelled 0" : "a central labelled 1";
    TEST_ASSERT(start_laws() == 0, "start-up should succeed");
    struct RateGroup group;
    rate_group_create(&group, 1, 2);
    struct Halo *halos = group.ws.halos;
    struct GalaxyData *central = halos[0].galaxy;
    halos[0].dT = 1.0;
    halos[0].Mvir = 50.0;
    halos[0].Rvir = halos[0].Vvir = 100.0;
    central->Regime = regime;
    central->HaloBaryonFraction = 0.1;
    set_diffuse(central, 5.0, 0.1, 3.0, 0.06);
    central->EjectedGas = 2.0;
    central->MetalsEjectedGas = 0.1;

    execute_module_pipeline(&group.ctx, &group.ws);

    const double named = regime == 0 ? central->CGMgas : central->HotGas;
    const double named_metals = regime == 0 ? central->MetalsCGMgas : central->MetalsHotGas;
    const double other = regime == 0 ? central->HotGas : central->CGMgas;
    const double gas = named + central->EjectedGas;
    CASE_ASSERT(fabs(5.0 * log(gas / 10.0) + gas - 5.0) <= SOLUTION_TOLERANCE, name,
                "the loss follows its exact solution");
    CASE_ASSERT(conserved(named, 4.0 * central->EjectedGas), name,
                "the reservoirs give in proportion to what they hold");
    CASE_ASSERT(other == 0.0, name, "the other reservoir stays empty");
    CASE_ASSERT(conserved(named_metals, 0.02 * named) &&
                    conserved(central->MetalsEjectedGas, 0.05 * central->EjectedGas),
                name, "lost gas takes its metals");
    rate_group_destroy(&group);
    check_memory_leaks();
  }
  return TEST_PASS;
}

int main(void) {
  initialize_error_handling(LOG_LEVEL_WARNING, NULL);
  printf("============================================================\n");
  printf("UNIT TEST: The Rate Laws Integrated Together\n");
  printf("============================================================\n");

  TEST_RUN(test_gain_return_and_stripping);
  TEST_RUN(test_loss);

  TEST_SUMMARY();

  return TEST_RESULT();
}
