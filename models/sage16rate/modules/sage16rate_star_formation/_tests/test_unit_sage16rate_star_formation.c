/**
 * @file    test_unit_sage16rate_star_formation.c
 * @brief   Unit tests for the rate laws of star formation, reheating and ejection
 *
 * The laws are called directly and the three coefficients are compared with values worked out by
 * hand from the laws. SfrEfficiency is 0.05, StarFormingDiskFactor 2, RecycleFraction 0.4 and
 * FeedbackReheatingEpsilon 3 throughout.
 *
 * Most rows share one disc, Vvir = 200 km/s and DiskScaleRadius = 1/128 Mpc/h, so that
 * r_disc = 1/64, crit = 0.19 * 200 / 64 = 0.59375 and t_disc = 1/12800. With one unit of gas above
 * crit, SFR = 0.05 * 12800 = 640, of which 0.6 * 640 = 384 stays in stars and 1920 is reheated.
 *
 * A FeedbackEjectionEfficiency of 0.3 gives energy = 0.3 * 5e-3 * 1e51 / 1.989e33 / 1e10
 * = 75414.7813 (km/s)^2, so that supernovae can eject gas from a halo of less than 158.55 km/s. A
 * central of 100 km/s and 0.126 Mpc/h has D = (7.54147813 - 3) * 640 = 2906.546003 and t_wind =
 * 0.126 / 630 = 2e-4.
 *
 * Test cases:
 *   - test_law_values: gas below, at and above the critical mass, for a central and a satellite;
 *     intervals that differ; hot gas that is plentiful, scarce or absent; shallow and deep
 *     potentials; no ejection efficiency
 *   - test_coefficients_are_finite: every kind of degenerate row or central gives finite
 *     coefficients of at least 0
 *   - test_ejected_mass_across_two_clocks: through the rate phase, a satellite whose interval is
 *     half, equal to and twice the central's ejects the mass its own stars call for
 *   - test_startup_checks_the_parameters: module_system_init() refuses a RecycleFraction of 1 and
 *     a StarFormingDiskFactor of 0, or values outside their ranges, and names the parameter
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

extern int sage16rate_star_formation_init(void);
extern int sage16rate_star_formation_rates(const struct RateContext *ctx, const struct Halo *halo,
                                           double *coefficients);

#define STARS SAGE16RATE_STAR_FORMATION_TRANSFER_STARS
#define REHEATING SAGE16RATE_STAR_FORMATION_TRANSFER_REHEATING
#define EJECTION SAGE16RATE_STAR_FORMATION_TRANSFER_EJECTION
#define NUM_TRANSFERS SAGE16RATE_STAR_FORMATION_NUM_TRANSFERS

/** The disc scale radius of the hand-worked rows, exact in binary [Mpc/h] */
#define SCALE_RADIUS 0.0078125f

static void configure(const char *ejection_efficiency) {
  rate_pipeline_reset();
  set_test_parameter("SfrEfficiency", "0.05");
  set_test_parameter("StarFormingDiskFactor", "2.0");
  set_test_parameter("RecycleFraction", "0.4");
  set_test_parameter("FeedbackReheatingEpsilon", "3.0");
  set_test_parameter("FeedbackEjectionEfficiency", ejection_efficiency);
}

/** Relative agreement, or both 0 */
static int agrees(double value, double expected) {
  return fabs(value - expected) <= 1e-9 * fabs(expected);
}

int test_law_values(void) {
  static const struct {
    const char *name;
    int type;
    const char *ejection_efficiency;
    double cold, dT;                   /* the galaxy, of 200 km/s */
    double central_vvir, central_rvir; /* the central's halo */
    double central_hot, central_dT;    /* its hot gas and interval */
    double stars, reheating, ejection; /* expected */
  } rows[] = {
      {"below the critical mass", 1, "0.3", 0.5, 0.5, 100.0, 0.126, 1.0, 0.5, 0.0, 0.0, 0.0},
      {"at the critical mass", 1, "0.3", 0.59375, 0.5, 100.0, 0.126, 1.0, 0.5, 0.0, 0.0, 0.0},
      /* 384 / 1.59375, 1920 / 1.59375, 2906.546003 / (1 + 2906.546003 * 2e-4) */
      {"above it", 1, "0.3", 1.59375, 0.5, 100.0, 0.126, 1.0, 0.5, 240.941176471, 1204.70588235,
       1838.06304416},
      /* the demand is doubled inside the limit: 5813.092006 / (1 + 5813.092006 * 2e-4), which is
       * less than twice the row above */
      {"a satellite of twice the central's interval", 1, "0.3", 1.59375, 0.5, 100.0, 0.126, 1.0,
       0.25, 240.941176471, 1204.70588235, 2687.98785897},
      /* 1453.273001 / (1 + 1453.273001 * 2e-4) */
      {"a satellite of half the central's interval", 1, "0.3", 1.59375, 0.25, 100.0, 0.126, 1.0,
       0.5, 240.941176471, 1204.70588235, 1125.99684003},
      /* an orphan forms stars as any galaxy does */
      {"an orphan", 2, "0.3", 1.59375, 0.5, 100.0, 0.126, 1.0, 0.5, 240.941176471, 1204.70588235,
       1838.06304416},
      /* what is left of the hot gas drains on t_wind */
      {"a central with no hot gas", 1, "0.3", 1.59375, 0.5, 100.0, 0.126, 0.0, 0.5, 240.941176471,
       1204.70588235, 5000.0},
      /* 2906.546003 / (1e6 + 0.58) */
      {"a central with plenty of hot gas", 1, "0.3", 1.59375, 0.5, 100.0, 0.126, 1.0e6, 0.5,
       240.941176471, 1204.70588235, 0.00290654431342},
      /* 75414.7813 / 200^2 = 1.885 is less than the 3 units already reheated */
      {"a central of deep potential", 1, "0.3", 1.59375, 0.5, 200.0, 0.252, 1.0, 0.5, 240.941176471,
       1204.70588235, 0.0},
      {"no ejection efficiency", 1, "0.0", 1.59375, 0.5, 100.0, 0.126, 1.0, 0.5, 240.941176471,
       1204.70588235, 0.0},
  };

  for (size_t i = 0; i < sizeof(rows) / sizeof(rows[0]); i++) {
    configure(rows[i].ejection_efficiency);
    TEST_ASSERT(sage16rate_star_formation_init() == 0, "init should succeed");
    struct GalaxyData galaxy = {0}, central_galaxy = {0};
    galaxy.ColdGas = rows[i].cold;
    galaxy.HotGas = 7.0; /* the satellite's own hot gas plays no part */
    galaxy.DiskScaleRadius = SCALE_RADIUS;
    central_galaxy.HotGas = rows[i].central_hot;
    const struct Halo halo = {
        .Type = rows[i].type, .dT = rows[i].dT, .Vvir = 200.0, .Rvir = 0.3, .galaxy = &galaxy};
    const struct Halo central = {.Type = 0,
                                 .dT = rows[i].central_dT,
                                 .Vvir = rows[i].central_vvir,
                                 .Rvir = rows[i].central_rvir,
                                 .galaxy = &central_galaxy};
    const struct RateContext ctx = {.central = &central, .params = &MimicConfig};
    double c[NUM_TRANSFERS] = {0.0};
    TEST_ASSERT(sage16rate_star_formation_rates(&ctx, &halo, c) == 0, "the law should succeed");
    TEST_ASSERT(agrees(c[STARS], rows[i].stars), rows[i].name);
    TEST_ASSERT(agrees(c[REHEATING], rows[i].reheating), rows[i].name);
    TEST_ASSERT(agrees(c[EJECTION], rows[i].ejection), rows[i].name);
    check_memory_leaks();
  }

  /* The central itself, whose own record holds the hot gas and the potential */
  static const struct {
    const char *name;
    double vvir, rvir, cold;
    double stars, reheating, ejection;
  } centrals[] = {
      /* crit = 0.296875, t_disc = 1/6400, SFR = 320: 192 and 960 over 1.296875, and
       * 1453.273001 / (1 + 1453.273001 * 2e-4) */
      {"a central of shallow potential", 100.0, 0.126, 1.296875, 148.048192771, 740.240963855,
       1125.99684003},
      {"a central of shallow potential, at the critical mass", 100.0, 0.126, 0.296875, 0.0, 0.0,
       0.0},
      {"a central of deep potential", 200.0, 0.252, 1.59375, 240.941176471, 1204.70588235, 0.0},
      {"a central of deep potential, below the critical mass", 200.0, 0.252, 0.4, 0.0, 0.0, 0.0},
  };
  configure("0.3");
  TEST_ASSERT(sage16rate_star_formation_init() == 0, "init should succeed");
  for (size_t i = 0; i < sizeof(centrals) / sizeof(centrals[0]); i++) {
    struct GalaxyData galaxy = {0};
    galaxy.ColdGas = centrals[i].cold;
    galaxy.HotGas = 1.0;
    galaxy.DiskScaleRadius = SCALE_RADIUS;
    const struct Halo halo = {.Type = 0,
                              .dT = 0.5,
                              .Vvir = centrals[i].vvir,
                              .Rvir = centrals[i].rvir,
                              .galaxy = &galaxy};
    const struct RateContext ctx = {.central = &halo, .params = &MimicConfig};
    double c[NUM_TRANSFERS] = {0.0};
    TEST_ASSERT(sage16rate_star_formation_rates(&ctx, &halo, c) == 0, "the law should succeed");
    TEST_ASSERT(agrees(c[STARS], centrals[i].stars), centrals[i].name);
    TEST_ASSERT(agrees(c[REHEATING], centrals[i].reheating), centrals[i].name);
    TEST_ASSERT(agrees(c[EJECTION], centrals[i].ejection), centrals[i].name);
  }
  check_memory_leaks();
  return TEST_PASS;
}

int test_coefficients_are_finite(void) {
  static const double contents[] = {0.0, 1.0e-30, 1.6};
  static const float scale_radii[] = {0.0f, SCALE_RADIUS};
  static const double intervals[] = {0.5, 0.0, -1.0};
  static const double velocities[] = {0.0, 100.0};
  static const double radii[] = {0.0, 0.126};
  configure("0.3");
  TEST_ASSERT(sage16rate_star_formation_init() == 0, "init should succeed");
  int forming = 0, ejecting = 0;

  /* Every combination of the galaxy's cold gas, disc, interval, Vvir and Rvir with the central's
   * hot gas, interval, Vvir and Rvir; Mvir is 0 on both records. A metal content changes nothing in
   * these laws, and the cold gas is made wholly of metals. */
  for (int n = 0; n < 3 * 2 * 3 * 2 * 2 * 3 * 3 * 2 * 2; n++) {
    int k = n;
    struct GalaxyData galaxy = {0}, central_galaxy = {0};
    struct Halo halo = {.Type = 1, .galaxy = &galaxy};
    struct Halo central = {.Type = 0, .galaxy = &central_galaxy};
    galaxy.ColdGas = galaxy.MetalsColdGas = contents[k % 3], k /= 3;
    galaxy.DiskScaleRadius = scale_radii[k % 2], k /= 2;
    halo.dT = intervals[k % 3], k /= 3;
    halo.Vvir = velocities[k % 2], k /= 2;
    halo.Rvir = radii[k % 2], k /= 2;
    central_galaxy.HotGas = contents[k % 3], k /= 3;
    central.dT = intervals[k % 3], k /= 3;
    central.Vvir = velocities[k % 2], k /= 2;
    central.Rvir = radii[k % 2];
    const struct RateContext ctx = {.central = &central, .params = &MimicConfig};
    double c[NUM_TRANSFERS] = {0.0};
    TEST_ASSERT(sage16rate_star_formation_rates(&ctx, &halo, c) == 0, "the law should succeed");
    for (int t = 0; t < NUM_TRANSFERS; t++) {
      TEST_ASSERT(isfinite(c[t]) && c[t] >= 0.0, "each coefficient must be finite and >= 0");
    }
    const int forms = galaxy.ColdGas > 1.0 && galaxy.DiskScaleRadius > 0.0f && halo.Vvir > 0.0;
    TEST_ASSERT((c[STARS] > 0.0) == forms && (c[REHEATING] > 0.0) == forms,
                "stars form from gas above the critical mass of a disc, and only there");
    const int ejects =
        forms && halo.dT > 0.0 && central.dT > 0.0 && central.Vvir > 0.0 && central.Rvir > 0.0;
    TEST_ASSERT((c[EJECTION] > 0.0) == ejects,
                "ejection also needs both intervals and the central's halo");
    /* 1 / t_wind = 5000 */
    TEST_ASSERT(c[EJECTION] <= 5000.0 * (1.0 + 1e-15), "one galaxy ejects on t_wind at most");
    forming += forms;
    ejecting += ejects;
  }
  TEST_ASSERT(forming > 0 && ejecting > 0, "some rows should form stars and eject gas");
  check_memory_leaks();
  return TEST_PASS;
}

/* The central holds the hot gas and forms no stars; the satellite's supernovae eject that gas over
 * the central's interval. With hot gas to spare the satellite ejects
 * energy / Vvir_c^2 - eps = 7.54147812971 - 3 units per unit of stars it forms, whatever the ratio
 * of the intervals.
 *
 * Tolerance. limited_rate lowers the flux by the fraction x / (1 + x), with x = r * D * t_wind /
 * Hot_c. At the start D = 4.5415 * 640 * (5 - 0.59375) = 12807, its largest value, so that for
 * r = 2, t_wind = 2e-4 and Hot_c = 1e6 the deficit is at most 5.2e-6. The integrator adds rounding
 * only: it forms both amounts from the same stages with the same weights, so its error in the stars
 * is also its error in the ejected gas and leaves their ratio alone. */
int test_ejected_mass_across_two_clocks(void) {
  enum { ROWS = 3 };
  static const double interval_ratios[ROWS] = {0.5, 1.0, 2.0};
  const double tolerance = 6.0e-6;
  const double central_dT = 0.0004;
  double ejected[ROWS], expected[ROWS];

  for (int i = 0; i < ROWS; i++) {
    configure("0.3");
    test_phase_add("flows", "sage16rate_star_formation", PROCESSING_MODE_RATES);
    TEST_ASSERT(module_system_init() == 0, "start-up should succeed");
    struct RateGroup group;
    rate_group_create(&group, 2, 4);
    struct Halo *central = &group.ws.halos[0], *satellite = &group.ws.halos[1];
    central->dT = central_dT;
    central->Vvir = 100.0;
    central->Rvir = 0.126;
    central->galaxy->HotGas = 1.0e6;
    satellite->dT = interval_ratios[i] * central_dT;
    satellite->Vvir = 200.0;
    satellite->Rvir = 0.252;
    satellite->galaxy->DiskScaleRadius = SCALE_RADIUS;
    satellite->galaxy->ColdGas = 5.0;
    rate_group_run_snapshot(&group);

    const double formed = satellite->galaxy->StellarMass / 0.6;
    ejected[i] = central->galaxy->EjectedGas;
    expected[i] = 4.54147812971 * formed;
    printf("  dT / dT_c = %.1f: formed %.6f, ejected %.6f, over expected %.9f\n",
           interval_ratios[i], formed, ejected[i], ejected[i] / expected[i]);
    TEST_ASSERT(formed > 0.1, "the satellite should form stars");
    rate_group_destroy(&group);
    check_memory_leaks();
  }
  for (int i = 0; i < ROWS; i++) {
    TEST_ASSERT(fabs(ejected[i] - expected[i]) <= tolerance * expected[i],
                "the mass ejected should be what the satellite's own stars call for");
  }
  return TEST_PASS;
}

int test_startup_checks_the_parameters(void) {
  static const struct {
    const char *name, *value, *range; /* range NULL where the value is accepted */
  } rows[] = {
      {"RecycleFraction", "1", "[0, 1)"},         {"RecycleFraction", "1.5", "[0, 1)"},
      {"RecycleFraction", "-0.1", "[0, 1)"},      {"RecycleFraction", "0", NULL},
      {"RecycleFraction", "0.999", NULL},         {"StarFormingDiskFactor", "0", "(0, 10]"},
      {"StarFormingDiskFactor", "-1", "(0, 10]"}, {"StarFormingDiskFactor", "10.5", "(0, 10]"},
      {"StarFormingDiskFactor", "0.01", NULL},    {"StarFormingDiskFactor", "10", NULL}};

  for (size_t i = 0; i < sizeof(rows) / sizeof(rows[0]); i++) {
    configure("0.3");
    set_test_parameter(rows[i].name, rows[i].value);
    test_phase_add("flows", "sage16rate_star_formation", PROCESSING_MODE_RATES);

    FILE *capture = tmpfile();
    TEST_ASSERT(capture != NULL, "a temporary file should open");
    FILE *old_out = set_log_output(capture);
    const int rc = module_system_init();
    set_log_output(old_out);
    const char *log = read_captured_log(capture);
    fclose(capture);

    if (rows[i].range == NULL) {
      TEST_ASSERT(rc == 0, "start-up should accept the value");
      module_system_cleanup();
    } else {
      TEST_ASSERT(rc != 0, "start-up should refuse the value");
      TEST_ASSERT(strstr(log, rows[i].name) != NULL && strstr(log, rows[i].range) != NULL,
                  "the message should name the parameter and its range");
      test_free_substep_phases();
    }
    check_memory_leaks();
  }
  return TEST_PASS;
}

int main(void) {
  initialize_error_handling(LOG_LEVEL_WARNING, NULL);
  printf("============================================================\n");
  printf("UNIT TEST: Star Formation and Supernova Rate Laws\n");
  printf("============================================================\n");

  TEST_RUN(test_law_values);
  TEST_RUN(test_coefficients_are_finite);
  TEST_RUN(test_ejected_mass_across_two_clocks);
  TEST_RUN(test_startup_checks_the_parameters);

  TEST_SUMMARY();

  return TEST_RESULT();
}
