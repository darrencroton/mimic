/**
 * @file    sham_mass_function.h
 * @brief   Mass functions of the matching engine, and the mass at a number density
 *
 * struct ShamMassFunction is the one form in which the engine holds a mass function phi: the number
 * of objects per Mpc^3 (comoving) and per dex of mass, between a lowest and a highest mass and zero
 * outside them. Masses are log10 M [Msun] throughout, for the simulation's Hubble parameter. A
 * tabulated function, a double Schechter function and the cells of a deconvolved function (see
 * sham_scatter.h) are all built into it, and everything that uses a mass function reads it through
 * the functions below, which give each form's own integrals.
 *
 * n(>m) is the integral of phi from m to the highest mass. The row of zero-based rank K in a volume
 * V is given the mass at which n(>m) = (K + 1/2) / V.
 *
 * A build function fills a structure that owns memory: release it with sham_mass_function_free().
 * On failure it logs the reason, returns -1 and leaves the structure empty, with nothing to
 * release.
 */

#ifndef SHAM_MASS_FUNCTION_H
#define SHAM_MASS_FUNCTION_H

#include <stdbool.h>
#include <stdint.h>

/** A Schechter function ends at this many times its characteristic mass Ms */
#define SHAM_SCHECHTER_MAX_MASS_RATIO 120.0

/** Shape of a mass function inside each of its segments */
enum ShamMassFunctionShape {
  SHAM_SHAPE_LOG_LINEAR, /**< log10 phi is linear in log10 M */
  SHAM_SHAPE_SCHECHTER,  /**< The double Schechter function itself */
};

/** One power law of a double Schechter function, per dex, with its exponential cut-off */
struct ShamSchechterTerm {
  double ln_phi;   /**< Natural logarithm of the normalisation [Mpc^-3]; -infinity for none */
  double exponent; /**< Power of M / Ms per dex: the slope alpha plus one */
};

/** A mass function: its range cut into segments, and the density above each segment's edge */
struct ShamMassFunction {
  enum ShamMassFunctionShape shape;
  int num_segments;
  double *edge;  /**< num_segments + 1 log10 masses, ascending */
  double *above; /**< n(>edge), num_segments + 1 values; above[0] is the total */
  /* SHAM_SHAPE_LOG_LINEAR; NULL otherwise */
  double *height; /**< phi per dex at each segment's lower edge */
  double *slope;  /**< d ln phi / d log10 M in each segment */
  /* SHAM_SHAPE_SCHECHTER */
  double log_mstar;                 /**< log10 Ms */
  struct ShamSchechterTerm term[2]; /**< The two power laws */
};

/** A double Schechter function as published, at the Hubble parameter its authors used */
struct ShamSchechter {
  double log_mstar;  /**< log10 Ms [Msun], masses going as h^-2 */
  double phi[2];     /**< phi1 and phi2 [Mpc^-3], densities going as h^3; not negative */
  double alpha[2];   /**< Slopes; sham_mass_function_schechter() gives the supported ones */
  double hubble_ref; /**< Hubble parameter of the published values */
};

/**
 * @brief   Mass function whose log10 phi is linear in log10 M between nodes
 *
 * @param   num_nodes  Number of nodes, at least 2
 * @param   log_mass   log10 M [Msun] of the nodes, ascending
 * @param   log_phi    log10 phi [Mpc^-3 dex^-1] at the nodes
 * @param   function   Receives the mass function
 * @return  0 on success; -1 for fewer than two nodes, masses that are not finite or do not ascend,
 *          or a total density that is not finite and positive
 */
int sham_mass_function_log_linear(int num_nodes, const double *log_mass, const double *log_phi,
                                  struct ShamMassFunction *function);

/**
 * @brief   Mass function that is constant within each cell
 *
 * @param   num_cells  Number of cells, at least 1
 * @param   edge       num_cells + 1 edges, log10 M [Msun], ascending
 * @param   height     phi per dex in each cell
 * @param   function   Receives the mass function
 * @return  0 on success; -1 for fewer than one cell, or for edges or a total density that
 *          sham_mass_function_log_linear() refuses
 */
int sham_mass_function_steps(int num_cells, const double *edge, const double *height,
                             struct ShamMassFunction *function);

/**
 * @brief   Double Schechter function, in the form of Baldry et al. (2012)
 *
 * phi(M) dM = exp(-M/Ms) [phi1 (M/Ms)^alpha1 + phi2 (M/Ms)^alpha2] dM/Ms, from the lowest mass to
 * 120 Ms. The published values are converted once to the simulation's Hubble parameter.
 *
 * A slope is supported if alpha + 1 is exactly zero, or at least 1e-3 (to rounding) away from zero
 * and from every negative integer.
 *
 * @param   published     Published values
 * @param   log_mass_min  Lowest mass, log10 M [Msun] at the simulation's h
 * @param   hubble        The simulation's Hubble parameter
 * @param   function      Receives the mass function
 * @return  0 on success; -1 for a slope outside the domain, or a value that gives no mass function
 */
int sham_mass_function_schechter(const struct ShamSchechter *published, double log_mass_min,
                                 double hubble, struct ShamMassFunction *function);

/** @brief Release a mass function and leave it empty; an empty one is left as it is */
void sham_mass_function_free(struct ShamMassFunction *function);

/** @brief Number density of all objects of a mass function, Mpc^-3 */
double sham_mass_function_total(const struct ShamMassFunction *function);

/** @brief Number density n(>m) of objects above a log10 mass, Mpc^-3 */
double sham_mass_function_above(const struct ShamMassFunction *function, double log_mass);

/** @brief Number density of objects between two log10 masses, Mpc^-3; integrated directly */
double sham_mass_function_between(const struct ShamMassFunction *function, double log_low,
                                  double log_high);

/**
 * @brief   The log10 mass at which n(>m) equals a density
 *
 * @param   function  Mass function
 * @param   density   Number density, Mpc^-3; positive
 * @param   log_mass  Receives the mass, unless there is none; at the total, and up to one part in
 *                    10^9 above it, the lowest mass of the function
 * @return  false if the density is more than one part in 10^9 above the total
 */
bool sham_mass_function_inverse(const struct ShamMassFunction *function, double density,
                                double *log_mass);

/** @brief Volume (box side / h)^3 of a simulation, Mpc^3, for a side in Mpc/h */
double sham_box_volume(double box_size, double hubble);

/** @brief Number density (K + 1/2) / V of the row of zero-based rank K, Mpc^-3 */
double sham_rank_density(int64_t rank, double volume);

/**
 * @brief   A mass in the unit galaxy properties are stored in, 1e10 Msun/h
 *
 * @param   log_mass  log10 M [Msun]
 * @param   hubble    The simulation's Hubble parameter
 * @param   mass      Receives M h / 1e10, rounded to float
 * @return  0 on success; -1, after logging the values, if a float cannot hold the mass as a finite
 *          positive number
 */
int sham_stored_mass(double log_mass, double hubble, float *mass);

#endif /* SHAM_MASS_FUNCTION_H */
