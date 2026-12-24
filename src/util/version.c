/**
 * @file    version.c
 * @brief   Implementation of Mimic version tracking functionality
 *
 * This file implements the functions for gathering version information and
 * creating a metadata file in the output directory. This helps with
 * reproducibility by ensuring that output data can always be traced back
 * to the exact code version that produced it.
 */

#include <pwd.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <sys/utsname.h>
#include <time.h>
#include <unistd.h>

#include <yaml.h>
#ifdef HDF5
#include <hdf5.h>
#endif
#ifdef MPI
#include <mpi.h>
#endif

#include "config.h"
#include "git_version.h"
#include "globals.h"
#include "types.h"
#include "error.h"
#include "io.h"
#include "version.h"

/* No version number is defined for Mimic */

#define MAX_CMD_LENGTH 1024
#define MAX_OUTPUT_LENGTH 512

/**
 * @brief   Gets the current date and time as a formatted string
 *
 * @param   buffer    Output buffer to store the date string
 * @param   size      Size of the buffer
 *
 * The date is the current UTC time, formatted as YYYY-MM-DDThh:mm:ssZ (ISO 8601 format)
 */
static void get_current_datetime(char *buffer, size_t size) {
  time_t now;
  struct tm tm_info;

  time(&now);
  if (gmtime_r(&now, &tm_info) == NULL) {
    ERROR_LOG("Failed to convert the current time to UTC");
    snprintf(buffer, size, "%s", "unknown");
    return;
  }

  strftime(buffer, size, "%Y-%m-%dT%H:%M:%SZ", &tm_info);
}

/**
 * @brief   Executes a command and captures its output
 *
 * @param   command   The command to execute
 * @param   output    Buffer to store the command output
 * @param   size      Size of the output buffer
 * @return  0 on success, non-zero on error
 */
static int execute_command(const char *command, char *output, size_t size) {
  FILE *fp;

  fp = popen(command, "r");
  if (fp == NULL) {
    ERROR_LOG("Failed to execute command: %s", command);
    return 1;
  }

  if (fgets(output, size, fp) == NULL) {
    pclose(fp);
    return 1;
  }

  size_t len = strlen(output);
  if (len > 0 && output[len - 1] == '\n') {
    output[len - 1] = '\0';
  }

  pclose(fp);
  return 0;
}

/**
 * @brief   Gets compiler information
 *
 * Records "clang " followed by the compiler's own version string (`__clang_version__`, which
 * distinguishes vendor builds) under Clang, "gcc X.Y.Z" under GCC, and "unknown" otherwise. Clang
 * defines `__GNUC__` for compatibility, so `__clang__` is tested first. The result is truncated to
 * the buffer.
 *
 * @param   compiler_buffer  Buffer to store compiler information
 * @param   size             Size of the buffer
 */
static void get_compiler_info(char *compiler_buffer, size_t size) {
#if defined(__clang__)
  snprintf(compiler_buffer, size, "clang %s", __clang_version__);
#elif defined(__GNUC__)
  snprintf(compiler_buffer, size, "gcc %d.%d.%d", __GNUC__, __GNUC_MINOR__, __GNUC_PATCHLEVEL__);
#else
  snprintf(compiler_buffer, size, "%s", "unknown");
#endif
}

/**
 * @brief   Copies a string into a fixed buffer, truncating if necessary
 *
 * @param   dst       Destination buffer
 * @param   dst_size  Size of the destination buffer
 * @param   src       Source string
 */
static void copy_truncated(char *dst, size_t dst_size, const char *src) {
  size_t len = strlen(src);
  if (len >= dst_size)
    len = dst_size - 1;
  memcpy(dst, src, len);
  dst[len] = '\0';
}

/**
 * @brief   Gets detailed system information including OS version
 *
 * @param   system_buffer   Buffer to store system information
 * @param   size            Size of the buffer
 * @return  0 on success, non-zero on error
 */
static int get_system_info(char *system_buffer, size_t size) {
  struct utsname system_info;
  char os_version[MAX_OUTPUT_LENGTH] = "";

  if (uname(&system_info) != 0) {
    ERROR_LOG("Failed to get system information");
    snprintf(system_buffer, size, "%s", "unknown");
    return 1;
  }

  /* Get more detailed OS version information */
  if (strcmp(system_info.sysname, "Darwin") == 0) {
    /* For macOS, use sw_vers command to get precise version */
    if (execute_command("sw_vers -productVersion 2>/dev/null", os_version, sizeof(os_version)) ==
        0) {
      snprintf(system_buffer, size, "macOS %s %s", os_version, system_info.machine);
    } else {
      /* Fallback to basic information */
      snprintf(system_buffer, size, "macOS %s %s", system_info.release, system_info.machine);
    }
  } else if (strcmp(system_info.sysname, "Linux") == 0) {
    /* For Linux, try to get distribution information */
    FILE *os_release = fopen("/etc/os-release", "r");
    if (os_release) {
      char line[256];
      char distro_name[128] = "";
      char distro_version[128] = "";

      while (fgets(line, sizeof(line), os_release)) {
        if (strncmp(line, "NAME=", 5) == 0) {
          char *value = line + 5;
          if (value[0] == '"') {
            value++;
            char *end = strchr(value, '"');
            if (end)
              *end = '\0';
          }
          copy_truncated(distro_name, sizeof(distro_name), value);
          char *nl = strchr(distro_name, '\n');
          if (nl)
            *nl = '\0';
        } else if (strncmp(line, "VERSION_ID=", 11) == 0) {
          char *value = line + 11;
          if (value[0] == '"') {
            value++;
            char *end = strchr(value, '"');
            if (end)
              *end = '\0';
          }
          copy_truncated(distro_version, sizeof(distro_version), value);
          char *nl = strchr(distro_version, '\n');
          if (nl)
            *nl = '\0';
        }
      }
      fclose(os_release);

      if (distro_name[0] && distro_version[0]) {
        snprintf(system_buffer, size, "%s %s %s %s", system_info.sysname, distro_name,
                 distro_version, system_info.machine);
      } else {
        snprintf(system_buffer, size, "%s %s %s", system_info.sysname, system_info.release,
                 system_info.machine);
      }
    } else {
      /* Fallback to basic information */
      snprintf(system_buffer, size, "%s %s %s", system_info.sysname, system_info.release,
               system_info.machine);
    }
  } else {
    /* For other OSes, use the standard uname information */
    snprintf(system_buffer, size, "%s %s %s", system_info.sysname, system_info.release,
             system_info.machine);
  }

  return 0;
}

/**
 * @brief   Gets the current username
 *
 * @param   user_buffer     Buffer to store the username
 * @param   size            Size of the buffer
 * @return  0 on success, non-zero on error
 */
static int get_username(char *user_buffer, size_t size) {
  uid_t uid = geteuid();
  struct passwd *pw = getpwuid(uid);

  if (pw == NULL) {
    ERROR_LOG("Failed to get username");
    snprintf(user_buffer, size, "%s", "unknown");
    return 1;
  }

  snprintf(user_buffer, size, "%s", pw->pw_name);
  return 0;
}

/**
 * @brief   Gets the run-time version of HDF5, the library the executable actually loaded
 *
 * @param   buffer  Buffer to store the version string (for example "1.14.6")
 * @param   size    Size of the buffer
 * @return  1 when HDF5 is available, 0 when this build has no HDF5 support or the query fails
 */
static int get_hdf5_version(char *buffer, size_t size) {
#ifdef HDF5
  unsigned major, minor, release;
  if (H5get_libversion(&major, &minor, &release) < 0) {
    return 0;
  }
  snprintf(buffer, size, "%u.%u.%u", major, minor, release);
  return 1;
#else
  (void)buffer;
  (void)size;
  return 0;
#endif
}

/**
 * @brief   Gets the run-time MPI library version, first line only, with surrounding blanks removed
 *
 * @param   buffer  Buffer to store the version string (for example "Open MPI v5.0.10, ...")
 * @param   size    Size of the buffer
 * @return  1 when MPI is available, 0 when this build has no MPI support or the query fails
 *
 * MPI_Get_library_version is legal outside MPI_Init and MPI_Finalize (MPI-3.0) and may return
 * several lines; only the first is kept.
 */
static int get_mpi_version(char *buffer, size_t size) {
#ifdef MPI
  char version[MPI_MAX_LIBRARY_VERSION_STRING];
  int length = 0;
  if (MPI_Get_library_version(version, &length) != MPI_SUCCESS) {
    return 0;
  }
  char *line = version;
  while (*line == ' ' || *line == '\t' || *line == '\n' || *line == '\r') {
    line++;
  }
  size_t len = strcspn(line, "\r\n");
  while (len > 0 && (line[len - 1] == ' ' || line[len - 1] == '\t')) {
    len--;
  }
  if (len >= size) {
    len = size - 1;
  }
  memcpy(buffer, line, len);
  buffer[len] = '\0';
  return 1;
#else
  (void)buffer;
  (void)size;
  return 0;
#endif
}

/**
 * @brief   Writes a string as a quoted, escaped JSON string
 *
 * @param   file   Output file
 * @param   text   The string to write
 *
 * Escapes the quote and backslash characters and every control character, which is all JSON
 * requires of a string.
 */
static void write_json_string(FILE *file, const char *text) {
  fputc('"', file);
  for (const unsigned char *c = (const unsigned char *)text; *c != '\0'; c++) {
    if (*c == '"' || *c == '\\') {
      fprintf(file, "\\%c", *c);
    } else if (*c < 0x20) {
      fprintf(file, "\\u%04x", *c);
    } else {
      fputc(*c, file);
    }
  }
  fputc('"', file);
}

/**
 * @brief   Writes the build identity as one JSON object on a single line
 *
 * @param   file        Output stream
 * @param   model       The model the executable was compiled for (`MIMIC_COMPILED_MODEL`)
 * @param   simulation  The simulation it was compiled for (`MIMIC_COMPILED_SIMULATION`)
 * @return  0 when everything was written and flushed, non-zero when the stream reported an error
 *
 * The caller passes the model and simulation because they are macros only the core executable is
 * compiled with; this file is also compiled without them (the distributed-identity test). The rest
 * comes from git_version.h, the build-time values the HDF5 `Version` group records.
 * version_info.json records the same version and commit, and its build_date is the compiler's
 * __DATE__ instead. Reads no run file.
 */
int print_build_info(FILE *file, const char *model, const char *simulation) {
  fputs("{\"model\": ", file);
  write_json_string(file, model);
  fputs(", \"simulation\": ", file);
  write_json_string(file, simulation);
  fputs(", \"version\": ", file);
  write_json_string(file, GIT_VERSION);
  fputs(", \"git_commit\": ", file);
  write_json_string(file, GIT_COMMIT);
  fputs(", \"build_date\": ", file);
  write_json_string(file, BUILD_DATE);
  fputs("}\n", file);
  return (fflush(file) != 0 || ferror(file)) ? 1 : 0;
}

/**
 * @brief   Writes the `libraries` object: the run-time versions of the libraries Mimic links
 *
 * @param   file  Output file, positioned inside the top-level JSON object
 *
 * libyaml is always linked. HDF5 and MPI are optional and written as null when this build has no
 * support for them.
 */
static void write_libraries(FILE *file) {
  char hdf5[MAX_OUTPUT_LENGTH];
  char mpi[MAX_OUTPUT_LENGTH];

  /* libyaml's run-time version string, owned by the library */
  fprintf(file, "  \"libraries\": {\n    \"libyaml\": ");
  write_json_string(file, yaml_get_version_string());
  fprintf(file, ",\n    \"hdf5\": ");
  if (get_hdf5_version(hdf5, sizeof(hdf5))) {
    write_json_string(file, hdf5);
  } else {
    fputs("null", file);
  }
  fprintf(file, ",\n    \"mpi\": ");
  if (get_mpi_version(mpi, sizeof(mpi))) {
    write_json_string(file, mpi);
  } else {
    fputs("null", file);
  }
  fprintf(file, "\n  },\n");
}

/**
 * @brief   Calculates an MD5 checksum of a file's contents
 *
 * @param   filepath       Path to the file
 * @param   digest_buffer  Buffer to store the MD5 checksum string
 * @param   size           Size of the buffer
 * @return  0 on success, non-zero on error
 */
static int calculate_file_md5_checksum(const char *filepath, char *digest_buffer, size_t size) {
  char command[MAX_CMD_LENGTH];

  /* Use md5 on macOS, md5sum on Linux systems */
#ifdef __APPLE__
  snprintf(command, MAX_CMD_LENGTH, "md5 -q \"%s\" 2>/dev/null", filepath);
#else
  snprintf(command, MAX_CMD_LENGTH, "md5sum \"%s\" 2>/dev/null | awk '{print $1}'", filepath);
#endif

  if (execute_command(command, digest_buffer, size) != 0) {
    ERROR_LOG("Failed to calculate digest for file: %s", filepath);
    snprintf(digest_buffer, size, "%s", "unavailable");
    return 1;
  }

  return 0;
}

/**
 * @brief   Creates a version metadata file in the specified output directory
 *
 * @param   output_dir         Path to the output directory
 * @param   parameter_file     Path to the parameter file used for this run
 *
 * This function creates a JSON metadata file in the output directory
 * containing information about the Mimic version, build environment,
 * git commit details, runtime parameters, the compiler and the run-time versions of the
 * libraries Mimic links (libyaml, and HDF5 and MPI when built with them), and system information.
 *
 * If git information cannot be retrieved, those fields will be marked
 * as unavailable in the output.
 *
 * @return  0 on success, non-zero on error
 */
int create_version_metadata(const char *output_dir, const char *parameter_file) {
  char metadata_dir[MAX_STRING_LEN + 15];  /* +15 for "/metadata" and null terminator */
  char metadata_path[MAX_STRING_LEN + 50]; /* Extra space for the complete file path */
  FILE *metadata_file;

  char current_time[64];
  char compiler_info[MAX_OUTPUT_LENGTH];
  char system_info[MAX_OUTPUT_LENGTH];
  char username[MAX_OUTPUT_LENGTH];
  char parameter_digest[MAX_OUTPUT_LENGTH];

  get_current_datetime(current_time, sizeof(current_time));
  get_compiler_info(compiler_info, sizeof(compiler_info));
  get_system_info(system_info, sizeof(system_info));
  get_username(username, sizeof(username));
  calculate_file_md5_checksum(parameter_file, parameter_digest, sizeof(parameter_digest));

  snprintf(metadata_dir, sizeof(metadata_dir), "%s/metadata", output_dir);
  if (ensure_directory_exists(metadata_dir) != 0) {
    ERROR_LOG("Failed to create metadata directory: %s", metadata_dir);
    return 1;
  }

  snprintf(metadata_path, sizeof(metadata_path), "%s/version_info.json", metadata_dir);
  metadata_file = fopen(metadata_path, "w");

  if (metadata_file == NULL) {
    ERROR_LOG("Failed to create metadata file: %s", metadata_path);
    return 1;
  }

  /* Write metadata in JSON format. Git identity comes from the build-time
   * git_version.h header, so it always describes the compiled executable
   * (a runtime `git` query would describe the current working directory). */
  fprintf(metadata_file, "{\n");
  fprintf(metadata_file, "  \"version\": \"%s\",\n", GIT_VERSION);
  fprintf(metadata_file, "  \"git_commit\": \"%s\",\n", GIT_COMMIT);
  fprintf(metadata_file, "  \"git_branch\": \"%s\",\n", GIT_BRANCH);
  fprintf(metadata_file, "  \"build_date\": \"%s\",\n", __DATE__);
  fprintf(metadata_file, "  \"run_date\": \"%s\",\n", current_time);
  fprintf(metadata_file, "  \"parameters\": {\n");
  fprintf(metadata_file, "    \"file_path\": \"%s\",\n", parameter_file);
  fprintf(metadata_file, "    \"parameter_md5_checksum\": \"%s\"\n", parameter_digest);
  fprintf(metadata_file, "  },\n");
  fprintf(metadata_file, "  \"compiler\": \"%s\",\n", compiler_info);
  write_libraries(metadata_file);
  fprintf(metadata_file, "  \"system\": \"%s\",\n", system_info);
  fprintf(metadata_file, "  \"user\": \"%s\"\n", username);
  fprintf(metadata_file, "}\n");

  fclose(metadata_file);

  VERBOSE_LOG("Version metadata saved to %s", metadata_path);
  return 0;
}
