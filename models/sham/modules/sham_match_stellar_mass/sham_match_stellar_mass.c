/**
 * @file    sham_match_stellar_mass.c
 * @brief   Gives the haloes of each output snapshot a stellar mass by abundance matching
 *
 * Runs in modules.post_snapshot (process_snapshot). This file holds what is the stellar mass's own:
 * its parameters, by name, and its properties. shared/sham_matching.h checks the parameters and
 * matches a snapshot, for this and any other matched quantity.
 */

#include <string.h>

#include "module_interface.h"
#include "module_registry.h"
#include "types.h"

#include "module_system/parameter_helpers.h"

#include "shared/sham_assignment.h"
#include "shared/sham_matching.h"
#include "shared/sham_pipeline.h"
#include "shared/sham_random.h"

/** @brief Store a row's outcome; ShamGhost marks every row without an assigned mass */
static void store_stellar_mass(struct GalaxyData *galaxy, int status, float mass) {
  galaxy->StellarMass = mass;
  galaxy->StellarMassStatus = status;
  galaxy->ShamGhost = (status == SHAM_STATUS_ASSIGNED) ? 0 : 1;
}

static const struct ShamMatchDefinition stellar_mass = {
    .module = "sham_match_stellar_mass",
    .log_name = "stellar_mass",
    .name = "stellar mass",
    .parameter_prefix = "ShamStellarMass",
    .schechter_prefix = "ShamTarget",
    .scatter_stream = SHAM_STREAM_STELLAR_MASS_SCATTER,
    .store = store_stellar_mass,
};

/** Checked settings and targets, from init() to cleanup() */
static struct ShamMatching matching;

/** @brief Read the parameters shared by the matching modules and this module's own */
static int load_parameters(struct ShamMatchParameters *p) {
  memset(p, 0, sizeof(*p));

  LOAD_PARAM_INT("ShamSeed", p->seed);
  LOAD_PARAM_INT("ShamPersistentScatter", p->persistent_scatter);
  SHAM_OPTIONAL_LOAD_PARAM_DOUBLE("ShamMinVpeak", p->min_vpeak);
  SHAM_OPTIONAL_LOAD_PARAM_DOUBLE("ShamCompletenessFraction", p->completeness_fraction);
  SHAM_OPTIONAL_LOAD_PARAM_INT("ShamMinParticles", p->min_particles);

  LOAD_PARAM_STRING("ShamStellarMassProperty", p->property, sizeof(p->property));
  SHAM_OPTIONAL_LOAD_PARAM_DOUBLE("ShamStellarMassAlpha", p->alpha);
  SHAM_OPTIONAL_LOAD_PARAM_DOUBLE("ShamStellarMassEpoch", p->epoch);
  LOAD_PARAM_DOUBLE("ShamStellarMassScatter", p->scatter);
  SHAM_OPTIONAL_LOAD_PARAM_STRING("ShamStellarMassTargetTable", p->target_table);
  SHAM_OPTIONAL_LOAD_PARAM_STRING("ShamStellarMassTargetRedshift", p->target_redshift);

  struct ShamOptionalDouble *schechter = p->schechter;
  SHAM_OPTIONAL_LOAD_PARAM_DOUBLE("ShamTargetLogMstar", schechter[SHAM_SCHECHTER_LOG_MSTAR]);
  SHAM_OPTIONAL_LOAD_PARAM_DOUBLE("ShamTargetPhi1", schechter[SHAM_SCHECHTER_PHI1]);
  SHAM_OPTIONAL_LOAD_PARAM_DOUBLE("ShamTargetAlpha1", schechter[SHAM_SCHECHTER_ALPHA1]);
  SHAM_OPTIONAL_LOAD_PARAM_DOUBLE("ShamTargetPhi2", schechter[SHAM_SCHECHTER_PHI2]);
  SHAM_OPTIONAL_LOAD_PARAM_DOUBLE("ShamTargetAlpha2", schechter[SHAM_SCHECHTER_ALPHA2]);
  SHAM_OPTIONAL_LOAD_PARAM_DOUBLE("ShamTargetHubble", schechter[SHAM_SCHECHTER_HUBBLE]);
  SHAM_OPTIONAL_LOAD_PARAM_DOUBLE("ShamTargetLogMassFloor",
                                  schechter[SHAM_SCHECHTER_LOG_MASS_FLOOR]);
  SHAM_OPTIONAL_LOAD_PARAM_DOUBLE("ShamTargetRedshiftMax", schechter[SHAM_SCHECHTER_REDSHIFT_MAX]);
  return 0;
}

int sham_match_stellar_mass_init(void) {
  struct ShamMatchParameters parameters;
  sham_matching_free(&matching);
  if (sham_check_matching_order(sham_matching_modules) != 0 || load_parameters(&parameters) != 0) {
    return -1;
  }
  return sham_matching_init(&stellar_mass, &parameters, &matching);
}

int sham_match_stellar_mass_process_snapshot(const struct SnapshotContext *ctx,
                                             const struct Halo *halos, int64_t count) {
  return sham_matching_process(&matching, ctx, halos, count);
}

int sham_match_stellar_mass_cleanup(void) {
  sham_matching_free(&matching);
  return 0;
}
