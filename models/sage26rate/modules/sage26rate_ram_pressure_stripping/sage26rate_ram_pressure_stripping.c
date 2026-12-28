/**
 * @file    sage26rate_ram_pressure_stripping.c
 * @brief   SAGE26 ram-pressure stripping module - cold gas stripped from satellites' discs
 *
 * Implements SAGE26's ram_pressure_strip_cold_gas for its bulk disc (DarkSAGEMode 0, the only
 * mode the package accepts). A live Type 1 satellite inside its FoF central's Rvir feels the ram
 * pressure P_ram = rho v^2 of the central's hot-phase gas, where v is its velocity relative to the
 * central and rho the central's HotGas as the singular isothermal sphere HotGas / (4 pi Rvir r^2)
 * plus its CGMgas in the CGM recipe's profile (mimic_sage_cgm_gas_density), both at the
 * satellite's physical distance r from the central (periodic comoving separation times the scale
 * factor of the snapshot being evolved to). The satellite's cold gas and disc stars are
 * exponential discs of scale radius DiskScaleRadius, with central restoring pressure
 * P0 = 2 pi G Sigma_gas,0 (Sigma_gas,0 + Sigma_*,0); the gas beyond x_s = 0.5 ln(P0 / P_ram)
 * scale radii (all of it if P_ram >= P0) is stripped. RamPressureRadius holds the truncation x_t
 * as a ratchet: the gas left fills the truncated disc, and only the gas between x_s and x_t,
 * ColdGas (1 - m(x_s) / m(x_t)) with m(x) the disc mass fraction inside x, is removed, when
 * x_s < x_t. The stripped gas and its metals join the satellite's own CGM (CGMrecipeOn 1 and the
 * satellite's Regime 0) or hot gas, and H2gas and H1gas are fitted into the hydrogen of the cold
 * gas left. Every Type 0 row's RamPressureRadius is reset to -1 (untruncated) at its turn.
 *
 * The required parameter RamPressureStrippingOn (0 or 1) switches the stripping; at 0 the module
 * strips nothing, and at 1 init refuses a pipeline without sage26rate_set_disk_scale_radius in
 * pre_timestep. CGMrecipeOn (0 or 1) selects the destination.
 *
 * Reference: Gunn & Gott (1972); Stevens et al. (2016)
 *
 * Physics from SAGE26 (MIT; Copyright (c) 2019-2026 Semi-Analytic Galaxy Evolution (SAGE)); see
 * models/sage26rate/LICENSE-SAGE26.
 */

#include <math.h>

#include "error.h"
#include "globals.h"
#include "module_system/parameter_helpers.h"
#include "shared/metallicity.h"
#include "shared/sage_cgm_routing.h"
#include "shared/sage_cooling_physics.h"
#include "shared/sage_sf_feedback_physics.h"
#include "module_interface.h"
#include "module_registry.h"
#include "types.h"

// ============================================================================
// MODULE PARAMETERS
// ============================================================================

#define MODULE_NAME "sage26rate_ram_pressure_stripping"

/* RamPressureRadius of a disc no ram pressure has truncated */
#define RAM_PRESSURE_RADIUS_UNTRUNCATED -1.0f

/* SAGE26's RamPressureStrippingOn (0 off, 1 on), required and checked at init */
static int RAM_PRESSURE_STRIPPING_ON;

/* SAGE26's CGMrecipeOn (0 hot-gas destination, 1 regime-aware CGM destination), required and
 * checked at init */
static int CGM_RECIPE_ON;

// ============================================================================
// PHYSICS HELPERS
// ============================================================================

/* SAGE26's exp_disc_mass_inside: the mass fraction of an exponential disc inside x = r / r_d */
static double exp_disc_mass_inside(const double x) { return 1.0 - (1.0 + x) * exp(-x); }

/*
 * SAGE26's darksage_satellite_radius: the physical distance between the satellite and the central,
 * the periodic comoving separation of their float positions (each component a float difference,
 * wrapped into [-BoxSize / 2, BoxSize / 2]) times the scale factor
 */
static double satellite_radius(const struct Halo *central, const struct Halo *satellite,
                               const double box_size, const double scale_factor) {
  double r2 = 0.0;
  for (int k = 0; k < 3; k++) {
    double dx = satellite->Pos[k] - central->Pos[k];
    if (dx > 0.5 * box_size)
      dx -= box_size;
    if (dx < -0.5 * box_size)
      dx += box_size;
    r2 += dx * dx;
  }
  return sqrt(r2) * scale_factor;
}

// ============================================================================
// MODULE LIFECYCLE FUNCTIONS
// ============================================================================

int sage26rate_ram_pressure_stripping_init(void) {
  /* Required, no default: a missing key fails here */
  LOAD_PARAM_INT("RamPressureStrippingOn", RAM_PRESSURE_STRIPPING_ON);
  if (RAM_PRESSURE_STRIPPING_ON != 0 && RAM_PRESSURE_STRIPPING_ON != 1) {
    ERROR_LOG("%s: RamPressureStrippingOn = %d is not supported: the package accepts only 0 (no "
              "ram-pressure stripping) and 1 (ram-pressure stripping of satellites' cold gas)",
              MODULE_NAME, RAM_PRESSURE_STRIPPING_ON);
    return -1;
  }

  LOAD_PARAM_INT("CGMrecipeOn", CGM_RECIPE_ON);
  if (mimic_sage_validate_cgm_recipe_on(MODULE_NAME, CGM_RECIPE_ON) != 0) {
    return -1;
  }

  // Every DiskScaleRadius is 0 without its producer, and then nothing is stripped
  if (RAM_PRESSURE_STRIPPING_ON == 1 &&
      !module_configured_in_phase("sage26rate_set_disk_scale_radius", MimicConfig.pre_timestep,
                                  MimicConfig.num_pre_timestep, PROCESSING_MODE_FULL_HALO)) {
    ERROR_LOG(
        "%s: RamPressureStrippingOn 1 requires sage26rate_set_disk_scale_radius in pre_timestep "
        "as process_full_halo: every DiskScaleRadius would be 0 and nothing stripped",
        MODULE_NAME);
    return -1;
  }

  VERBOSE_LOG("SAGE ram-pressure stripping module initialized");
  VERBOSE_LOG("  RamPressureStrippingOn = %d", RAM_PRESSURE_STRIPPING_ON);
  VERBOSE_LOG("  CGMrecipeOn = %d", CGM_RECIPE_ON);

  return 0;
}

/**
 * Positions, velocities, the central's Rvir and the reservoirs are the floats SAGE26 holds: the
 * position and velocity differences and StellarMass - BulgeMass are float subtractions, the rest
 * is double arithmetic, and the reservoirs are stored as floats.
 */
int sage26rate_ram_pressure_stripping_process(struct ModuleContext *ctx, struct Halo *halos,
                                              int ngal) {
  // By galaxy, so a Type 1 is stripped at its own turn, after the central's update in the substep
  if (ngal != 1) {
    ERROR_LOG("process_by_galaxy expects ngal=1, got %d", ngal);
    return -1;
  }

  struct Halo *halo = &halos[0];
  struct GalaxyData *sat = halo->galaxy;
  if (sat == NULL) {
    return 0;
  }

  // A central's disc is not truncated by ram pressure
  if (halo->Type == 0) {
    sat->RamPressureRadius = RAM_PRESSURE_RADIUS_UNTRUNCATED;
    return 0;
  }

  // Only a live Type 1 satellite is stripped; orphans keep their cold gas
  if (RAM_PRESSURE_STRIPPING_ON == 0 || halo->Type != 1) {
    return 0;
  }

  // The core always supplies the run parameters and the FoF central, whose galaxy exists
  if (ctx == NULL || ctx->params == NULL || ctx->central_galaxy == NULL ||
      ctx->central_galaxy->galaxy == NULL) {
    ERROR_LOG("No FoF central or run parameters available for ram-pressure stripping (halo %lld)",
              halo->HaloNr);
    return -1;
  }

  const struct Halo *central_halo = ctx->central_galaxy;
  const struct GalaxyData *cen = central_halo->galaxy;
  const float cen_rvir = (float)central_halo->Rvir;

  if (sat->ColdGas <= 0.0 || cen->HotGas + cen->CGMgas <= 0.0 || cen_rvir <= 0.0) {
    return 0;
  }

  // The ram pressure of the central's hot-phase gas at the satellite's physical distance; the
  // scale factor is that of the snapshot being evolved to
  const double r = satellite_radius(central_halo, halo, ctx->params->BoxSize,
                                    ctx->params->AA[ctx->snapshot_number]);
  if (r <= 0.0 || r > cen_rvir) {
    return 0;
  }
  double v2 = 0.0;
  for (int k = 0; k < 3; k++) {
    const double dv = halo->Vel[k] - central_halo->Vel[k];
    v2 += dv * dv;
  }
  const double rho_hot = (cen->HotGas > 0.0) ? cen->HotGas / (4.0 * M_PI * cen_rvir * r * r) : 0.0;
  const double rho_cgm = mimic_sage_cgm_gas_density(r, cen_rvir, cen->CGMgas);
  const double P_ram = (rho_hot + rho_cgm) * v2;
  if (P_ram <= 0.0) {
    return 0;
  }

  // The restoring pressure of the exponential disc, truncated at x_t once ram pressure has acted
  const double r_d = sat->DiskScaleRadius;
  if (r_d <= 0.0) {
    return 0;
  }
  const int truncated = (sat->RamPressureRadius >= 0.0f);
  const double x_t = sat->RamPressureRadius;
  const double m_t = truncated ? exp_disc_mass_inside(x_t) : 1.0;
  // SAGE parity: a disc truncated at x_t = 0 has m_t = 0, so it is never stripped again
  if (m_t <= 0.0) {
    return 0;
  }
  const double area = 2.0 * M_PI * r_d * r_d;
  const double sigma_gas0 = sat->ColdGas / (area * m_t);
  const double disc_stars = sat->StellarMass - sat->BulgeMass;
  const double sigma_star0 = (disc_stars > 0.0) ? disc_stars / area : 0.0;
  const double P0 = 2.0 * M_PI * ctx->params->G * sigma_gas0 * (sigma_gas0 + sigma_star0);

  // The stripping radius, and the gas between it and the old truncation
  const double x_s = (P_ram >= P0) ? 0.0 : 0.5 * log(P0 / P_ram);
  if (truncated && x_s >= x_t) {
    return 0;
  }
  double stripped = sat->ColdGas * (1.0 - exp_disc_mass_inside(x_s) / m_t);
  // SAGE parity: the truncation is written only when gas is stripped
  if (stripped <= 0.0) {
    return 0;
  }
  if (stripped > sat->ColdGas)
    stripped = sat->ColdGas;
  sat->RamPressureRadius = (float)x_s;
  double metals = (stripped >= sat->ColdGas)
                      ? sat->MetalsColdGas
                      : mimic_get_metallicity(sat->ColdGas, sat->MetalsColdGas) * stripped;
  if (metals > sat->MetalsColdGas)
    metals = sat->MetalsColdGas;

  // The gas and its metals join the satellite's own hot-phase reservoir
  const int to_cgm = mimic_sage_cgm_reservoir_selected(CGM_RECIPE_ON, sat->Regime);
  float *const hot_gas = to_cgm ? &sat->CGMgas : &sat->HotGas;
  float *const hot_metals = to_cgm ? &sat->MetalsCGMgas : &sat->MetalsHotGas;
  if (stripped >= sat->ColdGas) {
    sat->ColdGas = sat->MetalsColdGas = 0.0f;
  } else {
    sat->ColdGas -= stripped;
    sat->MetalsColdGas -= metals;
    if (sat->MetalsColdGas < 0.0f)
      sat->MetalsColdGas = 0.0f;
  }
  *hot_gas += stripped;
  *hot_metals += metals;

  // H2gas and H1gas fitted into the hydrogen of the cold gas left, under every prescription
  mimic_sage_clamp_phases_to_hydrogen(sat, NULL);

  return 0;
}

int sage26rate_ram_pressure_stripping_cleanup(void) {
  VERBOSE_LOG("SAGE ram-pressure stripping module cleaned up");
  return 0;
}
