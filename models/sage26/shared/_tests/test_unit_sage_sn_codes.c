/**
 * @file    test_unit_sage_sn_codes.c
 * @brief   Unit tests of the supernova code derivation and its validator
 *          (shared/sage_sf_feedback_physics.h: mimic_sage_derive_sn_codes)
 *
 * The derivation forms SAGE26's EnergySNcode = EnergySN / UnitEnergy_in_cgs * Hubble_h and
 * EtaSNcode = EtaSN * (UnitMass_in_g / SOLAR_MASS) / Hubble_h from the EnergySN and EtaSN
 * parameters. The expectations are those two expressions written here, with SAGE26's values
 * 1.0e51 and 5.0e-3 as literals, compared bit for bit.
 *
 * - test_codes_bit_identical: at SAGE26's values, in two unit systems, both codes equal the
 *   expressions written out with 1.0e51 and 5.0e-3 as SAGE26 forms them, bit for bit;
 * - test_codes_follow_parameters: other values give other codes, equal to the expressions
 *   written out with those values (a derivation that ignored a parameter would fail);
 * - test_refusals_name_parameter_and_value: a value that is zero, negative, NaN or infinite is
 *   refused, the one message names the parameter and the value, and the outputs stay unwritten.
 */

#include "../../../../tests/framework/test_framework.h"
#include "include/types.h"
#include "shared/sage_sf_feedback_physics.h"
#include "util/error.h"

#include <math.h>
#include <stdio.h>
#include <string.h>

/* Test statistics (required for TEST_RUN macro) */
static int passed = 0;
static int failed = 0;

/** @brief SAGE26's EnergySN [erg] and EtaSN, as the run files carry them */
#define SAGE26_ENERGY_SN 1.0e51
#define SAGE26_ETA_SN 5.0e-3

/** @brief The unit systems the derivation is checked in: Mpc/h, km/s and 1e10 Msun/h, and one
 *         with different units and h */
static const struct {
  double unit_energy_in_cgs;
  double unit_mass_in_g;
  double hubble_h;
} UNITS[] = {
    {1.989e43 * 3.08568e24 * 3.08568e24 / (3.08568e19 * 3.08568e19), 1.989e43, 0.73},
    {2.5e53, 1.0e44, 0.6774},
};

static int same_bits(const double a, const double b) { return memcmp(&a, &b, sizeof(double)) == 0; }

/**
 * @test    test_codes_bit_identical
 * @brief   At SAGE26's EnergySN and EtaSN both codes are bit for bit the expressions formed from
 * those values
 */
int test_codes_bit_identical(void) {
  for (size_t u = 0; u < sizeof(UNITS) / sizeof(UNITS[0]); u++) {
    double energy_code = 0.0;
    double eta_code = 0.0;
    TEST_ASSERT(mimic_sage_derive_sn_codes("test", SAGE26_ENERGY_SN, SAGE26_ETA_SN,
                                           UNITS[u].unit_energy_in_cgs, UNITS[u].unit_mass_in_g,
                                           UNITS[u].hubble_h, &energy_code, &eta_code) == 0,
                "SAGE26's values are accepted");
    const double energy_expected = 1.0e51 / UNITS[u].unit_energy_in_cgs * UNITS[u].hubble_h;
    const double eta_expected = 5.0e-3 * (UNITS[u].unit_mass_in_g / 1.989e33) / UNITS[u].hubble_h;
    TEST_ASSERT(same_bits(energy_code, energy_expected), "EnergySNcode is bit-identical");
    TEST_ASSERT(same_bits(eta_code, eta_expected), "EtaSNcode is bit-identical");
  }
  return TEST_PASS;
}

/**
 * @test    test_codes_follow_parameters
 * @brief   Another EnergySN or EtaSN gives another code, the written-out expression's value
 */
int test_codes_follow_parameters(void) {
  double base_energy = 0.0, base_eta = 0.0;
  TEST_ASSERT(mimic_sage_derive_sn_codes("test", SAGE26_ENERGY_SN, SAGE26_ETA_SN,
                                         UNITS[0].unit_energy_in_cgs, UNITS[0].unit_mass_in_g,
                                         UNITS[0].hubble_h, &base_energy, &base_eta) == 0,
              "SAGE26's values are accepted");
  double energy_code = 0.0, eta_code = 0.0;
  TEST_ASSERT(mimic_sage_derive_sn_codes("test", 2.5e51, 1.25e-2, UNITS[0].unit_energy_in_cgs,
                                         UNITS[0].unit_mass_in_g, UNITS[0].hubble_h, &energy_code,
                                         &eta_code) == 0,
              "other positive values are accepted");
  TEST_ASSERT(energy_code != base_energy && eta_code != base_eta,
              "other parameters give other codes");
  TEST_ASSERT(same_bits(energy_code, 2.5e51 / UNITS[0].unit_energy_in_cgs * UNITS[0].hubble_h),
              "EnergySNcode follows EnergySN");
  TEST_ASSERT(
      same_bits(eta_code, 1.25e-2 * (UNITS[0].unit_mass_in_g / 1.989e33) / UNITS[0].hubble_h),
      "EtaSNcode follows EtaSN");
  return TEST_PASS;
}

/**
 * @test    test_refusals_name_parameter_and_value
 * @brief   A zero, negative, NaN or infinite EnergySN or EtaSN is refused with a message naming
 *          the parameter and the value, and the codes are not written
 */
int test_refusals_name_parameter_and_value(void) {
  static const double bad[] = {0.0, -1.0e51, NAN, INFINITY, -INFINITY};
  for (int which = 0; which < 2; which++) {
    for (size_t i = 0; i < sizeof(bad) / sizeof(bad[0]); i++) {
      const double energy_sn = which == 0 ? bad[i] : SAGE26_ENERGY_SN;
      const double eta_sn = which == 1 ? bad[i] : SAGE26_ETA_SN;
      const char *name = which == 0 ? "EnergySN" : "EtaSN";
      double energy_code = -7.0, eta_code = -7.0;
      char expected[96];
      char log[2048] = "";

      FILE *capture = tmpfile();
      TEST_ASSERT(capture != NULL, "a log capture file");
      FILE *old_out = set_log_output(capture);
      const int status = mimic_sage_derive_sn_codes(
          "test_module", energy_sn, eta_sn, UNITS[0].unit_energy_in_cgs, UNITS[0].unit_mass_in_g,
          UNITS[0].hubble_h, &energy_code, &eta_code);
      set_log_output(old_out);
      rewind(capture);
      const size_t n = fread(log, 1, sizeof(log) - 1, capture);
      log[n] = '\0';
      fclose(capture);

      snprintf(expected, sizeof(expected), "%s = %g", name, which == 0 ? energy_sn : eta_sn);
      TEST_ASSERT(status != 0, "a value that is not finite and positive is refused");
      TEST_ASSERT(strstr(log, expected) != NULL, "the message names the parameter and the value");
      TEST_ASSERT(strstr(log, "test_module") != NULL, "the message names the module");
      TEST_ASSERT(energy_code == -7.0 && eta_code == -7.0, "the outputs are not written");
    }
  }
  return TEST_PASS;
}

int main(void) {
  printf("============================================================\n");
  printf("UNIT TEST: Supernova code derivation (sage_sf_feedback_physics.h)\n");
  printf("============================================================\n");

  initialize_error_handling(LOG_LEVEL_WARNING, NULL);

  TEST_RUN(test_codes_bit_identical);
  TEST_RUN(test_codes_follow_parameters);
  TEST_RUN(test_refusals_name_parameter_and_value);

  TEST_SUMMARY();
  return TEST_RESULT();
}
