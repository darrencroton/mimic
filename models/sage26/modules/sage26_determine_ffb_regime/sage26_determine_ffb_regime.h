/**
 * @file    sage26_determine_ffb_regime.h
 * @brief   The FFB classifier's first-sighting and classification steps, per-row record and test
 *          seam
 *
 * sage26_determine_ffb_regime implements SAGE26's determine_and_store_ffb_regime at
 * EnhancedStarFormationOn 1. This header declares what its tests need beyond the module's
 * lifecycle entries:
 *
 * - sage26_determine_ffb_regime_first_sighting(), which sets a row's FFBDraw the first time the
 *   module sees it;
 * - sage26_determine_ffb_regime_classify(), which classifies one row against a stored draw and
 *   refuses a row whose draw is still unset;
 * - struct Sage26FfbRowTrace, the classifier's values for one row: the keys of the draw's halo
 *   (MostBoundID and the current snapshot), the current redshift, the widened float Mvir, the
 *   fraction's locals (shared/sage_ffb_regime.h), the fraction, the draw the row held, the
 *   deviate compared and the FFBRegime chosen;
 * - struct Sage26FfbSeam and sage26_determine_ffb_regime_set_test_seam(), the test seam. With a
 *   seam installed, classification compares the seam's deviate() instead of the stored draw when
 *   one is given, and process() reports every classified row to observe(). Without a seam (the
 *   production state, and after sage26_determine_ffb_regime_set_test_seam(NULL)) the comparison
 *   uses the stored draw and nothing is reported.
 *
 * The seam holds no random state: it only lets a test place a deviate exactly at or next to the
 * fraction (the tie draw == f_ffb, which no MostBoundID can be chosen to give), and observe each
 * row. It is for tests; a run never installs one.
 */

#ifndef SAGE26_DETERMINE_FFB_REGIME_H
#define SAGE26_DETERMINE_FFB_REGIME_H

#include "shared/sage_ffb_regime.h"
#include "types.h"

/** The classifier's values for one row (each double as SAGE26 forms it) */
struct Sage26FfbRowTrace {
  int row;                                    /**< Index of the row in the FoF workspace */
  long long most_bound_id;                    /**< The row's MostBoundID (the draw's halo key) */
  int snapshot;                               /**< ctx->snapshot_number (the draw's snapshot key) */
  double redshift;                            /**< ctx->redshift (SAGE26's Zcurr) */
  double mvir;                                /**< (double)(float)Mvir, the float SAGE26 holds */
  struct MimicSageFfbFractionLocals fraction; /**< The fraction's locals */
  double f_ffb;                               /**< calculate_ffb_fraction(Mvir, Zcurr) */
  double draw;                                /**< The row's FFBDraw */
  double deviate; /**< The deviate compared with f_ffb: draw, or the seam's */
  int ffb_regime; /**< The FFBRegime written */
};

/**
 * @brief The deviate to compare for one row in place of its stored draw
 *
 * @param user  The seam's user pointer
 * @param row   The row's values so far (every field but deviate and ffb_regime is set)
 * @return The deviate the classifier compares with f_ffb
 */
typedef double (*Sage26FfbDeviateFn)(void *user, const struct Sage26FfbRowTrace *row);

/** @brief Report one classified row (every field set) */
typedef void (*Sage26FfbObserveFn)(void *user, const struct Sage26FfbRowTrace *row);

/**
 * @brief Set a row's FFBDraw the first time it is seen
 *
 * A row whose FFBDraw is unset takes halo_uniform of its MostBoundID, the snapshot and stream 3;
 * a row whose FFBDraw is set is left unchanged, whatever its MostBoundID now is.
 *
 * @param row       A row with a galaxy
 * @param snapshot  The snapshot being evolved to (ctx->snapshot_number)
 * @return 1 when the draw was set, 0 when the row already had one
 */
int sage26_determine_ffb_regime_first_sighting(struct Halo *row, int snapshot);

/**
 * @brief Classify one row against its stored draw at EnhancedStarFormationOn 1
 *
 * Refuses a row whose stored draw is unset, with an ERROR_LOG naming the row, and writes
 * nothing. Otherwise sets the trace's values and ffb_regime. The caller sets t->row,
 * t->most_bound_id, t->snapshot and t->redshift.
 *
 * @param mvir         The row's core Mvir, narrowed here to the float SAGE26 holds
 * @param hubble_h     The run's Hubble_h
 * @param stored_draw  The row's FFBDraw
 * @param t            Receives the row's values, including ffb_regime
 * @return 0 when classified; -1 when refused
 */
int sage26_determine_ffb_regime_classify(double mvir, double hubble_h, double stored_draw,
                                         struct Sage26FfbRowTrace *t);

/** The test seam: an optional deviate substitute, and who sees each classified row */
struct Sage26FfbSeam {
  Sage26FfbDeviateFn deviate; /**< Optional (NULL keeps SAGE26's draw) */
  Sage26FfbObserveFn observe; /**< Optional (NULL): told each classified row */
  void *user;                 /**< Passed to both */
};

/**
 * @brief Install a test seam (copied), or remove it with NULL
 *
 * A seam with neither deviate() nor observe() is treated as NULL.
 */
void sage26_determine_ffb_regime_set_test_seam(const struct Sage26FfbSeam *seam);

#endif /* SAGE26_DETERMINE_FFB_REGIME_H */
