/**
 * @file    test_unit_sage26rate_determine_regime.c
 * @brief   Behavioural tests of sage26rate_determine_regime
 *
 * Most run the module's process() through its test seam (sage26rate_determine_regime.h): the seam
 * replaces the stored draw at the comparison and reports which rows requested a deviate and each
 * row's values. Every expectation is derived independently of the module: literal inputs, or
 * SAGE26's own expressions written here with their operand order (the shock mass, the mass
 * ratio, the sigmoid and the comparison), never by calling the module's helpers; the draws'
 * reference values are literals from SAGE26's own halo_uniform.
 *
 * Software quality:
 * - test_module_lifecycle: module_system_init accepts the module in pre_timestep, cleanup, no leaks
 *
 * Behaviour:
 * - test_cgm_recipe_off_writes_nothing: CGMrecipeOn 0 writes nothing, sets no draw and requests no
 *   deviate
 * - test_mvir_zero_and_negative_no_deviate: Mvir +0, -0 and negative give Regime 0, no deviate
 * - test_mvir_nan_requests_deviate: a NaN Mvir requests a deviate and gives Regime 0
 * - test_ratio_above_at_below: mass ratios 2, ~1 and 1/2, the exact ratio 1 (Hubble_h 0.5: the
 *   tie) and a row in the initial-boundary state (stored SnapNum -1, dT 0), each against the
 *   deviates one step below, equal to and one step above SAGE26's sigmoid value (expected Regime
 *   1, 0, 0)
 * - test_only_centrals_classified: Type 0 rows are classified; satellites, orphans, merged and
 *   galaxy-less rows are skipped and keep their Regime
 * - test_satellite_and_orphan_keep_regime: a satellite and an orphan whose mass would flip their
 *   Regime if reclassified keep it across two snapshots, while a central of the same mass flips
 * - test_stored_draw_decides: without a seam, the row's stored RegimeDraw decides, either side of
 *   the sigmoid value
 * - test_first_sighting_sets_once: an unset draw takes halo_uniform of MostBoundID, the snapshot
 *   and stream 2 (a reference literal); a later call with another MostBoundID and snapshot leaves
 *   it unchanged
 * - test_process_sets_draw_of_centrals_only: process() sets the draw of Type 0 rows that have
 *   none, never one of another Type, and the classification then uses it
 * - test_unset_draw_refused: the classification refuses an unset draw, also on the no-draw
 *   branch, naming the row and leaving the trace and Regime untouched
 */

#include "../../../../tests/framework/test_framework.h"
#include "../../../../tests/framework/test_phase_config.h"
#include "core/module_interface.h"
#include "core/module_registry.h"
#include "include/globals.h"
#include "include/proto.h"
#include "include/types.h"
#include "util/error.h"
#include "util/memory.h"

#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "modules/_tests/sage_test_fixtures.h"
#include "modules/sage26rate_determine_regime/sage26rate_determine_regime.h"
#include "shared/sage_regime_draws.h"

extern int sage26rate_determine_regime_init(void);
extern int sage26rate_determine_regime_process(struct ModuleContext *ctx, struct Halo *halos,
                                               int ngal);
extern int sage26rate_determine_regime_cleanup(void);

#define MAX_ROWS 8

/* The mini-Millennium Hubble_h and SAGE26's default MShockMsun */
#define TEST_HUBBLE_H 0.73
#define TEST_MSHOCK_MSUN 6.0e11

// ============================================================================
// FIXTURES
// ============================================================================

/* The module's pre_timestep entry */
static char regime_name[] = "sage26rate_determine_regime";
static struct PhaseModuleConfig pre_timestep_entries[1];

/**
 * @brief Configure the module's run: pre_timestep entry and the two required parameters, MShockMsun
 *        at the run files' 6.0e11
 *
 * @param cgm       CGMrecipeOn's run-file text
 * @param hubble_h  The run's Hubble_h
 */
static void configure(const char *cgm, const double hubble_h) {
  reset_config();
  MimicConfig.Hubble_h = hubble_h;
  pre_timestep_entries[0].module_name = regime_name;
  pre_timestep_entries[0].processing_mode = PROCESSING_MODE_FULL_HALO;
  pre_timestep_entries[0].resolved = NULL;
  MimicConfig.pre_timestep = pre_timestep_entries;
  MimicConfig.num_pre_timestep = 1;
  sage26rate_test_append_model_parameter("CGMrecipeOn", cgm);
  sage26rate_test_append_model_parameter("MShockMsun", "6.0e11");
}

/** @brief Configure the run for the given CGMrecipeOn and initialise the module */
static int init_ok(const char *cgm, const double hubble_h) {
  configure(cgm, hubble_h);
  return sage26rate_determine_regime_init();
}

/** What the seam saw: deviates to hand out per row, and the requests and rows it was told of */
struct recording_seam {
  double deviate_for_row[MAX_ROWS];
  int requests;
  int request_row[MAX_ROWS]; /* the row of each request, in request order */
  int observed;
  struct Sage26rateRegimeRowTrace trace[MAX_ROWS];
  int observed_row[MAX_ROWS];
};

static double recording_deviate(void *user, const struct Sage26rateRegimeRowTrace *row) {
  struct recording_seam *s = user;
  if (s->requests < MAX_ROWS) {
    s->request_row[s->requests] = row->row;
  }
  s->requests++;
  return (row->row >= 0 && row->row < MAX_ROWS) ? s->deviate_for_row[row->row] : NAN;
}

static void recording_observe(void *user, const struct Sage26rateRegimeRowTrace *row) {
  struct recording_seam *s = user;
  if (row->row >= 0 && row->row < MAX_ROWS) {
    s->trace[row->row] = *row;
    s->observed_row[row->row] = 1;
  }
  s->observed++;
}

/** @brief A row with a galaxy: Type, core Mvir, UniqueGalaxyID and an input Regime */
static void make_row(struct Halo *halo, struct GalaxyData *gal, const int type, const double mvir,
                     const long long id, const int regime) {
  memset(halo, 0, sizeof(*halo));
  memset(gal, 0, sizeof(*gal));
  halo->galaxy = gal;
  halo->Type = type;
  halo->Mvir = mvir;
  halo->UniqueGalaxyID = id;
  halo->SnapNum = 62;
  halo->dT = 100.0;
  gal->Regime = regime;
  gal->RegimeDraw = 0.5; /* a set draw: the first-sighting step leaves it alone */
}

/** @brief Run process() on the rows with the recording seam installed; returns its status */
static int run_with_seam(struct Halo *halos, const int ngal, struct recording_seam *s,
                         const int snapshot) {
  struct ModuleContext ctx;
  memset(&ctx, 0, sizeof(ctx));
  ctx.params = &MimicConfig;
  ctx.snapshot_number = snapshot;
  ctx.num_substeps = 1;
  ctx.central_galaxy = &halos[0];
  const struct Sage26rateRegimeSeam seam = {recording_deviate, recording_observe, s};
  sage26rate_determine_regime_set_test_seam(&seam);
  const int status = sage26rate_determine_regime_process(&ctx, halos, ngal);
  sage26rate_determine_regime_set_test_seam(NULL);
  return status;
}

/**
 * @brief SAGE26's sigmoid for a float Mvir, written as SAGE26 writes it
 *
 * MSUN_TO_CODE_MASS(MShockMsun, Hubble_h) = ((x) * (h) / 1.0e10), the ratio of the float Mvir to
 * it, x = log10(ratio) / delta_log_M with delta_log_M 0.1, hot_fraction = 1.0 / (1.0 + exp(-x)).
 *
 * The tests compare the module's result exactly and at one-ulp boundaries, so this expectation is
 * computed at run time by the same libm: the helper is never inlined and its inputs pass through
 * volatile locals, so the compiler cannot fold log10 and exp.
 */
#if defined(__GNUC__) || defined(__clang__)
#define SAGE26RATE_REGIME_TEST_NOINLINE __attribute__((noinline))
#else
#define SAGE26RATE_REGIME_TEST_NOINLINE
#endif
static SAGE26RATE_REGIME_TEST_NOINLINE double sage26_hot_fraction(const float mvir_in,
                                                                  const double mshock_msun_in,
                                                                  const double hubble_h_in,
                                                                  double *mshock_out) {
  volatile float mvir_runtime = mvir_in;
  volatile double mshock_msun_runtime = mshock_msun_in;
  volatile double hubble_h_runtime = hubble_h_in;
  const float mvir = mvir_runtime;
  const double mshock_msun = mshock_msun_runtime;
  const double hubble_h = hubble_h_runtime;

  const double Mshock = ((mshock_msun) * (hubble_h) / 1.0e10);
  const double mass_ratio = mvir / Mshock;
  const double delta_log_M = 0.1;
  const double x = log10(mass_ratio) / delta_log_M;
  const double hot_fraction = 1.0 / (1.0 + exp(-x));
  if (mshock_out != NULL) {
    *mshock_out = Mshock;
  }
  return hot_fraction;
}

// ============================================================================
// SOFTWARE QUALITY TESTS
// ============================================================================

/**
 * @test    test_module_lifecycle
 * @brief   module_system_init accepts the module in pre_timestep with CGMrecipeOn 0 (SAGE26's
 *          default) and MShockMsun 6.0e11; cleanup leaves no leaks
 */
int test_module_lifecycle(void) {
  reset_config();
  init_memory_system(0);
  ensure_modules_registered();
  MimicConfig.Hubble_h = TEST_HUBBLE_H;
  test_pre_timestep_add("sage26rate_determine_regime", PROCESSING_MODE_FULL_HALO);
  set_test_model_parameters();
  sage26rate_test_append_model_parameter("CGMrecipeOn", "0");
  sage26rate_test_append_model_parameter("MShockMsun", "6.0e11");

  const int result = module_system_init();
  TEST_ASSERT(result == 0, "module system initialisation must succeed");

  module_system_cleanup();
  check_memory_leaks();
  return TEST_PASS;
}

// ============================================================================
// BEHAVIOURAL TESTS
// ============================================================================

/**
 * @test    test_cgm_recipe_off_writes_nothing
 * @brief   With CGMrecipeOn 0 the module writes nothing and requests no deviate: SAGE26 skips the
 *          classification
 */
int test_cgm_recipe_off_writes_nothing(void) {
  TEST_ASSERT(init_ok("0", TEST_HUBBLE_H) == 0, "init must succeed");
  struct Halo halos[4];
  struct GalaxyData gals[4];
  make_row(&halos[0], &gals[0], 0, 100.0, 11, -1);
  make_row(&halos[1], &gals[1], 1, 10.0, 12, 0);
  make_row(&halos[2], &gals[2], 2, 0.0, 13, 1);
  make_row(&halos[3], &gals[3], 0, NAN, 14, -1);
  gals[0].RegimeDraw = MIMIC_SAGE_DRAW_UNSET; /* an unset draw stays unset */
  struct Halo halos_before[4];
  struct GalaxyData gals_before[4];
  memcpy(halos_before, halos, sizeof(halos));
  memcpy(gals_before, gals, sizeof(gals));

  struct recording_seam s;
  memset(&s, 0, sizeof(s));
  const int status = run_with_seam(halos, 4, &s, 63);
  printf("\n  CGMrecipeOn 0: status %d, deviates requested %d, rows reported %d", status,
         s.requests, s.observed);
  TEST_ASSERT(status == 0, "process must succeed");
  TEST_ASSERT(s.requests == 0, "CGMrecipeOn 0 must request no deviate");
  TEST_ASSERT(s.observed == 0, "CGMrecipeOn 0 must classify no row");
  TEST_ASSERT(memcmp(gals, gals_before, sizeof(gals)) == 0, "CGMrecipeOn 0 must write nothing");
  TEST_ASSERT(memcmp(halos, halos_before, sizeof(halos)) == 0,
              "CGMrecipeOn 0 must leave the rows unchanged");
  return TEST_PASS;
}

/**
 * @test    test_mvir_zero_and_negative_no_deviate
 * @brief   Mvir +0, -0 and negative give mass_ratio <= 0.0: Regime 0 and no deviate requested
 */
int test_mvir_zero_and_negative_no_deviate(void) {
  TEST_ASSERT(init_ok("1", TEST_HUBBLE_H) == 0, "init must succeed");
  struct Halo halos[3];
  struct GalaxyData gals[3];
  make_row(&halos[0], &gals[0], 0, 0.0, 21, 1);
  make_row(&halos[1], &gals[1], 0, -0.0, 22, 1);
  make_row(&halos[2], &gals[2], 0, -5.0, 23, -1);

  struct recording_seam s;
  memset(&s, 0, sizeof(s));
  for (int i = 0; i < 3; i++) {
    s.deviate_for_row[i] = 0x1.0p-53; /* would give Regime 1 for any positive hot_fraction */
  }
  TEST_ASSERT(run_with_seam(halos, 3, &s, 63) == 0, "process must succeed");
  printf("\n  Mvir 0, -0, -5: Regime %d %d %d, deviates requested %d", gals[0].Regime,
         gals[1].Regime, gals[2].Regime, s.requests);
  TEST_ASSERT(s.requests == 0, "a zero or negative Mvir must request no deviate");
  TEST_ASSERT(s.observed == 3, "every row must be classified");
  for (int i = 0; i < 3; i++) {
    TEST_ASSERT(gals[i].Regime == 0, "a zero or negative Mvir must give Regime 0");
    TEST_ASSERT(s.trace[i].drew == 0, "the seam must report no draw");
  }
  return TEST_PASS;
}

/**
 * @test    test_mvir_nan_requests_deviate
 * @brief   A NaN Mvir gives a NaN mass_ratio, which is not <= 0.0, so it requests a deviate; every
 *          ordered comparison with the NaN hot_fraction is false, so Regime is 0
 */
int test_mvir_nan_requests_deviate(void) {
  TEST_ASSERT(init_ok("1", TEST_HUBBLE_H) == 0, "init must succeed");
  struct Halo halos[1];
  struct GalaxyData gals[1];
  make_row(&halos[0], &gals[0], 0, NAN, 31, 1);

  struct recording_seam s;
  memset(&s, 0, sizeof(s));
  s.deviate_for_row[0] = 0x1.0p-53;
  TEST_ASSERT(run_with_seam(halos, 1, &s, 63) == 0, "process must succeed");
  printf("\n  Mvir NaN: Regime %d, deviates requested %d", gals[0].Regime, s.requests);
  TEST_ASSERT(s.requests == 1, "a NaN Mvir must request one deviate");
  TEST_ASSERT(s.trace[0].drew == 1, "the seam must report the draw");
  TEST_ASSERT(isnan(s.trace[0].mass_ratio) && isnan(s.trace[0].hot_fraction),
              "the ratio and sigmoid value must be NaN");
  TEST_ASSERT(gals[0].Regime == 0, "a NaN Mvir must give Regime 0");
  return TEST_PASS;
}

/**
 * @test    test_ratio_above_at_below
 * @brief   Rows of mass ratio 2, the float nearest 1 and 1/2, the exact ratio 1 (Hubble_h 0.5) and
 *          a row in the initial-boundary state (stored SnapNum -1, dT 0), each against the deviate
 *          one step below, equal to and one step above SAGE26's sigmoid value: Regime 1, 0 and 0
 *          (the comparison is a strict u < hot_fraction)
 */
int test_ratio_above_at_below(void) {
  /* Mshock = 6e11 * h / 1e10: 43.8 at h 0.73 and exactly 30 at h 0.5. The exact_tie row has the
   * ratio exactly 1 (Mvir 30), x exactly 0 and hot_fraction exactly 0.5: the tie u == hot_fraction
   * that only one 53-bit halo_uniform value reaches, so the test builds it through the seam */
  static const struct {
    float mvir;
    double hubble_h;
    int snap_num; /* the row's stored SnapNum; the classifier reads neither it nor dT */
    double dT;
    int snapshot; /* ctx->snapshot_number */
    int exact_tie;
  } rows[] = {
      {87.6f, TEST_HUBBLE_H, 62, 100.0, 63, 0}, /* ratio 2 */
      {43.8f, TEST_HUBBLE_H, 62, 100.0, 63, 0}, /* ratio ~1 */
      {21.9f, TEST_HUBBLE_H, 62, 100.0, 63, 0}, /* ratio 1/2 */
      {30.0f, 0.5, 62, 100.0, 63, 1},           /* ratio exactly 1 */
      {87.6f, TEST_HUBBLE_H, -1, 0.0, 0, 0},    /* initial-boundary state, ratio 2 */
  };
  const double direction[3] = {0.0, NAN, 1.0}; /* NAN: the deviate equal to hot_fraction */
  const int expected_regime[3] = {1, 0, 0};

  for (size_t r = 0; r < sizeof(rows) / sizeof(rows[0]); r++) {
    double expected_mshock = 0.0;
    const double p =
        sage26_hot_fraction(rows[r].mvir, TEST_MSHOCK_MSUN, rows[r].hubble_h, &expected_mshock);
    for (int d = 0; d < 3; d++) {
      char msg[160];
      TEST_ASSERT(init_ok("1", rows[r].hubble_h) == 0, "init must succeed");
      struct Halo halos[1];
      struct GalaxyData gals[1];
      make_row(&halos[0], &gals[0], 0, (double)rows[r].mvir, 41, -1);
      halos[0].SnapNum = rows[r].snap_num;
      halos[0].dT = rows[r].dT;
      struct recording_seam s;
      memset(&s, 0, sizeof(s));
      s.deviate_for_row[0] = isnan(direction[d]) ? p : nextafter(p, direction[d]);
      snprintf(msg, sizeof(msg), "row %zu, deviate %d: process must succeed", r, d);
      TEST_ASSERT(run_with_seam(halos, 1, &s, rows[r].snapshot) == 0, msg);
      printf("\n  Mvir %.9g (h %.2f): hot_fraction %.17g, deviate %.17g -> Regime %d",
             (double)rows[r].mvir, rows[r].hubble_h, p, s.deviate_for_row[0], gals[0].Regime);
      snprintf(msg, sizeof(msg), "row %zu, deviate %d: a positive Mvir must request one deviate", r,
               d);
      TEST_ASSERT(s.requests == 1, msg);
      snprintf(msg, sizeof(msg), "row %zu, deviate %d: Mshock must be MShockMsun * Hubble_h / 1e10",
               r, d);
      TEST_ASSERT(double_bits(s.trace[0].mshock) == double_bits(expected_mshock), msg);
      snprintf(msg, sizeof(msg), "row %zu, deviate %d: hot_fraction must be SAGE26's sigmoid", r,
               d);
      TEST_ASSERT(double_bits(s.trace[0].hot_fraction) == double_bits(p), msg);
      if (rows[r].exact_tie) {
        TEST_ASSERT(s.trace[0].mshock == 30.0 && s.trace[0].mass_ratio == 1.0,
                    "the tie row: Mshock must be 30 and the ratio exactly 1");
        TEST_ASSERT(s.trace[0].x == 0.0 && s.trace[0].hot_fraction == 0.5,
                    "the tie row: x must be 0 and hot_fraction exactly 0.5");
      }
      snprintf(msg, sizeof(msg),
               "row %zu, deviate %d: Regime must be 1 exactly when the deviate is below "
               "hot_fraction",
               r, d);
      TEST_ASSERT(gals[0].Regime == expected_regime[d], msg);
    }
  }
  return TEST_PASS;
}

/**
 * @test    test_only_centrals_classified
 * @brief   Type 0 rows are classified in row order; Types 1, 2 and 3 and rows without a galaxy
 *          are skipped and keep their Regime; the input Regime of a central is overwritten
 */
int test_only_centrals_classified(void) {
  TEST_ASSERT(init_ok("1", TEST_HUBBLE_H) == 0, "init must succeed");
  struct Halo halos[6];
  struct GalaxyData gals[6];
  make_row(&halos[0], &gals[0], 0, 87.6, 71, 0); /* central: deviate below -> 1 */
  make_row(&halos[1], &gals[1], 3, 87.6, 72, 7); /* merged: skipped, keeps 7 */
  make_row(&halos[2], &gals[2], 1, 87.6, 73, 0); /* satellite: skipped, keeps 0 */
  make_row(&halos[3], &gals[3], 2, 87.6, 74, 0); /* orphan: skipped, keeps 0 */
  make_row(&halos[4], &gals[4], 0, 21.9, 75, 1); /* central: deviate above -> 0 */
  make_row(&halos[5], &gals[5], 0, 87.6, 76, 5); /* no galaxy: skipped */
  halos[5].galaxy = NULL;

  const double p_above = sage26_hot_fraction(87.6f, TEST_MSHOCK_MSUN, TEST_HUBBLE_H, NULL);
  const double p_below = sage26_hot_fraction(21.9f, TEST_MSHOCK_MSUN, TEST_HUBBLE_H, NULL);
  struct recording_seam s;
  memset(&s, 0, sizeof(s));
  for (int i = 0; i < 4; i++) {
    s.deviate_for_row[i] = 0x1.0p-53; /* would give Regime 1 for any mass above the floor */
  }
  s.deviate_for_row[0] = nextafter(p_above, 0.0);
  s.deviate_for_row[4] = nextafter(p_below, 1.0);
  TEST_ASSERT(run_with_seam(halos, 6, &s, 63) == 0, "process must succeed");
  printf("\n  Regime %d %d %d %d %d; deviates requested %d (rows %d %d)", gals[0].Regime,
         gals[1].Regime, gals[2].Regime, gals[3].Regime, gals[4].Regime, s.requests,
         s.request_row[0], s.request_row[1]);
  TEST_ASSERT(s.requests == 2, "only rows 0 and 4 must request a deviate");
  TEST_ASSERT(s.request_row[0] == 0 && s.request_row[1] == 4,
              "deviates must be requested in row order");
  TEST_ASSERT(s.observed == 2 && s.observed_row[0] && s.observed_row[4],
              "only the two centrals must be classified");
  TEST_ASSERT(gals[0].Regime == 1 && gals[4].Regime == 0,
              "a central must be classified by its own deviate");
  TEST_ASSERT(gals[1].Regime == 7 && gals[2].Regime == 0 && gals[3].Regime == 0 &&
                  gals[5].Regime == 5,
              "skipped rows must keep their Regime");
  return TEST_PASS;
}

/**
 * @test    test_satellite_and_orphan_keep_regime
 * @brief   A satellite and an orphan whose Mvir is far above the shock mass and whose draw is
 *          low, so that classifying them would give Regime 1, keep Regime 0 across two
 *          snapshots; a central with the same mass and draw becomes 1
 */
int test_satellite_and_orphan_keep_regime(void) {
  const int snapshots[2] = {63, 64};
  TEST_ASSERT(init_ok("1", TEST_HUBBLE_H) == 0, "init must succeed");
  struct Halo halos[3];
  struct GalaxyData gals[3];
  make_row(&halos[0], &gals[0], 1, 4380.0, 81, 0); /* satellite, ratio 100 */
  make_row(&halos[1], &gals[1], 2, 4380.0, 82, 0); /* orphan, ratio 100 */
  make_row(&halos[2], &gals[2], 0, 4380.0, 83, 0); /* central, ratio 100 */
  for (int i = 0; i < 3; i++) {
    gals[i].RegimeDraw = 0.25; /* below hot_fraction ~1 */
  }
  for (int k = 0; k < 2; k++) {
    struct ModuleContext ctx;
    memset(&ctx, 0, sizeof(ctx));
    ctx.params = &MimicConfig;
    ctx.snapshot_number = snapshots[k];
    ctx.num_substeps = 1;
    ctx.central_galaxy = &halos[2];
    TEST_ASSERT(sage26rate_determine_regime_process(&ctx, halos, 3) == 0, "process must succeed");
    printf("\n  snapshot %d: Regime satellite %d, orphan %d, central %d", snapshots[k],
           gals[0].Regime, gals[1].Regime, gals[2].Regime);
    TEST_ASSERT(gals[0].Regime == 0, "a satellite must keep its Regime");
    TEST_ASSERT(gals[1].Regime == 0, "an orphan must keep its Regime");
    TEST_ASSERT(gals[2].Regime == 1, "a central of the same mass and draw must be hot");
  }
  return TEST_PASS;
}

/**
 * @test    test_stored_draw_decides
 * @brief   Without a seam the row's stored RegimeDraw is the compared deviate: a mass whose
 *          hot_fraction is ~0.2 is hot for a draw of 0.1 and CGM for a draw of 0.3
 */
int test_stored_draw_decides(void) {
  const float mvir = 31.8f; /* hot_fraction ~0.2 against Mshock 43.8 */
  const double p = sage26_hot_fraction(mvir, TEST_MSHOCK_MSUN, TEST_HUBBLE_H, NULL);
  printf("\n  hot_fraction %.17g", p);
  TEST_ASSERT(p > 0.1 && p < 0.3, "the chosen mass must separate the two draws");

  const double draws[2] = {0.1, 0.3};
  const int expected[2] = {1, 0};
  for (int k = 0; k < 2; k++) {
    TEST_ASSERT(init_ok("1", TEST_HUBBLE_H) == 0, "init must succeed");
    struct Halo halos[1];
    struct GalaxyData gals[1];
    make_row(&halos[0], &gals[0], 0, (double)mvir, 91, -1);
    gals[0].RegimeDraw = draws[k];
    struct ModuleContext ctx;
    memset(&ctx, 0, sizeof(ctx));
    ctx.params = &MimicConfig;
    ctx.snapshot_number = 63;
    ctx.num_substeps = 1;
    ctx.central_galaxy = &halos[0];
    sage26rate_determine_regime_set_test_seam(NULL);
    TEST_ASSERT(sage26rate_determine_regime_process(&ctx, halos, 1) == 0, "process must succeed");
    printf("\n  draw %.2f: Regime %d", draws[k], gals[0].Regime);
    TEST_ASSERT(gals[0].Regime == expected[k], "the stored draw must decide the Regime");
    TEST_ASSERT(gals[0].RegimeDraw == draws[k], "a set draw must not be rewritten");
  }
  return TEST_PASS;
}

/**
 * @test    test_first_sighting_sets_once
 * @brief   An unset draw takes SAGE26's halo_uniform of (MostBoundID, snapshot, stream 2), the
 *          reference literal for (1, 63, 2); a later call at another snapshot for a row whose
 *          MostBoundID has changed leaves it unchanged and reports 0
 */
int test_first_sighting_sets_once(void) {
  /* halo_uniform(1, 63, 2), from SAGE26's own routine */
  const uint64_t expected_bits = 0x3fe0e88b5086ccacULL;
  struct Halo halo;
  struct GalaxyData gal;
  make_row(&halo, &gal, 0, 87.6, 101, -1);
  gal.RegimeDraw = MIMIC_SAGE_DRAW_UNSET;
  halo.MostBoundID = 1;

  TEST_ASSERT(sage26rate_determine_regime_first_sighting(&halo, 63) == 1,
              "the first sighting must set the draw");
  printf("\n  first sighting: RegimeDraw bits 0x%016llx",
         (unsigned long long)double_bits(gal.RegimeDraw));
  TEST_ASSERT(double_bits(gal.RegimeDraw) == expected_bits,
              "the draw must be halo_uniform of the halo, snapshot and stream 2");

  halo.MostBoundID = 123456789012LL; /* the host's halo has changed */
  TEST_ASSERT(sage26rate_determine_regime_first_sighting(&halo, 37) == 0,
              "a later sighting must not set the draw");
  TEST_ASSERT(double_bits(gal.RegimeDraw) == expected_bits,
              "the draw must be unchanged when the MostBoundID and snapshot differ");
  return TEST_PASS;
}

/**
 * @test    test_process_sets_draw_of_centrals_only
 * @brief   process() sets the unset draw of a Type 0 row (halo_uniform of its MostBoundID and
 *          ctx->snapshot_number, stream 2) and classifies it with that draw, and sets the draw
 *          of no other Type; a second call at another snapshot leaves the draw unchanged
 */
int test_process_sets_draw_of_centrals_only(void) {
  TEST_ASSERT(init_ok("1", TEST_HUBBLE_H) == 0, "init must succeed");
  struct Halo halos[2];
  struct GalaxyData gals[2];
  make_row(&halos[0], &gals[0], 0, 4380.0, 111, -1); /* central, ratio 100: hot for any draw < 1 */
  make_row(&halos[1], &gals[1], 1, 4380.0, 112, 0);  /* satellite */
  gals[0].RegimeDraw = MIMIC_SAGE_DRAW_UNSET;
  gals[1].RegimeDraw = MIMIC_SAGE_DRAW_UNSET;
  halos[0].MostBoundID = 1;
  halos[1].MostBoundID = 1;

  struct ModuleContext ctx;
  memset(&ctx, 0, sizeof(ctx));
  ctx.params = &MimicConfig;
  ctx.snapshot_number = 63;
  ctx.num_substeps = 1;
  ctx.central_galaxy = &halos[0];
  sage26rate_determine_regime_set_test_seam(NULL);
  TEST_ASSERT(sage26rate_determine_regime_process(&ctx, halos, 2) == 0, "process must succeed");
  TEST_ASSERT(double_bits(gals[0].RegimeDraw) == 0x3fe0e88b5086ccacULL,
              "a central's draw must be halo_uniform(1, 63, 2)");
  TEST_ASSERT(gals[0].Regime == 1, "the central must be classified with its new draw");
  TEST_ASSERT(gals[1].RegimeDraw == MIMIC_SAGE_DRAW_UNSET && gals[1].Regime == 0,
              "a satellite's draw must stay unset and its Regime unchanged");

  halos[0].MostBoundID = 123456789012LL;
  ctx.snapshot_number = 62;
  TEST_ASSERT(sage26rate_determine_regime_process(&ctx, halos, 2) == 0, "process must succeed");
  TEST_ASSERT(double_bits(gals[0].RegimeDraw) == 0x3fe0e88b5086ccacULL,
              "the draw must be unchanged at a later snapshot with another MostBoundID");
  return TEST_PASS;
}

/**
 * @test    test_unset_draw_refused
 * @brief   Classifying with an unset draw is refused, naming the row, also for a mass that would
 *          take the no-draw branch; it leaves the trace's values untouched
 */
int test_unset_draw_refused(void) {
  const double masses[2] = {87.6, 0.0}; /* the draw branch, and the no-draw branch */
  for (int k = 0; k < 2; k++) {
    struct Sage26rateRegimeRowTrace t;
    memset(&t, 0, sizeof(t));
    t.row = 3;
    t.unique_galaxy_id = 4242;
    t.most_bound_id = 777;
    t.snapshot = 63;
    t.regime = -99;
    t.drew = -99;
    FILE *capture = tmpfile();
    TEST_ASSERT(capture != NULL, "the log capture must open");
    FILE *old_out = set_log_output(capture);
    const int status =
        sage26rate_determine_regime_classify(masses[k], 43.8, MIMIC_SAGE_DRAW_UNSET, &t);
    set_log_output(old_out);
    const char *log = read_captured_log(capture);
    printf("\n  Mvir %.1f: status %d", masses[k], status);
    TEST_ASSERT(status == -1, "an unset draw must be refused");
    TEST_ASSERT(t.regime == -99 && t.drew == -99, "a refused row must not be classified");
    TEST_ASSERT(strstr(log, "row 3") != NULL && strstr(log, "4242") != NULL &&
                    strstr(log, "777") != NULL,
                "the error must name the row, its UniqueGalaxyID and its MostBoundID");
    fclose(capture);
  }
  return TEST_PASS;
}

// ============================================================================
// MAIN TEST RUNNER
// ============================================================================

int main(void) {
  printf("%s", BLUE);
  printf("============================================================\n");
  printf("Test Suite: sage26rate_determine_regime Module\n");
  printf("============================================================\n");
  printf("%s", NC);

  initialize_error_handling(LOG_LEVEL_WARNING, NULL);

  printf("\n%s--- Software Quality Tests ---%s\n", BLUE, NC);
  TEST_RUN(test_module_lifecycle);

  printf("\n%s--- Classifier Tests ---%s\n", BLUE, NC);
  TEST_RUN(test_cgm_recipe_off_writes_nothing);
  TEST_RUN(test_mvir_zero_and_negative_no_deviate);
  TEST_RUN(test_mvir_nan_requests_deviate);
  TEST_RUN(test_ratio_above_at_below);
  TEST_RUN(test_only_centrals_classified);
  TEST_RUN(test_satellite_and_orphan_keep_regime);

  printf("\n%s--- Draw Tests ---%s\n", BLUE, NC);
  TEST_RUN(test_stored_draw_decides);
  TEST_RUN(test_first_sighting_sets_once);
  TEST_RUN(test_process_sets_draw_of_centrals_only);
  TEST_RUN(test_unset_draw_refused);

  TEST_SUMMARY();
  return TEST_RESULT();
}
