/**
 * @file    sage_radio_mode_heating.c
 * @brief   SAGE radio-mode AGN heating module
 *
 * Implements AGN radio-mode feedback that suppresses cooling via black hole
 * accretion and heating. Three accretion modes: empirical, Bondi-Hoyle, cold cloud.
 *
 * The heating follows SAGE's code by default. With PublishedRadioHeating 1 it follows equations
 * 16 to 20 of Croton et al. (2016) instead, which measure the heating radius against the full
 * cooling rate (apply_published_radio_heating).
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
static int AGN_RECIPE_ON;
static int PUBLISHED_RADIO_HEATING;

// ============================================================================
// AGN ACCRETION MODE FUNCTIONS
// ============================================================================

/**
 * @brief AGN Mode 1: Empirical accretion recipe (default)
 *
 * Scales with black hole mass, virial velocity, and hot gas fraction.
 * Normalized to typical massive galaxy: M_BH = 10^8 M_sun, V_vir = 200 km/s, f_hot = 0.1
 */
static double calculate_agn_rate_empirical(const double black_hole_mass, const double mvir,
                                           const double vvir, const double hot_gas,
                                           const struct MimicConfig *run_params) {
  const double unit_conv =
      run_params->UnitMass_in_g / run_params->UnitTime_in_s * SEC_PER_YEAR / SOLAR_MASS;

  double AGNrate;
  if (mvir > 0.0) {
    AGNrate = RADIO_MODE_EFFICIENCY / unit_conv *
              (black_hole_mass / 0.01) *                         // Normalized to M_BH = 10^8 M_sun
              (vvir / 200.0) * (vvir / 200.0) * (vvir / 200.0) * // Normalized to V_vir = 200 km/s
              ((hot_gas / mvir) / 0.1);                          // Normalized to f_hot = 0.1
  } else {
    AGNrate = RADIO_MODE_EFFICIENCY / unit_conv * (black_hole_mass / 0.01) * (vvir / 200.0) *
              (vvir / 200.0) * (vvir / 200.0);
  }

  return AGNrate;
}

/**
 * @brief AGN Mode 2: Bondi-Hoyle accretion recipe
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

/**
 * @brief AGN Mode 3: Cold cloud accretion recipe
 *
 * Triggered when BH mass exceeds threshold: M_BH > 10^-4 * M_vir * (R_cool/R_vir)^3
 * Accretion rate = 0.01% of cooling rate when triggered.
 */
static double calculate_agn_rate_cold_cloud(const double black_hole_mass, const double mvir,
                                            const double rcool, const double rvir,
                                            const double coolingGas, const double dt) {
  if (black_hole_mass > 0.0001 * mvir * (rcool / rvir) * (rcool / rvir) * (rcool / rvir)) {
    return 0.0001 * coolingGas / dt;
  } else {
    return 0.0;
  }
}

/**
 * @brief Eddington accretion rate: L_edd = 1.3e38 * M_BH erg/s, divided by the radiative energy
 *        per unit mass
 */
static double calculate_eddington_rate(const double black_hole_mass,
                                       const struct MimicConfig *run_params) {
  return (1.3e38 * black_hole_mass * 1e10 / run_params->Hubble_h) /
         (run_params->UnitEnergy_in_cgs / run_params->UnitTime_in_s) /
         (0.1 * 9e10); // 0.1 = radiative efficiency, 9e10 = c^2 in (km/s)^2
}

// ============================================================================
// HELPER FUNCTIONS
// ============================================================================

/**
 * @brief Implements AGN heating and black hole accretion
 *
 * Reduces CoolingGas based on AGN feedback. Accretion mode selected by AGN_RECIPE_ON,
 * all limited by Eddington rate. Updates BlackHoleMass, HotGas, MetalsHotGas, Rheat, Heating.
 */
static void do_AGN_heating(struct Halo *halo, struct ModuleContext *ctx, const double dt) {
  double AGNrate, EDDrate, AGNaccreted, AGNcoeff, AGNheating, metallicity;

  // Get properties
  const double hot_gas = halo->galaxy->HotGas;
  const double metals_hot_gas = halo->galaxy->MetalsHotGas;
  const double black_hole_mass = halo->galaxy->BlackHoleMass;
  const double lambda = halo->galaxy->CoolingLambda;
  const double rheat = halo->galaxy->Rheat;
  const double mvir = halo->Mvir;
  const double vvir = halo->Vvir;
  const double rvir = halo->Rvir;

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
    // Select AGN accretion mode
    if (AGN_RECIPE_ON == 2) {
      // Bondi-Hoyle accretion recipe
      AGNrate = calculate_agn_rate_bondi(black_hole_mass, vvir, lambda, ctx->params);
    } else if (AGN_RECIPE_ON == 3) {
      // Cold cloud accretion recipe
      AGNrate = calculate_agn_rate_cold_cloud(black_hole_mass, mvir, rcool, rvir, coolingGas, dt);
    } else {
      // Empirical (default) accretion recipe
      AGNrate = calculate_agn_rate_empirical(black_hole_mass, mvir, vvir, hot_gas, ctx->params);
    }

    EDDrate = calculate_eddington_rate(black_hole_mass, ctx->params);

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

/**
 * @brief Whether the galaxy has the four quantities the published heating is formed from
 */
static bool has_hot_halo_cooling(const struct Halo *halo) {
  return halo->galaxy->HotGas > 0.0 && halo->Rvir > 0.0 && halo->Vvir > 0.0 &&
         halo->galaxy->Rcool > 0.0;
}

/**
 * @brief Radio-mode heating as published: Croton et al. (2016), equations 16 to 20
 *
 * The heating is measured against the cooling rate of their equation 6, not against the cooling
 * already reduced by the heating radius, and the radius acts in the substep it is formed in. All
 * rates are taken from the galaxy as the module receives it:
 *
 *   C        = HotGas / t_dyn                           when Rcool > Rvir
 *            = (HotGas / Rvir) * Rcool / (2 t_dyn)      otherwise
 *   A        = min(Bondi, Eddington, C / b)
 *   Rheat    = max(Rheat, Rcool * b A / C)
 *   accreted = min(A dt, HotGas)
 *   cooled   = min(HotGas - accreted, C dt * max(0, 1 - Rheat / Rcool)), with the new Rheat
 *
 *   BlackHoleMass += accreted
 *   HotGas        -= accreted
 *   MetalsHotGas  -= Z accreted, or all of MetalsHotGas when accreted is all of HotGas
 *   Heating       += 0.5 b accreted Vvir^2 / dT
 *   CoolingGas     = cooled
 *
 * Symbols, with units (code time is (Mpc/h)/(km/s)):
 *
 *   HotGas, MetalsHotGas   hot gas and the metals in it [1e10 Msun/h]
 *   BlackHoleMass          black hole mass [1e10 Msun/h]
 *   CoolingGas             gas the substep cools, for sage_apply_cooling [1e10 Msun/h]
 *   accreted, cooled       masses moved in the substep [1e10 Msun/h]
 *   Z                      hot gas metallicity as mimic_get_metallicity returns it [dimensionless]:
 *                          MetalsHotGas / HotGas bounded to 0 to 1, 0 for metals not positive
 *   Rvir, Rcool            virial and cooling radius [Mpc/h]
 *   Rheat                  heating radius, which never shrinks [Mpc/h]
 *   Vvir                   virial velocity [km/s]
 *   t_dyn                  halo dynamical time, Rvir / Vvir [code time]
 *   dt                     the galaxy's substep [code time]
 *   dT                     the whole snapshot interval the substeps divide [code time]
 *   C                      cooling rate, not limited to the hot gas [1e10 Msun/h per code time]
 *   A                      black hole accretion rate [1e10 Msun/h per code time]
 *   Bondi, Eddington       accretion rates; RadioModeEfficiency scales Bondi [units of A]
 *   b                      mass kept hot per mass accreted, (1.34e5 / Vvir)^2 [dimensionless]
 *   Heating                heating rate averaged over dT [1e10 Msun/h (km/s)^2 per code time]
 *
 * In b, 1.34e5 km/s is sqrt(2 * 0.1) c, for a radiative efficiency of 0.1.
 *
 * The limit C / b on A is the one SAGE's code applies to its heating, which it holds to the
 * cooling, here measured against the full cooling; the paper states none. Heating beyond it would
 * put Rheat outside Rcool. The limits to the gas available act on the masses only, so
 * Rheat / Rcool does not depend on dt.
 *
 * Precondition: HotGas, Rvir, Vvir and Rcool are positive (has_hot_halo_cooling), and so is dT
 * (the caller's mimic_object_substep_dt status).
 */
static void apply_published_radio_heating(struct Halo *halo, const struct ModuleContext *ctx,
                                          const double dt) {
  struct GalaxyData *galaxy = halo->galaxy;
  const double hot_gas = galaxy->HotGas;
  const double black_hole_mass = galaxy->BlackHoleMass;
  const double rcool = galaxy->Rcool;
  const double vvir = halo->Vvir;
  const double t_dyn = halo->Rvir / vvir;

  const double cooling_rate =
      (rcool > halo->Rvir) ? hot_gas / t_dyn : (hot_gas / halo->Rvir) * rcool / (2.0 * t_dyn);
  const double heating_coeff = (1.34e5 / vvir) * (1.34e5 / vvir);

  double accretion_rate =
      fmin(calculate_agn_rate_bondi(black_hole_mass, vvir, galaxy->CoolingLambda, ctx->params),
           calculate_eddington_rate(black_hole_mass, ctx->params));
  double heating_rate = heating_coeff * accretion_rate;
  if (heating_rate > cooling_rate) {
    // Set to C itself, not b * (C / b), so that the ratio below is exactly 1
    heating_rate = cooling_rate;
    accretion_rate = cooling_rate / heating_coeff;
  }

  // Kept in double for the cooling below: the float store may round to either side of Rcool
  const double rheat = fmax(galaxy->Rheat, rcool * (heating_rate / cooling_rate));

  const double accreted = fmin(accretion_rate * dt, hot_gas);
  const double cooled =
      fmin(hot_gas - accreted, cooling_rate * dt * fmax(0.0, 1.0 - rheat / rcool));

  // Accreting the whole of the hot gas takes all its metals, where metallicity * accreted could
  // round to more than there are
  const double metals_hot_gas = galaxy->MetalsHotGas;
  const double metallicity = mimic_get_metallicity(hot_gas, metals_hot_gas);
  galaxy->BlackHoleMass += accreted;
  galaxy->HotGas -= accreted;
  galaxy->MetalsHotGas -= (accreted < hot_gas) ? metallicity * accreted : metals_hot_gas;
  galaxy->Rheat = rheat;
  galaxy->Heating += (0.5 * heating_coeff * accreted * vvir * vvir) / halo->dT;
  galaxy->CoolingGas = cooled;
}

// ============================================================================
// MODULE LIFECYCLE FUNCTIONS
// ============================================================================

int sage_radio_mode_heating_init(void) {
  // Optional: absent means 0, SAGE's heating
  PUBLISHED_RADIO_HEATING = 0;
  if (model_has_param("PublishedRadioHeating")) {
    LOAD_AND_VALIDATE_OPTION("PublishedRadioHeating", PUBLISHED_RADIO_HEATING, 1,
                             "0=SAGE's heating, 1=Croton et al. (2016) equations 16 to 20");
  }

  // Under sustained heating SAGE's radius moves out over successive substeps to a limit above the
  // published one, so the published form suppresses less cooling or as much: the range is wider
  const double max_efficiency = PUBLISHED_RADIO_HEATING ? 10.0 : 1.0;
  LOAD_AND_VALIDATE_RANGE_INCLUSIVE("RadioModeEfficiency", RADIO_MODE_EFFICIENCY, 0.0,
                                    max_efficiency, "AGN radio mode heating efficiency");
  LOAD_AND_VALIDATE_OPTION("AGNrecipe", AGN_RECIPE_ON, 3,
                           "0=off, 1=empirical, 2=Bondi, 3=cold cloud");
  if (PUBLISHED_RADIO_HEATING && AGN_RECIPE_ON != 2) {
    ERROR_LOG("PublishedRadioHeating = 1 requires AGNrecipe = 2 (Bondi), got AGNrecipe = %d",
              AGN_RECIPE_ON);
    return -1;
  }

  /* Placement, checked in every substep phase that holds this module when the partner is
   * configured: the budget, whose cooling values this module reads, before it, and the apply
   * step, which commits the suppressed mass, after it, in that same phase (a second entry of
   * this module in another phase is held to the same order there) */
  const bool budget_configured = module_configured_anywhere("sage_calculate_cooling_budget");
  const bool apply_configured = module_configured_anywhere("sage_apply_cooling");
  for (int p = 0; p < MimicConfig.num_substep_phases; p++) {
    const struct ModulePhaseConfig *phase = &MimicConfig.substep_phases[p];
    if (!module_configured_in_phase("sage_radio_mode_heating", phase->modules, phase->num_modules,
                                    PROCESSING_MODE_BY_GALAXY)) {
      continue;
    }
    if (budget_configured &&
        !module_precedes_in_phase("sage_calculate_cooling_budget", "sage_radio_mode_heating",
                                  phase->modules, phase->num_modules)) {
      ERROR_LOG("sage_radio_mode_heating requires sage_calculate_cooling_budget to precede it in "
                "substep phase '%s' — "
                "otherwise it reads the previous substep's cooling",
                phase->name);
      return -1;
    }
    if (apply_configured &&
        !module_precedes_in_phase("sage_radio_mode_heating", "sage_apply_cooling", phase->modules,
                                  phase->num_modules)) {
      ERROR_LOG("sage_radio_mode_heating must precede sage_apply_cooling in substep phase '%s' — "
                "otherwise the apply "
                "step commits the unsuppressed cooling",
                phase->name);
      return -1;
    }
  }

  VERBOSE_LOG("SAGE radio-mode AGN heating module initialized");
  VERBOSE_LOG("  RadioModeEfficiency = %.4f", RADIO_MODE_EFFICIENCY);
  VERBOSE_LOG("  AGNrecipe = %d (0=off, 1=empirical, 2=Bondi, 3=cold cloud)", AGN_RECIPE_ON);
  VERBOSE_LOG("  PublishedRadioHeating = %d (0=SAGE's heating, 1=Croton et al. (2016) equations 16 "
              "to 20)",
              PUBLISHED_RADIO_HEATING);
  return 0;
}

int sage_radio_mode_heating_process(struct ModuleContext *ctx, struct Halo *halos, int ngal) {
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

  if (PUBLISHED_RADIO_HEATING) {
    // Without hot gas, a halo or a cooling radius nothing is accreted or cooled; Rheat is kept
    if (!has_hot_halo_cooling(halo)) {
      halo->galaxy->CoolingGas = 0.0;
      return 0;
    }
  } else if (!(halo->galaxy->CoolingGas > 0.0 && AGN_RECIPE_ON > 0)) {
    // Only apply AGN heating if cooling is occurring and AGN is enabled
    // (SAGE parity: cooling_recipe gates do_AGN_heating on coolingGas > 0.0)
    return 0;
  }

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

  if (PUBLISHED_RADIO_HEATING) {
    apply_published_radio_heating(halo, ctx, dt_obj);
  } else {
    do_AGN_heating(halo, ctx, dt_obj);
  }

  return 0;
}

int sage_radio_mode_heating_cleanup(void) {
  VERBOSE_LOG("SAGE radio-mode heating module cleaned up");
  return 0;
}
