/**
 * @file    test_parameter_parsing.c
 * @brief   Unit tests for parameter file parsing
 *
 * Validates: Configuration file parsing and parameter validation
 *
 * This test validates that Mimic's parameter file parser correctly:
 * - Reads parameter files without errors
 * - Extracts parameter values correctly
 * - Handles comments and whitespace
 * - Handles YAML snapshot lists
 * - Populates MimicConfig structure correctly
 */

#include "../../src/core/module_registry.h"
#include "../../src/include/proto.h"
#include "../../src/include/types.h"
#include "../../src/io/horizontal/reader.h"
#include "../../src/io/vertical/reader.h"
#include "../../src/util/error.h"
#include "../../src/util/memory.h"
#include "../framework/test_framework.h"

#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

/* Test statistics (required for TEST_RUN macro) */
static int passed = 0;
static int failed = 0;
static const char *TestExecutablePath = NULL;

/* Shared core-test fixtures (config reset, registration, generated run file path) */
#include "../framework/core_test_fixtures.h"

/**
 * @brief   Setup function for test initialization
 *
 * Initializes memory system and error handling with warning level, and
 * installs the CLI's OverwriteOutputFiles default (see
 * install_overwrite_output_default_for_test() in core_test_fixtures.h).
 */
static void setup_test(void) {
  init_memory_system(0);
  initialize_error_handling(LOG_LEVEL_WARNING, NULL);
  install_overwrite_output_default_for_test();
}

static void install_output_chunking_defaults_for_test(void) {
  MimicConfig.TargetFileSize = MIMIC_DEFAULT_TARGET_FILE_SIZE;
  MimicConfig.ForestsPerFile = MIMIC_DEFAULT_FORESTS_PER_FILE;
}

/**
 * @brief   Teardown function for test cleanup
 *
 * Checks for memory leaks after test execution.
 */
static void teardown_test(void) { check_memory_leaks(); }

static int is_input_section_header(const char *line) {
  const char *cursor = line;
  while (*cursor == ' ' || *cursor == '\t') {
    cursor++;
  }
  if (strncmp(cursor, "input:", strlen("input:")) != 0) {
    return 0;
  }
  cursor += strlen("input:");
  while (*cursor == ' ' || *cursor == '\t' || *cursor == '\r' || *cursor == '\n') {
    cursor++;
  }
  return *cursor == '\0';
}

static int is_output_section_header(const char *line) {
  const char *cursor = line;
  while (*cursor == ' ' || *cursor == '\t') {
    cursor++;
  }
  if (strncmp(cursor, "output:", strlen("output:")) != 0) {
    return 0;
  }
  cursor += strlen("output:");
  while (*cursor == ' ' || *cursor == '\t' || *cursor == '\r' || *cursor == '\n') {
    cursor++;
  }
  return *cursor == '\0';
}

/**
 * @brief   Write a fixture that injects extra content immediately under the modules: header.
 *
 * Copies the canonical test YAML line-by-line; after the bare "modules:" header,
 * appends extra_content (caller must include newlines and correct YAML indentation).
 * Used to produce fixtures with explicit null/tilde phase values without duplicating the
 * full config.
 */
static int write_null_phase_fixture(char *path, size_t path_size, const char *label,
                                    const char *extra_content) {
  FILE *src;
  FILE *dst;
  char line[1024];
  int injected = 0;

  if (mkdir("archive", 0777) != 0 && errno != EEXIST) {
    return -1;
  }
  if (mkdir("archive/test-fixtures", 0777) != 0 && errno != EEXIST) {
    return -1;
  }

  snprintf(path, path_size, "archive/test-fixtures/test_null_phase_%s.yaml", label);
  src = fopen(test_cosmology_param_file(), "r");
  if (src == NULL) {
    return -1;
  }
  dst = fopen(path, "w");
  if (dst == NULL) {
    fclose(src);
    return -1;
  }

  while (fgets(line, sizeof(line), src) != NULL) {
    fputs(line, dst);
    if (!injected && strncmp(line, "modules:", 8) == 0 &&
        (line[8] == '\n' || line[8] == '\r' || line[8] == '\0')) {
      fputs(extra_content, dst);
      injected = 1;
    }
  }

  fclose(dst);
  fclose(src);
  return injected ? 0 : -1;
}

/**
 * @brief   Write a fixture forcing input.processing_order, with a matching reader.
 *
 * The source run file is the generated core test input, whose input section is
 * inherited from the compiled simulation package, so its tree_type declares
 * whatever order that package uses. Forcing processing_order alone would produce
 * a reader/order mismatch for any package whose declared order differs, so the
 * fixture also overrides tree_type (and, for the horizontal reader, the exact
 * tree_name the format fixes) to match the order it forces. Any inherited
 * tree_type/tree_name line is dropped rather than duplicated.
 */
static int write_input_fixture(char *path, size_t path_size, const char *label,
                               const char *processing_order, const char *extra_input);

static int write_processing_order_fixture(char *path, size_t path_size,
                                          const char *processing_order) {
  return write_input_fixture(path, path_size, processing_order, processing_order, NULL);
}

/**
 * @brief   write_processing_order_fixture() plus extra input-section lines.
 *
 * `extra_input` (NULL for none) is written verbatim right after the injected
 * reader declaration, so it must carry its own two-space indentation and
 * newline. `label` names the fixture file.
 */
static int write_input_fixture(char *path, size_t path_size, const char *label,
                               const char *processing_order, const char *extra_input) {
  FILE *src;
  FILE *dst;
  char line[1024];
  int wrote_processing_order = 0;
  const int horizontal = (strcmp(processing_order, "horizontal") == 0);

  if (mkdir("archive", 0777) != 0 && errno != EEXIST) {
    return -1;
  }
  if (mkdir("archive/test-fixtures", 0777) != 0 && errno != EEXIST) {
    return -1;
  }

  snprintf(path, path_size, "archive/test-fixtures/test_processing_order_%s.yaml", label);
  src = fopen(test_binary_param_file(), "r");
  if (src == NULL) {
    return -1;
  }
  dst = fopen(path, "w");
  if (dst == NULL) {
    fclose(src);
    return -1;
  }

  while (fgets(line, sizeof(line), src) != NULL) {
    const char *cursor = line;
    while (*cursor == ' ' || *cursor == '\t') {
      cursor++;
    }
    /* Drop any inherited reader declaration; the override below replaces it. */
    if (strncmp(cursor, "tree_type:", strlen("tree_type:")) == 0 ||
        strncmp(cursor, "tree_name:", strlen("tree_name:")) == 0) {
      continue;
    }
    fputs(line, dst);
    if (!wrote_processing_order && is_input_section_header(line)) {
      fprintf(dst, "  processing_order: %s\n", processing_order);
      if (horizontal) {
        /* The horizontal format fixes this filename convention; configuration
           accepts no other value. It is data here, never a printf format. */
        fprintf(dst, "  tree_type: horizontal_hdf5\n  tree_name: %s\n", "snapshot_%03d.h5");
      } else {
        fprintf(dst, "  tree_type: lhalo_binary\n  tree_name: trees_063\n");
      }
      if (extra_input != NULL) {
        fputs(extra_input, dst);
      }
      wrote_processing_order = 1;
    }
  }
  if (!wrote_processing_order) {
    fprintf(dst, "\ninput:\n  processing_order: %s\n", processing_order);
    if (horizontal) {
      fprintf(dst, "  tree_type: horizontal_hdf5\n  tree_name: %s\n", "snapshot_%03d.h5");
    } else {
      fprintf(dst, "  tree_type: lhalo_binary\n  tree_name: trees_063\n");
    }
    if (extra_input != NULL) {
      fputs(extra_input, dst);
    }
    wrote_processing_order = 1;
  }

  fclose(dst);
  fclose(src);
  return wrote_processing_order ? 0 : -1;
}

/**
 * @brief   Rewrite a fixture so its modules: section lists one post_snapshot module.
 *
 * The module is only named, never resolved: configuration parsing and validation
 * read the phase, and module resolution happens later in module_system_init().
 * Returns 0 on success, -1 when the file has no bare "modules:" header to inject under.
 */
static int add_post_snapshot_phase(const char *path) {
  char tmp_path[MAX_STRING_LEN];
  char line[1024];
  int injected = 0;
  FILE *src;
  FILE *dst;

  snprintf(tmp_path, sizeof(tmp_path), "%s.tmp", path);
  src = fopen(path, "r");
  if (src == NULL) {
    return -1;
  }
  dst = fopen(tmp_path, "w");
  if (dst == NULL) {
    fclose(src);
    return -1;
  }
  while (fgets(line, sizeof(line), src) != NULL) {
    fputs(line, dst);
    if (!injected && strncmp(line, "modules:", 8) == 0 &&
        (line[8] == '\n' || line[8] == '\r' || line[8] == '\0')) {
      fputs("  post_snapshot:\n    - sham_match_stellar_mass: process_snapshot\n", dst);
      injected = 1;
    }
  }
  fclose(dst);
  fclose(src);
  if (!injected || rename(tmp_path, path) != 0) {
    unlink(tmp_path);
    return -1;
  }
  return 0;
}

/** @brief   Count the occurrences of @p needle in @p haystack, overlapping matches included. */
static int count_occurrences(const char *haystack, const char *needle) {
  int count = 0;
  for (const char *at = strstr(haystack, needle); at != NULL; at = strstr(at + 1, needle)) {
    count++;
  }
  return count;
}

static int write_timestep_scheme_fixture_with_label(char *path, size_t path_size, const char *label,
                                                    const char *scheme) {
  FILE *src;
  FILE *dst;
  char line[1024];

  if (mkdir("archive", 0777) != 0 && errno != EEXIST) {
    return -1;
  }
  if (mkdir("archive/test-fixtures", 0777) != 0 && errno != EEXIST) {
    return -1;
  }

  snprintf(path, path_size, "archive/test-fixtures/test_timestep_scheme_%s.yaml", label);
  src = fopen(test_cosmology_param_file(), "r");
  if (src == NULL) {
    return -1;
  }
  dst = fopen(path, "w");
  if (dst == NULL) {
    fclose(src);
    return -1;
  }

  fprintf(dst, "TimestepScheme: %s\n", scheme);
  while (fgets(line, sizeof(line), src) != NULL) {
    fputs(line, dst);
  }

  fclose(dst);
  fclose(src);
  return 0;
}

static int write_timestep_scheme_fixture(char *path, size_t path_size, const char *scheme) {
  return write_timestep_scheme_fixture_with_label(path, path_size, scheme, scheme);
}

/**
 * @brief   Whether a top-level line of a run file sets a key that `keys` also sets.
 *
 * `keys` holds full top-level YAML lines ("SubSteps: 2\n..."). An indented line, a comment
 * and a line with no colon never match.
 */
static int top_level_key_in(const char *line, const char *keys) {
  const char *colon = strchr(line, ':');
  if (line[0] == ' ' || line[0] == '\t' || line[0] == '#' || colon == NULL) {
    return 0;
  }
  const size_t key_length = (size_t)(colon - line);
  for (const char *at = keys; *at != '\0';) {
    if (strncmp(at, line, key_length + 1) == 0) {
      return 1;
    }
    const char *newline = strchr(at, '\n');
    if (newline == NULL) {
      break;
    }
    at = newline + 1;
  }
  return 0;
}

/**
 * Write a copy of the shared run file with `keys` (full top-level YAML lines) prepended.
 *
 * The shared file's own line for each prepended key (its SubSteps) is dropped, since the
 * reader refuses a key that appears twice in one mapping.
 */
static int write_substep_keys_fixture(char *path, size_t path_size, const char *label,
                                      const char *keys) {
  FILE *src;
  FILE *dst;
  char line[1024];

  if (mkdir("archive", 0777) != 0 && errno != EEXIST) {
    return -1;
  }
  if (mkdir("archive/test-fixtures", 0777) != 0 && errno != EEXIST) {
    return -1;
  }

  snprintf(path, path_size, "archive/test-fixtures/test_substep_keys_%s.yaml", label);
  src = fopen(test_cosmology_param_file(), "r");
  if (src == NULL) {
    return -1;
  }
  dst = fopen(path, "w");
  if (dst == NULL) {
    fclose(src);
    return -1;
  }

  fputs(keys, dst);
  while (fgets(line, sizeof(line), src) != NULL) {
    if (!top_level_key_in(line, keys)) {
      fputs(line, dst);
    }
  }

  fclose(dst);
  fclose(src);
  return 0;
}

/**
 * @brief   Write a copy of the shared core run file with one line replaced and text prepended.
 *
 * Copies test_cosmology_param_file(), which parses for every compiled pair. `prefix` (NULL for
 * none) is written first. The first source line that starts with `find` (NULL for none) is
 * replaced by `replacement`. Returns -1 when `find` is given and no line starts with it, so a
 * fixture never silently keeps the shared file's text.
 */
static int write_edited_run_fixture(char *path, size_t path_size, const char *label,
                                    const char *prefix, const char *find, const char *replacement) {
  char line[1024];
  int replaced = 0;

  if (mkdir("archive", 0777) != 0 && errno != EEXIST) {
    return -1;
  }
  if (mkdir("archive/test-fixtures", 0777) != 0 && errno != EEXIST) {
    return -1;
  }

  snprintf(path, path_size, "archive/test-fixtures/test_edited_run_%s.yaml", label);
  FILE *src = fopen(test_cosmology_param_file(), "r");
  if (src == NULL) {
    return -1;
  }
  FILE *dst = fopen(path, "w");
  if (dst == NULL) {
    fclose(src);
    return -1;
  }

  if (prefix != NULL) {
    fputs(prefix, dst);
  }
  while (fgets(line, sizeof(line), src) != NULL) {
    if (find != NULL && !replaced && strncmp(line, find, strlen(find)) == 0) {
      fputs(replacement, dst);
      replaced = 1;
    } else {
      fputs(line, dst);
    }
  }

  fclose(dst);
  fclose(src);
  return (find == NULL || replaced) ? 0 : -1;
}

static int write_max_dynamic_substeps_fixture(char *path, size_t path_size, const char *label,
                                              const char *value) {
  char keys[128];
  snprintf(keys, sizeof(keys), "TimestepScheme: dynamic\nMaxDynamicSubsteps: %s\n", value);
  return write_substep_keys_fixture(path, path_size, label, keys);
}

static int write_output_chunking_fixture(char *path, size_t path_size, const char *label,
                                         const char *extra_content) {
  FILE *src;
  FILE *dst;
  char line[1024];
  int injected = 0;

  if (mkdir("archive", 0777) != 0 && errno != EEXIST) {
    return -1;
  }
  if (mkdir("archive/test-fixtures", 0777) != 0 && errno != EEXIST) {
    return -1;
  }

  snprintf(path, path_size, "archive/test-fixtures/test_output_chunking_%s.yaml", label);
  src = fopen(test_cosmology_param_file(), "r");
  if (src == NULL) {
    return -1;
  }
  dst = fopen(path, "w");
  if (dst == NULL) {
    fclose(src);
    return -1;
  }

  while (fgets(line, sizeof(line), src) != NULL) {
    fputs(line, dst);
    if (!injected && is_output_section_header(line)) {
      fputs(extra_content, dst);
      injected = 1;
    }
  }

  fclose(dst);
  fclose(src);
  return injected ? 0 : -1;
}

/**
 * @brief   Copy the compiled simulation package's snapshot list path into @p path.
 *
 * Reads input.snapshot_list_file from simulations/<MIMIC_COMPILED_SIMULATION>/
 * simulation_info.yaml, the list a test build's per-snapshot properties are sized
 * from, so a run file that names it is never longer than the compiled length.
 *
 * @return  0 on success, -1 if the file cannot be read or declares no list
 */
static int compiled_snapshot_list_path(char *path, size_t path_size) {
  char info_path[MAX_STRING_LEN];
  char line[1024];
  const char *key = "snapshot_list_file:";
  int found = -1;

  snprintf(info_path, sizeof(info_path), "simulations/%s/simulation_info.yaml",
           MIMIC_COMPILED_SIMULATION);
  FILE *fp = fopen(info_path, "r");
  if (fp == NULL) {
    return -1;
  }
  while (found != 0 && fgets(line, sizeof(line), fp) != NULL) {
    const char *cursor = line;
    while (*cursor == ' ' || *cursor == '\t') {
      cursor++;
    }
    if (strncmp(cursor, key, strlen(key)) != 0) {
      continue;
    }
    cursor += strlen(key);
    while (*cursor == ' ' || *cursor == '\t') {
      cursor++;
    }
    size_t len = strcspn(cursor, " \t\r\n#");
    if (len > 0 && len < path_size) {
      snprintf(path, path_size, "%.*s", (int)len, cursor);
      found = 0;
    }
  }
  fclose(fp);
  return found;
}

/**
 * @brief   Write a fixture that splices a fixed simulation config into the run file.
 *
 * The substituted simulation config points at the compiled package's own
 * snapshot list (compiled_snapshot_list_path()), since a test build refuses at
 * start-up a list longer than its per-snapshot properties; its other input keys
 * are fixed mini-millennium values, which this test does not read. The source
 * run file is the generated core test input, whose output.snapshot_list is
 * inherited from the selected package's own a_list count. The copy drops the
 * inherited snapshot_list and writes [0], which is within range for any
 * non-empty list; it also drops any inherited tree_type/tree_name (the run file
 * does not carry these today, since they come from the simulation config being
 * replaced, but dropping them keeps the fixture self-consistent if that ever
 * changes).
 *
 * output.target_file_size_mb is set to 5000 MB rather than 4096 MB so the
 * "simulation default" case is distinguishable from MIMIC_DEFAULT_TARGET_FILE_SIZE
 * (also 4096 MB) — the assertion must be able to detect a sim-config value that
 * failed to apply, not just one that coincides with the fallback.
 */
static int write_simulation_output_fixture(char *run_path, size_t run_path_size, const char *label,
                                           int include_run_override) {
  FILE *src;
  FILE *dst;
  char line[1024];
  char sim_path[MAX_STRING_LEN];
  int replaced_sim_config = 0;
  int injected_run_override = 0;
  int injected_snapshot_list = 0;
  int skipping_output_snapshot_list = 0;
  char snapshot_list_path[MAX_STRING_LEN];

  if (compiled_snapshot_list_path(snapshot_list_path, sizeof(snapshot_list_path)) != 0) {
    return -1;
  }
  if (mkdir("archive", 0777) != 0 && errno != EEXIST) {
    return -1;
  }
  if (mkdir("archive/test-fixtures", 0777) != 0 && errno != EEXIST) {
    return -1;
  }

  snprintf(sim_path, sizeof(sim_path), "archive/test-fixtures/test_simulation_output_%s.yaml",
           label);
  dst = fopen(sim_path, "w");
  if (dst == NULL) {
    return -1;
  }
  fprintf(dst,
          "input:\n"
          "  first_file: 0\n"
          "  last_file: 0\n"
          "  tree_name: trees_063\n"
          "  tree_type: lhalo_binary\n"
          "  simulation_dir: simulations/mini-millennium/snapshots\n"
          "  snapshot_list_file: %s\n"
          "\n"
          "output:\n"
          "  target_file_size_mb: 5000\n"
          "  forests_per_file: 2468\n"
          "\n"
          "simulation:\n"
          "  cosmology:\n"
          "    omega_matter: 0.25\n"
          "    omega_lambda: 0.75\n"
          "    hubble_h: 0.73\n"
          "  box_size:\n"
          "    value: 62.5\n"
          "    units: Mpc/h\n"
          "    h_convention: carried\n"
          "  particle_mass:\n"
          "    value: 0.0860657\n"
          "    units: 1e10 Msun/h\n"
          "    h_convention: carried\n",
          snapshot_list_path);
  fclose(dst);

  snprintf(run_path, run_path_size, "archive/test-fixtures/test_run_simulation_output_%s.yaml",
           label);
  src = fopen(test_cosmology_param_file(), "r");
  if (src == NULL) {
    return -1;
  }
  dst = fopen(run_path, "w");
  if (dst == NULL) {
    fclose(src);
    return -1;
  }

  while (fgets(line, sizeof(line), src) != NULL) {
    const char *cursor = line;
    while (*cursor == ' ' || *cursor == '\t') {
      cursor++;
    }

    if (skipping_output_snapshot_list) {
      if (*cursor == '-') {
        continue; /* drop an inherited snapshot_list item */
      }
      skipping_output_snapshot_list = 0;
    }

    if (strncmp(cursor, "config:", strlen("config:")) == 0) {
      fprintf(dst, "  config: %s\n", sim_path);
      replaced_sim_config = 1;
      continue;
    }
    if (strncmp(cursor, "snapshot_list:", strlen("snapshot_list:")) == 0) {
      skipping_output_snapshot_list = 1;
      continue;
    }
    if (strncmp(cursor, "tree_type:", strlen("tree_type:")) == 0 ||
        strncmp(cursor, "tree_name:", strlen("tree_name:")) == 0) {
      continue;
    }

    fputs(line, dst);

    if (!injected_snapshot_list && is_output_section_header(line)) {
      /* Snapshot 0 is in range for the compiled package's own list, whatever
         its length. */
      fputs("  snapshot_list:\n  - 0\n", dst);
      injected_snapshot_list = 1;
    }
    if (include_run_override && !injected_run_override && is_output_section_header(line)) {
      fputs("  target_file_size_mb: 8192\n"
            "  forests_per_file: 1357\n",
            dst);
      injected_run_override = 1;
    }
  }

  fclose(dst);
  fclose(src);

  if (!replaced_sim_config) {
    return -1;
  }
  if (!injected_snapshot_list) {
    return -1;
  }
  if (include_run_override && !injected_run_override) {
    return -1;
  }
  return 0;
}

static int read_parameter_file_should_fatal(const char *path) {
  fflush(NULL);

  pid_t pid = fork();
  int status;

  if (pid < 0) {
    return -1;
  }

  if (pid == 0) {
    freopen("/dev/null", "w", stdout);
    freopen("/dev/null", "w", stderr);
    execl(TestExecutablePath, TestExecutablePath, "--expect-fatal", path, (char *)NULL);
    _exit(127);
  }

  if (waitpid(pid, &status, 0) < 0) {
    return -1;
  }

  if (WIFSIGNALED(status)) {
    return -1;
  }

  if (WIFEXITED(status) && WEXITSTATUS(status) == 127) {
    return -1;
  }

  return WIFEXITED(status) && WEXITSTATUS(status) != 0;
}

/**
 * @brief   Parse `path` in a child and capture what it writes to stderr.
 * @return  1 when the child exited non-zero (a FATAL), 0 when it exited cleanly,
 *          -1 when it could not be run or crashed.
 */
static int read_parameter_file_capture_fatal(const char *path, char *output, size_t output_size) {
  int pipefd[2];
  pid_t pid;
  int status;
  size_t used = 0;
  ssize_t nread;

  fflush(NULL);

  if (pipe(pipefd) != 0) {
    return -1;
  }

  pid = fork();
  if (pid < 0) {
    close(pipefd[0]);
    close(pipefd[1]);
    return -1;
  }

  if (pid == 0) {
    close(pipefd[0]);
    freopen("/dev/null", "w", stdout);
    dup2(pipefd[1], STDERR_FILENO);
    close(pipefd[1]);
    execl(TestExecutablePath, TestExecutablePath, "--expect-fatal", path, (char *)NULL);
    _exit(127);
  }

  close(pipefd[1]);
  while (used < output_size - 1 &&
         (nread = read(pipefd[0], output + used, output_size - 1 - used)) > 0) {
    used += (size_t)nread;
  }
  output[used] = '\0';
  close(pipefd[0]);

  if (waitpid(pid, &status, 0) < 0) {
    return -1;
  }

  if (WIFSIGNALED(status) || (WIFEXITED(status) && WEXITSTATUS(status) == 127)) {
    return -1;
  }

  return WIFEXITED(status) && WEXITSTATUS(status) != 0;
}

static int read_parameter_file_fatal_message_contains(const char *path, const char *needle) {
  char output[4096];
  const int result = read_parameter_file_capture_fatal(path, output, sizeof(output));

  if (result < 0) {
    return -1;
  }
  return result == 1 && strstr(output, needle) != NULL;
}

/**
 * @brief   Like read_parameter_file_fatal_message_contains, but with NTask forced.
 *
 * NTask is a process-global set once at MPI_Init in production, so the only way to
 * exercise a chosen value on the run path is to pass it across the exec() that starts
 * the fresh child image (exec resets globals; a value set in this parent before
 * fork() does not survive it). The child re-enters main() in "--expect-fatal-ntask"
 * mode, which sets NTask from argv before calling read_parameter_file().
 */
static int read_parameter_file_fatal_message_contains_with_ntask(const char *path, int ntask,
                                                                 const char *needle) {
  int pipefd[2];
  pid_t pid;
  int status;
  char output[4096];
  size_t used = 0;
  ssize_t nread;
  char ntask_arg[16];

  snprintf(ntask_arg, sizeof(ntask_arg), "%d", ntask);

  fflush(NULL);

  if (pipe(pipefd) != 0) {
    return -1;
  }

  pid = fork();
  if (pid < 0) {
    close(pipefd[0]);
    close(pipefd[1]);
    return -1;
  }

  if (pid == 0) {
    close(pipefd[0]);
    (void)freopen("/dev/null", "w", stdout);
    dup2(pipefd[1], STDERR_FILENO);
    close(pipefd[1]);
    execl(TestExecutablePath, TestExecutablePath, "--expect-fatal-ntask", ntask_arg, path,
          (char *)NULL);
    _exit(127);
  }

  close(pipefd[1]);
  while (used < sizeof(output) - 1 &&
         (nread = read(pipefd[0], output + used, sizeof(output) - 1 - used)) > 0) {
    used += (size_t)nread;
  }
  output[used] = '\0';
  close(pipefd[0]);

  if (waitpid(pid, &status, 0) < 0) {
    return -1;
  }

  if (WIFSIGNALED(status) || (WIFEXITED(status) && WEXITSTATUS(status) == 127)) {
    return -1;
  }

  return WIFEXITED(status) && WEXITSTATUS(status) != 0 && strstr(output, needle) != NULL;
}

/**
 * @test    test_yaml_line_declares_horizontal_forms
 * @brief   The fixture detector behind compiled_simulation_is_horizontal()
 *          (core_test_fixtures.h) accepts every spelling of
 *          `processing_order: horizontal` a package may write and rejects the
 *          near misses.
 *
 * Plain, double-quoted and single-quoted values match, with or without leading
 * indentation and a trailing comment; another value, a longer word, mismatched
 * quotes, a commented-out line and a prose comment do not. Without this a
 * quoted declaration would silently classify a horizontal package as vertical.
 */
int test_yaml_line_declares_horizontal_forms(void) {
  static const struct {
    const char *line;
    int expected;
  } cases[] = {
      {"processing_order: horizontal\n", 1},
      {"  processing_order: horizontal\n", 1},
      {"\tprocessing_order: horizontal", 1},
      {"  processing_order: \"horizontal\"\n", 1},
      {"  processing_order: 'horizontal'\n", 1},
      {"  processing_order: horizontal  # the driver this package feeds\n", 1},
      {"  processing_order: \"horizontal\" # quoted, then a comment\n", 1},
      {"  processing_order: 'horizontal'   # single-quoted, then a comment\n", 1},
      {"  processing_order: vertical\n", 0},
      {"  processing_order: \"vertical\"\n", 0},
      {"  processing_order: horizontally\n", 0},
      {"  processing_order: \"horizontal'\n", 0},
      {"  processing_order: 'horizontal\"\n", 0},
      {"  processing_order: \"\"\n", 0},
      {"  processing_order:\n", 0},
      {"# processing_order: horizontal\n", 0},
      {"  # processing_order: horizontal is not supported here\n", 0},
      {"  tree_type: horizontal\n", 0},
  };

  for (size_t i = 0; i < sizeof(cases) / sizeof(cases[0]); i++) {
    const int got = yaml_line_declares_horizontal(cases[i].line);
    if (got != cases[i].expected) {
      fprintf(stderr, "  line %zu \"%s\": expected %d, got %d\n", i, cases[i].line,
              cases[i].expected, got);
    }
    TEST_ASSERT_EQUAL(got, cases[i].expected,
                      "yaml_line_declares_horizontal should classify every spelling correctly");
  }
  return TEST_PASS;
}

/**
 * @test    test_default_processing_order
 * @brief   Test that the parsed input.processing_order is the one the compiled
 *          configuration declares, defaulting to vertical when none is declared
 *
 * The generated core test run file inherits its input section from the compiled
 * simulation package, so a hard-coded vertical expectation would silently
 * assert that package's choice while looking package-independent. The expectation
 * is instead read out of the configuration itself: an explicit
 * input.processing_order in the run file, else one in the simulation config the
 * run file points at, else the framework default.
 *
 * Not applicable to a horizontal package: the generated core run file this test
 * reads is output_format: binary, which config-time gating
 * rejects for a horizontal configuration (output_format: hdf5 is not a
 * substitute -- see test_cosmology_param_file() in core_test_fixtures.h), so
 * no generated core run file both declares that package's real processing
 * order AND parses successfully in this harness.
 */
int test_default_processing_order(void) {
  char declared[64] = "";
  char sim_config[MAX_STRING_LEN] = "";
  char line[1024];
  FILE *fp;

  if (compiled_simulation_is_horizontal()) {
    return TEST_NA_WITH(
        "no generated core run file both declares a horizontal package's real "
        "processing_order and parses in this harness (output_format: binary is rejected; "
        "output_format: hdf5 hits read_parameter_file.c's #ifndef HDF5 guard here)");
  }

  /* ===== SETUP ===== */
  setup_test();

  fp = fopen(test_binary_param_file(), "r");
  TEST_ASSERT(fp != NULL, "Should open the generated core test run file");
  while (fgets(line, sizeof(line), fp) != NULL) {
    if (sscanf(line, " processing_order: %63s", declared) == 1) {
      break;
    }
    sscanf(line, " config: %1023s", sim_config);
  }
  fclose(fp);

  if (declared[0] == '\0' && sim_config[0] != '\0') {
    fp = fopen(sim_config, "r");
    TEST_ASSERT(fp != NULL, "Should open the simulation config the run file inherits from");
    while (fgets(line, sizeof(line), fp) != NULL) {
      if (sscanf(line, " processing_order: %63s", declared) == 1) {
        break;
      }
    }
    fclose(fp);
  }
  if (declared[0] == '\0') {
    snprintf(declared, sizeof(declared), "vertical");
  }

  /* ===== EXECUTE ===== */
  read_parameter_file(test_binary_param_file());

  /* ===== VALIDATE ===== */
  TEST_ASSERT(
      strcmp(input_processing_order_name((enum InputProcessingOrder)MimicConfig.ProcessingOrder),
             declared) == 0,
      "Parsed processing_order should match the compiled configuration's declared order");

  /* Whichever order the package declares, tree_type resolves in exactly one of
     the two registries. Across the two build pairs this covers both kinds. */
  TEST_ASSERT(
      (MimicConfig.vertical_reader == NULL) != (MimicConfig.horizontal_reader == NULL),
      "Exactly one of MimicConfig.vertical_reader and MimicConfig.horizontal_reader should be set");

  printf("  processing_order: %s\n",
         input_processing_order_name((enum InputProcessingOrder)MimicConfig.ProcessingOrder));

  /* ===== CLEANUP ===== */
  teardown_test();

  return TEST_PASS;
}

/**
 * @test    test_explicit_vertical_processing_order
 * @brief   Test that explicit input.processing_order=vertical parses successfully
 */
int test_explicit_vertical_processing_order(void) {
  char fixture_path[MAX_STRING_LEN];

  /* ===== SETUP ===== */
  setup_test();

  TEST_ASSERT(write_processing_order_fixture(fixture_path, sizeof(fixture_path), "vertical") == 0,
              "Should create explicit vertical fixture");

  /* ===== EXECUTE ===== */
  read_parameter_file(fixture_path);

  /* ===== VALIDATE ===== */
  TEST_ASSERT(MimicConfig.ProcessingOrder == INPUT_PROCESSING_ORDER_VERTICAL,
              "Explicit processing_order should be vertical");
  TEST_ASSERT(MimicConfig.vertical_reader != NULL && MimicConfig.horizontal_reader == NULL,
              "A vertical configuration should resolve a vertical reader and no horizontal reader");

  printf("  explicit processing_order: %s\n",
         input_processing_order_name((enum InputProcessingOrder)MimicConfig.ProcessingOrder));

  /* ===== CLEANUP ===== */
  teardown_test();

  return TEST_PASS;
}

/**
 * @test    test_ntask_multi_accepts_horizontal_processing_order
 * @brief   Test that NTask > 1 accepts a horizontal configuration at config time.
 *
 * Expected: the configuration fails here only on what this harness cannot
 *           provide (HDF5 output), never on NTask.
 * Validates: multi-rank horizontal runs pass configuration; whether a dataset
 *            can be distributed is the horizontal driver's startup decision, made
 *            once it has opened the dataset. A vertical configuration is
 *            unaffected (see the paired test below).
 *
 * The run is re-executed with NTask forced to 2. This harness compiles without
 * HDF5 output, so the horizontal fixture still fails on its binary output, as
 * test_retention_ceiling_accepted_for_horizontal_runs() relies on; the
 * assertions pin that this is the only failure and that nothing names NTask.
 *
 * Skips when no horizontal reader is registered: the fixture below declares
 * tree_type: horizontal_hdf5, and horizontal_reader_lookup() (like every horizontal
 * reader) is only compiled in under -DHDF5. Without it the lookup returns
 * NULL and read_parameter_file() FATALs with "Unknown tree_type" before ever
 * reaching the checks this test pins -- this file must still run without
 * HDF5, so it follows the runner's own skip-when-unavailable convention
 * rather than joining run_tests.sh's HDF5-only test list.
 */
int test_ntask_multi_accepts_horizontal_processing_order(void) {
  /* ===== SETUP ===== */
  char fixture_path[MAX_STRING_LEN];

  if (horizontal_reader_count() == 0) {
    return TEST_SKIP_WITH("no horizontal reader registered (HDF5 development library not "
                          "available); tree_type: horizontal_hdf5 cannot resolve");
  }

  TEST_ASSERT(write_processing_order_fixture(fixture_path, sizeof(fixture_path), "horizontal") == 0,
              "Should create explicit horizontal fixture");

  /* ===== EXECUTE / VALIDATE ===== */
  TEST_ASSERT(read_parameter_file_fatal_message_contains_with_ntask(
                  fixture_path, 2, "horizontal runs are HDF5-only") == 1,
              "NTask=2 with a horizontal configuration should fail only on this harness's binary "
              "output");
  TEST_ASSERT(read_parameter_file_fatal_message_contains_with_ntask(fixture_path, 2, "NTask") == 0,
              "NTask=2 with a horizontal configuration should raise nothing about NTask");
  TEST_ASSERT(read_parameter_file_fatal_message_contains_with_ntask(
                  fixture_path, 2, "horizontal runs are serial") == 0,
              "NTask=2 with a horizontal configuration must not hit a serial-only rejection");

  printf("  NTask=2 + horizontal -> accepted at configuration\n");

  return TEST_PASS;
}

/**
 * @test    test_ntask_multi_allows_vertical_processing_order
 * @brief   Test that NTask > 1 leaves a vertical configuration's validation unchanged.
 *
 * Expected: validation passes exactly as it did before NTask gating existed.
 * Validates: NTask > 1 changes nothing in a vertical configuration's
 *            validation.
 */
int test_ntask_multi_allows_vertical_processing_order(void) {
  /* ===== SETUP ===== */
  char fixture_path[MAX_STRING_LEN];
  int saved_ntask;

  setup_test();

  TEST_ASSERT(write_processing_order_fixture(fixture_path, sizeof(fixture_path), "vertical") == 0,
              "Should create explicit vertical fixture");

  saved_ntask = NTask;
  NTask = 2;

  /* ===== EXECUTE ===== */
  read_parameter_file(fixture_path);

  /* ===== VALIDATE ===== */
  TEST_ASSERT(MimicConfig.ProcessingOrder == INPUT_PROCESSING_ORDER_VERTICAL,
              "Vertical processing_order should still parse under NTask=2");
  TEST_ASSERT(MimicConfig.vertical_reader != NULL && MimicConfig.horizontal_reader == NULL,
              "A vertical configuration should still resolve a vertical reader under NTask=2");

  printf("  NTask=2 + vertical -> validation still passes\n");

  /* ===== CLEANUP ===== */
  NTask = saved_ntask;
  teardown_test();

  return TEST_PASS;
}

/**
 * @test    test_default_timestep_scheme
 * @brief   Test that omitted TimestepScheme defaults to fixed
 */
int test_default_timestep_scheme(void) {
  /* ===== SETUP ===== */
  setup_test();

  /* ===== EXECUTE ===== */
  read_parameter_file(test_cosmology_param_file());

  /* ===== VALIDATE ===== */
  TEST_ASSERT(MimicConfig.TimestepScheme == TIMESTEP_SCHEME_FIXED,
              "Default TimestepScheme should be fixed");
  TEST_ASSERT_STRING_EQUAL(timestep_scheme_name(MimicConfig.TimestepScheme), "fixed",
                           "Default TimestepScheme name should be fixed");

  printf("  timestep_scheme: %s\n", timestep_scheme_name(MimicConfig.TimestepScheme));

  /* ===== CLEANUP ===== */
  teardown_test();

  return TEST_PASS;
}

/**
 * @test    test_explicit_timestep_scheme
 * @brief   Test that explicit fixed and dynamic TimestepScheme values parse successfully
 */
int test_explicit_timestep_scheme(void) {
  char fixed_path[MAX_STRING_LEN];
  char dynamic_path[MAX_STRING_LEN];

  /* ===== SETUP ===== */
  setup_test();

  TEST_ASSERT(write_timestep_scheme_fixture(fixed_path, sizeof(fixed_path), "fixed") == 0,
              "Should create explicit fixed TimestepScheme fixture");

  /* ===== EXECUTE ===== */
  read_parameter_file(fixed_path);

  /* ===== VALIDATE ===== */
  TEST_ASSERT(MimicConfig.TimestepScheme == TIMESTEP_SCHEME_FIXED,
              "Explicit fixed TimestepScheme should parse as fixed");
  TEST_ASSERT_STRING_EQUAL(timestep_scheme_name(MimicConfig.TimestepScheme), "fixed",
                           "Explicit fixed TimestepScheme name should be fixed");

  printf("  explicit timestep_scheme: %s\n", timestep_scheme_name(MimicConfig.TimestepScheme));

  /* ===== CLEANUP ===== */
  teardown_test();

  /* ===== SETUP ===== */
  setup_test();

  TEST_ASSERT(write_timestep_scheme_fixture(dynamic_path, sizeof(dynamic_path), "dynamic") == 0,
              "Should create explicit dynamic TimestepScheme fixture");

  /* ===== EXECUTE ===== */
  read_parameter_file(dynamic_path);

  /* ===== VALIDATE ===== */
  TEST_ASSERT(MimicConfig.TimestepScheme == TIMESTEP_SCHEME_DYNAMIC,
              "Explicit dynamic TimestepScheme should parse as dynamic");
  TEST_ASSERT_STRING_EQUAL(timestep_scheme_name(MimicConfig.TimestepScheme), "dynamic",
                           "Explicit dynamic TimestepScheme name should be dynamic");

  printf("  explicit timestep_scheme: %s\n", timestep_scheme_name(MimicConfig.TimestepScheme));

  /* ===== CLEANUP ===== */
  teardown_test();

  return TEST_PASS;
}

/**
 * @test    test_timestep_scheme_rejects_invalid_value
 * @brief   Invalid TimestepScheme values trigger a fatal error
 */
int test_timestep_scheme_rejects_invalid_value(void) {
  char fixture_path[MAX_STRING_LEN];
  char non_scalar_path[MAX_STRING_LEN];

  /* ===== SETUP ===== */
  setup_test();

  TEST_ASSERT(write_timestep_scheme_fixture(fixture_path, sizeof(fixture_path), "adaptive") == 0,
              "Should create invalid TimestepScheme fixture");

  /* ===== EXECUTE / VALIDATE ===== */
  int invalid_result = read_parameter_file_should_fatal(fixture_path);
  TEST_ASSERT(invalid_result != -1, "Invalid TimestepScheme child should not crash");
  TEST_ASSERT(invalid_result == 1, "Invalid TimestepScheme should fatal");
  int invalid_message_result =
      read_parameter_file_fatal_message_contains(fixture_path, "Unknown TimestepScheme");
  TEST_ASSERT(invalid_message_result != -1,
              "Invalid TimestepScheme message child should not crash");
  TEST_ASSERT(invalid_message_result == 1, "Invalid TimestepScheme should report clear message");

  TEST_ASSERT(write_timestep_scheme_fixture_with_label(non_scalar_path, sizeof(non_scalar_path),
                                                       "non_scalar", "[dynamic]") == 0,
              "Should create non-scalar TimestepScheme fixture");
  int non_scalar_result =
      read_parameter_file_fatal_message_contains(non_scalar_path, "must be a scalar string");
  TEST_ASSERT(non_scalar_result != -1, "Non-scalar TimestepScheme child should not crash");
  TEST_ASSERT(non_scalar_result == 1, "Non-scalar TimestepScheme should report clear message");

  /* ===== CLEANUP ===== */
  teardown_test();

  return TEST_PASS;
}

/**
 * @test    test_default_max_dynamic_substeps
 * @brief   Test that omitted MaxDynamicSubsteps defaults to DEFAULT_MAX_DYNAMIC_SUBSTEPS
 */
int test_default_max_dynamic_substeps(void) {
  /* ===== SETUP ===== */
  setup_test();

  /* ===== EXECUTE ===== */
  read_parameter_file(test_cosmology_param_file());

  /* ===== VALIDATE ===== */
  TEST_ASSERT(MimicConfig.MaxDynamicSubsteps == DEFAULT_MAX_DYNAMIC_SUBSTEPS,
              "Default MaxDynamicSubsteps should be DEFAULT_MAX_DYNAMIC_SUBSTEPS");

  printf("  max_dynamic_substeps: %d\n", MimicConfig.MaxDynamicSubsteps);

  /* ===== CLEANUP ===== */
  teardown_test();

  return TEST_PASS;
}

/**
 * @test    test_explicit_max_dynamic_substeps
 * @brief   Test that an explicit MaxDynamicSubsteps value parses successfully
 */
int test_explicit_max_dynamic_substeps(void) {
  char fixture_path[MAX_STRING_LEN];

  /* ===== SETUP ===== */
  setup_test();

  TEST_ASSERT(write_max_dynamic_substeps_fixture(fixture_path, sizeof(fixture_path), "explicit",
                                                 "500") == 0,
              "Should create explicit MaxDynamicSubsteps fixture");

  /* ===== EXECUTE ===== */
  read_parameter_file(fixture_path);

  /* ===== VALIDATE ===== */
  TEST_ASSERT(MimicConfig.MaxDynamicSubsteps == 500,
              "Explicit MaxDynamicSubsteps should parse as given");

  printf("  explicit max_dynamic_substeps: %d\n", MimicConfig.MaxDynamicSubsteps);

  /* ===== CLEANUP ===== */
  teardown_test();

  return TEST_PASS;
}

/**
 * @test    test_max_dynamic_substeps_rejects_invalid_value
 * @brief   MaxDynamicSubsteps values below 1 trigger a fatal error
 */
int test_max_dynamic_substeps_rejects_invalid_value(void) {
  char fixture_path[MAX_STRING_LEN];

  /* ===== SETUP ===== */
  setup_test();

  TEST_ASSERT(write_max_dynamic_substeps_fixture(fixture_path, sizeof(fixture_path), "zero", "0") ==
                  0,
              "Should create zero-valued MaxDynamicSubsteps fixture");

  /* ===== EXECUTE / VALIDATE ===== */
  int invalid_result = read_parameter_file_should_fatal(fixture_path);
  TEST_ASSERT(invalid_result != -1, "Invalid MaxDynamicSubsteps child should not crash");
  TEST_ASSERT(invalid_result == 1, "MaxDynamicSubsteps=0 should fatal");
  int invalid_message_result =
      read_parameter_file_fatal_message_contains(fixture_path, "MaxDynamicSubsteps must be >= 1");
  TEST_ASSERT(invalid_message_result != -1,
              "Invalid MaxDynamicSubsteps message child should not crash");
  TEST_ASSERT(invalid_message_result == 1, "MaxDynamicSubsteps=0 should report a clear message");

  /* ===== CLEANUP ===== */
  teardown_test();

  return TEST_PASS;
}

/**
 * @test    test_min_dynamic_substeps_default_and_explicit
 * @brief   MinDynamicSubsteps defaults to DEFAULT_MIN_DYNAMIC_SUBSTEPS and parses when given
 */
int test_min_dynamic_substeps_default_and_explicit(void) {
  char fixture_path[MAX_STRING_LEN];

  /* ===== SETUP ===== */
  setup_test();

  /* ===== EXECUTE / VALIDATE ===== */
  read_parameter_file(test_cosmology_param_file());
  TEST_ASSERT(MimicConfig.MinDynamicSubsteps == DEFAULT_MIN_DYNAMIC_SUBSTEPS,
              "Default MinDynamicSubsteps should be DEFAULT_MIN_DYNAMIC_SUBSTEPS");

  TEST_ASSERT(write_substep_keys_fixture(fixture_path, sizeof(fixture_path), "min_explicit",
                                         "TimestepScheme: dynamic\nMinDynamicSubsteps: 4\n"
                                         "MaxDynamicSubsteps: 4\n") == 0,
              "Should create explicit MinDynamicSubsteps fixture");
  read_parameter_file(fixture_path);
  TEST_ASSERT(MimicConfig.MinDynamicSubsteps == 4, "Explicit MinDynamicSubsteps should parse");
  TEST_ASSERT(MimicConfig.MaxDynamicSubsteps == 4,
              "A floor equal to the ceiling should be accepted");

  /* ===== CLEANUP ===== */
  teardown_test();

  return TEST_PASS;
}

/**
 * @test    test_substep_keys_reject_out_of_range_values
 * @brief   SubSteps, MinDynamicSubsteps and MaxDynamicSubsteps are bounded, and min <= max
 */
int test_substep_keys_reject_out_of_range_values(void) {
  char fixture_path[MAX_STRING_LEN];
  const struct {
    const char *label;
    const char *keys;
    const char *message;
  } cases[] = {
      {"substeps_zero", "SubSteps: 0\n", "SubSteps must be >= 1, got 0"},
      {"substeps_negative", "SubSteps: -3\n", "SubSteps must be >= 1, got -3"},
      {"substeps_huge", "SubSteps: 100001\n", "SubSteps must be <= 100000, got 100001"},
      {"min_zero", "MinDynamicSubsteps: 0\n", "MinDynamicSubsteps must be >= 1, got 0"},
      {"min_huge", "MinDynamicSubsteps: 100001\nMaxDynamicSubsteps: 100000\n",
       "MinDynamicSubsteps must be <= 100000, got 100001"},
      {"max_huge", "MaxDynamicSubsteps: 100001\n",
       "MaxDynamicSubsteps must be <= 100000, got 100001"},
      {"min_above_max", "MinDynamicSubsteps: 300\n",
       "MinDynamicSubsteps (300) must be <= MaxDynamicSubsteps (200)"},
  };

  /* ===== SETUP ===== */
  setup_test();

  /* ===== EXECUTE / VALIDATE ===== */
  for (size_t i = 0; i < sizeof(cases) / sizeof(cases[0]); i++) {
    TEST_ASSERT(write_substep_keys_fixture(fixture_path, sizeof(fixture_path), cases[i].label,
                                           cases[i].keys) == 0,
                "Should create substep-bound fixture");
    int result = read_parameter_file_fatal_message_contains(fixture_path, cases[i].message);
    TEST_ASSERT(result != -1, "Substep-bound child should not crash");
    TEST_ASSERT(result == 1, cases[i].message);
  }

  /* ===== CLEANUP ===== */
  teardown_test();

  return TEST_PASS;
}

/**
 * @test    test_repeated_keys_are_refused
 * @brief   A key repeated in one mapping is refused at load, naming the key, its mapping and
 *          the file; the same key in different mappings is accepted
 *
 * Rows: the shared run file as it is; SubSteps twice at the top level; one key twice under
 * modules.parameters; `name` once each in model, simulation and modules.parameters; and a
 * simulation config file (the second file the reader loads) with `input` twice.
 * Validates: Mimic, which reads the first of two equal keys, and the PyYAML-based tools, which
 * read the last, can never be given one file that means two things.
 */
int test_repeated_keys_are_refused(void) {
  char fixture_path[MAX_STRING_LEN];
  char simulation_path[MAX_STRING_LEN];
  char simulation_line[MAX_STRING_LEN + 16];

  /* ===== SETUP ===== */
  setup_test();
  TEST_ASSERT((mkdir("archive", 0777) == 0 || errno == EEXIST) &&
                  (mkdir("archive/test-fixtures", 0777) == 0 || errno == EEXIST),
              "Should create the fixture directory");
  snprintf(simulation_path, sizeof(simulation_path),
           "archive/test-fixtures/test_repeated_keys_simulation.yaml");
  FILE *simulation = fopen(simulation_path, "w");
  TEST_ASSERT(simulation != NULL, "Should create the repeated-key simulation config");
  fputs("input:\n  first_file: 0\ninput:\n  last_file: 0\n", simulation);
  fclose(simulation);
  snprintf(simulation_line, sizeof(simulation_line), "  config: %s\n", simulation_path);

  const struct {
    const char *label;
    const char *prefix;  /* text written before the shared file, or NULL */
    const char *find;    /* start of the shared file's line to replace, or NULL */
    const char *replace; /* its replacement */
    const char *refusal; /* NULL: the file parses; otherwise text the refusal must contain */
  } rows[] = {
      {"known_good", NULL, NULL, NULL, NULL},
      {"top_level", "SubSteps: 2\n", NULL, NULL,
       "key 'SubSteps' appears more than once at the top level"},
      {"nested", NULL,
       "  parameters:", "  parameters:\n    TestRepeatedKey: 1\n    TestRepeatedKey: 2\n",
       "key 'TestRepeatedKey' appears more than once in mapping 'modules.parameters'"},
      {"two_mappings", NULL, "  parameters:", "  parameters:\n    name: 5\n", NULL},
      {"simulation_config", NULL, "  config:", simulation_line,
       "simulation config file 'archive/test-fixtures/test_repeated_keys_simulation.yaml': "
       "key 'input' appears more than once at the top level"},
  };

  /* ===== EXECUTE / VALIDATE ===== */
  for (size_t r = 0; r < sizeof(rows) / sizeof(rows[0]); r++) {
    TEST_ASSERT(write_edited_run_fixture(fixture_path, sizeof(fixture_path), rows[r].label,
                                         rows[r].prefix, rows[r].find, rows[r].replace) == 0,
                rows[r].label);
    char output[4096];
    const int fatal = read_parameter_file_capture_fatal(fixture_path, output, sizeof(output));
    TEST_ASSERT(fatal != -1, rows[r].label);
    if (rows[r].refusal == NULL) {
      TEST_ASSERT(fatal == 0, rows[r].label);
      continue;
    }
    TEST_ASSERT(fatal == 1, rows[r].label);
    if (strstr(output, rows[r].refusal) == NULL) {
      printf("  %s: expected '%s' in:\n%s\n", rows[r].label, rows[r].refusal, output);
    }
    TEST_ASSERT(strstr(output, rows[r].refusal) != NULL, rows[r].label);
    if (strcmp(rows[r].label, "simulation_config") != 0) {
      TEST_ASSERT(strstr(output, fixture_path) != NULL, rows[r].label);
    }
  }

  /* The same key in three mappings is three values, each read from its own mapping */
  TEST_ASSERT(write_edited_run_fixture(fixture_path, sizeof(fixture_path), "two_mappings", NULL,
                                       "  parameters:", "  parameters:\n    name: 5\n") == 0,
              "Should rewrite the two-mappings fixture");
  read_parameter_file(fixture_path);
  TEST_ASSERT(strcmp(MimicConfig.ModelName, MIMIC_COMPILED_MODEL) == 0,
              "model.name should be read from model:");
  TEST_ASSERT(strcmp(MimicConfig.SimulationName, MIMIC_COMPILED_SIMULATION) == 0,
              "simulation.name should be read from simulation:");
  TEST_ASSERT_EQUAL(MimicConfig.NumModelParams, 1, "modules.parameters should hold one entry");
  TEST_ASSERT(strcmp(MimicConfig.ModelParams[0].param_name, "name") == 0 &&
                  strcmp(MimicConfig.ModelParams[0].value, "5") == 0,
              "modules.parameters.name should be read from modules.parameters:");

  /* ===== CLEANUP ===== */
  teardown_test();

  return TEST_PASS;
}

/** @brief Write @p text to the fixture file @p path; 0 on success */
static int write_text_fixture(const char *path, const char *text) {
  FILE *fp = fopen(path, "w");
  if (fp == NULL) {
    return -1;
  }
  fputs(text, fp);
  return fclose(fp);
}

/**
 * @test    test_malformed_run_structure_is_refused
 * @brief   Unknown or non-scalar keys, sections that are not mappings, an unknown output format,
 *          an overflowing file size and a string too long for its field each stop the parse
 *
 * Each row is a whole run file (and, where given, the simulation config it names), refused at
 * the first fault. The all-null row passes every section and stops only at the missing keys.
 */
int test_malformed_run_structure_is_refused(void) {
  const char *run_path = "archive/test-fixtures/test_refused_run.yaml";
  const char *simulation_path = "archive/test-fixtures/test_refused_simulation.yaml";
  const char *names_simulation =
      "simulation:\n  config: archive/test-fixtures/test_refused_simulation.yaml\n";
  char long_value[MAX_STRING_LEN + 1];
  char long_directory[MAX_STRING_LEN + 64];
  char long_parameter[MAX_STRING_LEN + 64];

  memset(long_value, 'a', MAX_STRING_LEN);
  long_value[MAX_STRING_LEN] = '\0';
  snprintf(long_directory, sizeof(long_directory), "output:\n  output_directory: %s\n", long_value);
  snprintf(long_parameter, sizeof(long_parameter), "modules:\n  parameters:\n    Long: %s\n",
           long_value);

  const struct {
    const char *run;
    const char *simulation; /* contents of the simulation config, or NULL */
    const char *refusal;
  } rows[] = {
      {"Modules: {}\n", NULL, "unknown top-level key 'Modules'"},
      {"? [a]\n: 1\n", NULL, "has a key that is not a scalar"},
      {"model: 5\n", NULL, "model must be a mapping"},
      {"simulation: name\n", NULL, "simulation must be a mapping"},
      {"input: [1]\n", NULL, "input must be a mapping"},
      {"output: 5\n", NULL, "output must be a mapping"},
      {"plotting: []\n", NULL, "plotting must be a mapping"},
      {"modules: none\n", NULL, "modules must be a mapping"},
      {"simulation:\n  cosmology: 5\n", NULL, "simulation.cosmology must be a mapping"},
      {"model:\nsimulation:\ninput:\noutput:\nplotting:\nmodules:\n  parameters:\n", NULL,
       "Required parameter 'output.output_directory' missing"},
      {"simulation:\n  config: [x.yaml]\n", NULL, "simulation.config must be a scalar"},
      {"input:\n  simulation_dir: [/x]\n", NULL, "input.simulation_dir must be a scalar"},
      {"output:\n  ? [a]\n  : 1\n", NULL, "output has a key that is not a scalar"},
      {"modules:\n  ? [a]\n  : 1\n", NULL, "modules has a key that is not a scalar"},
      {"output:\n  output_format: hfd5\n", NULL, "Unknown output.output_format 'hfd5'"},
      {"output:\n  output_format: [hdf5]\n", NULL, "output.output_format must be a scalar"},
      {"output:\n  target_file_size_mb: 8796093022208\n", NULL,
       "output.target_file_size_mb is 8796093022208 MB"},
      {names_simulation, "output:\n  target_file_size_mb: 8796093022208\n",
       "output.target_file_size_mb is 8796093022208 MB"},
      {names_simulation, "Output: {}\n", "unknown top-level key 'Output'"},
      {names_simulation, "input: 5\n", "input must be a mapping"},
      {long_directory, NULL, "output.output_directory is 1024 bytes long; the limit is 1023"},
      {long_parameter, NULL, "modules.parameters.Long is 1024 bytes long"},
  };

  /* ===== SETUP ===== */
  setup_test();
  TEST_ASSERT((mkdir("archive", 0777) == 0 || errno == EEXIST) &&
                  (mkdir("archive/test-fixtures", 0777) == 0 || errno == EEXIST),
              "Should create the fixture directory");

  /* ===== EXECUTE / VALIDATE ===== */
  for (size_t r = 0; r < sizeof(rows) / sizeof(rows[0]); r++) {
    TEST_ASSERT(write_text_fixture(run_path, rows[r].run) == 0, rows[r].refusal);
    if (rows[r].simulation != NULL) {
      TEST_ASSERT(write_text_fixture(simulation_path, rows[r].simulation) == 0, rows[r].refusal);
    }
    const int result = read_parameter_file_fatal_message_contains(run_path, rows[r].refusal);
    if (result != 1) {
      printf("  not refused with: %s\n", rows[r].refusal);
    }
    TEST_ASSERT(result == 1, rows[r].refusal);
  }

  /* ===== CLEANUP ===== */
  teardown_test();

  return TEST_PASS;
}

/**
 * @test    test_model_parameter_rejects_non_finite_double
 * @brief   model_get_double() refuses nan, inf and -inf, as the run-file top-level parser does
 */
int test_model_parameter_rejects_non_finite_double(void) {
  const char *refused[] = {"nan", "inf", "-inf"};
  double value = 0.0;

  /* ===== SETUP ===== */
  setup_test();
  MimicConfig.NumModelParams = 1;
  strcpy(MimicConfig.ModelParams[0].param_name, "NonFiniteProbe");

  /* ===== EXECUTE / VALIDATE ===== */
  for (size_t i = 0; i < sizeof(refused) / sizeof(refused[0]); i++) {
    snprintf(MimicConfig.ModelParams[0].value, MAX_STRING_LEN, "%s", refused[i]);
    TEST_ASSERT(model_get_double("NonFiniteProbe", &value) != 0,
                "model_get_double should refuse a non-finite value");
  }

  snprintf(MimicConfig.ModelParams[0].value, MAX_STRING_LEN, "%s", "0.25");
  value = 0.0;
  TEST_ASSERT(model_get_double("NonFiniteProbe", &value) == 0,
              "model_get_double should still accept a finite value");
  TEST_ASSERT(value == 0.25, "A finite model parameter should parse as given");

  /* ===== CLEANUP ===== */
  MimicConfig.NumModelParams = 0;
  teardown_test();

  return TEST_PASS;
}

/**
 * @test    test_integer_parameters
 * @brief   Test that integer parameters are read correctly
 *
 * Expected: File range is valid and NumOutputs=1
 * Validates: Integer parameter parsing
 */
int test_integer_parameters(void) {
  /* ===== SETUP ===== */
  setup_test();

  /* ===== EXECUTE ===== */
  read_parameter_file(test_cosmology_param_file());

  /* ===== VALIDATE ===== */
  TEST_ASSERT(MimicConfig.FirstFile == 0, "FirstFile should be 0");
  TEST_ASSERT(MimicConfig.LastFile >= MimicConfig.FirstFile, "LastFile should be >= FirstFile");
  TEST_ASSERT(MimicConfig.NOUT == 1, "NumOutputs should be 1");
  TEST_ASSERT(MimicConfig.LastSnapshotNr > 0, "LastSnapshotNr should be positive");

  printf("  FirstFile: %d\n", MimicConfig.FirstFile);
  printf("  LastFile: %d\n", MimicConfig.LastFile);
  printf("  NumOutputs: %d\n", MimicConfig.NOUT);
  printf("  LastSnapshotNr: %d\n", MimicConfig.LastSnapshotNr);

  /* ===== CLEANUP ===== */
  teardown_test();

  return TEST_PASS;
}

/**
 * @test    test_float_parameters
 * @brief   Test that float parameters are read correctly
 *
 * Expected: Parsed simulation-scale values are positive and finite.
 * Validates: Float parameter parsing
 */
int test_float_parameters(void) {
  /* ===== SETUP ===== */
  setup_test();

  /* ===== EXECUTE ===== */
  read_parameter_file(test_cosmology_param_file());

  /* ===== VALIDATE ===== */
  TEST_ASSERT(MimicConfig.BoxSize > 0.0, "BoxSize should be positive");
  TEST_ASSERT(MimicConfig.PartMass > 0.0, "PartMass should be positive");

  printf("  BoxSize: %.2f Mpc/h\n", MimicConfig.BoxSize);
  printf("  PartMass: %.7f\n", MimicConfig.PartMass);

  /* ===== CLEANUP ===== */
  teardown_test();

  return TEST_PASS;
}

/**
 * @test    test_string_parameters
 * @brief   Test that string parameters are read correctly
 *
 * Expected: OutputDir, TreeName, etc. correctly parsed
 * Validates: String parameter parsing
 */
int test_string_parameters(void) {
  /* ===== SETUP ===== */
  setup_test();

  /* ===== EXECUTE ===== */
  read_parameter_file(test_cosmology_param_file());

  /* ===== VALIDATE ===== */
  TEST_ASSERT_STRING_EQUAL(MimicConfig.OutputFileBaseName, "model",
                           "OutputFileBaseName should be 'model'");
  TEST_ASSERT(strlen(MimicConfig.TreeName) > 0, "TreeName should be populated");

  /* Check that OutputDir contains expected path */
  TEST_ASSERT(strstr(MimicConfig.OutputDir, "test") != NULL, "OutputDir should contain 'test'");

  printf("  OutputFileBaseName: %s\n", MimicConfig.OutputFileBaseName);
  printf("  TreeName: %s\n", MimicConfig.TreeName);
  printf("  OutputDir: %s\n", MimicConfig.OutputDir);
  printf("  SimulationDir: %s\n", MimicConfig.SimulationDir);

  /* ===== CLEANUP ===== */
  teardown_test();

  return TEST_PASS;
}

/**
 * @test    test_cosmology_parameters
 * @brief   Test that cosmological parameters are read correctly
 *
 * Expected: Cosmological parameters are positive and finite.
 * Validates: Cosmological parameter parsing
 */
int test_cosmology_parameters(void) {
  /* ===== SETUP ===== */
  setup_test();

  /* ===== EXECUTE ===== */
  read_parameter_file(test_cosmology_param_file());

  /* ===== VALIDATE ===== */
  TEST_ASSERT(MimicConfig.Omega > 0.0 && MimicConfig.Omega < 1.0,
              "Omega should be in a physical open interval");
  TEST_ASSERT(MimicConfig.OmegaLambda > 0.0 && MimicConfig.OmegaLambda < 1.0,
              "OmegaLambda should be in a physical open interval");
  TEST_ASSERT(MimicConfig.Hubble_h > 0.0, "Hubble_h should be positive");

  printf("  Omega: %.3f\n", MimicConfig.Omega);
  printf("  OmegaLambda: %.3f\n", MimicConfig.OmegaLambda);
  printf("  Hubble_h: %.3f\n", MimicConfig.Hubble_h);

  /* Sanity check: Omega + OmegaLambda should be ~1.0 for flat universe */
  double omega_total = MimicConfig.Omega + MimicConfig.OmegaLambda;
  TEST_ASSERT_DOUBLE_EQUAL(omega_total, 1.0, 0.01,
                           "Omega + OmegaLambda should be ~1.0 (flat universe)");

  /* ===== CLEANUP ===== */
  teardown_test();

  return TEST_PASS;
}

/**
 * @test    test_snapshot_list
 * @brief   Test that snapshot list is parsed correctly
 *
 * Expected: Final snapshot in output list
 * Validates: YAML snapshot list parsing
 */
int test_snapshot_list(void) {
  /* ===== SETUP ===== */
  setup_test();

  /* ===== EXECUTE ===== */
  read_parameter_file(test_cosmology_param_file());

  /* ===== VALIDATE ===== */
  TEST_ASSERT(MimicConfig.NOUT == 1, "Should have 1 output snapshot");
  TEST_ASSERT(MimicConfig.ListOutputSnaps[0] == MimicConfig.LastSnapshotNr,
              "First output snapshot should be the simulation's final snapshot");

  printf("  Number of output snapshots: %d\n", MimicConfig.NOUT);
  printf("  Output snapshot list:");
  for (int i = 0; i < MimicConfig.NOUT; i++) {
    printf(" %d", MimicConfig.ListOutputSnaps[i]);
  }
  printf("\n");

  /* ===== CLEANUP ===== */
  teardown_test();

  return TEST_PASS;
}

/**
 * @brief   Derive the target_file_size_mb (in bytes) the parser is expected to produce.
 *
 * The generated core test run file inherits output.target_file_size_mb from the
 * compiled simulation package, so a hard-coded 4 GiB expectation would silently
 * assert that package's coincidental value while looking package-independent
 * (e.g. uchuu declares 16384 MB). Mirrors read_parameter_file()'s own precedence:
 * an explicit value in the run file wins, else the simulation config it points
 * at, else the framework default.
 */
static long long expected_default_target_file_size(void) {
  char sim_config[MAX_STRING_LEN] = "";
  char line[1024];
  long long mb = -1;
  FILE *fp = fopen(test_binary_param_file(), "r");

  if (fp != NULL) {
    while (fgets(line, sizeof(line), fp) != NULL) {
      if (sscanf(line, " target_file_size_mb: %lld", &mb) == 1) {
        break;
      }
      sscanf(line, " config: %1023s", sim_config);
    }
    fclose(fp);
  }

  if (mb < 0 && sim_config[0] != '\0') {
    fp = fopen(sim_config, "r");
    if (fp != NULL) {
      while (fgets(line, sizeof(line), fp) != NULL) {
        if (sscanf(line, " target_file_size_mb: %lld", &mb) == 1) {
          break;
        }
      }
      fclose(fp);
    }
  }

  if (mb < 0) {
    return MIMIC_DEFAULT_TARGET_FILE_SIZE;
  }
  return mb * 1024LL * 1024LL;
}

/**
 * @test    test_output_chunking_defaults
 * @brief   Default chunking parameters are positive after parsing the canonical run file
 */
int test_output_chunking_defaults(void) {
  /* ===== SETUP ===== */
  setup_test();
  install_output_chunking_defaults_for_test();

  /* ===== EXECUTE ===== */
  read_parameter_file(test_cosmology_param_file());

  /* ===== VALIDATE ===== */
  TEST_ASSERT(MimicConfig.TargetFileSize > 0, "Effective target_file_size should be positive");
  TEST_ASSERT(MimicConfig.ForestsPerFile >= 0, "Effective forests_per_file should be non-negative");
  if (MimicConfig.vertical_reader != NULL &&
      strcmp(MimicConfig.vertical_reader->name, "consistent_trees_ascii") == 0) {
    TEST_ASSERT(MimicConfig.ForestsPerFile > 0,
                "ASCII tests should inherit a positive forests_per_file default");
  } else if (MimicConfig.ForestsPerFile == MIMIC_DEFAULT_FORESTS_PER_FILE) {
    TEST_ASSERT_EQUAL(
        MimicConfig.TargetFileSize, expected_default_target_file_size(),
        "Effective target_file_size should match the compiled configuration's declared "
        "value (falling back to the 4 GiB global default when none is declared)");
  }

  printf("  effective target_file_size default: %lld\n", (long long)MimicConfig.TargetFileSize);
  printf("  effective forests_per_file default: %lld\n", (long long)MimicConfig.ForestsPerFile);

  /* ===== CLEANUP ===== */
  teardown_test();

  return TEST_PASS;
}

/**
 * @test    test_output_chunking_parameters
 * @brief   target_file_size_mb converts to bytes and forests_per_file parses as int64
 */
int test_output_chunking_parameters(void) {
  char fixture_path[MAX_STRING_LEN];

  /* ===== SETUP ===== */
  setup_test();
  install_output_chunking_defaults_for_test();

  TEST_ASSERT(write_output_chunking_fixture(fixture_path, sizeof(fixture_path), "valid",
                                            "  target_file_size_mb: 5120\n"
                                            "  forests_per_file: 12345\n") == 0,
              "Should create output chunking fixture");

  /* ===== EXECUTE ===== */
  read_parameter_file(fixture_path);

  /* ===== VALIDATE ===== */
  TEST_ASSERT_EQUAL(MimicConfig.TargetFileSize, 5120LL * 1024 * 1024,
                    "target_file_size_mb should convert MB to bytes");
  TEST_ASSERT_EQUAL(MimicConfig.ForestsPerFile, 12345LL, "forests_per_file should parse as int64");

  printf("  target_file_size parsed: %lld\n", (long long)MimicConfig.TargetFileSize);
  printf("  forests_per_file parsed: %lld\n", (long long)MimicConfig.ForestsPerFile);

  /* ===== CLEANUP ===== */
  teardown_test();

  return TEST_PASS;
}

/**
 * @test    test_output_chunking_accepts_zero_forests
 * @brief   forests_per_file: 0 is accepted and stored (size budget takes over)
 */
int test_output_chunking_accepts_zero_forests(void) {
  char fixture_path[MAX_STRING_LEN];

  /* ===== SETUP ===== */
  setup_test();
  install_output_chunking_defaults_for_test();

  TEST_ASSERT(write_output_chunking_fixture(fixture_path, sizeof(fixture_path), "zero_forests",
                                            "  target_file_size_mb: 4096\n"
                                            "  forests_per_file: 0\n") == 0,
              "Should create zero forests_per_file fixture");

  /* ===== EXECUTE ===== */
  read_parameter_file(fixture_path);

  /* ===== VALIDATE ===== */
  TEST_ASSERT_EQUAL(MimicConfig.TargetFileSize, 4096LL * 1024 * 1024,
                    "target_file_size_mb should parse with forests_per_file zero");
  TEST_ASSERT_EQUAL(MimicConfig.ForestsPerFile, 0LL, "forests_per_file should accept zero");

  printf("  target_file_size parsed: %lld\n", (long long)MimicConfig.TargetFileSize);
  printf("  forests_per_file parsed: %lld\n", (long long)MimicConfig.ForestsPerFile);

  /* ===== CLEANUP ===== */
  teardown_test();

  return TEST_PASS;
}

/**
 * @test    test_simulation_output_chunking_defaults_and_run_override
 * @brief   Simulation output defaults are applied; run-level output section overrides them
 */
int test_simulation_output_chunking_defaults_and_run_override(void) {
  char simulation_default_path[MAX_STRING_LEN];
  char run_override_path[MAX_STRING_LEN];

  /* ===== SETUP ===== */
  setup_test();
  install_output_chunking_defaults_for_test();

  TEST_ASSERT(write_simulation_output_fixture(simulation_default_path,
                                              sizeof(simulation_default_path), "default", 0) == 0,
              "Should create simulation output default fixture");

  /* ===== EXECUTE ===== */
  read_parameter_file(simulation_default_path);

  /* ===== VALIDATE ===== */
  /* 5000 MB, not 4096 MB: distinct from MIMIC_DEFAULT_TARGET_FILE_SIZE so this
     assertion can tell a sim-config value that was applied from one that
     silently fell back to the global default. */
  TEST_ASSERT_EQUAL(MimicConfig.TargetFileSize, 5000LL * 1024 * 1024,
                    "simulation output.target_file_size_mb should set the default");
  TEST_ASSERT_EQUAL(MimicConfig.ForestsPerFile, 2468LL,
                    "simulation output.forests_per_file should set the default");

  printf("  simulation target_file_size default: %lld\n", (long long)MimicConfig.TargetFileSize);
  printf("  simulation forests_per_file default: %lld\n", (long long)MimicConfig.ForestsPerFile);

  /* ===== CLEANUP ===== */
  teardown_test();

  /* ===== SETUP ===== */
  setup_test();
  install_output_chunking_defaults_for_test();

  TEST_ASSERT(write_simulation_output_fixture(run_override_path, sizeof(run_override_path),
                                              "override", 1) == 0,
              "Should create run output override fixture");

  /* ===== EXECUTE ===== */
  read_parameter_file(run_override_path);

  /* ===== VALIDATE ===== */
  TEST_ASSERT_EQUAL(MimicConfig.TargetFileSize, 8192LL * 1024 * 1024,
                    "run output.target_file_size_mb should override the simulation default");
  TEST_ASSERT_EQUAL(MimicConfig.ForestsPerFile, 1357LL,
                    "run output.forests_per_file should override the simulation default");

  printf("  run target_file_size override: %lld\n", (long long)MimicConfig.TargetFileSize);
  printf("  run forests_per_file override: %lld\n", (long long)MimicConfig.ForestsPerFile);

  /* ===== CLEANUP ===== */
  teardown_test();

  return TEST_PASS;
}

/**
 * @test    test_output_chunking_rejects_bad_values
 * @brief   Negative, zero-target, and non-numeric chunking parameters trigger a fatal
 */
int test_output_chunking_rejects_bad_values(void) {
  char negative_path[MAX_STRING_LEN];
  char zero_target_path[MAX_STRING_LEN];
  char negative_forests_path[MAX_STRING_LEN];
  char garbage_target_path[MAX_STRING_LEN];
  char garbage_forests_path[MAX_STRING_LEN];

  /* ===== SETUP ===== */
  setup_test();
  install_output_chunking_defaults_for_test();

  TEST_ASSERT(write_output_chunking_fixture(negative_path, sizeof(negative_path), "negative",
                                            "  target_file_size_mb: -1\n") == 0,
              "Should create negative target_file_size_mb fixture");
  TEST_ASSERT(write_output_chunking_fixture(zero_target_path, sizeof(zero_target_path), "zero",
                                            "  target_file_size_mb: 0\n") == 0,
              "Should create zero target_file_size_mb fixture");
  TEST_ASSERT(write_output_chunking_fixture(negative_forests_path, sizeof(negative_forests_path),
                                            "negative_forests", "  forests_per_file: -1\n") == 0,
              "Should create negative forests_per_file fixture");
  TEST_ASSERT(write_output_chunking_fixture(garbage_target_path, sizeof(garbage_target_path),
                                            "garbage_target", "  target_file_size_mb: 4x\n") == 0,
              "Should create garbage target_file_size_mb fixture");
  TEST_ASSERT(write_output_chunking_fixture(garbage_forests_path, sizeof(garbage_forests_path),
                                            "garbage_forests", "  forests_per_file: 12x\n") == 0,
              "Should create garbage forests_per_file fixture");

  /* ===== EXECUTE / VALIDATE ===== */
  int negative_target_result = read_parameter_file_should_fatal(negative_path);
  TEST_ASSERT(negative_target_result != -1, "Negative target_file_size_mb child should not crash");
  TEST_ASSERT(negative_target_result == 1, "Negative target_file_size_mb should fatal");

  int zero_target_result = read_parameter_file_should_fatal(zero_target_path);
  TEST_ASSERT(zero_target_result != -1, "Zero target_file_size_mb child should not crash");
  TEST_ASSERT(zero_target_result == 1, "Zero target_file_size_mb should fatal");

  int negative_forests_result = read_parameter_file_should_fatal(negative_forests_path);
  TEST_ASSERT(negative_forests_result != -1, "Negative forests_per_file child should not crash");
  TEST_ASSERT(negative_forests_result == 1, "Negative forests_per_file should fatal");

  int garbage_target_result = read_parameter_file_should_fatal(garbage_target_path);
  TEST_ASSERT(garbage_target_result != -1, "Garbage target_file_size_mb child should not crash");
  TEST_ASSERT(garbage_target_result == 1, "Garbage target_file_size_mb should fatal");

  int garbage_forests_result = read_parameter_file_should_fatal(garbage_forests_path);
  TEST_ASSERT(garbage_forests_result != -1, "Garbage forests_per_file child should not crash");
  TEST_ASSERT(garbage_forests_result == 1, "Garbage forests_per_file should fatal");

  /* ===== CLEANUP ===== */
  teardown_test();

  return TEST_PASS;
}

/**
 * @test    test_null_pre_timestep
 * @brief   pre_timestep: null is accepted as an empty phase (no modules)
 *
 * Regression: before the null-scalar fix, explicit YAML null produced
 * "must be a sequence" instead of treating the phase as empty.
 */
int test_null_pre_timestep(void) {
  char fixture_path[MAX_STRING_LEN];

  /* ===== SETUP ===== */
  setup_test();

  TEST_ASSERT(write_null_phase_fixture(fixture_path, sizeof(fixture_path), "pre_null",
                                       "  pre_timestep: null\n") == 0,
              "Should create pre_timestep: null fixture");

  /* ===== EXECUTE ===== */
  read_parameter_file(fixture_path);

  /* ===== VALIDATE ===== */
  TEST_ASSERT_EQUAL(MimicConfig.num_pre_timestep, 0, "pre_timestep: null should yield 0 modules");
  TEST_ASSERT(MimicConfig.pre_timestep == NULL, "pre_timestep: null pointer should be NULL");

  printf("  pre_timestep: null → %d modules\n", MimicConfig.num_pre_timestep);

  /* ===== CLEANUP ===== */
  teardown_test();

  return TEST_PASS;
}

/**
 * @test    test_tilde_post_timestep
 * @brief   post_timestep: ~ (YAML tilde null) is accepted as an empty phase
 *
 * Regression: ~ is the compact YAML null form; the parser must treat it
 * identically to the explicit "null" keyword.
 */
int test_tilde_post_timestep(void) {
  char fixture_path[MAX_STRING_LEN];

  /* ===== SETUP ===== */
  setup_test();

  TEST_ASSERT(write_null_phase_fixture(fixture_path, sizeof(fixture_path), "post_tilde",
                                       "  post_timestep: ~\n") == 0,
              "Should create post_timestep: ~ fixture");

  /* ===== EXECUTE ===== */
  read_parameter_file(fixture_path);

  /* ===== VALIDATE ===== */
  TEST_ASSERT_EQUAL(MimicConfig.num_post_timestep, 0, "post_timestep: ~ should yield 0 modules");
  TEST_ASSERT(MimicConfig.post_timestep == NULL, "post_timestep: ~ pointer should be NULL");

  printf("  post_timestep: ~ → %d modules\n", MimicConfig.num_post_timestep);

  /* ===== CLEANUP ===== */
  teardown_test();

  return TEST_PASS;
}

/**
 * @test    test_null_phases_block
 * @brief   phases: null is accepted as no substep phases
 *
 * Regression: a null phases block must be treated identically to an absent
 * phases key — zero substep phases, no crash.
 */
int test_null_phases_block(void) {
  char fixture_path[MAX_STRING_LEN];

  /* ===== SETUP ===== */
  setup_test();

  TEST_ASSERT(write_null_phase_fixture(fixture_path, sizeof(fixture_path), "phases_null",
                                       "  phases: null\n") == 0,
              "Should create phases: null fixture");

  /* ===== EXECUTE ===== */
  read_parameter_file(fixture_path);

  /* ===== VALIDATE ===== */
  TEST_ASSERT_EQUAL(MimicConfig.num_substep_phases, 0,
                    "phases: null should yield 0 substep phases");
  TEST_ASSERT(MimicConfig.substep_phases == NULL,
              "phases: null substep_phases pointer should be NULL");

  printf("  phases: null → %d substep phases\n", MimicConfig.num_substep_phases);

  /* ===== CLEANUP ===== */
  teardown_test();

  return TEST_PASS;
}

/**
 * @test    test_null_named_phase
 * @brief   A named substep phase set to null is accepted with 0 modules
 *
 * Regression: the original bug triggered when named phases had a null value.
 * The phase must be recorded (name preserved) but with 0 modules and a NULL
 * modules pointer.
 */
int test_null_named_phase(void) {
  char fixture_path[MAX_STRING_LEN];

  /* ===== SETUP ===== */
  setup_test();

  TEST_ASSERT(write_null_phase_fixture(fixture_path, sizeof(fixture_path), "named_null",
                                       "  phases:\n    physics: null\n") == 0,
              "Should create phases.physics: null fixture");

  /* ===== EXECUTE ===== */
  read_parameter_file(fixture_path);

  /* ===== VALIDATE ===== */
  TEST_ASSERT_EQUAL(MimicConfig.num_substep_phases, 1,
                    "Named null phase should still be registered as a phase");
  TEST_ASSERT(MimicConfig.substep_phases != NULL,
              "substep_phases array should be allocated for a named phase");
  TEST_ASSERT_EQUAL(MimicConfig.substep_phases[0].num_modules, 0,
                    "Named null phase should have 0 modules");
  TEST_ASSERT(MimicConfig.substep_phases[0].modules == NULL,
              "Named null phase modules pointer should be NULL");
  TEST_ASSERT_STRING_EQUAL(MimicConfig.substep_phases[0].name, "physics",
                           "Named null phase name should be preserved");

  printf("  phases.physics: null → phase '%s' with %d modules\n",
         MimicConfig.substep_phases[0].name, MimicConfig.substep_phases[0].num_modules);

  /* ===== CLEANUP ===== */
  /* parse_modules_section allocates substep_phases via mymalloc and the phase name
   * via strdup; free both so check_memory_leaks() stays clean. */
  free(MimicConfig.substep_phases[0].name);
  myfree(MimicConfig.substep_phases);
  MimicConfig.substep_phases = NULL;
  MimicConfig.num_substep_phases = 0;
  teardown_test();

  return TEST_PASS;
}

/**
 * @test    test_retention_ceiling_defaults_to_none
 * @brief   input.retention_memory_ceiling_mb is optional: absent means no ceiling,
 *          whatever a previous parse in the same process left behind.
 */
int test_retention_ceiling_defaults_to_none(void) {
  char fixture_path[MAX_STRING_LEN];

  /* ===== SETUP ===== */
  setup_test();
  TEST_ASSERT(write_processing_order_fixture(fixture_path, sizeof(fixture_path), "vertical") == 0,
              "Should create a vertical fixture without the key");
  MimicConfig.RetentionMemoryCeiling = 12345;

  /* ===== EXECUTE ===== */
  read_parameter_file(fixture_path);

  /* ===== VALIDATE ===== */
  TEST_ASSERT(MimicConfig.RetentionMemoryCeiling == 0,
              "An omitted input.retention_memory_ceiling_mb should leave no ceiling");

  /* ===== CLEANUP ===== */
  teardown_test();

  return TEST_PASS;
}

/**
 * @test    test_retention_ceiling_is_parsed_in_bytes
 * @brief   A valid value is stored as MB x 1024^2 bytes, up to the largest value
 *          whose byte count fits in int64_t.
 *
 * Observed through the vertical-run rejection, which names the parsed byte count:
 * no configuration in this harness both carries the key and passes validation (a
 * vertical run rejects it, and a horizontal one fails on this harness's binary
 * output), so the stored value is read from the message rather than MimicConfig.
 */
int test_retention_ceiling_is_parsed_in_bytes(void) {
  char small_path[MAX_STRING_LEN];
  char largest_path[MAX_STRING_LEN];

  /* ===== SETUP ===== */
  TEST_ASSERT(write_input_fixture(small_path, sizeof(small_path), "retention_ceiling_small",
                                  "vertical", "  retention_memory_ceiling_mb: 3\n") == 0,
              "Should create a 3 MB ceiling fixture");
  /* INT64_MAX / 1024^2, rounded down. */
  TEST_ASSERT(write_input_fixture(largest_path, sizeof(largest_path), "retention_ceiling_largest",
                                  "vertical",
                                  "  retention_memory_ceiling_mb: 8796093022207\n") == 0,
              "Should create a largest-accepted ceiling fixture");

  /* ===== EXECUTE / VALIDATE ===== */
  TEST_ASSERT(read_parameter_file_fatal_message_contains(
                  small_path, "input.retention_memory_ceiling_mb is set (3145728 B)") == 1,
              "3 MB should be stored as 3 x 1024^2 bytes");
  TEST_ASSERT(
      read_parameter_file_fatal_message_contains(
          largest_path, "input.retention_memory_ceiling_mb is set (9223372036853727232 B)") == 1,
      "The largest representable MB value should be stored without overflow");

  return TEST_PASS;
}

/**
 * @test    test_retention_ceiling_rejected_for_vertical_runs
 * @brief   A vertical run rejects the key at configuration: it retains no
 *          generations, so the ceiling would bound nothing.
 */
int test_retention_ceiling_rejected_for_vertical_runs(void) {
  char fixture_path[MAX_STRING_LEN];

  TEST_ASSERT(write_input_fixture(fixture_path, sizeof(fixture_path), "retention_ceiling_vertical",
                                  "vertical", "  retention_memory_ceiling_mb: 1024\n") == 0,
              "Should create a vertical fixture carrying the key");

  TEST_ASSERT(read_parameter_file_fatal_message_contains(
                  fixture_path, "bounds only the horizontal driver's retained generations and "
                                "reader 'lhalo_binary' feeds the vertical driver") == 1,
              "A vertical run should reject input.retention_memory_ceiling_mb");

  return TEST_PASS;
}

/**
 * @test    test_retention_ceiling_accepted_for_horizontal_runs
 * @brief   A horizontal configuration accepts a valid key: its validation fails
 *          here only on what this harness cannot provide (HDF5 output), never on
 *          the key.
 *
 * Skips when no horizontal reader is registered, for the reason given on
 * test_ntask_multi_accepts_horizontal_processing_order().
 */
int test_retention_ceiling_accepted_for_horizontal_runs(void) {
  char fixture_path[MAX_STRING_LEN];
  char output[4096];

  if (horizontal_reader_count() == 0) {
    return TEST_SKIP_WITH("no horizontal reader registered (HDF5 development library not "
                          "available); tree_type: horizontal_hdf5 cannot resolve");
  }

  TEST_ASSERT(write_input_fixture(fixture_path, sizeof(fixture_path),
                                  "retention_ceiling_horizontal", "horizontal",
                                  "  retention_memory_ceiling_mb: 1024\n") == 0,
              "Should create a horizontal fixture carrying the key");

  TEST_ASSERT(read_parameter_file_capture_fatal(fixture_path, output, sizeof(output)) == 1,
              "The horizontal fixture should still fail on this harness's binary output");
  TEST_ASSERT(strstr(output, "horizontal runs are HDF5-only") != NULL,
              "The failure should be the binary-output rejection");
  TEST_ASSERT(strstr(output, "retention_memory_ceiling_mb") == NULL,
              "A horizontal configuration should raise nothing about a valid ceiling");

  return TEST_PASS;
}

/**
 * @test    test_retention_ceiling_rejects_malformed_values
 * @brief   Zero, negative, non-integer, non-scalar and overflowing values, and a
 *          misspelled key, are each rejected at configuration with a message
 *          naming the key.
 */
int test_retention_ceiling_rejects_malformed_values(void) {
  static const struct {
    const char *label;
    const char *line;
    const char *message;
  } cases[] = {
      {"retention_ceiling_zero", "  retention_memory_ceiling_mb: 0\n",
       "input.retention_memory_ceiling_mb must be a positive whole number of MB"},
      {"retention_ceiling_negative", "  retention_memory_ceiling_mb: -5\n",
       "input.retention_memory_ceiling_mb must be a positive whole number of MB"},
      {"retention_ceiling_word", "  retention_memory_ceiling_mb: lots\n",
       "input.retention_memory_ceiling_mb must be a valid 64-bit integer"},
      {"retention_ceiling_fraction", "  retention_memory_ceiling_mb: 1.5\n",
       "input.retention_memory_ceiling_mb must be a valid 64-bit integer"},
      {"retention_ceiling_suffix", "  retention_memory_ceiling_mb: 64GB\n",
       "input.retention_memory_ceiling_mb must be a valid 64-bit integer"},
      {"retention_ceiling_sequence", "  retention_memory_ceiling_mb: [1, 2]\n",
       "input.retention_memory_ceiling_mb must be an integer scalar"},
      {"retention_ceiling_overflow", "  retention_memory_ceiling_mb: 8796093022208\n",
       "whose byte count does not fit in a 64-bit integer"},
      {"retention_ceiling_misspelled", "  retention_memory_ceiling: 1024\n",
       "Unknown key 'input.retention_memory_ceiling'"},
  };
  char fixture_path[MAX_STRING_LEN];

  for (size_t i = 0; i < sizeof(cases) / sizeof(cases[0]); i++) {
    TEST_ASSERT(write_input_fixture(fixture_path, sizeof(fixture_path), cases[i].label, "vertical",
                                    cases[i].line) == 0,
                "Should create the malformed-value fixture");
    const int result = read_parameter_file_fatal_message_contains(fixture_path, cases[i].message);
    TEST_ASSERT(result != -1, "The malformed-value child should not crash");
    TEST_ASSERT(result == 1, "A malformed input.retention_memory_ceiling_mb should FATAL with "
                             "a message naming the key");
    printf("  %s -> rejected\n", cases[i].label);
  }

  return TEST_PASS;
}

/**
 * @test    test_forest_chunks_defaults_to_one
 * @brief   input.forest_chunks is optional: absent means one chunk, whatever a
 *          previous parse in the same process left behind.
 */
int test_forest_chunks_defaults_to_one(void) {
  char fixture_path[MAX_STRING_LEN];

  /* ===== SETUP ===== */
  setup_test();
  TEST_ASSERT(write_processing_order_fixture(fixture_path, sizeof(fixture_path), "vertical") == 0,
              "Should create a vertical fixture without the key");
  MimicConfig.ForestChunks = 7;

  /* ===== EXECUTE ===== */
  read_parameter_file(fixture_path);

  /* ===== VALIDATE ===== */
  TEST_ASSERT(MimicConfig.ForestChunks == 1,
              "An omitted input.forest_chunks should mean one chunk");

  /* ===== CLEANUP ===== */
  teardown_test();

  return TEST_PASS;
}

/**
 * @test    test_forest_chunks_value_is_parsed
 * @brief   A valid value is stored as given, up to INT_MAX.
 *
 * Observed through the vertical-run rejection, which names the parsed value: no
 * configuration in this harness both carries the key and passes validation (a
 * vertical run rejects a count above 1, and a horizontal one fails on this
 * harness's binary output), so the stored value is read from the message rather
 * than MimicConfig.
 */
int test_forest_chunks_value_is_parsed(void) {
  char small_path[MAX_STRING_LEN];
  char largest_path[MAX_STRING_LEN];

  TEST_ASSERT(write_input_fixture(small_path, sizeof(small_path), "forest_chunks_small", "vertical",
                                  "  forest_chunks: 4\n") == 0,
              "Should create a 4-chunk fixture");
  TEST_ASSERT(write_input_fixture(largest_path, sizeof(largest_path), "forest_chunks_largest",
                                  "vertical", "  forest_chunks: 2147483647\n") == 0,
              "Should create a largest-accepted fixture");

  TEST_ASSERT(read_parameter_file_fatal_message_contains(small_path, "input.forest_chunks is 4,") ==
                  1,
              "4 chunks should be stored as 4");
  TEST_ASSERT(read_parameter_file_fatal_message_contains(largest_path,
                                                         "input.forest_chunks is 2147483647,") == 1,
              "INT_MAX chunks should be stored without overflow");

  return TEST_PASS;
}

/**
 * @test    test_forest_chunks_rejected_for_vertical_runs
 * @brief   A vertical run rejects a count above 1 at configuration, once, even
 *          with a post_snapshot phase configured: the chunk-specific snapshot
 *          rejection is horizontal-only, so the phase keeps its existing report.
 */
int test_forest_chunks_rejected_for_vertical_runs(void) {
  char fixture_path[MAX_STRING_LEN];
  char phase_path[MAX_STRING_LEN];
  char one_path[MAX_STRING_LEN];
  char output[4096];
  const char *needle;
  int count;

  TEST_ASSERT(write_input_fixture(fixture_path, sizeof(fixture_path), "forest_chunks_vertical",
                                  "vertical", "  forest_chunks: 2\n") == 0,
              "Should create a vertical fixture carrying the key");
  TEST_ASSERT(read_parameter_file_fatal_message_contains(
                  fixture_path, "splits only the horizontal driver's slab sweep and reader "
                                "'lhalo_binary' feeds the vertical driver") == 1,
              "A vertical run should reject input.forest_chunks above 1");

  TEST_ASSERT(write_input_fixture(one_path, sizeof(one_path), "forest_chunks_vertical_one",
                                  "vertical", "  forest_chunks: 1\n") == 0,
              "Should create a vertical fixture with one chunk");
  TEST_ASSERT(read_parameter_file_capture_fatal(one_path, output, sizeof(output)) == 0,
              "An explicit forest_chunks: 1 should be accepted by a vertical run");

  TEST_ASSERT(write_input_fixture(phase_path, sizeof(phase_path), "forest_chunks_vertical_phase",
                                  "vertical", "  forest_chunks: 2\n") == 0,
              "Should create a vertical fixture carrying the key and the phase");
  TEST_ASSERT(add_post_snapshot_phase(phase_path) == 0, "Should add the post_snapshot phase");
  TEST_ASSERT(read_parameter_file_capture_fatal(phase_path, output, sizeof(output)) == 1,
              "The vertical fixture should be rejected");
  needle = "input.forest_chunks is 2,";
  count = count_occurrences(output, needle);
  TEST_ASSERT(count == 1, "The chunk count should be reported exactly once");
  needle =
      "modules.post_snapshot lists 1 module (first: 'sham_match_stellar_mass'), but it runs only "
      "under the horizontal driver";
  count = count_occurrences(output, needle);
  TEST_ASSERT(count == 1, "The existing phase rejection should be reported exactly once");
  TEST_ASSERT(strstr(output, "never holds a whole snapshot") == NULL,
              "The chunk snapshot rule should not add a second report for a vertical run");

  return TEST_PASS;
}

/**
 * @test    test_forest_chunks_accepted_for_horizontal_runs
 * @brief   A horizontal configuration accepts a valid count: its validation fails
 *          here only on what this harness cannot provide (HDF5 output), never on
 *          the key. With a post_snapshot phase, a count above 1 is rejected naming
 *          the phase, the module and the count, and one chunk raises nothing.
 *
 * Skips when no horizontal reader is registered, for the reason given on
 * test_ntask_multi_accepts_horizontal_processing_order().
 */
int test_forest_chunks_accepted_for_horizontal_runs(void) {
  char fixture_path[MAX_STRING_LEN];
  char phase_two_path[MAX_STRING_LEN];
  char phase_one_path[MAX_STRING_LEN];
  char output[4096];

  if (horizontal_reader_count() == 0) {
    return TEST_SKIP_WITH("no horizontal reader registered (HDF5 development library not "
                          "available); tree_type: horizontal_hdf5 cannot resolve");
  }

  TEST_ASSERT(write_input_fixture(fixture_path, sizeof(fixture_path), "forest_chunks_horizontal",
                                  "horizontal", "  forest_chunks: 4\n") == 0,
              "Should create a horizontal fixture carrying the key");
  TEST_ASSERT(read_parameter_file_capture_fatal(fixture_path, output, sizeof(output)) == 1,
              "The horizontal fixture should still fail on this harness's binary output");
  TEST_ASSERT(strstr(output, "horizontal runs are HDF5-only") != NULL,
              "The failure should be the binary-output rejection");
  TEST_ASSERT(strstr(output, "forest_chunks") == NULL,
              "A horizontal configuration should raise nothing about a valid chunk count");

  TEST_ASSERT(write_input_fixture(phase_two_path, sizeof(phase_two_path),
                                  "forest_chunks_horizontal_phase_two", "horizontal",
                                  "  forest_chunks: 2\n") == 0,
              "Should create a horizontal fixture with two chunks and the phase");
  TEST_ASSERT(add_post_snapshot_phase(phase_two_path) == 0, "Should add the post_snapshot phase");
  TEST_ASSERT(read_parameter_file_capture_fatal(phase_two_path, output, sizeof(output)) == 1,
              "The chunked snapshot-scope fixture should be rejected");
  TEST_ASSERT(strstr(output,
                     "modules.post_snapshot lists 1 module (first: 'sham_match_stellar_mass') "
                     "with input.forest_chunks 2") != NULL,
              "The rejection should name the phase, the module, the count and the chunk count");
  TEST_ASSERT(strstr(output, "needs forest_chunks: 1") != NULL,
              "The rejection should say the snapshot scope needs forest_chunks: 1");

  TEST_ASSERT(write_input_fixture(phase_one_path, sizeof(phase_one_path),
                                  "forest_chunks_horizontal_phase_one", "horizontal",
                                  "  forest_chunks: 1\n") == 0,
              "Should create a horizontal fixture with one chunk and the phase");
  TEST_ASSERT(add_post_snapshot_phase(phase_one_path) == 0, "Should add the post_snapshot phase");
  TEST_ASSERT(read_parameter_file_capture_fatal(phase_one_path, output, sizeof(output)) == 1,
              "The horizontal fixture should still fail on this harness's binary output");
  TEST_ASSERT(strstr(output, "horizontal runs are HDF5-only") != NULL,
              "The failure should be the binary-output rejection");
  TEST_ASSERT(strstr(output, "forest_chunks") == NULL && strstr(output, "post_snapshot") == NULL,
              "One chunk with the phase should raise nothing about the key or the phase");

  return TEST_PASS;
}

/**
 * @test    test_forest_chunks_rejects_malformed_values
 * @brief   Zero, negative, non-integer, non-scalar and overflowing values, and a
 *          misspelled key, are each rejected at configuration with a message
 *          naming the key.
 */
int test_forest_chunks_rejects_malformed_values(void) {
  static const struct {
    const char *label;
    const char *line;
    const char *message;
  } cases[] = {
      {"forest_chunks_zero", "  forest_chunks: 0\n",
       "input.forest_chunks must be a whole number from 1 to 2147483647, but it is 0; omit the "
       "key for one chunk"},
      {"forest_chunks_negative", "  forest_chunks: -1\n",
       "input.forest_chunks must be a whole number from 1 to 2147483647, but it is -1; omit the "
       "key for one chunk"},
      {"forest_chunks_word", "  forest_chunks: two\n",
       "input.forest_chunks must be a valid 64-bit integer"},
      {"forest_chunks_fraction", "  forest_chunks: 1.5\n",
       "input.forest_chunks must be a valid 64-bit integer"},
      {"forest_chunks_suffix", "  forest_chunks: 4mb\n",
       "input.forest_chunks must be a valid 64-bit integer"},
      {"forest_chunks_sequence", "  forest_chunks: [4]\n",
       "input.forest_chunks must be an integer scalar"},
      {"forest_chunks_overflow", "  forest_chunks: 2147483648\n",
       "input.forest_chunks must be a whole number from 1 to 2147483647, but it is 2147483648; "
       "omit the key for one chunk"},
      {"forest_chunks_misspelled", "  forest_chunk: 4\n", "Unknown key 'input.forest_chunk'"},
  };
  char fixture_path[MAX_STRING_LEN];

  for (size_t i = 0; i < sizeof(cases) / sizeof(cases[0]); i++) {
    TEST_ASSERT(write_input_fixture(fixture_path, sizeof(fixture_path), cases[i].label, "vertical",
                                    cases[i].line) == 0,
                "Should create the malformed-value fixture");
    const int result = read_parameter_file_fatal_message_contains(fixture_path, cases[i].message);
    TEST_ASSERT(result != -1, "The malformed-value child should not crash");
    TEST_ASSERT(result == 1, "A malformed input.forest_chunks should FATAL with a message "
                             "naming the key");
    printf("  %s -> rejected\n", cases[i].label);
  }

  return TEST_PASS;
}

/**
 * @test    test_seed_all_subhalos_is_parsed_and_reset
 * @brief   model.seed_all_subhalos: true is 1; false and an absent key are 0, whatever the
 *          previous parse in the same process set
 */
int test_seed_all_subhalos_is_parsed_and_reset(void) {
  const struct {
    const char *label;
    const char *model_line; /* replacement for the model: line, or NULL for the shared file */
    int expected;
  } parses[] = {
      {"seed_true", "model:\n  seed_all_subhalos: true\n", 1},
      {"seed_absent", NULL, 0},
      {"seed_true_again", "model:\n  seed_all_subhalos: true\n", 1},
      {"seed_false", "model:\n  seed_all_subhalos: false\n", 0},
  };
  char fixture_path[MAX_STRING_LEN];

  /* ===== SETUP ===== */
  setup_test();

  /* ===== EXECUTE / VALIDATE ===== */
  for (size_t i = 0; i < sizeof(parses) / sizeof(parses[0]); i++) {
    TEST_ASSERT(write_edited_run_fixture(
                    fixture_path, sizeof(fixture_path), parses[i].label, NULL,
                    parses[i].model_line == NULL ? NULL : "model:", parses[i].model_line) == 0,
                parses[i].label);
    read_parameter_file(fixture_path);
    TEST_ASSERT(MimicConfig.SeedAllSubhalos == parses[i].expected, parses[i].label);
  }

  /* ===== CLEANUP ===== */
  teardown_test();

  return TEST_PASS;
}

/**
 * @test    test_seed_all_subhalos_rejects_other_values
 * @brief   Any scalar but true or false is refused naming the key and the value, a non-scalar
 *          naming the key, and a misspelt key as unknown
 */
int test_seed_all_subhalos_rejects_other_values(void) {
  static const struct {
    const char *label;
    const char *model_line;
    const char *message;
  } cases[] = {
      {"seed_one", "model:\n  seed_all_subhalos: 1\n",
       "model.seed_all_subhalos must be true or false, got '1'"},
      {"seed_yes", "model:\n  seed_all_subhalos: yes\n",
       "model.seed_all_subhalos must be true or false, got 'yes'"},
      {"seed_capital", "model:\n  seed_all_subhalos: True\n",
       "model.seed_all_subhalos must be true or false, got 'True'"},
      {"seed_empty", "model:\n  seed_all_subhalos:\n",
       "model.seed_all_subhalos must be true or false, got ''"},
      {"seed_sequence", "model:\n  seed_all_subhalos: [true]\n",
       "model.seed_all_subhalos must be a scalar, true or false"},
      {"seed_mapping", "model:\n  seed_all_subhalos: {on: true}\n",
       "model.seed_all_subhalos must be a scalar, true or false"},
      {"seed_misspelt", "model:\n  seed_all_subhalo: true\n",
       "Unknown key 'model.seed_all_subhalo'"},
  };
  char fixture_path[MAX_STRING_LEN];

  for (size_t i = 0; i < sizeof(cases) / sizeof(cases[0]); i++) {
    TEST_ASSERT(write_edited_run_fixture(fixture_path, sizeof(fixture_path), cases[i].label, NULL,
                                         "model:", cases[i].model_line) == 0,
                cases[i].label);
    const int result = read_parameter_file_fatal_message_contains(fixture_path, cases[i].message);
    TEST_ASSERT(result != -1, cases[i].label);
    TEST_ASSERT(result == 1, cases[i].label);
  }

  return TEST_PASS;
}

/**
 * @brief   Main test runner
 *
 * Executes all test cases and reports results.
 */
int main(int argc, char **argv) {
  if (argc == 3 && strcmp(argv[1], "--expect-fatal") == 0) {
    setup_test();
    install_output_chunking_defaults_for_test();
    read_parameter_file(argv[2]);
    teardown_test();
    return 0;
  }

  if (argc == 4 && strcmp(argv[1], "--expect-fatal-ntask") == 0) {
    NTask = atoi(argv[2]);
    setup_test();
    install_output_chunking_defaults_for_test();
    read_parameter_file(argv[3]);
    teardown_test();
    return 0;
  }

  TestExecutablePath = argv[0];

  printf("%s", BLUE);
  printf("============================================================\n");
  printf("Test Suite: Parameter Parsing\n");
  printf("============================================================\n");
  printf("%s", NC);

  /* Initialize error handling for tests */
  initialize_error_handling(LOG_LEVEL_WARNING, NULL);

  /* Run all test cases */
  TEST_RUN(test_default_processing_order);
  TEST_RUN(test_explicit_vertical_processing_order);
  TEST_RUN(test_ntask_multi_accepts_horizontal_processing_order);
  TEST_RUN(test_ntask_multi_allows_vertical_processing_order);
  TEST_RUN(test_default_timestep_scheme);
  TEST_RUN(test_explicit_timestep_scheme);
  TEST_RUN(test_timestep_scheme_rejects_invalid_value);
  TEST_RUN(test_default_max_dynamic_substeps);
  TEST_RUN(test_explicit_max_dynamic_substeps);
  TEST_RUN(test_max_dynamic_substeps_rejects_invalid_value);
  TEST_RUN(test_min_dynamic_substeps_default_and_explicit);
  TEST_RUN(test_substep_keys_reject_out_of_range_values);
  TEST_RUN(test_repeated_keys_are_refused);
  TEST_RUN(test_malformed_run_structure_is_refused);
  TEST_RUN(test_model_parameter_rejects_non_finite_double);
  TEST_RUN(test_integer_parameters);
  TEST_RUN(test_float_parameters);
  TEST_RUN(test_string_parameters);
  TEST_RUN(test_cosmology_parameters);
  TEST_RUN(test_snapshot_list);
  TEST_RUN(test_output_chunking_defaults);
  TEST_RUN(test_output_chunking_parameters);
  TEST_RUN(test_output_chunking_accepts_zero_forests);
  TEST_RUN(test_simulation_output_chunking_defaults_and_run_override);
  TEST_RUN(test_output_chunking_rejects_bad_values);
  TEST_RUN(test_null_pre_timestep);
  TEST_RUN(test_tilde_post_timestep);
  TEST_RUN(test_null_phases_block);
  TEST_RUN(test_null_named_phase);
  TEST_RUN(test_retention_ceiling_defaults_to_none);
  TEST_RUN(test_retention_ceiling_is_parsed_in_bytes);
  TEST_RUN(test_retention_ceiling_rejected_for_vertical_runs);
  TEST_RUN(test_retention_ceiling_accepted_for_horizontal_runs);
  TEST_RUN(test_retention_ceiling_rejects_malformed_values);
  TEST_RUN(test_forest_chunks_defaults_to_one);
  TEST_RUN(test_forest_chunks_value_is_parsed);
  TEST_RUN(test_forest_chunks_rejected_for_vertical_runs);
  TEST_RUN(test_forest_chunks_accepted_for_horizontal_runs);
  TEST_RUN(test_forest_chunks_rejects_malformed_values);
  TEST_RUN(test_seed_all_subhalos_is_parsed_and_reset);
  TEST_RUN(test_seed_all_subhalos_rejects_other_values);
  TEST_RUN(test_yaml_line_declares_horizontal_forms);

  /* Print summary and return result */
  TEST_SUMMARY();
  return TEST_RESULT();
}
