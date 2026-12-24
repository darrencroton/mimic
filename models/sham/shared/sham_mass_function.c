/**
 * @file    sham_mass_function.c
 * @brief   Mass functions of the matching engine, and the mass at a number density
 *
 * sham_mass_function.h defines the structure and every quantity computed here.
 */

#include <math.h>
#include <string.h>

#include "error.h"
#include "memory.h"

#include "shared/sham_mass_function.h"
#include "shared/sham_quadrature.h"

#define LN10 2.302585092994045684

/** A density this fraction above the total still counts as the total */
#define TOTAL_TOLERANCE 1.0e-9

/** Powers of h that masses and densities of a published Schechter function carry */
#define SCHECHTER_MASS_H_POWER (-2.0)
#define SCHECHTER_PHI_H_POWER 3.0

/** Smallest distance of alpha + 1 from zero and the negative integers, and its rounding */
#define SCHECHTER_EXPONENT_GAP 1.0e-3
#define SCHECHTER_EXPONENT_ROUNDING 1.0e-12

/** Widest segment of a Schechter function, dex, and the largest change of ln phi across one */
#define SCHECHTER_MAX_SEGMENT 0.0125
#define SCHECHTER_MAX_LOG_CHANGE 4.0

/** Most segments a Schechter function may need, a bound on the memory of an extreme slope */
#define SCHECHTER_MAX_SEGMENTS 10000000

/** Solutions inside a Schechter segment stop at this step, dex, well below the 1e-5 dex needed */
#define INVERSE_STEP_TOLERANCE 1.0e-12
#define INVERSE_MAX_STEPS 50

/** Internal mass unit, Msun/h */
#define MASS_UNIT_MSUN 1.0e10

// ============================================================================
// SUMS AND SHAPES
// ============================================================================

/** A sum of terms that carries its rounding error along (Neumaier 1974) */
struct CompensatedSum {
  double sum;
  double error;
};

static void add_term(struct CompensatedSum *total, double term) {
  const double sum = total->sum + term;
  if (fabs(total->sum) >= fabs(term)) {
    total->error += (total->sum - sum) + term;
  } else {
    total->error += (term - sum) + total->sum;
  }
  total->sum = sum;
}

static double sum_value(const struct CompensatedSum *total) { return total->sum + total->error; }

/** @brief Double Schechter function per dex at one log10 mass; a sham_integrand */
static double schechter_phi(double log_mass, const void *params) {
  const struct ShamMassFunction *f = params;
  const double ln_ratio = LN10 * (log_mass - f->log_mstar);
  const double ratio = exp(ln_ratio);
  double phi = 0.0;
  for (int i = 0; i < 2; i++) {
    /* one exponential for all three factors: a steep power alone can overflow */
    if (isfinite(f->term[i].ln_phi)) {
      phi += exp(f->term[i].ln_phi + f->term[i].exponent * ln_ratio - ratio);
    }
  }
  return LN10 * phi;
}

/** @brief phi per dex of a log-linear segment at a log10 mass inside it */
static double log_linear_phi(const struct ShamMassFunction *f, int segment, double log_mass) {
  return f->height[segment] * exp(f->slope[segment] * (log_mass - f->edge[segment]));
}

/** @brief Integral of phi between two log10 masses inside one segment */
static double segment_integral(const struct ShamMassFunction *f, int segment, double low,
                               double high) {
  if (f->shape == SHAM_SHAPE_SCHECHTER) {
    return sham_integrate(schechter_phi, f, low, high);
  }
  const double length = high - low;
  const double change = f->slope[segment] * length;
  const double mean_ratio = (change == 0.0) ? 1.0 : expm1(change) / change;
  return log_linear_phi(f, segment, low) * length * mean_ratio;
}

/**
 * @brief   Distance below a point at which an exponential function holds a given integral
 *
 * @param   phi       Value at the point
 * @param   slope     d ln phi / d log10 M
 * @param   integral  Integral between the solution and the point
 * @param   length    Largest distance; also the answer where rounding asks for more
 */
static double exponential_distance(double phi, double slope, double integral, double length) {
  const double flat = integral / phi;
  const double change = flat * slope;
  if (change >= 1.0) {
    return length;
  }
  const double distance = (change == 0.0) ? flat : -flat * log1p(-change) / change;
  return (distance <= length) ? fmax(distance, 0.0) : length;
}

/**
 * @brief   The log10 mass in one segment above which it holds a given integral
 *
 * A log-linear segment has a closed form. For a Schechter function the same form, through the
 * values at the segment's two edges, starts Newton's method on the function's own integral.
 */
static double segment_inverse(const struct ShamMassFunction *f, int segment, double integral) {
  const double low = f->edge[segment];
  const double high = f->edge[segment + 1];
  const double length = high - low;
  if (f->shape == SHAM_SHAPE_LOG_LINEAR) {
    return high - exponential_distance(log_linear_phi(f, segment, high), f->slope[segment],
                                       integral, length);
  }
  const double phi_high = schechter_phi(high, f);
  const double slope = log(phi_high / schechter_phi(low, f)) / length;
  double x = high - exponential_distance(phi_high, slope, integral, length);
  for (int i = 0; i < INVERSE_MAX_STEPS; i++) {
    const double step = (segment_integral(f, segment, x, high) - integral) / schechter_phi(x, f);
    const double next = fmin(fmax(x + step, low), high);
    const double moved = fabs(next - x);
    x = next;
    if (moved <= INVERSE_STEP_TOLERANCE) {
      break;
    }
  }
  return x;
}

/** @brief The segment that holds a log10 mass within the range; an edge belongs to the one above */
static int find_segment(const struct ShamMassFunction *f, double log_mass) {
  int low = 0;
  int high = f->num_segments;
  while (high - low > 1) {
    const int middle = low + (high - low) / 2;
    if (f->edge[middle] <= log_mass) {
      low = middle;
    } else {
      high = middle;
    }
  }
  return low;
}

// ============================================================================
// BUILDING
// ============================================================================

static double *allocate_doubles(int count) {
  return mymalloc_cat((size_t)count * sizeof(double), MEM_UTILITY);
}

/** @brief Start a mass function with room for its edges and densities */
static void begin(struct ShamMassFunction *f, enum ShamMassFunctionShape shape, int num_segments) {
  memset(f, 0, sizeof(*f));
  f->shape = shape;
  f->num_segments = num_segments;
  f->edge = allocate_doubles(num_segments + 1);
  f->above = allocate_doubles(num_segments + 1);
  if (shape == SHAM_SHAPE_LOG_LINEAR) {
    f->height = allocate_doubles(num_segments);
    f->slope = allocate_doubles(num_segments);
  }
}

/** @brief Check the edges, then sum n(>edge) from the highest mass down, where it is smallest */
static int finish(struct ShamMassFunction *f) {
  for (int i = 0; i < f->num_segments; i++) {
    if (!isfinite(f->edge[i]) || !isfinite(f->edge[i + 1]) || !(f->edge[i] < f->edge[i + 1])) {
      ERROR_LOG("SHAM mass function: log10 masses must be finite and ascend, found %.17g then "
                "%.17g",
                f->edge[i], f->edge[i + 1]);
      sham_mass_function_free(f);
      return -1;
    }
  }
  struct CompensatedSum density = {0.0, 0.0};
  f->above[f->num_segments] = 0.0;
  for (int i = f->num_segments - 1; i >= 0; i--) {
    add_term(&density, segment_integral(f, i, f->edge[i], f->edge[i + 1]));
    f->above[i] = fmax(sum_value(&density), f->above[i + 1]);
  }
  /* the plain sum shows a NaN that fmax() would hide */
  if (!isfinite(density.sum) || !(f->above[0] > 0.0)) {
    ERROR_LOG("SHAM mass function: total density %g Mpc^-3 between log10 M = %g and %g is not a "
              "finite positive number",
              density.sum, f->edge[0], f->edge[f->num_segments]);
    sham_mass_function_free(f);
    return -1;
  }
  return 0;
}

int sham_mass_function_log_linear(int num_nodes, const double *log_mass, const double *log_phi,
                                  struct ShamMassFunction *function) {
  if (num_nodes < 2) {
    ERROR_LOG("SHAM mass function: %d masses given, at least 2 needed", num_nodes);
    memset(function, 0, sizeof(*function));
    return -1;
  }
  begin(function, SHAM_SHAPE_LOG_LINEAR, num_nodes - 1);
  memcpy(function->edge, log_mass, (size_t)num_nodes * sizeof(double));
  for (int i = 0; i < num_nodes - 1; i++) {
    function->height[i] = pow(10.0, log_phi[i]);
    function->slope[i] = LN10 * (log_phi[i + 1] - log_phi[i]) / (log_mass[i + 1] - log_mass[i]);
  }
  return finish(function);
}

int sham_mass_function_steps(int num_cells, const double *edge, const double *height,
                             struct ShamMassFunction *function) {
  if (num_cells < 1) {
    ERROR_LOG("SHAM mass function: %d cells given, at least 1 needed", num_cells);
    memset(function, 0, sizeof(*function));
    return -1;
  }
  begin(function, SHAM_SHAPE_LOG_LINEAR, num_cells);
  memcpy(function->edge, edge, ((size_t)num_cells + 1) * sizeof(double));
  memcpy(function->height, height, (size_t)num_cells * sizeof(double));
  memset(function->slope, 0, (size_t)num_cells * sizeof(double));
  return finish(function);
}

/** @brief Whether alpha + 1 is zero, or far enough from zero and every negative integer */
static bool supported_exponent(double exponent) {
  if (!isfinite(exponent)) {
    return false;
  }
  if (exponent == 0.0) {
    return true;
  }
  const double nearest = fmin(round(exponent), 0.0);
  return fabs(exponent - nearest) >= SCHECHTER_EXPONENT_GAP - SCHECHTER_EXPONENT_ROUNDING;
}

int sham_mass_function_schechter(const struct ShamSchechter *published, double log_mass_min,
                                 double hubble, struct ShamMassFunction *function) {
  memset(function, 0, sizeof(*function));
  if (!(published->hubble_ref > 0.0) || !isfinite(published->hubble_ref) || !(hubble > 0.0) ||
      !isfinite(hubble)) {
    ERROR_LOG("SHAM Schechter function: Hubble parameters must be positive, found %g for the "
              "published values and %g for the simulation",
              published->hubble_ref, hubble);
    return -1;
  }
  const double log_h_ratio = log10(hubble / published->hubble_ref);
  const double log_mstar = published->log_mstar + SCHECHTER_MASS_H_POWER * log_h_ratio;
  const double log_mass_max = log_mstar + log10(SHAM_SCHECHTER_MAX_MASS_RATIO);
  if (!isfinite(log_mstar) || !isfinite(log_mass_min) || !(log_mass_min < log_mass_max)) {
    ERROR_LOG(
        "SHAM Schechter function: lowest log10 M = %.17g is not below the highest, %.17g, for "
        "log10 Ms = %g at h = %g",
        log_mass_min, log_mass_max, log_mstar, hubble);
    return -1;
  }

  struct ShamSchechterTerm term[2];
  double steepest = 0.0;
  for (int i = 0; i < 2; i++) {
    term[i].exponent = published->alpha[i] + 1.0;
    if (!supported_exponent(term[i].exponent)) {
      ERROR_LOG(
          "SHAM Schechter function: slope alpha%d = %.17g is not supported; alpha + 1 must be "
          "zero, or at least %g away from zero and from every negative integer",
          i + 1, published->alpha[i], SCHECHTER_EXPONENT_GAP);
      return -1;
    }
    if (!(published->phi[i] >= 0.0) || !isfinite(published->phi[i])) {
      ERROR_LOG("SHAM Schechter function: phi%d = %g must be finite and not negative", i + 1,
                published->phi[i]);
      return -1;
    }
    term[i].ln_phi = log(published->phi[i]) + SCHECHTER_PHI_H_POWER * LN10 * log_h_ratio;
    if (published->phi[i] > 0.0) {
      steepest = fmax(steepest, fabs(term[i].exponent));
    }
  }

  /* |d ln phi / d ln M| is at most the steepest power plus M / Ms */
  const double range = log_mass_max - log_mass_min;
  const double steepest_per_dex = LN10 * (steepest + SHAM_SCHECHTER_MAX_MASS_RATIO);
  const double widest = fmin(SCHECHTER_MAX_SEGMENT, SCHECHTER_MAX_LOG_CHANGE / steepest_per_dex);
  const double segments = ceil(range / widest);
  if (!(segments <= SCHECHTER_MAX_SEGMENTS)) {
    ERROR_LOG("SHAM Schechter function: slopes %g and %g from log10 M = %g to %g are too steep or "
              "too wide a range to integrate",
              published->alpha[0], published->alpha[1], log_mass_min, log_mass_max);
    return -1;
  }
  const int num_segments = (int)segments;
  begin(function, SHAM_SHAPE_SCHECHTER, num_segments);
  function->log_mstar = log_mstar;
  function->term[0] = term[0];
  function->term[1] = term[1];
  for (int i = 0; i < num_segments; i++) {
    function->edge[i] = log_mass_min + range * ((double)i / (double)num_segments);
  }
  function->edge[num_segments] = log_mass_max;
  return finish(function);
}

void sham_mass_function_free(struct ShamMassFunction *function) {
  myfree(function->slope);
  myfree(function->height);
  myfree(function->above);
  myfree(function->edge);
  memset(function, 0, sizeof(*function));
}

// ============================================================================
// INTEGRALS AND THEIR INVERSE
// ============================================================================

double sham_mass_function_total(const struct ShamMassFunction *function) {
  return function->above[0];
}

double sham_mass_function_above(const struct ShamMassFunction *function, double log_mass) {
  const int n = function->num_segments;
  if (log_mass <= function->edge[0]) {
    return function->above[0];
  }
  if (log_mass >= function->edge[n]) {
    return 0.0;
  }
  const int i = find_segment(function, log_mass);
  return function->above[i + 1] + segment_integral(function, i, log_mass, function->edge[i + 1]);
}

double sham_mass_function_between(const struct ShamMassFunction *function, double log_low,
                                  double log_high) {
  const int n = function->num_segments;
  const double low = fmax(log_low, function->edge[0]);
  const double high = fmin(log_high, function->edge[n]);
  if (!(low < high)) {
    return 0.0;
  }
  struct CompensatedSum density = {0.0, 0.0};
  for (int i = find_segment(function, low); i < n && function->edge[i] < high; i++) {
    add_term(&density, segment_integral(function, i, fmax(low, function->edge[i]),
                                        fmin(high, function->edge[i + 1])));
  }
  return sum_value(&density);
}

bool sham_mass_function_inverse(const struct ShamMassFunction *function, double density,
                                double *log_mass) {
  const double total = function->above[0];
  if (!(density <= total * (1.0 + TOTAL_TOLERANCE))) {
    return false;
  }
  if (density >= total) {
    *log_mass = function->edge[0];
    return true;
  }
  /* above[low] >= density > above[high] throughout */
  int low = 0;
  int high = function->num_segments;
  while (high - low > 1) {
    const int middle = low + (high - low) / 2;
    if (function->above[middle] >= density) {
      low = middle;
    } else {
      high = middle;
    }
  }
  *log_mass = segment_inverse(function, low, density - function->above[high]);
  return true;
}

// ============================================================================
// DENSITIES AND STORED MASSES
// ============================================================================

double sham_box_volume(double box_size, double hubble) {
  const double side = box_size / hubble;
  return side * side * side;
}

double sham_rank_density(int64_t rank, double volume) { return ((double)rank + 0.5) / volume; }

int sham_stored_mass(double log_mass, double hubble, float *mass) {
  const double value = pow(10.0, log_mass) * hubble / MASS_UNIT_MSUN;
  const float stored = (float)value;
  if (!isfinite(stored) || !(stored > 0.0f)) {
    ERROR_LOG(
        "SHAM mass: log10 M = %.17g at h = %g is %g in 1e10 Msun/h, which a float cannot hold "
        "as a finite positive number",
        log_mass, hubble, value);
    return -1;
  }
  *mass = stored;
  return 0;
}
