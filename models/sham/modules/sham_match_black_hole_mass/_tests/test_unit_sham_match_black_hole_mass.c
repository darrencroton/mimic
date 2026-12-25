/**
 * @file    test_unit_sham_match_black_hole_mass.c
 * @brief   Unit tests for sham_match_black_hole_mass and the coupling of shared/sham_matching.h
 *
 * The run is sham_test_context()'s: a volume of 8000 Mpc^3 at h = 0.5, and eight snapshots of which
 * 5, 6 and 7 (z = 1, 0.25 and 0) are output. The target of the matched snapshots is a table read at
 * z = 0, where it is constant at 10^-3 per Mpc^3 and dex from 10^6 to 10^8 Msun. It therefore holds
 * 16 objects, and rank K has log10 M = 8 - (K + 1/2) / 8.
 *
 * The code that this module shares with sham_match_stellar_mass is tested in depth by that module's
 * unit test; here every startup refusal is tested by this module's parameter names.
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

/** Output snapshots, and one that is not */
#define FIRST_OUTPUT 5
#define MIDDLE_OUTPUT 6
#define LAST 7
#define UNMATCHED 4

#define HUBBLE 0.5

/** Most rows of any case but the found floor's, which needs two full bins of ShamVpeak */
#define MAX_ROWS 100
#define FOUND_FLOOR_ROWS 220

/** Most parameters one case changes, and most matching modules one lists */
#define MAX_CHANGES 9
#define MAX_LISTED 3

static struct Halo halos[FOUND_FLOOR_ROWS];
static struct GalaxyData galaxies[FOUND_FLOOR_ROWS];

/** File of the target table */
static char table_path[256];
#define TABLE_HEADER                                                                               \
  "# source: made up for this test, phi = const\n# h: 0.5\n# mass_h_power: -2\n# phi_h_power: 3\n"
static const char table_text[] = TABLE_HEADER "0 6 -3\n0 8 -3\n1 6 -2\n1 8 -2\n";

/** One parameter of a run file; a NULL value takes it out */
struct Setting {
  const char *name;
  const char *value;
};

/** In place of the path of the table, which is not known before the test runs */
#define TABLE "<table>"

static const struct Setting table_settings[] = {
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
static const struct Setting schechter_settings[] = {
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

/** @brief Write the text of the target table */
static bool write_table(const char *text) {
  FILE *file = fopen(table_path, "w");
  if (file == NULL) {
    return false;
  }
  const bool written = fputs(text, file) >= 0;
  return fclose(file) == 0 && written;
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

static void add_setting(const struct Setting *setting) {
  sham_add_parameter(setting->name,
                     (strcmp(setting->value, TABLE) == 0) ? table_path : setting->value);
}

/** @brief Configure a run of this module alone, with up to MAX_CHANGES settings changed */
static void configure(const struct Setting *settings, size_t num_settings,
                      const struct Setting *changes) {
  static const char *const alone[MAX_LISTED] = {BLACK_HOLES};
  (void)sham_test_context(LAST); /* resets the configuration */
  sham_list_history_pipeline();
  list_matching_modules(alone);
  MimicConfig.NOUT = 3;
  MimicConfig.ListOutputSnaps[0] = FIRST_OUTPUT;
  MimicConfig.ListOutputSnaps[1] = MIDDLE_OUTPUT;
  MimicConfig.ListOutputSnaps[2] = LAST;

  for (size_t i = 0; i < num_settings; i++) {
    bool changed = false;
    for (int c = 0; changes != NULL && c < MAX_CHANGES && changes[c].name != NULL; c++) {
      changed = changed || strcmp(changes[c].name, settings[i].name) == 0;
    }
    if (!changed) {
      add_setting(&settings[i]);
    }
  }
  for (int c = 0; changes != NULL && c < MAX_CHANGES && changes[c].name != NULL; c++) {
    if (changes[c].value != NULL) {
      add_setting(&changes[c]);
    }
  }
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

/** One run file and the words its refusal must hold, if it is refused */
struct StartupCase {
  const char *name;
  struct Setting changes[MAX_CHANGES];
  const char *message;
};

/** @brief Start the module on each case; whether each was refused as it says, or accepted */
static bool check_startup(const struct Setting *settings, size_t num_settings,
                          const struct StartupCase *cases, size_t num_cases) {
  const size_t before = memory_category_bytes(MEM_UTILITY);
  const size_t before_io = memory_category_bytes(MEM_IO);
  bool right = true;
  for (size_t i = 0; i < num_cases; i++) {
    configure(settings, num_settings, cases[i].changes);
    if (!sham_capture_log()) {
      return false;
    }
    const int rc = sham_match_black_hole_mass_init();
    const bool held =
        memory_category_bytes(MEM_UTILITY) != before || memory_category_bytes(MEM_IO) != before_io;
    const char *log = sham_captured_log();
    const bool as_expected = (cases[i].message == NULL)
                                 ? rc == 0 && strstr(log, "SHAM setup") != NULL
                                 : rc == -1 && !held && strstr(log, "SHAM setup") == NULL &&
                                       strstr(log, cases[i].message) != NULL;
    if (!as_expected) {
      fprintf(stderr, "%s: init returned %d, log: %s\n", cases[i].name, rc, log);
      right = false;
    }
    sham_match_black_hole_mass_cleanup();
  }
  return right && memory_category_bytes(MEM_UTILITY) == before &&
         memory_category_bytes(MEM_IO) == before_io;
}

/**
 * @test   test_coupling_refusals
 * @brief  The correlation: its range, and any but 1 with each property that can be unresolved
 */
int test_coupling_refusals(void) {
  static const struct StartupCase cases[] = {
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
      {.name = "not a number",
       .changes = {{"ShamBlackHoleMassRhoS", "nan"}},
       .message = "'ShamBlackHoleMassRhoS': non-finite double value 'nan'"},

      {.name = "coupled mpeak",
       .changes = {{"ShamBlackHoleMassProperty", "mpeak"}, {"ShamBlackHoleMassRhoS", "0.6"}}},
      {.name = "coupled vmax",
       .changes = {{"ShamBlackHoleMassProperty", "vmax"}, {"ShamBlackHoleMassRhoS", "0.6"}}},
      {.name = "coupled mvir",
       .changes = {{"ShamBlackHoleMassProperty", "mvir"}, {"ShamBlackHoleMassRhoS", "0.6"}}},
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
      {.name = "formation_redshift in its own order",
       .changes = {{"ShamBlackHoleMassProperty", "formation_redshift"}}},
  };
  TEST_ASSERT(check_startup(table_settings, COUNT(table_settings), cases, COUNT(cases)),
              "each case is refused with its words, or accepted, and leaves nothing allocated");
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_population_and_property_refusals
 * @brief  The shared parameters, the rank property and the scatter
 */
int test_population_and_property_refusals(void) {
  static const struct StartupCase cases[] = {
      {.name = "no seed", .changes = {{"ShamSeed", NULL}}, .message = "'ShamSeed' not found"},
      {.name = "a negative seed", .changes = {{"ShamSeed", "-1"}}, .message = "ShamSeed = -1"},
      {.name = "a seed too large",
       .changes = {{"ShamSeed", "2147483648"}},
       .message = "'ShamSeed': value 2147483648"},
      {.name = "no switch",
       .changes = {{"ShamPersistentScatter", NULL}},
       .message = "'ShamPersistentScatter' not found"},
      {.name = "a switch of 2",
       .changes = {{"ShamPersistentScatter", "2"}},
       .message = "ShamPersistentScatter = 2 must be 0 or 1"},
      {.name = "a floor too low",
       .changes = {{"ShamMinVpeak", "0.999"}},
       .message = "ShamMinVpeak = 0.999 must be at least 1"},
      {.name = "a floor too high",
       .changes = {{"ShamMinVpeak", "10000"}},
       .message = "ShamMinVpeak = 10000 must be at least 1 and below 10000"},
      {.name = "no floor",
       .changes = {{"ShamMinVpeak", NULL}},
       .message = "the floor needs ShamMinVpeak, or ShamCompletenessFraction with "
                  "ShamMinParticles; none is given"},
      {.name = "a found floor",
       .changes = {{"ShamMinVpeak", NULL},
                   {"ShamCompletenessFraction", "0.9"},
                   {"ShamMinParticles", "100"}}},
      {.name = "both kinds of floor",
       .changes = {{"ShamCompletenessFraction", "0.9"}, {"ShamMinParticles", "100"}},
       .message = "ShamMinVpeak = 80 fixes the floor"},
      {.name = "a fixed floor and a particle count",
       .changes = {{"ShamMinParticles", "100"}},
       .message = "ShamMinVpeak = 80 fixes the floor, so ShamMinParticles"},
      {.name = "a fraction alone",
       .changes = {{"ShamMinVpeak", NULL}, {"ShamCompletenessFraction", "0.9"}},
       .message = "ShamMinParticles is missing"},
      {.name = "a particle count alone",
       .changes = {{"ShamMinVpeak", NULL}, {"ShamMinParticles", "100"}},
       .message = "ShamCompletenessFraction is missing"},
      {.name = "a fraction of zero",
       .changes = {{"ShamMinVpeak", NULL},
                   {"ShamCompletenessFraction", "0"},
                   {"ShamMinParticles", "100"}},
       .message = "ShamCompletenessFraction = 0 must be above 0"},
      {.name = "a fraction above one",
       .changes = {{"ShamMinVpeak", NULL},
                   {"ShamCompletenessFraction", "1.5"},
                   {"ShamMinParticles", "100"}},
       .message = "ShamCompletenessFraction = 1.5"},
      {.name = "no particles",
       .changes = {{"ShamMinVpeak", NULL},
                   {"ShamCompletenessFraction", "0.9"},
                   {"ShamMinParticles", "0"}},
       .message = "ShamMinParticles = 0 must be at least 1"},

      {.name = "no property",
       .changes = {{"ShamBlackHoleMassProperty", NULL}},
       .message = "'ShamBlackHoleMassProperty' not found"},
      {.name = "an unknown property",
       .changes = {{"ShamBlackHoleMassProperty", "Vpeak"}},
       .message = "ShamBlackHoleMassProperty = 'Vpeak' is not one of vpeak, mpeak"},
      {.name = "valpha with its exponent",
       .changes = {{"ShamBlackHoleMassProperty", "valpha"}, {"ShamBlackHoleMassAlpha", "-0.5"}}},
      {.name = "valpha without its exponent",
       .changes = {{"ShamBlackHoleMassProperty", "valpha"}},
       .message = "ShamBlackHoleMassProperty = valpha needs ShamBlackHoleMassAlpha"},
      {.name = "an exponent with another property",
       .changes = {{"ShamBlackHoleMassAlpha", "0.5"}},
       .message =
           "ShamBlackHoleMassAlpha = 0.5 is read only with ShamBlackHoleMassProperty = valpha"},
      {.name = "an epoch",
       .changes = {{"ShamBlackHoleMassProperty", "mass_at_epoch"},
                   {"ShamBlackHoleMassEpoch", "7"}}},
      {.name = "an epoch after the first output snapshot",
       .changes = {{"ShamBlackHoleMassProperty", "mass_at_epoch"},
                   {"ShamBlackHoleMassEpoch", "0.25"}},
       .message = "ShamBlackHoleMassEpoch = 0.25 is snapshot 6"},
      {.name = "a negative epoch",
       .changes = {{"ShamBlackHoleMassProperty", "mass_at_epoch"},
                   {"ShamBlackHoleMassEpoch", "-1"}},
       .message = "ShamBlackHoleMassEpoch = -1"},
      {.name = "mass_at_epoch without an epoch",
       .changes = {{"ShamBlackHoleMassProperty", "mass_at_epoch"}},
       .message = "ShamBlackHoleMassProperty = mass_at_epoch needs ShamBlackHoleMassEpoch"},
      {.name = "an epoch with another property",
       .changes = {{"ShamBlackHoleMassEpoch", "4"}},
       .message = "ShamBlackHoleMassEpoch = 4 is read only with "
                  "ShamBlackHoleMassProperty = mass_at_epoch"},

      {.name = "no scatter",
       .changes = {{"ShamBlackHoleMassScatter", NULL}},
       .message = "'ShamBlackHoleMassScatter' not found"},
      {.name = "the largest scatter", .changes = {{"ShamBlackHoleMassScatter", "1"}}},
      {.name = "a scatter too small",
       .changes = {{"ShamBlackHoleMassScatter", "0.0005"}},
       .message = "ShamBlackHoleMassScatter = 0.00050000000000000001 must be 0, or from 0.001"},
      {.name = "a scatter too large",
       .changes = {{"ShamBlackHoleMassScatter", "1.5"}},
       .message = "ShamBlackHoleMassScatter = 1.5"},
      {.name = "a negative scatter",
       .changes = {{"ShamBlackHoleMassScatter", "-0.2"}},
       .message = "ShamBlackHoleMassScatter = -0.2"},
  };
  TEST_ASSERT(check_startup(table_settings, COUNT(table_settings), cases, COUNT(cases)),
              "each case is refused with its words, or accepted, and leaves nothing allocated");
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_target_refusals
 * @brief  A table or the eight Schechter parameters: every other choice, and bad values
 */
int test_target_refusals(void) {
  static const struct StartupCase with_table[] = {
      {.name = "the table at the snapshot's redshift",
       .changes = {{"ShamBlackHoleMassTargetRedshift", "snapshot"}}},
      {.name = "a table without a redshift",
       .changes = {{"ShamBlackHoleMassTargetRedshift", NULL}},
       .message = "needs ShamBlackHoleMassTargetRedshift"},
      {.name = "a word for the redshift",
       .changes = {{"ShamBlackHoleMassTargetRedshift", "nearest"}},
       .message = "ShamBlackHoleMassTargetRedshift = 'nearest' is neither"},
      {.name = "a fixed redshift outside the table",
       .changes = {{"ShamBlackHoleMassTargetRedshift", "1.5"}},
       .message = "ShamBlackHoleMassTargetRedshift = 1.5, but ShamBlackHoleMassTargetTable = "},
      {.name = "no such file",
       .changes = {{"ShamBlackHoleMassTargetTable", "/nonexistent/table.txt"}},
       .message = "ShamBlackHoleMassTargetTable = /nonexistent/table.txt cannot be used"},
      {.name = "a table and a Schechter parameter",
       .changes = {{"ShamBlackHoleTargetAlpha2", "-1.2"}},
       .message = "ShamBlackHoleTargetAlpha2 = -1.2 are both given"},
      {.name = "no target",
       .changes = {{"ShamBlackHoleMassTargetTable", NULL},
                   {"ShamBlackHoleMassTargetRedshift", NULL}},
       .message = "the target needs ShamBlackHoleMassTargetTable, or the 8 parameters "
                  "ShamBlackHoleTargetLogMstar to ShamBlackHoleTargetRedshiftMax; none is given"},
  };
  TEST_ASSERT(check_startup(table_settings, COUNT(table_settings), with_table, COUNT(with_table)),
              "each table is refused with its words, or accepted");

  /* a table 1001 dex wide needs more cells at the smallest scatter than a target may have */
  static const struct StartupCase with_wide_table[] = {
      {.name = "a scatter too small for the target",
       .changes = {{"ShamBlackHoleMassScatter", "0.001"}},
       .message = "ShamBlackHoleMassScatter = 0.001 cannot be used with this target"},
  };
  TEST_ASSERT(write_table(TABLE_HEADER "0 6 -3\n0 1007 -3\n1 6 -3\n1 1007 -3\n"),
              "a wide table is written");
  const bool refused =
      check_startup(table_settings, COUNT(table_settings), with_wide_table, COUNT(with_wide_table));
  TEST_ASSERT(write_table(table_text) && refused, "it is refused with its words");

  /* an output snapshot outside the table: z = 4 at snapshot 2 */
  static const struct Setting at_snapshot[MAX_CHANGES] = {
      {"ShamBlackHoleMassTargetRedshift", "snapshot"}};
  configure(table_settings, COUNT(table_settings), at_snapshot);
  MimicConfig.ListOutputSnaps[1] = 2;
  TEST_ASSERT(sham_capture_log(), "tmpfile() opens a file for the log");
  int rc = sham_match_black_hole_mass_init();
  TEST_ASSERT(rc == -1 && strstr(sham_captured_log(),
                                 "gives no mass function at output snapshot 2") != NULL,
              "an output snapshot outside the table is refused at startup");

  static const struct StartupCase with_schechter[] = {
      {.name = "the Schechter target"},
      {.name = "a table as well",
       .changes = {{"ShamBlackHoleMassTargetTable", TABLE},
                   {"ShamBlackHoleMassTargetRedshift", "0"}},
       .message = "ShamBlackHoleTargetLogMstar = 8.1999999999999993 are both given"},
      {.name = "a target redshift",
       .changes = {{"ShamBlackHoleMassTargetRedshift", "0.1"}},
       .message = "ShamBlackHoleMassTargetRedshift = 0.1 is read only with "
                  "ShamBlackHoleMassTargetTable"},
      {.name = "no Ms",
       .changes = {{"ShamBlackHoleTargetLogMstar", NULL}},
       .message = "ShamBlackHoleTargetLogMstar is missing"},
      {.name = "no phi1",
       .changes = {{"ShamBlackHoleTargetPhi1", NULL}},
       .message = "ShamBlackHoleTargetPhi1 is missing"},
      {.name = "no alpha1",
       .changes = {{"ShamBlackHoleTargetAlpha1", NULL}},
       .message = "ShamBlackHoleTargetAlpha1 is missing"},
      {.name = "no phi2",
       .changes = {{"ShamBlackHoleTargetPhi2", NULL}},
       .message = "ShamBlackHoleTargetPhi2 is missing"},
      {.name = "no alpha2",
       .changes = {{"ShamBlackHoleTargetAlpha2", NULL}},
       .message = "ShamBlackHoleTargetAlpha2 is missing"},
      {.name = "no h",
       .changes = {{"ShamBlackHoleTargetHubble", NULL}},
       .message = "ShamBlackHoleTargetHubble is missing"},
      {.name = "no lowest mass",
       .changes = {{"ShamBlackHoleTargetLogMassFloor", NULL}},
       .message = "ShamBlackHoleTargetLogMassFloor is missing"},
      {.name = "no highest redshift",
       .changes = {{"ShamBlackHoleTargetRedshiftMax", NULL}},
       .message = "ShamBlackHoleTargetRedshiftMax is missing"},
      {.name = "an output snapshot above the highest redshift",
       .changes = {{"ShamBlackHoleTargetRedshiftMax", "0.5"}},
       .message = "output snapshot 5 has z = 1, above ShamBlackHoleTargetRedshiftMax = 0.5"},
      {.name = "a negative density",
       .changes = {{"ShamBlackHoleTargetPhi1", "-1"}},
       .message = "ShamBlackHoleTargetPhi1 = -1"},
      {.name = "a slope of -2",
       .changes = {{"ShamBlackHoleTargetAlpha2", "-2"}},
       .message = "ShamBlackHoleTargetAlpha2 = -2"},
      {.name = "h of zero",
       .changes = {{"ShamBlackHoleTargetHubble", "0"}},
       .message = "ShamBlackHoleTargetHubble = 0"},
      {.name = "a lowest mass above the highest",
       .changes = {{"ShamBlackHoleTargetLogMassFloor", "14"}},
       .message = "ShamBlackHoleTargetLogMassFloor = 14"},
  };
  TEST_ASSERT(check_startup(schechter_settings, COUNT(schechter_settings), with_schechter,
                            COUNT(with_schechter)),
              "each Schechter target is refused with its words, or accepted");

  configure(schechter_settings, COUNT(schechter_settings), NULL);
  MimicConfig.BoxSize = 0.0;
  TEST_ASSERT(sham_capture_log(), "tmpfile() opens a file for the log");
  rc = sham_match_black_hole_mass_init();
  TEST_ASSERT(rc == -1 && strstr(sham_captured_log(), "a box of 0 Mpc/h") != NULL,
              "a box without a volume");
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_order
 * @brief  Where the module may be listed: after the stellar module, once, in post_snapshot alone
 *
 * The stellar module refuses the wrong order of the two as well, whichever starts first.
 */
int test_order(void) {
  static const struct {
    const char *name;
    const char *matching[MAX_LISTED];
    const char *message;
  } cases[] = {
      {"both in order", {STARS, BLACK_HOLES}, NULL},
      {"the black holes first",
       {BLACK_HOLES, STARS},
       "SHAM pipeline order: matching module " BLACK_HOLES " must come after " STARS
       " in modules.post_snapshot"},
      {"twice",
       {BLACK_HOLES, BLACK_HOLES},
       BLACK_HOLES " must be listed at most once in modules.post_snapshot (found 2"},
  };
  for (size_t i = 0; i < COUNT(cases); i++) {
    configure(table_settings, COUNT(table_settings), NULL);
    list_matching_modules(cases[i].matching);
    TEST_ASSERT(sham_capture_log(), "tmpfile() opens a file for the log");
    const int rc = sham_match_black_hole_mass_init();
    const char *log = sham_captured_log();
    TEST_ASSERT(cases[i].message == NULL ? rc == 0
                                         : rc == -1 && strstr(log, cases[i].message) != NULL,
                cases[i].name);
    sham_match_black_hole_mass_cleanup();
  }

  configure(table_settings, COUNT(table_settings), NULL);
  list_matching_modules(cases[1].matching);
  TEST_ASSERT(sham_capture_log(), "tmpfile() opens a file for the log");
  int rc = sham_match_stellar_mass_init();
  TEST_ASSERT(rc == -1 && strstr(sham_captured_log(), cases[1].message) != NULL,
              "the stellar module refuses the order too");
  sham_match_stellar_mass_cleanup();

  static struct PhaseModuleConfig post_timestep[] = {
      {.module_name = BLACK_HOLES, .processing_mode = PROCESSING_MODE_FULL_HALO}};
  configure(table_settings, COUNT(table_settings), NULL);
  MimicConfig.post_timestep = post_timestep;
  MimicConfig.num_post_timestep = 1;
  TEST_ASSERT(sham_capture_log(), "tmpfile() opens a file for the log");
  rc = sham_match_black_hole_mass_init();
  TEST_ASSERT(rc == -1 && strstr(sham_captured_log(),
                                 BLACK_HOLES " is listed in phase 'post_timestep'") != NULL,
              "another phase");

  configure(table_settings, COUNT(table_settings), NULL);
  MimicConfig.num_pre_timestep = 0;
  TEST_ASSERT(sham_capture_log(), "tmpfile() opens a file for the log");
  rc = sham_match_black_hole_mass_init();
  TEST_ASSERT(rc == -1 && strstr(sham_captured_log(), "sham_halo_history must be listed") != NULL,
              "no history module");
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_setup_line
 * @brief  The startup line, whole, with the correlation as a number
 */
int test_setup_line(void) {
  static const struct {
    struct Setting changes[MAX_CHANGES];
    bool table;
    const char *line;
  } cases[] = {
      {.table = true,
       .changes = {{"ShamBlackHoleMassRhoS", "0.6"}, {"ShamBlackHoleMassScatter", "0.3"}},
       .line = "SHAM setup quantity=black_hole_mass property=vpeak alpha=unavailable "
               "epoch_snapshot=unavailable epoch_redshift=unavailable "
               "scatter=0.29999999999999999 rho_s=0.59999999999999998 target=table "
               "source=made up for this test, phi = const\n"},
      {.changes = {{"ShamBlackHoleMassProperty", "mass_at_epoch"}, {"ShamBlackHoleMassEpoch", "5"}},
       .line = "SHAM setup quantity=black_hole_mass property=mass_at_epoch alpha=unavailable "
               "epoch_snapshot=2 epoch_redshift=4 scatter=0 rho_s=1 target=schechter "
               "source=unavailable\n"},
      {.changes = {{"ShamBlackHoleMassProperty", "valpha"}, {"ShamBlackHoleMassAlpha", "0.5"}},
       .line = "SHAM setup quantity=black_hole_mass property=valpha alpha=0.5 "
               "epoch_snapshot=unavailable epoch_redshift=unavailable scatter=0 rho_s=1 "
               "target=schechter source=unavailable\n"},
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

/** @brief Start the module on the table */
static int start(const struct Setting *changes) {
  configure(table_settings, COUNT(table_settings), changes);
  return sham_match_black_hole_mass_init();
}

/**
 * @test   test_reset
 * @brief  A snapshot that is not matched leaves every row, of any Type, at the defaults, and
 *         changes nothing else; the defaults are those a new galaxy has
 */
int test_reset(void) {
  struct GalaxyData fresh;
  memset(&fresh, 0, sizeof(fresh));
  init_galaxy_defaults(&fresh);
  TEST_ASSERT(fresh.BlackHoleMassStatus == -3 && fresh.BlackHoleMass == 0.0f,
              "the defaults of the two properties");

  TEST_ASSERT_EQUAL(start(NULL), 0, "the module starts");
  fill_rows(6);
  halos[4].Type = 2; /* a row another survival module kept */
  struct GalaxyData expected[6];
  memcpy(expected, galaxies, sizeof(expected));
  for (int i = 0; i < 6; i++) {
    expected[i].BlackHoleMass = 0.0f;
    expected[i].BlackHoleMassStatus = -3;
  }
  TEST_ASSERT(sham_capture_log(), "tmpfile() opens a file for the log");
  const int rc = match(UNMATCHED, 6);
  const char *log = captured_lines();
  TEST_ASSERT_EQUAL(rc, 0, "a snapshot that is not output");
  TEST_ASSERT(memcmp(expected, galaxies, sizeof(expected)) == 0, "only the two are changed");
  TEST_ASSERT(log[0] == '\0', "it logs nothing");
  sham_match_black_hole_mass_cleanup();
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_matched_snapshot
 * @brief  Every status, masses solved by hand, no other property written, and the log lines whole
 *
 * Rows 0 to 17 are in the catalogue and row 18 is below the floor. The property is V_alpha with an
 * exponent of 1, which falls with the row; row 3 has none, so it comes last. The 16 objects of the
 * target reach ranks 0 to 15, and rank 16, row 17, is beyond them.
 *
 * A second snapshot finds its floor, from the rows of test_found_floor() in the stellar module's
 * unit test, and must find the same one: 100 rows at 150 km/s, of which 95 reached 50 particles,
 * and 120 at 120 km/s, of which 60 did. The bin of 150 km/s starts at 10^2.16 = 144.54 km/s.
 */
int test_matched_snapshot(void) {
  static const struct Setting changes[MAX_CHANGES] = {{"ShamBlackHoleMassProperty", "valpha"},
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

  static const struct Setting found_floor[MAX_CHANGES] = {
      {"ShamMinVpeak", NULL}, {"ShamCompletenessFraction", "0.95"}, {"ShamMinParticles", "50"}};
  TEST_ASSERT_EQUAL(start(found_floor), 0, "the module starts without a fixed floor");
  fill_rows(FOUND_FLOOR_ROWS);
  for (int i = 0; i < FOUND_FLOOR_ROWS; i++) {
    galaxies[i].ShamVpeak = (i < 100) ? 150.0f : 120.0f;
    galaxies[i].ShamNpeak = (i < 95 || (i >= 100 && i < 160)) ? 50 : 49;
  }
  TEST_ASSERT(sham_capture_log(), "tmpfile() opens a file for the log");
  const int found_rc = match(LAST, FOUND_FLOOR_ROWS);
  log = captured_lines();
  double edge = 0.0;
  TEST_ASSERT(found_rc == 0 &&
                  sscanf(log, "SHAM floor quantity=black_hole_mass snapshot=7 vpeak=%lf", &edge) ==
                      1,
              "the snapshot with a found floor is matched");
  TEST_ASSERT_DOUBLE_EQUAL(edge, 144.54397707459273, 1.0e-10, "the lower edge of the higher bin");
  TEST_ASSERT(strstr(log, " kind=found bin_total=100 bin_good=95 rows=220 candidates=100 "
                          "density=0.012500000000000001\n") != NULL,
              "the counts of that bin");
  TEST_ASSERT(holds(100, SHAM_STATUS_NOT_IN_CATALOGUE, 0),
              "a row of 50 particles below the found floor");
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
 * on.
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
      const struct Setting changes[MAX_CHANGES] = {{"ShamBlackHoleMassRhoS", cases[i].rho_s},
                                                   {"ShamPersistentScatter", persistent[p]}};
      TEST_ASSERT_EQUAL(start(changes), 0, "the module starts");
      fill_rows(16);
      TEST_ASSERT_EQUAL(match(cases[i].snapshot, 16), 0, "the snapshot is matched");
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

/**
 * @test   test_no_allocation_growth
 * @brief  One start and 64 matched snapshots with coupled ranks: each leaves the memory in use as
 *         init() left it
 *
 * Without and with scatter, in a run that also lists the stellar module, so that the pairs are
 * counted too. Every fourth snapshot is empty; the others hold 1 to MAX_ROWS rows.
 */
int test_no_allocation_growth(void) {
  static const char *const both[MAX_LISTED] = {STARS, BLACK_HOLES};
  static const char *const scatters[] = {"0", "0.2"};
  static const int outputs[] = {FIRST_OUTPUT, MIDDLE_OUTPUT, LAST};
  for (size_t s = 0; s < COUNT(scatters); s++) {
    const struct Setting changes[MAX_CHANGES] = {{"ShamBlackHoleMassRhoS", "0.6"},
                                                 {"ShamBlackHoleMassScatter", scatters[s]}};
    configure(table_settings, COUNT(table_settings), changes);
    list_matching_modules(both);
    TEST_ASSERT_EQUAL(sham_match_black_hole_mass_init(), 0, "the module starts");
    const size_t after_init = memory_category_bytes(MEM_UTILITY);
    TEST_ASSERT(after_init > 0, "the module holds its target");
    for (int n = 0; n < 64; n++) {
      const int count = (n % 4 == 0) ? 0 : 1 + (n * 37) % MAX_ROWS;
      char label[256];
      snprintf(label, sizeof(label), "scatter=%s iteration=%d rows=%d", scatters[s], n, count);
      fill_rows(count);
      TEST_ASSERT_EQUAL(match(outputs[n % 3], count), 0, label);
      int assigned = 0;
      for (int row = 0; row < count; row++) {
        assigned += galaxies[row].BlackHoleMassStatus == SHAM_STATUS_ASSIGNED;
      }
      /* with scatter the deconvolved function holds more objects than the target's 16 */
      TEST_ASSERT(assigned >= ((count < 16) ? count : 16), label);
      TEST_ASSERT(memory_category_bytes(MEM_UTILITY) == after_init, label);
    }
    sham_match_black_hole_mass_cleanup();
  }
  check_memory_leaks();
  return TEST_PASS;
}

/* ============================================================================
 * MAIN
 * ============================================================================ */

/** @brief Create the file of the target table */
static bool create_table(void) {
  test_temp_template(table_path, sizeof(table_path), "mimic_sham_match_XXXXXX");
  const int fd = mkstemp(table_path);
  return fd >= 0 && close(fd) == 0 && write_table(table_text);
}

int main(void) {
  printf("%s", BLUE);
  printf("============================================================\n");
  printf("Test Suite: sham_match_black_hole_mass\n");
  printf("============================================================\n");
  printf("%s", NC);

  init_memory_system(0);
  initialize_error_handling(LOG_LEVEL_WARNING, NULL);
  if (!create_table()) {
    fprintf(stderr, "cannot write the target table %s\n", table_path);
    unlink(table_path);
    return 1;
  }

  TEST_RUN(test_coupling_refusals);
  TEST_RUN(test_population_and_property_refusals);
  TEST_RUN(test_target_refusals);
  TEST_RUN(test_order);
  TEST_RUN(test_setup_line);
  TEST_RUN(test_reset);
  TEST_RUN(test_matched_snapshot);
  TEST_RUN(test_coupled_order);
  TEST_RUN(test_failed_coupling);
  TEST_RUN(test_pairs);
  TEST_RUN(test_no_allocation_growth);

  unlink(table_path);
  TEST_SUMMARY();
  return TEST_RESULT();
}
