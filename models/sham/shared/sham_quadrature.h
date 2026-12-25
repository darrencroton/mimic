/**
 * @file    sham_quadrature.h
 * @brief   Ten-point Gauss-Legendre rule of the matching engine
 *
 * For integrands that are smooth over a short interval. The engine applies it to a Schechter
 * function in segments across which ln phi changes by at most 4 (sham_mass_function.c), and to the
 * scatter kernel on either side of the corner in its triangular weight (sham_scatter.c).
 */

#ifndef SHAM_QUADRATURE_H
#define SHAM_QUADRATURE_H

/** Function to integrate; @p params is passed through from sham_integrate() */
typedef double (*sham_integrand)(double x, const void *params);

/** @brief Integral of a smooth function from @p a to @p b */
static inline double sham_integrate(sham_integrand function, const void *params, double a,
                                    double b) {
  /* Positive nodes on [-1, 1] and their weights: the roots of the Legendre polynomial P_10 */
  static const double node[5] = {0.14887433898163121, 0.43339539412924719, 0.67940956829902441,
                                 0.86506336668898451, 0.97390652851717172};
  static const double weight[5] = {0.29552422471475287, 0.26926671930999636, 0.21908636251598204,
                                   0.14945134915058059, 0.06667134430868814};
  const double centre = 0.5 * (a + b);
  const double half = 0.5 * (b - a);
  double sum = 0.0;
  for (int i = 0; i < 5; i++) {
    sum += weight[i] *
           (function(centre - half * node[i], params) + function(centre + half * node[i], params));
  }
  return half * sum;
}

#endif /* SHAM_QUADRATURE_H */
