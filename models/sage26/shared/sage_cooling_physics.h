/**
 * @file sage_cooling_physics.h
 * @brief SAGE26's cooling, radio-mode AGN heating and cooling transfer, shared by the cooling
 * modules
 *
 * Implements SAGE26's cooling_recipe_hot and cooling_recipe_cgm (Carr et al. 2023 bulk CGM
 * cooling) with its density profile cgm_gas_density, the hot regime's cold streams (Dekel &
 * Birnboim 2006), interpolate_clustering_mass, agn_accretion_compute (Bondi accretion, AGNrecipe
 * 2), do_AGN_heating and cool_gas_onto_galaxy, and, beside SAGE26's code, the hot recipe with the
 * heating radius as published (mimic_sage_published_hot_cooling). Used by the CGMrecipeOn 0 path
 * (sage26_calculate_cooling_budget -> sage26_radio_mode_heating -> sage26_apply_cooling) and by the
 * CGMrecipeOn 1 cooling transaction (sage26_regime_aware_cooling); helpers serving both paths take
 * CGMrecipeOn as an argument.
 *
 * Radio-mode AGN heating acts on the hot recipe only. The CGM recipe has no AGN call and neither
 * reads nor writes Rheat: the heating radius is the entropy floor of a hot atmosphere, which a
 * CGM-regime halo lacks.
 *
 * The cooling helpers call get_metaldependent_cooling_rate from sage26_calculate_cooling_budget's
 * cooling_tables.c, so the tables must be loaded (sage26_calculate_cooling_budget_init) before they
 * run: unloaded tables return 0, which reads as lambda <= 0. That include is the one coupling of
 * this shared file to a module.
 *
 * No helper writes the galaxy's mdot_cool or mdot_stream: the float rates are returned, as applied,
 * in struct MimicSageColdStreamLocals, and sage26_regime_aware_cooling stores them in mdot_cool_raw
 * and mdot_stream_raw, from which sage26_finalize_cooling_heating writes the output fields.
 * mimic_sage_cooling_recipe_hot scales both by the reservoir cap and the AGN suppression.
 * mimic_sage_published_hot_cooling reduces only the radiative rate by the heating radius, and
 * scales both by the limit to the gas available.
 *
 * SAGE parity: Mvir, Rvir, Vvir and the reservoirs are read as SAGE26's floats, and float-only
 * operations (Rvir / Vvir, the metallicities, HotGas / Rvir, Rvir * Rvir) stay float.
 *
 * Physics from SAGE26 (MIT; Copyright (c) 2019-2026 Semi-Analytic Galaxy Evolution (SAGE)); see
 * models/sage26/LICENSE-SAGE26.
 */

#ifndef MIMIC_SHARED_SAGE_COOLING_PHYSICS_H
#define MIMIC_SHARED_SAGE_COOLING_PHYSICS_H

#include <math.h>
#include <stddef.h>
#include <string.h>

#include "constants.h"
#include "error.h"
#include "types.h"
#include "module_system/physical_constants.h"
#include "shared/metallicity.h"
#include "shared/sage_agn_recipe.h"
#include "shared/sage_constants.h"
#include "shared/sage_exp10.h"
#include "shared/sage_fire_feedback_physics.h"
#include "modules/sage26_calculate_cooling_budget/cooling_tables.h"

/* Mean molecular weight of a fully ionised gas */
#define MIMIC_SAGE_MU_IONISED 0.59
/* Carr et al. (2023) CGM profile rho0 (r / r0)^-alpha: alpha, r0 / Rvir and Rvir / r0 */
#define MIMIC_SAGE_CGM_PROFILE_ALPHA 1.4
#define MIMIC_SAGE_CGM_PROFILE_R0_FRAC 0.1
#define MIMIC_SAGE_CGM_PROFILE_RVIR_OVER_R0 10.0
/* Dekel & Birnboim (2006) stream width factor f and logistic width in dex */
#define MIMIC_SAGE_DB06_STREAM_MASS_FACTOR 3.0
#define MIMIC_SAGE_STREAM_THRESHOLD_WIDTH_DEX 0.15
/* The fraction of rcool at which a CGMrecipeOn 1 heating radius saturates */
#define MIMIC_SAGE_RHEAT_SATURATION 0.99

/* Which cooling-mass branch mimic_sage_hot_cooling_budget took */
#define MIMIC_SAGE_HOT_BRANCH_NONE -1   /* an early return: no cooling mass formed */
#define MIMIC_SAGE_HOT_BRANCH_STATIC 0  /* CGMrecipeOn 0, rcool <= Rvir */
#define MIMIC_SAGE_HOT_BRANCH_RAPID 1   /* CGMrecipeOn 0, rcool > Rvir */
#define MIMIC_SAGE_HOT_BRANCH_STREAMS 2 /* CGMrecipeOn 1, the cold streams */

/* How a reservoir cap of the cooling mass ended */
#define MIMIC_SAGE_CAP_NOT_REACHED -1
#define MIMIC_SAGE_CAP_NONE 0
#define MIMIC_SAGE_CAP_RESERVOIR 1 /* capped to the reservoir */
#define MIMIC_SAGE_CAP_FLOOR 2     /* floored at zero */

/* Omega of the two cosmologies the clustering-mass tables were computed for, and the tolerance
 * that matches the run's Omega to one of them */
#define MIMIC_SAGE_TABLE_OMEGA_WMAP1 0.25      /* Millennium (WMAP1) */
#define MIMIC_SAGE_TABLE_OMEGA_PLANCK15 0.3089 /* Uchuu (Planck15) */
#define MIMIC_SAGE_TABLE_OMEGA_TOL 0.01

// ============================================================================
// THE CLUSTERING-MASS TABLE
// ============================================================================

/**
 * @brief Whether Omega belongs to one of the two tabulated cosmologies
 *
 * True when Omega is within 0.01 of Planck15's 0.3089 or of WMAP1's 0.25, the two cosmologies of
 * the clustering-mass tables. An Omega near neither still selects the Millennium (WMAP1) table
 * (mimic_sage_interpolate_clustering_mass); sage26_calculate_cooling_budget's init() warns once per
 * run when this is false, as SAGE26 does.
 *
 * @param omega  The run's Omega
 * @return 1 when Omega is near a tabulated cosmology, 0 otherwise
 */
static inline int mimic_sage_clustering_omega_tabulated(const double omega) {
  return fabs(omega - MIMIC_SAGE_TABLE_OMEGA_PLANCK15) < MIMIC_SAGE_TABLE_OMEGA_TOL ||
         fabs(omega - MIMIC_SAGE_TABLE_OMEGA_WMAP1) < MIMIC_SAGE_TABLE_OMEGA_TOL;
}

/** @brief interpolate_clustering_mass's locals, for tests; NULL when not wanted */
struct MimicSageClusteringLocals {
  int uchuu; /**< 1 when the Uchuu table was selected */
  double zz; /**< the redshift after the clamps to [0, 15] */
  int iz;    /**< the lower grid index after its clamps to [0, 29] */
  double fz; /**< the fractional position */
};

/**
 * @brief SAGE26's interpolate_clustering_mass: log10 M_*(z) in log10 Msun
 *
 * The Press-Schechter clustering mass in log10 Msun (not Msun/h), linearly interpolated in a
 * 31-entry table: Uchuu (Planck15) for fabs(Omega - 0.3089) < 0.01, Millennium (WMAP1) otherwise.
 * Both tables are SAGE26's literal arrays, never recomputed. The warning for an Omega near neither
 * table is logged once per run by sage26_calculate_cooling_budget's init(), not here.
 *
 * SAGE parity: the interpolation is the fma(table[iz], 1 - fz, table[iz + 1] * fz) SAGE26
 * computes.
 *
 * @param z       Redshift
 * @param omega   The run's Omega (selects the table)
 * @param locals  Optional locals (may be NULL)
 * @return log10 of the clustering mass in Msun
 */
static inline double
mimic_sage_interpolate_clustering_mass(const double z, const double omega,
                                       struct MimicSageClusteringLocals *locals) {
  static const double mstar_table_z[31] = {
      0.0, 0.5, 1.0, 1.5, 2.0,  2.5,  3.0,  3.5,  4.0,  4.5,  5.0,  5.5,  6.0,  6.5,  7.0, 7.5,
      8.0, 8.5, 9.0, 9.5, 10.0, 10.5, 11.0, 11.5, 12.0, 12.5, 13.0, 13.5, 14.0, 14.5, 15.0};
  /* Millennium / WMAP1 */
  static const double mstar_mill[31] = {
      12.8964, 12.2501, 11.5685, 10.9046, 10.2717, 9.6699, 9.0969, 8.5486, 8.0214, 7.5126, 7.0206,
      6.5435,  6.0794,  5.6266,  5.1842,  4.7514,  4.3276, 3.9122, 3.5045, 3.1039, 2.7098, 2.3217,
      1.9393,  1.5626,  1.1912,  1.0000,  1.0000,  1.0000, 1.0000, 1.0000, 1.0000};
  /* Uchuu / Planck15 */
  static const double mstar_uchuu[31] = {
      12.8028, 12.0672, 11.3101, 10.5795, 9.8831, 9.2194, 8.5834, 7.9701, 7.3764, 6.8002, 6.2389,
      5.6901,  5.1521,  4.6241,  4.1054,  3.5950, 3.0915, 2.5943, 2.1027, 1.6166, 1.1359, 1.0000,
      1.0000,  1.0000,  1.0000,  1.0000,  1.0000, 1.0000, 1.0000, 1.0000, 1.0000};

  const double *table = mstar_mill;
  int uchuu = 0;
  // SAGE parity: an Omega not within 0.01 of 0.3089 takes the Millennium (WMAP1) table, whatever
  // the run's cosmology
  if (fabs(omega - MIMIC_SAGE_TABLE_OMEGA_PLANCK15) < MIMIC_SAGE_TABLE_OMEGA_TOL) {
    table = mstar_uchuu;
    uchuu = 1;
  }

  double zz = z;
  if (zz < mstar_table_z[0])
    zz = mstar_table_z[0];
  if (zz > mstar_table_z[31 - 1])
    zz = mstar_table_z[31 - 1];

  int iz = (int)(zz / 0.5);
  if (iz < 0)
    iz = 0;
  if (iz >= 31 - 1)
    iz = 31 - 2;

  const double fz = (zz - mstar_table_z[iz]) / (mstar_table_z[iz + 1] - mstar_table_z[iz]);

  if (locals != NULL) {
    locals->uchuu = uchuu;
    locals->zz = zz;
    locals->iz = iz;
    locals->fz = fz;
  }
  return fma(table[iz], 1.0 - fz, table[iz + 1] * fz);
}

// ============================================================================
// THE HOT RECIPE UP TO THE AGN STEP
// ============================================================================

/** @brief The cold-stream locals of one CGMrecipeOn 1 hot call */
struct MimicSageColdStreamLocals {
  double z;                   /**< ZZ[snapshot], the current snapshot's redshift */
  double M_shock;             /**< MShockMsun * Hubble_h / 1e10 */
  double mass_ratio;          /**< Mvir / M_shock */
  double log_mstar;           /**< interpolate_clustering_mass(z) */
  double Mstar;               /**< 10^log_mstar * Hubble_h / 1e10 */
  double fMstar;              /**< 3 * Mstar */
  double ratio;               /**< (fMstar / Mvir)^(2/3) * mass_ratio^(4/3) */
  int no_halo;                /**< 1 when Mvir <= 0: no streams, ratio unused */
  int ratio_nonpositive;      /**< 1 when ratio <= 0 */
  double exponent;            /**< log10(ratio) / 0.15 after its clamps; NaN if unused */
  int exponent_capped_high;   /**< 1 when the 300 clamp bound */
  int exponent_capped_low;    /**< 1 when the -300 clamp bound */
  double f_stream_criterion;  /**< f_stream before the cutoff */
  int cutoff;                 /**< 1 when fMstar >= M_shock && mass_ratio > 1 */
  double f_stream;            /**< after the cutoff and the clamps */
  double cold_stream_cooling; /**< f_stream * HotGas / tcool * dt */
  double hot_halo_cooling;    /**< (1 - f_stream) * float(HotGas / Rvir) * ... */
  float mdot_cool;   /**< float(hot_halo_cooling / dt); the recipe leaves the applied rate */
  float mdot_stream; /**< float(cold_stream_cooling / dt); likewise */
};

/**
 * @brief SAGE26's hot-regime cold streams: the cooling mass before the cap
 *
 * Dekel & Birnboim (2006) cold streams: the stream fraction is a logistic function of the halo mass
 * relative to the shock mass and the clustering mass, switched off above the shock mass once
 * f M_* reaches it. A galaxy with Mvir <= 0 (an orphan, which keeps the regime it had at infall)
 * has no halo to accrete through and gets no streams. Reads the redshift of the snapshot being
 * evolved to, ZZ[snapshot], never the galaxy's stored SnapNum; a snapshot outside the run's
 * redshift table is refused with an error naming it. HotGas, Rvir and Mvir are SAGE26's floats. The
 * float mdot rates, before the reservoir cap and the AGN suppression, are returned in s->mdot_cool
 * and s->mdot_stream, and the calling recipe replaces them by the applied rates
 * (mimic_sage_cooling_recipe_hot scales both by the cap and the suppression together;
 * mimic_sage_published_hot_cooling, whose heating does not reduce the streams, forms its own); no
 * galaxy field is written.
 *
 * @param params          Run configuration (ZZ, Snaplistlen, Omega, Hubble_h)
 * @param snapshot        The snapshot being evolved to (ctx->snapshot_number)
 * @param mshock_msun     MShockMsun, the shock mass in physical Msun
 * @param mvir            SAGE26's float Mvir
 * @param hot_gas         HotGas
 * @param rvir            SAGE26's float Rvir
 * @param tcool           The hot recipe's tcool, the float Rvir / Vvir widened
 * @param rcool           The uncapped cooling radius
 * @param dt              Substep interval
 * @param s               Output: the stream locals
 * @param cooling_out     Output: cold_stream_cooling + hot_halo_cooling
 * @return 0, or -1 when the snapshot has no redshift
 */
static inline int mimic_sage_cold_stream_cooling(
    const struct MimicConfig *params, const int snapshot, const double mshock_msun,
    const float mvir, const float hot_gas, const float rvir, const double tcool, const double rcool,
    const double dt, struct MimicSageColdStreamLocals *s, double *cooling_out) {
  double z;
  if (mimic_sage_fire_snapshot_redshift(params, snapshot, &z) != 0) {
    ERROR_LOG("Cold streams: the snapshot being evolved to, %d, has no redshift", snapshot);
    return -1;
  }
  s->z = z;

  /* The shock mass in code units, 1e10 Msun/h */
  const double M_shock = mshock_msun * params->Hubble_h / 1.0e10;
  const double mass_ratio = mvir / M_shock;

  /* The clustering mass in code units and the stream criterion's mass ratio */
  const double log_mstar = mimic_sage_interpolate_clustering_mass(z, params->Omega, NULL);
  const double Mstar = mimic_sage_exp10(log_mstar) * params->Hubble_h / 1.0e10;
  const double fMstar = MIMIC_SAGE_DB06_STREAM_MASS_FACTOR * Mstar;
  const double ratio = pow(fMstar / mvir, 2.0 / 3.0) * pow(mass_ratio, 4.0 / 3.0);

  s->M_shock = M_shock;
  s->mass_ratio = mass_ratio;
  s->log_mstar = log_mstar;
  s->Mstar = Mstar;
  s->fMstar = fMstar;
  s->ratio = ratio;
  s->exponent = NAN;
  s->exponent_capped_high = 0;
  s->exponent_capped_low = 0;

  double f_stream;
  s->no_halo = 0;
  s->ratio_nonpositive = 0;
  if (mvir <= 0.0) {
    /* ratio is 0 * inf = NaN here */
    s->no_halo = 1;
    f_stream = 0.0;
  } else if (ratio <= 0.0) {
    s->ratio_nonpositive = 1;
    f_stream = 1.0;
  } else {
    double exponent = log10(ratio) / MIMIC_SAGE_STREAM_THRESHOLD_WIDTH_DEX;
    if (exponent > 300.0) {
      exponent = 300.0;
      s->exponent_capped_high = 1;
    }
    if (exponent < -300.0) {
      exponent = -300.0;
      s->exponent_capped_low = 1;
    }
    s->exponent = exponent;
    f_stream = 1.0 / (1.0 + mimic_sage_exp10(exponent));
  }
  s->f_stream_criterion = f_stream;

  // Streams are switched off for a halo above the shock mass once f M_* reaches it, a step at
  // z_crit (Dekel & Birnboim's own regime boundary)
  s->cutoff = 0;
  if (fMstar >= M_shock && mass_ratio > 1.0) {
    f_stream = 0.0;
    s->cutoff = 1;
  }

  if (f_stream > 1.0)
    f_stream = 1.0;
  if (f_stream < 0.0)
    f_stream = 0.0;
  s->f_stream = f_stream;

  /* HotGas / Rvir is a float division */
  const double cold_stream_cooling = f_stream * hot_gas / tcool * dt;
  const double hot_halo_cooling =
      (1.0 - f_stream) * (hot_gas / rvir) * (rcool / (2.0 * tcool)) * dt;

  // The float rates before the cap and any AGN heating; the recipe leaves the applied rates here
  s->mdot_cool = (float)(hot_halo_cooling / dt);
  s->mdot_stream = (float)(cold_stream_cooling / dt);
  s->cold_stream_cooling = cold_stream_cooling;
  s->hot_halo_cooling = hot_halo_cooling;

  *cooling_out = cold_stream_cooling + hot_halo_cooling;
  return 0;
}

/** @brief SAGE26's locals of cooling_recipe_hot up to the AGN step */
struct MimicSageHotCoolingLocals {
  int path;              /**< SAGE_COOLING_PATH_* */
  double tcool;          /**< float Rvir / Vvir widened; 0 on the outer guard */
  double lambda;         /**< the cooling function; NaN when not formed */
  double x;              /**< PROTONMASS * BOLTZMANN * temp / lambda in code units */
  double rcool;          /**< the uncapped cooling radius */
  int branch;            /**< MIMIC_SAGE_HOT_BRANCH_* */
  double cooling_precap; /**< the branch's cooling mass before the cap; 0 when not formed */
  int cap;               /**< MIMIC_SAGE_CAP_* */
  struct MimicSageColdStreamLocals stream; /**< valid only for MIMIC_SAGE_HOT_BRANCH_STREAMS */
};

/**
 * @brief SAGE26's cooling_recipe_hot up to the AGN step: the post-cap cooling mass
 *
 * Writes tcool and tff (in Gyr/h) and RcoolToRvir as SAGE26 does: tcool 0 and RcoolToRvir -1 at
 * entry, then rcool / Rvir once the cooling radius is formed, so an early return leaves -1. The
 * cooling radius is where the isothermal hot gas reaches rho_rcool = x / tcool * (1.5 * 0.59) /
 * Hubble_h, the density whose cooling time is the code-unit tcool. Mvir, Rvir and Vvir are read
 * as SAGE26's floats. With CGMrecipeOn 0 the cooling mass is the rapid or static branch of an
 * isothermal hot halo; with 1 it is the cold streams, which read the redshift of the snapshot
 * being evolved to and can refuse it. The streams' float mdot rates, before the cap and the AGN
 * suppression, are returned in l->stream, never written to the galaxy. On the -1 return l->path is
 * SAGE_COOLING_PATH_NOT_EVALUATED and the stream locals are zero (the refusal is the streams' first
 * step).
 *
 * @param halo           Halo whose galaxy cools (galaxy not NULL)
 * @param params         Run configuration
 * @param snapshot       The snapshot being evolved to (ctx->snapshot_number); read only with
 *                       CGMrecipeOn 1
 * @param dt             Substep interval, SAGE26's deltaT / effective_steps
 * @param cgm_recipe_on  CGMrecipeOn (0 or 1)
 * @param mshock_msun    MShockMsun (read only with CGMrecipeOn 1)
 * @param l              Output: SAGE26's locals and the return path
 * @param cooling_out    Output: the post-cap, pre-suppression cooling mass (0 on early returns)
 * @return 0, or -1 when the streams refuse the snapshot
 */
static inline int mimic_sage_hot_cooling_budget(struct Halo *halo, const struct MimicConfig *params,
                                                const int snapshot, const double dt,
                                                const int cgm_recipe_on, const double mshock_msun,
                                                struct MimicSageHotCoolingLocals *l,
                                                double *cooling_out) {
  struct GalaxyData *galaxy = halo->galaxy;
  const float rvir = (float)halo->Rvir;
  const float vvir = (float)halo->Vvir;
  double coolingGas;

  l->tcool = 0.0;
  l->lambda = NAN;
  l->x = 0.0;
  l->rcool = 0.0;
  l->branch = MIMIC_SAGE_HOT_BRANCH_NONE;
  l->cooling_precap = 0.0;
  l->cap = MIMIC_SAGE_CAP_NOT_REACHED;
  memset(&l->stream, 0, sizeof(l->stream));
  *cooling_out = 0.0;

  galaxy->tcool = 0.0f;
  galaxy->RcoolToRvir = -1.0f; /* set below once the cooling radius is formed */

  if (!(galaxy->HotGas > 0.0 && vvir > 0.0)) {
    l->path = SAGE_COOLING_PATH_OUTER_GUARD;
    return 0;
  }

  // tcool is the float Rvir / Vvir widened, used by every cooling branch
  const double tcool = rvir / vvir;
  const double tff = M_SQRT2 * tcool;
  l->tcool = tcool;

  // The diagnostics are stored in Gyr/h, with the CGM recipe's conversion; the physics below
  // keeps the code-unit tcool
  galaxy->tcool = (float)(tcool * params->UnitTime_in_s / SAGE_SEC_PER_GIGAYEAR);
  galaxy->tff = (float)(tff * params->UnitTime_in_s / SAGE_SEC_PER_GIGAYEAR);

  const double temp = SAGE_TVIR_K_PER_SQKMS * vvir * vvir; // T_vir in Kelvin

  // The float MetalsHotGas / HotGas is a float division, as in SAGE26
  double logZ = -10.0;
  if (galaxy->MetalsHotGas > 0) {
    logZ = log10(galaxy->MetalsHotGas / galaxy->HotGas);
  }

  const double lambda = get_metaldependent_cooling_rate(log10(temp), logZ);
  l->lambda = lambda;

  // SAGE parity: with CGMrecipeOn 0 the lambda <= 0 and rho_rcool <= 0 early returns skip the
  // CoolingRate store, so CoolingRate keeps its earlier value
  if (lambda <= 0.0) {
    l->path = SAGE_COOLING_PATH_LAMBDA;
    return 0;
  }

  double x = PROTONMASS * BOLTZMANN * temp / lambda;         // sec g/cm^3
  x /= (params->UnitDensity_in_cgs * params->UnitTime_in_s); // internal units
  // The density whose cooling time 1.5 mu x / rho equals tcool (3/2 mu for an ionised gas). The
  // unit system carries no h while masses are 1e10 Msun/h and lengths Mpc/h, so a code density is
  // rho / h^2 and a code time t * h, and the code-unit cooling time carries a factor 1/h
  const double rho_rcool = x / tcool * (1.5 * MIMIC_SAGE_MU_IONISED) / params->Hubble_h;
  l->x = x;

  if (rho_rcool <= 0.0) {
    l->path = SAGE_COOLING_PATH_RHO_RCOOL;
    return 0;
  }

  // An isothermal density profile for the hot gas
  const double rho0 = galaxy->HotGas / (4 * M_PI * rvir);
  const double rcool = sqrt(rho0 / rho_rcool);
  l->rcool = rcool;

  galaxy->RcoolToRvir = rcool / rvir;

  if (cgm_recipe_on == 0) {
    // rcool is uncapped, and the rapid and static branches are discontinuous by a factor 2 at
    // rcool == Rvir
    if (rcool > rvir) {
      coolingGas = galaxy->HotGas / tcool * dt;
      l->branch = MIMIC_SAGE_HOT_BRANCH_RAPID;
    } else {
      // HotGas / Rvir is a float division, as in SAGE26
      coolingGas = (galaxy->HotGas / rvir) * (rcool / (2.0 * tcool)) * dt;
      l->branch = MIMIC_SAGE_HOT_BRANCH_STATIC;
    }
  } else {
    l->path = SAGE_COOLING_PATH_NOT_EVALUATED; /* the value a snapshot refusal leaves */
    if (mimic_sage_cold_stream_cooling(params, snapshot, mshock_msun, (float)halo->Mvir,
                                       galaxy->HotGas, rvir, tcool, rcool, dt, &l->stream,
                                       &coolingGas) != 0) {
      return -1;
    }
    l->branch = MIMIC_SAGE_HOT_BRANCH_STREAMS;
  }
  l->cooling_precap = coolingGas;

  if (coolingGas > galaxy->HotGas) {
    coolingGas = galaxy->HotGas;
    l->cap = MIMIC_SAGE_CAP_RESERVOIR;
  } else {
    if (coolingGas < 0.0) {
      coolingGas = 0.0;
      l->cap = MIMIC_SAGE_CAP_FLOOR;
    } else {
      l->cap = MIMIC_SAGE_CAP_NONE;
    }
  }

  l->path = SAGE_COOLING_PATH_TAIL;
  *cooling_out = coolingGas;
  return 0;
}

// ============================================================================
// BULK CGM COOLING
// ============================================================================

/**
 * @brief SAGE26's cgm_gas_density: the CGM's density at radius r
 *
 * The Carr et al. (2023) profile the CGM cooling recipe assumes, rho0 (r / r0)^-alpha with
 * r0 = 0.1 Rvir, normalised so CGMgas fills r0 < r < Rvir: rho0 = CGMgas / (4 pi r0^3 I_M) with
 * I_M = ((Rvir / r0)^(3 - alpha) - 1) / (3 - alpha). The density is rho0 at r <= r0 and 0 beyond
 * Rvir, and 0 when CGMgas or Rvir is not positive. The float Rvir and CGMgas are widened to double.
 *
 * @param r        Radius (the units of Rvir)
 * @param rvir     The halo's Rvir, as SAGE26's float
 * @param cgm_gas  The halo's CGMgas, as SAGE26's float
 * @return The density (CGMgas units per Rvir units cubed)
 */
static inline double mimic_sage_cgm_gas_density(const double r, const float rvir,
                                                const float cgm_gas) {
  if (cgm_gas <= 0.0 || rvir <= 0.0 || r > rvir) {
    return 0.0;
  }
  const double alpha = MIMIC_SAGE_CGM_PROFILE_ALPHA;
  const double r0 = MIMIC_SAGE_CGM_PROFILE_R0_FRAC * rvir;
  const double I_M = (pow(MIMIC_SAGE_CGM_PROFILE_RVIR_OVER_R0, 3.0 - alpha) - 1.0) / (3.0 - alpha);
  const double rho0 = cgm_gas / (4.0 * M_PI * r0 * r0 * r0 * I_M);
  return (r <= r0) ? rho0 : rho0 * pow(r / r0, -alpha);
}

/** @brief SAGE26's locals of cooling_recipe_cgm */
struct MimicSageCgmCoolingLocals {
  int entered;           /**< CGMgas > 0 && Vvir > 0 && Mvir > 0 && Rvir > 0 */
  int lambda_positive;   /**< lambda > 0; -1 when not entered */
  double lambda;         /**< the cooling function; NaN when not formed */
  double x;              /**< as the hot recipe's; NaN when not formed */
  double rho0;           /**< CGMgas / (4 pi r0^3 I_M); NaN when not formed */
  double rho_eff;        /**< rho0 * (I_cool / I_M); NaN when not formed */
  double tcool;          /**< (x / rho_eff) * (1.5 * 0.59) / Hubble_h; NaN when not formed */
  double g_accel;        /**< G * Mvir / float(Rvir * Rvir); NaN when not formed */
  double tff;            /**< sqrt(2 Rvir / g_accel); NaN when not formed */
  double cooling_precap; /**< (CGMgas / (tcool + tff)) * dt; NaN when not formed */
  int cap;               /**< MIMIC_SAGE_CAP_* */
};

/**
 * @brief SAGE26's cooling_recipe_cgm before its tail: the post-cap CGM cooling mass
 *
 * Carr et al. (2023) bulk cooling of the CGM pair: logZ = -10 unless MetalsCGMgas > 0, the cooling
 * function, the lambda > 0 guard, a power-law profile with alpha 1.4 and r0 = 0.1 Rvir, the volume
 * integrals, rho0, rho_eff, tcool (with the factor 1/h that puts it in code time units) and tff,
 * each written to its float diagnostic with the hot recipe's time conversion (so each is stored in
 * Gyr/h), and the cap to CGMgas and floor at zero. The recipe is entered only with positive
 * CGMgas, Vvir, Mvir and Rvir, so an orphan (Mvir 0) writes nothing, and neither RcoolToRvir nor
 * Rheat is read or written. A positive CGMgas with a failed Vvir, Mvir, Rvir or lambda guard writes
 * nothing.
 *
 * @param halo    Halo whose galaxy cools (galaxy not NULL)
 * @param params  Run configuration (G, Hubble_h, UnitDensity_in_cgs, UnitTime_in_s)
 * @param dt      Substep interval
 * @param l       Output: SAGE26's locals
 * @return The post-cap CGM cooling mass (0 when not formed)
 */
static inline double mimic_sage_cgm_cooling_budget(struct Halo *halo,
                                                   const struct MimicConfig *params,
                                                   const double dt,
                                                   struct MimicSageCgmCoolingLocals *l) {
  struct GalaxyData *galaxy = halo->galaxy;
  const float mvir = (float)halo->Mvir;
  const float rvir = (float)halo->Rvir;
  const float vvir = (float)halo->Vvir;
  double coolingGas = 0.0;

  l->entered = 0;
  l->lambda_positive = -1;
  l->lambda = NAN;
  l->x = NAN;
  l->rho0 = NAN;
  l->rho_eff = NAN;
  l->tcool = NAN;
  l->g_accel = NAN;
  l->tff = NAN;
  l->cooling_precap = NAN;
  l->cap = MIMIC_SAGE_CAP_NOT_REACHED;

  // SAGE parity: when this guard fails, the CGM recipe writes neither tcool nor tff, so they keep
  // their earlier values; a hot call first (hot gas) zeroes tcool at its top (0 if Vvir <= 0), and
  // with a positive hot tcool the regime-aware wrapper restores it and sets tff to -1
  if (galaxy->CGMgas > 0.0 && vvir > 0.0 && mvir > 0.0 && rvir > 0.0) {
    l->entered = 1;
    const double temp = SAGE_TVIR_K_PER_SQKMS * vvir * vvir; // T_vir in Kelvin

    // The float MetalsCGMgas / CGMgas is a float division, as in SAGE26
    double logZ = -10.0;
    if (galaxy->MetalsCGMgas > 0) {
      logZ = log10(galaxy->MetalsCGMgas / galaxy->CGMgas);
    }

    const double lambda = get_metaldependent_cooling_rate(log10(temp), logZ);
    l->lambda = lambda;
    l->lambda_positive = (lambda > 0.0) ? 1 : 0;

    if (lambda > 0.0) {
      double x = PROTONMASS * BOLTZMANN * temp / lambda;
      x /= (params->UnitDensity_in_cgs * params->UnitTime_in_s);

      // Carr et al. (2023) profile constants: alpha, r0 and Rvir / r0
      const double alpha = MIMIC_SAGE_CGM_PROFILE_ALPHA;
      const double r0 = MIMIC_SAGE_CGM_PROFILE_R0_FRAC * rvir;
      const double ratio = MIMIC_SAGE_CGM_PROFILE_RVIR_OVER_R0;
      const double I_M = (pow(ratio, 3.0 - alpha) - 1.0) / (3.0 - alpha);
      const double I_cool = (pow(ratio, 3.0 - 2.0 * alpha) - 1.0) / (3.0 - 2.0 * alpha);

      const double rho0 = galaxy->CGMgas / (4.0 * M_PI * r0 * r0 * r0 * I_M);
      const double rho_eff = rho0 * (I_cool / I_M);
      // The cooling time 1.5 mu x / rho_eff in code time units: as for the hot recipe's density,
      // a code density is rho / h^2 and a code time t * h, so it carries a factor 1/h
      const double tcool = (x / rho_eff) * (1.5 * MIMIC_SAGE_MU_IONISED) / params->Hubble_h;

      // Rvir * Rvir is a float product
      const double g_accel = params->G * mvir / (rvir * rvir);
      const double tff = sqrt(2.0 * rvir / g_accel);

      // The diagnostics take the hot recipe's conversion, so both are stored in Gyr/h
      galaxy->tcool = (float)(tcool * params->UnitTime_in_s / SAGE_SEC_PER_GIGAYEAR);
      galaxy->tff = (float)(tff * params->UnitTime_in_s / SAGE_SEC_PER_GIGAYEAR);

      // Carr et al. (2023) bulk cooling, with tcool and tff in the same code time units
      coolingGas = (galaxy->CGMgas / (tcool + tff)) * dt;
      l->cooling_precap = coolingGas;

      if (coolingGas > galaxy->CGMgas) {
        coolingGas = galaxy->CGMgas;
        l->cap = MIMIC_SAGE_CAP_RESERVOIR;
      } else if (coolingGas < 0.0) {
        coolingGas = 0.0;
        l->cap = MIMIC_SAGE_CAP_FLOOR;
      } else {
        l->cap = MIMIC_SAGE_CAP_NONE;
      }

      l->x = x;
      l->rho0 = rho0;
      l->rho_eff = rho_eff;
      l->tcool = tcool;
      l->g_accel = g_accel;
      l->tff = tff;
    }
  }
  return coolingGas;
}

// ============================================================================
// RADIO-MODE AGN ACCRETION
// ============================================================================

/**
 * @brief Bondi-Hoyle accretion recipe (Bondi 1952), AGNrecipe 2
 *
 * SAGE26's Bondi branch of agn_accretion_compute, with x carried from the cooling budget rather
 * than recomputed from the cooling function. The unit system carries no h while the black-hole
 * mass is 1e10 Msun/h, so G x BlackHoleMass is h times the code-unit rate: the x factor of the
 * product is divided by Hubble_h, as SAGE26 writes it; x itself, the carried CoolingX, is not.
 */
static inline double mimic_sage_agn_rate_bondi(const double black_hole_mass, const double x,
                                               const double efficiency,
                                               const struct MimicConfig *run_params) {
  return (2.5 * M_PI * run_params->G) * (0.375 * 0.6 * x / run_params->Hubble_h) * black_hole_mass *
         efficiency;
}

/**
 * @brief The Eddington accretion rate, in code units
 *
 * L_edd = 1.3e38 erg/s per Msun, radiative efficiency 0.1, c^2 = 9e10 (km/s)^2.
 */
static inline double mimic_sage_agn_rate_eddington(const double black_hole_mass,
                                                   const struct MimicConfig *params) {
  return (1.3e38 * black_hole_mass * 1e10 / params->Hubble_h) /
         (params->UnitEnergy_in_cgs / params->UnitTime_in_s) / (0.1 * 9.0e10);
}

/**
 * @brief SAGE26's agn_accretion_compute: accreted mass, heating mass and the uncapped accretion
 *
 * The Bondi accretion rate, the Eddington cap, the reservoir cap, the heating
 * coefficient and the cap of heating to the suppressed cooling mass, in SAGE26's
 * order and with its Vvir > 0 and AGNcoeff > 0 guards. Reads no field it writes. The heating
 * coefficient uses SAGE26's float Vvir. Only the Bondi branch is implemented: its readers refuse
 * every AGNrecipe but 0 and 2 (shared/sage_agn_recipe.h), and none calls this with 0.
 * The uncapped accretion is the accreted mass after the Eddington and reservoir caps and before
 * the heating cap, a diagnostic no recipe reads.
 *
 * @param halo            Halo whose galaxy accretes (galaxy not NULL)
 * @param agn_recipe      AGNrecipe (only 2 reaches here and forms the Bondi rate; no rate is
 *                        formed for any other value, where SAGE26 forms the empirical rate for
 *                        anything but 2 and 3)
 * @param efficiency      RadioModeEfficiency
 * @param dt              Substep interval
 * @param x               SAGE26's x of the calling recipe
 * @param coolingGas      The suppressed cooling mass
 * @param reservoir_mass  The reservoir accreted from, HotGas
 * @param params          Run configuration
 * @param accreted_out    Output: the accreted mass
 * @param heating_out     Output: the heating mass
 * @param uncapped_out    Output: the accreted mass before the heating cap
 */
static inline void mimic_sage_agn_accretion_compute(const struct Halo *halo, const int agn_recipe,
                                                    const double efficiency, const double dt,
                                                    const double x, const double coolingGas,
                                                    const double reservoir_mass,
                                                    const struct MimicConfig *params,
                                                    double *accreted_out, double *heating_out,
                                                    double *uncapped_out) {
  const double black_hole_mass = halo->galaxy->BlackHoleMass;
  const double vvir = (float)halo->Vvir;

  double AGNrate = 0.0;
  if (agn_recipe == MIMIC_SAGE_AGN_RECIPE_BONDI) {
    AGNrate = mimic_sage_agn_rate_bondi(black_hole_mass, x, efficiency, params);
  }

  // Eddington-limited accretion
  const double EDDrate = mimic_sage_agn_rate_eddington(black_hole_mass, params);
  if (AGNrate > EDDrate)
    AGNrate = EDDrate;

  double AGNaccreted = AGNrate * dt;
  if (AGNaccreted > reservoir_mass)
    AGNaccreted = reservoir_mass;
  *uncapped_out = AGNaccreted;

  // Heating coefficient 1.34e5 km/s = sqrt(2 eta c^2)
  double AGNheating = 0.0;
  if (vvir > 0.0) {
    const double AGNcoeff = (1.34e5 / vvir) * (1.34e5 / vvir);
    AGNheating = AGNcoeff * AGNaccreted;
    // Limit heating to the available cooling mass
    if (AGNheating > coolingGas && AGNcoeff > 0.0) {
      AGNaccreted = coolingGas / AGNcoeff;
      AGNheating = coolingGas;
    }
  }

  *accreted_out = AGNaccreted;
  *heating_out = AGNheating;
}

// ============================================================================
// RADIO-MODE AGN HEATING
// ============================================================================

/** @brief The locals of one do_AGN_heating call, for tests */
struct MimicSageAgnLocals {
  int suppressed; /**< 1 when the radius suppression formula ran, 0 when zeroed */
  int saturated;  /**< 1 when the CGMrecipeOn 1 saturation zeroed it (Rheat >= 0.99 rcool) */
  double cooling_gas_suppressed; /**< after the suppression */
  int reservoir_positive;        /**< HotGas was positive */
  double accreted;               /**< agn_accretion_compute's AGNaccreted; 0 when not formed */
  double heating;                /**< its AGNheating; 0 when not formed */
  double uncapped;               /**< its accretion before the heating cap; 0 when not formed */
  int ratchet_raised;            /**< 1 when the ratchet raised Rheat */
};

/** @brief Whether SAGE26's heating-radius suppression applies */
static inline int mimic_sage_agn_suppression_applies(const float rheat, const double rcool,
                                                     const int cgm_recipe_on, int *saturated) {
  // The cooling mass is suppressed only by the heating radius from earlier events; Rheat >= rcool
  // suppresses it completely, and with CGMrecipeOn 1 so does Rheat >= 0.99 * rcool
  if (rheat < rcool && !(cgm_recipe_on == 1 && rheat >= MIMIC_SAGE_RHEAT_SATURATION * rcool)) {
    *saturated = 0;
    return 1;
  }
  *saturated = (rheat < rcool) ? 1 : 0;
  return 0;
}

/**
 * @brief SAGE26's do_AGN_heating: suppress the cooling mass, grow the BH from the hot pair
 *
 * The heating-radius suppression, the accretion from the hot pair, the radio-mode accretion
 * outputs (RadioModeBHaccretionMass after the heating cap, RadioModeBHaccretionMassUncapped
 * before it), the radius ratchet and the Heating energy. Rheat is not capped to Rvir: the ratchet
 * can raise it up to rcool, which exceeds Rvir in a halo whose corona cools rapidly. Vvir is read
 * as SAGE26's float.
 *
 * @param halo           Halo whose galaxy is heated (galaxy not NULL)
 * @param params         Run configuration
 * @param agn_recipe     AGNrecipe
 * @param efficiency     RadioModeEfficiency
 * @param cgm_recipe_on  CGMrecipeOn (0 or 1)
 * @param dt             Substep interval, SAGE26's deltaT / effective_steps
 * @param coolingGas     Post-cap cooling mass of the hot recipe (positive)
 * @param x              SAGE26's x of the hot recipe
 * @param rcool          SAGE26's rcool of the hot recipe
 * @param l              Optional locals (may be NULL)
 * @return The radius-suppressed cooling mass
 */
static inline double
mimic_sage_do_agn_heating_hot(struct Halo *halo, const struct MimicConfig *params,
                              const int agn_recipe, const double efficiency,
                              const int cgm_recipe_on, const double dt, double coolingGas,
                              const double x, const double rcool, struct MimicSageAgnLocals *l) {
  struct GalaxyData *galaxy = halo->galaxy;
  const float vvir = (float)halo->Vvir;
  struct MimicSageAgnLocals local;
  if (l == NULL)
    l = &local;

  l->accreted = 0.0;
  l->heating = 0.0;
  l->uncapped = 0.0;
  l->ratchet_raised = 0;

  l->suppressed =
      mimic_sage_agn_suppression_applies(galaxy->Rheat, rcool, cgm_recipe_on, &l->saturated);
  if (l->suppressed) {
    coolingGas = (1.0 - galaxy->Rheat / rcool) * coolingGas;
  } else {
    coolingGas = 0.0;
  }
  l->cooling_gas_suppressed = coolingGas;

  l->reservoir_positive = (galaxy->HotGas > 0.0) ? 1 : 0;
  if (galaxy->HotGas > 0.0) {
    double AGNaccreted, AGNheating, AGNuncapped;
    mimic_sage_agn_accretion_compute(halo, agn_recipe, efficiency, dt, x, coolingGas,
                                     galaxy->HotGas, params, &AGNaccreted, &AGNheating,
                                     &AGNuncapped);
    l->accreted = AGNaccreted;
    l->heating = AGNheating;
    l->uncapped = AGNuncapped;

    // Metallicity of the hot gas before the accretion is drawn from it
    const double metallicity = mimic_get_metallicity(galaxy->HotGas, galaxy->MetalsHotGas);
    galaxy->BlackHoleMass += AGNaccreted;
    galaxy->RadioModeBHaccretionMass += AGNaccreted;
    galaxy->RadioModeBHaccretionMassUncapped += AGNuncapped;
    galaxy->HotGas -= AGNaccreted;
    galaxy->MetalsHotGas -= metallicity * AGNaccreted;

    // The heating radius ratchet: it only grows
    if (galaxy->Rheat < rcool && coolingGas > 0.0) {
      const double rheat_new = (AGNheating / coolingGas) * rcool;
      if (rheat_new > galaxy->Rheat) {
        galaxy->Rheat = rheat_new;
        l->ratchet_raised = 1;
      }
    }

    // Heating energy, accumulated undivided; sage26_finalize_cooling_heating
    // normalises it once per snapshot
    if (AGNheating > 0.0)
      galaxy->Heating += 0.5 * AGNheating * vvir * vvir;
  }

  // The AGN heating is not subtracted from the cooling mass a second time; the returned mass is
  // the radius-suppressed one
  return coolingGas;
}

// ============================================================================
// THE RECIPES' TAIL AND THE CLASSIC TRANSFER
// ============================================================================

/**
 * @brief Cooling energy, accumulated undivided
 *
 * sage26_finalize_cooling_heating normalises it once per snapshot. Vvir is SAGE26's float.
 */
static inline void mimic_sage_cooling_energy(struct GalaxyData *galaxy, const float vvir,
                                             const double coolingGas) {
  if (coolingGas > 0.0) {
    galaxy->Cooling += 0.5 * coolingGas * vvir * vvir;
  }
}

/**
 * @brief CoolingRate from a cooled mass, in Msun/Gyr
 *
 * (mass / dt) * 1.0e10 * SEC_PER_GIGAYEAR / UnitTime_in_s narrowed to float, SAGE26's
 * cooling_rate_msun_per_gyr: the mass unit is 1e10 Msun/h and the time unit UnitTime_in_s / h, so
 * the factors of h cancel and the rate is the true Msun/Gyr rate; 0 for a non-positive dt.
 */
static inline float mimic_sage_cooling_rate(const double coolingGas, const double dt,
                                            const struct MimicConfig *params) {
  return (dt > 0.0)
             ? (float)((coolingGas / dt) * 1.0e10 * SAGE_SEC_PER_GIGAYEAR / params->UnitTime_in_s)
             : 0.0f;
}

/**
 * @brief SAGE26's cool_gas_onto_galaxy: move the cooled mass from hot to cold gas
 *
 * Below the hot reservoir the mass moves with the hot gas's metallicity; at or above it the whole
 * hot reservoir, metals included, moves. The CGMrecipeOn 0 transfer.
 */
static inline void mimic_sage_cool_gas_onto_galaxy(struct GalaxyData *galaxy,
                                                   const double coolingGas) {
  if (coolingGas > 0.0) {
    if (coolingGas < galaxy->HotGas) {
      const double metallicity = mimic_get_metallicity(galaxy->HotGas, galaxy->MetalsHotGas);
      galaxy->ColdGas += coolingGas;
      galaxy->MetalsColdGas += metallicity * coolingGas;
      galaxy->HotGas -= coolingGas;
      galaxy->MetalsHotGas -= metallicity * coolingGas;
    } else {
      galaxy->ColdGas += galaxy->HotGas;
      galaxy->MetalsColdGas += galaxy->MetalsHotGas;
      galaxy->HotGas = 0.0;
      galaxy->MetalsHotGas = 0.0;
    }
  }
}

// ============================================================================
// THE TWO RECIPES AS SAGE26 COMPOSES THEM
// ============================================================================

/** @brief The AGN configuration of the hot recipe */
struct MimicSageAgnConfig {
  int recipe;            /**< AGNrecipe (0 off) */
  double efficiency;     /**< RadioModeEfficiency */
  int published_heating; /**< PublishedRadioHeating: 1 selects mimic_sage_published_hot_cooling,
                            which the caller calls in place of mimic_sage_cooling_recipe_hot */
};

/**
 * @brief SAGE26's cooling_recipe_hot, with its AGN call and its tail, except the mdot stores
 *
 * The budget, do_AGN_heating when AGNrecipe > 0 and the post-cap mass is positive, the Cooling
 * energy, the cold-stream rates scaled to the applied rate, and CoolingRate on the paths that reach
 * the tail (the normal tail and the outer guard; the two early returns leave it). The one exception
 * to SAGE26's routine: its galaxy writes of mdot_cool and mdot_stream are not made; their float
 * values are returned in l->stream for the caller. On the cold-stream branch with a positive
 * pre-cap mass both are multiplied by the applied mass over the pre-cap mass, after the reservoir
 * cap and the AGN suppression, each widened to double and narrowed back to float; the rapid and
 * static branches leave them 0.
 *
 * On the -1 return *cooling_out is 0 and the galaxy holds the budget's partial writes made before
 * the refusal (tcool, tff and RcoolToRvir; mimic_sage_hot_cooling_budget); the caller fails the
 * run, so no later step reads them.
 *
 * @param snapshot    The snapshot being evolved to (ctx->snapshot_number), passed to the budget
 * @param agn_locals  Optional AGN locals (may be NULL); suppressed is -1 when AGN did not run
 * @param cooling_out Output: the mass SAGE26 returns (0 on the -1 return)
 * @return 0, or -1 when the streams refuse the snapshot
 */
static inline int
mimic_sage_cooling_recipe_hot(struct Halo *halo, const struct MimicConfig *params,
                              const int snapshot, const struct MimicSageAgnConfig *agn,
                              const int cgm_recipe_on, const double mshock_msun, const double dt,
                              struct MimicSageHotCoolingLocals *l,
                              struct MimicSageAgnLocals *agn_locals, double *cooling_out) {
  double coolingGas = 0.0;
  *cooling_out = 0.0;
  if (agn_locals != NULL)
    agn_locals->suppressed = -1;
  if (mimic_sage_hot_cooling_budget(halo, params, snapshot, dt, cgm_recipe_on, mshock_msun, l,
                                    &coolingGas) != 0) {
    return -1;
  }
  *cooling_out = coolingGas;
  if (l->path != SAGE_COOLING_PATH_TAIL && l->path != SAGE_COOLING_PATH_OUTER_GUARD) {
    return 0; /* the early returns skip the tail */
  }
  if (l->path == SAGE_COOLING_PATH_TAIL) {
    if (agn->recipe > 0 && coolingGas > 0.0) {
      coolingGas =
          mimic_sage_do_agn_heating_hot(halo, params, agn->recipe, agn->efficiency, cgm_recipe_on,
                                        dt, coolingGas, l->x, l->rcool, agn_locals);
    }
    mimic_sage_cooling_energy(halo->galaxy, (float)halo->Vvir, coolingGas);

    // The stream and quasi-static rates as applied: both scaled by the factor the reservoir cap and
    // the AGN suppression applied to their sum
    if (l->branch == MIMIC_SAGE_HOT_BRANCH_STREAMS && l->cooling_precap > 0.0) {
      const double applied = coolingGas / l->cooling_precap;
      l->stream.mdot_cool = (float)(l->stream.mdot_cool * applied);
      l->stream.mdot_stream = (float)(l->stream.mdot_stream * applied);
    }
  }
  halo->galaxy->CoolingRate = mimic_sage_cooling_rate(coolingGas, dt, params);
  *cooling_out = coolingGas;
  return 0;
}

/**
 * @brief The hot recipe with the radio-mode heating radius and the cold streams as published
 *
 * Croton et al. (2016) equations 16 to 20, with the cold streams of SAGE26 Paper I (Bradley et al.
 * 2026) equations 19, 20 and 23. The heating is measured against the radiative cooling rate alone,
 * not against a cooling already reduced by the heating radius; the radius acts in the substep it
 * is formed in, and on the radiative cooling only, so the cold streams flow whatever the heating.
 * All rates are taken from the galaxy as the recipe receives it:
 *
 *   S        = f HotGas / t_dyn
 *   C        = (1 - f) (HotGas / Rvir) rcool / (2 t_dyn)
 *   A        = min(Bondi, Eddington, C / b)
 *   Rheat    = max(Rheat, rcool * b A / C)
 *   accreted = min(A dt, HotGas)
 *   cooled   = min(HotGas - accreted, dt (S + C max(0, 1 - Rheat / rcool))), with the new Rheat
 *
 *   BlackHoleMass                    += accreted
 *   HotGas                           -= accreted
 *   MetalsHotGas                     -= Z accreted, or all of it when accreted is all of HotGas
 *   RadioModeBHaccretionMass         += accreted
 *   RadioModeBHaccretionMassUncapped += min(min(Bondi, Eddington) dt, HotGas)
 *   Heating                          += 0.5 b accreted Vvir^2
 *   Cooling                          += 0.5 cooled Vvir^2
 *   mdot_cool                         = k C max(0, 1 - Rheat / rcool)
 *   mdot_stream                       = k S
 *
 * Symbols, with units (code time is (Mpc/h)/(km/s)):
 *
 *   HotGas, MetalsHotGas   hot gas and the metals in it [1e10 Msun/h]
 *   BlackHoleMass          black hole mass [1e10 Msun/h]
 *   accreted, cooled       masses that leave the hot gas in the substep [1e10 Msun/h]
 *   Z                      hot gas metallicity as mimic_get_metallicity returns it [dimensionless]
 *   f                      stream fraction, from mimic_sage_cold_stream_cooling [dimensionless]
 *   Rvir, rcool            virial and cooling radius [Mpc/h]
 *   Rheat                  heating radius, which never shrinks [Mpc/h]
 *   Vvir                   virial velocity [km/s]
 *   t_dyn                  halo dynamical time, Rvir / Vvir (the recipe's tcool) [code time]
 *   dt                     the galaxy's substep [code time]
 *   S, C                   cold-stream and radiative cooling rate, neither limited to the hot gas
 *                          [1e10 Msun/h per code time]
 *   A                      black hole accretion rate [1e10 Msun/h per code time]
 *   Bondi, Eddington       accretion rates; RadioModeEfficiency scales Bondi [units of A]
 *   b                      mass kept hot per mass accreted, (1.34e5 / Vvir)^2 [dimensionless]
 *   mdot_cool, mdot_stream the radiative and stream rates as applied, in l->stream [units of C]
 *   k                      1, or where the limit to HotGas - accreted binds, cooled over what it
 *                          would be without that limit [dimensionless]
 *   RadioModeBHaccretionMass  mass accreted over the snapshot interval [1e10 Msun/h]
 *   RadioModeBHaccretionMassUncapped  the same sum without the limit C / b on A [1e10 Msun/h]
 *   Heating, Cooling       energies summed over the snapshot interval [1e10 Msun/h (km/s)^2],
 *                          which sage26_finalize_cooling_heating divides by dT, the whole interval
 *                          the substeps divide
 *
 * In b, 1.34e5 km/s is sqrt(2 * 0.1) c, for a radiative efficiency of 0.1.
 *
 * The limit C / b on A is the one SAGE26's code applies to its heating, which it holds to the
 * cooling, here measured against the full cooling; the papers state none. Heating beyond it would
 * put Rheat outside rcool. The limits to the gas available act on the masses only, so
 * Rheat / rcool does not depend on dt. Where C is 0 (f = 1) nothing is accreted, Rheat is kept and
 * the streams flow. Where HotGas, Rvir, Vvir or the cooling function is not positive nothing is
 * accreted or cooled and Rheat is kept.
 *
 * The caller moves `cooled` to the cold gas and stores CoolingRate. l holds the budget's locals, in
 * which cooling_precap and cap describe the cooling without heating.
 *
 * Precondition: AGNrecipe 2 (Bondi) and CGMrecipeOn 1, which init() requires
 * (mimic_sage_validate_published_radio_heating).
 *
 * @param halo         Halo whose galaxy cools (galaxy not NULL)
 * @param params       Run configuration
 * @param snapshot     The snapshot being evolved to (ctx->snapshot_number), for the cold streams
 * @param efficiency   RadioModeEfficiency
 * @param mshock_msun  MShockMsun, the streams' shock mass in physical Msun
 * @param dt           Substep interval
 * @param l            Output: the budget's locals, with the applied rates in l->stream
 * @param cooling_out  Output: cooled
 * @return 0, or -1 when the streams refuse the snapshot
 */
static inline int mimic_sage_published_hot_cooling(struct Halo *halo,
                                                   const struct MimicConfig *params,
                                                   const int snapshot, const double efficiency,
                                                   const double mshock_msun, const double dt,
                                                   struct MimicSageHotCoolingLocals *l,
                                                   double *cooling_out) {
  struct GalaxyData *galaxy = halo->galaxy;
  const float rvir = (float)halo->Rvir;
  const float vvir = (float)halo->Vvir;
  double budget;

  *cooling_out = 0.0;
  if (mimic_sage_hot_cooling_budget(halo, params, snapshot, dt, 1, mshock_msun, l, &budget) != 0) {
    return -1;
  }
  if (l->path != SAGE_COOLING_PATH_TAIL) {
    return 0; /* no HotGas, Vvir or cooling function, and so no cooling radius */
  }
  if (!(rvir > 0.0)) {
    // The budget divides by Rvir: its cooling radius and rates mean nothing here
    galaxy->RcoolToRvir = -1.0f;
    l->stream.mdot_cool = 0.0f;
    l->stream.mdot_stream = 0.0f;
    return 0;
  }

  const double hot_gas = galaxy->HotGas;
  const double black_hole_mass = galaxy->BlackHoleMass;
  const double t_dyn = l->tcool;
  const double rcool = l->rcool;
  const double f_stream = l->stream.f_stream;

  const double stream_rate = f_stream * hot_gas / t_dyn;
  const double radiative_rate = (1.0 - f_stream) * (hot_gas / rvir) * (rcool / (2.0 * t_dyn));
  const double heating_coeff = (1.34e5 / vvir) * (1.34e5 / vvir);

  double accretion_rate = fmin(mimic_sage_agn_rate_bondi(black_hole_mass, l->x, efficiency, params),
                               mimic_sage_agn_rate_eddington(black_hole_mass, params));
  const double uncapped = fmin(accretion_rate * dt, hot_gas);
  double heating_rate = heating_coeff * accretion_rate;
  if (heating_rate > radiative_rate) {
    // Set to C itself, not b * (C / b), so that the ratio below is exactly 1
    heating_rate = radiative_rate;
    accretion_rate = radiative_rate / heating_coeff;
  }

  // Kept in double for the cooling below: the float store may round to either side of rcool
  double rheat = galaxy->Rheat;
  if (radiative_rate > 0.0) {
    rheat = fmax(rheat, rcool * (heating_rate / radiative_rate));
  }

  const double accreted = fmin(accretion_rate * dt, hot_gas);
  const double radiative_kept = radiative_rate * fmax(0.0, 1.0 - rheat / rcool);
  const double wanted = dt * (stream_rate + radiative_kept);
  const double cooled = fmin(hot_gas - accreted, wanted);
  const double applied = (cooled < wanted) ? cooled / wanted : 1.0;

  // Accreting the whole of the hot gas takes all its metals, where metallicity * accreted could
  // round to more than there are
  const double metals_hot_gas = galaxy->MetalsHotGas;
  const double metallicity = mimic_get_metallicity(hot_gas, metals_hot_gas);
  galaxy->BlackHoleMass += accreted;
  galaxy->HotGas -= accreted;
  galaxy->MetalsHotGas -= (accreted < hot_gas) ? metallicity * accreted : metals_hot_gas;
  galaxy->RadioModeBHaccretionMass += accreted;
  galaxy->RadioModeBHaccretionMassUncapped += uncapped;
  galaxy->Rheat = rheat;
  galaxy->Heating += 0.5 * heating_coeff * accreted * vvir * vvir;
  mimic_sage_cooling_energy(galaxy, vvir, cooled);

  l->stream.mdot_cool = (float)(radiative_kept * applied);
  l->stream.mdot_stream = (float)(stream_rate * applied);
  *cooling_out = cooled;
  return 0;
}

/**
 * @brief SAGE26's cooling_recipe_cgm with its tail
 *
 * The budget, the Cooling energy and CoolingRate, always written. No radio-mode AGN: the black
 * hole, the Heating energy and Rheat are neither read nor written.
 *
 * @return The mass SAGE26 returns
 */
static inline double mimic_sage_cooling_recipe_cgm(struct Halo *halo,
                                                   const struct MimicConfig *params,
                                                   const double dt,
                                                   struct MimicSageCgmCoolingLocals *l) {
  const double coolingGas = mimic_sage_cgm_cooling_budget(halo, params, dt, l);
  if (l->lambda_positive == 1) {
    mimic_sage_cooling_energy(halo->galaxy, (float)halo->Vvir, coolingGas);
  }
  halo->galaxy->CoolingRate = mimic_sage_cooling_rate(coolingGas, dt, params);
  return coolingGas;
}

#endif /* MIMIC_SHARED_SAGE_COOLING_PHYSICS_H */
