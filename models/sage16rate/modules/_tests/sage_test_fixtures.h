/**
 * @file    sage_test_fixtures.h
 * @brief   Shared fixture boilerplate for SAGE16RATE C unit tests
 *
 * Provides the test-statistics counters required by the TEST_RUN macro plus the
 * configuration/registration fixtures that were previously copy-pasted into every
 * SAGE16RATE module test file. Include it after the standard test includes:
 *
 *   #include "modules/_tests/sage_test_fixtures.h"
 *
 * (resolved via the -Imodels/sage16rate flag set by tests/unit/run_tests.sh).
 *
 * Files that need a customised reset_config() (e.g. unit-system setup) define
 * SAGE_TEST_LOCAL_RESET_CONFIG before including this header and keep their local
 * version. Fixtures that differ between test files (e.g. per-module
 * create_test_halo() builders) stay local to those files.
 *
 * This header carries fixtures only: it must never weaken or absorb test
 * assertions.
 */

#ifndef SAGE_TEST_FIXTURES_H
#define SAGE_TEST_FIXTURES_H

#include <math.h>
#include <stdio.h>
#include <string.h>

#include "core/module_registry.h"
#include "include/globals.h"
#include "include/types.h"
#include "util/memory.h"

/* Test statistics (required for TEST_RUN macro) */
static int passed = 0;
static int failed = 0;

/* Test fixture: reset configuration state */
#ifndef SAGE_TEST_LOCAL_RESET_CONFIG
static inline void reset_config(void) { memset(&MimicConfig, 0, sizeof(MimicConfig)); }
#endif

/* Test fixture: ensure modules are registered (only once) */
static inline void ensure_modules_registered(void) {
  static int modules_registered = 0;
  if (!modules_registered) {
    register_all_modules();
    modules_registered = 1;
  }
}

/* Test fixture: set all required SAGE16RATE model parameters to standard test
 * values (SAGE defaults). Model-owned: every model package provides its own
 * parameter fixture; the core test stubs carry no model knowledge. */
static inline void set_test_model_parameters(void) {
  static const struct {
    const char *name;
    const char *value;
  } params[] = {
      /* Cosmological */
      {"GlobalBaryonFraction", "0.17"},
      /* Cooling & AGN feedback */
      {"RadioModeEfficiency", "0.01"},
      /* Star formation */
      {"SfrEfficiency", "0.02"},
      /* Stellar feedback */
      {"FeedbackReheatingEpsilon", "3.0"},
      {"FeedbackEjectionEfficiency", "0.3"},
      /* Stellar evolution */
      {"RecycleFraction", "0.43"},
      {"Yield", "0.03"},
      {"FracZleaveDisk", "0.3"},
      /* Reincorporation */
      {"ReIncorporationFactor", "1.0"},
      /* Mergers */
      {"BlackHoleGrowthRate", "0.01"},
      {"QuasarModeEfficiency", "0.001"},
      {"ThresholdMajorMerger", "0.3"},
      {"ThresholdSatDisruption", "1.0"},
      /* Disk instability */
      {"StarFormingDiskFactor", "3.0"},
  };
  const int n = (int)(sizeof(params) / sizeof(params[0]));
  for (int i = 0; i < n; i++) {
    strncpy(MimicConfig.ModelParams[i].param_name, params[i].name, MAX_STRING_LEN - 1);
    strncpy(MimicConfig.ModelParams[i].value, params[i].value, MAX_STRING_LEN - 1);
  }
  MimicConfig.NumModelParams = n;
}

/* Test fixture: read everything written to a captured log (rewound FILE*, as opened by tmpfile()
 * and handed to set_log_output()) into a static buffer, valid until the next call */
static inline const char *read_captured_log(FILE *fp) {
  static char buf[16384];
  rewind(fp);
  const size_t n = fread(buf, 1, sizeof(buf) - 1, fp);
  buf[n] = '\0';
  return buf;
}

/* State predicate: no reservoir, tracer or bulge part is negative (a NaN is refused too) */
static inline int nothing_negative(const struct GalaxyData *g) {
  return g->HotGas >= 0.0 && g->ColdGas >= 0.0 && g->EjectedGas >= 0.0 && g->StellarMass >= 0.0 &&
         g->BlackHoleMass >= 0.0 && g->ICS >= 0.0 && g->MetalsHotGas >= 0.0 &&
         g->MetalsColdGas >= 0.0 && g->MetalsEjectedGas >= 0.0 && g->MetalsStellarMass >= 0.0 &&
         g->MetalsICS >= 0.0 && g->BulgeMass >= 0.0 && g->MetalsBulgeMass >= 0.0;
}

/* State predicate: every metal tracer is at most the reservoir that carries it */
static inline int tracers_within_parents(const struct GalaxyData *g) {
  return g->MetalsHotGas <= g->HotGas && g->MetalsColdGas <= g->ColdGas &&
         g->MetalsEjectedGas <= g->EjectedGas && g->MetalsStellarMass <= g->StellarMass &&
         g->MetalsICS <= g->ICS;
}

/* State predicate: the bulge is part of the stars, in mass and in metals */
static inline int bulge_within_stars(const struct GalaxyData *g) {
  return g->BulgeMass <= g->StellarMass && g->MetalsBulgeMass <= g->MetalsStellarMass;
}

/* The six baryon reservoirs of a group's live rows (Type 3 rows are consumed), summed */
static inline double live_baryons(const struct Halo *halos, int ngal) {
  double sum = 0.0;
  for (int i = 0; i < ngal; i++) {
    const struct GalaxyData *g = halos[i].galaxy;
    if (halos[i].Type != 3) {
      sum += g->HotGas + g->ColdGas + g->EjectedGas + g->StellarMass + g->BlackHoleMass + g->ICS;
    }
  }
  return sum;
}

/* The five metal tracers of a group's live rows, summed */
static inline double live_metals(const struct Halo *halos, int ngal) {
  double sum = 0.0;
  for (int i = 0; i < ngal; i++) {
    const struct GalaxyData *g = halos[i].galaxy;
    if (halos[i].Type != 3) {
      sum += g->MetalsHotGas + g->MetalsColdGas + g->MetalsEjectedGas + g->MetalsStellarMass +
             g->MetalsICS;
    }
  }
  return sum;
}

/* Test premise: taking all the gas out by a plain subtraction of its metals' share, M - (M / G) *
 * G, leaves metals behind, whether or not the compiler fuses the multiply and the subtraction */
static inline int plain_subtraction_leaves_metals(double gas, double metals) {
  const double metallicity = metals / gas;
  const volatile double share = metallicity * gas;
  return metals - share > 0.0 && fma(-metallicity, gas, metals) > 0.0;
}

/* Test fixture: free the galaxy attached to a locally-built test halo */
static inline void free_test_halo(struct Halo *halo) {
  if (halo->galaxy != NULL) {
    myfree(halo->galaxy);
    halo->galaxy = NULL;
  }
}

#endif /* SAGE_TEST_FIXTURES_H */
