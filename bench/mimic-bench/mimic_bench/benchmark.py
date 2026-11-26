"""The benchmark: a particle swarm on the real model inside the non-implausible region, the
held-back check of a run, and the confirmation of the best point on another box.

Every evaluation is a stored Mimic run. The swarm (:mod:`mimic_bench.swarm`) moves in the unit
coordinates of the searched parameters, inside the region's bounding box (the whole box when the
region is empty); each generation becomes a proposed design set, is run through the run store
(:func:`mimic_bench.store.run_set`), and each of its runs is scored on its stored reduction. Each
swarm is then polished (:mod:`mimic_bench.polish`): bounded Levenberg-Marquardt steps from its
best point on the score's weighted residuals, every batch a proposed set run the same way.

A run's values (:func:`mimic_bench.training.run_columns`). Each masked column k of the fit
definition takes the run's value ``y_k`` and noise variance ``V_k`` from its statistic's column
transform, ``V_k`` floored at :data:`mimic_bench.training.VARIANCE_FLOOR` as the training data
floors it, so a real run is scored with the variances the emulator was trained on. The zero-count
rule: a column whose run value is NaN takes the value its transform's ``floored_columns`` gives
(the statistic with its count floored at 1, design entry D4; the mass function's empty bin is
log10 of 1 / (volume x bin width)), with that answer's variance; when the transform has no such
capability or gives NaN too, the column has *no value*: it contributes ``+inf`` to the score and
an ``I`` of ``+inf`` to the consistency test, and the run is labelled with the column. So a point
that empties a fitted column without a floored value never beats one that fills it. An empty
mass-function bin scores as a one-galaxy bin: it never beats a filled bin whose value lies nearer
the target, but it can beat a fuller bin when the target is at or below the one-galaxy level.

The score (:func:`score`)::

    score = sum_s w_s sum_{k in mask(s)} (y_k - z_k)^2 / (sigma_obs_k^2 + sigma_disc_s^2 + V_k)

``z_k`` and ``sigma_obs_k`` the fit definition's observed value and sigma, ``sigma_disc_s`` and
``w_s`` its statistic's discrepancy sigma and weight. Reported beside it: each column's residual
``r_k = (y_k - z_k) / sqrt(sigma_obs_k^2 + sigma_disc_s^2 + V_k)`` and weighted chi^2 ``w_s
r_k^2``, the largest ``|r_k|``, the columns scored at a floored value and those without a value,
the chi^2 per statistic, and, informationally and never in the score, the residuals of the fitted
statistics' columns that have a target value but are not masked (D4: "every declared bin with real
data"), with the same denominator, the same zero-count rule and the target kind's own sigma.

Consistency (:func:`consistency`): the implausibility of the run's real values, ``I_k = |y_k -
z_k| / sqrt(V_k + sigma_obs_k^2 + sigma_disc_s^2)`` (no emulator variance), over the masked
columns, under the same rule; the run is :data:`CONSISTENT` when the second-largest ``I_k`` (the
one ``I`` with one column) is below the fit definition's cut, else :data:`OUTSIDE`.

The swarm (:func:`run_swarm`). Searched dimension D; ``size`` particles (default
:func:`default_size`, ``ceil(10 + 2 sqrt(D))``, 18 for D = 13) and ``generations`` batches
(default :data:`DEFAULT_GENERATIONS`, the start batch counted as the first, so ``size x
generations`` evaluations). The seed's :class:`numpy.random.SeedSequence` spawns three streams: the
starts (``size`` distinct draws of the posterior's retained draws, their searched coordinates only,
since the chain's last column, the inert coordinate, is not a run-file parameter, clipped to the
region's bounding box), the swarm's
own draws, and one inert-coordinate seed per generation (the first 32-bit state word of each of
``generations`` words; :func:`mimic_bench.design.proposed_design`). The swarm's starting velocities
follow the start rule (:func:`mimic_bench.swarm.start_velocities`, version
:data:`mimic_bench.swarm.START_RULE_VERSION`): half the distance from each start to another
particle's start, so the first move is bounded by the spread of the posterior-drawn starts (a few
percent of the box) rather than by the box's width. Every row runs at the region's
SubSteps value (the drawn SubSteps coordinate is that integer's ``u_SubSteps`` when the spec varies
SubSteps). A box edge maps to a log-scale parameter's range end within one ULP, as the Sobol
design's mapping does; nothing bench-side clamps it. Generation ``NN`` (01 the start batch) is the
proposed set ``sw-<h>-s<seed>-gNN``, ``<h>`` the first 12 hex digits of the SHA-256 of the
canonical JSON of the fit-definition identity, the region and posterior files' SHA-256 and the
swarm's settings (size, generations, bounds, polish iterations and the start rule's version)
(:func:`swarm_hash`), so a swarm with another region, posterior or settings stores disjoint sets,
and the same swarm again stores the same sets (stored once, never overwritten: storing equal
points again writes nothing). Its provenance holds the region and posterior files with their
SHA-256, the settings, the seed, the generation and its inert seed.

The polish (:func:`mimic_bench.polish.polish`, ``polish_iterations`` iterations, default
:data:`mimic_bench.polish.POLISH_ITERATIONS`; 0 skips it) starts from the swarm's best point. Its
residuals are the fit's weighted standardised residuals over the masked columns,
``sqrt(w_s) (y_k - z_k) / sqrt(sigma_obs_k^2 + sigma_disc_s^2 + V_k)``, read from :func:`score`
itself (:func:`weighted_residuals`), so their sum of squares is the score; a column without a
value makes the point ``+inf``. Its batches are stored, run and read exactly as a generation is,
as the proposed sets ``sw-<h>-s<seed>-pNN`` (:func:`polish_set_name`, ``NN`` the polish batch from
01): ``-p01`` re-reads the swarm's best point (its row takes a fresh inert seed, so its inert
cells differ, but its searched coordinates and SubSteps are the best's, so the run key is the
same: no new run), then
each iteration stores its ``D`` perturbed points and its trial point (``D`` the searched
parameters of non-zero width), so a swarm's polish costs at most ``iterations x (D + 1)`` runs.
Each polish batch takes an inert-coordinate seed extending the same stream
(``generate_state`` with ``generations`` words, plus ``2N + 1`` when ``N`` = ``iterations`` > 0,
so the generations' seeds are unchanged), recorded in its set's provenance with ``phase`` ``polish``
and its batch. Its points join the swarm's history with ``phase`` ``polish`` and the generation
the swarm's last one plus their polish iteration (0 for the re-read); the swarm's best is the
best over both phases, and the agreement and every reported score use it.

Lock sequence: :func:`~mimic_bench.store.store_proposed_set` takes the store lock, stores the
generation's set, rewrites the manifest and releases the lock; :func:`~mimic_bench.store.run_set`
then takes it again to run the set. The store is unlocked between them, which is safe because a
stored proposed set is immutable (a later store under its name must hold equal bytes) and the run
re-resolves it under its own lock through the digest-checking resolver
(:func:`mimic_bench.store.stored_design`). The runs' columns are then read holding the lock once
more and scored with it released. A run that fails, or has no reduction, scores ``+inf``, is
listed with its key and reason (the store's record of its latest attempt), and the swarm
continues. Runs are reused when their keys are stored, a failed one included (the PM's plan
decision D2): a key whose latest attempt failed (``unverified``, or ``failed`` for the reducer set)
is reused as a failure with its stored reason and never re-run
(:func:`~mimic_bench.store.run_set` with ``reuse_failures``), so a rerun reproduces the swarm,
its sets and ``benchmark.json`` exactly. Retrying failed runs is a new benchmark (new ``--seeds``):
re-running a swarm's key outside the benchmark (``run --set`` on one of its sets) changes a stored
outcome, so every later rerun of that benchmark would compute another next generation and stop.
Every generation's ``run_set`` must plan its keys with the executable, the inputs and the
reducer set the benchmark started with (recorded in ``benchmark.json`` as ``run_keys_from``,
beside the scoring code's SHA-256); ``run_set`` checks this right after hashing its inputs, before
any key is planned or run, so a rebuild, changed tree files or a reducer edit between generations
stops the benchmark, naming what changed, without spending a generation of runs or mixing
builds. Any change to ``run_keys_from`` (a rebuild, changed trees, a reducer edit, an edited
column transform) gives the benchmark a new directory but not new set names (the swarm hash does
not cover it). After a rebuild or changed trees the same seeds reuse the stored sets and stop where
a generation diverges, so such a benchmark needs new ``--seeds``. A reducer edit or a change to
the scoring code (an edited column transform, or the training code) also makes the region stale:
its reducer set is not the spec's, or its emulator's recorded training identity (which hashes the
transforms' and the training code) is not the one its training sets give under the current code,
and the benchmark refuses it before any run. The remedy is to refit the emulator (``emulate``) and
recompute the region with its posterior (``region --posterior``); new ``--seeds`` alone would
reuse the stale region.

A swarm that cannot go on stops the benchmark (:class:`BenchmarkStopped`, exit 2, naming the seed,
the generation and why, ``benchmark.json`` not written; the sets and runs stored so far remain and
are reused): a refusal of the store, the run command or a reader after its first set is stored (a
store locked by another command between the steps; a stored generation set that differs from the one
recomputed now, because the swarm's inputs or an earlier generation's stored run outcomes changed
since it was stored, or, at the first generation, the design mapping or the stored file changed; the
message says to use new ``--seeds``), a fatal error of the run command (an input changed during it,
a commit or version mismatch), or a generation whose run keys would be planned with another
executable, inputs or reducer set (refused before any of its runs). SIGINT (Ctrl-C) at any step, and
SIGTERM during a run command, interrupt the benchmark (exit 2, :class:`BenchmarkInterrupted`);
SIGTERM outside a run command is not handled (the process ends by the signal's default action). An
interruption after ``benchmark.json`` is written says so. A refusal before any set is stored is a
refused input (:class:`BenchmarkError`, exit 1) whose message carries the same seed, generation and
reason (a differing stored set at the first generation, say); a
:class:`~mimic_bench.store.StoreError` before any set is stored (a missing executable, unreadable
inputs) exits 2, as for ``run``.

Agreement (:func:`agreement`, D4 item 6(e)): the best scores of the swarms agree when their spread
(largest minus smallest) is at most ``score_margin + score_fraction x`` the lowest (2 and 0.05 by
default); each parameter passed as constrained agrees when the spread of the swarms' best values,
in its scale coordinate (log10 of the value for a ``log`` parameter), is at most the width of its
posterior's 68% central interval in the same coordinate. Every value is reported beside its
comparison, and the thresholds are passed in.

The command (:func:`benchmark_command`, ``mimic-bench.py benchmark --spec S --fit F --emulator ID
--region DIR [--seeds A,B,C] [--size N] [--generations N] [--polish-iterations 5] [--workers N]
[--score-margin 2] [--score-fraction 0.05] [--width-threshold 0.70] [--r-threshold 0.5]``)
refuses ``--polish-iterations`` above :data:`MAX_POLISH_ITERATIONS` (exit 1), and, before any run, a
region directory without ``region.json``, ``posterior.json`` and ``posterior-draws.npz`` (``region
--posterior`` writes them), a region of another fit definition or emulator, a posterior of
another format version than :data:`mimic_bench.posterior.FORMAT_VERSION` (refit the emulator and
compute a new region with ``--posterior``) or whose recorded region or draws file is not the one
on disk, a region recorded for another spec file (its
SHA-256) or another reducer-set identity than the spec now gives, a region SubSteps value the spec's
rows cannot carry, an emulator that is not stored and verified, and a stale emulator: one whose
recorded training identity is not the one its recorded training sets give now under the current
code (:func:`mimic_bench.region.emulator_training`, the check a region applies when it is computed:
a changed run, reduction, column transform or training code), the identity and both values named
(the region's fit-definition identity is checked against the current one, which hashes the fit code,
too). It runs three swarms one after another (the store lock is exclusive and not re-entrant),
chooses the best of all (the lowest score; the earlier on a tie), labels it by the consistency rule,
breaks its score down over the fit's statistics, and judges agreement over the parameters
:func:`mimic_bench.posterior.classify` flags constrained (degenerate or not), from the posterior's
draws re-summarised at the posterior's levels with the thresholds given, over the searched
parameters only (:func:`posterior_classes`). It writes
``<store>/benchmarks/<fit id>-<settings hash>/benchmark.json`` holding the store lock, the settings
hash the first 12 hex digits of the SHA-256 of the canonical JSON of the region and posterior files'
SHA-256, the emulator, the seeds, size, generations, polish iterations, start rule's version and
thresholds, and what fixes its runs and
scores (``run_keys_from``): the executable's SHA-256, ``inputs_sha256`` (the tree files and scale
factors), the reducer-set identity and the scoring code's SHA-256 (:func:`settings_hash`), so a
rebuilt Mimic, changed trees, a reducer edit or an edited column transform write a new directory
rather than replacing a ``benchmark.json`` of other runs or scores; a rebuild or changed trees then
need new ``--seeds``, and a reducer edit or an edited column transform a refitted emulator and a
recomputed region (see above). Each input file (the spec, fit-definition, region, posterior and
draws files) is recorded beside its SHA-256 by one canonical spelling (:func:`canonical_spelling`:
resolved, each component as its parent directory lists it, relative to the store when inside it), so
a rerun naming the same files through other spellings writes the same bytes. ``benchmarks/`` is
outside the store's manifest (which covers ``runs/`` and ``designs/``): the file records the SHA-256
of the spec, fit-definition, region, posterior and draws files. Its content is deterministic in its
inputs (no wall time, no worker count, no per-invocation outcome), so a rerun rewrites the same
bytes and a SHA-256 citing it stays valid. It holds the best run's key, unit coordinates and
parameter values (the held-back comparison is the ``check`` command's), every identity, setting and
seed, every swarm's history (each point with its ``phase``), failures and polish record (its
iterations, accepted steps, final damping, stop reason, frozen parameters, sets, their inert seeds
and the runs it made), in layout :data:`BENCHMARK_FORMAT_VERSION`. It exits 0 when every run
succeeded and 2, its output still written, when any run failed; 2, ``benchmark.json`` not
written, when a swarm stops or is interrupted.

The held-back check (:func:`check`, D4 item 7). A check definition
(:func:`mimic_bench.fit_definition.load_check_definition`) holds held-back statistics only and is
never an objective: :func:`score`, :func:`consistency` and :func:`run_swarm` refuse one
(:class:`BenchmarkError`), and the ``benchmark`` command's fit-definition loader refuses its file
(no weight, no cut, held-back statistics). Per held-back statistic and per observed point ``p`` of
a masked column ``k`` (one point per matched table row when the statistic's target kind has
``observed_rows``, so a snapshot matched to several surveys' rows gives several points, never one
combined value), the residual ``r_p = (y_k - z_p) / sqrt(sigma_p^2 + sigma_disc^2 + V_k)`` and
``chi2_p = r_p^2``, ``V_k`` floored as for the score, under the zero-count rule (a point whose
column has no model value has ``chi2_p = +inf`` and counts as beyond any limit). Each statistic
reports its ``chi^2`` per point, the points with ``|r_p|`` above the sigma limit, its masked columns
without real data (no observed value: a target kind without ``observed_rows`` gives a column
matched to several rows none) and its denominators, judged against thresholds passed in; the
``check`` command passes D4's benchmark thresholds (:data:`DEFAULT_CHECK_CHI2_PER_POINT`,
:data:`DEFAULT_CHECK_SIGMA`).

The check command (:func:`check_command`, ``mimic-bench.py check --spec S --check C --run
KEY|--benchmark FILE``) compares one stored run, named by its key or as the best run a
``benchmark.json`` of the same spec file records, with the check definition, reading the run's
columns (:func:`mimic_bench.training.run_columns`) holding the store lock, and writes
``<store>/checks/<check id>-<run key>/check.json`` holding it: the spec file's SHA-256, the
reducer-set identity, the check definition's file, SHA-256 and identity, the run key, the scoring
code's SHA-256 (the column transforms), the thresholds and every point's comparison. ``checks/``
is outside the store's manifest. The file's content is deterministic in what the comparison rests
on and does not record how the run was named, so the same check of the same run gives the same
bytes either way. It records each source path resolved, and a written ``check.json`` is never
replaced: a rerun whose document equals it but for those paths (:data:`CHECK_PATH_FIELDS`; the
same files spelled from another directory, relative or absolute, identified by their SHA-256)
writes nothing, and one whose content differs otherwise (a changed spec file, reducer set or
scoring code) is refused (exit 1), naming the fields that differ. It exits 0 when the file is
written or unchanged, whatever the verdicts.

The confirm command (:func:`confirm_command`, ``mimic-bench.py confirm --spec S --benchmark FILE
--box FIRST,LAST [--timeout-s 900]``) re-runs a benchmark's best point on another box of tree files
(the whole Millennium box, 0-511, say) and compares it with the same point's run on the spec's box.
The spec is loaded and its box replaced in memory (:func:`mimic_bench.calibration_spec.with_box`,
refused, exit 1, when the box is not within the simulation's files or is the spec's own). The point
is the one ``benchmark.json`` records (:func:`read_benchmark_best`: the file must be the
``benchmark.json`` the spec's store holds in its directory, the same file however it is spelled
(:meth:`pathlib.Path.samefile`) and the same bytes, of the same spec file): a one-row proposed set
``cf-<h>`` (:func:`confirm_set_name`, ``<h>`` the first 12 hex digits of the SHA-256 of the
canonical JSON of the benchmark file's SHA-256 and the box, :func:`confirm_hash`) built from its
recorded unit coordinates at the benchmark's SubSteps (:func:`confirm_design`), so its physical
values are the benchmark run's bit for bit (checked) and, on the spec's box, its run key is the
benchmark's best key (checked, holding the store lock, before anything is stored: a rebuild, changed
tree files or template since the benchmark is refused). On the declared box the run has its own key
(the box is in the key) and its own reducer-set identity (the volume is in it). Before the set is
stored, the best run's columns on the spec's box are read (refused, exit 1, when it is not stored,
verified and reduced) and the declared box's inputs are hashed; a ``confirm-<h>.json`` already
written for a run planned with another executable, inputs or reducer set, or one that is not a
confirmation file (not JSON, not a JSON object, or without a ``runs.box`` mapping), is refused then
(exit 1, nothing run), not after the run. ``--timeout-s`` is checked as the run command checks it
(positive; exit 2, a usage mistake) before anything else. The set is stored
(:func:`~mimic_bench.store.store_proposed_set`) and run through the store
(:func:`~mimic_bench.store.run_set` on the box-overridden spec, checked to plan its key with the
executable, inputs and reducer set hashed before), with the same lock sequence as a swarm's
generation; a stored run is reused, and a key whose latest attempt failed is run again as a new
attempt (``retry_failed``: the ``run`` command cannot retry it, since its spec has the spec's own
box), so a rerun after a failure retries the run. Every column of every statistic of the two runs is
then compared (:func:`compare_runs`, :data:`CONFIRM_NOTE`): each value under the zero-count rule and
the difference ``(y_box - y_spec_box) / sqrt(max(V_spec_box, V_box))`` in units of the larger noise
sigma. The comparison is written to ``<store>/benchmarks/<benchmark directory>/confirm-<h>.json``
(the PM's plan decision D3, the ``<h>`` of the set's name) holding the spec and benchmark files with
their SHA-256, the two boxes, both runs' keys, reducer-set identities, executable and inputs, the
scoring code's SHA-256 and every column; it is never replaced: a rerun whose content equals it but
for the paths (:data:`CONFIRM_PATH_FIELDS`) writes nothing, and other content stops the command
(exit 2, the run already made). It exits 0 when the file is written or unchanged; 2 when the run
fails, has no reduction or cannot be read or compared, the store is locked between the steps or the
run command refuses the set after it is stored, an input changes, or the run is interrupted (the set
and run stored remain and are reused).

Usage:
    status = benchmark_command(spec_path, repo_root, fit_path, emulator_id, region_dir)
    status = check_command(spec_path, repo_root, check_path, run_key=key)
    status = confirm_command(spec_path, repo_root, benchmark_file, 0, 511)
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

import numpy as np
import scipy
from mimic_bench.calibration_spec import (
    SUBSTEPS_KEY,
    CalibrationSpec,
    load_calibration_spec,
    with_box,
)
from mimic_bench.component_contracts import Column, ObservedColumn, canonical_json, target_columns
from mimic_bench.design import (
    SUBSTEPS_COLUMN,
    SobolDesign,
    SobolDesignError,
    proposed_cells,
    proposed_design,
)
from mimic_bench.extensions import ExtensionError, UnlistableDirectoryError, listed_spelling
from mimic_bench.fit_definition import (
    CheckDefinition,
    FitDefinition,
    FitStatistic,
    load_check_definition,
    load_fit_definition,
)
from mimic_bench.multi_emulator import load_emulator
from mimic_bench.polish import POLISH_ITERATIONS, PolishResult, polish
from mimic_bench.posterior import (
    POSTERIOR_JSON,
    POSTERIOR_NPZ,
    Draws,
    ParameterClass,
    Summary,
    classify,
    refuse_format,
    summarise,
)
from mimic_bench.provenance import sha256_bytes
from mimic_bench.reduction import reducer_set_identity
from mimic_bench.region import REGION_JSON, RegionError, emulator_training, read_region
from mimic_bench.sensitivity import SensitivityError
from mimic_bench.store import (
    DESIGNS,
    EXIT_OK,
    INPUTS_HASH_CACHE,
    KEY_FAILED,
    RUN_TIMEOUT_S,
    PlannedKeysChanged,
    StoreError,
    StoreInputs,
    StoreLock,
    StoreLockedError,
    _write_atomic,
    check_run_arguments,
    malformed_record,
    plan_runs,
    prepare_inputs,
    read_record,
    run_set,
    store_proposed_set,
)
from mimic_bench.swarm import START_RULE_VERSION, minimise
from mimic_bench.training import (
    VARIANCE_FLOOR,
    RunColumns,
    TrainingError,
    code_sha256,
    run_columns,
)

FORMAT_VERSION = 1
"""The version of the layouts of ``check.json`` and a confirmation (``confirm-<h>.json``)."""

BENCHMARK_FORMAT_VERSION = 2
"""The version of ``benchmark.json``'s layout: 2 adds each swarm's polish record and each
evaluation's ``phase``; a ``benchmark.json`` of any other version is refused by its readers."""

BENCHMARKS = "benchmarks"
BENCHMARK_JSON = "benchmark.json"

CONSISTENT = "consistent"
OUTSIDE = "best attainable, outside the region"
"""A run's consistency labels (:func:`consistency`)."""

DEFAULT_GENERATIONS = 12
"""Batches of a swarm, the start batch counted as the first."""

MAX_GENERATIONS = 99
"""The most batches a swarm may have (its sets number them with two digits)."""

DEFAULT_SEEDS = (1, 2, 3)
"""The three swarms' seeds."""

SEED_MAX = 9_999_999_999
"""The largest swarm seed (ten digits, so a set name stays within the store's pattern)."""

DEFAULT_SCORE_MARGIN = 2.0
DEFAULT_SCORE_FRACTION = 0.05
"""The best scores agree when their spread is at most ``margin + fraction x`` the lowest."""

DEFAULT_WIDTH_THRESHOLD = 0.70
DEFAULT_R_THRESHOLD = 0.5
"""The thresholds :func:`mimic_bench.posterior.classify` flags parameters with (D4 item 6(a))."""

AGREEMENT_LEVEL = 0.68
"""The posterior interval a constrained parameter's best values are compared with."""

SET_PREFIX = "sw"
"""The prefix of a swarm's proposed sets."""

MAX_POLISH_ITERATIONS = 49
"""The most polish iterations: ``N`` iterations store at most ``2N + 1`` batches, numbered with two
digits (``-p01`` to ``-p99``), so ``2N + 1 <= 99``."""

SWARM, POLISH = "swarm", "polish"
"""An evaluation's ``phase``: a swarm generation's or the polish's."""

SCORE_NOTE = (
    "score = sum over the fit's masked columns of weight x (y - z)^2 / (sigma_obs^2 + "
    "sigma_disc^2 + V), V the run's own noise variance from its column transform floored at "
    f"{VARIANCE_FLOOR:g} as in training; a column without a run value takes its count-floored "
    "value (count floored at 1) when its transform gives one, otherwise it scores +inf"
)

CHECKS = "checks"
CHECK_JSON = "check.json"

DEFAULT_CHECK_CHI2_PER_POINT = 1.5
DEFAULT_CHECK_SIGMA = 3.0
"""D4's benchmark thresholds for a held-back check, which the ``check`` command passes to
:func:`check`: chi^2 per point at most 1.5 and no point beyond 3 sigma."""

RUN_KEY_PATTERN = re.compile(r"[0-9a-f]{64}")
"""A run key: 64 lowercase hex digits."""

CHECK_NOTE = (
    "per held-back point p of column k: r = (y_k - z_p) / sqrt(sigma_p^2 + sigma_disc^2 + V_k), "
    "chi2 = r^2, V_k the run's own noise variance from its column transform floored at "
    f"{VARIANCE_FLOOR:g} as in training; a column without a run value takes its count-floored "
    "value when its transform gives one, otherwise its points have chi2 +inf and count as beyond "
    "the sigma limit; each matched table row is its own point, rows never combined"
)

CHECK_MANIFEST_NOTE = (
    "checks/ is outside the store's manifest (runs/ and designs/); this file records the SHA-256 "
    "of the spec and check-definition files"
)

MANIFEST_NOTE = (
    "benchmarks/ is outside the store's manifest (runs/ and designs/); this file records the "
    "SHA-256 of the spec, fit-definition, region, posterior and draws files"
)


class BenchmarkError(ValueError):
    """A benchmark that cannot be made as asked: settings out of range, a region directory without
    the posterior files, a region or posterior that is not of the fit definition, emulator or spec
    given, or an altered posterior. A refused input (exit 1)."""


class BenchmarkInterrupted(RuntimeError):
    """SIGINT or SIGTERM halted a swarm's runs: the benchmark stops (exit 2) and
    ``benchmark.json`` is not written; the sets stored and runs made so far remain in the store
    and are reused by a rerun."""


class BenchmarkStopped(RuntimeError):
    """A swarm stopped at a generation (exit 2 once a set is stored): a refusal of the store, the
    run command or a reader (a store locked by another command between the steps, a stored
    generation set that differs from the one recomputed now, a training refusal) or a fatal error
    of the run command (an input changed, a commit or version mismatch). ``benchmark.json`` is
    not written; the sets stored and runs made so far remain and are reused.

    Attributes:
        stored: How many sets the swarm that stopped had stored (0 when it stopped at its first
            generation's set, or after the swarms).
    """

    def __init__(self, message: str, stored: int = 0) -> None:
        super().__init__(message)
        self.stored = stored


def _stopped(
    seed: int, generation: int, why: str, stored: int, batch: int | None = None
) -> BenchmarkStopped:
    where = f"generation {generation}"
    if batch is not None:
        where = f"polish batch {batch:02d} (generation {generation})"
    return BenchmarkStopped(f"swarm seed {seed} stopped at {where}: {why}", stored)


def default_size(dimension: int) -> int:
    """The default swarm size, ``ceil(10 + 2 sqrt(D))`` (18 for D = 13)."""
    return int(math.ceil(10.0 + 2.0 * math.sqrt(dimension)))


def _number(value: float) -> float | None:
    """A float for JSON: None for NaN or an infinity."""
    return float(value) if math.isfinite(value) else None


# A run's values under the zero-count rule.


@dataclass(frozen=True)
class RunValue:
    """One column's value for scoring: the run's, or its floored one, or none.

    Attributes:
        y: The value (NaN when the column has none).
        variance: Its noise variance, floored at :data:`VARIANCE_FLOOR` (NaN when none).
        floored: Whether ``y`` is the count-floored value.
    """

    y: float
    variance: float
    floored: bool

    @property
    def has_value(self) -> bool:
        return math.isfinite(self.y)


def _value(columns: Sequence[Column], floored: Sequence[Column] | None, index: int) -> RunValue:
    """Column ``index``'s value under the zero-count rule (see the module docstring)."""
    column = columns[index]
    if math.isfinite(column.y):
        return RunValue(column.y, max(column.variance, VARIANCE_FLOOR), False)
    if floored is not None and math.isfinite(floored[index].y):
        return RunValue(floored[index].y, max(floored[index].variance, VARIANCE_FLOOR), True)
    return RunValue(math.nan, math.nan, False)


def _require_masked(fit: FitDefinition) -> None:
    """Refuse a fit definition with no masked column (nothing to score or judge).

    Raises:
        TrainingError: Naming the fit definition.
    """
    if not any(statistic.observed for statistic in fit.statistics):
        raise TrainingError(f"fit definition {fit.name!r} has no masked column to score")


def _masked(fit: FitDefinition, run: RunColumns):
    """Per masked column, in the fit's order: its statistic, observed column and run value."""
    for statistic in fit.statistics:
        if statistic.name not in run.statistics:
            raise TrainingError(f"run {run.key}: no columns of statistic {statistic.name!r}")
        columns = run.statistics[statistic.name]
        index = {column.label: i for i, column in enumerate(columns)}
        floored = run.floored.get(statistic.name)
        for observed in statistic.observed:
            yield statistic, observed, _value(columns, floored, index[observed.column.label])


# The score.


@dataclass(frozen=True)
class ScoredColumn:
    """One masked column's part of a score.

    Attributes:
        statistic, label: The column.
        weight: Its statistic's weight.
        y: The run's value (or floored value; NaN without one).
        target, sigma_obs: The observed value and sigma.
        sigma_disc: Its statistic's discrepancy sigma.
        variance: The run's noise variance (floored; NaN without a value).
        residual: ``(y - z) / sqrt(sigma_obs^2 + sigma_disc^2 + V)`` (NaN without a value).
        chi2: ``weight x residual^2`` (``+inf`` without a value).
        floored: Whether ``y`` is the count-floored value.
    """

    statistic: str
    label: str
    weight: float
    y: float
    target: float
    sigma_obs: float
    sigma_disc: float
    variance: float
    residual: float
    chi2: float
    floored: bool

    @property
    def has_value(self) -> bool:
        return math.isfinite(self.y)

    def as_json(self) -> dict[str, Any]:
        return {
            "statistic": self.statistic,
            "label": self.label,
            "weight": self.weight,
            "y": _number(self.y),
            "target": self.target,
            "sigma_obs": self.sigma_obs,
            "sigma_disc": self.sigma_disc,
            "variance": _number(self.variance),
            "residual": _number(self.residual),
            "weighted_chi2": _number(self.chi2),
            "floored": self.floored,
            "has_value": self.has_value,
        }


@dataclass(frozen=True)
class UnmaskedColumn:
    """A fitted statistic's column with a target value that the fit does not mask: reported,
    never scored.

    Attributes:
        statistic, label: The column.
        y: The run's value under the zero-count rule (NaN without one).
        target, sigma_obs: The target kind's value and sigma (the sigma may be NaN).
        residual: As :attr:`ScoredColumn.residual` (NaN without a value or a finite sigma).
        floored: Whether ``y`` is the count-floored value.
    """

    statistic: str
    label: str
    y: float
    target: float
    sigma_obs: float
    residual: float
    floored: bool

    def as_json(self) -> dict[str, Any]:
        return {
            "statistic": self.statistic,
            "label": self.label,
            "y": _number(self.y),
            "target": self.target,
            "sigma_obs": _number(self.sigma_obs),
            "residual": _number(self.residual),
            "floored": self.floored,
        }


@dataclass(frozen=True)
class Score:
    """What :func:`score` returns (see the module docstring).

    Attributes:
        key: The run key.
        total: The score (``+inf`` when a masked column has no value).
        columns: Each masked column's part, in the fit's order.
        unmasked: The fitted statistics' unmasked columns with a target value (information).
    """

    key: str
    total: float
    columns: tuple[ScoredColumn, ...]
    unmasked: tuple[UnmaskedColumn, ...]

    @property
    def largest(self) -> ScoredColumn | None:
        """The column with the largest ``|residual|`` among those with a value (the first on a
        tie), or None when none has one."""
        valued = [column for column in self.columns if column.has_value]
        return max(valued, key=lambda column: abs(column.residual)) if valued else None

    @property
    def floored(self) -> tuple[tuple[str, str], ...]:
        """The columns scored at their count-floored value."""
        return tuple((c.statistic, c.label) for c in self.columns if c.floored)

    @property
    def missing(self) -> tuple[tuple[str, str], ...]:
        """The columns without a value (each scored ``+inf``)."""
        return tuple((c.statistic, c.label) for c in self.columns if not c.has_value)

    @property
    def weighted_residuals(self) -> np.ndarray:
        """Each masked column's weighted standardised residual ``sqrt(w_s) x r_k``, in the fit's
        order (NaN for a column without a value): the residuals whose sum of squares is
        :attr:`total` (to rounding), which the polish minimises."""
        return np.array(
            [math.sqrt(column.weight) * column.residual for column in self.columns],
            dtype=np.float64,
        )

    def per_statistic(self) -> dict[str, float]:
        """The weighted chi^2 summed per statistic, in the fit's order."""
        totals: dict[str, float] = {}
        for column in self.columns:
            totals[column.statistic] = totals.get(column.statistic, 0.0) + column.chi2
        return totals

    def as_json(self) -> dict[str, Any]:
        largest = self.largest
        return {
            "key": self.key,
            "score": _number(self.total),
            "rule": SCORE_NOTE,
            "statistics": [
                {"statistic": name, "weighted_chi2": _number(value)}
                for name, value in self.per_statistic().items()
            ],
            "largest_abs_residual_column": (
                None
                if largest is None
                else {
                    "statistic": largest.statistic,
                    "label": largest.label,
                    "signed_residual": largest.residual,
                    "abs_residual": abs(largest.residual),
                }
            ),
            "floored": [list(column) for column in self.floored],
            "without_value": [list(column) for column in self.missing],
            "columns": [column.as_json() for column in self.columns],
            "unmasked_information": [column.as_json() for column in self.unmasked],
        }


def _all_observed(fit: FitDefinition, statistic: FitStatistic) -> tuple[ObservedColumn, ...]:
    """Every column's observed value of a fitted statistic, through its target kind and the fit's
    error model (as :func:`mimic_bench.fit_definition.load_fit_definition` computed them)."""
    spec = fit.spec
    definition = next(s for s in spec.statistics if s.name == statistic.name)
    kind = spec.registry.target_kind(definition.target_kind)
    observed = kind.observed(definition.target, target_columns(definition), statistic.error_model)
    return tuple(observed.columns)


def _unmasked(fit: FitDefinition, run: RunColumns) -> tuple[UnmaskedColumn, ...]:
    """The fitted statistics' unmasked columns with a finite target value, with their residuals."""
    result = []
    for statistic in fit.statistics:
        columns = run.statistics[statistic.name]
        floored = run.floored.get(statistic.name)
        for index, observed in enumerate(_all_observed(fit, statistic)):
            if observed.column.label in statistic.mask or not math.isfinite(observed.value):
                continue
            value = _value(columns, floored, index)
            residual = math.nan
            if value.has_value and math.isfinite(observed.sigma) and observed.sigma >= 0:
                denominator = observed.sigma**2 + statistic.sigma_disc**2 + value.variance
                residual = (value.y - observed.value) / math.sqrt(denominator)
            result.append(
                UnmaskedColumn(
                    statistic.name,
                    observed.column.label,
                    value.y,
                    float(observed.value),
                    float(observed.sigma),
                    residual,
                    value.floored,
                )
            )
    return tuple(result)


def score(fit: FitDefinition, run_columns: RunColumns) -> Score:
    """A run's score under a fit definition (see the module docstring): the weighted chi^2 over
    its masked columns, each run variance floored at :data:`VARIANCE_FLOOR` as training floors
    it, under the zero-count rule, with the residuals, the per-column weighted chi^2, the floored
    and valueless columns and the unmasked columns' residuals (information).

    Args:
        fit: The fit definition.
        run_columns: The run's columns of (at least) the fit's statistics
            (:func:`mimic_bench.training.run_columns`).

    Raises:
        BenchmarkError: If ``fit`` is a check definition (never an objective).
        TrainingError: If the fit definition has no masked column, or the run's columns lack a
            fitted statistic.
    """
    _refuse_check_definition(fit, "score()")
    _require_masked(fit)
    parts = []
    for statistic, observed, value in _masked(fit, run_columns):
        if value.has_value:
            denominator = observed.sigma**2 + statistic.sigma_disc**2 + value.variance
            residual = (value.y - observed.value) / math.sqrt(denominator)
            chi2 = statistic.weight * residual**2
        else:
            residual, chi2 = math.nan, math.inf
        parts.append(
            ScoredColumn(
                statistic.name,
                observed.column.label,
                float(statistic.weight),
                value.y,
                float(observed.value),
                float(observed.sigma),
                float(statistic.sigma_disc),
                value.variance,
                residual,
                chi2,
                value.floored,
            )
        )
    total = math.fsum(part.chi2 for part in parts) if all(p.has_value for p in parts) else math.inf
    return Score(run_columns.key, total, tuple(parts), _unmasked(fit, run_columns))


def weighted_residuals(fit: FitDefinition, run_columns: RunColumns) -> np.ndarray:
    """A run's weighted standardised residuals over the fit's masked columns, ``sqrt(w_s) (y_k -
    z_k) / sqrt(sigma_obs_k^2 + sigma_disc_s^2 + V_k)``, from :func:`score` itself
    (:attr:`Score.weighted_residuals`), so their sum of squares is the score; NaN for a column
    without a value.

    Raises:
        As :func:`score`.
    """
    return score(fit, run_columns).weighted_residuals


# Consistency.


@dataclass(frozen=True)
class Consistency:
    """What :func:`consistency` returns.

    Attributes:
        key: The run key.
        columns: ``(statistic, label)`` of each masked column, in the fit's order.
        I: Each column's implausibility on the run's real values (``+inf`` without a value).
        largest, second: The largest and second-largest ``I`` (both the one ``I`` with one
            column).
        largest_column, second_column: The columns that gave them.
        cut: The fit definition's implausibility cut.
        missing: The columns without a value.
        floored: The columns judged at their count-floored value.
    """

    key: str
    columns: tuple[tuple[str, str], ...]
    I: tuple[float, ...]
    largest: float
    second: float
    largest_column: tuple[str, str]
    second_column: tuple[str, str]
    cut: float
    missing: tuple[tuple[str, str], ...]
    floored: tuple[tuple[str, str], ...]

    @property
    def label(self) -> str:
        """:data:`CONSISTENT` when the second-largest ``I`` is below the cut, else
        :data:`OUTSIDE`."""
        return CONSISTENT if self.second < self.cut else OUTSIDE

    def as_json(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "label": self.label,
            "cut": self.cut,
            "largest": _number(self.largest),
            "largest_column": list(self.largest_column),
            "second_largest": _number(self.second),
            "second_largest_column": list(self.second_column),
            "I": [
                {"statistic": s, "label": label, "I": _number(value)}
                for (s, label), value in zip(self.columns, self.I, strict=True)
            ],
            "without_value": [list(column) for column in self.missing],
            "floored": [list(column) for column in self.floored],
            "variance": "no emulator variance (Var_k = 0): the run's real values",
        }


def consistency(fit: FitDefinition, run_columns: RunColumns) -> Consistency:
    """The consistency of a run's real values with a fit definition (see the module docstring):
    per masked column ``I_k = |y_k - z_k| / sqrt(V_k + sigma_obs_k^2 + sigma_disc^2)``, ``V_k``
    floored at :data:`VARIANCE_FLOOR` as training floors it, under the zero-count rule, the run
    labelled by its second-largest ``I_k`` against the fit's cut.

    Raises:
        BenchmarkError: If ``fit`` is a check definition (never an objective).
        TrainingError: If the fit definition has no masked column, or the run's columns lack a
            fitted statistic.
    """
    _refuse_check_definition(fit, "consistency()")
    _require_masked(fit)
    names, values, missing, floored = [], [], [], []
    for statistic, observed, value in _masked(fit, run_columns):
        name = (statistic.name, observed.column.label)
        names.append(name)
        if value.has_value:
            denominator = value.variance + observed.sigma**2 + statistic.sigma_disc**2
            values.append(abs(value.y - observed.value) / math.sqrt(denominator))
        else:
            values.append(math.inf)
            missing.append(name)
        if value.floored:
            floored.append(name)
    order = sorted(range(len(values)), key=lambda k: -values[k])  # stable: the first on a tie
    top = order[0]
    runner = order[1] if len(order) > 1 else top
    return Consistency(
        key=run_columns.key,
        columns=tuple(names),
        I=tuple(values),
        largest=values[top],
        second=values[runner],
        largest_column=names[top],
        second_column=names[runner],
        cut=float(fit.implausibility_cut),
        missing=tuple(missing),
        floored=tuple(floored),
    )


# The held-back check.


@dataclass(frozen=True)
class CheckedPoint:
    """One observed point of a held-back statistic, compared with a run.

    Attributes:
        statistic, label: The point's column.
        rows: The table rows the point stands for (from its provenance), or None.
        y: The run's value (or floored value; NaN without one).
        target, sigma_obs: The point's observed value and sigma.
        sigma_disc: Its statistic's discrepancy sigma.
        variance: The run's noise variance (floored; NaN without a value).
        residual: ``(y - z_p) / sqrt(sigma_p^2 + sigma_disc^2 + V)`` (NaN without a value).
        chi2: ``residual^2`` (``+inf`` without a value).
        floored: Whether ``y`` is the count-floored value.
    """

    statistic: str
    label: str
    rows: tuple[int, ...] | None
    y: float
    target: float
    sigma_obs: float
    sigma_disc: float
    variance: float
    residual: float
    chi2: float
    floored: bool

    @property
    def has_value(self) -> bool:
        return math.isfinite(self.y)

    def beyond(self, sigma_limit: float) -> bool:
        """Whether ``|residual|`` exceeds ``sigma_limit``; a point without a model value is beyond
        (its ``I`` is ``+inf`` under the zero-count rule)."""
        return not self.has_value or abs(self.residual) > sigma_limit

    def as_json(self, sigma_limit: float) -> dict[str, Any]:
        return {
            "label": self.label,
            "rows": None if self.rows is None else list(self.rows),
            "y": _number(self.y),
            "target": self.target,
            "sigma_obs": self.sigma_obs,
            "sigma_disc": self.sigma_disc,
            "variance": _number(self.variance),
            "residual": _number(self.residual),
            "chi2": _number(self.chi2),
            "floored": self.floored,
            "has_value": self.has_value,
            "beyond_sigma_limit": self.beyond(sigma_limit),
        }


@dataclass(frozen=True)
class CheckedStatistic:
    """One held-back statistic's comparison with a run.

    Attributes:
        name: The statistic.
        declared: Its declared columns.
        masked: The check definition's masked columns of it.
        points: Every observed point, each compared on its own (rows never combined).
        without_real_data: ``(label, note)`` of each masked column without an observed value.
        by_rows: Whether its points are its target kind's ``observed_rows`` (one per matched row).
        chi2_per_point_limit, sigma_limit: The thresholds judged against, as passed in.
    """

    name: str
    declared: int
    masked: int
    points: tuple[CheckedPoint, ...]
    without_real_data: tuple[tuple[str, str | None], ...]
    by_rows: bool
    chi2_per_point_limit: float
    sigma_limit: float

    @property
    def chi2(self) -> float:
        """The sum of the points' chi^2 (``+inf`` when a point has no model value; 0 with no
        point)."""
        if not all(point.has_value for point in self.points):
            return math.inf
        return math.fsum(point.chi2 for point in self.points)

    @property
    def chi2_per_point(self) -> float:
        """:attr:`chi2` over the number of points (NaN with no point)."""
        return self.chi2 / len(self.points) if self.points else math.nan

    @property
    def beyond(self) -> int:
        """The points whose ``|residual|`` exceeds :attr:`sigma_limit` (or that have no model
        value)."""
        return sum(point.beyond(self.sigma_limit) for point in self.points)

    @property
    def without_model_value(self) -> tuple[str, ...]:
        """The labels of the points without a model value (repeated per row)."""
        return tuple(point.label for point in self.points if not point.has_value)

    @property
    def passes(self) -> bool | None:
        """Whether ``chi2_per_point <= chi2_per_point_limit`` and no point is beyond
        :attr:`sigma_limit`; None (not judged) with no point."""
        if not self.points:
            return None
        return self.chi2_per_point <= self.chi2_per_point_limit and self.beyond == 0

    def as_json(self) -> dict[str, Any]:
        with_data = self.masked - len(self.without_real_data)
        return {
            "statistic": self.name,
            "points_from": "observed_rows" if self.by_rows else "observed",
            "denominators": {
                "declared_columns": self.declared,
                "masked_columns": self.masked,
                "columns_with_real_data": with_data,
                "columns_without_real_data": len(self.without_real_data),
                "points": len(self.points),
            },
            "chi2": _number(self.chi2),
            "chi2_per_point": _number(self.chi2_per_point),
            "chi2_per_point_limit": self.chi2_per_point_limit,
            "points_beyond_sigma_limit": self.beyond,
            "sigma_limit": self.sigma_limit,
            "passes": self.passes,
            "without_model_value": list(self.without_model_value),
            "without_real_data": [
                {"label": label, "note": note} for label, note in self.without_real_data
            ],
            "points": [point.as_json(self.sigma_limit) for point in self.points],
        }


@dataclass(frozen=True)
class Check:
    """What :func:`check` returns.

    Attributes:
        key: The run key.
        statistics: Each held-back statistic's comparison, in the check definition's order.
        chi2_per_point_limit, sigma_limit: The thresholds, as passed in.
    """

    key: str
    statistics: tuple[CheckedStatistic, ...]
    chi2_per_point_limit: float
    sigma_limit: float

    def as_json(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "rule": CHECK_NOTE,
            "chi2_per_point_limit": self.chi2_per_point_limit,
            "sigma_limit": self.sigma_limit,
            "statistics": [statistic.as_json() for statistic in self.statistics],
        }


def _refuse_check_definition(fit: Any, what: str) -> None:
    """Refuse a check definition where an objective is wanted (a score, a consistency label, a
    swarm): held-back statistics never enter an objective.

    Raises:
        BenchmarkError: Naming the check definition and ``what``.
    """
    if isinstance(fit, CheckDefinition):
        raise BenchmarkError(
            f"check definition {fit.name!r} ({fit.source}) given to {what}: a check definition's "
            "held-back statistics are never an objective; give a fit definition"
        )


def _limit(value: Any, name: str) -> float:
    """A threshold: a finite positive number."""
    ok = not isinstance(value, bool) and isinstance(value, (int, float))
    if not (ok and math.isfinite(value) and value > 0):
        raise BenchmarkError(f"{name} {value!r} is not a finite positive number")
    return float(value)


def check(
    check_definition: CheckDefinition,
    run_columns: RunColumns,
    *,
    chi2_per_point_limit: float,
    sigma_limit: float,
) -> Check:
    """A run compared with a check definition's held-back statistics (see the module docstring).

    Per statistic and per observed point p of a masked column k (one per matched table row when
    the target kind has ``observed_rows``), the residual ``r_p = (y_k - z_p) / sqrt(sigma_p^2 +
    sigma_disc^2 + V_k)`` and ``chi2_p = r_p^2``, ``V_k`` floored at :data:`VARIANCE_FLOOR` as
    training floors it, under the zero-count rule (a point whose column has no model value has
    ``chi2_p = +inf`` and is beyond any limit); per statistic, ``chi^2`` per point (the sum over its
    points over their number), the points with ``|r_p| > sigma_limit`` and the masked columns
    without real data (no observed value), judged against the thresholds passed in (D4's
    benchmark thresholds, ``chi^2`` per point at most 1.5 and no point beyond 3 sigma, are the
    caller's). Rows are never combined: each point is its own comparison.

    Args:
        check_definition: The check definition
            (:func:`~mimic_bench.fit_definition.load_check_definition`).
        run_columns: The run's columns of (at least) its statistics
            (:func:`mimic_bench.training.run_columns`).
        chi2_per_point_limit: A statistic passes only with ``chi^2`` per point at most this.
        sigma_limit: ... and no point with ``|r_p|`` above this.

    Raises:
        BenchmarkError: If ``check_definition`` is not a check definition (a fit definition), has
            no point at all, or a threshold is not a finite positive number.
        TrainingError: If the run's columns lack a statistic of the check.
    """
    if not isinstance(check_definition, CheckDefinition):
        raise BenchmarkError(
            f"check() takes a check definition, not {type(check_definition).__name__}"
        )
    chi2_limit = _limit(chi2_per_point_limit, "the chi^2-per-point limit")
    sigma = _limit(sigma_limit, "the sigma limit")
    if not any(statistic.points for statistic in check_definition.statistics):
        raise BenchmarkError(
            f"check definition {check_definition.name!r} has no observed point to compare"
        )
    spec = check_definition.spec
    results = []
    for statistic in check_definition.statistics:
        if statistic.name not in run_columns.statistics:
            raise TrainingError(
                f"run {run_columns.key}: no columns of statistic {statistic.name!r}"
            )
        columns = run_columns.statistics[statistic.name]
        index = {column.label: i for i, column in enumerate(columns)}
        floored = run_columns.floored.get(statistic.name)
        points = []
        for observed in statistic.points:
            value = _value(columns, floored, index[observed.column.label])
            if value.has_value:
                denominator = observed.sigma**2 + statistic.sigma_disc**2 + value.variance
                residual = (value.y - observed.value) / math.sqrt(denominator)
                chi2 = residual**2
            else:
                residual, chi2 = math.nan, math.inf
            rows = observed.provenance.get("rows")
            points.append(
                CheckedPoint(
                    statistic.name,
                    observed.column.label,
                    tuple(int(row) for row in rows) if isinstance(rows, list) else None,
                    value.y,
                    float(observed.value),
                    float(observed.sigma),
                    float(statistic.sigma_disc),
                    value.variance,
                    residual,
                    chi2,
                    value.floored,
                )
            )
        definition = next(s for s in spec.statistics if s.name == statistic.name)
        results.append(
            CheckedStatistic(
                name=statistic.name,
                declared=len(target_columns(definition)),
                masked=len(statistic.mask),
                points=tuple(points),
                without_real_data=tuple(
                    (entry.column.label, entry.note) for entry in statistic.without_value
                ),
                by_rows=statistic.by_rows,
                chi2_per_point_limit=chi2_limit,
                sigma_limit=sigma,
            )
        )
    return Check(run_columns.key, tuple(results), chi2_limit, sigma)


# The region and posterior a benchmark starts from.


@dataclass(frozen=True)
class RegionRecord:
    """A written region (``region.json``) as the swarm reads it.

    Attributes:
        path, sha256: The file and its SHA-256.
        document: Its content.
        names: The searched parameters, in its order (the spec's).
        substeps: The SubSteps value it was judged at.
        bounds: Its bounding box in unit coordinates, one ``(low, high)`` per parameter (the
            whole box when it is empty).
        empty: Whether no sampled point is non-implausible.
    """

    path: Path
    sha256: str
    document: Mapping[str, Any]
    names: tuple[str, ...]
    substeps: int
    bounds: tuple[tuple[float, float], ...]
    empty: bool


@dataclass(frozen=True)
class PosteriorRecord:
    """A written posterior (``posterior.json`` and ``posterior-draws.npz``).

    Attributes:
        path, sha256: ``posterior.json`` and its SHA-256.
        document: Its content.
        draws_path, draws_sha256: ``posterior-draws.npz`` and its SHA-256.
        chain: The retained chain's searched columns, shape (steps, walkers, searched
            parameters), unit coordinates: the stored chain without its last column, the inert
            coordinate, which is not a run-file parameter (so the starts, the summary and the
            classification the agreement rests on read the searched parameters only).
        levels: Its interval levels.
    """

    path: Path
    sha256: str
    document: Mapping[str, Any]
    draws_path: Path
    draws_sha256: str
    chain: np.ndarray
    levels: tuple[float, ...]

    @property
    def samples(self) -> np.ndarray:
        """The draws' searched coordinates, shape (steps x walkers, searched parameters)."""
        return self.chain.reshape(-1, self.chain.shape[-1])


def _read_bytes(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except OSError as exc:
        raise BenchmarkError(f"{path}: unreadable ({exc.strerror})") from exc


def _unit_bound(value: Any, where: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise BenchmarkError(f"{where}: {value!r} is not a unit coordinate")
    if not (math.isfinite(value) and 0.0 <= value <= 1.0):
        raise BenchmarkError(f"{where}: {value!r} is not a unit coordinate in [0, 1]")
    return float(value)


def _check_reducer(where: str, recorded: Any, reducer_identity: str) -> None:
    if recorded != reducer_identity:
        raise BenchmarkError(
            f"{where}: the region records reducer set {recorded}, but the spec now gives "
            f"{reducer_identity}"
        )


def check_region_reducer(region: RegionRecord, reducer_identity: str) -> None:
    """Refuse a region recorded under another reducer-set identity than ``reducer_identity``.

    Raises:
        BenchmarkError: Naming both.
    """
    _check_reducer(str(region.path), region.document.get("reducer_set_identity"), reducer_identity)


def check_emulator_current(spec: CalibrationSpec, region: RegionRecord, emulator: Any) -> None:
    """Refuse a region whose emulator cannot be used under the current code and spec
    (:func:`mimic_bench.region.emulator_training`, the check a region applies when it is
    computed): a stale emulator, whose recorded training identity is not the one its recorded
    training sets give now (a :class:`~mimic_bench.region.RegionError`), or one that does not fit
    the spec now, fitted under another reducer set or with inputs that are not the spec's (a
    :class:`~mimic_bench.sensitivity.SensitivityError`). The caller holds the store lock.

    Raises:
        BenchmarkError: Naming the region, the cause in its own words (the identity and both
            values for a stale emulator; the error kept as its cause), and the remedy: refit the
            emulator and recompute the region, since new ``--seeds`` alone would reuse the
            region.
        TrainingError, SobolDesignError: If the emulator's training sets cannot be read.
    """
    try:
        emulator_training(spec, spec.store, emulator)
        return
    except RegionError as exc:
        cause: ValueError = exc
        why = f"the region's emulator is stale under the current code ({exc})"
    except SensitivityError as exc:
        cause = exc
        why = (
            "the region's emulator does not fit the spec now: another reducer set or other "
            f"inputs ({exc})"
        )
    raise BenchmarkError(
        f"{region.path}: {why}; refit the emulator (emulate) and recompute the region with its "
        "posterior (region --posterior): new --seeds alone would reuse the stale region"
    ) from cause


def load_region_inputs(
    directory: Path,
    spec: CalibrationSpec,
    fit: FitDefinition,
    emulator_id: str,
    reducer_identity: str | None = None,
) -> tuple[RegionRecord, PosteriorRecord]:
    """The region and posterior a benchmark starts from, checked (the caller holds the store lock).
    With ``reducer_identity`` None the region's reducer set is left for
    :func:`check_region_reducer`.

    Raises:
        BenchmarkError: If ``region.json``, ``posterior.json`` or ``posterior-draws.npz`` is
            missing (checked first, naming them), the region is of another fit definition,
            emulator, spec file (its SHA-256) or reducer-set identity (``reducer_identity``, the
            spec's now) or searches other parameters, its SubSteps value is not one the spec's
            rows carry (:func:`check_region_substeps`) or its bounding box is not usable, the
            posterior is of another format version than
            :data:`mimic_bench.posterior.FORMAT_VERSION` (checked before any other of its
            fields), searches other parameters, records another inert coordinate or column,
            another region file or another draws file than the one on disk, or its draws are not
            unit points of the searched parameters and the inert coordinate.
        RegionError: If ``region.json`` is not a region record.
    """
    directory = Path(directory)
    files = (REGION_JSON, POSTERIOR_JSON, POSTERIOR_NPZ)
    absent = [name for name in files if not (directory / name).is_file()]
    if absent:
        raise BenchmarkError(
            f"{directory}: no {', '.join(absent)}; a benchmark starts from a region directory "
            "with the posterior `region --posterior` writes beside region.json"
        )
    region_path = directory / REGION_JSON
    document, region_sha256 = read_region(region_path)
    where = str(region_path)
    try:
        fit_identity = document["fit_definition"]["identity"]
        emulator = document["emulator"]
        names = tuple(document["searched"])
        substeps = document["settings"]["substeps"]
        ranges = document["ranges"]
        spec_sha256 = document["spec"]["sha256"]
        region_reducer = document["reducer_set_identity"]
    except (KeyError, TypeError) as exc:
        raise BenchmarkError(f"{where}: not a region record ({exc!r})") from exc
    current = sha256_bytes(_read_bytes(Path(spec.source)))
    if spec_sha256 != current:
        raise BenchmarkError(
            f"{where}: the region records spec SHA-256 {spec_sha256}, but {spec.source} has "
            f"{current}"
        )
    if reducer_identity is not None:
        _check_reducer(where, region_reducer, reducer_identity)
    if fit_identity != fit.identity:
        raise BenchmarkError(
            f"{where}: the region is of fit definition {fit_identity}, not {fit.identity} "
            f"({fit.source})"
        )
    if emulator != emulator_id:
        raise BenchmarkError(f"{where}: the region is of emulator {emulator}, not {emulator_id}")
    searched = tuple(parameter.name for parameter in spec.parameters.searched)
    if names != searched:
        raise BenchmarkError(
            f"{where}: the region searches {list(names)}, the spec {list(searched)}"
        )
    if isinstance(substeps, bool) or not isinstance(substeps, int) or substeps < 1:
        raise BenchmarkError(f"{where}: SubSteps {substeps!r} is not a positive integer")
    if spec.substeps is not None and spec.substeps.range is not None:
        low, high = spec.substeps.range
        if not low <= substeps <= high:
            raise BenchmarkError(
                f"{where}: SubSteps {substeps} is outside the spec's range [{low}, {high}]"
            )
    check_region_substeps(spec, int(substeps), where)
    if ranges is None:
        bounds = tuple((0.0, 1.0) for _ in names)
    else:
        if not isinstance(ranges, list) or len(ranges) != len(names):
            raise BenchmarkError(f"{where}: ranges must give each searched parameter's range")
        bounds = []
        for name, entry in zip(names, ranges, strict=True):
            if not isinstance(entry, dict) or entry.get("name") != name:
                raise BenchmarkError(f"{where}: ranges do not follow the searched parameters")
            unit = entry.get("unit")
            if not isinstance(unit, list) or len(unit) != 2:
                raise BenchmarkError(f"{where}: {name}: unit range {unit!r}")
            low, high = (_unit_bound(v, f"{where}: {name}: unit range") for v in unit)
            if low > high:
                raise BenchmarkError(f"{where}: {name}: unit range [{low}, {high}] is reversed")
            bounds.append((low, high))
        bounds = tuple(bounds)
    region = RegionRecord(
        region_path, region_sha256, document, names, int(substeps), bounds, ranges is None
    )

    posterior_path = directory / POSTERIOR_JSON
    data = _read_bytes(posterior_path)
    try:
        posterior = json.loads(data)
    except ValueError as exc:
        raise BenchmarkError(f"{posterior_path}: not a posterior record ({exc!r})") from exc
    refuse_format(posterior, posterior_path, BenchmarkError)
    try:
        recorded = posterior["region"]["sha256"]
        draws_sha256 = posterior["npz"]["sha256"]
        levels = tuple(float(level) for level in posterior["levels"])
        posterior_searched = tuple(posterior["searched"])
        inert_name = posterior["inert"]["name"]
        inert_column = posterior["inert"]["column"]
    except (ValueError, KeyError, TypeError) as exc:
        raise BenchmarkError(f"{posterior_path}: not a posterior record ({exc!r})") from exc
    if posterior_searched != names:
        raise BenchmarkError(
            f"{posterior_path}: the posterior searches {list(posterior_searched)}, the region "
            f"{list(names)}"
        )
    if inert_name != spec.inert_control.name or inert_column != len(names):
        raise BenchmarkError(
            f"{posterior_path}: records the inert coordinate {inert_name!r} in column "
            f"{inert_column!r}, not the spec's {spec.inert_control.name!r} in column {len(names)} "
            "(after the searched parameters)"
        )
    if recorded != region_sha256:
        raise BenchmarkError(
            f"{posterior_path}: records region SHA-256 {recorded}, but {region_path} has "
            f"{region_sha256}"
        )
    draws_path = directory / POSTERIOR_NPZ
    draws = _read_bytes(draws_path)
    if sha256_bytes(draws) != draws_sha256:
        raise BenchmarkError(
            f"{draws_path}: its SHA-256 is {sha256_bytes(draws)}, not the {draws_sha256} "
            f"{posterior_path.name} records"
        )
    try:
        with np.load(draws_path) as npz:
            chain = np.asarray(npz["chain"], dtype=np.float64)
    except (OSError, ValueError, KeyError) as exc:
        raise BenchmarkError(f"{draws_path}: no readable chain ({exc})") from exc
    if (
        chain.ndim != 3
        or chain.shape[2] != len(names) + 1
        or chain.shape[0] * chain.shape[1] < 1
        or not np.all(np.isfinite(chain))
        or np.any((chain < 0.0) | (chain > 1.0))
    ):
        raise BenchmarkError(
            f"{draws_path}: the chain of shape {chain.shape} is not unit points of the "
            f"{len(names)} searched parameters and the inert coordinate"
        )
    return region, PosteriorRecord(
        posterior_path,
        sha256_bytes(data),
        posterior,
        draws_path,
        draws_sha256,
        chain[:, :, : len(names)],
        levels,
    )


def posterior_classes(
    posterior: PosteriorRecord,
    parameters: Sequence[Any],
    width_threshold: float,
    r_threshold: float,
) -> tuple[Summary, tuple[ParameterClass, ...]]:
    """The searched parameters' summary and classification (:func:`mimic_bench.posterior.classify`)
    the agreement rests on: the posterior's draws re-summarised at its levels over the searched
    columns only (:attr:`PosteriorRecord.chain`), so the inert coordinate is neither classified
    nor counted in a searched parameter's ``|r|``, as the report classifies them.

    Raises:
        PosteriorError: If the levels are refused.
    """
    summary = summarise(
        Draws(posterior.chain, tuple(parameters), None), posterior.levels, r_threshold=r_threshold
    )
    return summary, classify(summary, width_threshold, r_threshold)


# The swarm.


@dataclass(frozen=True)
class SwarmPoint:
    """One evaluation of a swarm or of its polish: a stored run.

    Attributes:
        generation: The batch, 1 for the start batch. A polish point carries the swarm's last
            generation plus its polish iteration (0 for the polish's start, which re-reads the
            swarm's best point).
        set_name: The proposed set it was stored in.
        row_id: Its design row.
        unit: The searched parameters' unit coordinates.
        physical: Their physical values.
        substeps: The SubSteps value it ran at.
        key: Its run key.
        score: Its score (``+inf`` when it failed or has no value).
        reason: Why it has no score (a failed run, no reduction, a column without a value), or
            None.
        outcome: What the run command did with its key this time (``verified``, ``reused`` or
            ``failed``); printed, not written to ``benchmark.json``.
        phase: :data:`SWARM` or :data:`POLISH`.
    """

    generation: int
    set_name: str
    row_id: str
    unit: tuple[float, ...]
    physical: tuple[float, ...]
    substeps: int | None
    key: str
    score: float
    reason: str | None
    outcome: str
    phase: str = SWARM

    @property
    def failed(self) -> bool:
        """Whether the run failed or has no reduction (a column without a value is a scored
        run whose score is ``+inf``, not a failure)."""
        return self.outcome == KEY_FAILED or (self.reason is not None and not self.scored)

    @property
    def scored(self) -> bool:
        return self.reason is None or self.reason.startswith(NO_VALUE_PREFIX)

    def as_json(self, names: Sequence[str]) -> dict[str, Any]:
        return {
            "generation": self.generation,
            "phase": self.phase,
            "set": self.set_name,
            "row_id": self.row_id,
            "unit": dict(zip(names, self.unit, strict=True)),
            "physical": dict(zip(names, self.physical, strict=True)),
            "substeps": self.substeps,
            "key": self.key,
            "score": _number(self.score),
            "reason": self.reason,
        }


NO_VALUE_PREFIX = "no value in "
"""The start of a scored run's reason when a masked column has no value."""


@dataclass(frozen=True)
class PolishRecord:
    """A swarm's polish, as ``benchmark.json`` records it (:func:`mimic_bench.polish.polish`).

    Attributes:
        asked: The iterations asked for (``--polish-iterations``).
        iterations: The iterations made.
        accepted: The accepted steps.
        mu: The final damping.
        stop: Why it stopped (:data:`mimic_bench.polish.STOP_REASONS`).
        frozen: Per iteration that froze any, the iteration and the searched parameters whose
            perturbed run had no value.
        sets: The proposed sets of the batches run, ``-p01`` first.
        inert_seeds: Their inert-coordinate seeds.
        evaluations: The runs it evaluated (its points in the history; the first re-reads the
            swarm's best run).
        runs_made: The distinct run keys among them that the swarm had not evaluated.
    """

    asked: int
    iterations: int
    accepted: int
    mu: float
    stop: str
    frozen: tuple[tuple[int, tuple[str, ...]], ...]
    sets: tuple[str, ...]
    inert_seeds: tuple[int, ...]
    evaluations: int
    runs_made: int

    def as_json(self) -> dict[str, Any]:
        return {
            "iterations_asked": self.asked,
            "iterations": self.iterations,
            "accepted_steps": self.accepted,
            "final_mu": self.mu,
            "stop": self.stop,
            "frozen": [
                {"iteration": iteration, "parameters": list(names)}
                for iteration, names in self.frozen
            ],
            "sets": list(self.sets),
            "inert_seeds": list(self.inert_seeds),
            "evaluations": self.evaluations,
            "runs_made": self.runs_made,
        }


@dataclass(frozen=True)
class SwarmRun:
    """What :func:`run_swarm` returns.

    Attributes:
        seed, size, generations: The swarm's settings.
        bounds: Its box in unit coordinates.
        substeps: The SubSteps value every row ran at.
        hash: :func:`swarm_hash`.
        sets: The proposed sets, one per generation.
        starts: The start points (unit coordinates, clipped to the box).
        inert_seeds: Each generation's inert-coordinate seed.
        names: The searched parameters.
        history: Every evaluation, in order: the generations', then the polish's.
        best: The evaluation with the lowest score over the swarm and its polish (the first on a
            tie, so the swarm's point over the polish's re-read of it).
        polish: The polish's record.
    """

    seed: int
    size: int
    generations: int
    bounds: tuple[tuple[float, float], ...]
    substeps: int
    hash: str
    sets: tuple[str, ...]
    starts: tuple[tuple[float, ...], ...]
    inert_seeds: tuple[int, ...]
    names: tuple[str, ...]
    history: tuple[SwarmPoint, ...]
    best: SwarmPoint
    polish: PolishRecord

    @property
    def failed(self) -> tuple[SwarmPoint, ...]:
        """The evaluations whose run failed or has no reduction."""
        return tuple(point for point in self.history if point.failed)

    def as_json(self) -> dict[str, Any]:
        return {
            "seed": self.seed,
            "size": self.size,
            "generations": self.generations,
            "bounds": [list(pair) for pair in self.bounds],
            "substeps": self.substeps,
            "swarm_sha256_12": self.hash,
            "sets": list(self.sets),
            "inert_seeds": list(self.inert_seeds),
            "starts": [list(point) for point in self.starts],
            "best": self.best.as_json(self.names),
            "failed": [
                {"key": p.key, "set": p.set_name, "row_id": p.row_id, "reason": p.reason}
                for p in self.failed
            ],
            "polish": self.polish.as_json(),
            "history": [point.as_json(self.names) for point in self.history],
        }


def swarm_hash(
    fit_identity: str,
    region_sha256: str,
    posterior_sha256: str,
    size: int,
    generations: int,
    bounds: Sequence[Sequence[float]],
    polish_iterations: int,
) -> str:
    """The first 12 hex digits of the SHA-256 of the canonical JSON of the fit-definition identity,
    the region and posterior files' SHA-256 and the swarm's settings (size, generations, bounds,
    polish iterations and the start rule's version,
    :data:`mimic_bench.swarm.START_RULE_VERSION`), so swarms of other polish settings or another
    start rule never reuse each other's sets by name."""
    document = {
        "fit_identity": fit_identity,
        "region_sha256": region_sha256,
        "posterior_sha256": posterior_sha256,
        "settings": {
            "size": int(size),
            "generations": int(generations),
            "bounds": [[float(low), float(high)] for low, high in bounds],
            "polish_iterations": int(polish_iterations),
            "start_rule": START_RULE_VERSION,
        },
    }
    return hashlib.sha256(canonical_json(document).encode("utf-8")).hexdigest()[:12]


def swarm_set_name(hash12: str, seed: int, generation: int) -> str:
    """``sw-<h>-s<seed>-g<NN>``."""
    return f"{SET_PREFIX}-{hash12}-s{seed}-g{generation:02d}"


def polish_set_name(hash12: str, seed: int, batch: int) -> str:
    """``sw-<h>-s<seed>-p<NN>``, ``NN`` the polish batch from 01 (the start's re-read)."""
    return f"{SET_PREFIX}-{hash12}-s{seed}-p{batch:02d}"


def check_polish_iterations(value: Any) -> int:
    """Refuse polish iterations that are not an integer in [0, :data:`MAX_POLISH_ITERATIONS`].

    Raises:
        BenchmarkError: As described.
    """
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or not 0 <= value <= MAX_POLISH_ITERATIONS
    ):
        raise BenchmarkError(
            f"--polish-iterations must be an integer in [0, {MAX_POLISH_ITERATIONS}] (its 2N + 1 "
            f"batches are numbered -p01 to -p99), found {value!r}"
        )
    return value


def check_swarm_settings(seed: Any, size: Any, generations: Any) -> None:
    """Refuse a seed outside [0, :data:`SEED_MAX`], a size below 1 or a number of generations
    outside [1, :data:`MAX_GENERATIONS`].

    Raises:
        BenchmarkError: As described.
    """
    for name, value, low, high in (
        ("seed", seed, 0, SEED_MAX),
        ("size", size, 1, None),
        ("generations", generations, 1, MAX_GENERATIONS),
    ):
        if (
            isinstance(value, bool)
            or not isinstance(value, int)
            or value < low
            or (high is not None and value > high)
        ):
            span = f"[{low}, {high}]" if high is not None else f"at least {low}"
            raise BenchmarkError(f"swarm {name} must be an integer {span}, found {value!r}")


def _drawn_substeps(spec: CalibrationSpec, substeps: int) -> list[float]:
    """The drawn SubSteps coordinate that maps back to ``substeps`` exactly (none when the spec
    does not vary SubSteps)."""
    if spec.substeps is None or spec.substeps.range is None:
        return []
    low, high = spec.substeps.range
    return [(math.log10(substeps) - math.log10(low)) / (math.log10(high) - math.log10(low))]


def _failure_reason(store: Path, key: str, fallback: str | None) -> str:
    """A failed key's reason from the store's record of its latest attempt (the same text on a
    rerun, where the key is skipped), else the run command's own. A record whose attempts cannot
    be read gives the store's ``malformed run record: runs/<key>/record.json`` reason
    (:func:`mimic_bench.store.malformed_record`), the record named relative to the store, so the
    reason ``benchmark.json`` records is the same however the store's path is spelled."""
    record = read_record(store, key)
    if record is None:
        return fallback or "failed"
    malformed = malformed_record(store, key, record, relative=True)
    if malformed is not None:
        return malformed
    attempt = record["attempts"][-1]
    failures = "; ".join(attempt.get("failures") or []) or "no failure recorded"
    return f"{attempt['status']}: {failures}"


KEY_FIELDS = ("executable_sha256", "inputs_sha256", "reducer_set_identity")
"""What fixes a benchmark's run keys (:func:`planned_keys`)."""


def scoring_code_sha256(spec: CalibrationSpec, fit: FitDefinition) -> str:
    """The SHA-256 of the canonical JSON of the code files that turn the fit's statistics'
    stored reductions into scored columns (:func:`mimic_bench.training.code_sha256`: the column
    transforms' code and extension files, as the training identity hashes them)."""
    names = {statistic.name for statistic in fit.statistics}
    statistics = [statistic for statistic in spec.statistics if statistic.name in names]
    return sha256_bytes(canonical_json(code_sha256(spec, statistics)).encode("utf-8"))


def planned_keys(spec: CalibrationSpec) -> dict[str, str]:
    """The executable's SHA-256, ``inputs_sha256`` and the reducer-set identity the run command
    would plan its keys with now (:func:`mimic_bench.store.prepare_inputs`; the caller holds the
    store lock).

    Raises:
        StoreError, RunFileError, CaptureError, StatisticError: As ``prepare_inputs``.
        TreeLayoutError: If the run's ``tree_type`` is one whose tree files the bench cannot
            name (a refused input, exit 1).
    """
    inputs = prepare_inputs(spec, spec.store / INPUTS_HASH_CACHE)
    return {
        "executable_sha256": inputs.executable_sha256,
        "inputs_sha256": inputs.inputs_sha256,
        "reducer_set_identity": reducer_set_identity(spec, inputs.helpers),
    }


def run_swarm(
    spec: CalibrationSpec,
    store: Path,
    fit: FitDefinition,
    region: RegionRecord,
    posterior: PosteriorRecord,
    seed: int,
    size: int | None = None,
    generations: int = DEFAULT_GENERATIONS,
    *,
    polish_iterations: int = POLISH_ITERATIONS,
    workers: int = 8,
    timeout_s: float = RUN_TIMEOUT_S,
    run_keys: Mapping[str, str] | None = None,
    report: Callable[[str], None] = print,
) -> SwarmRun:
    """Run one swarm on the real model (see the module docstring).

    After the swarm's generations, the polish (:func:`mimic_bench.polish.polish`) runs from the
    swarm's best point on the score's weighted residuals (:attr:`Score.weighted_residuals`), each
    of its batches stored, run and read as a generation is, as the proposed set
    :func:`polish_set_name`; its points join the history with ``phase`` :data:`POLISH`.

    Lock sequence: each generation is stored by :func:`~mimic_bench.store.store_proposed_set`,
    which takes the store lock and releases it, then run by :func:`~mimic_bench.store.run_set`,
    which takes it again; the store is unlocked between them, which is safe because a stored
    proposed set is immutable (a later store under its name must hold equal bytes) and the run
    re-resolves it under its own lock through the digest-checking resolver. The runs' columns
    are then read holding the lock, and scored with it released. The caller must not hold the
    lock (it is not re-entrant).

    Args:
        spec: The loaded calibration spec (its store receives the sets and runs).
        store: The run store; must be ``spec.store``.
        fit: The fit definition the runs are scored under.
        region: The region (:func:`load_region_inputs`).
        posterior: Its posterior, whose draws the starts are drawn from.
        seed: The swarm's seed, in [0, :data:`SEED_MAX`].
        size: Particles (:func:`default_size` when None).
        generations: Batches, the start batch counted as the first.
        polish_iterations: The polish's iterations after the swarm, in [0,
            :data:`MAX_POLISH_ITERATIONS`] (0: no polish, no polish set, no extra seed).
        workers: Runs at once.
        timeout_s: Seconds one run may take.
        run_keys: What the run keys must be planned with (:func:`planned_keys`; computed here,
            holding the lock, when None); every generation's run command is checked against it.
        report: Where progress lines go.

    Returns:
        The :class:`SwarmRun`.

    Raises:
        BenchmarkError: If a setting is refused, or ``fit`` is a check definition (never an
            objective).
        BenchmarkInterrupted: If SIGINT or SIGTERM halted a generation's or polish batch's runs.
        BenchmarkStopped: If a generation cannot go on (see the module docstring): a store,
            run-command or reader refusal (its cause chained, :attr:`BenchmarkStopped.stored`
            the sets stored before it) or a fatal error of the run command.
        ValueError: If ``store`` is not the spec's store (a caller's fault).
    """
    _refuse_check_definition(fit, "run_swarm()")
    if Path(store) != Path(spec.store):
        raise ValueError(f"store {store} is not the spec's store {spec.store}")
    store = Path(store)
    dimension = len(region.names)
    size = default_size(dimension) if size is None else size
    check_swarm_settings(seed, size, generations)
    check_polish_iterations(polish_iterations)
    check_region_substeps(spec, region.substeps, str(region.path))
    if run_keys is None:
        with StoreLock(store):
            run_keys = planned_keys(spec)
    run_keys = dict(run_keys)
    identity = run_keys["reducer_set_identity"]
    bounds = region.bounds
    hash12 = swarm_hash(
        fit.identity, region.sha256, posterior.sha256, size, generations, bounds, polish_iterations
    )
    starts_stream, swarm_stream, inert_stream = np.random.SeedSequence(seed).spawn(3)
    samples = posterior.samples
    chosen = np.random.default_rng(starts_stream).choice(
        samples.shape[0], size=size, replace=samples.shape[0] < size
    )
    box = np.asarray(bounds, dtype=np.float64)
    starts = np.clip(samples[chosen], box[:, 0], box[:, 1])
    swarm_seed = int(swarm_stream.generate_state(1, dtype=np.uint32)[0])
    # The polish's seeds extend the same stream: the first ``generations`` words are unchanged.
    batches = 2 * polish_iterations + 1 if polish_iterations else 0
    words = inert_stream.generate_state(generations + batches, dtype=np.uint32)
    inert_seeds = tuple(int(s) for s in words[:generations])
    polish_seeds = tuple(int(s) for s in words[generations:])
    drawn = _drawn_substeps(spec, region.substeps)
    settings = {"size": size, "generations": generations, "bounds": [list(b) for b in bounds]}
    names = tuple(f"u_{name}" for name in region.names)
    statistics = [statistic.name for statistic in fit.statistics]
    masked = sum(len(statistic.observed) for statistic in fit.statistics)
    history: list[SwarmPoint] = []
    sets: list[str] = []
    polish_sets: list[str] = []

    def guarded(name: str, generation: int, batch: int | None, call: Callable[[], Any]) -> Any:
        """``call()``, a refusal after it turned into :class:`BenchmarkStopped` (``stored`` the
        sets stored when it was raised, this batch's included once stored)."""
        try:
            return call()
        except SobolDesignError as exc:
            stored = len(sets) + len(polish_sets)
            if name not in sets + polish_sets and (store / DESIGNS / f"{name}.json").exists():
                if generation == 1 and batch is None:
                    cause = (
                        "the stored set under its name holds other points: the design mapping "
                        "(the spec) or the stored file changed since it was stored"
                    )
                else:
                    cause = (
                        "the swarm's inputs or an earlier generation's stored run outcomes "
                        "changed since that set was stored"
                    )
                why = (
                    f"the stored set {name} differs from the one recomputed now: {cause}; use "
                    f"new --seeds ({exc})"
                )
            else:
                why = f"{type(exc).__name__}: {exc}"
            raise _stopped(seed, generation, why, stored, batch) from exc
        except PlannedKeysChanged as exc:
            why = f"{exc}; a benchmark whose run keys change needs new --seeds"
            stored = len(sets) + len(polish_sets)
            raise _stopped(seed, generation, why, stored, batch) from exc
        except (ValueError, StoreError) as exc:
            why = f"{type(exc).__name__}: {exc}"
            stored = len(sets) + len(polish_sets)
            raise _stopped(seed, generation, why, stored, batch) from exc

    def objective(X: np.ndarray) -> list[float]:
        generation = len(sets) + 1
        name = swarm_set_name(hash12, seed, generation)
        scored = guarded(
            name,
            generation,
            None,
            lambda: evaluate(X, generation, name, inert_seeds[generation - 1], None),
        )
        scores = [value for value, _ in scored]
        report(
            f"swarm seed {seed} generation {generation}/{generations} ({name}): best score "
            f"{min(scores):.6g}"
        )
        return scores

    def residuals(X: np.ndarray) -> np.ndarray:
        # Polish batch 1 re-reads the start; batches 2k and 2k + 1 are iteration k's.
        batch = len(polish_sets) + 1
        generation = generations + batch // 2
        name = polish_set_name(hash12, seed, batch)
        scored = guarded(
            name,
            generation,
            batch,
            lambda: evaluate(X, generation, name, polish_seeds[batch - 1], batch),
        )
        report(
            f"swarm seed {seed} polish batch {batch:02d} ({name}): best score "
            f"{min(value for value, _ in scored):.6g}"
        )
        return np.array([vector for _, vector in scored], dtype=np.float64).reshape(-1, masked)

    def evaluate(
        X: np.ndarray, generation: int, name: str, inert_seed: int, batch: int | None
    ) -> list[tuple[float, np.ndarray]]:
        """Store, run, read and score one batch: each row's score and weighted residuals."""
        design = proposed_design(spec, name, [[*point, *drawn] for point in X.tolist()], inert_seed)
        _check_substeps(spec, design, region.substeps)
        provenance = {
            "source": str(region.path),
            "sha256": region.sha256,
            "posterior": {"file": str(posterior.path), "sha256": posterior.sha256},
            "fit_identity": fit.identity,
            "seed": seed,
            "generation": generation,
            "inert_seed": inert_seed,
            "settings": {**settings, "substeps": region.substeps},
        }
        if batch is not None:
            provenance["phase"] = POLISH
            provenance["polish_batch"] = batch
            provenance["settings"]["polish_iterations"] = polish_iterations
        store_proposed_set(spec, name, design, provenance, report)
        (sets if batch is None else polish_sets).append(name)
        outcome = run_set(
            spec,
            name,
            workers=workers,
            timeout_s=timeout_s,
            reuse_failures=True,
            expected_planned_with={field_name: run_keys[field_name] for field_name in KEY_FIELDS},
            report=report,
        )
        if outcome.interrupted:
            raise BenchmarkInterrupted(f"swarm seed {seed}: interrupted at set {name}")
        failed_keys = any(entry.outcome == KEY_FAILED for entry in outcome.keys.values())
        if outcome.errors or (outcome.status != EXIT_OK and not failed_keys):
            why = "; ".join(outcome.errors) or f"exit status {outcome.status}"
            raise _stopped(
                seed,
                generation,
                f"the run command of set {name} stopped: {why}",
                len(sets) + len(polish_sets),
                batch,
            )
        read: dict[str, RunColumns | str] = {}
        with StoreLock(store):
            for _, key in outcome.rows:
                if key in read:
                    continue
                if outcome.keys[key].outcome == KEY_FAILED:
                    read[key] = _failure_reason(store, key, outcome.keys[key].reason)
                    continue
                try:
                    read[key] = run_columns(spec, store, key, statistics, reducer_identity=identity)
                except TrainingError as exc:
                    read[key] = str(exc)
        scored = []
        for row, (row_id, key) in zip(design.rows, outcome.rows, strict=True):
            columns = read[key]
            if isinstance(columns, str):
                value, reason = math.inf, columns
                vector = np.full(masked, math.nan)
            else:
                result = score(fit, columns)
                value, reason = result.total, None
                vector = result.weighted_residuals
                if result.missing:
                    labels = ", ".join(f"{s} {label}" for s, label in result.missing)
                    reason = f"{NO_VALUE_PREFIX}{labels}"
            history.append(
                SwarmPoint(
                    generation=generation,
                    set_name=name,
                    row_id=row_id,
                    unit=tuple(float(row.value(n)) for n in names),
                    physical=tuple(float(row.value(n)) for n in region.names),
                    substeps=_row_substeps(spec, row),
                    key=key,
                    score=value,
                    reason=reason,
                    outcome=outcome.keys[key].outcome,
                    phase=SWARM if batch is None else POLISH,
                )
            )
            scored.append((value, vector))
        return scored

    minimise(objective, bounds, size, generations - 1, starts, swarm_seed)
    swarm_best = min(history, key=lambda point: point.score)  # the first on a tie
    swarm_keys = {point.key for point in history}
    polished = polish(residuals, bounds, swarm_best.unit, polish_iterations)
    best = min(history, key=lambda point: point.score)  # the swarm's point on a tie
    polish_points = [point for point in history if point.phase == POLISH]
    return SwarmRun(
        seed=seed,
        size=size,
        generations=generations,
        bounds=bounds,
        substeps=region.substeps,
        hash=hash12,
        sets=tuple(sets),
        starts=tuple(tuple(float(v) for v in point) for point in starts),
        inert_seeds=inert_seeds,
        names=region.names,
        history=tuple(history),
        best=best,
        polish=_polish_record(
            polished,
            polish_iterations,
            region.names,
            polish_sets,
            polish_seeds,
            polish_points,
            swarm_keys,
        ),
    )


def _polish_record(
    polished: PolishResult,
    asked: int,
    names: Sequence[str],
    sets: Sequence[str],
    seeds: Sequence[int],
    points: Sequence[SwarmPoint],
    swarm_keys: set[str],
) -> PolishRecord:
    """The polish's record: its result, the sets it stored and their seeds (the batches run)."""
    return PolishRecord(
        asked=asked,
        iterations=polished.iterations,
        accepted=polished.accepted,
        mu=float(polished.mu),
        stop=polished.stop,
        frozen=tuple(
            (iteration, tuple(names[d] for d in dimensions))
            for iteration, dimensions in polished.frozen
        ),
        sets=tuple(sets),
        inert_seeds=tuple(seeds[: len(sets)]),
        evaluations=len(points),
        runs_made=len({point.key for point in points} - swarm_keys),
    )


def _row_substeps(spec: CalibrationSpec, row: Any) -> int | None:
    """A design row's SubSteps (None when the spec has none: the template's value runs)."""
    return None if spec.substeps is None else int(row.value(SUBSTEPS_COLUMN))


def check_region_substeps(spec: CalibrationSpec, substeps: int, where: str) -> None:
    """Refuse a region SubSteps value the spec's design rows cannot carry: with a range, the value
    a row's drawn coordinate for it maps back to (:func:`mimic_bench.design.proposed_cells`); with
    a fixed value, that value; without ``substeps``, the template's held value when the spec
    records one.

    Raises:
        BenchmarkError: Naming the region, its value and the rows' value.
    """
    if spec.substeps is not None and spec.substeps.range is not None:
        units = [0.5] * len(spec.parameters.searched) + _drawn_substeps(spec, substeps)
        carried = int(dict(proposed_cells(spec, units, 0.5))[SUBSTEPS_COLUMN])
    elif spec.substeps is not None:
        carried = int(spec.substeps.fixed)
    else:
        held = [h.value for h in spec.held_fixed if h.key == SUBSTEPS_KEY]
        if not held:
            return
        carried = int(held[0])
    if carried != substeps:
        raise BenchmarkError(
            f"{where}: the region was judged at SubSteps {substeps}, but the spec's rows run at "
            f"{carried}; its swarm cannot run at the region's value"
        )


def _check_substeps(spec: CalibrationSpec, design: SobolDesign, substeps: int) -> None:
    """Every row of a swarm's set runs at the region's SubSteps value (checked up front by
    :func:`check_region_substeps`; a refusal here too)."""
    if spec.substeps is None:
        return
    found = sorted({int(row.value(SUBSTEPS_COLUMN)) for row in design.rows})
    if found != [substeps]:
        raise BenchmarkError(
            f"set {design.set_name}: SubSteps {found}, not the region's {substeps}"
        )


# Agreement.


@dataclass(frozen=True)
class ParameterAgreement:
    """One constrained parameter's agreement across the swarms.

    Attributes:
        name: The parameter.
        values: Each swarm's best value in its scale coordinate.
        spread: Their largest minus their smallest.
        width: Its posterior's 68% interval width in the scale coordinate.
        agree: ``spread <= width``.
    """

    name: str
    values: tuple[float, ...]
    spread: float
    width: float
    agree: bool

    def as_json(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "best_scale_coordinates": list(self.values),
            "spread": self.spread,
            "interval_68_width": self.width,
            "agree": self.agree,
        }


@dataclass(frozen=True)
class Agreement:
    """What :func:`agreement` returns (D4 item 6(e)).

    Attributes:
        scores: Each swarm's best score.
        lowest: The lowest of them.
        spread: The largest minus the lowest (``+inf`` when one is not finite).
        allowed: ``score_margin + score_fraction x lowest``.
        score_margin, score_fraction: The thresholds.
        scores_agree: ``spread <= allowed`` (False when a score is not finite).
        parameters: Each constrained parameter's agreement.
    """

    scores: tuple[float, ...]
    lowest: float
    spread: float
    allowed: float
    score_margin: float
    score_fraction: float
    scores_agree: bool
    parameters: tuple[ParameterAgreement, ...]

    @property
    def agree(self) -> bool:
        """The scores and every constrained parameter agree."""
        return self.scores_agree and all(entry.agree for entry in self.parameters)

    def as_json(self) -> dict[str, Any]:
        return {
            "best_scores": [_number(value) for value in self.scores],
            "lowest": _number(self.lowest),
            "spread": _number(self.spread),
            "allowed": _number(self.allowed),
            "score_margin": self.score_margin,
            "score_fraction": self.score_fraction,
            "scores_agree": self.scores_agree,
            "parameters": [entry.as_json() for entry in self.parameters],
            "agree": self.agree,
        }


def _scale_coordinate(unit: float, bounds: Sequence[float], scale: str) -> float:
    """A unit coordinate's scale coordinate (log10 of the value for ``log``)."""
    low, high = (float(b) for b in bounds)
    if scale == "log":
        return math.log10(low) + unit * (math.log10(high) - math.log10(low))
    return low + unit * (high - low)


def agreement(
    swarms: Sequence[SwarmRun],
    posterior: Summary,
    constrained: Sequence[str],
    *,
    score_margin: float = DEFAULT_SCORE_MARGIN,
    score_fraction: float = DEFAULT_SCORE_FRACTION,
) -> Agreement:
    """Whether the swarms' best points agree (see the module docstring).

    Args:
        swarms: The swarms (at least one).
        posterior: The posterior's summary, with a 68% interval per parameter.
        constrained: The parameters judged, by name.
        score_margin, score_fraction: The score thresholds.

    Raises:
        BenchmarkError: If no swarm is given or a constrained parameter is not the posterior's.
        PosteriorError: If the summary has no 68% interval.
    """
    if not swarms:
        raise BenchmarkError("agreement needs at least one swarm")
    scores = tuple(float(swarm.best.score) for swarm in swarms)
    lowest = min(scores)
    finite = all(math.isfinite(value) for value in scores)
    spread = max(scores) - lowest if finite else math.inf
    allowed = score_margin + score_fraction * lowest if math.isfinite(lowest) else math.inf
    by_name = {entry.name: (index, entry) for index, entry in enumerate(posterior.parameters)}
    parameters = []
    for name in constrained:
        if name not in by_name:
            raise BenchmarkError(f"constrained parameter {name!r} is not the posterior's")
        index, entry = by_name[name]
        interval = entry.interval(AGREEMENT_LEVEL)
        width = interval.scale_coordinate[1] - interval.scale_coordinate[0]
        values = tuple(
            _scale_coordinate(swarm.best.unit[index], entry.bounds, entry.scale) for swarm in swarms
        )
        value_spread = max(values) - min(values)
        parameters.append(
            ParameterAgreement(name, values, value_spread, width, bool(value_spread <= width))
        )
    return Agreement(
        scores=scores,
        lowest=lowest,
        spread=spread,
        allowed=allowed,
        score_margin=float(score_margin),
        score_fraction=float(score_fraction),
        scores_agree=bool(finite and spread <= allowed),
        parameters=tuple(parameters),
    )


# The command.


def settings_hash(
    region_sha256: str,
    posterior_sha256: str,
    emulator: str,
    seeds: Sequence[int],
    size: int,
    generations: int,
    thresholds: Mapping[str, float],
    keys: Mapping[str, str],
    polish_iterations: int,
) -> str:
    """The first 12 hex digits of the SHA-256 of the canonical JSON of the benchmark's settings
    (among them the polish iterations and the start rule's version,
    :data:`mimic_bench.swarm.START_RULE_VERSION`, so benchmarks of other polish settings never
    share a directory) and of what fixes its runs and scores (``keys``, ``run_keys_from`` in
    ``benchmark.json``: the executable's SHA-256, ``inputs_sha256``, the reducer-set identity and
    the scoring code's SHA-256), so a rebuilt Mimic, changed tree files, a reducer edit or an edited
    column transform give a new directory rather than replacing a ``benchmark.json``. The swarm
    hash, and so the set names, does not cover them: after a rebuild or changed trees the same seeds
    would reuse the stored sets and stop where a generation diverges, so such a benchmark needs new
    ``--seeds``; after a reducer edit or an edited column transform the region itself is stale (the
    benchmark refuses it), so refit the emulator and recompute the region, since new ``--seeds``
    alone would reuse the stale region."""
    document = {
        "keys": dict(keys),
        "region_sha256": region_sha256,
        "posterior_sha256": posterior_sha256,
        "emulator": emulator,
        "seeds": [int(seed) for seed in seeds],
        "size": int(size),
        "generations": int(generations),
        "polish_iterations": int(polish_iterations),
        "start_rule": START_RULE_VERSION,
        "thresholds": {name: float(value) for name, value in thresholds.items()},
    }
    return hashlib.sha256(canonical_json(document).encode("utf-8")).hexdigest()[:12]


def check_thresholds(
    score_margin: Any, score_fraction: Any, width_threshold: Any, r_threshold: Any
) -> dict[str, float]:
    """The thresholds, each a finite number: the margin and fraction at least 0, the width
    threshold in (0, 1], the ``|r|`` threshold in [0, 1].

    Raises:
        BenchmarkError: As described.
    """
    checked = {}
    for name, value, low, high, open_low in (
        ("score_margin", score_margin, 0.0, math.inf, False),
        ("score_fraction", score_fraction, 0.0, math.inf, False),
        ("width_threshold", width_threshold, 0.0, 1.0, True),
        ("r_threshold", r_threshold, 0.0, 1.0, False),
    ):
        ok = not isinstance(value, bool) and isinstance(value, (int, float))
        ok = ok and math.isfinite(value) and value <= high
        ok = ok and (value > low if open_low else value >= low)
        if not ok:
            raise BenchmarkError(f"--{name.replace('_', '-')} {value!r} is out of range")
        checked[name] = float(value)
    return checked


def check_seeds(seeds: Sequence[Any]) -> tuple[int, ...]:
    """Three distinct swarm seeds, each in [0, :data:`SEED_MAX`].

    Raises:
        BenchmarkError: As described.
    """
    seeds = tuple(seeds)
    if len(seeds) != 3 or len(set(seeds)) != 3:
        raise BenchmarkError(f"--seeds must be three distinct seeds, found {list(seeds)}")
    for seed in seeds:
        check_swarm_settings(seed, 1, 1)
    return seeds


def _file_sha256(path: Path) -> str:
    return sha256_bytes(_read_bytes(Path(path)))


def _listed_spelling(path: Path) -> Path:
    """An absolute path with each component replaced by its spelling in its parent directory's
    listing (:func:`mimic_bench.extensions.listed_spelling`: the component itself when listed,
    else the one listed name it matches caselessly, else the component as given); a component
    whose parent cannot be listed is kept as given."""
    parent = Path(path.anchor)
    for component in path.parts[1:]:
        try:
            component, _ = listed_spelling(parent, component)
        except UnlistableDirectoryError:
            pass
        parent = parent / component
    return parent


def canonical_spelling(path: Path, store: Path) -> str:
    """The one spelling ``benchmark.json`` records an input file by: the path resolved
    (:meth:`pathlib.Path.resolve`, which settles a relative path and symlinks), then each
    component replaced by its spelling in its parent directory's listing (which settles case and
    Unicode normalisation on a filesystem that ignores them), then made relative to the store
    (spelled the same way) when it lies inside it, as a POSIX path. Two spellings of one file give
    one string, so a rerun naming the same files differently writes the same bytes."""
    spelled = _listed_spelling(Path(path).resolve())
    base = _listed_spelling(Path(store).resolve())
    if spelled.is_relative_to(base):
        return spelled.relative_to(base).as_posix()
    return spelled.as_posix()


def benchmark_document(
    spec: CalibrationSpec,
    fit: FitDefinition,
    emulator: str,
    region: RegionRecord,
    posterior: PosteriorRecord,
    reducer_identity: str,
    settings: Mapping[str, Any],
    swarms: Sequence[SwarmRun],
    best: SwarmPoint,
    best_score: Score | None,
    best_consistency: Consistency | None,
    classes: Sequence[ParameterClass],
    agreed: Agreement,
) -> dict[str, Any]:
    """``benchmark.json``'s content (deterministic in its inputs; see the module docstring): each
    input file by its :func:`canonical_spelling` beside its SHA-256."""
    names = region.names
    failed = [point for swarm in swarms for point in swarm.failed]

    def spelled(path: Path) -> str:
        return canonical_spelling(path, spec.store)

    return {
        "format_version": BENCHMARK_FORMAT_VERSION,
        "spec": {"source": spelled(spec.source), "sha256": _file_sha256(spec.source)},
        "reducer_set_identity": reducer_identity,
        "fit_definition": {
            "name": fit.name,
            "source": spelled(fit.source),
            "sha256": _file_sha256(fit.source),
            "identity": fit.identity,
            "implausibility_cut": float(fit.implausibility_cut),
        },
        "emulator": emulator,
        "region": {
            "file": spelled(region.path),
            "sha256": region.sha256,
            "settings": region.document.get("settings"),
            "training": region.document.get("training"),
            "empty": region.empty,
            "bounding_box_unit": {
                name: list(pair) for name, pair in zip(names, region.bounds, strict=True)
            },
        },
        "posterior": {
            "file": spelled(posterior.path),
            "sha256": posterior.sha256,
            "draws": {"file": spelled(posterior.draws_path), "sha256": posterior.draws_sha256},
            "levels": list(posterior.levels),
            "settings": posterior.document.get("settings"),
        },
        "settings": dict(settings),
        "substeps": region.substeps,
        "searched": list(names),
        "libraries": {"numpy": np.__version__, "scipy": scipy.__version__},
        "score_rule": SCORE_NOTE,
        "best": {
            "seed": next(s.seed for s in swarms if best in s.history),
            **best.as_json(names),
            "score_breakdown": None if best_score is None else best_score.as_json(),
            "consistency": None if best_consistency is None else best_consistency.as_json(),
            "label": None if best_consistency is None else best_consistency.label,
        },
        "classification": [entry.as_json() for entry in classes],
        "constrained": [entry.name for entry in classes if entry.constrained],
        "agreement": agreed.as_json(),
        "failed_runs": {
            "count": len(failed),
            "runs": [
                {"key": p.key, "set": p.set_name, "row_id": p.row_id, "reason": p.reason}
                for p in failed
            ],
        },
        "swarms": [swarm.as_json() for swarm in swarms],
        "manifest": MANIFEST_NOTE,
    }


def benchmark_directory(store: Path, fit_identity: str, settings: str) -> Path:
    """``<store>/benchmarks/<fit id>-<settings hash>``."""
    return Path(store) / BENCHMARKS / f"{fit_identity}-{settings}"


def benchmark_command(
    spec_path: Path,
    repo_root: Path,
    fit_path: Path,
    emulator_id: str,
    region_dir: Path,
    *,
    seeds: Sequence[int] = DEFAULT_SEEDS,
    size: int | None = None,
    generations: int = DEFAULT_GENERATIONS,
    polish_iterations: int = POLISH_ITERATIONS,
    workers: int = 8,
    timeout_s: float = RUN_TIMEOUT_S,
    score_margin: float = DEFAULT_SCORE_MARGIN,
    score_fraction: float = DEFAULT_SCORE_FRACTION,
    width_threshold: float = DEFAULT_WIDTH_THRESHOLD,
    r_threshold: float = DEFAULT_R_THRESHOLD,
    report: Callable[[str], None] = print,
) -> int:
    """Run ``benchmark`` (see the module docstring): three swarms, each followed by its polish
    (``polish_iterations`` iterations; 0 skips it), the best of all with its label, score
    breakdown and agreement, written to ``benchmark.json``.

    Returns:
        0 when every run succeeded; 2, ``benchmark.json`` still written, when any run failed or had
        no reduction.

    Raises:
        CalibrationSpecError, MetadataError, ExtensionError: If the spec is refused.
        FitDefinitionError: If the fit definition is refused.
        BenchmarkError: If a setting, the region directory or its files are refused, or the
            region's emulator is stale under the current code (:func:`check_emulator_current`;
            all before any run).
        RegionError: If ``region.json`` is not a region record.
        EmulatorError: If the emulator is unknown or fails verification.
        PosteriorError: If the posterior's levels lack the 68% or 90% interval.
        StoreLockedError: If the store is locked before any set is stored.
        BenchmarkStopped: If a swarm stops after a set is stored, or a step after the swarms is
            refused (exit 2; ``benchmark.json`` is not written).
        BenchmarkInterrupted: If SIGINT or SIGTERM halted a run (``benchmark.json`` is not
            written; the sets and runs stored remain and are reused).
    """
    seeds = check_seeds(seeds)
    check_swarm_settings(0, 1 if size is None else size, generations)
    check_polish_iterations(polish_iterations)
    thresholds = check_thresholds(score_margin, score_fraction, width_threshold, r_threshold)
    spec = load_calibration_spec(Path(spec_path), Path(repo_root))
    fit = load_fit_definition(Path(fit_path), spec)
    store = spec.store
    if not store.is_dir():
        raise BenchmarkError(f"{store}: the spec's run store does not exist")
    with StoreLock(store):
        # The region's own refusals first: they need no built Mimic.
        region, posterior = load_region_inputs(Path(region_dir), spec, fit, emulator_id)
        keys = planned_keys(spec)
        identity = keys["reducer_set_identity"]
        check_region_reducer(region, identity)
        check_emulator_current(spec, region, load_emulator(store, emulator_id))
    keys["scoring_code_sha256"] = scoring_code_sha256(spec, fit)
    parameters = spec.parameters.searched
    size = default_size(len(parameters)) if size is None else size
    summary, classes = posterior_classes(posterior, parameters, width_threshold, r_threshold)
    for entry in summary.parameters:
        entry.interval(AGREEMENT_LEVEL)  # refused before any run when the level is absent
    settings = {
        "seeds": list(seeds),
        "size": size,
        "generations": generations,
        "polish_iterations": polish_iterations,
        "start_rule": START_RULE_VERSION,
        **thresholds,
        "run_keys_from": keys,
    }
    digest = settings_hash(
        region.sha256,
        posterior.sha256,
        emulator_id,
        seeds,
        size,
        generations,
        thresholds,
        keys,
        polish_iterations,
    )
    settings["settings_sha256_12"] = digest
    directory = benchmark_directory(store, fit.identity, digest)
    report(
        f"benchmark of fit definition {fit.name!r} ({fit.identity[:12]}) in region "
        f"{region.path.parent.name}: seeds {list(seeds)}, size {size}, generations "
        f"{generations}, polish iterations {polish_iterations}, SubSteps {region.substeps}"
    )
    swarms: list[SwarmRun] = []
    for seed in seeds:
        try:
            swarms.append(
                run_swarm(
                    spec,
                    store,
                    fit,
                    region,
                    posterior,
                    seed,
                    size,
                    generations,
                    polish_iterations=polish_iterations,
                    workers=workers,
                    timeout_s=timeout_s,
                    run_keys=keys,
                    report=report,
                )
            )
        except BenchmarkStopped as exc:
            if not swarms and exc.stored == 0 and isinstance(exc.__cause__, ValueError):
                # Nothing stored yet: a refused input (exit 1), its explanation kept.
                raise BenchmarkError(str(exc)) from exc.__cause__
            raise
    try:
        _finish(
            spec,
            fit,
            emulator_id,
            region,
            posterior,
            identity,
            settings,
            swarms,
            summary,
            classes,
            thresholds,
            directory,
            report,
        )
    except (ValueError, StoreError) as exc:
        raise BenchmarkStopped(
            f"the benchmark stopped after its swarms ran: {type(exc).__name__}: {exc}"
        ) from exc
    failed = [point for swarm in swarms for point in swarm.failed]
    return 0 if not failed else 2


def _finish(
    spec,
    fit,
    emulator_id,
    region,
    posterior,
    identity,
    settings,
    swarms,
    summary,
    classes,
    thresholds,
    directory,
    report,
) -> Path:
    """Judge the swarms' best point and write ``benchmark.json`` (see the module docstring)."""
    store = spec.store
    best = min((swarm.best for swarm in swarms), key=lambda point: point.score)
    best_score = best_consistency = None
    columns = None
    if math.isfinite(best.score):
        with StoreLock(store):
            statistics = [statistic.name for statistic in fit.statistics]
            columns = run_columns(spec, store, best.key, statistics, reducer_identity=identity)
    if columns is not None:
        best_score = score(fit, columns)
        best_consistency = consistency(fit, columns)
    agreed = agreement(
        swarms,
        summary,
        [entry.name for entry in classes if entry.constrained],
        score_margin=thresholds["score_margin"],
        score_fraction=thresholds["score_fraction"],
    )
    document = benchmark_document(
        spec,
        fit,
        emulator_id,
        region,
        posterior,
        identity,
        settings,
        swarms,
        best,
        best_score,
        best_consistency,
        classes,
        agreed,
    )
    data = (json.dumps(document, indent=2, allow_nan=False) + "\n").encode("utf-8")
    path = directory / BENCHMARK_JSON
    written = False
    try:
        with StoreLock(store):
            directory.mkdir(parents=True, exist_ok=True)
            _write_atomic(path, data)
            written = True
        failed = [point for swarm in swarms for point in swarm.failed]
        _report(report, swarms, best, best_score, best_consistency, agreed, failed, path)
    except KeyboardInterrupt:
        if not written:
            raise
        raise BenchmarkInterrupted(
            f"interrupted after {path} was written (the file is complete; only the report was cut "
            "short)"
        ) from None
    return path


def _report(report, swarms, best, best_score, best_consistency, agreed, failed, path) -> None:
    """Print the benchmark's outcome."""
    for swarm in swarms:
        counts: dict[str, int] = {}
        for point in swarm.history:
            counts[point.outcome] = counts.get(point.outcome, 0) + 1
        outcomes = ", ".join(f"{name} {count}" for name, count in sorted(counts.items()))
        polished = swarm.polish
        report(
            f"swarm seed {swarm.seed}: {len(swarm.history)} evaluations ({outcomes}); best "
            f"score {swarm.best.score:.6g} (run {swarm.best.key}, {swarm.best.phase} generation "
            f"{swarm.best.generation}); polish: {polished.iterations} of {polished.asked} "
            f"iterations, {polished.accepted} accepted, stop {polished.stop!r}, "
            f"{polished.runs_made} runs made"
        )
    if best_consistency is None:
        report("best: no run has a score (every run failed or had a column without a value)")
    else:
        largest = best_score.largest
        report(
            f"best: score {best.score:.6g}, run {best.key}, {best_consistency.label} (second-"
            f"largest I {best_consistency.second:.4g}, cut {best_consistency.cut:g}); largest "
            f"|residual| {abs(largest.residual) if largest else math.nan:.4g}"
        )
        for name, value in best_score.per_statistic().items():
            report(f"  {name}: weighted chi^2 {value:.6g}")
    report(
        f"agreement: best scores spread {agreed.spread:.4g} against {agreed.allowed:.4g} "
        f"({agreed.score_margin:g} + {agreed.score_fraction:g} x {agreed.lowest:.6g}): "
        f"{'agree' if agreed.scores_agree else 'differ'}"
    )
    for entry in agreed.parameters:
        report(
            f"  {entry.name}: best values spread {entry.spread:.4g} against the 68% width "
            f"{entry.width:.4g}: {'agree' if entry.agree else 'differ'}"
        )
    for point in failed:
        report(f"failed: run {point.key} ({point.set_name} {point.row_id}): {point.reason}")
    report(f"wrote {path}")


# The check command.


def checks_directory(store: Path, check_identity: str, key: str) -> Path:
    """``<store>/checks/<check id>-<run key>``."""
    return Path(store) / CHECKS / f"{check_identity}-{key}"


def _benchmark_best_key(path: Path, spec: CalibrationSpec) -> tuple[str, str]:
    """The best run's key a ``benchmark.json`` records, and the file's SHA-256.

    Raises:
        BenchmarkError: If the file is unreadable, not a benchmark of this layout, written for
            another spec file (its SHA-256), or records no best run key.
    """
    data = _read_bytes(path)
    try:
        document = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise BenchmarkError(f"{path}: not a benchmark.json ({exc})") from exc
    if not isinstance(document, dict) or document.get("format_version") != BENCHMARK_FORMAT_VERSION:
        raise BenchmarkError(
            f"{path}: not a benchmark.json of format version {BENCHMARK_FORMAT_VERSION}"
        )
    recorded = document.get("spec")
    spec_sha256 = _file_sha256(spec.source)
    if not isinstance(recorded, dict) or recorded.get("sha256") != spec_sha256:
        raise BenchmarkError(
            f"{path}: the benchmark was written for another spec file than {spec.source} "
            f"(SHA-256 {spec_sha256})"
        )
    best = document.get("best")
    key = best.get("key") if isinstance(best, dict) else None
    if not isinstance(key, str) or not RUN_KEY_PATTERN.fullmatch(key):
        raise BenchmarkError(f"{path}: records no best run key")
    return key, sha256_bytes(data)


def check_document(
    spec: CalibrationSpec,
    check_definition: CheckDefinition,
    result: Check,
    reducer_identity: str,
    scoring_code: str,
) -> dict[str, Any]:
    """``check.json``'s content: deterministic in what the comparison rests on (see the module
    docstring); how the run was named (a key or a benchmark's best) is not part of it."""
    return {
        "format_version": FORMAT_VERSION,
        "spec": {"source": str(Path(spec.source).resolve()), "sha256": _file_sha256(spec.source)},
        "reducer_set_identity": reducer_identity,
        "check_definition": {
            "name": check_definition.name,
            "source": str(Path(check_definition.source).resolve()),
            "sha256": _file_sha256(check_definition.source),
            "identity": check_definition.identity,
        },
        "run": result.key,
        "scoring_code_sha256": scoring_code,
        "check": result.as_json(),
        "manifest": CHECK_MANIFEST_NOTE,
    }


CHECK_PATH_FIELDS = (("spec", "source"), ("check_definition", "source"))
"""The fields of ``check.json`` that spell a file's path, which a rerun may spell differently; the
file's SHA-256 beside each identifies it."""


def _without_paths(document: Any) -> Any:
    """``document`` with the :data:`CHECK_PATH_FIELDS` removed (a copy; anything that is not a
    ``check.json`` mapping is returned as it is)."""
    if not isinstance(document, dict):
        return document
    stripped = dict(document)
    for section, field in CHECK_PATH_FIELDS:
        if isinstance(stripped.get(section), dict):
            stripped[section] = {k: v for k, v in stripped[section].items() if k != field}
    return stripped


def _check_differences(existing: bytes, document: Mapping[str, Any]) -> list[str]:
    """The top-level fields in which a written ``check.json`` differs from ``document``, the
    path fields (:data:`CHECK_PATH_FIELDS`) ignored: empty when the check is the same one, its
    paths perhaps spelled otherwise; ``["the whole file (not JSON)"]`` when it does not parse."""
    try:
        written = json.loads(existing.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return ["the whole file (not JSON)"]
    old, new = _without_paths(written), _without_paths(json.loads(json.dumps(document)))
    if not isinstance(old, dict):
        return ["the whole file (not a JSON object)"]
    return sorted(key for key in set(old) | set(new) if old.get(key) != new.get(key))


def check_command(
    spec_path: Path,
    repo_root: Path,
    check_path: Path,
    *,
    run_key: str | None = None,
    benchmark_file: Path | None = None,
    chi2_per_point_limit: float = DEFAULT_CHECK_CHI2_PER_POINT,
    sigma_limit: float = DEFAULT_CHECK_SIGMA,
    report: Callable[[str], None] = print,
) -> int:
    """Run ``check`` (see the module docstring): compare one stored run (``run_key``, or the best
    run ``benchmark_file`` records) with a check definition and write ``check.json``.

    Returns:
        0 when ``check.json`` is written (or already holds these bytes), whatever the verdicts.

    Raises:
        CalibrationSpecError, MetadataError, ExtensionError: If the spec is refused.
        FitDefinitionError: If the check definition is refused.
        BenchmarkError: If not exactly one of ``run_key`` and ``benchmark_file`` is given, the key
            is not a run key, the benchmark file is refused, the store does not exist, the check
            has no point, or ``check.json`` already holds other content.
        TrainingError: If the run is not stored, not verified or has no reduction under the
            spec's reducer set.
        StoreLockedError: If the store is locked.
    """
    if (run_key is None) == (benchmark_file is None):
        raise BenchmarkError("give exactly one of --run and --benchmark")
    if run_key is not None and not RUN_KEY_PATTERN.fullmatch(str(run_key)):
        raise BenchmarkError(f"--run {run_key!r} is not a run key (64 lowercase hex digits)")
    chi2_per_point_limit = _limit(chi2_per_point_limit, "the chi^2-per-point limit")
    sigma_limit = _limit(sigma_limit, "the sigma limit")
    spec = load_calibration_spec(Path(spec_path), Path(repo_root))
    check_definition = load_check_definition(Path(check_path), spec)
    if not any(statistic.points for statistic in check_definition.statistics):
        raise BenchmarkError(
            f"check definition {check_definition.name!r} has no observed point to compare"
        )
    store = spec.store
    if not store.is_dir():
        raise BenchmarkError(f"{store}: the spec's run store does not exist")
    if benchmark_file is not None:
        key, digest = _benchmark_best_key(Path(benchmark_file), spec)
        report(f"run {key}: the best run of {benchmark_file} (SHA-256 {digest})")
    else:
        key = str(run_key)
    names = [statistic.name for statistic in check_definition.statistics]
    with StoreLock(store):
        columns = run_columns(spec, store, key, names)
    statistics = [statistic for statistic in spec.statistics if statistic.name in names]
    scoring_code = sha256_bytes(canonical_json(code_sha256(spec, statistics)).encode("utf-8"))
    result = check(
        check_definition,
        columns,
        chi2_per_point_limit=chi2_per_point_limit,
        sigma_limit=sigma_limit,
    )
    document = check_document(
        spec, check_definition, result, columns.reducer_set_identity, scoring_code
    )
    data = (json.dumps(document, indent=2, allow_nan=False) + "\n").encode("utf-8")
    directory = checks_directory(store, check_definition.identity, key)
    path = directory / CHECK_JSON
    with StoreLock(store):
        if path.exists():
            differing = _check_differences(_read_bytes(path), document)
            if differing:
                raise BenchmarkError(
                    f"{path} already holds a check of other content (it differs in "
                    f"{', '.join(differing)}); a written check.json is never replaced, so move it "
                    "aside to keep both"
                )
            written = False
        else:
            directory.mkdir(parents=True, exist_ok=True)
            _write_atomic(path, data)
            written = True
    _report_check(report, check_definition, result, path, written)
    return EXIT_OK


def _report_check(report, check_definition, result: Check, path: Path, written: bool) -> None:
    """Print the check's outcome."""
    report(
        f"check {check_definition.name!r} ({check_definition.identity[:12]}) of run {result.key}: "
        f"chi^2 per point limit {result.chi2_per_point_limit:g}, sigma limit "
        f"{result.sigma_limit:g}"
    )
    for statistic in result.statistics:
        verdict = {True: "passes", False: "fails", None: "not judged (no point)"}[statistic.passes]
        report(
            f"  {statistic.name}: {len(statistic.points)} points ({statistic.masked} masked "
            f"columns, {len(statistic.without_real_data)} without real data), chi^2 per point "
            f"{statistic.chi2_per_point:.4g}, {statistic.beyond} beyond {statistic.sigma_limit:g} "
            f"sigma: {verdict}"
        )
        for label in statistic.without_model_value:
            report(f"    {label}: no model value (chi^2 +inf)")
        for label, note in statistic.without_real_data:
            report(f"    {label}: no observed value ({note})")
    report(f"{'wrote' if written else 'unchanged (already written)'} {path}")


# The confirm command.


CONFIRM_PREFIX = "cf"
"""The prefix of a confirmation's one-row proposed set."""

CONFIRM_JSON_PREFIX = "confirm-"
"""``<store>/benchmarks/<the benchmark's directory>/confirm-<h>.json``."""

CONFIRM_INERT_SEED = 0
"""The seed of the one-row set's inert coordinate (it reaches no run file, so no run key)."""

FIT_IDENTITY_PATTERN = re.compile(r"[0-9a-f]{64}")
SETTINGS_HASH_PATTERN = re.compile(r"[0-9a-f]{12}")

CONFIRM_NOTE = (
    "per column of every statistic: each run's value and noise variance from its column transform "
    f"under the zero-count rule (a column without a run value takes its count-floored value when "
    f"its transform gives one; the variance floored at {VARIANCE_FLOOR:g} as in training), and "
    "difference = (y_box - y_spec_box) / sqrt(max(V_spec_box, V_box)), the difference in units of "
    "the larger noise sigma (null when either run has no value)"
)

CONFIRM_MANIFEST_NOTE = (
    "benchmarks/ is outside the store's manifest (runs/ and designs/); this file records the "
    "SHA-256 of the spec and benchmark files"
)

CONFIRM_PATH_FIELDS = (("spec", "source"), ("benchmark", "file"))
"""The fields of a confirmation file that spell a file's path (compared without them)."""


@dataclass(frozen=True)
class BenchmarkBest:
    """The best point a ``benchmark.json`` records, as ``confirm`` reads it.

    Attributes:
        path, sha256: The file and its SHA-256.
        key: The best run's key on the spec's box.
        unit: Its searched parameters' unit coordinates, in the spec's order.
        physical: Their physical values, as recorded.
        substeps: The SubSteps value the benchmark ran at (its region's).
        directory: ``<store>/benchmarks/<fit id>-<settings hash>``, the benchmark's directory.
    """

    path: Path
    sha256: str
    key: str
    unit: tuple[float, ...]
    physical: tuple[float, ...]
    substeps: int
    directory: Path


def _physical_value(value: Any, where: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise BenchmarkError(f"{where}: {value!r} is not a finite parameter value")
    return float(value)


def read_benchmark_best(path: Path, spec: CalibrationSpec) -> BenchmarkBest:
    """The best point of a ``benchmark.json`` of ``spec``'s file, held in the spec's store.

    Raises:
        BenchmarkError: If the file is refused as :func:`check_command` refuses it (unreadable,
            another layout or spec file, no best run key), changed while it was read, does not
            search the spec's parameters, records no unit coordinate in [0, 1], finite physical
            value or positive SubSteps for each, names no benchmark directory (its fit identity
            and settings hash), or is not the ``benchmark.json`` the spec's store holds in that
            directory (the same file, whatever its spelling: :meth:`pathlib.Path.samefile`, so a
            relative, symlinked or case-variant path to it is accepted; and its bytes compared:
            a copy elsewhere is refused).
    """
    path = Path(path)
    key, digest = _benchmark_best_key(path, spec)
    data = _read_bytes(path)
    if sha256_bytes(data) != digest:
        raise BenchmarkError(f"{path}: changed while it was read")
    document = json.loads(data.decode("utf-8"))
    names = [parameter.name for parameter in spec.parameters.searched]
    if document.get("searched") != names:
        raise BenchmarkError(f"{path}: searches {document.get('searched')!r}, the spec {names}")
    best = document["best"]
    unit, physical = best.get("unit"), best.get("physical")
    if not isinstance(unit, dict) or not isinstance(physical, dict):
        raise BenchmarkError(f"{path}: the best point records no unit and physical values")
    if sorted(unit) != sorted(names) or sorted(physical) != sorted(names):
        raise BenchmarkError(f"{path}: the best point does not give every searched parameter")
    units = tuple(_unit_bound(unit[name], f"{path}: best unit {name}") for name in names)
    values = tuple(_physical_value(physical[name], f"{path}: best {name}") for name in names)
    substeps = document.get("substeps")
    if isinstance(substeps, bool) or not isinstance(substeps, int) or substeps < 1:
        raise BenchmarkError(f"{path}: SubSteps {substeps!r} is not a positive integer")
    fit = document.get("fit_definition")
    settings = document.get("settings")
    fit_identity = fit.get("identity") if isinstance(fit, dict) else None
    digest12 = settings.get("settings_sha256_12") if isinstance(settings, dict) else None
    if not (
        isinstance(fit_identity, str)
        and FIT_IDENTITY_PATTERN.fullmatch(fit_identity)
        and isinstance(digest12, str)
        and SETTINGS_HASH_PATTERN.fullmatch(digest12)
    ):
        raise BenchmarkError(f"{path}: records no fit identity and settings hash")
    directory = benchmark_directory(spec.store, fit_identity, digest12)
    held = directory / BENCHMARK_JSON
    try:
        same_file = held.is_file() and path.samefile(held)
    except OSError:
        same_file = False
    if not same_file or _file_sha256(held) != digest:
        raise BenchmarkError(
            f"{path}: not the benchmark.json the spec's store holds at {held} (a confirmation "
            "is written beside the store's own benchmark)"
        )
    return BenchmarkBest(path, digest, key, units, values, int(substeps), directory)


def confirm_hash(benchmark_sha256: str, first_file: int, last_file: int) -> str:
    """The first 12 hex digits of the SHA-256 of the canonical JSON of the benchmark file's
    SHA-256 and the box: ``{"benchmark_sha256": ..., "box": [first, last]}``."""
    document = {"benchmark_sha256": benchmark_sha256, "box": [int(first_file), int(last_file)]}
    return hashlib.sha256(canonical_json(document).encode("utf-8")).hexdigest()[:12]


def confirm_set_name(hash12: str) -> str:
    """``cf-<h>``."""
    return f"{CONFIRM_PREFIX}-{hash12}"


def confirm_design(spec: CalibrationSpec, best: BenchmarkBest, set_name: str) -> SobolDesign:
    """The one-row proposed set of the benchmark's best point: its recorded unit coordinates,
    the drawn SubSteps coordinate that maps back to the benchmark's SubSteps, the inert
    coordinate drawn by :data:`CONFIRM_INERT_SEED`. The design mapping depends on the spec's
    parameters, not its box, so the row's physical values are the benchmark run's.

    Raises:
        BenchmarkError: If a physical value or the SubSteps value is not the one the benchmark
            records, bit for bit (the spec's ranges or scales changed since the benchmark).
        SobolDesignError: As :func:`mimic_bench.design.proposed_design`.
    """
    point = [*best.unit, *_drawn_substeps(spec, best.substeps)]
    design = proposed_design(spec, set_name, [point], CONFIRM_INERT_SEED)
    [row] = design.rows
    names = [parameter.name for parameter in spec.parameters.searched]
    for name, recorded in zip(names, best.physical, strict=True):
        mapped = float(row.value(name))
        if mapped != recorded:
            raise BenchmarkError(
                f"{best.path}: {name}'s unit coordinate maps to {mapped!r} now, not the recorded "
                f"{recorded!r} (the spec's ranges or scales changed since the benchmark)"
            )
    found = _row_substeps(spec, row)
    if found is not None and found != best.substeps:
        raise BenchmarkError(
            f"{best.path}: the row runs at SubSteps {found}, not the benchmark's {best.substeps}"
        )
    return design


@dataclass(frozen=True)
class ComparedColumn:
    """One column of a confirmation: the same point on the spec's box and on the declared box.

    Attributes:
        statistic, label: The column.
        spec_box, box: Each run's value under the zero-count rule (:class:`RunValue`).
        larger_sigma: ``sqrt(max(V_spec_box, V_box))`` (NaN when either has no value).
        difference: ``(y_box - y_spec_box) / larger_sigma`` (NaN when either has no value).
    """

    statistic: str
    label: str
    spec_box: RunValue
    box: RunValue
    larger_sigma: float
    difference: float

    def as_json(self) -> dict[str, Any]:
        def run(value: RunValue) -> dict[str, Any]:
            return {
                "y": _number(value.y),
                "variance": _number(value.variance),
                "floored": value.floored,
            }

        return {
            "statistic": self.statistic,
            "label": self.label,
            "spec_box": run(self.spec_box),
            "box": run(self.box),
            "larger_sigma": _number(self.larger_sigma),
            "difference_sigma": _number(self.difference),
        }


def compare_runs(spec_box: RunColumns, box: RunColumns) -> tuple[ComparedColumn, ...]:
    """Every column of every statistic of ``spec_box`` (the order its statistics and columns
    have) beside ``box``'s, the difference in units of the larger noise sigma (see
    :data:`CONFIRM_NOTE`).

    Raises:
        BenchmarkError: If the two runs do not give the same statistics and columns.
    """
    compared = []
    for name, columns in spec_box.statistics.items():
        other = box.statistics.get(name)
        if other is None or [c.label for c in other] != [c.label for c in columns]:
            raise BenchmarkError(f"statistic {name!r}: the two runs give other columns")
        for index, column in enumerate(columns):
            first = _value(columns, spec_box.floored.get(name), index)
            second = _value(other, box.floored.get(name), index)
            sigma = difference = math.nan
            if first.has_value and second.has_value:
                sigma = math.sqrt(max(first.variance, second.variance))
                difference = (second.y - first.y) / sigma
            compared.append(ComparedColumn(name, column.label, first, second, sigma, difference))
    return tuple(compared)


def _box_json(spec: CalibrationSpec) -> dict[str, Any]:
    box = spec.box
    return {
        "first_file": box.first_file,
        "last_file": box.last_file,
        "n_files": box.n_files,
        "total_files": box.total_files,
        "volume_mpc3_h3": box.volume,
    }


def confirm_document(
    spec: CalibrationSpec,
    box_spec: CalibrationSpec,
    best: BenchmarkBest,
    set_name: str,
    runs: Mapping[str, Mapping[str, str]],
    scoring_code: str,
    compared: Sequence[ComparedColumn],
) -> dict[str, Any]:
    """``confirm-<h>.json``'s content: deterministic in what the comparison rests on."""
    names = [parameter.name for parameter in spec.parameters.searched]
    statistics: dict[str, list[ComparedColumn]] = {}
    for column in compared:
        statistics.setdefault(column.statistic, []).append(column)
    summary = []
    for name, columns in statistics.items():
        valued = [c for c in columns if math.isfinite(c.difference)]
        largest = max(valued, key=lambda c: abs(c.difference)) if valued else None
        summary.append(
            {
                "statistic": name,
                "columns": len(columns),
                "compared": len(valued),
                "largest_abs_difference_sigma": (
                    None if largest is None else abs(largest.difference)
                ),
                "largest_column": None if largest is None else largest.label,
            }
        )
    return {
        "format_version": FORMAT_VERSION,
        "spec": {"source": str(Path(spec.source).resolve()), "sha256": _file_sha256(spec.source)},
        "benchmark": {
            "file": str(best.path.resolve()),
            "sha256": best.sha256,
            "directory": best.directory.name,
        },
        "set": set_name,
        "inert_seed": CONFIRM_INERT_SEED,
        "substeps": best.substeps,
        "searched": names,
        "unit": dict(zip(names, best.unit, strict=True)),
        "physical": dict(zip(names, best.physical, strict=True)),
        "spec_box": _box_json(spec),
        "box": _box_json(box_spec),
        "runs": {name: dict(entry) for name, entry in runs.items()},
        "scoring_code_sha256": scoring_code,
        "rule": CONFIRM_NOTE,
        "statistics": summary,
        "columns": [column.as_json() for column in compared],
        "manifest": CONFIRM_MANIFEST_NOTE,
    }


def _differences(existing: bytes, document: Mapping[str, Any], fields) -> list[str]:
    """The top-level fields in which a written file differs from ``document``, the path
    ``fields`` (``(section, field)`` pairs) ignored."""
    try:
        written = json.loads(existing.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return ["the whole file (not JSON)"]

    def stripped(value: Any) -> Any:
        if not isinstance(value, dict):
            return value
        value = dict(value)
        for section, field in fields:
            if isinstance(value.get(section), dict):
                value[section] = {k: v for k, v in value[section].items() if k != field}
        return value

    old, new = stripped(written), stripped(json.loads(json.dumps(document)))
    if not isinstance(old, dict):
        return ["the whole file (not a JSON object)"]
    return sorted(key for key in set(old) | set(new) if old.get(key) != new.get(key))


def _confirmation(
    spec: CalibrationSpec,
    box_spec: CalibrationSpec,
    best: BenchmarkBest,
    set_name: str,
    spec_columns: RunColumns,
    box_columns: RunColumns,
    key: str,
    expected: Mapping[str, str],
    inputs: StoreInputs,
    spec_identity: str,
) -> dict[str, Any]:
    """The confirmation's document from the two runs' columns (:func:`compare_runs`,
    :func:`confirm_document`).

    Raises:
        BenchmarkError: If the two runs give other columns, or a file cannot be read.
        ValueError: If a value is not JSON-able.
    """
    compared = compare_runs(spec_columns, box_columns)
    runs = {
        "spec_box": {
            "key": best.key,
            "reducer_set_identity": spec_identity,
            "executable_sha256": inputs.executable_sha256,
            "inputs_sha256": inputs.inputs_sha256,
        },
        "box": {"key": key, **expected},
    }
    scoring_code = sha256_bytes(
        canonical_json(code_sha256(spec, list(spec.statistics))).encode("utf-8")
    )
    return confirm_document(spec, box_spec, best, set_name, runs, scoring_code, compared)


def _refuse_other_confirmation(path: Path, expected: Mapping[str, str]) -> None:
    """Refuse, before anything is stored or run, a written ``confirm-<h>.json`` whose
    confirmation run was planned with another executable, inputs or reducer set than
    ``expected`` (its comparison would differ, and a written confirmation is never replaced).

    Raises:
        BenchmarkError: If the file exists and is not a confirmation file (not JSON, not a JSON
            object, or without a ``runs.box`` mapping), or records another value.
    """
    if not path.exists():
        return
    try:
        document = json.loads(_read_bytes(path).decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise BenchmarkError(
            f"{path}: exists and is not a confirmation file (not JSON: {exc})"
        ) from exc
    if not isinstance(document, dict):
        raise BenchmarkError(
            f"{path}: exists and is not a confirmation file (not a JSON object but a "
            f"{type(document).__name__})"
        )
    runs = document.get("runs")
    recorded = runs.get("box") if isinstance(runs, dict) else None
    if not isinstance(recorded, dict):
        raise BenchmarkError(f"{path}: exists and is not a confirmation file (no runs.box mapping)")
    differing = [name for name, value in expected.items() if recorded.get(name) != value]
    if differing:
        raise BenchmarkError(
            f"{path} already holds a confirmation whose run was planned with another "
            f"{', '.join(differing)} (a rebuild, changed tree files or a reducer edit); a written "
            "confirmation is never replaced, so move it aside to confirm again; nothing was run"
        )


def confirm_command(
    spec_path: Path,
    repo_root: Path,
    benchmark_file: Path,
    first_file: int,
    last_file: int,
    *,
    timeout_s: float = RUN_TIMEOUT_S,
    report: Callable[[str], None] = print,
) -> int:
    """Run ``confirm`` (see the module docstring): the benchmark's best point re-run on another
    box and compared, column by column, with its run on the spec's box.

    Returns:
        0 when the confirmation run is verified and reduced and ``confirm-<h>.json`` is written
        (or already holds this comparison).

    Raises:
        CalibrationSpecError, MetadataError, ExtensionError: If the spec is refused, or the box
            is not within the simulation's files.
        BenchmarkError: If the store does not exist, the benchmark file is refused
            (:func:`read_benchmark_best`), the box is the spec's own, the spec's design mapping
            no longer gives the recorded point, or the spec now plans another key for the point
            on its own box than the benchmark's best (a rebuild, changed tree files or template
            since the benchmark), or ``confirm-<h>.json`` already holds a confirmation whose run
            was planned with another executable, inputs or reducer set (all before any set is
            stored).
        TrainingError: If the benchmark's best run is not stored, not verified or has no
            reduction under the spec's reducer set (before any set is stored).
        StoreLockedError: If the store is locked before the set is stored.
        StoreError: If ``timeout_s`` is not positive (a usage mistake, checked first, before
            anything is stored), the executable is missing or an input of either box cannot be
            read, or the run command stops on a changed input (``PlannedKeysChanged`` among
            them).
        BenchmarkStopped: If, after the set is stored, the store is locked between the steps or
            the run command refuses the set, the run fails, has no reduction or cannot be read or
            compared (a column transform's refusal among them), or ``confirm-<h>.json`` already
            holds a comparison of other content (exit 2).
        BenchmarkInterrupted: If SIGINT or SIGTERM halted the run.
    """
    check_run_arguments(1, timeout_s, None)  # the run's own check, before anything is stored
    spec = load_calibration_spec(Path(spec_path), Path(repo_root))
    store = spec.store
    if not store.is_dir():
        raise BenchmarkError(f"{store}: the spec's run store does not exist")
    box_spec = with_box(spec, first_file, last_file)
    if (box_spec.box.first_file, box_spec.box.last_file) == (
        spec.box.first_file,
        spec.box.last_file,
    ):
        raise BenchmarkError(
            f"--box {first_file},{last_file} is the spec's own box: the benchmark's run already "
            "is that run"
        )
    best = read_benchmark_best(Path(benchmark_file), spec)
    check_region_substeps(spec, best.substeps, str(best.path))
    hash12 = confirm_hash(best.sha256, box_spec.box.first_file, box_spec.box.last_file)
    set_name = confirm_set_name(hash12)
    path = best.directory / f"{CONFIRM_JSON_PREFIX}{hash12}.json"
    design = confirm_design(box_spec, best, set_name)
    statistics = [statistic.name for statistic in spec.statistics]
    with StoreLock(store):
        inputs = prepare_inputs(spec, store / INPUTS_HASH_CACHE)
        spec_identity = reducer_set_identity(spec, inputs.helpers)
        [planned] = plan_runs(
            spec, inputs.template, design, inputs.executable_sha256, inputs.inputs_sha256
        )
        if planned.key != best.key:
            raise BenchmarkError(
                f"{best.path}: the best run {best.key} is not the run the spec plans for its point "
                f"on its own box now ({planned.key}): Mimic was rebuilt, or the tree files or the "
                "template changed, since the benchmark"
            )
        spec_columns = run_columns(
            spec, store, best.key, statistics, reducer_identity=spec_identity
        )
        box_inputs = prepare_inputs(box_spec, store / INPUTS_HASH_CACHE)
        expected = {
            "executable_sha256": box_inputs.executable_sha256,
            "inputs_sha256": box_inputs.inputs_sha256,
            "reducer_set_identity": reducer_set_identity(box_spec, box_inputs.helpers),
        }
        _refuse_other_confirmation(path, expected)
    report(
        f"confirm the best run {best.key} of {best.path} (SHA-256 {best.sha256[:12]}) on tree "
        f"files {box_spec.box.first_file}-{box_spec.box.last_file} (the spec's box "
        f"{spec.box.first_file}-{spec.box.last_file}), SubSteps {best.substeps}: set {set_name}"
    )
    provenance = {
        "source": str(best.path),
        "sha256": best.sha256,
        "best_key": best.key,
        "box": [box_spec.box.first_file, box_spec.box.last_file],
        "substeps": best.substeps,
        "inert_seed": CONFIRM_INERT_SEED,
    }
    store_proposed_set(box_spec, set_name, design, provenance, report)
    try:
        outcome = run_set(
            box_spec,
            set_name,
            workers=1,
            timeout_s=timeout_s,
            retry_failed=True,
            expected_planned_with=expected,
            report=report,
        )
    except ValueError as exc:  # a store locked between the steps, or another refusal
        raise BenchmarkStopped(
            f"confirm: set {set_name} is stored but its run was refused: {type(exc).__name__}: "
            f"{exc}"
        ) from exc
    if outcome.interrupted:
        raise BenchmarkInterrupted(f"confirm: interrupted at set {set_name}")
    [(_, key)] = outcome.rows
    if outcome.status != EXIT_OK:
        why = "; ".join(outcome.errors) or (outcome.keys[key].reason or "failed")
        raise BenchmarkStopped(f"confirm: the run {key} of set {set_name} failed: {why}")
    try:
        with StoreLock(store):
            box_columns = run_columns(
                box_spec,
                store,
                key,
                statistics,
                reducer_identity=expected["reducer_set_identity"],
            )
    except (StoreLockedError, TrainingError, ExtensionError) as exc:
        raise BenchmarkStopped(f"confirm: the run {key} cannot be read: {exc}") from exc
    try:
        document = _confirmation(
            spec,
            box_spec,
            best,
            set_name,
            spec_columns,
            box_columns,
            key,
            expected,
            inputs,
            spec_identity,
        )
        data = (json.dumps(document, indent=2, allow_nan=False) + "\n").encode("utf-8")
    except ValueError as exc:  # after the run: never a refused input (exit 2)
        raise BenchmarkStopped(
            f"confirm: the run {key} is stored but its comparison failed: "
            f"{type(exc).__name__}: {exc}"
        ) from exc
    try:
        with StoreLock(store):
            if path.exists():
                differing = _differences(_read_bytes(path), document, CONFIRM_PATH_FIELDS)
                if differing:
                    raise BenchmarkStopped(
                        f"{path} already holds a confirmation of other content (it differs in "
                        f"{', '.join(differing)}); a written confirmation is never replaced, so "
                        "move it aside to keep both (the run is stored and is reused)"
                    )
                written = False
            else:
                _write_atomic(path, data)
                written = True
    except (StoreLockedError, BenchmarkError) as exc:
        raise BenchmarkStopped(f"confirm: {path} not written: {exc}") from exc
    _report_confirm(report, document, path, written)
    return EXIT_OK


def _report_confirm(report, document: Mapping[str, Any], path: Path, written: bool) -> None:
    """Print the confirmation's outcome."""
    runs = document["runs"]
    report(
        f"run {runs['box']['key']} on tree files {document['box']['first_file']}-"
        f"{document['box']['last_file']} beside {runs['spec_box']['key']} on "
        f"{document['spec_box']['first_file']}-{document['spec_box']['last_file']}"
    )
    for entry in document["statistics"]:
        largest = entry["largest_abs_difference_sigma"]
        text = "none" if largest is None else f"{largest:.4g} sigma ({entry['largest_column']})"
        report(
            f"  {entry['statistic']}: {entry['compared']} of {entry['columns']} columns compared, "
            f"largest |difference| {text}"
        )
    report(f"{'wrote' if written else 'unchanged (already written)'} {path}")
