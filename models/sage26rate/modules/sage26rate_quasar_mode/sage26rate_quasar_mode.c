/**
 * @file sage26rate_quasar_mode.c
 * @brief SAGE26's black-hole growth and quasar-mode wind
 *
 * Implements SAGE26's grow_black_hole, which calls quasar_mode_wind before it records the
 * accreted mass, through the shared mimic_apply_black_hole_growth (shared/sage_agn_physics.h):
 * accretion capped to ColdGas, the black-hole, cold-gas and cold-metal updates with the
 * negative-metal floor, the hydrogen clamp (H2gas, then H1gas, fitted into the
 * hydrogen of the remaining cold gas), the wind against the cold and then the cold plus
 * selected-pair binding energies (a wind that ejects the cold gas sets H2gas and H1gas to 0), the
 * QuasarModeBHaccretionMass accumulation and, for a positive accretion, TimeOfLastQuasarBurst. The
 * wind's second test selects the WIND HOST's CGM pair with the host's own Regime 0, its hot pair
 * otherwise; the host is the galaxy that grows the black hole (the merger target or the unstable
 * galaxy), never the FoF central as such.
 *
 * Trigger channels, each with the time its growth records (mimic_sage_substep_event_time):
 * - process_by_galaxy: the disk instability's gas branch (UnstableDiskGasFraction > 0,
 *   written by sage26rate_disk_instability), before sage26rate_starburst_feedback's burst, at the
 *   lookback time of the substep from the unstable galaxy's own interval. It never
 *   acts on a feedback-free-burst row (FFBRegime 1): SAGE26's FFB call runs no disk-instability
 *   check, and sage26rate_disk_instability writes nothing on such a row, so its
 *   UnstableDiskGasFraction keeps its per-snapshot reset value 0
 * - process_per_event: the merger event, on the merger target, at the merger's event time, which
 *   the resolver carries on the target in MergerEventTime; an event whose target
 *   holds a negative or non-finite MergerEventTime is refused
 *
 * The post-minor-merger recheck's black-hole growth runs inside
 * sage26rate_starburst_feedback's burst transaction, with this module's parameters.
 *
 * Parameters: BlackHoleGrowthRate and QuasarModeEfficiency.
 *
 * References:
 *   - Kauffmann & Haehnelt (2000) - BH growth model
 *   - Croton et al. (2006, 2016) - SAGE model papers
 *
 * Physics from SAGE26 (MIT; Copyright (c) 2019-2026 Semi-Analytic Galaxy Evolution (SAGE)); see
 * models/sage26rate/LICENSE-SAGE26.
 */

#include <math.h>

#include "constants.h"
#include "error.h"
#include "shared/sage_agn_physics.h"
#include "shared/time_parity.h"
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

// ============================================================================
// MODULE LIFECYCLE FUNCTIONS
// ============================================================================

int sage26rate_quasar_mode_init(void) {
  LOAD_AND_VALIDATE_RANGE_EXCLUSIVE("BlackHoleGrowthRate", BLACK_HOLE_GROWTH_RATE, 0.0, 1.0,
                                    "BH growth rate");
  LOAD_AND_VALIDATE_RANGE_INCLUSIVE("QuasarModeEfficiency", QUASAR_MODE_EFFICIENCY, 0.0, 1.0,
                                    "quasar mode efficiency");

  /* Dependency check: process_per_event requires a merger event producer in
   * the same substep phase */
  if (module_in_substep_phase("sage26rate_quasar_mode", PROCESSING_MODE_PER_EVENT) &&
      !modules_in_same_substep_phase("sage26rate_quasar_mode", PROCESSING_MODE_PER_EVENT,
                                     "sage26rate_resolve_mergers_and_disruption",
                                     PROCESSING_MODE_FULL_HALO)) {
    ERROR_LOG("sage26rate_quasar_mode (process_per_event) requires "
              "sage26rate_resolve_mergers_and_disruption as process_full_halo in the "
              "same substep phase — no merger events will be emitted without it");
    return -1;
  }

  VERBOSE_LOG("SAGE quasar-mode AGN feedback initialized");
  VERBOSE_LOG("  BlackHoleGrowthRate = %.4f", BLACK_HOLE_GROWTH_RATE);
  VERBOSE_LOG("  QuasarModeEfficiency = %.3f", QUASAR_MODE_EFFICIENCY);

  return 0;
}

int sage26rate_quasar_mode_process(struct ModuleContext *ctx, struct Halo *halos, int ngal) {
  if (ctx == NULL || halos == NULL || ngal <= 0) {
    return 0;
  }

  if (ctx->active_event != NULL) {
    if (ngal != 1) {
      ERROR_LOG("sage26rate_quasar_mode (process_per_event) expects ngal=1, got %d", ngal);
      return -1;
    }

    struct Halo *event_halo = &halos[0];
    if (event_halo->galaxy == NULL) {
      return 0;
    }

    const struct ModuleEvent *event = ctx->active_event;

    /* The merger's event time, which the resolver writes on the target before each event */
    const double merger_event_time = event_halo->galaxy->MergerEventTime;
    if (!isfinite(merger_event_time) || merger_event_time < 0.0) {
      ERROR_LOG("Merger event without a valid MergerEventTime on its target (MergerEventTime=%.6e, "
                "source=%d, target=%d)",
                merger_event_time, event->source_index, event->target_index);
      return -1;
    }

    /* Subscription routing (see module_info.yaml events.consumes) ensures
     * only merger events reach this module — no event_id check needed. */
    const double merger_ratio = event->value0;

    /* grow_black_hole on the merger target, its wind included, for every merger, ratio 0
     * included, at the event time */
    (void)mimic_apply_black_hole_growth(event_halo, merger_ratio, merger_event_time,
                                        BLACK_HOLE_GROWTH_RATE, QUASAR_MODE_EFFICIENCY, ctx, NULL);

    DEBUG_LOG("Quasar mode from merger event (ratio=%.3f, source=%d, target=%d)", merger_ratio,
              event->source_index, event->target_index);
    return 0;
  }

  if (ngal != 1) {
    ERROR_LOG("sage26rate_quasar_mode expects ngal=1, got %d", ngal);
    return -1;
  }

  struct Halo *halo = &halos[0];
  struct GalaxyData *gal = halo->galaxy;

  if (gal == NULL) {
    return 0;
  }

  /* The initial-snapshot boundary writes nothing */
  double dt = 0.0;
  if (mimic_object_substep_dt(halo, ctx, &dt) == MIMIC_OBJECT_TIME_SKIP_INITIAL) {
    return 0;
  }

  /* The instability's gas branch grows the unstable galaxy's own black hole, its wind included,
   * before the burst */
  if (gal->UnstableDiskGasFraction > 0.0) {
    /* The time is the substep's lookback time from the unstable galaxy's own interval, as
     * SAGE26's driver passes it to check_disk_instability */
    const double time =
        mimic_sage_substep_event_time(ctx->time, halo->dT, ctx->substep_number, ctx->num_substeps);
    (void)mimic_apply_black_hole_growth(halo, gal->UnstableDiskGasFraction, time,
                                        BLACK_HOLE_GROWTH_RATE, QUASAR_MODE_EFFICIENCY, ctx, NULL);
    DEBUG_LOG("Quasar mode from disk instability (eff=%.3f)", gal->UnstableDiskGasFraction);
  }

  return 0;
}

int sage26rate_quasar_mode_cleanup(void) {
  VERBOSE_LOG("SAGE quasar-mode AGN feedback cleaned up");
  return 0;
}
