/**
 * @file    sage_regime_draws.h
 * @brief   The uniform deviates a sage26rate galaxy keeps for its life: the CGM/hot regime draw and
 *          the feedback-free-burst draw, each a SplitMix64 hash of a halo's MostBoundID
 *
 * Every galaxy carries two draws, RegimeDraw (stream 2) and FFBDraw (stream 3). Each is
 * halo_uniform of the MostBoundID and the snapshot of the halo that created the galaxy, set the
 * first time its classifier sees the row (sage26rate_determine_regime and
 * sage26rate_determine_ffb_regime) and carried unchanged by whole-record inheritance. A draw is a
 * pure function of data one halo owns, so it does not depend on traversal order, the driver, the
 * MPI rank or how many galaxies the run has created, merged or disrupted, and no process-global
 * stream is read.
 *
 * halo_uniform, in unsigned 64-bit wrapping arithmetic:
 *
 *   x  = (uint64)MostBoundID ^ ((uint64)(uint32)snapnum * 0x9E3779B97F4A7C15)
 *                            ^ ((uint64)(uint32)stream  * 0xD1B54A32D192ED03)
 *   x += 0x9E3779B97F4A7C15
 *   x  = (x ^ (x >> 30)) * 0xBF58476D1CE4E5B9
 *   x  = (x ^ (x >> 27)) * 0x94D049BB133111EB
 *   x ^= x >> 31
 *   u  = ((double)(x >> 11) + 0.5) * 2^-53
 *
 * A negative MostBoundID keeps its two's-complement bits and the snapshot is cast through
 * uint32. There is no endpoint correction: the largest 53-bit value plus one half rounds to 2^53,
 * so u is in (0, 1] and the unset sentinel, -1, is never a draw. The mapping is frozen: a change
 * moves every regime and FFB classification.
 *
 * Header-only and private to models/sage26rate; it is not framework API. The reference vectors are
 * asserted bit for bit by _tests/test_unit_sage_regime_draws.c.
 *
 * Reference: Steele, Lea & Flood (2014), SplitMix64
 *
 * Physics from SAGE26 (MIT; Copyright (c) 2019-2026 Semi-Analytic Galaxy Evolution (SAGE)); see
 * models/sage26rate/LICENSE-SAGE26.
 */

#ifndef MIMIC_SHARED_SAGE_REGIME_DRAWS_H
#define MIMIC_SHARED_SAGE_REGIME_DRAWS_H

#include <stdint.h>

/** The stream of the CGM/hot regime draw (RegimeDraw) */
#define MIMIC_SAGE_DRAW_STREAM_REGIME 2
/** The stream of the feedback-free-burst draw (FFBDraw) */
#define MIMIC_SAGE_DRAW_STREAM_FFB 3

/** The value RegimeDraw and FFBDraw hold before their draw is set; no draw takes it */
#define MIMIC_SAGE_DRAW_UNSET (-1.0)

/** SplitMix64's golden increment, and the multipliers of the snapshot and stream terms */
#define MIMIC_SAGE_DRAW_GOLDEN 0x9E3779B97F4A7C15ULL
#define MIMIC_SAGE_DRAW_STREAM_MULT 0xD1B54A32D192ED03ULL
/** SplitMix64's two finaliser multipliers */
#define MIMIC_SAGE_DRAW_MIX1 0xBF58476D1CE4E5B9ULL
#define MIMIC_SAGE_DRAW_MIX2 0x94D049BB133111EBULL

/**
 * @brief   The deviate of 64 hashed bits: ((x >> 11) + 0.5) * 2^-53, rounded to a double
 *
 * @param   x  The bits from mimic_sage_halo_uniform_bits
 * @return  The deviate, in (0, 1]; the largest 53-bit value gives exactly 1.0 and 2^52 exactly 0.5
 */
static inline double mimic_sage_uniform_from_bits(const uint64_t x) {
  return ((double)(x >> 11) + 0.5) * (1.0 / 9007199254740992.0); /* 2^-53 */
}

/**
 * @brief   The 64 hashed bits of a halo's MostBoundID, a snapshot and a stream
 *
 * @param   most_bound_id  The halo's MostBoundID
 * @param   snapnum        The halo's snapshot, as the tree numbers it
 * @param   stream         MIMIC_SAGE_DRAW_STREAM_REGIME or MIMIC_SAGE_DRAW_STREAM_FFB
 * @return  x after the final xorshift, before the deviate's >> 11
 */
static inline uint64_t mimic_sage_halo_uniform_bits(const long long most_bound_id,
                                                    const int snapnum, const int stream) {
  uint64_t x = (uint64_t)most_bound_id ^ ((uint64_t)(uint32_t)snapnum * MIMIC_SAGE_DRAW_GOLDEN) ^
               ((uint64_t)(uint32_t)stream * MIMIC_SAGE_DRAW_STREAM_MULT);
  x += MIMIC_SAGE_DRAW_GOLDEN;
  x = (x ^ (x >> 30)) * MIMIC_SAGE_DRAW_MIX1;
  x = (x ^ (x >> 27)) * MIMIC_SAGE_DRAW_MIX2;
  x ^= x >> 31;
  return x;
}

/**
 * @brief   The uniform deviate of a halo's MostBoundID, a snapshot and a stream
 *
 * @param   most_bound_id  The halo's MostBoundID
 * @param   snapnum        The halo's snapshot, as the tree numbers it
 * @param   stream         MIMIC_SAGE_DRAW_STREAM_REGIME or MIMIC_SAGE_DRAW_STREAM_FFB
 * @return  The deviate, in (0, 1]
 */
static inline double mimic_sage_halo_uniform(const long long most_bound_id, const int snapnum,
                                             const int stream) {
  return mimic_sage_uniform_from_bits(mimic_sage_halo_uniform_bits(most_bound_id, snapnum, stream));
}

#endif /* MIMIC_SHARED_SAGE_REGIME_DRAWS_H */
