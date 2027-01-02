// clang-format off: the table of symbols below keeps its columns
/**
 * @file sage_h2_physics.h
 * @brief The molecular gas of a galaxy's cold disc, from the pressure at its midplane
 *
 * Gas turns molecular where the disc's own weight presses on it. The cold gas lies in an
 * exponential disc of scale radius r_d, cut into 25 annuli out to 5 r_d, and in each of them the
 * pressure P_i sets the ratio R_i of molecular to atomic gas:
 *
 *     M_H2 = 0.74 * Cold * sum over i of w_i * f_i
 *     w_i  = 0.2 * x_i * exp(-x_i)                   with  x_i = 0.1 + 0.2 i,  i = 0 .. 24
 *     f_i  = R_i / (1 + R_i)
 *     R_i  = (P_i / 4.3e4)^0.92
 *     P_i  = 272 * Sg_i * sqrt(max(Ss_i, 0.1)) * 8 / sqrt(h_s)
 *     Sg_i = Cold / (2 pi r_d^2) * exp(-x_i)
 *     Ss_i = Stars_d / (2 pi r_d^2) * exp(-x_i)
 *     log10 h_s = -0.23 + 0.8 * log10 r_d
 *
 * Symbols:
 *     M_H2         molecular hydrogen of the disc [1e10 Msun/h]
 *     Cold         ColdGas of the galaxy [1e10 Msun/h, in Sg_i Msun]
 *     Stars_d      its stars outside the bulge [Msun]
 *     0.74         hydrogen fraction of the cold gas [dimensionless]
 *     x_i          mean radius of annulus i in units of r_d [dimensionless]
 *     w_i          fraction of the gas in annulus i; the 25 add up to less than 1 [dimensionless]
 *     f_i          molecular fraction of the hydrogen in annulus i [dimensionless]
 *     R_i          ratio of molecular to atomic gas in annulus i [dimensionless]
 *     P_i          pressure at the midplane, over Boltzmann's constant [K cm^-3]
 *     4.3e4, 0.92  pressure at which the two are equal [K cm^-3], and slope of the relation
 *     Sg_i, Ss_i   surface density of the gas and of the stars [Msun/pc^2]; the stars' is not taken
 *                  below 0.1, so a disc without stars has a pressure too
 *     8            velocity dispersion of the gas [km/s]
 *     h_s          scale height of the stars [pc]
 *     r_d          DiskScaleRadius of the galaxy [pc]
 *
 * M_H2 is at most 0.74 * Cold, because the weights add up to less than 1 and no f_i exceeds 1.
 *
 * Reference: Blitz & Rosolowsky (2006)
 *
 * Physics from SAGE26 (MIT; Copyright (c) 2019-2026 Semi-Analytic Galaxy Evolution (SAGE)); see
 * models/sage26rate/LICENSE-SAGE26.
 */
// clang-format on

#ifndef MIMIC_SHARED_SAGE_H2_PHYSICS_H
#define MIMIC_SHARED_SAGE_H2_PHYSICS_H

#include <math.h>

#include "types.h"
#include "shared/sage_constants.h"
#include "shared/sage_exp10.h"

/** The annuli, and their width in disc scale radii */
#define MIMIC_SAGE_H2_ANNULI 25
#define MIMIC_SAGE_H2_ANNULUS_WIDTH 0.2

/**
 * @brief M_H2, the molecular hydrogen of a galaxy's cold disc
 *
 * @param galaxy    Reads ColdGas, StellarMass, BulgeMass and DiskScaleRadius; writes nothing
 * @param hubble_h  Hubble parameter
 * @return          M_H2 (1e10 Msun/h), from 0 to 0.74 * ColdGas; 0 without cold gas or without a
 *                  disc radius
 */
static inline double mimic_sage_molecular_gas(const struct GalaxyData *galaxy,
                                              const double hubble_h) {
  const double cold = galaxy->ColdGas;
  const double r_d = galaxy->DiskScaleRadius * 1.0e6 / hubble_h; /* pc */
  if (cold <= 0.0 || r_d <= 0.0) {
    return 0.0;
  }

  /* Surface densities at the centre of the disc, and the scale height of its stars */
  const double to_surface_density = 1.0e10 / hubble_h / (2.0 * M_PI * r_d * r_d);
  const double Sg_0 = cold * to_surface_density;
  const double Ss_0 = (galaxy->StellarMass - galaxy->BulgeMass) * to_surface_density;
  const double h_s = mimic_sage_exp10(-0.23 + 0.8 * log10(r_d));

  double molecular_share = 0.0;
  for (int i = 0; i < MIMIC_SAGE_H2_ANNULI; i++) {
    const double x = (i + 0.5) * MIMIC_SAGE_H2_ANNULUS_WIDTH;
    const double profile = exp(-x);
    const double Sg = Sg_0 * profile;
    const double Ss = Ss_0 * profile;
    const double P = 272.0 * Sg * sqrt(fmax(Ss, 0.1)) * 8.0 / sqrt(h_s);
    const double R = pow(P / 4.3e4, 0.92);
    molecular_share += MIMIC_SAGE_H2_ANNULUS_WIDTH * x * profile * R / (1.0 + R);
  }
  return SAGE_HYDROGEN_MASS_FRAC * cold * molecular_share;
}

#endif /* MIMIC_SHARED_SAGE_H2_PHYSICS_H */
