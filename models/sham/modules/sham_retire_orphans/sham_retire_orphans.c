/**
 * @file    sham_retire_orphans.c
 * @brief   Survival module that keeps no lost subhalo
 *
 * Runs in modules.pre_timestep (process_full_halo) under either driver, after sham_halo_history.
 * The core leaves a Type 2 row for each branch whose halo was lost since the last snapshot. This
 * module turns every such row to Type 3, so it is neither written nor inherited, and the run holds
 * exactly the halos of the catalogue. A model of what happens to a galaxy after its subhalo is lost
 * replaces this module; shared/sham_pipeline.h states the rule that both must meet.
 */

#include <stddef.h>

#include "error.h"
#include "globals.h"
#include "module_interface.h"
#include "types.h"

#include "shared/sham_pipeline.h"

/** Configured name of this module */
#define RETIRE_ORPHANS_MODULE_NAME "sham_retire_orphans"

int sham_retire_orphans_init(void) {
  if (sham_check_pipeline_order(sham_survival_modules) != 0) {
    return -1;
  }
  if (!MimicConfig.SeedAllSubhalos) {
    ERROR_LOG("%s needs model.seed_all_subhalos: true; without it a halo that first appears as a "
              "satellite has no galaxy, and the run does not hold every halo of the catalogue",
              RETIRE_ORPHANS_MODULE_NAME);
    return -1;
  }
  INFO_LOG("SHAM orphan retirement initialized: no lost subhalo is kept");
  return 0;
}

int sham_retire_orphans_process(struct ModuleContext *ctx, struct Halo *halos, int ngal) {
  (void)ctx;
  if (ngal < 1 || halos == NULL) {
    ERROR_LOG("%s: process needs a FoF workspace with at least one row (ngal=%d, halos=%p)",
              RETIRE_ORPHANS_MODULE_NAME, ngal, (void *)halos);
    return -1;
  }
  for (int i = 0; i < ngal; i++) {
    if (halos[i].Type == 2) {
      halos[i].Type = 3;
    }
  }
  return 0;
}

int sham_retire_orphans_cleanup(void) { return 0; }
