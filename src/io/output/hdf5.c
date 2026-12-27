/**
 * @file    output/hdf5.c
 * @brief   Functions for saving halo data to HDF5 output files
 *
 * Owns the HDF5 output lifecycle: property table layout, file/group/dataset
 * creation, per-chunk galaxy writes, run metadata attributes, and master-file
 * linking. Field schema is driven by generated hdf5_field_definitions.inc.
 *
 * Key functions:
 * - calc_hdf5_props(): field table setup from generated metadata
 * - prep_hdf5_file(): per-filenr file/group/table creation
 * - reopen_hdf5_output_file(): reopen an existing per-filenr file to append to it
 * - save_halos_hdf5() / flush_hdf5_buffers(): cross-tree write buffer
 * - write_hdf5_attrs(): per-snapshot count attributes and per-tree dataset
 * - write_master_file(): run-level master file with external links
 */

#include <hdf5.h>
#include <hdf5_hl.h>
#include <limits.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#include "proto.h"
#include "output/hdf5.h"
#include "output/util.h"
#include "error.h"
#include "module_system/output_helpers.h"
#include "module_registry.h" /* For PhaseModuleConfig */
#include "vertical/reader.h" /* enum InputProcessingOrder (MimicConfig.ProcessingOrder) */

#include "hdf5_internal.h"

/* HDF5 array types of the per-snapshot galaxy properties, one per base type in use (float,
 * double). The generated hdf5_field_definitions.inc creates and stores them in
 * calc_hdf5_props(); every output file's tables are made from the stored field types after
 * it returns, so free_hdf5_ids() closes them at output teardown. Empty in a build that declares
 * no per-snapshot property. */
#define HDF5_SNAPSHOT_ARRAY_TID_CAPACITY 2
static hid_t hdf5_snapshot_array_tids[HDF5_SNAPSHOT_ARRAY_TID_CAPACITY];
static int hdf5_snapshot_array_tid_count = 0;

/* HDF5 array types of the three-element vector properties (the generated field definitions name
 * one for every such field). Created by calc_hdf5_props() and closed by free_hdf5_ids(), for the
 * same reason as the per-snapshot array types; negative while none is open. */
static hid_t array3f_tid = -1;
static hid_t array3i_tid = -1;

/* Records per Galaxies chunk: at most HDF5_CHUNK_MAX_RECORDS, and no more than fit in
 * HDF5_CHUNK_TARGET_BYTES, so a chunk of a wide record still fits HDF5's default 1 MiB
 * raw-data chunk cache, which holds the chunk a sequence of appends is filling. */
#define HDF5_CHUNK_MAX_RECORDS 1000
#define HDF5_CHUNK_TARGET_BYTES ((size_t)512 * 1024)

/* Records per snapshot in the cross-tree write buffer (see save_halos_hdf5()): at most
 * HDF5_WRITE_BUFFER_MAX_RECORDS, and no more than fit in HDF5_WRITE_BUFFER_TARGET_BYTES, which
 * bounds the buffer memory per output snapshot whatever the width of the record. */
#define HDF5_WRITE_BUFFER_MAX_RECORDS 8192
#define HDF5_WRITE_BUFFER_TARGET_BYTES ((size_t)4 * 1024 * 1024)

/** @brief max(1, min(max_records, target_bytes / record_bytes)) for a record_bytes > 0 */
static size_t records_within(size_t max_records, size_t target_bytes, size_t record_bytes) {
  const size_t fit = target_bytes / record_bytes;
  if (fit < 1) {
    return 1;
  }
  return fit < max_records ? fit : max_records;
}

size_t hdf5_chunk_records(size_t record_bytes) {
  return records_within(HDF5_CHUNK_MAX_RECORDS, HDF5_CHUNK_TARGET_BYTES, record_bytes);
}

size_t hdf5_write_buffer_records(size_t record_bytes) {
  return records_within(HDF5_WRITE_BUFFER_MAX_RECORDS, HDF5_WRITE_BUFFER_TARGET_BYTES,
                        record_bytes);
}

/**
 * @brief   Set up the HDF5 table structure (field names, types, offsets) from generated metadata.
 *
 * Driven by hdf5_field_count.inc (sets HDF5_n_props) and hdf5_field_definitions.inc
 * (populates HDF5_dst_offsets/sizes/field_names/field_types, and creates the HDF5 array
 * types of any per-snapshot galaxy properties). Called once per run before any file is
 * opened.
 */
void calc_hdf5_props(void) {
  struct HaloOutput galout;

  HDF5_dst_size = sizeof(struct HaloOutput);

  array3f_tid = H5Tarray_create(H5T_NATIVE_FLOAT, 1, (hsize_t[]){3});
  array3i_tid = H5Tarray_create(H5T_NATIVE_INT, 1, (hsize_t[]){3});
  if (array3f_tid < 0 || array3i_tid < 0) {
    FATAL_ERROR("Failed to create the HDF5 array types of three-element vector properties");
  }

/* AUTO-GENERATED: Set property count and allocate arrays */
#include "../../include/generated/hdf5_field_count.inc"

  HDF5_dst_offsets = mymalloc_cat(sizeof(size_t) * HDF5_n_props, MEM_IO);
  HDF5_dst_sizes = mymalloc_cat(sizeof(size_t) * HDF5_n_props, MEM_IO);
  HDF5_field_names = mymalloc_cat(sizeof(const char *) * HDF5_n_props, MEM_IO);
  HDF5_field_types = mymalloc_cat(sizeof(hid_t) * HDF5_n_props, MEM_IO);

#include "../../include/generated/hdf5_field_definitions.inc"

  if (i != HDF5_n_props) {
    FATAL_ERROR("HDF5 property count mismatch. Expected %d properties but "
                "processed %d properties",
                HDF5_n_props, i);
  }
}

/**
 * @brief   Create a new HDF5 output file with one table per selected snapshot.
 * @param   fname       Path to the output file.
 * @param   selection   Requested output snapshots this file carries.
 *
 * Creates the file, one Snap{NNN} group per selection entry, and an empty
 * HDF5 table ("Galaxies") in each group, chunked in hdf5_chunk_records() records;
 * compression is controlled at runtime via MimicConfig.HDF5CompressionLevel (0 = off).
 */
void prep_hdf5_file(char *fname, struct OutputSnapshotSelection selection) {
  const hsize_t chunk_size = (hsize_t)hdf5_chunk_records(sizeof(struct HaloOutput));
  int *fill_data = NULL;
  hid_t file_id, snap_group_id;
  char target_group[100];
  hid_t status;
  int i_snap;

  DEBUG_LOG("Creating new HDF5 file '%s'", fname);
  file_id = H5Fcreate(fname, H5F_ACC_TRUNC, H5P_DEFAULT, H5P_DEFAULT);
  if (file_id < 0) {
    FATAL_ERROR("Failed to create HDF5 file '%s'", fname);
  }

  for (int idx = 0; idx < selection.count; idx++) {
    i_snap = selection.indices[idx];
    sprintf(target_group, "Snap%03d", MimicConfig.ListOutputSnaps[i_snap]);
    snap_group_id = H5Gcreate(file_id, target_group, H5P_DEFAULT, H5P_DEFAULT, H5P_DEFAULT);
    if (snap_group_id < 0) {
      FATAL_ERROR("Failed to create group '%s' in HDF5 file '%s'", target_group, fname);
    }

    // Make the table. Compression (gzip) is off by default and enabled at
    // runtime via --compress; it trades CPU for disk and changes only the
    // on-disk byte layout, not the stored values.
    status = H5TBmake_table("halo Table", snap_group_id, "Galaxies", HDF5_n_props, 0, HDF5_dst_size,
                            HDF5_field_names, HDF5_dst_offsets, HDF5_field_types, chunk_size,
                            fill_data, MimicConfig.HDF5CompressionLevel, NULL);
    if (status < 0) {
      FATAL_ERROR("Failed to create HDF5 table for snapshot %d in file '%s'",
                  MimicConfig.ListOutputSnaps[i_snap], fname);
    }

    H5Gclose(snap_group_id);
  }

  status = H5Fclose(file_id);
  if (status < 0) {
    FATAL_ERROR("Failed to close HDF5 file '%s'", fname);
  }
}

/**
 * @brief   Create this filenr's HDF5 output file and leave it open for writing
 *
 * Creates the per-filenr file with one table per selected snapshot
 * (prep_hdf5_file), then reopens it, stores the handle in
 * HDF5_current_file_id so subsequent batch writes are cheap, and writes the
 * per-file RunProperties metadata immediately: this is the only site that
 * creates a file and writes its per-file metadata, so "per-file metadata" is a
 * property of creating a file rather than of a snapshot index
 * (reopen_hdf5_output_file() assigns HDF5_current_file_id for a later visit
 * without writing any). The handle is closed by the driver after the filenr is
 * finalized.
 *
 * @p task is the partition's task component, as the driver reads it from
 * OutputPartitionSource.partition_task (-1 for a partition with none); the
 * file is named with it, which is the name the master file links to.
 */
void open_hdf5_output_file(int filenr, int task, struct OutputSnapshotSelection selection) {
  char buf[3 * MAX_STRING_LEN + 40];

  output_path_hdf5(buf, sizeof(buf), filenr, task);
  prep_hdf5_file(buf, selection);

  HDF5_current_file_id = H5Fopen(buf, H5F_ACC_RDWR, H5P_DEFAULT);
  if (HDF5_current_file_id < 0) {
    FATAL_ERROR("Failed to open HDF5 file '%s' for writing", buf);
  }
  DEBUG_LOG("HDF5 file '%s' opened with ID %lld", buf, (long long)HDF5_current_file_id);

  write_perfile_metadata(HDF5_current_file_id);
}

/**
 * @brief   Reopen this filenr's existing HDF5 output file read-write to append to it
 *
 * The later-visit counterpart of open_hdf5_output_file() for a partition that
 * receives its rows in several visits (the horizontal driver's chunked sweep):
 * the file was created, with its empty tables and per-file RunProperties, by
 * open_hdf5_output_file() on the first visit and closed after it, so this only
 * reopens it into HDF5_current_file_id, and the next save_halos_hdf5() /
 * flush_hdf5_buffers() appends after the rows already in each table. It creates
 * nothing and writes no metadata and no attribute: per-file metadata belongs to
 * the file's creation, and the TotHalosPerSnap stamp to the driver's last visit
 * (write_hdf5_attrs()). The handle is closed by the driver, as after an open.
 *
 * @p task is the partition's task component (-1 for none), so the path is the
 * one open_hdf5_output_file() created.
 */
void reopen_hdf5_output_file(int filenr, int task) {
  char buf[3 * MAX_STRING_LEN + 40];

  output_path_hdf5(buf, sizeof(buf), filenr, task);

  HDF5_current_file_id = H5Fopen(buf, H5F_ACC_RDWR, H5P_DEFAULT);
  if (HDF5_current_file_id < 0) {
    FATAL_ERROR("Failed to reopen HDF5 file '%s' to append to it", buf);
  }
  DEBUG_LOG("HDF5 file '%s' reopened with ID %lld", buf, (long long)HDF5_current_file_id);
}

/**
 * @brief   Append a batch of halos to the open HDF5 file.
 * @param   halo_batch   Prepared HaloOutput records to append.
 * @param   num_halos    Number of records in the batch.
 * @param   n            Snapshot index into ListOutputSnaps.
 * @param   filenr       File number (for error messages).
 */
void write_hdf5_halo_batch(struct HaloOutput *halo_batch, int num_halos, int n, int filenr) {

  herr_t status;
  hid_t group_id;
  char target_group[100];

  if (HDF5_current_file_id < 0) {
    FATAL_ERROR("HDF5 file not open for writing (file_id = %lld)", (long long)HDF5_current_file_id);
  }

  if (num_halos <= 0)
    return;

  sprintf(target_group, "Snap%03d", MimicConfig.ListOutputSnaps[n]);
  group_id = H5Gopen(HDF5_current_file_id, target_group, H5P_DEFAULT);
  if (group_id < 0) {
    FATAL_ERROR("Failed to open HDF5 group '%s' for snapshot %d (filenr %d)", target_group,
                MimicConfig.ListOutputSnaps[n], filenr);
  }

  status = H5TBappend_records(group_id, "Galaxies", num_halos, HDF5_dst_size, HDF5_dst_offsets,
                              HDF5_dst_sizes, halo_batch);
  if (status < 0) {
    FATAL_ERROR("Failed to append %d halo records to HDF5 file for snapshot %d "
                "(filenr %d)",
                num_halos, MimicConfig.ListOutputSnaps[n], filenr);
  }

  H5Gclose(group_id); /* file handle stays open; closed by the driver after filenr is finalized */
}

/**
 * @brief   Write per-snapshot count attributes and the per-tree halo count dataset.
 * @param   n        Snapshot index into ListOutputSnaps.
 * @param   filenr   File number (for error messages).
 *
 * Writes TotHalosPerSnap[n] as a scalar attribute on Snap{NNN}/Galaxies.
 * Vertical runs additionally write Ntrees and the
 * TreeHalosPerSnap[0..Ntrees-1] dataset; horizontal runs have no tree
 * structure, so both are omitted entirely (absent, not zero/empty) rather
 * than reading the vertical-only InputHalosPerSnap. Per-file RunProperties
 * metadata is written once, at file open (open_hdf5_output_file()), not here.
 */
void write_hdf5_attrs(int n, int filenr) {

  herr_t status;
  hid_t dataset_id, attribute_id, dataspace_id, group_id;
  hsize_t dims;
  char target_group[100];
  const int horizontal_run =
      (enum InputProcessingOrder)MimicConfig.ProcessingOrder == INPUT_PROCESSING_ORDER_HORIZONTAL;

  if (HDF5_current_file_id < 0) {
    FATAL_ERROR("HDF5 file not open for writing attributes (file_id = %lld)",
                (long long)HDF5_current_file_id);
  }

  sprintf(target_group, "Snap%03d", MimicConfig.ListOutputSnaps[n]);
  group_id = H5Gopen(HDF5_current_file_id, target_group, H5P_DEFAULT);
  if (group_id < 0) {
    FATAL_ERROR("Failed to open HDF5 group '%s' for writing attributes (filenr %d)", target_group,
                filenr);
  }
  dataset_id = H5Dopen(group_id, "Galaxies", H5P_DEFAULT);
  if (dataset_id < 0) {
    FATAL_ERROR("Failed to open Galaxies dataset for writing attributes (filenr %d)", filenr);
  }

  dims = 1;
  dataspace_id = H5Screate_simple(1, &dims, NULL);
  if (dataspace_id < 0) {
    FATAL_ERROR("Failed to create dataspace for attributes in HDF5 file (filenr %d)", filenr);
  }

  if (!horizontal_run) {
    attribute_id =
        H5Acreate(dataset_id, "Ntrees", H5T_NATIVE_INT, dataspace_id, H5P_DEFAULT, H5P_DEFAULT);
    if (attribute_id < 0) {
      FATAL_ERROR("Failed to create Ntrees attribute in HDF5 file (filenr %d)", filenr);
    }
    status = H5Awrite(attribute_id, H5T_NATIVE_INT, &Ntrees);
    if (status < 0) {
      FATAL_ERROR("Failed to write Ntrees attribute to HDF5 file (filenr %d)", filenr);
    }
    H5Aclose(attribute_id);
  }

  attribute_id = H5Acreate(dataset_id, "TotHalosPerSnap", H5T_NATIVE_INT64, dataspace_id,
                           H5P_DEFAULT, H5P_DEFAULT);
  if (attribute_id < 0) {
    FATAL_ERROR("Failed to create TotHalosPerSnap attribute in HDF5 file (filenr %d)", filenr);
  }
  status = H5Awrite(attribute_id, H5T_NATIVE_INT64, &TotHalosPerSnap[n]);
  if (status < 0) {
    FATAL_ERROR("Failed to write TotHalosPerSnap attribute to HDF5 file (filenr %d)", filenr);
  }
  H5Aclose(attribute_id);

  H5Sclose(dataspace_id);
  H5Dclose(dataset_id);

  /* FieldMetadata is identical for every snapshot, so it is written once per
   * file under RunProperties (see write_perfile_metadata) rather than being
   * duplicated in each snapshot group. */

  if (!horizontal_run) {
    // Create an array dataset to hold the number of objects per tree and write
    // it.
    dims = Ntrees;
    if (dims <= 0) {
      FATAL_ERROR("Invalid number of trees (Ntrees=%d) in write_hdf5_attrs for "
                  "snapshot %d (filenr %d)",
                  (int)dims, MimicConfig.ListOutputSnaps[n], filenr);
    }
    dataspace_id = H5Screate_simple(1, &dims, NULL);
    if (dataspace_id < 0) {
      FATAL_ERROR("Failed to create dataspace for TreeHalosPerSnap dataset for snapshot %d "
                  "(filenr %d)",
                  MimicConfig.ListOutputSnaps[n], filenr);
    }
    dataset_id = H5Dcreate(group_id, "TreeHalosPerSnap", H5T_NATIVE_INT, dataspace_id, H5P_DEFAULT,
                           H5P_DEFAULT, H5P_DEFAULT);
    if (dataset_id < 0) {
      FATAL_ERROR("Failed to create TreeHalosPerSnap dataset for snapshot %d (filenr %d)",
                  MimicConfig.ListOutputSnaps[n], filenr);
    }

    write_description_attr(dataset_id, "Number of halos per merger tree at this snapshot");

    status =
        H5Dwrite(dataset_id, H5T_NATIVE_INT, H5S_ALL, H5S_ALL, H5P_DEFAULT, InputHalosPerSnap[n]);
    if (status < 0) {
      FATAL_ERROR("Failed to write TreeHalosPerSnap dataset for snapshot %d "
                  "(filenr %d, status=%d)",
                  MimicConfig.ListOutputSnaps[n], filenr, (int)status);
    }

    H5Sclose(dataspace_id);
    H5Dclose(dataset_id);
  }

  H5Gclose(group_id); /* file handle stays open; closed by the driver after filenr is finalized */
}

/**
 * @brief   Buffer ProcessedHalos into the cross-tree write buffers for the snapshots in the
 *          supplied selection.
 * @param   filenr      File number (for output counters).
 * @param   tree        Tree index within the partition (for output counters).
 * @param   view        Input view over the raw halos this record was built from.
 * @param   selection   Requested output snapshots this partition carries.
 *
 * Halos accumulate in hdf5_wbuf[n] and are flushed to write_hdf5_halo_batch() only
 * when a buffer fills or at end-of-file (flush_hdf5_buffers). See the cross-tree
 * buffer comment below for the performance rationale.
 */
/*
 * Cross-tree write buffer.
 *
 * One fixed-size buffer of hdf5_write_buffer_records() prepared HaloOutput
 * records per output snapshot, allocated when the snapshot's first record
 * arrives. Records accumulate across trees and flush to HDF5 only when a buffer
 * fills or at end of file (flush_hdf5_buffers). This decouples HDF5 write
 * granularity from tree boundaries and from total file size, so memory stays
 * bounded regardless of simulation scale. Appends number about
 * total_records / buffer_records per snapshot rather than one per tree and
 * snapshot, which is what makes HDF5 output as cheap as binary.
 */
static struct HaloOutput *hdf5_wbuf[ABSOLUTEMAXSNAPS] = {0};
static int hdf5_wbuf_count[ABSOLUTEMAXSNAPS] = {0};

static void flush_hdf5_buffer(int n, int filenr) {
  if (hdf5_wbuf_count[n] > 0) {
    write_hdf5_halo_batch(hdf5_wbuf[n], hdf5_wbuf_count[n], n, filenr);
    hdf5_wbuf_count[n] = 0;
  }
}

void flush_hdf5_buffers(int filenr, struct OutputSnapshotSelection selection) {
  for (int idx = 0; idx < selection.count; idx++) {
    int n = selection.indices[idx];
    flush_hdf5_buffer(n, filenr);
    if (hdf5_wbuf[n] != NULL) {
      myfree(hdf5_wbuf[n]);
      hdf5_wbuf[n] = NULL;
    }
  }
}

void save_halos_hdf5(int filenr, int tree, struct HaloInputView view,
                     struct OutputSnapshotSelection selection) {
  int64_t i;
  int n;
  const int buffer_records = (int)hdf5_write_buffer_records(sizeof(struct HaloOutput));

  for (int idx = 0; idx < selection.count; idx++) {
    n = selection.indices[idx];
    for (i = 0; i < NumProcessedHalos; i++) {
      if (ProcessedHalos[i].SnapNum != MimicConfig.ListOutputSnaps[n])
        continue;

      if (hdf5_wbuf[n] == NULL) {
        hdf5_wbuf[n] = (struct HaloOutput *)mymalloc_cat(
            (size_t)buffer_records * sizeof(struct HaloOutput), MEM_IO);
      }

      /* The on-disk compound record is the struct's layout, padding included, so a
       * record is zeroed before its fields are filled: otherwise the padding carries
       * whatever the buffer held and the file is not byte-reproducible (the binary
       * writer zero-initialises its record the same way). */
      struct HaloOutput *record = &hdf5_wbuf[n][hdf5_wbuf_count[n]];
      memset(record, 0, sizeof(*record));
      prepare_halo_for_output(view, &ProcessedHalos[i], record);
      hdf5_wbuf_count[n]++;

      output_increment_halo_counters_checked(filenr, n, MimicConfig.ListOutputSnaps[n], tree);

      if (hdf5_wbuf_count[n] == buffer_records) {
        flush_hdf5_buffer(n, filenr);
      }
    }
  }
}

void free_hdf5_ids(void) {
  for (int k = 0; k < hdf5_snapshot_array_tid_count; k++) {
    H5Tclose(hdf5_snapshot_array_tids[k]);
  }
  hdf5_snapshot_array_tid_count = 0;
  if (array3f_tid >= 0) {
    H5Tclose(array3f_tid);
    array3f_tid = -1;
  }
  if (array3i_tid >= 0) {
    H5Tclose(array3i_tid);
    array3i_tid = -1;
  }

  myfree(HDF5_field_types);
  myfree(HDF5_field_names);
  myfree(HDF5_dst_sizes);
  myfree(HDF5_dst_offsets);
}
