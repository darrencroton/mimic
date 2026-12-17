/**
 * @file    test_unit_sage26_regime_aware_cooling.c
 * @brief   Tests of sage26_regime_aware_cooling, SAGE26's regime-aware cooling transaction
 *
 * Every expectation is derived independently of the transaction and the shared helpers it calls:
 * a literal chosen so the result is exact, or SAGE26's expression written inline with its operand
 * order.
 *
 * Test cases:
 *   - test_cgm_recipe_off_writes_nothing: CGMrecipeOn 0 leaves the halo and galaxy untouched
 *   - test_mdot_reset_and_rate_overwrite: the raw mdot rates reset and CoolingRate overwritten on
 *     a call that cools nothing
 *   - test_stream_rates_stored_raw: the streams' float stores reach mdot_cool_raw and
 *     mdot_stream_raw, with the stream fraction cut off (Mvir above the shock mass) and with the
 *     logistic fraction of a halo below it
 *   - test_stream_rates_stored_applied: after the reservoir cap and the AGN suppression the raw
 *     rates are the float stores scaled to the applied mass
 *   - test_residual_cgm_cooling_has_no_agn: in a hot-regime halo the hot AGN raises Rheat past
 *     Rvir and the residual CGM gas still cools unsuppressed, with no AGN call
 *   - test_cgm_applied_before_hot: CGM then hot application, each capped
 *   - test_hot_apply_fresh_cap: the hot application is capped to the post-AGN HotGas
 *   - test_cgm_regime_cooling_ignores_black_hole: a CGM-regime galaxy cools as if it had no black
 *     hole, and its black hole, Rheat, Heating and radio-mode accretion are left
 *   - test_emptying_transfer_moves_all_metals: a transfer that empties its reservoir moves all of
 *     its metals, metals above the gas included
 *   - test_diagnostics_reset_survival_restoration: every diagnostic path, RcoolToRvir -1 on every
 *     call that forms no cooling radius, and the stale tcool and tff of an orphan with CGM gas
 *   - test_initial_boundary_matches_classic: no positive interval: what the classic trio writes
 *   - test_refusal_with_positive_interval: a snapshot being evolved to outside ZZ is refused
 *
 * The module's parameter refusals and its CGMrecipeOn 1 placement guard are asserted, with
 * diagnostics, by test_unit_sage26_parameter_refusals.c and test_unit_sage_dependency_contracts.c.
 */

#include "../../../../tests/framework/test_framework.h"
#include "../../../../tests/framework/test_phase_config.h"
#include "core/module_interface.h"
#include "core/module_registry.h"
#include "include/globals.h"
#include "include/proto.h"
#include "include/types.h"
#include "util/error.h"
#include "util/memory.h"

#include <math.h>
#include <stdio.h>
#include <string.h>

#include "modules/_tests/sage_test_fixtures.h"
#include "modules/sage26_calculate_cooling_budget/cooling_tables.h"
#include "modules/sage26_regime_aware_cooling/sage26_regime_aware_cooling.h"
#include "shared/sage_constants.h"

extern int sage26_calculate_cooling_budget_init(void);
extern int sage26_calculate_cooling_budget_process(struct ModuleContext *ctx, struct Halo *halos,
                                                   int ngal);
extern int sage26_calculate_cooling_budget_cleanup(void);
extern int sage26_radio_mode_heating_init(void);
extern int sage26_radio_mode_heating_process(struct ModuleContext *ctx, struct Halo *halos,
                                             int ngal);
extern int sage26_apply_cooling_process(struct ModuleContext *ctx, struct Halo *halos, int ngal);
extern int sage26_regime_aware_cooling_init(void);
extern int sage26_regime_aware_cooling_process(struct ModuleContext *ctx, struct Halo *halos,
                                               int ngal);
extern int sage26_regime_aware_cooling_cleanup(void);

/* The run units (mini-Millennium) every test sets */
#define T_G 43.007077856420629
#define T_HUBBLE 0.73
#define T_UNIT_TIME 3.08568e19
#define T_UNIT_DENSITY 6.7698980144406312e-31
#define T_UNIT_ENERGY 1.989e53

static const struct Sage26RegimeAwareCoolingConfig AGN_OFF = {1, 6.0e11, {0, 0.08}};
static const struct Sage26RegimeAwareCoolingConfig AGN_BONDI = {1, 6.0e11, {2, 0.08}};

// ============================================================================
// FIXTURES
// ============================================================================

/** @brief The snapshot being evolved to, whose redshift (0) the streams read */
#define TEST_SNAPSHOT 41

/**
 * @brief The run's units, Millennium cosmology and a redshift table with only ZZ[41] = 0
 *
 * The galaxies' stored SnapNum is 40, whose entry is NaN, so a read of the stored snapshot
 * surfaces as NaN.
 */
static void set_run_units(void) {
  MimicConfig.G = T_G;
  MimicConfig.Hubble_h = T_HUBBLE;
  MimicConfig.UnitTime_in_s = T_UNIT_TIME;
  MimicConfig.UnitDensity_in_cgs = T_UNIT_DENSITY;
  MimicConfig.UnitEnergy_in_cgs = T_UNIT_ENERGY;
  MimicConfig.Omega = 0.25;
  MimicConfig.Snaplistlen = 64;
  for (int k = 0; k < ABSOLUTEMAXSNAPS; k++) {
    MimicConfig.ZZ[k] = NAN; /* a read of another snapshot surfaces as NaN */
  }
  MimicConfig.ZZ[TEST_SNAPSHOT] = 0.0;
}

/** @brief Load the cooling tables once (the budget's init with CGMrecipeOn 0), then the units */
static int load_tables(void) {
  reset_config();
  add_test_cgm_recipe_parameter(); /* CGMrecipeOn: 0, required */
  const int status = sage26_calculate_cooling_budget_init();
  set_run_units();
  return status;
}

/**
 * @brief A central with both reservoirs: Mvir 100 above the shock mass 43.8 and z = 0, so the
 *        streams' cutoff sets f_stream = 0 exactly; every written field holds a sentinel no path
 *        writes
 */
static void setup_galaxy(struct Halo *halo, struct GalaxyData *gal, const int regime) {
  memset(halo, 0, sizeof(*halo));
  memset(gal, 0, sizeof(*gal));
  halo->galaxy = gal;
  halo->Type = 0;
  halo->SnapNum = 40; /* the stored snapshot: ZZ[40] is NaN */
  halo->dT = 0.01;
  halo->Mvir = 100.0;
  halo->Rvir = 0.2;
  halo->Vvir = 150.0;
  gal->Regime = regime;
  gal->HotGas = 10.0f;
  gal->MetalsHotGas = 0.2f;
  gal->CGMgas = 5.0f;
  gal->MetalsCGMgas = 0.05f;
  gal->ColdGas = 1.0f;
  gal->MetalsColdGas = 0.01f;
  gal->BlackHoleMass = 0.0f;
  gal->Rheat = 0.0f;
  gal->Cooling = 2.0;
  gal->Heating = 3.0;
  gal->tcool = -11.0f;
  gal->tff = -22.0f;
  gal->RcoolToRvir = -33.0f;
  gal->CoolingRate = -44.0f;
  gal->mdot_cool_raw = -77.0f;
  gal->mdot_stream_raw = -88.0f;
}

/** @brief A float the compiler cannot constant-fold: an inline expected expression is then
 *         evaluated at run time, as the module's own expression is */
static float opaque(const float value) {
  volatile float v = value;
  return v;
}

/** @brief SAGE26's float CoolingRate of a mass in Msun/Gyr (cooling_rate_msun_per_gyr), inline */
static float expected_rate(const double mass, const double dt) {
  return (dt > 0.0) ? (float)((mass / dt) * 1.0e10 * 3.155e16 / T_UNIT_TIME) : 0.0f;
}

/** @brief The hot recipe's tcool diagnostic in Gyr/h, inline */
static float expected_hot_tcool(const float rvir, const float vvir) {
  const double tcool = rvir / vvir; /* a float division stored in a double */
  return (float)(tcool * T_UNIT_TIME / 3.155e16);
}

/** @brief The hot recipe's uncapped rcool, inline */
static double expected_hot_rcool(const float hot, const float zhot, const float rvir,
                                 const float vvir) {
  const double tcool = rvir / vvir;
  const double temp = 35.9 * vvir * vvir;
  const double log_z = log10(zhot / hot);
  const double lambda = get_metaldependent_cooling_rate(log10(temp), log_z);
  double x = PROTONMASS * BOLTZMANN * temp / lambda;
  x /= (T_UNIT_DENSITY * T_UNIT_TIME);
  const double rho_rcool = x / tcool * (1.5 * 0.59) / T_HUBBLE;
  const double rho0 = hot / (4 * M_PI * rvir);
  return sqrt(rho0 / rho_rcool);
}

/**
 * @brief SAGE26's stream fraction for a float Mvir at z = 0, inline
 *
 * The Millennium clustering mass at z = 0 is the table's first entry, log10 M_* = 12.8964 (Msun),
 * in 1e10 Msun/h; the shock mass is MShockMsun 6.0e11; f = 1 / (1 + 10^(log10(ratio) / 0.15)) with
 * ratio = (3 M_* / Mvir)^(2/3) (Mvir / M_shock)^(4/3), switched off for a halo above the shock mass
 * once 3 M_* reaches it.
 */
static double expected_f_stream(const float mvir) {
  const double mshock = 6.0e11 * T_HUBBLE / 1.0e10;
  const double fmstar = 3.0 * (pow(10.0, 12.8964) * T_HUBBLE / 1.0e10);
  const double mass_ratio = mvir / mshock;
  if (fmstar >= mshock && mass_ratio > 1.0) {
    return 0.0;
  }
  const double ratio = pow(fmstar / mvir, 2.0 / 3.0) * pow(mass_ratio, 4.0 / 3.0);
  return 1.0 / (1.0 + pow(10.0, log10(ratio) / 0.15));
}

/** @brief The CGM recipe's tcool and tff diagnostics and its post-cap mass over dt, inline */
static void expected_cgm_chain(const float cgm, const float zcgm, const float mvir,
                               const float rvir, const float vvir, const double dt,
                               float *tcool_out, float *tff_out, double *mass_out) {
  const double temp = 35.9 * vvir * vvir;
  const double lambda = get_metaldependent_cooling_rate(log10(temp), log10(zcgm / cgm));
  double x = PROTONMASS * BOLTZMANN * temp / lambda;
  x /= (T_UNIT_DENSITY * T_UNIT_TIME);
  const double alpha = 1.4, r0 = 0.1 * rvir, ratio = 10.0;
  const double I_M = (pow(ratio, 3.0 - alpha) - 1.0) / (3.0 - alpha);
  const double I_cool = (pow(ratio, 3.0 - 2.0 * alpha) - 1.0) / (3.0 - 2.0 * alpha);
  const double rho0 = cgm / (4.0 * M_PI * r0 * r0 * r0 * I_M);
  const double rho_eff = rho0 * (I_cool / I_M);
  const double tcool = (x / rho_eff) * (1.5 * 0.59) / T_HUBBLE;
  const double g_accel = T_G * mvir / (rvir * rvir);
  const double tff = sqrt(2.0 * rvir / g_accel);
  *tcool_out = (float)(tcool * T_UNIT_TIME / 3.155e16);
  *tff_out = (float)(tff * T_UNIT_TIME / 3.155e16);
  double mass = (cgm / (tcool + tff)) * dt;
  if (mass > cgm)
    mass = cgm;
  *mass_out = mass;
}

/** @brief The CGM recipe's tcool and tff diagnostics, inline */
static void expected_cgm_diagnostics(const float cgm, const float zcgm, const float mvir,
                                     const float rvir, const float vvir, float *tcool_out,
                                     float *tff_out) {
  double mass;
  expected_cgm_chain(cgm, zcgm, mvir, rvir, vvir, 1.0, tcool_out, tff_out, &mass);
}

/** @brief The transaction's model parameters (all four keys it reads) */
static void set_transaction_parameters(const char *cgm_recipe_on, const char *mshock) {
  sage26_test_append_model_parameter("CGMrecipeOn", cgm_recipe_on);
  sage26_test_append_model_parameter("MShockMsun", mshock);
  sage26_test_append_model_parameter("AGNrecipe", "0");
  sage26_test_append_model_parameter("RadioModeEfficiency", "0.08");
}

/** @brief The run files' cooling phase: the classic trio, then the transaction */
static void add_run_file_cooling_phase(void) {
  test_phase_add("galaxy_physics", "sage26_calculate_cooling_budget", PROCESSING_MODE_BY_GALAXY);
  test_phase_add("galaxy_physics", "sage26_radio_mode_heating", PROCESSING_MODE_BY_GALAXY);
  test_phase_add("galaxy_physics", "sage26_apply_cooling", PROCESSING_MODE_BY_GALAXY);
  test_phase_add("galaxy_physics", "sage26_regime_aware_cooling", PROCESSING_MODE_BY_GALAXY);
}

/** @brief A module context for one galaxy with ten substeps */
static void setup_ctx(struct ModuleContext *ctx, struct Halo *halo) {
  memset(ctx, 0, sizeof(*ctx));
  ctx->params = &MimicConfig;
  ctx->num_substeps = 10;
  ctx->snapshot_number = TEST_SNAPSHOT;
  ctx->central_galaxy = halo;
}

// ============================================================================
// THE TRANSACTION
// ============================================================================

/**
 * @test    test_cgm_recipe_off_writes_nothing
 * @brief   With CGMrecipeOn 0 SAGE26 calls cooling_recipe_hot: the module is inert
 *
 * Expected: process() returns 0 and every byte of the halo and the galaxy is unchanged, for both
 * regimes and both reservoirs present.
 */
int test_cgm_recipe_off_writes_nothing(void) {
  TEST_ASSERT(load_tables() == 0, "cooling tables load");
  set_transaction_parameters("0", "6.0e11");
  TEST_ASSERT(sage26_regime_aware_cooling_init() == 0, "init succeeds with CGMrecipeOn 0");
  for (int regime = -1; regime <= 1; regime++) {
    struct Halo halo, before_halo;
    struct GalaxyData gal, before_gal;
    struct ModuleContext ctx;
    setup_galaxy(&halo, &gal, regime);
    setup_ctx(&ctx, &halo);
    memcpy(&before_halo, &halo, sizeof(halo)); /* padding included, for memcmp */
    memcpy(&before_gal, &gal, sizeof(gal));
    TEST_ASSERT(sage26_regime_aware_cooling_process(&ctx, &halo, 1) == 0, "process succeeds");
    TEST_ASSERT(memcmp(&gal, &before_gal, sizeof(gal)) == 0, "no galaxy byte changes");
    TEST_ASSERT(memcmp(&halo, &before_halo, sizeof(halo)) == 0, "no halo byte changes");
  }
  sage26_regime_aware_cooling_cleanup();
  sage26_calculate_cooling_budget_cleanup();
  return TEST_PASS;
}

/**
 * @test    test_mdot_reset_and_rate_overwrite
 * @brief   A Regime 0 galaxy without CGM gas: the mdot reset, the diagnostic reset and the final
 *          CoolingRate of zero total
 *
 * Expected: mdot_cool_raw and mdot_stream_raw 0; tcool 0, tff -1, RcoolToRvir -1; CoolingRate
 * overwritten from -44 to 0; no mass moves and Cooling and Heating are untouched.
 */
int test_mdot_reset_and_rate_overwrite(void) {
  TEST_ASSERT(load_tables() == 0, "cooling tables load");
  struct Halo halo;
  struct GalaxyData gal;
  setup_galaxy(&halo, &gal, 0);
  gal.CGMgas = 0.0f;
  gal.MetalsCGMgas = 0.0f;
  TEST_ASSERT(sage26_regime_aware_cooling_run(&halo, &MimicConfig, TEST_SNAPSHOT, &AGN_OFF, 1.0e-3,
                                              NULL) == 0,
              "the transaction succeeds");
  TEST_ASSERT(gal.mdot_cool_raw == 0.0f && gal.mdot_stream_raw == 0.0f, "the raw rates reset");
  TEST_ASSERT(gal.tcool == 0.0f && gal.tff == -1.0f && gal.RcoolToRvir == -1.0f,
              "reset_cgm_diagnostics writes exactly 0, -1, -1");
  TEST_ASSERT(gal.CoolingRate == 0.0f, "CoolingRate is overwritten with the zero total");
  TEST_ASSERT(gal.ColdGas == 1.0f && gal.HotGas == 10.0f && gal.Cooling == 2.0 &&
                  gal.Heating == 3.0,
              "no mass or energy moves");
  sage26_calculate_cooling_budget_cleanup();
  return TEST_PASS;
}

/**
 * @test    test_stream_rates_stored_raw
 * @brief   The hot recipe's float stores reach the raw state, with and without the stream cutoff
 *
 * Expected, at z = 0 (the snapshot being evolved to, 41) and M_shock = 6e11 * 0.73 / 1e10 = 43.8:
 * for Mvir 100, above M_shock with 3 M_* >> M_shock, f_stream is exactly 0, so mdot_stream_raw is 0
 * and mdot_cool_raw is SAGE26's float hot_halo_cooling / dt; for Mvir 1, below M_shock, f_stream is
 * the logistic 0.6158 (checked against a hand calculation) and both rates are the float stores of
 * the stream and hot-halo cooling, with rcool and f_stream written inline.
 */
int test_stream_rates_stored_raw(void) {
  static const struct {
    float mvir;
    double f_stream_hand; /* the hand-calculated fraction; the cutoff row is exactly 0 */
  } rows[] = {
      {100.0f, 0.0},
      {1.0f, 0.6158},
  };
  for (size_t r = 0; r < sizeof(rows) / sizeof(rows[0]); r++) {
    char row[128];
    snprintf(row, sizeof(row), "row %zu (Mvir %g)", r, (double)rows[r].mvir);
    TEST_ASSERT(load_tables() == 0, "cooling tables load");
    struct Halo halo;
    struct GalaxyData gal;
    setup_galaxy(&halo, &gal, 1);
    halo.Mvir = rows[r].mvir;
    gal.CGMgas = 0.0f;
    gal.MetalsCGMgas = 0.0f;
    const double dt = 1.0e-5;
    TEST_ASSERT(sage26_regime_aware_cooling_run(&halo, &MimicConfig, TEST_SNAPSHOT, &AGN_OFF, dt,
                                                NULL) == 0,
                "the transaction succeeds");

    const float hot = 10.0f, zhot = 0.2f, rvir = 0.2f, vvir = 150.0f;
    const double tcool = rvir / vvir;
    const double rcool = expected_hot_rcool(hot, zhot, rvir, vvir);
    const double f_stream = expected_f_stream(rows[r].mvir);
    TEST_ASSERT(r == 0 ? f_stream == 0.0 : fabs(f_stream - rows[r].f_stream_hand) < 1.0e-4,
                row); /* the inline f_stream must match the hand value */
    const double cold_stream_cooling = f_stream * hot / tcool * dt;
    const double hot_halo_cooling = (1.0 - f_stream) * (hot / rvir) * (rcool / (2.0 * tcool)) * dt;
    TEST_ASSERT(gal.mdot_cool_raw == (float)(hot_halo_cooling / dt), row);
    TEST_ASSERT(gal.mdot_stream_raw == (float)(cold_stream_cooling / dt), row);
    TEST_ASSERT((gal.mdot_stream_raw == 0.0f) == (r == 0), row); /* zero exactly when cut off */
    sage26_calculate_cooling_budget_cleanup();
  }
  return TEST_PASS;
}

/**
 * @test    test_stream_rates_stored_applied
 * @brief   Capped, AGN-suppressed cold streams store the applied rates in the raw state
 *
 * The logistic row of test_stream_rates_stored_raw (Mvir 1) with a substep twice the one that would
 * empty HotGas 10, so the reservoir cap binds, Rheat half the hot rcool, so the AGN suppression
 * keeps half the capped mass, and a black hole of 1e-6 (Bondi accretion, AGNrecipe 2). SAGE26
 * v1.1.2 multiplies each float rate by coolingGas / uncapped_cooling in double and stores the
 * float.
 *
 * Expected: the hot recipe returns (1 - Rheat / rcool) * HotGas; mdot_cool_raw =
 * float(float(hot_halo / dt) * applied) and mdot_stream_raw = float(float(cold / dt) * applied),
 * with applied = that mass / (cold + hot_halo) and the components, rcool and f_stream written
 * inline; both below their pre-cap floats.
 */
int test_stream_rates_stored_applied(void) {
  TEST_ASSERT(load_tables() == 0, "cooling tables load");
  struct Halo halo;
  struct GalaxyData gal;
  const float hot = 10.0f, zhot = 0.2f, rvir = 0.2f, vvir = 150.0f, mvir = 1.0f;
  const double tcool = rvir / vvir;
  const double rcool = expected_hot_rcool(hot, zhot, rvir, vvir);
  const double f_stream = expected_f_stream(mvir);
  const double cold_rate = f_stream * hot / tcool;
  const double hot_halo_rate = (1.0 - f_stream) * (hot / rvir) * (rcool / (2.0 * tcool));
  const double dt = 2.0 * hot / (cold_rate + hot_halo_rate);

  setup_galaxy(&halo, &gal, 1);
  halo.Mvir = mvir;
  gal.CGMgas = 0.0f;
  gal.MetalsCGMgas = 0.0f;
  gal.BlackHoleMass = 1.0e-6f;
  gal.Rheat = (float)(0.5 * rcool);
  struct Sage26RegimeAwareCoolingTrace t;
  TEST_ASSERT(
      sage26_regime_aware_cooling_run(&halo, &MimicConfig, TEST_SNAPSHOT, &AGN_BONDI, dt, &t) == 0,
      "the transaction succeeds");
  TEST_ASSERT(t.hot.branch == MIMIC_SAGE_HOT_BRANCH_STREAMS &&
                  t.hot.cap == MIMIC_SAGE_CAP_RESERVOIR && t.hot_agn.suppressed == 1,
              "precondition: the streams, the reservoir cap and the AGN suppression");

  const double cold_stream_cooling = f_stream * hot / tcool * dt;
  const double hot_halo_cooling = (1.0 - f_stream) * (hot / rvir) * (rcool / (2.0 * tcool)) * dt;
  const double uncapped = cold_stream_cooling + hot_halo_cooling;
  const double applied_mass = (1.0 - (float)(0.5 * rcool) / rcool) * (double)hot;
  TEST_ASSERT(uncapped > hot && t.hot_returned == applied_mass,
              "the hot recipe returns the capped, suppressed mass");
  const double applied = applied_mass / uncapped;
  const float precap_cool = (float)(hot_halo_cooling / dt);
  const float precap_stream = (float)(cold_stream_cooling / dt);
  TEST_ASSERT(gal.mdot_cool_raw == (float)(precap_cool * applied),
              "mdot_cool_raw is the applied quasi-static rate");
  TEST_ASSERT(gal.mdot_stream_raw == (float)(precap_stream * applied),
              "mdot_stream_raw is the applied cold-stream rate");
  TEST_ASSERT(gal.mdot_cool_raw < precap_cool && gal.mdot_stream_raw < precap_stream &&
                  gal.mdot_stream_raw > 0.0f,
              "both are below the pre-cap rates");
  sage26_calculate_cooling_budget_cleanup();
  return TEST_PASS;
}

/**
 * @test    test_residual_cgm_cooling_has_no_agn
 * @brief   The residual CGM gas of a hot-regime halo cools with no AGN call
 *
 * A hot-regime central with dense hot gas and a black hole of 1: the hot recipe's rcool exceeds
 * Rvir, the hot AGN's heating is capped to the cooling mass, so its ratchet sets Rheat = rcool,
 * above Rvir, as no cap applies. The residual CGM gas then cools in bulk with no AGN: no
 * suppression by that Rheat (which, measured against an rcool of Rvir, would zero it), and no
 * accretion from the CGM pair.
 *
 * Expected: RcoolToRvir > 1 (the precondition); Rheat the float of the hot rcool written inline,
 * above Rvir; the CGM mass applied and drawn from CGMgas equal to the Carr et al. mass written
 * inline; the black hole grown by exactly the hot AGN's booked radio-mode accretion.
 */
int test_residual_cgm_cooling_has_no_agn(void) {
  TEST_ASSERT(load_tables() == 0, "cooling tables load");
  struct Halo halo;
  struct GalaxyData gal;
  setup_galaxy(&halo, &gal, 1);
  gal.HotGas = 50.0f;
  gal.MetalsHotGas = 0.5f;
  gal.CGMgas = 1.0f;
  gal.MetalsCGMgas = 0.01f;
  gal.BlackHoleMass = 1.0f;
  gal.Rheat = 0.0f;
  const double dt = 1.0e-3;
  struct Sage26RegimeAwareCoolingTrace t;

  TEST_ASSERT(
      sage26_regime_aware_cooling_run(&halo, &MimicConfig, TEST_SNAPSHOT, &AGN_BONDI, dt, &t) == 0,
      "the transaction succeeds");
  const double hot_rcool = expected_hot_rcool(50.0f, 0.5f, 0.2f, 150.0f);
  TEST_ASSERT(gal.RcoolToRvir > 1.0f && hot_rcool > 0.2f, "precondition: the hot rcool > Rvir");
  TEST_ASSERT(gal.Rheat == (float)hot_rcool && gal.Rheat > 0.2f,
              "the hot AGN ratchets Rheat to rcool, above Rvir");

  float tcool, tff;
  double cgm_mass;
  expected_cgm_chain(1.0f, 0.01f, 100.0f, 0.2f, 150.0f, dt, &tcool, &tff, &cgm_mass);
  TEST_ASSERT(cgm_mass > 0.0 && cgm_mass < 1.0, "precondition: a positive, uncapped CGM mass");
  TEST_ASSERT(t.cgm_returned == cgm_mass && t.cgm_applied == cgm_mass,
              "the residual CGM mass is unsuppressed");
  float cgm_left = opaque(1.0f);
  cgm_left -= cgm_mass;
  TEST_ASSERT(gal.CGMgas == cgm_left, "CGMgas loses only the cooled mass: no CGM accretion");
  float bh = opaque(1.0f);
  bh += t.hot_agn.accreted;
  TEST_ASSERT(t.hot_agn.accreted > 0.0 && gal.BlackHoleMass == bh &&
                  gal.RadioModeBHaccretionMass == (float)t.hot_agn.accreted,
              "the black hole grows by the hot AGN's accretion alone");
  sage26_calculate_cooling_budget_cleanup();
  return TEST_PASS;
}

/**
 * @test    test_cgm_applied_before_hot
 * @brief   CGM is applied before hot, each capped to its reservoir
 *
 * With AGN off and a long dt, each recipe caps its mass to its whole reservoir, so the applied
 * masses are the literals CGMgas = 2^-24 and HotGas = 2^-23. With
 * ColdGas 1, adding the CGM mass first rounds 1 + 2^-24 to 1 (a tie to even), then
 * 1 + 2^-23; the other order gives 1 + 2^-23 then the tie 1 + 2^-23 + 2^-24, rounded to
 * 1 + 2^-22.
 *
 * Expected: ColdGas = (1 + 2^-24) + 2^-23 in float, both reservoirs 0, CoolingRate the total.
 */
int test_cgm_applied_before_hot(void) {
  TEST_ASSERT(load_tables() == 0, "cooling tables load");
  struct Halo halo;
  struct GalaxyData gal;
  setup_galaxy(&halo, &gal, 1);
  const float cgm = 0x1p-24f, hot = 0x1p-23f;
  gal.CGMgas = cgm;
  gal.MetalsCGMgas = 0.0f;
  gal.HotGas = hot;
  gal.MetalsHotGas = 0.0f;
  gal.ColdGas = 1.0f;
  gal.MetalsColdGas = 0.0f;
  const double dt = 1.0e12;
  struct Sage26RegimeAwareCoolingTrace t;
  TEST_ASSERT(
      sage26_regime_aware_cooling_run(&halo, &MimicConfig, TEST_SNAPSHOT, &AGN_OFF, dt, &t) == 0,
      "the transaction succeeds");
  TEST_ASSERT(t.hot.cap == MIMIC_SAGE_CAP_RESERVOIR && t.cgm.cap == MIMIC_SAGE_CAP_RESERVOIR,
              "precondition: each recipe caps its mass to its reservoir");

  float cold = opaque(1.0f); /* CGM mass first, then hot */
  cold += (double)cgm;
  cold += (double)hot;
  float other_order = opaque(1.0f);
  other_order += (double)hot;
  other_order += (double)cgm;
  TEST_ASSERT(cold != other_order, "precondition: the two orders round differently");
  TEST_ASSERT(gal.ColdGas == cold, "the CGM mass is added before the hot mass");
  TEST_ASSERT(gal.CGMgas == 0.0f && gal.HotGas == 0.0f, "both reservoirs are consumed");
  TEST_ASSERT(gal.CoolingRate == expected_rate((double)cgm + (double)hot, dt),
              "CoolingRate of the total");
  sage26_calculate_cooling_budget_cleanup();
  return TEST_PASS;
}

/**
 * @test    test_hot_apply_fresh_cap
 * @brief   The hot application caps to the HotGas the hot AGN left
 *
 * With a long dt the hot recipe caps its mass to HotGas and the hot AGN (Bondi, Rheat 0, so no
 * suppression) then accretes from HotGas without re-capping the returned mass: the returned mass
 * exceeds the post-AGN HotGas.
 *
 * Expected: HotGas exactly 0 after the application (capped to the post-AGN reservoir, not the
 * pre-AGN one, which would leave it negative), the black hole grown.
 */
int test_hot_apply_fresh_cap(void) {
  TEST_ASSERT(load_tables() == 0, "cooling tables load");
  struct Halo halo;
  struct GalaxyData gal;
  setup_galaxy(&halo, &gal, 1);
  gal.CGMgas = 0.0f;
  gal.MetalsCGMgas = 0.0f;
  gal.BlackHoleMass = 0.1f;
  struct Sage26RegimeAwareCoolingTrace t;
  TEST_ASSERT(
      sage26_regime_aware_cooling_run(&halo, &MimicConfig, TEST_SNAPSHOT, &AGN_BONDI, 1.0, &t) == 0,
      "the transaction succeeds");
  TEST_ASSERT(t.hot.cap == MIMIC_SAGE_CAP_RESERVOIR && t.hot_agn.accreted > 0.0,
              "precondition: the recipe capped to HotGas and the AGN accreted from it");
  TEST_ASSERT(gal.HotGas == 0.0f, "the application emptied the post-AGN HotGas exactly");
  TEST_ASSERT(gal.BlackHoleMass > 0.1f, "the black hole grew");
  sage26_calculate_cooling_budget_cleanup();
  return TEST_PASS;
}

/**
 * @test    test_cgm_regime_cooling_ignores_black_hole
 * @brief   A CGM-regime galaxy cools as if it had no black hole
 *
 * A Regime 0 central with CGMgas 5 and metals 0.3, no hot gas, a black hole of 0.1 that Bondi
 * accretion (AGNrecipe 2) would grow, and Rheat 0.05, which, measured against an rcool of Rvir
 * 0.2, would suppress the cooling to three quarters. The CGM recipe has no AGN call.
 *
 * Expected: the CGM pair moves to the cold pair by the Carr et al. mass written inline, at the
 * CGM metallicity, with Cooling and CoolingRate of that mass; BlackHoleMass, Rheat, Heating and
 * the radio-mode accretion outputs keep their values; and the galaxy ends byte for byte as the
 * same galaxy does with AGNrecipe 0, and as it does without a black hole (apart from that mass).
 */
int test_cgm_regime_cooling_ignores_black_hole(void) {
  TEST_ASSERT(load_tables() == 0, "cooling tables load");
  struct Halo halo;
  struct GalaxyData gal;
  const double dt = 1.0e-3;
  setup_galaxy(&halo, &gal, 0);
  gal.HotGas = 0.0f;
  gal.MetalsHotGas = 0.0f;
  gal.CGMgas = 5.0f;
  gal.MetalsCGMgas = 0.3f;
  gal.BlackHoleMass = 0.1f;
  gal.Rheat = 0.05f;
  struct GalaxyData start; /* copied with memcpy, padding included, for the byte comparisons */
  memcpy(&start, &gal, sizeof(start));
  TEST_ASSERT(sage26_regime_aware_cooling_run(&halo, &MimicConfig, TEST_SNAPSHOT, &AGN_BONDI, dt,
                                              NULL) == 0,
              "the transaction succeeds");

  float tcool, tff;
  double m;
  expected_cgm_chain(5.0f, 0.3f, 100.0f, 0.2f, 150.0f, dt, &tcool, &tff, &m);
  TEST_ASSERT(m > 0.0 && m < 5.0, "precondition: a positive, uncapped CGM mass");
  const double z = (double)opaque(0.3f) / opaque(5.0f);
  float cgm = opaque(5.0f), zcgm = opaque(0.3f), cold = opaque(1.0f), zcold = opaque(0.01f);
  cold += m;
  zcold += z * m;
  cgm -= m;
  zcgm -= z * m;
  TEST_ASSERT(gal.ColdGas == cold && gal.MetalsColdGas == zcold, "the cold pair gains the mass");
  TEST_ASSERT(gal.CGMgas == cgm && gal.MetalsCGMgas == zcgm, "the CGM pair loses only that mass");
  const float vvir = opaque(150.0f);
  TEST_ASSERT(gal.Cooling == 2.0 + 0.5 * m * vvir * vvir && gal.CoolingRate == expected_rate(m, dt),
              "Cooling and CoolingRate of the unsuppressed mass");
  TEST_ASSERT(gal.BlackHoleMass == 0.1f && gal.Rheat == 0.05f && gal.Heating == 3.0,
              "the black hole, Rheat and Heating are untouched");
  TEST_ASSERT(gal.RadioModeBHaccretionMass == 0.0f && gal.RadioModeBHaccretionMassUncapped == 0.0f,
              "no radio-mode accretion is booked");

  struct GalaxyData off;
  memcpy(&off, &start, sizeof(off));
  halo.galaxy = &off;
  TEST_ASSERT(
      sage26_regime_aware_cooling_run(&halo, &MimicConfig, TEST_SNAPSHOT, &AGN_OFF, dt, NULL) == 0,
      "the transaction succeeds with AGNrecipe 0");
  TEST_ASSERT(memcmp(&off, &gal, sizeof(gal)) == 0, "the same galaxy as with AGNrecipe 0");
  struct GalaxyData no_bh;
  memcpy(&no_bh, &start, sizeof(no_bh));
  no_bh.BlackHoleMass = 0.0f;
  halo.galaxy = &no_bh;
  TEST_ASSERT(sage26_regime_aware_cooling_run(&halo, &MimicConfig, TEST_SNAPSHOT, &AGN_BONDI, dt,
                                              NULL) == 0,
              "the transaction succeeds without a black hole");
  no_bh.BlackHoleMass = 0.1f;
  TEST_ASSERT(memcmp(&no_bh, &gal, sizeof(gal)) == 0, "the same galaxy as without a black hole");
  sage26_calculate_cooling_budget_cleanup();
  return TEST_PASS;
}

/**
 * @test    test_emptying_transfer_moves_all_metals
 * @brief   A transfer that empties its reservoir moves all of the reservoir's metals
 *
 * With AGN off and a long dt both masses equal their whole reservoirs. HotGas 0.7 carries metals
 * 0.2, a metallicity not exact in double, so metallicity * HotGas would differ from MetalsHotGas
 * and leave a residual; CGMgas 0.25 carries metals 0.4, above the gas, where the capped
 * metallicity (get_metallicity) would move only 0.25 of them. SAGE26 v1.1.2 moves MetalsCGMgas and
 * MetalsHotGas whole when cgm_cooling >= CGMgas and hot_cooling >= HotGas.
 *
 * Expected: both reservoirs and their metals 0; the cold credits, CGM then hot, are SAGE26's
 * statements written inline with the compound assignments' types, evaluated at run time
 * (opaque()): ColdGas += each mass and MetalsColdGas += each reservoir's whole metals.
 */
int test_emptying_transfer_moves_all_metals(void) {
  TEST_ASSERT(load_tables() == 0, "cooling tables load");
  struct Halo halo;
  struct GalaxyData gal;
  setup_galaxy(&halo, &gal, 1);
  const float hot = 0.7f, zhot = 0.2f, cgm = 0.25f, zcgm = 0.4f;
  gal.HotGas = hot;
  gal.MetalsHotGas = zhot;
  gal.CGMgas = cgm;
  gal.MetalsCGMgas = zcgm;
  gal.ColdGas = 1.0f;
  gal.MetalsColdGas = 0.01f;
  struct Sage26RegimeAwareCoolingTrace t;
  TEST_ASSERT(sage26_regime_aware_cooling_run(&halo, &MimicConfig, TEST_SNAPSHOT, &AGN_OFF, 1.0e12,
                                              &t) == 0,
              "the transaction succeeds");
  TEST_ASSERT(t.hot.cap == MIMIC_SAGE_CAP_RESERVOIR && t.cgm.cap == MIMIC_SAGE_CAP_RESERVOIR,
              "precondition: each mass equals its whole reservoir");

  const double z_hot = (double)opaque(zhot) / (double)opaque(hot);
  float residual = opaque(zhot);
  residual -= z_hot * (double)hot;
  TEST_ASSERT(residual != 0.0f, "precondition: a proportional hot debit would leave a residual");

  float cold = opaque(1.0f), metals_cold = opaque(0.01f);
  cold += (double)cgm;
  metals_cold += (double)opaque(zcgm);
  cold += (double)hot;
  metals_cold += (double)opaque(zhot);
  TEST_ASSERT(gal.HotGas == 0.0f && gal.CGMgas == 0.0f, "both reservoirs are consumed");
  TEST_ASSERT(gal.MetalsHotGas == 0.0f, "all the hot metals move: no residual");
  TEST_ASSERT(gal.MetalsCGMgas == 0.0f, "all the CGM metals move, those above the gas included");
  TEST_ASSERT(gal.ColdGas == cold && gal.MetalsColdGas == metals_cold,
              "the cold credits, CGM then hot, of each reservoir's whole metals");
  sage26_calculate_cooling_budget_cleanup();
  return TEST_PASS;
}

/**
 * @test    test_diagnostics_reset_survival_restoration
 * @brief   Every diagnostic path of the wrapper
 *
 * Every call sets RcoolToRvir to -1 first, and only the hot recipe's cooling radius replaces it.
 *
 * Expected, case by case:
 *   A  Regime 0, no CGM gas: reset (tcool 0, tff -1, RcoolToRvir -1)
 *   B  Regime 0, CGM gas, Vvir 0 (the CGM guard fails): the stale tcool and tff survive,
 *      RcoolToRvir -1
 *   C  Regime 0, CGM gas with a NaN cooling function (lambda > 0 fails): the same
 *   D  Regime 1, hot gas and CGM gas: the hot tcool restored over the CGM value, tff -1, the hot
 *      RcoolToRvir
 *   E  Regime 1, no hot gas, CGM gas: the CGM tcool and tff, RcoolToRvir -1
 *   F  Regime 1, hot gas with Vvir 0 (hot diagnostics invalid), no CGM gas: reset
 *   G  Regime 1, hot gas, no CGM gas: no reset; the hot tcool, tff -1, the hot RcoolToRvir
 *   H  Regime 1, no hot gas, CGM gas, Vvir 0: no reset; the stale tcool and tff survive,
 *      RcoolToRvir -1
 *   I  Regime 0, an orphan (Mvir 0) with CGM gas: the CGM guard fails, so the orphan keeps its
 *      stale tcool and tff, RcoolToRvir is -1, CoolingRate 0 and the CGM pair is not drawn on
 *   J  Regime 1, an orphan with CGM gas and no hot gas: the same
 */
int test_diagnostics_reset_survival_restoration(void) {
  TEST_ASSERT(load_tables() == 0, "cooling tables load");
  struct Halo halo;
  struct GalaxyData gal;
  const double dt = 1.0e-4;
  const float hot_tcool = expected_hot_tcool(0.2f, 150.0f);
  const float hot_ratio = (float)(expected_hot_rcool(10.0f, 0.2f, 0.2f, 150.0f) / 0.2f);
  float cgm_tcool, cgm_tff;
  expected_cgm_diagnostics(5.0f, 0.05f, 100.0f, 0.2f, 150.0f, &cgm_tcool, &cgm_tff);

  /* A */
  setup_galaxy(&halo, &gal, 0);
  gal.CGMgas = 0.0f;
  TEST_ASSERT(
      sage26_regime_aware_cooling_run(&halo, &MimicConfig, TEST_SNAPSHOT, &AGN_OFF, dt, NULL) == 0,
      "A");
  TEST_ASSERT(gal.tcool == 0.0f && gal.tff == -1.0f && gal.RcoolToRvir == -1.0f, "A: reset");

  /* B */
  setup_galaxy(&halo, &gal, 0);
  halo.Vvir = 0.0;
  TEST_ASSERT(
      sage26_regime_aware_cooling_run(&halo, &MimicConfig, TEST_SNAPSHOT, &AGN_OFF, dt, NULL) == 0,
      "B");
  TEST_ASSERT(gal.tcool == -11.0f && gal.tff == -22.0f && gal.RcoolToRvir == -1.0f,
              "B: a failed Vvir guard does not reset tcool and tff");
  TEST_ASSERT(gal.CoolingRate == 0.0f, "B: CoolingRate is overwritten");

  /* C */
  setup_galaxy(&halo, &gal, 0);
  gal.CGMgas = INFINITY;
  gal.MetalsCGMgas = INFINITY;
  TEST_ASSERT(
      sage26_regime_aware_cooling_run(&halo, &MimicConfig, TEST_SNAPSHOT, &AGN_OFF, dt, NULL) == 0,
      "C");
  TEST_ASSERT(gal.tcool == -11.0f && gal.tff == -22.0f && gal.RcoolToRvir == -1.0f,
              "C: a failed lambda guard does not reset tcool and tff");

  /* D */
  setup_galaxy(&halo, &gal, 1);
  TEST_ASSERT(
      sage26_regime_aware_cooling_run(&halo, &MimicConfig, TEST_SNAPSHOT, &AGN_OFF, dt, NULL) == 0,
      "D");
  TEST_ASSERT(cgm_tcool != hot_tcool, "D: precondition, the CGM and hot values differ");
  TEST_ASSERT(gal.tcool == hot_tcool && gal.tff == -1.0f && gal.RcoolToRvir == hot_ratio,
              "D: the saved hot tcool is restored with tff -1 after CGM cooling");

  /* E */
  setup_galaxy(&halo, &gal, 1);
  gal.HotGas = 0.0f;
  gal.MetalsHotGas = 0.0f;
  TEST_ASSERT(
      sage26_regime_aware_cooling_run(&halo, &MimicConfig, TEST_SNAPSHOT, &AGN_OFF, dt, NULL) == 0,
      "E");
  TEST_ASSERT(gal.tcool == cgm_tcool && gal.tff == cgm_tff && gal.RcoolToRvir == -1.0f,
              "E: the CGM diagnostics, RcoolToRvir -1");

  /* F */
  setup_galaxy(&halo, &gal, 1);
  halo.Vvir = 0.0;
  gal.CGMgas = 0.0f;
  TEST_ASSERT(
      sage26_regime_aware_cooling_run(&halo, &MimicConfig, TEST_SNAPSHOT, &AGN_OFF, dt, NULL) == 0,
      "F");
  TEST_ASSERT(gal.tcool == 0.0f && gal.tff == -1.0f && gal.RcoolToRvir == -1.0f,
              "F: invalid hot diagnostics and no CGM gas reset");

  /* G */
  setup_galaxy(&halo, &gal, 1);
  gal.CGMgas = 0.0f;
  TEST_ASSERT(
      sage26_regime_aware_cooling_run(&halo, &MimicConfig, TEST_SNAPSHOT, &AGN_OFF, dt, NULL) == 0,
      "G");
  TEST_ASSERT(gal.tcool == hot_tcool && gal.tff == -1.0f && gal.RcoolToRvir == hot_ratio,
              "G: valid hot diagnostics are not reset");

  /* H */
  setup_galaxy(&halo, &gal, 1);
  halo.Vvir = 0.0;
  gal.HotGas = 0.0f;
  TEST_ASSERT(
      sage26_regime_aware_cooling_run(&halo, &MimicConfig, TEST_SNAPSHOT, &AGN_OFF, dt, NULL) == 0,
      "H");
  TEST_ASSERT(gal.tcool == -11.0f && gal.tff == -22.0f && gal.RcoolToRvir == -1.0f,
              "H: CGM gas with a failed guard in the hot regime does not reset tcool and tff");

  /* I and J: an orphan (Mvir 0) with CGM gas, in Regime 0 and in Regime 1 without hot gas */
  for (int regime = 0; regime <= 1; regime++) {
    setup_galaxy(&halo, &gal, regime);
    halo.Type = 2;
    halo.Mvir = 0.0;
    if (regime == 1) {
      gal.HotGas = 0.0f;
      gal.MetalsHotGas = 0.0f;
    }
    const char *label = (regime == 0) ? "I" : "J";
    TEST_ASSERT(sage26_regime_aware_cooling_run(&halo, &MimicConfig, TEST_SNAPSHOT, &AGN_OFF, dt,
                                                NULL) == 0,
                label);
    TEST_ASSERT(gal.tcool == -11.0f && gal.tff == -22.0f,
                regime == 0 ? "I: the Regime 0 orphan keeps its tcool and tff"
                            : "J: the hot-regime orphan keeps its tcool and tff");
    TEST_ASSERT(gal.RcoolToRvir == -1.0f && gal.CoolingRate == 0.0f,
                regime == 0 ? "I: RcoolToRvir -1, CoolingRate 0"
                            : "J: RcoolToRvir -1, CoolingRate 0");
    TEST_ASSERT(gal.CGMgas == 5.0f && gal.MetalsCGMgas == 0.05f && gal.Cooling == 2.0,
                regime == 0 ? "I: no CGM cooling" : "J: no CGM cooling");
  }

  sage26_calculate_cooling_budget_cleanup();
  return TEST_PASS;
}

// ============================================================================
// THE MODULE: BOUNDARY AND REFUSAL
// ============================================================================

/** @brief Initialise the budget, radio and transaction with CGMrecipeOn 1 (the run's phases) */
static int init_cgm_on_modules(void) {
  reset_config();
  init_memory_system(0);
  ensure_modules_registered();
  test_pre_timestep_add("sage26_determine_regime", PROCESSING_MODE_FULL_HALO);
  add_run_file_cooling_phase();
  set_transaction_parameters("1", "6.0e11");
  int status = sage26_calculate_cooling_budget_init();
  status |= sage26_radio_mode_heating_init();
  status |= sage26_regime_aware_cooling_init();
  set_run_units();
  return status;
}

static void free_phases(void) {
  test_free_substep_phases();
  test_free_pre_timestep();
}

/**
 * @test    test_initial_boundary_matches_classic
 * @brief   No positive interval (stored SnapNum -1, dT -1; MIMIC_OBJECT_TIME_SKIP_INITIAL)
 *
 * SAGE26 evolves such a galaxy from z = 1000; the package does not. The classic trio with
 * CGMrecipeOn 0 writes only its no-cooling transport there; with CGMrecipeOn 1 the budget, radio,
 * apply and transaction together must write exactly the same, and read no table: Snaplistlen 0
 * makes any ZZ read a refusal of an out-of-range snapshot.
 *
 * Expected: every galaxy byte equal between the two paths, and every process() returns 0.
 */
int test_initial_boundary_matches_classic(void) {
  struct Halo halo_off, halo_on;
  struct GalaxyData gal_off, gal_on;
  struct ModuleContext ctx_off, ctx_on;

  /* CGMrecipeOn 0: the classic trio */
  TEST_ASSERT(load_tables() == 0, "cooling tables load (CGMrecipeOn 0)");
  sage26_test_append_model_parameter("AGNrecipe", "2");
  sage26_test_append_model_parameter("RadioModeEfficiency", "0.08");
  TEST_ASSERT(sage26_radio_mode_heating_init() == 0, "radio init");
  MimicConfig.Snaplistlen = 0;
  setup_galaxy(&halo_off, &gal_off, 1);
  halo_off.SnapNum = -1;
  halo_off.dT = -1.0;
  setup_ctx(&ctx_off, &halo_off);
  TEST_ASSERT(sage26_calculate_cooling_budget_process(&ctx_off, &halo_off, 1) == 0, "budget");
  TEST_ASSERT(sage26_radio_mode_heating_process(&ctx_off, &halo_off, 1) == 0, "radio");
  TEST_ASSERT(sage26_apply_cooling_process(&ctx_off, &halo_off, 1) == 0, "apply");
  sage26_calculate_cooling_budget_cleanup();

  /* CGMrecipeOn 1: the same three, then the transaction */
  TEST_ASSERT(init_cgm_on_modules() == 0, "CGMrecipeOn 1 modules initialise");
  MimicConfig.Snaplistlen = 0;
  setup_galaxy(&halo_on, &gal_on, 1);
  halo_on.SnapNum = -1;
  halo_on.dT = -1.0;
  setup_ctx(&ctx_on, &halo_on);
  TEST_ASSERT(sage26_calculate_cooling_budget_process(&ctx_on, &halo_on, 1) == 0, "budget");
  TEST_ASSERT(sage26_radio_mode_heating_process(&ctx_on, &halo_on, 1) == 0, "radio");
  TEST_ASSERT(sage26_apply_cooling_process(&ctx_on, &halo_on, 1) == 0, "apply");
  TEST_ASSERT(sage26_regime_aware_cooling_process(&ctx_on, &halo_on, 1) == 0,
              "the transaction reads no table and succeeds");

  TEST_ASSERT(gal_on.CoolingReturnPath == SAGE_COOLING_PATH_NOT_EVALUATED &&
                  gal_on.CoolingGas == 0.0 && gal_on.CoolingX == 0.0 && gal_on.Rcool == 0.0,
              "the no-cooling transport");
  TEST_ASSERT(memcmp(&gal_on, &gal_off, sizeof(gal_on)) == 0,
              "CGMrecipeOn 1 writes exactly what the classic trio writes");

  sage26_regime_aware_cooling_cleanup();
  sage26_calculate_cooling_budget_cleanup();
  free_phases();
  return TEST_PASS;
}

/**
 * @test    test_refusal_with_positive_interval
 * @brief   A hot-regime galaxy evolved to a snapshot outside ZZ is refused, with dT > 0
 *
 * Expected: process() returns -1 for the current snapshot 64 (Snaplistlen 64), where the galaxy's
 * own stored SnapNum 40 is inside the table; the same galaxy at snapshot 41 succeeds.
 */
int test_refusal_with_positive_interval(void) {
  struct Halo halo;
  struct GalaxyData gal;
  struct ModuleContext ctx;
  TEST_ASSERT(init_cgm_on_modules() == 0, "CGMrecipeOn 1 modules initialise");
  setup_galaxy(&halo, &gal, 1);
  setup_ctx(&ctx, &halo);
  ctx.snapshot_number = 64;
  TEST_ASSERT(halo.dT > 0.0, "a positive interval");
  TEST_ASSERT(sage26_regime_aware_cooling_process(&ctx, &halo, 1) == -1,
              "the snapshot 64 is refused");
  setup_galaxy(&halo, &gal, 1);
  setup_ctx(&ctx, &halo);
  TEST_ASSERT(sage26_regime_aware_cooling_process(&ctx, &halo, 1) == 0, "snapshot 41 is accepted");
  sage26_regime_aware_cooling_cleanup();
  sage26_calculate_cooling_budget_cleanup();
  free_phases();
  return TEST_PASS;
}

int main(void) {
  printf("%s", BLUE);
  printf("============================================================\n");
  printf("Test Suite: sage26_regime_aware_cooling\n");
  printf("============================================================\n");
  printf("%s", NC);

  initialize_error_handling(LOG_LEVEL_WARNING, NULL);
  init_memory_system(0);

  TEST_RUN(test_cgm_recipe_off_writes_nothing);
  TEST_RUN(test_mdot_reset_and_rate_overwrite);
  TEST_RUN(test_stream_rates_stored_raw);
  TEST_RUN(test_stream_rates_stored_applied);
  TEST_RUN(test_residual_cgm_cooling_has_no_agn);
  TEST_RUN(test_cgm_applied_before_hot);
  TEST_RUN(test_hot_apply_fresh_cap);
  TEST_RUN(test_cgm_regime_cooling_ignores_black_hole);
  TEST_RUN(test_emptying_transfer_moves_all_metals);
  TEST_RUN(test_diagnostics_reset_survival_restoration);
  TEST_RUN(test_initial_boundary_matches_classic);
  TEST_RUN(test_refusal_with_positive_interval);

  TEST_SUMMARY();
  return TEST_RESULT();
}
