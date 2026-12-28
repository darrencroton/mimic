/**
 * @file    sage26rate_determine_regime.c
 * @brief   SAGE26 CGM regime classifier - each central row's CGM (0) or hot-halo (1) regime from
 *          the Dekel & Birnboim (2006) shock mass, against the galaxy's own RegimeDraw
 *
 * Sets each Type 0 row's Regime to CGM (0) or hot-halo (1) from a sigmoid in its Mvir about the
 * Dekel & Birnboim (2006) shock mass, realised against the galaxy's RegimeDraw. Implements
 * SAGE26's determine_and_store_regime; runs once per FoF in pre_timestep, before
 * sage26rate_prepare_infall_budget, and only with CGMrecipeOn 1 (with 0, Regime keeps its creation
 * value -1):
 *
 *   Mshock       = MShockMsun * Hubble_h / 1.0e10
 *   mass_ratio   = (double)(float)Mvir / Mshock
 *   mass_ratio <= 0.0:  Regime = 0
 *   otherwise:   x = log10(mass_ratio) / 0.1
 *                hot_fraction = 1.0 / (1.0 + exp(-x))
 *                Regime = (RegimeDraw < hot_fraction) ? 1 : 0
 *
 * RegimeDraw is halo_uniform (shared/sage_regime_draws.h) of the row's MostBoundID, the snapshot
 * being evolved to and stream 2, set the first time the module sees the row and never written
 * again. A galaxy is created as a Type 0 row of its FoF central halo and this module sees every
 * Type 0 row at every snapshot, so the first sighting is the creation snapshot and the row's halo
 * is the creating halo. Only Type 0 rows are classified: satellites and orphans keep the Regime
 * they had. A NaN mass_ratio takes the draw branch and is classified 0. There is no hysteresis
 * or redshift term, and classification moves no gas.
 *
 * Reference: Dekel & Birnboim (2006); Voit (2015)
 *
 * Physics from SAGE26 (MIT; Copyright (c) 2019-2026 Semi-Analytic Galaxy Evolution (SAGE)); see
 * models/sage26rate/LICENSE-SAGE26.
 */

#include <math.h>
#include <stddef.h>

#include "constants.h"
#include "error.h"
#include "globals.h"
#include "module_interface.h"
#include "module_registry.h"
#include "module_system/parameter_helpers.h"
#include "shared/sage_cgm_routing.h"
#include "shared/sage_regime_draws.h"
#include "types.h"

#include "sage26rate_determine_regime.h"

// ============================================================================
// MODULE PARAMETERS
// ============================================================================

#define MODULE_NAME "sage26rate_determine_regime"

/* SAGE26's CGMrecipeOn (0 off, 1 on), required and checked at init */
static int CGM_RECIPE_ON;

/* SAGE26's MShockMsun, the Dekel & Birnboim shock mass in physical Msun (no h), required, positive
 * and finite; SAGE26's default is 6.0e11 */
static double MSHOCK_MSUN;

/* The test seam (sage26rate_determine_regime.h); inactive in a run */
static struct Sage26rateRegimeSeam test_seam;
static int test_seam_active = 0;

// ============================================================================
// HELPER FUNCTIONS
// ============================================================================

void sage26rate_determine_regime_set_test_seam(const struct Sage26rateRegimeSeam *seam) {
  if (seam == NULL || seam->deviate == NULL) {
    test_seam_active = 0;
    return;
  }
  test_seam = *seam;
  test_seam_active = 1;
}

/**
 * @brief Refuse a placement other than once in pre_timestep, before the infall budget
 *
 * SAGE26 classifies once per FoF, between progenitor joining and infall_recipe: the module
 * must have exactly one pre_timestep entry, none in a substep phase or post_timestep, and, when
 * sage26rate_prepare_infall_budget runs in pre_timestep, precede it, so the budget reads the regime
 * of the current snapshot.
 *
 * @return 0 when placed correctly; -1 otherwise
 */
static int validate_placement(void) {
  const int pre_entries =
      module_count_phase_entries(MODULE_NAME, MimicConfig.pre_timestep,
                                 MimicConfig.num_pre_timestep, PROCESSING_MODE_FULL_HALO, NULL);
  const int post_entries =
      module_count_phase_entries(MODULE_NAME, MimicConfig.post_timestep,
                                 MimicConfig.num_post_timestep, PROCESSING_MODE_FULL_HALO, NULL);
  if (pre_entries != 1 || post_entries != 0 ||
      module_in_substep_phase(MODULE_NAME, PROCESSING_MODE_FULL_HALO)) {
    ERROR_LOG("%s must be configured exactly once, in pre_timestep (found %d pre_timestep and %d "
              "post_timestep entries%s): SAGE26 classifies once per FoF, after progenitor joining "
              "and before the infall budget",
              MODULE_NAME, pre_entries, post_entries,
              module_in_substep_phase(MODULE_NAME, PROCESSING_MODE_FULL_HALO)
                  ? ", and a substep-phase entry"
                  : "");
    return -1;
  }
  if (module_configured_in_phase("sage26rate_prepare_infall_budget", MimicConfig.pre_timestep,
                                 MimicConfig.num_pre_timestep, PROCESSING_MODE_FULL_HALO) &&
      !module_precedes_in_phase(MODULE_NAME, "sage26rate_prepare_infall_budget",
                                MimicConfig.pre_timestep, MimicConfig.num_pre_timestep)) {
    ERROR_LOG("%s requires to run before sage26rate_prepare_infall_budget in pre_timestep — SAGE26 "
              "classifies before infall_recipe",
              MODULE_NAME);
    return -1;
  }
  return 0;
}

int sage26rate_determine_regime_first_sighting(struct Halo *row, const int snapshot) {
  if (row->galaxy->RegimeDraw != MIMIC_SAGE_DRAW_UNSET) {
    return 0;
  }
  row->galaxy->RegimeDraw =
      mimic_sage_halo_uniform(row->MostBoundID, snapshot, MIMIC_SAGE_DRAW_STREAM_REGIME);
  return 1;
}

int sage26rate_determine_regime_classify(const double mvir, const double mshock,
                                         const double stored_draw,
                                         struct Sage26rateRegimeRowTrace *t) {
  // The refusal comes first: a row with no draw is never classified, not even on the no-draw branch
  if (stored_draw == MIMIC_SAGE_DRAW_UNSET) {
    ERROR_LOG("%s: row %d (UniqueGalaxyID %lld, MostBoundID %lld, snapshot %d) has no RegimeDraw; "
              "it must be set before the row is classified",
              MODULE_NAME, t->row, t->unique_galaxy_id, t->most_bound_id, t->snapshot);
    return -1;
  }

  // Mvir is read as the float SAGE26 holds, widened in the division
  const double mass_ratio = (float)mvir / mshock;

  t->mshock = mshock;
  t->mass_ratio = mass_ratio;
  t->stored_draw = stored_draw;
  t->x = NAN;
  t->hot_fraction = NAN;
  t->deviate = NAN;
  t->drew = 0;

  int new_regime;
  // Only a ratio <= 0.0 takes the no-draw CGM branch; a NaN ratio (from a NaN Mvir) takes the
  // draw branch below and, as no draw is below a NaN hot_fraction, is classified CGM
  if (mass_ratio <= 0.0) {
    new_regime = 0;
  } else {
    // Sigmoid of width delta_log_M dex about the shock mass
    const double delta_log_M = SAGE26RATE_REGIME_DELTA_LOG_M;
    const double x = log10(mass_ratio) / delta_log_M;
    const double hot_fraction = 1.0 / (1.0 + exp(-x));
    t->x = x;
    t->hot_fraction = hot_fraction;

    // The galaxy's own draw, or a test seam's in its place
    const double random_uniform =
        test_seam_active ? test_seam.deviate(test_seam.user, t) : stored_draw;
    t->deviate = random_uniform;
    t->drew = 1;
    new_regime = (random_uniform < hot_fraction) ? 1 : 0;
  }

  t->regime = new_regime;
  return 0;
}

// ============================================================================
// MODULE LIFECYCLE FUNCTIONS
// ============================================================================

int sage26rate_determine_regime_init(void) {
  /* Required, no default: a missing key fails here */
  LOAD_PARAM_INT("CGMrecipeOn", CGM_RECIPE_ON);
  if (mimic_sage_validate_cgm_recipe_on(MODULE_NAME, CGM_RECIPE_ON) != 0) {
    return -1;
  }
  LOAD_PARAM_DOUBLE("MShockMsun", MSHOCK_MSUN);
  if (mimic_sage_validate_mshock_msun(MODULE_NAME, MSHOCK_MSUN) != 0) {
    return -1;
  }
  if (validate_placement() != 0) {
    return -1;
  }

  VERBOSE_LOG("SAGE determine regime module initialized");
  VERBOSE_LOG("  CGMrecipeOn = %d%s", CGM_RECIPE_ON,
              CGM_RECIPE_ON == 0 ? " (no classification: Regime keeps its creation value)" : "");
  VERBOSE_LOG("  MShockMsun = %.6e Msun", MSHOCK_MSUN);

  return 0;
}

int sage26rate_determine_regime_process(struct ModuleContext *ctx, struct Halo *halos, int ngal) {
  // The classifier runs only with CGMrecipeOn 1
  if (CGM_RECIPE_ON == 0) {
    return 0;
  }
  if (halos == NULL || ngal <= 0) {
    return 0;
  }

  // SAGE26's MSUN_TO_CODE_MASS(MShockMsun, Hubble_h), ((x) * (h) / 1.0e10), in 1e10 Msun/h;
  // the same value for every row
  const double Mshock = MSHOCK_MSUN * ctx->params->Hubble_h / 1.0e10;

  for (int p = 0; p < ngal; p++) {
    // Only centrals are classified; a satellite or orphan keeps the Regime it had, as the gas of
    // a satellite sits in the reservoir of that regime
    if (halos[p].galaxy == NULL || halos[p].Type != 0) {
      continue;
    }

    sage26rate_determine_regime_first_sighting(&halos[p], ctx->snapshot_number);

    struct Sage26rateRegimeRowTrace trace;
    trace.row = p;
    trace.unique_galaxy_id = halos[p].UniqueGalaxyID;
    trace.most_bound_id = halos[p].MostBoundID;
    trace.snapshot = ctx->snapshot_number;
    if (sage26rate_determine_regime_classify(halos[p].Mvir, Mshock, halos[p].galaxy->RegimeDraw,
                                             &trace) != 0) {
      return -1;
    }
    halos[p].galaxy->Regime = trace.regime;

    if (test_seam_active && test_seam.observe != NULL) {
      test_seam.observe(test_seam.user, &trace);
    }
  }

  return 0;
}

int sage26rate_determine_regime_cleanup(void) {
  VERBOSE_LOG("SAGE determine regime module cleaned up");
  return 0;
}
