/**
 * @file    sham_pipeline.h
 * @brief   The order of the package's pipeline, checked at startup
 *
 * sham_halo_history finds each merger from the Type 2 row the core leaves when a branch is lost.
 * A survival module then decides which of those rows stay in the run. A run that lists either
 * therefore needs, in modules.pre_timestep:
 *
 *   - sham_halo_history exactly once: a second call in one step would count every merger twice;
 *   - after it, exactly one survival module exactly once: earlier it would hide the mergers.
 *
 * Neither may appear in any other phase, and sham_rank_match may not be listed at all, because it
 * retires Type 2 rows itself. Any other module may be listed or left out.
 */

#ifndef SHAM_PIPELINE_H
#define SHAM_PIPELINE_H

/** Configured name of the module that measures the halo history */
#define SHAM_HISTORY_MODULE_NAME "sham_halo_history"

/**
 * The package's survival modules, ended by NULL. A new survival module is one new entry in
 * sham_pipeline.c, and calls sham_check_pipeline_order() from its own init().
 */
extern const char *const sham_survival_modules[];

/**
 * @brief   Refuse a run whose phases break the rule above
 *
 * Called by the init() of sham_halo_history and of every survival module, so listing any one of
 * them is enough for the rule to be checked. Reads the configured phases alone.
 *
 * @param   survival_modules  Survival modules, ended by NULL: sham_survival_modules, or a test's
 * @return  0 if the rule holds; -1 after logging the first violation, which starts with
 *          "SHAM pipeline order:" and names the module
 */
int sham_check_pipeline_order(const char *const *survival_modules);

#endif /* SHAM_PIPELINE_H */
