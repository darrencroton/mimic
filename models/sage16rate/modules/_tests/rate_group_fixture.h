/**
 * @file    rate_group_fixture.h
 * @brief   Fixture that takes a hand-built FoF group through the configured pipeline
 *
 * A test configures the phases and parameters, starts the module system, fills the rows and runs
 * snapshots:
 *
 *     rate_pipeline_reset();
 *     set_test_model_parameters();
 *     set_test_parameter("Yield", "0.5");
 *     test_phase_add("flows", "sage16rate_star_formation", PROCESSING_MODE_RATES);
 *     TEST_ASSERT(module_system_init() == 0, "start-up should succeed");
 *     struct RateGroup group;
 *     rate_group_create(&group, rows, substeps);
 *     ... set group.ws.halos[i] and its galaxy ...
 *     rate_group_run_snapshot(&group);
 *     rate_group_destroy(&group);
 *
 * The purity probe is on, so a law that keeps state or writes ends the test. Include after the
 * standard test includes, test_phase_config.h and sage_test_fixtures.h. Like that header it
 * carries fixtures only, never assertions.
 */

#ifndef RATE_GROUP_FIXTURE_H
#define RATE_GROUP_FIXTURE_H

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "core/fof_workspace.h"
#include "core/galaxy_pool.h"
#include "core/module_interface.h"
#include "core/module_registry.h"
#include "core/rate_integrator.h"
#include "include/globals.h"
#include "include/proto.h"
#include "include/types.h"
#include "util/memory.h"

/** A FoF group and what the pipeline needs to run it */
struct RateGroup {
  struct FoFWorkspace ws;
  struct GalaxyPool *pool;
  struct ModuleContext ctx;
};

/** Set a parameter that set_test_model_parameters() or an earlier call has set, or add it */
static inline void set_test_parameter(const char *name, const char *value) {
  int i = 0;
  while (i < MimicConfig.NumModelParams &&
         strcmp(MimicConfig.ModelParams[i].param_name, name) != 0) {
    i++;
  }
  snprintf(MimicConfig.ModelParams[i].param_name, MAX_STRING_LEN, "%s", name);
  snprintf(MimicConfig.ModelParams[i].value, MAX_STRING_LEN, "%s", value);
  if (i == MimicConfig.NumModelParams) {
    MimicConfig.NumModelParams++;
  }
}

/** An empty configuration with units, the default integrator and the purity probe */
static inline void rate_pipeline_reset(void) {
  ensure_modules_registered();
  reset_config();
  init_memory_system(0);
  set_units();
  MimicConfig.Hubble_h = 0.73;
  MimicConfig.SubSteps = 1;
  MimicConfig.RateIntegration = (struct MimicRateIntegration){.scheme = RATE_SCHEME_EXPLICIT,
                                                              .relative_tolerance = 1.0e-4,
                                                              .absolute_tolerance = 1.0e-7,
                                                              .max_steps_per_segment = 100000,
                                                              .max_rejections_per_step = 30,
                                                              .check_purity = 1};
}

/** Append a by-galaxy entry to post_timestep, freed by module_system_cleanup() or
 *  free_post_timestep() */
static inline void post_timestep_add(const char *module_name) {
  if (MimicConfig.post_timestep == NULL) {
    MimicConfig.post_timestep =
        mymalloc_cat(TEST_PHASE_MODULE_CAP * sizeof(struct PhaseModuleConfig), MEM_UTILITY);
    MimicConfig.num_post_timestep = 0;
  }
  struct PhaseModuleConfig *entry = &MimicConfig.post_timestep[MimicConfig.num_post_timestep++];
  memset(entry, 0, sizeof(*entry));
  entry->module_name = strdup(module_name);
  entry->processing_mode = PROCESSING_MODE_BY_GALAXY;
}

static inline void free_post_timestep(void) {
  if (MimicConfig.post_timestep == NULL) {
    return;
  }
  for (int i = 0; i < MimicConfig.num_post_timestep; i++) {
    free((void *)MimicConfig.post_timestep[i].module_name);
  }
  myfree(MimicConfig.post_timestep);
  MimicConfig.post_timestep = NULL;
  MimicConfig.num_post_timestep = 0;
}

/** A group of @p rows galaxies at their defaults, row 0 the central and the others satellites */
static inline void rate_group_create(struct RateGroup *group, int rows, int substeps) {
  memset(group, 0, sizeof(*group));
  MimicConfig.SubSteps = substeps;
  group->pool = galaxy_pool_create(rows);
  group->ws.halos = mymalloc_cat(rows * sizeof(struct Halo), MEM_HALOS);
  memset(group->ws.halos, 0, rows * sizeof(struct Halo));
  group->ws.count = group->ws.capacity = group->ws.base_count = rows;
  group->ws.pool = group->pool;
  group->ws.identity = (struct RecordIdentitySpace){
      .unit = 0, .rows_per_unit = 1000, .fits = true, .units = 1, .driver = "vertical"};
  for (int i = 0; i < rows; i++) {
    struct Halo *halo = &group->ws.halos[i];
    halo->Type = i == 0 ? 0 : 1;
    halo->UniqueGalaxyID = 1000 + i;
    halo->SnapNum = 4;
    halo->galaxy = galaxy_pool_alloc(group->pool);
    init_galaxy_defaults(halo->galaxy);
  }
  group->ctx.snapshot_number = 5;
  group->ctx.num_substeps = substeps;
  group->ctx.central_galaxy = &group->ws.halos[0];
  group->ctx.params = &MimicConfig;
}

/** Reset the snapshot's accumulators, as inheritance does, and run the pipeline once */
static inline void rate_group_run_snapshot(struct RateGroup *group) {
  for (int i = 0; i < group->ws.count; i++) {
    reset_galaxy_snapshot_accumulators(group->ws.halos[i].galaxy);
  }
  execute_module_pipeline(&group->ctx, &group->ws);
}

/** Free the group and shut the module system down */
static inline void rate_group_destroy(struct RateGroup *group) {
  module_system_cleanup();
  fof_workspace_destroy(&group->ws);
  galaxy_pool_destroy(group->pool);
}

#endif /* RATE_GROUP_FIXTURE_H */
