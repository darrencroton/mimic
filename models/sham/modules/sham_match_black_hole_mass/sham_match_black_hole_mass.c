/**
 * @file    sham_match_black_hole_mass.c
 * @brief   Gives the haloes of each output snapshot a black hole mass by abundance matching
 *
 * Runs in modules.post_snapshot (process_snapshot), after sham_match_stellar_mass if both are
 * listed. This file holds what is the black hole mass's own: its parameters, by name, its
 * properties, and the count of black holes in rows without a stellar mass.
 * shared/sham_matching.h checks the parameters and matches a snapshot, for this and any other
 * matched quantity.
 */

#include <inttypes.h>
#include <stdbool.h>
#include <string.h>

#include "error.h"
#include "module_interface.h"
#include "module_registry.h"
#include "snapshot_collectives.h"
#include "types.h"

#include "module_system/parameter_helpers.h"

#include "shared/sham_assignment.h"
#include "shared/sham_matching.h"
#include "shared/sham_pipeline.h"
#include "shared/sham_random.h"

/** Configured name of the module whose assignments are compared with this one's */
#define STELLAR_MASS_MODULE_NAME "sham_match_stellar_mass"

/** @brief Store a row's outcome */
static void store_black_hole_mass(struct GalaxyData *galaxy, int status, float mass) {
  galaxy->BlackHoleMass = mass;
  galaxy->BlackHoleMassStatus = status;
}

static const struct ShamMatchDefinition black_hole_mass = {
    .module = "sham_match_black_hole_mass",
    .log_name = "black_hole_mass",
    .name = "black hole mass",
    .parameter_prefix = "ShamBlackHoleMass",
    .schechter_prefix = "ShamBlackHoleTarget",
    .scatter_stream = SHAM_STREAM_BLACK_HOLE_MASS_SCATTER,
    .coupling_stream = SHAM_STREAM_BLACK_HOLE_MASS_COUPLING,
    .store = store_black_hole_mass,
};

/** Checked settings and targets, from init() to cleanup() */
static struct ShamMatching matching;

/** Whether the run also matches stellar masses, which it then does first at each output snapshot */
static bool stellar_mass_matched;

/** @brief Read the parameters shared by the matching modules and this module's own */
static int load_parameters(struct ShamMatchParameters *p) {
  memset(p, 0, sizeof(*p));

  LOAD_PARAM_INT("ShamSeed", p->seed);
  LOAD_PARAM_INT("ShamPersistentScatter", p->persistent_scatter);
  SHAM_OPTIONAL_LOAD_PARAM_DOUBLE("ShamMinVpeak", p->min_vpeak);
  SHAM_OPTIONAL_LOAD_PARAM_DOUBLE("ShamCompletenessFraction", p->completeness_fraction);
  SHAM_OPTIONAL_LOAD_PARAM_INT("ShamMinParticles", p->min_particles);

  LOAD_PARAM_STRING("ShamBlackHoleMassProperty", p->property, sizeof(p->property));
  SHAM_OPTIONAL_LOAD_PARAM_DOUBLE("ShamBlackHoleMassAlpha", p->alpha);
  SHAM_OPTIONAL_LOAD_PARAM_DOUBLE("ShamBlackHoleMassEpoch", p->epoch);
  LOAD_PARAM_DOUBLE("ShamBlackHoleMassRhoS", p->rho_s);
  LOAD_PARAM_DOUBLE("ShamBlackHoleMassScatter", p->scatter);
  SHAM_OPTIONAL_LOAD_PARAM_STRING("ShamBlackHoleMassTargetTable", p->target_table);
  SHAM_OPTIONAL_LOAD_PARAM_STRING("ShamBlackHoleMassTargetRedshift", p->target_redshift);

  struct ShamOptionalDouble *schechter = p->schechter;
  SHAM_OPTIONAL_LOAD_PARAM_DOUBLE("ShamBlackHoleTargetLogMstar",
                                  schechter[SHAM_SCHECHTER_LOG_MSTAR]);
  SHAM_OPTIONAL_LOAD_PARAM_DOUBLE("ShamBlackHoleTargetPhi1", schechter[SHAM_SCHECHTER_PHI1]);
  SHAM_OPTIONAL_LOAD_PARAM_DOUBLE("ShamBlackHoleTargetAlpha1", schechter[SHAM_SCHECHTER_ALPHA1]);
  SHAM_OPTIONAL_LOAD_PARAM_DOUBLE("ShamBlackHoleTargetPhi2", schechter[SHAM_SCHECHTER_PHI2]);
  SHAM_OPTIONAL_LOAD_PARAM_DOUBLE("ShamBlackHoleTargetAlpha2", schechter[SHAM_SCHECHTER_ALPHA2]);
  SHAM_OPTIONAL_LOAD_PARAM_DOUBLE("ShamBlackHoleTargetHubble", schechter[SHAM_SCHECHTER_HUBBLE]);
  SHAM_OPTIONAL_LOAD_PARAM_DOUBLE("ShamBlackHoleTargetLogMassFloor",
                                  schechter[SHAM_SCHECHTER_LOG_MASS_FLOOR]);
  SHAM_OPTIONAL_LOAD_PARAM_DOUBLE("ShamBlackHoleTargetRedshiftMax",
                                  schechter[SHAM_SCHECHTER_REDSHIFT_MAX]);
  return 0;
}

int sham_match_black_hole_mass_init(void) {
  struct ShamMatchParameters parameters;
  sham_matching_free(&matching);
  if (sham_check_matching_order(sham_matching_modules) != 0 || load_parameters(&parameters) != 0) {
    return -1;
  }
  stellar_mass_matched = module_configured_anywhere(STELLAR_MASS_MODULE_NAME);
  return sham_matching_init(&black_hole_mass, &parameters, &matching);
}

/** @brief Count the assigned black holes in rows without an assigned stellar mass, and log it */
static int log_pairs(const struct SnapshotContext *ctx, const struct Halo *halos, int64_t count) {
  int64_t without_stellar_mass = 0;
  for (int64_t row = 0; row < count; row++) {
    const struct GalaxyData *galaxy = halos[row].galaxy;
    without_stellar_mass += galaxy->BlackHoleMassStatus == SHAM_STATUS_ASSIGNED &&
                            galaxy->StellarMassStatus != SHAM_STATUS_ASSIGNED;
  }
  if (module_snapshot_sum_i64(ctx, &without_stellar_mass, 1) != 0) {
    return -1;
  }
  if (module_snapshot_is_root_task()) {
    INFO_LOG("SHAM audit pairs snapshot=%d black_holes_without_stellar_mass=%" PRId64,
             ctx->snapshot_number, without_stellar_mass);
  }
  return 0;
}

int sham_match_black_hole_mass_process_snapshot(const struct SnapshotContext *ctx,
                                                const struct Halo *halos, int64_t count) {
  if (sham_matching_process(&matching, ctx, halos, count) != 0) {
    return -1;
  }
  if (!stellar_mass_matched || !mimic_is_output_snapshot(ctx->snapshot_number)) {
    return 0;
  }
  return log_pairs(ctx, halos, count);
}

int sham_match_black_hole_mass_cleanup(void) {
  sham_matching_free(&matching);
  return 0;
}
