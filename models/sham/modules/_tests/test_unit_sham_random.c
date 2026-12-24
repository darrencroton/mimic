/**
 * @file    test_unit_sham_random.c
 * @brief   Unit tests for the matching engine's hashes and random numbers (shared/sham_random.h)
 *
 * The expected hashes, keys and deviates come from a separate Python program that writes the same
 * definitions with unbounded integers reduced modulo 2^64 after every sum and product:
 *
 *   mix(x):  x += 0x9e3779b97f4a7c15; x = (x ^ x >> 30) * 0xbf58476d1ce4e5b9
 *            x = (x ^ x >> 27) * 0x94d049bb133111eb; x ^ x >> 31
 *   name(s): h = 0, then h = mix(h ^ b) for each byte b
 *   tie key: mix(mix(mix(seed) ^ name(property)) ^ parameter); tie hash: mix(key ^ ID), signed
 *   stream key: mix(mix(mix(mix(seed) ^ name(stream)) ^ snapshot) ^ ID)
 *   uniform i: ((mix(key ^ mix(i)) >> 12) + 0.5) / 2^52
 *   Gaussian:  sqrt(-2 ln u_0) cos(2 pi u_1)
 */

#include "framework/test_framework.h"

#include <stdint.h>

/* Shared SHAM test fixture boilerplate (counters) */
#include "modules/_tests/sham_test_fixtures.h"

#include "shared/sham_random.h"

#define COUNT(array) (sizeof(array) / sizeof((array)[0]))

/** Run seed of every case that does not give its own */
#define SEED 42

/**
 * @test   test_mix_is_splitmix64
 * @brief  The first outputs of the published generator for seed 0
 *
 * The generator adds 0x9e3779b97f4a7c15 to its state before each output, so its second output is
 * the hash of that increment.
 */
int test_mix_is_splitmix64(void) {
  TEST_ASSERT(sham_mix(0) == UINT64_C(0xe220a8397b1dcdaf), "first output for seed 0");
  TEST_ASSERT(sham_mix(UINT64_C(0x9e3779b97f4a7c15)) == UINT64_C(0x6e789e6aa1b965f4),
              "second output for seed 0");
  TEST_ASSERT(sham_mix(1) == UINT64_C(0x910a2dec89025cc1), "first output for seed 1");
  return TEST_PASS;
}

/**
 * @test   test_names
 * @brief  Hashes of names, the empty one included
 */
int test_names(void) {
  static const struct {
    const char *name;
    uint64_t hash;
  } cases[] = {
      {"", 0},
      {"a", UINT64_C(0x4f5da978776a9db1)},
      {"vpeak", UINT64_C(0xb9d4274f403e2663)},
      {SHAM_STREAM_STELLAR_MASS_SCATTER, UINT64_C(0x5c6c0d1fb922f801)},
      {SHAM_STREAM_BLACK_HOLE_MASS_SCATTER, UINT64_C(0x0533bf624d7a340f)},
      {SHAM_STREAM_BLACK_HOLE_MASS_COUPLING, UINT64_C(0xd89637d6621531ce)},
  };
  for (size_t i = 0; i < COUNT(cases); i++) {
    if (sham_hash_name(cases[i].name) != cases[i].hash) {
      TEST_ASSERT(0, cases[i].name);
    }
  }
  return TEST_PASS;
}

/**
 * @test   test_tie_hashes
 * @brief  Tie hashes by seed, property, parameter and ID, with negative seeds and IDs
 */
int test_tie_hashes(void) {
  static const int64_t ids[3] = {1, 2, -5};
  const struct {
    const char *name;
    uint64_t key;
    int64_t hash[3];
  } cases[] = {
      {"vpeak",
       sham_tie_key(SEED, "vpeak", 0),
       {INT64_C(4886352510503532581), INT64_C(555215525874715236), INT64_C(2629943110004284275)}},
      {"mass at snapshot 17",
       sham_tie_key(SEED, "mass_at_epoch", 17),
       {INT64_C(-5367567907519378044), INT64_C(-3835333724948772381),
        INT64_C(6258057500494897793)}},
      {"alpha = 0.57",
       sham_tie_key(SEED, "valpha", sham_parameter_bits(0.57)),
       {INT64_C(8395526914002624947), INT64_C(4020913448713297251), INT64_C(-1430302766417497480)}},
      {"seed -1",
       sham_tie_key(-1, "vpeak", 0),
       {INT64_C(3324308324552120342), INT64_C(-1659533712344748857), INT64_C(1613504774484047646)}},
      {"the coupled order",
       sham_coupling_tie_key(SEED),
       {INT64_C(3291236888860311250), INT64_C(7515274788623661411), INT64_C(-1967582285692957717)}},
  };
  for (size_t i = 0; i < COUNT(cases); i++) {
    for (size_t k = 0; k < COUNT(ids); k++) {
      if (sham_tie_hash(cases[i].key, ids[k]) != cases[i].hash[k]) {
        TEST_ASSERT(0, cases[i].name);
      }
    }
  }
  TEST_ASSERT(sham_parameter_bits(1.0) == UINT64_C(0x3ff0000000000000), "the bits of 1.0");
  TEST_ASSERT(sham_parameter_bits(-0.0) == 0, "-0.0 is read as 0.0");
  return TEST_PASS;
}

/**
 * @test   test_streams
 * @brief  Keys, uniforms and Gaussians by stream, snapshot and ID, persistent streams included
 */
int test_streams(void) {
  static const struct {
    const char *stream;
    uint64_t snapshot;
    int64_t id;
    uint64_t key;
    double uniform[2];
    double gaussian;
  } cases[] = {
      {SHAM_STREAM_STELLAR_MASS_SCATTER,
       49,
       123456789,
       UINT64_C(0x646c8ad40eb0add1),
       {0.95400477967076858, 0.83017642587219942},
       0.14813689715930092},
      {SHAM_STREAM_STELLAR_MASS_SCATTER,
       50,
       123456789,
       UINT64_C(0x8d2b5d46bb195ea8),
       {0.55880229873835952, 0.25887590419089068},
       -0.060135194734323806},
      {SHAM_STREAM_STELLAR_MASS_SCATTER,
       SHAM_STREAM_PERSISTENT,
       123456789,
       UINT64_C(0xb4be2a0abdc817d3),
       {0.2545310731597098, 0.27412235023868281},
       -0.24977343048185471},
      {SHAM_STREAM_BLACK_HOLE_MASS_SCATTER,
       49,
       -5,
       UINT64_C(0xde1fe856ff33439f),
       {0.45280287796899887, 0.79477215352261299},
       0.34946523358124271},
      {SHAM_STREAM_BLACK_HOLE_MASS_COUPLING,
       50,
       123456789,
       UINT64_C(0xd5da4f3b0b56c43a),
       {0.081265232155845912, 0.034481122281212584},
       2.1881742527046364},
  };
  for (size_t i = 0; i < COUNT(cases); i++) {
    const uint64_t stream = sham_stream(SEED, cases[i].stream, cases[i].snapshot);
    const uint64_t key = sham_stream_key(stream, cases[i].id);
    if (key != cases[i].key || sham_uniform(key, 0) != cases[i].uniform[0] ||
        sham_uniform(key, 1) != cases[i].uniform[1] ||
        !(fabs(sham_gaussian(key) - cases[i].gaussian) <= 1.0e-14)) {
      fprintf(stderr, "row %zu: key %#llx uniforms %.17g %.17g Gaussian %.17g\n", i,
              (unsigned long long)key, sham_uniform(key, 0), sham_uniform(key, 1),
              sham_gaussian(key));
      TEST_ASSERT(0, cases[i].stream);
    }
  }
  return TEST_PASS;
}

/**
 * @test   test_uniforms_stay_inside
 * @brief  The extreme bit patterns give 2^-53 and 1 - 2^-53, not 0 and 1
 */
int test_uniforms_stay_inside(void) {
  TEST_ASSERT(sham_uniform_from_bits(0) == 0x1.0p-53, "all bits clear");
  TEST_ASSERT(sham_uniform_from_bits(UINT64_MAX) == 1.0 - 0x1.0p-53, "all bits set");
  TEST_ASSERT(sham_uniform_from_bits(UINT64_MAX) < 1.0, "all bits set stays below one");
  TEST_ASSERT(sham_uniform_from_bits(UINT64_C(1) << 63) == 0.5 + 0x1.0p-53, "the middle cell");
  return TEST_PASS;
}

int main(void) {
  printf("%s", BLUE);
  printf("============================================================\n");
  printf("Test Suite: shared SHAM hashes and random numbers\n");
  printf("============================================================\n");
  printf("%s", NC);

  TEST_RUN(test_mix_is_splitmix64);
  TEST_RUN(test_names);
  TEST_RUN(test_tie_hashes);
  TEST_RUN(test_streams);
  TEST_RUN(test_uniforms_stay_inside);

  TEST_SUMMARY();
  return TEST_RESULT();
}
