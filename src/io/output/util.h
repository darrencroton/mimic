#ifndef IO_SAVE_UTIL_H
#define IO_SAVE_UTIL_H

/**
 * @file    output/util.h
 * @brief   Shared utilities for output file writing (binary and HDF5)
 *
 * This file provides common functions used by both binary and HDF5 output
 * writers to prepare halo data for writing. These utilities handle per-snapshot
 * output counts and conversion from internal halo format to output format.
 */

#include <stddef.h>

#include "constants.h"
/* struct HaloInputView is passed by value below, so the type must be complete
 * here rather than relying on every includer reaching types.h first. */
#include "types.h"

/** printf format of the redshift in a binary output file name */
#define BINARY_REDSHIFT_FORMAT "%1.3f"

/**
 * @brief   Build the path of one binary output file (one file per snapshot per filenr)
 *
 * Single home for the binary output naming scheme: <dir>/<base>_z<zzz>_<filenr>.
 * Fatal if the path does not fit in @p size.
 */
void output_path_binary(char *buf, size_t size, int filenr, int snap_index);

/**
 * @brief   Build the bare file name of one HDF5 output partition (no directory)
 *
 * Single home for the HDF5 partition naming scheme: <base>_<NNN>.hdf5 for a
 * partition with no task component (@p task < 0), and
 * <base>_<NNN>_task<TTT>.hdf5 for one written by task @p task of a multi-task
 * horizontal run. This is also the name an external link in the master file
 * uses, relative to the master's directory. Fatal if the name does not fit in
 * @p size.
 */
void output_partition_basename(char *buf, size_t size, int filenr, int task);

/**
 * @brief   Build the path of one HDF5 output file (one file per output partition)
 *
 * <dir>/ followed by output_partition_basename(). Fatal if the path does not
 * fit in @p size.
 */
void output_path_hdf5(char *buf, size_t size, int filenr, int task);

/**
 * @brief   Build the path of the HDF5 master file: <dir>/<base>.hdf5
 *
 * Fatal if the path does not fit in @p size.
 */
void output_master_path_hdf5(char *buf, size_t size);

/**
 * @brief   A partition's selection of requested output snapshots.
 *
 * count is the number of entries carried; indices holds that many ascending
 * indices into MimicConfig.ListOutputSnaps naming which requested output
 * snapshots this partition writes.
 */
struct OutputSnapshotSelection {
  int count;
  const int *indices;
};

/**
 * @brief   Create/initialize this filenr's output files (dispatches on OutputFormat)
 *
 * Binary: creates one empty file per requested snapshot. HDF5: creates the
 * per-filenr file with tables for @p selection's snapshots and leaves it open
 * for writing (HDF5_current_file_id). @p task is the partition's task component
 * (OutputPartitionSource.partition_task): the HDF5 file is named with it, or
 * without one when it is -1; binary output has no task component and ignores it.
 */
void prepare_output_files(int filenr, int task, struct OutputSnapshotSelection selection);

/**
 * @brief   Increment per-file halo counters with the 32-bit output guard
 *
 * Always increments the snapshot total (TotHalosPerSnap). Vertical runs
 * additionally increment the per-tree count (InputHalosPerSnap), which only
 * the vertical reader allocates; horizontal runs never touch it. Fatal
 * before incrementing a counter that would overflow its 32-bit output
 * contract.
 */
void output_increment_halo_counters_checked(int filenr, int snap_index, int snap_num, int tree);

/**
 * @brief   Driver-neutral view onto the run's output partitions.
 *
 * Output writers under src/io/output/ enumerate, check existence of, and
 * name the format of output partitions through this source instead of
 * reading the active vertical reader pointer directly, so the same writer code
 * serves both the vertical and horizontal drivers. Populated by
 * get_output_partition_source() (src/core/vertical_driver.c), which resolves the
 * active processing order and constructs the matching source: the vertical-side
 * construction wraps the configured vertical reader's partition hooks (including
 * a prepare_run/teardown_run pass-through); the horizontal side constructs its
 * own hooks directly, taking the format name from the resolved horizontal
 * reader so a second registered reader records its own name in provenance.
 * Each partition also names the requested output snapshots it carries via
 * partition_snapshots(), and the two sides differ there: a vertical
 * partition is one input chunk and carries every requested snapshot, while a
 * horizontal partition is one requested output snapshot and carries only
 * that one. A horizontal run therefore has MimicConfig.NOUT partitions,
 * each identified by its own snapshot number rather than by a dense index, so
 * every output filename names the snapshot it holds. Under NTask > 1 a
 * horizontal run has NOUT x NTask partitions instead: partition p carries
 * requested snapshot p % NOUT and is written by task p / NOUT alone, which
 * partition_task() reports so the file and master names carry it. Every other
 * partition (any vertical one, and every horizontal one of a serial run) has
 * no task component and partition_task() returns -1.
 */
struct OutputPartitionSource {
  /** Number of output partitions this run produces. */
  int (*num_partitions)(void);
  /** Output id (used in output file names) for a given partition index. */
  int (*partition_output_id)(int partition);
  /** Whether a given partition's input is present and should be linked. */
  int (*partition_exists)(int partition);
  /** Requested output snapshots carried by a given partition index. */
  struct OutputSnapshotSelection (*partition_snapshots)(int partition);
  /** Task that writes a given partition, or -1 for a partition with no task component. */
  int (*partition_task)(int partition);
  /** Optional run-scoped lifecycle hooks; NULL if the source keeps no state. */
  void (*prepare_run)(void);
  void (*teardown_run)(void);
  /** Resolved reader-format name recorded in output provenance. */
  const char *format_name;
};

/**
 * @brief   Resolve this run's output partition source from the active processing order.
 *
 * Defined beside the driver dispatch in src/core/vertical_driver.c.
 */
struct OutputPartitionSource get_output_partition_source(void);

/**
 * @brief Converts internal halo structure to output format
 *
 * This function transforms the internal halo representation (struct Halo)
 * to the output format (struct HaloOutput). It includes auto-generated code to
 * copy or convert all property values from the internal representation.
 *
 * This function is format-agnostic and used by both binary and HDF5 output
 * writers, ensuring consistent halo conversion across all output formats.
 *
 * @param   view      Input view over the raw halos this record was built from
 * @param   g         Pointer to the internal halo tracking structure (const)
 * @param   o         Pointer to the output halo structure to be filled
 *
 * @note Includes auto-generated code from copy_to_output.inc
 */
void prepare_halo_for_output(struct HaloInputView view, const struct Halo *g, struct HaloOutput *o);

#endif /* #ifndef IO_SAVE_UTIL_H */
