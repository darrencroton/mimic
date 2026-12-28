/**
 * @file test_unit_metallicity.c
 * @brief Unit tests for the shared metal bookkeeping of the gas reservoirs
 *
 * Validates mimic_get_metallicity (shared/metallicity.h), the safe Z = M_metals / M_gas used by
 * several physics modules. As SAGE26's get_metallicity (model_misc.c), the arithmetic is double,
 * the result is 0 unless both gas > 0 and metals > 0, and it is capped at 1.
 *
 * Test cases:
 *   - test_metallicity_table: one table of (gas, metals, expected Z) rows covering ordinary
 *     ratios (solar and multiples, large and small masses, no epsilon cutoff on tiny gas), the
 *     cap at 1 (metals above and exactly equal to gas), and every guard (zero or negative gas,
 *     zero or negative metals, both zero, both negative). Ratios are compared exactly: the
 *     expected value is the double quotient written out from the row's own inputs.
 *   - test_remove_gas: mimic_remove_gas takes the metals that go with the gas, all of them when
 *     the gas leaves entirely, and leaves nothing negative
 *   - test_remove_gas_rounding: over many reservoirs, emptied and nearly emptied, no metals stay
 *     without gas, none leave that the reservoir did not hold, and none are lost
 *   - test_add_carried_metals: mimic_add_carried_metals fills a reservoir up to its gas and returns
 *     the rest
 */

#include "../../../../tests/framework/test_framework.h"
#include "include/types.h"
#include "modules/_tests/conservation_fixture.h"
#include "shared/metallicity.h"
#include <stdio.h>

/* Test statistics (required for TEST_RUN macro) */
static int passed = 0;
static int failed = 0;

/**
 * @test    test_metallicity_table
 * @brief   Z = metals / gas for gas > 0 and metals > 0, capped at 1; otherwise exactly 0
 *
 * A row's name is the failure message, so a failing row identifies itself.
 */
int test_metallicity_table(void) {
  static const struct {
    const char *name;
    double gas;
    double metals;
    double expected;
  } rows[] = {
      /* Ordinary ratios */
      {"2 in 100 is solar, Z = 0.02", 100.0, 2.0, 2.0 / 100.0},
      {"0.2 in 100 is a tenth of solar", 100.0, 0.2, 0.2 / 100.0},
      {"10 in 100 is five times solar", 100.0, 10.0, 10.0 / 100.0},
      {"6 in 100 is three times solar", 100.0, 6.0, 6.0 / 100.0},
      {"small but valid gas mass", 0.01, 0.0001, 0.0001 / 0.01},
      {"very large masses", 1e10, 1e8, 1e8 / 1e10},
      {"very small masses", 1e-8, 1e-10, 1e-10 / 1e-8},
      {"tiny gas above 1e-10 computes a ratio", 1.1e-10, 1e-12, 1e-12 / 1.1e-10},
      {"tiny gas below 1e-10 has no epsilon cutoff", 0.9e-10, 1e-12, 1e-12 / 0.9e-10},
      {"very small metals give a small Z, not 0", 100.0, 1e-12, 1e-12 / 100.0},
      {"a binary fraction is exact", 4.0, 2.0, 0.5},
      {"a non-terminating ratio is the rounded quotient", 3.0, 1.0, 1.0 / 3.0},
      /* The cap at 1 */
      {"metals above gas cap at 1", 10.0, 20.0, 1.0},
      {"metals exactly equal to gas give 1", 20.0, 20.0, 1.0},
      {"tiny gas with larger metals caps at 1", 1e-12, 1.0, 1.0},
      /* Guards: gas <= 0 or metals <= 0 returns exactly 0 */
      {"zero gas", 0.0, 5.0, 0.0},
      {"negative gas", -1.0, 1.0, 0.0},
      {"zero metals (primordial gas)", 100.0, 0.0, 0.0},
      {"negative metals never give a negative Z", 100.0, -1.0, 0.0},
      {"zero gas and zero metals", 0.0, 0.0, 0.0},
      {"negative gas and negative metals do not divide to +Z", -1.0, -1.0, 0.0},
  };

  for (size_t i = 0; i < sizeof(rows) / sizeof(rows[0]); i++) {
    const double Z = mimic_get_metallicity(rows[i].gas, rows[i].metals);
    TEST_ASSERT(Z == rows[i].expected, rows[i].name);
  }

  return TEST_PASS;
}

/**
 * @test    test_remove_gas
 * @brief   Gas leaves with its share of the metals, and an emptied reservoir holds neither
 *
 * The first rows are binary fractions, so exact. 0.19 in 0.3 is a pair whose metals a plain
 * subtraction of (M / G) * G leaves below zero, RESIDUE_METALS in RESIDUE_GAS one it leaves above.
 */
int test_remove_gas(void) {
  static const struct {
    const char *name;
    double gas, metals, amount;
    double gas_left, metals_left, removed;
  } rows[] = {
      {"half the gas takes half the metals", 4.0, 1.0, 2.0, 2.0, 0.5, 0.5},
      {"nothing removed changes nothing", 4.0, 1.0, 0.0, 4.0, 1.0, 0.0},
      {"all the gas takes metals that would round below zero", 0.3, 0.19, 0.3, 0.0, 0.0, 0.19},
      {"all the gas takes metals that would round above zero", RESIDUE_GAS, RESIDUE_METALS,
       RESIDUE_GAS, 0.0, 0.0, RESIDUE_METALS},
      {"an amount that rounds above the gas empties it", 0.3, 0.19, 0x1.3333333333334p-2, 0.0, 0.0,
       0.19},
      {"metal-free gas takes no metals", 4.0, 0.0, 4.0, 0.0, 0.0, 0.0},
      {"part of the gas takes no more metals than gas", 2.0, 3.0, 1.0, 1.0, 2.0, 1.0},
      {"all the gas takes the metals beyond it too", 1.0, 3.0, 1.0, 0.0, 0.0, 3.0},
      {"all the gas takes metals whose metallicity underflows", 1.0e10, 1.0e-320, 1.0e10, 0.0, 0.0,
       1.0e-320},
      {"negative metals do not leave, and are set to zero", 4.0, -1.0, 2.0, 2.0, 0.0, 0.0},
      {"an empty reservoir gives nothing", 0.0, 0.0, 0.0, 0.0, 0.0, 0.0},
  };

  const double metallicity = 0.19 / 0.3;
  const volatile double share = metallicity * 0.3;
  TEST_ASSERT(0.19 - share < 0.0 && fma(-metallicity, 0.3, 0.19) < 0.0,
              "a plain subtraction must round below zero, fused or not");
  TEST_ASSERT(residue_rounds_above_zero(),
              "a plain subtraction must round above zero, fused or not");
  TEST_ASSERT(mimic_get_metallicity(1.0e10, 1.0e-320) == 0.0, "the metallicity must underflow");

  for (size_t i = 0; i < sizeof(rows) / sizeof(rows[0]); i++) {
    double gas = rows[i].gas;
    double metals = rows[i].metals;
    const double removed = mimic_remove_gas(&gas, &metals, rows[i].amount);
    TEST_ASSERT(gas == rows[i].gas_left && metals == rows[i].metals_left &&
                    removed == rows[i].removed,
                rows[i].name);
  }

  return TEST_PASS;
}

/**
 * @test    test_remove_gas_rounding
 * @brief   The bounds hold whatever the rounding, for amounts at and just below the whole gas
 */
int test_remove_gas_rounding(void) {
  for (int n = 1; n <= 1000; n++) {
    const double gas_before = 0.1 * n;
    const double metals_before = gas_before * (0.001 * ((n * 37) % 1000));
    const double amounts[] = {gas_before, nextafter(gas_before, 0.0), gas_before * (1.0 - 1.0e-12),
                              0.37 * gas_before};
    for (int k = 0; k < 4; k++) {
      double gas = gas_before, metals = metals_before;
      const double removed = mimic_remove_gas(&gas, &metals, amounts[k]);
      TEST_ASSERT(gas >= 0.0 && metals >= 0.0, "nothing negative is left");
      TEST_ASSERT(gas > 0.0 || metals == 0.0, "no metals are left without gas");
      TEST_ASSERT(removed <= metals_before, "no more metals leave than were there");
      TEST_ASSERT(conserved(removed + metals, metals_before), "no metals are lost");
    }
  }
  return TEST_PASS;
}

/**
 * @test    test_add_carried_metals
 * @brief   New metals are added up to the metal-free gas, and the rest is returned
 *
 * The rows are binary fractions, so exact. The loop then fills reservoirs of decimal masses with
 * amounts at and just below their metal-free gas, where the sum rounds, and finds no tracer above
 * its gas.
 */
int test_add_carried_metals(void) {
  static const struct {
    const char *name;
    double gas, metals, amount;
    double metals_after, returned;
  } rows[] = {
      {"room for all", 4.0, 1.0, 2.0, 3.0, 0.0},
      {"room for exactly all", 4.0, 1.0, 3.0, 4.0, 0.0},
      {"room for part", 4.0, 3.0, 2.5, 4.0, 1.5},
      {"gas that is all metals", 4.0, 4.0, 0.5, 4.0, 0.5},
      {"no gas", 0.0, 0.0, 0.5, 0.0, 0.5},
      {"metals above the gas are left as they are", 1.0, 2.0, 0.5, 2.0, 0.5},
      {"nothing to add", 4.0, 1.0, 0.0, 1.0, 0.0},
  };

  for (size_t i = 0; i < sizeof(rows) / sizeof(rows[0]); i++) {
    double metals = rows[i].metals;
    const double returned = mimic_add_carried_metals(rows[i].gas, &metals, rows[i].amount);
    TEST_ASSERT(metals == rows[i].metals_after && returned == rows[i].returned, rows[i].name);
  }

  for (int n = 1; n <= 1000; n++) {
    const double gas = 0.1 * n;
    const double start = gas * (0.001 * ((n * 37) % 1000));
    double metals = start;
    mimic_add_carried_metals(gas, &metals, gas - start);
    TEST_ASSERT(metals <= gas, "metals filled to the gas must not exceed it");
    metals = start;
    mimic_add_carried_metals(gas, &metals, nextafter(gas - start, 0.0));
    TEST_ASSERT(metals <= gas, "metals filled to just below the gas must not exceed it");
  }

  return TEST_PASS;
}

int main(void) {
  printf("============================================================\n");
  printf("UNIT TEST: Metallicity Calculations\n");
  printf("============================================================\n");

  TEST_RUN(test_metallicity_table);
  TEST_RUN(test_remove_gas);
  TEST_RUN(test_remove_gas_rounding);
  TEST_RUN(test_add_carried_metals);

  TEST_SUMMARY();

  return TEST_RESULT();
}
