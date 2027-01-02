/**
 * @file    sage26rate_star_formation.h
 * @brief   The mass loading of the star formation law, for the modules that also need it
 *
 * The supernovae reheat eta units of cold gas per unit of stars formed, in a feedback-free burst at
 * most FFBMaxMassLoading. sage26rate_metal_yield limits the metals that leave the disc by that gas,
 * and sage26rate_record_rates writes eta as MassLoading. Its equation is in
 * sage26rate_star_formation.c. The function reads its arguments and the parameters that
 * sage26rate_star_formation_init() loaded, and changes nothing, so it needs that module in the run.
 */

#ifndef SAGE26RATE_STAR_FORMATION_H
#define SAGE26RATE_STAR_FORMATION_H

#include "types.h"

/**
 * @brief eta, the gas reheated per unit of stars formed
 * @param halo      The galaxy's own halo; the FFBRegime of its galaxy says whether it is in a burst
 * @param redshift  Redshift of the snapshot
 * @return          eta (dimensionless); 0 where Vvir is not positive
 */
double sage26rate_star_formation_mass_loading(const struct Halo *halo, double redshift);

#endif /* SAGE26RATE_STAR_FORMATION_H */
