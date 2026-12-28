/**
 * @file    sage26rate_satellite_stripping.c
 * @brief   SAGE26 satellite stripping module - environmental gas stripping from satellites
 *
 * Implements SAGE26's strip_from_satellite: each substep a live Type 1 satellite gives the FoF
 * central excess * (1 - exp(-dt / t_strip)) of its baryon excess over HaloBaryonFraction * Mvir,
 * where dt is the satellite's own interval dT over the substep count and t_strip = Rvir / Vvir its
 * dynamical time (the whole excess when Rvir or Vvir is not positive). The excess is recomputed
 * every substep, so while stripping alone changes it over the interval and no gas cap binds, the
 * fractions compose to 1 - exp(-dT / t_strip) whatever the substep count; anything else that
 * changes the excess between substeps, or a binding gas cap, breaks that. A binding metal cap
 * leaves the gas composing and lowers only the metals moved. HaloBaryonFraction is the
 * satellite's own reionization_modifier * BaryonFrac, carried from sage26rate_reionization. The
 * required parameter CGMrecipeOn selects the reservoirs: with CGMrecipeOn 1 the gas is taken from
 * the satellite's CGM pair if the satellite is in the CGM regime (its own Regime 0) and given to
 * the central's CGM pair if the central is (the central's Regime 0), each independently, and from
 * or to the hot pair otherwise; with CGMrecipeOn 0 both are the hot pair. The central is credited
 * the metals the satellite is debited.
 *
 * Reference: Gnedin (2000), Kravtsov et al. (2004), Croton et al. (2006, 2016)
 *
 * Physics from SAGE26 (MIT; Copyright (c) 2019-2026 Semi-Analytic Galaxy Evolution (SAGE)); see
 * models/sage26rate/LICENSE-SAGE26.
 */

#include <math.h>

#include "error.h"
#include "module_system/parameter_helpers.h"
#include "shared/metallicity.h"
#include "shared/sage_cgm_routing.h"
#include "shared/time_parity.h"
#include "module_interface.h"
#include "module_registry.h"
#include "types.h"

// ============================================================================
// MODULE PARAMETERS
// ============================================================================

#define MODULE_NAME "sage26rate_satellite_stripping"

static double GLOBAL_BARYON_FRAC;

/* SAGE26's CGMrecipeOn (0 hot-gas routing, 1 regime-aware CGM routing), required and
 * checked at init */
static int CGM_RECIPE_ON;

// ============================================================================
// MODULE LIFECYCLE FUNCTIONS
// ============================================================================

int sage26rate_satellite_stripping_init(void) {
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
 * SAGE parity: Mvir, Rvir, Vvir and the satellite's baryon sum (its CGM term included) are float
 * values and float arithmetic, as SAGE26 holds them; the sum and Rvir / Vvir are widened to double.
 */
int sage26rate_satellite_stripping_process(struct ModuleContext *ctx, struct Halo *halos,
                                           int ngal) {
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

  // The core always supplies the FoF central, whose galaxy exists
  if (ctx == NULL || ctx->central_galaxy == NULL || ctx->central_galaxy->galaxy == NULL) {
    ERROR_LOG("No FoF central available for stripping target (halo %lld)", halo->HaloNr);
    return -1;
  }

  struct GalaxyData *sat_gal = halo->galaxy;
  struct GalaxyData *cen_gal = ctx->central_galaxy->galaxy;

  // dt is the satellite's own interval over the substep count
  double dt = 0.0;
  const enum MimicObjectTimeStatus dt_status = mimic_object_substep_dt(halo, ctx, &dt);
  if (dt_status == MIMIC_OBJECT_TIME_SKIP_INITIAL) {
    // No interval at the first snapshot, where SAGE26 runs no substep physics
    return 0;
  }
  if (dt_status != MIMIC_OBJECT_TIME_OK) {
    ERROR_LOG("Invalid satellite-stripping dt for halo %lld (SnapNum=%d, dT=%.3e, num_substeps=%d, "
              "status=%s)",
              halo->HaloNr, halo->SnapNum, halo->dT, ctx->num_substeps,
              mimic_object_time_status_str(dt_status));
    return -1;
  }

  /* The satellite's evaluated reionization_modifier * BaryonFrac, used as SAGE26
   * uses it even when zero. Only the -1.0 sentinel
   * (sage26rate_reionization not configured: SAGE26 ReionizationOn 0, modifier 1.0)
   * selects the global fraction. */
  const double halo_baryon_frac =
      (sat_gal->HaloBaryonFraction == -1.0) ? GLOBAL_BARYON_FRAC : sat_gal->HaloBaryonFraction;

  /* The baryon sum is float arithmetic, rounded once to double */
  const double sat_baryons = sat_gal->StellarMass + sat_gal->ColdGas + sat_gal->HotGas +
                             sat_gal->CGMgas + sat_gal->EjectedGas + sat_gal->BlackHoleMass +
                             sat_gal->ICS;

  const float sat_mvir = (float)halo->Mvir;
  const double excess = sat_baryons - halo_baryon_frac * sat_mvir;

  // t_strip uses the stored Rvir and Vvir, which the core refreshes only when Mvir grows, as
  // SAGE26 does
  const float sat_rvir = (float)halo->Rvir;
  const float sat_vvir = (float)halo->Vvir;

  // With no dynamical time to wait for, the whole excess goes
  double strip_fraction = 1.0;
  if (sat_rvir > 0.0 && sat_vvir > 0.0) {
    const double t_strip = sat_rvir / sat_vvir;
    strip_fraction = 1.0 - exp(-dt / t_strip);
  }
  double stripped_gas = excess * strip_fraction;

  if (stripped_gas > 0.0) {
    /* The source pair follows the satellite's regime and the destination pair the central's,
     * chosen independently */
    const int take_from_cgm = mimic_sage_cgm_reservoir_selected(CGM_RECIPE_ON, sat_gal->Regime);
    const int give_to_cgm = mimic_sage_cgm_reservoir_selected(CGM_RECIPE_ON, cen_gal->Regime);

    float *const sat_gas = take_from_cgm ? &sat_gal->CGMgas : &sat_gal->HotGas;
    float *const sat_metals = take_from_cgm ? &sat_gal->MetalsCGMgas : &sat_gal->MetalsHotGas;

    // The double metallicity of the source pair, and the metals of the uncapped gas, formed
    // before the gas cap
    const double metallicity = mimic_get_metallicity(*sat_gas, *sat_metals);
    double stripped_gas_metals = stripped_gas * metallicity;

    // The gas and the source metal debit are capped independently
    if (stripped_gas > *sat_gas)
      stripped_gas = *sat_gas;
    if (stripped_gas_metals > *sat_metals)
      stripped_gas_metals = *sat_metals;

    *sat_gas -= stripped_gas;
    *sat_metals -= stripped_gas_metals;

    // The central is credited exactly the metals the satellite is debited
    if (give_to_cgm) {
      cen_gal->CGMgas += stripped_gas;
      cen_gal->MetalsCGMgas += stripped_gas_metals;
    } else {
      cen_gal->HotGas += stripped_gas;
      cen_gal->MetalsHotGas += stripped_gas_metals;
    }
  }

  return 0;
}

int sage26rate_satellite_stripping_cleanup(void) {
  VERBOSE_LOG("SAGE satellite stripping module cleaned up");
  return 0;
}
