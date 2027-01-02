/**
 * @file    sage26rate_stripping.c
 * @brief   Rate law of stripping: a satellite's excess diffuse gas goes to the FoF central
 *
 * A satellite's halo can hold a fraction f_b of its mass in baryons. As the halo loses mass, the
 * satellite holds more than that, and the group takes the excess from its hot gas and its CGM.
 *
 *     dHot/dt = -k * Hot
 *     dCGM/dt = -k * CGM
 *     dDiffuse_central/dt = k * (Hot + CGM)
 *
 *     with  k = limited_rate(E / t_dyn, Hot + CGM, t_dyn)
 *             = (E / t_dyn) / (Hot + CGM), but no more than 1 / t_dyn
 *     and   E = max(0, Hot + CGM + Cold + Ejected + Stars + BlackHole + ICS - f_b * Mvir)
 *     and   t_dyn = Rvir / Vvir
 *     and   Diffuse_central = the central's CGM where the central's Regime is 0, its Hot otherwise
 *
 * Symbols, in internal units; all but Diffuse_central and Regime are the satellite's own:
 *     Hot .. ICS     the satellite's seven baryon reservoirs [1e10 Msun/h]
 *     f_b            HaloBaryonFraction, or GlobalBaryonFraction where that is not set
 *                    [dimensionless]
 *     Mvir           virial mass of the satellite's halo [1e10 Msun/h]
 *     E              baryons the satellite holds beyond f_b * Mvir [1e10 Msun/h]
 *     Rvir, Vvir     virial radius [Mpc/h] and velocity [km/s] of the satellite's halo
 *     t_dyn          dynamical time of the satellite's halo [(Mpc/h) / (km/s)]
 *     k              specific rate, the same on the hot gas and the CGM [1 / time]
 *     Regime         the central's label, fixed over the interval [dimensionless]
 *
 * E is the excess at this moment, so it shrinks as the gas leaves. The gas takes its metals with
 * it.
 *
 * Reference: Croton et al. (2006, 2016)
 *
 * Physics from SAGE26 (MIT; Copyright (c) 2019-2026 Semi-Analytic Galaxy Evolution (SAGE)); see
 * models/sage26rate/LICENSE-SAGE26.
 */

#include <math.h>

#include "error.h"
#include "module_interface.h"
#include "module_system/generated/rate_contracts.h"
#include "module_system/parameter_helpers.h"
#include "shared/limited_rate.h"
#include "shared/sage_cgm_routing.h"
#include "types.h"

/** HaloBaryonFraction of a galaxy whose fraction no module has set */
static const double BARYON_FRACTION_UNSET = -1.0;

static double GLOBAL_BARYON_FRAC;

int sage26rate_stripping_init(void) {
  LOAD_AND_VALIDATE_RANGE_EXCLUSIVE("GlobalBaryonFraction", GLOBAL_BARYON_FRAC, 0.0, 1.0,
                                    "cosmic baryon fraction must be physical");

  VERBOSE_LOG("SAGE26 stripping rate law initialized");
  VERBOSE_LOG("  GlobalBaryonFraction = %.4f", GLOBAL_BARYON_FRAC);
  return 0;
}

int sage26rate_stripping_rates(const struct RateContext *ctx, const struct Halo *halo,
                               double *coefficients) {
  const struct GalaxyData *galaxy = halo->galaxy;

  /* Only a satellite that still has its own subhalo is stripped, on that halo's dynamical time. */
  if (halo->Type != 1 || halo->Rvir <= 0.0 || halo->Vvir <= 0.0) {
    return 0;
  }

  const double baryon_fraction = galaxy->HaloBaryonFraction == BARYON_FRACTION_UNSET
                                     ? GLOBAL_BARYON_FRAC
                                     : galaxy->HaloBaryonFraction;
  const double baryons = galaxy->HotGas + galaxy->CGMgas + galaxy->ColdGas + galaxy->EjectedGas +
                         galaxy->StellarMass + galaxy->BlackHoleMass + galaxy->ICS;
  const double excess = fmax(0.0, baryons - baryon_fraction * halo->Mvir);
  const double t_dyn = halo->Rvir / halo->Vvir;
  const double strip_rate = limited_rate(excess / t_dyn, galaxy->HotGas + galaxy->CGMgas, t_dyn);

  const int diffuse_is_cgm = ctx->central->galaxy->Regime == MIMIC_SAGE_REGIME_CGM;
  coefficients[SAGE26RATE_STRIPPING_TRANSFER_HOT_TO_HOT] = diffuse_is_cgm ? 0.0 : strip_rate;
  coefficients[SAGE26RATE_STRIPPING_TRANSFER_HOT_TO_CGM] = diffuse_is_cgm ? strip_rate : 0.0;
  coefficients[SAGE26RATE_STRIPPING_TRANSFER_CGM_TO_HOT] = diffuse_is_cgm ? 0.0 : strip_rate;
  coefficients[SAGE26RATE_STRIPPING_TRANSFER_CGM_TO_CGM] = diffuse_is_cgm ? strip_rate : 0.0;
  return 0;
}

int sage26rate_stripping_cleanup(void) { return 0; }
