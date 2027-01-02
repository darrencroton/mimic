/**
 * @file    sage26_radio_mode_heating.c
 * @brief   SAGE26 radio-mode AGN heating: do_AGN_heating on the hot-cooling path
 *
 * Implements SAGE26's do_AGN_heating and its private agn_accretion_compute as cooling_recipe_hot
 * calls them with CGMrecipeOn 0. It reads the post-cap cooling mass and SAGE26's x and rcool
 * locals that sage26_calculate_cooling_budget carries (CoolingGas, CoolingX, Rcool), suppresses
 * the mass by the earlier heating radius, grows the black hole from the hot gas (booking the
 * accretion in RadioModeBHaccretionMass and RadioModeBHaccretionMassUncapped), ratchets Rheat,
 * accumulates Heating undivided, and writes the suppressed mass back into CoolingGas for
 * sage26_apply_cooling.
 *
 * The arithmetic is shared/sage_cooling_physics.h's mimic_sage_do_agn_heating_hot and
 * mimic_sage_agn_accretion_compute, called with CGMrecipeOn 0. With CGMrecipeOn 1 SAGE26's
 * do_AGN_heating adds the 0.99 * rcool saturation, which applies there:
 * sage26_regime_aware_cooling calls those helpers with CGMrecipeOn 1 inside SAGE26's regime-aware
 * cooling, and this module then writes nothing, as sage26_calculate_cooling_budget carries
 * CoolingGas 0 and the gate below returns.
 *
 * AGNrecipe 2 selects SAGE26's Bondi-Hoyle accretion and 0 turns the radio mode off. SAGE26's
 * empirical (1) and cold-cloud (3) rates are not supported; they are refused at initialisation
 * (shared/sage_agn_recipe.h).
 *
 * PublishedRadioHeating 1 acts in sage26_regime_aware_cooling alone. This module reads it because
 * it widens the range of RadioModeEfficiency, which both read, and refuses it with CGMrecipeOn 0,
 * where this module's heating acts and is SAGE26's.
 *
 * Reference: Croton et al. (2006, 2016)
 *
 * Physics from SAGE26 (MIT; Copyright (c) 2019-2026 Semi-Analytic Galaxy Evolution (SAGE)); see
 * models/sage26/LICENSE-SAGE26.
 */

#include <math.h>

#include <stdbool.h>
#include "constants.h"
#include "error.h"
#include "globals.h"
#include "shared/sage_agn_recipe.h"
#include "shared/sage_constants.h"
#include "shared/sage_cooling_physics.h"
#include "shared/time_parity.h"
#include "module_system/parameter_helpers.h"
#include "module_interface.h"
#include "module_registry.h"
#include "types.h"

// ============================================================================
// MODULE PARAMETERS
// ============================================================================

static double RADIO_MODE_EFFICIENCY;
static int AGN_RECIPE_ON;
static int PUBLISHED_RADIO_HEATING;

// ============================================================================
// MODULE LIFECYCLE FUNCTIONS
// ============================================================================

int sage26_radio_mode_heating_init(void) {
  LOAD_PARAM_INT("AGNrecipe", AGN_RECIPE_ON);
  if (mimic_sage_validate_agn_recipe("sage26_radio_mode_heating", AGN_RECIPE_ON) != 0) {
    return -1;
  }
  /* Optional: absent means 0, SAGE26's heating. CGMrecipeOn is read only for its refusal */
  PUBLISHED_RADIO_HEATING = 0;
  if (model_has_param("PublishedRadioHeating")) {
    LOAD_PARAM_INT("PublishedRadioHeating", PUBLISHED_RADIO_HEATING);
  }
  int cgm_recipe_on = 0;
  if (PUBLISHED_RADIO_HEATING == 1) {
    LOAD_PARAM_INT("CGMrecipeOn", cgm_recipe_on);
  }
  if (mimic_sage_validate_published_radio_heating("sage26_radio_mode_heating",
                                                  PUBLISHED_RADIO_HEATING, AGN_RECIPE_ON,
                                                  cgm_recipe_on) != 0) {
    return -1;
  }
  LOAD_AND_VALIDATE_RANGE_INCLUSIVE("RadioModeEfficiency", RADIO_MODE_EFFICIENCY, 0.0,
                                    mimic_sage_radio_mode_efficiency_max(PUBLISHED_RADIO_HEATING),
                                    "AGN radio mode heating efficiency");

  /* Placement, checked in every substep phase that holds this module when the partner is
   * configured: the budget, whose cooling values this module reads, before it, and the apply
   * step, which commits the suppressed mass, after it, in that same phase (a second entry of
   * this module in another phase is held to the same order there) */
  const bool budget_configured = module_configured_anywhere("sage26_calculate_cooling_budget");
  const bool apply_configured = module_configured_anywhere("sage26_apply_cooling");
  for (int p = 0; p < MimicConfig.num_substep_phases; p++) {
    const struct ModulePhaseConfig *phase = &MimicConfig.substep_phases[p];
    if (!module_configured_in_phase("sage26_radio_mode_heating", phase->modules, phase->num_modules,
                                    PROCESSING_MODE_BY_GALAXY)) {
      continue;
    }
    if (budget_configured &&
        !module_precedes_in_phase("sage26_calculate_cooling_budget", "sage26_radio_mode_heating",
                                  phase->modules, phase->num_modules)) {
      ERROR_LOG("sage26_radio_mode_heating requires sage26_calculate_cooling_budget to precede it "
                "in substep phase '%s' — "
                "otherwise it reads the previous substep's cooling",
                phase->name);
      return -1;
    }
    if (apply_configured &&
        !module_precedes_in_phase("sage26_radio_mode_heating", "sage26_apply_cooling",
                                  phase->modules, phase->num_modules)) {
      ERROR_LOG("sage26_radio_mode_heating must precede sage26_apply_cooling in substep phase '%s' "
                "— otherwise the apply "
                "step commits the unsuppressed cooling",
                phase->name);
      return -1;
    }
  }

  VERBOSE_LOG("SAGE radio-mode AGN heating module initialized");
  VERBOSE_LOG("  RadioModeEfficiency = %.4f", RADIO_MODE_EFFICIENCY);
  VERBOSE_LOG("  AGNrecipe = %d (0=off, 2=Bondi)", AGN_RECIPE_ON);
  VERBOSE_LOG("  PublishedRadioHeating = %d (1 acts in sage26_regime_aware_cooling)",
              PUBLISHED_RADIO_HEATING);
  return 0;
}

int sage26_radio_mode_heating_process(struct ModuleContext *ctx, struct Halo *halos, int ngal) {
  double dt_obj = 0.0;
  enum MimicObjectTimeStatus dt_status;

  if (ngal != 1) {
    ERROR_LOG("process_by_galaxy expects ngal=1, got %d", ngal);
    return -1;
  }

  struct Halo *halo = &halos[0];

  // Radio-mode heating suppresses each non-merged galaxy's own cooling with its own black hole,
  // Type 2 orphans included
  if (halo->galaxy == NULL) {
    return 0;
  }

  struct GalaxyData *galaxy = halo->galaxy;

  // SAGE26 calls do_AGN_heating only with AGNrecipeOn > 0 and a positive post-cap cooling mass;
  // otherwise every field, the carried mass included, is left as it is. With CGMrecipeOn 1 the
  // budget carries CoolingGas 0, so this module writes nothing (sage26_regime_aware_cooling runs
  // the hot recipe's AGN call itself).
  if (!(AGN_RECIPE_ON > 0 && galaxy->CoolingGas > 0.0)) {
    return 0;
  }

  dt_status = mimic_object_substep_dt(halo, ctx, &dt_obj);
  if (dt_status == MIMIC_OBJECT_TIME_SKIP_INITIAL) {
    return 0;
  }
  if (dt_status != MIMIC_OBJECT_TIME_OK) {
    ERROR_LOG(
        "Invalid radio-mode dt for halo %lld (SnapNum=%d, dT=%.3e, num_substeps=%d, status=%s)",
        halo->HaloNr, halo->SnapNum, halo->dT, (ctx != NULL) ? ctx->num_substeps : -1,
        mimic_object_time_status_str(dt_status));
    return -1;
  }

  // The suppressed mass replaces the post-cap mass for sage26_apply_cooling
  // (SAGE26's do_AGN_heating with CGMrecipeOn 0: no 0.99 * rcool saturation; with CGMrecipeOn 1
  // it applies, in sage26_regime_aware_cooling's call of the same helper)
  galaxy->CoolingGas = mimic_sage_do_agn_heating_hot(
      halo, ctx->params, AGN_RECIPE_ON, RADIO_MODE_EFFICIENCY, 0, dt_obj, galaxy->CoolingGas,
      galaxy->CoolingX, galaxy->Rcool, NULL);

  return 0;
}

int sage26_radio_mode_heating_cleanup(void) {
  VERBOSE_LOG("SAGE radio-mode heating module cleaned up");
  return 0;
}
