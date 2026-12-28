/**
 * @file limited_rate.h
 * @brief The specific rate that meets a demand on a reservoir without outrunning it
 *
 * A process may ask a reservoir for more gas than it holds. The rate laws bound such a demand with
 * the function below:
 *
 *     coefficient = demand / (content + demand * time)
 *
 * The flux out of the reservoir is coefficient * content. While the reservoir holds much more than
 * demand * time, the flux is the demand. As the reservoir empties, the coefficient rises smoothly
 * to 1 / time and no further, so what is left drains on that time.
 *
 * @note This file is part of the model-local shared utilities system.
 *       Modules include it using relative paths: #include "shared/limited_rate.h"
 */

#ifndef MIMIC_SHARED_LIMITED_RATE_H
#define MIMIC_SHARED_LIMITED_RATE_H

/**
 * @brief Specific rate on a reservoir that is asked for @p demand
 *
 * @param demand   Mass per time asked of the reservoir (1e10 Msun/h per internal time unit)
 * @param content  Mass the reservoir holds (1e10 Msun/h), finite and not negative
 * @param time     Shortest time the reservoir may drain on (internal time units), finite and
 *                 positive
 * @return         Specific rate (per internal time unit), from 0 to 1 / time; 0 when there is no
 *                 demand
 */
static inline double limited_rate(double demand, double content, double time) {
  if (demand <= 0.0) {
    return 0.0;
  }
  return demand / (content + demand * time);
}

#endif /* MIMIC_SHARED_LIMITED_RATE_H */
