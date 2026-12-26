/**
 * @file    sham_scatter.c
 * @brief   Scatter about a target mass function: its removal, its return, and what it leaks
 *
 * sham_scatter.h defines every quantity computed here. K_jk depends on |j - k| alone, so it is kept
 * as one row: memory grows with the number of cells and not with its square.
 */

#include <math.h>
#include <string.h>

#include "error.h"
#include "memory.h"

#include "shared/sham_quadrature.h"
#include "shared/sham_scatter.h"

#define INV_SQRT_2PI 0.39894228040143267794

/** Widest cell, dex, and fewest cells to one sigma */
#define MAX_CELL_WIDTH 0.0125
#define MIN_CELLS_PER_SIGMA 10.0

/** A range this fraction of a cell beyond a whole number of cells does not add a cell */
#define CELL_COUNT_ROUNDING 1.0e-9

/** Most cells a target may be divided into: 1000 dex at the smallest scatter */
#define MAX_CELLS 10000000

/** Kernel elements below this probability are left out */
#define KERNEL_MIN_PROBABILITY 1.0e-40

/** The reconvolution error leaves out centres within 2 sigma, plus this many dex, of an end */
#define END_MARGIN_SIGMA 2.0
#define END_MARGIN_ROUNDING 1.0e-9

/** Fewest objects the target must hold above a cell for the reconvolution error to count it */
#define MIN_OBJECTS_ABOVE (1.0 - 1.0e-9)

/** Fraction of the mass function that must survive the cut above the leakage mass */
#define LEAKAGE_FRACTION 0.95

static double *allocate_doubles(int count) {
  return mymalloc_cat((size_t)count * sizeof(double), MEM_UTILITY);
}

// ============================================================================
// KERNEL
// ============================================================================

/** Two cells and their width in units of sigma */
struct CellPair {
  double distance; /**< Between the cells, in cells */
  double width;
};

/** @brief Density of offsets between the pair, for objects spread evenly in one; a sham_integrand
 */
static double pair_density(double t, const void *params) {
  const struct CellPair *pair = params;
  const double offset = (pair->distance + t) * pair->width;
  return pair->width * (1.0 - fabs(t)) * INV_SQRT_2PI * exp(-0.5 * offset * offset);
}

/**
 * @brief   Probability of landing in a cell from an even spread over a cell some distance away
 *
 * The difference of a point in one cell and a point in the other has a triangular density two cells
 * wide. The probability is the Gaussian integrated against it, in two halves as it has a corner.
 */
static double kernel_element(int distance, double width) {
  const struct CellPair pair = {.distance = (double)distance, .width = width};
  return sham_integrate(pair_density, &pair, -1.0, 0.0) +
         sham_integrate(pair_density, &pair, 0.0, 1.0);
}

/** @brief Fill the kernel out to the last element worth keeping, or the last cell */
static void build_kernel(struct ShamScatter *scatter, double cell_width) {
  const double width = cell_width / scatter->sigma;
  int length = 1;
  while (length < scatter->num_cells && kernel_element(length, width) >= KERNEL_MIN_PROBABILITY) {
    length++;
  }
  scatter->kernel_length = length;
  scatter->kernel = allocate_doubles(length);
  for (int distance = 0; distance < length; distance++) {
    scatter->kernel[distance] = kernel_element(distance, width);
  }
}

/** @brief out = K in, over the cells of the range; K is symmetric, so this is its transpose too */
static void convolve(const struct ShamScatter *scatter, const double *in, double *out) {
  const int n = scatter->num_cells;
  for (int j = 0; j < n; j++) {
    out[j] = scatter->kernel[0] * in[j];
  }
  for (int distance = 1; distance < scatter->kernel_length; distance++) {
    const double probability = scatter->kernel[distance];
    for (int j = 0; j < n - distance; j++) {
      out[j] += probability * in[j + distance];
    }
    for (int j = distance; j < n; j++) {
      out[j] += probability * in[j - distance];
    }
  }
}

// ============================================================================
// DECONVOLUTION
// ============================================================================

/** @brief Lay out the cells and take the target's mean in each; -1 after logging */
static int target_means(const struct ShamMassFunction *target, int num_cells, double *edge,
                        double *mean) {
  const double low = target->edge[0];
  const double high = target->edge[target->num_segments];
  for (int j = 0; j < num_cells; j++) {
    edge[j] = low + (high - low) * ((double)j / (double)num_cells);
  }
  edge[num_cells] = high;
  for (int j = 0; j < num_cells; j++) {
    /* over the cell's rounded width, so that the rounding of its edges cancels */
    mean[j] = sham_mass_function_between(target, edge[j], edge[j + 1]) / (edge[j + 1] - edge[j]);
    if (!(mean[j] > 0.0) || !isfinite(mean[j])) {
      ERROR_LOG("SHAM scatter: the target's mean density %g between log10 M = %.17g and %.17g is "
                "not a finite positive number",
                mean[j], edge[j], edge[j + 1]);
      return -1;
    }
  }
  return 0;
}

/**
 * @brief   Richardson-Lucy deconvolution of the target's cell means
 *
 * @param   scatter      Scatter with its kernel
 * @param   mean         d, the target's mean in each cell
 * @param   intrinsic    Receives psi in each cell
 * @param   reconvolved  Receives K psi, of the final psi
 * @return  0 on success; -1, after logging, if K psi vanishes somewhere
 */
static int deconvolve(const struct ShamScatter *scatter, const double *mean, double *intrinsic,
                      double *reconvolved) {
  const int n = scatter->num_cells;
  double *ratio = allocate_doubles(n);
  double *correction = allocate_doubles(n);
  double *kept =
      allocate_doubles(n); /* sum_j K_jk: the chance that cell k's objects stay in range */

  for (int j = 0; j < n; j++) {
    ratio[j] = 1.0;
  }
  convolve(scatter, ratio, kept);
  memcpy(intrinsic, mean, (size_t)n * sizeof(double));

  int status = 0;
  convolve(scatter, intrinsic, reconvolved);
  for (int update = 0; update < SHAM_SCATTER_UPDATES && status == 0; update++) {
    for (int j = 0; j < n; j++) {
      if (!(reconvolved[j] > 0.0)) {
        ERROR_LOG("SHAM scatter: update %d leaves no density in cell %d of %d", update, j, n);
        status = -1;
        break;
      }
      ratio[j] = mean[j] / reconvolved[j];
    }
    if (status == 0) {
      convolve(scatter, ratio, correction);
      for (int k = 0; k < n; k++) {
        intrinsic[k] *= correction[k] / kept[k];
      }
      convolve(scatter, intrinsic, reconvolved);
    }
  }
  myfree(kept);
  myfree(correction);
  myfree(ratio);
  return status;
}

/** @brief Compare K psi with the target's cell means, away from the ends and where objects are */
static void measure_reconvolution(struct ShamScatter *scatter, const double *edge,
                                  const double *mean) {
  const int n = scatter->num_cells;
  const double range = edge[n] - edge[0];
  const double margin = END_MARGIN_SIGMA * scatter->sigma + END_MARGIN_ROUNDING;
  for (int j = 0; j < n; j++) {
    const double from_low = range * (((double)j + 0.5) / (double)n);
    if (!(from_low > margin) || !(range - from_low > margin) ||
        !(sham_mass_function_above(scatter->target, edge[j]) * scatter->volume >=
          MIN_OBJECTS_ABOVE)) {
      continue;
    }
    const double error = fabs(log10(scatter->reconvolved[j] / mean[j]));
    if (!scatter->has_reconvolution_error || error > scatter->reconvolution_error) {
      scatter->reconvolution_error = error;
    }
    scatter->has_reconvolution_error = true;
  }
}

/** @brief Keep what the correction needs of K psi besides its cells: S_j (sham_scatter.h) */
static void hold_offsets(struct ShamScatter *scatter, const double *edge) {
  const int n = scatter->num_cells;
  scatter->offset_above = allocate_doubles(n + 1);
  scatter->offset_above[n] = 0.0;
  for (int j = n - 1; j >= 0; j--) {
    scatter->offset_above[j] =
        scatter->offset_above[j + 1] + scatter->reconvolved[j] * (edge[j + 1] - edge[j]);
  }
}

int sham_scatter_build(const struct ShamMassFunction *target, double sigma, double volume,
                       struct ShamScatter *scatter) {
  memset(scatter, 0, sizeof(*scatter));
  if (sigma != 0.0 && !(sigma >= SHAM_SCATTER_MIN_SIGMA && sigma <= SHAM_SCATTER_MAX_SIGMA)) {
    ERROR_LOG("SHAM scatter: sigma = %.17g dex is not supported; it must be 0, or from %g to %g",
              sigma, SHAM_SCATTER_MIN_SIGMA, SHAM_SCATTER_MAX_SIGMA);
    return -1;
  }
  if (!(volume > 0.0) || !isfinite(volume)) {
    ERROR_LOG("SHAM scatter: volume %g Mpc^3 must be finite and positive", volume);
    return -1;
  }
  if (sigma == 0.0) {
    scatter->target = target;
    scatter->volume = volume;
    return 0;
  }

  const double range = target->edge[target->num_segments] - target->edge[0];
  const double widest = fmin(MAX_CELL_WIDTH, sigma / MIN_CELLS_PER_SIGMA);
  const double cells = fmax(ceil(range / widest - CELL_COUNT_ROUNDING), 1.0);
  if (!(cells <= MAX_CELLS)) {
    ERROR_LOG("SHAM scatter: a target %g dex wide needs %g cells at sigma = %g dex, more than %d",
              range, cells, sigma, MAX_CELLS);
    return -1;
  }
  scatter->target = target;
  scatter->sigma = sigma;
  scatter->volume = volume;
  scatter->num_cells = (int)cells;
  const int n = scatter->num_cells;
  build_kernel(scatter, range / (double)n);
  scatter->reconvolved = allocate_doubles(n);
  double *edge = allocate_doubles(n + 1);
  double *mean = allocate_doubles(n);
  double *height = allocate_doubles(n);

  int status = target_means(target, n, edge, mean);
  if (status == 0) {
    status = deconvolve(scatter, mean, height, scatter->reconvolved);
  }
  if (status == 0) {
    status = sham_mass_function_steps(n, edge, height, &scatter->intrinsic);
  }
  if (status == 0) {
    hold_offsets(scatter, edge);
    measure_reconvolution(scatter, edge, mean);
  }
  myfree(height);
  myfree(mean);
  myfree(edge);
  if (status != 0) {
    sham_scatter_free(scatter);
  }
  return status;
}

void sham_scatter_free(struct ShamScatter *scatter) {
  sham_mass_function_free(&scatter->intrinsic);
  myfree(scatter->offset_above);
  myfree(scatter->reconvolved);
  myfree(scatter->kernel);
  memset(scatter, 0, sizeof(*scatter));
}

const struct ShamMassFunction *sham_scatter_intrinsic(const struct ShamScatter *scatter) {
  return (scatter->sigma > 0.0) ? &scatter->intrinsic : scatter->target;
}

// ============================================================================
// ASSIGNMENT AND LEAKAGE
// ============================================================================

/** @brief The change of K psi across a cell, limited so that its line stays non-negative */
static double cell_change(const struct ShamScatter *scatter, int cell) {
  const int low = (cell > 0) ? cell - 1 : cell;
  const int high = (cell < scatter->num_cells - 1) ? cell + 1 : cell;
  if (low == high) {
    return 0.0;
  }
  const double change = (scatter->reconvolved[high] - scatter->reconvolved[low]) / (high - low);
  const double limit = 2.0 * scatter->reconvolved[cell];
  return fmax(-limit, fmin(change, limit));
}

/** @brief The mass of an offset mass, corrected if it lies within the target's range */
static double corrected_mass(const struct ShamScatter *scatter, double offset) {
  const int n = scatter->num_cells;
  const double *edge = scatter->intrinsic.edge;
  if (!(offset > edge[0] && offset < edge[n])) {
    return offset;
  }
  /* the cells are equally wide; rounding must not reach past the last */
  const double width = (edge[n] - edge[0]) / (double)n;
  const double position = (offset - edge[0]) / (edge[n] - edge[0]) * (double)n;
  const int cell = (position < (double)n) ? (int)position : n - 1;
  const double t = fmin(fmax(position - (double)cell, 0.0), 1.0);
  const double density =
      scatter->offset_above[cell + 1] +
      width * (1.0 - t) * (scatter->reconvolved[cell] + 0.5 * cell_change(scatter, cell) * t);
  double log_mass = offset;
  /* only rounding can take the density past the total, so this cannot fail */
  (void)sham_mass_function_inverse(
      scatter->target, fmin(density, sham_mass_function_total(scatter->target)), &log_mass);
  return log_mass;
}

double sham_scatter_offset(const struct ShamScatter *scatter, double log_mass, double deviate) {
  const double offset = log_mass + scatter->sigma * deviate;
  return (scatter->sigma > 0.0) ? corrected_mass(scatter, offset) : offset;
}

/** @brief psi with everything below a log10 mass removed; the cell that holds it keeps its part */
static void cut_intrinsic(const struct ShamMassFunction *intrinsic, double log_mass, double *cut) {
  for (int k = 0; k < intrinsic->num_segments; k++) {
    const double low = intrinsic->edge[k];
    const double high = intrinsic->edge[k + 1];
    const double kept = (high - fmax(low, log_mass)) / (high - low);
    cut[k] = intrinsic->height[k] * fmax(kept, 0.0);
  }
}

void sham_scatter_leakage(const struct ShamScatter *scatter, int64_t num_resolved,
                          struct ShamLeakage *leakage) {
  const struct ShamMassFunction *intrinsic = sham_scatter_intrinsic(scatter);
  memset(leakage, 0, sizeof(*leakage));
  leakage->assignable_density =
      fmin((double)num_resolved / scatter->volume, sham_mass_function_total(intrinsic));

  double log_mass;
  if (num_resolved < 1 ||
      !sham_mass_function_inverse(intrinsic, sham_rank_density(0, scatter->volume), &log_mass) ||
      !sham_mass_function_inverse(intrinsic, leakage->assignable_density, &log_mass)) {
    return;
  }
  if (!(scatter->sigma > 0.0)) {
    leakage->has_mass = true;
    leakage->log_mass = log_mass;
    return;
  }

  const int n = scatter->num_cells;
  double *cut = allocate_doubles(n);
  double *reconvolved_cut = allocate_doubles(n);
  cut_intrinsic(intrinsic, log_mass, cut);
  convolve(scatter, cut, reconvolved_cut);
  int lowest = n;
  while (lowest > 0 &&
         reconvolved_cut[lowest - 1] > LEAKAGE_FRACTION * scatter->reconvolved[lowest - 1]) {
    lowest--;
  }
  if (lowest < n) {
    leakage->has_mass = true;
    leakage->log_mass = corrected_mass(scatter, intrinsic->edge[lowest]); /* such a row's mass */
  }
  myfree(reconvolved_cut);
  myfree(cut);
}
