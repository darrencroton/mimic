/**
 * @file    test_unit_sage26rate_cooling.c
 * @brief   Unit tests for the rate laws of cooling and the radio mode
 *
 * The laws are called directly and the three coefficients are compared with values worked out by
 * hand from the equations at the top of sage26rate_cooling.c.
 *
 * Most rows share one halo, Vvir = 170 km/s and Rvir = 0.17 Mpc/h, so that t_dyn = 0.001 and
 * b = 621314.8789. Its virial temperature is 35.9 * 170^2 = 1.03751e6 K, log T = 6.016. Between
 * log T = 6.00 and 6.05 the cooling tables are flat, so Lambda needs no interpolation:
 *
 *     metal-free gas (stripped_mzero.cie):                  log Lambda = -23.33,  x = 2.451993084
 *     gas of solar metallicity (stripped_m-00.cie):                      -21.96,  x = 0.104597003
 *
 * with x = m_p k T / Lambda over the unit of density times time. At h = 0.73:
 *
 *     hot gas:  rcool / (2 Rvir) is 0.0369081149 * sqrt(Hot) and 0.1786988940 * sqrt(Hot)
 *     CGM:      t_cool is 0.0369243685 / CGM and 0.00157511794 / CGM
 *               t_ff = sqrt(2 Rvir^3 / (G Mvir)) = 0.00151153571 at Mvir = 100
 *
 * The shock mass, 6e11 Msun, is 43.8 in internal units. Three times the clustering mass is 81.1 at
 * z = 1, above it, so a halo of 100 has no cold streams there; at z = 1.5 it is 17.6 and at z = 3
 * it is 0.27, and the halo has them.
 *
 * Test cases:
 *   - test_law_values: every limit of the cooling and of the accretion, one reservoir and both, for
 *     a central, a satellite and an orphan
 *   - test_factors_of_h: the cooling density, the Bondi rate and the CGM's cooling time each carry
 *     1 / h, at two values of h
 *   - test_complete_suppression: where the cooling itself limits the accretion, the hot gas that
 *     cools is 0 to rounding and never negative
 *   - test_cooling_is_continuous: no jump at rcool = 2 Rvir, with and without cold streams
 *   - test_regime_is_not_read: both reservoirs cool alike whatever the galaxy's Regime
 *   - test_coefficients_are_finite: every kind of degenerate row gives finite coefficients of at
 *     least 0
 *   - test_table_lookup_keeps_no_state: a lookup gives the same bits whatever was looked up before
 *   - test_startup_checks: module_system_init() accepts a RadioModeEfficiency from 0 to 10 and
 *     refuses one outside, and a shock mass that is not positive, naming the parameter
 *   - test_omega_warning: init() warns once when Omega belongs to neither tabulated cosmology
 */

#include "../../../../tests/framework/test_framework.h"
#include "core/module_interface.h"
#include "core/module_registry.h"
#include "include/globals.h"
#include "include/types.h"
#include "module_system/generated/rate_contracts.h"
#include "util/error.h"
#include "util/memory.h"

#include <float.h>
#include <math.h>
#include <stdio.h>
#include <string.h>

#include "modules/_tests/conservation_fixture.h"
#include "modules/_tests/sage_test_fixtures.h"
#include "modules/_tests/rate_group_fixture.h"
#include "modules/sage26rate_cooling/cooling_tables.h"
#include "modules/sage26rate_cooling/sage26rate_cooling.h"

extern int sage26rate_cooling_init(void);
extern int sage26rate_cooling_cleanup(void);

#define HOT_COOLING SAGE26RATE_COOLING_TRANSFER_HOT_COOLING
#define ACCRETION SAGE26RATE_COOLING_TRANSFER_ACCRETION
#define CGM_COOLING SAGE26RATE_COOLING_TRANSFER_CGM_COOLING
#define NUM_TRANSFERS SAGE26RATE_COOLING_NUM_TRANSFERS

/** Metal fraction of the Sun, whose log is a grid point of the tables */
#define SOLAR 0.02

/** 1 / t_dyn of the halo most rows share */
static const double FREE_FALL = 1000.0;

/** Relative tolerance on a hand-worked value. The tables hold log Lambda in single precision, which
 * moves Lambda by up to 2.1e-6 from the value printed in the files that the hand values use. */
static const double HAND_TOLERANCE = 3.0e-6;

static void set_parameter(const char *name, const char *value) {
  sage26rate_test_append_model_parameter(name, value);
}

/** Mimic's units, the Millennium cosmology and the module's two parameters */
static void configure(const char *efficiency, const double hubble_h) {
  reset_config();
  set_test_units(hubble_h);
  set_parameter("MShockMsun", "6.0e11");
  set_parameter("RadioModeEfficiency", efficiency);
}

static int start(const char *efficiency) {
  configure(efficiency, 0.73);
  return sage26rate_cooling_init();
}

/** The three coefficients of one row, NaN when the law fails */
static void evaluate(const struct Halo *halo, const double redshift, double c[NUM_TRANSFERS]) {
  const struct RateContext ctx = {.redshift = redshift, .params = &MimicConfig};
  memset(c, 0, NUM_TRANSFERS * sizeof(double));
  if (sage26rate_cooling_rates(&ctx, halo, c) != 0) {
    for (int t = 0; t < NUM_TRANSFERS; t++) {
      c[t] = NAN;
    }
  }
}

/** The hot gas's coefficients in the halo most rows share, with Mvir = 100 */
static void evaluate_hot(double hot, double z, double black_hole, double redshift,
                         double c[NUM_TRANSFERS]) {
  struct GalaxyData galaxy = {0};
  galaxy.HotGas = hot;
  galaxy.MetalsHotGas = z * hot;
  galaxy.BlackHoleMass = black_hole;
  const struct Halo halo = {
      .Type = 0, .dT = 0.5, .Mvir = 100.0, .Vvir = 170.0, .Rvir = 0.17, .galaxy = &galaxy};
  evaluate(&halo, redshift, c);
}

static int near(const double value, const double expected) {
  /* A value of 0 is held to the rounding of the difference that gives it */
  return fabs(value - expected) <= (expected > 0.0 ? HAND_TOLERANCE * expected : 1e-12);
}

int test_law_values(void) {
  static const struct {
    const char *name;
    const char *efficiency;
    int type;
    double mvir, rvir, vvir, redshift;
    double hot, hot_z, cgm, cgm_z, black_hole;
    double hot_cooling, accretion, cgm_cooling;
  } rows[] = {
      /* 1 / (0.0369243685 + 0.0015115357) */
      {"CGM, long cooling time", "0.08", 0, 100.0, 0.17, 170.0, 1.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0,
       0.0, 26.017340294344},
      /* 1 / (0.0000157512 + 0.0015115357) */
      {"CGM, short cooling time", "0.08", 0, 100.0, 0.17, 170.0, 1.0, 0.0, 0.0, 100.0, SOLAR, 0.0,
       0.0, 0.0, 654.75583260510},
      /* The black hole does nothing to the CGM */
      {"CGM beside a black hole", "0.08", 0, 100.0, 0.17, 170.0, 1.0, 0.0, 0.0, 1.0, 0.0, 0.01, 0.0,
       0.0, 26.017340294344},
      /* 0.0369081149 / 0.001 and 0.1786988940 / 0.001 */
      {"hot, cooling radius, metal-free, no black hole", "0.08", 0, 100.0, 0.17, 170.0, 1.0, 1.0,
       0.0, 0.0, 0.0, 0.0, 36.908114945741, 0.0, 0.0},
      {"hot, cooling radius, solar, no black hole", "0.08", 0, 100.0, 0.17, 170.0, 1.0, 1.0, SOLAR,
       0.0, 0.0, 0.0, 178.69889396346, 0.0, 0.0},
      /* rcool / (2 Rvir) = 1.787, above 1 */
      {"hot, dynamical rate, no black hole", "0.08", 0, 100.0, 0.17, 170.0, 1.0, 100.0, SOLAR, 0.0,
       0.0, 0.0, 1000.0, 0.0, 0.0},
      /* q = (17.581 / 100)^(2/3) * (100 / 43.8)^(4/3) = 0.9434 and f_s = 0.5957769899:
       * (0.5957769899 + 0.4042230101 * 0.0369081149) / 0.001 */
      {"cold streams at z = 1.5", "0.08", 0, 100.0, 0.17, 170.0, 1.5, 1.0, 0.0, 0.0, 0.0, 0.0,
       610.69609920941, 0.0, 0.0},
      /* A halo of 40, below the shock mass: f_s = 0.0883573947 */
      {"cold streams at z = 1", "0.08", 0, 40.0, 0.17, 170.0, 1.0, 1.0, 0.0, 0.0, 0.0, 0.0,
       122.00440475713, 0.0, 0.0},
      {"all cold streams at z = 3", "0.08", 0, 100.0, 0.17, 170.0, 3.0, 1.0, 0.0, 0.0, 0.0, 0.0,
       999.99999396075, 0.0, 0.0},
      /* Bondi = 0.08 * 2.5 pi * 43.00708 * 0.225 * 2.451993 / 0.73 * 1e-6 = 2.042202e-5, below
       * Eddington = 0.0306969 and c * Hot / b = 5.940324e-5: 36.90811 - 621314.88 * 2.042202e-5 */
      {"accretion at the Bondi rate", "0.08", 0, 100.0, 0.17, 170.0, 1.0, 1.0, 0.0, 0.0, 0.0,
       1.0e-6, 24.219609909193, 2.0422020247063e-05, 0.0},
      {"Bondi rate, with cold streams", "0.08", 0, 100.0, 0.17, 170.0, 1.5, 1.0, 0.0, 0.0, 0.0,
       1.0e-6, 598.00759417286, 2.0422020247063e-05, 0.0},
      /* 8.711616e-4 on a Hot of 100 */
      {"Bondi rate at the dynamical rate", "0.08", 0, 100.0, 0.17, 170.0, 1.0, 100.0, SOLAR, 0.0,
       0.0, 1.0e-3, 994.58734362720, 8.7116155699484e-06, 0.0},
      /* A cluster: t_dyn = 0.001, log T = 7.907277, log Lambda = -22.75 + 0.02 * 0.1455, b =
       * 7980.444. Eddington = 1.3e38 * (1e6 / 0.73) erg/s / (0.1 c^2) = 3.0696869, below
       * Bondi = 5.192573 and c * Hot / b = 39.12407: 31.22277 - 7980.444 * 3.0696869 / 1e4 */
      {"accretion at the Eddington rate", "10", 0, 1000.0, 1.5, 1500.0, 1.0, 1.0e4, 0.0, 0.0, 0.0,
       1.0e-4, 28.773022231667, 3.0696869310890e-04, 0.0},
      /* Bondi = 0.204 is above c * Hot / b = 5.940324e-5: 36.90811 / 621314.88 */
      {"accretion limited by the cooling", "0.08", 0, 100.0, 0.17, 170.0, 1.0, 1.0, 0.0, 0.0, 0.0,
       1.0e-2, 0.0, 5.9403236908662e-05, 0.0},
      {"no radio mode at an efficiency of 0", "0", 0, 100.0, 0.17, 170.0, 1.0, 1.0, 0.0, 0.0, 0.0,
       1.0e-2, 36.908114945741, 0.0, 0.0},
      {"a satellite cools both reservoirs", "0.08", 1, 100.0, 0.17, 170.0, 1.0, 1.0, 0.0, 1.0, 0.0,
       1.0e-6, 24.219609909193, 2.0422020247063e-05, 26.017340294344},
      /* Without halo mass there are no streams, and no gravity for the CGM to fall in */
      {"an orphan cools its hot gas and not its CGM", "0.08", 2, 0.0, 0.17, 170.0, 1.5, 1.0, 0.0,
       1.0, 0.0, 0.0, 36.908114945741, 0.0, 0.0},
      {"no gas", "0.08", 0, 100.0, 0.17, 170.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0e-2, 0.0, 0.0, 0.0},
  };

  for (size_t i = 0; i < sizeof(rows) / sizeof(rows[0]); i++) {
    TEST_ASSERT(start(rows[i].efficiency) == 0, "init should succeed");
    struct GalaxyData galaxy = {0};
    galaxy.HotGas = rows[i].hot;
    galaxy.MetalsHotGas = rows[i].hot_z * rows[i].hot;
    galaxy.CGMgas = rows[i].cgm;
    galaxy.MetalsCGMgas = rows[i].cgm_z * rows[i].cgm;
    galaxy.BlackHoleMass = rows[i].black_hole;
    const struct Halo halo = {.Type = rows[i].type,
                              .dT = 0.5,
                              .Mvir = rows[i].mvir,
                              .Rvir = rows[i].rvir,
                              .Vvir = rows[i].vvir,
                              .galaxy = &galaxy};
    double c[NUM_TRANSFERS];
    evaluate(&halo, rows[i].redshift, c);
    CASE_ASSERT(near(c[HOT_COOLING], rows[i].hot_cooling), rows[i].name, "the hot gas cools");
    CASE_ASSERT(near(c[ACCRETION], rows[i].accretion), rows[i].name, "the black hole accretes");
    CASE_ASSERT(near(c[CGM_COOLING], rows[i].cgm_cooling), rows[i].name, "the CGM cools");
    CASE_ASSERT(c[HOT_COOLING] >= 0.0, rows[i].name, "the cooling is not negative");
    sage26rate_cooling_cleanup();
  }
  return TEST_PASS;
}

/* Metal-free hot gas and CGM of 1, a halo of 100 at z = 1, and a black hole of 1e-6 at an
 * efficiency of 0.08. Each row gives a coefficient with the factor and what it would be without. */
int test_factors_of_h(void) {
  static const struct {
    const char *name;
    double h;
    int transfer;
    double black_hole;
    double expected, without;
  } rows[] = {
      /* c goes as rcool, so as sqrt(h) */
      {"cooling density, h = 0.73", 0.73, HOT_COOLING, 0.0, 36.908114945741, 43.197681140962},
      {"cooling density, h = 0.6774", 0.6774, HOT_COOLING, 0.0, 35.553554856649, 43.197681140962},
      {"Bondi rate, h = 0.73", 0.73, ACCRETION, 1.0e-6, 2.0422020247063e-05, 1.4908074780356e-05},
      {"Bondi rate, h = 0.6774", 0.6774, ACCRETION, 1.0e-6, 2.2007786803005e-05,
       1.4908074780356e-05},
      {"CGM cooling time, h = 0.73", 0.73, CGM_COOLING, 0.0, 26.017340294344, 35.129227582314},
      {"CGM cooling time, h = 0.6774", 0.6774, CGM_COOLING, 0.0, 24.211272138707, 35.129227582314},
  };
  for (size_t i = 0; i < sizeof(rows) / sizeof(rows[0]); i++) {
    configure("0.08", rows[i].h);
    TEST_ASSERT(sage26rate_cooling_init() == 0, "init should succeed");
    struct GalaxyData galaxy = {0};
    galaxy.HotGas = galaxy.CGMgas = 1.0;
    galaxy.BlackHoleMass = rows[i].black_hole;
    const struct Halo halo = {.Mvir = 100.0, .Rvir = 0.17, .Vvir = 170.0, .galaxy = &galaxy};
    double c[NUM_TRANSFERS];
    evaluate(&halo, 1.0, c);
    CASE_ASSERT(near(c[rows[i].transfer], rows[i].expected), rows[i].name, "the value with 1 / h");
    CASE_ASSERT(fabs(rows[i].without / rows[i].expected - 1.0) > 0.1, rows[i].name,
                "the factor should show");
    sage26rate_cooling_cleanup();
  }
  return TEST_PASS;
}

/* A black hole of 1 could accrete far more than it takes to stop the cooling at every content here,
 * so the cooling is a difference of two equal numbers, each rounded. */
int test_complete_suppression(void) {
  TEST_ASSERT(start("0.08") == 0, "init should succeed");
  for (int i = 0; i < 4000; i++) {
    const double hot = 1.0e-6 * pow(10.0, i * 0.002); /* 1e-6 to 1e2 */
    const double redshift = i % 2 == 0 ? 1.0 : 1.5;   /* without and with cold streams */
    double with[NUM_TRANSFERS], without[NUM_TRANSFERS];
    evaluate_hot(hot, 0.01, 1.0, redshift, with);
    evaluate_hot(hot, 0.01, 0.0, redshift, without);
    TEST_ASSERT(with[HOT_COOLING] >= 0.0, "the cooling must not be negative");
    TEST_ASSERT(with[HOT_COOLING] <= 8.0 * DBL_EPSILON * without[HOT_COOLING],
                "the cooling must be 0 to rounding");
    TEST_ASSERT(with[ACCRETION] > 0.0 && with[ACCRETION] < without[HOT_COOLING],
                "the black hole takes less gas than would have cooled");
  }
  sage26rate_cooling_cleanup();
  return TEST_PASS;
}

/* In solar gas rcool / (2 Rvir) = 0.1786988940 * sqrt(Hot) is 1 at Hot = 31.31527797. With the
 * streams at z = 1.5 the rate below it is (0.5957770 + 0.4042230 * rcool / (2 Rvir)) / t_dyn. */
int test_cooling_is_continuous(void) {
  static const double boundary = 31.315277965420;
  static const double step = 1.0e-4;
  static const double redshifts[] = {1.0, 1.5};
  static const char *const names[] = {"without cold streams", "with cold streams"};
  /* The rate goes as the square root of the content, so a step moves it by half as much, times the
   * part of the gas that is not in streams */
  static const double drop[] = {0.5e-4 * 1000.0, 0.5e-4 * 404.22301011};
  TEST_ASSERT(start("0.08") == 0, "init should succeed");

  for (int i = 0; i < 2; i++) {
    double below[NUM_TRANSFERS], above[NUM_TRANSFERS];
    evaluate_hot(boundary * (1.0 - step), SOLAR, 0.0, redshifts[i], below);
    evaluate_hot(boundary * (1.0 + step), SOLAR, 0.0, redshifts[i], above);
    CASE_ASSERT(fabs(above[HOT_COOLING] - FREE_FALL) <= 1e-12 * FREE_FALL, names[i],
                "just above, the dynamical rate");
    CASE_ASSERT(fabs(FREE_FALL - below[HOT_COOLING] - drop[i]) <= 0.1 * drop[i], names[i],
                "just below, less by half the step");
  }
  sage26rate_cooling_cleanup();
  return TEST_PASS;
}

int test_regime_is_not_read(void) {
  static const int regimes[] = {-1, 0, 1};
  double first[NUM_TRANSFERS] = {0.0};
  TEST_ASSERT(start("0.08") == 0, "init should succeed");
  for (int i = 0; i < 3; i++) {
    struct GalaxyData galaxy = {0};
    galaxy.Regime = regimes[i];
    galaxy.HotGas = galaxy.CGMgas = 1.0;
    galaxy.BlackHoleMass = 1.0e-6;
    const struct Halo halo = {.Mvir = 100.0, .Rvir = 0.17, .Vvir = 170.0, .galaxy = &galaxy};
    double c[NUM_TRANSFERS];
    evaluate(&halo, 1.5, i == 0 ? first : c);
    TEST_ASSERT(i == 0 || memcmp(c, first, sizeof(c)) == 0, "the Regime should not matter");
  }
  TEST_ASSERT(first[HOT_COOLING] > 0.0 && first[CGM_COOLING] > 0.0, "both reservoirs should cool");
  sage26rate_cooling_cleanup();
  return TEST_PASS;
}

int test_coefficients_are_finite(void) {
  static const double contents[] = {0.0, 1.0e-30, 1.0};
  static const double metallicities[] = {0.0, SOLAR, 1.0};
  static const double black_holes[] = {0.0, 1.0e-30, 1.0e-2};
  static const double intervals[] = {0.5, 0.0, -1.0};
  static const double redshifts[] = {0.0, 1.5, 20.0};
  static const double velocities[] = {0.0, 170.0};
  static const double radii[] = {0.0, 0.17};
  static const double masses[] = {0.0, 100.0};
  TEST_ASSERT(start("0.08") == 0, "init should succeed");

  for (int n = 0; n < 3 * 3 * 3 * 3 * 3 * 3 * 3 * 2 * 2 * 2; n++) {
    struct GalaxyData galaxy = {0};
    galaxy.HotGas = contents[(n / 3) % 3];
    galaxy.CGMgas = contents[(n / 9) % 3];
    galaxy.MetalsHotGas = metallicities[(n / 27) % 3] * galaxy.HotGas;
    galaxy.MetalsCGMgas = metallicities[(n / 27) % 3] * galaxy.CGMgas;
    galaxy.BlackHoleMass = black_holes[(n / 81) % 3];
    const struct Halo halo = {.Type = n % 3,
                              .dT = intervals[(n / 243) % 3],
                              .Vvir = velocities[(n / 2187) % 2],
                              .Rvir = radii[(n / 4374) % 2],
                              .Mvir = masses[n / 8748],
                              .galaxy = &galaxy};
    double c[NUM_TRANSFERS];
    evaluate(&halo, redshifts[(n / 729) % 3], c);
    for (int t = 0; t < NUM_TRANSFERS; t++) {
      TEST_ASSERT(isfinite(c[t]) && c[t] >= 0.0, "each coefficient must be finite and >= 0");
      TEST_ASSERT(c[t] <= FREE_FALL * (1.0 + 1e-12),
                  "no coefficient grows as its reservoir empties");
    }
    const int halo_turns = halo.Vvir > 0.0 && halo.Rvir > 0.0;
    TEST_ASSERT((c[HOT_COOLING] + c[ACCRETION] > 0.0) == (halo_turns && galaxy.HotGas > 0.0),
                "hot gas moves exactly where there is some, in a halo");
    TEST_ASSERT((c[CGM_COOLING] > 0.0) == (halo_turns && halo.Mvir > 0.0 && galaxy.CGMgas > 0.0),
                "the CGM cools exactly where there is some, in a halo with mass");
  }
  sage26rate_cooling_cleanup();
  return TEST_PASS;
}

int test_table_lookup_keeps_no_state(void) {
  enum { TEMPERATURES = 13, METALLICITIES = 9, LOOKUPS = TEMPERATURES * METALLICITIES };
  double forward[LOOKUPS], backward[LOOKUPS], again[LOOKUPS];
  TEST_ASSERT(start("0.08") == 0, "init should succeed");

/* log T from 3.5 to 9.02 and log Z from -10 to 1.2, both past the ends of the tables */
#define LOOKUP(i)                                                                                  \
  get_metaldependent_cooling_rate(3.5 + 0.46 * ((i) / METALLICITIES),                              \
                                  -10.0 + 1.4 * ((i) % METALLICITIES))
  for (int i = 0; i < LOOKUPS; i++) {
    forward[i] = LOOKUP(i);
    TEST_ASSERT(isfinite(forward[i]) && forward[i] > 0.0, "a cooling rate must be positive");
  }
  for (int i = LOOKUPS - 1; i >= 0; i--) {
    backward[i] = LOOKUP(i);
  }
  for (int i = 0; i < LOOKUPS; i++) {
    const int k = (i * 7) % LOOKUPS; /* 7 and the 117 lookups share no factor */
    again[k] = LOOKUP(k);
  }
#undef LOOKUP
  TEST_ASSERT(memcmp(forward, backward, sizeof(forward)) == 0, "the order must not matter");
  TEST_ASSERT(memcmp(forward, again, sizeof(forward)) == 0, "the order must not matter");

  /* Half way between [Fe/H] = -0.5 and 0 at log T = 6: log Lambda = (-22.32 - 21.96) / 2 */
  const double midway = get_metaldependent_cooling_rate(6.0, log10(SOLAR) - 0.25);
  TEST_ASSERT(fabs(log10(midway) + 22.14) <= 1e-6, "the lookup should interpolate");
  sage26rate_cooling_cleanup();
  return TEST_PASS;
}

int test_startup_checks(void) {
  static const struct {
    const char *efficiency, *mshock;
    const char *refusal; /* NULL where start-up succeeds */
  } rows[] = {{"0", "6.0e11", NULL},
              {"0.0584", "6.0e11", NULL},
              {"2", "6.0e11", NULL},
              {"10", "6.0e11", NULL},
              {"-0.01", "6.0e11", "RadioModeEfficiency"},
              {"10.01", "6.0e11", "RadioModeEfficiency"},
              {"0.0584", "0", "MShockMsun"}};

  for (size_t i = 0; i < sizeof(rows) / sizeof(rows[0]); i++) {
    rate_pipeline_reset();
    set_test_units(0.73);
    set_parameter("MShockMsun", rows[i].mshock);
    set_parameter("RadioModeEfficiency", rows[i].efficiency);
    test_phase_add("flows", "sage26rate_cooling", PROCESSING_MODE_RATES);

    FILE *capture = tmpfile();
    TEST_ASSERT(capture != NULL, "a temporary file should open");
    FILE *old_out = set_log_output(capture);
    const int rc = module_system_init();
    set_log_output(old_out);
    const char *log = read_captured_log(capture);
    fclose(capture);

    if (rows[i].refusal == NULL) {
      CASE_ASSERT(rc == 0, rows[i].efficiency, "start-up should accept the efficiency");
      module_system_cleanup();
    } else {
      CASE_ASSERT(rc != 0, rows[i].refusal, "start-up should refuse the value");
      CASE_ASSERT(strstr(log, rows[i].refusal) != NULL, rows[i].refusal,
                  "the message should name the parameter");
      test_free_substep_phases();
    }
    check_memory_leaks();
  }
  return TEST_PASS;
}

int test_omega_warning(void) {
  static const struct {
    double omega;
    int warns;
  } rows[] = {{0.25, 0}, {0.3089, 0}, {0.27, 1}};
  for (size_t i = 0; i < sizeof(rows) / sizeof(rows[0]); i++) {
    configure("0.08", 0.73);
    MimicConfig.Omega = rows[i].omega;
    FILE *capture = tmpfile();
    TEST_ASSERT(capture != NULL, "a temporary file should open");
    FILE *old_out = set_log_output(capture);
    const int rc = sage26rate_cooling_init();
    set_log_output(old_out);
    const char *log = read_captured_log(capture);
    fclose(capture);
    TEST_ASSERT(rc == 0, "init should succeed");
    TEST_ASSERT((strstr(log, "neither tabulated cosmology") != NULL) == rows[i].warns,
                "init should warn for an Omega of neither table, and only then");
    sage26rate_cooling_cleanup();
  }
  return TEST_PASS;
}

int main(void) {
  initialize_error_handling(LOG_LEVEL_WARNING, NULL);
  printf("============================================================\n");
  printf("UNIT TEST: Cooling and Radio Mode Rate Laws\n");
  printf("============================================================\n");

  TEST_RUN(test_law_values);
  TEST_RUN(test_factors_of_h);
  TEST_RUN(test_complete_suppression);
  TEST_RUN(test_cooling_is_continuous);
  TEST_RUN(test_regime_is_not_read);
  TEST_RUN(test_coefficients_are_finite);
  TEST_RUN(test_table_lookup_keeps_no_state);
  TEST_RUN(test_startup_checks);
  TEST_RUN(test_omega_warning);

  TEST_SUMMARY();

  return TEST_RESULT();
}
