/**
 * @file    sage26_reionization.c
 * @brief   SAGE26 reionization module - suppression of gas accretion onto low-mass halos
 *
 * Implements SAGE26's do_reionization: the Gnedin (2000) filtering-mass suppression factor with
 * the fitting formulas of Kravtsov et al. (2004) Appendix B. Each galaxy's HaloBaryonFraction is
 * set to modifier * GlobalBaryonFraction, the leading product SAGE26 forms in infall_recipe and
 * strip_from_satellite; the infall and stripping modules multiply it by the halo's Mvir.
 *
 * Reference: Gnedin (2000), Kravtsov et al. (2004), Croton et al. (2016)
 *
 * Ported from SAGE26 (MIT; Copyright (c) 2019-2026 Semi-Analytic Galaxy Evolution (SAGE)); see
 * models/sage26/LICENSE-SAGE26.
 */

#include <math.h>

#include "constants.h"
#include "error.h"
#include "globals.h"
#include "module_system/parameter_helpers.h"
#include "module_interface.h"
#include "module_registry.h"
#include "numeric.h"
#include "shared/sage_physics_switches.h"
#include "types.h"

/** SAGE26's CUBE macro, expanded textually as SAGE26 expands it */
#define SAGE26_CUBE(X) ((X) * (X) * (X))

// ============================================================================
// MODULE PARAMETERS AND CONSTANTS
// ============================================================================

static double GLOBAL_BARYON_FRAC;

/* The Reionization_z0 and Reionization_zr parameters; a0 and ar are derived from them in init(),
 * as SAGE26 does. */
static double reionization_z0;
static double reionization_zr;
static double REIONIZATION_A0;
static double REIONIZATION_AR;

static const double GNEDIN_FILTER_COEFF = 0.26;
static const double KRAVTSOV04_MJEANS_0 = 25.0;
static const double KRAVTSOV04_MU_NEG1PT5 = 2.21;
static const double BN98_DELTA_LIN = 82.0;
static const double BN98_DELTA_QUAD = 39.0;
static const double TVIR_VCHAR_COEFF = 36.0;

// ============================================================================
// HELPER FUNCTIONS
// ============================================================================

/**
 * @brief SAGE26's dmax: comparison-based maximum
 *
 * SAGE parity: a comparison rather than fmax, so a NaN in the first argument selects the second.
 */
static inline double sage26_dmax(const double x, const double y) { return (x > y) ? x : y; }

/**
 * @brief Refuse reionization redshifts the filter cannot use
 *
 * The filter forms 1 / (1 + z) of each redshift, so each must be finite and above -1. Its
 * piecewise filtering-mass integral is built for a0 <= a < ar (a0 = 1 / (1 + Reionization_z0),
 * ar = 1 / (1 + Reionization_zr)): its middle interval is empty and its last branch is no longer
 * the integral if ar < a0, so Reionization_zr must be below Reionization_z0.
 *
 * @param z0  Reionization_z0
 * @param zr  Reionization_zr
 * @return 0 if both are usable; -1 (with an error naming the parameter and its value) otherwise
 */
static int sage26_validate_reionization_redshifts(const double z0, const double zr) {
  if (!isfinite(z0) || !(z0 > -1.0)) {
    ERROR_LOG("sage26_reionization: Reionization_z0 = %g is not valid: it must be finite and > -1",
              z0);
    return -1;
  }
  if (!isfinite(zr) || !(zr > -1.0)) {
    ERROR_LOG("sage26_reionization: Reionization_zr = %g is not valid: it must be finite and > -1",
              zr);
    return -1;
  }
  if (!(zr < z0)) {
    ERROR_LOG("sage26_reionization: Reionization_zr = %g is not valid: it must be below "
              "Reionization_z0 = %g, the order the filter's integral assumes",
              zr, z0);
    return -1;
  }
  return 0;
}

/**
 * @brief SAGE26's do_reionization for one galaxy
 *
 * @param Zcurr  Redshift of the call (SAGE26 ZZ[halo_snapnum]; Mimic ctx->redshift)
 * @param Mvir   The galaxy's virial mass as SAGE26 holds it, a float
 * @return       The suppression factor 1 / (1 + 0.26 M / Mvir)^3; Mvir = 0 gives 0
 */
static double do_reionization(const struct ModuleContext *ctx, const double Zcurr,
                              const float Mvir) {
  double f_of_a;

  // Two parameters Kravtsov et al. keep fixed; alpha gives the best fit to the Gnedin data
  const double alpha = 6.0;
  const double Tvir = 1e4;

  const double a0 = REIONIZATION_A0;
  const double ar = REIONIZATION_AR;

  // Filtering mass
  const double a = 1.0 / (1.0 + Zcurr);
  const double a_on_a0 = a / a0;
  const double a_on_ar = a / ar;

  if (a <= a0) {
    f_of_a = 3.0 * a / ((2.0 + alpha) * (5.0 + 2.0 * alpha)) * pow(a_on_a0, alpha);
  } else if ((a > a0) && (a < ar)) {
    f_of_a = (3.0 / a) * a0 * a0 *
                 (1.0 / (2.0 + alpha) - 2.0 * pow(a_on_a0, -0.5) / (5.0 + 2.0 * alpha)) +
             a * a / 10.0 - (a0 * a0 / 10.0) * (5.0 - 4.0 * pow(a_on_a0, -0.5));
  } else {
    // SAGE parity: pow(x, -0.5) and 1 / sqrt(x) are both used, as SAGE26 writes them
    f_of_a = (3.0 / a) *
             (a0 * a0 * (1.0 / (2.0 + alpha) - 2.0 * pow(a_on_a0, -0.5) / (5.0 + 2.0 * alpha)) +
              (ar * ar / 10.0) * (5.0 - 4.0 * pow(a_on_ar, -0.5)) -
              (a0 * a0 / 10.0) * (5.0 - 4.0 / sqrt(a_on_a0)) + a * ar / 3.0 -
              (ar * ar / 3.0) * (3.0 - 2.0 / sqrt(a_on_ar)));
  }

  // Jeans mass in units of 1e10 Msun/h (Kravtsov et al. 2004 Appendix B; mu^-1.5 = 2.21)
  const double Mjeans = KRAVTSOV04_MJEANS_0 / sqrt(ctx->params->Omega) * KRAVTSOV04_MU_NEG1PT5;
  const double Mfiltering = Mjeans * pow(f_of_a, 1.5);

  // Characteristic mass of a halo with a virial temperature of 1e4 K
  const double Vchar = sqrt(Tvir / TVIR_VCHAR_COEFF);
  const double omegaZ = ctx->params->Omega *
                        (SAGE26_CUBE(1.0 + Zcurr) / (ctx->params->Omega * SAGE26_CUBE(1.0 + Zcurr) +
                                                     ctx->params->OmegaLambda));
  const double xZ = omegaZ - 1.0;
  // Bryan & Norman (1998) overdensity criterion
  const double deltacritZ = 18.0 * M_PI * M_PI + BN98_DELTA_LIN * xZ - BN98_DELTA_QUAD * xZ * xZ;
  /* SAGE parity: Hubble is H0 in code units with no factor of h, as SAGE26 sets
   * it (run_params->Hubble = HUBBLE * UnitTime_in_s); using 100*h here would
   * inflate Mchar by 1/h. */
  const double HubbleZ = ctx->params->Hubble * sqrt(ctx->params->Omega * SAGE26_CUBE(1.0 + Zcurr) +
                                                    ctx->params->OmegaLambda);

  const double Mchar = Vchar * Vchar * Vchar / (ctx->params->G * HubbleZ * sqrt(0.5 * deltacritZ));

  // The larger of the two masses (Gnedin 2000 / Kravtsov et al. 2004)
  const double mass_to_use = sage26_dmax(Mfiltering, Mchar);
  const double modifier = 1.0 / SAGE26_CUBE(1.0 + GNEDIN_FILTER_COEFF * (mass_to_use / Mvir));

  return modifier;
}

// ============================================================================
// MODULE LIFECYCLE FUNCTIONS
// ============================================================================

int sage26_reionization_init(void) {
  /* Required, no default: a missing key fails here */
  int reionization_on;
  LOAD_PARAM_INT("ReionizationOn", reionization_on);
  if (mimic_sage_validate_module_switch("sage26_reionization", "ReionizationOn", reionization_on,
                                        "reionization",
                                        ", Reionization_z0 and Reionization_zr") != 0) {
    return -1;
  }
  LOAD_AND_VALIDATE_RANGE_EXCLUSIVE("GlobalBaryonFraction", GLOBAL_BARYON_FRAC, 0.0, 1.0,
                                    "cosmic baryon fraction must be physical");

  LOAD_PARAM_DOUBLE("Reionization_z0", reionization_z0);
  LOAD_PARAM_DOUBLE("Reionization_zr", reionization_zr);
  if (sage26_validate_reionization_redshifts(reionization_z0, reionization_zr) != 0) {
    return -1;
  }
  REIONIZATION_A0 = 1.0 / (1.0 + reionization_z0);
  REIONIZATION_AR = 1.0 / (1.0 + reionization_zr);

  /* Ordering: reionization writes HaloBaryonFraction, so it must run before any same-phase
     consumer. sage26_prepare_infall_budget is the pre_timestep consumer; later-phase consumers
     (e.g. sage26_satellite_stripping) are structurally guaranteed to run after pre_timestep. */
  if (module_configured_in_phase("sage26_prepare_infall_budget", MimicConfig.pre_timestep,
                                 MimicConfig.num_pre_timestep, PROCESSING_MODE_FULL_HALO) &&
      !module_precedes_in_phase("sage26_reionization", "sage26_prepare_infall_budget",
                                MimicConfig.pre_timestep, MimicConfig.num_pre_timestep)) {
    ERROR_LOG("sage26_reionization must run before sage26_prepare_infall_budget in pre_timestep — "
              "it sets HaloBaryonFraction that the infall budget reads");
    return -1;
  }

  VERBOSE_LOG("SAGE reionization module initialized");
  VERBOSE_LOG("  GlobalBaryonFraction = %.4f", GLOBAL_BARYON_FRAC);
  VERBOSE_LOG("  Reionization_z0 = %g, Reionization_zr = %g", reionization_z0, reionization_zr);
  VERBOSE_LOG("  Physics: HaloBaryonFraction = GlobalBaryonFraction * f_reion(Mvir, z)");

  return 0;
}

int sage26_reionization_process(struct ModuleContext *ctx, struct Halo *halos, int ngal) {
  if (halos == NULL || ngal <= 0) {
    return 0;
  }

  for (int i = 0; i < ngal; i++) {
    if (halos[i].galaxy == NULL || halos[i].Type == 3) {
      continue;
    }

    /* Centrals and satellites alike use their own Mvir, as SAGE26 does. The formula is
     * evaluated for every Mvir with no gate: Mvir = 0 (an orphan) gives 1 / inf = 0.
     * SAGE parity: Mvir is read as the float SAGE26 holds. */
    const double reionization_modifier = do_reionization(ctx, ctx->redshift, (float)halos[i].Mvir);
    halos[i].galaxy->HaloBaryonFraction = reionization_modifier * GLOBAL_BARYON_FRAC;

    DEBUG_LOG("Halo %d (Type=%d): Mvir=%.3e, f_reion=%.4f, HaloBaryonFraction=%.4f, z=%.3f", i,
              halos[i].Type, halos[i].Mvir, reionization_modifier,
              halos[i].galaxy->HaloBaryonFraction, ctx->redshift);
  }

  return 0;
}

int sage26_reionization_cleanup(void) {
  VERBOSE_LOG("SAGE reionization module cleaned up");
  return 0;
}
