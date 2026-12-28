/**
 * @file sage_sfr_history.h
 * @brief SAGE26's star-formation histories: the per-substep SFR bins with their output averaging,
 *        and the per-snapshot star-formation and metallicity histories
 *
 * The per-substep SFR bins. SAGE26 keeps six float arrays of STEPS = 10 bins in struct GALAXY:
 * the disk and bulge star-formation rates SfrDisk and SfrBulge (1e10 Msun/h per code time), and
 * the cold gas and its metals sampled with each (SfrDiskColdGas, SfrDiskColdGasMetals,
 * SfrBulgeColdGas, SfrBulgeColdGasMetals, 1e10 Msun/h), plus the int SubstepsUsed. The package
 * holds each of these elements as its own float property, <history>Bin<k>
 * (models/sage26rate/model_properties.yaml, output: false), and this header is the one way modules
 * reach the SFR bins:
 *
 * - mimic_sage_sfr_history(): the element (history, bin) of a galaxy;
 * - mimic_sage_sfr_step_bin(): the bin of a substep, (step * STEPS) / N capped at
 *   STEPS - 1, as evolve_galaxies maps its substeps;
 * - mimic_sage_sample_disk_sfr(): a substep's sample of the disk's star formation, with SAGE26's
 *   operators and float stores;
 * - mimic_sage_sample_bulge_sfr(): SAGE26's burst sampling (collisional_starburst_recipe);
 * - mimic_sage_reset_sfr_histories(): the reset of every bin of a carried galaxy, which the
 *   package applies to every row at joining instead of an init_repeat reset;
 * - mimic_sage_average_sfr_histories(): the HDF5 writer's averaging of the six
 *   histories into SfrDisk, SfrBulge, SfrDiskZ and SfrBulgeZ, with SAGE26's
 *   sfr_rate_divisor and sfr_metallicity_divisor.
 *
 * The per-snapshot histories. SAGE26's SaveFullSFH and SaveFullMH arrays SFHMassDisk,
 * SFHMassBulge, MHMetalsDisk and MHMetalsBulge (1e10 Msun/h, float, one bin per snapshot) are the
 * package's float_per_snapshot properties of the same names, MIMIC_SNAPSHOT_ARRAY_LENGTH bins
 * each, created zero, carried whole by inheritance and never reset. The package always computes
 * and writes them (it reads neither switch), and modules write them only through four helpers:
 *
 * - mimic_sage_record_disk_history(): the mass and metals locked in new disk stars, into the disk
 *   bin of the snapshot being evolved to;
 * - mimic_sage_record_burst_history(): a burst's new stars, (1 - RecycleFraction) * stars and their
 *   locked metals, into the bulge bin of that snapshot, as collisional_starburst_recipe does;
 * - mimic_sage_add_satellite_histories(): add_galaxies_together's addition of a satellite's
 *   disk and bulge bins into the target's bulge bins;
 * - mimic_sage_move_disk_histories_to_bulge(): move_disk_sfh_to_bulge, a fraction of every disk
 *   bin into the bulge bin, for a major merger (fraction 1) and a disk instability.
 *
 * Physics from SAGE26 (MIT; Copyright (c) 2019-2026 Semi-Analytic Galaxy Evolution (SAGE)); see
 * models/sage26rate/LICENSE-SAGE26.
 */

#ifndef MIMIC_SHARED_SAGE_SFR_HISTORY_H
#define MIMIC_SHARED_SAGE_SFR_HISTORY_H

#include <math.h>
#include <stddef.h>
#include <stdint.h>

#include "error.h"
#include "types.h"
#include "module_system/physical_constants.h"

/* SAGE26's STEPS, the number of history bins */
#define MIMIC_SAGE_SFR_STEPS 10

/* SAGE26's SEC_PER_YEAR and SOLAR_MASS, as the writer's rate conversion uses them: the same
 * literals, 3.155e7 and 1.989e33, as physical_constants.h's, which these names alias */
#define MIMIC_SAGE_SEC_PER_YEAR SEC_PER_YEAR
#define MIMIC_SAGE_SOLAR_MASS SOLAR_MASS

/** @brief SAGE26's six per-substep histories */
enum MimicSageSfrHistory {
  MIMIC_SFR_HISTORY_DISK = 0,              /* SfrDisk[STEPS] */
  MIMIC_SFR_HISTORY_BULGE,                 /* SfrBulge[STEPS] */
  MIMIC_SFR_HISTORY_DISK_COLD_GAS,         /* SfrDiskColdGas[STEPS] */
  MIMIC_SFR_HISTORY_DISK_COLD_GAS_METALS,  /* SfrDiskColdGasMetals[STEPS] */
  MIMIC_SFR_HISTORY_BULGE_COLD_GAS,        /* SfrBulgeColdGas[STEPS] */
  MIMIC_SFR_HISTORY_BULGE_COLD_GAS_METALS, /* SfrBulgeColdGasMetals[STEPS] */
  MIMIC_SFR_HISTORY_COUNT
};

#define MIMIC_SAGE_SFR_HISTORY_BINS(member)                                                        \
  switch (bin) {                                                                                   \
  case 0:                                                                                          \
    return &gal->member##Bin0;                                                                     \
  case 1:                                                                                          \
    return &gal->member##Bin1;                                                                     \
  case 2:                                                                                          \
    return &gal->member##Bin2;                                                                     \
  case 3:                                                                                          \
    return &gal->member##Bin3;                                                                     \
  case 4:                                                                                          \
    return &gal->member##Bin4;                                                                     \
  case 5:                                                                                          \
    return &gal->member##Bin5;                                                                     \
  case 6:                                                                                          \
    return &gal->member##Bin6;                                                                     \
  case 7:                                                                                          \
    return &gal->member##Bin7;                                                                     \
  case 8:                                                                                          \
    return &gal->member##Bin8;                                                                     \
  case 9:                                                                                          \
    return &gal->member##Bin9;                                                                     \
  default:                                                                                         \
    return NULL;                                                                                   \
  }

/**
 * @brief The element (history, bin) of a galaxy, SAGE26's <history>[bin]
 *
 * @return The float property holding it, or NULL for a NULL galaxy, an unknown
 *         history or a bin outside [0, MIMIC_SAGE_SFR_STEPS)
 */
static inline float *mimic_sage_sfr_history(struct GalaxyData *gal,
                                            const enum MimicSageSfrHistory history, const int bin) {
  if (gal == NULL) {
    return NULL;
  }
  switch (history) {
  case MIMIC_SFR_HISTORY_DISK:
    MIMIC_SAGE_SFR_HISTORY_BINS(SfrDisk)
  case MIMIC_SFR_HISTORY_BULGE:
    MIMIC_SAGE_SFR_HISTORY_BINS(SfrBulge)
  case MIMIC_SFR_HISTORY_DISK_COLD_GAS:
    MIMIC_SAGE_SFR_HISTORY_BINS(SfrDiskColdGas)
  case MIMIC_SFR_HISTORY_DISK_COLD_GAS_METALS:
    MIMIC_SAGE_SFR_HISTORY_BINS(SfrDiskColdGasMetals)
  case MIMIC_SFR_HISTORY_BULGE_COLD_GAS:
    MIMIC_SAGE_SFR_HISTORY_BINS(SfrBulgeColdGas)
  case MIMIC_SFR_HISTORY_BULGE_COLD_GAS_METALS:
    MIMIC_SAGE_SFR_HISTORY_BINS(SfrBulgeColdGasMetals)
  default:
    return NULL;
  }
}

#undef MIMIC_SAGE_SFR_HISTORY_BINS

/**
 * @brief The history bin of substep step of num_substeps, as SAGE26's evolve_galaxies maps it
 *
 *   int step_bin = (step * STEPS) / effective_steps;
 *   if(step_bin >= STEPS) step_bin = STEPS - 1;
 *
 * num_substeps is the package's substep count for the halo, which stands for
 * SAGE26's effective_steps. With more substeps than bins several substeps share a
 * bin; with fewer, some bins are never sampled.
 *
 * @return The bin, or -1 when step is outside [0, num_substeps) or num_substeps < 1
 */
static inline int mimic_sage_sfr_step_bin(const int step, const int num_substeps) {
  if (num_substeps < 1 || step < 0 || step >= num_substeps) {
    return -1;
  }
  /* The product in 64 bits cannot overflow for any int step; the quotient is below STEPS */
  int step_bin = (int)(((int64_t)step * MIMIC_SAGE_SFR_STEPS) / num_substeps);
  if (step_bin >= MIMIC_SAGE_SFR_STEPS) {
    step_bin = MIMIC_SAGE_SFR_STEPS - 1;
  }
  return step_bin;
}

/**
 * @brief Sample the disk's star formation over one substep
 *
 *   SfrDisk[bin] += stars / dt;
 *   SfrDiskColdGas[bin] += ColdGas;
 *   SfrDiskColdGasMetals[bin] += MetalsColdGas;
 *
 * The rate is the float element plus the double quotient, rounded to float; the gas samples
 * accumulate (+=, each sum formed in double and rounded to float on the store), so every substep
 * mapped to a bin adds the cold gas the galaxy holds at the call, and the average SfrDiskZ is
 * gas-weighted over them.
 *
 * @param gal    The galaxy that formed the stars
 * @param bin    History bin of the substep (mimic_sage_sfr_step_bin)
 * @param stars  Mass of stars formed in the substep, before any is returned (1e10 Msun/h)
 * @param dt     The galaxy's substep interval (internal time), positive
 * @return 0, or -1 for a NULL galaxy or an invalid bin (nothing is written)
 */
static inline int mimic_sage_sample_disk_sfr(struct GalaxyData *gal, const int bin,
                                             const double stars, const double dt) {
  float *rate = mimic_sage_sfr_history(gal, MIMIC_SFR_HISTORY_DISK, bin);
  float *gas = mimic_sage_sfr_history(gal, MIMIC_SFR_HISTORY_DISK_COLD_GAS, bin);
  float *metals = mimic_sage_sfr_history(gal, MIMIC_SFR_HISTORY_DISK_COLD_GAS_METALS, bin);
  if (rate == NULL || gas == NULL || metals == NULL) {
    return -1;
  }
  *rate += stars / dt;
  *gas += gal->ColdGas;
  *metals += gal->MetalsColdGas;
  return 0;
}

/**
 * @brief SAGE26's burst history sampling (collisional_starburst_recipe)
 *
 *   galaxies[merger_centralgal].SfrBulge[step] += stars / dt;
 *   galaxies[merger_centralgal].SfrBulgeColdGas[step] += galaxies[merger_centralgal].ColdGas;
 *   galaxies[merger_centralgal].SfrBulgeColdGasMetals[step] +=
 *       galaxies[merger_centralgal].MetalsColdGas;
 *
 * gal is the bursting galaxy (SAGE26's merger_centralgal), stars the burst mass
 * after its feedback renormalisation and dt the substep interval. As in the disk
 * sampling, the gas samples accumulate (+=, each sum formed in double and rounded
 * to float on the store), so several bursts in one bin add their cold gas.
 *
 * @return 0, or -1 for a NULL galaxy or an invalid bin (nothing is written)
 */
static inline int mimic_sage_sample_bulge_sfr(struct GalaxyData *gal, const int bin,
                                              const double stars, const double dt) {
  float *rate = mimic_sage_sfr_history(gal, MIMIC_SFR_HISTORY_BULGE, bin);
  float *gas = mimic_sage_sfr_history(gal, MIMIC_SFR_HISTORY_BULGE_COLD_GAS, bin);
  float *metals = mimic_sage_sfr_history(gal, MIMIC_SFR_HISTORY_BULGE_COLD_GAS_METALS, bin);
  if (rate == NULL || gas == NULL || metals == NULL) {
    return -1;
  }
  *rate += stars / dt;
  *gas += gal->ColdGas;
  *metals += gal->MetalsColdGas;
  return 0;
}

/**
 * @brief The history reset of a carried galaxy
 *
 *   for(int step = 0; step < STEPS; step++) {
 *       galaxies[ngal].SfrDisk[step] = galaxies[ngal].SfrBulge[step] = 0.0;
 *       galaxies[ngal].SfrDiskColdGas[step] = galaxies[ngal].SfrDiskColdGasMetals[step] = 0.0;
 *       galaxies[ngal].SfrBulgeColdGas[step] = galaxies[ngal].SfrBulgeColdGasMetals[step] = 0.0;
 *   }
 *
 * Zeroes every bin of the six histories of a galaxy carried from its progenitor, whatever its
 * previous or new Type; an orphan's are zeroed too. sage26rate_initialise_merger_clock calls it at
 * joining for every row.
 *
 * @return 0, or -1 for a NULL galaxy (nothing is written)
 */
static inline int mimic_sage_reset_sfr_histories(struct GalaxyData *gal) {
  if (gal == NULL) {
    return -1;
  }
  for (int history = 0; history < MIMIC_SFR_HISTORY_COUNT; history++) {
    for (int bin = 0; bin < MIMIC_SAGE_SFR_STEPS; bin++) {
      *mimic_sage_sfr_history(gal, (enum MimicSageSfrHistory)history, bin) = 0.0f;
    }
  }
  return 0;
}

/** @brief SAGE26's sfr_rate_divisor */
static inline int mimic_sage_sfr_rate_divisor(const int substeps_used) {
  return (substeps_used > 0) ? substeps_used : MIMIC_SAGE_SFR_STEPS;
}

/** @brief SAGE26's sfr_metallicity_divisor */
static inline int mimic_sage_sfr_metallicity_divisor(const int substeps_used) {
  const int n = mimic_sage_sfr_rate_divisor(substeps_used);
  return (n < MIMIC_SAGE_SFR_STEPS) ? n : MIMIC_SAGE_SFR_STEPS;
}

/** @brief The writer's locals, reported to the caller (may be ignored) */
struct MimicSageSfrAverageLocals {
  int sfr_rate_divisor;        /* sfr_norm */
  int sfr_metallicity_divisor; /* met_norm */
  int disk_bins_skipped;       /* bins whose SfrDiskColdGas is not positive */
  int bulge_bins_skipped;      /* bins whose SfrBulgeColdGas is not positive */
};

/**
 * @brief SAGE26's HDF5 writer's averaging of the six histories
 *
 *   float tmp_SfrDisk = 0.0; ... (four float accumulators)
 *   const int sfr_norm = sfr_rate_divisor(g->SubstepsUsed);
 *   const int met_norm = sfr_metallicity_divisor(g->SubstepsUsed);
 *   for(int step = 0; step < STEPS; step++) {
 *       tmp_SfrDisk += g->SfrDisk[step] * UnitMass_in_g / UnitTime_in_s
 *                      * SEC_PER_YEAR / SOLAR_MASS / sfr_norm;           (and SfrBulge)
 *       if(g->SfrDiskColdGas[step] > 0.0)
 *           tmp_SfrDiskZ += g->SfrDiskColdGasMetals[step] / g->SfrDiskColdGas[step] / met_norm;
 *       if(g->SfrBulgeColdGas[step] > 0.0)   (the same for SfrBulgeZ)
 *   }
 *
 * Writes the four results into the galaxy's output scalars SfrDisk and SfrBulge
 * (Msun/yr) and SfrDiskZ and SfrBulgeZ (dimensionless), which are written to the
 * output as they are. Each rate term is a double expression evaluated left to
 * right from the float element and added to the float accumulator in double, then
 * rounded to float; each metallicity term is float arithmetic throughout, the int
 * divisor converted to float. A bin whose gas sample is not positive (zero, -0 or
 * negative) adds no metallicity term; its rate term still counts.
 *
 * @param gal             Galaxy whose SubstepsUsed and histories are read
 * @param unit_mass_in_g  SAGE26's UnitMass_in_g
 * @param unit_time_in_s  SAGE26's UnitTime_in_s (UnitLength_in_cm / UnitVelocity_in_cm_per_s)
 * @param locals          Optional: receives the divisors and skipped-bin counts
 */
static inline void mimic_sage_average_sfr_histories(struct GalaxyData *gal,
                                                    const double unit_mass_in_g,
                                                    const double unit_time_in_s,
                                                    struct MimicSageSfrAverageLocals *locals) {
  if (gal == NULL) {
    return;
  }
  float tmp_sfr_disk = 0.0;
  float tmp_sfr_bulge = 0.0;
  float tmp_sfr_disk_z = 0.0;
  float tmp_sfr_bulge_z = 0.0;
  int disk_bins_skipped = 0;
  int bulge_bins_skipped = 0;

  const int sfr_norm = mimic_sage_sfr_rate_divisor(gal->SubstepsUsed);
  const int met_norm = mimic_sage_sfr_metallicity_divisor(gal->SubstepsUsed);
  for (int step = 0; step < MIMIC_SAGE_SFR_STEPS; step++) {
    const float sfr_disk = *mimic_sage_sfr_history(gal, MIMIC_SFR_HISTORY_DISK, step);
    const float sfr_bulge = *mimic_sage_sfr_history(gal, MIMIC_SFR_HISTORY_BULGE, step);
    const float disk_gas = *mimic_sage_sfr_history(gal, MIMIC_SFR_HISTORY_DISK_COLD_GAS, step);
    const float disk_metals =
        *mimic_sage_sfr_history(gal, MIMIC_SFR_HISTORY_DISK_COLD_GAS_METALS, step);
    const float bulge_gas = *mimic_sage_sfr_history(gal, MIMIC_SFR_HISTORY_BULGE_COLD_GAS, step);
    const float bulge_metals =
        *mimic_sage_sfr_history(gal, MIMIC_SFR_HISTORY_BULGE_COLD_GAS_METALS, step);

    tmp_sfr_disk += sfr_disk * unit_mass_in_g / unit_time_in_s * MIMIC_SAGE_SEC_PER_YEAR /
                    MIMIC_SAGE_SOLAR_MASS / sfr_norm;
    tmp_sfr_bulge += sfr_bulge * unit_mass_in_g / unit_time_in_s * MIMIC_SAGE_SEC_PER_YEAR /
                     MIMIC_SAGE_SOLAR_MASS / sfr_norm;

    if (disk_gas > 0.0) {
      tmp_sfr_disk_z += disk_metals / disk_gas / met_norm;
    } else {
      disk_bins_skipped++;
    }

    if (bulge_gas > 0.0) {
      tmp_sfr_bulge_z += bulge_metals / bulge_gas / met_norm;
    } else {
      bulge_bins_skipped++;
    }
  }

  gal->SfrDisk = tmp_sfr_disk;
  gal->SfrBulge = tmp_sfr_bulge;
  gal->SfrDiskZ = tmp_sfr_disk_z;
  gal->SfrBulgeZ = tmp_sfr_bulge_z;

  if (locals != NULL) {
    locals->sfr_rate_divisor = sfr_norm;
    locals->sfr_metallicity_divisor = met_norm;
    locals->disk_bins_skipped = disk_bins_skipped;
    locals->bulge_bins_skipped = bulge_bins_skipped;
  }
}

/** @brief End the run on a snapshot column outside the arrays, naming the histories `names` */
static inline void mimic_sage_check_history_column(const char *names, const int column) {
  if (column < 0 || column >= MIMIC_SNAPSHOT_ARRAY_LENGTH) {
    FATAL_ERROR("%s: snapshot column %d is outside [0, %d)", names, column,
                MIMIC_SNAPSHOT_ARRAY_LENGTH);
  }
}

/**
 * @brief Add the stars formed in the disk to the per-snapshot histories SFHMassDisk and
 *        MHMetalsDisk
 *
 * The column is the snapshot being evolved to, ctx->snapshot_number, the same for every substep of
 * that snapshot. A column outside [0, MIMIC_SNAPSHOT_ARRAY_LENGTH) is fatal; the run's start-up
 * guard refuses a snapshot list longer than the length, so it never fires on a run that starts.
 *
 * @param gal            The galaxy that formed the stars
 * @param column         The snapshot being evolved to (ctx->snapshot_number)
 * @param locked_stars   Mass that stays in the stars, the recycled fraction excluded (1e10 Msun/h)
 * @param locked_metals  Metals locked in them (1e10 Msun/h)
 */
static inline void mimic_sage_record_disk_history(struct GalaxyData *gal, const int column,
                                                  const double locked_stars,
                                                  const double locked_metals) {
  mimic_sage_check_history_column("SFHMassDisk and MHMetalsDisk", column);
  gal->SFHMassDisk[column] = (float)(gal->SFHMassDisk[column] + locked_stars);
  gal->MHMetalsDisk[column] = (float)(gal->MHMetalsDisk[column] + locked_metals);
}

/**
 * @brief SAGE26's per-snapshot history write for the stars of a burst
 *
 *   galaxies[p].SFHMassBulge[snapnum] += (1.0 - run_params->RecycleFraction) * stars;
 *   galaxies[p].MHMetalsBulge[snapnum] +=
 *       metallicity * (1.0 - run_params->RecycleFraction) * stars + locked_dust;
 *
 * Called after the commit (update_from_star_formation) with the stars committed and the cold-gas
 * metallicity taken before the commit. The column is that of mimic_sage_record_disk_history(), with
 * the same bound: SAGE26 indexes by SnapNum, which evolve_galaxies advances to the halo's snapshot
 * before any physics, while the package's stored SnapNum stays the progenitor's during physics,
 * and it skips a write outside [0, ABSOLUTEMAXSNAPS) silently.
 *
 * SAGE parity: the mass bin is one fma rounded to float; the metal bin's fma (a +0 addend) is
 * added in a second rounding
 *
 * @param gal               The bursting galaxy (SAGE26's merger_centralgal)
 * @param column            The snapshot being evolved to (ctx->snapshot_number)
 * @param stars             The stars committed by update_from_star_formation
 * @param metallicity       The cold-gas metallicity before the commit
 * @param recycle_fraction  RecycleFraction
 */
static inline void mimic_sage_record_burst_history(struct GalaxyData *gal, const int column,
                                                   const double stars, const double metallicity,
                                                   const double recycle_fraction) {
  mimic_sage_check_history_column("SFHMassBulge and MHMetalsBulge", column);
  float *mass_bin = &gal->SFHMassBulge[column];
  float *metal_bin = &gal->MHMetalsBulge[column];

  const double locked_fraction = 1.0 - recycle_fraction;
  *mass_bin = (float)fma(locked_fraction, stars, (double)*mass_bin);

  /* SAGE26's fma(metallicity * (1 - R), stars, locked_dust), locked_dust = +0, written as an
   * explicit fma: a plain product could be fused into the add below under -ffp-contract=fast
   * (GCC's GNU-dialect default), and no compiler folds fma(a, b, +0.0) to a * b */
  const double locked_metals = fma(metallicity * locked_fraction, stars, 0.0);
  *metal_bin = (float)((double)*metal_bin + locked_metals);
}

/**
 * @brief SAGE26's add_galaxies_together history transfer
 *
 *   for(int snap = 0; snap < ABSOLUTEMAXSNAPS; snap++)
 *       galaxies[t].SFHMassBulge[snap] +=
 *           galaxies[p].SFHMassDisk[snap] + galaxies[p].SFHMassBulge[snap];
 *   (and the same for MHMetalsBulge from MHMetalsDisk and MHMetalsBulge)
 *
 * All of the satellite's stars join the target's bulge, so both of its histories go to the
 * target's bulge histories, in float arithmetic throughout (the satellite's two bins summed in
 * float before the add); the satellite's bins are left as they are.
 *
 * @param target     SAGE26's t
 * @param satellite  SAGE26's p
 * @return 0, or -1 for a NULL galaxy (nothing is written)
 */
static inline int mimic_sage_add_satellite_histories(struct GalaxyData *target,
                                                     const struct GalaxyData *satellite) {
  if (target == NULL || satellite == NULL) {
    return -1;
  }
  for (int snap = 0; snap < MIMIC_SNAPSHOT_ARRAY_LENGTH; snap++) {
    target->SFHMassBulge[snap] += satellite->SFHMassDisk[snap] + satellite->SFHMassBulge[snap];
  }
  for (int snap = 0; snap < MIMIC_SNAPSHOT_ARRAY_LENGTH; snap++) {
    target->MHMetalsBulge[snap] += satellite->MHMetalsDisk[snap] + satellite->MHMetalsBulge[snap];
  }
  return 0;
}

/**
 * @brief SAGE26's move_disk_sfh_to_bulge
 *
 *   if(fraction <= 0.0) return;
 *   const double f = (fraction > 1.0) ? 1.0 : fraction;
 *   const float moved = (float)(f * galaxies[p].SFHMassDisk[snap]);
 *   galaxies[p].SFHMassDisk[snap] -= moved;
 *   galaxies[p].SFHMassBulge[snap] += moved;
 *   (for every bin, and the same for MHMetalsDisk into MHMetalsBulge)
 *
 * When a fraction of the disk's stars joins the bulge, the disk is taken as well mixed, so the
 * moved stars carry that fraction of every disk bin, and of every disk metal bin. A major merger
 * moves fraction 1 (deal_with_galaxy_merger, before make_bulge_from_burst); a disk instability
 * moves unstable_stars / (StellarMass - BulgeMass) before BulgeMass grows (check_disk_instability).
 * f comes from the double reservoirs, so the moved mass is the double product (SAGE26 rounds it
 * to float); each float bin rounds when it is stored. Since f <= 1 it is at most the bin, so no
 * disk bin goes negative.
 *
 * @param gal       The galaxy whose disk stars join its bulge
 * @param fraction  The fraction of the disk moved; at most 1 is used, and nothing moves for a
 *                  fraction not above zero
 */
static inline void mimic_sage_move_disk_histories_to_bulge(struct GalaxyData *gal,
                                                           const double fraction) {
  if (gal == NULL || fraction <= 0.0) {
    return;
  }
  const double f = (fraction > 1.0) ? 1.0 : fraction;
  for (int snap = 0; snap < MIMIC_SNAPSHOT_ARRAY_LENGTH; snap++) {
    const double moved = f * gal->SFHMassDisk[snap];
    gal->SFHMassDisk[snap] -= moved;
    gal->SFHMassBulge[snap] += moved;
  }
  for (int snap = 0; snap < MIMIC_SNAPSHOT_ARRAY_LENGTH; snap++) {
    const double moved_metals = f * gal->MHMetalsDisk[snap];
    gal->MHMetalsDisk[snap] -= moved_metals;
    gal->MHMetalsBulge[snap] += moved_metals;
  }
}

#endif /* MIMIC_SHARED_SAGE_SFR_HISTORY_H */
