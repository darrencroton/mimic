/**
 * @file    sage26rate_cooling.h
 * @brief   The cooling law and the quantities it is made of, for the module that records them
 *
 * sage26rate_record_rates writes the cooling rate, the cooling times and the cooling radius of a
 * galaxy as the law has them at the end of the interval, so it calls the functions the law uses.
 * They are defined, with their equations, in sage26rate_cooling.c. They read their arguments and
 * the parameters that sage26rate_cooling_init() loaded, and change nothing, so they need that
 * module in the run.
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

/**
 * @brief x = m_p k T / Lambda(T, Z) at the virial temperature
 * @param gas     Mass of the reservoir (1e10 Msun/h), positive
 * @param metals  Mass of its metals (1e10 Msun/h)
 * @param Vvir    Virial velocity (km/s), positive
 * @param config  Run configuration (units)
 * @return        x in internal density times internal time
 */
double sage26rate_cooling_x(double gas, double metals, double Vvir,
                            const struct MimicConfig *config);

/** @brief rcool, the cooling radius of the hot gas (Mpc/h), for its x; needs the hot law to run */
double sage26rate_cooling_radius(const struct Halo *halo, double x,
                                 const struct MimicConfig *config);

/**
 * @brief c, the specific rate at which the hot gas would cool without heating
 * @param halo          The galaxy's halo; the law of the hot gas must run
 * @param rcool         Cooling radius of the hot gas (Mpc/h)
 * @param redshift      Redshift of the snapshot
 * @param config        Run configuration
 * @param stream_share  Output: the part of c that is the cold streams', from 0 to 1 (may be NULL)
 * @param inner_share   Output: the part of c from inside the cooling radius, likewise (may be NULL)
 * @return              c (1 / internal time)
 */
double sage26rate_cooling_unheated_rate(const struct Halo *halo, double rcool, double redshift,
                                        const struct MimicConfig *config, double *stream_share,
                                        double *inner_share);

/** @brief t_cool, the cooling time of the CGM (internal time); needs the CGM's law to run */
double sage26rate_cooling_cgm_time(const struct Halo *halo, const struct MimicConfig *config);

/** @brief t_ff, the free-fall time from Rvir (internal time); needs the CGM's law to run */
double sage26rate_cooling_free_fall_time(const struct Halo *halo, const struct MimicConfig *config);

#endif /* SAGE26RATE_COOLING_H */
