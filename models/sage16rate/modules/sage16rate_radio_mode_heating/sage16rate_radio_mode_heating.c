/**
 * @file    sage16rate_radio_mode_heating.c
 * @brief   SAGE radio-mode AGN heating module
 *
 * Implements AGN radio-mode feedback that suppresses cooling via black hole
 * accretion and heating. The black hole accretes hot gas at the Bondi-Hoyle rate.
 *
 * Reference: Croton et al. (2006, 2016)
 */

#include <math.h>

#include <stdbool.h>
#include "constants.h"
#include "error.h"
#include "globals.h"
#include "shared/metallicity.h"
#include "shared/sage_constants.h"
#include "shared/time_parity.h"
#include "module_system/parameter_helpers.h"
#include "module_system/physical_constants.h"
#include "module_interface.h"
#include "module_registry.h"
#include "types.h"

// ============================================================================
// MODULE PARAMETERS
// ============================================================================

static double RADIO_MODE_EFFICIENCY;

// ============================================================================
// ACCRETION RATE
// ============================================================================

/**
 * @brief Bondi-Hoyle accretion rate, scaled by RadioModeEfficiency
 *
 * Based on spherical accretion: M_dot = 4π G² M_BH² ρ / c_s³
 */
static double calculate_agn_rate_bondi(const double black_hole_mass, const double vvir,
                                       const double lambda, const struct MimicConfig *run_params) {
  const double temp = SAGE_TVIR_K_PER_SQKMS * vvir * vvir; // T_vir in Kelvin

  double x = PROTONMASS * BOLTZMANN * temp / lambda;                 // sec * g/cm^3
  x /= (run_params->UnitDensity_in_cgs * run_params->UnitTime_in_s); // convert to code units

  const double AGNrate =
      (2.5 * M_PI * run_params->G) * (0.375 * 0.6 * x) * black_hole_mass * RADIO_MODE_EFFICIENCY;

  return AGNrate;
}

// ============================================================================
// HELPER FUNCTIONS
// ============================================================================

/**
 * @brief Implements AGN heating and black hole accretion
 *
 * Reduces CoolingGas based on AGN feedback. The Bondi-Hoyle accretion rate is limited by the
 * Eddington rate. Updates BlackHoleMass, HotGas, MetalsHotGas, Rheat, Heating.
 */
static void do_AGN_heating(struct Halo *halo, struct ModuleContext *ctx, const double dt) {
  double AGNrate, EDDrate, AGNaccreted, AGNcoeff, AGNheating, metallicity;

  // Get properties
  const double hot_gas = halo->galaxy->HotGas;
  const double metals_hot_gas = halo->galaxy->MetalsHotGas;
  const double black_hole_mass = halo->galaxy->BlackHoleMass;
  const double lambda = halo->galaxy->CoolingLambda;
  const double rheat = halo->galaxy->Rheat;
  const double vvir = halo->Vvir;

  double coolingGas = (double)halo->galaxy->CoolingGas;
  const double rcool = halo->galaxy->Rcool;

  // First update cooling rate based on past AGN heating (SAGE parity:
  // rheat < rcool gives partial suppression, otherwise complete suppression;
  // rcool == 0 with rheat == 0 falls into the complete-suppression branch)
  if (rheat < rcool) {
    // Partial suppression based on heating radius fraction
    coolingGas = (1.0 - rheat / rcool) * coolingGas;
  } else {
    // Complete suppression if heating radius exceeds cooling radius
    coolingGas = 0.0;
  }

  // Now calculate the new heating rate from black hole accretion
  if (hot_gas > 0.0) {
    AGNrate = calculate_agn_rate_bondi(black_hole_mass, vvir, lambda, ctx->params);

    // Eddington limit: L_edd = 1.3e38 * M_BH erg/s
    EDDrate = (1.3e38 * black_hole_mass * 1e10 / ctx->params->Hubble_h) /
              (ctx->params->UnitEnergy_in_cgs / ctx->params->UnitTime_in_s) /
              (0.1 * 9e10); // 0.1 = radiative efficiency, 9e10 = c^2 in (km/s)^2

    // Accretion limited by Eddington rate
    if (AGNrate > EDDrate) {
      AGNrate = EDDrate;
    }

    AGNaccreted = AGNrate * dt;

    // Cannot accrete more mass than is available
    if (AGNaccreted > hot_gas) {
      AGNaccreted = hot_gas;
    }

    // Coefficient to heat cooling gas back to virial temperature
    // 1.34e5 = sqrt(2*eta*c^2), eta=0.1, c in km/s
    AGNcoeff = (1.34e5 / vvir) * (1.34e5 / vvir);

    // Cooling mass that can be suppressed from AGN heating
    AGNheating = AGNcoeff * AGNaccreted;

    // Limit heating to current cooling rate
    if (AGNheating > coolingGas) {
      AGNaccreted = coolingGas / AGNcoeff;
      AGNheating = coolingGas;
    }

    // Update galaxy properties
    metallicity = mimic_get_metallicity(hot_gas, metals_hot_gas);
    halo->galaxy->BlackHoleMass += AGNaccreted;
    halo->galaxy->HotGas -= AGNaccreted;
    halo->galaxy->MetalsHotGas -= metallicity * AGNaccreted;

    // Update heating radius
    if (rheat < rcool && coolingGas > 0.0) {
      double rheat_new = (AGNheating / coolingGas) * rcool;
      if (rheat_new > rheat) {
        halo->galaxy->Rheat = rheat_new;
      }
    }

    // Track heating energy
    if (AGNheating > 0.0 && halo->dT > 0.0) {
      halo->galaxy->Heating += (0.5 * AGNheating * vvir * vvir) / halo->dT;
    }
  }

  // Update CoolingGas property to reflect AGN suppression
  halo->galaxy->CoolingGas = coolingGas;
}

// ============================================================================
// MODULE LIFECYCLE FUNCTIONS
// ============================================================================

int sage16rate_radio_mode_heating_init(void) {
  LOAD_AND_VALIDATE_RANGE_INCLUSIVE("RadioModeEfficiency", RADIO_MODE_EFFICIENCY, 0.0, 1.0,
                                    "AGN radio mode heating efficiency");

  /* Placement, checked in every substep phase that holds this module when the partner is
   * configured: the budget, whose cooling values this module reads, before it, and the apply
   * step, which commits the suppressed mass, after it, in that same phase (a second entry of
   * this module in another phase is held to the same order there) */
  const bool budget_configured = module_configured_anywhere("sage16rate_calculate_cooling_budget");
  const bool apply_configured = module_configured_anywhere("sage16rate_apply_cooling");
  for (int p = 0; p < MimicConfig.num_substep_phases; p++) {
    const struct ModulePhaseConfig *phase = &MimicConfig.substep_phases[p];
    if (!module_configured_in_phase("sage16rate_radio_mode_heating", phase->modules,
                                    phase->num_modules, PROCESSING_MODE_BY_GALAXY)) {
      continue;
    }
    if (budget_configured && !module_precedes_in_phase("sage16rate_calculate_cooling_budget",
                                                       "sage16rate_radio_mode_heating",
                                                       phase->modules, phase->num_modules)) {
      ERROR_LOG("sage16rate_radio_mode_heating requires sage16rate_calculate_cooling_budget to "
                "precede it in "
                "substep phase '%s' — "
                "otherwise it reads the previous substep's cooling",
                phase->name);
      return -1;
    }
    if (apply_configured &&
        !module_precedes_in_phase("sage16rate_radio_mode_heating", "sage16rate_apply_cooling",
                                  phase->modules, phase->num_modules)) {
      ERROR_LOG("sage16rate_radio_mode_heating must precede sage16rate_apply_cooling in substep "
                "phase '%s' — "
                "otherwise the apply "
                "step commits the unsuppressed cooling",
                phase->name);
      return -1;
    }
  }

  VERBOSE_LOG("SAGE radio-mode AGN heating module initialized");
  VERBOSE_LOG("  RadioModeEfficiency = %.4f", RADIO_MODE_EFFICIENCY);
  return 0;
}

int sage16rate_radio_mode_heating_process(struct ModuleContext *ctx, struct Halo *halos, int ngal) {
  double dt_obj = 0.0;
  enum MimicObjectTimeStatus dt_status;

  if (ngal != 1) {
    ERROR_LOG("process_by_galaxy expects ngal=1, got %d", ngal);
    return -1;
  }

  struct Halo *halo = &halos[0];

  // SAGE parity: radio-mode AGN heating suppresses a galaxy's own cooling via
  // its own black hole, for every non-merged galaxy including Type 2 orphans
  // (SAGE calls do_AGN_heating from cooling_recipe for all galaxies).
  if (halo->galaxy == NULL) {
    return 0;
  }

  // Only apply AGN heating if cooling is occurring
  // (SAGE parity: cooling_recipe gates do_AGN_heating on coolingGas > 0.0)
  if (halo->galaxy->CoolingGas > 0.0) {
    dt_status = mimic_object_substep_dt(halo, ctx, &dt_obj);
    if (dt_status == MIMIC_OBJECT_TIME_SKIP_INITIAL) {
      return 0;
    }
    if (dt_status != MIMIC_OBJECT_TIME_OK) {
      ERROR_LOG(
          "Invalid radio-mode dt for halo %lld (SnapNum=%d, dT=%.3e, num_substeps=%d, status=%s)",
          halo->HaloNr, halo->SnapNum, halo->dT, (ctx != NULL) ? ctx->num_substeps : -1,
          mimic_object_time_status_str(dt_status));
      return -1;
    }
    do_AGN_heating(halo, ctx, dt_obj);
  }

  return 0;
}

int sage16rate_radio_mode_heating_cleanup(void) {
  VERBOSE_LOG("SAGE radio-mode heating module cleaned up");
  return 0;
}
