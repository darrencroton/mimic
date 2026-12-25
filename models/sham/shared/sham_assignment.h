/**
 * @file    sham_assignment.h
 * @brief   A mass and a status for every row of a snapshot, from a target mass function
 *
 * See sham_population.h for the contract of an operation.
 *
 * The row of final rank K in the volume V has the number density n = (K + 1/2) / V. Its intrinsic
 * mass m is the one at which the intrinsic mass function holds that density above it, and its mass
 * is log10 M = m + sigma g, g being the row's Gaussian from the quantity's scatter stream
 * (sham_scatter.h). An unresolved row gets no mass even where its density could be assigned.
 *
 * A matched quantity is a caller that supplies struct ShamMatchedQuantity and two output arrays,
 * and copies them into its properties.
 */

#ifndef SHAM_ASSIGNMENT_H
#define SHAM_ASSIGNMENT_H

#include <stdbool.h>
#include <stdint.h>

#include "module_interface.h"

#include "shared/sham_population.h"
#include "shared/sham_ranking.h"
#include "shared/sham_scatter.h"

/** What became of a row. Its mass is 0 unless it was assigned one */
enum ShamStatus {
  SHAM_STATUS_ASSIGNED = 1,         /**< It has a mass */
  SHAM_STATUS_NOT_IN_CATALOGUE = 0, /**< It is not in the catalogue */
  SHAM_STATUS_UNRESOLVED = -1,      /**< In the catalogue, but its rank property is unresolved */
  SHAM_STATUS_BEYOND_TARGET = -2,   /**< Its density is above the total of the mass function */
  SHAM_STATUS_NOT_MATCHED = -3,     /**< Its snapshot is not matched; never set by an assignment */
};

/** A quantity to match: what makes one different from another */
struct ShamMatchedQuantity {
  const char *name;                  /**< For messages, such as "stellar mass" */
  const char *scatter_stream;        /**< Its stream, such as SHAM_STREAM_STELLAR_MASS_SCATTER */
  bool persistent_scatter;           /**< Whether a branch keeps its deviate at every snapshot */
  const struct ShamScatter *scatter; /**< Target and scatter, built for the simulation's volume */
};

/** What an assignment did, over all tasks */
struct ShamAssignment {
  int64_t num_assigned; /**< Rows of each status; together, every row of the snapshot */
  int64_t num_not_in_catalogue;
  int64_t num_unresolved;
  int64_t num_beyond_target;
  struct ShamLeakage leakage;   /**< The assignable density and the leakage mass */
  bool has_reconvolution_error; /**< Whether reconvolution_error is available */
  double reconvolution_error;   /**< Of the scatter; see struct ShamScatter */
};

/**
 * @brief   Assign masses to a ranked population
 *
 * Every row of the snapshot receives a status and a mass. Fails if a mass cannot be stored as a
 * finite positive float, or the ranking has another number of rows than the population, and then
 * writes neither.
 *
 * Scratch: 8 bytes per row of the population, and 24 more if @p record is given; with scatter, up
 * to 16 bytes per cell of the target as well (sham_scatter.h).
 *
 * @param   ctx         Snapshot context
 * @param   population  The population that was ranked
 * @param   ranking     Its final order, coupled or not
 * @param   quantity    What to match
 * @param   seed        Run seed
 * @param   status      Receives an enum ShamStatus for every row of the snapshot
 * @param   mass        Receives M h / 1e10, 1e10 Msun/h, for every row of the snapshot
 * @param   record      Receives each row's final rank, masses and deviate; NULL if not wanted
 * @param   assignment  Receives the totals
 * @return  0 on success, -1 on failure
 */
int sham_assign_masses(const struct SnapshotContext *ctx, const struct ShamPopulation *population,
                       const struct ShamRanking *ranking,
                       const struct ShamMatchedQuantity *quantity, int64_t seed, int *status,
                       float *mass, const struct ShamRowRecord *record,
                       struct ShamAssignment *assignment);

#endif /* SHAM_ASSIGNMENT_H */
