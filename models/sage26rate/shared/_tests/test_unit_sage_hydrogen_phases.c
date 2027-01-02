/**
 * @file    test_unit_sage_hydrogen_phases.c
 * @brief   Unit tests of the two phases of the cold disc's hydrogen: the molecular gas
 *          (shared/sage_h2_physics.h) and the atomic gas (shared/sage_hi_physics.h)
 *
 * Every expectation is derived independently of the function under test: a value worked out in
 * 40-digit arithmetic from the equations, a value from the parent's routine, or SAGE26's expression
 * written here in its operand order.
 *
 * Test cases:
 *   - test_molecular_gas_values: five discs, dense enough that the parent skips none of their
 *     annuli, against the parent's routine carried in double precision, to 1e-10, and against
 *     sage26's own single-precision values, to the 3e-7 that precision leaves
 *   - test_molecular_gas_of_a_thin_disc: a disc below the surface density at which the parent stops
 *     counting an annulus still has its molecular gas
 *   - test_molecular_gas_is_bounded: from empty to extremely dense discs it is finite, at least 0
 *     and at most 0.74 * ColdGas, and it writes nothing
 *   - test_hi_paths: a table of cold gas, H2 and radius rows, each H1gas equal to SAGE26's
 *     expression written here and nothing but H1gas written: the ionisation cut's general
 *     expression (0 < f_ion < 1), a disk below the cut (f_ion 1), a non-positive radius (f_ion 0),
 *     H2 above the cold hydrogen (atomicH floored at +0), and an H2gas of +0, where the block is
 *     the plain multiply ColdGas * 0.74
 */

#include "../../../../tests/framework/test_framework.h"
#include "include/types.h"
#include "shared/sage_h2_physics.h"
#include "shared/sage_hi_physics.h"
#include "util/error.h"

#include <math.h>
#include <stdio.h>
#include <string.h>

/* Test statistics (required for TEST_RUN macro) */
static int passed = 0;
static int failed = 0;

static int same_f32(const float a, const float b) { return memcmp(&a, &b, sizeof(a)) == 0; }

// ============================================================================
// MOLECULAR GAS
// ============================================================================

static struct GalaxyData disc(const double cold, const double stars, const double bulge,
                              const double r_d) {
  struct GalaxyData g;
  memset(&g, 0, sizeof(g));
  g.ColdGas = cold;
  g.StellarMass = stars;
  g.BulgeMass = bulge;
  g.DiskScaleRadius = r_d;
  return g;
}

static int test_molecular_gas_values(void) {
  /* Inputs exact in single precision, so that both routines had the same ones; h = 0.73 */
  static const struct {
    const char *name;
    double cold, stars, bulge, r_d;
    double in_double, in_single;
  } rows[] = {
      {"gas, disc and bulge", 1.0, 2.0, 0.5, 1.0 / 256, 0.138013363275121, 0.138013392686844},
      {"gas alone", 0.5, 0.0, 0.0, 1.0 / 512, 0.0149349531475921, 0.0149349551647902},
      {"a small galaxy", 1.0 / 64, 1.0 / 32, 0.0, 1.0 / 1024, 0.000812560795547134,
       0.000812560843769461},
      {"a large galaxy", 4.0, 10.0, 2.0, 1.0 / 128, 0.50798476551929, 0.507984757423401},
      {"a compact disc", 2.0, 1.0, 0.25, 1.0 / 2048, 1.38327534792666, 1.38327527046204},
  };
  for (size_t i = 0; i < sizeof(rows) / sizeof(rows[0]); i++) {
    const struct GalaxyData g = disc(rows[i].cold, rows[i].stars, rows[i].bulge, rows[i].r_d);
    const double value = mimic_sage_molecular_gas(&g, 0.73);
    TEST_ASSERT(fabs(value - rows[i].in_double) <= 1e-10 * rows[i].in_double, rows[i].name);
    TEST_ASSERT(fabs(value - rows[i].in_single) <= 3e-7 * rows[i].in_single, rows[i].name);
  }
  return TEST_PASS;
}

/* ColdGas 0.001 at 1/128 Mpc/h: 0.019 Msun/pc^2 at the centre, and below the parent's limit of
 * 0.001 outside three scale radii */
static int test_molecular_gas_of_a_thin_disc(void) {
  const struct GalaxyData g = disc(0.001, 0.0, 0.0, 0.0078125);
  const double value = mimic_sage_molecular_gas(&g, 0.73);
  TEST_ASSERT(fabs(value - 4.9311840950614e-9) <= 1e-10 * 4.9311840950614e-9,
              "every annulus counts");
  return TEST_PASS;
}

static int test_molecular_gas_is_bounded(void) {
  double largest = 0.0;
  for (int c = -30; c <= 6; c++) {
    for (int m = -30; m <= 6; m += 3) {
      for (int r = -30; r <= 3; r++) {
        const struct GalaxyData g = disc(pow(10.0, c), pow(10.0, m), 0.0, pow(10.0, r));
        const struct GalaxyData before = g;
        const double value = mimic_sage_molecular_gas(&g, 0.73);
        TEST_ASSERT(isfinite(value) && value >= 0.0, "finite and at least 0");
        TEST_ASSERT(value <= 0.74 * g.ColdGas, "at most the hydrogen of the cold gas");
        TEST_ASSERT(memcmp(&g, &before, sizeof(g)) == 0, "nothing is written");
        largest = fmax(largest, value / (0.74 * g.ColdGas));
      }
    }
  }
  printf("  the largest share of the hydrogen that is molecular: %.6f\n", largest);
  TEST_ASSERT(largest > 0.9, "some of the discs are nearly all molecular");

  /* A bulge above the stars, as rounding can leave it, counts as no disc stars */
  const struct GalaxyData rounded = disc(1.0, 1.0, 1.0 + 1e-12, 0.0078125);
  const struct GalaxyData none = disc(1.0, 0.0, 0.0, 0.0078125);
  TEST_ASSERT(mimic_sage_molecular_gas(&rounded, 0.73) == mimic_sage_molecular_gas(&none, 0.73),
              "stars below the floor all give the same pressure");

  const struct GalaxyData empty[] = {disc(0.0, 1.0, 0.0, 0.004), disc(1.0, 1.0, 0.0, 0.0),
                                     disc(0.0, 0.0, 0.0, 0.0)};
  for (size_t i = 0; i < sizeof(empty) / sizeof(empty[0]); i++) {
    TEST_ASSERT(mimic_sage_molecular_gas(&empty[i], 0.73) == 0.0,
                "no molecular gas without cold gas or a radius");
  }
  return TEST_PASS;
}

// ============================================================================
// H I BLOCK
// ============================================================================

/** SAGE26's ionized_gas_fraction, written out */
static double expected_f_ion(const double cold, const double rs, const double h) {
  if (cold <= 0.0 || rs <= 0.0 || h <= 0.0) {
    return 0.0;
  }
  const double mgas = cold * 1.0e10 / h;
  const double rs_pc = rs * 1.0e6 / h;
  const double sigma0 = mgas / (2.0 * M_PI * rs_pc * rs_pc);
  if (sigma0 <= 0.5) {
    return 1.0;
  }
  const double x = log(sigma0 / 0.5);
  double f = (1.0 + x) * 0.5 / sigma0;
  if (f < 0.0) {
    f = 0.0;
  }
  if (f > 1.0) {
    f = 1.0;
  }
  return f;
}

static struct GalaxyData hi_galaxy(const double cold, const float h2, const float rs) {
  struct GalaxyData g;
  memset(&g, 0, sizeof(g));
  g.ColdGas = cold;
  g.H2gas = h2;
  g.DiskScaleRadius = rs;
  g.H1gas = -7.0f;
  g.StellarMass = 3.0f;
  return g;
}

/** What a row's expected ionised fraction must be (the expectation is checked, not only used) */
enum f_ion_class { F_ION_ANY, F_ION_ZERO, F_ION_PARTIAL, F_ION_ONE };

static int test_hi_paths(void) {
  static const struct {
    const char *name;
    double cold;
    float h2, rs;
    enum f_ion_class f_ion_class;
  } rows[] = {
      /* ColdGas 1 (so ColdGas * 0.74 is exact), H2 0.25, r_s 0.004 Mpc/h */
      {"the general expression", 1.0, 0.25f, 0.004f, F_ION_PARTIAL},
      /* A disk entirely below the cut: tiny gas, large radius */
      {"sigma0 <= 0.5: fully ionised, H1gas 0", 1.0e-6, 0.0f, 1.0f, F_ION_ONE},
      /* A non-positive radius: f_ion 0, H1 = atomicH = 0.5 * 0.74 - 0.125 */
      {"r_s 0: f_ion 0, H1gas the atomic H", 0.5, 0.125f, 0.0f, F_ION_ZERO},
      /* H2 above the cold hydrogen: atomicH floored at 0 */
      {"atomicH < 0 floored at +0", 1.0, 0.875f, 0.004f, F_ION_ANY},
      /* Without H2 the block's fma is the plain multiply */
      {"H2gas +0, ColdGas 0.3", 0.3, 0.0f, 0.004f, F_ION_ANY},
      {"H2gas +0, ColdGas 1.7", 1.7, 0.0f, 0.004f, F_ION_ANY},
      {"H2gas +0, ColdGas 12.345", 12.345, 0.0f, 0.004f, F_ION_ANY},
      {"H2gas +0, ColdGas 3e-7", 3.0e-7, 0.0f, 0.004f, F_ION_ANY},
  };
  for (size_t i = 0; i < sizeof(rows) / sizeof(rows[0]); i++) {
    struct GalaxyData g = hi_galaxy(rows[i].cold, rows[i].h2, rows[i].rs);
    struct GalaxyData before = g;
    mimic_sage_calculate_h1gas(&g, 0.73);

    double atomicH = rows[i].cold * 0.74 - (double)rows[i].h2;
    if (atomicH < 0.0) {
      atomicH = 0.0;
    }
    const double f_ion = expected_f_ion(rows[i].cold, (double)rows[i].rs, 0.73);
    TEST_ASSERT(rows[i].f_ion_class != F_ION_ZERO || f_ion == 0.0, rows[i].name);
    TEST_ASSERT(rows[i].f_ion_class != F_ION_ONE || f_ion == 1.0, rows[i].name);
    TEST_ASSERT(rows[i].f_ion_class != F_ION_PARTIAL || (f_ion > 0.0 && f_ion < 1.0), rows[i].name);
    TEST_ASSERT(same_f32(g.H1gas, (float)(atomicH * (1.0 - f_ion))), rows[i].name);
    TEST_ASSERT(!signbit(g.H1gas), "an empty H I reservoir is +0, never -0");

    before.H1gas = g.H1gas;
    TEST_ASSERT(memcmp(&before, &g, sizeof(g)) == 0, "only H1gas is written");
  }
  return TEST_PASS;
}

int main(void) {
  printf("============================================================\n");
  printf("UNIT TEST: Molecular and atomic hydrogen of the cold disc\n");
  printf("============================================================\n");

  initialize_error_handling(LOG_LEVEL_WARNING, NULL);

  TEST_RUN(test_molecular_gas_values);
  TEST_RUN(test_molecular_gas_of_a_thin_disc);
  TEST_RUN(test_molecular_gas_is_bounded);
  TEST_RUN(test_hi_paths);

  TEST_SUMMARY();
  return TEST_RESULT();
}
