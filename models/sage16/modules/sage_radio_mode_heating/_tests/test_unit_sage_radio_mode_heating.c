/**
 * @file    test_unit_sage_radio_mode_heating.c
 * @brief   Unit tests for sage_radio_mode_heating module
 *
 * Validates: the radio-mode AGN call under each accretion recipe, its caps and guards
 *
 * Expected values are hand-derived literals or SAGE's expressions written inline, never a call of
 * the code under test.
 *
 * Test cases:
 *   - test_cold_cloud_agn_rate_below_threshold: no accretion when the black hole is below the cold
 *     cloud threshold
 *   - test_eddington_limit: the accretion is the Eddington rate times dt when the empirical rate
 *     exceeds it
 *   - test_radio_accretion_rows: a table over the empirical, Bondi and cold cloud rates where no
 *     cap binds, the heating and reservoir caps, the hot-gas metals debit, the Rheat suppression
 *     (partial, complete, held ratchet), the efficiency, AGNrecipe 0 and the zero cooling, hot gas
 *     and black hole guards, each asserting the black hole, hot pair, cooling mass, Rheat and
 *     Heating
 *   - test_published_heating_rows: PublishedRadioHeating 1 on hand-worked cases at three substep
 *     lengths, each asserting the gas cooled, Rheat, the black hole, the hot pair and Heating
 *   - test_published_heating_needs_all_four_quantities: HotGas, Rvir, Vvir and Rcool each at 0
 *   - test_steady_heating_radius: over 1000 calls the published radius stays, the default one grows
 *   - test_published_heating_long_substep: C dt above the hot gas limits the masses, not Rheat
 *   - test_published_heating_time_and_type_rules: orphans, the first snapshot, an invalid interval
 *   - test_published_heating_parameter_rules: accepted values and refusals by name
 *   - test_published_heating_zero_is_the_default: 0 and an absent key agree bit for bit
 *   - test_orphan_galaxy_processed: Type 2 galaxies are processed like centrals (SAGE parity)
 *   - test_module_initialization: module_system_init accepts the module's placement
 *
 */

#include "../../../../tests/framework/test_framework.h"
#include "core/module_registry.h"
#include "../../../../tests/framework/test_phase_config.h"
#include "core/module_interface.h"
#include "include/types.h"
#include "include/proto.h"
#include "include/globals.h"
#include "util/error.h"
#include "util/memory.h"

#include <stdio.h>
#include <string.h>
#include <math.h>
#include <float.h>

/* Shared SAGE16 test fixture boilerplate (counters, config reset, module registration) */
#include "modules/_tests/sage_test_fixtures.h"

/* Module parameters (extern declarations to access module internals for testing) */
extern double RADIO_MODE_EFFICIENCY;
extern int AGN_RECIPE_ON;

/* Module functions (extern declarations for direct testing) */
extern int sage_radio_mode_heating_init(void);
extern int sage_radio_mode_heating_process(struct ModuleContext *ctx, struct Halo *halos, int ngal);
extern int sage_radio_mode_heating_cleanup(void);
extern int sage_apply_cooling_process(struct ModuleContext *ctx, struct Halo *halos, int ngal);

// ============================================================================
// TEST FIXTURES
// ============================================================================

/**
 * @brief   Setup test galaxy with specified properties
 *
 * @param   halo            Halo structure to initialize
 * @param   gal             Galaxy structure to initialize
 * @param   mvir            Virial mass [1e10 Msun/h]
 * @param   vvir            Virial velocity [km/s]
 * @param   rvir            Virial radius [Mpc/h]
 * @param   hot_gas         Hot gas mass [1e10 Msun/h]
 * @param   black_hole_mass Black hole mass [1e10 Msun/h]
 * @param   cooling_gas     Cooling gas rate [1e10 Msun/h per timestep]
 * @param   rcool           Cooling radius [Mpc/h]
 * @param   rheat           Heating radius [Mpc/h]
 */
static void setup_test_galaxy(struct Halo *halo, struct GalaxyData *gal, double mvir, double vvir,
                              double rvir, double hot_gas, double black_hole_mass,
                              double cooling_gas, double rcool, double rheat) {
  memset(halo, 0, sizeof(struct Halo));
  memset(gal, 0, sizeof(struct GalaxyData));

  halo->Type = 0; /* Central galaxy */
  halo->Mvir = (float)mvir;
  halo->Vvir = (float)vvir;
  halo->Rvir = (float)rvir;
  halo->SnapNum = 63;
  halo->dT = 0.01; /* Timestep for heating rate calculation */
  halo->galaxy = gal;

  gal->HotGas = (float)hot_gas;
  gal->MetalsHotGas = (float)(hot_gas * 0.02); /* 2% metallicity */
  gal->BlackHoleMass = (float)black_hole_mass;
  gal->CoolingGas = (float)cooling_gas;
  gal->Rcool = (float)rcool;
  gal->Rheat = (float)rheat;
  gal->Heating = 0.0;
}

/**
 * @brief   Setup test parameters
 *
 * @param   efficiency  Radio mode efficiency
 * @param   recipe      AGN recipe (0=off, 1=empirical, 2=Bondi, 3=cold cloud)
 */
static void setup_test_parameters(double efficiency, int recipe) {
  /* Set model parameters in MimicConfig */
  int idx = 0;

  snprintf(MimicConfig.ModelParams[idx].param_name, MAX_STRING_LEN, "RadioModeEfficiency");
  snprintf(MimicConfig.ModelParams[idx++].value, MAX_STRING_LEN, "%.6f", efficiency);

  snprintf(MimicConfig.ModelParams[idx].param_name, MAX_STRING_LEN, "AGNrecipe");
  snprintf(MimicConfig.ModelParams[idx++].value, MAX_STRING_LEN, "%d", recipe);

  MimicConfig.NumModelParams = idx;
}

/**
 * @brief   Create minimal module context for testing
 *
 * @param   ctx         Context to initialize
 * @param   dt          Time step
 */
static void setup_test_context(struct ModuleContext *ctx, double dt) {
  memset(ctx, 0, sizeof(struct ModuleContext));
  ctx->substep_dt = dt;
  ctx->redshift = 0.0;
  ctx->time = 13.8;
  ctx->snapshot_number = 63;
  ctx->substep_number = 0;
  ctx->num_substeps = 1;
  ctx->params = &MimicConfig;

  /* Set unit conversions (typical values) */
  MimicConfig.UnitMass_in_g = 1.989e43;     /* 1e10 Msun/h */
  MimicConfig.UnitTime_in_s = 3.08568e16;   /* ~1 Gyr/h */
  MimicConfig.UnitEnergy_in_cgs = 1.989e53; /* Energy units */
  MimicConfig.Hubble_h = 0.73;
  MimicConfig.G = 43.0071;                       /* the Bondi rate's G */
  MimicConfig.UnitDensity_in_cgs = 6.769911e-22; /* the Bondi rate's x */
}

// ============================================================================
// PHYSICS CALCULATION TESTS
// ============================================================================

/**
 * @test    test_cold_cloud_agn_rate_below_threshold
 * @brief   Test cold cloud AGN accretion when BH mass below threshold
 *
 * Expected: No AGN accretion: the black hole stays as it was
 * Validates: Cold cloud threshold logic (BH > 1e-4 Mvir (Rcool / Rvir)^3 triggers it)
 */
int test_cold_cloud_agn_rate_below_threshold(void) {
  /* ===== SETUP ===== */
  init_memory_system(0);
  reset_config();

  setup_test_parameters(0.08, 3); /* Cold cloud mode */
  sage_radio_mode_heating_init();

  /* Setup galaxy where BH is below cold cloud threshold */
  struct Halo halo;
  struct GalaxyData gal;
  const double mvir = 100.0;
  const double vvir = 200.0;
  const double rvir = 0.2;
  const double rcool = 0.05;
  const double hot_gas = 10.0;
  const double cooling_gas = 1.0;

  /* Calculate threshold and set BH mass below it */
  const double threshold = 0.0001 * mvir * pow(rcool / rvir, 3.0);
  const double black_hole_mass = threshold * 0.5; /* Below threshold */

  setup_test_galaxy(&halo, &gal, mvir, vvir, rvir, hot_gas, black_hole_mass, cooling_gas, rcool,
                    0.0);

  struct ModuleContext ctx;
  setup_test_context(&ctx, 0.01);

  const double initial_bh_mass = gal.BlackHoleMass;

  /* ===== EXECUTE ===== */
  sage_radio_mode_heating_process(&ctx, &halo, 1);

  /* ===== VALIDATE ===== */
  TEST_ASSERT_DOUBLE_EQUAL(gal.BlackHoleMass, initial_bh_mass, 1e-10,
                           "BH mass should not change when below threshold");

  /* ===== CLEANUP ===== */
  sage_radio_mode_heating_cleanup();
  check_memory_leaks();

  return TEST_PASS;
}

/**
 * @test    test_eddington_limit
 * @brief   Test that AGN accretion is limited by Eddington rate
 *
 * Expected: Accretion limited even with high cooling rate
 * Validates: Eddington rate limiting physics
 */
int test_eddington_limit(void) {
  /* ===== SETUP ===== */
  init_memory_system(0);
  reset_config();

  /* Use maximum valid efficiency */
  setup_test_parameters(1.0, 1); /* Maximum valid efficiency */
  sage_radio_mode_heating_init();

  /* Small BH mass = low Eddington rate */
  struct Halo halo;
  struct GalaxyData gal;
  const double black_hole_mass = 0.0001; /* Very small BH */
  const double hot_gas = 10.0;
  const double cooling_gas = 10.0; /* Very high cooling */

  /* Vvir 400: the empirical rate (8 times that at 200 km/s, 7.8e-3) is 2.5 times the Eddington
   * rate (3.1e-3), and the heating (3.4 of the cooling mass 10) does not cap the accretion */
  setup_test_galaxy(&halo, &gal, 100.0, 400.0, 0.2, hot_gas, black_hole_mass, cooling_gas, 0.05,
                    0.0);

  struct ModuleContext ctx;
  const double dt = 0.01;
  setup_test_context(&ctx, dt);

  /* Calculate expected Eddington rate */
  const double edd_luminosity = 1.3e38 * black_hole_mass * 1e10 / ctx.params->Hubble_h;
  const double edd_rate =
      edd_luminosity / (ctx.params->UnitEnergy_in_cgs / ctx.params->UnitTime_in_s) / (0.1 * 9e10);
  const double max_accretion = edd_rate * dt;

  const double initial_bh_mass = gal.BlackHoleMass;

  /* ===== EXECUTE ===== */
  sage_radio_mode_heating_process(&ctx, &halo, 1);

  /* ===== VALIDATE ===== */
  const double accreted = gal.BlackHoleMass - initial_bh_mass;
  TEST_ASSERT(accreted > 0.0, "Some accretion should occur");
  TEST_ASSERT(accreted <= max_accretion * 1.01, "Accretion should be Eddington-limited");
  /* 1e-5 relative: the float BlackHoleMass store */
  TEST_ASSERT_DOUBLE_EQUAL(accreted, max_accretion, 1e-5 * max_accretion,
                           "Accretion should equal the Eddington rate times dt");

  /* ===== CLEANUP ===== */
  sage_radio_mode_heating_cleanup();
  check_memory_leaks();

  return TEST_PASS;
}

// ============================================================================
// THE ACCRETION, HEATING AND GUARD TABLE
// ============================================================================

/** @brief Fails the case naming the table row and the quantity that missed */
#define ROW_ASSERT(cond, row, what)                                                                \
  do {                                                                                             \
    char row_msg[160];                                                                             \
    snprintf(row_msg, sizeof(row_msg), "row '%s': %s", (row)->name, (what));                       \
    TEST_ASSERT(cond, row_msg);                                                                    \
  } while (0)

/**
 * @brief One radio-mode call and the galaxy it must leave
 *
 * The substep is dt = 0.01 (also the halo's dT), Rcool is 0.05, and the hot gas carries a
 * metallicity of 0.02. The expectations are hand-derived literals or expressions of SAGE's chain:
 * the accretion rate of the recipe (below), the Eddington cap, the cap at the hot gas, the heating
 * coefficient (1.34e5 / Vvir)^2 (448900 at Vvir 200), the cap of the heating to the suppressed
 * cooling mass, the suppression (1 - Rheat / Rcool) CoolingGas, the Rheat ratchet
 * (AGNheating / suppressed) Rcool and Heating += 0.5 AGNheating Vvir^2 / dT.
 *
 * The rates, with the test's units (UnitMass 1.989e43 g, UnitTime 3.08568e16 s, so a unit
 * conversion of 10.22465):
 *   empirical (1): eff / 10.22465 (BH / 0.01) (Vvir / 200)^3 ((HotGas / Mvir) / 0.1), without the
 *                  hot fraction when Mvir is 0
 *   Bondi (2):     (2.5 pi G)(0.375 * 0.6 x) BH eff, x = proton mass k_B (35.9 Vvir^2) / Lambda
 *                  / (UnitDensity UnitTime), with G 43.0071 and UnitDensity 6.769911e-22
 *   cold cloud (3): 1e-4 CoolingGas / dt when BH > 1e-4 Mvir (Rcool / Rvir)^3 (Mvir 100, Rcool
 *                  0.05, Rvir 0.2 give a threshold of 1.5625e-4), else 0
 */
struct accretion_row {
  const char *name;
  /* the call */
  int recipe;        /**< AGNrecipe */
  double efficiency; /**< RadioModeEfficiency */
  double mvir;
  double vvir; /**< Vvir [km/s] */
  double hot_gas;
  double black_hole_mass;
  double cooling_gas;
  double rheat;
  double lambda; /**< the carried cooling function (Bondi only) */
  /* the galaxy afterwards */
  double accreted;      /**< black hole growth, and the hot gas and its metals drawn */
  double cooling_after; /**< CoolingGas */
  double rheat_after;
  double heating_after; /**< Heating, divided by dT */
};

/**
 * @test    test_radio_accretion_rows
 * @brief   The three accretion recipes, the caps, the ratchet, Heating, the metals debit, the
 *          Rheat suppression and the guards, one row per input, each asserted against the whole
 *          galaxy
 *
 * Validates: the Bondi, empirical and cold cloud rates at values where no cap binds (so the rate
 *            is observed), and each cap and guard where it does
 */
int test_radio_accretion_rows(void) {
  static const struct accretion_row rows[] = {
      /* Empirical rate 7.8242e-5 with a black hole of 1e-4 (far below the Eddington rate), so
       * accreted = 7.8242e-7 and AGNheating = 448900 accreted = 0.35123, below the cooling mass
       * 1.0; Rheat ratchets to 0.35123 / 1.0 * 0.05 */
      {"empirical_below_caps", 1, 0.08, 100.0, 200.0, 10.0, 1.0e-4, 1.0, 0.0, 0.0, 7.824228012e-7,
       1.0, 0.0175614804, 702459.1909},
      /* The rate goes as Vvir^3 (1.5^3 = 3.375 times) and the heating coefficient as Vvir^-2 */
      {"empirical_vvir_300", 1, 0.08, 100.0, 300.0, 10.0, 1.0e-4, 1.0, 0.0, 0.0, 2.640676954e-6,
       1.0, 0.0263422206, 2370799.769},
      /* Half the hot fraction halves the rate */
      {"empirical_half_hot_fraction", 1, 0.08, 100.0, 200.0, 5.0, 1.0e-4, 1.0, 0.0, 0.0,
       3.912114006e-7, 1.0, 0.008780740201, 351229.5954},
      /* Mvir 0 drops the hot fraction: the rate of the first row at half its hot gas */
      {"empirical_mvir_zero", 1, 0.08, 0.0, 200.0, 5.0, 1.0e-4, 1.0, 0.0, 0.0, 7.824228012e-7, 1.0,
       0.0175614804, 702459.1909},
      /* The heating cap: a black hole of 0.01 would heat 1.0 and more than the cooling mass 1.0,
       * so accreted falls to 1.0 / 448900, the heating to 1.0 and Rheat to Rcool */
      {"empirical_heating_cap", 1, 0.08, 100.0, 200.0, 10.0, 0.01, 1.0, 0.0, 0.0, 1.0 / 448900.0,
       1.0, 0.05, 2000000.0},
      /* Bondi at Lambda 1e-26: x = 1.58e-3 and a rate of 9.6512e-5 */
      {"bondi_below_caps", 2, 0.08, 100.0, 200.0, 10.0, 0.01, 1.0, 0.0, 1.0e-26, 9.651239478e-7,
       1.0, 0.02166220732, 866488.2803},
      /* Cold cloud above the threshold, at Vvir 2000 so that the heating (0.4489 of the cooling
       * mass) is not capped: accreted = 1e-4 CoolingGas whatever dt */
      {"cold_cloud_above", 3, 0.08, 100.0, 2000.0, 10.0, 0.01, 1.0, 0.0, 0.0, 1.0e-4, 1.0,
       0.02244500071, 89780000.0},
      /* The reservoir cap: only 5e-5 of hot gas against 1e-4 of accretion, so the hot gas and
       * its metals are emptied */
      {"cold_cloud_reservoir_cap", 3, 0.08, 100.0, 2000.0, 5.0e-5, 0.01, 1.0, 0.0, 0.0,
       4.999999874e-5, 1.0, 0.01122249942, 44889998.87},
      /* The metals debit: 1e-3 of accretion from hot gas at metallicity 0.02 lowers
       * MetalsHotGas by 2e-5 (a float step at 0.2 is 1.5e-8) */
      {"metals_debit", 3, 0.08, 100.0, 2000.0, 10.0, 0.01, 10.0, 0.0, 0.0, 1.0e-3, 10.0,
       0.02244500071, 897800000.0},
      /* Rheat 0.01 suppresses the mass to 0.8 and the ratchet (0.35123 / 0.8 * 0.05) raises Rheat
       * past 0.01; Rheat 0.025 halves the mass; with a mass of 100 suppressed to 50 the ratchet
       * value is below the Rheat held, which stays */
      {"rheat_raised", 1, 0.08, 100.0, 200.0, 10.0, 1.0e-4, 1.0, 0.01, 0.0, 7.824228012e-7, 0.8,
       0.0219518505, 702459.1909},
      {"rheat_half", 1, 0.08, 100.0, 200.0, 10.0, 1.0e-4, 1.0, 0.025, 0.0, 7.824228012e-7, 0.5,
       0.03512296081, 702459.1909},
      {"rheat_held", 1, 0.08, 100.0, 200.0, 10.0, 1.0e-4, 100.0, 0.025, 0.0, 7.824228012e-7, 50.0,
       0.025, 702459.1909},
      /* Rheat at and above Rcool suppresses the cooling mass completely: nothing is left to
       * heat, so the heating cap leaves no accretion */
      {"rheat_equals_rcool", 1, 0.08, 100.0, 200.0, 10.0, 1.0e-4, 1.0, 0.05, 0.0, 0.0, 0.0, 0.05,
       0.0},
      {"rheat_above_rcool", 1, 0.08, 100.0, 200.0, 10.0, 1.0e-4, 1.0, 0.06, 0.0, 0.0, 0.0, 0.06,
       0.0},
      /* The accretion is linear in the efficiency (the 0.08 rows above are the middle) */
      {"efficiency_half", 1, 0.04, 100.0, 200.0, 10.0, 1.0e-4, 1.0, 0.0, 0.0, 3.912114006e-7, 1.0,
       0.008780740201, 351229.5954},
      {"efficiency_double", 1, 0.16, 100.0, 200.0, 10.0, 1.0e-4, 1.0, 0.0, 0.0, 1.564845602e-6, 1.0,
       0.03512296081, 1404918.382},
      {"efficiency_zero", 1, 0.0, 100.0, 200.0, 10.0, 1.0e-4, 1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0},
      /* AGNrecipe 0 returns before touching anything: the mass is not suppressed (0.6 would be
       * the suppressed value at Rheat 0.02), Rheat stays and nothing accretes */
      {"agn_off", 0, 0.08, 100.0, 200.0, 10.0, 1.0e-4, 1.0, 0.02, 0.0, 0.0, 1.0, 0.02, 0.0},
      /* The guards: no cooling mass leaves the galaxy as it was; no hot gas or no black hole
       * accretes nothing, but the mass is still suppressed (1 - 0.02 / 0.05 = 0.6) and Rheat is
       * not ratcheted */
      {"zero_cooling", 1, 0.08, 100.0, 200.0, 10.0, 1.0e-4, 0.0, 0.02, 0.0, 0.0, 0.0, 0.02, 0.0},
      {"zero_hot_gas", 1, 0.08, 100.0, 200.0, 0.0, 1.0e-4, 1.0, 0.02, 0.0, 0.0, 0.6, 0.02, 0.0},
      {"zero_black_hole", 1, 0.08, 100.0, 200.0, 10.0, 0.0, 1.0, 0.02, 0.0, 0.0, 0.6, 0.02, 0.0},
  };

  init_memory_system(0);
  for (size_t k = 0; k < sizeof(rows) / sizeof(rows[0]); k++) {
    const struct accretion_row *r = &rows[k];
    reset_config();
    setup_test_parameters(r->efficiency, r->recipe);
    TEST_ASSERT(sage_radio_mode_heating_init() == 0, "init must accept the row's parameters");

    struct Halo halo;
    struct GalaxyData gal;
    struct ModuleContext ctx;
    setup_test_galaxy(&halo, &gal, r->mvir, r->vvir, 0.2, r->hot_gas, r->black_hole_mass,
                      r->cooling_gas, 0.05, r->rheat);
    gal.CoolingLambda = r->lambda;
    setup_test_context(&ctx, 0.01);

    const double hot0 = gal.HotGas, metals0 = gal.MetalsHotGas, bh0 = gal.BlackHoleMass;
    ROW_ASSERT(sage_radio_mode_heating_process(&ctx, &halo, 1) == 0, r, "process succeeds");

    /* The reservoirs are floats: a tolerance of two float steps of the value the row starts from */
    const double acc = r->accreted;
    const double hot_expected = hot0 - acc;
    const double metals_expected = hot0 > 0.0 ? metals0 - (metals0 / hot0) * acc : metals0;
    ROW_ASSERT(fabs((gal.BlackHoleMass - bh0) - acc) <= 2.0 * FLT_EPSILON * (bh0 + acc), r,
               "black hole growth");
    ROW_ASSERT(fabs(gal.HotGas - hot_expected) <= 2.0 * FLT_EPSILON * hot0, r, "hot gas drawn");
    ROW_ASSERT(fabs(gal.MetalsHotGas - metals_expected) <= 2.0 * FLT_EPSILON * metals0, r,
               "hot gas metals drawn at its metallicity");
    ROW_ASSERT(fabs(gal.CoolingGas - r->cooling_after) <= 2.0 * FLT_EPSILON * r->cooling_after, r,
               "cooling mass");
    ROW_ASSERT(fabs(gal.Rheat - r->rheat_after) <= 2.0 * FLT_EPSILON * r->rheat_after, r,
               "heating radius");
    ROW_ASSERT(fabs(gal.Heating - r->heating_after) <= 1.0e-6 * r->heating_after, r,
               "Heating energy");

    sage_radio_mode_heating_cleanup();
  }
  check_memory_leaks();
  return TEST_PASS;
}

// ============================================================================
// THE PUBLISHED HEATING (PublishedRadioHeating 1)
// ============================================================================

/**
 * @brief Set the three parameters the module reads and initialise it
 *
 * @param   published   PublishedRadioHeating as written in a run file, NULL to leave the key out
 * @param   efficiency  RadioModeEfficiency
 * @param   recipe      AGNrecipe
 * @return  what the module's init() returns
 */
static int init_with_published(const char *published, double efficiency, int recipe) {
  reset_config();
  setup_test_parameters(efficiency, recipe);
  if (published != NULL) {
    const int idx = MimicConfig.NumModelParams++;
    snprintf(MimicConfig.ModelParams[idx].param_name, MAX_STRING_LEN, "PublishedRadioHeating");
    snprintf(MimicConfig.ModelParams[idx].value, MAX_STRING_LEN, "%s", published);
  }
  return sage_radio_mode_heating_init();
}

/* The halo of the published-heating tests, in numbers a float holds exactly. Vvir is high so that b
 * is small, and the accretion that heats a given mass is then many float steps of the hot gas:
 *
 *   b = (1.34e5 / 2680)^2 = 2500, t_dyn = 0.25 / 2680
 *   C = (HotGas / Rvir) Rcool / (2 t_dyn) = (10 / 0.25) 0.0625 * 2680 / 0.5 = 13400
 *
 * With the tests' units the Bondi rate at this Vvir is 21.66220749 BH eff (1e-26 / Lambda) and the
 * Eddington rate 30.69686931 BH, so at the black hole mass 0.25 the heating b A / C is
 * 1.010364155 eff (1e-26 / Lambda) by Bondi and 1.43 by Eddington. */
#define PUB_RVIR 0.25
#define PUB_VVIR 2680.0
#define PUB_HOT_GAS 10.0
#define PUB_RCOOL 0.0625
#define PUB_B 2500.0
#define PUB_BLACK_HOLE 0.25
#define PUB_LAMBDA_QUARTER 4.041456622e-26 /* b A / C = 0.25 at C = 13400 and efficiency 1 */
#define PUB_HEATING 1.0e9                  /* the Heating of earlier substeps */

/** @brief The halo above over an interval dT cut into num_substeps substeps */
static void setup_published_galaxy(struct Halo *halo, struct GalaxyData *gal,
                                   struct ModuleContext *ctx, double black_hole_mass, double rcool,
                                   double rheat, double lambda, double dT, int num_substeps) {
  setup_test_galaxy(halo, gal, 100.0, PUB_VVIR, PUB_RVIR, PUB_HOT_GAS, black_hole_mass, 1.0, rcool,
                    rheat);
  gal->Rcool = rcool; /* a double property: the fixture's float cast is undone */
  gal->CoolingLambda = lambda;
  gal->Heating = PUB_HEATING;
  halo->dT = dT;
  setup_test_context(ctx, dT / num_substeps);
  ctx->num_substeps = num_substeps;
}

/**
 * @brief One case of the published heating, asserted at three substep lengths
 *
 * With C the cooling rate and f = b A / C the heating as a fraction of it, both worked by hand from
 * the row's inputs, a substep dt must give accreted = f C dt / b, cooled = kept C dt with
 * kept = max(0, 1 - Rheat / Rcool) at the new Rheat, and Heating += 0.5 f C dt Vvir^2 / dT.
 */
struct published_row {
  const char *name;
  /* the call */
  double efficiency; /**< RadioModeEfficiency */
  double black_hole_mass;
  double rcool;
  double rheat;
  double lambda; /**< the carried cooling function, which sets the Bondi rate */
  double dT;     /**< the interval; C dT is about 0.8 to 0.9 of the hot gas */
  /* the galaxy afterwards */
  double cooling_rate;  /**< C */
  double heating_ratio; /**< f */
  double rheat_after;
  double kept; /**< the fraction of C dt left in CoolingGas */
};

/**
 * @test    test_published_heating_rows
 * @brief   The published heating on hand-worked cases, each at three substep lengths
 *
 * Validates: the cooling rate in both regimes, the Bondi and Eddington rates and the limit C / b,
 *            the heating radius (raised, held, equal to and beyond Rcool), and the masses and
 *            energy that follow from them
 */
int test_published_heating_rows(void) {
  static const struct published_row rows[] = {
      /* Heating at a quarter of the cooling: Rheat = 0.25 Rcool, three quarters still cools */
      {"heating_below_cooling", 1.0, PUB_BLACK_HOLE, PUB_RCOOL, 0.0, PUB_LAMBDA_QUARTER, 6.0e-4,
       13400.0, 0.25, 0.015625, 0.75},
      /* An efficiency above 1, with Lambda doubled: the same rate */
      {"efficiency_two", 2.0, PUB_BLACK_HOLE, PUB_RCOOL, 0.0, 2.0 * PUB_LAMBDA_QUARTER, 6.0e-4,
       13400.0, 0.25, 0.015625, 0.75},
      /* The earlier radius, half of Rcool, is held and halves the cooling; the black hole still
       * accretes at the present rate */
      {"earlier_radius_larger", 1.0, PUB_BLACK_HOLE, PUB_RCOOL, 0.03125, PUB_LAMBDA_QUARTER, 6.0e-4,
       13400.0, 0.25, 0.03125, 0.5},
      /* The present radius replaces an earlier one of Rcool / 8, which has no other effect */
      {"present_radius_larger", 1.0, PUB_BLACK_HOLE, PUB_RCOOL, 0.0078125, PUB_LAMBDA_QUARTER,
       6.0e-4, 13400.0, 0.25, 0.015625, 0.75},
      /* The heating by Bondi (9.02 C and 10.5 C) and by Eddington (1.28 C and 1.49 C) both above
       * the cooling: f is exactly 1. The float Rheat rounds to above the double Rcool 0.07 and to
       * below 0.06; C is 214400 Rcool */
      {"heating_above_cooling_rounded_up", 1.0, PUB_BLACK_HOLE, 0.07, 0.0, 1.0e-27, 6.0e-4, 15008.0,
       1.0, 0.07, 0.0},
      {"heating_above_cooling_rounded_down", 1.0, PUB_BLACK_HOLE, 0.06, 0.0, 1.0e-27, 6.0e-4,
       12864.0, 1.0, 0.06, 0.0},
      /* An earlier radius beyond Rcool stops the cooling and is kept */
      {"earlier_radius_beyond_rcool", 1.0, PUB_BLACK_HOLE, PUB_RCOOL, 0.125, PUB_LAMBDA_QUARTER,
       6.0e-4, 13400.0, 0.25, 0.125, 0.0},
      /* No black hole: no heating, and an earlier radius of Rcool / 4 acts alone */
      {"no_black_hole", 1.0, 0.0, PUB_RCOOL, 0.015625, PUB_LAMBDA_QUARTER, 6.0e-4, 13400.0, 0.0,
       0.015625, 0.75},
      /* Rcool = 1.5 Rvir: C = HotGas / t_dyn = 107200 (the formula for Rcool inside Rvir would give
       * 80400), and the heating by Bondi an eighth of it */
      {"rcool_above_rvir", 1.0, PUB_BLACK_HOLE, 0.375, 0.0, 1.010364155e-26, 8.0e-5, 107200.0,
       0.125, 0.046875, 0.875},
      /* A black hole of 1/32, whose heating by Bondi (1.26 C) is above that by Eddington */
      {"eddington_limit", 1.0, 1.0 / 32.0, PUB_RCOOL, 0.0, 1.0e-27, 6.0e-4, 13400.0, 0.1789696205,
       0.01118560128, 0.8210303795},
  };
  /* At 16 substeps the smallest debit is still 20 float steps of the hot gas, and of its metals */
  static const int substeps[] = {1, 4, 16};

  init_memory_system(0);
  for (size_t k = 0; k < sizeof(rows) / sizeof(rows[0]); k++) {
    const struct published_row *r = &rows[k];
    TEST_ASSERT(init_with_published("1", r->efficiency, 2) == 0, "init must accept the row");

    for (size_t n = 0; n < sizeof(substeps) / sizeof(substeps[0]); n++) {
      const double dt = r->dT / substeps[n];
      struct Halo halo;
      struct GalaxyData gal;
      struct ModuleContext ctx;
      setup_published_galaxy(&halo, &gal, &ctx, r->black_hole_mass, r->rcool, r->rheat, r->lambda,
                             r->dT, substeps[n]);
      const double metals0 = gal.MetalsHotGas;
      ROW_ASSERT(sage_radio_mode_heating_process(&ctx, &halo, 1) == 0, r, "process succeeds");

      const double heated = r->heating_ratio * r->cooling_rate * dt;
      const double accreted = heated / PUB_B;
      const double cooled = r->kept * r->cooling_rate * dt;
      const double heating = PUB_HEATING + 0.5 * heated * PUB_VVIR * PUB_VVIR / r->dT;

      /* The literals carry ten digits; the reservoirs are floats, held to one float step. A cooled
       * mass of 0 is exact */
      ROW_ASSERT(fabs(gal.CoolingGas - cooled) <= 1.0e-8 * cooled, r, "gas cooled");
      ROW_ASSERT(gal.Rheat == (float)r->rheat_after, r, "heating radius");
      ROW_ASSERT(fabs((gal.BlackHoleMass - r->black_hole_mass) - accreted) <=
                     FLT_EPSILON * (r->black_hole_mass + accreted),
                 r, "black hole growth");
      ROW_ASSERT(fabs(gal.HotGas - (PUB_HOT_GAS - accreted)) <= FLT_EPSILON * PUB_HOT_GAS, r,
                 "hot gas drawn");
      ROW_ASSERT(fabs(gal.MetalsHotGas - metals0 * (1.0 - accreted / PUB_HOT_GAS)) <=
                     FLT_EPSILON * metals0,
                 r, "hot gas metals drawn at its metallicity");
      ROW_ASSERT(fabs(gal.Heating - heating) <= 1.0e-8 * heating, r, "Heating energy");
    }
    sage_radio_mode_heating_cleanup();
  }
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test    test_published_heating_needs_all_four_quantities
 * @brief   With HotGas, Rvir, Vvir or Rcool at 0, nothing is accreted or cooled and Rheat is kept
 *
 * Validates: each guard on its own, at two substep lengths, with the cooling budget set to 1 so
 *            that it must be cleared
 */
int test_published_heating_needs_all_four_quantities(void) {
  static const struct {
    const char *name;
  } rows[] = {{"HotGas 0"}, {"Rvir 0"}, {"Vvir 0"}, {"Rcool 0"}};
  static const int substeps[] = {1, 100};

  init_memory_system(0);
  TEST_ASSERT(init_with_published("1", 1.0, 2) == 0, "init must accept the parameters");
  for (size_t k = 0; k < 4; k++) {
    for (size_t n = 0; n < 2; n++) {
      struct Halo halo;
      struct GalaxyData gal;
      struct ModuleContext ctx;
      setup_published_galaxy(&halo, &gal, &ctx, PUB_BLACK_HOLE, PUB_RCOOL, 0.015625,
                             PUB_LAMBDA_QUARTER, 0.01, substeps[n]);
      gal.HotGas = k == 0 ? 0.0f : gal.HotGas;
      halo.Rvir = k == 1 ? 0.0 : halo.Rvir;
      halo.Vvir = k == 2 ? 0.0 : halo.Vvir;
      gal.Rcool = k == 3 ? 0.0 : gal.Rcool;

      struct GalaxyData expected = gal;
      expected.CoolingGas = 0.0;
      ROW_ASSERT(sage_radio_mode_heating_process(&ctx, &halo, 1) == 0, &rows[k],
                 "process succeeds");
      ROW_ASSERT(memcmp(&gal, &expected, sizeof(gal)) == 0, &rows[k],
                 "only CoolingGas may change, to 0");
    }
  }
  sage_radio_mode_heating_cleanup();
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @brief Call the module 1000 times on one galaxy, restored before each call except for Rheat
 *
 * @param   first   Output: Rheat after the first call
 * @return  Rheat after the last call
 */
static float rheat_after_1000_calls(float *first) {
  struct Halo halo;
  struct GalaxyData gal;
  struct ModuleContext ctx;
  /* Heating at 0.3 of the cooling, with C dt = 13400 / 13400 = 1, the fixture's cooling budget */
  setup_published_galaxy(&halo, &gal, &ctx, PUB_BLACK_HOLE, PUB_RCOOL, 0.0, 3.367880518e-26,
                         1.0 / 1340.0, 10);
  const struct GalaxyData initial = gal;
  for (int call = 0; call < 1000; call++) {
    const float rheat = gal.Rheat;
    gal = initial;
    gal.Rheat = rheat;
    if (sage_radio_mode_heating_process(&ctx, &halo, 1) != 0) {
      return -1.0f;
    }
    if (call == 0) {
      *first = gal.Rheat;
    }
  }
  return gal.Rheat;
}

/**
 * @test    test_steady_heating_radius
 * @brief   Under steady heating the published radius is reached in one call and stays
 *
 * Validates: with PublishedRadioHeating 1, Rheat = 0.3 Rcool after the first and after the 1000th
 *            call; without it the first call gives the same radius, which then grows to Rcool,
 *            since each call measures the heating against the cooling already reduced
 */
int test_steady_heating_radius(void) {
  float first = 0.0f;
  init_memory_system(0);

  TEST_ASSERT(init_with_published("1", 1.0, 2) == 0, "init must accept the parameters");
  float last = rheat_after_1000_calls(&first);
  TEST_ASSERT(first == 0.01875f, "The published radius is 0.3 Rcool after one call");
  TEST_ASSERT(last == first, "The published radius must not move under steady heating");

  TEST_ASSERT(init_with_published(NULL, 1.0, 2) == 0, "init must accept the default");
  last = rheat_after_1000_calls(&first);
  TEST_ASSERT(first == 0.01875f, "The default radius is 0.3 Rcool after one call");
  TEST_ASSERT(last == (float)PUB_RCOOL, "The default radius grows to Rcool under steady heating");

  sage_radio_mode_heating_cleanup();
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test    test_published_heating_long_substep
 * @brief   A substep whose C dt exceeds the hot gas limits the masses, never the heating radius
 *
 * Validates: with heating at 0.25 of the cooling, Rheat = 0.25 Rcool whatever dt;
 *            the black hole, the hot gas, its metals and Heating follow the mass accreted, which
 *            is all of the hot gas in the last row, and the cooled mass is the hot gas left;
 *            after sage_apply_cooling no reservoir is negative, and hot gas, cold gas and black
 *            hole keep their sum to 1e-6
 */
int test_published_heating_long_substep(void) {
  /* C dt = 13.4, 134, 13400 and 134000 against a hot gas of 10; the accretion is 1.34 dt, which at
   * dt = 10 would be more than the hot gas */
  static const struct {
    const char *name;
    double dt;
    double accreted;
  } rows[] = {{"dt 0.001", 0.001, 0.00134},
              {"dt 0.01", 0.01, 0.0134},
              {"dt 1", 1.0, 1.34},
              {"dt 10", 10.0, 10.0}};

  init_memory_system(0);
  TEST_ASSERT(init_with_published("1", 1.0, 2) == 0, "init must accept the parameters");
  for (size_t k = 0; k < sizeof(rows) / sizeof(rows[0]); k++) {
    struct Halo halo;
    struct GalaxyData gal;
    struct ModuleContext ctx;
    setup_published_galaxy(&halo, &gal, &ctx, PUB_BLACK_HOLE, PUB_RCOOL, 0.0, PUB_LAMBDA_QUARTER,
                           rows[k].dt, 1);
    gal.ColdGas = 1.0f;
    gal.MetalsColdGas = 0.02f;
    const double metals0 = gal.MetalsHotGas;
    const double gas0 = (double)gal.HotGas + gal.ColdGas + gal.BlackHoleMass;

    ROW_ASSERT(sage_radio_mode_heating_process(&ctx, &halo, 1) == 0, &rows[k], "process succeeds");
    ROW_ASSERT(gal.Rheat == 0.015625f, &rows[k], "Rheat must not depend on dt");
    ROW_ASSERT(fabs((gal.BlackHoleMass - PUB_BLACK_HOLE) - rows[k].accreted) <=
                   FLT_EPSILON * (PUB_BLACK_HOLE + rows[k].accreted),
               &rows[k], "black hole growth");
    ROW_ASSERT(fabs(gal.CoolingGas - (PUB_HOT_GAS - rows[k].accreted)) <= 1.0e-8 * PUB_HOT_GAS,
               &rows[k], "the cooled mass is the hot gas the accretion leaves");
    /* 0 to the bit where the accretion takes everything, one float step otherwise */
    const double left = 1.0 - rows[k].accreted / PUB_HOT_GAS;
    ROW_ASSERT(fabs(gal.HotGas - left * PUB_HOT_GAS) <= FLT_EPSILON * PUB_HOT_GAS * (left > 0.0),
               &rows[k], "hot gas drawn");
    ROW_ASSERT(fabs(gal.MetalsHotGas - left * metals0) <= FLT_EPSILON * metals0 * (left > 0.0),
               &rows[k], "hot gas metals drawn at its metallicity");
    const double heating =
        PUB_HEATING + 0.5 * PUB_B * rows[k].accreted * PUB_VVIR * PUB_VVIR / rows[k].dt;
    ROW_ASSERT(fabs(gal.Heating - heating) <= 1.0e-8 * heating, &rows[k],
               "Heating follows the mass accreted");

    ROW_ASSERT(sage_apply_cooling_process(&ctx, &halo, 1) == 0, &rows[k], "cooling is applied");
    ROW_ASSERT(gal.HotGas >= 0.0f && gal.MetalsHotGas >= 0.0f && gal.ColdGas >= 0.0f &&
                   gal.MetalsColdGas >= 0.0f && gal.BlackHoleMass >= 0.0f && gal.CoolingGas >= 0.0,
               &rows[k], "no reservoir may be negative");
    const double gas1 = (double)gal.HotGas + gal.ColdGas + gal.BlackHoleMass;
    ROW_ASSERT(fabs(gas1 - gas0) <= 1.0e-6 * gas0, &rows[k], "gas must be conserved");
  }
  sage_radio_mode_heating_cleanup();
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test    test_published_heating_time_and_type_rules
 * @brief   The published heating treats orphans and object time as the default heating does
 *
 * Validates: a Type 2 with Mvir 0 is heated as a central is; a galaxy of the first snapshot
 *            (SnapNum < 0, dT <= 0) is left alone; any other dT <= 0 is an error
 */
int test_published_heating_time_and_type_rules(void) {
  struct Halo halo;
  struct GalaxyData gal, central, before;
  struct ModuleContext ctx;

  init_memory_system(0);
  TEST_ASSERT(init_with_published("1", 1.0, 2) == 0, "init must accept the parameters");

  setup_published_galaxy(&halo, &central, &ctx, PUB_BLACK_HOLE, PUB_RCOOL, 0.0, PUB_LAMBDA_QUARTER,
                         0.01, 10);
  TEST_ASSERT(sage_radio_mode_heating_process(&ctx, &halo, 1) == 0, "A central is processed");
  setup_published_galaxy(&halo, &gal, &ctx, PUB_BLACK_HOLE, PUB_RCOOL, 0.0, PUB_LAMBDA_QUARTER,
                         0.01, 10);
  halo.Type = 2;
  halo.Mvir = 0.0;
  TEST_ASSERT(sage_radio_mode_heating_process(&ctx, &halo, 1) == 0, "An orphan is processed");
  TEST_ASSERT(gal.Rheat > 0.0f && memcmp(&gal, &central, sizeof(gal)) == 0,
              "An orphan must be heated as a central is");

  setup_published_galaxy(&halo, &gal, &ctx, PUB_BLACK_HOLE, PUB_RCOOL, 0.0, PUB_LAMBDA_QUARTER,
                         -1.0, 10);
  halo.SnapNum = -1;
  before = gal;
  TEST_ASSERT(sage_radio_mode_heating_process(&ctx, &halo, 1) == 0,
              "A first-snapshot galaxy is accepted");
  TEST_ASSERT(memcmp(&gal, &before, sizeof(gal)) == 0, "A first-snapshot galaxy is left alone");

  halo.SnapNum = 63;
  TEST_ASSERT(sage_radio_mode_heating_process(&ctx, &halo, 1) == -1,
              "A later galaxy without an interval is an error");

  sage_radio_mode_heating_cleanup();
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test    test_published_heating_parameter_rules
 * @brief   The values PublishedRadioHeating takes, the recipe it needs and the efficiency's range
 *
 * Validates: each refusal names its parameter, and each accepted edge initialises the module
 */
int test_published_heating_parameter_rules(void) {
  static const struct {
    const char *name;
    const char *published; /* NULL leaves the key out */
    double efficiency;
    int recipe;
    const char *refused; /* the parameter the error names; NULL when init must succeed */
  } rows[] = {
      {"absent", NULL, 1.0, 1, NULL},
      {"0", "0", 1.0, 3, NULL},
      {"1", "1", 0.0, 2, NULL},
      {"1, efficiency 2", "1", 2.0, 2, NULL},
      {"1, efficiency 10", "1", 10.0, 2, NULL},
      {"2", "2", 0.08, 2, "PublishedRadioHeating = 2"},
      {"-1", "-1", 0.08, 2, "PublishedRadioHeating = -1"},
      {"1, recipe 0", "1", 0.08, 0, "AGNrecipe = 0"},
      {"1, recipe 1", "1", 0.08, 1, "AGNrecipe = 1"},
      {"1, recipe 3", "1", 0.08, 3, "AGNrecipe = 3"},
      {"absent, efficiency above 1", NULL, 1.001, 2, "RadioModeEfficiency = 1.001"},
      {"0, efficiency above 1", "0", 1.001, 2, "RadioModeEfficiency = 1.001"},
      {"1, efficiency above 10", "1", 10.001, 2, "RadioModeEfficiency = 10.001"},
      {"1, efficiency below 0", "1", -0.001, 2, "RadioModeEfficiency = -0.001"},
  };

  init_memory_system(0);
  for (size_t k = 0; k < sizeof(rows) / sizeof(rows[0]); k++) {
    FILE *capture = tmpfile();
    TEST_ASSERT(capture != NULL, "a temporary file captures the log");
    FILE *old_out = set_log_output(capture);
    const int status = init_with_published(rows[k].published, rows[k].efficiency, rows[k].recipe);
    set_log_output(old_out);
    const char *log = read_captured_log(capture);
    fclose(capture);

    ROW_ASSERT(status == (rows[k].refused != NULL ? -1 : 0), &rows[k], "init's return value");
    ROW_ASSERT(rows[k].refused == NULL || strstr(log, rows[k].refused) != NULL, &rows[k],
               "the error must name the parameter and its value");
  }
  sage_radio_mode_heating_cleanup();
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test    test_published_heating_zero_is_the_default
 * @brief   PublishedRadioHeating 0 leaves the galaxy that leaving the key out does, bit for bit
 */
int test_published_heating_zero_is_the_default(void) {
  struct GalaxyData gal[2];
  static const char *const published[] = {NULL, "0"};

  init_memory_system(0);
  for (int k = 0; k < 2; k++) {
    struct Halo halo;
    struct ModuleContext ctx;
    TEST_ASSERT(init_with_published(published[k], 1.0, 2) == 0, "init must accept the value");
    setup_published_galaxy(&halo, &gal[k], &ctx, PUB_BLACK_HOLE, PUB_RCOOL, 0.0078125,
                           PUB_LAMBDA_QUARTER, 1.0 / 1340.0, 10);
    TEST_ASSERT(sage_radio_mode_heating_process(&ctx, &halo, 1) == 0, "process succeeds");
  }
  TEST_ASSERT(gal[0].Heating > PUB_HEATING && memcmp(&gal[0], &gal[1], sizeof(gal[0])) == 0,
              "0 and an absent key must give one galaxy");

  sage_radio_mode_heating_cleanup();
  check_memory_leaks();
  return TEST_PASS;
}

// ============================================================================
// EDGE CASE TESTS
// ============================================================================

/**
 * @test    test_orphan_galaxy_processed
 * @brief   SAGE parity: orphan galaxies (Type 2) are processed like any other
 *          galaxy — SAGE calls do_AGN_heating from cooling_recipe for every
 *          non-merged galaxy. With AGN on, hot gas, and a black hole present,
 *          the orphan's BH accretes (grows) and its hot gas is consumed.
 *
 * Validates: Type 2 galaxies are processed, not skipped.
 */
int test_orphan_galaxy_processed(void) {
  /* ===== SETUP ===== */
  init_memory_system(0);
  reset_config();

  setup_test_parameters(0.08, 1);
  sage_radio_mode_heating_init();

  struct Halo halo;
  struct GalaxyData gal;

  setup_test_galaxy(&halo, &gal, 100.0, 200.0, 0.2, 10.0, 0.01, 1.0, 0.05, 0.0);

  halo.Type = 2; /* Orphan galaxy */

  struct ModuleContext ctx;
  setup_test_context(&ctx, 0.01);

  const double initial_bh_mass = gal.BlackHoleMass;
  const double initial_hot_gas = gal.HotGas;

  /* ===== EXECUTE ===== */
  int result = sage_radio_mode_heating_process(&ctx, &halo, 1);

  /* ===== VALIDATE ===== */
  TEST_ASSERT(result == 0, "Module should process the Type 2 orphan");
  TEST_ASSERT(gal.BlackHoleMass > initial_bh_mass,
              "Orphan BH should accrete (grow) — orphan is processed");
  TEST_ASSERT(gal.HotGas < initial_hot_gas, "Orphan hot gas should be consumed by BH accretion");
  TEST_ASSERT(gal.BlackHoleMass >= 0.0 && gal.HotGas >= 0.0, "Orphan reservoirs remain physical");

  /* ===== CLEANUP ===== */
  sage_radio_mode_heating_cleanup();
  check_memory_leaks();

  return TEST_PASS;
}

// ============================================================================
// MODULE INFRASTRUCTURE TESTS
// ============================================================================

/**
 * @test    test_module_initialization
 * @brief   Test module initialization and cleanup lifecycle
 *
 * Expected: Module init and cleanup succeed without errors
 * Validates: Module lifecycle management
 */
int test_module_initialization(void) {
  /* ===== SETUP ===== */
  reset_config();
  init_memory_system(0);
  ensure_modules_registered();

  MimicConfig.Omega = 0.25;
  MimicConfig.OmegaLambda = 0.75;
  MimicConfig.Hubble_h = 0.73;

  test_phase_add("galaxy_physics", "sage_radio_mode_heating", PROCESSING_MODE_BY_GALAXY);
  MimicConfig.SubSteps = 1;

  /* Set required parameters */
  int idx = 0;
  snprintf(MimicConfig.ModelParams[idx].param_name, MAX_STRING_LEN, "RadioModeEfficiency");
  snprintf(MimicConfig.ModelParams[idx++].value, MAX_STRING_LEN, "0.08");
  snprintf(MimicConfig.ModelParams[idx].param_name, MAX_STRING_LEN, "AGNrecipe");
  snprintf(MimicConfig.ModelParams[idx++].value, MAX_STRING_LEN, "1");
  MimicConfig.NumModelParams = idx;

  /* ===== EXECUTE ===== */
  int result = module_system_init();

  /* ===== VALIDATE ===== */
  TEST_ASSERT(result == 0, "Module system initialization should succeed");

  /* ===== CLEANUP ===== */
  module_system_cleanup();
  check_memory_leaks();

  return TEST_PASS;
}

/**
 * @brief   Main test runner
 *
 * Executes all sage_radio_mode_heating unit tests and reports results.
 */
int main(void) {
  printf("%s", BLUE);
  printf("============================================================\n");
  printf("Test Suite: sage_radio_mode_heating Unit Tests\n");
  printf("============================================================\n");
  printf("%s", NC);

  /* Initialize error handling for tests */
  initialize_error_handling(LOG_LEVEL_WARNING, NULL);

  /* Run physics calculation tests */
  TEST_RUN(test_cold_cloud_agn_rate_below_threshold);
  TEST_RUN(test_eddington_limit);
  TEST_RUN(test_radio_accretion_rows);

  /* Run the published heating's tests */
  TEST_RUN(test_published_heating_rows);
  TEST_RUN(test_published_heating_needs_all_four_quantities);
  TEST_RUN(test_steady_heating_radius);
  TEST_RUN(test_published_heating_long_substep);
  TEST_RUN(test_published_heating_time_and_type_rules);
  TEST_RUN(test_published_heating_parameter_rules);
  TEST_RUN(test_published_heating_zero_is_the_default);

  /* Run edge case tests */
  TEST_RUN(test_orphan_galaxy_processed);

  /* Run infrastructure tests */
  TEST_RUN(test_module_initialization);

  /* Print summary and return result */
  TEST_SUMMARY();
  return TEST_RESULT();
}
