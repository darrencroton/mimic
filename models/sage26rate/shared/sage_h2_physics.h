/**
 * @file sage_h2_physics.h
 * @brief SAGE26's Blitz & Rosolowsky (2006) molecular gas with radial integration
 *
 * Implements the BR06 molecular-gas routines of SAGE26's model_h2_chemistry.c:
 *
 * - mimic_sage_br06_stellar_scale_height(): calculate_stellar_scale_height_BR06, BR06 eq. 9,
 *   log h* = -0.23 + 0.8 log R* (SAGE26's comment gives the slope as -0.8; its code, followed
 *   here, uses +0.8).
 * - mimic_sage_br06_molecular_fraction_from_hstar(): calculate_molecular_fraction_BR06_from_hstar:
 *   the stellar-dominated midplane pressure of BR06 eq. 5 with the stellar surface density floored
 *   at 0.1 Msun/pc^2 (also for a gas-only disk), R_mol = (P / P0)^alpha with BR06 eq. 13's
 *   P0 = 4.3e4 K cm^-3 and alpha = 0.92, and f_mol = R_mol / (1 + R_mol).
 * - mimic_sage_h2_radial_integration(): calculate_molecular_fraction_radial_integration as
 *   SAGE26's sfr_br06 calls it (no SFR output, so H2DepletionTime_Gyr is left as it was). The H2
 *   mass of an exponential gas disk is the sum, in increasing radius, of 25 annuli out to
 *   5 r_s, each its BR06 molecular fraction times 0.74 of the annulus gas; bins below
 *   1e-3 Msun/pc^2 are skipped and the truncated disk is not renormalised.
 *
 * The whole chain is double precision, from the reservoirs to the H2 mass that the float H2gas
 * stores; SAGE26 computes these fits in single precision, so the results differ from SAGE26's.
 *
 * @note Used by sage26rate_calculate_star_formation.
 *
 * Physics from SAGE26 (MIT; Copyright (c) 2019-2026 Semi-Analytic Galaxy Evolution (SAGE)); see
 * models/sage26rate/LICENSE-SAGE26.
 */

#ifndef MIMIC_SHARED_SAGE_H2_PHYSICS_H
#define MIMIC_SHARED_SAGE_H2_PHYSICS_H

#include <math.h>
#include <stddef.h>

#include "types.h"
#include "shared/sage_constants.h"
#include "shared/sage_exp10.h"

/** @brief The annuli of the radial integration (SAGE26's default) */
#define MIMIC_SAGE_H2_RADIAL_NBINS 25
/** @brief The outer radius of the integration in disk scale radii (SAGE26's default) */
#define MIMIC_SAGE_H2_RADIAL_RMAX_FACTOR 5.0

/**
 * @brief The locals of one BR06 molecular-fraction call, for a caller to inspect
 *
 * Each value is SAGE26's local of the same name, NAN where the call does not form it; each flag is
 * -1 where the call does not evaluate it.
 */
struct MimicSageBr06Locals {
  double effective_sigma_stars; /**< the stellar surface density after its floor */
  double pressure;              /**< the midplane pressure */
  double pressure_ratio;        /**< pressure / P0 */
  double R_mol;                 /**< pow(ratio, alpha) */
  double f_mol;                 /**< R_mol / (1.0 + R_mol) */
  int stellar_floor_binds;      /**< stellar surface density < 0.1 */
};

/** @brief Mark every value of a BR06 locals record as not formed */
static inline void mimic_sage_br06_locals_reset(struct MimicSageBr06Locals *locals) {
  if (locals == NULL) {
    return;
  }
  locals->effective_sigma_stars = NAN;
  locals->pressure = NAN;
  locals->pressure_ratio = NAN;
  locals->R_mol = NAN;
  locals->f_mol = NAN;
  locals->stellar_floor_binds = -1;
}

/**
 * @brief SAGE26's calculate_stellar_scale_height_BR06
 *
 * @param disk_scale_length_pc  R* in pc, positive
 * @param log_h_star_out        Optional: receives log_h_star
 * @return h* in pc
 */
static inline double mimic_sage_br06_stellar_scale_height(const double disk_scale_length_pc,
                                                          double *log_h_star_out) {
  /* SAGE parity: one fma, as SAGE26's build contracts -0.23 + 0.8 * log10(R*) (its comment
   * gives the slope as -0.8) */
  const double log_h_star = fma(0.8, log10(disk_scale_length_pc), -0.23);
  const double h_star_pc = mimic_sage_exp10(log_h_star);
  if (log_h_star_out != NULL) {
    *log_h_star_out = log_h_star;
  }
  return h_star_pc;
}

/**
 * @brief SAGE26's calculate_molecular_fraction_BR06_from_hstar
 *
 * @param gas_surface_density_msun_pc2      Sigma_gas, Msun/pc^2, positive
 * @param stellar_surface_density_msun_pc2  Sigma_star, Msun/pc^2
 * @param h_star_pc                         The stellar scale height, pc, positive
 * @param locals                            Optional (NULL in production): receives the locals
 * @return The molecular fraction f_mol in [0, 1]
 */
static inline double mimic_sage_br06_molecular_fraction_from_hstar(
    const double gas_surface_density_msun_pc2, const double stellar_surface_density_msun_pc2,
    const double h_star_pc, struct MimicSageBr06Locals *locals) {
  double effective_sigma_stars = stellar_surface_density_msun_pc2;
  /* The floor applies to any density below 0.1, zero and negative included, so a gas-only disk
   * still has a pressure */
  const int stellar_floor_binds = stellar_surface_density_msun_pc2 < 0.1;
  if (stellar_floor_binds) {
    effective_sigma_stars = 0.1;
  }
  const double v_g = 8.0; /* km/s, BR06's gas velocity dispersion */
  /* BR06 eq. 5 */
  const double pressure =
      272.0 * gas_surface_density_msun_pc2 * sqrt(effective_sigma_stars) * v_g / sqrt(h_star_pc);

  const double P0 = 4.3e4;
  const double alpha = 0.92;

  /* BR06 eq. 11 */
  const double pressure_ratio = pressure / P0;
  const double R_mol = pow(pressure_ratio, alpha);

  /* The molecular-to-atomic ratio as a fraction */
  const double f_mol = R_mol / (1.0 + R_mol);

  if (locals != NULL) {
    locals->stellar_floor_binds = stellar_floor_binds;
    locals->effective_sigma_stars = effective_sigma_stars;
    locals->pressure = pressure;
    locals->pressure_ratio = pressure_ratio;
    locals->R_mol = R_mol;
    locals->f_mol = f_mol;
  }
  return f_mol;
}

/** @brief One annulus of the radial integration, for a caller to inspect */
struct MimicSageH2RadialBin {
  double r;                /**< the bin centre, (i + 0.5) * dr */
  double exp_factor;       /**< exp(-r / rs_pc) */
  double sigma_gas_r;      /**< sigma_gas_0 * exp_factor */
  double sigma_star_r;     /**< sigma_star_0 * exp_factor */
  int skipped;             /**< sigma_gas_r < 1e-3: the bin adds nothing */
  double f_mol_r;          /**< the bin's BR06 molecular fraction; NAN when skipped */
  int stellar_floor_binds; /**< the bin's stellar floor; -1 when skipped */
  double dM_H2;            /**< the annulus H2 mass; NAN when skipped */
  double M_H2_total;       /**< the accumulator after the bin; NAN when skipped */
};

/**
 * @brief The locals of one radial-integration call, for a caller to inspect
 *
 * Each value is SAGE26's local of the same name, NAN where the call does not form it; each flag is
 * -1 where the call does not evaluate it.
 */
struct MimicSageH2RadialLocals {
  double h;                /**< Hubble_h */
  double rs_pc;            /**< CODE_LENGTH_TO_PC(DiskScaleRadius, h) */
  int returned_early;      /**< rs_pc <= 0.0 || ColdGas <= 0.0 */
  double M_gas_total;      /**< CODE_MASS_TO_MSUN(ColdGas, h) */
  double M_disk_star;      /**< CODE_MASS_TO_MSUN(StellarMass - BulgeMass, h) */
  double sigma_gas_0;      /**< the central gas surface density */
  int disk_stars_positive; /**< M_disk_star > 0.0 */
  double sigma_star_0;     /**< the central stellar surface density, 0 without disk stars */
  double R_MAX;            /**< MIMIC_SAGE_H2_RADIAL_RMAX_FACTOR * rs_pc */
  double dr;               /**< R_MAX / MIMIC_SAGE_H2_RADIAL_NBINS */
  double log_h_star;       /**< the height's log, once for every bin */
  double h_star_br06;      /**< the stellar scale height */
  int bins_recorded;       /**< bins written to bin[]: all of them, or 0 on the early return */
  struct MimicSageH2RadialBin bin[MIMIC_SAGE_H2_RADIAL_NBINS];
  double M_H2_total;    /**< the accumulator after the last bin */
  double H2_code_units; /**< MSUN_TO_CODE_MASS(M_H2_total, h) */
};

/** @brief Mark every value of a radial locals record as not formed */
static inline void mimic_sage_h2_radial_locals_reset(struct MimicSageH2RadialLocals *locals) {
  if (locals == NULL) {
    return;
  }
  locals->h = NAN;
  locals->rs_pc = NAN;
  locals->returned_early = -1;
  locals->M_gas_total = NAN;
  locals->M_disk_star = NAN;
  locals->sigma_gas_0 = NAN;
  locals->disk_stars_positive = -1;
  locals->sigma_star_0 = NAN;
  locals->R_MAX = NAN;
  locals->dr = NAN;
  locals->log_h_star = NAN;
  locals->h_star_br06 = NAN;
  locals->bins_recorded = 0;
  for (int i = 0; i < MIMIC_SAGE_H2_RADIAL_NBINS; i++) {
    struct MimicSageH2RadialBin *b = &locals->bin[i];
    b->r = NAN;
    b->exp_factor = NAN;
    b->sigma_gas_r = NAN;
    b->sigma_star_r = NAN;
    b->skipped = -1;
    b->f_mol_r = NAN;
    b->stellar_floor_binds = -1;
    b->dM_H2 = NAN;
    b->M_H2_total = NAN;
  }
  locals->M_H2_total = NAN;
  locals->H2_code_units = NAN;
}

/**
 * @brief SAGE26's calculate_molecular_fraction_radial_integration as sfr_br06 calls it
 *
 * The BR06 molecular fraction with no SFR output: H2DepletionTime_Gyr is not written. Writes H2gas,
 * except on the early return.
 *
 * @param gal       The galaxy: reads DiskScaleRadius, ColdGas, StellarMass and BulgeMass; writes
 *                  H2gas
 * @param hubble_h  Hubble_h
 * @param locals    Optional (NULL in production): receives the locals
 * @return The H2 mass in 1e10 Msun/h; 0, with H2gas NOT written, for rs_pc <= 0 or
 *         ColdGas <= 0
 */
static inline double mimic_sage_h2_radial_integration(struct GalaxyData *gal, const double hubble_h,
                                                      struct MimicSageH2RadialLocals *locals) {
  mimic_sage_h2_radial_locals_reset(locals);

  // rs_pc is CODE_LENGTH_TO_PC's DiskScaleRadius * 1e6 / h
  const double h = hubble_h;
  const double rs_pc = gal->DiskScaleRadius * 1.0e6 / h;
  if (locals != NULL) {
    locals->h = h;
    locals->rs_pc = rs_pc;
  }

  // The early return leaves H2gas as it was; sfr_br06's cap that follows is a separate step
  const int returned_early = rs_pc <= 0.0 || gal->ColdGas <= 0.0;
  if (locals != NULL) {
    locals->returned_early = returned_early;
  }
  if (returned_early) {
    return 0.0;
  }

  /* Total masses in Msun (CODE_MASS_TO_MSUN); the disk stars subtract the bulge first */
  const double M_gas_total = gal->ColdGas * 1.0e10 / h;
  const double M_disk_star = (gal->StellarMass - gal->BulgeMass) * 1.0e10 / h;

  /* Central surface densities of the exponential profiles; no disk stars give zero stellar
   * density */
  const double sigma_gas_0 = M_gas_total / (2.0 * M_PI * rs_pc * rs_pc);
  const int disk_stars_positive = M_disk_star > 0.0;
  const double sigma_star_0 =
      disk_stars_positive ? M_disk_star / (2.0 * M_PI * rs_pc * rs_pc) : 0.0;

  // The radial grid: the factor times rs_pc, divided by the bin count
  const double R_MAX = MIMIC_SAGE_H2_RADIAL_RMAX_FACTOR * rs_pc;
  const double dr = R_MAX / MIMIC_SAGE_H2_RADIAL_NBINS;

  /* The stellar scale height depends only on rs_pc: once, before the loop */
  double log_h_star = NAN;
  const double h_star_br06 = mimic_sage_br06_stellar_scale_height(rs_pc, &log_h_star);

  if (locals != NULL) {
    locals->M_gas_total = M_gas_total;
    locals->M_disk_star = M_disk_star;
    locals->sigma_gas_0 = sigma_gas_0;
    locals->disk_stars_positive = disk_stars_positive;
    locals->sigma_star_0 = sigma_star_0;
    locals->R_MAX = R_MAX;
    locals->dr = dr;
    locals->log_h_star = log_h_star;
    locals->h_star_br06 = h_star_br06;
  }

  // Summed in increasing-bin order; the truncated disk is not renormalised for the gas beyond R_MAX
  double M_H2_total = 0.0;
  for (int i = 0; i < MIMIC_SAGE_H2_RADIAL_NBINS; i++) {
    struct MimicSageH2RadialBin *b = (locals != NULL) ? &locals->bin[i] : NULL;

    // Bin centre and the exponential profiles
    const double r = (i + 0.5) * dr;
    const double exp_factor = exp(-r / rs_pc);
    const double sigma_gas_r = sigma_gas_0 * exp_factor;
    const double sigma_star_r = sigma_star_0 * exp_factor;
    const int skipped = sigma_gas_r < 1e-3;
    if (b != NULL) {
      b->r = r;
      b->exp_factor = exp_factor;
      b->sigma_gas_r = sigma_gas_r;
      b->sigma_star_r = sigma_star_r;
      b->skipped = skipped;
    }

    /* Bins with negligible gas are skipped */
    if (skipped) {
      continue;
    }

    struct MimicSageBr06Locals bin_locals;
    mimic_sage_br06_locals_reset(&bin_locals);
    const double f_mol_r = mimic_sage_br06_molecular_fraction_from_hstar(
        sigma_gas_r, sigma_star_r, h_star_br06, b != NULL ? &bin_locals : NULL);

    const double dM_H2 = 2.0 * M_PI * r * sigma_gas_r * SAGE_HYDROGEN_MASS_FRAC * f_mol_r * dr;
    M_H2_total += dM_H2;
    if (b != NULL) {
      b->f_mol_r = f_mol_r;
      b->stellar_floor_binds = bin_locals.stellar_floor_binds;
      b->dM_H2 = dM_H2;
      b->M_H2_total = M_H2_total;
    }
  }

  // MSUN_TO_CODE_MASS: M_H2_total * h over 1e10; the store into the float H2gas narrows it
  const double H2_code_units = M_H2_total * h / 1.0e10;

  if (locals != NULL) {
    locals->bins_recorded = MIMIC_SAGE_H2_RADIAL_NBINS;
    locals->M_H2_total = M_H2_total;
    locals->H2_code_units = H2_code_units;
  }

  /* Store and return */
  gal->H2gas = H2_code_units;
  return H2_code_units;
}

#endif /* MIMIC_SHARED_SAGE_H2_PHYSICS_H */
