/**
 * @file    sham_matching.c
 * @brief   What the matching modules share: parameters, targets and the matching of a snapshot
 *
 * sham_matching.h states what a matching module supplies and what is done here for it.
 */

#include <errno.h>
#include <inttypes.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "error.h"
#include "globals.h"
#include "memory.h"
#include "module_registry.h"
#include "snapshot_collectives.h"

#include "shared/sham_assignment.h"
#include "shared/sham_matching.h"
#include "shared/sham_ranking.h"
#include "shared/sham_target_table.h"

/** The rank property that has an exponent, and the one that has an epoch */
#define ALPHA_PROPERTY "valpha"
#define EPOCH_PROPERTY "mass_at_epoch"

/** Value of the target redshift that reads the table at each snapshot's own */
#define REDSHIFT_OF_SNAPSHOT "snapshot"

/** The Schechter parameters after their prefix, by enum ShamSchechterParameter */
static const char *const schechter_names[SHAM_NUM_SCHECHTER_PARAMETERS] = {
    "LogMstar", "Phi1", "Alpha1", "Phi2", "Alpha2", "Hubble", "LogMassFloor", "RedshiftMax",
};

// ============================================================================
// POPULATION, RANK PROPERTY AND COUPLING
// ============================================================================

/** @brief Check the seed, the scatter switch and the floor */
static int set_population(const struct ShamMatchDefinition *def,
                          const struct ShamMatchParameters *p, struct ShamMatching *matching) {
  if (p->seed < 0) {
    ERROR_LOG("%s: ShamSeed = %d must be 0 or more", def->module, p->seed);
    return -1;
  }
  matching->seed = p->seed;
  if (p->persistent_scatter != 0 && p->persistent_scatter != 1) {
    ERROR_LOG("%s: ShamPersistentScatter = %d must be 0 or 1", def->module, p->persistent_scatter);
    return -1;
  }
  matching->persistent_scatter = p->persistent_scatter == 1;

  struct ShamFloorRule *floor = &matching->floor;
  floor->fixed = p->min_vpeak.given;
  if (floor->fixed) {
    if (p->completeness_fraction.given || p->min_particles.given) {
      ERROR_LOG("%s: ShamMinVpeak = %.17g fixes the floor, so %s cannot be given as well",
                def->module, p->min_vpeak.value,
                p->completeness_fraction.given ? "ShamCompletenessFraction" : "ShamMinParticles");
      return -1;
    }
    const double lowest = sham_vpeak_bin_edge(0);
    const double limit = sham_vpeak_bin_edge(SHAM_VPEAK_BINS);
    if (!(p->min_vpeak.value >= lowest && p->min_vpeak.value < limit)) {
      ERROR_LOG("%s: ShamMinVpeak = %.17g must be at least %g and below %g km/s", def->module,
                p->min_vpeak.value, lowest, limit);
      return -1;
    }
    floor->velocity = p->min_vpeak.value;
    return 0;
  }

  if (!p->completeness_fraction.given || !p->min_particles.given) {
    const char *missing = p->min_particles.given           ? "ShamCompletenessFraction is missing"
                          : p->completeness_fraction.given ? "ShamMinParticles is missing"
                                                           : "none is given";
    ERROR_LOG("%s: the floor needs ShamMinVpeak, or ShamCompletenessFraction with "
              "ShamMinParticles; %s",
              def->module, missing);
    return -1;
  }
  if (!(p->completeness_fraction.value > 0.0 && p->completeness_fraction.value <= 1.0)) {
    ERROR_LOG("%s: ShamCompletenessFraction = %.17g must be above 0 and at most 1", def->module,
              p->completeness_fraction.value);
    return -1;
  }
  if (p->min_particles.value < 1) {
    ERROR_LOG("%s: ShamMinParticles = %d must be at least 1", def->module, p->min_particles.value);
    return -1;
  }
  floor->completeness_fraction = p->completeness_fraction.value;
  floor->min_particles = p->min_particles.value;
  return 0;
}

/** @brief Refuse a parameter that is missing beside the property that reads it, or given beside
 *         another */
static int check_property_parameter(const struct ShamMatchDefinition *def, const char *property,
                                    const char *reader, const char *parameter,
                                    const struct ShamOptionalDouble *optional) {
  const bool read = strcmp(property, reader) == 0;
  if (read && !optional->given) {
    ERROR_LOG("%s: %sProperty = %s needs %s%s", def->module, def->parameter_prefix, property,
              def->parameter_prefix, parameter);
    return -1;
  }
  if (!read && optional->given) {
    ERROR_LOG("%s: %s%s = %.17g is read only with %sProperty = %s, which is %s", def->module,
              def->parameter_prefix, parameter, optional->value, def->parameter_prefix, reader,
              property);
    return -1;
  }
  return 0;
}

/** @brief Choose the epoch's snapshot; no output snapshot may come before it */
static int set_epoch(const struct ShamMatchDefinition *def, double redshift, int *epoch) {
  if (!(redshift >= 0.0)) {
    ERROR_LOG("%s: %sEpoch = %.17g must be a redshift of 0 or more", def->module,
              def->parameter_prefix, redshift);
    return -1;
  }
  *epoch = sham_epoch_snapshot(MimicConfig.ZZ, MimicConfig.Snaplistlen, redshift);
  for (int n = 0; n < MimicConfig.NOUT; n++) {
    const int snapshot = MimicConfig.ListOutputSnaps[n];
    if (snapshot < *epoch) {
      ERROR_LOG("%s: %sEpoch = %.17g is snapshot %d (z = %.17g), after output snapshot %d "
                "(z = %.17g)",
                def->module, def->parameter_prefix, redshift, *epoch, MimicConfig.ZZ[*epoch],
                snapshot, MimicConfig.ZZ[snapshot]);
      return -1;
    }
  }
  return 0;
}

/** @brief Find the rank property and check its parameters */
static int set_property(const struct ShamMatchDefinition *def, const struct ShamMatchParameters *p,
                        struct ShamMatching *matching) {
  matching->property = sham_find_rank_property(p->property);
  if (matching->property == NULL) {
    char names[256] = "";
    for (const struct ShamRankProperty *known = sham_rank_properties; known->name != NULL;
         known++) {
      const size_t used = strlen(names);
      snprintf(names + used, sizeof(names) - used, "%s%s", used > 0 ? ", " : "", known->name);
    }
    ERROR_LOG("%s: %sProperty = '%s' is not one of %s", def->module, def->parameter_prefix,
              p->property, names);
    return -1;
  }
  if (check_property_parameter(def, p->property, ALPHA_PROPERTY, "Alpha", &p->alpha) != 0 ||
      check_property_parameter(def, p->property, EPOCH_PROPERTY, "Epoch", &p->epoch) != 0) {
    return -1;
  }
  if (p->alpha.given) {
    matching->rank_parameters.alpha = p->alpha.value + 0.0; /* -0.0 is read as 0.0 */
  }
  return p->epoch.given ? set_epoch(def, p->epoch.value, &matching->rank_parameters.epoch) : 0;
}

/** @brief Check the correlation of a coupled quantity with its rank property, which is set */
static int set_coupling(const struct ShamMatchDefinition *def, const struct ShamMatchParameters *p,
                        struct ShamMatching *matching) {
  if (def->coupling_stream == NULL) {
    return 0;
  }
  if (!(p->rho_s >= -1.0 && p->rho_s <= 1.0)) {
    ERROR_LOG("%s: %sRhoS = %.17g must be from -1 to 1", def->module, def->parameter_prefix,
              p->rho_s);
    return -1;
  }
  if (p->rho_s != 1.0 && matching->property->resolved != NULL) {
    ERROR_LOG("%s: %sRhoS = %.17g cannot be used with %sProperty = %s, which some rows may not "
              "have resolved; only 1 keeps those rows last",
              def->module, def->parameter_prefix, p->rho_s, def->parameter_prefix,
              matching->property->name);
    return -1;
  }
  matching->rho_s = p->rho_s + 0.0; /* -0.0 is read as 0.0 */
  return 0;
}

// ============================================================================
// TARGETS
// ============================================================================

static void free_targets(struct ShamMatching *matching) {
  for (int i = 0; i < matching->num_targets; i++) {
    sham_scatter_free(&matching->targets[i].scatter);
    sham_mass_function_free(&matching->targets[i].function);
  }
  myfree(matching->targets);
  matching->targets = NULL;
  matching->num_targets = 0;
}

static void allocate_targets(struct ShamMatching *matching, int num_targets) {
  const size_t bytes = (size_t)num_targets * sizeof(*matching->targets);
  matching->targets = mymalloc_cat(bytes, MEM_UTILITY);
  memset(matching->targets, 0, bytes);
  matching->num_targets = num_targets;
}

/** @brief Give every target its scatter */
static int build_scatter(const struct ShamMatchDefinition *def, double volume,
                         struct ShamMatching *matching) {
  for (int i = 0; i < matching->num_targets; i++) {
    struct ShamTarget *target = &matching->targets[i];
    if (sham_scatter_build(&target->function, matching->sigma, volume, &target->scatter) != 0) {
      ERROR_LOG("%s: %sScatter = %.17g cannot be used with this target", def->module,
                def->parameter_prefix, matching->sigma);
      return -1;
    }
  }
  return 0;
}

/** @brief Read the target redshift; false if it is neither a number nor "snapshot" */
static bool read_target_redshift(const char *text, bool *of_snapshot, double *redshift) {
  *of_snapshot = strcmp(text, REDSHIFT_OF_SNAPSHOT) == 0;
  if (*of_snapshot) {
    return true;
  }
  char *end;
  errno = 0;
  *redshift = strtod(text, &end);
  return errno == 0 && end != text && *end == '\0' && isfinite(*redshift);
}

/** @brief The mass functions of a table: one at a fixed redshift, or one per output snapshot */
static int build_table_functions(const struct ShamMatchDefinition *def,
                                 const struct ShamMatchParameters *p,
                                 const struct ShamTargetTable *table,
                                 struct ShamMatching *matching) {
  const char *text = p->target_redshift.value;
  bool of_snapshot;
  double fixed = 0.0;
  if (!read_target_redshift(text, &of_snapshot, &fixed)) {
    ERROR_LOG("%s: %sTargetRedshift = '%s' is neither '%s' nor a number", def->module,
              def->parameter_prefix, text, REDSHIFT_OF_SNAPSHOT);
    return -1;
  }
  allocate_targets(matching, of_snapshot ? MimicConfig.NOUT : 1);
  for (int i = 0; i < matching->num_targets; i++) {
    const double redshift = of_snapshot ? MimicConfig.ZZ[MimicConfig.ListOutputSnaps[i]] : fixed;
    if (sham_target_table_mass_function(table, redshift, MimicConfig.Hubble_h,
                                        &matching->targets[i].function) != 0) {
      if (of_snapshot) {
        ERROR_LOG("%s: %sTargetRedshift = %s, but %sTargetTable = %s gives no mass function at "
                  "output snapshot %d",
                  def->module, def->parameter_prefix, text, def->parameter_prefix, table->path,
                  MimicConfig.ListOutputSnaps[i]);
      } else {
        ERROR_LOG("%s: %sTargetRedshift = %s, but %sTargetTable = %s gives no mass function there",
                  def->module, def->parameter_prefix, text, def->parameter_prefix, table->path);
      }
      return -1;
    }
  }
  return 0;
}

/** @brief The mass function of a Schechter target */
static int build_schechter_function(const struct ShamMatchDefinition *def,
                                    const struct ShamOptionalDouble *given,
                                    struct ShamMatching *matching) {
  const double redshift_max = given[SHAM_SCHECHTER_REDSHIFT_MAX].value;
  for (int n = 0; n < MimicConfig.NOUT; n++) {
    const int snapshot = MimicConfig.ListOutputSnaps[n];
    if (!(MimicConfig.ZZ[snapshot] <= redshift_max)) {
      ERROR_LOG("%s: output snapshot %d has z = %.17g, above %s%s = %.17g; remove it from "
                "output.snapshot_list, or raise the limit deliberately",
                def->module, snapshot, MimicConfig.ZZ[snapshot], def->schechter_prefix,
                schechter_names[SHAM_SCHECHTER_REDSHIFT_MAX], redshift_max);
      return -1;
    }
  }

  const struct ShamSchechter published = {
      .log_mstar = given[SHAM_SCHECHTER_LOG_MSTAR].value,
      .phi = {given[SHAM_SCHECHTER_PHI1].value, given[SHAM_SCHECHTER_PHI2].value},
      .alpha = {given[SHAM_SCHECHTER_ALPHA1].value, given[SHAM_SCHECHTER_ALPHA2].value},
      .hubble_ref = given[SHAM_SCHECHTER_HUBBLE].value,
  };
  allocate_targets(matching, 1);
  if (sham_mass_function_schechter(&published, given[SHAM_SCHECHTER_LOG_MASS_FLOOR].value,
                                   MimicConfig.Hubble_h, &matching->targets[0].function) != 0) {
    char values[1024] = "";
    for (int i = 0; i < SHAM_SCHECHTER_REDSHIFT_MAX; i++) {
      const size_t used = strlen(values);
      snprintf(values + used, sizeof(values) - used, "%s%s%s = %.17g", i > 0 ? ", " : "",
               def->schechter_prefix, schechter_names[i], given[i].value);
    }
    ERROR_LOG("%s: no mass function for %s", def->module, values);
    return -1;
  }
  return 0;
}

/** @brief Refuse anything but a table with its redshift or a complete Schechter target */
static int check_target_choice(const struct ShamMatchDefinition *def,
                               const struct ShamMatchParameters *p) {
  int num_given = 0;
  int given = -1;
  int missing = -1;
  for (int i = SHAM_NUM_SCHECHTER_PARAMETERS - 1; i >= 0; i--) {
    if (p->schechter[i].given) {
      num_given++;
      given = i;
    } else {
      missing = i;
    }
  }

  if (p->target_table.given) {
    if (num_given > 0) {
      ERROR_LOG(
          "%s: %sTargetTable = %s and %s%s = %.17g are both given; the target is a table or a "
          "Schechter function",
          def->module, def->parameter_prefix, p->target_table.value, def->schechter_prefix,
          schechter_names[given], p->schechter[given].value);
      return -1;
    }
    if (!p->target_redshift.given) {
      ERROR_LOG("%s: %sTargetTable = %s needs %sTargetRedshift", def->module, def->parameter_prefix,
                p->target_table.value, def->parameter_prefix);
      return -1;
    }
    return 0;
  }

  if (p->target_redshift.given) {
    ERROR_LOG("%s: %sTargetRedshift = %s is read only with %sTargetTable, which is not given",
              def->module, def->parameter_prefix, p->target_redshift.value, def->parameter_prefix);
    return -1;
  }
  if (num_given == 0) {
    ERROR_LOG(
        "%s: the target needs %sTargetTable, or the %d parameters %s%s to %s%s; none is given",
        def->module, def->parameter_prefix, SHAM_NUM_SCHECHTER_PARAMETERS, def->schechter_prefix,
        schechter_names[0], def->schechter_prefix,
        schechter_names[SHAM_NUM_SCHECHTER_PARAMETERS - 1]);
    return -1;
  }
  if (missing >= 0) {
    ERROR_LOG("%s: a Schechter target needs all %d of its parameters; %s%s is missing", def->module,
              SHAM_NUM_SCHECHTER_PARAMETERS, def->schechter_prefix, schechter_names[missing]);
    return -1;
  }
  return 0;
}

/** @brief Check the scatter and the target, and build every target the run needs */
static int set_targets(const struct ShamMatchDefinition *def, const struct ShamMatchParameters *p,
                       struct ShamTargetTable *table, struct ShamMatching *matching) {
  const double sigma = p->scatter + 0.0; /* -0.0 is read as 0.0 */
  if (sigma != 0.0 && !(sigma >= SHAM_SCATTER_MIN_SIGMA && sigma <= SHAM_SCATTER_MAX_SIGMA)) {
    ERROR_LOG("%s: %sScatter = %.17g must be 0, or from %g to %g dex", def->module,
              def->parameter_prefix, sigma, SHAM_SCATTER_MIN_SIGMA, SHAM_SCATTER_MAX_SIGMA);
    return -1;
  }
  matching->sigma = sigma;
  if (check_target_choice(def, p) != 0) {
    return -1;
  }
  const double volume = sham_box_volume(MimicConfig.BoxSize, MimicConfig.Hubble_h);
  if (!(volume > 0.0) || !isfinite(volume)) {
    ERROR_LOG("%s: a box of %.17g Mpc/h at h = %.17g has no volume", def->module,
              MimicConfig.BoxSize, MimicConfig.Hubble_h);
    return -1;
  }

  if (p->target_table.given) {
    if (sham_target_table_read(p->target_table.value, table) != 0) {
      ERROR_LOG("%s: %sTargetTable = %s cannot be used", def->module, def->parameter_prefix,
                p->target_table.value);
      return -1;
    }
    if (build_table_functions(def, p, table, matching) != 0) {
      return -1;
    }
  } else if (build_schechter_function(def, p->schechter, matching) != 0) {
    return -1;
  }
  return build_scatter(def, volume, matching);
}

// ============================================================================
// LOG LINES
// ============================================================================

/** Room for a number of a log line, or for the word that replaces one that does not exist */
typedef char LogValue[32];

static const char *real_value(LogValue text, bool available, double value) {
  if (available) {
    snprintf(text, sizeof(LogValue), "%.17g", value);
  } else {
    snprintf(text, sizeof(LogValue), "unavailable");
  }
  return text;
}

static const char *count_value(LogValue text, bool available, int64_t value) {
  if (available) {
    snprintf(text, sizeof(LogValue), "%" PRId64, value);
  } else {
    snprintf(text, sizeof(LogValue), "unavailable");
  }
  return text;
}

/** @brief The startup line; @p source is NULL for a Schechter target */
static void log_setup(const struct ShamMatching *matching, const char *source) {
  const bool has_alpha = strcmp(matching->property->name, ALPHA_PROPERTY) == 0;
  const bool has_epoch = strcmp(matching->property->name, EPOCH_PROPERTY) == 0;
  const bool has_coupling = matching->definition->coupling_stream != NULL;
  const int epoch = matching->rank_parameters.epoch;
  LogValue alpha, epoch_snapshot, epoch_redshift, rho_s;
  INFO_LOG("SHAM setup quantity=%s property=%s alpha=%s epoch_snapshot=%s epoch_redshift=%s "
           "scatter=%.17g rho_s=%s target=%s source=%s",
           matching->definition->log_name, matching->property->name,
           real_value(alpha, has_alpha, matching->rank_parameters.alpha),
           count_value(epoch_snapshot, has_epoch, epoch),
           real_value(epoch_redshift, has_epoch, MimicConfig.ZZ[epoch]), matching->sigma,
           real_value(rho_s, has_coupling, matching->rho_s),
           (source != NULL) ? "table" : "schechter", (source != NULL) ? source : "unavailable");
}

/** @brief The bin whose lower edge is a floor that was found, or -1 */
static int floor_bin(const struct ShamFloorRule *rule, const struct ShamSelection *selection) {
  if (!rule->fixed && selection->has_floor) {
    for (int bin = 0; bin < SHAM_VPEAK_BINS; bin++) {
      if (sham_vpeak_bin_edge(bin) == selection->floor) {
        return bin;
      }
    }
  }
  return -1;
}

/** @brief The two lines of a matched snapshot */
static void log_snapshot(const struct ShamMatching *matching, const struct SnapshotContext *ctx,
                         const struct ShamSelection *selection, int64_t num_resolved,
                         const struct ShamAssignment *assignment) {
  const char *quantity = matching->definition->log_name;
  const int bin = floor_bin(&matching->floor, selection);
  LogValue floor, total, good;
  INFO_LOG("SHAM floor quantity=%s snapshot=%d vpeak=%s kind=%s bin_total=%s bin_good=%s "
           "rows=%" PRId64 " candidates=%" PRId64 " density=%.17g",
           quantity, ctx->snapshot_number,
           real_value(floor, selection->has_floor, selection->floor),
           matching->floor.fixed  ? "fixed"
           : selection->has_floor ? "found"
                                  : "unavailable",
           count_value(total, bin >= 0, (bin >= 0) ? selection->bin_rows[bin] : 0),
           count_value(good, bin >= 0, (bin >= 0) ? selection->bin_complete[bin] : 0),
           selection->num_rows, selection->num_catalogue, selection->catalogue_density);

  LogValue reconvolution, leakage;
  INFO_LOG("SHAM audit quantity=%s snapshot=%d z=%.17g candidates=%" PRId64 " resolved=%" PRId64
           " assigned=%" PRId64 " unresolved=%" PRId64 " beyond=%" PRId64
           " assignable_density=%.17g reconvolution_dex=%s leakage_log_mass=%s",
           quantity, ctx->snapshot_number, ctx->redshift, selection->num_catalogue, num_resolved,
           assignment->num_assigned, assignment->num_unresolved, assignment->num_beyond_target,
           assignment->leakage.assignable_density,
           real_value(reconvolution, assignment->has_reconvolution_error,
                      assignment->reconvolution_error),
           real_value(leakage, assignment->leakage.has_mass, assignment->leakage.log_mass));
}

// ============================================================================
// STARTUP AND RELEASE
// ============================================================================

int sham_matching_init(const struct ShamMatchDefinition *definition,
                       const struct ShamMatchParameters *parameters,
                       struct ShamMatching *matching) {
  memset(matching, 0, sizeof(*matching));
  struct ShamTargetTable table;
  memset(&table, 0, sizeof(table));
  const bool ready = set_population(definition, parameters, matching) == 0 &&
                     set_property(definition, parameters, matching) == 0 &&
                     set_coupling(definition, parameters, matching) == 0 &&
                     set_targets(definition, parameters, &table, matching) == 0;
  if (ready) {
    matching->definition = definition;
    if (module_snapshot_is_root_task()) {
      log_setup(matching, table.source);
    }
  } else {
    sham_matching_free(matching);
  }
  sham_target_table_free(&table);
  return ready ? 0 : -1;
}

void sham_matching_free(struct ShamMatching *matching) {
  free_targets(matching);
  memset(matching, 0, sizeof(*matching));
}

// ============================================================================
// MATCHING A SNAPSHOT
// ============================================================================

/** @brief Mark every row as not matched; false after logging a row that cannot be */
static bool reset_rows(const struct ShamMatchDefinition *def, const struct Halo *halos,
                       int64_t count) {
  if (count < 0 || (count > 0 && halos == NULL)) {
    ERROR_LOG("%s: invalid snapshot (%" PRId64 " rows, halos=%p)", def->module, count,
              (const void *)halos);
    return false;
  }
  int64_t without_galaxy = 0;
  for (int64_t row = 0; row < count; row++) {
    if (halos[row].galaxy == NULL) {
      without_galaxy++;
      continue;
    }
    def->store(halos[row].galaxy, SHAM_STATUS_NOT_MATCHED, 0.0f);
  }
  if (without_galaxy > 0) {
    ERROR_LOG("%s: %" PRId64 " of %" PRId64 " rows have no galaxy", def->module, without_galaxy,
              count);
  }
  return without_galaxy == 0;
}

/** @brief The target of an output snapshot */
static const struct ShamTarget *find_target(const struct ShamMatching *matching, int snapshot) {
  int n = 0;
  if (matching->num_targets > 1) {
    while (n < matching->num_targets - 1 && MimicConfig.ListOutputSnaps[n] != snapshot) {
      n++;
    }
  }
  return &matching->targets[n];
}

/** @brief Assign to a ranked catalogue, and store the results once every task has succeeded */
static int assign_and_store(const struct ShamMatching *matching, const struct SnapshotContext *ctx,
                            const struct ShamPopulation *catalogue,
                            const struct ShamRanking *ranking, struct ShamAssignment *assignment) {
  const struct ShamMatchDefinition *def = matching->definition;
  const struct ShamMatchedQuantity quantity = {
      .name = def->name,
      .scatter_stream = def->scatter_stream,
      .persistent_scatter = matching->persistent_scatter,
      .scatter = &find_target(matching, ctx->snapshot_number)->scatter,
  };
  const int64_t count = catalogue->num_halos;
  int *status = mymalloc_cat((size_t)count * sizeof(*status), MEM_UTILITY);
  float *mass = mymalloc_cat((size_t)count * sizeof(*mass), MEM_UTILITY);
  const int rc = sham_assign_masses(ctx, catalogue, ranking, &quantity, matching->seed, status,
                                    mass, NULL, assignment);
  if (rc == 0) {
    for (int64_t row = 0; row < count; row++) {
      def->store(catalogue->halos[row].galaxy, status[row], mass[row]);
    }
  }
  myfree(mass);
  myfree(status);
  return rc;
}

int sham_matching_process(const struct ShamMatching *matching, const struct SnapshotContext *ctx,
                          const struct Halo *halos, int64_t count) {
  if (matching->definition == NULL || ctx == NULL) {
    ERROR_LOG("SHAM match: called %s",
              ctx == NULL ? "without a snapshot context" : "before a successful init()");
    return -1;
  }
  const bool failed = !reset_rows(matching->definition, halos, count);
  if (!mimic_is_output_snapshot(ctx->snapshot_number)) {
    return failed ? -1 : 0;
  }
  if (sham_any_task_failed("match", ctx, failed)) {
    return -1;
  }

  const char *coupling_stream = matching->definition->coupling_stream;
  struct ShamPopulation catalogue;
  struct ShamSelection selection;
  struct ShamRanking ranking = {0};
  struct ShamAssignment assignment;
  int rc = sham_select_catalogue(ctx, halos, count, &matching->floor, &catalogue, &selection);
  if (rc == 0) {
    rc = sham_rank_rows(ctx, &catalogue, matching->property, &matching->rank_parameters,
                        matching->seed, &ranking, NULL);
  }
  if (rc == 0 && coupling_stream != NULL) {
    /* if this fails, the ranking is still released below */
    rc = sham_couple_ranks(ctx, &catalogue, matching->rho_s, coupling_stream, matching->seed,
                           &ranking, NULL);
  }
  if (rc == 0) {
    rc = assign_and_store(matching, ctx, &catalogue, &ranking, &assignment);
  }
  if (rc == 0 && module_snapshot_is_root_task()) {
    log_snapshot(matching, ctx, &selection, ranking.num_resolved, &assignment);
  }
  sham_ranking_free(&ranking);
  sham_population_free(&catalogue);
  return rc;
}
