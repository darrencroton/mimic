/**
 * @file    sage26_regime_aware_cooling.h
 * @brief   SAGE26's regime-aware cooling transaction, exported for the module's tests
 *
 * sage26_regime_aware_cooling implements SAGE26's cooling_recipe_regime_aware whole, as one
 * by-galaxy transaction. This header declares what its tests need beyond the module's lifecycle
 * entries:
 *
 * - struct Sage26RegimeAwareCoolingConfig, the run quantities the transaction reads
 *   (CGMrecipeOn, MShockMsun and the hot recipe's AGN configuration);
 * - struct Sage26RegimeAwareCoolingTrace, SAGE26's wrapper locals and the locals of each nested
 *   call, for the behavioural tests;
 * - sage26_regime_aware_cooling_run(), the transaction on one galaxy with an explicit dt, which
 *   process() calls once per galaxy with CGMrecipeOn 1.
 *
 * Test-facing: the module's process() is the only production caller.
 */

#ifndef SAGE26_REGIME_AWARE_COOLING_H
#define SAGE26_REGIME_AWARE_COOLING_H

#include "shared/sage_cooling_physics.h"
#include "types.h"

/** @brief The run quantities the transaction reads */
struct Sage26RegimeAwareCoolingConfig {
  int cgm_recipe_on;             /**< CGMrecipeOn; the transaction runs only with 1 */
  double mshock_msun;            /**< MShockMsun, the streams' shock mass in physical Msun */
  struct MimicSageAgnConfig agn; /**< AGNrecipe, RadioModeEfficiency and PublishedRadioHeating */
};

/** @brief How the CGM or hot application cap ended */
#define SAGE26_RAC_APPLY_NOT_REACHED -1 /* the contribution was not positive: no apply */
#define SAGE26_RAC_APPLY_UNCAPPED 0
#define SAGE26_RAC_APPLY_CAPPED 1 /* capped to the reservoir (for hot, as the hot AGN left it) */

/** @brief SAGE26's wrapper locals of one call and the locals of its nested calls */
struct Sage26RegimeAwareCoolingTrace {
  int cgm_regime;            /**< 1 when Regime == 0 took the CGM branch */
  int hot_called;            /**< 1 when cooling_recipe_hot ran (HotGas > 0) */
  int hot_diagnostics_valid; /**< Vvir > 0 && tcool > 0 after the hot call */
  float hot_tcool;           /**< the saved float tcool; -1 when not saved */
  int cgm_called;            /**< 1 when cooling_recipe_cgm ran (CGMgas > 0) */
  int reset_called;          /**< 1 when reset_cgm_diagnostics ran */
  int restored;              /**< 1 when the saved tcool was restored with tff -1 */
  double hot_returned;       /**< cooling_recipe_hot's return; 0 when not called */
  double cgm_returned;       /**< cooling_recipe_cgm's return; 0 when not called */
  int cgm_apply;             /**< SAGE26_RAC_APPLY_* of the CGM application */
  int hot_apply;             /**< SAGE26_RAC_APPLY_* of the hot application */
  double cgm_metallicity;    /**< get_metallicity of the CGM pair; NaN if none */
  double hot_metallicity;    /**< get_metallicity of the post-AGN hot pair; NaN if none */
  double cgm_reservoir;      /**< the CGMgas the CGM cap compared; NaN if none */
  double hot_reservoir;      /**< the HotGas the hot cap compared; NaN if none */
  double cgm_applied;        /**< cgm_cooling after its cap */
  double hot_applied;        /**< hot_cooling after its cap */
  double total_cooling;      /**< cgm_cooling + hot_cooling */
  struct MimicSageHotCoolingLocals hot; /**< valid when hot_called */
  struct MimicSageAgnLocals hot_agn;    /**< valid when hot_called; suppressed -1 without AGN and
                                           with PublishedRadioHeating 1, which has no such locals */
  struct MimicSageCgmCoolingLocals cgm; /**< valid when cgm_called */
};

/**
 * @brief SAGE26's cooling_recipe_regime_aware on one galaxy
 *
 * The whole transaction with CGMrecipeOn 1, through the shared helpers
 * (shared/sage_cooling_physics.h): the mdot and RcoolToRvir reset, the regime branch with the hot
 * recipe and its AGN, the saved hot diagnostics, the CGM recipe (no AGN: it leaves the black hole,
 * Heating and Rheat), the diagnostic reset or restoration, the CGM application capped to CGMgas
 * then the hot application capped to the HotGas the hot AGN left, each with its own metallicity
 * (all of the reservoir's metals when the transfer empties it), and the final CoolingRate. The raw
 * float mdot rates, scaled to the applied rate, go to mdot_cool_raw and mdot_stream_raw. With
 * cfg->agn.published_heating 1 the hot recipe and its AGN are mimic_sage_published_hot_cooling. The
 * cooling tables must be loaded (sage26_calculate_cooling_budget_init).
 *
 * @param halo      Halo whose galaxy cools (galaxy not NULL)
 * @param params    Run configuration (units, Hubble_h, G, Omega, ZZ, Snaplistlen)
 * @param snapshot  The snapshot being evolved to (ctx->snapshot_number), whose redshift the cold
 *                  streams read
 * @param cfg       The transaction's run quantities
 * @param dt        Substep interval, SAGE26's deltaT / effective_steps (positive)
 * @param trace     Optional trace (may be NULL)
 * @return 0, or -1 when the hot regime's streams refuse the snapshot; the galaxy then
 *         holds the hot budget's partial diagnostic writes and the caller fails the run
 */
int sage26_regime_aware_cooling_run(struct Halo *halo, const struct MimicConfig *params,
                                    const int snapshot,
                                    const struct Sage26RegimeAwareCoolingConfig *cfg,
                                    const double dt, struct Sage26RegimeAwareCoolingTrace *trace);

#endif /* SAGE26_REGIME_AWARE_COOLING_H */
