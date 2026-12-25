/**
 * @file    sham_test_fixtures.h
 * @brief   Shared fixture boilerplate for SHAM C unit tests
 *
 * SHAM's model-owned fixture header, mirroring
 * models/sage16/modules/_tests/sage_test_fixtures.h: each model package brings
 * its own parameter fixture alongside its tests, so core test scaffolding
 * carries no model knowledge. Include it after the standard test includes
 * (resolved via the -Imodels/sham flag set by tests/unit/run_tests.sh):
 *
 *   #include "modules/_tests/sham_test_fixtures.h"
 *
 * This header carries fixtures only: it must never weaken or absorb test
 * assertions.
 */

#ifndef SHAM_TEST_FIXTURES_H
#define SHAM_TEST_FIXTURES_H

#include <stdbool.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

#include "framework/test_framework.h"

#include "core/module_interface.h"
#include "core/module_registry.h"
#include "include/globals.h"
#include "include/types.h"
#include "util/error.h"
#include "util/memory.h"

/* Test statistics (required for TEST_RUN macro) */
static int passed = 0;
static int failed = 0;

/** Box side the unit tests that set one give MimicConfig, Mpc/h (the micro-Uchuu fixture's) */
#define SHAM_TEST_BOX_SIZE 100.0

/** Simulation Hubble parameter those tests give MimicConfig (the micro-Uchuu fixture's) */
#define SHAM_TEST_HUBBLE 0.6774

/** Number of parameters of the shipped floor and Schechter stellar target */
#define SHAM_NUM_PARAMETERS 9

/* Test fixture: reset configuration state */
static inline void reset_config(void) { memset(&MimicConfig, 0, sizeof(MimicConfig)); }

/* Test fixture: ensure modules are registered (only once) */
static inline void ensure_modules_registered(void) {
  static int modules_registered = 0;
  if (!modules_registered) {
    register_all_modules();
    modules_registered = 1;
  }
}

/** Append one module parameter as a string, exactly as the run-file parser stores it */
static inline void sham_add_parameter(const char *name, const char *value) {
  const int i = MimicConfig.NumModelParams++;
  snprintf(MimicConfig.ModelParams[i].param_name, MAX_STRING_LEN, "%s", name);
  snprintf(MimicConfig.ModelParams[i].value, MAX_STRING_LEN, "%s", value);
}

/**
 * Test fixture: list the package's shortest history pipeline in pre_timestep, for a test that
 * calls a module's init() directly. The array is static, so reset_config() is enough to drop it;
 * a test that goes on to module_system_cleanup() builds its own with test_pre_timestep_add().
 */
static inline void sham_list_history_pipeline(void) {
  static struct PhaseModuleConfig pipeline[] = {
      {.module_name = "sham_halo_history", .processing_mode = PROCESSING_MODE_FULL_HALO},
      {.module_name = "sham_retire_orphans", .processing_mode = PROCESSING_MODE_FULL_HALO},
  };
  MimicConfig.pre_timestep = pipeline;
  MimicConfig.num_pre_timestep = 2;
}

/** Log file and text of sham_capture_log() and sham_captured_log() */
static FILE *sham_log_file = NULL;
static char sham_log_text[1 << 14];

/** Route every log line at INFO and above into a file; false, changing nothing, without one */
static inline bool sham_capture_log(void) {
  sham_log_file = tmpfile();
  if (sham_log_file == NULL) {
    return false;
  }
  initialize_error_handling(LOG_LEVEL_INFO, sham_log_file);
  return true;
}

/**
 * End a successful sham_capture_log(), set logging back to WARNING and return the log, cut at
 * sizeof(sham_log_text) - 1 bytes. The next call overwrites the returned text.
 */
static inline const char *sham_captured_log(void) {
  fflush(sham_log_file);
  rewind(sham_log_file);
  const size_t n = fread(sham_log_text, 1, sizeof(sham_log_text) - 1, sham_log_file);
  sham_log_text[n] = '\0';
  fclose(sham_log_file);
  sham_log_file = NULL;
  initialize_error_handling(LOG_LEVEL_WARNING, NULL);
  return sham_log_text;
}

/** The shipped floor and Schechter stellar target: names */
static const char *const sham_parameter_names[SHAM_NUM_PARAMETERS] = {
    "ShamTargetLogMstar",     "ShamTargetPhi1",        "ShamTargetAlpha1",
    "ShamTargetPhi2",         "ShamTargetAlpha2",      "ShamTargetHubble",
    "ShamTargetLogMassFloor", "ShamTargetRedshiftMax", "ShamMinVpeak",
};

/**
 * The shipped floor and Schechter stellar target: values, in the order of sham_parameter_names.
 * They are the Baldry et al. (2012) GAMA double Schechter fit at h = 0.7 with the fixture's window
 * and completeness floor, as in models/sham/input/sham_micro-uchuu-ascii-horizontal.yaml.
 */
static const char *const sham_default_values[SHAM_NUM_PARAMETERS] = {
    "10.66", "3.96e-3", "-0.35", "0.79e-3", "-1.47", "0.7", "8.0", "0.2", "80",
};

/** Snapshots of sham_test_context() */
#define SHAM_TEST_CONTEXT_SNAPSHOTS 8

/**
 * Test fixture: the context of one snapshot of a small run. The box is 10 Mpc/h at h = 0.5, a
 * volume of 8000 Mpc^3, and the eight snapshots have the redshifts below, which are exact.
 */
static inline struct SnapshotContext sham_test_context(int snapshot) {
  static const double redshifts[SHAM_TEST_CONTEXT_SNAPSHOTS] = {9.0, 7.0, 4.0,  3.0,
                                                                1.5, 1.0, 0.25, 0.0};
  reset_config();
  MimicConfig.BoxSize = 10.0;
  MimicConfig.Hubble_h = 0.5;
  MimicConfig.Snaplistlen = SHAM_TEST_CONTEXT_SNAPSHOTS;
  memcpy(MimicConfig.ZZ, redshifts, sizeof(redshifts));
  const struct SnapshotContext ctx = {snapshot, redshifts[snapshot], 0.0, &MimicConfig};
  return ctx;
}

/** Test fixture: one row of a snapshot, its galaxy as the core creates it but for ShamVpeak */
static inline void sham_test_row(struct Halo *halo, struct GalaxyData *galaxy, int type,
                                 long long id, float vpeak) {
  memset(halo, 0, sizeof(*halo));
  memset(galaxy, 0, sizeof(*galaxy));
  init_galaxy_defaults(galaxy);
  halo->Type = type;
  halo->UniqueGalaxyID = id;
  halo->galaxy = galaxy;
  galaxy->ShamVpeak = vpeak;
}

/* ----------------------------------------------------------------------------
 * The run of a matching module's unit test, on sham_test_context()'s box and snapshots
 * ------------------------------------------------------------------------- */

/** Its output snapshots (z = 1, 0.25 and 0), and one that is not output */
#define FIRST_OUTPUT 5
#define MIDDLE_OUTPUT 6
#define LAST 7
#define UNMATCHED 4

/** Most parameters one case changes */
#define MAX_CHANGES 9

/** One parameter of a run file; a NULL value takes it out */
struct ShamSetting {
  const char *name;
  const char *value;
};

/** In place of the path of the target table, which is not known before the test runs */
#define TABLE "<table>"

/** File of the target table */
static char table_path[256];

/** The lines before the rows of a target table */
#define TABLE_HEADER                                                                               \
  "# source: made up for this test, phi = const\n# h: 0.5\n# mass_h_power: -2\n# phi_h_power: 3\n"

/** @brief Replace the text of the target table */
static inline bool sham_write_table(const char *text) {
  FILE *file = fopen(table_path, "w");
  if (file == NULL) {
    return false;
  }
  const bool written = fputs(text, file) >= 0;
  return fclose(file) == 0 && written;
}

/** @brief Write the target table to a file of its own */
static inline bool sham_create_table(const char *text) {
  test_temp_template(table_path, sizeof(table_path), "mimic_sham_match_XXXXXX");
  const int fd = mkstemp(table_path);
  return fd >= 0 && close(fd) == 0 && sham_write_table(text);
}

static inline void sham_add_setting(const struct ShamSetting *setting) {
  sham_add_parameter(setting->name,
                     (strcmp(setting->value, TABLE) == 0) ? table_path : setting->value);
}

/**
 * @brief Configure a run that lists one matching module, with up to MAX_CHANGES of its settings
 *        changed
 */
static inline void sham_configure_matching(const char *module, const struct ShamSetting *settings,
                                           size_t num_settings, const struct ShamSetting *changes) {
  static struct PhaseModuleConfig matching[1];
  matching[0] = (struct PhaseModuleConfig){.module_name = (char *)module,
                                           .processing_mode = PROCESSING_MODE_SNAPSHOT};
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
      sham_add_setting(&settings[i]);
    }
  }
  for (int c = 0; changes != NULL && c < MAX_CHANGES && changes[c].name != NULL; c++) {
    if (changes[c].value != NULL) {
      sham_add_setting(&changes[c]);
    }
  }
}

/** One run file and the words its refusal must hold, if it is refused */
struct ShamStartupCase {
  const char *name;
  struct ShamSetting changes[MAX_CHANGES];
  const char *message;
  const char *second_message;
};

/** A matching module's init() and cleanup() */
struct ShamMatchingModule {
  const char *name;
  int (*init)(void);
  int (*cleanup)(void);
};

/**
 * @brief Start a module on each case; false, after printing the log, if one was not refused as it
 *        says, or not accepted, or left something allocated
 */
static inline bool sham_check_startup(const struct ShamMatchingModule *module,
                                      const struct ShamSetting *settings, size_t num_settings,
                                      const struct ShamStartupCase *cases, size_t num_cases) {
  const size_t before = memory_category_bytes(MEM_UTILITY);
  const size_t before_io = memory_category_bytes(MEM_IO);
  bool right = true;
  for (size_t i = 0; i < num_cases; i++) {
    sham_configure_matching(module->name, settings, num_settings, cases[i].changes);
    if (!sham_capture_log()) {
      return false;
    }
    const int rc = module->init();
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
    module->cleanup();
  }
  return right && memory_category_bytes(MEM_UTILITY) == before &&
         memory_category_bytes(MEM_IO) == before_io;
}

#endif /* SHAM_TEST_FIXTURES_H */
