/**
 * @file    sage_physics_switches.h
 * @brief   Validators for the physics switches that accept one value in the sage26rate package
 *
 * Seven SAGE26 switches select physics the package either always runs or does not run at all:
 *
 *   - ReionizationOn and DiskInstabilityOn accept only 1. The package switches the physics off by
 *     removing its module and its keys from the run file, so a 0 is refused with a message that
 *     names the module and the keys to remove.
 *   - SupernovaRecipeOn accepts only 1. Leaving sage26rate_calculate_supernova_feedback out
 * switches off only the disk path's feedback, so a 0 is refused as unsupported.
 *   - KarpovModeOn, H2DepletionMode, DarkSAGEMode and DustySAGEMode accept only 0, SAGE26's
 *     default; every other value selects physics the package does not implement.
 *
 * A module that reads one of these loads it with the required (or, for KarpovModeOn and
 * H2DepletionMode, the optional) parameter path and passes it here, so every refusal names the
 * module, the parameter and the value.
 */

#ifndef MIMIC_SHARED_SAGE_PHYSICS_SWITCHES_H
#define MIMIC_SHARED_SAGE_PHYSICS_SWITCHES_H

#include "error.h"

/**
 * @brief Refuse a switch whose physics is switched off by removing its module and its keys
 *
 * @param module_name   The reading module, which the refusal names as the one to remove
 * @param parameter     The switch's name
 * @param value         The loaded value
 * @param physics       What the switch selects, for the message ("reionization")
 * @param own_keys      Further run-file keys only this module reads, named in the refusal as
 *                      leaving the run file with it ("" for none)
 * @return 0 for 1; -1 (with an error naming the parameter and the value) otherwise
 */
static inline int mimic_sage_validate_module_switch(const char *module_name, const char *parameter,
                                                    const int value, const char *physics,
                                                    const char *own_keys) {
  if (value == 1) {
    return 0;
  }
  if (value == 0) {
    ERROR_LOG("%s: %s = 0 is not supported: %s is switched off by removing %s from the run file's "
              "modules together with %s%s from modules.parameters (a key no module reads is "
              "refused)",
              module_name, parameter, physics, module_name, parameter, own_keys);
    return -1;
  }
  ERROR_LOG("%s: %s = %d is not supported: the package accepts only 1 (%s on)", module_name,
            parameter, value, physics);
  return -1;
}

/**
 * @brief Refuse a switch at 0 whose physics the package cannot switch off
 *
 * Accepts only 1. A 0 is refused with a message that says so and why, naming the module, the
 * parameter and the value.
 *
 * @param module_name  The reading module, for the error message
 * @param parameter    The switch's name
 * @param value        The loaded value
 * @param physics      What the switch selects, for the message ("supernova feedback")
 * @param why          Why leaving the module out does not switch the physics off
 * @return 0 for 1; -1 (with an error naming the module, the parameter and the value) otherwise
 */
static inline int mimic_sage_validate_always_on(const char *module_name, const char *parameter,
                                                const int value, const char *physics,
                                                const char *why) {
  if (value == 1) {
    return 0;
  }
  if (value == 0) {
    ERROR_LOG("%s: %s = 0 is not supported: the package does not support switching %s off (%s)",
              module_name, parameter, physics, why);
    return -1;
  }
  ERROR_LOG("%s: %s = %d is not supported: the package accepts only 1 (%s on)", module_name,
            parameter, value, physics);
  return -1;
}

/**
 * @brief Refuse a switch that accepts only SAGE26's default 0
 *
 * @param module_name  The reading module, for the error message
 * @param parameter    The switch's name
 * @param value        The loaded value (0 when an optional switch is absent)
 * @param refused      What the nonzero values select, for the message
 * @return 0 for 0; -1 (with an error naming the parameter and the value) otherwise
 */
static inline int mimic_sage_validate_switch_off(const char *module_name, const char *parameter,
                                                 const int value, const char *refused) {
  if (value == 0) {
    return 0;
  }
  ERROR_LOG("%s: %s = %d is not supported: the package accepts only 0 (SAGE26's default); %s is "
            "not implemented",
            module_name, parameter, value, refused);
  return -1;
}

#endif /* MIMIC_SHARED_SAGE_PHYSICS_SWITCHES_H */
