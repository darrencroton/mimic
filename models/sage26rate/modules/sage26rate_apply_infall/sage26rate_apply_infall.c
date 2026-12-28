/**
 * @file    sage26rate_apply_infall.c
 * @brief   SAGE26 infall application - distributes infalling gas budget to the central's hot or
 * CGM reservoir over substeps
 *
 * Distributes the infalling gas budget from sage26rate_prepare_infall_budget to the central's
 * selected reservoir, with metallicity tracking; negative infall (mass loss) removes from the
 * ejected reservoir first. The FoF central's interval decides the share: one share of the budget
 * per substep when it is positive, the whole budget once on the first substep at the first-snapshot
 * boundary state (SnapNum < 0, dT not positive), and an error at any other non-positive interval.
 * CGMrecipeOn selects the reservoir: the CGM pair with CGMrecipeOn 1 and Regime 0, the hot pair
 * otherwise. Implements SAGE26's add_infall_to_hot.
 *
 * Reference: Croton et al. (2006, 2016)
 *
 * Physics from SAGE26 (MIT; Copyright (c) 2019-2026 Semi-Analytic Galaxy Evolution (SAGE)); see
 * models/sage26rate/LICENSE-SAGE26.
 */

#include "constants.h"
#include "error.h"
#include "globals.h"
#include "shared/central_link.h"
#include "shared/metallicity.h"
#include "shared/sage_cgm_routing.h"
#include "shared/time_parity.h"
#include "module_system/parameter_helpers.h"
#include "module_interface.h"
#include "module_registry.h"
#include "numeric.h"
#include "types.h"

// ============================================================================
// MODULE PARAMETERS
// ============================================================================

#define MODULE_NAME "sage26rate_apply_infall"

/* SAGE26's CGMrecipeOn (0 hot-gas routing, 1 regime-aware CGM routing), required and
 * checked at init */
static int CGM_RECIPE_ON;

// ============================================================================
// MODULE LIFECYCLE FUNCTIONS
// ============================================================================

int sage26rate_apply_infall_init(void) {
  /* Required, no default: a missing key fails here */
  LOAD_PARAM_INT("CGMrecipeOn", CGM_RECIPE_ON);
  if (mimic_sage_validate_cgm_recipe_on(MODULE_NAME, CGM_RECIPE_ON) != 0) {
    return -1;
  }

  /* Dependency check: sage26rate_prepare_infall_budget must be present in pre_timestep */
  if (!module_configured_in_phase("sage26rate_prepare_infall_budget", MimicConfig.pre_timestep,
                                  MimicConfig.num_pre_timestep, PROCESSING_MODE_FULL_HALO)) {
    ERROR_LOG("sage26rate_apply_infall requires sage26rate_prepare_infall_budget in "
              "pre_timestep as process_full_halo — InfallingGas will be 0 "
              "without it, producing no infall");
    return -1;
  }

  VERBOSE_LOG("SAGE apply infall module initialized");
  VERBOSE_LOG("  CGMrecipeOn = %d", CGM_RECIPE_ON);
  return 0;
}

int sage26rate_apply_infall_process(struct ModuleContext *ctx, struct Halo *halos, int ngal) {
  if (halos == NULL || ngal <= 0) {
    return 0;
  }

  // No FoF central is a legal no-op (the tree build enforces centrals upstream)
  const int central_idx = mimic_find_fof_central_index(halos, ngal);
  if (central_idx == -1) {
    return 0;
  }

  if (halos[central_idx].galaxy == NULL) {
    ERROR_LOG("Central galaxy (index %d) has NULL galaxy data", central_idx);
    return -1;
  }

  struct Halo *const central = &halos[central_idx];
  struct GalaxyData *galaxy = central->galaxy;

  // The FoF central's interval decides the share: one per substep over a positive interval, the
  // whole budget once, on the first substep, at the first-snapshot boundary state. Only the
  // status is used: the share is InfallingGas / num_substeps, not a function of dt
  double dt = 0.0;
  const enum MimicObjectTimeStatus dt_status = mimic_object_substep_dt(central, ctx, &dt);
  double infallingGas = 0.0;
  if (dt_status == MIMIC_OBJECT_TIME_OK) {
    infallingGas = galaxy->InfallingGas / (double)ctx->num_substeps;
  } else if (dt_status == MIMIC_OBJECT_TIME_SKIP_INITIAL) {
    if (ctx->substep_number != 0) {
      return 0;
    }
    infallingGas = galaxy->InfallingGas;
  } else {
    ERROR_LOG("Invalid infall dt for halo %lld (SnapNum=%d, dT=%.3e, num_substeps=%d, status=%s)",
              central->HaloNr, central->SnapNum, central->dT,
              (ctx != NULL) ? ctx->num_substeps : -1, mimic_object_time_status_str(dt_status));
    return -1;
  }

  // Mass loss removes from the ejected gas first, then from the selected (CGM or hot) reservoir.
  // SAGE parity: when the ejected gas runs out, the residual passed on is the negative EjectedGas
  // rounded to float, not the double sum.
  if (infallingGas < 0.0 && galaxy->EjectedGas > 0.0f) {
    const float metallicity = mimic_get_metallicity(galaxy->EjectedGas, galaxy->MetalsEjectedGas);
    galaxy->MetalsEjectedGas += infallingGas * metallicity;
    if (galaxy->MetalsEjectedGas < 0.0f) {
      galaxy->MetalsEjectedGas = 0.0f;
    }

    galaxy->EjectedGas += infallingGas;
    if (galaxy->EjectedGas < 0.0f) {
      infallingGas = galaxy->EjectedGas;
      galaxy->EjectedGas = 0.0f;
      galaxy->MetalsEjectedGas = 0.0f;
    } else {
      infallingGas = 0.0;
    }
  }

  // The central's CGM pair for CGMrecipeOn 1 and Regime 0, else its hot pair. Both share one
  // arithmetic: the selected metals are debited only while positive and floored at zero, the
  // signed gas added, and both selected fields cleared if the gas becomes negative.
  const int to_cgm =
      (CGM_RECIPE_ON == MIMIC_SAGE_CGM_RECIPE_ON && galaxy->Regime == MIMIC_SAGE_REGIME_CGM);
  float *const gas = to_cgm ? &galaxy->CGMgas : &galaxy->HotGas;
  float *const metals = to_cgm ? &galaxy->MetalsCGMgas : &galaxy->MetalsHotGas;

  // If the halo has lost mass, debit the selected metals first
  if (infallingGas < 0.0 && *metals > 0.0f) {
    const float metallicity = mimic_get_metallicity(*gas, *metals);
    *metals += infallingGas * metallicity;
    if (*metals < 0.0f) {
      *metals = 0.0f;
    }
  }

  // Add (subtract) the infalling gas; a negative result clears both
  *gas += infallingGas;
  if (*gas < 0.0f) {
    *gas = 0.0f;
    *metals = 0.0f;
  }

  DEBUG_LOG("AddInfall: Mvir=%.3e, gas to reservoir=%.3e, %s=%.3e, substep=%d/%d", central->Mvir,
            infallingGas, to_cgm ? "CGMgas" : "HotGas", *gas, ctx->substep_number + 1,
            ctx->num_substeps);

  return 0;
}

int sage26rate_apply_infall_cleanup(void) {
  VERBOSE_LOG("SAGE apply infall module cleaned up");
  return 0;
}
