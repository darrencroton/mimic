/**
 * @file    test_unit_sage26rate_stripping.c
 * @brief   Unit tests for the stripping rate law
 *
 * The law is called directly and every coefficient is compared with a value worked out by hand
 * from the law: (E / t_dyn) / (Hot + CGM + E), with E the satellite's seven reservoirs less
 * f_b * Mvir and t_dyn = Rvir / Vvir, on both of the satellite's diffuse reservoirs and into the
 * one the central's Regime names. GlobalBaryonFraction is 0.17.
 *
 * Test cases:
 *   - test_law_values: for each Regime of the central, an excess smaller than, equal to and larger
 *     than the diffuse gas, no excess, an unset HaloBaryonFraction, gas in both reservoirs, in one
 *     and in neither, and the rows the law leaves alone; the central's reservoir its Regime does
 *     not name gets exactly 0
 *   - test_every_reservoir_counts: each of the seven reservoirs enters the excess
 *   - test_coefficients_are_finite: every kind of degenerate row gives finite coefficients of at
 *     least 0
 */

#include "../../../../tests/framework/test_framework.h"
#include "core/module_interface.h"
#include "core/module_registry.h"
#include "include/globals.h"
#include "include/types.h"
#include "module_system/generated/rate_contracts.h"
#include "util/error.h"
#include "util/memory.h"

#include <math.h>
#include <stdio.h>
#include <string.h>

/* Shared sage26rate test fixture boilerplate (counters, config reset, parameters) */
#include "modules/_tests/conservation_fixture.h"
#include "modules/_tests/sage_test_fixtures.h"

extern int sage26rate_stripping_init(void);
extern int sage26rate_stripping_rates(const struct RateContext *ctx, const struct Halo *halo,
                                      double *coefficients);

#define HOT_TO_HOT SAGE26RATE_STRIPPING_TRANSFER_HOT_TO_HOT
#define HOT_TO_CGM SAGE26RATE_STRIPPING_TRANSFER_HOT_TO_CGM
#define CGM_TO_HOT SAGE26RATE_STRIPPING_TRANSFER_CGM_TO_HOT
#define CGM_TO_CGM SAGE26RATE_STRIPPING_TRANSFER_CGM_TO_CGM

static int init_law(void) {
  reset_config();
  set_test_model_parameters(); /* GlobalBaryonFraction 0.17 */
  return sage26rate_stripping_init();
}

/** The law on one row of a group whose central has @p central_regime */
static int strip(const int central_regime, const struct Halo *halo, double *c) {
  struct GalaxyData central_galaxy = {0};
  central_galaxy.Regime = central_regime;
  const struct Halo central = {.Type = 0, .galaxy = &central_galaxy};
  const struct RateContext ctx = {.central = &central};
  memset(c, 0, SAGE26RATE_STRIPPING_NUM_TRANSFERS * sizeof(double));
  return sage26rate_stripping_rates(&ctx, halo, c);
}

int test_law_values(void) {
  /* Beside its diffuse gas every satellite holds 2 cold, 1 ejected, 5 in stars, 0.25 in the black
   * hole and 0.75 in ICS: 9 in all. t_dyn = 0.5 / 1 unless a row says otherwise. */
  static const struct {
    const char *name;
    int type;
    double dt, mvir, rvir, vvir, baryon_fraction, hot, cgm;
    double expected;
  } rows[] = {
      {"E = 13 - 0.1 * 100 = 3: 6 / (4 + 3)", 1, 0.2, 100.0, 0.5, 1.0, 0.1, 3.0, 1.0, 6.0 / 7.0},
      {"E = 13 - 0.1 * 90 = 4, the diffuse gas: 8 / (4 + 4), half of (E / t_dyn) / 4", 1, 0.2, 90.0,
       0.5, 1.0, 0.1, 3.0, 1.0, 1.0},
      {"E = 13 - 0.1 * 50 = 8: 16 / (4 + 8)", 1, 0.2, 50.0, 0.5, 1.0, 0.1, 3.0, 1.0, 4.0 / 3.0},
      {"t_dyn = 0.5 / 2, E = 3: 12 / (4 + 3)", 1, 0.2, 100.0, 0.5, 2.0, 0.1, 3.0, 1.0, 12.0 / 7.0},
      {"E = 13 - 0.1 * 200 below 0", 1, 0.2, 200.0, 0.5, 1.0, 0.1, 3.0, 1.0, 0.0},
      {"unset fraction, E = 13 - 0.17 * 50 = 4.5: 9 / (4 + 4.5)", 1, 0.2, 50.0, 0.5, 1.0, -1.0, 3.0,
       1.0, 18.0 / 17.0},
      {"unset fraction, E = 13 - 0.17 * 100 below 0", 1, 0.2, 100.0, 0.5, 1.0, -1.0, 3.0, 1.0, 0.0},
      {"a fraction of 0 is used, E = 13: 26 / (4 + 13)", 1, 0.2, 50.0, 0.5, 1.0, 0.0, 3.0, 1.0,
       26.0 / 17.0},
      {"hot gas alone, E = 3: 6 / (4 + 3)", 1, 0.2, 100.0, 0.5, 1.0, 0.1, 4.0, 0.0, 6.0 / 7.0},
      {"CGM alone, E = 3: 6 / (4 + 3)", 1, 0.2, 100.0, 0.5, 1.0, 0.1, 0.0, 4.0, 6.0 / 7.0},
      {"no diffuse gas, E = 9 - 0.1 * 20: 1 / t_dyn", 1, 0.2, 20.0, 0.5, 1.0, 0.1, 0.0, 0.0, 2.0},
      {"no halo mass, E = 13: 26 / (4 + 13)", 1, 0.2, 0.0, 0.5, 1.0, 0.1, 3.0, 1.0, 26.0 / 17.0},
      {"no radius", 1, 0.2, 100.0, 0.0, 1.0, 0.1, 3.0, 1.0, 0.0},
      {"no velocity", 1, 0.2, 100.0, 0.5, 0.0, 0.1, 3.0, 1.0, 0.0},
      {"a central is not stripped", 0, 0.2, 100.0, 0.5, 1.0, 0.1, 3.0, 1.0, 0.0},
      {"an orphan is not stripped", 2, 0.2, 0.0, 0.5, 1.0, 0.1, 3.0, 1.0, 0.0},
  };
  /* -1 is the Regime of a galaxy no module has classified: its diffuse gas is the hot gas */
  static const int regimes[] = {0, 1, -1};
  TEST_ASSERT(init_law() == 0, "init should succeed");

  for (size_t i = 0; i < sizeof(rows) / sizeof(rows[0]); i++) {
    for (size_t r = 0; r < sizeof(regimes) / sizeof(regimes[0]); r++) {
      struct GalaxyData galaxy = {0};
      /* The opposite of the central's, so that a law reading the satellite's own would fail */
      galaxy.Regime = regimes[r] == 0;
      galaxy.HaloBaryonFraction = rows[i].baryon_fraction;
      galaxy.HotGas = rows[i].hot;
      galaxy.CGMgas = rows[i].cgm;
      galaxy.ColdGas = 2.0;
      galaxy.EjectedGas = 1.0;
      galaxy.StellarMass = 5.0;
      galaxy.BlackHoleMass = 0.25;
      galaxy.ICS = 0.75;
      const struct Halo halo = {.Type = rows[i].type,
                                .dT = rows[i].dt,
                                .Mvir = rows[i].mvir,
                                .Rvir = rows[i].rvir,
                                .Vvir = rows[i].vvir,
                                .galaxy = &galaxy};
      double c[SAGE26RATE_STRIPPING_NUM_TRANSFERS];
      TEST_ASSERT(strip(regimes[r], &halo, c) == 0, "the law should succeed");

      const int cgm = regimes[r] == 0;
      CASE_ASSERT(fabs(c[cgm ? HOT_TO_CGM : HOT_TO_HOT] - rows[i].expected) <= 1e-14, rows[i].name,
                  "the rate on the hot gas");
      CASE_ASSERT(fabs(c[cgm ? CGM_TO_CGM : CGM_TO_HOT] - rows[i].expected) <= 1e-14, rows[i].name,
                  "the rate on the CGM");
      CASE_ASSERT(c[cgm ? HOT_TO_HOT : HOT_TO_CGM] == 0.0 &&
                      c[cgm ? CGM_TO_HOT : CGM_TO_CGM] == 0.0,
                  rows[i].name, "nothing goes where the central's Regime does not point");
    }
  }
  return TEST_PASS;
}

/* 1 of hot gas and 10 of halo at a fraction of 0.1 leave no excess, so 3 more in any reservoir is
 * the excess, with t_dyn = 0.5: 6 / (1 + 3) = 1.5, or 6 / (4 + 3) in the hot gas or the CGM, which
 * are the diffuse gas too. */
int test_every_reservoir_counts(void) {
  TEST_ASSERT(init_law() == 0, "init should succeed");
  static const char *names[] = {"no excess to start with", "ColdGas", "EjectedGas", "Stars",
                                "BlackHoleMass",           "ICS",     "HotGas",     "CGMgas"};
  static const double expected[] = {0.0, 1.5, 1.5, 1.5, 1.5, 1.5, 6.0 / 7.0, 6.0 / 7.0};
  for (int i = 0; i < 8; i++) {
    struct GalaxyData galaxy = {0};
    galaxy.HaloBaryonFraction = 0.1;
    galaxy.HotGas = 1.0;
    double *const reservoirs[] = {NULL,
                                  &galaxy.ColdGas,
                                  &galaxy.EjectedGas,
                                  &galaxy.StellarMass,
                                  &galaxy.BlackHoleMass,
                                  &galaxy.ICS,
                                  &galaxy.HotGas,
                                  &galaxy.CGMgas};
    if (reservoirs[i] != NULL) {
      *reservoirs[i] += 3.0;
    }
    const struct Halo halo = {
        .Type = 1, .dT = 0.2, .Mvir = 10.0, .Rvir = 0.5, .Vvir = 1.0, .galaxy = &galaxy};
    double c[SAGE26RATE_STRIPPING_NUM_TRANSFERS];
    TEST_ASSERT(strip(1, &halo, c) == 0, "the law should succeed");
    TEST_ASSERT(fabs(c[HOT_TO_HOT] - expected[i]) <= 1e-14, names[i]);
  }
  return TEST_PASS;
}

int test_coefficients_are_finite(void) {
  const double halo_values[][3] = {/* Mvir, Rvir, Vvir */
                                   {100.0, 0.5, 200.0},
                                   {0.0, 0.5, 200.0},
                                   {100.0, 0.0, 200.0},
                                   {100.0, 0.5, 0.0},
                                   {0.0, 0.0, 0.0}};
  const double contents[] = {0.0, 1.0e-30, 4.0};
  const double stars[] = {0.0, 50.0};
  const double intervals[] = {0.5, 0.0, -1.0};
  TEST_ASSERT(init_law() == 0, "init should succeed");

  for (int n = 0; n < 3 * 3 * 3 * 5 * 2 * 2; n++) {
    const double *h = halo_values[(n / 27) % 5];
    struct GalaxyData galaxy = {0};
    galaxy.HaloBaryonFraction = 0.1;
    galaxy.HotGas = contents[(n / 9) % 3];
    galaxy.CGMgas = contents[(n / 9) % 3];
    galaxy.StellarMass = stars[(n / 135) % 2];
    const struct Halo halo = {.Type = n % 3,
                              .dT = intervals[(n / 3) % 3],
                              .Mvir = h[0],
                              .Rvir = h[1],
                              .Vvir = h[2],
                              .galaxy = &galaxy};
    double c[SAGE26RATE_STRIPPING_NUM_TRANSFERS];
    TEST_ASSERT(strip(n / 270, &halo, c) == 0, "the law should succeed");
    for (int i = 0; i < SAGE26RATE_STRIPPING_NUM_TRANSFERS; i++) {
      TEST_ASSERT(isfinite(c[i]) && c[i] >= 0.0, "coefficients must be finite and >= 0");
    }
  }
  return TEST_PASS;
}

int main(void) {
  initialize_error_handling(LOG_LEVEL_WARNING, NULL);
  printf("============================================================\n");
  printf("UNIT TEST: Stripping Rate Law\n");
  printf("============================================================\n");

  TEST_RUN(test_law_values);
  TEST_RUN(test_every_reservoir_counts);
  TEST_RUN(test_coefficients_are_finite);

  TEST_SUMMARY();

  return TEST_RESULT();
}
