/**
 * @file    sage16rate_star_formation.c
 * @brief   Rate laws of star formation and the supernovae it brings: cold gas forms stars, and the
 *          supernovae reheat more of it and eject hot gas from the central's halo
 *
 * Cold gas above a critical mass forms stars at the rate SFR. Massive stars die at once and return
 * a fraction R of the mass to the cold gas, so a fraction 1 - R stays in stars. Supernovae heat
 * eps units of cold gas per unit of stars formed, and that gas joins the hot gas of the FoF
 * central. Energy that is left over ejects hot gas from the central's halo.
 *
 *     Cold  -> Stars:       (1 - R) * SFR      mass per unit time
 *     Cold  -> Hot_c:       eps * SFR          reheating
 *     Hot_c -> Ejected_c:   k * Hot_c          ejection
 *
 * The coefficient of each transfer is its rate over what the donor holds: (1 - R) * SFR / Cold,
 * eps * SFR / Cold and k.
 *
 * Star formation.
 *
 *     SFR    = SfrEfficiency * max(0, Cold - crit) / t_disc
 *     crit   = 0.19 * Vvir * r_disc
 *     t_disc = r_disc / Vvir
 *     r_disc = StarFormingDiskFactor * DiskScaleRadius
 *
 * Ejection. The energy of the supernovae could lift energy / Vvir_c^2 units of gas out of the
 * central's halo per unit of stars formed. The eps units already reheated count against that.
 *
 *     k      = limited_rate(r * D, Hot_c, t_wind), which is r * D / Hot_c, but no more than
 *              1 / t_wind
 *     D      = max(0, energy / Vvir_c^2 - eps) * SFR
 *     energy = FeedbackEjectionEfficiency * 5e-3 * 1e51 erg / 1.989e33 g
 *     t_wind = Rvir_c / 630 km/s
 *     r      = dT / dT_c
 *
 * Symbols, in internal units. A subscript c marks the FoF central, which is the galaxy itself when
 * the galaxy is the central:
 *     Cold, Stars        ColdGas and StellarMass of the galaxy [1e10 Msun/h]
 *     Hot_c, Ejected_c   HotGas and EjectedGas of the central [1e10 Msun/h]
 *     SFR                mass of stars formed per unit time, before any is returned
 *                        [1e10 Msun/h per time]
 *     R                  RecycleFraction, the fraction of the stars' mass returned to the cold gas
 *                        [dimensionless, below 1]
 *     eps                FeedbackReheatingEpsilon, gas reheated per unit of stars formed
 *                        [dimensionless]
 *     SfrEfficiency      fraction of the gas above crit that forms stars in t_disc [dimensionless]
 *     crit               cold gas mass below which no stars form [1e10 Msun/h]
 *     0.19               critical mass over Vvir * r_disc, Kauffmann (1996)
 *                        [1e10 Msun/h per (km/s Mpc/h)]
 *     t_disc             dynamical time of the star-forming disc [(Mpc/h) / (km/s)]
 *     r_disc             radius of the star-forming disc [Mpc/h]
 *     StarFormingDiskFactor   r_disc in disc scale radii [dimensionless, above 0]
 *     DiskScaleRadius    exponential scale radius of the galaxy's disc [Mpc/h]
 *     Vvir               virial velocity of the galaxy's own halo [km/s]
 *     Vvir_c, Rvir_c     virial velocity [km/s] and radius [Mpc/h] of the central's halo
 *     energy             supernova energy that can eject gas, per unit of stars formed [(km/s)^2]
 *     FeedbackEjectionEfficiency   fraction of the supernova energy that can eject gas
 *                        [dimensionless]
 *     5e-3, 1e51 erg     supernovae per solar mass of stars formed, and the energy of each
 *     1.989e33 g         solar mass
 *     D                  hot gas the supernovae can eject per unit time [1e10 Msun/h per time]
 *     k                  specific rate on the central's hot gas, for this galaxy's supernovae
 *                        [1 / time]
 *     t_wind             time a supernova wind of 630 km/s needs to cross the central's halo
 *                        [(Mpc/h) / (km/s)]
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
 * Reference: Kauffmann (1996), Croton et al. (2006, 2016)
 */

#include <math.h>

#include "error.h"
#include "globals.h"
#include "module_interface.h"
#include "module_system/generated/rate_contracts.h"
#include "module_system/parameter_helpers.h"
#include "module_system/physical_constants.h"
#include "shared/limited_rate.h"
#include "shared/recycle_fraction.h"
#include "types.h"

/** Critical cold gas mass over Vvir * r_disc [1e10 Msun/h per (km/s Mpc/h)] */
static const double CRITICAL_MASS_COEFFICIENT = 0.19;

/** Speed of a supernova wind [km/s] */
static const double WIND_SPEED = 630.0;

static double SFR_EFFICIENCY;
static double STAR_FORMING_DISK_FACTOR;
static double RECYCLE_FRACTION;
static double FEEDBACK_REHEATING_EPSILON;
static double FEEDBACK_EJECTION_EFFICIENCY;

/** Supernova energy per unit mass of stars formed [(km/s)^2] */
static double SUPERNOVA_ENERGY;

int sage16rate_star_formation_init(void) {
  LOAD_AND_VALIDATE_RANGE_INCLUSIVE("SfrEfficiency", SFR_EFFICIENCY, 0.0, 1.0,
                                    "star formation efficiency");
  /* The law divides by the disc's dynamical time, so a factor of 0 is refused. */
  LOAD_AND_VALIDATE_RANGE_EXCLUSIVE("StarFormingDiskFactor", STAR_FORMING_DISK_FACTOR, 0.0, 10.0,
                                    "the star-forming disc must have a size");
  LOAD_AND_VALIDATE_RANGE_INCLUSIVE("FeedbackReheatingEpsilon", FEEDBACK_REHEATING_EPSILON, 0.0,
                                    100.0, "reheating efficiency");
  LOAD_AND_VALIDATE_RANGE_INCLUSIVE("FeedbackEjectionEfficiency", FEEDBACK_EJECTION_EFFICIENCY, 0.0,
                                    100.0, "ejection efficiency");
  LOAD_PARAM_DOUBLE("RecycleFraction", RECYCLE_FRACTION);
  if (mimic_validate_recycle_fraction("sage16rate_star_formation", RECYCLE_FRACTION) != 0) {
    return -1;
  }

  /* ETA_SN supernovae per Msun, each of ENERGY_SN erg: erg/g, then (km/s)^2 */
  const double unit_velocity = MimicConfig.UnitVelocity_in_cm_per_s;
  SUPERNOVA_ENERGY = ETA_SN * ENERGY_SN / SOLAR_MASS / (unit_velocity * unit_velocity);

  VERBOSE_LOG("SAGE star formation and supernova rate laws initialized");
  VERBOSE_LOG("  SfrEfficiency = %.4f", SFR_EFFICIENCY);
  VERBOSE_LOG("  StarFormingDiskFactor = %.2f", STAR_FORMING_DISK_FACTOR);
  VERBOSE_LOG("  RecycleFraction = %.3f", RECYCLE_FRACTION);
  VERBOSE_LOG("  FeedbackReheatingEpsilon = %.3f", FEEDBACK_REHEATING_EPSILON);
  VERBOSE_LOG("  FeedbackEjectionEfficiency = %.3f", FEEDBACK_EJECTION_EFFICIENCY);
  VERBOSE_LOG("  Supernova energy per unit of stars formed = %.6g (km/s)^2", SUPERNOVA_ENERGY);
  return 0;
}

int sage16rate_star_formation_rates(const struct RateContext *ctx, const struct Halo *halo,
                                    double *coefficients) {
  const struct Halo *central = ctx->central;
  const double cold = halo->galaxy->ColdGas;
  const double Vvir = halo->Vvir;
  const double r_disc = STAR_FORMING_DISK_FACTOR * halo->galaxy->DiskScaleRadius;

  if (Vvir <= 0.0 || r_disc <= 0.0) {
    return 0;
  }

  /* Star formation, and the gas it reheats */
  const double crit = CRITICAL_MASS_COEFFICIENT * Vvir * r_disc;
  const double t_disc = r_disc / Vvir;
  if (cold <= crit) {
    return 0;
  }
  const double SFR = SFR_EFFICIENCY * (cold - crit) / t_disc;

  coefficients[SAGE16RATE_STAR_FORMATION_TRANSFER_STARS] = (1.0 - RECYCLE_FRACTION) * SFR / cold;
  coefficients[SAGE16RATE_STAR_FORMATION_TRANSFER_REHEATING] =
      FEEDBACK_REHEATING_EPSILON * SFR / cold;

  /* Ejection, from the halo of the central and on its clock */
  if (central->Vvir <= 0.0 || central->Rvir <= 0.0 || central->dT <= 0.0) {
    return 0;
  }
  const double energy = FEEDBACK_EJECTION_EFFICIENCY * SUPERNOVA_ENERGY;
  const double D =
      fmax(0.0, energy / (central->Vvir * central->Vvir) - FEEDBACK_REHEATING_EPSILON) * SFR;
  const double r = halo->dT / central->dT;
  const double t_wind = central->Rvir / WIND_SPEED;

  coefficients[SAGE16RATE_STAR_FORMATION_TRANSFER_EJECTION] =
      limited_rate(r * D, central->galaxy->HotGas, t_wind);
  return 0;
}

int sage16rate_star_formation_cleanup(void) { return 0; }
