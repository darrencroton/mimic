/**
 * @file sage_cooling_physics.h
 * @brief The cold streams of the hot gas and the density profile of the CGM
 *
 * Two quantities that the cooling law of sage26rate_cooling uses:
 *
 * - mimic_sage_cold_stream_fraction(), the share of the hot gas that falls in as cold streams
 *   (Dekel & Birnboim 2006), with the clustering mass it depends on
 *   (mimic_sage_interpolate_clustering_mass);
 * - mimic_sage_cgm_effective_density(), the density that sets the cooling time of the CGM, for the
 *   power-law profile of Carr et al. (2023).
 *
 * mimic_sage_cgm_gas_density() is the density of that profile at a radius, which
 * sage26rate_ram_pressure_stripping reads.
 *
 * @note This file is part of the model-local shared utilities system.
 *       Modules include it using relative paths: #include "shared/sage_cooling_physics.h"
 *
 * Physics from SAGE26 (MIT; Copyright (c) 2019-2026 Semi-Analytic Galaxy Evolution (SAGE)); see
 * models/sage26rate/LICENSE-SAGE26.
 */

#ifndef MIMIC_SHARED_SAGE_COOLING_PHYSICS_H
#define MIMIC_SHARED_SAGE_COOLING_PHYSICS_H

#include <math.h>
#include <stddef.h>

#include "types.h"
#include "shared/sage_exp10.h"

/* Carr et al. (2023) CGM profile rho0 (r / r0)^-alpha: alpha, r0 / Rvir and Rvir / r0 */
#define MIMIC_SAGE_CGM_PROFILE_ALPHA 1.4
#define MIMIC_SAGE_CGM_PROFILE_R0_FRAC 0.1
#define MIMIC_SAGE_CGM_PROFILE_RVIR_OVER_R0 10.0
/* Dekel & Birnboim (2006) stream width factor f and logistic width in dex */
#define MIMIC_SAGE_DB06_STREAM_MASS_FACTOR 3.0
#define MIMIC_SAGE_STREAM_THRESHOLD_WIDTH_DEX 0.15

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
 * (mimic_sage_interpolate_clustering_mass); sage26rate_cooling's init() warns once per run when
 * this is false.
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
 * table is logged once per run by sage26rate_cooling's init(), not here.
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
// COLD STREAMS
// ============================================================================

/**
 * @brief Fraction of the hot gas that falls in as cold streams, without a shock to heat it
 *
 *     f_s = 1 / (1 + q^(1 / 0.15))
 *     q   = (3 M_star / Mvir)^(2/3) * (Mvir / M_shock)^(4/3)
 *
 * M_star is the clustering mass at the redshift. The fraction is near 1 for haloes well below the
 * mass at which q is 1 and near 0 above it. It is 0 for a halo above the shock mass once
 * 3 M_star >= M_shock, and for a galaxy with no halo mass, which has nothing to stream through.
 *
 * @param mvir         Virial mass of the halo (1e10 Msun/h)
 * @param redshift     Redshift of the snapshot
 * @param mshock_msun  MShockMsun, the shock mass (Msun, no h)
 * @param params       Run configuration (Omega, Hubble_h)
 * @return             The fraction, from 0 to 1
 */
static inline double mimic_sage_cold_stream_fraction(const double mvir, const double redshift,
                                                     const double mshock_msun,
                                                     const struct MimicConfig *params) {
  if (mvir <= 0.0) {
    return 0.0;
  }
  /* Each mass times h and then over 1e10, in the order sage26rate_determine_regime forms the shock
   * mass: another order can differ in the last digit, and a halo at the shock mass change side */
  const double M_shock = mshock_msun * params->Hubble_h / 1.0e10;
  const double log_M_star = mimic_sage_interpolate_clustering_mass(redshift, params->Omega, NULL);
  const double M_star = mimic_sage_exp10(log_M_star) * params->Hubble_h / 1.0e10;
  const double stream_mass = MIMIC_SAGE_DB06_STREAM_MASS_FACTOR * M_star;

  if (stream_mass >= M_shock && mvir > M_shock) {
    return 0.0;
  }
  const double q = pow(stream_mass / mvir, 2.0 / 3.0) * pow(mvir / M_shock, 4.0 / 3.0);
  return 1.0 / (1.0 + pow(q, 1.0 / MIMIC_SAGE_STREAM_THRESHOLD_WIDTH_DEX));
}

// ============================================================================
// THE CGM'S DENSITY
// ============================================================================

/**
 * @brief SAGE26's cgm_gas_density: the CGM's density at radius r
 *
 * The Carr et al. (2023) profile the CGM cooling recipe assumes, rho0 (r / r0)^-alpha with
 * r0 = 0.1 Rvir, normalised so CGMgas fills r0 < r < Rvir: rho0 = CGMgas / (4 pi r0^3 I_M) with
 * I_M = ((Rvir / r0)^(3 - alpha) - 1) / (3 - alpha). The density is rho0 at r <= r0 and 0 beyond
 * Rvir, and 0 when CGMgas or Rvir is not positive. The float Rvir is widened to double.
 *
 * @param r        Radius (the units of Rvir)
 * @param rvir     The halo's Rvir, as SAGE26's float
 * @param cgm_gas  The halo's CGMgas
 * @return The density (CGMgas units per Rvir units cubed)
 */
static inline double mimic_sage_cgm_gas_density(const double r, const float rvir,
                                                const double cgm_gas) {
  if (cgm_gas <= 0.0 || rvir <= 0.0 || r > rvir) {
    return 0.0;
  }
  const double alpha = MIMIC_SAGE_CGM_PROFILE_ALPHA;
  const double r0 = MIMIC_SAGE_CGM_PROFILE_R0_FRAC * rvir;
  const double I_M = (pow(MIMIC_SAGE_CGM_PROFILE_RVIR_OVER_R0, 3.0 - alpha) - 1.0) / (3.0 - alpha);
  const double rho0 = cgm_gas / (4.0 * M_PI * r0 * r0 * r0 * I_M);
  return (r <= r0) ? rho0 : rho0 * pow(r / r0, -alpha);
}

/**
 * @brief Mean density of the CGM weighted by mass, which sets its cooling time
 *
 * The integral of rho^2 over the integral of rho, for the profile of mimic_sage_cgm_gas_density()
 * between r0 and Rvir:
 *
 *     rho_eff = rho0 * I_cool / I_M      with  rho0 = CGMgas / (4 pi r0^3 I_M)
 *     I_M     = ((Rvir / r0)^(3 - alpha) - 1) / (3 - alpha)
 *     I_cool  = ((Rvir / r0)^(3 - 2 alpha) - 1) / (3 - 2 alpha)
 *
 * @param rvir     Virial radius of the halo (Mpc/h), positive
 * @param cgm_gas  The halo's CGMgas (1e10 Msun/h)
 * @return         The density (1e10 Msun/h per (Mpc/h)^3), proportional to CGMgas
 */
static inline double mimic_sage_cgm_effective_density(const double rvir, const double cgm_gas) {
  const double alpha = MIMIC_SAGE_CGM_PROFILE_ALPHA;
  const double r0 = MIMIC_SAGE_CGM_PROFILE_R0_FRAC * rvir;
  const double ratio = MIMIC_SAGE_CGM_PROFILE_RVIR_OVER_R0;
  const double I_M = (pow(ratio, 3.0 - alpha) - 1.0) / (3.0 - alpha);
  const double I_cool = (pow(ratio, 3.0 - 2.0 * alpha) - 1.0) / (3.0 - 2.0 * alpha);
  const double rho0 = cgm_gas / (4.0 * M_PI * r0 * r0 * r0 * I_M);
  return rho0 * I_cool / I_M;
}

#endif /* MIMIC_SHARED_SAGE_COOLING_PHYSICS_H */
