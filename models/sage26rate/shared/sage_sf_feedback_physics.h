/**
 * @file sage_sf_feedback_physics.h
 * @brief SAGE26's star-formation and supernova-feedback commits, shared by disk SF and bursts
 *
 * Implements SAGE26's update_from_star_formation and update_from_feedback, through which SAGE26
 * commits every star-formation and supernova-feedback event, plus the supernova code derivation
 * (EnergySNcode, EtaSNcode from the EnergySN and EtaSN parameters) and the FeedbackReheatingEpsilon
 * and FeedbackEjectionEfficiency validators. Callers: sage26rate_apply_star_formation_supernova
 * (disk star formation, starformation_and_feedback), sage26rate_ffb_star_formation
 * (starformation_ffb) and mimic_apply_collisional_starburst (shared/sage_starburst_physics.h,
 * collisional_starburst_recipe) for both burst channels.
 *
 * Supported: SupernovaRecipeOn 1 with CGMrecipeOn 0 or 1 and SFprescription 0 or 1. With
 * CGMrecipeOn 1 update_from_feedback routes the reheated gas and the ejection through the FoF
 * central's CGM pair (CGMgas, MetalsCGMgas) when the central is in the CGM regime (Regime 0), and
 * through its hot pair otherwise; with CGMrecipeOn 0 always through its hot pair. Under every
 * SFprescription each routine then fits H2gas and H1gas into the float hydrogen of the cold gas
 * it leaves with mimic_sage_clamp_phases_to_hydrogen: H2gas capped at that hydrogen, H1gas at
 * what is left of it, so their sum stays within it. Under SFprescription 0 H2gas is not formed,
 * but the star-formation step sets H1gas from the cold gas before the stars deplete it, so the
 * clamp still fits H1gas into what is left. The same clamp serves the ram-pressure strip
 * (sage26rate_ram_pressure_stripping), under every prescription, and the black-hole accretion
 * (sage_agn_physics.h) and the merger's addition of the two galaxies' phases
 * (sage_merger_physics.h), each run only for a prescription that tracks H2.
 *
 * SAGE parity: reservoirs are floats and masses and metallicities doubles, so each update widens,
 * operates in double and narrows; each explicit fma is one SAGE26's build contracts.
 *
 * Physics from SAGE26 (MIT; Copyright (c) 2019-2026 Semi-Analytic Galaxy Evolution (SAGE)); see
 * models/sage26rate/LICENSE-SAGE26.
 */

#ifndef MIMIC_SHARED_SAGE_SF_FEEDBACK_PHYSICS_H
#define MIMIC_SHARED_SAGE_SF_FEEDBACK_PHYSICS_H

#include <math.h>
#include <stddef.h>

#include "error.h"
#include "types.h"
#include "shared/metallicity.h"
#include "shared/sage_cgm_routing.h"
#include "shared/sage_constants.h"
#include "module_system/physical_constants.h"

/**
 * @brief SAGE26's supernova energy in code units, EnergySNcode
 *
 * SAGE26 forms EnergySN / UnitEnergy_in_cgs * Hubble_h left to right.
 *
 * @param energy_sn            The EnergySN parameter, erg per supernova
 * @param unit_energy_in_cgs   Code energy unit in erg
 * @param hubble_h             Dimensionless Hubble parameter
 */
static inline double mimic_sage_energy_sn_code(const double energy_sn,
                                               const double unit_energy_in_cgs,
                                               const double hubble_h) {
  return energy_sn / unit_energy_in_cgs * hubble_h;
}

/**
 * @brief SAGE26's supernova efficiency in code units, EtaSNcode
 *
 * SAGE26 forms EtaSN * (UnitMass_in_g / SOLAR_MASS) / Hubble_h, with SOLAR_MASS 1.989e33 g.
 *
 * @param eta_sn          The EtaSN parameter, supernovae per solar mass of stars formed
 * @param unit_mass_in_g  Code mass unit in g
 * @param hubble_h        Dimensionless Hubble parameter
 */
static inline double mimic_sage_eta_sn_code(const double eta_sn, const double unit_mass_in_g,
                                            const double hubble_h) {
  return eta_sn * (unit_mass_in_g / SOLAR_MASS) / hubble_h;
}

/**
 * @brief Validate EnergySN and EtaSN and form EnergySNcode and EtaSNcode from them
 *
 * The one validator and one derivation of the three modules that compute the supernova codes
 * (sage26rate_calculate_supernova_feedback, sage26rate_ffb_star_formation,
 * sage26rate_starburst_feedback). Each parameter must be finite and positive; a value that is not
 * is refused with one message, naming the parameter and the value, and nothing is written to the
 * outputs.
 *
 * @param module_name      The calling module, for the error message
 * @param energy_sn        The loaded EnergySN
 * @param eta_sn           The loaded EtaSN
 * @param unit_energy_in_cgs  Code energy unit in erg
 * @param unit_mass_in_g   Code mass unit in g
 * @param hubble_h         Dimensionless Hubble parameter
 * @param energy_sn_code   Receives EnergySNcode (required)
 * @param eta_sn_code      Receives EtaSNcode (required)
 * @return 0 if both are valid; -1 (with an error naming the parameter) otherwise
 */
static inline int mimic_sage_derive_sn_codes(const char *module_name, const double energy_sn,
                                             const double eta_sn, const double unit_energy_in_cgs,
                                             const double unit_mass_in_g, const double hubble_h,
                                             double *energy_sn_code, double *eta_sn_code) {
  const char *names[2] = {"EnergySN", "EtaSN"};
  const double values[2] = {energy_sn, eta_sn};
  for (int i = 0; i < 2; i++) {
    if (!isfinite(values[i]) || !(values[i] > 0.0)) {
      ERROR_LOG("%s: %s = %g is not valid: the supernova parameter must be finite and > 0",
                module_name, names[i], values[i]);
      return -1;
    }
  }
  *energy_sn_code = mimic_sage_energy_sn_code(energy_sn, unit_energy_in_cgs, hubble_h);
  *eta_sn_code = mimic_sage_eta_sn_code(eta_sn, unit_mass_in_g, hubble_h);
  return 0;
}

/**
 * @brief Refuse a FeedbackReheatingEpsilon outside the package's one accepted range
 *
 * FeedbackReheatingEpsilon is SAGE26's reheated mass per unit of stars formed, and the
 * coefficient of the FIRE loading. SAGE26 registers it with no range check. Every reader in the
 * package (the supernova, burst and feedback-free-burst modules) accepts the same range: any
 * finite value >= 0, so that no physically meaningful value SAGE26 runs with is refused; a
 * negative, NaN or infinite loading is refused, naming the parameter.
 *
 * @param module_name  The calling module, for the error message
 * @param value        The loaded FeedbackReheatingEpsilon
 * @return 0 for a finite value >= 0; -1 (with an error naming the parameter) otherwise
 */
static inline int mimic_sage_validate_feedback_reheating_epsilon(const char *module_name,
                                                                 const double value) {
  if (!isfinite(value) || !(value >= 0.0)) {
    ERROR_LOG("%s: FeedbackReheatingEpsilon = %g is not valid: the reheating loading must be "
              "finite and >= 0",
              module_name, value);
    return -1;
  }
  return 0;
}

/** @brief The upper bound of FeedbackEjectionEfficiency's accepted range, [0, 10] */
#define MIMIC_SAGE_FEEDBACK_EJECTION_EFFICIENCY_MAX 10.0

/**
 * @brief Refuse a FeedbackEjectionEfficiency outside the package's one accepted range
 *
 * FeedbackEjectionEfficiency is the fraction of the supernova energy available to eject gas
 * (before the FIRE scaling). SAGE26 registers it with no range check. Every reader in the package
 * (the supernova, burst and feedback-free-burst modules) accepts the same range, [0, 10]; a value
 * outside it, or NaN, is refused, naming the parameter and the value.
 *
 * @param module_name  The calling module, for the error message
 * @param value        The loaded FeedbackEjectionEfficiency
 * @return 0 for a value in [0, 10]; -1 (with an error naming the parameter) otherwise
 */
static inline int mimic_sage_validate_feedback_ejection_efficiency(const char *module_name,
                                                                   const double value) {
  if (!(value >= 0.0 && value <= MIMIC_SAGE_FEEDBACK_EJECTION_EFFICIENCY_MAX)) {
    ERROR_LOG("%s: FeedbackEjectionEfficiency = %g is not valid: the ejection efficiency must be "
              "in [0, %g]",
              module_name, value, MIMIC_SAGE_FEEDBACK_EJECTION_EFFICIENCY_MAX);
    return -1;
  }
  return 0;
}

/**
 * @brief The locals of one hydrogen cap, for tests that inspect the intermediate values
 *
 * One record per cap site: update_from_star_formation's, update_from_feedback's,
 * grow_black_hole's (sage_agn_physics.h) and add_galaxies_together's (sage_merger_physics.h), each
 * of which applies mimic_sage_clamp_phases_to_hydrogen. The two commits clamp under every
 * prescription; the black-hole accretion and the merger clamp only for a prescription that tracks
 * H2. max_h is NAN, and the two flags -1, where the clamp did not run. The ram-pressure strip
 * (sage26rate_ram_pressure_stripping) clamps under every prescription too, but keeps no record.
 */
struct MimicSageHydrogenCapLocals {
  int clamp_ran;    /**< whether the site's clamp ran: 1 at the two commits, which have no guard;
                         sf_prescription_tracks_h2 at the merger; SFprescription != 0 && != 2 at
                         the black-hole accretion */
  float max_h;      /**< (ColdGas > 0.0f) ? ColdGas * 0.74 : 0.0f, narrowed to float */
  int h2_cap_binds; /**< 1 if H2gas > max_h: H2gas set to max_h */
  int h1_cap_binds; /**< 1 if H1gas > max_h - H2gas (the hydrogen left after the capped H2gas):
                         H1gas set to that remainder, or to 0 if it is not positive */
};

/**
 * @brief SAGE26's clamp_phases_to_hydrogen: fit H2gas and H1gas into the hydrogen of the cold gas
 *
 * After cold gas has been removed, H2gas is capped at the float hydrogen max_h = 0.74 * ColdGas
 * (0 for no cold gas) and H1gas at the float remainder max_h - H2gas, floored at 0, so that their
 * sum does not exceed max_h beyond the rounding of that remainder. A phase that fits is
 * unchanged. The two commits and the ram-pressure strip apply it under every prescription; the
 * black-hole accretion and the merger only for a prescription that tracks H2. The caller sets
 * `caps->clamp_ran` itself.
 *
 * @param gal   Galaxy whose H2gas and H1gas are fitted to its ColdGas
 * @param caps  Optional, may be NULL: receives max_h and the two flags
 */
static inline void mimic_sage_clamp_phases_to_hydrogen(struct GalaxyData *gal,
                                                       struct MimicSageHydrogenCapLocals *caps) {
  const float max_h =
      (float)((gal->ColdGas > 0.0f) ? gal->ColdGas * SAGE_HYDROGEN_MASS_FRAC : 0.0f);
  const int h2_cap_binds = gal->H2gas > max_h;
  if (h2_cap_binds) {
    gal->H2gas = max_h;
  }
  const float max_h1 = max_h - gal->H2gas;
  const int h1_cap_binds = gal->H1gas > max_h1;
  if (h1_cap_binds) {
    gal->H1gas = (max_h1 > 0.0f) ? max_h1 : 0.0f;
  }
  if (caps != NULL) {
    caps->max_h = max_h;
    caps->h2_cap_binds = h2_cap_binds;
    caps->h1_cap_binds = h1_cap_binds;
  }
}

/**
 * @brief Commit one star-formation event: SAGE26's update_from_star_formation
 *
 * Locks (1 - RecycleFraction) * stars of cold gas into stars, with the cold gas's
 * metallicity. The recycled fraction stays in the cold gas. Then, under every prescription,
 * H2gas and H1gas are fitted into the hydrogen of the remaining cold gas
 * (mimic_sage_clamp_phases_to_hydrogen).
 *
 * @param gal               Galaxy forming the stars
 * @param stars             Stellar mass formed, 1e10 Msun/h (double, as SAGE26's argument)
 * @param metallicity       Cold-gas metallicity at the call (get_metallicity of the cold gas)
 * @param recycle_fraction  RecycleFraction
 * @param caps              Optional, may be NULL: receives the cap's locals
 */
static inline void mimic_sage_update_from_star_formation(struct GalaxyData *gal, const double stars,
                                                         const double metallicity,
                                                         const double recycle_fraction,
                                                         struct MimicSageHydrogenCapLocals *caps) {
  const double locked_fraction = 1.0 - recycle_fraction;
  const double metals_fraction = metallicity * locked_fraction;

  gal->ColdGas = (float)fma(-locked_fraction, stars, (double)gal->ColdGas);
  gal->StellarMass = (float)fma(locked_fraction, stars, (double)gal->StellarMass);
  gal->MetalsColdGas = (float)fma(-metals_fraction, stars, (double)gal->MetalsColdGas);
  gal->MetalsStellarMass = (float)fma(metals_fraction, stars, (double)gal->MetalsStellarMass);

  /* H2gas and H1gas predate the depletion: fit them into the hydrogen of the cold gas left, under
   * every prescription */
  struct MimicSageHydrogenCapLocals cap = {1, NAN, -1, -1};
  mimic_sage_clamp_phases_to_hydrogen(gal, &cap);
  if (caps != NULL) {
    *caps = cap;
  }
}

/**
 * @brief The locals of one update_from_feedback call, for tests that inspect intermediate values
 *
 * The selected pair is the FoF central's CGM pair (CGMgas, MetalsCGMgas) with CGMrecipeOn 1 and
 * the central's Regime 0, its hot pair (HotGas, MetalsHotGas) otherwise.
 * `selected_gas_at_cap` and `selected_metals_at_cap` are that pair after the reheated gas is added
 * and before the ejection debit: the reservoirs the two ejection caps compare against.
 */
struct MimicSageFeedbackLocals {
  double reheated_mass_clamped;  /**< reheated mass after the clamp to ColdGas */
  double reheated_metallicity;   /**< metallicity the reheated gas carries to the selected pair:
                                      the call's metallicity, or MetalsColdGas / reheated mass
                                      when the reheating empties the cold gas */
  double ejected_mass_capped;    /**< ejected mass after the cap to the selected gas */
  double metallicity_selected;   /**< the selected pair's metallicity after the reheating
                                      (SAGE26's metallicityCGM or metallicityHot) */
  double metals_to_eject;        /**< metallicity_selected * ejected mass, before its cap */
  double metals_to_eject_capped; /**< after the cap to the selected metals */
  float selected_gas_at_cap;     /**< the selected gas the gas cap compares against */
  float selected_metals_at_cap;  /**< the selected metals the metal cap compares against */
  int reservoir_cgm;             /**< 1 if the CGM pair was selected (CGMrecipeOn 1, Regime 0) */
  int reheat_clamp_binds;        /**< 1 if reheated mass > ColdGas */
  int reheat_empties;            /**< 1 if reheated mass > 0 and >= ColdGas after the clamp */
  int ejected_cap_binds;         /**< 1 if ejected mass > the selected gas */
  int metals_cap_binds;          /**< 1 if the metal transfer > the selected metals */
  struct MimicSageHydrogenCapLocals hydrogen_caps; /**< the post-reheating cap */
};

/**
 * @brief Commit one supernova-feedback event: SAGE26's update_from_feedback
 *
 * Reheats cold gas of `gal` into the FoF central's selected pair, ejects gas of that pair into the
 * central's ejected reservoir, and accumulates the reheated mass into `gal`'s
 * SupernovaOutflowRate. The selected pair is the central's CGM pair when CGMrecipeOn is 1 and the
 * CENTRAL's Regime is 0, and its hot pair otherwise; the forming galaxy's own Regime is never
 * read. In order:
 *
 * - the reheated mass is clamped to the forming galaxy's ColdGas;
 * - the forming galaxy's cold gas and metals are debited: a positive reheated mass that takes all
 *   the cold gas (reheated mass >= ColdGas) sets ColdGas and MetalsColdGas to 0, and the reheated
 *   gas carries the metallicity MetalsColdGas / reheated mass, so all the cold metals move;
 *   otherwise ColdGas loses the reheated mass and MetalsColdGas metallicity * reheated mass, and
 *   the reheated gas carries `metallicity`;
 * - its H2gas and H1gas are fitted into the hydrogen of its remaining cold gas under every
 *   prescription (mimic_sage_clamp_phases_to_hydrogen), before the reheated gas reaches the
 *   central;
 * - the selected pair is credited with the reheated gas and the reheated metallicity times it;
 * - the ejected mass is capped to the selected gas AFTER the reheating, the selected pair's new
 *   double metallicity formed, and the metal transfer metallicity * ejected mass capped
 *   separately to the selected metals, so metals above gas cannot drive them negative;
 * - the selected pair is debited and the central's ejected pair credited; the unselected pair is
 *   not touched;
 * - OutflowRate += reheated mass is a float accumulation of the undivided mass;
 *   sage26rate_finalize_cooling_heating multiplies it by 1/deltaT once per halo, as SAGE26 does
 *   after its last substep.
 *
 * SAGE26's assertions on the reheated mass abort the run; they guard states SAGE26 does not
 * produce and are not mirrored.
 *
 * @param gal            Galaxy whose cold gas is reheated (SAGE26's p)
 * @param central_gal    The FoF central receiving the reheated and ejected gas
 *                       (SAGE26's centralgal), whose Regime selects the pair; may be gal itself
 * @param reheated_mass  Reheated mass, 1e10 Msun/h (double)
 * @param ejected_mass   Ejected mass, 1e10 Msun/h (double)
 * @param metallicity    Cold-gas metallicity of gal at the call (get_metallicity)
 * @param cgm_recipe_on  CGMrecipeOn (0 or 1), which with the central's Regime selects the pair
 * @param locals         Optional, may be NULL: receives the call's locals
 */
static inline void
mimic_sage_update_from_feedback(struct GalaxyData *gal, struct GalaxyData *central_gal,
                                double reheated_mass, double ejected_mass, const double metallicity,
                                const int cgm_recipe_on, struct MimicSageFeedbackLocals *locals) {
  // The clamp to the remaining cold gas, for floating-point overshoot
  const int reheat_clamp_binds = reheated_mass > gal->ColdGas;
  if (reheat_clamp_binds) {
    reheated_mass = gal->ColdGas;
  }

  /* Remove reheated mass from cold gas; a reheating that takes all of it takes all its metals,
   * and the reheated gas carries their metallicity */
  double reheated_metallicity = metallicity;
  const int reheat_empties = reheated_mass > 0.0 && reheated_mass >= gal->ColdGas;
  if (reheat_empties) {
    reheated_metallicity = gal->MetalsColdGas / reheated_mass;
    gal->ColdGas = 0.0;
    gal->MetalsColdGas = 0.0;
  } else {
    gal->ColdGas -= reheated_mass;
    gal->MetalsColdGas = (float)fma(-metallicity, reheated_mass, (double)gal->MetalsColdGas);
  }

  /* Before the central's credit, H2gas and H1gas are fitted into the hydrogen of the cold gas
   * left, under every prescription */
  struct MimicSageHydrogenCapLocals hydrogen_caps = {1, NAN, -1, -1};
  mimic_sage_clamp_phases_to_hydrogen(gal, &hydrogen_caps);

  /* The FoF CENTRAL's regime selects the pair, CGM for CGMrecipeOn 1 and Regime 0, hot
   * otherwise; SAGE26's three branches are the same statements, written once on that pair */
  const int reservoir_cgm = mimic_sage_cgm_reservoir_selected(cgm_recipe_on, central_gal->Regime);
  float *const selected_gas = reservoir_cgm ? &central_gal->CGMgas : &central_gal->HotGas;
  float *const selected_metals =
      reservoir_cgm ? &central_gal->MetalsCGMgas : &central_gal->MetalsHotGas;

  // Add reheated gas to the selected pair
  *selected_gas += reheated_mass;
  *selected_metals = (float)fma(reheated_metallicity, reheated_mass, (double)*selected_metals);

  // The ejection is capped to the selected gas AFTER the reheating
  const float selected_gas_at_cap = *selected_gas;
  const int ejected_cap_binds = ejected_mass > *selected_gas;
  if (ejected_cap_binds) {
    ejected_mass = *selected_gas;
  }
  const double metallicity_selected = mimic_get_metallicity(*selected_gas, *selected_metals);

  // The metal transfer is capped on its own to the selected metals
  const double metals_to_eject = metallicity_selected * ejected_mass;
  double metals_to_eject_capped = metals_to_eject;
  const float selected_metals_at_cap = *selected_metals;
  const int metals_cap_binds = metals_to_eject_capped > *selected_metals;
  if (metals_cap_binds) {
    metals_to_eject_capped = *selected_metals;
  }

  // Eject from the selected pair to the central's EjectedMass
  *selected_gas -= ejected_mass;
  *selected_metals -= metals_to_eject_capped;
  central_gal->EjectedGas += ejected_mass;
  central_gal->MetalsEjectedGas += metals_to_eject_capped;

  /* OutflowRate accumulates the undivided reheated mass in float; it becomes a rate only at the
   * end-of-halo normalisation */
  gal->SupernovaOutflowRate += reheated_mass;

  if (locals != NULL) {
    locals->reheated_mass_clamped = reheated_mass;
    locals->reheated_metallicity = reheated_metallicity;
    locals->ejected_mass_capped = ejected_mass;
    locals->metallicity_selected = metallicity_selected;
    locals->metals_to_eject = metals_to_eject;
    locals->metals_to_eject_capped = metals_to_eject_capped;
    locals->selected_gas_at_cap = selected_gas_at_cap;
    locals->selected_metals_at_cap = selected_metals_at_cap;
    locals->reservoir_cgm = reservoir_cgm;
    locals->reheat_clamp_binds = reheat_clamp_binds;
    locals->reheat_empties = reheat_empties;
    locals->ejected_cap_binds = ejected_cap_binds;
    locals->metals_cap_binds = metals_cap_binds;
    locals->hydrogen_caps = hydrogen_caps;
  }
}

#endif /* MIMIC_SHARED_SAGE_SF_FEEDBACK_PHYSICS_H */
