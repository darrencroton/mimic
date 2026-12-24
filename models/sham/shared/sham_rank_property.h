/**
 * @file    sham_rank_property.h
 * @brief   The halo properties a population can be ranked on
 *
 * A rank property is one row of the table in sham_rank_property.c: its name, its value for a row,
 * whether the row's value is resolved, and what tells apart two uses of it. A new property is a new
 * row and its functions. One with a parameter is also known by name to sham_matching.c, which
 * checks and logs the parameter that the matching modules read.
 *
 *   vpeak               ShamVpeak
 *   mpeak               ShamMpeak
 *   vmax                Vmax
 *   mvir                Mvir
 *   valpha              Vvir (Vmax / Vvir)^alpha, both at the branch's mass peak
 *   mass_at_epoch       the branch's highest mass up to an epoch, this snapshot or an earlier one
 *   major_merger_mass   ShamMajorMergerMass
 *   formation_redshift  the redshift at which the branch first reached half its peak mass
 *
 * The first four are resolved for every row. V_alpha is resolved where both velocities are
 * positive; the mass at an epoch where the branch was resolved (ShamSnapResolved) by the epoch; the
 * major-merger mass where it has ever been resolved; the formation redshift as sham_history.h
 * defines it. A resolved mass of zero is a value like any other. Velocities are in km/s and masses
 * in 1e10 Msun/h.
 */

#ifndef SHAM_RANK_PROPERTY_H
#define SHAM_RANK_PROPERTY_H

#include <stdbool.h>
#include <stdint.h>

#include "module_interface.h"
#include "types.h"

/** Parameters of the rank properties; each property reads its own and ignores the others */
struct ShamRankParameters {
  double alpha; /**< valpha: the exponent */
  int epoch;    /**< mass_at_epoch: snapshot number of the epoch; see sham_epoch_snapshot() */
};

/** One rank property */
struct ShamRankProperty {
  /** Name in run files, in messages and in the hash that settles ties */
  const char *name;

  /** The value of a resolved row, which must be finite, not negative and at most FLT_MAX */
  double (*value)(const struct SnapshotContext *ctx, const struct Halo *halo,
                  const struct ShamRankParameters *parameters);

  /** Whether a row's value is resolved; NULL for a property that always is */
  bool (*resolved)(const struct SnapshotContext *ctx, const struct Halo *halo,
                   const struct ShamRankParameters *parameters);

  /**
   * Check the parameters, which are the same on every task, and give the bits that identify them in
   * the hash that settles ties. Returns -1, after logging, for parameters that cannot be used. NULL
   * for a property without a parameter, whose bits are 0.
   */
  int (*identify)(const struct SnapshotContext *ctx, const struct ShamRankParameters *parameters,
                  uint64_t *bits);
};

/** The table, ended by a row whose name is NULL */
extern const struct ShamRankProperty sham_rank_properties[];

/** @brief The property of a name, or NULL if there is none */
const struct ShamRankProperty *sham_find_rank_property(const char *name);

/**
 * @brief   The snapshot nearest to a redshift, the earlier one if two are equally near
 *
 * @param   redshifts      Redshift of each snapshot of the simulation, 1 / a - 1 from its scale
 *                         factor a, in order of time (MimicConfig.ZZ)
 * @param   num_snapshots  Number of snapshots (MimicConfig.Snaplistlen), at least 1
 * @param   redshift       The redshift sought; finite
 */
int sham_epoch_snapshot(const double *redshifts, int num_snapshots, double redshift);

#endif /* SHAM_RANK_PROPERTY_H */
