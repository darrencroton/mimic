/**
 * @file    test_unit_sage16rate_cooling.c
 * @brief   Unit tests for the rate laws of cooling and the radio mode
 *
 * The laws are called directly and both coefficients are compared with values worked out by hand
 * from the laws, in physical units: cooling c * max(0, 1 - max(Rheat, s) / rcool) and accretion
 * A / Hot, with c = g(y) / t_dyn, C = c * Hot, b = (1.34e5 / Vvir)^2, A = min(Bondi, Eddington,
 * C / b) and s = rcool * b A / C. Where Rheat is not above s the cooling is c - b * A / Hot. With
 * y = rcool / Rvir, g is y / 2 up to y = 1, then 1/2 + 5 (y - 1), and 1 from y = 1.1.
 *
 * Most rows share one halo, Vvir = 170 km/s and Rvir = 0.17 Mpc/h, so that t_dyn = 0.001 and
 * b = 621314.8789. Its virial temperature is 35.9 * 170^2 = 1.03751e6 K, log T = 6.016. Between
 * log T = 6.00 and 6.05 the cooling tables are flat, so Lambda needs no interpolation:
 *
 *     metal-free gas (stripped_mzero.cie):      log Lambda = -23.33,  x = 2.451993084
 *     gas of solar metallicity (stripped_m-00.cie):         -21.96,  x = 0.104597003
 *
 * with x = m_p k T / Lambda over the unit of density times time, 6.7698e-31 * 3.08568e19
 * = 2.0890e-11 s g / cm^3. Then y / 2 is 0.0431977 * sqrt(Hot) and 0.2091512 * sqrt(Hot).
 *
 * Test cases:
 *   - test_law_values: every limit of the cooling and of the accretion, without past heating
 *   - test_past_heating: a remembered radius above and below the one the present heating
 *     supports, beyond rcool, at the third limit and without a black hole
 *   - test_nothing_moves_at_zero: with any one of HotGas, Rvir, Vvir, rcool and C at 0 nothing
 *     cools, nothing is accreted and no radius is supported
 *   - test_third_limit: on either side of the black hole mass where the third limit sets in, at
 *     many contents, the coefficients are the law's bit for bit; from it on the cooling is exactly
 *     0 and s exactly rcool, and below it s does not pass rcool
 *   - test_no_limit_without_accretion: where C / b underflows to 0, gas without a black hole cools
 *   - test_complete_suppression: where the third limit binds the cooling is exactly 0 and the
 *     accretion exactly c / b
 *   - test_table_without_past_heating: over a table of states with Rheat 0 the coefficients are,
 *     bit for bit, c - b * A / Hot and A / Hot below the third limit, and 0 and c / b at it
 *   - test_free_fall_sets_in_above_the_virial_radius: the cooling at rcool / Rvir of 0.5, 1, 1.05,
 *     1.1 and 3
 *   - test_cooling_is_continuous: no jump at rcool = Rvir or at rcool = 1.1 Rvir
 *   - test_coefficients_are_finite: every kind of degenerate row gives finite coefficients of at
 *     least 0
 *   - test_table_lookup_keeps_no_state: a lookup gives the same bits whatever was looked up before
 *   - test_startup_checks_the_efficiency: module_system_init() accepts a RadioModeEfficiency from 0
 *     to 10 and refuses one outside, naming it
 */

#include "../../../../tests/framework/test_framework.h"
#include "core/module_interface.h"
#include "core/module_registry.h"
#include "core/rate_integrator.h"
#include "include/globals.h"
#include "include/types.h"
#include "module_system/generated/rate_contracts.h"
#include "module_system/physical_constants.h"
#include "util/error.h"
#include "util/memory.h"

#include <float.h>
#include <math.h>
#include <stdio.h>
#include <string.h>

#include "../../../../tests/framework/test_phase_config.h"
#include "cooling_tables.h"

/* Shared SAGE16RATE test fixture boilerplate (counters, config reset, module registration) */
#include "modules/_tests/sage_test_fixtures.h"

#include "sage16rate_cooling.h"

extern int sage16rate_cooling_init(void);
extern int sage16rate_cooling_rates(const struct RateContext *ctx, const struct Halo *halo,
                                    double *coefficients);
extern int sage16rate_cooling_cleanup(void);

#define COOLING SAGE16RATE_COOLING_TRANSFER_COOLING
#define ACCRETION SAGE16RATE_COOLING_TRANSFER_ACCRETION
#define NUM_TRANSFERS SAGE16RATE_COOLING_NUM_TRANSFERS

/** 1 / t_dyn of the halo most rows share */
static const double FREE_FALL = 1000.0;

/** Relative tolerance on a hand-worked value. The tables hold log Lambda in single precision, which
 * moves Lambda by up to 2.1e-6 from the value printed in the files that the hand values use. */
static const double HAND_TOLERANCE = 3.0e-6;

/** Mimic's units, 1e10 Msun/h, Mpc/h and km/s, and RadioModeEfficiency as the one parameter */
static void configure(const char *efficiency) {
  const double mass = 1.989e43, length = 3.08568e24, velocity = 1.0e5;
  const double time = length / velocity;
  reset_config();
  MimicConfig.Hubble_h = 0.73;
  MimicConfig.UnitTime_in_s = time;
  MimicConfig.UnitDensity_in_cgs = mass / (length * length * length);
  MimicConfig.UnitEnergy_in_cgs = mass * velocity * velocity;
  MimicConfig.G = 6.672e-8 * mass / (length * velocity * velocity);
  MimicConfig.NumModelParams = 1;
  snprintf(MimicConfig.ModelParams[0].param_name, MAX_STRING_LEN, "RadioModeEfficiency");
  snprintf(MimicConfig.ModelParams[0].value, MAX_STRING_LEN, "%s", efficiency);
}

/** Add the rate phase and the two entries of the module that keeps Rheat, which the law requires */
static void add_phases(void) {
  test_phase_add("before", "sage16rate_remember_heating", PROCESSING_MODE_BY_GALAXY);
  test_phase_add("flows", "sage16rate_cooling", PROCESSING_MODE_RATES);
  test_phase_add("after", "sage16rate_remember_heating", PROCESSING_MODE_BY_GALAXY);
}

/** Configure and initialise the law; returns what init() does */
static int start_law(const char *efficiency) {
  configure(efficiency);
  init_memory_system(0);
  add_phases();
  return sage16rate_cooling_init();
}

static void stop_law(void) {
  sage16rate_cooling_cleanup();
  test_free_substep_phases();
}

/** Both coefficients of one row, NaN when the law fails */
static void evaluate(const struct Halo *halo, double c[NUM_TRANSFERS]) {
  const struct RateContext ctx = {.params = &MimicConfig};
  c[COOLING] = c[ACCRETION] = 0.0;
  if (sage16rate_cooling_rates(&ctx, halo, c) != 0) {
    c[COOLING] = c[ACCRETION] = NAN;
  }
}

/** The coefficients of hot gas of metallicity z around a black hole, in the halo most rows share */
static void evaluate_gas(double hot, double z, double black_hole, double c[NUM_TRANSFERS]) {
  struct GalaxyData galaxy = {0};
  galaxy.HotGas = hot;
  galaxy.MetalsHotGas = z * hot;
  galaxy.BlackHoleMass = black_hole;
  const struct Halo halo = {.Type = 0, .dT = 0.5, .Vvir = 170.0, .Rvir = 0.17, .galaxy = &galaxy};
  evaluate(&halo, c);
}

int test_law_values(void) {
  static const struct {
    const char *name;
    const char *efficiency;
    double vvir, rvir, hot, z, black_hole;
    double cooling, accretion;
  } rows[] = {
      /* 0.0431977 / 0.001 and 0.2091512 / 0.001 */
      {"cooling radius, metal-free gas, no black hole", "0.08", 170.0, 0.17, 1.0, 0.0, 0.0,
       43.197681140962, 0.0},
      {"cooling radius, solar gas, no black hole", "0.08", 170.0, 0.17, 1.0, 0.02, 0.0,
       209.15123552163, 0.0},
      /* y = 2 * 0.2091512 * sqrt(100) = 4.18, above 1.1 */
      {"free fall, no black hole", "0.08", 170.0, 0.17, 100.0, 0.02, 0.0, 1000.0, 0.0},
      /* Bondi = 0.08 * 2.5 pi * 43.00708 * 0.225 * 2.451993 * 1e-6 = 1.490807e-5, below
       * Eddington = 0.0306969 and c * Hot / b = 6.952623e-5: 43.19768 - 621314.88 * 1.490807e-5 */
      {"accretion at the Bondi rate", "0.08", 170.0, 0.17, 1.0, 0.0, 1.0e-6, 33.935072464282,
       1.4908074780356e-05},
      /* Bondi = 0.08 * 2.5 pi * 43.00708 * 0.225 * 0.104597 * 1e-3 = 6.359479e-4, on a Hot of 100
       */
      {"free fall held back at the Bondi rate", "0.08", 170.0, 0.17, 100.0, 0.02, 1.0e-3,
       996.04876084785, 6.3594793660624e-06},
      /* A cluster: t_dyn = 0.001, log T = 7.907277, log Lambda = -22.75 + 0.02 * 0.1455, b =
       * 7980.444. Eddington = 1.3e38 * (1e6 / 0.73) erg/s / (0.1 c^2) = 3.0696869, below
       * Bondi = 3.790578 and c * Hot / b = 45.8: 36.54349 - 7980.444 * 3.0696869 / 1e4 */
      {"accretion at the Eddington rate", "10", 1500.0, 1.5, 1.0e4, 0.0, 1.0e-4, 34.093740227241,
       3.0696869310893e-04},
      /* Bondi = 0.149 is above c * Hot / b = 6.952623e-5: 43.19768 / 621314.88 */
      {"accretion limited by the cooling", "0.08", 170.0, 0.17, 1.0, 0.0, 1.0e-2, 0.0,
       6.9526229949533e-05},
      {"no radio mode at an efficiency of 0", "0", 170.0, 0.17, 1.0, 0.0, 1.0e-2, 43.197681140962,
       0.0},
      {"no hot gas", "0.08", 170.0, 0.17, 0.0, 0.0, 1.0e-2, 0.0, 0.0},
  };

  for (size_t i = 0; i < sizeof(rows) / sizeof(rows[0]); i++) {
    TEST_ASSERT(start_law(rows[i].efficiency) == 0, "init should succeed");
    struct GalaxyData galaxy = {0};
    galaxy.HotGas = rows[i].hot;
    galaxy.MetalsHotGas = rows[i].z * rows[i].hot;
    galaxy.BlackHoleMass = rows[i].black_hole;
    const struct Halo halo = {
        .Type = 0, .dT = 0.5, .Vvir = rows[i].vvir, .Rvir = rows[i].rvir, .galaxy = &galaxy};
    double c[NUM_TRANSFERS];
    evaluate(&halo, c);
    TEST_ASSERT(fabs(c[COOLING] - rows[i].cooling) <= HAND_TOLERANCE * rows[i].cooling,
                rows[i].name);
    TEST_ASSERT(fabs(c[ACCRETION] - rows[i].accretion) <= HAND_TOLERANCE * rows[i].accretion,
                rows[i].name);
    stop_law();
  }
  return TEST_PASS;
}

/* Metal-free gas of 1 in the halo most rows share: c = 43.197681140962, rcool = 2 * 0.0431976811 *
 * 0.17 = 0.014687211588 and C / b = 6.952623e-5. A black hole of 1e-6 accretes at the Bondi rate
 * 1.4908074780e-5, so b A / C = 0.21442374757 and s = 0.0031492869501. */
int test_past_heating(void) {
  static const struct {
    const char *name;
    double black_hole, rheat;
    double cooling, accretion, heating_radius;
  } rows[] = {
      {"none remembered: 43.19768 * (1 - 0.2144237)", 1.0e-6, 0.0, 33.935072464282,
       1.4908074780356e-05, 0.0031492869500714},
      {"below s: s holds the cooling back", 1.0e-6, 0.002, 33.935072464282, 1.4908074780356e-05,
       0.0031492869500714},
      {"above s: 43.19768 * (1 - 0.007 / 0.0146872)", 1.0e-6, 0.007, 22.609445846845,
       1.4908074780356e-05, 0.0031492869500714},
      {"near rcool: 43.19768 * (1 - 0.014 / 0.0146872)", 1.0e-6, 0.014, 2.021210552727,
       1.4908074780356e-05, 0.0031492869500714},
      {"beyond rcool: nothing cools, and the accretion goes on", 1.0e-6, 0.02, 0.0,
       1.4908074780356e-05, 0.0031492869500714},
      {"above the third limit, below rcool", 1.0e-2, 0.007, 0.0, 6.9526229949533e-05,
       0.014687211587927},
      {"above the third limit, beyond rcool", 1.0e-2, 0.02, 0.0, 6.9526229949533e-05,
       0.014687211587927},
      {"no black hole", 0.0, 0.007, 22.609445846845, 0.0, 0.0},
      {"no black hole, nothing remembered", 0.0, 0.0, 43.197681140962, 0.0, 0.0},
  };
  TEST_ASSERT(start_law("0.08") == 0, "init should succeed");
  for (size_t i = 0; i < sizeof(rows) / sizeof(rows[0]); i++) {
    struct GalaxyData galaxy = {0};
    galaxy.HotGas = 1.0;
    galaxy.BlackHoleMass = rows[i].black_hole;
    galaxy.Rheat = rows[i].rheat;
    const struct Halo halo = {.dT = 0.5, .Vvir = 170.0, .Rvir = 0.17, .galaxy = &galaxy};
    double c[NUM_TRANSFERS];
    evaluate(&halo, c);
    const double s = sage16rate_cooling_law(&halo, &MimicConfig).heating_radius;
    /* An error of rcool is 1 / (1 - Rheat / rcool) times as large in the cooling, 21 at 0.014 */
    TEST_ASSERT(fabs(c[COOLING] - rows[i].cooling) <= 21.0 * HAND_TOLERANCE * rows[i].cooling,
                rows[i].name);
    TEST_ASSERT(fabs(c[ACCRETION] - rows[i].accretion) <= HAND_TOLERANCE * rows[i].accretion,
                rows[i].name);
    TEST_ASSERT(fabs(s - rows[i].heating_radius) <= HAND_TOLERANCE * rows[i].heating_radius,
                rows[i].name);
    TEST_ASSERT(galaxy.Rheat == rows[i].rheat, "the law must not write the radius it reads");
  }
  stop_law();
  return TEST_PASS;
}

int test_nothing_moves_at_zero(void) {
  static const struct {
    const char *name;
    double vvir, rvir, hot;
  } rows[] = {{"no hot gas", 170.0, 0.17, 0.0},
              {"no virial radius", 170.0, 0.0, 1.0},
              {"no virial velocity", 0.0, 0.17, 1.0},
              /* The smallest double over 4 pi Rvir = 2.14 rounds to 0 */
              {"rcool of 0", 170.0, 0.17, 5.0e-324},
              /* c is of order 1e-123, so c * Hot is far below the smallest double */
              {"C of 0", 170.0, 0.17, 1.0e-250}};
  static const double black_holes[] = {0.0, 1.0e-2};
  static const double remembered[] = {0.0, 0.007};
  TEST_ASSERT(start_law("0.08") == 0, "init should succeed");
  for (size_t i = 0; i < 4 * sizeof(rows) / sizeof(rows[0]); i++) {
    struct GalaxyData galaxy = {0};
    galaxy.HotGas = rows[i / 4].hot;
    galaxy.BlackHoleMass = black_holes[i % 2];
    galaxy.Rheat = remembered[(i / 2) % 2];
    const struct Halo halo = {
        .dT = 0.5, .Vvir = rows[i / 4].vvir, .Rvir = rows[i / 4].rvir, .galaxy = &galaxy};
    const struct CoolingLaw law = sage16rate_cooling_law(&halo, &MimicConfig);
    TEST_ASSERT(law.cooling == 0.0 && law.accretion == 0.0 && law.heating_radius == 0.0,
                rows[i / 4].name);
  }
  stop_law();
  return TEST_PASS;
}

/** The law's quantities, written out with its operations in its order, and the two coefficients
 *  while the heating of the moment alone holds the cooling back. The tables are read by the same
 *  function as the law's, so both have the same last bits on any platform. */
struct Reference {
  double b, C, A;
  int limited; /* whether the third limit sets A: A >= C / b */
  double coefficients[NUM_TRANSFERS];
};

static struct Reference heating_of_the_moment(const struct Halo *halo) {
  struct Reference r;
  const double hot = halo->galaxy->HotGas, black_hole = halo->galaxy->BlackHoleMass;
  const double Rvir = halo->Rvir, Vvir = halo->Vvir;
  const double t_dyn = Rvir / Vvir;
  const double T = 35.9 * Vvir * Vvir;
  const double Z = halo->galaxy->MetalsHotGas / hot;
  const double lambda = get_metaldependent_cooling_rate(log10(T), Z > 0.0 ? log10(Z) : -10.0);
  const double x_cgs = PROTONMASS * BOLTZMANN * T / lambda;
  const double x = x_cgs / (MimicConfig.UnitDensity_in_cgs * MimicConfig.UnitTime_in_s);
  const double rho0 = hot / (4.0 * M_PI * Rvir);
  const double rho_cool = 0.885 * x / t_dyn;
  const double y = sqrt(rho0 / rho_cool) / Rvir;
  const double g = y <= 1.0 ? y / 2.0 : fmin(1.0, 0.5 + 5.0 * (y - 1.0));
  const double c = g / t_dyn;
  r.C = c * hot;
  r.b = (1.34e5 / Vvir) * (1.34e5 / Vvir);
  const double bondi = 0.08 * 2.5 * M_PI * MimicConfig.G * (0.375 * 0.6 * x) * black_hole;
  const double unit_luminosity = MimicConfig.UnitEnergy_in_cgs / MimicConfig.UnitTime_in_s;
  const double eddington =
      1.3e38 * (black_hole * 1e10 / MimicConfig.Hubble_h) / unit_luminosity / (0.1 * 9e10);
  r.A = fmin(bondi, eddington);
  r.limited = r.A >= r.C / r.b;
  r.coefficients[COOLING] = r.limited ? 0.0 : fmax(0.0, c - r.b * r.A / hot);
  r.coefficients[ACCRETION] = r.limited ? c / r.b : r.A / hot;
  return r;
}

/* At each of many contents, bisection on A >= C / b finds the two neighbouring black hole masses
 * between which the third limit sets in, and the law is held to both sides, bit for bit. Written as
 * b * A >= C the condition rounds differently and is wrong on some of these states in either
 * direction; the search must meet both kinds, whatever the last bit of c on this platform. */
int test_third_limit(void) {
  enum { CONTENTS = 3000 };
  int only_quotient = 0, only_product = 0;
  TEST_ASSERT(start_law("0.08") == 0, "init should succeed");
  for (int i = 0; i < CONTENTS; i++) {
    struct GalaxyData galaxy = {0};
    galaxy.HotGas = 1.0e-3 * pow(10.0, i * 5.0 / CONTENTS); /* 1e-3 to 1e2 */
    const struct Halo halo = {.dT = 0.5, .Vvir = 170.0, .Rvir = 0.17, .galaxy = &galaxy};
    galaxy.BlackHoleMass = 1.0;
    const double rcool = sage16rate_cooling_law(&halo, &MimicConfig).heating_radius;

    double below = 0.0, at = 1.0;
    while (nextafter(below, at) < at) {
      galaxy.BlackHoleMass = 0.5 * (below + at);
      if (heating_of_the_moment(&halo).limited) {
        at = galaxy.BlackHoleMass;
      } else {
        below = galaxy.BlackHoleMass;
      }
    }

    for (int side = 0; side < 2; side++) {
      galaxy.BlackHoleMass = side == 0 ? below : at;
      const struct Reference wanted = heating_of_the_moment(&halo);
      const struct CoolingLaw law = sage16rate_cooling_law(&halo, &MimicConfig);
      only_quotient += wanted.limited && !(wanted.b * wanted.A >= wanted.C);
      only_product += !wanted.limited && wanted.b * wanted.A >= wanted.C;
      TEST_ASSERT(wanted.limited == side, "the limit should set in between the two masses");
      TEST_ASSERT(law.cooling == wanted.coefficients[COOLING] &&
                      law.accretion == wanted.coefficients[ACCRETION],
                  "both coefficients, bit for bit, on either side of the limit");
      if (side == 1) {
        TEST_ASSERT(law.cooling == 0.0, "at the limit nothing cools, exactly");
        TEST_ASSERT(law.heating_radius == rcool, "at the limit s is rcool, exactly");
      } else {
        TEST_ASSERT(law.heating_radius <= rcool, "below the limit s does not pass rcool");
        TEST_ASSERT(law.heating_radius >= rcool * (1.0 - 1e-14), "s is continuous at the limit");
      }
    }
  }
  printf("  b * A >= C alone would miss the limit in %d states and set it early in %d\n",
         only_quotient, only_product);
  TEST_ASSERT(only_quotient > 0 && only_product > 0, "the search should meet both kinds of state");
  stop_law();
  return TEST_PASS;
}

/* With hot gas of 4e-215, c is 43.2 * 6.3e-108 and C is 1.1e-320, above 0, but C / b is below the
 * smallest double. Without a black hole that is not a limit reached. */
int test_no_limit_without_accretion(void) {
  TEST_ASSERT(start_law("0.08") == 0, "init should succeed");
  struct GalaxyData galaxy = {0};
  galaxy.HotGas = 4.0e-215;
  const struct Halo halo = {.dT = 0.5, .Vvir = 170.0, .Rvir = 0.17, .galaxy = &galaxy};
  const struct Reference wanted = heating_of_the_moment(&halo);
  TEST_ASSERT(wanted.C > 0.0 && wanted.C / wanted.b == 0.0, "C / b should underflow");
  const struct CoolingLaw law = sage16rate_cooling_law(&halo, &MimicConfig);
  TEST_ASSERT(law.cooling > 0.0 && law.accretion == 0.0 && law.heating_radius == 0.0,
              "without a black hole the gas cools");
  galaxy.BlackHoleMass = 1.0e-6;
  TEST_ASSERT(sage16rate_cooling_law(&halo, &MimicConfig).cooling == 0.0,
              "with one the limit is reached");
  stop_law();
  return TEST_PASS;
}

/* A black hole of 1 could accrete far more than it takes to stop the cooling at every content here.
 * Without a black hole the cooling is c itself. */
int test_complete_suppression(void) {
  TEST_ASSERT(start_law("0.08") == 0, "init should succeed");
  const double b = (1.34e5 / 170.0) * (1.34e5 / 170.0);
  for (int i = 0; i < 4000; i++) {
    const double hot = 1.0e-6 * pow(10.0, i * 0.002); /* 1e-6 to 1e2 */
    double with[NUM_TRANSFERS], without[NUM_TRANSFERS];
    evaluate_gas(hot, 0.01, 1.0, with);
    evaluate_gas(hot, 0.01, 0.0, without);
    TEST_ASSERT(with[COOLING] == 0.0, "nothing cools");
    TEST_ASSERT(with[ACCRETION] == without[COOLING] / b, "the accretion is c / b");
  }
  stop_law();
  return TEST_PASS;
}

int test_table_without_past_heating(void) {
  static const double velocities[] = {60.0, 170.0, 420.0, 1500.0};
  static const double metallicities[] = {0.0, 0.003, 0.02};
  TEST_ASSERT(start_law("0.08") == 0, "init should succeed");
  int limited = 0, states = 0;
  for (int v = 0; v < 4; v++) {
    for (int z = 0; z < 3; z++) {
      for (int h = -12; h <= 6; h++) {
        for (int k = -20; k <= 1; k++) {
          struct GalaxyData galaxy = {0};
          galaxy.HotGas = 1.3 * pow(10.0, 0.5 * h); /* 1.3e-6 to 1.3e3 */
          galaxy.MetalsHotGas = metallicities[z] * galaxy.HotGas;
          galaxy.BlackHoleMass = k == -20 ? 0.0 : 0.7 * pow(10.0, 0.5 * k); /* 2.2e-10 to 2.2 */
          const struct Halo halo = {
              .dT = 0.5, .Vvir = velocities[v], .Rvir = 0.0011 * velocities[v], .galaxy = &galaxy};
          double c[NUM_TRANSFERS];
          evaluate(&halo, c);
          const struct Reference wanted = heating_of_the_moment(&halo);
          limited += wanted.limited;
          states++;
          TEST_ASSERT(memcmp(c, wanted.coefficients, sizeof(c)) == 0,
                      "both coefficients, bit for bit");
        }
      }
    }
  }
  printf("  %d states, the third limit binds in %d\n", states, limited);
  TEST_ASSERT(limited > 100 && states - limited > 100, "the table should hold both regimes");
  stop_law();
  return TEST_PASS;
}

/** Hot gas of solar metallicity that puts rcool at y * Rvir: (y / (2 * 0.20915123552163))^2 */
static double solar_gas_at(double y) {
  const double root = y / (2.0 * 0.20915123552163);
  return root * root;
}

/* A black hole of 1 stops the cooling in full, so it takes c / b with b = 621314.8789. */
int test_free_fall_sets_in_above_the_virial_radius(void) {
  static const struct {
    const char *name;
    double y, cooling, suppressing_accretion;
    double tolerance;
  } rows[] = {
      {"y = 0.5: 0.5 / 2", 0.5, 250.0, 4.0237246602807e-04, HAND_TOLERANCE},
      /* On the rise a change of y moves g by 5 y / g times as much, 10 times at y = 1. The tables'
       * single precision moves y by up to 1.1e-6, and may put these rows on either side of y = 1
       * and of y = 1.1. */
      {"y = 1: 1 / 2", 1.0, 500.0, 8.0474493205614e-04, 1.2e-5},
      {"y = 1.05: 0.5 + 5 * 0.05", 1.05, 750.0, 1.2071173980842e-03, 1.2e-5},
      {"y = 1.1: free fall", 1.1, 1000.0, 1.6094898641123e-03, 1.2e-5},
      {"y = 3: free fall", 3.0, 1000.0, 1.6094898641123e-03, HAND_TOLERANCE},
  };
  TEST_ASSERT(start_law("0.08") == 0, "init should succeed");
  for (size_t i = 0; i < sizeof(rows) / sizeof(rows[0]); i++) {
    const double hot = solar_gas_at(rows[i].y);
    double free[NUM_TRANSFERS], heated[NUM_TRANSFERS];
    evaluate_gas(hot, 0.02, 0.0, free);
    evaluate_gas(hot, 0.02, 1.0, heated);
    TEST_ASSERT(fabs(free[COOLING] - rows[i].cooling) <= rows[i].tolerance * rows[i].cooling,
                rows[i].name);
    TEST_ASSERT(fabs(heated[ACCRETION] - rows[i].suppressing_accretion) <=
                    rows[i].tolerance * rows[i].suppressing_accretion,
                rows[i].name);
  }
  stop_law();
  return TEST_PASS;
}

/* The content steps by a fraction s to either side of the one that puts y at 1 or 1.1. From one
 * side to the other y moves by s * y. The steepest slope of g is 5, so the rate moves by at most
 * 5 * s * y of free fall, which falls with s. A jump would not. */
int test_cooling_is_continuous(void) {
  static const struct {
    const char *name;
    double y, rate;
  } rows[] = {{"rcool = Rvir", 1.0, 500.0}, {"rcool = 1.1 Rvir", 1.1, 1000.0}};
  static const double steps[] = {1.0e-3, 1.0e-4, 1.0e-5};
  /* The rate at the joint itself is known to the precision of the tables, as in the test above */
  const double table_error = 1.2e-5;
  TEST_ASSERT(start_law("0.08") == 0, "init should succeed");

  for (size_t i = 0; i < sizeof(rows) / sizeof(rows[0]); i++) {
    const double hot = solar_gas_at(rows[i].y);
    for (size_t j = 0; j < sizeof(steps) / sizeof(steps[0]); j++) {
      double below[NUM_TRANSFERS], above[NUM_TRANSFERS];
      evaluate_gas(hot * (1.0 - steps[j]), 0.02, 0.0, below);
      evaluate_gas(hot * (1.0 + steps[j]), 0.02, 0.0, above);
      /* 1.01 covers the curvature of the square root */
      const double largest_change = 1.01 * 5.0 * steps[j] * rows[i].y * FREE_FALL;
      TEST_ASSERT(above[COOLING] > below[COOLING], "the rate must rise with the content");
      TEST_ASSERT(above[COOLING] - below[COOLING] <= largest_change, rows[i].name);
      TEST_ASSERT(fabs(below[COOLING] - rows[i].rate) <=
                      largest_change + table_error * rows[i].rate,
                  rows[i].name);
      TEST_ASSERT(fabs(above[COOLING] - rows[i].rate) <=
                      largest_change + table_error * rows[i].rate,
                  rows[i].name);
    }
  }
  stop_law();
  return TEST_PASS;
}

int test_coefficients_are_finite(void) {
  static const double contents[] = {0.0, 1.0e-30, 1.0};
  static const double metallicities[] = {0.0, 0.02, 1.0};
  static const double black_holes[] = {0.0, 1.0e-30, 1.0e-2};
  static const double intervals[] = {0.5, 0.0, -1.0};
  static const double velocities[] = {0.0, 170.0};
  static const double radii[] = {0.0, 0.17};
  static const double remembered[] = {0.0, 0.001, 1.0};
  TEST_ASSERT(start_law("0.08") == 0, "init should succeed");

  for (int n = 0; n < 3 * 3 * 3 * 3 * 3 * 2 * 2 * 3; n++) {
    struct GalaxyData galaxy = {0};
    galaxy.HotGas = contents[(n / 3) % 3];
    galaxy.MetalsHotGas = metallicities[(n / 9) % 3] * galaxy.HotGas;
    galaxy.BlackHoleMass = black_holes[(n / 27) % 3];
    galaxy.Rheat = remembered[n / 972];
    /* Type runs over a central, a satellite and an orphan; Mvir is 0 on every row */
    const struct Halo halo = {.Type = n % 3,
                              .dT = intervals[(n / 81) % 3],
                              .Vvir = velocities[(n / 243) % 2],
                              .Rvir = radii[(n / 486) % 2],
                              .galaxy = &galaxy};
    double c[NUM_TRANSFERS];
    evaluate(&halo, c);
    for (int t = 0; t < NUM_TRANSFERS; t++) {
      TEST_ASSERT(isfinite(c[t]) && c[t] >= 0.0, "each coefficient must be finite and >= 0");
      TEST_ASSERT(c[t] <= FREE_FALL, "no coefficient grows as the hot gas empties");
    }
    if (halo.Vvir <= 0.0 || halo.Rvir <= 0.0 || galaxy.HotGas <= 0.0) {
      TEST_ASSERT(c[COOLING] == 0.0 && c[ACCRETION] == 0.0, "nothing moves without gas or a halo");
    } else if (galaxy.Rheat == 0.0) {
      TEST_ASSERT(c[COOLING] + c[ACCRETION] > 0.0, "gas in a halo cools or is accreted");
    }
  }
  stop_law();
  return TEST_PASS;
}

int test_table_lookup_keeps_no_state(void) {
  enum { TEMPERATURES = 13, METALLICITIES = 9, LOOKUPS = TEMPERATURES * METALLICITIES };
  double forward[LOOKUPS], backward[LOOKUPS], again[LOOKUPS];
  TEST_ASSERT(start_law("0.08") == 0, "init should succeed");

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
  const double midway = get_metaldependent_cooling_rate(6.0, log10(0.02) - 0.25);
  TEST_ASSERT(fabs(log10(midway) + 22.14) <= 1e-6, "the lookup should interpolate");
  stop_law();
  return TEST_PASS;
}

int test_startup_checks_the_efficiency(void) {
  static const struct {
    const char *value;
    int accepted;
  } rows[] = {{"0", 1}, {"0.08", 1}, {"2", 1}, {"10", 1}, {"-0.01", 0}, {"10.01", 0}};
  ensure_modules_registered();

  for (size_t i = 0; i < sizeof(rows) / sizeof(rows[0]); i++) {
    configure(rows[i].value);
    init_memory_system(0);
    MimicConfig.SubSteps = 1;
    MimicConfig.RateIntegration = (struct MimicRateIntegration){.scheme = RATE_SCHEME_EXPLICIT,
                                                                .relative_tolerance = 1.0e-4,
                                                                .absolute_tolerance = 1.0e-7,
                                                                .max_steps_per_segment = 100000,
                                                                .max_rejections_per_step = 30};
    add_phases();

    FILE *capture = tmpfile();
    TEST_ASSERT(capture != NULL, "a temporary file should open");
    FILE *old_out = set_log_output(capture);
    const int rc = module_system_init();
    set_log_output(old_out);
    const char *log = read_captured_log(capture);
    fclose(capture);

    if (rows[i].accepted) {
      TEST_ASSERT(rc == 0, "start-up should accept the efficiency");
      module_system_cleanup();
    } else {
      TEST_ASSERT(rc != 0, "start-up should refuse the efficiency");
      TEST_ASSERT(strstr(log, "RadioModeEfficiency") != NULL &&
                      strstr(log, "out of valid range [0, 10]") != NULL,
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
  printf("UNIT TEST: Cooling and Radio Mode Rate Laws\n");
  printf("============================================================\n");

  TEST_RUN(test_law_values);
  TEST_RUN(test_past_heating);
  TEST_RUN(test_nothing_moves_at_zero);
  TEST_RUN(test_third_limit);
  TEST_RUN(test_no_limit_without_accretion);
  TEST_RUN(test_complete_suppression);
  TEST_RUN(test_table_without_past_heating);
  TEST_RUN(test_free_fall_sets_in_above_the_virial_radius);
  TEST_RUN(test_cooling_is_continuous);
  TEST_RUN(test_coefficients_are_finite);
  TEST_RUN(test_table_lookup_keeps_no_state);
  TEST_RUN(test_startup_checks_the_efficiency);

  TEST_SUMMARY();

  return TEST_RESULT();
}
