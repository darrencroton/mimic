/**
 * @file    test_unit_sage26rate_starburst_feedback.c
 * @brief   Unit tests for sage26rate_starburst_feedback module
 *
 * Validates: the collisional starburst through the module's two channels (the disk-instability
 * burst, process_by_galaxy; the merger burst and its post-minor-merger recheck,
 * process_per_event), its feedback and yield arithmetic, the guards on bad state, and the
 * bulge star-formation history, FIRE, hydrogen and CGM routing wiring.
 *
 * Expected values are hand-computed from SAGE26's expressions (or written inline in the test with
 * SAGE26's operand order), never obtained by calling the module's own helpers. The values of
 * test_burst_clamps_bulge_to_stellar were worked in exact arithmetic from the inputs its comment
 * states.
 * Exact-arithmetic expectations are compared with close_to(): within 1e-6 of the expected value's
 * magnitude, or an absolute 1e-6 where that magnitude is below 1, which admits the float fields;
 * the values of test_burst_clamps_bulge_to_stellar are compared exactly.
 *
 * Test cases:
 *   - test_disk_instability_starburst: a disk-instability burst of four galaxies (feedback
 *     renormalised, ejection positive, the minor-burst yield branch, a metal-rich galaxy):
 *     every reservoir against a hand-computed value, mass and metal conservation, bulge growth
 *     equal to stellar growth through the instability channel, the trigger left untouched
 *   - test_energy_and_eta_are_parameters: EnergySN and EtaSN set the burst's supernova codes;
 *     with SAGE26's values the ejection is bit for bit the formula's; a doubled value changes it
 *   - test_burst_rates_use_full_interval: the burst's StarFormationRate divides by the host's
 *     full snapshot interval for both channels, independent of the substep count and of the
 *     merger event's dt; the outflow is the undivided reheated mass
 *   - test_merger_burst_bulge_channel: the merger burst credits MergerBulgeMass for a major
 *     merger or a spheroid-dominated target and InstabilityBulgeMass for a minor merger onto a
 *     disk-dominated target
 *   - test_per_event_recheck_black_hole_gating: the post-minor-merger recheck grows the black
 *     hole only with the quasar consumer configured and a ratio at most ThresholdMajorMerger
 *     (equality included)
 *   - test_merger_burst_yield_at_threshold: a merger burst at a ratio equal to
 *     ThresholdMajorMerger keeps its yield share in the cold gas; one double above it sends the
 *     whole yield to the central
 *   - test_burst_yield_carriers: the yield goes to the reservoirs the recipe names, then to the
 *     central's ejected gas, each only as far as its metal-free gas can carry it: with room for
 *     all, for part, in hot-phase gas the same burst has ejected, and with no carrier anywhere
 *   - test_burst_empties_reservoirs: a burst that locks up or reheats all the cold gas, or ejects
 *     all of the central's hot-phase gas, leaves no metals without gas and loses none
 *   - test_per_event_zero_ratio_bursts: a zero-ratio merger still bursts and samples the bulge
 *     history
 *   - test_process_guards: process() on bad state (ngal != 1, a NULL host galaxy, a NULL central
 * galaxy, a non-positive event dt, a negative or non-finite MergerEventTime on the event's target,
 *     invalid history bins, invalid and sentinel timesteps) returns the right status and writes
 *     nothing
 *   - test_recheck_quasar_burst_time: the post-minor-merger recheck's black-hole growth stores the
 *     float of the target's MergerEventTime (the substep's lookback time from the merging
 *     satellite's dT) in TimeOfLastQuasarBurst, bit for bit, where a wrong dT or substep gives
 *     another float; without the recheck's growth the field keeps -1
 *   - test_no_burst_leaves_state: no trigger, or a trigger with no cold gas, leaves the galaxy
 *     bit for bit unchanged
 *   - test_zero_vvir: a burst on a zero-Vvir host forms stars and ejects nothing
 *   - test_module_initialization: module_system_init accepts the module's placement
 *   - test_instability_burst_samples_bulge_history: the disk-instability burst samples
 *     SfrBulge[bin] += stars / dt with the galaxy's substep dt, and accumulates the gas
 *   - test_merger_burst_samples_with_event_dt: the merger burst samples at the substep's
 *     bin with the satellite's substep dt carried in the event (value1)
 *   - test_post_merger_recheck_samples_with_event_dt: the post-merger instability burst
 *     samples the same bin with the same dt
 *   - test_burst_clamps_bulge_to_stellar: three consecutive instability bursts whose
 *     BulgeMass sum ends above StellarMass by rounding: BulgeMass is clamped to StellarMass,
 *     exactly
 *   - test_hydrogen_refresh_module_wiring: the module's burst caps H2gas and refreshes H1gas
 *   - test_hydrogen_refresh_invariants: the refresh overwrites a stale H1gas with the atomic
 *     remainder less its ionised fraction (none without a disk radius), caps H2gas only against
 *     the double budget, floors a negative remainder to 0, keeps a -0.0 H2gas and runs for a
 *     zero-star burst
 *   - test_burst_hydrogen_refresh_ionisation_cut: a burst that forms stars, followed by the
 *     refresh: H1gas is SAGE26's neutral_atomic_hydrogen of the cold gas the burst leaves, below
 *     the plain remainder
 *   - test_hydrogen_cap_recheck_growth: the post-minor-merger recheck's black-hole growth
 *     caps the hydrogen (its hydrogen-cap locals)
 *   - test_fire_burst_budget_independent: the burst's FIRE budget against
 *     SAGE26's expressions written in the test, across the scaling's guards, floor and slopes
 *     and both caps, MassLoading left unwritten
 *   - test_fire_burst_reads_host_and_snapshot: the burst reads its host's float Vvir, not its FoF
 *     central's, and the redshift of the snapshot being evolved to, not the stored snapshot's of
 *     its host or its central; it writes no MassLoading
 *   - test_fire_burst_wiring_by_channel: each module channel (the merger burst, the instability
 *     burst) bursts its host with the host's own Vvir and the current snapshot's redshift
 *   - test_fire_burst_wiring_recheck: the post-minor-merger recheck's own burst forms its FIRE
 *     budget from the host's values
 *   - test_fire_burst_snapshot_refused: a snapshot being evolved to of -1 or the table size is
 *     refused through a burst, naming it and the table size, and the burst writes nothing
 *   - test_burst_writes_bulge_history_bins: a burst writes SFHMassBulge and MHMetalsBulge of the
 *     bursting galaxy at the snapshot being evolved to (not its stored SnapNum), with SAGE26's
 *     values, after the commit; no disk bin and no other column changes
 *   - test_recheck_reaches_history_bins: a minor merger moves no disk history without the
 *     recheck; with it, the recheck's stellar transfer moves the same fraction of every disk bin
 *     to the bulge and its own burst adds to the merger burst's bulge bin, all through the shared
 *     helpers the burst calls (not a module entry point)
 *   - test_cgm_burst_module_channels: both regimes on the same input, through the module's two
 *     channels: the feedback and the escaping yield reach the FoF central's CGM
 *     pair (its Regime 0) or hot pair (Regime 1); the burst host holds the
 *     other Regime; the unselected pair and the host's own pairs unchanged
 *   - test_cgm_burst_recheck_sites: the post-minor-merger recheck's own sites: its quasar wind
 *     selects by the burst HOST's Regime, its nested burst's feedback and yield by the FoF
 *     central's, as do the outer burst's
 *   - test_ffb_target_merger_continuation: a minor merger on a feedback-free-burst
 *     target (FFBRegime 1) grows its black hole (the quasar consumer), bursts and runs the
 *     post-merger instability recheck exactly as on the same target with FFBRegime 0: the two end
 *     states are bytewise equal but for FFBRegime, which each target keeps; the recheck is shown
 *     to act (bulge, black hole, accretion and cold gas differ from the run without it) and to
 *     conserve the baryons of the target and its central
 *
 * The burst's loading and coupling carry the FIRE scaling (1 + z)^1.25 * (Vvir / 60)^-1 (for a Vvir
 * of at least 60 km/s). A test whose hand-worked masses take FeedbackReheatingEpsilon and
 * FeedbackEjectionEfficiency as they stand bursts where that scaling is 1: at Vvir 60 and redshift
 * 0 where it needs it exactly, and otherwise at the redshift set_unit_fire_scaling gives.
 *
 * In the hydrogen tests the remainder is formed with C's correctly rounded fma, as the shared
 * helper forms it, and the ionised fraction is SAGE26's expression written in the test. In the FIRE
 * tests each expectation is SAGE26's expression written in the test with its operand order and
 * literal constants (sb_fire_expected), or the fixture's input, never a call of the package's FIRE
 * helpers.
 *
 * @author  Mimic Development Team
 * @date    2025-12-23
 */

#include "../../../../tests/framework/test_framework.h"
#include "core/module_registry.h"
#include "../../../../tests/framework/test_phase_config.h"
#include "core/module_interface.h"
#include "include/types.h"
#include "include/proto.h"
#include "include/globals.h"
#include "util/error.h"
#include "util/memory.h"
#include "module_system/generated/event_contracts.h"
#include "shared/sage_sfr_history.h"
#include "shared/sage_starburst_physics.h"

#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>

/* Shared sage26rate test fixture boilerplate (counters, config reset, module registration) */
#define SAGE_TEST_LOCAL_RESET_CONFIG /* this file keeps a custom reset_config() */
#include "modules/_tests/conservation_fixture.h"
#include "modules/_tests/sage_test_fixtures.h"

/* Module functions (extern declarations for direct testing) */
extern int sage26rate_quasar_mode_init(void);
extern int sage26rate_quasar_mode_process(struct ModuleContext *ctx, struct Halo *halos, int ngal);
extern int sage26rate_quasar_mode_cleanup(void);
extern int sage26rate_starburst_feedback_init(void);
extern int sage26rate_starburst_feedback_process(struct ModuleContext *ctx, struct Halo *halos,
                                                 int ngal);
extern int sage26rate_starburst_feedback_cleanup(void);

// ============================================================================
// TEST FIXTURES
// ============================================================================

/* The merger event time the fixtures' merger targets carry (MergerEventTime), in code units */
#define SB_MERGER_EVENT_TIME 13.85

/**
 * @brief   Initialize global unit conversion constants
 *
 * CRITICAL: The module uses global unit variables (MimicConfig.UnitEnergy_in_cgs,
 * MimicConfig.UnitMass_in_g) to convert physical constants to code units. These must be initialized
 * before calling sage26rate_starburst_feedback_init() or the SN code-unit constants will be
 * garbage.
 */
static void init_unit_constants(void) {
  /* Standard cosmological unit system */
  MimicConfig.UnitLength_in_cm = 3.08568e24;    /* 1 Mpc in cm */
  MimicConfig.UnitVelocity_in_cm_per_s = 1.0e5; /* 1 km/s in cm/s */
  MimicConfig.UnitMass_in_g = 1.989e43;         /* 1e10 Msun in g */

  /* Derived units */
  MimicConfig.UnitTime_in_s = MimicConfig.UnitLength_in_cm / MimicConfig.UnitVelocity_in_cm_per_s;
  MimicConfig.UnitEnergy_in_cgs = MimicConfig.UnitMass_in_g * MimicConfig.UnitLength_in_cm *
                                  MimicConfig.UnitLength_in_cm /
                                  (MimicConfig.UnitTime_in_s * MimicConfig.UnitTime_in_s);
}

/* SAGE26's EnergySN [erg] and EtaSN, the values the run files carry; reset_config restores them */
#define TEST_SAGE26_ENERGY_SN 1.0e51
#define TEST_SAGE26_ETA_SN 5.0e-3
static double sb_energy_sn = TEST_SAGE26_ENERGY_SN;
static double sb_eta_sn = TEST_SAGE26_ETA_SN;

/** The snapshot being evolved to, which setup_test_context gives every context: the last of the
 *  compiled list (63 on mini-Millennium and Millennium), since every burst writes its per-snapshot
 *  history bin */
#define DEFAULT_SB_SNAPSHOT (MIMIC_SNAPSHOT_ARRAY_LENGTH - 1)
static int sb_snapshot = DEFAULT_SB_SNAPSHOT;

/**
 * @brief   Reset global configuration state
 */
static void reset_config(void) {
  sb_snapshot = DEFAULT_SB_SNAPSHOT;
  sb_energy_sn = TEST_SAGE26_ENERGY_SN;
  sb_eta_sn = TEST_SAGE26_ETA_SN;
  memset(&MimicConfig, 0, sizeof(MimicConfig));
  init_unit_constants(); /* Always initialize unit constants after reset */

  /* Set Hubble_h before module init - required for SN code-unit constant calculation */
  MimicConfig.Hubble_h = 0.73;
  MimicConfig.UnitVelocity_in_cm_per_s = 1.0e5;          /* 1 km/s */
  MimicConfig.Snaplistlen = MIMIC_SNAPSHOT_ARRAY_LENGTH; /* the redshift table, every entry 0 */
}

/**
 * @brief Give the snapshot being evolved to the redshift at which SAGE26's FIRE scaling is 1 (to
 *        rounding) for a host of `vvir` km/s, at least 60: (1 + z)^1.25 = vvir / 60
 */
static void set_unit_fire_scaling(const double vvir) {
  MimicConfig.ZZ[sb_snapshot] = pow(vvir / 60.0, 0.8) - 1.0;
}

/**
 * @brief   Setup test galaxy with specified properties
 *
 * The stellar and bulge metals carry the cold gas's metallicity (zero for a galaxy with no
 * cold gas). The galaxy is in the hot regime (Regime 1), so its selected pair is its hot gas.
 *
 * @param   halo            Halo structure to initialize
 * @param   gal             Galaxy structure to initialize
 * @param   type            Halo type (0=central, 1=satellite, 2=orphan)
 * @param   mvir            Virial mass [1e10 Msun/h]
 * @param   vvir            Virial velocity [km/s]
 * @param   cold_gas        Cold gas mass [1e10 Msun/h]
 * @param   metals_cold     Metals in cold gas [1e10 Msun/h]
 * @param   stellar_mass    Stellar mass [1e10 Msun/h]
 * @param   bulge_mass      Bulge mass [1e10 Msun/h]
 * @param   hot_gas         Hot gas mass [1e10 Msun/h]
 * @param   metals_hot      Metals in hot gas [1e10 Msun/h]
 */
static void setup_test_galaxy(struct Halo *halo, struct GalaxyData *gal, int type, double mvir,
                              double vvir, double cold_gas, double metals_cold, double stellar_mass,
                              double bulge_mass, double hot_gas, double metals_hot) {
  memset(halo, 0, sizeof(struct Halo));
  memset(gal, 0, sizeof(struct GalaxyData));

  halo->Type = type;
  halo->Mvir = (float)mvir;
  halo->Vvir = (float)vvir;
  halo->SnapNum = 63;
  halo->dT = 0.1; /* Time interval for rate calculations */
  halo->galaxy = gal;

  const double metallicity = cold_gas > 0.0 ? metals_cold / cold_gas : 0.0;
  gal->ColdGas = cold_gas;
  gal->MetalsColdGas = metals_cold;
  gal->StellarMass = stellar_mass;
  gal->MetalsStellarMass = metallicity * stellar_mass;
  gal->BulgeMass = bulge_mass;
  gal->MetalsBulgeMass = metallicity * bulge_mass;
  gal->HotGas = hot_gas;
  gal->MetalsHotGas = metals_hot;
  gal->EjectedGas = 0.0;
  gal->MetalsEjectedGas = 0.0;
  gal->StarFormationRate = 0.0;
  gal->SupernovaOutflowRate = 0.0;
  gal->UnstableDiskGasFraction = 0.0;
  gal->Regime = 1;
  /* The event time the resolver writes on a merger target before each merger event */
  gal->MergerEventTime = SB_MERGER_EVENT_TIME;
  gal->TimeOfLastQuasarBurst = -1.0f;
}

/**
 * @brief   Setup test parameters
 *
 * @param   reheating_eps       Feedback reheating epsilon
 * @param   ejection_eff        Feedback ejection efficiency
 * @param   recycle_frac        Recycle fraction
 * @param   yield               Metal yield
 * @param   frac_z_leave        Fraction of metals leaving disk
 * @param   threshold_major     Major merger threshold
 */
static void setup_test_parameters(double reheating_eps, double ejection_eff, double recycle_frac,
                                  double yield, double frac_z_leave, double threshold_major) {
  /* Set model parameters in MimicConfig */
  int idx = 0;

  snprintf(MimicConfig.ModelParams[idx].param_name, MAX_STRING_LEN, "EnergySN");
  snprintf(MimicConfig.ModelParams[idx++].value, MAX_STRING_LEN, "%.17g", sb_energy_sn);
  snprintf(MimicConfig.ModelParams[idx].param_name, MAX_STRING_LEN, "EtaSN");
  snprintf(MimicConfig.ModelParams[idx++].value, MAX_STRING_LEN, "%.17g", sb_eta_sn);

  snprintf(MimicConfig.ModelParams[idx].param_name, MAX_STRING_LEN, "FeedbackReheatingEpsilon");
  snprintf(MimicConfig.ModelParams[idx++].value, MAX_STRING_LEN, "%.6f", reheating_eps);

  snprintf(MimicConfig.ModelParams[idx].param_name, MAX_STRING_LEN, "FeedbackEjectionEfficiency");
  snprintf(MimicConfig.ModelParams[idx++].value, MAX_STRING_LEN, "%.6f", ejection_eff);

  snprintf(MimicConfig.ModelParams[idx].param_name, MAX_STRING_LEN, "RecycleFraction");
  snprintf(MimicConfig.ModelParams[idx++].value, MAX_STRING_LEN, "%.6f", recycle_frac);

  snprintf(MimicConfig.ModelParams[idx].param_name, MAX_STRING_LEN, "Yield");
  snprintf(MimicConfig.ModelParams[idx++].value, MAX_STRING_LEN, "%.6f", yield);

  snprintf(MimicConfig.ModelParams[idx].param_name, MAX_STRING_LEN, "FracZleaveDisk");
  snprintf(MimicConfig.ModelParams[idx++].value, MAX_STRING_LEN, "%.6f", frac_z_leave);

  snprintf(MimicConfig.ModelParams[idx].param_name, MAX_STRING_LEN, "ThresholdMajorMerger");
  snprintf(MimicConfig.ModelParams[idx++].value, MAX_STRING_LEN, "%.6f", threshold_major);

  MimicConfig.NumModelParams = idx;
}

static void append_model_param(const char *param_name, double value) {
  const int idx = MimicConfig.NumModelParams;
  snprintf(MimicConfig.ModelParams[idx].param_name, MAX_STRING_LEN, "%s", param_name);
  snprintf(MimicConfig.ModelParams[idx].value, MAX_STRING_LEN, "%.6f", value);
  MimicConfig.NumModelParams = idx + 1;
}

static void setup_post_merger_recheck_parameters(int include_quasar) {
  append_model_param("StarFormingDiskFactor", 3.0);
  if (include_quasar) {
    append_model_param("BlackHoleGrowthRate", 0.02);
    append_model_param("QuasarModeEfficiency", 0.001);
  }
}

/**
 * @brief   Create minimal module context for testing
 *
 * @param   ctx             Context to initialize
 * @param   central_halo    Central halo (for ctx->central_galaxy)
 */
static void setup_test_context(struct ModuleContext *ctx, struct Halo *central_halo) {
  memset(ctx, 0, sizeof(struct ModuleContext));
  ctx->substep_dt = 0.01;
  ctx->redshift = 0.0;
  ctx->time = 13.8;
  ctx->snapshot_number = sb_snapshot;
  ctx->substep_number = 0;
  ctx->num_substeps = 1;
  ctx->params = &MimicConfig;
  ctx->central_galaxy = central_halo;

  /* Set unit conversions (typical values) */
  MimicConfig.UnitVelocity_in_cm_per_s = 1.0e5; /* 1 km/s */
  MimicConfig.Hubble_h = 0.73;
}

/**
 * @brief Assert `cond`, naming the table row that failed in the failure message
 */
#define ROW_ASSERT(cond, row, what)                                                                \
  do {                                                                                             \
    char row_msg[192];                                                                             \
    snprintf(row_msg, sizeof(row_msg), "%s: %s", (row), (what));                                   \
    TEST_ASSERT((cond), row_msg);                                                                  \
  } while (0)

/**
 * @brief Whether a field equals its exact-arithmetic expectation
 *
 * The callers include float fields (one part in 1.7e7), so a hand-computed expectation is matched
 * to one part in 1e6 of its value, and to 1e-6 absolute for a value below 1.
 */
static int close_to(const double actual, const double expected) {
  return fabs(actual - expected) <= 1e-6 * fmax(1.0, fabs(expected));
}

/** @brief A merger event from SAGE26's resolver with the given mass ratio and substep dt */
static struct ModuleEvent merger_event(const double mass_ratio, const double dt) {
  struct ModuleEvent event = {.producer_module_id =
                                  MODULE_ID_SAGE26RATE_RESOLVE_MERGERS_AND_DISRUPTION,
                              .event_id = SAGE26RATE_RESOLVE_MERGERS_AND_DISRUPTION_EVENT_MERGER,
                              .source_index = 2,
                              .target_index = 1,
                              .value0 = mass_ratio,
                              .value1 = dt};
  return event;
}

// ============================================================================
// BULGE STAR-FORMATION HISTORY ACCESS
// ============================================================================

/** @brief Element (history, bin) of a galaxy */
static float bulge_history(struct GalaxyData *gal, const enum MimicSageSfrHistory h,
                           const int bin) {
  return *mimic_sage_sfr_history(gal, h, bin);
}

/** @brief Whether every element of the three bulge histories outside `bin` is zero */
static int bulge_history_zero_outside(struct GalaxyData *gal, const int bin) {
  const enum MimicSageSfrHistory bulge[] = {MIMIC_SFR_HISTORY_BULGE,
                                            MIMIC_SFR_HISTORY_BULGE_COLD_GAS,
                                            MIMIC_SFR_HISTORY_BULGE_COLD_GAS_METALS};
  for (int h = 0; h < 3; h++) {
    for (int k = 0; k < MIMIC_SAGE_SFR_STEPS; k++) {
      if (k != bin && bulge_history(gal, bulge[h], k) != 0.0f) {
        return 0;
      }
    }
  }
  return 1;
}

/**
 * @brief Seed distinct non-zero per-snapshot bins (SFHMassDisk, SFHMassBulge, MHMetalsDisk,
 *        MHMetalsBulge), so a write to the wrong array or column, or a move, shows
 */
static void seed_snapshot_histories(struct GalaxyData *gal) {
  for (int s = 0; s < MIMIC_SNAPSHOT_ARRAY_LENGTH; s++) {
    gal->SFHMassDisk[s] = 0.01f * (float)(s + 1);
    gal->SFHMassBulge[s] = 0.003f * (float)(s + 1);
    gal->MHMetalsDisk[s] = 0.0002f * (float)(s + 1);
    gal->MHMetalsBulge[s] = 0.00006f * (float)(s + 1);
  }
}

// ============================================================================
// THE MINOR MERGER SCENARIO
// ============================================================================

/**
 * What one minor-merger run configures: which consumers sit in the pipeline (the module reads
 * the pipeline at init to decide whether the post-merger recheck and its black-hole growth are
 * enabled) and the merger event it processes.
 */
struct MinorMerger {
  int disk_instability; /**< sage26rate_disk_instability by galaxy: the post-merger recheck */
  int quasar;           /**< sage26rate_quasar_mode per event: the recheck grows the black hole */
  int quasar_consumer;  /**< also run the quasar module's own merger event, before the burst */
  double ratio;         /**< the event's mass ratio (value0) */
  double event_dt;      /**< the event's substep dt (value1) */
  int ffb_regime;       /**< the target's FFBRegime */
  int num_substeps;     /**< the context's substep count */
  int substep_number;   /**< the context's substep */
  double merger_event_time; /**< the target's MergerEventTime, as the resolver writes it */
  int seed_histories;       /**< seed the target's per-snapshot bins (seed_snapshot_histories) */
};

/** The default scenario: no consumers, a ratio of 0.2 (below ThresholdMajorMerger 0.3), one substep
 */
static const struct MinorMerger MINOR_MERGER_DEFAULT = {
    .ratio = 0.2, .event_dt = 0.1, .num_substeps = 1, .merger_event_time = SB_MERGER_EVENT_TIME};

/** The merger target's input state: a satellite whose disk is stable */
#define MINOR_TARGET_COLD 8.0
#define MINOR_TARGET_STELLAR 5.0
#define MINOR_TARGET_HOT 5.0
#define MINOR_TARGET_BLACK_HOLE 0.05
#define MINOR_CENTRAL_HOT 40.0

/**
 * @brief Run one merger event through sage26rate_starburst_feedback on a satellite target (cold gas
 *        8, stellar mass 5, hot gas 5, black hole 0.05) and its FoF central (hot gas 40)
 *
 * The module is initialised with the pipeline `cfg` describes and configured with
 * FeedbackReheatingEpsilon 1, no ejection, FracZleaveDisk 0 and ThresholdMajorMerger 0.3; the run
 * allocates through the caller's memory system.
 *
 * @param cfg          The scenario
 * @param target_out   Receives the target's end state
 * @param central_out  Receives the central's end state, may be NULL
 * @return 0 on success; non-zero if an init or a process call failed
 */
static int run_minor_merger(const struct MinorMerger *cfg, struct GalaxyData *target_out,
                            struct GalaxyData *central_out) {
  reset_config();
  setup_test_parameters(1.0, 0.0, 0.43, 0.03, 0.0, 0.3);
  if (cfg->disk_instability || cfg->quasar) {
    setup_post_merger_recheck_parameters(cfg->quasar);
  }
  if (cfg->disk_instability) {
    test_phase_add("galaxy_physics", "sage26rate_disk_instability", PROCESSING_MODE_BY_GALAXY);
  }
  if (cfg->quasar_consumer) {
    test_phase_add("satellite_mergers", "sage26rate_resolve_mergers_and_disruption",
                   PROCESSING_MODE_FULL_HALO);
  }
  if (cfg->quasar) {
    test_phase_add("satellite_mergers", "sage26rate_quasar_mode", PROCESSING_MODE_PER_EVENT);
  }
  if (cfg->quasar_consumer) {
    test_phase_add("satellite_mergers", "sage26rate_starburst_feedback", PROCESSING_MODE_PER_EVENT);
  }
  MimicConfig.G = 43007.1;
  int status = (cfg->quasar_consumer && sage26rate_quasar_mode_init() != 0) ||
               sage26rate_starburst_feedback_init() != 0;

  struct Halo central, target;
  struct GalaxyData central_gal, target_gal;
  setup_test_galaxy(&central, &central_gal, 0, 120.0, 220.0, 4.0, 0.08, 6.0, 1.5, MINOR_CENTRAL_HOT,
                    0.8);
  setup_test_galaxy(&target, &target_gal, 1, 30.0, 140.0, MINOR_TARGET_COLD, 0.16,
                    MINOR_TARGET_STELLAR, 1.0, MINOR_TARGET_HOT, 0.1);
  target.Vmax = 120.0;
  target_gal.DiskScaleRadius = 5.0;
  target_gal.BlackHoleMass = MINOR_TARGET_BLACK_HOLE;
  target_gal.FFBRegime = cfg->ffb_regime;
  target_gal.MergerEventTime = cfg->merger_event_time;
  if (cfg->seed_histories) {
    seed_snapshot_histories(&target_gal);
  }

  struct ModuleContext ctx;
  setup_test_context(&ctx, &central);
  ctx.num_substeps = cfg->num_substeps;
  ctx.substep_number = cfg->substep_number;
  struct ModuleEvent event = merger_event(cfg->ratio, cfg->event_dt);
  ctx.active_event = &event;
  if (status == 0 && cfg->quasar_consumer) {
    status = sage26rate_quasar_mode_process(&ctx, &target, 1) != 0;
  }
  if (status == 0) {
    status = sage26rate_starburst_feedback_process(&ctx, &target, 1) != 0;
  }
  *target_out = target_gal;
  if (central_out != NULL) {
    *central_out = central_gal;
  }

  sage26rate_starburst_feedback_cleanup();
  if (cfg->quasar_consumer) {
    sage26rate_quasar_mode_cleanup();
  }
  test_free_substep_phases();
  return status;
}

// ============================================================================
// BURST ARITHMETIC, RATES AND BULGE CHANNEL
// ============================================================================

/**
 * @test    test_disk_instability_starburst
 * @brief   A disk-instability burst (mode 1: eburst is the unstable fraction itself) of a central
 *          with ColdGas 10, Mvir 100, StellarMass 5, BulgeMass 1, HotGas 50 and MetalsHotGas 1,
 *          at FeedbackReheatingEpsilon 3, FeedbackEjectionEfficiency 0.5, RecycleFraction 0.43,
 *          Yield 0.03, FracZleaveDisk 0.5 and ThresholdMajorMerger 0.3, at the redshift where
 *          the FIRE scaling is 1
 *
 * Every expectation is worked by hand from SAGE26's recipe. With a trigger of 0.5, stars would be
 * 5 and the reheated mass 15, more than the 10 of cold gas, so both scale by 10 / 20: stars 2.5,
 * reheated 7.5. The cold gas, the stellar mass and the bulge lose or gain 0.57 * 2.5 = 1.425 (the
 * recycled fraction stays in the cold gas), the reheated gas goes to the central's hot gas with
 * the cold gas's metallicity, and the yield, 0.03 * stars of metals, takes SAGE26's retained
 * branch, (mode == 1 || mass_ratio <= ThreshMajorMerger) with more than 1e-8 of cold gas left,
 * whatever the unstable fraction: FracZleaveDisk * exp(-Mvir / 30) = 0.0178370 of it escapes to
 * the hot gas and the rest enriches the cold gas (0.0736622 of metals for 2.5 of stars). A SAGE26
 * energy product EtaSN * EnergySN of 251382.604 (in the test's units) makes the ejection
 * (0.5 * 251382.6 / Vvir^2 - 3) * stars, negative and so floored to 0 at Vvir 300.
 * Rows:
 *   - Vvir 300, trigger 0.5 (above ThresholdMajorMerger): renormalised, no ejection, the yield
 *     retained less its escaping share
 *   - Vvir 100, trigger 0.5: the ejection (0.5 * 251382.6 / 1e4 - 3) * 2.5 = 23.9228 leaves the
 *     central's hot gas with its metallicity 1.15 / 57.5, before the yield's escaping share
 *   - Vvir 300, trigger 0.2: stars 2 and reheated 6 need no renormalisation, and the same share
 *     of a yield of 0.06 escapes
 *   - Vvir 300, trigger 0.3 (equal to ThresholdMajorMerger), Z = 0.05: the metals scale with the
 *     cold gas's metallicity, and the yield is retained as at 0.5
 *
 * Each row must also conserve mass and metals, grow the bulge by what the stellar mass gains,
 * credit the instability channel only and leave the trigger untouched.
 */
int test_disk_instability_starburst(void) {
  const struct {
    const char *name;
    double vvir;
    double metals_cold; /* input */
    double trigger;
    double cold, metals_cold_out, stellar, metals_stellar, bulge, metals_bulge, hot, metals_hot,
        ejected, metals_ejected, outflow, sfr, instability_bulge; /* expected end state */
  } rows[] = {
      {"Vvir 300, renormalised, no ejection", 300.0, 0.2, 0.5, 1.075, 0.09516222525, 6.425, 0.1285,
       2.425, 0.0485, 57.5, 1.15133777475, 0.0, 0.0, 7.5, 25.0, 1.425},
      {"Vvir 100, ejection", 100.0, 0.2, 0.5, 1.075, 0.09516222525, 6.425, 0.1285, 2.425, 0.0485,
       33.57717446, 0.67288126375, 23.92282554, 0.478456511, 7.5, 25.0, 1.425},
      {"trigger 0.2, minor yield branch", 300.0, 0.2, 0.2, 2.86, 0.11612978, 6.14, 0.1228, 2.14,
       0.0428, 56.0, 1.12107022, 0.0, 0.0, 6.0, 20.0, 1.14},
      {"Z 0.05, trigger 0.3", 300.0, 0.5, 0.3, 1.075, 0.12741222525, 6.425, 0.32125, 2.425, 0.12125,
       57.5, 1.37633777475, 0.0, 0.0, 7.5, 25.0, 1.425},
  };

  init_memory_system(0);
  for (size_t k = 0; k < sizeof(rows) / sizeof(rows[0]); k++) {
    const char *name = rows[k].name;
    reset_config();
    setup_test_parameters(3.0, 0.5, 0.43, 0.03, 0.5, 0.3);
    ROW_ASSERT(sage26rate_starburst_feedback_init() == 0, name, "Module init should succeed");

    struct Halo halo;
    struct GalaxyData gal;
    setup_test_galaxy(&halo, &gal, 0, 100.0, rows[k].vvir, 10.0, rows[k].metals_cold, 5.0, 1.0,
                      50.0, 1.0);
    gal.UnstableDiskGasFraction = rows[k].trigger;
    set_unit_fire_scaling(rows[k].vvir);
    struct ModuleContext ctx;
    setup_test_context(&ctx, &halo);

    const double mass_before = gal.ColdGas + gal.StellarMass + gal.HotGas + gal.EjectedGas;
    const double metals_before = gal.MetalsColdGas + gal.MetalsStellarMass + gal.MetalsHotGas;
    const double stellar_before = gal.StellarMass;
    const double bulge_before = gal.BulgeMass;

    ROW_ASSERT(sage26rate_starburst_feedback_process(&ctx, &halo, 1) == 0, name,
               "Process function should succeed");

    ROW_ASSERT(close_to(gal.ColdGas, rows[k].cold), name, "ColdGas");
    ROW_ASSERT(close_to(gal.MetalsColdGas, rows[k].metals_cold_out), name, "MetalsColdGas");
    ROW_ASSERT(close_to(gal.StellarMass, rows[k].stellar), name, "StellarMass");
    ROW_ASSERT(close_to(gal.MetalsStellarMass, rows[k].metals_stellar), name, "MetalsStellarMass");
    ROW_ASSERT(close_to(gal.BulgeMass, rows[k].bulge), name, "BulgeMass");
    ROW_ASSERT(close_to(gal.MetalsBulgeMass, rows[k].metals_bulge), name, "MetalsBulgeMass");
    ROW_ASSERT(close_to(gal.HotGas, rows[k].hot), name, "HotGas");
    ROW_ASSERT(close_to(gal.MetalsHotGas, rows[k].metals_hot), name, "MetalsHotGas");
    ROW_ASSERT(close_to(gal.EjectedGas, rows[k].ejected), name, "EjectedGas");
    ROW_ASSERT(close_to(gal.MetalsEjectedGas, rows[k].metals_ejected), name, "MetalsEjectedGas");
    ROW_ASSERT(close_to(gal.SupernovaOutflowRate, rows[k].outflow), name,
               "SupernovaOutflowRate is the undivided reheated mass");
    ROW_ASSERT(close_to(gal.StarFormationRate, rows[k].sfr), name,
               "StarFormationRate is stars / dT");
    ROW_ASSERT(close_to(gal.InstabilityBulgeMass, rows[k].instability_bulge), name,
               "InstabilityBulgeMass");
    ROW_ASSERT(gal.MergerBulgeMass == 0.0f, name,
               "A disk-instability burst credits no merger bulge");

    /* Conservation, independently of the expected end state */
    ROW_ASSERT(close_to(gal.ColdGas + gal.StellarMass + gal.HotGas + gal.EjectedGas, mass_before),
               name, "Total mass should be conserved");
    ROW_ASSERT(close_to(gal.MetalsColdGas + gal.MetalsStellarMass + gal.MetalsHotGas +
                            gal.MetalsEjectedGas,
                        metals_before + 0.03 * (gal.StellarMass - stellar_before) / 0.57),
               name, "Metals should be conserved apart from the yield of the stars formed");
    ROW_ASSERT(fabs((gal.BulgeMass - bulge_before) - (gal.StellarMass - stellar_before)) <= 1e-6,
               name, "Bulge growth should equal stellar mass growth");

    /* Trigger lifecycle is owned by the instability modules, not the burst */
    ROW_ASSERT(gal.UnstableDiskGasFraction == rows[k].trigger, name,
               "Disk-instability trigger should remain unchanged");

    sage26rate_starburst_feedback_cleanup();
  }
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test    test_energy_and_eta_are_parameters
 * @brief   EnergySN and EtaSN set the burst's supernova codes: a burst at Vvir 100 and redshift 0
 *          ejects the amount SAGE26's formula gives from them
 *
 * The trigger 0.5 on ColdGas 10 gives stars 5 and, with the FIRE scaling s = 1 / (100 / 60) and
 * FeedbackReheatingEpsilon 3, reheated 3 s * 5, both scaled down to the 10 of cold gas. With
 * FeedbackEjectionEfficiency 0.5 the supernova energy is 0.5 s * 0.5 * stars * EtaSNcode *
 * EnergySNcode, the lifting energy 0.5 * reheated * Vvir^2 and the ejection their difference over
 * 0.5 * Vvir^2, with the codes formed as SAGE26 forms them. Known-good: EnergySN
 * 1.0e51 and EtaSN 5.0e-3 give, bit for bit, the codes formed from those values. Known-bad: with
 * EnergySN or EtaSN doubled the ejected mass differs from it and equals, bit for bit, the formula
 * with the doubled code, so a parameter the module ignored would be caught.
 */
int test_energy_and_eta_are_parameters(void) {
  static const double sets[3][2] = {
      {TEST_SAGE26_ENERGY_SN, TEST_SAGE26_ETA_SN},
      {2.0 * TEST_SAGE26_ENERGY_SN, TEST_SAGE26_ETA_SN},
      {TEST_SAGE26_ENERGY_SN, 2.0 * TEST_SAGE26_ETA_SN},
  };
  double ejected[3];
  init_memory_system(0);
  for (int i = 0; i < 3; i++) {
    reset_config();
    sb_energy_sn = sets[i][0];
    sb_eta_sn = sets[i][1];
    setup_test_parameters(3.0, 0.5, 0.43, 0.03, 0.5, 0.3);
    TEST_ASSERT(sage26rate_starburst_feedback_init() == 0, "Module init should succeed");
    struct Halo halo;
    struct GalaxyData gal;
    setup_test_galaxy(&halo, &gal, 0, 100.0, 100.0, 10.0, 0.2, 5.0, 1.0, 50.0, 1.0);
    gal.UnstableDiskGasFraction = 0.5;
    struct ModuleContext ctx;
    setup_test_context(&ctx, &halo);
    TEST_ASSERT(sage26rate_starburst_feedback_process(&ctx, &halo, 1) == 0,
                "Process should succeed");
    ejected[i] = gal.EjectedGas;
    sage26rate_starburst_feedback_cleanup();

    const double energy_code = sets[i][0] / MimicConfig.UnitEnergy_in_cgs * MimicConfig.Hubble_h;
    const double eta_code =
        sets[i][1] * (MimicConfig.UnitMass_in_g / SOLAR_MASS) / MimicConfig.Hubble_h;
    const double vvir = 100.0;
    const double scaling = 1.0 / (vvir / 60.0);
    double stars = 0.5 * 10.0;
    double reheated = 3.0 * scaling * stars;
    const double fac = 10.0 / (stars + reheated);
    stars *= fac;
    reheated *= fac;
    const double energy_fb = 0.5 * scaling * 0.5 * stars * (eta_code * energy_code);
    const double energy_lift = 0.5 * reheated * vvir * vvir;
    const double expected_double = (energy_fb - energy_lift) / (0.5 * vvir * vvir);
    TEST_ASSERT(expected_double > 0.0, "the row ejects, so the codes matter");
    TEST_ASSERT(memcmp(&ejected[i], &expected_double, sizeof(double)) == 0,
                "The ejected mass is SAGE26's formula from EnergySN and EtaSN, bit for bit");
  }
  TEST_ASSERT(ejected[1] != ejected[0], "A different EnergySN must change the ejection");
  TEST_ASSERT(ejected[2] != ejected[0], "A different EtaSN must change the ejection");
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @brief One burst of the given channel, returning the host's end state
 *
 * The instability channel bursts a central whose UnstableDiskGasFraction is 0.5 over a halo
 * interval `host_dt` of `num_substeps` substeps. The merger channel bursts a satellite target
 * (halo interval `host_dt`) onto its central (halo interval `central_dt`) with an event of ratio
 * 0.3 and substep dt `event_dt`. The FIRE scaling of either host is 1.
 */
static void run_rate_burst(const int merger, const double host_dt, const int num_substeps,
                           const double event_dt, const double central_dt,
                           struct GalaxyData *host_out) {
  reset_config();
  setup_test_parameters(3.0, 0.5, 0.43, 0.03, 0.5, 0.3);
  sage26rate_starburst_feedback_init();
  struct Halo central, host;
  struct GalaxyData central_gal, host_gal;
  struct ModuleContext ctx;
  struct ModuleEvent event = merger_event(0.3, event_dt);
  if (merger) {
    setup_test_galaxy(&central, &central_gal, 0, 120.0, 260.0, 4.0, 0.08, 6.0, 1.5, 40.0, 0.8);
    central.dT = central_dt;
    setup_test_galaxy(&host, &host_gal, 1, 25.0, 180.0, 8.0, 0.16, 2.0, 0.5, 5.0, 0.1);
    setup_test_context(&ctx, &central);
    ctx.active_event = &event;
  } else {
    setup_test_galaxy(&host, &host_gal, 0, 100.0, 300.0, 10.0, 0.2, 5.0, 1.0, 50.0, 1.0);
    host_gal.UnstableDiskGasFraction = 0.5;
    setup_test_context(&ctx, &host);
  }
  host.dT = host_dt;
  set_unit_fire_scaling(host.Vvir);
  ctx.num_substeps = num_substeps;
  sage26rate_starburst_feedback_process(&ctx, &host, 1);
  *host_out = host_gal;
  sage26rate_starburst_feedback_cleanup();
}

/**
 * @test    test_burst_rates_use_full_interval
 * @brief   Both channels' bursts normalise StarFormationRate by the host's FULL
 *          snapshot interval (halo->dT), like the normal disk star-formation channel, so the
 *          reported rate is the snapshot mean: stars / dT, invariant to the substep count and
 *          independent of the merger event's substep dt (value1)
 *
 * The outflow is SAGE26's undivided OutflowRate += reheated mass (normalised once per halo by
 * sage26rate_finalize_cooling_heating), so it involves no interval at all: it is bit-identical
 * between two runs that differ only in their intervals.
 *
 * Rows: the instability burst (stars 2.5, reheated 7.5 after the renormalisation) at dT 0.2 with
 * one substep and with two; the merger burst of ratio 0.3 on a target with ColdGas 8 (stars
 * 0.56 * 0.3^0.7 * 8, reheated 3 * stars, no renormalisation) with target dT 0.9, event dt 0.1
 * against target dT 0.2, event dt 0.2 (and different central intervals).
 */
int test_burst_rates_use_full_interval(void) {
  const double merger_stars = 0.56 * pow(0.3, 0.7) * 8.0;
  const struct {
    const char *name;
    int merger;
    double stars, reheated;
    /* the two runs: host dT, substeps, event dt, central dT */
    double dt_a, event_dt_a, central_dt_a, dt_b, event_dt_b, central_dt_b;
    int substeps_a, substeps_b;
  } rows[] = {
      {"instability burst, 1 substep against 2", 0, 2.5, 7.5, 0.2, 0.0, 0.0, 0.2, 0.0, 0.0, 1, 2},
      {"merger burst, target dT 0.9 against 0.2", 1, merger_stars, 3.0 * merger_stars, 0.9, 0.1,
       0.05, 0.2, 0.2, 0.8, 1, 1},
  };

  init_memory_system(0);
  for (size_t k = 0; k < sizeof(rows) / sizeof(rows[0]); k++) {
    const char *name = rows[k].name;
    struct GalaxyData a, b;
    run_rate_burst(rows[k].merger, rows[k].dt_a, rows[k].substeps_a, rows[k].event_dt_a,
                   rows[k].central_dt_a, &a);
    run_rate_burst(rows[k].merger, rows[k].dt_b, rows[k].substeps_b, rows[k].event_dt_b,
                   rows[k].central_dt_b, &b);

    ROW_ASSERT(close_to(a.StarFormationRate, rows[k].stars / rows[k].dt_a), name,
               "StarFormationRate is stars / the full interval (first run)");
    ROW_ASSERT(close_to(b.StarFormationRate, rows[k].stars / rows[k].dt_b), name,
               "StarFormationRate is stars / the full interval (second run)");
    ROW_ASSERT(close_to(a.SupernovaOutflowRate, rows[k].reheated), name,
               "The outflow is the reheated mass");
    ROW_ASSERT(a.SupernovaOutflowRate == b.SupernovaOutflowRate, name,
               "The outflow is the undivided reheated mass, independent of any interval");
    ROW_ASSERT(a.StellarMass == b.StellarMass && a.ColdGas == b.ColdGas, name,
               "The masses are independent of the intervals");
  }
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test    test_merger_burst_bulge_channel
 * @brief   The merger burst credits the locked stars to MergerBulgeMass for a major
 *          merger (ratio above ThresholdMajorMerger) or a spheroid-dominated target, and to
 *          InstabilityBulgeMass for a minor merger onto a disk-dominated target, the morphology
 *          the resolver carried with the event in MergerDiskDominated
 *
 * One credited channel gets (1 - RecycleFraction) of the burst's stars, 0.57 * 0.56 * ratio^0.7 *
 * ColdGas 10 (no renormalisation at FeedbackReheatingEpsilon 1); the other stays exactly 0. A
 * ratio equal to the threshold is not major.
 */
int test_merger_burst_bulge_channel(void) {
  const struct {
    const char *name;
    double ratio;
    int disk_dominated;
    int merger_channel;
  } rows[] = {
      {"major merger, disk-dominated target", 0.5, 1, 1},
      {"major merger, spheroid-dominated target", 0.5, 0, 1},
      {"minor merger, disk-dominated target", 0.2, 1, 0},
      {"minor merger, spheroid-dominated target", 0.2, 0, 1},
      {"ratio at the threshold, disk-dominated target", 0.3, 1, 0},
  };

  init_memory_system(0);
  for (size_t k = 0; k < sizeof(rows) / sizeof(rows[0]); k++) {
    const char *name = rows[k].name;
    reset_config();
    setup_test_parameters(1.0, 0.0, 0.43, 0.03, 0.5, 0.3);
    sage26rate_starburst_feedback_init();

    struct Halo halo;
    struct GalaxyData gal;
    setup_test_galaxy(&halo, &gal, 0, 100.0, 300.0, 10.0, 0.2, 5.0, 1.0, 50.0, 1.0);
    gal.MergerDiskDominated = rows[k].disk_dominated;
    struct ModuleContext ctx;
    setup_test_context(&ctx, &halo);
    struct ModuleEvent event = merger_event(rows[k].ratio, 0.1);
    ctx.active_event = &event;

    ROW_ASSERT(sage26rate_starburst_feedback_process(&ctx, &halo, 1) == 0, name,
               "The merger burst should succeed");
    const double locked = (1.0 - 0.43) * 0.56 * pow(rows[k].ratio, 0.7) * 10.0;
    const float credited = rows[k].merger_channel ? gal.MergerBulgeMass : gal.InstabilityBulgeMass;
    const float other = rows[k].merger_channel ? gal.InstabilityBulgeMass : gal.MergerBulgeMass;
    ROW_ASSERT(close_to(credited, locked), name, "The selected channel gets the locked stars");
    ROW_ASSERT(other == 0.0f, name, "The other channel gets nothing");
    ROW_ASSERT(close_to(gal.BulgeMass, 1.0 + locked), name, "BulgeMass gets the locked stars");
    sage26rate_starburst_feedback_cleanup();
  }
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test    test_merger_burst_yield_at_threshold
 * @brief   A merger burst whose ratio equals ThresholdMajorMerger keeps its yield share in the
 *          cold gas; a ratio one double above it sends the whole yield to the central
 *
 * SAGE26's yield test is ColdGas > 1e-8 && (mode == 1 || mass_ratio <= ThreshMajorMerger), the
 * complement of the major test mass_ratio > ThreshMajorMerger. The target holds ColdGas 10 with
 * metals 0.2 (Z 0.02), Mvir 100, HotGas 50 with metals 1; FeedbackReheatingEpsilon 1 at the
 * redshift where the FIRE scaling is 1, no ejection (efficiency 0), RecycleFraction 0.43, Yield
 * 0.03 and FracZleaveDisk 0.5, so stars = 0.56 * ratio^0.7 * 10, reheated = stars, no
 * renormalisation, and the cold metals lose Z * (0.57 + 1) * stars to the commits while the hot
 * metals gain Z * stars. The retained branch then adds 0.03 * (1 - f) * stars to the cold metals
 * and 0.03 * f * stars to the hot metals, f = 0.5 * exp(-100 / 30); the escaping branch adds 0.03 *
 * stars to the hot metals.
 */
int test_merger_burst_yield_at_threshold(void) {
  const double threshold = 0.3;
  const struct {
    const char *name;
    double ratio;
    int retained;
  } rows[] = {
      {"ratio equal to the threshold: minor, the yield share retained", threshold, 1},
      {"ratio one double above the threshold: major, the whole yield escapes",
       nextafter(threshold, 1.0), 0},
  };
  const double f = 0.5 * exp(-100.0 / 30.0);

  init_memory_system(0);
  for (size_t k = 0; k < sizeof(rows) / sizeof(rows[0]); k++) {
    const char *name = rows[k].name;
    reset_config();
    setup_test_parameters(1.0, 0.0, 0.43, 0.03, 0.5, threshold);
    ROW_ASSERT(sage26rate_starburst_feedback_init() == 0, name, "init succeeds");

    struct Halo halo;
    struct GalaxyData gal;
    setup_test_galaxy(&halo, &gal, 0, 100.0, 300.0, 10.0, 0.2, 5.0, 1.0, 50.0, 1.0);
    gal.MergerDiskDominated = 1;
    set_unit_fire_scaling(halo.Vvir);
    struct ModuleContext ctx;
    setup_test_context(&ctx, &halo);
    struct ModuleEvent event = merger_event(rows[k].ratio, 0.1);
    ctx.active_event = &event;
    ROW_ASSERT(sage26rate_starburst_feedback_process(&ctx, &halo, 1) == 0, name,
               "the burst succeeds");

    const double stars = 0.56 * pow(rows[k].ratio, 0.7) * 10.0;
    const double committed_cold_metals = 0.2 - 0.02 * (0.57 + 1.0) * stars;
    const double want_cold_metals =
        rows[k].retained ? committed_cold_metals + 0.03 * (1.0 - f) * stars : committed_cold_metals;
    const double want_hot_metals =
        1.0 + 0.02 * stars + (rows[k].retained ? 0.03 * f * stars : 0.03 * stars);
    ROW_ASSERT(close_to(gal.MetalsColdGas, want_cold_metals), name, "MetalsColdGas");
    ROW_ASSERT(close_to(gal.MetalsHotGas, want_hot_metals), name, "MetalsHotGas");
    sage26rate_starburst_feedback_cleanup();
  }
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test    test_burst_yield_carriers
 * @brief   New metals go only where there is metal-free gas to carry them
 *
 * A satellite with ColdGas 1 bursts beside a central of either Regime and of no mass, so that the
 * share leaving the disk is FracZleaveDisk itself. RecycleFraction, Yield and FracZleaveDisk are
 * 0.5 and nothing is reheated. Two bursts:
 *   instability, unstable fraction 0.5: stars 0.5, of which 0.25 are locked, so 0.75 of cold gas is
 *     left at its first metallicity; of the 0.25 of new metals half go to it and half to the
 *     central's selected gas
 *   merger, ratio 1 (major): stars 0.56, 0.28 of them locked, 0.72 of cold gas left; all of the
 *     0.28 of new metals go to the central's selected gas. In the case that ejects, an efficiency
 *     of 0.3 at Vvir 60 and redshift 0 ejects 0.3 * 0.56 * 251382.6 / 3600 = 11.7, more than the
 *     selected gas holds
 */
int test_burst_yield_carriers(void) {
  const struct {
    const char *name;
    int merger;
    double ejection;                                                              /* efficiency */
    double metals_cold, gas, metals, ejected, metals_ejected;                     /* before */
    double metals_cold_out, gas_out, metals_out, ejected_out, metals_ejected_out; /* expected */
    double made;
  } rows[] = {
      {"instability, room for all", 0, 0.0, 0.2, 2.0, 0.5, 1.0, 0.25, 0.275, 2.0, 0.625, 1.0, 0.25,
       0.25},
      {"instability, cold gas with room for part", 0, 0.0, 0.9, 2.0, 0.5, 1.0, 0.25, 0.75, 2.0,
       0.625, 1.0, 0.3, 0.25},
      {"instability, both with room for part", 0, 0.0, 0.9, 2.0, 1.9, 1.0, 0.25, 0.75, 2.0, 2.0,
       1.0, 0.325, 0.25},
      {"instability, no selected gas", 0, 0.0, 0.2, 0.0, 0.0, 1.0, 0.25, 0.275, 0.0, 0.0, 1.0,
       0.375, 0.25},
      {"instability, no carrier", 0, 0.0, 1.0, 2.0, 2.0, 0.0, 0.0, 0.75, 2.0, 2.0, 0.0, 0.0, 0.0},
      {"merger, room for all", 1, 0.0, 0.2, 2.0, 0.5, 1.0, 0.25, 0.144, 2.0, 0.78, 1.0, 0.25, 0.28},
      {"merger, selected gas with room for part", 1, 0.0, 0.2, 2.0, 1.9, 1.0, 0.25, 0.144, 2.0, 2.0,
       1.0, 0.43, 0.28},
      {"merger, ejected gas with room for part too", 1, 0.0, 0.2, 2.0, 1.9, 1.0, 0.95, 0.144, 2.0,
       2.0, 1.0, 1.0, 0.15},
      {"merger, selected gas emptied by the burst", 1, 0.3, 0.2, 2.0, 0.5, 1.0, 0.25, 0.144, 0.0,
       0.0, 3.0, 1.03, 0.28},
      {"merger, selected gas emptied by the burst, room for part", 1, 0.3, 0.2, 2.0, 1.9, 1.0, 0.95,
       0.144, 0.0, 0.0, 3.0, 3.0, 0.15},
      {"merger, no gas at the central", 1, 0.0, 0.2, 0.0, 0.0, 0.0, 0.0, 0.144, 0.0, 0.0, 0.0, 0.0,
       0.0},
      {"merger, the central's gas is all metals", 1, 0.0, 0.2, 2.0, 2.0, 1.0, 1.0, 0.144, 2.0, 2.0,
       1.0, 1.0, 0.0},
  };

  init_memory_system(0);
  for (size_t run = 0; run < 2 * sizeof(rows) / sizeof(rows[0]); run++) {
    const size_t k = run / 2;
    const int regime = (int)(run % 2);
    char name[112];
    snprintf(name, sizeof(name), "%s, central Regime %d", rows[k].name, regime);
    reset_config();
    setup_test_parameters(0.0, rows[k].ejection, 0.5, 0.5, 0.5, 0.3);
    ROW_ASSERT(sage26rate_starburst_feedback_init() == 0, name, "init succeeds");

    struct Halo halos[2];
    struct GalaxyData gal[2];
    setup_test_galaxy(&halos[0], &gal[0], 0, 0.0, 200.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0);
    setup_test_galaxy(&halos[1], &gal[1], 1, 10.0, 60.0, 1.0, rows[k].metals_cold, 0.0, 0.0, 0.0,
                      0.0);
    gal[0].Regime = regime;
    gal[1].Regime = 1 - regime;
    *(regime == 0 ? &gal[0].CGMgas : &gal[0].HotGas) = rows[k].gas;
    *(regime == 0 ? &gal[0].MetalsCGMgas : &gal[0].MetalsHotGas) = rows[k].metals;
    gal[0].EjectedGas = rows[k].ejected;
    gal[0].MetalsEjectedGas = rows[k].metals_ejected;
    struct ModuleContext ctx;
    setup_test_context(&ctx, &halos[0]);
    const struct ModuleEvent event = merger_event(1.0, 0.1);
    if (rows[k].merger) {
      ctx.active_event = &event;
    } else {
      gal[1].UnstableDiskGasFraction = 0.5;
    }
    const double baryons_before = group_baryons(halos, 2);
    const double metals_before = group_metals(halos, 2);

    ROW_ASSERT(sage26rate_starburst_feedback_process(&ctx, &halos[1], 1) == 0, name,
               "the burst succeeds");
    const double gas_out = regime == 0 ? gal[0].CGMgas : gal[0].HotGas;
    const double metals_out = regime == 0 ? gal[0].MetalsCGMgas : gal[0].MetalsHotGas;
    ROW_ASSERT(conserved(gal[1].StellarMass, rows[k].merger ? 0.28 : 0.25), name,
               "the stars locked");
    ROW_ASSERT(conserved(gal[1].MetalsColdGas, rows[k].metals_cold_out), name, "MetalsColdGas");
    ROW_ASSERT(gas_out == rows[k].gas_out && conserved(metals_out, rows[k].metals_out), name,
               "the central's selected gas and metals");
    ROW_ASSERT(gal[0].EjectedGas == rows[k].ejected_out &&
                   conserved(gal[0].MetalsEjectedGas, rows[k].metals_ejected_out),
               name, "the central's ejected gas and metals");
    ROW_ASSERT(conserved(group_baryons(halos, 2), baryons_before), name,
               "the baryons are conserved");
    /* To 1e-12 of the metals made, or to the rounding of the sums where none are */
    ROW_ASSERT(fabs(group_metals(halos, 2) - metals_before - rows[k].made) <=
                   fmax(1e-12 * rows[k].made, 1e-15 * metals_before),
               name, "the metals made are those that found a carrier");
    ROW_ASSERT(tracers_within_parents(&gal[0]) && tracers_within_parents(&gal[1]), name,
               "no tracer is above its parent");
    sage26rate_starburst_feedback_cleanup();
  }
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test    test_burst_empties_reservoirs
 * @brief   Gas that leaves entirely takes all of its metals, whichever step of the burst takes it
 *
 * The metals are chosen so that removing them at the gas's metallicity rounds above zero. The whole
 * disk bursts (an unstable fraction of 1) at Vvir 60 and redshift 0, with no yield:
 *   nothing recycled or reheated: the stars lock up all the cold gas, and an efficiency of 0.3
 *     ejects 0.3 * 2.7 * 251382.6 / 3600 = 57, more than the central's selected gas
 *   nothing recycled, a loading of 2.9: the stars and the reheating share the cold gas between
 *     them, so what the second leaves is at most a rounding of it
 */
int test_burst_empties_reservoirs(void) {
  TEST_ASSERT(residue_rounds_above_zero(), "the metals must be ones a plain removal leaves behind");
  init_memory_system(0);
  for (int run = 0; run < 4; run++) {
    const int reheats = run / 2, regime = run % 2;
    char name[96];
    snprintf(name, sizeof(name), "%s, central Regime %d", reheats ? "reheating" : "stars, ejection",
             regime);
    reset_config();
    setup_test_parameters(reheats ? 2.9 : 0.0, reheats ? 0.0 : 0.3, 0.0, 0.0, 0.0, 0.3);
    ROW_ASSERT(sage26rate_starburst_feedback_init() == 0, name, "init succeeds");
    struct Halo halos[2];
    struct GalaxyData gal[2];
    setup_test_galaxy(&halos[0], &gal[0], 0, 100.0, 200.0, 0.0, 0.0, 0.0, 0.0, RESIDUE_GAS,
                      RESIDUE_METALS);
    setup_test_galaxy(&halos[1], &gal[1], 1, 10.0, 60.0, RESIDUE_GAS, RESIDUE_METALS, 0.0, 0.0, 0.0,
                      0.0);
    gal[0].CGMgas = RESIDUE_GAS;
    gal[0].MetalsCGMgas = RESIDUE_METALS;
    gal[0].Regime = regime;
    gal[1].UnstableDiskGasFraction = 1.0;
    struct ModuleContext ctx;
    setup_test_context(&ctx, &halos[0]);
    const double baryons_before = group_baryons(halos, 2);
    const double metals_before = group_metals(halos, 2);

    ROW_ASSERT(sage26rate_starburst_feedback_process(&ctx, &halos[1], 1) == 0, name,
               "the burst succeeds");
    const double gas_out = regime == 0 ? gal[0].CGMgas : gal[0].HotGas;
    const double metals_out = regime == 0 ? gal[0].MetalsCGMgas : gal[0].MetalsHotGas;
    if (reheats) {
      ROW_ASSERT(gal[1].ColdGas <= 1e-15 && gal[1].MetalsColdGas <= gal[1].ColdGas, name,
                 "no metals stay beyond the cold gas left");
    } else {
      ROW_ASSERT(gal[1].ColdGas == 0.0 && gal[1].MetalsColdGas == 0.0, name,
                 "the emptied cold gas holds no metals");
      ROW_ASSERT(gas_out == 0.0 && metals_out == 0.0, name,
                 "the emptied selected gas holds no metals");
    }
    ROW_ASSERT(conserved(group_baryons(halos, 2), baryons_before), name, "no baryons are lost");
    ROW_ASSERT(conserved(group_metals(halos, 2), metals_before), name, "no metals are lost");
    ROW_ASSERT(tracers_within_parents(&gal[0]) && tracers_within_parents(&gal[1]), name,
               "no tracer is above its parent");
    sage26rate_starburst_feedback_cleanup();
  }
  check_memory_leaks();
  return TEST_PASS;
}

// ============================================================================
// THE POST-MINOR-MERGER RECHECK
// ============================================================================

/**
 * @test    test_per_event_recheck_black_hole_gating
 * @brief   The post-minor-merger disk-instability recheck grows the black hole only when the
 *          quasar event consumer is configured and the merger is minor (SAGE26's mass_ratio <=
 * ThreshMajorMerger, the complement of the major test: a ratio equal to the threshold is rechecked,
 * a major merger is not)
 *
 * The scenario is a minor-merger target of black hole 0.05 with sage26rate_disk_instability
 * configured; the merger burst forms stars in every row, grown black hole or not.
 */
int test_per_event_recheck_black_hole_gating(void) {
  const struct {
    const char *name;
    int quasar;
    double ratio;
    int grows;
  } rows[] = {
      {"no quasar event consumer", 0, 0.2, 0},
      {"quasar event consumer", 1, 0.2, 1},
      {"major merger runs no recheck", 1, 0.5, 0},
      {"ratio at the threshold is minor and rechecked", 1, 0.3, 1},
  };

  init_memory_system(0);
  for (size_t k = 0; k < sizeof(rows) / sizeof(rows[0]); k++) {
    const char *name = rows[k].name;
    struct MinorMerger cfg = MINOR_MERGER_DEFAULT;
    cfg.disk_instability = 1;
    cfg.quasar = rows[k].quasar;
    cfg.ratio = rows[k].ratio;
    struct GalaxyData target;
    ROW_ASSERT(run_minor_merger(&cfg, &target, NULL) == 0, name, "init and process succeed");
    ROW_ASSERT(target.StellarMass > MINOR_TARGET_STELLAR, name, "The merger burst forms stars");
    if (rows[k].grows) {
      ROW_ASSERT(target.BlackHoleMass > MINOR_TARGET_BLACK_HOLE, name,
                 "The recheck grows the black hole");
      ROW_ASSERT(target.QuasarModeBHaccretionMass > 0.0f, name, "The recheck records accretion");
    } else {
      ROW_ASSERT(fabs(target.BlackHoleMass - MINOR_TARGET_BLACK_HOLE) <= 1e-6, name,
                 "The black hole is unchanged");
      ROW_ASSERT(target.QuasarModeBHaccretionMass == 0.0f, name, "No accretion is recorded");
    }
  }
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test    test_recheck_quasar_burst_time
 * @brief   The post-minor-merger recheck's black-hole growth records the merger's event time
 *
 * SAGE26 passes the merger's event time on to check_disk_instability, whose gas branch hands it
 * to grow_black_hole. Here the context is Age[current] 13.8, substep 2 of 4, the merging
 * satellite's dT 0.29 (its substep dt 0.29 / 4 in the event) and the target's own dT 0.1; the
 * resolver's event time, written out in the test as fma(-2.5, 0.29 / 4, 13.8 + 0.29), is the
 * target's MergerEventTime. Only the recheck grows the black hole (the quasar module is configured
 * but its own merger consumer is not run), so a positive accretion and a TimeOfLastQuasarBurst
 * equal bit for bit to the float of that time show the recheck's chain. The floats of the time
 * with the target's dT and with the neighbouring substeps are asserted to differ, so a wrong dT or
 * substep would fail. Without the recheck's growth (no quasar module, or a major merger) the field
 * keeps its -1.
 */
int test_recheck_quasar_burst_time(void) {
  const double age_current = 13.8, satellite_dt = 0.29, target_dt = 0.1;
  const int step = 2, num_substeps = 4;
  const double event_time =
      fma(-((double)step + 0.5), satellite_dt / num_substeps, age_current + satellite_dt);
  const float want = (float)event_time;
  const float wrong[] = {
      (float)fma(-((double)step + 0.5), target_dt / num_substeps, age_current + target_dt),
      (float)fma(-((double)step - 0.5), satellite_dt / num_substeps, age_current + satellite_dt),
      (float)fma(-((double)step + 1.5), satellite_dt / num_substeps, age_current + satellite_dt)};
  for (size_t k = 0; k < sizeof(wrong) / sizeof(wrong[0]); k++) {
    TEST_ASSERT(wrong[k] != want, "a wrong dT or substep gives another float");
  }

  const struct {
    const char *name;
    int quasar;
    double ratio;
    int grows;
  } rows[] = {
      {"minor merger, quasar configured: the recheck grows at the event time", 1, 0.2, 1},
      {"no quasar module: no recheck growth, -1 kept", 0, 0.2, 0},
      {"major merger: no recheck, -1 kept", 1, 0.5, 0},
  };
  init_memory_system(0);
  for (size_t k = 0; k < sizeof(rows) / sizeof(rows[0]); k++) {
    const char *name = rows[k].name;
    struct MinorMerger cfg = MINOR_MERGER_DEFAULT;
    cfg.disk_instability = 1;
    cfg.quasar = rows[k].quasar;
    cfg.ratio = rows[k].ratio;
    cfg.num_substeps = num_substeps;
    cfg.substep_number = step;
    cfg.event_dt = satellite_dt / num_substeps;
    cfg.merger_event_time = event_time;
    /* MINOR_MERGER_DEFAULT's history bins: substep 2 of 4 falls in a valid bin */
    struct GalaxyData target;
    ROW_ASSERT(run_minor_merger(&cfg, &target, NULL) == 0, name, "init and process succeed");
    const float expected = rows[k].grows ? want : -1.0f;
    ROW_ASSERT((target.QuasarModeBHaccretionMass > 0.0f) == rows[k].grows, name,
               "only the recheck's growth accretes");
    ROW_ASSERT(memcmp(&target.TimeOfLastQuasarBurst, &expected, sizeof(float)) == 0, name,
               "TimeOfLastQuasarBurst is the float of the merger's event time, bit for bit");
  }
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test    test_per_event_zero_ratio_bursts
 * @brief   A zero mass ratio merger event still runs SAGE26's burst
 *
 * SAGE26 bursts on every merger, a ratio of 0 included: the burst forms no stars
 * (eburst = 0.56 * 0^0.7 = 0), but still samples the host's cold gas and metals into its bulge
 * history.
 *
 * Expected: success; StellarMass, BulgeMass and ColdGas unchanged; the substep's
 *           SfrBulgeColdGas and SfrBulgeColdGasMetals bins grow by ColdGas and MetalsColdGas
 * Validates: no zero-ratio early return in the process_per_event path
 */
int test_per_event_zero_ratio_bursts(void) {
  /* ===== SETUP ===== */
  init_memory_system(0);
  reset_config();

  setup_test_parameters(3.0, 0.5, 0.43, 0.03, 0.5, 0.3);
  sage26rate_starburst_feedback_init();

  struct Halo halo;
  struct GalaxyData gal;
  setup_test_galaxy(&halo, &gal, 0, 100.0, 300.0, 10.0, 0.2, 5.0, 1.0, 50.0, 1.0);

  struct ModuleContext ctx;
  setup_test_context(&ctx, &halo);

  struct ModuleEvent event = {.producer_module_id =
                                  MODULE_ID_SAGE26RATE_RESOLVE_MERGERS_AND_DISRUPTION,
                              .event_id = SAGE26RATE_RESOLVE_MERGERS_AND_DISRUPTION_EVENT_MERGER,
                              .source_index = 1,
                              .target_index = 0,
                              .value0 = 0.0, /* zero ratio: SAGE26 still bursts */
                              .value1 = 0.1};
  ctx.active_event = &event;

  const double initial_stellar = gal.StellarMass;
  const double initial_bulge = gal.BulgeMass;
  const double initial_cold = gal.ColdGas;
  const int bin = mimic_sage_sfr_step_bin(ctx.substep_number, ctx.num_substeps);
  TEST_ASSERT(bin >= 0, "the context's substep has a history bin");
  float *bulge_cold = mimic_sage_sfr_history(&gal, MIMIC_SFR_HISTORY_BULGE_COLD_GAS, bin);
  float *bulge_metals = mimic_sage_sfr_history(&gal, MIMIC_SFR_HISTORY_BULGE_COLD_GAS_METALS, bin);
  const float expected_bulge_cold = *bulge_cold + gal.ColdGas;
  const float expected_bulge_metals = *bulge_metals + gal.MetalsColdGas;

  /* ===== EXECUTE ===== */
  int result = sage26rate_starburst_feedback_process(&ctx, &halo, 1);

  /* ===== VALIDATE ===== */
  TEST_ASSERT(result == 0, "Zero mass ratio event should succeed");
  TEST_ASSERT_DOUBLE_EQUAL(gal.StellarMass, initial_stellar, 1e-12,
                           "A zero-ratio burst forms no stars");
  TEST_ASSERT_DOUBLE_EQUAL(gal.BulgeMass, initial_bulge, 1e-12,
                           "A zero-ratio burst adds nothing to the bulge");
  TEST_ASSERT_DOUBLE_EQUAL(gal.ColdGas, initial_cold, 1e-12,
                           "A zero-ratio burst consumes no cold gas");
  TEST_ASSERT(*bulge_cold == expected_bulge_cold,
              "A zero-ratio burst still samples ColdGas into SfrBulgeColdGas");
  TEST_ASSERT(*bulge_metals == expected_bulge_metals,
              "A zero-ratio burst still samples MetalsColdGas into SfrBulgeColdGasMetals");

  /* ===== CLEANUP ===== */
  sage26rate_starburst_feedback_cleanup();
  check_memory_leaks();

  return TEST_PASS;
}

// ============================================================================
// GUARDS ON BAD STATE
// ============================================================================

/**
 * @test    test_process_guards
 * @brief   process() on bad state returns the right status and writes nothing: an ngal other than 1
 *          (-1), a NULL FoF-central galaxy (-1: the core always supplies it), a NULL host galaxy
 *          (a silent 0), a merger event whose substep dt (value1) is not positive (-1) or whose
 *          target's MergerEventTime is negative or not finite (-1), a substep outside the history's
 *          bins (-1), an invalid non-boundary dT (-1) and the boundary sentinel dT (a 0 no-op)
 *
 * Every row runs a satellite host with ColdGas 10 and a trigger of 0.5 (or a merger event of ratio
 * 0.3) beside its central; each error row must log its own message, which tells the guards that
 * return the same status apart, and the galaxies it was handed must come back bit for bit
 * unchanged.
 */
int test_process_guards(void) {
  const struct {
    const char *name;
    int event;           /* process_per_event (a merger event is active), else process_by_galaxy */
    int ngal;            /* the ngal argument */
    int null_host;       /* the host has no galaxy */
    int null_central;    /* the FoF central has no galaxy */
    int snapnum;         /* the host's stored SnapNum */
    double dt;           /* the host's dT */
    double event_dt;     /* the event's substep dt (value1) */
    int substep_number;  /* the context's substep, of one */
    int expected;        /* process()'s status */
    const char *message; /* the error the guard logs, NULL for a silent return */
    double event_time;   /* the host's MergerEventTime; 0 keeps the fixture's */
  } rows[] = {
      {"by-galaxy: ngal 2", 0, 2, 0, 0, 63, 0.1, 0.0, 0, -1, "expects ngal=1", 0.0},
      {"by-galaxy: NULL host galaxy", 0, 1, 1, 0, 63, 0.1, 0.0, 0, 0, NULL, 0.0},
      {"by-galaxy: NULL central galaxy", 0, 1, 0, 1, 63, 0.1, 0.0, 0, -1,
       "No FoF central available", 0.0},
      {"by-galaxy: invalid non-boundary dT", 0, 1, 0, 0, 63, -1.0, 0.0, 0, -1,
       "Invalid disk-instability dt", 0.0},
      {"by-galaxy: boundary sentinel dT", 0, 1, 0, 0, -1, -1.0, 0.0, 0, 0, NULL, 0.0},
      {"by-galaxy: substep outside the history", 0, 1, 0, 0, 63, 0.1, 0.0, 1, -1,
       "Invalid disk-instability SFR history bin", 0.0},
      {"event: ngal 2", 1, 2, 0, 0, 63, 0.1, 0.1, 0, -1, "(process_per_event) expects ngal=1", 0.0},
      {"event: NULL host galaxy", 1, 1, 1, 0, 63, 0.1, 0.1, 0, 0, NULL, 0.0},
      {"event: NULL central galaxy", 1, 1, 0, 1, 63, 0.1, 0.1, 0, -1, "No FoF central available",
       0.0},
      {"event: zero substep dt", 1, 1, 0, 0, 63, 0.1, 0.0, 0, -1, "missing valid source dt", 0.0},
      {"event: negative substep dt", 1, 1, 0, 0, 63, 0.1, -0.1, 0, -1, "missing valid source dt",
       0.0},
      {"event: substep outside the history", 1, 1, 0, 0, 63, 0.1, 0.1, 1, -1,
       "Invalid merger SFR history bin", 0.0},
      {"event: target MergerEventTime -1", 1, 1, 0, 0, 63, 0.1, 0.1, 0, -1,
       "MergerEventTime=-1.000000e+00, source=2, target=1", -1.0},
      {"event: target MergerEventTime NaN", 1, 1, 0, 0, 63, 0.1, 0.1, 0, -1,
       "without a valid MergerEventTime", NAN},
      {"event: target MergerEventTime +inf", 1, 1, 0, 0, 63, 0.1, 0.1, 0, -1,
       "without a valid MergerEventTime", INFINITY},
  };

  init_memory_system(0);
  for (size_t k = 0; k < sizeof(rows) / sizeof(rows[0]); k++) {
    const char *name = rows[k].name;
    reset_config();
    setup_test_parameters(3.0, 0.5, 0.43, 0.03, 0.5, 0.3);
    sage26rate_starburst_feedback_init();

    struct Halo central, halos[2];
    struct GalaxyData central_gal, gals[2];
    setup_test_galaxy(&central, &central_gal, 0, 120.0, 260.0, 4.0, 0.08, 6.0, 1.5, 40.0, 0.8);
    setup_test_galaxy(&halos[0], &gals[0], 1, 50.0, 200.0, 10.0, 0.2, 2.0, 0.5, 10.0, 0.2);
    setup_test_galaxy(&halos[1], &gals[1], 1, 50.0, 200.0, 5.0, 0.1, 2.0, 0.5, 10.0, 0.2);
    halos[0].SnapNum = rows[k].snapnum;
    halos[0].dT = rows[k].dt;
    gals[0].UnstableDiskGasFraction = 0.5;
    if (rows[k].event_time != 0.0) {
      gals[0].MergerEventTime = rows[k].event_time;
    }
    if (rows[k].null_host) {
      halos[0].galaxy = NULL;
    }
    if (rows[k].null_central) {
      central.galaxy = NULL;
    }
    const struct GalaxyData host_before = gals[0], second_before = gals[1],
                            central_before = central_gal;

    struct ModuleContext ctx;
    setup_test_context(&ctx, &central);
    ctx.substep_number = rows[k].substep_number;
    struct ModuleEvent event = merger_event(0.3, rows[k].event_dt);
    if (rows[k].event) {
      ctx.active_event = &event;
    }

    FILE *capture = tmpfile();
    FILE *old_out = capture != NULL ? set_log_output(capture) : NULL;
    const int result = sage26rate_starburst_feedback_process(&ctx, halos, rows[k].ngal);
    const char *log = "";
    if (capture != NULL) {
      set_log_output(old_out);
      log = read_captured_log(capture);
    }
    ROW_ASSERT(result == rows[k].expected, name, "process() returns the guard's status");
    ROW_ASSERT(rows[k].message == NULL || strstr(log, rows[k].message) != NULL, name,
               "The error names its own guard");
    ROW_ASSERT(memcmp(&host_before, &gals[0], sizeof(host_before)) == 0 &&
                   memcmp(&second_before, &gals[1], sizeof(second_before)) == 0 &&
                   memcmp(&central_before, &central_gal, sizeof(central_before)) == 0,
               name, "The guard writes nothing");
    if (capture != NULL) {
      fclose(capture);
    }
    sage26rate_starburst_feedback_cleanup();
  }
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test    test_no_burst_leaves_state
 * @brief   A galaxy with no trigger, and one with a trigger but no cold gas, come out of
 *          process() bit for bit unchanged (no star formation, no feedback, no yield, no bulge
 *          history sample), with finite metals
 *
 * The zero-cold-gas galaxy still passes the burst's early guards, so every assignment of the
 * burst runs on zero masses: the metals of a galaxy with no cold gas must stay 0, not become
 * 0 / 0.
 */
int test_no_burst_leaves_state(void) {
  const struct {
    const char *name;
    double cold_gas;
    double metals_cold;
    double trigger;
  } rows[] = {
      {"no trigger", 10.0, 0.2, 0.0},
      {"a trigger with no cold gas", 0.0, 0.0, 0.5},
  };

  init_memory_system(0);
  for (size_t k = 0; k < sizeof(rows) / sizeof(rows[0]); k++) {
    const char *name = rows[k].name;
    reset_config();
    setup_test_parameters(3.0, 0.5, 0.43, 0.03, 0.5, 0.3);
    sage26rate_starburst_feedback_init();

    struct Halo halo;
    struct GalaxyData gal;
    setup_test_galaxy(&halo, &gal, 0, 100.0, 300.0, rows[k].cold_gas, rows[k].metals_cold, 5.0, 1.0,
                      50.0, 1.0);
    gal.UnstableDiskGasFraction = rows[k].trigger;
    struct ModuleContext ctx;
    setup_test_context(&ctx, &halo);
    const struct GalaxyData before = gal;

    ROW_ASSERT(sage26rate_starburst_feedback_process(&ctx, &halo, 1) == 0, name,
               "Process function should succeed");
    ROW_ASSERT(memcmp(&before, &gal, sizeof(before)) == 0, name, "The galaxy is unchanged");
    ROW_ASSERT(bulge_history_zero_outside(&gal, -1), name, "No bulge history bin is sampled");
    ROW_ASSERT(isfinite(gal.MetalsStellarMass) && isfinite(gal.MetalsBulgeMass) &&
                   isfinite(gal.MetalsHotGas) && isfinite(gal.MetalsEjectedGas),
               name, "The metals stay finite");

    sage26rate_starburst_feedback_cleanup();
  }
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test    test_zero_vvir
 * @brief   A zero Vvir gives no ejection while the burst still forms stars
 *
 * Expected: EjectedGas unchanged and StellarMass up. A module that divided by or scaled with the
 * zero Vvir would eject gas or write a non-finite value; one that skipped the burst for it would
 * form no stars.
 */
int test_zero_vvir(void) {
  /* ===== SETUP ===== */
  init_memory_system(0);
  reset_config();

  setup_test_parameters(3.0, 0.5, 0.43, 0.03, 0.5, 0.3);
  sage26rate_starburst_feedback_init();

  struct Halo halo;
  struct GalaxyData gal;
  setup_test_galaxy(&halo, &gal, 0, 100.0, 0.0, 10.0, 0.2, 5.0, 1.0, 50.0, 1.0);
  gal.UnstableDiskGasFraction = 0.5;

  struct ModuleContext ctx;
  setup_test_context(&ctx, &halo);

  const double initial_stellar = gal.StellarMass;
  const double initial_ejected = gal.EjectedGas;

  /* ===== EXECUTE ===== */
  sage26rate_starburst_feedback_process(&ctx, &halo, 1);

  /* ===== VALIDATE ===== */
  /* Stars should still form */
  TEST_ASSERT(gal.StellarMass > initial_stellar, "Stars should form even with Vvir = 0");

  /* No ejection when Vvir = 0 */
  TEST_ASSERT_DOUBLE_EQUAL(gal.EjectedGas, initial_ejected, 1e-10, "No ejection when Vvir = 0");

  /* ===== CLEANUP ===== */
  sage26rate_starburst_feedback_cleanup();
  check_memory_leaks();

  return TEST_PASS;
}

// ============================================================================
// MODULE INFRASTRUCTURE TESTS
// ============================================================================

/**
 * @test    test_module_initialization
 * @brief   module_system_init accepts the module in the by-galaxy galaxy_physics phase with the
 *          parameters the run files give it, and cleanup leaks nothing
 *
 * Expected: module_system_init returns 0. A module that required a parameter the run files do not
 * give, or refused its placement, would fail it.
 */
int test_module_initialization(void) {
  /* ===== SETUP ===== */
  reset_config();
  init_memory_system(0);
  ensure_modules_registered();

  MimicConfig.Omega = 0.25;
  MimicConfig.OmegaLambda = 0.75;
  MimicConfig.Hubble_h = 0.73;

  test_phase_add("galaxy_physics", "sage26rate_starburst_feedback", PROCESSING_MODE_BY_GALAXY);
  MimicConfig.SubSteps = 1;

  /* Set required parameters */
  int idx = 0;
  snprintf(MimicConfig.ModelParams[idx].param_name, MAX_STRING_LEN, "EnergySN");
  snprintf(MimicConfig.ModelParams[idx++].value, MAX_STRING_LEN, "1.0e51");
  snprintf(MimicConfig.ModelParams[idx].param_name, MAX_STRING_LEN, "EtaSN");
  snprintf(MimicConfig.ModelParams[idx++].value, MAX_STRING_LEN, "5.0e-3");
  snprintf(MimicConfig.ModelParams[idx].param_name, MAX_STRING_LEN, "FeedbackReheatingEpsilon");
  snprintf(MimicConfig.ModelParams[idx++].value, MAX_STRING_LEN, "3.0");
  snprintf(MimicConfig.ModelParams[idx].param_name, MAX_STRING_LEN, "FeedbackEjectionEfficiency");
  snprintf(MimicConfig.ModelParams[idx++].value, MAX_STRING_LEN, "0.5");
  snprintf(MimicConfig.ModelParams[idx].param_name, MAX_STRING_LEN, "RecycleFraction");
  snprintf(MimicConfig.ModelParams[idx++].value, MAX_STRING_LEN, "0.43");
  snprintf(MimicConfig.ModelParams[idx].param_name, MAX_STRING_LEN, "Yield");
  snprintf(MimicConfig.ModelParams[idx++].value, MAX_STRING_LEN, "0.03");
  snprintf(MimicConfig.ModelParams[idx].param_name, MAX_STRING_LEN, "FracZleaveDisk");
  snprintf(MimicConfig.ModelParams[idx++].value, MAX_STRING_LEN, "0.5");
  snprintf(MimicConfig.ModelParams[idx].param_name, MAX_STRING_LEN, "ThresholdMajorMerger");
  snprintf(MimicConfig.ModelParams[idx++].value, MAX_STRING_LEN, "0.3");
  MimicConfig.NumModelParams = idx;

  /* ===== EXECUTE ===== */
  int result = module_system_init();

  /* ===== VALIDATE ===== */
  TEST_ASSERT(result == 0, "Module system initialization should succeed");

  /* ===== CLEANUP ===== */
  module_system_cleanup();
  check_memory_leaks();

  return TEST_PASS;
}

// ============================================================================
// BULGE STAR-FORMATION HISTORY SAMPLING
// ============================================================================

/**
 * @test    test_instability_burst_samples_bulge_history
 * @brief   SfrBulge[bin] += stars / dt, SfrBulgeColdGas[bin] += ColdGas,
 *          SfrBulgeColdGasMetals[bin] += MetalsColdGas
 *
 * With 13 substeps, substep 5 maps to bin 3 ((5 * 10) / 13). The disk-instability
 * burst's dt is the galaxy's substep interval, dT / 13 (SAGE26's starformation_and_feedback dt
 * handed to collisional_starburst_recipe). The burst mass is formed here with the kernel's
 * own expressions (mode 1: eburst = the unstable fraction; the feedback
 * renormalisation) at Vvir 60 and redshift 0, where the FIRE scaling is exactly 1, and the sample
 * is taken before the burst consumes the cold gas. A second burst in the same bin adds its own rate
 * and its own (smaller) cold gas.
 */
int test_instability_burst_samples_bulge_history(void) {
  init_memory_system(0);
  reset_config();
  setup_test_parameters(3.0, 0.5, 0.43, 0.03, 0.5, 0.3);
  TEST_ASSERT(sage26rate_starburst_feedback_init() == 0, "Module init should succeed");

  struct Halo halo;
  struct GalaxyData gal;
  setup_test_galaxy(&halo, &gal, 0, 100.0, 60.0, 10.0, 0.2, 5.0, 1.0, 50.0, 1.0);
  halo.dT = 0.13;
  gal.UnstableDiskGasFraction = 0.5;
  struct ModuleContext ctx;
  setup_test_context(&ctx, &halo);
  ctx.num_substeps = 13;
  ctx.substep_number = 5;
  const int bin = 3;
  const double dt = halo.dT / 13.0;

  /* The kernel's burst mass (mode 1) and its feedback renormalisation */
  const double cold_before = gal.ColdGas;
  const double metals_before = gal.MetalsColdGas;
  double stars = 0.5 * gal.ColdGas;
  const double reheated = 3.0 * stars;
  if ((stars + reheated) > gal.ColdGas && (stars + reheated) > 0.0) {
    stars *= gal.ColdGas / (stars + reheated);
  }
  float rate = 0.0f;
  rate += stars / dt;

  TEST_ASSERT(sage26rate_starburst_feedback_process(&ctx, &halo, 1) == 0, "Process should succeed");
  TEST_ASSERT(bulge_history(&gal, MIMIC_SFR_HISTORY_BULGE, bin) == rate,
              "SfrBulge[bin] is stars / dt with the galaxy's substep dt");
  TEST_ASSERT(bulge_history(&gal, MIMIC_SFR_HISTORY_BULGE_COLD_GAS, bin) == (float)cold_before,
              "SfrBulgeColdGas[bin] adds the cold gas before the burst");
  TEST_ASSERT(bulge_history(&gal, MIMIC_SFR_HISTORY_BULGE_COLD_GAS_METALS, bin) ==
                  (float)metals_before,
              "SfrBulgeColdGasMetals[bin] adds the cold metals before the burst");
  TEST_ASSERT(bulge_history_zero_outside(&gal, bin), "only the substep's bin is sampled");
  for (int k = 0; k < MIMIC_SAGE_SFR_STEPS; k++) {
    TEST_ASSERT(bulge_history(&gal, MIMIC_SFR_HISTORY_DISK, k) == 0.0f &&
                    bulge_history(&gal, MIMIC_SFR_HISTORY_DISK_COLD_GAS, k) == 0.0f,
                "a burst does not touch the disk history");
  }

  /* A second burst in the same bin accumulates the gas (+=), not assigns it */
  const double cold_second = gal.ColdGas;
  float gas_sum = (float)cold_before; /* the history bins are float */
  gas_sum += cold_second;
  TEST_ASSERT(sage26rate_starburst_feedback_process(&ctx, &halo, 1) == 0, "Process should succeed");
  TEST_ASSERT(bulge_history(&gal, MIMIC_SFR_HISTORY_BULGE_COLD_GAS, bin) == gas_sum,
              "a second burst in the bin adds its cold gas to the first's");
  TEST_ASSERT(bulge_history(&gal, MIMIC_SFR_HISTORY_BULGE, bin) > rate,
              "a second burst in the bin adds its rate");

  sage26rate_starburst_feedback_cleanup();
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @brief Run one merger-event burst on a fresh central with the given event dt (value1)
 *
 * Substep 9 of 10 (bin 9); the target's own dT / num_substeps is 0.01, which the
 * event's satellite dt must override. Vvir 60 and redshift 0 make the FIRE scaling exactly 1.
 */
static int run_merger_burst(const double event_dt, struct GalaxyData *gal_out) {
  reset_config();
  setup_test_parameters(3.0, 0.5, 0.43, 0.03, 0.5, 0.3);
  if (sage26rate_starburst_feedback_init() != 0) {
    return -1;
  }
  static struct Halo halo;
  setup_test_galaxy(&halo, gal_out, 0, 100.0, 60.0, 10.0, 0.2, 5.0, 1.0, 50.0, 1.0);
  struct ModuleContext ctx;
  setup_test_context(&ctx, &halo);
  ctx.num_substeps = 10;
  ctx.substep_number = 9;
  struct ModuleEvent event = {.producer_module_id =
                                  MODULE_ID_SAGE26RATE_RESOLVE_MERGERS_AND_DISRUPTION,
                              .event_id = SAGE26RATE_RESOLVE_MERGERS_AND_DISRUPTION_EVENT_MERGER,
                              .source_index = 1,
                              .target_index = 0,
                              .value0 = 0.3,
                              .value1 = event_dt};
  ctx.active_event = &event;
  const int result = sage26rate_starburst_feedback_process(&ctx, &halo, 1);
  sage26rate_starburst_feedback_cleanup();
  return result;
}

/**
 * @test    test_merger_burst_samples_with_event_dt
 * @brief   The merger burst samples bin (step * 10) / N with SAGE26's merger dt, the
 *          satellite's substep interval, which the
 *          merger event carries in value1
 *
 * The burst mass is formed with the kernel's mode-0 expressions; the rate is stars /
 * value1. Halving value1 must double the rate exactly (the burst masses do not depend
 * on it), which the target's own substep interval could not do.
 */
int test_merger_burst_samples_with_event_dt(void) {
  init_memory_system(0);
  struct GalaxyData gal;
  TEST_ASSERT(run_merger_burst(0.07, &gal) == 0, "Per-event merger processing should succeed");

  double stars = 0.56 * pow(0.3, 0.7) * 10.0;
  const double reheated = 3.0 * stars;
  if ((stars + reheated) > 10.0 && (stars + reheated) > 0.0) {
    stars *= 10.0 / (stars + reheated);
  }
  float rate = 0.0f;
  rate += stars / 0.07;
  TEST_ASSERT(bulge_history(&gal, MIMIC_SFR_HISTORY_BULGE, 9) == rate,
              "SfrBulge[9] is stars / value1");
  TEST_ASSERT(bulge_history(&gal, MIMIC_SFR_HISTORY_BULGE_COLD_GAS, 9) == 10.0f,
              "SfrBulgeColdGas[9] adds the merger central's cold gas before the burst");
  TEST_ASSERT(bulge_history(&gal, MIMIC_SFR_HISTORY_BULGE_COLD_GAS_METALS, 9) == 0.2f,
              "SfrBulgeColdGasMetals[9] adds its cold metals before the burst");
  TEST_ASSERT(bulge_history_zero_outside(&gal, 9), "only the substep's bin is sampled");

  struct GalaxyData half;
  TEST_ASSERT(run_merger_burst(0.035, &half) == 0, "Per-event merger processing should succeed");
  TEST_ASSERT(bulge_history(&half, MIMIC_SFR_HISTORY_BULGE, 9) ==
                  2.0f * bulge_history(&gal, MIMIC_SFR_HISTORY_BULGE, 9),
              "halving the event dt doubles the sampled rate exactly");
  TEST_ASSERT(half.StellarMass == gal.StellarMass && half.ColdGas == gal.ColdGas,
              "the event dt does not change the burst masses");

  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test    test_post_merger_recheck_samples_with_event_dt
 * @brief   The post-merger instability burst samples the merger's bin with the merger's
 *          dt, as SAGE26's deal_with_galaxy_merger passes its dt and step to
 *          check_disk_instability and on to the burst
 *
 * A minor merger (the scenario of run_minor_merger, substep 4 of 10) with the recheck bursts
 * twice: the bin holds more rate and more sampled gas than the merger burst alone. Halving the
 * event dt doubles the bin's rate exactly, so both bursts divide by it.
 */
int test_post_merger_recheck_samples_with_event_dt(void) {
  init_memory_system(0);
  struct MinorMerger cfg = MINOR_MERGER_DEFAULT;
  cfg.num_substeps = 10;
  cfg.substep_number = 4;
  struct GalaxyData merger_only, recheck, recheck_half;
  TEST_ASSERT(run_minor_merger(&cfg, &merger_only, NULL) == 0, "merger-only run should succeed");
  cfg.disk_instability = 1;
  TEST_ASSERT(run_minor_merger(&cfg, &recheck, NULL) == 0, "recheck run should succeed");
  cfg.event_dt = 0.05;
  TEST_ASSERT(run_minor_merger(&cfg, &recheck_half, NULL) == 0, "recheck run should succeed");

  TEST_ASSERT(bulge_history(&recheck, MIMIC_SFR_HISTORY_BULGE, 4) >
                  bulge_history(&merger_only, MIMIC_SFR_HISTORY_BULGE, 4),
              "the recheck burst adds its rate to the merger's bin");
  TEST_ASSERT(bulge_history(&recheck, MIMIC_SFR_HISTORY_BULGE_COLD_GAS, 4) >
                  bulge_history(&merger_only, MIMIC_SFR_HISTORY_BULGE_COLD_GAS, 4),
              "the recheck burst adds its cold gas to the merger's bin");
  TEST_ASSERT(bulge_history_zero_outside(&recheck, 4), "only the merger's bin is sampled");
  TEST_ASSERT(bulge_history(&recheck_half, MIMIC_SFR_HISTORY_BULGE, 4) ==
                  2.0f * bulge_history(&recheck, MIMIC_SFR_HISTORY_BULGE, 4),
              "both bursts divide by the event dt");

  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test    test_burst_clamps_bulge_to_stellar
 * @brief   A burst that leaves BulgeMass above StellarMass by rounding clamps it to StellarMass
 *
 * BulgeMass adds the rounded double recycled_stars = (1 - RecycleFraction) * stars and is then
 * clamped to StellarMass, which takes the same product through a fused multiply-add, so the two
 * can round differently. With the default parameters, Vvir 60 and redshift 0 (a FIRE scaling
 * of exactly 1), ColdGas 1, StellarMass = BulgeMass one
 * double above 1 and three mode-1 bursts of the ratios below, each fed the previous output
 * (stars = ratio * ColdGas, no renormalisation, ColdGas then losing the locked stars by a fused
 * multiply-add and the reheated 2.9 * stars), the values worked from those expressions in exact
 * rational arithmetic, outside the module, are (in doubles above 1):
 *   - StellarMass 3, 4, 4;
 *   - the unclamped sum 4, 4, 4, so the first burst's sum lies one above StellarMass and is
 *     clamped (flags 1, 0, 0);
 *   - BulgeMass 3, 4, 4.
 * StellarMass and BulgeMass are compared exactly, and BulgeMass never ends above StellarMass.
 */
int test_burst_clamps_bulge_to_stellar(void) {
  reset_config();
  struct GalaxyData gal;
  struct Halo halo;
  memset(&gal, 0, sizeof(gal));
  memset(&halo, 0, sizeof(halo));
  halo.galaxy = &gal;
  halo.Type = 0;
  halo.Mvir = 100.0;
  halo.Vvir = 60.0;
  halo.Vmax = 200.0;

  gal.StellarMass = 0x1.0000000000001p+0;
  gal.BulgeMass = 0x1.0000000000001p+0;
  gal.ColdGas = 1.0f;
  gal.HotGas = 10.0f;
  gal.Regime = 1;

  struct ModuleContext ctx;
  memset(&ctx, 0, sizeof(ctx));
  ctx.params = &MimicConfig;
  MimicConfig.G = 43.00707785642063;
  MimicConfig.UnitVelocity_in_cm_per_s = 1.0e5;

  // The default parameters, as exact values
  const struct MimicStarburstParams params = {
      .feedback_reheating_epsilon = 0x1.7333333333333p+1,   /* 2.9 */
      .feedback_ejection_efficiency = 0x1.3333333333333p-2, /* 0.3 */
      .recycle_fraction = 0x1.b851eb851eb85p-2,             /* 0.43 */
      .yield = 0x1.999999999999ap-6,                        /* 0.025 */
      .frac_z_leave_disk = 0.0,
      .threshold_major_merger = 0x1.3333333333333p-2, /* 0.3 */
      .energy_sn_code = 0x1.e10f01e10f01dp-9,
      .eta_sn_code = 0x1.0547d7abd5eafp+26,
      .instability_recheck = 1,
      .star_forming_disk_factor = 3.0,
      .recheck_grows_black_hole = 1,
      .black_hole_growth_rate = 0x1.eb851eb851eb8p-7, /* 0.015 */
      .quasar_mode_efficiency = 0x1.47ae147ae147bp-8, /* 0.005 */
  };

  const double ratios[3] = {0x1.18b3a62ce98b3p-50, 0x1.c11f7047dbfa9p-52, 0x1.674c59d3165d9p-54};
  const double expected_stellar[3] = {0x1.0000000000003p+0, 0x1.0000000000004p+0,
                                      0x1.0000000000004p+0};
  const double expected_bulge[3] = {0x1.0000000000003p+0, 0x1.0000000000004p+0,
                                    0x1.0000000000004p+0};
  const int expected_clamp[3] = {1, 0, 0};

  for (int k = 0; k < 3; k++) {
    struct MimicSageStarburstLocals b;
    mimic_apply_collisional_starburst(ratios[k], &halo, &halo, 1, 0, (double)gal.DiskScaleRadius,
                                      0.0, 0, 0.01, NAN, &ctx, &params, &b);
    TEST_ASSERT(gal.StellarMass == expected_stellar[k],
                "StellarMass must match the derived value exactly");
    TEST_ASSERT(gal.BulgeMass == expected_bulge[k], "BulgeMass must be the clamped sum, exactly");
    TEST_ASSERT(b.bulge_clamp_binds == expected_clamp[k],
                "the clamp must bind exactly where the sum exceeds StellarMass");
    TEST_ASSERT(gal.BulgeMass <= gal.StellarMass, "BulgeMass never ends above StellarMass");
  }
  return TEST_PASS;
}

/**
 * @brief SAGE26's ionized_gas_fraction of a galaxy's cold disk, written in the test
 *
 * Sigma0 = ColdGas 1e10 / h / (2 pi (r_s 1e6 / h)^2) in Msun/pc^2 with r_s = 1.0 * DiskScaleRadius;
 * 1 at or below the cut 0.5, else (1 + ln(Sigma0 / 0.5)) * 0.5 / Sigma0 clamped to [0, 1]; 0 for a
 * non-positive gas mass, radius or h.
 */
static double expected_ionised_fraction(const struct GalaxyData *gal, const double h) {
  const double cold = gal->ColdGas;
  const double rs = 1.0 * gal->DiskScaleRadius;
  if (cold <= 0.0 || rs <= 0.0 || h <= 0.0) {
    return 0.0;
  }
  const double rs_pc = rs * 1.0e6 / h;
  const double sigma0 = cold * 1.0e10 / h / (2.0 * M_PI * rs_pc * rs_pc);
  if (sigma0 <= 0.5) {
    return 1.0;
  }
  const double f_ion = (1.0 + log(sigma0 / 0.5)) * 0.5 / sigma0;
  return f_ion < 0.0 ? 0.0 : (f_ion > 1.0 ? 1.0 : f_ion);
}

/**
 * @brief The refresh's expected H1gas for a galaxy's final ColdGas, H2gas and DiskScaleRadius
 *
 * SAGE26's neutral_atomic_hydrogen: the remainder ColdGas * 0.74 - H2gas (one fma), floored at 0,
 * times 1 - ionized_gas_fraction, stored as a float.
 */
static float expected_refreshed_h1(const struct GalaxyData *gal, const double h) {
  double atomic = fma((double)gal->ColdGas, 0.74, -(double)gal->H2gas);
  if (atomic < 0.0) {
    atomic = 0.0;
  }
  return (float)(atomic * (1.0 - expected_ionised_fraction(gal, h)));
}

/**
 * @test    test_hydrogen_refresh_module_wiring
 * @brief   The module's burst caps H2gas and refreshes H1gas
 *
 * One instability burst through process() on a galaxy whose stale H2gas is far above the
 * hydrogen of the cold gas the burst leaves. The commits cap H2gas at 0.74 of the remaining cold
 * gas. The refresh then overwrites the stale H1gas of 0 with neutral_atomic_hydrogen, which with
 * the disk radius 0.01 and the context's Hubble_h 0.73 removes an ionised fraction.
 */
int test_hydrogen_refresh_module_wiring(void) {
  init_memory_system(0);
  reset_config();
  setup_test_parameters(3.0, 0.5, 0.43, 0.03, 0.5, 0.3);
  TEST_ASSERT(sage26rate_starburst_feedback_init() == 0, "init succeeds");

  struct Halo halo;
  struct GalaxyData gal;
  setup_test_galaxy(&halo, &gal, 0, 100.0, 300.0, 10.0, 0.2, 5.0, 1.0, 50.0, 1.0);
  gal.H2gas = 9.0f;
  gal.H1gas = 0.0f;
  gal.DiskScaleRadius = 0.01f;
  gal.UnstableDiskGasFraction = 0.5;
  struct ModuleContext ctx;
  setup_test_context(&ctx, &halo);
  TEST_ASSERT(sage26rate_starburst_feedback_process(&ctx, &halo, 1) == 0, "process succeeds");
  TEST_ASSERT(gal.ColdGas < 10.0f && gal.ColdGas > 0.0f, "the burst consumes some cold gas");

  const double bound = gal.ColdGas * 0.74;
  TEST_ASSERT(gal.H2gas == (float)bound, "the commits cap H2gas at the bound, stored as float");
  TEST_ASSERT(gal.H1gas == expected_refreshed_h1(&gal, 0.73),
              "H1gas is the refreshed, ionisation-corrected remainder");
  sage26rate_starburst_feedback_cleanup();
  check_memory_leaks();
  return TEST_PASS;
}

/** @brief One zero-star instability burst (mode 1, trigger 0) with Hubble_h 0.73 and the given disk
 *         radius */
static void zero_star_burst(struct GalaxyData *gal, const double cold_gas, const float h2,
                            const float h1, const float disk_radius,
                            struct MimicSageStarburstLocals *locals) {
  reset_config();
  struct Halo halo;
  setup_test_galaxy(&halo, gal, 0, 100.0, 300.0, 1.0, 0.02, 5.0, 1.0, 50.0, 1.0);
  gal->ColdGas = cold_gas;
  gal->MetalsColdGas = 0.0f;
  gal->H2gas = h2;
  gal->H1gas = h1;
  gal->DiskScaleRadius = disk_radius;
  struct ModuleContext ctx;
  memset(&ctx, 0, sizeof(ctx));
  ctx.params = &MimicConfig;
  MimicConfig.G = 43.00707785642063;
  MimicConfig.UnitVelocity_in_cm_per_s = 1.0e5;
  MimicConfig.Hubble_h = 0.73;
  const struct MimicStarburstParams params = {
      .feedback_reheating_epsilon = 2.9,
      .feedback_ejection_efficiency = 0.3,
      .recycle_fraction = 0.43,
      .yield = 0.025,
      .threshold_major_merger = 0.3,
      .energy_sn_code = 0.0036701860231271991,
      .eta_sn_code = 68493150.684931502,
      .star_forming_disk_factor = 3.0,
  };
  mimic_apply_collisional_starburst(0.0, &halo, &halo, 1, 0, 0.0, 0.0, 0, 0.01, NAN, &ctx, &params,
                                    locals);
}

/**
 * @test    test_hydrogen_refresh_invariants
 * @brief   The burst's hydrogen refresh is not a pair of caps
 *
 * Without a disk radius the ionised fraction is 0 and H1gas is the whole floored remainder; with
 * one it is that remainder less the ionised fraction (expected_refreshed_h1).
 */
int test_hydrogen_refresh_invariants(void) {
  struct GalaxyData gal;
  struct MimicSageStarburstLocals b;

  /* A zero-star burst moves no gas, and still refreshes: a stale H1gas of 0 is replaced */
  zero_star_burst(&gal, 2.0f, 0.5f, 0.0f, 0.0f, &b);
  TEST_ASSERT(b.stars == 0.0, "a zero trigger forms no stars");
  TEST_ASSERT(gal.ColdGas == 2.0f, "a zero-star burst leaves the cold gas");
  TEST_ASSERT(gal.H2gas == 0.5f && b.hydrogen_refresh.h2_cap_binds == 0, "H2gas below is kept");
  TEST_ASSERT(b.hydrogen_refresh.f_ion == 0.0, "no disk radius: nothing is ionised");
  TEST_ASSERT(gal.H1gas == expected_refreshed_h1(&gal, 0.73) && gal.H1gas > 0.0f,
              "the stale H1gas is overwritten with the atomic remainder");

  /* With a disk radius the refresh applies the ionisation cut to a stale H1gas of the whole
   * remainder */
  const float remainder = (float)fma(2.0, 0.74, -0.5);
  zero_star_burst(&gal, 2.0f, 0.5f, remainder, 0.01f, &b);
  const double f_ion = expected_ionised_fraction(&gal, 0.73);
  TEST_ASSERT(f_ion > 0.0 && f_ion < 1.0, "the disk is partly ionised");
  TEST_ASSERT(b.hydrogen_refresh.f_ion == f_ion, "the refresh's ionised fraction");
  TEST_ASSERT(gal.H1gas == expected_refreshed_h1(&gal, 0.73) && gal.H1gas < remainder,
              "H1gas is the remainder less its ionised fraction");

  /* ColdGas 1.0: the float bound 0.74f lies above the double budget 1.0 * 0.74, so an H2gas at
   * the float bound binds the refresh's cap (storing the same float), and the remainder
   * is negative and floored to 0 */
  zero_star_burst(&gal, 1.0f, 0.74f, 0.25f, 0.0f, &b);
  TEST_ASSERT((double)0.74f > 1.0 * 0.74, "the float bound rounds up");
  TEST_ASSERT(b.hydrogen_refresh.h2_cap_binds == 1 && gal.H2gas == 0.74f,
              "the refresh's cap compares with the double budget and stores the same float");
  TEST_ASSERT(b.hydrogen_refresh.h1_refresh < 0.0, "the fused remainder is negative");
  TEST_ASSERT(b.hydrogen_refresh.h1_floored == 1 && gal.H1gas == 0.0f, "and is floored to 0");

  /* No cold gas, H2gas -0.0: the strict caps keep -0.0; H1gas is 0 * 0.74 - (-0.0) = +0.0 */
  zero_star_burst(&gal, 0.0f, -0.0f, -0.0f, 0.0f, &b);
  TEST_ASSERT(gal.H2gas == 0.0f && signbit(gal.H2gas), "H2gas -0.0 is kept");
  TEST_ASSERT(gal.H1gas == 0.0f && !signbit(gal.H1gas), "H1gas becomes +0.0");
  return TEST_PASS;
}

/**
 * @test    test_burst_hydrogen_refresh_ionisation_cut
 * @brief   A burst that forms stars refreshes H1gas with SAGE26's neutral_atomic_hydrogen
 *
 * An instability burst (mode 1, fraction 0.2) of a galaxy with ColdGas 2, H2gas 0.5, a stale
 * H1gas of 0 and DiskScaleRadius 0.01 at Hubble_h 0.73, Vvir 60 and redshift 0 (a FIRE scaling of
 * 1): stars 0.4 and reheated 0.4 (epsilon 1) leave 2 - 0.57 * 0.4 - 0.4 = 1.372 of cold gas, whose
 * hydrogen 0.74 * 1.372 exceeds the 0.5 of H2gas. The refresh then writes H1gas = (ColdGas * 0.74 -
 * H2gas) * (1 - f_ion) with f_ion the ionised fraction of that cold disk, written in the test; the
 * plain remainder is larger.
 */
int test_burst_hydrogen_refresh_ionisation_cut(void) {
  reset_config();
  struct Halo halo;
  struct GalaxyData gal;
  setup_test_galaxy(&halo, &gal, 0, 100.0, 60.0, 2.0, 0.04, 5.0, 1.0, 50.0, 1.0);
  gal.H2gas = 0.5f;
  gal.H1gas = 0.0f;
  gal.DiskScaleRadius = 0.01f;
  struct ModuleContext ctx;
  memset(&ctx, 0, sizeof(ctx));
  ctx.params = &MimicConfig;
  MimicConfig.G = 43.00707785642063;
  MimicConfig.UnitVelocity_in_cm_per_s = 1.0e5;
  MimicConfig.Hubble_h = 0.73;
  const struct MimicStarburstParams params = {
      .feedback_reheating_epsilon = 1.0,
      .feedback_ejection_efficiency = 0.0,
      .recycle_fraction = 0.43,
      .yield = 0.025,
      .threshold_major_merger = 0.3,
      .energy_sn_code = 0.0036701860231271991,
      .eta_sn_code = 68493150.684931502,
      .star_forming_disk_factor = 3.0,
  };
  struct MimicSageStarburstLocals b;
  TEST_ASSERT(mimic_apply_collisional_starburst(0.2, &halo, &halo, 1, 0, 0.01, 0.0, 0, 0.01, NAN,
                                                &ctx, &params, &b) == 0,
              "the burst succeeds");
  TEST_ASSERT(close_to(b.stars, 0.4) && close_to(gal.ColdGas, 1.372),
              "the burst forms 0.4 of stars and leaves 1.372 of cold gas");
  TEST_ASSERT(gal.H2gas == 0.5f && b.hydrogen_refresh.h2_cap_binds == 0,
              "H2gas lies below the hydrogen of the cold gas");
  const double f_ion = expected_ionised_fraction(&gal, 0.73);
  const float plain = (float)fma((double)gal.ColdGas, 0.74, -(double)gal.H2gas);
  TEST_ASSERT(f_ion > 0.0 && f_ion < 1.0 && b.hydrogen_refresh.f_ion == f_ion,
              "the refresh removes the cold disk's ionised fraction");
  TEST_ASSERT(gal.H1gas == expected_refreshed_h1(&gal, 0.73),
              "H1gas is neutral_atomic_hydrogen of the cold gas the burst leaves");
  TEST_ASSERT(gal.H1gas < plain, "H1gas lies below the plain atomic remainder");
  return TEST_PASS;
}

/**
 * @brief One minor-merger burst (mode 0, ratio 0.2 below ThresholdMajorMerger 0.3) whose
 *        instability recheck reaches its gas branch and grows the black hole
 *
 * The host's disk is far above its critical mass (Vmax 50 km/s, DiskScaleRadius 0.001), so the
 * recheck bursts most of the cold gas; H2gas 0 makes the burst refresh set H1gas to the whole
 * hydrogen of the cold gas, which the recheck's accretion then leaves above the new bound.
 */
static void recheck_growth_burst(struct GalaxyData *gal, struct MimicSageStarburstLocals *locals) {
  reset_config();
  static struct Halo central, host;
  static struct GalaxyData central_gal;
  setup_test_galaxy(&central, &central_gal, 0, 120.0, 220.0, 4.0, 0.08, 6.0, 1.5, 40.0, 0.8);
  setup_test_galaxy(&host, gal, 1, 30.0, 140.0, 8.0, 0.16, 5.0, 1.0, 5.0, 0.1);
  host.Vmax = 50.0f;
  gal->DiskScaleRadius = 0.001f;
  gal->BlackHoleMass = 0.05f;
  gal->H2gas = 0.0f;
  gal->H1gas = 0.0f;
  struct ModuleContext ctx;
  memset(&ctx, 0, sizeof(ctx));
  ctx.params = &MimicConfig;
  MimicConfig.G = 43.00707785642063;
  MimicConfig.UnitVelocity_in_cm_per_s = 1.0e5;
  const struct MimicStarburstParams params = {
      .feedback_reheating_epsilon = 2.9,
      .feedback_ejection_efficiency = 0.3,
      .recycle_fraction = 0.43,
      .yield = 0.025,
      .threshold_major_merger = 0.3,
      .energy_sn_code = 0.0036701860231271991,
      .eta_sn_code = 68493150.684931502,
      .instability_recheck = 1,
      .star_forming_disk_factor = 3.0,
      .recheck_grows_black_hole = 1,
      .black_hole_growth_rate = 0.015,
      .quasar_mode_efficiency = 0.001,
  };
  mimic_apply_collisional_starburst(0.2, &host, &central, 0, 1, 0.0, 0.0, 0, 0.01,
                                    SB_MERGER_EVENT_TIME, &ctx, &params, locals);
}

/**
 * @test    test_hydrogen_cap_recheck_growth
 * @brief   The post-minor-merger recheck's black-hole growth caps the hydrogen
 *
 * The cap is end-state invariant here (the recheck's own burst re-caps and refreshes the
 * hydrogen), so its locals are the evidence: the refreshed H1gas binds its cap at a positive
 * bound.
 */
int test_hydrogen_cap_recheck_growth(void) {
  struct GalaxyData gal;
  struct MimicSageStarburstLocals b;

  recheck_growth_burst(&gal, &b);
  TEST_ASSERT(b.instability_recheck_ran == 1, "the minor merger runs the recheck");
  TEST_ASSERT(b.recheck_bh_caps.max_h > 0.0f, "the bound is 0.74 of the cold gas left");
  TEST_ASSERT(b.recheck_bh_caps.h2_cap_binds == 0, "H2gas 0 lies below the bound");
  TEST_ASSERT(b.recheck_bh_caps.h1_cap_binds == 1,
              "the refreshed H1gas lies above the bound the accretion lowered");
  return TEST_PASS;
}

// ============================================================================
// THE BURST'S FIRE BUDGET
// ============================================================================

/* The burst parameters the FIRE tests use: FeedbackReheatingEpsilon 2.9 and
 * FeedbackEjectionEfficiency 0.3, with SAGE26's EtaSNcode and EnergySNcode bit patterns */
#define FIRE_TEST_EPS 2.9
#define FIRE_TEST_EJ 0.3
#define FIRE_TEST_ETA_SN 68493150.684931502
#define FIRE_TEST_ENERGY_SN 0.0036701860231271991
#define FIRE_TEST_ESN (FIRE_TEST_ETA_SN * FIRE_TEST_ENERGY_SN)

/** @brief SAGE26's budget of one burst, written in the test (see sb_fire_expected) */
struct SbFireBudget {
  double scaling;
  double eta;
  double stars;
  double reheated;
  double ejected;
};

/**
 * @brief SAGE26's burst FIRE budget written inline with its operand order and literal constants
 *        (including SAGE26's capped_eta_reheat and sn_energy_coupling): an expectation that calls
 *        no package helper
 *
 * SAGE parity: SAGE26's pow(x, -1.0) for the high-velocity term runs as the division 1.0 / x in
 * its build, so the division is written here.
 *
 * @param vvir      The host's float Vvir
 * @param z         The redshift of the snapshot being evolved to
 * @param stars_in  The stars before the renormalisation (eburst * gas, floored)
 * @param gas       The burst gas
 * @param esn       The product EtaSNcode * EnergySNcode the budget reads
 */
static struct SbFireBudget sb_fire_expected(const float vvir, const double z, const double stars_in,
                                            const double gas, const double esn) {
  struct SbFireBudget r;
  double fire_scaling = 0.0;
  const double vc_fire = vvir;
  if (vc_fire > 0.0 && z >= 0.0) {
    const double vc_floored = (vc_fire < 1.0) ? 1.0 : vc_fire;
    const double v_term =
        (vc_floored < 60.0) ? pow(vc_floored / 60.0, -3.2) : 1.0 / (vc_floored / 60.0);
    fire_scaling = pow(1.0 + z, 1.25) * v_term;
  }
  double eta = FIRE_TEST_EPS * fire_scaling;
  if (vc_fire > 0.0) {
    const double eta_max = 2.0 * esn / (vc_fire * vc_fire);
    if (eta > eta_max) {
      eta = eta_max;
    }
  }
  double stars = stars_in;
  double reheated = eta * stars;
  if ((stars + reheated) > gas) {
    const double fac = gas / (stars + reheated);
    stars *= fac;
    reheated *= fac;
  }
  double ejected = 0.0;
  if (vc_fire > 0.0) {
    double coupling = FIRE_TEST_EJ * fire_scaling;
    if (coupling > 2.0) {
      coupling = 2.0;
    }
    const double E_FB = coupling * 0.5 * stars * esn;
    const double E_lift = 0.5 * reheated * vc_fire * vc_fire;
    ejected = (E_FB > E_lift) ? (E_FB - E_lift) / (0.5 * vc_fire * vc_fire) : 0.0;
  }
  if (ejected < 0.0) {
    ejected = 0.0;
  }
  r.scaling = fire_scaling;
  r.eta = eta;
  r.stars = stars;
  r.reheated = reheated;
  r.ejected = ejected;
  return r;
}

/**
 * @brief Give the run a 64-entry redshift table (Snaplistlen 64), each entry a distinct value
 *        ZZ[s] = (63 - s) / 10.0 + 0.05, so ZZ[40] = 2.35, ZZ[45] = 1.85 and ZZ[50] = 1.35
 */
static void sb_fire_redshift_table(void) {
  MimicConfig.Snaplistlen = 64;
  for (int s = 0; s < 64; s++) {
    MimicConfig.ZZ[s] = (63 - s) / 10.0 + 0.05;
  }
}

/** @brief The burst bundle of the FIRE helper-level tests */
static struct MimicStarburstParams sb_fire_params(const int recheck) {
  struct MimicStarburstParams p;
  memset(&p, 0, sizeof(p));
  p.feedback_reheating_epsilon = FIRE_TEST_EPS;
  p.feedback_ejection_efficiency = FIRE_TEST_EJ;
  p.recycle_fraction = 0.43;
  p.yield = 0.025;
  p.threshold_major_merger = 0.3;
  p.energy_sn_code = FIRE_TEST_ENERGY_SN;
  p.eta_sn_code = FIRE_TEST_ETA_SN;
  p.instability_recheck = recheck;
  p.star_forming_disk_factor = 3.0;
  p.recheck_grows_black_hole = recheck;
  p.black_hole_growth_rate = 0.015;
  p.quasar_mode_efficiency = 0.001;
  return p;
}

/** The snapshot being evolved to in the FIRE tests, between the stored snapshots 40 and 50 */
#define SB_FIRE_SNAPSHOT 45

/**
 * @brief A host (Type 1, Vvir 80 km/s, stored SnapNum 40) and its FoF central (Type 0, Vvir
 *        300 km/s, stored SnapNum 50) that differ in Vvir and in stored snapshot, with the
 *        snapshot being evolved to, 45, differing from both: the burst must read the host's Vvir
 *        and the redshift ZZ[45]
 */
static void sb_fire_pair(struct Halo *host, struct GalaxyData *host_gal, struct Halo *central,
                         struct GalaxyData *central_gal) {
  setup_test_galaxy(central, central_gal, 0, 120.0, 300.0, 4.0, 0.08, 6.0, 1.5, 400.0, 0.8);
  central->SnapNum = 50;
  setup_test_galaxy(host, host_gal, 1, 30.0, 80.0, 1.0, 0.02, 2.0, 0.5, 5.0, 0.1);
  host->SnapNum = 40;
  sb_snapshot = SB_FIRE_SNAPSHOT;
  host->Vmax = 120.0f;
  host_gal->DiskScaleRadius = 5.0f; /* a stable disk: no recheck burst */
  host_gal->MassLoading = 7.25f;    /* a stale value no burst may write */
  central_gal->MassLoading = 3.5f;
}

/**
 * @test    test_fire_burst_budget_independent
 * @brief   The burst's FIRE budget against SAGE26's expressions written in the test, across the
 *          scaling's guards, floor and slopes and both caps
 *
 * A mode-1 burst (fraction 0.1) of one galaxy with ColdGas 1 and ample hot gas, at a host Vvir
 * below, at and above 1 and 60 km/s, zero and negative, and a current-snapshot redshift of 0, 2.35,
 * 14.09 (both caps binding at 100 km/s) and -0.5, and at 30 km/s (the coupling capped at 2 while
 * the loading is not, so the cap decides the ejection): the transaction's stars, reheated and
 * ejected mass and the FIRE scaling must equal the inline expectation bit for bit, and MassLoading
 * must keep its stale value (no burst writes it).
 */
int test_fire_burst_budget_independent(void) {
  reset_config();
  sb_fire_redshift_table();
  const struct {
    float vvir;
    double z;
  } cases[] = {{0.5f, 2.35},          {1.0f, 2.35},  {1.5f, 2.35},   {59.5f, 2.35},   {60.0f, 0.0},
               {0x1.e00168p+5f, 0.0}, {80.0f, 2.35}, {300.0f, 2.35}, {100.0f, 14.09}, {30.0f, 2.35},
               {0.0f, 2.35},          {-5.0f, 2.35}, {80.0f, -0.5}};
  const struct MimicStarburstParams params = sb_fire_params(0);
  for (size_t k = 0; k < sizeof(cases) / sizeof(cases[0]); k++) {
    struct Halo host;
    struct GalaxyData gal;
    setup_test_galaxy(&host, &gal, 0, 120.0, 0.0, 1.0, 0.02, 2.0, 0.5, 500.0, 1.0);
    host.Vvir = cases[k].vvir;
    host.SnapNum = 39; /* the stored snapshot: not read */
    sb_snapshot = 40;
    MimicConfig.ZZ[40] = cases[k].z;
    gal.MassLoading = 7.25f;
    struct ModuleContext ctx;
    setup_test_context(&ctx, &host);
    struct MimicSageStarburstLocals b;
    const int status = mimic_apply_collisional_starburst(0.1, &host, &host, 1, 0, 0.0, 0.0, 0, 0.01,
                                                         NAN, &ctx, &params, &b);
    const struct SbFireBudget e = sb_fire_expected(cases[k].vvir, cases[k].z, 0.1 * (double)1.0f,
                                                   (double)1.0f, FIRE_TEST_ESN);
    printf("\n  Vvir %.9g z %.4g: scaling %.17g reheated %.17g ejected %.17g", cases[k].vvir,
           cases[k].z, b.fire.l.scaling, b.reheated_mass, b.ejected_mass);
    TEST_ASSERT(status == 0, "the burst must run");
    TEST_ASSERT(b.fire.snapnum == 40, "the burst read snapshot 40");
    TEST_ASSERT(double_bits(b.fire.l.scaling) == double_bits(e.scaling),
                "the FIRE scaling must equal SAGE26's expression");
    TEST_ASSERT(double_bits(b.stars) == double_bits(e.stars) &&
                    double_bits(b.reheated_mass) == double_bits(e.reheated) &&
                    double_bits(b.ejected_mass) == double_bits(e.ejected),
                "stars, reheated and ejected mass must equal SAGE26's expressions bit for bit");
    TEST_ASSERT(gal.MassLoading == 7.25f, "a burst must not write MassLoading");
  }
  return TEST_PASS;
}

/**
 * @test    test_fire_burst_reads_host_and_snapshot
 * @brief   The burst's FIRE budget reads its host's float Vvir and the redshift of the snapshot
 *          being evolved to, and no burst writes MassLoading
 *
 * The host (Vvir 80) and its FoF central (Vvir 300) differ in Vvir, and the FIRE budget must be
 * the host's: the record of the burst names the snapshot being evolved to (45), the host's float
 * Vvir and the redshift ZZ[45], where the host's stored snapshot (40) and the central's (50) have
 * other redshifts, and the central's Vvir would give a different budget.
 */
int test_fire_burst_reads_host_and_snapshot(void) {
  reset_config();
  sb_fire_redshift_table();
  struct Halo host, central;
  struct GalaxyData host_gal, central_gal;
  sb_fire_pair(&host, &host_gal, &central, &central_gal);
  struct ModuleContext ctx;
  setup_test_context(&ctx, &central);
  const struct MimicStarburstParams params = sb_fire_params(0);
  struct MimicSageStarburstLocals b;
  TEST_ASSERT(mimic_apply_collisional_starburst(0.1, &host, &central, 1, 0, 0.0, 0.0, 0, 0.01, NAN,
                                                &ctx, &params, &b) == 0,
              "the burst must run");
  TEST_ASSERT(host_gal.MassLoading == 7.25f && central_gal.MassLoading == 3.5f,
              "no burst writes MassLoading");
  const double stars = 0.1 * (double)1.0f;
  const struct SbFireBudget e =
      sb_fire_expected(80.0f, MimicConfig.ZZ[SB_FIRE_SNAPSHOT], stars, 1.0, FIRE_TEST_ESN);
  TEST_ASSERT(double_bits(b.reheated_mass) == double_bits(e.reheated) &&
                  double_bits(b.ejected_mass) == double_bits(e.ejected),
              "SAGE26's FIRE budget with the host's Vvir");
  TEST_ASSERT(b.fire.snapnum == SB_FIRE_SNAPSHOT && b.fire.vvir == (double)80.0f,
              "the burst read the current snapshot and its host's Vvir");
  TEST_ASSERT(double_bits(b.fire.l.redshift) == double_bits(MimicConfig.ZZ[SB_FIRE_SNAPSHOT]),
              "the burst read ZZ[45], the snapshot being evolved to");
  const struct SbFireBudget stored_e =
      sb_fire_expected(80.0f, MimicConfig.ZZ[40], stars, 1.0, FIRE_TEST_ESN);
  TEST_ASSERT(e.reheated != stored_e.reheated,
              "a reading of the host's stored snapshot would differ");
  const struct SbFireBudget central_e =
      sb_fire_expected(300.0f, MimicConfig.ZZ[SB_FIRE_SNAPSHOT], stars, 1.0, FIRE_TEST_ESN);
  TEST_ASSERT(e.reheated != central_e.reheated, "the central's budget would differ");
  return TEST_PASS;
}

/**
 * @brief Initialise the module with the FIRE tests' burst parameters
 * @return The init status
 */
static int sb_fire_init(void) {
  init_memory_system(0);
  reset_config();
  setup_test_parameters(FIRE_TEST_EPS, FIRE_TEST_EJ, 0.43, 0.025, 0.0, 0.3);
  sb_fire_redshift_table();
  MimicConfig.G = 43.00707785642063;
  return sage26rate_starburst_feedback_init();
}

/** @brief The module's own EtaSNcode * EnergySNcode budget, for the module-level expectations */
static double sb_fire_module_esn(void) {
  return mimic_sage_eta_sn_code(TEST_SAGE26_ETA_SN, MimicConfig.UnitMass_in_g,
                                MimicConfig.Hubble_h) *
         mimic_sage_energy_sn_code(TEST_SAGE26_ENERGY_SN, MimicConfig.UnitEnergy_in_cgs,
                                   MimicConfig.Hubble_h);
}

/**
 * @test    test_fire_burst_wiring_by_channel
 * @brief   Each module channel bursts its host with the host's own Vvir and the current
 *          snapshot's redshift, not the FoF central's Vvir or a stored snapshot's: the merger
 *          channel (process_per_event) the target, the instability channel (process_by_galaxy)
 *          the satellite. The host's SupernovaOutflowRate holds its FIRE reheated mass and the
 *          central's EjectedGas the ejection, as SAGE26's budget for the host
 */
int test_fire_burst_wiring_by_channel(void) {
  const struct {
    const char *name;
    int event;
  } rows[] = {{"merger channel", 1}, {"instability channel", 0}};

  for (size_t k = 0; k < sizeof(rows) / sizeof(rows[0]); k++) {
    const char *name = rows[k].name;
    ROW_ASSERT(sb_fire_init() == 0, name, "init must succeed");
    struct Halo host, central;
    struct GalaxyData host_gal, central_gal;
    sb_fire_pair(&host, &host_gal, &central, &central_gal);
    struct ModuleContext ctx;
    setup_test_context(&ctx, &central);
    ctx.num_substeps = 10;
    struct ModuleEvent event = merger_event(0.2, 0.01);
    double eburst;
    if (rows[k].event) {
      ctx.active_event = &event;
      eburst = 0.56 * pow(0.2, 0.7);
    } else {
      host_gal.UnstableDiskGasFraction = 0.1;
      eburst = 0.1;
    }
    ROW_ASSERT(sage26rate_starburst_feedback_process(&ctx, &host, 1) == 0, name,
               "the channel bursts");
    const struct SbFireBudget e =
        sb_fire_expected(80.0f, MimicConfig.ZZ[SB_FIRE_SNAPSHOT], eburst * (double)1.0f,
                         (double)1.0f, sb_fire_module_esn());
    const struct SbFireBudget c =
        sb_fire_expected(300.0f, MimicConfig.ZZ[SB_FIRE_SNAPSHOT], eburst * (double)1.0f,
                         (double)1.0f, sb_fire_module_esn());
    ROW_ASSERT(host_gal.SupernovaOutflowRate == (float)e.reheated, name,
               "the host's outflow is its own FIRE reheated mass");
    ROW_ASSERT(central_gal.EjectedGas == e.ejected, name,
               "the central's ejected gas is the host's FIRE ejection");
    ROW_ASSERT((float)c.reheated != (float)e.reheated, name, "the central's values would differ");
    ROW_ASSERT(host_gal.MassLoading == 7.25f && central_gal.MassLoading == 3.5f, name,
               "the burst writes no MassLoading");
    sage26rate_starburst_feedback_cleanup();
  }
  return TEST_PASS;
}

/**
 * @test    test_fire_burst_wiring_recheck
 * @brief   The post-minor-merger recheck's own burst forms its FIRE budget from the host's own
 *          float Vvir and the current snapshot's redshift, not the central's Vvir
 */
int test_fire_burst_wiring_recheck(void) {
  reset_config();
  sb_fire_redshift_table();
  static struct Halo central, host;
  static struct GalaxyData central_gal, gal;
  setup_test_galaxy(&central, &central_gal, 0, 120.0, 220.0, 4.0, 0.08, 6.0, 1.5, 40.0, 0.8);
  central.SnapNum = 50;
  setup_test_galaxy(&host, &gal, 1, 30.0, 140.0, 8.0, 0.16, 5.0, 1.0, 5.0, 0.1);
  host.SnapNum = 40;
  host.Vmax = 50.0f;
  gal.DiskScaleRadius = 0.001f;
  gal.BlackHoleMass = 0.05f;
  struct ModuleContext ctx;
  memset(&ctx, 0, sizeof(ctx));
  ctx.params = &MimicConfig;
  ctx.snapshot_number = SB_FIRE_SNAPSHOT;
  MimicConfig.G = 43.00707785642063;
  MimicConfig.UnitVelocity_in_cm_per_s = 1.0e5;
  const struct MimicStarburstParams params = sb_fire_params(1);
  struct MimicSageStarburstLocals b;
  TEST_ASSERT(mimic_apply_collisional_starburst(0.2, &host, &central, 0, 1, 0.0, 0.0, 0, 0.01,
                                                SB_MERGER_EVENT_TIME, &ctx, &params, &b) == 0,
              "the merger burst and its recheck must run");
  TEST_ASSERT(b.instability_recheck_ran == 1, "the minor merger runs the recheck");
  TEST_ASSERT(b.recheck_fire.snapnum == SB_FIRE_SNAPSHOT && b.recheck_fire.vvir == (double)140.0f,
              "the recheck's burst read the current snapshot and its host's Vvir");
  TEST_ASSERT(double_bits(b.recheck_fire.l.redshift) ==
                  double_bits(MimicConfig.ZZ[SB_FIRE_SNAPSHOT]),
              "the recheck's burst read ZZ[45], the snapshot being evolved to");
  const struct SbFireBudget e =
      sb_fire_expected(140.0f, MimicConfig.ZZ[SB_FIRE_SNAPSHOT], 0.0, 0.0, FIRE_TEST_ESN);
  TEST_ASSERT(double_bits(b.recheck_fire.l.scaling) == double_bits(e.scaling),
              "the recheck burst's scaling is SAGE26's for the host");
  return TEST_PASS;
}

/**
 * @test    test_fire_burst_snapshot_refused
 * @brief   Through a burst, a snapshot being evolved to of -1 or the table size (64) is refused
 *          with an error naming the snapshot and the table, and writes nothing, though the
 *          host's stored SnapNum (40) is inside the table; the merger channel's process() fails on
 * the refusal
 */
int test_fire_burst_snapshot_refused(void) {
  reset_config();
  sb_fire_redshift_table();
  const int refused[] = {-1, 64};
  for (size_t k = 0; k < sizeof(refused) / sizeof(refused[0]); k++) {
    struct Halo host, central;
    struct GalaxyData host_gal, central_gal;
    sb_fire_pair(&host, &host_gal, &central, &central_gal);
    sb_snapshot = refused[k];
    const struct GalaxyData host_before = host_gal, central_before = central_gal;
    struct ModuleContext ctx;
    setup_test_context(&ctx, &central);
    const struct MimicStarburstParams params = sb_fire_params(0);
    FILE *capture = tmpfile();
    FILE *old_out = capture != NULL ? set_log_output(capture) : NULL;
    const int status = mimic_apply_collisional_starburst(0.1, &host, &central, 1, 0, 0.0, 0.0, 0,
                                                         0.01, NAN, &ctx, &params, NULL);
    const char *log = "";
    if (capture != NULL) {
      set_log_output(old_out);
      log = read_captured_log(capture);
      fclose(capture);
    }
    printf("\n  snapshot %d: status %d", refused[k], status);
    TEST_ASSERT(status != 0, "an out-of-range snapshot must be refused");
    char expect[64];
    snprintf(expect, sizeof(expect), "evolved to, %d,", refused[k]);
    TEST_ASSERT(strstr(log, expect) != NULL && strstr(log, "64 entries") != NULL,
                "the error must name the snapshot and the table size");
    TEST_ASSERT(memcmp(&host_before, &host_gal, sizeof(host_gal)) == 0 &&
                    memcmp(&central_before, &central_gal, sizeof(central_gal)) == 0,
                "a refused burst writes nothing");
  }

  TEST_ASSERT(sb_fire_init() == 0, "init must succeed");
  struct Halo target, central;
  struct GalaxyData target_gal, central_gal;
  sb_fire_pair(&target, &target_gal, &central, &central_gal);
  struct ModuleContext ctx;
  setup_test_context(&ctx, &central);
  ctx.snapshot_number = -1;
  ctx.num_substeps = 10;
  struct ModuleEvent event = {.producer_module_id =
                                  MODULE_ID_SAGE26RATE_RESOLVE_MERGERS_AND_DISRUPTION,
                              .event_id = SAGE26RATE_RESOLVE_MERGERS_AND_DISRUPTION_EVENT_MERGER,
                              .source_index = 2,
                              .target_index = 1,
                              .value0 = 0.2,
                              .value1 = 0.01};
  ctx.active_event = &event;
  FILE *capture = tmpfile();
  FILE *old_out = capture != NULL ? set_log_output(capture) : NULL;
  const int status = sage26rate_starburst_feedback_process(&ctx, &target, 1);
  if (capture != NULL) {
    set_log_output(old_out);
    fclose(capture);
  }
  TEST_ASSERT(status != 0, "the merger channel's process() fails on the refusal");
  sage26rate_starburst_feedback_cleanup();
  return TEST_PASS;
}

// ============================================================================
// PER-SNAPSHOT STAR-FORMATION AND METALLICITY HISTORIES
// ============================================================================

/**
 * @test    test_burst_writes_bulge_history_bins
 * @brief   A burst adds its stars and their locked metals to the bursting galaxy's per-snapshot
 *          BULGE bins at the snapshot being evolved to
 *
 * SAGE26's collisional_starburst_recipe, after update_from_star_formation and before BulgeMass
 * grows:
 *   SFHMassBulge[snapnum] += (1.0 - RecycleFraction) * stars;
 *   MHMetalsBulge[snapnum] += metallicity * (1.0 - RecycleFraction) * stars + locked_dust;
 * with snapnum the snapshot being evolved to (41 here; the host's stored SnapNum is 40). As
 * SAGE26's -O2 build computes them: the mass bin one multiply-add, the metal product (fused with
 * locked_dust, 0 here) rounded and then added. The scenario of
 * test_instability_burst_samples_bulge_history: a mode-1 burst of trigger 0.5 on ColdGas 10 at
 * FeedbackReheatingEpsilon 3 (Vvir 60 and redshift 0), renormalised to stars 2.5, RecycleFraction
 * 0.43, metallicity 0.2 / 10 before the commit.
 */
int test_burst_writes_bulge_history_bins(void) {
  init_memory_system(0);
  reset_config();
  setup_test_parameters(3.0, 0.5, 0.43, 0.03, 0.5, 0.3);
  TEST_ASSERT(sage26rate_starburst_feedback_init() == 0, "Module init should succeed");

  struct Halo halo;
  struct GalaxyData gal;
  setup_test_galaxy(&halo, &gal, 0, 100.0, 60.0, 10.0, 0.2, 5.0, 1.0, 50.0, 1.0);
  seed_snapshot_histories(&gal);
  halo.SnapNum = 40; /* the progenitor's; the burst's column is the snapshot being evolved to */
  gal.UnstableDiskGasFraction = 0.5;
  sb_snapshot = 41;
  struct ModuleContext ctx;
  setup_test_context(&ctx, &halo);
  const struct GalaxyData before = gal;

  TEST_ASSERT(sage26rate_starburst_feedback_process(&ctx, &halo, 1) == 0, "Process should succeed");

  const int snap = 41;
  const double stars = 2.5; /* 0.5 * 10 renormalised by 10 / (5 + 15) */
  const double metallicity = (double)0.2f / (double)10.0f;
  const float mass_expected = (float)fma(1.0 - 0.43, stars, (double)before.SFHMassBulge[snap]);
  const double metals_product = fma(metallicity * (1.0 - 0.43), stars, 0.0);
  const float metals_expected = (float)((double)before.MHMetalsBulge[snap] + metals_product);
  TEST_ASSERT(gal.SFHMassBulge[snap] == mass_expected,
              "SFHMassBulge[41] gains (1 - RecycleFraction) * stars, as SAGE26 rounds it");
  TEST_ASSERT(gal.MHMetalsBulge[snap] == metals_expected,
              "MHMetalsBulge[41] gains the pre-commit metallicity times the locked stars");
  TEST_ASSERT(close_to(gal.BulgeMass - before.BulgeMass, (1.0 - 0.43) * stars),
              "the bulge grows by the same locked stars the bin records");
  for (int s = 0; s < MIMIC_SNAPSHOT_ARRAY_LENGTH; s++) {
    TEST_ASSERT(gal.SFHMassDisk[s] == before.SFHMassDisk[s] &&
                    gal.MHMetalsDisk[s] == before.MHMetalsDisk[s],
                "no disk bin changes: burst stars are bulge stars");
    if (s != snap) {
      TEST_ASSERT(gal.SFHMassBulge[s] == before.SFHMassBulge[s] &&
                      gal.MHMetalsBulge[s] == before.MHMetalsBulge[s],
                  "no other bulge column changes (not the stored SnapNum's, 40)");
    }
  }

  sage26rate_starburst_feedback_cleanup();
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test    test_recheck_reaches_history_bins
 * @brief   The post-minor-merger recheck moves disk history and its burst writes the bulge bin
 *
 * The minor-merger scenario (ratio 0.2 below ThresholdMajorMerger 0.3) at the last snapshot of the
 * compiled list (63 on Millennium), with seeded per-snapshot bins. Without the recheck
 * (sage26rate_disk_instability not configured) the merger burst writes only that snapshot's
 * SFHMassBulge and MHMetalsBulge bins, and no disk bin moves: a minor merger moves no disk
 * history. With it, the recheck runs check_disk_instability on the target inside
 * the burst: its unstable stars take the same fraction of every disk bin to the bulge
 * (move_disk_sfh_to_bulge), and its gas branch bursts again into the bulge bin of that snapshot.
 * Both are reached only because they sit in the shared helpers the burst calls; a write in the
 * sage26rate_disk_instability or sage26rate_starburst_feedback entry point would miss the recheck.
 */
int test_recheck_reaches_history_bins(void) {
  init_memory_system(0);
  struct MinorMerger cfg = MINOR_MERGER_DEFAULT;
  cfg.seed_histories = 1;
  struct GalaxyData seeded, merger_only, recheck;
  memset(&seeded, 0, sizeof(seeded));
  seed_snapshot_histories(&seeded);
  TEST_ASSERT(run_minor_merger(&cfg, &merger_only, NULL) == 0, "merger-only run should succeed");
  cfg.disk_instability = 1;
  TEST_ASSERT(run_minor_merger(&cfg, &recheck, NULL) == 0, "recheck run should succeed");

  const int snap = DEFAULT_SB_SNAPSHOT;
  for (int s = 0; s < MIMIC_SNAPSHOT_ARRAY_LENGTH; s++) {
    TEST_ASSERT(merger_only.SFHMassDisk[s] == seeded.SFHMassDisk[s] &&
                    merger_only.MHMetalsDisk[s] == seeded.MHMetalsDisk[s],
                "without the recheck no disk bin moves: a minor merger moves no disk history");
    if (s != snap) {
      TEST_ASSERT(merger_only.SFHMassBulge[s] == seeded.SFHMassBulge[s],
                  "without the recheck only the merger burst's bulge column changes");
    }
  }
  TEST_ASSERT(merger_only.SFHMassBulge[snap] > seeded.SFHMassBulge[snap],
              "the merger burst writes the bulge bin of the snapshot being evolved to");

  /* The recheck's move: one fraction f of every disk bin, so each disk bin keeps (1 - f) */
  const double kept0 = (double)recheck.SFHMassDisk[0] / (double)seeded.SFHMassDisk[0];
  TEST_ASSERT(kept0 > 0.0 && kept0 < 1.0, "the recheck moves part of the disk history");
  for (int s = 0; s < MIMIC_SNAPSHOT_ARRAY_LENGTH; s++) {
    const double kept = (double)recheck.SFHMassDisk[s] / (double)seeded.SFHMassDisk[s];
    const double kept_metals = (double)recheck.MHMetalsDisk[s] / (double)seeded.MHMetalsDisk[s];
    TEST_ASSERT(fabs(kept - kept0) <= 1e-6 && fabs(kept_metals - kept0) <= 1e-6,
                "every disk mass and metal bin keeps the same fraction");
    if (s != snap) {
      TEST_ASSERT(close_to(recheck.SFHMassBulge[s] - seeded.SFHMassBulge[s],
                           seeded.SFHMassDisk[s] - recheck.SFHMassDisk[s]),
                  "each bulge bin gains what its disk bin lost");
    }
  }
  /* That bin also holds the two bursts: the merger burst's and the recheck's own */
  const double moved_into_snap = (double)seeded.SFHMassDisk[snap] - recheck.SFHMassDisk[snap];
  TEST_ASSERT(recheck.SFHMassBulge[snap] - moved_into_snap > merger_only.SFHMassBulge[snap] + 1e-7,
              "the recheck's burst adds to the merger burst's bulge bin");
  check_memory_leaks();
  return TEST_PASS;
}

// ============================================================================
// CGM ROUTING TESTS
// ============================================================================
//
// The burst commits its feedback to the FoF CENTRAL, whose CGM pair it uses with the central's
// Regime 0 and whose hot pair otherwise, and sends its escaping yield to the same central's
// selected metals, which here always have the gas to carry it. The burst host is given the other
// Regime throughout. The parameters make the instability burst exact: a host Vvir of 60 at redshift
// 0 (a FIRE scaling of exactly 1), FeedbackReheatingEpsilon 1, FeedbackEjectionEfficiency 0 (the
// ejection (0 - 1) * stars is floored to 0), RecycleFraction 0.5, Yield 0.5, FracZleaveDisk 1 with
// the central's Mvir 0 (FracZleaveDiskVal = 1 * exp(-0 / 30) = 1), ThresholdMajorMerger 0.3, a host
// with ColdGas 1 and no cold metals:
//   instability (mode 1, fraction 0.25): eburst 0.25, stars 0.25, reheated 0.25,
//   no renormalisation (0.5 <= 1); the host keeps 1 - 0.125 - 0.25 = 0.625 of cold gas, so the
//   yield takes the retained branch with nothing retained and 0.5 * 1 * 0.25 = 0.125
//   escaping; the central's selected pair 2 / 0.25 -> 2.25 / 0.375.
//   merger (mode 0, ratio 0.5, a major merger: no recheck, and all the yield escapes):
//   eburst = 0.56 * pow(0.5, 0.7), formed at run time below, stars = eburst * 1,
//   reheated = stars; the selected pair ends with gas 2 + stars and metals 0.25 + 0.5 * stars.

/** @brief SAGE26's merger burst stars from ColdGas 1 */
static __attribute__((noinline)) double cgm_merger_burst_stars(double mass_ratio) {
  volatile double ratio = mass_ratio;
  volatile double cold_gas = 1.0;
  return 0.56 * pow(ratio, 0.7) * cold_gas;
}

/** @brief Initialise with the exact-burst parameters */
static int cgm_init(void) {
  init_memory_system(0);
  reset_config();
  setup_test_parameters(1.0, 0.0, 0.5, 0.5, 1.0, 0.3);
  return sage26rate_starburst_feedback_init();
}

/**
 * @test    test_cgm_burst_module_channels
 * @brief   The burst of both module channels sends its feedback and yield to the FoF central's
 *          selected pair
 */
int test_cgm_burst_module_channels(void) {
  const struct {
    int central_regime;
    int to_cgm;
  } runs[] = {{0, 1}, {1, 0}};
  const double merger_stars = cgm_merger_burst_stars(0.5);
  for (int channel = 0; channel < 2; channel++) { /* 0 the instability, 1 the merger event */
    for (size_t r = 0; r < sizeof(runs) / sizeof(runs[0]); r++) {
      char name[96];
      snprintf(name, sizeof(name), "%s, central Regime %d",
               channel == 0 ? "instability burst" : "merger burst", runs[r].central_regime);
      ROW_ASSERT(cgm_init() == 0, name, "init must succeed");
      struct Halo host, central;
      struct GalaxyData host_gal, central_gal;
      setup_test_galaxy(&central, &central_gal, 0, 0.0, 200.0, 3.0, 0.0, 4.0, 1.0, 2.0, 0.25);
      central_gal.CGMgas = 2.0f;
      central_gal.MetalsCGMgas = 0.25f;
      central_gal.Regime = runs[r].central_regime;
      setup_test_galaxy(&host, &host_gal, 1, 10.0, 60.0, 1.0, 0.0, 2.0, 0.5, 5.0, 0.5);
      host_gal.MetalsStellarMass = 0.0f;
      host_gal.MetalsBulgeMass = 0.0f;
      host_gal.CGMgas = 5.0f;
      host_gal.MetalsCGMgas = 0.5f;
      host_gal.Regime = 1 - runs[r].central_regime;
      struct ModuleContext ctx;
      setup_test_context(&ctx, &central);
      struct ModuleEvent event = merger_event(0.5, 0.01);
      if (channel == 1) {
        ctx.active_event = &event;
      } else {
        host_gal.UnstableDiskGasFraction = 0.25;
      }
      ROW_ASSERT(sage26rate_starburst_feedback_process(&ctx, &host, 1) == 0, name,
                 "the burst must succeed");

      const double gas_out = channel == 0 ? 2.25 : 2.0 + merger_stars;
      const double metals_out = channel == 0 ? 0.375 : 0.25 + 0.5 * merger_stars;
      const double *sel_gas = runs[r].to_cgm ? &central_gal.CGMgas : &central_gal.HotGas;
      const double *sel_metals =
          runs[r].to_cgm ? &central_gal.MetalsCGMgas : &central_gal.MetalsHotGas;
      const double *oth_gas = runs[r].to_cgm ? &central_gal.HotGas : &central_gal.CGMgas;
      const double *oth_metals =
          runs[r].to_cgm ? &central_gal.MetalsHotGas : &central_gal.MetalsCGMgas;
      ROW_ASSERT(*sel_gas == gas_out && *sel_metals == metals_out, name,
                 "the central's selected pair receives the feedback and the yield");
      ROW_ASSERT(*oth_gas == 2.0f && *oth_metals == 0.25f, name,
                 "the central's unselected pair is unchanged");
      ROW_ASSERT(central_gal.EjectedGas == 0.0f && central_gal.ColdGas == 3.0f, name,
                 "the central's ejected and cold gas are unchanged");
      ROW_ASSERT(host_gal.HotGas == 5.0f && host_gal.MetalsHotGas == 0.5f &&
                     host_gal.CGMgas == 5.0f && host_gal.MetalsCGMgas == 0.5f &&
                     host_gal.EjectedGas == 0.0f,
                 name, "the host's own pairs and ejected gas are unchanged");
      ROW_ASSERT(channel == 1 || (host_gal.ColdGas == 0.625f && host_gal.MetalsColdGas == 0.0f &&
                                  host_gal.SupernovaOutflowRate == 0.25f),
                 name, "the instability burst leaves the host's cold gas and outflow as worked");
      sage26rate_starburst_feedback_cleanup();
    }
  }
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test    test_cgm_burst_recheck_sites
 * @brief   The recheck's wind selects by the host's Regime; every burst's feedback and yield, the
 *          nested instability burst's included, by the FoF central's
 *
 * The minor merger of recheck_growth_burst (ratio 0.2 below ThresholdMajorMerger 0.3, a
 * gas-unstable host disk) runs the recheck, its black-hole growth and wind on the host and its
 * nested mode-1 burst. Each galaxy's two pairs hold the same input. The central's selected pair
 * receives both bursts; its unselected pair must keep its input, and so must the host's pair its
 * wind does not select. The site selections are the transaction's locals, each compared with the
 * Regime of the galaxy that must route it.
 */
int test_cgm_burst_recheck_sites(void) {
  const struct {
    int central_regime;
    int host_regime;
  } runs[] = {{0, 1}, {1, 0}};
  for (size_t r = 0; r < sizeof(runs) / sizeof(runs[0]); r++) {
    char name[96];
    snprintf(name, sizeof(name), "central Regime %d, host Regime %d", runs[r].central_regime,
             runs[r].host_regime);
    reset_config();
    static struct Halo central, host;
    static struct GalaxyData central_gal, gal;
    setup_test_galaxy(&central, &central_gal, 0, 120.0, 220.0, 4.0, 0.08, 6.0, 1.5, 40.0, 0.8);
    central_gal.CGMgas = 40.0;
    central_gal.MetalsCGMgas = 0.8;
    central_gal.Regime = runs[r].central_regime;
    setup_test_galaxy(&host, &gal, 1, 30.0, 140.0, 8.0, 0.16, 5.0, 1.0, 5.0, 0.1);
    host.Vmax = 50.0f;
    gal.DiskScaleRadius = 0.001f;
    gal.BlackHoleMass = 0.05f;
    gal.CGMgas = 5.0;
    gal.MetalsCGMgas = 0.1;
    gal.Regime = runs[r].host_regime;
    struct ModuleContext ctx;
    memset(&ctx, 0, sizeof(ctx));
    ctx.params = &MimicConfig;
    MimicConfig.G = 43.00707785642063;
    MimicConfig.UnitVelocity_in_cm_per_s = 1.0e5;
    const struct MimicStarburstParams params = {
        .feedback_reheating_epsilon = 2.9,
        .feedback_ejection_efficiency = 0.3,
        .recycle_fraction = 0.43,
        .yield = 0.025,
        .threshold_major_merger = 0.3,
        .energy_sn_code = 0.0036701860231271991,
        .eta_sn_code = 68493150.684931502,
        .instability_recheck = 1,
        .star_forming_disk_factor = 3.0,
        .recheck_grows_black_hole = 1,
        .black_hole_growth_rate = 0.015,
        .quasar_mode_efficiency = 0.001,
    };
    struct MimicSageStarburstLocals b;
    ROW_ASSERT(mimic_apply_collisional_starburst(0.2, &host, &central, 0, 1, 0.0, 0.0, 0, 0.01,
                                                 SB_MERGER_EVENT_TIME, &ctx, &params, &b) == 0,
               name, "the burst must run");
    const int central_cgm = runs[r].central_regime == 0;
    const int host_cgm = runs[r].host_regime == 0;
    ROW_ASSERT(b.instability_recheck_ran == 1 && b.recheck_wind.reservoir_cgm != -1 &&
                   b.recheck_feedback_reservoir_cgm != -1 && b.recheck_yield_reservoir_cgm != -1,
               name, "the recheck must run its wind and its nested burst");
    ROW_ASSERT(b.feedback.reservoir_cgm == central_cgm && b.yield_reservoir_cgm == central_cgm,
               name, "the outer burst routes by the central's Regime");
    ROW_ASSERT(b.recheck_feedback_reservoir_cgm == central_cgm &&
                   b.recheck_yield_reservoir_cgm == central_cgm,
               name, "the nested burst routes by the central's Regime");
    ROW_ASSERT(b.recheck_wind.reservoir_cgm == host_cgm &&
                   isnan(host_cgm ? b.recheck_wind.hot_gas_energy : b.recheck_wind.cgm_gas_energy),
               name, "the recheck's wind routes by the host's Regime");
    const double central_unselected_gas = central_cgm ? central_gal.HotGas : central_gal.CGMgas;
    const double central_unselected_metals =
        central_cgm ? central_gal.MetalsHotGas : central_gal.MetalsCGMgas;
    const double host_unselected_gas = host_cgm ? gal.HotGas : gal.CGMgas;
    const double host_unselected_metals = host_cgm ? gal.MetalsHotGas : gal.MetalsCGMgas;
    /* both of the host's pairs entered as 5 / 0.1, both of the central's as 40 / 0.8 */
    ROW_ASSERT(central_unselected_gas == 40.0 && central_unselected_metals == 0.8, name,
               "the central's unselected pair is unchanged");
    ROW_ASSERT(host_unselected_gas == 5.0 && host_unselected_metals == 0.1, name,
               "the host's pair its wind does not select is unchanged");
  }
  return TEST_PASS;
}

// ============================================================================
// FEEDBACK-FREE-BURST TARGETS
// ============================================================================

/**
 * @test    test_ffb_target_merger_continuation
 * @brief   A merger on an FFB target bursts, grows its black hole and runs the post-merger recheck
 *          as on an ordinary target: SAGE26's merger routines do not read FFBRegime
 *          and only the FFB disk call skips the instability
 *
 * Both merger consumers run, sage26rate_quasar_mode then sage26rate_starburst_feedback, on a minor
 * merger (the scenario of run_minor_merger) with the recheck configured. The recheck is shown to
 * act against the same FFB target without it (more bulge, more black hole and accretion, less cold
 * gas, no fewer stars), and the baryons of the target and its central (cold and hot gas,
 * ejected gas, stars and black hole) are conserved across the whole merger.
 */
int test_ffb_target_merger_continuation(void) {
  init_memory_system(0);
  struct MinorMerger cfg = MINOR_MERGER_DEFAULT;
  cfg.disk_instability = 1;
  cfg.quasar = 1;
  cfg.quasar_consumer = 1;
  cfg.ffb_regime = 1;
  struct GalaxyData ffb_target, ffb_central, normal_target, normal_central;
  TEST_ASSERT(run_minor_merger(&cfg, &ffb_target, &ffb_central) == 0,
              "the merger on the FFB target runs");
  cfg.ffb_regime = 0;
  TEST_ASSERT(run_minor_merger(&cfg, &normal_target, &normal_central) == 0,
              "the merger on the ordinary target runs");
  TEST_ASSERT(ffb_target.FFBRegime == 1, "the FFB target keeps FFBRegime 1");
  TEST_ASSERT(normal_target.FFBRegime == 0, "the ordinary target keeps FFBRegime 0");
  struct GalaxyData ffb_as_normal;
  memcpy(&ffb_as_normal, &ffb_target, sizeof(ffb_target));
  ffb_as_normal.FFBRegime = 0;
  TEST_ASSERT(memcmp(&ffb_as_normal, &normal_target, sizeof(normal_target)) == 0,
              "the FFB target's end state equals the ordinary target's in every other field");
  TEST_ASSERT(memcmp(&ffb_central, &normal_central, sizeof(normal_central)) == 0,
              "the central's end state is the same for both targets");

  /* The merger acted: the burst formed stars, the black hole grew */
  TEST_ASSERT(ffb_target.StellarMass > MINOR_TARGET_STELLAR,
              "the burst formed stars on the FFB target");
  TEST_ASSERT(ffb_target.BlackHoleMass > MINOR_TARGET_BLACK_HOLE,
              "the black hole grew on the FFB target");

  /* The baryons of the closed target-and-central system are conserved */
  const double before = MINOR_TARGET_COLD + MINOR_TARGET_STELLAR + MINOR_TARGET_HOT +
                        MINOR_TARGET_BLACK_HOLE + MINOR_CENTRAL_HOT;
  const double after = ffb_target.ColdGas + ffb_target.StellarMass + ffb_target.HotGas +
                       ffb_target.EjectedGas + ffb_target.BlackHoleMass + ffb_central.HotGas +
                       ffb_central.EjectedGas;
  TEST_ASSERT_DOUBLE_EQUAL(after, before, 1e-4,
                           "Total baryons (target+central) must be conserved across the merger");

  /* The recheck acted: without it the FFB target's end state differs */
  cfg.ffb_regime = 1;
  cfg.disk_instability = 0;
  struct GalaxyData no_recheck_target;
  TEST_ASSERT(run_minor_merger(&cfg, &no_recheck_target, NULL) == 0,
              "the merger without the recheck runs");
  TEST_ASSERT(ffb_target.BulgeMass > no_recheck_target.BulgeMass,
              "the recheck's stellar transfer ran on the FFB target");
  TEST_ASSERT(ffb_target.BlackHoleMass > no_recheck_target.BlackHoleMass,
              "the recheck's black-hole growth ran on the FFB target");
  TEST_ASSERT(ffb_target.QuasarModeBHaccretionMass > no_recheck_target.QuasarModeBHaccretionMass,
              "the recheck records extra black-hole accretion");
  TEST_ASSERT(ffb_target.ColdGas < no_recheck_target.ColdGas,
              "the recheck consumes or ejects more cold gas");
  TEST_ASSERT(ffb_target.StellarMass >= no_recheck_target.StellarMass,
              "the recheck does not reduce the stellar mass");
  check_memory_leaks();
  return TEST_PASS;
}

int main(void) {
  printf("%s", BLUE);
  printf("============================================================\n");
  printf("Test Suite: sage26rate_starburst_feedback Unit Tests\n");
  printf("============================================================\n");
  printf("%s", NC);

  /* Initialize error handling for tests */
  initialize_error_handling(LOG_LEVEL_WARNING, NULL);

  /* The disk-instability burst */
  TEST_RUN(test_disk_instability_starburst);
  TEST_RUN(test_energy_and_eta_are_parameters);
  TEST_RUN(test_burst_rates_use_full_interval);
  TEST_RUN(test_merger_burst_bulge_channel);
  TEST_RUN(test_merger_burst_yield_at_threshold);
  TEST_RUN(test_burst_yield_carriers);
  TEST_RUN(test_burst_empties_reservoirs);

  /* The post-minor-merger recheck */
  TEST_RUN(test_per_event_recheck_black_hole_gating);
  TEST_RUN(test_recheck_quasar_burst_time);
  TEST_RUN(test_per_event_zero_ratio_bursts);

  /* Guards on bad state */
  TEST_RUN(test_process_guards);
  TEST_RUN(test_no_burst_leaves_state);
  TEST_RUN(test_zero_vvir);
  TEST_RUN(test_module_initialization);

  /* Bulge star-formation history */
  TEST_RUN(test_instability_burst_samples_bulge_history);
  TEST_RUN(test_merger_burst_samples_with_event_dt);
  TEST_RUN(test_post_merger_recheck_samples_with_event_dt);
  TEST_RUN(test_burst_clamps_bulge_to_stellar);

  /* Hydrogen */
  TEST_RUN(test_hydrogen_refresh_module_wiring);
  TEST_RUN(test_hydrogen_refresh_invariants);
  TEST_RUN(test_burst_hydrogen_refresh_ionisation_cut);
  TEST_RUN(test_hydrogen_cap_recheck_growth);

  /* FIRE */
  TEST_RUN(test_fire_burst_budget_independent);
  TEST_RUN(test_fire_burst_reads_host_and_snapshot);
  TEST_RUN(test_fire_burst_wiring_by_channel);
  TEST_RUN(test_fire_burst_wiring_recheck);
  TEST_RUN(test_fire_burst_snapshot_refused);
  TEST_RUN(test_burst_writes_bulge_history_bins);
  TEST_RUN(test_recheck_reaches_history_bins);

  /* CGM routing */
  TEST_RUN(test_cgm_burst_module_channels);
  TEST_RUN(test_cgm_burst_recheck_sites);

  /* Feedback-free-burst targets */
  TEST_RUN(test_ffb_target_merger_continuation);

  /* Print summary and return result */
  TEST_SUMMARY();
  return TEST_RESULT();
}
