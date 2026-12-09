/**
 * @file    test_unit_test_fixture.c
 * @brief   Unit tests for test_fixture module
 *
 * ⚠️ WARNING: These tests validate the test fixture itself ⚠️
 *
 * The test_fixture module exists solely for testing infrastructure.
 * These tests validate that the test fixture behaves correctly.
 *
 * Validates:
 * - Module registration works
 * - Module lifecycle (init/cleanup) works
 * - Parameter reading works
 * - Property access works
 * - Snapshot callback (dual mode) writes every entry and accepts count zero
 * - The optional TestFixtureCreateRecords parameter: absent, zero and positive
 *   initialise, negative is refused (record creation itself is exercised by
 *   tests/unit/test_record_creation.c)
 * - The optional TestFixtureCreatedContent parameter: absent, zero and positive are accepted,
 *   negative and non-finite refused
 * - The optional TestFixtureWriteHistory parameter: absent, 0 and 1 are accepted, any other
 *   value refused; with 1 the FoF callback writes s + 1 into element s of TestFixtureHistory on
 *   every Type 0 row and nowhere else, idempotently, and refuses a snapshot outside the array;
 *   absent, and in the snapshot callback, the array is not written (the created-record write is
 *   exercised through a real run by tests/integration/test_snapshot_array_properties.py)
 * - No memory leaks
 */

#include "framework/test_framework.h"
#include "../../core/module_registry.h"
#include "framework/test_phase_config.h"
#include "../../core/module_interface.h"
#include "../../include/types.h"
#include "../../include/proto.h"
#include "../../include/globals.h"
#include "../../util/error.h"
#include "../../util/memory.h"

#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>

/* Snapshot-family callback of this dual-mode fixture (test_fixture.c) */
extern int test_fixture_process_snapshot(const struct SnapshotContext *ctx,
                                         const struct Halo *halos, int64_t count);

/* FoF-family callback of the same fixture (test_fixture.c) */
extern int test_fixture_process(struct ModuleContext *ctx, struct Halo *halos, int ngal);

/* Test statistics (required for TEST_RUN macro) */
static int passed = 0;
static int failed = 0;

static int modules_registered = 0;

/* Test fixture: reset configuration state */
static void reset_config(void) { memset(&MimicConfig, 0, sizeof(MimicConfig)); }

/* Test fixture: ensure modules are registered (only once) */
static void ensure_modules_registered(void) {
  if (!modules_registered) {
    register_all_modules();
    modules_registered = 1;
  }
}

/* Test fixture: Set test_fixture parameters via centralized system */
static void set_test_fixture_params(double dummy_val, int logging_val) {
  // Set parameters in parameter system
  // ModelParams is an array of {param_name, value} pairs
  int idx = 0;

  strcpy(MimicConfig.ModelParams[idx].param_name, "TestFixtureDummyParameter");
  snprintf(MimicConfig.ModelParams[idx].value, MAX_STRING_LEN, "%.10g", dummy_val);
  idx++;

  strcpy(MimicConfig.ModelParams[idx].param_name, "TestFixtureEnableLogging");
  snprintf(MimicConfig.ModelParams[idx].value, MAX_STRING_LEN, "%d", logging_val);
  idx++;

  MimicConfig.NumModelParams = idx;
}

/**
 * @test    test_module_initialization
 * @brief   Test module initialization and cleanup lifecycle
 *
 * Expected: Module init and cleanup succeed without errors
 */
int test_module_initialization(void) {
  /* ===== SETUP ===== */
  reset_config();
  init_memory_system(0);
  ensure_modules_registered();
  set_test_fixture_params(2.5, 0);

  /* Configure test_fixture module in a substep phase (for testing) */
  test_phase_add("galaxy_physics", "test_fixture", PROCESSING_MODE_BY_GALAXY);
  MimicConfig.SubSteps = 1;

  /* ===== EXECUTE ===== */
  int result = module_system_init();

  /* ===== VALIDATE ===== */
  TEST_ASSERT(result == 0, "Module system init should succeed");

  /* ===== CLEANUP ===== */
  module_system_cleanup();
  check_memory_leaks();

  return TEST_PASS;
}

/**
 * @test    test_parameter_reading
 * @brief   Test that module parameters are read correctly
 *
 * Expected: Module reads DummyParameter from config
 */
int test_parameter_reading(void) {
  /* ===== SETUP ===== */
  reset_config();
  init_memory_system(0);
  ensure_modules_registered();

  /* Set custom parameter value via centralized system */
  set_test_fixture_params(3.14, 0);

  /* Configure test_fixture module in a substep phase (for testing) */
  test_phase_add("galaxy_physics", "test_fixture", PROCESSING_MODE_BY_GALAXY);
  MimicConfig.SubSteps = 1;

  /* ===== EXECUTE ===== */
  int result = module_system_init();

  /* ===== VALIDATE ===== */
  TEST_ASSERT(result == 0, "Module init should succeed with custom parameters");
  /* Parameter is internal to module, we validated it initialized without error */

  /* ===== CLEANUP ===== */
  module_system_cleanup();
  check_memory_leaks();

  return TEST_PASS;
}

/**
 * @test    test_property_access
 * @brief   Test that TestDummyProperty is accessible
 *
 * Expected: Property can be read/written without crashes
 * Note: Full property setting tested in integration tests
 */
int test_property_access(void) {
  /* ===== SETUP ===== */
  init_memory_system(0);

  /* Create test halo and galaxy */
  struct Halo test_halo;
  memset(&test_halo, 0, sizeof(test_halo));
  test_halo.Type = 0; /* Central galaxy */

  struct GalaxyData test_galaxy;
  memset(&test_galaxy, 0, sizeof(test_galaxy));
  test_halo.galaxy = &test_galaxy;

  /* ===== EXECUTE ===== */
  /* Test property access (should not crash) */
  test_galaxy.TestDummyProperty = 1.5f;
  float value = test_galaxy.TestDummyProperty;

  /* ===== VALIDATE ===== */
  TEST_ASSERT(fabs(value - 1.5f) < 1e-6, "Property access should work correctly");

  /* ===== CLEANUP ===== */
  check_memory_leaks();

  return TEST_PASS;
}

/**
 * @test    test_memory_safety
 * @brief   Test that module has no memory leaks
 *
 * Expected: No memory leaks after init/cleanup cycle
 */
int test_memory_safety(void) {
  /* ===== SETUP ===== */
  reset_config();
  init_memory_system(0);
  ensure_modules_registered();
  set_test_fixture_params(2.5, 0);

  /* Configure test_fixture module in a substep phase (for testing) */
  test_phase_add("galaxy_physics", "test_fixture", PROCESSING_MODE_BY_GALAXY);
  MimicConfig.SubSteps = 1;

  /* ===== EXECUTE ===== */
  int result = module_system_init();
  TEST_ASSERT(result == 0, "Module initialization should succeed");

  /* ===== VALIDATE ===== */
  /* Module initialized successfully without memory leaks */
  /* (Full pipeline processing tested in integration tests) */

  /* ===== CLEANUP ===== */
  module_system_cleanup();
  check_memory_leaks();

  return TEST_PASS;
}

/**
 * @test    test_snapshot_callback
 * @brief   Test the dual-mode snapshot callback
 *
 * Expected: After init, process_snapshot sets TestDummyProperty to the
 * configured parameter on every entry (any Type) and accepts count zero with a
 * NULL population
 */
int test_snapshot_callback(void) {
  /* ===== SETUP ===== */
  reset_config();
  init_memory_system(0);
  ensure_modules_registered();
  set_test_fixture_params(0.25, 0);
  test_phase_add("galaxy_physics", "test_fixture", PROCESSING_MODE_BY_GALAXY);
  MimicConfig.SubSteps = 1;
  TEST_ASSERT(module_system_init() == 0, "Module system init should succeed");

  struct Halo halos[2];
  struct GalaxyData galaxies[2];
  memset(halos, 0, sizeof(halos));
  memset(galaxies, 0, sizeof(galaxies));
  halos[0].Type = 0;
  halos[1].Type = 2; /* orphans are part of a snapshot population */
  halos[0].galaxy = &galaxies[0];
  halos[1].galaxy = &galaxies[1];
  struct SnapshotContext ctx = {
      .snapshot_number = 3, .redshift = 0.5, .time = 1.0, .params = &MimicConfig};

  /* ===== EXECUTE ===== */
  int empty_result = test_fixture_process_snapshot(&ctx, NULL, 0);
  int result = test_fixture_process_snapshot(&ctx, halos, 2);

  /* ===== VALIDATE ===== */
  TEST_ASSERT(empty_result == 0, "Count zero with a NULL population should succeed");
  TEST_ASSERT(result == 0, "Snapshot callback should succeed");
  TEST_ASSERT(galaxies[0].TestDummyProperty == 0.25f, "Type 0 entry should be written");
  TEST_ASSERT(galaxies[1].TestDummyProperty == 0.25f, "Type 2 entry should be written");

  /* ===== CLEANUP ===== */
  module_system_cleanup();
  check_memory_leaks();

  return TEST_PASS;
}

/**
 * @test    test_create_records_parameter_is_optional
 * @brief   TestFixtureCreateRecords may be absent; when present it must be >= 0
 *
 * Expected: init succeeds without the parameter and with 0 or 2, and fails with -1
 */
int test_create_records_parameter_is_optional(void) {
  const char *values[] = {NULL, "0", "2", "-1"};
  const int expected[] = {0, 0, 0, -1};

  for (int v = 0; v < 4; v++) {
    /* ===== SETUP ===== */
    reset_config();
    init_memory_system(0);
    ensure_modules_registered();
    set_test_fixture_params(0.5, 0);
    if (values[v] != NULL) {
      const int idx = MimicConfig.NumModelParams++;
      strcpy(MimicConfig.ModelParams[idx].param_name, "TestFixtureCreateRecords");
      snprintf(MimicConfig.ModelParams[idx].value, MAX_STRING_LEN, "%s", values[v]);
    }
    test_pre_timestep_add("test_fixture", PROCESSING_MODE_FULL_HALO);
    MimicConfig.SubSteps = 1;

    /* ===== EXECUTE ===== */
    const int result = module_system_init();

    /* ===== VALIDATE ===== */
    char msg[128];
    snprintf(msg, sizeof(msg),
             "init with TestFixtureCreateRecords=%s accepts an absent or non-negative value only",
             values[v] != NULL ? values[v] : "(absent)");
    TEST_ASSERT_EQUAL(result, expected[v], msg);

    /* ===== CLEANUP ===== */
    module_system_cleanup(); /* also frees the phase configuration after a failed init */
    check_memory_leaks();
  }

  return TEST_PASS;
}

/**
 * @test    test_created_content_parameter_is_validated
 * @brief   TestFixtureCreatedContent may be absent; when present it must be finite and >= 0
 *
 * Expected: init succeeds without the parameter and with 0 or 0.5, and fails with -1 and nan
 */
int test_created_content_parameter_is_validated(void) {
  const char *values[] = {NULL, "0", "0.5", "-1", "nan"};
  const int expected[] = {0, 0, 0, -1, -1};

  for (int v = 0; v < 5; v++) {
    /* ===== SETUP ===== */
    reset_config();
    init_memory_system(0);
    ensure_modules_registered();
    set_test_fixture_params(0.5, 0);
    if (values[v] != NULL) {
      const int idx = MimicConfig.NumModelParams++;
      strcpy(MimicConfig.ModelParams[idx].param_name, "TestFixtureCreatedContent");
      snprintf(MimicConfig.ModelParams[idx].value, MAX_STRING_LEN, "%s", values[v]);
    }
    test_pre_timestep_add("test_fixture", PROCESSING_MODE_FULL_HALO);
    MimicConfig.SubSteps = 1;

    /* ===== EXECUTE ===== */
    const int result = module_system_init();

    /* ===== VALIDATE ===== */
    char msg[128];
    snprintf(
        msg, sizeof(msg),
        "init with TestFixtureCreatedContent=%s accepts an absent or finite non-negative value",
        values[v] != NULL ? values[v] : "(absent)");
    TEST_ASSERT_EQUAL(result, expected[v], msg);

    /* ===== CLEANUP ===== */
    module_system_cleanup();
    check_memory_leaks();
  }

  return TEST_PASS;
}

/* Test fixture: initialise test_fixture in pre_timestep with TestFixtureWriteHistory set to
 * @p value (NULL leaves it absent); returns module_system_init()'s result */
static int init_with_write_history(const char *value) {
  reset_config();
  init_memory_system(0);
  ensure_modules_registered();
  set_test_fixture_params(0.5, 0);
  if (value != NULL) {
    const int idx = MimicConfig.NumModelParams++;
    strcpy(MimicConfig.ModelParams[idx].param_name, "TestFixtureWriteHistory");
    snprintf(MimicConfig.ModelParams[idx].value, MAX_STRING_LEN, "%s", value);
  }
  test_pre_timestep_add("test_fixture", PROCESSING_MODE_FULL_HALO);
  MimicConfig.SubSteps = 1;
  return module_system_init();
}

/* Number of elements of @p history that differ from 0 */
static int nonzero_elements(const float *history) {
  int n = 0;
  for (int k = 0; k < MIMIC_SNAPSHOT_ARRAY_LENGTH; k++) {
    n += history[k] != 0.0f;
  }
  return n;
}

/**
 * @test    test_write_history_parameter_is_validated
 * @brief   TestFixtureWriteHistory may be absent; when present it must be 0 or 1
 *
 * Expected: init succeeds without the parameter and with 0 or 1, and fails with 2 and -1
 */
int test_write_history_parameter_is_validated(void) {
  const char *values[] = {NULL, "0", "1", "2", "-1"};
  const int expected[] = {0, 0, 0, -1, -1};

  for (int v = 0; v < 5; v++) {
    /* ===== EXECUTE ===== */
    const int result = init_with_write_history(values[v]);

    /* ===== VALIDATE ===== */
    char msg[128];
    snprintf(msg, sizeof(msg),
             "init with TestFixtureWriteHistory=%s accepts an absent value, 0 or 1 only",
             values[v] != NULL ? values[v] : "(absent)");
    TEST_ASSERT_EQUAL(result, expected[v], msg);

    /* ===== CLEANUP ===== */
    module_system_cleanup();
    check_memory_leaks();
  }

  return TEST_PASS;
}

/**
 * @test    test_history_written_on_type0_rows
 * @brief   With TestFixtureWriteHistory = 1 the FoF callback writes s + 1 into element s of
 *          every Type 0 row only, the same value on a repeated call, and refuses a snapshot
 *          outside the array; the snapshot callback leaves the array alone
 *
 * Expected: the Type 0 row holds exactly one non-zero element, s + 1 at s, after two calls;
 * the Type 1 row holds none; snapshot MIMIC_SNAPSHOT_ARRAY_LENGTH and -1 return -1 and write
 * nothing
 */
int test_history_written_on_type0_rows(void) {
  /* ===== SETUP ===== */
  TEST_ASSERT(init_with_write_history("1") == 0, "init with TestFixtureWriteHistory = 1");

  struct Halo halos[2];
  struct GalaxyData galaxies[2];
  memset(halos, 0, sizeof(halos));
  memset(galaxies, 0, sizeof(galaxies));
  halos[0].Type = 0;
  halos[1].Type = 1;
  halos[0].galaxy = &galaxies[0];
  halos[1].galaxy = &galaxies[1];
  const int s = MIMIC_SNAPSHOT_ARRAY_LENGTH - 1;
  struct ModuleContext ctx;
  memset(&ctx, 0, sizeof(ctx));
  ctx.snapshot_number = s;
  ctx.num_substeps = 1;
  ctx.params = &MimicConfig;

  /* ===== EXECUTE ===== */
  const int first = test_fixture_process(&ctx, halos, 2);
  const int second = test_fixture_process(&ctx, halos, 2);

  /* ===== VALIDATE ===== */
  TEST_ASSERT(first == 0 && second == 0, "FoF callback should succeed");
  TEST_ASSERT(galaxies[0].TestFixtureHistory[s] == (float)(s + 1),
              "Type 0 row holds s + 1 at element s");
  TEST_ASSERT_EQUAL(nonzero_elements(galaxies[0].TestFixtureHistory), 1,
                    "Type 0 row holds no other non-zero element");
  TEST_ASSERT_EQUAL(nonzero_elements(galaxies[1].TestFixtureHistory), 0,
                    "Type 1 row is not written");

  /* A snapshot outside [0, MIMIC_SNAPSHOT_ARRAY_LENGTH) is refused before any write */
  memset(galaxies, 0, sizeof(galaxies));
  ctx.snapshot_number = MIMIC_SNAPSHOT_ARRAY_LENGTH;
  TEST_ASSERT_EQUAL(test_fixture_process(&ctx, halos, 2), -1, "snapshot past the array refused");
  ctx.snapshot_number = -1;
  TEST_ASSERT_EQUAL(test_fixture_process(&ctx, halos, 2), -1, "negative snapshot refused");
  TEST_ASSERT_EQUAL(nonzero_elements(galaxies[0].TestFixtureHistory), 0,
                    "a refused call writes nothing");

  /* The snapshot callback writes TestDummyProperty only */
  struct SnapshotContext snap_ctx = {
      .snapshot_number = 0, .redshift = 0.5, .time = 1.0, .params = &MimicConfig};
  TEST_ASSERT(test_fixture_process_snapshot(&snap_ctx, halos, 2) == 0, "snapshot callback");
  TEST_ASSERT_EQUAL(nonzero_elements(galaxies[0].TestFixtureHistory), 0,
                    "the snapshot callback does not write the array");

  /* ===== CLEANUP ===== */
  module_system_cleanup();
  check_memory_leaks();

  return TEST_PASS;
}

/**
 * @test    test_history_not_written_by_default
 * @brief   Without TestFixtureWriteHistory the FoF callback leaves every element at 0
 *
 * Expected: a Type 0 row's TestFixtureHistory is all zero after a call at snapshot 0
 */
int test_history_not_written_by_default(void) {
  /* ===== SETUP ===== */
  TEST_ASSERT(init_with_write_history(NULL) == 0, "init without TestFixtureWriteHistory");

  struct Halo halo;
  struct GalaxyData galaxy;
  memset(&halo, 0, sizeof(halo));
  memset(&galaxy, 0, sizeof(galaxy));
  halo.Type = 0;
  halo.galaxy = &galaxy;
  struct ModuleContext ctx;
  memset(&ctx, 0, sizeof(ctx));
  ctx.num_substeps = 1;
  ctx.params = &MimicConfig;

  /* ===== EXECUTE ===== */
  const int result = test_fixture_process(&ctx, &halo, 1);

  /* ===== VALIDATE ===== */
  TEST_ASSERT(result == 0, "FoF callback should succeed");
  TEST_ASSERT(galaxy.TestDummyProperty == 0.5f, "the callback ran on the Type 0 row");
  TEST_ASSERT_EQUAL(nonzero_elements(galaxy.TestFixtureHistory), 0, "array left at 0");

  /* ===== CLEANUP ===== */
  module_system_cleanup();
  check_memory_leaks();

  return TEST_PASS;
}

/**
 * @brief   Main test runner
 */
int main(void) {
  printf("%s", BLUE);
  printf("============================================================\n");
  printf("Test Suite: test_fixture\n");
  printf("============================================================\n");
  printf("%s", NC);

  /* Run tests */
  TEST_RUN(test_module_initialization);
  TEST_RUN(test_parameter_reading);
  TEST_RUN(test_property_access);
  TEST_RUN(test_memory_safety);
  TEST_RUN(test_snapshot_callback);
  TEST_RUN(test_create_records_parameter_is_optional);
  TEST_RUN(test_created_content_parameter_is_validated);
  TEST_RUN(test_write_history_parameter_is_validated);
  TEST_RUN(test_history_written_on_type0_rows);
  TEST_RUN(test_history_not_written_by_default);

  /* Print summary */
  TEST_SUMMARY();

  return TEST_RESULT();
}
