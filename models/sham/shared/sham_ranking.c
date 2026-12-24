/**
 * @file    sham_ranking.c
 * @brief   The order of a population by a halo property, and a second order correlated with it
 *
 * sham_ranking.h defines both orders. Each is one module_snapshot_rank() over keys of a value and
 * the hash that settles ties, which is a bijection of the row's ID. A coupling of 1 or -1 needs
 * none: it keeps or reverses the ranks.
 */

#include <float.h>
#include <inttypes.h>
#include <math.h>
#include <stddef.h>
#include <string.h>

#include "error.h"
#include "memory.h"
#include "snapshot_collectives.h"

#include "shared/sham_random.h"
#include "shared/sham_ranking.h"

#define PI 3.14159265358979323846

// ============================================================================
// RANKING
// ============================================================================

/**
 * @brief   Rank keys over all tasks
 *
 * @return  Tracked array of a rank per key, which the caller frees; NULL, on every task, on failure
 */
static int64_t *rank_keys(const char *operation, const struct SnapshotContext *ctx,
                          const struct ShamPopulation *population,
                          const struct SnapshotRankKey *keys) {
  int64_t *ranks = mymalloc_cat((size_t)population->count * sizeof(*ranks), MEM_UTILITY);
  if (module_snapshot_rank(ctx, keys, population->count, ranks) != 0) {
    /* the collective knows an ID repeated on this task by its hash alone */
    (void)sham_population_repeats_id(operation, population);
    ERROR_LOG("SHAM %s: snapshot %d could not be ranked", operation, ctx->snapshot_number);
    myfree(ranks);
    return NULL;
  }
  return ranks;
}

/**
 * @brief   Form the key of every row, and count the resolved ones
 *
 * An unresolved row's value is minus infinity, which puts it after every resolved one.
 *
 * @return  False after logging the first row whose value cannot be ranked
 */
static bool build_property_keys(const struct SnapshotContext *ctx,
                                const struct ShamPopulation *population,
                                const struct ShamRankProperty *property,
                                const struct ShamRankParameters *parameters, uint64_t tie_key,
                                struct SnapshotRankKey *keys, int64_t *num_resolved) {
  for (int64_t i = 0; i < population->count; i++) {
    const struct Halo *halo = &population->halos[population->rows[i]];
    keys[i].id = sham_tie_hash(tie_key, halo->UniqueGalaxyID);
    keys[i].value = -INFINITY;
    if (property->resolved == NULL || property->resolved(ctx, halo, parameters)) {
      const double value = property->value(ctx, halo, parameters);
      if (!(value >= 0.0 && value <= (double)FLT_MAX)) {
        ERROR_LOG("SHAM rank: row %" PRId64 " (UniqueGalaxyID %lld) has %s = %.17g; it must be "
                  "finite as a float and not negative",
                  population->rows[i], halo->UniqueGalaxyID, property->name, value);
        return false;
      }
      keys[i].value = (double)(float)value;
      (*num_resolved)++;
    }
  }
  return true;
}

/** @brief Write ranks by row of the snapshot, -1 outside the population, unless not wanted */
static void write_ranks(const struct ShamPopulation *population, const int64_t *ranks,
                        int64_t *by_row) {
  if (by_row == NULL) {
    return;
  }
  for (int64_t row = 0; row < population->num_halos; row++) {
    by_row[row] = -1;
  }
  for (int64_t i = 0; i < population->count; i++) {
    by_row[population->rows[i]] = ranks[i];
  }
}

int sham_rank_rows(const struct SnapshotContext *ctx, const struct ShamPopulation *population,
                   const struct ShamRankProperty *property,
                   const struct ShamRankParameters *parameters, int64_t seed,
                   struct ShamRanking *ranking, const struct ShamRowRecord *record) {
  memset(ranking, 0, sizeof(*ranking));
  if (property == NULL) {
    ERROR_LOG("SHAM rank: called without a property to rank on");
    return -1;
  }
  uint64_t parameter = 0;
  if (!sham_context_valid("rank", ctx) ||
      (property->identify != NULL && property->identify(ctx, parameters, &parameter) != 0)) {
    return -1;
  }

  struct SnapshotRankKey *keys = NULL;
  int64_t num_resolved = 0;
  bool failed = !sham_population_valid("rank", population);
  if (!failed) {
    keys = mymalloc_cat((size_t)population->count * sizeof(*keys), MEM_UTILITY);
    failed =
        !build_property_keys(ctx, population, property, parameters,
                             sham_tie_key(seed, property->name, parameter), keys, &num_resolved);
  }
  int64_t *ranks = NULL;
  if (!sham_any_task_failed("rank", ctx, failed)) {
    ranks = rank_keys("rank", ctx, population, keys);
  }
  myfree(keys);
  if (ranks == NULL) {
    return -1;
  }
  int64_t totals[2] = {population->count, num_resolved};
  if (module_snapshot_sum_i64(ctx, totals, 2) != 0) {
    myfree(ranks);
    return -1;
  }

  ranking->property = property;
  ranking->count = population->count;
  ranking->rank = ranks;
  ranking->num_ranked = totals[0];
  ranking->num_resolved = totals[1];
  if (record != NULL) {
    write_ranks(population, ranks, record->rank);
  }
  return 0;
}

void sham_ranking_free(struct ShamRanking *ranking) {
  myfree(ranking->rank);
  memset(ranking, 0, sizeof(*ranking));
}

// ============================================================================
// COUPLING
// ============================================================================

/** @brief Ratio of two polynomials of degree 7, their coefficients from the constant up */
static double rational(const double *numerator, const double *denominator, double x) {
  double top = numerator[7];
  double bottom = denominator[7];
  for (int i = 6; i >= 0; i--) {
    top = top * x + numerator[i];
    bottom = bottom * x + denominator[i];
  }
  return top / bottom;
}

/** Algorithm AS 241 (PPND16) of Wichura (1988), good to about one part in 10^16 */
double sham_normal_quantile(double u) {
  /* |u - 1/2| <= 0.425 */
  static const double centre_top[8] = {3.3871328727963666080e+0, 1.3314166789178437745e+2,
                                       1.9715909503065514427e+3, 1.3731693765509461125e+4,
                                       4.5921953931549871457e+4, 6.7265770927008700853e+4,
                                       3.3430575583588128105e+4, 2.5090809287301226727e+3};
  static const double centre_bottom[8] = {1.0,
                                          4.2313330701600911252e+1,
                                          6.8718700749205790830e+2,
                                          5.3941960214247511077e+3,
                                          2.1213794301586595867e+4,
                                          3.9307895800092710610e+4,
                                          2.8729085735721942674e+4,
                                          5.2264952788528545610e+3};
  /* further out, with s = sqrt(-ln(distance to the nearer end)): s <= 5 */
  static const double middle_top[8] = {1.42343711074968357734e+0, 4.63033784615654529590e+0,
                                       5.76949722146069140550e+0, 3.64784832476320460504e+0,
                                       1.27045825245236838258e+0, 2.41780725177450611770e-1,
                                       2.27238449892691845833e-2, 7.74545014278341407640e-4};
  static const double middle_bottom[8] = {1.0,
                                          2.05319162663775882187e+0,
                                          1.67638483018380384940e+0,
                                          6.89767334985100004550e-1,
                                          1.48103976427480074590e-1,
                                          1.51986665636164571966e-2,
                                          5.47593808499534494600e-4,
                                          1.05075007164441684324e-9};
  /* s > 5 */
  static const double far_top[8] = {6.65790464350110377720e+0, 5.46378491116411436990e+0,
                                    1.78482653991729133580e+0, 2.96560571828504891230e-1,
                                    2.65321895265761230930e-2, 1.24266094738807843860e-3,
                                    2.71155556874348757815e-5, 2.01033439929228813265e-7};
  static const double far_bottom[8] = {1.0,
                                       5.99832206555887937690e-1,
                                       1.36929880922735805310e-1,
                                       1.48753612908506148525e-2,
                                       7.86869131145613259100e-4,
                                       1.84631831751005468180e-5,
                                       1.42151175831644588870e-7,
                                       2.04426310338993978564e-15};

  const double from_centre = u - 0.5;
  if (fabs(from_centre) <= 0.425) {
    return from_centre * rational(centre_top, centre_bottom, 0.180625 - from_centre * from_centre);
  }
  const double s = sqrt(-log((from_centre < 0.0) ? u : 1.0 - u));
  const double size = (s <= 5.0) ? rational(middle_top, middle_bottom, s - 1.6)
                                 : rational(far_top, far_bottom, s - 5.0);
  return (from_centre < 0.0) ? -size : size;
}

/** @brief Whether a correlation can be asked for, given what was ranked on; logs why not */
static bool correlation_valid(double rho_s, const struct ShamRankProperty *property) {
  if (property == NULL) {
    ERROR_LOG("SHAM couple: the ranking names no property; it is empty or was released");
    return false;
  }
  if (!(rho_s >= -1.0 && rho_s <= 1.0)) {
    ERROR_LOG("SHAM couple: rho_S = %.17g is not from -1 to 1", rho_s);
    return false;
  }
  if (rho_s != 1.0 && property->resolved != NULL) {
    ERROR_LOG("SHAM couple: rho_S = %.17g with a ranking on %s, which some rows may not have "
              "resolved; only rho_S = 1 keeps those rows last",
              rho_s, property->name);
    return false;
  }
  return true;
}

/** @brief Form each row's q and the hash that settles its ties */
static void build_coupling_keys(const struct SnapshotContext *ctx,
                                const struct ShamPopulation *population,
                                const struct ShamRanking *ranking, double rho_s, const char *stream,
                                int64_t seed, struct SnapshotRankKey *keys) {
  const double r = 2.0 * sin(PI * rho_s / 6.0);
  const double noise = sqrt(1.0 - r * r);
  const uint64_t draws = sham_stream(seed, stream, (uint64_t)ctx->snapshot_number);
  const uint64_t tie_key = sham_coupling_tie_key(seed);
  for (int64_t i = 0; i < population->count; i++) {
    const int64_t id = population->halos[population->rows[i]].UniqueGalaxyID;
    const double u = 1.0 - ((double)ranking->rank[i] + 0.5) / (double)ranking->num_ranked;
    const double eps = sham_gaussian(sham_stream_key(draws, id));
    keys[i].value = r * sham_normal_quantile(u) + noise * eps;
    keys[i].id = sham_tie_hash(tie_key, id);
  }
}

int sham_couple_ranks(const struct SnapshotContext *ctx, const struct ShamPopulation *population,
                      double rho_s, const char *stream, int64_t seed, struct ShamRanking *ranking,
                      const struct ShamRowRecord *record) {
  if (!sham_context_valid("couple", ctx) || !correlation_valid(rho_s, ranking->property)) {
    return -1;
  }
  bool failed = !sham_population_valid("couple", population);
  if (!failed && ranking->count != population->count) {
    ERROR_LOG("SHAM couple: %" PRId64 " ranks for a population of %" PRId64 " rows", ranking->count,
              population->count);
    failed = true;
  }
  if (sham_any_task_failed("couple", ctx, failed)) {
    return -1;
  }
  if (rho_s == -1.0) {
    for (int64_t i = 0; i < ranking->count; i++) {
      ranking->rank[i] = ranking->num_ranked - 1 - ranking->rank[i];
    }
  } else if (rho_s != 1.0) {
    struct SnapshotRankKey *keys =
        mymalloc_cat((size_t)population->count * sizeof(*keys), MEM_UTILITY);
    build_coupling_keys(ctx, population, ranking, rho_s, stream, seed, keys);
    int64_t *coupled = rank_keys("couple", ctx, population, keys);
    myfree(keys);
    if (coupled == NULL) {
      return -1;
    }
    myfree(ranking->rank);
    ranking->rank = coupled;
  }
  if (record != NULL) {
    write_ranks(population, ranking->rank, record->final_rank);
  }
  return 0;
}
