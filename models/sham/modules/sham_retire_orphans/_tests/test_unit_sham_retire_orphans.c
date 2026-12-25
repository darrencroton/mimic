/**
 * @file    test_unit_sham_retire_orphans.c
 * @brief   Unit tests for the sham_retire_orphans module
 *
 * - init(): model.seed_all_subhalos must be on. The order rule it also checks is tested in
 *   models/sham/modules/_tests/test_unit_sham_pipeline_order.c
 * - process(): every Type 2 row becomes Type 3 and no other byte of a row or its galaxy changes
 */

#include "framework/test_framework.h"
#include "core/module_interface.h"
#include "include/globals.h"
#include "include/types.h"
#include "util/error.h"
#include "util/memory.h"

#include <stdio.h>
#include <string.h>

/* Shared SHAM test fixture boilerplate (counters, config reset, log helpers) */
#include "modules/_tests/sham_test_fixtures.h"

extern int sham_retire_orphans_init(void);
extern int sham_retire_orphans_process(struct ModuleContext *ctx, struct Halo *halos, int ngal);
extern int sham_retire_orphans_cleanup(void);

/**
 * @test   test_init_needs_seeding
 * @brief  init() succeeds with model.seed_all_subhalos on and names the key when it is off
 */
int test_init_needs_seeding(void) {
  reset_config();
  sham_list_history_pipeline();
  MimicConfig.SeedAllSubhalos = 1;
  TEST_ASSERT_EQUAL(sham_retire_orphans_init(), 0, "init succeeds with the setting on");
  TEST_ASSERT_EQUAL(sham_retire_orphans_cleanup(), 0, "cleanup succeeds");

  MimicConfig.SeedAllSubhalos = 0;
  TEST_ASSERT(sham_capture_log(), "tmpfile() opens a file for the log");
  const int rc = sham_retire_orphans_init();
  const char *log = sham_captured_log();
  TEST_ASSERT(rc != 0 && strstr(log, "sham_retire_orphans needs model.seed_all_subhalos") != NULL,
              "init is refused with the setting off, naming the module and the key");
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_only_type_2_rows_change
 * @brief  Types 0 1 2 3 2 1 become 0 1 3 3 3 1, and nothing else changes
 *
 * The bytes afterwards are compared with copies in which only Type 2 has been changed to Type 3.
 */
int test_only_type_2_rows_change(void) {
  enum { NUM_ROWS = 6 };
  static const int before[NUM_ROWS] = {0, 1, 2, 3, 2, 1};
  static const int after[NUM_ROWS] = {0, 1, 3, 3, 3, 1};
  static struct Halo rows[NUM_ROWS], expected_rows[NUM_ROWS];
  static struct GalaxyData galaxies[NUM_ROWS], expected_galaxies[NUM_ROWS];

  memset(rows, 0x5A, sizeof(rows));
  memset(galaxies, 0x3C, sizeof(galaxies));
  for (int i = 0; i < NUM_ROWS; i++) {
    rows[i].Type = before[i];
    rows[i].galaxy = &galaxies[i];
  }
  rows[3].galaxy = NULL; /* a row retired earlier may have lost its galaxy */
  memcpy(expected_rows, rows, sizeof(rows));
  memcpy(expected_galaxies, galaxies, sizeof(galaxies));
  for (int i = 0; i < NUM_ROWS; i++) {
    expected_rows[i].Type = after[i];
  }

  struct ModuleContext ctx;
  memset(&ctx, 0, sizeof(ctx));
  const size_t before_step = memory_category_bytes(MEM_UTILITY);
  TEST_ASSERT_EQUAL(sham_retire_orphans_process(&ctx, rows, NUM_ROWS), 0, "the FoF step succeeds");
  TEST_ASSERT(memory_category_bytes(MEM_UTILITY) == before_step, "and keeps no memory");
  TEST_ASSERT(memcmp(rows, expected_rows, sizeof(rows)) == 0,
              "each Type 2 row is Type 3 and no other byte of any row changed");
  TEST_ASSERT(memcmp(galaxies, expected_galaxies, sizeof(galaxies)) == 0, "nor of any galaxy");

  TEST_ASSERT(sham_capture_log(), "tmpfile() opens a file for the log");
  const int empty_rc = sham_retire_orphans_process(&ctx, rows, 0);
  const int null_rc = sham_retire_orphans_process(&ctx, NULL, NUM_ROWS);
  (void)sham_captured_log();
  TEST_ASSERT(empty_rc != 0 && null_rc != 0, "an empty workspace is refused");
  check_memory_leaks();
  return TEST_PASS;
}

int main(void) {
  printf("%s", BLUE);
  printf("============================================================\n");
  printf("Test Suite: sham_retire_orphans\n");
  printf("============================================================\n");
  printf("%s", NC);

  init_memory_system(0);
  initialize_error_handling(LOG_LEVEL_WARNING, NULL);

  TEST_RUN(test_init_needs_seeding);
  TEST_RUN(test_only_type_2_rows_change);

  TEST_SUMMARY();
  return TEST_RESULT();
}
