/**
 * @file    sham_halo_history.c
 * @brief   Measures the halo history of every branch, once per snapshot
 *
 * Runs in modules.pre_timestep (process_full_halo) under either driver. A row
 * of Type 0 or 1 is a branch observed at this snapshot: the module updates its
 * peaks, records the peak mass as it now stands in ShamMpeakHistory, and notes
 * when the branch was first resolved, its velocities at the mass peak and
 * whether it was ever a satellite. A row that has just become Type 2 is a branch
 * that merged since it was last observed: the module compares it with the branch
 * it merged into at the time the lost one peaked, and adds a major merger's
 * smaller mass to the surviving branch. shared/sham_history.h defines what is
 * read from the history. The survival module listed after this one then decides
 * whether the Type 2 row stays; shared/sham_pipeline.h states that order.
 *
 * Every mass is the row's Mvir rounded to float before it is compared or stored,
 * so a stored peak and a later mass are compared at one precision.
 */

#include <float.h>
#include <math.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdlib.h>

#include "error.h"
#include "globals.h"
#include "memory.h"
#include "module_interface.h"
#include "module_registry.h"
#include "types.h"

#include "module_system/parameter_helpers.h"

#include "shared/sham_history.h"
#include "shared/sham_pipeline.h"

/** ShamSnapResolved of a branch that has not been resolved yet (its init_value) */
#define SHAM_SNAP_NOT_RESOLVED (-1)

/**
 * Allowance on the major-merger ratio. Masses are stored as floats, so two halos of
 * exactly 1 and 3 particles can have a ratio some 1e-7 below 1/3; a merger at the
 * threshold must count whichever way its masses round.
 */
#define SHAM_MERGER_RATIO_ALLOWANCE 1.0e-6

// ============================================================================
// MODULE STATE
// ============================================================================

/** Particle count at which a branch counts as resolved (ShamHistoryMinParticles) */
static int min_particles = 0;

/** Smallest smaller-over-larger mass ratio of a major merger (ShamMajorMergerRatio) */
static double major_merger_ratio = 0.0;

/** Whether init() completed; process() refuses to run otherwise */
static bool history_ready = false;

// ============================================================================
// HELPER FUNCTIONS
// ============================================================================

/**
 * @brief Whether a row's branch was lost since it was last observed
 *
 * SnapNum is still the snapshot the row was inherited from. A branch lost now was
 * observed there and has a history entry; a row that was already Type 2 there, or
 * that a module created, has none. No merger is therefore counted twice.
 */
static bool newly_lost(const struct Halo *halo) {
  return halo->Type == 2 && halo->SnapNum >= 0 && halo->SnapNum < MIMIC_SNAPSHOT_ARRAY_LENGTH &&
         halo->galaxy->ShamMpeakHistory[halo->SnapNum] >= 0.0f;
}

/** @brief Check one row, and the row a newly lost branch merged into, without writing */
static int validate_row(const struct Halo *halos, int ngal, int i) {
  const struct Halo *h = &halos[i];
  if (h->Type < 0 || h->Type > 3) {
    ERROR_LOG("%s: workspace row %d (UniqueGalaxyID %lld) has Type %d outside [0, 3]",
              SHAM_HISTORY_MODULE_NAME, i, h->UniqueGalaxyID, h->Type);
    return -1;
  }
  if (h->Type == 3) {
    return 0;
  }
  if (h->galaxy == NULL) {
    ERROR_LOG("%s: workspace row %d (UniqueGalaxyID %lld, Type %d) has no galaxy",
              SHAM_HISTORY_MODULE_NAME, i, h->UniqueGalaxyID, h->Type);
    return -1;
  }
  if (!isfinite(h->Vmax) || h->Vmax < 0.0f || !isfinite(h->Vvir) || h->Vvir < 0.0 ||
      !isfinite(h->Mvir) || h->Mvir < 0.0) {
    ERROR_LOG("%s: UniqueGalaxyID %lld has Vmax=%g Vvir=%g Mvir=%.17g; all must be finite and not "
              "negative",
              SHAM_HISTORY_MODULE_NAME, h->UniqueGalaxyID, (double)h->Vmax, h->Vvir, h->Mvir);
    return -1;
  }
  if (h->Mvir > (double)FLT_MAX) {
    ERROR_LOG("%s: UniqueGalaxyID %lld has Mvir=%.17g, above the largest float %.9g that "
              "ShamMpeak and ShamMpeakHistory can hold",
              SHAM_HISTORY_MODULE_NAME, h->UniqueGalaxyID, h->Mvir, (double)FLT_MAX);
    return -1;
  }
  const struct GalaxyData *gal = h->galaxy;
  if (!isfinite(gal->ShamVpeak) || gal->ShamVpeak < 0.0f || !isfinite(gal->ShamMpeak) ||
      gal->ShamMpeak < 0.0f) {
    ERROR_LOG("%s: UniqueGalaxyID %lld has malformed peaks ShamVpeak=%g ShamMpeak=%g; both must "
              "be finite and not negative",
              SHAM_HISTORY_MODULE_NAME, h->UniqueGalaxyID, (double)gal->ShamVpeak,
              (double)gal->ShamMpeak);
    return -1;
  }
  if (newly_lost(h)) {
    const int main_row = h->CentralHalo;
    if (main_row < 0 || main_row >= ngal || halos[main_row].Type < 0 || halos[main_row].Type > 1) {
      ERROR_LOG("%s: UniqueGalaxyID %lld was lost, but its CentralHalo %d is not a Type 0 or 1 row "
                "of the %d-row workspace",
                SHAM_HISTORY_MODULE_NAME, h->UniqueGalaxyID, main_row, ngal);
      return -1;
    }
  }
  return 0;
}

/**
 * @brief Record the merger of a newly lost branch on its main branch
 *
 * The ratio is taken when the lost branch peaked, not when it disappeared, so mass
 * that it lost or its host gained in between does not enter. That snapshot is
 * earlier than this one, so it does not matter whether the main branch's row has
 * been updated yet.
 *
 * @return Whether the merger is a major one; only then is the mass it adds written to mass
 */
static bool record_merger(const struct GalaxyData *lost, struct GalaxyData *main_branch,
                          double *mass) {
  int peak_snapshot = 0;
  float main_peak = 0.0f;
  const bool measured =
      sham_history_peak_snapshot(lost->ShamMpeakHistory, MIMIC_SNAPSHOT_ARRAY_LENGTH,
                                 &peak_snapshot) &&
      sham_history_running_peak(main_branch->ShamMpeakHistory, MIMIC_SNAPSHOT_ARRAY_LENGTH,
                                peak_snapshot, &main_peak) &&
      lost->ShamMpeak > 0.0f && main_peak > 0.0f;
  if (!measured) {
    main_branch->ShamUnmeasuredMergers++;
    return false;
  }
  const double smaller = fmin((double)lost->ShamMpeak, (double)main_peak);
  const double larger = fmax((double)lost->ShamMpeak, (double)main_peak);
  if (smaller / larger < major_merger_ratio - SHAM_MERGER_RATIO_ALLOWANCE) {
    return false;
  }
  *mass = smaller;
  return true;
}

/** One major merger of this step */
struct MajorMerger {
  int main_row; /* workspace row of the branch it is credited to */
  double mass;  /* mass it adds, 1e10 Msun/h */
};

/** @brief qsort order of major mergers: main branch's row, then mass, both ascending */
static int compare_major_mergers(const void *a, const void *b) {
  const struct MajorMerger *x = a;
  const struct MajorMerger *y = b;
  if (x->main_row != y->main_row) {
    return (x->main_row < y->main_row) ? -1 : 1;
  }
  return (x->mass > y->mass) - (x->mass < y->mass);
}

/**
 * @brief Record every merger of this step on the branch it merged into
 *
 * The last bits of a sum of three or more terms depend on the order in which they are added, and
 * the order of the rows has no meaning. Each branch's masses of the step are therefore added in
 * ascending order, apart from the sum it inherited, and their total is added to that sum once.
 */
static void record_mergers(struct Halo *halos, int ngal) {
  struct MajorMerger *mergers = mymalloc_cat((size_t)ngal * sizeof(*mergers), MEM_UTILITY);
  int count = 0;
  for (int i = 0; i < ngal; i++) {
    if (newly_lost(&halos[i])) {
      const int main_row = halos[i].CentralHalo;
      if (record_merger(halos[i].galaxy, halos[main_row].galaxy, &mergers[count].mass)) {
        mergers[count].main_row = main_row;
        count++;
      }
    }
  }
  qsort(mergers, (size_t)count, sizeof(*mergers), compare_major_mergers);
  for (int k = 0; k < count;) {
    const int main_row = mergers[k].main_row;
    double step_mass = 0.0;
    for (; k < count && mergers[k].main_row == main_row; k++) {
      step_mass += mergers[k].mass;
    }
    halos[main_row].galaxy->ShamMajorMergerMass += step_mass;
  }
  myfree(mergers);
}

/** @brief Bring one observed branch's history up to this snapshot */
static void observe_branch(struct Halo *halo, int snapshot) {
  struct GalaxyData *gal = halo->galaxy;
  const float mass = (float)halo->Mvir;
  float earlier_peak;
  const bool seen_before = sham_history_running_peak(
      gal->ShamMpeakHistory, MIMIC_SNAPSHOT_ARRAY_LENGTH, snapshot - 1, &earlier_peak);

  if (halo->Vmax > gal->ShamVpeak) {
    gal->ShamVpeak = halo->Vmax;
  }
  // The first snapshot of a branch is its peak so far even when its mass is zero.
  if (!seen_before || mass > gal->ShamMpeak) {
    gal->ShamMpeak = mass;
    gal->ShamVmaxAtMpeak = halo->Vmax;
    // The core updates Vvir only when a halo's mass rises and keeps the older value while it
    // falls. A new peak is above the previous mass, so Vvir belongs to this snapshot here.
    gal->ShamVvirAtMpeak = halo->Vvir;
  }
  gal->ShamMpeakHistory[snapshot] = gal->ShamMpeak;

  if (halo->Len > gal->ShamNpeak) {
    gal->ShamNpeak = halo->Len;
  }
  if (gal->ShamSnapResolved == SHAM_SNAP_NOT_RESOLVED && gal->ShamNpeak >= min_particles) {
    gal->ShamSnapResolved = snapshot;
  }
  if (halo->Type == 1) {
    gal->ShamWasSatellite = 1;
  }
}

// ============================================================================
// MODULE LIFECYCLE FUNCTIONS
// ============================================================================

int sham_halo_history_init(void) {
  history_ready = false;

  if (sham_check_pipeline_order(sham_survival_modules) != 0) {
    return -1;
  }
  if (!MimicConfig.SeedAllSubhalos) {
    ERROR_LOG("%s needs model.seed_all_subhalos: true; without it a halo that first appears as a "
              "satellite has no galaxy to carry its history",
              SHAM_HISTORY_MODULE_NAME);
    return -1;
  }
  if (MimicConfig.Snaplistlen > MIMIC_SNAPSHOT_ARRAY_LENGTH) {
    ERROR_LOG("%s: input.snapshot_list_file has %d snapshots, more than the %d elements of this "
              "build's ShamMpeakHistory",
              SHAM_HISTORY_MODULE_NAME, MimicConfig.Snaplistlen, MIMIC_SNAPSHOT_ARRAY_LENGTH);
    return -1;
  }

  LOAD_PARAM_INT("ShamHistoryMinParticles", min_particles);
  if (min_particles < 1) {
    ERROR_LOG("%s: ShamHistoryMinParticles = %d must be at least 1 particle",
              SHAM_HISTORY_MODULE_NAME, min_particles);
    return -1;
  }
  LOAD_AND_VALIDATE_RANGE_EXCLUSIVE("ShamMajorMergerRatio", major_merger_ratio, 0.0, 1.0,
                                    SHAM_HISTORY_MODULE_NAME
                                    ": smaller over larger mass of a major merger");

  history_ready = true;
  INFO_LOG("SHAM halo history initialized: resolved at %d particles, major mergers at mass ratio "
           ">= %.6g less %g",
           min_particles, major_merger_ratio, SHAM_MERGER_RATIO_ALLOWANCE);
  return 0;
}

int sham_halo_history_process(struct ModuleContext *ctx, struct Halo *halos, int ngal) {
  if (ctx == NULL || !history_ready) {
    ERROR_LOG("%s: process called %s", SHAM_HISTORY_MODULE_NAME,
              ctx == NULL ? "without a module context" : "before a successful init()");
    return -1;
  }
  if (ngal < 1 || halos == NULL) {
    ERROR_LOG("%s: process needs a FoF workspace with at least one row (ngal=%d, halos=%p)",
              SHAM_HISTORY_MODULE_NAME, ngal, (void *)halos);
    return -1;
  }
  const int snapshot = ctx->snapshot_number;
  if (snapshot < 0 || snapshot >= MIMIC_SNAPSHOT_ARRAY_LENGTH) {
    ERROR_LOG("%s: snapshot %d is outside ShamMpeakHistory's [0, %d)", SHAM_HISTORY_MODULE_NAME,
              snapshot, MIMIC_SNAPSHOT_ARRAY_LENGTH);
    return -1;
  }

  // Validate every row before the first write, so a failure leaves the FoF step untouched.
  for (int i = 0; i < ngal; i++) {
    if (validate_row(halos, ngal, i) != 0) {
      ERROR_LOG("%s: FoF step at snapshot %d failed; nothing was written", SHAM_HISTORY_MODULE_NAME,
                snapshot);
      return -1;
    }
  }

  bool any_lost = false;
  for (int i = 0; i < ngal; i++) {
    if (halos[i].Type <= 1) {
      observe_branch(&halos[i], snapshot);
    } else if (newly_lost(&halos[i])) {
      any_lost = true;
    }
  }
  if (any_lost) {
    record_mergers(halos, ngal);
  }
  return 0;
}

int sham_halo_history_cleanup(void) {
  history_ready = false;
  return 0;
}
