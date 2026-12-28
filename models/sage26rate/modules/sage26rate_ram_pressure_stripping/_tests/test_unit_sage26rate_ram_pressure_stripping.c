/**
 * @file    test_unit_sage26rate_ram_pressure_stripping.c
 * @brief   Unit tests for the sage26rate_ram_pressure_stripping module
 *
 * The module runs process_by_galaxy: each call receives one row, and the FoF central comes through
 * ctx->central_galaxy. Most cases call process() directly with a satellite row and a central halo;
 * the ordering case drives the core's by-galaxy pass over a hand-built workspace, and the
 * snapshot-to-snapshot case joins a progenitor into its descendant with the core's inheritance.
 *
 * Every case starts from one reference configuration (G = 43.0071, BoxSize 62.5, the scale factor
 * 0.5 at the snapshot being evolved to, 63, and 1.0 at the satellite's progenitor snapshot, 62):
 *
 *   central:   Rvir 0.5, HotGas 10, CGMgas 2, Pos (10, 20, 30), Vel (100, -50, 20)
 *   satellite: Type 1, SnapNum 62, Pos (10.375, 20.5, 30), Vel (700, 750, 20), ColdGas 1,
 *              MetalsColdGas 0.02, StellarMass 3, BulgeMass 1, DiskScaleRadius 0.004 (float),
 *              RamPressureRadius -1, Regime 1, H2gas 0.3, H1gas 0.4, HotGas 0.5,
 *              MetalsHotGas 0.01, CGMgas 0.25, MetalsCGMgas 0.005
 *
 * Worked by hand from SAGE26's expressions: the comoving separation is (0.375, 0.5, 0), 0.625, so
 * r = 0.625 * 0.5 = 0.3125 (inside Rvir); dv = (600, 800, 0), v^2 = 1e6. The hot gas density is
 * 10 / (4 pi 0.5 0.3125^2) = 16.297466; the CGM's, with r0 = 0.05 and
 * I_M = (10^1.6 - 1) / 1.6 = 24.2567, is 2 / (4 pi 0.05^3 I_M) (0.3125 / 0.05)^-1.4 = 4.035027, so
 * P_ram = 20.332493 * 1e6. The disc's area is 2 pi 0.004^2 = 1.00531e-4, Sigma_gas,0 = 9947.18 and
 * Sigma_*,0 = 19894.4 (disc stars 3 - 1), so P0 = 2 pi G Sigma_gas,0 (Sigma_gas,0 + Sigma_*,0) =
 * 8.02124e10 and x_s = 0.5 ln(P0 / P_ram) = 4.1401066. The disc mass inside x_s is
 * 1 - (1 + x_s) exp(-x_s) = 0.9181636, so 0.0818364 of the cold gas is stripped, with
 * 0.02 * 0.0818364 = 0.00163673 of metals, into the satellite's hot gas; H1gas is then capped at
 * 0.74 * 0.9181635 - 0.3, 0.9181635 being the ColdGas left. The expected values below carry the
 * full digits of that arithmetic as worked with float stores. The tolerance, 1e-6 relative (about
 * eight float roundings of a stored value), admits the rounding of the float H2gas, H1gas and
 * RamPressureRadius stores, the sub-1e-7 difference of double reservoirs from those literals and a
 * compiler's contraction of the double arithmetic; it also admits any
 * changed expression whose effect on the result is below 1e-6, as reading the central's Rvir in
 * double instead of float is in the densities (1.5e-8 relative), so
 * test_central_rvir_narrowed_to_float pins that narrowing where it decides the outcome, at the
 * distance guard.
 *
 * Test cases:
 *   - test_reference_strip: the reference strip's gas, metals, destination, hydrogen and
 *     RamPressureRadius, the central unchanged
 *   - test_strip_against_cgm_or_hot_gas_alone: the central's CGM alone and its hot gas alone each
 *     set the pressure
 *   - test_early_returns: no cold gas, no central hot plus CGM gas, a central Rvir 0 or negative,
 *     a distance 0 or beyond Rvir, no relative velocity, DiskScaleRadius 0, a disc truncated at 0,
 *     a stripping radius beyond the truncation, and a strip that removes nothing (x_s 52.5,
 *     where the disc mass inside it is 1 in double) each leave both galaxies unchanged,
 *     RamPressureRadius included
 *   - test_ratchet: after the reference strip, half the velocity difference strips nothing and
 *     keeps RamPressureRadius; twice it strips the gas between the new radius and the old
 *   - test_fully_stripped_satellite_is_never_stripped_again: P_ram above P0 strips the whole disc
 *     and stores 0; the same satellite given new cold gas is not stripped again
 *   - test_radius_kept_from_one_snapshot_to_the_next: the core's inheritance
 *     (inherit_descendant_halos) joins a satellite stripped at the earlier snapshot into its
 *     descendant with RamPressureRadius bit for bit, and at the descendant's snapshot a pressure
 *     whose stripping radius lies beyond the kept radius strips nothing
 *   - test_destination: the stripped gas and metals join the CGM with CGMrecipeOn 1 and the
 *     satellite's Regime 0, and the hot gas in the three other combinations
 *   - test_hydrogen_clamp: H2gas capped at the hydrogen of the cold gas left (H1gas to 0), H1gas
 *     capped at what H2gas leaves, and both kept when they fit
 *   - test_periodic_distance: a satellite across the box edge, on either side, is stripped as at
 *     the same separation inside the box
 *   - test_scale_factor_of_the_snapshot_evolved_to: the reference strip uses 0.5, the scale factor
 *     of ctx->snapshot_number, not 1.0, that of the satellite's SnapNum; with 1.0 at both the
 *     satellite is beyond Rvir and is not stripped
 *   - test_switch_off_strips_nothing: RamPressureStrippingOn 0 leaves the reference satellite
 *     unchanged
 *   - test_central_reset_and_orphan_untouched: a Type 0 row's RamPressureRadius is reset to -1 (at
 *     either switch value); a Type 2 row with cold gas inside Rvir is left untouched
 *   - test_strip_reads_central_after_its_update: through the core's by-galaxy pass, an earlier
 *     satellite's sage26rate_satellite_stripping credits the central's hot gas (10 to 14) or its
 * CGM (2 to 6) before the reference satellite's turn, and the satellite's strip follows the updated
 * gas
 *   - test_central_rvir_narrowed_to_float: with the central's Rvir 0.1 in double (0.10000000149 as
 *     a float) and the satellite at r = 0.10000000125, between the two, the satellite is stripped,
 *     as SAGE26's comparison with its float Rvir gives
 *   - test_null_and_ngal: ngal != 1 is an error; a NULL galaxy is skipped; a missing context,
 *     central or central galaxy is an error and strips nothing
 */

#include <float.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "../../../../tests/framework/test_framework.h"

#include "include/types.h"
#include "core/galaxy_pool.h"
#include "core/inheritance.h"
#include "core/module_interface.h"
#include "core/module_registry.h"
#include "core/fof_workspace.h"
#include "include/globals.h"
#include "util/memory.h"
#include "util/error.h"

/* Shared sage26rate test fixture boilerplate (counters, config reset, log capture) */
#include "modules/_tests/sage_test_fixtures.h"

extern int sage26rate_ram_pressure_stripping_init(void);
extern int sage26rate_ram_pressure_stripping_process(struct ModuleContext *ctx, struct Halo *halos,
                                                     int ngal);
extern int sage26rate_ram_pressure_stripping_cleanup(void);

#define COUNT(array) (sizeof(array) / sizeof((array)[0]))

#define TEST_SNAPSHOT 63
#define TEST_PROGENITOR_SNAPSHOT 62
#define TEST_DESCENDANT_SNAPSHOT 64
#define TEST_RELATIVE_TOLERANCE 1e-6

/** @brief The galaxy fields the module writes, as a case expects them after the call */
struct expected {
  double cold_gas;
  double metals_cold_gas;
  double hot_gas;
  double metals_hot_gas;
  double cgm_gas;
  double metals_cgm_gas;
  double h2_gas;
  double h1_gas;
  double ram_pressure_radius;
};

/* The reference strip: 0.0818364 of the cold gas and 0.00163673 of metals to the hot gas, H1gas
 * capped at 0.74 ColdGas - H2gas, the truncation at x_s */
static const struct expected REFERENCE = {
    0.918163537979126,    0.01836327090859413, 0.581836462020874,  0.011636728420853615, 0.25,
    0.004999999888241291, 0.30000001192092896, 0.3794410228729248, 4.140106678009033};

/* The reference satellite's fields before any call */
static const struct expected UNSTRIPPED = {1.0,
                                           0.019999999552965164,
                                           0.5,
                                           0.009999999776482582,
                                           0.25,
                                           0.004999999888241291,
                                           0.30000001192092896,
                                           0.4000000059604645,
                                           -1.0};

static void setup_config(void) {
  reset_config();
  MimicConfig.G = 43.0071;
  MimicConfig.BoxSize = 62.5;
  MimicConfig.AA[TEST_SNAPSHOT] = 0.5;
  MimicConfig.AA[TEST_PROGENITOR_SNAPSHOT] = 1.0;
}

/** @brief Initialise the module with its two parameters, beside its disk-radius producer */
static int init_module(const char *ram_pressure_stripping_on, const char *cgm_recipe_on) {
  static char producer_name[] = "sage26rate_set_disk_scale_radius";
  static struct PhaseModuleConfig producer = {.module_name = producer_name,
                                              .processing_mode = PROCESSING_MODE_FULL_HALO};
  MimicConfig.pre_timestep = &producer;
  MimicConfig.num_pre_timestep = 1;
  MimicConfig.NumModelParams = 0;
  sage26rate_test_append_model_parameter("RamPressureStrippingOn", ram_pressure_stripping_on);
  sage26rate_test_append_model_parameter("CGMrecipeOn", cgm_recipe_on);
  return sage26rate_ram_pressure_stripping_init();
}

static struct GalaxyData central_galaxy(void) {
  struct GalaxyData gal;
  memset(&gal, 0, sizeof(gal));
  gal.HotGas = 10.0f;
  gal.CGMgas = 2.0f;
  gal.Regime = 1;
  gal.RamPressureRadius = -1.0f;
  return gal;
}

static struct Halo central_halo(struct GalaxyData *galaxy) {
  struct Halo halo;
  memset(&halo, 0, sizeof(halo));
  halo.Type = 0;
  halo.SnapNum = TEST_PROGENITOR_SNAPSHOT;
  halo.Rvir = 0.5;
  const float pos[3] = {10.0f, 20.0f, 30.0f};
  const float vel[3] = {100.0f, -50.0f, 20.0f};
  for (int k = 0; k < 3; k++) {
    halo.Pos[k] = pos[k];
    halo.Vel[k] = vel[k];
  }
  halo.galaxy = galaxy;
  return halo;
}

static struct GalaxyData satellite_galaxy(void) {
  struct GalaxyData gal;
  memset(&gal, 0, sizeof(gal));
  gal.ColdGas = 1.0f;
  gal.MetalsColdGas = 0.02f;
  gal.StellarMass = 3.0f;
  gal.BulgeMass = 1.0f;
  gal.DiskScaleRadius = 0.004f;
  gal.RamPressureRadius = -1.0f;
  gal.Regime = 1;
  gal.H2gas = 0.3f;
  gal.H1gas = 0.4f;
  gal.HotGas = 0.5f;
  gal.MetalsHotGas = 0.01f;
  gal.CGMgas = 0.25f;
  gal.MetalsCGMgas = 0.005f;
  return gal;
}

static struct Halo satellite_halo(struct GalaxyData *galaxy) {
  struct Halo halo;
  memset(&halo, 0, sizeof(halo));
  halo.Type = 1;
  halo.SnapNum = TEST_PROGENITOR_SNAPSHOT;
  const float pos[3] = {10.375f, 20.5f, 30.0f};
  const float vel[3] = {700.0f, 750.0f, 20.0f};
  for (int k = 0; k < 3; k++) {
    halo.Pos[k] = pos[k];
    halo.Vel[k] = vel[k];
  }
  halo.galaxy = galaxy;
  return halo;
}

static struct ModuleContext context_for(struct Halo *central) {
  struct ModuleContext ctx;
  memset(&ctx, 0, sizeof(ctx));
  ctx.snapshot_number = TEST_SNAPSHOT;
  ctx.num_substeps = 1;
  ctx.params = &MimicConfig;
  ctx.central_index = 0;
  ctx.central_galaxy = central;
  return ctx;
}

/** @brief Whether a field equals its expected value to TEST_RELATIVE_TOLERANCE */
static int close_to(const double value, const double expected) {
  return fabs(value - expected) <= TEST_RELATIVE_TOLERANCE * fabs(expected);
}

/** @brief Assert every written field of `gal` against `e`, naming the case and the field */
static int check_fields(const struct GalaxyData *gal, const struct expected *e, const char *what) {
  const struct {
    const char *name;
    double value;
    double expected;
  } fields[] = {
      {"ColdGas", gal->ColdGas, e->cold_gas},
      {"MetalsColdGas", gal->MetalsColdGas, e->metals_cold_gas},
      {"HotGas", gal->HotGas, e->hot_gas},
      {"MetalsHotGas", gal->MetalsHotGas, e->metals_hot_gas},
      {"CGMgas", gal->CGMgas, e->cgm_gas},
      {"MetalsCGMgas", gal->MetalsCGMgas, e->metals_cgm_gas},
      {"H2gas", gal->H2gas, e->h2_gas},
      {"H1gas", gal->H1gas, e->h1_gas},
      {"RamPressureRadius", gal->RamPressureRadius, e->ram_pressure_radius},
  };
  for (size_t i = 0; i < COUNT(fields); i++) {
    char message[200];
    snprintf(message, sizeof(message), "%s: %s is %.9g, expected %.9g", what, fields[i].name,
             fields[i].value, fields[i].expected);
    TEST_ASSERT(close_to(fields[i].value, fields[i].expected), message);
  }
  return TEST_PASS;
}

/**
 * @test    test_reference_strip
 * @brief   The reference strip, worked in the file header, and the central left as it was
 */
static int test_reference_strip(void) {
  TEST_ASSERT(init_module("1", "0") == 0, "init should succeed");
  struct GalaxyData cen_gal = central_galaxy();
  struct Halo central = central_halo(&cen_gal);
  struct GalaxyData sat_gal = satellite_galaxy();
  struct Halo satellite = satellite_halo(&sat_gal);
  struct ModuleContext ctx = context_for(&central);
  const struct GalaxyData cen_before = cen_gal;

  TEST_ASSERT(sage26rate_ram_pressure_stripping_process(&ctx, &satellite, 1) == 0,
              "process should succeed");
  if (check_fields(&sat_gal, &REFERENCE, "the reference strip") != TEST_PASS) {
    return TEST_FAIL;
  }
  TEST_ASSERT(memcmp(&cen_gal, &cen_before, sizeof(cen_before)) == 0,
              "the central's galaxy should be unchanged");
  TEST_ASSERT(sat_gal.StellarMass == 3.0f && sat_gal.BulgeMass == 1.0f &&
                  sat_gal.DiskScaleRadius == 0.004f,
              "the satellite's stars and scale radius should be unchanged");
  return TEST_PASS;
}

/**
 * @test    test_strip_against_cgm_or_hot_gas_alone
 * @brief   Either reservoir of the central sets the pressure on its own
 *
 * With the central's HotGas 0, P_ram = 4.035027e6 and x_s = 4.9487102, stripping 0.0421915; with
 * its CGMgas 0, P_ram = 1.6297466e7 and x_s = 4.2507119, stripping 0.0748441. H1gas is capped in
 * the second row only (0.74 * 0.9251559 - 0.3 = 0.3846154 < 0.4).
 */
static int test_strip_against_cgm_or_hot_gas_alone(void) {
  static const struct {
    double cen_hot;
    double cen_cgm;
    struct expected e;
    const char *what;
  } rows[] = {
      {0.0f,
       2.0f,
       {0.9578084945678711, 0.019156169146299362, 0.5421915054321289, 0.010843830183148384, 0.25,
        0.004999999888241291, 0.30000001192092896, 0.4000000059604645, 4.9487104415893555},
       "the central's CGM alone"},
      {10.0f,
       0.0f,
       {0.9251559376716614, 0.01850311830639839, 0.5748440623283386, 0.011496881023049355, 0.25,
        0.004999999888241291, 0.30000001192092896, 0.38461536169052124, 4.250711917877197},
       "the central's hot gas alone"},
  };
  TEST_ASSERT(init_module("1", "0") == 0, "init should succeed");
  for (size_t k = 0; k < COUNT(rows); k++) {
    struct GalaxyData cen_gal = central_galaxy();
    cen_gal.HotGas = rows[k].cen_hot;
    cen_gal.CGMgas = rows[k].cen_cgm;
    struct Halo central = central_halo(&cen_gal);
    struct GalaxyData sat_gal = satellite_galaxy();
    struct Halo satellite = satellite_halo(&sat_gal);
    struct ModuleContext ctx = context_for(&central);
    TEST_ASSERT(sage26rate_ram_pressure_stripping_process(&ctx, &satellite, 1) == 0,
                "process should succeed");
    if (check_fields(&sat_gal, &rows[k].e, rows[k].what) != TEST_PASS) {
      return TEST_FAIL;
    }
  }
  return TEST_PASS;
}

/** @brief One early-return case: a change to the reference configuration */
enum early_return_change {
  NO_COLD_GAS,
  NO_CENTRAL_GAS,
  CENTRAL_RVIR_ZERO,
  CENTRAL_RVIR_NEGATIVE,
  DISTANCE_ZERO,
  DISTANCE_BEYOND_RVIR,
  NO_RELATIVE_VELOCITY,
  DISK_SCALE_RADIUS_ZERO,
  TRUNCATED_AT_ZERO,
  STRIPPING_RADIUS_BEYOND_TRUNCATION,
  NOTHING_TO_STRIP,
};

/**
 * @test    test_early_returns
 * @brief   Each early return of SAGE26's routine leaves both galaxies as they were
 *
 * Each row changes the reference configuration once: no cold gas; the central with neither hot
 * nor CGM gas; the central's Rvir 0 or -0.5; the satellite at the central's position (r = 0);
 * the central's Rvir 0.3 below r = 0.3125; the satellite moving with the central (P_ram = 0);
 * DiskScaleRadius 0; RamPressureRadius 0 (m_t = 0); RamPressureRadius 1, below x_s = 4.14 (the
 * ratchet); and a relative velocity of 1e-18 km/s, which gives P_ram 2.03e-35 and x_s = 52.5,
 * where 1 - (1 + x_s) exp(-x_s) is 1 in double and the stripped gas 0: RamPressureRadius stays -1.
 */
static int test_early_returns(void) {
  static const struct {
    enum early_return_change change;
    const char *what;
  } rows[] = {
      {NO_COLD_GAS, "no cold gas"},
      {NO_CENTRAL_GAS, "no central hot plus CGM gas"},
      {CENTRAL_RVIR_ZERO, "the central's Rvir 0"},
      {CENTRAL_RVIR_NEGATIVE, "the central's Rvir negative"},
      {DISTANCE_ZERO, "a distance of 0"},
      {DISTANCE_BEYOND_RVIR, "a distance beyond Rvir"},
      {NO_RELATIVE_VELOCITY, "no relative velocity (no pressure)"},
      {DISK_SCALE_RADIUS_ZERO, "DiskScaleRadius 0"},
      {TRUNCATED_AT_ZERO, "a disc truncated at 0 (m_t = 0)"},
      {STRIPPING_RADIUS_BEYOND_TRUNCATION, "x_s beyond the truncation (the ratchet)"},
      {NOTHING_TO_STRIP, "a strip that removes nothing"},
  };
  TEST_ASSERT(init_module("1", "0") == 0, "init should succeed");
  for (size_t k = 0; k < COUNT(rows); k++) {
    struct GalaxyData cen_gal = central_galaxy();
    struct Halo central = central_halo(&cen_gal);
    struct GalaxyData sat_gal = satellite_galaxy();
    struct Halo satellite = satellite_halo(&sat_gal);
    switch (rows[k].change) {
    case NO_COLD_GAS:
      sat_gal.ColdGas = 0.0f;
      sat_gal.MetalsColdGas = 0.0f;
      break;
    case NO_CENTRAL_GAS:
      cen_gal.HotGas = 0.0f;
      cen_gal.CGMgas = 0.0f;
      break;
    case CENTRAL_RVIR_ZERO:
      central.Rvir = 0.0;
      break;
    case CENTRAL_RVIR_NEGATIVE:
      central.Rvir = -0.5;
      break;
    case DISTANCE_ZERO:
      for (int i = 0; i < 3; i++) {
        satellite.Pos[i] = central.Pos[i];
      }
      break;
    case DISTANCE_BEYOND_RVIR:
      central.Rvir = 0.3;
      break;
    case NO_RELATIVE_VELOCITY:
      for (int i = 0; i < 3; i++) {
        satellite.Vel[i] = central.Vel[i];
      }
      break;
    case DISK_SCALE_RADIUS_ZERO:
      sat_gal.DiskScaleRadius = 0.0f;
      break;
    case TRUNCATED_AT_ZERO:
      sat_gal.RamPressureRadius = 0.0f;
      break;
    case STRIPPING_RADIUS_BEYOND_TRUNCATION:
      sat_gal.RamPressureRadius = 1.0f;
      break;
    case NOTHING_TO_STRIP:
      for (int i = 0; i < 3; i++) {
        central.Vel[i] = 0.0f;
        satellite.Vel[i] = 0.0f;
      }
      satellite.Vel[0] = 1e-18f;
      break;
    }
    struct ModuleContext ctx = context_for(&central);
    const struct GalaxyData cen_before = cen_gal;
    const struct GalaxyData sat_before = sat_gal;
    char message[160];

    TEST_ASSERT(sage26rate_ram_pressure_stripping_process(&ctx, &satellite, 1) == 0,
                "process should succeed");
    snprintf(message, sizeof(message), "%s: the satellite should be unchanged", rows[k].what);
    TEST_ASSERT(memcmp(&sat_gal, &sat_before, sizeof(sat_before)) == 0, message);
    snprintf(message, sizeof(message), "%s: the central should be unchanged", rows[k].what);
    TEST_ASSERT(memcmp(&cen_gal, &cen_before, sizeof(cen_before)) == 0, message);
  }
  return TEST_PASS;
}

/**
 * @test    test_ratchet
 * @brief   A strip removes only the gas between the new stripping radius and the stored one
 *
 * After the reference strip (RamPressureRadius 4.1401067), half the velocity difference, dv =
 * (300, 400, 0), quarters P_ram, so x_s = 4.83 is beyond the truncation: nothing is stripped and
 * the radius is kept. Twice the difference, dv = (1200, 1600, 0), gives P_ram = 8.133e7 against
 * P0 = 8.02124e10 of the truncated disc (its gas fills m(x_t) = 0.9181636 of the profile), so
 * x_s = 3.4469594 and 0.9181635 (1 - m(x_s) / m(x_t)) = 0.0597650 is stripped.
 */
static int test_ratchet(void) {
  static const struct expected TWICE = {
      0.8583984971046448,   0.017167970538139343, 0.6416015028953552,  0.012832028791308403, 0.25,
      0.004999999888241291, 0.30000001192092896,  0.33521485328674316, 3.4469592571258545};
  TEST_ASSERT(init_module("1", "0") == 0, "init should succeed");
  struct GalaxyData cen_gal = central_galaxy();
  struct Halo central = central_halo(&cen_gal);
  struct GalaxyData sat_gal = satellite_galaxy();
  struct Halo satellite = satellite_halo(&sat_gal);
  struct ModuleContext ctx = context_for(&central);

  TEST_ASSERT(sage26rate_ram_pressure_stripping_process(&ctx, &satellite, 1) == 0,
              "the first strip should succeed");
  if (check_fields(&sat_gal, &REFERENCE, "the first strip") != TEST_PASS) {
    return TEST_FAIL;
  }

  satellite.Vel[0] = 400.0f;
  satellite.Vel[1] = 350.0f;
  const struct GalaxyData after_first = sat_gal;
  TEST_ASSERT(sage26rate_ram_pressure_stripping_process(&ctx, &satellite, 1) == 0,
              "the second strip should succeed");
  TEST_ASSERT(memcmp(&sat_gal, &after_first, sizeof(after_first)) == 0,
              "a weaker pressure should strip nothing and keep RamPressureRadius");

  satellite.Vel[0] = 1300.0f;
  satellite.Vel[1] = 1550.0f;
  TEST_ASSERT(sage26rate_ram_pressure_stripping_process(&ctx, &satellite, 1) == 0,
              "the third strip should succeed");
  return check_fields(&sat_gal, &TWICE, "a stronger pressure");
}

/**
 * @test    test_fully_stripped_satellite_is_never_stripped_again
 * @brief   A disc stripped to x_s = 0 keeps RamPressureRadius 0, so new cold gas is not stripped
 *
 * With ColdGas 0.001 (metals 2e-5, H2gas 4e-4, H1gas 3e-4) and no stars, P0 = 2 pi G 9.94718^2 =
 * 26737.5 is below P_ram = 2.03e7, so x_s = 0 and the whole disc, gas and metals, joins the hot
 * gas; H2gas and H1gas go to 0 and RamPressureRadius to 0. Given ColdGas 1 again, m(0) = 0 makes
 * the call return before anything changes.
 */
static int test_fully_stripped_satellite_is_never_stripped_again(void) {
  TEST_ASSERT(init_module("1", "0") == 0, "init should succeed");
  struct GalaxyData cen_gal = central_galaxy();
  struct Halo central = central_halo(&cen_gal);
  struct GalaxyData sat_gal = satellite_galaxy();
  sat_gal.ColdGas = 0.001f;
  sat_gal.MetalsColdGas = 2e-5f;
  sat_gal.StellarMass = 0.0f;
  sat_gal.BulgeMass = 0.0f;
  sat_gal.H2gas = 4e-4f;
  sat_gal.H1gas = 3e-4f;
  struct Halo satellite = satellite_halo(&sat_gal);
  struct ModuleContext ctx = context_for(&central);

  TEST_ASSERT(sage26rate_ram_pressure_stripping_process(&ctx, &satellite, 1) == 0,
              "the full strip should succeed");
  static const struct expected ALL = {
      0.0, 0.0, 0.5009999871253967, 0.01001999992877245, 0.25, 0.004999999888241291, 0.0, 0.0, 0.0};
  if (check_fields(&sat_gal, &ALL, "the full strip") != TEST_PASS) {
    return TEST_FAIL;
  }
  TEST_ASSERT(sat_gal.ColdGas == 0.0f && sat_gal.MetalsColdGas == 0.0f &&
                  sat_gal.RamPressureRadius == 0.0f,
              "the full strip should empty the cold gas exactly and store RamPressureRadius 0");

  sat_gal.ColdGas = 1.0f;
  sat_gal.MetalsColdGas = 0.02f;
  const struct GalaxyData refilled = sat_gal;
  TEST_ASSERT(sage26rate_ram_pressure_stripping_process(&ctx, &satellite, 1) == 0,
              "the second call should succeed");
  TEST_ASSERT(memcmp(&sat_gal, &refilled, sizeof(refilled)) == 0,
              "a satellite stripped to x_s = 0 should not be stripped again");
  return TEST_PASS;
}

/**
 * @test    test_radius_kept_from_one_snapshot_to_the_next
 * @brief   The core's inheritance carries RamPressureRadius from a stripped progenitor into its
 *          descendant, and the carried radius bounds the descendant's strip
 *
 * At the earlier snapshot the reference satellite (Mvir 10) takes the reference strip, which
 * leaves ColdGas 0.9181635 and RamPressureRadius x_t = (float) 4.1401066 = 4.14010668 (bits
 * 0x40847bc1). inherit_descendant_halos joins it, as the main-branch progenitor, into a
 * descendant subhalo that is not its FoF's first halo, so the row stays Type 1 (its virial mass 8
 * is below 10, so its Rvir and Vvir are kept), at the same position and with the velocity
 * (400, 350, 20); the descendant's galaxy is a new copy of the progenitor's, RamPressureRadius
 * included. At the descendant's snapshot (scale factor 0.5, so r = 0.3125 as before) the
 * velocity difference (300, 400, 0) quarters the pressure: P_ram = 20.332493e6 / 4 = 5.0831232e6.
 * The disc truncated at x_t holds its gas in m(x_t) = 1 - (1 + x_t) exp(-x_t) = 0.9181636 of the
 * profile, so Sigma_gas,0 = 0.9181635 / (1.00531e-4 * 0.9181636) = 9947.18, P0 = 8.02124e10 and
 * x_s = 0.5 ln(P0 / P_ram) = 4.8332537, beyond x_t: SAGE26's routine returns at x_s >= x_t and
 * the descendant keeps every field.
 *
 * A radius reset to -1 at the join would leave the disc untruncated (m_t = 1): Sigma_gas,0 =
 * 0.9181635 / 1.00531e-4 = 9133.14, P0 = 7.16391e10 and x_s = 4.7767350, so 1 - m(x_s) =
 * 0.0486601 of the cold gas, 0.0446779, would be stripped, leaving ColdGas 0.8734856 and
 * RamPressureRadius 4.7767348.
 */
static int test_radius_kept_from_one_snapshot_to_the_next(void) {
  TEST_ASSERT(init_module("1", "0") == 0, "init should succeed");
  struct GalaxyData cen_gal = central_galaxy();
  struct Halo central = central_halo(&cen_gal);
  struct GalaxyData prog_gal = satellite_galaxy();
  struct Halo progenitor = satellite_halo(&prog_gal);
  progenitor.Mvir = 10.0;
  progenitor.Rvir = 0.05;
  progenitor.Vvir = 50.0;
  struct ModuleContext ctx = context_for(&central);

  TEST_ASSERT(sage26rate_ram_pressure_stripping_process(&ctx, &progenitor, 1) == 0,
              "the progenitor's strip should succeed");
  if (check_fields(&prog_gal, &REFERENCE, "the progenitor's strip") != TEST_PASS) {
    return TEST_FAIL;
  }

  struct InheritanceDescendant descendant;
  memset(&descendant, 0, sizeof(descendant));
  descendant.halo_nr = 7;
  descendant.current_snap = TEST_DESCENDANT_SNAPSHOT;
  descendant.current_time = 0.9;
  descendant.virial_mass = 8.0;
  descendant.virial_radius = 0.04;
  descendant.virial_velocity = 45.0;
  descendant.is_fof_central = 0;
  descendant.halo_payload.Len = 80;
  const float pos[3] = {10.375f, 20.5f, 30.0f};
  const float vel[3] = {400.0f, 350.0f, 20.0f};
  for (int k = 0; k < 3; k++) {
    descendant.halo_payload.Pos[k] = pos[k];
    descendant.halo_payload.Vel[k] = vel[k];
  }
  const struct InheritanceProgenitorGalaxy source = {&progenitor, 1.0, 1};
  struct GalaxyPool *pool = galaxy_pool_create(2);
  struct Halo workspace[1];
  const int64_t joined = inherit_descendant_halos(pool, workspace, 0, 1, &descendant, &source, 1);
  struct GalaxyData *desc_gal = workspace[0].galaxy;
  if (joined != 1 || workspace[0].Type != 1 || desc_gal == NULL || desc_gal == &prog_gal) {
    galaxy_pool_destroy(pool);
    TEST_ASSERT(0, "the join should keep one Type 1 row with its own copy of the galaxy");
  }
  const struct GalaxyData joined_gal = *desc_gal;

  MimicConfig.AA[TEST_DESCENDANT_SNAPSHOT] = 0.5;
  ctx.snapshot_number = TEST_DESCENDANT_SNAPSHOT;
  const int status = sage26rate_ram_pressure_stripping_process(&ctx, &workspace[0], 1);
  const struct GalaxyData after = *desc_gal;
  MimicConfig.AA[TEST_DESCENDANT_SNAPSHOT] = 0.0;
  galaxy_pool_destroy(pool);
  check_memory_leaks();

  char message[200];
  snprintf(message, sizeof(message),
           "the descendant's RamPressureRadius is %.9g, the progenitor's %.9g: it should be "
           "carried bit for bit",
           (double)joined_gal.RamPressureRadius, (double)prog_gal.RamPressureRadius);
  const int carried =
      memcmp(&joined_gal.RamPressureRadius, &prog_gal.RamPressureRadius, sizeof(float)) == 0;
  TEST_ASSERT(carried, message);
  TEST_ASSERT(status == 0, "the descendant's call should succeed");
  snprintf(message, sizeof(message),
           "the descendant's ColdGas is %.9g and RamPressureRadius %.9g: a pressure whose x_s lies "
           "beyond the kept radius should strip nothing",
           (double)after.ColdGas, (double)after.RamPressureRadius);
  TEST_ASSERT(memcmp(&after, &joined_gal, sizeof(after)) == 0, message);
  return TEST_PASS;
}

/**
 * @test    test_destination
 * @brief   The CGM receives the strip with CGMrecipeOn 1 and the satellite's Regime 0; the hot
 *          gas does otherwise
 *
 * Each row strips the reference 0.0818364 of gas and 0.00163673 of metals; the CGM pair becomes
 * 0.25 + 0.0818364 and 0.005 + 0.00163673 in the CGM row, the hot pair 0.5 + 0.0818364 and
 * 0.01 + 0.00163673 in the three others; the other pair is unchanged.
 */
static int test_destination(void) {
  static const struct expected TO_CGM = {
      0.918163537979126,    0.01836327090859413, 0.5,
      0.009999999776482582, 0.33183643221855164, 0.006636728532612324,
      0.30000001192092896,  0.3794410228729248,  4.140106678009033};
  static const struct {
    const char *cgm_recipe_on;
    int regime;
    const struct expected *e;
    const char *what;
  } rows[] = {
      {"1", 0, &TO_CGM, "CGMrecipeOn 1, Regime 0: the CGM"},
      {"1", 1, &REFERENCE, "CGMrecipeOn 1, Regime 1: the hot gas"},
      {"0", 0, &REFERENCE, "CGMrecipeOn 0, Regime 0: the hot gas"},
      {"0", 1, &REFERENCE, "CGMrecipeOn 0, Regime 1: the hot gas"},
  };
  for (size_t k = 0; k < COUNT(rows); k++) {
    TEST_ASSERT(init_module("1", rows[k].cgm_recipe_on) == 0, "init should succeed");
    struct GalaxyData cen_gal = central_galaxy();
    struct Halo central = central_halo(&cen_gal);
    struct GalaxyData sat_gal = satellite_galaxy();
    sat_gal.Regime = rows[k].regime;
    struct Halo satellite = satellite_halo(&sat_gal);
    struct ModuleContext ctx = context_for(&central);
    TEST_ASSERT(sage26rate_ram_pressure_stripping_process(&ctx, &satellite, 1) == 0,
                "process should succeed");
    if (check_fields(&sat_gal, rows[k].e, rows[k].what) != TEST_PASS) {
      return TEST_FAIL;
    }
  }
  return TEST_PASS;
}

/**
 * @test    test_hydrogen_clamp
 * @brief   H2gas and H1gas are fitted into the hydrogen 0.74 ColdGas of the gas left
 *
 * After the reference strip the hydrogen is 0.74 * 0.9181635 = 0.6794410. H2gas 0.7 is capped
 * there and H1gas 0.02 then has nothing left but what the float H2gas store rounds away; H2gas
 * 0.3 fits and H1gas 0.4 is capped at 0.3794410 (the reference); H2gas 0.1 and H1gas 0.1 both
 * fit.
 */
static int test_hydrogen_clamp(void) {
  static const struct {
    float h2;
    float h1;
    double h2_after;
    double h1_after;
    const char *what;
  } rows[] = {
      {0.7f, 0.02f, 0.6794410347938538, 0.0, "H2gas capped, H1gas to 0"},
      {0.3f, 0.4f, 0.30000001192092896, 0.3794410228729248, "H1gas capped at the remainder"},
      {0.1f, 0.1f, 0.10000000149011612, 0.10000000149011612, "both fit"},
  };
  TEST_ASSERT(init_module("1", "0") == 0, "init should succeed");
  for (size_t k = 0; k < COUNT(rows); k++) {
    struct GalaxyData cen_gal = central_galaxy();
    struct Halo central = central_halo(&cen_gal);
    struct GalaxyData sat_gal = satellite_galaxy();
    sat_gal.H2gas = rows[k].h2;
    sat_gal.H1gas = rows[k].h1;
    struct Halo satellite = satellite_halo(&sat_gal);
    struct ModuleContext ctx = context_for(&central);
    TEST_ASSERT(sage26rate_ram_pressure_stripping_process(&ctx, &satellite, 1) == 0,
                "process should succeed");
    struct expected e = REFERENCE;
    e.h2_gas = rows[k].h2_after;
    e.h1_gas = rows[k].h1_after;
    if (k == 0) {
      // H1gas is left the double bound less the float H2gas: at most one float rounding of H2gas
      const double bound = 0.74 * sat_gal.ColdGas;
      const double left = fmax(0.0, bound - (double)sat_gal.H2gas);
      TEST_ASSERT(left <= FLT_EPSILON * bound, "H1gas should be left only a float rounding");
      e.h1_gas = left;
    }
    if (check_fields(&sat_gal, &e, rows[k].what) != TEST_PASS) {
      return TEST_FAIL;
    }
  }
  return TEST_PASS;
}

/**
 * @test    test_periodic_distance
 * @brief   The separation is wrapped into the box, so a satellite across the edge is stripped as
 *          at the separation inside it
 *
 * With BoxSize 62.5, the central at x = 62.25 and the satellite at x = 0.125 differ by -62.125,
 * wrapped to 0.375; the central at x = 0.125 (and y = 21) and the satellite at x = 62.25 (and
 * y = 20.5) by 62.125 and -0.5, wrapped to -0.375. Both separations are 0.625, as in the
 * reference, so both strips are the reference strip; unwrapped, the satellite would be 31 beyond
 * Rvir and nothing would be stripped.
 */
static int test_periodic_distance(void) {
  static const struct {
    float cen_x;
    float cen_y;
    float sat_x;
    float sat_y;
    const char *what;
  } rows[] = {
      {62.25f, 20.0f, 0.125f, 20.5f, "the satellite across the upper edge"},
      {0.125f, 21.0f, 62.25f, 20.5f, "the satellite across the lower edge"},
  };
  TEST_ASSERT(init_module("1", "0") == 0, "init should succeed");
  for (size_t k = 0; k < COUNT(rows); k++) {
    struct GalaxyData cen_gal = central_galaxy();
    struct Halo central = central_halo(&cen_gal);
    central.Pos[0] = rows[k].cen_x;
    central.Pos[1] = rows[k].cen_y;
    struct GalaxyData sat_gal = satellite_galaxy();
    struct Halo satellite = satellite_halo(&sat_gal);
    satellite.Pos[0] = rows[k].sat_x;
    satellite.Pos[1] = rows[k].sat_y;
    struct ModuleContext ctx = context_for(&central);
    TEST_ASSERT(sage26rate_ram_pressure_stripping_process(&ctx, &satellite, 1) == 0,
                "process should succeed");
    if (check_fields(&sat_gal, &REFERENCE, rows[k].what) != TEST_PASS) {
      return TEST_FAIL;
    }
  }
  return TEST_PASS;
}

/**
 * @test    test_scale_factor_of_the_snapshot_evolved_to
 * @brief   The distance uses the scale factor of ctx->snapshot_number, not of the row's SnapNum
 *
 * The satellite's SnapNum is 62 (scale factor 1.0) and the snapshot evolved to 63 (0.5). With
 * 0.5 the satellite is at r = 0.3125 and the reference strip follows; with the scale factor of
 * its SnapNum it would be at 0.625, beyond Rvir 0.5. Setting 1.0 at snapshot 63 too shows that
 * distance strips nothing.
 */
static int test_scale_factor_of_the_snapshot_evolved_to(void) {
  TEST_ASSERT(init_module("1", "0") == 0, "init should succeed");
  struct GalaxyData cen_gal = central_galaxy();
  struct Halo central = central_halo(&cen_gal);
  struct GalaxyData sat_gal = satellite_galaxy();
  struct Halo satellite = satellite_halo(&sat_gal);
  struct ModuleContext ctx = context_for(&central);
  TEST_ASSERT(satellite.SnapNum != ctx.snapshot_number &&
                  MimicConfig.AA[satellite.SnapNum] != MimicConfig.AA[ctx.snapshot_number],
              "the row's SnapNum and the context's snapshot should name different scale factors");

  TEST_ASSERT(sage26rate_ram_pressure_stripping_process(&ctx, &satellite, 1) == 0,
              "process should succeed");
  if (check_fields(&sat_gal, &REFERENCE, "the scale factor of snapshot 63") != TEST_PASS) {
    return TEST_FAIL;
  }

  MimicConfig.AA[TEST_SNAPSHOT] = MimicConfig.AA[TEST_PROGENITOR_SNAPSHOT];
  sat_gal = satellite_galaxy();
  const struct GalaxyData before = sat_gal;
  const int status = sage26rate_ram_pressure_stripping_process(&ctx, &satellite, 1);
  MimicConfig.AA[TEST_SNAPSHOT] = 0.5;
  TEST_ASSERT(status == 0, "process should succeed");
  TEST_ASSERT(memcmp(&sat_gal, &before, sizeof(before)) == 0,
              "at the progenitor's scale factor the satellite is beyond Rvir and not stripped");
  return TEST_PASS;
}

/**
 * @test    test_switch_off_strips_nothing
 * @brief   RamPressureStrippingOn 0 leaves the reference satellite and the central unchanged
 */
static int test_switch_off_strips_nothing(void) {
  TEST_ASSERT(init_module("0", "1") == 0, "init should succeed");
  struct GalaxyData cen_gal = central_galaxy();
  struct Halo central = central_halo(&cen_gal);
  struct GalaxyData sat_gal = satellite_galaxy();
  sat_gal.Regime = 0;
  struct Halo satellite = satellite_halo(&sat_gal);
  struct ModuleContext ctx = context_for(&central);
  const struct GalaxyData sat_before = sat_gal;
  const struct GalaxyData cen_before = cen_gal;

  TEST_ASSERT(sage26rate_ram_pressure_stripping_process(&ctx, &satellite, 1) == 0,
              "process should succeed");
  TEST_ASSERT(memcmp(&sat_gal, &sat_before, sizeof(sat_before)) == 0,
              "the switch at 0 should strip nothing");
  TEST_ASSERT(memcmp(&cen_gal, &cen_before, sizeof(cen_before)) == 0,
              "the switch at 0 should leave the central unchanged");
  return check_fields(&sat_gal, &UNSTRIPPED, "the switch at 0");
}

/**
 * @test    test_central_reset_and_orphan_untouched
 * @brief   A Type 0 row's RamPressureRadius becomes -1 and nothing else changes; a Type 2 row
 *          with cold gas inside Rvir is not stripped
 */
static int test_central_reset_and_orphan_untouched(void) {
  static const char *const SWITCH_VALUES[] = {"1", "0"};
  for (size_t k = 0; k < COUNT(SWITCH_VALUES); k++) {
    char message[160];
    TEST_ASSERT(init_module(SWITCH_VALUES[k], "0") == 0, "init should succeed");
    struct GalaxyData cen_gal = central_galaxy();
    struct Halo central = central_halo(&cen_gal);
    struct ModuleContext ctx = context_for(&central);

    struct GalaxyData former = satellite_galaxy();
    former.RamPressureRadius = 2.5f;
    struct Halo former_row = satellite_halo(&former);
    former_row.Type = 0;
    struct GalaxyData expected_former = former;
    expected_former.RamPressureRadius = -1.0f;
    TEST_ASSERT(sage26rate_ram_pressure_stripping_process(&ctx, &former_row, 1) == 0,
                "process should succeed");
    snprintf(message, sizeof(message),
             "RamPressureStrippingOn %s: a Type 0 row should only have RamPressureRadius reset "
             "to -1",
             SWITCH_VALUES[k]);
    TEST_ASSERT(memcmp(&former, &expected_former, sizeof(former)) == 0, message);

    struct GalaxyData orphan = satellite_galaxy();
    struct Halo orphan_row = satellite_halo(&orphan);
    orphan_row.Type = 2;
    const struct GalaxyData orphan_before = orphan;
    TEST_ASSERT(sage26rate_ram_pressure_stripping_process(&ctx, &orphan_row, 1) == 0,
                "process should succeed");
    snprintf(message, sizeof(message),
             "RamPressureStrippingOn %s: a Type 2 row should be left untouched", SWITCH_VALUES[k]);
    TEST_ASSERT(memcmp(&orphan, &orphan_before, sizeof(orphan)) == 0, message);
  }
  return TEST_PASS;
}

/**
 * @test    test_strip_reads_central_after_its_update
 * @brief   In the core's by-galaxy pass the central is updated before a later satellite's turn,
 *          and that satellite's strip reads the updated hot and CGM gas
 *
 * The workspace holds the central (row 0, RamPressureRadius 2.5), satellite A (row 1: Mvir 10,
 * HaloBaryonFraction 0.1, HotGas 5, no cold gas, dT 1, Rvir 2^-7, Vvir 1) and the reference
 * satellite B (row 2, Mvir 1000, so no baryon excess), and galaxy_physics runs
 * sage26rate_ram_pressure_stripping then sage26rate_satellite_stripping, by galaxy, for one
 * substep. At A's turn sage26rate_satellite_stripping gives the central A's whole excess, 5 - 0.1 *
 * 10 = 4 (1 - exp(-128) is 1): with CGMrecipeOn 0 the central's hot gas goes from 10 to 14, with
 * CGMrecipeOn 1 and the central's Regime 0 its CGM from 2 to 6. At B's turn the strip reads
 * those: with HotGas 14, rho_hot = 22.816453, P_ram = 2.6851479e7, x_s = 4.0010562 and 0.0915008
 * is stripped to B's hot gas; with CGMgas 6 (B in Regime 0), rho_cgm = 12.105080,
 * P_ram = 2.8402546e7, x_s = 3.9729773 and 0.0935781 is stripped to B's CGM. Against the central's
 * gas at the start of the substep B would lose the reference 0.0818364. The central's
 * RamPressureRadius is reset to -1 at its own turn.
 */
static int test_strip_reads_central_after_its_update(void) {
  static const struct {
    const char *cgm_recipe_on;
    int central_regime;
    int satellite_regime;
    double central_hot;
    double central_cgm;
    struct expected e;
    const char *what;
  } rows[] = {
      {"0",
       1,
       1,
       14.0,
       2.0,
       {0.9084991812705994, 0.018169982358813286, 0.5915008187294006, 0.01183001697063446, 0.25,
        0.004999999888241291, 0.30000001192092896, 0.37228935956954956, 4.00105619430542},
       "CGMrecipeOn 0: the central's hot gas 14"},
      {"1",
       0,
       0,
       10.0,
       6.0,
       {0.9064218401908875, 0.01812843605875969, 0.5, 0.009999999776482582, 0.34357813000679016,
        0.006871562451124191, 0.30000001192092896, 0.37075215578079224, 3.97297739982605},
       "CGMrecipeOn 1: the central's CGM 6"},
  };

  for (size_t k = 0; k < COUNT(rows); k++) {
    char message[200];
    setup_config();
    sage26rate_test_append_model_parameter("RamPressureStrippingOn", "1");
    sage26rate_test_append_model_parameter("CGMrecipeOn", rows[k].cgm_recipe_on);
    sage26rate_test_append_model_parameter("GlobalBaryonFraction", "0.1");
    sage26rate_test_append_model_parameter("DarkSAGEMode", "0");
    sage26rate_test_append_model_parameter("BulgeSizeOn", "0");
    test_pre_timestep_add("sage26rate_set_disk_scale_radius", PROCESSING_MODE_FULL_HALO);
    test_phase_add("galaxy_physics", "sage26rate_ram_pressure_stripping",
                   PROCESSING_MODE_BY_GALAXY);
    test_phase_add("galaxy_physics", "sage26rate_satellite_stripping", PROCESSING_MODE_BY_GALAXY);
    if (module_system_init() != 0) {
      test_free_pre_timestep();
      test_free_substep_phases();
      TEST_ASSERT(0, "the two-module pipeline should initialise");
    }

    struct GalaxyData galaxies[3];
    struct Halo rows_ws[3];
    galaxies[0] = central_galaxy();
    galaxies[0].Regime = rows[k].central_regime;
    galaxies[0].RamPressureRadius = 2.5f;
    rows_ws[0] = central_halo(&galaxies[0]);

    galaxies[1] = satellite_galaxy();
    galaxies[1].ColdGas = 0.0f;
    galaxies[1].MetalsColdGas = 0.0f;
    galaxies[1].H2gas = 0.0f;
    galaxies[1].H1gas = 0.0f;
    galaxies[1].HotGas = 5.0f;
    galaxies[1].MetalsHotGas = 0.0f;
    galaxies[1].CGMgas = 0.0f;
    galaxies[1].MetalsCGMgas = 0.0f;
    galaxies[1].StellarMass = 0.0f;
    galaxies[1].BulgeMass = 0.0f;
    galaxies[1].HaloBaryonFraction = 0.1;
    galaxies[1].Regime = 1;
    rows_ws[1] = satellite_halo(&galaxies[1]);
    rows_ws[1].Mvir = 10.0;
    rows_ws[1].Rvir = 0.0078125;
    rows_ws[1].Vvir = 1.0;
    rows_ws[1].dT = 1.0;

    galaxies[2] = satellite_galaxy();
    galaxies[2].Regime = rows[k].satellite_regime;
    galaxies[2].HaloBaryonFraction = 0.1;
    rows_ws[2] = satellite_halo(&galaxies[2]);
    rows_ws[2].Mvir = 1000.0;
    rows_ws[2].Rvir = 0.0078125;
    rows_ws[2].Vvir = 1.0;
    rows_ws[2].dT = 1.0;

    struct FoFWorkspace ws;
    memset(&ws, 0, sizeof(ws));
    ws.halos = rows_ws;
    ws.count = 3;
    ws.capacity = 3;
    ws.base_count = 3;
    struct ModuleContext ctx = context_for(&rows_ws[0]);
    ctx.time_interval = 1.0;
    ctx.substep_dt = 1.0;

    execute_module_pipeline(&ctx, &ws);
    module_system_cleanup();
    check_memory_leaks();

    snprintf(message, sizeof(message), "%s: the central's hot gas is %.9g and CGM %.9g",
             rows[k].what, (double)galaxies[0].HotGas, (double)galaxies[0].CGMgas);
    TEST_ASSERT(galaxies[0].HotGas == rows[k].central_hot &&
                    galaxies[0].CGMgas == rows[k].central_cgm,
                message);
    snprintf(message, sizeof(message), "%s: the central's RamPressureRadius should be reset",
             rows[k].what);
    TEST_ASSERT(galaxies[0].RamPressureRadius == -1.0f, message);
    if (check_fields(&galaxies[2], &rows[k].e, rows[k].what) != TEST_PASS) {
      return TEST_FAIL;
    }
    snprintf(message, sizeof(message), "%s: the strip should differ from the reference's",
             rows[k].what);
    TEST_ASSERT(!close_to(galaxies[2].ColdGas, REFERENCE.cold_gas), message);
  }
  setup_config();
  return TEST_PASS;
}

/**
 * @test    test_central_rvir_narrowed_to_float
 * @brief   The central's Rvir is read as the float SAGE26 holds, so the distance guard compares r
 *          with the float, not the double
 *
 * The central's halo Rvir is 0.1 in double, 0.100000001490116 as a float. The satellite sits at a
 * comoving 0.125 from it (x 10.125 against 10), and the scale factor of the snapshot evolved to is
 * 0.80000001, so r = 0.10000000125: above the double Rvir, not above the float one, so SAGE26's
 * r > Rvir is false and the satellite is stripped (in double it would return unstripped). With
 * the float Rvir, rho_hot = 10 / (4 pi 0.100000001490116 r^2) = 795.77468; r0 = 0.0100000001490116,
 * r / r0 = 9.99999998 and rho0 = 2 / (4 pi r0^3 24.2567) = 6561.28, so rho_cgm = 261.20918; with
 * v^2 = 1e6, P_ram = 1.0569839e9 and x_s = 0.5 ln(8.02124e10 / P_ram) = 2.1646293. The disc keeps
 * 1 - (1 + x_s) exp(-x_s) = 0.6367244 of its gas: 0.3632756 and 0.0072655 of metals go to the hot
 * gas, and H1gas is capped at 0.74 * 0.6367244 - 0.3 = 0.1711760.
 */
static int test_central_rvir_narrowed_to_float(void) {
  static const struct expected NARROWED = {
      0.6367243528366089,   0.012734486721456051, 0.8632756471633911, 0.01726551167666912, 0.25,
      0.004999999888241291, 0.30000001192092896,  0.171176016330719,  2.1646292209625244};
  TEST_ASSERT(init_module("1", "0") == 0, "init should succeed");
  struct GalaxyData cen_gal = central_galaxy();
  struct Halo central = central_halo(&cen_gal);
  central.Rvir = 0.1;
  struct GalaxyData sat_gal = satellite_galaxy();
  struct Halo satellite = satellite_halo(&sat_gal);
  satellite.Pos[0] = 10.125f;
  satellite.Pos[1] = 20.0f;
  struct ModuleContext ctx = context_for(&central);

  const double r = 0.125 * 0.80000001;
  TEST_ASSERT(r > central.Rvir && r <= (double)(float)central.Rvir,
              "r should lie above the double Rvir and at or below the float Rvir");

  MimicConfig.AA[TEST_SNAPSHOT] = 0.80000001;
  const int status = sage26rate_ram_pressure_stripping_process(&ctx, &satellite, 1);
  MimicConfig.AA[TEST_SNAPSHOT] = 0.5;
  TEST_ASSERT(status == 0, "process should succeed");
  return check_fields(&sat_gal, &NARROWED, "r between the double and the float Rvir");
}

/**
 * @test    test_null_and_ngal
 * @brief   ngal other than 1 is an error; a missing galaxy is skipped; a missing context, central
 *          or central galaxy is an error, and the satellite is unchanged
 */
static int test_null_and_ngal(void) {
  TEST_ASSERT(init_module("1", "0") == 0, "init should succeed");
  struct GalaxyData cen_gal = central_galaxy();
  struct Halo central = central_halo(&cen_gal);
  struct GalaxyData sat_gal = satellite_galaxy();
  struct Halo satellite = satellite_halo(&sat_gal);
  struct ModuleContext ctx = context_for(&central);
  const struct GalaxyData before = sat_gal;

  FILE *capture = tmpfile();
  TEST_ASSERT(capture != NULL, "the log capture file should open");
  FILE *old_out = set_log_output(capture);
  const int two = sage26rate_ram_pressure_stripping_process(&ctx, &satellite, 2);
  struct Halo no_galaxy = satellite;
  no_galaxy.galaxy = NULL;
  const int skipped = sage26rate_ram_pressure_stripping_process(&ctx, &no_galaxy, 1);
  const int null_ctx = sage26rate_ram_pressure_stripping_process(NULL, &satellite, 1);
  struct ModuleContext no_central = ctx;
  no_central.central_galaxy = NULL;
  const int null_central = sage26rate_ram_pressure_stripping_process(&no_central, &satellite, 1);
  struct Halo galaxyless_central = central;
  galaxyless_central.galaxy = NULL;
  struct ModuleContext empty_central = context_for(&galaxyless_central);
  const int empty = sage26rate_ram_pressure_stripping_process(&empty_central, &satellite, 1);
  set_log_output(old_out);
  fclose(capture);
  TEST_ASSERT(two != 0, "ngal = 2 should be an error");
  TEST_ASSERT(skipped == 0, "a row without a galaxy should be skipped");
  TEST_ASSERT(null_ctx == -1, "a NULL context should be an error");
  TEST_ASSERT(null_central == -1, "a NULL central should be an error");
  TEST_ASSERT(empty == -1, "a central without a galaxy should be an error");
  TEST_ASSERT(memcmp(&sat_gal, &before, sizeof(before)) == 0,
              "none of these calls should change the satellite");
  return TEST_PASS;
}

int main(void) {
  initialize_error_handling(LOG_LEVEL_WARNING, NULL);
  init_memory_system(0);
  ensure_modules_registered();
  setup_config();

  TEST_RUN(test_reference_strip);
  TEST_RUN(test_strip_against_cgm_or_hot_gas_alone);
  TEST_RUN(test_early_returns);
  TEST_RUN(test_ratchet);
  TEST_RUN(test_fully_stripped_satellite_is_never_stripped_again);
  TEST_RUN(test_radius_kept_from_one_snapshot_to_the_next);
  TEST_RUN(test_destination);
  TEST_RUN(test_hydrogen_clamp);
  TEST_RUN(test_periodic_distance);
  TEST_RUN(test_scale_factor_of_the_snapshot_evolved_to);
  TEST_RUN(test_switch_off_strips_nothing);
  TEST_RUN(test_central_reset_and_orphan_untouched);
  TEST_RUN(test_central_rvir_narrowed_to_float);
  TEST_RUN(test_null_and_ngal);

  /* Initialises the module system with its own pipeline, so it runs last */
  TEST_RUN(test_strip_reads_central_after_its_update);

  sage26rate_ram_pressure_stripping_cleanup();
  TEST_SUMMARY();
  return TEST_RESULT();
}
