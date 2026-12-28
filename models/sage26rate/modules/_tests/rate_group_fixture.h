/**
 * @file    rate_group_fixture.h
 * @brief   Fixture that takes a hand-built FoF group through the configured pipeline
 *
 * A test configures the phases and parameters, starts the module system, fills the rows and runs
 * one snapshot interval:
 *
 *     rate_pipeline_reset();
 *     sage26rate_test_append_model_parameter("ReIncorporationFactor", "0.5");
 *     test_phase_add("flows", "sage26rate_reincorporation", PROCESSING_MODE_RATES);
 *     TEST_ASSERT(module_system_init() == 0, "start-up should succeed");
 *     struct RateGroup group;
 *     rate_group_create(&group, rows, substeps);
 *     ... set group.ws.halos[i] and its galaxy ...
 *     execute_module_pipeline(&group.ctx, &group.ws);
 *     ... check group.ws.halos[i] and its galaxy ...
 *     rate_group_destroy(&group);
 *
 * The purity probe is on, so a law that keeps state or writes ends the test. Include after the
 * standard test includes and sage_test_fixtures.h. Like that header it carries fixtures only,
 * never assertions.
 */

#ifndef SAGE26RATE_RATE_GROUP_FIXTURE_H
#define SAGE26RATE_RATE_GROUP_FIXTURE_H

#include <string.h>

#include "core/fof_workspace.h"
#include "core/galaxy_pool.h"
#include "core/module_interface.h"
#include "core/module_registry.h"
#include "core/rate_integrator.h"
#include "include/globals.h"
#include "include/types.h"
#include "util/memory.h"

/** A FoF group and what the pipeline needs to run it */
struct RateGroup {
  struct FoFWorkspace ws;
  struct GalaxyPool *pool;
  struct ModuleContext ctx;
};

/** The rate phase's default settings, with the purity probe on */
static inline struct MimicRateIntegration default_rate_integration(void) {
  return (struct MimicRateIntegration){.scheme = RATE_SCHEME_EXPLICIT,
                                       .relative_tolerance = RATE_DEFAULT_RELATIVE_TOLERANCE,
                                       .absolute_tolerance = RATE_DEFAULT_ABSOLUTE_TOLERANCE,
                                       .max_steps_per_segment = RATE_DEFAULT_MAX_STEPS_PER_SEGMENT,
                                       .max_rejections_per_step =
                                           RATE_DEFAULT_MAX_REJECTIONS_PER_STEP,
                                       .check_purity = 1};
}

/** An empty configuration with the default integrator and the purity probe */
static inline void rate_pipeline_reset(void) {
  ensure_modules_registered();
  reset_config();
  init_memory_system(0);
  MimicConfig.SubSteps = 1;
  MimicConfig.RateIntegration = default_rate_integration();
}

/** A group of @p rows galaxies at their defaults, row 0 the central and the others satellites */
static inline void rate_group_create(struct RateGroup *group, const int rows, const int substeps) {
  memset(group, 0, sizeof(*group));
  MimicConfig.SubSteps = substeps;
  group->pool = galaxy_pool_create(rows);
  group->ws.halos = mymalloc_cat(rows * sizeof(struct Halo), MEM_HALOS);
  memset(group->ws.halos, 0, rows * sizeof(struct Halo));
  group->ws.count = group->ws.capacity = group->ws.base_count = rows;
  group->ws.pool = group->pool;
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

#endif /* SAGE26RATE_RATE_GROUP_FIXTURE_H */
