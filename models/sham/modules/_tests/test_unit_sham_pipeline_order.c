/**
 * @file    test_unit_sham_pipeline_order.c
 * @brief   Unit tests for the order rule of the sham pipeline (shared/sham_pipeline.h)
 *
 * - every violation of the rule, and the pipelines it accepts, as rows of one table. Each row runs
 *   the shared check, and the init() of every module it lists that must call that check
 * - two survival modules in one run, with a list that has a second entry, since the package has one
 * - the place and the order of the matching modules, with a list that has a second entry too
 * - the same rule through the core's startup, for a run that matches stellar masses, and what the
 *   core refuses there before any module's init()
 */

#include "framework/test_framework.h"
#include "core/module_interface.h"
#include "core/module_registry.h"
#include "framework/test_phase_config.h"
#include "include/globals.h"
#include "include/types.h"
#include "util/error.h"
#include "util/memory.h"

#include <stdbool.h>
#include <stdio.h>
#include <string.h>

/* Shared SHAM test fixture boilerplate (counters, config reset, parameter and log helpers) */
#include "modules/_tests/sham_test_fixtures.h"

#include "shared/sham_pipeline.h"

extern int sham_halo_history_init(void);
extern int sham_halo_history_cleanup(void);
extern int sham_retire_orphans_init(void);
extern int sham_retire_orphans_cleanup(void);
extern int sham_match_stellar_mass_init(void);
extern int sham_match_stellar_mass_cleanup(void);

#define HISTORY "sham_halo_history"
#define RETIRE "sham_retire_orphans"
#define OTHER "another_module"
#define SECOND_SURVIVAL "sham_second_survival"
#define MATCH "sham_match_stellar_mass"
#define SECOND_MATCH "sham_second_match"

#define COUNT(array) (sizeof(array) / sizeof((array)[0]))

/** Entries one phase of a table row can hold; the first NULL ends the list */
#define MAX_ENTRIES 4

/** One pipeline and the outcome the rule gives it */
struct PipelineCase {
  const char *name;
  const char *pre_timestep[MAX_ENTRIES];
  const char *substep_phase[MAX_ENTRIES]; /* the phase named "physics" */
  const char *post_timestep[MAX_ENTRIES];
  const char *post_snapshot[MAX_ENTRIES];
  const char *refusal; /* wording the message must hold; NULL when the rule must accept */
};

/* ============================================================================
 * FIXTURES
 * ============================================================================ */

static struct PhaseModuleConfig phases[4][MAX_ENTRIES];
static struct ModulePhaseConfig physics_phase = {.name = "physics"};

/** @brief Fill one static phase array and return its length */
static int fill_phase(struct PhaseModuleConfig *phase, const char *const *names,
                      enum ProcessingMode mode) {
  int n = 0;
  for (; n < MAX_ENTRIES && names[n] != NULL; n++) {
    phase[n] = (struct PhaseModuleConfig){.module_name = (char *)names[n], .processing_mode = mode};
  }
  return n;
}

/** @brief Whether any phase of the row lists the module */
static bool lists(const struct PipelineCase *row, const char *module) {
  const char *const *const row_phases[] = {row->pre_timestep, row->substep_phase,
                                           row->post_timestep, row->post_snapshot};
  for (size_t p = 0; p < COUNT(row_phases); p++) {
    for (int n = 0; n < MAX_ENTRIES && row_phases[p][n] != NULL; n++) {
      if (strcmp(row_phases[p][n], module) == 0) {
        return true;
      }
    }
  }
  return false;
}

/** @brief A configuration valid for each module, with every phase empty */
static void configure_parameters(void) {
  reset_config();
  MimicConfig.SeedAllSubhalos = 1;
  MimicConfig.Snaplistlen = MIMIC_SNAPSHOT_ARRAY_LENGTH;
  sham_add_parameter("ShamHistoryMinParticles", "20");
  sham_add_parameter("ShamMajorMergerRatio", "0.25");

  MimicConfig.BoxSize = SHAM_TEST_BOX_SIZE;
  MimicConfig.Hubble_h = SHAM_TEST_HUBBLE;
  sham_add_parameter("ShamSeed", "42");
  sham_add_parameter("ShamPersistentScatter", "0");
  sham_add_parameter("ShamStellarMassProperty", "vpeak");
  sham_add_parameter("ShamStellarMassScatter", "0");
  for (int k = 0; k < SHAM_NUM_PARAMETERS; k++) {
    sham_add_parameter(sham_parameter_names[k], sham_default_values[k]);
  }
}

/** @brief A configuration valid for each module, with the row's pipeline */
static void configure(const struct PipelineCase *row) {
  configure_parameters();

  MimicConfig.pre_timestep = phases[0];
  MimicConfig.num_pre_timestep =
      fill_phase(phases[0], row->pre_timestep, PROCESSING_MODE_FULL_HALO);
  physics_phase.modules = phases[1];
  physics_phase.num_modules = fill_phase(phases[1], row->substep_phase, PROCESSING_MODE_FULL_HALO);
  MimicConfig.substep_phases = &physics_phase;
  MimicConfig.num_substep_phases = 1;
  MimicConfig.post_timestep = phases[2];
  MimicConfig.num_post_timestep =
      fill_phase(phases[2], row->post_timestep, PROCESSING_MODE_FULL_HALO);
  MimicConfig.post_snapshot = phases[3];
  MimicConfig.num_post_snapshot =
      fill_phase(phases[3], row->post_snapshot, PROCESSING_MODE_SNAPSHOT);
}

/** @brief Whether a call that returned rc and logged log did what the row expects */
static bool as_expected(const struct PipelineCase *row, const char *caller, int rc,
                        const char *log) {
  const bool right = (row->refusal == NULL)
                         ? rc == 0
                         : rc != 0 && strstr(log, "SHAM pipeline order: ") != NULL &&
                               strstr(log, row->refusal) != NULL;
  if (!right) {
    fprintf(stderr, "%s: %s returned %d, log: %s\n", row->name, caller, rc, log);
  }
  return right;
}

/* ============================================================================
 * TESTS
 * ============================================================================ */

/**
 * @test   test_every_violation_is_refused
 * @brief  Each pipeline of the table is accepted or refused, by the check and by the init() of each
 *         history or survival module it lists
 */
int test_every_violation_is_refused(void) {
  static const struct PipelineCase cases[] = {
      {.name = "the two modules alone", .pre_timestep = {HISTORY, RETIRE}},
      {.name = "other modules before, between and after",
       .pre_timestep = {OTHER, HISTORY, OTHER, RETIRE},
       .substep_phase = {OTHER},
       .post_timestep = {OTHER},
       .post_snapshot = {OTHER}},

      {.name = "history without a survival module",
       .pre_timestep = {HISTORY},
       .refusal = HISTORY " needs exactly one survival module after it"},
      {.name = "a survival module without history",
       .pre_timestep = {RETIRE},
       .refusal = HISTORY " must be listed exactly once in modules.pre_timestep (found 0"},
      {.name = "history twice",
       .pre_timestep = {HISTORY, HISTORY, RETIRE},
       .refusal = HISTORY " must be listed exactly once in modules.pre_timestep (found 2"},
      {.name = "history again after the survival module",
       .pre_timestep = {HISTORY, RETIRE, HISTORY},
       .refusal = HISTORY " must be listed exactly once in modules.pre_timestep (found 2"},
      {.name = "one survival module twice",
       .pre_timestep = {HISTORY, RETIRE, RETIRE},
       .refusal = RETIRE " must be listed exactly once in modules.pre_timestep (found 2"},
      {.name = "the survival module first",
       .pre_timestep = {RETIRE, HISTORY},
       .refusal = RETIRE " must come after " HISTORY},

      {.name = "history in a substep phase only",
       .pre_timestep = {RETIRE},
       .substep_phase = {HISTORY},
       .refusal = HISTORY " is listed in phase 'physics'"},
      {.name = "history in a substep phase too",
       .pre_timestep = {HISTORY, RETIRE},
       .substep_phase = {HISTORY},
       .refusal = HISTORY " is listed in phase 'physics'"},
      {.name = "history in post_timestep too",
       .pre_timestep = {HISTORY, RETIRE},
       .post_timestep = {HISTORY},
       .refusal = HISTORY " is listed in phase 'post_timestep'"},
      {.name = "history in post_snapshot too",
       .pre_timestep = {HISTORY, RETIRE},
       .post_snapshot = {HISTORY},
       .refusal = HISTORY " is listed in phase 'post_snapshot'"},
      {.name = "the survival module in a substep phase too",
       .pre_timestep = {HISTORY, RETIRE},
       .substep_phase = {OTHER, RETIRE},
       .refusal = RETIRE " is listed in phase 'physics'"},
      {.name = "the survival module in post_timestep only",
       .pre_timestep = {HISTORY},
       .post_timestep = {RETIRE},
       .refusal = RETIRE " is listed in phase 'post_timestep'"},
      {.name = "the survival module in post_snapshot too",
       .pre_timestep = {HISTORY, RETIRE},
       .post_snapshot = {RETIRE},
       .refusal = RETIRE " is listed in phase 'post_snapshot'"},
  };
  static const struct {
    const char *module;
    int (*init)(void);
    int (*cleanup)(void);
  } callers[] = {
      {HISTORY, sham_halo_history_init, sham_halo_history_cleanup},
      {RETIRE, sham_retire_orphans_init, sham_retire_orphans_cleanup},
  };

  for (size_t k = 0; k < COUNT(cases); k++) {
    configure(&cases[k]);
    TEST_ASSERT(sham_capture_log(), "tmpfile() opens a file for the log");
    const int rc = sham_check_pipeline_order(sham_survival_modules);
    TEST_ASSERT(as_expected(&cases[k], "the check", rc, sham_captured_log()), cases[k].name);

    for (size_t c = 0; c < COUNT(callers); c++) {
      if (!lists(&cases[k], callers[c].module)) {
        continue;
      }
      TEST_ASSERT(sham_capture_log(), "tmpfile() opens a file for the log");
      const int init_rc = callers[c].init();
      TEST_ASSERT(as_expected(&cases[k], callers[c].module, init_rc, sham_captured_log()),
                  cases[k].name);
      callers[c].cleanup();
    }
  }
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_two_survival_modules_are_refused
 * @brief  A list with a second survival module accepts either and refuses both together
 */
int test_two_survival_modules_are_refused(void) {
  static const char *const survival_modules[] = {RETIRE, SECOND_SURVIVAL, NULL};
  static const struct PipelineCase cases[] = {
      {.name = "the first survival module", .pre_timestep = {HISTORY, RETIRE}},
      {.name = "the second survival module", .pre_timestep = {HISTORY, SECOND_SURVIVAL}},
      {.name = "both",
       .pre_timestep = {HISTORY, RETIRE, SECOND_SURVIVAL},
       .refusal = RETIRE " and " SECOND_SURVIVAL " are both survival modules"},
      {.name = "the second in post_timestep",
       .pre_timestep = {HISTORY, RETIRE},
       .post_timestep = {SECOND_SURVIVAL},
       .refusal = SECOND_SURVIVAL " is listed in phase 'post_timestep'"},
      {.name = "the second before history",
       .pre_timestep = {SECOND_SURVIVAL, HISTORY},
       .refusal = SECOND_SURVIVAL " must come after " HISTORY},
  };
  for (size_t k = 0; k < COUNT(cases); k++) {
    configure(&cases[k]);
    TEST_ASSERT(sham_capture_log(), "tmpfile() opens a file for the log");
    const int rc = sham_check_pipeline_order(survival_modules);
    TEST_ASSERT(as_expected(&cases[k], "the check", rc, sham_captured_log()), cases[k].name);
  }
  return TEST_PASS;
}

/**
 * @test   test_matching_modules
 * @brief  Where a matching module may be listed, what it needs, and the order of two
 *
 * Each row runs the check with a list of two matching modules. A row that lists
 * sham_match_stellar_mass without the second one also runs its init().
 */
int test_matching_modules(void) {
  static const char *const matching_modules[] = {MATCH, SECOND_MATCH, NULL};
  static const struct PipelineCase cases[] = {
      {.name = "one", .pre_timestep = {HISTORY, RETIRE}, .post_snapshot = {MATCH}},
      {.name = "the other", .pre_timestep = {HISTORY, RETIRE}, .post_snapshot = {SECOND_MATCH}},
      {.name = "neither", .pre_timestep = {HISTORY, RETIRE}},
      {.name = "both in order, with other modules",
       .pre_timestep = {HISTORY, RETIRE},
       .post_snapshot = {OTHER, MATCH, OTHER, SECOND_MATCH}},

      {.name = "a matching module alone",
       .post_snapshot = {MATCH},
       .refusal = HISTORY " must be listed exactly once in modules.pre_timestep (found 0"},
      {.name = "without a survival module",
       .pre_timestep = {HISTORY},
       .post_snapshot = {MATCH},
       .refusal = HISTORY " needs exactly one survival module after it"},
      {.name = "without history",
       .pre_timestep = {RETIRE},
       .post_snapshot = {MATCH},
       .refusal = HISTORY " must be listed exactly once in modules.pre_timestep (found 0"},
      {.name = "twice",
       .pre_timestep = {HISTORY, RETIRE},
       .post_snapshot = {MATCH, MATCH},
       .refusal = MATCH " must be listed at most once in modules.post_snapshot (found 2"},
      {.name = "in pre_timestep",
       .pre_timestep = {HISTORY, RETIRE, MATCH},
       .refusal =
           MATCH " is listed in phase 'pre_timestep'; it runs only in modules.post_snapshot"},
      {.name = "in a substep phase too",
       .pre_timestep = {HISTORY, RETIRE},
       .substep_phase = {MATCH},
       .post_snapshot = {MATCH},
       .refusal = MATCH " is listed in phase 'physics'"},
      {.name = "in post_timestep",
       .pre_timestep = {HISTORY, RETIRE},
       .post_timestep = {MATCH},
       .refusal = MATCH " is listed in phase 'post_timestep'"},
      {.name = "both in the wrong order",
       .pre_timestep = {HISTORY, RETIRE},
       .post_snapshot = {SECOND_MATCH, MATCH},
       .refusal = SECOND_MATCH " must come after " MATCH},
  };
  for (size_t k = 0; k < COUNT(cases); k++) {
    configure(&cases[k]);
    TEST_ASSERT(sham_capture_log(), "tmpfile() opens a file for the log");
    const int rc = sham_check_matching_order(matching_modules);
    TEST_ASSERT(as_expected(&cases[k], "the check", rc, sham_captured_log()), cases[k].name);

    if (!lists(&cases[k], MATCH) || lists(&cases[k], SECOND_MATCH)) {
      continue;
    }
    TEST_ASSERT(sham_capture_log(), "tmpfile() opens a file for the log");
    const int init_rc = sham_match_stellar_mass_init();
    TEST_ASSERT(as_expected(&cases[k], MATCH, init_rc, sham_captured_log()), cases[k].name);
    sham_match_stellar_mass_cleanup();
  }
  TEST_ASSERT(sham_matching_modules[0] != NULL && strcmp(sham_matching_modules[0], MATCH) == 0,
              "the stellar module is the package's first");
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_startup_applies_the_rule
 * @brief  module_system_init() starts a matching run, and refuses it without either other module
 */
int test_startup_applies_the_rule(void) {
  static const struct PipelineCase cases[] = {
      {.name = "the whole pipeline", .pre_timestep = {HISTORY, RETIRE}, .post_snapshot = {MATCH}},
      {.name = "a matching module alone",
       .post_snapshot = {MATCH},
       .refusal = HISTORY " must be listed exactly once in modules.pre_timestep (found 0"},
      {.name = "without a survival module",
       .pre_timestep = {HISTORY},
       .post_snapshot = {MATCH},
       .refusal = HISTORY " needs exactly one survival module after it"},
  };
  ensure_modules_registered();
  for (size_t k = 0; k < COUNT(cases); k++) {
    configure_parameters(); /* module_system_cleanup() frees the phases, so they are allocated */
    for (int n = 0; n < MAX_ENTRIES && cases[k].pre_timestep[n] != NULL; n++) {
      test_pre_timestep_add(cases[k].pre_timestep[n], PROCESSING_MODE_FULL_HALO);
    }
    for (int n = 0; n < MAX_ENTRIES && cases[k].post_snapshot[n] != NULL; n++) {
      test_post_snapshot_add(cases[k].post_snapshot[n], PROCESSING_MODE_SNAPSHOT);
    }
    TEST_ASSERT(sham_capture_log(), "tmpfile() opens a file for the log");
    const int rc = module_system_init();
    TEST_ASSERT(as_expected(&cases[k], "module_system_init()", rc, sham_captured_log()),
                cases[k].name);
    TEST_ASSERT_EQUAL(module_system_cleanup(), 0, "cleanup succeeds, also after a refusal");
  }
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_startup_checks_modes_and_repeats
 * @brief  module_system_init() refuses a mode a module does not have, and one matching module twice
 */
int test_startup_checks_modes_and_repeats(void) {
  static const struct {
    const char *name;
    enum ProcessingMode history_mode;
    enum ProcessingMode survival_mode;
    int num_matching;
    const char *refusal;
  } cases[] = {
      {"history as process_by_galaxy", PROCESSING_MODE_BY_GALAXY, PROCESSING_MODE_FULL_HALO, 1,
       "Module '" HISTORY "' does not support processing mode 'process_by_galaxy'"},
      {"the survival module as process_by_galaxy", PROCESSING_MODE_FULL_HALO,
       PROCESSING_MODE_BY_GALAXY, 1,
       "Module '" RETIRE "' does not support processing mode 'process_by_galaxy'"},
      {"one matching module twice", PROCESSING_MODE_FULL_HALO, PROCESSING_MODE_FULL_HALO, 2,
       "Module '" MATCH "' is listed more than once"},
  };
  ensure_modules_registered();
  for (size_t k = 0; k < COUNT(cases); k++) {
    configure_parameters();
    test_pre_timestep_add(HISTORY, cases[k].history_mode);
    test_pre_timestep_add(RETIRE, cases[k].survival_mode);
    for (int n = 0; n < cases[k].num_matching; n++) {
      test_post_snapshot_add(MATCH, PROCESSING_MODE_SNAPSHOT);
    }
    TEST_ASSERT(sham_capture_log(), "tmpfile() opens a file for the log");
    const int rc = module_system_init();
    const char *log = sham_captured_log();
    TEST_ASSERT(rc != 0 && strstr(log, cases[k].refusal) != NULL, cases[k].name);
    TEST_ASSERT_EQUAL(module_system_cleanup(), 0, "cleanup succeeds after a refusal");
  }
  check_memory_leaks();
  return TEST_PASS;
}

/* ============================================================================
 * MAIN
 * ============================================================================ */

int main(void) {
  printf("%s", BLUE);
  printf("============================================================\n");
  printf("Test Suite: the order of the sham pipeline\n");
  printf("============================================================\n");
  printf("%s", NC);

  init_memory_system(0);
  initialize_error_handling(LOG_LEVEL_WARNING, NULL);

  TEST_RUN(test_every_violation_is_refused);
  TEST_RUN(test_two_survival_modules_are_refused);
  TEST_RUN(test_matching_modules);
  TEST_RUN(test_startup_applies_the_rule);
  TEST_RUN(test_startup_checks_modes_and_repeats);

  TEST_SUMMARY();
  return TEST_RESULT();
}
