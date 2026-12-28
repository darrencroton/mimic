/**
 * @file    test_unit_sage_cgm_routing.c
 * @brief   Unit tests of SAGE26's regime-aware hot-phase deposits (shared/sage_cgm_routing.h)
 *
 * SAGE26's add_metals_to_hot_reservoir and add_gas_to_hot_reservoir deposit into the CGM pair
 * when the receiving galaxy's Regime is 0, and into the hot pair otherwise. Every input and deposit
 * is a short binary fraction, so each sum is exact and each expectation is a literal.
 *
 * - test_metals_helper_selected_field: mimic_sage_add_metals_to_hot_reservoir adds to exactly
 *   MetalsCGMgas at Regime 0 and to exactly MetalsHotGas at Regime 1; every other field unchanged;
 *   it stops at the gas of that reservoir and returns the metals that found no carrier;
 * - test_gas_helper_selected_pair: mimic_sage_add_gas_to_hot_reservoir adds gas and metals to
 *   exactly the CGM pair at Regime 0 and to the hot pair at Regime 1; every other field unchanged;
 * - test_selection: mimic_sage_cgm_reservoir_selected selects the CGM pair at Regime 0 only.
 */

#include "../../../../tests/framework/test_framework.h"
#include "include/types.h"
#include "shared/sage_cgm_routing.h"
#include "util/error.h"

#include <stdio.h>
#include <string.h>

/* Test statistics (required for TEST_RUN macro) */
static int passed = 0;
static int failed = 0;

/** @brief A galaxy holding both pairs: hot 2.0 / 0.25, CGM 1.5 / 0.125, Regime as given */
static struct GalaxyData make_galaxy(const int regime) {
  struct GalaxyData g;
  memset(&g, 0, sizeof(g));
  g.Regime = regime;
  g.HotGas = 2.0f;
  g.MetalsHotGas = 0.25f;
  g.CGMgas = 1.5f;
  g.MetalsCGMgas = 0.125f;
  g.ColdGas = 0.75f;
  g.EjectedGas = 0.5f;
  return g;
}

/** @brief Whether the four pairs' fields and the two bystanders hold exactly these values */
static int holds(const struct GalaxyData *g, const double hot, const double metals_hot,
                 const double cgm, const double metals_cgm) {
  return g->HotGas == hot && g->MetalsHotGas == metals_hot && g->CGMgas == cgm &&
         g->MetalsCGMgas == metals_cgm && g->ColdGas == 0.75f && g->EjectedGas == 0.5f;
}

/** The two regimes, and whether the CGM pair is selected */
static const struct {
  int regime;
  int selects_cgm;
} RUNS[] = {{0, 1}, {1, 0}};

#define NUM_RUNS ((int)(sizeof(RUNS) / sizeof(RUNS[0])))

/**
 * @test    test_metals_helper_selected_field
 * @brief   The metals deposit 0.0625 reaches exactly the selected metals field; a deposit of 4
 * fills the selected gas and the rest, 4 less its metal-free gas, comes back
 */
int test_metals_helper_selected_field(void) {
  for (int k = 0; k < NUM_RUNS; k++) {
    struct GalaxyData g = make_galaxy(RUNS[k].regime);
    const double returned = mimic_sage_add_metals_to_hot_reservoir(&g, 0.0625);
    const int ok = RUNS[k].selects_cgm ? holds(&g, 2.0f, 0.25f, 1.5f, 0.1875f)
                                       : holds(&g, 2.0f, 0.3125f, 1.5f, 0.125f);
    printf("\n  Regime %d: hot %g / %g, CGM %g / %g", RUNS[k].regime, (double)g.HotGas,
           (double)g.MetalsHotGas, (double)g.CGMgas, (double)g.MetalsCGMgas);
    TEST_ASSERT(ok && returned == 0.0,
                "the metals must reach exactly the selected field, every other unchanged");

    g = make_galaxy(RUNS[k].regime);
    const double uncarried = mimic_sage_add_metals_to_hot_reservoir(&g, 4.0);
    const int filled = RUNS[k].selects_cgm ? holds(&g, 2.0, 0.25, 1.5, 1.5) && uncarried == 2.625
                                           : holds(&g, 2.0, 2.0, 1.5, 0.125) && uncarried == 2.25;
    TEST_ASSERT(filled, "the metals must stop at the selected gas and the rest be returned");
  }
  return TEST_PASS;
}

/**
 * @test    test_gas_helper_selected_pair
 * @brief   The gas deposit 0.5 with metals 0.0625 reaches exactly the selected pair
 */
int test_gas_helper_selected_pair(void) {
  for (int k = 0; k < NUM_RUNS; k++) {
    struct GalaxyData g = make_galaxy(RUNS[k].regime);
    mimic_sage_add_gas_to_hot_reservoir(&g, 0.5, 0.0625);
    const int ok = RUNS[k].selects_cgm ? holds(&g, 2.0f, 0.25f, 2.0f, 0.1875f)
                                       : holds(&g, 2.5f, 0.3125f, 1.5f, 0.125f);
    printf("\n  Regime %d: hot %g / %g, CGM %g / %g", RUNS[k].regime, (double)g.HotGas,
           (double)g.MetalsHotGas, (double)g.CGMgas, (double)g.MetalsCGMgas);
    TEST_ASSERT(ok,
                "the gas and metals must reach exactly the selected pair, every other unchanged");
  }
  return TEST_PASS;
}

/**
 * @test    test_selection
 * @brief   The CGM pair is selected at Regime 0, the hot pair at any other
 */
int test_selection(void) {
  TEST_ASSERT(mimic_sage_cgm_reservoir_selected(0) == 1, "Regime 0: CGM");
  TEST_ASSERT(mimic_sage_cgm_reservoir_selected(1) == 0, "Regime 1: hot");
  TEST_ASSERT(mimic_sage_cgm_reservoir_selected(-1) == 0, "Regime -1: hot");
  return TEST_PASS;
}

int main(void) {
  printf("============================================================\n");
  printf("UNIT TEST: Regime-aware hot-phase deposits (sage_cgm_routing.h)\n");
  printf("============================================================\n");

  initialize_error_handling(LOG_LEVEL_WARNING, NULL);

  TEST_RUN(test_metals_helper_selected_field);
  TEST_RUN(test_gas_helper_selected_pair);
  TEST_RUN(test_selection);

  TEST_SUMMARY();
  return TEST_RESULT();
}
