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

/** @brief Result of one row from its final rank; -1, after logging, for a mass it cannot store */
static int assign_row(const struct ShamMatchedQuantity *quantity, uint64_t draws, double hubble,
                      int64_t num_resolved, int64_t rank, int64_t id, struct RowResult *result) {
  const struct ShamScatter *scatter = quantity->scatter;
  result->mass = 0.0f;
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
  const double deviate = sham_gaussian(sham_stream_key(draws, id));
  result->status = SHAM_STATUS_ASSIGNED;
  return sham_stored_mass(sham_scatter_offset(scatter, log_mass, deviate), hubble, &result->mass);
}

/** @brief Assign every row of the population into scratch; false after logging a failure */
static bool assign_population(const struct SnapshotContext *ctx,
                              const struct ShamPopulation *population,
                              const struct ShamRanking *ranking,
                              const struct ShamMatchedQuantity *quantity, int64_t seed,
                              struct RowResult *results) {
  const uint64_t snapshot =
      quantity->persistent_scatter ? SHAM_STREAM_PERSISTENT : (uint64_t)ctx->snapshot_number;
  const uint64_t draws = sham_stream(seed, quantity->scatter_stream, snapshot);
  for (int64_t i = 0; i < population->count; i++) {
    const int64_t row = population->rows[i];
    const long long id = population->halos[row].UniqueGalaxyID;
    if (assign_row(quantity, draws, ctx->params->Hubble_h, ranking->num_resolved, ranking->rank[i],
                   id, &results[i]) != 0) {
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
  int64_t counts[3] = {0, 0, 0};
  for (int64_t i = 0; i < population->count; i++) {
    counts[0] += results[i].status == SHAM_STATUS_ASSIGNED;
    counts[1] += results[i].status == SHAM_STATUS_UNRESOLVED;
    counts[2] += results[i].status == SHAM_STATUS_BEYOND_TARGET;
  }
  if (module_snapshot_sum_i64(ctx, counts, 3) != 0) {
    return -1;
  }
  assignment->num_assigned = counts[0];
  assignment->num_unresolved = counts[1];
  assignment->num_beyond_target = counts[2];
  return 0;
}

int sham_assign_masses(const struct SnapshotContext *ctx, const struct ShamPopulation *population,
                       const struct ShamRanking *ranking,
                       const struct ShamMatchedQuantity *quantity, int64_t seed, int *status,
                       float *mass, struct ShamAssignment *assignment) {
  memset(assignment, 0, sizeof(*assignment));
  if (!sham_context_valid("assign", ctx)) {
    return -1;
  }
  struct RowResult *results = NULL;
  bool failed = !sham_population_valid("assign", population);
  if (!failed && ranking->count != population->count) {
    ERROR_LOG("SHAM assign: %" PRId64 " ranks for a population of %" PRId64 " rows", ranking->count,
              population->count);
    failed = true;
  }
  if (!failed) {
    results = mymalloc_cat((size_t)population->count * sizeof(*results), MEM_UTILITY);
    failed = !assign_population(ctx, population, ranking, quantity, seed, results);
  }

  struct ShamAssignment totals;
  memset(&totals, 0, sizeof(totals));
  if (sham_any_task_failed("assign", ctx, failed) ||
      count_statuses(ctx, population, results, &totals) != 0) {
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
  myfree(results);
  *assignment = totals;
  return 0;
}
