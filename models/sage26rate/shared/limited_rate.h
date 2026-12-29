/**
 * @file limited_rate.h
 * @brief The specific rate that meets a demand on a reservoir while the reservoir can sustain it
 *
 * A process may ask a reservoir for more gas than it holds. The rate laws bound such a demand with
 * the function below:
 *
 *     coefficient = 0                   when demand <= 0
 *                 = 1 / time            when demand * time >= content
 *                 = demand / content    otherwise
 *
 * The flux out of the reservoir, coefficient * content, is min(demand, content / time). It is the
 * demand itself for as long as the reservoir could meet that demand for the length of time. When it
 * no longer could, what is left drains on that time. The coefficient is continuous where the two
 * meet, and finite for an empty reservoir.
 *
 * @note This file is part of the model-local shared utilities system.
 *       Modules include it using relative paths: #include "shared/limited_rate.h"
 */

#ifndef MIMIC_SHARED_LIMITED_RATE_H
#define MIMIC_SHARED_LIMITED_RATE_H

/**
 * @brief Specific rate on a reservoir that is asked for @p demand, at most 1 / @p time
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
  if (demand * time >= content) {
    return 1.0 / time;
  }
  return demand / content;
}

#endif /* MIMIC_SHARED_LIMITED_RATE_H */
