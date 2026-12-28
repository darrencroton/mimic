/**
 * @file    test_unit_sage26rate_disk_instability.c
 * @brief   Comprehensive unit tests for sage26rate_disk_instability module
 *
 * Validates: module initialisation, the disk stability criterion and the transfer it drives,
 * the guards, and SAGE26's uncapped transfer with BulgeMass clamped to StellarMass
 *
 * - Disk stability criterion (Mo, Mao & White 1998): Mcrit = Vmax^2 (factor * radius) / G capped
 *   at the disk mass
 * - Stellar mass transfer to the bulge with metallicity preservation, and the unstable gas
 *   fraction handed to the downstream modules
 * - Edge cases (zero or negative disk mass, zero Vmax, zero radius), SAGE26's uncapped transfer
 *   and its clamp of BulgeMass to StellarMass (double results derived in exact arithmetic)
 *
 * Test cases:
 *   - test_module_initialization: module_system_init accepts the module's placement
 *   - test_process_by_galaxy_mode: ngal != 1 and a missing run configuration are refused
 *   - test_stable_disk_no_transfer: a table of disks that are stable or empty, each left
 *     bytewise unchanged
 *   - test_unstable_disk_transfer: a table of unstable disks, each asserting the stars moved,
 *     their metals, the instability-bulge mass and the unstable gas fraction
 *   - test_full_disk_transfer_bits: exact double results of a full-disk transfer: no cap, a sum
 *     one double above StellarMass clamped to it, MetalsBulgeMass not clamped
 *   - test_unstable_disk_moves_history: the transfer moves the fraction
 *     unstable_stars / (StellarMass - BulgeMass), taken before BulgeMass grows, of every
 *     per-snapshot disk bin (mass and metals) into the bulge bin
 *   - test_ffb_row_bypassed: a row whose FFBRegime is 1 leaves itself and its FoF central
 *     bytewise unchanged on an unstable disk (no transfer, UnstableDiskGasFraction keeps 0); the
 *     same row with FFBRegime 0 gets SAGE26's check_disk_instability trigger, written inline
 */

#include "../../../../tests/framework/test_framework.h"
#include "core/module_registry.h"
#include "../../../../tests/framework/test_phase_config.h"
#include "core/module_interface.h"
#include "include/types.h"
#include "include/proto.h"
#include "include/globals.h"
#include "util/error.h"
#include "util/memory.h"

#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include <float.h>

/* Shared sage26rate test fixture boilerplate (counters, config reset, module registration) */
#include "modules/_tests/sage_test_fixtures.h"

/* Module functions (extern declarations for direct testing) */
extern int sage26rate_disk_instability_init(void);
extern int sage26rate_disk_instability_process(struct ModuleContext *ctx, struct Halo *halos,
                                               int ngal);
extern int sage26rate_disk_instability_cleanup(void);

/* Test fixture: Setup test parameters */
static void setup_test_parameters(double disk_factor) {
  int idx = 0;
  snprintf(MimicConfig.ModelParams[idx].param_name, MAX_STRING_LEN, "StarFormingDiskFactor");
  snprintf(MimicConfig.ModelParams[idx++].value, MAX_STRING_LEN, "%.6f", disk_factor);
  MimicConfig.NumModelParams = idx;
}

/* Test fixture: Initialize module for physics tests */
static void setup_module_for_physics_test(double disk_factor) {
  reset_config();
  init_memory_system(0);
  ensure_modules_registered();

  /* Set up cosmology configuration */
  MimicConfig.Omega = 0.25;
  MimicConfig.OmegaLambda = 0.75;
  MimicConfig.Hubble_h = 0.73;
  MimicConfig.G = 43007.1; /* G in code units: (km/s)² Mpc / (1e10 Msun/h) */

  /* Configure sage26rate_disk_instability module in galaxy_physics */
  test_phase_add("galaxy_physics", "sage26rate_disk_instability", PROCESSING_MODE_BY_GALAXY);
  MimicConfig.SubSteps = 1;

  /* Set test parameters */
  setup_test_parameters(disk_factor);

  /* Initialize module system */
  int result = module_system_init();
  if (result != 0) {
    ERROR_LOG("Module system initialization failed in test fixture");
  }
}

/* Test fixture: Create test halo with specified properties */
static struct Halo create_test_halo(float vmax, double cold_gas, double stellar_mass,
                                    double bulge_mass, float disk_radius) {
  struct Halo halo;
  memset(&halo, 0, sizeof(halo));

  halo.Type = 0; /* Central galaxy */
  halo.Vmax = vmax;
  halo.HaloNr = 42;

  /* Allocate galaxy */
  halo.galaxy = mymalloc_cat(sizeof(struct GalaxyData), MEM_UTILITY);
  memset(halo.galaxy, 0, sizeof(struct GalaxyData));

  halo.galaxy->ColdGas = cold_gas;
  halo.galaxy->StellarMass = stellar_mass;
  halo.galaxy->BulgeMass = bulge_mass;
  halo.galaxy->DiskScaleRadius = disk_radius;
  halo.galaxy->MetalsStellarMass = stellar_mass * 0.02f; /* 2% metallicity */
  halo.galaxy->MetalsBulgeMass = bulge_mass * 0.02f;
  halo.galaxy->UnstableDiskGasFraction = 0.0f;

  return halo;
}

/**
 * @test    test_module_initialization
 * @brief   Test module initialization and cleanup lifecycle
 *
 * Expected: Module init and cleanup succeed without errors or leaks
 * Validates: Module lifecycle management
 */
int test_module_initialization(void) {
  /* ===== SETUP ===== */
  reset_config();
  init_memory_system(0);
  ensure_modules_registered();

  /* Set up minimal cosmology configuration */
  MimicConfig.Omega = 0.25;
  MimicConfig.OmegaLambda = 0.75;
  MimicConfig.Hubble_h = 0.73;
  MimicConfig.G = 43007.1;

  /* Configure sage26rate_disk_instability module */
  test_phase_add("galaxy_physics", "sage26rate_disk_instability", PROCESSING_MODE_BY_GALAXY);
  MimicConfig.SubSteps = 1;

  setup_test_parameters(3.0);

  /* ===== EXECUTE ===== */
  int result = module_system_init();

  /* ===== VALIDATE ===== */
  TEST_ASSERT(result == 0, "Module system initialization should succeed");

  /* ===== CLEANUP ===== */
  module_system_cleanup();
  check_memory_leaks();

  return TEST_PASS;
}

/**
 * @test    test_process_by_galaxy_mode
 * @brief   Test that module enforces process_by_galaxy mode (ngal=1)
 *
 * Expected: Module returns error if ngal != 1
 * Validates: Processing mode validation
 */
int test_process_by_galaxy_mode(void) {
  /* ===== SETUP ===== */
  setup_module_for_physics_test(3.0);

  /* Create multiple test halos */
  struct Halo halos[3];
  for (int i = 0; i < 3; i++) {
    halos[i] = create_test_halo(200.0, 5.0, 10.0, 2.0, 0.03);
  }

  struct ModuleContext ctx;
  memset(&ctx, 0, sizeof(ctx));
  ctx.params = &MimicConfig;
  ctx.central_galaxy = &halos[0];

  /* ===== EXECUTE ===== */
  int result = sage26rate_disk_instability_process(&ctx, halos, 3); /* ngal=3, should fail */

  /* ===== VALIDATE ===== */
  TEST_ASSERT(result != 0, "Module should fail with ngal != 1");

  /* A missing run configuration (G, Hubble_h) is refused, and nothing is transferred */
  struct GalaxyData before;
  memcpy(&before, halos[0].galaxy, sizeof(before));
  TEST_ASSERT(sage26rate_disk_instability_process(NULL, halos, 1) != 0,
              "a NULL context is refused");
  struct ModuleContext no_params;
  memset(&no_params, 0, sizeof(no_params));
  TEST_ASSERT(sage26rate_disk_instability_process(&no_params, halos, 1) != 0,
              "a context without params is refused");
  TEST_ASSERT(memcmp(halos[0].galaxy, &before, sizeof(before)) == 0,
              "a refused call leaves the galaxy unchanged");

  /* ===== CLEANUP ===== */
  for (int i = 0; i < 3; i++) {
    free_test_halo(&halos[i]);
  }
  module_system_cleanup();
  check_memory_leaks();

  return TEST_PASS;
}

/** @brief Fails the case naming the table row and the quantity that missed */
#define ROW_ASSERT(cond, row, what)                                                                \
  do {                                                                                             \
    char row_msg[160];                                                                             \
    snprintf(row_msg, sizeof(row_msg), "row '%s': %s", (row)->name, (what));                       \
    TEST_ASSERT(cond, row_msg);                                                                    \
  } while (0)

/** @brief A central with one disk and, for the unstable table, what the module must make of it */
struct disk_row {
  const char *name;
  double disk_factor; /**< StarFormingDiskFactor */
  float vmax;
  double cold_gas;
  double stellar_mass;
  double bulge_mass;
  float disk_radius;
  double stars;        /**< expected stars moved to the bulge */
  double gas_fraction; /**< expected UnstableDiskGasFraction */
};

/**
 * @test    test_stable_disk_no_transfer
 * @brief   A disk whose critical mass reaches its mass, or that has no mass, is left untouched
 *
 * Expected: every field of the galaxy is unchanged (no stars move, no metals move,
 *           UnstableDiskGasFraction stays 0)
 * Validates: the stability criterion Mcrit = Vmax^2 (factor * radius) / G capped at the disk mass
 *            (Mo, Mao & White 1998), and the disk-mass guard
 * Physics: diskmass = ColdGas + (StellarMass - BulgeMass); at G = 43007.1 the first two rows have
 *          Mcrit 17.09 and 13.01 against a disk of 13, the others a disk of 0 and of -1
 */
int test_stable_disk_no_transfer(void) {
  static const struct disk_row rows[] = {
      {"mcrit_above_disk", 3.0, 700.0f, 5.0f, 10.0f, 2.0f, 0.5f, 0.0, 0.0},
      {"mcrit_just_above_disk", 3.0, 500.0f, 5.0f, 10.0f, 2.0f, 0.746029828f, 0.0, 0.0},
      {"zero_disk_mass", 3.0, 200.0f, 0.0f, 10.0f, 10.0f, 0.03f, 0.0, 0.0},
      {"negative_disk_mass", 3.0, 200.0f, 1.0f, 8.0f, 10.0f, 0.03f, 0.0, 0.0},
  };
  for (size_t k = 0; k < sizeof(rows) / sizeof(rows[0]); k++) {
    const struct disk_row *r = &rows[k];
    setup_module_for_physics_test(r->disk_factor);
    struct Halo test_halo =
        create_test_halo(r->vmax, r->cold_gas, r->stellar_mass, r->bulge_mass, r->disk_radius);
    struct GalaxyData before;
    memcpy(&before, test_halo.galaxy, sizeof(before));

    struct ModuleContext ctx;
    memset(&ctx, 0, sizeof(ctx));
    ctx.params = &MimicConfig;
    ctx.central_galaxy = &test_halo;

    ROW_ASSERT(sage26rate_disk_instability_process(&ctx, &test_halo, 1) == 0, r,
               "process succeeds");
    ROW_ASSERT(memcmp(test_halo.galaxy, &before, sizeof(before)) == 0, r,
               "a stable or empty disk leaves every field unchanged");

    free_test_halo(&test_halo);
    module_system_cleanup();
  }
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test    test_unstable_disk_transfer
 * @brief   The stars an unstable disk moves to the bulge, their metals, the instability-bulge
 *          mass and the unstable gas fraction handed on
 *
 * Expected: with diskmass = ColdGas + (StellarMass - BulgeMass), gas fraction f = ColdGas /
 *           diskmass and Mcrit = Vmax^2 (factor * radius) / G (G = 43007.1) capped at diskmass:
 *           stars moved = (1 - f)(diskmass - Mcrit), UnstableDiskGasFraction = f (diskmass -
 *           Mcrit) / ColdGas when positive, and the bulge metals gain the disk's metallicity
 *           times the stars moved. The literals are those formulas, hand-evaluated.
 * Validates: the transfer, the gas branch, Mcrit 0 (Vmax 0 or radius 0 moves the whole disk), the
 *            dependence on StarFormingDiskFactor, and a disk just on the unstable side of the cap
 */
int test_unstable_disk_transfer(void) {
  static const struct disk_row rows[] = {
      /* diskmass 13, Mcrit 0.0837071 */
      {"stars_and_gas", 3.0, 200.0f, 5.0f, 10.0f, 2.0f, 0.03f, 7.948487934, 0.9935609918},
      /* a gas-only disk (StellarMass = BulgeMass): no stars move, the gas fraction is
       * 1 - Mcrit / ColdGas */
      {"gas_only", 3.0, 200.0f, 10.0f, 2.0f, 2.0f, 0.03f, 0.0, 0.9916292893},
      /* a stars-only disk: the stars move and there is no gas to hand on */
      {"stars_only", 3.0, 200.0f, 0.0f, 10.0f, 2.0f, 0.03f, 7.916292893, 0.0},
      /* Mcrit 0: the whole stellar disk (8) moves and all the gas is unstable */
      {"zero_vmax", 3.0, 0.0f, 5.0f, 10.0f, 2.0f, 0.03f, 8.0, 1.0},
      {"zero_disk_radius", 3.0, 200.0f, 5.0f, 10.0f, 2.0f, 0.0f, 8.0, 1.0},
      /* the factor scales Mcrit: 0.0279024 at 1.0 and 0.279024 at 10.0 (3.0 is the first row) */
      {"factor_1", 1.0, 200.0f, 5.0f, 10.0f, 2.0f, 0.03f, 7.982829311, 0.9978536639},
      {"factor_10", 10.0, 200.0f, 5.0f, 10.0f, 2.0f, 0.03f, 7.828293114, 0.9785366392},
      /* Mcrit 12.9903 just below the disk's 13: only (8 / 13)(0.0097033) moves */
      {"mcrit_just_below_disk", 3.0, 500.0f, 5.0f, 10.0f, 2.0f, 0.7449f, 0.005971234004,
       0.0007464042506},
  };
  for (size_t k = 0; k < sizeof(rows) / sizeof(rows[0]); k++) {
    const struct disk_row *r = &rows[k];
    setup_module_for_physics_test(r->disk_factor);
    struct Halo test_halo =
        create_test_halo(r->vmax, r->cold_gas, r->stellar_mass, r->bulge_mass, r->disk_radius);
    struct GalaxyData *gal = test_halo.galaxy;
    const double bulge0 = gal->BulgeMass, metals_bulge0 = gal->MetalsBulgeMass;
    // The stellar disk's metallicity, from the fixture's metals (no disk stars, no stars to move)
    const double disk_stars = (double)gal->StellarMass - (double)gal->BulgeMass;
    const double metallicity =
        disk_stars > 0.0
            ? ((double)gal->MetalsStellarMass - (double)gal->MetalsBulgeMass) / disk_stars
            : 0.0;

    struct ModuleContext ctx;
    memset(&ctx, 0, sizeof(ctx));
    ctx.params = &MimicConfig;
    ctx.central_galaxy = &test_halo;

    ROW_ASSERT(sage26rate_disk_instability_process(&ctx, &test_halo, 1) == 0, r,
               "process succeeds");
    // The literals carry ten digits, which sets the tolerance
    ROW_ASSERT(fabs(gal->BulgeMass - (bulge0 + r->stars)) <= 1e-9 * (bulge0 + r->stars), r,
               "BulgeMass gains the stars moved");
    // InstabilityBulgeMass is a float: a tolerance of a few float steps
    ROW_ASSERT(fabs(gal->InstabilityBulgeMass - r->stars) <= 2.0 * FLT_EPSILON * r->stars, r,
               "InstabilityBulgeMass gains the stars moved");
    const double metals_expected = metals_bulge0 + metallicity * r->stars;
    ROW_ASSERT(fabs(gal->MetalsBulgeMass - metals_expected) <= 1e-9 * metals_expected, r,
               "MetalsBulgeMass gains the disk metallicity times the stars moved");
    ROW_ASSERT(fabs(gal->UnstableDiskGasFraction - r->gas_fraction) <= 1e-9 * r->gas_fraction, r,
               "UnstableDiskGasFraction");

    free_test_halo(&test_halo);
    module_system_cleanup();
  }
  check_memory_leaks();
  return TEST_PASS;
}

/* ---------------------------------------------------------------------------
 * No cap on the transfer; BulgeMass clamped to StellarMass
 *
 * With Vmax = 0 (Mcrit = 0) and ColdGas = 0 the whole stellar disk, StellarMass - BulgeMass, is
 * transferred, and the two roundings can leave BulgeMass or MetalsBulgeMass one rounding above
 * StellarMass or MetalsStellarMass. BulgeMass is then clamped to StellarMass; the transfer has no
 * cap, so MetalsBulgeMass keeps its excess.
 *
 * The expected values were derived from these inputs in exact rational arithmetic, rounding where
 * the transfer rounds: the disk difference, the bulge sum, the metallicity and one fma.
 * --------------------------------------------------------------------------- */

static uint32_t f32_bits(const float value) {
  uint32_t bits;
  memcpy(&bits, &value, sizeof(bits));
  return bits;
}

static uint64_t f64_bits(const double value) {
  uint64_t bits;
  memcpy(&bits, &value, sizeof(bits));
  return bits;
}

/** @brief Inputs and the exact double results of a full-disk transfer */
struct full_transfer_case {
  const char *name;
  double stellar_mass;
  double bulge_mass;
  double metals_stellar_mass;
  double metals_bulge_mass;
  double bulge_sum; /* BulgeMass + unstable_stars, unclamped */
  double unstable_stars;
  double expected_metals_bulge_mass;
  int bulge_above_stellar;         /* the sum lies above StellarMass: the clamp binds */
  int metals_above_stellar_metals; /* the case leaves MetalsBulgeMass above its disk's */
};

/**
 * @brief Run the module on a ColdGas = 0, Vmax = 0 galaxy and compare with the derived bits
 * @return TEST_PASS or TEST_FAIL
 */
static int run_full_transfer_case(const struct full_transfer_case *c) {
  setup_module_for_physics_test(3.0);

  struct Halo test_halo = create_test_halo(0.0f, 0.0f, 0.0f, 0.0f, 0.01f);
  struct GalaxyData *gal = test_halo.galaxy;
  gal->StellarMass = c->stellar_mass;
  gal->BulgeMass = c->bulge_mass;
  gal->MetalsStellarMass = c->metals_stellar_mass;
  gal->MetalsBulgeMass = c->metals_bulge_mass;
  gal->InstabilityBulgeMass = 0.0f;
  gal->BulgeRadius = 0.25f;
  gal->MergerBulgeRadius = 0.125f;
  gal->InstabilityBulgeRadius = 0.0625f;

  struct ModuleContext ctx;
  memset(&ctx, 0, sizeof(ctx));
  ctx.params = &MimicConfig;
  ctx.central_galaxy = &test_halo;

  int result = sage26rate_disk_instability_process(&ctx, &test_halo, 1);

  const double expected_bulge = c->bulge_sum > c->stellar_mass ? c->stellar_mass : c->bulge_sum;
  ROW_ASSERT(result == 0, c, "Full disk transfer should complete");
  ROW_ASSERT(f64_bits(gal->BulgeMass) == f64_bits(expected_bulge), c,
             "BulgeMass must equal the clamped sum bit for bit");
  ROW_ASSERT(f64_bits(gal->MetalsBulgeMass) == f64_bits(c->expected_metals_bulge_mass), c,
             "MetalsBulgeMass must equal the uncapped, unclamped result bit for bit");
  ROW_ASSERT(gal->InstabilityBulgeMass == (float)c->unstable_stars, c,
             "InstabilityBulgeMass must receive unstable_stars, narrowed by its float store");
  ROW_ASSERT(gal->UnstableDiskGasFraction == 0.0, c, "No cold gas: no unstable gas is handed on");
  /* The first transfer sets the instability radius to 0.2 times the disk radius (Tonini et al.
   * 2016); the float store of the channel mass leaves a rounding of it as old mass, which weighs
   * the stale radius in at about 1e-6. Without a merger bulge the bulge radius is the same. */
  const double expected_radius = 0.2 * (double)0.01f;
  ROW_ASSERT(gal->MergerBulgeRadius == 0.0f, c, "No merger bulge: its stale radius is zeroed");
  ROW_ASSERT(fabs(gal->InstabilityBulgeRadius - expected_radius) <= 1e-5 * expected_radius, c,
             "The instability-bulge radius follows the disk radius");
  ROW_ASSERT(gal->BulgeRadius == gal->InstabilityBulgeRadius, c,
             "The bulge radius is that of its one channel");

  free_test_halo(&test_halo);
  module_system_cleanup();
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test    test_full_disk_transfer_bits
 * @brief   A full stellar-disk transfer is not capped to the disk's stars or metals; BulgeMass is
 *          clamped to StellarMass and MetalsBulgeMass is not clamped
 *
 * Expected: the derived bits. In the first two rows BulgeMass + unstable_stars rounds to one double
 *           above StellarMass, and the clamp sets BulgeMass to StellarMass; the third leaves
 *           MetalsBulgeMass one double above MetalsStellarMass.
 * Validates: the uncapped transfer and the bulge clamp
 */
int test_full_disk_transfer_bits(void) {
  static const struct full_transfer_case rows[] = {
      {.name = "full_disk_transfer_is_not_capped",
       .stellar_mass = 45.9562,
       .bulge_mass = 13.7822,
       .metals_stellar_mass = 0.18151,
       .metals_bulge_mass = 0.112969,
       .bulge_sum = 0x1.6fa64c2f837b6p+5, /* one double above StellarMass */
       .unstable_stars = 0x1.01645a1cac084p+5,
       .expected_metals_bulge_mass = 0x1.73bb83cf2cf96p-3,
       .bulge_above_stellar = 1},
      {.name = "bulge_mass_clamped_to_stellar_mass",
       .stellar_mass = 31.6349,
       .bulge_mass = 9.5343,
       .metals_stellar_mass = 0.455215,
       .metals_bulge_mass = 0.239961,
       .bulge_sum = 0x1.fa288ce703afcp+4, /* one double above StellarMass */
       .unstable_stars = 0x1.619c0ebedfa44p+4,
       .expected_metals_bulge_mass = 0x1.d223e18698351p-2,
       .bulge_above_stellar = 1},
      {.name = "metals_bulge_not_clamped_to_stellar_metals",
       .stellar_mass = 32.6873,
       .bulge_mass = 19.4064,
       .metals_stellar_mass = 0.403148,
       .metals_bulge_mass = 0.107446,
       .bulge_sum = 0x1.057f972474539p+5, /* equal to StellarMass: no clamp */
       .unstable_stars = 0x1.a8fd21ff2e48ep+3,
       .expected_metals_bulge_mass = 0x1.9cd2d44dca8e4p-2, /* one double above MetalsStellarMass */
       .metals_above_stellar_metals = 1},
  };
  for (size_t k = 0; k < sizeof(rows) / sizeof(rows[0]); k++) {
    const struct full_transfer_case *c = &rows[k];
    /* No cold gas: every disk star is unstable; form the sum from the row's inputs */
    const double unstable_stars = 0.0 + (c->stellar_mass - c->bulge_mass);
    const double bulge_sum = c->bulge_mass + unstable_stars;
    ROW_ASSERT(f64_bits(bulge_sum) == f64_bits(c->bulge_sum), c,
               "The unclamped sum must equal the row's literal bit for bit");
    ROW_ASSERT((bulge_sum > c->stellar_mass) == c->bulge_above_stellar, c,
               "The row's sum lies above StellarMass exactly when it says so");
    if (c->metals_above_stellar_metals) {
      ROW_ASSERT(c->expected_metals_bulge_mass > c->metals_stellar_mass, c,
                 "This case leaves MetalsBulgeMass above MetalsStellarMass");
    }
    const int status = run_full_transfer_case(c);
    if (status != TEST_PASS) {
      return status;
    }
  }
  return TEST_PASS;
}

// ============================================================================
// FEEDBACK-FREE-BURST BYPASS
// ============================================================================

/**
 * @test    test_ffb_row_bypassed
 * @brief   An FFBRegime 1 row is not checked; the same row with FFBRegime 0 is
 *
 * SAGE26's starformation_and_feedback hands an FFBRegime 1 row to starformation_ffb, which
 * returns with no disk-instability check. The row is a satellite on an unstable disk (diskmass 13
 * far above Mcrit) with its own FoF central; with FFBRegime 1 both galaxy structs are compared
 * byte for byte with their inputs, so no stars move and UnstableDiskGasFraction keeps its reset
 * value 0. With FFBRegime 0 the trigger is SAGE26's check_disk_instability, written here with its
 * operand order.
 */
int test_ffb_row_bypassed(void) {
  setup_module_for_physics_test(3.0);
  struct Halo central = create_test_halo(150.0, 2.0, 4.0, 1.0, 0.02);
  struct Halo row = create_test_halo(200.0, 5.0, 10.0, 2.0, 0.03);
  row.Type = 1;
  row.galaxy->FFBRegime = 1;
  struct ModuleContext ctx;
  memset(&ctx, 0, sizeof(ctx));
  ctx.params = &MimicConfig;
  ctx.central_galaxy = &central;

  struct GalaxyData row_in, central_in;
  memcpy(&row_in, row.galaxy, sizeof(row_in));
  memcpy(&central_in, central.galaxy, sizeof(central_in));

  TEST_ASSERT(sage26rate_disk_instability_process(&ctx, &row, 1) == 0,
              "process succeeds on an FFB row");
  TEST_ASSERT(memcmp(row.galaxy, &row_in, sizeof(row_in)) == 0,
              "FFBRegime 1: every field of the row is unchanged (no transfer, no trigger)");
  TEST_ASSERT(memcmp(central.galaxy, &central_in, sizeof(central_in)) == 0,
              "FFBRegime 1: every field of its central is unchanged");

  row.galaxy->FFBRegime = 0;
  TEST_ASSERT(sage26rate_disk_instability_process(&ctx, &row, 1) == 0,
              "process succeeds on an ordinary row");
  const float vmax = 200.0f;
  const double diskmass = row_in.ColdGas + (row_in.StellarMass - row_in.BulgeMass);
  const double Mcrit = vmax * vmax * (3.0 * row_in.DiskScaleRadius) / MimicConfig.G;
  const double gas_fraction = row_in.ColdGas / diskmass;
  const double unstable_gas = gas_fraction * (diskmass - Mcrit);
  const double expected = unstable_gas / row_in.ColdGas;
  printf("\n  FFBRegime 0: UnstableDiskGasFraction %.17g, expected %.17g (Mcrit %.6g)",
         row.galaxy->UnstableDiskGasFraction, expected, Mcrit);
  TEST_ASSERT(Mcrit < diskmass, "the disk is unstable");
  TEST_ASSERT(fabs(row.galaxy->UnstableDiskGasFraction - expected) <= 1e-12 * expected,
              "FFBRegime 0: the trigger is SAGE26's unstable gas fraction");
  TEST_ASSERT(row.galaxy->BulgeMass > row_in.BulgeMass, "FFBRegime 0: stars move to the bulge");
  TEST_ASSERT(memcmp(central.galaxy, &central_in, sizeof(central_in)) == 0,
              "the check never writes the central");

  free_test_halo(&row);
  free_test_halo(&central);
  module_system_cleanup();
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test    test_unstable_disk_moves_history
 * @brief   The moved stars take their share of every per-snapshot disk bin to the bulge
 *
 * SAGE26's check_disk_instability, when unstable_stars > 0:
 *   disk_stars = StellarMass - BulgeMass;
 *   if(disk_stars > 0.0) move_disk_sfh_to_bulge(p, unstable_stars / disk_stars);
 *   BulgeMass += unstable_stars; ...
 * so the fraction uses the bulge before it grows. The disk of test_unstable_disk_transfer's first
 * row (Vmax 200, ColdGas 5, StellarMass 10, BulgeMass 2, DiskScaleRadius 0.03, factor 3): its
 * unstable stars are formed here with those expressions, and each float bin stores itself less
 * (or plus) the double f * bin, f = unstable_stars / 8. Taken after the bulge grows, f would
 * exceed 1 and empty every disk bin.
 */
int test_unstable_disk_moves_history(void) {
  setup_module_for_physics_test(3.0);
  struct Halo test_halo = create_test_halo(200.0f, 5.0f, 10.0f, 2.0f, 0.03f);
  struct GalaxyData *gal = test_halo.galaxy;
  for (int s = 0; s < MIMIC_SNAPSHOT_ARRAY_LENGTH; s++) {
    gal->SFHMassDisk[s] = 0.1f * (float)(s + 1);
    gal->SFHMassBulge[s] = 0.03f * (float)(s + 1);
    gal->MHMetalsDisk[s] = 0.002f * (float)(s + 1);
    gal->MHMetalsBulge[s] = 0.0006f * (float)(s + 1);
  }
  const struct GalaxyData before = *gal;

  // The locals, written out
  const double diskmass = gal->ColdGas + (gal->StellarMass - gal->BulgeMass);
  double mcrit = test_halo.Vmax * test_halo.Vmax * (3.0 * gal->DiskScaleRadius) / MimicConfig.G;
  if (mcrit > diskmass) {
    mcrit = diskmass;
  }
  const double gas_fraction = gal->ColdGas / diskmass;
  const double unstable_stars = (1.0 - gas_fraction) * (diskmass - mcrit);
  const double disk_stars = gal->StellarMass - gal->BulgeMass;
  const double f = unstable_stars / disk_stars;
  TEST_ASSERT(f > 0.0 && f < 1.0, "the case moves part of the disk");

  struct ModuleContext ctx;
  memset(&ctx, 0, sizeof(ctx));
  ctx.params = &MimicConfig;
  ctx.central_galaxy = &test_halo;
  TEST_ASSERT(sage26rate_disk_instability_process(&ctx, &test_halo, 1) == 0, "process succeeds");
  TEST_ASSERT(fabs(gal->BulgeMass - (2.0 + unstable_stars)) <= 2.0 * DBL_EPSILON * 10.0,
              "the bulge grows by the unstable stars");

  for (int s = 0; s < MIMIC_SNAPSHOT_ARRAY_LENGTH; s++) {
    const double moved = f * before.SFHMassDisk[s];
    const double moved_metals = f * before.MHMetalsDisk[s];
    const float disk_expected = (float)(before.SFHMassDisk[s] - moved);
    const float bulge_expected = (float)(before.SFHMassBulge[s] + moved);
    const float metals_disk_expected = (float)(before.MHMetalsDisk[s] - moved_metals);
    const float metals_bulge_expected = (float)(before.MHMetalsBulge[s] + moved_metals);
    TEST_ASSERT(f32_bits(gal->SFHMassDisk[s]) == f32_bits(disk_expected) &&
                    f32_bits(gal->SFHMassBulge[s]) == f32_bits(bulge_expected),
                "each mass bin moves f of the disk bin, f taken before the bulge grows");
    TEST_ASSERT(f32_bits(gal->MHMetalsDisk[s]) == f32_bits(metals_disk_expected) &&
                    f32_bits(gal->MHMetalsBulge[s]) == f32_bits(metals_bulge_expected),
                "each metal bin moves the same fraction");
  }
  free_test_halo(&test_halo);
  module_system_cleanup();
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @brief   Main test runner
 *
 * Executes all sage26rate_disk_instability comprehensive tests and reports results.
 */
int main(void) {
  printf("%s", BLUE);
  printf("============================================================\n");
  printf("Test Suite: sage26rate_disk_instability Module (Comprehensive)\n");
  printf("============================================================\n");
  printf("%s", NC);

  /* Initialize error handling for tests */
  initialize_error_handling(LOG_LEVEL_WARNING, NULL);

  TEST_RUN(test_module_initialization);
  TEST_RUN(test_process_by_galaxy_mode);
  TEST_RUN(test_stable_disk_no_transfer);
  TEST_RUN(test_unstable_disk_transfer);
  TEST_RUN(test_full_disk_transfer_bits);
  TEST_RUN(test_unstable_disk_moves_history);
  TEST_RUN(test_ffb_row_bypassed);

  /* Print summary and return result */
  TEST_SUMMARY();
  return TEST_RESULT();
}
