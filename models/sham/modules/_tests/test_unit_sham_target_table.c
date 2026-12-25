/**
 * @file    test_unit_sham_target_table.c
 * @brief   Unit tests for target mass functions read from a file (shared/sham_target_table.h)
 *
 * Each case writes a small file, so that what is checked is the text a user would write.
 */

#include "framework/test_framework.h"
#include "util/error.h"
#include "util/memory.h"

#include <stdbool.h>
#include <unistd.h>

/* Shared SHAM test fixture boilerplate (counters, log capture) */
#include "modules/_tests/sham_test_fixtures.h"

#include "shared/sham_target_table.h"

#define COUNT(array) (sizeof(array) / sizeof((array)[0]))

/** The four header lines, for a file whose fault is elsewhere; lines 1 to 4 */
#define HEADER                                                                                     \
  "# source: A. Author (2000), table 1\n# h: 0.5\n# mass_h_power: -2\n# phi_h_power: 3\n"

/** The same, for a table whose values matter only for how a message prints them */
#define MADE_UP_HEADER                                                                             \
  "# source: made up for this test\n# h: 0.5\n# mass_h_power: -2\n# phi_h_power: 3\n"

/** log10 4: the shift of h^-2 masses between h = 0.5 and h = 1 */
#define LOG10_4 0.60205999132796239

/** log10 2: the shift of masses that go as h between the same two */
#define LOG10_2 0.30102999566398120

static char path[256];

/** Write a file and read it as a table; -2 if the file cannot be written */
static int read_table(const char *text, struct ShamTargetTable *table) {
  test_temp_template(path, sizeof(path), "mimic_sham_table_XXXXXX");
  const int fd = mkstemp(path);
  if (fd < 0) {
    return -2;
  }
  FILE *file = fdopen(fd, "w");
  if (file == NULL) {
    close(fd);
    unlink(path);
    return -2;
  }
  const bool written = fputs(text, file) >= 0;
  if (fclose(file) != 0 || !written) {
    unlink(path);
    return -2;
  }
  const int rc = sham_target_table_read(path, table);
  unlink(path);
  return rc;
}

/**
 * @test   test_read
 * @brief  Header, comments, blank lines, line ends and rows in any order
 */
int test_read(void) {
  static const char text[] = "# A comment, and an unknown header line\n"
                             "# hubble: 0.9\n"
                             "# phi_h_power: 3\n"
                             "\n"
                             "1.0 10.0 -4.0\n"
                             "# h: 0.5\r\n"
                             "0.5\t9.0\t-2.0\r\n"
                             "   \t \n"
                             "#h: 0.8\n"
                             "  0.5 10 -3e0  \n"
                             "# mass_h_power: -2\n"
                             "# source:  A. Author (2000), table 1\n"
                             "1.0 9.0 -2.5"; /* the last line has no end */
  struct ShamTargetTable table;
  TEST_ASSERT(read_table(text, &table) == 0, "the table is read");
  TEST_ASSERT_STRING_EQUAL(table.source, "A. Author (2000), table 1", "the source");
  TEST_ASSERT_STRING_EQUAL(table.path, path, "the path");
  TEST_ASSERT(table.hubble_ref == 0.5 && table.mass_h_power == -2.0 && table.phi_h_power == 3.0,
              "the numbers of the header");
  TEST_ASSERT(table.num_redshifts == 2 && table.num_masses == 2, "the grid");
  TEST_ASSERT(table.redshift[0] == 0.5 && table.redshift[1] == 1.0, "the redshifts ascend");
  TEST_ASSERT(table.log_mass[0] == 9.0 && table.log_mass[1] == 10.0, "the masses ascend");
  TEST_ASSERT(table.log_phi[0] == -2.0 && table.log_phi[1] == -3.0 && table.log_phi[2] == -2.5 &&
                  table.log_phi[3] == -4.0,
              "each density is with its redshift and mass");
  sham_target_table_free(&table);
  sham_target_table_free(&table); /* releasing an empty table does nothing */
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_refusals
 * @brief  Every fault of a file, by the words of its message, which also names the file
 */
int test_refusals(void) {
  static const struct {
    const char *name;
    const char *text;
    const char *message;
  } cases[] = {
      {"no source", "# h: 0.7\n# mass_h_power: -2\n# phi_h_power: 3\n0 9 -2\n0 10 -3\n",
       "'# source:' is missing"},
      {"no h", "# source: x\n# mass_h_power: -2\n# phi_h_power: 3\n0 9 -2\n0 10 -3\n",
       "'# h:' is missing"},
      {"no mass power", "# source: x\n# h: 0.7\n# phi_h_power: 3\n0 9 -2\n0 10 -3\n",
       "'# mass_h_power:' is missing"},
      {"no density power", "# source: x\n# h: 0.7\n# mass_h_power: -2\n0 9 -2\n0 10 -3\n",
       "'# phi_h_power:' is missing"},
      {"h twice", HEADER "0 9 -2\n# h: 0.5\n0 10 -3\n", "line 6: '# h:' is given again"},
      {"source twice", HEADER "# source: y\n0 9 -2\n0 10 -3\n",
       "line 5: '# source:' is given again"},
      {"an empty source", "# source:  \n# h: 0.7\n", "line 1: '# source:' names no source"},
      {"a power in words", "# source: x\n# mass_h_power: two\n",
       "line 2: '# mass_h_power:' needs one finite number"},
      {"two numbers for h", "# source: x\n# h: 0.7 0.5\n",
       "line 2: '# h:' needs one finite number"},
      {"no number for h", "# source: x\n# h:\n", "line 2: '# h:' needs one finite number"},
      {"h = 0", "# source: x\n# h: 0\n# mass_h_power: -2\n# phi_h_power: 3\n0 9 -2\n0 10 -3\n",
       "line 2: h = 0 is not positive"},
      {"a negative h",
       "# source: x\n# h: -0.7\n# mass_h_power: -2\n# phi_h_power: 3\n0 9 -2\n0 10 -3\n",
       "line 2: h = -0.7 is not positive"},
      {"two numbers in a row", HEADER "0 9 -2\n0 10\n", "line 6: a row holds three"},
      {"four numbers in a row", HEADER "0 9 -2 1\n0 10 -3\n", "line 5: a row holds three"},
      {"a word in a row", HEADER "0 9 low\n0 10 -3\n", "line 5: a row holds three"},
      {"numbers run together", HEADER "0 9-2\n0 10 -3\n", "line 5: a row holds three"},
      {"an infinite mass", HEADER "0 9 -2\n0 inf -3\n", "line 6: a row holds three"},
      {"a density that is not a number", HEADER "0 9 nan\n0 10 -3\n", "line 5: a row holds three"},
      {"a redshift that overflows", HEADER "1e999 9 -2\n0 10 -3\n", "line 5: a row holds three"},
      {"no rows", HEADER, "0 masses given, at least 2 needed"},
      {"one mass", HEADER "0 9 -2\n1 9 -2\n", "1 masses given, at least 2 needed"},
      {"a pair twice", HEADER "0 9 -2\n0 10 -3\n0 9 -2.5\n",
       "line 7: z = 0, log10 M = 9 is given again, first on line 5"},
      /* values that %g would print as 0.1 and 10 */
      {"a pair twice, in many digits",
       MADE_UP_HEADER "0.10000001 9 -2\n0.10000001 10.0000001 -3\n"
                      "0.10000001 10.0000001 -2.5\n",
       "line 7: z = 0.10000001, log10 M = 10.000000099999999 is given again, first on line 6"},
      {"another mass", HEADER "0 9 -2\n0 10 -3\n1 9 -2\n1 10.5 -3\n",
       "line 8: z = 1 has log10 M = 10.5 where z = 0 has 10"},
      {"a mass too few", HEADER "0 9 -2\n0 10 -3\n0 11 -4\n1 9 -2\n1 10 -3\n",
       "z = 1 has no row for log10 M = 11"},
      {"a mass too many", HEADER "0 9 -2\n0 10 -3\n1 9 -2\n1 10 -3\n1 11 -4\n",
       "line 9: z = 1 has log10 M = 11, which z = 0 has not"},
      /* 10^-12.01 at h = 0.5 would be 10^-11.1 at h = 1: the file's own value counts */
      {"a density too low", HEADER "0 9 -2\n0 10 -12.01\n",
       "line 6: log10 phi = -12.01 is outside -12 to 2"},
      {"a density too high", HEADER "0 9 2.01\n0 10 -3\n",
       "line 5: log10 phi = 2.0099999999999998 is outside -12 to 2"},
      {"a density just too high", HEADER "0 9 2.0000001\n0 10 -3\n",
       "line 5: log10 phi = 2.0000000999999998 is outside -12 to 2"},
      /* a carriage return inside a line does not end it, so nothing after it is lost */
      {"two rows split by a carriage return", HEADER "0 9 -2\n0 10 -3\r0 11 -4\n",
       "line 6: a row holds three"},
      {"a number after a carriage return", HEADER "0 9 -2\r 5\n0 10 -3\n",
       "line 5: a row holds three"},
      {"a header number after a carriage return",
       "# source: x\n# h: 0.7\r0.5\n# mass_h_power: -2\n# phi_h_power: 3\n0 9 -2\n0 10 -3\n",
       "line 2: '# h:' needs one finite number"},
  };
  const size_t before = memory_category_bytes(MEM_UTILITY);
  const size_t before_io = memory_category_bytes(MEM_IO);
  for (size_t i = 0; i < COUNT(cases); i++) {
    struct ShamTargetTable table;
    TEST_ASSERT(sham_capture_log(), "tmpfile() opens a file for the log");
    const int rc = read_table(cases[i].text, &table);
    const char *log = sham_captured_log();
    if (rc != -1 || strstr(log, cases[i].message) == NULL || strstr(log, path) == NULL) {
      fprintf(stderr, "%s: status %d, log: %s\n", cases[i].name, rc, log);
      TEST_ASSERT(0, cases[i].name);
    }
    TEST_ASSERT(memory_category_bytes(MEM_UTILITY) == before, cases[i].name);
    TEST_ASSERT(memory_category_bytes(MEM_IO) == before_io, cases[i].name);
  }

  struct ShamTargetTable table;
  TEST_ASSERT(sham_capture_log(), "tmpfile() opens a file for the log");
  const int rc = sham_target_table_read("/no/such/table.txt", &table);
  const char *log = sham_captured_log();
  TEST_ASSERT(rc == -1 && strstr(log, "/no/such/table.txt: cannot open") != NULL,
              "a file that is not there");

  TEST_ASSERT(read_table(HEADER "0 9 -12\n0 10 2\n", &table) == 0, "both limits are allowed");
  sham_target_table_free(&table);
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_hubble
 * @brief  A flat table at h = 0.5 used at h = 1: masses fall by 4 and densities rise by 8
 *
 * phi = 10^-2 from 9 to 10 becomes 0.08 from 9 - log10 4, so half the objects, 0.04, lie above the
 * middle of the range.
 *
 * The powers are the header's own: with 1 and -4 the masses double and the densities fall by 16, so
 * phi = 10^-2 becomes 6.25 10^-4 from 9 + log10 2, and half the objects are 3.125 10^-4.
 */
int test_hubble(void) {
  struct ShamTargetTable table;
  struct ShamMassFunction f;
  TEST_ASSERT(read_table(HEADER "0 9 -2\n0 10 -2\n", &table) == 0, "the table is read");
  TEST_ASSERT(sham_target_table_mass_function(&table, 0.0, 1.0, &f) == 0, "the function is built");
  sham_target_table_free(&table);
  double log_mass = 0.0;
  TEST_ASSERT_DOUBLE_EQUAL(sham_mass_function_total(&f), 0.08, 1.0e-15, "the total");
  TEST_ASSERT(sham_mass_function_inverse(&f, 0.04, &log_mass), "half the total is reached");
  TEST_ASSERT_DOUBLE_EQUAL(log_mass, 9.5 - LOG10_4, 1.0e-12, "the middle of the range");
  sham_mass_function_free(&f);

  static const char other_powers[] = "# source: made up for this test\n# h: 0.5\n"
                                     "# mass_h_power: 1\n# phi_h_power: -4\n0 9 -2\n0 10 -2\n";
  TEST_ASSERT(read_table(other_powers, &table) == 0, "the table of other powers is read");
  TEST_ASSERT(sham_target_table_mass_function(&table, 0.0, 1.0, &f) == 0, "its function is built");
  sham_target_table_free(&table);
  TEST_ASSERT_DOUBLE_EQUAL(sham_mass_function_total(&f), 6.25e-4, 1.0e-17,
                           "the total by the header's density power");
  TEST_ASSERT(sham_mass_function_inverse(&f, 3.125e-4, &log_mass), "half that total is reached");
  TEST_ASSERT_DOUBLE_EQUAL(log_mass, 9.5 + LOG10_2, 1.0e-12,
                           "the middle of the range by the header's mass power");
  sham_mass_function_free(&f);
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test   test_redshift
 * @brief  log10 phi is linear in z at fixed mass; a redshift outside the table is refused
 *
 * Flat functions of height 10^-2, 10^-3 and 10^-1 at z = 1, 2 and 4, one dex wide, so the total is
 * the height. At z = 1.25 the height is 10^-2.25 and at z = 3.5 it is 10^-1.5.
 */
int test_redshift(void) {
  static const char text[] = "# source: x\n# h: 0.7\n# mass_h_power: -2\n# phi_h_power: 3\n"
                             "1 9 -2\n1 10 -2\n2 9 -3\n2 10 -3\n4 9 -1\n4 10 -1\n";
  static const struct {
    double redshift;
    double total;
  } inside[] = {
      {1.0, 1.0e-2}, {1.25, 5.6234132519034908e-3}, {2.0, 1.0e-3}, {3.5, 3.1622776601683793e-2},
      {4.0, 1.0e-1},
  };
  static const struct {
    double redshift;
    const char *message;
  } outside[] = {
      {0.9, "is outside its redshifts, 1 to 4"},
      {4.1, "is outside its redshifts, 1 to 4"},
      {NAN, "z = nan is outside"},
  };
  struct ShamTargetTable table;
  struct ShamMassFunction f;
  TEST_ASSERT(read_table(text, &table) == 0, "the table is read");
  for (size_t i = 0; i < COUNT(inside); i++) {
    char label[256];
    snprintf(label, sizeof(label), "table z=%.17g", inside[i].redshift);
    TEST_ASSERT(sham_target_table_mass_function(&table, inside[i].redshift, 0.7, &f) == 0, label);
    TEST_ASSERT_DOUBLE_EQUAL(sham_mass_function_total(&f) / inside[i].total, 1.0, 1.0e-13, label);
    sham_mass_function_free(&f);
  }
  for (size_t i = 0; i < COUNT(outside); i++) {
    TEST_ASSERT(sham_capture_log(), "tmpfile() opens a file for the log");
    const int rc = sham_target_table_mass_function(&table, outside[i].redshift, 0.7, &f);
    const char *log = sham_captured_log();
    TEST_ASSERT(rc == -1 && strstr(log, outside[i].message) != NULL && strstr(log, path) != NULL,
                outside[i].message);
  }
  static const struct {
    double hubble;
    const char *message;
  } bad_h[] = {
      {0.0, "the simulation's h = 0 must be finite and positive"},
      {INFINITY, "the simulation's h = inf must be finite and positive"},
  };
  for (size_t i = 0; i < COUNT(bad_h); i++) {
    TEST_ASSERT(sham_capture_log(), "tmpfile() opens a file for the log");
    const int rc = sham_target_table_mass_function(&table, 1.0, bad_h[i].hubble, &f);
    const char *log = sham_captured_log();
    TEST_ASSERT(rc == -1 && strstr(log, bad_h[i].message) != NULL, bad_h[i].message);
  }
  sham_target_table_free(&table);

  /* a table from just above z = 1 to just above z = 4, which %g would print as 1 and 4 */
  static const char close[] = MADE_UP_HEADER "1.0000000074505806 9 -2\n1.0000000074505806 10 -2\n"
                                             "4.0000000298023224 9 -1\n4.0000000298023224 10 -1\n";
  TEST_ASSERT(read_table(close, &table) == 0, "the table is read");
  TEST_ASSERT(sham_capture_log(), "tmpfile() opens a file for the log");
  const int below = sham_target_table_mass_function(&table, 1.0, 0.7, &f);
  const char *log = sham_captured_log();
  TEST_ASSERT(below == -1 && strstr(log, "z = 1 is outside its redshifts, 1.0000000074505806 to "
                                         "4.0000000298023224") != NULL,
              "the three redshifts are given in full");
  sham_target_table_free(&table);
  check_memory_leaks();
  return TEST_PASS;
}

int main(void) {
  printf("%s", BLUE);
  printf("============================================================\n");
  printf("Test Suite: shared SHAM target tables\n");
  printf("============================================================\n");
  printf("%s", NC);

  init_memory_system(0);
  initialize_error_handling(LOG_LEVEL_WARNING, NULL);

  TEST_RUN(test_read);
  TEST_RUN(test_refusals);
  TEST_RUN(test_hubble);
  TEST_RUN(test_redshift);

  TEST_SUMMARY();
  return TEST_RESULT();
}
