/**
 * @file test_unit_limited_rate.c
 * @brief Unit tests for limited_rate (shared/limited_rate.h)
 *
 * limited_rate(demand, content, time) is 0 without a demand, 1 / time when demand * time >= content
 * and demand / content otherwise. Expected values are worked out by hand.
 *
 * Test cases:
 *   - test_hand_worked_values: no demand, an empty reservoir, both sides of the limit and the limit
 *     itself
 *   - test_continuous_at_the_limit: the coefficient closes on 1 / time as the content falls to
 *     demand * time or the demand rises to content / time, and stays there beyond
 *   - test_flux_is_the_smaller_of_demand_and_supply: coefficient * content is
 *     min(demand, content / time)
 *   - test_never_exceeds_one_over_time: over a grid of decades the coefficient is finite, positive
 *     and at most 1 / time, and does not rise as the content grows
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
      {"above the limit, 2 * 3 < 8: 2 / 8", 2.0, 8.0, 3.0, 0.25},
      {"far above the limit: 2 / 8e6", 2.0, 8.0e6, 3.0, 2.5e-7},
      {"at the limit, 2 * 4 = 8: 1 / 4", 2.0, 8.0, 4.0, 0.25},
      {"below the limit, 2 * 4 > 3: 1 / 4", 2.0, 3.0, 4.0, 0.25},
      {"an empty reservoir: 1 / 4", 2.0, 0.0, 4.0, 0.25},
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

/* A demand of 2 on a time of 4 meets its limit at a content of 8, where the coefficient is 0.25. A
 * content larger by a fraction s gives 0.25 / (1 + s), and a demand smaller by s gives
 * 0.25 * (1 - s); on the other side the coefficient is 0.25 exactly. */
int test_continuous_at_the_limit(void) {
  const double steps[] = {1.0e-3, 1.0e-6, 1.0e-9, 1.0e-12};
  TEST_ASSERT(limited_rate(2.0, 8.0, 4.0) == 0.25, "the limit itself gives 1 / time");
  for (size_t i = 0; i < sizeof(steps) / sizeof(steps[0]); i++) {
    const double s = steps[i];
    TEST_ASSERT(fabs(limited_rate(2.0, 8.0 * (1.0 + s), 4.0) - 0.25 / (1.0 + s)) <= 1e-15,
                "the coefficient should close on 1 / time as the content falls to the limit");
    TEST_ASSERT(fabs(limited_rate(2.0 * (1.0 - s), 8.0, 4.0) - 0.25 * (1.0 - s)) <= 1e-15,
                "the coefficient should close on 1 / time as the demand rises to the limit");
    TEST_ASSERT(limited_rate(2.0, 8.0 * (1.0 - s), 4.0) == 0.25,
                "a smaller content should drain on time");
    TEST_ASSERT(limited_rate(2.0 * (1.0 + s), 8.0, 4.0) == 0.25,
                "a larger demand should drain on time");
  }
  return TEST_PASS;
}

/* A demand of 2 on a time of 4: a content above 8 gives the demand, one below gives content / 4 */
int test_flux_is_the_smaller_of_demand_and_supply(void) {
  static const struct {
    double content, flux;
  } rows[] = {{8.0e9, 2.0}, {80.0, 2.0}, {9.0, 2.0},       {8.0, 2.0},
              {6.0, 1.5},   {1.0, 0.25}, {4.0e-9, 1.0e-9}, {0.0, 0.0}};
  for (size_t i = 0; i < sizeof(rows) / sizeof(rows[0]); i++) {
    const double flux = limited_rate(2.0, rows[i].content, 4.0) * rows[i].content;
    TEST_ASSERT(fabs(flux - rows[i].flux) <= 1e-15 * rows[i].flux,
                "the flux should be min(demand, content / time)");
  }
  return TEST_PASS;
}

/* The bound allows two rounding steps, those of demand * time and of the division. */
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
  TEST_RUN(test_continuous_at_the_limit);
  TEST_RUN(test_flux_is_the_smaller_of_demand_and_supply);
  TEST_RUN(test_never_exceeds_one_over_time);

  TEST_SUMMARY();

  return TEST_RESULT();
}
