/**
 * @file    test_snapshot_array_guard.c
 * @brief   Unit tests for the start-up guard on per-snapshot galaxy property length.
 *
 * A per-snapshot galaxy property holds MIMIC_SNAPSHOT_ARRAY_LENGTH elements, the
 * entries of the compiled simulation's snapshot list. read_snap_list() refuses a
 * run whose list has more entries through snapshot_list_exceeds_array_length(),
 * which these tests call directly. They use the build's own length when it
 * declares such a property and a 64-entry length otherwise, so they hold either way.
 */

#include "../framework/test_framework.h"

#include "globals.h"
#include "proto.h"

#include <stdio.h>
#include <string.h>

static int passed = 0, failed = 0;

/** The compiled length the tests check against: the build's, or a 64-entry list's. */
#ifdef MIMIC_SNAPSHOT_ARRAY_LENGTH
#define COMPILED_LENGTH MIMIC_SNAPSHOT_ARRAY_LENGTH
#else
#define COMPILED_LENGTH 64
#endif
#define LIST_PATH "simulations/example/example.a_list"

/**
 * @test    test_longer_list_is_refused_naming_counts_and_path
 * @brief   A list one entry longer than the arrays is refused, and the message names
 * the run's count, the compiled length and the list's path.
 */
int test_longer_list_is_refused_naming_counts_and_path(void) {
  /* SETUP */
  char message[512];
  char run_count[64];
  char compiled_count[64];
  memset(message, 0, sizeof(message));
  snprintf(run_count, sizeof(run_count), "has %d entries", COMPILED_LENGTH + 1);
  snprintf(compiled_count, sizeof(compiled_count), "more than the %d elements", COMPILED_LENGTH);

  /* EXECUTE */
  int refused = snapshot_list_exceeds_array_length(COMPILED_LENGTH + 1, COMPILED_LENGTH, LIST_PATH,
                                                   message, sizeof(message));

  /* VALIDATE */
  TEST_ASSERT(refused != 0, "a list longer than the compiled length must be refused");
  TEST_ASSERT(strstr(message, run_count) != NULL, "the message must name the run's count");
  TEST_ASSERT(strstr(message, compiled_count) != NULL, "the message must name the compiled length");
  TEST_ASSERT(strstr(message, "'" LIST_PATH "'") != NULL, "the message must name the list's path");

  return TEST_PASS;
}

/**
 * @test    test_compiled_and_shorter_lists_are_accepted
 * @brief   Lists of the compiled length, one shorter and of one entry are accepted,
 * and a far longer one is refused; an accepted list leaves the message untouched.
 */
int test_compiled_and_shorter_lists_are_accepted(void) {
  const struct {
    int count;
    int refused;
  } rows[] = {
      {COMPILED_LENGTH, 0},     {COMPILED_LENGTH - 1, 0},   {1, 0},
      {COMPILED_LENGTH + 1, 1}, {COMPILED_LENGTH + 100, 1},
  };

  for (size_t r = 0; r < sizeof(rows) / sizeof(rows[0]); r++) {
    char message[512] = "untouched";
    int refused = snapshot_list_exceeds_array_length(rows[r].count, COMPILED_LENGTH, LIST_PATH,
                                                     message, sizeof(message));
    char label[128];
    snprintf(label, sizeof(label), "a list of %d entries against %d elements: refused should be %d",
             rows[r].count, COMPILED_LENGTH, rows[r].refused);
    TEST_ASSERT((refused != 0) == (rows[r].refused != 0), label);
    if (!rows[r].refused) {
      TEST_ASSERT(strcmp(message, "untouched") == 0, "an accepted list must leave the message");
    }
  }

  return TEST_PASS;
}

/**
 * @test    test_message_is_truncated_to_the_given_buffer
 * @brief   The refusal is written within the caller's buffer and NUL-terminated.
 */
int test_message_is_truncated_to_the_given_buffer(void) {
  char buffer[16];
  memset(buffer, 'x', sizeof(buffer));

  int refused = snapshot_list_exceeds_array_length(COMPILED_LENGTH + 1, COMPILED_LENGTH, LIST_PATH,
                                                   buffer, 8);

  TEST_ASSERT(refused != 0, "the refusal does not depend on the buffer");
  TEST_ASSERT(strlen(buffer) == 7, "the message must fill and terminate the 8 bytes given");
  TEST_ASSERT(buffer[8] == 'x', "nothing past the given size may be written");

  return TEST_PASS;
}

/** @brief Main test runner */
int main(void) {
  printf("%s", BLUE);
  printf("============================================================\n");
  printf("Test Suite: Per-Snapshot Array Start-Up Guard\n");
  printf("============================================================\n");
  printf("%s\n", NC);

  TEST_RUN(test_longer_list_is_refused_naming_counts_and_path);
  TEST_RUN(test_compiled_and_shorter_lists_are_accepted);
  TEST_RUN(test_message_is_truncated_to_the_given_buffer);

  TEST_SUMMARY();
  return TEST_RESULT();
}
