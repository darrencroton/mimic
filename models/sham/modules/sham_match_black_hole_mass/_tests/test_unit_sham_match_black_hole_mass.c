/**
 * @file    test_unit_sham_match_black_hole_mass.c
 * @brief   Unit tests for sham_match_black_hole_mass and the coupling of shared/sham_matching.h
 *
 * The run is sham_test_context()'s: a volume of 8000 Mpc^3 at h = 0.5, and eight snapshots of which
 * 5, 6 and 7 (z = 1, 0.25 and 0) are output. The target of the matched snapshots is a table read at
 * z = 0, where it is constant at 10^-3 per Mpc^3 and dex from 10^6 to 10^8 Msun. It therefore holds
 * 16 objects, and rank K has log10 M = 8 - (K + 1/2) / 8.
 *
 * The code that this module shares with sham_match_stellar_mass is tested by that module's unit
 * test. Here are what is this module's own: that each of its parameters is read, by name, into the
 * setting it names; the coupling; the properties it writes; and the count of black holes in rows
 * without a stellar mass.
 */

#include "framework/test_framework.h"
#include "util/error.h"
#include "util/memory.h"

#include <math.h>
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
#include <unistd.h>

/* Shared SHAM test fixture boilerplate (counters, log capture, parameters, rows) */
#include "modules/_tests/sham_test_fixtures.h"

#include "shared/sham_assignment.h"
#include "shared/sham_matching.h"
#include "shared/sham_random.h"

extern int sham_match_black_hole_mass_init(void);
extern int sham_match_black_hole_mass_process_snapshot(const struct SnapshotContext *ctx,
                                                       const struct Halo *halos, int64_t count);
extern int sham_match_black_hole_mass_cleanup(void);
extern int sham_match_stellar_mass_init(void);
extern int sham_match_stellar_mass_cleanup(void);

#define COUNT(array) (sizeof(array) / sizeof((array)[0]))

#define STARS "sham_match_stellar_mass"
#define BLACK_HOLES "sham_match_black_hole_mass"

#define HUBBLE 0.5

/** Most rows of any case, and most matching modules one lists */
#define MAX_ROWS 24
#define MAX_LISTED 2

static struct Halo halos[MAX_ROWS];
static struct GalaxyData galaxies[MAX_ROWS];

static const char table_text[] = TABLE_HEADER "0 6 -3\n0 8 -3\n1 6 -2\n1 8 -2\n";

static const struct ShamSetting table_settings[] = {
    {"ShamSeed", "42"},
    {"ShamPersistentScatter", "0"},
    {"ShamMinVpeak", "80"},
    {"ShamBlackHoleMassProperty", "vpeak"},
    {"ShamBlackHoleMassRhoS", "1"},
    {"ShamBlackHoleMassScatter", "0"},
    {"ShamBlackHoleMassTargetTable", TABLE},
    {"ShamBlackHoleMassTargetRedshift", "0"},
};

/** A made-up double Schechter target, which holds up to z = 1 */
static const struct ShamSetting schechter_settings[] = {
    {"ShamSeed", "42"},
    {"ShamPersistentScatter", "0"},
    {"ShamMinVpeak", "80"},
    {"ShamBlackHoleMassProperty", "vpeak"},
    {"ShamBlackHoleMassRhoS", "1"},
    {"ShamBlackHoleMassScatter", "0"},
    {"ShamBlackHoleTargetLogMstar", "8.2"},
    {"ShamBlackHoleTargetPhi1", "2e-3"},
    {"ShamBlackHoleTargetAlpha1", "-0.3"},
    {"ShamBlackHoleTargetPhi2", "1e-3"},
    {"ShamBlackHoleTargetAlpha2", "-1.2"},
    {"ShamBlackHoleTargetHubble", "0.7"},
    {"ShamBlackHoleTargetLogMassFloor", "5"},
    {"ShamBlackHoleTargetRedshiftMax", "1"},
};

/* ============================================================================
 * FIXTURES
 * ============================================================================ */

static const struct ShamMatchingModule black_hole_mass = {
    BLACK_HOLES, sham_match_black_hole_mass_init, sham_match_black_hole_mass_cleanup};

/** @brief Configure a run of this module alone, with up to MAX_CHANGES settings changed */
static void configure(const struct ShamSetting *settings, size_t num_settings,
                      const struct ShamSetting *changes) {
  sham_configure_matching(BLACK_HOLES, settings, num_settings, changes);
}

/** @brief Start the module on the table */
static int start(const struct ShamSetting *changes) {
  configure(table_settings, COUNT(table_settings), changes);
  return sham_match_black_hole_mass_init();
}

/** @brief List matching modules in post_snapshot, in this order; the first NULL ends them */
static void list_matching_modules(const char *const names[MAX_LISTED]) {
  static struct PhaseModuleConfig phase[MAX_LISTED];
  int n = 0;
  for (; n < MAX_LISTED && names[n] != NULL; n++) {
    phase[n] = (struct PhaseModuleConfig){.module_name = (char *)names[n],
                                          .processing_mode = PROCESSING_MODE_SNAPSHOT};
  }
  MimicConfig.post_snapshot = phase;
  MimicConfig.num_post_snapshot = n;
}

/** @brief The captured log from the first line of the sham modules on */
static const char *captured_lines(void) {
  const char *first = strstr(sham_captured_log(), "SHAM ");
  return (first != NULL) ? first : "";
}

static struct SnapshotContext context_of(int snapshot) {
  const struct SnapshotContext ctx = {snapshot, MimicConfig.ZZ[snapshot], 0.0, &MimicConfig};
  return ctx;
}

/** @brief Match the first rows as one snapshot of the configured run */
static int match(int snapshot, int64_t count) {
  const struct SnapshotContext ctx = context_of(snapshot);
  return sham_match_black_hole_mass_process_snapshot(&ctx, (count > 0) ? halos : NULL, count);
}

/** @brief Rows with IDs from 1 up and ShamVpeak falling by 1 km/s a row from 200, all holding a
 *         black hole mass and a stellar mass of before */
static void fill_rows(int count) {
  for (int i = 0; i < count; i++) {
    sham_test_row(&halos[i], &galaxies[i], i % 2, i + 1, 200.0f - (float)i);
    galaxies[i].BlackHoleMass = 7.0f;
    galaxies[i].BlackHoleMassStatus = SHAM_STATUS_ASSIGNED;
    galaxies[i].StellarMass = 9.0f;
    galaxies[i].StellarMassStatus = SHAM_STATUS_ASSIGNED;
    galaxies[i].ShamGhost = 0;
  }
}

/** @brief Whether a row holds a status and the mass of its rank, to a float's precision */
static bool holds(int row, int status, int rank) {
  const struct GalaxyData *g = &galaxies[row];
  const double mass = (status == SHAM_STATUS_ASSIGNED)
                          ? pow(10.0, 8.0 - ((double)rank + 0.5) / 8.0) * HUBBLE / 1.0e10
                          : 0.0;
  const bool right =
      g->BlackHoleMassStatus == status && fabs((double)g->BlackHoleMass - mass) <= 1.0e-6 * mass;
  if (!right) {
    fprintf(stderr, "row %d: status %d, mass %.9g; expected status %d, mass %.9g\n", row,
            g->BlackHoleMassStatus, (double)g->BlackHoleMass, status, mass);
  }
  return right;
}

/** @brief Whether every one of the first rows is as the module's reset leaves it */
static bool all_reset(int count) {
  for (int i = 0; i < count; i++) {
    if (!holds(i, SHAM_STATUS_NOT_MATCHED, 0)) {
      return false;
    }
  }
  return true;
}

/* ============================================================================
 * STARTUP
 * ============================================================================ */

/**
 * @test   test_parameter_names
 * @brief  A row for each parameter the module reads, which fails if the module does not read it, or
 *         reads it as another; ShamBlackHoleMassRhoS has its rows in test_coupling_refusals
 */
int test_parameter_names(void) {
  static const struct ShamStartupCase with_table[] = {
      {.name = "the table target"},
      {.name = "a found floor",
       .changes = {{"ShamMinVpeak", NULL},
                   {"ShamCompletenessFraction", "0.9"},
                   {"ShamMinParticles", "100"}}},
      {.name = "ShamSeed", .changes = {{"ShamSeed", "-1"}}, .message = "ShamSeed = -1"},
      {.name = "ShamPersistentScatter",
       .changes = {{"ShamPersistentScatter", "2"}},
       .message = "ShamPersistentScatter = 2 must be 0 or 1"},
      {.name = "ShamMinVpeak",
       .changes = {{"ShamMinVpeak", "0.999"}},
       .message = "ShamMinVpeak = 0.999 must be at least 1"},
      {.name = "ShamCompletenessFraction",
       .changes = {{"ShamMinVpeak", NULL},
                   {"ShamCompletenessFraction", "1.5"},
                   {"ShamMinParticles", "100"}},
       .message = "ShamCompletenessFraction = 1.5"},
      {.name = "ShamMinParticles",
       .changes = {{"ShamMinParticles", "100"}},
       .message = "ShamMinVpeak = 80 fixes the floor, so ShamMinParticles"},
      {.name = "ShamBlackHoleMassProperty",
       .changes = {{"ShamBlackHoleMassProperty", "Vpeak"}},
       .message = "ShamBlackHoleMassProperty = 'Vpeak' is not one of vpeak, mpeak"},
      {.name = "ShamBlackHoleMassAlpha",
       .changes = {{"ShamBlackHoleMassAlpha", "0.5"}},
       .message =
           "ShamBlackHoleMassAlpha = 0.5 is read only with ShamBlackHoleMassProperty = valpha"},
      {.name = "ShamBlackHoleMassEpoch",
       .changes = {{"ShamBlackHoleMassEpoch", "4"}},
       .message = "ShamBlackHoleMassEpoch = 4 is read only with "
                  "ShamBlackHoleMassProperty = mass_at_epoch"},
      {.name = "ShamBlackHoleMassScatter",
       .changes = {{"ShamBlackHoleMassScatter", "1.5"}},
       .message = "ShamBlackHoleMassScatter = 1.5"},
      {.name = "ShamBlackHoleMassTargetTable",
       .changes = {{"ShamBlackHoleMassTargetTable", "/nonexistent/table.txt"}},
       .message = "ShamBlackHoleMassTargetTable = /nonexistent/table.txt cannot be used"},
      {.name = "ShamBlackHoleMassTargetRedshift",
       .changes = {{"ShamBlackHoleMassTargetRedshift", "1.5"}},
       .message = "ShamBlackHoleMassTargetRedshift = 1.5, but ShamBlackHoleMassTargetTable = "},
  };
  TEST_ASSERT(sham_check_startup(&black_hole_mass, table_settings, COUNT(table_settings),
                                 with_table, COUNT(with_table)),
              "each case is refused with its words, or accepted");

  static const struct ShamStartupCase with_schechter[] = {
      {.name = "the Schechter target"},
      {.name = "ShamBlackHoleTargetLogMstar",
       .changes = {{"ShamBlackHoleTargetLogMstar", NULL}},
       .message = "ShamBlackHoleTargetLogMstar is missing"},
      {.name = "ShamBlackHoleTargetPhi1",
       .changes = {{"ShamBlackHoleTargetPhi1", NULL}},
       .message = "ShamBlackHoleTargetPhi1 is missing"},
      {.name = "ShamBlackHoleTargetAlpha1",
       .changes = {{"ShamBlackHoleTargetAlpha1", NULL}},
       .message = "ShamBlackHoleTargetAlpha1 is missing"},
      {.name = "ShamBlackHoleTargetPhi2",
       .changes = {{"ShamBlackHoleTargetPhi2", NULL}},
       .message = "ShamBlackHoleTargetPhi2 is missing"},
      {.name = "ShamBlackHoleTargetAlpha2",
       .changes = {{"ShamBlackHoleTargetAlpha2", NULL}},
       .message = "ShamBlackHoleTargetAlpha2 is missing"},
      {.name = "ShamBlackHoleTargetHubble",
       .changes = {{"ShamBlackHoleTargetHubble", NULL}},
       .message = "ShamBlackHoleTargetHubble is missing"},
      {.name = "ShamBlackHoleTargetLogMassFloor",
       .changes = {{"ShamBlackHoleTargetLogMassFloor", NULL}},
       .message = "ShamBlackHoleTargetLogMassFloor is missing"},
      {.name = "ShamBlackHoleTargetRedshiftMax",
       .changes = {{"ShamBlackHoleTargetRedshiftMax", NULL}},
       .message = "ShamBlackHoleTargetRedshiftMax is missing"},
  };
  TEST_ASSERT(sham_check_startup(&black_hole_mass, schechter_settings, COUNT(schechter_settings),
                                 with_schechter, COUNT(with_schechter)),
              "each case is refused with its words, or accepted");
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_coupling_refusals
 * @brief  The correlation: its range, and any but 1 with each property that can be unresolved
 */
int test_coupling_refusals(void) {
  static const struct ShamStartupCase cases[] = {
      {.name = "no correlation",
       .changes = {{"ShamBlackHoleMassRhoS", NULL}},
       .message = "'ShamBlackHoleMassRhoS' not found"},
      {.name = "a correlation of -1", .changes = {{"ShamBlackHoleMassRhoS", "-1"}}},
      {.name = "a correlation of 0", .changes = {{"ShamBlackHoleMassRhoS", "0"}}},
      {.name = "above 1",
       .changes = {{"ShamBlackHoleMassRhoS", "1.0000000000000002"}},
       .message = "ShamBlackHoleMassRhoS = 1.0000000000000002 must be from -1 to 1"},
      {.name = "below -1",
       .changes = {{"ShamBlackHoleMassRhoS", "-1.5"}},
       .message = "ShamBlackHoleMassRhoS = -1.5 must be from -1 to 1"},

      {.name = "coupled mpeak",
       .changes = {{"ShamBlackHoleMassProperty", "mpeak"}, {"ShamBlackHoleMassRhoS", "0.6"}}},
      {.name = "coupled valpha",
       .changes = {{"ShamBlackHoleMassProperty", "valpha"},
                   {"ShamBlackHoleMassAlpha", "0.5"},
                   {"ShamBlackHoleMassRhoS", "0.5"}},
       .message = "ShamBlackHoleMassRhoS = 0.5 cannot be used with "
                  "ShamBlackHoleMassProperty = valpha"},
      {.name = "coupled mass_at_epoch",
       .changes = {{"ShamBlackHoleMassProperty", "mass_at_epoch"},
                   {"ShamBlackHoleMassEpoch", "4"},
                   {"ShamBlackHoleMassRhoS", "0"}},
       .message = "ShamBlackHoleMassRhoS = 0 cannot be used with "
                  "ShamBlackHoleMassProperty = mass_at_epoch"},
      {.name = "coupled major_merger_mass",
       .changes = {{"ShamBlackHoleMassProperty", "major_merger_mass"},
                   {"ShamBlackHoleMassRhoS", "0.75"}},
       .message = "ShamBlackHoleMassRhoS = 0.75 cannot be used with "
                  "ShamBlackHoleMassProperty = major_merger_mass"},
      {.name = "reversed formation_redshift",
       .changes = {{"ShamBlackHoleMassProperty", "formation_redshift"},
                   {"ShamBlackHoleMassRhoS", "-1"}},
       .message = "ShamBlackHoleMassRhoS = -1 cannot be used with "
                  "ShamBlackHoleMassProperty = formation_redshift"},
      {.name = "major_merger_mass in its own order",
       .changes = {{"ShamBlackHoleMassProperty", "major_merger_mass"}}},
  };
  TEST_ASSERT(sham_check_startup(&black_hole_mass, table_settings, COUNT(table_settings), cases,
                                 COUNT(cases)),
              "each case is refused with its words, or accepted, and leaves nothing allocated");
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_order
 * @brief  The module starts after the stellar module in post_snapshot, and each of the two refuses
 *         the other order, whichever starts first
 */
int test_order(void) {
  static const char *const in_order[MAX_LISTED] = {STARS, BLACK_HOLES};
  static const char *const reversed[MAX_LISTED] = {BLACK_HOLES, STARS};
  static const char refusal[] = "SHAM pipeline order: matching module " BLACK_HOLES
                                " must come after " STARS " in modules.post_snapshot";
  static const struct {
    const char *const *listed;
    int (*init)(void);
    int (*cleanup)(void);
    bool accepted;
  } cases[] = {
      {in_order, sham_match_black_hole_mass_init, sham_match_black_hole_mass_cleanup, true},
      {reversed, sham_match_black_hole_mass_init, sham_match_black_hole_mass_cleanup, false},
      {reversed, sham_match_stellar_mass_init, sham_match_stellar_mass_cleanup, false},
  };
  for (size_t i = 0; i < COUNT(cases); i++) {
    configure(table_settings, COUNT(table_settings), NULL);
    list_matching_modules(cases[i].listed);
    TEST_ASSERT(sham_capture_log(), "tmpfile() opens a file for the log");
    const int rc = cases[i].init();
    const char *log = sham_captured_log();
    TEST_ASSERT(cases[i].accepted ? rc == 0 : rc == -1 && strstr(log, refusal) != NULL, refusal);
    cases[i].cleanup();
  }
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_setup_line
 * @brief  The startup line, whole, with the correlation as a number
 */
int test_setup_line(void) {
  static const struct {
    struct ShamSetting changes[MAX_CHANGES];
    bool table;
    const char *line;
  } cases[] = {
      {.table = true,
       .changes = {{"ShamBlackHoleMassRhoS", "0.6"}, {"ShamBlackHoleMassScatter", "0.3"}},
       .line = "SHAM setup quantity=black_hole_mass property=vpeak alpha=unavailable "
               "epoch_snapshot=unavailable epoch_redshift=unavailable "
               "scatter=0.29999999999999999 rho_s=0.59999999999999998 target=table "
               "source=made up for this test, phi = const\n"},
      {.changes = {{"ShamBlackHoleMassRhoS", "-0.0"}},
       .line = "SHAM setup quantity=black_hole_mass property=vpeak alpha=unavailable "
               "epoch_snapshot=unavailable epoch_redshift=unavailable scatter=0 rho_s=0 "
               "target=schechter source=unavailable\n"},
  };
  for (size_t i = 0; i < COUNT(cases); i++) {
    if (cases[i].table) {
      configure(table_settings, COUNT(table_settings), cases[i].changes);
    } else {
      configure(schechter_settings, COUNT(schechter_settings), cases[i].changes);
    }
    TEST_ASSERT(sham_capture_log(), "tmpfile() opens a file for the log");
    const int rc = sham_match_black_hole_mass_init();
    const char *log = captured_lines();
    TEST_ASSERT_EQUAL(rc, 0, cases[i].line);
    TEST_ASSERT_STRING_EQUAL(log, cases[i].line, cases[i].line);
    sham_match_black_hole_mass_cleanup();
  }
  check_memory_leaks();
  return TEST_PASS;
}

/* ============================================================================
 * MATCHING
 * ============================================================================ */

/**
 * @test   test_matched_snapshot
 * @brief  Every status, masses solved by hand, no other property written, and the log lines whole
 *
 * Rows 0 to 17 are in the catalogue and row 18 is below the floor. The property is V_alpha with an
 * exponent of 1, which falls with the row; row 3 has none, so it comes last. The 16 objects of the
 * target reach ranks 0 to 15, and rank 16, row 17, is beyond them.
 *
 * A snapshot that is not matched then leaves every row, of any Type, at the defaults, which are
 * those a new galaxy has, and logs nothing.
 */
int test_matched_snapshot(void) {
  static const struct ShamSetting changes[MAX_CHANGES] = {{"ShamBlackHoleMassProperty", "valpha"},
                                                          {"ShamBlackHoleMassAlpha", "1"},
                                                          {"ShamMinVpeak", "183"}};
  TEST_ASSERT_EQUAL(start(changes), 0, "the module starts");
  fill_rows(19);
  for (int i = 0; i < 19; i++) {
    galaxies[i].ShamVvirAtMpeak = 100.0;
    galaxies[i].ShamVmaxAtMpeak = (i == 3) ? 0.0f : 200.0f - (float)i;
  }
  struct GalaxyData before[19];
  memcpy(before, galaxies, sizeof(before));
  TEST_ASSERT(sham_capture_log(), "tmpfile() opens a file for the log");
  const int rc = match(LAST, 19);
  const char *log = captured_lines();
  TEST_ASSERT_EQUAL(rc, 0, "the snapshot is matched");
  for (int i = 0; i < 17; i++) {
    TEST_ASSERT(i == 3 ? holds(i, SHAM_STATUS_UNRESOLVED, 0)
                       : holds(i, SHAM_STATUS_ASSIGNED, (i < 3) ? i : i - 1),
                "an assigned row, or the unresolved one");
  }
  TEST_ASSERT(holds(17, SHAM_STATUS_BEYOND_TARGET, 0), "the row beyond the target");
  TEST_ASSERT(holds(18, SHAM_STATUS_NOT_IN_CATALOGUE, 0), "the row below the floor");

  static const char lines[] =
      "SHAM floor quantity=black_hole_mass snapshot=7 vpeak=183 kind=fixed bin_total=unavailable "
      "bin_good=unavailable rows=19 candidates=18 density=0.0022499999999999998\n"
      "SHAM audit quantity=black_hole_mass snapshot=7 z=0 candidates=18 resolved=17 assigned=16 "
      "unresolved=1 beyond=1 assignable_density=";
  TEST_ASSERT(strncmp(log, lines, strlen(lines)) == 0,
              "the floor line and then the counts of the audit line");
  double assignable = 0.0;
  double leakage = 0.0;
  const int read =
      sscanf(log + strlen(lines), "%lf reconvolution_dex=unavailable leakage_log_mass=%lf",
             &assignable, &leakage);
  TEST_ASSERT_EQUAL(read, 2, "the two numbers of the audit line");
  TEST_ASSERT_DOUBLE_EQUAL(assignable, 2.0e-3, 1.0e-12, "the target's total is assignable");
  TEST_ASSERT_DOUBLE_EQUAL(leakage, 6.0, 1.0e-8, "down to its lowest mass");
  char whole[1024];
  snprintf(whole, sizeof(whole), "%s%.17g reconvolution_dex=unavailable leakage_log_mass=%.17g\n",
           lines, assignable, leakage);
  TEST_ASSERT_STRING_EQUAL(log, whole,
                           "the two lines whole, and no other, since no stellar mass is matched");

  for (int i = 0; i < 19; i++) {
    galaxies[i].BlackHoleMass = before[i].BlackHoleMass;
    galaxies[i].BlackHoleMassStatus = before[i].BlackHoleMassStatus;
  }
  TEST_ASSERT(memcmp(before, galaxies, sizeof(before)) == 0, "no other property is written");
  sham_match_black_hole_mass_cleanup();

  struct GalaxyData fresh;
  memset(&fresh, 0, sizeof(fresh));
  init_galaxy_defaults(&fresh);
  TEST_ASSERT(fresh.BlackHoleMassStatus == -3 && fresh.BlackHoleMass == 0.0f,
              "the defaults of the two properties");
  TEST_ASSERT_EQUAL(start(changes), 0, "the module starts again");
  halos[4].Type = 2; /* a row another survival module kept */
  for (int i = 0; i < 19; i++) {
    galaxies[i] = before[i];
    before[i].BlackHoleMass = 0.0f;
    before[i].BlackHoleMassStatus = -3;
  }
  TEST_ASSERT(sham_capture_log(), "tmpfile() opens a file for the log");
  const int reset_rc = match(UNMATCHED, 19);
  log = captured_lines();
  TEST_ASSERT_EQUAL(reset_rc, 0, "a snapshot that is not output");
  TEST_ASSERT(memcmp(before, galaxies, sizeof(before)) == 0, "only the two are changed");
  TEST_ASSERT(log[0] == '\0', "it logs nothing");
  sham_match_black_hole_mass_cleanup();
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_coupled_order
 * @brief  The coupled ranks of sixteen rows, read back from their masses without scatter
 *
 * The rank before the coupling is the row's number. The ranks at 0.6 were calculated outside the
 * package, with SciPy's normal quantile, from the formula in shared/sham_ranking.h and the hashes
 * in shared/sham_random.h. They are new at every snapshot and the same with ShamPersistentScatter
 * on. A matched snapshot keeps no memory.
 */
int test_coupled_order(void) {
  static const struct {
    const char *rho_s;
    int snapshot;
    int rank[16];
  } cases[] = {
      {"1", LAST, {0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15}},
      {"-1", LAST, {15, 14, 13, 12, 11, 10, 9, 8, 7, 6, 5, 4, 3, 2, 1, 0}},
      {"0.6", FIRST_OUTPUT, {0, 1, 5, 8, 11, 2, 9, 7, 4, 6, 14, 3, 13, 10, 12, 15}},
      {"0.6", MIDDLE_OUTPUT, {0, 3, 10, 5, 8, 9, 6, 13, 4, 1, 2, 12, 11, 14, 7, 15}},
      {"0.6", LAST, {2, 0, 8, 12, 5, 1, 3, 6, 10, 9, 7, 4, 13, 14, 11, 15}},
  };
  static const char *const persistent[] = {"0", "1"};
  for (size_t i = 0; i < COUNT(cases); i++) {
    for (size_t p = 0; p < COUNT(persistent); p++) {
      const struct ShamSetting changes[MAX_CHANGES] = {{"ShamBlackHoleMassRhoS", cases[i].rho_s},
                                                       {"ShamPersistentScatter", persistent[p]}};
      TEST_ASSERT_EQUAL(start(changes), 0, "the module starts");
      fill_rows(16);
      const size_t after_init = memory_category_bytes(MEM_UTILITY);
      TEST_ASSERT_EQUAL(match(cases[i].snapshot, 16), 0, "the snapshot is matched");
      TEST_ASSERT(memory_category_bytes(MEM_UTILITY) == after_init, "and nothing is kept");
      for (int row = 0; row < 16; row++) {
        TEST_ASSERT(holds(row, SHAM_STATUS_ASSIGNED, cases[i].rank[row]), "a coupled rank");
      }
      sham_match_black_hole_mass_cleanup();
    }
  }
  check_memory_leaks();
  return TEST_PASS;
}

/** @brief A store() for a definition of the test's own */
static void store_in_row(struct GalaxyData *galaxy, int status, float mass) {
  galaxy->BlackHoleMass = mass;
  galaxy->BlackHoleMassStatus = status;
}

/**
 * @test   test_failed_coupling
 * @brief  A coupling that fails after the ranking fails the snapshot, frees the ranking and leaves
 *         every row at the defaults
 *
 * No run file reaches this, since startup refuses what the coupling would. The settings are the
 * test's own, spoiled between sham_matching_init() and sham_matching_process().
 */
int test_failed_coupling(void) {
  static const struct ShamMatchDefinition coupled = {
      .module = "test",
      .log_name = "test",
      .name = "test",
      .parameter_prefix = "ShamTest",
      .schechter_prefix = "ShamTestTarget",
      .scatter_stream = SHAM_STREAM_BLACK_HOLE_MASS_SCATTER,
      .coupling_stream = SHAM_STREAM_BLACK_HOLE_MASS_COUPLING,
      .store = store_in_row,
  };
  static struct ShamMatchParameters parameters; /* large, and all zero */
  parameters.min_vpeak.given = true;
  parameters.min_vpeak.value = 80.0;
  snprintf(parameters.property, sizeof(parameters.property), "vpeak");
  parameters.rho_s = 0.6;
  parameters.target_table.given = true;
  snprintf(parameters.target_table.value, sizeof(parameters.target_table.value), "%s", table_path);
  parameters.target_redshift.given = true;
  snprintf(parameters.target_redshift.value, sizeof(parameters.target_redshift.value), "0");

  configure(table_settings, COUNT(table_settings), NULL);
  struct ShamMatching matching;
  TEST_ASSERT_EQUAL(sham_matching_init(&coupled, &parameters, &matching), 0, "the settings hold");
  const size_t before = memory_category_bytes(MEM_UTILITY);
  const struct SnapshotContext ctx = context_of(LAST);
  fill_rows(16);
  TEST_ASSERT_EQUAL(sham_matching_process(&matching, &ctx, halos, 16), 0, "and match a snapshot");
  TEST_ASSERT_EQUAL(galaxies[0].BlackHoleMassStatus, SHAM_STATUS_ASSIGNED, "with a mass");

  matching.rho_s = 2.0;
  TEST_ASSERT(sham_capture_log(), "tmpfile() opens a file for the log");
  const int rc = sham_matching_process(&matching, &ctx, halos, 16);
  const char *log = captured_lines();
  TEST_ASSERT(rc == -1 && strstr(log, "SHAM couple: rho_S = 2 is not from -1 to 1") != NULL,
              "the coupling fails, and with it the snapshot");
  TEST_ASSERT(strstr(log, "SHAM floor") == NULL && strstr(log, "SHAM audit") == NULL,
              "no line of a matched snapshot");
  TEST_ASSERT(all_reset(16), "every row is at the defaults");
  TEST_ASSERT(memory_category_bytes(MEM_UTILITY) == before, "the ranking is released");
  sham_matching_free(&matching);
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_pairs
 * @brief  The black holes in rows without an assigned stellar mass, and when they are counted
 *
 * Rows 0 to 15 are assigned a black hole mass, and rows 16 and 17 are beyond the target. The
 * stellar statuses are made up to test the count alone: -2, 0, -1 and -3 in rows 1, 4, 6 and 9,
 * which count, and -2 in row 16, which does not. The stellar masses stay those of fill_rows().
 */
int test_pairs(void) {
  static const char *const both[MAX_LISTED] = {STARS, BLACK_HOLES};
  configure(table_settings, COUNT(table_settings), NULL);
  list_matching_modules(both);
  TEST_ASSERT_EQUAL(sham_match_black_hole_mass_init(), 0, "the module starts");
  fill_rows(18);
  galaxies[1].StellarMassStatus = SHAM_STATUS_BEYOND_TARGET;
  galaxies[4].StellarMassStatus = SHAM_STATUS_NOT_IN_CATALOGUE;
  galaxies[6].StellarMassStatus = SHAM_STATUS_UNRESOLVED;
  galaxies[9].StellarMassStatus = SHAM_STATUS_NOT_MATCHED;
  galaxies[16].StellarMassStatus = SHAM_STATUS_BEYOND_TARGET;

  TEST_ASSERT(sham_capture_log(), "tmpfile() opens a file for the log");
  int rc = match(LAST, 18);
  const char *pairs = strstr(captured_lines(), "SHAM audit pairs");
  TEST_ASSERT(rc == 0 && pairs != NULL, "the pairs are counted");
  TEST_ASSERT_STRING_EQUAL(pairs,
                           "SHAM audit pairs snapshot=7 black_holes_without_stellar_mass=4\n",
                           "in the last line, with the four rows");

  TEST_ASSERT(sham_capture_log(), "tmpfile() opens a file for the log");
  rc = match(LAST, 0);
  pairs = strstr(captured_lines(), "SHAM audit pairs");
  TEST_ASSERT(rc == 0 && pairs != NULL, "so they are in a snapshot without rows");
  TEST_ASSERT_STRING_EQUAL(
      pairs, "SHAM audit pairs snapshot=7 black_holes_without_stellar_mass=0\n", "with none");

  TEST_ASSERT(sham_capture_log(), "tmpfile() opens a file for the log");
  rc = match(UNMATCHED, 18);
  TEST_ASSERT(captured_lines()[0] == '\0' && rc == 0, "not at a snapshot that is not matched");
  sham_match_black_hole_mass_cleanup();

  TEST_ASSERT_EQUAL(start(NULL), 0, "the module starts alone, after a run of both");
  fill_rows(18);
  TEST_ASSERT(sham_capture_log(), "tmpfile() opens a file for the log");
  rc = match(LAST, 18);
  TEST_ASSERT(rc == 0 && strstr(captured_lines(), "SHAM audit pairs") == NULL,
              "not in a run without the stellar module");
  sham_match_black_hole_mass_cleanup();
  check_memory_leaks();
  return TEST_PASS;
}

/* ============================================================================
 * MAIN
 * ============================================================================ */

int main(void) {
  printf("%s", BLUE);
  printf("============================================================\n");
  printf("Test Suite: sham_match_black_hole_mass\n");
  printf("============================================================\n");
  printf("%s", NC);

  init_memory_system(0);
  initialize_error_handling(LOG_LEVEL_WARNING, NULL);
  if (!sham_create_table(table_text)) {
    fprintf(stderr, "cannot write the target table %s\n", table_path);
    unlink(table_path);
    return 1;
  }

  TEST_RUN(test_parameter_names);
  TEST_RUN(test_coupling_refusals);
  TEST_RUN(test_order);
  TEST_RUN(test_setup_line);
  TEST_RUN(test_matched_snapshot);
  TEST_RUN(test_coupled_order);
  TEST_RUN(test_failed_coupling);
  TEST_RUN(test_pairs);

  unlink(table_path);
  TEST_SUMMARY();
  return TEST_RESULT();
}
