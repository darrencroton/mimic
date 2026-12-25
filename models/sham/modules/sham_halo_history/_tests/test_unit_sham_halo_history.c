/**
 * @file    test_unit_sham_halo_history.c
 * @brief   Unit tests for the sham_halo_history module
 *
 * Calls the module over hand-made FoF workspaces, one call per snapshot, and
 * compares every property it owns with values worked out by hand:
 * - init(): both parameters' domains, model.seed_all_subhalos and the length of
 *   the snapshot list, each refusal naming its key
 * - one branch: peaks, history, resolution, state at the mass peak and the
 *   satellite flag through a skipped snapshot, a mass dip, an equalled peak, a
 *   recovery and a rise too small for float; and a branch that starts at zero mass
 * - mergers: a table of two-branch cases with the mass each side of the ratio
 *   and its 1e-6 allowance, whole-particle 1:3 and 1:4 ratios, the ratio at the
 *   lost branch's peak, skipped snapshots, a late main branch and zero masses;
 *   a lost branch with a merger sum of its own; a lost row carried on; created rows
 * - every row order of a FoF group, and validation before any write
 * - the registered module through the core's dispatch
 */

#include "framework/test_framework.h"
#include "core/fof_workspace.h"
#include "core/galaxy_pool.h"
#include "core/module_interface.h"
#include "core/module_registry.h"
#include "framework/test_phase_config.h"
#include "include/globals.h"
#include "include/types.h"
#include "util/error.h"
#include "util/memory.h"

#include <float.h>
#include <math.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>

/* Shared SHAM test fixture boilerplate (counters, config reset, parameter helper) */
#include "modules/_tests/sham_test_fixtures.h"

extern int sham_halo_history_init(void);
extern int sham_halo_history_process(struct ModuleContext *ctx, struct Halo *halos, int ngal);
extern int sham_halo_history_cleanup(void);

/** Rows available to one test */
#define MAX_ROWS 8

/** A snapshot at which a branch is not in the catalogue, in a table of masses */
#define ABSENT (-1.0)

/* ============================================================================
 * FIXTURES
 * ============================================================================ */

static struct Halo rows[MAX_ROWS];
static struct GalaxyData galaxies[MAX_ROWS];

/** @brief A valid configuration; a NULL parameter value leaves that parameter out */
static void configure(const char *particles, const char *ratio) {
  reset_config();
  sham_list_history_pipeline();
  MimicConfig.SeedAllSubhalos = 1;
  MimicConfig.Snaplistlen = MIMIC_SNAPSHOT_ARRAY_LENGTH;
  if (particles != NULL) {
    sham_add_parameter("ShamHistoryMinParticles", particles);
  }
  if (ratio != NULL) {
    sham_add_parameter("ShamMajorMergerRatio", ratio);
  }
}

/** @brief A new branch in row i: default galaxy properties, its own central, never observed */
static void start_branch(int i, int type, long long id) {
  memset(&rows[i], 0, sizeof(rows[i]));
  memset(&galaxies[i], 0, sizeof(galaxies[i])); /* padding too: tests compare whole structs */
  init_galaxy_defaults(&galaxies[i]);
  rows[i].Type = type;
  rows[i].UniqueGalaxyID = id;
  rows[i].CentralHalo = i;
  rows[i].SnapNum = -1;
  rows[i].galaxy = &galaxies[i];
}

/** @brief What the catalogue and the core give row i at the next snapshot */
static void set_halo(int i, int type, double mvir, float vmax, double vvir, int len) {
  rows[i].Type = type;
  rows[i].Mvir = mvir;
  rows[i].Vmax = vmax;
  rows[i].Vvir = vvir;
  rows[i].Len = len;
}

/** @brief Make row i a lost branch, without mass or particles, whose local central is main_row */
static void lose_branch(int i, int main_row) {
  rows[i].Type = 2;
  rows[i].Mvir = 0.0;
  rows[i].Len = 0;
  rows[i].CentralHalo = main_row;
}

/** @brief One FoF step over rows [0, ngal), then SnapNum as the core's marshaller sets it */
static int step(int snapshot, int ngal) {
  struct ModuleContext ctx;
  memset(&ctx, 0, sizeof(ctx));
  ctx.snapshot_number = snapshot;
  const int rc = sham_halo_history_process(&ctx, rows, ngal);
  for (int i = 0; rc == 0 && i < ngal; i++) {
    rows[i].SnapNum = snapshot;
  }
  return rc;
}

/** One expected history entry; every snapshot not listed must hold exactly -1 */
struct Entry {
  int snapshot;
  float value;
};

/** @brief Whether galaxy i's whole history is exactly the listed entries and -1 elsewhere */
static bool history_is(int i, const struct Entry *entries, int count) {
  for (int s = 0; s < MIMIC_SNAPSHOT_ARRAY_LENGTH; s++) {
    float expected = -1.0f;
    for (int e = 0; e < count; e++) {
      if (entries[e].snapshot == s) {
        expected = entries[e].value;
      }
    }
    if (galaxies[i].ShamMpeakHistory[s] != expected) {
      fprintf(stderr, "history[%d] = %.9g, expected %.9g\n", s,
              (double)galaxies[i].ShamMpeakHistory[s], (double)expected);
      return false;
    }
  }
  return true;
}

/** @brief Copy the ten properties the module owns, so that all else can be compared as bytes */
static void copy_owned(struct GalaxyData *to, const struct GalaxyData *from) {
  to->ShamVpeak = from->ShamVpeak;
  to->ShamMpeak = from->ShamMpeak;
  to->ShamNpeak = from->ShamNpeak;
  to->ShamVmaxAtMpeak = from->ShamVmaxAtMpeak;
  to->ShamVvirAtMpeak = from->ShamVvirAtMpeak;
  memcpy(to->ShamMpeakHistory, from->ShamMpeakHistory, sizeof(to->ShamMpeakHistory));
  to->ShamSnapResolved = from->ShamSnapResolved;
  to->ShamWasSatellite = from->ShamWasSatellite;
  to->ShamMajorMergerMass = from->ShamMajorMergerMass;
  to->ShamUnmeasuredMergers = from->ShamUnmeasuredMergers;
}

/* ============================================================================
 * INIT
 * ============================================================================ */

/**
 * @test   test_init_refusals
 * @brief  Each bad setting is refused with a message that names its key; the limits are accepted
 */
int test_init_refusals(void) {
  const int length = MIMIC_SNAPSHOT_ARRAY_LENGTH;
  const struct {
    const char *particles;
    const char *ratio;
    int seed;
    int snapshots;
    const char *refused_key; /* text naming the key in the refusal; NULL when init() succeeds */
  } cases[] = {
      {"20", "0.3333333", 1, length, NULL},
      {"1", "1.0", 1, length, NULL},
      {"20", "1e-6", 1, 1, NULL},
      {"20", "0.25", 0, length, "model.seed_all_subhalos"},
      {"20", "0.25", 1, length + 1, "input.snapshot_list_file"},
      {NULL, "0.25", 1, length, "ShamHistoryMinParticles"},
      {"0", "0.25", 1, length, "sham_halo_history: ShamHistoryMinParticles = 0 must be"},
      {"-5", "0.25", 1, length, "sham_halo_history: ShamHistoryMinParticles = -5 must be"},
      {"nan", "0.25", 1, length, "ShamHistoryMinParticles"},
      {"inf", "0.25", 1, length, "ShamHistoryMinParticles"},
      {"20.5", "0.25", 1, length, "ShamHistoryMinParticles"},
      {"99999999999", "0.25", 1, length, "ShamHistoryMinParticles"},
      {"20", NULL, 1, length, "ShamMajorMergerRatio"},
      {"20", "0", 1, length,
       "ShamMajorMergerRatio = 0 out of valid range (0, 1] - sham_halo_history: smaller"},
      {"20", "-0.25", 1, length,
       "ShamMajorMergerRatio = -0.25 out of valid range (0, 1] - sham_halo_history: smaller"},
      {"20", "1.0001", 1, length,
       "ShamMajorMergerRatio = 1.0001 out of valid range (0, 1] - sham_halo_history: smaller"},
      {"20", "nan", 1, length, "ShamMajorMergerRatio"},
      {"20", "inf", 1, length, "ShamMajorMergerRatio"},
  };
  for (size_t k = 0; k < sizeof(cases) / sizeof(cases[0]); k++) {
    configure(cases[k].particles, cases[k].ratio);
    MimicConfig.SeedAllSubhalos = cases[k].seed;
    MimicConfig.Snaplistlen = cases[k].snapshots;
    start_branch(0, 0, 1);
    TEST_ASSERT(sham_capture_log(), "tmpfile() opens a file for the log");
    const int init_rc = sham_halo_history_init();
    const int process_rc = step(0, 1);
    const char *log = sham_captured_log();
    const char *key = cases[k].refused_key;
    const bool as_expected = (key == NULL)
                                 ? (init_rc == 0 && process_rc == 0)
                                 : (init_rc != 0 && process_rc != 0 && strstr(log, key) != NULL);
    if (!as_expected) {
      fprintf(stderr, "case %zu (%s): init %d, process %d, log: %s\n", k,
              key != NULL ? key : "valid", init_rc, process_rc, log);
      TEST_ASSERT(0, "init() accepts or refuses each row of the table, naming the key");
    }
    TEST_ASSERT_EQUAL(sham_halo_history_cleanup(), 0, "cleanup succeeds");
  }
  TEST_ASSERT(sham_capture_log(), "tmpfile() opens a file for the log");
  TEST_ASSERT(step(0, 1) != 0, "process() is refused after cleanup");
  (void)sham_captured_log();
  check_memory_leaks();
  return TEST_PASS;
}

/* ============================================================================
 * ONE BRANCH
 * ============================================================================ */

/**
 * @test   test_branch_history
 * @brief  Every property of one branch through a skip, a dip, an equalled peak and a recovery
 *
 * The branch begins at snapshot 2 and is not observed at snapshot 4. Resolution needs 40 particles.
 * No step writes anything else, or keeps memory.
 */
int test_branch_history(void) {
  configure("40", "0.25");
  TEST_ASSERT_EQUAL(sham_halo_history_init(), 0, "init succeeds");
  start_branch(0, 0, 7);
  const struct GalaxyData *gal = &galaxies[0];
  TEST_ASSERT(history_is(0, NULL, 0), "a new galaxy's history is -1 throughout");
  TEST_ASSERT_EQUAL(gal->ShamSnapResolved, -1, "a new galaxy is unresolved");
  galaxies[0].StellarMass = 5.0f; /* another module's, not to be touched */
  galaxies[0].ShamGhost = 0;
  const size_t utility_bytes = memory_category_bytes(MEM_UTILITY);

  static const struct {
    const char *name;
    int snapshot, type;
    double mvir;
    float vmax;
    double vvir;
    int len;
    /* expected after the step */
    float vpeak, mpeak;
    int npeak, resolved;
    float vmax_at_mpeak;
    double vvir_at_mpeak;
    int was_satellite;
  } steps[] = {
      {"one particle short of resolved", 2, 0, 10.0, 100.0f, 90.0, 39, /**/
       100.0f, 10.0f, 39, -1, 100.0f, 90.0, 0},
      {"grows and is resolved", 3, 0, 20.0, 150.0f, 110.5, 40, /**/
       150.0f, 20.0f, 40, 3, 150.0f, 110.5, 0},
      {"dips as a satellite; Vmax peaks alone", 5, 1, 12.0, 160.0f, 110.5, 24, /**/
       160.0f, 20.0f, 40, 3, 150.0f, 110.5, 1},
      {"equals its peak as a central again", 6, 0, 20.0, 155.0f, 111.0, 45, /**/
       160.0f, 20.0f, 45, 3, 150.0f, 110.5, 1},
      {"recovers above it", 7, 0, 20.1, 140.0f, 112.25, 41, /**/
       160.0f, 20.1f, 45, 3, 140.0f, 112.25, 1},
      /* 20.1f is 20.10000038, so 20.1000005 is above it and rounds to it: the peak is equalled */
      {"rises by less than a float can hold", 8, 0, 20.1000005, 130.0f, 113.0, 41, /**/
       160.0f, 20.1f, 45, 3, 140.0f, 112.25, 1},
  };
  static const struct Entry history[] = {{2, 10.0f}, {3, 20.0f}, {5, 20.0f},
                                         {6, 20.0f}, {7, 20.1f}, {8, 20.1f}};

  for (size_t k = 0; k < sizeof(steps) / sizeof(steps[0]); k++) {
    set_halo(0, steps[k].type, steps[k].mvir, steps[k].vmax, steps[k].vvir, steps[k].len);
    struct Halo expected_row;
    static struct GalaxyData expected_galaxy;
    memcpy(&expected_row, &rows[0], sizeof(expected_row));
    memcpy(&expected_galaxy, &galaxies[0], sizeof(expected_galaxy));
    TEST_ASSERT_EQUAL(step(steps[k].snapshot, 1), 0, "the FoF step succeeds");
    expected_row.SnapNum = steps[k].snapshot; /* set by step() */
    copy_owned(&expected_galaxy, &galaxies[0]);
    TEST_ASSERT(memcmp(&expected_row, &rows[0], sizeof(expected_row)) == 0 &&
                    memcmp(&expected_galaxy, &galaxies[0], sizeof(expected_galaxy)) == 0,
                "nothing but the module's own properties is written");
    TEST_ASSERT(memory_category_bytes(MEM_UTILITY) == utility_bytes, "no memory is kept");
    if (gal->ShamVpeak != steps[k].vpeak || gal->ShamMpeak != steps[k].mpeak ||
        gal->ShamNpeak != steps[k].npeak || gal->ShamSnapResolved != steps[k].resolved ||
        gal->ShamVmaxAtMpeak != steps[k].vmax_at_mpeak ||
        gal->ShamVvirAtMpeak != steps[k].vvir_at_mpeak ||
        gal->ShamWasSatellite != steps[k].was_satellite) {
      fprintf(stderr, "Vpeak %g Mpeak %.9g Npeak %d resolved %d Vmax %g Vvir %g satellite %d\n",
              (double)gal->ShamVpeak, (double)gal->ShamMpeak, gal->ShamNpeak, gal->ShamSnapResolved,
              (double)gal->ShamVmaxAtMpeak, gal->ShamVvirAtMpeak, gal->ShamWasSatellite);
      TEST_ASSERT(0, steps[k].name);
    }
    TEST_ASSERT(history_is(0, history, (int)k + 1), steps[k].name);
  }
  TEST_ASSERT(gal->ShamMajorMergerMass == 0.0 && gal->ShamUnmeasuredMergers == 0,
              "a branch that nothing merges into has no mergers");
  sham_halo_history_cleanup();
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_branch_starting_at_zero_mass
 * @brief  Zero mass is an observation: entry 0, not -1, and the first zero is the peak so far
 */
int test_branch_starting_at_zero_mass(void) {
  configure("1", "0.25");
  TEST_ASSERT_EQUAL(sham_halo_history_init(), 0, "init succeeds");
  start_branch(0, 1, 7);
  set_halo(0, 1, 0.0, 50.0f, 0.0, 5);
  TEST_ASSERT_EQUAL(step(0, 1), 0, "a zero mass is accepted");
  TEST_ASSERT(galaxies[0].ShamVmaxAtMpeak == 50.0f, "the first snapshot is the peak so far");
  TEST_ASSERT_EQUAL(galaxies[0].ShamWasSatellite, 1, "a branch may start as a satellite");
  TEST_ASSERT_EQUAL(galaxies[0].ShamSnapResolved, 0, "snapshot 0 is a valid resolution snapshot");
  set_halo(0, 0, 0.0, 60.0f, 0.0, 5);
  TEST_ASSERT_EQUAL(step(1, 1), 0, "and again");
  TEST_ASSERT(galaxies[0].ShamVmaxAtMpeak == 50.0f && galaxies[0].ShamVpeak == 60.0f,
              "a second zero only equals the peak");
  set_halo(0, 0, 3.0, 55.0f, 44.0, 9);
  TEST_ASSERT_EQUAL(step(2, 1), 0, "then a mass");
  TEST_ASSERT(galaxies[0].ShamVmaxAtMpeak == 55.0f && galaxies[0].ShamVvirAtMpeak == 44.0,
              "the first positive mass is a new peak");
  static const struct Entry history[] = {{0, 0.0f}, {1, 0.0f}, {2, 3.0f}};
  TEST_ASSERT(history_is(0, history, 3), "the zero entries are 0");
  sham_halo_history_cleanup();
  check_memory_leaks();
  return TEST_PASS;
}

/* ============================================================================
 * MERGERS
 * ============================================================================ */

/** Snapshots 0 to 3 of a two-branch case; the merger is found at snapshot 4 */
#define MERGER_SNAPSHOT 4

/** Particle mass of the Millennium simulations, 1e10 Msun/h */
#define PARTICLE 0.0860657

/**
 * @test   test_two_branch_mergers
 * @brief  The mass and the unmeasured count a single merger leaves on the main branch
 *
 * Every halo has one particle by Len, far below the 1000 needed to be resolved: no cut applies.
 */
int test_two_branch_mergers(void) {
  static const struct {
    const char *name;
    const char *ratio;
    double main_mass[MERGER_SNAPSHOT];
    double lost_mass[MERGER_SNAPSHOT];
    double merger_mass;
    int unmeasured;
  } cases[] = {
      /* The ratio and its allowance. 2097152 = 2^21, so 0.5 - 1e-6 lies 2.097 units below 2^20. */
      {"ratio at the threshold", "0.5", {8, 8, 8, 8}, {4, 4, 4, 4}, 4.0, 0},
      {"9.5e-7 below the threshold",
       "0.5",
       {2097152, 2097152, 2097152, 2097152},
       {1048574, 1048574, 1048574, 1048574},
       1048574.0,
       0},
      {"1.43e-6 below the threshold",
       "0.5",
       {2097152, 2097152, 2097152, 2097152},
       {1048573, 1048573, 1048573, 1048573},
       0.0,
       0},
      {"equal masses at ratio 1", "1", {8, 8, 8, 8}, {8, 8, 8, 8}, 8.0, 0},
      {"the lost branch is the larger", "0.5", {3, 3, 3, 3}, {4, 4, 4, 4}, 3.0, 0},
      {"the lost branch is far larger", "0.5", {1, 1, 1, 1}, {4, 4, 4, 4}, 0.0, 0},

      /* Whole particles. As floats, 26 : 78 is 2.4e-8 below 1/3. */
      {"26 of 78 particles at 1:3",
       "0.33333333333333333",
       {78 * PARTICLE, 78 * PARTICLE, 78 * PARTICLE, 78 * PARTICLE},
       {26 * PARTICLE, 26 * PARTICLE, 26 * PARTICLE, 26 * PARTICLE},
       2.237708f,
       0},
      {"25 of 78 particles at 1:3",
       "0.33333333333333333",
       {78 * PARTICLE, 78 * PARTICLE, 78 * PARTICLE, 78 * PARTICLE},
       {25 * PARTICLE, 25 * PARTICLE, 25 * PARTICLE, 25 * PARTICLE},
       0.0,
       0},
      {"25 of 100 particles at 1:4",
       "0.25",
       {100 * PARTICLE, 100 * PARTICLE, 100 * PARTICLE, 100 * PARTICLE},
       {25 * PARTICLE, 25 * PARTICLE, 25 * PARTICLE, 25 * PARTICLE},
       2.1516426f,
       0},
      {"24 of 100 particles at 1:4",
       "0.25",
       {100 * PARTICLE, 100 * PARTICLE, 100 * PARTICLE, 100 * PARTICLE},
       {24 * PARTICLE, 24 * PARTICLE, 24 * PARTICLE, 24 * PARTICLE},
       0.0,
       0},

      /* The ratio belongs to the lost branch's peak, not to its end. */
      {"major at the peak, minor at the end", "0.5", {4, 4, 40, 40}, {1, 3, 2, 1}, 3.0, 0},
      {"minor at the peak, major at the end", "0.5", {40, 4, 4, 4}, {3, 3, 3, 3}, 0.0, 0},
      {"the peak is the first of two equal", "0.5", {4, 4, 40, 40}, {1, 3, 1, 3}, 3.0, 0},
      {"the main branch's mass has dipped", "0.5", {8, 3, 3, 3}, {1, 4, 4, 4}, 4.0, 0},

      /* Snapshots at which one branch is not observed. */
      {"main skips the lost branch's peak", "0.5", {4, ABSENT, 40, 40}, {1, 3, 2, 1}, 3.0, 0},
      {"lost branch skips before merging", "0.5", {4, 4, 40, 40}, {1, 3, ABSENT, ABSENT}, 3.0, 0},
      {"main begins at the peak", "0.5", {ABSENT, 4, 4, 4}, {1, 3, 3, 3}, 3.0, 0},
      {"main begins after the peak", "0.5", {ABSENT, ABSENT, 4, 4}, {1, 3, 3, 3}, 0.0, 1},

      /* A zero mass has no ratio. */
      {"lost branch without mass", "0.5", {4, 4, 4, 4}, {0, 0, 0, 0}, 0.0, 1},
      {"main without mass at the peak", "0.5", {0, 0, 4, 4}, {1, 3, 3, 3}, 0.0, 1},
      {"both without mass", "0.5", {0, 0, 0, 0}, {0, 0, 0, 0}, 0.0, 1},
  };
  for (size_t k = 0; k < sizeof(cases) / sizeof(cases[0]); k++) {
    configure("1000", cases[k].ratio);
    TEST_ASSERT_EQUAL(sham_halo_history_init(), 0, "init succeeds");
    start_branch(0, 0, 10);
    start_branch(1, 1, 20);
    const struct Halo absent_row = {.Type = 3, .galaxy = NULL};
    for (int s = 0; s < MERGER_SNAPSHOT; s++) {
      /* An unobserved branch leaves a retired row in its place, which the module must ignore. */
      const struct Halo main_row = rows[0];
      const struct Halo lost_row = rows[1];
      const bool main_present = cases[k].main_mass[s] >= 0.0;
      const bool lost_present = cases[k].lost_mass[s] >= 0.0;
      set_halo(0, 0, cases[k].main_mass[s], 200.0f, 200.0, 1);
      set_halo(1, 1, cases[k].lost_mass[s], 100.0f, 100.0, 1);
      if (!main_present) {
        rows[0] = absent_row;
      }
      if (!lost_present) {
        rows[1] = absent_row;
      }
      TEST_ASSERT_EQUAL(step(s, 2), 0, "the FoF step succeeds");
      if (!main_present) {
        rows[0] = main_row;
      }
      if (!lost_present) {
        rows[1] = lost_row;
      }
    }
    const struct GalaxyData lost_before = galaxies[1];
    set_halo(0, 0, 50.0, 200.0f, 200.0, 1);
    lose_branch(1, 0);
    TEST_ASSERT_EQUAL(step(MERGER_SNAPSHOT, 2), 0, "the FoF step of the merger succeeds");
    if (galaxies[0].ShamMajorMergerMass != cases[k].merger_mass ||
        galaxies[0].ShamUnmeasuredMergers != cases[k].unmeasured) {
      fprintf(stderr, "%s: merger mass %.9g (expected %.9g), unmeasured %d (expected %d)\n",
              cases[k].name, galaxies[0].ShamMajorMergerMass, cases[k].merger_mass,
              galaxies[0].ShamUnmeasuredMergers, cases[k].unmeasured);
      TEST_ASSERT(0, cases[k].name);
    }
    TEST_ASSERT(memcmp(&lost_before, &galaxies[1], sizeof(lost_before)) == 0,
                "nothing is written on the lost branch");
    TEST_ASSERT(galaxies[0].ShamSnapResolved == -1 && galaxies[1].ShamSnapResolved == -1,
                cases[k].name);
    sham_halo_history_cleanup();
  }
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_lost_branch_keeps_its_own_merger_sum
 * @brief  When B (peak 6, own sum 4) merges into C (10), C gains 6 and not 10
 */
int test_lost_branch_keeps_its_own_merger_sum(void) {
  configure("20", "0.25");
  TEST_ASSERT_EQUAL(sham_halo_history_init(), 0, "init succeeds");
  start_branch(0, 0, 30); /* C */
  start_branch(1, 1, 20); /* B */
  start_branch(2, 1, 10); /* A */
  set_halo(0, 0, 10.0, 300.0f, 200.0, 100);
  set_halo(1, 1, 6.0, 200.0f, 150.0, 60);
  set_halo(2, 1, 4.0, 100.0f, 120.0, 40);
  TEST_ASSERT_EQUAL(step(0, 3), 0, "three branches observed");

  lose_branch(2, 1);
  TEST_ASSERT_EQUAL(step(1, 3), 0, "A merges into B, a satellite");
  TEST_ASSERT(galaxies[1].ShamMajorMergerMass == 4.0 && galaxies[0].ShamMajorMergerMass == 0.0,
              "A's mass goes to B, the row at its CentralHalo, and not to the FoF central");

  lose_branch(1, 0);
  rows[2].CentralHalo = 0;
  TEST_ASSERT_EQUAL(step(2, 3), 0, "B merges into C, still carrying A's row");
  TEST_ASSERT(galaxies[0].ShamMajorMergerMass == 6.0, "C gains B's peak and nothing of B's sum");
  TEST_ASSERT(galaxies[1].ShamMajorMergerMass == 4.0, "B's own sum stays on B");
  TEST_ASSERT_EQUAL(galaxies[0].ShamUnmeasuredMergers, 0, "A, lost earlier, is not a new merger");
  sham_halo_history_cleanup();
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_type_2_rows_are_counted_once
 * @brief  A lost row carried on adds nothing more, measured or not; a created row adds nothing
 */
int test_type_2_rows_are_counted_once(void) {
  configure("20", "0.25");
  TEST_ASSERT_EQUAL(sham_halo_history_init(), 0, "init succeeds");
  start_branch(0, 0, 10);
  start_branch(1, 1, 20); /* measured: 5 of 10 */
  start_branch(2, 1, 30); /* unmeasured: no mass */
  start_branch(3, 2, -1); /* created by a module: Type 2, never observed */
  start_branch(4, 2, -2); /* created before the first inheritance: SnapNum -1 */
  set_halo(0, 0, 10.0, 300.0f, 200.0, 100);
  set_halo(1, 1, 5.0, 200.0f, 150.0, 50);
  set_halo(2, 1, 0.0, 100.0f, 0.0, 1);
  TEST_ASSERT_EQUAL(step(0, 3), 0, "three branches observed");
  rows[3].CentralHalo = 0;
  rows[3].SnapNum = 0;
  rows[4].CentralHalo = 0;

  lose_branch(1, 0);
  lose_branch(2, 0);
  rows[1].Vmax = 900.0f; /* above its peaks, and not to be read */
  rows[1].Mvir = 500.0;
  for (int snapshot = 1; snapshot <= 3; snapshot++) {
    TEST_ASSERT_EQUAL(step(snapshot, 5), 0, "the FoF step succeeds");
    TEST_ASSERT(galaxies[0].ShamMajorMergerMass == 5.0, "the major merger is counted once");
    TEST_ASSERT_EQUAL(galaxies[0].ShamUnmeasuredMergers, 1, "the unmeasured one is counted once");
  }
  static const struct Entry lost_history[] = {{0, 5.0f}};
  TEST_ASSERT(history_is(1, lost_history, 1), "a lost branch's history ends where it was lost");
  TEST_ASSERT(galaxies[1].ShamVpeak == 200.0f && galaxies[1].ShamMpeak == 5.0f,
              "and its peaks stay as they were");
  sham_halo_history_cleanup();
  check_memory_leaks();
  return TEST_PASS;
}

/* ============================================================================
 * ROW ORDER AND VALIDATION
 * ============================================================================ */

/** Rows of the FoF group whose order is permuted */
#define GROUP_ROWS 5

/** @brief One step over the group with logical row order[j] in workspace slot j */
static int permuted_step(int snapshot, const int *order, struct Halo *logical) {
  int slot[GROUP_ROWS];
  for (int j = 0; j < GROUP_ROWS; j++) {
    slot[order[j]] = j;
  }
  for (int j = 0; j < GROUP_ROWS; j++) {
    rows[j] = logical[order[j]];
    rows[j].CentralHalo = slot[logical[order[j]].CentralHalo];
  }
  const int rc = step(snapshot, GROUP_ROWS);
  for (int j = 0; j < GROUP_ROWS; j++) {
    logical[order[j]].SnapNum = rows[j].SnapNum;
  }
  return rc;
}

/** @brief Five new branches with these masses: row 0 the FoF central, the others satellites */
static void start_group(const double *mass, struct Halo *logical) {
  for (int i = 0; i < GROUP_ROWS; i++) {
    start_branch(i, i == 0 ? 0 : 1, 100 + i);
    set_halo(i, i == 0 ? 0 : 1, mass[i], 100.0f + (float)i, 90.0, 30);
    logical[i] = rows[i];
  }
}

/** @brief Make one row of the group a lost branch whose main branch is main_row */
static void lose_from_group(struct Halo *logical, int i, int main_row) {
  logical[i].Type = 2;
  logical[i].Mvir = 0.0;
  logical[i].Len = 0;
  logical[i].CentralHalo = main_row;
}

/**
 * @test   test_row_order_does_not_matter
 * @brief  All 120 orders of the rows give every branch of two groups the same bytes
 *
 * The first group has two main branches and three mergers. Central A (100000) gains 100000 and
 * 32000, satellite B (8) gains 2.5; both main branches also grow at the snapshot of the mergers,
 * which must not enter any ratio. A inherits a sum of 1e-5f, so small that 1e-5f + 32000 + 100000
 * and 1e-5f + 100000 + 32000 differ in their last bit when added from the left: only the two new
 * masses added first give one answer for both orders.
 *
 * In the second group four branches merge into the central in one step. Each peaked at the snapshot
 * at which the central had the same mass, so every ratio is 1 and the masses added are 524288,
 * 31/1024 and twice 2^-11 + 2^-34. Added in ascending order they give their exact sum. Added to
 * 524288 one by one they lose each 2^-34, and the sum, 524288 + 2^-5, rounds to another float.
 */
int test_row_order_does_not_matter(void) {
  configure("20", "0.25");
  TEST_ASSERT_EQUAL(sham_halo_history_init(), 0, "init succeeds");
  static struct GalaxyData reference[GROUP_ROWS];
  static struct GalaxyData four_reference[GROUP_ROWS];
  int orders = 0;
  for (int code = 0; code < 5 * 5 * 5 * 5 * 5; code++) {
    int order[GROUP_ROWS];
    bool used[GROUP_ROWS] = {false};
    bool permutation = true;
    for (int j = 0, rest = code; j < GROUP_ROWS; j++, rest /= GROUP_ROWS) {
      order[j] = rest % GROUP_ROWS;
      permutation = permutation && !used[order[j]];
      used[order[j]] = true;
    }
    if (!permutation) {
      continue;
    }
    static const double mass[GROUP_ROWS] = {100000.0, 8.0, 100000.0, 32000.0, 2.5};
    struct Halo logical[GROUP_ROWS];
    start_group(mass, logical);
    TEST_ASSERT_EQUAL(permuted_step(0, order, logical), 0, "five branches observed");
    galaxies[0].ShamMajorMergerMass = 1.0e-5f;
    logical[0].Mvir = 1.0e6;
    logical[1].Mvir = 1.0e6;
    for (int i = 2; i < GROUP_ROWS; i++) {
      lose_from_group(logical, i, (i == 4) ? 1 : 0);
    }
    TEST_ASSERT_EQUAL(permuted_step(1, order, logical), 0, "three of them merge");
    if (orders == 0) {
      memcpy(reference, galaxies, sizeof(reference));
      TEST_ASSERT(galaxies[0].ShamMajorMergerMass == 1.0e-5f + 132000.0,
                  "A adds the step's 132000 to the sum it inherited");
      TEST_ASSERT(galaxies[1].ShamMajorMergerMass == 2.5, "B gains 2.5");
      TEST_ASSERT(galaxies[0].ShamMpeak == 1.0e6f, "A has grown");
    }
    TEST_ASSERT(memcmp(reference, galaxies, sizeof(reference)) == 0,
                "every order gives every branch the same bytes");

    const double tiny = 0x1p-11 + 0x1p-34;
    const double small = 31.0 / 1024.0;
    const double large = 524288.0;
    const double masses[3][GROUP_ROWS] = {
        {tiny, tiny, tiny, 0.0, 0.0},
        {small, 0.0, 0.0, small, 0.0},
        {large, 0.0, 0.0, 0.0, large},
    };
    start_group(masses[0], logical);
    for (int s = 0; s < 3; s++) {
      for (int i = 0; i < GROUP_ROWS; i++) {
        logical[i].Mvir = masses[s][i];
      }
      TEST_ASSERT_EQUAL(permuted_step(s, order, logical), 0, "five branches observed");
    }
    for (int i = 1; i < GROUP_ROWS; i++) {
      lose_from_group(logical, i, 0);
    }
    TEST_ASSERT_EQUAL(permuted_step(3, order, logical), 0, "four of them merge into one");
    if (orders == 0) {
      memcpy(four_reference, galaxies, sizeof(four_reference));
    }
    TEST_ASSERT(memcmp(four_reference, galaxies, sizeof(four_reference)) == 0,
                "every order of four mergers gives every branch the same bytes");
    TEST_ASSERT(galaxies[0].ShamMajorMergerMass == 524288.0 + 0x1p-5 + 0x1p-33,
                "four mergers add up to their exact sum");
    TEST_ASSERT((float)galaxies[0].ShamMajorMergerMass == 524288.0625f,
                "the exact sum rounds up to the next float, which is what a ranking compares");
    orders++;
  }
  TEST_ASSERT_EQUAL(orders, 120, "all 5! orders were tried");
  sham_halo_history_cleanup();
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_validation_before_any_write
 * @brief  One bad last row fails the step, names the row and leaves the good rows untouched
 */
int test_validation_before_any_write(void) {
  enum {
    CASE_VALID,
    CASE_MVIR_AT_FLOAT_LIMIT,
    CASE_VMAX_NEGATIVE,
    CASE_VMAX_NAN,
    CASE_VMAX_INFINITE,
    CASE_VVIR_NAN,
    CASE_MVIR_NEGATIVE,
    CASE_MVIR_NAN,
    CASE_MVIR_INFINITE,
    CASE_MVIR_ABOVE_FLOAT,
    CASE_VPEAK_NAN,
    CASE_VPEAK_INFINITE,
    CASE_MPEAK_NEGATIVE,
    CASE_TYPE_4,
    CASE_NO_GALAXY,
    CASE_CENTRAL_OUTSIDE,
    CASE_CENTRAL_IS_LOST,
    NUM_CASES
  };
  configure("20", "0.25");
  TEST_ASSERT_EQUAL(sham_halo_history_init(), 0, "init succeeds");
  for (int c = 0; c < NUM_CASES; c++) {
    for (int i = 0; i < 3; i++) {
      start_branch(i, i == 0 ? 0 : 1, 501 + i);
      set_halo(i, i == 0 ? 0 : 1, 8.0, 100.0f, 90.0, 30);
    }
    TEST_ASSERT_EQUAL(step(0, 3), 0, "three good rows");
    lose_branch(1, 0);
    set_halo(0, 0, 9.0, 110.0f, 95.0, 31);
    switch (c) {
    case CASE_MVIR_AT_FLOAT_LIMIT:
      rows[2].Mvir = (double)FLT_MAX;
      break;
    case CASE_VMAX_NEGATIVE:
      rows[2].Vmax = -1.0f;
      break;
    case CASE_VMAX_NAN:
      rows[2].Vmax = NAN;
      break;
    case CASE_VMAX_INFINITE:
      rows[2].Vmax = INFINITY;
      break;
    case CASE_VVIR_NAN:
      rows[2].Vvir = NAN;
      break;
    case CASE_MVIR_NEGATIVE:
      rows[2].Mvir = -1.0e-3;
      break;
    case CASE_MVIR_NAN:
      rows[2].Mvir = NAN;
      break;
    case CASE_MVIR_INFINITE:
      rows[2].Mvir = INFINITY;
      break;
    case CASE_MVIR_ABOVE_FLOAT:
      rows[2].Mvir = 1.0e39;
      break;
    case CASE_VPEAK_NAN:
      galaxies[2].ShamVpeak = NAN;
      break;
    case CASE_VPEAK_INFINITE:
      galaxies[2].ShamVpeak = INFINITY;
      break;
    case CASE_MPEAK_NEGATIVE:
      galaxies[2].ShamMpeak = -1.0f;
      break;
    case CASE_TYPE_4:
      rows[2].Type = 4;
      break;
    case CASE_NO_GALAXY:
      rows[2].galaxy = NULL;
      break;
    case CASE_CENTRAL_OUTSIDE:
      lose_branch(2, 3);
      break;
    case CASE_CENTRAL_IS_LOST:
      lose_branch(2, 1);
      break;
    default:
      break;
    }
    struct Halo rows_before[3];
    static struct GalaxyData galaxies_before[3];
    memcpy(rows_before, rows, sizeof(rows_before));
    memcpy(galaxies_before, galaxies, sizeof(galaxies_before));
    TEST_ASSERT(sham_capture_log(), "tmpfile() opens a file for the log");
    const int rc = step(1, 3);
    const char *log = sham_captured_log();
    if (c == CASE_VALID || c == CASE_MVIR_AT_FLOAT_LIMIT) {
      TEST_ASSERT_EQUAL(rc, 0, "good rows, and a mass of exactly the largest float, are accepted");
      TEST_ASSERT(galaxies[0].ShamMajorMergerMass == 8.0, "and the step does its work");
      TEST_ASSERT(galaxies[2].ShamMpeak == (c == CASE_VALID ? 8.0f : FLT_MAX),
                  "the peak mass is stored exactly");
      continue;
    }
    TEST_ASSERT(c != CASE_MVIR_ABOVE_FLOAT || strstr(log, "Mvir=9.9999999999999994e+38") != NULL,
                "a mass above the largest float is given in full");
    if (rc == 0 || strstr(log, "UniqueGalaxyID 503") == NULL ||
        memcmp(rows_before, rows, sizeof(rows_before)) != 0 ||
        memcmp(galaxies_before, galaxies, sizeof(galaxies_before)) != 0) {
      fprintf(stderr, "bad-row case %d: returned %d, log: %s\n", c, rc, log);
      TEST_ASSERT(0, "a bad row fails the step, is named and nothing is written");
    }
  }

  start_branch(0, 0, 501);
  set_halo(0, 0, 8.0, 100.0f, 90.0, 30);
  TEST_ASSERT(sham_capture_log(), "tmpfile() opens a file for the log");
  TEST_ASSERT(step(-1, 1) != 0, "a snapshot before the history is refused");
  TEST_ASSERT(step(MIMIC_SNAPSHOT_ARRAY_LENGTH, 1) != 0, "and one past its end");
  TEST_ASSERT(sham_halo_history_process(NULL, rows, 1) != 0, "and a missing context");
  TEST_ASSERT(step(1, 0) != 0, "and an empty workspace");
  struct ModuleContext context;
  memset(&context, 0, sizeof(context));
  TEST_ASSERT(sham_halo_history_process(&context, NULL, 1) != 0, "and one without an array");
  (void)sham_captured_log();
  TEST_ASSERT_EQUAL(step(MIMIC_SNAPSHOT_ARRAY_LENGTH - 1, 1), 0, "the last snapshot is accepted");
  const struct Entry history[] = {{MIMIC_SNAPSHOT_ARRAY_LENGTH - 1, 8.0f}};
  TEST_ASSERT(history_is(0, history, 1), "and recorded in the last element");
  sham_halo_history_cleanup();
  check_memory_leaks();
  return TEST_PASS;
}

/* ============================================================================
 * REGISTERED DISPATCH
 * ============================================================================ */

/**
 * @test   test_registered_dispatch
 * @brief  The generated registration runs the module in pre_timestep over a core workspace
 *
 * The third row was lost since the last snapshot. Its merger is counted before the survival
 * module, which the order rule puts after this one, retires the row.
 */
int test_registered_dispatch(void) {
  enum { NUM_ROWS = 3 };
  configure("20", "0.25");
  MimicConfig.pre_timestep = NULL; /* module_system_cleanup() frees the phase: allocate it */
  MimicConfig.num_pre_timestep = 0;
  MimicConfig.SubSteps = 1;
  ensure_modules_registered();
  test_pre_timestep_add("sham_halo_history", PROCESSING_MODE_FULL_HALO);
  test_pre_timestep_add("sham_retire_orphans", PROCESSING_MODE_FULL_HALO);
  TEST_ASSERT_EQUAL(module_system_init(), 0, "module_system_init succeeds");

  struct GalaxyPool *pool = galaxy_pool_create(8);
  struct FoFWorkspace workspace;
  memset(&workspace, 0, sizeof(workspace));
  workspace.halos = mymalloc_cat(NUM_ROWS * sizeof(struct Halo), MEM_HALOS);
  memset(workspace.halos, 0, NUM_ROWS * sizeof(struct Halo));
  workspace.count = NUM_ROWS;
  workspace.capacity = NUM_ROWS;
  workspace.base_count = NUM_ROWS;
  workspace.pool = pool;
  workspace.identity =
      (struct RecordIdentitySpace){.unit = 5, .rows_per_unit = 10, .fits = true, .units = 6};
  for (int i = 0; i < NUM_ROWS; i++) {
    struct Halo *h = &workspace.halos[i];
    h->Type = i;
    h->UniqueGalaxyID = 100 + i;
    h->CentralHalo = i;
    h->SnapNum = 2;
    h->Mvir = 10.0 - i;
    h->Vmax = 200.0f;
    h->Len = 30;
    h->galaxy = galaxy_pool_alloc(pool);
    init_galaxy_defaults(h->galaxy);
  }
  workspace.halos[0].galaxy->ShamMpeakHistory[2] = 10.0f;
  workspace.halos[2].CentralHalo = 0;
  workspace.halos[2].Mvir = 0.0;
  workspace.halos[2].Len = 0;
  workspace.halos[2].galaxy->ShamMpeakHistory[2] = 5.0f;
  workspace.halos[2].galaxy->ShamMpeak = 5.0f;
  struct ModuleContext context;
  memset(&context, 0, sizeof(context));
  context.snapshot_number = 3;
  context.num_substeps = 1;
  context.central_galaxy = &workspace.halos[0];
  context.params = &MimicConfig;

  execute_module_pipeline(&context, &workspace); /* fatal on a non-zero return */
  TEST_ASSERT(workspace.halos[0].galaxy->ShamMpeakHistory[3] == 10.0f &&
                  workspace.halos[1].galaxy->ShamMpeakHistory[3] == 9.0f,
              "the dispatched step records both branches");
  TEST_ASSERT(workspace.halos[0].galaxy->ShamWasSatellite == 0 &&
                  workspace.halos[1].galaxy->ShamWasSatellite == 1,
              "and tells the satellite from the central");
  TEST_ASSERT(workspace.halos[0].galaxy->ShamMajorMergerMass == 5.0 && workspace.halos[2].Type == 3,
              "the lost branch's merger is counted, and then its row is retired");

  TEST_ASSERT_EQUAL(module_system_cleanup(), 0, "module_system_cleanup succeeds");
  fof_workspace_destroy(&workspace);
  galaxy_pool_destroy(pool);
  check_memory_leaks();
  return TEST_PASS;
}

/* ============================================================================
 * MAIN
 * ============================================================================ */

int main(void) {
  printf("%s", BLUE);
  printf("============================================================\n");
  printf("Test Suite: sham_halo_history (peaks, history, mergers)\n");
  printf("============================================================\n");
  printf("%s", NC);

  init_memory_system(0);
  initialize_error_handling(LOG_LEVEL_WARNING, NULL);

  TEST_RUN(test_init_refusals);
  TEST_RUN(test_branch_history);
  TEST_RUN(test_branch_starting_at_zero_mass);
  TEST_RUN(test_two_branch_mergers);
  TEST_RUN(test_lost_branch_keeps_its_own_merger_sum);
  TEST_RUN(test_type_2_rows_are_counted_once);
  TEST_RUN(test_row_order_does_not_matter);
  TEST_RUN(test_validation_before_any_write);
  TEST_RUN(test_registered_dispatch);

  TEST_SUMMARY();
  return TEST_RESULT();
}
