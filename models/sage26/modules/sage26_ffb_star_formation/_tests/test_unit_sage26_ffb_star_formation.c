/**
 * @file    test_unit_sage26_ffb_star_formation.c
 * @brief   Behavioural tests of sage26_ffb_star_formation
 *
 * Every expectation is derived independently of the module and of the shared helpers it calls:
 * either a literal from inputs chosen so the result is exact, or SAGE26's starformation_ffb
 * written out in this file (sage26_ffb_written_out, with compute_sn_feedback_ffb,
 * update_from_star_formation, update_from_feedback, ionized_gas_fraction, get_metallicity,
 * capped_eta_reheat and sn_energy_coupling), statement by statement with SAGE26's operand order.
 * The written-out transaction never calls the package's code. A test runs the module's process()
 * and compares the forming row and its FoF central with the written-out end state byte for byte
 * (memcmp of the whole galaxy struct, so a field the module must not write, such as the
 * instability state or a transport field, is compared too), and asserts the named behaviour with
 * literals or the observer (sage26_ffb_star_formation.h). Where a test targets a misordering, it
 * also shows that its input discriminates: the written-out transaction run with that misordering
 * (a "variant") gives a different end state.
 *
 * The module's parameter refusals, its placement and the cross-module dispatch guards it applies at
 * EnhancedStarFormationOn 1 are asserted, with diagnostics, by
 * test_unit_sage26_parameter_refusals.c and test_unit_sage_dependency_contracts.c.
 *
 * Behaviour (EnhancedStarFormationOn 1 unless stated):
 * - test_off_writes_nothing: nothing is written at EnhancedStarFormationOn 0, nor on an FFBRegime 0
 *   row at 1
 * - test_initial_boundary_and_refusal: the initial-boundary state writes nothing; an out-of-range
 *   snapshot being evolved to with dT > 0 is refused, naming it. Each row's stored SnapNum (40,
 *   z 2.3) differs from the snapshot being evolved to (41, z 2.2), whose redshift the module reads
 * - test_process_refusals: more than one row, and a substep outside the substep count (no history
 *   bin), are refused, naming what they refuse, with nothing written
 * - test_burst_feedback_order: a burst whose stars plus reheated mass exceed the cold gas, so the
 *   reheated-mass clamp after the commit binds: the supernova masses are formed from the stars
 *   before the commit, the stars committed, sampled and given to the yield are the stars formed
 *   (no balance of stars plus reheated mass), and the clamped reheated mass is the cold gas the
 *   commit left, each checked against SAGE26's arithmetic written out here; H2gas is zeroed and
 *   H1gas is the H I block's under the commits' clamp
 * - test_post_commit_metallicity: on a burst whose reheating leaves cold gas, the feedback uses
 *   the metallicity of the cold gas the star-formation commit left
 * - test_invalid_fire_scaling: Vvir 0 or z < 0 gives no reheating or ejection and writes
 *   MassLoading +0.0f over its seeded value
 * - test_guards_and_tdyn: the NaN/infinity guards, a zero dynamical time and a row with no cold
 *   gas form no stars
 * - test_satellite_routing: a Type 1 row's reheated gas and metals go to its FoF central's pair,
 *   selected by the CENTRAL's Regime
 * - test_energy_and_eta_are_parameters: EnergySN and EtaSN set the module's supernova codes, so
 *   the end state at SAGE26's values and at each doubled value is the written-out one formed from
 *   the same pair
 * - test_reheat_clamp_wiring: the reheated mass is clamped to the remaining cold gas before the
 *   feedback commit
 * - test_history_disk_bins: the stars and their locked metals go into the per-snapshot DISK bins
 *   (SFHMassDisk, MHMetalsDisk) of the snapshot being evolved to (41), not the stored SnapNum's
 *   (40), and no bulge bin changes; the written-out transaction carries the same writes, so every
 *   byte-for-byte comparison above includes them
 * - test_no_central: with no FoF central only H2gas, H1gas and the SFR step history are written;
 *   no per-snapshot bin
 * - test_chain_leaves_trigger: the rest of the by-galaxy chain, initialised through
 *   module_system_init over the run files' configuration, leaves an FFB satellite with an unstable
 *   disk, and its central, as the transaction left them
 * - test_loading_limit: with FFBMaxMassLoading, a burst whose loading is above it reheats the limit
 *   times its stars and ejects what energy that leaves, whether or not the reheated mass empties
 *   the cold gas; a burst whose loading is below or equal to it is byte-identical to one without
 *   the parameter
 * - test_stars_per_gas_consumed: the stars formed per cold gas a burst's substep removes, with and
 *   without the limit, against the closed form the module's README gives
 * - test_limit_outside_burst: the by-galaxy chain on a row outside the burst regime is
 *   byte-identical with FFBMaxMassLoading absent and at 4
 *
 * Every test that initialises the module at EnhancedStarFormationOn 1 configures the complete
 * dispatch the cross-module guards require (sage26_determine_ffb_regime in pre_timestep, the
 * transaction immediately before sage26_calculate_star_formation).
 */

#include "../../../../tests/framework/test_framework.h"
#include "../../../../tests/framework/test_phase_config.h"
#include "core/module_interface.h"
#include "core/module_registry.h"
#include "include/globals.h"
#include "include/proto.h"
#include "include/types.h"
#include "module_system/physical_constants.h"
#include "util/error.h"
#include "util/memory.h"

#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "modules/_tests/sage_test_fixtures.h"
#include "modules/sage26_ffb_star_formation/sage26_ffb_star_formation.h"

extern int sage26_ffb_star_formation_init(void);
extern int sage26_ffb_star_formation_process(struct ModuleContext *ctx, struct Halo *halos,
                                             int ngal);
extern int sage26_ffb_star_formation_cleanup(void);

/* The FFB configuration's values */
#define TEST_HUBBLE_H 0.73
#define TEST_RECYCLE 0.43
#define TEST_EPSILON 2.9
#define TEST_EJECTION 0.3
#define TEST_YIELD 0.025
#define TEST_SF_DISK_FACTOR 3.0

/* A substep: dT 0.5 over 4 substeps (dt 0.125), substep 1, history bin (1 * 10) / 4 = 2 */
#define TEST_DT_SNAP 0.5
#define TEST_NUM_SUBSTEPS 4
#define TEST_SUBSTEP 1
#define TEST_BIN 2

#define SEEDED_MASS_LOADING 123.25f

// ============================================================================
// CONFIGURATION
// ============================================================================

static char module_name[] = "sage26_ffb_star_formation";
static char phase_name[] = "galaxy_physics";
static char ordinary_sf_name[] = "sage26_calculate_star_formation";
static char classifier_name[] = "sage26_determine_ffb_regime";
static struct PhaseModuleConfig substep_entries[2];
static struct PhaseModuleConfig classifier_entries[1];
static struct ModulePhaseConfig substep_phases[1];

static int same_f64(const double a, const double b) { return memcmp(&a, &b, sizeof(a)) == 0; }
static int same_f32(const float a, const float b) { return memcmp(&a, &b, sizeof(a)) == 0; }

static void set_entry(struct PhaseModuleConfig *entry, char *name, const enum ProcessingMode mode) {
  entry->module_name = name;
  entry->processing_mode = mode;
  entry->resolved = NULL;
}

/**
 * @brief The module once by galaxy in a substep phase, followed by sage26_calculate_star_formation
 *        by galaxy, and sage26_determine_ffb_regime in pre_timestep: the dispatch the cross-module
 *        guards require at EnhancedStarFormationOn 1
 */
static void set_pipeline(void) {
  set_entry(&substep_entries[0], module_name, PROCESSING_MODE_BY_GALAXY);
  set_entry(&substep_entries[1], ordinary_sf_name, PROCESSING_MODE_BY_GALAXY);
  substep_phases[0].name = phase_name;
  substep_phases[0].modules = substep_entries;
  substep_phases[0].num_modules = 2;
  MimicConfig.substep_phases = substep_phases;
  MimicConfig.num_substep_phases = 1;
  set_entry(&classifier_entries[0], classifier_name, PROCESSING_MODE_FULL_HALO);
  MimicConfig.pre_timestep = classifier_entries;
  MimicConfig.num_pre_timestep = 1;
}

/** @brief The run's units, Hubble_h and a 64-entry redshift table ZZ[s] = (63 - s) / 10 */
static void set_run(void) {
  MimicConfig.Hubble_h = TEST_HUBBLE_H;
  MimicConfig.G = 43.0071; /* (km/s)^2 Mpc / 1e10 Msun: an instability check would run */
  MimicConfig.UnitLength_in_cm = 3.08568e24;
  MimicConfig.UnitMass_in_g = 1.989e43;
  MimicConfig.UnitVelocity_in_cm_per_s = 1.0e5;
  MimicConfig.UnitTime_in_s = MimicConfig.UnitLength_in_cm / MimicConfig.UnitVelocity_in_cm_per_s;
  MimicConfig.UnitEnergy_in_cgs = MimicConfig.UnitMass_in_g * MimicConfig.UnitLength_in_cm *
                                  MimicConfig.UnitLength_in_cm /
                                  (MimicConfig.UnitTime_in_s * MimicConfig.UnitTime_in_s);
  MimicConfig.Snaplistlen = 64;
  for (int s = 0; s < 64; s++) {
    MimicConfig.ZZ[s] = (63 - s) / 10.0;
  }
}

/** The parameters a test initialises with; NULL leaves a key out */
struct test_params {
  const char *enhanced_on, *efficiency, *cgm_recipe_on, *fire_mode_on, *frac_z_leave;
};

static const struct test_params FFB_PARAMS = {"1", "0.2", "1", "1", "0.0"};

/* SAGE26's EnergySN [erg] and EtaSN, the values the run files carry; the module and the
 * written-out reference both form their codes from the current values */
#define TEST_SAGE26_ENERGY_SN 1.0e51
#define TEST_SAGE26_ETA_SN 5.0e-3
static double test_energy_sn = TEST_SAGE26_ENERGY_SN;
static double test_eta_sn = TEST_SAGE26_ETA_SN;

/* The run file's FFBMaxMassLoading, which the module's configuration and the written-out reference
 * both take; NULL leaves the key out */
static const char *test_max_mass_loading = NULL;

/**
 * @brief Configure the run, the parameters and the complete dispatch, and initialise the module
 * @return The init status
 */
static int init_with(const struct test_params *p) {
  reset_config();
  set_run();
  set_pipeline();
  if (p->enhanced_on != NULL) {
    sage26_test_append_model_parameter("EnhancedStarFormationOn", p->enhanced_on);
  }
  if (p->efficiency != NULL) {
    sage26_test_append_model_parameter("EnhancedSFEfficiency", p->efficiency);
  }
  if (test_max_mass_loading != NULL) {
    sage26_test_append_model_parameter("FFBMaxMassLoading", test_max_mass_loading);
  }
  sage26_test_append_model_parameter("StarFormingDiskFactor", "3.0");
  sage26_test_append_model_parameter("RecycleFraction", "0.43");
  sage26_test_append_model_parameter("CGMrecipeOn", p->cgm_recipe_on);
  sage26_test_append_model_parameter("FIREmodeOn", p->fire_mode_on);
  char value[64];
  snprintf(value, sizeof(value), "%.17g", test_energy_sn);
  sage26_test_append_model_parameter("EnergySN", value);
  snprintf(value, sizeof(value), "%.17g", test_eta_sn);
  sage26_test_append_model_parameter("EtaSN", value);
  sage26_test_append_model_parameter("FeedbackReheatingEpsilon", "2.9");
  sage26_test_append_model_parameter("FeedbackEjectionEfficiency", "0.3");
  sage26_test_append_model_parameter("Yield", "0.025");
  sage26_test_append_model_parameter("FracZleaveDisk", p->frac_z_leave);
  return sage26_ffb_star_formation_init();
}

// ============================================================================
// SAGE26's starformation_ffb, WRITTEN OUT
// ============================================================================

/** @brief The history element (bin 0-9) of SfrDisk (0), SfrDiskColdGas (1), SfrDiskColdGasMetals
 * (2) */
static float *history(struct GalaxyData *g, const int which, const int bin) {
#define SAGE26_TEST_BINS(H)                                                                        \
  switch (bin) {                                                                                   \
  case 0:                                                                                          \
    return &g->H##Bin0;                                                                            \
  case 1:                                                                                          \
    return &g->H##Bin1;                                                                            \
  case 2:                                                                                          \
    return &g->H##Bin2;                                                                            \
  case 3:                                                                                          \
    return &g->H##Bin3;                                                                            \
  case 4:                                                                                          \
    return &g->H##Bin4;                                                                            \
  case 5:                                                                                          \
    return &g->H##Bin5;                                                                            \
  case 6:                                                                                          \
    return &g->H##Bin6;                                                                            \
  case 7:                                                                                          \
    return &g->H##Bin7;                                                                            \
  case 8:                                                                                          \
    return &g->H##Bin8;                                                                            \
  default:                                                                                         \
    return &g->H##Bin9;                                                                            \
  }
  if (which == 0) {
    SAGE26_TEST_BINS(SfrDisk)
  } else if (which == 1) {
    SAGE26_TEST_BINS(SfrDiskColdGas)
  }
  SAGE26_TEST_BINS(SfrDiskColdGasMetals)
#undef SAGE26_TEST_BINS
}

/** SAGE26's get_metallicity, written out */
static double metallicity_of(const double gas, const double metals) {
  double z = 0.0;
  if (gas > 0.0 && metals > 0.0) {
    z = metals / gas;
    if (z >= 1.0) {
      z = 1.0;
    }
  }
  return z;
}

/** SAGE26's ionized_gas_fraction, written out */
static double f_ion_of(const double cold, const double rs, const double h) {
  if (cold <= 0.0 || rs <= 0.0 || h <= 0.0) {
    return 0.0;
  }
  const double mgas = cold * 1.0e10 / h;
  const double rs_pc = rs * 1.0e6 / h;
  const double sigma0 = mgas / (2.0 * M_PI * rs_pc * rs_pc);
  if (sigma0 <= 0.5) {
    return 1.0;
  }
  const double x = log(sigma0 / 0.5);
  double f = (1.0 + x) * 0.5 / sigma0;
  if (f < 0.0) {
    f = 0.0;
  }
  if (f > 1.0) {
    f = 1.0;
  }
  return f;
}

/** SAGE26's clamp_phases_to_hydrogen, which the commits run under every prescription, written
 *  out */
static void cap_hydrogen(struct GalaxyData *g) {
  const float max_h = (g->ColdGas > 0.0f) ? g->ColdGas * 0.74 : 0.0f;
  if (g->H2gas > max_h) {
    g->H2gas = max_h;
  }
  const float max_h1 = max_h - g->H2gas;
  if (g->H1gas > max_h1) {
    g->H1gas = (max_h1 > 0.0f) ? max_h1 : 0.0f;
  }
}

/** Misorderings the written-out transaction can run with, to show an input discriminates */
enum variant {
  VAR_NONE = 0,
  VAR_PRE_COMMIT_Z = 1,    /* the feedback with the metallicity before the commit */
  VAR_BALANCE = 2,         /* the budget balances stars plus reheated mass against the cold gas */
  VAR_BUDGET_AFTER = 4,    /* the stars formed committed first, the budget then balanced against
                              the cold gas left and the yield from its balanced stars */
  VAR_FEEDBACK_TO_ROW = 16 /* the feedback credited to the forming row, not its central */
};

/** The inputs of one written-out call */
struct tx {
  float vvir;
  double z, dt, dT, efficiency, eta_sn, energy_sn, frac_z_leave;
  double max_loading; /* the package's FFBMaxMassLoading, INFINITY without it */
  float central_mvir;
  int bin, cgm_recipe_on;
};

/** SAGE26's compute_sn_feedback_ffb, written out, with the package's limit on the loading
 *  (in->max_loading) after the energy cap; returns the reheated and ejected masses. With
 *  `balance` the stars and reheated mass are instead scaled together when their sum exceeds the
 *  cold gas (the main path's balance), for the variants */
static void budget(const struct tx *in, const float cold_gas, const int balance, double *stars,
                   double *reheated, double *ejected, float *mass_loading) {
  *reheated = 0.0;
  *ejected = 0.0;
  double fire_scaling = 0.0;
  int valid = 0;
  const double vc = in->vvir;
  if (vc > 0.0 && in->z >= 0.0) {
    const double vc_floored = (vc < 1.0) ? 1.0 : vc;
    const double z_term = pow(1.0 + in->z, 1.25);
    const double v_term =
        (vc_floored < 60.0) ? pow(vc_floored / 60.0, -3.2) : 1.0 / (vc_floored / 60.0);
    fire_scaling = z_term * v_term;
    valid = 1;
  }
  if (valid) {
    double eta = TEST_EPSILON * fire_scaling;
    const double eta_max = 2.0 * (in->eta_sn * in->energy_sn) / (vc * vc);
    eta = (eta > eta_max) ? eta_max : eta;
    eta = fmin(eta, in->max_loading);
    *mass_loading = (float)eta;
    *reheated = eta * *stars;
  } else {
    *mass_loading = 0.0f;
  }
  if (balance) {
    if ((*stars + *reheated) > cold_gas && (*stars + *reheated) > 0.0) {
      const double fac = cold_gas / (*stars + *reheated);
      *stars *= fac;
      *reheated *= fac;
    }
  } else if (*stars > cold_gas) {
    *stars = cold_gas;
  }
  if (in->vvir > 0.0 && valid) {
    double coupling = TEST_EJECTION * fire_scaling;
    coupling = (coupling > 2.0) ? 2.0 : coupling;
    const double E_FB = coupling * 0.5 * *stars * (in->eta_sn * in->energy_sn);
    const double E_lift = 0.5 * *reheated * vc * vc;
    *ejected = (E_FB > E_lift) ? (E_FB - E_lift) / (0.5 * vc * vc) : 0.0;
  }
  if (*ejected < 0.0) {
    *ejected = 0.0;
  }
}

/** The written-out transaction's reheated mass passed to update_from_feedback, whether the
 *  reheated-mass clamp bound, and the feedback's metallicity, from its last call */
static double written_out_reheated_commit;
static int written_out_clamp_binds;
static double written_out_feedback_z;

/* The snapshot being evolved to (SAGE26's SnapNum during the transaction), defined below */
static int evolved_to_snapshot;

/**
 * @brief SAGE26's starformation_ffb on g with its FoF central c (c may be g), plus
 *        the package's StarFormationRate diagnostic, run with the given variant
 *
 * SAGE parity: SAGE26's multiply-adds are written with fma(), as SAGE26 computes them.
 */
static void sage26_ffb_written_out(struct GalaxyData *g, struct GalaxyData *c, const struct tx *in,
                                   const int variant) {
  const double reff = TEST_SF_DISK_FACTOR * g->DiskScaleRadius;
  const double tdyn = (reff > 0.0 && in->vvir > 0.0) ? reff / in->vvir : 0.0;
  g->H2gas = 0.0;
  {
    double atomicH = (double)g->ColdGas * 0.74;
    if (atomicH < 0.0) {
      atomicH = 0.0;
    }
    const double f_ion = f_ion_of(g->ColdGas, 1.0 * g->DiskScaleRadius, TEST_HUBBLE_H);
    atomicH *= (1.0 - f_ion);
    g->H1gas = atomicH;
  }
  const double gas_for_sf = g->ColdGas;
  double stars;
  if (isnan(g->ColdGas) || isinf(g->ColdGas) || isnan(in->vvir) || isinf(in->vvir) || isnan(reff) ||
      isinf(reff) || isnan(tdyn) || isinf(tdyn)) {
    stars = 0.0;
  } else if (tdyn > 0.0 && gas_for_sf > 0.0) {
    const double strdot = in->efficiency * gas_for_sf / tdyn;
    if (isnan(strdot) || isinf(strdot) || strdot < 0.0) {
      stars = 0.0;
    } else {
      stars = strdot * in->dt;
      if (stars > g->ColdGas) {
        stars = g->ColdGas;
      }
      if (isnan(stars) || isinf(stars) || stars < 0.0) {
        stars = 0.0;
      }
    }
  } else {
    stars = 0.0;
  }

  *history(g, 0, in->bin) += stars / in->dt;
  *history(g, 1, in->bin) += g->ColdGas;
  *history(g, 2, in->bin) += g->MetalsColdGas;

  /* compute_sn_feedback_ffb before the commit, against the cold gas not yet depleted */
  double commit_stars = stars, reheated = 0.0, ejected = 0.0;
  if (!(variant & VAR_BUDGET_AFTER)) {
    budget(in, g->ColdGas, variant & VAR_BALANCE, &commit_stars, &reheated, &ejected,
           &g->MassLoading);
  }

  const double metallicity = metallicity_of(g->ColdGas, g->MetalsColdGas);
  {
    /* update_from_star_formation */
    const double locked = 1 - TEST_RECYCLE;
    const double metals_fraction = metallicity * locked;
    g->ColdGas = (float)fma(-locked, commit_stars, (double)g->ColdGas);
    g->StellarMass = (float)fma(locked, commit_stars, (double)g->StellarMass);
    g->MetalsColdGas = (float)fma(-metals_fraction, commit_stars, (double)g->MetalsColdGas);
    g->MetalsStellarMass = (float)fma(metals_fraction, commit_stars, (double)g->MetalsStellarMass);
    cap_hydrogen(g);
  }
  {
    /* SaveFullSFH and SaveFullMH: into the DISK bins of SnapNum, the snapshot being evolved to,
     *   SFHMassDisk[snapnum] += (1.0 - RecycleFraction) * stars;
     *   MHMetalsDisk[snapnum] += metallicity * (1.0 - RecycleFraction) * stars + locked_dust;
     * as SAGE26's -O2 build computes them: the mass bin one multiply-add; the metal product fused
     * with locked_dust (0 here), so the rounded product, then added to the bin */
    const int snapnum = evolved_to_snapshot;
    const double locked = 1.0 - TEST_RECYCLE;
    g->SFHMassDisk[snapnum] = (float)fma(locked, commit_stars, (double)g->SFHMassDisk[snapnum]);
    const double metals_in_stars = fma(metallicity * locked, commit_stars, 0.0);
    g->MHMetalsDisk[snapnum] = (float)((double)g->MHMetalsDisk[snapnum] + metals_in_stars);
  }
  g->StarFormationRate += commit_stars / in->dT; /* the package's diagnostic */

  double yield_stars = commit_stars;
  if (variant & VAR_BUDGET_AFTER) {
    budget(in, g->ColdGas, 1, &yield_stars, &reheated, &ejected, &g->MassLoading);
  }
  const double feedback_z =
      (variant & VAR_PRE_COMMIT_Z) ? metallicity : metallicity_of(g->ColdGas, g->MetalsColdGas);
  written_out_feedback_z = feedback_z;
  written_out_clamp_binds = reheated > g->ColdGas;
  if (reheated > g->ColdGas) {
    reheated = g->ColdGas;
  }
  written_out_reheated_commit = reheated;

  /* update_from_feedback */
  struct GalaxyData *dest = (variant & VAR_FEEDBACK_TO_ROW) ? g : c;
  if (reheated > g->ColdGas) {
    reheated = g->ColdGas;
  }
  /* A reheating that takes all the cold gas takes all its metals, at their own metallicity */
  double reheated_z = feedback_z;
  if (reheated > 0.0 && reheated >= g->ColdGas) {
    reheated_z = g->MetalsColdGas / reheated;
    g->ColdGas = 0.0;
    g->MetalsColdGas = 0.0;
  } else {
    g->ColdGas -= reheated;
    g->MetalsColdGas = (float)fma(-feedback_z, reheated, (double)g->MetalsColdGas);
  }
  cap_hydrogen(g);
  const int to_cgm = in->cgm_recipe_on == 1 && dest->Regime == 0;
  float *gas = to_cgm ? &dest->CGMgas : &dest->HotGas;
  float *metals = to_cgm ? &dest->MetalsCGMgas : &dest->MetalsHotGas;
  *gas += reheated;
  *metals = (float)fma(reheated_z, reheated, (double)*metals);
  if (ejected > *gas) {
    ejected = *gas;
  }
  const double z_sel = metallicity_of(*gas, *metals);
  double metals_to_eject = z_sel * ejected;
  if (metals_to_eject > *metals) {
    metals_to_eject = *metals;
  }
  *gas -= ejected;
  *metals -= metals_to_eject;
  dest->EjectedGas += ejected;
  dest->MetalsEjectedGas += metals_to_eject;
  g->SupernovaOutflowRate += reheated;

  /* the yield */
  const double ystars = yield_stars;
  const int yield_cgm = in->cgm_recipe_on == 1 && c->Regime == 0;
  if (g->ColdGas > 1.0e-8) {
    const double frac = in->frac_z_leave * exp(-1.0 * in->central_mvir / 30.0);
    g->MetalsColdGas = (float)fma(TEST_YIELD * (1.0 - frac), ystars, (double)g->MetalsColdGas);
    const double leaving = TEST_YIELD * frac * ystars;
    if (yield_cgm) {
      c->MetalsCGMgas += leaving;
    } else {
      c->MetalsHotGas += leaving;
    }
  } else {
    const double all_metals = TEST_YIELD * ystars;
    if (yield_cgm) {
      c->MetalsCGMgas += all_metals;
    } else {
      c->MetalsHotGas += all_metals;
    }
  }
}

// ============================================================================
// ROWS, CONTEXT AND RUNS
// ============================================================================

/** The snapshot being evolved to, which every context carries; make_row() resets it */
#define DEFAULT_EVOLVED_TO_SNAPSHOT 41
static int evolved_to_snapshot = DEFAULT_EVOLVED_TO_SNAPSHOT;

/**
 * @brief An FFB disk: Type, own Vvir, Mvir, stored SnapNum 40 (z 2.3, which is not read; the
 *        snapshot being evolved to is 41, z 2.2), and seeded reservoirs
 */
static void make_row(struct Halo *halo, struct GalaxyData *gal, const int type, const double vvir) {
  memset(halo, 0, sizeof(*halo));
  memset(gal, 0, sizeof(*gal));
  halo->galaxy = gal;
  halo->Type = type;
  halo->Vvir = vvir;
  halo->Vmax = 30.0f;
  halo->Mvir = 15.5;
  halo->SnapNum = 40;
  evolved_to_snapshot = DEFAULT_EVOLVED_TO_SNAPSHOT;
  halo->dT = TEST_DT_SNAP;
  halo->HaloNr = 7;
  gal->FFBRegime = 1;
  gal->Regime = 1;
  gal->ColdGas = 1.0f;
  gal->MetalsColdGas = 0.0234567f;
  gal->StellarMass = 2.5f;
  gal->MetalsStellarMass = 0.05f;
  gal->HotGas = 6.0f;
  gal->MetalsHotGas = 0.0371f;
  gal->CGMgas = 3.0f;
  gal->MetalsCGMgas = 0.0123f;
  gal->EjectedGas = 1.25f;
  gal->MetalsEjectedGas = 0.0071f;
  gal->DiskScaleRadius = 0.004f;
  gal->H2gas = 0.5f;
  gal->H1gas = 0.125f;
  gal->MassLoading = SEEDED_MASS_LOADING;
  gal->H2DepletionTime_Gyr = 1.5f;
  gal->SupernovaOutflowRate = 0.375f;
  gal->StarFormationRate = 0.25f;
  /* A seeded instability and transport state the transaction must not touch */
  gal->BulgeMass = 0.75f;
  gal->MetalsBulgeMass = 0.015f;
  gal->InstabilityBulgeMass = 0.5f;
  gal->BulgeRadius = 0.002f;
  gal->MergerBulgeRadius = 0.001f;
  gal->InstabilityBulgeRadius = 0.003f;
  gal->UnstableDiskGasFraction = 0.0;
  gal->NewStellarMass = 7.0;
  gal->SupernovaReheatedMass = 8.0;
  gal->SupernovaEjectedMass = 9.0;
  for (int b = 0; b < 10; b++) {
    *history(gal, 0, b) = 0.0625f * (float)b;
    *history(gal, 1, b) = 0.5f;
    *history(gal, 2, b) = 0.01f;
  }
  /* Distinct per-snapshot history bins, so a write to the wrong array or column shows */
  for (int s = 0; s < MIMIC_SNAPSHOT_ARRAY_LENGTH; s++) {
    gal->SFHMassDisk[s] = 0.001f * (float)(s + 1);
    gal->SFHMassBulge[s] = 0.002f * (float)(s + 1);
    gal->MHMetalsDisk[s] = 0.00001f * (float)(s + 1);
    gal->MHMetalsBulge[s] = 0.00002f * (float)(s + 1);
  }
}

/** What the observer saw */
static struct Sage26FfbStarFormationTrace observed;
static int observed_count;

static void record(void *user, const struct Sage26FfbStarFormationTrace *t) {
  (void)user;
  observed = *t;
  observed_count++;
}

/** @brief Run process() on `ngal` rows (the first's central `central`, NULL for none) */
static int run_rows(struct Halo *rows, const int ngal, struct Halo *central, const int num_substeps,
                    const int substep) {
  struct ModuleContext ctx;
  memset(&ctx, 0, sizeof(ctx));
  ctx.params = &MimicConfig;
  ctx.snapshot_number = evolved_to_snapshot;
  ctx.num_substeps = num_substeps;
  ctx.substep_number = substep;
  ctx.central_galaxy = central;
  observed_count = 0;
  memset(&observed, 0x5a, sizeof(observed)); /* no value of an earlier call can survive */
  sage26_ffb_star_formation_set_test_observer(record, NULL);
  const int status = sage26_ffb_star_formation_process(&ctx, rows, ngal);
  sage26_ffb_star_formation_set_test_observer(NULL, NULL);
  return status;
}

/** @brief Run process() on row (its central `central`, NULL for none) at the test substep */
static int run_at(struct Halo *row, struct Halo *central, const int num_substeps,
                  const int substep) {
  return run_rows(row, 1, central, num_substeps, substep);
}

/** @brief As run_rows(), capturing the log (valid until the next capture) in *log */
static int run_rows_logged(struct Halo *rows, const int ngal, struct Halo *central,
                           const int num_substeps, const int substep, const char **log) {
  FILE *capture = tmpfile();
  FILE *old_out = capture != NULL ? set_log_output(capture) : NULL;
  const int status = run_rows(rows, ngal, central, num_substeps, substep);
  *log = "";
  if (capture != NULL) {
    set_log_output(old_out);
    *log = read_captured_log(capture);
    fclose(capture);
  }
  return status;
}

static int run(struct Halo *row, struct Halo *central) {
  return run_at(row, central, TEST_NUM_SUBSTEPS, TEST_SUBSTEP);
}

static int nan_f64(const double v) { return isnan(v); }
static int nan_f32(const float v) { return isnan(v); }

/**
 * @brief Whether the observed budget and feedback-commit locals all hold their "not formed"
 *        sentinels (NAN for values, -1 for flags, sage26_ffb_star_formation.h)
 */
static int unformed_budget_and_commit(const struct Sage26FfbStarFormationTrace *t) {
  const struct MimicSageFfbFeedbackLocals *f = &t->feedback;
  const struct MimicSageFeedbackLocals *c = &t->commit;
  const int budget = nan_f64(f->stars_in) && f->stars_cap_binds == -1 && nan_f64(f->stars_out) &&
                     nan_f64(f->reheated_out) && f->ejection_evaluated == -1 &&
                     nan_f64(f->ejected_pre_floor) && f->ejected_floored == -1 &&
                     nan_f64(f->ejected_out) && nan_f64(f->fire.redshift) &&
                     f->fire.scaling_valid == -1 && nan_f64(f->fire.scaling) &&
                     nan_f64(f->fire.eta) && nan_f64(f->fire.e_fb) && nan_f64(f->fire.e_lift);
  const int commit = nan_f64(c->reheated_mass_clamped) && nan_f64(c->reheated_metallicity) &&
                     nan_f64(c->ejected_mass_capped) && nan_f64(c->metallicity_selected) &&
                     nan_f64(c->metals_to_eject) && nan_f64(c->metals_to_eject_capped) &&
                     nan_f32(c->selected_gas_at_cap) && nan_f32(c->selected_metals_at_cap) &&
                     c->reservoir_cgm == -1 && c->reheat_clamp_binds == -1 &&
                     c->reheat_empties == -1 && c->ejected_cap_binds == -1 &&
                     c->metals_cap_binds == -1 && c->hydrogen_caps.clamp_ran == -1 &&
                     nan_f32(c->hydrogen_caps.max_h) && c->hydrogen_caps.h2_cap_binds == -1 &&
                     c->hydrogen_caps.h1_cap_binds == -1;
  const int others = nan_f64(t->reheated_from_budget) && t->reheat_clamp_binds == -1 &&
                     nan_f64(t->reheated_to_commit) && nan_f64(t->feedback_metallicity) &&
                     t->yield.coldgas_above_threshold == -1 && t->sf_caps.clamp_ran == -1;
  return budget && commit && others;
}

/** @brief The written-out call's inputs for a row with central mass `central_mvir` */
static struct tx tx_for(const struct Halo *row, const double central_mvir, const int cgm,
                        const double frac_z) {
  struct tx in;
  in.vvir = (float)row->Vvir;
  in.z = MimicConfig.ZZ[evolved_to_snapshot];
  in.dT = row->dT;
  in.dt = row->dT / TEST_NUM_SUBSTEPS;
  in.efficiency = 0.2;
  in.eta_sn = test_eta_sn * (MimicConfig.UnitMass_in_g / SOLAR_MASS) / MimicConfig.Hubble_h;
  in.energy_sn = test_energy_sn / MimicConfig.UnitEnergy_in_cgs * MimicConfig.Hubble_h;
  in.frac_z_leave = frac_z;
  in.max_loading = test_max_mass_loading != NULL ? strtod(test_max_mass_loading, NULL) : INFINITY;
  in.central_mvir = (float)central_mvir;
  in.bin = TEST_BIN;
  in.cgm_recipe_on = cgm;
  return in;
}

static int galaxies_equal(const struct GalaxyData *a, const struct GalaxyData *b) {
  return memcmp(a, b, sizeof(*a)) == 0;
}

/**
 * @brief Run the module on a central row (the row its own FoF central) and compare with SAGE26's
 *        written-out transaction; `expected` receives the written-out end state
 */
static int central_matches(struct Halo *row, const int cgm, const double frac_z,
                           struct GalaxyData *expected) {
  *expected = *row->galaxy;
  const struct tx in = tx_for(row, row->Mvir, cgm, frac_z);
  sage26_ffb_written_out(expected, expected, &in, VAR_NONE);
  if (run(row, row) != 0) {
    return 0;
  }
  return galaxies_equal(row->galaxy, expected);
}

/** @brief The written-out end state of a central row under a variant */
static struct GalaxyData variant_of(const struct GalaxyData *input, const struct Halo *row,
                                    const int variant) {
  struct GalaxyData g = *input;
  const struct tx in = tx_for(row, row->Mvir, 1, 0.0);
  sage26_ffb_written_out(&g, &g, &in, variant);
  return g;
}

// ============================================================================
// THE RUN FILES' CHAIN
// ============================================================================

/** The run files' by-galaxy star-formation chain, in their order */
static const char *const CHAIN[] = {"sage26_ffb_star_formation",
                                    "sage26_calculate_star_formation",
                                    "sage26_calculate_supernova_feedback",
                                    "sage26_apply_star_formation_supernova",
                                    "sage26_disk_instability",
                                    "sage26_quasar_mode",
                                    "sage26_starburst_feedback",
                                    "sage26_apply_metal_enrichment"};
#define CHAIN_LENGTH ((int)(sizeof(CHAIN) / sizeof(CHAIN[0])))

/**
 * @brief Configure the run files' pre_timestep classifier and by-galaxy chain with every key the
 *        modules read, at EnhancedStarFormationOn 1, and run module_system_init, capturing the
 *        log; the caller cleans up with chain_cleanup()
 * @return The module_system_init status
 */
static int chain_init(const char **log) {
  reset_config();
  init_memory_system(0);
  ensure_modules_registered();
  set_run();
  test_pre_timestep_add(classifier_name, PROCESSING_MODE_FULL_HALO);
  for (int k = 0; k < CHAIN_LENGTH; k++) {
    test_phase_add(phase_name, CHAIN[k], PROCESSING_MODE_BY_GALAXY);
  }
  MimicConfig.SubSteps = TEST_NUM_SUBSTEPS;
  set_test_model_parameters();
  sage26_test_append_model_parameter("EnhancedStarFormationOn", "1");
  sage26_test_append_model_parameter("EnhancedSFEfficiency", "0.2");
  if (test_max_mass_loading != NULL) {
    sage26_test_append_model_parameter("FFBMaxMassLoading", test_max_mass_loading);
  }
  sage26_test_append_model_parameter("SFprescription", "1");
  sage26_test_append_model_parameter("CGMrecipeOn", "1");
  sage26_test_append_model_parameter("FIREmodeOn", "1");
  add_test_sf_prescription_parameters(SAGE26_TEST_KEYS_SF_MODULE |
                                      SAGE26_TEST_KEYS_STARBURST_MODULE);
  FILE *capture = tmpfile();
  FILE *old_out = capture != NULL ? set_log_output(capture) : NULL;
  const int status = module_system_init();
  if (capture != NULL) {
    set_log_output(old_out);
    *log = read_captured_log(capture);
    fclose(capture);
  } else {
    *log = "";
  }
  return status;
}

static void chain_cleanup(const int init_status) {
  if (init_status == 0) {
    module_system_cleanup();
  }
  test_free_substep_phases();
  test_free_pre_timestep();
  check_memory_leaks();
}

// ============================================================================
// BEHAVIOUR
// ============================================================================

/**
 * @test    test_off_writes_nothing
 * @brief   An FFBRegime 1 row is not written at EnhancedStarFormationOn 0, and an FFBRegime 0 row
 *          is not written at 1: the whole galaxy is unchanged and the observer is not called
 */
int test_off_writes_nothing(void) {
  static const struct test_params off = {"0", "0.2", "1", "1", "0.0"};
  const struct {
    const char *label;
    const struct test_params *params;
    int ffb_regime;
  } rows[] = {{"EnhancedStarFormationOn 0, FFBRegime 1", &off, 1},
              {"EnhancedStarFormationOn 1, FFBRegime 0", &FFB_PARAMS, 0}};
  for (size_t k = 0; k < sizeof(rows) / sizeof(rows[0]); k++) {
    TEST_ASSERT(init_with(rows[k].params) == 0, "init");
    struct Halo row;
    struct GalaxyData gal;
    make_row(&row, &gal, 0, 80.0);
    gal.FFBRegime = rows[k].ffb_regime;
    const struct GalaxyData before = gal;
    TEST_ASSERT(run(&row, &row) == 0, "process succeeds");
    printf("\n  %s: observer called %d times", rows[k].label, observed_count);
    TEST_ASSERT(galaxies_equal(&gal, &before) && observed_count == 0,
                "a row the module does not take is not written");
  }
  return TEST_PASS;
}

int test_initial_boundary_and_refusal(void) {
  TEST_ASSERT(init_with(&FFB_PARAMS) == 0, "init with the FFB configuration");
  struct Halo row;
  struct GalaxyData gal;
  make_row(&row, &gal, 0, 80.0);
  row.SnapNum = -1;
  row.dT = 0.0;
  struct GalaxyData before = gal;
  TEST_ASSERT(run(&row, &row) == 0, "the initial-boundary state returns 0");
  TEST_ASSERT(galaxies_equal(&gal, &before) && observed.path == SAGE26_FFB_PATH_INITIAL_BOUNDARY,
              "the initial-boundary state writes nothing");
  TEST_ASSERT(unformed_budget_and_commit(&observed) && nan_f64(observed.dt) &&
                  nan_f64(observed.stars_formed),
              "the observed trace holds the not-formed sentinels (NAN, -1)");

  make_row(&row, &gal, 0, 80.0);
  evolved_to_snapshot = 64; /* outside ZZ's 64 entries, with dT > 0; the stored SnapNum is 40 */
  before = gal;
  const char *log = "";
  const int status = run_rows_logged(&row, 1, &row, TEST_NUM_SUBSTEPS, TEST_SUBSTEP, &log);
  TEST_ASSERT(status != 0, "an out-of-range snapshot with dT > 0 is refused");
  TEST_ASSERT(strstr(log, "evolved to, 64,") != NULL, "the refusal names the snapshot");
  TEST_ASSERT(galaxies_equal(&gal, &before), "nothing is written before the refusal");
  return TEST_PASS;
}

/**
 * @test    test_process_refusals
 * @brief   Two rows (process_by_galaxy takes one) and a substep outside [0, num_substeps) (no
 *          history bin) are refused, naming what they refuse, with nothing written to either row
 */
int test_process_refusals(void) {
  static const struct {
    const char *label;
    int ngal, substep;
    const char *named;
  } refused[] = {{"two rows", 2, TEST_SUBSTEP, "ngal=1, got 2"},
                 {"substep at the substep count", 1, TEST_NUM_SUBSTEPS, "history bin"},
                 {"negative substep", 1, -1, "history bin"}};
  TEST_ASSERT(init_with(&FFB_PARAMS) == 0, "init with the FFB configuration");
  for (size_t k = 0; k < sizeof(refused) / sizeof(refused[0]); k++) {
    struct Halo rows[2];
    struct GalaxyData gals[2];
    make_row(&rows[0], &gals[0], 0, 80.0);
    make_row(&rows[1], &gals[1], 0, 80.0);
    const struct GalaxyData before[2] = {gals[0], gals[1]};
    const char *log = "";
    const int status = run_rows_logged(rows, refused[k].ngal, &rows[0], TEST_NUM_SUBSTEPS,
                                       refused[k].substep, &log);
    printf("\n  %s: status %d", refused[k].label, status);
    TEST_ASSERT(status != 0, "the module must refuse");
    TEST_ASSERT(strstr(log, refused[k].named) != NULL, "the error must name what it refuses");
    TEST_ASSERT(galaxies_equal(&gals[0], &before[0]) && galaxies_equal(&gals[1], &before[1]),
                "nothing is written before the refusal");
  }
  return TEST_PASS;
}

/**
 * @test    test_burst_feedback_order
 * @brief   A burst whose stars plus reheated mass exceed the cold gas: the supernova masses come
 *          from the stars before the commit, the stars committed, sampled and given to the yield
 *          are the stars formed, and the reheated mass is clamped to the cold gas the commit left
 */
int test_burst_feedback_order(void) {
  TEST_ASSERT(init_with(&FFB_PARAMS) == 0, "init with the FFB configuration");
  struct Halo row;
  struct GalaxyData gal, expected;
  /* Vvir 30 km/s (loading about 114, the coupling capped at 2, so E_FB exceeds E_lift) and a
   * short tdyn = 3 * 0.004 / 30: strdot * dt = 0.2 * 0.7 / 4e-4 * 0.125 > ColdGas 0.7, so the
   * stars are capped at the float 0.7 */
  make_row(&row, &gal, 0, 30.0);
  gal.ColdGas = 0.7f;
  gal.MetalsColdGas = 0.0123f;
  gal.H1gas = 9.0f;
  const double stars = (double)0.7f;
  const struct GalaxyData input = gal;
  TEST_ASSERT(central_matches(&row, 1, 0.0, &expected),
              "the end state equals SAGE26's written-out starformation_ffb byte for byte");
  TEST_ASSERT(observed.stars_cap_binds == 1 && same_f64(observed.stars_formed, stars),
              "the stars are capped at ColdGas = 0.7");

  /* The supernova masses, from the stars before the commit, written out: the FIRE scaling at
   * Vvir 30 (below 60 km/s, the -3.2 slope) and the redshift of the snapshot being evolved to,
   * the loading and its cap, and the coupling and its cap at 2 */
  const struct tx in = tx_for(&row, row.Mvir, 1, 0.0);
  const double vc = 30.0;
  const double esn = in.eta_sn * in.energy_sn;
  const double scaling = pow(1.0 + in.z, 1.25) * pow(vc / 60.0, -3.2);
  const double eta_max = 2.0 * esn / (vc * vc);
  const double eta = (TEST_EPSILON * scaling > eta_max) ? eta_max : TEST_EPSILON * scaling;
  const double coupling = (TEST_EJECTION * scaling > 2.0) ? 2.0 : TEST_EJECTION * scaling;
  TEST_ASSERT(eta < eta_max && coupling == 2.0,
              "the input leaves the loading uncapped and caps the coupling at 2");
  const double e_fb = coupling * 0.5 * stars * esn;
  const double e_lift = 0.5 * (eta * stars) * vc * vc;
  const double ejected = (e_fb > e_lift) ? (e_fb - e_lift) / (0.5 * vc * vc) : 0.0;
  TEST_ASSERT(observed.feedback.stars_cap_binds == 0 &&
                  same_f64(observed.feedback.stars_out, stars),
              "the budget leaves the stars formed (already at the cold gas) unchanged");
  TEST_ASSERT(same_f64(observed.reheated_from_budget, eta * stars) &&
                  observed.reheated_from_budget > stars,
              "the budget's reheated mass is eta times the stars, above the cold gas: no balance");
  TEST_ASSERT(same_f64(observed.ejected_to_commit, ejected) && ejected > 0.0,
              "the ejected mass is formed from the stars and the unclamped reheated mass");

  /* The commit: (1 - R) of the stars formed, at the pre-commit metallicity */
  const double z_before = (double)0.0123f / (double)0.7f;
  const float cold_left = (float)fma(-(1 - TEST_RECYCLE), stars, (double)0.7f);
  TEST_ASSERT(same_f32(gal.StellarMass, (float)fma(1 - TEST_RECYCLE, stars, (double)2.5f)),
              "the committed stellar mass gains (1 - R) * the stars formed");
  TEST_ASSERT(same_f32(*history(&gal, 0, TEST_BIN), (float)(0.125 + stars / 0.125)),
              "the history samples the stars formed over dt: SfrDisk += 0.7 / 0.125");
  TEST_ASSERT(same_f32(*history(&gal, 1, TEST_BIN), 0.5f + 0.7f) &&
                  same_f32(*history(&gal, 2, TEST_BIN), 0.01f + 0.0123f),
              "the history adds the cold gas before any commit to the seeded bin");
  TEST_ASSERT(same_f64(observed.metallicity, z_before),
              "the star-formation commit uses the metallicity before the commit");

  /* The reheated mass clamped to the cold gas the commit left, at its metallicity */
  const float metals_left = (float)fma(-(z_before * (1 - TEST_RECYCLE)), stars, (double)0.0123f);
  TEST_ASSERT(observed.reheat_clamp_binds == 1 &&
                  same_f64(observed.reheated_to_commit, (double)cold_left),
              "the reheated mass is clamped to the cold gas the commit left");
  TEST_ASSERT(same_f64(observed.feedback_metallicity, (double)metals_left / (double)cold_left),
              "the feedback uses the metallicity of the cold gas the commit left");
  TEST_ASSERT(same_f32(gal.ColdGas, 0.0f), "the reheating empties the cold gas");

  /* The yield from the stars committed: the cold gas is below the floor, so the whole yield,
   * Yield * stars, escapes */
  TEST_ASSERT(observed.yield.coldgas_above_threshold == 0 &&
                  same_f64(observed.yield.metals_to_hot, TEST_YIELD * stars),
              "the yield is Yield times the stars committed");

  /* The hydrogen: H2gas is zeroed, H2DepletionTime_Gyr is not written, H1gas is the H I block of
   * the input cold gas, then fitted into the hydrogen of what remains */
  TEST_ASSERT(same_f32(gal.H2gas, 0.0f) && !signbit(gal.H2gas), "H2gas is zeroed");
  TEST_ASSERT(same_f32(gal.H2DepletionTime_Gyr, 1.5f), "H2DepletionTime_Gyr is not written");
  TEST_ASSERT(same_f32(gal.H1gas, 0.0f), "H1gas fits into the hydrogen of no cold gas");
  TEST_ASSERT(observed.sf_caps.clamp_ran == 1 && observed.sf_caps.h1_cap_binds == 1,
              "the commit's clamp binds on H1gas");
  TEST_ASSERT(observed.commit.hydrogen_caps.clamp_ran == 1, "the feedback commit clamps too");

  /* The input discriminates: the balance, and the budget after the commit (the stars formed
   * committed, the budget balanced against the cold gas left, the yield from its balanced stars,
   * the feedback at the metallicity before the commit) */
  struct GalaxyData v = variant_of(&input, &row, VAR_BALANCE);
  TEST_ASSERT(!galaxies_equal(&v, &expected), "a balance of stars plus reheated would differ");
  v = variant_of(&input, &row, VAR_BUDGET_AFTER | VAR_PRE_COMMIT_Z);
  TEST_ASSERT(!galaxies_equal(&v, &expected), "the budget after the commit would differ");
  return TEST_PASS;
}

/**
 * @test    test_energy_and_eta_are_parameters
 * @brief   EnergySN and EtaSN set the module's supernova codes: at SAGE26's values the end state
 *          is bit for bit the written-out one formed from 1.0e51 and 5.0e-3, and another
 *          value moves it to the written-out end state of that value
 *
 * The burst row of test_burst_feedback_order ejects gas, so its end state depends on both codes.
 * Known-good: each of the three parameter sets reproduces the written-out end state formed from
 * the same EnergySN and EtaSN. Known-bad: the end states of the doubled sets differ from the end
 * state at SAGE26's values, so a module that ignored the parameter would fail the second and
 * third matches.
 */
int test_energy_and_eta_are_parameters(void) {
  static const double sets[3][2] = {
      {TEST_SAGE26_ENERGY_SN, TEST_SAGE26_ETA_SN},
      {2.0 * TEST_SAGE26_ENERGY_SN, TEST_SAGE26_ETA_SN},
      {TEST_SAGE26_ENERGY_SN, 2.0 * TEST_SAGE26_ETA_SN},
  };
  struct GalaxyData end_state[3];
  for (int i = 0; i < 3; i++) {
    test_energy_sn = sets[i][0];
    test_eta_sn = sets[i][1];
    TEST_ASSERT(init_with(&FFB_PARAMS) == 0, "init with the FFB configuration");
    struct Halo row;
    struct GalaxyData gal, expected;
    make_row(&row, &gal, 0, 30.0);
    gal.ColdGas = 0.7f;
    gal.MetalsColdGas = 0.0123f;
    gal.H1gas = 9.0f;
    /* ample hot and CGM gas, so the ejection is not capped at the selected reservoir */
    gal.HotGas = 1.0e6f;
    gal.CGMgas = 1.0e6f;
    const int matches = central_matches(&row, 1, 0.0, &expected);
    TEST_ASSERT(matches, "the end state equals the written-out one formed from the parameters");
    end_state[i] = gal;
  }
  test_energy_sn = TEST_SAGE26_ENERGY_SN;
  test_eta_sn = TEST_SAGE26_ETA_SN;
  TEST_ASSERT(!galaxies_equal(&end_state[0], &end_state[1]),
              "a different EnergySN must change the end state");
  TEST_ASSERT(!galaxies_equal(&end_state[0], &end_state[2]),
              "a different EtaSN must change the end state");
  return TEST_PASS;
}

int test_post_commit_metallicity(void) {
  TEST_ASSERT(init_with(&FFB_PARAMS) == 0, "init with the FFB configuration");
  struct Halo row;
  struct GalaxyData gal, expected;
  /* A long dynamical time (DiskScaleRadius 40) and Vvir 100: the burst's reheating leaves cold
   * gas, so the metallicity passed to the feedback commit is the one its metals move at (a
   * reheating that empties the cold gas carries MetalsColdGas / reheated whatever it is passed) */
  make_row(&row, &gal, 0, 100.0);
  gal.DiskScaleRadius = 40.0f;
  gal.ColdGas = 0.7f;
  gal.MetalsColdGas = 0.0151f;
  /* The input discriminates: the feedback with the metallicity before the commit gives a
   * different end state */
  const struct GalaxyData input = gal;
  const struct GalaxyData plain = variant_of(&input, &row, VAR_NONE);
  const struct GalaxyData pre_commit = variant_of(&input, &row, VAR_PRE_COMMIT_Z);
  TEST_ASSERT(!galaxies_equal(&plain, &pre_commit),
              "the metallicity before the commit would change the end state");
  TEST_ASSERT(central_matches(&row, 1, 0.0, &expected),
              "the end state equals SAGE26's, with the metallicity after the commit");
  TEST_ASSERT(same_f64(observed.feedback_metallicity, written_out_feedback_z) &&
                  !same_f64(observed.feedback_metallicity, observed.metallicity),
              "the feedback's metallicity is recomputed from the cold gas the commit left");
  TEST_ASSERT(observed.commit.reheated_mass_clamped > 0.0 && observed.commit.reheat_empties == 0,
              "the feedback commit moves gas with that metallicity and leaves cold gas");
  return TEST_PASS;
}

int test_invalid_fire_scaling(void) {
  TEST_ASSERT(init_with(&FFB_PARAMS) == 0, "init with the FFB configuration");
  for (int k = 0; k < 2; k++) {
    struct Halo row;
    struct GalaxyData gal, expected;
    if (k == 0) {
      make_row(&row, &gal, 0, 0.0); /* Vvir 0 */
    } else {
      make_row(&row, &gal, 0, 80.0);
      evolved_to_snapshot = 10;
      MimicConfig.ZZ[10] = -0.5; /* z < 0 with Vvir > 0 */
    }
    TEST_ASSERT(central_matches(&row, 1, 0.0, &expected),
                "the end state equals SAGE26's written-out transaction");
    TEST_ASSERT(same_f32(gal.MassLoading, 0.0f) && !same_f32(SEEDED_MASS_LOADING, 0.0f),
                "an invalid FIRE scaling writes MassLoading +0.0f over its seeded value");
    TEST_ASSERT(same_f64(observed.reheated_to_commit, 0.0) &&
                    same_f64(observed.ejected_to_commit, 0.0),
                "no reheating and no ejection");
    TEST_ASSERT(same_f32(gal.HotGas, 6.0f) && same_f32(gal.EjectedGas, 1.25f) &&
                    same_f32(gal.SupernovaOutflowRate, 0.375f),
                "the hot and ejected gas and the outflow unchanged");
    MimicConfig.ZZ[10] = (63 - 10) / 10.0;
  }
  return TEST_PASS;
}

int test_guards_and_tdyn(void) {
  TEST_ASSERT(init_with(&FFB_PARAMS) == 0, "init with the FFB configuration");
  struct Halo row;
  struct GalaxyData gal, expected;
  /* NaN ColdGas, infinite Vvir, NaN radius: stars 0 */
  for (int k = 0; k < 3; k++) {
    make_row(&row, &gal, 0, 80.0);
    if (k == 0) {
      gal.ColdGas = NAN;
    } else if (k == 1) {
      row.Vvir = INFINITY;
    } else {
      gal.DiskScaleRadius = NAN;
    }
    TEST_ASSERT(central_matches(&row, 1, 0.0, &expected),
                "a guarded input: the end state equals SAGE26's written-out transaction");
    TEST_ASSERT(observed.nonfinite_guard == 1 && same_f64(observed.stars_formed, 0.0),
                "the NaN/infinity guard forms no stars");
  }
  /* tdyn 0 from a zero radius, a zero Vvir and a negative radius (reff > 0.0 false) */
  const float radii[3] = {0.0f, 0.004f, -0.5f};
  const double velocities[3] = {80.0, 0.0, 80.0};
  for (int k = 0; k < 3; k++) {
    make_row(&row, &gal, 0, velocities[k]);
    gal.DiskScaleRadius = radii[k];
    TEST_ASSERT(central_matches(&row, 1, 0.0, &expected),
                "tdyn 0: the end state equals SAGE26's written-out transaction");
    TEST_ASSERT(same_f64(observed.tdyn, 0.0) && observed.tdyn_gas_positive == 0 &&
                    same_f64(observed.stars_formed, 0.0),
                "tdyn is +0 and no stars form");
  }
  /* A positive tdyn but no cold gas (all consumed): no stars, and the yield's metals all go to the
   * central because the cold gas is below the threshold */
  make_row(&row, &gal, 0, 80.0);
  gal.ColdGas = 0.0f;
  TEST_ASSERT(central_matches(&row, 1, 0.0, &expected),
              "no cold gas: the end state equals SAGE26's written-out transaction");
  TEST_ASSERT(observed.tdyn > 0.0 && observed.tdyn_gas_positive == 0 &&
                  same_f64(observed.stars_formed, 0.0) &&
                  observed.yield.coldgas_above_threshold == 0,
              "tdyn is positive, no gas forms no stars, and the cold gas is below the threshold");
  return TEST_PASS;
}

int test_satellite_routing(void) {
  static const struct {
    const char *cgm;
    int central_regime;
    int to_cgm;
  } runs[3] = {{"1", 0, 1}, {"1", 1, 0}, {"0", 0, 0}};
  for (int k = 0; k < 3; k++) {
    struct test_params p = FFB_PARAMS;
    p.cgm_recipe_on = runs[k].cgm;
    TEST_ASSERT(init_with(&p) == 0, "init");
    struct Halo row, central;
    struct GalaxyData gal, cgal;
    make_row(&row, &gal, 1, 30.0);
    gal.Regime = 1 - runs[k].central_regime;
    make_row(&central, &cgal, 0, 200.0);
    central.Mvir = 80.0;
    cgal.FFBRegime = 0;
    cgal.Regime = runs[k].central_regime;
    /* metals not a fixed fraction: the central's selected pairs are metal-rich, the row metal-poor
     */
    cgal.MetalsHotGas = 0.9f;
    cgal.MetalsCGMgas = 0.6f;
    gal.MetalsColdGas = 0.0017f;
    struct GalaxyData exp_row = gal, exp_central = cgal;
    const struct tx in = tx_for(&row, central.Mvir, runs[k].cgm[0] - '0', 0.0);
    sage26_ffb_written_out(&exp_row, &exp_central, &in, VAR_NONE);
    struct GalaxyData to_row = gal, to_row_central = cgal;
    sage26_ffb_written_out(&to_row, &to_row_central, &in, VAR_FEEDBACK_TO_ROW);
    TEST_ASSERT(!galaxies_equal(&to_row, &exp_row), "the input discriminates the destination");
    const struct GalaxyData row_before = gal;
    TEST_ASSERT(run(&row, &central) == 0, "process succeeds");
    TEST_ASSERT(galaxies_equal(&gal, &exp_row) && galaxies_equal(&cgal, &exp_central),
                "row and central equal SAGE26's written-out transaction byte for byte");
    TEST_ASSERT(same_f32(gal.HotGas, row_before.HotGas) &&
                    same_f32(gal.MetalsHotGas, row_before.MetalsHotGas) &&
                    same_f32(gal.CGMgas, row_before.CGMgas) &&
                    same_f32(gal.MetalsCGMgas, row_before.MetalsCGMgas),
                "the forming row's own hot and CGM pairs are untouched");
    TEST_ASSERT(observed.commit.reservoir_cgm == runs[k].to_cgm &&
                    observed.yield.reservoir_cgm == runs[k].to_cgm,
                "the CENTRAL's Regime selects the feedback's and the yield's pair");
    const float before_gas = runs[k].to_cgm ? 3.0f : 6.0f;
    const float after_gas = runs[k].to_cgm ? cgal.CGMgas : cgal.HotGas;
    TEST_ASSERT(same_f32(after_gas,
                         (float)((double)(float)((double)before_gas + observed.reheated_to_commit) -
                                 observed.commit.ejected_mass_capped)),
                "the selected gas gains the reheated mass and loses the ejection");
  }
  return TEST_PASS;
}

/** @brief A double from its IEEE-754 bit pattern */
static double f64_from_bits(const uint64_t bits) {
  double v;
  memcpy(&v, &bits, sizeof(v));
  return v;
}

int test_reheat_clamp_wiring(void) {
  TEST_ASSERT(init_with(&FFB_PARAMS) == 0, "init with the FFB configuration");
  /* An in-domain state where the reheated-mass clamp binds with positive cold gas. A satellite
   * with its own Vvir 1e-10 at a constructed current-snapshot redshift 1e8 has a loading near
   * 1e16, so the reheated mass lies far above the cold gas the star-formation commit left */
  struct Halo row, central;
  struct GalaxyData gal, cgal;
  make_row(&central, &cgal, 0, 0.0);
  central.Vvir = f32_from_bits(0x434610f4u); /* 198.066223 */
  central.Mvir = f32_from_bits(0x41725c66u); /* 15.1475582 */
  central.SnapNum = 15;
  central.dT = f64_from_bits(0x3f0db75a67b0d059ull);
  cgal.FFBRegime = 0;
  cgal.Regime = 0;
  cgal.CGMgas = f32_from_bits(0x3dddfef8u);
  cgal.MetalsCGMgas = f32_from_bits(0x39b58f05u);
  cgal.EjectedGas = f32_from_bits(0x39fef7ddu);
  cgal.MetalsEjectedGas = f32_from_bits(0x35d08660u);
  make_row(&row, &gal, 1, f32_from_bits(0x2edbe6ffu)); /* Vvir 1.00000001e-10 */
  row.SnapNum = 15;
  evolved_to_snapshot = 16;
  row.dT = f64_from_bits(0x3f0db75a67b0d059ull); /* 5.667919773380608e-05 */
  gal.Regime = 0;
  gal.DiskScaleRadius = f32_from_bits(0x398ca070u);   /* 0.000268224161 */
  gal.ColdGas = f32_from_bits(0x3fa072b0u);           /* 1.25349998 */
  gal.MetalsColdGas = f32_from_bits(0x3943accau);     /* 0.000186610181 */
  gal.StellarMass = f32_from_bits(0x3f5675b9u);       /* 0.837733805 */
  gal.MetalsStellarMass = f32_from_bits(0x3b289430u); /* 0.00257230923 */
  gal.CGMgas = f32_from_bits(0x3fcd161bu);            /* 1.60223711 */
  gal.MetalsCGMgas = f32_from_bits(0x3b3a67e7u);      /* 0.00284432783 */
  gal.H1gas = f32_from_bits(0x3b9c9812u);
  gal.H2gas = f32_from_bits(0x3a83126fu);
  gal.MassLoading = f32_from_bits(0x4120bc7fu);
  MimicConfig.ZZ[16] = 1.0e8; /* the constructed redshift */

  /* SAGE26's transaction written out on the same inputs: 10 substeps, substep 3 (bin 3) */
  struct GalaxyData exp_row = gal, exp_central = cgal;
  struct tx in = tx_for(&row, central.Mvir, 1, 0.0);
  in.dt = row.dT / 10;
  in.bin = 3;
  sage26_ffb_written_out(&exp_row, &exp_central, &in, VAR_NONE);
  TEST_ASSERT(written_out_clamp_binds == 1 && written_out_reheated_commit > 0.0,
              "the input binds the reheated-mass clamp with positive cold gas");

  const int status = run_at(&row, &central, 10, 3);
  MimicConfig.ZZ[16] = (63 - 16) / 10.0;
  TEST_ASSERT(status == 0, "process succeeds");
  TEST_ASSERT(galaxies_equal(&gal, &exp_row) && galaxies_equal(&cgal, &exp_central),
              "row and central equal SAGE26's written-out transaction byte for byte");
  TEST_ASSERT(observed.reheat_clamp_binds == 1 &&
                  observed.reheated_from_budget > observed.reheated_to_commit,
              "the clamp binds and lowers the budget's reheated mass");
  TEST_ASSERT(same_f64(observed.reheated_to_commit, written_out_reheated_commit),
              "wiring: the reheated mass passed to the feedback commit is the remaining "
              "ColdGas");
  return TEST_PASS;
}

/**
 * @test    test_history_disk_bins
 * @brief   The burst's stars go into the per-snapshot DISK bins of the snapshot being evolved to
 *
 * SAGE26's starformation_ffb writes SFHMassDisk and MHMetalsDisk (never the bulge arrays) at
 * SnapNum, the snapshot being evolved to (41 here), after the commit; the row's stored SnapNum
 * (40) is its progenitor's. Expected values from SAGE26's expressions, written out here with
 * literal operands: the stars committed are the stars formed (no renormalisation binds on this
 * row), and the metallicity is the seeded cold gas's before the commit.
 */
int test_history_disk_bins(void) {
  TEST_ASSERT(init_with(&FFB_PARAMS) == 0, "init with the FFB configuration");
  struct Halo row, central;
  struct GalaxyData gal, central_gal;
  make_row(&row, &gal, 0, 80.0);
  make_row(&central, &central_gal, 0, 80.0);
  const struct GalaxyData before = gal;
  TEST_ASSERT(run(&row, &row) == 0, "process succeeds");
  TEST_ASSERT(observed.path == SAGE26_FFB_PATH_COMPLETE, "the transaction completes");
  const int snap = DEFAULT_EVOLVED_TO_SNAPSHOT;
  const double stars = observed.stars_formed;
  TEST_ASSERT(stars > 0.0, "the row forms stars, so the write is visible");
  const double z = (double)before.MetalsColdGas / (double)before.ColdGas;
  const float mass_expected =
      (float)fma(1.0 - TEST_RECYCLE, stars, (double)before.SFHMassDisk[snap]);
  const double metals_product = fma(z * (1.0 - TEST_RECYCLE), stars, 0.0);
  const float metals_expected = (float)((double)before.MHMetalsDisk[snap] + metals_product);
  TEST_ASSERT(same_f32(gal.SFHMassDisk[snap], mass_expected) &&
                  same_f32(gal.MHMetalsDisk[snap], metals_expected),
              "SFHMassDisk and MHMetalsDisk at the snapshot being evolved to take SAGE26's values");
  for (int s = 0; s < MIMIC_SNAPSHOT_ARRAY_LENGTH; s++) {
    if (s != snap) {
      TEST_ASSERT(same_f32(gal.SFHMassDisk[s], before.SFHMassDisk[s]) &&
                      same_f32(gal.MHMetalsDisk[s], before.MHMetalsDisk[s]),
                  "no other disk bin changes (not the stored SnapNum's, 40)");
    }
    TEST_ASSERT(same_f32(gal.SFHMassBulge[s], before.SFHMassBulge[s]) &&
                    same_f32(gal.MHMetalsBulge[s], before.MHMetalsBulge[s]),
                "no bulge bin changes: feedback-free-burst stars are disk stars");
  }
  return TEST_PASS;
}

/**
 * @brief Initialise the module with FFBMaxMassLoading at `limit` (NULL: absent) and run it on a
 *        copy of a satellite and its central
 * @return Whether init and process succeed and row and central equal the written-out transaction
 *         with that limit
 */
static int run_limited(const char *limit, const struct Halo *row_in, const struct Halo *central_in,
                       struct GalaxyData *row_out, struct GalaxyData *central_out) {
  test_max_mass_loading = limit;
  const int init_status = init_with(&FFB_PARAMS);
  struct Halo row = *row_in, central = *central_in;
  *row_out = *row_in->galaxy;
  *central_out = *central_in->galaxy;
  row.galaxy = row_out;
  central.galaxy = central_out;
  struct GalaxyData exp_row = *row_out, exp_central = *central_out;
  const struct tx in = tx_for(&row, central.Mvir, 1, 0.0);
  sage26_ffb_written_out(&exp_row, &exp_central, &in, VAR_NONE);
  const int status = init_status == 0 ? run(&row, &central) : -1;
  test_max_mass_loading = NULL;
  return status == 0 && galaxies_equal(row_out, &exp_row) &&
         galaxies_equal(central_out, &exp_central);
}

/** @brief The loading of a burst at velocity v and the redshift evolved to, before any limit */
static double loading_of(const double v, const struct tx *in) {
  const double v60 = v / 60.0;
  const double scaling = pow(1.0 + in->z, 1.25) * (v60 < 1.0 ? pow(v60, -3.2) : 1.0 / v60);
  return fmin(TEST_EPSILON * scaling, 2.0 * (in->eta_sn * in->energy_sn) / (v * v));
}

/**
 * @test    test_loading_limit
 * @brief   FFBMaxMassLoading limits the loading of a burst above it, everywhere the loading is
 *          used, and leaves a burst below or equal to it byte-identical
 *
 * The rows are a satellite's, with the central's reservoirs and the row's SupernovaOutflowRate
 * seeded away from 0. Each end state is also compared byte for byte with the written-out
 * transaction whose loading is min(eta, limit).
 */
int test_loading_limit(void) {
  struct Halo row, central;
  struct GalaxyData gal, cgal, got, got_central, free_row, free_central;

  /* Above the limit, with cold gas left. Vvir 100 km/s, z 2.2: loading 2.9 * 3.2^1.25 * 0.6 = 7.45.
   * The dynamical time is 3 * 40 / 100 = 1.2, so a substep of 0.125 forms
   * 0.2 * 1 / 1.2 * 0.125 = 1/48 of stars, reheats 4/48 and leaves 1 - (0.57 + 4) / 48 */
  make_row(&row, &gal, 1, 100.0);
  gal.DiskScaleRadius = 40.0f;
  make_row(&central, &cgal, 0, 200.0);
  cgal.FFBRegime = 0;
  TEST_ASSERT(run_limited(NULL, &row, &central, &free_row, &free_central),
              "without the parameter the transaction is SAGE26's");
  const double free_loading = observed.feedback.fire.eta;
  const double free_ejected = observed.ejected_to_commit;
  TEST_ASSERT(free_loading > 7.0 && free_loading < 8.0, "the loading without a limit is near 7.5");
  TEST_ASSERT(run_limited("4", &row, &central, &got, &got_central),
              "above the limit: row and central equal the transaction with the loading 4");
  const double stars = observed.stars_formed;
  TEST_ASSERT(fabs(stars - 1.0 / 48.0) < 1.0e-9, "the burst forms 1/48 of stars");
  TEST_ASSERT(same_f32(got.MassLoading, 4.0f), "MassLoading is the limit");
  TEST_ASSERT(same_f64(observed.reheated_from_budget, 4.0 * stars) &&
                  same_f64(observed.reheated_to_commit, 4.0 * stars),
              "the reheated mass is 4 times the stars");
  TEST_ASSERT(fabs((double)got.SupernovaOutflowRate - (0.375 + 4.0 / 48.0)) < 1.0e-7,
              "the outflow gains the limited reheated mass");
  TEST_ASSERT(fabs((double)got.ColdGas - (1.0 - 4.57 / 48.0)) < 2.0e-7,
              "the cold gas loses 0.57 + 4 times the stars");
  /* The energy the reheating leaves goes to the ejection, so it gains the reheating it loses */
  TEST_ASSERT(fabs(observed.ejected_to_commit - (free_ejected + (free_loading - 4.0) * stars)) <
                  1.0e-12,
              "the ejection is formed from the limited reheated mass");
  TEST_ASSERT(free_ejected > 0.0 && observed.ejected_to_commit < 6.0,
              "both ejections are positive and within the central's hot gas");
  TEST_ASSERT(fabs((double)got_central.HotGas - (6.0 + 4.0 * stars - observed.ejected_to_commit)) <
                      1.0e-6 &&
                  fabs((double)got_central.EjectedGas - (1.25 + observed.ejected_to_commit)) <
                      1.0e-6,
              "the central gains the reheated and loses the ejected mass");
  TEST_ASSERT(same_f32(got.SfrDiskBin2, free_row.SfrDiskBin2) &&
                  same_f32(got.StellarMass, free_row.StellarMass) &&
                  same_f32(got.StarFormationRate, free_row.StarFormationRate),
              "the stars of the substep do not change");
  TEST_ASSERT(got.ColdGas > free_row.ColdGas, "and more cold gas is left");

  /* Above the limit, where even the limited reheating asks for more than the cold gas left: all
   * the gas forms stars, the commit returns 0.43 of it, and the reheating takes that */
  make_row(&row, &gal, 1, 30.0);
  TEST_ASSERT(run_limited("4", &row, &central, &got, &got_central),
              "a long substep: row and central equal the transaction with the loading 4");
  TEST_ASSERT(same_f32(got.MassLoading, 4.0f) &&
                  same_f64(observed.reheated_from_budget, 4.0 * 1.0) &&
                  observed.reheat_clamp_binds == 1 && same_f32(got.ColdGas, 0.0f),
              "the limited reheated mass, 4, is clamped to the cold gas left");

  /* Below the limit: Vvir 250 km/s has a loading near 2.98 */
  make_row(&row, &gal, 1, 250.0);
  gal.DiskScaleRadius = 40.0f;
  TEST_ASSERT(run_limited(NULL, &row, &central, &free_row, &free_central), "250 km/s, no limit");
  TEST_ASSERT(run_limited("4", &row, &central, &got, &got_central), "250 km/s, limit 4");
  TEST_ASSERT(got.MassLoading > 2.9f && got.MassLoading < 3.1f, "the loading is below the limit");
  TEST_ASSERT(galaxies_equal(&got, &free_row) && galaxies_equal(&got_central, &free_central),
              "below the limit row and central are byte-identical to those without it");

  /* Equal to the limit */
  make_row(&row, &gal, 1, 100.0);
  gal.DiskScaleRadius = 40.0f;
  char equal[64];
  const struct tx in = tx_for(&row, central.Mvir, 1, 0.0);
  snprintf(equal, sizeof(equal), "%.17g", loading_of(100.0, &in));
  TEST_ASSERT(run_limited(NULL, &row, &central, &free_row, &free_central), "100 km/s, no limit");
  TEST_ASSERT(run_limited(equal, &row, &central, &got, &got_central), "100 km/s, limit eta");
  TEST_ASSERT(same_f64(observed.feedback.fire.eta, strtod(equal, NULL)),
              "the loading equals the limit");
  TEST_ASSERT(galaxies_equal(&got, &free_row) && galaxies_equal(&got_central, &free_central),
              "at the limit row and central are byte-identical to those without it");
  return TEST_PASS;
}

/**
 * @test    test_stars_per_gas_consumed
 * @brief   The stars a burst's substep forms per unit of cold gas it removes are
 *          max(x, 1 / (1 - RecycleFraction + eta)), x = EnhancedSFEfficiency * dt / tdyn
 *
 * The stars are counted as formed, before RecycleFraction of them returns to the cold gas, so with
 * a loading below RecycleFraction the ratio exceeds 1. While the reheating empties the cold gas the
 * ratio is x, set by the substep's length; once a substep leaves cold gas it is the loading's. The
 * limit moves both the point and the floor. The tolerance is that of the two float stores of
 * ColdGas, from 1.
 */
int test_stars_per_gas_consumed(void) {
  static const double x_values[] = {0.01, 0.05, 0.15, 0.3, 0.8};
  static const struct {
    const char *limit;
    int emptied; /* how many of the substeps leave no cold gas */
  } runs[] = {{NULL, 3}, {"4", 2}, {"0.1", 0}};
  for (size_t r = 0; r < sizeof(runs) / sizeof(runs[0]); r++) {
    int emptied = 0;
    for (size_t k = 0; k < sizeof(x_values) / sizeof(x_values[0]); k++) {
      const double x = x_values[k];
      struct Halo row, central;
      struct GalaxyData gal, cgal, got, got_central;
      make_row(&row, &gal, 1, 100.0);
      gal.DiskScaleRadius = 40.0f; /* tdyn 1.2 */
      row.dT = TEST_NUM_SUBSTEPS * x * 1.2 / 0.2;
      make_row(&central, &cgal, 0, 200.0);
      cgal.FFBRegime = 0;
      TEST_ASSERT(run_limited(runs[r].limit, &row, &central, &got, &got_central),
                  "the transaction runs");
      const struct tx in = tx_for(&row, central.Mvir, 1, 0.0);
      const double eta =
          runs[r].limit != NULL ? strtod(runs[r].limit, NULL) : loading_of(100.0, &in);
      const double removed = 1.0 - (double)got.ColdGas;
      const double ratio = observed.stars_formed / removed;
      const double expected = fmax(x, 1.0 / (1.0 - TEST_RECYCLE + eta));
      printf("\n  loading %.3f, x %.2f: stars / cold gas removed %.5f (expected %.5f)", eta, x,
             ratio, expected);
      TEST_ASSERT(fabs(ratio - expected) < 1.2e-7 / removed * expected, "the closed form");
      TEST_ASSERT(eta > TEST_RECYCLE || ratio > 1.49,
                  "above 1 with a loading below RecycleFraction");
      emptied += same_f32(got.ColdGas, 0.0f);
    }
    TEST_ASSERT(emptied == runs[r].emptied, "the substeps that empty the cold gas");
  }
  return TEST_PASS;
}

int test_no_central(void) {
  TEST_ASSERT(init_with(&FFB_PARAMS) == 0, "init with the FFB configuration");
  struct Halo row;
  struct GalaxyData gal;
  make_row(&row, &gal, 0, 80.0);
  const struct GalaxyData before = gal;
  TEST_ASSERT(run(&row, NULL) == 0, "process succeeds without a FoF central");
  TEST_ASSERT(observed.path == SAGE26_FFB_PATH_NO_CENTRAL, "the no-central path");
  TEST_ASSERT(unformed_budget_and_commit(&observed) && nan_f64(observed.metallicity),
              "the observed budget and commit locals hold the not-formed sentinels (NAN, -1)");
  struct GalaxyData expected = before;
  expected.H2gas = gal.H2gas;
  expected.H1gas = gal.H1gas;
  *history(&expected, 0, TEST_BIN) = *history(&gal, 0, TEST_BIN);
  *history(&expected, 1, TEST_BIN) = *history(&gal, 1, TEST_BIN);
  *history(&expected, 2, TEST_BIN) = *history(&gal, 2, TEST_BIN);
  TEST_ASSERT(galaxies_equal(&gal, &expected) && same_f32(gal.H2gas, 0.0f) &&
                  same_f32(*history(&gal, 1, TEST_BIN), 0.5f + 1.0f),
              "only H2gas, H1gas and the history sample (the cold gas 1.0 added to the seeded "
              "0.5) are written; nothing is committed");
  return TEST_PASS;
}

/* The chain's other modules, called directly after the transaction */
extern int sage26_calculate_star_formation_process(struct ModuleContext *ctx, struct Halo *halos,
                                                   int ngal);
extern int sage26_calculate_supernova_feedback_process(struct ModuleContext *ctx,
                                                       struct Halo *halos, int ngal);
extern int sage26_apply_star_formation_supernova_process(struct ModuleContext *ctx,
                                                         struct Halo *halos, int ngal);
extern int sage26_disk_instability_process(struct ModuleContext *ctx, struct Halo *halos, int ngal);
extern int sage26_quasar_mode_process(struct ModuleContext *ctx, struct Halo *halos, int ngal);
extern int sage26_starburst_feedback_process(struct ModuleContext *ctx, struct Halo *halos,
                                             int ngal);
extern int sage26_apply_metal_enrichment_process(struct ModuleContext *ctx, struct Halo *halos,
                                                 int ngal);

/** SAGE26's check_disk_instability criterion */
static int disk_unstable(const struct GalaxyData *g, const float vmax) {
  const double diskmass = g->ColdGas + (g->StellarMass - g->BulgeMass);
  const double Mcrit = vmax * vmax * (3.0 * g->DiskScaleRadius) / MimicConfig.G;
  return diskmass > 0.0 && Mcrit < diskmass;
}

/**
 * @test    test_chain_leaves_trigger
 * @brief   After the transaction, the rest of the by-galaxy chain writes nothing on an FFB row with
 *          an unstable disk: UnstableDiskGasFraction keeps its reset value 0, and the quasar and
 *          burst entries write nothing
 *
 * SAGE26's FFB dispatch returns from starformation_and_feedback after starformation_ffb, which
 * runs no instability check, so neither grow_black_hole nor the instability burst runs.
 * The modules are initialised by module_system_init over the run files' configuration at
 * EnhancedStarFormationOn 1, then each process() runs on the FFB satellite in the run files'
 * order. The trigger starts at its per-snapshot reset value 0 (init_repeat); a positively seeded
 * trigger would survive the write-free path and is not this case.
 */
int test_chain_leaves_trigger(void) {
  const char *log = "";
  const int status = chain_init(&log);
  TEST_ASSERT(status == 0, "the complete chain initialises at EnhancedStarFormationOn 1");

  struct Halo central, row;
  struct GalaxyData central_gal, gal;
  make_row(&central, &central_gal, 0, 120.0);
  central_gal.FFBRegime = 0;
  make_row(&row, &gal, 1, 80.0);
  /* A short interval (dt 1.25e-5) forms about 0.017 of stars, so the reheating leaves cold gas and
   * the same state on an ordinary row sets a positive trigger (checked at the end) */
  row.dT = 5.0e-5;
  TEST_ASSERT(gal.UnstableDiskGasFraction == 0.0, "the trigger starts at its reset value 0");
  struct ModuleContext ctx;
  memset(&ctx, 0, sizeof(ctx));
  ctx.params = &MimicConfig;
  ctx.snapshot_number = evolved_to_snapshot;
  ctx.num_substeps = TEST_NUM_SUBSTEPS;
  ctx.substep_number = TEST_SUBSTEP;
  ctx.central_galaxy = &central;

  TEST_ASSERT(sage26_ffb_star_formation_process(&ctx, &row, 1) == 0, "the transaction runs");
  struct GalaxyData row_tx, central_tx;
  memcpy(&row_tx, &gal, sizeof(gal));
  memcpy(&central_tx, &central_gal, sizeof(central_gal));
  TEST_ASSERT(row_tx.StellarMass > 2.5f, "the transaction formed stars on the FFB row");
  TEST_ASSERT(disk_unstable(&gal, (float)row.Vmax),
              "the FFB row's disk is unstable by its masses and radii after the transaction");

  int (*const rest[])(struct ModuleContext *, struct Halo *,
                      int) = {sage26_calculate_star_formation_process,
                              sage26_calculate_supernova_feedback_process,
                              sage26_apply_star_formation_supernova_process,
                              sage26_disk_instability_process,
                              sage26_quasar_mode_process,
                              sage26_starburst_feedback_process,
                              sage26_apply_metal_enrichment_process};
  for (size_t k = 0; k < sizeof(rest) / sizeof(rest[0]); k++) {
    struct GalaxyData row_before, central_before;
    memcpy(&row_before, &gal, sizeof(gal));
    memcpy(&central_before, &central_gal, sizeof(central_gal));
    TEST_ASSERT(rest[k](&ctx, &row, 1) == 0, "each chain module's process succeeds");
    printf("\n  %s: row %s, central %s", CHAIN[k + 1],
           memcmp(&gal, &row_before, sizeof(gal)) == 0 ? "unchanged" : "CHANGED",
           memcmp(&central_gal, &central_before, sizeof(central_gal)) == 0 ? "unchanged"
                                                                           : "CHANGED");
    if (k == 4 || k == 5) {
      TEST_ASSERT(memcmp(&gal, &row_before, sizeof(gal)) == 0 &&
                      memcmp(&central_gal, &central_before, sizeof(central_gal)) == 0,
                  "the by-galaxy quasar and burst entries write nothing on the FFB row");
    }
  }
  TEST_ASSERT(gal.UnstableDiskGasFraction == 0.0,
              "UnstableDiskGasFraction keeps its reset value 0 on the FFB row");
  TEST_ASSERT(memcmp(&gal, &row_tx, sizeof(gal)) == 0 &&
                  memcmp(&central_gal, &central_tx, sizeof(central_gal)) == 0,
              "the chain after the transaction leaves the row and its central as it left them");

  /* The input discriminates: the same post-transaction state on an ordinary row is unstable */
  memcpy(&gal, &row_tx, sizeof(gal));
  gal.FFBRegime = 0;
  TEST_ASSERT(sage26_disk_instability_process(&ctx, &row, 1) == 0 &&
                  gal.UnstableDiskGasFraction > 0.0,
              "with FFBRegime 0 the same state sets a positive trigger");

  chain_cleanup(status);
  return TEST_PASS;
}

/**
 * @test    test_limit_outside_burst
 * @brief   The by-galaxy chain on a row outside the burst regime is byte-identical, row and
 *          central, with FFBMaxMassLoading absent and at 4
 *
 * The row's ordinary loading, near 9.6 at 80 km/s, is above the limit, so a limit applied outside a
 * burst would show; the same row in the burst regime does change with it.
 */
int test_limit_outside_burst(void) {
  int (*const chain[])(struct ModuleContext *, struct Halo *,
                       int) = {sage26_ffb_star_formation_process,
                               sage26_calculate_star_formation_process,
                               sage26_calculate_supernova_feedback_process,
                               sage26_apply_star_formation_supernova_process,
                               sage26_disk_instability_process,
                               sage26_quasar_mode_process,
                               sage26_starburst_feedback_process,
                               sage26_apply_metal_enrichment_process};
  for (int regime = 0; regime < 2; regime++) {
    struct GalaxyData end_row[2], end_central[2];
    for (int k = 0; k < 2; k++) {
      const char *log = "";
      test_max_mass_loading = k == 0 ? NULL : "4";
      const int status = chain_init(&log);
      test_max_mass_loading = NULL;
      TEST_ASSERT(status == 0, "the chain initialises with the parameter absent and at 4");
      struct Halo row, central;
      make_row(&central, &end_central[k], 0, 120.0);
      end_central[k].FFBRegime = 0;
      make_row(&row, &end_row[k], 1, 80.0);
      end_row[k].FFBRegime = regime;
      end_row[k].NewStellarMass = 0.0;
      end_row[k].SupernovaReheatedMass = 0.0;
      end_row[k].SupernovaEjectedMass = 0.0;
      row.dT = 5.0e-5;
      struct ModuleContext ctx;
      memset(&ctx, 0, sizeof(ctx));
      ctx.params = &MimicConfig;
      ctx.snapshot_number = evolved_to_snapshot;
      ctx.num_substeps = TEST_NUM_SUBSTEPS;
      ctx.substep_number = TEST_SUBSTEP;
      ctx.central_galaxy = &central;
      for (size_t m = 0; m < sizeof(chain) / sizeof(chain[0]); m++) {
        TEST_ASSERT(chain[m](&ctx, &row, 1) == 0, "each chain module's process succeeds");
      }
      chain_cleanup(status);
    }
    printf("\n  FFBRegime %d: MassLoading %.3f absent, %.3f at 4", regime,
           (double)end_row[0].MassLoading, (double)end_row[1].MassLoading);
    TEST_ASSERT(end_row[0].StellarMass > 2.5f && end_row[0].SupernovaOutflowRate > 0.375f &&
                    end_row[0].MassLoading > 4.0f,
                "the row forms stars and reheats gas at a loading above 4");
    const int same = galaxies_equal(&end_row[0], &end_row[1]) &&
                     galaxies_equal(&end_central[0], &end_central[1]);
    if (regime == 0) {
      TEST_ASSERT(same, "outside a burst row and central are byte-identical with the limit");
    } else {
      TEST_ASSERT(!same && same_f32(end_row[1].MassLoading, 4.0f),
                  "in a burst the same row changes with the limit");
    }
  }
  return TEST_PASS;
}

int main(void) {
  printf("============================================================\n");
  printf("UNIT TEST: sage26_ffb_star_formation\n");
  printf("============================================================\n");

  initialize_error_handling(LOG_LEVEL_WARNING, NULL);

  TEST_RUN(test_off_writes_nothing);
  TEST_RUN(test_initial_boundary_and_refusal);
  TEST_RUN(test_process_refusals);
  TEST_RUN(test_burst_feedback_order);
  TEST_RUN(test_energy_and_eta_are_parameters);
  TEST_RUN(test_post_commit_metallicity);
  TEST_RUN(test_invalid_fire_scaling);
  TEST_RUN(test_guards_and_tdyn);
  TEST_RUN(test_satellite_routing);
  TEST_RUN(test_reheat_clamp_wiring);
  TEST_RUN(test_history_disk_bins);
  TEST_RUN(test_loading_limit);
  TEST_RUN(test_stars_per_gas_consumed);
  TEST_RUN(test_no_central);
  TEST_RUN(test_chain_leaves_trigger);
  TEST_RUN(test_limit_outside_burst);

  TEST_SUMMARY();
  return TEST_RESULT();
}
