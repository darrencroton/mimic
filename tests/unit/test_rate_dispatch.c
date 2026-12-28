/**
 * @file    test_rate_dispatch.c
 * @brief   Unit tests for the rate phase through real dispatch (module_registry.c, rate_assembly.c)
 *
 * Validates, on hand-built FoF workspaces, hand-built probe modules and the
 * generated test-build modules:
 * - The startup rules of the rate phase, table-driven: process_rates mixed with
 *   another mode, in pre_timestep, post_timestep or post_snapshot, in a second
 *   phase, or listed twice; a slaved source whose master's module is not in the
 *   phase; a dependency cycle among totals (named); a transfer whose end has the
 *   wrong kind in the reservoir table; settings out of range (a rejection budget
 *   below 20 among them, while 20 is accepted); one observer declared twice; a
 *   changes_totals name the reservoir table does not hold (stale generated code).
 *   Each refusal comes from module_system_init() before any init(), naming the
 *   phase and the module, transfer or totals
 * - The cycle finder on its own, on graphs with and without a cycle
 * - The gather's domain: a negative, NaN or infinite reservoir or tracer at
 *   segment start is fatal, naming the row and the property
 * - The domain: with no central transfer and no central read, a galaxy's end
 *   state is bit-identical whatever the other rows hold; with a central reader
 *   it is not
 * - The central view: a module declaring reads_central gets the central's
 *   scratch copy at the trial state and makes the group one component; a module
 *   that does not gets NULL; test_rate_stripping makes the group one component
 * - Transfers out of the central (from_record: central): satellites and the
 *   central itself draining one central reservoir follow the closed form under
 *   both schemes, an internal transfer and a sink together, with the tracer,
 *   the slaved sources and the observer they carry; a demand that would empty the
 *   reservoir many times over leaves it non-negative; the declaration alone
 *   makes the group one component and gives the law no central view; the flux runs on
 *   the central's interval and the law on the evaluated row's clock; a sentinel
 *   central gives nothing
 * - The row mapping: in a group whose retired row comes ahead of a central that
 *   is not row 0, the central view and a transfer to the central reach the
 *   central, and the retired row is untouched
 * - The clocks: each row's law time over two substeps follows ctx->time + dT_r -
 *   (substep + tau) Delta_r at the four stages of the first step, and a unit
 *   source brings exactly dT_r over the substeps
 * - The first-snapshot sentinel: an all-sentinel group is unchanged and runs no
 *   law; a sentinel row beside a positive-Delta row sees the base time and
 *   receives nothing from its own source; a non-sentinel row with dT <= 0 is
 *   fatal, naming the row
 * - A rate law can neither emit an event nor create a record
 * - A law returning NaN is fatal, naming the module, its transfer and the cause;
 *   for a source into the central, and for a sink out of it, the message names
 *   the satellite row whose law returned it as well as the central's entry
 * - A tracer_bound failure names the module and transfer of the tracer's own
 *   source, the total, the tracer and the galaxy
 * - The failure file of a failed segment: written to the output directory before
 *   the run ends, holding the build's version and commit, the base time and
 *   redshift, the segment-start state, each row's Delta and the failing
 *   evaluation's coefficients as hexadecimal floats; a coefficient whose law had
 *   not run (a law returned non-zero mid-group) is marked not_evaluated
 * - The purity probe (check_purity): with it off no law is evaluated beyond the
 *   integrator's own; with it on every law is evaluated once more, in reversed
 *   canonical order, at a segment's first evaluation; a law whose coefficient
 *   changes between the two evaluations, or that writes its scratch row, is
 *   fatal naming the module and transfer, and runs to completion with the probe off
 * - A law reading an observer sees its segment-start value at every evaluation,
 *   and the written-back observer is its start plus the committed amounts
 * - A large per-galaxy workspace gives each row the end state it gets alone
 * - A row retired by a discrete phase after the rate phase leaves the next segment
 *   (the retiring probe declares the total its retirement removes the row's content from)
 * - A record test_fixture creates in pre_timestep joins the component at zero content
 * - The scratch is one tracked allocation, grown to its high water and released
 *   by module_system_cleanup()
 * - The scratch's memory limit: the capacity rule at, just below and just above
 *   the limit, growth capped there; through the assembly with a small limit, both
 *   reservations of a component are refused above it, naming the group, the bytes,
 *   the snapshot and the settings in force, with only the remedies that apply to
 *   them, before any memory is requested
 * - The discrete-phase ledger: with no rate phase its hook is never entered;
 *   with one, a full-halo unit's change is covered by a per-event consumer that
 *   declares the total and subscribes to that producer, and counted, but the
 *   same declaration does not cover an unrelated full-halo module, whose change
 *   is fatal naming it; the by-galaxy pass is one unit, covered by any by-galaxy
 *   module of the phase that declares the total. A total made infinite is fatal
 *   in the unit that made it, declared or not; a rearrangement between rows,
 *   and thousands of exchanges whose own rounding drifts the total by less than
 *   2^-40 of it, are not flagged; an undeclared relative change of 1e-9 is; a
 *   row retired while it holds content is an undeclared loss
 * - The step statistics: the recorded segments equal the (component, substep)
 *   pairs run, the law evaluations times the rows per component equal a
 *   counting law's calls, and each histogram's counts sum to the segments
 *
 * Fatal paths run in forked children (child_capture.h). Unit tests always run
 * against test-build generated code, so the fixture reservoir table and the
 * rate fixture modules are always compiled here.
 */

#include "framework/test_framework.h"
#include "framework/child_capture.h"
#include "core/fof_workspace.h"
#include "core/galaxy_pool.h"
#include "core/module_interface.h"
#include "core/module_registry.h"
#include "core/rate_assembly.h"
#include "core/rate_integrator.h"
#include "framework/test_phase_config.h"
#include "include/constants.h"
#include "include/globals.h"
#include "include/proto.h"
#include "include/types.h"
#include "include/generated/reservoir_table.h"
#include "util/error.h"
#include "util/memory.h"

#include <math.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#include "framework/core_test_fixtures.h"

/* Test statistics (required for TEST_RUN macro) */
static int passed = 0;
static int failed = 0;

/** The rate phase's name in every case */
#define RATE_PHASE "rates"

/** First UniqueGalaxyID of a hand-built workspace; row i has ID ROW_ID_BASE + i */
#define ROW_ID_BASE 1000

/** Most rows a hand-built workspace has */
#define MAX_ROWS 8

/** Law calls a probe records */
#define MAX_CALLS 200000

/* ==========================================================================
 * Probe state
 * ========================================================================== */

/** Calls of any probe init(); non-zero means an init() ran */
static int init_calls = 0;

static int probe_init(void) {
  init_calls++;
  return 0;
}
static int probe_cleanup(void) { return 0; }

/** Coefficients of the counting probe: a source into Cold, and a sink out of it */
static double feed_rate = 0.0;
static double drain_rate = 1.0;

/** One recorded law call */
struct LawCall {
  int row;                    /* UniqueGalaxyID - ROW_ID_BASE, or -1 for a created row */
  long long id;               /* the row's UniqueGalaxyID */
  double cold;                /* the row's trial RateFixtureCold */
  double hot;                 /* the row's trial RateFixtureHot */
  const struct Halo *halo;    /* the scratch row the law received */
  const struct Halo *central; /* RateContext.central */
  double central_cold;        /* the central view's RateFixtureCold, or NaN */
  long long central_id;       /* the central view's UniqueGalaxyID, or -1 */
  double time;                /* RateContext.time */
  int phase_mark;             /* discrete_phase_calls when the law ran */
};

static struct LawCall calls[MAX_CALLS];
static int num_calls = 0;

/** Calls of the full-halo probes; the counting law records it with every call */
static int discrete_phase_calls = 0;

/** The ledger producer's module_id, the one the ledger consumer's subscription names */
#define LEDGER_PRODUCER_ID 901

/** Mass the discrete-phase ledger probes add to the FoF central's Cold per call */
static double producer_adds = 0.0;
static double other_adds = 0.0;
static double galaxy_adds = 0.0;

/** Exchanges of the shuffling probe (ledger_shuffle_process()) */
static int shuffle_count = 0;
static double shuffle_amount = 0.0;

/** The central-draining probes' specific rates on the central's Hot, by the evaluated row */
static double central_drain[MAX_ROWS];
static double central_vent[MAX_ROWS];
/** Growth of the vent probe's rate per unit lookback time before the snapshot, by row */
static double central_vent_slope[MAX_ROWS];

/** What the draining probe's two slaved sources bring per unit of their masters' flux */
#define CREDIT_SELF 0.1
#define CREDIT_CENTRAL 0.05

/** Lookback time of every hand-built workspace's snapshot */
#define BASE_TIME 1.0

static void reset_probes(void) {
  num_calls = 0;
  memset(central_drain, 0, sizeof(central_drain));
  memset(central_vent, 0, sizeof(central_vent));
  memset(central_vent_slope, 0, sizeof(central_vent_slope));
  discrete_phase_calls = 0;
  feed_rate = 0.0;
  drain_rate = 1.0;
  producer_adds = 0.0;
  other_adds = 0.0;
  galaxy_adds = 0.0;
  shuffle_count = 0;
  shuffle_amount = 0.0;
}

static void record_call(const struct RateContext *ctx, const struct Halo *halo) {
  if (num_calls >= MAX_CALLS) {
    return;
  }
  struct LawCall *c = &calls[num_calls++];
  c->id = halo->UniqueGalaxyID;
  c->row = halo->UniqueGalaxyID >= ROW_ID_BASE ? (int)(halo->UniqueGalaxyID - ROW_ID_BASE) : -1;
  c->cold = halo->galaxy->RateFixtureCold;
  c->hot = halo->galaxy->RateFixtureHot;
  c->halo = halo;
  c->central = ctx->central;
  c->central_cold = ctx->central != NULL ? ctx->central->galaxy->RateFixtureCold : NAN;
  c->central_id = ctx->central != NULL ? ctx->central->UniqueGalaxyID : -1;
  c->time = ctx->time;
  c->phase_mark = discrete_phase_calls;
}

/** Clock law: a unit source into Cold, recording each call's RateContext.time */
static int clock_rates(const struct RateContext *ctx, const struct Halo *halo,
                       double *coefficients) {
  record_call(ctx, halo);
  coefficients[0] = 1.0;
  return 0;
}

/** Central-feeding law: Cold to the central's Cold at 0.5 / (1 + the central's Cold) */
static int central_feed_rates(const struct RateContext *ctx, const struct Halo *halo,
                              double *coefficients) {
  record_call(ctx, halo);
  if (ctx->central == NULL) {
    return 7;
  }
  coefficients[0] = 0.5 / (1.0 + ctx->central->galaxy->RateFixtureCold);
  return 0;
}

/** A unit source into the Cold tracer alone, so the tracer overtakes an empty parent */
static int spike_rates(const struct RateContext *ctx, const struct Halo *halo,
                       double *coefficients) {
  (void)ctx;
  (void)halo;
  coefficients[0] = 1.0;
  return 0;
}

/** Counting law: feed into Cold, and a drain whose coefficient grows with the content */
static int count_rates(const struct RateContext *ctx, const struct Halo *halo,
                       double *coefficients) {
  record_call(ctx, halo);
  coefficients[0] = feed_rate;
  coefficients[1] = drain_rate * (1.0 + halo->galaxy->RateFixtureCold);
  return 0;
}

/** Central-reading law: a drain out of Cold whose coefficient grows with the central's Cold */
static int central_reader_rates(const struct RateContext *ctx, const struct Halo *halo,
                                double *coefficients) {
  record_call(ctx, halo);
  if (ctx->central == NULL) {
    return 7;
  }
  coefficients[0] = 1.0 + ctx->central->galaxy->RateFixtureCold;
  return 0;
}

/** Row of a call's halo in the hand-built workspace */
static int row_of(const struct Halo *halo) { return (int)(halo->UniqueGalaxyID - ROW_ID_BASE); }

/** Drains the central's Hot at the row's two rates, with a slaved source on each transfer */
static int central_drain_rates(const struct RateContext *ctx, const struct Halo *halo,
                               double *coefficients) {
  record_call(ctx, halo);
  coefficients[0] = central_drain[row_of(halo)];
  coefficients[1] = central_vent[row_of(halo)];
  coefficients[2] = CREDIT_SELF;
  coefficients[3] = CREDIT_CENTRAL;
  return 0;
}

/** Vents the central's Hot at the row's rate, which may grow with the row's own lookback time */
static int central_vent_rates(const struct RateContext *ctx, const struct Halo *halo,
                              double *coefficients) {
  record_call(ctx, halo);
  const int row = row_of(halo);
  coefficients[0] = central_vent[row] + central_vent_slope[row] * (ctx->time - BASE_TIME);
  return 0;
}

static int nan_rates(const struct RateContext *ctx, const struct Halo *halo, double *coefficients) {
  (void)ctx;
  (void)halo;
  coefficients[0] = NAN;
  return 0;
}

/** Impure law: its coefficient depends on how many times it has been called */
static unsigned long impure_counter = 0;
static int impure_rates(const struct RateContext *ctx, const struct Halo *halo,
                        double *coefficients) {
  (void)ctx;
  (void)halo;
  coefficients[0] = 1.0 + 1.0e-3 * (double)(++impure_counter);
  return 0;
}

/** Scratch-writing law: a constant coefficient, and a write into the scratch galaxy it was given */
static int scratch_writer_rates(const struct RateContext *ctx, const struct Halo *halo,
                                double *coefficients) {
  (void)ctx;
  halo->galaxy->RateFixtureFormed += 1.0;
  coefficients[0] = 0.5;
  return 0;
}

/** Fails (returns 5) on a Type 1 row, else a small constant coefficient */
static int fail_on_satellite_rates(const struct RateContext *ctx, const struct Halo *halo,
                                   double *coefficients) {
  (void)ctx;
  if (halo->Type == 1) {
    return 5;
  }
  coefficients[0] = 0.1;
  return 0;
}

/** NaN on satellite rows only, for a source into the central */
static int nan_central_rates(const struct RateContext *ctx, const struct Halo *halo,
                             double *coefficients) {
  (void)ctx;
  coefficients[0] = (halo->Type == 0) ? 0.0 : NAN;
  return 0;
}

/** RateFixtureFormed as each observer_probe call saw it */
static double observed_formed[MAX_CALLS];
static int num_observed = 0;

/** Formation law that reads its own observer: Cold to Stars at 1 + Cold */
static int observer_rates(const struct RateContext *ctx, const struct Halo *halo,
                          double *coefficients) {
  (void)ctx;
  if (num_observed < MAX_CALLS) {
    observed_formed[num_observed++] = halo->galaxy->RateFixtureFormed;
  }
  coefficients[0] = 1.0 + halo->galaxy->RateFixtureCold;
  return 0;
}

/** The context a full-halo probe saw, kept for the rate laws that misuse it */
static struct ModuleContext *saved_context = NULL;
static int emit_result = 0;
static int create_result = 0;
static bool misuse_tried = false;

static int emit_rates(const struct RateContext *ctx, const struct Halo *halo,
                      double *coefficients) {
  (void)ctx;
  (void)halo;
  coefficients[0] = 0.0;
  if (!misuse_tried) {
    misuse_tried = true;
    emit_result = module_emit_event(saved_context, 1, 0, 0, 0.0, 0.0);
  }
  return 0;
}

static int create_rates(const struct RateContext *ctx, const struct Halo *halo,
                        double *coefficients) {
  (void)ctx;
  (void)halo;
  coefficients[0] = 0.0;
  if (!misuse_tried) {
    struct Halo *row = NULL;
    misuse_tried = true;
    create_result = module_create_record(saved_context, 0, &row);
  }
  return 0;
}

/** Rate law of the startup-rule probes; never reached */
static int idle_rates(const struct RateContext *ctx, const struct Halo *halo,
                      double *coefficients) {
  (void)ctx;
  (void)halo;
  (void)coefficients;
  return 0;
}

/** Full-halo probe: keeps the context, for the laws that misuse it */
static int saver_process(struct ModuleContext *ctx, struct Halo *halos, int ngal) {
  (void)halos;
  (void)ngal;
  saved_context = ctx;
  discrete_phase_calls++;
  return 0;
}

/** Row the retire probe retires on its first call */
#define RETIRED_ROW 2
static double retired_cold = 0.0;

/** Full-halo probe: retires RETIRED_ROW (Type 3) on its first call */
static int retire_process(struct ModuleContext *ctx, struct Halo *halos, int ngal) {
  (void)ctx;
  if (discrete_phase_calls == 0 && ngal > RETIRED_ROW) {
    halos[RETIRED_ROW].Type = 3;
    retired_cold = halos[RETIRED_ROW].galaxy->RateFixtureCold;
  }
  discrete_phase_calls++;
  return 0;
}

/** By-galaxy probe for the mixing rule; never reached */
static int fof_idle_process(struct ModuleContext *ctx, struct Halo *halos, int ngal) {
  (void)ctx;
  (void)halos;
  (void)ngal;
  return 0;
}

/* Discrete-phase ledger probes. Each adds its amount to the FoF central's Cold per call. */

static void add_to_central_cold(const struct ModuleContext *ctx, struct Halo *halos, double add) {
  if (add != 0.0) {
    halos[ctx->central_index].galaxy->RateFixtureCold += add;
  }
}

/** Full-halo producer: adds producer_adds; its consumer declares the mass total */
static int ledger_producer_process(struct ModuleContext *ctx, struct Halo *halos, int ngal) {
  (void)ngal;
  add_to_central_cold(ctx, halos, producer_adds);
  return 0;
}

/** Full-halo module that no declaration names: adds other_adds */
static int ledger_other_process(struct ModuleContext *ctx, struct Halo *halos, int ngal) {
  (void)ngal;
  add_to_central_cold(ctx, halos, other_adds);
  return 0;
}

/** Per-event consumer that declares the mass total; never called (nothing is emitted) */
static int ledger_consumer_process(struct ModuleContext *ctx, struct Halo *halos, int ngal) {
  (void)ctx;
  (void)halos;
  (void)ngal;
  return 0;
}

/** Full-halo module that declares nothing: moves shuffle_amount of Cold from the central to
 * workspace row 1, shuffle_count times, which conserves the total in exact arithmetic */
static int ledger_shuffle_process(struct ModuleContext *ctx, struct Halo *halos, int ngal) {
  (void)ngal;
  struct GalaxyData *central = halos[ctx->central_index].galaxy;
  struct GalaxyData *other = halos[1].galaxy;
  for (int k = 0; k < shuffle_count; k++) {
    central->RateFixtureCold -= shuffle_amount;
    other->RateFixtureCold += shuffle_amount;
  }
  return 0;
}

/** By-galaxy module that declares nothing: adds galaxy_adds to each galaxy's Cold */
static int ledger_galaxy_process(struct ModuleContext *ctx, struct Halo *halos, int ngal) {
  (void)ctx;
  (void)ngal;
  halos[0].galaxy->RateFixtureCold += galaxy_adds;
  return 0;
}

/* ==========================================================================
 * Probe modules
 * ========================================================================== */

static const enum ProcessingMode rates_modes[] = {PROCESSING_MODE_RATES};
static const enum ProcessingMode full_halo_modes[] = {PROCESSING_MODE_FULL_HALO};
static const enum ProcessingMode by_galaxy_modes[] = {PROCESSING_MODE_BY_GALAXY};
static const enum ProcessingMode per_event_modes[] = {PROCESSING_MODE_PER_EVENT};

/** The changes_totals of every probe that declares one */
static const char *const mass_total[] = {"rate_fixture_mass"};

/** A changes_totals name no reservoir table holds, as stale generated code would carry */
static const char *const stale_total[] = {"no_such_total"};

/** A transfer descriptor as the generator emits one, with both ends' records */
#define TRANSFER_BETWEEN(NAME, SLOT, GLOBAL, KIND, FROM, TO, DONOR, RECIPIENT, MASTER, SLAVED_TO)  \
  {.name = (NAME),                                                                                 \
   .coefficient_index = (SLOT),                                                                    \
   .global_index = (GLOBAL),                                                                       \
   .kind = (KIND),                                                                                 \
   .from = (FROM),                                                                                 \
   .to = (TO),                                                                                     \
   .from_record = (DONOR),                                                                         \
   .to_record = (RECIPIENT),                                                                       \
   .slaved_master = (MASTER),                                                                      \
   .slaved_to = (SLAVED_TO)}

/** A transfer out of the evaluated row's own record, or from external */
#define TRANSFER(NAME, SLOT, GLOBAL, KIND, FROM, TO, RECIPIENT, MASTER, SLAVED_TO)                 \
  TRANSFER_BETWEEN(NAME, SLOT, GLOBAL, KIND, FROM, TO, SELF, RECIPIENT, MASTER, SLAVED_TO)

#define EXTERNAL RATE_TRANSFER_EXTERNAL
#define SELF RATE_RECORD_SELF
#define CENTRAL RATE_RECORD_CENTRAL

static const struct RateTransfer count_transfers[] = {
    TRANSFER("feed", 0, 100, RATE_TRANSFER_SOURCE, EXTERNAL, RESERVOIR_INDEX_RateFixtureCold, SELF,
             -1, NULL),
    TRANSFER("drain", 1, 101, RATE_TRANSFER_SINK, RESERVOIR_INDEX_RateFixtureCold, EXTERNAL, SELF,
             -1, NULL),
};
static const struct RateTransfer central_reader_transfers[] = {
    TRANSFER("drain", 0, 110, RATE_TRANSFER_SINK, RESERVOIR_INDEX_RateFixtureCold, EXTERNAL, SELF,
             -1, NULL),
};
static const struct RateTransfer nan_transfers[] = {
    TRANSFER("poison", 0, 120, RATE_TRANSFER_SINK, RESERVOIR_INDEX_RateFixtureCold, EXTERNAL, SELF,
             -1, NULL),
};
static const struct RateTransfer impure_transfers[] = {
    TRANSFER("seep", 0, 190, RATE_TRANSFER_SINK, RESERVOIR_INDEX_RateFixtureCold, EXTERNAL, SELF,
             -1, NULL),
};
static const struct RateTransfer scratch_writer_transfers[] = {
    TRANSFER("scribble", 0, 191, RATE_TRANSFER_SINK, RESERVOIR_INDEX_RateFixtureCold, EXTERNAL,
             SELF, -1, NULL),
};
static const struct RateTransfer fail_on_satellite_transfers[] = {
    TRANSFER("boom", 0, 192, RATE_TRANSFER_SINK, RESERVOIR_INDEX_RateFixtureCold, EXTERNAL, SELF,
             -1, NULL),
};
static const struct RateTransfer misuse_transfers[] = {
    TRANSFER("noop", 0, 130, RATE_TRANSFER_SINK, RESERVOIR_INDEX_RateFixtureCold, EXTERNAL, SELF,
             -1, NULL),
};
/* An internal transfer whose donor is a tracer: the reservoir table refuses the kind. */
static const struct RateTransfer wrong_kind_transfers[] = {
    TRANSFER("leak", 0, 140, RATE_TRANSFER_INTERNAL, RESERVOIR_INDEX_RateFixtureHotTracer,
             RESERVOIR_INDEX_RateFixtureCold, SELF, -1, NULL),
};
/* An internal transfer from a reservoir into itself on the same record: it moves nothing. */
static const struct RateTransfer self_move_transfers[] = {
    TRANSFER("spin", 0, 175, RATE_TRANSFER_INTERNAL, RESERVOIR_INDEX_RateFixtureCold,
             RESERVOIR_INDEX_RateFixtureCold, SELF, -1, NULL),
};
/* The refused uses of a donor record: an unknown value, a source's, a reservoir of the central
 * into itself, and the central's reservoir into the evaluated row's. */
static const struct RateTransfer unknown_donor_transfers[] = {
    TRANSFER_BETWEEN("stray", 0, 194, RATE_TRANSFER_SINK, RESERVOIR_INDEX_RateFixtureHot, EXTERNAL,
                     (enum RateTransferRecord)7, SELF, -1, NULL),
};
static const struct RateTransfer source_donor_transfers[] = {
    TRANSFER_BETWEEN("gush", 0, 195, RATE_TRANSFER_SOURCE, EXTERNAL, RESERVOIR_INDEX_RateFixtureHot,
                     CENTRAL, SELF, -1, NULL),
};
static const struct RateTransfer central_self_move_transfers[] = {
    TRANSFER_BETWEEN("whirl", 0, 196, RATE_TRANSFER_INTERNAL, RESERVOIR_INDEX_RateFixtureHot,
                     RESERVOIR_INDEX_RateFixtureHot, CENTRAL, CENTRAL, -1, NULL),
};
static const struct RateTransfer central_to_row_transfers[] = {
    TRANSFER_BETWEEN("grab", 0, 197, RATE_TRANSFER_INTERNAL, RESERVOIR_INDEX_RateFixtureHot,
                     RESERVOIR_INDEX_RateFixtureCold, CENTRAL, SELF, -1, NULL),
};
static const struct RateTransfer master_transfers[] = {
    TRANSFER("form", 0, 150, RATE_TRANSFER_INTERNAL, RESERVOIR_INDEX_RateFixtureCold,
             RESERVOIR_INDEX_RateFixtureStars, SELF, -1, NULL),
};
static const struct RateTransfer slaved_transfers[] = {
    TRANSFER("enrich", 0, 151, RATE_TRANSFER_SLAVED_SOURCE, EXTERNAL,
             RESERVOIR_INDEX_RateFixtureColdTracer, SELF, 150, "master_probe.form"),
};
/* A slaved source into the mass total, mastered by a transfer out of the mass total. */
static const struct RateTransfer cycle_transfers[] = {
    TRANSFER("form", 0, 160, RATE_TRANSFER_INTERNAL, RESERVOIR_INDEX_RateFixtureCold,
             RESERVOIR_INDEX_RateFixtureStars, SELF, -1, NULL),
    TRANSFER("loop", 1, 161, RATE_TRANSFER_SLAVED_SOURCE, EXTERNAL, RESERVOIR_INDEX_RateFixtureHot,
             SELF, 160, "cycle_probe.form"),
};

#define RATE_MODULE(NAME, LAW, TABLE, READS_CENTRAL)                                               \
  {.name = (NAME),                                                                                 \
   .init = probe_init,                                                                             \
   .cleanup = probe_cleanup,                                                                       \
   .rates = (LAW),                                                                                 \
   .supported_processing_modes = rates_modes,                                                      \
   .num_supported_modes = 1,                                                                       \
   .rate_transfers = (TABLE),                                                                      \
   .num_rate_transfers = (int)(sizeof(TABLE) / sizeof((TABLE)[0])),                                \
   .reads_central = (READS_CENTRAL)}

static struct Module count_probe = RATE_MODULE("count_probe", count_rates, count_transfers, false);
static struct Module central_reader =
    RATE_MODULE("central_reader", central_reader_rates, central_reader_transfers, true);
static struct Module nan_probe = RATE_MODULE("nan_probe", nan_rates, nan_transfers, false);
static struct Module impure_probe =
    RATE_MODULE("impure_probe", impure_rates, impure_transfers, false);
static struct Module scratch_writer_probe =
    RATE_MODULE("scratch_writer_probe", scratch_writer_rates, scratch_writer_transfers, false);
/* Reads the central only to make the group one component, so its rows fail in sequence. */
static struct Module fail_on_satellite_probe = RATE_MODULE(
    "fail_on_satellite_probe", fail_on_satellite_rates, fail_on_satellite_transfers, true);
static struct Module emit_probe = RATE_MODULE("emit_probe", emit_rates, misuse_transfers, false);
static struct Module create_probe =
    RATE_MODULE("create_probe", create_rates, misuse_transfers, false);
static struct Module wrong_kind_probe =
    RATE_MODULE("wrong_kind_probe", idle_rates, wrong_kind_transfers, false);
static struct Module self_move_probe =
    RATE_MODULE("self_move_probe", idle_rates, self_move_transfers, false);
static struct Module unknown_donor_probe =
    RATE_MODULE("unknown_donor_probe", idle_rates, unknown_donor_transfers, false);
static struct Module source_donor_probe =
    RATE_MODULE("source_donor_probe", idle_rates, source_donor_transfers, false);
static struct Module central_self_move_probe =
    RATE_MODULE("central_self_move_probe", idle_rates, central_self_move_transfers, false);
static struct Module central_to_row_probe =
    RATE_MODULE("central_to_row_probe", idle_rates, central_to_row_transfers, false);
static struct Module master_probe =
    RATE_MODULE("master_probe", idle_rates, master_transfers, false);
static struct Module slaved_probe =
    RATE_MODULE("slaved_probe", idle_rates, slaved_transfers, false);
static struct Module cycle_probe = RATE_MODULE("cycle_probe", idle_rates, cycle_transfers, false);

/* A source into the central's Cold, evaluated on every row. */
static const struct RateTransfer nan_central_transfers[] = {
    TRANSFER("gift", 0, 180, RATE_TRANSFER_SOURCE, EXTERNAL, RESERVOIR_INDEX_RateFixtureCold,
             CENTRAL, -1, NULL),
};
static struct Module nan_central_probe =
    RATE_MODULE("nan_central_probe", nan_central_rates, nan_central_transfers, false);

/* A unit source into Cold; reads the central only to make the group one component. */
static const struct RateTransfer clock_transfers[] = {
    TRANSFER("tick", 0, 185, RATE_TRANSFER_SOURCE, EXTERNAL, RESERVOIR_INDEX_RateFixtureCold, SELF,
             -1, NULL),
};
static struct Module clock_probe = RATE_MODULE("clock_probe", clock_rates, clock_transfers, true);

/* Cold into the central's Cold, at a coefficient read from the central. */
static const struct RateTransfer central_feed_transfers[] = {
    TRANSFER("fall", 0, 186, RATE_TRANSFER_INTERNAL, RESERVOIR_INDEX_RateFixtureCold,
             RESERVOIR_INDEX_RateFixtureCold, CENTRAL, -1, NULL),
};
static struct Module central_feed_probe =
    RATE_MODULE("central_feed_probe", central_feed_rates, central_feed_transfers, true);

/* The central's Hot into its Cold and out of the system, evaluated on every row; a source
 * slaved to the first enters the evaluated row's Cold tracer, one slaved to the second the
 * central's Stars tracer; the first is observed. */
static const struct RateTransfer central_drain_transfers[] = {
    TRANSFER_BETWEEN("drain", 0, 200, RATE_TRANSFER_INTERNAL, RESERVOIR_INDEX_RateFixtureHot,
                     RESERVOIR_INDEX_RateFixtureCold, CENTRAL, CENTRAL, -1, NULL),
    TRANSFER_BETWEEN("vent", 1, 201, RATE_TRANSFER_SINK, RESERVOIR_INDEX_RateFixtureHot, EXTERNAL,
                     CENTRAL, SELF, -1, NULL),
    TRANSFER("credit_self", 2, 202, RATE_TRANSFER_SLAVED_SOURCE, EXTERNAL,
             RESERVOIR_INDEX_RateFixtureColdTracer, SELF, 200, "central_drain_probe.drain"),
    TRANSFER("credit_central", 3, 203, RATE_TRANSFER_SLAVED_SOURCE, EXTERNAL,
             RESERVOIR_INDEX_RateFixtureStarsTracer, CENTRAL, 201, "central_drain_probe.vent"),
};
static const struct RateObserver central_drain_observers[] = {
    {.property = RESERVOIR_INDEX_RateFixtureFormed, .transfer = 0},
};
static struct Module central_drain_probe = {.name = "central_drain_probe",
                                            .init = probe_init,
                                            .cleanup = probe_cleanup,
                                            .rates = central_drain_rates,
                                            .supported_processing_modes = rates_modes,
                                            .num_supported_modes = 1,
                                            .rate_transfers = central_drain_transfers,
                                            .num_rate_transfers = 4,
                                            .rate_observers = central_drain_observers,
                                            .num_rate_observers = 1};

/* A sink out of the central's Hot: from_record: central is all that couples the group. */
static const struct RateTransfer central_vent_transfers[] = {
    TRANSFER_BETWEEN("vent", 0, 205, RATE_TRANSFER_SINK, RESERVOIR_INDEX_RateFixtureHot, EXTERNAL,
                     CENTRAL, SELF, -1, NULL),
};
static struct Module central_vent_probe =
    RATE_MODULE("central_vent_probe", central_vent_rates, central_vent_transfers, false);

/* A source into the Cold tracer, the tracer's own. */
static const struct RateTransfer spike_transfers[] = {
    TRANSFER("spike", 0, 187, RATE_TRANSFER_SOURCE, EXTERNAL, RESERVOIR_INDEX_RateFixtureColdTracer,
             SELF, -1, NULL),
};
static struct Module tracer_spike_probe =
    RATE_MODULE("tracer_spike_probe", spike_rates, spike_transfers, false);

/* One (property, transfer) observer declared twice, as stale generated metadata could carry. */
static const struct RateTransfer twice_observer_transfers[] = {
    TRANSFER("form", 0, 188, RATE_TRANSFER_INTERNAL, RESERVOIR_INDEX_RateFixtureCold,
             RESERVOIR_INDEX_RateFixtureStars, SELF, -1, NULL),
};
static const struct RateObserver twice_observers[] = {
    {.property = RESERVOIR_INDEX_RateFixtureFormed, .transfer = 0},
    {.property = RESERVOIR_INDEX_RateFixtureFormed, .transfer = 0},
};
static struct Module twice_observer_probe = {.name = "twice_observer_probe",
                                             .init = probe_init,
                                             .cleanup = probe_cleanup,
                                             .rates = idle_rates,
                                             .supported_processing_modes = rates_modes,
                                             .num_supported_modes = 1,
                                             .rate_transfers = twice_observer_transfers,
                                             .num_rate_transfers = 1,
                                             .rate_observers = twice_observers,
                                             .num_rate_observers = 2};

/* Cold to Stars, observed into RateFixtureFormed. */
static const struct RateTransfer observer_transfers[] = {
    TRANSFER("form", 0, 170, RATE_TRANSFER_INTERNAL, RESERVOIR_INDEX_RateFixtureCold,
             RESERVOIR_INDEX_RateFixtureStars, SELF, -1, NULL),
};
static const struct RateObserver observer_observers[] = {
    {.property = RESERVOIR_INDEX_RateFixtureFormed, .transfer = 0},
};
static struct Module observer_probe = {.name = "observer_probe",
                                       .init = probe_init,
                                       .cleanup = probe_cleanup,
                                       .rates = observer_rates,
                                       .supported_processing_modes = rates_modes,
                                       .num_supported_modes = 1,
                                       .rate_transfers = observer_transfers,
                                       .num_rate_transfers = 1,
                                       .rate_observers = observer_observers,
                                       .num_rate_observers = 1};

static struct Module context_saver = {.name = "context_saver",
                                      .init = probe_init,
                                      .cleanup = probe_cleanup,
                                      .process = saver_process,
                                      .supported_processing_modes = full_halo_modes,
                                      .num_supported_modes = 1};
/* Retiring a row with content removes it from the active totals, so the probe declares it. */
static struct Module retire_probe = {.name = "retire_probe",
                                     .init = probe_init,
                                     .cleanup = probe_cleanup,
                                     .process = retire_process,
                                     .supported_processing_modes = full_halo_modes,
                                     .num_supported_modes = 1,
                                     .changes_totals = mass_total,
                                     .num_changes_totals = 1};
/* The same retirement with no declaration: the row's content leaves the totals undeclared. */
static struct Module retire_undeclared = {.name = "retire_undeclared",
                                          .init = probe_init,
                                          .cleanup = probe_cleanup,
                                          .process = retire_process,
                                          .supported_processing_modes = full_halo_modes,
                                          .num_supported_modes = 1};
static struct Module ledger_shuffler = {.name = "ledger_shuffler",
                                        .init = probe_init,
                                        .cleanup = probe_cleanup,
                                        .process = ledger_shuffle_process,
                                        .supported_processing_modes = full_halo_modes,
                                        .num_supported_modes = 1};
static struct Module fof_control = {.name = "fof_control",
                                    .init = probe_init,
                                    .cleanup = probe_cleanup,
                                    .process = fof_idle_process,
                                    .supported_processing_modes = by_galaxy_modes,
                                    .num_supported_modes = 1};

static const struct EventSubscription ledger_subscriptions[] = {
    {.producer_module_id = LEDGER_PRODUCER_ID,
     .event_id = 0,
     .event_name = "nudge",
     .producer_name = "ledger_producer"},
};
static struct Module ledger_producer = {.name = "ledger_producer",
                                        .init = probe_init,
                                        .cleanup = probe_cleanup,
                                        .process = ledger_producer_process,
                                        .supported_processing_modes = full_halo_modes,
                                        .num_supported_modes = 1,
                                        .module_id = LEDGER_PRODUCER_ID};
static struct Module ledger_consumer = {.name = "ledger_consumer",
                                        .init = probe_init,
                                        .cleanup = probe_cleanup,
                                        .process = ledger_consumer_process,
                                        .supported_processing_modes = per_event_modes,
                                        .num_supported_modes = 1,
                                        .subscriptions = ledger_subscriptions,
                                        .num_subscriptions = 1,
                                        .changes_totals = mass_total,
                                        .num_changes_totals = 1};
static struct Module ledger_other = {.name = "ledger_other",
                                     .init = probe_init,
                                     .cleanup = probe_cleanup,
                                     .process = ledger_other_process,
                                     .supported_processing_modes = full_halo_modes,
                                     .num_supported_modes = 1};
static struct Module ledger_galaxy = {.name = "ledger_galaxy",
                                      .init = probe_init,
                                      .cleanup = probe_cleanup,
                                      .process = ledger_galaxy_process,
                                      .supported_processing_modes = by_galaxy_modes,
                                      .num_supported_modes = 1};
/* A full-halo module whose changes_totals names a total the build does not have. */
static struct Module stale_declarer = {.name = "stale_declarer",
                                       .init = probe_init,
                                       .cleanup = probe_cleanup,
                                       .process = fof_idle_process,
                                       .supported_processing_modes = full_halo_modes,
                                       .num_supported_modes = 1,
                                       .changes_totals = stale_total,
                                       .num_changes_totals = 1};
/* A by-galaxy module that changes nothing but declares the mass total. */
static struct Module ledger_galaxy_declarer = {.name = "ledger_galaxy_declarer",
                                               .init = probe_init,
                                               .cleanup = probe_cleanup,
                                               .process = fof_idle_process,
                                               .supported_processing_modes = by_galaxy_modes,
                                               .num_supported_modes = 1,
                                               .changes_totals = mass_total,
                                               .num_changes_totals = 1};

/** @brief Register the generated modules and every probe, once per process */
static void ensure_probes_registered(void) {
  static bool registered = false;
  ensure_modules_registered();
  if (!registered) {
    struct Module *probes[] = {
        &count_probe,          &central_reader,         &nan_probe,
        &emit_probe,           &create_probe,           &wrong_kind_probe,
        &self_move_probe,      &master_probe,           &slaved_probe,
        &cycle_probe,          &context_saver,          &retire_probe,
        &fof_control,          &nan_central_probe,      &observer_probe,
        &impure_probe,         &scratch_writer_probe,   &fail_on_satellite_probe,
        &ledger_producer,      &ledger_consumer,        &ledger_other,
        &ledger_galaxy,        &ledger_galaxy_declarer, &stale_declarer,
        &clock_probe,          &central_feed_probe,     &tracer_spike_probe,
        &twice_observer_probe, &retire_undeclared,      &ledger_shuffler,
        &unknown_donor_probe,  &source_donor_probe,     &central_self_move_probe,
        &central_to_row_probe, &central_drain_probe,    &central_vent_probe};
    for (size_t i = 0; i < sizeof(probes) / sizeof(probes[0]); i++) {
      module_registry_add(probes[i]);
    }
    registered = true;
  }
}

/* ==========================================================================
 * Configuration, workspace and context
 * ========================================================================== */

/** @brief An empty configuration with the default rate settings and one substep */
static void reset_rate_config(void) {
  reset_config();
  MimicConfig.SubSteps = 1;
  MimicConfig.RateIntegration =
      (struct MimicRateIntegration){.scheme = RATE_SCHEME_EXPLICIT,
                                    .relative_tolerance = RATE_DEFAULT_RELATIVE_TOLERANCE,
                                    .absolute_tolerance = RATE_DEFAULT_ABSOLUTE_TOLERANCE,
                                    .max_steps_per_segment = RATE_DEFAULT_MAX_STEPS_PER_SEGMENT,
                                    .max_rejections_per_step = RATE_DEFAULT_MAX_REJECTIONS_PER_STEP,
                                    .check_purity = 0};
}

/** @brief Append one model parameter to the configuration */
static void add_param(const char *name, const char *value) {
  const int i = MimicConfig.NumModelParams++;
  snprintf(MimicConfig.ModelParams[i].param_name, MAX_STRING_LEN, "%s", name);
  snprintf(MimicConfig.ModelParams[i].value, MAX_STRING_LEN, "%s", value);
}

static struct FoFWorkspace workspace;
static struct GalaxyPool *pool = NULL;
static struct ModuleContext context;

/**
 * @brief   Build a FoF workspace: row 0 the Type 0 central, then the given satellites
 *
 * Row i has UniqueGalaxyID ROW_ID_BASE + i, HaloNr 10 + i, SnapNum 4 and
 * dT 0.5 + 0.25 i, a galaxy with every property at its default, and
 * RateFixtureCold = cold[i]. Every row's CentralHalo is 0, so row 0 may host
 * created records. The context is snapshot 5 at time 1, one substep.
 */
static void build_workspace(const int *types, const double *cold, int n) {
  memset(&workspace, 0, sizeof(workspace));
  pool = galaxy_pool_create(64);
  workspace.halos = mymalloc_cat((size_t)n * sizeof(struct Halo), MEM_HALOS);
  memset(workspace.halos, 0, (size_t)n * sizeof(struct Halo));
  workspace.count = n;
  workspace.capacity = n;
  workspace.pool = pool;
  workspace.identity = (struct RecordIdentitySpace){
      .unit = 0, .rows_per_unit = 1000, .fits = true, .units = 1, .driver = "vertical"};
  workspace.base_count = n;
  for (int i = 0; i < n; i++) {
    struct Halo *h = &workspace.halos[i];
    h->Type = types[i];
    h->HaloNr = 10 + i;
    h->UniqueGalaxyID = ROW_ID_BASE + i;
    h->CentralHalo = 0;
    h->SnapNum = 4;
    h->dT = 0.5 + 0.25 * i;
    h->Mvir = 10.0 + i;
    h->galaxy = galaxy_pool_alloc(pool);
    init_galaxy_defaults(h->galaxy);
    h->galaxy->RateFixtureCold = cold[i];
  }

  memset(&context, 0, sizeof(context));
  context.snapshot_number = 5;
  context.time = BASE_TIME;
  context.num_substeps = 1;
  context.central_index = 0;
  context.central_galaxy = &workspace.halos[0];
  context.params = &MimicConfig;
}

static void free_workspace(void) {
  fof_workspace_destroy(&workspace);
  if (pool != NULL) {
    galaxy_pool_destroy(pool);
    pool = NULL;
  }
}

/** @brief Run the configured pipeline once over the workspace */
static void run_pipeline(void) { execute_module_pipeline(&context, &workspace); }

/** @brief Release the module system, the workspace and the creation scratch */
static void release_case(void) {
  module_system_cleanup();
  module_release_record_creation_scratch();
  free_workspace();
}

/* ==========================================================================
 * Startup rules
 * ========================================================================== */

/** One refused configuration and the two fragments its diagnostic must carry */
struct RuleCase {
  const char *name;
  void (*configure)(void);
  const char *needle_a;
  const char *needle_b;
};

static void config_mixed(void) {
  test_phase_add(RATE_PHASE, "count_probe", PROCESSING_MODE_RATES);
  test_phase_add(RATE_PHASE, "fof_control", PROCESSING_MODE_BY_GALAXY);
}
static void config_pre_timestep(void) {
  test_pre_timestep_add("count_probe", PROCESSING_MODE_RATES);
}
static void config_post_timestep(void) {
  MimicConfig.post_timestep = mymalloc_cat(sizeof(struct PhaseModuleConfig), MEM_UTILITY);
  MimicConfig.post_timestep[0].module_name = strdup("count_probe");
  MimicConfig.post_timestep[0].processing_mode = PROCESSING_MODE_RATES;
  MimicConfig.post_timestep[0].resolved = NULL;
  MimicConfig.num_post_timestep = 1;
}
static void config_post_snapshot(void) {
  test_post_snapshot_add("count_probe", PROCESSING_MODE_RATES);
}
static void config_second_phase(void) {
  test_phase_add(RATE_PHASE, "count_probe", PROCESSING_MODE_RATES);
  test_phase_add("more_rates", "nan_probe", PROCESSING_MODE_RATES);
}
static void config_listed_twice(void) {
  test_phase_add(RATE_PHASE, "count_probe", PROCESSING_MODE_RATES);
  test_phase_add(RATE_PHASE, "count_probe", PROCESSING_MODE_RATES);
}
static void config_master_missing(void) {
  test_phase_add(RATE_PHASE, "slaved_probe", PROCESSING_MODE_RATES);
}
static void config_cycle(void) { test_phase_add(RATE_PHASE, "cycle_probe", PROCESSING_MODE_RATES); }
static void config_self_move(void) {
  test_phase_add(RATE_PHASE, "self_move_probe", PROCESSING_MODE_RATES);
}
static void config_unknown_donor(void) {
  test_phase_add(RATE_PHASE, "unknown_donor_probe", PROCESSING_MODE_RATES);
}
static void config_source_donor(void) {
  test_phase_add(RATE_PHASE, "source_donor_probe", PROCESSING_MODE_RATES);
}
static void config_central_self_move(void) {
  test_phase_add(RATE_PHASE, "central_self_move_probe", PROCESSING_MODE_RATES);
}
static void config_central_to_row(void) {
  test_phase_add(RATE_PHASE, "central_to_row_probe", PROCESSING_MODE_RATES);
}
static void config_wrong_kind(void) {
  test_phase_add(RATE_PHASE, "wrong_kind_probe", PROCESSING_MODE_RATES);
}
static void config_bad_tolerance(void) {
  test_phase_add(RATE_PHASE, "count_probe", PROCESSING_MODE_RATES);
  MimicConfig.RateIntegration.relative_tolerance = 0.0;
}
static void config_bad_purity(void) {
  test_phase_add(RATE_PHASE, "count_probe", PROCESSING_MODE_RATES);
  MimicConfig.RateIntegration.check_purity = 2;
}
static void config_small_rejection_budget(void) {
  test_phase_add(RATE_PHASE, "count_probe", PROCESSING_MODE_RATES);
  MimicConfig.RateIntegration.max_rejections_per_step = 19;
}
static void config_observer_twice(void) {
  test_phase_add(RATE_PHASE, "twice_observer_probe", PROCESSING_MODE_RATES);
}
static void config_unsupported(void) {
  test_phase_add(RATE_PHASE, "fof_control", PROCESSING_MODE_RATES);
}
static void config_stale_total(void) {
  test_phase_add(RATE_PHASE, "count_probe", PROCESSING_MODE_RATES);
  test_phase_add("stale_phase", "stale_declarer", PROCESSING_MODE_FULL_HALO);
}

static const struct RuleCase *current_rule = NULL;

/**
 * @brief   Child body: configure a valid FoF control phase and the case, then initialise
 *
 * Exits 1 only when module_system_init() refused the configuration before any
 * init() ran; any other outcome returns, so the child exits 0 and
 * expect_fatal() prints the captured diagnostics.
 */
static void rule_case_body(const char *unused) {
  (void)unused;
  ensure_probes_registered();
  reset_rate_config();
  init_calls = 0;
  /* A valid entry ahead of the case, so a premature init() would be visible. */
  test_phase_add("control_phase", "fof_control", PROCESSING_MODE_BY_GALAXY);
  current_rule->configure();

  if (module_system_init() != -1) {
    fprintf(stderr, "case accepted: %s\n", current_rule->name);
    return;
  }
  if (init_calls != 0) {
    fprintf(stderr, "case %s: a module init() ran before the refusal\n", current_rule->name);
    return;
  }
  module_system_cleanup();
  exit(1);
}

/**
 * @test    test_rate_phase_startup_rules
 * @brief   Every startup refusal of the rate phase fires before any init(), naming its subject
 */
int test_rate_phase_startup_rules(void) {
  static const struct RuleCase cases[] = {
      {"mixed modes", config_mixed, "Configuration error in phase '" RATE_PHASE "'",
       "mixes process_rates (module 'count_probe') with process_by_galaxy (module 'fof_control')"},
      {"pre_timestep", config_pre_timestep, "Configuration error in phase 'pre_timestep'",
       "Module 'count_probe' is configured with processing mode 'process_rates'"},
      {"post_timestep", config_post_timestep, "Configuration error in phase 'post_timestep'",
       "Module 'count_probe' is configured with processing mode 'process_rates'"},
      {"post_snapshot", config_post_snapshot, "Configuration error in phase 'post_snapshot'",
       "Module 'count_probe' is configured with processing mode 'process_rates'"},
      {"second rate phase", config_second_phase, "Configuration error in phase 'more_rates'",
       "A second rate phase: phase '" RATE_PHASE "' already runs process_rates"},
      {"listed twice", config_listed_twice, "Configuration error in phase '" RATE_PHASE "'",
       "Module 'count_probe' is listed more than once"},
      {"master not configured", config_master_missing,
       "Configuration error in phase '" RATE_PHASE "'",
       "Module 'slaved_probe' transfer 'enrich' is a slaved source of 'master_probe.form' (global "
       "index 150), whose module is not configured in this rate phase"},
      {"total cycle", config_cycle, "Configuration error in phase '" RATE_PHASE "'",
       "form a dependency cycle: 'rate_fixture_mass' -> 'rate_fixture_mass'"},
      {"wrong end kind", config_wrong_kind, "Configuration error in phase '" RATE_PHASE "'",
       "Module 'wrong_kind_probe' transfer 'leak' (internal) runs from 'RateFixtureHotTracer' (a "
       "tracer) to 'RateFixtureCold' (a reservoir)"},
      {"transfer into itself", config_self_move, "Configuration error in phase '" RATE_PHASE "'",
       "Module 'self_move_probe' transfer 'spin' (internal) runs from 'RateFixtureCold' (a "
       "reservoir) into itself on the same record and moves nothing"},
      {"unknown donor record", config_unknown_donor,
       "Configuration error in phase '" RATE_PHASE "'",
       "Module 'unknown_donor_probe' transfer 'stray' (sink) has an unknown donor record value 7"},
      {"a source from the central's record", config_source_donor,
       "Configuration error in phase '" RATE_PHASE "'",
       "Module 'source_donor_probe' transfer 'gush' (source) takes from external on the central's "
       "record; a source has no donor record"},
      {"the central's reservoir into itself", config_central_self_move,
       "Configuration error in phase '" RATE_PHASE "'",
       "Module 'central_self_move_probe' transfer 'whirl' (internal) runs from 'RateFixtureHot' (a "
       "reservoir) into itself on the same record and moves nothing"},
      {"the central into the evaluated row", config_central_to_row,
       "Configuration error in phase '" RATE_PHASE "'",
       "Module 'central_to_row_probe' transfer 'grab' (internal) runs from the central's "
       "'RateFixtureHot' (a reservoir) to the evaluated row's 'RateFixtureCold' (a reservoir)"},
      {"tolerance out of range", config_bad_tolerance,
       "Configuration error in phase '" RATE_PHASE "'", "tolerances (relative 0, absolute"},
      {"check_purity out of range", config_bad_purity,
       "Configuration error in phase '" RATE_PHASE "'",
       "modules.rate_integration.check_purity has value 2"},
      {"rejection budget below the minimum", config_small_rejection_budget,
       "Configuration error in phase '" RATE_PHASE "'",
       "modules.rate_integration.max_rejections_per_step has value 19; it must be at least 20"},
      {"observer declared twice", config_observer_twice,
       "Configuration error in phase '" RATE_PHASE "'",
       "Module 'twice_observer_probe' declares the observer 'RateFixtureFormed' of transfer "
       "'form' more than once"},
      {"mode not supported", config_unsupported, "Configuration error in phase '" RATE_PHASE "'",
       "Module 'fof_control' does not support processing mode 'process_rates'"},
      {"changes_totals name not in the reservoir table", config_stale_total,
       "Configuration error in phase 'stale_phase'",
       "Module 'stale_declarer' declares changes_totals 'no_such_total', which is not a conserved "
       "total of this build's reservoir table"},
  };

  for (size_t i = 0; i < sizeof(cases) / sizeof(cases[0]); i++) {
    current_rule = &cases[i];
    const int ok =
        expect_fatal(cases[i].name, rule_case_body, cases[i].needle_a, cases[i].needle_b);
    if (ok != 1) {
      fprintf(stderr, "  rule case: %s\n", cases[i].name);
    }
    TEST_ASSERT_EQUAL(ok, 1, "the rate phase rule refuses before any init(), naming its subject");
  }
  return TEST_PASS;
}

/** @brief Child body: the master's module configured with its slaved source initialises */
static void master_present_body(const char *unused) {
  (void)unused;
  ensure_probes_registered();
  reset_rate_config();
  test_phase_add(RATE_PHASE, "slaved_probe", PROCESSING_MODE_RATES);
  test_phase_add(RATE_PHASE, "master_probe", PROCESSING_MODE_RATES);
  if (module_system_init() != 0) {
    exit(2);
  }
  module_system_cleanup();
}

/** @brief Child body: a rejection budget of exactly 20 initialises */
static void budget_at_minimum_body(const char *unused) {
  (void)unused;
  ensure_probes_registered();
  reset_rate_config();
  MimicConfig.RateIntegration.max_rejections_per_step = 20;
  test_phase_add(RATE_PHASE, "count_probe", PROCESSING_MODE_RATES);
  if (module_system_init() != 0) {
    exit(2);
  }
  module_system_cleanup();
}

/**
 * @test    test_refused_settings_accepted_at_their_limits
 * @brief   The refused configurations initialise at their limits
 *
 * A slaved source initialises once its master's module is in the phase, and a
 * rejection budget of 20, the smallest accepted, initialises.
 */
int test_refused_settings_accepted_at_their_limits(void) {
  TEST_ASSERT_EQUAL(expect_success(NULL, master_present_body), 1,
                    "a slaved source and its master's module in one rate phase initialise");
  TEST_ASSERT_EQUAL(expect_success(NULL, budget_at_minimum_body), 1,
                    "a rejection budget of 20 initialises");
  return TEST_PASS;
}

/**
 * @test    test_total_cycle_finder
 * @brief   The cycle finder names a cycle in dependency order, and finds none in a DAG
 */
int test_total_cycle_finder(void) {
  /* ===== A three-total cycle: 0 -> 1 -> 2 -> 0, plus 3 -> 0 off the cycle ===== */
  int depends[16] = {0};
  int cycle[5] = {0};
  depends[0 * 4 + 1] = 1;
  depends[1 * 4 + 2] = 1;
  depends[2 * 4 + 0] = 1;
  depends[3 * 4 + 0] = 1;
  TEST_ASSERT_EQUAL(rate_assembly_find_total_cycle(4, depends, cycle), 4,
                    "the cycle's three totals, its first repeated");
  TEST_ASSERT(cycle[0] == 0 && cycle[1] == 1 && cycle[2] == 2 && cycle[3] == 0,
              "the cycle is named in dependency order");

  /* ===== Acyclic: 0 -> 1 -> 2, 0 -> 2 ===== */
  memset(depends, 0, sizeof(depends));
  depends[0 * 4 + 1] = 1;
  depends[1 * 4 + 2] = 1;
  depends[0 * 4 + 2] = 1;
  TEST_ASSERT_EQUAL(rate_assembly_find_total_cycle(4, depends, cycle), 0, "no cycle in a DAG");

  /* ===== A self-dependency ===== */
  memset(depends, 0, sizeof(depends));
  depends[3 * 4 + 3] = 1;
  TEST_ASSERT_EQUAL(rate_assembly_find_total_cycle(4, depends, cycle), 2,
                    "a total depending on itself is a cycle");
  TEST_ASSERT(cycle[0] == 3 && cycle[1] == 3, "the self-dependent total, repeated");
  return TEST_PASS;
}

/* ==========================================================================
 * The gather's domain
 * ========================================================================== */

/** One out-of-domain start entry: its row, property and value */
struct DomainCase {
  const char *name;
  int row;
  const char *property;
  double value;
};

static const struct DomainCase domain_cases[] = {
    {"negative reservoir", 1, "RateFixtureCold", -1.0e-20},
    {"NaN reservoir", 0, "RateFixtureHot", NAN},
    {"infinite tracer", 1, "RateFixtureColdTracer", INFINITY},
};

/** @brief Child body: domain case @p arg ("0", "1", ...) reaches the rate phase */
static void domain_body(const char *arg) {
  static const int types[2] = {0, 1};
  static const double cold[2] = {1.0, 0.5};
  const struct DomainCase *c = &domain_cases[atoi(arg)];
  ensure_probes_registered();
  reset_rate_config();
  reset_probes();
  test_phase_add(RATE_PHASE, "count_probe", PROCESSING_MODE_RATES);
  if (module_system_init() != 0) {
    return;
  }
  build_workspace(types, cold, 2);
  struct GalaxyData *g = workspace.halos[c->row].galaxy;
  if (strcmp(c->property, "RateFixtureCold") == 0) {
    g->RateFixtureCold = c->value;
  } else if (strcmp(c->property, "RateFixtureHot") == 0) {
    g->RateFixtureHot = c->value;
  } else {
    g->RateFixtureColdTracer = c->value;
  }
  run_pipeline();
}

/**
 * @test    test_gather_refuses_out_of_domain_start
 * @brief   A negative, NaN or infinite entry at segment start ends the run, naming it
 *
 * Each case leaves one reservoir or tracer of one row outside the domain before
 * the rate phase; the run ends naming the row, its UniqueGalaxyID, the
 * property and the value (formatted here with %.17g), and saying where the
 * value came from.
 */
int test_gather_refuses_out_of_domain_start(void) {
  for (size_t i = 0; i < sizeof(domain_cases) / sizeof(domain_cases[0]); i++) {
    const struct DomainCase *c = &domain_cases[i];
    char arg[8];
    char needle[256];
    snprintf(arg, sizeof(arg), "%zu", i);
    snprintf(needle, sizeof(needle),
             "workspace row %d (UniqueGalaxyID %d, Type %d) enters the rate segment with %s = "
             "%.17g",
             c->row, ROW_ID_BASE + c->row, c->row == 0 ? 0 : 1, c->property, c->value);
    const int ok = expect_fatal(arg, domain_body, needle,
                                "The value was left before the segment, by a discrete phase or by "
                                "initialisation");
    if (ok != 1) {
      fprintf(stderr, "  domain case: %s\n", c->name);
    }
    TEST_ASSERT_EQUAL(ok, 1, "an out-of-domain start entry is fatal, naming row and property");
  }
  return TEST_PASS;
}

/* ==========================================================================
 * Domain and central view
 * ========================================================================== */

/**
 * @brief   Integrate a three-row group once and return row 1's end Cold
 *
 * @param   module  The rate module configured alone in the rate phase
 * @param   cold    Each row's start Cold (row 1 always 0.5)
 */
static double row_one_end_cold(const char *module, const double cold[3]) {
  static const int types[3] = {0, 1, 2};
  reset_rate_config();
  reset_probes();
  feed_rate = 0.3;
  test_phase_add(RATE_PHASE, module, PROCESSING_MODE_RATES);
  if (module_system_init() != 0) {
    return NAN;
  }
  build_workspace(types, cold, 3);
  workspace.halos[0].galaxy->RateFixtureHot = cold[0] * 3.0; /* other rows' other content */
  workspace.halos[2].galaxy->RateFixtureStars = cold[2] + 1.0;
  run_pipeline();
  const double end = workspace.halos[1].galaxy->RateFixtureCold;
  release_case();
  return end;
}

/**
 * @test    test_per_galaxy_domain_isolates_rows
 * @brief   With no central transfer or read, a row's end state ignores every other row
 *
 * The same row 1 is integrated in two groups whose other rows, the central
 * included, differ; its end state is bit-identical. With a module that reads
 * the central the group is one component and the two end states differ, which
 * shows the comparison would see a coupling.
 */
int test_per_galaxy_domain_isolates_rows(void) {
  const double group_a[3] = {1.0, 0.5, 2.0};
  const double group_b[3] = {7.0, 0.5, 0.01};

  const double a = row_one_end_cold("count_probe", group_a);
  const double b = row_one_end_cold("count_probe", group_b);
  TEST_ASSERT(isfinite(a) && a != 0.5, "row 1 was integrated");
  TEST_ASSERT(memcmp(&a, &b, sizeof(double)) == 0,
              "row 1's end state is bit-identical whatever the other rows hold");

  const double coupled_a = row_one_end_cold("central_reader", group_a);
  const double coupled_b = row_one_end_cold("central_reader", group_b);
  TEST_ASSERT(isfinite(coupled_a) && isfinite(coupled_b), "the coupled group integrates");
  TEST_ASSERT(coupled_a != coupled_b, "a central reader couples row 1 to the central");
  return TEST_PASS;
}

/** @brief Whether the recorded calls cycle through rows 0..n-1 in order, one group per evaluation
 */
static bool calls_interleave_rows(int module_calls_per_row, int n) {
  const int block = module_calls_per_row * n;
  if (num_calls == 0 || num_calls % block != 0) {
    return false;
  }
  for (int i = 0; i < num_calls; i++) {
    if (calls[i].row != (i % block) / module_calls_per_row) {
      return false;
    }
  }
  return true;
}

/**
 * @test    test_central_view
 * @brief   A reads_central law sees the central's scratch at the trial state; others see NULL
 *
 * central_reader (declares reads_central) and count_probe (does not) run
 * together on a three-row group. Every count_probe call gets a NULL central.
 * Every central_reader call gets the same scratch copy of the central, which
 * is the row the central's own laws receive (not the committed workspace
 * row), holding the trial Cold the central's own laws see in the same
 * evaluation, and that value moves during the segment. The calls cycle
 * through all rows at every evaluation: one component.
 */
int test_central_view(void) {
  static const int types[3] = {0, 1, 2};
  static const double cold[3] = {2.0, 0.5, 1.0};
  reset_rate_config();
  reset_probes();
  test_phase_add(RATE_PHASE, "count_probe", PROCESSING_MODE_RATES);
  test_phase_add(RATE_PHASE, "central_reader", PROCESSING_MODE_RATES);
  TEST_ASSERT_EQUAL(module_system_init(), 0, "the phase initialises");
  build_workspace(types, cold, 3);
  run_pipeline();

  /* Laws run per row by module name: central_reader, then count_probe. */
  TEST_ASSERT(calls_interleave_rows(2, 3), "every evaluation covers all three rows: one component");
  bool central_moved = false;
  bool all_ok = true;
  for (int i = 0; i + 5 < num_calls; i += 6) {
    const struct LawCall *central_own = &calls[i]; /* central_reader on row 0 */
    for (int k = 0; k < 6; k++) {
      const struct LawCall *c = &calls[i + k];
      if (k % 2 == 1) {
        all_ok &= (c->central == NULL); /* count_probe */
        continue;
      }
      all_ok &= (c->central == central_own->halo);
      all_ok &= (c->central_cold == central_own->cold);
    }
    central_moved |= (central_own->cold != cold[0]);
  }
  TEST_ASSERT(all_ok, "the declaring law sees the central's own scratch row at the same trial "
                      "state, and the other law sees NULL");
  TEST_ASSERT(calls[0].central != &workspace.halos[0], "the central view is not the workspace row");
  TEST_ASSERT(central_moved, "the central view holds trial states, not only the segment start");
  release_case();
  return TEST_PASS;
}

/**
 * @test    test_stripping_couples_the_group
 * @brief   With test_rate_stripping configured, the whole group is one component
 *
 * count_probe alone integrates each row on its own, so its calls run row by
 * row; with test_rate_stripping (to_record: central) beside it, every
 * evaluation covers all rows.
 */
int test_stripping_couples_the_group(void) {
  static const int types[3] = {0, 1, 2};
  static const double cold[3] = {2.0, 0.5, 1.0};

  reset_rate_config();
  reset_probes();
  test_phase_add(RATE_PHASE, "count_probe", PROCESSING_MODE_RATES);
  TEST_ASSERT_EQUAL(module_system_init(), 0, "count_probe alone initialises");
  build_workspace(types, cold, 3);
  run_pipeline();
  TEST_ASSERT(!calls_interleave_rows(1, 3), "alone, each row is its own component");
  release_case();

  reset_rate_config();
  reset_probes();
  add_param("TestRateStrippingRate", "2.0");
  add_param("TestRateStrippingEjectionRate", "0.5");
  add_param("TestRateStrippingCentralDrainRate", "0");
  test_phase_add(RATE_PHASE, "count_probe", PROCESSING_MODE_RATES);
  test_phase_add(RATE_PHASE, "test_rate_stripping", PROCESSING_MODE_RATES);
  TEST_ASSERT_EQUAL(module_system_init(), 0, "with test_rate_stripping the phase initialises");
  build_workspace(types, cold, 3);
  for (int i = 0; i < 3; i++) {
    workspace.halos[i].galaxy->RateFixtureHot = 1.0 + i;
  }
  run_pipeline();
  TEST_ASSERT(calls_interleave_rows(1, 3), "with test_rate_stripping the group is one component");
  TEST_ASSERT(workspace.halos[0].galaxy->RateFixtureHot > 1.0,
              "the central received the satellites' stripped Hot");
  release_case();
  return TEST_PASS;
}

/**
 * @test    test_row_mapping_with_retired_row_ahead_of_central
 * @brief   A whole-group component maps its rows to the right workspace rows
 *
 * Workspace rows: 0 retired (Type 3, holding content), 1 a satellite, 2 the
 * central (not row 0), 3 a satellite. central_feed_probe reads the central and
 * moves each row's Cold into the central's. Every law call's central view is
 * workspace row 2's galaxy, no law runs for row 0 and its galaxy is bitwise
 * unchanged, the satellites lose Cold to the central, and the active rows'
 * Cold total closes to rounding (the transfer is internal).
 */
int test_row_mapping_with_retired_row_ahead_of_central(void) {
  static const int types[4] = {3, 1, 0, 1};
  static const double cold[4] = {5.0, 1.0, 2.0, 0.5};
  reset_rate_config();
  reset_probes();
  test_phase_add(RATE_PHASE, "central_feed_probe", PROCESSING_MODE_RATES);
  TEST_ASSERT_EQUAL(module_system_init(), 0, "the phase initialises");
  build_workspace(types, cold, 4);
  context.central_index = 2;
  context.central_galaxy = &workspace.halos[2];
  const struct GalaxyData retired_before = *workspace.halos[0].galaxy;
  run_pipeline();

  bool central_view_right = num_calls > 0;
  int retired_calls = 0;
  for (int i = 0; i < num_calls; i++) {
    central_view_right &= (calls[i].central_id == ROW_ID_BASE + 2);
    retired_calls += (calls[i].row == 0);
  }
  TEST_ASSERT(central_view_right, "every law sees workspace row 2's galaxy as the central");
  TEST_ASSERT_EQUAL(retired_calls, 0, "no law runs for the retired row");
  TEST_ASSERT(memcmp(&retired_before, workspace.halos[0].galaxy, sizeof(struct GalaxyData)) == 0,
              "the retired row's galaxy is bitwise unchanged");

  const double sat_a = workspace.halos[1].galaxy->RateFixtureCold;
  const double central = workspace.halos[2].galaxy->RateFixtureCold;
  const double sat_b = workspace.halos[3].galaxy->RateFixtureCold;
  TEST_ASSERT(sat_a < cold[1] && sat_b < cold[3] && central > cold[2],
              "the satellites' Cold went to the central's");
  /* Internal transfers conserve the total to rounding: a few units of 2^-53 of it per step. */
  const double start_total = cold[1] + cold[2] + cold[3];
  const double end_total = sat_a + central + sat_b;
  TEST_ASSERT(fabs(end_total - start_total) <= 1.0e3 * 0x1p-53 * start_total,
              "the active rows' Cold total closes");
  release_case();
  return TEST_PASS;
}

/* ==========================================================================
 * Transfers out of the central
 * ========================================================================== */

/** The draining group: a retired row ahead of a central that is not row 0, and three satellites */
#define DRAIN_ROWS 5
#define DRAIN_CENTRAL 2
static const int drain_types[DRAIN_ROWS] = {1, 3, 0, 1, 2};

/** The relative tolerance of the draining cases; the absolute one is negligible beside it */
#define DRAIN_RTOL 1.0e-6
#define DRAIN_ATOL 1.0e-13

/**
 * @brief   Run central_drain_probe once over the draining group under @p scheme
 *
 * Fills @p before with each row's start galaxy. The central holds Hot 4, Cold
 * 0.5 and Stars 10 with tracers 1, 0.1 and 0.2, and every satellite Hot 0.7
 * and Cold 5, ample parents for the slaved sources. The central's dT is 0.8
 * and every other row's differs from it. The caller sets the probe's rates.
 */
static int run_central_drain(int scheme, struct GalaxyData before[DRAIN_ROWS]) {
  static const double cold[DRAIN_ROWS] = {5.0, 5.0, 0.5, 5.0, 5.0};
  reset_rate_config();
  MimicConfig.RateIntegration.scheme = scheme;
  MimicConfig.RateIntegration.relative_tolerance = DRAIN_RTOL;
  MimicConfig.RateIntegration.absolute_tolerance = DRAIN_ATOL;
  test_phase_add(RATE_PHASE, "central_drain_probe", PROCESSING_MODE_RATES);
  if (module_system_init() != 0) {
    return -1;
  }
  build_workspace(drain_types, cold, DRAIN_ROWS);
  context.central_index = DRAIN_CENTRAL;
  context.central_galaxy = &workspace.halos[DRAIN_CENTRAL];
  workspace.halos[DRAIN_CENTRAL].dT = 0.8;
  for (int i = 0; i < DRAIN_ROWS; i++) {
    workspace.halos[i].galaxy->RateFixtureHot = 0.7;
    workspace.halos[i].galaxy->RateFixtureHotTracer = 0.3;
  }
  struct GalaxyData *c = workspace.halos[DRAIN_CENTRAL].galaxy;
  c->RateFixtureHot = 4.0;
  c->RateFixtureHotTracer = 1.0;
  c->RateFixtureColdTracer = 0.1;
  c->RateFixtureStars = 10.0;
  c->RateFixtureStarsTracer = 0.2;
  for (int i = 0; i < DRAIN_ROWS; i++) {
    before[i] = *workspace.halos[i].galaxy;
  }
  run_pipeline();
  return 0;
}

/** @brief Whether @p got is within @p tolerance of @p want, printing both when it is not */
static bool near(const char *what, int row, double got, double want, double tolerance) {
  if (fabs(got - want) <= tolerance) {
    return true;
  }
  fprintf(stderr, "  %s on row %d: %.17g, expected %.17g to %.3g\n", what, row, got, want,
          tolerance);
  return false;
}

/**
 * @brief   Check the closed form of the draining group under one scheme
 *
 * Row r's law drains the central's Hot at the constant rate a_r into its Cold
 * and vents it at b_r, the central's own row included. With K the sum of every
 * a_r + b_r and D the central's dT, whatever the other rows' dT,
 *
 *   Hot(D) = Hot(0) exp(-K D), and the moved mass M = Hot(0) - Hot(D) splits in
 *   the ratio of the rates: a_r M / K to row r's drain, b_r M / K to its vent.
 *
 * The Hot tracer falls by the same factor and follows the drain into the Cold
 * tracer. credit_self brings row r's Cold tracer CREDIT_SELF a_r M / K,
 * credit_central the central's Stars tracer CREDIT_CENTRAL times the whole vent, and
 * the observer on row r gains a_r M / K.
 *
 * Error of Hot(D), which every other quantity carries times a factor below 1:
 * - explicit: each accepted step's error is at most its weight, DRAIN_RTOL Hot
 *   (the third-order solution's error is below the estimate's), and errors
 *   shrink as the reservoir drains, so N steps give at most N DRAIN_RTOL Hot(0);
 * - implicit: one step of length h multiplies Hot by 1 / (1 + h K), which is
 *   exp(-h K) (1 + (h K)^2 / 2) to leading order, and the control holds (h K)^2 / 2
 *   to DRAIN_RTOL, so h K <= sqrt(2 DRAIN_RTOL) and the K D / (h K) steps give a
 *   relative error of at most K D sqrt(DRAIN_RTOL / 2): first order, and far
 *   above the tolerance. The bound carries 5% for the higher orders.
 */
static int check_drain_closed_form(int scheme) {
  static const double a[DRAIN_ROWS] = {0.9, 0.0, 0.4, 0.3, 0.2};
  static const double b[DRAIN_ROWS] = {0.1, 0.0, 0.25, 0.35, 0.05};
  struct GalaxyData before[DRAIN_ROWS];
  reset_probes();
  double sum_a = 0.0;
  double sum_b = 0.0;
  for (int i = 0; i < DRAIN_ROWS; i++) {
    central_drain[i] = a[i];
    central_vent[i] = b[i];
    sum_a += a[i];
    sum_b += b[i];
  }
  TEST_ASSERT_EQUAL(run_central_drain(scheme, before), 0, "the draining phase initialises");

  const struct GalaxyData *start = &before[DRAIN_CENTRAL];
  const struct GalaxyData *end = workspace.halos[DRAIN_CENTRAL].galaxy;
  const double k = sum_a + sum_b;
  const double depth = k * workspace.halos[DRAIN_CENTRAL].dT;
  const double kept = exp(-depth);
  const double hot0 = start->RateFixtureHot;
  const double steps = (double)module_rate_statistics()->counts.accepted_steps;
  const double bound = scheme == RATE_SCHEME_IMPLICIT
                           ? 1.05 * depth * sqrt(0.5 * DRAIN_RTOL) * hot0 * kept
                           : steps * DRAIN_RTOL * hot0;
  printf("  %s: Hot error %.3g, bound %.3g, %g step(s)\n", rate_assembly_scheme_name(scheme),
         fabs(end->RateFixtureHot - hot0 * kept), bound, steps);
  TEST_ASSERT(bound < 1.0e-3 * hot0, "the bound separates the solution from any wrong donor's");

  const double moved = hot0 * (1.0 - kept);
  const double drained_tracer = start->RateFixtureHotTracer * (1.0 - kept) * sum_a / k;
  bool ok = near("Hot", DRAIN_CENTRAL, end->RateFixtureHot, hot0 * kept, bound);
  ok &= near("Cold", DRAIN_CENTRAL, end->RateFixtureCold,
             start->RateFixtureCold + sum_a / k * moved, bound);
  ok &= near("Hot tracer", DRAIN_CENTRAL, end->RateFixtureHotTracer,
             start->RateFixtureHotTracer * kept, bound);
  ok &= near("Stars tracer", DRAIN_CENTRAL, end->RateFixtureStarsTracer,
             start->RateFixtureStarsTracer + CREDIT_CENTRAL * sum_b / k * moved, bound);
  TEST_ASSERT(ok, "the central follows the closed form");

  double observed = 0.0;
  for (int i = 0; i < DRAIN_ROWS; i++) {
    const struct GalaxyData *g = workspace.halos[i].galaxy;
    const double share = a[i] / k * moved;
    ok &= near("Observer", i, g->RateFixtureFormed, share, bound);
    ok &= near("Cold tracer", i, g->RateFixtureColdTracer,
               before[i].RateFixtureColdTracer + CREDIT_SELF * share +
                   (i == DRAIN_CENTRAL ? drained_tracer : 0.0),
               bound);
    ok &= i == DRAIN_CENTRAL || (g->RateFixtureHot == before[i].RateFixtureHot &&
                                 g->RateFixtureHotTracer == before[i].RateFixtureHotTracer &&
                                 g->RateFixtureCold == before[i].RateFixtureCold);
    observed += g->RateFixtureFormed;
  }
  TEST_ASSERT(ok, "each row records its own share, and no satellite's reservoir moves");

  /* What the scheme's error cannot excuse: the bookkeeping, exact to the rounding of the steps. */
  const double rounding = 64.0 * 0x1p-53 * steps;
  const double vented =
      (end->RateFixtureStarsTracer - start->RateFixtureStarsTracer) / CREDIT_CENTRAL;
  ok = near("Mass leaving Hot", DRAIN_CENTRAL, observed + vented, hot0 - end->RateFixtureHot,
            rounding * hot0 / CREDIT_CENTRAL);
  ok &= near("Mass entering Cold", DRAIN_CENTRAL, end->RateFixtureCold - start->RateFixtureCold,
             observed, rounding * hot0);
  ok &= near("Hot tracer per Hot", DRAIN_CENTRAL, end->RateFixtureHotTracer / end->RateFixtureHot,
             start->RateFixtureHotTracer / hot0, rounding);
  TEST_ASSERT(ok, "the moved mass closes and the tracer leaves in proportion");
  release_case();
  return TEST_PASS;
}

/**
 * @test    test_rows_draining_the_central_match_the_closed_form
 * @brief   from_record: central, internal and sink, under each scheme (check_drain_closed_form())
 */
int test_rows_draining_the_central_match_the_closed_form(void) {
  if (check_drain_closed_form(RATE_SCHEME_EXPLICIT) != TEST_PASS) {
    return TEST_FAIL;
  }
  return check_drain_closed_form(RATE_SCHEME_IMPLICIT);
}

/**
 * @test    test_overdrained_central_stays_non_negative
 * @brief   Rows whose summed demand is 2000 times the central's Hot leave it non-negative
 *
 * Each of the four active rows asks for 500 times the reservoir over the
 * segment (rate times the central's dT), under each scheme. No law ever sees a
 * negative Hot, the end is non-negative and practically empty, and what left is
 * what the rows moved.
 */
int test_overdrained_central_stays_non_negative(void) {
  static const int schemes[] = {RATE_SCHEME_EXPLICIT, RATE_SCHEME_IMPLICIT};
  for (size_t s = 0; s < sizeof(schemes) / sizeof(schemes[0]); s++) {
    struct GalaxyData before[DRAIN_ROWS];
    reset_probes();
    for (int i = 0; i < DRAIN_ROWS; i++) {
      central_drain[i] = 300.0 / 0.8;
      central_vent[i] = 200.0 / 0.8;
    }
    TEST_ASSERT_EQUAL(run_central_drain(schemes[s], before), 0, "the draining phase initialises");
    TEST_ASSERT(num_calls > 0 && num_calls < MAX_CALLS, "every law call was recorded");
    double lowest = INFINITY;
    for (int i = 0; i < num_calls; i++) {
      lowest = fmin(lowest, calls[i].hot);
    }
    const double hot0 = before[DRAIN_CENTRAL].RateFixtureHot;
    const double hot = workspace.halos[DRAIN_CENTRAL].galaxy->RateFixtureHot;
    TEST_ASSERT(lowest >= 0.0, "no law sees a negative reservoir");
    TEST_ASSERT(hot >= 0.0 && hot < 1.0e-6 * hot0, "the central ends empty, not overdrawn");
    double observed = 0.0;
    for (int i = 0; i < DRAIN_ROWS; i++) {
      observed += workspace.halos[i].galaxy->RateFixtureFormed;
    }
    TEST_ASSERT(near("Mass moved", DRAIN_CENTRAL, observed, 0.6 * (hot0 - hot), 1.0e-9 * hot0),
                "the rows moved what the central held, three fifths of it to its Cold");
    release_case();
  }
  return TEST_PASS;
}

/**
 * @test    test_transfer_out_of_the_central_keeps_both_clocks
 * @brief   The flux runs over the central's interval; the law sees the evaluated row's time
 *
 * central_vent_probe over two substeps of a group whose central has dT 0.8 and
 * satellites dT 0.5 and 1.25. Row r's rate is c_r (time - snapshot time), which
 * on its own clock runs from c_r dT_r down to 0, so over the step it averages
 * c_r dT_r / 2 and, D being the central's dT,
 *
 *   Hot(D) = Hot(0) exp(-D sum_r c_r dT_r / 2).
 *
 * A law called with the central's time would give exp(-D sum_r c_r D / 2), and
 * a flux run over the evaluated row's interval exp(-sum_r c_r dT_r^2 / 2); both
 * lie far outside the bound, N accepted steps at the relative tolerance (see
 * check_drain_closed_form()). The transfer couples the group on its own, and
 * its law, which declares no read, is given no central.
 */
int test_transfer_out_of_the_central_keeps_both_clocks(void) {
  static const int types[3] = {1, 0, 1};
  static const double cold[3] = {0.0, 0.0, 0.0};
  static const double dT[3] = {0.5, 0.8, 1.25};
  static const double slope[3] = {1.5, 0.5, 0.7};
  const int central = 1;
  const double hot0 = 4.0;
  reset_rate_config();
  reset_probes();
  MimicConfig.SubSteps = 2;
  MimicConfig.RateIntegration.relative_tolerance = DRAIN_RTOL;
  MimicConfig.RateIntegration.absolute_tolerance = DRAIN_ATOL;
  test_phase_add(RATE_PHASE, "central_vent_probe", PROCESSING_MODE_RATES);
  TEST_ASSERT_EQUAL(module_system_init(), 0, "the phase initialises");
  build_workspace(types, cold, 3);
  context.num_substeps = 2;
  context.central_index = central;
  context.central_galaxy = &workspace.halos[central];
  double right = 0.0;
  double central_time = 0.0;
  double row_interval = 0.0;
  for (int r = 0; r < 3; r++) {
    workspace.halos[r].dT = dT[r];
    workspace.halos[r].galaxy->RateFixtureHot = hot0;
    central_vent_slope[r] = slope[r];
    right += 0.5 * dT[central] * slope[r] * dT[r];
    central_time += 0.5 * dT[central] * slope[r] * dT[central];
    row_interval += 0.5 * dT[r] * slope[r] * dT[r];
  }
  run_pipeline();

  TEST_ASSERT(calls_interleave_rows(1, 3), "from_record: central alone makes one component");
  int central_views = 0;
  for (int i = 0; i < num_calls; i++) {
    central_views += calls[i].central != NULL;
  }
  TEST_ASSERT_EQUAL(central_views, 0, "a law that does not declare reads_central sees no central");

  const double steps = (double)module_rate_statistics()->counts.accepted_steps;
  const double bound = steps * DRAIN_RTOL * hot0;
  const double hot = workspace.halos[central].galaxy->RateFixtureHot;
  TEST_ASSERT(near("Hot", central, hot, hot0 * exp(-right), bound),
              "the central drains over its own interval at rates of the rows' own times");
  TEST_ASSERT(fabs(exp(-central_time) - exp(-right)) * hot0 > 100.0 * bound &&
                  fabs(exp(-row_interval) - exp(-right)) * hot0 > 100.0 * bound,
              "either wrong clock would lie far outside the bound");
  TEST_ASSERT(workspace.halos[0].galaxy->RateFixtureHot == hot0 &&
                  workspace.halos[2].galaxy->RateFixtureHot == hot0,
              "no satellite's Hot moves");
  release_case();
  return TEST_PASS;
}

/**
 * @test    test_sentinel_central_gives_nothing
 * @brief   Nothing leaves a central that carries the first-snapshot sentinel
 *
 * The satellites have positive intervals, so their laws run and ask for the
 * central's Hot, but its Delta is 0: no transfer, slaved source or observer
 * moves, and every galaxy is bitwise unchanged.
 */
int test_sentinel_central_gives_nothing(void) {
  static const int types[2] = {0, 1};
  static const double cold[2] = {1.0, 1.0};
  reset_rate_config();
  reset_probes();
  test_phase_add(RATE_PHASE, "central_drain_probe", PROCESSING_MODE_RATES);
  TEST_ASSERT_EQUAL(module_system_init(), 0, "the phase initialises");
  build_workspace(types, cold, 2);
  workspace.halos[0].SnapNum = -1;
  workspace.halos[0].dT = -1.0;
  struct GalaxyData before[2];
  for (int i = 0; i < 2; i++) {
    workspace.halos[i].galaxy->RateFixtureHot = 2.0;
    workspace.halos[i].galaxy->RateFixtureHotTracer = 0.5;
    memcpy(&before[i], workspace.halos[i].galaxy, sizeof(before[i])); /* padding too */
    central_drain[i] = 1.0;
    central_vent[i] = 1.0;
  }
  run_pipeline();
  TEST_ASSERT(num_calls > 0, "the laws ran");
  for (int i = 0; i < 2; i++) {
    TEST_ASSERT(memcmp(&before[i], workspace.halos[i].galaxy, sizeof(struct GalaxyData)) == 0,
                "every galaxy is bitwise unchanged");
  }
  release_case();
  return TEST_PASS;
}

/* ==========================================================================
 * The clocks
 * ========================================================================== */

/** The SSPRK(4,3) stage times of one step, as fractions of the step: c = (0, 1/2, 1, 1/2) */
static const double stage_c[4] = {0.0, 0.5, 1.0, 0.5};

/**
 * @test    test_law_time_follows_each_rows_clock
 * @brief   Each row's law time is ctx->time + dT_r - (substep + tau) Delta_r
 *
 * Two rows with dT 0.5 and 0.75, two substeps, so Delta_r = dT_r / 2, and
 * clock_probe's unit source (the group one component, since it reads the
 * central). With only a source no entry has an outflow, so each segment is one
 * step over the whole segment: four evaluations at tau = c, each covering both
 * rows in row order. Every evaluation's law time matches the formula computed
 * here, and each row ends holding the unit source over the two substeps,
 * exactly dT_r.
 */
int test_law_time_follows_each_rows_clock(void) {
  static const int types[2] = {0, 1};
  static const double cold[2] = {0.0, 0.0};
  const int substeps = 2;
  reset_rate_config();
  reset_probes();
  MimicConfig.SubSteps = substeps;
  test_phase_add(RATE_PHASE, "clock_probe", PROCESSING_MODE_RATES);
  TEST_ASSERT_EQUAL(module_system_init(), 0, "the phase initialises");
  build_workspace(types, cold, 2);
  context.num_substeps = substeps;
  const double base_time = context.time;
  double dT[2];
  for (int r = 0; r < 2; r++) {
    dT[r] = workspace.halos[r].dT;
  }
  TEST_ASSERT(dT[0] != dT[1], "the two rows have different dT");
  run_pipeline();

  TEST_ASSERT_EQUAL(num_calls, substeps * 4 * 2, "one step of four evaluations of two rows");
  int mismatches = 0;
  for (int s = 0; s < substeps; s++) {
    for (int e = 0; e < 4; e++) {
      for (int r = 0; r < 2; r++) {
        const struct LawCall *c = &calls[(s * 4 + e) * 2 + r];
        const double delta = dT[r] / (double)substeps;
        const double expected = base_time + dT[r] - ((double)s + stage_c[e]) * delta;
        if (c->row != r || c->time != expected) {
          fprintf(stderr, "  substep %d stage %d row %d: law time %.17g, expected %.17g\n", s, e,
                  c->row, c->time, expected);
          mismatches++;
        }
      }
    }
  }
  TEST_ASSERT_EQUAL(mismatches, 0, "every evaluation's law time follows the row's clock");
  for (int r = 0; r < 2; r++) {
    TEST_ASSERT(workspace.halos[r].galaxy->RateFixtureCold == dT[r],
                "a unit source over the substeps brings exactly dT_r");
  }
  release_case();
  return TEST_PASS;
}

/**
 * @test    test_sentinel_row_beside_a_positive_delta_row
 * @brief   A first-snapshot sentinel row sees the base time and has Delta = 0
 *
 * Row 0 has dT 0.5; row 1 carries the sentinel (SnapNum -1, dT -1). clock_probe
 * reads the central, so both rows are one component and the sentinel row's law
 * is evaluated. Its law time is ctx->time at every evaluation, and its own unit
 * source moves nothing (Delta = 0), while row 0 receives exactly dT_0.
 */
int test_sentinel_row_beside_a_positive_delta_row(void) {
  static const int types[2] = {0, 1};
  static const double cold[2] = {0.0, 0.0};
  reset_rate_config();
  reset_probes();
  test_phase_add(RATE_PHASE, "clock_probe", PROCESSING_MODE_RATES);
  TEST_ASSERT_EQUAL(module_system_init(), 0, "the phase initialises");
  build_workspace(types, cold, 2);
  workspace.halos[1].SnapNum = -1;
  workspace.halos[1].dT = -1.0;
  const double base_time = context.time;
  const double dT0 = workspace.halos[0].dT;
  run_pipeline();

  int sentinel_calls = 0;
  bool base_time_seen = true;
  for (int i = 0; i < num_calls; i++) {
    if (calls[i].row == 1) {
      sentinel_calls++;
      base_time_seen &= (calls[i].time == base_time);
    }
  }
  TEST_ASSERT(sentinel_calls > 0, "the sentinel row's law is evaluated");
  TEST_ASSERT(base_time_seen, "the sentinel row's law time is ctx->time");
  TEST_ASSERT(workspace.halos[1].galaxy->RateFixtureCold == 0.0,
              "the sentinel row's own source moves nothing: its Delta is 0");
  TEST_ASSERT(workspace.halos[0].galaxy->RateFixtureCold == dT0,
              "the positive-Delta row receives exactly dT_0");
  release_case();
  return TEST_PASS;
}

/* ==========================================================================
 * The first-snapshot sentinel
 * ========================================================================== */

/**
 * @test    test_sentinel_group_is_unchanged
 * @brief   A group whose rows all carry the first-snapshot sentinel is unchanged and runs no law
 *
 * Both domains: count_probe alone (each row its own component) and
 * central_reader beside it (the group one component).
 */
int test_sentinel_group_is_unchanged(void) {
  static const int types[3] = {0, 1, 2};
  static const double cold[3] = {2.0, 0.5, 1.0};
  const char *const second[] = {NULL, "central_reader"};

  for (int variant = 0; variant < 2; variant++) {
    reset_rate_config();
    reset_probes();
    feed_rate = 1.0;
    test_phase_add(RATE_PHASE, "count_probe", PROCESSING_MODE_RATES);
    if (second[variant] != NULL) {
      test_phase_add(RATE_PHASE, second[variant], PROCESSING_MODE_RATES);
    }
    TEST_ASSERT_EQUAL(module_system_init(), 0, "the phase initialises");
    build_workspace(types, cold, 3);
    struct GalaxyData before[3];
    for (int i = 0; i < 3; i++) {
      workspace.halos[i].SnapNum = -1;
      workspace.halos[i].dT = (i == 1) ? 0.0 : -1.0;
      before[i] = *workspace.halos[i].galaxy;
    }
    run_pipeline();
    TEST_ASSERT_EQUAL(num_calls, 0, "no law was evaluated");
    for (int i = 0; i < 3; i++) {
      TEST_ASSERT(memcmp(&before[i], workspace.halos[i].galaxy, sizeof(struct GalaxyData)) == 0,
                  "every galaxy is bitwise unchanged");
    }
    release_case();
  }
  return TEST_PASS;
}

/** @brief Child body: a non-sentinel row 1 with dT = 0 reaches the rate phase */
static void zero_dt_body(const char *unused) {
  (void)unused;
  static const int types[3] = {0, 1, 2};
  static const double cold[3] = {2.0, 0.5, 1.0};
  ensure_probes_registered();
  reset_rate_config();
  test_phase_add(RATE_PHASE, "count_probe", PROCESSING_MODE_RATES);
  if (module_system_init() != 0) {
    return;
  }
  build_workspace(types, cold, 3);
  workspace.halos[1].dT = 0.0; /* SnapNum stays 4: not the sentinel */
  run_pipeline();
}

/**
 * @test    test_invalid_dt_is_fatal
 * @brief   A non-sentinel row with dT <= 0 is fatal, naming the row
 */
int test_invalid_dt_is_fatal(void) {
  TEST_ASSERT_EQUAL(expect_fatal(NULL, zero_dt_body,
                                 "workspace row 1 (UniqueGalaxyID 1001, Type 1, SnapNum 4)",
                                 "has dT = 0 at snapshot 5"),
                    1, "a non-sentinel row with dT = 0 is fatal, naming the row");
  return TEST_PASS;
}

/* ==========================================================================
 * Laws that misbehave
 * ========================================================================== */

/** @brief Child body: run pre_timestep context_saver, then the named misusing law */
static void misuse_body(const char *module) {
  static const int types[2] = {0, 1};
  static const double cold[2] = {1.0, 1.0};
  ensure_probes_registered();
  reset_rate_config();
  misuse_tried = false;
  emit_result = 0;
  create_result = 0;
  test_pre_timestep_add("context_saver", PROCESSING_MODE_FULL_HALO);
  test_phase_add(RATE_PHASE, module, PROCESSING_MODE_RATES);
  if (module_system_init() != 0) {
    return;
  }
  build_workspace(types, cold, 2);
  run_pipeline();
  const int result = strcmp(module, "emit_probe") == 0 ? emit_result : create_result;
  if (misuse_tried && saved_context != NULL && result == -1) {
    exit(1); /* refused; expect_fatal() checks the logged reason */
  }
  fprintf(stderr, "misuse by %s returned %d\n", module, result);
}

/**
 * @test    test_rate_law_cannot_emit_or_create
 * @brief   A rate law calling module_emit_event() or module_create_record() is refused
 *
 * Both use the context a full-halo callback saw earlier in the same FoF step.
 */
int test_rate_law_cannot_emit_or_create(void) {
  TEST_ASSERT_EQUAL(expect_fatal("emit_probe", misuse_body,
                                 "module_emit_event refused for module 'emit_probe'",
                                 "called from a process_rates callback"),
                    1, "emission from a rate law is refused, naming the module");
  TEST_ASSERT_EQUAL(expect_fatal("create_probe", misuse_body,
                                 "module_create_record refused for module 'create_probe'",
                                 "from a process_rates callback"),
                    1, "creation from a rate law is refused, naming the module");
  return TEST_PASS;
}

/** @brief Child body: a law returning NaN in a one-row group */
static void nan_body(const char *unused) {
  (void)unused;
  static const int types[1] = {0};
  static const double cold[1] = {1.0};
  ensure_probes_registered();
  reset_rate_config();
  test_phase_add(RATE_PHASE, "nan_probe", PROCESSING_MODE_RATES);
  if (module_system_init() != 0) {
    return;
  }
  build_workspace(types, cold, 1);
  run_pipeline();
}

/**
 * @test    test_nan_law_is_fatal
 * @brief   A law returning NaN fails the segment, naming the module, the transfer and the cause
 */
int test_nan_law_is_fatal(void) {
  char captured[CHILD_CAPTURE_BYTES];
  const int ok = expect_fatal_capture(NULL, nan_body, "module 'nan_probe', transfer 'poison'",
                                      "cause bad_coefficient", captured, sizeof(captured));
  TEST_ASSERT_EQUAL(ok, 1, "a NaN coefficient is fatal, naming module, transfer and cause");
  TEST_ASSERT(strstr(captured, "workspace row 0 (UniqueGalaxyID 1000)") != NULL,
              "the message names the row");
  TEST_ASSERT(strstr(captured, "tau 0") != NULL, "the message names tau");
  return TEST_PASS;
}

/* ==========================================================================
 * The failure file and the purity probe
 * ========================================================================== */

/** @brief Child body: a source into the Cold tracer of an empty row overtakes its parent */
static void tracer_spike_body(const char *unused) {
  (void)unused;
  static const int types[1] = {0};
  static const double cold[1] = {0.0};
  ensure_probes_registered();
  reset_rate_config();
  test_phase_add(RATE_PHASE, "tracer_spike_probe", PROCESSING_MODE_RATES);
  if (module_system_init() != 0) {
    return;
  }
  build_workspace(types, cold, 1);
  run_pipeline();
}

/**
 * @test    test_tracer_bound_failure_names_its_fields
 * @brief   A tracer_bound failure names its source, total, tracer and galaxy, and nothing absent
 *
 * The tracer's own source fills it while its parent stays empty, so the
 * segment fails tracer_bound. The one-line message names the source's module
 * and transfer, the tracer's total, the tracer and the row, and prints no
 * "(none)" placeholder.
 */
int test_tracer_bound_failure_names_its_fields(void) {
  char captured[CHILD_CAPTURE_BYTES];
  const int ok = expect_fatal_capture(
      NULL, tracer_spike_body,
      "Rate segment failed: cause tracer_bound, module 'tracer_spike_probe', transfer 'spike', "
      "total 'rate_fixture_tracer', entry 'RateFixtureColdTracer', workspace row 0 "
      "(UniqueGalaxyID 1000), tau ",
      "  total 'rate_fixture_tracer'", captured, sizeof(captured));
  TEST_ASSERT_EQUAL(ok, 1, "the tracer_bound failure names source, total, tracer and row");
  TEST_ASSERT(strstr(captured, "(none)") == NULL, "no field is printed as (none)");
  return TEST_PASS;
}

/** The failure-file test's output directory, made before the child runs */
static char failure_dir[MAX_STRING_LEN];

/** @brief Make the temporary output directory the failure-file cases write into */
static int make_failure_dir(void) {
  const char *tmp = getenv("TMPDIR");
  snprintf(failure_dir, sizeof(failure_dir), "%s/mimic_rate_failure_XXXXXX",
           tmp != NULL && tmp[0] != '\0' ? tmp : "/tmp");
  return mkdtemp(failure_dir) != NULL;
}

/** @brief Child body: nan_body with the output directory set, so the failure file is written */
static void failure_file_body(const char *unused) {
  (void)unused;
  static const int types[1] = {0};
  static const double cold[1] = {1.0};
  ensure_probes_registered();
  reset_rate_config();
  snprintf(MimicConfig.OutputDir, sizeof(MimicConfig.OutputDir), "%s", failure_dir);
  test_phase_add(RATE_PHASE, "nan_probe", PROCESSING_MODE_RATES);
  if (module_system_init() != 0) {
    return;
  }
  build_workspace(types, cold, 1);
  context.redshift = 0.5;
  run_pipeline();
}

/** @brief The whole text of the file at @p path, or NULL; the caller frees it */
static char *read_text_file(const char *path) {
  FILE *file = fopen(path, "r");
  if (file == NULL) {
    return NULL;
  }
  char *text = calloc(1, 65536);
  const size_t got = text != NULL ? fread(text, 1, 65535, file) : 0;
  (void)got;
  fclose(file);
  return text;
}

/**
 * @test    test_failure_file_holds_the_segment
 * @brief   A failed segment writes rate_failure_task0.txt before the run ends
 *
 * A one-row component with Cold = 1 and dT = 0.5 whose law returns NaN: the
 * file names the cause, module and transfer, and holds the row's dT and Delta,
 * the segment-start state and the failing evaluation's coefficient as
 * hexadecimal floats (1 is 0x1p+0, 0.5 is 0x1p-1; a NaN carries its bits).
 */
/** @brief Read the failure file the case wrote, then remove it and the directory */
static char *take_failure_file(void) {
  char path[MAX_STRING_LEN + 64];
  snprintf(path, sizeof(path), "%s/rate_failure_task0.txt", failure_dir);
  char *text = read_text_file(path);
  unlink(path);
  rmdir(failure_dir);
  return text;
}

/** @brief Count the lines of @p wanted that @p text lacks, naming each; NULL text lacks all */
static int count_missing(const char *text, const char *const *wanted, size_t count) {
  int missing = 0;
  for (size_t i = 0; i < count; i++) {
    if (text == NULL || strstr(text, wanted[i]) == NULL) {
      fprintf(stderr, "  failure file lacks: %s", wanted[i]);
      missing++;
    }
  }
  return missing;
}

/**
 * @brief A reservoir table entry's row slot: the non-observer entries before it in the table
 *
 * A package may declare reservoirs of its own, which precede the fixtures' in the table.
 */
static int row_slot(int entry) {
  int slot = 0;
  for (int e = 0; e < entry; e++) {
    slot += mimic_reservoir_table()[e].kind != RESERVOIR_KIND_OBSERVER;
  }
  return slot;
}

/**
 * @test    test_failure_file_holds_the_segment
 * @brief   A failed segment writes rate_failure_task0.txt before the run ends
 *
 * A one-row component with Cold = 1 and dT = 0.5 at time 1 and redshift 0.5
 * whose law returns NaN: the file names the build, the cause, module and
 * transfer, and holds the base time, redshift, the row's dT and Delta, the
 * segment-start state and the failing evaluation's coefficient as hexadecimal
 * floats (1 is 0x1p+0, 0.5 is 0x1p-1; a NaN carries its bits). The directory
 * is removed before any assertion, so a failing one leaves nothing behind.
 */
int test_failure_file_holds_the_segment(void) {
  TEST_ASSERT(make_failure_dir(), "a temporary output directory is made");
  const int ok = expect_fatal(NULL, failure_file_body, "module 'nan_probe', transfer 'poison'",
                              "failure file: ");
  char *text = take_failure_file();
  char cold_line[64], hot_line[64];
  snprintf(cold_line, sizeof(cold_line), "state 0 %d RateFixtureCold 0x1p+0\n",
           row_slot(RESERVOIR_INDEX_RateFixtureCold));
  snprintf(hot_line, sizeof(hot_line), "state 0 %d RateFixtureHot 0x0p+0\n",
           row_slot(RESERVOIR_INDEX_RateFixtureHot));
  const char *const wanted[] = {
      "mimic_version: ",
      "git_commit: ",
      "base_time: 0x1p+0\n",
      "redshift: 0x1p-1\n",
      "cause: bad_coefficient\n",
      "module: nan_probe\n",
      "transfer: poison\n",
      "task: 0\n",
      "check_purity: false\n",
      "rows: 1\n",
      "row 0 workspace_row 0 unique_galaxy_id 1000 type 0 dT 0x1p-1 delta 0x1p-1\n",
      cold_line,
      hot_line,
      "coefficient 0 nan_probe.poison nan bits=0x7ff8000000000000\n"};
  const int missing = count_missing(text, wanted, sizeof(wanted) / sizeof(wanted[0]));
  const bool found = text != NULL;
  free(text);
  TEST_ASSERT_EQUAL(ok, 1, "the failing run ends fatally and names its failure file");
  TEST_ASSERT(found, "rate_failure_task0.txt exists in the output directory");
  TEST_ASSERT_EQUAL(missing, 0, "the failure file holds the build, clocks, cause, state and law");
  return TEST_PASS;
}

/**
 * @brief   Child body: a three-row group (one component) whose second module's law returns
 *          non-zero on row 1 after the rest of row 1's laws and every law of row 0 ran
 */
static void failure_case_body(const char *arg) {
  static const int types[3] = {0, 1, 2};
  static const double cold_empty[3] = {0.0, 0.0, 0.0};
  (void)arg;
  ensure_probes_registered();
  reset_rate_config();
  reset_probes();
  feed_rate = 0.5;
  snprintf(MimicConfig.OutputDir, sizeof(MimicConfig.OutputDir), "%s", failure_dir);
  test_phase_add(RATE_PHASE, "count_probe", PROCESSING_MODE_RATES);
  test_phase_add(RATE_PHASE, "fail_on_satellite_probe", PROCESSING_MODE_RATES);
  if (module_system_init() != 0) {
    return;
  }
  build_workspace(types, cold_empty, 3);
  run_pipeline();
}

/**
 * @test    test_failure_file_never_invents_coefficients
 * @brief   The file lists only coefficients a law evaluation produced
 *
 * The second module's law returns non-zero on row 1, so row 0's and row 1's
 * first-module coefficients are exact hex floats and everything after the
 * failing call is marked not_evaluated.
 */
int test_failure_file_never_invents_coefficients(void) {
  TEST_ASSERT(make_failure_dir(), "a temporary output directory is made");
  const int ok = expect_fatal("mid_row", failure_case_body, "module 'fail_on_satellite_probe'",
                              "failure file: ");
  char *text = take_failure_file();
  static const char *const wanted[] = {
      "law_evaluations_begun: 1\n",
      "coefficient 0 count_probe.feed 0x1p-1\n",
      "coefficient 0 count_probe.drain 0x1p+0\n",
      "coefficient 0 fail_on_satellite_probe.boom 0x1.999999999999ap-4\n",
      "coefficient 1 count_probe.feed 0x1p-1\n",
      "coefficient 1 count_probe.drain 0x1p+0\n",
      "coefficient 1 fail_on_satellite_probe.boom not_evaluated\n",
      "coefficient 2 count_probe.feed not_evaluated\n",
      "coefficient 2 count_probe.drain not_evaluated\n",
      "coefficient 2 fail_on_satellite_probe.boom not_evaluated\n"};
  const int missing = count_missing(text, wanted, sizeof(wanted) / sizeof(wanted[0]));
  const bool found = text != NULL;
  free(text);
  TEST_ASSERT_EQUAL(ok, 1, "the mid-group law failure ends the run");
  TEST_ASSERT(found, "the mid-group failure wrote its file");
  TEST_ASSERT_EQUAL(missing, 0, "evaluated coefficients are exact and the rest not_evaluated");
  return TEST_PASS;
}

/**
 * @brief   Run the whole-group probe case and return the number of law calls
 *
 * Three rows, every reservoir empty, central_reader and count_probe in the
 * phase (the central read makes the group one component, so one probe covers
 * the three rows). An empty component with no source takes one four-stage step.
 * The call order of the first two evaluations is copied to @p rows and
 * @p from_reader, 12 entries each: the row and whether the module is
 * central_reader.
 */
static int whole_group_calls(int check_purity, int rows[12], int from_reader[12]) {
  static const int types[3] = {0, 1, 2};
  static const double cold[3] = {0.0, 0.0, 0.0};
  reset_rate_config();
  reset_probes();
  MimicConfig.RateIntegration.check_purity = check_purity;
  test_phase_add(RATE_PHASE, "count_probe", PROCESSING_MODE_RATES);
  test_phase_add(RATE_PHASE, "central_reader", PROCESSING_MODE_RATES);
  if (module_system_init() != 0) {
    return -1;
  }
  build_workspace(types, cold, 3);
  run_pipeline();
  const int total = num_calls;
  for (int i = 0; i < 12 && i < total; i++) {
    rows[i] = calls[i].row;
    from_reader[i] = calls[i].central != NULL;
  }
  release_case();
  return total;
}

/**
 * @test    test_purity_probe_cost_and_order
 * @brief   Off, no law is evaluated beyond the integrator's; on, one reversed pass at the first
 *
 * The same one-step group runs with check_purity false and true. The calls of
 * the false run are the integrator's own (four stages of three rows and two
 * modules); the true run makes exactly one more pass of six calls, and the
 * first evaluation runs forward (rows 0 to 2, central_reader before
 * count_probe) then in reversed canonical order.
 */
int test_purity_probe_cost_and_order(void) {
  int off_rows[12] = {0};
  int off_reader[12] = {0};
  int on_rows[12] = {0};
  int on_reader[12] = {0};
  const int off = whole_group_calls(0, off_rows, off_reader);
  const int on = whole_group_calls(1, on_rows, on_reader);

  TEST_ASSERT_EQUAL(off, 4 * 3 * 2, "with the probe off, the four stages of one step and no more");
  TEST_ASSERT_EQUAL(on - off, 3 * 2, "with the probe on, one more pass of every row and module");

  static const int forward_rows[6] = {0, 0, 1, 1, 2, 2};
  static const int forward_reader[6] = {1, 0, 1, 0, 1, 0};
  static const int reversed_rows[6] = {2, 2, 1, 1, 0, 0};
  static const int reversed_reader[6] = {0, 1, 0, 1, 0, 1};
  int off_forward = 0;
  int on_forward = 0;
  int on_reversed = 0;
  for (int i = 0; i < 6; i++) {
    off_forward += off_rows[i] == forward_rows[i] && off_reader[i] == forward_reader[i];
    on_forward += on_rows[i] == forward_rows[i] && on_reader[i] == forward_reader[i];
    on_reversed += on_rows[6 + i] == reversed_rows[i] && on_reader[6 + i] == reversed_reader[i];
  }
  TEST_ASSERT_EQUAL(on_forward, 6, "the first evaluation runs rows and modules in order");
  TEST_ASSERT_EQUAL(on_reversed, 6, "the repeat runs rows and modules in reversed order");

  int off_second_forward = 0;
  for (int i = 0; i < 6; i++) {
    off_second_forward +=
        off_rows[6 + i] == forward_rows[i] && off_reader[6 + i] == forward_reader[i];
  }
  TEST_ASSERT_EQUAL(off_forward + off_second_forward, 12,
                    "with the probe off, the second evaluation is the next forward pass");
  return TEST_PASS;
}

/**
 * @brief   Child body: one row under the impure or the scratch-writing law
 *
 * @param   arg  "counter" or "scratch", then ":on" or ":off" for check_purity
 */
static void purity_body(const char *arg) {
  static const int types[1] = {0};
  static const double cold[1] = {1.0};
  ensure_probes_registered();
  reset_rate_config();
  MimicConfig.RateIntegration.check_purity = strstr(arg, ":on") != NULL;
  test_phase_add(RATE_PHASE,
                 strncmp(arg, "counter", 7) == 0 ? "impure_probe" : "scratch_writer_probe",
                 PROCESSING_MODE_RATES);
  if (module_system_init() != 0) {
    exit(2);
  }
  build_workspace(types, cold, 1);
  run_pipeline();
}

/**
 * @test    test_purity_probe_catches_impure_laws
 * @brief   An impure law or a scratch write is fatal with the probe on, and runs with it off
 */
int test_purity_probe_catches_impure_laws(void) {
  char captured[CHILD_CAPTURE_BYTES];
  int ok = expect_fatal_capture("counter:on", purity_body, "module 'impure_probe', transfer 'seep'",
                                "Rate law is impure", captured, sizeof(captured));
  TEST_ASSERT_EQUAL(ok, 1, "a call-counting law is fatal under the probe, naming module, transfer");
  TEST_ASSERT(strstr(captured, "on the first evaluation and") != NULL,
              "the message says the coefficient changed between the two evaluations");

  ok = expect_fatal_capture("scratch:on", purity_body,
                            "module 'scratch_writer_probe', transfer 'scribble'",
                            "changed the scratch row", captured, sizeof(captured));
  TEST_ASSERT_EQUAL(ok, 1, "a law writing its scratch row is fatal under the probe");

  TEST_ASSERT_EQUAL(expect_success("counter:off", purity_body), 1,
                    "the call-counting law runs to completion with the probe off");
  TEST_ASSERT_EQUAL(expect_success("scratch:off", purity_body), 1,
                    "the scratch-writing law runs to completion with the probe off");
  return TEST_PASS;
}

/* ==========================================================================
 * Rows that change between segments
 * ========================================================================== */

/**
 * @test    test_retired_row_leaves_the_next_segment
 * @brief   A row a later discrete phase retires is not in the next substep's segment
 *
 * Two substeps of [rates (count_probe), retire (retire_probe)]: the probe
 * retires row 2 in substep 0, after its first segment. Substep 1's segment
 * evaluates rows 0 and 1 only and leaves row 2's galaxy as it was retired.
 */
int test_retired_row_leaves_the_next_segment(void) {
  static const int types[3] = {0, 1, 2};
  static const double cold[3] = {2.0, 0.5, 1.0};
  reset_rate_config();
  reset_probes();
  feed_rate = 0.4;
  MimicConfig.SubSteps = 2;
  test_phase_add(RATE_PHASE, "count_probe", PROCESSING_MODE_RATES);
  test_phase_add("retire", "retire_probe", PROCESSING_MODE_FULL_HALO);
  TEST_ASSERT_EQUAL(module_system_init(), 0, "the phases initialise");
  build_workspace(types, cold, 3);
  context.num_substeps = 2;
  run_pipeline();

  int before[3] = {0, 0, 0};
  int after[3] = {0, 0, 0};
  for (int i = 0; i < num_calls; i++) {
    if (calls[i].row >= 0 && calls[i].row < 3) {
      (calls[i].phase_mark == 0 ? before : after)[calls[i].row]++;
    }
  }
  TEST_ASSERT_EQUAL(discrete_phase_calls, 2, "the discrete phase ran once per substep");
  TEST_ASSERT(before[0] > 0 && before[1] > 0 && before[2] > 0, "substep 0 evaluates every row");
  TEST_ASSERT(after[0] > 0 && after[1] > 0, "substep 1 evaluates the remaining rows");
  TEST_ASSERT_EQUAL(after[2], 0, "substep 1 evaluates no law for the retired row");
  TEST_ASSERT(memcmp(&retired_cold, &workspace.halos[2].galaxy->RateFixtureCold, sizeof(double)) ==
                  0,
              "the retired row keeps the content it was retired with");
  release_case();
  return TEST_PASS;
}

/**
 * @test    test_created_record_joins_at_zero
 * @brief   A record test_fixture creates in pre_timestep joins the rate component at zero content
 *
 * test_fixture (process_full_halo in pre_timestep, TestFixtureCreateRecords 1)
 * creates one record on the Type 0 row; count_probe feeds every row. The
 * created row is evaluated, its first evaluation sees zero Cold, and it ends
 * with the content the feed brought it.
 */
int test_created_record_joins_at_zero(void) {
  static const int types[2] = {0, 1};
  static const double cold[2] = {2.0, 0.5};
  reset_rate_config();
  reset_probes();
  feed_rate = 0.4;
  add_param("TestFixtureDummyParameter", "0.25");
  add_param("TestFixtureEnableLogging", "0");
  add_param("TestFixtureCreateRecords", "1");
  test_pre_timestep_add("test_fixture", PROCESSING_MODE_FULL_HALO);
  test_phase_add(RATE_PHASE, "count_probe", PROCESSING_MODE_RATES);
  TEST_ASSERT_EQUAL(module_system_init(), 0, "the phases initialise");
  build_workspace(types, cold, 2);
  run_pipeline();

  TEST_ASSERT_EQUAL((int)workspace.count, 3, "test_fixture created one record");
  const struct Halo *created = &workspace.halos[2];
  TEST_ASSERT(created->UniqueGalaxyID < 0, "the new row is a created record");
  int created_calls = 0;
  double first_cold = -1.0;
  for (int i = 0; i < num_calls; i++) {
    if (calls[i].id == created->UniqueGalaxyID) {
      if (created_calls++ == 0) {
        first_cold = calls[i].cold;
      }
    }
  }
  TEST_ASSERT(created_calls > 0, "the created row is evaluated in the segment");
  TEST_ASSERT(first_cold == 0.0, "it joins with zero content");
  TEST_ASSERT(created->galaxy->RateFixtureCold > 0.0, "and ends with what the feed brought it");
  release_case();
  return TEST_PASS;
}

/** @brief Child body: a source into the central whose law returns NaN on satellite rows */
static void nan_central_body(const char *unused) {
  (void)unused;
  static const int types[3] = {0, 1, 2};
  static const double cold[3] = {1.0, 1.0, 1.0};
  ensure_probes_registered();
  reset_rate_config();
  test_phase_add(RATE_PHASE, "nan_central_probe", PROCESSING_MODE_RATES);
  if (module_system_init() != 0) {
    return;
  }
  build_workspace(types, cold, 3);
  run_pipeline();
}

/**
 * @test    test_failure_names_the_evaluating_row
 * @brief   A bad coefficient of a source into the central names the row whose law returned it
 *
 * The integrator names the source's recipient entry, the central's Cold, so
 * the message names that entry's row as well as the evaluating satellite row.
 */
int test_failure_names_the_evaluating_row(void) {
  char captured[CHILD_CAPTURE_BYTES];
  const int ok = expect_fatal_capture(
      NULL, nan_central_body, "module 'nan_central_probe', transfer 'gift'",
      "workspace row 1 (UniqueGalaxyID 1001), tau 0", captured, sizeof(captured));
  TEST_ASSERT_EQUAL(ok, 1, "the fatal line names satellite row 1, whose law returned NaN");
  TEST_ASSERT(strstr(captured, "its flux names entry 'RateFixtureCold' on row 0 (workspace row 0, "
                               "UniqueGalaxyID 1000)") != NULL,
              "the message also names the recipient entry on the central's row");
  return TEST_PASS;
}

/** @brief Child body: a sink out of the central's Hot whose law returns NaN on satellite rows */
static void nan_central_donor_body(const char *unused) {
  (void)unused;
  static const int types[3] = {0, 1, 2};
  static const double cold[3] = {1.0, 1.0, 1.0};
  ensure_probes_registered();
  reset_rate_config();
  reset_probes();
  central_vent[1] = NAN;
  central_vent[2] = NAN;
  test_phase_add(RATE_PHASE, "central_vent_probe", PROCESSING_MODE_RATES);
  if (module_system_init() != 0) {
    return;
  }
  build_workspace(types, cold, 3);
  run_pipeline();
}

/**
 * @test    test_failure_names_the_satellite_and_the_central_donor
 * @brief   A bad coefficient of a transfer out of the central names the satellite and the donor
 */
int test_failure_names_the_satellite_and_the_central_donor(void) {
  char captured[CHILD_CAPTURE_BYTES];
  const int ok = expect_fatal_capture(
      NULL, nan_central_donor_body, "module 'central_vent_probe', transfer 'vent'",
      "workspace row 1 (UniqueGalaxyID 1001), tau 0", captured, sizeof(captured));
  TEST_ASSERT_EQUAL(ok, 1, "the fatal line names satellite row 1, whose law returned NaN");
  TEST_ASSERT(strstr(captured, "its flux names entry 'RateFixtureHot' on row 0 (workspace row 0, "
                               "UniqueGalaxyID 1000)") != NULL,
              "the message also names the donor, the central's Hot");
  return TEST_PASS;
}

/**
 * @test    test_law_sees_observer_at_segment_start
 * @brief   A law reading an observer sees its segment-start value; write-back adds the amounts
 *
 * The observer RateFixtureFormed starts at 0.25 and Stars, the transfer's only
 * recipient, at 0, so Stars ends at the sum of the committed amounts, formed in
 * step order exactly as the integrator sums the transfer's flux amount; the
 * written-back observer is its start plus that amount, 0.25 + Stars, bit for
 * bit. Every evaluation of the law sees the observer at its start value.
 */
int test_law_sees_observer_at_segment_start(void) {
  static const int types[1] = {0};
  static const double cold[1] = {2.0};
  reset_rate_config();
  num_observed = 0;
  test_phase_add(RATE_PHASE, "observer_probe", PROCESSING_MODE_RATES);
  TEST_ASSERT_EQUAL(module_system_init(), 0, "the phase initialises");
  build_workspace(types, cold, 1);
  struct GalaxyData *g = workspace.halos[0].galaxy;
  g->RateFixtureStars = 0.0;
  g->RateFixtureFormed = 0.25;
  run_pipeline();

  TEST_ASSERT(num_observed > 4, "the segment took several evaluations");
  bool constant = true;
  for (int i = 0; i < num_observed; i++) {
    constant &= (observed_formed[i] == 0.25);
  }
  TEST_ASSERT(constant, "every evaluation saw the observer at its segment-start value");
  TEST_ASSERT(g->RateFixtureFormed > 0.25, "the observer accumulated the formed amount");
  const double expected = 0.25 + g->RateFixtureStars;
  TEST_ASSERT(memcmp(&g->RateFixtureFormed, &expected, sizeof(double)) == 0,
              "the written-back observer is its start plus the committed amounts");
  release_case();
  return TEST_PASS;
}

/** Rows of the per-galaxy scaling case */
#define LARGE_ROWS 3000

/** @brief Row i of the scaling case: its Type, start Cold and dT */
static void large_row(int i, int *type, double *cold, double *dt) {
  *type = (i == 0) ? 0 : 2;
  *cold = 0.05 + 0.01 * (double)(i % 97);
  *dt = 0.2 + 0.003 * (double)(i % 53);
}

/**
 * @test    test_per_galaxy_rows_match_rows_alone
 * @brief   A large per-galaxy workspace gives each row the end state it gets integrated alone
 *
 * Each row of a LARGE_ROWS workspace is its own component; the gather takes
 * the row directly (no scan of the workspace per row). Every row's end Cold is
 * bit-identical to the same row integrated in a one-row workspace.
 */
int test_per_galaxy_rows_match_rows_alone(void) {
  static int types[LARGE_ROWS];
  static double cold[LARGE_ROWS];
  static double dts[LARGE_ROWS];
  static double together[LARGE_ROWS];
  for (int i = 0; i < LARGE_ROWS; i++) {
    large_row(i, &types[i], &cold[i], &dts[i]);
  }

  reset_rate_config();
  reset_probes();
  feed_rate = 0.3;
  test_phase_add(RATE_PHASE, "count_probe", PROCESSING_MODE_RATES);
  TEST_ASSERT_EQUAL(module_system_init(), 0, "the phase initialises");
  build_workspace(types, cold, LARGE_ROWS);
  for (int i = 0; i < LARGE_ROWS; i++) {
    workspace.halos[i].dT = dts[i];
  }
  run_pipeline();
  for (int i = 0; i < LARGE_ROWS; i++) {
    together[i] = workspace.halos[i].galaxy->RateFixtureCold;
  }
  free_workspace();

  int mismatches = 0;
  for (int i = 0; i < LARGE_ROWS; i++) {
    num_calls = 0;
    build_workspace(&types[i], &cold[i], 1);
    workspace.halos[0].dT = dts[i];
    run_pipeline();
    const double alone = workspace.halos[0].galaxy->RateFixtureCold;
    mismatches += memcmp(&alone, &together[i], sizeof(double)) != 0;
    free_workspace();
  }
  TEST_ASSERT_EQUAL(mismatches, 0, "every row ends bit-identical to the row integrated alone");
  TEST_ASSERT(together[1] != cold[1], "the rows were integrated");
  module_system_cleanup();
  return TEST_PASS;
}

/* ==========================================================================
 * Memory
 * ========================================================================== */

/** @brief Run one segment of central_reader over a group of @p n rows (one component) */
static void run_group(int n) {
  static const int types[MAX_ROWS] = {0, 1, 2, 2, 2, 2, 2, 2};
  static const double cold[MAX_ROWS] = {2.0, 0.5, 1.0, 0.25, 3.0, 0.75, 1.5, 0.1};
  build_workspace(types, cold, n);
  run_pipeline();
  free_workspace();
}

/**
 * @test    test_scratch_is_one_high_water_allocation
 * @brief   The rate scratch is one tracked allocation, grown to its high water, freed at cleanup
 */
int test_scratch_is_one_high_water_allocation(void) {
  reset_rate_config();
  reset_probes();
  const size_t utility_start = memory_category_bytes(MEM_UTILITY);
  test_phase_add(RATE_PHASE, "central_reader", PROCESSING_MODE_RATES);
  TEST_ASSERT_EQUAL(module_system_init(), 0, "the phase initialises");
  const size_t utility_init = memory_category_bytes(MEM_UTILITY);
  TEST_ASSERT(module_rate_scratch_bytes() == 0, "no scratch before the first segment");

  run_group(2);
  const size_t small = module_rate_scratch_bytes();
  TEST_ASSERT(small > 0, "the first segment allocates the scratch");
  TEST_ASSERT(memory_category_bytes(MEM_UTILITY) - utility_init == small,
              "the scratch is the one MEM_UTILITY allocation the segment added");

  run_group(MAX_ROWS);
  const size_t large = module_rate_scratch_bytes();
  TEST_ASSERT(large > small, "a larger component grows the scratch");
  TEST_ASSERT(memory_category_bytes(MEM_UTILITY) - utility_init == large,
              "growing kept it one allocation");

  run_group(2);
  TEST_ASSERT(module_rate_scratch_bytes() == large, "a smaller component keeps the high water");

  module_system_cleanup();
  TEST_ASSERT(module_rate_scratch_bytes() == 0, "cleanup releases the scratch");
  TEST_ASSERT(memory_category_bytes(MEM_UTILITY) == utility_start,
              "cleanup releases the plan, the scratch and the phase configuration");
  return TEST_PASS;
}

/**
 * @test    test_scratch_capacity_rule
 * @brief   The capacity rule at, just below and just above the limit, and its growth
 */
int test_scratch_capacity_rule(void) {
  const size_t limit = 4096;

  TEST_ASSERT(rate_assembly_scratch_capacity(0, limit - 1, limit) == limit,
              "one byte below the limit rounds up to the limit");
  TEST_ASSERT(rate_assembly_scratch_capacity(0, limit, limit) == limit, "the limit fits");
  TEST_ASSERT(rate_assembly_scratch_capacity(0, limit + 1, limit) == 0,
              "one byte over the limit is refused");
  TEST_ASSERT(rate_assembly_scratch_capacity(limit, limit, limit) == limit,
              "a full scratch holds a request at the limit");
  TEST_ASSERT(rate_assembly_scratch_capacity(limit, limit + 1, limit) == 0,
              "a full scratch refuses one byte more");
  TEST_ASSERT(rate_assembly_scratch_capacity(8192, limit + 1, limit) == 0,
              "a request over the limit is refused even where the capacity would hold it");

  TEST_ASSERT(rate_assembly_scratch_capacity(0, 1000, limit) >= 1000 &&
                  rate_assembly_scratch_capacity(0, 1000, limit) <= 1024,
              "a first request is met, rounded to the carve alignment");
  TEST_ASSERT(rate_assembly_scratch_capacity(2048, 1000, limit) == 2048,
              "a request the scratch holds keeps its capacity");
  TEST_ASSERT(rate_assembly_scratch_capacity(2048, 2064, limit) == 3072,
              "growth is by half the capacity");
  TEST_ASSERT(rate_assembly_scratch_capacity(2048, 3584, limit) == 3584,
              "a request above the growth step is met exactly");
  TEST_ASSERT(rate_assembly_scratch_capacity(3072, 3088, limit) == limit,
              "growth is capped at the limit while the request fits");
  TEST_ASSERT(rate_assembly_scratch_capacity(0, 1001, 1001) == 1001,
              "a limit off the alignment is still not exceeded");
  return TEST_PASS;
}

/** The scratch limit the refusal's child body gives its own scratch */
static size_t refusal_limit = 0;
/** The scheme and check_purity the refusal's child body configures */
static int refusal_scheme = RATE_SCHEME_EXPLICIT;
static int refusal_purity = 0;
/** Tracked MEM_UTILITY bytes just before that segment */
static size_t refusal_utility_before = 0;

/** @brief At exit, report the MEM_UTILITY bytes the refused segment had added */
static void report_refusal_memory(void) {
  fprintf(stderr, "utility bytes added: %zu\n",
          memory_category_bytes(MEM_UTILITY) - refusal_utility_before);
}

/** @brief The invoker a direct rate_assembly_run() call needs */
static int invoke_law(const struct Module *module, const struct RateContext *ctx,
                      const struct Halo *halo, double *coefficients) {
  return module->rates(ctx, halo, coefficients);
}

/** @brief Child body: one segment of an eight-row group under a scratch of refusal_limit bytes */
static void scratch_limit_body(const char *unused) {
  (void)unused;
  static const int types[MAX_ROWS] = {0, 1, 2, 2, 2, 2, 2, 2};
  static const double cold[MAX_ROWS] = {2.0, 0.5, 1.0, 0.25, 3.0, 0.75, 1.5, 0.1};
  ensure_probes_registered();
  reset_rate_config();
  MimicConfig.RateIntegration.scheme = refusal_scheme;
  MimicConfig.RateIntegration.check_purity = refusal_purity;
  test_phase_add(RATE_PHASE, "central_reader", PROCESSING_MODE_RATES);
  if (module_system_init() != 0) {
    exit(2);
  }
  build_workspace(types, cold, MAX_ROWS);

  struct RateAssemblyScratch scratch = {.bytes = NULL, .capacity = 0, .limit = refusal_limit};
  struct RateStatistics stats;
  memset(&stats, 0, sizeof(stats));
  refusal_utility_before = memory_category_bytes(MEM_UTILITY);
  atexit(report_refusal_memory);
  rate_assembly_run(module_rate_plan(), &context, &workspace, &scratch, invoke_law, &stats);
}

/**
 * @brief   Require a refusal under @p limit, and read the bytes it asked for and added
 *
 * @p settings is the message's account of the scheme and check_purity in force,
 * and @p remedies everything it offers before the constant to raise, "" when
 * raising the constant is the only remedy.
 *
 * @return  true when the child was refused with the whole message
 */
static bool refused_under(size_t limit, const char *part, const char *settings,
                          const char *remedies, size_t *needed, size_t *added) {
  static char output[CHILD_CAPTURE_BYTES];
  char opening[256];
  char bound[128];
  refusal_limit = limit;
  snprintf(opening, sizeof(opening),
           "Rate phase '" RATE_PHASE "' at snapshot 5: a component of %d row(s) of the FoF group "
           "whose central has UniqueGalaxyID %d needs ",
           MAX_ROWS, ROW_ID_BASE);
  snprintf(bound, sizeof(bound), "more than the limit of %zu bytes per task", limit);
  if (expect_fatal_capture(NULL, scratch_limit_body, opening, bound, output, sizeof(output)) != 1) {
    return false;
  }
  char wanted[160];
  snprintf(wanted, sizeof(wanted), " bytes of rate scratch for %s, more", part);
  char advice[512];
  snprintf(advice, sizeof(advice),
           "bytes per task, with %s. A component is never split: %sraise "
           "RATE_SCRATCH_LIMIT_BYTES (src/include/constants.h) and rebuild",
           settings, remedies);
  const char *count = strstr(output, "needs ");
  const char *report = strstr(output, "utility bytes added: ");
  if (count == NULL || report == NULL || strstr(output, wanted) == NULL ||
      strstr(output, advice) == NULL) {
    fprintf(stderr, "  refusal without the expected part, advice '%s' or report:\n%s\n", advice,
            output);
    return false;
  }
  return sscanf(count, "needs %zu", needed) == 1 &&
         sscanf(report, "utility bytes added: %zu", added) == 1;
}

/**
 * @test    test_scratch_limit_refuses_both_reservations
 * @brief   Through the assembly, a small limit refuses a group's tables and then its workspace
 *
 * A component reserves its tables, then the tables with the integrator's share.
 * The byte counts are read from the refusals themselves: the limit set to the
 * tables' size lets the first reservation through and refuses the second, the
 * limit set to the second's size lets the segment run, and one byte less refuses
 * it. A refusal requests no memory beyond what earlier reservations took.
 *
 * Under the default settings the message offers only the constant to raise.
 * With the implicit scheme and check_purity on, it also offers check_purity off
 * at both reservations, and the explicit scheme only for the integrator's share.
 */
int test_scratch_limit_refuses_both_reservations(void) {
  static const char tables_part[] = "its tables";
  static const char whole_part[] = "its tables and the integrator's workspace";
  static const char defaults[] = "scheme explicit and check_purity false";
  static const char costly[] = "scheme implicit and check_purity true";
  static const char no_probe[] = "turn modules.rate_integration.check_purity off, or ";
  static const char no_probe_or_explicit[] =
      "turn modules.rate_integration.check_purity off, or use the explicit scheme "
      "(modules.rate_integration.scheme), or ";
  size_t tables = 0;
  size_t whole = 0;
  size_t added = 1;

  refusal_scheme = RATE_SCHEME_EXPLICIT;
  refusal_purity = 0;
  TEST_ASSERT(refused_under(1, tables_part, defaults, "", &tables, &added),
              "a limit of one byte refuses the tables, naming the group, bytes and limit");
  TEST_ASSERT(tables > 1 && added == 0, "refused before any memory was requested");

  TEST_ASSERT(refused_under(tables, whole_part, defaults, "", &whole, &added),
              "a limit of the tables' size refuses the integrator's share");
  TEST_ASSERT(whole > tables, "the whole component needs more than its tables");
  TEST_ASSERT(added == tables, "only the tables were allocated when the second refusal came");

  size_t again = 0;
  TEST_ASSERT(refused_under(whole - 1, whole_part, defaults, "", &again, &added),
              "one byte below the component's size is refused");
  TEST_ASSERT(again == whole, "the refusal names the same bytes");

  refusal_limit = whole;
  TEST_ASSERT_EQUAL(expect_success(NULL, scratch_limit_body), 1,
                    "a limit of exactly the component's size runs the segment");

  refusal_scheme = RATE_SCHEME_IMPLICIT;
  refusal_purity = 1;
  size_t probed_tables = 0;
  size_t probed_whole = 0;
  TEST_ASSERT(refused_under(1, tables_part, costly, no_probe, &probed_tables, &added),
              "the tables' refusal offers check_purity off, and not the scheme");
  TEST_ASSERT(probed_tables > tables, "the probe's copies count towards the tables");
  TEST_ASSERT(
      refused_under(probed_tables, whole_part, costly, no_probe_or_explicit, &probed_whole, &added),
      "the workspace's refusal offers check_purity off and the explicit scheme");
  TEST_ASSERT(probed_whole > whole, "the implicit scheme with the probe needs more");
  return TEST_PASS;
}

/* ==========================================================================
 * The discrete-phase ledger
 * ========================================================================== */

/** @brief Index of a conserved total by name, or -1 */
static int total_index(const char *name) {
  for (int t = 0; t < MIMIC_RESERVOIR_TOTAL_COUNT; t++) {
    if (strcmp(mimic_reservoir_total_names()[t], name) == 0) {
      return t;
    }
  }
  return -1;
}

/**
 * @test    test_ledger_hook_needs_a_rate_phase
 * @brief   With no rate phase the ledger's hook is never entered
 *
 * A discrete phase with a full-halo and a by-galaxy probe runs one substep: with
 * no rate phase the ledger checks no unit and no rate statistics exist; with a
 * rate phase beside it, the same phase is checked as two units (the full-halo
 * call and the by-galaxy pass), which shows the count is the hook's.
 */
int test_ledger_hook_needs_a_rate_phase(void) {
  static const int types[3] = {0, 1, 2};
  static const double cold[3] = {2.0, 0.5, 1.0};
  for (int with_rates = 0; with_rates <= 1; with_rates++) {
    reset_rate_config();
    reset_probes();
    if (with_rates) {
      test_phase_add(RATE_PHASE, "count_probe", PROCESSING_MODE_RATES);
    }
    test_phase_add("discrete", "context_saver", PROCESSING_MODE_FULL_HALO);
    test_phase_add("discrete", "fof_control", PROCESSING_MODE_BY_GALAXY);
    TEST_ASSERT_EQUAL(module_system_init(), 0, "the phases initialise");
    build_workspace(types, cold, 3);
    run_pipeline();
    if (with_rates) {
      TEST_ASSERT_EQUAL(module_discrete_ledger_units(), 2,
                        "with a rate phase the full-halo call and the by-galaxy pass are checked");
      TEST_ASSERT(module_rate_statistics() != NULL, "a rate phase has statistics");
    } else {
      TEST_ASSERT_EQUAL(discrete_phase_calls, 1, "the discrete phase ran");
      TEST_ASSERT_EQUAL(module_discrete_ledger_units(), 0,
                        "with no rate phase the ledger's hook is never entered");
      TEST_ASSERT(module_rate_statistics() == NULL, "no rate phase, no statistics");
    }
    release_case();
  }
  return TEST_PASS;
}

/** @brief Child body of test_ledger_counts_a_covered_change(): exits 0 when every count holds */
static void covered_change_body(const char *unused) {
  (void)unused;
  static const int types[2] = {0, 1};
  static const double cold[2] = {2.0, 0.5};
  ensure_probes_registered();
  reset_rate_config();
  reset_probes();
  producer_adds = 0.5;
  MimicConfig.SubSteps = 2;
  test_phase_add(RATE_PHASE, "count_probe", PROCESSING_MODE_RATES);
  test_phase_add("events", "ledger_producer", PROCESSING_MODE_FULL_HALO);
  test_phase_add("events", "ledger_consumer", PROCESSING_MODE_PER_EVENT);
  test_phase_add("events", "ledger_other", PROCESSING_MODE_FULL_HALO);
  if (module_system_init() != 0) {
    exit(2);
  }
  build_workspace(types, cold, 2);
  context.num_substeps = 2;
  run_pipeline();
  const struct RateStatistics *stats = module_rate_statistics();
  const int mass = total_index("rate_fixture_mass");
  const int tracer = total_index("rate_fixture_tracer");
  if (stats == NULL || mass < 0 || tracer < 0) {
    fprintf(stderr, "no statistics, or the fixture totals are missing\n");
    exit(3);
  }
  if (stats->counts.declared_changes[mass] != 2 || stats->counts.declared_changes[tracer] != 0 ||
      module_discrete_ledger_units() != 4) {
    fprintf(stderr,
            "declared changes: mass %llu (want 2, one per substep), tracer %llu (want 0); "
            "units %lld (want 4, two full-halo units per substep)\n",
            (unsigned long long)stats->counts.declared_changes[mass],
            (unsigned long long)stats->counts.declared_changes[tracer],
            (long long)module_discrete_ledger_units());
    exit(3);
  }
  release_case();
}

/**
 * @test    test_ledger_counts_a_covered_change
 * @brief   A producer's change is covered by its subscribed consumer's declaration, and counted
 *
 * Two substeps of [rates (count_probe), events (ledger_producer, ledger_consumer,
 * ledger_other)]: the producer adds mass undeclared, and the per-event consumer
 * that subscribes to it declares the mass total, so the run completes and the
 * mass total's declared-change count is one per substep; the tracer total's is
 * zero. ledger_other, a second unit after the producer's, changes nothing and
 * declares nothing: its before-sums are the producer unit's after-sums, so the
 * producer's change is not charged to it. The run is a child process, so a
 * unit wrongly charged ends only the child.
 */
int test_ledger_counts_a_covered_change(void) {
  TEST_ASSERT_EQUAL(expect_success(NULL, covered_change_body), 1,
                    "the covered change is counted once per substep, and the next unit is not "
                    "charged with it");
  return TEST_PASS;
}

/** @brief Child body: a consumer declaring the total beside an unrelated changing module */
static void unrelated_change_body(const char *unused) {
  (void)unused;
  static const int types[2] = {0, 1};
  static const double cold[2] = {2.0, 0.5};
  ensure_probes_registered();
  reset_rate_config();
  reset_probes();
  other_adds = 0.5;
  test_phase_add(RATE_PHASE, "count_probe", PROCESSING_MODE_RATES);
  test_phase_add("events", "ledger_producer", PROCESSING_MODE_FULL_HALO);
  test_phase_add("events", "ledger_consumer", PROCESSING_MODE_PER_EVENT);
  test_phase_add("events", "ledger_other", PROCESSING_MODE_FULL_HALO);
  if (module_system_init() != 0) {
    return;
  }
  build_workspace(types, cold, 2);
  run_pipeline();
}

/**
 * @test    test_ledger_declaration_covers_only_subscribed_producers
 * @brief   A consumer's declaration does not cover a full-halo module it does not subscribe to
 *
 * In one discrete phase, ledger_consumer declares the mass total and subscribes
 * to ledger_producer; ledger_other, an unrelated full-halo module, adds mass.
 * The run ends naming ledger_other, the phase and the total.
 */
int test_ledger_declaration_covers_only_subscribed_producers(void) {
  ensure_probes_registered();
  const int ok = expect_fatal(NULL, unrelated_change_body,
                              "Undeclared change to conserved total 'rate_fixture_mass' in phase "
                              "'events' by module 'ledger_other'",
                              "neither 'ledger_other' nor a per-event module");
  TEST_ASSERT_EQUAL(ok, 1, "an unrelated module's undeclared change is fatal, naming it");
  return TEST_PASS;
}

/** @brief Child body: the by-galaxy pass changes the mass total; @p arg "declared" adds a
 * declaring by-galaxy module to the phase */
static void by_galaxy_change_body(const char *arg) {
  static const int types[2] = {0, 1};
  static const double cold[2] = {2.0, 0.5};
  ensure_probes_registered();
  reset_rate_config();
  reset_probes();
  galaxy_adds = 0.25;
  test_phase_add(RATE_PHASE, "count_probe", PROCESSING_MODE_RATES);
  test_phase_add("galaxies", "ledger_galaxy", PROCESSING_MODE_BY_GALAXY);
  if (arg != NULL && strcmp(arg, "declared") == 0) {
    test_phase_add("galaxies", "ledger_galaxy_declarer", PROCESSING_MODE_BY_GALAXY);
  }
  if (module_system_init() != 0) {
    exit(2);
  }
  build_workspace(types, cold, 2);
  run_pipeline();
  const struct RateStatistics *stats = module_rate_statistics();
  /* Covered: one declared change for the one pass of the one substep. */
  exit(stats->counts.declared_changes[total_index("rate_fixture_mass")] == 1 ? 0 : 3);
}

/**
 * @test    test_ledger_by_galaxy_pass_is_one_unit
 * @brief   The by-galaxy pass is covered by any by-galaxy module of the phase, or fatal
 *
 * ledger_galaxy changes the mass total in the by-galaxy pass. Alone, the run
 * ends naming the phase's by-galaxy pass and the total; beside a by-galaxy
 * module that declares the total (and changes nothing), the pass is covered and
 * counted once.
 */
int test_ledger_by_galaxy_pass_is_one_unit(void) {
  ensure_probes_registered();
  const int fatal = expect_fatal(NULL, by_galaxy_change_body,
                                 "Undeclared change to conserved total 'rate_fixture_mass' in "
                                 "phase 'galaxies' by its process_by_galaxy pass",
                                 "modules 'ledger_galaxy'");
  TEST_ASSERT_EQUAL(fatal, 1, "an undeclared by-galaxy change is fatal, naming the pass");
  TEST_ASSERT_EQUAL(expect_success("declared", by_galaxy_change_body), 1,
                    "a declaring by-galaxy module covers the pass, and the change is counted");
  return TEST_PASS;
}

/** @brief Sum of the mass total's magnitudes over the workspace's active rows */
static double active_mass_magnitude(void) {
  double sum = 0.0;
  for (int64_t w = 0; w < workspace.count; w++) {
    const struct GalaxyData *g = workspace.halos[w].galaxy;
    if (g != NULL && workspace.halos[w].Type != 3) {
      sum += fabs(g->RateFixtureHot) + fabs(g->RateFixtureCold) + fabs(g->RateFixtureStars);
    }
  }
  return sum;
}

/** Sub-ulp exchanges of the rounding case: each moves a quarter of an ulp of the central's 1 */
#define SHUFFLE_COUNT 4000
#define SHUFFLE_AMOUNT 0x1p-55

/**
 * @brief   Child body: one discrete case beside a rate phase, selected by @p arg
 *
 * - "inf_undeclared": ledger_other makes the central's Cold +Inf, declaring nothing
 * - "inf_declared": ledger_producer does, and its subscribed consumer declares the total
 * - "inf_entering": the workspace starts with an infinite Stars on row 1 and ledger_other, in a
 *   phase that runs before the rate phase (which would refuse the value as a segment's start
 *   state), changes nothing
 * - "rearrange": ledger_shuffler moves 0.75 of the central's Cold 2 to row 1 once
 * - "rounding": ledger_shuffler moves SHUFFLE_AMOUNT from a central Cold of 1 to an empty
 *   row 1, SHUFFLE_COUNT times
 * - "relative": ledger_other adds 1e-9 of the mass total's magnitude, declaring nothing
 * - "retire": retire_undeclared retires row 2 while it holds Cold
 *
 * The discrete phase runs after the rate phase (before it for "inf_entering"), in one
 * substep. count_probe's coefficients are zero (no feed, no drain), so the rate phase
 * leaves every row exactly as set here and the discrete unit starts from it.
 */
static void ledger_case_body(const char *arg) {
  static const int types[3] = {0, 1, 2};
  static const double cold[3] = {2.0, 0.5, 1.0};
  const bool by_other = strcmp(arg, "inf_undeclared") == 0 || strcmp(arg, "relative") == 0 ||
                        strcmp(arg, "inf_entering") == 0;
  ensure_probes_registered();
  reset_rate_config();
  reset_probes();
  drain_rate = 0.0;
  const bool discrete_first = strcmp(arg, "inf_entering") == 0;
  if (!discrete_first) {
    test_phase_add(RATE_PHASE, "count_probe", PROCESSING_MODE_RATES);
  }
  if (by_other) {
    test_phase_add("events", "ledger_other", PROCESSING_MODE_FULL_HALO);
  } else if (strcmp(arg, "inf_declared") == 0) {
    test_phase_add("events", "ledger_producer", PROCESSING_MODE_FULL_HALO);
    test_phase_add("events", "ledger_consumer", PROCESSING_MODE_PER_EVENT);
  } else if (strcmp(arg, "retire") == 0) {
    test_phase_add("events", "retire_undeclared", PROCESSING_MODE_FULL_HALO);
  } else {
    test_phase_add("events", "ledger_shuffler", PROCESSING_MODE_FULL_HALO);
  }
  if (discrete_first) {
    test_phase_add(RATE_PHASE, "count_probe", PROCESSING_MODE_RATES);
  }
  if (module_system_init() != 0) {
    exit(2);
  }
  build_workspace(types, cold, 3);
  if (strcmp(arg, "inf_undeclared") == 0) {
    other_adds = INFINITY;
  } else if (strcmp(arg, "inf_declared") == 0) {
    producer_adds = INFINITY;
  } else if (strcmp(arg, "inf_entering") == 0) {
    workspace.halos[1].galaxy->RateFixtureStars = INFINITY;
  } else if (strcmp(arg, "relative") == 0) {
    other_adds = 1.0e-9 * active_mass_magnitude();
  } else if (strcmp(arg, "rearrange") == 0) {
    shuffle_count = 1;
    shuffle_amount = 0.75;
  } else if (strcmp(arg, "rounding") == 0) {
    workspace.halos[0].galaxy->RateFixtureCold = 1.0;
    workspace.halos[1].galaxy->RateFixtureCold = 0.0;
    workspace.halos[2].galaxy->RateFixtureCold = 0.0;
    shuffle_count = SHUFFLE_COUNT;
    shuffle_amount = SHUFFLE_AMOUNT;
  }
  run_pipeline();
  release_case();
}

/**
 * @test    test_ledger_refuses_a_non_finite_total
 * @brief   A total made infinite is fatal in the unit that made it, declared or not; one
 *          that enters the phase infinite is fatal too, reported as having entered
 *
 * Without the check an infinite after-sum gives an infinite tolerance and the
 * unit passes; a declared change is merely counted.
 */
int test_ledger_refuses_a_non_finite_total(void) {
  TEST_ASSERT_EQUAL(expect_fatal("inf_undeclared", ledger_case_body,
                                 "Conserved total 'rate_fixture_mass' is not finite after module "
                                 "'ledger_other' (process_full_halo, with the per-event modules "
                                 "its events trigger) in phase 'events'",
                                 "left conserved total 'rate_fixture_mass' not finite"),
                    1, "an undeclared change to +Inf is fatal, naming the module and total");
  TEST_ASSERT_EQUAL(expect_fatal("inf_declared", ledger_case_body,
                                 "Conserved total 'rate_fixture_mass' is not finite after module "
                                 "'ledger_producer'",
                                 "no changes_totals declaration covers"),
                    1, "a declared change to +Inf is fatal all the same");

  /* A total that is already infinite when the phase's first unit starts is not that unit's
   * doing: the message says it entered, not that the unit left it so. */
  char message[4096];
  TEST_ASSERT_EQUAL(
      expect_fatal_capture("inf_entering", ledger_case_body,
                           "Conserved total 'rate_fixture_mass' entered module 'ledger_other' "
                           "(process_full_halo, with the per-event modules its events trigger) "
                           "in phase 'events' not finite",
                           "left infinite or not a number before this phase", message,
                           sizeof(message)),
      1, "a total infinite before the first unit is fatal, naming the unit and the total");
  TEST_ASSERT(strstr(message, "not finite after") == NULL,
              "a total that entered the unit infinite is not blamed on the unit as left so");
  return TEST_PASS;
}

/**
 * @test    test_ledger_tolerance
 * @brief   Rearrangement and a unit's own rounding pass; a relative change of 1e-9 does not
 *
 * The rounding case moves a quarter of an ulp of 1 from the central to an empty
 * row SHUFFLE_COUNT times: the central keeps 1 (each subtraction rounds back to
 * it) while the other row gains every amount exactly, so the total drifts by
 * SHUFFLE_COUNT x 2^-55 of its magnitude, computed below. That is above the
 * summation bound 8u (n_F + 2) S_F (n_F = 9 entries of the mass total over three
 * rows) and below the floor 2^-40 S_F, so it passes only through the floor.
 */
int test_ledger_tolerance(void) {
  /* The rounding case's drift, by the same arithmetic the probe performs. */
  double central = 1.0;
  double other = 0.0;
  for (int k = 0; k < SHUFFLE_COUNT; k++) {
    central -= SHUFFLE_AMOUNT;
    other += SHUFFLE_AMOUNT;
  }
  const double magnitude = central + other; /* the other rows hold no mass in this case */
  const double drift = (central + other) - 1.0;
  const double summation_bound = 8.0 * 0x1p-53 * (9.0 + 2.0) * magnitude;
  TEST_ASSERT(drift > summation_bound, "the rounding case drifts beyond the summation bound");
  TEST_ASSERT(drift < 0x1p-40 * magnitude, "and stays under the floor");

  TEST_ASSERT_EQUAL(expect_success("rearrange", ledger_case_body), 1,
                    "a rearrangement between rows is not flagged");
  TEST_ASSERT_EQUAL(expect_success("rounding", ledger_case_body), 1,
                    "a conservative unit's own rounding under the floor is not flagged");
  TEST_ASSERT_EQUAL(expect_fatal("relative", ledger_case_body,
                                 "Undeclared change to conserved total 'rate_fixture_mass' in "
                                 "phase 'events' by module 'ledger_other'",
                                 "neither 'ledger_other' nor a per-event module"),
                    1, "an undeclared relative change of 1e-9 is caught");
  return TEST_PASS;
}

/**
 * @test    test_ledger_retired_row_with_content_is_a_loss
 * @brief   Retiring a row that holds content, undeclared, is fatal
 *
 * The ledger sums only active rows, so the retired row's Cold leaves the total;
 * retire_undeclared declares nothing, so the run ends naming it.
 */
int test_ledger_retired_row_with_content_is_a_loss(void) {
  TEST_ASSERT_EQUAL(expect_fatal("retire", ledger_case_body,
                                 "Undeclared change to conserved total 'rate_fixture_mass' in "
                                 "phase 'events' by module 'retire_undeclared'",
                                 "Discrete-phase ledger: phase 'events' changed conserved total"),
                    1, "a retired row's content is an undeclared loss");
  return TEST_PASS;
}

/* ==========================================================================
 * Step statistics
 * ========================================================================== */

/** @brief Sum of a histogram's counts */
static uint64_t histogram_sum(const uint64_t *bins, int count) {
  uint64_t sum = 0;
  for (int b = 0; b < count; b++) {
    sum += bins[b];
  }
  return sum;
}

/**
 * @test    test_step_statistics_arithmetic
 * @brief   The statistics count what ran: segments, law evaluations and histogram totals
 *
 * Three active rows over two substeps, once with count_probe (each row its own
 * component: six segments of one row) and once with central_reader (the group
 * one component: two segments of three rows), with the purity probe off. The
 * recorded segments equal the (component, substep) pairs, the recorded law
 * evaluations times the rows per component equal the counting law's calls,
 * and each histogram's counts sum to the segments.
 */
int test_step_statistics_arithmetic(void) {
  static const int types[3] = {0, 1, 2};
  static const double cold[3] = {2.0, 0.5, 1.0};
  struct {
    const char *module;
    int components;
    int rows_per_component;
  } cases[] = {{"count_probe", 3, 1}, {"central_reader", 1, 3}};
  for (size_t c = 0; c < sizeof(cases) / sizeof(cases[0]); c++) {
    reset_rate_config();
    reset_probes();
    feed_rate = 0.3;
    MimicConfig.SubSteps = 2;
    test_phase_add(RATE_PHASE, cases[c].module, PROCESSING_MODE_RATES);
    TEST_ASSERT_EQUAL(module_system_init(), 0, "the rate phase initialises");
    build_workspace(types, cold, 3);
    context.num_substeps = 2;
    run_pipeline();
    const struct RateStatistics *stats = module_rate_statistics();
    TEST_ASSERT(stats != NULL, "a rate phase has statistics");
    TEST_ASSERT(num_calls > 0 && num_calls < MAX_CALLS, "the probe counted its calls");
    TEST_ASSERT_EQUAL((int)stats->counts.segments, cases[c].components * 2,
                      "segments equal the (component, substep) pairs run");
    TEST_ASSERT_EQUAL((int)(stats->counts.law_evaluations * (uint64_t)cases[c].rows_per_component),
                      num_calls, "law evaluations times rows per component equal the calls");
    TEST_ASSERT(histogram_sum(stats->counts.k_max_histogram, RATE_STATS_K_MAX_BINS) ==
                    stats->counts.segments,
                "the K_max histogram sums to the segments");
    TEST_ASSERT(histogram_sum(stats->counts.accepted_steps_histogram, RATE_STATS_STEP_BINS) ==
                    stats->counts.segments,
                "the accepted-steps histogram sums to the segments");
    TEST_ASSERT(stats->maxima.accepted_steps > 0 &&
                    stats->maxima.accepted_steps <= stats->counts.accepted_steps,
                "the per-segment maximum lies within the total");
    TEST_ASSERT(stats->counts.accepted_steps_histogram[rate_statistics_step_bin(
                    stats->maxima.accepted_steps)] > 0,
                "the largest step count's bin is occupied");
    TEST_ASSERT(
        stats->counts.k_max_histogram[rate_statistics_k_max_bin(rate_statistics_max_k_max(stats))] >
            0,
        "the largest K_max's bin is occupied");
    release_case();
  }
  return TEST_PASS;
}

/**
 * @test    test_statistics_bins
 * @brief   The histogram bins: zero, underflow, octaves by binary exponent, overflow, bit length
 */
int test_statistics_bins(void) {
  TEST_ASSERT_EQUAL(rate_statistics_k_max_bin(0.0), RATE_STATS_K_MAX_ZERO_BIN, "zero");
  TEST_ASSERT_EQUAL(rate_statistics_k_max_bin(-0.0), RATE_STATS_K_MAX_ZERO_BIN, "negative zero");
  TEST_ASSERT_EQUAL(rate_statistics_k_max_bin(0x1p-65), RATE_STATS_K_MAX_UNDERFLOW_BIN,
                    "below the lowest octave");
  TEST_ASSERT_EQUAL(rate_statistics_k_max_bin(0x1p-64), RATE_STATS_K_MAX_FIRST_OCTAVE_BIN,
                    "the lowest octave starts at 2^-64");
  TEST_ASSERT_EQUAL(rate_statistics_k_max_bin(1.0), RATE_STATS_K_MAX_FIRST_OCTAVE_BIN + 64,
                    "1 is the start of octave 0");
  TEST_ASSERT_EQUAL(rate_statistics_k_max_bin(1.999), RATE_STATS_K_MAX_FIRST_OCTAVE_BIN + 64,
                    "octave 0 is [1, 2)");
  TEST_ASSERT_EQUAL(rate_statistics_k_max_bin(0.75), RATE_STATS_K_MAX_FIRST_OCTAVE_BIN + 63,
                    "octave -1 is [1/2, 1)");
  TEST_ASSERT_EQUAL(rate_statistics_k_max_bin(0x1.fffffffffffffp63),
                    RATE_STATS_K_MAX_OVERFLOW_BIN - 1, "the highest octave ends below 2^64");
  TEST_ASSERT_EQUAL(rate_statistics_k_max_bin(0x1p64), RATE_STATS_K_MAX_OVERFLOW_BIN,
                    "2^64 overflows");
  TEST_ASSERT_EQUAL(rate_statistics_k_max_bin(INFINITY), RATE_STATS_K_MAX_OVERFLOW_BIN,
                    "infinity overflows");
  TEST_ASSERT_EQUAL(rate_statistics_step_bin(0), 0, "no steps: bit length 0");
  TEST_ASSERT_EQUAL(rate_statistics_step_bin(1), 1, "one step: bit length 1");
  TEST_ASSERT_EQUAL(rate_statistics_step_bin(3), 2, "three steps: bit length 2");
  TEST_ASSERT_EQUAL(rate_statistics_step_bin(4), 3, "four steps: bit length 3");
  TEST_ASSERT_EQUAL(rate_statistics_step_bin(UINT64_MAX), 64, "the largest count: bit length 64");
  return TEST_PASS;
}

int main(void) {
  printf("%s", BLUE);
  printf("============================================================\n");
  printf("Test Suite: rate phase dispatch\n");
  printf("============================================================\n");
  printf("%s", NC);

  init_memory_system(0);
  initialize_error_handling(LOG_LEVEL_WARNING, NULL);
  ensure_probes_registered();

  TEST_RUN(test_rate_phase_startup_rules);
  TEST_RUN(test_refused_settings_accepted_at_their_limits);
  TEST_RUN(test_total_cycle_finder);
  TEST_RUN(test_gather_refuses_out_of_domain_start);
  TEST_RUN(test_per_galaxy_domain_isolates_rows);
  TEST_RUN(test_central_view);
  TEST_RUN(test_stripping_couples_the_group);
  TEST_RUN(test_row_mapping_with_retired_row_ahead_of_central);
  TEST_RUN(test_rows_draining_the_central_match_the_closed_form);
  TEST_RUN(test_overdrained_central_stays_non_negative);
  TEST_RUN(test_transfer_out_of_the_central_keeps_both_clocks);
  TEST_RUN(test_sentinel_central_gives_nothing);
  TEST_RUN(test_law_time_follows_each_rows_clock);
  TEST_RUN(test_sentinel_row_beside_a_positive_delta_row);
  TEST_RUN(test_sentinel_group_is_unchanged);
  TEST_RUN(test_invalid_dt_is_fatal);
  TEST_RUN(test_rate_law_cannot_emit_or_create);
  TEST_RUN(test_nan_law_is_fatal);
  TEST_RUN(test_tracer_bound_failure_names_its_fields);
  TEST_RUN(test_failure_file_holds_the_segment);
  TEST_RUN(test_failure_file_never_invents_coefficients);
  TEST_RUN(test_purity_probe_cost_and_order);
  TEST_RUN(test_purity_probe_catches_impure_laws);
  TEST_RUN(test_retired_row_leaves_the_next_segment);
  TEST_RUN(test_created_record_joins_at_zero);
  TEST_RUN(test_failure_names_the_evaluating_row);
  TEST_RUN(test_failure_names_the_satellite_and_the_central_donor);
  TEST_RUN(test_law_sees_observer_at_segment_start);
  TEST_RUN(test_per_galaxy_rows_match_rows_alone);
  TEST_RUN(test_scratch_is_one_high_water_allocation);
  TEST_RUN(test_scratch_capacity_rule);
  TEST_RUN(test_scratch_limit_refuses_both_reservations);
  TEST_RUN(test_ledger_hook_needs_a_rate_phase);
  TEST_RUN(test_ledger_counts_a_covered_change);
  TEST_RUN(test_ledger_declaration_covers_only_subscribed_producers);
  TEST_RUN(test_ledger_by_galaxy_pass_is_one_unit);
  TEST_RUN(test_ledger_refuses_a_non_finite_total);
  TEST_RUN(test_ledger_tolerance);
  TEST_RUN(test_ledger_retired_row_with_content_is_a_loss);
  TEST_RUN(test_step_statistics_arithmetic);
  TEST_RUN(test_statistics_bins);

  TEST_SUMMARY();
  return TEST_RESULT();
}
