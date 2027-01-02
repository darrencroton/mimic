// clang-format off: the equations below keep their lines
/**
 * @file    test_unit_sage26rate_disk_history.c
 * @brief   Unit tests for the star formation histories of the disc: the note before the rate phase
 *          and the sample after it
 *
 * A feedback-free burst is linear in the cold gas, so its history has a closed form. Both galaxies
 * have Vvir = 100 km/s and DiskScaleRadius = 1/128 Mpc/h: stars form at SFR / Cold = 0.2 * 100 *
 * 128 / 3 = 853.333. With RecycleFraction 0.43, a loading of 1.74 and a Yield of 0.025, all of it
 * kept in the disc,
 *
 *     a = 0.57 * 853.333 = 486.4
 *     k = a + 1.74 * 853.333 = 1971.2
 *     y = 0.025 * 853.333 = 21.3333
 *     Cold(t)  = Cold(0) * exp(-k t)
 *     1 - Z(t) = (1 - Z(0)) * exp(-y t)
 *
 * and over a segment dt that starts with cold gas C and metallicity Z
 *
 *     stars locked S  = a C (1 - exp(-k dt)) / k
 *     metals locked M = S - a C (1 - Z) (1 - exp(-(k + y) dt)) / (k + y)
 *
 * Test cases:
 *   - test_three_segments: three segments, each with stars, for a central and a satellite of twice
 *     its interval, both with stars and metals from before: every bin of the per-substep histories
 *     and the column of the per-snapshot ones against those values, each sample counted once
 *   - test_no_interval: a galaxy at the first snapshot of the list is given no sample
 *   - test_placement: start-up refuses every other arrangement of the three phases, a further note
 *     or sample before or after the substeps, and a RecycleFraction of 1
 */
// clang-format on

#include "../../../../tests/framework/test_framework.h"
#include "core/module_interface.h"
#include "core/module_registry.h"
#include "include/globals.h"
#include "include/types.h"
#include "shared/sage_sfr_history.h"
#include "util/error.h"
#include "util/memory.h"

#include <math.h>
#include <stdio.h>
#include <string.h>

#include "modules/_tests/conservation_fixture.h"
#include "modules/_tests/sage_test_fixtures.h"
#include "modules/_tests/rate_group_fixture.h"

#define NOTE "sage26rate_note_segment_start"
#define SAMPLE "sage26rate_sample_disk_history"
#define PRE "pre_timestep"
#define POST "post_timestep"

#define SEGMENTS 3

/* This test is of the bookkeeping, so test_three_segments() integrates with these in place of the
 * default tolerances, 1e-4 and 1e-7. The scheme's error is then below the rounding of the
 * histories, which are floats: at most 6e-8 for each of the three additions to an element. */
#define TIGHT_RELATIVE_TOLERANCE 1e-10
#define TIGHT_ABSOLUTE_TOLERANCE 1e-13
#define TOLERANCE 1e-6

static int near(const double value, const double expected) {
  return fabs(value - expected) <= TOLERANCE * fabs(expected);
}

static void configure(const char *recycled) {
  static const char *const parameters[][2] = {{"SfrEfficiency", "0.05"},
                                              {"EnhancedSFEfficiency", "0.2"},
                                              {"FFBMaxMassLoading", "4.0"},
                                              {"StarFormingDiskFactor", "3.0"},
                                              {"EnergySN", "1.0e51"},
                                              {"EtaSN", "5.0e-3"},
                                              {"FeedbackReheatingEpsilon", "2.9"},
                                              {"FeedbackEjectionEfficiency", "0.3"},
                                              {"Yield", "0.025"},
                                              {"FracZleaveDisk", "0.0"}};
  rate_pipeline_reset();
  set_test_units(0.73);
  for (size_t i = 0; i < sizeof(parameters) / sizeof(parameters[0]); i++) {
    sage26rate_test_append_model_parameter(parameters[i][0], parameters[i][1]);
  }
  sage26rate_test_append_model_parameter("RecycleFraction", recycled);
}

int test_three_segments(void) {
  enum { ROWS = 2 };
  /* Three substeps fall in bins 0, 3 and 6 of the ten */
  static const int bins[SEGMENTS] = {0, 3, 6};
  static const struct {
    const char *name;
    double dT, cold, metals;
    double rate[SEGMENTS], cold_after[SEGMENTS], metals_after[SEGMENTS];
    double stars, locked_metals;
  } rows[ROWS] = {{"the central",
                   0.0015,
                   2.0,
                   0.02,
                   {1085.341592024, 405.0660125537, 151.1768052859},
                   {0.7464304612122, 0.2785792167128, 0.1039700066075},
                   {0.01530472039308, 0.008607070809541, 0.004281327226701},
                   0.4678515568111,
                   0.008846223726363},
                  {"the satellite",
                   0.003,
                   1.0,
                   0.0,
                   {372.6019011444, 51.89957288325, 7.229071180771},
                   {0.1392896083564, 0.01940159499607, 0.002702440568492},
                   {0.002940039718390, 0.0008103901283079, 0.0001675378043118},
                   0.2460864107688,
                   0.002593860265851}};

  configure("0.43");
  MimicConfig.RateIntegration.relative_tolerance = TIGHT_RELATIVE_TOLERANCE;
  MimicConfig.RateIntegration.absolute_tolerance = TIGHT_ABSOLUTE_TOLERANCE;
  test_phase_add("segment_start", NOTE, PROCESSING_MODE_BY_GALAXY);
  test_phase_add("flows", "sage26rate_star_formation", PROCESSING_MODE_RATES);
  test_phase_add("flows", "sage26rate_metal_yield", PROCESSING_MODE_RATES);
  test_phase_add("disk_history", SAMPLE, PROCESSING_MODE_BY_GALAXY);
  TEST_ASSERT(module_system_init() == 0, "start-up should succeed");
  struct RateGroup group;
  rate_group_create(&group, ROWS, SEGMENTS);
  const int column = group.ctx.snapshot_number;
  for (int i = 0; i < ROWS; i++) {
    struct Halo *halo = &group.ws.halos[i];
    halo->dT = rows[i].dT;
    halo->Vvir = 100.0;
    halo->Rvir = 0.1;
    halo->galaxy->FFBRegime = 1;
    halo->galaxy->Regime = 1;
    halo->galaxy->DiskScaleRadius = 0.0078125f;
    halo->galaxy->ColdGas = rows[i].cold;
    halo->galaxy->MetalsColdGas = rows[i].metals;
    /* Stars of earlier snapshots belong to no sample of this one */
    halo->galaxy->StellarMass = 7.0;
    halo->galaxy->MetalsStellarMass = 0.5;
    halo->galaxy->SFHMassDisk[column - 1] = 7.0f;
    halo->galaxy->MHMetalsDisk[column - 1] = 0.5f;
  }
  rate_group_run_snapshot(&group);

  for (int i = 0; i < ROWS; i++) {
    const char *name = rows[i].name;
    struct GalaxyData *g = group.ws.halos[i].galaxy;
    for (int b = 0, segment = 0; b < MIMIC_SAGE_SFR_STEPS; b++) {
      const double rate = *mimic_sage_sfr_history(g, MIMIC_SFR_HISTORY_DISK, b);
      const double gas = *mimic_sage_sfr_history(g, MIMIC_SFR_HISTORY_DISK_COLD_GAS, b);
      const double metals = *mimic_sage_sfr_history(g, MIMIC_SFR_HISTORY_DISK_COLD_GAS_METALS, b);
      if (segment < SEGMENTS && b == bins[segment]) {
        printf("  %s, segment %d: off by %.1e in the rate, %.1e in the gas, %.1e in its metals\n",
               name, segment, rate / rows[i].rate[segment] - 1.0,
               gas / rows[i].cold_after[segment] - 1.0,
               metals / rows[i].metals_after[segment] - 1.0);
        CASE_ASSERT(near(rate, rows[i].rate[segment]), name, "the rate counts all stars formed");
        CASE_ASSERT(near(gas, rows[i].cold_after[segment]), name, "the cold gas left");
        CASE_ASSERT(near(metals, rows[i].metals_after[segment]), name, "the metals left in it");
        segment++;
      } else {
        CASE_ASSERT(rate == 0.0 && gas == 0.0 && metals == 0.0, name, "no other bin is written");
      }
    }
    CASE_ASSERT(near(g->SFHMassDisk[column], rows[i].stars), name, "the mass locked in stars");
    CASE_ASSERT(near(g->MHMetalsDisk[column], rows[i].locked_metals), name,
                "the metals locked in them");
    for (int s = 0; s < MIMIC_SNAPSHOT_ARRAY_LENGTH; s++) {
      if (s != column) {
        CASE_ASSERT(g->SFHMassDisk[s] == (s == column - 1 ? 7.0f : 0.0f) &&
                        g->MHMetalsDisk[s] == (s == column - 1 ? 0.5f : 0.0f),
                    name, "no other snapshot is written");
      }
    }
    /* Each segment counted once: the histories hold exactly what the stars gained */
    CASE_ASSERT(fabs(g->StellarMass - 7.0 - g->SFHMassDisk[column]) <= 1e-6, name,
                "the histories hold the stars the galaxy gained");
    CASE_ASSERT(fabs(g->MetalsStellarMass - 0.5 - g->MHMetalsDisk[column]) <= 1e-7, name,
                "and the metals they gained");
  }
  rate_group_destroy(&group);
  check_memory_leaks();
  return TEST_PASS;
}

int test_no_interval(void) {
  configure("0.43");
  test_phase_add("segment_start", NOTE, PROCESSING_MODE_BY_GALAXY);
  test_phase_add("flows", "sage26rate_star_formation", PROCESSING_MODE_RATES);
  test_phase_add("disk_history", SAMPLE, PROCESSING_MODE_BY_GALAXY);
  TEST_ASSERT(module_system_init() == 0, "start-up should succeed");
  struct RateGroup group;
  rate_group_create(&group, 1, SEGMENTS);
  struct Halo *halo = &group.ws.halos[0];
  struct GalaxyData *g = halo->galaxy;
  halo->SnapNum = -1;
  halo->dT = -1.0;
  halo->Vvir = 100.0;
  halo->Rvir = 0.1;
  g->DiskScaleRadius = 0.0078125f;
  g->ColdGas = 2.0;
  group.ctx.snapshot_number = 0;
  rate_group_run_snapshot(&group);
  TEST_ASSERT(g->StellarMass == 0.0 && g->ColdGas == 2.0, "no stars form");
  for (int b = 0; b < MIMIC_SAGE_SFR_STEPS; b++) {
    TEST_ASSERT(*mimic_sage_sfr_history(g, MIMIC_SFR_HISTORY_DISK, b) == 0.0f &&
                    *mimic_sage_sfr_history(g, MIMIC_SFR_HISTORY_DISK_COLD_GAS, b) == 0.0f,
                "no sample is taken");
  }
  TEST_ASSERT(g->SFHMassDisk[0] == 0.0f, "no stars are recorded");
  rate_group_destroy(&group);
  check_memory_leaks();
  return TEST_PASS;
}

int test_placement(void) {
  enum { MAX_ENTRIES = 5 };
  struct Entry {
    const char *phase, *module;
    enum ProcessingMode mode;
  };
  static const char *const law = "sage26rate_star_formation";
  static const char *const event = "sage26rate_ram_pressure_stripping";
  const enum ProcessingMode galaxy = PROCESSING_MODE_BY_GALAXY, rates = PROCESSING_MODE_RATES;
  const struct {
    const char *name, *recycled;
    struct Entry entries[MAX_ENTRIES];
    const char *message; /* NULL where start-up succeeds */
  } rows[] = {
      {"note, laws, sample",
       "0.43",
       {{"a", NOTE, galaxy}, {"b", law, rates}, {"c", SAMPLE, galaxy}},
       NULL},
      {"phases before and after them",
       "0.43",
       {{"x", event, galaxy}, {"a", NOTE, galaxy}, {"b", law, rates}, {"c", SAMPLE, galaxy}},
       NULL},
      {"no star formation law",
       "0.43",
       {{"a", NOTE, galaxy}, {"c", SAMPLE, galaxy}},
       "nowhere else"},
      {"no note", "0.43", {{"b", law, rates}, {"c", SAMPLE, galaxy}}, "nowhere else"},
      {"no sample", "0.43", {{"a", NOTE, galaxy}, {"b", law, rates}}, SAMPLE},
      {"the sample first",
       "0.43",
       {{"c", SAMPLE, galaxy}, {"b", law, rates}, {"a", NOTE, galaxy}},
       "nowhere else"},
      {"both after the laws",
       "0.43",
       {{"b", law, rates}, {"a", NOTE, galaxy}, {"c", SAMPLE, galaxy}},
       "nowhere else"},
      {"an event between the laws and the sample",
       "0.43",
       {{"a", NOTE, galaxy}, {"b", law, rates}, {"x", event, galaxy}, {"c", SAMPLE, galaxy}},
       "nowhere else"},
      {"an event beside the sample",
       "0.43",
       {{"a", NOTE, galaxy}, {"b", law, rates}, {"c", SAMPLE, galaxy}, {"c", event, galaxy}},
       "nowhere else"},
      {"an event beside the note",
       "0.43",
       {{"a", event, galaxy}, {"a", NOTE, galaxy}, {"b", law, rates}, {"c", SAMPLE, galaxy}},
       "nowhere else"},
      {"a second sample",
       "0.43",
       {{"a", NOTE, galaxy}, {"b", law, rates}, {"c", SAMPLE, galaxy}, {"d", SAMPLE, galaxy}},
       "nowhere else"},
      {"a sample before the substeps too",
       "0.43",
       {{PRE, SAMPLE, galaxy}, {"a", NOTE, galaxy}, {"b", law, rates}, {"c", SAMPLE, galaxy}},
       "nowhere else"},
      {"a sample after the substeps too",
       "0.43",
       {{"a", NOTE, galaxy}, {"b", law, rates}, {"c", SAMPLE, galaxy}, {POST, SAMPLE, galaxy}},
       "nowhere else"},
      {"a note before the substeps too",
       "0.43",
       {{PRE, NOTE, galaxy}, {"a", NOTE, galaxy}, {"b", law, rates}, {"c", SAMPLE, galaxy}},
       "nowhere else"},
      {"a note after the substeps too",
       "0.43",
       {{"a", NOTE, galaxy}, {"b", law, rates}, {"c", SAMPLE, galaxy}, {POST, NOTE, galaxy}},
       "nowhere else"},
      {"a RecycleFraction of 1",
       "1",
       {{"a", NOTE, galaxy}, {"b", law, rates}, {"c", SAMPLE, galaxy}},
       "RecycleFraction"},
  };
  for (size_t i = 0; i < sizeof(rows) / sizeof(rows[0]); i++) {
    configure(rows[i].recycled);
    /* The event of these rows asks for the disc's radius, so only the arrangement is at fault */
    test_pre_timestep_add("sage26rate_set_disk_scale_radius", PROCESSING_MODE_FULL_HALO);
    for (int e = 0; e < MAX_ENTRIES && rows[i].entries[e].phase != NULL; e++) {
      const struct Entry *entry = &rows[i].entries[e];
      if (strcmp(entry->phase, PRE) == 0) {
        test_pre_timestep_add(entry->module, entry->mode);
      } else if (strcmp(entry->phase, POST) == 0) {
        test_post_timestep_add(entry->module, entry->mode);
      } else {
        test_phase_add(entry->phase, entry->module, entry->mode);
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
      CASE_ASSERT(rc == 0, rows[i].name, "start-up should succeed");
      module_system_cleanup();
    } else {
      CASE_ASSERT(rc != 0 && strstr(log, rows[i].message) != NULL, rows[i].name,
                  "start-up should refuse it and say why");
      test_free_substep_phases();
      test_free_pre_timestep();
      test_free_post_timestep();
    }
    check_memory_leaks();
  }
  return TEST_PASS;
}

int main(void) {
  initialize_error_handling(LOG_LEVEL_WARNING, NULL);
  printf("============================================================\n");
  printf("UNIT TEST: Disc Star Formation Histories\n");
  printf("============================================================\n");

  TEST_RUN(test_three_segments);
  TEST_RUN(test_no_interval);
  TEST_RUN(test_placement);

  TEST_SUMMARY();

  return TEST_RESULT();
}
