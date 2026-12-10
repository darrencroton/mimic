/**
 * @file    test_unit_sage26_reionization.c
 * @brief   Unit tests for sage26_reionization module
 *
 * Validates: GlobalBaryonFraction use, the exact reionization modifier in every
 * redshift branch, per-halo mass use, and the Mvir = 0 and Type 3 edge cases
 *
 * The modifier is the Gnedin (2000) suppression 1 / (1 + 0.26 M_c / Mvir)^3 with the filtering
 * mass of Kravtsov et al. (2004) Appendix B. Expected values are hand-computed literals from an
 * independent evaluation of those published formulas (HaloBaryonFraction for
 * GlobalBaryonFraction 0.17, Omega 0.25, OmegaLambda 0.75, Hubble 100, G 43007.1), so a wrong
 * coefficient, power or branch changes a row.
 *
 * Test cases:
 *   - test_global_baryon_fraction_used: the accepted GlobalBaryonFraction values 1.0 (the
 *     inclusive upper bound) and 0.20 scale HaloBaryonFraction. The refused values are in
 *     test_unit_sage26_parameter_refusals.c
 *   - test_reionization_redshifts_are_parameters: Reionization_z0 and Reionization_zr, at
 *     SAGE26's 8 and 7, give HaloBaryonFraction bit for bit the value of the filter written out
 *     with those redshifts; other values give a different one. The refused values are in
 *     test_unit_sage26_parameter_refusals.c
 *   - test_reionization_modifier_table: exact HaloBaryonFraction across mass, the three
 *     f_of_a redshift branches (z <= 7, 7 < z < 8, z >= 8) and the characteristic-mass branch
 *   - test_physics_calculation_type1_satellite: each Type 0, 1 and 2 halo uses its own Mvir, and
 *     the value is recomputed on every call
 *   - test_zero_mass_halos: Mvir = 0 gives exactly 0
 *   - test_type3_halos_skipped: Type 3 halos are left untouched
 *
 */

#include "../../../../tests/framework/test_framework.h"
#include "core/module_registry.h"
#include "core/module_interface.h"
#include "include/types.h"
#include "include/proto.h"
#include "include/globals.h"
#include "util/error.h"
#include "util/memory.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>

/* Shared sage26 test fixture boilerplate (counters, config reset, module registration) */
#include "modules/_tests/sage_test_fixtures.h"

extern int sage26_reionization_process(struct ModuleContext *, struct Halo *, int);

/** @brief Fixture cosmology and the GlobalBaryonFraction every literal below assumes */
#define FIXTURE_GLOBAL_BARYON_FRACTION 0.17
#define FIXTURE_CODE_G 43007.1

/** @brief Relative tolerance on HaloBaryonFraction: the float store is good to 6e-8 */
#define MODIFIER_RTOL 1e-6

/** @brief HaloBaryonFraction for GlobalBaryonFraction 1 at z = 0, Mvir = 100: 0.974958096077 */
#define MODIFIER_Z0_MVIR100 0.974958096077

/** @brief SAGE26's Reionization_z0 and Reionization_zr, which configure_module() loads */
#define SAGE26_REIONIZATION_Z0 8.0
#define SAGE26_REIONIZATION_ZR 7.0
static double fixture_z0 = SAGE26_REIONIZATION_Z0;
static double fixture_zr = SAGE26_REIONIZATION_ZR;

/**
 * @brief Configure the module for GlobalBaryonFraction `global_baryon_frac` without initialising
 *
 * Sets the fixture cosmology and a one-module pre_timestep pipeline, as a run file would.
 */
static void configure_module(double global_baryon_frac) {
  reset_config();
  init_memory_system(0);
  ensure_modules_registered();

  MimicConfig.Omega = 0.25;
  MimicConfig.OmegaLambda = 0.75;
  MimicConfig.Hubble_h = 0.73;
  MimicConfig.Hubble = 100.0; /* H0 in code units (km/s per Mpc/h) */
  MimicConfig.G = FIXTURE_CODE_G;

  MimicConfig.pre_timestep = mymalloc_cat(sizeof(struct PhaseModuleConfig), MEM_UTILITY);
  MimicConfig.pre_timestep[0].module_name = strdup("sage26_reionization");
  MimicConfig.pre_timestep[0].processing_mode = PROCESSING_MODE_FULL_HALO;
  MimicConfig.num_pre_timestep = 1;
  MimicConfig.SubSteps = 1;

  set_test_model_parameters();
  for (int i = 0; i < MimicConfig.NumModelParams; i++) {
    if (strcmp(MimicConfig.ModelParams[i].param_name, "GlobalBaryonFraction") == 0) {
      snprintf(MimicConfig.ModelParams[i].value, sizeof(MimicConfig.ModelParams[i].value), "%.6f",
               global_baryon_frac);
    } else if (strcmp(MimicConfig.ModelParams[i].param_name, "Reionization_z0") == 0) {
      snprintf(MimicConfig.ModelParams[i].value, sizeof(MimicConfig.ModelParams[i].value), "%.17g",
               fixture_z0);
    } else if (strcmp(MimicConfig.ModelParams[i].param_name, "Reionization_zr") == 0) {
      snprintf(MimicConfig.ModelParams[i].value, sizeof(MimicConfig.ModelParams[i].value), "%.17g",
               fixture_zr);
    }
  }
}

/* Test fixture: Initialize module for physics tests */
static void setup_module_for_physics_test(double global_baryon_frac) {
  configure_module(global_baryon_frac);
  int result = module_system_init();
  if (result != 0) {
    ERROR_LOG("Module system initialization failed in test fixture");
  }
}

/* Test fixture: Create test halo with specified properties */
static struct Halo create_test_halo(int type, float mvir) {
  struct Halo halo;
  memset(&halo, 0, sizeof(halo));

  halo.Type = type;
  halo.Mvir = mvir;
  halo.Vvir = 100.0; /* km/s */
  halo.Rvir = 0.1;   /* Mpc/h */

  /* Allocate galaxy */
  halo.galaxy = mymalloc_cat(sizeof(struct GalaxyData), MEM_UTILITY);
  memset(halo.galaxy, 0, sizeof(struct GalaxyData));
  halo.galaxy->HaloBaryonFraction = -1.0f; /* Sentinel for uninitialized */

  return halo;
}

/**
 * @test    test_global_baryon_fraction_used
 * @brief   The loaded GlobalBaryonFraction is the one HaloBaryonFraction is scaled by
 *
 * Expected: with 1.0 (the inclusive upper bound) and 0.20 the halo receives GlobalBaryonFraction
 *           times the z = 0, Mvir = 100 modifier
 * Validates: That the loaded value reaches HaloBaryonFraction
 */
int test_global_baryon_fraction_used(void) {
  static const double values[] = {1.0, 0.20};

  for (size_t i = 0; i < sizeof(values) / sizeof(values[0]); i++) {
    char message[256];
    configure_module(values[i]);
    snprintf(message, sizeof(message), "GlobalBaryonFraction=%.2f must initialise", values[i]);
    TEST_ASSERT(module_system_init() == 0, message);

    struct Halo halo = create_test_halo(0, 100.0f);
    struct ModuleContext ctx;
    memset(&ctx, 0, sizeof(ctx));
    ctx.params = &MimicConfig;
    TEST_ASSERT(sage26_reionization_process(&ctx, &halo, 1) == 0, "Process should succeed");
    const double expected = values[i] * MODIFIER_Z0_MVIR100;
    snprintf(message, sizeof(message), "GlobalBaryonFraction=%.2f must scale HaloBaryonFraction",
             values[i]);
    TEST_ASSERT_DOUBLE_EQUAL((double)halo.galaxy->HaloBaryonFraction, expected,
                             MODIFIER_RTOL * expected, message);

    free_test_halo(&halo);
    module_system_cleanup();
    check_memory_leaks();
  }

  return TEST_PASS;
}

/**
 * @brief The filter written out with the given reionization redshifts, as SAGE26 writes it
 *
 * a0 = 1 / (1 + z0) and ar = 1 / (1 + zr), the three branches of f_of_a, the Jeans and
 * characteristic masses, and the suppression 1 / (1 + 0.26 M / Mvir)^3, in the order SAGE26
 * evaluates them, for the fixture cosmology.
 */
static double written_out_modifier(const double z0, const double zr, const double redshift,
                                   const float mvir) {
  const double alpha = 6.0;
  const double a0 = 1.0 / (1.0 + z0);
  const double ar = 1.0 / (1.0 + zr);
  const double a = 1.0 / (1.0 + redshift);
  const double a_on_a0 = a / a0;
  const double a_on_ar = a / ar;
  double f_of_a;
  if (a <= a0) {
    f_of_a = 3.0 * a / ((2.0 + alpha) * (5.0 + 2.0 * alpha)) * pow(a_on_a0, alpha);
  } else if (a > a0 && a < ar) {
    f_of_a = (3.0 / a) * a0 * a0 *
                 (1.0 / (2.0 + alpha) - 2.0 * pow(a_on_a0, -0.5) / (5.0 + 2.0 * alpha)) +
             a * a / 10.0 - (a0 * a0 / 10.0) * (5.0 - 4.0 * pow(a_on_a0, -0.5));
  } else {
    f_of_a = (3.0 / a) *
             (a0 * a0 * (1.0 / (2.0 + alpha) - 2.0 * pow(a_on_a0, -0.5) / (5.0 + 2.0 * alpha)) +
              (ar * ar / 10.0) * (5.0 - 4.0 * pow(a_on_ar, -0.5)) -
              (a0 * a0 / 10.0) * (5.0 - 4.0 / sqrt(a_on_a0)) + a * ar / 3.0 -
              (ar * ar / 3.0) * (3.0 - 2.0 / sqrt(a_on_ar)));
  }
  const double omega = 0.25;
  const double omega_lambda = 0.75;
  const double Mjeans = 25.0 / sqrt(omega) * 2.21;
  const double Mfiltering = Mjeans * pow(f_of_a, 1.5);
  const double Vchar = sqrt(1e4 / 36.0);
  const double c1 = 1.0 + redshift;
  const double omegaZ = omega * (c1 * c1 * c1 / (omega * (c1 * c1 * c1) + omega_lambda));
  const double xZ = omegaZ - 1.0;
  const double deltacritZ = 18.0 * M_PI * M_PI + 82.0 * xZ - 39.0 * xZ * xZ;
  const double HubbleZ = 100.0 * sqrt(omega * (c1 * c1 * c1) + omega_lambda);
  const double Mchar = Vchar * Vchar * Vchar / (FIXTURE_CODE_G * HubbleZ * sqrt(0.5 * deltacritZ));
  const double mass_to_use = (Mfiltering > Mchar) ? Mfiltering : Mchar;
  const double c2 = 1.0 + 0.26 * (mass_to_use / mvir);
  return 1.0 / (c2 * c2 * c2);
}

/**
 * @test    test_reionization_redshifts_are_parameters
 * @brief   Reionization_z0 and Reionization_zr set the filter: SAGE26's 8 and 7 reproduce the
 *          filter written out with them bit for bit, and other values change it
 *
 * Redshifts 9 (a <= a0), 7.5 (a0 < a < ar) and 2 (a >= ar) take the filter's three branches.
 * Known-good: with Reionization_z0 8 and Reionization_zr 7 the stored float is the float of
 * GlobalBaryonFraction times the written-out modifier. Known-bad: with (9, 6) the value at every
 * redshift, and with (8, 5) the value at z = 2 (Reionization_zr enters only for a >= ar), differs
 * from the one at (8, 7), and each equals the written-out value of its own redshifts, so a module
 * that kept constants would fail both.
 */
int test_reionization_redshifts_are_parameters(void) {
  static const double redshifts[] = {9.0, 7.5, 2.0};
  static const double sets[3][2] = {{8.0, 7.0}, {9.0, 6.0}, {8.0, 5.0}};
  float stored[3][3];

  for (int s = 0; s < 3; s++) {
    fixture_z0 = sets[s][0];
    fixture_zr = sets[s][1];
    configure_module(FIXTURE_GLOBAL_BARYON_FRACTION);
    TEST_ASSERT(module_system_init() == 0, "The redshift pair must initialise");
    for (int r = 0; r < 3; r++) {
      struct Halo halo = create_test_halo(0, 1.0f);
      struct ModuleContext ctx;
      memset(&ctx, 0, sizeof(ctx));
      ctx.redshift = redshifts[r];
      ctx.params = &MimicConfig;
      TEST_ASSERT(sage26_reionization_process(&ctx, &halo, 1) == 0, "Process should succeed");
      stored[s][r] = halo.galaxy->HaloBaryonFraction;
      const float expected =
          (float)(written_out_modifier(sets[s][0], sets[s][1], redshifts[r], 1.0f) *
                  strtod("0.17", NULL));
      TEST_ASSERT(memcmp(&stored[s][r], &expected, sizeof(float)) == 0,
                  "HaloBaryonFraction is the written-out filter's value, bit for bit");
      free_test_halo(&halo);
    }
    module_system_cleanup();
    check_memory_leaks();
  }
  fixture_z0 = SAGE26_REIONIZATION_Z0;
  fixture_zr = SAGE26_REIONIZATION_ZR;
  for (int r = 0; r < 3; r++) {
    TEST_ASSERT(stored[1][r] != stored[0][r],
                "A different Reionization_z0 must change the filter at every redshift");
  }
  /* Reionization_zr enters the filter only for a >= ar, so only the z = 2 value moves */
  TEST_ASSERT(stored[2][2] != stored[0][2], "A different Reionization_zr must change the filter");
  return TEST_PASS;
}

/**
 * @test    test_reionization_modifier_table
 * @brief   HaloBaryonFraction equals GlobalBaryonFraction times the exact modifier
 *
 * Expected: each row's literal, to the float store's precision. The rows cover the mass
 *           dependence (Mvir 0.1 to 1e5), the redshift branch of f_of_a (a >= a_r for z = 0 and
 *           2, the middle branch a_0 < a < a_r at z = 7.5, a <= a_0 at z = 8 and 9) and a code G
 *           small enough that the characteristic mass exceeds the filtering mass.
 * Validates: Every coefficient and power of the Gnedin / Kravtsov et al. formulas
 */
int test_reionization_modifier_table(void) {
  static const struct {
    const char *label;
    double redshift;
    float mvir;    /* 1e10 Msun/h */
    double code_g; /* G in code units; 0 keeps the fixture value */
    double expected;
  } rows[] = {
      {"z=0 Mvir=100", 0.0, 100.0f, 0.0, 0.165742876333},
      {"z=0 Mvir=1e5", 0.0, 1e5f, 0.0, 0.169995670465},
      {"z=0 Mvir=1", 0.0, 1.0f, 0.0, 0.0268954287933},
      {"z=2 Mvir=0.1", 2.0, 0.1f, 0.0, 0.00172958909714},
      {"z=2 Mvir=1", 2.0, 1.0f, 0.0, 0.0673595341801},
      {"z=2 Mvir=10", 2.0, 10.0f, 0.0, 0.152820435688},
      {"z=2 Mvir=100", 2.0, 100.0f, 0.0, 0.168169615948},
      {"z=7.5 Mvir=1 (a_0 < a < a_r)", 7.5, 1.0f, 0.0, 0.167167050417},
      {"z=8 Mvir=1 (a = a_0)", 8.0, 1.0f, 0.0, 0.168234390935},
      {"z=9 Mvir=1 (a < a_0)", 9.0, 1.0f, 0.0, 0.169413239258},
      {"z=2 Mvir=100 G=1e-3 (characteristic mass)", 2.0, 100.0f, 1e-3, 0.000880109185195},
  };

  /* ===== SETUP ===== */
  setup_module_for_physics_test(FIXTURE_GLOBAL_BARYON_FRACTION);

  for (size_t i = 0; i < sizeof(rows) / sizeof(rows[0]); i++) {
    struct Halo halo = create_test_halo(0, rows[i].mvir);
    struct ModuleContext ctx;
    memset(&ctx, 0, sizeof(ctx));
    ctx.redshift = rows[i].redshift;
    ctx.params = &MimicConfig;
    MimicConfig.G = rows[i].code_g > 0.0 ? rows[i].code_g : FIXTURE_CODE_G;

    /* ===== EXECUTE ===== */
    int result = sage26_reionization_process(&ctx, &halo, 1);

    /* ===== VALIDATE ===== */
    char message[256];
    snprintf(message, sizeof(message), "Process should succeed (%s)", rows[i].label);
    TEST_ASSERT(result == 0, message);
    snprintf(message, sizeof(message), "HaloBaryonFraction must match the exact value (%s)",
             rows[i].label);
    TEST_ASSERT_DOUBLE_EQUAL((double)halo.galaxy->HaloBaryonFraction, rows[i].expected,
                             MODIFIER_RTOL * rows[i].expected, message);

    free_test_halo(&halo);
  }

  /* ===== CLEANUP ===== */
  module_system_cleanup();
  check_memory_leaks();

  return TEST_PASS;
}

/**
 * @test    test_physics_calculation_type1_satellite
 * @brief   Centrals, satellites and orphans each use their own Mvir, recomputed on every call
 *
 * Expected: One process call over a Type 0 (Mvir 100), a Type 1 (Mvir 0.5) and a Type 2
 *           (Mvir 10) halo at z = 2 gives each the modifier of its own mass, with the central
 *           named as ctx->central_galaxy; a second call over stale values restores them
 * Validates: SAGE parity: strip_from_satellite() calls do_reionization(gal, ...) on the
 *            satellite itself, reading the satellite's own Mvir, so a satellite receives its own
 *            suppression modifier, not the central's
 */
int test_physics_calculation_type1_satellite(void) {
  /* ===== SETUP ===== */
  setup_module_for_physics_test(FIXTURE_GLOBAL_BARYON_FRACTION);

  struct Halo halos[3] = {create_test_halo(0, 100.0f), create_test_halo(1, 0.5f),
                          create_test_halo(2, 10.0f)};
  const double expected[3] = {0.168169615948, 0.0332351752924, 0.152820435688};

  struct ModuleContext ctx;
  memset(&ctx, 0, sizeof(ctx));
  ctx.redshift = 2.0;
  ctx.params = &MimicConfig;
  ctx.central_galaxy = &halos[0];

  /* ===== EXECUTE AND VALIDATE ===== */
  for (int pass = 0; pass < 2; pass++) {
    TEST_ASSERT(sage26_reionization_process(&ctx, halos, 3) == 0, "Process should succeed");
    for (int i = 0; i < 3; i++) {
      TEST_ASSERT_DOUBLE_EQUAL((double)halos[i].galaxy->HaloBaryonFraction, expected[i],
                               MODIFIER_RTOL * expected[i],
                               "Each halo should receive the modifier of its own Mvir");
      halos[i].galaxy->HaloBaryonFraction = 0.10f; /* a stale value the next call must replace */
    }
  }

  /* ===== CLEANUP ===== */
  for (int i = 0; i < 3; i++) {
    free_test_halo(&halos[i]);
  }
  module_system_cleanup();
  check_memory_leaks();

  return TEST_PASS;
}

/**
 * @test    test_zero_mass_halos
 * @brief   Test that zero-mass halos are handled correctly
 *
 * Expected: HaloBaryonFraction = 0 for Mvir = 0
 * Validates: Edge case handling
 */
int test_zero_mass_halos(void) {
  /* ===== SETUP ===== */
  setup_module_for_physics_test(FIXTURE_GLOBAL_BARYON_FRACTION);

  /* Create halo with zero mass */
  struct Halo test_halo = create_test_halo(0, 0.0);

  struct ModuleContext ctx;
  memset(&ctx, 0, sizeof(ctx));
  ctx.redshift = 0.0;
  ctx.params = &MimicConfig;
  ctx.central_galaxy = &test_halo;

  /* ===== EXECUTE ===== */
  int result = sage26_reionization_process(&ctx, &test_halo, 1);

  /* ===== VALIDATE ===== */
  TEST_ASSERT(result == 0, "Process should succeed with zero mass");
  TEST_ASSERT(test_halo.galaxy->HaloBaryonFraction == 0.0f,
              "Zero-mass halo should have HaloBaryonFraction = 0");

  /* ===== CLEANUP ===== */
  free_test_halo(&test_halo);
  module_system_cleanup();
  check_memory_leaks();

  return TEST_PASS;
}

/**
 * @test    test_type3_halos_skipped
 * @brief   Test that Type 3 halos are skipped
 *
 * Expected: Type 3 halos are not processed
 * Validates: Type 3 handling
 */
int test_type3_halos_skipped(void) {
  /* ===== SETUP ===== */
  setup_module_for_physics_test(FIXTURE_GLOBAL_BARYON_FRACTION);

  /* Create Type 3 halo */
  struct Halo test_halo = create_test_halo(3, 50.0);

  struct ModuleContext ctx;
  memset(&ctx, 0, sizeof(ctx));
  ctx.redshift = 0.0;
  ctx.params = &MimicConfig;
  ctx.central_galaxy = &test_halo;

  /* ===== EXECUTE ===== */
  int result = sage26_reionization_process(&ctx, &test_halo, 1);

  /* ===== VALIDATE ===== */
  TEST_ASSERT(result == 0, "Process should succeed");
  /* Type 3 halos should be skipped, HaloBaryonFraction remains at sentinel value */
  TEST_ASSERT(test_halo.galaxy->HaloBaryonFraction == -1.0f,
              "Type 3 halo should be skipped (HaloBaryonFraction unchanged)");

  /* ===== CLEANUP ===== */
  free_test_halo(&test_halo);
  module_system_cleanup();
  check_memory_leaks();

  return TEST_PASS;
}

/**
 * @brief   Main test runner
 *
 * Executes all sage26_reionization unit tests and reports results.
 */
int main(void) {
  printf("%s", BLUE);
  printf("============================================================\n");
  printf("Test Suite: sage26_reionization Module\n");
  printf("============================================================\n");
  printf("%s", NC);

  /* Initialize error handling for tests */
  initialize_error_handling(LOG_LEVEL_WARNING, NULL);

  TEST_RUN(test_global_baryon_fraction_used);
  TEST_RUN(test_reionization_redshifts_are_parameters);
  TEST_RUN(test_reionization_modifier_table);
  TEST_RUN(test_physics_calculation_type1_satellite);
  TEST_RUN(test_zero_mass_halos);
  TEST_RUN(test_type3_halos_skipped);

  /* Print summary and return result */
  TEST_SUMMARY();
  return TEST_RESULT();
}
