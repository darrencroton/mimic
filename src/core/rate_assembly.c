/**
 * @file    rate_assembly.c
 * @brief   The rate phase: startup plan, component gather, law adapter and write-back
 *
 * rate_assembly.h states the contract. The plan holds the configured rate
 * modules by name, their transfers in global transfer order and their
 * observers, the row layout of a component's entries and the integration
 * settings. A segment's tables are rebuilt from the workspace at every
 * substep, so a discrete phase may add or retire rows between segments.
 *
 * Indexing. With P entries per row and T configured transfers, entry p of a
 * component's row r has index r * P + p, and transfer t of row r is flux
 * r * T + t, so failures map back to a row, a property and a transfer by
 * division alone.
 */

#include <errno.h>
#include <float.h>
#include <inttypes.h>
#include <limits.h>
#include <math.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "error.h"
#include "fof_workspace.h"
#include "git_version.h"
#include "globals.h"
#include "memory.h"
#include "rate_assembly.h"
#include "rate_integrator.h"
#include "types.h"
#include "generated/reservoir_table.h"

/** Alignment of every array carved from one allocation (struct Halo and double included). */
#define CARVE_ALIGN ((size_t)_Alignof(max_align_t))

/** One configured transfer, in global transfer order. */
struct PlanTransfer {
  const struct Module *module;
  int module_index; /* plan index of the module */
  const struct RateTransfer *transfer;
  int master; /* plan index of a slaved source's master, else -1 */
};

/** One configured observer, ordered by (property, observed transfer's global index). */
struct PlanObserver {
  int property; /* reservoir table index */
  int transfer; /* plan transfer index */
};

struct RateAssemblyPlan {
  const char *phase_name;

  int num_modules;
  const struct Module **modules; /* [num_modules], by name */
  int *slot_base;                /* [num_modules]: first slot_transfer index of a module */
  int *slot_transfer;            /* [num_transfers]: module slot -> plan transfer */

  int num_transfers;
  struct PlanTransfer *transfers; /* [num_transfers], by global index */

  int num_observers;
  struct PlanObserver *observers; /* [num_observers] */

  int entries_per_row;
  int *entry_slot;    /* [MIMIC_RESERVOIR_COUNT]: row slot of a reservoir or tracer, else -1 */
  int *slot_property; /* [entries_per_row]: reservoir table index of each row slot */

  /* A transfer goes to or takes from the central, or a module reads it: the FoF group is one
   * component and its central must be an active row */
  bool whole_group;
  bool check_purity; /* run the purity probe at the first evaluation of every segment */
  int max_coefficients;
  struct RateIntegratorSettings settings;
};

/* ---------------------------------------------------------------------------
 * Names for diagnostics
 * ------------------------------------------------------------------------- */

/** @brief A transfer end's record as module_info.yaml spells it, for the output */
static const char *transfer_record_name(enum RateTransferRecord record) {
  return record == RATE_RECORD_CENTRAL ? "central" : "self";
}

/** @brief A transfer kind as module_info.yaml spells it, for diagnostics and the output */
static const char *transfer_kind_name(enum RateTransferKind kind) {
  switch (kind) {
  case RATE_TRANSFER_INTERNAL:
    return "internal";
  case RATE_TRANSFER_SINK:
    return "sink";
  case RATE_TRANSFER_SOURCE:
    return "source";
  case RATE_TRANSFER_SLAVED_SOURCE:
    return "slaved_source";
  }
  return "unknown";
}

static const char *reservoir_kind_name(enum ReservoirKind kind) {
  switch (kind) {
  case RESERVOIR_KIND_RESERVOIR:
    return "reservoir";
  case RESERVOIR_KIND_TRACER:
    return "tracer";
  case RESERVOIR_KIND_OBSERVER:
    return "observer";
  }
  return "unknown kind";
}

/** @brief The reservoir table entry at @p index, or NULL when the index is outside the table */
static const struct ReservoirEntry *table_entry(int index) {
  const int count = MIMIC_RESERVOIR_COUNT;
  if (index < 0 || index >= count) {
    return NULL;
  }
  return &mimic_reservoir_table()[index];
}

/** @brief The name of total @p total (or "(none)") */
static const char *total_name(int total) {
  const int count = MIMIC_RESERVOIR_TOTAL_COUNT;
  if (total < 0 || total >= count) {
    return "(none)";
  }
  return mimic_reservoir_total_names()[total];
}

/** @brief "external", a property name with its kind, or an out-of-table index, for refusals */
static const char *describe_end(int index, char *buffer, size_t size) {
  if (index == RATE_TRANSFER_EXTERNAL) {
    snprintf(buffer, size, "external");
    return buffer;
  }
  const struct ReservoirEntry *entry = table_entry(index);
  if (entry == NULL) {
    snprintf(buffer, size, "reservoir table index %d (outside the table)", index);
  } else {
    snprintf(buffer, size, "'%s' (a %s)", entry->name, reservoir_kind_name(entry->kind));
  }
  return buffer;
}

/* ---------------------------------------------------------------------------
 * Startup checks
 * ------------------------------------------------------------------------- */

/** @brief Whether @p index names a table entry of kind @p kind */
static bool end_is(int index, enum ReservoirKind kind) {
  const struct ReservoirEntry *entry = table_entry(index);
  return entry != NULL && entry->kind == kind;
}

/** @brief Whether @p record is one of enum RateTransferRecord's values */
static bool record_is_known(enum RateTransferRecord record) {
  return record == RATE_RECORD_SELF || record == RATE_RECORD_CENTRAL;
}

/**
 * @brief   The refusal of a transfer's ends against the reservoir table, or NULL when they hold
 *
 * Writes the reason into @p buffer. An internal transfer runs between two
 * reservoirs of one total, never from the central to the evaluated row (beside a
 * satellite-to-central transfer that is a cycle among rows, which the implicit
 * scheme cannot solve) and never from a reservoir into itself on the same record,
 * which moves nothing; a sink leaves a reservoir for outside and has no
 * recipient record; a source or slaved source enters a reservoir or a tracer
 * from outside and has no donor record.
 */
static const char *transfer_end_refusal(const struct RateTransfer *t, char *buffer, size_t size) {
  char from[160];
  char to[160];
  describe_end(t->from, from, sizeof(from));
  describe_end(t->to, to, sizeof(to));

  if (!record_is_known(t->from_record)) {
    snprintf(buffer, size, "has an unknown donor record value %d", (int)t->from_record);
    return buffer;
  }
  if (!record_is_known(t->to_record)) {
    snprintf(buffer, size, "has an unknown recipient record value %d", (int)t->to_record);
    return buffer;
  }
  switch (t->kind) {
  case RATE_TRANSFER_INTERNAL:
    if (!end_is(t->from, RESERVOIR_KIND_RESERVOIR) || !end_is(t->to, RESERVOIR_KIND_RESERVOIR)) {
      snprintf(buffer, size,
               "runs from %s to %s; the reservoir table must hold both ends of an internal "
               "transfer as reservoirs",
               from, to);
      return buffer;
    }
    if (table_entry(t->from)->total != table_entry(t->to)->total) {
      snprintf(buffer, size,
               "runs from %s in total '%s' to %s in total '%s'; an internal transfer stays "
               "within one total",
               from, total_name(table_entry(t->from)->total), to,
               total_name(table_entry(t->to)->total));
      return buffer;
    }
    if (t->from_record == RATE_RECORD_CENTRAL && t->to_record == RATE_RECORD_SELF) {
      snprintf(buffer, size,
               "runs from the central's %s to the evaluated row's %s; an internal transfer out of "
               "the central stays on the central",
               from, to);
      return buffer;
    }
    if (t->from == t->to && t->from_record == t->to_record) {
      snprintf(buffer, size,
               "runs from %s into itself on the same record and moves nothing; from the row's own "
               "record to the central's it would be a real move",
               from);
      return buffer;
    }
    return NULL;
  case RATE_TRANSFER_SINK:
    if (!end_is(t->from, RESERVOIR_KIND_RESERVOIR) || t->to != RATE_TRANSFER_EXTERNAL ||
        t->to_record != RATE_RECORD_SELF) {
      snprintf(buffer, size,
               "runs from %s to %s; a sink must leave a reservoir for external, with no "
               "recipient record",
               from, to);
      return buffer;
    }
    return NULL;
  case RATE_TRANSFER_SOURCE:
  case RATE_TRANSFER_SLAVED_SOURCE:
    if (t->from != RATE_TRANSFER_EXTERNAL ||
        !(end_is(t->to, RESERVOIR_KIND_RESERVOIR) || end_is(t->to, RESERVOIR_KIND_TRACER))) {
      snprintf(buffer, size,
               "runs from %s to %s; a source must enter a reservoir or a tracer from external",
               from, to);
      return buffer;
    }
    if (t->from_record != RATE_RECORD_SELF) {
      snprintf(buffer, size,
               "takes from external on the central's record; a source has no donor record");
      return buffer;
    }
    if ((t->kind == RATE_TRANSFER_SLAVED_SOURCE) != (t->slaved_master >= 0)) {
      snprintf(buffer, size, "is a %s with master global index %d", transfer_kind_name(t->kind),
               t->slaved_master);
      return buffer;
    }
    return NULL;
  }
  snprintf(buffer, size, "has an unknown kind value %d", (int)t->kind);
  return buffer;
}

/** @brief Log the first line of every refusal and return -1 */
static int refuse_header(const char *phase_name) {
  ERROR_LOG("Configuration error in phase '%s':", phase_name);
  return -1;
}

/** @brief Check the settings' ranges (the run-file parser guarantees them for a run file) */
static int check_settings(const char *phase_name, const struct MimicRateIntegration *in,
                          struct RateIntegratorSettings *out) {
  rate_integrator_default_settings(out);
  if (in->scheme != RATE_SCHEME_EXPLICIT && in->scheme != RATE_SCHEME_IMPLICIT) {
    refuse_header(phase_name);
    ERROR_LOG("  modules.rate_integration.scheme has value %d; it must be explicit or implicit",
              in->scheme);
    return -1;
  }
  if (!(in->relative_tolerance > 0.0 && in->relative_tolerance < 1.0) ||
      !(in->absolute_tolerance > 0.0 && in->absolute_tolerance < 1.0)) {
    refuse_header(phase_name);
    ERROR_LOG("  modules.rate_integration tolerances (relative %g, absolute %g) must lie in (0, 1)",
              in->relative_tolerance, in->absolute_tolerance);
    return -1;
  }
  if (in->check_purity != 0 && in->check_purity != 1) {
    refuse_header(phase_name);
    ERROR_LOG("  modules.rate_integration.check_purity has value %d; it must be 0 (false) or 1 "
              "(true)",
              in->check_purity);
    return -1;
  }
  if (in->max_steps_per_segment < 1) {
    refuse_header(phase_name);
    ERROR_LOG("  modules.rate_integration.max_steps_per_segment has value %" PRId64
              "; it must be at least 1",
              in->max_steps_per_segment);
    return -1;
  }
  if (in->max_rejections_per_step < RATE_MIN_REJECTIONS_PER_STEP) {
    refuse_header(phase_name);
    ERROR_LOG("  modules.rate_integration.max_rejections_per_step has value %d; it must be at "
              "least %d. " RATE_MIN_REJECTIONS_PER_STEP_REASON,
              in->max_rejections_per_step, RATE_MIN_REJECTIONS_PER_STEP);
    return -1;
  }
  out->scheme = (enum RateScheme)in->scheme;
  out->relative_tolerance = in->relative_tolerance;
  out->absolute_tolerance = in->absolute_tolerance;
  out->max_steps_per_segment = in->max_steps_per_segment;
  out->max_rejections_per_step = in->max_rejections_per_step;
  return 0;
}

static int compare_plan_transfers(const void *a, const void *b) {
  const int ga = ((const struct PlanTransfer *)a)->transfer->global_index;
  const int gb = ((const struct PlanTransfer *)b)->transfer->global_index;
  return (ga > gb) - (ga < gb);
}

/** By property, then by plan transfer index, which is global transfer order */
static int compare_plan_observers(const void *a, const void *b) {
  const struct PlanObserver *oa = a;
  const struct PlanObserver *ob = b;
  if (oa->property != ob->property) {
    return (oa->property > ob->property) - (oa->property < ob->property);
  }
  return (oa->transfer > ob->transfer) - (oa->transfer < ob->transfer);
}

/** @brief Round @p bytes up to the carve alignment */
static size_t align_up(size_t bytes) {
  return (bytes + CARVE_ALIGN - 1) / CARVE_ALIGN * CARVE_ALIGN;
}

/**
 * @brief   Reserve @p count elements of @p size at the aligned @p *offset
 *
 * @return  Their address within @p base, or NULL when @p base is NULL (measuring only)
 */
static void *carve(char *base, size_t *offset, size_t count, size_t size) {
  const size_t at = align_up(*offset);
  *offset = at + count * size;
  return base != NULL ? base + at : NULL;
}

/** @brief Check each transfer's ends and coefficient slot; fills plan->transfers unsorted */
static int collect_transfers(struct RateAssemblyPlan *plan) {
  char reason[512];
  int t = 0;
  for (int m = 0; m < plan->num_modules; m++) {
    const struct Module *mod = plan->modules[m];
    plan->slot_base[m] = t;
    for (int k = 0; k < mod->num_rate_transfers; k++) {
      const struct RateTransfer *tr = &mod->rate_transfers[k];
      const char *refusal = transfer_end_refusal(tr, reason, sizeof(reason));
      if (refusal == NULL && tr->coefficient_index != k) {
        snprintf(reason, sizeof(reason), "has coefficient index %d at position %d of its table",
                 tr->coefficient_index, k);
        refusal = reason;
      }
      if (refusal == NULL && tr->global_index < 0) {
        snprintf(reason, sizeof(reason), "has the negative global index %d", tr->global_index);
        refusal = reason;
      }
      if (refusal != NULL) {
        refuse_header(plan->phase_name);
        ERROR_LOG("  Module '%s' transfer '%s' (%s) %s", mod->name, tr->name,
                  transfer_kind_name(tr->kind), refusal);
        ERROR_LOG("  The module's generated metadata does not match the reservoir table: "
                  "regenerate with 'make generate'");
        return -1;
      }
      plan->transfers[t++] =
          (struct PlanTransfer){.module = mod, .module_index = m, .transfer = tr, .master = -1};
    }
    if (mod->num_rate_transfers > plan->max_coefficients) {
      plan->max_coefficients = mod->num_rate_transfers;
    }
  }
  return 0;
}

/** @brief Sort the transfers, refuse a shared global index, and map module slots to them */
static int order_transfers(struct RateAssemblyPlan *plan) {
  if (plan->num_transfers > 1) {
    qsort(plan->transfers, (size_t)plan->num_transfers, sizeof(struct PlanTransfer),
          compare_plan_transfers);
  }
  for (int t = 0; t < plan->num_transfers; t++) {
    const struct PlanTransfer *pt = &plan->transfers[t];
    if (t > 0 && plan->transfers[t - 1].transfer->global_index == pt->transfer->global_index) {
      const struct PlanTransfer *prev = &plan->transfers[t - 1];
      refuse_header(plan->phase_name);
      ERROR_LOG("  Transfers '%s.%s' and '%s.%s' share global transfer index %d",
                prev->module->name, prev->transfer->name, pt->module->name, pt->transfer->name,
                pt->transfer->global_index);
      return -1;
    }
    plan->slot_transfer[plan->slot_base[pt->module_index] + pt->transfer->coefficient_index] = t;
  }
  return 0;
}

/** @brief Resolve every slaved source's master among the configured transfers */
static int resolve_masters(struct RateAssemblyPlan *plan) {
  for (int t = 0; t < plan->num_transfers; t++) {
    struct PlanTransfer *pt = &plan->transfers[t];
    if (pt->transfer->kind != RATE_TRANSFER_SLAVED_SOURCE) {
      continue;
    }
    const char *declared = pt->transfer->slaved_to != NULL ? pt->transfer->slaved_to : "(unnamed)";
    for (int u = 0; u < plan->num_transfers; u++) {
      if (plan->transfers[u].transfer->global_index == pt->transfer->slaved_master) {
        pt->master = u;
        break;
      }
    }
    if (pt->master < 0) {
      refuse_header(plan->phase_name);
      ERROR_LOG("  Module '%s' transfer '%s' is a slaved source of '%s' (global index %d), whose "
                "module is not configured in this rate phase",
                pt->module->name, pt->transfer->name, declared, pt->transfer->slaved_master);
      ERROR_LOG("  Fix: add the master's module to phase '%s' as process_rates", plan->phase_name);
      return -1;
    }
    const enum RateTransferKind master_kind = plan->transfers[pt->master].transfer->kind;
    if (master_kind != RATE_TRANSFER_INTERNAL && master_kind != RATE_TRANSFER_SINK) {
      refuse_header(plan->phase_name);
      ERROR_LOG("  Module '%s' transfer '%s' is a slaved source of '%s', a %s; a master must be "
                "an internal transfer or a sink",
                pt->module->name, pt->transfer->name, declared, transfer_kind_name(master_kind));
      return -1;
    }
  }
  return 0;
}

/** @brief Check and order the observers */
static int collect_observers(struct RateAssemblyPlan *plan) {
  int o = 0;
  for (int m = 0; m < plan->num_modules; m++) {
    const struct Module *mod = plan->modules[m];
    for (int k = 0; k < mod->num_rate_observers; k++) {
      const struct RateObserver *ob = &mod->rate_observers[k];
      if (!end_is(ob->property, RESERVOIR_KIND_OBSERVER) || ob->transfer < 0 ||
          ob->transfer >= mod->num_rate_transfers) {
        char property[160];
        refuse_header(plan->phase_name);
        ERROR_LOG("  Module '%s' declares an observer of %s on transfer slot %d; an observer "
                  "names a property the reservoir table holds as an observer and one of its "
                  "module's %d transfers",
                  mod->name, describe_end(ob->property, property, sizeof(property)), ob->transfer,
                  mod->num_rate_transfers);
        return -1;
      }
      plan->observers[o++] =
          (struct PlanObserver){.property = ob->property,
                                .transfer = plan->slot_transfer[plan->slot_base[m] + ob->transfer]};
    }
  }
  if (plan->num_observers > 1) {
    qsort(plan->observers, (size_t)plan->num_observers, sizeof(struct PlanObserver),
          compare_plan_observers);
  }
  /* A repeated (property, transfer) pair would add the moved amount twice; once sorted, the
   * repeats are adjacent. An observed transfer belongs to the observer's module. */
  for (int k = 1; k < plan->num_observers; k++) {
    const struct PlanObserver *prev = &plan->observers[k - 1];
    const struct PlanObserver *ob = &plan->observers[k];
    if (prev->property == ob->property && prev->transfer == ob->transfer) {
      const struct PlanTransfer *pt = &plan->transfers[ob->transfer];
      refuse_header(plan->phase_name);
      ERROR_LOG("  Module '%s' declares the observer '%s' of transfer '%s' more than once; the "
                "property would receive the transfer's amount once per declaration",
                pt->module->name, table_entry(ob->property)->name, pt->transfer->name);
      ERROR_LOG("  The module's generated metadata is stale: regenerate with 'make generate'");
      return -1;
    }
  }
  return 0;
}

/** @brief Refuse a dependency cycle among the totals, naming them */
static int check_total_cycle(const struct RateAssemblyPlan *plan) {
  const int n = MIMIC_RESERVOIR_TOTAL_COUNT;
  if (n == 0) {
    return 0;
  }
  int *depends = mymalloc_cat((size_t)n * (size_t)n * sizeof(int), MEM_UTILITY);
  int *cycle = mymalloc_cat((size_t)(n + 1) * sizeof(int), MEM_UTILITY);
  memset(depends, 0, (size_t)n * (size_t)n * sizeof(int));

  /* A tracer's total depends on its parent's total. */
  const int count = MIMIC_RESERVOIR_COUNT;
  for (int e = 0; e < count; e++) {
    const struct ReservoirEntry *entry = table_entry(e);
    const struct ReservoirEntry *parent = table_entry(entry->parent);
    if (entry->kind == RESERVOIR_KIND_TRACER && parent != NULL && entry->total >= 0 &&
        parent->total >= 0) {
      depends[entry->total * n + parent->total] = 1;
    }
  }
  /* A slaved source's recipient total depends on its master's donor total. */
  for (int t = 0; t < plan->num_transfers; t++) {
    const struct PlanTransfer *pt = &plan->transfers[t];
    if (pt->master < 0) {
      continue;
    }
    const int recipient = table_entry(pt->transfer->to)->total;
    const int donor = table_entry(plan->transfers[pt->master].transfer->from)->total;
    depends[recipient * n + donor] = 1;
  }

  const int length = rate_assembly_find_total_cycle(n, depends, cycle);
  int result = 0;
  if (length > 0) {
    char names[1024];
    size_t used = 0;
    names[0] = '\0';
    for (int k = 0; k < length && used < sizeof(names); k++) {
      const int written = snprintf(names + used, sizeof(names) - used, "%s'%s'",
                                   k == 0 ? "" : " -> ", total_name(cycle[k]));
      if (written < 0) {
        break;
      }
      used += (size_t)written;
    }
    refuse_header(plan->phase_name);
    ERROR_LOG("  The totals of the configured rate modules form a dependency cycle: %s (each "
              "total depends on the next: a slaved source's recipient total on its master's "
              "donor total, a tracer's total on its parent's)",
              names);
    result = -1;
  }
  myfree(cycle);
  myfree(depends);
  return result;
}

/**
 * @brief Lay out one row's entries: its reservoirs and tracers, in table order
 *
 * An observer is not integrator state: it takes no entry, and write-back adds
 * its transfer's amount to it (integrate_component()).
 */
static void lay_out_row(struct RateAssemblyPlan *plan) {
  const int count = MIMIC_RESERVOIR_COUNT;
  int p = 0;
  for (int e = 0; e < count; e++) {
    plan->entry_slot[e] = -1;
    if (table_entry(e)->kind != RESERVOIR_KIND_OBSERVER) {
      plan->entry_slot[e] = p;
      plan->slot_property[p] = e;
      p++;
    }
  }
  plan->entries_per_row = p;
}

/** @brief Carve the plan (first, so @p base is the plan) and its arrays; NULL base: measure */
static size_t carve_plan(char *base, int num_modules, int num_transfers, int num_observers) {
  const size_t num_reservoirs = (size_t)MIMIC_RESERVOIR_COUNT;
  struct RateAssemblyPlan measured;
  size_t offset = 0;
  struct RateAssemblyPlan *plan = carve(base, &offset, 1, sizeof(struct RateAssemblyPlan));
  plan = plan != NULL ? plan : &measured;
  plan->modules = carve(base, &offset, (size_t)num_modules, sizeof(const struct Module *));
  plan->slot_base = carve(base, &offset, (size_t)num_modules, sizeof(int));
  plan->slot_transfer = carve(base, &offset, (size_t)num_transfers, sizeof(int));
  plan->transfers = carve(base, &offset, (size_t)num_transfers, sizeof(struct PlanTransfer));
  plan->observers = carve(base, &offset, (size_t)num_observers, sizeof(struct PlanObserver));
  plan->entry_slot = carve(base, &offset, num_reservoirs, sizeof(int));
  plan->slot_property = carve(base, &offset, num_reservoirs, sizeof(int));
  return offset;
}

static void insert_module_by_name(const struct Module **modules, int count,
                                  const struct Module *mod) {
  int at = count;
  while (at > 0 && strcmp(modules[at - 1]->name, mod->name) > 0) {
    modules[at] = modules[at - 1];
    at--;
  }
  modules[at] = mod;
}

int rate_assembly_plan_build(const char *phase_name, const struct PhaseModuleConfig *entries,
                             int num_entries, const struct MimicRateIntegration *settings,
                             struct RateAssemblyPlan **plan_out) {
  *plan_out = NULL;
  struct RateIntegratorSettings checked;
  if (check_settings(phase_name, settings, &checked) != 0) {
    return -1;
  }

  int num_transfers = 0;
  int num_observers = 0;
  for (int i = 0; i < num_entries; i++) {
    if (entries[i].resolved == NULL) {
      FATAL_ERROR("Rate phase '%s': module '%s' was not resolved before its plan was built",
                  phase_name, entries[i].module_name);
    }
    num_transfers += entries[i].resolved->num_rate_transfers;
    num_observers += entries[i].resolved->num_rate_observers;
  }
  const size_t bytes = carve_plan(NULL, num_entries, num_transfers, num_observers);
  char *base = mymalloc_cat(bytes, MEM_UTILITY);
  memset(base, 0, bytes);
  carve_plan(base, num_entries, num_transfers, num_observers);
  struct RateAssemblyPlan *plan = (struct RateAssemblyPlan *)(void *)base;
  plan->phase_name = phase_name;
  plan->num_transfers = num_transfers;
  plan->num_observers = num_observers;
  plan->settings = checked;
  plan->check_purity = settings->check_purity == 1;

  for (int i = 0; i < num_entries; i++) {
    insert_module_by_name(plan->modules, plan->num_modules++, entries[i].resolved);
  }

  if (collect_transfers(plan) != 0 || order_transfers(plan) != 0 || resolve_masters(plan) != 0 ||
      collect_observers(plan) != 0 || check_total_cycle(plan) != 0) {
    rate_assembly_plan_free(plan);
    return -1;
  }
  lay_out_row(plan);

  bool ends_on_central = false;
  bool reads_central = false;
  for (int t = 0; t < plan->num_transfers; t++) {
    const struct RateTransfer *tr = plan->transfers[t].transfer;
    ends_on_central |=
        tr->from_record == RATE_RECORD_CENTRAL || tr->to_record == RATE_RECORD_CENTRAL;
  }
  for (int m = 0; m < plan->num_modules; m++) {
    reads_central |= plan->modules[m]->reads_central;
  }
  plan->whole_group = ends_on_central || reads_central;

  VERBOSE_LOG("Rate phase '%s': %d module(s), %d transfer(s), %d observer(s); %s; %s scheme",
              phase_name, plan->num_modules, plan->num_transfers, plan->num_observers,
              plan->whole_group ? "each FoF group is one component"
                                : "each galaxy is its own component",
              rate_assembly_scheme_name(plan->settings.scheme));
  *plan_out = plan;
  return 0;
}

void rate_assembly_plan_free(struct RateAssemblyPlan *plan) {
  if (plan != NULL) {
    myfree(plan); /* the plan struct is the first object of its one allocation */
  }
}

/* ---------------------------------------------------------------------------
 * Dependency cycles
 * ------------------------------------------------------------------------- */

/** @brief Depth-first search from @p node; returns the cycle length written, or 0 */
static int find_cycle_from(int node, int n, const int *depends, int *state, int *path, int depth,
                           int *cycle) {
  state[node] = 1;
  path[depth] = node;
  for (int next = 0; next < n; next++) {
    if (depends[node * n + next] == 0) {
      continue;
    }
    if (state[next] == 1) {
      int start = depth;
      while (path[start] != next) {
        start--;
      }
      int length = 0;
      for (int k = start; k <= depth; k++) {
        cycle[length++] = path[k];
      }
      cycle[length++] = next;
      return length;
    }
    if (state[next] == 0) {
      const int length = find_cycle_from(next, n, depends, state, path, depth + 1, cycle);
      if (length > 0) {
        return length;
      }
    }
  }
  state[node] = 2;
  return 0;
}

int rate_assembly_find_total_cycle(int num_totals, const int *depends, int *cycle) {
  if (num_totals <= 0) {
    return 0;
  }
  int *state = mymalloc_cat((size_t)num_totals * 2 * sizeof(int), MEM_UTILITY);
  int *path = state + num_totals;
  memset(state, 0, (size_t)num_totals * sizeof(int));
  int length = 0;
  for (int node = 0; node < num_totals && length == 0; node++) {
    if (state[node] == 0) {
      length = find_cycle_from(node, num_totals, depends, state, path, 0, cycle);
    }
  }
  myfree(state);
  return length;
}

/* ---------------------------------------------------------------------------
 * One segment
 * ------------------------------------------------------------------------- */

/** One component's tables, carved from the scratch allocation. */
struct Segment {
  int num_rows;
  int central; /* the central's component row, or -1 */
  int *rows;   /* [num_rows]: workspace row of each component row */
  double *dT;  /* [num_rows]: each row's dT, 0 for a sentinel row */
  double *delta;
  struct Halo *halos;                /* [num_rows] scratch rows */
  struct GalaxyData *galaxies;       /* [num_rows] scratch galaxies */
  struct RateEntry *entries;         /* [num_rows * P] */
  double *state;                     /* [num_rows * P] */
  struct RateFlux *fluxes;           /* [num_rows * T] */
  double *flux_amounts;              /* [num_rows * T] each flux's committed segment amount */
  double *coefficients;              /* [max_coefficients] one law's slots */
  struct Halo *probe_halos;          /* [num_rows] purity probe: the scratch rows before any law */
  struct GalaxyData *probe_galaxies; /* [num_rows] purity probe: the scratch galaxies likewise */
  void *integrator;                  /* the integrator's workspace */
  size_t integrator_bytes;
};

/**
 * @brief   Carve a segment's tables and the integrator's share from @p base, or only measure
 *          them when @p base is NULL
 *
 * The tables come first and their offsets do not depend on @p integrator_bytes,
 * so growing the integrator's share keeps them in place.
 *
 * @return  The bytes the segment needs
 */
static size_t carve_segment(const struct RateAssemblyPlan *plan, int num_rows,
                            size_t integrator_bytes, char *base, struct Segment *seg) {
  const size_t r = (size_t)num_rows;
  const size_t entries = r * (size_t)plan->entries_per_row;
  const size_t fluxes = r * (size_t)plan->num_transfers;
  const size_t probed = plan->check_purity ? r : 0; /* the probe's snapshots exist only when on */
  size_t offset = 0;
  seg->rows = carve(base, &offset, r, sizeof(int));
  seg->dT = carve(base, &offset, r, sizeof(double));
  seg->delta = carve(base, &offset, r, sizeof(double));
  seg->halos = carve(base, &offset, r, sizeof(struct Halo));
  seg->galaxies = carve(base, &offset, r, sizeof(struct GalaxyData));
  seg->entries = carve(base, &offset, entries, sizeof(struct RateEntry));
  seg->state = carve(base, &offset, entries, sizeof(double));
  seg->fluxes = carve(base, &offset, fluxes, sizeof(struct RateFlux));
  seg->flux_amounts = carve(base, &offset, fluxes, sizeof(double));
  seg->coefficients = carve(base, &offset, (size_t)plan->max_coefficients, sizeof(double));
  seg->probe_halos = carve(base, &offset, probed, sizeof(struct Halo));
  seg->probe_galaxies = carve(base, &offset, probed, sizeof(struct GalaxyData));
  seg->integrator = carve(base, &offset, integrator_bytes, 1);
  seg->integrator_bytes = integrator_bytes;
  return align_up(offset);
}

size_t rate_assembly_scratch_capacity(size_t capacity, size_t bytes, size_t limit) {
  if (bytes > limit) {
    return 0;
  }
  if (bytes <= capacity) {
    return capacity;
  }
  size_t grown = capacity + capacity / 2;
  if (grown < bytes) {
    grown = bytes;
  }
  grown = align_up(grown); /* the allocator rounds sizes up; keep its count exact */
  return grown < limit ? grown : limit;
}

/**
 * @brief   Grow the scratch to at least @p bytes (contents kept, so the caller carves again)
 *
 * Fatal, before any memory is requested, when @p bytes exceeds the scratch's
 * limit. The message gives the scheme and check_purity in force and offers only
 * the settings that would lower @p bytes: check_purity off when it is on, and
 * the explicit scheme when it is implicit and @p bytes includes the
 * integrator's workspace (the tables do not depend on the scheme).
 *
 * @param   with_integrator  Whether @p bytes is the tables and the integrator's workspace,
 *                           rather than the tables alone
 */
static void reserve_scratch(const struct RateAssemblyPlan *plan, const struct ModuleContext *ctx,
                            const struct FoFWorkspace *ws, int num_rows,
                            struct RateAssemblyScratch *scratch, size_t bytes,
                            bool with_integrator) {
  const size_t capacity = rate_assembly_scratch_capacity(scratch->capacity, bytes, scratch->limit);
  if (capacity == 0) {
    const int c = ctx->central_index;
    const long long central_id = (c >= 0 && c < ws->count) ? ws->halos[c].UniqueGalaxyID : -1;
    const bool offer_no_probe = plan->check_purity;
    const bool offer_explicit = with_integrator && plan->settings.scheme == RATE_SCHEME_IMPLICIT;
    FATAL_ERROR("Rate phase '%s' at snapshot %d: a component of %d row(s) of the FoF group whose "
                "central has UniqueGalaxyID %lld needs %zu bytes of rate scratch for %s, more "
                "than the limit of %zu bytes per task, with scheme %s and check_purity %s. A "
                "component is never split: %s%sraise RATE_SCRATCH_LIMIT_BYTES "
                "(src/include/constants.h) and rebuild",
                plan->phase_name, ctx->snapshot_number, num_rows, central_id, bytes,
                with_integrator ? "its tables and the integrator's workspace" : "its tables",
                scratch->limit, rate_assembly_scheme_name(plan->settings.scheme),
                plan->check_purity ? "true" : "false",
                offer_no_probe ? "turn modules.rate_integration.check_purity off, or " : "",
                offer_explicit ? "use the explicit scheme (modules.rate_integration.scheme), or "
                               : "");
  }
  if (capacity > scratch->capacity) {
    scratch->bytes = myrealloc_cat(scratch->bytes, capacity, MEM_UTILITY);
    scratch->capacity = capacity;
  }
}

void rate_assembly_scratch_release(struct RateAssemblyScratch *scratch) {
  if (scratch->bytes != NULL) {
    /* A test-tier memory reset between init and cleanup must not abort the
     * process on a stale pointer; ./mimic never resets the memory system. */
    if (is_tracked_memory_block(scratch->bytes)) {
      myfree(scratch->bytes);
    } else {
      WARNING_LOG("Rate scratch held a pointer the memory system no longer tracks (memory "
                  "system reset without module_system_cleanup()); dropping it");
    }
  }
  scratch->bytes = NULL;
  scratch->capacity = 0;
}

static bool row_is_active(const struct Halo *halo) {
  return halo->galaxy != NULL && halo->Type != 3;
}

/** @brief A row's dT for the law's clock and its segment length; fatal on an invalid dT */
static void row_clock(const struct RateAssemblyPlan *plan, const struct ModuleContext *ctx,
                      const struct FoFWorkspace *ws, int w, double *dT, double *delta) {
  const struct Halo *h = &ws->halos[w];
  const double dt = (double)h->dT;
  if (h->SnapNum < 0 && dt <= 0.0) {
    *dT = 0.0; /* the first-snapshot sentinel: no elapsed time */
    *delta = 0.0;
    return;
  }
  if (!(dt > 0.0) || !isfinite(dt)) {
    FATAL_ERROR("Rate phase '%s': workspace row %d (UniqueGalaxyID %lld, Type %d, SnapNum %d) "
                "has dT = %.17g at snapshot %d; a row's dT must be positive and finite, or carry "
                "the first-snapshot sentinel (SnapNum < 0 and dT <= 0)",
                plan->phase_name, w, h->UniqueGalaxyID, h->Type, h->SnapNum, dt,
                ctx->snapshot_number);
  }
  *dT = dt;
  *delta = dt / (double)ctx->num_substeps;
}

/** @brief Fill the component's entries: each row's reservoirs and tracers */
static void build_entries(const struct RateAssemblyPlan *plan, struct Segment *seg) {
  const int P = plan->entries_per_row;
  for (int r = 0; r < seg->num_rows; r++) {
    for (int p = 0; p < P; p++) {
      const struct ReservoirEntry *entry = table_entry(plan->slot_property[p]);
      struct RateEntry *out = &seg->entries[r * P + p];
      out->row = r;
      out->total = entry->total;
      out->kind = entry->kind == RESERVOIR_KIND_TRACER ? RATE_ENTRY_TRACER : RATE_ENTRY_RESERVOIR;
      out->parent =
          (entry->kind == RESERVOIR_KIND_TRACER) ? r * P + plan->entry_slot[entry->parent] : -1;
    }
  }
}

/**
 * @brief   Fill the component's fluxes, row by row in global transfer order
 *
 * Row r's fluxes are those whose coefficients row r's laws give; a donor or
 * recipient declared on the central is the central's entry whatever r is.
 */
static void build_fluxes(const struct RateAssemblyPlan *plan, struct Segment *seg) {
  const int P = plan->entries_per_row;
  const int T = plan->num_transfers;
  for (int r = 0; r < seg->num_rows; r++) {
    for (int t = 0; t < T; t++) {
      const struct PlanTransfer *pt = &plan->transfers[t];
      const struct RateTransfer *tr = pt->transfer;
      const int donor = (tr->from_record == RATE_RECORD_CENTRAL) ? seg->central : r;
      const int recipient = (tr->to_record == RATE_RECORD_CENTRAL) ? seg->central : r;
      struct RateFlux *f = &seg->fluxes[r * T + t];
      f->global_index = tr->global_index;
      f->master = -1;
      f->from = RATE_END_EXTERNAL;
      f->to = RATE_END_EXTERNAL;
      switch (tr->kind) {
      case RATE_TRANSFER_INTERNAL:
        f->kind = RATE_FLUX_INTERNAL;
        f->from = donor * P + plan->entry_slot[tr->from];
        f->to = recipient * P + plan->entry_slot[tr->to];
        break;
      case RATE_TRANSFER_SINK:
        f->kind = RATE_FLUX_SINK;
        f->from = donor * P + plan->entry_slot[tr->from];
        break;
      case RATE_TRANSFER_SOURCE:
        f->kind = RATE_FLUX_SOURCE;
        f->to = recipient * P + plan->entry_slot[tr->to];
        break;
      case RATE_TRANSFER_SLAVED_SOURCE:
        f->kind = RATE_FLUX_SLAVED;
        f->to = recipient * P + plan->entry_slot[tr->to];
        f->master = r * T + pt->master;
        break;
      }
    }
  }
}

/** @brief Address of the double member at reservoir table index @p e of @p galaxy */
static double *galaxy_field(struct GalaxyData *galaxy, int e) {
  return (double *)(void *)((char *)galaxy + table_entry(e)->offset);
}

/**
 * @brief   Write a state's reservoir and tracer values into one row's galaxy
 *
 * Used for a trial state in a scratch galaxy and for the end state at
 * write-back. Observer fields are not entries, so a law sees them at their
 * segment-start values.
 */
static void store_row(const struct RateAssemblyPlan *plan, const double *row_state,
                      struct GalaxyData *galaxy) {
  const int P = plan->entries_per_row;
  for (int p = 0; p < P; p++) {
    *galaxy_field(galaxy, plan->slot_property[p]) = row_state[p];
  }
}

/**
 * @brief   Read workspace row @p w's start state, its reservoirs and tracers, from its galaxy
 *
 * Fatal on an entry that is not finite or is negative: no law and no step may
 * see one, and only what ran before the segment (a discrete phase, or
 * initialisation) can have left it, so the message points there.
 */
static void load_row(const struct RateAssemblyPlan *plan, const struct ModuleContext *ctx,
                     const struct FoFWorkspace *ws, int w, double *row_state) {
  const struct Halo *h = &ws->halos[w];
  const int P = plan->entries_per_row;
  for (int p = 0; p < P; p++) {
    const double value = *galaxy_field(h->galaxy, plan->slot_property[p]);
    if (!(value >= 0.0 && value <= DBL_MAX)) { /* fails for a negative, infinite or NaN value */
      const char *property = table_entry(plan->slot_property[p])->name;
      FATAL_ERROR("Rate phase '%s' at snapshot %d, substep %d of %d: workspace row %d "
                  "(UniqueGalaxyID %lld, Type %d) enters the rate segment with %s = %.17g; a "
                  "reservoir or tracer must be finite and not negative when a segment starts. "
                  "The value was left before the segment, by a discrete phase or by "
                  "initialisation: check the module that last wrote '%s'",
                  plan->phase_name, ctx->snapshot_number, ctx->substep_number + 1,
                  ctx->num_substeps, w, h->UniqueGalaxyID, h->Type, property, value, property);
    }
    row_state[p] = value;
  }
}

/**
 * @brief   Add each configured observer's transfer amount on row @p r to its property
 *
 * Row r is the evaluated row: what its law moved, out of the central included,
 * is recorded on row r.
 *
 * Observers are taken in plan order, by property and then by the observed
 * transfer's global index, so several observers of one property add in global
 * transfer order.
 */
static void add_observed_amounts(const struct RateAssemblyPlan *plan, const double *flux_amounts,
                                 int r, struct GalaxyData *galaxy) {
  const int T = plan->num_transfers;
  for (int o = 0; o < plan->num_observers; o++) {
    const struct PlanObserver *ob = &plan->observers[o];
    *galaxy_field(galaxy, ob->property) += flux_amounts[r * T + ob->transfer];
  }
}

/** What the law adapter needs, and what it records about a law that failed. */
struct LawAdapter {
  const struct RateAssemblyPlan *plan;
  const struct ModuleContext *ctx;
  const struct FoFWorkspace *ws;
  struct Segment *seg;
  RateLawInvoker invoke;
  int64_t evaluations; /* law evaluations begun in this segment */
  double last_tau;     /* tau of the latest evaluation */
  /* The latest evaluation's coefficients as the integrator handed them, valid and unchanged
   * until its next evaluation begins (struct RateLaw): the failure file reads them here. */
  const double *coefficients;
  /* Laws of the latest evaluation that returned, counted in canonical call order (row by row,
   * modules by name within a row): the coefficients of transfer slots of later calls were
   * never evaluated, whatever the buffer holds. */
  int64_t reached_calls;
  int failed_module; /* plan module index of a law that returned non-zero, else -1 */
  int failed_row;
  int failed_code;
};

/** @brief Whether two coefficients have the same 64-bit pattern (a NaN equals its own bits) */
static bool same_bits(double a, double b) { return memcmp(&a, &b, sizeof(double)) == 0; }

/** @brief Row @p r's own lookback time at segment time @p tau, as the law sees it */
static double law_time(const struct LawAdapter *a, int r, double tau) {
  const struct Segment *seg = a->seg;
  return a->ctx->time + seg->dT[r] - ((double)a->ctx->substep_number + tau) * seg->delta[r];
}

/** @brief Call module @p m's law on row @p r, leaving its coefficients in seg->coefficients */
static int call_law(struct LawAdapter *a, struct RateContext *rctx, int r, int m) {
  const struct Module *mod = a->plan->modules[m];
  const int n = mod->num_rate_transfers;
  if (n > 0) {
    memset(a->seg->coefficients, 0, (size_t)n * sizeof(double));
  }
  rctx->central = mod->reads_central ? &a->seg->halos[a->seg->central] : NULL;
  return a->invoke(mod, rctx, &a->seg->halos[r], a->seg->coefficients);
}

/* ---------------------------------------------------------------------------
 * The failure file
 * ------------------------------------------------------------------------- */

/** What the failure file and the purity message say about one failure */
struct FailureSummary {
  const char *cause; /* rate_cause_name(), or "impure_law" */
  const char *detail;
  const char *module;
  const char *transfer;
  double tau;  /* segment time of the failure */
  double step; /* the step being attempted, or 0 */
};

/** @brief Print @p value as a hexadecimal float, with its bit pattern when it is not finite */
static void print_hex(FILE *file, double value) {
  fprintf(file, "%a", value);
  if (!isfinite(value)) {
    uint64_t bits;
    memcpy(&bits, &value, sizeof(bits));
    fprintf(file, " bits=0x%016" PRIx64, bits);
  }
}

/**
 * @brief   Write the component's failure file, <output_directory>/rate_failure_task<N>.txt
 *
 * N is the MPI task number (0 in a serial run). The file holds the build's
 * version and commit, the law's base time and redshift, the run's rate
 * settings, the failure's cause, module, transfer and time, each row's segment
 * length, the component's segment-start state (the integrator leaves it
 * untouched on a failure) and the coefficients of the latest law evaluation, all
 * as hexadecimal floats. A coefficient whose law had not run when the evaluation
 * ended (a law returned non-zero, or the probe stopped it) is marked
 * not_evaluated. Failing to write it logs a warning and never hides the failure
 * itself.
 *
 * @param   path  Receives the file's path when it was written, else an empty string
 * @return  true when the file was written
 */
static bool write_failure_file(const struct LawAdapter *a, const struct FailureSummary *f,
                               char *path, size_t path_size) {
  const struct RateAssemblyPlan *plan = a->plan;
  const struct Segment *seg = a->seg;
  const int P = plan->entries_per_row;
  const int T = plan->num_transfers;
  const struct RateIntegratorSettings *set = &plan->settings;

  path[0] = '\0';
  if (MimicConfig.OutputDir[0] == '\0') {
    WARNING_LOG("No output directory is configured; no rate failure file written");
    return false;
  }
  const int length =
      snprintf(path, path_size, "%s/rate_failure_task%d.txt", MimicConfig.OutputDir, ThisTask);
  if (length < 0 || (size_t)length >= path_size) {
    WARNING_LOG("The rate failure file path under '%s' is too long; no file written",
                MimicConfig.OutputDir);
    path[0] = '\0';
    return false;
  }
  FILE *file = fopen(path, "w");
  if (file == NULL) {
    WARNING_LOG("Cannot write the rate failure file '%s': %s", path, strerror(errno));
    path[0] = '\0';
    return false;
  }

  fprintf(file, "# Mimic rate segment failure file\n");
  fprintf(file,
          "# Floating-point values are hexadecimal floats (C99 %%a), exact; a value that is\n");
  fprintf(file, "# not finite also carries its bit pattern.\n");
  fprintf(file, "mimic_version: %s\ngit_commit: %s\n", GIT_VERSION, GIT_COMMIT);
  fprintf(file, "task: %d\n", ThisTask);
  fprintf(file, "phase: %s\n", plan->phase_name);
  fprintf(file, "snapshot: %d\n", a->ctx->snapshot_number);
  fprintf(file, "substep: %d of %d\n", a->ctx->substep_number + 1, a->ctx->num_substeps);
  fprintf(file, "base_time: %a\nredshift: %a\n", a->ctx->time, a->ctx->redshift);
  fprintf(file, "scheme: %s\n", rate_assembly_scheme_name(set->scheme));
  fprintf(file, "relative_tolerance: %a\n", set->relative_tolerance);
  fprintf(file, "absolute_tolerance: %a\n", set->absolute_tolerance);
  fprintf(file, "max_steps_per_segment: %" PRId64 "\n", set->max_steps_per_segment);
  fprintf(file, "max_rejections_per_step: %d\n", set->max_rejections_per_step);
  fprintf(file, "check_purity: %s\n", plan->check_purity ? "true" : "false");
  fprintf(file, "cause: %s\n", f->cause);
  fprintf(file, "detail: %s\n", (f->detail != NULL && f->detail[0] != '\0') ? f->detail : "(none)");
  fprintf(file, "module: %s\n", f->module);
  fprintf(file, "transfer: %s\n", f->transfer);
  fprintf(file, "tau: %a\n", f->tau);
  fprintf(file, "step: %a\n", f->step);
  fprintf(file, "law_evaluations_begun: %" PRId64 "\n", a->evaluations);
  fprintf(file, "failing_evaluation_tau: %a\n", a->last_tau);
  fprintf(file, "rows: %d\n", seg->num_rows);
  fprintf(file, "entries_per_row: %d\n", P);
  fprintf(file, "transfers_per_row: %d\n", T);

  fprintf(file,
          "# row <row> workspace_row <w> unique_galaxy_id <id> type <t> dT <dT> delta <Delta>\n");
  for (int r = 0; r < seg->num_rows; r++) {
    const struct Halo *h = &a->ws->halos[seg->rows[r]];
    fprintf(file, "row %d workspace_row %d unique_galaxy_id %lld type %d dT ", r, seg->rows[r],
            h->UniqueGalaxyID, h->Type);
    print_hex(file, seg->dT[r]);
    fprintf(file, " delta ");
    print_hex(file, seg->delta[r]);
    fprintf(file, "\n");
  }
  fprintf(file, "# state <row> <entry slot> <property> <segment-start value>\n");
  for (int r = 0; r < seg->num_rows; r++) {
    for (int p = 0; p < P; p++) {
      fprintf(file, "state %d %d %s ", r, p, table_entry(plan->slot_property[p])->name);
      print_hex(file, seg->state[r * P + p]);
      fprintf(file, "\n");
    }
  }
  /* Only calls the latest evaluation reached are read, so with no evaluation (none reaches
   * the integrator's failure paths in the domain) nothing is read through the pointer. */
  fprintf(file, "# coefficient <row> <module>.<transfer> <value at the failing evaluation, or "
                "not_evaluated>\n");
  const int64_t num_modules = plan->num_modules;
  for (int r = 0; r < seg->num_rows; r++) {
    for (int t = 0; t < T; t++) {
      const int m = plan->transfers[t].module_index;
      fprintf(file, "coefficient %d %s.%s ", r, plan->transfers[t].module->name,
              plan->transfers[t].transfer->name);
      if ((int64_t)r * num_modules + m < a->reached_calls) {
        print_hex(file, a->coefficients[r * T + t]);
      } else {
        fprintf(file, "not_evaluated");
      }
      fprintf(file, "\n");
    }
  }

  const bool failed = ferror(file) != 0;
  if (fclose(file) != 0 || failed) {
    WARNING_LOG("Writing the rate failure file '%s' failed: %s", path, strerror(errno));
    path[0] = '\0';
    return false;
  }
  return true;
}

/* ---------------------------------------------------------------------------
 * The purity probe
 * ------------------------------------------------------------------------- */

/** @brief Comma-separated names of module @p mod's transfers */
static const char *module_transfer_names(const struct Module *mod, char *buffer, size_t size) {
  size_t used = 0;
  buffer[0] = '\0';
  for (int k = 0; k < mod->num_rate_transfers; k++) {
    if (!rate_append_list_item(buffer, size, &used, mod->rate_transfers[k].name)) {
      break;
    }
  }
  return buffer;
}

/**
 * @brief   End the run: a law is not pure; name its module and transfer and write the failure file
 *
 * @param   transfer  The transfer's name, or the module's transfers when the whole law is at fault
 * @param   reason    What differed between the two evaluations
 */
static void fail_impure(struct LawAdapter *a, double tau, int m, int r, const char *transfer,
                        const char *reason) {
  const struct RateAssemblyPlan *plan = a->plan;
  const struct Segment *seg = a->seg;
  const char *module = plan->modules[m]->name;
  const int w = seg->rows[r];
  const struct Halo *h = &a->ws->halos[w];

  /* The failure file's coefficients are the first pass's, as far as it got (a->reached_calls:
   * all of it when the repeat failed); the repeat writes only the module's own slots. */
  ERROR_LOG("Rate law is not pure in phase '%s' at snapshot %d, substep %d of %d (a component of "
            "%d row(s), %s scheme):",
            plan->phase_name, a->ctx->snapshot_number, a->ctx->substep_number + 1,
            a->ctx->num_substeps, seg->num_rows, rate_assembly_scheme_name(plan->settings.scheme));
  ERROR_LOG("  module '%s', transfer '%s': %s", module, transfer, reason);
  ERROR_LOG("  row %d of the component (workspace row %d, UniqueGalaxyID %lld, Type %d), tau "
            "%.17g",
            r, w, h->UniqueGalaxyID, h->Type, tau);
  ERROR_LOG("  A law must return the same coefficients for the same row, state and time, in any "
            "order, and leave its scratch row untouched; check_purity evaluates every law a "
            "second time, in reversed order, at the first evaluation of each segment");

  const struct FailureSummary summary = {.cause = "impure_law",
                                         .detail = reason,
                                         .module = module,
                                         .transfer = transfer,
                                         .tau = tau,
                                         .step = 0.0};
  char path[MAX_STRING_LEN + 64];
  if (write_failure_file(a, &summary, path, sizeof(path))) {
    ERROR_LOG("  failure file: %s", path);
  }
  FATAL_ERROR("Rate law is impure: module '%s', transfer '%s', workspace row %d (UniqueGalaxyID "
              "%lld), tau %.17g: %s",
              module, transfer, w, h->UniqueGalaxyID, tau, reason);
}

/** @brief Whether row @p r's scratch halo and galaxy (and the central's, if read) are untouched */
static bool scratch_unchanged(const struct LawAdapter *a, int r, bool reads_central) {
  const struct Segment *seg = a->seg;
  if (memcmp(&seg->halos[r], &seg->probe_halos[r], sizeof(struct Halo)) != 0 ||
      memcmp(&seg->galaxies[r], &seg->probe_galaxies[r], sizeof(struct GalaxyData)) != 0) {
    return false;
  }
  const int c = seg->central;
  if (reads_central && c >= 0 && c != r) {
    return memcmp(&seg->halos[c], &seg->probe_halos[c], sizeof(struct Halo)) == 0 &&
           memcmp(&seg->galaxies[c], &seg->probe_galaxies[c], sizeof(struct GalaxyData)) == 0;
  }
  return true;
}

/** @brief After a probed law call: end the run if it changed the scratch state it was given */
static void check_scratch(struct LawAdapter *a, double tau, int r, int m, const char *pass) {
  const struct Module *mod = a->plan->modules[m];
  if (scratch_unchanged(a, r, mod->reads_central)) {
    return;
  }
  char names[256];
  char reason[160];
  snprintf(reason, sizeof(reason), "the law changed the scratch row it was given (%s evaluation)",
           pass);
  fail_impure(a, tau, m, r, module_transfer_names(mod, names, sizeof(names)), reason);
}

/**
 * @brief   The purity probe's repeat: every law again, in reversed canonical order
 *
 * Runs right after the first evaluation's own pass, with the same trial state.
 * Every coefficient must equal the first pass's bit for bit; a law that returns
 * non-zero now, or that changes its scratch row, fails too. The scratch rows
 * are compared with the snapshot taken before any law ran.
 */
static void repeat_laws_reversed(struct LawAdapter *a, struct RateContext *rctx, double tau) {
  const struct RateAssemblyPlan *plan = a->plan;
  const struct Segment *seg = a->seg;
  const int T = plan->num_transfers;
  char names[256];
  char reason[256];

  for (int r = seg->num_rows - 1; r >= 0; r--) {
    rctx->time = law_time(a, r, tau);
    for (int m = plan->num_modules - 1; m >= 0; m--) {
      const struct Module *mod = plan->modules[m];
      const int rc = call_law(a, rctx, r, m);
      if (rc != 0) {
        snprintf(reason, sizeof(reason),
                 "the law returned %d on its repeat evaluation after returning 0", rc);
        fail_impure(a, tau, m, r, module_transfer_names(mod, names, sizeof(names)), reason);
      }
      check_scratch(a, tau, r, m, "repeat");
      for (int k = 0; k < mod->num_rate_transfers; k++) {
        const double first = a->coefficients[r * T + plan->slot_transfer[plan->slot_base[m] + k]];
        if (!same_bits(first, seg->coefficients[k])) {
          snprintf(reason, sizeof(reason),
                   "the coefficient was %a (%.17g) on the first evaluation and %a (%.17g) on the "
                   "repeat in reversed order",
                   first, first, seg->coefficients[k], seg->coefficients[k]);
          fail_impure(a, tau, m, r, mod->rate_transfers[k].name, reason);
        }
      }
    }
  }
}

/* ---------------------------------------------------------------------------
 * Law evaluation
 * ------------------------------------------------------------------------- */

/**
 * @brief   struct RateLaw.evaluate: load the trial state, then call every law of every row
 *
 * Every row's trial state is loaded before any law runs, so a central view
 * holds the central's trial state whichever row evaluates it. At a segment's
 * first evaluation with check_purity on, the scratch rows are snapshotted
 * first, each law call is checked against the snapshot, and the laws are
 * repeated in reversed order afterwards. The coefficients are kept for a
 * failure file.
 */
static int evaluate_laws(void *data, double tau, const double *state, double *coefficients) {
  struct LawAdapter *a = data;
  const bool probe = a->plan->check_purity && a->evaluations == 0;
  a->evaluations++;
  a->last_tau = tau;
  a->coefficients = coefficients;
  const struct RateAssemblyPlan *plan = a->plan;
  const struct ModuleContext *ctx = a->ctx;
  struct Segment *seg = a->seg;
  const int P = plan->entries_per_row;
  const int T = plan->num_transfers;

  a->reached_calls = 0;
  for (int r = 0; r < seg->num_rows; r++) {
    store_row(plan, &state[r * P], &seg->galaxies[r]);
  }
  if (probe) {
    memcpy(seg->probe_halos, seg->halos, (size_t)seg->num_rows * sizeof(struct Halo));
    memcpy(seg->probe_galaxies, seg->galaxies, (size_t)seg->num_rows * sizeof(struct GalaxyData));
  }

  struct RateContext rctx = {.snapshot_number = ctx->snapshot_number,
                             .redshift = ctx->redshift,
                             .time = 0.0,
                             .central = NULL,
                             .params = ctx->params};
  for (int r = 0; r < seg->num_rows; r++) {
    rctx.time = law_time(a, r, tau);
    for (int m = 0; m < plan->num_modules; m++) {
      const struct Module *mod = plan->modules[m];
      const int n = mod->num_rate_transfers;
      const int rc = call_law(a, &rctx, r, m);
      if (rc != 0) {
        a->failed_module = m;
        a->failed_row = r;
        a->failed_code = rc;
        return rc;
      }
      for (int k = 0; k < n; k++) {
        coefficients[r * T + plan->slot_transfer[plan->slot_base[m] + k]] = seg->coefficients[k];
      }
      a->reached_calls = (int64_t)r * plan->num_modules + m + 1;
      if (probe) {
        check_scratch(a, tau, r, m, "first");
      }
    }
  }
  if (probe) {
    repeat_laws_reversed(a, &rctx, tau);
  }
  return 0;
}

/**
 * @brief   End the run with a one-screen account of a failed segment, and write its failure file
 *
 * Each field is written only when the failure names it (rate_assembly.h,
 * Write-back). A failure that names no row (a ledger failure) names the
 * component instead, by its row count and its first row.
 */
static void report_failure(const struct RateAssemblyPlan *plan, const struct ModuleContext *ctx,
                           const struct FoFWorkspace *ws, const struct Segment *seg,
                           const struct LawAdapter *law, const struct RateSegmentOutcome *outcome) {
  const struct RateFailure *f = &outcome->failure;
  const int P = plan->entries_per_row;
  const int T = plan->num_transfers;
  const char *module = NULL; /* the law named, if any */
  const char *transfer = NULL;
  const char *kind = NULL;
  int row = -1; /* the row whose law is named: the flux's evaluating row */
  char transfer_buffer[128];

  if (f->flux >= 0 && T > 0) {
    const struct PlanTransfer *pt = &plan->transfers[f->flux % T];
    module = pt->module->name;
    transfer = pt->transfer->name;
    kind = transfer_kind_name(pt->transfer->kind);
    /* Not f->row: a source into the central, or a transfer out of it, is clocked there */
    row = f->flux / T;
  } else if (law->failed_module >= 0) {
    module = plan->modules[law->failed_module]->name;
    snprintf(transfer_buffer, sizeof(transfer_buffer), "(none named: the law returned %d)",
             law->failed_code);
    transfer = transfer_buffer;
    row = law->failed_row;
  }
  const char *entry = NULL;
  int entry_row = -1;
  if (f->entry >= 0 && P > 0) {
    entry = table_entry(plan->slot_property[f->entry % P])->name;
    entry_row = f->entry / P;
    if (row < 0) {
      row = entry_row;
    }
  }
  if (row < 0) {
    row = f->row;
  }
  const bool has_row = row >= 0 && row < seg->num_rows;
  const int w = seg->rows[has_row ? row : 0]; /* with no row named, the component's first */
  const struct Halo *h = &ws->halos[w];
  const char *cause = rate_cause_name(f->cause);
  const bool has_detail = f->detail != NULL && f->detail[0] != '\0';

  /* The optional fields, each empty unless the failure names it */
  char law_part[320] = "";
  char total_part[160] = "";
  char entry_part[256] = "";
  if (module != NULL) {
    snprintf(law_part, sizeof(law_part), ", module '%s', transfer '%s'", module, transfer);
  }
  if (f->total >= 0) {
    snprintf(total_part, sizeof(total_part), ", total '%s'", total_name(f->total));
  }
  if (entry != NULL && entry_row == row) {
    snprintf(entry_part, sizeof(entry_part), ", entry '%s'", entry);
  } else if (entry != NULL) {
    const int ew = seg->rows[entry_row];
    snprintf(entry_part, sizeof(entry_part),
             "; its flux names entry '%s' on row %d (workspace row %d, UniqueGalaxyID %lld)", entry,
             entry_row, ew, ws->halos[ew].UniqueGalaxyID);
  }

  ERROR_LOG("Rate segment failed in phase '%s' at snapshot %d, substep %d of %d (a component "
            "of %d row(s), %s scheme):",
            plan->phase_name, ctx->snapshot_number, ctx->substep_number + 1, ctx->num_substeps,
            seg->num_rows, rate_assembly_scheme_name(plan->settings.scheme));
  ERROR_LOG("  cause: %s%s%s%s", cause, has_detail ? " (" : "", has_detail ? f->detail : "",
            has_detail ? ")" : "");
  if (module != NULL) {
    ERROR_LOG("  module '%s', transfer '%s'%s%s", module, transfer, kind != NULL ? ", a " : "",
              kind != NULL ? kind : "");
  }
  if (f->total >= 0) {
    ERROR_LOG("  total '%s'", total_name(f->total));
  }
  char where[192] = ""; /* with no row named, the component in place of a galaxy */
  if (has_row) {
    ERROR_LOG("  row %d of the component (workspace row %d, UniqueGalaxyID %lld, Type %d)%s", row,
              w, h->UniqueGalaxyID, h->Type, entry_part);
  } else {
    snprintf(where, sizeof(where), "a component of %d row(s) from ", seg->num_rows);
    ERROR_LOG("  no row named: %sworkspace row %d (UniqueGalaxyID %lld, Type %d)", where, w,
              h->UniqueGalaxyID, h->Type);
  }
  ERROR_LOG("  tau %.17g, step %.17g; %" PRId64 " accepted and %" PRId64
            " rejected step(s), %" PRId64 " law evaluation(s)",
            f->tau, f->step, outcome->stats.accepted_steps, outcome->stats.rejected_steps,
            outcome->stats.law_evaluations);
  const struct FailureSummary summary = {.cause = cause,
                                         .detail = f->detail,
                                         .module = module != NULL ? module : "(none)",
                                         .transfer = transfer != NULL ? transfer : "(none)",
                                         .tau = f->tau,
                                         .step = f->step};
  char path[MAX_STRING_LEN + 64];
  if (write_failure_file(law, &summary, path, sizeof(path))) {
    ERROR_LOG("  failure file: %s", path);
  }
  FATAL_ERROR("Rate segment failed: cause %s%s%s%s, %sworkspace row %d (UniqueGalaxyID %lld), tau "
              "%.17g",
              cause, law_part, total_part, entry_row == row ? entry_part : "", where, w,
              h->UniqueGalaxyID, f->tau);
}

/* ---------------------------------------------------------------------------
 * Step statistics
 * ------------------------------------------------------------------------- */

int rate_statistics_k_max_bin(double k_max) {
  if (k_max == 0.0) {
    return RATE_STATS_K_MAX_ZERO_BIN; /* -0.0 too */
  }
  if (!(k_max > 0.0) || !isfinite(k_max)) {
    return RATE_STATS_K_MAX_OVERFLOW_BIN; /* +inf; a NaN or a negative value cannot occur */
  }
  int exponent = 0;
  (void)frexp(k_max, &exponent); /* k_max = m 2^exponent, m in [0.5, 1): octave exponent - 1 */
  const int octave = exponent - 1;
  if (octave < RATE_STATS_K_MAX_MIN_EXPONENT) {
    return RATE_STATS_K_MAX_UNDERFLOW_BIN;
  }
  if (octave > RATE_STATS_K_MAX_MAX_EXPONENT) {
    return RATE_STATS_K_MAX_OVERFLOW_BIN;
  }
  return RATE_STATS_K_MAX_FIRST_OCTAVE_BIN + (octave - RATE_STATS_K_MAX_MIN_EXPONENT);
}

int rate_statistics_step_bin(uint64_t accepted_steps) {
  int bits = 0;
  while (accepted_steps != 0) {
    bits++;
    accepted_steps >>= 1;
  }
  return bits;
}

/**
 * @brief   The bit pattern of a K_max, for the maxima
 *
 * Non-negative doubles order as their bit patterns do, so the largest pattern
 * is the largest K_max. -0.0 is folded into +0.0 (all bits clear), whose
 * pattern would otherwise exceed every positive one; a NaN cannot occur.
 */
static uint64_t k_max_bits(double k_max) {
  if (!(k_max > 0.0)) {
    return 0;
  }
  uint64_t bits;
  memcpy(&bits, &k_max, sizeof(bits));
  return bits;
}

double rate_statistics_max_k_max(const struct RateStatistics *stats) {
  double k_max;
  memcpy(&k_max, &stats->maxima.k_max_bits, sizeof(k_max));
  return k_max;
}

static void raise_to(uint64_t *maximum, uint64_t value) {
  if (value > *maximum) {
    *maximum = value;
  }
}

/** @brief Add one integrated segment to the statistics */
static void record_segment(struct RateStatistics *stats, const struct RateStepStats *segment) {
  const uint64_t accepted = (uint64_t)segment->accepted_steps;
  const uint64_t rejected = (uint64_t)segment->rejected_steps;
  const uint64_t evaluations = (uint64_t)segment->law_evaluations;
  struct RateStatisticsCounts *counts = &stats->counts;
  counts->segments++;
  counts->accepted_steps += accepted;
  counts->rejected_steps += rejected;
  counts->law_evaluations += evaluations;
  counts->k_max_histogram[rate_statistics_k_max_bin(segment->max_k_max)]++;
  counts->accepted_steps_histogram[rate_statistics_step_bin(accepted)]++;
  raise_to(&stats->maxima.accepted_steps, accepted);
  raise_to(&stats->maxima.rejected_steps, rejected);
  raise_to(&stats->maxima.law_evaluations, evaluations);
  raise_to(&stats->maxima.k_max_bits, k_max_bits(segment->max_k_max));
}

bool rate_append_list_item(char *buffer, size_t size, size_t *used, const char *item) {
  static const char more[] = ", ...";
  const size_t room = size > sizeof(more) + *used ? size - sizeof(more) - *used : 0;
  const int written = snprintf(buffer + *used, room, "%s%s", *used > 0 ? ", " : "", item);
  if (written < 0 || (size_t)written >= room) {
    snprintf(buffer + *used, size - *used, "%s", *used > 0 ? more : "...");
    return false;
  }
  *used += (size_t)written;
  return true;
}

void rate_statistics_log_summary(const struct RateStatistics *stats) {
  char declared[512] = "";
  size_t used = 0;
  const int num_totals = MIMIC_RESERVOIR_TOTAL_COUNT;
  for (int t = 0; t < num_totals; t++) {
    char item[160];
    snprintf(item, sizeof(item), "%s %" PRIu64, total_name(t), stats->counts.declared_changes[t]);
    if (!rate_append_list_item(declared, sizeof(declared), &used, item)) {
      break;
    }
  }
  INFO_LOG("Rate integration: %" PRIu64 " segments, %" PRIu64 " accepted and %" PRIu64
           " rejected steps, %" PRIu64 " law evaluations; per segment at most %" PRIu64
           " accepted steps, %" PRIu64 " rejected, %" PRIu64 " evaluations, K_max %.6g; "
           "declared discrete changes: %s",
           stats->counts.segments, stats->counts.accepted_steps, stats->counts.rejected_steps,
           stats->counts.law_evaluations, stats->maxima.accepted_steps,
           stats->maxima.rejected_steps, stats->maxima.law_evaluations,
           rate_statistics_max_k_max(stats), num_totals > 0 ? declared : "(no total)");
}

/* ---------------------------------------------------------------------------
 * Provenance
 * ------------------------------------------------------------------------- */

int rate_assembly_plan_num_transfers(const struct RateAssemblyPlan *plan) {
  return plan->num_transfers;
}

/** @brief A transfer end's property name, or "external" */
static const char *end_record(int index) {
  const struct ReservoirEntry *entry = table_entry(index);
  return entry != NULL ? entry->name : "external";
}

void rate_assembly_plan_transfer_record(const struct RateAssemblyPlan *plan, int index,
                                        struct RateTransferRow *record) {
  if (index < 0 || index >= plan->num_transfers) {
    FATAL_ERROR("Rate phase '%s': transfer record %d requested of %d", plan->phase_name, index,
                plan->num_transfers);
  }
  const struct PlanTransfer *pt = &plan->transfers[index];
  const struct RateTransfer *t = pt->transfer;
  record->module = pt->module->name;
  record->transfer = t->name;
  record->from = end_record(t->from);
  record->to = end_record(t->to);
  record->from_record = transfer_record_name(t->from_record);
  record->to_record = transfer_record_name(t->to_record);
  record->kind = transfer_kind_name(t->kind);
  record->master = t->slaved_to != NULL ? t->slaved_to : "";
}

const char *rate_assembly_scheme_name(int scheme) {
  return scheme == RATE_SCHEME_IMPLICIT ? "implicit" : "explicit";
}

/**
 * @brief   Integrate one component across the substep and write it back
 *
 * @param   single_row  The component's one workspace row (an active row), or -1 for every
 *                      active row
 * @param   num_rows    The component's row count: 1, or the workspace's active rows
 */
static void integrate_component(const struct RateAssemblyPlan *plan,
                                const struct ModuleContext *ctx, struct FoFWorkspace *ws,
                                struct RateAssemblyScratch *scratch, RateLawInvoker invoke,
                                struct RateStatistics *stats, int single_row, int num_rows) {
  const int P = plan->entries_per_row;
  const int T = plan->num_transfers;
  if ((int64_t)num_rows * (int64_t)(P > T ? P : T) > (int64_t)INT_MAX) {
    FATAL_ERROR("Rate phase '%s': a component of %d rows has more entries or fluxes than an int "
                "indexes",
                plan->phase_name, num_rows);
  }

  /* The tables first: their layout does not depend on the integrator's share. */
  struct Segment seg = {.num_rows = num_rows, .central = -1};
  struct Segment measured;
  reserve_scratch(plan, ctx, ws, num_rows, scratch,
                  carve_segment(plan, num_rows, 0, NULL, &measured), false);
  carve_segment(plan, num_rows, 0, scratch->bytes, &seg);

  /* A one-row component takes its row directly, so a per-galaxy pass over N rows
   * visits each row once rather than scanning the workspace for every one. */
  int r = 0;
  const int64_t first = single_row >= 0 ? single_row : 0;
  const int64_t end = single_row >= 0 ? single_row + 1 : ws->count;
  for (int64_t w = first; w < end; w++) {
    if (!row_is_active(&ws->halos[w])) {
      continue;
    }
    seg.rows[r] = (int)w;
    row_clock(plan, ctx, ws, (int)w, &seg.dT[r], &seg.delta[r]);
    if (w == ctx->central_index) {
      seg.central = r;
    }
    r++;
  }
  if (r != num_rows) {
    FATAL_ERROR("Rate phase '%s': gathered %d active row(s) for a component of %d",
                plan->phase_name, r, num_rows);
  }
  if (plan->whole_group && seg.central < 0) {
    FATAL_ERROR("Rate phase '%s': the FoF central (workspace row %d) is not an active row (it "
                "has no galaxy or is Type 3), but a configured transfer goes to or takes from the "
                "central or a configured module reads it",
                plan->phase_name, ctx->central_index);
  }
  build_entries(plan, &seg);
  build_fluxes(plan, &seg);

  /* Then the integrator's share, sized for this component; growing keeps the tables. */
  struct RateComponent component = {.entries = seg.entries,
                                    .num_entries = num_rows * P,
                                    .fluxes = seg.fluxes,
                                    .num_fluxes = num_rows * T,
                                    .row_delta = seg.delta,
                                    .num_rows = num_rows,
                                    .num_totals = MIMIC_RESERVOIR_TOTAL_COUNT};
  const size_t integrator_bytes =
      rate_integrator_workspace_bytes(&component, plan->settings.scheme);
  reserve_scratch(plan, ctx, ws, num_rows, scratch,
                  carve_segment(plan, num_rows, integrator_bytes, NULL, &measured), true);
  carve_segment(plan, num_rows, integrator_bytes, scratch->bytes, &seg);
  component.entries = seg.entries;
  component.fluxes = seg.fluxes;
  component.row_delta = seg.delta;

  /* The gather: every row's scratch copy, and its start state, checked against the domain */
  for (r = 0; r < num_rows; r++) {
    const struct Halo *source = &ws->halos[seg.rows[r]];
    seg.galaxies[r] = *source->galaxy;
    seg.halos[r] = *source;
    seg.halos[r].galaxy = &seg.galaxies[r];
    load_row(plan, ctx, ws, seg.rows[r], &seg.state[r * P]);
  }

  struct LawAdapter adapter = {.plan = plan,
                               .ctx = ctx,
                               .ws = ws,
                               .seg = &seg,
                               .invoke = invoke,
                               .failed_module = -1,
                               .failed_row = -1};
  const struct RateLaw law = {.evaluate = evaluate_laws, .data = &adapter};
  struct RateSegmentOutcome outcome;
  const enum RateCause cause = rate_integrate_segment(
      &component, &law, &plan->settings, seg.integrator, seg.integrator_bytes, seg.state, NULL,
      NULL, seg.flux_amounts, &outcome);
  if (cause != RATE_CAUSE_NONE) {
    report_failure(plan, ctx, ws, &seg, &adapter, &outcome);
  }

  for (r = 0; r < num_rows; r++) {
    struct GalaxyData *galaxy = ws->halos[seg.rows[r]].galaxy;
    store_row(plan, &seg.state[r * P], galaxy);
    add_observed_amounts(plan, seg.flux_amounts, r, galaxy);
  }
  record_segment(stats, &outcome.stats);
}

void rate_assembly_run(const struct RateAssemblyPlan *plan, const struct ModuleContext *ctx,
                       struct FoFWorkspace *ws, struct RateAssemblyScratch *scratch,
                       RateLawInvoker invoke, struct RateStatistics *stats) {
  if (plan == NULL || ctx == NULL || ws == NULL || scratch == NULL || invoke == NULL ||
      stats == NULL) {
    FATAL_ERROR("rate_assembly_run called without a plan, context, workspace, scratch, invoker "
                "or statistics");
  }
  if (ctx->num_substeps <= 0) {
    FATAL_ERROR("Rate phase '%s': the module context has %d substeps", plan->phase_name,
                ctx->num_substeps);
  }

  if (plan->whole_group) {
    int active = 0;
    for (int64_t w = 0; w < ws->count; w++) {
      active += row_is_active(&ws->halos[w]);
    }
    if (active > 0) {
      integrate_component(plan, ctx, ws, scratch, invoke, stats, -1, active);
    }
    return;
  }
  for (int64_t w = 0; w < ws->count; w++) {
    if (row_is_active(&ws->halos[w])) {
      integrate_component(plan, ctx, ws, scratch, invoke, stats, (int)w, 1);
    }
  }
}
