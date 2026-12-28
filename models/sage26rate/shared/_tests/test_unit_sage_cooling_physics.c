/**
 * @file    test_unit_sage_cooling_physics.c
 * @brief   Unit tests of the cold streams and of the CGM's density (shared/sage_cooling_physics.h)
 *
 * Every expectation is derived independently of the helper under test: a literal chosen so the
 * result is exact, SAGE26's expression written inline with its operand order, or a value worked out
 * by hand.
 *
 * - test_clustering_table_grid_points: every grid point returns SAGE26's literal entry, both tables
 * - test_clustering_table_between_and_clamps: the fused interpolation, the z clamps and the
 *   iz clamp
 * - test_clustering_table_cosmology_boundary: the Uchuu table window edges, one double either side
 * - test_clustering_omega_tabulated: the predicate is true near 0.25 or 0.3089 and false otherwise
 * - test_stream_fraction_values: the fraction at hand-worked masses and redshifts, for both tables
 * - test_stream_fraction_cutoff: the streams stop above the shock mass where three clustering
 *   masses reach it, and neither condition alone stops them
 * - test_stream_fraction_cutoff_equalities: a halo at the shock mass has streams, and three
 *   clustering masses equal to the shock mass stop them, to the neighbouring doubles
 * - test_stream_fraction_extremes: from 0 to 1 and finite at every extreme, 0 without a halo
 * - test_cgm_gas_density_profile_and_zeros: the CGM density inside r0, on the power law up to
 *   Rvir, and 0 beyond Rvir or with CGMgas or Rvir not positive
 * - test_cgm_effective_density: the hand-worked value, and the profile's own integrals
 */

#include "../../../../tests/framework/test_framework.h"
#include "include/globals.h"
#include "include/types.h"
#include "util/error.h"

#include <math.h>
#include <stdio.h>
#include <string.h>

#include "shared/sage_cooling_physics.h"

/* Test statistics (required for TEST_RUN macro) */
static int passed = 0;
static int failed = 0;

/* SAGE26's literal clustering tables, copied independently of the package */
static const double TEST_MSTAR_MILL[31] = {
    12.8964, 12.2501, 11.5685, 10.9046, 10.2717, 9.6699, 9.0969, 8.5486, 8.0214, 7.5126, 7.0206,
    6.5435,  6.0794,  5.6266,  5.1842,  4.7514,  4.3276, 3.9122, 3.5045, 3.1039, 2.7098, 2.3217,
    1.9393,  1.5626,  1.1912,  1.0000,  1.0000,  1.0000, 1.0000, 1.0000, 1.0000};
static const double TEST_MSTAR_UCHUU[31] = {
    12.8028, 12.0672, 11.3101, 10.5795, 9.8831, 9.2194, 8.5834, 7.9701, 7.3764, 6.8002, 6.2389,
    5.6901,  5.1521,  4.6241,  4.1054,  3.5950, 3.0915, 2.5943, 2.1027, 1.6166, 1.1359, 1.0000,
    1.0000,  1.0000,  1.0000,  1.0000,  1.0000, 1.0000, 1.0000, 1.0000, 1.0000};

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

/** The fraction at the shipped shock mass, 6e11 Msun, unless another is given */
static double stream_fraction(double mvir, double z, double mshock, double omega, double h) {
  memset(&MimicConfig, 0, sizeof(MimicConfig));
  MimicConfig.Omega = omega;
  MimicConfig.Hubble_h = h;
  return mimic_sage_cold_stream_fraction(mvir, z, mshock, &MimicConfig);
}

/**
 * @test    test_stream_fraction_values
 * @brief   f_s = 1 / (1 + q^(1/0.15)) with q = (3 M_star / Mvir)^(2/3) (Mvir / M_shock)^(4/3)
 *
 * Worked by hand in 40 digits, M_shock = 6e11 * h / 1e10. At h = 0.73 and Omega = 0.25, M_shock is
 * 43.8 and 3 M_star is 17.5810 at z = 1.5 (log M_star = 10.9046), 81.0857 at z = 1 and 0.273744 at
 * z = 3.
 */
int test_stream_fraction_values(void) {
  static const struct {
    double mvir, z, omega, h, by_hand;
  } rows[] = {
      {100.0, 1.5, 0.25, 0.73, 0.5957769898884987},
      {40.0, 1.0, 0.25, 0.73, 0.08835739469094571},
      {20.0, 1.0, 0.25, 0.73, 0.6784801622425036},
      {150.0, 1.5, 0.25, 0.73, 0.1955775706908208},
      {100.0, 3.0, 0.25, 0.73, 0.9999999937293136},
      {100.0, 1.5, 0.3089, 0.6774, 0.9671535061776082},
  };
  for (size_t i = 0; i < sizeof(rows) / sizeof(rows[0]); i++) {
    char msg[96];
    snprintf(msg, sizeof(msg), "Mvir %g at z = %g, Omega %g", rows[i].mvir, rows[i].z,
             rows[i].omega);
    const double f = stream_fraction(rows[i].mvir, rows[i].z, 6.0e11, rows[i].omega, rows[i].h);
    TEST_ASSERT(fabs(f - rows[i].by_hand) <= 1e-12 * rows[i].by_hand, msg);
  }
  return TEST_PASS;
}

/**
 * @test    test_stream_fraction_cutoff
 * @brief   No streams where Mvir > M_shock and 3 M_star >= M_shock
 *
 * At z = 1 three clustering masses are 81.0857, above M_shock = 43.8: a halo just above 43.8 has no
 * streams and one just below has them. With the shock mass 1.2e12 Msun, 87.6, the clustering mass
 * no longer reaches it and a halo of 100 has streams again.
 */
int test_stream_fraction_cutoff(void) {
  TEST_ASSERT(stream_fraction(43.8 * (1.0 + 1e-9), 1.0, 6.0e11, 0.25, 0.73) == 0.0,
              "just above the shock mass there are no streams");
  TEST_ASSERT(stream_fraction(43.8 * (1.0 - 1e-9), 1.0, 6.0e11, 0.25, 0.73) > 0.01,
              "just below it there are");
  TEST_ASSERT(stream_fraction(100.0, 1.0, 6.0e11, 0.25, 0.73) == 0.0,
              "three clustering masses above the shock mass stop them");
  TEST_ASSERT(stream_fraction(100.0, 1.0, 1.2e12, 0.25, 0.73) > 0.1,
              "three clustering masses below it do not");
  return TEST_PASS;
}

/**
 * @test    test_stream_fraction_cutoff_equalities
 * @brief   Mvir > M_shock is false at equality and 3 M_star >= M_shock is true, to one double
 *
 * Masses are formed as mass * h / 1e10. The shock mass 6.25e11 Msun at h = 0.73 is then exactly
 * 45.625, and mass * (h / 1e10) would give the double below it. At z = 15 the clustering mass is
 * 10 Msun, so at h = 0.7 three of them equal the shock mass one double below 30 Msun, and not that
 * of 30 Msun, where the other order would find them equal.
 */
int test_stream_fraction_cutoff_equalities(void) {
  static const double h = 0.73, shock = 45.625;
  TEST_ASSERT(6.25e11 * h / 1.0e10 == shock, "the shock mass is 45.625");
  TEST_ASSERT(6.25e11 * (h / 1.0e10) < shock, "the other order gives less");
  TEST_ASSERT(stream_fraction(nextafter(shock, 0.0), 1.0, 6.25e11, 0.25, h) > 0.01,
              "one double below the shock mass there are streams");
  TEST_ASSERT(stream_fraction(shock, 1.0, 6.25e11, 0.25, h) > 0.01, "at the shock mass too");
  TEST_ASSERT(stream_fraction(nextafter(shock, 100.0), 1.0, 6.25e11, 0.25, h) == 0.0,
              "one double above it there are none");

  static const double low_h = 0.7;
  const double three_clustering = 3.0 * (10.0 * low_h / 1.0e10);
  const double equal = nextafter(30.0, 0.0);
  TEST_ASSERT(equal * low_h / 1.0e10 == three_clustering, "three clustering masses equal this one");
  TEST_ASSERT(30.0 * low_h / 1.0e10 == nextafter(three_clustering, 1.0), "and 30 Msun is next");
  TEST_ASSERT(nextafter(equal, 0.0) * low_h / 1.0e10 < three_clustering, "the next below is less");

  /* A halo one or two doubles above each shock mass, where the fraction would be 1/2 */
  const double halo = nextafter(nextafter(three_clustering, 1.0), 1.0);
  TEST_ASSERT(stream_fraction(halo, 15.0, nextafter(equal, 0.0), 0.25, low_h) == 0.0,
              "three clustering masses above the shock mass stop the streams");
  TEST_ASSERT(stream_fraction(halo, 15.0, equal, 0.25, low_h) == 0.0, "so do they at equality");
  TEST_ASSERT(fabs(stream_fraction(halo, 15.0, 30.0, 0.25, low_h) - 0.5) < 1e-12,
              "one double below it they do not");
  return TEST_PASS;
}

/** @test A fraction from 0 to 1 at every extreme of halo mass, shock mass and redshift */
int test_stream_fraction_extremes(void) {
  static const double masses[] = {1e-30, 1e-3, 1.0, 1e6};
  static const double shocks[] = {1e-25, 6e11, 1e50, 1e300};
  static const double redshifts[] = {0.0, 3.0, 127.0};
  for (int n = 0; n < 4 * 4 * 3; n++) {
    const double f =
        stream_fraction(masses[n % 4], redshifts[n / 16], shocks[(n / 4) % 4], 0.25, 0.73);
    TEST_ASSERT(isfinite(f) && f >= 0.0 && f <= 1.0, "a fraction from 0 to 1");
  }
  TEST_ASSERT(stream_fraction(1.0, 3.0, 1e300, 0.25, 0.73) == 1.0,
              "far below the shock mass all the gas streams in");
  TEST_ASSERT(stream_fraction(0.0, 3.0, 6e11, 0.25, 0.73) == 0.0 &&
                  stream_fraction(-1.0, 3.0, 6e11, 0.25, 0.73) == 0.0,
              "without halo mass there are no streams");
  return TEST_PASS;
}

/**
 * @test    test_cgm_gas_density_profile_and_zeros
 * @brief   mimic_sage_cgm_gas_density: SAGE26's Carr et al. profile and its zero returns
 *
 * Expected, worked by hand at 34 digits for Rvir 0.5 and CGMgas 2.5 (both exact in binary), so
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
    float rvir;
    double cgm_gas;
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
 * @test    test_cgm_effective_density
 * @brief   rho_eff = rho0 I_cool / I_M, the mean density weighted by mass
 *
 * By hand for Rvir 0.5 and CGMgas 2.5: rho0 = 65.6127812799, I_M = 24.2566981596 and
 * I_cool = (10^0.2 - 1) / 0.2 = 2.92446596231, so rho_eff = 7.91048906504. It is also the integral
 * of rho^2 over that of rho for the profile mimic_sage_cgm_gas_density() gives, here summed over
 * shells from 0.1 Rvir to Rvir by the midpoint rule in log r. It is proportional to CGMgas.
 */
int test_cgm_effective_density(void) {
  const double rho_eff = mimic_sage_cgm_effective_density(0.5, 2.5);
  TEST_ASSERT(fabs(rho_eff - 7.9104890650378) <= 1e-13 * rho_eff, "the value worked by hand");

  enum { SHELLS = 2000 };
  double mass = 0.0, squared = 0.0;
  for (int i = 0; i < SHELLS; i++) {
    const double r = 0.05 * pow(10.0, (i + 0.5) / SHELLS);
    const double rho = mimic_sage_cgm_gas_density(r, 0.5f, 2.5);
    mass += rho * r * r * r;
    squared += rho * rho * r * r * r;
  }
  TEST_ASSERT(fabs(squared / mass - rho_eff) <= 1e-6 * rho_eff, "the profile's own integrals");
  TEST_ASSERT(fabs(mimic_sage_cgm_effective_density(0.5, 2.5e-30) / rho_eff - 1e-30) <= 1e-44,
              "proportional to CGMgas");
  return TEST_PASS;
}

int main(void) {
  printf("============================================================\n");
  printf("UNIT TEST: cold streams and the CGM's density\n");
  printf("============================================================\n");

  initialize_error_handling(LOG_LEVEL_WARNING, NULL);

  TEST_RUN(test_clustering_table_grid_points);
  TEST_RUN(test_clustering_table_between_and_clamps);
  TEST_RUN(test_clustering_table_cosmology_boundary);
  TEST_RUN(test_clustering_omega_tabulated);
  TEST_RUN(test_stream_fraction_values);
  TEST_RUN(test_stream_fraction_cutoff);
  TEST_RUN(test_stream_fraction_cutoff_equalities);
  TEST_RUN(test_stream_fraction_extremes);
  TEST_RUN(test_cgm_gas_density_profile_and_zeros);
  TEST_RUN(test_cgm_effective_density);

  TEST_SUMMARY();
  return TEST_RESULT();
}
