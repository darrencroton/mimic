#ifndef IO_OUTPUT_HDF5_INTERNAL_H
#define IO_OUTPUT_HDF5_INTERNAL_H

/**
 * @file    hdf5_internal.h
 * @brief   Shared internals of the HDF5 output writers
 *
 * Private interface between the HDF5 table writer (hdf5.c), the run-metadata
 * writers (metadata_hdf5.c), and the master-file aggregator (master_hdf5.c).
 * Not for use outside src/io/output/.
 */

#include <hdf5.h>
#include <stddef.h>

/* Attach a scalar string "description" attribute to an HDF5 object (fatal on failure) */
void write_description_attr(hid_t obj_id, const char *text);

/* Write the RunProperties group (version, modules, contracts, parameters,
 * redshifts, field schema) into a per-file output for self-containment */
void write_perfile_metadata(hid_t file_id);

/* Write the full RunProperties group (config attributes + extended metadata)
 * into the master file */
void store_run_properties(hid_t master_file_id);

/**
 * @brief   Records per chunk of a Galaxies table whose record is @p record_bytes wide
 *
 * At most 1000, no more than fit in 512 KiB (half of HDF5's default chunk cache),
 * and at least 1.
 *
 * @param   record_bytes   Width of one record in bytes (sizeof(struct HaloOutput)); > 0
 * @return  The chunk length in records
 */
size_t hdf5_chunk_records(size_t record_bytes);

/**
 * @brief   Records per output snapshot in the HDF5 writer's cross-tree buffer
 *
 * At most 8192, no more than fit in 4 MiB, and at least 1; the buffer is flushed
 * to the file each time it fills.
 *
 * @param   record_bytes   Width of one record in bytes (sizeof(struct HaloOutput)); > 0
 * @return  The buffer length in records
 */
size_t hdf5_write_buffer_records(size_t record_bytes);

#endif /* IO_OUTPUT_HDF5_INTERNAL_H */
