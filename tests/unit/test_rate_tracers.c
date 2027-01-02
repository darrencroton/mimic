/**
 * @file    test_rate_tracers.c
 * @brief   Tracers, slaved sources and flux amounts in the rate integrator
 *
 * Validates: rate_integrate_segment() on hand-built components with tracer
 * entries and slaved sources: tracer dilution by a pristine source, a yield
 * slaved to a formation transfer against its closed forms, the tracer total's
 * closure, the yield-to-formed ratio, an empty donor, the tracer bound (the
 * growth of a tracer's excess over its parent, with credit for the excess at
 * the segment start), the segment's flux amounts as exact sums of the
 * committed amounts, a tracer leaving its total where the recipient has no
 * tracer, a tracer's error weight on its parent's total, a self-transfer that
 * commits nothing, the tracer bound on a zero-Delta segment and on a discrete
 * residue, a cross-row tracer move with mixed Delta, two tracers of one parent,
 * canonical order of the derived tracer moves, and the refusal of a slaved
 * chain. Under both schemes: a step that takes a tracer past its parent is
 * retried, a law that takes it past fails tracer_bound where it crosses, and
 * steps that add nothing to a start excess pass; fixed steps are checked at the
 * segment's end; a step's allowance counts the parent's inflow; an excess carried
 * into an empty recipient is held to one step's rounding; a sound drain of a
 * subnormal parent completes; and a failure that a tracer's rejection does not
 * cause keeps its own cause.
 *
 * Every expected value comes from a closed form written in this file, never
 * from the integrator; L, in tol_F, is a literal counted here for each
 * problem. Times are in normalised segment time tau, so a row with segment
 * length Delta has evolved for t = Delta at tau = 1. The error of a problem is
 * the largest absolute difference between a computed entry and its closed form
 * at tau = 1. Unless a case says otherwise the absolute tolerance is 1e-3 times
 * the relative tolerance. Each case prints its measured figures beside their
 * bounds.
 */

#define MAX_ENTRIES 16
#define MAX_FLUXES 16
#define MAX_ROWS 2
#define WORKSPACE_DOUBLES (1 << 14)

#include "../framework/test_framework.h"
#include "../framework/child_capture.h"
#include "../../src/core/rate_integrator.h"
#include "../../src/util/error.h"
#include "rate_test_support.h"

#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <time.h>

/* Test statistics (required for TEST_RUN macro) */
static int passed = 0;
static int failed = 0;

/** Start a one-row system: row 0 with segment length @p delta, @p num_totals totals. */
static void one_row_system(struct System *system, double delta, int num_totals) {
  system_init(system, 0, num_totals);
  add_row(system, delta);
}

/* ---------------------------------------------------------------------------
 * The yield problem and its closed forms
 * ------------------------------------------------------------------------- */

/* Yield problem constants: source s into G, formation G to S at k, yield y into Z; Delta. */
#define YIELD_SOURCE 0.4
#define YIELD_FORMATION 1.3
#define YIELD_FRACTION 0.02
#define YIELD_DELTA 3.0

/** Entry and flux indices of a built yield problem. */
struct Yield {
  int gas;       /* G, total 0 */
  int stars;     /* S, total 0 */
  int metals;    /* Z, tracer of G, total 1 */
  int star_z;    /* Z_S, tracer of S, total 1 */
  int source;    /* flux: s into G, or -1 */
  int formation; /* flux: G to S at k */
  int yield;     /* flux: y times formation into Z (slaved) */
};

/**
 * Yield: G (start g0) fed by an absolute source s (when @p source > 0), formation
 * G to S at k carrying Z to Z_S, and a yield of @p fraction slaved to formation
 * into Z. Fluxes are listed in declaration order, or reversed when @p reversed.
 */
static struct Yield build_yield(struct System *system, double g0, double z0, double source,
                                double fraction, int reversed) {
  struct Yield y = {.source = -1};
  one_row_system(system, YIELD_DELTA, 2);
  y.gas = add_reservoir(system, 0, g0);
  y.stars = add_reservoir(system, 0, 0.0);
  y.metals = add_tracer(system, 1, y.gas, z0);
  y.star_z = add_tracer(system, 1, y.stars, 0.0);
  if (!reversed) {
    if (source > 0.0) {
      y.source = add_flux(system, RATE_FLUX_SOURCE, RATE_END_EXTERNAL, y.gas, 0, -1, source);
    }
    y.formation = add_flux(system, RATE_FLUX_INTERNAL, y.gas, y.stars, 1, -1, YIELD_FORMATION);
    y.yield =
        add_flux(system, RATE_FLUX_SLAVED, RATE_END_EXTERNAL, y.metals, 2, y.formation, fraction);
  } else {
    /* The slaved source comes first and names index 1, the index formation takes next. */
    y.yield = add_flux(system, RATE_FLUX_SLAVED, RATE_END_EXTERNAL, y.metals, 2, 1, fraction);
    y.formation = add_flux(system, RATE_FLUX_INTERNAL, y.gas, y.stars, 1, -1, YIELD_FORMATION);
    if (source > 0.0) {
      y.source = add_flux(system, RATE_FLUX_SOURCE, RATE_END_EXTERNAL, y.gas, 0, -1, source);
    }
  }
  return y;
}

/** The yield problem's four closed forms at t = Delta, for start (g0, 0, z0, 0). */
struct YieldExact {
  double gas;
  double stars;
  double metals;
  double star_z;
};

/**
 * G = s/k + (G0 - s/k) e^(-kt); Z = Z0 e^(-kt) + y (s/k)(1 - e^(-kt)) + y k (G0 - s/k) t e^(-kt).
 * Mass and tracer totals then fix S = G0 + s t - G and Z_S = Z0 + y (S - S0) - Z, the
 * formed amount S - S0 = G0 + s t - G being what the yield is slaved to.
 */
static struct YieldExact yield_exact(double g0, double z0, double s) {
  const double k = YIELD_FORMATION;
  const double y = YIELD_FRACTION;
  const double t = YIELD_DELTA;
  const double decay = exp(-k * t);
  const double equilibrium = s / k;
  struct YieldExact exact;
  exact.gas = equilibrium + (g0 - equilibrium) * decay;
  exact.metals =
      z0 * decay + y * equilibrium * (1.0 - decay) + y * k * (g0 - equilibrium) * t * decay;
  exact.stars = g0 + s * t - exact.gas;
  exact.star_z = z0 + y * exact.stars - exact.metals;
  return exact;
}

static double yield_error(const struct System *system, const struct Yield *y,
                          const struct YieldExact *exact) {
  const double *x = system->state;
  return fmax(fmax(fabs(x[y->gas] - exact->gas), fabs(x[y->metals] - exact->metals)),
              fmax(fabs(x[y->stars] - exact->stars), fabs(x[y->star_z] - exact->star_z)));
}

/* ---------------------------------------------------------------------------
 * Tests
 * ------------------------------------------------------------------------- */

/**
 * @test    A pristine source dilutes a tracer without changing its content
 *
 * Parent G0 = 1 fed by a pristine source of 0.5, tracer Z0 = 0.02, Delta = 3,
 * default tolerances. Expected: Z/G at tau = 1 equals Z0/(G0 + 0.5 Delta) to
 * 1e-12 relative, and no tracer amount enters or leaves the tracer's total.
 */
static int test_dilution_concentration(void) {
  struct System system;
  one_row_system(&system, 3.0, 2);
  const int gas = add_reservoir(&system, 0, 1.0);
  const int metals = add_tracer(&system, 1, gas, 0.02);
  add_flux(&system, RATE_FLUX_SOURCE, RATE_END_EXTERNAL, gas, 0, -1, 0.5);
  struct RateIntegratorSettings settings;
  rate_integrator_default_settings(&settings);
  struct Run run;
  TEST_ASSERT(run_segment(&system, NULL, &settings, &run) == 0, "workspace too small");
  TEST_ASSERT(run.cause == RATE_CAUSE_NONE, "dilution segment failed");

  const double expected = 0.02 / (1.0 + 0.5 * 3.0);
  const double concentration = system.state[metals] / system.state[gas];
  const double relative = fabs(concentration - expected) / expected;
  printf("  dilution: Z/G = %.17g, expected %.17g, relative error %.3e (bound 1e-12)\n",
         concentration, expected, relative);
  TEST_ASSERT(relative <= 1e-12, "dilution concentration off by more than 1e-12 relative");
  TEST_ASSERT(run.source[1] == 0.0 && run.sink[1] == 0.0,
              "a pristine source moved tracer content into or out of the tracer total");
  return 0;
}

/**
 * @test    A yield slaved to formation meets the closed forms of G and Z
 *
 * G0 = 1, Z0 = 0.01, source 0.4 into G, formation G to S at k = 1.3, yield 0.02
 * slaved to formation into Z, Delta = 3, relative tolerance 1e-8. Expected: G,
 * Z, S and Z_S each within 10 x the relative tolerance of their closed forms.
 */
static int test_yield_closed_forms(void) {
  struct System system;
  const struct Yield y = build_yield(&system, 1.0, 0.01, YIELD_SOURCE, YIELD_FRACTION, 0);
  const struct RateIntegratorSettings settings = adaptive_settings(1e-8);
  struct Run run;
  TEST_ASSERT(run_segment(&system, NULL, &settings, &run) == 0, "workspace too small");
  TEST_ASSERT(run.cause == RATE_CAUSE_NONE, "yield segment failed");

  const struct YieldExact exact = yield_exact(1.0, 0.01, YIELD_SOURCE);
  const double gas_error = fabs(system.state[y.gas] - exact.gas);
  const double metals_error = fabs(system.state[y.metals] - exact.metals);
  const double error = yield_error(&system, &y, &exact);
  printf("  yield: |G - exact| = %.3e, |Z - exact| = %.3e, all four entries %.3e "
         "(bound 1e-7), %lld accepted steps\n",
         gas_error, metals_error, error, (long long)run.outcome.stats.accepted_steps);
  TEST_ASSERT(error <= 10.0 * 1e-8, "yield problem misses its closed forms");
  return 0;
}

/**
 * @test    The tracer total of the yield problem closes with the yield as its source
 *
 * Expected: the tracer total (Z + Z_S) records the yield as its external source
 * and no sink, and changes by that source within tol_F.
 */
static int test_yield_tracer_total_closes(void) {
  struct System system;
  const struct Yield y = build_yield(&system, 1.0, 0.01, YIELD_SOURCE, YIELD_FRACTION, 0);
  const double start = system.state[y.metals] + system.state[y.star_z];
  const double start_magnitude = fabs(system.state[y.metals]) + fabs(system.state[y.star_z]);
  const struct RateIntegratorSettings settings = adaptive_settings(1e-8);
  struct Run run;
  TEST_ASSERT(run_segment(&system, NULL, &settings, &run) == 0, "workspace too small");
  TEST_ASSERT(run.cause == RATE_CAUSE_NONE, "yield segment failed");

  const double end = system.state[y.metals] + system.state[y.star_z];
  const double drift = fabs((end - start) - (run.source[1] - run.sink[1]));
  /* L = 2: G and Z each carry two terms (a source or yield in, formation or its move out). */
  const double tolerance = closure_tolerance(2, run.outcome.stats.accepted_steps, 2,
                                             start_magnitude, run.source[1], run.sink[1]);
  printf("  tracer total: source %.17g, sink %.3g, drift %.3e (tol_F %.3e)\n", run.source[1],
         run.sink[1], drift, tolerance);
  TEST_ASSERT(run.source[1] > 0.0 && run.sink[1] == 0.0,
              "the tracer total's external amounts are not the yield alone");
  TEST_ASSERT(drift <= tolerance, "the tracer total does not close within tol_F");
  return 0;
}

/**
 * @test    The yield amount is 0.02 x the formed amount
 *
 * The formed amount is formation's flux amount over the segment; the yield
 * amount is the tracer total's source. Expected: |yield - 0.02 formed| <= 8u
 * N_acc (0.02 formed).
 */
static int test_yield_amount_matches_formed(void) {
  struct System system;
  const struct Yield y = build_yield(&system, 1.0, 0.01, YIELD_SOURCE, YIELD_FRACTION, 0);
  const struct RateIntegratorSettings settings = adaptive_settings(1e-8);
  static struct Run run;
  TEST_ASSERT(run_segment(&system, NULL, &settings, &run) == 0, "workspace too small");
  TEST_ASSERT(run.cause == RATE_CAUSE_NONE, "yield segment failed");

  const double expected = YIELD_FRACTION * run.flux[y.formation];
  const double difference = fabs(run.source[1] - expected);
  const double bound =
      8.0 * UNIT_ROUNDOFF * (double)run.outcome.stats.accepted_steps * fabs(expected);
  printf("  yield %.17g against 0.02 x formed %.17g: difference %.3e (bound %.3e)\n", run.source[1],
         expected, difference, bound);
  TEST_ASSERT(difference <= bound, "the yield amount departs from 0.02 x the formed amount");
  return 0;
}

/**
 * @test    An empty donor stays finite and meets the closed forms
 *
 * The yield problem with G0 = Z0 = 0. Expected: every committed value, step,
 * weight, error norm, external amount and flux amount finite, and every entry
 * within 10 x the relative tolerance of its closed form.
 */
static int test_empty_donor(void) {
  struct System system;
  const struct Yield y = build_yield(&system, 0.0, 0.0, YIELD_SOURCE, YIELD_FRACTION, 0);
  struct RateIntegratorSettings settings = adaptive_settings(1e-8);
  struct AttemptLog log;
  attach_log(&settings, &log, &system);
  struct Run run;
  TEST_ASSERT(run_segment(&system, NULL, &settings, &run) == 0, "workspace too small");
  TEST_ASSERT(run.cause == RATE_CAUSE_NONE, "empty-donor segment failed");

  int finite = !log.non_finite;
  for (int i = 0; i < system.num_entries; i++) {
    finite = finite && isfinite(system.state[i]);
  }
  for (int t = 0; t < system.num_totals; t++) {
    finite = finite && isfinite(run.source[t]) && isfinite(run.sink[t]);
  }
  for (int f = 0; f < system.num_fluxes; f++) {
    finite = finite && isfinite(run.flux[f]);
  }
  const struct YieldExact exact = yield_exact(0.0, 0.0, YIELD_SOURCE);
  const double error = yield_error(&system, &y, &exact);
  printf("  empty donor: error %.3e (bound 1e-7), formed %.17g, %lld attempts, all finite: %s\n",
         error, run.flux[y.formation], (long long)log.count, finite ? "yes" : "no");
  TEST_ASSERT(finite, "an empty donor produced a value that is not finite");
  TEST_ASSERT(error <= 10.0 * 1e-8, "empty-donor problem misses its closed forms");
  return 0;
}

/**
 * @test    The tracer bound limits the growth of a tracer's excess over its parent
 *
 * (a) The yield problem with a yield of 0.5 and no source: Z - G = e^(-kt) (Z0 -
 * G0 + 0.5 k t) > 0 at t = 3, from Z0 below G0. Expected: cause tracer_bound
 * naming Z, its total and the yield, a detail saying the tracer has sources of
 * its own, and the state untouched. (b) An over-full donor: G0 = 1 with Z0 = 2
 * (an excess of 1), formation G to S at 1.3 into S0 = 0 with Z_S0 = 0, Delta =
 * 3, no source: Z - G = e^(-1.3 t) stays below its start excess, but Z_S - S = 1
 * - e^(-1.3 t) grows from none. Expected: tracer_bound naming Z_S alone, with a
 * detail saying it has no sources of its own, and the state untouched. (c) A
 * tracer started above its parent whose excess falls: G0 = 1 with Z0 = 2,
 * drained by a sink at 1.3, Delta = 3, relative tolerance 1e-8. Expected:
 * success, with G = e^(-1.3 t) and Z = 2 e^(-1.3 t) within 10 x the relative
 * tolerance.
 */
static int test_tracer_bound(void) {
  struct System system;
  const struct Yield y = build_yield(&system, 1.0, 0.01, 0.0, 0.5, 0);
  double before[MAX_ENTRIES];
  memcpy(before, system.state, sizeof(before));
  const struct RateIntegratorSettings settings = adaptive_settings(1e-8);
  static struct Run run;
  TEST_ASSERT(run_segment(&system, NULL, &settings, &run) == 0, "workspace too small");
  const struct RateFailure *failure = &run.outcome.failure;
  printf("  yield 0.5: cause %s, entry %d, flux %d, total %d, detail \"%s\"\n",
         rate_cause_name(run.cause), failure->entry, failure->flux, failure->total,
         failure->detail);
  TEST_ASSERT(run.cause == RATE_CAUSE_TRACER_BOUND, "a yield of 0.5 did not fail tracer_bound");
  TEST_ASSERT(strcmp(rate_cause_name(run.cause), "tracer_bound") == 0, "wrong cause name");
  TEST_ASSERT(failure->entry == y.metals && failure->flux == y.yield && failure->total == 1,
              "the failure does not name the tracer, its total and its yield");
  TEST_ASSERT(strstr(failure->detail, "has sources of its own") != NULL,
              "the detail does not say the tracer has sources of its own");
  TEST_ASSERT(memcmp(before, system.state, sizeof(before)) == 0,
              "a tracer_bound failure changed the caller's state");

  one_row_system(&system, YIELD_DELTA, 2);
  const int gas = add_reservoir(&system, 0, 1.0);
  const int stars = add_reservoir(&system, 0, 0.0);
  add_tracer(&system, 1, gas, 2.0);
  const int star_metals = add_tracer(&system, 1, stars, 0.0);
  add_flux(&system, RATE_FLUX_INTERNAL, gas, stars, 0, -1, YIELD_FORMATION);
  memcpy(before, system.state, sizeof(before));
  TEST_ASSERT(run_segment(&system, NULL, &settings, &run) == 0, "workspace too small");
  printf("  over-full donor: cause %s, entry %d, flux %d, detail \"%s\"\n",
         rate_cause_name(run.cause), failure->entry, failure->flux, failure->detail);
  TEST_ASSERT(run.cause == RATE_CAUSE_TRACER_BOUND, "a tracer overtaking its parent passed");
  TEST_ASSERT(failure->entry == star_metals && failure->flux == -1 && failure->total == 1,
              "the failure does not name the overtaking tracer alone");
  TEST_ASSERT(strstr(failure->detail, "has no sources of its own") != NULL &&
                  strstr(failure->detail, "has sources of its own") == NULL,
              "the detail does not say the tracer has no sources of its own");
  TEST_ASSERT(memcmp(before, system.state, sizeof(before)) == 0,
              "a tracer_bound failure changed the caller's state");

  one_row_system(&system, YIELD_DELTA, 2);
  const int drained = add_reservoir(&system, 0, 1.0);
  const int drained_metals = add_tracer(&system, 1, drained, 2.0);
  add_flux(&system, RATE_FLUX_SINK, drained, RATE_END_EXTERNAL, 0, -1, YIELD_FORMATION);
  TEST_ASSERT(run_segment(&system, NULL, &settings, &run) == 0, "workspace too small");
  const double decay = exp(-YIELD_FORMATION * YIELD_DELTA);
  const double error =
      fmax(fabs(system.state[drained] - decay), fabs(system.state[drained_metals] - 2.0 * decay));
  printf("  tracer above a drained parent: cause %s, Z - G = %.3e (start excess 1), error %.3e "
         "(bound 1e-7)\n",
         rate_cause_name(run.cause), system.state[drained_metals] - system.state[drained], error);
  TEST_ASSERT(run.cause == RATE_CAUSE_NONE, "a tracer whose excess fell failed the tracer bound");
  TEST_ASSERT(error <= 10.0 * 1e-8, "the drained parent and tracer miss their closed forms");
  return 0;
}

/**
 * @test    A segment's flux amounts are the sums of its committed amounts, bit for bit
 *
 * The yield problem at relative tolerance 1e-8. Expected: formation's and the
 * yield's flux amounts each equal the sum, in step order, of the committed
 * amounts the attempt reports give for that flux; the source's flux amount
 * equals the mass total's external source and the yield's the tracer total's,
 * each the only external inflow of its total, bit for bit.
 */
static int test_flux_amounts_sum_committed_amounts(void) {
  struct System system;
  const struct Yield y = build_yield(&system, 1.0, 0.01, YIELD_SOURCE, YIELD_FRACTION, 0);
  struct RateIntegratorSettings settings = adaptive_settings(1e-8);
  struct AttemptLog log;
  attach_log(&settings, &log, &system);
  log.watched[0] = y.formation;
  log.watched[1] = y.yield;
  static struct Run run;
  TEST_ASSERT(run_segment(&system, NULL, &settings, &run) == 0, "workspace too small");
  TEST_ASSERT(run.cause == RATE_CAUSE_NONE, "yield segment failed");
  TEST_ASSERT(!log.null_amounts, "an accepted attempt reported no committed amounts");

  printf("  formed %.17g, sum of committed amounts %.17g; yielded %.17g, sum %.17g; source "
         "%.17g, mass total's source %.17g\n",
         run.flux[y.formation], log.sum[0], run.flux[y.yield], log.sum[1], run.flux[y.source],
         run.source[0]);
  TEST_ASSERT(memcmp(&run.flux[y.formation], &log.sum[0], sizeof(double)) == 0,
              "formation's flux amount differs from the sum of its committed amounts");
  TEST_ASSERT(memcmp(&run.flux[y.yield], &log.sum[1], sizeof(double)) == 0,
              "the yield's flux amount differs from the sum of its committed amounts");
  TEST_ASSERT(memcmp(&run.flux[y.source], &run.source[0], sizeof(double)) == 0,
              "the source's flux amount differs from the mass total's external source");
  TEST_ASSERT(memcmp(&run.flux[y.yield], &run.source[1], sizeof(double)) == 0,
              "the yield's flux amount differs from the tracer total's external source");
  return 0;
}

/**
 * @test    A tracer leaves its total where the recipient has no tracer of that total
 *
 * G0 = 1 with tracer Z0 = 0.05; formation G to S at 1.3, where S has no tracer,
 * and a sink out of G at 0.4; Delta = 3, relative tolerance 1e-8. Expected: Z =
 * Z0 e^(-1.7 t) and the tracer total's sink Z0 (1 - e^(-1.7 t)), each within 10
 * x the relative tolerance, no tracer source, and the tracer total within tol_F.
 */
static int test_tracer_without_recipient_tracer_is_a_sink(void) {
  struct System system;
  one_row_system(&system, 3.0, 2);
  const int gas = add_reservoir(&system, 0, 1.0);
  const int stars = add_reservoir(&system, 0, 0.0);
  const int metals = add_tracer(&system, 1, gas, 0.05);
  add_flux(&system, RATE_FLUX_INTERNAL, gas, stars, 0, -1, 1.3);
  add_flux(&system, RATE_FLUX_SINK, gas, RATE_END_EXTERNAL, 1, -1, 0.4);
  const struct RateIntegratorSettings settings = adaptive_settings(1e-8);
  struct Run run;
  TEST_ASSERT(run_segment(&system, NULL, &settings, &run) == 0, "workspace too small");
  TEST_ASSERT(run.cause == RATE_CAUSE_NONE, "segment failed");

  const double decay = exp(-1.7 * 3.0);
  const double metals_error = fabs(system.state[metals] - 0.05 * decay);
  const double sink_error = fabs(run.sink[1] - 0.05 * (1.0 - decay));
  const double drift = fabs((system.state[metals] - 0.05) - (run.source[1] - run.sink[1]));
  /* L = 2: G carries formation and the sink out, Z their two tracer moves. */
  const double tolerance =
      closure_tolerance(2, run.outcome.stats.accepted_steps, 1, 0.05, run.source[1], run.sink[1]);
  printf("  |Z - exact| = %.3e, |sink - exact| = %.3e (bound 1e-7); drift %.3e (tol_F %.3e)\n",
         metals_error, sink_error, drift, tolerance);
  TEST_ASSERT(metals_error <= 10.0 * 1e-8, "the tracer misses its closed form");
  TEST_ASSERT(sink_error <= 10.0 * 1e-8, "the tracer total's sink misses its closed form");
  TEST_ASSERT(run.source[1] == 0.0, "the tracer total gained a source");
  TEST_ASSERT(drift <= tolerance, "the tracer total does not close within tol_F");
  return 0;
}

/** G0 = 1 to S0 = 1 at k = 3 over Delta = 3, with trace tracers of both when @p traced. */
static void build_traced_formation(struct System *system, int traced) {
  one_row_system(system, 3.0, 2);
  const int gas = add_reservoir(system, 0, 1.0);
  const int stars = add_reservoir(system, 0, 1.0);
  add_flux(system, RATE_FLUX_INTERNAL, gas, stars, 0, -1, 3.0);
  if (traced) {
    add_tracer(system, 1, gas, 1e-9);
    add_tracer(system, 1, stars, 1e-9);
  }
}

/**
 * @test    A tracer is weighed on its parent's total, not its own
 *
 * G0 = S0 = 1, G to S at k = 3, Delta = 3, relative tolerance 1e-6, once bare
 * and once with tracers of 1e-9 in both. A tracer's error is about 1e-9 of its
 * parent's, and its weight's scale is its parent's total (G + S = 2), so it
 * never sets the norm. Expected: bit-identical attempt sequences and end states
 * of G and S. Weighed on its own total (about 2e-9) it would set the norm once
 * G has decayed below the absolute term, and change the sequence.
 */
static int test_tracer_weighed_on_parent_total(void) {
  struct System bare;
  struct System traced;
  build_traced_formation(&bare, 0);
  build_traced_formation(&traced, 1);
  static struct AttemptLog bare_log;
  static struct AttemptLog traced_log;
  struct RateIntegratorSettings bare_settings = adaptive_settings(1e-6);
  struct RateIntegratorSettings traced_settings = adaptive_settings(1e-6);
  attach_log(&bare_settings, &bare_log, &bare);
  attach_log(&traced_settings, &traced_log, &traced);
  struct Run bare_run;
  struct Run traced_run;
  TEST_ASSERT(run_segment(&bare, NULL, &bare_settings, &bare_run) == 0, "workspace too small");
  TEST_ASSERT(run_segment(&traced, NULL, &traced_settings, &traced_run) == 0,
              "workspace too small");
  TEST_ASSERT(bare_run.cause == RATE_CAUSE_NONE && traced_run.cause == RATE_CAUSE_NONE,
              "formation segment failed");

  printf("  without tracers: %lld attempts; with tracers: %lld attempts\n",
         (long long)bare_log.count, (long long)traced_log.count);
  TEST_ASSERT(same_sequence(&bare_log, &traced_log), "trace tracers changed the step sequence");
  TEST_ASSERT(memcmp(bare.state, traced.state, 2 * sizeof(double)) == 0,
              "trace tracers changed the end state of their parents");
  return 0;
}

/**
 * @test    A self-transfer commits nothing: its flux amount, its reported amounts and its yield
 *
 * G0 = 1 with tracer Z0 = 0.01, S with tracer Z_S; formation G to S at 1.3, a
 * transfer G to G at 0.7 (both ends one entry), and a yield of 0.02 slaved to
 * the self-transfer into Z; Delta = 3, relative tolerance 1e-8. Expected: the
 * self-transfer's flux amount and the sum of its reported committed amounts are
 * both exactly 0, formation's flux amount equals the sum of its reported
 * amounts bit for bit, the tracer total gains no source, and Z = Z0 e^(-1.3 t)
 * within 10 x the relative tolerance.
 */
static int test_self_transfer_commits_nothing(void) {
  struct System system;
  one_row_system(&system, 3.0, 2);
  const int gas = add_reservoir(&system, 0, 1.0);
  const int stars = add_reservoir(&system, 0, 0.0);
  const int metals = add_tracer(&system, 1, gas, 0.01);
  add_tracer(&system, 1, stars, 0.0);
  const int formation = add_flux(&system, RATE_FLUX_INTERNAL, gas, stars, 0, -1, 1.3);
  const int self = add_flux(&system, RATE_FLUX_INTERNAL, gas, gas, 1, -1, 0.7);
  add_flux(&system, RATE_FLUX_SLAVED, RATE_END_EXTERNAL, metals, 2, self, 0.02);
  struct RateIntegratorSettings settings = adaptive_settings(1e-8);
  struct AttemptLog log;
  attach_log(&settings, &log, &system);
  log.watched[0] = self;
  log.watched[1] = formation;
  static struct Run run;
  TEST_ASSERT(run_segment(&system, NULL, &settings, &run) == 0, "workspace too small");
  TEST_ASSERT(run.cause == RATE_CAUSE_NONE, "self-transfer segment failed");

  const double zero = 0.0;
  const double metals_error = fabs(system.state[metals] - 0.01 * exp(-1.3 * 3.0));
  printf("  self-transfer flux amount %.17g, sum of its reported amounts %.17g; formed %.17g, "
         "sum %.17g; tracer source %.3g; |Z - exact| = %.3e (bound 1e-7)\n",
         run.flux[self], log.sum[0], run.flux[formation], log.sum[1], run.source[1], metals_error);
  TEST_ASSERT(memcmp(&run.flux[self], &zero, sizeof(double)) == 0,
              "the self-transfer's flux amount is not exactly zero");
  TEST_ASSERT(memcmp(&log.sum[0], &zero, sizeof(double)) == 0,
              "the self-transfer's reported committed amounts are not exactly zero");
  TEST_ASSERT(memcmp(&run.flux[formation], &log.sum[1], sizeof(double)) == 0,
              "formation's flux amount differs from the sum of its committed amounts");
  TEST_ASSERT(run.source[1] == 0.0, "a yield slaved to a self-transfer moved content");
  TEST_ASSERT(metals_error <= 10.0 * 1e-8, "the tracer misses its closed form");
  return 0;
}

/** G0 = 1 to S at 1.3 with tracers Z (start @p z0) and Z_S, on one row of Delta = 0. */
static void build_zero_delta(struct System *system, double z0) {
  one_row_system(system, 0.0, 2);
  const int gas = add_reservoir(system, 0, 1.0);
  const int stars = add_reservoir(system, 0, 0.0);
  add_tracer(system, 1, gas, z0);
  add_tracer(system, 1, stars, 0.0);
  add_flux(system, RATE_FLUX_INTERNAL, gas, stars, 0, -1, 1.3);
}

/**
 * @test    A segment with every Delta zero passes its unchanged state, whatever the tracers' excess
 *
 * The segment takes no step and evaluates no law, so N_acc = 0 and each
 * tracer's bound is its own start excess. Expected: Z0 = 0.5, 1 (equal to its
 * parent) and 1.5 (above it) all succeed with the state bitwise unchanged and
 * every external amount and the flux amount, each seeded with a sentinel before
 * the run, exactly zero; no case evaluates a law or takes a step.
 */
static int test_zero_delta_tracer_bound(void) {
  const double starts[] = {0.5, 1.0, 1.5};
  struct System system;
  static struct Run run;
  const struct RateIntegratorSettings settings = adaptive_settings(1e-8);
  for (int c = 0; c < 3; c++) {
    build_zero_delta(&system, starts[c]);
    double before[MAX_ENTRIES];
    memcpy(before, system.state, sizeof(before));
    for (int t = 0; t < MAX_TOTALS; t++) {
      run.source[t] = 42.0;
      run.sink[t] = 42.0;
    }
    run.flux[0] = 42.0;
    TEST_ASSERT(run_segment(&system, NULL, &settings, &run) == 0, "workspace too small");
    printf("  Delta = 0, Z0 = %.2f: cause %s, %lld law evaluations, %lld steps\n", starts[c],
           rate_cause_name(run.cause), (long long)run.evaluations,
           (long long)run.outcome.stats.accepted_steps);
    TEST_ASSERT(run.cause == RATE_CAUSE_NONE, "a zero-Delta segment failed its unchanged state");
    TEST_ASSERT(memcmp(before, system.state, sizeof(before)) == 0,
                "a zero-Delta segment changed the state");
    TEST_ASSERT(run.source[0] == 0.0 && run.sink[0] == 0.0 && run.source[1] == 0.0 &&
                    run.sink[1] == 0.0,
                "a zero-Delta segment reported a non-zero external amount");
    TEST_ASSERT(run.flux[0] == 0.0, "a zero-Delta segment reported a non-zero flux amount");
    TEST_ASSERT(run.evaluations == 0 && run.outcome.stats.law_evaluations == 0 &&
                    run.outcome.stats.accepted_steps == 0,
                "a zero-Delta segment evaluated a law or took a step");
  }
  return 0;
}

/**
 * @test    A discrete phase's tracer residue on an empty parent passes a segment
 *
 * Row 0, Delta = 3: G = 0 exactly with its tracer Z = 1.48e-19, the residue
 * x -= (x / g) g leaves, and no flux into or out of G; H = 1 drained at 1.3, so
 * the segment takes steps. Expected: success, G and Z bitwise unchanged, at
 * least one accepted step, and H within 10 x the relative tolerance of
 * e^(-1.3 t). A bound on the tracer's level rather than on the growth of its
 * excess would fail this segment, since Theta_G = 0.
 */
static int test_discrete_residue_passes_tracer_bound(void) {
  struct System system;
  one_row_system(&system, 3.0, 2);
  const int gas = add_reservoir(&system, 0, 0.0);
  const int metals = add_tracer(&system, 1, gas, 1.48e-19);
  const int hot = add_reservoir(&system, 0, 1.0);
  add_flux(&system, RATE_FLUX_SINK, hot, RATE_END_EXTERNAL, 0, -1, 1.3);
  const struct RateIntegratorSettings settings = adaptive_settings(1e-8);
  static struct Run run;
  TEST_ASSERT(run_segment(&system, NULL, &settings, &run) == 0, "workspace too small");
  const double error = fabs(system.state[hot] - exp(-1.3 * 3.0));
  printf("  residue Z = %.3g on G = 0: cause %s, %lld accepted steps, |H - exact| = %.3e (bound "
         "1e-7)\n",
         system.state[metals], rate_cause_name(run.cause),
         (long long)run.outcome.stats.accepted_steps, error);
  TEST_ASSERT(run.cause == RATE_CAUSE_NONE, "a residue on an empty parent failed the tracer bound");
  TEST_ASSERT(system.state[gas] == 0.0 && system.state[metals] == 1.48e-19,
              "a parent and tracer with no flux changed");
  TEST_ASSERT(run.outcome.stats.accepted_steps > 0, "the segment took no step");
  TEST_ASSERT(error <= 10.0 * 1e-8, "the drained reservoir misses its closed form");
  return 0;
}

/* Cross-row problem: satellite gas G to the central's H at k_s on the satellite's clock, H
 * drained at k_c on the central's; each carries a tracer. */
#define CROSS_K_SATELLITE 1.7
#define CROSS_K_CENTRAL 0.9
#define CROSS_DELTA_SATELLITE 1.4
#define CROSS_DELTA_CENTRAL 1.25

/**
 * @test    A tracer follows a cross-row transfer on its donor's clock, with mixed Delta
 *
 * Central (row 0, Delta 1.25): H0 = 0.8 with tracer Z_H0 = 0.004, H drained at
 * 0.9. Satellite (row 1, Delta 1.4): G0 = 0.6 with tracer Z_G0 = 0.012, G to the
 * central's H at 1.7 (a to_record: central transfer). Relative tolerance 1e-8.
 * With a = 1.7 x 1.4 and b = 0.9 x 1.25: G = G0 e^(-a), Z_G = Z_G0 e^(-a), H = H0
 * e^(-b) + a G0 (e^(-a) - e^(-b)) / (b - a), and Z_H the same with the tracer's
 * starts. Expected: every entry within 10 x the relative tolerance; the tracer
 * total's sink, the tracer leaving with H's drain, within 10 x the relative
 * tolerance of (Z_G0 + Z_H0) - Z_G - Z_H with no source; the tracer total within
 * tol_F.
 */
static int test_cross_row_tracer_move(void) {
  struct System system;
  one_row_system(&system, CROSS_DELTA_CENTRAL, 2);
  const double h0 = 0.8;
  const double zh0 = 0.004;
  const double g0 = 0.6;
  const double zg0 = 0.012;
  const int hot = add_reservoir(&system, 0, h0);
  const int hot_z = add_tracer(&system, 1, hot, zh0);
  add_row(&system, CROSS_DELTA_SATELLITE);
  const int gas = add_reservoir(&system, 0, g0);
  const int gas_z = add_tracer(&system, 1, gas, zg0);
  add_flux(&system, RATE_FLUX_INTERNAL, gas, hot, 0, -1, CROSS_K_SATELLITE);
  add_flux(&system, RATE_FLUX_SINK, hot, RATE_END_EXTERNAL, 1, -1, CROSS_K_CENTRAL);
  const struct RateIntegratorSettings settings = adaptive_settings(1e-8);
  struct Run run;
  TEST_ASSERT(run_segment(&system, NULL, &settings, &run) == 0, "workspace too small");
  TEST_ASSERT(run.cause == RATE_CAUSE_NONE, "cross-row segment failed");

  const double a = CROSS_K_SATELLITE * CROSS_DELTA_SATELLITE;
  const double b = CROSS_K_CENTRAL * CROSS_DELTA_CENTRAL;
  const double transit = (exp(-a) - exp(-b)) / (b - a);
  const double exact_g = g0 * exp(-a);
  const double exact_zg = zg0 * exp(-a);
  const double exact_h = h0 * exp(-b) + a * g0 * transit;
  const double exact_zh = zh0 * exp(-b) + a * zg0 * transit;
  const double *x = system.state;
  const double error = fmax(fmax(fabs(x[gas] - exact_g), fabs(x[gas_z] - exact_zg)),
                            fmax(fabs(x[hot] - exact_h), fabs(x[hot_z] - exact_zh)));
  const double sink_error = fabs(run.sink[1] - ((zg0 + zh0) - exact_zg - exact_zh));
  const double drift = fabs(((x[gas_z] + x[hot_z]) - (zh0 + zg0)) - (run.source[1] - run.sink[1]));
  /* L = 2: H and Z_H each carry an inflow from the satellite and their drain out. */
  const double tolerance = closure_tolerance(2, run.outcome.stats.accepted_steps, 2, zh0 + zg0,
                                             run.source[1], run.sink[1]);
  printf("  cross-row: error %.3e, |tracer sink - exact| = %.3e (bound 1e-7); drift %.3e "
         "(tol_F %.3e)\n",
         error, sink_error, drift, tolerance);
  TEST_ASSERT(error <= 10.0 * 1e-8, "the cross-row problem misses its closed forms");
  TEST_ASSERT(sink_error <= 10.0 * 1e-8, "the tracer total's sink misses its closed form");
  TEST_ASSERT(run.source[1] == 0.0, "the tracer total gained a source");
  TEST_ASSERT(drift <= tolerance, "the tracer total does not close within tol_F");
  return 0;
}

/**
 * @test    Two tracers of one parent move to the recipient's tracers of their own totals
 *
 * G0 = 1 with metals Z0 = 0.02 (total 1) and dust D0 = 0.005 (total 2); S0 = 0.5
 * with its dust (0.003) listed before its metals (0.01); G to S at 1.3, Delta =
 * 3, relative tolerance 1e-8. Expected: each tracer of G decays as e^(-1.3 t),
 * each tracer of S gains what the same-total tracer of G lost, every entry
 * within 10 x the relative tolerance, and both tracer totals within tol_F with
 * no external amount.
 */
static int test_two_tracers_on_one_parent(void) {
  struct System system;
  one_row_system(&system, 3.0, 3);
  const double z0 = 0.02;
  const double d0 = 0.005;
  const double zs0 = 0.01;
  const double ds0 = 0.003;
  const int gas = add_reservoir(&system, 0, 1.0);
  const int metals = add_tracer(&system, 1, gas, z0);
  const int dust = add_tracer(&system, 2, gas, d0);
  const int stars = add_reservoir(&system, 0, 0.5);
  const int star_dust = add_tracer(&system, 2, stars, ds0);
  const int star_metals = add_tracer(&system, 1, stars, zs0);
  add_flux(&system, RATE_FLUX_INTERNAL, gas, stars, 0, -1, 1.3);
  const struct RateIntegratorSettings settings = adaptive_settings(1e-8);
  struct Run run;
  TEST_ASSERT(run_segment(&system, NULL, &settings, &run) == 0, "workspace too small");
  TEST_ASSERT(run.cause == RATE_CAUSE_NONE, "two-tracer segment failed");

  const double decay = exp(-1.3 * 3.0);
  const double *x = system.state;
  double error = fabs(x[gas] - decay);
  error = fmax(error, fabs(x[stars] - (0.5 + (1.0 - decay))));
  error = fmax(error, fabs(x[metals] - z0 * decay));
  error = fmax(error, fabs(x[dust] - d0 * decay));
  error = fmax(error, fabs(x[star_metals] - (zs0 + z0 * (1.0 - decay))));
  error = fmax(error, fabs(x[star_dust] - (ds0 + d0 * (1.0 - decay))));
  const double metals_drift = fabs((x[metals] + x[star_metals]) - (z0 + zs0));
  const double dust_drift = fabs((x[dust] + x[star_dust]) - (d0 + ds0));
  /* L = 1: every entry carries one term, formation or one of its tracer moves. */
  const int64_t accepted = run.outcome.stats.accepted_steps;
  const double metals_tolerance = closure_tolerance(1, accepted, 2, z0 + zs0, 0.0, 0.0);
  const double dust_tolerance = closure_tolerance(1, accepted, 2, d0 + ds0, 0.0, 0.0);
  printf("  two tracers: error %.3e (bound 1e-7); metals drift %.3e (tol_F %.3e), dust drift "
         "%.3e (tol_F %.3e)\n",
         error, metals_drift, metals_tolerance, dust_drift, dust_tolerance);
  TEST_ASSERT(error <= 10.0 * 1e-8, "the two-tracer problem misses its closed forms");
  TEST_ASSERT(run.source[1] == 0.0 && run.sink[1] == 0.0 && run.source[2] == 0.0 &&
                  run.sink[2] == 0.0,
              "a tracer total gained an external amount");
  TEST_ASSERT(metals_drift <= metals_tolerance && dust_drift <= dust_tolerance,
              "a tracer total does not close within tol_F");
  return 0;
}

/**
 * @test    Derived tracer moves follow canonical order, not the caller's flux order
 *
 * The yield problem with its fluxes listed in reverse. Expected: the end state
 * and the external amounts bit-identical to the declaration-order run.
 */
static int test_tracer_moves_order_independent(void) {
  struct System forward;
  struct System reversed;
  build_yield(&forward, 1.0, 0.01, YIELD_SOURCE, YIELD_FRACTION, 0);
  build_yield(&reversed, 1.0, 0.01, YIELD_SOURCE, YIELD_FRACTION, 1);
  const struct RateIntegratorSettings settings = adaptive_settings(1e-8);
  struct Run forward_run;
  struct Run reversed_run;
  TEST_ASSERT(run_segment(&forward, NULL, &settings, &forward_run) == 0, "workspace too small");
  TEST_ASSERT(run_segment(&reversed, NULL, &settings, &reversed_run) == 0, "workspace too small");
  TEST_ASSERT(forward_run.cause == RATE_CAUSE_NONE && reversed_run.cause == RATE_CAUSE_NONE,
              "yield segment failed");
  TEST_ASSERT(memcmp(forward.state, reversed.state, sizeof(forward.state)) == 0,
              "reversing the flux list changed the end state");
  const size_t written = (size_t)forward.num_totals * sizeof(double);
  TEST_ASSERT(memcmp(forward_run.source, reversed_run.source, written) == 0 &&
                  memcmp(forward_run.sink, reversed_run.sink, written) == 0,
              "reversing the flux list changed the external amounts");
  return 0;
}

/** Integrate a component whose slaved source names another slaved source as its master. */
static void run_slaved_chain(const char *arg) {
  (void)arg;
  static struct System system;
  const struct Yield y = build_yield(&system, 1.0, 0.01, YIELD_SOURCE, YIELD_FRACTION, 0);
  add_flux(&system, RATE_FLUX_SLAVED, RATE_END_EXTERNAL, y.star_z, 3, y.yield, 0.1);
  const struct RateIntegratorSettings settings = adaptive_settings(1e-6);
  struct Run run;
  (void)run_segment(&system, NULL, &settings, &run);
}

/**
 * @test    A slaved chain is refused
 *
 * Slaved sources are one level deep. Expected: a slaved source whose master is
 * another slaved source is fatal, naming the rule.
 */
static int test_slaved_chain_refused(void) {
  TEST_ASSERT(expect_fatal(NULL, run_slaved_chain, "slaved source", "one level deep") == 1,
              "a slaved chain was not refused");
  return 0;
}

/* ---------------------------------------------------------------------------
 * The tracer bound of a step, under both schemes
 * ------------------------------------------------------------------------- */

static const enum RateScheme schemes[2] = {RATE_SCHEME_EXPLICIT, RATE_SCHEME_IMPLICIT};
static const char *const scheme_names[2] = {"explicit", "implicit"};

/** Default tolerances and budgets under @p scheme. */
static struct RateIntegratorSettings scheme_settings(enum RateScheme scheme) {
  struct RateIntegratorSettings settings;
  rate_integrator_default_settings(&settings);
  settings.scheme = scheme;
  return settings;
}

/**
 * One tracer followed over the accepted steps, with the bound this file writes
 * for each: z - p <= e + 8u (L + 2) (p + inflow into p + e), p, z and e = max(0,
 * z - p) at the step start; and the positivity rejections as they are reported.
 */
struct StepWatch {
  int parent;
  int tracer;
  int l;
  double x_parent; /* step-start contents */
  double x_tracer;
  int64_t accepted;
  int64_t broken;     /* accepted steps that broke the bound */
  int64_t positivity; /* positivity rejections reported with a negative error and weight */
};

/** Follow the watched pair of a component whose parent has no inflow. */
static void watch_step(void *data, const struct RateAttempt *attempt) {
  struct StepWatch *watch = data;
  if (!attempt->accepted) {
    watch->positivity += attempt->rejection == RATE_REJECTION_POSITIVITY &&
                         attempt->error_norm < 0.0 && attempt->min_weight < 0.0;
    return;
  }
  const double excess = fmax(0.0, watch->x_tracer - watch->x_parent);
  const double bound =
      excess + 8.0 * UNIT_ROUNDOFF * (double)(watch->l + 2) * (watch->x_parent + excess);
  watch->x_parent = attempt->state[watch->parent];
  watch->x_tracer = attempt->state[watch->tracer];
  watch->accepted++;
  watch->broken += !(watch->x_tracer - watch->x_parent <= bound);
}

/* Overshoot problem: contents of the trace parent and of the reservoir that sets the scale of
 * the error weight, and the source's rate into an empty tracer. */
#define OVERSHOOT_PARENT 1e-7
#define OVERSHOOT_SCALE 1.0
#define OVERSHOOT_SOURCE 3e-7

/**
 * Entry 1 is the parent, entry 2 its tracer: the parent drains at 1 + 6 tau^2
 * (flux 0), and the source into the tracer (flux 1) vanishes as it reaches the parent.
 */
static int overshoot_law(const struct Probe *probe, double tau, const double *x, double *k) {
  (void)probe;
  k[0] = 1.0 + 6.0 * tau * tau;
  k[1] = (x[2] < x[1]) ? OVERSHOOT_SOURCE * (1.0 - x[2] / x[1]) : 0.0;
  return 0;
}

/**
 * @test    A step that takes a tracer past its parent is retried shorter, under both schemes
 *
 * A trace parent p = 1e-7 drained at 1 + 6 tau^2, whose tracer starts empty
 * and has a source 3e-7 (1 - z/p): c = z/p obeys c' = (3e-7 / p)(1 - c), so z < p
 * at all times. A reservoir of 1 in the parent's total sets the error scale, so
 * the error control does not see the pair and a long step takes z past p.
 * Expected, under each scheme: success, at least one positivity rejection,
 * every one reported with a negative error norm and weight, and z within the
 * tracer bound of p at every accepted step.
 */
static int test_overshooting_step_is_retried(void) {
  for (int j = 0; j < 2; j++) {
    struct System system;
    one_row_system(&system, 1.0, 2);
    add_reservoir(&system, 0, OVERSHOOT_SCALE);
    const int parent = add_reservoir(&system, 0, OVERSHOOT_PARENT);
    const int tracer = add_tracer(&system, 1, parent, 0.0);
    add_flux(&system, RATE_FLUX_SINK, parent, RATE_END_EXTERNAL, 0, -1, 0.0);
    add_flux(&system, RATE_FLUX_SOURCE, RATE_END_EXTERNAL, tracer, 1, -1, 0.0);
    struct RateIntegratorSettings settings = scheme_settings(schemes[j]);
    /* L: the tracer's source and its move; under the implicit scheme the row's three entries. */
    struct StepWatch watch = {.parent = parent,
                              .tracer = tracer,
                              .l = (schemes[j] == RATE_SCHEME_IMPLICIT) ? 3 : 2,
                              .x_parent = OVERSHOOT_PARENT,
                              .x_tracer = 0.0};
    settings.on_attempt = watch_step;
    settings.attempt_data = &watch;
    struct Probe probe = law_probe(overshoot_law);
    static struct Run run;
    TEST_ASSERT(run_segment(&system, &probe, &settings, &run) == 0, "workspace too small");
    const struct RateStepStats *stats = &run.outcome.stats;
    printf("  overshoot, %s: cause %s, %lld accepted, %lld positivity and %lld error rejections, "
           "%lld accepted steps past the bound\n",
           scheme_names[j], rate_cause_name(run.cause), (long long)stats->accepted_steps,
           (long long)stats->positivity_rejections, (long long)stats->error_rejections,
           (long long)watch.broken);
    TEST_ASSERT(run.cause == RATE_CAUSE_NONE, "a tracer only a long step overshoots failed");
    TEST_ASSERT(stats->positivity_rejections > 0, "no step was retried");
    TEST_ASSERT(watch.positivity == stats->positivity_rejections,
                "a positivity rejection was reported with an error norm or a weight");
    TEST_ASSERT(watch.accepted == stats->accepted_steps && watch.broken == 0,
                "an accepted step took the tracer past its bound");
  }
  return 0;
}

/** Entries and flux of the crossing problem: a constant parent, its tracer and its source. */
struct Crossing {
  int parent;
  int tracer;
  int source;
};

/** A parent of 1 without fluxes, its tracer from @p start, and a source @p rate into the tracer. */
static struct Crossing build_crossing(struct System *system, double delta, double start,
                                      double rate) {
  struct Crossing crossing;
  one_row_system(system, delta, 2);
  crossing.parent = add_reservoir(system, 0, 1.0);
  crossing.tracer = add_tracer(system, 1, crossing.parent, start);
  crossing.source =
      add_flux(system, RATE_FLUX_SOURCE, RATE_END_EXTERNAL, crossing.tracer, 0, -1, rate);
  return crossing;
}

/**
 * @test    A law that takes a tracer past its parent within the segment fails tracer_bound
 *
 * z = start + rate Delta tau against a constant parent of 1 crosses it at tau =
 * (1 - start) / (rate Delta). Start 0.99, seven rates from 0.013 to 2, Delta 1 and
 * 3, under each scheme, and a tracer started at its parent. Expected of each:
 * tracer_bound within the budgets, naming the tracer, its row, its total, its
 * source and the detail, tau within 1e-6 of the crossing, a positive step, and the
 * state untouched. The retries end at the step budget where the shortest steps
 * add less than the rounding a step is allowed (the slower crossings, such as rate
 * 0.02 at Delta 3), at the minimum step (the faster ones, such as rate 2 from
 * 0.99), and at the rejection budget from a tracer at its parent, which rate 0.02
 * at Delta 1 reaches in one step of 1/2.
 */
static int test_crossing_law_fails_tracer_bound(void) {
  static const struct {
    double start;
    double rate;
    double delta;
  } cases[] = {{0.99, 0.013, 1.0}, {0.99, 0.013, 3.0}, {0.99, 0.02, 1.0}, {0.99, 0.02, 3.0},
               {0.99, 0.03, 1.0},  {0.99, 0.03, 3.0},  {0.99, 0.05, 1.0}, {0.99, 0.05, 3.0},
               {0.99, 0.1, 1.0},   {0.99, 0.1, 3.0},   {0.99, 0.5, 1.0},  {0.99, 0.5, 3.0},
               {0.99, 2.0, 1.0},   {0.99, 2.0, 3.0},   {1.0, 2.0, 1.0}};
  for (int j = 0; j < 2; j++) {
    const struct RateIntegratorSettings settings = scheme_settings(schemes[j]);
    int at_step_budget = 0;
    int at_minimum_step = 0;
    int at_rejection_budget = 0;
    for (size_t i = 0; i < sizeof(cases) / sizeof(cases[0]); i++) {
      struct System system;
      const struct Crossing crossing =
          build_crossing(&system, cases[i].delta, cases[i].start, cases[i].rate);
      double before[MAX_ENTRIES];
      memcpy(before, system.state, sizeof(before));
      static struct Run run;
      const clock_t begin = clock();
      TEST_ASSERT(run_segment(&system, NULL, &settings, &run) == 0, "workspace too small");
      const double milliseconds = 1e3 * (double)(clock() - begin) / (double)CLOCKS_PER_SEC;
      const struct RateFailure *failure = &run.outcome.failure;
      const struct RateStepStats *stats = &run.outcome.stats;
      const double expected = (1.0 - cases[i].start) / (cases[i].rate * cases[i].delta);
      printf("  crossing, %s, start %.2f, rate %.3f, Delta %.0f: cause %s, tau %.10f (crossing "
             "%.10f), step %.2e, %lld accepted, %lld rejected, %.1f ms\n",
             scheme_names[j], cases[i].start, cases[i].rate, cases[i].delta,
             rate_cause_name(run.cause), failure->tau, expected, failure->step,
             (long long)stats->accepted_steps, (long long)stats->rejected_steps, milliseconds);
      TEST_ASSERT(run.cause == RATE_CAUSE_TRACER_BOUND, "a crossing did not fail tracer_bound");
      TEST_ASSERT(failure->entry == crossing.tracer && failure->flux == crossing.source &&
                      failure->row == 0 && failure->total == 1,
                  "the failure does not name the tracer, its row, its total and its source");
      TEST_ASSERT(strstr(failure->detail, "has sources of its own") != NULL,
                  "the detail does not say the tracer has sources of its own");
      TEST_ASSERT(fabs(failure->tau - expected) <= 1e-6, "tau is not where the tracer crosses");
      TEST_ASSERT(failure->step > 0.0, "the failure gives no step");
      TEST_ASSERT(memcmp(before, system.state, sizeof(before)) == 0,
                  "a tracer_bound failure changed the caller's state");
      const int64_t attempts = stats->accepted_steps + stats->rejected_steps;
      TEST_ASSERT(attempts <= settings.max_steps_per_segment, "the step budget was exceeded");
      if (attempts == settings.max_steps_per_segment) {
        at_step_budget++;
      } else if (failure->step < 0x1p-46) {
        at_minimum_step++;
      } else {
        at_rejection_budget++;
      }
    }
    printf("  crossings, %s: %d ended at the step budget, %d at the minimum step, %d at the "
           "rejection budget\n",
           scheme_names[j], at_step_budget, at_minimum_step, at_rejection_budget);
    TEST_ASSERT(at_step_budget > 0 && at_minimum_step > 0 && at_rejection_budget > 0,
                "the crossings do not end in all three ways");
  }
  return 0;
}

/** Flux 1, a source into the parent, at 0.18 tau^2: the parent is 1 + 0.06 tau^3. */
static int late_growth_law(const struct Probe *probe, double tau, const double *x, double *k) {
  (void)probe;
  (void)x;
  k[1] = 0.18 * tau * tau;
  return 0;
}

/**
 * @test    A crossing that adaptive steps cannot get past fails, though the tracer falls back
 *
 * z = 0.99 + 0.05 tau against p = 1 + 0.06 tau^3: z passes p before tau = 1/4,
 * and ends at 1.04 below 1.06. Expected: tracer_bound before tau = 1/4 under each
 * scheme with adaptive steps, and success with 16 fixed steps, which are
 * checked at the segment's end alone.
 */
static int test_crossing_that_falls_back(void) {
  for (int j = 0; j < 2; j++) {
    for (int64_t fixed_steps = 0; fixed_steps <= 16; fixed_steps += 16) {
      struct System system;
      const struct Crossing crossing = build_crossing(&system, 1.0, 0.99, 0.05);
      add_flux(&system, RATE_FLUX_SOURCE, RATE_END_EXTERNAL, crossing.parent, 1, -1, 0.0);
      struct RateIntegratorSettings settings = scheme_settings(schemes[j]);
      settings.fixed_steps = fixed_steps;
      struct Probe probe = law_probe(late_growth_law);
      static struct Run run;
      TEST_ASSERT(run_segment(&system, &probe, &settings, &run) == 0, "workspace too small");
      printf("  falls back, %s, %s steps: cause %s, tau %.6f, end z - p = %.3g\n", scheme_names[j],
             fixed_steps > 0 ? "fixed" : "adaptive", rate_cause_name(run.cause),
             run.outcome.failure.tau,
             system.state[crossing.tracer] - system.state[crossing.parent]);
      if (fixed_steps > 0) {
        TEST_ASSERT(run.cause == RATE_CAUSE_NONE, "fixed steps failed a tracer that fell back");
      } else {
        TEST_ASSERT(run.cause == RATE_CAUSE_TRACER_BOUND && run.outcome.failure.tau < 0.25,
                    "adaptive steps did not fail where the tracer passes its parent");
      }
    }
  }
  return 0;
}

/** Flux 0 is a source S (1 - z/p) into the tracer (entry 1) of entry 0, S its constant. */
static int vanishing_law(const struct Probe *probe, double tau, const double *x, double *k) {
  (void)probe;
  (void)tau;
  k[0] = (x[1] < x[0]) ? k[0] * (1.0 - x[1] / x[0]) : 0.0;
  return 0;
}

/**
 * @test    A step that adds nothing to a tracer's excess cures its rejection
 *
 * A trace parent of 1e-7 whose empty tracer has a source S (1 - z/p), beside a
 * reservoir of 1 held by a source and a sink of 2e5, which needs more steps than
 * the default budget allows. A step may leave the tracer a rounding error above its
 * parent, where its source is zero and it stays. Expected, explicit scheme, S =
 * 0.03, 0.1, 0.3, 1 and 3: at least one positivity rejection, then step_budget
 * naming the stiff reservoir and its sink.
 */
static int test_step_that_adds_no_excess_cures(void) {
  static const double strengths[] = {0.03, 0.1, 0.3, 1.0, 3.0};
  const struct RateIntegratorSettings settings = scheme_settings(RATE_SCHEME_EXPLICIT);
  for (size_t i = 0; i < sizeof(strengths) / sizeof(strengths[0]); i++) {
    struct System system;
    one_row_system(&system, 1.0, 2);
    const int parent = add_reservoir(&system, 0, 1e-7);
    const int tracer = add_tracer(&system, 1, parent, 0.0);
    const int stiff = add_reservoir(&system, 0, 1.0);
    add_flux(&system, RATE_FLUX_SOURCE, RATE_END_EXTERNAL, tracer, 0, -1, strengths[i]);
    const int sink = add_flux(&system, RATE_FLUX_SINK, stiff, RATE_END_EXTERNAL, 1, -1, 2e5);
    add_flux(&system, RATE_FLUX_SOURCE, RATE_END_EXTERNAL, stiff, 2, -1, 2e5);
    struct Probe probe = law_probe(vanishing_law);
    static struct Run run;
    TEST_ASSERT(run_segment(&system, &probe, &settings, &run) == 0, "workspace too small");
    const struct RateFailure *failure = &run.outcome.failure;
    printf("  stiff neighbour, S = %.2f: cause %s, tau %.3f, entry %d, flux %d, %lld accepted, "
           "%lld positivity rejections\n",
           strengths[i], rate_cause_name(run.cause), failure->tau, failure->entry, failure->flux,
           (long long)run.outcome.stats.accepted_steps,
           (long long)run.outcome.stats.positivity_rejections);
    TEST_ASSERT(run.outcome.stats.positivity_rejections > 0, "no step was retried");
    TEST_ASSERT(run.cause == RATE_CAUSE_STEP_BUDGET, "a cured rejection took the budget's cause");
    TEST_ASSERT(failure->entry == stiff && failure->flux == sink,
                "the failure does not name the stiff reservoir and its sink");
  }
  return 0;
}

/** Flux 1 drains at 1e4 for tau near 1/4, which a first step of 1 does not see, else not at all. */
static int late_drain_law(const struct Probe *probe, double tau, const double *x, double *k) {
  (void)probe;
  (void)x;
  k[1] = (fabs(tau - 0.25) < 0.01) ? 1e4 : 0.0;
  return 0;
}

/**
 * Fluxes 0 to 2: the constant source into the tracer, at tau < 0.001 only, a sink
 * at 1 / x on entry 2, which empties it, and the constant sink of entry 3.
 */
static int early_source_law(const struct Probe *probe, double tau, const double *x, double *k) {
  (void)probe;
  k[0] = (tau < 0.001) ? k[0] : 0.0;
  k[1] = 1.0 / x[2];
  return 0;
}

/**
 * Flux 0 is a source of its constant times tau^3 into the tracer (entry 1), flux 1 a
 * drain of 1e16 on entry 2 while z is within 1e-4 of 0.99 + 0.05 / 64, else none.
 */
static int state_drain_law(const struct Probe *probe, double tau, const double *x, double *k) {
  (void)probe;
  k[0] *= tau * tau * tau;
  k[1] = (fabs(x[1] - (0.99 + 0.05 / 64.0)) < 1e-4) ? 1e16 : 0.0;
  return 0;
}

/**
 * @test    A failure that a tracer's rejection does not cause keeps its own cause
 *
 * Four segments, explicit scheme, each with a tracer's rejection first. (a) The
 * crossing problem at a rate of 2 beside a reservoir whose drain only the second
 * attempt meets: the first attempt is a tracer's rejection, the second a rejection by the
 * drain, and two rejections are allowed. Expected: rejection_budget, naming the
 * reservoir and its drain. (b) The crossing problem at a rate of 0.015 with two
 * attempts: a step of 1 takes z to 1.005 and is rejected, a step of 1/2 takes
 * it to 0.9975. Expected: step_budget at tau = 1/2, naming the latest limiter,
 * the tracer and its source. (c) A trace parent of 1e-7 whose tracer starts at
 * 0.99 of it with a source that only a step's first stage sees, beside a
 * reservoir of 0.6 that a sink at 1 / x empties at tau = 0.6 and a trace
 * reservoir drained at 18, which caps the first step at 0.1. Expected, with the
 * rejection budget out of the way: without the source the first attempt is
 * accepted, with it the first is rejected and the second, half as long, accepted;
 * then a failure by tau = 0.6 that is not tracer_bound and names the emptied
 * reservoir and its sink. Rounding decides which cause it is, so none is asserted.
 * (d) z = 0.99 + 0.05 tau^4 / 4 at tolerances of 0.1 beside a reservoir of 1: a step
 * of 1 takes z past its parent, and a step of 1/2 ends at 0.99 + 0.05 / 64, which no
 * stage meets and which turns on a drain whose step cap is below the minimum step.
 * Expected: one rejection, one accepted step, then step_underflow at tau = 1/2,
 * naming the drained reservoir and its drain. In (b) and (d) nothing but the
 * accepted step clears the tracer's rejection.
 */
static int test_other_failures_keep_their_cause(void) {
  struct System system;
  static struct Run run;
  static struct AttemptLog log;
  const struct RateFailure *failure = &run.outcome.failure;

  build_crossing(&system, 1.0, 0.99, 2.0);
  const int drained = add_reservoir(&system, 0, 1.0);
  const int drain = add_flux(&system, RATE_FLUX_SINK, drained, RATE_END_EXTERNAL, 1, -1, 0.0);
  struct RateIntegratorSettings settings = scheme_settings(RATE_SCHEME_EXPLICIT);
  settings.max_rejections_per_step = 2;
  struct Probe late_drain = law_probe(late_drain_law);
  TEST_ASSERT(run_segment(&system, &late_drain, &settings, &run) == 0, "workspace too small");
  printf("  a drain's rejection after a tracer's: cause %s, entry %d, flux %d, %lld positivity "
         "rejections\n",
         rate_cause_name(run.cause), failure->entry, failure->flux,
         (long long)run.outcome.stats.positivity_rejections);
  TEST_ASSERT(run.outcome.stats.positivity_rejections == 2 && run.outcome.stats.accepted_steps == 0,
              "the segment did not end after two positivity rejections");
  TEST_ASSERT(run.cause == RATE_CAUSE_REJECTION_BUDGET, "a drain's rejection lost its cause");
  TEST_ASSERT(failure->entry == drained && failure->flux == drain && failure->total == -1,
              "the failure does not name the drained reservoir and its drain");

  const struct Crossing crossing = build_crossing(&system, 1.0, 0.99, 0.015);
  settings = scheme_settings(RATE_SCHEME_EXPLICIT);
  settings.max_steps_per_segment = 2;
  TEST_ASSERT(run_segment(&system, NULL, &settings, &run) == 0, "workspace too small");
  printf("  step budget after a cured rejection: cause %s, tau %g, entry %d, flux %d\n",
         rate_cause_name(run.cause), failure->tau, failure->entry, failure->flux);
  TEST_ASSERT(run.outcome.stats.positivity_rejections == 1 && run.outcome.stats.accepted_steps == 1,
              "the tracer's rejection was not cured by the next step");
  TEST_ASSERT(run.cause == RATE_CAUSE_STEP_BUDGET && failure->tau == 0.5,
              "a step budget after a cured rejection lost its cause");
  TEST_ASSERT(failure->entry == crossing.tracer && failure->flux == crossing.source,
              "the failure does not name the latest limiter");

  int emptied = -1;
  int sink = -1;
  settings = scheme_settings(RATE_SCHEME_EXPLICIT);
  settings.max_rejections_per_step = 1000;
  for (int with_source = 0; with_source < 2; with_source++) {
    one_row_system(&system, 1.0, 2);
    const int parent = add_reservoir(&system, 0, 1e-7);
    const int tracer = add_tracer(&system, 1, parent, 0.99e-7);
    emptied = add_reservoir(&system, 0, 0.6);
    const int cap = add_reservoir(&system, 0, 1e-9);
    add_flux(&system, RATE_FLUX_SOURCE, RATE_END_EXTERNAL, tracer, 0, -1, with_source ? 1e-7 : 0.0);
    sink = add_flux(&system, RATE_FLUX_SINK, emptied, RATE_END_EXTERNAL, 1, -1, 0.0);
    add_flux(&system, RATE_FLUX_SINK, cap, RATE_END_EXTERNAL, 2, -1, 18.0);
    attach_log(&settings, &log, &system);
    struct Probe early_source = law_probe(early_source_law);
    TEST_ASSERT(run_segment(&system, &early_source, &settings, &run) == 0, "workspace too small");
    printf(
        "  emptied reservoir, %s: cause %s, tau %.6f, entry %d, flux %d, first attempt of %.2g %s, "
        "second of %.2g %s\n",
        with_source ? "with the source" : "without the source", rate_cause_name(run.cause),
        failure->tau, failure->entry, failure->flux, log.step[0],
        log.accepted[0] ? "accepted" : "rejected", log.step[1],
        log.accepted[1] ? "accepted" : "rejected");
    TEST_ASSERT(log.accepted[0] == !with_source, "the source does not decide the first attempt");
    TEST_ASSERT(log.accepted[1], "the second attempt was not accepted");
    TEST_ASSERT(run.cause != RATE_CAUSE_NONE && run.cause != RATE_CAUSE_TRACER_BOUND,
                "an emptied reservoir did not fail with a cause of its own");
    TEST_ASSERT(failure->entry == emptied && failure->flux == sink && failure->total == -1,
                "the failure does not name the emptied reservoir and its sink");
    TEST_ASSERT(failure->tau >= 0.0 && failure->tau <= 0.6,
                "the failure is after the reservoir empties");
  }

  build_crossing(&system, 1.0, 0.99, 0.05);
  const int capped = add_reservoir(&system, 0, 1.0);
  const int state_drain = add_flux(&system, RATE_FLUX_SINK, capped, RATE_END_EXTERNAL, 1, -1, 0.0);
  settings = scheme_settings(RATE_SCHEME_EXPLICIT);
  settings.relative_tolerance = 0.1;
  settings.absolute_tolerance = 0.1;
  struct Probe state_probe = law_probe(state_drain_law);
  TEST_ASSERT(run_segment(&system, &state_probe, &settings, &run) == 0, "workspace too small");
  printf("  underflow after a cured rejection: cause %s, tau %g, step %.2g, entry %d, flux %d\n",
         rate_cause_name(run.cause), failure->tau, failure->step, failure->entry, failure->flux);
  TEST_ASSERT(run.outcome.stats.positivity_rejections == 1 &&
                  run.outcome.stats.rejected_steps == 1 && run.outcome.stats.accepted_steps == 1,
              "the tracer's rejection was not cured by the next step");
  TEST_ASSERT(run.cause == RATE_CAUSE_STEP_UNDERFLOW && failure->tau == 0.5,
              "an underflow after a cured rejection lost its cause");
  TEST_ASSERT(failure->entry == capped && failure->flux == state_drain && failure->total == -1,
              "the failure does not name the drained reservoir and its drain");
  return 0;
}

/**
 * @test    Steps that add nothing to the excess a tracer starts with are accepted
 *
 * A tracer above its parent at the segment start: by a rounding residue and by
 * the parent's own content, both drained with the parent at 1.3, and by a
 * residue on an empty parent beside a drained reservoir. Expected, under each
 * scheme: success with at least one accepted step and no positivity rejection.
 */
static int test_start_excess_is_no_rejection(void) {
  static const double starts[3][2] = {{1.0, 1.0 + 0x1p-50}, {1.0, 2.0}, {0.0, 1.48e-19}};
  for (int j = 0; j < 2; j++) {
    const struct RateIntegratorSettings settings = scheme_settings(schemes[j]);
    for (int i = 0; i < 3; i++) {
      struct System system;
      one_row_system(&system, 1.0, 2);
      const int parent = add_reservoir(&system, 0, starts[i][0]);
      add_tracer(&system, 1, parent, starts[i][1]);
      const int other = add_reservoir(&system, 0, 1.0);
      add_flux(&system, RATE_FLUX_SINK, parent, RATE_END_EXTERNAL, 0, -1, 1.3);
      add_flux(&system, RATE_FLUX_SINK, other, RATE_END_EXTERNAL, 1, -1, 1.3);
      static struct Run run;
      TEST_ASSERT(run_segment(&system, NULL, &settings, &run) == 0, "workspace too small");
      printf("  start excess %.3g over %.0f, %s: cause %s, %lld accepted, %lld positivity "
             "rejections\n",
             starts[i][1] - starts[i][0], starts[i][0], scheme_names[j], rate_cause_name(run.cause),
             (long long)run.outcome.stats.accepted_steps,
             (long long)run.outcome.stats.positivity_rejections);
      TEST_ASSERT(run.cause == RATE_CAUSE_NONE, "a start excess that did not grow failed");
      TEST_ASSERT(run.outcome.stats.accepted_steps > 0, "the segment took no step");
      TEST_ASSERT(run.outcome.stats.positivity_rejections == 0,
                  "a step that added nothing to the start excess was rejected");
    }
  }
  return 0;
}

/**
 * @test    The segment's end is held to the bound under fixed steps
 *
 * The crossing problem at a rate of 0.02, Delta = 1, ends at 1.01. Expected with
 * 16 fixed steps, under each scheme: 16 accepted steps, then tracer_bound at tau
 * = 1 with step 0, naming the tracer, its row, its total, its source and the
 * detail, and the state untouched.
 */
static int test_fixed_steps_fail_at_segment_end(void) {
  for (int j = 0; j < 2; j++) {
    struct System system;
    const struct Crossing crossing = build_crossing(&system, 1.0, 0.99, 0.02);
    double before[MAX_ENTRIES];
    memcpy(before, system.state, sizeof(before));
    struct RateIntegratorSettings settings = scheme_settings(schemes[j]);
    settings.fixed_steps = 16;
    static struct Run run;
    TEST_ASSERT(run_segment(&system, NULL, &settings, &run) == 0, "workspace too small");
    const struct RateFailure *failure = &run.outcome.failure;
    printf("  16 fixed steps, %s: cause %s, tau %g, step %g, entry %d, flux %d, total %d\n",
           scheme_names[j], rate_cause_name(run.cause), failure->tau, failure->step, failure->entry,
           failure->flux, failure->total);
    TEST_ASSERT(run.cause == RATE_CAUSE_TRACER_BOUND, "a segment that ends past the bound passed");
    TEST_ASSERT(run.outcome.stats.accepted_steps == 16 && failure->tau == 1.0 &&
                    failure->step == 0.0,
                "the failure is not at the segment's end");
    TEST_ASSERT(failure->entry == crossing.tracer && failure->flux == crossing.source &&
                    failure->row == 0 && failure->total == 1,
                "the failure does not name the tracer, its row, its total and its source");
    TEST_ASSERT(strstr(failure->detail, "has sources of its own") != NULL,
                "the detail does not say the tracer has sources of its own");
    TEST_ASSERT(memcmp(before, system.state, sizeof(before)) == 0,
                "a tracer_bound failure changed the caller's state");
  }
  return 0;
}

/**
 * @test    A step's allowance counts the parent's inflow
 *
 * An empty parent and tracer, Delta = 1, with sources of 1 and 1 + 2^-50: the
 * tracer ends 8u above a parent whose only throughput is the step's inflow.
 * Expected, under each scheme: success in one step without a rejection.
 */
static int test_parent_inflow_counts_in_the_bound(void) {
  for (int j = 0; j < 2; j++) {
    struct System system;
    one_row_system(&system, 1.0, 2);
    const int parent = add_reservoir(&system, 0, 0.0);
    const int tracer = add_tracer(&system, 1, parent, 0.0);
    add_flux(&system, RATE_FLUX_SOURCE, RATE_END_EXTERNAL, parent, 0, -1, 1.0);
    add_flux(&system, RATE_FLUX_SOURCE, RATE_END_EXTERNAL, tracer, 1, -1, 1.0 + 0x1p-50);
    const struct RateIntegratorSettings settings = scheme_settings(schemes[j]);
    static struct Run run;
    TEST_ASSERT(run_segment(&system, NULL, &settings, &run) == 0, "workspace too small");
    const struct RateStepStats *stats = &run.outcome.stats;
    printf("  parent inflow, %s: cause %s, z - p = %.3g, %lld accepted, %lld rejected\n",
           scheme_names[j], rate_cause_name(run.cause), system.state[tracer] - system.state[parent],
           (long long)stats->accepted_steps, (long long)stats->rejected_steps);
    TEST_ASSERT(run.cause == RATE_CAUSE_NONE, "an excess within the inflow's rounding failed");
    TEST_ASSERT(system.state[tracer] > system.state[parent], "the tracer does not end above p");
    TEST_ASSERT(stats->accepted_steps == 1 && stats->rejected_steps == 0,
                "the segment did not take one step without a rejection");
  }
  return 0;
}

/**
 * @test    An excess a tracer move carries into an empty recipient is held to one step's rounding
 *
 * A = 1 with a tracer of 1 + e, B = 0 with a tracer of 0, one transfer A to B,
 * Delta = 1. The move adds e times the moved amount to B's excess and the step's
 * allowance is 8u (L + 2) times that amount, L = 1 (explicit) or 4 (implicit, the
 * row's entries), so the step's length does not matter. Rates 0.5, 3 and 10, under each
 * scheme. Expected: success with e = 16u, and with e = 64u tracer_bound at tau =
 * 0, naming B's tracer and its total, no flux, and the detail.
 */
static int test_excess_carried_into_empty_recipient(void) {
  static const double excesses[2] = {16.0, 64.0};
  static const double rates[3] = {0.5, 3.0, 10.0};
  for (int j = 0; j < 2; j++) {
    const struct RateIntegratorSettings settings = scheme_settings(schemes[j]);
    for (int c = 0; c < 6; c++) {
      const double excess = excesses[c / 3];
      const double rate = rates[c % 3];
      struct System system;
      one_row_system(&system, 1.0, 2);
      const int donor = add_reservoir(&system, 0, 1.0);
      const int recipient = add_reservoir(&system, 0, 0.0);
      add_tracer(&system, 1, donor, 1.0 + excess * UNIT_ROUNDOFF);
      const int carried = add_tracer(&system, 1, recipient, 0.0);
      add_flux(&system, RATE_FLUX_INTERNAL, donor, recipient, 0, -1, rate);
      static struct Run run;
      TEST_ASSERT(run_segment(&system, NULL, &settings, &run) == 0, "workspace too small");
      const struct RateFailure *failure = &run.outcome.failure;
      printf("  donor excess %.0fu, rate %.1f, %s: cause %s, tau %g, entry %d, flux %d, %lld "
             "accepted, %lld rejected\n",
             excess, rate, scheme_names[j], rate_cause_name(run.cause), failure->tau,
             failure->entry, failure->flux, (long long)run.outcome.stats.accepted_steps,
             (long long)run.outcome.stats.rejected_steps);
      if (c < 3) {
        TEST_ASSERT(run.cause == RATE_CAUSE_NONE, "an excess within a step's rounding failed");
        continue;
      }
      TEST_ASSERT(run.cause == RATE_CAUSE_TRACER_BOUND && failure->tau == 0.0,
                  "an excess beyond a step's rounding did not fail tracer_bound at tau 0");
      TEST_ASSERT(failure->entry == carried && failure->flux == -1 && failure->total == 1,
                  "the failure does not name the recipient's tracer alone");
      TEST_ASSERT(strstr(failure->detail, "has no sources of its own") != NULL,
                  "the detail does not say the tracer has no sources of its own");
    }
  }
  return 0;
}

/**
 * @test    A sound drain of a subnormal parent completes with its tracer in bounds
 *
 * A parent of 1 to 64 units of 2^-1074, the smallest subnormal, with a tracer of 0 to
 * the parent's content, drained by one sink for Delta = 1, explicit scheme. The step
 * allowance underflows to zero there, and rounding to whole units can end a step with
 * the tracer a unit above its parent. At each rate some start would end its segment so
 * without the retry: at 0.3 in a build that fuses multiply and add, at 2.2 in one that
 * does not, at 2.0 in both. Expected of every start: success, the tracer not above its
 * parent, and each total's loss equal to its sink amount, exactly, because sums of
 * subnormals are exact.
 */
static int test_subnormal_parent_completes(void) {
  static const double rates[] = {0.3, 2.0, 2.2};
  const double unit = 0x1p-1074;
  const struct RateIntegratorSettings settings = scheme_settings(RATE_SCHEME_EXPLICIT);
  for (size_t i = 0; i < sizeof(rates) / sizeof(rates[0]); i++) {
    int64_t rejections = 0;
    for (int p = 1; p <= 64; p++) {
      for (int z = 0; z <= p; z++) {
        struct System system;
        one_row_system(&system, 1.0, 2);
        const int parent = add_reservoir(&system, 0, p * unit);
        const int tracer = add_tracer(&system, 1, parent, z * unit);
        add_flux(&system, RATE_FLUX_SINK, parent, RATE_END_EXTERNAL, 0, -1, rates[i]);
        static struct Run run;
        TEST_ASSERT(run_segment(&system, NULL, &settings, &run) == 0, "workspace too small");
        const double *x = system.state;
        const int completed = run.cause == RATE_CAUSE_NONE;
        const int bounded = x[tracer] <= x[parent];
        const int conserved =
            p * unit - x[parent] == run.sink[0] && z * unit - x[tracer] == run.sink[1];
        if (!completed || !bounded || !conserved) {
          printf("  rate %.1f, parent %d, tracer %d units: cause %s, end %g and %g units, sinks %g "
                 "and %g units\n",
                 rates[i], p, z, rate_cause_name(run.cause), x[parent] / unit, x[tracer] / unit,
                 run.sink[0] / unit, run.sink[1] / unit);
        }
        TEST_ASSERT(completed, "a sound drain of a subnormal parent failed");
        TEST_ASSERT(bounded, "a tracer ended above its subnormal parent");
        TEST_ASSERT(conserved, "a subnormal total's loss is not its sink amount");
        rejections += run.outcome.stats.positivity_rejections;
      }
    }
    printf("  subnormal parents, rate %.1f: %lld positivity rejections\n", rates[i],
           (long long)rejections);
  }
  return 0;
}

int main(void) {
  printf("%s", BLUE);
  printf("============================================================\n");
  printf("Test Suite: Rate Tracers, Slaved Sources and Flux Amounts\n");
  printf("============================================================\n");
  printf("%s\n", NC);

  initialize_error_handling(LOG_LEVEL_WARNING, NULL);

  TEST_RUN(test_dilution_concentration);
  TEST_RUN(test_yield_closed_forms);
  TEST_RUN(test_yield_tracer_total_closes);
  TEST_RUN(test_yield_amount_matches_formed);
  TEST_RUN(test_empty_donor);
  TEST_RUN(test_tracer_bound);
  TEST_RUN(test_flux_amounts_sum_committed_amounts);
  TEST_RUN(test_tracer_without_recipient_tracer_is_a_sink);
  TEST_RUN(test_tracer_weighed_on_parent_total);
  TEST_RUN(test_self_transfer_commits_nothing);
  TEST_RUN(test_zero_delta_tracer_bound);
  TEST_RUN(test_discrete_residue_passes_tracer_bound);
  TEST_RUN(test_cross_row_tracer_move);
  TEST_RUN(test_two_tracers_on_one_parent);
  TEST_RUN(test_tracer_moves_order_independent);
  TEST_RUN(test_slaved_chain_refused);
  TEST_RUN(test_overshooting_step_is_retried);
  TEST_RUN(test_crossing_law_fails_tracer_bound);
  TEST_RUN(test_crossing_that_falls_back);
  TEST_RUN(test_step_that_adds_no_excess_cures);
  TEST_RUN(test_other_failures_keep_their_cause);
  TEST_RUN(test_start_excess_is_no_rejection);
  TEST_RUN(test_fixed_steps_fail_at_segment_end);
  TEST_RUN(test_parent_inflow_counts_in_the_bound);
  TEST_RUN(test_excess_carried_into_empty_recipient);
  TEST_RUN(test_subnormal_parent_completes);

  TEST_SUMMARY();
  return TEST_RESULT();
}
