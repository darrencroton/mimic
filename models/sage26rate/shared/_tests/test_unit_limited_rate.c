/**
 * @file test_unit_limited_rate.c
 * @brief Unit tests for limited_rate (shared/limited_rate.h)
 *
 * limited_rate(demand, content, time) = demand / (content + demand * time), and 0 without a demand.
 * Expected values are worked out by hand.
 *
 * Test cases:
 *   - test_hand_worked_values: rows of (demand, content, time), with and without a demand
 *   - test_large_content_gives_the_demand: the flux, coefficient * content, tends to the demand
 *   - test_empty_content_drains_on_time: the coefficient tends to 1 / time
 *   - test_never_exceeds_one_over_time: over a grid of decades the coefficient is finite, positive
 *     and at most 1 / time, and falls as the content grows
 */

#include "../../../../tests/framework/test_framework.h"
#include "shared/limited_rate.h"

#include <math.h>
#include <stdio.h>

/* Test statistics (required for TEST_RUN macro) */
static int passed = 0;
static int failed = 0;

int test_hand_worked_values(void) {
  static const struct {
    const char *name;
    double demand, content, time;
    double expected;
  } rows[] = {
      {"2 / (4 + 2 * 3)", 2.0, 4.0, 3.0, 0.2},
      {"2 / (3 + 2 * 0.5)", 2.0, 3.0, 0.5, 0.5},
      {"10 / (30 + 10 * 5)", 10.0, 30.0, 5.0, 0.125},
      {"no demand on a full reservoir", 0.0, 4.0, 3.0, 0.0},
      {"no demand on an empty reservoir", 0.0, 0.0, 3.0, 0.0},
      {"a negative demand is none", -2.0, 4.0, 3.0, 0.0},
  };
  for (size_t i = 0; i < sizeof(rows) / sizeof(rows[0]); i++) {
    const double rate = limited_rate(rows[i].demand, rows[i].content, rows[i].time);
    TEST_ASSERT(fabs(rate - rows[i].expected) <= 1e-15, rows[i].name);
  }
  return TEST_PASS;
}

/* With demand * time = 6, a content of 6e3, 6e6 and 6e9 gives a flux 1/1001, 1/(1e6 + 1) and
 * 1/(1e9 + 1) below the demand, in relative terms. */
int test_large_content_gives_the_demand(void) {
  const double demand = 2.0;
  const double time = 3.0;
  const double contents[] = {6.0e3, 6.0e6, 6.0e9};
  const double shortfalls[] = {1.0 / 1001.0, 1.0 / 1000001.0, 1.0 / 1000000001.0};
  for (size_t i = 0; i < sizeof(contents) / sizeof(contents[0]); i++) {
    const double flux = limited_rate(demand, contents[i], time) * contents[i];
    TEST_ASSERT(fabs((demand - flux) / demand - shortfalls[i]) <= 1e-15,
                "the flux should approach the demand as the content grows");
  }
  return TEST_PASS;
}

/* 1 / time is 0.25; a content of 8e-3, 8e-6 and 8e-9 against demand * time = 8 divides it by
 * 1.001, 1.000001 and 1.000000001. */
int test_empty_content_drains_on_time(void) {
  const double demand = 2.0;
  const double time = 4.0;
  TEST_ASSERT(limited_rate(demand, 0.0, time) == 0.25, "an empty reservoir gives 1 / time");
  const double contents[] = {8.0e-3, 8.0e-6, 8.0e-9};
  const double divisors[] = {1.001, 1.000001, 1.000000001};
  for (size_t i = 0; i < sizeof(contents) / sizeof(contents[0]); i++) {
    TEST_ASSERT(fabs(limited_rate(demand, contents[i], time) - 0.25 / divisors[i]) <= 1e-15,
                "the coefficient should approach 1 / time as the content falls");
  }
  return TEST_PASS;
}

/* The bound allows two rounding steps, those of the division and of demand * time. */
int test_never_exceeds_one_over_time(void) {
  for (int d = -30; d <= 12; d += 3) {
    for (int t = -6; t <= 3; t++) {
      const double demand = pow(10.0, d);
      const double time = pow(10.0, t);
      const double bound = (1.0 / time) * (1.0 + 0x1p-51);
      double previous = limited_rate(demand, 0.0, time);
      TEST_ASSERT(isfinite(previous) && previous > 0.0 && previous <= bound,
                  "an empty reservoir's coefficient should be 1 / time at most");
      for (int c = -30; c <= 6; c += 2) {
        const double rate = limited_rate(demand, pow(10.0, c), time);
        TEST_ASSERT(isfinite(rate) && rate > 0.0 && rate <= bound,
                    "the coefficient should be finite, positive and 1 / time at most");
        TEST_ASSERT(rate <= previous, "the coefficient should not rise with the content");
        previous = rate;
      }
    }
  }
  return TEST_PASS;
}

int main(void) {
  printf("============================================================\n");
  printf("UNIT TEST: Limited Rate\n");
  printf("============================================================\n");

  TEST_RUN(test_hand_worked_values);
  TEST_RUN(test_large_content_gives_the_demand);
  TEST_RUN(test_empty_content_drains_on_time);
  TEST_RUN(test_never_exceeds_one_over_time);

  TEST_SUMMARY();

  return TEST_RESULT();
}
