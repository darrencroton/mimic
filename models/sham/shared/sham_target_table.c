/**
 * @file    sham_target_table.c
 * @brief   Target mass functions read from a text file
 *
 * sham_target_table.h defines the file and the rules of interpolation and conversion.
 */

#include <errno.h>
#include <math.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "error.h"
#include "memory.h"

#include "shared/sham_target_table.h"

/** Bytes the buffer of a file being read starts with; it doubles as needed */
#define READ_BUFFER_START 4096

/** Header lines, in the order of struct TableText's header_line */
enum HeaderField {
  HEADER_SOURCE,
  HEADER_HUBBLE,
  HEADER_MASS_POWER,
  HEADER_PHI_POWER,
  NUM_HEADER_FIELDS,
};

static const char *const header_prefix[NUM_HEADER_FIELDS] = {
    "# source:",
    "# h:",
    "# mass_h_power:",
    "# phi_h_power:",
};

/** One data row and where it stood */
struct TableRow {
  double redshift;
  double log_mass;
  double log_phi;
  int line;
};

/** What the lines of a file have given so far */
struct TableText {
  const char *path;
  int header_line[NUM_HEADER_FIELDS]; /**< Line of each header field, or 0 */
  const char *source;                 /**< Inside the file's text */
  double number[NUM_HEADER_FIELDS];   /**< Values of the numeric header fields */
  struct TableRow *rows;
  int num_rows;
  int max_rows;
};

// ============================================================================
// READING THE TEXT
// ============================================================================

/** @brief Read a whole file as one string; NULL after logging */
static char *read_text(const char *path) {
  FILE *file = fopen(path, "r");
  if (file == NULL) {
    ERROR_LOG("SHAM target table %s: cannot open: %s", path, strerror(errno));
    return NULL;
  }
  size_t capacity = READ_BUFFER_START;
  size_t length = 0;
  char *text = mymalloc_cat(capacity, MEM_IO);
  size_t count;
  while ((count = fread(text + length, 1, capacity - 1 - length, file)) > 0) {
    length += count;
    if (length == capacity - 1) {
      capacity *= 2;
      text = myrealloc_cat(text, capacity, MEM_IO);
    }
  }
  const bool failed = ferror(file) != 0;
  fclose(file);
  text[length] = '\0';
  if (failed || memchr(text, '\0', length) != NULL) {
    ERROR_LOG("SHAM target table %s: %s", path, failed ? "read error" : "not a text file");
    myfree(text);
    return NULL;
  }
  return text;
}

static bool is_blank(const char *text) { return text[strspn(text, " \t\r\v\f")] == '\0'; }

/** @brief Read one finite number that white space or the line's end follows, and step past it */
static bool read_number(const char **text, double *value) {
  char *end;
  *value = strtod(*text, &end);
  if (end == *text || strchr(" \t\r\v\f", *end) == NULL || !isfinite(*value)) {
    return false;
  }
  *text = end;
  return true;
}

/** @brief Take a line that begins with '#'; -1 after logging a repeated or malformed header line */
static int read_header_line(struct TableText *table, char *text, int line) {
  for (int field = 0; field < NUM_HEADER_FIELDS; field++) {
    const size_t prefix_length = strlen(header_prefix[field]);
    if (strncmp(text, header_prefix[field], prefix_length) != 0) {
      continue;
    }
    if (table->header_line[field] != 0) {
      ERROR_LOG("SHAM target table %s line %d: '%s' is given again, first on line %d", table->path,
                line, header_prefix[field], table->header_line[field]);
      return -1;
    }
    const char *value = text + prefix_length;
    if (field == HEADER_SOURCE) {
      if (is_blank(value)) {
        ERROR_LOG("SHAM target table %s line %d: '%s' names no source", table->path, line,
                  header_prefix[field]);
        return -1;
      }
      table->source = value + strspn(value, " \t");
    } else if (!read_number(&value, &table->number[field]) || !is_blank(value)) {
      ERROR_LOG("SHAM target table %s line %d: '%s' needs one finite number, found '%s'",
                table->path, line, header_prefix[field], text + prefix_length);
      return -1;
    }
    table->header_line[field] = line;
    return 0;
  }
  return 0;
}

/** @brief Take a data row; -1 after logging what is wrong with it */
static int read_row(struct TableText *table, const char *text, int line) {
  struct TableRow row = {.line = line};
  const char *next = text;
  if (!read_number(&next, &row.redshift) || !read_number(&next, &row.log_mass) ||
      !read_number(&next, &row.log_phi) || !is_blank(next)) {
    ERROR_LOG("SHAM target table %s line %d: a row holds three finite numbers, z, log10 M and "
              "log10 phi; found '%s'",
              table->path, line, text);
    return -1;
  }
  if (row.log_phi < SHAM_TABLE_MIN_LOG_PHI || row.log_phi > SHAM_TABLE_MAX_LOG_PHI) {
    ERROR_LOG("SHAM target table %s line %d: log10 phi = %.17g is outside %g to %g", table->path,
              line, row.log_phi, SHAM_TABLE_MIN_LOG_PHI, SHAM_TABLE_MAX_LOG_PHI);
    return -1;
  }
  if (table->num_rows == table->max_rows) {
    table->max_rows = (table->max_rows == 0) ? 256 : 2 * table->max_rows;
    table->rows =
        myrealloc_cat(table->rows, (size_t)table->max_rows * sizeof(*table->rows), MEM_UTILITY);
  }
  table->rows[table->num_rows++] = row;
  return 0;
}

/** @brief Take every line of the text, which is cut into lines in place */
static int read_lines(struct TableText *table, char *text) {
  int line = 0;
  for (char *next = text; next != NULL;) {
    char *current = next;
    next = strchr(current, '\n');
    if (next != NULL) {
      *next++ = '\0';
    }
    line++;
    const size_t length = strlen(current);
    if (length > 0 && current[length - 1] == '\r') {
      current[length - 1] = '\0'; /* only a line's end: a row after another would be lost */
    }
    int status = 0;
    if (current[0] == '#') {
      status = read_header_line(table, current, line);
    } else if (!is_blank(current)) {
      status = read_row(table, current, line);
    }
    if (status != 0) {
      return -1;
    }
  }
  for (int field = 0; field < NUM_HEADER_FIELDS; field++) {
    if (table->header_line[field] == 0) {
      ERROR_LOG("SHAM target table %s: header line '%s' is missing", table->path,
                header_prefix[field]);
      return -1;
    }
  }
  if (!(table->number[HEADER_HUBBLE] > 0.0)) {
    ERROR_LOG("SHAM target table %s line %d: h = %g is not positive", table->path,
              table->header_line[HEADER_HUBBLE], table->number[HEADER_HUBBLE]);
    return -1;
  }
  return 0;
}

// ============================================================================
// FROM ROWS TO A TABLE
// ============================================================================

/** @brief qsort() comparison: by redshift, then mass, then line */
static int compare_rows(const void *left, const void *right) {
  const struct TableRow *a = left;
  const struct TableRow *b = right;
  if (a->redshift != b->redshift) {
    return (a->redshift < b->redshift) ? -1 : 1;
  }
  if (a->log_mass != b->log_mass) {
    return (a->log_mass < b->log_mass) ? -1 : 1;
  }
  return (a->line > b->line) - (a->line < b->line);
}

/** @brief Check that the sorted rows form a grid of redshifts and masses; its masses, or -1 */
static int check_grid(const struct TableText *table) {
  const struct TableRow *rows = table->rows;
  for (int i = 1; i < table->num_rows; i++) {
    if (rows[i].redshift == rows[i - 1].redshift && rows[i].log_mass == rows[i - 1].log_mass) {
      ERROR_LOG("SHAM target table %s line %d: z = %.17g, log10 M = %.17g is given again, first on "
                "line %d",
                table->path, rows[i].line, rows[i].redshift, rows[i].log_mass, rows[i - 1].line);
      return -1;
    }
  }
  int num_masses = 0;
  while (num_masses < table->num_rows && rows[num_masses].redshift == rows[0].redshift) {
    num_masses++;
  }
  if (num_masses < 2) {
    ERROR_LOG("SHAM target table %s: %d masses given, at least 2 needed", table->path, num_masses);
    return -1;
  }
  for (int start = 0; start < table->num_rows; start += num_masses) {
    for (int m = 0; m < num_masses; m++) {
      const int i = start + m;
      if (i >= table->num_rows || rows[i].redshift != rows[start].redshift) {
        ERROR_LOG("SHAM target table %s: z = %g has no row for log10 M = %.17g, which z = %g has",
                  table->path, rows[start].redshift, rows[m].log_mass, rows[0].redshift);
        return -1;
      }
      if (rows[i].log_mass != rows[m].log_mass) {
        ERROR_LOG("SHAM target table %s line %d: z = %g has log10 M = %.17g where z = %g has "
                  "%.17g; every redshift needs the same masses",
                  table->path, rows[i].line, rows[i].redshift, rows[i].log_mass, rows[0].redshift,
                  rows[m].log_mass);
        return -1;
      }
    }
    if (start + num_masses < table->num_rows &&
        rows[start + num_masses].redshift == rows[start].redshift) {
      const struct TableRow *extra = &rows[start + num_masses];
      ERROR_LOG("SHAM target table %s line %d: z = %g has log10 M = %.17g, which z = %g has not; "
                "every redshift needs the same masses",
                table->path, extra->line, extra->redshift, extra->log_mass, rows[0].redshift);
      return -1;
    }
  }
  return num_masses;
}

static char *copy_string(const char *text) {
  const size_t size = strlen(text) + 1;
  char *copy = mymalloc_cat(size, MEM_UTILITY);
  memcpy(copy, text, size);
  return copy;
}

int sham_target_table_read(const char *path, struct ShamTargetTable *table) {
  memset(table, 0, sizeof(*table));
  char *text = read_text(path);
  if (text == NULL) {
    return -1;
  }
  struct TableText parsed = {.path = path};
  int num_masses = -1;
  if (read_lines(&parsed, text) == 0) {
    if (parsed.num_rows > 0) {
      qsort(parsed.rows, (size_t)parsed.num_rows, sizeof(*parsed.rows), compare_rows);
    }
    num_masses = check_grid(&parsed);
  }
  if (num_masses > 0) {
    table->path = copy_string(path);
    table->source = copy_string(parsed.source);
    table->hubble_ref = parsed.number[HEADER_HUBBLE];
    table->mass_h_power = parsed.number[HEADER_MASS_POWER];
    table->phi_h_power = parsed.number[HEADER_PHI_POWER];
    table->num_masses = num_masses;
    table->num_redshifts = parsed.num_rows / num_masses;
    table->redshift = mymalloc_cat((size_t)table->num_redshifts * sizeof(double), MEM_UTILITY);
    table->log_mass = mymalloc_cat((size_t)num_masses * sizeof(double), MEM_UTILITY);
    table->log_phi = mymalloc_cat((size_t)parsed.num_rows * sizeof(double), MEM_UTILITY);
    for (int i = 0; i < parsed.num_rows; i++) {
      table->redshift[i / num_masses] = parsed.rows[i].redshift;
      table->log_mass[i % num_masses] = parsed.rows[i].log_mass;
      table->log_phi[i] = parsed.rows[i].log_phi;
    }
  }
  myfree(parsed.rows);
  myfree(text);
  return (num_masses > 0) ? 0 : -1;
}

void sham_target_table_free(struct ShamTargetTable *table) {
  myfree(table->log_phi);
  myfree(table->log_mass);
  myfree(table->redshift);
  myfree(table->source);
  myfree(table->path);
  memset(table, 0, sizeof(*table));
}

int sham_target_table_mass_function(const struct ShamTargetTable *table, double redshift,
                                    double hubble, struct ShamMassFunction *function) {
  memset(function, 0, sizeof(*function));
  const double lowest = table->redshift[0];
  const double highest = table->redshift[table->num_redshifts - 1];
  if (!(redshift >= lowest) || !(redshift <= highest)) {
    ERROR_LOG("SHAM target table %s: z = %.17g is outside its redshifts, %.17g to %.17g",
              table->path, redshift, lowest, highest);
    return -1;
  }
  if (!(hubble > 0.0) || !isfinite(hubble)) {
    ERROR_LOG("SHAM target table %s: the simulation's h = %g must be finite and positive",
              table->path, hubble);
    return -1;
  }

  /* the last redshift at or below the one asked for; at a tabulated redshift its rows as they are
   */
  int below = 0;
  while (below + 1 < table->num_redshifts && table->redshift[below + 1] <= redshift) {
    below++;
  }
  const int n = table->num_masses;
  const double *phi_below = table->log_phi + (size_t)below * (size_t)n;
  const double *phi_above = phi_below;
  double fraction = 0.0;
  if (redshift > table->redshift[below]) {
    phi_above = phi_below + n;
    fraction =
        (redshift - table->redshift[below]) / (table->redshift[below + 1] - table->redshift[below]);
  }

  const double log_h_ratio = log10(hubble / table->hubble_ref);
  double *log_mass = mymalloc_cat((size_t)n * sizeof(double), MEM_UTILITY);
  double *log_phi = mymalloc_cat((size_t)n * sizeof(double), MEM_UTILITY);
  for (int m = 0; m < n; m++) {
    log_mass[m] = table->log_mass[m] + table->mass_h_power * log_h_ratio;
    log_phi[m] =
        phi_below[m] + fraction * (phi_above[m] - phi_below[m]) + table->phi_h_power * log_h_ratio;
  }
  const int status = sham_mass_function_log_linear(n, log_mass, log_phi, function);
  myfree(log_phi);
  myfree(log_mass);
  if (status != 0) {
    ERROR_LOG("SHAM target table %s: no mass function at z = %g for h = %g", table->path, redshift,
              hubble);
  }
  return status;
}
