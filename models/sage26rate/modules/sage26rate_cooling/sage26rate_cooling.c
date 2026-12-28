// clang-format off: the table of symbols below keeps its columns
/**
 * @file    sage26rate_cooling.c
 * @brief   Rate laws of cooling and the radio mode: hot gas and CGM cool, a black hole resists
 *
 * Gas around a galaxy radiates and settles into the disc. The CGM cools in bulk. The hot gas cools
 * from the inside out, and in part falls in as cold streams; the black hole at its centre accretes
 * a little of it, and the energy that releases keeps some of the rest from cooling.
 *
 *     CGM:            dCGM/dt       = -k * CGM
 *     hot gas:        dHot/dt       = -(c - b * a) * Hot - a * Hot
 *     black hole:     dBlackHole/dt = a * Hot
 *     cold gas:       dCold/dt      = k * CGM + (c - b * a) * Hot
 *
 * CGM. It cools on its cooling time, and then has to fall:
 *
 *     k       = 1 / (t_cool + t_ff)
 *     t_cool  = 0.885 x / (h * rho_eff)
 *     t_ff    = sqrt(2 Rvir / g)                     with  g = G Mvir / Rvir^2
 *     rho_eff = rho_c * I_cool / I_M                 profile rho(r) = rho_c * (r / r_c)^-1.4
 *     rho_c   = CGM / (4 pi r_c^3 I_M)               from r_c = 0.1 Rvir to Rvir
 *     I_M     = (10^1.6 - 1) / 1.6                   integral of (r / r_c)^(2 - 1.4)
 *     I_cool  = (10^0.2 - 1) / 0.2                   integral of (r / r_c)^(2 - 2.8)
 *
 * Hot gas without heating. A fraction f_s streams in on a dynamical time. The rest cools within
 * that time inside the cooling radius rcool, at a rate that rises with rcool up to rcool = 2 Rvir:
 *
 *     c        = (f_s + (1 - f_s) * min(1, rcool / (2 Rvir))) / t_dyn
 *     t_dyn    = Rvir / Vvir
 *     rcool    = sqrt(rho0 / rho_cool)
 *     rho0     = Hot / (4 pi Rvir)                   isothermal profile, rho(r) = rho0 / r^2
 *     rho_cool = 0.885 x / (h * t_dyn)               density that cools in t_dyn
 *     f_s      = 1 / (1 + q^(1 / 0.15))              with
 *     q        = (3 M_star / Mvir)^(2/3) * (Mvir / M_shock)^(4/3)
 *                f_s is 0 where Mvir is 0, or where Mvir > M_shock and 3 M_star >= M_shock
 *
 * Heating. A unit of gas accreted keeps b units from cooling. The black hole accretes at the Bondi
 * rate, but not above the Eddington rate, nor more than it takes to stop the cooling:
 *
 *     a = A / Hot
 *     A = min(Bondi, Eddington, c * Hot / b)
 *     b = (1.34e5 km/s / Vvir)^2
 *     Bondi     = RadioModeEfficiency * 2.5 pi G * (0.375 * 0.6 x / h) * BlackHole
 *     Eddington = 1.3e38 erg/s per Msun * BlackHole / (0.1 * 9e10 (km/s)^2)
 *
 * x, for either gas at its own metal fraction:
 *
 *     x = m_p k_B T / Lambda(T, Z)                   with  T = 35.9 K * (Vvir / km/s)^2
 *
 * Symbols, in internal units unless given in others:
 *     Hot, CGM, Cold  HotGas, CGMgas and ColdGas of the galaxy [1e10 Msun/h]
 *     BlackHole       BlackHoleMass of the galaxy [1e10 Msun/h]
 *     Mvir            virial mass of its halo [1e10 Msun/h]
 *     Rvir, Vvir      virial radius [Mpc/h] and velocity [km/s] of its halo
 *     k               specific rate at which the CGM cools [1 / time]
 *     c               specific rate at which the hot gas would cool without heating [1 / time]
 *     a               specific rate at which the black hole accretes the hot gas [1 / time]
 *     t_cool          cooling time of the CGM [(Mpc/h) / (km/s)]
 *     t_ff            free-fall time from Rvir [(Mpc/h) / (km/s)]
 *     g               gravitational acceleration at Rvir [(km/s)^2 / (Mpc/h)]
 *     t_dyn           dynamical time of the halo [(Mpc/h) / (km/s)]
 *     rho_eff         mean density of the CGM weighted by mass, the integral of rho^2 over that of
 *                     rho (shared/sage_cooling_physics.h) [1e10 Msun/h per (Mpc/h)^3]
 *     rho_c, r_c      density [1e10 Msun/h per (Mpc/h)^3] and radius [Mpc/h] where the CGM's
 *                     profile starts
 *     I_M, I_cool     integrals over r / r_c, from 1 to 10, that give the mass and the integral of
 *                     rho^2 [dimensionless]
 *     rho0            normalisation of the hot gas profile [1e10 Msun/h per Mpc/h]
 *     rho_cool        density at which gas cools within t_dyn [1e10 Msun/h per (Mpc/h)^3]
 *     rcool           radius inside which the hot gas cools within t_dyn [Mpc/h]
 *     f_s             fraction of the hot gas in cold streams [dimensionless]
 *     q               ratio that sets f_s [dimensionless]
 *     M_star          clustering mass at the snapshot's redshift [1e10 Msun/h]
 *     M_shock         MShockMsun * h / 1e10, the halo mass above which infalling gas is shocked,
 *                     from the parameter in Msun [1e10 Msun/h]
 *     A               accretion rate of the black hole [1e10 Msun/h per time]
 *     b               mass kept from cooling per mass accreted [dimensionless]
 *     Bondi           Bondi rate, from gas that cools as fast as it falls in [1e10 Msun/h per time]
 *     2.5 pi, 0.375, 0.6   numerical factors of the Bondi rate [dimensionless]
 *     Eddington       rate that powers the Eddington luminosity, 1.3e38 erg/s per Msun of black
 *                     hole, at an efficiency of 0.1 [1e10 Msun/h per time]
 *     RadioModeEfficiency   scales the Bondi rate [dimensionless, from 0 to 10]
 *     G               gravitational constant [(km/s)^2 Mpc/h per 1e10 Msun/h]
 *     h               Hubble parameter [dimensionless]. The factors 1 / h turn a density times a
 *                     time in physical units into internal ones: masses and lengths carry h, the
 *                     unit system does not
 *     9e10 (km/s)^2   speed of light squared
 *     1.34e5 km/s     sqrt(2 * 0.1) times the speed of light: accretion releases a tenth of the
 *                     rest-mass energy, and 0.5 Vvir^2 per unit mass keeps the gas hot
 *     T, Z            virial temperature [K] and metal fraction of the gas [dimensionless]
 *     Lambda          cooling function of Sutherland & Dopita (1993) [erg cm^3 / s]
 *     m_p, k_B        proton mass [g] and Boltzmann constant [erg / K]
 *     x               density times the time it takes to cool, but for a factor of order 1
 *                     [s g / cm^3, then internal density times internal time]
 *     0.885           3/2 of the mean molecular weight 0.59 of ionised gas [dimensionless]
 *
 * Both reservoirs cool wherever they hold gas, whatever the galaxy's Regime. The gas that cools
 * takes its metals with it. A black hole has no metal tracer, so the metals it accretes leave the
 * galaxy.
 *
 * Reference: White & Frenk (1991), Croton et al. (2006, 2016), Dekel & Birnboim (2006),
 *            Carr et al. (2023)
 *
 * Physics from SAGE26 (MIT; Copyright (c) 2019-2026 Semi-Analytic Galaxy Evolution (SAGE)); see
 * models/sage26rate/LICENSE-SAGE26.
 */
// clang-format on

#include <math.h>

#include "cooling_tables.h"
#include "error.h"
#include "globals.h"
#include "module_interface.h"
#include "module_system/generated/rate_contracts.h"
#include "module_system/parameter_helpers.h"
#include "module_system/physical_constants.h"
#include "sage26rate_cooling.h"
#include "shared/metallicity.h"
#include "shared/sage_cgm_routing.h"
#include "shared/sage_constants.h"
#include "shared/sage_cooling_physics.h"
#include "types.h"

/** log10 of the metal fraction looked up for gas without metals, below the tables' lowest */
static const double LOG_Z_METAL_FREE = -10.0;

/** 3/2 of the mean molecular weight of ionised gas */
static const double COOLING_TIME_FACTOR = 0.885;

/** Eddington luminosity per unit black hole mass [erg/s per Msun] */
static const double EDDINGTON_LUMINOSITY = 1.3e38;

/** Fraction of the accreted rest-mass energy that is released, and c^2 [(km/s)^2] */
static const double RADIATIVE_EFFICIENCY = 0.1;
static const double LIGHT_SPEED_SQUARED = 9e10;

static double MSHOCK_MSUN;
static double RADIO_MODE_EFFICIENCY;

int sage26rate_cooling_init(void) {
  LOAD_PARAM_DOUBLE("MShockMsun", MSHOCK_MSUN);
  if (mimic_sage_validate_mshock_msun("sage26rate_cooling", MSHOCK_MSUN) != 0) {
    return -1;
  }
  LOAD_AND_VALIDATE_RANGE_INCLUSIVE("RadioModeEfficiency", RADIO_MODE_EFFICIENCY, 0.0, 10.0,
                                    "scales the Bondi accretion rate of the radio mode");

  if (!mimic_sage_clustering_omega_tabulated(MimicConfig.Omega)) {
    WARNING_LOG("sage26rate_cooling: Omega = %g matches neither tabulated cosmology (Millennium, "
                "WMAP1, Omega = %g; Uchuu, Planck15, Omega = %g); the Millennium (WMAP1) "
                "clustering-mass table is selected for the cold streams",
                MimicConfig.Omega, MIMIC_SAGE_TABLE_OMEGA_WMAP1, MIMIC_SAGE_TABLE_OMEGA_PLANCK15);
  }

  if (cooling_tables_init(MIMIC_COMPILED_MODEL_PATH "/modules/sage26rate_cooling/CoolFunctions") !=
      0) {
    ERROR_LOG("Failed to initialize cooling function tables");
    return -1;
  }

  VERBOSE_LOG("SAGE26 cooling rate law initialized");
  VERBOSE_LOG("  MShockMsun = %.6e Msun", MSHOCK_MSUN);
  VERBOSE_LOG("  RadioModeEfficiency = %.4f", RADIO_MODE_EFFICIENCY);
  return 0;
}

int sage26rate_cooling_hot_law_runs(const struct Halo *halo) {
  return halo->galaxy->HotGas > 0.0 && halo->Rvir > 0.0 && halo->Vvir > 0.0;
}

int sage26rate_cooling_cgm_law_runs(const struct Halo *halo) {
  return halo->galaxy->CGMgas > 0.0 && halo->Mvir > 0.0 && halo->Rvir > 0.0 && halo->Vvir > 0.0;
}

double sage26rate_cooling_x(double gas, double metals, double Vvir,
                            const struct MimicConfig *config) {
  const double T = SAGE_TVIR_K_PER_SQKMS * Vvir * Vvir;
  const double Z = mimic_get_metallicity(gas, metals);
  const double lambda =
      get_metaldependent_cooling_rate(log10(T), Z > 0.0 ? log10(Z) : LOG_Z_METAL_FREE);
  const double x_cgs = PROTONMASS * BOLTZMANN * T / lambda;
  return x_cgs / (config->UnitDensity_in_cgs * config->UnitTime_in_s);
}

double sage26rate_cooling_radius(const struct Halo *halo, double x,
                                 const struct MimicConfig *config) {
  const double t_dyn = halo->Rvir / halo->Vvir;
  const double rho0 = halo->galaxy->HotGas / (4.0 * M_PI * halo->Rvir);
  const double rho_cool = COOLING_TIME_FACTOR * x / (config->Hubble_h * t_dyn);
  return sqrt(rho0 / rho_cool);
}

double sage26rate_cooling_unheated_rate(const struct Halo *halo, double rcool, double redshift,
                                        const struct MimicConfig *config, double *stream_share,
                                        double *inner_share) {
  const double t_dyn = halo->Rvir / halo->Vvir;
  const double f_s = mimic_sage_cold_stream_fraction(halo->Mvir, redshift, MSHOCK_MSUN, config);
  const double inner = (1.0 - f_s) * fmin(1.0, rcool / (2.0 * halo->Rvir));
  const double c_t_dyn = f_s + inner;
  if (stream_share != NULL) {
    *stream_share = c_t_dyn > 0.0 ? f_s / c_t_dyn : 0.0;
  }
  if (inner_share != NULL) {
    *inner_share = c_t_dyn > 0.0 ? inner / c_t_dyn : 0.0;
  }
  return c_t_dyn / t_dyn;
}

double sage26rate_cooling_cgm_time(const struct Halo *halo, const struct MimicConfig *config) {
  const struct GalaxyData *galaxy = halo->galaxy;
  const double x = sage26rate_cooling_x(galaxy->CGMgas, galaxy->MetalsCGMgas, halo->Vvir, config);
  const double rho_eff = mimic_sage_cgm_effective_density(halo->Rvir, galaxy->CGMgas);
  return COOLING_TIME_FACTOR * x / (config->Hubble_h * rho_eff);
}

double sage26rate_cooling_free_fall_time(const struct Halo *halo,
                                         const struct MimicConfig *config) {
  const double g = config->G * halo->Mvir / (halo->Rvir * halo->Rvir);
  return sqrt(2.0 * halo->Rvir / g);
}

int sage26rate_cooling_rates(const struct RateContext *ctx, const struct Halo *halo,
                             double *coefficients) {
  const struct MimicConfig *config = ctx->params;

  if (sage26rate_cooling_cgm_law_runs(halo)) {
    const double t_cool = sage26rate_cooling_cgm_time(halo, config);
    const double t_ff = sage26rate_cooling_free_fall_time(halo, config);
    coefficients[SAGE26RATE_COOLING_TRANSFER_CGM_COOLING] = 1.0 / (t_cool + t_ff);
  }

  if (!sage26rate_cooling_hot_law_runs(halo)) {
    return 0;
  }
  const double hot = halo->galaxy->HotGas;
  const double black_hole = halo->galaxy->BlackHoleMass;
  const double Vvir = halo->Vvir;

  /* Cooling without heating */
  const double x = sage26rate_cooling_x(hot, halo->galaxy->MetalsHotGas, Vvir, config);
  const double rcool = sage26rate_cooling_radius(halo, x, config);
  const double c = sage26rate_cooling_unheated_rate(halo, rcool, ctx->redshift, config, NULL, NULL);

  /* Accretion, and the cooling it offsets */
  const double b = (SAGE_RADIO_MODE_VELOCITY / Vvir) * (SAGE_RADIO_MODE_VELOCITY / Vvir);
  const double bondi = RADIO_MODE_EFFICIENCY * 2.5 * M_PI * config->G *
                       (0.375 * 0.6 * x / config->Hubble_h) * black_hole;
  const double black_hole_msun = black_hole * 1e10 / config->Hubble_h;
  const double unit_luminosity = config->UnitEnergy_in_cgs / config->UnitTime_in_s; /* erg/s */
  const double eddington = EDDINGTON_LUMINOSITY * black_hole_msun / unit_luminosity /
                           (RADIATIVE_EFFICIENCY * LIGHT_SPEED_SQUARED);

  /* A / Hot, and the cooling left. The third limit is compared as a mass rate and never divided by
   * the hot gas, so the coefficient is at most c / b however little of the gas is left. Where it
   * binds, c - b * a is 0 and is set so: computed, it would leave a rounding error of either sign.
   */
  const double accretion_limit = fmin(bondi, eddington);
  double a = c / b;
  double cooling = 0.0;
  if (accretion_limit < c * hot / b) {
    a = accretion_limit / hot;
    cooling = fmax(0.0, c - b * a);
  }
  coefficients[SAGE26RATE_COOLING_TRANSFER_HOT_COOLING] = cooling;
  coefficients[SAGE26RATE_COOLING_TRANSFER_ACCRETION] = a;
  return 0;
}

int sage26rate_cooling_cleanup(void) {
  cooling_tables_cleanup();
  return 0;
}
