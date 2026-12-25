/**
 * @file    test_unit_sham_match_stellar_mass.c
 * @brief   Unit tests for sham_match_stellar_mass and the code it shares (shared/sham_matching.h)
 *
 * The run is sham_test_context()'s: a volume of 8000 Mpc^3 at h = 0.5, and eight snapshots of which
 * 5, 6 and 7 (z = 1, 0.25 and 0) are output. The target of the matched snapshots is a table,
 * constant from 10^10 to 10^12 Msun, whose height rises from 10^-3 at z = 0 to 10^-2 per Mpc^3 and
 * dex at z = 1. At z = 0 it therefore holds 16 objects, and rank K has log10 M = 12 - (K + 1/2)
 * / 8.
 */

#include "framework/test_framework.h"
#include "core/module_registry.h"
#include "framework/test_phase_config.h"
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

extern int sham_match_stellar_mass_init(void);
extern int sham_match_stellar_mass_process_snapshot(const struct SnapshotContext *ctx,
                                                    const struct Halo *halos, int64_t count);
extern int sham_match_stellar_mass_cleanup(void);

#define COUNT(array) (sizeof(array) / sizeof((array)[0]))

/** Output snapshots, and one that is not */
#define FIRST_OUTPUT 5
#define MIDDLE_OUTPUT 6
#define LAST 7
#define UNMATCHED 4

#define HUBBLE 0.5

/** Most rows of any case: two full bins of ShamVpeak for a floor that is found */
#define MAX_ROWS 256

/** Most parameters one case changes */
#define MAX_CHANGES 9

static struct Halo halos[MAX_ROWS];
static struct GalaxyData galaxies[MAX_ROWS];

/** File of the target table; the source line holds spaces and an equals sign */
static char table_path[256];
#define TABLE_HEADER                                                                               \
  "# source: made up for this test, phi = const\n# h: 0.5\n# mass_h_power: -2\n# phi_h_power: 3\n"
static const char table_text[] = TABLE_HEADER "0 10 -3\n0 12 -3\n1 10 -2\n1 12 -2\n";

/** One parameter of a run file; a NULL value takes it out */
struct Setting {
  const char *name;
  const char *value;
};

/** In place of the path of the table, which is not known before the test runs */
#define TABLE "<table>"

/** The Schechter target of the package's run files, its redshift window widened to z = 1 */
static const struct Setting schechter_settings[] = {
    {"ShamSeed", "42"},
    {"ShamPersistentScatter", "0"},
    {"ShamMinVpeak", "80"},
    {"ShamStellarMassProperty", "vpeak"},
    {"ShamStellarMassScatter", "0"},
    {"ShamTargetLogMstar", "10.66"},
    {"ShamTargetPhi1", "3.96e-3"},
    {"ShamTargetAlpha1", "-0.35"},
    {"ShamTargetPhi2", "0.79e-3"},
    {"ShamTargetAlpha2", "-1.47"},
    {"ShamTargetHubble", "0.7"},
    {"ShamTargetLogMassFloor", "8"},
    {"ShamTargetRedshiftMax", "1"},
};

/** The table, read at each snapshot's redshift */
static const struct Setting table_settings[] = {
    {"ShamSeed", "42"},
    {"ShamPersistentScatter", "0"},
    {"ShamMinVpeak", "80"},
    {"ShamStellarMassProperty", "vpeak"},
    {"ShamStellarMassScatter", "0"},
    {"ShamStellarMassTargetTable", TABLE},
    {"ShamStellarMassTargetRedshift", "snapshot"},
};

/* ============================================================================
 * FIXTURES
 * ============================================================================ */

/** @brief Replace the text of the target table */
static bool rewrite_table(const char *text) {
  FILE *file = fopen(table_path, "w");
  if (file == NULL) {
    return false;
  }
  const bool written = fputs(text, file) >= 0;
  return fclose(file) == 0 && written;
}

static void add_setting(const struct Setting *setting) {
  sham_add_parameter(setting->name,
                     (strcmp(setting->value, TABLE) == 0) ? table_path : setting->value);
}

/** @brief Configure the run and the settings, with up to MAX_CHANGES of them changed */
static void configure(const struct Setting *settings, size_t num_settings,
                      const struct Setting *changes) {
  static struct PhaseModuleConfig matching[] = {
      {.module_name = "sham_match_stellar_mass", .processing_mode = PROCESSING_MODE_SNAPSHOT},
  };
  (void)sham_test_context(LAST); /* resets the configuration */
  sham_list_history_pipeline();
  MimicConfig.post_snapshot = matching;
  MimicConfig.num_post_snapshot = 1;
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

/** @brief Start the module with the table target; the configuration stays for process() */
static int start_with_table(const struct Setting *changes) {
  configure(table_settings, COUNT(table_settings), changes);
  return sham_match_stellar_mass_init();
}

/** @brief The captured log from the module's first line on, after the line of the capture itself */
static const char *captured_lines(void) {
  const char *log = sham_captured_log();
  const char *first = strstr(log, "SHAM ");
  return (first != NULL) ? first : "";
}

/** @brief Match the first rows as one snapshot of the configured run */
static int match(int snapshot, int64_t count) {
  const struct SnapshotContext ctx = {snapshot, MimicConfig.ZZ[snapshot], 0.0, &MimicConfig};
  return sham_match_stellar_mass_process_snapshot(&ctx, (count > 0) ? halos : NULL, count);
}

/** @brief Rows with IDs from 1 up and ShamVpeak falling by 1 km/s a row, all marked as assigned */
static void fill_rows(int count, float highest_vpeak) {
  for (int i = 0; i < count; i++) {
    sham_test_row(&halos[i], &galaxies[i], i % 2, i + 1, highest_vpeak - (float)i);
    galaxies[i].StellarMass = 7.0f;
    galaxies[i].StellarMassStatus = SHAM_STATUS_ASSIGNED;
    galaxies[i].ShamGhost = 0;
  }
}

/** @brief Whether a row holds a status and its mass, log10 M [Msun], to a float's precision */
static bool holds(int row, int status, double log_mass) {
  const struct GalaxyData *g = &galaxies[row];
  const double mass = (status == SHAM_STATUS_ASSIGNED) ? pow(10.0, log_mass) * HUBBLE / 1.0e10 : 0;
  const bool right = g->StellarMassStatus == status &&
                     g->ShamGhost == (status == SHAM_STATUS_ASSIGNED ? 0 : 1) &&
                     fabs((double)g->StellarMass - mass) <= 1.0e-6 * mass;
  if (!right) {
    fprintf(stderr, "row %d: status %d, ghost %d, mass %.9g; expected status %d, mass %.9g\n", row,
            g->StellarMassStatus, g->ShamGhost, (double)g->StellarMass, status, mass);
  }
  return right;
}

/** @brief Whether every one of the first rows is as the module's reset leaves it */
static bool all_reset(int count) {
  for (int i = 0; i < count; i++) {
    if (!holds(i, SHAM_STATUS_NOT_MATCHED, 0.0)) {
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
  const char *second_message;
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
    const int rc = sham_match_stellar_mass_init();
    const bool held =
        memory_category_bytes(MEM_UTILITY) != before || memory_category_bytes(MEM_IO) != before_io;
    const char *log = sham_captured_log();
    const bool as_expected =
        (cases[i].message == NULL)
            ? rc == 0 && strstr(log, "SHAM setup") != NULL
            : rc == -1 && !held && strstr(log, "SHAM setup") == NULL &&
                  strstr(log, cases[i].message) != NULL &&
                  (cases[i].second_message == NULL || strstr(log, cases[i].second_message) != NULL);
    if (!as_expected) {
      fprintf(stderr, "%s: init returned %d, log: %s\n", cases[i].name, rc, log);
      right = false;
    }
    sham_match_stellar_mass_cleanup();
  }
  return right && memory_category_bytes(MEM_UTILITY) == before &&
         memory_category_bytes(MEM_IO) == before_io;
}

/**
 * @test   test_population_and_property_refusals
 * @brief  The shared parameters, the rank property and the scatter: every refusal, and the limits
 */
int test_population_and_property_refusals(void) {
  static const struct StartupCase cases[] = {
      {.name = "no seed", .changes = {{"ShamSeed", NULL}}, .message = "'ShamSeed' not found"},
      {.name = "a negative seed", .changes = {{"ShamSeed", "-1"}}, .message = "ShamSeed = -1"},
      {.name = "a seed of zero", .changes = {{"ShamSeed", "0"}}},
      {.name = "the largest seed", .changes = {{"ShamSeed", "2147483647"}}},
      {.name = "a seed too large",
       .changes = {{"ShamSeed", "2147483648"}},
       .message = "'ShamSeed': value 2147483648"},
      {.name = "no switch",
       .changes = {{"ShamPersistentScatter", NULL}},
       .message = "'ShamPersistentScatter' not found"},
      {.name = "a switch of 2",
       .changes = {{"ShamPersistentScatter", "2"}},
       .message = "ShamPersistentScatter = 2 must be 0 or 1"},
      {.name = "a switch of -1",
       .changes = {{"ShamPersistentScatter", "-1"}},
       .message = "ShamPersistentScatter = -1 must be 0 or 1"},

      {.name = "the lowest floor", .changes = {{"ShamMinVpeak", "1"}}},
      {.name = "a floor too low",
       .changes = {{"ShamMinVpeak", "0.999"}},
       .message = "ShamMinVpeak = 0.999"},
      {.name = "a floor of zero",
       .changes = {{"ShamMinVpeak", "0"}},
       .message = "ShamMinVpeak = 0 must be at least 1"},
      {.name = "a negative floor",
       .changes = {{"ShamMinVpeak", "-80"}},
       .message = "ShamMinVpeak = -80 must be at least 1"},
      {.name = "a floor below the upper limit", .changes = {{"ShamMinVpeak", "9999.99"}}},
      {.name = "a floor too high",
       .changes = {{"ShamMinVpeak", "10000"}},
       .message = "ShamMinVpeak = 10000 must be at least 1 and below 10000"},
      {.name = "no floor",
       .changes = {{"ShamMinVpeak", NULL}},
       .message = "the floor needs ShamMinVpeak, or ShamCompletenessFraction with "
                  "ShamMinParticles; none is given"},
      {.name = "a found floor",
       .changes = {{"ShamMinVpeak", NULL},
                   {"ShamCompletenessFraction", "1"},
                   {"ShamMinParticles", "1"}}},
      {.name = "both kinds of floor",
       .changes = {{"ShamCompletenessFraction", "0.9"}, {"ShamMinParticles", "100"}},
       .message = "ShamMinVpeak = 80 fixes the floor, so ShamCompletenessFraction"},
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
       .changes = {{"ShamStellarMassProperty", NULL}},
       .message = "'ShamStellarMassProperty' not found"},
      {.name = "an unknown property",
       .changes = {{"ShamStellarMassProperty", "Vpeak"}},
       .message = "ShamStellarMassProperty = 'Vpeak' is not one of vpeak, mpeak, vmax, mvir, "
                  "valpha, mass_at_epoch, major_merger_mass, formation_redshift"},
      {.name = "mpeak", .changes = {{"ShamStellarMassProperty", "mpeak"}}},
      {.name = "vmax", .changes = {{"ShamStellarMassProperty", "vmax"}}},
      {.name = "mvir", .changes = {{"ShamStellarMassProperty", "mvir"}}},
      {.name = "major_merger_mass", .changes = {{"ShamStellarMassProperty", "major_merger_mass"}}},
      {.name = "formation_redshift",
       .changes = {{"ShamStellarMassProperty", "formation_redshift"}}},
      {.name = "valpha with its exponent",
       .changes = {{"ShamStellarMassProperty", "valpha"}, {"ShamStellarMassAlpha", "-0.5"}}},
      {.name = "valpha without its exponent",
       .changes = {{"ShamStellarMassProperty", "valpha"}},
       .message = "ShamStellarMassProperty = valpha needs ShamStellarMassAlpha"},
      {.name = "an exponent with another property",
       .changes = {{"ShamStellarMassAlpha", "0.5"}},
       .message = "ShamStellarMassAlpha = 0.5 is read only with ShamStellarMassProperty = valpha"},

      {.name = "an epoch",
       .changes = {{"ShamStellarMassProperty", "mass_at_epoch"}, {"ShamStellarMassEpoch", "7"}}},
      {.name = "an epoch at the first output snapshot",
       .changes = {{"ShamStellarMassProperty", "mass_at_epoch"}, {"ShamStellarMassEpoch", "1"}}},
      {.name = "an epoch after the first output snapshot",
       .changes = {{"ShamStellarMassProperty", "mass_at_epoch"}, {"ShamStellarMassEpoch", "0.3"}},
       .message = "ShamStellarMassEpoch = 0.29999999999999999 is snapshot 6 (z = 0.25), after "
                  "output snapshot 5 (z = 1)"},
      {.name = "a negative epoch",
       .changes = {{"ShamStellarMassProperty", "mass_at_epoch"}, {"ShamStellarMassEpoch", "-1"}},
       .message = "ShamStellarMassEpoch = -1"},
      {.name = "mass_at_epoch without an epoch",
       .changes = {{"ShamStellarMassProperty", "mass_at_epoch"}},
       .message = "ShamStellarMassProperty = mass_at_epoch needs ShamStellarMassEpoch"},
      {.name = "an epoch with another property",
       .changes = {{"ShamStellarMassEpoch", "4"}},
       .message =
           "ShamStellarMassEpoch = 4 is read only with ShamStellarMassProperty = mass_at_epoch"},

      {.name = "no scatter",
       .changes = {{"ShamStellarMassScatter", NULL}},
       .message = "'ShamStellarMassScatter' not found"},
      {.name = "the largest scatter", .changes = {{"ShamStellarMassScatter", "1"}}},
      {.name = "a scatter too small",
       .changes = {{"ShamStellarMassScatter", "0.0009"}},
       .message = "ShamStellarMassScatter = 0.00089999999999999998"},
      {.name = "a scatter too large",
       .changes = {{"ShamStellarMassScatter", "1.5"}},
       .message = "ShamStellarMassScatter = 1.5 must be 0, or from 0.001 to 1 dex"},
      {.name = "a negative scatter",
       .changes = {{"ShamStellarMassScatter", "-0.2"}},
       .message = "ShamStellarMassScatter = -0.2"},
  };
  TEST_ASSERT(check_startup(table_settings, COUNT(table_settings), cases, COUNT(cases)),
              "each case is refused with its words, or accepted, and leaves nothing allocated");

  /* a target as narrow as this needs few cells of the smallest width */
  static const struct Setting smallest[] = {
      {"ShamStellarMassScatter", "0.001"}, {"ShamTargetLogMassFloor", "12"}, {NULL, NULL}};
  configure(schechter_settings, COUNT(schechter_settings), smallest);
  TEST_ASSERT_EQUAL(sham_match_stellar_mass_init(), 0, "the smallest scatter is accepted");
  sham_match_stellar_mass_cleanup();
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_malformed_numbers
 * @brief  Each parameter of the floor and of the Schechter target refuses text that is no finite
 *         number, and is named
 */
int test_malformed_numbers(void) {
  static const char *const malformed[] = {"nan",   "inf", "infinity", "-inf",
                                          "1e400", "1,0", "abc",      ""};
  for (size_t p = 0; p < SHAM_NUM_PARAMETERS; p++) {
    char message[128];
    snprintf(message, sizeof(message), "Parameter '%s': ", sham_parameter_names[p]);
    for (size_t m = 0; m < COUNT(malformed); m++) {
      char label[256];
      snprintf(label, sizeof(label), "%s='%s'", sham_parameter_names[p], malformed[m]);
      const struct StartupCase bad = {
          .name = label, .changes = {{sham_parameter_names[p], malformed[m]}}, .message = message};
      TEST_ASSERT(check_startup(schechter_settings, COUNT(schechter_settings), &bad, 1), label);
    }
  }
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_target_refusals
 * @brief  A table or the eight Schechter parameters: every other choice, and every bad value
 */
int test_target_refusals(void) {
  static const struct StartupCase with_table[] = {
      {.name = "the table at the snapshot's redshift"},
      {.name = "the table at a fixed redshift",
       .changes = {{"ShamStellarMassTargetRedshift", "0.5"}}},
      {.name = "a table without a redshift",
       .changes = {{"ShamStellarMassTargetRedshift", NULL}},
       .message = "needs ShamStellarMassTargetRedshift"},
      {.name = "a word for the redshift",
       .changes = {{"ShamStellarMassTargetRedshift", "nearest"}},
       .message = "ShamStellarMassTargetRedshift = 'nearest' is neither 'snapshot' nor a number"},
      {.name = "a number and more",
       .changes = {{"ShamStellarMassTargetRedshift", "0.5x"}},
       .message = "ShamStellarMassTargetRedshift = '0.5x'"},
      {.name = "a redshift that is not a number",
       .changes = {{"ShamStellarMassTargetRedshift", "nan"}},
       .message = "ShamStellarMassTargetRedshift = 'nan'"},
      {.name = "a fixed redshift outside the table",
       .changes = {{"ShamStellarMassTargetRedshift", "1.5"}},
       .message = "ShamStellarMassTargetRedshift = 1.5, but ShamStellarMassTargetTable = ",
       .second_message = "z = 1.5 is outside its redshifts, 0 to 1"},
      {.name = "no such file",
       .changes = {{"ShamStellarMassTargetTable", "/nonexistent/table.txt"}},
       .message = "ShamStellarMassTargetTable = /nonexistent/table.txt cannot be used"},
      {.name = "a table and a Schechter parameter",
       .changes = {{"ShamTargetAlpha2", "-1.47"}},
       .message = "ShamTargetAlpha2 = -1.47 are both given"},
      {.name = "no target",
       .changes = {{"ShamStellarMassTargetTable", NULL}, {"ShamStellarMassTargetRedshift", NULL}},
       .message = "the target needs ShamStellarMassTargetTable, or the 8 parameters "
                  "ShamTargetLogMstar to ShamTargetRedshiftMax; none is given"},
  };
  TEST_ASSERT(check_startup(table_settings, COUNT(table_settings), with_table, COUNT(with_table)),
              "each table is refused with its words, or accepted");

  /* a table 1001 dex wide needs more cells at the smallest scatter than a target may have */
  static const char wide_table[] = TABLE_HEADER "0 10 -3\n0 1011 -3\n1 10 -3\n1 1011 -3\n";
  static const struct StartupCase with_wide_table[] = {
      {.name = "a scatter too small for the target",
       .changes = {{"ShamStellarMassScatter", "0.001"}},
       .message = "ShamStellarMassScatter = 0.001 cannot be used with this target",
       .second_message = "a target 1001 dex wide needs 1.001e+07 cells"},
  };
  TEST_ASSERT(rewrite_table(wide_table), "a wide table is written");
  const bool refused =
      check_startup(table_settings, COUNT(table_settings), with_wide_table, COUNT(with_wide_table));
  TEST_ASSERT(rewrite_table(table_text) && refused,
              "it is refused with its words, and leaves nothing allocated");

  /* an output snapshot outside the table: z = 4 at snapshot 2 */
  configure(table_settings, COUNT(table_settings), NULL);
  MimicConfig.ListOutputSnaps[1] = 2;
  TEST_ASSERT(sham_capture_log(), "tmpfile() opens a file for the log");
  int rc = sham_match_stellar_mass_init();
  const char *log = sham_captured_log();
  TEST_ASSERT(rc == -1 && strstr(log, "gives no mass function at output snapshot 2") != NULL &&
                  strstr(log, "z = 4 is outside its redshifts, 0 to 1") != NULL,
              "an output snapshot outside the table is refused at startup");

  /* an output snapshot whose redshift is not a number, with either target */
  static const char *const no_redshift[] = {"output snapshot 5 has z = nan", "z = nan is outside"};
  for (int with = 0; with < 2; with++) {
    configure(with == 0 ? schechter_settings : table_settings,
              with == 0 ? COUNT(schechter_settings) : COUNT(table_settings), NULL);
    MimicConfig.ZZ[FIRST_OUTPUT] = NAN;
    TEST_ASSERT(sham_capture_log(), "tmpfile() opens a file for the log");
    rc = sham_match_stellar_mass_init();
    log = sham_captured_log();
    TEST_ASSERT(rc == -1 && strstr(log, no_redshift[with]) != NULL, no_redshift[with]);
  }

  static const struct StartupCase with_schechter[] = {
      {.name = "the Schechter target"},
      {.name = "a table as well",
       .changes = {{"ShamStellarMassTargetTable", TABLE},
                   {"ShamStellarMassTargetRedshift", "snapshot"}},
       .message = "ShamTargetLogMstar = 10.66 are both given"},
      {.name = "a target redshift",
       .changes = {{"ShamStellarMassTargetRedshift", "0.1"}},
       .message = "ShamStellarMassTargetRedshift = 0.1 is read only with "
                  "ShamStellarMassTargetTable"},
      {.name = "no Ms",
       .changes = {{"ShamTargetLogMstar", NULL}},
       .message = "ShamTargetLogMstar is missing"},
      {.name = "no phi1",
       .changes = {{"ShamTargetPhi1", NULL}},
       .message = "ShamTargetPhi1 is missing"},
      {.name = "no alpha1",
       .changes = {{"ShamTargetAlpha1", NULL}},
       .message = "ShamTargetAlpha1 is missing"},
      {.name = "no phi2",
       .changes = {{"ShamTargetPhi2", NULL}},
       .message = "ShamTargetPhi2 is missing"},
      {.name = "no alpha2",
       .changes = {{"ShamTargetAlpha2", NULL}},
       .message = "ShamTargetAlpha2 is missing"},
      {.name = "no h",
       .changes = {{"ShamTargetHubble", NULL}},
       .message = "ShamTargetHubble is missing"},
      {.name = "no lowest mass",
       .changes = {{"ShamTargetLogMassFloor", NULL}},
       .message = "ShamTargetLogMassFloor is missing"},
      {.name = "no highest redshift",
       .changes = {{"ShamTargetRedshiftMax", NULL}},
       .message = "ShamTargetRedshiftMax is missing"},
      {.name = "an output snapshot above the highest redshift",
       .changes = {{"ShamTargetRedshiftMax", "0.5"}},
       .message = "output snapshot 5 has z = 1, above ShamTargetRedshiftMax = 0.5"},

      /* what the engine accepts is accepted */
      {.name = "a single Schechter function", .changes = {{"ShamTargetPhi2", "0"}}},
      {.name = "no density",
       .changes = {{"ShamTargetPhi1", "0"}, {"ShamTargetPhi2", "0"}},
       .message = "ShamTargetPhi1 = 0,",
       .second_message = "ShamTargetPhi2 = 0,"},
      {.name = "a negative density",
       .changes = {{"ShamTargetPhi1", "-1"}},
       .message = "ShamTargetPhi1 = -1"},
      {.name = "a negative second density",
       .changes = {{"ShamTargetPhi2", "-1e-4"}},
       .message = "ShamTargetPhi2 = -"},
      {.name = "h above 2", .changes = {{"ShamTargetHubble", "2.5"}}},
      {.name = "a small h", .changes = {{"ShamTargetHubble", "0.01"}}},
      {.name = "a negative h",
       .changes = {{"ShamTargetHubble", "-0.7"}},
       .message = "ShamTargetHubble = -0.69999999999999996"},
      {.name = "h of zero",
       .changes = {{"ShamTargetHubble", "0"}},
       .message = "ShamTargetHubble = 0"},
      {.name = "a slope of -1", .changes = {{"ShamTargetAlpha1", "-1"}}},
      {.name = "a slope too near -1",
       .changes = {{"ShamTargetAlpha1", "-1.0005"}},
       .message = "ShamTargetAlpha1 = -1.0004999999999999"},
      {.name = "a slope of -2",
       .changes = {{"ShamTargetAlpha2", "-2"}},
       .message = "ShamTargetAlpha2 = -2"},
      {.name = "a slope that overflows",
       .changes = {{"ShamTargetAlpha2", "-400.5"}},
       .message = "ShamTargetAlpha2 = -400.5"},
      /* the highest mass is 120 Ms: 10.66 + 2 log10(0.7 / 0.5) + log10 120 = 13.0314 */
      {.name = "a lowest mass just below the highest",
       .changes = {{"ShamTargetLogMassFloor", "13.03"}}},
      {.name = "a lowest mass just above the highest",
       .changes = {{"ShamTargetLogMassFloor", "13.04"}},
       .message = "ShamTargetLogMassFloor = 13.0"},
      {.name = "a lowest mass above the highest",
       .changes = {{"ShamTargetLogMassFloor", "14"}},
       .message = "ShamTargetLogMassFloor = 14"},
  };
  TEST_ASSERT(check_startup(schechter_settings, COUNT(schechter_settings), with_schechter,
                            COUNT(with_schechter)),
              "each Schechter target is refused with its words, or accepted");

  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_box_refusals
 * @brief  A box or an h of the simulation that gives no finite positive volume, with either target
 *
 * The cube of 10^110 is above the largest double.
 */
int test_box_refusals(void) {
  static const struct {
    double box_size;
    double hubble;
    const char *message;
  } cases[] = {
      {0.0, HUBBLE, "a box of 0 Mpc/h at h = 0.5 has no volume"},
      {-100.0, HUBBLE, "a box of -100 Mpc/h at h = 0.5 has no volume"},
      {NAN, HUBBLE, "a box of nan Mpc/h at h = 0.5 has no volume"},
      {INFINITY, HUBBLE, "a box of inf Mpc/h at h = 0.5 has no volume"},
      {1.0e110, HUBBLE, "Mpc/h at h = 0.5 has no volume"},
      {10.0, 0.0, "a box of 10 Mpc/h at h = 0 has no volume"},
      {10.0, -0.6774, "a box of 10 Mpc/h at h = -0.677"},
      {10.0, NAN, "a box of 10 Mpc/h at h = nan has no volume"},
  };
  const size_t before = memory_category_bytes(MEM_UTILITY);
  for (size_t i = 0; i < 2 * COUNT(cases); i++) {
    const size_t c = i / 2;
    if (i % 2 == 0) {
      configure(schechter_settings, COUNT(schechter_settings), NULL);
    } else {
      configure(table_settings, COUNT(table_settings), NULL);
    }
    MimicConfig.BoxSize = cases[c].box_size;
    MimicConfig.Hubble_h = cases[c].hubble;
    TEST_ASSERT(sham_capture_log(), "tmpfile() opens a file for the log");
    const int rc = sham_match_stellar_mass_init();
    const char *log = sham_captured_log();
    if (rc != -1 || strstr(log, cases[c].message) == NULL) {
      fprintf(stderr, "box %g, h %g: init returned %d, log: %s\n", cases[c].box_size,
              cases[c].hubble, rc, log);
    }
    TEST_ASSERT(rc == -1 && strstr(log, cases[c].message) != NULL, "refused with its words");
    TEST_ASSERT(memory_category_bytes(MEM_UTILITY) == before, "with nothing allocated");
  }
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_setup_line
 * @brief  The startup line, whole, for each kind of target and each property with a parameter
 */
int test_setup_line(void) {
  static const struct {
    struct Setting changes[MAX_CHANGES];
    bool table;
    const char *line;
  } cases[] = {
      {.line = "SHAM setup quantity=stellar_mass property=vpeak alpha=unavailable "
               "epoch_snapshot=unavailable epoch_redshift=unavailable scatter=0 rho_s=unavailable "
               "target=schechter source=unavailable\n"},
      {.table = true,
       .changes = {{"ShamStellarMassProperty", "valpha"},
                   {"ShamStellarMassAlpha", "0.7"},
                   {"ShamStellarMassScatter", "0.15"}},
       .line = "SHAM setup quantity=stellar_mass property=valpha alpha=0.69999999999999996 "
               "epoch_snapshot=unavailable epoch_redshift=unavailable scatter=0.14999999999999999 "
               "rho_s=unavailable target=table source=made up for this test, phi = const\n"},
      {.changes = {{"ShamStellarMassProperty", "valpha"}, {"ShamStellarMassAlpha", "-0.0"}},
       .line = "SHAM setup quantity=stellar_mass property=valpha alpha=0 "
               "epoch_snapshot=unavailable epoch_redshift=unavailable scatter=0 rho_s=unavailable "
               "target=schechter source=unavailable\n"},
      /* z = 5.5 is midway between snapshots 1 and 2, of which the earlier is taken; the line gives
       * that snapshot's redshift and not the run file's */
      {.changes = {{"ShamStellarMassProperty", "mass_at_epoch"}, {"ShamStellarMassEpoch", "5.5"}},
       .line = "SHAM setup quantity=stellar_mass property=mass_at_epoch alpha=unavailable "
               "epoch_snapshot=1 epoch_redshift=7 scatter=0 rho_s=unavailable target=schechter "
               "source=unavailable\n"},
  };
  for (size_t i = 0; i < COUNT(cases); i++) {
    if (cases[i].table) {
      configure(table_settings, COUNT(table_settings), cases[i].changes);
    } else {
      configure(schechter_settings, COUNT(schechter_settings), cases[i].changes);
    }
    TEST_ASSERT(sham_capture_log(), "tmpfile() opens a file for the log");
    const int rc = sham_match_stellar_mass_init();
    const char *log = captured_lines();
    TEST_ASSERT_EQUAL(rc, 0, cases[i].line);
    TEST_ASSERT_STRING_EQUAL(log, cases[i].line, cases[i].line);
    sham_match_stellar_mass_cleanup();
  }
  check_memory_leaks();
  return TEST_PASS;
}

/* ============================================================================
 * MATCHING
 * ============================================================================ */

/**
 * @test   test_reset
 * @brief  A snapshot that is not matched leaves every row, of any Type, at the defaults, and
 * changes nothing else; the defaults are those a new galaxy has
 */
int test_reset(void) {
  struct GalaxyData fresh;
  memset(&fresh, 0, sizeof(fresh));
  init_galaxy_defaults(&fresh);
  TEST_ASSERT(fresh.StellarMassStatus == -3 && fresh.StellarMass == 0.0f && fresh.ShamGhost == 1,
              "the defaults of the three properties");

  TEST_ASSERT_EQUAL(start_with_table(NULL), 0, "the module starts");
  fill_rows(6, 300.0f);
  halos[4].Type = 2; /* a row another survival module kept */
  struct GalaxyData expected[6];
  memcpy(expected, galaxies, sizeof(expected));
  for (int i = 0; i < 6; i++) {
    expected[i].StellarMass = 0.0f;
    expected[i].StellarMassStatus = -3;
    expected[i].ShamGhost = 1;
  }
  TEST_ASSERT(sham_capture_log(), "tmpfile() opens a file for the log");
  const int rc = match(UNMATCHED, 6);
  const char *log = captured_lines();
  TEST_ASSERT_EQUAL(rc, 0, "a snapshot that is not output");
  TEST_ASSERT(memcmp(expected, galaxies, sizeof(expected)) == 0, "only the three are changed");
  TEST_ASSERT(log[0] == '\0', "it logs nothing");
  TEST_ASSERT_EQUAL(match(UNMATCHED, 0), 0, "a snapshot without rows");
  sham_match_stellar_mass_cleanup();

  TEST_ASSERT(sham_capture_log(), "tmpfile() opens a file for the log");
  const int after_cleanup = match(LAST, 6);
  sham_captured_log();
  TEST_ASSERT_EQUAL(after_cleanup, -1, "nothing is matched without a successful init()");
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_matched_snapshot
 * @brief  Every status, masses solved by hand, and both log lines whole
 *
 * Rows 0 to 17 are in the catalogue and row 18 is below the floor. The property is V_alpha with an
 * exponent of 1, Vmax at the mass peak, which falls with the row; row 3 has none, so it comes last.
 * The 16 objects of the target reach ranks 0 to 15, and rank 16, row 17, is beyond them.
 */
int test_matched_snapshot(void) {
  static const struct Setting changes[MAX_CHANGES] = {{"ShamStellarMassProperty", "valpha"},
                                                      {"ShamStellarMassAlpha", "1"},
                                                      {"ShamMinVpeak", "183"}};
  TEST_ASSERT_EQUAL(start_with_table(changes), 0, "the module starts");
  fill_rows(19, 200.0f);
  for (int i = 0; i < 19; i++) {
    galaxies[i].ShamVvirAtMpeak = 100.0;
    galaxies[i].ShamVmaxAtMpeak = (i == 3) ? 0.0f : 200.0f - (float)i;
  }
  struct Halo rows_before[19];
  struct GalaxyData expected[19];
  memcpy(rows_before, halos, sizeof(rows_before));
  memcpy(expected, galaxies, sizeof(expected));
  TEST_ASSERT(sham_capture_log(), "tmpfile() opens a file for the log");
  const int rc = match(LAST, 19);
  const char *log = captured_lines();
  TEST_ASSERT_EQUAL(rc, 0, "the snapshot is matched");
  for (int i = 0; i < 17; i++) {
    const int rank = (i < 3) ? i : i - 1;
    TEST_ASSERT(i == 3 ? holds(i, SHAM_STATUS_UNRESOLVED, 0.0)
                       : holds(i, SHAM_STATUS_ASSIGNED, 12.0 - ((double)rank + 0.5) / 8.0),
                "an assigned row, or the unresolved one");
  }
  TEST_ASSERT(holds(17, SHAM_STATUS_BEYOND_TARGET, 0.0), "the row beyond the target");
  TEST_ASSERT(holds(18, SHAM_STATUS_NOT_IN_CATALOGUE, 0.0), "the row below the floor");
  for (int i = 0; i < 19; i++) {
    expected[i].StellarMass = galaxies[i].StellarMass;
    expected[i].StellarMassStatus = galaxies[i].StellarMassStatus;
    expected[i].ShamGhost = galaxies[i].ShamGhost;
  }
  TEST_ASSERT(memcmp(expected, galaxies, sizeof(expected)) == 0 &&
                  memcmp(rows_before, halos, sizeof(rows_before)) == 0,
              "nothing else is written, the peaks of a row without a mass included");

  /* 18 / 8000; 17 rows are resolved, so all 16 / 8000 of the target is assignable, down to 10^10 */
  const char *floor_line =
      "SHAM floor quantity=stellar_mass snapshot=7 vpeak=183 kind=fixed bin_total=unavailable "
      "bin_good=unavailable rows=19 candidates=18 density=0.0022499999999999998\n"
      "SHAM audit quantity=stellar_mass snapshot=7 z=0 candidates=18 resolved=17 assigned=16 "
      "unresolved=1 beyond=1 assignable_density=";
  TEST_ASSERT(strncmp(log, floor_line, strlen(floor_line)) == 0,
              "the floor line and then the counts of the audit line");
  double assignable = 0.0;
  double leakage = 0.0;
  const int read =
      sscanf(log + strlen(floor_line), "%lf reconvolution_dex=unavailable leakage_log_mass=%lf",
             &assignable, &leakage);
  TEST_ASSERT_EQUAL(read, 2, "the two numbers of the audit line");
  TEST_ASSERT_DOUBLE_EQUAL(assignable, 2.0e-3, 1.0e-12, "the target's total is assignable");
  TEST_ASSERT_DOUBLE_EQUAL(leakage, 10.0, 1.0e-8, "down to its lowest mass");
  char whole[1024];
  snprintf(whole, sizeof(whole), "%s%.17g reconvolution_dex=unavailable leakage_log_mass=%.17g\n",
           floor_line, assignable, leakage);
  TEST_ASSERT_STRING_EQUAL(log, whole, "the two lines whole, and no other");

  /* a row that was assigned a mass loses it at a snapshot that is not matched */
  TEST_ASSERT_EQUAL(match(UNMATCHED, 19), 0, "a snapshot that is not output");
  TEST_ASSERT(all_reset(19), "keeps no mass");
  sham_match_stellar_mass_cleanup();
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_table_redshift
 * @brief  The table is read at each snapshot's redshift or at the fixed one, as the run file says
 *
 * Its height is 10^(z - 3), so rank 0 of one row has log10 M = 12 - (1/2) / (8000 x 10^(z - 3)).
 */
int test_table_redshift(void) {
  static const struct {
    const char *target_redshift;
    double redshift[3]; /* that the table is read at, for the three output snapshots */
  } cases[] = {
      {"snapshot", {1.0, 0.25, 0.0}},
      {"0", {0.0, 0.0, 0.0}},
      {"0.5", {0.5, 0.5, 0.5}},
  };
  static const int snapshots[] = {FIRST_OUTPUT, MIDDLE_OUTPUT, LAST};
  static const char *const own_redshift[] = {" z=1 ", " z=0.25 ", " z=0 "};
  for (size_t i = 0; i < COUNT(cases); i++) {
    const struct Setting changes[MAX_CHANGES] = {
        {"ShamStellarMassTargetRedshift", cases[i].target_redshift}};
    TEST_ASSERT_EQUAL(start_with_table(changes), 0, "the module starts");
    for (int s = 0; s < 3; s++) {
      char label[256];
      snprintf(label, sizeof(label), "target_redshift=%s snapshot=%d", cases[i].target_redshift,
               snapshots[s]);
      fill_rows(1, 200.0f);
      TEST_ASSERT(sham_capture_log(), "tmpfile() opens a file for the log");
      const int rc = match(snapshots[s], 1);
      const char *log = captured_lines();
      TEST_ASSERT_EQUAL(rc, 0, label);
      const double height = pow(10.0, cases[i].redshift[s] - 3.0);
      TEST_ASSERT(holds(0, SHAM_STATUS_ASSIGNED, 12.0 - 0.5 / (8000.0 * height)), label);
      TEST_ASSERT(strstr(log, own_redshift[s]) != NULL, label); /* z= is the snapshot's own */
    }
    sham_match_stellar_mass_cleanup();
  }
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_found_floor
 * @brief  The floor of a snapshot from its completeness, its log line, and a snapshot without one
 *
 * 100 rows at 150 km/s, of which 95 reached 50 particles, and 120 at 120 km/s, of which 60 did. The
 * edges of their bins are 10^2.16 = 144.54 and 10^2.06 = 114.8 km/s.
 */
int test_found_floor(void) {
  static const struct Setting changes[MAX_CHANGES] = {
      {"ShamMinVpeak", NULL}, {"ShamCompletenessFraction", "0.95"}, {"ShamMinParticles", "50"}};
  TEST_ASSERT_EQUAL(start_with_table(changes), 0, "the module starts");
  fill_rows(220, 1000.0f);
  for (int i = 0; i < 220; i++) {
    galaxies[i].ShamVpeak = (i < 100) ? 150.0f : 120.0f;
    galaxies[i].ShamNpeak = (i < 95 || (i >= 100 && i < 160)) ? 50 : 49;
  }
  TEST_ASSERT(sham_capture_log(), "tmpfile() opens a file for the log");
  int rc = match(LAST, 220);
  const char *log = captured_lines();
  double floor = 0.0;
  TEST_ASSERT(rc == 0 &&
                  sscanf(log, "SHAM floor quantity=stellar_mass snapshot=7 vpeak=%lf", &floor) == 1,
              "the snapshot is matched");
  TEST_ASSERT_DOUBLE_EQUAL(floor, 144.54397707459273, 1.0e-10, "the lower edge of the higher bin");
  TEST_ASSERT(strstr(log, " kind=found bin_total=100 bin_good=95 rows=220 candidates=100 "
                          "density=0.012500000000000001\n") != NULL,
              "the counts of that bin");

  /* one row fewer is complete, so the highest full bin fails and the run must stop */
  galaxies[0].ShamNpeak = 49;
  TEST_ASSERT(sham_capture_log(), "tmpfile() opens a file for the log");
  rc = match(LAST, 220);
  log = captured_lines();
  TEST_ASSERT(rc == -1 && strstr(log, "no bin of ShamVpeak to set the floor") != NULL,
              "a snapshot without a floor fails");
  TEST_ASSERT(strstr(log, "SHAM floor") == NULL && strstr(log, "SHAM audit") == NULL,
              "and has no log line of a matched snapshot");
  TEST_ASSERT(all_reset(220), "every row keeps the defaults");

  /* no rows need no floor */
  TEST_ASSERT(sham_capture_log(), "tmpfile() opens a file for the log");
  rc = match(LAST, 0);
  log = captured_lines();
  TEST_ASSERT_EQUAL(rc, 0, "a snapshot without rows is matched");
  TEST_ASSERT_STRING_EQUAL(
      log,
      "SHAM floor quantity=stellar_mass snapshot=7 vpeak=unavailable kind=unavailable "
      "bin_total=unavailable bin_good=unavailable rows=0 candidates=0 density=0\n"
      "SHAM audit quantity=stellar_mass snapshot=7 z=0 candidates=0 resolved=0 assigned=0 "
      "unresolved=0 beyond=0 assignable_density=0 reconvolution_dex=unavailable "
      "leakage_log_mass=unavailable\n",
      "its log lines");
  sham_match_stellar_mass_cleanup();
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_no_candidates
 * @brief  With a fixed floor, no rows and rows that are all below it: both log lines, and no mass
 */
int test_no_candidates(void) {
  TEST_ASSERT_EQUAL(start_with_table(NULL), 0, "the module starts");
  const size_t after_init = memory_category_bytes(MEM_UTILITY);
  for (int count = 0; count <= 5; count += 5) {
    fill_rows(count, 79.9f);
    char lines[512];
    snprintf(lines, sizeof(lines),
             "SHAM floor quantity=stellar_mass snapshot=7 vpeak=80 kind=fixed "
             "bin_total=unavailable bin_good=unavailable rows=%d candidates=0 density=0\n"
             "SHAM audit quantity=stellar_mass snapshot=7 z=0 candidates=0 resolved=0 assigned=0 "
             "unresolved=0 beyond=0 assignable_density=0 reconvolution_dex=unavailable "
             "leakage_log_mass=unavailable\n",
             count);
    TEST_ASSERT(sham_capture_log(), "tmpfile() opens a file for the log");
    const int rc = match(LAST, count);
    const char *log = captured_lines();
    TEST_ASSERT_EQUAL(rc, 0, "a snapshot without candidates is matched");
    TEST_ASSERT_STRING_EQUAL(log, lines, "its log lines");
    for (int i = 0; i < count; i++) {
      TEST_ASSERT(holds(i, SHAM_STATUS_NOT_IN_CATALOGUE, 0.0), "no row has a mass");
    }
    TEST_ASSERT(memory_category_bytes(MEM_UTILITY) == after_init, "nothing is kept");
  }
  sham_match_stellar_mass_cleanup();
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_no_allocation_growth
 * @brief  One start and 64 matched snapshots, without and with scatter: each leaves the memory in
 *         use as init() left it
 *
 * Every fourth snapshot is empty; the others hold 1 to MAX_ROWS rows. What a snapshot kept would
 * be released with the run, so that only a count after every snapshot shows it.
 */
int test_no_allocation_growth(void) {
  static const char *const scatters[] = {"0", "0.2"};
  static const int outputs[] = {FIRST_OUTPUT, MIDDLE_OUTPUT, LAST};
  for (size_t s = 0; s < COUNT(scatters); s++) {
    const struct Setting changes[MAX_CHANGES] = {{"ShamStellarMassScatter", scatters[s]}};
    TEST_ASSERT_EQUAL(start_with_table(changes), 0, "the module starts");
    const size_t after_init = memory_category_bytes(MEM_UTILITY);
    TEST_ASSERT(after_init > 0, "the module holds its targets");
    for (int n = 0; n < 64; n++) {
      const int count = (n % 4 == 0) ? 0 : 1 + (n * 97) % MAX_ROWS;
      fill_rows(count, 400.0f);
      TEST_ASSERT_EQUAL(match(outputs[n % 3], count), 0, "the snapshot is matched");
      TEST_ASSERT(count == 0 || galaxies[0].StellarMassStatus == SHAM_STATUS_ASSIGNED,
                  "its first rank has a mass");
      TEST_ASSERT(memory_category_bytes(MEM_UTILITY) == after_init, "and nothing is kept");
    }
    sham_match_stellar_mass_cleanup();
  }
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_failure_leaves_rows_whole
 * @brief  A failure in any operation leaves every row at the defaults and nothing allocated
 *
 * The rows start as assigned. The last case fails in the assignment, at the last row, which has
 * rank 0 because ShamMpeak rises with the row. Its table is the constant 10^-3 up to 10^48.94 Msun,
 * so rank K has log10 M = 48.94 - (K + 1/2) / 8. At this h a float holds at most 10^48.833 Msun:
 * ranks 7 to 1 are given a mass and rank 0 cannot be.
 */
int test_failure_leaves_rows_whole(void) {
  enum Fault { NO_GALAXY, BAD_VPEAK, REPEATED_ID, BAD_PROPERTY, MASS_TOO_LARGE };
  static const struct {
    const char *name;
    enum Fault fault;
    const char *message;
  } cases[] = {
      {"a row without a galaxy", NO_GALAXY, "1 of 8 rows have no galaxy"},
      {"a peak velocity that is not a number", BAD_VPEAK, "SHAM select: row 5"},
      {"a repeated ID", REPEATED_ID, "UniqueGalaxyID 1"},
      {"a property that is not a number", BAD_PROPERTY, "SHAM rank:"},
      {"a mass that a float cannot hold", MASS_TOO_LARGE,
       "SHAM assign: row 7 (UniqueGalaxyID 8), of rank 0, cannot be given a stellar mass"},
  };
  static const char tall_table[] = TABLE_HEADER "0 10 -3\n0 48.94 -3\n1 10 -3\n1 48.94 -3\n";
  for (size_t i = 0; i < COUNT(cases); i++) {
    const struct Setting changes[MAX_CHANGES] = {{"ShamStellarMassProperty", "mpeak"}};
    if (cases[i].fault == MASS_TOO_LARGE) {
      TEST_ASSERT(rewrite_table(tall_table), "another table is written");
    }
    TEST_ASSERT_EQUAL(start_with_table(changes), 0, "the module starts");
    const size_t before = memory_category_bytes(MEM_UTILITY);
    fill_rows(8, 200.0f);
    for (int row = 0; row < 8; row++) {
      galaxies[row].ShamMpeak = 10.0f + (float)row;
    }
    switch (cases[i].fault) {
    case NO_GALAXY:
      halos[5].galaxy = NULL;
      galaxies[5].StellarMass = 0.0f; /* the row the module cannot reach */
      galaxies[5].StellarMassStatus = -3;
      galaxies[5].ShamGhost = 1;
      break;
    case BAD_VPEAK:
      galaxies[5].ShamVpeak = NAN;
      break;
    case REPEATED_ID:
      halos[5].UniqueGalaxyID = 1;
      break;
    case BAD_PROPERTY:
      galaxies[5].ShamMpeak = NAN;
      break;
    case MASS_TOO_LARGE:
      break;
    }
    TEST_ASSERT(sham_capture_log(), "tmpfile() opens a file for the log");
    const int rc = match(LAST, 8);
    const char *log = sham_captured_log();
    if (rc != -1 || strstr(log, cases[i].message) == NULL) {
      fprintf(stderr, "%s: returned %d, log: %s\n", cases[i].name, rc, log);
    }
    TEST_ASSERT(rc == -1 && strstr(log, cases[i].message) != NULL, cases[i].name);
    TEST_ASSERT(all_reset(8), cases[i].name);
    TEST_ASSERT(memory_category_bytes(MEM_UTILITY) == before, cases[i].name);
    sham_match_stellar_mass_cleanup();
  }

  TEST_ASSERT_EQUAL(start_with_table(NULL), 0, "the module starts");
  TEST_ASSERT(sham_capture_log(), "tmpfile() opens a file for the log");
  const struct SnapshotContext ctx = {UNMATCHED, 1.5, 0.0, &MimicConfig};
  const int no_rows = sham_match_stellar_mass_process_snapshot(&ctx, NULL, 3);
  const int negative = sham_match_stellar_mass_process_snapshot(&ctx, halos, -1);
  const int no_context = sham_match_stellar_mass_process_snapshot(NULL, halos, 3);
  sham_captured_log();
  TEST_ASSERT(no_rows == -1 && negative == -1 && no_context == -1,
              "rows without an array, a negative number of them, and no context");
  sham_match_stellar_mass_cleanup();
  check_memory_leaks();
  return TEST_PASS;
}

/* ============================================================================
 * REGISTERED DISPATCH
 * ============================================================================ */

/**
 * @test   test_registered_dispatch
 * @brief  The generated registration runs the module in post_snapshot, with the shipped target
 *
 * Two rows in micro-Uchuu's volume, (100 / 0.6774)^3 Mpc^3. The masses of ranks 0 and 1 were
 * calculated as those of test_shipped_target in test_unit_sham_mass_function.c.
 */
int test_registered_dispatch(void) {
  static const double log_mass[] = {11.6546209191, 11.6018621946};
  const struct SnapshotContext ctx = sham_test_context(LAST);
  MimicConfig.BoxSize = SHAM_TEST_BOX_SIZE;
  MimicConfig.Hubble_h = SHAM_TEST_HUBBLE;
  MimicConfig.SeedAllSubhalos = 1;
  MimicConfig.NOUT = 1;
  MimicConfig.ListOutputSnaps[0] = LAST;
  sham_add_parameter("ShamHistoryMinParticles", "20");
  sham_add_parameter("ShamMajorMergerRatio", "0.25");
  for (size_t i = 0; i < COUNT(schechter_settings); i++) {
    add_setting(&schechter_settings[i]);
  }
  ensure_modules_registered();
  test_pre_timestep_add("sham_halo_history", PROCESSING_MODE_FULL_HALO);
  test_pre_timestep_add("sham_retire_orphans", PROCESSING_MODE_FULL_HALO);
  test_post_snapshot_add("sham_match_stellar_mass", PROCESSING_MODE_SNAPSHOT);
  TEST_ASSERT_EQUAL(module_system_init(), 0, "module_system_init succeeds");

  sham_test_row(&halos[0], &galaxies[0], 0, 100, 250.0f);
  sham_test_row(&halos[1], &galaxies[1], 1, 101, 120.0f);
  execute_post_snapshot(&ctx, halos, 2); /* fatal on a non-zero return */
  for (int i = 0; i < 2; i++) {
    const double mass = (double)galaxies[i].StellarMass * 1.0e10 / SHAM_TEST_HUBBLE;
    TEST_ASSERT(galaxies[i].StellarMassStatus == SHAM_STATUS_ASSIGNED && galaxies[i].ShamGhost == 0,
                "the dispatched snapshot assigns both rows");
    TEST_ASSERT_DOUBLE_EQUAL(log10(mass), log_mass[i], 1.0e-7, "the mass of its rank");
  }
  execute_post_snapshot(&ctx, NULL, 0);
  TEST_ASSERT_EQUAL(module_system_cleanup(), 0, "module_system_cleanup succeeds");
  check_memory_leaks();
  return TEST_PASS;
}

/* ============================================================================
 * MAIN
 * ============================================================================ */

/** @brief Write the target table to a file of its own */
static bool write_table(void) {
  test_temp_template(table_path, sizeof(table_path), "mimic_sham_match_XXXXXX");
  const int fd = mkstemp(table_path);
  return fd >= 0 && close(fd) == 0 && rewrite_table(table_text);
}

int main(void) {
  printf("%s", BLUE);
  printf("============================================================\n");
  printf("Test Suite: sham_match_stellar_mass\n");
  printf("============================================================\n");
  printf("%s", NC);

  init_memory_system(0);
  initialize_error_handling(LOG_LEVEL_WARNING, NULL);
  if (!write_table()) {
    fprintf(stderr, "cannot write the target table %s\n", table_path);
    unlink(table_path);
    return 1;
  }

  TEST_RUN(test_population_and_property_refusals);
  TEST_RUN(test_malformed_numbers);
  TEST_RUN(test_target_refusals);
  TEST_RUN(test_box_refusals);
  TEST_RUN(test_setup_line);
  TEST_RUN(test_reset);
  TEST_RUN(test_matched_snapshot);
  TEST_RUN(test_table_redshift);
  TEST_RUN(test_found_floor);
  TEST_RUN(test_no_candidates);
  TEST_RUN(test_no_allocation_growth);
  TEST_RUN(test_registered_dispatch);
  TEST_RUN(test_failure_leaves_rows_whole); /* last: it writes another table */

  unlink(table_path);
  TEST_SUMMARY();
  return TEST_RESULT();
}
