/**
 * @file    sham_pipeline.c
 * @brief   The order of the package's pipeline, checked at startup
 *
 * sham_pipeline.h states the rule and why it holds.
 */

#include <stdbool.h>
#include <stddef.h>
#include <string.h>

#include "error.h"
#include "globals.h"
#include "module_registry.h"
#include "types.h"

#include "shared/sham_pipeline.h"

/** Prefix of every refusal; scripts/fuzz_pipeline.py recognises it as deliberate */
#define ORDER_RULE "SHAM pipeline order"

/** The matching module that retires Type 2 rows itself */
#define RANK_MATCH_MODULE_NAME "sham_rank_match"

const char *const sham_survival_modules[] = {
    "sham_retire_orphans",
    NULL,
};

const char *const sham_matching_modules[] = {
    "sham_match_stellar_mass",
    "sham_match_black_hole_mass",
    NULL,
};

/** Where one module is listed, gathered over every configured phase */
struct ModulePlaces {
  const char *module;      /**< Module searched for */
  const char *home;        /**< The one phase it may be in */
  int entries;             /**< Its entries there */
  const char *other_phase; /**< First other phase that lists it, or NULL */
};

/** @brief PhaseVisitor that adds one phase's entries to a struct ModulePlaces */
static void find_module_visitor(const char *phase_name, struct PhaseModuleConfig *modules,
                                int num_modules, void *userdata) {
  struct ModulePlaces *places = userdata;
  const int entries = module_count_phase_entries(places->module, modules, num_modules,
                                                 PROCESSING_MODE_FULL_HALO, NULL);
  if (strcmp(phase_name, places->home) == 0) {
    places->entries = entries;
  } else if (entries > 0 && places->other_phase == NULL) {
    places->other_phase = phase_name;
  }
}

/** @brief Count a module's entries in its one phase; -1 after logging if another phase lists it */
static int count_in_phase(const char *module, const char *home) {
  struct ModulePlaces places = {.module = module, .home = home, .entries = 0, .other_phase = NULL};
  for_each_phase(find_module_visitor, &places);
  if (places.other_phase != NULL) {
    ERROR_LOG("%s: %s is listed in phase '%s'; it runs only in modules.%s", ORDER_RULE, module,
              places.other_phase, home);
    return -1;
  }
  return places.entries;
}

int sham_check_pipeline_order(const char *const *survival_modules) {
  const char *const history = SHAM_HISTORY_MODULE_NAME;

  if (module_configured_anywhere(RANK_MATCH_MODULE_NAME)) {
    ERROR_LOG("%s: %s cannot be listed with %s or a survival module: it turns Type 2 rows to "
              "Type 3 itself, which would hide every merger",
              ORDER_RULE, RANK_MATCH_MODULE_NAME, history);
    return -1;
  }

  const int history_entries = count_in_phase(history, "pre_timestep");
  if (history_entries < 0) {
    return -1;
  }
  if (history_entries != 1) {
    ERROR_LOG("%s: %s must be listed exactly once in modules.pre_timestep (found %d entries)",
              ORDER_RULE, history, history_entries);
    return -1;
  }

  const char *survival = NULL;
  for (const char *const *name = survival_modules; *name != NULL; name++) {
    const int entries = count_in_phase(*name, "pre_timestep");
    if (entries < 0) {
      return -1;
    }
    if (entries == 0) {
      continue;
    }
    if (entries > 1) {
      ERROR_LOG("%s: survival module %s must be listed exactly once in modules.pre_timestep "
                "(found %d entries)",
                ORDER_RULE, *name, entries);
      return -1;
    }
    if (survival != NULL) {
      ERROR_LOG("%s: %s and %s are both survival modules; list exactly one in "
                "modules.pre_timestep",
                ORDER_RULE, survival, *name);
      return -1;
    }
    survival = *name;
  }
  if (survival == NULL) {
    ERROR_LOG("%s: %s needs exactly one survival module after it in modules.pre_timestep, such as "
              "%s (found none)",
              ORDER_RULE, history, survival_modules[0]);
    return -1;
  }
  if (!module_precedes_in_phase(history, survival, MimicConfig.pre_timestep,
                                MimicConfig.num_pre_timestep)) {
    ERROR_LOG("%s: survival module %s must come after %s in modules.pre_timestep; earlier it "
              "changes the rows that show each merger",
              ORDER_RULE, survival, history);
    return -1;
  }
  return 0;
}

int sham_check_matching_order(const char *const *matching_modules) {
  if (sham_check_pipeline_order(sham_survival_modules) != 0) {
    return -1;
  }
  const char *before = NULL;
  for (const char *const *name = matching_modules; *name != NULL; name++) {
    const int entries = count_in_phase(*name, "post_snapshot");
    if (entries < 0) {
      return -1;
    }
    if (entries == 0) {
      continue;
    }
    if (entries > 1) {
      ERROR_LOG(
          "%s: matching module %s must be listed at most once in modules.post_snapshot (found "
          "%d entries)",
          ORDER_RULE, *name, entries);
      return -1;
    }
    if (before != NULL && !module_precedes_in_phase(before, *name, MimicConfig.post_snapshot,
                                                    MimicConfig.num_post_snapshot)) {
      ERROR_LOG("%s: matching module %s must come after %s in modules.post_snapshot", ORDER_RULE,
                *name, before);
      return -1;
    }
    before = *name;
  }
  return 0;
}
