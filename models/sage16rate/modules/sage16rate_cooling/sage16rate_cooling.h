/**
 * @file    sage16rate_cooling.h
 * @brief   The law of cooling and the radio mode, for the module that remembers its heating radius
 *
 * sage16rate_remember_heating keeps the largest heating radius a galaxy has reached, so it needs
 * the radius that the law gives. The function is defined, with its equations, in
 * sage16rate_cooling.c.
 */

#ifndef SAGE16RATE_COOLING_H
#define SAGE16RATE_COOLING_H

#include "types.h"

/** The law at one state of a galaxy; all 0 where Hot, Rvir, Vvir, rcool or C is not positive */
struct CoolingLaw {
  double cooling;        /**< Hot gas to cold gas, specific rate (1 / internal time) */
  double accretion;      /**< Hot gas to the black hole, specific rate (1 / internal time) */
  double heating_radius; /**< s, the radius that the present heating supports (Mpc/h); it does not
                              depend on Rheat */
};

/**
 * @brief The law at the state a galaxy is in
 *
 * Reads its arguments, the parameters and the tables that sage16rate_cooling_init() loaded, and
 * changes nothing.
 *
 * @param halo    The galaxy and its halo, with the heating radius Rheat it remembers
 * @param config  Run configuration (units)
 * @return        Both specific rates and the heating radius
 */
struct CoolingLaw sage16rate_cooling_law(const struct Halo *halo, const struct MimicConfig *config);

#endif /* SAGE16RATE_COOLING_H */
