/**
 * @file test_unit_sage_sfr_history.c
 * @brief Unit tests for the shared SFR history helper (shared/sage_sfr_history.h)
 *
 * Validates the package's representation of SAGE26's six per-substep histories
 * as sixty float properties, and the helper's implementation of SAGE26's bin map, its disk and
 * burst sampling operators and its divisors; and the three per-snapshot history helpers
 * (SFHMassDisk, SFHMassBulge, MHMetalsDisk, MHMetalsBulge): the write of new stars into a column,
 * the merger's addition of a satellite's history and the disk-to-bulge move. Expected values are
 * SAGE26's expressions written out in the test, as its -O2 build computes them.
 *
 * Test cases:
 *   - test_history_elements_distinct: the sixty (history, bin) pairs name sixty distinct
 *     float members; anything else is NULL
 *   - test_step_bin_map_and_divisors: SAGE26's bin for 7, 10, 11, 13 and 30 substeps, and
 *     invalid input; the averaging divisors for SubstepsUsed -1, 0, 3, 10 and 13
 *   - test_disk_sampling_operators: rate, gas and metals all +=, so two substeps sampled in one
 *     bin add their cold gas and metals
 *   - test_bulge_sampling_operators: rate, gas and metals all +=
 *   - test_rate_rounds_once: the rate is the float element plus the double quotient,
 *     rounded once to float, as SAGE26's float `+=` of a double
 *   - test_sampling_rejects_invalid_bin: an invalid bin or galaxy writes nothing
 *   - test_record_disk_history_columns: the mass and metals locked in new disk stars go into the
 *     given column of the disk pair only, at the first, a middle and the last column
 *   - test_record_burst_history_columns: a burst's stars go into the given column of the bulge pair
 *     only, the mass bin fma(1 - R, stars, bin) and the metal bin the rounded product
 *     Z * (1 - R) * stars added to the bin
 *   - test_record_history_rounds_once: each bin is the float of one double result (a case where
 *     rounding the increment to float first gives a different bin)
 *   - test_record_history_column_fatal: a column of -1 or MIMIC_SNAPSHOT_ARRAY_LENGTH is fatal,
 *     naming the pair's properties and the column
 *   - test_add_satellite_histories: every target bulge bin gains the satellite's disk plus bulge
 *     bin, summed in float first; the target's disk bins and the satellite are unchanged
 *   - test_move_disk_histories: a fraction f of every disk bin, f * bin in double, moves to the
 *     bulge bin, for mass and metals; f above 1 moves everything, f not above 0 nothing
 */

#include "../../../../tests/framework/test_framework.h"
#include "../../../../tests/framework/child_capture.h"
#include "include/types.h"
#include "shared/sage_sfr_history.h"

#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* Test statistics (required for TEST_RUN macro) */
static int passed = 0;
static int failed = 0;

/** @brief Element (history, bin) of a galaxy */
static float element(struct GalaxyData *gal, const enum MimicSageSfrHistory h, const int bin) {
  return *mimic_sage_sfr_history(gal, h, bin);
}

/**
 * @test    test_history_elements_distinct
 * @brief   Sixty distinct float members inside struct GalaxyData; NULL otherwise
 */
int test_history_elements_distinct(void) {
  static struct GalaxyData gal;
  const char *base = (const char *)&gal;
  float *seen[MIMIC_SFR_HISTORY_COUNT * MIMIC_SAGE_SFR_STEPS];
  int n = 0;
  for (int h = 0; h < MIMIC_SFR_HISTORY_COUNT; h++) {
    for (int k = 0; k < MIMIC_SAGE_SFR_STEPS; k++) {
      float *p = mimic_sage_sfr_history(&gal, (enum MimicSageSfrHistory)h, k);
      TEST_ASSERT(p != NULL, "every (history, bin) has an element");
      TEST_ASSERT((const char *)p >= base &&
                      (const char *)p + sizeof(float) <= base + sizeof(struct GalaxyData),
                  "the element is a member of the galaxy");
      for (int j = 0; j < n; j++) {
        TEST_ASSERT(seen[j] != p, "no two (history, bin) pairs share an element");
      }
      seen[n++] = p;
    }
  }
  TEST_ASSERT(mimic_sage_sfr_history(&gal, MIMIC_SFR_HISTORY_DISK, -1) == NULL, "bin -1 is NULL");
  TEST_ASSERT(mimic_sage_sfr_history(&gal, MIMIC_SFR_HISTORY_DISK, 10) == NULL, "bin 10 is NULL");
  TEST_ASSERT(mimic_sage_sfr_history(&gal, MIMIC_SFR_HISTORY_COUNT, 0) == NULL,
              "an unknown history is NULL");
  TEST_ASSERT(mimic_sage_sfr_history(NULL, MIMIC_SFR_HISTORY_DISK, 0) == NULL,
              "a NULL galaxy is NULL");
  return TEST_PASS;
}

/**
 * @test    test_step_bin_map_and_divisors
 * @brief   (step * STEPS) / N capped at STEPS - 1, for N below, at and above STEPS; the rate
 *          divisor is SubstepsUsed (STEPS when it is not positive) and the metallicity divisor
 *          is that capped at STEPS
 */
int test_step_bin_map_and_divisors(void) {
  const struct {
    int n;
    int bins[30];
  } cases[] = {
      {7, {0, 1, 2, 4, 5, 7, 8}},
      {10, {0, 1, 2, 3, 4, 5, 6, 7, 8, 9}},
      {11, {0, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9}},
      {13, {0, 0, 1, 2, 3, 3, 4, 5, 6, 6, 7, 8, 9}},
      {30,
       {0, 0, 0, 1, 1, 1, 2, 2, 2, 3, 3, 3, 4, 4, 4, 5, 5, 5, 6, 6, 6, 7, 7, 7, 8, 8, 8, 9, 9, 9}},
  };
  for (size_t c = 0; c < sizeof(cases) / sizeof(cases[0]); c++) {
    for (int step = 0; step < cases[c].n; step++) {
      TEST_ASSERT(mimic_sage_sfr_step_bin(step, cases[c].n) == cases[c].bins[step],
                  "the bin is SAGE26's (step * STEPS) / effective_steps");
    }
  }
  TEST_ASSERT(mimic_sage_sfr_step_bin(-1, 10) == -1, "a negative substep is invalid");
  TEST_ASSERT(mimic_sage_sfr_step_bin(10, 10) == -1, "a substep past the count is invalid");
  TEST_ASSERT(mimic_sage_sfr_step_bin(0, 0) == -1, "no substeps is invalid");

  /* A galaxy that used no substep (SubstepsUsed <= 0) averages over the full STEPS bins */
  static const struct {
    int substeps_used;
    int rate;
    int metallicity;
  } divisors[] = {{-1, 10, 10}, {0, 10, 10}, {3, 3, 3}, {10, 10, 10}, {13, 13, 10}};
  for (size_t i = 0; i < sizeof(divisors) / sizeof(divisors[0]); i++) {
    TEST_ASSERT(mimic_sage_sfr_rate_divisor(divisors[i].substeps_used) == divisors[i].rate,
                "the rate divisor is SubstepsUsed, or STEPS when it is not positive");
    TEST_ASSERT(mimic_sage_sfr_metallicity_divisor(divisors[i].substeps_used) ==
                    divisors[i].metallicity,
                "the metallicity divisor is the rate divisor capped at STEPS");
  }
  return TEST_PASS;
}

/**
 * @test    test_disk_sampling_operators
 * @brief   SfrDisk += stars / dt, SfrDiskColdGas += ColdGas and SfrDiskColdGasMetals +=
 *          MetalsColdGas: two substeps sampled in one bin accumulate
 *
 * Every value is a short binary fraction, so each float sum is exact.
 */
int test_disk_sampling_operators(void) {
  static struct GalaxyData gal;
  memset(&gal, 0, sizeof(gal));
  gal.ColdGas = 2.0f;
  gal.MetalsColdGas = 0.0625f;
  TEST_ASSERT(mimic_sage_sample_disk_sfr(&gal, 6, 0.5, 0.25) == 0, "sampling succeeds");
  gal.ColdGas = 1.5f;
  gal.MetalsColdGas = 0.03125f;
  TEST_ASSERT(mimic_sage_sample_disk_sfr(&gal, 6, 0.25, 0.25) == 0, "sampling succeeds");
  TEST_ASSERT(element(&gal, MIMIC_SFR_HISTORY_DISK, 6) == 3.0f, "the rates add: 2 + 1");
  TEST_ASSERT(element(&gal, MIMIC_SFR_HISTORY_DISK_COLD_GAS, 6) == 3.5f,
              "the gas samples add: 2 + 1.5");
  TEST_ASSERT(element(&gal, MIMIC_SFR_HISTORY_DISK_COLD_GAS_METALS, 6) == 0.09375f,
              "the metals samples add: 0.0625 + 0.03125");
  for (int h = 0; h < MIMIC_SFR_HISTORY_COUNT; h++) {
    for (int k = 0; k < MIMIC_SAGE_SFR_STEPS; k++) {
      const int disk = h == MIMIC_SFR_HISTORY_DISK || h == MIMIC_SFR_HISTORY_DISK_COLD_GAS ||
                       h == MIMIC_SFR_HISTORY_DISK_COLD_GAS_METALS;
      if (!(disk && k == 6)) {
        TEST_ASSERT(element(&gal, (enum MimicSageSfrHistory)h, k) == 0.0f,
                    "no other element is touched");
      }
    }
  }
  return TEST_PASS;
}

/**
 * @test    test_bulge_sampling_operators
 * @brief   SfrBulge, SfrBulgeColdGas and SfrBulgeColdGasMetals all accumulate
 */
int test_bulge_sampling_operators(void) {
  static struct GalaxyData gal;
  memset(&gal, 0, sizeof(gal));
  gal.ColdGas = 2.0f;
  gal.MetalsColdGas = 0.5f;
  TEST_ASSERT(mimic_sage_sample_bulge_sfr(&gal, 0, 1.0, 0.5) == 0, "sampling succeeds");
  gal.ColdGas = 1.0f;
  gal.MetalsColdGas = 0.25f;
  TEST_ASSERT(mimic_sage_sample_bulge_sfr(&gal, 0, 0.5, 0.5) == 0, "sampling succeeds");
  TEST_ASSERT(element(&gal, MIMIC_SFR_HISTORY_BULGE, 0) == 3.0f, "the rates add: 2 + 1");
  TEST_ASSERT(element(&gal, MIMIC_SFR_HISTORY_BULGE_COLD_GAS, 0) == 3.0f, "the gas adds: 2 + 1");
  TEST_ASSERT(element(&gal, MIMIC_SFR_HISTORY_BULGE_COLD_GAS_METALS, 0) == 0.75f,
              "the metals add: 0.5 + 0.25");
  TEST_ASSERT(element(&gal, MIMIC_SFR_HISTORY_DISK, 0) == 0.0f &&
                  element(&gal, MIMIC_SFR_HISTORY_DISK_COLD_GAS, 0) == 0.0f,
              "the disk history is not touched");
  return TEST_PASS;
}

/**
 * @test    test_rate_rounds_once
 * @brief   float += double rounds the double sum once, not the quotient first
 *
 * With the element at 1 and the quotient q = 2^-24 + 2^-50 (just above half an ulp of
 * 1 in float), SAGE26's `SfrDisk[step] += stars / dt` forms 1 + q exactly in double
 * and rounds it up to 1 + 2^-23. Rounding the quotient to float first would give
 * exactly 2^-24, and 1 + 2^-24 is a tie that rounds to even, 1.
 */
int test_rate_rounds_once(void) {
  static struct GalaxyData gal;
  memset(&gal, 0, sizeof(gal));
  const double q = ldexp(1.0, -24) + ldexp(1.0, -50);
  *mimic_sage_sfr_history(&gal, MIMIC_SFR_HISTORY_DISK, 2) = 1.0f;
  *mimic_sage_sfr_history(&gal, MIMIC_SFR_HISTORY_BULGE, 2) = 1.0f;
  TEST_ASSERT(mimic_sage_sample_disk_sfr(&gal, 2, q, 1.0) == 0, "sampling succeeds");
  TEST_ASSERT(mimic_sage_sample_bulge_sfr(&gal, 2, q, 1.0) == 0, "sampling succeeds");
  const float once = (float)(1.0 + q);
  const float twice = 1.0f + (float)q;
  TEST_ASSERT(once != twice, "the case separates the two roundings");
  TEST_ASSERT(element(&gal, MIMIC_SFR_HISTORY_DISK, 2) == once, "disk rate rounds once");
  TEST_ASSERT(element(&gal, MIMIC_SFR_HISTORY_BULGE, 2) == once, "bulge rate rounds once");
  return TEST_PASS;
}

/**
 * @test    test_sampling_rejects_invalid_bin
 * @brief   An invalid bin or a NULL galaxy writes nothing and reports -1
 */
int test_sampling_rejects_invalid_bin(void) {
  static struct GalaxyData gal;
  memset(&gal, 0, sizeof(gal));
  gal.ColdGas = 1.0f;
  TEST_ASSERT(mimic_sage_sample_disk_sfr(&gal, -1, 1.0, 1.0) == -1, "bin -1 is rejected");
  TEST_ASSERT(mimic_sage_sample_bulge_sfr(&gal, 10, 1.0, 1.0) == -1, "bin 10 is rejected");
  TEST_ASSERT(mimic_sage_sample_disk_sfr(NULL, 0, 1.0, 1.0) == -1, "a NULL galaxy is rejected");
  for (int h = 0; h < MIMIC_SFR_HISTORY_COUNT; h++) {
    for (int k = 0; k < MIMIC_SAGE_SFR_STEPS; k++) {
      TEST_ASSERT(element(&gal, (enum MimicSageSfrHistory)h, k) == 0.0f, "nothing is written");
    }
  }
  return TEST_PASS;
}

/** @brief Seed distinct non-zero bins in the four per-snapshot histories */
static void seed_snapshot_histories(struct GalaxyData *gal, const float scale) {
  for (int s = 0; s < MIMIC_SNAPSHOT_ARRAY_LENGTH; s++) {
    gal->SFHMassDisk[s] = scale * 0.5f * (float)(s + 1);
    gal->SFHMassBulge[s] = scale * 0.25f * (float)(s + 3);
    gal->MHMetalsDisk[s] = scale * 0.01f * (float)(s + 1);
    gal->MHMetalsBulge[s] = scale * 0.005f * (float)(s + 2);
  }
}

/** @brief Whether two floats have the same bits */
static int same_bits(const float a, const float b) { return memcmp(&a, &b, sizeof(a)) == 0; }

/**
 * @test    test_record_disk_history_columns
 * @brief   What the disk's new stars hold goes into one column of the disk pair, as given
 */
int test_record_disk_history_columns(void) {
  const struct {
    int column;
    double locked_stars, locked_metals;
  } rows[] = {{0, 0.21, 0.0026}, {41, 7.5e-4, 1.5e-5}, {MIMIC_SNAPSHOT_ARRAY_LENGTH - 1, 0.0, 0.0}};
  for (size_t r = 0; r < sizeof(rows) / sizeof(rows[0]); r++) {
    static struct GalaxyData gal, before;
    memset(&gal, 0, sizeof(gal));
    seed_snapshot_histories(&gal, 1.0f);
    before = gal;
    const int c = rows[r].column;
    mimic_sage_record_disk_history(&gal, c, rows[r].locked_stars, rows[r].locked_metals);

    const float mass = (float)((double)before.SFHMassDisk[c] + rows[r].locked_stars);
    const float metals = (float)((double)before.MHMetalsDisk[c] + rows[r].locked_metals);
    TEST_ASSERT(same_bits(gal.SFHMassDisk[c], mass), "the mass bin gains the mass locked");
    TEST_ASSERT(same_bits(gal.MHMetalsDisk[c], metals), "the metal bin gains the metals locked");
    before.SFHMassDisk[c] = mass;
    before.MHMetalsDisk[c] = metals;
    TEST_ASSERT(memcmp(&gal, &before, sizeof(gal)) == 0,
                "nothing but the column of the disk pair is written");
  }
  return TEST_PASS;
}

/**
 * @test    test_record_burst_history_columns
 * @brief   A burst's stars go into one column of the bulge pair, with SAGE26's values
 *
 * SAGE26 (collisional_starburst_recipe):
 *   SFH[snapnum] += (1.0 - RecycleFraction) * stars;
 *   MH[snapnum] += metallicity * (1.0 - RecycleFraction) * stars + locked_dust;
 * which its -O2 build computes as fma(1 - R, stars, bin) for the mass bin and, with locked_dust 0,
 * the rounded product added to the bin for the metal bin, each rounded once to float.
 */
int test_record_burst_history_columns(void) {
  const struct {
    int column;
    double stars, metallicity, recycle;
  } rows[] = {{0, 0.37, 0.0123, 0.43},
              {41, 1.0e-3, 0.02, 0.25},
              {17, 2.5, 0.0088, 0.43},
              {MIMIC_SNAPSHOT_ARRAY_LENGTH - 1, 0.0, 0.03, 0.43}};
  for (size_t r = 0; r < sizeof(rows) / sizeof(rows[0]); r++) {
    static struct GalaxyData gal, before;
    memset(&gal, 0, sizeof(gal));
    seed_snapshot_histories(&gal, 1.0f);
    before = gal;
    const int c = rows[r].column;
    mimic_sage_record_burst_history(&gal, c, rows[r].stars, rows[r].metallicity, rows[r].recycle);

    const float mass_expected =
        (float)fma(1.0 - rows[r].recycle, rows[r].stars, (double)before.SFHMassBulge[c]);
    const double metals_product =
        fma(rows[r].metallicity * (1.0 - rows[r].recycle), rows[r].stars, 0.0);
    const float metal_expected = (float)((double)before.MHMetalsBulge[c] + metals_product);
    TEST_ASSERT(same_bits(gal.SFHMassBulge[c], mass_expected), "the mass bin takes SAGE26's value");
    TEST_ASSERT(same_bits(gal.MHMetalsBulge[c], metal_expected),
                "the metal bin takes SAGE26's value");

    /* Every other element of the four arrays, and the rest of the galaxy, unchanged */
    before.SFHMassBulge[c] = mass_expected;
    before.MHMetalsBulge[c] = metal_expected;
    TEST_ASSERT(memcmp(&gal, &before, sizeof(gal)) == 0,
                "nothing but the column of the bulge pair is written");
  }
  return TEST_PASS;
}

/**
 * @test    test_record_history_rounds_once
 * @brief   Each bin is the float of one double result, as SAGE26's float `+=` of a double
 *
 * With R = 0, Z = 1 and stars q = 2^-24 + 2^-50 onto bins of 1: 1 + q rounds to 1 + 2^-23, while
 * rounding q to float first (2^-24) and adding in float gives 1.
 */
int test_record_history_rounds_once(void) {
  static struct GalaxyData gal;
  memset(&gal, 0, sizeof(gal));
  const double q = ldexp(1.0, -24) + ldexp(1.0, -50);
  gal.SFHMassBulge[3] = 1.0f;
  gal.MHMetalsBulge[3] = 1.0f;
  gal.SFHMassDisk[3] = 1.0f;
  gal.MHMetalsDisk[3] = 1.0f;
  mimic_sage_record_burst_history(&gal, 3, q, 1.0, 0.0);
  mimic_sage_record_disk_history(&gal, 3, q, q);
  const float once = (float)(1.0 + q);
  const float twice = 1.0f + (float)q;
  TEST_ASSERT(once != twice, "the case separates the two roundings");
  TEST_ASSERT(gal.SFHMassBulge[3] == once && gal.MHMetalsBulge[3] == once &&
                  gal.SFHMassDisk[3] == once && gal.MHMetalsDisk[3] == once,
              "each bin rounds once");
  return TEST_PASS;
}

/** @brief Child body: one write at the "<component>:<column>" that `arg` names */
static void record_out_of_range_body(const char *arg) {
  static struct GalaxyData gal;
  const int column = atoi(strchr(arg, ':') + 1);
  if (arg[0] == 'b') {
    mimic_sage_record_burst_history(&gal, column, 1.0, 0.01, 0.43);
  } else {
    mimic_sage_record_disk_history(&gal, column, 0.57, 0.0057);
  }
}

/**
 * @test    test_record_history_column_fatal
 * @brief   A column outside [0, MIMIC_SNAPSHOT_ARRAY_LENGTH) is fatal, naming the properties and
 *          the column (SAGE26 skips such a write silently; the package refuses it)
 */
int test_record_history_column_fatal(void) {
  char past_end[32];
  snprintf(past_end, sizeof(past_end), "%d", MIMIC_SNAPSHOT_ARRAY_LENGTH);
  const struct {
    const char *arg;
    const char *property;
    int column;
  } cases[] = {
      {"disk:-1", "SFHMassDisk and MHMetalsDisk", -1},
      {"bulge:-1", "SFHMassBulge and MHMetalsBulge", -1},
      {NULL, "SFHMassDisk and MHMetalsDisk", MIMIC_SNAPSHOT_ARRAY_LENGTH},
      {NULL, "SFHMassBulge and MHMetalsBulge", MIMIC_SNAPSHOT_ARRAY_LENGTH},
  };
  for (size_t k = 0; k < sizeof(cases) / sizeof(cases[0]); k++) {
    char arg[32], column[48];
    if (cases[k].arg != NULL) {
      snprintf(arg, sizeof(arg), "%s", cases[k].arg);
    } else {
      snprintf(arg, sizeof(arg), "%s:%d", (k == 2) ? "disk" : "bulge", cases[k].column);
    }
    snprintf(column, sizeof(column), "column %d is outside [0, %s)", cases[k].column, past_end);
    TEST_ASSERT(expect_fatal(arg, record_out_of_range_body, cases[k].property, column) == 1,
                "an out-of-range column is fatal, naming the properties and the column");
  }
  return TEST_PASS;
}

/**
 * @test    test_add_satellite_histories
 * @brief   add_galaxies_together's transfer: every target bulge bin gains the satellite's disk
 *          plus bulge bin, the two summed in float before the addition
 *
 * SAGE26: SFHMassBulge[t] += SFHMassDisk[p] + SFHMassBulge[p] (and the MH pair), float
 * arithmetic throughout. Bin 5 separates the orders: onto a target bin of 1, satellite bins of
 * 2^-24 each sum to 2^-23 and give 1 + 2^-23, while adding them one at a time gives 1.
 */
int test_add_satellite_histories(void) {
  static struct GalaxyData target, satellite, target_before, satellite_before;
  memset(&target, 0, sizeof(target));
  memset(&satellite, 0, sizeof(satellite));
  seed_snapshot_histories(&target, 1.0f);
  seed_snapshot_histories(&satellite, 0.37f);
  target.SFHMassBulge[5] = 1.0f;
  satellite.SFHMassDisk[5] = ldexpf(1.0f, -24);
  satellite.SFHMassBulge[5] = ldexpf(1.0f, -24);
  target_before = target;
  satellite_before = satellite;

  TEST_ASSERT(mimic_sage_add_satellite_histories(&target, &satellite) == 0, "the add succeeds");
  for (int s = 0; s < MIMIC_SNAPSHOT_ARRAY_LENGTH; s++) {
    const float sat_mass = satellite_before.SFHMassDisk[s] + satellite_before.SFHMassBulge[s];
    const float sat_metals = satellite_before.MHMetalsDisk[s] + satellite_before.MHMetalsBulge[s];
    const float mass_expected = target_before.SFHMassBulge[s] + sat_mass;
    const float metals_expected = target_before.MHMetalsBulge[s] + sat_metals;
    TEST_ASSERT(same_bits(target.SFHMassBulge[s], mass_expected) &&
                    same_bits(target.MHMetalsBulge[s], metals_expected),
                "every target bulge bin gains the satellite's disk plus bulge bin");
    TEST_ASSERT(same_bits(target.SFHMassDisk[s], target_before.SFHMassDisk[s]) &&
                    same_bits(target.MHMetalsDisk[s], target_before.MHMetalsDisk[s]),
                "the target's disk bins are unchanged");
  }
  TEST_ASSERT(target.SFHMassBulge[5] == 1.0f + ldexpf(1.0f, -23),
              "the satellite's two bins are summed in float before the addition");
  TEST_ASSERT(memcmp(&satellite, &satellite_before, sizeof(satellite)) == 0,
              "the satellite's histories are not zeroed or changed");
  TEST_ASSERT(mimic_sage_add_satellite_histories(NULL, &satellite) == -1 &&
                  mimic_sage_add_satellite_histories(&target, NULL) == -1,
              "a NULL galaxy is rejected");
  return TEST_PASS;
}

/**
 * @test    test_move_disk_histories
 * @brief   f of every disk bin moves to the bulge bin
 *
 * A fraction <= 0 moves nothing; f = min(fraction, 1); moved = f * SFHMassDisk[i] is a double,
 * and each float bin stores its old value less (disk) or plus (bulge) it, rounded once. The same
 * for the MH pair.
 */
int test_move_disk_histories(void) {
  const double fractions[] = {0.3, 1.0, 1.7, 0.0, -0.5};
  for (size_t k = 0; k < sizeof(fractions) / sizeof(fractions[0]); k++) {
    static struct GalaxyData gal, before;
    memset(&gal, 0, sizeof(gal));
    seed_snapshot_histories(&gal, 1.0f);
    gal.StellarMass = 9.0f; /* a field the move must not touch */
    before = gal;
    const double fraction = fractions[k];
    mimic_sage_move_disk_histories_to_bulge(&gal, fraction);
    if (!(fraction > 0.0)) {
      TEST_ASSERT(memcmp(&gal, &before, sizeof(gal)) == 0, "a fraction not above 0 moves nothing");
      continue;
    }
    const double f = (fraction > 1.0) ? 1.0 : fraction;
    for (int s = 0; s < MIMIC_SNAPSHOT_ARRAY_LENGTH; s++) {
      const double moved = f * before.SFHMassDisk[s];
      const double moved_metals = f * before.MHMetalsDisk[s];
      TEST_ASSERT(same_bits(gal.SFHMassDisk[s], (float)(before.SFHMassDisk[s] - moved)) &&
                      same_bits(gal.SFHMassBulge[s], (float)(before.SFHMassBulge[s] + moved)),
                  "the mass bin moves f of the disk bin to the bulge");
      TEST_ASSERT(
          same_bits(gal.MHMetalsDisk[s], (float)(before.MHMetalsDisk[s] - moved_metals)) &&
              same_bits(gal.MHMetalsBulge[s], (float)(before.MHMetalsBulge[s] + moved_metals)),
          "the metal bin moves the same fraction");
      TEST_ASSERT(gal.SFHMassDisk[s] >= 0.0f && gal.MHMetalsDisk[s] >= 0.0f,
                  "no disk bin goes negative");
      if (f == 1.0) {
        TEST_ASSERT(gal.SFHMassDisk[s] == 0.0f && gal.MHMetalsDisk[s] == 0.0f,
                    "a fraction of 1 or more empties every disk bin");
      }
    }
    TEST_ASSERT(gal.StellarMass == 9.0f, "the move touches only the four histories");
  }
  return TEST_PASS;
}

int main(void) {
  printf("============================================================\n");
  printf("UNIT TEST: SAGE26 SFR history helper\n");
  printf("============================================================\n");

  TEST_RUN(test_history_elements_distinct);
  TEST_RUN(test_step_bin_map_and_divisors);
  TEST_RUN(test_disk_sampling_operators);
  TEST_RUN(test_bulge_sampling_operators);
  TEST_RUN(test_rate_rounds_once);
  TEST_RUN(test_sampling_rejects_invalid_bin);
  TEST_RUN(test_record_disk_history_columns);
  TEST_RUN(test_record_burst_history_columns);
  TEST_RUN(test_record_history_rounds_once);
  TEST_RUN(test_record_history_column_fatal);
  TEST_RUN(test_add_satellite_histories);
  TEST_RUN(test_move_disk_histories);

  TEST_SUMMARY();

  return TEST_RESULT();
}
