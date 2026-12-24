/**
 * @file    sham_matching.h
 * @brief   What the matching modules share: parameters, targets and the matching of a snapshot
 *
 * A matching module gives every halo of an output snapshot a mass and a status, through the
 * operations that sham_population.h lists. A matched quantity is a module that supplies only what
 * makes it different, as a struct ShamMatchDefinition: its names, its random streams and how it
 * stores a result. Its init() reads its parameters into a struct ShamMatchParameters, each by its
 * literal name because scripts/lint_parameter_usage.py looks for the names there, and passes them
 * to sham_matching_init(). The parameters are checked here, so two modules refuse the same values
 * with the same words and always use the same floor.
 *
 * Startup checks the parameters and builds every target the run needs, one for each output snapshot
 * if the target table is read at the snapshot's redshift and one in all otherwise, so no output
 * snapshot is found to lack one during the run. What depends on a snapshot's rows is checked when
 * sham_matching_process() matches it.
 */

#ifndef SHAM_MATCHING_H
#define SHAM_MATCHING_H

#include <stdbool.h>
#include <stdint.h>

#include "constants.h"
#include "module_interface.h"
#include "types.h"

#include "module_system/parameter_helpers.h"

#include "shared/sham_mass_function.h"
#include "shared/sham_population.h"
#include "shared/sham_rank_property.h"
#include "shared/sham_scatter.h"

/** What makes one matched quantity different from another */
struct ShamMatchDefinition {
  const char *module;           /**< Configured name of the module */
  const char *log_name;         /**< Value of quantity= in the log, such as "stellar_mass" */
  const char *name;             /**< In words, for messages, such as "stellar mass" */
  const char *parameter_prefix; /**< Of its own parameters: "ShamStellarMass" for ...Property */
  const char *schechter_prefix; /**< Of its Schechter target's: "ShamTarget" for ...LogMstar */
  const char *scatter_stream;   /**< Such as SHAM_STREAM_STELLAR_MASS_SCATTER */

  /**
   * Stream of the noise that loosens the quantity's order from that of its rank property, such as
   * SHAM_STREAM_BLACK_HOLE_MASS_COUPLING. NULL for a quantity that has no ...RhoS parameter and
   * always keeps the order.
   */
  const char *coupling_stream;

  /** Store an enum ShamStatus and a mass, 1e10 Msun/h, in the quantity's own properties */
  void (*store)(struct GalaxyData *galaxy, int status, float mass);
};

/** A parameter that a run file may leave out */
struct ShamOptionalDouble {
  bool given;
  double value;
};

/** As struct ShamOptionalDouble */
struct ShamOptionalInt {
  bool given;
  int value;
};

/** As struct ShamOptionalDouble */
struct ShamOptionalString {
  bool given;
  char value[MAX_STRING_LEN];
};

/** The parameters of a Schechter target; a run file gives all of them or none */
enum ShamSchechterParameter {
  SHAM_SCHECHTER_LOG_MSTAR,
  SHAM_SCHECHTER_PHI1,
  SHAM_SCHECHTER_ALPHA1,
  SHAM_SCHECHTER_PHI2,
  SHAM_SCHECHTER_ALPHA2,
  SHAM_SCHECHTER_HUBBLE,
  SHAM_SCHECHTER_LOG_MASS_FLOOR,
  SHAM_SCHECHTER_REDSHIFT_MAX,
  SHAM_NUM_SCHECHTER_PARAMETERS,
};

/** The parameters of a matching module as its run file gives them, not yet checked */
struct ShamMatchParameters {
  /* Shared by every matching module */
  int seed;                                        /**< ShamSeed */
  int persistent_scatter;                          /**< ShamPersistentScatter */
  struct ShamOptionalDouble min_vpeak;             /**< ShamMinVpeak, km/s */
  struct ShamOptionalDouble completeness_fraction; /**< ShamCompletenessFraction */
  struct ShamOptionalInt min_particles;            /**< ShamMinParticles */

  /* The module's own; X is its parameter prefix */
  char property[MAX_STRING_LEN];                                      /**< XProperty */
  struct ShamOptionalDouble alpha;                                    /**< XAlpha */
  struct ShamOptionalDouble epoch;                                    /**< XEpoch, a redshift */
  double scatter;                                                     /**< XScatter, dex */
  double rho_s;                                                       /**< XRhoS, if coupled */
  struct ShamOptionalString target_table;                             /**< XTargetTable */
  struct ShamOptionalString target_redshift;                          /**< XTargetRedshift */
  struct ShamOptionalDouble schechter[SHAM_NUM_SCHECHTER_PARAMETERS]; /**< By its own prefix */
};

/*
 * Read a parameter the run file may leave out into a struct ShamOptional..., or return -1 from the
 * calling init(). The names end as those of parameter_helpers.h do, by which
 * scripts/lint_parameter_usage.py finds the parameter.
 */
#define SHAM_OPTIONAL_LOAD_PARAM_DOUBLE(name, optional)                                            \
  do {                                                                                             \
    (optional).given = model_has_param(name);                                                      \
    if ((optional).given) {                                                                        \
      LOAD_PARAM_DOUBLE(name, (optional).value);                                                   \
    }                                                                                              \
  } while (0)

#define SHAM_OPTIONAL_LOAD_PARAM_INT(name, optional)                                               \
  do {                                                                                             \
    (optional).given = model_has_param(name);                                                      \
    if ((optional).given) {                                                                        \
      LOAD_PARAM_INT(name, (optional).value);                                                      \
    }                                                                                              \
  } while (0)

#define SHAM_OPTIONAL_LOAD_PARAM_STRING(name, optional)                                            \
  do {                                                                                             \
    (optional).given = model_has_param(name);                                                      \
    if ((optional).given) {                                                                        \
      LOAD_PARAM_STRING(name, (optional).value, sizeof((optional).value));                         \
    }                                                                                              \
  } while (0)

/** A target and its scatter. The scatter refers to the target, so the pair is never moved */
struct ShamTarget {
  struct ShamMassFunction function;
  struct ShamScatter scatter;
};

/** A matching module's checked settings; owns the targets. All zero until sham_matching_init() */
struct ShamMatching {
  const struct ShamMatchDefinition *definition; /**< NULL unless ready to match */
  int64_t seed;
  bool persistent_scatter;
  struct ShamFloorRule floor;
  const struct ShamRankProperty *property;
  struct ShamRankParameters rank_parameters;
  double rho_s;    /**< Correlation of the coupling; not read without a coupling stream */
  double sigma;    /**< Scatter, dex */
  int num_targets; /**< 1, or MimicConfig.NOUT in the order of ListOutputSnaps */
  struct ShamTarget *targets;
};

/**
 * @brief   Check a matching module's parameters against the run, and build its targets
 *
 * Reads the run's output snapshots, their redshifts, its box and its Hubble parameter from
 * MimicConfig. Logs the setup line on the root task.
 *
 * @param   definition  The quantity; must outlive @p matching
 * @param   parameters  As read
 * @param   matching    Receives the settings; release them with sham_matching_free()
 * @return  0 on success; -1, after logging the reason, with @p matching left empty
 */
int sham_matching_init(const struct ShamMatchDefinition *definition,
                       const struct ShamMatchParameters *parameters, struct ShamMatching *matching);

/** @brief Release the targets and leave the settings empty; empty ones are left as they are */
void sham_matching_free(struct ShamMatching *matching);

/**
 * @brief   Match one snapshot: the body of a matching module's process_snapshot()
 *
 * First stores SHAM_STATUS_NOT_MATCHED and a mass of 0 in every row, at every snapshot. At an
 * output snapshot it then selects, ranks, couples if the quantity has a coupling, and assigns,
 * stores every row's status and mass, and logs the floor and the audit line on the root task. If
 * that fails on any task, every task returns -1 and every row keeps what was stored first.
 *
 * @param   matching    Settings from sham_matching_init()
 * @param   ctx         Snapshot context
 * @param   halos       This task's rows; may be NULL if there are none
 * @param   count       Number of rows
 * @return  0 on success, -1 on failure
 */
int sham_matching_process(const struct ShamMatching *matching, const struct SnapshotContext *ctx,
                          const struct Halo *halos, int64_t count);

#endif /* SHAM_MATCHING_H */
