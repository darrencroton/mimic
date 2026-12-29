/**
 * @file    test_unit_sage16rate_resolve_mergers.c
 * @brief   End-state and conservation tests of sage16rate_resolve_mergers_and_disruption's merger
 *          and disruption pass
 *
 * One scenario builder places a FoF central (row 0, Type 0) and one Type 1 satellite (row 1)
 * from named reservoir fixtures, runs process() for one substep and checks the end state exactly.
 * The substep is dT 0.5 in one substep from Age[current] 13.75, so every clock drops by 0.5 and
 * every merger time is 13.75 + 0.5 - 0.5 * 0.5 = 14.0, all exact in float. The module's action
 * hook records what the pass did to the satellite and the merger's mass ratio. Expected values
 * are hand-computed literals. The conservation tests build larger groups whose CentralHalo links
 * are those the core sets: every row of a subhalo names that subhalo's Type 0 or Type 1 row, so a
 * Type 1 names itself.
 *
 * Test cases:
 *   - test_pass_end_state: the eligibility gate (failing, at the threshold, zero baryons), the
 *     MergTime >= 999 abort, a NaN clock left in place, disruption for a positive clock and merger
 *     for one reaching 0, the ratio of 1 for two empty galaxies, the strict 0.1 floor of the
 *     minor-merger time, and the major/minor split just below, at and just above
 *     ThresholdMajorMerger (equality is minor)
 *   - test_events_conserve_the_group: a minor merger, a major merger and a disruption of a
 *     satellite with a black hole keep the group's baryons and metals, and leave a valid state; the
 *     receiving galaxy and the bystander keep their own heating radius
 *   - test_orphan_of_a_consumed_satellite: an orphan whose own satellite is consumed, in the same
 *     pass or in an earlier substep, reaches the central, by a merger and by a disruption
 *   - test_orphan_of_a_live_satellite: an orphan whose own satellite stays goes to that satellite,
 *     by a merger and by a disruption, and the central is untouched
 */

#include "../../../../tests/framework/test_framework.h"
#include "../../../../tests/framework/test_phase_config.h"
#include "core/module_interface.h"
#include "include/globals.h"
#include "include/types.h"
#include "util/error.h"
#include "util/memory.h"

#include <math.h>
#include <stdio.h>
#include <string.h>

/* Shared SAGE16RATE test fixture boilerplate (test counters) */
#include "modules/_tests/sage_test_fixtures.h"

extern int sage16rate_resolve_mergers_and_disruption_init(void);
extern int sage16rate_resolve_mergers_and_disruption_process(struct ModuleContext *ctx,
                                                             struct Halo *halos, int ngal);
extern int sage16rate_resolve_mergers_and_disruption_cleanup(void);
extern void sage16rate_resolve_mergers_and_disruption_set_action_hook(
    void (*hook)(const char *action, int source_index, int target_index, double mass_ratio));

#define CLOCK "sage16rate_initialise_merger_clock"

#define SUBSTEP_DT 0.5
#define AGE_CURRENT 13.75
#define EVENT_TIME 14.0f
#define NEVER -1.0f

/** One galaxy's reservoirs; a field a fixture does not name is zero */
struct Body {
  double stellar, hot, bulge, ics;
};

/* A central of m stars, b of them in its bulge */
#define CENTRAL(m, b) {.stellar = (m), .hot = 1.0, .bulge = (b), .ics = 0.5}
/* A central with no stars or cold gas */
#define EMPTY_CENTRAL {.hot = 1.0, .ics = 0.5}
/* A satellite of m stars */
#define SAT(m) {.stellar = (m), .hot = 0.5, .ics = 0.25}
/* A satellite with no stars or cold gas */
#define EMPTY_SAT {.hot = 0.5, .ics = 0.25}

/* What the pass did to the satellite: 'm' merged, 'd' disrupted, 0 nothing; the merger's ratio */
static struct {
  char action;
  double ratio;
} recorded;

static void record_action(const char *action, int source_index, int target_index,
                          double mass_ratio) {
  (void)source_index;
  (void)target_index;
  recorded.action = action[0];
  recorded.ratio = mass_ratio;
}

static void add_parameter(const char *name, const char *value) {
  const int i = MimicConfig.NumModelParams++;
  snprintf(MimicConfig.ModelParams[i].param_name, MAX_STRING_LEN, "%s", name);
  snprintf(MimicConfig.ModelParams[i].value, MAX_STRING_LEN, "%s", value);
}

/** Reset the configuration to the resolver's parameters (ThresholdSatDisruption 1) */
static void set_parameters(double threshold_major) {
  char value[32];
  memset(&MimicConfig, 0, sizeof(MimicConfig));
  snprintf(value, sizeof(value), "%.17g", threshold_major);
  add_parameter("ThresholdMajorMerger", value);
  add_parameter("ThresholdSatDisruption", "1.0");
}

static void place(struct Halo *halo, struct GalaxyData *gal, int type, double mvir, float merg_time,
                  const struct Body *body) {
  memset(halo, 0, sizeof(*halo));
  memset(gal, 0, sizeof(*gal));
  halo->Type = type;
  halo->CentralHalo = 0;
  halo->Mvir = mvir;
  halo->SnapNum = 63;
  halo->dT = SUBSTEP_DT;
  halo->galaxy = gal;
  gal->MergTime = merg_time;
  gal->StellarMass = body->stellar;
  gal->HotGas = body->hot;
  gal->BulgeMass = body->bulge;
  gal->ICS = body->ics;
  gal->TimeOfLastMajorMerger = NEVER;
  gal->TimeOfLastMinorMerger = NEVER;
}

/** Equal values, or both NaN */
static int same(double actual, double expected) {
  return (isnan(actual) && isnan(expected)) || actual == expected;
}

/**
 * @test    test_pass_end_state
 * @brief   What the pass leaves on the satellite and its target
 *
 * The gate passes zero baryons, or Mvir / (StellarMass + ColdGas) at most ThresholdSatDisruption
 * (1 here); the clock is decremented before it. A clock still positive disrupts the satellite
 * (the target's hot gas takes its cold and hot gas, 1 + 0.5; its ICS the satellite's ICS and
 * stars, 0.5 + 0.25 + 1); one at or below 0 merges it (stars and bulge + 1, hot gas 1.5, ICS
 * 0.75). TimeOfLastMinorMerger is set for a ratio strictly above 0.1, and a ratio strictly above
 * ThresholdMajorMerger also makes the whole stellar mass a bulge and sets TimeOfLastMajorMerger.
 * The ratio rows sit at one double either side of 1 / 4, where the sums round to the same target
 * state. Two empty galaxies merge with ratio 1. A clock not below 999 aborts the pass.
 */
int test_pass_end_state(void) {
  const struct {
    const char *name;
    double threshold_major, sat_mvir;
    float merg_time;
    struct Body central, satellite;
    int rc, sat_type;
    float merg_time_after;
    char action;
    double ratio;
    double stellar, bulge, hot, ics;
    float major, minor;
  } rows[] = {
      {"halo above ThresholdSatDisruption times its baryons: stays", 0.3, 1.5, 0.25f,
       CENTRAL(4.0, 1.0), SAT(1.0), 0, 1, -0.25f, 0, NAN, 4.0, 1.0, 1.0, 0.5, NEVER, NEVER},
      {"halo at the threshold, clock expired: merges", 0.3, 1.0, 0.25f, CENTRAL(4.0, 1.0), SAT(1.0),
       0, 3, -0.25f, 'm', 0.25, 5.0, 2.0, 1.5, 0.75, NEVER, EVENT_TIME},
      {"clock reaching exactly 0: merges", 0.3, 0.0, 0.5f, CENTRAL(4.0, 1.0), SAT(1.0), 0, 3, 0.0f,
       'm', 0.25, 5.0, 2.0, 1.5, 0.75, NEVER, EVENT_TIME},
      {"clock still positive: disrupted", 0.3, 0.0, 1.0f, CENTRAL(4.0, 1.0), SAT(1.0), 0, 3, 0.5f,
       'd', 0.0, 4.0, 1.0, 1.5, 1.75, NEVER, NEVER},
      {"MergTime 999: the pass aborts", 0.3, 0.0, 999.0f, CENTRAL(4.0, 1.0), SAT(1.0), -1, 1,
       999.0f, 0, NAN, 4.0, 1.0, 1.0, 0.5, NEVER, NEVER},
      {"NaN MergTime: left in place, no abort", 0.3, 0.0, NAN, CENTRAL(4.0, 1.0), SAT(1.0), 0, 1,
       NAN, 0, NAN, 4.0, 1.0, 1.0, 0.5, NEVER, NEVER},
      {"no baryons: merges at ratio 0 with no merger time", 0.3, 50.0, 0.25f, CENTRAL(4.0, 1.0),
       EMPTY_SAT, 0, 3, -0.25f, 'm', 0.0, 4.0, 1.0, 1.5, 0.75, NEVER, NEVER},
      {"both baryon sums zero: ratio 1, a major merger", 0.3, 0.0, 0.25f, EMPTY_CENTRAL, EMPTY_SAT,
       0, 3, -0.25f, 'm', 1.0, 0.0, 0.0, 1.5, 0.75, EVENT_TIME, EVENT_TIME},
      {"ratio exactly 0.1: no minor-merger time", 0.3, 0.0, 0.25f, CENTRAL(5.0, 1.0), SAT(0.5), 0,
       3, -0.25f, 'm', 0.1, 5.5, 1.5, 1.5, 0.75, NEVER, NEVER},
      {"ratio just below the threshold: minor", 0.25, 0.0, 0.25f, CENTRAL(4.0, 1.0),
       SAT(0x1.fffffffffffffp-1), 0, 3, -0.25f, 'm', 0x1.fffffffffffffp-3, 5.0, 2.0, 1.5, 0.75,
       NEVER, EVENT_TIME},
      {"ratio equal to the threshold: minor", 0.25, 0.0, 0.25f, CENTRAL(4.0, 1.0), SAT(1.0), 0, 3,
       -0.25f, 'm', 0.25, 5.0, 2.0, 1.5, 0.75, NEVER, EVENT_TIME},
      {"ratio just above the threshold: major", 0.25, 0.0, 0.25f, CENTRAL(4.0, 1.0),
       SAT(0x1.0000000000001p+0), 0, 3, -0.25f, 'm', 0x1.0000000000001p-2, 5.0, 5.0, 1.5, 0.75,
       EVENT_TIME, EVENT_TIME},
  };
  int ok = 1;
  init_memory_system(0);
  for (size_t r = 0; r < sizeof(rows) / sizeof(rows[0]); r++) {
    set_parameters(rows[r].threshold_major);
    test_pre_timestep_add(CLOCK, PROCESSING_MODE_FULL_HALO);
    TEST_ASSERT(sage16rate_resolve_mergers_and_disruption_init() == 0,
                "init must accept the fixture");
    sage16rate_resolve_mergers_and_disruption_set_action_hook(record_action);

    struct ModuleContext ctx;
    struct Halo halos[2];
    struct GalaxyData gal[2];
    memset(&ctx, 0, sizeof(ctx));
    ctx.time = AGE_CURRENT;
    ctx.num_substeps = 1;
    ctx.params = &MimicConfig;
    ctx.central_galaxy = &halos[0];
    place(&halos[0], &gal[0], 0, 100.0, 0.0f, &rows[r].central);
    place(&halos[1], &gal[1], 1, rows[r].sat_mvir, rows[r].merg_time, &rows[r].satellite);
    recorded.action = 0;
    recorded.ratio = NAN;
    const int rc = sage16rate_resolve_mergers_and_disruption_process(&ctx, halos, 2);
    sage16rate_resolve_mergers_and_disruption_cleanup();
    test_free_pre_timestep();

    const struct GalaxyData *t = &gal[0];
    const int row_ok =
        rc == rows[r].rc && halos[1].Type == rows[r].sat_type &&
        same(gal[1].MergTime, rows[r].merg_time_after) && recorded.action == rows[r].action &&
        (rows[r].action == 0 || recorded.ratio == rows[r].ratio) &&
        t->StellarMass == rows[r].stellar && t->BulgeMass == rows[r].bulge &&
        t->HotGas == rows[r].hot && t->ICS == rows[r].ics &&
        t->TimeOfLastMajorMerger == rows[r].major && t->TimeOfLastMinorMerger == rows[r].minor;
    if (!row_ok) {
      fprintf(
          stderr,
          "  row '%s': rc %d, satellite Type %d, MergTime %.9g, action '%c' ratio %a; "
          "target StellarMass %.9g BulgeMass %.9g HotGas %.9g ICS %.9g, major %.9g minor %.9g\n",
          rows[r].name, rc, halos[1].Type, (double)gal[1].MergTime,
          recorded.action ? recorded.action : '-', recorded.ratio, (double)t->StellarMass,
          (double)t->BulgeMass, (double)t->HotGas, (double)t->ICS, (double)t->TimeOfLastMajorMerger,
          (double)t->TimeOfLastMinorMerger);
      ok = 0;
    }
  }
  check_memory_leaks();
  TEST_ASSERT(ok, "each satellite and target must end in the tabulated state");
  return TEST_PASS;
}

/** Every reservoir, tracer and bulge part of one galaxy, in the order set_state() takes them */
struct State {
  double hot, cold, ejected, stellar, black_hole, ics;
  double metals_hot, metals_cold, metals_ejected, metals_stellar, metals_ics;
  double bulge, metals_bulge;
};

static const struct State GROUP_CENTRAL = {11.3,  2.7,   3.1,  7.9,    0.013, 0.61, 0.17,
                                           0.031, 0.023, 0.19, 0.0071, 2.3,   0.047};
static const struct State GROUP_SATELLITE = {0.37,   0.41,   0.19,  1.3,    0.0037, 0.083, 0.0043,
                                             0.0067, 0.0011, 0.029, 0.0013, 0.23,   0.0059};
static const struct State GROUP_BYSTANDER = {0.71,   0.53,   0.29,  0.97,    0.0019, 0.017, 0.0083,
                                             0.0079, 0.0031, 0.013, 0.00029, 0.11,   0.0017};
static const struct State GROUP_ORPHAN = {0.067,    0.13,    0.059,  0.47,    0.0023,
                                          0.0031,   0.00073, 0.0019, 0.00037, 0.0089,
                                          0.000041, 0.19,    0.0037};

/** Place one row of a group; `host` is the index its CentralHalo names */
static void place_in_group(struct Halo *halo, struct GalaxyData *gal, int type, int host,
                           float merg_time, const struct State *s) {
  const struct Body empty = {0};
  /* Mvir 0 passes the eligibility gate; 1000 is far above ThresholdSatDisruption times any mass */
  place(halo, gal, type, merg_time > 900.0f ? 1000.0 : 0.0, type == 0 ? 0.0f : merg_time, &empty);
  if (merg_time > 900.0f) {
    gal->MergTime = 900.0f;
  }
  halo->CentralHalo = host;
  gal->HotGas = s->hot;
  gal->ColdGas = s->cold;
  gal->EjectedGas = s->ejected;
  gal->StellarMass = s->stellar;
  gal->BlackHoleMass = s->black_hole;
  gal->ICS = s->ics;
  gal->MetalsHotGas = s->metals_hot;
  gal->MetalsColdGas = s->metals_cold;
  gal->MetalsEjectedGas = s->metals_ejected;
  gal->MetalsStellarMass = s->metals_stellar;
  gal->MetalsICS = s->metals_ics;
  gal->BulgeMass = s->bulge;
  gal->MetalsBulgeMass = s->metals_bulge;
}

/* MergTime of a row that merges, is disrupted, or stays, in the one substep of 0.5 */
#define MERGES 0.25f
#define DISRUPTED 5.0f
#define STAYS 999.0f

/** Run the pass over a group with ThresholdMajorMerger `threshold_major`; 0 on success */
static int run_pass(struct Halo *halos, int ngal, double threshold_major) {
  struct ModuleContext ctx;
  memset(&ctx, 0, sizeof(ctx));
  set_parameters(threshold_major);
  test_pre_timestep_add(CLOCK, PROCESSING_MODE_FULL_HALO);
  ctx.time = AGE_CURRENT;
  ctx.num_substeps = 1;
  ctx.params = &MimicConfig;
  ctx.central_galaxy = &halos[0];
  int rc = sage16rate_resolve_mergers_and_disruption_init();
  if (rc == 0) {
    rc = sage16rate_resolve_mergers_and_disruption_process(&ctx, halos, ngal);
  }
  sage16rate_resolve_mergers_and_disruption_cleanup();
  test_free_pre_timestep();
  return rc;
}

/** Whether two sums agree to 1e-12 relative */
static int conserved(double after, double before) {
  return fabs(after - before) <= 1e-12 * fabs(before);
}

/**
 * @test    test_events_conserve_the_group
 * @brief   A merger and a disruption keep the six reservoirs and the five tracers of the live rows
 *
 * The group is a central, a satellite with a black hole of 0.0037 that is consumed, and a second
 * satellite that stays. The black hole goes to the central in every case: 0.013 + 0.0037. The
 * mass ratio, (1.3 + 0.41) / (7.9 + 2.7) = 0.161, is minor at a threshold of 0.3 and major at 0.1.
 * The consumed satellite's heating radius is the largest, and is lost with it.
 */
int test_events_conserve_the_group(void) {
  const struct {
    const char *name;
    float merg_time;
    double threshold_major;
  } rows[] = {
      {"minor merger", MERGES, 0.3}, {"major merger", MERGES, 0.1}, {"disruption", DISRUPTED, 0.3}};
  int ok = 1;
  init_memory_system(0);
  for (size_t r = 0; r < sizeof(rows) / sizeof(rows[0]); r++) {
    struct Halo halos[3];
    struct GalaxyData gal[3];
    place_in_group(&halos[0], &gal[0], 0, 0, 0.0f, &GROUP_CENTRAL);
    place_in_group(&halos[1], &gal[1], 1, 1, rows[r].merg_time, &GROUP_SATELLITE);
    place_in_group(&halos[2], &gal[2], 1, 2, STAYS, &GROUP_BYSTANDER);
    gal[0].Rheat = 0.013;
    gal[1].Rheat = 0.029;
    gal[2].Rheat = 0.007;
    const double baryons = live_baryons(halos, 3);
    const double metals = live_metals(halos, 3);

    const int rc = run_pass(halos, 3, rows[r].threshold_major);

    const int row_ok = rc == 0 && halos[1].Type == 3 && halos[2].Type == 1 &&
                       conserved(live_baryons(halos, 3), baryons) &&
                       conserved(live_metals(halos, 3), metals) &&
                       fabs(gal[0].BlackHoleMass - 0.0167) <= 1e-15 && nothing_negative(&gal[0]) &&
                       tracers_within_parents(&gal[0]) && bulge_within_stars(&gal[0]) &&
                       gal[0].Rheat == 0.013 && gal[2].Rheat == 0.007;
    if (!row_ok) {
      fprintf(stderr,
              "  row '%s': rc %d, Types %d %d, baryons %.17g -> %.17g, metals %.17g -> %.17g, "
              "BlackHoleMass %.17g, Rheat %.17g %.17g\n",
              rows[r].name, rc, halos[1].Type, halos[2].Type, baryons, live_baryons(halos, 3),
              metals, live_metals(halos, 3), gal[0].BlackHoleMass, gal[0].Rheat, gal[2].Rheat);
      ok = 0;
    }
  }
  check_memory_leaks();
  TEST_ASSERT(ok, "each event must keep the group's baryons and metals and a valid state");
  return TEST_PASS;
}

/**
 * @test    test_orphan_of_a_consumed_satellite
 * @brief   An orphan whose own satellite has been consumed goes to the FoF central
 *
 * The group is a central (row 0), a satellite (row 1) and an orphan of that satellite (row 2,
 * whose CentralHalo names row 1). In the first two rows of the table all are due in one pass, so
 * the satellite is consumed just before the orphan; in the last two the satellite was consumed in
 * an earlier substep and is already Type 3. Either way the central ends with the mass of every
 * live row, and the consumed satellite receives nothing.
 */
int test_orphan_of_a_consumed_satellite(void) {
  const struct {
    const char *name;
    int consumed_earlier;
    float orphan_merg_time;
  } rows[] = {{"satellite and orphan due in one pass, orphan merges", 0, MERGES},
              {"satellite and orphan due in one pass, orphan disrupted", 0, DISRUPTED},
              {"satellite consumed earlier, orphan merges", 1, MERGES},
              {"satellite consumed earlier, orphan disrupted", 1, DISRUPTED}};
  int ok = 1;
  init_memory_system(0);
  for (size_t r = 0; r < sizeof(rows) / sizeof(rows[0]); r++) {
    struct Halo halos[3];
    struct GalaxyData gal[3];
    place_in_group(&halos[0], &gal[0], 0, 0, 0.0f, &GROUP_CENTRAL);
    place_in_group(&halos[1], &gal[1], 1, 1, MERGES, &GROUP_SATELLITE);
    place_in_group(&halos[2], &gal[2], 2, 1, rows[r].orphan_merg_time, &GROUP_ORPHAN);
    if (rows[r].consumed_earlier) {
      halos[1].Type = 3;
    }
    const double baryons = live_baryons(halos, 3);
    const double metals = live_metals(halos, 3);

    const int rc = run_pass(halos, 3, 0.3);

    /* rows 1 and 2 are consumed, so the live rows are the central alone */
    const int row_ok =
        rc == 0 && halos[1].Type == 3 && halos[2].Type == 3 &&
        conserved(live_baryons(halos, 3), baryons) && conserved(live_metals(halos, 3), metals) &&
        gal[1].HotGas == GROUP_SATELLITE.hot && gal[1].StellarMass == GROUP_SATELLITE.stellar &&
        gal[1].BlackHoleMass == GROUP_SATELLITE.black_hole && gal[1].ICS == GROUP_SATELLITE.ics &&
        nothing_negative(&gal[0]) && tracers_within_parents(&gal[0]) && bulge_within_stars(&gal[0]);
    if (!row_ok) {
      fprintf(stderr,
              "  row '%s': rc %d, Types %d %d, baryons %.17g -> %.17g, metals %.17g -> %.17g, "
              "consumed satellite HotGas %.9g StellarMass %.9g ICS %.9g\n",
              rows[r].name, rc, halos[1].Type, halos[2].Type, baryons, live_baryons(halos, 3),
              metals, live_metals(halos, 3), gal[1].HotGas, gal[1].StellarMass, gal[1].ICS);
      ok = 0;
    }
  }
  check_memory_leaks();
  TEST_ASSERT(ok, "the orphan's mass must reach the central");
  return TEST_PASS;
}

/** Whether a galaxy holds the wanted state, each part to 1e-12 relative */
static int holds(const struct GalaxyData *g, const struct State *want) {
  return conserved(g->HotGas, want->hot) && conserved(g->ColdGas, want->cold) &&
         conserved(g->EjectedGas, want->ejected) && conserved(g->StellarMass, want->stellar) &&
         conserved(g->BlackHoleMass, want->black_hole) && conserved(g->ICS, want->ics) &&
         conserved(g->MetalsHotGas, want->metals_hot) &&
         conserved(g->MetalsColdGas, want->metals_cold) &&
         conserved(g->MetalsEjectedGas, want->metals_ejected) &&
         conserved(g->MetalsStellarMass, want->metals_stellar) &&
         conserved(g->MetalsICS, want->metals_ics) && conserved(g->BulgeMass, want->bulge) &&
         conserved(g->MetalsBulgeMass, want->metals_bulge);
}

/**
 * @test    test_orphan_of_a_live_satellite
 * @brief   An orphan whose own satellite stays goes to that satellite, not to the FoF central
 *
 * The group is that of test_orphan_of_a_consumed_satellite with a satellite that stays. The wanted
 * states are the satellite's reservoirs plus the orphan's, by hand. A merger adds each reservoir
 * to its own kind and the orphan's stars to the bulge as well (the mass ratio, 0.60 / 1.71 = 0.35,
 * is minor at the threshold of 0.5). A disruption adds the orphan's cold and hot gas to the hot
 * gas and its stars to the ICS. Both hand over the black hole, 0.0037 + 0.0023.
 */
int test_orphan_of_a_live_satellite(void) {
  static const struct {
    const char *name;
    float orphan_merg_time;
    struct State satellite;
  } rows[] = {{"orphan merges",
               MERGES,
               {0.437, 0.54, 0.249, 1.77, 0.006, 0.0861, 0.00503, 0.0086, 0.00147, 0.0379, 0.001341,
                0.70, 0.0148}},
              {"orphan disrupted",
               DISRUPTED,
               {0.567, 0.41, 0.249, 1.3, 0.006, 0.5561, 0.00693, 0.0067, 0.00147, 0.029, 0.010241,
                0.23, 0.0059}}};
  int ok = 1;
  init_memory_system(0);
  for (size_t r = 0; r < sizeof(rows) / sizeof(rows[0]); r++) {
    struct Halo halos[3];
    struct GalaxyData gal[3];
    place_in_group(&halos[0], &gal[0], 0, 0, 0.0f, &GROUP_CENTRAL);
    place_in_group(&halos[1], &gal[1], 1, 1, STAYS, &GROUP_SATELLITE);
    place_in_group(&halos[2], &gal[2], 2, 1, rows[r].orphan_merg_time, &GROUP_ORPHAN);
    struct GalaxyData central_before;
    memcpy(&central_before, &gal[0], sizeof(central_before)); /* keeps the padding, for memcmp */
    const double baryons = live_baryons(halos, 3);
    const double metals = live_metals(halos, 3);

    const int rc = run_pass(halos, 3, 0.5);

    const int row_ok =
        rc == 0 && halos[1].Type == 1 && halos[2].Type == 3 && holds(&gal[1], &rows[r].satellite) &&
        memcmp(&gal[0], &central_before, sizeof(central_before)) == 0 &&
        conserved(live_baryons(halos, 3), baryons) && conserved(live_metals(halos, 3), metals) &&
        nothing_negative(&gal[1]) && tracers_within_parents(&gal[1]) && bulge_within_stars(&gal[1]);
    if (!row_ok) {
      fprintf(stderr,
              "  row '%s': rc %d, Types %d %d, satellite HotGas %.9g StellarMass %.9g ICS %.9g "
              "BlackHoleMass %.9g, central untouched %d, baryons %.17g -> %.17g\n",
              rows[r].name, rc, halos[1].Type, halos[2].Type, gal[1].HotGas, gal[1].StellarMass,
              gal[1].ICS, gal[1].BlackHoleMass,
              memcmp(&gal[0], &central_before, sizeof(central_before)) == 0, baryons,
              live_baryons(halos, 3));
      ok = 0;
    }
  }
  check_memory_leaks();
  TEST_ASSERT(ok,
              "the orphan's mass must reach its own live satellite and leave the central alone");
  return TEST_PASS;
}

int main(void) {
  initialize_error_handling(LOG_LEVEL_WARNING, NULL);

  printf("%s", BLUE);
  printf("============================================================\n");
  printf("Unit Test Suite: SAGE Merger and Disruption Resolver End State\n");
  printf("============================================================\n");
  printf("%s", NC);

  TEST_RUN(test_pass_end_state);
  TEST_RUN(test_events_conserve_the_group);
  TEST_RUN(test_orphan_of_a_consumed_satellite);
  TEST_RUN(test_orphan_of_a_live_satellite);

  TEST_SUMMARY();
  return TEST_RESULT();
}
