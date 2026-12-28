/**
 * @file sage_metal_yield_physics.h
 * @brief SAGE26's disk star-formation metal yield (instantaneous recycling, SNII only)
 *
 * SAGE26 writes the same disk yield twice: at the end of starformation_and_feedback(), after the
 * disk instability, with the stars compute_sn_feedback renormalised, and at the end of the
 * feedback-free-burst path starformation_ffb(), with the stars it committed (those
 * compute_sn_feedback_ffb capped at the cold gas):
 *
 *   if ColdGas > 1.0e-8:
 *     FracZleaveDiskVal = FracZleaveDisk * exp(-1.0 * Mvir_central / KD11_METAL_HALO_MASS)
 *     MetalsColdGas            += Yield * (1.0 - FracZleaveDiskVal) * stars
 *     selected metals (central) += Yield * FracZleaveDiskVal * stars
 *   else:
 *     selected metals (central) += Yield * stars
 *
 * The selected metals are the FoF central's MetalsCGMgas with the CENTRAL's Regime 0, its
 * MetalsHotGas otherwise (shared/sage_cgm_routing.h). Here each of these reservoirs takes new
 * metals only as far as its metal-free gas can carry them. What they cannot carry goes to the
 * central's ejected gas, under the same limit, and what still finds no carrier is not made.
 *
 * sage26rate_apply_metal_enrichment and sage26rate_ffb_star_formation both call this one
 * implementation. The burst's yield, which also tests the merger ratio, is in
 * shared/sage_starburst_physics.h.
 *
 * Physics from SAGE26 (MIT; Copyright (c) 2019-2026 Semi-Analytic Galaxy Evolution (SAGE)); see
 * models/sage26rate/LICENSE-SAGE26.
 */

#ifndef MIMIC_SHARED_SAGE_METAL_YIELD_PHYSICS_H
#define MIMIC_SHARED_SAGE_METAL_YIELD_PHYSICS_H

#include <math.h>
#include <stddef.h>

#include "types.h"
#include "shared/metallicity.h"
#include "shared/sage_cgm_routing.h"
#include "shared/sage_constants.h"

/**
 * @brief The locals of one disk yield, for tests that inspect the intermediate values
 *
 * A double is NAN, and a flag -1, where its branch does not form it.
 */
struct MimicSageDiskYieldLocals {
  int coldgas_above_threshold;  /**< ColdGas > 1.0e-8 */
  double frac_z_leave_disk_val; /**< FracZleaveDiskVal */
  double metals_to_hot;         /**< metals_leaving_disk or all_metals, offered to the selected
                                     metals */
  int reservoir_cgm;            /**< 1 if the central's CGM metals were selected */
};

/**
 * @brief SAGE26's disk yield (starformation_and_feedback, starformation_ffb) for `stars` formed
 *        by `gal`
 *
 * @param gal                The forming galaxy (SAGE26's p), whose ColdGas is tested and whose
 *                           MetalsColdGas receives the retained metals
 * @param central_gal        Its FoF central (SAGE26's centralgal), whose selected metals receive
 *                           the escaping metals and whose Regime selects them, and whose ejected
 *                           metals receive what those reservoirs cannot carry
 * @param central_mvir       The FoF central's Mvir, as SAGE26's float
 * @param stars              The stellar mass the yield is formed from (double)
 * @param yield              Yield
 * @param frac_z_leave_disk  FracZleaveDisk
 * @param locals             Optional, may be NULL: receives the call's locals
 */
static inline void mimic_sage_apply_disk_yield(struct GalaxyData *gal,
                                               struct GalaxyData *central_gal,
                                               const float central_mvir, const double stars,
                                               const double yield, const double frac_z_leave_disk,
                                               struct MimicSageDiskYieldLocals *locals) {
  struct MimicSageDiskYieldLocals l = {-1, NAN, NAN, -1};
  double uncarried_metals = 0.0;
  l.coldgas_above_threshold = gal->ColdGas > SAGE_COLD_GAS_YIELD_THRESHOLD;
  if (l.coldgas_above_threshold) {
    // The Krumholz & Dekel (2011) ejection scale uses the FoF central's float Mvir
    const double FracZleaveDiskVal =
        frac_z_leave_disk * exp(-1.0 * central_mvir / SAGE_METAL_EJECTION_MVIR_SCALE);

    const double metals_retained = yield * (1.0 - FracZleaveDiskVal) * stars;
    uncarried_metals = mimic_add_carried_metals(gal->ColdGas, &gal->MetalsColdGas, metals_retained);

    // The metals that leave the disk go to the FoF CENTRAL's selected metals by its Regime
    const double metals_leaving_disk = yield * FracZleaveDiskVal * stars;
    uncarried_metals += mimic_sage_add_metals_to_hot_reservoir(central_gal, metals_leaving_disk);
    l.frac_z_leave_disk_val = FracZleaveDiskVal;
    l.metals_to_hot = metals_leaving_disk;
  } else {
    // All metals leave the disk when ColdGas is very low, to the same reservoir
    const double all_metals = yield * stars;
    uncarried_metals = mimic_sage_add_metals_to_hot_reservoir(central_gal, all_metals);
    l.metals_to_hot = all_metals;
  }
  // The ejected gas is the last carrier: metals beyond it are not made
  (void)mimic_add_carried_metals(central_gal->EjectedGas, &central_gal->MetalsEjectedGas,
                                 uncarried_metals);
  l.reservoir_cgm = mimic_sage_cgm_reservoir_selected(central_gal->Regime);
  if (locals != NULL) {
    *locals = l;
  }
}

#endif /* MIMIC_SHARED_SAGE_METAL_YIELD_PHYSICS_H */
