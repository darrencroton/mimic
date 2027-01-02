/**
 * @file    test_unit_sage16rate_disk_instability.c
 * @brief   Comprehensive unit tests for sage16rate_disk_instability module
 *
 * Validates: module initialisation, the disk stability criterion and the transfer it drives, the
 * guards, and the clamps of the bulge to the stellar totals
 *
 * - Disk stability criterion (Efstathiou; Mo, Mao & White 1998): Mcrit = Vmax^2 (factor * radius)
 *   / G capped at the disk mass
 * - Stellar mass transfer to the bulge with metallicity preservation, and the unstable gas
 *   fraction handed to the downstream modules
 * - Edge cases (zero or negative disk mass, zero Vmax, zero radius) and the clamps of the bulge
 *   and its metals to the stellar totals
 *
 * Test cases:
 *   - test_module_initialization: module_system_init accepts the module's placement
 *   - test_process_by_galaxy_mode: ngal != 1 is refused
 *   - test_stable_disk_no_transfer: a table of disks that are stable or empty, each left
 *     bytewise unchanged
 *   - test_unstable_disk_transfer: a table of unstable disks, each asserting the stars moved,
 *     their metals and the unstable gas fraction
 *   - test_full_disk_transfer_clamps_to_available_mass: a full-disk transfer leaves the bulge and
 *     its metals at the stellar totals
 *   - test_transfer_clamps_to_stellar_totals: double values whose unclamped sum rounds above
 *     the stellar total, for the stars and for the metals, are clamped to it
 *   - test_event_leaves_a_valid_state: over a grid of disks, nothing is negative and no bulge part
 *     exceeds its whole after the event, and the reservoirs and tracers are untouched
 *
 */

#include "../../tests/framework/test_framework.h"
#include "core/module_registry.h"
#include "../../../../tests/framework/test_phase_config.h"
#include "core/module_interface.h"
#include "include/types.h"
#include "include/proto.h"
#include "include/globals.h"
#include "util/error.h"
#include "util/memory.h"

#include <stdio.h>
#include <string.h>
#include <math.h>

/* Shared SAGE16RATE test fixture boilerplate (counters, config reset, module registration) */
#include "modules/_tests/sage_test_fixtures.h"

/* Module functions (extern declarations for direct testing) */
extern int sage16rate_disk_instability_init(void);
extern int sage16rate_disk_instability_process(struct ModuleContext *ctx, struct Halo *halos,
                                               int ngal);
extern int sage16rate_disk_instability_cleanup(void);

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

  /* Configure sage16rate_disk_instability module in disk_instability */
  test_phase_add("disk_instability", "sage16rate_disk_instability", PROCESSING_MODE_BY_GALAXY);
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
  halo.galaxy->MetalsStellarMass = stellar_mass * 0.02; /* 2% metallicity */
  halo.galaxy->MetalsBulgeMass = bulge_mass * 0.02;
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

  /* Configure sage16rate_disk_instability module */
  test_phase_add("disk_instability", "sage16rate_disk_instability", PROCESSING_MODE_BY_GALAXY);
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
  int result = sage16rate_disk_instability_process(&ctx, halos, 3); /* ngal=3, should fail */

  /* ===== VALIDATE ===== */
  TEST_ASSERT(result != 0, "Module should fail with ngal != 1");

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
      {"mcrit_above_disk", 3.0, 700.0f, 5.0, 10.0, 2.0, 0.5f, 0.0, 0.0},
      {"mcrit_just_above_disk", 3.0, 500.0f, 5.0, 10.0, 2.0, 0.746029828f, 0.0, 0.0},
      {"zero_disk_mass", 3.0, 200.0f, 0.0, 10.0, 10.0, 0.03f, 0.0, 0.0},
      {"negative_disk_mass", 3.0, 200.0f, 1.0, 8.0, 10.0, 0.03f, 0.0, 0.0},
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

    ROW_ASSERT(sage16rate_disk_instability_process(&ctx, &test_halo, 1) == 0, r,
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
 * @brief   The stars an unstable disk moves to the bulge, their metals and the unstable gas
 *          fraction handed on
 *
 * Expected: with diskmass = ColdGas + (StellarMass - BulgeMass), gas fraction f = ColdGas /
 *           diskmass and Mcrit = Vmax^2 (factor * radius) / G (G = 43007.1) capped at diskmass:
 *           stars moved = (1 - f)(diskmass - Mcrit), UnstableDiskGasFraction = f (diskmass -
 *           Mcrit) / ColdGas when positive, and the bulge metals gain the disk's metallicity
 *           times the stars moved. The literals are those formulas, hand-evaluated.
 * Validates: the transfer, the gas branch, Mcrit 0 (Vmax 0 or radius 0 moves the whole disk), the
 *            dependence on StarFormingDiskFactor, and a disk just on the unstable side of the cap
 *            (the transfer is also capped at the disk's stars, which these rows do not reach)
 */
int test_unstable_disk_transfer(void) {
  static const struct disk_row rows[] = {
      /* diskmass 13, Mcrit 0.0837071 */
      {"stars_and_gas", 3.0, 200.0f, 5.0, 10.0, 2.0, 0.03f, 7.948487934, 0.9935609918},
      /* a gas-only disk (StellarMass = BulgeMass): no stars move, the gas fraction is
       * 1 - Mcrit / ColdGas */
      {"gas_only", 3.0, 200.0f, 10.0, 2.0, 2.0, 0.03f, 0.0, 0.9916292893},
      /* a stars-only disk: the stars move and there is no gas to hand on */
      {"stars_only", 3.0, 200.0f, 0.0, 10.0, 2.0, 0.03f, 7.916292893, 0.0},
      /* Mcrit 0: the whole stellar disk (8) moves and all the gas is unstable */
      {"zero_vmax", 3.0, 0.0f, 5.0, 10.0, 2.0, 0.03f, 8.0, 1.0},
      {"zero_disk_radius", 3.0, 200.0f, 5.0, 10.0, 2.0, 0.0f, 8.0, 1.0},
      /* the factor scales Mcrit: 0.0279024 at 1.0 and 0.279024 at 10.0 (3.0 is the first row) */
      {"factor_1", 1.0, 200.0f, 5.0, 10.0, 2.0, 0.03f, 7.982829311, 0.9978536639},
      {"factor_10", 10.0, 200.0f, 5.0, 10.0, 2.0, 0.03f, 7.828293114, 0.9785366392},
      /* Mcrit 12.9903 just below the disk's 13: only (8 / 13)(0.0097033) moves */
      {"mcrit_just_below_disk", 3.0, 500.0f, 5.0, 10.0, 2.0, 0.7449f, 0.005971234004,
       0.0007464042506},
  };
  for (size_t k = 0; k < sizeof(rows) / sizeof(rows[0]); k++) {
    const struct disk_row *r = &rows[k];
    setup_module_for_physics_test(r->disk_factor);
    struct Halo test_halo =
        create_test_halo(r->vmax, r->cold_gas, r->stellar_mass, r->bulge_mass, r->disk_radius);
    struct GalaxyData *gal = test_halo.galaxy;
    const double bulge0 = gal->BulgeMass, metals_bulge0 = gal->MetalsBulgeMass;
    /* the stellar disk's metallicity, from the fixture's metals (no disk stars, no stars to
     * move) */
    const double disk_stars = gal->StellarMass - gal->BulgeMass;
    const double metallicity =
        disk_stars > 0.0 ? (gal->MetalsStellarMass - gal->MetalsBulgeMass) / disk_stars : 0.0;

    struct ModuleContext ctx;
    memset(&ctx, 0, sizeof(ctx));
    ctx.params = &MimicConfig;
    ctx.central_galaxy = &test_halo;

    ROW_ASSERT(sage16rate_disk_instability_process(&ctx, &test_halo, 1) == 0, r,
               "process succeeds");
    /* the expected literals carry ten digits and DiskScaleRadius is a float input */
    ROW_ASSERT(fabs(gal->BulgeMass - (bulge0 + r->stars)) <= 1e-8 * (bulge0 + r->stars), r,
               "BulgeMass gains the stars moved");
    const double metals_expected = metals_bulge0 + metallicity * r->stars;
    ROW_ASSERT(fabs(gal->MetalsBulgeMass - metals_expected) <= 1e-8 * metals_expected, r,
               "MetalsBulgeMass gains the disk metallicity times the stars moved");
    ROW_ASSERT(fabs(gal->UnstableDiskGasFraction - r->gas_fraction) <= 1e-8 * r->gas_fraction, r,
               "UnstableDiskGasFraction");

    free_test_halo(&test_halo);
    module_system_cleanup();
  }
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test    test_full_disk_transfer_clamps_to_available_mass
 * @brief   Test full stellar disk transfer at the bulge/stellar boundary
 *
 * Expected: Bulge and bulge metals snap exactly to the available total reservoirs
 * Validates: Transfer capping prevents tolerance-level component overshoot
 */
int test_full_disk_transfer_clamps_to_available_mass(void) {
  /* ===== SETUP ===== */
  setup_module_for_physics_test(3.0);

  struct Halo test_halo = create_test_halo(0.0, 5.0e-4, 1.3544e-4, 5.0e-5, 0.03f);
  test_halo.galaxy->MetalsStellarMass = 2.8763e-8;
  test_halo.galaxy->MetalsBulgeMass = 1.0e-8;

  struct ModuleContext ctx;
  memset(&ctx, 0, sizeof(ctx));
  ctx.params = &MimicConfig;
  ctx.central_galaxy = &test_halo;

  /* ===== EXECUTE ===== */
  int result = sage16rate_disk_instability_process(&ctx, &test_halo, 1);

  /* ===== VALIDATE ===== */
  TEST_ASSERT(result == 0, "Full disk transfer should complete");
  TEST_ASSERT(test_halo.galaxy->BulgeMass <= test_halo.galaxy->StellarMass,
              "BulgeMass should not exceed StellarMass after full disk transfer");
  TEST_ASSERT(test_halo.galaxy->MetalsBulgeMass <= test_halo.galaxy->MetalsStellarMass,
              "MetalsBulgeMass should not exceed MetalsStellarMass after full disk transfer");
  TEST_ASSERT_DOUBLE_EQUAL(test_halo.galaxy->BulgeMass, test_halo.galaxy->StellarMass, 1e-10,
                           "Full disk transfer should leave all stars in bulge");
  TEST_ASSERT_DOUBLE_EQUAL(test_halo.galaxy->MetalsBulgeMass, test_halo.galaxy->MetalsStellarMass,
                           1e-12, "Full disk transfer should leave all stellar metals in bulge");

  /* ===== CLEANUP ===== */
  free_test_halo(&test_halo);
  module_system_cleanup();
  check_memory_leaks();

  return TEST_PASS;
}

/* ---------------------------------------------------------------------------
 * The clamps of the bulge to the stellar totals
 *
 * The transfer adds the unstable stars into BulgeMass, and the metals into MetalsBulgeMass, so a
 * full-disk transfer can leave either one a rounding step above its total; SAGE16RATE then clamps
 * the bulge to the total (the overshoot is within the warning tolerance, so nothing is logged).
 * With Vmax = 0 (Mcrit = 0) and ColdGas = 0 the whole disk difference is transferred. The inputs
 * below are double values for which the unclamped sum is above the total, for the stars in the
 * first two rows and for the metals in the third.
 * --------------------------------------------------------------------------- */

/** @brief A full-disk transfer's inputs and the total that is clamped */
struct clamp_row {
  const char *name;
  double stellar_mass;
  double bulge_mass;
  double metals_stellar_mass;
  double metals_bulge_mass;
  int clamps_stars;  /**< the unclamped BulgeMass would exceed StellarMass */
  int clamps_metals; /**< the unclamped MetalsBulgeMass would exceed MetalsStellarMass */
};

/**
 * @test    test_transfer_clamps_to_stellar_totals
 * @brief   A full-disk transfer whose sum rounds above the stellar total is clamped to it
 *
 * Expected: BulgeMass is exactly StellarMass, and MetalsBulgeMass exactly MetalsStellarMass, where
 *           the unclamped sum exceeds the total (the first two rows for the stars, the third for
 *           the metals)
 * Validates: the clamp of the bulge and of the bulge metals to the stellar totals
 */
int test_transfer_clamps_to_stellar_totals(void) {
  static const struct clamp_row rows[] = {
      {"bulge_rounds_above_stellar_mass", 0x1.e8f1a9fbe76c9p+4 /* 30.559 */,
       0x1.0e353f7ced917p+3 /* 8.444 */, 0x1.09b7bf1e8e608p-3 /* 0.129745 */,
       0x1.28900c521dda0p-4 /* 0.072403 */, 1, 0},
      {"bulge_rounds_above_stellar_mass_2", 0x1.84020c49ba5e3p+5 /* 48.501 */,
       0x1.7bbe76c8b4396p+3 /* 11.867 */, 0x1.65d9e40c8472cp-3 /* 0.174732 */,
       0x1.01d53cddd6e05p-3 /* 0.125895 */, 1, 0},
      {"metals_round_above_stellar_metals", 0x1.2c872b020c49cp+5 /* 37.566 */,
       0x1.38dd2f1a9fbe7p+4 /* 19.554 */, 0x1.d62b6ae7d566dp-2 /* 0.45915 */,
       0x1.074afd5454153p-3 /* 0.128561 */, 0, 1},
  };
  for (size_t k = 0; k < sizeof(rows) / sizeof(rows[0]); k++) {
    const struct clamp_row *r = &rows[k];
    setup_module_for_physics_test(3.0);
    struct Halo test_halo = create_test_halo(0.0f, 0.0, r->stellar_mass, r->bulge_mass, 0.01f);
    struct GalaxyData *gal = test_halo.galaxy;
    gal->MetalsStellarMass = r->metals_stellar_mass;
    gal->MetalsBulgeMass = r->metals_bulge_mass;

    /* the row's premise: adding the disk (a difference) into the bulge overshoots */
    const double unclamped_bulge = r->bulge_mass + (r->stellar_mass - r->bulge_mass);
    ROW_ASSERT((unclamped_bulge > r->stellar_mass) == (r->clamps_stars != 0), r,
               "the unclamped bulge overshoots the stellar mass exactly where the row says");
    /* and the same for the metals: the disk metals (a difference) at the disk's metallicity */
    const double disk_stars = r->stellar_mass - r->bulge_mass;
    const double disk_metals = r->metals_stellar_mass - r->metals_bulge_mass;
    const double moved_metals = (disk_metals / disk_stars) * disk_stars;
    const double unclamped_metals =
        r->metals_bulge_mass + (moved_metals > disk_metals ? disk_metals : moved_metals);
    ROW_ASSERT((unclamped_metals > r->metals_stellar_mass) == (r->clamps_metals != 0), r,
               "the unclamped bulge metals overshoot exactly where the row says");

    struct ModuleContext ctx;
    memset(&ctx, 0, sizeof(ctx));
    ctx.params = &MimicConfig;
    ctx.central_galaxy = &test_halo;

    ROW_ASSERT(sage16rate_disk_instability_process(&ctx, &test_halo, 1) == 0, r,
               "process succeeds");
    ROW_ASSERT(gal->BulgeMass == r->stellar_mass, r,
               "the whole disk moves and the bulge equals StellarMass exactly");
    ROW_ASSERT(gal->MetalsBulgeMass == r->metals_stellar_mass, r,
               "the bulge metals equal MetalsStellarMass exactly");
    ROW_ASSERT(gal->UnstableDiskGasFraction == 0.0, r, "No cold gas: no unstable gas");

    free_test_halo(&test_halo);
    module_system_cleanup();
  }
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test    test_event_leaves_a_valid_state
 * @brief   Over a grid of disks, stable and unstable, the event leaves nothing negative and no
 *          bulge part larger than its whole
 *
 * Decimal masses and metallicities make the differences and products round. The grid holds disks
 * without gas, without stars and all bulge, and Vmax 0, where the whole disk moves. The event
 * moves stars between two parts of the stellar mass, so every reservoir and tracer must come out
 * bit for bit unchanged.
 */
int test_event_leaves_a_valid_state(void) {
  static const double cold[] = {0.0, 0.1, 3.7};
  static const double stellar[] = {0.0, 0.3, 1.1, 48.501};
  static const double bulge_fraction[] = {0.0, 0.1, 0.7, 1.0};
  static const double metallicity[] = {0.0, 0.013, 0.9, 1.0};
  static const float vmax[] = {0.0f, 150.0f, 900.0f};
  int unstable = 0;

  setup_module_for_physics_test(3.0);
  for (int n = 0; n < 3 * 4 * 4 * 4 * 3; n++) {
    const double stars = stellar[(n / 3) % 4];
    const double bulge = bulge_fraction[(n / 12) % 4] * stars;
    const double z = metallicity[(n / 48) % 4];
    struct Halo halo = create_test_halo(vmax[n / 192], cold[n % 3], stars, bulge, 0.03f);
    struct GalaxyData *gal = halo.galaxy;
    gal->MetalsStellarMass = z * stars;
    gal->MetalsBulgeMass = z * bulge;
    gal->MetalsColdGas = z * gal->ColdGas;
    const struct GalaxyData before = *gal;

    struct ModuleContext ctx;
    memset(&ctx, 0, sizeof(ctx));
    ctx.params = &MimicConfig;
    ctx.central_galaxy = &halo;
    TEST_ASSERT(sage16rate_disk_instability_process(&ctx, &halo, 1) == 0, "process succeeds");

    TEST_ASSERT(nothing_negative(gal), "no reservoir, tracer or bulge part is negative");
    TEST_ASSERT(bulge_within_stars(gal), "no bulge part is larger than its whole");
    TEST_ASSERT(gal->ColdGas == before.ColdGas && gal->StellarMass == before.StellarMass &&
                    gal->MetalsColdGas == before.MetalsColdGas &&
                    gal->MetalsStellarMass == before.MetalsStellarMass,
                "the reservoirs and tracers are untouched");
    unstable += gal->BulgeMass > before.BulgeMass;
    free_test_halo(&halo);
  }
  TEST_ASSERT(unstable > 100, "the grid must hold many unstable disks");

  module_system_cleanup();
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @brief   Main test runner
 *
 * Executes all sage16rate_disk_instability comprehensive tests and reports results.
 */
int main(void) {
  printf("%s", BLUE);
  printf("============================================================\n");
  printf("Test Suite: sage16rate_disk_instability Module (Comprehensive)\n");
  printf("============================================================\n");
  printf("%s", NC);

  /* Initialize error handling for tests */
  initialize_error_handling(LOG_LEVEL_WARNING, NULL);

  TEST_RUN(test_module_initialization);
  TEST_RUN(test_process_by_galaxy_mode);
  TEST_RUN(test_stable_disk_no_transfer);
  TEST_RUN(test_unstable_disk_transfer);
  TEST_RUN(test_full_disk_transfer_clamps_to_available_mass);
  TEST_RUN(test_transfer_clamps_to_stellar_totals);
  TEST_RUN(test_event_leaves_a_valid_state);

  /* Print summary and return result */
  TEST_SUMMARY();
  return TEST_RESULT();
}
