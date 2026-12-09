/**
 * @file sage26_quasar_mode.c
 * @brief SAGE26's black-hole growth and quasar-mode wind
 *
 * Implements SAGE26's grow_black_hole, which calls quasar_mode_wind before it records the
 * accreted mass, through the shared mimic_apply_black_hole_growth (shared/sage_agn_physics.h):
 * accretion capped to ColdGas, the black-hole, cold-gas and cold-metal updates with the
 * negative-metal floor, for SFprescription 1 the hydrogen clamp (H2gas, then H1gas, fitted into the
 * hydrogen of the remaining cold gas), the wind against the cold and then the cold plus
 * selected-pair binding energies, the QuasarModeBHaccretionMass accumulation and, for a positive
 * accretion, TimeOfLastQuasarBurst. The wind's
 * second test selects the WIND HOST's CGM pair with CGMrecipeOn 1 and the host's own Regime 0,
 * its hot pair otherwise; the host is the galaxy that grows the black hole (the merger target or
 * the unstable galaxy), never the FoF central as such.
 *
 * Trigger channels, each with the time its growth records (mimic_sage_substep_event_time):
 * - process_by_galaxy: the disk instability's gas branch (UnstableDiskGasFraction > 0,
 *   written by sage26_disk_instability), before sage26_starburst_feedback's burst, at the
 *   lookback time of the substep from the unstable galaxy's own interval. It never
 *   acts on a feedback-free-burst row (FFBRegime 1): SAGE26's FFB call runs no disk-instability
 *   check, and sage26_disk_instability writes nothing on such a row, so its
 *   UnstableDiskGasFraction keeps its per-snapshot reset value 0
 * - process_per_event: the merger event, on the merger target, at the merger's event time, which
 *   the resolver carries on the target in MergerEventTime; an event whose target holds a negative
 *   or non-finite MergerEventTime is refused
 *
 * The post-minor-merger recheck's black-hole growth runs inside
 * sage26_starburst_feedback's burst transaction, with this module's parameters and that
 * module's own SFprescription.
 *
 * Parameters: BlackHoleGrowthRate, QuasarModeEfficiency, and the required SFprescription and
 * CGMrecipeOn (each 0 or 1; a missing key fails at initialisation, any other value is refused),
 * which select the accretion's hydrogen cap and the wind's pair, and AGNrecipe (0 or 2, refused
 * otherwise, shared/sage_agn_recipe.h), whose 0 stops the growth in both channels as SAGE26's
 * AGNrecipeOn 0 does.
 *
 * References:
 *   - Kauffmann & Haehnelt (2000) - BH growth model
 *   - Croton et al. (2006, 2016) - SAGE model papers
 *
 * Physics from SAGE26 (MIT; Copyright (c) 2019-2026 Semi-Analytic Galaxy Evolution (SAGE)); see
 * models/sage26/LICENSE-SAGE26.
 */

#include <math.h>

#include "constants.h"
#include "error.h"
#include "shared/sage_agn_physics.h"
#include "shared/sage_agn_recipe.h"
#include "shared/sage_cgm_routing.h"
#include "shared/sage_h2_physics.h"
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
/* SAGE26's SFprescription: 0 or 1, which selects the accretion's hydrogen cap; a required
 * parameter with no default */
static int SF_PRESCRIPTION;
/* SAGE26's CGMrecipeOn (0 hot-gas routing, 1 regime-aware CGM routing), required and checked at
 * init, which with the wind host's Regime selects the wind's second pair */
static int CGM_RECIPE_ON;
/* SAGE26's AGNrecipeOn (the package's AGNrecipe, 0 or 2), required and checked at init; 0 grows
 * no black hole in either channel */
static int AGN_RECIPE_ON;

// ============================================================================
// MODULE LIFECYCLE FUNCTIONS
// ============================================================================

int sage26_quasar_mode_init(void) {
  LOAD_AND_VALIDATE_RANGE_EXCLUSIVE("BlackHoleGrowthRate", BLACK_HOLE_GROWTH_RATE, 0.0, 1.0,
                                    "BH growth rate");
  LOAD_AND_VALIDATE_RANGE_INCLUSIVE("QuasarModeEfficiency", QUASAR_MODE_EFFICIENCY, 0.0, 1.0,
                                    "quasar mode efficiency");
  LOAD_PARAM_INT("SFprescription", SF_PRESCRIPTION);
  if (mimic_sage_validate_sf_prescription("sage26_quasar_mode", SF_PRESCRIPTION) != 0) {
    return -1;
  }
  /* Required, no default: a missing key fails here */
  LOAD_PARAM_INT("CGMrecipeOn", CGM_RECIPE_ON);
  if (mimic_sage_validate_cgm_recipe_on("sage26_quasar_mode", CGM_RECIPE_ON) != 0) {
    return -1;
  }
  /* Required, no default: a missing key fails here */
  LOAD_PARAM_INT("AGNrecipe", AGN_RECIPE_ON);
  if (mimic_sage_validate_agn_recipe("sage26_quasar_mode", AGN_RECIPE_ON) != 0) {
    return -1;
  }

  /* Dependency check: process_per_event requires a merger event producer in
   * the same substep phase */
  if (module_in_substep_phase("sage26_quasar_mode", PROCESSING_MODE_PER_EVENT) &&
      !modules_in_same_substep_phase("sage26_quasar_mode", PROCESSING_MODE_PER_EVENT,
                                     "sage26_resolve_mergers_and_disruption",
                                     PROCESSING_MODE_FULL_HALO)) {
    ERROR_LOG("sage26_quasar_mode (process_per_event) requires "
              "sage26_resolve_mergers_and_disruption as process_full_halo in the "
              "same substep phase — no merger events will be emitted without it");
    return -1;
  }

  VERBOSE_LOG("SAGE quasar-mode AGN feedback initialized");
  VERBOSE_LOG("  BlackHoleGrowthRate = %.4f", BLACK_HOLE_GROWTH_RATE);
  VERBOSE_LOG("  QuasarModeEfficiency = %.3f", QUASAR_MODE_EFFICIENCY);
  VERBOSE_LOG("  SFprescription = %d", SF_PRESCRIPTION);
  VERBOSE_LOG("  CGMrecipeOn = %d", CGM_RECIPE_ON);
  VERBOSE_LOG("  AGNrecipe = %d%s", AGN_RECIPE_ON,
              AGN_RECIPE_ON == MIMIC_SAGE_AGN_RECIPE_OFF ? " (no black-hole growth)" : "");

  return 0;
}

int sage26_quasar_mode_process(struct ModuleContext *ctx, struct Halo *halos, int ngal) {
  if (ctx == NULL || halos == NULL || ngal <= 0) {
    return 0;
  }

  if (ctx->active_event != NULL) {
    if (ngal != 1) {
      ERROR_LOG("sage26_quasar_mode (process_per_event) expects ngal=1, got %d", ngal);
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

    /* SAGE parity: AGNrecipeOn 0 skips grow_black_hole after a merger */
    if (AGN_RECIPE_ON == MIMIC_SAGE_AGN_RECIPE_OFF) {
      return 0;
    }

    /* Subscription routing (see module_info.yaml events.consumes) ensures
     * only merger events reach this module — no event_id check needed. */
    const double merger_ratio = event->value0;

    /* SAGE parity: grow_black_hole on the merger target, its quasar wind included, for
     * every merger, a ratio of 0 included, at the merger's event time; the target is the wind
     * host, whose own Regime selects the wind's pair */
    (void)mimic_apply_black_hole_growth(event_halo, merger_ratio, merger_event_time,
                                        BLACK_HOLE_GROWTH_RATE, QUASAR_MODE_EFFICIENCY, ctx,
                                        SF_PRESCRIPTION, CGM_RECIPE_ON, NULL);

    DEBUG_LOG("Quasar mode from merger event (ratio=%.3f, source=%d, target=%d)", merger_ratio,
              event->source_index, event->target_index);
    return 0;
  }

  if (ngal != 1) {
    ERROR_LOG("sage26_quasar_mode expects ngal=1, got %d", ngal);
    return -1;
  }

  struct Halo *halo = &halos[0];
  struct GalaxyData *gal = halo->galaxy;

  if (gal == NULL) {
    return 0;
  }

  /* SAGE parity: AGNrecipeOn 0 skips grow_black_hole in the disk instability's gas branch */
  if (AGN_RECIPE_ON == MIMIC_SAGE_AGN_RECIPE_OFF) {
    return 0;
  }

  /* SAGE parity: the instability's gas branch grows the black hole of the unstable galaxy
   * itself, its quasar wind included, before the burst; sage26_disk_instability hands the
   * fraction on through UnstableDiskGasFraction. The unstable galaxy is the wind host, whose own
   * Regime selects the wind's pair. The trigger is never positive on an FFB row: SAGE26 runs no
   * instability check after its FFB call, and sage26_disk_instability writes nothing on that
   * row, which keeps the per-snapshot reset value 0. The merger channel above runs on an FFB
   * target as on any other (SAGE26's merger routines do not read FFBRegime). */
  if (gal->UnstableDiskGasFraction > 0.0) {
    /* SAGE parity: the time is the substep's lookback time from the unstable galaxy's own
     * interval, as SAGE26's driver passes it to check_disk_instability */
    const double time =
        mimic_sage_substep_event_time(ctx->time, halo->dT, ctx->substep_number, ctx->num_substeps);
    (void)mimic_apply_black_hole_growth(halo, gal->UnstableDiskGasFraction, time,
                                        BLACK_HOLE_GROWTH_RATE, QUASAR_MODE_EFFICIENCY, ctx,
                                        SF_PRESCRIPTION, CGM_RECIPE_ON, NULL);
    DEBUG_LOG("Quasar mode from disk instability (eff=%.3f)", gal->UnstableDiskGasFraction);
  }

  return 0;
}

int sage26_quasar_mode_cleanup(void) {
  VERBOSE_LOG("SAGE quasar-mode AGN feedback cleaned up");
  return 0;
}
