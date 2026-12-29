// clang-format off: the table of symbols below keeps its columns
/**
 * @file    sage26rate_metal_yield.c
 * @brief   Rate laws of the metal yield: the stars that form make new metals, some of which leave
 *          the disc with the reheated gas
 *
 * Every unit of stars formed makes Yield units of metals when the gas can carry them, and fewer
 * when it cannot. A share f of them would leave the disc for the diffuse gas of the FoF central and
 * the rest would stay in the cold gas, before the limits below act on each.
 *
 *     to the cold gas:   dZcold/dt      = Yield * (1 - f) * max(0, 1 - Z) * SFR
 *     to the central:    dZdiffuse_c/dt = min(Yield * f, eta * max(0, 1 - Z)) * SFR
 *
 *     with  f = FracZleaveDisk * exp(-Mvir_c / 30)
 *     and   Z = Zcold / Cold
 *
 * New metals are part of the gas that carries them, so they need gas that is not metal already.
 * In the cold gas that is the fraction 1 - Z. What leaves the disc rides on the reheated gas, eta
 * units per unit of stars formed, and is never more than its metal-free part.
 *
 * Both are slaved to star formation: the core multiplies the coefficient by the mass moving into
 * stars per unit time, dStars/dt = (1 - R) * SFR (sage26rate_star_formation). A coefficient is thus
 * metals per unit of mass that stays in stars. The factors of SFR above are metals per unit of
 * mass formed, and the division by 1 - R turns the one into the other:
 *
 *     to the cold gas:   Yield * (1 - f) * max(0, 1 - Z) / (1 - R)
 *     to the central:    min(Yield * f, eta * max(0, 1 - Z)) / (1 - R)
 *
 * Symbols, in internal units. A subscript c marks the FoF central, which is the galaxy itself when
 * the galaxy is the central:
 *     Cold, Zcold       ColdGas and MetalsColdGas of the galaxy [1e10 Msun/h]
 *     Zdiffuse_c        MetalsCGMgas of the central where its Regime is 0, its MetalsHotGas
 *                       otherwise [1e10 Msun/h]
 *     Z                 metal fraction of the galaxy's cold gas [dimensionless]
 *     SFR               mass of stars formed per unit time, before any is returned
 *                       [1e10 Msun/h per time]
 *     Yield             metals made per unit of stars formed when the gas can carry them all
 *                       [dimensionless]
 *     f                 share of the new metals that would leave the disc before the two limits act
 *                       [dimensionless]
 *     FracZleaveDisk    that share in a halo of low mass [dimensionless]
 *     Mvir_c            virial mass of the central's halo [1e10 Msun/h]
 *     30                halo mass over which the share falls by a factor e, Krumholz & Dekel
 *                       (2012) [1e10 Msun/h]
 *     eta               mass loading, gas reheated per unit of stars formed, in a feedback-free
 *                       burst at most FFBMaxMassLoading (sage26rate_star_formation) [dimensionless]
 *     R                 RecycleFraction, the fraction of the stars' mass returned to the cold gas
 *                       [dimensionless, below 1]
 *
 * Reference: Krumholz & Dekel (2012), Croton et al. (2006, 2016)
 *
 * Physics from SAGE26 (MIT; Copyright (c) 2019-2026 Semi-Analytic Galaxy Evolution (SAGE)); see
 * models/sage26rate/LICENSE-SAGE26.
 */
// clang-format on

#include <math.h>

#include "error.h"
#include "module_interface.h"
#include "module_system/generated/rate_contracts.h"
#include "module_system/parameter_helpers.h"
#include "modules/sage26rate_star_formation/sage26rate_star_formation.h"
#include "shared/metallicity.h"
#include "shared/recycle_fraction.h"
#include "shared/sage_cgm_routing.h"
#include "shared/sage_constants.h"
#include "types.h"

static double YIELD;
static double FRAC_Z_LEAVE_DISK;
static double RECYCLE_FRACTION;

int sage26rate_metal_yield_init(void) {
  LOAD_AND_VALIDATE_RANGE_INCLUSIVE("Yield", YIELD, 0.0, 1.0, "metal yield");
  LOAD_AND_VALIDATE_RANGE_INCLUSIVE("FracZleaveDisk", FRAC_Z_LEAVE_DISK, 0.0, 1.0,
                                    "metal outflow fraction");
  LOAD_PARAM_DOUBLE("RecycleFraction", RECYCLE_FRACTION);
  if (mimic_validate_recycle_fraction("sage26rate_metal_yield", RECYCLE_FRACTION) != 0) {
    return -1;
  }

  VERBOSE_LOG("SAGE26 metal yield rate laws initialized");
  VERBOSE_LOG("  Yield = %.4f", YIELD);
  VERBOSE_LOG("  FracZleaveDisk = %.3f", FRAC_Z_LEAVE_DISK);
  VERBOSE_LOG("  RecycleFraction = %.3f", RECYCLE_FRACTION);
  return 0;
}

int sage26rate_metal_yield_rates(const struct RateContext *ctx, const struct Halo *halo,
                                 double *coefficients) {
  const struct Halo *central = ctx->central;
  const double cold = halo->galaxy->ColdGas;

  if (cold <= 0.0) {
    return 0;
  }

  const double Z = mimic_get_metallicity(cold, halo->galaxy->MetalsColdGas);
  const double metal_free = fmax(0.0, 1.0 - Z);
  const double eta = sage26rate_star_formation_mass_loading(halo, ctx->redshift);
  const double f = FRAC_Z_LEAVE_DISK * exp(-central->Mvir / SAGE_METAL_EJECTION_MVIR_SCALE);
  const double escaping = fmin(YIELD * f, eta * metal_free) / (1.0 - RECYCLE_FRACTION);

  const int diffuse_is_cgm = central->galaxy->Regime == MIMIC_SAGE_REGIME_CGM;
  coefficients[SAGE26RATE_METAL_YIELD_TRANSFER_TO_COLD_GAS] =
      YIELD * (1.0 - f) * metal_free / (1.0 - RECYCLE_FRACTION);
  coefficients[SAGE26RATE_METAL_YIELD_TRANSFER_TO_CENTRAL_HOT] = diffuse_is_cgm ? 0.0 : escaping;
  coefficients[SAGE26RATE_METAL_YIELD_TRANSFER_TO_CENTRAL_CGM] = diffuse_is_cgm ? escaping : 0.0;
  return 0;
}

int sage26rate_metal_yield_cleanup(void) { return 0; }
