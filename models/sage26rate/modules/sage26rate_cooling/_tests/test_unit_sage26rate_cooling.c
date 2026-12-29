/**
 * @file    test_unit_sage26rate_cooling.c
 * @brief   Unit tests for the rate laws of cooling and the radio mode
 *
 * The laws are called directly and the three coefficients are compared with values worked out by
 * hand from the equations at the top of sage26rate_cooling.c. The coefficient of the hot gas is
 * (S + R) / Hot, the cold streams S and the radiative cooling R, which heating holds back.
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
 * it is 0.27, and the halo has them. At z = 15 it is 2.2e-9, and to double precision all of the hot
 * gas is in streams.
 *
 * Test cases:
 *   - test_law_values: every limit of the cooling and of the accretion, one reservoir and both, for
 *     a central, a satellite and an orphan, without past heating
 *   - test_past_heating: a remembered radius above, below and at the one the present heating
 *     supports, beyond rcool, at the third limit and without a black hole, for gas with no, some
 *     and only cold streams; the streams flow whatever the heating, and the two parts sum to the
 *     coefficient of the hot gas
 *   - test_nothing_moves_at_zero: with HotGas, Rvir or Vvir at 0 no hot gas moves, and with rcool
 *     or C at 0 only the streams do; no radius is supported
 *   - test_third_limit: on either side of the black hole mass where the third limit sets in, at
 *     many contents, without and with streams, the parts are the law's bit for bit; from it on the
 *     radiative cooling is exactly 0 and s exactly rcool, and below it s does not pass rcool
 *   - test_no_limit_without_accretion: where C / b underflows to 0, gas without a black hole cools
 *   - test_table_without_past_heating: over a table of states with Rheat 0 and no streams the
 *     coefficients are, bit for bit, c - b * a and a = A / Hot below the third limit, and 0 and
 *     c / b at it
 *   - test_factors_of_h: the cooling density, the Bondi rate and the CGM's cooling time each carry
 *     1 / h, at two values of h
 *   - test_complete_suppression: where the cooling itself limits the accretion, exactly the cold
 *     streams are left, and the accretion is c / b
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
#include "module_system/physical_constants.h"
#include "util/error.h"
#include "util/memory.h"

#include <math.h>
#include <stdio.h>
#include <string.h>

#include "modules/_tests/conservation_fixture.h"
#include "modules/_tests/sage_test_fixtures.h"
#include "modules/_tests/rate_group_fixture.h"
#include "modules/sage26rate_cooling/cooling_tables.h"
#include "modules/sage26rate_cooling/sage26rate_cooling.h"
#include "shared/sage_cooling_physics.h"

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

/** Add the rate phase and the two entries of the module that keeps Rheat, which the law requires */
static void add_phases(void) {
  test_phase_add("before", "sage26rate_remember_heating", PROCESSING_MODE_BY_GALAXY);
  test_phase_add("flows", "sage26rate_cooling", PROCESSING_MODE_RATES);
  test_phase_add("after", "sage26rate_remember_heating", PROCESSING_MODE_BY_GALAXY);
}

/** Mimic's units, the Millennium cosmology, the module's two parameters and the phases */
static void configure(const char *efficiency, const double hubble_h) {
  reset_config();
  init_memory_system(0);
  set_test_units(hubble_h);
  set_parameter("MShockMsun", "6.0e11");
  set_parameter("RadioModeEfficiency", efficiency);
  add_phases();
}

static int start(const char *efficiency) {
  configure(efficiency, 0.73);
  return sage26rate_cooling_init();
}

static void stop(void) {
  sage26rate_cooling_cleanup();
  test_free_substep_phases();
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
  /* An expected 0 is exact */
  return fabs(value - expected) <= HAND_TOLERANCE * expected;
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
       * Eddington = 0.0306969 and C / b = 5.940324e-5: 36.90811 - 621314.88 * 2.042202e-5 */
      {"accretion at the Bondi rate", "0.08", 0, 100.0, 0.17, 170.0, 1.0, 1.0, 0.0, 0.0, 0.0,
       1.0e-6, 24.219609909193, 2.0422020247063e-05, 0.0},
      /* 595.77699 + 0.4042230101 * 36.90811 - 12.68851, the heat offsetting only the second */
      {"Bondi rate, with cold streams", "0.08", 0, 100.0, 0.17, 170.0, 1.5, 1.0, 0.0, 0.0, 0.0,
       1.0e-6, 598.00759417286, 2.0422020247063e-05, 0.0},
      /* 8.711616e-4 on a Hot of 100 */
      {"Bondi rate at the dynamical rate", "0.08", 0, 100.0, 0.17, 170.0, 1.0, 100.0, SOLAR, 0.0,
       0.0, 1.0e-3, 994.58734362720, 8.7116155699484e-06, 0.0},
      /* A cluster: t_dyn = 0.001, log T = 7.907277, log Lambda = -22.75 + 0.02 * 0.1455, b =
       * 7980.444. Eddington = 1.3e38 * (1e6 / 0.73) erg/s / (0.1 c^2) = 3.0696869, below
       * Bondi = 5.192573 and C / b = 39.12407: 31.22277 - 7980.444 * 3.0696869 / 1e4 */
      {"accretion at the Eddington rate", "10", 0, 1000.0, 1.5, 1500.0, 1.0, 1.0e4, 0.0, 0.0, 0.0,
       1.0e-4, 28.773022231667, 3.0696869310890e-04, 0.0},
      /* Bondi = 0.204 is above C / b = 5.940324e-5: 36.90811 / 621314.88 */
      {"accretion limited by the cooling", "0.08", 0, 100.0, 0.17, 170.0, 1.0, 1.0, 0.0, 0.0, 0.0,
       1.0e-2, 0.0, 5.9403236908662e-05, 0.0},
      /* The streams flow, 595.77699, and C / b is of the rest: 0.4042230101 * 36.90811 / 621314.88
       */
      {"the same, with cold streams", "0.08", 0, 100.0, 0.17, 170.0, 1.5, 1.0, 0.0, 0.0, 0.0,
       1.0e-2, 595.7769898885, 2.4012155233586e-05, 0.0},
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
    stop();
  }
  return TEST_PASS;
}

/* Metal-free gas of 1 in the halo most rows share, at an efficiency of 0.08. rcool = 2 *
 * 0.0369081149
 * * 0.17 = 0.012548759082. A black hole of 1e-6 accretes at the Bondi rate, 2.0422020247e-5, and so
 * keeps b A = 12.688505037 from cooling:
 *
 *     z = 1    no streams,    C = 36.908114946,  s = rcool * 12.688505 / 36.908115 = 0.0043140917
 *     z = 1.5  S = 595.77699, C = 14.919109321,  s = rcool * 12.688505 / 14.919109 = 0.0106725535
 *     z = 15   S = 1000, C = 0
 */
int test_past_heating(void) {
  static const double S = 595.7769898885, BONDI = 2.0422020247063e-05;
  static const double RCOOL = 0.012548759081552;
  const struct {
    const char *name;
    double redshift, black_hole, rheat;
    double streams, radiative, accretion, heating_radius;
  } rows[] = {
      {"no streams, none remembered: 36.90811 - 12.68851", 1.0, 1.0e-6, 0.0, 0.0, 24.219609909193,
       BONDI, 0.0043140917124266},
      {"no streams, below s: s holds the cooling back", 1.0, 1.0e-6, 0.003, 0.0, 24.219609909193,
       BONDI, 0.0043140917124266},
      {"no streams, above s: 36.90811 * (1 - 0.007 / 0.0125488)", 1.0, 1.0e-6, 0.007, 0.0,
       16.319879651624, BONDI, 0.0043140917124266},
      {"no streams, near rcool: 36.90811 * (1 - 0.012 / 0.0125488)", 1.0, 1.0e-6, 0.012, 0.0,
       1.6139972986827, BONDI, 0.0043140917124266},
      {"no streams, beyond rcool: the accretion goes on", 1.0, 1.0e-6, 0.02, 0.0, 0.0, BONDI,
       0.0043140917124266},
      {"no streams, above the third limit, below rcool", 1.0, 1.0e-2, 0.007, 0.0, 0.0,
       5.9403236908662e-05, RCOOL},
      {"no streams, above the third limit, beyond rcool", 1.0, 1.0e-2, 0.02, 0.0, 0.0,
       5.9403236908662e-05, RCOOL},
      {"no streams, no black hole", 1.0, 0.0, 0.007, 0.0, 16.319879651624, 0.0, 0.0},
      {"no streams, no black hole, none remembered", 1.0, 0.0, 0.0, 0.0, 36.908114945741, 0.0, 0.0},
      {"streams, none remembered: 14.91911 - 12.68851", 1.5, 1.0e-6, 0.0, S, 2.2306042843602, BONDI,
       0.010672553527412},
      {"streams, below s", 1.5, 1.0e-6, 0.007, S, 2.2306042843602, BONDI, 0.010672553527412},
      {"streams, above s: 14.91911 * (1 - 0.012 / 0.0125488)", 1.5, 1.0e-6, 0.012, S,
       0.65241484638533, BONDI, 0.010672553527412},
      {"streams, beyond rcool", 1.5, 1.0e-6, 0.02, S, 0.0, BONDI, 0.010672553527412},
      {"streams, above the third limit", 1.5, 1.0e-2, 0.0, S, 0.0, 2.4012155233586e-05, RCOOL},
      {"streams, above the third limit, beyond rcool", 1.5, 1.0e-2, 0.02, S, 0.0,
       2.4012155233586e-05, RCOOL},
      {"streams, no black hole", 1.5, 0.0, 0.007, S, 6.5968708774368, 0.0, 0.0},
      {"streams, no black hole, none remembered", 1.5, 0.0, 0.0, S, 14.919109320909, 0.0, 0.0},
      {"all streams", 15.0, 0.0, 0.0, 1000.0, 0.0, 0.0, 0.0},
      {"all streams, a black hole", 15.0, 1.0e-2, 0.0, 1000.0, 0.0, 0.0, 0.0},
      {"all streams, past heating", 15.0, 1.0e-2, 0.02, 1000.0, 0.0, 0.0, 0.0},
  };
  TEST_ASSERT(start("0.08") == 0, "init should succeed");
  for (size_t i = 0; i < sizeof(rows) / sizeof(rows[0]); i++) {
    struct GalaxyData galaxy = {0};
    galaxy.HotGas = 1.0;
    galaxy.BlackHoleMass = rows[i].black_hole;
    galaxy.Rheat = rows[i].rheat;
    const struct Halo halo = {
        .dT = 0.5, .Mvir = 100.0, .Vvir = 170.0, .Rvir = 0.17, .galaxy = &galaxy};
    double c[NUM_TRANSFERS];
    evaluate(&halo, rows[i].redshift, c);
    const struct HotGasLaw law =
        sage26rate_cooling_hot_gas_law(&halo, rows[i].redshift, &MimicConfig);
    CASE_ASSERT(near(law.streams, rows[i].streams), rows[i].name, "the cold streams");
    /* An error of rcool is 1 / (1 - Rheat / rcool) times as large in the cooling, 23 at 0.012 */
    CASE_ASSERT(fabs(law.radiative - rows[i].radiative) <=
                    23.0 * HAND_TOLERANCE * rows[i].radiative,
                rows[i].name, "the radiative cooling");
    CASE_ASSERT(near(law.accretion, rows[i].accretion), rows[i].name, "the accretion");
    CASE_ASSERT(near(law.heating_radius, rows[i].heating_radius), rows[i].name, "s");
    CASE_ASSERT(near(law.cooling_radius, RCOOL), rows[i].name, "rcool");
    CASE_ASSERT(fabs(law.streams + law.radiative - c[HOT_COOLING]) <= 1e-12 * c[HOT_COOLING] &&
                    c[ACCRETION] == law.accretion,
                rows[i].name, "the coefficients are the law's, the two parts summed");
    CASE_ASSERT(galaxy.Rheat == rows[i].rheat, rows[i].name, "the law does not write Rheat");
  }
  stop();
  return TEST_PASS;
}

int test_nothing_moves_at_zero(void) {
  static const struct {
    const char *name;
    double vvir, rvir, hot, redshift;
    double streams;
  } rows[] = {{"no hot gas", 170.0, 0.17, 0.0, 1.5, 0.0},
              {"no virial radius", 170.0, 0.0, 1.0, 1.5, 0.0},
              {"no virial velocity", 0.0, 0.17, 1.0, 1.5, 0.0},
              /* The smallest double over 4 pi Rvir = 2.14 rounds to 0 */
              {"rcool of 0", 170.0, 0.17, 5.0e-324, 1.0, 0.0},
              {"rcool of 0, with streams", 170.0, 0.17, 5.0e-324, 1.5, 595.7769898885},
              /* c is of order 1e-123, so c * Hot is far below the smallest double */
              {"C of 0", 170.0, 0.17, 1.0e-250, 1.0, 0.0},
              {"C of 0, with streams", 170.0, 0.17, 1.0e-250, 1.5, 595.7769898885},
              {"C of 0, all streams", 170.0, 0.17, 1.0, 15.0, 1000.0}};
  static const double black_holes[] = {0.0, 1.0e-2};
  static const double remembered[] = {0.0, 0.007};
  TEST_ASSERT(start("0.08") == 0, "init should succeed");
  for (size_t i = 0; i < 4 * sizeof(rows) / sizeof(rows[0]); i++) {
    struct GalaxyData galaxy = {0};
    galaxy.HotGas = rows[i / 4].hot;
    galaxy.BlackHoleMass = black_holes[i % 2];
    galaxy.Rheat = remembered[(i / 2) % 2];
    const struct Halo halo = {.dT = 0.5,
                              .Mvir = 100.0,
                              .Vvir = rows[i / 4].vvir,
                              .Rvir = rows[i / 4].rvir,
                              .galaxy = &galaxy};
    const struct HotGasLaw law =
        sage26rate_cooling_hot_gas_law(&halo, rows[i / 4].redshift, &MimicConfig);
    CASE_ASSERT(law.radiative == 0.0 && law.accretion == 0.0 && law.heating_radius == 0.0,
                rows[i / 4].name, "no radiative cooling, no accretion and no radius");
    CASE_ASSERT(near(law.streams, rows[i / 4].streams), rows[i / 4].name, "the streams alone");
  }
  stop();
  return TEST_PASS;
}

/** The law's quantities, written out with its operations in its order, and the parts of the flux
 *  while the heating of the moment alone holds the cooling back. The tables are read by the same
 *  function as the law's, so both have the same last bits on any platform. */
struct Reference {
  double b, C, A;
  int limited; /* whether the third limit sets A: A >= C / b, with A above 0 */
  double streams, radiative, accretion;
};

static struct Reference heating_of_the_moment(const struct Halo *halo, const double redshift) {
  struct Reference r;
  const double hot = halo->galaxy->HotGas, black_hole = halo->galaxy->BlackHoleMass;
  const double Rvir = halo->Rvir, Vvir = halo->Vvir, h = MimicConfig.Hubble_h;
  const double t_dyn = Rvir / Vvir;
  const double T = 35.9 * Vvir * Vvir;
  const double Z = halo->galaxy->MetalsHotGas / hot;
  const double lambda = get_metaldependent_cooling_rate(log10(T), Z > 0.0 ? log10(Z) : -10.0);
  const double x_cgs = PROTONMASS * BOLTZMANN * T / lambda;
  const double x = x_cgs / (MimicConfig.UnitDensity_in_cgs * MimicConfig.UnitTime_in_s);
  const double rho0 = hot / (4.0 * M_PI * Rvir);
  const double rho_cool = 0.885 * x / (h * t_dyn);
  const double rcool = sqrt(rho0 / rho_cool);
  const double f_s = mimic_sage_cold_stream_fraction(halo->Mvir, redshift, 6.0e11, &MimicConfig);
  const double c = (1.0 - f_s) * fmin(1.0, rcool / (2.0 * Rvir)) / t_dyn;
  r.C = c * hot;
  r.b = (1.34e5 / Vvir) * (1.34e5 / Vvir);
  const double bondi = 0.08 * 2.5 * M_PI * MimicConfig.G * (0.375 * 0.6 * x / h) * black_hole;
  const double unit_luminosity = MimicConfig.UnitEnergy_in_cgs / MimicConfig.UnitTime_in_s;
  const double eddington = 1.3e38 * (black_hole * 1e10 / h) / unit_luminosity / (0.1 * 9e10);
  r.A = fmin(bondi, eddington);
  r.limited = r.A > 0.0 && r.A >= r.C / r.b;
  const double a = r.A / hot;
  r.streams = f_s / t_dyn;
  r.radiative = r.limited ? 0.0 : fmax(0.0, c - r.b * a);
  r.accretion = r.limited ? c / r.b : a;
  return r;
}

/* At each of many contents, bisection on the third limit finds the two neighbouring black hole
 * masses between which it sets in, and the law is held to both sides, bit for bit. Written as
 * b * A >= C the condition rounds differently and is wrong on some of these states in either
 * direction; the search must meet both kinds, whatever the last bit of c on this platform. */
int test_third_limit(void) {
  enum { CONTENTS = 3000 };
  int only_quotient = 0, only_product = 0;
  TEST_ASSERT(start("0.08") == 0, "init should succeed");
  for (int i = 0; i < 2 * CONTENTS; i++) {
    const double redshift = i % 2 == 0 ? 1.0 : 1.5; /* without and with cold streams */
    struct GalaxyData galaxy = {0};
    galaxy.HotGas = 1.0e-3 * pow(10.0, (i / 2) * 5.0 / CONTENTS); /* 1e-3 to 1e2 */
    const struct Halo halo = {
        .dT = 0.5, .Mvir = 100.0, .Vvir = 170.0, .Rvir = 0.17, .galaxy = &galaxy};

    double below = 0.0, at = 1.0;
    while (nextafter(below, at) < at) {
      galaxy.BlackHoleMass = 0.5 * (below + at);
      if (heating_of_the_moment(&halo, redshift).limited) {
        at = galaxy.BlackHoleMass;
      } else {
        below = galaxy.BlackHoleMass;
      }
    }

    for (int side = 0; side < 2; side++) {
      galaxy.BlackHoleMass = side == 0 ? below : at;
      const struct Reference wanted = heating_of_the_moment(&halo, redshift);
      const struct HotGasLaw law = sage26rate_cooling_hot_gas_law(&halo, redshift, &MimicConfig);
      only_quotient += wanted.limited && !(wanted.b * wanted.A >= wanted.C);
      only_product += !wanted.limited && wanted.b * wanted.A >= wanted.C;
      TEST_ASSERT(wanted.limited == side, "the limit should set in between the two masses");
      TEST_ASSERT(law.radiative == wanted.radiative && law.accretion == wanted.accretion,
                  "the cooling and the accretion, bit for bit, on either side of the limit");
      TEST_ASSERT(law.streams == wanted.streams && (law.streams > 0.0) == (i % 2 == 1),
                  "the streams flow on either side of it");
      if (side == 1) {
        TEST_ASSERT(law.radiative == 0.0, "at the limit the rest does not cool, exactly");
        TEST_ASSERT(law.heating_radius == law.cooling_radius, "at the limit s is rcool, exactly");
      } else {
        TEST_ASSERT(law.heating_radius <= law.cooling_radius, "below it s does not pass rcool");
        TEST_ASSERT(law.heating_radius >= law.cooling_radius * (1.0 - 1e-14),
                    "s is continuous at the limit");
      }
    }
  }
  printf("  b * A >= C alone would miss the limit in %d states and set it early in %d\n",
         only_quotient, only_product);
  TEST_ASSERT(only_quotient > 0 && only_product > 0, "the search should meet both kinds of state");
  stop();
  return TEST_PASS;
}

/* With hot gas of 4e-215, c is 36.9 * 6.3e-108 and C is 9.3e-321, above 0, but C / b is below the
 * smallest double. Without a black hole that is not a limit reached. */
int test_no_limit_without_accretion(void) {
  TEST_ASSERT(start("0.08") == 0, "init should succeed");
  struct GalaxyData galaxy = {0};
  galaxy.HotGas = 4.0e-215;
  const struct Halo halo = {
      .dT = 0.5, .Mvir = 100.0, .Vvir = 170.0, .Rvir = 0.17, .galaxy = &galaxy};
  const struct Reference wanted = heating_of_the_moment(&halo, 1.0);
  TEST_ASSERT(wanted.C > 0.0 && wanted.C / wanted.b == 0.0, "C / b should underflow");
  const struct HotGasLaw law = sage26rate_cooling_hot_gas_law(&halo, 1.0, &MimicConfig);
  TEST_ASSERT(law.radiative > 0.0 && law.accretion == 0.0 && law.heating_radius == 0.0,
              "without a black hole the gas cools");
  galaxy.BlackHoleMass = 1.0e-6;
  TEST_ASSERT(sage26rate_cooling_hot_gas_law(&halo, 1.0, &MimicConfig).radiative == 0.0,
              "with one the limit is reached");
  stop();
  return TEST_PASS;
}

/* A halo above the shock mass, at a redshift where it has no streams, and an orphan without mass */
int test_table_without_past_heating(void) {
  static const double velocities[] = {60.0, 170.0, 420.0, 1500.0};
  static const double metallicities[] = {0.0, 0.003, 0.02};
  static const double masses[] = {100.0, 0.0};
  TEST_ASSERT(start("0.08") == 0, "init should succeed");
  int limited = 0, states = 0;
  for (int n = 0; n < 4 * 3 * 2 * 19 * 22; n++) {
    const int h = (n / 24) % 19 - 12, k = n / (24 * 19) - 20;
    const double Vvir = velocities[n % 4];
    struct GalaxyData galaxy = {0};
    galaxy.HotGas = 1.3 * pow(10.0, 0.5 * h); /* 1.3e-6 to 1.3e3 */
    galaxy.MetalsHotGas = metallicities[(n / 4) % 3] * galaxy.HotGas;
    galaxy.BlackHoleMass = k == -20 ? 0.0 : 0.7 * pow(10.0, 0.5 * k); /* 2.2e-10 to 2.2 */
    const struct Halo halo = {.dT = 0.5,
                              .Mvir = masses[(n / 12) % 2],
                              .Vvir = Vvir,
                              .Rvir = 0.0011 * Vvir,
                              .galaxy = &galaxy};
    double c[NUM_TRANSFERS];
    evaluate(&halo, 1.0, c);
    const struct Reference wanted = heating_of_the_moment(&halo, 1.0);
    limited += wanted.limited;
    states++;
    TEST_ASSERT(wanted.streams == 0.0, "no galaxy of the table should have cold streams");
    TEST_ASSERT(double_bits(c[HOT_COOLING]) == double_bits(wanted.radiative) &&
                    double_bits(c[ACCRETION]) == double_bits(wanted.accretion),
                "both coefficients, bit for bit");
  }
  printf("  %d states, the third limit binds in %d\n", states, limited);
  TEST_ASSERT(limited > 100 && states - limited > 100, "the table should hold both regimes");
  stop();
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
    stop();
  }
  return TEST_PASS;
}

/* A black hole of 1 could accrete far more than it takes to stop the radiative cooling at every
 * content here, so of the hot gas's coefficient exactly the streams' part is left: f_s / t_dyn, 0
 * at z = 1 and 595.7769898885 at z = 1.5. Without a black hole the rest of it is c. */
int test_complete_suppression(void) {
  static const double b = 621314.87889273;
  TEST_ASSERT(start("0.08") == 0, "init should succeed");
  for (int i = 0; i < 4000; i++) {
    const double hot = 1.0e-6 * pow(10.0, i * 0.002); /* 1e-6 to 1e2 */
    const int flow = i % 2;                           /* without and with cold streams */
    const double streams = flow ? 595.7769898885 : 0.0;
    double with[NUM_TRANSFERS], without[NUM_TRANSFERS];
    evaluate_hot(hot, 0.01, 1.0, flow ? 1.5 : 1.0, with);
    evaluate_hot(hot, 0.01, 0.0, flow ? 1.5 : 1.0, without);
    TEST_ASSERT(fabs(with[HOT_COOLING] - streams) <= 1e-12 * streams, "only the streams are left");
    const double c = without[HOT_COOLING] - with[HOT_COOLING];
    TEST_ASSERT(c > 0.0, "without a black hole the rest cools too");
    /* c is a difference from the streams, whose rounding shows where it is small */
    TEST_ASSERT(fabs(with[ACCRETION] - c / b) <= (1e-12 * c + 1e-15 * without[HOT_COOLING]) / b,
                "the accretion is c / b");
  }
  stop();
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
  stop();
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
  stop();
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
  static const double remembered[] = {0.0, 0.001, 1.0};
  TEST_ASSERT(start("0.08") == 0, "init should succeed");

  for (int n = 0; n < 3 * 3 * 3 * 3 * 3 * 3 * 3 * 2 * 2 * 2 * 3; n++) {
    struct GalaxyData galaxy = {0};
    galaxy.HotGas = contents[(n / 3) % 3];
    galaxy.CGMgas = contents[(n / 9) % 3];
    galaxy.MetalsHotGas = metallicities[(n / 27) % 3] * galaxy.HotGas;
    galaxy.MetalsCGMgas = metallicities[(n / 27) % 3] * galaxy.CGMgas;
    galaxy.BlackHoleMass = black_holes[(n / 81) % 3];
    galaxy.Rheat = remembered[n / 17496];
    const struct Halo halo = {.Type = n % 3,
                              .dT = intervals[(n / 243) % 3],
                              .Vvir = velocities[(n / 2187) % 2],
                              .Rvir = radii[(n / 4374) % 2],
                              .Mvir = masses[(n / 8748) % 2],
                              .galaxy = &galaxy};
    double c[NUM_TRANSFERS];
    evaluate(&halo, redshifts[(n / 729) % 3], c);
    for (int t = 0; t < NUM_TRANSFERS; t++) {
      TEST_ASSERT(isfinite(c[t]) && c[t] >= 0.0, "each coefficient must be finite and >= 0");
      TEST_ASSERT(c[t] <= FREE_FALL * (1.0 + 1e-12),
                  "no coefficient grows as its reservoir empties");
    }
    const int halo_turns = halo.Vvir > 0.0 && halo.Rvir > 0.0;
    const int hot_in_halo = halo_turns && galaxy.HotGas > 0.0;
    TEST_ASSERT(hot_in_halo || c[HOT_COOLING] + c[ACCRETION] == 0.0,
                "hot gas moves only where there is some, in a halo");
    TEST_ASSERT(!hot_in_halo || galaxy.Rheat > 0.0 || c[HOT_COOLING] + c[ACCRETION] > 0.0,
                "without past heating it moves everywhere there");
    TEST_ASSERT((c[CGM_COOLING] > 0.0) == (halo_turns && halo.Mvir > 0.0 && galaxy.CGMgas > 0.0),
                "the CGM cools exactly where there is some, in a halo with mass");
  }
  stop();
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
  stop();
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
    add_phases();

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
    stop();
  }
  return TEST_PASS;
}

int main(void) {
  initialize_error_handling(LOG_LEVEL_WARNING, NULL);
  printf("============================================================\n");
  printf("UNIT TEST: Cooling and Radio Mode Rate Laws\n");
  printf("============================================================\n");

  TEST_RUN(test_law_values);
  TEST_RUN(test_past_heating);
  TEST_RUN(test_nothing_moves_at_zero);
  TEST_RUN(test_third_limit);
  TEST_RUN(test_no_limit_without_accretion);
  TEST_RUN(test_table_without_past_heating);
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
