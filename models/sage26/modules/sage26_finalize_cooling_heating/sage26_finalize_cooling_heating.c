/**
 * @file    sage26_finalize_cooling_heating.c
 * @brief   SAGE26 end-of-halo normalisation of the Cooling, Heating and OutflowRate sums, and
 *          SAGE26's written mdot rates
 *
 * Divides the Cooling and Heating energies and the SupernovaOutflowRate reheated mass, accumulated
 * undivided over the substeps, by each galaxy's own snapshot interval (that row's dT), and
 * writes the output mdot_cool and mdot_stream from the raw rates sage26_regime_aware_cooling
 * stores. Implements SAGE26's end-of-halo normalisation after its last substep and its HDF5
 * writer's mdot conversion:
 *
 *   Cooling *= 1/dT;  Heating *= 1/dT;  OutflowRate *= 1/dT   (every unmerged galaxy, its own dT)
 *   mdot = (float)(raw * UnitMass_in_g / UnitTime_in_s * SEC_PER_YEAR / SOLAR_MASS)
 *
 * A galaxy that merged or was disrupted this snapshot (Type 3) is not normalised, and a galaxy
 * with no positive interval gets 0 for the three sums. init() requires
 * exactly one post_timestep entry as process_full_halo and no other entry: in a substep phase it
 * would multiply by 1/dT every substep. With CGMrecipeOn 0 the raw rates and outputs stay 0.
 *
 * Physics from SAGE26 (MIT; Copyright (c) 2019-2026 Semi-Analytic Galaxy Evolution (SAGE)); see
 * models/sage26/LICENSE-SAGE26.
 */

#include "constants.h"
#include "error.h"
#include "module_interface.h"
#include "module_system/physical_constants.h"
#include "globals.h"
#include "module_registry.h"
#include "types.h"

static const char *MODULE_NAME = "sage26_finalize_cooling_heating";

// ============================================================================
// HELPER FUNCTIONS
// ============================================================================

/** @brief Whether a row merged or was disrupted this snapshot (SAGE26's mergeType > 0) */
static int has_merged(const struct Halo *halo) { return halo->Type == 3; }

/**
 * @brief The output mdot rates from the raw float rates, as SAGE26's writer forms them
 *
 * SAGE parity: evaluated left to right in double from the widened float raw rate and narrowed to
 * the float output, as SAGE26's writer does, so the output fields declare no output_convert;
 * SEC_PER_YEAR (3.155e7) and SOLAR_MASS (1.989e33) equal SAGE26's. A rate never assigned is the
 * raw creation value 0, written as 0.
 */
static void write_mdot_rates(struct GalaxyData *galaxy, const struct MimicConfig *params) {
  galaxy->mdot_cool = (float)(galaxy->mdot_cool_raw * params->UnitMass_in_g /
                              params->UnitTime_in_s * SEC_PER_YEAR / SOLAR_MASS);
  galaxy->mdot_stream = (float)(galaxy->mdot_stream_raw * params->UnitMass_in_g /
                                params->UnitTime_in_s * SEC_PER_YEAR / SOLAR_MASS);
}

/**
 * @brief Require exactly one post_timestep process_full_halo entry and no other FoF entry
 *
 * Phases accept repeated entries (the registry initialises a module once), so the
 * entries are counted: a second post_timestep entry would normalise twice, and an
 * entry in pre_timestep or a substep phase would normalise the energies before or
 * between the substeps that accumulate them.
 */
static int check_placement(void) {
  if (module_count_phase_entries(MODULE_NAME, MimicConfig.pre_timestep,
                                 MimicConfig.num_pre_timestep, PROCESSING_MODE_FULL_HALO,
                                 NULL) > 0) {
    ERROR_LOG("%s is configured in modules.pre_timestep; it must run only in "
              "modules.post_timestep, once per FoF step after the substeps",
              MODULE_NAME);
    return -1;
  }
  for (int p = 0; p < MimicConfig.num_substep_phases; p++) {
    const struct ModulePhaseConfig *phase = &MimicConfig.substep_phases[p];
    if (module_count_phase_entries(MODULE_NAME, phase->modules, phase->num_modules,
                                   PROCESSING_MODE_FULL_HALO, NULL) > 0) {
      ERROR_LOG("%s is configured in substep phase '%s'; it must run only in "
                "modules.post_timestep, or it multiplies by 1/dT once per substep",
                MODULE_NAME, phase->name != NULL ? phase->name : "(unnamed)");
      return -1;
    }
  }
  int full_halo_entries = 0;
  const int entries = module_count_phase_entries(MODULE_NAME, MimicConfig.post_timestep,
                                                 MimicConfig.num_post_timestep,
                                                 PROCESSING_MODE_FULL_HALO, &full_halo_entries);
  if (entries != 1 || full_halo_entries != 1) {
    ERROR_LOG("%s must be configured exactly once in modules.post_timestep as process_full_halo "
              "(found %d entries, %d as process_full_halo)",
              MODULE_NAME, entries, full_halo_entries);
    return -1;
  }
  return 0;
}

// ============================================================================
// MODULE LIFECYCLE FUNCTIONS
// ============================================================================

int sage26_finalize_cooling_heating_init(void) {
  if (check_placement() != 0) {
    return -1;
  }
  VERBOSE_LOG("SAGE finalize cooling and heating module initialized");
  return 0;
}

int sage26_finalize_cooling_heating_process(struct ModuleContext *ctx, struct Halo *halos,
                                            int ngal) {
  if (halos == NULL || ngal <= 0) {
    return 0;
  }
  const struct MimicConfig *params = ctx->params;

  // Each galaxy accumulated its rates over its own interval, so each row's sums are divided by
  // that row's own dT. Workspace rows without a galaxy are not galaxies and are skipped.
  for (int i = 0; i < ngal; i++) {
    // Don't bother with galaxies that have already merged
    if (halos[i].galaxy == NULL || has_merged(&halos[i])) {
      continue;
    }
    // Where the core gives a row no positive interval (its snapshot-zero birth, dT = -1) no
    // physics ran for it this snapshot, and its three sums are set to 0. The mdot rates are
    // still written from their raw values, as the writer writes every output galaxy's.
    if (!(halos[i].dT > 0.0)) {
      halos[i].galaxy->Cooling = 0.0;
      halos[i].galaxy->Heating = 0.0;
      halos[i].galaxy->SupernovaOutflowRate = 0.0f;
      write_mdot_rates(halos[i].galaxy, params);
      continue;
    }
    const double inv_deltaT = 1.0 / halos[i].dT;
    halos[i].galaxy->Cooling *= inv_deltaT;
    halos[i].galaxy->Heating *= inv_deltaT;
    halos[i].galaxy->SupernovaOutflowRate *= inv_deltaT;
    write_mdot_rates(halos[i].galaxy, params);
  }

  return 0;
}

int sage26_finalize_cooling_heating_cleanup(void) {
  VERBOSE_LOG("SAGE finalize cooling and heating module cleaned up");
  return 0;
}
