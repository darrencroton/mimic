/**
 * @file    sage16rate_cooling.c
 * @brief   Rate laws of cooling and the radio mode: hot gas cools, and its black hole holds it back
 *
 * Hot gas radiates and settles into the disc. The black hole at the centre accretes a little of the
 * same hot gas, and the energy that releases keeps some of the rest from cooling.
 *
 *     to the cold gas:     dCold/dt      = (c - b * A / Hot) * Hot
 *     to the black hole:   dBlackHole/dt = (A / Hot) * Hot
 *     hot gas:             dHot/dt       = -dCold/dt - dBlackHole/dt
 *
 * Cooling. Inside the cooling radius rcool the gas cools within a dynamical time. While rcool lies
 * inside the halo the rate rises with it, to half of free fall at rcool = Rvir. Beyond, all the gas
 * of the halo cools as fast as it falls in, at 1 / t_dyn; a short rise joins the two:
 *
 *     c     = g(y) / t_dyn                           with  t_dyn = Rvir / Vvir
 *     g(y)  = y / 2                 for y <= 1       with  y = rcool / Rvir
 *           = 1/2 + 5 (y - 1)       for 1 < y < 1.1
 *           = 1                     for y >= 1.1
 *     rcool = sqrt(rho0 / rho_cool)
 *     rho0  = Hot / (4 pi Rvir)                      isothermal profile, rho(r) = rho0 / r^2
 *     rho_cool = 0.885 x / t_dyn                     density that cools in t_dyn
 *     x     = m_p k T / Lambda(T, Z)                 with  T = 35.9 K * (Vvir / km/s)^2
 *
 * Heating. A unit of gas accreted keeps b units from cooling. The black hole accretes at the Bondi
 * rate, but not above the Eddington rate, nor more than it takes to stop the cooling:
 *
 *     b = (1.34e5 km/s / Vvir)^2
 *     A = min(Bondi, Eddington, c * Hot / b)
 *     Bondi     = RadioModeEfficiency * 2.5 pi G * (0.375 * 0.6 x) * BlackHole
 *     Eddington = 1.3e38 erg/s per Msun * BlackHole / (0.1 * 9e10 (km/s)^2)
 *
 * Symbols, in internal units unless given in others:
 *     Hot, Cold       HotGas and ColdGas of the galaxy [1e10 Msun/h]
 *     BlackHole       BlackHoleMass of the galaxy [1e10 Msun/h]
 *     Rvir, Vvir      virial radius [Mpc/h] and velocity [km/s] of its halo
 *     t_dyn           dynamical time of the halo [(Mpc/h) / (km/s)]
 *     c               specific rate at which the hot gas would cool without heating [1 / time]
 *     rcool           radius inside which the gas cools within t_dyn [Mpc/h]
 *     y               cooling radius over the virial radius [dimensionless]
 *     g               cooling rate as a fraction of free fall [dimensionless]
 *     rho0            normalisation of the hot gas profile [1e10 Msun/h per Mpc/h]
 *     rho_cool        density at which the gas cools within t_dyn [1e10 Msun/h per (Mpc/h)^3]
 *     T, Z            virial temperature [K] and metal fraction of the hot gas
 *     Lambda          cooling function of Sutherland & Dopita (1993) [erg cm^3 / s]
 *     m_p, k          proton mass [g] and Boltzmann constant [erg / K]
 *     x               density times the time it takes to cool, but for a factor of order 1
 *                     [s g / cm^3, then density times time]
 *     0.885           3/2 of the mean molecular weight 0.59 of ionised gas
 *     b               mass kept from cooling per mass accreted [dimensionless]
 *     A               accretion rate of the black hole [1e10 Msun/h per time]
 *     Bondi           Bondi rate, from gas that cools as fast as it falls in [1e10 Msun/h per time]
 *     2.5 pi, 0.375, 0.6   numerical factors of the parent's Bondi rate, taken over unchanged
 *                     [dimensionless]
 *     Eddington       rate that powers the Eddington luminosity, 1.3e38 erg/s per Msun of black
 *                     hole, at an efficiency of 0.1 [1e10 Msun/h per time]
 *     RadioModeEfficiency   scales the Bondi rate [dimensionless, from 0 to 10]
 *     G               gravitational constant [(km/s)^2 Mpc/h per 1e10 Msun/h]
 *     9e10 (km/s)^2   speed of light squared
 *     1.34e5 km/s     sqrt(2 * 0.1) times the speed of light: accretion releases a tenth of the
 *                     rest-mass energy, and 0.5 Vvir^2 per unit mass keeps the gas hot
 *
 * When the third limit sets A, the heating offsets the cooling in full. The gas that cools takes
 * its metals with it. A black hole has no metal tracer, so the metals it accretes leave the galaxy.
 * Every galaxy cools its own hot gas, orphans included.
 *
 * Reference: White & Frenk (1991), Croton et al. (2006, 2016)
 */

#include <math.h>

#include "cooling_tables.h"
#include "error.h"
#include "module_interface.h"
#include "module_system/generated/rate_contracts.h"
#include "module_system/parameter_helpers.h"
#include "module_system/physical_constants.h"
#include "shared/metallicity.h"
#include "shared/sage_constants.h"
#include "types.h"

/** Virial temperature of ionised gas over Vvir^2, 0.59 m_p / (2 k) [K / (km/s)^2] */
static const double TVIR_PER_VVIR_SQUARED = 35.9;

/** log10 of the metal fraction looked up for gas without metals, below the tables' lowest */
static const double LOG_Z_METAL_FREE = -10.0;

/** Eddington luminosity per unit black hole mass [erg/s per Msun] */
static const double EDDINGTON_LUMINOSITY = 1.3e38;

/** Fraction of the accreted rest-mass energy that is released, and c^2 [(km/s)^2] */
static const double RADIATIVE_EFFICIENCY = 0.1;
static const double LIGHT_SPEED_SQUARED = 9e10;

static double RADIO_MODE_EFFICIENCY;

int sage16rate_cooling_init(void) {
  LOAD_AND_VALIDATE_RANGE_INCLUSIVE("RadioModeEfficiency", RADIO_MODE_EFFICIENCY, 0.0, 10.0,
                                    "scales the Bondi accretion rate of the radio mode");

  if (cooling_tables_init(MIMIC_COMPILED_MODEL_PATH "/modules/sage16rate_cooling/CoolFunctions") !=
      0) {
    ERROR_LOG("Failed to initialize cooling function tables");
    return -1;
  }

  VERBOSE_LOG("SAGE cooling rate law initialized");
  VERBOSE_LOG("  RadioModeEfficiency = %.4f", RADIO_MODE_EFFICIENCY);
  return 0;
}

/** Cooling rate as a fraction of free fall, for y = rcool / Rvir */
static double free_fall_fraction(double y) {
  if (y <= 1.0) {
    return y / 2.0;
  }
  return fmin(1.0, 0.5 + 5.0 * (y - 1.0)); /* reaches 1 at y = 1.1 */
}

int sage16rate_cooling_rates(const struct RateContext *ctx, const struct Halo *halo,
                             double *coefficients) {
  const struct MimicConfig *config = ctx->params;
  const double hot = halo->galaxy->HotGas;
  const double black_hole = halo->galaxy->BlackHoleMass;
  const double Rvir = halo->Rvir;
  const double Vvir = halo->Vvir;

  if (hot <= 0.0 || Rvir <= 0.0 || Vvir <= 0.0) {
    return 0;
  }

  /* Cooling without heating */
  const double t_dyn = Rvir / Vvir;
  const double T = TVIR_PER_VVIR_SQUARED * Vvir * Vvir;
  const double Z = mimic_get_metallicity(hot, halo->galaxy->MetalsHotGas);
  const double lambda =
      get_metaldependent_cooling_rate(log10(T), Z > 0.0 ? log10(Z) : LOG_Z_METAL_FREE);
  const double x_cgs = PROTONMASS * BOLTZMANN * T / lambda;
  const double x = x_cgs / (config->UnitDensity_in_cgs * config->UnitTime_in_s);

  const double rho0 = hot / (4.0 * M_PI * Rvir);
  const double rho_cool = 0.885 * x / t_dyn;
  const double rcool = sqrt(rho0 / rho_cool);
  const double c = free_fall_fraction(rcool / Rvir) / t_dyn;

  /* Accretion, and the cooling it offsets */
  const double b = (SAGE_RADIO_MODE_VELOCITY / Vvir) * (SAGE_RADIO_MODE_VELOCITY / Vvir);
  const double bondi =
      RADIO_MODE_EFFICIENCY * 2.5 * M_PI * config->G * (0.375 * 0.6 * x) * black_hole;
  const double black_hole_msun = black_hole * 1e10 / config->Hubble_h;
  const double unit_luminosity = config->UnitEnergy_in_cgs / config->UnitTime_in_s; /* erg/s */
  const double eddington = EDDINGTON_LUMINOSITY * black_hole_msun / unit_luminosity /
                           (RADIATIVE_EFFICIENCY * LIGHT_SPEED_SQUARED);
  const double A = fmin(fmin(bondi, eddington), c * hot / b);

  /* At the third limit c - b * A / hot is 0, which rounding can put just below. */
  coefficients[SAGE16RATE_COOLING_TRANSFER_COOLING] = fmax(0.0, c - b * A / hot);
  coefficients[SAGE16RATE_COOLING_TRANSFER_ACCRETION] = A / hot;
  return 0;
}

int sage16rate_cooling_cleanup(void) {
  cooling_tables_cleanup();
  return 0;
}
