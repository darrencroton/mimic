/**
 * @file    sage26_regime_aware_cooling.c
 * @brief   SAGE26 regime-aware cooling: cooling_recipe_regime_aware as one by-galaxy transaction
 *
 * Implements SAGE26's cooling_recipe_regime_aware whole, which SAGE26 calls instead of
 * cooling_recipe_hot when CGMrecipeOn is 1. The module runs by galaxy in galaxy_physics
 * immediately after sage26_apply_cooling. With CGMrecipeOn 0 it writes nothing; with CGMrecipeOn
 * 1 sage26_calculate_cooling_budget writes only its no-cooling transport, so the radio and apply
 * modules write nothing, and this module owns every galaxy's cooling:
 *
 *   mdot_cool = mdot_stream = 0, RcoolToRvir = -1
 *   Regime 0:    CGMgas > 0 ? cooling_recipe_cgm : reset_cgm_diagnostics
 *   otherwise:   HotGas > 0 ? cooling_recipe_hot, then save the float tcool
 *                             when Vvir > 0 && tcool > 0
 *                CGMgas > 0 ? cooling_recipe_cgm
 *                           : reset_cgm_diagnostics if the hot diagnostics are invalid
 *                valid hot diagnostics: tcool = saved, tff = -1
 *   apply CGM, capped to CGMgas, then hot, capped to the HotGas the hot AGN left; a transfer that
 *   empties its reservoir moves all of the reservoir's metals
 *   CoolingRate = rate(CGM + hot)
 *
 * The recipes are the shared composed ones (shared/sage_cooling_physics.h:
 * mimic_sage_cooling_recipe_hot and mimic_sage_cooling_recipe_cgm). Only the hot recipe has a
 * radio-mode AGN call; the CGM recipe, in either regime, leaves the black hole, Heating and Rheat
 * as they are. Cooling and Heating accumulate inside the recipes, before the application caps.
 * Every wrapper local is local to the call; nothing is carried between modules. The hot recipe's
 * float mdot stores, both scaled to the applied rate after the reservoir cap and the AGN
 * suppression, go to the raw state properties mdot_cool_raw and mdot_stream_raw, which
 * sage26_finalize_cooling_heating converts to the output mdot fields.
 *
 * With the optional PublishedRadioHeating 1 mimic_sage_published_hot_cooling takes the place of
 * cooling_recipe_hot: the heating radius is measured against the full radiative cooling and acts at
 * once, on the radiative cooling only. The raw rates are then the radiative rate reduced by the
 * heating radius and the stream rate, which it does not reduce, both scaled where the limit to the
 * gas available binds. The rest of the transaction is the same.
 *
 * Reference: Croton et al. (2006, 2016); Dekel & Birnboim (2006); Carr et al. (2023)
 *
 * Physics from SAGE26 (MIT; Copyright (c) 2019-2026 Semi-Analytic Galaxy Evolution (SAGE)); see
 * models/sage26/LICENSE-SAGE26.
 */

#include <math.h>
#include <stddef.h>
#include <string.h>

#include "constants.h"
#include "error.h"
#include "globals.h"
#include "module_interface.h"
#include "module_registry.h"
#include "module_system/parameter_helpers.h"
#include "shared/metallicity.h"
#include "shared/sage_agn_recipe.h"
#include "shared/sage_cgm_routing.h"
#include "shared/sage_constants.h"
#include "shared/sage_cooling_physics.h"
#include "shared/time_parity.h"
#include "types.h"

#include "sage26_regime_aware_cooling.h"

// ============================================================================
// MODULE PARAMETERS
// ============================================================================

#define MODULE_NAME "sage26_regime_aware_cooling"

/* SAGE26's CGMrecipeOn (0 off, 1 on), required and checked at init */
static int CGM_RECIPE_ON;

/* SAGE26's MShockMsun, the streams' shock mass in physical Msun (no h), required, positive and
 * finite; SAGE26's default is 6.0e11 */
static double MSHOCK_MSUN;

/* SAGE26's AGNrecipeOn (the package's AGNrecipe, 0 or 2, refused otherwise) and
 * RadioModeEfficiency, as sage26_radio_mode_heating reads them */
static int AGN_RECIPE_ON;
static double RADIO_MODE_EFFICIENCY;

/* The package's own switch, optional: 0 (also when absent) SAGE26's hot recipe, 1 the published
 * heating radius and cold streams */
static int PUBLISHED_RADIO_HEATING;

// ============================================================================
// HELPER FUNCTIONS
// ============================================================================

/**
 * @brief With CGMrecipeOn 1, require exactly one entry, immediately after sage26_apply_cooling
 *
 * SAGE26 cools each galaxy once per substep, in cooling_recipe_regime_aware, at the point of the
 * substep where the classic trio runs: the module must have exactly one entry, in a substep phase
 * (galaxy_physics in the run files), as process_by_galaxy, directly after sage26_apply_cooling's
 * by-galaxy entry, and none in pre_timestep or post_timestep. The entries are counted with the
 * registry's phase queries; the adjacency is read from the phase's entry list.
 *
 * @return 0 when placed correctly; -1 otherwise
 */
static int validate_placement(void) {
  const int pre_entries =
      module_count_phase_entries(MODULE_NAME, MimicConfig.pre_timestep,
                                 MimicConfig.num_pre_timestep, PROCESSING_MODE_BY_GALAXY, NULL);
  const int post_entries =
      module_count_phase_entries(MODULE_NAME, MimicConfig.post_timestep,
                                 MimicConfig.num_post_timestep, PROCESSING_MODE_BY_GALAXY, NULL);
  int substep_entries = 0;
  int by_galaxy_entries = 0;
  int after_apply = 0;
  for (int p = 0; p < MimicConfig.num_substep_phases; p++) {
    const struct ModulePhaseConfig *phase = &MimicConfig.substep_phases[p];
    int matching = 0;
    substep_entries += module_count_phase_entries(MODULE_NAME, phase->modules, phase->num_modules,
                                                  PROCESSING_MODE_BY_GALAXY, &matching);
    by_galaxy_entries += matching;
    for (int i = 1; i < phase->num_modules; i++) {
      const struct PhaseModuleConfig *entry = &phase->modules[i];
      const struct PhaseModuleConfig *previous = &phase->modules[i - 1];
      if (entry->module_name != NULL && previous->module_name != NULL &&
          strcmp(entry->module_name, MODULE_NAME) == 0 &&
          entry->processing_mode == PROCESSING_MODE_BY_GALAXY &&
          strcmp(previous->module_name, "sage26_apply_cooling") == 0 &&
          previous->processing_mode == PROCESSING_MODE_BY_GALAXY) {
        after_apply = 1;
      }
    }
  }
  if (pre_entries != 0 || post_entries != 0 || substep_entries != 1 || by_galaxy_entries != 1) {
    ERROR_LOG("%s must be configured exactly once, as process_by_galaxy in a substep phase "
              "(galaxy_physics in the run files), with CGMrecipeOn 1 (found %d substep-phase "
              "entries, %d as process_by_galaxy, %d in pre_timestep, %d in post_timestep): SAGE26 "
              "cools each galaxy once per substep",
              MODULE_NAME, substep_entries, by_galaxy_entries, pre_entries, post_entries);
    return -1;
  }
  if (!after_apply) {
    ERROR_LOG("%s must run immediately after sage26_apply_cooling (process_by_galaxy) in the same "
              "substep phase, with CGMrecipeOn 1: it takes the classic cooling trio's "
              "place",
              MODULE_NAME);
    return -1;
  }
  return 0;
}

/**
 * @brief SAGE26's static reset_cgm_diagnostics
 *
 * Writes exactly tcool 0, tff -1 and RcoolToRvir -1; no mass or energy.
 */
static void reset_cgm_diagnostics(struct GalaxyData *galaxy) {
  galaxy->tcool = 0.0f;
  galaxy->tff = -1.0f;
  galaxy->RcoolToRvir = -1.0f;
}

/** @brief A trace with every field at its "not reached" value */
static void trace_init(struct Sage26RegimeAwareCoolingTrace *t) {
  memset(t, 0, sizeof(*t));
  t->hot_tcool = -1.0f;
  t->cgm_apply = SAGE26_RAC_APPLY_NOT_REACHED;
  t->hot_apply = SAGE26_RAC_APPLY_NOT_REACHED;
  t->cgm_metallicity = NAN;
  t->hot_metallicity = NAN;
  t->cgm_reservoir = NAN;
  t->hot_reservoir = NAN;
  t->hot_agn.suppressed = -1;
}

// ============================================================================
// THE TRANSACTION
// ============================================================================

int sage26_regime_aware_cooling_run(struct Halo *halo, const struct MimicConfig *params,
                                    const int snapshot,
                                    const struct Sage26RegimeAwareCoolingConfig *cfg,
                                    const double dt, struct Sage26RegimeAwareCoolingTrace *trace) {
  struct GalaxyData *galaxy = halo->galaxy;
  struct Sage26RegimeAwareCoolingTrace local;
  struct Sage26RegimeAwareCoolingTrace *t = (trace != NULL) ? trace : &local;
  trace_init(t);

  double cgm_cooling = 0.0;
  double hot_cooling = 0.0;
  float hot_tcool = -1.0f;
  int hot_diagnostics_valid = 0;

  // The float mdot rates are reset on every call and assigned only on the hot recipe's cold-stream
  // path below; here they are the raw state properties. RcoolToRvir is reset too: only the hot
  // recipe forms a cooling radius, so it stays -1 in Regime 0 and without hot gas
  galaxy->mdot_cool_raw = 0.0f;
  galaxy->mdot_stream_raw = 0.0f;
  galaxy->RcoolToRvir = -1.0f;

  if (galaxy->Regime == 0) {
    /* The CGM regime cools its CGM pair only */
    t->cgm_regime = 1;
    if (galaxy->CGMgas > 0.0) {
      cgm_cooling = mimic_sage_cooling_recipe_cgm(halo, params, dt, &t->cgm);
      t->cgm_called = 1;
    } else {
      reset_cgm_diagnostics(galaxy);
      t->reset_called = 1;
    }
  } else {
    /* The hot recipe and its AGN, then the hot diagnostics it left */
    if (galaxy->HotGas > 0.0) {
      const int status =
          (cfg->agn.published_heating == 1)
              ? mimic_sage_published_hot_cooling(halo, params, snapshot, cfg->agn.efficiency,
                                                 cfg->mshock_msun, dt, &t->hot, &hot_cooling)
              : mimic_sage_cooling_recipe_hot(halo, params, snapshot, &cfg->agn, cfg->cgm_recipe_on,
                                              cfg->mshock_msun, dt, &t->hot, &t->hot_agn,
                                              &hot_cooling);
      if (status != 0) {
        return -1; /* the snapshot has no redshift */
      }
      t->hot_called = 1;
      if (t->hot.branch == MIMIC_SAGE_HOT_BRANCH_STREAMS) {
        /* The float rates as the recipe applied them: SAGE26's AGN suppression reduces both, the
         * published heating only mdot_cool */
        galaxy->mdot_cool_raw = t->hot.stream.mdot_cool;
        galaxy->mdot_stream_raw = t->hot.stream.mdot_stream;
      }
      // "Valid" needs only Vvir > 0 and the float tcool > 0 after the hot call, not a positive
      // cooling mass or a completed lambda or rho_rcool step
      if ((float)halo->Vvir > 0.0 && galaxy->tcool > 0.0) {
        hot_tcool = galaxy->tcool;
        hot_diagnostics_valid = 1;
      }
    }

    // Residual CGM gas cools in a hot-regime galaxy too, with no AGN call; without CGM gas the
    // diagnostics are reset only when the hot ones are invalid
    if (galaxy->CGMgas > 0.0) {
      cgm_cooling = mimic_sage_cooling_recipe_cgm(halo, params, dt, &t->cgm);
      t->cgm_called = 1;
    } else if (!hot_diagnostics_valid) {
      reset_cgm_diagnostics(galaxy);
      t->reset_called = 1;
    }

    // Valid hot diagnostics restore the saved float tcool and set tff to -1, even after CGM
    // cooling wrote its own
    if (hot_diagnostics_valid) {
      galaxy->tcool = hot_tcool;
      galaxy->tff = -1.0f;
      t->restored = 1;
    }
  }
  t->hot_diagnostics_valid = hot_diagnostics_valid;
  t->hot_tcool = hot_tcool;
  t->hot_returned = hot_cooling;
  t->cgm_returned = cgm_cooling;

  // A transfer that empties its reservoir moves all of the reservoir's metals, as
  // cool_gas_onto_galaxy does, leaving no rounding residue; otherwise metallicity * mass moves
  if (cgm_cooling > 0.0) {
    t->cgm_apply = SAGE26_RAC_APPLY_UNCAPPED;
    t->cgm_reservoir = galaxy->CGMgas;
    if (cgm_cooling > galaxy->CGMgas) {
      cgm_cooling = galaxy->CGMgas;
      t->cgm_apply = SAGE26_RAC_APPLY_CAPPED;
    }
    const double metallicity = mimic_get_metallicity(galaxy->CGMgas, galaxy->MetalsCGMgas);
    const double cgm_metals =
        (cgm_cooling >= galaxy->CGMgas) ? galaxy->MetalsCGMgas : metallicity * cgm_cooling;
    galaxy->ColdGas += cgm_cooling;
    galaxy->MetalsColdGas += cgm_metals;
    galaxy->CGMgas -= cgm_cooling;
    galaxy->MetalsCGMgas -= cgm_metals;
    t->cgm_metallicity = metallicity;
  }

  if (hot_cooling > 0.0) {
    t->hot_apply = SAGE26_RAC_APPLY_UNCAPPED;
    t->hot_reservoir = galaxy->HotGas;
    if (hot_cooling > galaxy->HotGas) {
      hot_cooling = galaxy->HotGas;
      t->hot_apply = SAGE26_RAC_APPLY_CAPPED;
    }
    const double metallicity = mimic_get_metallicity(galaxy->HotGas, galaxy->MetalsHotGas);
    const double hot_metals =
        (hot_cooling >= galaxy->HotGas) ? galaxy->MetalsHotGas : metallicity * hot_cooling;
    galaxy->ColdGas += hot_cooling;
    galaxy->MetalsColdGas += hot_metals;
    galaxy->HotGas -= hot_cooling;
    galaxy->MetalsHotGas -= hot_metals;
    t->hot_metallicity = metallicity;
  }
  t->cgm_applied = cgm_cooling;
  t->hot_applied = hot_cooling;

  // CoolingRate is always overwritten with the total applied, after both caps, even where a
  // nested recipe returned early
  const double total_cooling = cgm_cooling + hot_cooling;
  galaxy->CoolingRate = mimic_sage_cooling_rate(total_cooling, dt, params);
  t->total_cooling = total_cooling;

  // SAGE26 ends the wrapper with XASSERT(total_cooling >= 0.0), which is omitted here: from a
  // valid state it cannot fire, since each recipe returns a non-negative mass and each applied
  // mass is capped to its non-negative reservoir
  return 0;
}

// ============================================================================
// MODULE LIFECYCLE FUNCTIONS
// ============================================================================

int sage26_regime_aware_cooling_init(void) {
  /* Required, no default: a missing key fails here */
  LOAD_PARAM_INT("CGMrecipeOn", CGM_RECIPE_ON);
  if (mimic_sage_validate_cgm_recipe_on(MODULE_NAME, CGM_RECIPE_ON) != 0) {
    return -1;
  }
  LOAD_PARAM_DOUBLE("MShockMsun", MSHOCK_MSUN);
  if (mimic_sage_validate_mshock_msun(MODULE_NAME, MSHOCK_MSUN) != 0) {
    return -1;
  }
  LOAD_PARAM_INT("AGNrecipe", AGN_RECIPE_ON);
  if (mimic_sage_validate_agn_recipe(MODULE_NAME, AGN_RECIPE_ON) != 0) {
    return -1;
  }
  PUBLISHED_RADIO_HEATING = 0;
  if (model_has_param("PublishedRadioHeating")) {
    LOAD_PARAM_INT("PublishedRadioHeating", PUBLISHED_RADIO_HEATING);
  }
  if (mimic_sage_validate_published_radio_heating(MODULE_NAME, PUBLISHED_RADIO_HEATING,
                                                  AGN_RECIPE_ON, CGM_RECIPE_ON) != 0) {
    return -1;
  }
  LOAD_AND_VALIDATE_RANGE_INCLUSIVE("RadioModeEfficiency", RADIO_MODE_EFFICIENCY, 0.0,
                                    mimic_sage_radio_mode_efficiency_max(PUBLISHED_RADIO_HEATING),
                                    "AGN radio mode heating efficiency");
  if (CGM_RECIPE_ON == 1 && validate_placement() != 0) {
    return -1;
  }

  VERBOSE_LOG("SAGE regime-aware cooling module initialized");
  VERBOSE_LOG("  CGMrecipeOn = %d%s", CGM_RECIPE_ON,
              CGM_RECIPE_ON == 0 ? " (writes nothing: the classic cooling modules cool)" : "");
  VERBOSE_LOG("  MShockMsun = %.6e Msun", MSHOCK_MSUN);
  VERBOSE_LOG("  AGNrecipe = %d, RadioModeEfficiency = %.4f", AGN_RECIPE_ON, RADIO_MODE_EFFICIENCY);
  VERBOSE_LOG("  PublishedRadioHeating = %d (0=SAGE26's heating, 1=the published heating)",
              PUBLISHED_RADIO_HEATING);
  return 0;
}

int sage26_regime_aware_cooling_process(struct ModuleContext *ctx, struct Halo *halos, int ngal) {
  if (ngal != 1) {
    ERROR_LOG("process_by_galaxy expects ngal=1, got %d", ngal);
    return -1;
  }

  // With CGMrecipeOn 0 SAGE26 calls cooling_recipe_hot, which the classic modules run; this module
  // writes nothing
  if (CGM_RECIPE_ON == 0) {
    return 0;
  }

  struct Halo *halo = &halos[0];

  // Cooling runs for every non-merged galaxy, Type 2 orphans included: SAGE26 calls cooling_recipe
  // for every galaxy with mergeType 0 before the merger pass
  if (halo->galaxy == NULL) {
    return 0;
  }

  double dt_obj = 0.0;
  const enum MimicObjectTimeStatus dt_status = mimic_object_substep_dt(halo, ctx, &dt_obj);
  if (dt_status == MIMIC_OBJECT_TIME_SKIP_INITIAL) {
    // No positive interval (the core's snapshot-zero birth, which SAGE26 evolves from z = 1000):
    // as the classic trio with CGMrecipeOn 0, which writes only its transport there, the
    // transaction reads no table and writes nothing
    return 0;
  }
  if (dt_status != MIMIC_OBJECT_TIME_OK) {
    ERROR_LOG("Invalid regime-aware cooling dt for halo %lld (SnapNum=%d, dT=%.3e, "
              "num_substeps=%d, status=%s)",
              halo->HaloNr, halo->SnapNum, halo->dT, (ctx != NULL) ? ctx->num_substeps : -1,
              mimic_object_time_status_str(dt_status));
    return -1;
  }

  struct Sage26RegimeAwareCoolingConfig cfg;
  cfg.cgm_recipe_on = CGM_RECIPE_ON;
  cfg.mshock_msun = MSHOCK_MSUN;
  cfg.agn.recipe = AGN_RECIPE_ON;
  cfg.agn.efficiency = RADIO_MODE_EFFICIENCY;
  cfg.agn.published_heating = PUBLISHED_RADIO_HEATING;
  if (sage26_regime_aware_cooling_run(halo, ctx->params, ctx->snapshot_number, &cfg, dt_obj,
                                      NULL) != 0) {
    ERROR_LOG("%s: halo %lld refused by the hot regime's cold streams: snapshot %d is "
              "outside the run's redshift table",
              MODULE_NAME, halo->HaloNr, ctx->snapshot_number);
    return -1;
  }
  return 0;
}

int sage26_regime_aware_cooling_cleanup(void) {
  VERBOSE_LOG("SAGE regime-aware cooling module cleaned up");
  return 0;
}
