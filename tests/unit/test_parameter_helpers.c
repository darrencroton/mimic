/**
 * @file    test_parameter_helpers.c
 * @brief   Unit tests for the range-validation macros of module_system/parameter_helpers.h
 *
 * Validates: VALIDATE_RANGE_EXCLUSIVE and VALIDATE_RANGE_INCLUSIVE accept exactly the values
 * inside their range, for double and float arguments, and refuse everything else, NaN included
 * (a NaN compares false with every bound, so a test written as "below min or above max" would
 * let it through).
 */

#include "../framework/test_framework.h"
#include "../../src/module_system/parameter_helpers.h"
#include "../../src/util/error.h"

#include <math.h>
#include <stdio.h>
#include <string.h>

/* Test statistics (required for TEST_RUN macro) */
static int passed = 0;
static int failed = 0;

/* Each macro returns -1 from the function it is used in, so each is wrapped in one */
static int validate_exclusive_double(double value) {
  VALIDATE_RANGE_EXCLUSIVE("TestRangeParam", value, 0.0, 1.0, NULL);
  return 0;
}

static int validate_exclusive_float(float value) {
  VALIDATE_RANGE_EXCLUSIVE("TestRangeParam", value, 0.0f, 1.0f, NULL);
  return 0;
}

static int validate_inclusive_double(double value) {
  VALIDATE_RANGE_INCLUSIVE("TestRangeParam", value, 0.0, 1.0, NULL);
  return 0;
}

static int validate_inclusive_float(float value) {
  VALIDATE_RANGE_INCLUSIVE("TestRangeParam", value, 0.0f, 1.0f, NULL);
  return 0;
}

struct RangeRow {
  const char *label;
  double value;
  int expected; /* 0 accepted, -1 refused */
};

/**
 * @brief   Run one macro family's rows through its double and float wrappers
 *
 * A refused row must also log the family's out-of-range message, so a refusal that
 * returned -1 without reporting it fails too.
 */
static int check_rows(const char *family, const struct RangeRow *rows, size_t count,
                      int (*as_double)(double), int (*as_float)(float), const char *message) {
  for (size_t r = 0; r < count; r++) {
    for (int width = 0; width < 2; width++) {
      FILE *log = tmpfile();
      TEST_ASSERT(log != NULL, "tmpfile() should provide a capture stream for the log");
      FILE *prior_output = set_log_output(log);

      const int result = width == 0 ? as_double(rows[r].value) : as_float((float)rows[r].value);

      set_log_output(prior_output);
      char text[1024];
      rewind(log);
      const size_t length = fread(text, 1, sizeof(text) - 1, log);
      text[length] = '\0';
      fclose(log);

      char what[128];
      snprintf(what, sizeof(what), "%s, %s argument, %s", family, width == 0 ? "double" : "float",
               rows[r].label);
      TEST_ASSERT_EQUAL(result, rows[r].expected, what);
      TEST_ASSERT((strstr(text, message) != NULL) == (rows[r].expected != 0), what);
    }
  }
  return TEST_PASS;
}

/**
 * @test    test_validate_range_exclusive_refuses_nan
 * @brief   VALIDATE_RANGE_EXCLUSIVE accepts (0, 1] and refuses NaN, its lower bound and values
 *          outside, for double and float arguments
 */
int test_validate_range_exclusive_refuses_nan(void) {
  static const struct RangeRow rows[] = {
      {"NaN", NAN, -1},    {"inside", 0.5, 0}, {"lower bound", 0.0, -1},   {"upper bound", 1.0, 0},
      {"below", -0.5, -1}, {"above", 1.5, -1}, {"infinity", INFINITY, -1},
  };
  return check_rows("exclusive", rows, sizeof(rows) / sizeof(rows[0]), validate_exclusive_double,
                    validate_exclusive_float, "out of valid range (0, 1]");
}

/**
 * @test    test_validate_range_inclusive_refuses_nan
 * @brief   VALIDATE_RANGE_INCLUSIVE accepts [0, 1] and refuses NaN and values outside, for double
 *          and float arguments
 */
int test_validate_range_inclusive_refuses_nan(void) {
  static const struct RangeRow rows[] = {
      {"NaN", NAN, -1},        {"inside", 0.5, 0},  {"lower bound", 0.0, 0},
      {"upper bound", 1.0, 0}, {"below", -0.5, -1}, {"above", 1.5, -1},
  };
  return check_rows("inclusive", rows, sizeof(rows) / sizeof(rows[0]), validate_inclusive_double,
                    validate_inclusive_float, "out of valid range [0, 1]");
}

/** @brief Main test runner */
int main(void) {
  printf("%s", BLUE);
  printf("============================================================\n");
  printf("Test Suite: Parameter Helper Range Validation\n");
  printf("============================================================\n");
  printf("%s\n", NC);

  initialize_error_handling(LOG_LEVEL_WARNING, NULL);

  TEST_RUN(test_validate_range_exclusive_refuses_nan);
  TEST_RUN(test_validate_range_inclusive_refuses_nan);

  TEST_SUMMARY();
  return TEST_RESULT();
}
