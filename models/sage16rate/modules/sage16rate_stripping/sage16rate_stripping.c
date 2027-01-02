/**
 * @file    sage16rate_stripping.c
 * @brief   Rate law of stripping: a satellite's excess hot gas goes to the FoF central
 *
 * A satellite's halo can hold a fraction f_b of its mass in baryons. As the halo loses mass, the
 * satellite holds more than that, and the group takes the excess from its hot gas.
 *
 *     dHot_central/dt = -dHot/dt = k * Hot
 *
 *     with  k = limited_rate(D, Hot, dT), which is D / Hot, but no more than 1 / dT
 *     and   D = max(0, E) / dT
 *     and   E = (Hot + Cold + Ejected + Stars + BlackHole + ICS) - f_b * Mvir
 *
 * Symbols, in internal units:
 *     Hot .. ICS     the satellite's six baryon reservoirs [1e10 Msun/h]
 *     Hot_central    HotGas of the FoF central [1e10 Msun/h]
 *     f_b            HaloBaryonFraction, or GlobalBaryonFraction where that is not set
 *                    [dimensionless]
 *     Mvir           virial mass of the satellite's halo [1e10 Msun/h]
 *     E              baryons the satellite holds beyond f_b * Mvir [1e10 Msun/h]
 *     dT             time between the satellite's previous snapshot and this one
 *                    [(Mpc/h) / (km/s)]
 *     D              excess to strip per unit time [1e10 Msun/h per time]
 *     k              specific rate on the hot gas [1 / time]
 *
 * E is the excess at this moment, so it shrinks as the gas leaves. The gas takes its metals with
 * it.
 *
 * Reference: Croton et al. (2006, 2016)
 */

#include <math.h>

#include "error.h"
#include "module_interface.h"
#include "module_system/generated/rate_contracts.h"
#include "module_system/parameter_helpers.h"
#include "shared/limited_rate.h"
#include "types.h"

static double GLOBAL_BARYON_FRAC;

int sage16rate_stripping_init(void) {
  LOAD_AND_VALIDATE_RANGE_EXCLUSIVE("GlobalBaryonFraction", GLOBAL_BARYON_FRAC, 0.0, 1.0,
                                    "cosmic baryon fraction must be physical");

  VERBOSE_LOG("SAGE stripping rate law initialized");
  VERBOSE_LOG("  GlobalBaryonFraction = %.4f", GLOBAL_BARYON_FRAC);
  return 0;
}

int sage16rate_stripping_rates(const struct RateContext *ctx, const struct Halo *halo,
                               double *coefficients) {
  (void)ctx;
  const struct GalaxyData *galaxy = halo->galaxy;
  const double dT = halo->dT;

  /* Only a satellite that still has its own subhalo is stripped. */
  if (halo->Type != 1 || dT <= 0.0) {
    return 0;
  }

  /* HaloBaryonFraction is -1 until sage16rate_reionization sets it; 0 counts as unset too. */
  const double baryon_fraction =
      galaxy->HaloBaryonFraction > 0.0 ? galaxy->HaloBaryonFraction : GLOBAL_BARYON_FRAC;
  const double baryons = galaxy->HotGas + galaxy->ColdGas + galaxy->EjectedGas +
                         galaxy->StellarMass + galaxy->BlackHoleMass + galaxy->ICS;
  const double excess = baryons - baryon_fraction * halo->Mvir;

  coefficients[SAGE16RATE_STRIPPING_TRANSFER_STRIPPING] =
      limited_rate(fmax(0.0, excess) / dT, galaxy->HotGas, dT);
  return 0;
}

int sage16rate_stripping_cleanup(void) { return 0; }
