/**
 * @file    sage26rate_infall.c
 * @brief   Rate law of cosmological infall: gas gained or lost by the FoF central over a snapshot
 *
 * sage26rate_prepare_infall_budget sets the budget I once per snapshot. This law spreads it over
 * the interval dT. A halo that grew gains gas, which joins its diffuse gas; one that lost mass
 * gives gas back from all three of its gas reservoirs outside the disc.
 *
 *     gain:           dDiffuse/dt  = max(0, I) / dT
 *     hot loss:       dHot/dt      = -k * Hot
 *     CGM loss:       dCGM/dt      = -k * CGM
 *     ejected loss:   dEjected/dt  = -k * Ejected
 *
 *     with  k = limited_rate(L, Hot + CGM + Ejected, dT) = L / (Hot + CGM + Ejected + L * dT)
 *     and   L = max(0, -I) / dT
 *     and   Diffuse = CGM where Regime is 0, Hot otherwise
 *
 * Symbols, in internal units:
 *     I         InfallingGas, the gas the halo should gain, negative to lose [1e10 Msun/h]
 *     dT        time between the central's previous snapshot and this one [(Mpc/h) / (km/s)]
 *     Hot       HotGas of the central [1e10 Msun/h]
 *     CGM       CGMgas of the central [1e10 Msun/h]
 *     Ejected   EjectedGas of the central [1e10 Msun/h]
 *     Regime    the central's label, fixed over the interval [dimensionless]
 *     L         gas the halo should lose per unit time [1e10 Msun/h per time]
 *     k         specific rate of loss, the same for the three reservoirs [1 / time]
 *
 * Because k is shared, the three reservoirs give in proportion to what they hold. The gas that
 * enters carries no metals; the gas that leaves takes its metals with it.
 *
 * Reference: Croton et al. (2006, 2016)
 *
 * Physics from SAGE26 (MIT; Copyright (c) 2019-2026 Semi-Analytic Galaxy Evolution (SAGE)); see
 * models/sage26rate/LICENSE-SAGE26.
 */

#include <math.h>

#include "error.h"
#include "globals.h"
#include "module_interface.h"
#include "module_registry.h"
#include "module_system/generated/rate_contracts.h"
#include "shared/limited_rate.h"
#include "shared/sage_cgm_routing.h"
#include "types.h"

int sage26rate_infall_init(void) {
  /* Without the budget InfallingGas stays 0 and no halo ever gains gas. */
  if (!module_configured_in_phase("sage26rate_prepare_infall_budget", MimicConfig.pre_timestep,
                                  MimicConfig.num_pre_timestep, PROCESSING_MODE_FULL_HALO)) {
    ERROR_LOG("sage26rate_infall requires sage26rate_prepare_infall_budget in pre_timestep as "
              "process_full_halo — InfallingGas will be 0 without it, producing no infall");
    return -1;
  }

  VERBOSE_LOG("SAGE26 infall rate law initialized");
  return 0;
}

int sage26rate_infall_rates(const struct RateContext *ctx, const struct Halo *halo,
                            double *coefficients) {
  (void)ctx;
  const struct GalaxyData *galaxy = halo->galaxy;
  const double dT = halo->dT;

  /* Only the FoF central has a budget, and only a row with an interval behind it can spend one. */
  if (halo->Type != 0 || dT <= 0.0) {
    return 0;
  }

  const double gain = fmax(0.0, galaxy->InfallingGas) / dT;
  const double loss = fmax(0.0, -galaxy->InfallingGas) / dT;
  const double loss_rate =
      limited_rate(loss, galaxy->HotGas + galaxy->CGMgas + galaxy->EjectedGas, dT);

  const int diffuse_is_cgm = galaxy->Regime == MIMIC_SAGE_REGIME_CGM;
  coefficients[SAGE26RATE_INFALL_TRANSFER_GAIN_HOT] = diffuse_is_cgm ? 0.0 : gain;
  coefficients[SAGE26RATE_INFALL_TRANSFER_GAIN_CGM] = diffuse_is_cgm ? gain : 0.0;
  coefficients[SAGE26RATE_INFALL_TRANSFER_HOT_LOSS] = loss_rate;
  coefficients[SAGE26RATE_INFALL_TRANSFER_CGM_LOSS] = loss_rate;
  coefficients[SAGE26RATE_INFALL_TRANSFER_EJECTED_LOSS] = loss_rate;
  return 0;
}

int sage26rate_infall_cleanup(void) { return 0; }
