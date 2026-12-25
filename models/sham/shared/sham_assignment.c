/**
 * @file    sham_assignment.c
 * @brief   A mass and a status for every row of a snapshot, from a target mass function
 *
 * sham_assignment.h defines both. Results go to scratch until every task has succeeded.
 */

#include <inttypes.h>
#include <math.h>
#include <stddef.h>
#include <string.h>

#include "error.h"
#include "memory.h"
#include "snapshot_collectives.h"

#include "shared/sham_assignment.h"
#include "shared/sham_mass_function.h"
#include "shared/sham_random.h"

/** What a row of the population receives */
struct RowResult {
  float mass;
  int status;
};

/** A row's masses and deviate, kept only if the caller wants a struct ShamRowRecord */
struct RowMasses {
  double log_mass;
  double deviate;
  double scattered_log_mass;
};

/** @brief Result of one row from its final rank; -1, after logging, for a mass it cannot store */
static int assign_row(const struct ShamMatchedQuantity *quantity, uint64_t draws, double hubble,
                      int64_t num_resolved, int64_t rank, int64_t id, struct RowResult *result,
                      struct RowMasses *masses) {
  const struct ShamScatter *scatter = quantity->scatter;
  result->mass = 0.0f;
  masses->log_mass = NAN;
  masses->deviate = NAN;
  masses->scattered_log_mass = NAN;
  /* unresolved rows hold the last ranks, and an order that has any is never coupled */
  if (rank >= num_resolved) {
    result->status = SHAM_STATUS_UNRESOLVED;
    return 0;
  }
  double log_mass;
  if (!sham_mass_function_inverse(sham_scatter_intrinsic(scatter),
                                  sham_rank_density(rank, scatter->volume), &log_mass)) {
    result->status = SHAM_STATUS_BEYOND_TARGET;
    return 0;
  }
  masses->log_mass = log_mass;
  masses->deviate = sham_gaussian(sham_stream_key(draws, id));
  masses->scattered_log_mass = sham_scatter_offset(scatter, log_mass, masses->deviate);
  result->status = SHAM_STATUS_ASSIGNED;
  return sham_stored_mass(masses->scattered_log_mass, hubble, &result->mass);
}

/** @brief Assign every row of the population into scratch; false after logging a failure */
static bool assign_population(const struct SnapshotContext *ctx,
                              const struct ShamPopulation *population,
                              const struct ShamRanking *ranking,
                              const struct ShamMatchedQuantity *quantity, int64_t seed,
                              struct RowResult *results, struct RowMasses *masses) {
  const uint64_t snapshot =
      quantity->persistent_scatter ? SHAM_STREAM_PERSISTENT : (uint64_t)ctx->snapshot_number;
  const uint64_t draws = sham_stream(seed, quantity->scatter_stream, snapshot);
  for (int64_t i = 0; i < population->count; i++) {
    const int64_t row = population->rows[i];
    const long long id = population->halos[row].UniqueGalaxyID;
    struct RowMasses unrecorded;
    if (assign_row(quantity, draws, ctx->params->Hubble_h, ranking->num_resolved, ranking->rank[i],
                   id, &results[i], (masses != NULL) ? &masses[i] : &unrecorded) != 0) {
      ERROR_LOG("SHAM assign: row %" PRId64 " (UniqueGalaxyID %lld), of rank %" PRId64
                ", cannot be given a %s",
                row, id, ranking->rank[i], quantity->name);
      return false;
    }
  }
  return true;
}

/** @brief Count the rows of each status over all tasks; -1 if refused */
static int count_statuses(const struct SnapshotContext *ctx,
                          const struct ShamPopulation *population, const struct RowResult *results,
                          struct ShamAssignment *assignment) {
  int64_t counts[4] = {0, population->num_halos - population->count, 0, 0};
  for (int64_t i = 0; i < population->count; i++) {
    counts[0] += results[i].status == SHAM_STATUS_ASSIGNED;
    counts[2] += results[i].status == SHAM_STATUS_UNRESOLVED;
    counts[3] += results[i].status == SHAM_STATUS_BEYOND_TARGET;
  }
  if (module_snapshot_sum_i64(ctx, counts, 4) != 0) {
    return -1;
  }
  assignment->num_assigned = counts[0];
  assignment->num_not_in_catalogue = counts[1];
  assignment->num_unresolved = counts[2];
  assignment->num_beyond_target = counts[3];
  return 0;
}

/** @brief Fill an array of the record, unless it is not wanted */
static void clear_doubles(double *values, int64_t count) {
  for (int64_t i = 0; values != NULL && i < count; i++) {
    values[i] = NAN;
  }
}

/** @brief Write the record's part of an assignment */
static void write_record(const struct ShamPopulation *population, const struct ShamRanking *ranking,
                         const struct RowMasses *masses, const struct ShamRowRecord *record) {
  for (int64_t row = 0; record->final_rank != NULL && row < population->num_halos; row++) {
    record->final_rank[row] = -1;
  }
  clear_doubles(record->log_mass, population->num_halos);
  clear_doubles(record->deviate, population->num_halos);
  clear_doubles(record->scattered_log_mass, population->num_halos);
  for (int64_t i = 0; i < population->count; i++) {
    const int64_t row = population->rows[i];
    if (record->final_rank != NULL) {
      record->final_rank[row] = ranking->rank[i];
    }
    if (record->log_mass != NULL) {
      record->log_mass[row] = masses[i].log_mass;
    }
    if (record->deviate != NULL) {
      record->deviate[row] = masses[i].deviate;
    }
    if (record->scattered_log_mass != NULL) {
      record->scattered_log_mass[row] = masses[i].scattered_log_mass;
    }
  }
}

int sham_assign_masses(const struct SnapshotContext *ctx, const struct ShamPopulation *population,
                       const struct ShamRanking *ranking,
                       const struct ShamMatchedQuantity *quantity, int64_t seed, int *status,
                       float *mass, const struct ShamRowRecord *record,
                       struct ShamAssignment *assignment) {
  memset(assignment, 0, sizeof(*assignment));
  if (!sham_context_valid("assign", ctx)) {
    return -1;
  }
  struct RowResult *results = NULL;
  struct RowMasses *masses = NULL;
  bool failed = !sham_population_valid("assign", population);
  if (!failed && ranking->count != population->count) {
    ERROR_LOG("SHAM assign: %" PRId64 " ranks for a population of %" PRId64 " rows", ranking->count,
              population->count);
    failed = true;
  }
  if (!failed) {
    results = mymalloc_cat((size_t)population->count * sizeof(*results), MEM_UTILITY);
    if (record != NULL) {
      masses = mymalloc_cat((size_t)population->count * sizeof(*masses), MEM_UTILITY);
    }
    failed = !assign_population(ctx, population, ranking, quantity, seed, results, masses);
  }

  struct ShamAssignment totals;
  memset(&totals, 0, sizeof(totals));
  if (sham_any_task_failed("assign", ctx, failed) ||
      count_statuses(ctx, population, results, &totals) != 0) {
    myfree(masses);
    myfree(results);
    return -1;
  }
  sham_scatter_leakage(quantity->scatter, ranking->num_resolved, &totals.leakage);
  totals.has_reconvolution_error = quantity->scatter->has_reconvolution_error;
  totals.reconvolution_error = quantity->scatter->reconvolution_error;

  for (int64_t row = 0; row < population->num_halos; row++) {
    status[row] = SHAM_STATUS_NOT_IN_CATALOGUE;
    mass[row] = 0.0f;
  }
  for (int64_t i = 0; i < population->count; i++) {
    status[population->rows[i]] = results[i].status;
    mass[population->rows[i]] = results[i].mass;
  }
  if (record != NULL) {
    write_record(population, ranking, masses, record);
  }
  myfree(masses);
  myfree(results);
  *assignment = totals;
  return 0;
}
