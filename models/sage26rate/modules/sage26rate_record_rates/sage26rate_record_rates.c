/**
 * @file    sage26rate_record_rates.c
 * @brief   Writes the output rates of a snapshot from the masses that moved and the final state
 *
 * Runs once per galaxy, after the last substep.
 *
 * Means over the interval. The rate phase gathers in observers the mass its laws move. With dT the
 * galaxy's own interval:
 *
 *     StarFormationRate        = rate of the bursts + DiscStarsFormed / ((1 - R) * dT)
 *     SupernovaOutflowRate     = (mass the bursts reheated + ReheatedGas) / dT
 *     Cooling                  = 0.5 * Vvir^2 * CooledGas / dT
 *     Heating                  = 0.5 * (1.34e5 km/s)^2 * RadioModeAccretedGas / dT
 *     RadioModeBHaccretionMass = RadioModeAccretedGas
 *
 * A starburst adds the rate of its stars to StarFormationRate, and the mass it reheats, not yet a
 * rate, to SupernovaOutflowRate. The mass that moved into stars is what is left after recycling, so
 * the division by 1 - R gives the mass that formed.
 *
 * Values at the end of the interval, from the law of sage26rate_star_formation at that state. The
 * galaxy need not form stars, and may be in a feedback-free burst:
 *
 *     MassLoading = eta
 *     H2gas       = M_H2
 *     H1gas       = max(0, 0.74 * Cold - M_H2) * (1 - f_ion)
 *
 * Values at the end of the interval, from the law of sage26rate_cooling at that state. k, c, a, b,
 * rcool, t_dyn, t_cool and t_ff are the symbols of that module's file comment:
 *
 *     CoolingRate = F + k * CGM                      with  F = (c - b * a) * Hot
 *     mdot_stream = F * s
 *     mdot_cool   = F * i
 *
 * s and i are the shares in c, the rate without heating, of the cold streams and of the gas inside
 * the cooling radius, which the law's own function gives with c. The next three describe one
 * reservoir: the one the galaxy's Regime names if the law runs there, otherwise the other.
 *
 *                      hot gas        CGM      neither law runs
 *     tcool            t_dyn          t_cool   0
 *     tff              -1             t_ff     -1
 *     RcoolToRvir      rcool / Rvir   -1       -1
 *
 * Symbols, in internal units:
 *     DiscStarsFormed        mass that star formation in the disc added to the stars in the
 *                            interval, after recycling [1e10 Msun/h]
 *     R                      RecycleFraction, the fraction of the mass of stars formed that
 *                            returns to the cold gas [dimensionless, below 1]
 *     ReheatedGas            cold gas that the supernovae of those stars reheated in the interval
 *                            [1e10 Msun/h]
 *     CooledGas              hot gas and CGM that cooled in the interval [1e10 Msun/h]
 *     RadioModeAccretedGas   hot gas the black hole accreted in the interval [1e10 Msun/h]
 *     Hot, CGM, Cold         HotGas, CGMgas and ColdGas at the end of the interval [1e10 Msun/h]
 *     eta                    gas reheated per unit of stars formed, in a feedback-free burst at
 *                            most FFBMaxMassLoading [dimensionless]
 *     M_H2                   molecular part of the cold gas (shared/sage_h2_physics.h)
 *                            [1e10 Msun/h]
 *     0.74                   hydrogen fraction of the cold gas [dimensionless]
 *     f_ion                  ionised fraction of the disc's atomic gas (shared/sage_hi_physics.h)
 *                            [dimensionless]
 *     Vvir, Rvir             virial velocity [km/s] and radius [Mpc/h] of the galaxy's halo
 *     dT                     time between the galaxy's previous snapshot and this one
 *                            [(Mpc/h) / (km/s)]
 *     1.34e5 km/s            the velocity whose square is twice the energy a unit of accreted mass
 *                            releases
 *     F                      flux of the hot gas into the cold gas [1e10 Msun/h per time]
 *
 * The two rates of the first group, mdot_cool and mdot_stream are written in Msun/yr, CoolingRate
 * in Msun/Gyr, tcool and tff in Gyr/h.
 *
 * Reference: Croton et al. (2006, 2016)
 *
 * Physics from SAGE26 (MIT; Copyright (c) 2019-2026 Semi-Analytic Galaxy Evolution (SAGE)); see
 * models/sage26rate/LICENSE-SAGE26.
 */

#include <math.h>

#include "error.h"
#include "globals.h"
#include "module_interface.h"
#include "module_registry.h"
#include "module_system/generated/rate_contracts.h"
#include "module_system/parameter_helpers.h"
#include "module_system/physical_constants.h"
#include "modules/sage26rate_cooling/sage26rate_cooling.h"
#include "modules/sage26rate_star_formation/sage26rate_star_formation.h"
#include "shared/recycle_fraction.h"
#include "shared/sage_cgm_routing.h"
#include "shared/sage_constants.h"
#include "shared/sage_h2_physics.h"
#include "shared/sage_hi_physics.h"
#include "types.h"

/** Whether the run has the cooling law. Without it neither reservoir cools. */
static int COOLING_CONFIGURED;

/** Whether the run has the star formation law, which defines the mass loading */
static int STAR_FORMATION_CONFIGURED;

static double RECYCLE_FRACTION;

/** Set the mass loading and the two phases of the cold gas's hydrogen at the end of the interval */
static void record_cold_gas_state(const struct ModuleContext *ctx, const struct Halo *halo) {
  struct GalaxyData *galaxy = halo->galaxy;
  const double hubble_h = ctx->params->Hubble_h;
  galaxy->MassLoading = STAR_FORMATION_CONFIGURED
                            ? (float)sage26rate_star_formation_mass_loading(halo, ctx->redshift)
                            : 0.0f;
  galaxy->H2gas = (float)mimic_sage_molecular_gas(galaxy, hubble_h);
  mimic_sage_calculate_h1gas(galaxy, hubble_h);
}

/** Set the six cooling values at the end of the interval; non-zero if the law fails */
static int record_cooling_state(const struct ModuleContext *ctx, const struct Halo *halo) {
  struct GalaxyData *galaxy = halo->galaxy;
  const struct MimicConfig *config = ctx->params;
  const int hot_runs = COOLING_CONFIGURED && sage26rate_cooling_hot_law_runs(halo);
  const int cgm_runs = COOLING_CONFIGURED && sage26rate_cooling_cgm_law_runs(halo);

  double coefficients[SAGE26RATE_COOLING_NUM_TRANSFERS] = {0.0};
  if (hot_runs || cgm_runs) {
    const struct RateContext rate_ctx = {.snapshot_number = ctx->snapshot_number,
                                         .redshift = ctx->redshift,
                                         .time = ctx->time,
                                         .params = config};
    if (sage26rate_cooling_rates(&rate_ctx, halo, coefficients) != 0) {
      return -1;
    }
  }
  const double hot_flux = coefficients[SAGE26RATE_COOLING_TRANSFER_HOT_COOLING] * galaxy->HotGas;
  const double cgm_flux = coefficients[SAGE26RATE_COOLING_TRANSFER_CGM_COOLING] * galaxy->CGMgas;

  double rcool_to_rvir = 0.0;
  double stream_share = 0.0;
  double inner_share = 0.0;
  if (hot_runs) {
    const double x = sage26rate_cooling_x(galaxy->HotGas, galaxy->MetalsHotGas, halo->Vvir, config);
    const double rcool = sage26rate_cooling_radius(halo, x, config);
    rcool_to_rvir = rcool / halo->Rvir;
    (void)sage26rate_cooling_unheated_rate(halo, rcool, ctx->redshift, config, &stream_share,
                                           &inner_share);
  }

  /* From 1e10 Msun/h per internal time; h is in the mass and in the time, and cancels */
  const double to_msun_per_gyr = 1.0e10 * SAGE_SEC_PER_GIGAYEAR / config->UnitTime_in_s;
  const double to_msun_per_yr =
      config->UnitMass_in_g / config->UnitTime_in_s * SEC_PER_YEAR / SOLAR_MASS;
  const double to_gyr_per_h = config->UnitTime_in_s / SAGE_SEC_PER_GIGAYEAR;

  galaxy->CoolingRate = (float)((hot_flux + cgm_flux) * to_msun_per_gyr);
  galaxy->mdot_stream = (float)(hot_flux * stream_share * to_msun_per_yr);
  galaxy->mdot_cool = (float)(hot_flux * inner_share * to_msun_per_yr);

  const int names_cgm = galaxy->Regime == MIMIC_SAGE_REGIME_CGM;
  if (cgm_runs && (names_cgm || !hot_runs)) {
    galaxy->tcool = (float)(sage26rate_cooling_cgm_time(halo, config) * to_gyr_per_h);
    galaxy->tff = (float)(sage26rate_cooling_free_fall_time(halo, config) * to_gyr_per_h);
    galaxy->RcoolToRvir = -1.0f;
  } else if (hot_runs) {
    galaxy->tcool = (float)(halo->Rvir / halo->Vvir * to_gyr_per_h);
    galaxy->tff = -1.0f;
    galaxy->RcoolToRvir = (float)rcool_to_rvir;
  } else {
    galaxy->tcool = 0.0f;
    galaxy->tff = -1.0f;
    galaxy->RcoolToRvir = -1.0f;
  }
  return 0;
}

int sage26rate_record_rates_init(void) {
  static const char name[] = "sage26rate_record_rates";

  /* A second entry would divide the reheated mass by dT again, and one inside the substeps would
   * divide it before the interval is over. */
  int elsewhere =
      module_count_phase_entries(name, MimicConfig.pre_timestep, MimicConfig.num_pre_timestep,
                                 PROCESSING_MODE_BY_GALAXY, NULL);
  for (int p = 0; p < MimicConfig.num_substep_phases; p++) {
    const struct ModulePhaseConfig *phase = &MimicConfig.substep_phases[p];
    elsewhere += module_count_phase_entries(name, phase->modules, phase->num_modules,
                                            PROCESSING_MODE_BY_GALAXY, NULL);
  }
  const int entries =
      module_count_phase_entries(name, MimicConfig.post_timestep, MimicConfig.num_post_timestep,
                                 PROCESSING_MODE_BY_GALAXY, NULL);
  if (entries != 1 || elsewhere != 0) {
    ERROR_LOG("%s must be configured exactly once, in post_timestep: it divides the whole "
              "interval's masses by the interval",
              name);
    return -1;
  }

  LOAD_PARAM_DOUBLE("RecycleFraction", RECYCLE_FRACTION);
  if (mimic_validate_recycle_fraction(name, RECYCLE_FRACTION) != 0) {
    return -1;
  }
  COOLING_CONFIGURED = module_in_substep_phase("sage26rate_cooling", PROCESSING_MODE_RATES);
  STAR_FORMATION_CONFIGURED =
      module_in_substep_phase("sage26rate_star_formation", PROCESSING_MODE_RATES);

  VERBOSE_LOG("SAGE26 rate recording module initialized");
  return 0;
}

int sage26rate_record_rates_process(struct ModuleContext *ctx, struct Halo *halos, int ngal) {
  if (ngal != 1) {
    ERROR_LOG("process_by_galaxy expects ngal=1, got %d", ngal);
    return -1;
  }
  const struct Halo *halo = &halos[0];
  struct GalaxyData *galaxy = halo->galaxy;
  const double Vvir = halo->Vvir;
  const double dT = halo->dT;
  if (galaxy == NULL) {
    return 0;
  }

  if (dT > 0.0) {
    const double disc_stars = galaxy->DiscStarsFormed / (1.0 - RECYCLE_FRACTION);
    galaxy->StarFormationRate = (float)(galaxy->StarFormationRate + disc_stars / dT);
    galaxy->SupernovaOutflowRate =
        (float)((galaxy->SupernovaOutflowRate + galaxy->ReheatedGas) / dT);
    galaxy->Cooling = 0.5 * Vvir * Vvir * galaxy->CooledGas / dT;
    galaxy->Heating = 0.5 * SAGE_RADIO_MODE_VELOCITY * SAGE_RADIO_MODE_VELOCITY *
                      galaxy->RadioModeAccretedGas / dT;
    galaxy->RadioModeBHaccretionMass = (float)galaxy->RadioModeAccretedGas;
  } else {
    /* A galaxy at the first snapshot of the list has no interval behind it, so no rate over it. */
    galaxy->SupernovaOutflowRate = 0.0f;
    galaxy->Cooling = 0.0;
    galaxy->Heating = 0.0;
    galaxy->RadioModeBHaccretionMass = 0.0f;
  }

  record_cold_gas_state(ctx, halo);
  return record_cooling_state(ctx, halo);
}

int sage26rate_record_rates_cleanup(void) { return 0; }
