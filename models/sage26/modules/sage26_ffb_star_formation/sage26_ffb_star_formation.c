/**
 * @file    sage26_ffb_star_formation.c
 * @brief   SAGE26 feedback-free-burst star formation - the whole starformation_ffb transaction
 *          (star formation, history, commit, FFB feedback, commit and yield) for one FFB row
 *
 * For a row whose FFBRegime is 1, forms stars from the whole cold gas at EnhancedSFEfficiency
 * over the disk's dynamical time, then commits them, the FFB FIRE feedback and the metal yield in
 * one by-galaxy call, with no disk instability. Implements SAGE26's starformation_ffb with its
 * compute_sn_feedback_ffb, which replace the ordinary disk chain for such a row:
 *
 *   reff = StarFormingDiskFactor * DiskScaleRadius; tdyn = reff / Vvir or 0
 *   H2gas = 0; the H I block
 *   stars = min(EnhancedSFEfficiency * ColdGas / tdyn * dt, ColdGas), with
 *           SAGE26's NaN, infinity and sign guards
 *   the disk history sampled from these stars and the cold gas
 *   compute_sn_feedback_ffb against the cold gas before the commit: the reheated
 *           mass from the stars, the stars capped at that cold gas, the ejection
 *   metallicity = Z(cold gas); update_from_star_formation(stars, metallicity)
 *   the per-snapshot disk histories from the stars committed and that metallicity
 *   metallicity = Z(cold gas left by the commit)
 *   the reheated mass clamped to the remaining cold gas
 *   update_from_feedback(reheated, ejected, that metallicity)
 *   the yield from the stars committed
 *
 * With EnhancedStarFormationOn 1, init() requires this module immediately before
 * sage26_calculate_star_formation (by galaxy, same substep phase) and sage26_determine_ffb_regime
 * in pre_timestep; with 0 it writes nothing. No transport property is written. SAGE26's
 * SaveFullSFH and SaveFullMH block is always run: after the commit, the stars and their locked
 * metals go into the disk bins of the per-snapshot histories (SFHMassDisk, MHMetalsDisk) at the
 * snapshot being evolved to.
 *
 * The optional FFBMaxMassLoading, an addition to the published model, limits the loading of
 * compute_sn_feedback_ffb: the reheated mass, the ejection formed with it and MassLoading
 * (mimic_sage_limited_ffb_mass_loading in shared/sage_ffb_feedback_physics.h).
 *
 * Reference: Li et al. (2024); Croton et al. (2016)
 *
 * Physics from SAGE26 (MIT; Copyright (c) 2019-2026 Semi-Analytic Galaxy Evolution (SAGE)); see
 * models/sage26/LICENSE-SAGE26.
 */

#include <math.h>
#include <stddef.h>
#include <string.h>

#include "constants.h"
#include "error.h"
#include "globals.h"
#include "module_interface.h"
#include "module_registry.h"
#include "types.h"
#include "module_system/parameter_helpers.h"
#include "module_system/physical_constants.h"
#include "shared/metallicity.h"
#include "shared/sage_cgm_routing.h"
#include "shared/sage_ffb_feedback_physics.h"
#include "shared/sage_ffb_regime.h"
#include "shared/sage_fire_feedback_physics.h"
#include "shared/sage_h2_physics.h"
#include "shared/sage_hi_physics.h"
#include "shared/sage_metal_yield_physics.h"
#include "shared/sage_sf_feedback_physics.h"
#include "shared/sage_sfr_history.h"
#include "shared/time_parity.h"

#include "sage26_ffb_star_formation.h"

// ============================================================================
// MODULE PARAMETERS
// ============================================================================

#define MODULE_NAME "sage26_ffb_star_formation"
#define ORDINARY_SF_NAME "sage26_calculate_star_formation"
#define CLASSIFIER_NAME "sage26_determine_ffb_regime"

/* SAGE26's EnhancedStarFormationOn (0 off, 1 FFB star formation for FFBRegime 1 rows), required and
 * checked at init */
static int ENHANCED_STAR_FORMATION_ON = MIMIC_SAGE_FFB_OFF;

/* SAGE26's EnhancedSFEfficiency, epsilon_FFB, required, finite and within [0, 1] */
static double ENHANCED_SF_EFFICIENCY;

/* The package's FFBMaxMassLoading, optional, finite and above 0: the largest mass loading of a
 * burst. Without the key there is no limit and the value is not read */
static int FFB_MAX_MASS_LOADING_SET = 0;
static double FFB_MAX_MASS_LOADING;

/* The existing keys the transaction reads, each with its existing validation */
static double STAR_FORMING_DISK_FACTOR;
static double RECYCLE_FRACTION;
static int CGM_RECIPE_ON;
static int FIRE_MODE_ON;
static double FEEDBACK_REHEATING_EPSILON;
static double FEEDBACK_EJECTION_EFFICIENCY;
static double YIELD;
static double FRAC_Z_LEAVE_DISK;

/* The EnergySN and EtaSN parameters, and SAGE26's EnergySNcode and EtaSNcode */
static double ENERGY_SN_ERG;
static double ETA_SN_PER_MSUN;
static double energy_sn_code;
static double eta_sn_code;

/* The test observer (sage26_ffb_star_formation.h); inactive in a run */
static Sage26FfbObserver test_observer = NULL;
static void *test_observer_user = NULL;

// ============================================================================
// HELPER FUNCTIONS
// ============================================================================

void sage26_ffb_star_formation_set_test_observer(Sage26FfbObserver observer, void *user) {
  test_observer = observer;
  test_observer_user = user;
}

/**
 * @brief Refuse a placement other than once, by galaxy, in a substep phase
 *
 * SAGE26 calls starformation_ffb from starformation_and_feedback, once per galaxy per substep.
 * An entry in pre_timestep or post_timestep, a second entry, or an entry with
 * another processing mode is refused, naming the module. The check names no substep phase (phase
 * names are run configuration).
 *
 * @return 0 when placed correctly; -1 otherwise
 */
static int check_placement(void) {
  if (module_count_phase_entries(MODULE_NAME, MimicConfig.pre_timestep,
                                 MimicConfig.num_pre_timestep, PROCESSING_MODE_BY_GALAXY,
                                 NULL) > 0) {
    ERROR_LOG("%s is configured in modules.pre_timestep; it must run once per substep in a "
              "substep phase as process_by_galaxy: SAGE26 forms an FFB galaxy's stars in each "
              "substep",
              MODULE_NAME);
    return -1;
  }
  if (module_count_phase_entries(MODULE_NAME, MimicConfig.post_timestep,
                                 MimicConfig.num_post_timestep, PROCESSING_MODE_BY_GALAXY,
                                 NULL) > 0) {
    ERROR_LOG("%s is configured in modules.post_timestep; it must run once per substep in a "
              "substep phase as process_by_galaxy: SAGE26 forms an FFB galaxy's stars in each "
              "substep",
              MODULE_NAME);
    return -1;
  }
  int entries = 0;
  int by_galaxy_entries = 0;
  for (int p = 0; p < MimicConfig.num_substep_phases; p++) {
    const struct ModulePhaseConfig *phase = &MimicConfig.substep_phases[p];
    int matching = 0;
    entries += module_count_phase_entries(MODULE_NAME, phase->modules, phase->num_modules,
                                          PROCESSING_MODE_BY_GALAXY, &matching);
    by_galaxy_entries += matching;
  }
  if (entries != 1 || by_galaxy_entries != 1) {
    ERROR_LOG("%s must be configured exactly once in a substep phase as process_by_galaxy "
              "(found %d substep entries, %d as process_by_galaxy)",
              MODULE_NAME, entries, by_galaxy_entries);
    return -1;
  }
  return 0;
}

/**
 * @brief At EnhancedStarFormationOn 1, refuse a configuration in which the FFB dispatch cannot
 *        take SAGE26's place: the transaction not immediately before
 *        sage26_calculate_star_formation (process_by_galaxy, same substep phase), or no
 *        sage26_determine_ffb_regime in pre_timestep
 *
 * SAGE26 dispatches an FFB row at the start of starformation_and_feedback, before its ordinary
 * chain, whose first step the package's sage26_calculate_star_formation is; and FFBRegime is 1
 * only where the classifier writes it, once per FoF before the substeps. Each refusal names the
 * module that is missing or misplaced.
 * The check names modules and their order, never a substep phase (phase names are run
 * configuration); check_placement() has already found exactly one substep entry, by galaxy.
 *
 * @return 0 when the configuration is complete; -1 otherwise
 */
static int check_dispatch(void) {
  int adjacent = 0;
  for (int p = 0; p < MimicConfig.num_substep_phases; p++) {
    const struct ModulePhaseConfig *phase = &MimicConfig.substep_phases[p];
    for (int i = 0; i < phase->num_modules; i++) {
      const struct PhaseModuleConfig *entry = &phase->modules[i];
      if (entry->module_name == NULL || strcmp(entry->module_name, MODULE_NAME) != 0) {
        continue;
      }
      const struct PhaseModuleConfig *next = (i + 1 < phase->num_modules) ? entry + 1 : NULL;
      adjacent = next != NULL && next->module_name != NULL &&
                 strcmp(next->module_name, ORDINARY_SF_NAME) == 0 &&
                 next->processing_mode == PROCESSING_MODE_BY_GALAXY;
    }
  }
  if (!adjacent) {
    ERROR_LOG("%s must run immediately before %s (process_by_galaxy, in the same substep phase) "
              "with EnhancedStarFormationOn 1: SAGE26 hands an FFB row to starformation_ffb at "
              "the start of starformation_and_feedback, "
              "before its ordinary chain",
              MODULE_NAME, ORDINARY_SF_NAME);
    return -1;
  }
  if (!module_configured_in_phase(CLASSIFIER_NAME, MimicConfig.pre_timestep,
                                  MimicConfig.num_pre_timestep, PROCESSING_MODE_FULL_HALO)) {
    ERROR_LOG("%s requires %s in modules.pre_timestep (process_full_halo) with "
              "EnhancedStarFormationOn 1: without the classifier no row is ever FFBRegime 1 and "
              "the FFB star formation never runs",
              MODULE_NAME, CLASSIFIER_NAME);
    return -1;
  }
  return 0;
}

/**
 * @brief SAGE26's star formation of starformation_ffb from the cold gas
 *
 * @param cold_gas  The float ColdGas after the H I block (unchanged by it)
 * @param vvir      The row's own float Vvir
 * @param reff      The star-forming radius
 * @param tdyn      The dynamical time reff / Vvir, or 0
 * @param dt        The substep interval
 * @param t         Receives the branch flags, strdot and the uncapped stars
 * @return The stars formed (double)
 */
static double ffb_stars(const float cold_gas, const float vvir, const double reff,
                        const double tdyn, const double dt, struct Sage26FfbStarFormationTrace *t) {
  /* SAGE26 forms stars from the cold gas, not H2 */
  const double gas_for_sf = cold_gas;
  double stars;

  /* Stars are 0 if the cold gas, the float Vvir, reff or tdyn is NaN or infinite; then only a
   * positive tdyn and gas form stars */
  t->nonfinite_guard = isnan(cold_gas) || isinf(cold_gas) || isnan(vvir) || isinf(vvir) ||
                       isnan(reff) || isinf(reff) || isnan(tdyn) || isinf(tdyn);
  if (t->nonfinite_guard) {
    stars = 0.0;
  } else if (tdyn > 0.0 && gas_for_sf > 0.0) {
    t->tdyn_gas_positive = 1;
    /* Li et al. (2024) eq. 4 as SAGE26 writes it: epsilon_FFB * M_gas / t_dyn */
    const double strdot = ENHANCED_SF_EFFICIENCY * gas_for_sf / tdyn;
    t->strdot = strdot;

    t->strdot_rejected = isnan(strdot) || isinf(strdot) || strdot < 0.0;
    if (t->strdot_rejected) {
      stars = 0.0;
    } else {
      stars = strdot * dt;
      t->stars_uncapped = stars;
      // The stars are capped at the float cold gas, then rejected if NaN, infinite or negative
      t->stars_cap_binds = stars > cold_gas;
      if (stars > cold_gas) {
        stars = cold_gas;
      }
      t->stars_rejected = isnan(stars) || isinf(stars) || stars < 0.0;
      if (t->stars_rejected) {
        stars = 0.0;
      }
    }
  } else {
    t->tdyn_gas_positive = 0;
    stars = 0.0;
  }
  return stars;
}

/**
 * @brief A trace with every value marked as not formed: NAN for every value, -1 for every flag,
 *        nested locals included (sage26_ffb_star_formation.h)
 */
static void trace_init(struct Sage26FfbStarFormationTrace *t) {
  memset(t, 0, sizeof(*t));
  t->path = SAGE26_FFB_PATH_INITIAL_BOUNDARY;
  t->dt = NAN;
  t->bin = -1;
  t->redshift = NAN;
  t->reff = NAN;
  t->tdyn = NAN;
  t->nonfinite_guard = -1;
  t->tdyn_gas_positive = -1;
  t->strdot = NAN;
  t->strdot_rejected = -1;
  t->stars_uncapped = NAN;
  t->stars_cap_binds = -1;
  t->stars_rejected = -1;
  t->stars_formed = NAN;
  t->metallicity = NAN;
  t->sf_caps = (struct MimicSageHydrogenCapLocals){-1, NAN, -1, -1};

  t->feedback_metallicity = NAN;

  /* compute_sn_feedback_ffb's locals */
  mimic_sage_fire_locals_init(&t->feedback.fire);
  t->feedback.stars_in = NAN;
  t->feedback.stars_cap_binds = -1;
  t->feedback.stars_out = NAN;
  t->feedback.reheated_out = NAN;
  t->feedback.ejection_evaluated = -1;
  t->feedback.ejected_pre_floor = NAN;
  t->feedback.ejected_floored = -1;
  t->feedback.ejected_out = NAN;

  t->reheated_from_budget = NAN;
  t->reheat_clamp_binds = -1;
  t->reheated_to_commit = NAN;
  t->ejected_to_commit = NAN;

  /* update_from_feedback's locals */
  t->commit.reheated_mass_clamped = NAN;
  t->commit.reheated_metallicity = NAN;
  t->commit.ejected_mass_capped = NAN;
  t->commit.metallicity_selected = NAN;
  t->commit.metals_to_eject = NAN;
  t->commit.metals_to_eject_capped = NAN;
  t->commit.selected_gas_at_cap = NAN;
  t->commit.selected_metals_at_cap = NAN;
  t->commit.reservoir_cgm = -1;
  t->commit.reheat_clamp_binds = -1;
  t->commit.reheat_empties = -1;
  t->commit.ejected_cap_binds = -1;
  t->commit.metals_cap_binds = -1;
  t->commit.hydrogen_caps = (struct MimicSageHydrogenCapLocals){-1, NAN, -1, -1};

  t->yield = (struct MimicSageDiskYieldLocals){-1, NAN, NAN, -1};
}

static void observe(const struct Sage26FfbStarFormationTrace *t) {
  if (test_observer != NULL) {
    test_observer(test_observer_user, t);
  }
}

// ============================================================================
// MODULE LIFECYCLE FUNCTIONS
// ============================================================================

int sage26_ffb_star_formation_init(void) {
  /* Required, no default: a missing key fails here */
  LOAD_PARAM_INT("EnhancedStarFormationOn", ENHANCED_STAR_FORMATION_ON);
  if (mimic_sage_validate_enhanced_star_formation_on(MODULE_NAME, ENHANCED_STAR_FORMATION_ON) !=
      0) {
    return -1;
  }
  LOAD_PARAM_DOUBLE("EnhancedSFEfficiency", ENHANCED_SF_EFFICIENCY);
  /* Finite and within [0, 1] (1.0 is the theoretical maximum); a NaN, which the range
   * comparisons alone would let through, is refused too */
  if (!isfinite(ENHANCED_SF_EFFICIENCY) || ENHANCED_SF_EFFICIENCY < 0.0 ||
      ENHANCED_SF_EFFICIENCY > 1.0) {
    ERROR_LOG("%s: EnhancedSFEfficiency = %g is not supported: it must be finite and within "
              "[0, 1] (the FFB star-formation efficiency, read "
              "with EnhancedStarFormationOn 1)",
              MODULE_NAME, ENHANCED_SF_EFFICIENCY);
    return -1;
  }
  /* FFBMaxMassLoading is optional: a run file without it has SAGE26's burst, with no limit */
  FFB_MAX_MASS_LOADING_SET = model_has_param("FFBMaxMassLoading");
  if (FFB_MAX_MASS_LOADING_SET) {
    LOAD_PARAM_DOUBLE("FFBMaxMassLoading", FFB_MAX_MASS_LOADING);
    if (!isfinite(FFB_MAX_MASS_LOADING) || FFB_MAX_MASS_LOADING <= 0.0) {
      ERROR_LOG("%s: FFBMaxMassLoading = %g is not supported: it must be finite and above 0 (the "
                "largest mass loading of a feedback-free burst; leave it out for no limit)",
                MODULE_NAME, FFB_MAX_MASS_LOADING);
      return -1;
    }
    if (ENHANCED_STAR_FORMATION_ON != MIMIC_SAGE_FFB_LI24) {
      ERROR_LOG("%s: FFBMaxMassLoading = %g requires EnhancedStarFormationOn = 1 (without "
                "feedback-free bursts there is no loading to limit), got "
                "EnhancedStarFormationOn = %d",
                MODULE_NAME, FFB_MAX_MASS_LOADING, ENHANCED_STAR_FORMATION_ON);
      return -1;
    }
  }
  LOAD_AND_VALIDATE_RANGE_INCLUSIVE("StarFormingDiskFactor", STAR_FORMING_DISK_FACTOR, 0.0, 10.0,
                                    "star forming disk factor");
  LOAD_AND_VALIDATE_RANGE_INCLUSIVE("RecycleFraction", RECYCLE_FRACTION, 0.0, 1.0,
                                    "recycle fraction");
  LOAD_PARAM_INT("CGMrecipeOn", CGM_RECIPE_ON);
  if (mimic_sage_validate_cgm_recipe_on(MODULE_NAME, CGM_RECIPE_ON) != 0) {
    return -1;
  }
  LOAD_PARAM_INT("FIREmodeOn", FIRE_MODE_ON);
  if (mimic_sage_validate_fire_mode(MODULE_NAME, FIRE_MODE_ON) != 0) {
    return -1;
  }
  /* FFB's fixed-epsilon branch (FIREmodeOn 0) is not supported; refused here */
  if (ENHANCED_STAR_FORMATION_ON != MIMIC_SAGE_FFB_OFF && FIRE_MODE_ON != MIMIC_SAGE_FIRE_MODE_ON) {
    ERROR_LOG("%s: FIREmodeOn = %d is not supported with EnhancedStarFormationOn = %d: the FFB "
              "feedback supports only FIREmodeOn 1; "
              "its fixed-epsilon branch is not supported",
              MODULE_NAME, FIRE_MODE_ON, ENHANCED_STAR_FORMATION_ON);
    return -1;
  }
  LOAD_PARAM_DOUBLE("EnergySN", ENERGY_SN_ERG);
  LOAD_PARAM_DOUBLE("EtaSN", ETA_SN_PER_MSUN);
  LOAD_PARAM_DOUBLE("FeedbackReheatingEpsilon", FEEDBACK_REHEATING_EPSILON);
  if (mimic_sage_validate_feedback_reheating_epsilon(MODULE_NAME, FEEDBACK_REHEATING_EPSILON) !=
      0) {
    return -1;
  }
  LOAD_PARAM_DOUBLE("FeedbackEjectionEfficiency", FEEDBACK_EJECTION_EFFICIENCY);
  if (mimic_sage_validate_feedback_ejection_efficiency(MODULE_NAME, FEEDBACK_EJECTION_EFFICIENCY) !=
      0) {
    return -1;
  }
  LOAD_AND_VALIDATE_RANGE_INCLUSIVE("Yield", YIELD, 0.0, 1.0, "metal yield");
  LOAD_AND_VALIDATE_RANGE_INCLUSIVE("FracZleaveDisk", FRAC_Z_LEAVE_DISK, 0.0, 1.0,
                                    "metal outflow fraction");
  if (check_placement() != 0) {
    return -1;
  }
  /* The cross-module guards apply only when the module acts; at 0 it writes nothing */
  if (ENHANCED_STAR_FORMATION_ON != MIMIC_SAGE_FFB_OFF && check_dispatch() != 0) {
    return -1;
  }

  // SAGE26's EnergySNcode and EtaSNcode, from the EnergySN and EtaSN parameters
  if (mimic_sage_derive_sn_codes(MODULE_NAME, ENERGY_SN_ERG, ETA_SN_PER_MSUN,
                                 MimicConfig.UnitEnergy_in_cgs, MimicConfig.UnitMass_in_g,
                                 MimicConfig.Hubble_h, &energy_sn_code, &eta_sn_code) != 0) {
    return -1;
  }

  VERBOSE_LOG("SAGE FFB star formation module initialized");
  VERBOSE_LOG("  EnhancedStarFormationOn = %d%s", ENHANCED_STAR_FORMATION_ON,
              ENHANCED_STAR_FORMATION_ON == MIMIC_SAGE_FFB_OFF
                  ? " (no FFB star formation: nothing is written)"
                  : " (FFB star formation for FFBRegime 1 rows)");
  VERBOSE_LOG("  EnhancedSFEfficiency = %.4f", ENHANCED_SF_EFFICIENCY);
  if (FFB_MAX_MASS_LOADING_SET) {
    VERBOSE_LOG("  FFBMaxMassLoading = %g", FFB_MAX_MASS_LOADING);
  } else {
    VERBOSE_LOG("  FFBMaxMassLoading not set (no limit on a burst's mass loading)");
  }
  return 0;
}

int sage26_ffb_star_formation_process(struct ModuleContext *ctx, struct Halo *halos, int ngal) {
  if (ngal != 1) {
    ERROR_LOG("process_by_galaxy expects ngal=1, got %d", ngal);
    return -1;
  }

  struct Halo *halo = &halos[0];
  if (halo->galaxy == NULL) {
    return 0;
  }

  /* SAGE26 dispatches to starformation_ffb only with EnhancedStarFormationOn >= 1 and FFBRegime 1;
   * on any other row this module writes nothing */
  if (ENHANCED_STAR_FORMATION_ON == MIMIC_SAGE_FFB_OFF) {
    return 0;
  }
  struct GalaxyData *gal = halo->galaxy;
  if (gal->FFBRegime != 1) {
    return 0;
  }

  struct Sage26FfbStarFormationTrace t;
  trace_init(&t);

  // ========================================================================
  // 1. The substep interval, the history bin and the redshift, checked before any write
  // ========================================================================

  double dt = 0.0;
  const enum MimicObjectTimeStatus dt_status = mimic_object_substep_dt(halo, ctx, &dt);
  if (dt_status == MIMIC_OBJECT_TIME_SKIP_INITIAL) {
    // No positive interval (the core's snapshot-zero birth): the package writes nothing, as its
    // SF, SN and burst modules do; SAGE26 evolves a snapshot-0 galaxy from z = 1000
    observe(&t);
    return 0;
  }
  if (dt_status != MIMIC_OBJECT_TIME_OK) {
    ERROR_LOG("Invalid FFB star formation dt for halo %lld (SnapNum=%d, dT=%.3e, num_substeps=%d, "
              "status=%s)",
              halo->HaloNr, halo->SnapNum, halo->dT, (ctx != NULL) ? ctx->num_substeps : -1,
              mimic_object_time_status_str(dt_status));
    return -1;
  }
  t.dt = dt;

  /* Checked before anything is written: the substep's history bin, and the redshift of the
   * snapshot being evolved to that the FFB feedback reads, refused outside the redshift table */
  t.bin = mimic_sage_sfr_step_bin(ctx->substep_number, ctx->num_substeps);
  if (t.bin < 0) {
    ERROR_LOG("Invalid FFB disk SF history bin for halo %lld (substep %d of %d)", halo->HaloNr,
              ctx->substep_number, ctx->num_substeps);
    return -1;
  }
  if (mimic_sage_fire_snapshot_redshift(ctx->params, ctx->snapshot_number, &t.redshift) != 0) {
    ERROR_LOG("%s: no FFB FIRE scaling for galaxy HaloNr %lld", MODULE_NAME, halo->HaloNr);
    return -1;
  }

  // ========================================================================
  // 2. The dynamical time of the star-forming disk
  // ========================================================================

  // The float Vvir and DiskScaleRadius; reff and tdyn are doubles
  const float vvir = (float)halo->Vvir;
  const double reff = STAR_FORMING_DISK_FACTOR * gal->DiskScaleRadius;
  const double tdyn = (reff > 0.0 && vvir > 0.0) ? reff / vvir : 0.0;
  t.reff = reff;
  t.tdyn = tdyn;

  // ========================================================================
  // 3. H2gas zeroed, then the H I block
  // ========================================================================

  /* FFB bypasses the BR06 law and leaves H2gas 0; the H I block then forms H1gas from the whole
   * cold hydrogen */
  gal->H2gas = 0.0f;
  mimic_sage_calculate_h1gas(gal, ctx->params->Hubble_h);

  // ========================================================================
  // 4. Star formation from the cold gas
  // ========================================================================

  const double stars_formed = ffb_stars(gal->ColdGas, vvir, reff, tdyn, dt, &t);
  t.stars_formed = stars_formed;

  // ========================================================================
  // 5. The disk history, from the stars formed and the cold gas before any commit
  // ========================================================================

  if (mimic_sage_sample_disk_sfr(gal, t.bin, stars_formed, dt) != 0) {
    ERROR_LOG("Invalid FFB disk SF history bin for halo %lld (substep %d of %d)", halo->HaloNr,
              ctx->substep_number, ctx->num_substeps);
    return -1;
  }

  /* With no FoF central (a Mimic-only state: SAGE26 always has one), the transaction has written
   * H2gas, H1gas and the history sample and commits nothing, the convention of
   * sage26_apply_star_formation_supernova (which samples, then returns before its commits) */
  if (ctx->central_galaxy == NULL || ctx->central_galaxy->galaxy == NULL) {
    DEBUG_LOG("No FoF central available for the FFB feedback and yield destination");
    t.path = SAGE26_FFB_PATH_NO_CENTRAL;
    observe(&t);
    return 0;
  }
  struct GalaxyData *central_gal = ctx->central_galaxy->galaxy;

  // ========================================================================
  // 6. The FFB feedback budget against the cold gas before the commit
  // ========================================================================

  /* The budget runs before the star-formation commit, against the cold gas it has not yet
   * depleted, so the stars committed, the supernova masses and the yield all refer to the same
   * burst. ffb_stars has already capped the stars at this cold gas, so, for ColdGas >= 0 (its
   * declared range), the budget's cap of the stars returns them unchanged and the history sample
   * above used the stars committed; a negative ColdGas, for which ffb_stars returns 0, would be
   * capped to that negative value here */
  double stars = stars_formed;
  double reheated_mass = 0.0;
  double ejected_mass = 0.0;
  mimic_sage_ffb_sn_feedback(vvir, t.redshift, gal->ColdGas, FEEDBACK_REHEATING_EPSILON,
                             FEEDBACK_EJECTION_EFFICIENCY, eta_sn_code, energy_sn_code,
                             FFB_MAX_MASS_LOADING_SET ? &FFB_MAX_MASS_LOADING : NULL, &stars,
                             &reheated_mass, &ejected_mass, &gal->MassLoading, &t.feedback);
  t.reheated_from_budget = reheated_mass;

  // ========================================================================
  // 7. The star-formation commit with the pre-commit metallicity
  // ========================================================================

  const double metallicity = mimic_get_metallicity(gal->ColdGas, gal->MetalsColdGas);
  t.metallicity = metallicity;
  mimic_sage_update_from_star_formation(gal, stars, metallicity, RECYCLE_FRACTION, &t.sf_caps);

  /* The per-snapshot DISK histories take the burst's stars, after the commit and with the
   * metallicity from before it, in the bin of the snapshot being evolved to */
  (void)mimic_sage_record_history_stars(gal, MIMIC_SAGE_HISTORY_DISK, ctx->snapshot_number, stars,
                                        metallicity, RECYCLE_FRACTION);

  // ========================================================================
  // 8. The package's StarFormationRate diagnostic (not a SAGE26 output)
  // ========================================================================

  // Accumulate the snapshot-averaged StarFormationRate from the stars committed, as
  // sage26_apply_star_formation_supernova does for the ordinary path
  if (halo->dT > 0.0) {
    gal->StarFormationRate += stars / halo->dT;
  }

  // ========================================================================
  // 9. The feedback's metallicity and the reheated mass, from the cold gas the commit left
  // ========================================================================

  const double feedback_metallicity = mimic_get_metallicity(gal->ColdGas, gal->MetalsColdGas);
  t.feedback_metallicity = feedback_metallicity;

  // Clamped here and again inside update_from_feedback
  t.reheat_clamp_binds = reheated_mass > gal->ColdGas;
  if (reheated_mass > gal->ColdGas) {
    reheated_mass = gal->ColdGas;
  }
  t.reheated_to_commit = reheated_mass;
  t.ejected_to_commit = ejected_mass;

  // ========================================================================
  // 10. The feedback commit to the FoF central's pair
  // ========================================================================

  /* The FoF central (SAGE26's centralgal) receives the feedback, and ITS Regime selects the pair
   * with CGMrecipeOn 1 */
  mimic_sage_update_from_feedback(gal, central_gal, reheated_mass, ejected_mass,
                                  feedback_metallicity, CGM_RECIPE_ON, &t.commit);

  // ========================================================================
  // 11. The yield from the stars committed
  // ========================================================================

  // The Krumholz & Dekel (2011) scale reads the FoF central's float Mvir
  mimic_sage_apply_disk_yield(gal, central_gal, (float)ctx->central_galaxy->Mvir, stars, YIELD,
                              FRAC_Z_LEAVE_DISK, CGM_RECIPE_ON, &t.yield);

  // ========================================================================
  // 12. No disk instability and no transport field
  // ========================================================================

  t.path = SAGE26_FFB_PATH_COMPLETE;
  observe(&t);

  DEBUG_LOG("Type=%d: FFB stars=%.3e, reheated=%.3e, ejected=%.3e", halo->Type, stars,
            reheated_mass, ejected_mass);
  return 0;
}

int sage26_ffb_star_formation_cleanup(void) {
  test_observer = NULL;
  test_observer_user = NULL;
  VERBOSE_LOG("SAGE FFB star formation module cleaned up");
  return 0;
}
