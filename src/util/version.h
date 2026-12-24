/**
 * @file    version.h
 * @brief   Functionality for tracking Mimic version information
 *
 * This file provides function declarations for generating and saving version
 * and runtime information to a metadata file in the Mimic output directory.
 * This helps with reproducibility by ensuring that output data can always
 * be traced back to the exact code version that produced it.
 */

#ifndef UTIL_VERSION_H
#define UTIL_VERSION_H

#include <stdio.h>

/**
 * @brief   Writes the executable's build identity to a stream as one JSON object on one line
 *
 * @param   file        Output stream
 * @param   model       The model the executable was compiled for
 * @param   simulation  The simulation the executable was compiled for
 * @return  0 when everything was written and flushed, non-zero when the stream reported an error
 *
 * Keys: `model` and `simulation` (the packages the executable was compiled for), `version` (the
 * release name, `git describe`), `git_commit` and `build_date` (ISO date). The caller supplies the
 * model and simulation (`MIMIC_COMPILED_MODEL` and `MIMIC_COMPILED_SIMULATION`) so this file needs
 * no model macros; the rest are the build-time values the HDF5 `Version` group records
 * (`version_info.json` records the same version and commit, with the compiler's date as its
 * build_date). This is what `mimic --build-info` prints, so a tool can learn the built pair
 * without a run file and without parsing a message.
 */
int print_build_info(FILE *file, const char *model, const char *simulation);

/**
 * @brief   Creates a version metadata file in the specified output directory
 *
 * @param   output_dir         Path to the output directory
 * @param   parameter_file     Path to the parameter file used for this run
 *
 * This function creates a JSON metadata file in the output directory
 * containing information about the Mimic version, build environment,
 * git commit details, runtime parameters, the compiler, the run-time versions of the libraries
 * Mimic links (libyaml, and HDF5 and MPI when built with them), and system information.
 *
 * If git information cannot be retrieved, those fields will be marked
 * as unavailable in the output.
 *
 * @return  0 on success, non-zero on error
 */
int create_version_metadata(const char *output_dir, const char *parameter_file);

#endif /* UTIL_VERSION_H */
