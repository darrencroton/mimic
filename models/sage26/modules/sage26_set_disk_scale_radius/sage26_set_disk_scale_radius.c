/**
 * @file    sage26_set_disk_scale_radius.c
 * @brief   SAGE26 disk scale radius - sets disk scale radius from halo spin parameters
 *
 * Implements SAGE26's get_disk_radius, the Mo, Mao & White (1998) disk radius from the Bullock
 * spin parameter, and its float store into DiskScaleRadius, followed at once by the central's
 * bulge radius synchronisation, get_bulge_radius (shared/sage_bulge_size_physics.h): with
 * BulgeSizeOn 0 it zeroes the three bulge radii, with BulgeSizeOn 3 it recombines them from the
 * two bulge channels. Computed for the FOF central (Type 0) only.
 *
 * SAGE parity: recomputed for the FoF central only; a Type 1 keeps the radius it last had as a
 * central
 *
 * Reference: Mo, Mao & White (1998), Bullock et al. (2001)
 *
 * Physics from SAGE26 (MIT; Copyright (c) 2019-2026 Semi-Analytic Galaxy Evolution (SAGE)); see
 * models/sage26/LICENSE-SAGE26.
 */

#include <math.h>

#include "constants.h"
#include "error.h"
#include "globals.h"
#include "module_interface.h"
#include "module_system/parameter_helpers.h"
#include "types.h"
#include "shared/sage_bulge_size_physics.h"
#include "shared/sage_physics_switches.h"

// ============================================================================
// CONSTANTS
// ============================================================================

/* SAGE parity: SQRT_REPLACEMENT is SAGE26's truncated literal 1.414 in place of sqrt(2) */
static const double DISK_RADIUS_FALLBACK_FRAC = 0.1;
static const double DISK_CONCENTRATION_FACTOR = 1.0;
static const double SQRT_REPLACEMENT = 1.414;

// ============================================================================
// MODULE PARAMETERS
// ============================================================================

/* SAGE26's BulgeSizeOn: 0 (off) or 3 (Tonini sizes), the mode of the central's bulge
 * radius synchronisation */
static int BULGE_SIZE_ON;

// ============================================================================
// HELPER FUNCTIONS
// ============================================================================

/**
 * @brief SAGE26's get_disk_radius
 *
 * @param Spin  The halo's specific angular momentum vector (float, as SAGE26's
 *              halo_data holds it)
 * @param Vvir  The galaxy's virial velocity as SAGE26 holds it, a float
 * @param Rvir  The galaxy's virial radius as SAGE26 holds it, a float
 * @return      The disk scale radius (double; the caller stores it as float)
 */
static double get_disk_radius(const float Spin[3], const float Vvir, const float Rvir) {
  double r_disk;
  if (Vvir > 0.0 && Rvir > 0.0) {
    /* SAGE parity: the spin-component products and their sum are float; only the sum is widened
     * for sqrt */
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

int sage26_set_disk_scale_radius_init(void) {
  /* Required, no default: a missing key fails here */
  int dark_sage_mode;
  LOAD_PARAM_INT("DarkSAGEMode", dark_sage_mode);
  if (mimic_sage_validate_switch_off("sage26_set_disk_scale_radius", "DarkSAGEMode", dark_sage_mode,
                                     "the radially resolved disc") != 0) {
    return -1;
  }
  LOAD_PARAM_INT("BulgeSizeOn", BULGE_SIZE_ON);
  if (mimic_sage_validate_bulge_size_on("sage26_set_disk_scale_radius", BULGE_SIZE_ON) != 0) {
    return -1;
  }

  VERBOSE_LOG("SAGE set disk scale radius module initialized");
  VERBOSE_LOG("  Physics: DiskScaleRadius = (λ / √2) * Rvir (Mo98 model)");
  VERBOSE_LOG("  BulgeSizeOn = %d (central bulge radius synchronisation)", BULGE_SIZE_ON);

  return 0;
}

int sage26_set_disk_scale_radius_process(struct ModuleContext *ctx, struct Halo *halos, int ngal) {
  if (halos == NULL || ngal <= 0) {
    return 0;
  }
  /* SAGE26's run_params->BulgeSizeOn and Hubble_h; only mode 3 reads Hubble_h */
  if (BULGE_SIZE_ON == MIMIC_SAGE_BULGE_SIZE_TONINI && (ctx == NULL || ctx->params == NULL)) {
    ERROR_LOG("sage26_set_disk_scale_radius: BulgeSizeOn 3 needs the run configuration "
              "(Hubble_h)");
    return -1;
  }
  const double hubble_h = (ctx != NULL && ctx->params != NULL) ? ctx->params->Hubble_h : 0.0;
  const struct MimicSageBulgeSize sizes = {BULGE_SIZE_ON, hubble_h};

  for (int i = 0; i < ngal; i++) {
    // SAGE parity: recomputed only for the FoF central (Type 0); Type 1 satellites keep theirs
    if (halos[i].galaxy == NULL || halos[i].Type != 0) {
      continue;
    }

    // SAGE parity: Vvir and Rvir are read as the floats SAGE26 holds; the double
    // result is stored in the float field
    halos[i].galaxy->DiskScaleRadius =
        get_disk_radius(halos[i].Spin, (float)halos[i].Vvir, (float)halos[i].Rvir);

    /* SAGE parity: the central's bulge radius is synchronised right after its disk radius; the
     * returned double is discarded */
    (void)mimic_sage_get_bulge_radius(halos[i].galaxy, &sizes, NULL);

    DEBUG_LOG("Type=%d: DiskScaleRadius=%.3e, Rvir=%.3e, Vvir=%.3e", halos[i].Type,
              halos[i].galaxy->DiskScaleRadius, halos[i].Rvir, halos[i].Vvir);
  }

  return 0;
}

int sage26_set_disk_scale_radius_cleanup(void) {
  BULGE_SIZE_ON = MIMIC_SAGE_BULGE_SIZE_OFF;
  VERBOSE_LOG("SAGE set disk scale radius module cleaned up");
  return 0;
}
