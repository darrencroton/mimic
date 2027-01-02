/**
 * @file    sage26rate_cooling.h
 * @brief   The cooling law and the quantities it is made of, for the modules that use them
 *
 * sage26rate_remember_heating keeps the largest heating radius a galaxy has reached, so it needs
 * the radius that the law gives. sage26rate_record_rates writes the cooling rate and its parts, the
 * cooling times and the cooling radius of a galaxy as the law has them at the end of the interval.
 * The functions are defined, with their equations, in sage26rate_cooling.c. They read their
 * arguments and what sage26rate_cooling_init() loaded, and change nothing, so they need that module
 * in the run.
 */

#ifndef SAGE26RATE_COOLING_H
#define SAGE26RATE_COOLING_H

#include "core/module_interface.h"
#include "types.h"

/** @brief The law: one specific rate per transfer (see struct Module.rates) */
int sage26rate_cooling_rates(const struct RateContext *ctx, const struct Halo *halo,
                             double *coefficients);

/** @brief Whether the law of the hot gas runs: there is hot gas, and Rvir and Vvir are positive */
int sage26rate_cooling_hot_law_runs(const struct Halo *halo);

/** @brief Whether the law of the CGM runs: there is CGM, and Mvir, Rvir and Vvir are positive */
int sage26rate_cooling_cgm_law_runs(const struct Halo *halo);

/** The law of the hot gas at one state of a galaxy; all 0 where it does not run */
struct HotGasLaw {
  double streams;        /**< Hot gas to cold gas in cold streams, specific rate
                              (1 / internal time); heating does not reduce it */
  double radiative;      /**< Hot gas to cold gas by radiative cooling, heating included, specific
                              rate (1 / internal time) */
  double accretion;      /**< Hot gas to the black hole, specific rate (1 / internal time) */
  double heating_radius; /**< s, the radius that the present heating supports (Mpc/h); it does not
                              depend on Rheat */
  double cooling_radius; /**< rcool (Mpc/h) */
};

/**
 * @brief The law of the hot gas at the state a galaxy is in
 * @param halo      The galaxy and its halo, with the heating radius Rheat it remembers
 * @param redshift  Redshift of the snapshot, for the cold streams
 * @param config    Run configuration (units, cosmology)
 * @return          The three specific rates and the two radii
 */
struct HotGasLaw sage26rate_cooling_hot_gas_law(const struct Halo *halo, double redshift,
                                                const struct MimicConfig *config);

/** @brief t_cool, the cooling time of the CGM (internal time); needs the CGM's law to run */
double sage26rate_cooling_cgm_time(const struct Halo *halo, const struct MimicConfig *config);

/** @brief t_ff, the free-fall time from Rvir (internal time); needs the CGM's law to run */
double sage26rate_cooling_free_fall_time(const struct Halo *halo, const struct MimicConfig *config);

#endif /* SAGE26RATE_COOLING_H */
