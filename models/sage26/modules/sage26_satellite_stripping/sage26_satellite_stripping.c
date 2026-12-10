/**
 * @file    sage26_satellite_stripping.c
 * @brief   SAGE26 satellite stripping module - environmental gas stripping from satellites
 *
 * Implements SAGE26's strip_from_satellite: each substep a live Type 1 satellite gives the FoF
 * central 1/N of its baryon excess over HaloBaryonFraction * Mvir. HaloBaryonFraction is the
 * satellite's own reionization_modifier * BaryonFrac, carried from sage26_reionization. The
 * required parameter CGMrecipeOn selects the reservoirs: with CGMrecipeOn 1 the gas is taken from
 * the satellite's CGM pair if the satellite is in the CGM regime (its own Regime 0) and given to
 * the central's CGM pair if the central is (the central's Regime 0), each independently, and from
 * or to the hot pair otherwise; with CGMrecipeOn 0 both are the hot pair.
 *
 * Reference: Gnedin (2000), Kravtsov et al. (2004), Croton et al. (2006, 2016)
 *
 * Physics from SAGE26 (MIT; Copyright (c) 2019-2026 Semi-Analytic Galaxy Evolution (SAGE)); see
 * models/sage26/LICENSE-SAGE26.
 */

#include "error.h"
#include "module_system/parameter_helpers.h"
#include "shared/metallicity.h"
#include "shared/sage_cgm_routing.h"
#include "module_interface.h"
#include "module_registry.h"
#include "types.h"

// ============================================================================
// MODULE PARAMETERS
// ============================================================================

#define MODULE_NAME "sage26_satellite_stripping"

static double GLOBAL_BARYON_FRAC;

/* SAGE26's CGMrecipeOn (0 hot-gas routing, 1 regime-aware CGM routing), required and
 * checked at init */
static int CGM_RECIPE_ON;

// ============================================================================
// MODULE LIFECYCLE FUNCTIONS
// ============================================================================

int sage26_satellite_stripping_init(void) {
  /* Required, no default: a missing key fails here */
  LOAD_PARAM_INT("CGMrecipeOn", CGM_RECIPE_ON);
  if (mimic_sage_validate_cgm_recipe_on(MODULE_NAME, CGM_RECIPE_ON) != 0) {
    return -1;
  }

  LOAD_AND_VALIDATE_RANGE_EXCLUSIVE("GlobalBaryonFraction", GLOBAL_BARYON_FRAC, 0.0, 1.0,
                                    "cosmic baryon fraction must be physical");

  VERBOSE_LOG("SAGE satellite stripping module initialized");
  VERBOSE_LOG("  GlobalBaryonFraction = %.4f", GLOBAL_BARYON_FRAC);
  VERBOSE_LOG("  CGMrecipeOn = %d", CGM_RECIPE_ON);

  return 0;
}

/**
 * SAGE parity: Mvir and the satellite's baryon sum (its CGM term included) are float values and
 * float arithmetic, as SAGE26 holds them; the sum is rounded once to double.
 */
int sage26_satellite_stripping_process(struct ModuleContext *ctx, struct Halo *halos, int ngal) {
  // Stripping runs by galaxy, so a Type 1 is stripped just before it cools, as in SAGE26's galaxy
  // loop
  if (ngal != 1) {
    ERROR_LOG("process_by_galaxy expects ngal=1, got %d", ngal);
    return -1;
  }

  struct Halo *halo = &halos[0];

  // Every live Type 1 satellite is stripped, whatever its hot gas
  if (halo->galaxy == NULL || halo->Type != 1) {
    return 0;
  }

  if (ctx == NULL || ctx->central_galaxy == NULL || ctx->central_galaxy->galaxy == NULL) {
    DEBUG_LOG("No FOF central available for stripping target");
    return 0;
  }

  struct GalaxyData *sat_gal = halo->galaxy;
  struct GalaxyData *cen_gal = ctx->central_galaxy->galaxy;

  /* The satellite's evaluated reionization_modifier * BaryonFrac, used as SAGE26
   * uses it even when zero. Only the -1.0 sentinel
   * (sage26_reionization not configured: SAGE26 ReionizationOn 0, modifier 1.0)
   * selects the global fraction. */
  const double halo_baryon_frac =
      (sat_gal->HaloBaryonFraction == -1.0) ? GLOBAL_BARYON_FRAC : sat_gal->HaloBaryonFraction;

  /* The baryon sum is float arithmetic, rounded once to double */
  const double satBaryons = sat_gal->StellarMass + sat_gal->ColdGas + sat_gal->HotGas +
                            sat_gal->CGMgas + sat_gal->EjectedGas + sat_gal->BlackHoleMass +
                            sat_gal->ICS;

  const float sat_Mvir = (float)halo->Mvir;

  /* SAGE parity: the recomputed excess is divided by the substep count every substep, so one
   * interval strips 1-(1-1/N)^N */
  double strippedGas = -1.0 * (halo_baryon_frac * sat_Mvir - satBaryons) / ctx->num_substeps;

  if (strippedGas > 0.0) {
    /* The source pair follows the satellite's regime and the destination pair the central's,
     * chosen independently */
    const int take_from_cgm =
        (CGM_RECIPE_ON == MIMIC_SAGE_CGM_RECIPE_ON && sat_gal->Regime == MIMIC_SAGE_REGIME_CGM);
    const int give_to_cgm =
        (CGM_RECIPE_ON == MIMIC_SAGE_CGM_RECIPE_ON && cen_gal->Regime == MIMIC_SAGE_REGIME_CGM);

    float *const sat_gas = take_from_cgm ? &sat_gal->CGMgas : &sat_gal->HotGas;
    float *const sat_metals = take_from_cgm ? &sat_gal->MetalsCGMgas : &sat_gal->MetalsHotGas;

    // The double metallicity of the source pair, and the metals of the uncapped gas, formed
    // before the gas cap
    const double metallicity = mimic_get_metallicity(*sat_gas, *sat_metals);
    double strippedGasMetals = strippedGas * metallicity;

    // The gas and the source metal debit are capped independently
    if (strippedGas > *sat_gas)
      strippedGas = *sat_gas;
    if (strippedGasMetals > *sat_metals)
      strippedGasMetals = *sat_metals;

    *sat_gas -= strippedGas;
    *sat_metals -= strippedGasMetals;

    /* SAGE parity: asymmetric metal transfer: the debit is capped at the satellite's metals, the
     * credit is the clamped gas times the original metallicity */
    if (give_to_cgm) {
      cen_gal->CGMgas += strippedGas;
      cen_gal->MetalsCGMgas += strippedGas * metallicity;
    } else {
      cen_gal->HotGas += strippedGas;
      cen_gal->MetalsHotGas += strippedGas * metallicity;
    }
  }

  return 0;
}

int sage26_satellite_stripping_cleanup(void) {
  VERBOSE_LOG("SAGE satellite stripping module cleaned up");
  return 0;
}
