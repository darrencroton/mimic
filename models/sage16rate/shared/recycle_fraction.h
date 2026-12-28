/**
 * @file recycle_fraction.h
 * @brief The accepted range of RecycleFraction, shared by the modules that divide by 1 - R
 *
 * @note This file is part of the model-local shared utilities system.
 *       Modules include it using relative paths: #include "shared/recycle_fraction.h"
 */

#ifndef MIMIC_SHARED_RECYCLE_FRACTION_H
#define MIMIC_SHARED_RECYCLE_FRACTION_H

#include "error.h"

/**
 * @brief Refuse a RecycleFraction outside [0, 1)
 *
 * RecycleFraction is the fraction R of the mass of stars formed that returns to the cold gas. At
 * 1 no mass would stay in stars, and the mass formed could not be told from the mass that stays.
 *
 * @param module_name  The calling module, for the error message
 * @param value        The loaded RecycleFraction
 * @return 0 for a value in [0, 1); -1 (with an error naming the parameter) otherwise, NaN included
 */
static inline int mimic_validate_recycle_fraction(const char *module_name, double value) {
  if (!(value >= 0.0 && value < 1.0)) {
    ERROR_LOG("%s: RecycleFraction = %.10g out of valid range [0, 1) - some of the mass formed "
              "must stay in stars",
              module_name, value);
    return -1;
  }
  return 0;
}

#endif /* MIMIC_SHARED_RECYCLE_FRACTION_H */
