/**
 * @file    sham_history.h
 * @brief   Quantities read from one branch's peak-mass history
 *
 * A branch is one galaxy followed along its tree. Its history is the galaxy
 * property ShamMpeakHistory, one float per snapshot of the compiled simulation's
 * snapshot list; a run whose own list is shorter leaves the later ones unused.
 * At each snapshot where the branch was observed as a halo it holds the highest
 * Mvir the branch had reached by then, in 1e10 Msun/h, and in every other entry
 * SHAM_HISTORY_UNOBSERVED. An observed entry is therefore never negative and
 * never falls with time. A negative entry says only that the branch was not
 * observed there, so every function steps over it and none reads it as a mass.
 *
 * Definitions, each used with this meaning throughout the package:
 * - running peak at a snapshot: the entry of the last observed snapshot at or
 *   before it, which is the highest mass the branch had reached by then. The
 *   branch's early mass at a given epoch is the running peak at that snapshot.
 * - final value: the entry of the last observed snapshot, the branch's peak mass.
 * - snapshot of the peak: the first observed snapshot whose entry equals the
 *   final value.
 * - formation redshift: the redshift at which the history first reached half its
 *   final value. An observed entry of exactly half gives its own snapshot's
 *   redshift; otherwise redshift is linear in log mass between the last observed
 *   entry below half and the first one at or above it.
 *
 * Each function returns whether its quantity is resolved and writes the value
 * through its last argument only when it is, so no value stands for "unresolved".
 *
 * The functions are pure. They use the C standard library alone and no Mimic
 * header or global, so this file and its source compile on their own.
 */

#ifndef SHAM_HISTORY_H
#define SHAM_HISTORY_H

#include <stdbool.h>

/** Entry of a snapshot at which the branch was not observed; any negative entry is read so */
#define SHAM_HISTORY_UNOBSERVED (-1.0f)

/**
 * @brief   Running peak at or before a snapshot
 *
 * @param   history         Peak-mass history of the branch
 * @param   num_snapshots   Entries in @p history
 * @param   snapshot        Snapshot to look back from; one past the end reads the whole history
 * @param   peak            Receives the running peak, in the history's mass unit
 * @return  false if the branch has no observed snapshot at or before @p snapshot
 */
bool sham_history_running_peak(const float *history, int num_snapshots, int snapshot, float *peak);

/**
 * @brief   Snapshot of the peak
 *
 * @param   history         Peak-mass history of the branch
 * @param   num_snapshots   Entries in @p history
 * @param   snapshot        Receives the snapshot of the peak
 * @return  false if the branch was never observed
 */
bool sham_history_peak_snapshot(const float *history, int num_snapshots, int *snapshot);

/**
 * @brief   Formation redshift
 *
 * @param   history             Peak-mass history of the branch
 * @param   redshifts           Redshift of each snapshot
 * @param   num_snapshots       Entries in @p history and in @p redshifts
 * @param   formation_redshift  Receives the formation redshift
 * @return  false if the branch was never observed or its final value is zero; if its first
 *          observed entry is already above half the final value, so the crossing came before the
 *          branch began; or if it has to interpolate from an entry of zero, which has no logarithm
 */
bool sham_history_formation_redshift(const float *history, const double *redshifts,
                                     int num_snapshots, double *formation_redshift);

#endif /* SHAM_HISTORY_H */
