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
 *
 * A matching module gives the haloes of a whole snapshot a mass from the histories the others
 * leave. A run that lists one also needs the modules above, and lists the matching module at most
 * once, in modules.post_snapshot and no other phase. Two matching modules run in the order of
 * sham_matching_modules.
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

/**
 * The package's matching modules in the order a run must list them, ended by NULL. A new matching
 * module is one new entry in sham_pipeline.c, and calls sham_check_matching_order() from its own
 * init().
 */
extern const char *const sham_matching_modules[];

/**
 * @brief   Refuse a run with a matching module whose phases break the rules above
 *
 * Called by the init() of every matching module. It includes sham_check_pipeline_order().
 *
 * @param   matching_modules  Matching modules in order, ended by NULL: sham_matching_modules, or a
 *                            test's
 * @return  As sham_check_pipeline_order()
 */
int sham_check_matching_order(const char *const *matching_modules);

#endif /* SHAM_PIPELINE_H */
