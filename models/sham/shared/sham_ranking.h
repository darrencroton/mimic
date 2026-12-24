/**
 * @file    sham_ranking.h
 * @brief   The order of a population by a halo property, and a second order correlated with it
 *
 * See sham_population.h for the contract of an operation.
 *
 * Ranking. Every value is rounded to float, so that two computed values that differ in their last
 * bits tie as they should. The resolved rows come first, by value from high to low, and then the
 * unresolved ones. Equal values, and unresolved rows among themselves, are ordered by a hash of the
 * run seed, the property with its parameter, and the row's UniqueGalaxyID (sham_random.h), so two
 * callers that rank the same population on the same property, with the same parameter and seed,
 * share every rank. The zero-based rank k runs over the whole population of N rows, over all tasks.
 *
 * Coupling gives a second quantity an order correlated with the first, for a Spearman rank
 * correlation rho_S. It keeps the order for rho_S = 1 and reverses it for -1, exactly. Otherwise it
 * draws from a Gaussian copula, and N rows have the correlation rho_S only in the limit of large N:
 * with u = 1 - (k + 1/2) / N, r = 2 sin(pi rho_S / 6) and eps a standard Gaussian of the row's own,
 * the rows are ranked again by
 *
 *     q = r Phi^-1(u) + sqrt(1 - r^2) eps
 *
 * from high to low, Phi being the normal integral.
 */

#ifndef SHAM_RANKING_H
#define SHAM_RANKING_H

#include <stdint.h>

#include "module_interface.h"

#include "shared/sham_population.h"
#include "shared/sham_rank_property.h"

/** The order of a population; the resolved rows hold ranks 0 to num_resolved - 1 */
struct ShamRanking {
  const struct ShamRankProperty *property; /**< What the population was ranked on */
  int64_t count;                           /**< Entries of rank: the population's rows here */
  int64_t *rank;                           /**< Rank of each, in the order of the population */
  int64_t num_ranked;                      /**< N, over all tasks */
  int64_t num_resolved;                    /**< Rows whose property is resolved, over all tasks */
};

/**
 * @brief   Rank a population on a halo property
 *
 * The population may be the catalogue or any other: no mass function is involved. Fails without a
 * property, for a row without a galaxy, a resolved row whose property is not finite, is negative or
 * is above FLT_MAX, a UniqueGalaxyID repeated on this task, and parameters the property refuses.
 *
 * Scratch: 16 bytes per row of the population, and what module_snapshot_rank() takes. The ranking
 * keeps 8 bytes per row.
 *
 * @param   ctx         Snapshot context
 * @param   population  Rows to rank
 * @param   property    A row of sham_rank_properties, or another of the caller's
 * @param   parameters  Its parameters; may be NULL for a property that has none
 * @param   seed        Run seed
 * @param   ranking     Receives the ranks; release it with sham_ranking_free()
 * @param   record      Receives each row's rank; NULL if not wanted
 * @return  0 on success, -1 on failure
 */
int sham_rank_rows(const struct SnapshotContext *ctx, const struct ShamPopulation *population,
                   const struct ShamRankProperty *property,
                   const struct ShamRankParameters *parameters, int64_t seed,
                   struct ShamRanking *ranking, const struct ShamRowRecord *record);

/**
 * @brief   Replace the ranks of a population by a second order, correlated with the first
 *
 * Complete over all tasks when it returns. Fails for a ranking that names no property, for a rho_S
 * outside [-1, 1], for any other than 1 if the property ranked on can be unresolved, and for a
 * ranking with another number of rows than the population. On failure the ranks are as they were,
 * and the caller still releases them.
 *
 * The Gaussians are drawn afresh at every snapshot, whatever the scatter in mass does.
 *
 * Scratch: 24 bytes per row of the population, and what module_snapshot_rank() takes.
 *
 * @param   ctx         Snapshot context
 * @param   population  The population that was ranked
 * @param   rho_s       Spearman rank correlation sought between the two orders
 * @param   stream      Name of the random stream, such as SHAM_STREAM_BLACK_HOLE_MASS_COUPLING
 * @param   seed        Run seed
 * @param   ranking     In: the ranks k of sham_rank_rows(). Out: the coupled ranks
 * @param   record      Receives each row's final rank; NULL if not wanted
 * @return  0 on success, -1 on failure
 */
int sham_couple_ranks(const struct SnapshotContext *ctx, const struct ShamPopulation *population,
                      double rho_s, const char *stream, int64_t seed, struct ShamRanking *ranking,
                      const struct ShamRowRecord *record);

/** @brief Release a ranking and leave it empty */
void sham_ranking_free(struct ShamRanking *ranking);

/** @brief Phi^-1(u), the standard normal deviate exceeded with probability 1 - u; u in (0, 1) */
double sham_normal_quantile(double u);

#endif /* SHAM_RANKING_H */
