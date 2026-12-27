/**
 * @file    read_parameter_file.c
 * @brief   YAML parameter file parser using libyaml DOM API
 *
 * Reads YAML configuration files using libyaml's document API (DOM-style).
 * This provides simple tree navigation for configuration parsing.
 *
 * Structure: YAML file -> Document tree -> Navigate sections -> Extract values
 */

#include <ctype.h>
#include <errno.h>
#include <inttypes.h>
#include <limits.h>
#include <stdarg.h>
#include <stddef.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h> /* strcasecmp */
#include <yaml.h>

#include "config.h"
#include "constants.h"
#include "error.h"
#include "globals.h"
#include "memory.h"          /* For mymalloc_cat, myfree */
#include "module_registry.h" /* PhaseModuleConfig and processing-mode helpers */
#include "numeric.h"
#include "proto.h"
#include "rate_integrator.h"   /* enum RateScheme, RATE_DEFAULT_*, RATE_MIN_REJECTIONS_PER_STEP */
#include "horizontal/reader.h" /* horizontal_reader_lookup, struct HorizontalReader */
#include "output/util.h"       /* BINARY_REDSHIFT_FORMAT */
#include "vertical/forest_distribution.h" /* forest_distribution_scheme_from_string */
#include "vertical/reader.h"              /* vertical_reader_lookup, struct VerticalReader */
#include "types.h"
#include "generated/unit_registry.h" /* mimic_unit_label_cgs / mimic_unit_label_h_convention */

#ifndef MIMIC_COMPILED_MODEL
#error                                                                                             \
    "MIMIC_COMPILED_MODEL must be set at compile time via -DMIMIC_COMPILED_MODEL=<name>. Use make MODEL=<name>."
#endif

#ifndef MIMIC_COMPILED_MODEL_PATH
#error                                                                                             \
    "MIMIC_COMPILED_MODEL_PATH must be set at compile time via -DMIMIC_COMPILED_MODEL_PATH=<path>. Use make MODEL=<name>."
#endif

#ifndef MIMIC_COMPILED_SIMULATION
#error                                                                                             \
    "MIMIC_COMPILED_SIMULATION must be set at compile time via -DMIMIC_COMPILED_SIMULATION=<name>. Use make SIMULATION=<name>."
#endif

/* Bytes per MB of input.retention_memory_ceiling_mb. 1024^2, matching the other
   _mb run-file key (output.target_file_size_mb); defined here rather than in
   constants.h because this parser is the key's only reader. */
#define RETENTION_CEILING_BYTES_PER_MB (1024LL * 1024LL)

/* Helper functions for DOM navigation */
static yaml_node_t *get_mapping_value(yaml_document_t *doc, yaml_node_t *mapping, const char *key);
static const char *get_scalar_value(yaml_node_t *node);
static int is_yaml_null(const yaml_node_t *node);
static const char *first_unknown_key(yaml_document_t *doc, yaml_node_t *mapping, const char *where,
                                     const char *const *valid_keys, size_t num_valid_keys);
static void reject_unknown_keys(yaml_document_t *doc, yaml_node_t *mapping,
                                const char *section_name, const char *const *valid_keys,
                                size_t num_valid_keys);
static yaml_node_t *get_section(yaml_document_t *doc, yaml_node_t *mapping, const char *key,
                                const char *name);
static const char *get_text_value(yaml_document_t *doc, yaml_node_t *mapping, const char *key,
                                  const char *name);
static void copy_config_string(char *dst, const char *key, const char *value);
static int64_t get_target_file_size_bytes(yaml_node_t *node);
static int get_strict_int_value(yaml_node_t *node, const char *field_name);
static int64_t get_strict_int64_value(yaml_node_t *node, const char *field_name);
static double get_strict_double_value(yaml_node_t *node, const char *field_name);
static double get_unit_scalar_value(yaml_document_t *doc, yaml_node_t *node, const char *field_name,
                                    const char *reference_label);
static void parse_output_section(yaml_document_t *doc, yaml_node_t *section);
static void parse_input_section(yaml_document_t *doc, yaml_node_t *section);
static void parse_model_section(yaml_document_t *doc, yaml_node_t *section);
static void parse_simulation_section(yaml_document_t *doc, yaml_node_t *section);
static void parse_plotting_section(yaml_document_t *doc, yaml_node_t *section);
static void parse_modules_section(yaml_document_t *doc, yaml_node_t *section);
static void validate_and_postprocess(void);
static void parse_simulation_config_file(const char *fname);
static void validate_output_snapshots(void);
static void validate_binary_output_names(void);
static enum InputProcessingOrder parse_processing_order(const char *value);
static enum TimestepScheme parse_timestep_scheme(const char *value);
static void validate_substep_count(const char *key, int value);
static void resolve_config_path(const char *path, const char *param_file, char *resolved,
                                size_t resolved_size);
static int file_exists_readable(const char *path);
static void set_model_package_paths(void);
static void set_simulation_package_paths(void);
static void set_default_simulation_config_path(const char *param_file, yaml_document_t *doc,
                                               yaml_node_t *simulation_section);

/**
 * @brief   Bundled handles for one loaded YAML document.
 *
 * yaml_file_open() fills all four fields (fatal on any failure), and
 * yaml_file_close() releases them. The root node is guaranteed to be a
 * mapping.
 */
struct YamlFile {
  FILE *fh;
  yaml_parser_t parser;
  yaml_document_t document;
  yaml_node_t *root;
};

/* Size of the buffer holding a mapping's path in a repeated-key refusal; a deeper path is cut */
#define YAML_KEY_PATH_SIZE 512

/**
 * @brief   Refuse a repeated key in every mapping reachable from @p node
 *
 * get_mapping_value() returns the first of two equal keys, while PyYAML, which the
 * test gates, the bench and the plotting system read a run file with, keeps the
 * last, so a file with a repeated key would mean one thing to the run and another
 * to the tools around it. Two scalar keys of one mapping are equal when they are
 * equal as C strings, which is how get_mapping_value() and every parser that copies
 * a key compare them. Each node is checked once, so a mapping an alias reaches again (an alias to
 * an enclosing node included) ends the walk there.
 *
 * @param   doc      Loaded document
 * @param   node     Node to check, with everything below it
 * @param   path     Path of @p node, "" for the root (e.g. "modules.parameters",
 *                   "modules.pre_timestep[0]"); extended while descending and restored
 *                   before returning. YAML_KEY_PATH_SIZE bytes.
 * @param   visited  One flag per document node, in document order
 * @param   what     Kind of file, for the message (e.g. "parameter file")
 * @param   fname    Path of the file, for the message
 */
static void refuse_repeated_keys(yaml_document_t *doc, yaml_node_t *node, char *path,
                                 unsigned char *visited, const char *what, const char *fname) {
  if (node == NULL || visited[node - doc->nodes.start]) {
    return;
  }
  visited[node - doc->nodes.start] = 1;

  const size_t length = strlen(path);
  if (node->type == YAML_SEQUENCE_NODE) {
    size_t index = 0;
    for (yaml_node_item_t *item = node->data.sequence.items.start;
         item < node->data.sequence.items.top; item++, index++) {
      snprintf(path + length, YAML_KEY_PATH_SIZE - length, "[%zu]", index);
      refuse_repeated_keys(doc, yaml_document_get_node(doc, *item), path, visited, what, fname);
      path[length] = '\0';
    }
    return;
  }
  if (node->type != YAML_MAPPING_NODE) {
    return;
  }

  for (yaml_node_pair_t *pair = node->data.mapping.pairs.start; pair < node->data.mapping.pairs.top;
       pair++) {
    yaml_node_t *key = yaml_document_get_node(doc, pair->key);
    if (key == NULL || key->type != YAML_SCALAR_NODE) {
      continue;
    }
    for (yaml_node_pair_t *earlier = node->data.mapping.pairs.start; earlier < pair; earlier++) {
      yaml_node_t *earlier_key = yaml_document_get_node(doc, earlier->key);
      if (earlier_key != NULL && earlier_key->type == YAML_SCALAR_NODE &&
          strcmp((const char *)earlier_key->data.scalar.value,
                 (const char *)key->data.scalar.value) == 0) {
        if (length == 0) {
          FATAL_ERROR("%s '%s': key '%s' appears more than once at the top level (Mimic would "
                      "read the first and the Python tools the last)",
                      what, fname, (const char *)key->data.scalar.value);
        }
        FATAL_ERROR("%s '%s': key '%s' appears more than once in mapping '%s' (Mimic would read "
                    "the first and the Python tools the last)",
                    what, fname, (const char *)key->data.scalar.value, path);
      }
    }
  }

  for (yaml_node_pair_t *pair = node->data.mapping.pairs.start; pair < node->data.mapping.pairs.top;
       pair++) {
    yaml_node_t *key = yaml_document_get_node(doc, pair->key);
    const char *name = get_scalar_value(key);
    snprintf(path + length, YAML_KEY_PATH_SIZE - length, "%s%s", length > 0 ? "." : "",
             name != NULL ? name : "?");
    refuse_repeated_keys(doc, key, path, visited, what, fname);
    refuse_repeated_keys(doc, yaml_document_get_node(doc, pair->value), path, visited, what, fname);
    path[length] = '\0';
  }
}

/**
 * @brief   Open, load and check one YAML file through libyaml's document API
 *
 * Fatal when the file cannot be opened or parsed, when its root is not a mapping,
 * when any mapping in it repeats a key (refuse_repeated_keys()), so every value
 * read afterwards is the only one of its name in its mapping, and when the root
 * has a key that is not one of @p valid_keys.
 *
 * @param   yf      Handles to fill; release them with yaml_file_close()
 * @param   fname   Path of the file
 * @param   what    Kind of file, for messages (e.g. "parameter file")
 * @param   valid_keys      Accepted top-level keys
 * @param   num_valid_keys  Length of @p valid_keys
 */
static void yaml_file_open(struct YamlFile *yf, const char *fname, const char *what,
                           const char *const *valid_keys, size_t num_valid_keys) {
  yf->fh = fopen(fname, "r");
  if (!yf->fh) {
    FATAL_ERROR("Cannot open %s '%s'", what, fname);
  }

  if (!yaml_parser_initialize(&yf->parser)) {
    FATAL_ERROR("Failed to initialize YAML parser for '%s'", fname);
  }

  yaml_parser_set_input_file(&yf->parser, yf->fh);

  if (!yaml_parser_load(&yf->parser, &yf->document)) {
    FATAL_ERROR("YAML parse error in %s '%s' at line %zu: %s", what, fname,
                yf->parser.problem_mark.line + 1, yf->parser.problem);
  }

  yf->root = yaml_document_get_root_node(&yf->document);
  if (!yf->root || yf->root->type != YAML_MAPPING_NODE) {
    FATAL_ERROR("%s '%s': YAML root must be a mapping", what, fname);
  }

  const size_t node_count = (size_t)(yf->document.nodes.top - yf->document.nodes.start);
  unsigned char *visited = mymalloc_cat(node_count, MEM_UTILITY); /* fatal on failure */
  memset(visited, 0, node_count);
  char path[YAML_KEY_PATH_SIZE] = "";
  refuse_repeated_keys(&yf->document, yf->root, path, visited, what, fname);
  myfree(visited);

  const char *unknown =
      first_unknown_key(&yf->document, yf->root, fname, valid_keys, num_valid_keys);
  if (unknown != NULL) {
    FATAL_ERROR("%s '%s': unknown top-level key '%s'", what, fname, unknown);
  }
}

static void yaml_file_close(struct YamlFile *yf) {
  yaml_document_delete(&yf->document);
  yaml_parser_delete(&yf->parser);
  fclose(yf->fh);
}

/* Set when input.processing_order is assigned from either the simulation
   config or the run file (parse_input_section() below). Reset alongside
   MimicConfig.ProcessingOrder's own seed, once per read_parameter_file() call,
   so the reader/order compatibility message can tell an explicitly configured
   value from the internal vertical seed. */
static int ProcessingOrderConfigured = 0;

/**
 * @brief   Read and parse YAML parameter file
 *
 * @param   fname   Path to YAML parameter file
 *
 * Uses libyaml's document API to load the entire YAML file into a DOM tree,
 * then navigates the tree to extract configuration values.
 */
void read_parameter_file(const char *fname) {
  struct YamlFile yf;
  static const char *const valid_keys[] = {"simulation",
                                           "output",
                                           "input",
                                           "model",
                                           "plotting",
                                           "modules",
                                           "SubSteps",
                                           "TimestepScheme",
                                           "MinDynamicSubsteps",
                                           "MaxDynamicSubsteps"};

  VERBOSE_LOG("Reading YAML parameter file: %s", fname);

  yaml_file_open(&yf, fname, "parameter file", valid_keys,
                 sizeof(valid_keys) / sizeof(valid_keys[0]));
  yaml_document_t *document = &yf.document;
  yaml_node_t *root = yf.root;

  yaml_node_t *section;
  yaml_node_t *node;

  /* Seeded exactly once, before either parse_simulation_section() pass, so a
     value declared by the simulation package survives a run file that omits the
     key and an explicit run-file value still wins. */
  MimicConfig.UniqueGalaxyIDMultiplier = (int64_t)TREE_MUL_FAC;

  /* Seeded for the same reason: these three are assigned only when their key is
     present, so without a seed each carries whatever a previous parse left
     behind. A production run parses once into a zero-initialised MimicConfig, so
     this changes nothing there; it makes a second parse in the same process
     (every core unit test) independent of the first. */
  MimicConfig.ProcessingOrder = (int)INPUT_PROCESSING_ORDER_VERTICAL;
  MimicConfig.vertical_reader = NULL;
  MimicConfig.horizontal_reader = NULL;
  ProcessingOrderConfigured = 0;

  /* Seeded for the same reason: absent from both files means no ceiling. */
  MimicConfig.RetentionMemoryCeiling = 0;

  /* Absent from both files means one chunk (the task sweeps its whole range). */
  MimicConfig.ForestChunks = 1;

  /* Absent means new galaxies on FoF centrals only. */
  MimicConfig.SeedAllSubhalos = 0;

  /*
   * Load order: simulation config file first (provides defaults), then all
   * sections from the run file (may override those defaults). This means any
   * field present in both files takes the value from the run file.
   *
   * The default simulation config is derived from simulation.name. A run file
   * may still point simulation.config at a smaller fixture or alternate input
   * range while keeping the compiled simulation property package fixed.
   */
  section = get_section(document, root, "simulation", "simulation");
  if (section) {
    set_default_simulation_config_path(fname, document, section);
    if (strlen(MimicConfig.SimulationConfigPath) > 0) {
      parse_simulation_config_file(MimicConfig.SimulationConfigPath);
    }
  }

  section = get_section(document, root, "output", "output");
  if (section)
    parse_output_section(document, section);

  section = get_section(document, root, "input", "input");
  if (section)
    parse_input_section(document, section);

  section = get_section(document, root, "model", "model");
  if (section)
    parse_model_section(document, section);

  section = get_section(document, root, "simulation", "simulation");
  if (section)
    parse_simulation_section(document, section);

  section = get_section(document, root, "plotting", "plotting");
  if (section)
    parse_plotting_section(document, section);

  /* Parse SubSteps (top-level parameter) */
  node = get_mapping_value(document, root, "SubSteps");
  if (node) {
    MimicConfig.SubSteps = get_strict_int_value(node, "SubSteps");
    validate_substep_count("SubSteps", MimicConfig.SubSteps);
    DEBUG_LOG("SubSteps = %d", MimicConfig.SubSteps);
  } else {
    MimicConfig.SubSteps = 1; /* Default: no sub-stepping */
  }

  /* Parse TimestepScheme (top-level parameter) */
  node = get_mapping_value(document, root, "TimestepScheme");
  if (node) {
    const char *str = get_scalar_value(node);
    if (str == NULL) {
      FATAL_ERROR("TimestepScheme must be a scalar string");
    }
    MimicConfig.TimestepScheme = parse_timestep_scheme(str);
    DEBUG_LOG("TimestepScheme = %s", timestep_scheme_name(MimicConfig.TimestepScheme));
  } else {
    MimicConfig.TimestepScheme = TIMESTEP_SCHEME_FIXED;
  }

  /* Parse MinDynamicSubsteps (top-level parameter; only meaningful for TimestepScheme=dynamic) */
  node = get_mapping_value(document, root, "MinDynamicSubsteps");
  if (node) {
    MimicConfig.MinDynamicSubsteps = get_strict_int_value(node, "MinDynamicSubsteps");
    validate_substep_count("MinDynamicSubsteps", MimicConfig.MinDynamicSubsteps);
    DEBUG_LOG("MinDynamicSubsteps = %d", MimicConfig.MinDynamicSubsteps);
  } else {
    MimicConfig.MinDynamicSubsteps = DEFAULT_MIN_DYNAMIC_SUBSTEPS;
  }

  /* Parse MaxDynamicSubsteps (top-level parameter; only meaningful for TimestepScheme=dynamic) */
  node = get_mapping_value(document, root, "MaxDynamicSubsteps");
  if (node) {
    MimicConfig.MaxDynamicSubsteps = get_strict_int_value(node, "MaxDynamicSubsteps");
    validate_substep_count("MaxDynamicSubsteps", MimicConfig.MaxDynamicSubsteps);
    DEBUG_LOG("MaxDynamicSubsteps = %d", MimicConfig.MaxDynamicSubsteps);
  } else {
    MimicConfig.MaxDynamicSubsteps = DEFAULT_MAX_DYNAMIC_SUBSTEPS;
  }
  if (MimicConfig.MinDynamicSubsteps > MimicConfig.MaxDynamicSubsteps) {
    FATAL_ERROR("MinDynamicSubsteps (%d) must be <= MaxDynamicSubsteps (%d)",
                MimicConfig.MinDynamicSubsteps, MimicConfig.MaxDynamicSubsteps);
  }

  section = get_section(document, root, "modules", "modules");
  if (section)
    parse_modules_section(document, section);

  yaml_file_close(&yf);

  /* Validate and post-process */
  validate_and_postprocess();

  VERBOSE_LOG("Parameter file '%s' read successfully", fname);
}

/**
 * @brief   Get value node for a key in a mapping
 *
 * @param   doc      YAML document
 * @param   mapping  Mapping node to search
 * @param   key      Key to find
 * @return  Value node, or NULL if not found
 */
static yaml_node_t *get_mapping_value(yaml_document_t *doc, yaml_node_t *mapping, const char *key) {
  if (!mapping || mapping->type != YAML_MAPPING_NODE) {
    return NULL;
  }

  yaml_node_pair_t *pair;
  for (pair = mapping->data.mapping.pairs.start; pair < mapping->data.mapping.pairs.top; pair++) {
    yaml_node_t *key_node = yaml_document_get_node(doc, pair->key);
    if (key_node && key_node->type == YAML_SCALAR_NODE) {
      if (strcmp((char *)key_node->data.scalar.value, key) == 0) {
        return yaml_document_get_node(doc, pair->value);
      }
    }
  }
  return NULL;
}

/**
 * @brief   Get scalar value as string
 */
static const char *get_scalar_value(yaml_node_t *node) {
  if (!node || node->type != YAML_SCALAR_NODE) {
    return NULL;
  }
  return (const char *)node->data.scalar.value;
}

/**
 * @brief   Return 1 if node represents a YAML null value.
 *
 * Covers absent keys (NULL pointer), bare keys with no value (empty scalar),
 * and the explicit YAML null representations "null", "Null", "NULL" and "~". All are
 * semantically equivalent to "no value" and should be treated identically.
 */
static int is_yaml_null(const yaml_node_t *node) {
  if (!node)
    return 1;
  if (node->type != YAML_SCALAR_NODE)
    return 0;
  const char *val = (const char *)node->data.scalar.value;
  return !val || val[0] == '\0' || strcmp(val, "null") == 0 || strcmp(val, "Null") == 0 ||
         strcmp(val, "NULL") == 0 || strcmp(val, "~") == 0;
}

/**
 * @brief   First key of @p mapping that is not one of @p valid_keys, or NULL
 *
 * Fatal on a key that is not a scalar, which can name nothing in a fixed schema.
 * @p where names the mapping, or the file for its root, in that message. A node
 * that is not a mapping has no keys.
 */
static const char *first_unknown_key(yaml_document_t *doc, yaml_node_t *mapping, const char *where,
                                     const char *const *valid_keys, size_t num_valid_keys) {
  if (!mapping || mapping->type != YAML_MAPPING_NODE) {
    return NULL;
  }

  for (yaml_node_pair_t *pair = mapping->data.mapping.pairs.start;
       pair < mapping->data.mapping.pairs.top; pair++) {
    const char *key = get_scalar_value(yaml_document_get_node(doc, pair->key));
    int known = 0;

    if (key == NULL) {
      FATAL_ERROR("%s has a key that is not a scalar", where);
    }

    for (size_t i = 0; i < num_valid_keys; i++) {
      if (strcmp(key, valid_keys[i]) == 0) {
        known = 1;
        break;
      }
    }

    if (!known) {
      return key;
    }
  }
  return NULL;
}

/**
 * @brief   Reject unknown keys in sections whose schema is fixed.
 */
static void reject_unknown_keys(yaml_document_t *doc, yaml_node_t *mapping,
                                const char *section_name, const char *const *valid_keys,
                                size_t num_valid_keys) {
  const char *key = first_unknown_key(doc, mapping, section_name, valid_keys, num_valid_keys);
  if (key != NULL) {
    FATAL_ERROR("Unknown key '%s.%s'", section_name, key);
  }
}

/**
 * @brief   The mapping under @p key, or NULL when the key is absent or null
 *
 * Fatal when the value is anything else, which would otherwise be read as empty.
 *
 * @param   name    Full key name, for the message
 */
static yaml_node_t *get_section(yaml_document_t *doc, yaml_node_t *mapping, const char *key,
                                const char *name) {
  yaml_node_t *section = get_mapping_value(doc, mapping, key);
  if (is_yaml_null(section)) {
    return NULL;
  }
  if (section->type != YAML_MAPPING_NODE) {
    FATAL_ERROR("%s must be a mapping of keys and values", name);
  }
  return section;
}

/**
 * @brief   The text under @p key, or NULL when the key is absent
 *
 * Fatal on a list or mapping, which would otherwise leave the default in force.
 *
 * @param   name    Full key name, for the message
 */
static const char *get_text_value(yaml_document_t *doc, yaml_node_t *mapping, const char *key,
                                  const char *name) {
  yaml_node_t *node = get_mapping_value(doc, mapping, key);
  if (node == NULL) {
    return NULL;
  }
  if (node->type != YAML_SCALAR_NODE) {
    FATAL_ERROR("%s must be a scalar, not a list or mapping", name);
  }
  return get_scalar_value(node);
}

/**
 * @brief   Copy a run-file string into a MAX_STRING_LEN field; fatal if it does not fit
 */
static void copy_config_string(char *dst, const char *key, const char *value) {
  const size_t length = strlen(value);
  if (length >= MAX_STRING_LEN) {
    FATAL_ERROR("%s is %zu bytes long; the limit is %d", key, length, MAX_STRING_LEN - 1);
  }
  memcpy(dst, value, length + 1);
}

/**
 * @brief   Check whether a file can be opened for reading.
 */
static int file_exists_readable(const char *path) {
  FILE *fh = fopen(path, "r");
  if (!fh) {
    return 0;
  }
  fclose(fh);
  return 1;
}

static enum InputProcessingOrder parse_processing_order(const char *value) {
  if (strcasecmp(value, "vertical") == 0) {
    return INPUT_PROCESSING_ORDER_VERTICAL;
  }
  if (strcasecmp(value, "horizontal") == 0) {
    return INPUT_PROCESSING_ORDER_HORIZONTAL;
  }

  FATAL_ERROR("Unknown input.processing_order '%s'. Valid values are vertical, "
              "horizontal.",
              value);
  return INPUT_PROCESSING_ORDER_VERTICAL; /* unreachable */
}

const char *timestep_scheme_name(enum TimestepScheme scheme) {
  switch (scheme) {
  case TIMESTEP_SCHEME_FIXED:
    return "fixed";
  case TIMESTEP_SCHEME_DYNAMIC:
    return "dynamic";
  default:
    return "unknown";
  }
}

/**
 * @brief   Refuse a substep count outside [1, MAX_SUBSTEPS_PER_SNAPSHOT]
 *
 * @param   key     Run-file key, named in the message
 * @param   value   Parsed value
 */
static void validate_substep_count(const char *key, int value) {
  if (value < 1) {
    FATAL_ERROR("%s must be >= 1, got %d", key, value);
  }
  if (value > MAX_SUBSTEPS_PER_SNAPSHOT) {
    FATAL_ERROR("%s must be <= %d, got %d", key, MAX_SUBSTEPS_PER_SNAPSHOT, value);
  }
}

static enum TimestepScheme parse_timestep_scheme(const char *value) {
  if (strcasecmp(value, "fixed") == 0) {
    return TIMESTEP_SCHEME_FIXED;
  }
  if (strcasecmp(value, "dynamic") == 0) {
    return TIMESTEP_SCHEME_DYNAMIC;
  }

  FATAL_ERROR("Unknown TimestepScheme '%s'. Valid values are fixed, dynamic.", value);
  return TIMESTEP_SCHEME_FIXED; /* unreachable */
}

/** @brief Format a path and fail if it does not fit the destination */
static void snprintf_path(char *dst, size_t size, const char *what, const char *fmt, ...) {
  va_list ap;
  int written;

  va_start(ap, fmt);
  written = vsnprintf(dst, size, fmt, ap);
  va_end(ap);

  if (written < 0 || (size_t)written >= size) {
    FATAL_ERROR("Path too long while resolving '%s'", what);
  }
}

/**
 * @brief   Resolve a run-file path with param-file-relative fallback.
 *
 * Absolute paths are used as-is. Relative paths are first tried exactly as
 * provided (normally repository-root-relative because runs are launched from
 * the repo root), then relative to the parameter file's parent directory. The
 * returned path is stored for metadata copying and later diagnostics.
 */
static void resolve_config_path(const char *path, const char *param_file, char *resolved,
                                size_t resolved_size) {
  const char *last_slash;
  char param_dir[MAX_STRING_LEN];

  if (path == NULL || path[0] == '\0') {
    resolved[0] = '\0';
    return;
  }

  /* Absolute paths and paths that already resolve are used as-is. */
  if (path[0] == '/' || file_exists_readable(path)) {
    snprintf_path(resolved, resolved_size, path, "%s", path);
    return;
  }

  /* Fall back to a path relative to the parameter file's directory. */
  last_slash = strrchr(param_file, '/');
  if (last_slash == NULL) {
    snprintf_path(resolved, resolved_size, path, "%s", path);
    return;
  }

  snprintf_path(param_dir, sizeof(param_dir), param_file, "%.*s", (int)(last_slash - param_file),
                param_file);
  snprintf_path(resolved, resolved_size, path, "%s/%s", param_dir, path);
}

/**
 * @brief   Derive model-owned package paths from the selected model name.
 */
static void set_model_package_paths(void) {
  if (strlen(MimicConfig.ModelName) == 0) {
    return;
  }

  snprintf_path(MimicConfig.ModelPath, sizeof(MimicConfig.ModelPath), "model.path", "models/%s",
                MimicConfig.ModelName);
  snprintf_path(MimicConfig.ModelPropertiesPath, sizeof(MimicConfig.ModelPropertiesPath),
                "model.model_properties", "%s/model_properties.yaml", MimicConfig.ModelPath);
}

/**
 * @brief   Derive simulation-owned package paths from the selected simulation.
 */
static void set_simulation_package_paths(void) {
  if (strlen(MimicConfig.SimulationName) == 0) {
    return;
  }

  snprintf_path(MimicConfig.SimulationPath, sizeof(MimicConfig.SimulationPath), "simulation.path",
                "simulations/%s", MimicConfig.SimulationName);
  snprintf_path(MimicConfig.SimulationHaloPropertiesPath,
                sizeof(MimicConfig.SimulationHaloPropertiesPath), "simulation.halo_properties",
                "%s/halo_properties.yaml", MimicConfig.SimulationPath);
}

/**
 * @brief   Resolve the simulation config path before loading simulation defaults.
 */
static void set_default_simulation_config_path(const char *param_file, yaml_document_t *doc,
                                               yaml_node_t *simulation_section) {
  const char *str;
  char default_path[MAX_STRING_LEN];

  str = get_text_value(doc, simulation_section, "name", "simulation.name");
  if (str != NULL) {
    copy_config_string(MimicConfig.SimulationName, "simulation.name", str);
    set_simulation_package_paths();
  }

  str = get_text_value(doc, simulation_section, "config", "simulation.config");
  if (str != NULL) {
    resolve_config_path(str, param_file, MimicConfig.SimulationConfigPath,
                        sizeof(MimicConfig.SimulationConfigPath));
    return;
  }

  if (strlen(MimicConfig.SimulationName) == 0) {
    return;
  }

  snprintf_path(default_path, sizeof(default_path), "simulation.config", "%s/simulation_info.yaml",
                MimicConfig.SimulationPath);
  resolve_config_path(default_path, param_file, MimicConfig.SimulationConfigPath,
                      sizeof(MimicConfig.SimulationConfigPath));
}

/**
 * @brief   Get scalar value as integer, rejecting malformed input.
 */
static int get_strict_int_value(yaml_node_t *node, const char *field_name) {
  const char *str = get_scalar_value(node);
  char *endptr;
  long value;

  if (str == NULL) {
    FATAL_ERROR("%s must be an integer scalar", field_name);
  }

  errno = 0;
  value = strtol(str, &endptr, 10);
  if (str == endptr || errno != 0 || value < INT_MIN || value > INT_MAX) {
    FATAL_ERROR("%s must be a valid integer", field_name);
  }

  while (isspace((unsigned char)*endptr)) {
    endptr++;
  }
  if (*endptr != '\0') {
    FATAL_ERROR("%s must be a valid integer", field_name);
  }

  return (int)value;
}

/**
 * @brief   Get scalar value as int64_t, rejecting malformed input.
 */
static int64_t get_strict_int64_value(yaml_node_t *node, const char *field_name) {
  const char *str = get_scalar_value(node);
  char *endptr;
  long long value;

  if (str == NULL) {
    FATAL_ERROR("%s must be an integer scalar", field_name);
  }

  errno = 0;
  value = strtoll(str, &endptr, 10);
  if (str == endptr || errno != 0) {
    FATAL_ERROR("%s must be a valid 64-bit integer", field_name);
  }

  while (isspace((unsigned char)*endptr)) {
    endptr++;
  }
  if (*endptr != '\0') {
    FATAL_ERROR("%s must be a valid 64-bit integer", field_name);
  }

  return (int64_t)value;
}

/**
 * @brief   Get scalar value as double, rejecting malformed input.
 */
static double get_strict_double_value(yaml_node_t *node, const char *field_name) {
  const char *str = get_scalar_value(node);
  char *endptr;
  double value;

  if (str == NULL) {
    FATAL_ERROR("%s must be a numeric scalar", field_name);
  }

  errno = 0;
  value = strtod(str, &endptr);
  if (str == endptr || errno != 0 || !isfinite(value)) {
    FATAL_ERROR("%s must be a valid finite number", field_name);
  }

  while (isspace((unsigned char)*endptr)) {
    endptr++;
  }
  if (*endptr != '\0') {
    FATAL_ERROR("%s must be a valid finite number", field_name);
  }

  return value;
}

static double unit_label_cgs(const char *label, const char *field_name) {
  const double cgs = mimic_unit_label_cgs(label);
  if (cgs < 0.0)
    FATAL_ERROR("%s has unsupported units '%s'", field_name, label);
  return cgs;
}

static const char *unit_label_h_convention(const char *label, const char *field_name) {
  const char *h_convention = mimic_unit_label_h_convention(label);
  if (h_convention == NULL)
    FATAL_ERROR("%s has unsupported units '%s'", field_name, label);
  return h_convention;
}

static const char *unit_label_dimension(const char *label, const char *field_name) {
  const char *dimension = mimic_unit_label_dimension(label);
  if (dimension == NULL)
    FATAL_ERROR("%s has unsupported units '%s'", field_name, label);
  return dimension;
}

static double convert_unit_scalar(double value, const char *units, const char *h_convention,
                                  const char *reference_label, const char *field_name) {
  /* The reference label comes from this file, not from the run file. Naming the
   * user's field as the subject of a reference-side lookup failure would blame
   * their input for a maintainer's misconfiguration. */
  char reference_subject[MAX_STRING_LEN];
  snprintf(reference_subject, sizeof(reference_subject), "reference basis for %s", field_name);

  const char *source_dimension = unit_label_dimension(units, field_name);
  const char *target_dimension = unit_label_dimension(reference_label, reference_subject);

  if (strcmp(source_dimension, target_dimension) != 0) {
    FATAL_ERROR("%s has units '%s' with dimension '%s', but the reference units '%s' require "
                "dimension '%s'",
                field_name, units, source_dimension, reference_label, target_dimension);
  }

  const double source_cgs = unit_label_cgs(units, field_name);
  const double target_cgs = unit_label_cgs(reference_label, reference_subject);
  const char *target_h_convention = unit_label_h_convention(reference_label, reference_subject);
  double factor = source_cgs / target_cgs;

  if (strcmp(h_convention, target_h_convention) != 0) {
    if (strcmp(h_convention, "none") == 0 || strcmp(target_h_convention, "none") == 0) {
      FATAL_ERROR("%s cannot convert between h-independent and h-dependent conventions",
                  field_name);
    }

    if (strcmp(target_h_convention, "carried") == 0)
      factor *= MimicConfig.Hubble_h;
    else
      factor /= MimicConfig.Hubble_h;
  }

  return value * factor;
}

static double get_unit_scalar_value(yaml_document_t *doc, yaml_node_t *node, const char *field_name,
                                    const char *reference_label) {
  yaml_node_t *value_node, *units_node, *h_node;
  const char *units, *h_convention;
  static const char *const scalar_keys[] = {"value", "units", "h_convention"};

  if (node->type != YAML_MAPPING_NODE) {
    return get_strict_double_value(node, field_name);
  }

  reject_unknown_keys(doc, node, field_name, scalar_keys,
                      sizeof(scalar_keys) / sizeof(scalar_keys[0]));
  value_node = get_mapping_value(doc, node, "value");
  units_node = get_mapping_value(doc, node, "units");
  h_node = get_mapping_value(doc, node, "h_convention");

  if (value_node == NULL || units_node == NULL) {
    FATAL_ERROR("%s must provide value and units", field_name);
  }

  units = get_scalar_value(units_node);
  if (units == NULL) {
    FATAL_ERROR("%s units must be a scalar string", field_name);
  }

  h_convention = h_node ? get_scalar_value(h_node) : unit_label_h_convention(units, field_name);
  if (h_convention == NULL) {
    FATAL_ERROR("%s units and h_convention must be scalar strings", field_name);
  }
  if (strcmp(h_convention, "carried") != 0 && strcmp(h_convention, "none") != 0 &&
      strcmp(h_convention, "free") != 0) {
    FATAL_ERROR("%s has invalid h_convention '%s'", field_name, h_convention);
  }

  return convert_unit_scalar(get_strict_double_value(value_node, field_name), units, h_convention,
                             reference_label, field_name);
}

/** @brief output.target_file_size_mb in bytes; fatal unless positive and within int64_t */
static int64_t get_target_file_size_bytes(yaml_node_t *node) {
  const int64_t bytes_per_mb = 1024 * 1024;
  const int64_t mb = get_strict_int64_value(node, "output.target_file_size_mb");
  if (mb <= 0) {
    FATAL_ERROR("output.target_file_size_mb must be positive");
  }
  if (mb > INT64_MAX / bytes_per_mb) {
    FATAL_ERROR("output.target_file_size_mb is %" PRId64 " MB; the largest accepted value is "
                "%" PRId64 " MB",
                mb, INT64_MAX / bytes_per_mb);
  }
  return mb * bytes_per_mb;
}

/**
 * @brief   Parse output section
 */
static void parse_output_section(yaml_document_t *doc, yaml_node_t *section) {
  yaml_node_t *node;
  const char *str;
  static const char *const valid_keys[] = {"output_filename",     "output_directory",
                                           "output_format",       "snapshot_list",
                                           "target_file_size_mb", "forests_per_file"};

  DEBUG_LOG("Parsing output section");
  reject_unknown_keys(doc, section, "output", valid_keys,
                      sizeof(valid_keys) / sizeof(valid_keys[0]));

  str = get_text_value(doc, section, "output_filename", "output.output_filename");
  if (str != NULL) {
    copy_config_string(MimicConfig.OutputFileBaseName, "output.output_filename", str);
    DEBUG_LOG("OutputFileBaseName = %s", str);
  }

  str = get_text_value(doc, section, "output_directory", "output.output_directory");
  if (str != NULL) {
    copy_config_string(MimicConfig.OutputDir, "output.output_directory", str);
    DEBUG_LOG("OutputDir = %s", str);
  }

  str = get_text_value(doc, section, "output_format", "output.output_format");
  if (str != NULL) {
    if (strcasecmp(str, "binary") == 0) {
      MimicConfig.OutputFormat = output_binary;
    } else if (strcasecmp(str, "hdf5") == 0) {
#ifndef HDF5
      ERROR_LOG("OutputFormat 'hdf5' requires HDF5 support");
      FATAL_ERROR("Recompile with HDF5 enabled (default) or remove USE-HDF5=no");
#else
      MimicConfig.OutputFormat = output_hdf5;
#endif
    } else {
      FATAL_ERROR("Unknown output.output_format '%s'. Valid values are binary, hdf5.", str);
    }
    DEBUG_LOG("OutputFormat = %s", str);
  }

  node = get_mapping_value(doc, section, "target_file_size_mb");
  if (node) {
    MimicConfig.TargetFileSize = get_target_file_size_bytes(node);
    DEBUG_LOG("TargetFileSize = %" PRId64, MimicConfig.TargetFileSize);
  }

  node = get_mapping_value(doc, section, "forests_per_file");
  if (node) {
    MimicConfig.ForestsPerFile = get_strict_int64_value(node, "output.forests_per_file");
    if (MimicConfig.ForestsPerFile < 0) {
      FATAL_ERROR("output.forests_per_file must be non-negative");
    }
    DEBUG_LOG("ForestsPerFile = %" PRId64, MimicConfig.ForestsPerFile);
  }

  /* Parse snapshot list array */
  node = get_mapping_value(doc, section, "snapshot_list");
  if (node) {
    if (node->type != YAML_SEQUENCE_NODE) {
      FATAL_ERROR("output.snapshot_list must be a sequence");
    }
    yaml_node_item_t *item;
    int idx = 0;
    for (item = node->data.sequence.items.start; item < node->data.sequence.items.top; item++) {
      yaml_node_t *value_node = yaml_document_get_node(doc, *item);
      if (value_node) {
        if (idx >= ABSOLUTEMAXSNAPS) {
          FATAL_ERROR("output.snapshot_list has more than %d entries", ABSOLUTEMAXSNAPS);
        }
        int snap = get_strict_int_value(value_node, "output.snapshot_list[]");
        MimicConfig.ListOutputSnaps[idx] = snap;
        DEBUG_LOG("Snapshot[%d] = %d", idx, snap);
        idx++;
      }
    }
    MimicConfig.NOUT = idx;
    DEBUG_LOG("NumOutputs inferred from snapshot_list = %d", MimicConfig.NOUT);
  }
}

/**
 * @brief   Parse simulation-owned output defaults.
 *
 * Simulation metadata may provide catalogue-scale chunking defaults, but output
 * destinations, formats, and snapshot selections remain run-file concerns.
 */
static void parse_simulation_output_section(yaml_document_t *doc, yaml_node_t *section) {
  yaml_node_t *node;
  static const char *const valid_keys[] = {"target_file_size_mb", "forests_per_file"};

  DEBUG_LOG("Parsing simulation output defaults");
  reject_unknown_keys(doc, section, "simulation output defaults", valid_keys,
                      sizeof(valid_keys) / sizeof(valid_keys[0]));

  node = get_mapping_value(doc, section, "target_file_size_mb");
  if (node) {
    MimicConfig.TargetFileSize = get_target_file_size_bytes(node);
    DEBUG_LOG("Simulation TargetFileSize default = %" PRId64, MimicConfig.TargetFileSize);
  }

  node = get_mapping_value(doc, section, "forests_per_file");
  if (node) {
    MimicConfig.ForestsPerFile = get_strict_int64_value(node, "output.forests_per_file");
    if (MimicConfig.ForestsPerFile < 0) {
      FATAL_ERROR("output.forests_per_file must be non-negative");
    }
    DEBUG_LOG("Simulation ForestsPerFile default = %" PRId64, MimicConfig.ForestsPerFile);
  }
}

/**
 * @brief   Parse input section
 */
static void parse_input_section(yaml_document_t *doc, yaml_node_t *section) {
  yaml_node_t *node;
  const char *str;
  static const char *const valid_keys[] = {"first_file",
                                           "last_file",
                                           "tree_name",
                                           "tree_type",
                                           "processing_order",
                                           "simulation_dir",
                                           "snapshot_list_file",
                                           "max_tree_depth",
                                           "forest_distribution_scheme",
                                           "exponent_forest_dist_scheme",
                                           "retention_memory_ceiling_mb",
                                           "forest_chunks"};

  DEBUG_LOG("Parsing input section");
  reject_unknown_keys(doc, section, "input", valid_keys,
                      sizeof(valid_keys) / sizeof(valid_keys[0]));

  node = get_mapping_value(doc, section, "first_file");
  if (node) {
    MimicConfig.FirstFile = get_strict_int_value(node, "input.first_file");
    DEBUG_LOG("FirstFile = %d", MimicConfig.FirstFile);
  }

  node = get_mapping_value(doc, section, "last_file");
  if (node) {
    MimicConfig.LastFile = get_strict_int_value(node, "input.last_file");
    DEBUG_LOG("LastFile = %d", MimicConfig.LastFile);
  }

  str = get_text_value(doc, section, "tree_name", "input.tree_name");
  if (str != NULL) {
    copy_config_string(MimicConfig.TreeName, "input.tree_name", str);
    DEBUG_LOG("TreeName = %s", str);
  }

  str = get_text_value(doc, section, "tree_type", "input.tree_type");
  if (str != NULL) {
    /* One key, two registries: forest-ordered readers first, then
       horizontal ones. The name sets are disjoint, so the order only fixes
       which registry answers first, never which reader a name resolves to.
       Exactly one of the two config fields is left non-NULL. */
    const struct VerticalReader *reader = vertical_reader_lookup(str);
    const struct HorizontalReader *horizontal_reader =
        (reader == NULL) ? horizontal_reader_lookup(str) : NULL;

    if (reader == NULL && horizontal_reader == NULL) {
      FATAL_ERROR("Unknown tree_type '%s'. Valid types are registered in "
                  "src/io/vertical/registry.c (forest-ordered) and "
                  "src/io/horizontal/registry.c (horizontal); HDF5-based "
                  "types also require an HDF5-enabled build (do not pass "
                  "USE-HDF5=no).",
                  str);
    }

    MimicConfig.vertical_reader = reader;
    MimicConfig.horizontal_reader = horizontal_reader;
    /* Horizontal readers derive their filenames from tree_name, so they carry no
       reader-owned extension. */
    copy_config_string(MimicConfig.TreeExtension, "the reader's file extension",
                       reader != NULL ? reader->file_extension : "");
    DEBUG_LOG("tree_type = %s", str);
  }

  str = get_text_value(doc, section, "processing_order", "input.processing_order");
  if (str != NULL) {
    MimicConfig.ProcessingOrder = parse_processing_order(str);
    ProcessingOrderConfigured = 1;
    DEBUG_LOG("processing_order = %s",
              input_processing_order_name((enum InputProcessingOrder)MimicConfig.ProcessingOrder));
  }

  str = get_text_value(doc, section, "simulation_dir", "input.simulation_dir");
  if (str != NULL) {
    copy_config_string(MimicConfig.SimulationDir, "input.simulation_dir", str);
    DEBUG_LOG("SimulationDir = %s", str);
  }

  str = get_text_value(doc, section, "snapshot_list_file", "input.snapshot_list_file");
  if (str != NULL) {
    copy_config_string(MimicConfig.FileWithSnapList, "input.snapshot_list_file", str);
    DEBUG_LOG("FileWithSnapList = %s", str);
  }

  node = get_mapping_value(doc, section, "max_tree_depth");
  if (node) {
    MimicConfig.MaxTreeDepth = get_strict_int_value(node, "input.max_tree_depth");
    DEBUG_LOG("MaxTreeDepth = %d", MimicConfig.MaxTreeDepth);
  }

  /* Consistent-Trees forest -> MPI-task load balancing (ignored by other
     readers). The ASCII reader splits forests uniformly regardless; the HDF5
     reader can weight by per-forest halo count. */
  str = get_text_value(doc, section, "forest_distribution_scheme",
                       "input.forest_distribution_scheme");
  if (str != NULL) {
    const int scheme = forest_distribution_scheme_from_string(str);
    if (scheme < 0) {
      FATAL_ERROR("Unknown forest_distribution_scheme '%s'. Valid values are uniform, linear, "
                  "quadratic, exponent, generic_power.",
                  str);
    }
    MimicConfig.ForestDistributionScheme = scheme;
    DEBUG_LOG("ForestDistributionScheme = %s (%d)", str, scheme);
  }

  node = get_mapping_value(doc, section, "exponent_forest_dist_scheme");
  if (node) {
    MimicConfig.Exponent_Forest_Dist_Scheme =
        get_strict_double_value(node, "input.exponent_forest_dist_scheme");
    DEBUG_LOG("Exponent_Forest_Dist_Scheme = %g", MimicConfig.Exponent_Forest_Dist_Scheme);
  }

  /* Optional resident-memory ceiling for the horizontal driver's retained
     generations. A whole number of MB, positive, and small enough that its byte
     count fits in int64_t; omitting the key is how a run asks for no ceiling, so
     zero is rejected rather than read as "none". */
  node = get_mapping_value(doc, section, "retention_memory_ceiling_mb");
  if (node) {
    const int64_t mb = get_strict_int64_value(node, "input.retention_memory_ceiling_mb");
    if (mb <= 0) {
      FATAL_ERROR("input.retention_memory_ceiling_mb must be a positive whole number of MB "
                  "(1 MB = 1024^2 B), but it is %" PRId64 "; omit the key for no ceiling",
                  mb);
    }
    if (mb > INT64_MAX / RETENTION_CEILING_BYTES_PER_MB) {
      FATAL_ERROR("input.retention_memory_ceiling_mb is %" PRId64 " MB, whose byte count does "
                  "not fit in a 64-bit integer (the largest accepted value is %" PRId64 " MB)",
                  mb, (int64_t)(INT64_MAX / RETENTION_CEILING_BYTES_PER_MB));
    }
    MimicConfig.RetentionMemoryCeiling = mb * RETENTION_CEILING_BYTES_PER_MB;
    DEBUG_LOG("RetentionMemoryCeiling = %" PRId64 " B (from %" PRId64 " MB)",
              MimicConfig.RetentionMemoryCeiling, mb);
  }

  /* Optional number of contiguous forest sub-ranges each task sweeps in turn. A
     whole number of at least 1 that fits in int; omitting the key is how a run
     asks for one chunk, so zero is rejected rather than read as "none". */
  node = get_mapping_value(doc, section, "forest_chunks");
  if (node) {
    const int64_t chunks = get_strict_int64_value(node, "input.forest_chunks");
    if (chunks < 1 || chunks > INT_MAX) {
      FATAL_ERROR("input.forest_chunks must be a whole number from 1 to %d, but it is %" PRId64
                  "; omit the key for one chunk",
                  INT_MAX, chunks);
    }
    MimicConfig.ForestChunks = (int)chunks;
    DEBUG_LOG("ForestChunks = %d", MimicConfig.ForestChunks);
  }
}

/**
 * @brief   Parse the model section
 *
 * - name: the model package, which must be the compiled one
 * - seed_all_subhalos: true or false (default false); whether satellite halos with
 *   no progenitor galaxy get one too (descendant_gets_new_galaxy(), inheritance.h).
 *   Any other value is fatal.
 */
static void parse_model_section(yaml_document_t *doc, yaml_node_t *section) {
  yaml_node_t *node;
  const char *str;
  static const char *const valid_keys[] = {"name", "seed_all_subhalos"};

  DEBUG_LOG("Parsing model section");
  reject_unknown_keys(doc, section, "model", valid_keys,
                      sizeof(valid_keys) / sizeof(valid_keys[0]));

  str = get_text_value(doc, section, "name", "model.name");
  if (str != NULL) {
    copy_config_string(MimicConfig.ModelName, "model.name", str);
    set_model_package_paths();
  }

  node = get_mapping_value(doc, section, "seed_all_subhalos");
  if (node != NULL) {
    str = get_scalar_value(node);
    if (str == NULL) {
      FATAL_ERROR("model.seed_all_subhalos must be a scalar, true or false");
    }
    if (strcmp(str, "true") == 0) {
      MimicConfig.SeedAllSubhalos = 1;
    } else if (strcmp(str, "false") == 0) {
      MimicConfig.SeedAllSubhalos = 0;
    } else {
      FATAL_ERROR("model.seed_all_subhalos must be true or false, got '%s'", str);
    }
    DEBUG_LOG("SeedAllSubhalos = %d", MimicConfig.SeedAllSubhalos);
  }
}

/**
 * @brief   Parse simulation section
 *
 * Parses cosmology, unit-bearing simulation quantities and the galaxy ID multiplier.
 */
static void parse_simulation_section(yaml_document_t *doc, yaml_node_t *section) {
  yaml_node_t *node, *cosmology;
  const char *str;
  static const char *const valid_keys[] = {
      "name", "config", "cosmology", "box_size", "particle_mass", "unique_galaxy_id_multiplier"};
  static const char *const cosmology_keys[] = {"omega_matter", "omega_lambda", "hubble_h"};

  DEBUG_LOG("Parsing simulation section");
  reject_unknown_keys(doc, section, "simulation", valid_keys,
                      sizeof(valid_keys) / sizeof(valid_keys[0]));

  str = get_text_value(doc, section, "name", "simulation.name");
  if (str != NULL) {
    copy_config_string(MimicConfig.SimulationName, "simulation.name", str);
    set_simulation_package_paths();
  }

  str = get_text_value(doc, section, "config", "simulation.config");
  if (str != NULL) {
    if (strlen(MimicConfig.SimulationConfigPath) == 0) {
      copy_config_string(MimicConfig.SimulationConfigPath, "simulation.config", str);
    }
    /* Simulation config is pre-loaded before run-file sections so that run-file
     * values override simulation defaults. No second load here. */
  }

  /* Parse cosmology subsection */
  cosmology = get_section(doc, section, "cosmology", "simulation.cosmology");
  if (cosmology) {
    reject_unknown_keys(doc, cosmology, "simulation.cosmology", cosmology_keys,
                        sizeof(cosmology_keys) / sizeof(cosmology_keys[0]));

    node = get_mapping_value(doc, cosmology, "omega_matter");
    if (node) {
      MimicConfig.Omega = get_strict_double_value(node, "simulation.cosmology.omega_matter");
      DEBUG_LOG("Omega = %g", MimicConfig.Omega);
    }

    node = get_mapping_value(doc, cosmology, "omega_lambda");
    if (node) {
      MimicConfig.OmegaLambda = get_strict_double_value(node, "simulation.cosmology.omega_lambda");
      DEBUG_LOG("OmegaLambda = %g", MimicConfig.OmegaLambda);
    }

    node = get_mapping_value(doc, cosmology, "hubble_h");
    if (node) {
      MimicConfig.Hubble_h = get_strict_double_value(node, "simulation.cosmology.hubble_h");
      DEBUG_LOG("Hubble_h = %g", MimicConfig.Hubble_h);
    }
  }

  node = get_mapping_value(doc, section, "box_size");
  if (node) {
    MimicConfig.BoxSize = get_unit_scalar_value(doc, node, "simulation.box_size", "Mpc/h");
    DEBUG_LOG("BoxSize = %g", MimicConfig.BoxSize);
  }

  node = get_mapping_value(doc, section, "particle_mass");
  if (node) {
    MimicConfig.PartMass =
        get_unit_scalar_value(doc, node, "simulation.particle_mass", "1e10 Msun/h");
    DEBUG_LOG("PartMass = %g", MimicConfig.PartMass);
  }

  /* Assigned only when the key is present. This function runs twice -- once for
     the simulation package's simulation_info.yaml and again for the run file --
     so an unconditional assignment would let the second pass clobber a package
     value with the seeded default. The default is seeded once in
     read_parameter_file(), before either pass. */
  node = get_mapping_value(doc, section, "unique_galaxy_id_multiplier");
  if (node) {
    const int64_t multiplier =
        get_strict_int64_value(node, "simulation.unique_galaxy_id_multiplier");
    if (multiplier <= 0) {
      FATAL_ERROR("simulation.unique_galaxy_id_multiplier is %" PRId64
                  "; it must be positive (default %" PRId64 ")",
                  multiplier, (int64_t)TREE_MUL_FAC);
    }
    MimicConfig.UniqueGalaxyIDMultiplier = multiplier;
    DEBUG_LOG("UniqueGalaxyIDMultiplier = %" PRId64, MimicConfig.UniqueGalaxyIDMultiplier);
  }
}

/**
 * @brief   Parse plotting package metadata.
 */
static void parse_plotting_section(yaml_document_t *doc, yaml_node_t *section) {
  const char *str;
  static const char *const valid_keys[] = {"profile"};

  DEBUG_LOG("Parsing plotting section");
  reject_unknown_keys(doc, section, "plotting", valid_keys,
                      sizeof(valid_keys) / sizeof(valid_keys[0]));

  str = get_text_value(doc, section, "profile", "plotting.profile");
  if (str != NULL) {
    copy_config_string(MimicConfig.PlottingProfilePath, "plotting.profile", str);
  }
}

/**
 * @brief   Load simulation-owned input and physical metadata from YAML.
 */
static void parse_simulation_config_file(const char *fname) {
  struct YamlFile yf;
  static const char *const valid_keys[] = {"input", "output", "simulation"};

  VERBOSE_LOG("Reading simulation config file: %s", fname);

  yaml_file_open(&yf, fname, "simulation config file", valid_keys,
                 sizeof(valid_keys) / sizeof(valid_keys[0]));
  yaml_document_t *document = &yf.document;

  yaml_node_t *section = get_section(document, yf.root, "input", "input");
  if (section)
    parse_input_section(document, section);

  section = get_section(document, yf.root, "output", "output");
  if (section)
    parse_simulation_output_section(document, section);

  section = get_section(document, yf.root, "simulation", "simulation");
  if (section)
    parse_simulation_section(document, section);

  yaml_file_close(&yf);
}

/**
 * @brief   Format every processing-mode name for a diagnostic
 *
 * Writes "'a', 'b', 'c' or 'd'" in enum order, taking each name from the
 * processing-mode table so the message can never disagree with the parser.
 *
 * @param   buffer  Destination; always NUL-terminated (truncated if too small)
 * @param   size    Size of @p buffer in bytes
 */
static void format_processing_mode_names(char *buffer, size_t size) {
  size_t used = 0;
  buffer[0] = '\0';
  for (int mode = 0; mode < PROCESSING_MODE_COUNT && used < size; mode++) {
    const char *separator = (mode == 0) ? "" : (mode == PROCESSING_MODE_COUNT - 1) ? " or " : ", ";
    const int written = snprintf(buffer + used, size - used, "%s'%s'", separator,
                                 processing_mode_to_string((enum ProcessingMode)mode));
    if (written < 0) {
      break;
    }
    used += (size_t)written;
  }
}

/**
 * @brief   Parse a single module phase configuration
 *
 * Parses YAML like:
 *   phase_name:
 *     - module_a: process_full_halo
 *     - module_b: process_by_galaxy
 *
 * Every entry must be a mapping of exactly one 'name: mode' pair, in every
 * phase: an entry listing a second module is rejected rather than read up to
 * its first pair, which would silently drop the rest (VISION Principle 2).
 *
 * Mode names are mapped through the processing-mode table
 * (processing_mode_from_string(), processing_modes.c), so the parser keeps no
 * name list of its own. Whether a mode is legal in its phase (FoF modes in
 * pre_timestep, the named substep phases and post_timestep; only
 * process_snapshot in post_snapshot; process_rates only in one named substep
 * phase whose entries are all process_rates) and whether the module supports
 * it are checked by module_system_init(), before any module init().
 *
 * @param   doc         YAML document
 * @param   phase_node  Sequence of module name and processing mode pairs
 * @param   config      Output: array of PhaseModuleConfig
 * @param   num_modules Output: number of modules in phase
 * @param   phase_name  Phase name for error messages
 * @return  0 on success, -1 on error
 */
static int parse_phase_config(yaml_document_t *doc, yaml_node_t *phase_node,
                              struct PhaseModuleConfig **config, int *num_modules,
                              const char *phase_name) {
  if (!phase_node) {
    *config = NULL;
    *num_modules = 0;
    return 0; /* Empty phase is valid */
  }

  /* Handle scalar nodes: bare keys with no value, explicit "null" / "~", or
   * all modules commented out all produce a scalar node that means empty. */
  if (phase_node->type == YAML_SCALAR_NODE) {
    if (is_yaml_null(phase_node)) {
      DEBUG_LOG("Phase '%s' is empty (null or all modules commented out)", phase_name);
      *config = NULL;
      *num_modules = 0;
      return 0;
    }
    ERROR_LOG("Phase '%s' must be a sequence (found scalar: '%s')", phase_name,
              (const char *)phase_node->data.scalar.value);
    return -1;
  }

  if (phase_node->type != YAML_SEQUENCE_NODE) {
    ERROR_LOG("Phase '%s' must be a sequence", phase_name);
    return -1;
  }

  /* Count modules */
  *num_modules = 0;
  for (yaml_node_item_t *item = phase_node->data.sequence.items.start;
       item < phase_node->data.sequence.items.top; item++) {
    (*num_modules)++;
  }

  if (*num_modules == 0) {
    *config = NULL;
    return 0; /* Empty phase is valid */
  }

  /* Allocate config array */
  *config = mymalloc_cat(*num_modules * sizeof(struct PhaseModuleConfig), MEM_UTILITY);
  if (!*config) {
    ERROR_LOG("Failed to allocate memory for phase '%s'", phase_name);
    return -1;
  }

  /* Parse each module entry */
  int idx = 0;
  for (yaml_node_item_t *item = phase_node->data.sequence.items.start;
       item < phase_node->data.sequence.items.top; item++) {
    yaml_node_t *module_node = yaml_document_get_node(doc, *item);

    /* Each item should be a mapping with one entry: "module_name:
     * processing_mode" */
    if (module_node->type != YAML_MAPPING_NODE) {
      ERROR_LOG("Phase '%s': module entry must be 'name: mode'", phase_name);
      myfree(*config);
      *config = NULL;
      return -1;
    }

    /* Get the single key-value pair */
    yaml_node_pair_t *pair = module_node->data.mapping.pairs.start;
    if (pair >= module_node->data.mapping.pairs.top) {
      ERROR_LOG("Phase '%s': empty module entry", phase_name);
      myfree(*config);
      *config = NULL;
      return -1;
    }

    /* A second pair would otherwise be dropped silently, and with it a module. */
    const ptrdiff_t npairs = module_node->data.mapping.pairs.top - pair;
    if (npairs > 1) {
      const char *first = get_scalar_value(yaml_document_get_node(doc, pair[0].key));
      const char *second = get_scalar_value(yaml_document_get_node(doc, pair[1].key));
      ERROR_LOG("Phase '%s': entry %d lists %td modules ('%s', '%s'%s); each entry must be "
                "exactly one 'name: mode' pair",
                phase_name, idx + 1, npairs, first ? first : "?", second ? second : "?",
                npairs > 2 ? ", ..." : "");
      myfree(*config);
      *config = NULL;
      return -1;
    }

    yaml_node_t *key = yaml_document_get_node(doc, pair->key);
    yaml_node_t *value = yaml_document_get_node(doc, pair->value);

    const char *module_name = get_scalar_value(key);
    const char *processing_mode_str = get_scalar_value(value);

    if (!module_name || !processing_mode_str) {
      ERROR_LOG("Phase '%s': invalid module entry format", phase_name);
      myfree(*config);
      *config = NULL;
      return -1;
    }

    /* Parse processing mode */
    enum ProcessingMode processing_mode;
    if (processing_mode_from_string(processing_mode_str, &processing_mode) != 0) {
      char valid_modes[MAX_STRING_LEN];
      format_processing_mode_names(valid_modes, sizeof(valid_modes));
      ERROR_LOG("Phase '%s': module '%s' has invalid processing mode '%s' (must be %s)", phase_name,
                module_name, processing_mode_str, valid_modes);
      myfree(*config);
      *config = NULL;
      return -1;
    }

    /* Store in config (resolved is populated later by module_system_init) */
    (*config)[idx].module_name = strdup(module_name);
    (*config)[idx].processing_mode = processing_mode;
    (*config)[idx].resolved = NULL;

    DEBUG_LOG("Phase '%s': %s (processing_mode=%s)", phase_name, module_name, processing_mode_str);
    idx++;
  }

  return 0;
}

/**
 * @brief   Reject substep phase names that collide with reserved keys.
 *
 * @return  1 if the name is reserved, 0 otherwise
 */
static int phase_name_is_reserved(const char *name) {
  static const char *reserved[] = {"pre_timestep", "post_timestep", POST_SNAPSHOT_PHASE_NAME,
                                   "parameters",   "phases",        "rate_integration"};
  for (size_t i = 0; i < sizeof(reserved) / sizeof(reserved[0]); i++) {
    if (strcmp(name, reserved[i]) == 0) {
      return 1;
    }
  }
  return 0;
}

/**
 * @brief   Append one parsed middle phase to MimicConfig.substep_phases.
 *
 * Validates the phase name (non-empty, not too long, not reserved) before parsing
 * the module sequence. Fatal on any violation so misconfiguration fails at startup.
 * Names are unique because they are the keys of one mapping, and a repeated key
 * was refused when the file was loaded (refuse_repeated_keys()).
 */
static void add_substep_phase(yaml_document_t *doc, const char *name, yaml_node_t *phase_node) {
  if (name == NULL || name[0] == '\0') {
    FATAL_ERROR("Substep phase name must be a non-empty string");
  }
  if (strlen(name) >= MAX_STRING_LEN) {
    FATAL_ERROR("Substep phase name '%s' is too long (max %d characters)", name,
                MAX_STRING_LEN - 1);
  }
  if (phase_name_is_reserved(name)) {
    FATAL_ERROR("Substep phase name '%s' is reserved", name);
  }
  if (MimicConfig.num_substep_phases >= MAX_SUBSTEP_PHASES) {
    FATAL_ERROR("Too many substep phases (max %d)", MAX_SUBSTEP_PHASES);
  }

  struct ModulePhaseConfig *phase = &MimicConfig.substep_phases[MimicConfig.num_substep_phases];
  phase->name = strdup(name);
  if (phase->name == NULL) {
    FATAL_ERROR("Failed to allocate substep phase name '%s'", name);
  }
  if (parse_phase_config(doc, phase_node, &phase->modules, &phase->num_modules, name) != 0) {
    FATAL_ERROR("Failed to parse substep phase '%s'", name);
  }
  MimicConfig.num_substep_phases++;
}

/** @brief Whether some phase under modules.phases has a process_rates entry */
static int substep_phase_runs_rates(void) {
  for (int p = 0; p < MimicConfig.num_substep_phases; p++) {
    const struct ModulePhaseConfig *phase = &MimicConfig.substep_phases[p];
    for (int i = 0; i < phase->num_modules; i++) {
      if (phase->modules[i].processing_mode == PROCESSING_MODE_RATES) {
        return 1;
      }
    }
  }
  return 0;
}

/** @brief Refuse a modules.rate_integration key (null or not) when no phase runs process_rates */
static void refuse_rate_integration_without_rate_phase(void) {
  if (!substep_phase_runs_rates()) {
    FATAL_ERROR("modules.rate_integration is set, but no phase under modules.phases runs "
                "process_rates; configure a rate phase or remove the section");
  }
}

/**
 * @brief   Read the rate phase's settings, modules.rate_integration
 *
 * The section is a mapping of six optional keys; a key it omits keeps its
 * default (the integrator's, rate_integrator.h, and check_purity false), and an
 * absent or null section keeps them all. It is
 * refused, naming the key, when it has an unknown or non-scalar key or a value
 * out of range, and refused as a whole when no phase under modules.phases runs
 * process_rates, since nothing would read it (a null section too: see
 * parse_modules_section()). Fatal on any refusal, before any module init().
 *
 * - scheme: explicit (the default) or implicit, case-insensitive
 * - relative_tolerance, absolute_tolerance: finite numbers in (0, 1)
 * - max_steps_per_segment: an integer >= 1 (attempts per segment)
 * - max_rejections_per_step: an integer >= RATE_MIN_REJECTIONS_PER_STEP, 20
 *   (consecutive rejections of one step; rate_integrator.h says why)
 * - check_purity: true or false (default false), the purity probe of rate_assembly.h
 */
static void parse_rate_integration_section(yaml_document_t *doc, yaml_node_t *section) {
  static const char *const valid_keys[] = {"scheme",
                                           "relative_tolerance",
                                           "absolute_tolerance",
                                           "max_steps_per_segment",
                                           "max_rejections_per_step",
                                           "check_purity"};
  struct MimicRateIntegration *rate = &MimicConfig.RateIntegration;

  if (section->type != YAML_MAPPING_NODE) {
    FATAL_ERROR("modules.rate_integration must be a mapping of its keys (scheme, "
                "relative_tolerance, absolute_tolerance, max_steps_per_segment, "
                "max_rejections_per_step, check_purity)");
  }
  reject_unknown_keys(doc, section, "modules.rate_integration", valid_keys,
                      sizeof(valid_keys) / sizeof(valid_keys[0]));
  refuse_rate_integration_without_rate_phase();

  yaml_node_t *node = get_mapping_value(doc, section, "scheme");
  if (node != NULL) {
    const char *value = get_scalar_value(node);
    if (value == NULL) {
      FATAL_ERROR("modules.rate_integration.scheme must be a scalar string (explicit or implicit)");
    }
    if (strcasecmp(value, "explicit") == 0) {
      rate->scheme = RATE_SCHEME_EXPLICIT;
    } else if (strcasecmp(value, "implicit") == 0) {
      rate->scheme = RATE_SCHEME_IMPLICIT;
    } else {
      FATAL_ERROR("Unknown modules.rate_integration.scheme '%s'. Valid values are explicit, "
                  "implicit.",
                  value);
    }
  }

  const char *const tolerance_keys[] = {"relative_tolerance", "absolute_tolerance"};
  double *const tolerances[] = {&rate->relative_tolerance, &rate->absolute_tolerance};
  for (size_t k = 0; k < 2; k++) {
    char field[64];
    snprintf(field, sizeof(field), "modules.rate_integration.%s", tolerance_keys[k]);
    node = get_mapping_value(doc, section, tolerance_keys[k]);
    if (node == NULL) {
      continue;
    }
    const double value = get_strict_double_value(node, field);
    if (!(value > 0.0 && value < 1.0)) {
      FATAL_ERROR("%s must lie in (0, 1), got %g", field, value);
    }
    *tolerances[k] = value;
  }

  node = get_mapping_value(doc, section, "max_steps_per_segment");
  if (node != NULL) {
    const int64_t value =
        get_strict_int64_value(node, "modules.rate_integration.max_steps_per_segment");
    if (value < 1) {
      FATAL_ERROR("modules.rate_integration.max_steps_per_segment must be >= 1, got %" PRId64,
                  value);
    }
    rate->max_steps_per_segment = value;
  }

  node = get_mapping_value(doc, section, "max_rejections_per_step");
  if (node != NULL) {
    const int value =
        get_strict_int_value(node, "modules.rate_integration.max_rejections_per_step");
    if (value < RATE_MIN_REJECTIONS_PER_STEP) {
      FATAL_ERROR("modules.rate_integration.max_rejections_per_step must be >= %d, got "
                  "%d. " RATE_MIN_REJECTIONS_PER_STEP_REASON,
                  RATE_MIN_REJECTIONS_PER_STEP, value);
    }
    rate->max_rejections_per_step = value;
  }

  node = get_mapping_value(doc, section, "check_purity");
  if (node != NULL) {
    const char *value = get_scalar_value(node);
    if (value == NULL) {
      FATAL_ERROR("modules.rate_integration.check_purity must be a scalar, true or false");
    }
    if (strcmp(value, "true") == 0) {
      rate->check_purity = 1;
    } else if (strcmp(value, "false") == 0) {
      rate->check_purity = 0;
    } else {
      FATAL_ERROR("modules.rate_integration.check_purity must be true or false, got '%s'", value);
    }
  }
}

static void parse_modules_section(yaml_document_t *doc, yaml_node_t *section) {
  yaml_node_t *node, *parameters;

  DEBUG_LOG("Parsing multi-phase modules section");

  /* Rate phase settings start from their defaults on every parse, so a second
   * parse in one process (every core unit test) does not inherit the first's. */
  MimicConfig.RateIntegration =
      (struct MimicRateIntegration){.scheme = RATE_SCHEME_EXPLICIT,
                                    .relative_tolerance = RATE_DEFAULT_RELATIVE_TOLERANCE,
                                    .absolute_tolerance = RATE_DEFAULT_ABSOLUTE_TOLERANCE,
                                    .max_steps_per_segment = RATE_DEFAULT_MAX_STEPS_PER_SEGMENT,
                                    .max_rejections_per_step = RATE_DEFAULT_MAX_REJECTIONS_PER_STEP,
                                    .check_purity = 0}; /* no purity probe */

  /* Initialize phase configurations to NULL/0 */
  MimicConfig.pre_timestep = NULL;
  MimicConfig.num_pre_timestep = 0;
  MimicConfig.substep_phases = NULL;
  MimicConfig.num_substep_phases = 0;
  MimicConfig.post_timestep = NULL;
  MimicConfig.num_post_timestep = 0;
  MimicConfig.post_snapshot = NULL;
  MimicConfig.num_post_snapshot = 0;
  MimicConfig.NumModelParams = 0;

  /* Fixed lifecycle phases */
  node = get_mapping_value(doc, section, "pre_timestep");
  if (parse_phase_config(doc, node, &MimicConfig.pre_timestep, &MimicConfig.num_pre_timestep,
                         "pre_timestep") != 0) {
    FATAL_ERROR("Failed to parse pre_timestep phase");
  }

  node = get_mapping_value(doc, section, "post_timestep");
  if (parse_phase_config(doc, node, &MimicConfig.post_timestep, &MimicConfig.num_post_timestep,
                         "post_timestep") != 0) {
    FATAL_ERROR("Failed to parse post_timestep phase");
  }

  /* Snapshot-wide phase: absent, null and [] all mean no snapshot modules.
   * Whether the selected driver can run it is checked in
   * validate_and_postprocess(), once the reader is known; a repeated entry is
   * rejected by module_system_init() (validate_post_snapshot_entries()). */
  node = get_mapping_value(doc, section, POST_SNAPSHOT_PHASE_NAME);
  if (parse_phase_config(doc, node, &MimicConfig.post_snapshot, &MimicConfig.num_post_snapshot,
                         POST_SNAPSHOT_PHASE_NAME) != 0) {
    FATAL_ERROR("Failed to parse %s phase", POST_SNAPSHOT_PHASE_NAME);
  }

  /* Reject any unrecognised key under modules: so stale or mistyped pipelines
   * (e.g. the removed phase_1/phase_2/enabled forms) fail loudly at startup
   * rather than silently dropping physics. A repeated key was refused when the
   * file was loaded (refuse_repeated_keys()). */
  for (yaml_node_pair_t *pair = section->data.mapping.pairs.start;
       pair < section->data.mapping.pairs.top; pair++) {
    yaml_node_t *key = yaml_document_get_node(doc, pair->key);
    const char *key_name = get_scalar_value(key);
    if (key_name == NULL) {
      FATAL_ERROR("modules has a key that is not a scalar");
    }
    if (strcmp(key_name, "pre_timestep") != 0 && strcmp(key_name, "post_timestep") != 0 &&
        strcmp(key_name, POST_SNAPSHOT_PHASE_NAME) != 0 && strcmp(key_name, "phases") != 0 &&
        strcmp(key_name, "parameters") != 0 && strcmp(key_name, "rate_integration") != 0) {
      FATAL_ERROR("Unknown key 'modules.%s'; supported keys are pre_timestep, "
                  "phases, post_timestep, post_snapshot, rate_integration, parameters",
                  key_name);
    }
  }

  /* Middle phases: an ordered mapping of user-named phases under 'phases:'.
   * Absent 'phases:' simply means no per-substep middle phases. */
  yaml_node_t *phases_node = get_mapping_value(doc, section, "phases");

  MimicConfig.substep_phases =
      mymalloc_cat(MAX_SUBSTEP_PHASES * sizeof(struct ModulePhaseConfig), MEM_UTILITY);
  if (MimicConfig.substep_phases == NULL) {
    FATAL_ERROR("Failed to allocate substep phase array");
  }

  if (phases_node != NULL && !is_yaml_null(phases_node)) {
    if (phases_node->type != YAML_MAPPING_NODE) {
      FATAL_ERROR("modules.phases must be a mapping of phase_name -> module list");
    }
    /* libyaml preserves mapping order, so phases run in declared order. */
    for (yaml_node_pair_t *pair = phases_node->data.mapping.pairs.start;
         pair < phases_node->data.mapping.pairs.top; pair++) {
      yaml_node_t *key = yaml_document_get_node(doc, pair->key);
      yaml_node_t *value = yaml_document_get_node(doc, pair->value);
      add_substep_phase(doc, get_scalar_value(key), value);
    }
  }

  /* The rate phase's settings, read once the phases are known: an absent or null
   * section keeps the defaults seeded above, and a null one, like any other, is
   * refused when no phase runs process_rates. */
  yaml_node_t *rate_node = get_mapping_value(doc, section, "rate_integration");
  if (rate_node != NULL && is_yaml_null(rate_node)) {
    refuse_rate_integration_without_rate_phase();
  } else if (rate_node != NULL) {
    parse_rate_integration_section(doc, rate_node);
  }

  /* Release the unused array in physics-free / no-middle-phase runs so cleanup
   * (which short-circuits when no modules are configured) cannot leak it. */
  if (MimicConfig.num_substep_phases == 0) {
    myfree(MimicConfig.substep_phases);
    MimicConfig.substep_phases = NULL;
  }

  VERBOSE_LOG("Multi-phase pipeline configured:");
  VERBOSE_LOG("  pre_timestep: %d module(s)", MimicConfig.num_pre_timestep);
  for (int p = 0; p < MimicConfig.num_substep_phases; p++) {
    VERBOSE_LOG("  %s: %d module(s)", MimicConfig.substep_phases[p].name,
                MimicConfig.substep_phases[p].num_modules);
  }
  VERBOSE_LOG("  post_timestep: %d module(s)", MimicConfig.num_post_timestep);
  if (MimicConfig.num_post_snapshot > 0) {
    VERBOSE_LOG("  %s: %d module(s)", POST_SNAPSHOT_PHASE_NAME, MimicConfig.num_post_snapshot);
  }

  /* Parse parameters subsection */
  parameters = get_section(doc, section, "parameters", "modules.parameters");
  if (parameters) {
    DEBUG_LOG("Parsing modules.parameters subsection");

    /* Parameters are a simple mapping: param_name -> value */
    yaml_node_pair_t *pair;
    int idx = 0;

    /* Iterate over each parameter in the mapping */
    for (pair = parameters->data.mapping.pairs.start; pair < parameters->data.mapping.pairs.top;
         pair++) {

      yaml_node_t *key_node = yaml_document_get_node(doc, pair->key);
      yaml_node_t *value_node = yaml_document_get_node(doc, pair->value);

      const char *param_name = get_scalar_value(key_node);
      const char *param_value = get_scalar_value(value_node);

      if (param_name == NULL) {
        FATAL_ERROR("modules.parameters: every key must be a plain name");
      }
      if (param_value == NULL) {
        FATAL_ERROR("modules.parameters: '%s' must have a scalar value", param_name);
      }
      if (idx >= MAX_MODEL_PARAMS) {
        FATAL_ERROR("modules.parameters has more than %d entries", MAX_MODEL_PARAMS);
      }
      /* Store in ModelParams array */
      char value_key[MAX_STRING_LEN + 32];
      snprintf(value_key, sizeof(value_key), "modules.parameters.%s", param_name);
      copy_config_string(MimicConfig.ModelParams[idx].param_name, "a modules.parameters name",
                         param_name);
      copy_config_string(MimicConfig.ModelParams[idx].value, value_key, param_value);
      DEBUG_LOG("Module parameter: %s = %s", param_name, param_value);
      idx++;
    }

    MimicConfig.NumModelParams = idx;
    VERBOSE_LOG("Read %d module parameters", idx);
  }
}

/**
 * @brief   Validate required parameters and post-process
 */
static void validate_and_postprocess(void) {
  int errors = 0;

  /* Check required parameters */
  if (strlen(MimicConfig.OutputDir) == 0) {
    ERROR_LOG("Required parameter 'output.output_directory' missing");
    errors++;
  }
  if (strlen(MimicConfig.OutputFileBaseName) == 0) {
    ERROR_LOG("Required parameter 'output.output_filename' missing");
    errors++;
  }
  if (strlen(MimicConfig.ModelName) == 0) {
    ERROR_LOG("Required parameter 'model.name' missing");
    errors++;
  }
  if (strlen(MimicConfig.ModelName) > 0 &&
      strcmp(MimicConfig.ModelName, MIMIC_COMPILED_MODEL) != 0) {
    ERROR_LOG("Run file selects model.name='%s' but this executable was built "
              "with MODEL=%s",
              MimicConfig.ModelName, MIMIC_COMPILED_MODEL);
    errors++;
  }
  if (strlen(MimicConfig.ModelPath) > 0 &&
      strcmp(MimicConfig.ModelPath, MIMIC_COMPILED_MODEL_PATH) != 0) {
    ERROR_LOG("Derived model.path='%s' but this executable was built with MODEL=%s (%s)",
              MimicConfig.ModelPath, MIMIC_COMPILED_MODEL, MIMIC_COMPILED_MODEL_PATH);
    errors++;
  }
  if (strlen(MimicConfig.SimulationName) == 0) {
    ERROR_LOG("Required parameter 'simulation.name' missing");
    errors++;
  }
  if (strlen(MimicConfig.SimulationName) > 0 &&
      strcmp(MimicConfig.SimulationName, MIMIC_COMPILED_SIMULATION) != 0) {
    ERROR_LOG("Run file selects simulation.name='%s' but this executable was built "
              "with SIMULATION=%s",
              MimicConfig.SimulationName, MIMIC_COMPILED_SIMULATION);
    errors++;
  }
  if (strlen(MimicConfig.SimulationPath) == 0) {
    ERROR_LOG("Failed to derive simulation.path from simulation.name");
    errors++;
  }
  if (strlen(MimicConfig.SimulationConfigPath) == 0) {
    ERROR_LOG("Required parameter 'simulation.config' missing");
    errors++;
  }
  if (strlen(MimicConfig.SimulationHaloPropertiesPath) == 0) {
    ERROR_LOG("Failed to derive simulation.halo_properties from simulation.name");
    errors++;
  }
  if (strlen(MimicConfig.PlottingProfilePath) > 0 && MimicConfig.PlottingProfilePath[0] == '/') {
    ERROR_LOG("plotting.profile must be package-relative, not absolute");
    errors++;
  }
  if (strlen(MimicConfig.SimulationDir) == 0) {
    ERROR_LOG("Required parameter 'input.simulation_dir' missing");
    errors++;
  }
  if (strlen(MimicConfig.TreeName) == 0) {
    ERROR_LOG("Required parameter 'input.tree_name' missing");
    errors++;
  }
  if (MimicConfig.vertical_reader == NULL && MimicConfig.horizontal_reader == NULL) {
    ERROR_LOG("Required parameter 'input.tree_type' missing or unrecognised");
    errors++;
  } else {
    /* Whichever registry answered, the resolved reader declares the processing
       order it feeds. A horizontal configuration that gets past here and past
       the three rejections below reaches run_horizontal_driver(), which opens
       and validates the dataset before processing anything
       (src/core/horizontal_driver.c). */
    const int is_vertical_reader = (MimicConfig.vertical_reader != NULL);
    const char *reader_name = is_vertical_reader ? MimicConfig.vertical_reader->name
                                                 : MimicConfig.horizontal_reader->name;
    const enum InputProcessingOrder reader_order =
        is_vertical_reader ? MimicConfig.vertical_reader->processing_order
                           : MimicConfig.horizontal_reader->processing_order;

    if (reader_order != (enum InputProcessingOrder)MimicConfig.ProcessingOrder) {
      /* Failing closed is correct either way, but a value the user never wrote
         (the internal vertical seed) should not be reported as if they had. */
      ERROR_LOG("Reader '%s' is compatible with processing_order '%s', but "
                "input.processing_order is '%s'%s",
                reader_name, input_processing_order_name(reader_order),
                input_processing_order_name((enum InputProcessingOrder)MimicConfig.ProcessingOrder),
                ProcessingOrderConfigured ? ""
                                          : " (the default; input.processing_order was not set)");
      errors++;
    }

    /* Horizontal readers own a filename convention fixed by the on-disk format
       rather than a user-chosen base name; configured text is never used as a
       printf format, so the only safe contract is exact equality. */
    if (!is_vertical_reader && strcmp(MimicConfig.TreeName, HORIZONTAL_READER_TREE_NAME) != 0) {
      ERROR_LOG("Reader '%s' accepts input.tree_name only as the exact literal '%s', but it is "
                "'%s'",
                reader_name, HORIZONTAL_READER_TREE_NAME, MimicConfig.TreeName);
      errors++;
    }

    /* The horizontal driver supports neither resume nor the binary writer; reject
       each at config time rather than let a horizontal run reach the driver and
       fail there, after the dataset has been opened. Multiple ranks are accepted:
       whether a dataset can be distributed (a forest-blocked version 3 dataset)
       is only known once the driver has opened it, so the driver refuses the
       rest at startup. */
    if (!is_vertical_reader && MimicConfig.OutputFormat == output_binary) {
      ERROR_LOG("output_format is 'binary', but horizontal runs are HDF5-only");
      errors++;
    }
    if (!is_vertical_reader && MimicConfig.OverwriteOutputFiles == 0) {
      ERROR_LOG("--skip was given, but resume is not supported for horizontal runs");
      errors++;
    }
    /* The ceiling bounds the horizontal driver's retained generations; a vertical
       run holds one forest and retains none, so accepting the key there would
       promise a bound nothing enforces. */
    if (is_vertical_reader && MimicConfig.RetentionMemoryCeiling > 0) {
      ERROR_LOG("input.retention_memory_ceiling_mb is set (%" PRId64 " B), but it bounds only "
                "the horizontal driver's retained generations and reader '%s' feeds the "
                "vertical driver",
                MimicConfig.RetentionMemoryCeiling, reader_name);
      errors++;
    }
    /* Chunks are sub-ranges of the horizontal driver's slab sweep; a vertical run
       sweeps no slab, so a count above 1 would promise a split nothing performs. */
    if (is_vertical_reader && MimicConfig.ForestChunks > 1) {
      ERROR_LOG("input.forest_chunks is %d, but it splits only the horizontal driver's slab "
                "sweep and reader '%s' feeds the vertical driver; omit the key for one chunk",
                MimicConfig.ForestChunks, reader_name);
      errors++;
    }
    /* A chunked sweep never holds a whole snapshot's population at once, so the
       snapshot scope cannot run under it. Horizontal readers only: a vertical run
       with the phase is already reported once below. */
    if (!is_vertical_reader && MimicConfig.ForestChunks > 1 && MimicConfig.num_post_snapshot > 0) {
      ERROR_LOG("modules.%s lists %d module%s (first: '%s') with input.forest_chunks %d, but a "
                "chunked sweep never holds a whole snapshot's population at once, so the "
                "snapshot scope needs forest_chunks: 1 (distribute over MPI tasks to reduce "
                "memory instead)",
                POST_SNAPSHOT_PHASE_NAME, MimicConfig.num_post_snapshot,
                MimicConfig.num_post_snapshot == 1 ? "" : "s",
                MimicConfig.post_snapshot[0].module_name, MimicConfig.ForestChunks);
      errors++;
    }
    /* Only the horizontal driver holds a whole snapshot's population at once;
       the vertical driver walks one forest at a time and has no point at which
       a snapshot is complete, so it accepts only an omitted or empty phase. */
    if (is_vertical_reader && MimicConfig.num_post_snapshot > 0) {
      ERROR_LOG("modules.%s lists %d module%s (first: '%s'), but it runs only under the "
                "horizontal driver and reader '%s' feeds the vertical driver",
                POST_SNAPSHOT_PHASE_NAME, MimicConfig.num_post_snapshot,
                MimicConfig.num_post_snapshot == 1 ? "" : "s",
                MimicConfig.post_snapshot[0].module_name, reader_name);
      errors++;
    }
  }
  if (strlen(MimicConfig.FileWithSnapList) == 0) {
    ERROR_LOG("Required parameter 'input.snapshot_list_file' missing");
    errors++;
  }
  if (MimicConfig.BoxSize == 0.0) {
    ERROR_LOG("Required parameter 'simulation.box_size' missing or zero");
    errors++;
  }
  if (MimicConfig.Hubble_h == 0.0) {
    ERROR_LOG("Required parameter 'simulation.cosmology.hubble_h' missing or zero");
    errors++;
  }

  if (errors > 0) {
    FATAL_ERROR("Parameter validation failed");
  }

  /* Post-process parameters */

  read_snap_list();
  validate_output_snapshots();
  validate_binary_output_names();

  /* Log summary */
  int total_modules =
      MimicConfig.num_pre_timestep + MimicConfig.num_post_timestep + MimicConfig.num_post_snapshot;
  for (int p = 0; p < MimicConfig.num_substep_phases; p++) {
    total_modules += MimicConfig.substep_phases[p].num_modules;
  }
  /* pre + post, and post_snapshot only when configured */
  int total_phases = MimicConfig.num_substep_phases + 2 + (MimicConfig.num_post_snapshot > 0);
  VERBOSE_LOG("Configuration: %d output snapshots, %d module instances across %d "
              "phases",
              MimicConfig.NOUT, total_modules, total_phases);
  VERBOSE_LOG("SubSteps: %d", MimicConfig.SubSteps);
  VERBOSE_LOG("TimestepScheme: %s", timestep_scheme_name(MimicConfig.TimestepScheme));
  if (MimicConfig.TimestepScheme == TIMESTEP_SCHEME_DYNAMIC) {
    VERBOSE_LOG("MinDynamicSubsteps: %d", MimicConfig.MinDynamicSubsteps);
    VERBOSE_LOG("MaxDynamicSubsteps: %d", MimicConfig.MaxDynamicSubsteps);
  }
}

/**
 * @brief   Expand and validate output snapshot selection.
 */
static void validate_output_snapshots(void) {
  if (MimicConfig.NOUT == 0) {
    MimicConfig.NOUT = MimicConfig.MAXSNAPS;
    for (int i = 0; i < MimicConfig.NOUT; i++) {
      MimicConfig.ListOutputSnaps[i] = i;
    }
    VERBOSE_LOG("All %d snapshots selected for output (empty snapshot_list)", MimicConfig.NOUT);
    return;
  }

  if (MimicConfig.NOUT < 0 || MimicConfig.NOUT > ABSOLUTEMAXSNAPS) {
    FATAL_ERROR("Output snapshot count %d outside valid range [0, %d]", MimicConfig.NOUT,
                ABSOLUTEMAXSNAPS);
  }

  for (int i = 0; i < MimicConfig.NOUT; i++) {
    int snap = MimicConfig.ListOutputSnaps[i];
    if (snap < 0 || snap > MimicConfig.LastSnapshotNr) {
      FATAL_ERROR("output.snapshot_list[%d] = %d outside valid range [0, %d]", i, snap,
                  MimicConfig.LastSnapshotNr);
    }
    for (int j = 0; j < i; j++) {
      if (MimicConfig.ListOutputSnaps[j] == snap) {
        FATAL_ERROR("output.snapshot_list contains duplicate snapshot %d", snap);
      }
    }
  }
}

/**
 * @brief   Refuse binary output of two snapshots that would be written to one file.
 *
 * A binary output file is named by its snapshot's redshift as formatted text, so two requested
 * snapshots sharing that text would leave only the second on disk.
 */
static void validate_binary_output_names(void) {
  if (MimicConfig.OutputFormat != output_binary) {
    return;
  }

  for (int i = 1; i < MimicConfig.NOUT; i++) {
    const int snap = MimicConfig.ListOutputSnaps[i];
    char name[32];
    /* The redshift as init() will compute ZZ, which is not filled yet */
    snprintf(name, sizeof(name), BINARY_REDSHIFT_FORMAT,
             safe_div(1.0, MimicConfig.AA[snap], 0.0) - 1);
    for (int j = 0; j < i; j++) {
      const int other = MimicConfig.ListOutputSnaps[j];
      char other_name[32];
      snprintf(other_name, sizeof(other_name), BINARY_REDSHIFT_FORMAT,
               safe_div(1.0, MimicConfig.AA[other], 0.0) - 1);
      if (strcmp(name, other_name) == 0) {
        FATAL_ERROR("Output snapshots %d and %d both have redshift %s to three decimals, so their "
                    "binary output files would share a name; drop one from output.snapshot_list "
                    "or set output.output_format to hdf5",
                    other, snap, name);
      }
    }
  }
}
