/**
 * @file    test_unit_sage26rate_metal_yield.c
 * @brief   Unit tests for the rate laws of the metal yield
 *
 * The law is called directly and its coefficients are compared with values worked out by hand from
 * the equations in the module's file comment. RecycleFraction is 0.43, so 1 - R = 0.57, and the
 * mass loading eta is that of a galaxy of 100 km/s at redshift 0, 2.9 * 60 / 100 = 1.74, unless a
 * row says otherwise. Two tests run the law through the rate phase with star formation.
 *
 * Test cases:
 *   - test_law_values: no metals leave the disc; a share that falls with the central's halo mass;
 *     the yield that escapes limited by the reheated gas, in a feedback-free burst by the reheated
 *     gas that FFBMaxMassLoading, 4, leaves, for a loading below, above and at that limit; gas
 *     that is part and wholly metal; each for a central labelled 0 and one labelled 1
 *   - test_coefficients_are_finite: degenerate rows give finite coefficients of at least 0
 *   - test_metals_made: through the rate phase, the metals made are Yield times the gross mass of
 *     stars formed while the gas is nearly metal-free and the yield that escapes is within its
 *     limit
 *   - test_metals_never_exceed_their_gas: with every limit at work, from metal-free, half metal
 *     and wholly metal gas, no tracer exceeds its parent, also in discs that are drained
 *   - test_nearly_empty_central: nor does it where the central has next to no diffuse gas while a
 *     satellite forms stars and half of its yield leaves the disc
 *   - test_startup_checks: a RecycleFraction of 1, a value outside its range and a run without the
 *     star formation law are refused
 */

#include "../../../../tests/framework/test_framework.h"
#include "core/module_interface.h"
#include "core/module_registry.h"
#include "include/globals.h"
#include "include/types.h"
#include "module_system/generated/rate_contracts.h"
#include "util/error.h"
#include "util/memory.h"

#include <math.h>
#include <stdio.h>
#include <string.h>

#include "modules/_tests/conservation_fixture.h"
#include "modules/_tests/sage_test_fixtures.h"
#include "modules/_tests/rate_group_fixture.h"

extern int sage26rate_metal_yield_init(void);
extern int sage26rate_metal_yield_rates(const struct RateContext *ctx, const struct Halo *halo,
                                        double *coefficients);
extern int sage26rate_star_formation_init(void);

#define TO_COLD_GAS SAGE26RATE_METAL_YIELD_TRANSFER_TO_COLD_GAS
#define TO_CENTRAL_HOT SAGE26RATE_METAL_YIELD_TRANSFER_TO_CENTRAL_HOT
#define TO_CENTRAL_CGM SAGE26RATE_METAL_YIELD_TRANSFER_TO_CENTRAL_CGM
#define NUM_TRANSFERS SAGE26RATE_METAL_YIELD_NUM_TRANSFERS

#define SCALE_RADIUS 0.0078125f
#define LOCKED_FRACTION 0.57

/** The run files' parameters, but for those listed as pairs of name and value */
static void configure_with(const char *const (*overrides)[2], const size_t count) {
  rate_pipeline_reset();
  set_test_units(0.73);
  sage26rate_test_load_run_file_parameters(overrides, count);
}

/** The same with a Yield, a FracZleaveDisk and a RecycleFraction */
static void configure(const char *yield, const char *leaving, const char *recycled) {
  const char *const overrides[][2] = {
      {"Yield", yield}, {"FracZleaveDisk", leaving}, {"RecycleFraction", recycled}};
  configure_with(overrides, sizeof(overrides) / sizeof(overrides[0]));
}

/** Both modules in the rate phase, started */
static int start_pipeline_with(const char *const (*overrides)[2], const size_t count) {
  configure_with(overrides, count);
  test_phase_add("flows", "sage26rate_star_formation", PROCESSING_MODE_RATES);
  test_phase_add("flows", "sage26rate_metal_yield", PROCESSING_MODE_RATES);
  return module_system_init();
}

/** The same with a Yield and a FracZleaveDisk */
static int start_pipeline(const char *yield, const char *leaving) {
  const char *const overrides[][2] = {{"Yield", yield}, {"FracZleaveDisk", leaving}};
  return start_pipeline_with(overrides, 2);
}

/** Relative agreement to 1e-9; an expected 0 is exact */
static int near(const double value, const double expected) {
  return fabs(value - expected) <= 1e-9 * fabs(expected);
}

int test_law_values(void) {
  static const struct {
    const char *name;
    const char *yield, *leaving;
    double central_mvir, vvir, metallicity;
    int burst;
    double to_cold, to_central;
    const char *epsilon; /* FeedbackReheatingEpsilon; NULL for the run files' 2.9 */
  } rows[] = {
      /* 0.025 * 0.98 / 0.57 */
      {"no metals leave the disc", "0.025", "0.0", 30.0, 100.0, 0.02, 0, 0.042982456140351, 0.0,
       NULL},
      /* f = 0.5 / e = 0.183939721: 0.025 * 0.816060279 * 0.98 / 0.57 and 0.025 * f / 0.57 */
      {"half, in a halo of 30", "0.025", "0.5", 30.0, 100.0, 0.02, 0, 0.035076275167807,
       0.0080675316046369, NULL},
      {"half, in a halo without mass", "0.025", "0.5", 0.0, 100.0, 0.0, 0, 0.021929824561404,
       0.021929824561404, NULL},
      /* eta = 0.174 at 1000 km/s: 0.174 * 0.98 / 0.57, below 0.8 / 0.57 */
      {"escape limited by the reheated gas", "0.8", "1.0", 0.0, 1000.0, 0.02, 0, 0.0,
       0.29915789473684, NULL},
      /* 0.0125 * 0.002 / 0.57, and 1.74 * 0.002 / 0.57, below 0.0125 / 0.57 */
      {"gas that is nearly all metal", "0.025", "0.5", 0.0, 100.0, 0.998, 0, 4.3859649122807e-5,
       0.0061052631578947, NULL},
      {"the same in a burst, its loading below the limit", "0.025", "0.5", 0.0, 100.0, 0.998, 1,
       4.3859649122807e-5, 0.0061052631578947, NULL},
      /* eta = 10.6 at 40 km/s could carry 0.0212, so all of 0.0125 / 0.57 leaves */
      {"gas that is nearly all metal, at 40 km/s", "0.025", "0.5", 0.0, 40.0, 0.998, 0,
       4.3859649122807e-5, 0.021929824561404, NULL},
      /* and 4 * 0.002 / 0.57 where a burst reheats no more than 4 */
      {"the same in a burst, its loading above the limit", "0.025", "0.5", 0.0, 40.0, 0.998, 1,
       4.3859649122807e-5, 0.014035087719298, NULL},
      /* At 60 km/s and redshift 0 eta is FeedbackReheatingEpsilon itself */
      {"the same in a burst, its loading at the limit", "0.025", "0.5", 0.0, 60.0, 0.998, 1,
       4.3859649122807e-5, 0.014035087719298, "4.0"},
      {"gas made wholly of metals", "0.025", "0.5", 0.0, 100.0, 1.0, 0, 0.0, 0.0, NULL},
      {"no reheated gas in a galaxy without Vvir", "0.025", "0.5", 0.0, 0.0, 0.0, 0,
       0.021929824561404, 0.0, NULL},
  };

  for (size_t i = 0; i < 2 * sizeof(rows) / sizeof(rows[0]); i++) {
    const size_t k = i / 2;
    const int regime = (int)(i % 2);
    const char *const overrides[][2] = {
        {"Yield", rows[k].yield},
        {"FracZleaveDisk", rows[k].leaving},
        {"FeedbackReheatingEpsilon", rows[k].epsilon != NULL ? rows[k].epsilon : "2.9"}};
    configure_with(overrides, 3);
    TEST_ASSERT(sage26rate_star_formation_init() == 0 && sage26rate_metal_yield_init() == 0,
                "init should succeed");
    /* The satellite's own label, halo mass and diffuse metals play no part */
    struct GalaxyData galaxy = {.ColdGas = 2.0, .Regime = 1 - regime, .FFBRegime = rows[k].burst};
    struct GalaxyData central_galaxy = {.Regime = regime};
    galaxy.MetalsColdGas = rows[k].metallicity * galaxy.ColdGas;
    const struct Halo halo = {
        .Type = 1, .dT = 0.5, .Mvir = 11.0, .Vvir = rows[k].vvir, .Rvir = 0.1, .galaxy = &galaxy};
    const struct Halo central = {.Type = 0,
                                 .dT = 0.5,
                                 .Mvir = rows[k].central_mvir,
                                 .Vvir = 300.0,
                                 .Rvir = 0.25,
                                 .galaxy = &central_galaxy};
    const struct RateContext ctx = {.central = &central, .params = &MimicConfig};
    double c[NUM_TRANSFERS] = {0.0};
    TEST_ASSERT(sage26rate_metal_yield_rates(&ctx, &halo, c) == 0, "the law should succeed");
    CASE_ASSERT(near(c[TO_COLD_GAS], rows[k].to_cold), rows[k].name, "to the cold gas");
    CASE_ASSERT(near(c[regime == 0 ? TO_CENTRAL_CGM : TO_CENTRAL_HOT], rows[k].to_central),
                rows[k].name, "to the reservoir the central's label names");
    CASE_ASSERT(c[regime == 0 ? TO_CENTRAL_HOT : TO_CENTRAL_CGM] == 0.0, rows[k].name,
                "none to the other");
  }
  check_memory_leaks();
  return TEST_PASS;
}

int test_coefficients_are_finite(void) {
  static const double contents[] = {0.0, 1.0e-30, 1.6};
  static const double metallicities[] = {0.0, 0.02, 1.0, 1.0 + 1e-15};
  static const double velocities[] = {0.0, 1.0e-3, 100.0};
  static const double masses[] = {0.0, 100.0};
  static const double intervals[] = {0.5, 0.0, -1.0};
  configure("0.025", "0.5", "0.43");
  TEST_ASSERT(sage26rate_star_formation_init() == 0 && sage26rate_metal_yield_init() == 0,
              "init should succeed");
  for (int n = 0; n < 3 * 4 * 3 * 2 * 3 * 3 * 2; n++) {
    int k = n;
    struct GalaxyData galaxy = {0}, central_galaxy = {0};
    struct Halo halo = {.Type = 1, .galaxy = &galaxy};
    struct Halo central = {.Type = 0, .galaxy = &central_galaxy};
    galaxy.ColdGas = contents[k % 3], k /= 3;
    galaxy.MetalsColdGas = metallicities[k % 4] * galaxy.ColdGas, k /= 4;
    halo.Vvir = velocities[k % 3], k /= 3;
    central.Mvir = masses[k % 2], k /= 2;
    halo.dT = intervals[k % 3], k /= 3;
    central.dT = intervals[k % 3], k /= 3;
    central_galaxy.Regime = k % 2;
    const struct RateContext ctx = {.redshift = 2.0, .central = &central, .params = &MimicConfig};
    double c[NUM_TRANSFERS] = {0.0};
    TEST_ASSERT(sage26rate_metal_yield_rates(&ctx, &halo, c) == 0, "the law should succeed");
    for (int t = 0; t < NUM_TRANSFERS; t++) {
      TEST_ASSERT(isfinite(c[t]) && c[t] >= 0.0, "each coefficient must be finite and >= 0");
      TEST_ASSERT(galaxy.ColdGas > 0.0 || c[t] == 0.0, "no cold gas makes no metals");
      TEST_ASSERT(galaxy.MetalsColdGas < galaxy.ColdGas || c[t] == 0.0,
                  "gas that is all metal takes no more");
    }
  }
  check_memory_leaks();
  return TEST_PASS;
}

/** A galaxy with a disc of cold gas, and an interval in which it forms a good part of its stars */
static void set_disc(struct Halo *halo, const double cold, const double dT) {
  halo->dT = dT;
  halo->Mvir = 30.0;
  halo->Vvir = 100.0;
  halo->Rvir = 0.1;
  halo->galaxy->Regime = 1;
  halo->galaxy->DiskScaleRadius = SCALE_RADIUS;
  halo->galaxy->ColdGas = cold;
}

/* A Yield of 1e-7 keeps the metal fraction of the gas, and so the shortfall 1 - Z, below 1e-6: the
 * gas falls from 10 to no less than 1 while at most 1e-6 of metals is made. A quarter of them would
 * leave the disc, 1.8e-8 per unit of stars formed, far below the 1.74 units of gas reheated. */
int test_metals_made(void) {
  static const double yield = 1.0e-7;
  for (int burst = 0; burst <= 1; burst++) {
    const char *name = burst ? "a feedback-free burst" : "star formation";
    TEST_ASSERT(start_pipeline("1.0e-7", "0.5") == 0, "start-up should succeed");
    struct RateGroup group;
    rate_group_create(&group, 1, 4);
    struct GalaxyData *g = group.ws.halos[0].galaxy;
    set_disc(&group.ws.halos[0], 10.0, burst ? 0.001 : 0.01);
    g->FFBRegime = burst;
    rate_group_run_snapshot(&group);

    const double formed = g->StellarMass / LOCKED_FRACTION;
    const double made = group_metals(group.ws.halos, 1);
    printf("  %s: %.6f formed, %.6f of gas left, metals made / (Yield * formed) - 1 = %.2e\n", name,
           formed, g->ColdGas, made / (yield * formed) - 1.0);
    CASE_ASSERT(formed > 0.5 && g->ColdGas > 1.0, name, "stars form and gas is left");
    CASE_ASSERT(fabs(made - yield * formed) <= 1e-6 * yield * formed, name,
                "the metals made are Yield times the mass formed");
    CASE_ASSERT(g->MetalsHotGas + g->MetalsEjectedGas > 0.1 * made, name,
                "some of them left the disc");
    rate_group_destroy(&group);
    check_memory_leaks();
  }
  return TEST_PASS;
}

/* Gas that starts metal-free, half metal and wholly metal, 10 units of it. In the first two cases
 * the disc still holds much of it at the end; the last two drain it.
 *
 * Those two take the ends of the ranges in parameter_ranges.yaml at which new metals fill the gas
 * fastest for the rate at which it drains: the largest Yield and R, no metals leaving the disc, and
 * the least gas reheated, in a deep potential. The ratio of the two is there
 *
 *     Yield (1 - f) / (1 - R + eta) = 0.04 / (0.4 + 0.58 * 60 / 3000) = 0.097
 *
 * The specific rate of the burst does not change as the gas drains, and less than 1e-24 is left.
 * That of star formation from molecular gas does. This disc starts without stars, below the floor
 * of their surface density. The rate soon rises, once the new stars pass the floor and raise the
 * molecular fraction, and then falls with the gas, so more is left. In a disc whose stars stay
 * below the floor it only falls. */
int test_metals_never_exceed_their_gas(void) {
  enum { MAX_OVERRIDES = 6 };
  static const struct {
    const char *name;
    int burst;
    double vvir, dT;
    double least, most; /* the gas left */
    size_t count;
    const char *overrides[MAX_OVERRIDES][2];
  } rows[] = {
      {"star formation, Yield 1",
       0,
       100.0,
       0.01,
       0.1,
       10.0,
       2,
       {{"Yield", "1.0"}, {"FracZleaveDisk", "0.5"}}},
      {"a burst, Yield 1",
       1,
       100.0,
       0.001,
       0.1,
       10.0,
       2,
       {{"Yield", "1.0"}, {"FracZleaveDisk", "0.5"}}},
      {"a drained burst",
       1,
       3000.0,
       0.01,
       0.0,
       1.0e-24,
       3,
       {{"Yield", "0.04"}, {"RecycleFraction", "0.6"}, {"FeedbackReheatingEpsilon", "0.58"}}},
      {"a drained disc of molecular gas",
       0,
       3000.0,
       0.01,
       0.0,
       0.1,
       5,
       {{"Yield", "0.04"},
        {"RecycleFraction", "0.6"},
        {"FeedbackReheatingEpsilon", "0.58"},
        {"SfrEfficiency", "0.25"},
        {"StarFormingDiskFactor", "0.6"}}}};
  static const double metallicities[] = {0.0, 0.5, 1.0};
  for (int n = 0; n < 12; n++) {
    const int k = n / 3;
    const double initial = metallicities[n % 3];
    char name[96];
    snprintf(name, sizeof(name), "%s, from Z = %.1f", rows[k].name, initial);
    TEST_ASSERT(start_pipeline_with(rows[k].overrides, rows[k].count) == 0,
                "start-up should succeed");
    struct RateGroup group;
    rate_group_create(&group, 1, 4);
    struct GalaxyData *g = group.ws.halos[0].galaxy;
    set_disc(&group.ws.halos[0], 10.0, rows[k].dT);
    group.ws.halos[0].Mvir = 0.0;
    group.ws.halos[0].Vvir = rows[k].vvir;
    g->FFBRegime = rows[k].burst;
    g->MetalsColdGas = initial * g->ColdGas;
    rate_group_run_snapshot(&group);
    printf("  %s: %.3g of gas left; Z of the cold gas %.6f, the stars %.6f, the hot gas %.6f\n",
           name, g->ColdGas, g->MetalsColdGas / g->ColdGas, g->MetalsStellarMass / g->StellarMass,
           g->MetalsHotGas / g->HotGas);
    CASE_ASSERT(g->StellarMass > 0.5 && g->HotGas > 0.0, name, "stars form and gas is reheated");
    CASE_ASSERT(g->ColdGas > rows[k].least && g->ColdGas < rows[k].most, name,
                "the disc is drained only where it should be");
    CASE_ASSERT(tracers_within_parents(g), name, "no tracer exceeds its parent");
    rate_group_destroy(&group);
    check_memory_leaks();
  }
  return TEST_PASS;
}

/* The central holds a trace of diffuse gas, or none, in the reservoir its label names. The
 * satellite's reheated gas is all it receives, and half of the yield, at FracZleaveDisk 0.5 in a
 * halo without mass, comes with it. */
int test_nearly_empty_central(void) {
  static const double diffuse[] = {0.0, 1.0e-12, 1.0e-6};
  static const char *const yields[] = {"0.025", "1.0"};
  for (int k = 0; k < 3 * 2 * 2 * 2; k++) {
    const int regime = k % 2, burst = (k / 2) % 2;
    const char *yield = yields[(k / 4) % 2];
    const double gas = diffuse[k / 8];
    char name[96];
    snprintf(name, sizeof(name), "central %d with %g, FFBRegime %d, Yield %s", regime, gas, burst,
             yield);
    TEST_ASSERT(start_pipeline(yield, "0.5") == 0, "start-up should succeed");
    struct RateGroup group;
    rate_group_create(&group, 2, 5);
    struct Halo *halos = group.ws.halos;
    struct GalaxyData *central = halos[0].galaxy, *satellite = halos[1].galaxy;
    halos[0].dT = 0.004;
    halos[0].Vvir = 150.0;
    halos[0].Rvir = 0.15;
    central->Regime = regime;
    /* All metal, so that any new metals must bring their own carrier */
    if (regime == 0) {
      central->CGMgas = central->MetalsCGMgas = gas;
    } else {
      central->HotGas = central->MetalsHotGas = gas;
    }
    set_disc(&halos[1], 5.0, 0.002);
    satellite->Regime = 1 - regime;
    satellite->FFBRegime = burst;
    satellite->MetalsColdGas = 0.1;
    const double baryons = group_baryons(halos, 2);
    rate_group_run_snapshot(&group);

    CASE_ASSERT(satellite->StellarMass > 0.01, name, "the satellite forms stars");
    CASE_ASSERT((regime == 0 ? central->MetalsCGMgas : central->MetalsHotGas) > 0.0 &&
                    (regime == 0 ? central->MetalsHotGas : central->MetalsCGMgas) == 0.0,
                name, "metals reach the reservoir the central's label names");
    CASE_ASSERT(tracers_within_parents(central) && tracers_within_parents(satellite), name,
                "no tracer exceeds its parent");
    CASE_ASSERT(conserved(group_baryons(halos, 2), baryons), name, "a yield adds no baryons");
    rate_group_destroy(&group);
    check_memory_leaks();
  }
  return TEST_PASS;
}

int test_startup_checks(void) {
  static const struct {
    const char *name;
    const char *yield, *leaving, *recycled;
    int with_star_formation;
    const char *message; /* NULL where start-up succeeds */
  } rows[] = {{"a RecycleFraction of 1", "0.025", "0.5", "1", 1, "RecycleFraction = 1"},
              {"a Yield above 1", "1.1", "0.5", "0.43", 1, "Yield"},
              {"a FracZleaveDisk above 1", "0.025", "1.1", "0.43", 1, "FracZleaveDisk"},
              {"no star formation law", "0.025", "0.5", "0.43", 0, "sage26rate_star_formation"},
              {"the limits themselves", "1", "1", "0", 1, NULL}};
  for (size_t i = 0; i < sizeof(rows) / sizeof(rows[0]); i++) {
    configure(rows[i].yield, rows[i].leaving, rows[i].recycled);
    /* The yield law first, so that a refused RecycleFraction is its own refusal */
    test_phase_add("flows", "sage26rate_metal_yield", PROCESSING_MODE_RATES);
    if (rows[i].with_star_formation) {
      test_phase_add("flows", "sage26rate_star_formation", PROCESSING_MODE_RATES);
    }
    FILE *capture = tmpfile();
    TEST_ASSERT(capture != NULL, "a temporary file should open");
    FILE *old_out = set_log_output(capture);
    const int rc = module_system_init();
    set_log_output(old_out);
    const char *log = read_captured_log(capture);
    fclose(capture);
    if (rows[i].message == NULL) {
      CASE_ASSERT(rc == 0, rows[i].name, "start-up should succeed");
      module_system_cleanup();
    } else {
      CASE_ASSERT(rc != 0 && strstr(log, rows[i].message) != NULL, rows[i].name,
                  "start-up should refuse it and say why");
      test_free_substep_phases();
    }
    check_memory_leaks();
  }
  return TEST_PASS;
}

int main(void) {
  initialize_error_handling(LOG_LEVEL_WARNING, NULL);
  printf("============================================================\n");
  printf("UNIT TEST: Metal Yield Rate Laws\n");
  printf("============================================================\n");

  TEST_RUN(test_law_values);
  TEST_RUN(test_coefficients_are_finite);
  TEST_RUN(test_metals_made);
  TEST_RUN(test_metals_never_exceed_their_gas);
  TEST_RUN(test_nearly_empty_central);
  TEST_RUN(test_startup_checks);

  TEST_SUMMARY();

  return TEST_RESULT();
}
