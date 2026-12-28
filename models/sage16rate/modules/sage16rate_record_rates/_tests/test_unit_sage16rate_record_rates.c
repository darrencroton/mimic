/**
 * @file    test_unit_sage16rate_record_rates.c
 * @brief   Unit tests for the output rates made from the masses the rate laws moved
 *
 * Test cases:
 *   - test_formulas: Cooling and Heating gain the values worked out by hand from given amounts,
 *     beside what they already hold
 *   - test_rates_of_an_integrated_snapshot: through the pipeline, with several substeps and in two
 *     snapshots, the outputs equal the formulas applied to the observers' amounts, once per
 *     snapshot, and the observers hold the mass that moved
 *   - test_placement: start-up refuses every place but a single entry in post_timestep
 */

#include "../../../../tests/framework/test_framework.h"
#include "core/fof_workspace.h"
#include "core/galaxy_pool.h"
#include "core/module_interface.h"
#include "core/module_registry.h"
#include "core/rate_integrator.h"
#include "include/globals.h"
#include "include/proto.h"
#include "include/types.h"
#include "util/error.h"
#include "util/memory.h"

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "../../../../tests/framework/test_phase_config.h"

/* Shared SAGE16RATE test fixture boilerplate (counters, config reset, module registration) */
#include "modules/_tests/sage_test_fixtures.h"

extern int sage16rate_record_rates_init(void);
extern int sage16rate_record_rates_process(struct ModuleContext *ctx, struct Halo *halos, int ngal);

#define RECORD_RATES "sage16rate_record_rates"

/** Append an entry to post_timestep, freed by module_system_cleanup() or free_post_timestep() */
static void post_timestep_add(const char *module_name) {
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

static void free_post_timestep(void) {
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

int test_formulas(void) {
  static const struct {
    const char *name;
    double vvir, dt, cooled, accreted;
    double cooling, heating;
  } rows[] = {
      /* 0.5 * 200^2 * 3 / 0.5 and 0.5 * 1.7956e10 * 2e-5 / 0.5 */
      {"both", 200.0, 0.5, 3.0, 2.0e-5, 120000.0, 359120.0},
      {"cooling alone", 100.0, 0.25, 1.0, 0.0, 20000.0, 0.0},
      {"heating alone", 100.0, 0.25, 0.0, 1.0e-5, 0.0, 359120.0},
      {"nothing moved", 200.0, 0.5, 0.0, 0.0, 0.0, 0.0},
      {"no interval", 200.0, -1.0, 0.0, 0.0, 0.0, 0.0},
      {"no interval, of length 0", 200.0, 0.0, 0.0, 0.0, 0.0, 0.0},
  };
  static const double before[] = {0.0, 7.0};
  struct ModuleContext ctx = {0};

  for (size_t i = 0; i < 2 * sizeof(rows) / sizeof(rows[0]); i++) {
    const size_t r = i / 2;
    struct GalaxyData galaxy = {0};
    galaxy.CooledGas = rows[r].cooled;
    galaxy.RadioModeAccretedGas = rows[r].accreted;
    galaxy.Cooling = before[i % 2];
    galaxy.Heating = before[i % 2];
    struct Halo halo = {.Type = 0, .Vvir = rows[r].vvir, .dT = rows[r].dt, .galaxy = &galaxy};
    TEST_ASSERT(sage16rate_record_rates_process(&ctx, &halo, 1) == 0, "process should succeed");
    TEST_ASSERT(fabs(galaxy.Cooling - before[i % 2] - rows[r].cooling) <= 1e-9, rows[r].name);
    TEST_ASSERT(fabs(galaxy.Heating - before[i % 2] - rows[r].heating) <= 1e-9, rows[r].name);
  }
  return TEST_PASS;
}

/* A central, a satellite and an orphan with intervals of their own, a galaxy at its first snapshot
 * and a consumed one. The black holes are small enough for some gas to cool past them. */
int test_rates_of_an_integrated_snapshot(void) {
  enum { ROWS = 5, SENTINEL = 3, CONSUMED = 4, SUBSTEPS = 4 };
  static const int types[ROWS] = {0, 1, 2, 0, 3};
  static const double intervals[ROWS] = {0.0004, 0.0006, 0.0005, -1.0, 0.0004};
  static const double hot[ROWS] = {5.0, 1.0, 0.2, 1.0, 1.0};
  static const double black_holes[ROWS] = {1.0e-6, 5.0e-7, 1.0e-7, 1.0e-6, 1.0e-6};

  ensure_modules_registered();
  reset_config();
  init_memory_system(0);
  set_units();
  MimicConfig.Hubble_h = 0.73;
  MimicConfig.NumModelParams = 1;
  snprintf(MimicConfig.ModelParams[0].param_name, MAX_STRING_LEN, "RadioModeEfficiency");
  snprintf(MimicConfig.ModelParams[0].value, MAX_STRING_LEN, "0.08");
  MimicConfig.SubSteps = SUBSTEPS;
  MimicConfig.RateIntegration = (struct MimicRateIntegration){.scheme = RATE_SCHEME_EXPLICIT,
                                                              .relative_tolerance = 1.0e-4,
                                                              .absolute_tolerance = 1.0e-7,
                                                              .max_steps_per_segment = 100000,
                                                              .max_rejections_per_step = 30,
                                                              .check_purity = 1};
  test_phase_add("flows", "sage16rate_cooling", PROCESSING_MODE_RATES);
  post_timestep_add(RECORD_RATES);
  TEST_ASSERT(module_system_init() == 0, "start-up should succeed");

  struct GalaxyPool *pool = galaxy_pool_create(ROWS);
  struct FoFWorkspace ws = {0};
  ws.halos = mymalloc_cat(ROWS * sizeof(struct Halo), MEM_HALOS);
  memset(ws.halos, 0, ROWS * sizeof(struct Halo));
  ws.count = ws.capacity = ws.base_count = ROWS;
  ws.pool = pool;
  ws.identity = (struct RecordIdentitySpace){
      .unit = 0, .rows_per_unit = 1000, .fits = true, .units = 1, .driver = "vertical"};
  for (int i = 0; i < ROWS; i++) {
    struct Halo *h = &ws.halos[i];
    h->Type = types[i];
    h->UniqueGalaxyID = 1000 + i;
    h->SnapNum = i == SENTINEL ? -1 : 4;
    h->dT = intervals[i];
    h->Vvir = 170.0 - 20.0 * i;
    h->Rvir = h->Vvir * 0.001;
    h->galaxy = galaxy_pool_alloc(pool);
    init_galaxy_defaults(h->galaxy);
    h->galaxy->HotGas = hot[i];
    h->galaxy->MetalsHotGas = 0.01 * hot[i];
    h->galaxy->BlackHoleMass = black_holes[i];
  }
  struct ModuleContext ctx = {0};
  ctx.snapshot_number = 5;
  ctx.num_substeps = SUBSTEPS;
  ctx.central_galaxy = &ws.halos[0];
  ctx.params = &MimicConfig;

  for (int snapshot = 0; snapshot < 2; snapshot++) {
    double cold_before[ROWS], black_hole_before[ROWS];
    for (int i = 0; i < ROWS; i++) {
      reset_galaxy_snapshot_accumulators(ws.halos[i].galaxy);
      cold_before[i] = ws.halos[i].galaxy->ColdGas;
      black_hole_before[i] = ws.halos[i].galaxy->BlackHoleMass;
    }
    execute_module_pipeline(&ctx, &ws);

    for (int i = 0; i < ROWS; i++) {
      const struct Halo *h = &ws.halos[i];
      const struct GalaxyData *g = h->galaxy;
      if (i == SENTINEL || i == CONSUMED) {
        TEST_ASSERT(g->Cooling == 0.0 && g->Heating == 0.0 && g->HotGas == hot[i],
                    "a row with no interval, or consumed, should record nothing");
        continue;
      }
      const double cooling = 0.5 * h->Vvir * h->Vvir * g->CooledGas / h->dT;
      const double heating = 0.5 * 1.34e5 * 1.34e5 * g->RadioModeAccretedGas / h->dT;
      TEST_ASSERT(g->CooledGas > 0.0 && g->RadioModeAccretedGas > 0.0, "gas should have moved");
      TEST_ASSERT(fabs(g->Cooling - cooling) <= 1e-14 * cooling, "Cooling should be counted once");
      TEST_ASSERT(fabs(g->Heating - heating) <= 1e-14 * heating, "Heating should be counted once");
      TEST_ASSERT(fabs(g->ColdGas - cold_before[i] - g->CooledGas) <= 1e-13 * hot[i],
                  "CooledGas should be what the cold gas gained");
      TEST_ASSERT(fabs(g->BlackHoleMass - black_hole_before[i] - g->RadioModeAccretedGas) <=
                      1e-10 * g->RadioModeAccretedGas,
                  "RadioModeAccretedGas should be what the black hole gained");
    }
  }

  module_system_cleanup();
  fof_workspace_destroy(&ws);
  galaxy_pool_destroy(pool);
  check_memory_leaks();
  return TEST_PASS;
}

int test_placement(void) {
  static const struct {
    const char *name;
    int pre, substep, post;
    int accepted;
  } rows[] = {{"once in post_timestep", 0, 0, 1, 1},  {"nowhere", 0, 0, 0, 0},
              {"in pre_timestep", 1, 0, 0, 0},        {"in a substep phase", 0, 1, 0, 0},
              {"twice in post_timestep", 0, 0, 2, 0}, {"in a substep phase too", 0, 1, 1, 0},
              {"in pre_timestep too", 1, 0, 1, 0}};

  for (size_t i = 0; i < sizeof(rows) / sizeof(rows[0]); i++) {
    reset_config();
    init_memory_system(0);
    for (int k = 0; k < rows[i].pre; k++) {
      test_pre_timestep_add(RECORD_RATES, PROCESSING_MODE_BY_GALAXY);
    }
    for (int k = 0; k < rows[i].substep; k++) {
      test_phase_add("galaxy_physics", RECORD_RATES, PROCESSING_MODE_BY_GALAXY);
    }
    for (int k = 0; k < rows[i].post; k++) {
      post_timestep_add(RECORD_RATES);
    }
    FILE *capture = tmpfile();
    TEST_ASSERT(capture != NULL, "a temporary file should open");
    FILE *old_out = set_log_output(capture);
    const int rc = sage16rate_record_rates_init();
    set_log_output(old_out);
    const char *log = read_captured_log(capture);
    fclose(capture);

    TEST_ASSERT((rc == 0) == (rows[i].accepted != 0), rows[i].name);
    TEST_ASSERT(rows[i].accepted || strstr(log, "exactly once, in post_timestep") != NULL,
                "the message should say where the module belongs");
    test_free_pre_timestep();
    test_free_substep_phases();
    free_post_timestep();
    check_memory_leaks();
  }
  return TEST_PASS;
}

int main(void) {
  initialize_error_handling(LOG_LEVEL_WARNING, NULL);
  printf("============================================================\n");
  printf("UNIT TEST: Output Rates of the Rate Laws\n");
  printf("============================================================\n");

  TEST_RUN(test_formulas);
  TEST_RUN(test_rates_of_an_integrated_snapshot);
  TEST_RUN(test_placement);

  TEST_SUMMARY();

  return TEST_RESULT();
}
