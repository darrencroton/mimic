/**
 * @file    test_unit_sage16rate_remember_heating.c
 * @brief   Unit and rate-phase tests of the heating radius that the radio mode leaves behind
 *
 * Most cases use metal-free hot gas of 1 in a halo of Vvir = 170 km/s and Rvir = 0.17 Mpc/h, with a
 * RadioModeEfficiency of 0.08. By hand from the law of sage16rate_cooling, the gas would cool
 * without heating at C = 43.197681140962 per unit time, inside rcool = 0.014687211587927 Mpc/h, and
 * a black hole of 1e-6 accretes at the Bondi rate, 1.4908074780e-5. A unit accreted keeps
 * b = 621314.8789 units from cooling, so
 *
 *     s = rcool * b A / C = 0.0031492869500714 Mpc/h     for a black hole of 1e-6
 *                           0.012597147800286             for one of 4e-6
 *
 * and nothing cools from 4.6637e-6 upwards, where s is rcool.
 *
 * Test cases:
 *   - test_radius_rises_and_never_falls: the radius follows s up, stays when s falls, and stays
 *     where there is no hot gas or no halo
 *   - test_repeated_calls: 1000 calls on one state change nothing after the first
 *   - test_radius_is_the_laws_own: over a table of states the radius is, bit for bit, the one the
 *     law's function gives, for a central, a satellite and an orphan
 *   - test_only_the_radius_changes: no other byte of the galaxy or its halo changes
 *   - test_past_heating_holds_the_next_segment: when the black hole heats less in the second of two
 *     segments, the cooling there is still held back by the radius of the first
 *   - test_both_ends_of_a_segment_count: the radius is the law's at the start of a segment in
 *     which s falls and at the end of one in which it rises, so both entries are needed
 *   - test_radius_stays_with_its_galaxy: through the pipeline, a galaxy that becomes a satellite
 *     and then an orphan, one that is stripped, and one whose hot gas is emptied and refilled
 *     keep it
 *   - test_placement: start-up accepts the two entries directly beside the rate phase and refuses
 *     every other arrangement, naming the module and what is wrong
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
#include "modules/sage16rate_cooling/sage16rate_cooling.h"

extern int sage16rate_remember_heating_process(struct ModuleContext *ctx, struct Halo *halos,
                                               int ngal);

#define REMEMBER "sage16rate_remember_heating"
#define COOLING "sage16rate_cooling"

/* Hand-worked values of the halo most cases share */
static const double UNHEATED_RATE = 43.197681140962;
static const double RCOOL = 0.014687211587927;
static const double S_OF_1 = 0.0031492869500714; /* a black hole of 1e-6 */
static const double S_OF_4 = 0.012597147800286;  /* a black hole of 4e-6 */

/** Relative tolerance on a hand-worked value: the cooling tables are read in single precision */
static const double HAND_TOLERANCE = 3.0e-6;

static int close_to(double value, double wanted, double tolerance) {
  return fabs(value - wanted) <= tolerance * fabs(wanted);
}

/** Start the module system with `other_law`, when given, beside the cooling in the rate phase */
static int start_pipeline(const char *other_law) {
  rate_pipeline_reset();
  set_test_model_parameters();
  set_test_parameter("RadioModeEfficiency", "0.08");
  test_phase_add("before", REMEMBER, PROCESSING_MODE_BY_GALAXY);
  test_phase_add("flows", COOLING, PROCESSING_MODE_RATES);
  if (other_law != NULL) {
    test_phase_add("flows", other_law, PROCESSING_MODE_RATES);
  }
  test_phase_add("after", REMEMBER, PROCESSING_MODE_BY_GALAXY);
  return module_system_init();
}

/** One call on a galaxy, outside the pipeline */
static int remember(struct Halo *halo) {
  struct ModuleContext ctx = {.params = &MimicConfig, .num_substeps = 1};
  return sage16rate_remember_heating_process(&ctx, halo, 1);
}

int test_radius_rises_and_never_falls(void) {
  static const struct {
    const char *name;
    double vvir, rvir, hot, black_hole;
    double radius;
  } steps[] = {
      {"no black hole", 170.0, 0.17, 1.0, 0.0, 0.0},
      {"the first heating", 170.0, 0.17, 1.0, 1.0e-6, 0.0031492869500714},
      {"more heating", 170.0, 0.17, 1.0, 4.0e-6, 0.012597147800286},
      {"less heating", 170.0, 0.17, 1.0, 1.0e-6, 0.012597147800286},
      {"none", 170.0, 0.17, 1.0, 0.0, 0.012597147800286},
      {"no hot gas", 170.0, 0.17, 0.0, 1.0e-2, 0.012597147800286},
      {"no virial radius", 170.0, 0.0, 1.0, 1.0e-2, 0.012597147800286},
      {"no virial velocity", 0.0, 0.17, 1.0, 1.0e-2, 0.012597147800286},
      {"all the cooling stopped: rcool", 170.0, 0.17, 1.0, 1.0e-2, 0.014687211587927},
      /* rcool goes as the square root of the hot gas: half as large, then twice */
      {"all stopped, inside a smaller rcool", 170.0, 0.17, 0.25, 1.0e-2, 0.014687211587927},
      {"all stopped, inside a larger rcool", 170.0, 0.17, 4.0, 1.0, 0.029374423175855},
  };
  TEST_ASSERT(start_pipeline(NULL) == 0, "start-up should succeed");
  struct GalaxyData galaxy = {0};
  double previous = 0.0;
  for (size_t i = 0; i < sizeof(steps) / sizeof(steps[0]); i++) {
    struct Halo halo = {.Vvir = steps[i].vvir, .Rvir = steps[i].rvir, .galaxy = &galaxy};
    galaxy.HotGas = steps[i].hot;
    galaxy.BlackHoleMass = steps[i].black_hole;
    TEST_ASSERT(remember(&halo) == 0, "process should succeed");
    TEST_ASSERT(close_to(galaxy.Rheat, steps[i].radius, HAND_TOLERANCE), steps[i].name);
    TEST_ASSERT(galaxy.Rheat >= previous, "the radius must never fall");
    TEST_ASSERT(i == 0 || steps[i].radius != steps[i - 1].radius || galaxy.Rheat == previous,
                "a radius that does not rise must keep every bit");
    previous = galaxy.Rheat;
  }

  struct Halo without_galaxy = {.Vvir = 170.0, .Rvir = 0.17};
  TEST_ASSERT(remember(&without_galaxy) == 0, "a row without a galaxy is left alone");
  module_system_cleanup();
  check_memory_leaks();
  return TEST_PASS;
}

int test_repeated_calls(void) {
  TEST_ASSERT(start_pipeline(NULL) == 0, "start-up should succeed");
  struct GalaxyData galaxy, first;
  memset(&galaxy, 0, sizeof(galaxy));
  galaxy.HotGas = 1.0;
  galaxy.BlackHoleMass = 1.0e-6;
  struct Halo halo = {.Vvir = 170.0, .Rvir = 0.17, .galaxy = &galaxy};
  TEST_ASSERT(remember(&halo) == 0, "process should succeed");
  TEST_ASSERT(close_to(galaxy.Rheat, S_OF_1, HAND_TOLERANCE), "the first call sets the radius");
  memcpy(&first, &galaxy, sizeof(first));
  for (int i = 0; i < 1000; i++) {
    TEST_ASSERT(remember(&halo) == 0, "process should succeed");
    TEST_ASSERT(memcmp(&first, &galaxy, sizeof(first)) == 0, "a later call must change nothing");
  }
  module_system_cleanup();
  check_memory_leaks();
  return TEST_PASS;
}

int test_radius_is_the_laws_own(void) {
  static const double velocities[] = {60.0, 170.0, 1500.0};
  static const double contents[] = {1.0e-4, 0.03, 1.0, 40.0, 1.0e4};
  static const double black_holes[] = {1.0e-8, 1.0e-6, 1.0e-4, 1.0e-2};
  TEST_ASSERT(start_pipeline(NULL) == 0, "start-up should succeed");
  for (int n = 0; n < 3 * 3 * 5 * 4; n++) {
    struct GalaxyData galaxy = {0};
    galaxy.HotGas = contents[(n / 9) % 5];
    galaxy.MetalsHotGas = 0.01 * galaxy.HotGas;
    galaxy.BlackHoleMass = black_holes[n / 45];
    const double Vvir = velocities[(n / 3) % 3];
    /* A central, a satellite and an orphan */
    struct Halo halo = {.Type = n % 3, .Vvir = Vvir, .Rvir = 0.001 * Vvir, .galaxy = &galaxy};
    const double s = sage16rate_cooling_law(&halo, &MimicConfig).heating_radius;
    TEST_ASSERT(s > 0.0, "a black hole in hot gas should support a radius");
    TEST_ASSERT(remember(&halo) == 0, "process should succeed");
    TEST_ASSERT(galaxy.Rheat == s, "the radius should be the law's, whatever the galaxy's type");
  }
  module_system_cleanup();
  check_memory_leaks();
  return TEST_PASS;
}

int test_only_the_radius_changes(void) {
  TEST_ASSERT(start_pipeline(NULL) == 0, "start-up should succeed");
  struct GalaxyData galaxy, galaxy_before;
  struct Halo halo, halo_before;
  /* A pattern in every byte, then the values the module reads */
  memset(&galaxy, 0x3f, sizeof(galaxy));
  memset(&halo, 0x3f, sizeof(halo));
  galaxy.HotGas = 1.0;
  galaxy.MetalsHotGas = 0.0;
  galaxy.BlackHoleMass = 1.0e-6;
  galaxy.Rheat = 0.001;
  halo.Vvir = 170.0;
  halo.Rvir = 0.17;
  halo.galaxy = &galaxy;
  memcpy(&galaxy_before, &galaxy, sizeof(galaxy));
  memcpy(&halo_before, &halo, sizeof(halo));

  TEST_ASSERT(remember(&halo) == 0, "process should succeed");
  TEST_ASSERT(close_to(galaxy.Rheat, S_OF_1, HAND_TOLERANCE), "the radius should rise");
  galaxy.Rheat = 0.001;
  TEST_ASSERT(memcmp(&galaxy, &galaxy_before, sizeof(galaxy)) == 0, "nothing else may change");
  TEST_ASSERT(memcmp(&halo, &halo_before, sizeof(halo)) == 0, "the halo may not change");
  module_system_cleanup();
  check_memory_leaks();
  return TEST_PASS;
}

/** Give one row of a group metal-free hot gas of 1 in the halo most cases share */
static void fill_row(struct Halo *halo, double dT, double black_hole) {
  halo->dT = dT;
  halo->Vvir = 170.0;
  halo->Rvir = 0.17;
  halo->galaxy->HotGas = 1.0;
  halo->galaxy->BlackHoleMass = black_hole;
}

/* The intervals are so short that the hot gas and the black holes hardly change, by 5e-8 of
 * themselves, and what cools in one, over the interval, is the rate at its start. Each snapshot is
 * one segment. Row 0 has a black hole of 4e-6 in the first and of 1e-6 in the second; row 1, a
 * satellite, has one of 1e-6 in both and so shows what the second would cool without the first. */
int test_past_heating_holds_the_next_segment(void) {
  enum { ROWS = 2 };
  const double dT = 1.0e-9, tolerance = 2.0e-5;
  TEST_ASSERT(start_pipeline(NULL) == 0, "start-up should succeed");
  struct RateGroup group;
  rate_group_create(&group, ROWS, 1);
  struct GalaxyData *changed = group.ws.halos[0].galaxy, *steady = group.ws.halos[1].galaxy;
  fill_row(&group.ws.halos[0], dT, 4.0e-6);
  fill_row(&group.ws.halos[1], dT, 1.0e-6);
  const double held_by_4 = UNHEATED_RATE * (1.0 - S_OF_4 / RCOOL); /* 6.1472 */
  const double held_by_1 = UNHEATED_RATE * (1.0 - S_OF_1 / RCOOL); /* 33.935 */

  rate_group_run_snapshot(&group);
  TEST_ASSERT(close_to(changed->Rheat, S_OF_4, tolerance), "the first segment's radius");
  TEST_ASSERT(close_to(changed->CooledGas / dT, held_by_4, tolerance), "the first's cooling");
  TEST_ASSERT(close_to(steady->CooledGas / dT, held_by_1, tolerance), "less heating, more cooling");

  changed->BlackHoleMass = 1.0e-6;
  const double radius = changed->Rheat;
  rate_group_run_snapshot(&group);
  TEST_ASSERT(changed->Rheat == radius, "the radius should stand while the heating is less");
  TEST_ASSERT(close_to(changed->CooledGas / dT, held_by_4, tolerance),
              "the second segment should cool as the radius of the first allows");
  TEST_ASSERT(close_to(steady->CooledGas / dT, held_by_1, tolerance),
              "without that radius the same galaxy cools more than five times as fast");
  TEST_ASSERT(close_to(changed->RadioModeAccretedGas, steady->RadioModeAccretedGas, tolerance),
              "the black hole accretes what the present state gives, whatever the radius");

  rate_group_destroy(&group);
  check_memory_leaks();
  return TEST_PASS;
}

/* In one segment a satellite is stripped of about half its hot gas, which its central receives. At
 * a given accretion rate s goes as 1 / HotGas, so it falls on the central and rises on the
 * satellite. The largest s is the central's at the start, which only the entry before the rate
 * phase sees, and the satellite's at the end, which only the entry after it sees. */
int test_both_ends_of_a_segment_count(void) {
  enum { ROWS = 2, CENTRAL = 0, SATELLITE = 1 };
  double start[ROWS], end[ROWS];
  TEST_ASSERT(start_pipeline("sage16rate_stripping") == 0, "start-up should succeed");
  struct RateGroup group;
  rate_group_create(&group, ROWS, 1);
  for (int i = 0; i < ROWS; i++) {
    fill_row(&group.ws.halos[i], 1.0e-9, 1.0e-6);
    start[i] = sage16rate_cooling_law(&group.ws.halos[i], &MimicConfig).heating_radius;
  }
  group.ws.halos[SATELLITE].Mvir = 1.0; /* its share of baryons is 0.17, so the excess is 0.83 */

  rate_group_run_snapshot(&group);
  for (int i = 0; i < ROWS; i++) {
    end[i] = sage16rate_cooling_law(&group.ws.halos[i], &MimicConfig).heating_radius;
  }
  TEST_ASSERT(end[CENTRAL] < 0.8 * start[CENTRAL], "s should fall on the central");
  TEST_ASSERT(end[SATELLITE] > 1.5 * start[SATELLITE], "s should rise on the satellite");
  TEST_ASSERT(group.ws.halos[CENTRAL].galaxy->Rheat == start[CENTRAL],
              "the central's radius should be the law's at the start of the segment, bit for bit");
  TEST_ASSERT(group.ws.halos[SATELLITE].galaxy->Rheat == end[SATELLITE],
              "the satellite's radius should be the law's at the end of the segment, bit for bit");

  rate_group_destroy(&group);
  check_memory_leaks();
  return TEST_PASS;
}

int test_radius_stays_with_its_galaxy(void) {
  enum { ROWS = 3, MOVING = 0, STRIPPED = 1, EMPTIED = 2 };
  const double dT = 1.0e-9, tolerance = 2.0e-5;
  static const double radii[ROWS] = {0.007, 0.005, 0.009};
  TEST_ASSERT(start_pipeline("sage16rate_stripping") == 0, "start-up should succeed");
  struct RateGroup group;
  rate_group_create(&group, ROWS, 2);
  for (int i = 0; i < ROWS; i++) {
    /* Without a black hole nothing but the memory can hold the cooling back or change it */
    fill_row(&group.ws.halos[i], dT, 0.0);
    group.ws.halos[i].Mvir = 100.0; /* its share of baryons, 17, is above what it holds */
    group.ws.halos[i].galaxy->Rheat = radii[i];
  }
  /* A share of 0.17 * 1 leaves an excess of 0.83, 0.415 of it demanded in each segment */
  group.ws.halos[STRIPPED].Mvir = 1.0;
  group.ws.halos[EMPTIED].galaxy->HotGas = 0.0;
  struct Halo *const rows = group.ws.halos;

  rate_group_run_snapshot(&group);
  TEST_ASSERT(rows[STRIPPED].galaxy->HotGas < 0.7, "the satellite should be stripped");
  TEST_ASSERT(rows[MOVING].galaxy->HotGas > 1.3, "the central should receive its gas");
  TEST_ASSERT(rows[EMPTIED].galaxy->CooledGas == 0.0, "nothing cools without hot gas");
  for (int i = 0; i < ROWS; i++) {
    TEST_ASSERT(rows[i].galaxy->Rheat == radii[i], "the radius should stay, to the last bit");
  }

  /* The emptied galaxy gets its gas back, and the old radius holds its cooling back */
  rows[EMPTIED].galaxy->HotGas = 1.0;
  rate_group_run_snapshot(&group);
  TEST_ASSERT(rows[EMPTIED].galaxy->Rheat == radii[EMPTIED], "the radius should stay");
  TEST_ASSERT(close_to(rows[EMPTIED].galaxy->CooledGas / dT,
                       UNHEATED_RATE * (1.0 - radii[EMPTIED] / RCOOL), tolerance),
              "the refilled gas should cool as the old radius allows");

  /* The central of the first two snapshots becomes a satellite, then an orphan, of another */
  rows[MOVING].Type = 1;
  rows[STRIPPED].Type = 0;
  group.ctx.central_galaxy = &rows[STRIPPED];
  for (int type = 1; type <= 2; type++) {
    rows[MOVING].Type = type;
    rows[MOVING].galaxy->HotGas = 1.0;
    rate_group_run_snapshot(&group);
    TEST_ASSERT(rows[MOVING].galaxy->Rheat == radii[MOVING], "the radius should stay");
    TEST_ASSERT(close_to(rows[MOVING].galaxy->CooledGas / dT,
                         UNHEATED_RATE * (1.0 - radii[MOVING] / RCOOL), tolerance),
                "it should go on holding the cooling back");
  }

  rate_group_destroy(&group);
  check_memory_leaks();
  return TEST_PASS;
}

int test_placement(void) {
  enum { MAX_ENTRIES = 6 };
  static const char *const event = "sage16rate_disk_instability";
  static const char *const other_law = "sage16rate_stripping";
  static const char *const pre = "pre_timestep", *const post = "post_timestep";
  const enum ProcessingMode galaxy = PROCESSING_MODE_BY_GALAXY, rates = PROCESSING_MODE_RATES;
  const struct {
    const char *name;
    struct {
      const char *phase, *module;
      enum ProcessingMode mode;
    } entries[MAX_ENTRIES];
    const char *message; /* NULL where start-up succeeds */
  } rows[] = {
      {"directly before and after the rate phase",
       {{"a", REMEMBER, galaxy}, {"b", COOLING, rates}, {"c", REMEMBER, galaxy}},
       NULL},
      {"with other laws, and events around the three phases",
       {{"x", event, galaxy},
        {"a", REMEMBER, galaxy},
        {"b", other_law, rates},
        {"b", COOLING, rates},
        {"c", REMEMBER, galaxy},
        {"y", event, galaxy}},
       NULL},
      {"the law without the module",
       {{"b", COOLING, rates}},
       "sage16rate_cooling requires sage16rate_remember_heating"},
      {"the module without the law",
       {{"a", REMEMBER, galaxy}, {"b", other_law, rates}, {"c", REMEMBER, galaxy}},
       "sage16rate_remember_heating requires sage16rate_cooling in the rate phase"},
      {"no entry after the rate phase",
       {{"a", REMEMBER, galaxy}, {"b", COOLING, rates}},
       "directly after it: the run file has 1"},
      {"no entry before the rate phase",
       {{"b", COOLING, rates}, {"c", REMEMBER, galaxy}},
       "directly after it: the run file has 1"},
      {"a third entry in a later phase",
       {{"a", REMEMBER, galaxy},
        {"b", COOLING, rates},
        {"c", REMEMBER, galaxy},
        {"d", REMEMBER, galaxy}},
       "directly after it: the run file has 3"},
      {"a third entry in pre_timestep",
       {{pre, REMEMBER, galaxy},
        {"a", REMEMBER, galaxy},
        {"b", COOLING, rates},
        {"c", REMEMBER, galaxy}},
       "directly after it: the run file has 3"},
      {"a third entry in post_timestep",
       {{"a", REMEMBER, galaxy},
        {"b", COOLING, rates},
        {"c", REMEMBER, galaxy},
        {post, REMEMBER, galaxy}},
       "directly after it: the run file has 3"},
      {"both before the rate phase, in one phase",
       {{"a", REMEMBER, galaxy}, {"a", REMEMBER, galaxy}, {"b", COOLING, rates}},
       "shares the substep phase 'a', directly before the rate phase 'b'"},
      {"both before the rate phase",
       {{"x", REMEMBER, galaxy}, {"a", REMEMBER, galaxy}, {"b", COOLING, rates}},
       "missing from the substep phase directly after the rate phase 'b'"},
      {"both after the rate phase",
       {{"b", COOLING, rates}, {"c", REMEMBER, galaxy}, {"d", REMEMBER, galaxy}},
       "missing from the substep phase directly before the rate phase 'b'"},
      {"the first in pre_timestep",
       {{pre, REMEMBER, galaxy}, {"b", COOLING, rates}, {"c", REMEMBER, galaxy}},
       "missing from the substep phase directly before the rate phase 'b'"},
      {"the second in post_timestep",
       {{"a", REMEMBER, galaxy}, {"b", COOLING, rates}, {post, REMEMBER, galaxy}},
       "missing from the substep phase directly after the rate phase 'b'"},
      {"an event between the first and the rate phase",
       {{"a", REMEMBER, galaxy},
        {"x", event, galaxy},
        {"b", COOLING, rates},
        {"c", REMEMBER, galaxy}},
       "missing from the substep phase directly before the rate phase 'b'"},
      {"an event between the rate phase and the second",
       {{"a", REMEMBER, galaxy},
        {"b", COOLING, rates},
        {"x", event, galaxy},
        {"c", REMEMBER, galaxy}},
       "missing from the substep phase directly after the rate phase 'b'"},
      {"the first shares its phase",
       {{"a", REMEMBER, galaxy},
        {"a", event, galaxy},
        {"b", COOLING, rates},
        {"c", REMEMBER, galaxy}},
       "shares the substep phase 'a', directly before the rate phase 'b'"},
      {"the second shares its phase",
       {{"a", REMEMBER, galaxy},
        {"b", COOLING, rates},
        {"c", REMEMBER, galaxy},
        {"c", event, galaxy}},
       "shares the substep phase 'c', directly after the rate phase 'b'"},
  };

  for (size_t i = 0; i < sizeof(rows) / sizeof(rows[0]); i++) {
    rate_pipeline_reset();
    set_test_model_parameters();
    for (int k = 0; k < MAX_ENTRIES && rows[i].entries[k].phase != NULL; k++) {
      const char *phase = rows[i].entries[k].phase, *module = rows[i].entries[k].module;
      if (strcmp(phase, pre) == 0) {
        test_pre_timestep_add(module, rows[i].entries[k].mode);
      } else if (strcmp(phase, post) == 0) {
        post_timestep_add(module);
      } else {
        test_phase_add(phase, module, rows[i].entries[k].mode);
      }
    }
    FILE *capture = tmpfile();
    TEST_ASSERT(capture != NULL, "a temporary file should open");
    FILE *old_out = set_log_output(capture);
    const int rc = module_system_init();
    set_log_output(old_out);
    const char *log = read_captured_log(capture);
    fclose(capture);

    if (rows[i].message == NULL) {
      TEST_ASSERT(rc == 0, rows[i].name);
      module_system_cleanup();
    } else {
      if (rc == 0 || strstr(log, rows[i].message) == NULL) {
        fprintf(stderr, "  row '%s': rc %d, log: %s\n", rows[i].name, rc, log);
      }
      TEST_ASSERT(rc != 0 && strstr(log, rows[i].message) != NULL, rows[i].name);
      TEST_ASSERT(strstr(log, REMEMBER) != NULL, "the message should name the module");
      test_free_pre_timestep();
      test_free_substep_phases();
      free_post_timestep();
    }
    check_memory_leaks();
  }
  return TEST_PASS;
}

int main(void) {
  initialize_error_handling(LOG_LEVEL_WARNING, NULL);
  printf("============================================================\n");
  printf("UNIT TEST: Heating Radius of the Radio Mode\n");
  printf("============================================================\n");

  TEST_RUN(test_radius_rises_and_never_falls);
  TEST_RUN(test_repeated_calls);
  TEST_RUN(test_radius_is_the_laws_own);
  TEST_RUN(test_only_the_radius_changes);
  TEST_RUN(test_past_heating_holds_the_next_segment);
  TEST_RUN(test_both_ends_of_a_segment_count);
  TEST_RUN(test_radius_stays_with_its_galaxy);
  TEST_RUN(test_placement);

  TEST_SUMMARY();

  return TEST_RESULT();
}
