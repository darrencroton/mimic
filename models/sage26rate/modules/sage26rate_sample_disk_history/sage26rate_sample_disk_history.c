/**
 * @file    sage26rate_sample_disk_history.c
 * @brief   Samples the star formation histories of the disc once per substep, after the rate phase
 *
 * Runs directly after the rate phase and before every event, and takes what the substep added since
 * sage26rate_note_segment_start noted the values at its start:
 *
 *     S = DiscStarsFormed - SegmentStartDiscStars
 *     M = MetalsStellarMass - SegmentStartMetalsStellarMass
 *
 * The per-substep histories, in the substep's bin b, which sage26rate_finalize_sfr_histories
 * averages:
 *
 *     SfrDisk[b]              += S / ((1 - R) * dt)
 *     SfrDiskColdGas[b]       += ColdGas
 *     SfrDiskColdGasMetals[b] += MetalsColdGas
 *
 * The per-snapshot histories, at the snapshot s being evolved to:
 *
 *     SFHMassDisk[s]  += S
 *     MHMetalsDisk[s] += M
 *
 * Symbols:
 *     S               mass the substep's star formation added to the stars, after recycling
 *                     [1e10 Msun/h]
 *     M               metals locked in those stars [1e10 Msun/h]
 *     R               RecycleFraction, the fraction of the mass of stars formed that returns to the
 *                     cold gas [dimensionless, below 1]
 *     dt              the galaxy's own interval over the number of substeps [(Mpc/h) / (km/s)]
 *     ColdGas, MetalsColdGas   cold gas and its metals at the end of the substep's rate phase
 *                     [1e10 Msun/h]
 *     b               bin of the substep, 10 to a snapshot (shared/sage_sfr_history.h)
 *
 * S / (1 - R) is the mass of stars formed before any is returned, so SfrDisk is a rate of stars
 * formed and SFHMassDisk a mass of stars that stay.
 *
 * Reference: Croton et al. (2006, 2016)
 *
 * Physics from SAGE26 (MIT; Copyright (c) 2019-2026 Semi-Analytic Galaxy Evolution (SAGE)); see
 * models/sage26rate/LICENSE-SAGE26.
 */

#include <string.h>

#include "error.h"
#include "globals.h"
#include "module_interface.h"
#include "module_registry.h"
#include "module_system/parameter_helpers.h"
#include "shared/recycle_fraction.h"
#include "shared/sage_sfr_history.h"
#include "shared/time_parity.h"
#include "types.h"

#define MODULE_NAME "sage26rate_sample_disk_history"
#define NOTE_NAME "sage26rate_note_segment_start"
#define STAR_FORMATION_NAME "sage26rate_star_formation"

static double RECYCLE_FRACTION;

/** Whether the substep phase at index p holds the by-galaxy module `name` and nothing else */
static int holds_only(const int p, const char *name) {
  if (p < 0 || p >= MimicConfig.num_substep_phases) {
    return 0;
  }
  const struct ModulePhaseConfig *phase = &MimicConfig.substep_phases[p];
  return phase->num_modules == 1 &&
         phase->modules[0].processing_mode == PROCESSING_MODE_BY_GALAXY &&
         strcmp(phase->modules[0].module_name, name) == 0;
}

/**
 * @brief The number of entries of a module in the whole pipeline
 *
 * module_count_phase_entries() counts an entry whatever its mode; the mode it is given serves only
 * a second count, not asked for here. post_snapshot is left out: it takes process_snapshot entries
 * only, a mode neither module supports, so start-up refuses one there.
 */
static int entries_of(const char *name) {
  int entries =
      module_count_phase_entries(name, MimicConfig.pre_timestep, MimicConfig.num_pre_timestep,
                                 PROCESSING_MODE_BY_GALAXY, NULL) +
      module_count_phase_entries(name, MimicConfig.post_timestep, MimicConfig.num_post_timestep,
                                 PROCESSING_MODE_BY_GALAXY, NULL);
  for (int p = 0; p < MimicConfig.num_substep_phases; p++) {
    const struct ModulePhaseConfig *phase = &MimicConfig.substep_phases[p];
    entries += module_count_phase_entries(name, phase->modules, phase->num_modules,
                                          PROCESSING_MODE_BY_GALAXY, NULL);
  }
  return entries;
}

/**
 * @brief Require the note, the rate phase that forms stars, and this module, one after the other
 *
 * An event between them, or beside them in their phases, would change the stars or the cold gas of
 * a galaxy before its sample is taken. A second sample anywhere, before or after the substeps
 * included, would count stars again.
 */
static int check_placement(void) {
  int rate_phase = -1;
  for (int p = 0; p < MimicConfig.num_substep_phases; p++) {
    const struct ModulePhaseConfig *phase = &MimicConfig.substep_phases[p];
    if (module_configured_in_phase(STAR_FORMATION_NAME, phase->modules, phase->num_modules,
                                   PROCESSING_MODE_RATES)) {
      rate_phase = p;
    }
  }
  if (rate_phase < 0 || !holds_only(rate_phase - 1, NOTE_NAME) ||
      !holds_only(rate_phase + 1, MODULE_NAME) || entries_of(NOTE_NAME) != 1 ||
      entries_of(MODULE_NAME) != 1) {
    ERROR_LOG("%s must be alone in the substep phase directly after the rate phase that holds %s, "
              "and %s alone in the one directly before it, each as process_by_galaxy and nowhere "
              "else in the pipeline: the samples are what the rate phase added, counted once",
              MODULE_NAME, STAR_FORMATION_NAME, NOTE_NAME);
    return -1;
  }
  return 0;
}

int sage26rate_sample_disk_history_init(void) {
  if (check_placement() != 0) {
    return -1;
  }
  LOAD_PARAM_DOUBLE("RecycleFraction", RECYCLE_FRACTION);
  return mimic_validate_recycle_fraction(MODULE_NAME, RECYCLE_FRACTION);
}

int sage26rate_sample_disk_history_process(struct ModuleContext *ctx, struct Halo *halos,
                                           int ngal) {
  if (ngal != 1) {
    ERROR_LOG("process_by_galaxy expects ngal=1, got %d", ngal);
    return -1;
  }
  const struct Halo *halo = &halos[0];
  struct GalaxyData *galaxy = halo->galaxy;
  if (galaxy == NULL) {
    return 0;
  }

  /* A galaxy at the first snapshot of the list has no interval, and nothing moved. */
  double dt = 0.0;
  const enum MimicObjectTimeStatus status = mimic_object_substep_dt(halo, ctx, &dt);
  if (status == MIMIC_OBJECT_TIME_SKIP_INITIAL) {
    return 0;
  }
  if (status != MIMIC_OBJECT_TIME_OK) {
    ERROR_LOG("%s: no substep interval for halo %lld (SnapNum=%d, dT=%.3e, status=%s)", MODULE_NAME,
              halo->HaloNr, halo->SnapNum, halo->dT, mimic_object_time_status_str(status));
    return -1;
  }

  const double S = galaxy->DiscStarsFormed - galaxy->SegmentStartDiscStars;
  const double M = galaxy->MetalsStellarMass - galaxy->SegmentStartMetalsStellarMass;

  const int bin = mimic_sage_sfr_step_bin(ctx->substep_number, ctx->num_substeps);
  if (mimic_sage_sample_disk_sfr(galaxy, bin, S / (1.0 - RECYCLE_FRACTION), dt) != 0) {
    ERROR_LOG("%s: no history bin for substep %d of %d", MODULE_NAME, ctx->substep_number,
              ctx->num_substeps);
    return -1;
  }
  mimic_sage_record_disk_history(galaxy, ctx->snapshot_number, S, M);
  return 0;
}

int sage26rate_sample_disk_history_cleanup(void) { return 0; }
