// clang-format off: the table of symbols below keeps its columns
/**
 * @file    sage26rate_star_formation.c
 * @brief   Rate laws of star formation and the supernovae it brings: cold gas forms stars, and the
 *          supernovae reheat more of it and eject diffuse gas from the central's halo
 *
 * The molecular part of the cold gas forms stars at the rate SFR; in a feedback-free burst the
 * whole of it does. Massive stars die at once and return a fraction R of the mass to the cold gas,
 * so a fraction 1 - R stays in stars. Their supernovae heat eta units of cold gas per unit of stars
 * formed, and that gas joins the diffuse gas of the FoF central. Energy that is left over ejects
 * the central's diffuse gas from its halo.
 *
 *     Cold      -> Stars:       (1 - R) * SFR      mass per unit time
 *     Cold      -> Diffuse_c:   eta * SFR          reheating
 *     Diffuse_c -> Ejected_c:   k * Diffuse_c      ejection
 *
 * The coefficient of each transfer is its rate over what the donor holds: (1 - R) * SFR / Cold,
 * eta * SFR / Cold and k.
 *
 * Star formation, on the dynamical time of the disc:
 *
 *     SFR    = SfrEfficiency * M_H2 / t_disc           where FFBRegime is 0
 *     SFR    = EnhancedSFEfficiency * Cold / t_disc    where FFBRegime is 1, a feedback-free burst
 *     t_disc = StarFormingDiskFactor * DiskScaleRadius / Vvir
 *
 * Reheating. Supernovae heat more gas in a shallow potential and at high redshift, but no more than
 * twice their energy could lift out of the halo. In a feedback-free burst the loading has a limit
 * of its own as well:
 *
 *     eta = min(FeedbackReheatingEpsilon * F, 2 * V_w^2 / Vvir^2)    where FFBRegime is 0
 *     eta = min(the same, FFBMaxMassLoading)                         where FFBRegime is 1
 *     F   = (1 + z)^1.25 * (V / 60 km/s)^-3.2    where V is below 60 km/s
 *     F   = (1 + z)^1.25 * (V / 60 km/s)^-1      where it is not
 *     V   = max(Vvir, 1 km/s)
 *
 * Ejection. The energy the gas takes up could lift e * V_w^2 / Vvir^2 units out of the galaxy's own
 * halo per unit of stars formed. The eta units already reheated count against that, so energy that
 * the limit of a burst leaves unused goes into the ejection:
 *
 *     k   = limited_rate(r * D, Diffuse_c, t_w) = r * D / Diffuse_c, but no more than 1 / t_w
 *     D   = max(0, e * V_w^2 / Vvir^2 - eta) * SFR
 *     e   = min(FeedbackEjectionEfficiency * F, 2)
 *     t_w = Rvir_c / V_w
 *     r   = dT / dT_c
 *
 * Symbols, in internal units. A subscript c marks the FoF central, which is the galaxy itself when
 * the galaxy is the central:
 *     Cold, Stars        ColdGas and StellarMass of the galaxy [1e10 Msun/h]
 *     Diffuse_c          CGMgas of the central where its Regime is 0, its HotGas otherwise
 *                        [1e10 Msun/h]
 *     Ejected_c          EjectedGas of the central [1e10 Msun/h]
 *     SFR                mass of stars formed per unit time, before any is returned
 *                        [1e10 Msun/h per time]
 *     R                  RecycleFraction, the fraction of the stars' mass returned to the cold gas
 *                        [dimensionless, below 1]
 *     M_H2               molecular part of the cold gas (shared/sage_h2_physics.h) [1e10 Msun/h]
 *     SfrEfficiency      fraction of the molecular gas that forms stars in t_disc [dimensionless]
 *     EnhancedSFEfficiency   fraction of the cold gas that does in a feedback-free burst
 *                        [dimensionless]
 *     FFBRegime          the galaxy's label, fixed over the interval [dimensionless]
 *     t_disc             dynamical time of the star-forming disc [(Mpc/h) / (km/s)]
 *     StarFormingDiskFactor   radius of that disc in disc scale radii [dimensionless, above 0]
 *     DiskScaleRadius    exponential scale radius of the galaxy's disc [Mpc/h]
 *     Vvir               virial velocity of the galaxy's own halo [km/s]
 *     eta                mass loading, gas reheated per unit of stars formed [dimensionless]
 *     FeedbackReheatingEpsilon   mass loading at 60 km/s and redshift 0 [dimensionless]
 *     FFBMaxMassLoading  largest mass loading of a feedback-free burst [dimensionless, above 0]
 *     F                  scaling of the feedback with velocity and redshift [dimensionless]
 *     z                  redshift of the snapshot [dimensionless]
 *     V_w                sqrt(EtaSN * EnergySN), the velocity scale of the supernova energy per
 *                        unit of stars formed, from EtaSN supernovae per solar mass of EnergySN erg
 *                        each; about 501 km/s at 5e-3 and 1e51 [km/s]
 *     e                  part of that energy the gas takes up [dimensionless]
 *     FeedbackEjectionEfficiency   e at 60 km/s and redshift 0 [dimensionless]
 *     D                  gas the supernovae can eject per unit time [1e10 Msun/h per time]
 *     k                  specific rate on the central's diffuse gas, for this galaxy's supernovae
 *                        [1 / time]
 *     Rvir_c             virial radius of the central's halo [Mpc/h]
 *     t_w                time gas at V_w needs to cross the central's halo [(Mpc/h) / (km/s)]
 *     dT, dT_c           time between the previous snapshot and this one, for the galaxy and for
 *                        the central [(Mpc/h) / (km/s)]
 *     r                  turns a rate on the galaxy's clock into one on the central's
 *                        [dimensionless]
 *
 * Gas that leaves the central leaves over the central's interval dT_c, while D is a rate over the
 * galaxy's own dT; the ratio r makes the amount ejected the one this galaxy's stars call for.
 *
 * All gas takes its metals with it, and stars form at the metallicity of the cold gas. The law
 * holds for every galaxy, satellites and orphans included.
 *
 * The limit FFBMaxMassLoading is an addition to the published model, in which supernova feedback
 * operates in a burst as in the normal mode, at the same mass loading (SAGE26 Paper II, Bradley et
 * al. 2026, arXiv:2612.10074). Li et al. (2024, equations 23 to 25) have a burst entrain
 * (1 - epsilon) / epsilon times its star formation rate in outflowing gas, 4 for epsilon = 0.2.
 *
 * Reference: Blitz & Rosolowsky (2006), Hirschmann et al. (2016), Li et al. (2024),
 *            Muratov et al. (2015), Croton et al. (2006, 2016)
 *
 * Physics from SAGE26 (MIT; Copyright (c) 2019-2026 Semi-Analytic Galaxy Evolution (SAGE)); see
 * models/sage26rate/LICENSE-SAGE26.
 */
// clang-format on

#include <math.h>

#include "error.h"
#include "globals.h"
#include "module_interface.h"
#include "module_system/generated/rate_contracts.h"
#include "module_system/parameter_helpers.h"
#include "sage26rate_star_formation.h"
#include "shared/limited_rate.h"
#include "shared/recycle_fraction.h"
#include "shared/sage_cgm_routing.h"
#include "shared/sage_fire_feedback_physics.h"
#include "shared/sage_h2_physics.h"
#include "shared/sage_sf_feedback_physics.h"
#include "types.h"

/** FFBRegime of a galaxy in a feedback-free burst */
static const int FEEDBACK_FREE_BURST = 1;

/** Slope of F with velocity above 60 km/s */
static const double HIGH_V_EXPONENT = -1.0;

static double SFR_EFFICIENCY;
static double ENHANCED_SF_EFFICIENCY;
static double STAR_FORMING_DISK_FACTOR;
static double RECYCLE_FRACTION;
static double FEEDBACK_REHEATING_EPSILON;
static double FEEDBACK_EJECTION_EFFICIENCY;
static double FFB_MAX_MASS_LOADING;

/** V_w^2, the supernova energy per unit mass of stars formed [(km/s)^2] */
static double WIND_VELOCITY_SQUARED;

int sage26rate_star_formation_init(void) {
  static const char name[] = "sage26rate_star_formation";
  double energy_sn, eta_sn, energy_sn_code, eta_sn_code;

  LOAD_AND_VALIDATE_RANGE_INCLUSIVE("SfrEfficiency", SFR_EFFICIENCY, 0.0, 1.0,
                                    "star formation efficiency");
  LOAD_AND_VALIDATE_RANGE_INCLUSIVE("EnhancedSFEfficiency", ENHANCED_SF_EFFICIENCY, 0.0, 1.0,
                                    "star formation efficiency of a feedback-free burst");
  /* The law divides by the disc's dynamical time, so a factor of 0 is refused. */
  LOAD_AND_VALIDATE_RANGE_EXCLUSIVE("StarFormingDiskFactor", STAR_FORMING_DISK_FACTOR, 0.0, 10.0,
                                    "the star-forming disc must have a size");
  LOAD_PARAM_DOUBLE("RecycleFraction", RECYCLE_FRACTION);
  if (mimic_validate_recycle_fraction(name, RECYCLE_FRACTION) != 0) {
    return -1;
  }
  LOAD_PARAM_DOUBLE("FeedbackReheatingEpsilon", FEEDBACK_REHEATING_EPSILON);
  if (mimic_sage_validate_feedback_reheating_epsilon(name, FEEDBACK_REHEATING_EPSILON) != 0) {
    return -1;
  }
  LOAD_PARAM_DOUBLE("FeedbackEjectionEfficiency", FEEDBACK_EJECTION_EFFICIENCY);
  if (mimic_sage_validate_feedback_ejection_efficiency(name, FEEDBACK_EJECTION_EFFICIENCY) != 0) {
    return -1;
  }
  LOAD_PARAM_DOUBLE("FFBMaxMassLoading", FFB_MAX_MASS_LOADING);
  if (!isfinite(FFB_MAX_MASS_LOADING) || FFB_MAX_MASS_LOADING <= 0.0) {
    ERROR_LOG(
        "%s: FFBMaxMassLoading = %g is not valid: the largest mass loading of a feedback-free "
        "burst must be finite and > 0",
        name, FFB_MAX_MASS_LOADING);
    return -1;
  }
  LOAD_PARAM_DOUBLE("EnergySN", energy_sn);
  LOAD_PARAM_DOUBLE("EtaSN", eta_sn);
  if (mimic_sage_derive_sn_codes(name, energy_sn, eta_sn, MimicConfig.UnitEnergy_in_cgs,
                                 MimicConfig.UnitMass_in_g, MimicConfig.Hubble_h, &energy_sn_code,
                                 &eta_sn_code) != 0) {
    return -1;
  }
  WIND_VELOCITY_SQUARED = eta_sn_code * energy_sn_code;

  VERBOSE_LOG("SAGE26 star formation and supernova rate laws initialized");
  VERBOSE_LOG("  SfrEfficiency = %.4f", SFR_EFFICIENCY);
  VERBOSE_LOG("  EnhancedSFEfficiency = %.4f", ENHANCED_SF_EFFICIENCY);
  VERBOSE_LOG("  StarFormingDiskFactor = %.2f", STAR_FORMING_DISK_FACTOR);
  VERBOSE_LOG("  RecycleFraction = %.3f", RECYCLE_FRACTION);
  VERBOSE_LOG("  FeedbackReheatingEpsilon = %.3f", FEEDBACK_REHEATING_EPSILON);
  VERBOSE_LOG("  FeedbackEjectionEfficiency = %.3f", FEEDBACK_EJECTION_EFFICIENCY);
  VERBOSE_LOG("  FFBMaxMassLoading = %g", FFB_MAX_MASS_LOADING);
  VERBOSE_LOG("  Supernova velocity scale = %.2f km/s", sqrt(WIND_VELOCITY_SQUARED));
  return 0;
}

/** F, the scaling of the feedback with velocity and redshift; needs a positive Vvir */
static double feedback_scaling(double Vvir, double redshift) {
  const double V = fmax(Vvir, MIMIC_SAGE_FIRE_VELOCITY_FLOOR_KMS);
  const double slope =
      V < MIMIC_SAGE_FIRE_V_CRIT_KMS ? MIMIC_SAGE_FIRE_LOW_V_EXPONENT : HIGH_V_EXPONENT;
  return pow(1.0 + redshift, MIMIC_SAGE_FIRE_REDSHIFT_EXPONENT) *
         pow(V / MIMIC_SAGE_FIRE_V_CRIT_KMS, slope);
}

double sage26rate_star_formation_mass_loading(const struct Halo *halo, double redshift) {
  const double Vvir = halo->Vvir;
  if (Vvir <= 0.0) {
    return 0.0;
  }
  const double F = feedback_scaling(Vvir, redshift);
  const double eta =
      fmin(FEEDBACK_REHEATING_EPSILON * F,
           MIMIC_SAGE_MAX_SN_ENERGY_COUPLING * WIND_VELOCITY_SQUARED / (Vvir * Vvir));
  return halo->galaxy->FFBRegime == FEEDBACK_FREE_BURST ? fmin(eta, FFB_MAX_MASS_LOADING) : eta;
}

int sage26rate_star_formation_rates(const struct RateContext *ctx, const struct Halo *halo,
                                    double *coefficients) {
  const struct Halo *central = ctx->central;
  const struct GalaxyData *galaxy = halo->galaxy;
  const double cold = galaxy->ColdGas;
  const double Vvir = halo->Vvir;
  const double r_disc = STAR_FORMING_DISK_FACTOR * galaxy->DiskScaleRadius;

  if (cold <= 0.0 || Vvir <= 0.0 || r_disc <= 0.0) {
    return 0;
  }

  /* Star formation, and the gas it reheats */
  const double t_disc = r_disc / Vvir;
  const double SFR =
      galaxy->FFBRegime == FEEDBACK_FREE_BURST
          ? ENHANCED_SF_EFFICIENCY * cold / t_disc
          : SFR_EFFICIENCY * mimic_sage_molecular_gas(galaxy, ctx->params->Hubble_h) / t_disc;
  const double eta = sage26rate_star_formation_mass_loading(halo, ctx->redshift);
  const double reheating = eta * SFR / cold;

  const int diffuse_is_cgm = central->galaxy->Regime == MIMIC_SAGE_REGIME_CGM;
  coefficients[SAGE26RATE_STAR_FORMATION_TRANSFER_STARS] = (1.0 - RECYCLE_FRACTION) * SFR / cold;
  coefficients[SAGE26RATE_STAR_FORMATION_TRANSFER_REHEATING_HOT] = diffuse_is_cgm ? 0.0 : reheating;
  coefficients[SAGE26RATE_STAR_FORMATION_TRANSFER_REHEATING_CGM] = diffuse_is_cgm ? reheating : 0.0;

  /* Ejection, from the halo of the central and on its clock */
  if (central->Rvir <= 0.0 || central->dT <= 0.0) {
    return 0;
  }
  const double e = fmin(FEEDBACK_EJECTION_EFFICIENCY * feedback_scaling(Vvir, ctx->redshift),
                        MIMIC_SAGE_MAX_SN_ENERGY_COUPLING);
  const double D = fmax(0.0, e * WIND_VELOCITY_SQUARED / (Vvir * Vvir) - eta) * SFR;
  const double r = halo->dT / central->dT;
  const double t_w = central->Rvir / sqrt(WIND_VELOCITY_SQUARED);
  const double diffuse = diffuse_is_cgm ? central->galaxy->CGMgas : central->galaxy->HotGas;
  const double ejection = limited_rate(r * D, diffuse, t_w);

  coefficients[SAGE26RATE_STAR_FORMATION_TRANSFER_EJECTION_HOT] = diffuse_is_cgm ? 0.0 : ejection;
  coefficients[SAGE26RATE_STAR_FORMATION_TRANSFER_EJECTION_CGM] = diffuse_is_cgm ? ejection : 0.0;
  return 0;
}

int sage26rate_star_formation_cleanup(void) { return 0; }
