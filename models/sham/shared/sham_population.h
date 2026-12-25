/**
 * @file    sham_population.h
 * @brief   The rows of one snapshot, and the choice of those that enter the matching
 *
 * Matching runs in up to four operations over the rows of one snapshot, each of which can also be
 * called alone:
 *
 *   sham_select_catalogue()  which rows are in the catalogue            (this file)
 *   sham_rank_rows()         their order by a halo property             (sham_ranking.h)
 *   sham_couple_ranks()      a second quantity's order, if it has one   (sham_ranking.h)
 *   sham_assign_masses()     a mass and a status for every row          (sham_assignment.h)
 *
 * Common contract. An operation runs in a process_snapshot callback. Under several tasks each holds
 * a part of the snapshot, and every task calls every operation with the same arguments apart from
 * its rows, of which it may have none. Every total returned is over all tasks and the same on each.
 * An operation returns 0, or -1 on every task when any task failed, after logging the reason and
 * before writing to anything but its own result structure, which is then empty. The exception is
 * sham_couple_ranks(), whose result is the ranking it was given: a failed coupling leaves that as
 * it was, and the caller still frees it. No result depends on the order of the rows. UniqueGalaxyID
 * must be unique, which is the caller's to ensure: selection and ranking refuse a repeat on one
 * task, but coupling and assignment may not notice one, and one across two tasks may go unnoticed.
 *
 * The catalogue is every row of Type 0 or 1 whose ShamVpeak is at or above a floor. The floor is a
 * fixed value, or is found from the completeness of the snapshot in bins of ShamVpeak whose edges
 * are e_i = 10^(0.02 i) km/s, i = 0 to 200, a row being in bin i if e_i <= ShamVpeak < e_(i+1). A
 * bin with fewer than 100 rows is sparse and says nothing. Any other qualifies if a given fraction
 * of its rows, or more, reached a given peak particle count (ShamNpeak), and fails if not. The
 * floor is the lower edge of the lowest qualifying bin with no failing bin above it.
 */

#ifndef SHAM_POPULATION_H
#define SHAM_POPULATION_H

#include <stdbool.h>
#include <stdint.h>

#include "module_interface.h"
#include "types.h"

/** Bins of ShamVpeak; they span 1 to 10^4 km/s, and a row at or above the last edge is an error */
#define SHAM_VPEAK_BINS 200

/** A bin with fewer rows than this over all tasks neither qualifies nor fails */
#define SHAM_VPEAK_BIN_MIN_ROWS 100

/** One task's rows of a snapshot, and those of them an operation works on */
struct ShamPopulation {
  const struct Halo *halos; /**< Every row of the snapshot; borrowed */
  int64_t num_halos;
  int64_t *rows; /**< Index in halos of each row of the population, none twice */
  int64_t count; /**< Entries of rows */
};

/** Where the floor in ShamVpeak comes from */
struct ShamFloorRule {
  bool fixed;                   /**< Whether velocity is the floor; otherwise it is found */
  double velocity;              /**< The fixed floor, km/s; from the first bin edge to the last */
  double completeness_fraction; /**< Fraction of a bin's rows that must be complete, 0 to 1 */
  int min_particles;            /**< ShamNpeak from which a row is complete */
};

/** What the selection found, over all tasks */
struct ShamSelection {
  bool has_floor;           /**< False only if the floor had to be found and num_rows is 0 */
  double floor;             /**< km/s */
  int64_t num_rows;         /**< Rows of Type 0 or 1 */
  int64_t num_catalogue;    /**< Those in the catalogue: N */
  double row_density;       /**< num_rows per Mpc^3 */
  double catalogue_density; /**< num_catalogue per Mpc^3 */
  int64_t bin_rows[SHAM_VPEAK_BINS];     /**< Rows in each bin */
  int64_t bin_complete[SHAM_VPEAK_BINS]; /**< Those with ShamNpeak >= min_particles */
};

/**
 * Values of each row that an operation writes on request: arrays of the caller, one entry per row
 * of the snapshot (num_halos). An array that is not wanted is NULL.
 */
struct ShamRowRecord {
  int64_t *rank;              /**< From sham_rank_rows(); -1 outside the population */
  int64_t *final_rank;        /**< From sham_couple_ranks() and sham_assign_masses(); -1 as above */
  double *log_mass;           /**< log10 M [Msun] before scatter; NAN unless the status is 1 */
  double *deviate;            /**< Gaussian deviate of the scatter; NAN unless the status is 1 */
  double *scattered_log_mass; /**< log10 M [Msun] after scatter; NAN unless the status is 1 */
};

/** @brief Lower edge of a bin of ShamVpeak, km/s; the edge of bin SHAM_VPEAK_BINS is the last */
double sham_vpeak_bin_edge(int bin);

/**
 * @brief   Select the catalogue of a snapshot
 *
 * Fails for a missing galaxy, a UniqueGalaxyID repeated on this task, a Type 0 or 1 row whose
 * ShamVpeak is not finite, is negative or is at or above the last bin edge, and a floor that has to
 * be found in a snapshot with Type 0 or 1 rows but no bin to give it. A snapshot without such rows,
 * or with none at or above a fixed floor, gives an empty catalogue.
 *
 * Scratch: 8 bytes per row of the snapshot. The catalogue keeps 8 bytes for each of its rows.
 *
 * @param   ctx        Snapshot context
 * @param   halos      The task's rows; borrowed by @p catalogue. May be NULL if there are none
 * @param   num_halos  Number of rows
 * @param   rule       Where the floor comes from
 * @param   catalogue  Receives the catalogue; release it with sham_population_free()
 * @param   selection  Receives the floor and what led to it
 * @return  0 on success, -1 on failure
 */
int sham_select_catalogue(const struct SnapshotContext *ctx, const struct Halo *halos,
                          int64_t num_halos, const struct ShamFloorRule *rule,
                          struct ShamPopulation *catalogue, struct ShamSelection *selection);

/** @brief Release a population made by sham_select_catalogue() and leave it empty */
void sham_population_free(struct ShamPopulation *population);

// ----------------------------------------------------------------------------
// For the other operations
// ----------------------------------------------------------------------------

/** @brief Whether a context has what the operations read; logs what is wrong */
bool sham_context_valid(const char *operation, const struct SnapshotContext *ctx);

/** @brief Whether every entry of a population is a row that has a galaxy; logs the first if not */
bool sham_population_valid(const char *operation, const struct ShamPopulation *population);

/**
 * @brief   Whether a population repeats a UniqueGalaxyID on this task, naming the rows if so
 *
 * Scratch: 8 bytes per row of the population.
 */
bool sham_population_repeats_id(const char *operation, const struct ShamPopulation *population);

/**
 * @brief   Agree between tasks whether any of them failed; a collective
 *
 * @return  True on every task if any passed true, after logging it on the others
 */
bool sham_any_task_failed(const char *operation, const struct SnapshotContext *ctx, bool failed);

#endif /* SHAM_POPULATION_H */
