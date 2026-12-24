/**
 * @file    sham_history.c
 * @brief   Quantities read from one branch's peak-mass history
 *
 * sham_history.h defines the history and every quantity computed here.
 */

#include <math.h>

#include "sham_history.h"

/** Whether the branch was observed at the snapshot this entry belongs to */
static bool observed(float entry) { return entry >= 0.0f; }

bool sham_history_running_peak(const float *history, int num_snapshots, int snapshot, float *peak) {
  const int start = (snapshot < num_snapshots) ? snapshot : num_snapshots - 1;
  for (int s = start; s >= 0; s--) {
    if (observed(history[s])) {
      *peak = history[s];
      return true;
    }
  }
  return false;
}

bool sham_history_peak_snapshot(const float *history, int num_snapshots, int *snapshot) {
  float final_value;
  if (!sham_history_running_peak(history, num_snapshots, num_snapshots - 1, &final_value)) {
    return false;
  }
  for (int s = 0; s < num_snapshots; s++) {
    if (observed(history[s]) && history[s] == final_value) {
      *snapshot = s;
      return true;
    }
  }
  return false;
}

bool sham_history_formation_redshift(const float *history, const double *redshifts,
                                     int num_snapshots, double *formation_redshift) {
  float final_value;
  if (!sham_history_running_peak(history, num_snapshots, num_snapshots - 1, &final_value) ||
      !(final_value > 0.0f)) {
    return false;
  }
  const double half = 0.5 * (double)final_value; // exact: a float halved in double

  int below = -1; // last observed snapshot whose entry is below half
  for (int s = 0; s < num_snapshots; s++) {
    if (!observed(history[s])) {
      continue;
    }
    const double mass = (double)history[s];
    if (mass < half) {
      below = s;
      continue;
    }
    if (mass == half) {
      *formation_redshift = redshifts[s];
      return true;
    }
    if (below < 0 || !(history[below] > 0.0f)) {
      return false;
    }
    const double mass_below = (double)history[below];
    const double fraction = log(half / mass_below) / log(mass / mass_below);
    *formation_redshift = redshifts[below] + fraction * (redshifts[s] - redshifts[below]);
    return true;
  }
  return false;
}
