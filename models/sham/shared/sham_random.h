/**
 * @file    sham_random.h
 * @brief   Hashes and random numbers of the matching engine
 *
 * Every value is a pure function of the run seed, a name, an ID and, where they apply, a snapshot
 * number, a parameter and the number of the draw, so a draw never depends on the order of the rows,
 * on how they are divided between tasks or on what was drawn before. Hashes are formed on
 * unsigned 64-bit integers modulo 2^64, which a signed number enters by its two's-complement bits;
 * uniforms and Gaussians are doubles formed from them.
 *
 * - A tie key belongs to one ordering: the seed, the property ranked on and its parameter. The tie
 *   hash of a row's ID under it settles the order of rows with equal values.
 * - A stream belongs to one use of random numbers, by name, at one snapshot. The key of a row's ID
 *   in it gives that row's uniforms, numbered from 0, and its Gaussian.
 *
 * Header-only. It uses the C standard library alone and no Mimic header or global.
 */

#ifndef SHAM_RANDOM_H
#define SHAM_RANDOM_H

#include <math.h>
#include <stdint.h>
#include <string.h>

/** Name of the stream that scatters stellar masses */
#define SHAM_STREAM_STELLAR_MASS_SCATTER "stellar_mass.scatter"

/** Name of the stream that scatters black hole masses */
#define SHAM_STREAM_BLACK_HOLE_MASS_SCATTER "black_hole_mass.scatter"

/** Name of the stream that couples the black hole order to the order of the property ranked on */
#define SHAM_STREAM_BLACK_HOLE_MASS_COUPLING "black_hole_mass.coupling"

/** In place of a snapshot number: the stream gives an ID the same draws at every snapshot */
#define SHAM_STREAM_PERSISTENT UINT64_MAX

/** 2 pi, for the angle of the Box-Muller transform */
#define SHAM_RANDOM_TWO_PI 6.283185307179586476925286766559

/** @brief splitmix64 finaliser, a bijection of 64-bit integers (Steele, Lea and Flood 2014) */
static inline uint64_t sham_mix(uint64_t x) {
  x += UINT64_C(0x9e3779b97f4a7c15);
  x = (x ^ (x >> 30)) * UINT64_C(0xbf58476d1ce4e5b9);
  x = (x ^ (x >> 27)) * UINT64_C(0x94d049bb133111eb);
  return x ^ (x >> 31);
}

/** @brief Hash of an ASCII name, folded in byte by byte from zero */
static inline uint64_t sham_hash_name(const char *name) {
  uint64_t hash = 0;
  for (const char *c = name; *c != '\0'; c++) {
    hash = sham_mix(hash ^ (uint64_t)(unsigned char)*c);
  }
  return hash;
}

/** @brief The bits of a double as a tie key's parameter; -0.0 is read as 0.0, its equal */
static inline uint64_t sham_parameter_bits(double value) {
  const double positive_zero = (value == 0.0) ? 0.0 : value;
  uint64_t bits;
  memcpy(&bits, &positive_zero, sizeof(bits));
  return bits;
}

/**
 * @brief   Key of the tie hashes of one ordering
 *
 * @param   seed       Run seed
 * @param   property   Name of the property ranked on
 * @param   parameter  What tells two uses of the property apart: a snapshot number, a number's
 *                     sham_parameter_bits(), or 0 for a property without a parameter
 */
static inline uint64_t sham_tie_key(int64_t seed, const char *property, uint64_t parameter) {
  return sham_mix(sham_mix(sham_mix((uint64_t)seed) ^ sham_hash_name(property)) ^ parameter);
}

/** @brief Key of the tie hashes of the coupled order, which has no property and no parameter */
static inline uint64_t sham_coupling_tie_key(int64_t seed) {
  return sham_mix(sham_mix((uint64_t)seed) ^ sham_hash_name("coupling_tie"));
}

/**
 * @brief   Tie hash of an ID: equal values are ordered by it, ascending
 *
 * A bijection of the ID for a given key, so no two IDs share a hash.
 */
static inline int64_t sham_tie_hash(uint64_t tie_key, int64_t id) {
  return (int64_t)sham_mix(tie_key ^ (uint64_t)id);
}

/**
 * @brief   One named stream at one snapshot
 *
 * @param   seed      Run seed
 * @param   stream    Name of the stream
 * @param   snapshot  Snapshot number, or SHAM_STREAM_PERSISTENT
 * @return  The stream, for sham_stream_key()
 */
static inline uint64_t sham_stream(int64_t seed, const char *stream, uint64_t snapshot) {
  return sham_mix(sham_mix(sham_mix((uint64_t)seed) ^ sham_hash_name(stream)) ^ snapshot);
}

/** @brief Key of one ID's draws in a stream */
static inline uint64_t sham_stream_key(uint64_t stream, int64_t id) {
  return sham_mix(stream ^ (uint64_t)id);
}

/**
 * @brief   Map 64 random bits to a double strictly inside (0, 1)
 *
 * The top 52 bits, centred in their cell. Sum and product are exact, so the extremes are 2^-53 and
 * 1 - 2^-53.
 */
static inline double sham_uniform_from_bits(uint64_t bits) {
  return ((double)(bits >> 12) + 0.5) * 0x1.0p-52;
}

/** @brief Uniform deviate number @p index of a key, strictly inside (0, 1) */
static inline double sham_uniform(uint64_t key, uint64_t index) {
  return sham_uniform_from_bits(sham_mix(key ^ sham_mix(index)));
}

/** @brief The standard Gaussian deviate of a key, from its uniforms 0 and 1 (Box and Muller 1958)
 */
static inline double sham_gaussian(uint64_t key) {
  const double u0 = sham_uniform(key, 0);
  const double u1 = sham_uniform(key, 1);
  return sqrt(-2.0 * log(u0)) * cos(SHAM_RANDOM_TWO_PI * u1);
}

#endif /* SHAM_RANDOM_H */
