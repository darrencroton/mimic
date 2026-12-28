/**
 * @file    conservation_fixture.h
 * @brief   Group sums and a rounding-prone reservoir for the conservation unit tests
 *
 * The baryons of a group are the seven mass reservoirs of its active rows and its metals the six
 * tracers they carry; a row of Type 3 (merged or disrupted) is no longer part of the group.
 *
 * RESIDUE_GAS and RESIDUE_METALS are a reservoir whose metals M a removal of all its gas G at the
 * metallicity M / G does not empty: M - (M / G) * G rounds above zero, fused or not.
 *
 * Include after tests/framework/test_framework.h, whose TEST_ASSERT CASE_ASSERT uses.
 */

#ifndef SAGE26RATE_CONSERVATION_FIXTURE_H
#define SAGE26RATE_CONSERVATION_FIXTURE_H

#include <math.h>
#include <stdio.h>

#include "include/types.h"

#define RESIDUE_GAS 2.7
#define RESIDUE_METALS 0.37

/** @brief Assert `cond`, naming the case that failed in the failure message */
#define CASE_ASSERT(cond, name, what)                                                              \
  do {                                                                                             \
    char case_msg[256];                                                                            \
    snprintf(case_msg, sizeof(case_msg), "%s: %s", (name), (what));                                \
    TEST_ASSERT((cond), case_msg);                                                                 \
  } while (0)

/** @brief Whether removing RESIDUE_GAS at its metallicity leaves metals behind, fused or not */
static inline int residue_rounds_above_zero(void) {
  const double metallicity = RESIDUE_METALS / RESIDUE_GAS;
  const volatile double share = metallicity * RESIDUE_GAS;
  return RESIDUE_METALS - share > 0.0 && fma(-metallicity, RESIDUE_GAS, RESIDUE_METALS) > 0.0;
}

/** @brief The seven reservoirs of a group's active rows */
static inline double group_baryons(const struct Halo *halos, const int ngal) {
  double sum = 0.0;
  for (int i = 0; i < ngal; i++) {
    const struct GalaxyData *g = halos[i].galaxy;
    if (halos[i].Type != 3) {
      sum += g->HotGas + g->CGMgas + g->ColdGas + g->EjectedGas + g->StellarMass +
             g->BlackHoleMass + g->ICS;
    }
  }
  return sum;
}

/** @brief The six metal tracers of a group's active rows */
static inline double group_metals(const struct Halo *halos, const int ngal) {
  double sum = 0.0;
  for (int i = 0; i < ngal; i++) {
    const struct GalaxyData *g = halos[i].galaxy;
    if (halos[i].Type != 3) {
      sum += g->MetalsHotGas + g->MetalsCGMgas + g->MetalsColdGas + g->MetalsEjectedGas +
             g->MetalsStellarMass + g->MetalsICS;
    }
  }
  return sum;
}

/** @brief Whether no reservoir or tracer is negative and no tracer is above its parent */
static inline int tracers_within_parents(const struct GalaxyData *g) {
  const double pairs[][2] = {
      {g->HotGas, g->MetalsHotGas},           {g->CGMgas, g->MetalsCGMgas},
      {g->ColdGas, g->MetalsColdGas},         {g->EjectedGas, g->MetalsEjectedGas},
      {g->StellarMass, g->MetalsStellarMass}, {g->ICS, g->MetalsICS},
  };
  for (size_t i = 0; i < sizeof(pairs) / sizeof(pairs[0]); i++) {
    if (!(pairs[i][1] >= 0.0 && pairs[i][1] <= pairs[i][0])) {
      return 0;
    }
  }
  return 1;
}

/** @brief Whether two sums agree to 1e-12 of the expected one */
static inline int conserved(const double actual, const double expected) {
  return fabs(actual - expected) <= 1e-12 * fabs(expected);
}

#endif /* SAGE26RATE_CONSERVATION_FIXTURE_H */
