/**
 * @file    sham_population.c
 * @brief   Selects the catalogue of a snapshot
 *
 * sham_population.h defines the catalogue, its floor and the contract of the operations.
 */

#include <inttypes.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>

#include "error.h"
#include "memory.h"
#include "snapshot_collectives.h"

#include "shared/sham_mass_function.h"
#include "shared/sham_population.h"

/** Width of a bin of log10 ShamVpeak */
#define VPEAK_BIN_WIDTH 0.02

// ============================================================================
// CHECKS SHARED BY THE OPERATIONS
// ============================================================================

bool sham_context_valid(const char *operation, const struct SnapshotContext *ctx) {
  if (ctx == NULL || ctx->params == NULL) {
    ERROR_LOG("SHAM %s: called without a snapshot context", operation);
    return false;
  }
  if (ctx->snapshot_number < 0 || ctx->snapshot_number >= MIMIC_SNAPSHOT_ARRAY_LENGTH) {
    ERROR_LOG("SHAM %s: snapshot %d is outside the halo histories' [0, %d)", operation,
              ctx->snapshot_number, MIMIC_SNAPSHOT_ARRAY_LENGTH);
    return false;
  }
  return true;
}

bool sham_population_valid(const char *operation, const struct ShamPopulation *population) {
  if (population->num_halos < 0 || population->count < 0 ||
      (population->num_halos > 0 && population->halos == NULL) ||
      (population->count > 0 && population->rows == NULL)) {
    ERROR_LOG("SHAM %s: invalid population (%" PRId64 " of %" PRId64 " rows, halos=%p, rows=%p)",
              operation, population->count, population->num_halos, (const void *)population->halos,
              (const void *)population->rows);
    return false;
  }
  for (int64_t i = 0; i < population->count; i++) {
    const int64_t row = population->rows[i];
    if (row < 0 || row >= population->num_halos) {
      ERROR_LOG("SHAM %s: row %" PRId64 " of the population is outside the snapshot's %" PRId64
                " rows",
                operation, row, population->num_halos);
      return false;
    }
    if (population->halos[row].galaxy == NULL) {
      ERROR_LOG("SHAM %s: row %" PRId64 " (UniqueGalaxyID %lld) has no galaxy", operation, row,
                population->halos[row].UniqueGalaxyID);
      return false;
    }
  }
  return true;
}

/** @brief qsort order of IDs, ascending */
static int compare_ids(const void *a, const void *b) {
  const long long id_a = *(const long long *)a;
  const long long id_b = *(const long long *)b;
  return (id_a > id_b) - (id_a < id_b);
}

/** @brief Row number of entry i of a list, or i itself when the list is every row (NULL) */
static int64_t listed_row(const int64_t *rows, int64_t i) { return (rows != NULL) ? rows[i] : i; }

/** @brief Whether an ID repeats in a list of this task's rows, all if NULL; logs the first two */
static bool repeats_id(const char *operation, const struct Halo *halos, const int64_t *rows,
                       int64_t count) {
  if (count < 2) {
    return false;
  }
  long long *ids = mymalloc_cat((size_t)count * sizeof(*ids), MEM_UTILITY);
  for (int64_t i = 0; i < count; i++) {
    ids[i] = halos[listed_row(rows, i)].UniqueGalaxyID;
  }
  qsort(ids, (size_t)count, sizeof(*ids), compare_ids);
  int64_t repeat = 1;
  while (repeat < count && ids[repeat] != ids[repeat - 1]) {
    repeat++;
  }
  const bool found = repeat < count;
  if (found) {
    int64_t first = -1;
    for (int64_t i = 0; i < count; i++) {
      const int64_t row = listed_row(rows, i);
      if (halos[row].UniqueGalaxyID != ids[repeat]) {
        continue;
      }
      if (first >= 0) {
        ERROR_LOG("SHAM %s: UniqueGalaxyID %lld is on row %" PRId64 " and again on row %" PRId64,
                  operation, ids[repeat], first, row);
        break;
      }
      first = row;
    }
  }
  myfree(ids);
  return found;
}

bool sham_population_repeats_id(const char *operation, const struct ShamPopulation *population) {
  return repeats_id(operation, population->halos, population->rows, population->count);
}

bool sham_any_task_failed(const char *operation, const struct SnapshotContext *ctx, bool failed) {
  const bool any = module_snapshot_any(ctx, failed) != 0; /* a refusal counts as a failure */
  if (any && !failed) {
    ERROR_LOG("SHAM %s: snapshot %d failed on another task or in a collective", operation,
              ctx->snapshot_number);
  }
  return any;
}

// ============================================================================
// THE FLOOR
// ============================================================================

double sham_vpeak_bin_edge(int bin) { return pow(10.0, VPEAK_BIN_WIDTH * (double)bin); }

/** @brief Bin of a velocity from the first edge up to, not including, the last */
static int find_bin(const double *edge, double velocity) {
  int low = 0;
  int high = SHAM_VPEAK_BINS;
  while (high - low > 1) {
    const int middle = low + (high - low) / 2;
    if (edge[middle] <= velocity) {
      low = middle;
    } else {
      high = middle;
    }
  }
  return low;
}

/** @brief Whether a row belongs to the snapshot's haloes: a central or a satellite */
static bool is_halo_row(const struct Halo *halo) { return halo->Type == 0 || halo->Type == 1; }

/** @brief Whether a rule for the floor can be used; the same on every task */
static bool rule_valid(const struct ShamFloorRule *rule) {
  const double lowest = sham_vpeak_bin_edge(0);
  const double last = sham_vpeak_bin_edge(SHAM_VPEAK_BINS);
  if (rule->fixed && !(rule->velocity >= lowest && rule->velocity < last)) {
    ERROR_LOG("SHAM select: a fixed floor of %.17g km/s in ShamVpeak is not from %g to below %g",
              rule->velocity, lowest, last);
    return false;
  }
  if (!rule->fixed && !(rule->completeness_fraction >= 0.0 && rule->completeness_fraction <= 1.0)) {
    ERROR_LOG("SHAM select: a completeness fraction of %.17g is not from 0 to 1",
              rule->completeness_fraction);
    return false;
  }
  return true;
}

/** @brief Check this task's rows and count them into the bins; false after logging a bad row */
static bool count_rows(const struct Halo *halos, int64_t num_halos, int min_particles,
                       struct ShamSelection *selection) {
  if (num_halos < 0 || (num_halos > 0 && halos == NULL)) {
    ERROR_LOG("SHAM select: invalid snapshot (%" PRId64 " rows, halos=%p)", num_halos,
              (const void *)halos);
    return false;
  }
  double edge[SHAM_VPEAK_BINS + 1];
  for (int bin = 0; bin <= SHAM_VPEAK_BINS; bin++) {
    edge[bin] = sham_vpeak_bin_edge(bin);
  }
  for (int64_t row = 0; row < num_halos; row++) {
    const struct Halo *halo = &halos[row];
    if (halo->galaxy == NULL) {
      ERROR_LOG("SHAM select: row %" PRId64 " (UniqueGalaxyID %lld) has no galaxy", row,
                halo->UniqueGalaxyID);
      return false;
    }
    if (!is_halo_row(halo)) {
      continue;
    }
    const double vpeak = (double)halo->galaxy->ShamVpeak;
    if (!(vpeak >= 0.0 && vpeak < edge[SHAM_VPEAK_BINS])) {
      ERROR_LOG("SHAM select: row %" PRId64 " (UniqueGalaxyID %lld) has ShamVpeak = %.9g km/s; it "
                "must be finite, not negative and below %g",
                row, halo->UniqueGalaxyID, vpeak, edge[SHAM_VPEAK_BINS]);
      return false;
    }
    selection->num_rows++;
    if (vpeak >= edge[0]) {
      const int bin = find_bin(edge, vpeak);
      selection->bin_rows[bin]++;
      if (halo->galaxy->ShamNpeak >= min_particles) {
        selection->bin_complete[bin]++;
      }
    }
  }
  return !repeats_id("select", halos, NULL, num_halos);
}

/** @brief Replace this task's counts by their sums over all tasks; -1 if refused */
static int sum_counts(const struct SnapshotContext *ctx, struct ShamSelection *selection) {
  int64_t counts[1 + 2 * SHAM_VPEAK_BINS];
  counts[0] = selection->num_rows;
  memcpy(&counts[1], selection->bin_rows, sizeof(selection->bin_rows));
  memcpy(&counts[1 + SHAM_VPEAK_BINS], selection->bin_complete, sizeof(selection->bin_complete));
  if (module_snapshot_sum_i64(ctx, counts, 1 + 2 * SHAM_VPEAK_BINS) != 0) {
    return -1;
  }
  selection->num_rows = counts[0];
  memcpy(selection->bin_rows, &counts[1], sizeof(selection->bin_rows));
  memcpy(selection->bin_complete, &counts[1 + SHAM_VPEAK_BINS], sizeof(selection->bin_complete));
  return 0;
}

/** @brief The lowest qualifying bin with no failing bin above it, or -1 */
static int find_floor_bin(const struct ShamSelection *selection, double fraction) {
  int lowest = -1;
  for (int bin = SHAM_VPEAK_BINS - 1; bin >= 0; bin--) {
    if (selection->bin_rows[bin] < SHAM_VPEAK_BIN_MIN_ROWS) {
      continue;
    }
    /* As a quotient, because fraction * rows can round to above a count that meets the fraction
     * exactly: 0.55 * 100 > 55 */
    if (!((double)selection->bin_complete[bin] / (double)selection->bin_rows[bin] >= fraction)) {
      break;
    }
    lowest = bin;
  }
  return lowest;
}

/**
 * @brief   Settle the floor from the summed counts, alike on every task
 *
 * @return  0 for a fixed floor or one that is found, and with the floor left unset if there are no
 *          Type 0 or 1 rows to find it from; -1 if there are but no bin gives one
 */
static int set_floor(const struct SnapshotContext *ctx, const struct ShamFloorRule *rule,
                     struct ShamSelection *selection) {
  if (rule->fixed) {
    selection->has_floor = true;
    selection->floor = rule->velocity;
    return 0;
  }
  if (selection->num_rows == 0) {
    return 0;
  }
  const int bin = find_floor_bin(selection, rule->completeness_fraction);
  if (bin < 0) {
    ERROR_LOG("SHAM select: snapshot %d has %" PRId64 " rows but no bin of ShamVpeak to set the "
              "floor: none holds %d rows, or in the highest one that does the fraction with "
              "ShamNpeak >= %d is below %.17g",
              ctx->snapshot_number, selection->num_rows, SHAM_VPEAK_BIN_MIN_ROWS,
              rule->min_particles, rule->completeness_fraction);
    return -1;
  }
  selection->has_floor = true;
  selection->floor = sham_vpeak_bin_edge(bin);
  return 0;
}

// ============================================================================
// THE CATALOGUE
// ============================================================================

/** @brief Whether a row is in the catalogue */
static bool in_catalogue(const struct Halo *halo, const struct ShamSelection *selection) {
  return selection->has_floor && is_halo_row(halo) &&
         (double)halo->galaxy->ShamVpeak >= selection->floor;
}

int sham_select_catalogue(const struct SnapshotContext *ctx, const struct Halo *halos,
                          int64_t num_halos, const struct ShamFloorRule *rule,
                          struct ShamPopulation *catalogue, struct ShamSelection *selection) {
  memset(catalogue, 0, sizeof(*catalogue));
  memset(selection, 0, sizeof(*selection));
  if (!sham_context_valid("select", ctx) || !rule_valid(rule)) {
    return -1;
  }
  const double volume = sham_box_volume(ctx->params->BoxSize, ctx->params->Hubble_h);
  if (!(volume > 0.0) || !isfinite(volume)) {
    ERROR_LOG("SHAM select: a box of %g Mpc/h at h = %g has no volume", ctx->params->BoxSize,
              ctx->params->Hubble_h);
    return -1;
  }

  struct ShamSelection found;
  memset(&found, 0, sizeof(found));
  const bool failed = !count_rows(halos, num_halos, rule->min_particles, &found);
  if (sham_any_task_failed("select", ctx, failed) || sum_counts(ctx, &found) != 0 ||
      set_floor(ctx, rule, &found) != 0) {
    return -1;
  }

  int64_t count = 0;
  for (int64_t row = 0; row < num_halos; row++) {
    count += in_catalogue(&halos[row], &found);
  }
  found.num_catalogue = count;
  if (module_snapshot_sum_i64(ctx, &found.num_catalogue, 1) != 0) {
    return -1;
  }
  found.row_density = (double)found.num_rows / volume;
  found.catalogue_density = (double)found.num_catalogue / volume;

  catalogue->halos = halos;
  catalogue->num_halos = num_halos;
  catalogue->rows = mymalloc_cat((size_t)count * sizeof(*catalogue->rows), MEM_UTILITY);
  for (int64_t row = 0; row < num_halos; row++) {
    if (in_catalogue(&halos[row], &found)) {
      catalogue->rows[catalogue->count++] = row;
    }
  }
  *selection = found;
  return 0;
}

void sham_population_free(struct ShamPopulation *population) {
  myfree(population->rows);
  memset(population, 0, sizeof(*population));
}
