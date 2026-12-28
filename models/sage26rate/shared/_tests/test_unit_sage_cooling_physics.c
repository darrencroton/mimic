/**
 * @file    test_unit_sage_cooling_physics.c
 * @brief   Unit tests of SAGE26's cooling helpers (shared/sage_cooling_physics.h)
 *
 * The helpers sage26rate_regime_aware_cooling builds on: the clustering-mass table, the hot
 * regime's cold streams, the hot budget's time diagnostics, the Carr et al. bulk CGM cooling and
 * the hot recipe's radio-mode AGN heating. Every expectation is derived independently of the helper
 * under test: a literal chosen so the result is exact, or SAGE26's expression written inline with
 * its operand order. The cooling function comes from the module's cooling tables, which each case
 * loads and releases; its value at the temperature and metallicity the chains below evaluate (Vvir
 * 200, Z 0.01) is pinned by test_cooling_function_interpolation in
 * modules/sage26rate_calculate_cooling_budget/_tests/test_unit_sage26rate_calculate_cooling_budget.c.
 *
 * - test_clustering_table_grid_points: every grid point returns SAGE26's literal entry, both tables
 * - test_clustering_table_between_and_clamps: the fused interpolation, the z clamps and the iz
 * clamp
 * - test_clustering_table_cosmology_boundary: the Uchuu table window edges, one double either side
 * - test_clustering_omega_tabulated: the predicate is true near 0.25 or 0.3089 and false otherwise
 * - test_streams_sigmoid_from_current_snapshot: the cold streams at z = 3, read from the redshift
 *   of the snapshot being evolved to, not the galaxy's stored snapshot's
 * - test_streams_cutoff_equality: the cutoff fMstar >= M_shock && mass_ratio > 1 at its equalities
 * - test_streams_exponent_clamps_and_nonpositive_ratio: the +-300 exponent clamps and ratio <= 0
 * - test_streams_refuse_snapshot_outside_table: a snapshot outside the redshift table is refused,
 *   by the helper and through the streams
 * - test_streams_none_without_halo_mass: a hot-regime galaxy with Mvir <= 0 gets no cold stream
 * - test_hot_budget_times_in_gyr_per_h: the hot budget stores tcool and tff in Gyr/h, both paths
 * - test_hot_budget_rcool_ratio_reset_on_early_returns: RcoolToRvir is -1 after the outer guard
 *   and the lambda <= 0 early return, and rcool / Rvir on the tail
 * - test_hot_budget_density_carries_one_h: rho_rcool carries 1/h; rcool, static cooling follow
 * - test_cgm_cooling_profile_and_times: the bulk CGM profile chain, diagnostics and uncapped mass
 * - test_cgm_cooling_time_carries_one_h: the CGM tcool carries 1/h, tff does not; the mass follows
 * - test_cgm_cooling_guard_cap_and_floor: the lambda > 0 guard, the CGMgas cap and the zero floor
 * - test_cgm_cooling_orphan_guard: a zero Mvir or Rvir fails the guard and keeps tcool and tff
 * - test_cgm_recipe_composition_tail: the composed CGM recipe's Cooling and CoolingRate, with the
 *   black hole, Heating and Rheat untouched
 * - test_cgm_gas_density_profile_and_zeros: the CGM density inside r0, on the power law up to
 *   Rvir, and 0 beyond Rvir or with CGMgas or Rvir not positive
 * - test_cooling_rate_in_msun_per_gyr: CoolingRate carries no factor of h
 * - test_bondi_rate_carries_one_h: the Bondi rate divides x by Hubble_h inside the product
 * - test_hot_agn_rheat_ratchets_past_rvir: with rcool > Rvir the ratchet raises Rheat above Rvir
 * - test_hot_agn_radio_accretion_outputs: the accretion after and before the heating cap
 * - test_hot_recipe_stream_rates_applied: capped, AGN-suppressed cold streams return the applied
 *   mdot rates, and the CGMrecipeOn 0 rapid branch leaves them 0
 */

#include "../../../../tests/framework/test_framework.h"
#include "include/globals.h"
#include "include/types.h"
#include "util/error.h"

#include <math.h>
#include <stdio.h>
#include <string.h>

#include "shared/sage_constants.h"
#include "shared/sage_cooling_physics.h"

/* Test statistics (required for TEST_RUN macro) */
static int passed = 0;
static int failed = 0;

/** @brief Assert `cond`, naming the table row that failed in the failure message */
#define ROW_ASSERT(cond, row, what)                                                                \
  do {                                                                                             \
    char row_msg[192];                                                                             \
    snprintf(row_msg, sizeof(row_msg), "%s: %s", (row), (what));                                   \
    TEST_ASSERT((cond), row_msg);                                                                  \
  } while (0)

/** @brief Load the cooling function tables the helpers read; 0 on success */
static int load_cooling_tables(void) {
  memset(&MimicConfig, 0, sizeof(MimicConfig));
  return cooling_tables_init(MIMIC_COMPILED_MODEL_PATH
                             "/modules/sage26rate_calculate_cooling_budget/CoolFunctions");
}

/* SAGE26's literal clustering tables, copied independently of the package */
static const double TEST_MSTAR_MILL[31] = {
    12.8964, 12.2501, 11.5685, 10.9046, 10.2717, 9.6699, 9.0969, 8.5486, 8.0214, 7.5126, 7.0206,
    6.5435,  6.0794,  5.6266,  5.1842,  4.7514,  4.3276, 3.9122, 3.5045, 3.1039, 2.7098, 2.3217,
    1.9393,  1.5626,  1.1912,  1.0000,  1.0000,  1.0000, 1.0000, 1.0000, 1.0000};
static const double TEST_MSTAR_UCHUU[31] = {
    12.8028, 12.0672, 11.3101, 10.5795, 9.8831, 9.2194, 8.5834, 7.9701, 7.3764, 6.8002, 6.2389,
    5.6901,  5.1521,  4.6241,  4.1054,  3.5950, 3.0915, 2.5943, 2.1027, 1.6166, 1.1359, 1.0000,
    1.0000,  1.0000,  1.0000,  1.0000,  1.0000, 1.0000, 1.0000, 1.0000, 1.0000};

/* 10^x as SAGE26 computes pow(10.0, x) (__exp10 on Apple) */
static double test_exp10(const double x) {
#if defined(__APPLE__)
  return __exp10(x);
#else
  return pow(10.0, x);
#endif
}

/**
 * @test    test_clustering_table_grid_points
 * @brief   At every grid point z = 0.5 k the table returns SAGE26's literal entry, both tables
 *
 * Expected: fz = 0, so fma(table[k], 1, table[k+1] * 0) is table[k] exactly (k = 30 through the
 * clamped iz = 29 with fz = 1); the Uchuu table for Omega 0.3089 exactly.
 */
int test_clustering_table_grid_points(void) {
  for (int k = 0; k <= 30; k++) {
    struct MimicSageClusteringLocals l;
    const double mill = mimic_sage_interpolate_clustering_mass(0.5 * k, 0.25, &l);
    TEST_ASSERT(mill == TEST_MSTAR_MILL[k], "the Millennium grid value is the literal entry");
    TEST_ASSERT(l.uchuu == 0, "Omega 0.25 selects Millennium");
    const double uchuu = mimic_sage_interpolate_clustering_mass(0.5 * k, 0.3089, &l);
    TEST_ASSERT(uchuu == TEST_MSTAR_UCHUU[k], "the Uchuu grid value is the literal entry");
    TEST_ASSERT(l.uchuu == 1, "Omega 0.3089 selects Uchuu");
  }
  return TEST_PASS;
}

/**
 * @test    test_clustering_table_between_and_clamps
 * @brief   Between grid points, at each z clamp and at the iz clamp
 *
 * Expected: z = 2.25 gives SAGE26's fused multiply-add interpolation at iz 4, fz 0.5 written
 * inline; z = -1 the z = 0 entry; z = 20 and z = 15 the z = 15 entry with iz clamped to 29 and
 * fz 1.
 */
int test_clustering_table_between_and_clamps(void) {
  struct MimicSageClusteringLocals l;
  const double mid = mimic_sage_interpolate_clustering_mass(2.25, 0.25, &l);
  /* SAGE parity: a fused multiply-add of the first product, as SAGE26's build computes it */
  const double expected_mid = fma(TEST_MSTAR_MILL[4], 1.0 - 0.5, TEST_MSTAR_MILL[5] * 0.5);
  TEST_ASSERT(mid == expected_mid, "z = 2.25 interpolates entries 4 and 5 with fz 0.5");
  TEST_ASSERT(l.iz == 4 && l.fz == 0.5, "iz 4 and fz 0.5 between grid points");

  TEST_ASSERT(mimic_sage_interpolate_clustering_mass(-1.0, 0.25, &l) == TEST_MSTAR_MILL[0],
              "z below 0 is clamped to 0");
  TEST_ASSERT(l.zz == 0.0 && l.iz == 0, "the clamped z and index");
  TEST_ASSERT(mimic_sage_interpolate_clustering_mass(20.0, 0.3089, &l) == TEST_MSTAR_UCHUU[30],
              "z above 15 is clamped to 15");
  TEST_ASSERT(l.zz == 15.0, "the clamped z");
  TEST_ASSERT(l.iz == 29 && l.fz == 1.0, "iz is clamped to 29 at z = 15, so fz is 1");
  (void)mimic_sage_interpolate_clustering_mass(15.0, 0.25, &l);
  TEST_ASSERT(l.iz == 29 && l.fz == 1.0, "z = 15 itself takes the clamped index 29");
  (void)mimic_sage_interpolate_clustering_mass(14.75, 0.25, &l);
  TEST_ASSERT(l.iz == 29 && l.fz == 0.5, "the last interval needs no clamp");

  /* z = 5.01e-05: the fused form differs from the separately rounded sum, so this pins the
   * fused interpolation */
  const double z = 5.0100000000000005e-05;
  const double fz = (z - 0.0) / (0.5 - 0.0);
  const volatile double first = TEST_MSTAR_MILL[0] * (1.0 - fz);
  const volatile double second = TEST_MSTAR_MILL[1] * fz;
  const double fused = fma(TEST_MSTAR_MILL[0], 1.0 - fz, TEST_MSTAR_MILL[1] * fz);
  TEST_ASSERT(fused != first + second, "the fused and unfused forms differ at this z");
  TEST_ASSERT(mimic_sage_interpolate_clustering_mass(z, 0.25, NULL) == fused,
              "the interpolation is fused as SAGE26 computes it");
  return TEST_PASS;
}

/**
 * @test    test_clustering_table_cosmology_boundary
 * @brief   The Uchuu selection fabs(Omega - 0.3089) < 0.01, just inside and outside both ends
 *
 * Expected: the doubles 0.2989 and 0.3189 select Millennium; one double inside each selects Uchuu,
 * visible as the z = 0 entry.
 */
int test_clustering_table_cosmology_boundary(void) {
  const double low_out = 0.2989;
  const double low_in = nextafter(low_out, 1.0);
  const double high_out = 0.3189;
  const double high_in = nextafter(high_out, 0.0);
  TEST_ASSERT(!(fabs(low_out - 0.3089) < 0.01) && (fabs(low_in - 0.3089) < 0.01),
              "the low pair straddles SAGE26's window");
  TEST_ASSERT(!(fabs(high_out - 0.3089) < 0.01) && (fabs(high_in - 0.3089) < 0.01),
              "the high pair straddles SAGE26's window");
  TEST_ASSERT(mimic_sage_interpolate_clustering_mass(0.0, low_out, NULL) == TEST_MSTAR_MILL[0],
              "0.2989 is Millennium");
  TEST_ASSERT(mimic_sage_interpolate_clustering_mass(0.0, low_in, NULL) == TEST_MSTAR_UCHUU[0],
              "one double above 0.2989 is Uchuu");
  TEST_ASSERT(mimic_sage_interpolate_clustering_mass(0.0, high_out, NULL) == TEST_MSTAR_MILL[0],
              "0.3189 is Millennium");
  TEST_ASSERT(mimic_sage_interpolate_clustering_mass(0.0, high_in, NULL) == TEST_MSTAR_UCHUU[0],
              "one double below 0.3189 is Uchuu");
  return TEST_PASS;
}

/**
 * @test    test_clustering_omega_tabulated
 * @brief   The predicate of the once-per-run warning: Omega within 0.01 of 0.3089 or of 0.25
 *
 * Expected: true at 0.25, 0.3089 and inside either window (0.245, 0.3); false near neither (0,
 * 0.27, 0.29, 0.32), each row's value worked from SAGE26's two fabs(...) < 0.01 tests.
 */
int test_clustering_omega_tabulated(void) {
  static const struct {
    double omega;
    int expected;
  } rows[] = {{0.25, 1}, {0.3089, 1}, {0.245, 1}, {0.3, 1},
              {0.0, 0},  {0.27, 0},   {0.29, 0},  {0.32, 0}};
  for (size_t i = 0; i < sizeof(rows) / sizeof(rows[0]); i++) {
    char msg[96];
    snprintf(msg, sizeof(msg), "Omega %.4f: tabulated %d", rows[i].omega, rows[i].expected);
    const int sage26 = (fabs(rows[i].omega - 0.3089) < 0.01) || (fabs(rows[i].omega - 0.25) < 0.01);
    TEST_ASSERT(sage26 == rows[i].expected, "precondition: the row agrees with SAGE26's tests");
    TEST_ASSERT(mimic_sage_clustering_omega_tabulated(rows[i].omega) == rows[i].expected, msg);
  }
  return TEST_PASS;
}

/** @brief The snapshot being evolved to in the stream tests */
#define TEST_CURRENT_SNAPSHOT 41
/** @brief The galaxy's stored snapshot, one behind the current one */
#define TEST_STORED_SNAPSHOT 40
/** @brief The redshift at the stored snapshot: the streams must not read it */
#define TEST_STORED_REDSHIFT 9.0

/**
 * @brief A hot-regime central for the stream tests
 *
 * The current snapshot 41 has ZZ[41] = z; the stored SnapNum 40 has a different redshift, 9, which
 * would give a different stream fraction, so a reading of the stored snapshot is detectable.
 */
static void setup_stream_galaxy(struct Halo *halo, struct GalaxyData *gal, const double z) {
  memset(halo, 0, sizeof(*halo));
  memset(gal, 0, sizeof(*gal));
  MimicConfig.Hubble_h = 0.73;
  MimicConfig.Omega = 0.25;
  MimicConfig.UnitTime_in_s = 3.08568e19;
  MimicConfig.UnitDensity_in_cgs = 6.7698980144406312e-31;
  MimicConfig.Snaplistlen = 64;
  for (int k = 0; k < 64; k++) {
    MimicConfig.ZZ[k] = NAN;
  }
  MimicConfig.ZZ[TEST_STORED_SNAPSHOT] = TEST_STORED_REDSHIFT;
  MimicConfig.ZZ[TEST_CURRENT_SNAPSHOT] = z;
  halo->galaxy = gal;
  halo->SnapNum = TEST_STORED_SNAPSHOT;
  halo->Mvir = 100.0;
  halo->Rvir = 0.1;
  halo->Vvir = 200.0;
  gal->HotGas = 10.0f;
  gal->MetalsHotGas = 0.1f;
  gal->tcool = -11.0f;
  gal->tff = -22.0f;
  gal->RcoolToRvir = -33.0f;
}

/**
 * @test    test_streams_sigmoid_from_current_snapshot
 * @brief   The cold streams at z = 3 (no cutoff): SAGE26's chain written inline
 *
 * Expected: every local and the cooling mass equal SAGE26's expressions with the redshift of the
 * snapshot being evolved to, ZZ[41] = 3, where the galaxy's stored SnapNum 40 has z = 9 (a stored
 * reading gives z = 9 and a different stream fraction, failing this test), the mdot stores floats
 * of the components before the cap.
 */
int test_streams_sigmoid_from_current_snapshot(void) {
  struct Halo halo;
  struct GalaxyData gal;
  TEST_ASSERT(load_cooling_tables() == 0, "the cooling tables must load");
  setup_stream_galaxy(&halo, &gal, 3.0);
  const double dt = 1.0e-4;
  struct MimicSageHotCoolingLocals l;
  double cooling = -1.0;
  TEST_ASSERT(mimic_sage_hot_cooling_budget(&halo, &MimicConfig, TEST_CURRENT_SNAPSHOT, dt, 1,
                                            6.0e11, &l, &cooling) == 0,
              "the streams accept a snapshot inside the table");
  TEST_ASSERT(l.branch == MIMIC_SAGE_HOT_BRANCH_STREAMS, "CGMrecipeOn 1 takes the streams");

  /* SAGE26's stream chain, inline */
  const float rvir = 0.1f, vvir = 200.0f, mvir = 100.0f, hot = 10.0f;
  const double tcool = rvir / vvir;
  const double M_shock = 6.0e11 * 0.73 / 1.0e10;
  const double mass_ratio = mvir / M_shock;
  const double Mstar = test_exp10(TEST_MSTAR_MILL[6]) * 0.73 / 1.0e10; /* z = 3 is grid point 6 */
  const double fMstar = 3.0 * Mstar;
  const double ratio = pow(fMstar / mvir, 2.0 / 3.0) * pow(mass_ratio, 4.0 / 3.0);
  const double exponent = log10(ratio) / 0.15;
  const double f_stream = 1.0 / (1.0 + test_exp10(exponent));
  TEST_ASSERT(l.stream.z == 3.0, "the current snapshot's redshift is read, not the stored one's");
  TEST_ASSERT(l.stream.z != TEST_STORED_REDSHIFT, "the stored snapshot's redshift differs");
  TEST_ASSERT(l.stream.M_shock == M_shock && l.stream.mass_ratio == mass_ratio, "M_shock, ratio");
  TEST_ASSERT(l.stream.fMstar == fMstar && fMstar < M_shock, "fMstar below M_shock: no cutoff");
  TEST_ASSERT(l.stream.ratio == ratio, "the stream ratio");
  TEST_ASSERT(l.stream.exponent == exponent && l.stream.exponent_capped_high == 0 &&
                  l.stream.exponent_capped_low == 0,
              "the exponent, unclamped");
  TEST_ASSERT(l.stream.cutoff == 0 && l.stream.f_stream == f_stream, "the sigmoid f_stream");
  /* The hot recipe's x and rcool from the literal inputs */
  const double temp = 35.9 * vvir * vvir;
  const double logZ = log10(0.1f / hot);
  const double lambda = get_metaldependent_cooling_rate(log10(temp), logZ);
  double x = PROTONMASS * BOLTZMANN * temp / lambda;
  x /= (MimicConfig.UnitDensity_in_cgs * MimicConfig.UnitTime_in_s);
  const double rho_rcool = x / tcool * (1.5 * 0.59) / 0.73; /* Hubble_h 0.73 */
  const double rho0 = hot / (4 * M_PI * rvir);
  const double rcool = sqrt(rho0 / rho_rcool);
  TEST_ASSERT(l.x == x && l.rcool == rcool, "x and rcool from the inline hot chain");
  const double cold = f_stream * hot / tcool * dt;
  const double hot_halo = (1.0 - f_stream) * (hot / rvir) * (rcool / (2.0 * tcool)) * dt;
  TEST_ASSERT(l.stream.cold_stream_cooling == cold && l.stream.hot_halo_cooling == hot_halo,
              "both components");
  TEST_ASSERT(l.stream.mdot_cool == (float)(hot_halo / dt) &&
                  l.stream.mdot_stream == (float)(cold / dt),
              "the float mdot stores");
  TEST_ASSERT(cooling == cold + hot_halo && l.cap == MIMIC_SAGE_CAP_NONE, "the uncapped total");

  cooling_tables_cleanup();
  return TEST_PASS;
}

/**
 * @test    test_streams_cutoff_equality
 * @brief   The cutoff fMstar >= M_shock && mass_ratio > 1 at its equalities
 *
 * Expected: with M_shock equal to fMstar (a shock mass found by stepping MShockMsun one double at
 * a time until (MShockMsun * h) / 1e10 equals fMstar) and Mvir above it, f_stream is 0; one
 * MShockMsun step above, where M_shock exceeds fMstar, the cutoff does not bind; at mass_ratio
 * exactly 1 it does not bind either.
 */
int test_streams_cutoff_equality(void) {
  struct Halo halo;
  struct GalaxyData gal;
  TEST_ASSERT(load_cooling_tables() == 0, "the cooling tables must load");
  setup_stream_galaxy(&halo, &gal, 1.0);
  const double dt = 1.0e-4;
  const double fMstar = 3.0 * (test_exp10(TEST_MSTAR_MILL[2]) * 0.73 / 1.0e10); /* z = 1 */
  double mshock = fMstar * 1.0e10 / 0.73;
  for (int i = 0; i < 64; i++) {
    mshock = nextafter(mshock, 0.0);
  }
  int found = 0;
  for (int i = 0; i < 128 && !found; i++) {
    if (mshock * 0.73 / 1.0e10 == fMstar) {
      found = 1;
    } else {
      mshock = nextafter(mshock, INFINITY);
    }
  }
  TEST_ASSERT(found, "a shock mass with M_shock == fMstar exists near fMstar * 1e10 / h");
  TEST_ASSERT(100.0 > fMstar, "Mvir 100 exceeds M_shock, so mass_ratio > 1");

  struct MimicSageHotCoolingLocals l;
  double cooling;
  TEST_ASSERT(mimic_sage_hot_cooling_budget(&halo, &MimicConfig, TEST_CURRENT_SNAPSHOT, dt, 1,
                                            mshock, &l, &cooling) == 0,
              "call succeeds");
  TEST_ASSERT(l.stream.fMstar == fMstar && l.stream.M_shock == fMstar,
              "the equality is reached: fMstar and M_shock both equal the inline fMstar");
  TEST_ASSERT(l.stream.cutoff == 1 && l.stream.f_stream == 0.0, "fMstar >= M_shock cuts off");
  TEST_ASSERT(l.stream.cold_stream_cooling == 0.0 && l.stream.mdot_stream == 0.0f,
              "no cold streams after the cutoff");

  double above = mshock;
  while (above * 0.73 / 1.0e10 <= fMstar) {
    above = nextafter(above, INFINITY);
  }
  setup_stream_galaxy(&halo, &gal, 1.0);
  TEST_ASSERT(mimic_sage_hot_cooling_budget(&halo, &MimicConfig, TEST_CURRENT_SNAPSHOT, dt, 1,
                                            above, &l, &cooling) == 0,
              "call succeeds");
  TEST_ASSERT(l.stream.M_shock == above * 0.73 / 1.0e10 && above * 0.73 / 1.0e10 > fMstar &&
                  l.stream.cutoff == 0 && l.stream.f_stream > 0.0,
              "just below the equality the streams survive");

  /* mass_ratio exactly 1: Mvir 100 and M_shock 100, at z = 0.5 where fMstar exceeds 100 */
  double unit = 100.0 * 1.0e10 / 0.73;
  for (int i = 0; i < 64; i++) {
    unit = nextafter(unit, 0.0);
  }
  while ((float)100.0 / (unit * 0.73 / 1.0e10) != 1.0) {
    unit = nextafter(unit, INFINITY);
  }
  setup_stream_galaxy(&halo, &gal, 0.5);
  TEST_ASSERT(mimic_sage_hot_cooling_budget(&halo, &MimicConfig, TEST_CURRENT_SNAPSHOT, dt, 1, unit,
                                            &l, &cooling) == 0,
              "call succeeds");
  const double fMstar_half = 3.0 * (test_exp10(TEST_MSTAR_MILL[1]) * 0.73 / 1.0e10); /* z = 0.5 */
  TEST_ASSERT(l.stream.mass_ratio == 1.0 && l.stream.fMstar == fMstar_half &&
                  fMstar_half >= unit * 0.73 / 1.0e10,
              "mass_ratio is exactly 1 with fMstar above M_shock");
  TEST_ASSERT(l.stream.cutoff == 0, "mass_ratio > 1 is strict: no cutoff at 1");

  cooling_tables_cleanup();
  return TEST_PASS;
}

/**
 * @test    test_streams_exponent_clamps_and_nonpositive_ratio
 * @brief   The exponent clamps above 300 and below -300, and ratio <= 0
 *
 * Expected: MShockMsun 1e-25 at z = 0.5 clamps the exponent to 300 exactly (the cutoff then
 * zeroes f_stream); Mvir 1e-30 with MShockMsun 1.37e50 clamps it to -300 exactly and f_stream is
 * 1 / (1 + 1e-300) = 1; MShockMsun 1e300 underflows ratio to 0, so f_stream is 1, mdot_cool 0 and
 * the mass HotGas / tcool * dt.
 */
int test_streams_exponent_clamps_and_nonpositive_ratio(void) {
  struct Halo halo;
  struct GalaxyData gal;
  struct MimicSageHotCoolingLocals l;
  double cooling;
  const double dt = 1.0e-4;
  TEST_ASSERT(load_cooling_tables() == 0, "the cooling tables must load");

  setup_stream_galaxy(&halo, &gal, 0.5);
  TEST_ASSERT(mimic_sage_hot_cooling_budget(&halo, &MimicConfig, TEST_CURRENT_SNAPSHOT, dt, 1,
                                            1.0e-25, &l, &cooling) == 0,
              "call succeeds");
  TEST_ASSERT(l.stream.exponent_capped_high == 1 && l.stream.exponent == 300.0,
              "the exponent is clamped to 300");
  TEST_ASSERT(l.stream.f_stream_criterion == 1.0 / (1.0 + test_exp10(300.0)),
              "the clamped sigmoid");

  setup_stream_galaxy(&halo, &gal, 0.0);
  halo.Mvir = 1.0e-30;
  TEST_ASSERT(mimic_sage_hot_cooling_budget(&halo, &MimicConfig, TEST_CURRENT_SNAPSHOT, dt, 1,
                                            1.37e50, &l, &cooling) == 0,
              "call succeeds");
  TEST_ASSERT(l.stream.ratio > 0.0 && l.stream.exponent_capped_low == 1 &&
                  l.stream.exponent == -300.0,
              "the exponent is clamped to -300");
  TEST_ASSERT(l.stream.cutoff == 0 && l.stream.f_stream == 1.0, "f_stream is 1");

  setup_stream_galaxy(&halo, &gal, 1.0);
  TEST_ASSERT(mimic_sage_hot_cooling_budget(&halo, &MimicConfig, TEST_CURRENT_SNAPSHOT, dt, 1,
                                            1.0e300, &l, &cooling) == 0,
              "call succeeds");
  TEST_ASSERT(l.stream.ratio == 0.0 && l.stream.ratio_nonpositive == 1, "ratio underflows to 0");
  TEST_ASSERT(l.stream.f_stream == 1.0 && l.stream.mdot_cool == 0.0f,
              "ratio <= 0 gives f_stream 1");
  const double tcool = 0.1f / 200.0f;
  TEST_ASSERT(cooling == 1.0 * 10.0f / tcool * dt, "every hot gas mass is a cold stream");

  cooling_tables_cleanup();
  return TEST_PASS;
}

/**
 * @test    test_streams_refuse_snapshot_outside_table
 * @brief   A snapshot outside the redshift table is refused, by the helper and through the streams
 *
 * Expected: the redshift helper returns -1 and leaves its output untouched for snapshot 64
 * (Snaplistlen 64), -1, and a NULL configuration, and the table's first and last entries for 0 and
 * 63; with a positive dt and the current snapshot 64 or -1 the CGMrecipeOn 1 budget returns -1
 * although the galaxy's stored SnapNum 40 is inside the table; CGMrecipeOn 0 does not read the
 * table and accepts the same snapshot.
 */
int test_streams_refuse_snapshot_outside_table(void) {
  struct Halo halo;
  struct GalaxyData gal;
  struct MimicSageHotCoolingLocals l;
  double cooling;
  TEST_ASSERT(load_cooling_tables() == 0, "the cooling tables must load");
  setup_stream_galaxy(&halo, &gal, 1.0);

  /* The helper, called directly */
  double z = -123.0;
  TEST_ASSERT(mimic_sage_fire_snapshot_redshift(&MimicConfig, 64, &z) == -1 && z == -123.0,
              "snapshot 64 is outside ZZ: refused, output untouched");
  TEST_ASSERT(mimic_sage_fire_snapshot_redshift(&MimicConfig, -1, &z) == -1 && z == -123.0,
              "snapshot -1 is outside ZZ: refused, output untouched");
  TEST_ASSERT(mimic_sage_fire_snapshot_redshift(NULL, TEST_CURRENT_SNAPSHOT, &z) == -1,
              "no configuration: refused");
  MimicConfig.ZZ[0] = 11.0;
  MimicConfig.ZZ[63] = 0.25;
  TEST_ASSERT(mimic_sage_fire_snapshot_redshift(&MimicConfig, 0, &z) == 0 && z == 11.0,
              "snapshot 0 is the first table entry");
  TEST_ASSERT(mimic_sage_fire_snapshot_redshift(&MimicConfig, 63, &z) == 0 && z == 0.25,
              "snapshot 63 is the last table entry");
  TEST_ASSERT(mimic_sage_fire_snapshot_redshift(&MimicConfig, TEST_CURRENT_SNAPSHOT, &z) == 0 &&
                  z == 1.0,
              "the current snapshot's entry is returned, not the stored snapshot's");

  /* Through the streams: the stored SnapNum 40 is inside the table, the current snapshot is not */
  halo.dT = 0.01;
  TEST_ASSERT(
      mimic_sage_hot_cooling_budget(&halo, &MimicConfig, 64, 1.0e-4, 1, 6.0e11, &l, &cooling) == -1,
      "snapshot 64 is outside ZZ: refused");
  /* The refusal state: the path is not evaluated and no stream local was formed */
  struct MimicSageColdStreamLocals no_stream;
  memset(&no_stream, 0, sizeof(no_stream));
  TEST_ASSERT(l.path == SAGE_COOLING_PATH_NOT_EVALUATED, "the refused path is not evaluated");
  TEST_ASSERT(memcmp(&l.stream, &no_stream, sizeof(no_stream)) == 0, "the stream locals are zero");
  /* The composed recipe returns 0 on the refusal */
  setup_stream_galaxy(&halo, &gal, 1.0);
  halo.dT = 0.01;
  const struct MimicSageAgnConfig agn_off = {0, 0.08};
  cooling = -5.0;
  TEST_ASSERT(mimic_sage_cooling_recipe_hot(&halo, &MimicConfig, 64, &agn_off, 1, 6.0e11, 1.0e-4,
                                            &l, NULL, &cooling) == -1 &&
                  cooling == 0.0,
              "the composed recipe refuses with a zero mass");
  setup_stream_galaxy(&halo, &gal, 1.0);
  halo.dT = 0.01;
  TEST_ASSERT(
      mimic_sage_hot_cooling_budget(&halo, &MimicConfig, -1, 1.0e-4, 1, 6.0e11, &l, &cooling) == -1,
      "snapshot -1 is outside ZZ: refused");
  setup_stream_galaxy(&halo, &gal, 1.0);
  TEST_ASSERT(
      mimic_sage_hot_cooling_budget(&halo, &MimicConfig, 64, 1.0e-4, 0, 6.0e11, &l, &cooling) == 0,
      "CGMrecipeOn 0 reads no redshift");
  cooling_tables_cleanup();
  return TEST_PASS;
}

/**
 * @test    test_streams_none_without_halo_mass
 * @brief   A hot-regime galaxy with Mvir <= 0 (an orphan) gets no cold stream
 *
 * Expected: with Mvir 0, and with Mvir -1, at z = 3 (where a halo of Mvir 100 has a positive
 * stream fraction), f_stream is 0, the cold-stream mass and mdot_stream are 0, and the cooling mass
 * is the hot-halo component alone, (HotGas / Rvir) * (rcool / (2 tcool)) * dt written inline,
 * finite (without the guard the stream ratio is 0 * inf = NaN and so is the mass).
 */
int test_streams_none_without_halo_mass(void) {
  struct Halo halo;
  struct GalaxyData gal;
  struct MimicSageHotCoolingLocals l;
  double cooling;
  const double dt = 1.0e-4;
  TEST_ASSERT(load_cooling_tables() == 0, "the cooling tables must load");

  setup_stream_galaxy(&halo, &gal, 3.0);
  TEST_ASSERT(mimic_sage_hot_cooling_budget(&halo, &MimicConfig, TEST_CURRENT_SNAPSHOT, dt, 1,
                                            6.0e11, &l, &cooling) == 0,
              "call succeeds");
  TEST_ASSERT(l.stream.no_halo == 0 && l.stream.f_stream > 0.0,
              "precondition: Mvir 100 at z = 3 has a positive stream fraction");

  /* The hot-halo component, inline, from the literal inputs of setup_stream_galaxy */
  const float rvir = 0.1f, vvir = 200.0f, hot = 10.0f;
  const double tcool = rvir / vvir;
  const double temp = 35.9 * vvir * vvir;
  const double lambda = get_metaldependent_cooling_rate(log10(temp), log10(0.1f / hot));
  double x = PROTONMASS * BOLTZMANN * temp / lambda;
  x /= (MimicConfig.UnitDensity_in_cgs * MimicConfig.UnitTime_in_s);
  const double rcool = sqrt((hot / (4 * M_PI * rvir)) / (x / tcool * (1.5 * 0.59) / 0.73));
  const double hot_halo = (hot / rvir) * (rcool / (2.0 * tcool)) * dt;

  const double mvirs[2] = {0.0, -1.0};
  for (int k = 0; k < 2; k++) {
    setup_stream_galaxy(&halo, &gal, 3.0);
    halo.Mvir = mvirs[k];
    cooling = -1.0;
    TEST_ASSERT(mimic_sage_hot_cooling_budget(&halo, &MimicConfig, TEST_CURRENT_SNAPSHOT, dt, 1,
                                              6.0e11, &l, &cooling) == 0,
                "call succeeds");
    TEST_ASSERT(l.branch == MIMIC_SAGE_HOT_BRANCH_STREAMS, "the streams branch");
    TEST_ASSERT(l.stream.f_stream == 0.0 && l.stream.cold_stream_cooling == 0.0 &&
                    l.stream.mdot_stream == 0.0f,
                "no cold stream");
    TEST_ASSERT(isfinite(cooling) && cooling == hot_halo && l.stream.hot_halo_cooling == hot_halo,
                "the cooling mass is the finite hot-halo component");
    TEST_ASSERT(l.stream.no_halo == 1, "the locals record the missing halo mass");
  }

  cooling_tables_cleanup();
  return TEST_PASS;
}

/**
 * @test    test_hot_budget_times_in_gyr_per_h
 * @brief   The hot budget stores tcool and tff in Gyr/h, on both CGMrecipeOn paths
 *
 * Expected: tcool = float(float(Rvir) / float(Vvir) * UnitTime_in_s / 3.155e16) and
 * tff = float(sqrt(2) * that time * UnitTime_in_s / 3.155e16), the Gyr/h conversion written inline
 * with SEC_PER_GIGAYEAR as a literal; CoolingRate's mass-rate factor (* 1e10 * 3.155e16 /
 * UnitTime_in_s) gives a different value. The budget's locals keep the code-unit tcool for the
 * physics.
 */
int test_hot_budget_times_in_gyr_per_h(void) {
  struct Halo halo;
  struct GalaxyData gal;
  struct MimicSageHotCoolingLocals l;
  double cooling;
  TEST_ASSERT(load_cooling_tables() == 0, "the cooling tables must load");

  const double code_tcool = 0.1f / 200.0f;
  const float tcool_gyr_h = (float)(code_tcool * 3.08568e19 / 3.155e16);
  const float tff_gyr_h = (float)(sqrt(2.0) * code_tcool * 3.08568e19 / 3.155e16);
  const float tcool_mass_rate = (float)(code_tcool * 1.0e10 * 3.155e16 / 3.08568e19);
  TEST_ASSERT(tcool_gyr_h != tcool_mass_rate, "precondition: the two conversions differ");

  for (int cgm_recipe_on = 0; cgm_recipe_on <= 1; cgm_recipe_on++) {
    setup_stream_galaxy(&halo, &gal, 3.0);
    TEST_ASSERT(mimic_sage_hot_cooling_budget(&halo, &MimicConfig, TEST_CURRENT_SNAPSHOT, 1.0e-4,
                                              cgm_recipe_on, 6.0e11, &l, &cooling) == 0,
                "call succeeds");
    TEST_ASSERT(gal.tcool == tcool_gyr_h, "tcool is Rvir / Vvir in Gyr/h");
    TEST_ASSERT(gal.tff == tff_gyr_h, "tff is sqrt(2) Rvir / Vvir in Gyr/h");
    TEST_ASSERT(l.tcool == code_tcool, "the physics keeps the code-unit tcool");
  }

  cooling_tables_cleanup();
  return TEST_PASS;
}

/**
 * @test    test_hot_budget_rcool_ratio_reset_on_early_returns
 * @brief   The hot budget sets RcoolToRvir to -1 at entry, as SAGE26's cooling_recipe_hot does
 *
 * Expected, on both CGMrecipeOn paths, from a stale RcoolToRvir of -33: HotGas 0 takes the outer
 * guard and leaves -1 (tff untouched); unloaded cooling tables give lambda 0, the lambda <= 0 early
 * return, and leave -1; the loaded tables reach the tail and write float(rcool / float(Rvir)).
 */
int test_hot_budget_rcool_ratio_reset_on_early_returns(void) {
  struct Halo halo;
  struct GalaxyData gal;
  struct MimicSageHotCoolingLocals l;
  double cooling;

  for (int cgm_recipe_on = 0; cgm_recipe_on <= 1; cgm_recipe_on++) {
    const char *row = cgm_recipe_on ? "CGMrecipeOn 1" : "CGMrecipeOn 0";
    setup_stream_galaxy(&halo, &gal, 3.0);
    gal.HotGas = 0.0f;
    ROW_ASSERT(mimic_sage_hot_cooling_budget(&halo, &MimicConfig, TEST_CURRENT_SNAPSHOT, 1.0e-4,
                                             cgm_recipe_on, 6.0e11, &l, &cooling) == 0,
               row, "the outer guard returns 0");
    ROW_ASSERT(l.path == SAGE_COOLING_PATH_OUTER_GUARD, row, "precondition: the outer guard");
    ROW_ASSERT(gal.RcoolToRvir == -1.0f && gal.tff == -22.0f, row,
               "the outer guard leaves RcoolToRvir -1 and tff as it was");

    cooling_tables_cleanup(); /* unloaded tables return lambda 0 */
    setup_stream_galaxy(&halo, &gal, 3.0);
    ROW_ASSERT(mimic_sage_hot_cooling_budget(&halo, &MimicConfig, TEST_CURRENT_SNAPSHOT, 1.0e-4,
                                             cgm_recipe_on, 6.0e11, &l, &cooling) == 0,
               row, "the lambda return returns 0");
    ROW_ASSERT(l.path == SAGE_COOLING_PATH_LAMBDA && cooling == 0.0, row,
               "precondition: the lambda <= 0 early return");
    ROW_ASSERT(gal.RcoolToRvir == -1.0f, row, "the lambda <= 0 early return leaves RcoolToRvir -1");

    ROW_ASSERT(load_cooling_tables() == 0, row, "the cooling tables must load");
    setup_stream_galaxy(&halo, &gal, 3.0);
    ROW_ASSERT(mimic_sage_hot_cooling_budget(&halo, &MimicConfig, TEST_CURRENT_SNAPSHOT, 1.0e-4,
                                             cgm_recipe_on, 6.0e11, &l, &cooling) == 0,
               row, "the tail returns 0");
    ROW_ASSERT(l.path == SAGE_COOLING_PATH_TAIL, row, "precondition: the tail");
    ROW_ASSERT(gal.RcoolToRvir == (float)(l.rcool / 0.1f) && gal.RcoolToRvir > 0.0f, row,
               "the tail writes rcool over the float Rvir");
    cooling_tables_cleanup();
  }
  return TEST_PASS;
}

/**
 * @test    test_hot_budget_density_carries_one_h
 * @brief   rho_rcool carries SAGE26's factor 1/h, and the cooling radius and static cooling follow
 *
 * Expected, at Hubble_h 0.73 and 0.6774 with CGMrecipeOn 0: rho_rcool = x / tcool * (1.5 * 0.59) /
 * Hubble_h, rcool = sqrt((HotGas / (4 pi Rvir)) / rho_rcool), RcoolToRvir = float(rcool / Rvir)
 * and, with HotGas 0.01 putting rcool inside Rvir, the static branch's
 * (HotGas / Rvir) * (rcool / (2 tcool)) * dt, each written inline; rcool is sqrt(Hubble_h) times
 * the radius the density without the factor gives, which differs from it.
 */
int test_hot_budget_density_carries_one_h(void) {
  struct Halo halo;
  struct GalaxyData gal;
  struct MimicSageHotCoolingLocals l;
  double cooling;
  const double dt = 1.0e-4;
  const double hubble[2] = {0.73, 0.6774};
  TEST_ASSERT(load_cooling_tables() == 0, "the cooling tables must load");

  for (int k = 0; k < 2; k++) {
    setup_stream_galaxy(&halo, &gal, 3.0);
    MimicConfig.Hubble_h = hubble[k];
    gal.HotGas = 0.01f;
    gal.MetalsHotGas = 0.0001f;
    TEST_ASSERT(mimic_sage_hot_cooling_budget(&halo, &MimicConfig, TEST_CURRENT_SNAPSHOT, dt, 0,
                                              6.0e11, &l, &cooling) == 0,
                "call succeeds");

    /* SAGE26's cooling_recipe_hot, inline, from the literal inputs */
    const float rvir = 0.1f, vvir = 200.0f, hot = 0.01f;
    const double tcool = rvir / vvir;
    const double temp = 35.9 * vvir * vvir;
    const double lambda = get_metaldependent_cooling_rate(log10(temp), log10(0.0001f / hot));
    double x = PROTONMASS * BOLTZMANN * temp / lambda;
    x /= (MimicConfig.UnitDensity_in_cgs * MimicConfig.UnitTime_in_s);
    const double rho_rcool = x / tcool * (1.5 * 0.59) / hubble[k];
    const double rho0 = hot / (4 * M_PI * rvir);
    const double rcool = sqrt(rho0 / rho_rcool);
    const double rcool_without_h = sqrt(rho0 / (x / tcool * (1.5 * 0.59)));

    TEST_ASSERT(rcool != rcool_without_h && fabs(rcool / rcool_without_h - sqrt(hubble[k])) < 1e-12,
                "precondition: the factor 1/h scales rcool by sqrt(h)");
    TEST_ASSERT(l.path == SAGE_COOLING_PATH_TAIL && l.x == x, "the tail, with x");
    TEST_ASSERT(l.rcool == rcool, "rcool from rho_rcool with the factor 1/h");
    TEST_ASSERT(gal.RcoolToRvir == (float)(rcool / rvir), "RcoolToRvir is rcool over float Rvir");
    TEST_ASSERT(rcool < rvir && l.branch == MIMIC_SAGE_HOT_BRANCH_STATIC,
                "precondition: rcool inside Rvir takes the static branch");
    TEST_ASSERT(cooling == (hot / rvir) * (rcool / (2.0 * tcool)) * dt &&
                    l.cap == MIMIC_SAGE_CAP_NONE,
                "the static cooling mass from that rcool");
  }

  cooling_tables_cleanup();
  return TEST_PASS;
}

/** @brief A CGM-regime central for the CGM cooling tests */
static void setup_cgm_galaxy(struct Halo *halo, struct GalaxyData *gal) {
  memset(halo, 0, sizeof(*halo));
  memset(gal, 0, sizeof(*gal));
  MimicConfig.G = 43.007077856420629;
  MimicConfig.Hubble_h = 0.73;
  MimicConfig.UnitTime_in_s = 3.08568e19;
  MimicConfig.UnitDensity_in_cgs = 6.7698980144406312e-31;
  halo->galaxy = gal;
  halo->Mvir = 100.0;
  halo->Rvir = 0.1;
  halo->Vvir = 200.0;
  gal->CGMgas = 5.0f;
  gal->MetalsCGMgas = 0.05f;
  gal->tcool = -11.0f;
  gal->tff = -22.0f;
  gal->RcoolToRvir = -33.0f;
}

/** @brief SAGE26's bulk CGM cooling chain for setup_cgm_galaxy's literal inputs */
struct ExpectedCgmChain {
  double lambda, x, rho0, rho_eff, tcool, g_accel, tff, mass;
};

/** @brief The chain written inline with SAGE26's operand order; the tables must be loaded */
static struct ExpectedCgmChain expected_cgm_chain(const double dt, const double hubble_h) {
  const float mvir = 100.0f, rvir = 0.1f, vvir = 200.0f, cgm = 5.0f, zcgm = 0.05f;
  struct ExpectedCgmChain c;
  const double temp = 35.9 * vvir * vvir;
  c.lambda = get_metaldependent_cooling_rate(log10(temp), log10(zcgm / cgm));
  c.x = PROTONMASS * BOLTZMANN * temp / c.lambda;
  c.x /= (MimicConfig.UnitDensity_in_cgs * MimicConfig.UnitTime_in_s);
  const double alpha = 1.4, r0 = 0.1 * rvir, ratio = 10.0;
  const double I_M = (pow(ratio, 3.0 - alpha) - 1.0) / (3.0 - alpha);
  const double I_cool = (pow(ratio, 3.0 - 2.0 * alpha) - 1.0) / (3.0 - 2.0 * alpha);
  c.rho0 = cgm / (4.0 * M_PI * r0 * r0 * r0 * I_M);
  c.rho_eff = c.rho0 * (I_cool / I_M);
  c.tcool = (c.x / c.rho_eff) * (1.5 * 0.59) / hubble_h;
  c.g_accel = MimicConfig.G * mvir / (rvir * rvir);
  c.tff = sqrt(2.0 * rvir / c.g_accel);
  c.mass = (cgm / (c.tcool + c.tff)) * dt;
  return c;
}

/**
 * @test    test_cgm_cooling_profile_and_times
 * @brief   Bulk CGM cooling: SAGE26's Carr et al. profile chain written inline
 *
 * Expected: alpha 1.4, r0 = 0.1 Rvir, Rvir / r0 = 10, the integrals, rho0, rho_eff, tcool with
 * 1.5 * 0.59 / Hubble_h (Hubble_h 0.73), g_accel with the float Rvir * Rvir, tff, the Gyr/h
 * diagnostics and the uncapped mass equal the inline expressions; RcoolToRvir is not written.
 */
int test_cgm_cooling_profile_and_times(void) {
  struct Halo halo;
  struct GalaxyData gal;
  TEST_ASSERT(load_cooling_tables() == 0, "the cooling tables must load");
  setup_cgm_galaxy(&halo, &gal);
  const double dt = 1.0e-4;
  struct MimicSageCgmCoolingLocals l;
  const double cooling = mimic_sage_cgm_cooling_budget(&halo, &MimicConfig, dt, &l);

  const float cgm = 5.0f;
  const struct ExpectedCgmChain c = expected_cgm_chain(dt, 0.73);
  const double lambda = c.lambda, x = c.x, rho0 = c.rho0, rho_eff = c.rho_eff;
  const double tcool = c.tcool, g_accel = c.g_accel, tff = c.tff, mass = c.mass;

  TEST_ASSERT(l.entered == 1 && l.lambda_positive == 1 && l.lambda == lambda, "the guards pass");
  TEST_ASSERT(l.x == x && l.rho0 == rho0 && l.rho_eff == rho_eff, "x, rho0 and rho_eff");
  TEST_ASSERT(l.tcool == tcool && l.g_accel == g_accel && l.tff == tff, "tcool, g_accel and tff");
  TEST_ASSERT(gal.tcool == (float)(tcool * MimicConfig.UnitTime_in_s / SAGE_SEC_PER_GIGAYEAR) &&
                  gal.tff == (float)(tff * MimicConfig.UnitTime_in_s / SAGE_SEC_PER_GIGAYEAR),
              "the Gyr/h diagnostics");
  TEST_ASSERT(gal.RcoolToRvir == -33.0f, "RcoolToRvir is not written");
  TEST_ASSERT(mass < cgm && cooling == mass && l.cap == MIMIC_SAGE_CAP_NONE, "the uncapped mass");

  cooling_tables_cleanup();
  return TEST_PASS;
}

/**
 * @test    test_cgm_cooling_time_carries_one_h
 * @brief   The CGM tcool carries SAGE26's factor 1/h; tff does not, and the cooling follows
 *
 * Expected, at Hubble_h 0.73 and 0.6774: tcool = (x / rho_eff) * (1.5 * 0.59) / Hubble_h, the
 * stored float(tcool * UnitTime_in_s / 3.155e16) and the uncapped mass CGMgas / (tcool + tff) * dt,
 * from SAGE26's chain written inline; tcool * Hubble_h is the cooling time without the factor, and
 * tff = sqrt(2 Rvir / g_accel) is the same at both values.
 */
int test_cgm_cooling_time_carries_one_h(void) {
  struct Halo halo;
  struct GalaxyData gal;
  struct MimicSageCgmCoolingLocals l;
  const double dt = 1.0e-4;
  const double hubble[2] = {0.73, 0.6774};
  double tff_at[2];
  TEST_ASSERT(load_cooling_tables() == 0, "the cooling tables must load");

  for (int k = 0; k < 2; k++) {
    setup_cgm_galaxy(&halo, &gal);
    MimicConfig.Hubble_h = hubble[k];
    const double cooling = mimic_sage_cgm_cooling_budget(&halo, &MimicConfig, dt, &l);
    const struct ExpectedCgmChain c = expected_cgm_chain(dt, hubble[k]);
    const double tcool_without_h = (c.x / c.rho_eff) * (1.5 * 0.59);

    const double ratio = c.tcool * hubble[k] / tcool_without_h;
    TEST_ASSERT(c.tcool != tcool_without_h && fabs(ratio - 1.0) < 1e-12,
                "precondition: the factor 1/h is visible");
    TEST_ASSERT(l.tcool == c.tcool, "tcool with the factor 1/h");
    TEST_ASSERT(gal.tcool == (float)(c.tcool * 3.08568e19 / 3.155e16), "tcool stored in Gyr/h");
    TEST_ASSERT(l.tff == c.tff, "tff is sqrt(2 Rvir / g_accel)");
    TEST_ASSERT(cooling == (5.0f / (c.tcool + c.tff)) * dt && l.cap == MIMIC_SAGE_CAP_NONE,
                "the uncapped mass from that tcool");
    tff_at[k] = l.tff;
  }
  TEST_ASSERT(tff_at[0] == tff_at[1], "tff does not depend on Hubble_h");

  cooling_tables_cleanup();
  return TEST_PASS;
}

/**
 * @test    test_cgm_cooling_guard_cap_and_floor
 * @brief   The lambda > 0 guard, the cap to CGMgas and the floor at zero
 *
 * Expected: CGMgas and MetalsCGMgas +inf make the float metallicity inf / inf NaN, so lambda is
 * NaN and fails lambda > 0: nothing is written and the mass is 0; dt 10 makes the mass exceed
 * CGMgas, capped to it exactly; a negative dt makes it negative, floored at 0; Vvir 0 is not
 * entered and leaves the diagnostics.
 */
int test_cgm_cooling_guard_cap_and_floor(void) {
  struct Halo halo;
  struct GalaxyData gal;
  struct MimicSageCgmCoolingLocals l;
  TEST_ASSERT(load_cooling_tables() == 0, "the cooling tables must load");

  setup_cgm_galaxy(&halo, &gal);
  gal.CGMgas = INFINITY;
  gal.MetalsCGMgas = INFINITY;
  TEST_ASSERT(mimic_sage_cgm_cooling_budget(&halo, &MimicConfig, 1.0e-4, &l) == 0.0,
              "a NaN cooling function cools nothing");
  TEST_ASSERT(l.entered == 1 && l.lambda_positive == 0 && isnan(l.lambda), "lambda > 0 fails");
  TEST_ASSERT(gal.tcool == -11.0f && gal.tff == -22.0f, "the stale diagnostics survive");

  setup_cgm_galaxy(&halo, &gal);
  TEST_ASSERT(mimic_sage_cgm_cooling_budget(&halo, &MimicConfig, 10.0, &l) == (double)5.0f,
              "the mass is capped to CGMgas");
  TEST_ASSERT(l.cap == MIMIC_SAGE_CAP_RESERVOIR && l.cooling_precap > 5.0, "the cap binds");

  setup_cgm_galaxy(&halo, &gal);
  TEST_ASSERT(mimic_sage_cgm_cooling_budget(&halo, &MimicConfig, -1.0e-4, &l) == 0.0,
              "a negative mass is floored at 0");
  TEST_ASSERT(l.cap == MIMIC_SAGE_CAP_FLOOR && l.cooling_precap < 0.0, "the floor binds");

  setup_cgm_galaxy(&halo, &gal);
  halo.Vvir = 0.0;
  TEST_ASSERT(mimic_sage_cgm_cooling_budget(&halo, &MimicConfig, 1.0e-4, &l) == 0.0 &&
                  l.entered == 0 && gal.tcool == -11.0f,
              "Vvir 0 is not entered");

  cooling_tables_cleanup();
  return TEST_PASS;
}

/**
 * @test    test_cgm_cooling_orphan_guard
 * @brief   The CGM guard requires positive Mvir and Rvir: an orphan keeps its tcool and tff
 *
 * Expected: with CGM gas, Vvir 200 and Mvir 0 (an orphan), or Rvir 0, the recipe is not entered,
 * cools nothing and leaves the stale tcool -11 and tff -22 it held; the composed recipe still
 * writes CoolingRate 0 and leaves Cooling.
 */
int test_cgm_cooling_orphan_guard(void) {
  struct Halo halo;
  struct GalaxyData gal;
  struct MimicSageCgmCoolingLocals l;
  TEST_ASSERT(load_cooling_tables() == 0, "the cooling tables must load");

  for (int which = 0; which < 2; which++) {
    setup_cgm_galaxy(&halo, &gal);
    if (which == 0) {
      halo.Mvir = 0.0;
    } else {
      halo.Rvir = 0.0;
    }
    gal.Cooling = 2.0;
    gal.CoolingRate = -44.0f;
    const char *row = (which == 0) ? "Mvir 0" : "Rvir 0";
    ROW_ASSERT(mimic_sage_cooling_recipe_cgm(&halo, &MimicConfig, 1.0e-4, &l) == 0.0 &&
                   l.entered == 0 && l.lambda_positive == -1,
               row, "the recipe is not entered");
    ROW_ASSERT(gal.tcool == -11.0f && gal.tff == -22.0f, row, "tcool and tff keep their values");
    ROW_ASSERT(gal.Cooling == 2.0 && gal.CoolingRate == 0.0f, row, "no Cooling; CoolingRate 0");
  }

  cooling_tables_cleanup();
  return TEST_PASS;
}

/**
 * @test    test_cgm_recipe_composition_tail
 * @brief   mimic_sage_cooling_recipe_cgm: Cooling and CoolingRate, and no radio mode
 *
 * Expected: Cooling grows by 0.5 * m * Vvir^2 and CoolingRate is SAGE26's float rate of the mass;
 * a black hole of 0.5 (which Bondi accretion would grow), Rheat 0.05 (which would suppress the
 * mass by (1 - 0.05 / Rvir)), Heating and the radio-mode accretion outputs are left as they were;
 * on the NaN-lambda state Cooling is left and CoolingRate is written 0 (always).
 */
int test_cgm_recipe_composition_tail(void) {
  struct Halo halo;
  struct GalaxyData gal;
  struct MimicSageCgmCoolingLocals l;
  const double dt = 1.0e-4;
  TEST_ASSERT(load_cooling_tables() == 0, "the cooling tables must load");

  setup_cgm_galaxy(&halo, &gal);
  MimicConfig.UnitEnergy_in_cgs = 1.989e53;
  gal.Cooling = 2.0;
  gal.Heating = 3.0;
  gal.CoolingRate = -44.0f;
  gal.BlackHoleMass = 0.5f;
  gal.Rheat = 0.05f;
  gal.RadioModeBHaccretionMass = 1.0e-3f;
  gal.RadioModeBHaccretionMassUncapped = 2.0e-3f;
  const double ret = mimic_sage_cooling_recipe_cgm(&halo, &MimicConfig, dt, &l);
  const double m = expected_cgm_chain(dt, 0.73).mass; /* below CGMgas: no cap */
  TEST_ASSERT(ret == m, "the composed recipe returns SAGE26's unsuppressed mass");
  const float vvir = 200.0f;
  TEST_ASSERT(m > 0.0 && gal.Cooling == 2.0 + 0.5 * m * vvir * vvir, "Cooling accumulates");
  TEST_ASSERT(gal.CoolingRate == (float)((m / dt) * 1.0e10 * 3.155e16 / 3.08568e19), "CoolingRate");
  TEST_ASSERT(gal.BlackHoleMass == 0.5f && gal.Rheat == 0.05f && gal.Heating == 3.0,
              "no radio mode: the black hole, Rheat and Heating are untouched");
  TEST_ASSERT(gal.RadioModeBHaccretionMass == 1.0e-3f &&
                  gal.RadioModeBHaccretionMassUncapped == 2.0e-3f,
              "no radio-mode accretion is booked");
  TEST_ASSERT(gal.CGMgas == 5.0f && gal.MetalsCGMgas == 0.05f,
              "the recipe draws nothing from the CGM pair (the application does)");

  setup_cgm_galaxy(&halo, &gal);
  gal.CGMgas = INFINITY;
  gal.MetalsCGMgas = INFINITY;
  gal.Cooling = 2.0;
  gal.CoolingRate = -44.0f;
  TEST_ASSERT(mimic_sage_cooling_recipe_cgm(&halo, &MimicConfig, dt, &l) == 0.0, "no mass");
  TEST_ASSERT(gal.Cooling == 2.0 && gal.CoolingRate == 0.0f,
              "CoolingRate is written 0 even when lambda fails");

  cooling_tables_cleanup();
  return TEST_PASS;
}

/**
 * @test    test_cgm_gas_density_profile_and_zeros
 * @brief   mimic_sage_cgm_gas_density: SAGE26's Carr et al. profile and its zero returns
 *
 * Expected, worked by hand at 34 digits for Rvir 0.5 and CGMgas 2.5 (both exact floats), so
 * r0 = 0.05: I_M = (10^1.6 - 1) / 1.6 = 24.2566981595935781731 and
 * rho0 = 2.5 / (4 pi 0.05^3 I_M) = 65.6127812799406918176. The density is rho0 at r = 0, 0.03 and
 * r0; rho0 4^-1.4 = 9.42116174038101571726 at r = 0.2; rho0 10^-1.4 = 2.61209187075026606412 at
 * r = Rvir; and 0 one double beyond Rvir, at CGMgas 0 and -1, and at Rvir 0 (with r = 0, where
 * the profile would divide by r0 = 0) and -1. The tolerance, 1e-14 relative, is a few roundings
 * of the double chain and its two pow calls.
 */
int test_cgm_gas_density_profile_and_zeros(void) {
  const double rho0 = 65.6127812799406918176;
  const struct {
    double r;
    float rvir, cgm_gas;
    double by_hand;
  } rows[] = {
      {0.0, 0.5f, 2.5f, rho0},
      {0.03, 0.5f, 2.5f, rho0},
      {0.05, 0.5f, 2.5f, rho0},
      {0.2, 0.5f, 2.5f, 9.42116174038101571726},
      {0.5, 0.5f, 2.5f, 2.61209187075026606412},
      {nextafter(0.5, 1.0), 0.5f, 2.5f, 0.0},
      {0.2, 0.5f, 0.0f, 0.0},
      {0.2, 0.5f, -1.0f, 0.0},
      {0.0, 0.0f, 2.5f, 0.0},
      {0.2, -1.0f, 2.5f, 0.0},
  };
  for (size_t k = 0; k < sizeof(rows) / sizeof(rows[0]); k++) {
    const double rho = mimic_sage_cgm_gas_density(rows[k].r, rows[k].rvir, rows[k].cgm_gas);
    char msg[128];
    snprintf(msg, sizeof(msg), "row %zu: r %.17g, Rvir %g, CGMgas %g", k, rows[k].r,
             (double)rows[k].rvir, (double)rows[k].cgm_gas);
    if (rows[k].by_hand == 0.0) {
      TEST_ASSERT(rho == 0.0, msg);
    } else {
      TEST_ASSERT(fabs(rho - rows[k].by_hand) <= 1.0e-14 * rows[k].by_hand, msg);
    }
  }
  return TEST_PASS;
}

/**
 * @test    test_cooling_rate_in_msun_per_gyr
 * @brief   CoolingRate is SAGE26's cooling_rate_msun_per_gyr: no factor of h
 *
 * Expected: float((m / dt) * 1e10 * 3.155e16 / UnitTime_in_s), the same at Hubble_h 0.73 and
 * 0.6774, and not the expression with a further / Hubble_h; 0 for dt 0 and a negative dt.
 */
int test_cooling_rate_in_msun_per_gyr(void) {
  struct MimicConfig params;
  memset(&params, 0, sizeof(params));
  params.UnitTime_in_s = 3.08568e19;
  const double m = 0.0123, dt = 2.5e-4;
  const float expected = (float)((m / dt) * 1.0e10 * 3.155e16 / 3.08568e19);
  const float over_h = (float)((m / dt) * 1.0e10 / 0.73 * 3.155e16 / 3.08568e19);
  TEST_ASSERT(expected != over_h, "precondition: a factor 1/h is visible");
  params.Hubble_h = 0.73;
  TEST_ASSERT(mimic_sage_cooling_rate(m, dt, &params) == expected, "Msun/Gyr at h 0.73");
  params.Hubble_h = 0.6774;
  TEST_ASSERT(mimic_sage_cooling_rate(m, dt, &params) == expected, "the same at h 0.6774");
  TEST_ASSERT(mimic_sage_cooling_rate(m, 0.0, &params) == 0.0f &&
                  mimic_sage_cooling_rate(m, -dt, &params) == 0.0f,
              "0 for a non-positive dt");
  return TEST_PASS;
}

/**
 * @test    test_bondi_rate_carries_one_h
 * @brief   The Bondi rate is SAGE26's (2.5 pi G) (0.375 * 0.6 x / Hubble_h) BlackHoleMass eff
 *
 * At G 43.007077856420629, x 1e-3 and a black hole of 0.01, two pairs whose h and efficiency do
 * not cancel: Hubble_h 0.6774 with the efficiency 0.0584, and Hubble_h 0.73 with 0.08. The rate
 * worked by hand in 40-digit decimal arithmetic is 6.552092038594968e-5 and 8.328743004211355e-5;
 * without the division it would be 4.438387146944231e-5 and 6.079982393074289e-5. At the pair
 * Hubble_h 0.73 with 0.0584 = 0.08 * 0.73 the division cancels: the rate is the undivided rate at
 * 0.08, 6.079982393074289e-5, to rounding.
 *
 * Expected: the helper equals SAGE26's expression written inline, operand for operand, bit for
 * bit; it is within 4e-16 relative of the hand-worked value and differs from the undivided rate by
 * the factor 1/h; at the cancelling pair it is within 4e-16 relative of the undivided rate at 0.08.
 */
int test_bondi_rate_carries_one_h(void) {
  struct MimicConfig params;
  memset(&params, 0, sizeof(params));
  params.G = 43.007077856420629;
  const double x = 1.0e-3, bh = 0.01;
  static const struct {
    double hubble_h;
    double efficiency;
    double by_hand;   /**< the rate worked in 40-digit decimal arithmetic */
    double undivided; /**< the same without the division by Hubble_h */
  } rows[] = {
      {0.6774, 0.0584, 6.552092038594968e-5, 4.438387146944231e-5},
      {0.73, 0.08, 8.328743004211355e-5, 6.079982393074289e-5},
  };
  for (size_t k = 0; k < sizeof(rows) / sizeof(rows[0]); k++) {
    params.Hubble_h = rows[k].hubble_h;
    const double rate = mimic_sage_agn_rate_bondi(bh, x, rows[k].efficiency, &params);
    const double inline_rate = (2.5 * M_PI * 43.007077856420629) *
                               (0.375 * 0.6 * x / rows[k].hubble_h) * bh * rows[k].efficiency;
    TEST_ASSERT(rate == inline_rate, "the rate is SAGE26's expression, operand for operand");
    TEST_ASSERT(fabs(rate - rows[k].by_hand) <= 4.0e-16 * rows[k].by_hand,
                "the rate is the hand-worked value");
    TEST_ASSERT(fabs(rate - rows[k].undivided) > 0.3 * rows[k].undivided,
                "precondition: the division is visible at this pair");
    TEST_ASSERT(fabs(rate * rows[k].hubble_h - rows[k].undivided) <= 4.0e-16 * rows[k].undivided,
                "the rate is the undivided rate times 1/h");
  }

  params.Hubble_h = 0.73;
  const double cancelled = mimic_sage_agn_rate_bondi(bh, x, 0.0584, &params);
  const double undivided_008 = (2.5 * M_PI * 43.007077856420629) * (0.375 * 0.6 * x) * bh * 0.08;
  TEST_ASSERT(fabs(cancelled - undivided_008) <= 4.0e-16 * undivided_008,
              "at Hubble_h 0.73 the efficiency 0.0584 cancels the division to rounding");
  return TEST_PASS;
}

/** @brief A hot-regime central for the radio-mode AGN tests (Millennium units, Bondi accretion) */
static void setup_agn_galaxy(struct Halo *halo, struct GalaxyData *gal) {
  memset(halo, 0, sizeof(*halo));
  memset(gal, 0, sizeof(*gal));
  MimicConfig.G = 43.007077856420629;
  MimicConfig.Hubble_h = 0.73;
  MimicConfig.UnitTime_in_s = 3.08568e19;
  MimicConfig.UnitEnergy_in_cgs = 1.989e53;
  halo->galaxy = gal;
  halo->Mvir = 100.0;
  halo->Rvir = 0.1;
  halo->Vvir = 200.0;
  gal->HotGas = 10.0f;
  gal->MetalsHotGas = 0.1f;
  gal->BlackHoleMass = 1.0f;
  gal->Rheat = 0.0f;
}

/** @brief agn_accretion_compute's Bondi chain, inline: the accretion before the heating cap */
static double expected_uncapped_accretion(const double bh, const double x, const double dt,
                                          const double reservoir) {
  double rate = (2.5 * M_PI * 43.007077856420629) * (0.375 * 0.6 * x / 0.73) * bh * 0.08;
  const double edd = (1.3e38 * bh * 1e10 / 0.73) / (1.989e53 / 3.08568e19) / (0.1 * 9.0e10);
  if (rate > edd)
    rate = edd;
  double accreted = rate * dt;
  if (accreted > reservoir)
    accreted = reservoir;
  return accreted;
}

/**
 * @test    test_hot_agn_rheat_ratchets_past_rvir
 * @brief   With rcool > Rvir the ratchet raises Rheat above Rvir: there is no Rvir cap
 *
 * A black hole of 1 with x 1 accretes enough that its heating, (1.34e5 / 200)^2 times the
 * accretion, exceeds the cooling mass m 0.5, so the heating cap sets the heating to m and the
 * ratchet sets Rheat = (m / m) * rcool = rcool = 0.5, five times Rvir 0.1, with CGMrecipeOn 1
 * and 0. A galaxy without hot gas and Rheat 0.3 above Rvir keeps 0.3.
 *
 * Expected: Rheat 0.5 (float) and ratchet_raised; 0.3 kept without hot gas.
 */
int test_hot_agn_rheat_ratchets_past_rvir(void) {
  struct Halo halo;
  struct GalaxyData gal;
  struct MimicSageAgnLocals al;
  const double m = 0.5, rcool = 0.5, dt = 1.0e-4;
  const double coeff = (1.34e5 / 200.0) * (1.34e5 / 200.0);
  TEST_ASSERT(coeff * expected_uncapped_accretion(1.0, 1.0, dt, 10.0) > m,
              "precondition: the heating cap binds");

  for (int cgm_recipe_on = 0; cgm_recipe_on <= 1; cgm_recipe_on++) {
    setup_agn_galaxy(&halo, &gal);
    const double ret = mimic_sage_do_agn_heating_hot(&halo, &MimicConfig, 2, 0.08, cgm_recipe_on,
                                                     dt, m, 1.0, rcool, &al);
    TEST_ASSERT(ret == m && al.heating == m, "unsuppressed, and the heating capped to the mass");
    TEST_ASSERT(al.ratchet_raised == 1 && gal.Rheat == (float)rcool,
                "the ratchet raises Rheat to rcool");
    TEST_ASSERT(gal.Rheat > (float)halo.Rvir, "Rheat exceeds Rvir");
  }

  setup_agn_galaxy(&halo, &gal);
  gal.HotGas = 0.0f;
  gal.Rheat = 0.3f;
  (void)mimic_sage_do_agn_heating_hot(&halo, &MimicConfig, 2, 0.08, 1, dt, m, 1.0, rcool, &al);
  TEST_ASSERT(al.reservoir_positive == 0 && gal.Rheat == 0.3f,
              "without hot gas Rheat above Rvir is kept");
  return TEST_PASS;
}

/**
 * @test    test_hot_agn_radio_accretion_outputs
 * @brief   RadioModeBHaccretionMass gains the accretion after the heating cap, and
 *          RadioModeBHaccretionMassUncapped the accretion before it
 *
 * With the heating cap binding (as in test_hot_agn_rheat_ratchets_past_rvir) the accretion falls
 * from the Bondi value, Eddington- and reservoir-capped, to m / AGNcoeff; both outputs start
 * non-zero, so the accumulation is visible. With a black hole of 1e-6 nothing caps the accretion
 * and the two gain the same mass.
 *
 * Expected: the first gains m / AGNcoeff (the black hole's growth), the second the inline Bondi
 * value, and the two differ; equal gains without the cap; nothing gained without hot gas.
 */
int test_hot_agn_radio_accretion_outputs(void) {
  struct Halo halo;
  struct GalaxyData gal;
  struct MimicSageAgnLocals al;
  const double m = 0.5, rcool = 0.5, dt = 1.0e-4;
  const double coeff = (1.34e5 / 200.0) * (1.34e5 / 200.0);

  setup_agn_galaxy(&halo, &gal);
  gal.RadioModeBHaccretionMass = 1.0e-3f;
  gal.RadioModeBHaccretionMassUncapped = 2.0e-3f;
  (void)mimic_sage_do_agn_heating_hot(&halo, &MimicConfig, 2, 0.08, 1, dt, m, 1.0, rcool, &al);
  const double uncapped = expected_uncapped_accretion(1.0, 1.0, dt, 10.0);
  const double capped = m / coeff;
  TEST_ASSERT(capped < uncapped, "precondition: the heating cap lowers the accretion");
  float expected_capped = 1.0e-3f, expected_uncapped = 2.0e-3f, expected_bh = 1.0f;
  expected_capped += capped;
  expected_uncapped += uncapped;
  expected_bh += capped;
  TEST_ASSERT(al.accreted == capped && al.uncapped == uncapped, "the locals");
  TEST_ASSERT(gal.RadioModeBHaccretionMass == expected_capped,
              "RadioModeBHaccretionMass gains the accretion after the heating cap");
  TEST_ASSERT(gal.RadioModeBHaccretionMassUncapped == expected_uncapped,
              "RadioModeBHaccretionMassUncapped gains the accretion before the heating cap");
  TEST_ASSERT(gal.RadioModeBHaccretionMass != gal.RadioModeBHaccretionMassUncapped,
              "the capped accretion gives different values");
  TEST_ASSERT(gal.BlackHoleMass == expected_bh, "the black hole grows by the capped accretion");

  setup_agn_galaxy(&halo, &gal);
  gal.BlackHoleMass = 1.0e-6f;
  (void)mimic_sage_do_agn_heating_hot(&halo, &MimicConfig, 2, 0.08, 1, dt, m, 1.0, rcool, &al);
  const double small = expected_uncapped_accretion((double)1.0e-6f, 1.0, dt, 10.0);
  TEST_ASSERT(coeff * small < m, "precondition: no heating cap");
  TEST_ASSERT(gal.RadioModeBHaccretionMass == (float)small &&
                  gal.RadioModeBHaccretionMassUncapped == (float)small,
              "without the cap both gain the same accretion");

  setup_agn_galaxy(&halo, &gal);
  gal.HotGas = 0.0f;
  (void)mimic_sage_do_agn_heating_hot(&halo, &MimicConfig, 2, 0.08, 1, dt, m, 1.0, rcool, &al);
  TEST_ASSERT(gal.RadioModeBHaccretionMass == 0.0f && gal.RadioModeBHaccretionMassUncapped == 0.0f,
              "no hot gas, no accretion booked");
  return TEST_PASS;
}

/**
 * @test    test_hot_recipe_stream_rates_applied
 * @brief   The cold-stream mdot rates are scaled to the applied rate after the cap and the AGN
 *
 * The stream galaxy at z = 3 with a substep long enough that the pre-cap mass, cold + hot_halo,
 * exceeds HotGas 10, and Rheat half the recipe's rcool, so the AGN suppression keeps half the
 * capped mass. SAGE26 multiplies each float rate by coolingGas / uncapped_cooling, both in
 * double, and stores the float.
 *
 * Expected: the returned mass (1 - Rheat / rcool) * HotGas; mdot_cool =
 * float(float(hot_halo / dt) * applied) and mdot_stream = float(float(cold / dt) * applied), with
 * applied = that mass / (cold + hot_halo), below their pre-cap floats. With CGMrecipeOn 0 and dense
 * hot gas (rcool > Rvir, the rapid branch) both rates stay 0.
 */
int test_hot_recipe_stream_rates_applied(void) {
  struct Halo halo;
  struct GalaxyData gal;
  struct MimicSageHotCoolingLocals l;
  struct MimicSageAgnLocals al;
  double cooling;
  TEST_ASSERT(load_cooling_tables() == 0, "the cooling tables must load");

  /* The budget alone gives the stream components and rcool for a 1e-4 substep */
  setup_stream_galaxy(&halo, &gal, 3.0);
  TEST_ASSERT(mimic_sage_hot_cooling_budget(&halo, &MimicConfig, TEST_CURRENT_SNAPSHOT, 1.0e-4, 1,
                                            6.0e11, &l, &cooling) == 0,
              "the budget succeeds");
  const double dt = 1.0e-4 * 2.0 * 10.0 / cooling; /* twice the substep that would empty HotGas */
  const float rheat = (float)(0.5 * l.rcool);

  setup_stream_galaxy(&halo, &gal, 3.0);
  MimicConfig.G = 43.007077856420629;
  MimicConfig.UnitEnergy_in_cgs = 1.989e53;
  gal.BlackHoleMass = 1.0e-6f;
  gal.Rheat = rheat;
  const struct MimicSageAgnConfig agn = {2, 0.08};
  TEST_ASSERT(mimic_sage_cooling_recipe_hot(&halo, &MimicConfig, TEST_CURRENT_SNAPSHOT, &agn, 1,
                                            6.0e11, dt, &l, &al, &cooling) == 0,
              "the recipe succeeds");
  TEST_ASSERT(l.branch == MIMIC_SAGE_HOT_BRANCH_STREAMS && l.cap == MIMIC_SAGE_CAP_RESERVOIR &&
                  al.suppressed == 1,
              "precondition: the streams, the reservoir cap and the AGN suppression");
  const double cold = l.stream.cold_stream_cooling, hot_halo = l.stream.hot_halo_cooling;
  const double uncapped = cold + hot_halo;
  const double applied_mass = (1.0 - rheat / l.rcool) * (double)10.0f;
  TEST_ASSERT(uncapped > 10.0 && cooling == applied_mass, "the capped, suppressed mass");
  const double applied = applied_mass / uncapped;
  const float precap_cool = (float)(hot_halo / dt), precap_stream = (float)(cold / dt);
  TEST_ASSERT(l.stream.mdot_cool == (float)(precap_cool * applied) &&
                  l.stream.mdot_stream == (float)(precap_stream * applied),
              "the mdot rates are SAGE26's applied rates");
  TEST_ASSERT(l.stream.mdot_cool < precap_cool && l.stream.mdot_stream < precap_stream,
              "the applied rates are below the pre-cap rates");

  setup_stream_galaxy(&halo, &gal, 3.0);
  gal.HotGas = 1.0e4f;
  gal.MetalsHotGas = 1.0e2f;
  const struct MimicSageAgnConfig no_agn = {0, 0.0};
  TEST_ASSERT(mimic_sage_cooling_recipe_hot(&halo, &MimicConfig, TEST_CURRENT_SNAPSHOT, &no_agn, 0,
                                            0.0, 1.0e-4, &l, &al, &cooling) == 0,
              "the CGMrecipeOn 0 recipe succeeds");
  TEST_ASSERT(l.branch == MIMIC_SAGE_HOT_BRANCH_RAPID && cooling > 0.0,
              "precondition: the rapid branch cools");
  TEST_ASSERT(l.stream.mdot_cool == 0.0f && l.stream.mdot_stream == 0.0f,
              "the rapid branch leaves both rates 0");

  cooling_tables_cleanup();
  return TEST_PASS;
}

/** @brief Main test runner: executes all sage_cooling_physics unit tests */
int main(void) {
  printf("%s", BLUE);
  printf("============================================================\n");
  printf("Test Suite: sage_cooling_physics shared helpers\n");
  printf("============================================================\n");
  printf("%s\n", NC);

  TEST_RUN(test_clustering_table_grid_points);
  TEST_RUN(test_clustering_table_between_and_clamps);
  TEST_RUN(test_clustering_table_cosmology_boundary);
  TEST_RUN(test_clustering_omega_tabulated);
  TEST_RUN(test_streams_sigmoid_from_current_snapshot);
  TEST_RUN(test_streams_cutoff_equality);
  TEST_RUN(test_streams_exponent_clamps_and_nonpositive_ratio);
  TEST_RUN(test_streams_refuse_snapshot_outside_table);
  TEST_RUN(test_streams_none_without_halo_mass);
  TEST_RUN(test_hot_budget_times_in_gyr_per_h);
  TEST_RUN(test_hot_budget_rcool_ratio_reset_on_early_returns);
  TEST_RUN(test_hot_budget_density_carries_one_h);
  TEST_RUN(test_cgm_cooling_profile_and_times);
  TEST_RUN(test_cgm_cooling_time_carries_one_h);
  TEST_RUN(test_cgm_cooling_guard_cap_and_floor);
  TEST_RUN(test_cgm_cooling_orphan_guard);
  TEST_RUN(test_cgm_recipe_composition_tail);
  TEST_RUN(test_cgm_gas_density_profile_and_zeros);
  TEST_RUN(test_cooling_rate_in_msun_per_gyr);
  TEST_RUN(test_bondi_rate_carries_one_h);
  TEST_RUN(test_hot_agn_rheat_ratchets_past_rvir);
  TEST_RUN(test_hot_agn_radio_accretion_outputs);
  TEST_RUN(test_hot_recipe_stream_rates_applied);

  TEST_SUMMARY();
  return TEST_RESULT();
}
