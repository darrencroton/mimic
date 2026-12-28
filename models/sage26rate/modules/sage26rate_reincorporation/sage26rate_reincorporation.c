/**
 * @file    sage26rate_reincorporation.c
 * @brief   Rate law of reincorporation: ejected gas falls back into the diffuse gas of deep haloes
 *
 * Supernovae throw gas out of a halo at some speed. A halo whose potential is deep enough for that
 * speed takes the gas back, faster the deeper it is.
 *
 *     dDiffuse/dt = -dEjected/dt = k * Ejected
 *
 *     with  k = (Vvir / Vcrit - 1) / t_dyn   when Vvir > Vcrit, and 0 otherwise
 *     and   t_dyn = Rvir / Vvir
 *     and   Vcrit = 354.53 km/s * ReIncorporationFactor
 *     and   Diffuse = CGM where Regime is 0, Hot otherwise
 *
 * Symbols, in internal units:
 *     Ejected        EjectedGas of the FoF central [1e10 Msun/h]
 *     Hot, CGM       HotGas and CGMgas of the FoF central [1e10 Msun/h]
 *     Regime         the central's label, fixed over the interval [dimensionless]
 *     k              specific rate on the ejected gas [1 / time]
 *     Vvir           virial velocity of the central's halo [km/s]
 *     Rvir           virial radius of the central's halo [Mpc/h]
 *     t_dyn          dynamical time of the halo [(Mpc/h) / (km/s)]
 *     Vcrit          virial velocity above which gas returns [km/s]
 *     ReIncorporationFactor   scales Vcrit [dimensionless, above 0]
 *
 * The returning gas brings its metals with it.
 *
 * Reference: Croton et al. (2006, 2016)
 *
 * Physics from SAGE26 (MIT; Copyright (c) 2019-2026 Semi-Analytic Galaxy Evolution (SAGE)); see
 * models/sage26rate/LICENSE-SAGE26.
 */

#include "error.h"
#include "module_interface.h"
#include "module_system/generated/rate_contracts.h"
#include "module_system/parameter_helpers.h"
#include "shared/sage_cgm_routing.h"
#include "types.h"

/** Vcrit at a ReIncorporationFactor of 1: a supernova wind of 501.38 km/s over sqrt(2) [km/s]. It
 * does not follow the EtaSN and EnergySN parameters. */
static const double WIND_VCRIT = 354.53;

static double REINCORPORATION_FACTOR;

int sage26rate_reincorporation_init(void) {
  /* The law divides by Vcrit, so a factor of 0 is refused. */
  LOAD_AND_VALIDATE_RANGE_EXCLUSIVE("ReIncorporationFactor", REINCORPORATION_FACTOR, 0.0, 10.0,
                                    "scales the critical velocity, which must be above 0");

  VERBOSE_LOG("SAGE26 reincorporation rate law initialized");
  VERBOSE_LOG("  ReIncorporationFactor = %.3f", REINCORPORATION_FACTOR);
  VERBOSE_LOG("  Critical velocity = %.2f km/s", WIND_VCRIT * REINCORPORATION_FACTOR);
  return 0;
}

int sage26rate_reincorporation_rates(const struct RateContext *ctx, const struct Halo *halo,
                                     double *coefficients) {
  (void)ctx;
  const double Vcrit = WIND_VCRIT * REINCORPORATION_FACTOR;

  /* Only the FoF central holds ejected gas that can return. */
  if (halo->Type != 0 || halo->Vvir <= Vcrit || halo->Rvir <= 0.0) {
    return 0;
  }

  const double t_dyn = halo->Rvir / halo->Vvir;
  const double return_rate = (halo->Vvir / Vcrit - 1.0) / t_dyn;

  const int diffuse_is_cgm = halo->galaxy->Regime == MIMIC_SAGE_REGIME_CGM;
  coefficients[SAGE26RATE_REINCORPORATION_TRANSFER_TO_HOT] = diffuse_is_cgm ? 0.0 : return_rate;
  coefficients[SAGE26RATE_REINCORPORATION_TRANSFER_TO_CGM] = diffuse_is_cgm ? return_rate : 0.0;
  return 0;
}

int sage26rate_reincorporation_cleanup(void) { return 0; }
