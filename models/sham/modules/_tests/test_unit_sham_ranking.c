/**
 * @file    test_unit_sham_ranking.c
 * @brief   Unit tests for the rank properties, ranking and coupling (shared/sham_rank_property.h
 * and shared/sham_ranking.h)
 *
 * The expected ranks come from a separate Python program written from the definitions in
 * sham_random.h, sham_rank_property.h and sham_ranking.h: Python's integers for the hashes, its
 * sorted() on the value and the hash for the order, and for Phi^-1 a Newton solution of the series
 * Phi(x) = 1/2 + phi(x) (x + x^3 / 3 + x^5 / (3 5) + ...) in 60-digit decimals.
 */

#include "framework/test_framework.h"
#include "util/error.h"
#include "util/memory.h"

#include <math.h>
#include <stdbool.h>
#include <string.h>

/* Shared SHAM test fixture boilerplate (counters, log capture, rows) */
#include "modules/_tests/sham_test_fixtures.h"

#include "shared/sham_random.h"
#include "shared/sham_ranking.h"

#define COUNT(array) (sizeof(array) / sizeof((array)[0]))

/** Snapshot every case ranks at, unless it says otherwise */
#define SNAPSHOT 5

#define SEED 42

#define MAX_ROWS 12

static struct Halo halos[MAX_ROWS];
static struct GalaxyData galaxies[MAX_ROWS];
static int64_t rows[MAX_ROWS];

/** @brief Every one of the first rows, as a population a caller supplies itself */
static struct ShamPopulation whole_snapshot(int64_t count) {
  for (int64_t i = 0; i < count; i++) {
    rows[i] = i;
  }
  const struct ShamPopulation population = {halos, count, rows, count};
  return population;
}

/** @brief Rank the first rows; ranks receives each row's rank */
static int rank_rows(int64_t count, const char *property,
                     const struct ShamRankParameters *parameters, int64_t seed, int64_t *ranks,
                     int64_t *num_resolved) {
  const struct SnapshotContext ctx = sham_test_context(SNAPSHOT);
  const struct ShamPopulation population = whole_snapshot(count);
  const struct ShamRowRecord record = {.rank = ranks};
  struct ShamRanking ranking;
  const int rc = sham_rank_rows(&ctx, &population, sham_find_rank_property(property), parameters,
                                seed, &ranking, &record);
  if (num_resolved != NULL) {
    *num_resolved = ranking.num_resolved;
  }
  sham_ranking_free(&ranking);
  return rc;
}

/** @brief Write rows of equal velocity, their IDs first, first + step, ... */
static void fill_equal(int count, int first, int step) {
  for (int i = 0; i < count; i++) {
    sham_test_row(&halos[i], &galaxies[i], 0, first + step * i, 200.0f);
  }
}

// ============================================================================
// PROPERTIES
// ============================================================================

/** Six haloes. Six of the properties tie two resolved ones, and four leave some unresolved */
static const struct {
  int id;
  float vpeak, mpeak, vmax;
  double mvir;
  float vmax_at_peak;
  double vvir_at_peak;
  int snap_resolved;
  double merger_mass;
  float history[SHAM_TEST_CONTEXT_SNAPSHOTS]; /* entries after snapshot 5 are not to be read */
} haloes[] = {
    {101, 300, 50, 250, 40.0, 280, 200, 2, 5.0, {-1, 10, 20, -1, 50, 50, 1000, -1}},
    {102, 300, 80, 300, 80.0, 300, 250, 4, 0.0, {-1, -1, 10, 40, 80, 80, -1, -1}},
    {103, 150, 20, 150, 20.000000001, 0, 100, -1, 7.0, {-1, -1, -1, -1, 15, 20, -1, -1}},
    {104, 200, 20, 120, 20.0, 160, 0, 3, 0.0, {0, -1, 0, 0, 20, 20, -1, -1}},
    {105, 100, 90, 90, 60.0, 280, 200, 1, 12.5, {-1, 30, 45, 45, 60, 90, -1, -1}},
    {106, 90, 0, 90, 0.0, 90, 90, -1, 0.0, {-1, -1, -1, -1, -1, 0, -1, -1}},
};
#define NUM_HALOES 6

static void fill_haloes(void) {
  for (int i = 0; i < NUM_HALOES; i++) {
    struct GalaxyData *galaxy = &galaxies[i];
    sham_test_row(&halos[i], galaxy, i % 2, haloes[i].id, haloes[i].vpeak);
    halos[i].Vmax = haloes[i].vmax;
    halos[i].Mvir = haloes[i].mvir;
    galaxy->ShamMpeak = haloes[i].mpeak;
    galaxy->ShamVmaxAtMpeak = haloes[i].vmax_at_peak;
    galaxy->ShamVvirAtMpeak = haloes[i].vvir_at_peak;
    galaxy->ShamSnapResolved = haloes[i].snap_resolved;
    galaxy->ShamMajorMergerMass = haloes[i].merger_mass;
    /* a simulation may have fewer snapshots than the fixture */
    for (int s = 0; s < SHAM_TEST_CONTEXT_SNAPSHOTS && s < MIMIC_SNAPSHOT_ARRAY_LENGTH; s++) {
      galaxy->ShamMpeakHistory[s] = haloes[i].history[s];
    }
  }
}

/** The parameters every property is tested with; each reads its own */
static const struct ShamRankParameters test_parameters = {.alpha = 0.5, .epoch = 3};

/** What each property gives for the six haloes; an unresolved value is NAN */
static const struct {
  const char *name;
  double value[NUM_HALOES];
  int64_t rank[NUM_HALOES];
  int64_t num_resolved;
} expectations[] = {
    {"vpeak", {300, 300, 150, 200, 100, 90}, {0, 1, 3, 2, 4, 5}, 6},
    {"mpeak", {50, 80, 20, 20, 90, 0}, {2, 1, 3, 4, 0, 5}, 6},
    {"vmax", {250, 300, 150, 120, 90, 90}, {1, 0, 2, 3, 5, 4}, 6},
    /* 20.000000001 and 20 are one float, so their hashes settle it */
    {"mvir", {40, 80, 20.000000001, 20, 60, 0}, {2, 0, 4, 3, 1, 5}, 6},
    /* 200 sqrt(280 / 200) and 250 sqrt(300 / 250); one velocity of 103 and of 104 is zero */
    {"valpha",
     {236.64319132398465, 273.86127875258306, NAN, NAN, 236.64319132398465, 90},
     {2, 0, 4, 5, 1, 3},
     4},
    /* 104 is resolved with a mass of zero, and its hash is the largest of the last four */
    {"mass_at_epoch", {20, NAN, NAN, 0, 45, NAN}, {1, 4, 5, 2, 0, 3}, 3},
    {"major_merger_mass", {5, 0, NAN, 0, 12.5, NAN}, {1, 2, 4, 3, 0, 5}, 4},
    /* 101: 4 - 2.5 ln(25 / 20) / ln(50 / 20). 102 and 105 reach exactly half at snapshots 3 and 2.
       103 begins above half, the entry of 104 below half is zero, and 106 has no mass */
    {"formation_redshift", {3.3911769934150753, 3, NAN, NAN, 4, NAN}, {1, 2, 4, 5, 0, 3}, 3},
};

/** Rows at the edge of being resolved, each tested alone; an unresolved value is NAN */
static const struct {
  const char *name;
  const char *property;
  struct ShamRankParameters parameters;
  int snap_resolved;
  float first_mass; /* of the history, at snapshot 0 */
  double merger_mass;
  float vmax_at_peak;
  double vvir_at_peak;
  double value;
} edge_rows[] = {
    /* snapshot 0 is a snapshot like another: a branch that never was resolved has -1 */
    {"mass at snapshot 0", "mass_at_epoch", {.epoch = 0}, 0, 10.0f, 0.0, 0.0f, 0.0, 10.0},
    {"merger mass, resolved at 0", "major_merger_mass", {0}, 0, 10.0f, 5.0, 0.0f, 0.0, 5.0},
    /* V_alpha needs two positive velocities, not two that differ from zero */
    {"negative Vmax", "valpha", {.alpha = 0.5}, 0, 10.0f, 0.0, -200.0f, 100.0, NAN},
    {"negative Vvir", "valpha", {.alpha = 0.5}, 0, 10.0f, 0.0, 200.0f, -100.0, NAN},
};

/**
 * @test   test_property_table
 * @brief  The table holds the eight properties, which give the expected values and the ranks that
 *         were calculated separately; rows at the edge of being resolved fall on the right side
 */
int test_property_table(void) {
  size_t in_table = 0;
  while (sham_rank_properties[in_table].name != NULL) {
    in_table++;
  }
  TEST_ASSERT_EQUAL(in_table, COUNT(expectations), "the number of properties");
  TEST_ASSERT(sham_find_rank_property("spin") == NULL, "an unknown name");

  const struct SnapshotContext ctx = sham_test_context(SNAPSHOT);
  fill_haloes();
  for (size_t p = 0; p < COUNT(expectations); p++) {
    const char *name = expectations[p].name;
    const struct ShamRankProperty *property = sham_find_rank_property(name);
    TEST_ASSERT(property != NULL, name);
    for (int i = 0; i < NUM_HALOES; i++) {
      const double expected = expectations[p].value[i];
      const bool resolved =
          property->resolved == NULL || property->resolved(&ctx, &halos[i], &test_parameters);
      TEST_ASSERT_EQUAL(resolved, !isnan(expected), name);
      if (resolved) {
        TEST_ASSERT_DOUBLE_EQUAL(property->value(&ctx, &halos[i], &test_parameters), expected,
                                 1.0e-13 * expected, name);
      }
    }
    int64_t ranks[NUM_HALOES];
    int64_t num_resolved;
    TEST_ASSERT_EQUAL(rank_rows(NUM_HALOES, name, &test_parameters, SEED, ranks, &num_resolved), 0,
                      name);
    TEST_ASSERT(memcmp(ranks, expectations[p].rank, sizeof(ranks)) == 0, name);
    TEST_ASSERT_EQUAL(num_resolved, expectations[p].num_resolved, name);
  }

  for (size_t i = 0; i < COUNT(edge_rows); i++) {
    const char *name = edge_rows[i].name;
    const struct ShamRankProperty *property = sham_find_rank_property(edge_rows[i].property);
    struct Halo halo;
    struct GalaxyData galaxy;
    sham_test_row(&halo, &galaxy, 0, 1, 200.0f);
    galaxy.ShamSnapResolved = edge_rows[i].snap_resolved;
    galaxy.ShamMpeakHistory[0] = edge_rows[i].first_mass;
    galaxy.ShamMajorMergerMass = edge_rows[i].merger_mass;
    galaxy.ShamVmaxAtMpeak = edge_rows[i].vmax_at_peak;
    galaxy.ShamVvirAtMpeak = edge_rows[i].vvir_at_peak;
    const double expected = edge_rows[i].value;
    const bool resolved = property->resolved(&ctx, &halo, &edge_rows[i].parameters);
    TEST_ASSERT_EQUAL(resolved, !isnan(expected), name);
    if (resolved) {
      TEST_ASSERT(property->value(&ctx, &halo, &edge_rows[i].parameters) == expected, name);
    }
  }
  check_memory_leaks();
  return TEST_PASS;
}

/** @brief A property of the test's own: the particle count, unresolved below 10 */
static double particle_count(const struct SnapshotContext *ctx, const struct Halo *halo,
                             const struct ShamRankParameters *parameters) {
  (void)ctx;
  (void)parameters;
  return (double)halo->Len;
}

static bool enough_particles(const struct SnapshotContext *ctx, const struct Halo *halo,
                             const struct ShamRankParameters *parameters) {
  (void)ctx;
  (void)parameters;
  return halo->Len >= 10;
}

/**
 * @test   test_another_property
 * @brief  A property that is not in the table ranks like one that is, with nothing else changed
 */
int test_another_property(void) {
  static const struct ShamRankProperty property = {"len", particle_count, enough_particles, NULL};
  static const int len[] = {30, 5, 100, 10};
  static const int64_t expected[] = {1, 3, 0, 2};
  fill_equal(4, 1, 1);
  for (int i = 0; i < 4; i++) {
    halos[i].Len = len[i];
  }
  const struct SnapshotContext ctx = sham_test_context(SNAPSHOT);
  const struct ShamPopulation population = whole_snapshot(4);
  struct ShamRanking ranking;
  TEST_ASSERT_EQUAL(sham_rank_rows(&ctx, &population, &property, NULL, SEED, &ranking, NULL), 0,
                    "ranked");
  TEST_ASSERT(memcmp(ranking.rank, expected, sizeof(expected)) == 0, "the ranks");
  TEST_ASSERT(ranking.num_ranked == 4 && ranking.num_resolved == 3, "the totals");
  sham_ranking_free(&ranking);
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_epoch
 * @brief  The nearest snapshot in redshift, the earlier of two equally near
 */
int test_epoch(void) {
  static const double redshifts[] = {9.0, 7.0, 4.0, 3.0, 1.5, 1.0, 0.25, 0.0};
  static const struct {
    double redshift;
    int snapshot;
  } cases[] = {
      {8.0, 0}, /* 1 from snapshots 0 and 1 */
      {3.5, 2}, /* 0.5 from snapshots 2 and 3 */
      {3.49, 3}, {1.25, 4}, {1.0, 5}, {30.0, 0}, {0.0, 7}, {-0.5, 7},
  };
  for (size_t i = 0; i < COUNT(cases); i++) {
    char label[256];
    snprintf(label, sizeof(label), "epoch z=%.17g", cases[i].redshift);
    TEST_ASSERT_EQUAL(sham_epoch_snapshot(redshifts, 8, cases[i].redshift), cases[i].snapshot,
                      label);
  }
  return TEST_PASS;
}

/**
 * @test   test_refused_parameters
 * @brief  An epoch after the matched snapshot fails, the matched snapshot itself does not
 */
int test_refused_parameters(void) {
  static const struct {
    const char *property;
    struct ShamRankParameters parameters;
    bool accepted;
    const char *message; /* what the refusal says, where more than the property's name */
    bool no_parameters;  /* pass NULL in place of parameters */
  } cases[] = {
      {"mass_at_epoch", {.epoch = SNAPSHOT}, true, NULL, false},
      {"mass_at_epoch", {.epoch = SNAPSHOT + 1}, false, NULL, false},
      {"mass_at_epoch", {.epoch = -1}, false, NULL, false},
      {"valpha", {.alpha = -1.0}, true, NULL, false},
      {"valpha", {.alpha = NAN}, false, "valpha needs a finite exponent alpha, got nan", false},
      {"valpha",
       {.alpha = INFINITY},
       false,
       "valpha needs a finite exponent alpha, got inf",
       false},
      {"valpha", {0}, false, "valpha needs an exponent alpha\n", true},
  };
  fill_haloes();
  int64_t ranks[NUM_HALOES];
  for (size_t i = 0; i < COUNT(cases); i++) {
    char label[256];
    snprintf(label, sizeof(label), "%s parameter case %zu", cases[i].property, i);
    for (int row = 0; row < NUM_HALOES; row++) {
      ranks[row] = -9;
    }
    TEST_ASSERT(sham_capture_log(), "a log file is needed");
    const int rc =
        rank_rows(NUM_HALOES, cases[i].property,
                  cases[i].no_parameters ? NULL : &cases[i].parameters, SEED, ranks, NULL);
    const char *log = sham_captured_log();
    const bool named = strstr(log, cases[i].property) != NULL;
    if (cases[i].message != NULL) {
      TEST_ASSERT(strstr(log, cases[i].message) != NULL, label);
    }
    int written = 0;
    for (int row = 0; row < NUM_HALOES; row++) {
      written += ranks[row] != -9;
    }
    TEST_ASSERT_EQUAL(rc == 0, cases[i].accepted, label);
    TEST_ASSERT(named != cases[i].accepted, label);
    TEST_ASSERT_EQUAL(written, cases[i].accepted ? NUM_HALOES : 0, label);
  }
  check_memory_leaks();
  return TEST_PASS;
}

// ============================================================================
// RANKING
// ============================================================================

/**
 * @test   test_ties
 * @brief  Equal values follow the hash of the ID, wherever the rows stand; the seed, the property
 *         and its parameter each give another order
 */
int test_ties(void) {
  static const struct {
    const char *property;
    struct ShamRankParameters parameters;
    int64_t seed;
    int64_t rank[8]; /* of the IDs 1 to 8 */
  } cases[] = {
      {"vpeak", {0}, 42, {6, 2, 7, 0, 3, 1, 4, 5}},
      {"vpeak", {0}, 43, {4, 6, 7, 2, 0, 5, 1, 3}},
      {"mass_at_epoch", {.epoch = 2}, 42, {1, 3, 7, 0, 6, 4, 2, 5}},
      {"mass_at_epoch", {.epoch = 3}, 42, {5, 7, 6, 3, 2, 1, 0, 4}},
      {"valpha", {.alpha = 0.0}, 42, {6, 4, 2, 7, 5, 1, 3, 0}},
      {"valpha", {.alpha = -0.0}, 42, {6, 4, 2, 7, 5, 1, 3, 0}},
      {"valpha", {.alpha = 1.0}, 42, {5, 7, 1, 6, 0, 3, 2, 4}},
  };
  static const int orders[][8] = {
      {1, 2, 3, 4, 5, 6, 7, 8}, {8, 7, 6, 5, 4, 3, 2, 1}, {4, 1, 7, 2, 8, 5, 3, 6}};
  for (size_t c = 0; c < COUNT(cases); c++) {
    for (size_t o = 0; o < COUNT(orders); o++) {
      for (int i = 0; i < 8; i++) {
        sham_test_row(&halos[i], &galaxies[i], 0, orders[o][i], 200.0f);
        galaxies[i].ShamVmaxAtMpeak = 100.0f;
        galaxies[i].ShamVvirAtMpeak = 100.0;
        galaxies[i].ShamSnapResolved = 1;
        galaxies[i].ShamMpeakHistory[1] = 10.0f;
      }
      int64_t ranks[8];
      TEST_ASSERT_EQUAL(
          rank_rows(8, cases[c].property, &cases[c].parameters, cases[c].seed, ranks, NULL), 0,
          "ranked");
      for (int i = 0; i < 8; i++) {
        TEST_ASSERT_EQUAL(ranks[i], cases[c].rank[orders[o][i] - 1], cases[c].property);
      }
    }
  }
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_all_unresolved
 * @brief  A population without a resolved row still has every rank, by the hash
 */
int test_all_unresolved(void) {
  static const int64_t expected[8] = {5, 4, 3, 1, 7, 2, 6, 0};
  fill_equal(8, 1, 1);
  int64_t ranks[8];
  int64_t num_resolved = -1;
  TEST_ASSERT_EQUAL(rank_rows(8, "major_merger_mass", NULL, SEED, ranks, &num_resolved), 0,
                    "ranked");
  TEST_ASSERT(memcmp(ranks, expected, sizeof(expected)) == 0, "the ranks");
  TEST_ASSERT_EQUAL(num_resolved, 0, "none is resolved");
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_part_of_a_snapshot
 * @brief  Rows outside the population take no rank and are never read; no rows at all is no error
 */
int test_part_of_a_snapshot(void) {
  static const float vpeak[] = {100.0f, 900.0f, 300.0f, NAN, 200.0f};
  static const int64_t expected[] = {2, -1, 0, -1, 1};
  for (int i = 0; i < 5; i++) {
    sham_test_row(&halos[i], &galaxies[i], 0, i + 1, vpeak[i]);
  }
  const struct SnapshotContext ctx = sham_test_context(SNAPSHOT);
  const struct ShamRankProperty *property = sham_find_rank_property("vpeak");
  int64_t some[] = {4, 0, 2};
  struct ShamPopulation population = {halos, 5, some, 3};
  int64_t ranks[5] = {-9, -9, -9, -9, -9};
  const struct ShamRowRecord record = {.rank = ranks};
  struct ShamRanking ranking;
  TEST_ASSERT_EQUAL(sham_rank_rows(&ctx, &population, property, NULL, SEED, &ranking, &record), 0,
                    "ranked");
  TEST_ASSERT(memcmp(ranks, expected, sizeof(expected)) == 0, "the record is by row");
  TEST_ASSERT(ranking.rank[0] == 1 && ranking.rank[1] == 2 && ranking.rank[2] == 0,
              "the ranking is by entry of the population");
  sham_ranking_free(&ranking);

  const struct ShamPopulation empty = {NULL, 0, NULL, 0};
  TEST_ASSERT_EQUAL(sham_rank_rows(&ctx, &empty, property, NULL, SEED, &ranking, NULL), 0,
                    "no rows");
  TEST_ASSERT(ranking.num_ranked == 0 && ranking.num_resolved == 0, "no ranks");
  TEST_ASSERT_EQUAL(sham_couple_ranks(&ctx, &empty, 0.6, SHAM_STREAM_BLACK_HOLE_MASS_COUPLING, SEED,
                                      &ranking, NULL),
                    0, "nor any to couple");
  sham_ranking_free(&ranking);
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_refused_rows
 * @brief  A value that cannot be ranked, a missing galaxy and an ID repeated on this task fail and
 *         name the row
 */
int test_refused_rows(void) {
  enum Defect { MASS, NO_GALAXY, SAME_ID, NOT_A_ROW };
  static const struct {
    const char *name;
    enum Defect defect;
    double mvir;
    const char *message;
  } cases[] = {
      {"negative", MASS, -1.0, "row 2 (UniqueGalaxyID 3) has mvir = -1"},
      {"not a number", MASS, NAN, "row 2 (UniqueGalaxyID 3)"},
      {"infinite", MASS, INFINITY, "row 2 (UniqueGalaxyID 3)"},
      {"infinite as a float", MASS, 1.0e39, "row 2 (UniqueGalaxyID 3)"},
      {"missing galaxy", NO_GALAXY, 1.0, "row 2 (UniqueGalaxyID 3)"},
      {"ID repeated on this task", SAME_ID, 1.0, "UniqueGalaxyID 1 is on row 0 and again on row 2"},
      {"not a row", NOT_A_ROW, 1.0, "row 4 of the population"},
  };
  const struct SnapshotContext ctx = sham_test_context(SNAPSHOT);
  for (size_t c = 0; c < COUNT(cases); c++) {
    fill_equal(4, 1, 1);
    halos[2].Mvir = cases[c].mvir;
    struct ShamPopulation population = whole_snapshot(4);
    if (cases[c].defect == NO_GALAXY) {
      halos[2].galaxy = NULL;
    } else if (cases[c].defect == SAME_ID) {
      halos[2].UniqueGalaxyID = 1;
    } else if (cases[c].defect == NOT_A_ROW) {
      rows[2] = 4;
    }
    static const int64_t untouched[4] = {-9, -9, -9, -9};
    int64_t ranks[4];
    memcpy(ranks, untouched, sizeof(ranks));
    const struct ShamRowRecord record = {.rank = ranks};
    struct ShamRanking ranking;
    TEST_ASSERT(sham_capture_log(), "a log file is needed");
    const int rc = sham_rank_rows(&ctx, &population, sham_find_rank_property("mvir"), NULL, SEED,
                                  &ranking, &record);
    const char *log = sham_captured_log();
    TEST_ASSERT(rc != 0, cases[c].name);
    TEST_ASSERT(strstr(log, cases[c].message) != NULL, cases[c].name);
    TEST_ASSERT(ranking.rank == NULL && memcmp(ranks, untouched, sizeof(ranks)) == 0,
                cases[c].name);
  }
  check_memory_leaks();
  return TEST_PASS;
}

// ============================================================================
// COUPLING
// ============================================================================

/**
 * @test   test_normal_quantile
 * @brief  Phi^-1 in the middle, on both sides and in both tails, against 60-digit solutions
 */
int test_normal_quantile(void) {
  static const struct {
    double u;
    double deviate;
  } cases[] = {
      {0.5, 0.0},
      {0.9, 1.2815515655446005935},
      {0.925, 1.4395314709384562291},
      {0.98, 2.0537489106318226861},
      {0.02, -2.0537489106318230443},
      {1.0 - 1.0e-9, 5.9978070196016374264}, /* of the double, not of 1 - 10^-9 */
      {1.0e-9, -5.9978070150076868614},
      {1.0e-13, -7.3487961028006775135},
  };
  for (size_t i = 0; i < COUNT(cases); i++) {
    char label[256];
    snprintf(label, sizeof(label), "normal quantile u=%.17g", cases[i].u);
    TEST_ASSERT_DOUBLE_EQUAL(sham_normal_quantile(cases[i].u), cases[i].deviate, 3.0e-15, label);
  }
  return TEST_PASS;
}

/**
 * @test   test_coupling
 * @brief  The coupled order of twelve rows: kept, reversed, and drawn afresh at every snapshot
 */
int test_coupling(void) {
  static const struct {
    double rho_s;
    int snapshot;
    int64_t rank[MAX_ROWS]; /* of the row of rank 0, 1, ... before */
  } cases[] = {
      {1.0, 5, {0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11}},
      {-1.0, 5, {11, 10, 9, 8, 7, 6, 5, 4, 3, 2, 1, 0}},
      {0.6, 5, {0, 1, 4, 6, 10, 2, 9, 5, 3, 8, 11, 7}},
      {0.6, 6, {0, 3, 9, 4, 7, 8, 6, 11, 5, 1, 2, 10}},
      {-0.6, 5, {7, 5, 10, 9, 11, 3, 6, 4, 2, 1, 8, 0}},
      {0.0, 6, {2, 7, 10, 5, 6, 8, 4, 11, 3, 0, 1, 9}},
  };
  static const int orders[][MAX_ROWS] = {{1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12},
                                         {6, 11, 4, 9, 2, 7, 12, 5, 10, 3, 8, 1}};
  for (size_t c = 0; c < COUNT(cases); c++) {
    for (size_t o = 0; o < COUNT(orders); o++) {
      for (int i = 0; i < MAX_ROWS; i++) {
        const int id = orders[o][i];
        sham_test_row(&halos[i], &galaxies[i], 0, id, 400.0f - 10.0f * (float)id);
      }
      const struct SnapshotContext ctx = sham_test_context(cases[c].snapshot);
      const struct ShamPopulation population = whole_snapshot(MAX_ROWS);
      struct ShamRanking ranking;
      TEST_ASSERT_EQUAL(sham_rank_rows(&ctx, &population, sham_find_rank_property("vpeak"), NULL,
                                       SEED, &ranking, NULL),
                        0, "ranked");
      TEST_ASSERT_EQUAL(sham_couple_ranks(&ctx, &population, cases[c].rho_s,
                                          SHAM_STREAM_BLACK_HOLE_MASS_COUPLING, SEED, &ranking,
                                          NULL),
                        0, "coupled");
      for (int i = 0; i < MAX_ROWS; i++) {
        TEST_ASSERT_EQUAL(ranking.rank[i], cases[c].rank[orders[o][i] - 1], "a coupled rank");
      }
      sham_ranking_free(&ranking);
    }
  }
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_refused_coupling
 * @brief  A correlation outside [-1, 1], and any but 1 where a row may be unresolved
 */
int test_refused_coupling(void) {
  static const struct {
    const char *property;
    double rho_s;
    bool accepted;
  } cases[] = {
      {"vpeak", 1.0000000000000002, false},
      {"vpeak", -1.0000000000000002, false},
      {"vpeak", NAN, false},
      {"mvir", -1.0, true},
      {"valpha", 1.0, true},
      {"valpha", 0.6, false},
      {"mass_at_epoch", 0.6, false},
      {"major_merger_mass", 0.99, false},
      {"major_merger_mass", 1.0, true},
      {"formation_redshift", -1.0, false},
  };
  fill_haloes();
  const struct SnapshotContext ctx = sham_test_context(SNAPSHOT);
  const struct ShamPopulation population = whole_snapshot(NUM_HALOES);
  for (size_t c = 0; c < COUNT(cases); c++) {
    char label[256];
    snprintf(label, sizeof(label), "%s rho_s=%.17g", cases[c].property, cases[c].rho_s);
    struct ShamRanking ranking;
    TEST_ASSERT_EQUAL(sham_rank_rows(&ctx, &population, sham_find_rank_property(cases[c].property),
                                     &test_parameters, SEED, &ranking, NULL),
                      0, label);
    int64_t before[NUM_HALOES];
    memcpy(before, ranking.rank, sizeof(before));
    TEST_ASSERT(sham_capture_log(), "a log file is needed");
    const int rc = sham_couple_ranks(&ctx, &population, cases[c].rho_s,
                                     SHAM_STREAM_BLACK_HOLE_MASS_COUPLING, SEED, &ranking, NULL);
    const bool logged = strstr(sham_captured_log(), "SHAM couple: rho_S") != NULL;
    TEST_ASSERT_EQUAL(rc == 0, cases[c].accepted, label);
    TEST_ASSERT(logged != cases[c].accepted, label);
    if (!cases[c].accepted) {
      TEST_ASSERT(memcmp(ranking.rank, before, sizeof(before)) == 0, label);
    }
    sham_ranking_free(&ranking);
  }
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_coupled_ranks_alone
 * @brief  Ranks before and after coupling by row of the snapshot, with no target; rows outside the
 *         population have none
 */
int test_coupled_ranks_alone(void) {
  static const struct {
    double rho_s;
    int64_t rank[MAX_ROWS]; /* of the row of rank 0, 1, ... before */
  } cases[] = {
      {1.0, {0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11}},
      {-1.0, {11, 10, 9, 8, 7, 6, 5, 4, 3, 2, 1, 0}},
      {0.6, {0, 1, 4, 6, 10, 2, 9, 5, 3, 8, 11, 7}},
  };
  /* the ID on each row of the snapshot; those above 100 are not in the population */
  static const int ids[] = {101, 6, 11, 102, 4, 9, 2, 103, 104, 7, 12, 5, 105, 10, 3, 8, 1, 106};
  enum { NUM_HALOS = COUNT(ids) };
  static struct Halo snapshot[NUM_HALOS];
  static struct GalaxyData snapshot_galaxies[NUM_HALOS];
  int64_t inside[MAX_ROWS];
  int64_t count = 0;
  for (int row = 0; row < NUM_HALOS; row++) {
    sham_test_row(&snapshot[row], &snapshot_galaxies[row], 0, ids[row],
                  2000.0f - 10.0f * (float)ids[row]);
    if (ids[row] <= MAX_ROWS) {
      inside[count++] = row;
    }
  }
  const struct ShamPopulation population = {snapshot, NUM_HALOS, inside, count};
  const struct SnapshotContext ctx = sham_test_context(SNAPSHOT);
  for (size_t c = 0; c < COUNT(cases); c++) {
    int64_t before[NUM_HALOS] = {0};
    int64_t after[NUM_HALOS] = {0};
    const struct ShamRowRecord record = {.rank = before, .final_rank = after};
    struct ShamRanking ranking;
    TEST_ASSERT_EQUAL(sham_rank_rows(&ctx, &population, sham_find_rank_property("vpeak"), NULL,
                                     SEED, &ranking, &record),
                      0, "ranked");
    TEST_ASSERT_EQUAL(after[1], 0, "ranking leaves the final rank alone");
    TEST_ASSERT_EQUAL(sham_couple_ranks(&ctx, &population, cases[c].rho_s,
                                        SHAM_STREAM_BLACK_HOLE_MASS_COUPLING, SEED, &ranking,
                                        &record),
                      0, "coupled");
    for (int row = 0; row < NUM_HALOS; row++) {
      const bool in = ids[row] <= MAX_ROWS;
      TEST_ASSERT_EQUAL(before[row], in ? ids[row] - 1 : -1, "a rank before");
      TEST_ASSERT_EQUAL(after[row], in ? cases[c].rank[ids[row] - 1] : -1, "a rank after");
    }
    sham_ranking_free(&ranking);
  }
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_failed_coupling_writes_nothing
 * @brief  A ranking of another number of rows, and an ID repeated on this task, leave the ranks and
 *         the record as they were
 */
int test_failed_coupling_writes_nothing(void) {
  static const struct {
    const char *name;
    double rho_s;
    int64_t count; /* of the population coupled; five rows are ranked */
    int repeated;  /* row given the ID of row 0 after the ranking, or 0 */
    const char *message;
  } cases[] = {
      {"fewer rows, kept", 1.0, 4, 0, "SHAM couple: 5 ranks for a population of 4 rows"},
      {"fewer rows, reversed", -1.0, 4, 0, "SHAM couple: 5 ranks for a population of 4 rows"},
      {"more rows, drawn", 0.6, 6, 0, "SHAM couple: 5 ranks for a population of 6 rows"},
      {"ID repeated on this task", 0.6, 5, 3, "UniqueGalaxyID 1 is on row 0 and again on row 3"},
  };
  const struct SnapshotContext ctx = sham_test_context(SNAPSHOT);
  for (size_t c = 0; c < COUNT(cases); c++) {
    fill_equal(6, 1, 1);
    struct ShamPopulation population = whole_snapshot(6);
    population.count = 5;
    struct ShamRanking ranking;
    TEST_ASSERT_EQUAL(sham_rank_rows(&ctx, &population, sham_find_rank_property("vpeak"), NULL,
                                     SEED, &ranking, NULL),
                      0, "ranked");
    int64_t before[5];
    memcpy(before, ranking.rank, sizeof(before));
    population.count = cases[c].count;
    if (cases[c].repeated != 0) {
      halos[cases[c].repeated].UniqueGalaxyID = halos[0].UniqueGalaxyID;
    }
    int64_t after[6] = {-9, -9, -9, -9, -9, -9};
    const struct ShamRowRecord record = {.final_rank = after};
    TEST_ASSERT(sham_capture_log(), "a log file is needed");
    const int rc = sham_couple_ranks(&ctx, &population, cases[c].rho_s,
                                     SHAM_STREAM_BLACK_HOLE_MASS_COUPLING, SEED, &ranking, &record);
    const char *log = sham_captured_log();
    TEST_ASSERT(rc != 0, cases[c].name);
    TEST_ASSERT(strstr(log, cases[c].message) != NULL, cases[c].name);
    TEST_ASSERT(memcmp(ranking.rank, before, sizeof(before)) == 0, "the ranks stay");
    for (int i = 0; i < 6; i++) {
      TEST_ASSERT_EQUAL(after[i], -9, "the record stays");
    }
    sham_ranking_free(&ranking);
  }
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_missing_property
 * @brief  Ranking on no property, and coupling a ranking that names none, are refused and say so
 */
int test_missing_property(void) {
  fill_equal(4, 1, 1);
  const struct SnapshotContext ctx = sham_test_context(SNAPSHOT);
  const struct ShamPopulation population = whole_snapshot(4);
  struct ShamRanking ranking;
  TEST_ASSERT(sham_capture_log(), "a log file is needed");
  int rc = sham_rank_rows(&ctx, &population, sham_find_rank_property("spin"), NULL, SEED, &ranking,
                          NULL);
  const char *log = sham_captured_log();
  TEST_ASSERT(rc == -1 && strstr(log, "SHAM rank: called without a property") != NULL, "no rank");
  TEST_ASSERT(ranking.rank == NULL && ranking.count == 0, "the ranking is empty");

  static const double correlations[] = {1.0, -1.0, 0.6};
  for (size_t i = 0; i < COUNT(correlations); i++) {
    TEST_ASSERT(sham_capture_log(), "a log file is needed");
    rc = sham_couple_ranks(&ctx, &population, correlations[i], SHAM_STREAM_BLACK_HOLE_MASS_COUPLING,
                           SEED, &ranking, NULL);
    log = sham_captured_log();
    TEST_ASSERT(rc == -1 && strstr(log, "SHAM couple: the ranking names no property") != NULL,
                "no coupling");
  }
  check_memory_leaks();
  return TEST_PASS;
}

int main(void) {
  printf("%s", BLUE);
  printf("============================================================\n");
  printf("Test Suite: shared SHAM ranking\n");
  printf("============================================================\n");
  printf("%s", NC);

  init_memory_system(0);
  initialize_error_handling(LOG_LEVEL_WARNING, NULL);

  TEST_RUN(test_property_table);
  TEST_RUN(test_another_property);
  TEST_RUN(test_epoch);
  TEST_RUN(test_refused_parameters);
  TEST_RUN(test_ties);
  TEST_RUN(test_all_unresolved);
  TEST_RUN(test_part_of_a_snapshot);
  TEST_RUN(test_refused_rows);
  TEST_RUN(test_normal_quantile);
  TEST_RUN(test_coupling);
  TEST_RUN(test_refused_coupling);
  TEST_RUN(test_coupled_ranks_alone);
  TEST_RUN(test_failed_coupling_writes_nothing);
  TEST_RUN(test_missing_property);

  TEST_SUMMARY();
  return TEST_RESULT();
}
