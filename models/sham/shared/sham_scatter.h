/**
 * @file    sham_scatter.h
 * @brief   Scatter about a target mass function: its removal, its return, and what it leaks
 *
 * Masses are assigned from an intrinsic mass function psi, given a Gaussian offset of width sigma,
 * in dex, and then corrected. psi is chosen so that the offset masses follow the target phi as
 * closely as they can, and the correction makes the masses follow it.
 *
 * With sigma = 0, psi is phi itself. Otherwise the target's range is divided into equal cells no
 * wider than 0.0125 dex and sigma / 10, d_j is the mean of phi in cell j, and psi is constant
 * within each cell. K_jk is the probability that an object placed evenly in cell k lands in cell j
 * after its offset, so K psi is the mass function, per dex, of the offset masses. psi starts as d,
 * and 200 times (Richardson 1972; Lucy 1974)
 *
 *     psi_k <- psi_k [sum_j K_jk d_j / (K psi)_j] / [sum_j K_jk]
 *
 * with both sums over the cells of the range alone.
 *
 * K psi differs from d where phi falls faster than any Gaussian spread can follow, and more updates
 * do not change that, so offset masses within the range, e_0 to e_n, are corrected. K psi is smooth
 * and is taken as linear in each cell j, of width w: its mean m_j = (K psi)_j and its change across
 * the cell s_j = (m_{j+1} - m_{j-1}) / 2, the difference to the one neighbour in an end cell (0 for
 * a single cell), limited to |s_j| <= 2 m_j. With S_j the density of K psi above the cell edge e_j
 * inside the range, the density above an offset mass x a fraction t of the way across cell j is
 *
 *     S(x) = S_{j+1} + w (1 - t) (m_j + s_j t / 2),
 *
 * and its mass is the one above which the target holds S(x). The end e_0, and a mass outside the
 * range, are unchanged. The updates keep S_0 equal to the target's total, so the range maps onto
 * itself, continuously and in order.
 */

#ifndef SHAM_SCATTER_H
#define SHAM_SCATTER_H

#include <stdbool.h>
#include <stdint.h>

#include "shared/sham_mass_function.h"

/** Smallest and largest scatter supported, dex; zero is supported too */
#define SHAM_SCATTER_MIN_SIGMA 1.0e-3
#define SHAM_SCATTER_MAX_SIGMA 1.0

/** Updates of the deconvolution */
#define SHAM_SCATTER_UPDATES 200

/** The scatter about one target; owns its memory apart from the target */
struct ShamScatter {
  const struct ShamMassFunction *target; /**< Borrowed: it must outlive this structure */
  double sigma;                          /**< Width of the offset, dex */
  double volume;                         /**< Simulation volume, Mpc^3 */

  /* sigma > 0; empty otherwise */
  int num_cells;
  struct ShamMassFunction intrinsic; /**< psi, one segment per cell */
  double *reconvolved;               /**< K psi in each cell, per dex */
  double *offset_above;              /**< S_j, num_cells + 1 values */
  int kernel_length;
  double *kernel; /**< K_jk by the distance |j - k| in cells; zero from kernel_length on */

  bool has_reconvolution_error; /**< Whether reconvolution_error is available */
  double reconvolution_error;   /**< Largest |log10((K psi)_j / d_j)|, see below */
};

/** Where cutting the target at the lowest assignable mass is felt after scatter */
struct ShamLeakage {
  double assignable_density; /**< Smaller of the resolved rows' density and psi's total, Mpc^-3 */
  bool has_mass;             /**< Whether log_mass is available */
  double log_mass;           /**< The leakage mass, log10 M [Msun] */
};

/**
 * @brief   Find the intrinsic mass function of a target
 *
 * The reconvolution error is the largest |log10((K psi)_j / d_j)| over the cells whose centres are
 * more than 2 sigma + 1e-9 dex from both ends of the range, and above whose lower edge the target
 * holds at least 1 - 1e-9 objects in the volume; each 1e-9 allows for rounding. It is unavailable
 * if there are none, or if sigma is zero. It is measured before the correction, which removes it; a
 * large value is a sign that the scatter of the masses differs from sigma at some masses.
 *
 * @param   target   Target mass function phi; borrowed until sham_scatter_free()
 * @param   sigma    Width of the scatter, dex: 0, or from SHAM_SCATTER_MIN_SIGMA to
 *                   SHAM_SCATTER_MAX_SIGMA
 * @param   volume   Simulation volume, Mpc^3
 * @param   scatter  Receives the result; release it with sham_scatter_free()
 * @return  0 on success; -1, after logging the reason, with @p scatter left empty
 */
int sham_scatter_build(const struct ShamMassFunction *target, double sigma, double volume,
                       struct ShamScatter *scatter);

/** @brief Release the scatter and leave it empty; the target stays with its owner */
void sham_scatter_free(struct ShamScatter *scatter);

/** @brief The intrinsic mass function psi, from which masses are assigned before the offset */
const struct ShamMassFunction *sham_scatter_intrinsic(const struct ShamScatter *scatter);

/**
 * @brief   The log10 mass after scatter: m + sigma g, corrected within the target's range
 *
 * It may lie outside the target's range, which has to happen for the offset masses to follow the
 * target near its ends; a mass there is m + sigma g itself.
 *
 * @param   scatter   Scatter
 * @param   log_mass  Intrinsic log10 mass m
 * @param   deviate   Standard Gaussian deviate g
 */
double sham_scatter_offset(const struct ShamScatter *scatter, double log_mass, double deviate);

/**
 * @brief   The mass above which scatter from unassignable objects does not matter
 *
 * The assignable density is that of the resolved rows, or psi's total if smaller, and m_a the mass
 * above which psi holds it. With psi_cut as psi with everything below m_a removed, the leakage mass
 * is the corrected mass of the lower edge of the lowest cell for which
 * (K psi_cut)_j > 0.95 (K psi)_j in it and in every cell above it. With sigma = 0 it is m_a. It is
 * unavailable if the highest cell fails, or if the row of rank 0 cannot be assigned.
 *
 * @param   scatter       Scatter
 * @param   num_resolved  Rows with a resolved rank property, over all tasks
 * @param   leakage       Receives the result
 */
void sham_scatter_leakage(const struct ShamScatter *scatter, int64_t num_resolved,
                          struct ShamLeakage *leakage);

#endif /* SHAM_SCATTER_H */
