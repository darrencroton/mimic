/**
 * @file    sage16rate_infall.c
 * @brief   Rate law of cosmological infall: gas gained or lost by the FoF central over a snapshot
 *
 * sage16rate_prepare_infall_budget sets the budget I once per snapshot. This law spreads it evenly
 * over the interval dT. A halo that grew gains gas; one that lost mass gives gas back.
 *
 *     gain:          dHot/dt     = max(0, I) / dT
 *     hot loss:      dHot/dt     = -k * Hot
 *     ejected loss:  dEjected/dt = -k * Ejected
 *
 *     with  k = limited_rate(L, Hot + Ejected, dT) = L / (Hot + Ejected + L * dT)
 *     and   L = max(0, -I) / dT
 *
 * Symbols, in internal units:
 *     I         InfallingGas, the gas the halo should gain, negative to lose [1e10 Msun/h]
 *     dT        time between the central's previous snapshot and this one [(Mpc/h) / (km/s)]
 *     Hot       HotGas of the central [1e10 Msun/h]
 *     Ejected   EjectedGas of the central [1e10 Msun/h]
 *     L         gas the halo should lose per unit time [1e10 Msun/h per time]
 *     k         specific rate of loss, the same for both reservoirs [1 / time]
 *
 * Because k is shared, the two reservoirs give in proportion to what they hold. The gas that enters
 * carries no metals; the gas that leaves takes its metals with it.
 *
 * Reference: Croton et al. (2006, 2016)
 */

#include <math.h>

#include "error.h"
#include "globals.h"
#include "module_interface.h"
#include "module_registry.h"
#include "module_system/generated/rate_contracts.h"
#include "shared/limited_rate.h"
#include "types.h"

int sage16rate_infall_init(void) {
  /* Without the budget InfallingGas stays 0 and no halo ever gains gas. */
  if (!module_configured_in_phase("sage16rate_prepare_infall_budget", MimicConfig.pre_timestep,
                                  MimicConfig.num_pre_timestep, PROCESSING_MODE_FULL_HALO)) {
    ERROR_LOG("sage16rate_infall requires sage16rate_prepare_infall_budget in pre_timestep as "
              "process_full_halo — InfallingGas will be 0 without it, producing no infall");
    return -1;
  }

  VERBOSE_LOG("SAGE infall rate law initialized");
  return 0;
}

int sage16rate_infall_rates(const struct RateContext *ctx, const struct Halo *halo,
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
  const double loss_rate = limited_rate(loss, galaxy->HotGas + galaxy->EjectedGas, dT);

  coefficients[SAGE16RATE_INFALL_TRANSFER_GAIN] = gain;
  coefficients[SAGE16RATE_INFALL_TRANSFER_HOT_LOSS] = loss_rate;
  coefficients[SAGE16RATE_INFALL_TRANSFER_EJECTED_LOSS] = loss_rate;
  return 0;
}

int sage16rate_infall_cleanup(void) { return 0; }
