/**
 * @file    test_inheritance.c
 * @brief   Unit tests for the driver-neutral inheritance service
 *
 * Validates: deep-copy ownership, type transitions, orphan handling,
 * accumulator reset, new-object creation, subhalo-local central links, and the galaxy
 * creation rule with model.seed_all_subhalos off and on.
 */

#include "../framework/test_framework.h"
#include "../../src/core/galaxy_pool.h"
#include "../../src/core/inheritance.h"
#include "../../src/include/generated/property_test_helpers.h"
#include "../../src/include/globals.h"
#include "../../src/util/error.h"
#include "../../src/util/memory.h"

#include <math.h>
#include <stdio.h>
#include <string.h>

static int passed = 0;
static int failed = 0;

static void fill_payload(struct HaloInitPayload *payload) {
  memset(payload, 0, sizeof(*payload));
  payload->SnapNum = 5;
  payload->Len = 1234;
  payload->Mvir = 150.0f;
  payload->Rvir = 1.5f;
  payload->Vvir = 250.0f;
  payload->MostBoundID = 987654321LL;
  for (int j = 0; j < 3; j++) {
    payload->Pos[j] = 10.0f + j;
    payload->Vel[j] = 20.0f + j;
    payload->Spin[j] = 0.1f + 0.01f * j;
  }
  payload->Vmax = 300.0f;
  payload->VelDisp = 120.0f;
}

static struct InheritanceDescendant make_descendant(int is_fof_central) {
  struct InheritanceDescendant descendant;
  memset(&descendant, 0, sizeof(descendant));
  descendant.halo_nr = 42;
  descendant.current_snap = 5;
  descendant.current_time = 10.0;
  descendant.new_halo_dt = 2.5;
  descendant.virial_mass = 150.0;
  descendant.virial_radius = 1.5;
  descendant.virial_velocity = 250.0;
  descendant.is_fof_central = is_fof_central;
  descendant.unique_galaxy_id = 111000222LL;
  fill_payload(&descendant.halo_payload);
  return descendant;
}

static void init_source_halo(struct Halo *halo, struct GalaxyData *galaxy, int type) {
  memset(halo, 0, sizeof(*halo));
  memset(galaxy, 0, sizeof(*galaxy));

  halo->SnapNum = 4;
  halo->Type = type;
  halo->CentralHalo = -1;
  halo->HaloNr = 7;
  halo->UniqueGalaxyID = 4444;
  halo->UniqueCentralGalaxyID = 3333;
  halo->dT = 1.0f;
  halo->Len = 500;
  halo->Mvir = 100.0f;
  halo->deltaMvir = 4.0f;
  halo->Rvir = 1.0f;
  halo->Vvir = 200.0f;
  halo->infallMvir = -1.0f;
  halo->infallVvir = -1.0f;
  halo->infallVmax = -1.0f;
  halo->MostBoundID = 100;
  for (int j = 0; j < 3; j++) {
    halo->Pos[j] = 1.0f + j;
    halo->Vel[j] = 2.0f + j;
    halo->Spin[j] = 3.0f + j;
  }
  halo->Vmax = 210.0f;
  halo->VelDisp = 90.0f;
  halo->galaxy = galaxy;

  init_galaxy_defaults(galaxy);
}

/**
 * @test    test_main_branch_deep_copy_and_reset
 * @brief   Main branch inherit deep-copies galaxy data and resets snapshot accumulators
 */
int test_main_branch_deep_copy_and_reset(void) {
  init_memory_system(0);
  initialize_error_handling(LOG_LEVEL_WARNING, NULL);

  struct Halo source;
  struct GalaxyData source_galaxy;
  struct Halo workspace[2];
  struct InheritanceDescendant descendant = make_descendant(1);
  struct InheritanceProgenitorGalaxy progenitor;
  memset(workspace, 0, sizeof(workspace));
  init_source_halo(&source, &source_galaxy, 0);
#if GENERATED_INIT_REPEAT_PROPERTY_COUNT > 0
  generated_test_seed_init_repeat_properties(source.galaxy);
#endif

  progenitor.source = &source;
  progenitor.source_time = 14.0;
  progenitor.is_main_branch = 1;

  struct GalaxyPool *pool = galaxy_pool_create(0);
  int64_t end = inherit_descendant_halos(pool, workspace, 0, 2, &descendant, &progenitor, 1);

  TEST_ASSERT(end == 1, "Main branch progenitor should produce one workspace halo");
  TEST_ASSERT(workspace[0].galaxy != source.galaxy, "Inherited galaxy data must be deep-copied");
#if GENERATED_INIT_REPEAT_PROPERTY_COUNT > 0
  TEST_ASSERT(generated_test_init_repeat_properties_equal_init(workspace[0].galaxy),
              "Snapshot accumulator properties should reset after deep copy");
  TEST_ASSERT(!generated_test_init_repeat_properties_equal_init(source.galaxy),
              "Source galaxy accumulators should remain untouched");
#endif
  TEST_ASSERT(workspace[0].Type == 0, "FOF-central main branch should remain Type 0");
  TEST_ASSERT(workspace[0].HaloNr == descendant.halo_nr,
              "Inherited halo should point to descendant halo number");
  TEST_ASSERT_DOUBLE_EQUAL(workspace[0].dT, 4.0, 1e-6, "dT should use source and descendant times");
  TEST_ASSERT_DOUBLE_EQUAL(workspace[0].Mvir, 150.0, 1e-6,
                           "Main branch Mvir should update to descendant value");
  TEST_ASSERT_DOUBLE_EQUAL(workspace[0].deltaMvir, 50.0, 1e-6,
                           "deltaMvir should compare descendant and previous Mvir");
  TEST_ASSERT_DOUBLE_EQUAL(workspace[0].Rvir, 1.5, 1e-6,
                           "Rvir should update when descendant mass is larger");
  TEST_ASSERT(workspace[0].CentralHalo == 0,
              "Single inherited central should point CentralHalo to itself");

  galaxy_pool_destroy(pool);
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test    test_satellite_transition_captures_infall
 * @brief   Type 0→1 transition stamps infall Mvir, Vvir, and Vmax from the source halo
 */
int test_satellite_transition_captures_infall(void) {
  init_memory_system(0);
  initialize_error_handling(LOG_LEVEL_WARNING, NULL);

  struct Halo source;
  struct GalaxyData source_galaxy;
  struct Halo workspace[2];
  struct InheritanceDescendant descendant = make_descendant(0);
  struct InheritanceProgenitorGalaxy progenitor;
  memset(workspace, 0, sizeof(workspace));
  init_source_halo(&source, &source_galaxy, 0);

  progenitor.source = &source;
  progenitor.source_time = 14.0;
  progenitor.is_main_branch = 1;

  struct GalaxyPool *pool = galaxy_pool_create(0);
  int64_t end = inherit_descendant_halos(pool, workspace, 0, 2, &descendant, &progenitor, 1);

  TEST_ASSERT(end == 1, "Satellite main branch should produce one halo");
  TEST_ASSERT(workspace[0].Type == 1, "Main branch in non-FOF subhalo should become Type 1");
  TEST_ASSERT_DOUBLE_EQUAL(workspace[0].infallMvir, 100.0, 1e-6,
                           "Type 0 to Type 1 transition should capture infall Mvir");
  TEST_ASSERT_DOUBLE_EQUAL(workspace[0].infallVvir, 200.0, 1e-6,
                           "Type 0 to Type 1 transition should capture infall Vvir");
  TEST_ASSERT_DOUBLE_EQUAL(workspace[0].infallVmax, 210.0, 1e-6,
                           "Type 0 to Type 1 transition should capture infall Vmax");

  galaxy_pool_destroy(pool);
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test    test_orphan_conversion_and_local_central
 * @brief   Non-main Type 0 source becomes a Type 2 orphan pointing to the subhalo-local central
 */
int test_orphan_conversion_and_local_central(void) {
  init_memory_system(0);
  initialize_error_handling(LOG_LEVEL_WARNING, NULL);

  struct Halo sources[2];
  struct GalaxyData source_galaxies[2];
  struct Halo workspace[4];
  struct InheritanceDescendant descendant = make_descendant(0);
  struct InheritanceProgenitorGalaxy progenitors[2];
  memset(workspace, 0, sizeof(workspace));
  init_source_halo(&sources[0], &source_galaxies[0], 1);
  init_source_halo(&sources[1], &source_galaxies[1], 0);

  progenitors[0].source = &sources[0];
  progenitors[0].source_time = 14.0;
  progenitors[0].is_main_branch = 1;
  progenitors[1].source = &sources[1];
  progenitors[1].source_time = 14.0;
  progenitors[1].is_main_branch = 0;

  struct GalaxyPool *pool = galaxy_pool_create(0);
  int64_t end = inherit_descendant_halos(pool, workspace, 0, 4, &descendant, progenitors, 2);

  TEST_ASSERT(end == 2, "Two non-merged progenitors should produce two halos");
  TEST_ASSERT(workspace[0].Type == 1, "Main Type 1 source should remain Type 1");
  TEST_ASSERT(workspace[1].Type == 2, "Non-main Type 0 source should become orphan");
  TEST_ASSERT_DOUBLE_EQUAL(workspace[1].deltaMvir, -100.0, 1e-6,
                           "Orphan deltaMvir should be negative previous Mvir");
  TEST_ASSERT_DOUBLE_EQUAL(workspace[1].Mvir, 0.0, 1e-6, "Orphan Mvir should be zero");
  TEST_ASSERT(workspace[1].Len == 0, "Orphan Len should be zero");
  TEST_ASSERT_DOUBLE_EQUAL(workspace[1].infallMvir, 100.0, 1e-6,
                           "Type 0 to Type 2 transition should capture infall Mvir");
  TEST_ASSERT(workspace[0].CentralHalo == 0 && workspace[1].CentralHalo == 0,
              "Type 2 orphan should point to the subhalo-local Type 1 central");

  galaxy_pool_destroy(pool);
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test    test_type3_skip_and_new_halo_creation
 * @brief   All-Type-3 central progenitor slice creates a fresh Type 0 halo
 */
int test_type3_skip_and_new_halo_creation(void) {
  init_memory_system(0);
  initialize_error_handling(LOG_LEVEL_WARNING, NULL);

  struct Halo source;
  struct GalaxyData source_galaxy;
  struct Halo workspace[2];
  struct InheritanceDescendant descendant = make_descendant(1);
  struct InheritanceProgenitorGalaxy progenitor;
  memset(workspace, 0, sizeof(workspace));
  init_source_halo(&source, &source_galaxy, 3);

  progenitor.source = &source;
  progenitor.source_time = 14.0;
  progenitor.is_main_branch = 1;

  struct GalaxyPool *pool = galaxy_pool_create(0);
  int64_t end = inherit_descendant_halos(pool, workspace, 0, 2, &descendant, &progenitor, 1);

  TEST_ASSERT(end == 1, "All-Type-3 central slice should create a new halo");
  TEST_ASSERT(workspace[0].Type == 0, "New central halo should be Type 0");
  TEST_ASSERT(workspace[0].SnapNum == descendant.current_snap - 1,
              "New halo SnapNum should preserve init_halo parity");
  TEST_ASSERT_DOUBLE_EQUAL(workspace[0].dT, descendant.new_halo_dt, 1e-6,
                           "New halo dT should come from descendant payload");
  TEST_ASSERT(workspace[0].UniqueGalaxyID == descendant.unique_galaxy_id,
              "New halo UniqueGalaxyID should be driver supplied");
  TEST_ASSERT(workspace[0].galaxy != NULL, "New halo should allocate galaxy data");
  TEST_ASSERT(generated_test_default_galaxy_properties_equal_init(workspace[0].galaxy),
              "New halo galaxy properties should use generated defaults");

  galaxy_pool_destroy(pool);
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test    test_type2_preserved_without_orphan_retransition
 * @brief   Existing Type 2 source is carried through unchanged without a re-orphan transition
 */
int test_type2_preserved_without_orphan_retransition(void) {
  init_memory_system(0);
  initialize_error_handling(LOG_LEVEL_WARNING, NULL);

  struct Halo sources[2];
  struct GalaxyData source_galaxies[2];
  struct Halo workspace[3];
  struct InheritanceDescendant descendant = make_descendant(0);
  struct InheritanceProgenitorGalaxy progenitors[2];
  memset(workspace, 0, sizeof(workspace));
  init_source_halo(&sources[0], &source_galaxies[0], 1);
  init_source_halo(&sources[1], &source_galaxies[1], 2);
  sources[1].Mvir = 75.0f;
  sources[1].deltaMvir = -25.0f;
  sources[1].Len = 0;

  progenitors[0].source = &sources[0];
  progenitors[0].source_time = 14.0;
  progenitors[0].is_main_branch = 1;
  progenitors[1].source = &sources[1];
  progenitors[1].source_time = 14.0;
  progenitors[1].is_main_branch = 0;

  struct GalaxyPool *pool = galaxy_pool_create(0);
  int64_t end = inherit_descendant_halos(pool, workspace, 0, 3, &descendant, progenitors, 2);

  TEST_ASSERT(end == 2, "Valid Type 1 + Type 2 slice should produce two halos");
  TEST_ASSERT(workspace[1].Type == 2, "Type 2 source should remain Type 2 without retransition");
  TEST_ASSERT_DOUBLE_EQUAL(workspace[1].Mvir, 75.0, 1e-6, "Type 2 source Mvir should be preserved");
  TEST_ASSERT_DOUBLE_EQUAL(workspace[1].deltaMvir, -25.0, 1e-6,
                           "Type 2 source deltaMvir should be preserved");
  TEST_ASSERT(workspace[1].Len == 0, "Type 2 source Len should be preserved");
  TEST_ASSERT(workspace[0].CentralHalo == 0 && workspace[1].CentralHalo == 0,
              "Preserved Type 2 should point to the local Type 1 central");

  galaxy_pool_destroy(pool);
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test    test_no_progenitor_central_creates_new_halo
 * @brief   Central subhalo with no progenitors creates one new Type 0 halo
 */
int test_no_progenitor_central_creates_new_halo(void) {
  init_memory_system(0);
  initialize_error_handling(LOG_LEVEL_WARNING, NULL);

  struct Halo workspace[1];
  struct InheritanceDescendant descendant = make_descendant(1);
  memset(workspace, 0, sizeof(workspace));

  struct GalaxyPool *pool = galaxy_pool_create(0);
  int64_t end = inherit_descendant_halos(pool, workspace, 0, 1, &descendant, NULL, 0);

  TEST_ASSERT(end == 1, "No-progenitor central subhalo should create one halo");
  TEST_ASSERT(workspace[0].Type == 0, "New no-progenitor halo should be Type 0");
  TEST_ASSERT(workspace[0].HaloNr == descendant.halo_nr,
              "New no-progenitor halo should use descendant halo number");
  TEST_ASSERT(workspace[0].SnapNum == descendant.current_snap - 1,
              "New no-progenitor halo should preserve SnapNum parity");
  TEST_ASSERT(workspace[0].UniqueGalaxyID == descendant.unique_galaxy_id,
              "New no-progenitor halo should use driver-supplied identity");
  TEST_ASSERT(workspace[0].CentralHalo == 0,
              "New no-progenitor halo should be its subhalo-local central");

  galaxy_pool_destroy(pool);
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test    test_no_progenitor_satellite_creates_none
 * @brief   Satellite subhalo with no progenitors produces no halos
 */
int test_no_progenitor_satellite_creates_none(void) {
  init_memory_system(0);
  initialize_error_handling(LOG_LEVEL_WARNING, NULL);

  struct Halo workspace[1];
  struct InheritanceDescendant descendant = make_descendant(0);
  memset(workspace, 0, sizeof(workspace));

  /* This call path allocates no galaxy, but inherit_descendant_halos requires
   * a live pool unconditionally (unlike free_unit_halos(), NULL is not a
   * legal "no galaxies allocated" signal here) — give it a real one. */
  struct GalaxyPool *pool = galaxy_pool_create(0);
  int64_t end = inherit_descendant_halos(pool, workspace, 0, 1, &descendant, NULL, 0);

  TEST_ASSERT(end == 0, "No-progenitor satellite subhalo should create no halo");

  galaxy_pool_destroy(pool);
  check_memory_leaks();
  return TEST_PASS;
}

/** @brief Main test runner */
/**
 * @test    test_halo_index_above_int32_is_carried_exactly
 * @brief   A descendant halo index above INT32_MAX reaches struct Halo.HaloNr unchanged
 *
 * A horizontal slab index can exceed int32, and the inheritance service is the
 * one place that copies the driver's index into every workspace halo. Both the
 * inherited-galaxy path and the new-central path are exercised.
 */
int test_halo_index_above_int32_is_carried_exactly(void) {
  init_memory_system(0);
  initialize_error_handling(LOG_LEVEL_WARNING, NULL);

  const int64_t wide_halo_nr = ((int64_t)1 << 32) + 7; /* 4294967303, above INT32_MAX */

  struct Halo source;
  struct GalaxyData source_galaxy;
  struct Halo workspace[2];
  struct InheritanceProgenitorGalaxy progenitor;
  memset(workspace, 0, sizeof(workspace));
  init_source_halo(&source, &source_galaxy, 0);
  progenitor.source = &source;
  progenitor.source_time = 14.0;
  progenitor.is_main_branch = 1;

  struct GalaxyPool *pool = galaxy_pool_create(0);

  struct InheritanceDescendant inherited = make_descendant(1);
  inherited.halo_nr = wide_halo_nr;
  int64_t end = inherit_descendant_halos(pool, workspace, 0, 2, &inherited, &progenitor, 1);
  TEST_ASSERT(end == 1, "Main branch progenitor should produce one workspace halo");
  TEST_ASSERT(workspace[0].HaloNr == wide_halo_nr,
              "An inherited galaxy must carry the full int64 descendant halo index");

  struct InheritanceDescendant created = make_descendant(1);
  created.halo_nr = wide_halo_nr + 1;
  end = inherit_descendant_halos(pool, workspace, 1, 2, &created, NULL, 0);
  TEST_ASSERT(end == 2, "No-progenitor central should create one halo after the first");
  TEST_ASSERT(workspace[1].HaloNr == wide_halo_nr + 1,
              "A new central must carry the full int64 descendant halo index");
  TEST_ASSERT(workspace[1].CentralHalo == 1,
              "The new central's subhalo-local central is its own workspace offset");

  galaxy_pool_destroy(pool);
  check_memory_leaks();
  return TEST_PASS;
}

/* Whether a halo holds the values `payload` gives it */
static int halo_holds_payload(const struct Halo *halo, const struct HaloInitPayload *payload) {
  for (int j = 0; j < 3; j++) {
    if (halo->Pos[j] != payload->Pos[j] || halo->Vel[j] != payload->Vel[j] ||
        halo->Spin[j] != payload->Spin[j]) {
      return 0;
    }
  }
  return halo->Len == payload->Len && halo->Mvir == payload->Mvir && halo->Rvir == payload->Rvir &&
         halo->Vvir == payload->Vvir && halo->Vmax == payload->Vmax &&
         halo->VelDisp == payload->VelDisp && halo->MostBoundID == payload->MostBoundID;
}

/**
 * @test    test_creation_rule_truth_table
 * @brief   descendant_gets_new_galaxy() for every combination of its inputs
 *
 * With the setting off a new galaxy needs no progenitor row and a FoF central; with it on,
 * no progenitor row. One row, several rows and more rows than an int holds all count as
 * "some": the count is int64, so a value with zero low 32 bits must not read as none.
 */
int test_creation_rule_truth_table(void) {
  const struct {
    int64_t progenitor_rows;
    int is_fof_central;
    int seed_all_subhalos;
    int expected;
    const char *label;
  } rows[] = {
      {0, 0, 0, 0, "off, no row, satellite"},
      {0, 1, 0, 1, "off, no row, central"},
      {1, 0, 0, 0, "off, one row, satellite"},
      {1, 1, 0, 0, "off, one row, central"},
      {5, 0, 0, 0, "off, five rows, satellite"},
      {5, 1, 0, 0, "off, five rows, central"},
      {(int64_t)1 << 32, 0, 0, 0, "off, 2^32 rows, satellite"},
      {(int64_t)1 << 32, 1, 0, 0, "off, 2^32 rows, central"},
      {0, 0, 1, 1, "on, no row, satellite"},
      {0, 1, 1, 1, "on, no row, central"},
      {1, 0, 1, 0, "on, one row, satellite"},
      {1, 1, 1, 0, "on, one row, central"},
      {5, 0, 1, 0, "on, five rows, satellite"},
      {5, 1, 1, 0, "on, five rows, central"},
      {(int64_t)1 << 32, 0, 1, 0, "on, 2^32 rows, satellite"},
      {(int64_t)1 << 32, 1, 1, 0, "on, 2^32 rows, central"},
  };

  for (size_t r = 0; r < sizeof(rows) / sizeof(rows[0]); r++) {
    TEST_ASSERT(descendant_gets_new_galaxy(rows[r].progenitor_rows, rows[r].is_fof_central,
                                           rows[r].seed_all_subhalos) == rows[r].expected,
                rows[r].label);
  }

  return TEST_PASS;
}

/**
 * @test    test_seeding_creates_one_galaxy_without_a_survivor
 * @brief   With the setting on, a halo with no surviving progenitor row gets exactly one new
 *          galaxy, central or satellite, and a halo with one gets none
 *
 * Rows: no progenitor; only Type 3 progenitors, which inheritance discards; and one surviving
 * Type 1 progenitor. The Type 3 workspace holds exactly the rows gathered, as the drivers
 * reserve it, so the new galaxy must fit in the place of a discarded row.
 */
int test_seeding_creates_one_galaxy_without_a_survivor(void) {
  const struct {
    int is_fof_central;
    int nprogenitors;
    int progenitor_type;
    int created;
    const char *label;
  } rows[] = {
      {1, 0, 0, 1, "central, no progenitor"},
      {0, 0, 0, 1, "satellite, no progenitor"},
      {1, 2, 3, 1, "central, only Type 3 progenitors"},
      {0, 2, 3, 1, "satellite, only Type 3 progenitors"},
      {1, 1, 1, 0, "central, one surviving progenitor"},
      {0, 1, 1, 0, "satellite, one surviving progenitor"},
  };

  init_memory_system(0);
  initialize_error_handling(LOG_LEVEL_WARNING, NULL);
  MimicConfig.SeedAllSubhalos = 1;

  for (size_t r = 0; r < sizeof(rows) / sizeof(rows[0]); r++) {
    struct Halo sources[2];
    struct GalaxyData source_galaxies[2];
    struct Halo workspace[2];
    struct InheritanceProgenitorGalaxy progenitors[2];
    struct InheritanceDescendant descendant = make_descendant(rows[r].is_fof_central);
    memset(workspace, 0, sizeof(workspace));
    for (int i = 0; i < 2; i++) {
      init_source_halo(&sources[i], &source_galaxies[i], rows[r].progenitor_type);
      progenitors[i].source = &sources[i];
      progenitors[i].source_time = 14.0;
      progenitors[i].is_main_branch = (i == 0);
    }
    const int64_t capacity = rows[r].nprogenitors > 0 ? rows[r].nprogenitors : 1;

    struct GalaxyPool *pool = galaxy_pool_create(0);
    int64_t end = inherit_descendant_halos(pool, workspace, 0, capacity, &descendant, progenitors,
                                           rows[r].nprogenitors);

    TEST_ASSERT(end == 1, rows[r].label);
    TEST_ASSERT(workspace[0].UniqueGalaxyID == (rows[r].created ? 111000222LL : 4444LL),
                rows[r].label);
    TEST_ASSERT(workspace[0].Type == (rows[r].is_fof_central ? 0 : 1), rows[r].label);
    TEST_ASSERT(workspace[0].CentralHalo == 0, rows[r].label);
    galaxy_pool_destroy(pool);
  }

  MimicConfig.SeedAllSubhalos = 0;
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test    test_seeded_satellite_row
 * @brief   A galaxy created on a satellite is a Type 1 row with unset infall values, the
 *          descendant's payload, identity and new_halo_dt, and the preceding snapshot's SnapNum
 */
int test_seeded_satellite_row(void) {
  init_memory_system(0);
  initialize_error_handling(LOG_LEVEL_WARNING, NULL);
  MimicConfig.SeedAllSubhalos = 1;

  struct Halo workspace[1];
  struct InheritanceDescendant descendant = make_descendant(0);
  memset(workspace, 0, sizeof(workspace));

  struct GalaxyPool *pool = galaxy_pool_create(0);
  int64_t end = inherit_descendant_halos(pool, workspace, 0, 1, &descendant, NULL, 0);

  TEST_ASSERT(end == 1, "A seeded satellite should be one row");
  TEST_ASSERT(workspace[0].Type == 1, "A galaxy created on a satellite should be Type 1");
  TEST_ASSERT(workspace[0].infallMvir == -1.0, "infallMvir should be unset");
  TEST_ASSERT(workspace[0].infallVvir == -1.0, "infallVvir should be unset");
  TEST_ASSERT(workspace[0].infallVmax == -1.0, "infallVmax should be unset");
  TEST_ASSERT(halo_holds_payload(&workspace[0], &descendant.halo_payload),
              "A seeded satellite should carry its own halo's payload");
  TEST_ASSERT(workspace[0].HaloNr == 42, "HaloNr should be the descendant's");
  TEST_ASSERT(workspace[0].UniqueGalaxyID == 111000222LL,
              "UniqueGalaxyID should be the descendant's");
  TEST_ASSERT(workspace[0].SnapNum == 4, "SnapNum should be the snapshot before the halo's");
  TEST_ASSERT_DOUBLE_EQUAL(workspace[0].dT, 2.5, 1e-6, "dT should be the descendant's new_halo_dt");
  TEST_ASSERT(workspace[0].galaxy != NULL, "A seeded satellite should have galaxy data");
  TEST_ASSERT(generated_test_default_galaxy_properties_equal_init(workspace[0].galaxy),
              "A seeded satellite's galaxy properties should be the generated defaults");

  galaxy_pool_destroy(pool);
  MimicConfig.SeedAllSubhalos = 0;
  check_memory_leaks();
  return TEST_PASS;
}

/**
 * @test    test_seeded_satellite_later_transitions
 * @brief   A seeded satellite that becomes a central is Type 0 with infall still unset, and
 *          records its values as a central when it becomes a satellite again
 *
 * Four descendants in a row: created as a satellite, satellite, central, satellite. Each has its
 * own mass and velocities, so the infall values at the end can only be the central's.
 */
int test_seeded_satellite_later_transitions(void) {
  const struct {
    int is_fof_central;
    double mvir, vvir, vmax;
    int type;
    double infall_mvir, infall_vvir, infall_vmax;
    const char *label;
  } steps[] = {
      {0, 150.0, 250.0, 300.0, 1, -1.0, -1.0, -1.0, "created as a satellite"},
      {0, 160.0, 260.0, 310.0, 1, -1.0, -1.0, -1.0, "still a satellite"},
      {1, 200.0, 280.0, 330.0, 0, -1.0, -1.0, -1.0, "becomes a central"},
      {0, 180.0, 270.0, 320.0, 1, 200.0, 280.0, 330.0, "becomes a satellite again"},
  };

  init_memory_system(0);
  initialize_error_handling(LOG_LEVEL_WARNING, NULL);
  MimicConfig.SeedAllSubhalos = 1;

  struct GalaxyPool *pool = galaxy_pool_create(0);
  struct Halo previous;
  memset(&previous, 0, sizeof(previous));
  for (size_t s = 0; s < sizeof(steps) / sizeof(steps[0]); s++) {
    struct Halo workspace[1];
    struct InheritanceDescendant descendant = make_descendant(steps[s].is_fof_central);
    struct InheritanceProgenitorGalaxy progenitor = {&previous, 14.0, 1};
    memset(workspace, 0, sizeof(workspace));
    descendant.unique_galaxy_id += (long long)s;
    descendant.virial_mass = descendant.halo_payload.Mvir = steps[s].mvir;
    descendant.virial_velocity = descendant.halo_payload.Vvir = steps[s].vvir;
    descendant.halo_payload.Vmax = steps[s].vmax;

    int64_t end =
        inherit_descendant_halos(pool, workspace, 0, 1, &descendant, &progenitor, s == 0 ? 0 : 1);

    TEST_ASSERT(end == 1, steps[s].label);
    TEST_ASSERT(workspace[0].UniqueGalaxyID == 111000222LL, steps[s].label);
    TEST_ASSERT(workspace[0].Type == steps[s].type, steps[s].label);
    TEST_ASSERT_DOUBLE_EQUAL(workspace[0].infallMvir, steps[s].infall_mvir, 1e-6, steps[s].label);
    TEST_ASSERT_DOUBLE_EQUAL(workspace[0].infallVvir, steps[s].infall_vvir, 1e-6, steps[s].label);
    TEST_ASSERT_DOUBLE_EQUAL(workspace[0].infallVmax, steps[s].infall_vmax, 1e-6, steps[s].label);
    previous = workspace[0];
  }

  galaxy_pool_destroy(pool);
  MimicConfig.SeedAllSubhalos = 0;
  check_memory_leaks();
  return TEST_PASS;
}

int main(void) {
  printf("%s", BLUE);
  printf("============================================================\n");
  printf("Test Suite: Inheritance Service\n");
  printf("============================================================\n");
  printf("%s\n", NC);

  initialize_error_handling(LOG_LEVEL_DEBUG, NULL);

  TEST_RUN(test_main_branch_deep_copy_and_reset);
  TEST_RUN(test_satellite_transition_captures_infall);
  TEST_RUN(test_orphan_conversion_and_local_central);
  TEST_RUN(test_type3_skip_and_new_halo_creation);
  TEST_RUN(test_type2_preserved_without_orphan_retransition);
  TEST_RUN(test_no_progenitor_central_creates_new_halo);
  TEST_RUN(test_no_progenitor_satellite_creates_none);
  TEST_RUN(test_halo_index_above_int32_is_carried_exactly);
  TEST_RUN(test_creation_rule_truth_table);
  TEST_RUN(test_seeding_creates_one_galaxy_without_a_survivor);
  TEST_RUN(test_seeded_satellite_row);
  TEST_RUN(test_seeded_satellite_later_transitions);

  TEST_SUMMARY();
  return TEST_RESULT();
}
