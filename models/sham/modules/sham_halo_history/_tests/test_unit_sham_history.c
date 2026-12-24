/**
 * @file    test_unit_sham_history.c
 * @brief   Unit tests for the shared peak-mass history functions (shared/sham_history.h)
 *
 * Validates the running peak, the snapshot of the peak and the formation
 * redshift on hand-made histories: skipped snapshots, a first entry above half,
 * exactly half, a zero entry, a single entry and none. Every expected value is
 * worked out by hand in the row that uses it. An unresolved quantity must leave
 * the caller's variable alone, which each case checks with a marker value.
 */

#include "framework/test_framework.h"

#include <math.h>
#include <stdbool.h>
#include <stdio.h>

#include "shared/sham_history.h"

static int passed = 0;
static int failed = 0;

/** Snapshots in every history here */
#define N 6

/** A snapshot at which the branch was not observed */
#define SKIP SHAM_HISTORY_UNOBSERVED

/** What an output variable holds before the call, and must still hold when unresolved */
#define UNTOUCHED (-99)

/** Redshifts of the six snapshots: whole numbers, so interpolated values are easy to check */
static const double redshifts[N] = {10.0, 8.0, 6.0, 4.0, 2.0, 0.0};

/**
 * @test   test_running_peak
 * @brief  The last observed entry at or before a snapshot, stepping over unobserved ones
 */
int test_running_peak(void) {
  static const struct {
    const char *name;
    float history[N];
    int snapshot;
    bool resolved;
    float peak;
  } cases[] = {
      {"at an observed snapshot", {SKIP, 1.0f, SKIP, 3.0f, 5.0f, SKIP}, 3, true, 3.0f},
      {"at a skipped snapshot", {SKIP, 1.0f, SKIP, 3.0f, 5.0f, SKIP}, 2, true, 1.0f},
      {"after the last observed snapshot", {SKIP, 1.0f, SKIP, 3.0f, 5.0f, SKIP}, 5, true, 5.0f},
      {"beyond the end of the history", {SKIP, 1.0f, SKIP, 3.0f, 5.0f, SKIP}, 40, true, 5.0f},
      {"before the branch began", {SKIP, 1.0f, SKIP, 3.0f, 5.0f, SKIP}, 0, false, 0.0f},
      {"before the first snapshot", {1.0f, 1.0f, 1.0f, 1.0f, 1.0f, 1.0f}, -1, false, 0.0f},
      {"a skipped snapshot after a zero entry",
       {0.0f, SKIP, 3.0f, SKIP, SKIP, SKIP},
       1,
       true,
       0.0f},
      {"a single entry", {SKIP, SKIP, SKIP, SKIP, SKIP, 7.0f}, 5, true, 7.0f},
      {"never observed", {SKIP, SKIP, SKIP, SKIP, SKIP, SKIP}, 5, false, 0.0f},
  };
  for (size_t k = 0; k < sizeof(cases) / sizeof(cases[0]); k++) {
    float peak = UNTOUCHED;
    const bool resolved = sham_history_running_peak(cases[k].history, N, cases[k].snapshot, &peak);
    const float expected = cases[k].resolved ? cases[k].peak : (float)UNTOUCHED;
    if (resolved != cases[k].resolved || peak != expected) {
      fprintf(stderr, "%s: resolved %d peak %g\n", cases[k].name, resolved, (double)peak);
      TEST_ASSERT(0, cases[k].name);
    }
  }
  return TEST_PASS;
}

/**
 * @test   test_peak_snapshot
 * @brief  The first observed snapshot whose entry equals the final value
 */
int test_peak_snapshot(void) {
  static const struct {
    const char *name;
    float history[N];
    bool resolved;
    int snapshot;
  } cases[] = {
      {"growing to the end", {1.0f, 2.0f, 3.0f, 4.0f, 5.0f, 6.0f}, true, 5},
      {"a peak held to the end", {1.0f, 2.0f, 4.0f, 4.0f, 4.0f, 4.0f}, true, 2},
      {"held over skipped snapshots", {SKIP, 2.0f, SKIP, 4.0f, SKIP, 4.0f}, true, 3},
      {"observed no longer", {1.0f, SKIP, 4.0f, 4.0f, SKIP, SKIP}, true, 2},
      {"a single entry", {SKIP, SKIP, 3.0f, SKIP, SKIP, SKIP}, true, 2},
      {"zero throughout", {SKIP, 0.0f, 0.0f, SKIP, SKIP, SKIP}, true, 1},
      {"never observed", {SKIP, SKIP, SKIP, SKIP, SKIP, SKIP}, false, 0},
  };
  for (size_t k = 0; k < sizeof(cases) / sizeof(cases[0]); k++) {
    int snapshot = UNTOUCHED;
    const bool resolved = sham_history_peak_snapshot(cases[k].history, N, &snapshot);
    const int expected = cases[k].resolved ? cases[k].snapshot : UNTOUCHED;
    if (resolved != cases[k].resolved || snapshot != expected) {
      fprintf(stderr, "%s: resolved %d snapshot %d\n", cases[k].name, resolved, snapshot);
      TEST_ASSERT(0, cases[k].name);
    }
  }
  return TEST_PASS;
}

/**
 * @test   test_formation_redshift
 * @brief  Where the history first reached half its final value
 *
 * The interpolated cases are chosen so that log(half / below) / log(above / below) is a simple
 * fraction: from 1 to 4 with half 2 it is 1/2, from 1 to 16 with half 8 it is 3/4.
 */
int test_formation_redshift(void) {
  static const struct {
    const char *name;
    float history[N];
    bool resolved;
    double redshift;
  } cases[] = {
      /* z = 8 to 6, half way */
      {"between two adjacent snapshots", {SKIP, 1.0f, 4.0f, SKIP, SKIP, SKIP}, true, 7.0},
      /* z = 10 to 4, half way; reading a skipped snapshot as zero would lose the entry below */
      {"across skipped snapshots", {1.0f, SKIP, SKIP, 4.0f, SKIP, 4.0f}, true, 7.0},
      /* z = 8 to 0, three quarters of the way */
      {"a crossing bracketed by the last snapshot",
       {0.5f, 1.0f, SKIP, SKIP, SKIP, 16.0f},
       true,
       2.0},
      /* the last entry below half counts, not the first: z = 6 to 4, half way */
      {"from the last entry below half", {0.25f, 0.5f, 1.0f, 4.0f, SKIP, SKIP}, true, 5.0},
      {"an entry of exactly half", {1.0f, SKIP, 2.0f, 3.0f, 4.0f, SKIP}, true, 6.0},
      {"exactly half, held", {1.0f, 2.0f, 2.0f, SKIP, 4.0f, SKIP}, true, 8.0},
      {"first entry exactly half", {SKIP, 2.0f, SKIP, 4.0f, SKIP, SKIP}, true, 8.0},
      {"first entry above half", {SKIP, 3.0f, SKIP, 4.0f, SKIP, SKIP}, false, 0.0},
      {"a single entry", {SKIP, SKIP, 4.0f, SKIP, SKIP, SKIP}, false, 0.0},
      {"zero just below the crossing", {SKIP, 0.0f, 4.0f, SKIP, SKIP, SKIP}, false, 0.0},
      {"zero, then exactly half", {0.0f, 2.0f, 4.0f, SKIP, SKIP, SKIP}, true, 8.0},
      {"zero, then below half", {0.0f, 1.0f, 4.0f, SKIP, SKIP, SKIP}, true, 7.0},
      {"zero throughout", {SKIP, 0.0f, 0.0f, SKIP, SKIP, SKIP}, false, 0.0},
      {"never observed", {SKIP, SKIP, SKIP, SKIP, SKIP, SKIP}, false, 0.0},
  };
  for (size_t k = 0; k < sizeof(cases) / sizeof(cases[0]); k++) {
    double redshift = UNTOUCHED;
    const bool resolved =
        sham_history_formation_redshift(cases[k].history, redshifts, N, &redshift);
    const double expected = cases[k].resolved ? cases[k].redshift : (double)UNTOUCHED;
    if (resolved != cases[k].resolved || !(fabs(redshift - expected) <= 1.0e-12)) {
      fprintf(stderr, "%s: resolved %d redshift %.15g\n", cases[k].name, resolved, redshift);
      TEST_ASSERT(0, cases[k].name);
    }
  }
  return TEST_PASS;
}

int main(void) {
  printf("%s", BLUE);
  printf("============================================================\n");
  printf("Test Suite: shared SHAM history functions\n");
  printf("============================================================\n");
  printf("%s", NC);

  TEST_RUN(test_running_peak);
  TEST_RUN(test_peak_snapshot);
  TEST_RUN(test_formation_redshift);

  TEST_SUMMARY();
  return TEST_RESULT();
}
