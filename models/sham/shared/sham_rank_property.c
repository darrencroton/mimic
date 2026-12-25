/**
 * @file    sham_rank_property.c
 * @brief   The halo properties a population can be ranked on
 *
 * sham_rank_property.h defines each property. A value function is called only for a resolved row.
 */

#include <math.h>
#include <stddef.h>
#include <string.h>

#include "error.h"

#include "shared/sham_history.h"
#include "shared/sham_random.h"
#include "shared/sham_rank_property.h"

// ============================================================================
// VALUES READ FROM THE ROW
// ============================================================================

static double peak_velocity(const struct SnapshotContext *ctx, const struct Halo *halo,
                            const struct ShamRankParameters *parameters) {
  (void)ctx;
  (void)parameters;
  return (double)halo->galaxy->ShamVpeak;
}

static double peak_mass(const struct SnapshotContext *ctx, const struct Halo *halo,
                        const struct ShamRankParameters *parameters) {
  (void)ctx;
  (void)parameters;
  return (double)halo->galaxy->ShamMpeak;
}

static double current_velocity(const struct SnapshotContext *ctx, const struct Halo *halo,
                               const struct ShamRankParameters *parameters) {
  (void)ctx;
  (void)parameters;
  return (double)halo->Vmax;
}

static double current_mass(const struct SnapshotContext *ctx, const struct Halo *halo,
                           const struct ShamRankParameters *parameters) {
  (void)ctx;
  (void)parameters;
  return halo->Mvir;
}

static double major_merger_mass(const struct SnapshotContext *ctx, const struct Halo *halo,
                                const struct ShamRankParameters *parameters) {
  (void)ctx;
  (void)parameters;
  return halo->galaxy->ShamMajorMergerMass;
}

/** @brief Whether the branch has been resolved at any snapshot so far */
static bool ever_resolved(const struct SnapshotContext *ctx, const struct Halo *halo,
                          const struct ShamRankParameters *parameters) {
  (void)ctx;
  (void)parameters;
  return halo->galaxy->ShamSnapResolved >= 0;
}

// ============================================================================
// V_ALPHA
// ============================================================================

static double v_alpha(const struct SnapshotContext *ctx, const struct Halo *halo,
                      const struct ShamRankParameters *parameters) {
  (void)ctx;
  const double vmax = (double)halo->galaxy->ShamVmaxAtMpeak;
  const double vvir = halo->galaxy->ShamVvirAtMpeak;
  return vvir * pow(vmax / vvir, parameters->alpha);
}

static bool v_alpha_resolved(const struct SnapshotContext *ctx, const struct Halo *halo,
                             const struct ShamRankParameters *parameters) {
  (void)ctx;
  (void)parameters;
  return halo->galaxy->ShamVmaxAtMpeak > 0.0f && halo->galaxy->ShamVvirAtMpeak > 0.0;
}

static int identify_alpha(const struct SnapshotContext *ctx,
                          const struct ShamRankParameters *parameters, uint64_t *bits) {
  (void)ctx;
  if (parameters == NULL) {
    ERROR_LOG("SHAM rank: valpha needs an exponent alpha");
    return -1;
  }
  if (!isfinite(parameters->alpha)) {
    ERROR_LOG("SHAM rank: valpha needs a finite exponent alpha, got %.17g", parameters->alpha);
    return -1;
  }
  *bits = sham_parameter_bits(parameters->alpha);
  return 0;
}

// ============================================================================
// MASS AT AN EPOCH
// ============================================================================

static double mass_at_epoch(const struct SnapshotContext *ctx, const struct Halo *halo,
                            const struct ShamRankParameters *parameters) {
  (void)ctx;
  float peak;
  if (!sham_history_running_peak(halo->galaxy->ShamMpeakHistory, MIMIC_SNAPSHOT_ARRAY_LENGTH,
                                 parameters->epoch, &peak)) {
    return NAN; /* resolved by the epoch but never observed: the history is malformed */
  }
  return (double)peak;
}

static bool resolved_by_epoch(const struct SnapshotContext *ctx, const struct Halo *halo,
                              const struct ShamRankParameters *parameters) {
  return ever_resolved(ctx, halo, parameters) &&
         halo->galaxy->ShamSnapResolved <= parameters->epoch;
}

static int identify_epoch(const struct SnapshotContext *ctx,
                          const struct ShamRankParameters *parameters, uint64_t *bits) {
  if (parameters == NULL || parameters->epoch < 0 || parameters->epoch > ctx->snapshot_number) {
    ERROR_LOG("SHAM rank: mass_at_epoch needs an epoch from snapshot 0 to the one being matched, "
              "%d; found %d",
              ctx->snapshot_number, (parameters != NULL) ? parameters->epoch : -1);
    return -1;
  }
  *bits = (uint64_t)parameters->epoch;
  return 0;
}

int sham_epoch_snapshot(const double *redshifts, int num_snapshots, double redshift) {
  int nearest = 0;
  for (int s = 1; s < num_snapshots; s++) {
    if (fabs(redshifts[s] - redshift) < fabs(redshifts[nearest] - redshift)) {
      nearest = s;
    }
  }
  return nearest;
}

// ============================================================================
// FORMATION REDSHIFT
// ============================================================================

/** @brief Formation redshift from the history up to the snapshot of the context */
static bool find_formation(const struct SnapshotContext *ctx, const struct Halo *halo,
                           double *redshift) {
  return sham_history_formation_redshift(halo->galaxy->ShamMpeakHistory, ctx->params->ZZ,
                                         ctx->snapshot_number + 1, redshift);
}

static double formation_redshift(const struct SnapshotContext *ctx, const struct Halo *halo,
                                 const struct ShamRankParameters *parameters) {
  (void)parameters;
  double redshift = NAN;
  (void)find_formation(ctx, halo, &redshift);
  return redshift;
}

static bool formation_resolved(const struct SnapshotContext *ctx, const struct Halo *halo,
                               const struct ShamRankParameters *parameters) {
  (void)parameters;
  double redshift;
  return find_formation(ctx, halo, &redshift);
}

// ============================================================================
// THE TABLE
// ============================================================================

const struct ShamRankProperty sham_rank_properties[] = {
    {"vpeak", peak_velocity, NULL, NULL},
    {"mpeak", peak_mass, NULL, NULL},
    {"vmax", current_velocity, NULL, NULL},
    {"mvir", current_mass, NULL, NULL},
    {"valpha", v_alpha, v_alpha_resolved, identify_alpha},
    {"mass_at_epoch", mass_at_epoch, resolved_by_epoch, identify_epoch},
    {"major_merger_mass", major_merger_mass, ever_resolved, NULL},
    {"formation_redshift", formation_redshift, formation_resolved, NULL},
    {NULL, NULL, NULL, NULL},
};

const struct ShamRankProperty *sham_find_rank_property(const char *name) {
  for (const struct ShamRankProperty *p = sham_rank_properties; p->name != NULL; p++) {
    if (strcmp(p->name, name) == 0) {
      return p;
    }
  }
  return NULL;
}
