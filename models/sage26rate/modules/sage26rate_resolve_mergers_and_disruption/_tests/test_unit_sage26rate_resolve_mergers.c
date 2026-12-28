/**
 * @file    test_unit_sage26rate_resolve_mergers.c
 * @brief   End-state tests of sage26rate_resolve_mergers_and_disruption's pass and merger
 * transaction
 *
 * One scenario builder places a FoF central (row 0, Type 0) and one Type 1 satellite (row 1)
 * from named reservoir fixtures, runs the pass for one substep and checks the end state exactly.
 * The substep is dT 0.5 in one substep from Age[current] 13.75, so every clock drops by 0.5 and
 * every event time is 13.75 + 0.5 - 0.5 * 0.5 = 14.0, all exact in float. A sink stands in for
 * the phase's merger-event consumers and records each event, so the transaction's own writes are
 * the only ones. Expected values are hand-computed literals.
 *
 * Test cases:
 *   - test_pass_selection: the eligibility gate (failing, at the threshold, zero baryons), the
 *     MergTime >= 999 and NaN aborts, the non-finite-clock skip, disruption for a positive clock
 *     and merger for one reaching 0, and an emitted event for a mass ratio of 0
 *   - test_merger_split_and_transfer: the BulgeSizeOn 0 transaction: the major/minor split
 *     just below, at and just above ThresholdMajorMerger (equality is minor), equal masses at
 *     threshold 1, the satellite disk stars' channel by the target's disk fraction before the
 *     merger (a target whose disk fraction falls to one half or below only once the satellite is
 *     added included), the carried morphology flag, the ICS booking, the bulge-history transfer
 *     and the zeroed bulge radii
 *   - test_mode3_bulge_radii: BulgeSizeOn 3: the remnant radius, from the two progenitors before
 *     the addition and the target's stored BulgeRadius, kept by a major merger and by a minor
 *     merger onto a spheroid-dominated target, discarded onto a disk-dominated one
 *   - test_merger_hydrogen_phases: the satellite's H2gas and H1gas are added to the target's and,
 *     under SFprescription 1, fitted into the hydrogen of the merged cold gas
 *   - test_merger_hot_gas_routing: with CGMrecipeOn 1 the satellite's hot and CGM gas, with their
 *     metals, go to the target's CGM pair for its Regime 0 and to its hot pair for Regime 1; with
 *     CGMrecipeOn 0 hot to hot and CGM to CGM
 *   - test_sf_prescription_refusals: init() refuses a missing SFprescription and every value other
 *     than 0 and 1, naming the parameter, and accepts 0 and 1
 *   - test_merger_history_transfer_and_move: the per-snapshot histories through the merger
 *     transaction, on both BulgeSizeOn paths: every target bulge bin gains the satellite's disk
 *     plus bulge bin; a major merger then moves every target disk bin to the bulge, after the
 *     merger event's emission (whose stand-in burst writes a bulge bin, and sees the disk bins
 *     still in place) and before make_bulge_from_burst; a minor merger moves nothing; the
 *     satellite's bins are unchanged. The expected bins are SAGE26's float arithmetic in
 *     its statement order
 *   - test_disruption_leaves_histories: a satellite disrupted to the ICS transfers no disk or bulge
 *     history and keeps its own; the target's bins are unchanged
 *   - test_merger_event_time_quasar_chain: the target carries the pass's event time in
 *     MergerEventTime, bit for bit, when the event is emitted, and the quasar consumer the event
 *     reaches stores its float in TimeOfLastQuasarBurst: the merging satellite's dT, not the
 *     target's, at the pass's substep
 */

#include "../../../../tests/framework/test_framework.h"
#include "../../../../tests/framework/test_phase_config.h"
#include "core/module_interface.h"
#include "include/globals.h"
#include "include/types.h"
#include "util/error.h"
#include "util/memory.h"

#include "module_system/generated/event_contracts.h"
#include "modules/sage26rate_resolve_mergers_and_disruption/sage_merger_ops.h"

#include <float.h>
#include <math.h>
#include <stdio.h>
#include <string.h>

/* Shared sage26rate test fixture boilerplate (counters, config reset, parameter helper) */
#include "modules/_tests/sage_test_fixtures.h"

extern int sage26rate_resolve_mergers_and_disruption_init(void);
extern int sage26rate_resolve_mergers_and_disruption_cleanup(void);
extern int sage26rate_quasar_mode_init(void);
extern int sage26rate_quasar_mode_process(struct ModuleContext *ctx, struct Halo *halos, int ngal);
extern int sage26rate_quasar_mode_cleanup(void);

#define RESOLVER "sage26rate_resolve_mergers_and_disruption"
#define CLOCK "sage26rate_initialise_merger_clock"

#define SUBSTEP_DT 0.5
#define AGE_CURRENT 13.75
#define EVENT_TIME 14.0f
#define NEVER -1.0f
#define HUBBLE_H 0.73

/** One galaxy's reservoirs and bulge size; a field a fixture does not name is zero */
struct Body {
  double stellar, hot, bulge;
  float merger_bulge;
  double ics;
  float ics_sum_mt;
  double bh;
  float disk_radius, bulge_radius;
  float merger_radius; /**< MergerBulgeRadius; 0 takes bulge_radius */
  double cold;
  float h2, h1;
  double cgm, metals_hot, metals_cgm;
  int regime;
};

/* A central of 4 stars, b of them in its merger bulge (disk-dominated for b < 2) */
#define CENTRAL(b)                                                                                 \
  {.stellar = 4.0f,                                                                                \
   .hot = 1.0f,                                                                                    \
   .bulge = (b),                                                                                   \
   .merger_bulge = (b),                                                                            \
   .ics = 0.5f,                                                                                    \
   .ics_sum_mt = 2.0f,                                                                             \
   .bh = 0.125f,                                                                                   \
   .disk_radius = 0.01f,                                                                           \
   .bulge_radius = 0.004f}
/* A central with no stars or cold gas */
#define EMPTY_CENTRAL {.hot = 1.0f, .ics = 0.5f, .ics_sum_mt = 2.0f}
/* A pure-disk satellite of m stars holding ics_mass of ICS */
#define DISK_SAT(m, ics_mass)                                                                      \
  {.stellar = (m),                                                                                 \
   .hot = 0.5f,                                                                                    \
   .ics = (ics_mass),                                                                              \
   .ics_sum_mt = 1.0f,                                                                             \
   .bh = 0.0625f,                                                                                  \
   .disk_radius = 0.005f}
/* A satellite of m stars, all in its merger bulge */
#define BULGE_SAT(m)                                                                               \
  {.stellar = (m),                                                                                 \
   .hot = 0.5f,                                                                                    \
   .bulge = (m),                                                                                   \
   .merger_bulge = (m),                                                                            \
   .ics = 0.25f,                                                                                   \
   .ics_sum_mt = 1.0f,                                                                             \
   .bh = 0.0625f,                                                                                  \
   .bulge_radius = 0.001f}
/* A satellite with no stars or cold gas */
#define EMPTY_SAT {.hot = 0.5f, .ics = 0.25f, .ics_sum_mt = 1.0f}

/** One run of the pass: the module's parameters, the satellite's halo and clock, both bodies */
struct Scenario {
  int bulge_size_on;
  int sf_prescription;
  int cgm_recipe_on;
  double threshold_major;
  double sat_mvir;
  float merg_time;
  struct Body central, satellite;
};

/* The merger events the sink received, the last one's values */
static struct {
  int count;
  double ratio, dt;
  int disk_dominated;
  double event_time;
} events;

static int record_event(struct ModuleContext *ctx, struct Halo *halos, int source_idx,
                        int target_idx, double mass_ratio, double source_dt) {
  (void)ctx;
  (void)source_idx;
  events.count++;
  events.ratio = mass_ratio;
  events.dt = source_dt;
  events.disk_dominated = halos[target_idx].galaxy->MergerDiskDominated;
  events.event_time = halos[target_idx].galaxy->MergerEventTime;
  return 0;
}

/** Set only the resolver's parameters: ThresholdSatDisruption 1 */
static void set_parameters(double threshold_major, int bulge_size_on, int sf_prescription,
                           int cgm_recipe_on) {
  char value[32];
  reset_config();
  MimicConfig.Hubble_h = HUBBLE_H;
  snprintf(value, sizeof(value), "%.17g", threshold_major);
  sage26rate_test_append_model_parameter("ThresholdMajorMerger", value);
  sage26rate_test_append_model_parameter("ThresholdSatDisruption", "1.0");
  snprintf(value, sizeof(value), "%d", bulge_size_on);
  sage26rate_test_append_model_parameter("BulgeSizeOn", value);
  snprintf(value, sizeof(value), "%d", cgm_recipe_on);
  sage26rate_test_append_model_parameter("CGMrecipeOn", value);
  snprintf(value, sizeof(value), "%d", sf_prescription);
  sage26rate_test_append_model_parameter("SFprescription", value);
}

static void cleanup_resolver(void) {
  sage26rate_resolve_mergers_and_disruption_cleanup();
  test_free_pre_timestep();
  test_free_substep_phases();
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
  gal->MergerBulgeMass = body->merger_bulge;
  gal->ICS = body->ics;
  gal->ICS_sum_mt = body->ics_sum_mt;
  gal->BlackHoleMass = body->bh;
  gal->DiskScaleRadius = body->disk_radius;
  gal->BulgeRadius = body->bulge_radius;
  gal->MergerBulgeRadius = body->merger_radius != 0.0f ? body->merger_radius : body->bulge_radius;
  gal->ColdGas = body->cold;
  gal->H2gas = body->h2;
  gal->H1gas = body->h1;
  gal->CGMgas = body->cgm;
  gal->MetalsHotGas = body->metals_hot;
  gal->MetalsCGMgas = body->metals_cgm;
  gal->Regime = body->regime;
  gal->TimeOfLastMajorMerger = NEVER;
  gal->TimeOfLastMinorMerger = NEVER;
  gal->MergerEventTime = -1.0;
  gal->TimeOfLastQuasarBurst = -1.0f;
}

/**
 * @brief Initialise the resolver for the scenario, place it and run the pass once
 *
 * The satellite also holds an ICS history (ICS_disrupt, ICS_accrete 0.125) and history bin 3
 * (disk 0.25, bulge 0.5), which a merger moves or clears. Returns init()'s status; the pass's
 * return is in *rc.
 */
static int run_scenario(const struct Scenario *s, struct Halo halos[2],
                        struct GalaxyData galaxies[2], int *rc) {
  set_parameters(s->threshold_major, s->bulge_size_on, s->sf_prescription, s->cgm_recipe_on);
  test_pre_timestep_add(CLOCK, PROCESSING_MODE_FULL_HALO);
  const int status = sage26rate_resolve_mergers_and_disruption_init();
  if (status == 0) {
    struct ModuleContext ctx;
    memset(&ctx, 0, sizeof(ctx));
    ctx.time = AGE_CURRENT;
    ctx.num_substeps = 1;
    ctx.substep_number = 0;
    ctx.params = &MimicConfig;
    ctx.central_galaxy = &halos[0];
    place(&halos[0], &galaxies[0], 0, 100.0, 0.0f, &s->central);
    place(&halos[1], &galaxies[1], 1, s->sat_mvir, s->merg_time, &s->satellite);
    galaxies[1].ICS_disrupt = 0.125f;
    galaxies[1].ICS_accrete = 0.125f;
    galaxies[1].SfrDiskBin3 = 0.25f;
    galaxies[1].SfrBulgeBin3 = 0.5f;
    memset(&events, 0, sizeof(events));
    events.ratio = NAN;
    events.event_time = NAN;
    *rc = sage26rate_resolve_mergers_and_disruption_pass(&ctx, halos, 2, record_event, NULL);
  }
  cleanup_resolver();
  return status;
}

/** Equal values, or both NaN */
static int same(double actual, double expected) {
  return (isnan(actual) && isnan(expected)) || actual == expected;
}

/**
 * @test    test_pass_selection
 * @brief   Which satellites the pass merges, disrupts, leaves or aborts on
 *
 * The gate passes zero baryons, or Mvir / (StellarMass + ColdGas) at most ThresholdSatDisruption
 * (1 here); the clock is decremented before it. A clock still positive disrupts the satellite to
 * the target's ICS (stars and ICS 0.5 + 0.25 + 1 = 1.75; ICS_sum_mt 2 + 1 * 14 + 1 = 17); one
 * at or below 0 merges it (StellarMass 4 + 1 = 5, ICS 0.75, ICS_sum_mt 2 + 1 = 3). A clock not
 * below 999, or NaN, aborts the pass before any change.
 */
int test_pass_selection(void) {
  const struct {
    const char *name;
    double sat_mvir;
    float merg_time;
    struct Body central, satellite;
    int rc, sat_type, events;
    double ratio;
    float merg_time_after;
    double stellar, ics;
    float ics_sum_mt;
  } rows[] = {
      {"halo above ThresholdSatDisruption times its baryons: stays", 1.5, 0.25f, CENTRAL(1.0f),
       DISK_SAT(1.0f, 0.25f), 0, 1, 0, NAN, -0.25f, 4.0f, 0.5f, 2.0f},
      {"halo at the threshold, clock expired: merges", 1.0, 0.25f, CENTRAL(1.0f),
       DISK_SAT(1.0f, 0.25f), 0, 3, 1, 0.25, -0.25f, 5.0f, 0.75f, 3.0f},
      {"clock reaching exactly 0: merges", 0.0, 0.5f, CENTRAL(1.0f), DISK_SAT(1.0f, 0.25f), 0, 3, 1,
       0.25, 0.0f, 5.0f, 0.75f, 3.0f},
      {"clock still positive: disrupted to the ICS", 0.0, 1.0f, CENTRAL(1.0f),
       DISK_SAT(1.0f, 0.25f), 0, 3, 0, NAN, 0.5f, 4.0f, 1.75f, 17.0f},
      {"no baryons: passes the gate whatever its halo, ratio 0", 50.0, 0.25f, CENTRAL(1.0f),
       EMPTY_SAT, 0, 3, 1, 0.0, -0.25f, 4.0f, 0.75f, 3.0f},
      {"both baryon sums zero: ratio 0, the event still emitted", 0.0, 0.25f, EMPTY_CENTRAL,
       EMPTY_SAT, 0, 3, 1, 0.0, -0.25f, 0.0f, 0.75f, 3.0f},
      {"MergTime 999: the pass aborts", 0.0, 999.0f, CENTRAL(1.0f), DISK_SAT(1.0f, 0.25f), -1, 1, 0,
       NAN, 999.0f, 4.0f, 0.5f, 2.0f},
      {"NaN MergTime: the pass aborts", 0.0, NAN, CENTRAL(1.0f), DISK_SAT(1.0f, 0.25f), -1, 1, 0,
       NAN, NAN, 4.0f, 0.5f, 2.0f},
      {"clock -inf: neither merged nor disrupted", 0.0, -INFINITY, CENTRAL(1.0f),
       DISK_SAT(1.0f, 0.25f), 0, 1, 0, NAN, -INFINITY, 4.0f, 0.5f, 2.0f},
  };
  int ok = 1;
  init_memory_system(0);
  for (size_t r = 0; r < sizeof(rows) / sizeof(rows[0]); r++) {
    const struct Scenario s = {.threshold_major = 0.3,
                               .sat_mvir = rows[r].sat_mvir,
                               .merg_time = rows[r].merg_time,
                               .central = rows[r].central,
                               .satellite = rows[r].satellite};
    struct Halo halos[2];
    struct GalaxyData gal[2];
    int rc = 0;
    TEST_ASSERT(run_scenario(&s, halos, gal, &rc) == 0, "init must accept the fixture");
    const int row_ok = rc == rows[r].rc && halos[1].Type == rows[r].sat_type &&
                       same(gal[1].MergTime, rows[r].merg_time_after) &&
                       events.count == rows[r].events &&
                       (rows[r].events == 0 || events.ratio == rows[r].ratio) &&
                       gal[0].StellarMass == rows[r].stellar && gal[0].ICS == rows[r].ics &&
                       gal[0].ICS_sum_mt == rows[r].ics_sum_mt;
    if (!row_ok) {
      fprintf(stderr,
              "  row '%s': rc %d, satellite Type %d, MergTime %.9g, events %d (ratio %.9g); "
              "target StellarMass %.9g, ICS %.9g, ICS_sum_mt %.9g\n",
              rows[r].name, rc, halos[1].Type, (double)gal[1].MergTime, events.count, events.ratio,
              (double)gal[0].StellarMass, (double)gal[0].ICS, (double)gal[0].ICS_sum_mt);
      ok = 0;
    }
  }
  check_memory_leaks();
  TEST_ASSERT(ok, "each satellite must be merged, disrupted, left or aborted on as tabulated");
  return TEST_PASS;
}

/**
 * @test    test_merger_split_and_transfer
 * @brief   The BulgeSizeOn 0 merger transaction's end state on the target
 *
 * A ratio strictly above ThresholdMajorMerger makes the whole stellar mass a merger bulge and
 * stamps TimeOfLastMajorMerger; anything else stamps TimeOfLastMinorMerger. The ratio rows sit at
 * one float either side of 1 / 4 (the satellite's 1 - 2^-24 or 1 + 2^-23 against 4); the double
 * reservoir sums keep that difference, the float MergerBulgeMass rounds it away. The satellite's
 * disk stars join the instability bulge when the target was disk-dominated before the merger,
 * SAGE26's (StellarMass - BulgeMass) > 0.5 * StellarMass of the target read before any addition,
 * else the merger bulge: the same test as the carried flag (MergerDiskDominated). The central of 4
 * stars with 1.5 of bulge is disk-dominated (2.5 > 2), so the satellite's disk star joins its
 * instability bulge, though once the satellite is added its disk fraction is 2.5 / 5, not above one
 * half; with 2 of bulge it is not (2 > 2 fails), and the disk star joins the merger bulge. A
 * positive satellite ICS is booked as accreted (0.25) with its accumulator (ICS_sum_mt 2 + 1).
 * Every merger moves the satellite's history bin 3 (0.25 + 0.5) into the target's bulge history,
 * clears the satellite's ICS history and zeroes the target's three bulge radii.
 */
int test_merger_split_and_transfer(void) {
  const struct {
    const char *name;
    double threshold_major;
    struct Body central, satellite;
    double ratio;
    double stellar, bulge;
    float merger_bulge, inst_bulge, ics_accrete, ics_sum_mt, major, minor;
    int disk_dominated;
  } rows[] = {
      {"ratio just below the threshold: minor", 0.25, CENTRAL(1.0f), BULGE_SAT(0x1.fffffep-1f),
       0x1.fffffep-3, 5.0 - 0x1p-24, 2.0 - 0x1p-24, 2.0f, 0.0f, 0.25f, 3.0f, NEVER, EVENT_TIME, 1},
      {"ratio equal to the threshold: minor", 0.25, CENTRAL(1.0f), BULGE_SAT(1.0f), 0.25, 5.0f,
       2.0f, 2.0f, 0.0f, 0.25f, 3.0f, NEVER, EVENT_TIME, 1},
      {"ratio just above the threshold: major", 0.25, CENTRAL(1.0f), BULGE_SAT(0x1.000002p+0f),
       0x1.000002p-2, 5.0 + 0x1p-23, 5.0 + 0x1p-23, 5.0f, 0.0f, 0.25f, 3.0f, EVENT_TIME, NEVER, 1},
      {"equal masses at threshold 1: minor", 1.0, CENTRAL(1.0f), BULGE_SAT(4.0f), 1.0, 8.0f, 5.0f,
       5.0f, 0.0f, 0.25f, 3.0f, NEVER, EVENT_TIME, 1},
      {"disk-dominated target (disk 3 of 4 stars): satellite disk to the instability bulge", 0.3,
       CENTRAL(1.0f), DISK_SAT(1.0f, 0.25f), 0.25, 5.0f, 2.0f, 1.0f, 1.0f, 0.25f, 3.0f, NEVER,
       EVENT_TIME, 1},
      {"disk-dominated target (disk 2.5 of 4), half disk once added: instability bulge", 0.3,
       CENTRAL(1.5f), DISK_SAT(1.0f, 0.25f), 0.25, 5.0f, 2.5f, 1.5f, 1.0f, 0.25f, 3.0f, NEVER,
       EVENT_TIME, 1},
      {"target disk exactly half its stars (2 of 4): satellite disk to the merger bulge", 0.3,
       CENTRAL(2.0f), DISK_SAT(1.0f, 0.25f), 0.25, 5.0f, 3.0f, 3.0f, 0.0f, 0.25f, 3.0f, NEVER,
       EVENT_TIME, 0},
      {"spheroid-dominated target: satellite disk to the merger bulge", 0.3, CENTRAL(3.0f),
       DISK_SAT(1.0f, 0.25f), 0.25, 5.0f, 4.0f, 4.0f, 0.0f, 0.25f, 3.0f, NEVER, EVENT_TIME, 0},
      {"satellite without ICS: no accretion booked", 0.3, CENTRAL(1.0f), DISK_SAT(1.0f, 0.0f), 0.25,
       5.0f, 2.0f, 1.0f, 1.0f, 0.0f, 2.0f, NEVER, EVENT_TIME, 1},
  };
  int ok = 1;
  init_memory_system(0);
  for (size_t r = 0; r < sizeof(rows) / sizeof(rows[0]); r++) {
    const struct Scenario s = {.threshold_major = rows[r].threshold_major,
                               .merg_time = 0.25f,
                               .central = rows[r].central,
                               .satellite = rows[r].satellite};
    struct Halo halos[2];
    struct GalaxyData gal[2];
    int rc = -1;
    TEST_ASSERT(run_scenario(&s, halos, gal, &rc) == 0, "init must accept the fixture");
    const struct GalaxyData *t = &gal[0];
    const int split_ok = t->StellarMass == rows[r].stellar && t->BulgeMass == rows[r].bulge &&
                         t->MergerBulgeMass == rows[r].merger_bulge &&
                         t->InstabilityBulgeMass == rows[r].inst_bulge &&
                         t->TimeOfLastMajorMerger == rows[r].major &&
                         t->TimeOfLastMinorMerger == rows[r].minor;
    const int event_ok =
        events.count == 1 && events.ratio == rows[r].ratio && events.dt == SUBSTEP_DT &&
        events.disk_dominated == rows[r].disk_dominated && events.event_time == EVENT_TIME;
    const int transfer_ok = t->ICS_accrete == rows[r].ics_accrete &&
                            t->ICS_sum_mt == rows[r].ics_sum_mt && t->BlackHoleMass == 0.1875f &&
                            t->SfrBulgeBin3 == 0.75f && t->BulgeRadius == 0.0f &&
                            t->MergerBulgeRadius == 0.0f && t->InstabilityBulgeRadius == 0.0f;
    const int satellite_ok =
        rc == 0 && halos[1].Type == 3 && gal[1].StellarMass == rows[r].satellite.stellar &&
        gal[1].ICS_disrupt == 0.0f && gal[1].ICS_accrete == 0.0f && gal[1].ICS_sum_mt == 0.0f;
    if (!(split_ok && event_ok && transfer_ok && satellite_ok)) {
      fprintf(stderr,
              "  row '%s': rc %d; target StellarMass %.9g BulgeMass %.9g merger %.9g instability "
              "%.9g, major %.9g minor %.9g; event count %d ratio %a flag %d; ICS_accrete %.9g "
              "ICS_sum_mt %.9g; satellite Type %d\n",
              rows[r].name, rc, (double)t->StellarMass, (double)t->BulgeMass,
              (double)t->MergerBulgeMass, (double)t->InstabilityBulgeMass,
              (double)t->TimeOfLastMajorMerger, (double)t->TimeOfLastMinorMerger, events.count,
              events.ratio, events.disk_dominated, (double)t->ICS_accrete, (double)t->ICS_sum_mt,
              halos[1].Type);
      ok = 0;
    }
  }
  check_memory_leaks();
  TEST_ASSERT(ok, "each merger must leave the tabulated target state");
  return TEST_PASS;
}

/**
 * @brief SAGE26's calculate_merger_remnant_radius written out in the test from its code
 *
 * Each progenitor's mass is its StellarMass + ColdGas; its radius the mass-weighted
 * half-mass radius of its disk (1.68 DiskScaleRadius) and bulge (the stored BulgeRadius) when that
 * sum is positive; a non-positive radius takes the other's; the self-binding, orbital and
 * Covington et al. (2011) radiative energies (C_rad 2.75) give m_tot^2 / e_final, or the
 * mass-weighted radius for a non-positive e_final.
 */
static double sage26_remnant_radius(const struct GalaxyData *g1, const struct GalaxyData *g2) {
  const double m1 = g1->StellarMass + g1->ColdGas;
  const double m2 = g2->StellarMass + g2->ColdGas;
  const double m_tot = m1 + m2;
  if (m_tot <= 0.0) {
    return 0.0;
  }
  double r1 = 0.0, r2 = 0.0;
  if (g1->StellarMass + g1->ColdGas > 0) {
    const double m1_disk = g1->ColdGas + (g1->StellarMass - g1->BulgeMass);
    const double m1_bulge = g1->BulgeMass;
    r1 = (m1_disk * (1.68 * g1->DiskScaleRadius) + m1_bulge * g1->BulgeRadius) / m1;
  }
  if (g2->StellarMass + g2->ColdGas > 0) {
    const double m2_disk = g2->ColdGas + (g2->StellarMass - g2->BulgeMass);
    const double m2_bulge = g2->BulgeMass;
    r2 = (m2_disk * (1.68 * g2->DiskScaleRadius) + m2_bulge * g2->BulgeRadius) / m2;
  }
  if (r1 <= 0.0) {
    r1 = r2;
  }
  if (r2 <= 0.0) {
    r2 = r1;
  }
  if (r1 <= 0.0) {
    return 0.0;
  }
  const double e_init = (m1 * m1) / r1 + (m2 * m2) / r2;
  const double e_orb = (m1 * m2) / (r1 + r2);
  const double f_gas = (g1->ColdGas + g2->ColdGas) / m_tot;
  const double e_final = e_init + e_orb + 2.75 * e_init * f_gas;
  if (e_final <= 0.0) {
    return (m1 * r1 + m2 * r2) / m_tot;
  }
  return (m_tot * m_tot) / e_final;
}

/* A central of 4 stars, b of them in its merger bulge, whose stored BulgeRadius 0.003 is stale
 * against its merger bulge's 0.004 (a get_bulge_radius would set it to 0.004) */
#define STALE_CENTRAL(b)                                                                           \
  {.stellar = 4.0f,                                                                                \
   .hot = 1.0f,                                                                                    \
   .bulge = (b),                                                                                   \
   .merger_bulge = (b),                                                                            \
   .ics = 0.5f,                                                                                    \
   .ics_sum_mt = 2.0f,                                                                             \
   .bh = 0.125f,                                                                                   \
   .disk_radius = 0.01f,                                                                           \
   .bulge_radius = 0.003f,                                                                         \
   .merger_radius = 0.004f,                                                                        \
   .cold = 1.0f}

/**
 * @test    test_mode3_bulge_radii
 * @brief   BulgeSizeOn 3: the remnant radius from the two progenitors before they are combined,
 *          and where it goes, by the major/minor split and morphology
 *
 * The expected remnant radius is SAGE26's expression (sage26_remnant_radius) evaluated on the
 * two progenitors as placed, before the pass runs: the central's own stars, cold gas and stored
 * BulgeRadius, which is deliberately stale (0.003 against its merger bulge's 0.004), so a
 * get_bulge_radius before the remnant radius would change it. The major row (4 + 1 cold against
 * 2) and the spheroid row (a central of 3 bulge stars) keep it in MergerBulgeRadius, and
 * BulgeRadius follows it (no instability bulge). A radius formed from a target already holding
 * the satellite, with its bulge radius synchronised, would count the satellite twice and differ
 * here by about 20 per cent (major) and 2 per cent (spheroid). In the disk row the
 * satellite's disk star joins the instability bulge at 0.2 x 0.01 = 0.002 and the merger bulge
 * keeps 0.004, so BulgeRadius is (0.004 + 0.002) / 2. The radii are float stores of double
 * arithmetic, so they are compared to 1e-6 relative.
 */
int test_mode3_bulge_radii(void) {
  const struct {
    const char *name;
    struct Body central, satellite;
    int kept; /* the remnant radius is the merger bulge's */
    float major, minor;
    double merger_radius, inst_radius, bulge_radius; /* used where the radius is discarded */
  } rows[] = {
      {"major merger: the remnant radius is the merger bulge's", STALE_CENTRAL(1.0f),
       BULGE_SAT(2.0f), 1, EVENT_TIME, NEVER, 0.0, 0.0, 0.0},
      {"minor onto a disk-dominated target: the remnant radius is discarded", CENTRAL(1.0f),
       DISK_SAT(1.0f, 0.25f), 0, NEVER, EVENT_TIME, 4.0e-3, 2.0e-3, 3.0e-3},
      {"minor onto a spheroid-dominated target: the remnant radius is kept", STALE_CENTRAL(3.0f),
       DISK_SAT(1.0f, 0.25f), 1, NEVER, EVENT_TIME, 0.0, 0.0, 0.0},
  };
  int ok = 1;
  init_memory_system(0);
  for (size_t r = 0; r < sizeof(rows) / sizeof(rows[0]); r++) {
    const struct Scenario s = {.bulge_size_on = 3,
                               .threshold_major = 0.3,
                               .merg_time = 0.25f,
                               .central = rows[r].central,
                               .satellite = rows[r].satellite};
    /* The progenitors as the merger finds them, for the expected remnant radius */
    struct Halo progenitor_halos[2];
    struct GalaxyData progenitors[2];
    place(&progenitor_halos[0], &progenitors[0], 0, 100.0, 0.0f, &rows[r].central);
    place(&progenitor_halos[1], &progenitors[1], 1, 0.0, 0.25f, &rows[r].satellite);
    const double remnant = sage26_remnant_radius(&progenitors[0], &progenitors[1]);
    const double want_merger = rows[r].kept ? remnant : rows[r].merger_radius;
    const double want_inst = rows[r].kept ? 0.0 : rows[r].inst_radius;
    const double want_bulge = rows[r].kept ? remnant : rows[r].bulge_radius;

    struct Halo halos[2];
    struct GalaxyData gal[2];
    int rc = -1;
    TEST_ASSERT(run_scenario(&s, halos, gal, &rc) == 0, "init must accept BulgeSizeOn 3");
    const struct GalaxyData *t = &gal[0];
    const int row_ok = rc == 0 && events.count == 1 && t->TimeOfLastMajorMerger == rows[r].major &&
                       t->TimeOfLastMinorMerger == rows[r].minor && remnant > 0.0 &&
                       fabs(t->MergerBulgeRadius - want_merger) <= 1e-6 * want_merger &&
                       fabs(t->InstabilityBulgeRadius - want_inst) <= 1e-6 * want_inst &&
                       fabs(t->BulgeRadius - want_bulge) <= 1e-6 * want_bulge;
    if (!row_ok) {
      fprintf(stderr,
              "  row '%s': rc %d, major %.9g minor %.9g; radii merger %.9g (want %.9g) instability "
              "%.9g (want %.9g) bulge %.9g (want %.9g)\n",
              rows[r].name, rc, (double)t->TimeOfLastMajorMerger, (double)t->TimeOfLastMinorMerger,
              (double)t->MergerBulgeRadius, want_merger, (double)t->InstabilityBulgeRadius,
              want_inst, (double)t->BulgeRadius, want_bulge);
      ok = 0;
    }
  }
  check_memory_leaks();
  TEST_ASSERT(ok, "each BulgeSizeOn 3 merger must leave the tabulated bulge radii");
  return TEST_PASS;
}

/**
 * @brief The hydrogen clamp written in the test: H2gas capped at the double hydrogen bound, then
 *        H1gas at the remainder the stored float H2gas leaves, floored at 0
 */
static void clamp_expected(const double bound, const float h2, const float h1, float *want_h2,
                           float *want_h1) {
  *want_h2 = h2 > bound ? (float)bound : h2;
  const double remainder = bound - *want_h2;
  *want_h1 = h1 > remainder ? (remainder > 0.0 ? (float)remainder : 0.0f) : h1;
}

/**
 * @test    test_merger_hydrogen_phases
 * @brief   A merger adds the satellite's H2gas and H1gas to the target's; under SFprescription 1
 *          the sums are then fitted into the hydrogen of the merged cold gas
 *
 * The bound is 0.74 of the merged cold gas. Row one fits (H2gas 1 + 0.5,
 * H1gas 1.5 + 0.5 within 0.74 x 6), so both sums are kept exactly: omitting either addition
 * fails it. Row two trims H1gas to what H2gas leaves of 0.74 x 2; row three caps H2gas at
 * 0.74 x 1.5 and leaves H1gas nothing. Under SFprescription 0 the sums are kept even above the
 * bound. Every clamped row's H2gas + H1gas is at most the bound, within the rounding of the float
 * phase stores.
 */
int test_merger_hydrogen_phases(void) {
  const struct {
    const char *name;
    int sf_prescription;
    double t_cold;
    float t_h2, t_h1;
    double s_cold;
    float s_h2, s_h1;
  } rows[] = {
      {"both sums fit: added exactly", 1, 4.0f, 1.0f, 1.5f, 2.0f, 0.5f, 0.5f},
      {"H1gas trimmed to what H2gas leaves", 1, 1.0f, 0.5f, 0.25f, 1.0f, 0.5f, 0.5f},
      {"H2gas capped at the bound, H1gas left nothing", 1, 1.0f, 0.75f, 0.0f, 0.5f, 0.5f, 0.25f},
      {"SFprescription 0: the sums kept above the bound", 0, 1.0f, 0.75f, 0.75f, 0.5f, 0.5f, 0.5f},
  };
  int ok = 1;
  init_memory_system(0);
  for (size_t r = 0; r < sizeof(rows) / sizeof(rows[0]); r++) {
    struct Scenario s = {.sf_prescription = rows[r].sf_prescription,
                         .threshold_major = 0.3,
                         .merg_time = 0.25f,
                         .central = CENTRAL(1.0f),
                         .satellite = DISK_SAT(1.0f, 0.25f)};
    s.central.cold = rows[r].t_cold;
    s.central.h2 = rows[r].t_h2;
    s.central.h1 = rows[r].t_h1;
    s.satellite.cold = rows[r].s_cold;
    s.satellite.h2 = rows[r].s_h2;
    s.satellite.h1 = rows[r].s_h1;
    const double cold = rows[r].t_cold + rows[r].s_cold;
    const double bound = cold * 0.74;
    float want_h2 = rows[r].t_h2 + rows[r].s_h2;
    float want_h1 = rows[r].t_h1 + rows[r].s_h1;
    if (rows[r].sf_prescription == 1) {
      clamp_expected(bound, rows[r].t_h2 + rows[r].s_h2, rows[r].t_h1 + rows[r].s_h1, &want_h2,
                     &want_h1);
    }

    struct Halo halos[2];
    struct GalaxyData gal[2];
    int rc = -1;
    TEST_ASSERT(run_scenario(&s, halos, gal, &rc) == 0, "init must accept the fixture");
    const struct GalaxyData *t = &gal[0];
    const int fits = rows[r].sf_prescription == 0 ||
                     (double)t->H2gas + (double)t->H1gas <= bound * (1.0 + FLT_EPSILON);
    const int row_ok = rc == 0 && events.count == 1 && t->ColdGas == cold && t->H2gas == want_h2 &&
                       t->H1gas == want_h1 && fits;
    if (!row_ok) {
      fprintf(stderr,
              "  row '%s': rc %d, ColdGas %.9g, bound %.9g; H2gas %.9g (want %.9g), H1gas %.9g "
              "(want %.9g)\n",
              rows[r].name, rc, (double)t->ColdGas, (double)bound, (double)t->H2gas,
              (double)want_h2, (double)t->H1gas, (double)want_h1);
      ok = 0;
    }
  }
  check_memory_leaks();
  TEST_ASSERT(ok, "each merger must add both phases and fit them as tabulated");
  return TEST_PASS;
}

/**
 * @test    test_merger_hot_gas_routing
 * @brief   With CGMrecipeOn 1 the satellite's HotGas and CGMgas, with their metals, go to the
 *          target's CGM pair when its Regime is 0 and to its hot pair otherwise; with CGMrecipeOn
 *          0 hot goes to hot and CGM to CGM whatever the Regime
 *
 * The target holds hot 1 / 0.125 and CGM 0.25 / 0.03125, the satellite hot 0.5 / 0.0625 and
 * CGM 0.125 / 0.015625, all exact, so its hot-phase gas sums to 0.625 / 0.078125. Hot to
 * hot routing fails the Regime 0 row with CGMrecipeOn 1.
 */
int test_merger_hot_gas_routing(void) {
  const struct {
    const char *name;
    int cgm_recipe_on, regime;
    double hot, metals_hot, cgm, metals_cgm;
  } rows[] = {
      {"CGMrecipeOn 1, target Regime 0: all to its CGM", 1, 0, 1.0f, 0.125f, 0.875f, 0.109375f},
      {"CGMrecipeOn 1, target Regime 1: all to its hot gas", 1, 1, 1.625f, 0.203125f, 0.25f,
       0.03125f},
      {"CGMrecipeOn 0, Regime 0: hot to hot, CGM to CGM", 0, 0, 1.5f, 0.1875f, 0.375f, 0.046875f},
      {"CGMrecipeOn 0, Regime 1: hot to hot, CGM to CGM", 0, 1, 1.5f, 0.1875f, 0.375f, 0.046875f},
  };
  int ok = 1;
  init_memory_system(0);
  for (size_t r = 0; r < sizeof(rows) / sizeof(rows[0]); r++) {
    struct Scenario s = {.cgm_recipe_on = rows[r].cgm_recipe_on,
                         .threshold_major = 0.3,
                         .merg_time = 0.25f,
                         .central = CENTRAL(1.0f),
                         .satellite = DISK_SAT(1.0f, 0.25f)};
    s.central.metals_hot = 0.125f;
    s.central.cgm = 0.25f;
    s.central.metals_cgm = 0.03125f;
    s.central.regime = rows[r].regime;
    s.satellite.metals_hot = 0.0625f;
    s.satellite.cgm = 0.125f;
    s.satellite.metals_cgm = 0.015625f;
    s.satellite.regime = 1 - rows[r].regime;

    struct Halo halos[2];
    struct GalaxyData gal[2];
    int rc = -1;
    TEST_ASSERT(run_scenario(&s, halos, gal, &rc) == 0, "init must accept CGMrecipeOn 0 and 1");
    const struct GalaxyData *t = &gal[0];
    const int row_ok = rc == 0 && events.count == 1 && t->HotGas == rows[r].hot &&
                       t->MetalsHotGas == rows[r].metals_hot && t->CGMgas == rows[r].cgm &&
                       t->MetalsCGMgas == rows[r].metals_cgm;
    if (!row_ok) {
      fprintf(stderr,
              "  row '%s': rc %d; hot %.9g / %.9g (want %.9g / %.9g), CGM %.9g / %.9g (want "
              "%.9g / %.9g)\n",
              rows[r].name, rc, (double)t->HotGas, (double)t->MetalsHotGas, (double)rows[r].hot,
              (double)rows[r].metals_hot, (double)t->CGMgas, (double)t->MetalsCGMgas,
              (double)rows[r].cgm, (double)rows[r].metals_cgm);
      ok = 0;
    }
  }
  check_memory_leaks();
  TEST_ASSERT(ok, "each merger must route the satellite's hot-phase gas as tabulated");
  return TEST_PASS;
}

/**
 * @test    test_sf_prescription_refusals
 * @brief   The resolver's init() refuses a missing SFprescription and any value but 0 or 1, with an
 *          error naming the parameter, and accepts 0 and 1
 *
 * SFprescription selects the hydrogen clamp of the merger's addition; it is required, with no
 * default, like every package parameter. Each row starts from the resolver's own parameters
 * (set_parameters, which appends SFprescription last) and changes only that key.
 */
int test_sf_prescription_refusals(void) {
  const struct {
    const char *value; /* NULL removes the key */
    int accepted;
  } rows[] = {{NULL, 0}, {"2", 0}, {"-1", 0}, {"7", 0}, {"0", 1}, {"1", 1}};
  int ok = 1;
  init_memory_system(0);
  for (size_t r = 0; r < sizeof(rows) / sizeof(rows[0]); r++) {
    set_parameters(0.3, 0, 0, 0);
    const int last = MimicConfig.NumModelParams - 1;
    TEST_ASSERT(strcmp(MimicConfig.ModelParams[last].param_name, "SFprescription") == 0,
                "set_parameters appends SFprescription last");
    if (rows[r].value == NULL) {
      MimicConfig.NumModelParams = last;
    } else {
      snprintf(MimicConfig.ModelParams[last].value, MAX_STRING_LEN, "%s", rows[r].value);
    }
    test_pre_timestep_add(CLOCK, PROCESSING_MODE_FULL_HALO);

    FILE *capture = tmpfile();
    FILE *old_out = capture != NULL ? set_log_output(capture) : NULL;
    const int status = sage26rate_resolve_mergers_and_disruption_init();
    const char *log = "";
    if (capture != NULL) {
      set_log_output(old_out);
      log = read_captured_log(capture);
    }
    const int row_ok =
        rows[r].accepted ? status == 0 : (status != 0 && strstr(log, "SFprescription") != NULL);
    if (!row_ok) {
      fprintf(stderr, "  SFprescription %s: init status %d, log '%s'\n",
              rows[r].value != NULL ? rows[r].value : "(missing)", status, log);
      ok = 0;
    }
    if (capture != NULL) {
      fclose(capture);
    }
    cleanup_resolver();
  }
  check_memory_leaks();
  TEST_ASSERT(ok, "init must refuse a missing or unsupported SFprescription and accept 0 and 1");
  return TEST_PASS;
}

/** The sink of the chain test: record the event, then run the quasar consumer on its target */
static int dispatch_to_quasar(struct ModuleContext *ctx, struct Halo *halos, int source_idx,
                              int target_idx, double mass_ratio, double source_dt) {
  (void)record_event(ctx, halos, source_idx, target_idx, mass_ratio, source_dt);
  struct ModuleEvent event = {.producer_module_id =
                                  MODULE_ID_SAGE26RATE_RESOLVE_MERGERS_AND_DISRUPTION,
                              .event_id = SAGE26RATE_RESOLVE_MERGERS_AND_DISRUPTION_EVENT_MERGER,
                              .source_index = source_idx,
                              .target_index = target_idx,
                              .value0 = mass_ratio,
                              .value1 = source_dt};
  struct ModuleContext event_ctx = *ctx;
  event_ctx.active_event = &event;
  return sage26rate_quasar_mode_process(&event_ctx, &halos[target_idx], 1);
}

/**
 * @test    test_merger_event_time_quasar_chain
 * @brief   The merger's event time reaches the quasar consumer through MergerEventTime, and its
 *          growth stores the float of it in TimeOfLastQuasarBurst
 *
 * Age[current] 13.8, substep 2 of 4; the target's dT is 0.37 and the merging satellite's 0.29
 * (its clock 0.05 expires at this substep's 0.0725 decrement). SAGE26's event time is
 * fma(-2.5, 0.29 / 4, 13.8 + 0.29), written out here. When the event is emitted the target's
 * MergerEventTime must equal it and the pass's own event time bit for bit, and the quasar
 * consumer, run on the target by the sink as module_emit_event runs it, must store its float. The
 * floats of the time with the target's dT and with the neighbouring substeps are asserted to
 * differ, so a wrong dT or substep fails the bit comparison.
 */
int test_merger_event_time_quasar_chain(void) {
  const double age_current = 13.8, target_dt = 0.37, satellite_dt = 0.29;
  const int step = 2, num_substeps = 4;
  const double want_time =
      fma(-((double)step + 0.5), satellite_dt / num_substeps, age_current + satellite_dt);
  const float want_burst = (float)want_time;
  const float wrong[] = {
      (float)fma(-((double)step + 0.5), target_dt / num_substeps, age_current + target_dt),
      (float)fma(-((double)step - 0.5), satellite_dt / num_substeps, age_current + satellite_dt),
      (float)fma(-((double)step + 1.5), satellite_dt / num_substeps, age_current + satellite_dt)};
  for (size_t k = 0; k < sizeof(wrong) / sizeof(wrong[0]); k++) {
    TEST_ASSERT(wrong[k] != want_burst, "a wrong dT or substep gives another float");
  }

  init_memory_system(0);
  set_parameters(0.3, 0, 0, 0);
  sage26rate_test_append_model_parameter("BlackHoleGrowthRate", "0.01");
  sage26rate_test_append_model_parameter("QuasarModeEfficiency", "0.001");
  sage26rate_test_append_model_parameter("AGNrecipe", "2");
  test_pre_timestep_add(CLOCK, PROCESSING_MODE_FULL_HALO);
  TEST_ASSERT(sage26rate_resolve_mergers_and_disruption_init() == 0,
              "the resolver must initialise");
  TEST_ASSERT(sage26rate_quasar_mode_init() == 0, "the quasar consumer must initialise");

  struct Halo halos[2];
  struct GalaxyData gal[2];
  const struct Body central = CENTRAL(1.0f), satellite = DISK_SAT(1.0f, 0.25f);
  place(&halos[0], &gal[0], 0, 100.0, 0.0f, &central);
  place(&halos[1], &gal[1], 1, 0.0, 0.05f, &satellite);
  gal[0].ColdGas = 2.0f;
  halos[0].Vvir = 300.0;
  halos[0].dT = target_dt;
  halos[1].dT = satellite_dt;

  struct ModuleContext ctx;
  memset(&ctx, 0, sizeof(ctx));
  ctx.time = age_current;
  ctx.num_substeps = num_substeps;
  ctx.substep_number = step;
  ctx.params = &MimicConfig;
  ctx.central_galaxy = &halos[0];
  memset(&events, 0, sizeof(events));
  events.event_time = NAN;
  struct MimicSagePassRecord records[2];
  const double bh_before = gal[0].BlackHoleMass;
  const int rc =
      sage26rate_resolve_mergers_and_disruption_pass(&ctx, halos, 2, dispatch_to_quasar, records);

  sage26rate_quasar_mode_cleanup();
  cleanup_resolver();
  check_memory_leaks();

  TEST_ASSERT(rc == 0 && events.count == 1 && records[1].action == 1, "the satellite merges");
  TEST_ASSERT(memcmp(&events.event_time, &records[1].event_time, sizeof(double)) == 0,
              "the target's MergerEventTime at the emission is the pass's event time, bit for bit");
  TEST_ASSERT(memcmp(&events.event_time, &want_time, sizeof(double)) == 0,
              "the event time is SAGE26's, from the satellite's dT, bit for bit");
  TEST_ASSERT(gal[0].BlackHoleMass > bh_before, "the quasar consumer accretes");
  TEST_ASSERT(memcmp(&gal[0].TimeOfLastQuasarBurst, &want_burst, sizeof(float)) == 0,
              "TimeOfLastQuasarBurst is the float of the merger's event time, bit for bit");
  return TEST_PASS;
}

/** @brief Seed distinct per-snapshot bins (SFHMassDisk, SFHMassBulge, MHMetalsDisk, MHMetalsBulge)
 */
static void seed_snapshot_histories(struct GalaxyData *gal, const float scale) {
  for (int s = 0; s < MIMIC_SNAPSHOT_ARRAY_LENGTH; s++) {
    gal->SFHMassDisk[s] = scale * 0.0625f * (float)(s + 1);
    gal->SFHMassBulge[s] = scale * 0.03125f * (float)(s + 2);
    gal->MHMetalsDisk[s] = scale * 0.00125f * (float)(s + 1);
    gal->MHMetalsBulge[s] = scale * 0.000625f * (float)(s + 3);
  }
}

/* The stand-in burst's column, stars, metallicity and recycled fraction */
#define BURST_COLUMN (MIMIC_SNAPSHOT_ARRAY_LENGTH - 1) /* the last snapshot: 63 on Millennium */
#define BURST_STARS 0.375
#define BURST_Z 0.0175
#define BURST_RECYCLE 0.43

/* The target's per-snapshot bins as the emission found them */
static struct {
  int count;
  float disk[MIMIC_SNAPSHOT_ARRAY_LENGTH], metals_disk[MIMIC_SNAPSHOT_ARRAY_LENGTH];
} emitted;

/**
 * @brief The merger event's stand-in consumer: records the target's disk bins, then bursts into
 *        its bulge bin of BURST_COLUMN, as the starburst consumer does inside the emission
 */
static int burst_event(struct ModuleContext *ctx, struct Halo *halos, int source_idx,
                       int target_idx, double mass_ratio, double source_dt) {
  (void)ctx;
  (void)source_idx;
  (void)mass_ratio;
  (void)source_dt;
  struct GalaxyData *target = halos[target_idx].galaxy;
  emitted.count++;
  memcpy(emitted.disk, target->SFHMassDisk, sizeof(emitted.disk));
  memcpy(emitted.metals_disk, target->MHMetalsDisk, sizeof(emitted.metals_disk));
  return mimic_sage_record_history_stars(target, MIMIC_SAGE_HISTORY_BULGE, BURST_COLUMN,
                                         BURST_STARS, BURST_Z, BURST_RECYCLE);
}

/**
 * @test    test_merger_history_transfer_and_move
 * @brief   The per-snapshot histories through the merger transaction, both BulgeSizeOn paths
 *
 * SAGE26's deal_with_galaxy_merger, in statement order: add_galaxies_together
 * (SFHMassBulge[t] += SFHMassDisk[p] + SFHMassBulge[p], float), the burst (bulge bin of SnapNum
 * += (1 - R) * stars as one multiply-add; the metal bin the rounded product added), then for a
 * ratio strictly above ThresholdMajorMerger move_disk_sfh_to_bulge(t, 1.0) (disk bin d moves
 * whole: disk 0, bulge += d) immediately before make_bulge_from_burst. A minor merger moves no
 * disk history. The satellite (4 stars against the central's 4) is a major merger at threshold
 * 0.3; one of 1 star (ratio 0.25) a minor one.
 */
int test_merger_history_transfer_and_move(void) {
  init_memory_system(0);
  const struct {
    int bulge_size_on;
    double sat_stars;
    int major;
  } rows[] = {{0, 4.0f, 1}, {3, 4.0f, 1}, {0, 1.0f, 0}, {3, 1.0f, 0}};
  for (size_t r = 0; r < sizeof(rows) / sizeof(rows[0]); r++) {
    set_parameters(0.3, rows[r].bulge_size_on, 0, 0);
    test_pre_timestep_add(CLOCK, PROCESSING_MODE_FULL_HALO);
    TEST_ASSERT(sage26rate_resolve_mergers_and_disruption_init() == 0, "init must succeed");
    struct ModuleContext ctx;
    memset(&ctx, 0, sizeof(ctx));
    ctx.time = AGE_CURRENT;
    ctx.num_substeps = 1;
    ctx.snapshot_number = BURST_COLUMN;
    ctx.params = &MimicConfig;
    struct Halo halos[2];
    struct GalaxyData gal[2];
    const struct Body central = CENTRAL(1.0f);
    const struct Body satellite = DISK_SAT(rows[r].sat_stars, 0.25f);
    place(&halos[0], &gal[0], 0, 100.0, 0.0f, &central);
    place(&halos[1], &gal[1], 1, 0.0, 0.0f, &satellite);
    ctx.central_galaxy = &halos[0];
    seed_snapshot_histories(&gal[0], 1.0f);
    seed_snapshot_histories(&gal[1], 0.75f);
    const struct GalaxyData t0 = gal[0], s0 = gal[1];
    memset(&emitted, 0, sizeof(emitted));
    struct MimicSageMergerLocals locals;
    const int rc = sage26rate_resolve_mergers_and_disruption_merge(
        &ctx, halos, 2, 1, 0, EVENT_TIME, SUBSTEP_DT, burst_event, &locals, NULL);
    cleanup_resolver();
    TEST_ASSERT(rc == 0 && emitted.count == 1, "the merger runs and emits its event once");
    TEST_ASSERT(locals.major_merger == rows[r].major, "the fixture is the intended merger kind");

    for (int s = 0; s < MIMIC_SNAPSHOT_ARRAY_LENGTH; s++) {
      /* add_galaxies_together: the satellite's two bins summed in float, then added */
      float bulge = t0.SFHMassBulge[s] + (s0.SFHMassDisk[s] + s0.SFHMassBulge[s]);
      float metals_bulge = t0.MHMetalsBulge[s] + (s0.MHMetalsDisk[s] + s0.MHMetalsBulge[s]);
      /* the burst inside the emission */
      if (s == BURST_COLUMN) {
        bulge = (float)fma(1.0 - BURST_RECYCLE, BURST_STARS, (double)bulge);
        const double metals_product = fma(BURST_Z * (1.0 - BURST_RECYCLE), BURST_STARS, 0.0);
        metals_bulge = (float)((double)metals_bulge + metals_product);
      }
      TEST_ASSERT(emitted.disk[s] == t0.SFHMassDisk[s] &&
                      emitted.metals_disk[s] == t0.MHMetalsDisk[s],
                  "the emission finds every target disk bin still in place");
      float disk = t0.SFHMassDisk[s];
      float metals_disk = t0.MHMetalsDisk[s];
      if (rows[r].major) {
        /* move_disk_sfh_to_bulge(t, 1.0) after the emission */
        const float moved = (float)(1.0 * disk);
        const float moved_metals = (float)(1.0 * metals_disk);
        disk -= moved;
        bulge += moved;
        metals_disk -= moved_metals;
        metals_bulge += moved_metals;
      }
      TEST_ASSERT(gal[0].SFHMassBulge[s] == bulge && gal[0].MHMetalsBulge[s] == metals_bulge,
                  "each target bulge bin is SAGE26's, in its statement order");
      TEST_ASSERT(gal[0].SFHMassDisk[s] == disk && gal[0].MHMetalsDisk[s] == metals_disk,
                  "a major merger empties every target disk bin; a minor one moves none");
    }
    TEST_ASSERT(memcmp(gal[1].SFHMassDisk, s0.SFHMassDisk, sizeof(s0.SFHMassDisk)) == 0 &&
                    memcmp(gal[1].SFHMassBulge, s0.SFHMassBulge, sizeof(s0.SFHMassBulge)) == 0 &&
                    memcmp(gal[1].MHMetalsDisk, s0.MHMetalsDisk, sizeof(s0.MHMetalsDisk)) == 0 &&
                    memcmp(gal[1].MHMetalsBulge, s0.MHMetalsBulge, sizeof(s0.MHMetalsBulge)) == 0,
                "the satellite's bins are not zeroed or changed");
  }
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test    test_disruption_leaves_histories
 * @brief   disrupt_satellite_to_ICS transfers no disk or bulge history and zeroes none
 *
 * SAGE26 moves the disrupted satellite's stars to the target's ICS and leaves the disk and
 * bulge histories of both galaxies as they were.
 */
int test_disruption_leaves_histories(void) {
  init_memory_system(0);
  set_parameters(0.3, 0, 0, 0);
  test_pre_timestep_add(CLOCK, PROCESSING_MODE_FULL_HALO);
  TEST_ASSERT(sage26rate_resolve_mergers_and_disruption_init() == 0, "init must succeed");
  struct Halo halos[2];
  struct GalaxyData gal[2];
  const struct Body central = CENTRAL(1.0f);
  const struct Body satellite = DISK_SAT(1.0f, 0.25f);
  place(&halos[0], &gal[0], 0, 100.0, 0.0f, &central);
  place(&halos[1], &gal[1], 1, 0.0, 1.0f, &satellite);
  seed_snapshot_histories(&gal[0], 1.0f);
  seed_snapshot_histories(&gal[1], 0.75f);
  const struct GalaxyData t0 = gal[0], s0 = gal[1];
  const int rc =
      sage26rate_resolve_mergers_and_disruption_disrupt(halos, 2, 1, 0, EVENT_TIME, NULL);
  cleanup_resolver();
  TEST_ASSERT(rc == 0 && halos[1].Type == 3, "the satellite is disrupted");
  TEST_ASSERT(gal[0].ICS > t0.ICS, "its stars reach the target's ICS");
  const struct GalaxyData *after[2] = {&gal[0], &gal[1]};
  const struct GalaxyData *before[2] = {&t0, &s0};
  for (int g = 0; g < 2; g++) {
    TEST_ASSERT(
        memcmp(after[g]->SFHMassDisk, before[g]->SFHMassDisk, sizeof(t0.SFHMassDisk)) == 0 &&
            memcmp(after[g]->SFHMassBulge, before[g]->SFHMassBulge, sizeof(t0.SFHMassBulge)) == 0 &&
            memcmp(after[g]->MHMetalsDisk, before[g]->MHMetalsDisk, sizeof(t0.MHMetalsDisk)) == 0 &&
            memcmp(after[g]->MHMetalsBulge, before[g]->MHMetalsBulge, sizeof(t0.MHMetalsBulge)) ==
                0,
        "no per-snapshot bin of the target or the satellite changes");
  }
  check_memory_leaks();
  return TEST_PASS;
}

int main(void) {
  initialize_error_handling(LOG_LEVEL_WARNING, NULL);

  printf("%s", BLUE);
  printf("============================================================\n");
  printf("Unit Test Suite: SAGE26 Merger and Disruption Resolver End State\n");
  printf("============================================================\n");
  printf("%s", NC);

  TEST_RUN(test_pass_selection);
  TEST_RUN(test_merger_split_and_transfer);
  TEST_RUN(test_mode3_bulge_radii);
  TEST_RUN(test_merger_hydrogen_phases);
  TEST_RUN(test_merger_hot_gas_routing);
  TEST_RUN(test_sf_prescription_refusals);
  TEST_RUN(test_merger_event_time_quasar_chain);
  TEST_RUN(test_merger_history_transfer_and_move);
  TEST_RUN(test_disruption_leaves_histories);

  TEST_SUMMARY();
  return TEST_RESULT();
}
