/**
 * @file    sage26rate_regime_aware_cooling.c
 * @brief   SAGE26 regime-aware cooling: cooling_recipe_regime_aware as one by-galaxy transaction
 *
 * Implements SAGE26's cooling_recipe_regime_aware whole. The module runs by galaxy in a substep
 * phase and owns every galaxy's cooling:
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
 * mdot rates, scaled to the applied rate after the reservoir cap and the AGN suppression, go
 * to the raw state properties mdot_cool_raw and mdot_stream_raw, which
 * sage26rate_finalize_cooling_heating converts to the output mdot fields.
 *
 * Reference: Croton et al. (2006, 2016); Dekel & Birnboim (2006); Carr et al. (2023)
 *
 * Physics from SAGE26 (MIT; Copyright (c) 2019-2026 Semi-Analytic Galaxy Evolution (SAGE)); see
 * models/sage26rate/LICENSE-SAGE26.
 */

#include <math.h>
#include <string.h>

#include "constants.h"
#include "error.h"
#include "globals.h"
#include "module_interface.h"
#include "module_registry.h"
#include "module_system/parameter_helpers.h"
#include "shared/metallicity.h"
#include "shared/sage_cgm_routing.h"
#include "shared/sage_constants.h"
#include "shared/sage_cooling_physics.h"
#include "shared/time_parity.h"
#include "types.h"

#include "cooling_tables.h"
#include "sage26rate_regime_aware_cooling.h"

// ============================================================================
// MODULE PARAMETERS
// ============================================================================

#define MODULE_NAME "sage26rate_regime_aware_cooling"
#define CLASSIFIER_NAME "sage26rate_determine_regime"

/* SAGE26's MShockMsun, the streams' shock mass in physical Msun (no h), required, positive and
 * finite; SAGE26's default is 6.0e11 */
static double MSHOCK_MSUN;

/* SAGE26's RadioModeEfficiency, the efficiency of the hot recipe's radio-mode accretion */
static double RADIO_MODE_EFFICIENCY;

// ============================================================================
// HELPER FUNCTIONS
// ============================================================================

/**
 * @brief Require exactly one entry, by galaxy, in a substep phase, and the regime classifier
 *
 * SAGE26 cools each galaxy once per substep, in cooling_recipe_regime_aware: the module must have
 * exactly one entry, in a substep phase (galaxy_physics in the run files), as process_by_galaxy,
 * and none in pre_timestep or post_timestep. Without sage26rate_determine_regime in pre_timestep
 * every Regime would stay -1 and route every galaxy through the hot branch.
 *
 * @return 0 when the configuration is complete; -1 otherwise
 */
static int validate_configuration(void) {
  const int pre_entries =
      module_count_phase_entries(MODULE_NAME, MimicConfig.pre_timestep,
                                 MimicConfig.num_pre_timestep, PROCESSING_MODE_BY_GALAXY, NULL);
  const int post_entries =
      module_count_phase_entries(MODULE_NAME, MimicConfig.post_timestep,
                                 MimicConfig.num_post_timestep, PROCESSING_MODE_BY_GALAXY, NULL);
  int substep_entries = 0;
  int by_galaxy_entries = 0;
  for (int p = 0; p < MimicConfig.num_substep_phases; p++) {
    const struct ModulePhaseConfig *phase = &MimicConfig.substep_phases[p];
    int matching = 0;
    substep_entries += module_count_phase_entries(MODULE_NAME, phase->modules, phase->num_modules,
                                                  PROCESSING_MODE_BY_GALAXY, &matching);
    by_galaxy_entries += matching;
  }
  if (pre_entries != 0 || post_entries != 0 || substep_entries != 1 || by_galaxy_entries != 1) {
    ERROR_LOG("%s must be configured exactly once, as process_by_galaxy in a substep phase "
              "(galaxy_physics in the run files) (found %d substep-phase entries, %d as "
              "process_by_galaxy, %d in pre_timestep, %d in post_timestep): SAGE26 cools each "
              "galaxy once per substep",
              MODULE_NAME, substep_entries, by_galaxy_entries, pre_entries, post_entries);
    return -1;
  }
  if (!module_configured_in_phase(CLASSIFIER_NAME, MimicConfig.pre_timestep,
                                  MimicConfig.num_pre_timestep, PROCESSING_MODE_FULL_HALO)) {
    ERROR_LOG("%s requires %s (process_full_halo) in pre_timestep: without the classifier every "
              "Regime stays -1 and the cooling routes every galaxy through the hot branch",
              MODULE_NAME, CLASSIFIER_NAME);
    return -1;
  }
  return 0;
}

/**
 * @brief Warn when the run's Omega belongs to neither tabulated cosmology
 *
 * The clustering-mass table of the cold streams is selected by Omega
 * (mimic_sage_interpolate_clustering_mass): Uchuu (Planck15) within 0.01 of 0.3089, Millennium
 * (WMAP1) otherwise. When Omega is within 0.01 of neither 0.3089 nor 0.25, the Millennium table
 * selected belongs to a different cosmology from the run's, and one warning says so. Called from
 * init(), so it warns once per run.
 *
 * @param omega  The run's Omega
 */
static void warn_untabulated_omega(const double omega) {
  if (mimic_sage_clustering_omega_tabulated(omega)) {
    return;
  }
  WARNING_LOG("%s: Omega = %g matches neither tabulated cosmology (Millennium, WMAP1, Omega = %g; "
              "Uchuu, Planck15, Omega = %g); the Millennium (WMAP1) clustering-mass table is "
              "selected for the cold streams",
              MODULE_NAME, omega, MIMIC_SAGE_TABLE_OMEGA_WMAP1, MIMIC_SAGE_TABLE_OMEGA_PLANCK15);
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
static void trace_init(struct Sage26rateRegimeAwareCoolingTrace *t) {
  memset(t, 0, sizeof(*t));
  t->hot_tcool = -1.0f;
  t->cgm_apply = SAGE26RATE_RAC_APPLY_NOT_REACHED;
  t->hot_apply = SAGE26RATE_RAC_APPLY_NOT_REACHED;
  t->cgm_metallicity = NAN;
  t->hot_metallicity = NAN;
  t->cgm_reservoir = NAN;
  t->hot_reservoir = NAN;
  t->hot_agn.suppressed = -1;
}

// ============================================================================
// THE TRANSACTION
// ============================================================================

int sage26rate_regime_aware_cooling_run(struct Halo *halo, const struct MimicConfig *params,
                                        const int snapshot,
                                        const struct Sage26rateRegimeAwareCoolingConfig *cfg,
                                        const double dt,
                                        struct Sage26rateRegimeAwareCoolingTrace *trace) {
  struct GalaxyData *galaxy = halo->galaxy;
  struct Sage26rateRegimeAwareCoolingTrace local;
  struct Sage26rateRegimeAwareCoolingTrace *t = (trace != NULL) ? trace : &local;
  trace_init(t);

  double cgm_cooling = 0.0;
  double hot_cooling = 0.0;
  float hot_tcool = -1.0f;
  int hot_diagnostics_valid = 0;

  // The raw mdot properties are reset on every call and assigned only on the hot recipe's
  // cold-stream path below; here they are the raw state properties. RcoolToRvir is reset too: only
  // the hot recipe forms a cooling radius, so it stays -1 in Regime 0 and without hot gas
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
      if (mimic_sage_cooling_recipe_hot(halo, params, snapshot, cfg->radio_mode_efficiency,
                                        cfg->mshock_msun, dt, &t->hot, &t->hot_agn,
                                        &hot_cooling) != 0) {
        return -1; /* the snapshot has no redshift */
      }
      t->hot_called = 1;
      if (t->hot.path == SAGE_COOLING_PATH_TAIL) {
        /* The streams' rates, scaled to the applied rate after the cap and the AGN */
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

  // A transfer that empties its reservoir moves all of the reservoir's metals, leaving no rounding
  // residue; otherwise metallicity * mass moves
  if (cgm_cooling > 0.0) {
    t->cgm_apply = SAGE26RATE_RAC_APPLY_UNCAPPED;
    t->cgm_reservoir = galaxy->CGMgas;
    if (cgm_cooling > galaxy->CGMgas) {
      cgm_cooling = galaxy->CGMgas;
      t->cgm_apply = SAGE26RATE_RAC_APPLY_CAPPED;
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
    t->hot_apply = SAGE26RATE_RAC_APPLY_UNCAPPED;
    t->hot_reservoir = galaxy->HotGas;
    if (hot_cooling > galaxy->HotGas) {
      hot_cooling = galaxy->HotGas;
      t->hot_apply = SAGE26RATE_RAC_APPLY_CAPPED;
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

int sage26rate_regime_aware_cooling_init(void) {
  /* Required, no default: a missing key fails here */
  LOAD_PARAM_DOUBLE("MShockMsun", MSHOCK_MSUN);
  if (mimic_sage_validate_mshock_msun(MODULE_NAME, MSHOCK_MSUN) != 0) {
    return -1;
  }
  LOAD_AND_VALIDATE_RANGE_INCLUSIVE("RadioModeEfficiency", RADIO_MODE_EFFICIENCY, 0.0, 1.0,
                                    "AGN radio mode heating efficiency");
  if (validate_configuration() != 0) {
    return -1;
  }
  warn_untabulated_omega(MimicConfig.Omega);

  if (cooling_tables_init(MIMIC_COMPILED_MODEL_PATH
                          "/modules/sage26rate_regime_aware_cooling/CoolFunctions") != 0) {
    ERROR_LOG("Failed to initialize cooling function tables");
    return -1;
  }

  VERBOSE_LOG("SAGE regime-aware cooling module initialized");
  VERBOSE_LOG("  MShockMsun = %.6e Msun", MSHOCK_MSUN);
  VERBOSE_LOG("  RadioModeEfficiency = %.4f", RADIO_MODE_EFFICIENCY);
  return 0;
}

int sage26rate_regime_aware_cooling_process(struct ModuleContext *ctx, struct Halo *halos,
                                            int ngal) {
  if (ngal != 1) {
    ERROR_LOG("process_by_galaxy expects ngal=1, got %d", ngal);
    return -1;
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
    // the transaction reads no table and writes nothing
    return 0;
  }
  if (dt_status != MIMIC_OBJECT_TIME_OK) {
    ERROR_LOG("Invalid regime-aware cooling dt for halo %lld (SnapNum=%d, dT=%.3e, "
              "num_substeps=%d, status=%s)",
              halo->HaloNr, halo->SnapNum, halo->dT, (ctx != NULL) ? ctx->num_substeps : -1,
              mimic_object_time_status_str(dt_status));
    return -1;
  }

  struct Sage26rateRegimeAwareCoolingConfig cfg;
  cfg.mshock_msun = MSHOCK_MSUN;
  cfg.radio_mode_efficiency = RADIO_MODE_EFFICIENCY;
  if (sage26rate_regime_aware_cooling_run(halo, ctx->params, ctx->snapshot_number, &cfg, dt_obj,
                                          NULL) != 0) {
    ERROR_LOG("%s: halo %lld refused by the hot regime's cold streams: snapshot %d is "
              "outside the run's redshift table",
              MODULE_NAME, halo->HaloNr, ctx->snapshot_number);
    return -1;
  }
  return 0;
}

int sage26rate_regime_aware_cooling_cleanup(void) {
  cooling_tables_cleanup();
  VERBOSE_LOG("SAGE regime-aware cooling module cleaned up");
  return 0;
}
