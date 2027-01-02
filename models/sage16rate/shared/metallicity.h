/**
 * @file metallicity.h
 * @brief Metal bookkeeping of the gas reservoirs, shared by the physics modules
 *
 * The metallicity of a reservoir, the removal of gas together with its metals, and the addition
 * of new metals to a reservoir that has the gas to carry them.
 *
 * @note This file is part of the model-local shared utilities system.
 *       Modules include it using relative paths: #include "shared/metallicity.h"
 */

#ifndef MIMIC_SHARED_METALLICITY_H
#define MIMIC_SHARED_METALLICITY_H

#include <math.h>

#include "constants.h"

/**
 * @brief Calculate metallicity (metal mass fraction) with safety checks
 *
 * Computes the metallicity Z = M_metals / M_gas, handling edge cases
 * where gas or metal mass is zero or negative to prevent division by zero
 * and unphysical negative metallicities.
 * Enforces physical limit: metallicity ≤ 1.0 (100% metal mass fraction).
 *
 * SAGE parity (model_misc.c get_metallicity): double-precision arithmetic,
 * returns 0 unless both gas > 0 and metals > 0, caps at 1.0. Negative metal
 * reservoirs (possible from rounding in a subtraction) must yield Z = 0, not Z < 0.
 *
 * @param gas     Total gas mass (e.g., HotGas, ColdGas, EjectedGas)
 * @param metals  Metal mass in the gas (e.g., MetalsHotGas)
 * @return        Metallicity (0.0 to 1.0)
 *
 * Example usage:
 * @code
 *   double Z = mimic_get_metallicity(galaxy->HotGas, galaxy->MetalsHotGas);
 *   double stripped_metals = stripped_gas * Z;
 * @endcode
 */
static inline double mimic_get_metallicity(double gas, double metals) {
  double metallicity = 0.0;

  if (gas > 0.0 && metals > 0.0) {
    metallicity = metals / gas;
    if (metallicity >= 1.0)
      metallicity = 1.0;
  }

  return metallicity;
}

/**
 * @brief Take gas out of a reservoir together with its share of the metals
 *
 * The gas leaves at the reservoir's metallicity, which is at most 1. Gas that leaves entirely takes
 * all of the metals when they are within the gas; metals beyond the gas stay behind. A subtraction
 * that rounds below zero leaves zero.
 *
 * @param gas     Gas mass of the reservoir, reduced by @p amount
 * @param metals  Metal mass of the reservoir, reduced by the returned mass
 * @param amount  Gas mass to remove, at most *gas to rounding
 * @return        Metal mass that left with the gas, for the caller to add where the gas goes
 */
static inline double mimic_remove_gas(double *gas, double *metals, double amount) {
  const double metallicity = mimic_get_metallicity(*gas, *metals);
  double removed_metals = metallicity * amount;
  if (metallicity > 0.0 && amount >= *gas) {
    removed_metals = fmin(*metals, *gas);
  }

  *gas -= amount;
  if (*gas < 0.0) {
    *gas = 0.0;
  }
  *metals -= removed_metals;
  if (*metals < 0.0) {
    *metals = 0.0;
  }

  return removed_metals;
}

/**
 * @brief Add new metals to a reservoir, as far as its metal-free gas can carry them
 *
 * @param gas     Gas mass of the reservoir
 * @param metals  Metal mass of the reservoir, raised to at most @p gas
 * @param amount  Metal mass to add
 * @return        Metal mass that found no carrier here
 */
static inline double mimic_add_carried_metals(double gas, double *metals, double amount) {
  const double metal_free_gas = gas - *metals;

  if (metal_free_gas <= 0.0) {
    return amount;
  }
  if (amount < metal_free_gas) {
    *metals += amount;
    return 0.0;
  }
  *metals = gas;
  return amount - metal_free_gas;
}

#endif /* MIMIC_SHARED_METALLICITY_H */
