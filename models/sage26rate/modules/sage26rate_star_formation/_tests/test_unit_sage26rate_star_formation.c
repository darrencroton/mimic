/**
 * @file    test_unit_sage26rate_star_formation.c
 * @brief   Unit tests for the rate laws of star formation, reheating and ejection
 *
 * The law is called directly and its coefficients are compared with values worked out by hand from
 * the equations in the module's file comment. The parameters are those of the run files:
 * SfrEfficiency 0.05, EnhancedSFEfficiency 0.2, StarFormingDiskFactor 3, RecycleFraction 0.43,
 * FeedbackReheatingEpsilon 2.9, FeedbackEjectionEfficiency 0.3 and FFBMaxMassLoading 4, with
 * h = 0.73.
 *
 * V_w^2 = 5e-3 * 1e51 erg / 1.989e33 g = 251382.60432378 (km/s)^2, so V_w = 501.380697997 km/s, and
 * a central of Rvir = 0.25 Mpc/h drains on t_w = 0.25 / V_w = 1 / 2005.5227919873.
 *
 * Every galaxy has 1 unit of cold gas in a disc of DiskScaleRadius = 1/128 Mpc/h, most with 2 units
 * of stars outside the bulge: M_H2 = 0.026273876491782, or 0.0028194037514525 without stars. Then
 * SFR = 0.05 * M_H2 * Vvir * 128 / 3, or in a feedback-free burst 0.2 * Vvir * 128 / 3. The
 * ejection is the demand r * D over the central's diffuse gas, and 1 / t_w at most.
 *
 * Test cases:
 *   - test_law_values: both efficiencies; Vvir below 1, between 1 and 60, at 60 and above; loading
 *     at its energy ceiling and below it; energy left over for ejection or none
 *   - test_loading_limit_of_a_burst: a loading above, below and at FFBMaxMassLoading, with the
 *     reheating and the ejection that follow
 *   - test_limit_is_for_bursts_only: outside a burst no value of FFBMaxMassLoading changes a bit of
 *     the loading or of any coefficient
 *   - test_central_and_satellite: which reservoirs move, for a central and a satellite and each
 *     label; intervals that differ; a central without diffuse gas
 *   - test_coefficients_are_finite: every kind of degenerate row or central gives finite
 *     coefficients of at least 0
 *   - test_ejected_mass_across_two_clocks: through the rate phase, a satellite whose interval is
 *     half, equal to and twice the central's ejects the mass its own stars call for
 *   - test_startup_checks_the_parameters: module_system_init() refuses a RecycleFraction of 1, a
 *     StarFormingDiskFactor of 0, a FFBMaxMassLoading that is not above 0 and other values outside
 *     their ranges, and a run without FFBMaxMassLoading, and names the parameter
 */

#include "../../../../tests/framework/test_framework.h"
#include "core/module_interface.h"
#include "core/module_registry.h"
#include "include/globals.h"
#include "include/types.h"
#include "module_system/generated/rate_contracts.h"
#include "modules/sage26rate_star_formation/sage26rate_star_formation.h"
#include "util/error.h"
#include "util/memory.h"

#include <math.h>
#include <stdio.h>
#include <string.h>

#include "modules/_tests/conservation_fixture.h"
#include "modules/_tests/sage_test_fixtures.h"
#include "modules/_tests/rate_group_fixture.h"

extern int sage26rate_star_formation_init(void);
extern int sage26rate_star_formation_rates(const struct RateContext *ctx, const struct Halo *halo,
                                           double *coefficients);

#define STARS SAGE26RATE_STAR_FORMATION_TRANSFER_STARS
#define REHEATING_HOT SAGE26RATE_STAR_FORMATION_TRANSFER_REHEATING_HOT
#define REHEATING_CGM SAGE26RATE_STAR_FORMATION_TRANSFER_REHEATING_CGM
#define EJECTION_HOT SAGE26RATE_STAR_FORMATION_TRANSFER_EJECTION_HOT
#define EJECTION_CGM SAGE26RATE_STAR_FORMATION_TRANSFER_EJECTION_CGM
#define NUM_TRANSFERS SAGE26RATE_STAR_FORMATION_NUM_TRANSFERS

/** The disc scale radius of the hand-worked rows, exact in binary [Mpc/h] */
#define SCALE_RADIUS 0.0078125f

/** 1 / t_w for a central of Rvir = 0.25 [1 / time] */
static const double DRAIN_RATE = 2005.5227919873;

/** The run files' parameters, but for one, which is left out where @p value is NULL */
static void configure(const char *name, const char *value) {
  static const char *const names[] = {"SfrEfficiency",
                                      "EnhancedSFEfficiency",
                                      "StarFormingDiskFactor",
                                      "RecycleFraction",
                                      "EnergySN",
                                      "EtaSN",
                                      "FeedbackReheatingEpsilon",
                                      "FeedbackEjectionEfficiency",
                                      "FFBMaxMassLoading"};
  static const char *const values[] = {"0.05",   "0.2", "3.0", "0.43", "1.0e51",
                                       "5.0e-3", "2.9", "0.3", "4.0"};
  rate_pipeline_reset();
  set_test_units(0.73);
  for (size_t i = 0; i < sizeof(names) / sizeof(names[0]); i++) {
    const int replaced = name != NULL && strcmp(names[i], name) == 0;
    if (!replaced || value != NULL) {
      sage26rate_test_append_model_parameter(names[i], replaced ? value : values[i]);
    }
  }
}

/** Relative agreement to 1e-9; an expected 0 is exact */
static int near(const double value, const double expected) {
  return fabs(value - expected) <= 1e-9 * fabs(expected);
}

/** The law on a central of cold gas 1 and @p diffuse units of hot gas. The bulge holds 0.5 beside
 * @p stars and does not press on the disc's gas. */
static int form_stars(const int burst, const double vvir, const double redshift, const double stars,
                      const double diffuse, double *loading, double *c) {
  struct GalaxyData galaxy = {0};
  galaxy.FFBRegime = burst;
  galaxy.Regime = 1;
  galaxy.ColdGas = 1.0;
  galaxy.HotGas = diffuse;
  galaxy.StellarMass = stars + 0.5;
  galaxy.BulgeMass = 0.5;
  galaxy.DiskScaleRadius = SCALE_RADIUS;
  const struct Halo halo = {.Type = 0, .dT = 0.5, .Vvir = vvir, .Rvir = 0.25, .galaxy = &galaxy};
  const struct RateContext ctx = {.redshift = redshift, .central = &halo, .params = &MimicConfig};
  memset(c, 0, NUM_TRANSFERS * sizeof(double));
  *loading = sage26rate_star_formation_mass_loading(&halo, redshift);
  return sage26rate_star_formation_rates(&ctx, &halo, c);
}

int test_law_values(void) {
  /* The central holds 100 units of hot gas, enough to meet the demand: the ejection is D / 100 */
  static const struct {
    const char *name;
    int burst;
    double vvir, redshift, stars;
    double star_rate, reheating, ejection;
  } rows[] = {
      /* F = 0.6, eta = 1.74, e = 0.18, D = (0.18 * 25.1382604 - 1.74) * 5.60509365 = 15.6095518 */
      {"above 60 km/s", 0, 100.0, 0.0, 2.0, 3.1949033814007, 9.7528629537494, 0.15609551759283},
      /* F = 1, D = (0.3 * 69.8285012 - 2.9) * 3.36305619 */
      {"at 60 km/s", 0, 60.0, 0.0, 2.0, 1.9169420288404, 9.7528629537494, 0.60698289026896},
      /* F = (2/3)^-3.2 = 3.66009223, eta = 10.6142675, e = 1.09802767 */
      {"below 60 km/s", 0, 40.0, 0.0, 2.0, 1.2779613525603, 23.797585263827, 3.6298898544123},
      /* F = 60^3.2, at 1 km/s; eta = 1420633.33 is below its ceiling of 2011060.83, and e is 2 */
      {"below 1 km/s", 0, 0.5, 0.0, 2.0, 0.015974516907003, 39813.914252834, 165.47007331682},
      /* F = 4^1.25 * 3.66009223 = 20.7046083, so 0.3 * F is above 2: D = (314.228255 - 60.043364)
       * * 2.24203746 */
      {"below 60 km/s at z = 3, e at its limit", 0, 40.0, 3.0, 2.0, 1.2779613525603,
       134.61947132734, 5.6989204847912},
      /* e = 0.09 lifts 0.566 units, less than the 0.87 reheated */
      {"no energy left over", 0, 200.0, 0.0, 2.0, 6.3898067628013, 9.7528629537494, 0.0},
      /* 2.9 * F = 15.47 is above 2 V_w^2 / Vvir^2 = 12.5691302, which it takes */
      {"loading at its energy ceiling", 0, 200.0, 9.0, 2.0, 6.3898067628013, 140.90230396129, 0.0},
      /* M_H2 = 0.0028194037514525 */
      {"a disc of gas alone", 0, 100.0, 0.0, 0.0, 0.34283949617658, 1.0465626725390,
       0.016750337089534},
      /* SFR = 853.333333: 0.57 * 853.33, 1.74 * 853.33 and D = 2376.43680 */
      {"burst above 60 km/s", 1, 100.0, 0.0, 2.0, 486.4, 1484.8, 23.764368024133},
      /* The burst does not look at the stars */
      {"burst in a disc of gas alone", 1, 100.0, 0.0, 0.0, 486.4, 1484.8, 23.764368024133},
      /* F = 9^1.25 * 3.66009223 would load 165.460055, and the burst takes 4; e = 2 and
       * D = (314.228255 - 4) * 341.333333 */
      {"burst below 60 km/s at z = 8", 1, 40.0, 8.0, 2.0, 194.56, 1365.3333333333, 1058.9124451148},
      /* The energy ceiling, 12.5691302, is above 4 too: D = (1.60045147 * 6.28456511 - 4) *
       * 1706.66667 */
      {"burst with an energy ceiling above its limit", 1, 200.0, 9.0, 2.0, 972.8, 6826.6666666667,
       103.39228090873},
  };

  configure(NULL, NULL);
  TEST_ASSERT(sage26rate_star_formation_init() == 0, "init should succeed");
  for (size_t i = 0; i < sizeof(rows) / sizeof(rows[0]); i++) {
    double loading, c[NUM_TRANSFERS];
    TEST_ASSERT(form_stars(rows[i].burst, rows[i].vvir, rows[i].redshift, rows[i].stars, 100.0,
                           &loading, c) == 0,
                "the law should succeed");
    CASE_ASSERT(near(c[STARS], rows[i].star_rate), rows[i].name, "stars");
    CASE_ASSERT(near(c[REHEATING_HOT], rows[i].reheating), rows[i].name, "reheating");
    CASE_ASSERT(near(c[EJECTION_HOT], rows[i].ejection), rows[i].name, "ejection");
    CASE_ASSERT(c[REHEATING_CGM] == 0.0 && c[EJECTION_CGM] == 0.0, rows[i].name, "no CGM moves");
  }
  check_memory_leaks();
  return TEST_PASS;
}

/* The central holds 100 units of diffuse gas, so the ejection is D / 100. The rows are at redshift
 * 0, and their comments give D = max(0, e V_w^2 / Vvir^2 - eta) * SFR. */
int test_loading_limit_of_a_burst(void) {
  static const struct {
    const char *name, *limit;
    double vvir;
    double loading, reheating, ejection;
  } rows[] = {
      /* 10.6142675 without a limit; D = (172.515659 - 4) * 341.333333 */
      {"above the limit", "4.0", 40.0, 4.0, 1365.3333333333, 575.20011709076},
      /* D = (4.52488688 - 1.74) * 853.333333 */
      {"below the limit", "4.0", 100.0, 1.74, 1484.8, 23.764368024133},
      /* D = (20.9485504 - 2.9) * 512, then (20.9485504 - 2) * 512 */
      {"at the limit", "2.9", 60.0, 2.9, 1484.8, 92.408577844813},
      {"the same galaxy above a limit of 2", "2.0", 60.0, 2.0, 1024.0, 97.016577844813},
      /* 0.565610860 units could be lifted: less than the 0.87 reheated, more than a limit of 0.5 */
      {"no energy left over, below the limit", "4.0", 200.0, 0.87, 1484.8, 0.0},
      {"energy left over by the limit", "0.5", 200.0, 0.5, 853.33333333333, 1.1197586726998},
  };
  for (size_t i = 0; i < sizeof(rows) / sizeof(rows[0]); i++) {
    configure("FFBMaxMassLoading", rows[i].limit);
    TEST_ASSERT(sage26rate_star_formation_init() == 0, "init should succeed");
    double loading, c[NUM_TRANSFERS];
    TEST_ASSERT(form_stars(1, rows[i].vvir, 0.0, 2.0, 100.0, &loading, c) == 0,
                "the law should succeed");
    CASE_ASSERT(near(loading, rows[i].loading), rows[i].name, "the loading");
    CASE_ASSERT(near(c[STARS], 0.57 * 0.2 * rows[i].vvir * 128.0 / 3.0), rows[i].name,
                "the limit does not touch the stars");
    CASE_ASSERT(near(c[REHEATING_HOT], rows[i].reheating), rows[i].name, "reheating");
    CASE_ASSERT(near(c[EJECTION_HOT], rows[i].ejection), rows[i].name, "ejection");
    check_memory_leaks();
  }
  return TEST_PASS;
}

/* 1e-6 is below every loading here and 1e30 above every one */
int test_limit_is_for_bursts_only(void) {
  enum { VELOCITIES = 7, REDSHIFTS = 3, VALUES = NUM_TRANSFERS + 1 };
  static const char *const limits[] = {"4.0", "1.0e-6", "1.0e30"};
  static const double velocities[VELOCITIES] = {0.5, 20.0, 40.0, 60.0, 100.0, 200.0, 1000.0};
  static const double redshifts[REDSHIFTS] = {0.0, 2.0, 8.0};
  static double first[2][VELOCITIES][REDSHIFTS][VALUES];
  int changed_bursts = 0;

  for (int k = 0; k < 3; k++) {
    configure("FFBMaxMassLoading", limits[k]);
    TEST_ASSERT(sage26rate_star_formation_init() == 0, "init should succeed");
    for (int n = 0; n < 2 * VELOCITIES * REDSHIFTS; n++) {
      const int burst = n % 2, v = (n / 2) % VELOCITIES, z = n / (2 * VELOCITIES);
      double values[VALUES];
      TEST_ASSERT(form_stars(burst, velocities[v], redshifts[z], 2.0, 100.0, &values[NUM_TRANSFERS],
                             values) == 0,
                  "the law should succeed");
      if (k == 0) {
        memcpy(first[burst][v][z], values, sizeof(values));
        continue;
      }
      const int same = memcmp(first[burst][v][z], values, sizeof(values)) == 0;
      TEST_ASSERT(burst || same, "outside a burst the limit must change no bit");
      changed_bursts += burst && !same;
    }
    check_memory_leaks();
  }
  TEST_ASSERT(changed_bursts > 0, "the limit should change some bursts");
  return TEST_PASS;
}

/* The galaxy of "above 60 km/s", or its burst, with D = 15.609551759283 or 2376.4368024133. The
 * ejection is r D / diffuse, and DRAIN_RATE at most. */
int test_central_and_satellite(void) {
  static const struct {
    const char *name;
    int burst, type;
    double dT, central_dT, diffuse;
    double ejection;
  } rows[] = {
      {"a central", 0, 0, 0.5, 0.5, 1.0, 15.609551759283},
      {"a satellite", 0, 1, 0.5, 0.5, 1.0, 15.609551759283},
      {"an orphan", 0, 2, 0.5, 0.5, 1.0, 15.609551759283},
      {"a central in a burst", 1, 0, 0.5, 0.5, 2.0, 1188.2184012066},
      {"a satellite in a burst", 1, 1, 0.5, 0.5, 2.0, 1188.2184012066},
      /* A burst asks more of 1 unit of gas than that can give on t_w */
      {"a burst at the limit", 1, 1, 0.5, 0.5, 1.0, 2005.5227919873},
      {"a satellite of twice the interval", 0, 1, 0.5, 0.25, 1.0, 31.219103518566},
      {"a satellite of half the interval", 0, 1, 0.25, 0.5, 1.0, 7.8047758796415},
      /* r stands inside the limit: outside it these would be twice and half the limit */
      {"a burst of twice the interval", 1, 1, 0.5, 0.25, 1.0, 2005.5227919873},
      {"a burst of half the interval", 1, 1, 0.25, 0.5, 1.0, 1188.2184012066},
      /* An empty central would drain on t_w, whatever the demand */
      {"a central without diffuse gas", 0, 1, 0.5, 0.5, 0.0, 2005.5227919873},
      {"a burst, and a central without diffuse gas", 1, 1, 0.5, 0.5, 0.0, 2005.5227919873},
      {"a central with plenty", 0, 1, 0.5, 0.5, 1.0e6, 1.5609551759283e-5},
      {"a burst, and a central with plenty", 1, 1, 0.5, 0.5, 1.0e6, 2.3764368024133e-3},
  };
  configure(NULL, NULL);
  TEST_ASSERT(sage26rate_star_formation_init() == 0, "init should succeed");

  for (size_t i = 0; i < 2 * sizeof(rows) / sizeof(rows[0]); i++) {
    const size_t k = i / 2;
    const int regime = (int)(i % 2);
    char name[128];
    snprintf(name, sizeof(name), "%s, the central labelled %d", rows[k].name, regime);
    struct GalaxyData galaxy = {0}, central_galaxy = {0};
    struct GalaxyData *at_center = rows[k].type == 0 ? &galaxy : &central_galaxy;
    galaxy.FFBRegime = rows[k].burst;
    galaxy.ColdGas = 1.0;
    galaxy.StellarMass = 2.0;
    galaxy.DiskScaleRadius = SCALE_RADIUS;
    /* A satellite's own label and diffuse gas play no part; nor does the central's other gas */
    galaxy.Regime = 1 - regime;
    galaxy.HotGas = galaxy.CGMgas = 7.0;
    at_center->Regime = regime;
    at_center->HotGas = regime == 1 ? rows[k].diffuse : 33.0;
    at_center->CGMgas = regime == 0 ? rows[k].diffuse : 33.0;
    const struct Halo halo = {
        .Type = rows[k].type, .dT = rows[k].dT, .Vvir = 100.0, .Rvir = 0.25, .galaxy = &galaxy};
    /* The potential that counts is the galaxy's own, and the crossing time the central's */
    const struct Halo other = {.Type = 0,
                               .dT = rows[k].central_dT,
                               .Vvir = 300.0,
                               .Rvir = 0.25,
                               .galaxy = &central_galaxy};
    const struct RateContext ctx = {.central = rows[k].type == 0 ? &halo : &other,
                                    .params = &MimicConfig};
    double c[NUM_TRANSFERS] = {0.0};
    TEST_ASSERT(sage26rate_star_formation_rates(&ctx, &halo, c) == 0, "the law should succeed");

    const double stars = rows[k].burst ? 486.4 : 3.1949033814007;
    const double reheating = rows[k].burst ? 1484.8 : 9.7528629537494;
    CASE_ASSERT(near(c[STARS], stars), name, "stars");
    CASE_ASSERT(near(c[regime == 0 ? REHEATING_CGM : REHEATING_HOT], reheating), name,
                "reheated gas joins the reservoir the central's label names");
    CASE_ASSERT(near(c[regime == 0 ? EJECTION_CGM : EJECTION_HOT], rows[k].ejection), name,
                "and is ejected from it");
    CASE_ASSERT(c[regime == 0 ? REHEATING_HOT : REHEATING_CGM] == 0.0 &&
                    c[regime == 0 ? EJECTION_HOT : EJECTION_CGM] == 0.0,
                name, "the other reservoir is left alone");
  }
  check_memory_leaks();
  return TEST_PASS;
}

int test_coefficients_are_finite(void) {
  static const double contents[] = {0.0, 1.0e-30, 1.6};
  static const float scale_radii[] = {0.0f, 1.0e-30f, SCALE_RADIUS};
  static const double intervals[] = {0.5, 0.0, -1.0};
  static const double velocities[] = {0.0, 1.0e-3, 100.0};
  static const double radii[] = {0.0, 0.25};
  static const double redshifts[] = {0.0, 20.0};
  configure(NULL, NULL);
  TEST_ASSERT(sage26rate_star_formation_init() == 0, "init should succeed");
  int forming = 0, ejecting = 0;
  const int rows = 3 * 3 * 3 * 3 * 2 * 3 * 3 * 3 * 2 * 2 * 2 * 2;

  /* Every combination of the galaxy's cold gas, disc, interval, Vvir and Rvir with the central's
   * diffuse gas, interval, Vvir and Rvir, the two labels and the redshift. The cold gas is made
   * wholly of metals, and the galaxy has as many stars as cold gas. */
  for (int n = 0; n < rows; n++) {
    int k = n;
    struct GalaxyData galaxy = {0}, central_galaxy = {0};
    struct Halo halo = {.Type = 1, .galaxy = &galaxy};
    struct Halo central = {.Type = 0, .galaxy = &central_galaxy};
    galaxy.ColdGas = galaxy.MetalsColdGas = galaxy.StellarMass = contents[k % 3], k /= 3;
    galaxy.DiskScaleRadius = scale_radii[k % 3], k /= 3;
    halo.dT = intervals[k % 3], k /= 3;
    halo.Vvir = velocities[k % 3], k /= 3;
    halo.Rvir = radii[k % 2], k /= 2;
    central_galaxy.HotGas = central_galaxy.CGMgas = contents[k % 3], k /= 3;
    central.dT = intervals[k % 3], k /= 3;
    central.Vvir = velocities[k % 3], k /= 3;
    central.Rvir = radii[k % 2], k /= 2;
    central_galaxy.Regime = k % 2, k /= 2;
    galaxy.FFBRegime = k % 2, k /= 2;
    const struct RateContext ctx = {
        .redshift = redshifts[k % 2], .central = &central, .params = &MimicConfig};
    double c[NUM_TRANSFERS] = {0.0};
    TEST_ASSERT(sage26rate_star_formation_rates(&ctx, &halo, c) == 0, "the law should succeed");
    for (int t = 0; t < NUM_TRANSFERS; t++) {
      TEST_ASSERT(isfinite(c[t]) && c[t] >= 0.0, "each coefficient must be finite and >= 0");
    }
    const int forms = galaxy.ColdGas > 0.0 && galaxy.DiskScaleRadius > 0.0f && halo.Vvir > 0.0;
    TEST_ASSERT((c[STARS] > 0.0) == forms && (c[REHEATING_HOT] + c[REHEATING_CGM] > 0.0) == forms,
                "stars form wherever a disc holds cold gas, and only there");
    const double ejection = c[EJECTION_HOT] + c[EJECTION_CGM];
    TEST_ASSERT(ejection == 0.0 ||
                    (forms && halo.dT > 0.0 && central.dT > 0.0 && central.Rvir > 0.0),
                "ejection also needs both intervals and the central's radius");
    TEST_ASSERT(ejection <= DRAIN_RATE * (1.0 + 1e-12), "one galaxy ejects on t_w at most");
    forming += forms;
    ejecting += ejection > 0.0;
  }
  printf("  %d rows, %d form stars, %d eject gas\n", rows, forming, ejecting);
  TEST_ASSERT(forming > 0 && ejecting > 0, "some rows should form stars and eject gas");
  check_memory_leaks();
  return TEST_PASS;
}

/* The central holds diffuse gas and forms no stars; the satellite's supernovae eject that gas over
 * the central's interval. With gas to spare the satellite ejects 0.18 * 25.1382604323780 - 1.74 =
 * 2.78488687782804 units per unit of stars it forms, whatever the ratio of the intervals.
 *
 * Tolerance. At the start the satellite's SFR is a burst's, 0.2 * 100 * 128 / 3 * 5 = 4267, so D is
 * at most 11883, and over t_w = 5e-4 even twice that is far less than the 1e6 of diffuse gas: the
 * ejection meets its demand in full. The integrator forms both amounts from the same stages with
 * the same weights, so its error in the stars is also its error in the ejected gas and leaves their
 * ratio alone. Rounding remains. */
int test_ejected_mass_across_two_clocks(void) {
  enum { ROWS = 3 };
  static const double interval_ratios[ROWS] = {0.5, 1.0, 2.0};
  const double tolerance = 1.0e-10;
  const double central_dT = 0.0004;

  for (int i = 0; i < ROWS; i++) {
    configure(NULL, NULL);
    test_phase_add("flows", "sage26rate_star_formation", PROCESSING_MODE_RATES);
    TEST_ASSERT(module_system_init() == 0, "start-up should succeed");
    struct RateGroup group;
    rate_group_create(&group, 2, 4);
    struct Halo *central = &group.ws.halos[0], *satellite = &group.ws.halos[1];
    central->dT = central_dT;
    central->Vvir = 300.0;
    central->Rvir = 0.25;
    central->galaxy->Regime = i % 2;
    central->galaxy->HotGas = i % 2 == 1 ? 1.0e6 : 0.0;
    central->galaxy->CGMgas = i % 2 == 1 ? 0.0 : 1.0e6;
    satellite->dT = interval_ratios[i] * central_dT;
    satellite->Vvir = 100.0;
    satellite->Rvir = 0.1;
    satellite->galaxy->FFBRegime = 1;
    satellite->galaxy->DiskScaleRadius = SCALE_RADIUS;
    satellite->galaxy->ColdGas = 5.0;
    rate_group_run_snapshot(&group);

    const double formed = satellite->galaxy->StellarMass / 0.57;
    const double ejected = central->galaxy->EjectedGas;
    const double expected = 2.78488687782804 * formed;
    printf("  dT / dT_c = %.1f: formed %.6f, ejected %.6f, over expected %.9f\n",
           interval_ratios[i], formed, ejected, ejected / expected);
    TEST_ASSERT(formed > 0.1, "the satellite should form stars");
    TEST_ASSERT(fabs(ejected - expected) <= tolerance * expected,
                "the mass ejected should be what the satellite's own stars call for");
    TEST_ASSERT(satellite->galaxy->EjectedGas == 0.0, "the satellite's own record ejects nothing");
    rate_group_destroy(&group);
    check_memory_leaks();
  }
  return TEST_PASS;
}

int test_startup_checks_the_parameters(void) {
  static const struct {
    /* value NULL where the parameter is missing, message NULL where the value is accepted */
    const char *name, *value, *message;
  } rows[] = {{"RecycleFraction", "1", "[0, 1)"},
              {"RecycleFraction", "1.5", "[0, 1)"},
              {"RecycleFraction", "-0.1", "[0, 1)"},
              {"RecycleFraction", "0", NULL},
              {"RecycleFraction", "0.999", NULL},
              {"StarFormingDiskFactor", "0", "(0, 10]"},
              {"StarFormingDiskFactor", "-1", "(0, 10]"},
              {"StarFormingDiskFactor", "10.5", "(0, 10]"},
              {"StarFormingDiskFactor", "0.01", NULL},
              {"StarFormingDiskFactor", "10", NULL},
              {"SfrEfficiency", "1.1", "[0, 1]"},
              {"EnhancedSFEfficiency", "1.1", "[0, 1]"},
              {"EnhancedSFEfficiency", "nan", "non-finite"},
              {"EnhancedSFEfficiency", "1", NULL},
              {"FeedbackReheatingEpsilon", "-1", "finite and >= 0"},
              {"FeedbackEjectionEfficiency", "10.5", "[0, 10]"},
              {"FFBMaxMassLoading", NULL, "FFBMaxMassLoading"},
              {"FFBMaxMassLoading", "0", "FFBMaxMassLoading = 0"},
              {"FFBMaxMassLoading", "-4.0", "FFBMaxMassLoading = -4"},
              {"FFBMaxMassLoading", "nan", "non-finite"},
              {"FFBMaxMassLoading", "inf", "non-finite"},
              {"FFBMaxMassLoading", "-inf", "non-finite"},
              {"FFBMaxMassLoading", "1.0e-6", NULL},
              {"FFBMaxMassLoading", "4.0", NULL},
              {"EnergySN", "0", "finite and > 0"},
              {"EtaSN", "0", "finite and > 0"}};

  for (size_t i = 0; i < sizeof(rows) / sizeof(rows[0]); i++) {
    char name[64];
    snprintf(name, sizeof(name), "%s %s", rows[i].name,
             rows[i].value != NULL ? rows[i].value : "missing");
    configure(rows[i].name, rows[i].value);
    test_phase_add("flows", "sage26rate_star_formation", PROCESSING_MODE_RATES);

    FILE *capture = tmpfile();
    TEST_ASSERT(capture != NULL, "a temporary file should open");
    FILE *old_out = set_log_output(capture);
    const int rc = module_system_init();
    set_log_output(old_out);
    const char *log = read_captured_log(capture);
    fclose(capture);

    if (rows[i].message == NULL) {
      CASE_ASSERT(rc == 0, name, "start-up should accept the value");
      module_system_cleanup();
    } else {
      CASE_ASSERT(rc != 0, name, "start-up should refuse the value");
      CASE_ASSERT(strstr(log, rows[i].name) != NULL && strstr(log, rows[i].message) != NULL, name,
                  "the message should name the parameter and what is wrong with it");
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
  TEST_RUN(test_loading_limit_of_a_burst);
  TEST_RUN(test_limit_is_for_bursts_only);
  TEST_RUN(test_central_and_satellite);
  TEST_RUN(test_coefficients_are_finite);
  TEST_RUN(test_ejected_mass_across_two_clocks);
  TEST_RUN(test_startup_checks_the_parameters);

  TEST_SUMMARY();

  return TEST_RESULT();
}
