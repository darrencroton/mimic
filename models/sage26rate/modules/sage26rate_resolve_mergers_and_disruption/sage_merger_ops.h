/**
 * @file    sage_merger_ops.h
 * @brief   The resolver's exported entries: the per-substep pass and its two transactions
 *
 * Declares sage26rate_resolve_mergers_and_disruption_pass(), SAGE26's per-substep merger and
 * disruption pass, and the two transactions it calls:
 * sage26rate_resolve_mergers_and_disruption_merge(), SAGE26's deal_with_galaxy_merger composed
 * from the shared pieces in shared/sage_merger_physics.h and the merger event, and
 * sage26rate_resolve_mergers_and_disruption_disrupt(), SAGE26's disrupt_satellite_to_ICS
 * (shared/sage_merger_physics.h). All three are exported so unit tests can run them
 * directly.
 */

#ifndef MIMIC_SHARED_SAGE_MERGER_OPS_H
#define MIMIC_SHARED_SAGE_MERGER_OPS_H

#include "module_interface.h"
#include "types.h"
#include "shared/sage_merger_physics.h"

/**
 * @brief Where the merger transaction sends its merger event
 *
 * Production passes the module's sink, which calls module_emit_event() and so runs the
 * phase's process_per_event consumers before it returns. A unit test that has no phase
 * dispatch passes its own, which runs the consumers in the same order. Returns 0 on
 * success.
 */
typedef int (*MimicSageMergerEmitFn)(struct ModuleContext *ctx, struct Halo *halos, int source_idx,
                                     int target_idx, double mass_ratio, double source_dt);

/**
 * @brief SAGE26's deal_with_galaxy_merger with BulgeSizeOn 0 or 3
 *
 * With the module's BulgeSizeOn 3 the transaction forms the remnant radius from the two
 * progenitors before add_galaxies_together and ends with SAGE26's bulge-radius synchronisation
 * and major/minor assignment; with 0 it zeroes the three bulge radii instead, as
 * get_bulge_radius does there. The addition uses the module's SFprescription and CGMrecipeOn.
 * Immediately before the emission the target carries MergerDiskDominated and MergerEventTime
 * (event_time). Defined in
 * sage26rate_resolve_mergers_and_disruption.c, where the pass calls it for each merging
 * satellite; exported so a unit test can run one transaction directly.
 *
 * @param ctx            Module context of the substep
 * @param halos          The FoF workspace
 * @param ngal           Rows in halos
 * @param satellite_idx  The merging satellite (SAGE26's p)
 * @param target_idx     The merger target (merger_centralgal)
 * @param event_time     The event time, a lookback time in code units (SAGE26's time), written
 *                       on the target as MergerEventTime before the emission
 * @param source_dt      The satellite's substep interval (SAGE26's dt), carried in the event
 * @param emit           The event sink (the module's own in production)
 * @param merger_locals  Optional: the ratio, morphology and split values, the target's
 *                       DiskScaleRadius before the addition (old_disk_radius) and, with
 *                       BulgeSizeOn 3, the remnant radius's locals (remnant; all absent with
 *                       BulgeSizeOn 0)
 * @param add_locals     Optional: add_galaxies_together's values
 * @return 0 on success; -1 on an invalid call, on BulgeSizeOn 3 without the core parameters
 *         (ctx->params NULL, so no Hubble_h), or on a failed emission. The two refusals come
 *         before any galaxy is changed
 */
int sage26rate_resolve_mergers_and_disruption_merge(struct ModuleContext *ctx, struct Halo *halos,
                                                    int ngal, int satellite_idx, int target_idx,
                                                    double event_time, double source_dt,
                                                    MimicSageMergerEmitFn emit,
                                                    struct MimicSageMergerLocals *merger_locals,
                                                    struct MimicSageAddLocals *add_locals);

/**
 * @brief SAGE26's disrupt_satellite_to_ICS and the satellite's removal
 *
 * Runs mimic_sage_disrupt_satellite_to_ics() with the module's CGMrecipeOn (loaded by init()), so
 * the satellite's gas goes to the target's selected pair by the target's own Regime, and marks
 * the satellite's row Type 3, the
 * package's merged row, standing for SAGE26's mergeType 4; the action hook reports it as
 * "disrupt", the package's disruption marker.
 *
 * @param halos          The FoF workspace
 * @param ngal           Rows in halos
 * @param satellite_idx  The disrupted satellite (SAGE26's gal)
 * @param target_idx     The target (SAGE26's centralgal, the pass's merger_centralgal)
 * @param event_time     The event time, a lookback time in code units
 * @param locals         Optional: the gas sums and flags
 * @return 0 on success, -1 on an invalid call
 */
int sage26rate_resolve_mergers_and_disruption_disrupt(struct Halo *halos, int ngal,
                                                      int satellite_idx, int target_idx,
                                                      double event_time,
                                                      struct MimicSageDisruptLocals *locals);

/**
 * @brief What the pass did with one galaxy row, SAGE26's driver locals (for tests)
 *
 * A double is NAN and an int -1 where the pass does not form it (SAGE26's absent value),
 * except considered and action, which are always set.
 *
 * The fields deltaT, currentMvir and galaxyBaryons carry the names of SAGE26's locals in its
 * evolve_galaxies driver, and merger_centralgal the name of deal_with_galaxy_merger's merger-target
 * parameter; the other fields are the package's own names.
 */
struct MimicSagePassRecord {
  int considered;        /**< a Type 1 or 2 not yet merged */
  int action;            /**< 0 none, 1 merger, 4 disruption */
  double deltaT;         /**< the row's snapshot interval */
  double currentMvir;    /**< the interpolated virial mass */
  double galaxyBaryons;  /**< float StellarMass + ColdGas, widened */
  int gate_zero_baryons; /**< galaxyBaryons == 0.0 */
  int gate_passed;       /**< the disruption-threshold eligibility gate */
  int merger_centralgal; /**< the target row */
  int target_removed;    /**< the target was removed earlier: the FoF central took its place */
  int clock_finite;      /**< isfinite(MergTime) */
  double event_time;     /**< the event time */
  int step_bin;          /**< the merger's history bin */
  double dt;             /**< the merger's substep interval */
  int major_merger;      /**< the merger's split, mass_ratio > ThresholdMajorMerger */
};

/**
 * @brief SAGE26's per-substep merger and disruption pass
 *
 * Defined in sage26rate_resolve_mergers_and_disruption.c, whose process() runs it with the
 * module's event sink; exported so a unit test can run it at the substep boundary.
 *
 * @param ctx      Module context of the substep (substep_number, num_substeps, time)
 * @param halos    The FoF workspace
 * @param ngal     Rows in halos
 * @param emit     The merger-event sink of every merger transaction
 * @param records  Optional: ngal records, one per row
 * @return 0 on success, -1 on an invalid state SAGE26 aborts on or the package rejects
 */
int sage26rate_resolve_mergers_and_disruption_pass(struct ModuleContext *ctx, struct Halo *halos,
                                                   int ngal, MimicSageMergerEmitFn emit,
                                                   struct MimicSagePassRecord *records);

#endif /* MIMIC_SHARED_SAGE_MERGER_OPS_H */
