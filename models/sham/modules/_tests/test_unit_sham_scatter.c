/**
 * @file    test_unit_sham_scatter.c
 * @brief   Unit tests for the scatter about a target (shared/sham_scatter.h)
 *
 * The expected values that have no closed form come from a separate Python program that keeps K as
 * a full matrix. With G(x) = x Phi(x) + exp(-x^2 / 2) / sqrt(2 pi), Phi the normal integral, and a
 * the cell's width in units of sigma, the probability of moving by d cells is the second difference
 *
 *   K_d = [G((d + 1) a) - 2 G(d a) + G((d - 1) a)] / a
 *
 * evaluated with 110 digits. The target's cell means are exact integrals over straight lines in
 * log10 phi, and the updates are written as in sham_scatter.h, with matrix products. It corrects an
 * offset mass by root finding on those integrals (quadrature for the Schechter function) for the
 * mass above which the target holds S(x), K psi being linear in each cell.
 */

#include "framework/test_framework.h"
#include "util/error.h"
#include "util/memory.h"

#include <stdbool.h>
#include <string.h>

/* Shared SHAM test fixture boilerplate (counters, log capture) */
#include "modules/_tests/sham_test_fixtures.h"

#include "shared/sham_scatter.h"

#define COUNT(array) (sizeof(array) / sizeof((array)[0]))

#define LN10 2.302585092994045684

/** Simulation volume, Mpc^3, of a case that does not depend on it */
#define VOLUME 1.0e6

/** The target of the full-matrix program: it rises, falls and is then steep. With a scatter of 0.1
 * dex its one dex is 100 cells of 0.01 dex */
static const double curved_mass[] = {9.0, 9.3, 9.7, 10.0};
static const double curved_phi[] = {-2.0, -1.5, -3.0, -6.0};
#define CURVED_SIGMA 0.1

/** Baldry et al. (2012), as published */
static const struct ShamSchechter baldry = {
    .log_mstar = 10.66, .phi = {3.96e-3, 0.79e-3}, .alpha = {-0.35, -1.47}, .hubble_ref = 0.7};

static int build_curved(double sigma, double volume, struct ShamMassFunction *target,
                        struct ShamScatter *scatter) {
  if (sham_mass_function_log_linear(4, curved_mass, curved_phi, target) != 0) {
    return -1;
  }
  return sham_scatter_build(target, sigma, volume, scatter);
}

/**
 * @test   test_kernel
 * @brief  The probability of moving by whole cells, out to the last element worth keeping
 */
int test_kernel(void) {
  static const struct {
    int distance;
    double probability;
  } elements[] = {
      {0, 3.98610160656397150e-02},  {1, 3.96625385527983321e-02},   {2, 3.90730159537157548e-02},
      {50, 1.51665185171924883e-07}, {133, 1.78814484839110811e-40},
  };
  /* 20 dex at 0.1 dex of scatter: 2000 cells of 0.1 sigma */
  static const double mass[] = {0.0, 20.0};
  static const double phi[] = {0.0, 0.0};
  struct ShamMassFunction target;
  struct ShamScatter scatter;
  TEST_ASSERT(sham_mass_function_log_linear(2, mass, phi, &target) == 0, "the target is built");
  TEST_ASSERT(sham_scatter_build(&target, 0.1, VOLUME, &scatter) == 0, "the scatter is built");
  TEST_ASSERT_EQUAL(scatter.num_cells, 2000, "the number of cells");
  /* 134 cells away it is 4.7e-41, below the 1e-40 at which an element may be left out */
  TEST_ASSERT_EQUAL(scatter.kernel_length, 134, "the length of the kernel");
  for (size_t i = 0; i < COUNT(elements); i++) {
    char label[256];
    snprintf(label, sizeof(label), "kernel distance %d", elements[i].distance);
    TEST_ASSERT_DOUBLE_EQUAL(scatter.kernel[elements[i].distance] / elements[i].probability, 1.0,
                             1.0e-12, label);
  }
  sham_scatter_free(&scatter);
  sham_mass_function_free(&target);
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_cell_count
 * @brief  A range just over 29 cells of sigma / 10 has 30, and the total that goes with them
 *
 * With 0.1 x 0.1 in place of 0.1 / 10, a different double, the count would be 29. In the
 * full-matrix program psi then holds 4.799717186693e-03 per Mpc^3 and rank 38399 of a box of 140
 * Mpc/h at h = 0.7, at (38399 + 1/2) / 200^3 = 4.7999375e-03, has no mass. With 30 cells it has the
 * one below.
 */
int test_cell_count(void) {
  static const double mass[] = {9.0, 9.29000000001};
  static const double phi[] = {-2.0, -2.0};
  const double volume = sham_box_volume(140.0, 0.7);
  struct ShamMassFunction target;
  struct ShamScatter scatter;
  TEST_ASSERT(sham_mass_function_log_linear(2, mass, phi, &target) == 0, "the target is built");
  TEST_ASSERT(sham_scatter_build(&target, 0.1, volume, &scatter) == 0, "the scatter is built");
  TEST_ASSERT_EQUAL(scatter.num_cells, 30, "the number of cells");
  const struct ShamMassFunction *intrinsic = sham_scatter_intrinsic(&scatter);
  TEST_ASSERT_DOUBLE_EQUAL(sham_mass_function_total(intrinsic), 4.800033381772212e-03, 1.0e-13,
                           "the total of psi");
  double log_mass = 0.0;
  TEST_ASSERT(sham_mass_function_inverse(intrinsic, sham_rank_density(38399, volume), &log_mass),
              "rank 38399 is assigned");
  TEST_ASSERT_DOUBLE_EQUAL(log_mass, 9.000001298348, 1.0e-9, "its mass");
  sham_scatter_free(&scatter);
  sham_mass_function_free(&target);
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_two_cells
 * @brief  A rising table of two cells, after exactly 200 updates
 */
int test_two_cells(void) {
  static const double mass[] = {0.0, 0.025};
  static const double phi[] = {0.0, 0.60205999132796239}; /* log10 4 */
  struct ShamMassFunction target;
  struct ShamScatter scatter;
  TEST_ASSERT(sham_mass_function_log_linear(2, mass, phi, &target) == 0, "the target is built");
  TEST_ASSERT(sham_scatter_build(&target, 0.125, VOLUME, &scatter) == 0, "the scatter is built");
  TEST_ASSERT_EQUAL(scatter.num_cells, 2, "the number of cells");
  const struct ShamMassFunction *intrinsic = sham_scatter_intrinsic(&scatter);
  TEST_ASSERT_DOUBLE_EQUAL(intrinsic->height[0], 14.37090371, 1.0e-7, "the lower cell");
  TEST_ASSERT_DOUBLE_EQUAL(intrinsic->height[1], 40.05429325, 1.0e-7, "the upper cell");
  /* every centre is within 2 sigma of an end */
  TEST_ASSERT(!scatter.has_reconvolution_error, "no cell measures the reconvolution");
  sham_scatter_free(&scatter);
  sham_mass_function_free(&target);
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_power_laws
 * @brief  Closed forms away from the ends: a constant, a falling and a rising power law
 *
 * Scatter turns exp(q x) into itself times exp((q sigma)^2 / 2), and spreading an object evenly
 * over its cell, twice, gives sinh(q w / 2) / (q w / 2) squared. So psi in a cell is its mean
 * density d divided by both. A mean is the density at the cell's centre times one sinh factor. The
 * range is 120 sigma, and the cells compared are more than 40 sigma from its ends.
 */
int test_power_laws(void) {
  static const double slopes[] = {0.0, -0.4, 0.4};
  static const double mass[] = {0.0, 12.0};
  const double sigma = 0.1;
  for (size_t i = 0; i < COUNT(slopes); i++) {
    const double phi[] = {-3.0 - 6.0 * slopes[i], -3.0 + 6.0 * slopes[i]};
    struct ShamMassFunction target;
    struct ShamScatter scatter;
    TEST_ASSERT(sham_mass_function_log_linear(2, mass, phi, &target) == 0, "the target is built");
    TEST_ASSERT(sham_scatter_build(&target, sigma, VOLUME, &scatter) == 0, "the scatter is built");
    TEST_ASSERT_EQUAL(scatter.num_cells, 1200, "the number of cells");
    const double q = slopes[i] * LN10;
    const double half = 0.5 * q * 0.01;
    const double spread = (half == 0.0) ? 1.0 : sinh(half) / half;
    int compared = 0;
    for (int j = 401; j < 799; j++) {
      const double centre = 0.01 * (j + 0.5);
      const double mean = pow(10.0, -3.0 + slopes[i] * (centre - 6.0)) * spread;
      const double expected = mean * exp(-0.5 * q * q * sigma * sigma) / (spread * spread);
      if (!(fabs(scatter.intrinsic.height[j] / expected - 1.0) <= 1.0e-6)) {
        fprintf(stderr, "slope %g, cell %d: %.15g, not %.15g\n", slopes[i], j,
                scatter.intrinsic.height[j], expected);
        TEST_ASSERT(0, "a power law away from the ends");
      }
      compared++;
    }
    TEST_ASSERT_EQUAL(compared, 398, "cells were compared");
    sham_scatter_free(&scatter);
    sham_mass_function_free(&target);
  }
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_curved_target
 * @brief  Heights and reconvolution error of a target that rises, falls and ends steeply
 *
 * The error counts the cells 20 to 79, which are more than 2 sigma from both ends, and of those the
 * ones above which the target holds an object: up to cell 44 in 10^3 Mpc^3, 65 in 10^4 and 79 in
 * 10^6. In 10^2 Mpc^3 there are none, as its 0.92 objects are fewer than one.
 */
int test_curved_target(void) {
  static const struct {
    int cell;
    double height;
  } cells[] = {
      {0, 6.673168561332e-02},
      {20, 1.340653999774e-02},
      {50, 2.710086938570e-03},
      {99, 2.858739694793e-05},
  };
  static const struct {
    double volume;
    bool available;
    double error;
  } errors[] = {
      {1.0e2, false, 0.0},
      {1.0e3, true, 0.070185900324},
      {1.0e4, true, 0.070185900324},
      {1.0e6, true, 0.130351772438},
  };
  struct ShamMassFunction target;
  struct ShamScatter scatter;
  for (size_t i = 0; i < COUNT(errors); i++) {
    char label[256];
    snprintf(label, sizeof(label), "volume %.17g Mpc^3", errors[i].volume);
    TEST_ASSERT(build_curved(CURVED_SIGMA, errors[i].volume, &target, &scatter) == 0, label);
    TEST_ASSERT_EQUAL(scatter.num_cells, 100, label);
    TEST_ASSERT(scatter.has_reconvolution_error == errors[i].available, label);
    TEST_ASSERT_DOUBLE_EQUAL(scatter.reconvolution_error, errors[i].error, 1.0e-9, label);
    for (size_t k = 0; k < COUNT(cells); k++) {
      char cell_label[256];
      snprintf(cell_label, sizeof(cell_label), "volume %.17g Mpc^3, cell %d", errors[i].volume,
               cells[k].cell);
      TEST_ASSERT_DOUBLE_EQUAL(scatter.intrinsic.height[cells[k].cell] / cells[k].height, 1.0,
                               1.0e-9, cell_label);
    }
    TEST_ASSERT_DOUBLE_EQUAL(sham_mass_function_total(sham_scatter_intrinsic(&scatter)),
                             1.018258255071401e-02, 1.0e-13, label);
    sham_scatter_free(&scatter);
    sham_mass_function_free(&target);
  }
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_leakage
 * @brief  The leakage mass by the number of resolved rows, in 10^6 Mpc^3
 *
 * psi holds 10182.58 objects. The full-matrix program finds the cell that holds m_a, keeps in it
 * the fraction that makes the density above m_a the assignable one, and compares the two
 * reconvolved functions. Keeping that cell whole would give cells 63, 55 and 18 in the rows marked
 * below.
 */
int test_leakage(void) {
  static const struct {
    int64_t num_resolved;
    bool available;
    double log_mass; /* corrected lower edge of the lowest cell that holds */
  } cases[] = {
      {0, false, 0.0},              /* nothing to assign */
      {10, false, 0.0},             /* the highest cell fails */
      {729, true, 9.639027708841},  /* cell 64; 63 with the cut cell whole */
      {3393, true, 9.568418444194}, /* cell 57; 55 with it whole */
      {5000, true, 9.520873950515}, /* cell 52, well inside the range */
      {8869, true, 9.190736500921}, /* cell 19; 18 with it whole */
      {12000, true, 9.0},           /* more rows than objects: nothing is cut */
  };
  struct ShamMassFunction target;
  struct ShamScatter scatter;
  struct ShamLeakage leakage;
  TEST_ASSERT(build_curved(CURVED_SIGMA, 1.0e6, &target, &scatter) == 0, "the scatter is built");
  for (size_t i = 0; i < COUNT(cases); i++) {
    sham_scatter_leakage(&scatter, cases[i].num_resolved, &leakage);
    const double density = fmin(1.0e-6 * (double)cases[i].num_resolved, 1.018258255071401e-02);
    if (leakage.has_mass != cases[i].available ||
        !(fabs(leakage.log_mass - cases[i].log_mass) <= 1.0e-9) ||
        !(fabs(leakage.assignable_density - density) <= 1.0e-13)) {
      fprintf(stderr, "%lld rows: available %d, mass %.12g, density %.12g\n",
              (long long)cases[i].num_resolved, leakage.has_mass, leakage.log_mass,
              leakage.assignable_density);
      TEST_ASSERT(0, "the leakage mass and the assignable density");
    }
  }
  sham_scatter_free(&scatter);
  sham_mass_function_free(&target);

  /* in 10 Mpc^3 psi holds a tenth of an object, and rank 0 needs a half */
  TEST_ASSERT(build_curved(CURVED_SIGMA, 10.0, &target, &scatter) == 0, "the scatter is built");
  sham_scatter_leakage(&scatter, 5, &leakage);
  TEST_ASSERT(!leakage.has_mass, "nothing is assignable");
  sham_scatter_free(&scatter);
  sham_mass_function_free(&target);
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_no_scatter
 * @brief  With sigma = 0 psi is the target, no error is measured and the leakage mass is m_a
 *
 * phi = 10^-2 from 9 to 10, so 2500 rows in 10^6 Mpc^3 reach down to 9.75.
 */
int test_no_scatter(void) {
  static const double mass[] = {9.0, 10.0};
  static const double phi[] = {-2.0, -2.0};
  struct ShamMassFunction target;
  struct ShamScatter scatter;
  struct ShamLeakage leakage;
  TEST_ASSERT(sham_mass_function_log_linear(2, mass, phi, &target) == 0, "the target is built");
  TEST_ASSERT(sham_scatter_build(&target, 0.0, VOLUME, &scatter) == 0, "no scatter is accepted");
  TEST_ASSERT(sham_scatter_intrinsic(&scatter) == &target, "psi is the target");
  TEST_ASSERT(!scatter.has_reconvolution_error, "there is no reconvolution error");
  TEST_ASSERT(sham_scatter_offset(&scatter, 9.25, 3.0) == 9.25, "there is no offset");
  sham_scatter_leakage(&scatter, 2500, &leakage);
  TEST_ASSERT(leakage.has_mass, "the leakage mass is available");
  TEST_ASSERT_DOUBLE_EQUAL(leakage.log_mass, 9.75, 1.0e-12, "it is the lowest assignable mass");
  sham_scatter_leakage(&scatter, 20000, &leakage);
  TEST_ASSERT(leakage.has_mass && leakage.log_mass == 9.0, "the lower end when rows are plenty");
  sham_scatter_leakage(&scatter, 0, &leakage);
  TEST_ASSERT(!leakage.has_mass, "unavailable without a resolved row");
  sham_scatter_free(&scatter);
  sham_mass_function_free(&target);
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_offsets_leave_the_range
 * @brief  m + sigma g on either side of a target that covers 9 to 10, and its correction inside
 */
int test_offsets_leave_the_range(void) {
  struct ShamMassFunction target;
  struct ShamScatter scatter;
  TEST_ASSERT(build_curved(CURVED_SIGMA, VOLUME, &target, &scatter) == 0, "the scatter is built");
  TEST_ASSERT_DOUBLE_EQUAL(sham_scatter_offset(&scatter, 9.5, 2.05), 9.700254079749, 1.0e-11,
                           "inside");
  TEST_ASSERT_DOUBLE_EQUAL(sham_scatter_offset(&scatter, 9.95, 3.0), 10.25, 1.0e-14, "above");
  TEST_ASSERT_DOUBLE_EQUAL(sham_scatter_offset(&scatter, 9.0, -4.0), 8.6, 1.0e-14, "below");
  sham_scatter_free(&scatter);
  sham_mass_function_free(&target);
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_refusals
 * @brief  Widths outside 0 and 1e-3 to 1 dex, and volumes that are not finite and positive
 */
int test_refusals(void) {
  static const struct {
    const char *name;
    double sigma;
    double volume;
    int status;
  } cases[] = {
      {"the smallest width", 1.0e-3, VOLUME, 0},
      {"the largest width", 1.0, VOLUME, 0},
      {"too narrow", 9.9e-4, VOLUME, -1},
      {"too wide", 1.01, VOLUME, -1},
      {"negative", -0.1, VOLUME, -1},
      {"not a number", NAN, VOLUME, -1},
      {"no volume", 0.1, 0.0, -1},
      {"no volume, no scatter", 0.0, -1.0, -1},
      {"an infinite volume", 0.1, INFINITY, -1},
  };
  const size_t before = memory_category_bytes(MEM_UTILITY);
  for (size_t i = 0; i < COUNT(cases); i++) {
    struct ShamMassFunction target;
    struct ShamScatter scatter;
    TEST_ASSERT(sham_capture_log(), "tmpfile() opens a file for the log");
    const int rc = build_curved(cases[i].sigma, cases[i].volume, &target, &scatter);
    const char *log = sham_captured_log();
    TEST_ASSERT(rc == cases[i].status, cases[i].name);
    if (rc != 0 && (cases[i].volume <= 0.0 || isinf(cases[i].volume))) {
      TEST_ASSERT(strstr(log, "Mpc^3 must be finite and positive") != NULL, cases[i].name);
    }
    sham_scatter_free(&scatter);
    sham_mass_function_free(&target);
    TEST_ASSERT(memory_category_bytes(MEM_UTILITY) == before, cases[i].name);
  }

  /* the refused width is printed in full, so it never reads as the limit itself */
  struct ShamMassFunction target;
  struct ShamScatter scatter;
  TEST_ASSERT(sham_capture_log(), "tmpfile() opens a file for the log");
  const int rc = build_curved(1.0000001, VOLUME, &target, &scatter);
  const char *log = sham_captured_log();
  TEST_ASSERT(rc == -1 && strstr(log, "sigma = 1.0000001000000001 dex") != NULL,
              "the message holds the refused width");
  sham_mass_function_free(&target);
  return TEST_PASS;
}

/**
 * @test   test_two_targets_at_once
 * @brief  A table and a Schechter function side by side, each unchanged by the other, then released
 */
int test_two_targets_at_once(void) {
  const size_t before = memory_category_bytes(MEM_UTILITY);
  struct ShamMassFunction targets[2];
  struct ShamScatter scatters[2];
  struct ShamLeakage leakage;
  TEST_ASSERT(build_curved(CURVED_SIGMA, 1.0e6, &targets[0], &scatters[0]) == 0,
              "the first is built");
  TEST_ASSERT(sham_mass_function_schechter(&baldry, 8.0, 0.7, &targets[1]) == 0 &&
                  sham_scatter_build(&targets[1], 0.2, 1.0e6, &scatters[1]) == 0,
              "the second is built");
  struct ShamLeakage second;
  sham_scatter_leakage(&scatters[1], 100, &second);
  TEST_ASSERT(second.has_mass, "the second has a leakage mass");
  TEST_ASSERT_DOUBLE_EQUAL(second.assignable_density, 1.0e-4, 1.0e-13, "100 rows in 10^6 Mpc^3");
  sham_scatter_leakage(&scatters[0], 729, &leakage);
  TEST_ASSERT_DOUBLE_EQUAL(leakage.log_mass, 9.639027708841, 1.0e-9,
                           "the first, used after the second");
  sham_scatter_leakage(&scatters[1], 100, &leakage);
  TEST_ASSERT(leakage.has_mass == second.has_mass && leakage.log_mass == second.log_mass &&
                  leakage.assignable_density == second.assignable_density,
              "the second, used again after the first");

  /* total of the Schechter function: see test_unit_sham_mass_function.c */
  TEST_ASSERT_DOUBLE_EQUAL(sham_mass_function_total(&targets[1]), 3.25173247822879777e-02, 1.0e-14,
                           "the second target");
  sham_scatter_free(&scatters[0]);
  sham_mass_function_free(&targets[0]);
  TEST_ASSERT(memory_category_bytes(MEM_UTILITY) > before, "the second is still held");
  sham_scatter_free(&scatters[1]);
  sham_mass_function_free(&targets[1]);
  TEST_ASSERT(memory_category_bytes(MEM_UTILITY) == before, "every allocation is released");
  check_memory_leaks();
  return TEST_PASS;
}

/** @brief The probability that a standard Gaussian deviate is below a value */
static double normal_below(double z) { return 0.5 * erfc(-z * sqrt(0.5)); }

/** @brief The offset mass that the scatter takes to a mass, which lies between 7 and 14 */
static double offset_taken_to(const struct ShamScatter *scatter, double mass) {
  if (isinf(mass)) {
    return mass;
  }
  double low = 7.0, high = 14.0;
  for (int i = 0; i < 60; i++) {
    const double middle = 0.5 * (low + high);
    if (sham_scatter_offset(scatter, middle, 0.0) < mass) {
      low = middle;
    } else {
      high = middle;
    }
  }
  return low;
}

/**
 * @test   test_masses_follow_the_target
 * @brief  The masses hold the target's count where the deconvolution cannot, and keep their scatter
 *
 * The cases are 0.15 dex on the Baldry function in Millennium's box (500 Mpc/h, h = 0.73), above
 * 10^11.4 h^-2 Msun, and 0.3 dex on a table that falls steeply above 9.5, between 9.9 and 10 in
 * 10^8 Mpc^3. The counts are psi integrated over the deviates. The full-matrix program gives,
 * for the target, the corrected masses and m + sigma g in turn, 8.2058, 8.18 and 12.54, and 23.67,
 * 23.74 and 2659. The spread is checked on the Baldry case.
 */
int test_masses_follow_the_target(void) {
  enum { NUM_DEVIATES = 4000 };
  static const double table_mass[] = {8.0, 9.5, 9.99, 10.0};
  static const double table_phi[] = {-2.0, -2.0, -6.0, -10.0};
  static const int64_t ranks[] = {0, 10, 100};
  const double step = 16.0 / NUM_DEVIATES;
  const struct {
    const char *name;
    bool table;
    double sigma, volume, low, high;
    double expected, tolerance, uncorrected;
  } cases[] = {
      {"Baldry", false, 0.15, sham_box_volume(500.0, 0.73), 11.4 - 2.0 * log10(0.73), INFINITY,
       8.2058, 0.02, 12.54},
      {"steep table", true, 0.3, 1.0e8, 9.9, 10.0, 23.670, 0.02, 2658.7},
  };
  double deviate[NUM_DEVIATES], weight[NUM_DEVIATES];
  for (int i = 0; i < NUM_DEVIATES; i++) {
    deviate[i] = -8.0 + step * (i + 0.5);
    weight[i] = step * exp(-0.5 * deviate[i] * deviate[i]) / sqrt(2.0 * acos(-1.0));
  }

  for (size_t c = 0; c < COUNT(cases); c++) {
    const double sigma = cases[c].sigma, volume = cases[c].volume;
    struct ShamMassFunction target;
    struct ShamScatter scatter;
    TEST_ASSERT((cases[c].table ? sham_mass_function_log_linear(4, table_mass, table_phi, &target)
                                : sham_mass_function_schechter(&baldry, 8.0, 0.73, &target)) == 0 &&
                    sham_scatter_build(&target, sigma, volume, &scatter) == 0,
                cases[c].name);
    const struct ShamMassFunction *intrinsic = sham_scatter_intrinsic(&scatter);

    /* the offset masses that are corrected to the two bounds */
    const double from = offset_taken_to(&scatter, cases[c].low);
    const double to = offset_taken_to(&scatter, cases[c].high);
    double corrected = 0.0, uncorrected = 0.0;
    for (int k = 0; k < intrinsic->num_segments; k++) {
      const double low = intrinsic->edge[k], high = intrinsic->edge[k + 1];
      const double objects = volume * intrinsic->height[k] * (high - low);
      const double centre = 0.5 * (low + high);
      corrected +=
          objects * (normal_below((to - centre) / sigma) - normal_below((from - centre) / sigma));
      uncorrected += objects * (normal_below((cases[c].high - centre) / sigma) -
                                normal_below((cases[c].low - centre) / sigma));
    }
    const double expected =
        volume * sham_mass_function_between(&target, cases[c].low, cases[c].high);
    TEST_ASSERT_DOUBLE_EQUAL(expected / cases[c].expected, 1.0, 1.0e-4, cases[c].name);
    TEST_ASSERT_DOUBLE_EQUAL(corrected / expected, 1.0, cases[c].tolerance, cases[c].name);
    TEST_ASSERT_DOUBLE_EQUAL(uncorrected / cases[c].uncorrected, 1.0, 0.01, cases[c].name);

    for (size_t r = 0; !cases[c].table && r < COUNT(ranks); r++) {
      double log_mass = 0.0, sum = 0.0, squares = 0.0;
      TEST_ASSERT(
          sham_mass_function_inverse(intrinsic, sham_rank_density(ranks[r], volume), &log_mass),
          "the rank is assigned");
      for (int i = 0; i < NUM_DEVIATES; i++) {
        const double offset = sham_scatter_offset(&scatter, log_mass, deviate[i]) - log_mass;
        sum += weight[i] * offset;
        squares += weight[i] * offset * offset;
      }
      TEST_ASSERT_DOUBLE_EQUAL(sqrt(squares - sum * sum), sigma, 0.005, "the spread of a rank");
    }
    sham_scatter_free(&scatter);
    sham_mass_function_free(&target);
  }
  check_memory_leaks();
  return TEST_PASS;
}

int main(void) {
  printf("%s", BLUE);
  printf("============================================================\n");
  printf("Test Suite: shared SHAM scatter\n");
  printf("============================================================\n");
  printf("%s", NC);

  init_memory_system(0);
  initialize_error_handling(LOG_LEVEL_WARNING, NULL);

  TEST_RUN(test_kernel);
  TEST_RUN(test_cell_count);
  TEST_RUN(test_two_cells);
  TEST_RUN(test_power_laws);
  TEST_RUN(test_curved_target);
  TEST_RUN(test_leakage);
  TEST_RUN(test_no_scatter);
  TEST_RUN(test_offsets_leave_the_range);
  TEST_RUN(test_refusals);
  TEST_RUN(test_two_targets_at_once);
  TEST_RUN(test_masses_follow_the_target);

  TEST_SUMMARY();
  return TEST_RESULT();
}
