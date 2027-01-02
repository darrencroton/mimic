/**
 * @file    sage_agn_recipe.h
 * @brief   The AGNrecipe and PublishedRadioHeating values the sage26 package supports, and their
 *          validators
 *
 * AGNrecipe is the package's name for SAGE26's AGNrecipeOn. The package supports two of its
 * values: 0, which turns the radio mode off and stops black-hole growth in mergers and disk
 * instabilities, and 2, SAGE26's Bondi-Hoyle radio-mode accretion. SAGE26's 1 (the empirical
 * rate) and 3 (cold cloud accretion) are not supported; they are refused at initialisation with
 * every other value.
 *
 * Every module that reads AGNrecipe (sage26_radio_mode_heating, sage26_regime_aware_cooling,
 * sage26_quasar_mode, and sage26_starburst_feedback when its post-merger recheck grows the black
 * hole) loads the required parameter at initialisation and passes it here, so the four agree.
 *
 * PublishedRadioHeating is the package's own optional parameter: 1 measures the radio mode's
 * heating radius as published (mimic_sage_published_hot_cooling in sage_cooling_physics.h). The two
 * modules that read RadioModeEfficiency, sage26_radio_mode_heating and sage26_regime_aware_cooling,
 * read it and pass it here, so they accept the same values and the same efficiency range.
 */

#ifndef MIMIC_SHARED_SAGE_AGN_RECIPE_H
#define MIMIC_SHARED_SAGE_AGN_RECIPE_H

#include "error.h"

/** @brief AGNrecipe 0: no radio-mode heating and no black-hole growth */
#define MIMIC_SAGE_AGN_RECIPE_OFF 0
/** @brief AGNrecipe 2: SAGE26's Bondi-Hoyle radio-mode accretion */
#define MIMIC_SAGE_AGN_RECIPE_BONDI 2

/**
 * @brief Refuse an AGNrecipe the package does not support
 *
 * @param module_name  The calling module, for the error message
 * @param value        The loaded AGNrecipe
 * @return 0 for 0 or 2; -1 (with an error naming the parameter) otherwise
 */
static inline int mimic_sage_validate_agn_recipe(const char *module_name, const int value) {
  if (value != MIMIC_SAGE_AGN_RECIPE_OFF && value != MIMIC_SAGE_AGN_RECIPE_BONDI) {
    ERROR_LOG("%s: AGNrecipe = %d is not supported: the package accepts only 0 (off) and 2 "
              "(SAGE26's Bondi-Hoyle accretion); SAGE26's 1 (empirical) and 3 (cold cloud) are "
              "refused",
              module_name, value);
    return -1;
  }
  return 0;
}

/**
 * @brief Refuse a PublishedRadioHeating the package does not support, or 1 without what it needs
 *
 * The published heating is formed from the Bondi rate, in the regime-aware cooling's hot regime.
 *
 * @param module_name    The calling module, for the error message
 * @param value          The loaded PublishedRadioHeating (0 when it is absent)
 * @param agn_recipe     The loaded AGNrecipe
 * @param cgm_recipe_on  The loaded CGMrecipeOn, read only when value is 1
 * @return 0 for 0, and for 1 with AGNrecipe 2 and CGMrecipeOn 1; -1 (with an error naming the
 *         parameter at fault) otherwise
 */
static inline int mimic_sage_validate_published_radio_heating(const char *module_name,
                                                              const int value, const int agn_recipe,
                                                              const int cgm_recipe_on) {
  if (value == 0) {
    return 0;
  }
  if (value != 1) {
    ERROR_LOG("%s: PublishedRadioHeating = %d is not supported: the package accepts only 0 "
              "(SAGE26's heating) and 1 (the published heating)",
              module_name, value);
    return -1;
  }
  if (agn_recipe != MIMIC_SAGE_AGN_RECIPE_BONDI) {
    ERROR_LOG("%s: PublishedRadioHeating = 1 requires AGNrecipe = 2 (Bondi-Hoyle accretion), got "
              "AGNrecipe = %d",
              module_name, agn_recipe);
    return -1;
  }
  if (cgm_recipe_on != 1) {
    ERROR_LOG("%s: PublishedRadioHeating = 1 requires CGMrecipeOn = 1 (the classic cooling has no "
              "published heating), got CGMrecipeOn = %d",
              module_name, cgm_recipe_on);
    return -1;
  }
  return 0;
}

/**
 * @brief The largest RadioModeEfficiency accepted: 1, or 10 with PublishedRadioHeating 1
 *
 * Under sustained heating SAGE26's radius moves out over successive substeps and holds back at
 * least as much cooling as the published one does at the same efficiency: the published range is
 * wider.
 */
static inline double mimic_sage_radio_mode_efficiency_max(const int published_radio_heating) {
  return (published_radio_heating == 1) ? 10.0 : 1.0;
}

#endif /* MIMIC_SHARED_SAGE_AGN_RECIPE_H */
