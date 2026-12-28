/**
 * @file    sage26rate_starburst_feedback.c
 * @brief   SAGE26's collisional starburst for the disk-instability and merger channels
 *
 * Implements SAGE26's collisional_starburst_recipe through the shared transaction
 * mimic_apply_collisional_starburst (shared/sage_starburst_physics.h), which owns SAGE26's whole
 * sequence: the bursting fraction, the burst gas, the reheating and the ejection from the burst
 * host's own Vvir (fixed-epsilon with FIREmodeOn 0; with FIREmodeOn 1 the FIRE scaling from the
 * host's float Vvir and the redshift of the snapshot being evolved to, the capped loading without a
 * MassLoading write and the energy-based ejection), the bulge history sampling, the
 * star-formation commit, the locked stars into the bulge and the selected channel (the
 * instability channel followed by its incremental bulge radius, BulgeSizeOn 3), the feedback
 * commit to the FoF central, the post-minor-merger instability recheck, and only then the
 * burst's metal yield.
 *
 * Trigger channels:
 *   - process_by_galaxy: the disk instability (UnstableDiskGasFraction > 0, mode 1, the
 *     instability channel), after sage26rate_disk_instability and sage26rate_quasar_mode, as
 *     SAGE26's check_disk_instability calls grow_black_hole and then the burst. It never acts
 *     on a feedback-free-burst row (FFBRegime 1): SAGE26's FFB call runs no disk-instability
 *     check, and the package's sage26rate_disk_instability writes nothing on such a row, so its
 *     UnstableDiskGasFraction keeps its per-snapshot reset value 0;
 *   - process_per_event: the merger event (mode 0), after sage26rate_quasar_mode's merger
 *     black-hole growth, on an FFB target as on any other, its post-merger recheck included
 *     (SAGE26's merger routines do not read FFBRegime).
 *
 * FIREmodeOn is a required parameter, 0 or 1, refused otherwise. This module builds the burst
 * parameter bundle, so it passes FIREmodeOn and the run's redshift table to every burst it runs:
 * the instability's, the merger's and the recheck's. A FIREmodeOn 1 burst whose current
 * snapshot lies outside the redshift table is refused and process() returns -1.
 *
 * CGMrecipeOn is a required parameter too, 0 or 1, refused otherwise; the bundle carries it to
 * every burst's feedback commit and yield, which route to the FoF central's CGM pair with
 * CGMrecipeOn 1 and the CENTRAL's Regime 0 and to its hot pair otherwise, and to the recheck's
 * black-hole growth, whose wind selects the burst HOST's pair by the host's own Regime.
 *
 * The post-minor-merger recheck runs inside the shared transaction when sage26rate_disk_instability
 * is configured (SAGE26's DiskInstabilityOn); its gas branch grows the black hole when the quasar
 * event consumer is configured and AGNrecipe is positive (SAGE26's AGNrecipeOn > 0), with that
 * module's BlackHoleGrowthRate and QuasarModeEfficiency, at the merger's event time, which the
 * resolver carries on the target in MergerEventTime. A merger event whose target holds a negative
 * or non-finite MergerEventTime is refused, as one without a positive source dt is.
 *
 * Every burst samples the bursting galaxy's bulge star-formation history. Each call passes the
 * substep's history bin and SAGE26's dt, the substep interval: the bursting galaxy's own
 * dT / num_substeps for the disk-instability channel (SAGE26's starformation_and_feedback dt),
 * and the merging satellite's, carried in the merger event's value1, for the merger channel and
 * its post-merger instability recheck.
 *
 * Each call also passes SAGE26's old_disk_radius, the disk radius its caller saved, which the
 * instability channel's radius update reads: the instability's burst passes the galaxy's current
 * DiskScaleRadius, as SAGE26's check_disk_instability does; the merger burst passes the target's
 * DiskScaleRadius, which SAGE26 saves before add_galaxies_together. No package writer of
 * DiskScaleRadius runs between that point of the resolver's transaction and this consumer (only
 * sage26rate_set_disk_scale_radius writes it, at pre-timestep), so the target's field read here is
 * the saved value.
 *
 * References:
 *   - Somerville et al. (2001): starburst efficiency scaling
 *   - Cox PhD thesis: starburst efficiency coefficients
 *   - Croton et al. (2006, 2016)
 *
 * Physics from SAGE26 (MIT; Copyright (c) 2019-2026 Semi-Analytic Galaxy Evolution (SAGE)); see
 * models/sage26rate/LICENSE-SAGE26.
 */

#include <math.h>
#include <stdbool.h>

#include "constants.h"
#include "error.h"
#include "globals.h"
#include "module_interface.h"
#include "module_registry.h"
#include "types.h"
#include "shared/sage_agn_physics.h"
#include "shared/sage_agn_recipe.h"
#include "shared/sage_bulge_size_physics.h"
#include "shared/sage_cgm_routing.h"
#include "shared/sage_fire_feedback_physics.h"
#include "shared/sage_h2_physics.h"
#include "shared/sage_sf_feedback_physics.h"
#include "shared/sage_starburst_physics.h"
#include "shared/sage_disk_instability_physics.h"
#include "shared/sage_sfr_history.h"
#include "shared/sage_merger_physics.h"
#include "module_system/generated/event_contracts.h"
#include "shared/time_parity.h"
#include "module_system/parameter_helpers.h"
#include "module_system/physical_constants.h"

// ============================================================================
// MODULE PARAMETERS
// ============================================================================

static double FEEDBACK_REHEATING_EPSILON;
static double FEEDBACK_EJECTION_EFFICIENCY;
static double RECYCLE_FRACTION;
static double YIELD;
static double FRAC_Z_LEAVE_DISK;
static double THRESHOLD_MAJOR_MERGER;
static double POST_MERGER_STAR_FORMING_DISK_FACTOR;
static double POST_MERGER_BLACK_HOLE_GROWTH_RATE;
static double POST_MERGER_QUASAR_MODE_EFFICIENCY;

/* SAGE26's BulgeSizeOn: 0 (off) or 3 (Tonini sizes), the mode of the instability channel's
 * radius update and of the recheck's */
static int BULGE_SIZE_ON;

/* SAGE26's SFprescription: 0 or 1 (BR06), which the burst tests for its hydrogen refresh and the
 * recheck's black-hole growth for its accretion cap; the burst's star-formation and feedback
 * commits clamp the hydrogen under both */
static int SF_PRESCRIPTION;

/* SAGE26's StarburstColdGasOn: 1, every burst uses the cold gas; 0, the H2 burst fuel, is not
 * supported */
static int STARBURST_COLD_GAS_ON;

/* SAGE26's FIREmodeOn: 0 (fixed-epsilon) or 1 (the FIRE budget of every burst), required and
 * checked at init (shared/sage_fire_feedback_physics.h) */
static int FIRE_MODE_ON;

/* SAGE26's CGMrecipeOn (0 hot-gas routing, 1 regime-aware CGM routing), required and checked at
 * init; the bundle carries it to every burst (shared/sage_starburst_physics.h) */
static int CGM_RECIPE_ON;

/* SAGE26's AGNrecipeOn (the package's AGNrecipe, 0 or 2), loaded only when the recheck can grow
 * the black hole (sage26rate_disk_instability and the quasar event consumer both configured) */
static int AGN_RECIPE_ON;

// ============================================================================
// MODULE-LOCAL STATE (the EnergySN and EtaSN parameters, their code values, the recheck switches)
// ============================================================================

static double ENERGY_SN_ERG;
static double ETA_SN_PER_MSUN;
static double ENERGY_SN_CODE;
static double ETA_SN_CODE;
static bool POST_MERGER_DISK_INSTABILITY_RECHECK_ENABLED;
static bool POST_MERGER_QUASAR_FOLLOWUP_ENABLED;

// ============================================================================
// MODULE LIFECYCLE FUNCTIONS
// ============================================================================

int sage26rate_starburst_feedback_init(void) {
  LOAD_PARAM_DOUBLE("FeedbackReheatingEpsilon", FEEDBACK_REHEATING_EPSILON);
  if (mimic_sage_validate_feedback_reheating_epsilon("sage26rate_starburst_feedback",
                                                     FEEDBACK_REHEATING_EPSILON) != 0) {
    return -1;
  }
  LOAD_PARAM_DOUBLE("FeedbackEjectionEfficiency", FEEDBACK_EJECTION_EFFICIENCY);
  if (mimic_sage_validate_feedback_ejection_efficiency("sage26rate_starburst_feedback",
                                                       FEEDBACK_EJECTION_EFFICIENCY) != 0) {
    return -1;
  }
  LOAD_AND_VALIDATE_RANGE_INCLUSIVE("RecycleFraction", RECYCLE_FRACTION, 0.0, 1.0,
                                    "recycle fraction");
  LOAD_AND_VALIDATE_RANGE_INCLUSIVE("Yield", YIELD, 0.0, 1.0, "metal yield");
  LOAD_AND_VALIDATE_RANGE_INCLUSIVE("FracZleaveDisk", FRAC_Z_LEAVE_DISK, 0.0, 1.0,
                                    "frac Z leave disk");
  LOAD_AND_VALIDATE_RANGE_INCLUSIVE("ThresholdMajorMerger", THRESHOLD_MAJOR_MERGER, 0.0, 1.0,
                                    "major merger threshold");
  LOAD_PARAM_INT("BulgeSizeOn", BULGE_SIZE_ON);
  if (mimic_sage_validate_bulge_size_on("sage26rate_starburst_feedback", BULGE_SIZE_ON) != 0) {
    return -1;
  }
  LOAD_PARAM_INT("SFprescription", SF_PRESCRIPTION);
  if (mimic_sage_validate_sf_prescription("sage26rate_starburst_feedback", SF_PRESCRIPTION) != 0) {
    return -1;
  }
  LOAD_PARAM_INT("StarburstColdGasOn", STARBURST_COLD_GAS_ON);
  if (mimic_sage_validate_starburst_cold_gas_on("sage26rate_starburst_feedback",
                                                STARBURST_COLD_GAS_ON) != 0) {
    return -1;
  }
  LOAD_PARAM_DOUBLE("EnergySN", ENERGY_SN_ERG);
  LOAD_PARAM_DOUBLE("EtaSN", ETA_SN_PER_MSUN);
  /* Required, no default: a missing key fails here */
  LOAD_PARAM_INT("FIREmodeOn", FIRE_MODE_ON);
  if (mimic_sage_validate_fire_mode("sage26rate_starburst_feedback", FIRE_MODE_ON) != 0) {
    return -1;
  }
  /* Required, no default: a missing key fails here */
  LOAD_PARAM_INT("CGMrecipeOn", CGM_RECIPE_ON);
  if (mimic_sage_validate_cgm_recipe_on("sage26rate_starburst_feedback", CGM_RECIPE_ON) != 0) {
    return -1;
  }

  /* Dependency checks */

  /* ERROR: process_per_event requires a merger event producer in the same phase */
  if (module_in_substep_phase("sage26rate_starburst_feedback", PROCESSING_MODE_PER_EVENT) &&
      !modules_in_same_substep_phase("sage26rate_starburst_feedback", PROCESSING_MODE_PER_EVENT,
                                     "sage26rate_resolve_mergers_and_disruption",
                                     PROCESSING_MODE_FULL_HALO)) {
    ERROR_LOG("sage26rate_starburst_feedback (process_per_event) requires "
              "sage26rate_resolve_mergers_and_disruption as process_full_halo in the "
              "same substep phase — no merger events will be emitted without it");
    return -1;
  }

  /* WARNING: disk-instability channel requires the trigger writer */
  if (module_in_substep_phase("sage26rate_starburst_feedback", PROCESSING_MODE_BY_GALAXY) &&
      !module_precedes_in_substep_phase("sage26rate_disk_instability", PROCESSING_MODE_BY_GALAXY,
                                        "sage26rate_starburst_feedback",
                                        PROCESSING_MODE_BY_GALAXY)) {
    WARNING_LOG("sage26rate_starburst_feedback: sage26rate_disk_instability does not "
                "precede it in the same substep phase — disk-instability channel "
                "will be silently inactive (UnstableDiskGasFraction always 0)");
  }

  POST_MERGER_DISK_INSTABILITY_RECHECK_ENABLED =
      module_in_substep_phase("sage26rate_disk_instability", PROCESSING_MODE_BY_GALAXY);
  const bool quasar_present =
      module_in_substep_phase("sage26rate_quasar_mode", PROCESSING_MODE_PER_EVENT);

  /* WARNING: without the quasar event consumer the post-merger recheck skips its black-hole
   * growth and wind, which SAGE26 runs before the recheck's burst */
  if (POST_MERGER_DISK_INSTABILITY_RECHECK_ENABLED && !quasar_present) {
    WARNING_LOG("sage26rate_starburst_feedback: sage26rate_disk_instability is configured "
                "but sage26rate_quasar_mode is absent as process_per_event — "
                "post-merger disk instability quasar wind is silently skipped "
                "(SAGE parity loss)");
  }

  if (POST_MERGER_DISK_INSTABILITY_RECHECK_ENABLED) {
    LOAD_AND_VALIDATE_RANGE_INCLUSIVE("StarFormingDiskFactor", POST_MERGER_STAR_FORMING_DISK_FACTOR,
                                      0.0, 10.0, "star forming disk factor");
  } else {
    VERBOSE_LOG("  (StarFormingDiskFactor not loaded: sage26rate_disk_instability"
                " not present as process_by_galaxy)");
  }

  AGN_RECIPE_ON = MIMIC_SAGE_AGN_RECIPE_OFF;
  if (POST_MERGER_DISK_INSTABILITY_RECHECK_ENABLED && quasar_present) {
    LOAD_AND_VALIDATE_RANGE_EXCLUSIVE("BlackHoleGrowthRate", POST_MERGER_BLACK_HOLE_GROWTH_RATE,
                                      0.0, 1.0, "BH growth rate");
    LOAD_AND_VALIDATE_RANGE_INCLUSIVE("QuasarModeEfficiency", POST_MERGER_QUASAR_MODE_EFFICIENCY,
                                      0.0, 1.0, "quasar mode efficiency");
    /* The validator sage26rate_quasar_mode and the radio-mode readers use: one run-file key */
    LOAD_PARAM_INT("AGNrecipe", AGN_RECIPE_ON);
    if (mimic_sage_validate_agn_recipe("sage26rate_starburst_feedback", AGN_RECIPE_ON) != 0) {
      return -1;
    }
  } else if (POST_MERGER_DISK_INSTABILITY_RECHECK_ENABLED) {
    VERBOSE_LOG("  (BlackHoleGrowthRate, QuasarModeEfficiency, AGNrecipe not loaded:"
                " sage26rate_quasar_mode not present as process_per_event)");
  }

  // SAGE26's AGNrecipeOn 0 skips grow_black_hole in the post-minor-merger recheck
  POST_MERGER_QUASAR_FOLLOWUP_ENABLED =
      POST_MERGER_DISK_INSTABILITY_RECHECK_ENABLED && quasar_present && AGN_RECIPE_ON > 0;

  /* SAGE26's EnergySNcode and EtaSNcode, through the derivation and validator
   * sage26rate_calculate_supernova_feedback and sage26rate_ffb_star_formation also use */
  if (mimic_sage_derive_sn_codes("sage26rate_starburst_feedback", ENERGY_SN_ERG, ETA_SN_PER_MSUN,
                                 MimicConfig.UnitEnergy_in_cgs, MimicConfig.UnitMass_in_g,
                                 MimicConfig.Hubble_h, &ENERGY_SN_CODE, &ETA_SN_CODE) != 0) {
    return -1;
  }

  VERBOSE_LOG("SAGE starburst feedback module initialized");
  VERBOSE_LOG("  FeedbackReheatingEpsilon = %.3f", FEEDBACK_REHEATING_EPSILON);
  VERBOSE_LOG("  FeedbackEjectionEfficiency = %.3f", FEEDBACK_EJECTION_EFFICIENCY);
  VERBOSE_LOG("  RecycleFraction = %.3f", RECYCLE_FRACTION);
  VERBOSE_LOG("  Yield = %.4f", YIELD);
  VERBOSE_LOG("  BulgeSizeOn = %d", BULGE_SIZE_ON);
  VERBOSE_LOG("  SFprescription = %d", SF_PRESCRIPTION);
  VERBOSE_LOG("  StarburstColdGasOn = %d", STARBURST_COLD_GAS_ON);
  VERBOSE_LOG("  FIREmodeOn = %d", FIRE_MODE_ON);
  VERBOSE_LOG("  CGMrecipeOn = %d", CGM_RECIPE_ON);
  VERBOSE_LOG("  EnergySN = %.6e, ENERGY_SN_CODE = %.6e", ENERGY_SN_ERG, ENERGY_SN_CODE);
  VERBOSE_LOG("  EtaSN = %.6e, ETA_SN_CODE = %.6e", ETA_SN_PER_MSUN, ETA_SN_CODE);
  VERBOSE_LOG("  post-minor-merger disk instability follow-up = %s",
              POST_MERGER_DISK_INSTABILITY_RECHECK_ENABLED ? "enabled" : "disabled");
  VERBOSE_LOG("  post-minor-merger quasar follow-up = %s",
              POST_MERGER_QUASAR_FOLLOWUP_ENABLED ? "enabled" : "disabled");

  return 0;
}

int sage26rate_starburst_feedback_process(struct ModuleContext *ctx, struct Halo *halos, int ngal) {
  if (ctx == NULL || halos == NULL || ngal <= 0) {
    return 0;
  }

  const struct MimicStarburstParams params = {
      .feedback_reheating_epsilon = FEEDBACK_REHEATING_EPSILON,
      .feedback_ejection_efficiency = FEEDBACK_EJECTION_EFFICIENCY,
      .recycle_fraction = RECYCLE_FRACTION,
      .yield = YIELD,
      .frac_z_leave_disk = FRAC_Z_LEAVE_DISK,
      .threshold_major_merger = THRESHOLD_MAJOR_MERGER,
      .energy_sn_code = ENERGY_SN_CODE,
      .eta_sn_code = ETA_SN_CODE,
      /* The post-minor-merger recheck: SAGE26's DiskInstabilityOn is this run's configuration
       * of sage26rate_disk_instability, and its AGNrecipeOn > 0 that of the quasar event consumer
       * with a positive AGNrecipe */
      .disk_instability_on = POST_MERGER_DISK_INSTABILITY_RECHECK_ENABLED,
      .star_forming_disk_factor = POST_MERGER_STAR_FORMING_DISK_FACTOR,
      .agn_recipe_on = POST_MERGER_QUASAR_FOLLOWUP_ENABLED,
      .black_hole_growth_rate = POST_MERGER_BLACK_HOLE_GROWTH_RATE,
      .quasar_mode_efficiency = POST_MERGER_QUASAR_MODE_EFFICIENCY,
      /* SAGE26's run_params->BulgeSizeOn and Hubble_h */
      .bulge_size = {BULGE_SIZE_ON, ctx->params != NULL ? ctx->params->Hubble_h : 0.0},
      /* SAGE26's run_params->SFprescription */
      .sf_prescription = SF_PRESCRIPTION,
      /* SAGE26's run_params->FIREmodeOn and ZZ, which every burst's FIRE budget reads with the
       * snapshot being evolved to */
      .fire_mode_on = FIRE_MODE_ON,
      .redshift_config = ctx->params,
      /* SAGE26's run_params->CGMrecipeOn, which every burst's feedback and yield and the recheck's
       * wind read */
      .cgm_recipe_on = CGM_RECIPE_ON,
  };

  if (ctx->active_event != NULL) {
    if (ngal != 1) {
      ERROR_LOG("sage26rate_starburst_feedback (process_per_event) expects ngal=1, got %d", ngal);
      return -1;
    }

    struct Halo *event_halo = &halos[0];
    struct GalaxyData *gal = event_halo->galaxy;
    struct Halo *central_halo = ctx->central_galaxy;
    struct GalaxyData *central_gal = NULL;
    const struct ModuleEvent *event = ctx->active_event;

    if (central_halo != NULL) {
      central_gal = central_halo->galaxy;
    }

    if (gal == NULL) {
      return 0;
    }
    /* The core always supplies the FoF central, whose galaxy exists */
    if (central_gal == NULL) {
      ERROR_LOG("No FoF central available for the merger starburst (halo %lld)",
                event_halo->HaloNr);
      return -1;
    }

    /* Subscription routing (see module_info.yaml events.consumes) ensures
     * only merger events reach this module — no event_id check needed. SAGE26 bursts on
     * every merger, a ratio of 0 included. */
    if (event->value1 <= 0.0) {
      ERROR_LOG("Merger event missing valid source dt (value1=%.3e, source=%d, target=%d)",
                event->value1, event->source_index, event->target_index);
      return -1;
    }
    /* The merger's event time, which the resolver writes on the target before each event and the
     * recheck's black-hole growth records */
    const double merger_event_time = gal->MergerEventTime;
    if (!isfinite(merger_event_time) || merger_event_time < 0.0) {
      ERROR_LOG("Merger event without a valid MergerEventTime on its target (MergerEventTime=%.6e, "
                "source=%d, target=%d)",
                merger_event_time, event->source_index, event->target_index);
      return -1;
    }

    /* The bulge history: this substep's bin and SAGE26's merger dt, the satellite's
     * substep interval */
    const int sfr_bin = mimic_sage_sfr_step_bin(ctx->substep_number, ctx->num_substeps);
    if (sfr_bin < 0) {
      ERROR_LOG("Invalid merger SFR history bin (substep %d of %d)", ctx->substep_number,
                ctx->num_substeps);
      return -1;
    }

    /* The package's StarFormationRate diagnostic is a snapshot-averaged rate, so
     * its denominator is the full interval (event_halo->dT), matching the disk SF
     * convention (StarFormationRate += stars / halo->dT). Passing the substep dt
     * (event->value1) here would inflate the burst SFR by STEPS. Masses are
     * unaffected: rate_dt only scales that diagnostic. The outflow is committed
     * undivided by the shared feedback commit, as SAGE26's update_from_feedback
     * does. */
    /* The channel from the target's morphology BEFORE the satellite was added, which the
     * resolver carries with the event in MergerDiskDominated */
    const int burst_to_merger_bulge = mimic_sage_merger_burst_channel(
        event->value0, THRESHOLD_MAJOR_MERGER, gal->MergerDiskDominated);
    /* old_disk_radius is the target's DiskScaleRadius saved before add_galaxies_together, which
     * nothing since has written */
    const double old_disk_radius = gal->DiskScaleRadius;
    /* SAGE26's whole burst transaction, the post-minor-merger instability recheck before
     * the yield included */
    if (mimic_apply_collisional_starburst(
            event->value0, event_halo, central_halo, 0, burst_to_merger_bulge, old_disk_radius,
            event_halo->dT, sfr_bin, event->value1, merger_event_time, ctx, &params, NULL) != 0) {
      ERROR_LOG("Merger starburst refused (source=%d, target=%d)", event->source_index,
                event->target_index);
      return -1;
    }
    DEBUG_LOG("Starburst from merger event (ratio=%.3f, source=%d, target=%d)", event->value0,
              event->source_index, event->target_index);
    return 0;
  }

  if (ngal != 1) {
    ERROR_LOG("sage26rate_starburst_feedback expects ngal=1, got %d", ngal);
    return -1;
  }

  struct Halo *halo = &halos[0];
  struct GalaxyData *gal = halo->galaxy;

  struct Halo *central_halo = NULL;
  struct GalaxyData *central_gal = NULL;
  if (halo->Type == 0) {
    central_halo = halo;
    central_gal = gal;
  } else if (ctx->central_galaxy != NULL) {
    central_halo = ctx->central_galaxy;
    central_gal = central_halo->galaxy;
  }

  if (gal == NULL) {
    return 0;
  }
  /* The core always supplies the FoF central, whose galaxy exists */
  if (central_gal == NULL) {
    ERROR_LOG("No FoF central available for the disk-instability starburst (halo %lld)",
              halo->HaloNr);
    return -1;
  }

  /* The instability's trigger, never positive on an FFB row: SAGE26 runs no instability check
   * after its FFB call, and sage26rate_disk_instability writes nothing on that row, which keeps the
   * per-snapshot reset value 0 */
  if (gal->UnstableDiskGasFraction > 0.0) {
    double disk_dt = 0.0;
    enum MimicObjectTimeStatus dt_status = mimic_object_substep_dt(halo, ctx, &disk_dt);

    if (dt_status == MIMIC_OBJECT_TIME_SKIP_INITIAL) {
      return 0;
    }
    if (dt_status != MIMIC_OBJECT_TIME_OK) {
      ERROR_LOG("Invalid disk-instability dt for halo %lld (SnapNum=%d, dT=%.3e, num_substeps=%d, "
                "status=%s)",
                halo->HaloNr, halo->SnapNum, halo->dT, ctx->num_substeps,
                mimic_object_time_status_str(dt_status));
      return -1;
    }

    /* The bulge history: this substep's bin and SAGE26's dt, the galaxy's substep
     * interval */
    const int sfr_bin = mimic_sage_sfr_step_bin(ctx->substep_number, ctx->num_substeps);
    if (sfr_bin < 0) {
      ERROR_LOG("Invalid disk-instability SFR history bin for halo %lld (substep %d of %d)",
                halo->HaloNr, ctx->substep_number, ctx->num_substeps);
      return -1;
    }

    /* The package's snapshot-averaged StarFormationRate diagnostic uses the full interval
     * (halo->dT), like disk SF; the outflow is committed undivided, and the substep interval
     * disk_dt is the bulge history's denominator. The instability burst is mode 1 into the
     * instability channel, with the current DiskScaleRadius, after the quasar module's growth */
    if (mimic_apply_collisional_starburst(gal->UnstableDiskGasFraction, halo, central_halo, 1, 0,
                                          (double)gal->DiskScaleRadius, halo->dT, sfr_bin, disk_dt,
                                          NAN, ctx, &params, NULL) != 0) {
      ERROR_LOG("Disk-instability starburst refused for halo %lld", halo->HaloNr);
      return -1;
    }
    DEBUG_LOG("Starburst from disk instability (eff=%.3f)", gal->UnstableDiskGasFraction);
  }

  return 0;
}

int sage26rate_starburst_feedback_cleanup(void) {
  POST_MERGER_DISK_INSTABILITY_RECHECK_ENABLED = false;
  POST_MERGER_QUASAR_FOLLOWUP_ENABLED = false;
  POST_MERGER_STAR_FORMING_DISK_FACTOR = 0.0;
  POST_MERGER_BLACK_HOLE_GROWTH_RATE = 0.0;
  POST_MERGER_QUASAR_MODE_EFFICIENCY = 0.0;
  AGN_RECIPE_ON = MIMIC_SAGE_AGN_RECIPE_OFF;
  BULGE_SIZE_ON = MIMIC_SAGE_BULGE_SIZE_OFF;
  FIRE_MODE_ON = MIMIC_SAGE_FIRE_MODE_OFF;
  CGM_RECIPE_ON = MIMIC_SAGE_CGM_RECIPE_OFF;
  VERBOSE_LOG("SAGE starburst feedback module cleaned up");
  return 0;
}
