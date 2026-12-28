/**
 * @file    sage26rate_note_segment_start.c
 * @brief   Notes, before the rate phase, what sage26rate_sample_disk_history compares with after it
 *
 * The rate phase adds to a galaxy's stars throughout a substep. This module runs directly before it
 * and copies two values, so that the module directly after it can tell what the substep added:
 *
 *     SegmentStartDiscStars          = DiscStarsFormed
 *     SegmentStartMetalsStellarMass  = MetalsStellarMass
 *
 * Symbols, both in 1e10 Msun/h:
 *     DiscStarsFormed     mass that star formation in the disc has added to the stars since the
 *                         previous snapshot, after recycling
 *     MetalsStellarMass   metals in all of the galaxy's stars
 */

#include "error.h"
#include "module_interface.h"
#include "module_registry.h"
#include "types.h"

int sage26rate_note_segment_start_init(void) {
  /* Nothing else reads the notes. That module checks where both of them stand. */
  if (!module_in_substep_phase("sage26rate_sample_disk_history", PROCESSING_MODE_BY_GALAXY)) {
    ERROR_LOG("sage26rate_note_segment_start requires sage26rate_sample_disk_history in a substep "
              "phase as process_by_galaxy: without it nothing reads the values noted");
    return -1;
  }
  return 0;
}

int sage26rate_note_segment_start_process(struct ModuleContext *ctx, struct Halo *halos, int ngal) {
  (void)ctx;
  if (ngal != 1) {
    ERROR_LOG("process_by_galaxy expects ngal=1, got %d", ngal);
    return -1;
  }
  struct GalaxyData *galaxy = halos[0].galaxy;
  if (galaxy == NULL) {
    return 0;
  }

  galaxy->SegmentStartDiscStars = galaxy->DiscStarsFormed;
  galaxy->SegmentStartMetalsStellarMass = galaxy->MetalsStellarMass;
  return 0;
}

int sage26rate_note_segment_start_cleanup(void) { return 0; }
