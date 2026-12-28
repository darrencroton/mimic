/**
 * @file sage16rate_quasar_mode.c
 * @brief SAGE quasar-mode AGN feedback (BH growth + energy-driven winds)
 *
 * Implements Kauffmann & Haehnelt (2000) black hole growth coupled with
 * energy-driven gas ejection.
 *
 * Trigger channels:
 * - process_by_galaxy: disk instability trigger (galaxy_physics)
 * - process_per_event: merger event trigger (satellite_mergers)
 *
 * References:
 *   - SAGE: model_mergers.c (grow_black_hole, quasar_mode_wind)
 *   - SAGE: model_disk_instability.c (grow_black_hole call)
 *   - Kauffmann & Haehnelt (2000) - BH growth model
 *   - Croton et al. (2006, 2016) - SAGE model papers
 */

#include "constants.h"
#include "error.h"
#include "shared/sage_agn_physics.h"
#include "module_system/generated/event_contracts.h"
#include "module_system/parameter_helpers.h"
#include "module_interface.h"
#include "types.h"
#include "globals.h"
#include "module_registry.h"

// ============================================================================
// MODULE PARAMETERS
// ============================================================================

static double BLACK_HOLE_GROWTH_RATE;
static double QUASAR_MODE_EFFICIENCY;
static int AGN_RECIPE_ON;

// ============================================================================
// MODULE LIFECYCLE FUNCTIONS
// ============================================================================

int sage16rate_quasar_mode_init(void) {
  LOAD_AND_VALIDATE_RANGE_EXCLUSIVE("BlackHoleGrowthRate", BLACK_HOLE_GROWTH_RATE, 0.0, 1.0,
                                    "BH growth rate");
  LOAD_AND_VALIDATE_RANGE_INCLUSIVE("QuasarModeEfficiency", QUASAR_MODE_EFFICIENCY, 0.0, 1.0,
                                    "quasar mode efficiency");
  LOAD_AND_VALIDATE_OPTION("AGNrecipe", AGN_RECIPE_ON, 3,
                           "0=off, 1=empirical, 2=Bondi, 3=cold cloud");

  /* Dependency check: process_per_event requires a merger event producer in
   * the same substep phase */
  if (module_in_substep_phase("sage16rate_quasar_mode", PROCESSING_MODE_PER_EVENT) &&
      !modules_in_same_substep_phase("sage16rate_quasar_mode", PROCESSING_MODE_PER_EVENT,
                                     "sage16rate_resolve_mergers_and_disruption",
                                     PROCESSING_MODE_FULL_HALO)) {
    ERROR_LOG("sage16rate_quasar_mode (process_per_event) requires "
              "sage16rate_resolve_mergers_and_disruption as process_full_halo in the "
              "same substep phase — no merger events will be emitted without it");
    return -1;
  }

  VERBOSE_LOG("SAGE quasar-mode AGN feedback initialized");
  VERBOSE_LOG("  BlackHoleGrowthRate = %.4f", BLACK_HOLE_GROWTH_RATE);
  VERBOSE_LOG("  QuasarModeEfficiency = %.3f", QUASAR_MODE_EFFICIENCY);
  VERBOSE_LOG("  AGNrecipe = %d (0=off, 1=empirical, 2=Bondi, 3=cold cloud)", AGN_RECIPE_ON);

  return 0;
}

int sage16rate_quasar_mode_process(struct ModuleContext *ctx, struct Halo *halos, int ngal) {
  if (ctx == NULL || halos == NULL || ngal <= 0) {
    return 0;
  }

  if (ctx->active_event != NULL) {
    if (ngal != 1) {
      ERROR_LOG("sage16rate_quasar_mode (process_per_event) expects ngal=1, got %d", ngal);
      return -1;
    }

    struct Halo *event_halo = &halos[0];
    if (event_halo->galaxy == NULL) {
      return 0;
    }

    /* SAGE parity: AGNrecipe 0 skips grow_black_hole() after a merger
     * (sage-model/src/model_mergers.c:75-76). */
    if (AGN_RECIPE_ON == 0) {
      return 0;
    }

    const struct ModuleEvent *event = ctx->active_event;

    /* Subscription routing (see module_info.yaml events.consumes) ensures
     * only merger events reach this module — no event_id check needed. */
    const double merger_ratio = event->value0;
    if (merger_ratio <= 0.0) {
      return 0;
    }

    const double bh_accrete =
        mimic_apply_black_hole_growth(event_halo, merger_ratio, BLACK_HOLE_GROWTH_RATE);
    if (bh_accrete > 0.0) {
      mimic_apply_quasar_mode_wind(event_halo, bh_accrete, QUASAR_MODE_EFFICIENCY, ctx);
    }

    DEBUG_LOG("Quasar mode from merger event (ratio=%.3f, source=%d, target=%d)", merger_ratio,
              event->source_index, event->target_index);
    return 0;
  }

  if (ngal != 1) {
    ERROR_LOG("sage16rate_quasar_mode expects ngal=1, got %d", ngal);
    return -1;
  }

  struct Halo *halo = &halos[0];
  struct GalaxyData *gal = halo->galaxy;

  if (gal == NULL) {
    return 0;
  }

  /* SAGE parity: AGNrecipe 0 skips grow_black_hole() after a disk instability
   * (sage-model/src/model_disk_instability.c:67-68). */
  if (AGN_RECIPE_ON == 0) {
    return 0;
  }

  if (gal->UnstableDiskGasFraction > 0.0) {
    const double BHaccrete =
        mimic_apply_black_hole_growth(halo, gal->UnstableDiskGasFraction, BLACK_HOLE_GROWTH_RATE);
    if (BHaccrete > 0.0) {
      mimic_apply_quasar_mode_wind(halo, BHaccrete, QUASAR_MODE_EFFICIENCY, ctx);
    }
    DEBUG_LOG("Quasar mode from disk instability (eff=%.3f)", gal->UnstableDiskGasFraction);
  }

  return 0;
}

int sage16rate_quasar_mode_cleanup(void) {
  VERBOSE_LOG("SAGE quasar-mode AGN feedback cleaned up");
  return 0;
}
