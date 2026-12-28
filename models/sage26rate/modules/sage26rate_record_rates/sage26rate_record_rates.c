/**
 * @file    sage26rate_record_rates.c
 * @brief   Writes the output rates of a snapshot from the masses that moved and the final state
 *
 * Runs once per galaxy, after the last substep.
 *
 * Means over the interval. The rate phase gathers in observers the mass the cooling law moves, and
 * the supernova modules and the starbursts add the mass they reheat to SupernovaOutflowRate. With
 * dT the galaxy's own interval:
 *
 *     Cooling                  = 0.5 * Vvir^2 * CooledGas / dT
 *     Heating                  = 0.5 * (1.34e5 km/s)^2 * RadioModeAccretedGas / dT
 *     RadioModeBHaccretionMass = RadioModeAccretedGas
 *     SupernovaOutflowRate     = reheated mass / dT
 *
 * Values at the end of the interval, from the law of sage26rate_cooling at that state. k, c, a, b,
 * f_s, rcool, t_dyn, t_cool and t_ff are the symbols of that module's file comment:
 *
 *     CoolingRate = F + k * CGM                      with  F = (c - b * a) * Hot
 *     mdot_stream = F * s                            with  s = f_s / (c * t_dyn)
 *     mdot_cool   = F * (1 - s)
 *
 * s is the share of the cold streams in c, the rate without heating. The next three describe one
 * reservoir: the one the galaxy's Regime names if the law runs there, otherwise the other.
 *
 *                      hot gas        CGM      neither law runs
 *     tcool            t_dyn          t_cool   0
 *     tff              -1             t_ff     -1
 *     RcoolToRvir      rcool / Rvir   -1       -1
 *
 * Symbols, in internal units:
 *     CooledGas              hot gas and CGM that cooled in the interval [1e10 Msun/h]
 *     RadioModeAccretedGas   hot gas the black hole accreted in the interval [1e10 Msun/h]
 *     Hot, CGM               HotGas and CGMgas at the end of the interval [1e10 Msun/h]
 *     Vvir, Rvir             virial velocity [km/s] and radius [Mpc/h] of the galaxy's halo
 *     dT                     time between the galaxy's previous snapshot and this one
 *                            [(Mpc/h) / (km/s)]
 *     1.34e5 km/s            the velocity whose square is twice the energy a unit of accreted mass
 *                            releases
 *     F                      flux of the hot gas into the cold gas [1e10 Msun/h per time]
 *
 * CoolingRate is written in Msun/Gyr, mdot_cool and mdot_stream in Msun/yr, tcool and tff in Gyr/h.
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
#include "module_system/physical_constants.h"
#include "modules/sage26rate_cooling/sage26rate_cooling.h"
#include "shared/sage_cgm_routing.h"
#include "shared/sage_constants.h"
#include "types.h"

/** Whether the run has the cooling law. Without it neither reservoir cools. */
static int COOLING_CONFIGURED;

/** Set the six values that describe cooling at the end of the interval; non-zero if the law fails
 */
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
  if (hot_runs) {
    const double x = sage26rate_cooling_x(galaxy->HotGas, galaxy->MetalsHotGas, halo->Vvir, config);
    rcool_to_rvir = sage26rate_cooling_radius(halo, x, config) / halo->Rvir;
    const double f_s = sage26rate_cooling_stream_fraction(halo, ctx->redshift, config);
    const double c_t_dyn = f_s + (1.0 - f_s) * fmin(1.0, rcool_to_rvir / 2.0);
    stream_share = c_t_dyn > 0.0 ? f_s / c_t_dyn : 0.0;
  }

  /* From 1e10 Msun/h per internal time; h is in the mass and in the time, and cancels */
  const double to_msun_per_gyr = 1.0e10 * SAGE_SEC_PER_GIGAYEAR / config->UnitTime_in_s;
  const double to_msun_per_yr =
      config->UnitMass_in_g / config->UnitTime_in_s * SEC_PER_YEAR / SOLAR_MASS;
  const double to_gyr_per_h = config->UnitTime_in_s / SAGE_SEC_PER_GIGAYEAR;

  galaxy->CoolingRate = (float)((hot_flux + cgm_flux) * to_msun_per_gyr);
  galaxy->mdot_stream = (float)(hot_flux * stream_share * to_msun_per_yr);
  galaxy->mdot_cool = (float)(hot_flux * (1.0 - stream_share) * to_msun_per_yr);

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

  COOLING_CONFIGURED = module_in_substep_phase("sage26rate_cooling", PROCESSING_MODE_RATES);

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
    galaxy->Cooling = 0.5 * Vvir * Vvir * galaxy->CooledGas / dT;
    galaxy->Heating = 0.5 * SAGE_RADIO_MODE_VELOCITY * SAGE_RADIO_MODE_VELOCITY *
                      galaxy->RadioModeAccretedGas / dT;
    galaxy->RadioModeBHaccretionMass = (float)galaxy->RadioModeAccretedGas;
    galaxy->SupernovaOutflowRate = (float)(galaxy->SupernovaOutflowRate / dT);
  } else {
    /* A galaxy at the first snapshot of the list has no interval behind it, so no rate over it. */
    galaxy->Cooling = 0.0;
    galaxy->Heating = 0.0;
    galaxy->RadioModeBHaccretionMass = 0.0f;
    galaxy->SupernovaOutflowRate = 0.0f;
  }

  return record_cooling_state(ctx, halo);
}

int sage26rate_record_rates_cleanup(void) { return 0; }
