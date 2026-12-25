/**
 * @file    test_unit_sham_population.c
 * @brief   Unit tests for the selection of the catalogue (shared/sham_population.h)
 *
 * The bins' edges are 10^(0.02 i) km/s, so 100 km/s is the lower edge of bin 100, and 50 and 200
 * km/s are in bins 84 (log10 50 / 0.02 = 84.95) and 115 (115.05), whose lower edges are 10^1.68 =
 * 47.863009232263830 and 10^2.3 = 199.52623149688796 km/s.
 */

#include "framework/test_framework.h"
#include "framework/test_phase_config.h"
#include "util/error.h"
#include "util/memory.h"

#include <math.h>
#include <stdbool.h>
#include <string.h>

#include "module_registry.h"

/* Shared SHAM test fixture boilerplate (counters, log capture, rows) */
#include "modules/_tests/sham_test_fixtures.h"

#include "shared/sham_population.h"

#define COUNT(array) (sizeof(array) / sizeof((array)[0]))

#define MAX_ROWS 1024

/** Snapshot every case selects at */
#define SNAPSHOT 5

/** ShamNpeak from which a row is complete, in every case */
#define MIN_PARTICLES 20

static struct Halo halos[MAX_ROWS];
static struct GalaxyData galaxies[MAX_ROWS];

static const struct ShamFloorRule found_floor = {
    .fixed = false, .completeness_fraction = 0.9, .min_particles = MIN_PARTICLES};

/** Rows of one velocity, the first num_complete of them complete */
struct Group {
  float vpeak;
  int num_rows;
  int num_complete;
};

/** @brief Write the rows of up to three groups, with IDs from 1; returns their number */
static int64_t fill_groups(const struct Group *groups) {
  int64_t n = 0;
  for (int g = 0; g < 3; g++) {
    for (int i = 0; i < groups[g].num_rows; i++) {
      sham_test_row(&halos[n], &galaxies[n], i % 2, n + 1, groups[g].vpeak);
      galaxies[n].ShamNpeak = (i < groups[g].num_complete) ? MIN_PARTICLES : MIN_PARTICLES - 1;
      n++;
    }
  }
  return n;
}

static int select_rows(int64_t num_rows, const struct ShamFloorRule *rule,
                       struct ShamPopulation *catalogue, struct ShamSelection *selection) {
  const struct SnapshotContext ctx = sham_test_context(SNAPSHOT);
  return sham_select_catalogue(&ctx, (num_rows > 0) ? halos : NULL, num_rows, rule, catalogue,
                               selection);
}

/**
 * @test   test_bins
 * @brief  A bin holds its lower edge and not its upper one, and a slower row than any is in none
 */
int test_bins(void) {
  static const struct {
    float vpeak;
    int bin; /* -1: in no bin */
  } rows[] = {
      {0.0f, -1},  {0.99999994f, -1}, {1.0f, 0},     {9.999999f, 49},
      {10.0f, 50}, {99.99999f, 99},   {100.0f, 100}, {9999.999f, 199},
  };
  int64_t expected[SHAM_VPEAK_BINS] = {0};
  for (size_t i = 0; i < COUNT(rows); i++) {
    sham_test_row(&halos[i], &galaxies[i], 0, (long long)i + 1, rows[i].vpeak);
    if (rows[i].bin >= 0) {
      expected[rows[i].bin]++;
    }
  }
  const struct ShamFloorRule rule = {.fixed = true, .velocity = 1.0};
  struct ShamPopulation catalogue;
  struct ShamSelection selection;
  TEST_ASSERT_EQUAL(select_rows(COUNT(rows), &rule, &catalogue, &selection), 0, "selected");
  TEST_ASSERT(memcmp(selection.bin_rows, expected, sizeof(expected)) == 0, "the rows of each bin");
  TEST_ASSERT_EQUAL(selection.num_rows, 8, "a row in no bin is still a row");
  TEST_ASSERT_EQUAL(selection.num_catalogue, 6, "but is never in the catalogue");
  sham_population_free(&catalogue);

  TEST_ASSERT(sham_vpeak_bin_edge(0) == 1.0 && sham_vpeak_bin_edge(200) == 10000.0,
              "the first and the last edge");
  TEST_ASSERT_DOUBLE_EQUAL(sham_vpeak_bin_edge(84) / 47.863009232263830, 1.0, 1.0e-15, "edge 84");
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_found_floor
 * @brief  The lowest qualifying bin with no failing bin above it; bins under 100 rows are passed by
 */
int test_found_floor(void) {
  static const struct {
    const char *name;
    double fraction;
    struct Group groups[3];
    double floor; /* 0: none, and the snapshot fails */
    int64_t num_catalogue;
  } cases[] = {
      {"all qualify",
       0.9,
       {{200.0f, 100, 100}, {100.0f, 100, 95}, {50.0f, 120, 120}},
       47.86300923226383,
       320},
      {"exactly the fraction", 0.9, {{100.0f, 100, 90}, {50.0f, 100, 89}}, 100.0, 100},
      {"a failing bin above a qualifying one",
       0.9,
       {{200.0f, 100, 100}, {100.0f, 100, 50}, {50.0f, 120, 120}},
       199.52623149688796,
       100},
      {"sparse bins neither fail nor qualify",
       0.9,
       {{200.0f, 99, 0}, {100.0f, 100, 90}, {50.0f, 99, 99}},
       100.0,
       199},
      {"the highest full bin fails", 0.9, {{200.0f, 100, 89}, {100.0f, 100, 100}}, 0.0, 0},
      {"sparse bins alone", 0.9, {{200.0f, 99, 99}, {100.0f, 99, 99}}, 0.0, 0},
      /* 0.55 * 100 and 0.55 * 180 both round to just above the whole number */
      {"54 of 100 at 0.55", 0.55, {{100.0f, 100, 54}}, 0.0, 0},
      {"55 of 100 at 0.55", 0.55, {{100.0f, 100, 55}}, 100.0, 100},
      {"56 of 100 at 0.55", 0.55, {{100.0f, 100, 56}}, 100.0, 100},
      {"99 of 180 at 0.55", 0.55, {{100.0f, 180, 99}}, 100.0, 180},
  };
  for (size_t c = 0; c < COUNT(cases); c++) {
    const int64_t num_rows = fill_groups(cases[c].groups);
    const struct ShamFloorRule rule = {
        .fixed = false, .completeness_fraction = cases[c].fraction, .min_particles = MIN_PARTICLES};
    struct ShamPopulation catalogue;
    struct ShamSelection selection;
    TEST_ASSERT(sham_capture_log(), "a log file is needed");
    const int rc = select_rows(num_rows, &rule, &catalogue, &selection);
    const char *log = sham_captured_log();
    if (cases[c].floor == 0.0) {
      TEST_ASSERT(rc != 0 && strstr(log, "no bin of ShamVpeak") != NULL, cases[c].name);
      TEST_ASSERT(catalogue.rows == NULL && !selection.has_floor, "nothing is returned");
      continue;
    }
    TEST_ASSERT_EQUAL(rc, 0, cases[c].name);
    TEST_ASSERT(selection.has_floor, cases[c].name);
    TEST_ASSERT_DOUBLE_EQUAL(selection.floor / cases[c].floor, 1.0, 1.0e-15, cases[c].name);
    TEST_ASSERT_EQUAL(selection.num_catalogue, cases[c].num_catalogue, cases[c].name);
    TEST_ASSERT_EQUAL(catalogue.count, cases[c].num_catalogue, cases[c].name);
    sham_population_free(&catalogue);
  }

  /* what led to it, from the case of a failing bin: 320 rows in 8000 Mpc^3 */
  struct ShamPopulation catalogue;
  struct ShamSelection selection;
  TEST_ASSERT_EQUAL(select_rows(fill_groups(cases[2].groups), &found_floor, &catalogue, &selection),
                    0, "selected");
  TEST_ASSERT_EQUAL(selection.num_rows, 320, "the rows");
  TEST_ASSERT(selection.bin_rows[84] == 120 && selection.bin_complete[84] == 120, "bin 84");
  TEST_ASSERT(selection.bin_rows[100] == 100 && selection.bin_complete[100] == 50, "bin 100");
  TEST_ASSERT(selection.bin_rows[115] == 100 && selection.bin_complete[115] == 100, "bin 115");
  TEST_ASSERT_DOUBLE_EQUAL(selection.row_density, 0.04, 1.0e-16, "320 / 8000");
  TEST_ASSERT_DOUBLE_EQUAL(selection.catalogue_density, 0.0125, 1.0e-16, "100 / 8000");
  sham_population_free(&catalogue);
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_catalogue_rows
 * @brief  Rows of Type 0 or 1 at or above a fixed floor, and only they
 */
int test_catalogue_rows(void) {
  sham_test_row(&halos[0], &galaxies[0], 0, 11, 80.0f);
  sham_test_row(&halos[1], &galaxies[1], 1, 12, 79.99999f);
  sham_test_row(&halos[2], &galaxies[2], 2, 13, 500.0f);
  sham_test_row(&halos[3], &galaxies[3], 1, 14, 90.0f);
  sham_test_row(&halos[4], &galaxies[4], 0, 15, 0.0f);
  sham_test_row(&halos[5], &galaxies[5], 2, 16, -1.0f); /* only Types 0 and 1 are checked */
  const struct ShamFloorRule rule = {.fixed = true, .velocity = 80.0};
  struct ShamPopulation catalogue;
  struct ShamSelection selection;
  TEST_ASSERT_EQUAL(select_rows(6, &rule, &catalogue, &selection), 0, "selected");
  TEST_ASSERT(catalogue.halos == halos && catalogue.num_halos == 6, "the snapshot");
  TEST_ASSERT_EQUAL(catalogue.count, 2, "the rows of the catalogue");
  TEST_ASSERT(catalogue.rows[0] == 0 && catalogue.rows[1] == 3, "which they are");
  TEST_ASSERT(selection.has_floor && selection.floor == 80.0, "the floor is the one given");
  TEST_ASSERT_EQUAL(selection.num_rows, 4, "a Type 2 row is not counted");
  sham_population_free(&catalogue);
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_nothing_to_select
 * @brief  No rows, and none above a fixed floor, give an empty catalogue and no failure
 */
int test_nothing_to_select(void) {
  const struct ShamFloorRule fixed = {.fixed = true, .velocity = 80.0};
  struct ShamPopulation catalogue;
  struct ShamSelection selection;
  TEST_ASSERT_EQUAL(select_rows(0, &found_floor, &catalogue, &selection), 0, "no rows, found");
  TEST_ASSERT(catalogue.count == 0 && !selection.has_floor, "no floor can be found");
  sham_population_free(&catalogue);
  TEST_ASSERT_EQUAL(select_rows(0, &fixed, &catalogue, &selection), 0, "no rows, fixed");
  TEST_ASSERT(catalogue.count == 0 && selection.floor == 80.0, "the fixed floor stands");
  sham_population_free(&catalogue);

  sham_test_row(&halos[0], &galaxies[0], 0, 1, 50.0f);
  TEST_ASSERT_EQUAL(select_rows(1, &fixed, &catalogue, &selection), 0, "none above");
  TEST_ASSERT(catalogue.count == 0 && selection.num_rows == 1 && selection.num_catalogue == 0,
              "an empty catalogue");
  sham_population_free(&catalogue);
  check_memory_leaks();
  return TEST_PASS;
}

/** What sham_any_task_failed() returned to the probe's init() */
static bool probe_any_failed = false;

/** @brief Ask from init(), where the collective is refused, about a task that did not fail */
static int probe_init(void) {
  const struct SnapshotContext ctx = {.snapshot_number = SNAPSHOT, .params = &MimicConfig};
  probe_any_failed = sham_any_task_failed("select", &ctx, false);
  return 0;
}

static int probe_process(struct ModuleContext *ctx, struct Halo *rows, int ngal) {
  (void)ctx;
  (void)rows;
  (void)ngal;
  return 0;
}

static int probe_cleanup(void) { return 0; }

/** @brief A refused collective counts as a failure, and the message says only that */
static int check_refused_collective(void) {
  static const enum ProcessingMode modes[] = {PROCESSING_MODE_FULL_HALO};
  static struct Module probe = {.name = "sham_refused_probe",
                                .init = probe_init,
                                .process = probe_process,
                                .cleanup = probe_cleanup,
                                .supported_processing_modes = modes,
                                .num_supported_modes = 1};
  module_registry_add(&probe);
  reset_config();
  MimicConfig.SubSteps = 1;
  test_pre_timestep_add("sham_refused_probe", PROCESSING_MODE_FULL_HALO);
  TEST_ASSERT(sham_capture_log(), "a log file is needed");
  const int rc = module_system_init();
  const char *log = sham_captured_log();
  const int cleanup_rc = module_system_cleanup(); /* before any assertion that can fail */
  TEST_ASSERT_EQUAL(rc, 0, "the probe initialises");
  TEST_ASSERT(probe_any_failed, "a refusal counts as a failure");
  TEST_ASSERT(strstr(log, "SHAM select: snapshot 5 failed on another task or in a collective\n") !=
                  NULL,
              "the message says no more than that");
  TEST_ASSERT_EQUAL(cleanup_rc, 0, "the probe cleans up");
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_refused_rows
 * @brief  Each malformed row fails the snapshot with a message that names it; so does a refused
 *         collective, with a message that names the snapshot
 */
int test_refused_rows(void) {
  static const struct {
    const char *name;
    float vpeak;
    bool has_galaxy;
    long long id;
    const char *message;
  } cases[] = {
      {"not a number", NAN, true, 77, "UniqueGalaxyID 77"},
      {"infinite", INFINITY, true, 77, "UniqueGalaxyID 77"},
      {"negative", -1.0f, true, 77, "UniqueGalaxyID 77"},
      {"at the last edge", 10000.0f, true, 77, "UniqueGalaxyID 77"},
      {"above the last edge", 20000.0f, true, 77, "UniqueGalaxyID 77"},
      {"no galaxy", 100.0f, false, 77, "UniqueGalaxyID 77"},
      {"ID repeated on this task", 100.0f, true, 2,
       "UniqueGalaxyID 2 is on row 1 and again on row 3"},
  };
  const struct ShamFloorRule rule = {.fixed = true, .velocity = 80.0};
  for (size_t c = 0; c < COUNT(cases); c++) {
    for (int i = 0; i < 5; i++) {
      sham_test_row(&halos[i], &galaxies[i], 0, i + 1, 100.0f);
    }
    sham_test_row(&halos[3], &galaxies[3], 1, cases[c].id, cases[c].vpeak);
    if (!cases[c].has_galaxy) {
      halos[3].galaxy = NULL;
    }
    struct ShamPopulation catalogue;
    struct ShamSelection selection;
    TEST_ASSERT(sham_capture_log(), "a log file is needed");
    const int rc = select_rows(5, &rule, &catalogue, &selection);
    const char *log = sham_captured_log();
    TEST_ASSERT(rc != 0, cases[c].name);
    TEST_ASSERT(strstr(log, cases[c].message) != NULL, cases[c].name);
    TEST_ASSERT(strstr(log, "row 3") != NULL, cases[c].name);
    TEST_ASSERT(catalogue.rows == NULL && selection.num_rows == 0, "nothing is returned");
  }

  /* an ID repeated by two rows that are both below the floor */
  for (int i = 0; i < 5; i++) {
    sham_test_row(&halos[i], &galaxies[i], 0, (i == 3) ? 2 : i + 1, (i % 2 == 1) ? 50.0f : 100.0f);
  }
  struct ShamPopulation catalogue;
  struct ShamSelection selection;
  TEST_ASSERT(sham_capture_log(), "a log file is needed");
  const int rc = select_rows(5, &rule, &catalogue, &selection);
  TEST_ASSERT(strstr(sham_captured_log(), "UniqueGalaxyID 2 is on row 1 and again on row 3") !=
                      NULL &&
                  rc != 0,
              "IDs are checked on rows outside the catalogue too");
  const int refused = check_refused_collective(); /* once: it registers a module */
  TEST_ASSERT_EQUAL(refused, TEST_PASS, "a refused collective");
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_refused_rules
 * @brief  A fixed floor outside the bins and a fraction that is none are refused
 */
int test_refused_rules(void) {
  static const struct ShamFloorRule rules[] = {
      {.fixed = true, .velocity = 0.999},
      {.fixed = true, .velocity = 10000.0},
      {.fixed = true, .velocity = NAN},
      {.fixed = false, .completeness_fraction = 1.1},
      {.fixed = false, .completeness_fraction = NAN},
  };
  struct ShamPopulation catalogue;
  struct ShamSelection selection;
  for (size_t i = 0; i < COUNT(rules); i++) {
    TEST_ASSERT(sham_capture_log(), "a log file is needed");
    const int rc = select_rows(0, &rules[i], &catalogue, &selection);
    const char *log = sham_captured_log(); /* before any assertion, so that the capture ends */
    char label[256];
    snprintf(label, sizeof(label), "%s=%.17g",
             rules[i].fixed ? "velocity" : "completeness_fraction",
             rules[i].fixed ? rules[i].velocity : rules[i].completeness_fraction);
    TEST_ASSERT(rc != 0 && strstr(log, "SHAM select") != NULL, label);
  }
  check_memory_leaks();
  return TEST_PASS;
}

int main(void) {
  printf("%s", BLUE);
  printf("============================================================\n");
  printf("Test Suite: shared SHAM population\n");
  printf("============================================================\n");
  printf("%s", NC);

  init_memory_system(0);
  initialize_error_handling(LOG_LEVEL_WARNING, NULL);

  TEST_RUN(test_bins);
  TEST_RUN(test_found_floor);
  TEST_RUN(test_catalogue_rows);
  TEST_RUN(test_nothing_to_select);
  TEST_RUN(test_refused_rows);
  TEST_RUN(test_refused_rules);

  TEST_SUMMARY();
  return TEST_RESULT();
}
