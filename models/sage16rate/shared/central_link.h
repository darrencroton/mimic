/**
 * @file central_link.h
 * @brief FoF central halo index resolution utilities for SAGE physics modules
 *
 * Helpers to resolve the Type 0 central galaxy index and merge/disruption target
 * indices within a FoF workspace. Multiple modules use these to locate the central
 * galaxy without duplicating the Type == 0 scan or the CentralHalo traversal.
 *
 * @note CentralHalo is the workspace index of the Type 0 or Type 1 galaxy of a row's own subhalo,
 *       so a Type 1 satellite's CentralHalo names itself.
 */

#ifndef MIMIC_SHARED_CENTRAL_LINK_H
#define MIMIC_SHARED_CENTRAL_LINK_H

#include <stddef.h>

#include "types.h"

/**
 * @brief Return the Type 0 FoF central index, or -1 if absent.
 *
 * @param halos  FoF workspace halo array
 * @param ngal   Number of halos in the workspace
 * @return Index of the Type 0 central, or -1 if not found
 */
static inline int mimic_find_fof_central_index(const struct Halo *halos, int ngal) {
  if (halos == NULL || ngal <= 0) {
    return -1;
  }

  for (int i = 0; i < ngal; i++) {
    if (halos[i].Type == 0) {
      return i;
    }
  }

  return -1;
}

/**
 * @brief Resolve the merge/disruption target index for a satellite (SAGE parity).
 *
 * Type 2 satellites use their CentralHalo link when valid; all other types use the
 * provided fallback (normally the FoF Type 0 central).
 *
 * @param halos            FoF workspace halo array
 * @param ngal             Number of halos in the workspace
 * @param satellite_index  Index of the satellite being resolved
 * @param fallback_index   Index to use when CentralHalo is absent or invalid
 * @return Resolved target index, or -1 on invalid input
 */
static inline int mimic_resolve_type2_target_index(const struct Halo *halos, int ngal,
                                                   int satellite_index, int fallback_index) {
  if (halos == NULL || satellite_index < 0 || satellite_index >= ngal) {
    return -1;
  }

  if (halos[satellite_index].Type != 2) {
    return fallback_index;
  }

  const int candidate = halos[satellite_index].CentralHalo;
  if (candidate < 0 || candidate >= ngal || candidate == satellite_index) {
    return fallback_index;
  }

  if (halos[candidate].Type != 0 && halos[candidate].Type != 1) {
    return fallback_index;
  }

  return candidate;
}

/**
 * @brief Resolve the live galaxy that receives a merging or disrupted satellite.
 *
 * A Type 1 goes to the FoF central, a Type 2 orphan to the galaxy its CentralHalo names. When
 * that galaxy has itself been consumed (Type 3), in this pass or in an earlier substep, the
 * orphan goes to the FoF central, which is never consumed.
 *
 * @param halos              FoF workspace halo array
 * @param ngal               Number of halos in the workspace
 * @param satellite_index    Index of the satellite being consumed
 * @param fof_central_index  Index of the FoF Type 0 central
 * @return Index of the receiving galaxy, or -1 on invalid input
 */
static inline int mimic_resolve_immediate_target_index(const struct Halo *halos, int ngal,
                                                       int satellite_index, int fof_central_index) {
  if (halos == NULL || satellite_index < 0 || satellite_index >= ngal || fof_central_index < 0 ||
      fof_central_index >= ngal || fof_central_index == satellite_index) {
    return -1;
  }

  if (halos[satellite_index].Type == 2) {
    const int host = halos[satellite_index].CentralHalo;
    if (host >= 0 && host < ngal && host != satellite_index && halos[host].Type != 3) {
      return host;
    }
  }

  return fof_central_index;
}

#endif /* MIMIC_SHARED_CENTRAL_LINK_H */
