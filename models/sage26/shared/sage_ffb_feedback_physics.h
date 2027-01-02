/**
 * @file sage_ffb_feedback_physics.h
 * @brief SAGE26's feedback-free-burst supernova budget, compute_sn_feedback_ffb (FIREmodeOn 1)
 *
 * Implements SAGE26's static compute_sn_feedback_ffb, which starformation_ffb calls before it
 * commits the star formation, so that the stars it commits, the supernova masses and the metal
 * yield all refer to the same burst; used by sage26_ffb_star_formation. The sibling of
 * shared/sage_ffb_regime.h (the classifier's arithmetic). With SupernovaRecipeOn 1 (the package's
 * only supernova recipe) and FIREmodeOn 1 (which the FFB transaction requires), in SAGE26's order:
 *
 * - reheated and ejected mass 0, the scaling 0 and its validity 0;
 * - the redshift of the snapshot being evolved to (which the caller looks up through
 *   mimic_sage_fire_snapshot_redshift) and the galaxy's own Vvir; the scaling is valid only when
 *   Vvir > 0 and z >= 0, and then is the Muratov et al. (2015) scaling of
 *   shared/sage_fire_feedback_physics.h;
 * - with a valid scaling, the loading capped by capped_eta_reheat, written to MassLoading as a
 *   float, and reheated = eta * stars; with an invalid one, MassLoading 0 and the reheated mass 0;
 *   with the package's optional FFBMaxMassLoading the capped loading is first limited to it
 *   (mimic_sage_limited_ffb_mass_loading), which is not in SAGE26;
 * - the stars capped at the cold gas the caller passes (the cold gas before the star-formation
 *   commit), with no balance of stars plus reheated mass against it: the burst is feedback-free,
 *   so the reheated mass does not limit the stars, and the caller clamps the reheated mass to the
 *   cold gas the commit leaves;
 * - only for a positive own Vvir and a valid scaling, the Hirschmann et al. (2016) energy ejection
 *   from the capped stars and the unclamped reheated mass, with its coupling cap and the
 *   separately rounded E_FB and E_lift;
 * - the floor of the ejected mass at 0.
 *
 * There is no Karpov branch, and the fixed-epsilon branch (FIREmodeOn 0) is not supported:
 * sage26_ffb_star_formation refuses FIREmodeOn 0 at EnhancedStarFormationOn 1. SAGE26's assertion
 * that the reheated mass is not negative guards a state it does not produce and is not mirrored.
 *
 * Every local is a double; Vvir and ColdGas are SAGE26's floats, widened at each read; only
 * MassLoading is a float store, made on every call.
 *
 * Physics from SAGE26 (MIT; Copyright (c) 2019-2026 Semi-Analytic Galaxy Evolution (SAGE)); see
 * models/sage26/LICENSE-SAGE26.
 */

#ifndef MIMIC_SHARED_SAGE_FFB_FEEDBACK_PHYSICS_H
#define MIMIC_SHARED_SAGE_FFB_FEEDBACK_PHYSICS_H

#include <math.h>
#include <stddef.h>

#include "shared/sage_fire_feedback_physics.h"

/**
 * @brief The locals of one FFB feedback budget, for tests that compare them
 *
 * A double is NAN, and a flag -1, where the path does not form it. `fire` holds the FIRE locals
 * (the scaling, the loading and the ejection); its `redshift` and `scaling_valid` are set
 * on every call, and its `eta` is the loading used, after FFBMaxMassLoading where that is set.
 */
struct MimicSageFfbFeedbackLocals {
  struct MimicSageFireLocals fire; /**< the FIRE locals: z, validity, scaling, eta, E_FB, E_lift */
  double stars_in;                 /**< the stars formed, as passed */
  int stars_cap_binds;             /**< stars > ColdGas: the stars set to ColdGas */
  double stars_out;                /**< the stars after the cap */
  double reheated_out;             /**< eta * the stars passed, 0 with an invalid scaling */
  int ejection_evaluated;          /**< Vvir > 0 and a valid scaling: E_FB and E_lift formed */
  double ejected_pre_floor;        /**< the ejected mass before the floor */
  int ejected_floored;             /**< ejected < 0.0: floored at 0 */
  double ejected_out;              /**< the ejected mass after the floor */
};

/**
 * @brief The mass loading of a feedback-free burst with FFBMaxMassLoading set
 *
 *   eta_used = min(eta, eta_limit)
 *
 * and eta_used takes eta's place everywhere in the burst's budget:
 *
 *   MassLoading = eta_used
 *   reheated    = eta_used * stars
 *   E_lift      = 0.5 * reheated * Vvir^2
 *   E_FB        = 0.5 * coupling * stars_c * EtaSNcode * EnergySNcode
 *   ejected     = max(0, E_FB - E_lift) / (0.5 * Vvir^2)
 *
 * - eta        cold gas reheated per mass of stars formed, after the supernova-energy cap of
 *              mimic_sage_capped_eta_reheat [dimensionless]
 * - eta_limit  FFBMaxMassLoading, finite and above 0 [dimensionless]
 * - stars      the stars formed in the substep [1e10 Msun/h]
 * - stars_c    those stars, at most the cold gas there is [1e10 Msun/h]
 * - reheated   cold gas moved to the central's hot or CGM gas [1e10 Msun/h]
 * - ejected    hot or CGM gas moved to the central's ejected gas [1e10 Msun/h]
 * - Vvir       the forming galaxy's virial velocity [km/s]
 * - coupling   the share of the supernova energy given to the gas, at most 2 [dimensionless]
 * - EtaSNcode * EnergySNcode  the supernova energy per mass of stars [(km/s)^2]
 * - E_FB, E_lift  the energy given to the gas, and the part lifting the reheated gas takes
 *              [1e10 Msun/h (km/s)^2]
 *
 * E_FB does not depend on the loading, so the energy a limited reheating does not take is left to
 * the ejection. That can raise the ejected mass; it does not where E_FB is still at most E_lift, so
 * that ejected stays at its floor of 0. Where the gas available, which includes the reheated gas,
 * already limits the ejection when it is committed, less reheating lowers it. The two together use
 * at most the larger of E_FB and the E_lift of the loading without the limit.
 *
 * An addition to the published model: SAGE26 has no such limit, and in its Paper II (Bradley et al.
 * 2026, arXiv:2612.10074) supernova feedback operates in a burst as in the normal mode, at the same
 * mass loading. In Li et al. (2024, equations 23 to 25) a burst
 * blows out the inflow it does not turn into stars, entraining (1 - epsilon) / epsilon times the
 * star formation rate in gas, 4 for epsilon = 0.2. Their epsilon is a fraction of the inflow;
 * EnhancedSFEfficiency is an efficiency per dynamical time of the disk.
 *
 * @param eta        The burst's loading after the supernova-energy cap
 * @param eta_limit  FFBMaxMassLoading
 * @return eta_used
 */
static inline double mimic_sage_limited_ffb_mass_loading(const double eta, const double eta_limit) {
  return (eta > eta_limit) ? eta_limit : eta;
}

/**
 * @brief SAGE26's compute_sn_feedback_ffb with SupernovaRecipeOn 1 and FIREmodeOn 1
 *
 * @param vvir                          The forming galaxy's own Vvir, as SAGE26's float
 * @param redshift                      ZZ of the snapshot being evolved to, from
 *                                      mimic_sage_fire_snapshot_redshift
 * @param cold_gas                      Its ColdGas before the star-formation commit, as the
 *                                      float it is
 * @param feedback_reheating_epsilon    FeedbackReheatingEpsilon
 * @param feedback_ejection_efficiency  FeedbackEjectionEfficiency
 * @param eta_sn_code                   SAGE26's EtaSNcode
 * @param energy_sn_code                SAGE26's EnergySNcode
 * @param max_mass_loading              The package's FFBMaxMassLoading, or NULL for no limit
 * @param stars_inout                   In: the stars formed; out: the stars capped at cold_gas
 * @param reheated_out                  Out: the reheated mass
 * @param ejected_out                   Out: the ejected mass
 * @param mass_loading                  The galaxy's MassLoading: the capped loading, limited
 *                                      where max_mass_loading is given, with a valid scaling; 0
 *                                      without one
 * @param locals                        Optional, may be NULL: receives the call's locals
 */
static inline void
mimic_sage_ffb_sn_feedback(const float vvir, const double redshift, const float cold_gas,
                           const double feedback_reheating_epsilon,
                           const double feedback_ejection_efficiency, const double eta_sn_code,
                           const double energy_sn_code, const double *max_mass_loading,
                           double *stars_inout, double *reheated_out, double *ejected_out,
                           float *mass_loading, struct MimicSageFfbFeedbackLocals *locals) {
  struct MimicSageFfbFeedbackLocals l;
  mimic_sage_fire_locals_init(&l.fire);
  l.stars_cap_binds = 0;
  l.ejection_evaluated = 0;
  l.ejected_pre_floor = NAN;
  l.ejected_floored = -1;

  double stars = *stars_inout;
  double reheated_mass = 0.0;
  double ejected_mass = 0.0;
  l.stars_in = stars;

  /* The FIRE scaling, computed once: 0 and invalid unless the galaxy's own Vvir is positive and
   * the current snapshot's redshift is not negative */
  double fire_scaling = 0.0;
  const double z = redshift;
  const double vc = vvir;
  const int fire_scaling_valid = vc > 0.0 && z >= 0.0;
  if (fire_scaling_valid) {
    fire_scaling = mimic_sage_fire_scaling(vvir, z, &l.fire);
  }
  l.fire.redshift = z;
  l.fire.scaling_valid = fire_scaling_valid;
  l.fire.scaling = fire_scaling;

  /* A valid scaling writes the capped loading, limited where a limit is given, and reheats
   * eta * stars; an invalid one writes a zero loading and reheats nothing */
  if (fire_scaling_valid) {
    double eta_reheat = mimic_sage_capped_eta_reheat(feedback_reheating_epsilon * fire_scaling,
                                                     vvir, eta_sn_code, energy_sn_code, &l.fire);
    if (max_mass_loading != NULL) {
      eta_reheat = mimic_sage_limited_ffb_mass_loading(eta_reheat, *max_mass_loading);
      l.fire.eta = eta_reheat;
    }
    *mass_loading = (float)eta_reheat;
    reheated_mass = eta_reheat * stars;
  } else {
    *mass_loading = 0.0f;
  }

  /* Stars plus reheated mass is not rebalanced against the cold gas, and the ejection below is
   * formed from the unclamped reheated mass (the caller clamps it later); SAGE26 documents this
   * as intended */
  l.stars_cap_binds = stars > cold_gas;
  if (stars > cold_gas) {
    stars = cold_gas;
  }

  /* The energy ejection, only for a positive own Vvir and a valid scaling, from the capped stars
   * and the unclamped reheated mass: the FIRE helpers' coupling cap and the separately rounded
   * E_FB and E_lift */
  if (vvir > 0.0) {
    if (fire_scaling_valid) {
      const double coupling =
          mimic_sage_sn_energy_coupling(fire_scaling, feedback_ejection_efficiency, &l.fire);
      ejected_mass = mimic_sage_fire_energy_ejection(coupling, stars, reheated_mass, vc,
                                                     eta_sn_code, energy_sn_code, &l.fire);
      l.ejection_evaluated = 1;
    }
  }
  l.ejected_pre_floor = ejected_mass;
  l.ejected_floored = ejected_mass < 0.0;
  if (ejected_mass < 0.0) {
    ejected_mass = 0.0;
  }

  *stars_inout = stars;
  *reheated_out = reheated_mass;
  *ejected_out = ejected_mass;

  if (locals != NULL) {
    l.stars_out = stars;
    l.reheated_out = reheated_mass;
    l.ejected_out = ejected_mass;
    *locals = l;
  }
}

#endif /* MIMIC_SHARED_SAGE_FFB_FEEDBACK_PHYSICS_H */
