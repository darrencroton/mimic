/**
 * @file    test_version_metadata.c
 * @brief   Unit tests for the run's version metadata file
 *
 * Validates: create_version_metadata() writes metadata/version_info.json and its `compiler` field
 * names the compiler that built the executable: "clang " followed by the compiler's own version
 * string under Clang (which also defines __GNUC__), "gcc " followed by the version under GCC; its
 * `libraries` object records libyaml, and HDF5 as a string when built with HDF5 and null otherwise.
 */

#include "../framework/test_framework.h"
#include "../../src/include/constants.h"
#include "../../src/util/error.h"
#include "../../src/util/version.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

/* Test statistics (required for TEST_RUN macro) */
static int passed = 0;
static int failed = 0;

/* The field's value from the JSON text, or NULL when the field is absent. */
static const char *compiler_field(const char *json, char *value, size_t size) {
  static const char key[] = "\"compiler\": \"";
  const char *start = strstr(json, key);
  if (start == NULL) {
    return NULL;
  }
  start += sizeof(key) - 1;
  const char *end = strchr(start, '"');
  if (end == NULL || (size_t)(end - start) >= size) {
    return NULL;
  }
  memcpy(value, start, (size_t)(end - start));
  value[end - start] = '\0';
  return value;
}

/* The text just after the key within the JSON text, or NULL when the key is absent. */
static const char *value_after(const char *json, const char *key) {
  const char *start = strstr(json, key);
  return start == NULL ? NULL : start + strlen(key);
}

/**
 * @test    test_metadata_names_the_building_compiler
 * @brief   The `compiler` field starts with the vendor that built this test, not a compatibility
 *          alias
 *
 * Expected: "clang " and the compiler's version string under Clang (never "gcc 4.2.1"), "gcc X.Y.Z"
 * under GCC; the `libraries` object records libyaml and the HDF5 version (null without HDF5)
 * Validates: get_compiler_info() and write_libraries() through create_version_metadata()
 */
int test_metadata_names_the_building_compiler(void) {
  /* ===== SETUP ===== */
  /* The writer takes an output directory of up to MAX_STRING_LEN - 1 characters, and each file
   * below adds at most a 32-character suffix to it; an overlong $TMPDIR leaves dir empty, which
   * mkdtemp rejects */
  char dir[MAX_STRING_LEN];
  test_temp_template(dir, sizeof dir, "mimic_version_metadata_XXXXXX");
  TEST_ASSERT(mkdtemp(dir) != NULL, "temporary directory must be created");
  char param_path[MAX_STRING_LEN + 32];
  char json_path[MAX_STRING_LEN + 32];
  char metadata_dir[MAX_STRING_LEN + 32];
  snprintf(param_path, sizeof(param_path), "%s/run.yaml", dir);
  snprintf(metadata_dir, sizeof(metadata_dir), "%s/metadata", dir);
  snprintf(json_path, sizeof(json_path), "%s/version_info.json", metadata_dir);
  FILE *param_file = fopen(param_path, "w");
  TEST_ASSERT(param_file != NULL, "parameter file must be created");
  fputs("model:\n  name: test\n", param_file);
  fclose(param_file);

  /* ===== EXECUTE ===== */
  int status = create_version_metadata(dir, param_path);

  char json[8192] = "";
  FILE *json_file = fopen(json_path, "r");
  int json_was_written = (json_file != NULL);
  if (json_was_written) {
    size_t n = fread(json, 1, sizeof(json) - 1, json_file);
    json[n] = '\0';
    fclose(json_file);
  }
  char value[512] = "";
  const char *compiler = compiler_field(json, value, sizeof(value));

  unlink(json_path);
  rmdir(metadata_dir);
  unlink(param_path);
  rmdir(dir);

  /* ===== VERIFY ===== */
  TEST_ASSERT(status == 0, "create_version_metadata must succeed");
  TEST_ASSERT(json_was_written, "version_info.json must be written");
  TEST_ASSERT(compiler != NULL, "version_info.json must carry a compiler field");
#if defined(__clang__)
  TEST_ASSERT(strncmp(compiler, "clang ", 6) == 0, "a Clang build must record 'clang '");
  TEST_ASSERT(strstr(compiler, __clang_version__) != NULL,
              "a Clang build must record the compiler's own version string");
#elif defined(__GNUC__)
  char expected[64];
  snprintf(expected, sizeof(expected), "gcc %d.%d.%d", __GNUC__, __GNUC_MINOR__,
           __GNUC_PATCHLEVEL__);
  TEST_ASSERT(strcmp(compiler, expected) == 0, "a GCC build must record 'gcc X.Y.Z'");
#else
  TEST_ASSERT(strcmp(compiler, "unknown") == 0, "an unrecognised compiler must record 'unknown'");
#endif

  /* The libraries object sits right after the compiler field */
  const char *libyaml = value_after(json, "\"libraries\": {\n    \"libyaml\": ");
  const char *hdf5 = value_after(json, "\"hdf5\": ");
  TEST_ASSERT(libyaml != NULL, "version_info.json must carry a libraries object with libyaml");
  TEST_ASSERT(libyaml[0] == '"' && libyaml[1] != '"', "libyaml must be a non-empty string");
  TEST_ASSERT(hdf5 != NULL, "the libraries object must carry an hdf5 field");
#ifdef HDF5
  TEST_ASSERT(hdf5[0] == '"' && hdf5[1] != '"', "an HDF5 build must record the HDF5 version");
#else
  TEST_ASSERT(strncmp(hdf5, "null", 4) == 0, "a build without HDF5 must record null");
#endif

  return TEST_PASS;
}

/**
 * @brief   Main test runner
 */
int main(void) {
  printf("%s", BLUE);
  printf("============================================================\n");
  printf("Test Suite: Version Metadata\n");
  printf("============================================================\n");
  printf("%s\n", NC);

  initialize_error_handling(LOG_LEVEL_DEBUG, NULL);

  TEST_RUN(test_metadata_names_the_building_compiler);

  TEST_SUMMARY();
  return TEST_RESULT();
}
