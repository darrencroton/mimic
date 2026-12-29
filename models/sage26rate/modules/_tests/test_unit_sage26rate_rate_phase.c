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
 *   - test_loss: a negative budget that the ejected gas meets, that it and the diffuse gas meet
 *     together, and that they cannot meet
 *   - test_cooling: cooling of both reservoirs with the radio mode, for a central and a satellite
 *   - test_ejection_from_a_filling_halo: a satellite's supernovae eject from a central that starts
 *     with nothing, which takes more retries of a step than Mimic's default allows
 */

#include "../../../../tests/framework/test_framework.h"
#include "../../../../tests/framework/child_capture.h"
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

/** For the error over an interval: ten times the relative tolerance of an integrator's step */
#define SOLUTION_TOLERANCE (10.0 * RATE_DEFAULT_RELATIVE_TOLERANCE)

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
 *     k = 1 / t_dyn = 2 with t_dyn = 0.5. Over the satellite's dT of 0.5, D falls to 4 exp(-1).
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
    CASE_ASSERT(near(satellite->HotGas, 3.0 * exp(-1.0)), name, "the hot gas is stripped");
    CASE_ASSERT(near(satellite->CGMgas, exp(-1.0)), name, "the CGM is stripped");
    CASE_ASSERT(near(named, 10.0 + 3.0 + 2.0 * (1.0 - exp(-1.0)) + 4.0 * (1.0 - exp(-1.0))), name,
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
 * @brief   A halo of 10 of gas, 8 diffuse and 2 ejected, that should lose some of it
 *
 * With HaloBaryonFraction 0.1 the budget is 0.1 Mvir - 10 = -L, spread over dT = 1. Vvir is below
 * Vcrit, so no gas returns. The exact solutions of the ejected gas E and the diffuse gas D:
 *   - L = 0.5: E stays above L and gives it all, so E = 2 - 0.5 and D keeps every bit.
 *   - L = 5: E is below L from the start and drains on dT, E = 2 exp(-t). D gives the other
 *     5 - E, less than it holds before t = 1, so 5 of gas is left.
 *   - L = 9: E is as before. D gives 9 - E until that is all it holds, where D + E = 9 at t = 1/9,
 *     and then drains on dT too: D + E = 9 exp(-8/9) at the end, more than the 1 that would be left
 *     if the loss were met.
 */
int test_loss(void) {
  static const struct {
    const char *name;
    double Mvir, ejected, gas;
  } rows[] = {{"a loss of 0.5", 95.0, 1.5, 9.5},
              {"a loss of 5", 50.0, 0.735758882342885, 5.0},
              {"a loss of 9", 10.0, 0.735758882342885, 3.70001061456469}};
  for (int n = 0; n < 6; n++) {
    const int k = n / 2, regime = n % 2;
    char name[64];
    snprintf(name, sizeof(name), "%s, a central labelled %d", rows[k].name, regime);
    TEST_ASSERT(start_laws() == 0, "start-up should succeed");
    struct RateGroup group;
    rate_group_create(&group, 1, 2);
    struct Halo *halos = group.ws.halos;
    struct GalaxyData *central = halos[0].galaxy;
    halos[0].dT = 1.0;
    halos[0].Mvir = rows[k].Mvir;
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
    CASE_ASSERT(near(central->EjectedGas, rows[k].ejected), name, "the ejected gas goes first");
    CASE_ASSERT(near(named + central->EjectedGas, rows[k].gas), name,
                "the diffuse gas gives what the ejected gas cannot");
    CASE_ASSERT(k != 0 || named == 8.0, name, "no diffuse gas goes while the ejected gas can");
    CASE_ASSERT(other == 0.0, name, "the other reservoir stays empty");
    CASE_ASSERT(conserved(named_metals, 0.02 * named) &&
                    conserved(central->MetalsEjectedGas, 0.05 * central->EjectedGas),
                name, "lost gas takes its metals");
    rate_group_destroy(&group);
    check_memory_leaks();
  }
  return TEST_PASS;
}

/**
 * @test    test_cooling
 * @brief   Hot gas and CGM cool, and the black hole accretes, along their exact solutions
 *
 * Both galaxies have Vvir = 170 and Rvir = 0.17, so t_dyn = 0.001, and Mvir = 100 at z = 1, where
 * there are no cold streams. The hot gas is of solar metallicity and stays above 31.4, so it cools
 * at c = 1 / t_dyn = 1000. The black hole B accretes at the Bondi rate, r B with
 *     r = 0.08 * 2.5 pi G * 0.225 * 0.104597003 / 0.73 = 0.871161557
 * so B = B0 exp(r t). Each unit accreted keeps b = (1.34e5 / 170)^2 = 621314.8789 from cooling, so
 * dHot/dt = -c Hot + (b - 1) r B and
 *     Hot = exp(-c t) (H0 + (b - 1) r B0 (exp((c + r) t) - 1) / (c + r))
 * The metal-free CGM C cools as dC/dt = -C / (q / C + t_ff) with q = 0.0369243685 and
 * t_ff = 0.00151153571, so q (1 / C - 1 / C0) + t_ff ln(C0 / C) = t. The black hole takes its
 * metals out of the group. The satellite holds half the gas for half the time.
 */
int test_cooling(void) {
  static const double c = 1000.0, r = 0.87116155699484, b = 621314.87889273;
  static const double q = 0.036924368523162, t_ff = 0.0015115357117295;
  rate_pipeline_reset();
  set_test_units(0.73);
  sage26rate_test_append_model_parameter("MShockMsun", "6.0e11");
  sage26rate_test_append_model_parameter("RadioModeEfficiency", "0.08");
  test_phase_add("before", "sage26rate_remember_heating", PROCESSING_MODE_BY_GALAXY);
  test_phase_add("flows", "sage26rate_cooling", PROCESSING_MODE_RATES);
  test_phase_add("after", "sage26rate_remember_heating", PROCESSING_MODE_BY_GALAXY);
  TEST_ASSERT(module_system_init() == 0, "start-up should succeed");
  struct RateGroup group;
  rate_group_create(&group, 2, 2);
  group.ctx.redshift = 1.0;
  struct Halo *halos = group.ws.halos;
  static const double hot[] = {100.0, 70.0}, cgm[] = {10.0, 5.0};
  static const double interval[] = {0.001, 0.0005}, black_hole = 1.0e-3;
  for (int i = 0; i < 2; i++) {
    halos[i].dT = interval[i];
    halos[i].Mvir = 100.0;
    halos[i].Rvir = 0.17;
    halos[i].Vvir = 170.0;
    set_diffuse(halos[i].galaxy, hot[i], 0.02 * hot[i], cgm[i], 0.0);
    halos[i].galaxy->BlackHoleMass = black_hole;
  }
  const double baryons = group_baryons(halos, 2);
  const double metals = group_metals(halos, 2);
  execute_module_pipeline(&group.ctx, &group.ws);

  double accreted = 0.0;
  for (int i = 0; i < 2; i++) {
    const char *name = i == 0 ? "the central" : "the satellite";
    const struct GalaxyData *g = halos[i].galaxy;
    const double t = interval[i];
    const double heated = (b - 1.0) * r * black_hole * (exp((c + r) * t) - 1.0) / (c + r);
    const double gained = g->BlackHoleMass - black_hole;
    accreted += gained;
    CASE_ASSERT(near(g->HotGas, exp(-c * t) * (hot[i] + heated)), name, "the hot gas cools");
    CASE_ASSERT(near(gained, black_hole * (exp(r * t) - 1.0)), name, "the black hole grows");
    CASE_ASSERT(near(q * (1.0 / g->CGMgas - 1.0 / cgm[i]) + t_ff * log(cgm[i] / g->CGMgas), t),
                name, "the CGM cools");
    CASE_ASSERT(conserved(g->ColdGas, hot[i] + cgm[i] - g->HotGas - g->CGMgas - gained), name,
                "what cools joins its own cold gas");
    CASE_ASSERT(conserved(g->MetalsHotGas, 0.02 * g->HotGas), name,
                "the hot gas keeps its metallicity");
    CASE_ASSERT(conserved(g->MetalsColdGas, 0.02 * (hot[i] - g->HotGas - gained)), name,
                "cooled gas brings its metals");
  }
  TEST_ASSERT(conserved(group_baryons(halos, 2), baryons), "no gas is lost");
  TEST_ASSERT(conserved(group_metals(halos, 2), metals - 0.02 * accreted),
              "the black holes take the metals of what they accrete");
  rate_group_destroy(&group);
  check_memory_leaks();
  return TEST_PASS;
}

/** The retries of one step that the package's run files allow */
#define RUN_FILE_REJECTIONS 200

/** What a segment of the filling halo starts and ends with */
struct FillingHalo {
  double ejected;                    /* the central's ejected gas at the end */
  double baryons_start, baryons_end; /* the group's baryons */
  double metals_start, metals_end;   /* the group's metals */
  double infall;                     /* the budget the central gains */
};

/**
 * One segment of all six laws for a central that holds nothing and gains 0.5 of gas, while the
 * supernovae of a satellite eject about a millionth of that. SfrEfficiency sets how much they call
 * for. Yield is 0, so the group's metals are conserved.
 */
static int run_filling_halo(const int max_rejections, const double relative_tolerance,
                            const double absolute_tolerance, struct FillingHalo *result) {
  static const char *const overrides[][2] = {{"SfrEfficiency", "5.0e-6"}, {"Yield", "0.0"}};
  static const double segment = 2.0e-5;
  rate_pipeline_reset();
  set_test_units(0.73);
  sage26rate_test_load_run_file_parameters(overrides, 2);
  MimicConfig.RateIntegration.max_rejections_per_step = max_rejections;
  MimicConfig.RateIntegration.relative_tolerance = relative_tolerance;
  MimicConfig.RateIntegration.absolute_tolerance = absolute_tolerance;
  test_pre_timestep_add("sage26rate_prepare_infall_budget", PROCESSING_MODE_FULL_HALO);
  test_phase_add("before", "sage26rate_remember_heating", PROCESSING_MODE_BY_GALAXY);
  test_phase_add("flows", "sage26rate_infall", PROCESSING_MODE_RATES);
  test_phase_add("flows", "sage26rate_reincorporation", PROCESSING_MODE_RATES);
  test_phase_add("flows", "sage26rate_stripping", PROCESSING_MODE_RATES);
  test_phase_add("flows", "sage26rate_cooling", PROCESSING_MODE_RATES);
  test_phase_add("flows", "sage26rate_star_formation", PROCESSING_MODE_RATES);
  test_phase_add("flows", "sage26rate_metal_yield", PROCESSING_MODE_RATES);
  test_phase_add("after", "sage26rate_remember_heating", PROCESSING_MODE_BY_GALAXY);
  if (module_system_init() != 0) {
    return -1;
  }
  struct RateGroup group;
  rate_group_create(&group, 2, 1);
  group.ctx.redshift = 2.0;
  struct Halo *halos = group.ws.halos;
  struct GalaxyData *central = halos[0].galaxy;
  struct GalaxyData *satellite = halos[1].galaxy;

  halos[0].dT = segment;
  halos[0].Mvir = 4.0;
  halos[0].Rvir = 0.1;
  halos[0].Vvir = 100.0;
  central->Regime = 1;
  central->HaloBaryonFraction = 0.17;

  halos[1].dT = segment;
  halos[1].Mvir = 4.0;
  halos[1].Rvir = 0.05;
  halos[1].Vvir = 50.0;
  satellite->HaloBaryonFraction = 0.17;
  satellite->DiskScaleRadius = 0.002;
  satellite->ColdGas = 0.1;
  satellite->MetalsColdGas = 0.001;
  satellite->StellarMass = 0.08;
  satellite->MetalsStellarMass = 0.0008;

  result->baryons_start = group_baryons(halos, 2);
  result->metals_start = group_metals(halos, 2);
  execute_module_pipeline(&group.ctx, &group.ws);
  result->ejected = central->EjectedGas;
  result->infall = central->InfallingGas;
  result->baryons_end = group_baryons(halos, 2);
  result->metals_end = group_metals(halos, 2);
  rate_group_destroy(&group);
  return 0;
}

/** The segment at the default tolerances and Mimic's default of 30 retries, for a forked child */
static void run_with_default_rejections(const char *arg) {
  (void)arg;
  struct FillingHalo result;
  run_filling_halo(RATE_DEFAULT_MAX_REJECTIONS_PER_STEP, RATE_DEFAULT_RELATIVE_TOLERANCE,
                   RATE_DEFAULT_ABSOLUTE_TOLERANCE, &result);
}

/**
 * @test    test_ejection_from_a_filling_halo
 * @brief   The segment needs more than the default retries, and with the run files' it is right
 *
 * Ejection starts at 0 with the empty central and meets its demand D once the hot gas holds D times
 * the wind's crossing time. For a longer step the error is a fixed fraction of the gas the step
 * ejects, so the retries shrink the step slowly until it is shorter than that. With this demand
 * about 56 of them are needed.
 */
int test_ejection_from_a_filling_halo(void) {
  TEST_ASSERT(expect_fatal(NULL, run_with_default_rejections, "cause rejection_budget",
                           "transfer 'ejection_hot'") == 1,
              "the default retries should not be enough");

  struct FillingHalo result, reference;
  TEST_ASSERT(run_filling_halo(RUN_FILE_REJECTIONS, RATE_DEFAULT_RELATIVE_TOLERANCE,
                               RATE_DEFAULT_ABSOLUTE_TOLERANCE, &result) == 0,
              "start-up should succeed");
  TEST_ASSERT(run_filling_halo(RUN_FILE_REJECTIONS, 1.0e-7, 1.0e-10, &reference) == 0,
              "start-up should succeed");
  printf("  infall %.6g, ejected %.9e, at the tight tolerances %.9e\n", result.infall,
         result.ejected, reference.ejected);
  TEST_ASSERT(result.infall > 0.0 && reference.ejected > 0.0, "gas should enter and be ejected");
  TEST_ASSERT(reference.ejected < 1.0e-5 * result.infall, "the demand should be small");
  TEST_ASSERT(fabs(result.ejected - reference.ejected) <= 1.0e-3 * reference.ejected,
              "the ejected gas should agree with the tight tolerances");
  TEST_ASSERT(conserved(result.baryons_end, result.baryons_start + result.infall),
              "the baryons should grow by the infall");
  TEST_ASSERT(conserved(result.metals_end, result.metals_start), "the metals should be conserved");
  check_memory_leaks();
  return TEST_PASS;
}

int main(void) {
  initialize_error_handling(LOG_LEVEL_WARNING, NULL);
  printf("============================================================\n");
  printf("UNIT TEST: The Rate Laws Integrated Together\n");
  printf("============================================================\n");

  TEST_RUN(test_gain_return_and_stripping);
  TEST_RUN(test_loss);
  TEST_RUN(test_cooling);
  TEST_RUN(test_ejection_from_a_filling_halo);

  TEST_SUMMARY();

  return TEST_RESULT();
}
