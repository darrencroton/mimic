/**
 * @file    sage26rate_set_disk_scale_radius.c
 * @brief   SAGE26 disk scale radius - sets disk scale radius from halo spin parameters
 *
 * Implements SAGE26's get_disk_radius, the Mo, Mao & White (1998) disk radius from the Bullock
 * spin parameter, and its float store into DiskScaleRadius, followed at once by the central's
 * bulge radius synchronisation, get_bulge_radius (shared/sage_bulge_size_physics.h),
 * which recombines them from the two bulge channels.
 *
 * The radius is recomputed for the FoF central only; a Type 1 keeps the radius it last had as a
 * central.
 *
 * Reference: Mo, Mao & White (1998), Bullock et al. (2001)
 *
 * Physics from SAGE26 (MIT; Copyright (c) 2019-2026 Semi-Analytic Galaxy Evolution (SAGE)); see
 * models/sage26rate/LICENSE-SAGE26.
 */

#include <math.h>

#include "constants.h"
#include "error.h"
#include "globals.h"
#include "module_interface.h"
#include "types.h"
#include "shared/sage_bulge_size_physics.h"

// ============================================================================
// CONSTANTS
// ============================================================================

static const double DISK_RADIUS_FALLBACK_FRAC = 0.1;
static const double DISK_CONCENTRATION_FACTOR = 1.0;
// SAGE parity: SQRT_REPLACEMENT is SAGE26's truncated 1.414 in place of sqrt(2), so every
// spin-derived disk radius is 0.03% too large.
static const double SQRT_REPLACEMENT = 1.414;

// ============================================================================
// HELPER FUNCTIONS
// ============================================================================

/**
 * @brief SAGE26's get_disk_radius
 *
 * SAGE parity: Spin, Vvir and Rvir are the floats SAGE26 holds, and the spin-component products
 * and their sum are float; only the sum is widened for sqrt.
 *
 * @param Spin  The halo's specific angular momentum vector
 * @param Vvir  The galaxy's virial velocity
 * @param Rvir  The galaxy's virial radius
 * @return      The disk scale radius (double; the caller stores it as float)
 */
static double get_disk_radius(const float Spin[3], const float Vvir, const float Rvir) {
  double r_disk;
  if (Vvir > 0.0 && Rvir > 0.0) {
    double SpinMagnitude = sqrt(Spin[0] * Spin[0] + Spin[1] * Spin[1] + Spin[2] * Spin[2]);

    double SpinParameter = SpinMagnitude / (SQRT_REPLACEMENT * Vvir * Rvir);
    r_disk = (SpinParameter / SQRT_REPLACEMENT) * Rvir;
    return r_disk * DISK_CONCENTRATION_FACTOR;
  } else {
    // SAGE26's fallback is the double product 0.1 * Rvir
    return DISK_RADIUS_FALLBACK_FRAC * Rvir;
  }
}

// ============================================================================
// MODULE LIFECYCLE FUNCTIONS
// ============================================================================

int sage26rate_set_disk_scale_radius_init(void) {
  VERBOSE_LOG("SAGE set disk scale radius module initialized");
  VERBOSE_LOG("  Physics: DiskScaleRadius = (λ / √2) * Rvir (Mo98 model)");

  return 0;
}

int sage26rate_set_disk_scale_radius_process(struct ModuleContext *ctx, struct Halo *halos,
                                             int ngal) {
  if (halos == NULL || ngal <= 0) {
    return 0;
  }
  /* SAGE26's run_params->Hubble_h, which the bulge radii read */
  if (ctx == NULL || ctx->params == NULL) {
    ERROR_LOG("sage26rate_set_disk_scale_radius: the run configuration (Hubble_h) is missing");
    return -1;
  }
  const double hubble_h = ctx->params->Hubble_h;

  for (int i = 0; i < ngal; i++) {
    // Recomputed only for the FoF central (Type 0); Type 1 satellites keep theirs
    if (halos[i].galaxy == NULL || halos[i].Type != 0) {
      continue;
    }

    // The double result is stored in the float field
    halos[i].galaxy->DiskScaleRadius =
        get_disk_radius(halos[i].Spin, (float)halos[i].Vvir, (float)halos[i].Rvir);

    /* The central's bulge radius is synchronised right after its disk radius; the returned
     * double is discarded */
    (void)mimic_sage_get_bulge_radius(halos[i].galaxy, hubble_h, NULL);

    DEBUG_LOG("Type=%d: DiskScaleRadius=%.3e, Rvir=%.3e, Vvir=%.3e", halos[i].Type,
              halos[i].galaxy->DiskScaleRadius, halos[i].Rvir, halos[i].Vvir);
  }

  return 0;
}

int sage26rate_set_disk_scale_radius_cleanup(void) {
  VERBOSE_LOG("SAGE set disk scale radius module cleaned up");
  return 0;
}
