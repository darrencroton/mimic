/**
 * @file    test_unit_sage16rate_record_rates.c
 * @brief   Unit tests for the output rates made from the masses the rate laws moved
 *
 * Test cases:
 *   - test_formulas: the four outputs gain the values worked out by hand from given amounts,
 *     beside what they already hold
 *   - test_rates_of_an_integrated_snapshot: through the pipeline, with several substeps and in two
 *     snapshots, the outputs equal the formulas applied to the observers' amounts, once per
 *     snapshot, and the observers hold the mass that moved
 *   - test_disc_and_burst_are_added: galaxies that form stars in the disc and in a burst in one
 *     snapshot report the sum of the two rates, each counted once, and the same for the outflow
 *   - test_init_refuses_full_recycling: init() refuses a RecycleFraction of 1
 *   - test_placement: start-up refuses every place but a single entry in post_timestep
 */

#include "../../../../tests/framework/test_framework.h"
#include "core/module_interface.h"
#include "core/module_registry.h"
#include "include/globals.h"
#include "include/types.h"
#include "util/error.h"
#include "util/memory.h"

#include <math.h>
#include <stdio.h>
#include <string.h>

#include "../../../../tests/framework/test_phase_config.h"

/* Shared SAGE16RATE test fixture boilerplate (counters, config reset, module registration) */
#include "modules/_tests/sage_test_fixtures.h"
#include "modules/_tests/rate_group_fixture.h"

extern int sage16rate_record_rates_init(void);
extern int sage16rate_record_rates_process(struct ModuleContext *ctx, struct Halo *halos, int ngal);

#define RECORD_RATES "sage16rate_record_rates"

int test_formulas(void) {
  static const struct {
    const char *name;
    double vvir, dt, stars, reheated, cooled, accreted;
    double star_formation, outflow, cooling, heating;
  } rows[] = {
      /* 3 / (0.6 * 0.5), 4 / 0.5, 0.5 * 200^2 * 3 / 0.5 and 0.5 * 1.7956e10 * 2e-5 / 0.5 */
      {"all", 200.0, 0.5, 3.0, 4.0, 3.0, 2.0e-5, 10.0, 8.0, 120000.0, 359120.0},
      {"stars alone", 200.0, 0.25, 3.0, 0.0, 0.0, 0.0, 20.0, 0.0, 0.0, 0.0},
      {"reheating alone", 200.0, 0.25, 0.0, 4.0, 0.0, 0.0, 0.0, 16.0, 0.0, 0.0},
      {"cooling alone", 100.0, 0.25, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 20000.0, 0.0},
      {"heating alone", 100.0, 0.25, 0.0, 0.0, 0.0, 1.0e-5, 0.0, 0.0, 0.0, 359120.0},
      {"nothing moved", 200.0, 0.5, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0},
      {"no interval", 200.0, -1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0},
      {"no interval, of length 0", 200.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0},
  };
  static const double before[] = {0.0, 7.0};
  struct ModuleContext ctx = {0};
  rate_pipeline_reset();
  set_test_parameter("RecycleFraction", "0.4");
  post_timestep_add(RECORD_RATES);
  TEST_ASSERT(sage16rate_record_rates_init() == 0, "init should succeed");

  for (size_t i = 0; i < 2 * sizeof(rows) / sizeof(rows[0]); i++) {
    const size_t r = i / 2;
    const double old = before[i % 2];
    struct GalaxyData galaxy = {0};
    galaxy.DiscStarsFormed = rows[r].stars;
    galaxy.ReheatedGas = rows[r].reheated;
    galaxy.CooledGas = rows[r].cooled;
    galaxy.RadioModeAccretedGas = rows[r].accreted;
    galaxy.StarFormationRate = galaxy.SupernovaOutflowRate = (float)old;
    galaxy.Cooling = galaxy.Heating = old;
    struct Halo halo = {.Type = 0, .Vvir = rows[r].vvir, .dT = rows[r].dt, .galaxy = &galaxy};
    TEST_ASSERT(sage16rate_record_rates_process(&ctx, &halo, 1) == 0, "process should succeed");
    TEST_ASSERT(fabs(galaxy.StarFormationRate - old - rows[r].star_formation) <= 1e-5,
                rows[r].name);
    TEST_ASSERT(fabs(galaxy.SupernovaOutflowRate - old - rows[r].outflow) <= 1e-5, rows[r].name);
    TEST_ASSERT(fabs(galaxy.Cooling - old - rows[r].cooling) <= 1e-9, rows[r].name);
    TEST_ASSERT(fabs(galaxy.Heating - old - rows[r].heating) <= 1e-9, rows[r].name);
  }
  free_post_timestep();
  check_memory_leaks();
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

  rate_pipeline_reset();
  set_test_parameter("RadioModeEfficiency", "0.08");
  set_test_parameter("RecycleFraction", "0.4");
  test_phase_add("before", "sage16rate_remember_heating", PROCESSING_MODE_BY_GALAXY);
  test_phase_add("flows", "sage16rate_cooling", PROCESSING_MODE_RATES);
  test_phase_add("after", "sage16rate_remember_heating", PROCESSING_MODE_BY_GALAXY);
  post_timestep_add(RECORD_RATES);
  TEST_ASSERT(module_system_init() == 0, "start-up should succeed");

  struct RateGroup group;
  rate_group_create(&group, ROWS, SUBSTEPS);
  for (int i = 0; i < ROWS; i++) {
    struct Halo *h = &group.ws.halos[i];
    h->Type = types[i];
    h->SnapNum = i == SENTINEL ? -1 : 4;
    h->dT = intervals[i];
    h->Vvir = 170.0 - 20.0 * i;
    h->Rvir = h->Vvir * 0.001;
    h->galaxy->HotGas = hot[i];
    h->galaxy->MetalsHotGas = 0.01 * hot[i];
    h->galaxy->BlackHoleMass = black_holes[i];
  }

  for (int snapshot = 0; snapshot < 2; snapshot++) {
    double cold_before[ROWS], black_hole_before[ROWS];
    for (int i = 0; i < ROWS; i++) {
      cold_before[i] = group.ws.halos[i].galaxy->ColdGas;
      black_hole_before[i] = group.ws.halos[i].galaxy->BlackHoleMass;
    }
    rate_group_run_snapshot(&group);

    for (int i = 0; i < ROWS; i++) {
      const struct Halo *h = &group.ws.halos[i];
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

  rate_group_destroy(&group);
  check_memory_leaks();
  return TEST_PASS;
}

/* A central and a satellite whose discs form stars in the rate phase and are unstable after it, so
 * that part of the cold gas bursts in every substep */
int test_disc_and_burst_are_added(void) {
  enum { ROWS = 2, SUBSTEPS = 3 };
  static const double intervals[ROWS] = {0.0004, 0.0006};

  rate_pipeline_reset();
  set_test_model_parameters();
  set_test_parameter("RecycleFraction", "0.4");
  test_phase_add("flows", "sage16rate_star_formation", PROCESSING_MODE_RATES);
  test_phase_add("disk_instability", "sage16rate_disk_instability", PROCESSING_MODE_BY_GALAXY);
  test_phase_add("disk_instability", "sage16rate_starburst_feedback", PROCESSING_MODE_BY_GALAXY);
  post_timestep_add(RECORD_RATES);
  FILE *capture = tmpfile(); /* the starburst warns that no quasar mode is configured */
  TEST_ASSERT(capture != NULL, "a temporary file should open");
  FILE *old_out = set_log_output(capture);
  const int rc = module_system_init();
  set_log_output(old_out);
  fclose(capture);
  TEST_ASSERT(rc == 0, "start-up should succeed");

  struct RateGroup group;
  rate_group_create(&group, ROWS, SUBSTEPS);
  for (int i = 0; i < ROWS; i++) {
    struct Halo *h = &group.ws.halos[i];
    h->dT = intervals[i];
    h->Vvir = 200.0;
    h->Rvir = 0.2;
    h->Vmax = 100.0f;
    h->galaxy->DiskScaleRadius = 0.0078125f;
    h->galaxy->StellarMass = 1.0;
  }

  for (int snapshot = 0; snapshot < 2; snapshot++) {
    double cold[ROWS], stars[ROWS];
    for (int i = 0; i < ROWS; i++) {
      cold[i] = group.ws.halos[i].galaxy->ColdGas = 10.0 - i; /* the bursts leave little */
      stars[i] = group.ws.halos[i].galaxy->StellarMass;
    }
    rate_group_run_snapshot(&group);

    for (int i = 0; i < ROWS; i++) {
      const struct GalaxyData *g = group.ws.halos[i].galaxy;
      /* Mass leaves the cold gas only for the stars and by reheating */
      const double locked = g->StellarMass - stars[i];
      const double reheated = cold[i] - g->ColdGas - locked;
      const double disc = g->DiscStarsFormed, disc_reheated = g->ReheatedGas;
      printf("  row %d: disc %.4f of %.4f into stars, %.4f of %.4f reheated\n", i, disc, locked,
             disc_reheated, reheated);
      TEST_ASSERT(disc > 0.01 * locked && disc < 0.99 * locked,
                  "both the disc and the bursts should form stars");
      TEST_ASSERT(disc_reheated > 0.01 * reheated && disc_reheated < 0.99 * reheated,
                  "both the disc and the bursts should reheat gas");
      const double rate = locked / (0.6 * intervals[i]);
      const double outflow = reheated / intervals[i];
      TEST_ASSERT(fabs(g->StarFormationRate - rate) <= 1e-6 * rate,
                  "StarFormationRate should be the disc's rate and the bursts', each once");
      TEST_ASSERT(fabs(g->SupernovaOutflowRate - outflow) <= 1e-6 * outflow,
                  "SupernovaOutflowRate should be the disc's rate and the bursts', each once");
    }
  }

  rate_group_destroy(&group);
  check_memory_leaks();
  return TEST_PASS;
}

int test_init_refuses_full_recycling(void) {
  static const struct {
    const char *value;
    int accepted;
  } rows[] = {{"1", 0}, {"-0.1", 0}, {"0", 1}, {"0.43", 1}};

  for (size_t i = 0; i < sizeof(rows) / sizeof(rows[0]); i++) {
    rate_pipeline_reset();
    set_test_parameter("RecycleFraction", rows[i].value);
    post_timestep_add(RECORD_RATES);
    FILE *capture = tmpfile();
    TEST_ASSERT(capture != NULL, "a temporary file should open");
    FILE *old_out = set_log_output(capture);
    const int rc = sage16rate_record_rates_init();
    set_log_output(old_out);
    const char *log = read_captured_log(capture);
    fclose(capture);
    TEST_ASSERT((rc == 0) == (rows[i].accepted != 0), rows[i].value);
    TEST_ASSERT(rows[i].accepted || strstr(log, "RecycleFraction") != NULL,
                "the message should name the parameter");
    free_post_timestep();
    check_memory_leaks();
  }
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
    rate_pipeline_reset();
    set_test_parameter("RecycleFraction", "0.4");
    for (int k = 0; k < rows[i].pre; k++) {
      test_pre_timestep_add(RECORD_RATES, PROCESSING_MODE_BY_GALAXY);
    }
    for (int k = 0; k < rows[i].substep; k++) {
      test_phase_add("disk_instability", RECORD_RATES, PROCESSING_MODE_BY_GALAXY);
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
  TEST_RUN(test_disc_and_burst_are_added);
  TEST_RUN(test_init_refuses_full_recycling);
  TEST_RUN(test_placement);

  TEST_SUMMARY();

  return TEST_RESULT();
}
