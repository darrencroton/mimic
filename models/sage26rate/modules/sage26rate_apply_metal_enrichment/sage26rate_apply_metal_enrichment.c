/**
 * @file    sage26rate_apply_metal_enrichment.c
 * @brief   SAGE26 disk-SF metal yield - instantaneous recycling enrichment after instability chain
 *
 * Applies the instantaneous-recycling metal yield for stars formed in the disk this substep
 * (NewStellarMass), then consumes (zeroes) NewStellarMass; a row whose FFBRegime is 1 is left to
 * sage26rate_ffb_star_formation. Implements the end of SAGE26's starformation_and_feedback:
 *
 *   if ColdGas > 1.0e-8:
 *     FracZleaveDiskVal = FracZleaveDisk * exp(-1.0 * Mvir_central / 30.0)
 *     MetalsColdGas            += Yield * (1.0 - FracZleaveDiskVal) * stars
 *     selected metals (central) += Yield * FracZleaveDiskVal * stars
 *   else:
 *     selected metals (central) += Yield * stars
 *
 * The arithmetic is shared/sage_metal_yield_physics.h. The escaping metals go to the FoF
 * central's MetalsCGMgas with the central's Regime 0, its MetalsHotGas otherwise. Each reservoir
 * takes new metals only as far as its metal-free gas can carry them; the rest goes to the central's
 * ejected gas, under the same limit, and what still finds no carrier is not made.
 *
 * SAGE parity: the yield follows the disk-instability chain, so the instability burst sees the
 * metallicity before this substep's disk-SF yield
 *
 * Reference: Croton et al. (2006, 2016)
 *
 * Physics from SAGE26 (MIT; Copyright (c) 2019-2026 Semi-Analytic Galaxy Evolution (SAGE)); see
 * models/sage26rate/LICENSE-SAGE26.
 */

#include <math.h>

#include "constants.h"
#include "error.h"
#include "globals.h"
#include "module_interface.h"
#include "module_registry.h"
#include "types.h"
#include "shared/sage_metal_yield_physics.h"
#include "shared/time_parity.h"
#include "module_system/parameter_helpers.h"

// ============================================================================
// MODULE PARAMETERS
// ============================================================================

static double YIELD;
static double FRAC_Z_LEAVE_DISK;

// ============================================================================
// MODULE LIFECYCLE FUNCTIONS
// ============================================================================

int sage26rate_apply_metal_enrichment_init(void) {
  LOAD_AND_VALIDATE_RANGE_INCLUSIVE("Yield", YIELD, 0.0, 1.0, "metal yield");
  LOAD_AND_VALIDATE_RANGE_INCLUSIVE("FracZleaveDisk", FRAC_Z_LEAVE_DISK, 0.0, 1.0,
                                    "metal outflow fraction");

  /* ERROR: the SF/SN apply step must precede this module in the same phase —
   * the yield is keyed to the renormalised NewStellarMass it commits. */
  if (module_configured_anywhere("sage26rate_apply_star_formation_supernova") &&
      !module_precedes_in_substep_phase(
          "sage26rate_apply_star_formation_supernova", PROCESSING_MODE_BY_GALAXY,
          "sage26rate_apply_metal_enrichment", PROCESSING_MODE_BY_GALAXY)) {
    ERROR_LOG(
        "sage26rate_apply_metal_enrichment requires sage26rate_apply_star_formation_supernova to "
        "precede it in the same substep phase — the yield applies to the stellar "
        "mass committed by the apply step");
    return -1;
  }

  /* ERROR: SAGE26 adds the disk yield after check_disk_instability, so the disk-instability chain
   * must run BEFORE it */
  if (module_in_substep_phase("sage26rate_starburst_feedback", PROCESSING_MODE_BY_GALAXY) &&
      !module_precedes_in_substep_phase("sage26rate_starburst_feedback", PROCESSING_MODE_BY_GALAXY,
                                        "sage26rate_apply_metal_enrichment",
                                        PROCESSING_MODE_BY_GALAXY)) {
    ERROR_LOG("sage26rate_apply_metal_enrichment must run after sage26rate_starburst_feedback in "
              "the same "
              "substep phase — SAGE adds the disk-SF yield after the disk-instability "
              "starburst, so the burst must see pre-enrichment metallicity");
    return -1;
  }

  VERBOSE_LOG("SAGE metal enrichment module initialized");
  VERBOSE_LOG("  Yield = %.4f", YIELD);
  VERBOSE_LOG("  FracZleaveDisk = %.3f", FRAC_Z_LEAVE_DISK);

  return 0;
}

int sage26rate_apply_metal_enrichment_process(struct ModuleContext *ctx, struct Halo *halos,
                                              int ngal) {
  if (ngal != 1) {
    ERROR_LOG("process_by_galaxy expects ngal=1, got %d", ngal);
    return -1;
  }

  struct Halo *halo = &halos[0];

  if (halo->galaxy == NULL) {
    return 0;
  }

  /* SAGE26 hands an FFBRegime 1 row to starformation_ffb before this yield, so this module writes
   * nothing on it */
  if (halo->galaxy->FFBRegime == 1) {
    return 0;
  }

  /* The initial-snapshot boundary writes nothing */
  double dt = 0.0;
  if (mimic_object_substep_dt(halo, ctx, &dt) == MIMIC_OBJECT_TIME_SKIP_INITIAL) {
    return 0;
  }

  if (ctx->central_galaxy == NULL || ctx->central_galaxy->galaxy == NULL) {
    DEBUG_LOG("No FoF central available for metal ejection destination");
    return 0;
  }

  struct GalaxyData *gal = halo->galaxy;
  struct GalaxyData *central_gal = ctx->central_galaxy->galaxy;

  // Consume the disk star formation transport field for this substep (the ordinary chain's;
  // an FFB row returned above and its yield is sage26rate_ffb_star_formation's)
  const double stars = gal->NewStellarMass;
  gal->NewStellarMass = 0.0;

  // Formation of new metals - instantaneous recycling approximation - only SNII: the retained
  // metals into the cold gas above the 1e-8 floor, the escaping metals to the FoF central's
  // selected metals by its Regime, and what they cannot carry to its ejected gas. The Krumholz &
  // Dekel (2011) scale reads the FoF central's float Mvir.
  mimic_sage_apply_disk_yield(gal, central_gal, (float)ctx->central_galaxy->Mvir, stars, YIELD,
                              FRAC_Z_LEAVE_DISK, NULL);

  DEBUG_LOG("Type=%d: Applied metal yield for stars=%.3e (ColdGas=%.3e)", halo->Type, stars,
            gal->ColdGas);

  return 0;
}

int sage26rate_apply_metal_enrichment_cleanup(void) {
  VERBOSE_LOG("SAGE metal enrichment module cleaned up");
  return 0;
}
