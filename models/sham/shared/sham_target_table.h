/**
 * @file    sham_target_table.h
 * @brief   Target mass functions read from a text file
 *
 * The file holds one mass function at one or more redshifts, as published:
 *
 *     # source: <words>            where the values come from
 *     # h: <number>                Hubble parameter the values are given at
 *     # mass_h_power: <number>     power of h that the masses carry
 *     # phi_h_power: <number>      power of h that the densities carry
 *     <z> <log10 M> <log10 phi>    one row per redshift and mass
 *
 * Each of the four header lines is required exactly once. Every other line that begins with '#',
 * and every blank line, is ignored. Masses are in Msun and densities per comoving Mpc^3 and per
 * dex. The rows may be in any order, and every redshift must have the same masses.
 *
 * A value X given at h_ref with power p is X (h / h_ref)^p at another h. log10 phi is linear in
 * log10 M between two masses, and linear in z at fixed mass between two redshifts.
 */

#ifndef SHAM_TARGET_TABLE_H
#define SHAM_TARGET_TABLE_H

#include "shared/sham_mass_function.h"

/** Range of log10 phi [Mpc^-3 dex^-1] a file may hold, before any conversion */
#define SHAM_TABLE_MIN_LOG_PHI (-12.0)
#define SHAM_TABLE_MAX_LOG_PHI 2.0

/** A table as its file gives it, sorted; owns its memory */
struct ShamTargetTable {
  char *path;          /**< File it was read from */
  char *source;        /**< Words of the source line */
  double hubble_ref;   /**< Hubble parameter of the values */
  double mass_h_power; /**< Power of h in the masses */
  double phi_h_power;  /**< Power of h in the densities */
  int num_redshifts;
  int num_masses;
  double *redshift; /**< Ascending */
  double *log_mass; /**< Ascending, the same at every redshift */
  double *log_phi;  /**< num_masses values for the first redshift, then for the next */
};

/**
 * @brief   Read a table
 *
 * @param   path   File to read
 * @param   table  Receives the table; release it with sham_target_table_free()
 * @return  0 on success; -1, after logging the file and the line or value at fault, with the table
 *          left empty
 */
int sham_target_table_read(const char *path, struct ShamTargetTable *table);

/** @brief Release a table and leave it empty; an empty one is left as it is */
void sham_target_table_free(struct ShamTargetTable *table);

/**
 * @brief   The table's mass function at one redshift, for the simulation's Hubble parameter
 *
 * @param   table     Table
 * @param   redshift  Redshift, from the table's lowest to its highest
 * @param   hubble    The simulation's Hubble parameter
 * @param   function  Receives the mass function; it does not refer to the table afterwards
 * @return  0 on success; -1, after logging the file and the value, for a redshift outside the
 *          table, a Hubble parameter that is not finite and positive, or a table that gives no mass
 *          function at the two
 */
int sham_target_table_mass_function(const struct ShamTargetTable *table, double redshift,
                                    double hubble, struct ShamMassFunction *function);

#endif /* SHAM_TARGET_TABLE_H */
