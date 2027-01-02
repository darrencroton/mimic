/**
 * @file    test_unit_sage_regime_draws.c
 * @brief   Tests of shared/sage_regime_draws.h, SAGE26's halo_uniform
 *
 * Every expectation is a frozen vector: the deviates SAGE26's own halo_uniform, copied verbatim
 * and compiled in a scratch program, returns for the listed (MostBoundID, snapshot, stream).
 *
 * - test_halo_uniform_vectors: twelve vectors, bit for bit, covering both streams, snapshot 0, a
 *   negative MostBoundID, the extreme IDs and a negative snapshot, whose (uint32_t) conversion
 *   the result depends on
 * - test_halo_uniform_streams_differ: the two regime streams give different deviates for the
 *   same halo and snapshot, so a galaxy's CGM and FFB draws are independent
 * - test_deviate_mapping_endpoints: the bits-to-deviate mapping sends the largest 53-bit value
 *   to exactly 1.0 (2^53 - 1 + 0.5 rounds to 2^53) and 2^52 to exactly 0.5 (the sum ties and
 *   rounds to even), the lowest to 2^-54
 * - test_halo_uniform_range: every vector lies in (0, 1] and is never the unset sentinel
 */

#include "../../../../tests/framework/test_framework.h"
#include "include/globals.h"
#include "util/error.h"

#include <stdint.h>
#include <stdio.h>

#include "shared/sage_regime_draws.h"

/* Shared sage26rate test fixture boilerplate (counters, config reset, log capture) */
#include "modules/_tests/sage_test_fixtures.h"

struct draw_vector {
  long long id;
  int snapshot;
  int stream;
  uint64_t deviate_bits; /* the IEEE-754 bits of SAGE26's deviate */
};

static const struct draw_vector VECTORS[] = {
    {0LL, 0, 2, 0x3fce2db343a5cf46ULL},
    {0LL, 0, 3, 0x3fb8330d235a798cULL},
    {1LL, 63, 2, 0x3fe0e88b5086ccacULL},
    {-1LL, 63, 3, 0x3fe588242da6467aULL},
    {-4294967296LL, 0, 2, 0x3fcf1f55f10a8c72ULL},
    {123456789012LL, 16, 3, 0x3fd61ce84452c0a7ULL},
    {-987654321098LL, 37, 2, 0x3fcb98661ed7dafeULL},
    {9223372036854775807LL, 0, 3, 0x3fe7429de426bdceULL},
    {(-9223372036854775807LL - 1), 255, 2, 0x3fd9d07c86db424bULL},
    {4000000000000LL, 1, 3, 0x3febbf15ab7a94c6ULL},
    {5LL, -1, 2, 0x3fed949b8a2d6514ULL},
    {5LL, -1, 3, 0x3fd633e4a4463413ULL},
};
#define NUM_VECTORS (sizeof(VECTORS) / sizeof(VECTORS[0]))

/**
 * @test    test_halo_uniform_vectors
 * @brief   The package's halo_uniform equals SAGE26's bit for bit on every vector
 */
int test_halo_uniform_vectors(void) {
  for (size_t k = 0; k < NUM_VECTORS; k++) {
    const double u = mimic_sage_halo_uniform(VECTORS[k].id, VECTORS[k].snapshot, VECTORS[k].stream);
    printf("\n  (%lld, %d, stream %d): deviate bits 0x%016llx", VECTORS[k].id, VECTORS[k].snapshot,
           VECTORS[k].stream, (unsigned long long)double_bits(u));
    TEST_ASSERT(double_bits(u) == VECTORS[k].deviate_bits,
                "the deviate must equal SAGE26's halo_uniform bit for bit");
  }
  return TEST_PASS;
}

/**
 * @test    test_halo_uniform_streams_differ
 * @brief   The regime and FFB streams of one halo and snapshot give different deviates
 */
int test_halo_uniform_streams_differ(void) {
  const long long ids[] = {0LL, 1LL, -1LL, 123456789012LL};
  for (size_t k = 0; k < sizeof(ids) / sizeof(ids[0]); k++) {
    const double regime = mimic_sage_halo_uniform(ids[k], 63, MIMIC_SAGE_DRAW_STREAM_REGIME);
    const double ffb = mimic_sage_halo_uniform(ids[k], 63, MIMIC_SAGE_DRAW_STREAM_FFB);
    TEST_ASSERT(regime != ffb, "the two streams must not give one deviate");
  }
  TEST_ASSERT(MIMIC_SAGE_DRAW_STREAM_REGIME == 2 && MIMIC_SAGE_DRAW_STREAM_FFB == 3,
              "the streams must be SAGE26's 2 and 3");
  return TEST_PASS;
}

/**
 * @test    test_deviate_mapping_endpoints
 * @brief   The mapping's upper endpoint is exactly 1.0, 2^52 gives exactly 0.5 and 0 gives 2^-54
 */
int test_deviate_mapping_endpoints(void) {
  const uint64_t largest = (UINT64_C(1) << 53) - 1; /* the largest value of x >> 11 */
  TEST_ASSERT(mimic_sage_uniform_from_bits(largest << 11) == 1.0,
              "the largest 53-bit value must give exactly 1.0");
  TEST_ASSERT(mimic_sage_uniform_from_bits(UINT64_MAX) == 1.0,
              "all bits set must give exactly 1.0");
  TEST_ASSERT(mimic_sage_uniform_from_bits(UINT64_C(1) << 63) == 0.5,
              "2^52 in the top 53 bits must give exactly 0.5");
  TEST_ASSERT(mimic_sage_uniform_from_bits(0) == 0x1.0p-54, "zero bits must give 2^-54");
  /* The same expression written out, as a check on the mapping itself */
  TEST_ASSERT(((double)largest + 0.5) * (1.0 / 9007199254740992.0) == 1.0,
              "(2^53 - 1 + 0.5) * 2^-53 must round to exactly 1.0");
  TEST_ASSERT(((double)(UINT64_C(1) << 52) + 0.5) * (1.0 / 9007199254740992.0) == 0.5,
              "(2^52 + 0.5) * 2^-53 must be exactly 0.5");
  return TEST_PASS;
}

/**
 * @test    test_halo_uniform_range
 * @brief   Every vector lies in (0, 1] and differs from the unset sentinel
 */
int test_halo_uniform_range(void) {
  for (size_t k = 0; k < NUM_VECTORS; k++) {
    const double u = mimic_sage_halo_uniform(VECTORS[k].id, VECTORS[k].snapshot, VECTORS[k].stream);
    TEST_ASSERT(u > 0.0 && u <= 1.0, "a draw must lie in (0, 1]");
    TEST_ASSERT(u != MIMIC_SAGE_DRAW_UNSET, "a draw must never equal the unset sentinel");
  }
  return TEST_PASS;
}

int main(void) {
  printf("%s", BLUE);
  printf("============================================================\n");
  printf("Test Suite: sage_regime_draws.h (halo_uniform)\n");
  printf("============================================================\n");
  printf("%s", NC);

  initialize_error_handling(LOG_LEVEL_WARNING, NULL);

  TEST_RUN(test_halo_uniform_vectors);
  TEST_RUN(test_halo_uniform_streams_differ);
  TEST_RUN(test_deviate_mapping_endpoints);
  TEST_RUN(test_halo_uniform_range);

  TEST_SUMMARY();
  return TEST_RESULT();
}
