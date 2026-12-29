/**
 * @file    sage26rate_remember_heating.c
 * @brief   Keeps the heating radius of the radio mode, which never shrinks
 *
 * A black hole that accretes hot gas keeps the gas inside a radius from cooling. The gas stays hot
 * when the black hole later heats less, so the galaxy keeps the largest radius it has reached:
 *
 *     Rheat = max(Rheat, s)
 *     s     = rcool * b A / C
 *
 * s comes from the function that sage26rate_cooling itself uses, at the state the galaxy is in.
 *
 * Symbols:
 *     Rheat   heating radius, the largest s so far [Mpc/h]
 *     s       radius that the present heating supports, from 0 without accretion to rcool where the
 *             heating stops all the radiative cooling [Mpc/h]
 *     rcool   radius inside which the gas cools within a dynamical time [Mpc/h]
 *     b       mass kept from cooling per mass accreted [dimensionless]
 *     A       accretion rate of the black hole [1e10 Msun/h per time]
 *     C       rate at which the hot gas would cool by radiation without heating, the cold streams
 *             not counted [1e10 Msun/h per time]
 *
 * The law of cooling reads Rheat as it stands at the start of the rate segment, so this module runs
 * twice in each: before the rate phase, which also catches what the events of the segment before
 * and a new snapshot's halo changed, and after it, before any event. Only the two modules that
 * sample the star formation histories may stand between, in the places next to the rate phase; they
 * change nothing that s depends on. A peak of s inside a segment can be missed; the error vanishes
 * as segments get shorter.
 *
 * Every galaxy with hot gas is treated, satellites and orphans included, whatever its Regime, as
 * the law cools it. A galaxy in the CGM regime holds none, so s is 0 and Rheat stays.
 *
 * Reference: Croton et al. (2016), equations 18 to 20
 */

#include <math.h>
#include <string.h>

#include "error.h"
#include "globals.h"
#include "module_interface.h"
#include "module_registry.h"
#include "modules/sage26rate_cooling/sage26rate_cooling.h"
#include "types.h"

#define MODULE_NAME "sage26rate_remember_heating"
#define COOLING_NAME "sage26rate_cooling"
#define NOTE_NAME "sage26rate_note_segment_start"
#define SAMPLE_NAME "sage26rate_sample_disk_history"

/** The number of this module's entries in the whole pipeline */
static int count_entries(void) {
  int entries =
      module_count_phase_entries(MODULE_NAME, MimicConfig.pre_timestep,
                                 MimicConfig.num_pre_timestep, PROCESSING_MODE_BY_GALAXY, NULL) +
      module_count_phase_entries(MODULE_NAME, MimicConfig.post_timestep,
                                 MimicConfig.num_post_timestep, PROCESSING_MODE_BY_GALAXY, NULL);
  for (int p = 0; p < MimicConfig.num_substep_phases; p++) {
    const struct ModulePhaseConfig *phase = &MimicConfig.substep_phases[p];
    entries += module_count_phase_entries(MODULE_NAME, phase->modules, phase->num_modules,
                                          PROCESSING_MODE_BY_GALAXY, NULL);
  }
  return entries;
}

/** Whether the substep phase at index p holds the by-galaxy module `name` and nothing else */
static int holds_only(int p, const char *name) {
  if (p < 0 || p >= MimicConfig.num_substep_phases) {
    return 0;
  }
  const struct ModulePhaseConfig *phase = &MimicConfig.substep_phases[p];
  return phase->num_modules == 1 &&
         phase->modules[0].processing_mode == PROCESSING_MODE_BY_GALAXY &&
         strcmp(phase->modules[0].module_name, name) == 0;
}

/** Require this module, and nothing else, on one side of the rate phase: `step` is -1 for the
 *  phases before it and 1 for those after. The place is the one next to the rate phase, or next to
 *  the phase that holds `history` alone where that stands there. */
static int check_side(int rate_phase, int step, const char *history) {
  const int inner = holds_only(rate_phase + step, history) ? rate_phase + step : rate_phase;
  const int p = inner + step;
  if (holds_only(p, MODULE_NAME)) {
    return 0;
  }
  const char *side = step < 0 ? "before" : "after";
  const char *neighbour = MimicConfig.substep_phases[inner].name;
  const struct ModulePhaseConfig *phase =
      p >= 0 && p < MimicConfig.num_substep_phases ? &MimicConfig.substep_phases[p] : NULL;
  if (phase != NULL && module_configured_in_phase(MODULE_NAME, phase->modules, phase->num_modules,
                                                  PROCESSING_MODE_BY_GALAXY)) {
    ERROR_LOG("%s shares the substep phase '%s', directly %s the phase '%s', with another entry: "
              "it must be alone there",
              MODULE_NAME, phase->name, side, neighbour);
  } else {
    ERROR_LOG("%s is missing from the substep phase directly %s the phase '%s': one of its two "
              "entries belongs there, with nothing but %s between it and the rate phase",
              MODULE_NAME, side, neighbour, history);
  }
  return -1;
}

/** Require the two entries that the law relies on, and no other */
static int check_placement(void) {
  int rate_phase = -1;
  for (int p = 0; p < MimicConfig.num_substep_phases; p++) {
    const struct ModulePhaseConfig *phase = &MimicConfig.substep_phases[p];
    if (module_configured_in_phase(COOLING_NAME, phase->modules, phase->num_modules,
                                   PROCESSING_MODE_RATES)) {
      rate_phase = p;
    }
  }
  if (rate_phase < 0) {
    ERROR_LOG("%s requires %s in the rate phase: it keeps the heating radius of that law",
              MODULE_NAME, COOLING_NAME);
    return -1;
  }

  const int entries = count_entries();
  if (entries != 2) {
    ERROR_LOG("%s needs exactly 2 entries, one alone in a substep phase before the rate phase and "
              "one alone in a phase after it: the run file has %d",
              MODULE_NAME, entries);
    return -1;
  }
  if (check_side(rate_phase, -1, NOTE_NAME) != 0) {
    return -1;
  }
  return check_side(rate_phase, 1, SAMPLE_NAME);
}

int sage26rate_remember_heating_init(void) { return check_placement(); }

int sage26rate_remember_heating_process(struct ModuleContext *ctx, struct Halo *halos, int ngal) {
  if (ngal != 1) {
    ERROR_LOG("process_by_galaxy expects ngal=1, got %d", ngal);
    return -1;
  }
  struct GalaxyData *galaxy = halos[0].galaxy;
  if (galaxy == NULL) {
    return 0;
  }
  const double s =
      sage26rate_cooling_hot_gas_law(&halos[0], ctx->redshift, ctx->params).heating_radius;
  galaxy->Rheat = fmax(galaxy->Rheat, s);
  return 0;
}

int sage26rate_remember_heating_cleanup(void) { return 0; }
