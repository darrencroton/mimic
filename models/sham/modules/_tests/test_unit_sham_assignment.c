/**
 * @file    test_unit_sham_assignment.c
 * @brief   Unit tests for the assignment of masses and statuses (shared/sham_assignment.h)
 *
 * The target is constant, 10^-3 per Mpc^3 and dex from 10^10 to 10^12 Msun, and the volume 8000
 * Mpc^3, so the target holds 16 objects. Without scatter the mass of rank K is
 * log10 M = 12 - (K + 1/2) / 8, up to K = 15.
 *
 * With 0.1 dex of scatter the masses before it come from a separate Python program: 200 cells of
 * 0.01 dex, the kernel as a full matrix of second differences of G(x) = x Phi(x) + phi(x), 200
 * updates written as matrix products, and the inverse of the sum of the cells above. The deviates
 * and the coupled ranks are from Python too, written from the definitions in sham_random.h and
 * sham_ranking.h.
 */

#include "framework/test_framework.h"
#include "util/error.h"
#include "util/memory.h"

#include <math.h>
#include <stdbool.h>
#include <string.h>

/* Shared SHAM test fixture boilerplate (counters, log capture, rows) */
#include "modules/_tests/sham_test_fixtures.h"

#include "shared/sham_assignment.h"
#include "shared/sham_random.h"

#define COUNT(array) (sizeof(array) / sizeof((array)[0]))

#define SEED 42

/** Volume of sham_test_context(), Mpc^3, and its h */
#define VOLUME 8000.0
#define HUBBLE 0.5

#define MAX_ROWS 24

/** Rows of the cases with scatter: IDs 1 to 12, in order of falling ShamVpeak */
#define NUM_SCATTERED 12

static struct Halo halos[MAX_ROWS];
static struct GalaxyData galaxies[MAX_ROWS];

static const struct ShamFloorRule floor_80 = {.fixed = true, .velocity = 80.0};

/** The target of every case and its scatter; release with free_matched() */
struct Matched {
  struct ShamMassFunction target;
  struct ShamScatter scatter;
};

/** @brief Build a constant target of 10^-3 per Mpc^3 and dex, two dex wide */
static int build_matched(double lowest_mass, double sigma, struct Matched *matched) {
  const double mass[] = {lowest_mass, lowest_mass + 2.0};
  const double phi[] = {-3.0, -3.0};
  if (sham_mass_function_log_linear(2, mass, phi, &matched->target) != 0) {
    return -1;
  }
  return sham_scatter_build(&matched->target, sigma, VOLUME, &matched->scatter);
}

static void free_matched(struct Matched *matched) {
  sham_scatter_free(&matched->scatter);
  sham_mass_function_free(&matched->target);
}

/** What one matching of the first rows gives, by row */
struct Result {
  int status[MAX_ROWS];
  float mass[MAX_ROWS];
  int64_t rank[MAX_ROWS];
  int64_t final_rank[MAX_ROWS];
  double log_mass[MAX_ROWS];
  double deviate[MAX_ROWS];
  double scattered_log_mass[MAX_ROWS];
  struct ShamAssignment totals;
};

/**
 * @brief   Select, rank, couple and assign as a module would
 *
 * The coupling is given no record, so that the final ranks are those the assignment writes.
 */
static int match_into(int64_t count, int snapshot, const char *property, double rho_s,
                      const struct ShamMatchedQuantity *quantity,
                      const struct ShamRowRecord *record, struct Result *result) {
  const struct SnapshotContext ctx = sham_test_context(snapshot);
  struct ShamPopulation catalogue;
  struct ShamSelection selection;
  struct ShamRanking ranking = {0};
  int rc = sham_select_catalogue(&ctx, (count > 0) ? halos : NULL, count, &floor_80, &catalogue,
                                 &selection);
  if (rc == 0) {
    rc = sham_rank_rows(&ctx, &catalogue, sham_find_rank_property(property), NULL, SEED, &ranking,
                        record);
  }
  if (rc == 0) {
    rc = sham_couple_ranks(&ctx, &catalogue, rho_s, SHAM_STREAM_BLACK_HOLE_MASS_COUPLING, SEED,
                           &ranking, NULL);
  }
  if (rc == 0) {
    rc = sham_assign_masses(&ctx, &catalogue, &ranking, quantity, SEED, result->status,
                            result->mass, record, &result->totals);
  }
  sham_ranking_free(&ranking);
  sham_population_free(&catalogue);
  return rc;
}

/** @brief match_into() with every array of the record, or with no record */
static int match(int64_t count, int snapshot, const char *property, double rho_s,
                 const struct ShamMatchedQuantity *quantity, bool recorded, struct Result *result) {
  const struct ShamRowRecord record = {result->rank, result->final_rank, result->log_mass,
                                       result->deviate, result->scattered_log_mass};
  return match_into(count, snapshot, property, rho_s, quantity, recorded ? &record : NULL, result);
}

/** @brief Whether a mass is M h / 1e10 of a recorded log10 M as a float, or a float next to it */
static bool stores(float mass, double scattered_log_mass) {
  const float expected = (float)(pow(10.0, scattered_log_mass) * HUBBLE / 1.0e10);
  return mass == expected || mass == nextafterf(expected, INFINITY) ||
         mass == nextafterf(expected, 0.0f);
}

/** @brief The twelve rows of the cases with scatter, in a given order of their IDs */
static void fill_scattered(const int *ids) {
  for (int i = 0; i < NUM_SCATTERED; i++) {
    sham_test_row(&halos[i], &galaxies[i], i % 2, ids[i], 400.0f - 10.0f * (float)ids[i]);
  }
}

static const int in_order[NUM_SCATTERED] = {1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12};

/** log10 M before a scatter of 0.1 dex, by final rank */
static const double intrinsic_mass[NUM_SCATTERED] = {
    11.988340319364, 11.930636561302, 11.761933198431, 11.655623750652,
    11.520684822302, 11.400380310355, 11.273654760017, 11.148949033524,
    11.024396099608, 10.898414384104, 10.775122607261, 10.647222976485};

/**
 * @test   test_masses_without_scatter
 * @brief  Twenty eligible rows on a target of sixteen objects, with an orphan and a slow halo
 *         besides
 */
int test_masses_without_scatter(void) {
  /* M h / 1e10 at h = 0.5 for log10 M = 12 - (K + 1/2) / 8 */
  static const float expected[16] = {43.2982162f, 32.4690816f, 24.3483763f,  18.2587064f,
                                     13.6920982f, 10.2676251f, 7.69963263f,  5.77390992f,
                                     4.32982162f, 3.24690816f, 2.43483763f,  1.82587064f,
                                     1.36920982f, 1.02676251f, 0.769963263f, 0.577390992f};
  for (int i = 0; i < 20; i++) {
    sham_test_row(&halos[i], &galaxies[i], i % 2, i + 1, 400.0f - 10.0f * (float)i);
  }
  sham_test_row(&halos[20], &galaxies[20], 2, 21, 390.0f); /* a lost subhalo */
  sham_test_row(&halos[21], &galaxies[21], 0, 22, 79.0f);  /* below the floor */
  struct Matched matched;
  TEST_ASSERT_EQUAL(build_matched(10.0, 0.0, &matched), 0, "the target is built");
  const struct ShamMatchedQuantity stars = {"stellar mass", SHAM_STREAM_STELLAR_MASS_SCATTER, false,
                                            &matched.scatter};
  struct Result result;
  memset(&result, 0x55, sizeof(result));
  TEST_ASSERT_EQUAL(match(22, 5, "vpeak", 1.0, &stars, true, &result), 0, "matched");
  char label[256];
  for (int i = 0; i < 22; i++) {
    snprintf(label, sizeof(label), "row %d, ID %d", i, i + 1);
    const bool assigned = i < 16;
    const int status = assigned ? 1 : (i < 20) ? -2 : 0;
    TEST_ASSERT_EQUAL(result.status[i], status, label);
    TEST_ASSERT_EQUAL(result.final_rank[i], (i < 20) ? i : -1, label);
    if (assigned) {
      TEST_ASSERT_DOUBLE_EQUAL(result.mass[i] / expected[i], 1.0, 1.0e-6, label);
      TEST_ASSERT_DOUBLE_EQUAL(result.log_mass[i], 12.0 - (i + 0.5) / 8.0, 1.0e-12, "its log");
      TEST_ASSERT(result.scattered_log_mass[i] == result.log_mass[i], "nothing is added");
      TEST_ASSERT(stores(result.mass[i], result.scattered_log_mass[i]), "stored to a float");
    } else {
      TEST_ASSERT(result.mass[i] == 0.0f, "no mass");
      TEST_ASSERT(isnan(result.log_mass[i]) && isnan(result.deviate[i]) &&
                      isnan(result.scattered_log_mass[i]),
                  "nor anything recorded of one");
    }
  }
  const struct ShamAssignment *totals = &result.totals;
  TEST_ASSERT(totals->num_assigned == 16 && totals->num_not_in_catalogue == 2 &&
                  totals->num_unresolved == 0 && totals->num_beyond_target == 4,
              "the numbers in each status");
  /* the rows would fill 20 / 8000, more than the target holds */
  TEST_ASSERT_DOUBLE_EQUAL(totals->leakage.assignable_density, 2.0e-3, 1.0e-16, "all of it");
  TEST_ASSERT(totals->leakage.has_mass && totals->leakage.log_mass == 10.0, "its lower end");
  TEST_ASSERT(!totals->has_reconvolution_error, "there is no scatter to remove");
  free_matched(&matched);
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_unresolved_rows
 * @brief  An unresolved row has no mass though the target reaches its rank, and none above it moves
 *
 * The hashes of the major-merger mass put the IDs 1 to 5 in the order 4, 3, 2, 1, 5.
 */
int test_unresolved_rows(void) {
  static const double merger_mass[5] = {7.0, 0.0, 9.0, 0.0, 3.0};
  static const bool resolved[5] = {false, true, false, true, true};
  static const int64_t rank[5] = {4, 2, 3, 1, 0};
  for (int i = 0; i < 5; i++) {
    sham_test_row(&halos[i], &galaxies[i], 0, i + 1, 200.0f);
    galaxies[i].ShamMajorMergerMass = merger_mass[i];
    galaxies[i].ShamSnapResolved = resolved[i] ? 2 : -1;
  }
  struct Matched matched;
  TEST_ASSERT_EQUAL(build_matched(10.0, 0.0, &matched), 0, "the target is built");
  const struct ShamMatchedQuantity holes = {"black hole mass", SHAM_STREAM_BLACK_HOLE_MASS_SCATTER,
                                            false, &matched.scatter};
  struct Result result;
  TEST_ASSERT_EQUAL(match(5, 5, "major_merger_mass", 1.0, &holes, true, &result), 0, "matched");
  for (int i = 0; i < 5; i++) {
    TEST_ASSERT_EQUAL(result.rank[i], rank[i], "a rank");
    TEST_ASSERT_EQUAL(result.status[i], resolved[i] ? 1 : -1, "a status");
    if (resolved[i]) {
      TEST_ASSERT_DOUBLE_EQUAL(result.log_mass[i], 12.0 - ((double)rank[i] + 0.5) / 8.0, 1.0e-12,
                               "a mass");
      TEST_ASSERT(stores(result.mass[i], result.scattered_log_mass[i]), "stored to a float");
    } else {
      TEST_ASSERT(result.mass[i] == 0.0f, "no mass");
    }
  }
  TEST_ASSERT(result.totals.num_assigned == 3 && result.totals.num_unresolved == 2, "the numbers");
  /* 3 resolved rows in 8000 Mpc^3 reach down to 12 - 3 / 8 */
  TEST_ASSERT_DOUBLE_EQUAL(result.totals.leakage.assignable_density, 3.75e-4, 1.0e-17, "density");
  TEST_ASSERT_DOUBLE_EQUAL(result.totals.leakage.log_mass, 11.625, 1.0e-12, "its mass");

  for (int i = 0; i < 5; i++) {
    galaxies[i].ShamSnapResolved = -1;
  }
  TEST_ASSERT_EQUAL(match(5, 5, "major_merger_mass", 1.0, &holes, false, &result), 0,
                    "none resolved");
  for (int i = 0; i < 5; i++) {
    TEST_ASSERT(result.status[i] == -1 && result.mass[i] == 0.0f, "no row has a mass");
  }
  TEST_ASSERT(result.totals.num_unresolved == 5 && !result.totals.leakage.has_mass,
              "nothing is assignable");
  free_matched(&matched);
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_unresolved_beyond_target
 * @brief  Seventeen resolved rows and three unresolved on a target of sixteen objects: the last
 *         resolved one is beyond the target, and the others, whose ranks are too, are unresolved
 */
int test_unresolved_beyond_target(void) {
  static const int status[20] = {1, 1, -1, 1, 1, 1, 1, 1, 1, -1, 1, 1, 1, -1, 1, 1, 1, 1, 1, -2};
  /* of a resolved row; the unresolved hold 17 to 19, in the order of their hashes */
  static const int64_t rank[20] = {0, 1, -1, 2,  3,  4,  5,  6,  7,  -1,
                                   8, 9, 10, -1, 11, 12, 13, 14, 15, 16};
  for (int i = 0; i < 20; i++) {
    sham_test_row(&halos[i], &galaxies[i], i % 2, i + 1, 200.0f);
    galaxies[i].ShamMajorMergerMass = 100.0 - i;
    galaxies[i].ShamSnapResolved = (status[i] == -1) ? -1 : 2;
  }
  struct Matched matched;
  TEST_ASSERT_EQUAL(build_matched(10.0, 0.0, &matched), 0, "the target is built");
  const struct ShamMatchedQuantity holes = {"black hole mass", SHAM_STREAM_BLACK_HOLE_MASS_SCATTER,
                                            false, &matched.scatter};
  struct Result result;
  memset(&result, 0x55, sizeof(result));
  TEST_ASSERT_EQUAL(match(20, 5, "major_merger_mass", 1.0, &holes, true, &result), 0, "matched");
  for (int i = 0; i < 20; i++) {
    TEST_ASSERT_EQUAL(result.status[i], status[i], "a status");
    if (status[i] == -1) {
      TEST_ASSERT(result.final_rank[i] >= 17 && result.final_rank[i] <= 19, "ranked last");
    } else {
      TEST_ASSERT_EQUAL(result.final_rank[i], rank[i], "a rank");
    }
    if (status[i] == 1) {
      TEST_ASSERT_DOUBLE_EQUAL(result.log_mass[i], 12.0 - ((double)rank[i] + 0.5) / 8.0, 1.0e-12,
                               "a mass");
      TEST_ASSERT(stores(result.mass[i], result.scattered_log_mass[i]), "stored to a float");
    } else {
      TEST_ASSERT(result.mass[i] == 0.0f && isnan(result.log_mass[i]), "no mass");
    }
  }
  const struct ShamAssignment *totals = &result.totals;
  TEST_ASSERT(totals->num_assigned == 16 && totals->num_not_in_catalogue == 0 &&
                  totals->num_unresolved == 3 && totals->num_beyond_target == 1,
              "the numbers in each status");
  /* 17 resolved rows in 8000 Mpc^3 are more than the target holds */
  TEST_ASSERT_DOUBLE_EQUAL(totals->leakage.assignable_density, 2.0e-3, 1.0e-16, "all of it");
  TEST_ASSERT(totals->leakage.has_mass && totals->leakage.log_mass == 10.0, "its lower end");
  free_matched(&matched);
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_scattered_masses
 * @brief  The masses, deviates and totals of twelve rows with 0.1 dex of scatter
 */
int test_scattered_masses(void) {
  static const float expected[NUM_SCATTERED] = {48.0337412f, 35.991065f,  35.5497627f, 17.8228012f,
                                                18.8957361f, 9.85937855f, 7.10540363f, 9.60340781f,
                                                4.99878844f, 4.17092089f, 2.94790712f, 1.86177483f};
  static const double deviate[NUM_SCATTERED] = {
      -0.0576390979724879, -0.73411867154998, 0.899335038298662,   -1.03617791829809,
      0.567089893975836,   -1.05500773180775, -1.21036011068223,   1.34506333977793,
      -0.245013467624042,  0.228475640565045, -0.0457881486818341, -0.762658272002153};
  struct Matched matched;
  TEST_ASSERT_EQUAL(build_matched(10.0, 0.1, &matched), 0, "the target is built");
  const struct ShamMatchedQuantity stars = {"stellar mass", SHAM_STREAM_STELLAR_MASS_SCATTER, false,
                                            &matched.scatter};
  fill_scattered(in_order);
  struct Result result;
  TEST_ASSERT_EQUAL(match(NUM_SCATTERED, 5, "vpeak", 1.0, &stars, true, &result), 0, "matched");
  for (int i = 0; i < NUM_SCATTERED; i++) {
    TEST_ASSERT_EQUAL(result.status[i], 1, "assigned");
    TEST_ASSERT_DOUBLE_EQUAL(result.log_mass[i], intrinsic_mass[i], 1.0e-9, "before scatter");
    TEST_ASSERT_DOUBLE_EQUAL(result.deviate[i], deviate[i], 1.0e-13, "the deviate");
    TEST_ASSERT_DOUBLE_EQUAL(result.scattered_log_mass[i], intrinsic_mass[i] + 0.1 * deviate[i],
                             1.0e-9, "after scatter");
    TEST_ASSERT_DOUBLE_EQUAL(result.mass[i] / expected[i], 1.0, 1.0e-6, "the stored mass");
    TEST_ASSERT(stores(result.mass[i], result.scattered_log_mass[i]), "stored to a float");
  }
  const struct ShamAssignment *totals = &result.totals;
  TEST_ASSERT(totals->has_reconvolution_error, "the error is available");
  TEST_ASSERT_DOUBLE_EQUAL(totals->reconvolution_error, 9.785860507e-3, 1.0e-9, "the error");
  TEST_ASSERT_DOUBLE_EQUAL(totals->leakage.assignable_density, 1.5e-3, 1.0e-16, "12 / 8000");
  TEST_ASSERT(totals->leakage.has_mass, "the leakage mass is available");
  TEST_ASSERT_DOUBLE_EQUAL(totals->leakage.log_mass, 10.75, 1.0e-9, "the leakage mass");
  free_matched(&matched);
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_coupled_masses
 * @brief  The coupled order sets the masses; the scatter then has its own draws and moves no rank
 */
int test_coupled_masses(void) {
  static const int64_t coupled[NUM_SCATTERED] = {0, 1, 4, 6, 10, 2, 9, 5, 3, 8, 11, 7};
  static const double deviate[NUM_SCATTERED] = {
      0.858902609034033,  -0.49642806833018,  -0.294081140695554, -0.0548463849119065,
      -0.909327007647097, -0.829939526310736, -0.462688648010196, -1.49829889170552,
      -0.203842260706292, -0.886927646173091, -0.825777187108041, -1.17429976806641};
  struct Matched matched;
  TEST_ASSERT_EQUAL(build_matched(10.0, 0.1, &matched), 0, "the target is built");
  struct ShamMatchedQuantity holes = {"black hole mass", SHAM_STREAM_BLACK_HOLE_MASS_SCATTER, false,
                                      &matched.scatter};
  fill_scattered(in_order);
  struct Result result;
  TEST_ASSERT_EQUAL(match(NUM_SCATTERED, 5, "vpeak", 0.6, &holes, true, &result), 0, "matched");
  for (int i = 0; i < NUM_SCATTERED; i++) {
    TEST_ASSERT_EQUAL(result.rank[i], i, "the rank before coupling");
    TEST_ASSERT_EQUAL(result.final_rank[i], coupled[i], "the rank after it");
    TEST_ASSERT_DOUBLE_EQUAL(result.log_mass[i], intrinsic_mass[coupled[i]], 1.0e-9,
                             "the mass of that rank");
    TEST_ASSERT_DOUBLE_EQUAL(result.deviate[i], deviate[i], 1.0e-13, "the deviate");
    TEST_ASSERT_DOUBLE_EQUAL(result.scattered_log_mass[i],
                             intrinsic_mass[coupled[i]] + 0.1 * deviate[i], 1.0e-9,
                             "the scatter comes last");
    TEST_ASSERT(stores(result.mass[i], result.scattered_log_mass[i]), "stored to a float");
  }

  /* a persistent scatter leaves the coupling as it is */
  holes.persistent_scatter = true;
  TEST_ASSERT_EQUAL(match(NUM_SCATTERED, 5, "vpeak", 0.6, &holes, true, &result), 0, "matched");
  for (int i = 0; i < NUM_SCATTERED; i++) {
    TEST_ASSERT_EQUAL(result.final_rank[i], coupled[i], "the coupling is never persistent");
  }
  free_matched(&matched);
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_scatter_streams
 * @brief  The deviates of IDs 1 to 3 for both quantities, persistent and not, at two snapshots
 */
int test_scatter_streams(void) {
  static const struct {
    const char *stream;
    bool persistent;
    int snapshot;
    double deviate[3];
  } cases[] = {
      {SHAM_STREAM_STELLAR_MASS_SCATTER,
       false,
       5,
       {-0.0576390979724879, -0.73411867154998, 0.899335038298662}},
      {SHAM_STREAM_STELLAR_MASS_SCATTER,
       false,
       6,
       {0.0451297399122631, -0.249560253918675, 0.220697564385286}},
      {SHAM_STREAM_STELLAR_MASS_SCATTER,
       true,
       5,
       {0.0867825395247821, 1.3079576770015, 1.23819258194659}},
      {SHAM_STREAM_STELLAR_MASS_SCATTER,
       true,
       6,
       {0.0867825395247821, 1.3079576770015, 1.23819258194659}},
      {SHAM_STREAM_BLACK_HOLE_MASS_SCATTER,
       false,
       5,
       {0.858902609034033, -0.49642806833018, -0.294081140695554}},
      {SHAM_STREAM_BLACK_HOLE_MASS_SCATTER,
       false,
       6,
       {0.341907433149479, -0.650238622782278, 0.768334671239102}},
      {SHAM_STREAM_BLACK_HOLE_MASS_SCATTER,
       true,
       5,
       {0.303186561339893, 1.21836478198257, -0.203378143438747}},
      {SHAM_STREAM_BLACK_HOLE_MASS_SCATTER,
       true,
       6,
       {0.303186561339893, 1.21836478198257, -0.203378143438747}},
  };
  struct Matched matched;
  TEST_ASSERT_EQUAL(build_matched(10.0, 0.1, &matched), 0, "the target is built");
  fill_scattered(in_order);
  for (size_t c = 0; c < COUNT(cases); c++) {
    const struct ShamMatchedQuantity quantity = {"mass", cases[c].stream, cases[c].persistent,
                                                 &matched.scatter};
    struct Result result;
    TEST_ASSERT_EQUAL(
        match(NUM_SCATTERED, cases[c].snapshot, "vpeak", 1.0, &quantity, true, &result), 0,
        "matched");
    for (int i = 0; i < 3; i++) {
      char label[256];
      snprintf(label, sizeof(label), "%s persistent=%d snapshot=%d ID=%d", cases[c].stream,
               cases[c].persistent, cases[c].snapshot, i + 1);
      TEST_ASSERT_DOUBLE_EQUAL(result.deviate[i], cases[c].deviate[i], 1.0e-13, label);
    }
  }
  free_matched(&matched);
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_order_and_record
 * @brief  A record leaves the masses and statuses as they are, and shuffled rows keep their masses,
 *         statuses, ranks and scattered masses by ID
 *
 * A row below the floor stands last in the first order and in the middle of the other.
 */
int test_order_and_record(void) {
  enum { NUM_ROWS = NUM_SCATTERED + 1, SLOW = NUM_ROWS };
  static const int shuffled[NUM_ROWS] = {6, 11, 4, 9, 2, 7, SLOW, 12, 5, 10, 3, 8, 1};
  struct Matched matched;
  TEST_ASSERT_EQUAL(build_matched(10.0, 0.1, &matched), 0, "the target is built");
  const struct ShamMatchedQuantity holes = {"black hole mass", SHAM_STREAM_BLACK_HOLE_MASS_SCATTER,
                                            false, &matched.scatter};
  struct Result plain, recorded, moved;
  fill_scattered(in_order);
  sham_test_row(&halos[NUM_SCATTERED], &galaxies[NUM_SCATTERED], 0, SLOW, 79.0f);
  TEST_ASSERT_EQUAL(match(NUM_ROWS, 5, "vpeak", 0.6, &holes, false, &plain), 0, "plain");
  TEST_ASSERT_EQUAL(match(NUM_ROWS, 5, "vpeak", 0.6, &holes, true, &recorded), 0, "recorded");
  for (int i = 0; i < NUM_ROWS; i++) {
    const int id = shuffled[i];
    const float vpeak = (id == SLOW) ? 79.0f : 400.0f - 10.0f * (float)id;
    sham_test_row(&halos[i], &galaxies[i], i % 2, id, vpeak);
  }
  TEST_ASSERT_EQUAL(match(NUM_ROWS, 5, "vpeak", 0.6, &holes, true, &moved), 0, "shuffled");
  TEST_ASSERT(plain.mass[0] > 0.0f && plain.status[SLOW - 1] == 0,
              "there are masses to compare, and a row without one");
  TEST_ASSERT(memcmp(plain.mass, recorded.mass, NUM_ROWS * sizeof(float)) == 0, "masses");
  TEST_ASSERT(memcmp(plain.status, recorded.status, NUM_ROWS * sizeof(int)) == 0, "statuses");
  for (int i = 0; i < NUM_ROWS; i++) {
    const int original = shuffled[i] - 1;
    TEST_ASSERT(moved.mass[i] == recorded.mass[original] &&
                    moved.status[i] == recorded.status[original] &&
                    moved.rank[i] == recorded.rank[original] &&
                    moved.final_rank[i] == recorded.final_rank[original] &&
                    memcmp(&moved.scattered_log_mass[i], &recorded.scattered_log_mass[original],
                           sizeof(double)) == 0,
                "a row's results go with its ID");
  }
  TEST_ASSERT(plain.totals.num_assigned == moved.totals.num_assigned &&
                  plain.totals.leakage.log_mass == moved.totals.leakage.log_mass,
              "the totals");
  free_matched(&matched);
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_partial_record
 * @brief  Each array of the record can be left out, and the others are filled as in a whole one
 */
int test_partial_record(void) {
  enum { NUM_ROWS = NUM_SCATTERED + 1 };
  struct Matched matched;
  TEST_ASSERT_EQUAL(build_matched(10.0, 0.1, &matched), 0, "the target is built");
  const struct ShamMatchedQuantity holes = {"black hole mass", SHAM_STREAM_BLACK_HOLE_MASS_SCATTER,
                                            false, &matched.scatter};
  fill_scattered(in_order);
  sham_test_row(&halos[NUM_SCATTERED], &galaxies[NUM_SCATTERED], 0, NUM_ROWS, 79.0f);
  struct Result whole;
  TEST_ASSERT_EQUAL(match(NUM_ROWS, 5, "vpeak", 0.6, &holes, true, &whole), 0, "a whole record");
  /* bit b of a case: array b of the record is wanted */
  for (unsigned int wanted = 0; wanted < 32; wanted++) {
    char label[256];
    snprintf(label, sizeof(label), "record mask %#x", wanted);
    struct Result part, untouched;
    memset(&part, 0x55, sizeof(part));
    memset(&untouched, 0x55, sizeof(untouched));
    const struct ShamRowRecord record = {
        .rank = (wanted & 1u) ? part.rank : NULL,
        .final_rank = (wanted & 2u) ? part.final_rank : NULL,
        .log_mass = (wanted & 4u) ? part.log_mass : NULL,
        .deviate = (wanted & 8u) ? part.deviate : NULL,
        .scattered_log_mass = (wanted & 16u) ? part.scattered_log_mass : NULL,
    };
    TEST_ASSERT_EQUAL(match_into(NUM_ROWS, 5, "vpeak", 0.6, &holes, &record, &part), 0, label);
    const struct {
      const char *name;
      const void *found, *whole, *untouched;
      size_t size;
    } arrays[] = {
        {"rank", part.rank, whole.rank, untouched.rank, sizeof(part.rank[0])},
        {"final_rank", part.final_rank, whole.final_rank, untouched.final_rank,
         sizeof(part.final_rank[0])},
        {"log_mass", part.log_mass, whole.log_mass, untouched.log_mass, sizeof(part.log_mass[0])},
        {"deviate", part.deviate, whole.deviate, untouched.deviate, sizeof(part.deviate[0])},
        {"scattered_log_mass", part.scattered_log_mass, whole.scattered_log_mass,
         untouched.scattered_log_mass, sizeof(part.scattered_log_mass[0])},
    };
    for (size_t b = 0; b < COUNT(arrays); b++) {
      const void *expected = ((wanted >> b) & 1u) ? arrays[b].whole : arrays[b].untouched;
      char array_label[256];
      snprintf(array_label, sizeof(array_label), "record mask %#x, %s", wanted, arrays[b].name);
      TEST_ASSERT(memcmp(arrays[b].found, expected, NUM_ROWS * arrays[b].size) == 0, array_label);
    }
    TEST_ASSERT(memcmp(part.mass, whole.mass, NUM_ROWS * sizeof(float)) == 0, label);
    TEST_ASSERT(memcmp(part.status, whole.status, NUM_ROWS * sizeof(int)) == 0, label);
  }
  free_matched(&matched);
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_ranking_of_other_rows
 * @brief  A ranking of another number of rows than the population is refused, leaves the
 *         rows' outputs as they were and clears the totals
 */
int test_ranking_of_other_rows(void) {
  struct Matched matched;
  TEST_ASSERT_EQUAL(build_matched(10.0, 0.0, &matched), 0, "the target is built");
  const struct ShamMatchedQuantity stars = {"stellar mass", SHAM_STREAM_STELLAR_MASS_SCATTER, false,
                                            &matched.scatter};
  fill_scattered(in_order);
  const struct SnapshotContext ctx = sham_test_context(5);
  struct ShamPopulation catalogue;
  struct ShamSelection selection;
  struct ShamRanking ranking;
  TEST_ASSERT_EQUAL(
      sham_select_catalogue(&ctx, halos, NUM_SCATTERED, &floor_80, &catalogue, &selection), 0,
      "selected");
  TEST_ASSERT_EQUAL(sham_rank_rows(&ctx, &catalogue, sham_find_rank_property("vpeak"), NULL, SEED,
                                   &ranking, NULL),
                    0, "ranked");
  catalogue.count = NUM_SCATTERED - 1;
  struct Result result, untouched;
  memset(&result, 0x55, sizeof(result));
  memset(&untouched, 0x55, sizeof(untouched));
  memset(&untouched.totals, 0, sizeof(untouched.totals));
  const struct ShamRowRecord record = {result.rank, result.final_rank, result.log_mass,
                                       result.deviate, result.scattered_log_mass};
  TEST_ASSERT(sham_capture_log(), "a log file is needed");
  const int rc = sham_assign_masses(&ctx, &catalogue, &ranking, &stars, SEED, result.status,
                                    result.mass, &record, &result.totals);
  const char *log = sham_captured_log();
  TEST_ASSERT(rc != 0, "refused");
  TEST_ASSERT(strstr(log, "SHAM assign: 12 ranks for a population of 11 rows") != NULL, "and why");
  TEST_ASSERT(memcmp(&result, &untouched, sizeof(result)) == 0,
              "nothing is written but empty totals");
  sham_ranking_free(&ranking);
  sham_population_free(&catalogue);
  free_matched(&matched);
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_mass_that_cannot_be_stored
 * @brief  A mass beyond a float fails the snapshot, names its row and leaves what the assignment
 *         writes for each row as it was: status, mass, final rank, the masses before and after
 *         scatter and the deviate (the rank before coupling is the ranking's, not checked here)
 *
 * From 10^47 to 10^49 Msun, masses above 10^48.83 Msun = 3.4e38 x 1e10 / 0.5 are too large: rank 0
 * at 48.94 and rank 1 at 48.81 lie on the two sides.
 */
int test_mass_that_cannot_be_stored(void) {
  sham_test_row(&halos[0], &galaxies[0], 0, 31, 200.0f);
  sham_test_row(&halos[1], &galaxies[1], 0, 32, 300.0f);
  struct Matched matched;
  TEST_ASSERT_EQUAL(build_matched(47.0, 0.0, &matched), 0, "the target is built");
  const struct ShamMatchedQuantity stars = {"stellar mass", SHAM_STREAM_STELLAR_MASS_SCATTER, false,
                                            &matched.scatter};
  struct Result result;
  for (int i = 0; i < 2; i++) {
    result.status[i] = -99;
    result.mass[i] = -99.0f;
    result.final_rank[i] = -99;
    result.log_mass[i] = -99.0;
    result.deviate[i] = -99.0;
    result.scattered_log_mass[i] = -99.0;
  }
  TEST_ASSERT(sham_capture_log(), "a log file is needed");
  const int rc = match(2, 5, "vpeak", 1.0, &stars, true, &result);
  const char *log = sham_captured_log();
  TEST_ASSERT(rc != 0, "the snapshot fails");
  TEST_ASSERT(strstr(log, "row 1 (UniqueGalaxyID 32)") != NULL, "the row is named");
  TEST_ASSERT(strstr(log, "UniqueGalaxyID 31") == NULL, "the other can be stored");
  for (int i = 0; i < 2; i++) {
    TEST_ASSERT(result.status[i] == -99 && result.mass[i] == -99.0f &&
                    result.final_rank[i] == -99 && result.log_mass[i] == -99.0 &&
                    result.deviate[i] == -99.0 && result.scattered_log_mass[i] == -99.0,
                "status, mass, final rank, masses and deviate are untouched");
  }
  TEST_ASSERT_EQUAL(result.totals.num_assigned, 0, "nor counted");
  free_matched(&matched);
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_empty_catalogue
 * @brief  No rows, and rows that are all below the floor, are matched to nothing without failing
 */
int test_empty_catalogue(void) {
  struct Matched matched;
  TEST_ASSERT_EQUAL(build_matched(10.0, 0.1, &matched), 0, "the target is built");
  const struct ShamMatchedQuantity holes = {"black hole mass", SHAM_STREAM_BLACK_HOLE_MASS_SCATTER,
                                            false, &matched.scatter};
  struct Result result;
  TEST_ASSERT_EQUAL(match(0, 5, "vpeak", 0.6, &holes, true, &result), 0, "no rows");
  TEST_ASSERT(result.totals.num_assigned == 0 && result.totals.num_not_in_catalogue == 0 &&
                  !result.totals.leakage.has_mass,
              "nothing to count");

  sham_test_row(&halos[0], &galaxies[0], 0, 1, 79.0f);
  result.status[0] = -99;
  result.mass[0] = -99.0f;
  TEST_ASSERT_EQUAL(match(1, 5, "vpeak", 0.6, &holes, true, &result), 0, "none above the floor");
  TEST_ASSERT(result.status[0] == 0 && result.mass[0] == 0.0f, "it is not in the catalogue");
  TEST_ASSERT_EQUAL(result.totals.num_not_in_catalogue, 1, "and is counted there");
  free_matched(&matched);
  check_memory_leaks();
  return TEST_PASS;
}

int main(void) {
  printf("%s", BLUE);
  printf("============================================================\n");
  printf("Test Suite: shared SHAM assignment\n");
  printf("============================================================\n");
  printf("%s", NC);

  init_memory_system(0);
  initialize_error_handling(LOG_LEVEL_WARNING, NULL);

  TEST_RUN(test_masses_without_scatter);
  TEST_RUN(test_unresolved_rows);
  TEST_RUN(test_unresolved_beyond_target);
  TEST_RUN(test_scattered_masses);
  TEST_RUN(test_coupled_masses);
  TEST_RUN(test_scatter_streams);
  TEST_RUN(test_order_and_record);
  TEST_RUN(test_partial_record);
  TEST_RUN(test_ranking_of_other_rows);
  TEST_RUN(test_mass_that_cannot_be_stored);
  TEST_RUN(test_empty_catalogue);

  TEST_SUMMARY();
  return TEST_RESULT();
}
