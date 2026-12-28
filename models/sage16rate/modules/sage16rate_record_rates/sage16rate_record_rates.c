/**
 * @file    sage16rate_record_rates.c
 * @brief   Turns the masses the rate laws moved in a snapshot into the output rates
 *
 * The rate phase gathers in observers the mass its transfers move. Once the interval is over, this
 * module adds the mass or the energy each amount stands for, per unit time, to the outputs:
 *
 *     StarFormationRate    += DiscStarsFormed / ((1 - R) * dT)
 *     SupernovaOutflowRate += ReheatedGas / dT
 *     Cooling              += 0.5 * Vvir^2 * CooledGas / dT
 *     Heating              += 0.5 * (1.34e5 km/s)^2 * RadioModeAccretedGas / dT
 *
 * The starbursts have already added theirs to the first two. The mass that moved into stars is what
 * is left after recycling, so the division by 1 - R gives the mass that formed.
 *
 * Symbols, in internal units:
 *     DiscStarsFormed        mass that star formation in the disc added to the stars in the
 *                            interval, after recycling [1e10 Msun/h]
 *     R                      RecycleFraction, the fraction of the mass of stars formed that
 *                            returns to the cold gas [dimensionless, below 1]
 *     ReheatedGas            cold gas that the supernovae of star formation in the disc reheated in
 *                            the interval [1e10 Msun/h]
 *     CooledGas              hot gas that cooled in the interval [1e10 Msun/h]
 *     RadioModeAccretedGas   hot gas the black hole accreted in the interval [1e10 Msun/h]
 *     Vvir                   virial velocity of the galaxy's halo [km/s]
 *     dT                     time between the galaxy's previous snapshot and this one
 *                            [(Mpc/h) / (km/s)]
 *     1.34e5 km/s            sqrt(2 * 0.1) times the speed of light, the velocity whose square is
 *                            twice the energy a unit of accreted mass releases
 *     StarFormationRate, SupernovaOutflowRate   mean rates over the interval [1e10 Msun/h per
 *                            time], written in Msun/yr
 *     Cooling, Heating       mean power over the interval [1e10 Msun/h (km/s)^2 per time], written
 *                            as log10(erg/s)
 *
 * Reference: Croton et al. (2006, 2016)
 */

#include "error.h"
#include "globals.h"
#include "module_interface.h"
#include "module_registry.h"
#include "module_system/parameter_helpers.h"
#include "shared/recycle_fraction.h"
#include "shared/sage_constants.h"
#include "types.h"

static double RECYCLE_FRACTION;

int sage16rate_record_rates_init(void) {
  static const char name[] = "sage16rate_record_rates";

  /* The observers hold the whole interval's amounts, so a second entry, or one inside the
   * substeps, would count them more than once. */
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
    ERROR_LOG("%s must be configured exactly once, in post_timestep: it adds the whole interval's "
              "amounts to the output rates",
              name);
    return -1;
  }

  LOAD_PARAM_DOUBLE("RecycleFraction", RECYCLE_FRACTION);
  if (mimic_validate_recycle_fraction(name, RECYCLE_FRACTION) != 0) {
    return -1;
  }

  VERBOSE_LOG("SAGE rate recording module initialized");
  VERBOSE_LOG("  RecycleFraction = %.3f", RECYCLE_FRACTION);
  return 0;
}

int sage16rate_record_rates_process(struct ModuleContext *ctx, struct Halo *halos, int ngal) {
  (void)ctx;
  if (ngal != 1) {
    ERROR_LOG("process_by_galaxy expects ngal=1, got %d", ngal);
    return -1;
  }

  const double Vvir = halos[0].Vvir;
  const double dT = halos[0].dT;
  struct GalaxyData *galaxy = halos[0].galaxy;

  /* A galaxy at the first snapshot of the list has no interval behind it, so nothing moved. */
  if (galaxy == NULL || dT <= 0.0) {
    return 0;
  }

  galaxy->StarFormationRate += galaxy->DiscStarsFormed / ((1.0 - RECYCLE_FRACTION) * dT);
  galaxy->SupernovaOutflowRate += galaxy->ReheatedGas / dT;
  galaxy->Cooling += 0.5 * Vvir * Vvir * galaxy->CooledGas / dT;
  galaxy->Heating +=
      0.5 * SAGE_RADIO_MODE_VELOCITY * SAGE_RADIO_MODE_VELOCITY * galaxy->RadioModeAccretedGas / dT;
  return 0;
}

int sage16rate_record_rates_cleanup(void) { return 0; }
