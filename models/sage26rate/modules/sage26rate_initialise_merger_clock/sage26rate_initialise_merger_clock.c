/**
 * @file    sage26rate_initialise_merger_clock.c
 * @brief   SAGE26's merger-clock, infall and history assignment of progenitor joining
 *
 * Makes the merger-clock, infall and SFR-history writes of SAGE26's progenitor joining once per
 * FoF group in pre_timestep. The core performs the joining itself and assigns the new Type, the
 * halo values and infallMvir/Vvir/Vmax; the old Type is read from PreviousType, which
 * sage26rate_record_transition_state wrote at the end of the previous snapshot:
 *
 *   every row               the six SFR histories zeroed, first, whatever its previous or new Type
 *   previous Type 2 (or 3)  nothing else: its clock and infall values are kept
 *   new Type 0              MergTime = 999.9f
 *   new Type 1              previous Type 0: infallStellarMassState = StellarMass and
 *                           TimeOfInfallState = this snapshot's number;
 *                           previous Type 0 or MergTime > 999: MergTime =
 *                           estimate_merging_time(this halo, FoF's first)
 *   new Type 2 (orphan)     MergTime > 999 or previous Type 0: MergTime = 0;
 *                           previous Type 0: infallStellarMassState = StellarMass and
 *                           TimeOfInfallState = this snapshot's number
 *
 * A galaxy the core created this snapshot (PreviousType -1) is a Type 0 whose clock is already
 * 999.9f and whose histories are already zero, so it is left unchanged. Without the recorder
 * (PreviousType -1 throughout) clocks are still assigned and histories still zeroed, but infall
 * is never recorded and infallStellarMass and TimeOfInfall keep their creation value -1: init()
 * warns.
 *
 * The histories are inherited package properties with no init_repeat, so this reset is their
 * only one after creation; an orphan's histories are zero when it merges. No pre_timestep module
 * reads or writes a history, so it precedes every history access of the snapshot. The core-owned
 * infall values are not changed here.
 *
 * The clock estimate is shared/sage_merger_clock.h, scaled by MergerTimeFactor (SAGE26's
 * default 2.0 when the run file omits it).
 *
 * Physics from SAGE26 (MIT; Copyright (c) 2019-2026 Semi-Analytic Galaxy Evolution (SAGE)); see
 * models/sage26rate/LICENSE-SAGE26.
 */

#include <math.h>

#include "constants.h"
#include "error.h"
#include "globals.h"
#include "module_interface.h"
#include "module_registry.h"
#include "types.h"
#include "module_system/parameter_helpers.h"
#include "shared/central_link.h"
#include "shared/sage_constants.h"
#include "shared/sage_merger_clock.h"
#include "shared/sage_sfr_history.h"

static const char *MODULE_NAME = "sage26rate_initialise_merger_clock";
static const char *RECORDER_NAME = "sage26rate_record_transition_state";

// ============================================================================
// MODULE-LOCAL CONSTANTS AND PARAMETERS
// ============================================================================

/* SAGE26's default MergerTimeFactor */
static const double MERGER_TIME_FACTOR_DEFAULT = 2.0;

/* Joining's "unset clock" tests compare the float clock with 999 (once as float, once as double;
 * both exact for a float clock) */
static const float MERGTIME_UNSET_ABOVE = 999.0f;

static double MERGER_TIME_FACTOR = 2.0;

// ============================================================================
// HELPER FUNCTIONS
// ============================================================================

/**
 * @brief Require exactly one pre_timestep process_full_halo entry and no other FoF entry
 *
 * The joining writes happen once per snapshot, before any physics: an entry in a
 * substep phase or in post_timestep would re-estimate a new satellite's clock after
 * the merger pass had started decrementing it.
 */
static int check_placement(void) {
  for (int p = 0; p < MimicConfig.num_substep_phases; p++) {
    const struct ModulePhaseConfig *phase = &MimicConfig.substep_phases[p];
    if (module_count_phase_entries(MODULE_NAME, phase->modules, phase->num_modules,
                                   PROCESSING_MODE_FULL_HALO, NULL) > 0) {
      ERROR_LOG("%s is configured in substep phase '%s'; it must run only in "
                "modules.pre_timestep, once per snapshot at progenitor joining",
                MODULE_NAME, phase->name != NULL ? phase->name : "(unnamed)");
      return -1;
    }
  }
  if (module_count_phase_entries(MODULE_NAME, MimicConfig.post_timestep,
                                 MimicConfig.num_post_timestep, PROCESSING_MODE_FULL_HALO,
                                 NULL) > 0) {
    ERROR_LOG("%s is configured in modules.post_timestep; it must run only in "
              "modules.pre_timestep, once per snapshot at progenitor joining",
              MODULE_NAME);
    return -1;
  }
  int full_halo_entries = 0;
  const int entries = module_count_phase_entries(MODULE_NAME, MimicConfig.pre_timestep,
                                                 MimicConfig.num_pre_timestep,
                                                 PROCESSING_MODE_FULL_HALO, &full_halo_entries);
  if (entries != 1 || full_halo_entries != 1) {
    ERROR_LOG("%s must be configured exactly once in modules.pre_timestep as process_full_halo "
              "(found %d entries, %d as process_full_halo)",
              MODULE_NAME, entries, full_halo_entries);
    return -1;
  }
  return 0;
}

/**
 * @brief SAGE26's joining writes for one galaxy row
 *
 * @return 0 on success, -1 when a new satellite has no FoF central to merge into
 */
static int join_galaxy(struct Halo *halos, const int i, const int fof_central_idx,
                       const struct ModuleContext *ctx) {
  struct GalaxyData *gal = halos[i].galaxy;
  const int previous_type = gal->PreviousType;

  /* Every carried row starts the snapshot with zero histories, an orphan's and a row that becomes
   * an orphan included, so none carries last snapshot's star formation into a merger. None of the
   * writes below reads them */
  mimic_sage_reset_sfr_histories(gal);

  // The clock and infall assignments run only for a galaxy that was a Type 0 or 1; a Type 2 keeps
  // its clock and infall values
  if (previous_type == 2 || previous_type == 3) {
    return 0;
  }

  switch (halos[i].Type) {
  case 0:
    // Every FoF central's clock is reset
    gal->MergTime = SAGE_MERGTIME_UNSET;
    break;

  case 1:
    if (previous_type == 0) {
      // A central becoming a satellite takes SAGE26's infall values; TimeOfInfall is the descendant
      // halo's snapshot number as a float
      gal->infallStellarMassState = gal->StellarMass;
      gal->TimeOfInfallState = (float)ctx->snapshot_number;
    }
    // The Type test first, then the float clock test
    if (previous_type == 0 || gal->MergTime > MERGTIME_UNSET_ABOVE) {
      if (fof_central_idx < 0) {
        ERROR_LOG("%s: satellite %lld has no Type 0 FoF central to estimate its clock against",
                  MODULE_NAME, halos[i].HaloNr);
        return -1;
      }
      const double mergtime =
          mimic_sage_estimate_merging_time(&halos[i], &halos[fof_central_idx], ctx->redshift,
                                           MERGER_TIME_FACTOR, ctx->params->G, NULL);
      gal->MergTime = mergtime;
      DEBUG_LOG("Satellite %lld: MergTime %.6g (previous Type %d)", halos[i].HaloNr, mergtime,
                previous_type);
    }
    break;

  case 2:
    // A galaxy with no clock, or a central that lost its subhalo, merges at once
    if (gal->MergTime > (double)MERGTIME_UNSET_ABOVE || previous_type == 0) {
      gal->MergTime = 0.0f;
    }
    /* A central becoming an orphan takes the infall values a central becoming a satellite takes; a
     * Type 1 keeps those of its own infall */
    if (previous_type == 0) {
      gal->infallStellarMassState = gal->StellarMass;
      gal->TimeOfInfallState = (float)ctx->snapshot_number;
    }
    break;

  default:
    break;
  }

  return 0;
}

// ============================================================================
// MODULE LIFECYCLE FUNCTIONS
// ============================================================================

int sage26rate_initialise_merger_clock_init(void) {
  if (check_placement() != 0) {
    return -1;
  }

  // MergerTimeFactor is optional: SAGE26 registers it with a default, so a run file may
  // leave it out
  MERGER_TIME_FACTOR = MERGER_TIME_FACTOR_DEFAULT;
  if (model_has_param("MergerTimeFactor")) {
    LOAD_AND_VALIDATE_RANGE_EXCLUSIVE("MergerTimeFactor", MERGER_TIME_FACTOR, 0.0, 1000.0,
                                      "dynamical-friction merger clock scaling");
  }

  if (!module_configured_in_phase(RECORDER_NAME, MimicConfig.post_timestep,
                                  MimicConfig.num_post_timestep, PROCESSING_MODE_FULL_HALO)) {
    WARNING_LOG("%s runs without %s in modules.post_timestep: merger clocks are assigned, but "
                "no galaxy's previous Type is recorded, so infall is never recorded and "
                "infallStellarMass and TimeOfInfall are written as -1 on every row",
                MODULE_NAME, RECORDER_NAME);
  }

  VERBOSE_LOG("SAGE initialise merger clock initialized");
  VERBOSE_LOG("  MergerTimeFactor = %.3f", MERGER_TIME_FACTOR);
  return 0;
}

int sage26rate_initialise_merger_clock_process(struct ModuleContext *ctx, struct Halo *halos,
                                               int ngal) {
  if (ctx == NULL || ctx->params == NULL) {
    ERROR_LOG("Invalid merger-clock context (ctx=%p)", (void *)ctx);
    return -1;
  }

  if (halos == NULL || ngal <= 0) {
    return 0;
  }

  // The mother halo is the FoF's first halo, whose galaxy row is the FoF's Type 0
  const int fof_central_idx = mimic_find_fof_central_index(halos, ngal);

  for (int i = 0; i < ngal; i++) {
    if (halos[i].galaxy == NULL) {
      continue;
    }
    if (join_galaxy(halos, i, fof_central_idx, ctx) != 0) {
      return -1;
    }
  }

  return 0;
}

int sage26rate_initialise_merger_clock_cleanup(void) {
  VERBOSE_LOG("SAGE initialise merger clock cleaned up");
  return 0;
}
