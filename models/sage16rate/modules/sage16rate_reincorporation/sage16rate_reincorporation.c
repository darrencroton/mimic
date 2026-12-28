/**
 * @file    sage16rate_reincorporation.c
 * @brief   Rate law of reincorporation: ejected gas falls back into the hot gas of massive haloes
 *
 * Supernovae throw gas out of a halo at some speed. A halo whose potential is deep enough for that
 * speed takes the gas back, faster the deeper it is.
 *
 *     dHot/dt = -dEjected/dt = k * Ejected
 *
 *     with  k = (Vvir / Vcrit - 1) / t_dyn   when Vvir > Vcrit, and 0 otherwise
 *     and   t_dyn = Rvir / Vvir
 *     and   Vcrit = 445.48 km/s * ReIncorporationFactor
 *
 * Symbols, in internal units:
 *     Hot, Ejected   HotGas and EjectedGas of the FoF central [1e10 Msun/h]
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
 */

#include "error.h"
#include "module_interface.h"
#include "module_system/generated/rate_contracts.h"
#include "module_system/parameter_helpers.h"
#include "types.h"

/** Vcrit at a ReIncorporationFactor of 1: a supernova wind of 630 km/s over sqrt(2) [km/s] */
static const double WIND_VCRIT = 445.48;

static double REINCORPORATION_FACTOR;

int sage16rate_reincorporation_init(void) {
  /* The law divides by Vcrit, so a factor of 0 is refused. */
  LOAD_AND_VALIDATE_RANGE_EXCLUSIVE("ReIncorporationFactor", REINCORPORATION_FACTOR, 0.0, 10.0,
                                    "scales the critical velocity, which must be above 0");

  VERBOSE_LOG("SAGE reincorporation rate law initialized");
  VERBOSE_LOG("  ReIncorporationFactor = %.3f", REINCORPORATION_FACTOR);
  VERBOSE_LOG("  Critical velocity = %.2f km/s", WIND_VCRIT * REINCORPORATION_FACTOR);
  return 0;
}

int sage16rate_reincorporation_rates(const struct RateContext *ctx, const struct Halo *halo,
                                     double *coefficients) {
  (void)ctx;
  const double Vcrit = WIND_VCRIT * REINCORPORATION_FACTOR;

  /* Only the FoF central holds ejected gas that can return. */
  if (halo->Type != 0 || halo->Vvir <= Vcrit || halo->Rvir <= 0.0) {
    return 0;
  }

  const double t_dyn = halo->Rvir / halo->Vvir;
  coefficients[SAGE16RATE_REINCORPORATION_TRANSFER_REINCORPORATION] =
      (halo->Vvir / Vcrit - 1.0) / t_dyn;
  return 0;
}

int sage16rate_reincorporation_cleanup(void) { return 0; }
