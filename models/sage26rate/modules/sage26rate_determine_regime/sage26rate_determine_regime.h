/**
 * @file    sage26rate_determine_regime.h
 * @brief   The CGM regime classifier's first-sighting and classification steps, per-row record
 *          and test seam
 *
 * sage26rate_determine_regime implements SAGE26's determine_and_store_regime. This header declares
 * what its tests need beyond the module's lifecycle entries:
 *
 * - sage26rate_determine_regime_first_sighting(), which sets a row's RegimeDraw the first time the
 *   module sees it;
 * - sage26rate_determine_regime_classify(), which classifies one row against a stored draw and
 *   refuses a row whose draw is still unset;
 * - struct Sage26rateRegimeRowTrace, the classifier's values for one row: SAGE26's locals Mshock,
 *   mass_ratio, x and hot_fraction, the draw the row held, the deviate compared, whether the
 *   draw branch was taken, and the Regime chosen;
 * - struct Sage26rateRegimeSeam and sage26rate_determine_regime_set_test_seam(), the test seam.
 * With a seam installed, classification takes each deviate from the seam's deviate() instead of the
 *   row's stored draw, and process() reports every classified row to its observe(). A row that
 *   takes the no-draw branch (mass_ratio <= 0.0) never calls deviate(), so a test sees which
 *   rows requested a deviate and in what order. Without a seam (the production state, and after
 *   sage26rate_determine_regime_set_test_seam(NULL)) the comparison uses the stored draw and
 *   nothing is reported.
 *
 * The seam holds no random state: it only redirects where the compared deviate comes from. It is
 * for tests; a run never installs one.
 */

#ifndef SAGE26RATE_DETERMINE_REGIME_H
#define SAGE26RATE_DETERMINE_REGIME_H

#include "types.h"

/** SAGE26's sigmoid width in dex, the double local delta_log_M */
#define SAGE26RATE_REGIME_DELTA_LOG_M 0.1

/** The classifier's values for one row (each double as SAGE26 forms it) */
struct Sage26rateRegimeRowTrace {
  int row;                    /**< Index of the row in the FoF workspace */
  long long unique_galaxy_id; /**< The row's UniqueGalaxyID */
  long long most_bound_id;    /**< The row's current MostBoundID */
  int snapshot;               /**< ctx->snapshot_number, the snapshot being evolved to */
  double stored_draw;         /**< The row's RegimeDraw */
  double mshock;              /**< MShockMsun * Hubble_h / 1.0e10, in 1e10 Msun/h */
  double mass_ratio;          /**< (double)(float)Mvir / Mshock */
  double x;                   /**< log10(mass_ratio) / delta_log_M; NaN on the no-draw branch */
  double hot_fraction;        /**< 1.0 / (1.0 + exp(-x)); NaN on the no-draw branch */
  double deviate;             /**< The deviate compared with hot_fraction: the stored draw, or
                                   the seam's; NaN without one */
  int drew;                   /**< 1 when the row requested a deviate (mass_ratio not <= 0.0) */
  int regime;                 /**< The Regime written: 0 CGM, 1 hot */
};

/**
 * @brief The deviate for one row on the draw branch, in place of its stored draw
 *
 * @param user  The seam's user pointer
 * @param row   The row's values so far (mshock, mass_ratio, stored_draw, x and hot_fraction are
 *              set; deviate, drew and regime are not yet)
 * @return The deviate the classifier compares with hot_fraction
 */
typedef double (*Sage26rateRegimeDeviateFn)(void *user, const struct Sage26rateRegimeRowTrace *row);

/** @brief Report one classified row (every field set) */
typedef void (*Sage26rateRegimeObserveFn)(void *user, const struct Sage26rateRegimeRowTrace *row);

/** The test seam: where deviates come from, and who sees each classified row */
struct Sage26rateRegimeSeam {
  Sage26rateRegimeDeviateFn deviate; /**< Required: the deviate of each drawing row */
  Sage26rateRegimeObserveFn observe; /**< Optional (NULL): told each classified row */
  void *user;                        /**< Passed to both */
};

/**
 * @brief Set a row's RegimeDraw the first time it is seen
 *
 * A row whose RegimeDraw is unset takes halo_uniform of its MostBoundID, the snapshot and stream
 * 2; a row whose RegimeDraw is set is left unchanged, whatever its MostBoundID now is.
 *
 * @param row       A row with a galaxy
 * @param snapshot  The snapshot being evolved to (ctx->snapshot_number)
 * @return 1 when the draw was set, 0 when the row already had one
 */
int sage26rate_determine_regime_first_sighting(struct Halo *row, int snapshot);

/**
 * @brief Classify one row against its stored draw
 *
 * Refuses a row whose stored draw is unset, with an ERROR_LOG naming the row, before any other
 * step, and writes nothing. Otherwise sets the trace's values and Regime. The caller sets
 * t->row, t->unique_galaxy_id, t->most_bound_id and t->snapshot.
 *
 * @param mvir         The row's core Mvir, narrowed here to the float SAGE26 holds
 * @param mshock       The shock mass in 1e10 Msun/h, formed by the caller as SAGE26 forms it
 * @param stored_draw  The row's RegimeDraw
 * @param t            Receives the row's values, including the regime
 * @return 0 when classified; -1 when refused
 */
int sage26rate_determine_regime_classify(double mvir, double mshock, double stored_draw,
                                         struct Sage26rateRegimeRowTrace *t);

/**
 * @brief Install a test seam (copied), or restore the stored draw with NULL
 *
 * A seam whose deviate() is NULL is treated as NULL.
 */
void sage26rate_determine_regime_set_test_seam(const struct Sage26rateRegimeSeam *seam);

#endif /* SAGE26RATE_DETERMINE_REGIME_H */
