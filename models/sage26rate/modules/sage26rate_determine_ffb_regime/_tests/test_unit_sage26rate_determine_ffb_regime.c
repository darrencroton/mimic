/**
 * @file    test_unit_sage26rate_determine_ffb_regime.c
 * @brief   Behavioural tests of sage26rate_determine_ffb_regime
 *
 * Each runs the module's process() or one of its two steps, through its test seam
 * (sage26rate_determine_ffb_regime.h) where a test must place the compared deviate exactly or see
 * which rows were classified. Every expectation is derived independently of the module: literal
 * inputs and the halo_uniform deviates of SAGE26's routine (the expected values are SAGE26's
 * routine's results at these inputs), or SAGE26's own expressions written here with their operand
 * order (the threshold, the fraction and the comparison), never by calling the module or its shared
 * helpers.
 *
 * Software quality:
 * - test_module_lifecycle: registration, module_system_init with the module in pre_timestep,
 *   cleanup, no leaks
 * - test_placement_refused: a substep phase, post_timestep, twice in pre_timestep,
 *   process_by_galaxy, before sage26rate_prepare_infall_budget and before
 * sage26rate_determine_regime are each refused, naming the module or the predecessor; after both,
 * and alone, are accepted
 * - test_requires_transaction: at EnhancedStarFormationOn 1 init refuses, naming
 *   sage26rate_ffb_star_formation, a configuration without the transaction in a substep phase as
 *   process_by_galaxy (absent, or there as process_full_halo); at 0 it accepts both
 *
 * Every test that initialises the module configures sage26rate_ffb_star_formation by galaxy in a
 * substep phase, as the cross-module guard requires at EnhancedStarFormationOn 1.
 *
 * Behaviour:
 * - test_off_writes_nothing: EnhancedStarFormationOn 0 writes nothing, sets no draw and
 *   classifies no row
 * - test_empty_input_ignored: a NULL row array, no rows and a negative row count return 0 and
 *   write nothing
 * - test_centrals_classified_others_kept: only Type 0 rows are classified, with the same fraction
 *   whatever the CGM Regime (-1, 0, 1: SAGE26 applies no regime restriction), and their input
 *   FFBRegime is overwritten both ways; a satellite and an orphan keep a seeded FFBRegime that
 *   their deviate would flip, as do a Type 3 row and a galaxy-less row; a satellite's unset draw
 *   is still set
 * - test_reads_narrowed_mvir: the fraction is SAGE26's of the float Mvir, not the core's double
 * - test_reads_current_redshift: the fraction uses ctx->redshift, not the redshift of the row's
 *   stored snapshot
 * - test_first_sighting_keys: an unset draw takes halo_uniform of MostBoundID,
 *   ctx->snapshot_number and stream 3 (reference literals), not of UniqueGalaxyID or the row's
 *   stored SnapNum, and the draw is the one compared
 * - test_threshold_stays_across_snapshots: a galaxy's draw, and so its FFB outcome, is the same
 *   at a later snapshot where the host's MostBoundID differs; a per-snapshot hash of the host
 *   would give the other outcome
 * - test_first_sighting_sets_once: the first-sighting step sets an unset draw once and reports
 *   whether it did
 * - test_unset_draw_refused: the classification refuses an unset draw, naming the row, and never
 *   classifies against it
 * - test_seam_tie: a deviate equal to the fraction gives 0, one ulp below gives 1 (the strict
 *   comparison)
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
#include "modules/sage26rate_determine_ffb_regime/sage26rate_determine_ffb_regime.h"
#include "shared/sage_regime_draws.h"

extern int sage26rate_determine_ffb_regime_init(void);
extern int sage26rate_determine_ffb_regime_process(struct ModuleContext *ctx, struct Halo *halos,
                                                   int ngal);
extern int sage26rate_determine_ffb_regime_cleanup(void);

#define MAX_ROWS 10

/* The mini-Millennium Hubble_h */
#define TEST_HUBBLE_H 0.73

/* halo_uniform deviates of stream 3 as f64 bit patterns; SAGE26's routine gives these deviates at
 * these inputs */
#define DEVIATE_ID0_SNAP0 0x3fb8330d235a798cULL    /* (0, 0, 3): ~0.0945 */
#define DEVIATE_IDM1_SNAP63 0x3fe588242da6467aULL  /* (-1, 63, 3): ~0.6729 */
#define DEVIATE_ID123_SNAP16 0x3fd61ce84452c0a7ULL /* (123456789012, 16, 3): ~0.3455 */

// ============================================================================
// FIXTURES
// ============================================================================

static char module_name[] = "sage26rate_determine_ffb_regime";
static char budget_name[] = "sage26rate_prepare_infall_budget";
static char cgm_name[] = "sage26rate_determine_regime";
static char phase_name[] = "galaxy_physics";
static struct PhaseModuleConfig pre_timestep_entries[3];
static struct PhaseModuleConfig post_timestep_entries[1];
static char transaction_name[] = "sage26rate_ffb_star_formation";
static struct PhaseModuleConfig substep_entries[1];
static struct ModulePhaseConfig substep_phase;

/** @brief A double from its IEEE-754 bit pattern */
static double from_bits(const uint64_t bits) {
  double value;
  memcpy(&value, &bits, sizeof(value));
  return value;
}

/** @brief Set pre_timestep to the given entries, each process_full_halo */
static void set_pre_timestep(char *const *names, const int count) {
  for (int i = 0; i < count; i++) {
    pre_timestep_entries[i].module_name = names[i];
    pre_timestep_entries[i].processing_mode = PROCESSING_MODE_FULL_HALO;
    pre_timestep_entries[i].resolved = NULL;
  }
  MimicConfig.pre_timestep = count > 0 ? pre_timestep_entries : NULL;
  MimicConfig.num_pre_timestep = count;
}

/**
 * @brief Configure the module alone in pre_timestep with an EnhancedStarFormationOn text (NULL:
 *        missing), then let `arrange` change the placement, and initialise, capturing the log
 * @return The init status
 */
static int init_captured(const char *value, void (*arrange)(void), const char **log) {
  reset_config();
  MimicConfig.Hubble_h = TEST_HUBBLE_H;
  char *alone[1] = {module_name};
  set_pre_timestep(alone, 1);
  /* The FFB transaction by galaxy in a substep phase (the guard of EnhancedStarFormationOn 1) */
  substep_entries[0].module_name = transaction_name;
  substep_entries[0].processing_mode = PROCESSING_MODE_BY_GALAXY;
  substep_entries[0].resolved = NULL;
  substep_phase.name = phase_name;
  substep_phase.modules = substep_entries;
  substep_phase.num_modules = 1;
  MimicConfig.substep_phases = &substep_phase;
  MimicConfig.num_substep_phases = 1;
  if (value != NULL) {
    sage26rate_test_append_model_parameter("EnhancedStarFormationOn", value);
  }
  if (arrange != NULL) {
    arrange();
  }
  FILE *capture = tmpfile();
  FILE *old_out = capture != NULL ? set_log_output(capture) : NULL;
  const int status = sage26rate_determine_ffb_regime_init();
  if (capture != NULL) {
    set_log_output(old_out);
    *log = read_captured_log(capture);
    fclose(capture);
  } else {
    *log = "";
  }
  return status;
}

/** @brief Initialise with EnhancedStarFormationOn `value`, the module alone in pre_timestep */
static int init_ok(const char *value) {
  const char *log = "";
  return init_captured(value, NULL, &log);
}

/** What the seam saw, and the deviates it hands out per row (NAN: keep the stored draw) */
struct recording_seam {
  double deviate_for_row[MAX_ROWS];
  int observed;
  int observed_row[MAX_ROWS];
  struct Sage26rateFfbRowTrace trace[MAX_ROWS];
};

static double recording_deviate(void *user, const struct Sage26rateFfbRowTrace *row) {
  const struct recording_seam *s = user;
  if (row->row < 0 || row->row >= MAX_ROWS || isnan(s->deviate_for_row[row->row])) {
    return row->draw;
  }
  return s->deviate_for_row[row->row];
}

static void recording_observe(void *user, const struct Sage26rateFfbRowTrace *row) {
  struct recording_seam *s = user;
  if (row->row >= 0 && row->row < MAX_ROWS) {
    s->trace[row->row] = *row;
    s->observed_row[row->row] = 1;
  }
  s->observed++;
}

/** @brief A seam that keeps every stored draw and only observes */
static void observe_only(struct recording_seam *s) {
  memset(s, 0, sizeof(*s));
  for (int i = 0; i < MAX_ROWS; i++) {
    s->deviate_for_row[i] = NAN;
  }
}

/** @brief A row with a galaxy: Type, core Mvir, MostBoundID, UniqueGalaxyID and FFBRegime */
static void make_row(struct Halo *halo, struct GalaxyData *gal, const int type, const double mvir,
                     const long long most_bound_id, const int ffb_regime) {
  memset(halo, 0, sizeof(*halo));
  memset(gal, 0, sizeof(*gal));
  halo->galaxy = gal;
  halo->Type = type;
  halo->Mvir = mvir;
  halo->MostBoundID = most_bound_id;
  halo->UniqueGalaxyID = 1000000000123LL;
  halo->SnapNum = 11;
  halo->dT = 100.0;
  gal->FFBRegime = ffb_regime;
  gal->Regime = 1;
  gal->FFBDraw = 0.5; /* a set draw: the first-sighting step leaves it alone */
}

/** @brief Run process() at (snapshot, redshift) with the seam installed (or NULL for none) */
static int run_process(struct Halo *halos, const int ngal, struct recording_seam *s,
                       const int snapshot, const double redshift) {
  struct ModuleContext ctx;
  memset(&ctx, 0, sizeof(ctx));
  ctx.params = &MimicConfig;
  ctx.snapshot_number = snapshot;
  ctx.redshift = redshift;
  ctx.num_substeps = 1;
  ctx.central_galaxy = &halos[0];
  if (s != NULL) {
    const struct Sage26rateFfbSeam seam = {recording_deviate, recording_observe, s};
    sage26rate_determine_ffb_regime_set_test_seam(&seam);
  }
  const int status = sage26rate_determine_ffb_regime_process(&ctx, halos, ngal);
  sage26rate_determine_ffb_regime_set_test_seam(NULL);
  return status;
}

/**
 * @brief SAGE26's FFB fraction of a float Mvir, written as SAGE26 writes it
 *
 * calculate_ffb_threshold_mass, then calculate_ffb_fraction on the widened float. The inputs pass
 * through volatile locals and the helper is never inlined, so the compiler cannot fold log10,
 * exp or pow at compile time with a different rounding than the runtime libm.
 *
 * SAGE parity: the log term of the threshold is a fused multiply-add, as SAGE26 computes it.
 */
#if defined(__GNUC__) || defined(__clang__)
#define SAGE26RATE_FFB_TEST_NOINLINE __attribute__((noinline))
#else
#define SAGE26RATE_FFB_TEST_NOINLINE
#endif
static SAGE26RATE_FFB_TEST_NOINLINE double
sage26_ffb_fraction(const float mvir_in, const double z_in, const double hubble_h_in) {
  volatile float mvir_runtime = mvir_in;
  volatile double z_runtime = z_in;
  volatile double hubble_h_runtime = hubble_h_in;
  const double Mvir = mvir_runtime;
  const double z = z_runtime;
  const double h = hubble_h_runtime;

  const double z_norm = (1.0 + z) / 10.0;
  const double log_Mvir_ffb_code = fma(-6.2, log10(z_norm), 0.8 + log10(h));
  const double Mvir_ffb = pow(10.0, log_Mvir_ffb_code);
  if (Mvir <= 0.0 || Mvir_ffb <= 0.0) {
    return 0.0;
  }
  const double delta_log_M = 0.15;
  const double x = log10(Mvir / Mvir_ffb) / delta_log_M;
  return 1.0 / (1.0 + exp(-x));
}

/** @brief The float Mvir at (log10 offset) dex from the threshold at z, h 0.73 */
static SAGE26RATE_FFB_TEST_NOINLINE float mvir_at_offset(const double z, const double dex) {
  volatile double z_runtime = z;
  const double z_norm = (1.0 + z_runtime) / 10.0;
  const double threshold = pow(10.0, fma(-6.2, log10(z_norm), 0.8 + log10(TEST_HUBBLE_H)));
  return (float)(threshold * pow(10.0, dex));
}

// ============================================================================
// SOFTWARE QUALITY TESTS
// ============================================================================

/**
 * @test    test_module_lifecycle
 * @brief   The module registers, initialises through module_system_init in pre_timestep with
 *          EnhancedStarFormationOn 0 (SAGE26's default), cleans up, no leaks
 */
int test_module_lifecycle(void) {
  reset_config();
  init_memory_system(0);
  ensure_modules_registered();
  MimicConfig.Hubble_h = TEST_HUBBLE_H;
  test_pre_timestep_add("sage26rate_determine_ffb_regime", PROCESSING_MODE_FULL_HALO);
  set_test_model_parameters();
  sage26rate_test_append_model_parameter("EnhancedStarFormationOn", "0");

  const int result = module_system_init();
  TEST_ASSERT(result == 0, "module system initialisation must succeed");

  module_system_cleanup();
  check_memory_leaks();
  return TEST_PASS;
}

/* The placements, each arranged after init_captured() puts the module alone in pre_timestep */
static void arrange_substep_only(void) {
  MimicConfig.num_pre_timestep = 0;
  substep_entries[0].module_name = module_name;
  substep_entries[0].processing_mode = PROCESSING_MODE_FULL_HALO;
  substep_entries[0].resolved = NULL;
  substep_phase.name = phase_name;
  substep_phase.modules = substep_entries;
  substep_phase.num_modules = 1;
  MimicConfig.substep_phases = &substep_phase;
  MimicConfig.num_substep_phases = 1;
}
static void arrange_post_timestep_only(void) {
  MimicConfig.num_pre_timestep = 0;
  post_timestep_entries[0] = pre_timestep_entries[0];
  MimicConfig.post_timestep = post_timestep_entries;
  MimicConfig.num_post_timestep = 1;
}
static void arrange_twice(void) {
  char *names[2] = {module_name, module_name};
  set_pre_timestep(names, 2);
}
static void arrange_by_galaxy(void) {
  pre_timestep_entries[0].processing_mode = PROCESSING_MODE_BY_GALAXY;
}
static void arrange_before_budget(void) {
  char *names[3] = {cgm_name, module_name, budget_name};
  set_pre_timestep(names, 3);
}
static void arrange_before_cgm_classifier(void) {
  char *names[2] = {module_name, cgm_name};
  set_pre_timestep(names, 2);
}
static void arrange_after_both(void) {
  char *names[3] = {cgm_name, budget_name, module_name};
  set_pre_timestep(names, 3);
}
static void arrange_after_budget(void) {
  char *names[2] = {budget_name, module_name};
  set_pre_timestep(names, 2);
}

/**
 * @test    test_placement_refused
 * @brief   Only one pre_timestep process_full_halo entry, after sage26rate_determine_regime and
 *          sage26rate_prepare_infall_budget where configured, is accepted; each refusal names what
 *          it refuses
 */
int test_placement_refused(void) {
  const struct {
    const char *label;
    void (*arrange)(void);
    const char *named;
  } refused[] = {
      {"a substep phase only", arrange_substep_only, "substep phase"},
      {"post_timestep only", arrange_post_timestep_only, "post_timestep"},
      {"twice in pre_timestep", arrange_twice, "exactly once"},
      {"process_by_galaxy in pre_timestep", arrange_by_galaxy, "process_full_halo"},
      {"before sage26rate_prepare_infall_budget", arrange_before_budget, budget_name},
      {"before sage26rate_determine_regime", arrange_before_cgm_classifier, cgm_name},
  };
  for (size_t k = 0; k < sizeof(refused) / sizeof(refused[0]); k++) {
    for (int on = 0; on <= 1; on++) {
      const char *log = "";
      const int status = init_captured(on ? "1" : "0", refused[k].arrange, &log);
      printf("\n  %s (EnhancedStarFormationOn %d): init %d", refused[k].label, on, status);
      TEST_ASSERT(status != 0, "init must refuse the misplacement");
      TEST_ASSERT(strstr(log, module_name) != NULL, "the error must name the module");
      TEST_ASSERT(strstr(log, refused[k].named) != NULL,
                  "the error must name what it refuses (the phase, count, mode or predecessor)");
    }
  }
  const char *log = "";
  TEST_ASSERT(init_captured("1", arrange_after_both, &log) == 0,
              "init must accept the module after sage26rate_determine_regime and the budget");
  TEST_ASSERT(init_captured("1", arrange_after_budget, &log) == 0,
              "init must accept the module after the budget");
  TEST_ASSERT(init_captured("1", NULL, &log) == 0, "init must accept the module alone");
  return TEST_PASS;
}

static void arrange_no_transaction(void) { MimicConfig.num_substep_phases = 0; }
static void arrange_transaction_full_halo(void) {
  substep_entries[0].processing_mode = PROCESSING_MODE_FULL_HALO;
}

/**
 * @test    test_requires_transaction
 * @brief   At EnhancedStarFormationOn 1 init refuses, naming sage26rate_ffb_star_formation, a
 *          configuration without the transaction by galaxy in a substep phase: an FFBRegime 1 row
 *          bypasses the ordinary star-formation chain and would form no stars; at 0 nothing is
 *          classified and both are accepted
 */
int test_requires_transaction(void) {
  const struct {
    const char *label;
    void (*arrange)(void);
  } refused[] = {{"no transaction", arrange_no_transaction},
                 {"the transaction as process_full_halo", arrange_transaction_full_halo}};
  for (size_t k = 0; k < sizeof(refused) / sizeof(refused[0]); k++) {
    const char *log = "";
    int status = init_captured("1", refused[k].arrange, &log);
    printf("\n  %s (EnhancedStarFormationOn 1): init %d", refused[k].label, status);
    TEST_ASSERT(status != 0, "init must refuse a configuration without the FFB transaction");
    TEST_ASSERT(strstr(log, transaction_name) != NULL,
                "the error must name sage26rate_ffb_star_formation");
    status = init_captured("0", refused[k].arrange, &log);
    printf("; at 0: init %d", status);
    TEST_ASSERT(status == 0, "at EnhancedStarFormationOn 0 the guard does not apply");
  }
  const char *log = "";
  TEST_ASSERT(init_captured("1", NULL, &log) == 0,
              "init accepts the transaction by galaxy in a substep phase");
  return TEST_PASS;
}

// ============================================================================
// BEHAVIOURAL TESTS
// ============================================================================

/**
 * @test    test_off_writes_nothing
 * @brief   EnhancedStarFormationOn 0 writes nothing and classifies no row: SAGE26 skips the
 *          classification
 */
int test_off_writes_nothing(void) {
  TEST_ASSERT(init_ok("0") == 0, "init must succeed");
  const double z = 7.0;
  struct Halo halos[4];
  struct GalaxyData gals[4];
  make_row(&halos[0], &gals[0], 0, (double)mvir_at_offset(z, 1.0), 0, 0);
  make_row(&halos[1], &gals[1], 1, (double)mvir_at_offset(z, 1.0), 1, 1);
  make_row(&halos[2], &gals[2], 2, 0.0, 2, 1);
  make_row(&halos[3], &gals[3], 0, INFINITY, 3, 0);
  gals[0].FFBDraw = MIMIC_SAGE_DRAW_UNSET; /* an unset draw stays unset */
  struct Halo halos_before[4];
  struct GalaxyData gals_before[4];
  memcpy(halos_before, halos, sizeof(halos));
  memcpy(gals_before, gals, sizeof(gals));

  struct recording_seam s;
  observe_only(&s);
  const int status = run_process(halos, 4, &s, 12, z);
  printf("\n  EnhancedStarFormationOn 0: status %d, rows classified %d", status, s.observed);
  TEST_ASSERT(status == 0, "process must succeed");
  TEST_ASSERT(s.observed == 0, "EnhancedStarFormationOn 0 must classify no row");
  TEST_ASSERT(memcmp(gals, gals_before, sizeof(gals)) == 0,
              "EnhancedStarFormationOn 0 must write nothing");
  TEST_ASSERT(memcmp(halos, halos_before, sizeof(halos)) == 0,
              "EnhancedStarFormationOn 0 must leave the rows unchanged");
  return TEST_PASS;
}

/**
 * @test    test_empty_input_ignored
 * @brief   A NULL row array, no rows and a negative row count return 0 and classify and write
 *          nothing, even at EnhancedStarFormationOn 1 (the early return before any row is read)
 */
int test_empty_input_ignored(void) {
  TEST_ASSERT(init_ok("1") == 0, "init must succeed");
  struct Halo halo;
  struct GalaxyData gal;
  make_row(&halo, &gal, 0, (double)mvir_at_offset(7.0, 1.0), 61, 0);
  const struct GalaxyData gal_before = gal;
  const struct {
    const char *label;
    struct Halo *halos;
    int ngal;
  } inputs[] = {{"NULL rows", NULL, 1}, {"no rows", &halo, 0}, {"negative count", &halo, -1}};
  for (size_t k = 0; k < sizeof(inputs) / sizeof(inputs[0]); k++) {
    struct recording_seam s;
    observe_only(&s);
    struct ModuleContext ctx;
    memset(&ctx, 0, sizeof(ctx));
    ctx.params = &MimicConfig;
    ctx.snapshot_number = 12;
    ctx.redshift = 7.0;
    const struct Sage26rateFfbSeam seam = {recording_deviate, recording_observe, &s};
    sage26rate_determine_ffb_regime_set_test_seam(&seam);
    const int status =
        sage26rate_determine_ffb_regime_process(&ctx, inputs[k].halos, inputs[k].ngal);
    sage26rate_determine_ffb_regime_set_test_seam(NULL);
    printf("\n  %s: status %d, rows classified %d", inputs[k].label, status, s.observed);
    TEST_ASSERT(status == 0, "process must return 0");
    TEST_ASSERT(s.observed == 0, "no row may be classified");
    TEST_ASSERT(memcmp(&gal, &gal_before, sizeof(gal)) == 0, "nothing may be written");
  }
  return TEST_PASS;
}

/**
 * @test    test_centrals_classified_others_kept
 * @brief   Only Type 0 rows are classified, whatever their CGM Regime (-1, 0, 1), with the same
 *          fraction; a satellite and an orphan with the same Mvir and a deviate that would flip
 *          them keep their FFBRegime, and so do Type 3 and galaxy-less rows; a satellite's unset
 *          draw is still set at its first sighting
 */
int test_centrals_classified_others_kept(void) {
  TEST_ASSERT(init_ok("1") == 0, "init must succeed");
  const double z = 7.0;
  const float m = mvir_at_offset(z, 0.0);
  const double f = sage26_ffb_fraction(m, z, TEST_HUBBLE_H);
  struct Halo halos[9];
  struct GalaxyData gals[9];
  make_row(&halos[0], &gals[0], 0, (double)m, 10, 0); /* central, deviate below f: 0 -> 1 */
  make_row(&halos[1], &gals[1], 0, (double)m, 11, 0); /* central, CGM Regime 0 */
  make_row(&halos[2], &gals[2], 0, (double)m, 12, 0); /* central, CGM Regime 1 */
  for (int i = 0; i < 3; i++) {
    gals[i].Regime = i - 1; /* SAGE26 applies no regime restriction: CGM Regime -1, 0, 1 */
  }
  make_row(&halos[3], &gals[3], 0, (double)m, 13, 1); /* central, deviate 1 above f: 1 -> 0 */
  make_row(&halos[4], &gals[4], 1, (double)m, 14, 0); /* satellite: keeps 0 */
  make_row(&halos[5], &gals[5], 1, (double)m, 15, 1); /* satellite: keeps 1 */
  make_row(&halos[6], &gals[6], 2, 0.0, 16, 1);       /* orphan, Mvir 0: keeps 1 */
  make_row(&halos[7], &gals[7], 3, (double)m, 17, 7); /* merged: skipped, keeps 7 */
  make_row(&halos[8], &gals[8], 0, (double)m, 18, 5); /* no galaxy: skipped */
  halos[8].galaxy = NULL;
  gals[4].FFBDraw = MIMIC_SAGE_DRAW_UNSET; /* a satellite's unset draw is set at first sighting */

  struct recording_seam s;
  observe_only(&s);
  for (int i = 0; i < 9; i++) {
    s.deviate_for_row[i] = 0.0; /* below every positive fraction: FFB if classified */
  }
  s.deviate_for_row[3] = 1.0; /* above every fraction: not FFB if classified */
  s.deviate_for_row[5] = 1.0;
  s.deviate_for_row[6] = 1.0;
  TEST_ASSERT(run_process(halos, 9, &s, 12, z) == 0, "process must succeed");
  printf("\n  f %.17g; FFBRegime %d %d %d %d %d %d %d %d %d; rows classified %d", f,
         gals[0].FFBRegime, gals[1].FFBRegime, gals[2].FFBRegime, gals[3].FFBRegime,
         gals[4].FFBRegime, gals[5].FFBRegime, gals[6].FFBRegime, gals[7].FFBRegime,
         gals[8].FFBRegime, s.observed);
  TEST_ASSERT(f > 0.0 && f < 1.0, "the chosen mass must have a fraction strictly inside (0, 1)");
  TEST_ASSERT(gals[0].FFBRegime == 1 && gals[1].FFBRegime == 1 && gals[2].FFBRegime == 1,
              "a central with a deviate below its fraction must be reclassified as FFB");
  for (int i = 0; i < 3; i++) {
    TEST_ASSERT(double_bits(s.trace[i].f_ffb) == double_bits(f),
                "the fraction must be SAGE26's whatever the row's CGM Regime");
  }
  TEST_ASSERT(gals[3].FFBRegime == 0,
              "a central with a deviate above its fraction must be reclassified as not FFB");
  TEST_ASSERT(gals[4].FFBRegime == 0 && gals[5].FFBRegime == 1,
              "a satellite must keep its FFBRegime, which its deviate would flip");
  TEST_ASSERT(gals[6].FFBRegime == 1, "an orphan must keep its FFBRegime");
  TEST_ASSERT(gals[7].FFBRegime == 7 && gals[8].FFBRegime == 5,
              "the Type 3 and galaxy-less rows must keep their FFBRegime");
  TEST_ASSERT(double_bits(gals[4].FFBDraw) != double_bits(MIMIC_SAGE_DRAW_UNSET),
              "a satellite's unset draw must still be set at its first sighting");
  TEST_ASSERT(s.observed == 4 && s.observed_row[0] && s.observed_row[1] && s.observed_row[2] &&
                  s.observed_row[3],
              "exactly the four Type 0 rows with a galaxy must be classified");
  return TEST_PASS;
}

/**
 * @test    test_reads_narrowed_mvir
 * @brief   The fraction is of the float Mvir SAGE26 holds, not the core's double: with the deviate
 *          placed exactly at the float's fraction the row ties (0), where the double's larger
 *          fraction would give 1
 */
int test_reads_narrowed_mvir(void) {
  TEST_ASSERT(init_ok("1") == 0, "init must succeed");
  const double z = 7.0;
  const float m = mvir_at_offset(z, 0.0);
  /* A double a third of a float step above the float: it narrows back to m */
  const double mvir_double = (double)m + (double)(nextafterf(m, INFINITY) - m) / 3.0;
  const double f_float = sage26_ffb_fraction(m, z, TEST_HUBBLE_H);
  TEST_ASSERT((float)mvir_double == m && mvir_double > (double)m,
              "the double must lie above the float it narrows to");

  struct Halo halos[1];
  struct GalaxyData gals[1];
  make_row(&halos[0], &gals[0], 0, mvir_double, 21, 1);
  struct recording_seam s;
  observe_only(&s);
  s.deviate_for_row[0] = f_float;
  TEST_ASSERT(run_process(halos, 1, &s, 12, z) == 0, "process must succeed");
  printf("\n  float fraction %a, module fraction %a, FFBRegime %d", f_float, s.trace[0].f_ffb,
         gals[0].FFBRegime);
  TEST_ASSERT(double_bits(s.trace[0].mvir) == double_bits((double)m),
              "the classifier must read the widened float Mvir");
  TEST_ASSERT(double_bits(s.trace[0].f_ffb) == double_bits(f_float),
              "the fraction must be SAGE26's of the float Mvir");
  TEST_ASSERT(gals[0].FFBRegime == 0, "a deviate equal to the float's fraction must give 0");
  return TEST_PASS;
}

/**
 * @test    test_reads_current_redshift
 * @brief   The fraction is at ctx->redshift (SAGE26's Zcurr), not at the redshift of the row's
 *          stored snapshot: with the deviate at the current redshift's fraction the row ties (0),
 *          where the stored snapshot's higher redshift (a lower threshold, a larger fraction)
 *          would give 1
 */
int test_reads_current_redshift(void) {
  TEST_ASSERT(init_ok("1") == 0, "init must succeed");
  const double z_current = 7.0;
  const double z_stored = 8.0;
  MimicConfig.ZZ[11] = z_stored;
  MimicConfig.ZZ[12] = z_current;
  const float m = mvir_at_offset(z_current, 0.0);
  const double f_current = sage26_ffb_fraction(m, z_current, TEST_HUBBLE_H);
  const double f_stored = sage26_ffb_fraction(m, z_stored, TEST_HUBBLE_H);
  TEST_ASSERT(f_stored > f_current, "the stored redshift must give a larger fraction");

  struct Halo halos[1];
  struct GalaxyData gals[1];
  make_row(&halos[0], &gals[0], 0, (double)m, 31, 1);
  halos[0].SnapNum = 11;
  struct recording_seam s;
  observe_only(&s);
  s.deviate_for_row[0] = f_current;
  TEST_ASSERT(run_process(halos, 1, &s, 12, z_current) == 0, "process must succeed");
  printf("\n  fraction at z %g: %.17g (at the stored z %g: %.17g); FFBRegime %d", z_current,
         f_current, z_stored, f_stored, gals[0].FFBRegime);
  TEST_ASSERT(double_bits(s.trace[0].redshift) == double_bits(z_current) &&
                  double_bits(s.trace[0].f_ffb) == double_bits(f_current),
              "the fraction must be at the current redshift");
  TEST_ASSERT(gals[0].FFBRegime == 0, "a deviate equal to the current fraction must give 0");
  return TEST_PASS;
}

/**
 * @test    test_first_sighting_keys
 * @brief   An unset draw takes halo_uniform of (MostBoundID, ctx->snapshot_number, stream 3), the
 *          reference literals, and not of UniqueGalaxyID or the row's stored SnapNum; the draw
 *          is the deviate compared, shown with the fraction placed between two reference draws
 */
int test_first_sighting_keys(void) {
  TEST_ASSERT(init_ok("1") == 0, "init must succeed");
  const struct {
    long long most_bound_id;
    int snapshot;
    uint64_t draw_bits;
  } keys[] = {
      {0LL, 0, DEVIATE_ID0_SNAP0},
      {-1LL, 63, DEVIATE_IDM1_SNAP63},
      {123456789012LL, 16, DEVIATE_ID123_SNAP16},
  };
  const double z = 7.0;
  const float m = mvir_at_offset(z, 0.0); /* the fraction is ~0.5 at the threshold mass */
  const double f = sage26_ffb_fraction(m, z, TEST_HUBBLE_H);
  for (size_t k = 0; k < sizeof(keys) / sizeof(keys[0]); k++) {
    struct Halo halos[1];
    struct GalaxyData gals[1];
    make_row(&halos[0], &gals[0], 0, (double)m, keys[k].most_bound_id, 0);
    gals[0].FFBDraw = MIMIC_SAGE_DRAW_UNSET;
    halos[0].UniqueGalaxyID = 1; /* neither of these keys the draw */
    halos[0].SnapNum = 11;
    struct recording_seam s;
    observe_only(&s);
    TEST_ASSERT(run_process(halos, 1, &s, keys[k].snapshot, z) == 0, "process must succeed");
    const double draw = from_bits(keys[k].draw_bits);
    printf("\n  MostBoundID %lld at snapshot %d: FFBDraw %a, FFBRegime %d", keys[k].most_bound_id,
           keys[k].snapshot, gals[0].FFBDraw, gals[0].FFBRegime);
    TEST_ASSERT(double_bits(gals[0].FFBDraw) == keys[k].draw_bits,
                "the draw must be halo_uniform of MostBoundID, the snapshot and stream 3");
    TEST_ASSERT(double_bits(s.trace[0].deviate) == keys[k].draw_bits,
                "the stored draw must be the deviate compared");
    TEST_ASSERT(gals[0].FFBRegime == (draw < f ? 1 : 0),
                "FFBRegime must be 1 exactly when the draw is below the fraction");
  }
  return TEST_PASS;
}

/**
 * @test    test_threshold_stays_across_snapshots
 * @brief   A galaxy's FFB threshold stays the same across snapshots while its host's MostBoundID
 *          changes: with the fraction ~0.5 between the draws of (-1, 63) ~0.67 and
 *          (123456789012, 16) ~0.35, the galaxy created at the first stays non-FFB at the second,
 *          where a hash of the current host would give FFB
 */
int test_threshold_stays_across_snapshots(void) {
  TEST_ASSERT(init_ok("1") == 0, "init must succeed");
  const double z = 7.0;
  const float m = mvir_at_offset(z, 0.0);
  const double f = sage26_ffb_fraction(m, z, TEST_HUBBLE_H);
  const double first_draw = from_bits(DEVIATE_IDM1_SNAP63);
  const double host_draw = from_bits(DEVIATE_ID123_SNAP16);
  TEST_ASSERT(host_draw < f && !(first_draw < f), "the fraction must separate the two draws");

  struct Halo halos[1];
  struct GalaxyData gals[1];
  make_row(&halos[0], &gals[0], 0, (double)m, -1, 0);
  gals[0].FFBDraw = MIMIC_SAGE_DRAW_UNSET;
  struct recording_seam s;
  observe_only(&s);
  TEST_ASSERT(run_process(halos, 1, &s, 63, z) == 0, "process must succeed");
  TEST_ASSERT(double_bits(gals[0].FFBDraw) == DEVIATE_IDM1_SNAP63 && gals[0].FFBRegime == 0,
              "the creation snapshot must set the draw and give FFBRegime 0");

  /* The host's MostBoundID is now another halo's, at another snapshot */
  halos[0].MostBoundID = 123456789012LL;
  observe_only(&s);
  TEST_ASSERT(run_process(halos, 1, &s, 16, z) == 0, "process must succeed");
  printf("\n  later snapshot, host MostBoundID changed: FFBDraw %a, FFBRegime %d", gals[0].FFBDraw,
         gals[0].FFBRegime);
  TEST_ASSERT(double_bits(gals[0].FFBDraw) == DEVIATE_IDM1_SNAP63,
              "the draw must be unchanged at the later snapshot");
  TEST_ASSERT(double_bits(s.trace[0].deviate) == DEVIATE_IDM1_SNAP63,
              "the later snapshot must compare the creation draw");
  TEST_ASSERT(gals[0].FFBRegime == 0, "the FFB outcome must not follow the host's hash");
  return TEST_PASS;
}

/**
 * @test    test_first_sighting_sets_once
 * @brief   The first-sighting step sets an unset draw (reporting 1) and then leaves it, whatever
 *          MostBoundID and snapshot it is later given (reporting 0)
 */
int test_first_sighting_sets_once(void) {
  struct Halo halo;
  struct GalaxyData gal;
  make_row(&halo, &gal, 0, 1.0, -1, 0);
  gal.FFBDraw = MIMIC_SAGE_DRAW_UNSET;
  TEST_ASSERT(sage26rate_determine_ffb_regime_first_sighting(&halo, 63) == 1,
              "the first sighting must set the draw");
  TEST_ASSERT(double_bits(gal.FFBDraw) == DEVIATE_IDM1_SNAP63,
              "the draw must be halo_uniform(-1, 63, 3)");
  halo.MostBoundID = 0;
  TEST_ASSERT(sage26rate_determine_ffb_regime_first_sighting(&halo, 0) == 0,
              "a later sighting must not set the draw");
  TEST_ASSERT(double_bits(gal.FFBDraw) == DEVIATE_IDM1_SNAP63,
              "the draw must be unchanged when the MostBoundID and snapshot differ");
  return TEST_PASS;
}

/**
 * @test    test_unset_draw_refused
 * @brief   Classifying with an unset draw is refused, naming the row, and leaves the trace's
 *          classification untouched, whatever the mass
 */
int test_unset_draw_refused(void) {
  const float masses[2] = {mvir_at_offset(7.0, 1.0), 0.0f};
  for (int k = 0; k < 2; k++) {
    struct Sage26rateFfbRowTrace t;
    memset(&t, 0, sizeof(t));
    t.row = 3;
    t.most_bound_id = 777;
    t.snapshot = 63;
    t.redshift = 7.0;
    t.ffb_regime = -99;
    FILE *capture = tmpfile();
    TEST_ASSERT(capture != NULL, "the log capture must open");
    FILE *old_out = set_log_output(capture);
    const int status = sage26rate_determine_ffb_regime_classify((double)masses[k], TEST_HUBBLE_H,
                                                                MIMIC_SAGE_DRAW_UNSET, &t);
    set_log_output(old_out);
    const char *log = read_captured_log(capture);
    printf("\n  Mvir %g: status %d", (double)masses[k], status);
    TEST_ASSERT(status == -1, "an unset draw must be refused");
    TEST_ASSERT(t.ffb_regime == -99, "a refused row must not be classified");
    TEST_ASSERT(strstr(log, "row 3") != NULL && strstr(log, "777") != NULL,
                "the error must name the row and its MostBoundID");
    fclose(capture);
  }
  return TEST_PASS;
}

/**
 * @test    test_seam_tie
 * @brief   Through the seam, a deviate equal to the fraction gives 0 and one ulp below gives 1:
 *          SAGE26's comparison is strict. The seam supplies the deviate directly, so the tie and
 *          its neighbours are exact without searching for a halo and snapshot that hash to them.
 */
int test_seam_tie(void) {
  const double z = 7.0;
  const float m = mvir_at_offset(z, 0.02);
  const double f = sage26_ffb_fraction(m, z, TEST_HUBBLE_H);
  const double deviates[3] = {nextafter(f, 0.0), f, nextafter(f, 1.0)};
  const int expected[3] = {1, 0, 0};
  for (int d = 0; d < 3; d++) {
    TEST_ASSERT(init_ok("1") == 0, "init must succeed");
    struct Halo halos[1];
    struct GalaxyData gals[1];
    make_row(&halos[0], &gals[0], 0, (double)m, 41, 1 - expected[d]);
    struct recording_seam s;
    observe_only(&s);
    s.deviate_for_row[0] = deviates[d];
    TEST_ASSERT(run_process(halos, 1, &s, 12, z) == 0, "process must succeed");
    printf("\n  fraction %a, deviate %a -> FFBRegime %d", f, deviates[d], gals[0].FFBRegime);
    TEST_ASSERT(double_bits(s.trace[0].deviate) == double_bits(deviates[d]),
                "the seam's deviate must be the one compared");
    TEST_ASSERT(gals[0].FFBRegime == expected[d],
                "FFBRegime must be 1 exactly when the deviate is below the fraction");
  }
  return TEST_PASS;
}

// ============================================================================
// MAIN TEST RUNNER
// ============================================================================

int main(void) {
  printf("%s", BLUE);
  printf("============================================================\n");
  printf("Test Suite: sage26rate_determine_ffb_regime Module\n");
  printf("============================================================\n");
  printf("%s", NC);

  initialize_error_handling(LOG_LEVEL_WARNING, NULL);

  printf("\n%s--- Software Quality Tests ---%s\n", BLUE, NC);
  TEST_RUN(test_module_lifecycle);
  TEST_RUN(test_placement_refused);
  TEST_RUN(test_requires_transaction);

  printf("\n%s--- Classifier Tests ---%s\n", BLUE, NC);
  TEST_RUN(test_off_writes_nothing);
  TEST_RUN(test_empty_input_ignored);
  TEST_RUN(test_centrals_classified_others_kept);
  TEST_RUN(test_reads_narrowed_mvir);
  TEST_RUN(test_reads_current_redshift);
  TEST_RUN(test_first_sighting_keys);
  TEST_RUN(test_threshold_stays_across_snapshots);
  TEST_RUN(test_first_sighting_sets_once);
  TEST_RUN(test_unset_draw_refused);
  TEST_RUN(test_seam_tie);

  TEST_SUMMARY();
  return TEST_RESULT();
}
