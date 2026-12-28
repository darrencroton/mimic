/**
 * @file    test_unit_sage16rate_metal_yield.c
 * @brief   Unit tests for the rate laws of the metal yield, alone and integrated
 *
 * The coefficients multiply the mass moving into stars, (1 - R) * SFR, so each is the metals per
 * unit of stars formed over 1 - R. By hand, for a Yield of 0.03, a FracZleaveDisk of 0.5 and a
 * RecycleFraction of 0.4, with f = 0.5 * exp(-Mvir_c / 30):
 *
 *     to the cold gas:  0.03 * (1 - f) * (1 - Z) / 0.6
 *     to the central:   min(0.03 * f, eps * (1 - Z)) / 0.6
 *
 * Test cases:
 *   - test_law_values: metal-free and enriched gas, the fall of f with halo mass, and gas so rich
 *     that the reheated gas limits what leaves the disc
 *   - test_coefficients_are_finite: every kind of degenerate row or central gives finite
 *     coefficients of at least 0
 *   - test_metals_made: one galaxy through the rate phase makes Yield times the gross mass of
 *     stars formed, wherever the metals go, while its gas is nearly metal-free
 *   - test_rich_gas_stays_within_bounds: with a high yield and gas that starts rich in metals, or
 *     made wholly of them, no tracer exceeds its parent
 *   - test_nearly_empty_central: a satellite sends metals to a central with next to no hot gas, or
 *     none, and no tracer exceeds its parent
 *   - test_init_refuses_full_recycling: init() refuses a RecycleFraction of 1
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

#include "../../../../tests/framework/test_phase_config.h"

/* Shared SAGE16RATE test fixture boilerplate (counters, config reset, module registration) */
#include "modules/_tests/sage_test_fixtures.h"
#include "modules/_tests/rate_group_fixture.h"

extern int sage16rate_metal_yield_init(void);
extern int sage16rate_metal_yield_rates(const struct RateContext *ctx, const struct Halo *halo,
                                        double *coefficients);

#define TO_COLD_GAS SAGE16RATE_METAL_YIELD_TRANSFER_TO_COLD_GAS
#define TO_CENTRAL SAGE16RATE_METAL_YIELD_TRANSFER_TO_CENTRAL
#define NUM_TRANSFERS SAGE16RATE_METAL_YIELD_NUM_TRANSFERS

static void configure(const char *yield, const char *frac_z_leave_disk, const char *epsilon) {
  rate_pipeline_reset();
  set_test_model_parameters();
  set_test_parameter("SfrEfficiency", "0.05");
  set_test_parameter("RecycleFraction", "0.4");
  set_test_parameter("Yield", yield);
  set_test_parameter("FracZleaveDisk", frac_z_leave_disk);
  set_test_parameter("FeedbackReheatingEpsilon", epsilon);
}

/** Start the module system with star formation and the yield in the rate phase */
static int start_rate_phase(void) {
  test_phase_add("flows", "sage16rate_star_formation", PROCESSING_MODE_RATES);
  test_phase_add("flows", "sage16rate_metal_yield", PROCESSING_MODE_RATES);
  return module_system_init();
}

/** Give a row a halo and a disc that forms stars from more than 0.9 of cold gas at most */
static void set_halo(struct Halo *halo, double vvir, double dT) {
  halo->Vvir = vvir;
  halo->Rvir = 0.001 * vvir;
  halo->dT = dT;
  halo->galaxy->DiskScaleRadius = 0.0078125f;
}

/** The output's bound on a tracer: 1e-12 of its parent plus 1e-14 */
static int within_output_bound(const struct GalaxyData *g) {
#define WITHIN(z, p) (g->z <= g->p + 1e-12 * g->p + 1e-14)
  return WITHIN(MetalsHotGas, HotGas) && WITHIN(MetalsColdGas, ColdGas) &&
         WITHIN(MetalsEjectedGas, EjectedGas) && WITHIN(MetalsStellarMass, StellarMass) &&
         WITHIN(MetalsICS, ICS);
#undef WITHIN
}

int test_law_values(void) {
  static const struct {
    const char *name;
    const char *epsilon;
    double cold, metals, central_mvir;
    double to_cold_gas, to_central;
  } rows[] = {
      {"metal-free gas, light central: f = 0.5", "3.0", 2.0, 0.0, 0.0, 0.025, 0.025},
      {"a fifth of the gas is metal", "3.0", 2.0, 0.4, 0.0, 0.02, 0.025},
      /* f = 0.5 * exp(-ln 2) = 0.25 */
      {"central of 30 ln 2", "3.0", 2.0, 0.4, 20.79441541679836, 0.03, 0.0125},
      /* f = 0.5 * exp(-10000 / 30) = 0 to rounding: 0.03 * 0.8 / 0.6 */
      {"massive central", "3.0", 2.0, 0.4, 1.0e4, 0.04, 0.0},
      /* 3 * 1e-4 of metal-free gas is reheated, less than 0.015 of metals */
      {"reheated gas limits what leaves", "3.0", 1.0, 0.9999, 0.0, 2.5e-6, 5.0e-4},
      {"no reheated gas, no metals leave", "0.0", 2.0, 0.4, 0.0, 0.02, 0.0},
      {"gas made wholly of metals", "3.0", 2.0, 2.0, 0.0, 0.0, 0.0},
      {"no cold gas", "3.0", 0.0, 0.0, 0.0, 0.0, 0.0},
  };

  for (size_t i = 0; i < sizeof(rows) / sizeof(rows[0]); i++) {
    configure("0.03", "0.5", rows[i].epsilon);
    TEST_ASSERT(sage16rate_metal_yield_init() == 0, "init should succeed");
    struct GalaxyData galaxy = {0}, central_galaxy = {0};
    galaxy.ColdGas = rows[i].cold;
    galaxy.MetalsColdGas = rows[i].metals;
    /* The satellite's own halo mass, and the central's metals, play no part */
    const struct Halo halo = {.Type = 1, .dT = 0.5, .Mvir = 77.0, .galaxy = &galaxy};
    central_galaxy.ColdGas = central_galaxy.MetalsColdGas = 1.0;
    const struct Halo central = {
        .Type = 0, .dT = 0.5, .Mvir = rows[i].central_mvir, .galaxy = &central_galaxy};
    const struct RateContext ctx = {.central = &central, .params = &MimicConfig};
    double c[NUM_TRANSFERS] = {0.0};
    TEST_ASSERT(sage16rate_metal_yield_rates(&ctx, &halo, c) == 0, "the law should succeed");
    TEST_ASSERT(fabs(c[TO_COLD_GAS] - rows[i].to_cold_gas) <= 1e-11 * rows[i].to_cold_gas,
                rows[i].name);
    TEST_ASSERT(fabs(c[TO_CENTRAL] - rows[i].to_central) <= 1e-11 * rows[i].to_central + 1e-100,
                rows[i].name);
    check_memory_leaks();
  }
  return TEST_PASS;
}

int test_coefficients_are_finite(void) {
  static const double contents[] = {0.0, 1.0e-30, 1.0};
  static const double metallicities[] = {0.0, 0.02, 1.0, 1.0000001};
  static const double intervals[] = {0.5, 0.0, -1.0};
  static const double velocities[] = {0.0, 170.0};
  static const double masses[] = {0.0, 100.0};
  configure("0.03", "0.5", "3.0");
  TEST_ASSERT(sage16rate_metal_yield_init() == 0, "init should succeed");

  for (int n = 0; n < 3 * 4 * 3 * 3 * 2 * 2 * 2; n++) {
    int k = n;
    struct GalaxyData galaxy = {0}, central_galaxy = {0};
    struct Halo halo = {.Type = 1, .galaxy = &galaxy};
    struct Halo central = {.Type = 0, .galaxy = &central_galaxy};
    galaxy.ColdGas = contents[k % 3], k /= 3;
    galaxy.MetalsColdGas = metallicities[k % 4] * galaxy.ColdGas, k /= 4;
    halo.dT = intervals[k % 3], k /= 3;
    central.dT = intervals[k % 3], k /= 3;
    halo.Vvir = halo.Rvir = velocities[k % 2], k /= 2;
    central.Vvir = central.Rvir = velocities[k % 2], k /= 2;
    central.Mvir = masses[k % 2];
    const struct RateContext ctx = {.central = &central, .params = &MimicConfig};
    double c[NUM_TRANSFERS] = {0.0};
    TEST_ASSERT(sage16rate_metal_yield_rates(&ctx, &halo, c) == 0, "the law should succeed");
    for (int t = 0; t < NUM_TRANSFERS; t++) {
      TEST_ASSERT(isfinite(c[t]) && c[t] >= 0.0, "each coefficient must be finite and >= 0");
    }
    const int carries = galaxy.MetalsColdGas < galaxy.ColdGas;
    TEST_ASSERT((c[TO_COLD_GAS] > 0.0) == carries && (c[TO_CENTRAL] > 0.0) == carries,
                "metals are made where there is metal-free cold gas, and only there");
  }
  check_memory_leaks();
  return TEST_PASS;
}

int test_metals_made(void) {
  static const char *fractions[] = {"0.0", "0.5", "1.0"};
  for (int i = 0; i < 3; i++) {
    configure("0.025", fractions[i], "3.0");
    TEST_ASSERT(start_rate_phase() == 0, "start-up should succeed");
    struct RateGroup group;
    rate_group_create(&group, 1, 4);
    /* So short an interval that about 1e-5 of the gas forms stars and Z stays below 1e-6 */
    set_halo(&group.ws.halos[0], 120.0, 3.0e-8);
    struct GalaxyData *g = group.ws.halos[0].galaxy;
    g->ColdGas = 5.0;
    g->HotGas = 2.0;
    rate_group_run_snapshot(&group);

    const double formed = g->DiscStarsFormed / (1.0 - 0.4);
    const double made = live_metals(group.ws.halos, 1);
    printf("  FracZleaveDisk %s: formed %.6e, metals made %.15e, over Yield * formed %.9f\n",
           fractions[i], formed, made, made / (0.025 * formed));
    TEST_ASSERT(formed > 1e-6, "stars should form");
    TEST_ASSERT(g->MetalsColdGas < 1e-6 * g->ColdGas, "the gas should stay nearly metal-free");
    TEST_ASSERT(fabs(made - 0.025 * formed) <= 1e-6 * 0.025 * formed,
                "the metals made should be Yield times the gross mass of stars formed");
    /* The metals that left the disc are in the central's gas: a share f = FracZleaveDisk */
    const double left = (g->MetalsHotGas + g->MetalsEjectedGas) / made;
    TEST_ASSERT(fabs(left - atof(fractions[i])) <= 1e-4, "the share f should leave the disc");

    rate_group_destroy(&group);
    check_memory_leaks();
  }
  return TEST_PASS;
}

int test_rich_gas_stays_within_bounds(void) {
  static const double metallicities[] = {0.0, 0.5, 0.999, 1.0};
  static const char *fractions[] = {"0.0", "0.5", "1.0"};
  static const char *epsilons[] = {"0.0", "0.1", "3.0"};

  for (int n = 0; n < 4 * 3 * 3; n++) {
    const double metallicity = metallicities[n % 4];
    /* A yield of 0.9 fills the gas with metals within the snapshot */
    configure("0.9", fractions[(n / 4) % 3], epsilons[n / 12]);
    TEST_ASSERT(start_rate_phase() == 0, "start-up should succeed");
    struct RateGroup group;
    rate_group_create(&group, 1, 5);
    set_halo(&group.ws.halos[0], 120.0, 0.003);
    struct GalaxyData *g = group.ws.halos[0].galaxy;
    g->ColdGas = 5.0;
    g->MetalsColdGas = metallicity * 5.0;
    const double baryons = live_baryons(group.ws.halos, 1);
    rate_group_run_snapshot(&group);

    TEST_ASSERT(g->DiscStarsFormed > 0.1, "stars should form");
    TEST_ASSERT(nothing_negative(g), "nothing should be negative");
    TEST_ASSERT(within_output_bound(g), "no tracer should exceed its parent");
    TEST_ASSERT(fabs(live_baryons(group.ws.halos, 1) - baryons) <= 1e-12 * baryons,
                "the yield should add no mass");
    /* The halo mass is 0, so f is FracZleaveDisk: metals stay in the disc unless f is 1, and leave
     * it when f is not 0 and gas is reheated */
    const int disc_keeps = (n / 4) % 3 != 2, disc_loses = (n / 4) % 3 != 0 && n / 12 != 0;
    const double made = live_metals(group.ws.halos, 1) - metallicity * 5.0;
    if (metallicity < 1.0 && (disc_keeps || disc_loses)) {
      TEST_ASSERT(made > 1e-6, "metals should be made");
    } else {
      TEST_ASSERT(fabs(made) <= 5e-12, "without metal-free gas to carry them none should be made");
    }
    TEST_ASSERT(!(metallicity < 1.0 && disc_keeps) ||
                    g->MetalsColdGas > (metallicity + 1e-6) * g->ColdGas,
                "the cold gas should be enriched");
    rate_group_destroy(&group);
    check_memory_leaks();
  }
  return TEST_PASS;
}

int test_nearly_empty_central(void) {
  static const double hot[] = {0.0, 1.0e-20, 1.0e-9};
  static const double metallicities[] = {0.0, 0.02, 0.9999};
  static const double central_velocities[] = {90.0, 300.0}; /* with and without ejection */
  static const double satellite_intervals[] = {0.0005, 0.002};

  for (int n = 0; n < 3 * 3 * 2 * 2; n++) {
    configure("0.03", "0.5", "3.0");
    TEST_ASSERT(start_rate_phase() == 0, "start-up should succeed");
    struct RateGroup group;
    rate_group_create(&group, 2, 5);
    struct Halo *central = &group.ws.halos[0], *satellite = &group.ws.halos[1];
    const double central_vvir = central_velocities[(n / 9) % 2];
    set_halo(central, central_vvir, 0.001);
    set_halo(satellite, 120.0, satellite_intervals[n / 18]);
    central->galaxy->HotGas = hot[n % 3];
    satellite->galaxy->ColdGas = 5.0;
    satellite->galaxy->MetalsColdGas = metallicities[(n / 3) % 3] * 5.0;
    const double baryons = live_baryons(group.ws.halos, 2);
    rate_group_run_snapshot(&group);

    TEST_ASSERT(satellite->galaxy->DiscStarsFormed > 0.01, "the satellite should form stars");
    TEST_ASSERT(central->galaxy->MetalsHotGas > 0.0, "metals should reach the central");
    TEST_ASSERT((central->galaxy->EjectedGas > 0.0) == (central_vvir < 158.0),
                "only a shallow potential should lose gas");
    TEST_ASSERT(satellite->galaxy->HotGas == 0.0 && satellite->galaxy->EjectedGas == 0.0,
                "the central should receive all the gas");
    for (int i = 0; i < 2; i++) {
      TEST_ASSERT(nothing_negative(group.ws.halos[i].galaxy), "nothing should be negative");
      TEST_ASSERT(within_output_bound(group.ws.halos[i].galaxy),
                  "no tracer should exceed its parent");
    }
    TEST_ASSERT(fabs(live_baryons(group.ws.halos, 2) - baryons) <= 1e-12 * baryons,
                "the group should keep its mass");
    rate_group_destroy(&group);
    check_memory_leaks();
  }
  return TEST_PASS;
}

int test_init_refuses_full_recycling(void) {
  static const struct {
    const char *value;
    int accepted;
  } rows[] = {{"1", 0}, {"-0.1", 0}, {"0", 1}, {"0.43", 1}};

  for (size_t i = 0; i < sizeof(rows) / sizeof(rows[0]); i++) {
    configure("0.03", "0.5", "3.0");
    set_test_parameter("RecycleFraction", rows[i].value);
    FILE *capture = tmpfile();
    TEST_ASSERT(capture != NULL, "a temporary file should open");
    FILE *old_out = set_log_output(capture);
    const int rc = sage16rate_metal_yield_init();
    set_log_output(old_out);
    const char *log = read_captured_log(capture);
    fclose(capture);
    TEST_ASSERT((rc == 0) == (rows[i].accepted != 0), rows[i].value);
    TEST_ASSERT(rows[i].accepted || strstr(log, "RecycleFraction") != NULL,
                "the message should name the parameter");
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
  TEST_RUN(test_rich_gas_stays_within_bounds);
  TEST_RUN(test_nearly_empty_central);
  TEST_RUN(test_init_refuses_full_recycling);

  TEST_SUMMARY();

  return TEST_RESULT();
}
