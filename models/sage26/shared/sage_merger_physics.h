/**
 * @file    sage_merger_physics.h
 * @brief   SAGE26's merger transaction pieces on live galaxies
 *
 * The pieces of SAGE26's merger transaction that run outside the black-hole growth and
 * the burst:
 *
 * - mimic_sage_merger_mass_ratio(): the mass ratio from the StellarMass + ColdGas sums;
 * - mimic_sage_merger_target_disk_dominated(): the target's pre-transfer morphology flag,
 *   which selects the burst's bulge channel;
 * - mimic_sage_merger_burst_channel(): that selection, used by the burst's merger-event
 *   consumer (sage26_starburst_feedback);
 * - mimic_sage_add_galaxies_together(): add_galaxies_together, with its hydrogen clamp
 *   (sage_sf_feedback_physics.h), its regime-aware hot-gas routing (sage_cgm_routing.h) and its
 *   satellite disk-star radius update (sage_bulge_size_physics.h);
 * - mimic_sage_make_bulge_from_burst(): make_bulge_from_burst;
 * - mimic_sage_merger_remnant_radius(): calculate_merger_remnant_radius, the remnant radius
 *   BulgeSizeOn 3 assigns;
 * - mimic_sage_reset_bulge_radii(): get_bulge_radius with BulgeSizeOn 0, which zeroes the
 *   three bulge radii;
 * - mimic_sage_disrupt_satellite_to_ics(): disrupt_satellite_to_ICS.
 *
 * sage26_resolve_mergers_and_disruption composes the other six of the first seven (all but the
 * burst channel) into deal_with_galaxy_merger and calls the last from its pass. The struct GALAXY
 * members are float, so a sum of two members rounds in float before any widening, as in SAGE26.
 *
 * Physics from SAGE26 (MIT; Copyright (c) 2019-2026 Semi-Analytic Galaxy Evolution (SAGE)); see
 * models/sage26/LICENSE-SAGE26.
 */

#ifndef MIMIC_SHARED_SAGE_MERGER_PHYSICS_H
#define MIMIC_SHARED_SAGE_MERGER_PHYSICS_H

#include <math.h>
#include <stddef.h>

#include "types.h"
#include "shared/sage_bulge_size_physics.h"
#include "shared/sage_cgm_routing.h"
#include "shared/sage_h2_physics.h"
#include "shared/sage_sf_feedback_physics.h"
#include "shared/sage_sfr_history.h"

/* SAGE26's exponential-disk half-mass factor and Covington et al. (2011) radiative-loss
 * coefficient */
#define MIMIC_SAGE_DISK_HALF_MASS_FRAC 1.68
#define MIMIC_SAGE_COVINGTON11_C_RAD 2.75

/**
 * @brief The locals of one merger remnant-radius calculation, for tests that compare them
 *
 * Each double is SAGE26's local of the same name in calculate_merger_remnant_radius, NAN
 * where the call does not form it; each flag is -1 where the call does not evaluate it.
 * R1_progenitor and R2_progenitor are R1 and R2 before the zero-radius fallbacks; R1 and R2 are
 * the values after them.
 */
struct MimicSageRemnantLocals {
  double M1;                /**< g1's float StellarMass + ColdGas, widened */
  double M2;                /**< g2's float StellarMass + ColdGas, widened */
  double M_tot;             /**< M1 + M2 */
  double R1_disk_half;      /**< 1.68 * g1's DiskScaleRadius */
  double R1_bulge_half;     /**< g1's float BulgeRadius, widened */
  double M1_disk;           /**< g1's float ColdGas + (StellarMass - BulgeMass), widened */
  double M1_bulge;          /**< g1's float BulgeMass, widened */
  double R1_progenitor;     /**< g1's mass-weighted half-mass radius, or 0.0 */
  double R2_disk_half;      /**< 1.68 * g2's DiskScaleRadius */
  double R2_bulge_half;     /**< g2's float BulgeRadius, widened */
  double M2_disk;           /**< g2's float ColdGas + (StellarMass - BulgeMass), widened */
  double M2_bulge;          /**< g2's float BulgeMass, widened */
  double R2_progenitor;     /**< g2's mass-weighted half-mass radius, or 0.0 */
  double R1;                /**< R1 after the fallbacks */
  double R2;                /**< R2 after the fallbacks */
  double E_init;            /**< M1 * M1 / R1 + M2 * M2 / R2 */
  double E_orb;             /**< M1 * M2 / (R1 + R2) */
  double f_gas;             /**< the float g1.ColdGas + g2.ColdGas, widened, over M_tot */
  double E_rad;             /**< 2.75 * E_init * f_gas */
  double E_final;           /**< E_init + E_orb + E_rad */
  double new_merger_radius; /**< the value returned */
  int total_nonpositive;    /**< M_tot <= 0.0: returns 0 */
  int g1_mass_positive;     /**< g1's float StellarMass + ColdGas > 0 */
  int g2_mass_positive;     /**< g2's float StellarMass + ColdGas > 0 */
  int r1_fallback;          /**< R1 <= 0.0: R1 takes R2 */
  int r2_fallback;          /**< R2 <= 0.0: R2 takes R1 */
  int both_radii_zero;      /**< R1 <= 0.0 after both fallbacks: returns 0 */
  int energy_nonpositive;   /**< E_final <= 0.0: the mass-weighted fallback */
};

/** @brief Mark every value of a remnant locals record as not formed */
static inline void mimic_sage_remnant_locals_reset(struct MimicSageRemnantLocals *locals) {
  if (locals == NULL) {
    return;
  }
  double *const values[] = {&locals->M1,
                            &locals->M2,
                            &locals->M_tot,
                            &locals->R1_disk_half,
                            &locals->R1_bulge_half,
                            &locals->M1_disk,
                            &locals->M1_bulge,
                            &locals->R1_progenitor,
                            &locals->R2_disk_half,
                            &locals->R2_bulge_half,
                            &locals->M2_disk,
                            &locals->M2_bulge,
                            &locals->R2_progenitor,
                            &locals->R1,
                            &locals->R2,
                            &locals->E_init,
                            &locals->E_orb,
                            &locals->f_gas,
                            &locals->E_rad,
                            &locals->E_final,
                            &locals->new_merger_radius};
  for (size_t k = 0; k < sizeof(values) / sizeof(values[0]); k++) {
    *values[k] = NAN;
  }
  locals->total_nonpositive = -1;
  locals->g1_mass_positive = -1;
  locals->g2_mass_positive = -1;
  locals->r1_fallback = -1;
  locals->r2_fallback = -1;
  locals->both_radii_zero = -1;
  locals->energy_nonpositive = -1;
}

/**
 * @brief The values and branch flags of one merger's own arithmetic, for tests
 *
 * A double is NAN and a flag -1 where the path does not form it.
 */
struct MimicSageMergerLocals {
  double mi;                /**< smaller float baryon sum, widened */
  double ma;                /**< larger float baryon sum, widened */
  double mass_ratio;        /**< mi / ma, or the fallback */
  int mass_ratio_path;      /**< 0 mi / ma, 1 the ma <= 0 < mi branch, 2 both zero */
  double central_disk_mass; /**< the target's float disk mass before the addition */
  int is_disk_dominated;    /**< central_disk_mass > 0.5 * StellarMass */
  int major_merger;         /**< mass_ratio > ThresholdMajorMerger */
  double old_disk_radius;   /**< the target's float DiskScaleRadius before the addition */
  /** BulgeSizeOn 3 only: the remnant radius's locals; all absent in mode 0, where the
   *  radius is not formed (get_bulge_radius zeroes every radius after it) */
  struct MimicSageRemnantLocals remnant;
};

/**
 * @brief The values and branch flags of one add_galaxies_together call, for tests
 *
 * A double is NAN and a flag -1 where the path does not form it.
 */
struct MimicSageAddLocals {
  double satellite_disk_mass;   /**< float StellarMass - BulgeMass of the satellite */
  double disk_mass_post;        /**< the target's float disk mass after the addition */
  double disk_fraction_post;    /**< the target's disk fraction after the addition */
  int satellite_disk_positive;  /**< satellite_disk_mass > 0.0 */
  int disk_fraction_above_half; /**< disk_fraction_post > 0.5 */
  int satellite_ics_positive;   /**< satellite ICS > 0.0 */
  int hot_to_cgm;               /**< CGMrecipeOn 1 only: 1 if the satellite's hot and CGM gas
                                     went to the target's CGM pair (target Regime 0), 0 if to
                                     its hot pair; -1 with CGMrecipeOn 0 */
  struct MimicSageHydrogenCapLocals hydrogen_caps; /**< the clamp after the phases are added;
                                                        tracks_h2 is its guard */
};

/** @brief Mark every value of a merger locals record as not formed */
static inline void mimic_sage_merger_locals_reset(struct MimicSageMergerLocals *locals) {
  if (locals == NULL) {
    return;
  }
  locals->mi = NAN;
  locals->ma = NAN;
  locals->mass_ratio = NAN;
  locals->mass_ratio_path = -1;
  locals->central_disk_mass = NAN;
  locals->is_disk_dominated = -1;
  locals->major_merger = -1;
  locals->old_disk_radius = NAN;
  mimic_sage_remnant_locals_reset(&locals->remnant);
}

/** @brief Mark every value of an add_galaxies_together locals record as not formed */
static inline void mimic_sage_add_locals_reset(struct MimicSageAddLocals *locals) {
  if (locals == NULL) {
    return;
  }
  locals->satellite_disk_mass = NAN;
  locals->disk_mass_post = NAN;
  locals->disk_fraction_post = NAN;
  locals->satellite_disk_positive = -1;
  locals->disk_fraction_above_half = -1;
  locals->satellite_ics_positive = -1;
  locals->hot_to_cgm = -1;
  locals->hydrogen_caps.tracks_h2 = -1;
  locals->hydrogen_caps.max_h = NAN;
  locals->hydrogen_caps.h2_cap_binds = -1;
  locals->hydrogen_caps.h1_cap_binds = -1;
}

/**
 * @brief SAGE26's merger mass ratio, from deal_with_galaxy_merger
 *
 *   if(p.StellarMass + p.ColdGas < t.StellarMass + t.ColdGas) { mi = p..; ma = t..; }
 *   else { mi = t..; ma = p..; }
 *   if(ma > 0) ratio = mi / ma; else if(mi > 0) ratio = 1.0; else ratio = 0.0;
 *
 * The sums are float (two float members), compared in float and only then widened into
 * the double locals mi and ma. Both sums zero gives 0, not 1.
 *
 * @param satellite  The merging satellite (SAGE26's p), before the addition
 * @param target     The merger target (merger_centralgal), before the addition
 * @param locals     Optional: receives mi, ma, the ratio and its path
 * @return The mass ratio
 */
static inline double mimic_sage_merger_mass_ratio(const struct GalaxyData *satellite,
                                                  const struct GalaxyData *target,
                                                  struct MimicSageMergerLocals *locals) {
  double mi, ma, mass_ratio;
  int path;

  // SAGE parity: float sums, compared in float, widened on assignment
  if (satellite->StellarMass + satellite->ColdGas < target->StellarMass + target->ColdGas) {
    mi = satellite->StellarMass + satellite->ColdGas;
    ma = target->StellarMass + target->ColdGas;
  } else {
    mi = target->StellarMass + target->ColdGas;
    ma = satellite->StellarMass + satellite->ColdGas;
  }

  // SAGE parity: both sums zero gives a ratio of 0
  if (ma > 0) {
    mass_ratio = mi / ma;
    path = 0;
  } else if (mi > 0) {
    mass_ratio = 1.0;
    path = 1;
  } else {
    mass_ratio = 0.0;
    path = 2;
  }

  if (locals != NULL) {
    locals->mi = mi;
    locals->ma = ma;
    locals->mass_ratio = mass_ratio;
    locals->mass_ratio_path = path;
  }
  return mass_ratio;
}

/**
 * @brief The target's morphology before the satellite is added
 *
 *   double central_disk_mass = t.StellarMass - t.BulgeMass;
 *   int is_disk_dominated = (central_disk_mass > 0.5 * t.StellarMass);
 *
 * Read once, before add_galaxies_together; the burst's channel uses this value, never a
 * re-read after the transfer.
 *
 * @return 1 if the target is disk-dominated, else 0
 */
static inline int mimic_sage_merger_target_disk_dominated(const struct GalaxyData *target,
                                                          struct MimicSageMergerLocals *locals) {
  const double central_disk_mass = target->StellarMass - target->BulgeMass;
  const int is_disk_dominated = (central_disk_mass > 0.5 * target->StellarMass);
  if (locals != NULL) {
    locals->central_disk_mass = central_disk_mass;
    locals->is_disk_dominated = is_disk_dominated;
  }
  return is_disk_dominated;
}

/**
 * @brief The bulge channel of a merger burst, as deal_with_galaxy_merger selects it
 *
 * A major merger (ratio strictly above the threshold) credits the merger channel; a
 * minor one the instability channel onto a disk-dominated target and the merger
 * channel onto a spheroid-dominated one.
 *
 * @return 1 for MergerBulgeMass, 0 for InstabilityBulgeMass
 */
static inline int mimic_sage_merger_burst_channel(const double mass_ratio,
                                                  const double threshold_major_merger,
                                                  const int is_disk_dominated) {
  if (mass_ratio > threshold_major_merger) {
    return 1;
  }
  return is_disk_dominated ? 0 : 1;
}

/**
 * @brief SAGE26's add_galaxies_together
 *
 * Adds the satellite's reservoirs to the target: cold gas with its metals; the satellite's H2gas
 * and H1gas, after which a prescription that tracks H2 fits the sums into the hydrogen of the
 * merged cold gas (mimic_sage_clamp_phases_to_hydrogen); stars with their metals; the hot-phase
 * gas; ejected gas with its metals; the ICS, booking a positive satellite ICS and its
 * deposit-time accumulator as accreted and clearing the satellite's ICS history; the black hole;
 * the satellite's stars and stellar metals into the bulge, its two bulge channels into the
 * target's, and its remaining disk stars into the instability channel if the target's
 * post-addition disk fraction exceeds 0.5, the instability channel then updating the target's
 * instability-bulge radius from its own disk radius (a no-op in BulgeSizeOn 0), else the merger
 * channel; each bin of the satellite's disk and bulge SFR step histories into the target's
 * bulge step histories; and each bin of the satellite's per-snapshot disk and bulge histories
 * (SFHMassDisk + SFHMassBulge, MHMetalsDisk + MHMetalsBulge) into the target's bulge bins
 * (mimic_sage_add_satellite_histories, shared/sage_sfr_history.h). The satellite's other
 * reservoirs and its histories are left as they are, as in SAGE26, and its component radii are not
 * averaged into the target's.
 *
 * The hot-phase gas: with CGMrecipeOn 1 the satellite's HotGas and CGMgas, with their metals, both
 * go to the reservoir of the TARGET's regime, its CGM pair for Regime 0 and its hot pair
 * otherwise, as infall and stripping route by regime; with CGMrecipeOn 0 hot goes to hot and CGM
 * to CGM.
 *
 * SAGE26's SaveFullSFH and SaveFullMH transfers are always run: the package always carries the
 * per-snapshot histories.
 *
 * @param target           SAGE26's t
 * @param satellite        SAGE26's p
 * @param sizes            The bulge-size configuration (BulgeSizeOn, Hubble_h)
 * @param sf_prescription  SFprescription (0 or 1), which selects the hydrogen clamp
 * @param cgm_recipe_on    CGMrecipeOn (0 or 1), which with the target's Regime routes the hot-phase
 *                         gas
 * @param locals           Optional: receives the satellite-disk values and flags, the hot-phase
 *                         routing and the clamp's locals
 */
static inline void
mimic_sage_add_galaxies_together(struct GalaxyData *target, struct GalaxyData *satellite,
                                 const struct MimicSageBulgeSize *sizes, const int sf_prescription,
                                 const int cgm_recipe_on, struct MimicSageAddLocals *locals) {
  mimic_sage_add_locals_reset(locals);

  target->ColdGas += satellite->ColdGas;
  target->MetalsColdGas += satellite->MetalsColdGas;

  /* The satellite's gas keeps its phases; the sums are fitted into the merged cold gas's
   * hydrogen */
  target->H2gas += satellite->H2gas;
  target->H1gas += satellite->H1gas;
  struct MimicSageHydrogenCapLocals hydrogen_caps = {0, NAN, -1, -1};
  hydrogen_caps.tracks_h2 = mimic_sage_sf_prescription_tracks_h2(sf_prescription);
  if (hydrogen_caps.tracks_h2) {
    mimic_sage_clamp_phases_to_hydrogen(target, &hydrogen_caps);
  }

  target->StellarMass += satellite->StellarMass;
  target->MetalsStellarMass += satellite->MetalsStellarMass;

  int hot_to_cgm = -1;
  if (cgm_recipe_on == MIMIC_SAGE_CGM_RECIPE_ON) {
    /* The satellite's hot-phase gas, in HotGas or CGMgas, joins the reservoir of the target's
     * regime. SAGE parity: each pair's two float members are summed in float before the add */
    hot_to_cgm = mimic_sage_cgm_reservoir_selected(cgm_recipe_on, target->Regime);
    float *const gas = hot_to_cgm ? &target->CGMgas : &target->HotGas;
    float *const metals = hot_to_cgm ? &target->MetalsCGMgas : &target->MetalsHotGas;
    *gas += satellite->HotGas + satellite->CGMgas;
    *metals += satellite->MetalsHotGas + satellite->MetalsCGMgas;
  } else {
    // CGMrecipeOn 0: hot to hot and CGM to CGM
    target->HotGas += satellite->HotGas;
    target->MetalsHotGas += satellite->MetalsHotGas;
    target->CGMgas += satellite->CGMgas;
    target->MetalsCGMgas += satellite->MetalsCGMgas;
  }

  target->EjectedGas += satellite->EjectedGas;
  target->MetalsEjectedGas += satellite->MetalsEjectedGas;

  // SAGE parity: a positive satellite ICS enters as accreted, with its accumulator
  const int satellite_ics_positive = satellite->ICS > 0.0;
  if (satellite_ics_positive) {
    target->ICS_accrete += satellite->ICS;
    target->ICS_sum_mt += satellite->ICS_sum_mt;
  }

  target->ICS += satellite->ICS;
  target->MetalsICS += satellite->MetalsICS;

  // SAGE parity: the satellite's ICS history is cleared, nothing else of it
  satellite->ICS_disrupt = satellite->ICS_accrete = satellite->ICS_sum_mt = 0.0f;

  target->BlackHoleMass += satellite->BlackHoleMass;

  // The satellite's stars go to the bulge, its two channels to the target's
  target->BulgeMass += satellite->StellarMass;
  target->MetalsBulgeMass += satellite->MetalsStellarMass;

  target->InstabilityBulgeMass += satellite->InstabilityBulgeMass;
  target->MergerBulgeMass += satellite->MergerBulgeMass;

  /* SAGE parity: the satellite's float disk mass is classified by the target's disk
   * fraction after the addition; only the instability branch updates the target's radius */
  const double satellite_disk_mass = satellite->StellarMass - satellite->BulgeMass;
  const int satellite_disk_positive = satellite_disk_mass > 0.0;
  double disk_mass = NAN;
  double disk_fraction = NAN;
  int disk_fraction_above_half = -1;

  if (satellite_disk_positive) {
    disk_mass = target->StellarMass - target->BulgeMass;
    disk_fraction = (target->StellarMass > 0.0) ? disk_mass / target->StellarMass : 0.0;
    disk_fraction_above_half = disk_fraction > 0.5;

    if (disk_fraction_above_half) {
      target->InstabilityBulgeMass += satellite_disk_mass;
      const double old_disk_radius = target->DiskScaleRadius;
      mimic_sage_update_instability_bulge_radius(target, satellite_disk_mass, old_disk_radius,
                                                 sizes, NULL);
    } else {
      target->MergerBulgeMass += satellite_disk_mass;
    }
  }

  // SAGE parity: every bin of both satellite histories into the target's bulge
  for (int bin = 0; bin < MIMIC_SAGE_SFR_STEPS; bin++) {
    *mimic_sage_sfr_history(target, MIMIC_SFR_HISTORY_BULGE, bin) +=
        *mimic_sage_sfr_history(satellite, MIMIC_SFR_HISTORY_DISK, bin) +
        *mimic_sage_sfr_history(satellite, MIMIC_SFR_HISTORY_BULGE, bin);
    *mimic_sage_sfr_history(target, MIMIC_SFR_HISTORY_BULGE_COLD_GAS, bin) +=
        *mimic_sage_sfr_history(satellite, MIMIC_SFR_HISTORY_DISK_COLD_GAS, bin) +
        *mimic_sage_sfr_history(satellite, MIMIC_SFR_HISTORY_BULGE_COLD_GAS, bin);
    *mimic_sage_sfr_history(target, MIMIC_SFR_HISTORY_BULGE_COLD_GAS_METALS, bin) +=
        *mimic_sage_sfr_history(satellite, MIMIC_SFR_HISTORY_DISK_COLD_GAS_METALS, bin) +
        *mimic_sage_sfr_history(satellite, MIMIC_SFR_HISTORY_BULGE_COLD_GAS_METALS, bin);
  }

  // SAGE parity: every per-snapshot bin of both satellite histories into the target's bulge bins
  (void)mimic_sage_add_satellite_histories(target, satellite);

  if (locals != NULL) {
    locals->satellite_disk_mass = satellite_disk_mass;
    locals->disk_mass_post = disk_mass;
    locals->disk_fraction_post = disk_fraction;
    locals->satellite_disk_positive = satellite_disk_positive;
    locals->disk_fraction_above_half = disk_fraction_above_half;
    locals->satellite_ics_positive = satellite_ics_positive;
    locals->hot_to_cgm = hot_to_cgm;
    locals->hydrogen_caps = hydrogen_caps;
  }
}

/**
 * @brief SAGE26's make_bulge_from_burst
 *
 * After a major merger the whole stellar mass is a merger-built bulge: BulgeMass and
 * MergerBulgeMass take the final StellarMass, InstabilityBulgeMass is zeroed, the bulge
 * metals take the stellar metals, and each bin of the disk SFR step histories is added into the
 * bulge step histories and then zeroed. The per-snapshot histories are not touched here: the
 * caller moves the whole disk history to the bulge just before
 * (mimic_sage_move_disk_histories_to_bulge with fraction 1), as deal_with_galaxy_merger does.
 */
static inline void mimic_sage_make_bulge_from_burst(struct GalaxyData *gal) {
  gal->BulgeMass = gal->StellarMass;
  gal->MergerBulgeMass = gal->StellarMass;
  gal->InstabilityBulgeMass = 0.0f;
  gal->MetalsBulgeMass = gal->MetalsStellarMass;

  for (int bin = 0; bin < MIMIC_SAGE_SFR_STEPS; bin++) {
    *mimic_sage_sfr_history(gal, MIMIC_SFR_HISTORY_BULGE, bin) +=
        *mimic_sage_sfr_history(gal, MIMIC_SFR_HISTORY_DISK, bin);
    *mimic_sage_sfr_history(gal, MIMIC_SFR_HISTORY_BULGE_COLD_GAS, bin) +=
        *mimic_sage_sfr_history(gal, MIMIC_SFR_HISTORY_DISK_COLD_GAS, bin);
    *mimic_sage_sfr_history(gal, MIMIC_SFR_HISTORY_BULGE_COLD_GAS_METALS, bin) +=
        *mimic_sage_sfr_history(gal, MIMIC_SFR_HISTORY_DISK_COLD_GAS_METALS, bin);
    *mimic_sage_sfr_history(gal, MIMIC_SFR_HISTORY_DISK, bin) = 0.0f;
    *mimic_sage_sfr_history(gal, MIMIC_SFR_HISTORY_DISK_COLD_GAS, bin) = 0.0f;
    *mimic_sage_sfr_history(gal, MIMIC_SFR_HISTORY_DISK_COLD_GAS_METALS, bin) = 0.0f;
  }
}

/**
 * @brief The values and branch flags of one disrupt_satellite_to_ICS call, for tests
 */
struct MimicSageDisruptLocals {
  double total_gas;           /**< float ColdGas + HotGas + CGMgas, widened */
  double total_metals_gas;    /**< the same sum of their metals */
  int reservoir_cgm;          /**< 1 if the target's CGM pair received them */
  int disrupt_stars_positive; /**< satellite StellarMass > 0.0 */
  int disrupt_ics_positive;   /**< satellite ICS > 0.0 */
};

/**
 * @brief SAGE26's disrupt_satellite_to_ICS
 *
 * The satellite's cold, hot and CGM gas and their metals, each summed in float, go to the
 * target's selected pair through SAGE26's add_gas_to_hot_reservoir (sage_cgm_routing.h): its CGM
 * pair with CGMrecipeOn 1 and the target's own Regime 0, its hot pair otherwise. The target is
 * the pass's merger_centralgal: for an orphan that is its subhalo's central, not necessarily the
 * FoF central. The satellite's ejected gas and existing ICS are transferred, and its stars and
 * stellar metals added to the target's ICS. Positive stars are booked as disrupted with
 * StellarMass * time into ICS_sum_mt; the black hole is transferred; a positive existing ICS is
 * booked as accreted with its deposit-time accumulator. Then exactly SAGE26's fields of the
 * satellite are zeroed; the two bulge channels, the radii, H1gas, H2gas,
 * QuasarModeBHaccretionMass, the outflow rate, the timestamps and the histories (the SFR step
 * bins and the per-snapshot SFHMass and MHMetals bins) are not, and no history goes to the target.
 * The caller marks the satellite merged (SAGE26's mergeType 4).
 *
 * @param target         SAGE26's centralgal (the pass's merger_centralgal), whose Regime selects
 *                       the pair
 * @param satellite      SAGE26's gal
 * @param time           The event time, a lookback time in code units
 * @param cgm_recipe_on  CGMrecipeOn (0 or 1)
 * @param locals         Optional: receives the gas sums, the selection and the two flags
 */
static inline void mimic_sage_disrupt_satellite_to_ics(struct GalaxyData *target,
                                                       struct GalaxyData *satellite,
                                                       const double time, const int cgm_recipe_on,
                                                       struct MimicSageDisruptLocals *locals) {
  // SAGE parity: float sums of three float members, widened on assignment
  const double total_gas = satellite->ColdGas + satellite->HotGas + satellite->CGMgas;
  const double total_metals_gas =
      satellite->MetalsColdGas + satellite->MetalsHotGas + satellite->MetalsCGMgas;

  /* SAGE parity: add_gas_to_hot_reservoir on the passed target, whose own Regime selects its CGM
   * or hot pair; each double sum added to the selected float field */
  const int reservoir_cgm = mimic_sage_cgm_reservoir_selected(cgm_recipe_on, target->Regime);
  mimic_sage_add_gas_to_hot_reservoir(target, cgm_recipe_on, total_gas, total_metals_gas);

  target->EjectedGas += satellite->EjectedGas;
  target->MetalsEjectedGas += satellite->MetalsEjectedGas;

  target->ICS += satellite->ICS;
  target->MetalsICS += satellite->MetalsICS;

  target->ICS += satellite->StellarMass;
  target->MetalsICS += satellite->MetalsStellarMass;

  // SAGE parity: disrupted stars are deposited at the event time; the accumulator update
  // is one fma, as SAGE26 evaluates it
  const int stars_positive = satellite->StellarMass > 0.0;
  if (stars_positive) {
    target->ICS_disrupt += satellite->StellarMass;
    target->ICS_sum_mt =
        (float)fma((double)satellite->StellarMass, time, (double)target->ICS_sum_mt);
  }

  // SAGE parity: the black hole is transferred, not lost
  target->BlackHoleMass += satellite->BlackHoleMass;

  // SAGE parity: a positive existing ICS is accreted with its accumulator
  const int ics_positive = satellite->ICS > 0.0;
  if (ics_positive) {
    target->ICS_accrete += satellite->ICS;
    target->ICS_sum_mt += satellite->ICS_sum_mt;
  }

  // SAGE parity: exactly SAGE26's cleared fields, no others
  satellite->ColdGas = satellite->MetalsColdGas = 0.0f;
  satellite->HotGas = satellite->MetalsHotGas = 0.0f;
  satellite->CGMgas = satellite->MetalsCGMgas = 0.0f;
  satellite->EjectedGas = satellite->MetalsEjectedGas = 0.0f;
  satellite->ICS = satellite->MetalsICS = 0.0f;
  satellite->ICS_disrupt = satellite->ICS_accrete = 0.0f;
  satellite->ICS_sum_mt = 0.0f;
  satellite->StellarMass = satellite->MetalsStellarMass = 0.0f;
  satellite->BulgeMass = satellite->MetalsBulgeMass = 0.0f;
  satellite->BlackHoleMass = 0.0f;

  if (locals != NULL) {
    locals->total_gas = total_gas;
    locals->total_metals_gas = total_metals_gas;
    locals->reservoir_cgm = reservoir_cgm;
    locals->disrupt_stars_positive = stars_positive;
    locals->disrupt_ics_positive = ics_positive;
  }
}

/**
 * @brief SAGE26's merger remnant radius by energy conservation
 *        (calculate_merger_remnant_radius)
 *
 * Follows the routine's code, not its introductory comment's formula. Each
 * progenitor's mass is its float StellarMass + ColdGas, widened; its radius is the
 * disk-and-bulge mass-weighted half-mass radius (1.68 times DiskScaleRadius for the disk, the
 * stored BulgeRadius for the bulge) when that float sum is positive, else 0; a non-positive
 * radius takes the other progenitor's, in that order, and two non-positive radii give 0. The
 * self-binding, orbital and radiative energies (Covington et al. 2011) are doubles; a
 * non-positive total energy falls back to the mass-weighted average of the two radii,
 * otherwise the remnant radius is M_tot^2 / E_final.
 *
 * The progenitor sums, M_disk = ColdGas + (StellarMass - BulgeMass) and the gas sum of f_gas
 * are float before widening, as in SAGE26.
 *
 * In deal_with_galaxy_merger g1 is the target and g2 the satellite, both before
 * add_galaxies_together: the target's stored BulgeRadius and DiskScaleRadius as the merger finds
 * them, so each progenitor's mass is counted once.
 *
 * @param g1      SAGE26's g1 (the merger target)
 * @param g2      SAGE26's g2 (the satellite)
 * @param locals  Optional (NULL in production): receives SAGE26's locals
 * @return The remnant radius (code length units), 0.0 on the two early returns
 */
static inline double mimic_sage_merger_remnant_radius(const struct GalaxyData *g1,
                                                      const struct GalaxyData *g2,
                                                      struct MimicSageRemnantLocals *locals) {
  mimic_sage_remnant_locals_reset(locals);

  // SAGE parity: float sums of two float members, widened on assignment
  const double M1 = g1->StellarMass + g1->ColdGas;
  const double M2 = g2->StellarMass + g2->ColdGas;
  const double M_tot = M1 + M2;
  const int total_nonpositive = M_tot <= 0.0;
  if (locals != NULL) {
    locals->M1 = M1;
    locals->M2 = M2;
    locals->M_tot = M_tot;
    locals->total_nonpositive = total_nonpositive;
  }
  if (total_nonpositive) {
    if (locals != NULL) {
      locals->new_merger_radius = 0.0;
    }
    return 0.0;
  }

  /* SAGE parity: each progenitor's radius is formed only when its float stellar-plus-cold sum
   * is positive; the weighted sum is one fma, as SAGE26 evaluates it */
  const double R1_disk_half = MIMIC_SAGE_DISK_HALF_MASS_FRAC * g1->DiskScaleRadius;
  const double R1_bulge_half = g1->BulgeRadius;
  double R1 = 0.0;
  const int g1_mass_positive = g1->StellarMass + g1->ColdGas > 0;
  if (g1_mass_positive) {
    const double M1_disk = g1->ColdGas + (g1->StellarMass - g1->BulgeMass);
    const double M1_bulge = g1->BulgeMass;
    R1 = fma(M1_disk, R1_disk_half, M1_bulge * R1_bulge_half) / M1;
    if (locals != NULL) {
      locals->M1_disk = M1_disk;
      locals->M1_bulge = M1_bulge;
    }
  }

  const double R2_disk_half = MIMIC_SAGE_DISK_HALF_MASS_FRAC * g2->DiskScaleRadius;
  const double R2_bulge_half = g2->BulgeRadius;
  double R2 = 0.0;
  const int g2_mass_positive = g2->StellarMass + g2->ColdGas > 0;
  if (g2_mass_positive) {
    const double M2_disk = g2->ColdGas + (g2->StellarMass - g2->BulgeMass);
    const double M2_bulge = g2->BulgeMass;
    R2 = fma(M2_disk, R2_disk_half, M2_bulge * R2_bulge_half) / M2;
    if (locals != NULL) {
      locals->M2_disk = M2_disk;
      locals->M2_bulge = M2_bulge;
    }
  }
  if (locals != NULL) {
    locals->R1_disk_half = R1_disk_half;
    locals->R1_bulge_half = R1_bulge_half;
    locals->R1_progenitor = R1;
    locals->R2_disk_half = R2_disk_half;
    locals->R2_bulge_half = R2_bulge_half;
    locals->R2_progenitor = R2;
    locals->g1_mass_positive = g1_mass_positive;
    locals->g2_mass_positive = g2_mass_positive;
  }

  // SAGE parity: the zero-radius fallbacks in SAGE26's order, R1 first
  const int r1_fallback = R1 <= 0.0;
  if (r1_fallback) {
    R1 = R2;
  }
  const int r2_fallback = R2 <= 0.0;
  if (r2_fallback) {
    R2 = R1;
  }
  const int both_radii_zero = R1 <= 0.0;
  if (locals != NULL) {
    locals->R1 = R1;
    locals->R2 = R2;
    locals->r1_fallback = r1_fallback;
    locals->r2_fallback = r2_fallback;
    locals->both_radii_zero = both_radii_zero;
  }
  if (both_radii_zero) {
    if (locals != NULL) {
      locals->new_merger_radius = 0.0;
    }
    return 0.0;
  }

  /* SAGE parity: the energies in double; f_gas divides the float gas sum, widened, by M_tot */
  const double E_init = (M1 * M1) / R1 + (M2 * M2) / R2;
  const double E_orb = (M1 * M2) / (R1 + R2);
  const double f_gas = (g1->ColdGas + g2->ColdGas) / M_tot;
  const double E_rad = MIMIC_SAGE_COVINGTON11_C_RAD * E_init * f_gas;
  const double E_final = E_init + E_orb + E_rad;

  /* SAGE parity: a non-positive total energy falls back to the mass-weighted radius (one fma,
   * as SAGE26 evaluates it) */
  const int energy_nonpositive = E_final <= 0.0;
  const double new_merger_radius =
      energy_nonpositive ? fma(M1, R1, M2 * R2) / M_tot : (M_tot * M_tot) / E_final;

  if (locals != NULL) {
    locals->E_init = E_init;
    locals->E_orb = E_orb;
    locals->f_gas = f_gas;
    locals->E_rad = E_rad;
    locals->E_final = E_final;
    locals->energy_nonpositive = energy_nonpositive;
    locals->new_merger_radius = new_merger_radius;
  }
  return new_merger_radius;
}

/**
 * @brief SAGE26's get_bulge_radius with BulgeSizeOn 0, which zeroes the three bulge radii
 *
 * SAGE26's merger transaction calls it on the target after the burst and again on every
 * branch of the major/minor split, so the remnant radius it computes before the addition never
 * reaches the state with BulgeSizeOn 0. With BulgeSizeOn 3 the transaction calls
 * mimic_sage_get_bulge_radius() instead (sage_bulge_size_physics.h).
 */
static inline void mimic_sage_reset_bulge_radii(struct GalaxyData *gal) {
  gal->BulgeRadius = 0.0f;
  gal->MergerBulgeRadius = 0.0f;
  gal->InstabilityBulgeRadius = 0.0f;
}

#endif /* MIMIC_SHARED_SAGE_MERGER_PHYSICS_H */
