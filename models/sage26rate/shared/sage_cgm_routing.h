/**
 * @file sage_cgm_routing.h
 * @brief SAGE26's regime-aware hot-phase deposits and the required MShockMsun parameter's check
 *
 * Implements SAGE26's add_metals_to_hot_reservoir and add_gas_to_hot_reservoir: a deposit into a
 * galaxy's hot-phase reservoir goes to its CGM pair (CGMgas, MetalsCGMgas) when the galaxy is in
 * the CGM regime (Regime 0), and to its hot pair (HotGas, MetalsHotGas) otherwise. Also validates
 * the required MShockMsun parameter.
 *
 * New metals are added only as far as the selected reservoir's metal-free gas can carry them, and
 * the rest is returned; gas is added whole, with the metals it brings. The caller chooses
 * which galaxy's regime routes the deposit (the satellite's own for ram-pressure stripping, the
 * passed recipient for disruption). The rate laws compare the label with MIMIC_SAGE_REGIME_CGM. A
 * merger's addition routes the satellite's hot and CGM gas by the target's regime through
 * mimic_sage_cgm_reservoir_selected() (sage_merger_physics.h).
 *
 * @note This file is part of the model-local shared utilities system.
 *       Modules include it as #include "shared/sage_cgm_routing.h"
 *
 * Physics from SAGE26 (MIT; Copyright (c) 2019-2026 Semi-Analytic Galaxy Evolution (SAGE)); see
 * models/sage26rate/LICENSE-SAGE26.
 */

#ifndef MIMIC_SHARED_SAGE_CGM_ROUTING_H
#define MIMIC_SHARED_SAGE_CGM_ROUTING_H

#include <math.h>

#include "error.h"
#include "types.h"
#include "shared/metallicity.h"

/** SAGE26's CGM regime value (Regime 0; Regime 1 is the hot-halo regime) */
#define MIMIC_SAGE_REGIME_CGM 0

/**
 * @brief Refuse a non-positive or non-finite MShockMsun
 *
 * MShockMsun, the Dekel & Birnboim (2006) shock mass in physical Msun, is a required package
 * parameter of the CGM regime classifier and the regime-aware cooling; each loads it with the
 * required-parameter path and passes it here.
 *
 * @param module_name  The calling module, for the error message
 * @param value        The loaded MShockMsun
 * @return 0 for a positive, finite mass; -1 (with an error naming the parameter) otherwise
 */
static inline int mimic_sage_validate_mshock_msun(const char *module_name, const double value) {
  if (!isfinite(value) || !(value > 0.0)) {
    ERROR_LOG("%s: MShockMsun = %g is not valid: the shock mass must be a positive, finite mass "
              "in Msun",
              module_name, value);
    return -1;
  }
  return 0;
}

/**
 * @brief Whether a deposit routed by this regime goes to the CGM pair, as SAGE26's helpers select
 *
 * @param regime  The routing galaxy's Regime
 * @return 1 for the CGM pair (Regime 0); 0 for the hot pair
 */
static inline int mimic_sage_cgm_reservoir_selected(const int regime) {
  return regime == MIMIC_SAGE_REGIME_CGM;
}

/**
 * @brief Add new metals to the selected reservoir, as far as its metal-free gas can carry them
 *
 * SAGE26's add_metals_to_hot_reservoir selects the reservoir the same way and adds the metals
 * without looking at its gas.
 *
 * @param galaxy  The galaxy whose regime routes the deposit and which receives it
 * @param metals  The metal mass to add
 * @return        The metal mass that found no carrier there
 */
static inline double mimic_sage_add_metals_to_hot_reservoir(struct GalaxyData *galaxy,
                                                            const double metals) {
  if (mimic_sage_cgm_reservoir_selected(galaxy->Regime)) {
    return mimic_add_carried_metals(galaxy->CGMgas, &galaxy->MetalsCGMgas, metals);
  }
  return mimic_add_carried_metals(galaxy->HotGas, &galaxy->MetalsHotGas, metals);
}

/**
 * @brief SAGE26's add_gas_to_hot_reservoir
 *
 * The gas is added before the metals, each a double sum added to its field.
 *
 * @param galaxy  The galaxy whose regime routes the deposit and which receives it
 * @param gas     The completed double gas mass
 * @param metals  The completed double metal mass
 */
static inline void mimic_sage_add_gas_to_hot_reservoir(struct GalaxyData *galaxy, const double gas,
                                                       const double metals) {
  if (mimic_sage_cgm_reservoir_selected(galaxy->Regime)) {
    galaxy->CGMgas += gas;
    galaxy->MetalsCGMgas += metals;
  } else {
    galaxy->HotGas += gas;
    galaxy->MetalsHotGas += metals;
  }
}

#endif /* MIMIC_SHARED_SAGE_CGM_ROUTING_H */
