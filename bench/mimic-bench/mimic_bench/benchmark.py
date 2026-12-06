"""The benchmark: three searches on the real model over the unit cube, the held-back check of a
run, and the confirmation of the best point on another box.

Every evaluation is a stored Mimic run. A search (:mod:`mimic_bench.search`) is a particle swarm
(:mod:`mimic_bench.swarm`) in the unit coordinates of the searched parameters, over the whole unit
cube (the region's bounding box is recorded for information, not a limit), followed by trust-region
regression polishes (:mod:`mimic_bench.polish`) of several of its own points. Each batch a search
asks for becomes a proposed design set; the three searches' batches are stored and run together, one
round at a time, through the run store (:func:`mimic_bench.store.run_round`), and each run is
scored on its stored reduction.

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

A search (:func:`run_searches`, one :class:`mimic_bench.search.Search` per seed). Searched dimension
D. **Its swarm phase**: ``size`` particles (default :func:`default_size`, ``ceil(10 + 2 sqrt(D))``,
18 for D = 13) and ``generations`` batches (default :data:`DEFAULT_GENERATIONS`, the start batch
counted as the first, so ``size x generations`` evaluations). The seed's
:class:`numpy.random.SeedSequence` spawns four streams (:func:`mimic_bench.search.seed_streams`):
the starts (``size`` distinct draws of the posterior's stored draws, their searched coordinates
only, since the chain's last column, the inert coordinate, is not a run-file parameter, clipped to
the unit cube), the swarm's own draws, one inert-coordinate seed per generation (the
generation's 32-bit state word; :func:`mimic_bench.design.proposed_design`), and a fourth stream
spawned once more per polish start, whose words are that start's polish batches' inert seeds. The
first three are the streams a swarm without polishes drew. The swarm's starting velocities follow
the particle start rule (:func:`mimic_bench.swarm.start_velocities`, version
:data:`mimic_bench.swarm.START_RULE_VERSION`): half the distance from each start to another
particle's start, so the first move is bounded by the spread of the posterior-drawn starts (a few
percent of the box) rather than by the box's width. **Its polishes**: ``starts`` (``k``, default
:data:`mimic_bench.search.DEFAULT_STARTS`) starts are taken from the search's own swarm-phase
evaluations by the polish start rule (:func:`mimic_bench.search.choose_polish_starts`, version
:data:`mimic_bench.search.POLISH_START_RULE_VERSION`): lowest score first, each at least
``start_separation`` gate units (the agreement's metric: the largest ``|delta u| / max(w68,
0.05)`` over the parameters classified constrained, all of them when none is, ``w68`` the
posterior's 68% interval width as a fraction of the searched range) and 0.05 in unit coordinates
from every start already taken, a shortfall recorded. Each start is polished by
:class:`mimic_bench.polish.TrustRegionPolish` on the fit's weighted standardised residuals,
``sqrt(w_s) (y_k - z_k) / sqrt(sigma_obs_k^2 + sigma_disc_s^2 + V_k)`` over the masked columns,
read from :func:`score` itself (:func:`weighted_residuals`), so their sum of squares is the score
and a column without a value makes the point ``+inf``; its caps are ``polish_max_iterations``
iterations (default 40, at most :data:`MAX_POLISH_ITERATIONS`) and ``polish_max_runs`` runs of its
own (default 240), both checked at the end of an iteration. A polish's model is fitted on its own
evaluations only, and a search decides nothing from another search's runs, starts or results: a
stored run is used only as the cached value of a run the search itself asked for. **Its best** is
the lowest score of all its own evaluations (swarm and polishes), the earliest in canonical order
on a tie, recorded with where it came from (``swarm`` or ``start <j>``); the agreement (not its
null control) and every reported score use it. Every row runs at the region's SubSteps value (the
drawn SubSteps coordinate is that integer's ``u_SubSteps`` when the spec varies SubSteps). A box
edge maps to a log-scale parameter's range end within one ULP, as the Sobol design's mapping does;
nothing bench-side clamps it.

**The cost per point.** Every swarm point is one run (reused when its key is stored). A polish
re-reads its start first, a run its search already holds, so no new run; then each iteration asks
for at most two batches: one repair batch, when its fit set is not poised, of at most ``2 D``
points, and one ladder of at most four trial points. A point equal to one of its search's swarm
points is that run again and is not counted toward the runs cap; every other point is counted
once. A polish therefore makes at most ``polish_max_runs - 1 + 2 D + 4`` runs (269 for D = 13 at
the default cap), at most ``1 + 2 x polish_max_iterations`` batches, and a search at most ``size x
generations`` plus ``k`` times that.

**Rounds.** The three searches advance in lockstep (:data:`LOCKSTEP`): generation ``g`` of every
search is one round, then each round holds the next batch of every polish not yet stopped, search
by search in seed order and, within a search, start by start. Each round is one call of
:func:`~mimic_bench.store.run_round`, which, under one store lock, checks every set (a stored set
of the same name with other points refuses the whole round, nothing written), stores them,
writes the manifest once and runs each distinct key once in canonical order (search, then
generation or start, batch, row), in one pool of ``workers``. The runs' columns are then read
holding the lock and scored with it released, and each search is told its batches' scores and
residuals. The searches' batches, and so ``benchmark.json``, do not depend on the schedule: run one
search after another (:data:`ONE_AFTER_ANOTHER`) and every set, run and byte is the same, since a
search reads only its own runs and a run's value is its key's.

**Set names.** Generation ``NN`` of seed ``s`` (01 the start batch) is the proposed set
``sw-<g>-s<s>-gNN`` and start ``j``'s polish batch ``NN`` (01 the start's re-read) is
``sw-<p>-s<s>-k<j>-pNN``. ``<g>`` (:func:`swarm_hash`) is the first 12 hex digits of the SHA-256
of the canonical JSON of the fit-definition identity, the region and posterior files' SHA-256 and
the swarm's own settings (size, generations, bounds and the particle start rule's version);
``<p>`` (:func:`polish_hash`) covers ``<g>``, the polish's method, version and constants, the
polish start rule's version, separation and floors, the width threshold (which sets the
constrained parameters) and the posterior's SHA-256. ``<p>`` leaves out ``k`` and the polish's
caps: start ``j``'s batches depend on neither (the first ``j`` starts are the same for every larger
``k``, and a cap decides only where a polish stops, at the end of an iteration), so a benchmark of
another ``k`` or caps reuses the sets and runs they share. A batch with nothing new (every point a
duplicate of the polish's own earlier evaluations) is never asked for, stores no set, and its
number is not used. ``NN`` stays within two digits (99 generations at most; at most ``1 + 2 x 49``
polish batches). A set is stored once and never overwritten (storing equal points again writes
nothing). Its provenance holds the region and posterior files with their SHA-256, the swarm's
settings, the seed, the batch (its generation, or its start, polish batch, iteration and role) and
its inert seed, never ``k`` or the caps.

Runs are reused when their keys are stored, a failed one included (the PM's plan decision D2): a
key whose latest attempt failed (``unverified``, or ``failed`` for the reducer set) is reused as a
failure with its stored reason and never re-run (``reuse_failures``), so a rerun reproduces the
searches, their sets and ``benchmark.json`` exactly. Retrying failed runs is a new benchmark (new
``--seeds``): re-running a search's key outside the benchmark (``run --set`` on one of its sets)
changes a stored outcome, so every later rerun of that benchmark would compute another next batch
and stop. A run that fails, or has no reduction, scores ``+inf``, is listed with its key and
reason (the store's record of its latest attempt), and its search continues. Every round must plan
its keys with the executable, the inputs and the reducer set the benchmark started with (recorded
in ``benchmark.json`` as ``run_keys_from``, beside the scoring code's SHA-256); ``run_round``
checks this right after hashing its inputs, before any set is stored or key run, so a rebuild,
changed tree files or a reducer edit between rounds stops the benchmark, naming what changed,
without spending a round of runs or mixing builds. Any change to ``run_keys_from`` (a rebuild,
changed trees, a reducer edit, an edited column transform) gives the benchmark a new directory but
not new set names (the set hashes do not cover it). After a rebuild or changed trees the same seeds
reuse the stored sets and stop where a batch diverges, so such a benchmark needs new ``--seeds``. A
reducer edit or a change to the scoring code (an edited column transform, or the training code)
also makes the region stale: its reducer set is not the spec's, or its emulator's recorded training
identity (which hashes the transforms' and the training code) is not the one its training sets give
under the current code, and the benchmark refuses it before any run. The remedy is to refit the
emulator (``emulate``) and recompute the region with its posterior (``region --posterior``); new
``--seeds`` alone would reuse the stale region. The run-time inputs (``simulation_info.yaml`` and
the model's data files) read before the emulator check are held across every round too: an edit
after that check, or between rounds, stops the benchmark before the round runs anything under the
new file, and its remedy is to restore the file or use a new store, not new ``--seeds``.

A round that cannot go on stops the benchmark (:class:`BenchmarkStopped`, exit 2, naming the seed,
the generation or the start and polish batch, and why; ``benchmark.json`` not written; the sets
and runs of earlier rounds remain and are reused): a refusal of the store or a reader (a store
locked by another command between rounds; a stored set that differs from the one recomputed now,
because the searches' inputs or an earlier batch's stored run outcomes changed since it was stored,
or, at the first generation, the design mapping or the stored file changed; the message says to use
new ``--seeds``; the whole round is then refused, nothing of it stored), a fatal error of the run
(an input changed during it, a commit or version mismatch), or a round whose run keys would be
planned with another executable, inputs or reducer set (refused before any of its runs). A stop
that is not one set's names the round's first set. SIGINT (Ctrl-C) at any step, and SIGTERM during
a round, interrupt the benchmark (exit 2, :class:`BenchmarkInterrupted`); SIGTERM outside a round
is not handled (the process ends by the signal's default action). An interruption after
``benchmark.json`` is written says so. A refusal before any set is stored is a refused input
(:class:`BenchmarkError`, exit 1) whose message carries the same seed, batch and reason (a
differing stored set at the first generation, say); a :class:`~mimic_bench.store_files.StoreError`
before any set is stored (a missing executable, unreadable inputs) exits 2, as for ``run``.

Agreement (:func:`agreement`, D4 item 6(e)): the best scores of the searches agree when their
spread (largest minus smallest) is at most ``score_margin + score_fraction x`` the lowest (2 and
0.05 by default); each parameter passed as constrained agrees when the spread of the searches' best
values, in its scale coordinate (log10 of the value for a ``log`` parameter), is at most the width
of its posterior's 68% central interval in the same coordinate. Every value is reported beside its
comparison, and the thresholds are passed in.

Null control (:func:`mimic_bench.agreement.null_agreement`): the same rule applied to each search's
start-batch best. An agreeing gate is vacuous when the null also agrees or no parameter is
constrained. ``benchmark.json`` records the null, the vacuous flag, a ``verdict`` and the
posterior's convergence (recorded, never enforced); the exit status is 0 for every verdict.

The command (:func:`benchmark_command`, ``mimic-bench.py benchmark --spec S --fit F --emulator ID
--region DIR [--seeds A,B,C] [--size N] [--generations N] [--starts 3] [--start-separation 1]
[--polish-max-iterations 40] [--polish-max-runs 240] [--workers N] [--score-margin 2]
[--score-fraction 0.05] [--width-threshold 0.70] [--r-threshold 0.5]``) refuses (exit 1)
``--starts`` below 1, a ``--start-separation`` that is not a positive number,
``--polish-max-iterations`` outside [1, :data:`MAX_POLISH_ITERATIONS`] and ``--polish-max-runs``
below 1, and, before any run, a region directory without ``region.json``, ``posterior.json`` and
``posterior-draws.npz`` (``region --posterior`` writes them), a region of another fit definition or
emulator, a posterior of another format version than :data:`mimic_bench.posterior.FORMAT_VERSION`
(refit the emulator and compute a new region with ``--posterior``) or whose recorded region or draws
file is not the one on disk, a region recorded for another spec file (its SHA-256) or another
reducer-set identity than the spec now gives, a region SubSteps value the spec's rows cannot carry,
an emulator that is not stored and verified, and a stale emulator: one whose recorded training
identity is not the one its recorded training sets give now under the current code
(:func:`mimic_bench.region.emulator_training`, the check a region applies when it is computed: a
changed run, reduction, column transform or training code), the identity and both values named (the
region's fit-definition identity is checked against the current one, which hashes the fit code,
too). It runs three searches in lockstep rounds, chooses the best of all (the lowest score; the
earlier search on a tie), labels it by the consistency rule, breaks its score down over the fit's
statistics, and judges agreement over the parameters :func:`mimic_bench.posterior.classify` flags
constrained (degenerate or not), from the summary ``posterior.json`` records over the whole retained
chain, with the thresholds given, over the searched parameters only (:func:`posterior_classes`); the
stored draws, which may be thinned, give the swarms' start points only. It writes
``<store>/benchmarks/<fit id>-<settings hash>/benchmark.json`` holding the store lock, the settings
hash the first 12 hex digits of the SHA-256 of the canonical JSON of the region and posterior files'
SHA-256, the emulator, the seeds, size, generations, the particle start rule's version, the search's
settings (the domain, ``unit_cube``, the polish start rule's version, ``k``, separation, floors
and metric version), the polish's (method, version, constants and caps) and the thresholds, and
what fixes its runs and scores (``run_keys_from``): the executable's SHA-256, ``inputs_sha256`` (the
tree files and scale factors), the reducer-set identity and the scoring code's SHA-256
(:func:`settings_hash`), so another ``k``, a rebuilt Mimic, changed trees, a reducer edit or an
edited column transform write a new directory rather than replacing a ``benchmark.json`` of other
searches, runs or scores; a rebuild or changed trees then need new ``--seeds``, and a reducer edit
or an edited column transform a refitted emulator and a recomputed region (see above). Each input
file (the spec, fit-definition, region, posterior and draws files) is recorded beside its SHA-256 by
one canonical spelling (:func:`canonical_spelling`: resolved, each component as its parent directory
lists it, relative to the store when inside it), so a rerun naming the same files through other
spellings writes the same bytes. ``benchmarks/`` is outside the store's manifest (which covers
``runs/`` and ``designs/``): the file records the SHA-256 of the spec, fit-definition, region,
posterior and draws files. Its content is deterministic in its inputs (no wall time, no worker
count, no round count, no per-invocation outcome), so a rerun leaves it as it is (unchanged) and a
SHA-256 citing it stays valid; a rerun whose content differs stops after its searches
(:class:`BenchmarkStopped`, exit 2) and a written file is never replaced. It holds, in layout
:data:`BENCHMARK_FORMAT_VERSION`, the best run's key, unit coordinates and parameter values (the
held-back comparison is the ``check`` command's) with its seed, phase, generation (null for a polish
point), start, batch and role; every identity, setting and seed; and per search its swarm's sets and
inert seeds, its polish starts (with any shortfall), each polish's record (its sets, inert seeds,
batches, evaluations, runs counted toward the cap, final radius, best, every iteration's record and
the stop record: the reason, the radius, the predicted decrease at the top rung, the last three
realised decreases, the poised flag, the valued fit size, the held parameters and the projected
gradient), its best and where it came from, its failures and its history, in canonical order (the
swarm by generation and row, then each start by batch and row; ``failed_runs`` in the same order,
search by search). Its readers (``check``, ``confirm`` and ``report``) accept exactly layout
:data:`BENCHMARK_FORMAT_VERSION`. It exits 0 when every run succeeded and 2, its output still
written, when any run failed; 2, ``benchmark.json`` not written, when a round stops or is
interrupted or a ``benchmark.json`` of other content is already there.

The held-back check (:func:`check`, D4 item 7). A check definition
(:func:`mimic_bench.fit_definition.load_check_definition`) holds held-back statistics only and is
never an objective: :func:`score`, :func:`consistency` and :func:`run_searches` refuse one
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
verified and reduced, or its latest attempt records run-time inputs other than the current ones,
:func:`~mimic_bench.store_inputs.changed_run_inputs`) and the declared box's inputs are hashed; a
``confirm-<h>.json`` already written for a run planned with another executable, inputs or reducer
set, or one that is not a confirmation file (not JSON, not a JSON object, or without a ``runs.box``
mapping), is refused then (exit 1, nothing run), not after the run. ``--timeout-s`` is checked as
the run command checks it (positive; exit 2, a usage mistake) before anything else. The set is
stored (:func:`~mimic_bench.store_designs.store_proposed_set`) and run through the store
(:func:`~mimic_bench.store.run_round` on the box-overridden spec, checked to plan its key with the
executable, inputs and reducer set hashed before), the store lock taken to store it, released, and
taken again to run it (safe, since a stored proposed set is immutable and the run re-resolves it
through the digest-checking resolver); a stored run is reused, and a key whose latest attempt failed
is run again as a new attempt (``retry_failed``: the ``run`` command cannot retry it, since its spec
has the spec's own box), so a rerun after a failure retries the run. Every column of every statistic
of the two runs is then compared (:func:`compare_runs`, :data:`CONFIRM_NOTE`): each value under the
zero-count rule and the difference ``(y_box - y_spec_box) / sqrt(max(V_spec_box, V_box))`` in units
of the larger noise sigma. The comparison is written to ``<store>/benchmarks/<benchmark
directory>/confirm-<h>.json`` (the PM's plan decision D3, the ``<h>`` of the set's name) holding the
spec and benchmark files with their SHA-256, the two boxes, both runs' keys, reducer-set identities,
executable and inputs, the scoring code's SHA-256 and every column; it is never replaced: a rerun
whose content equals it but for the paths (:data:`CONFIRM_PATH_FIELDS`) writes nothing, and other
content stops the command (exit 2, the run already made). It exits 0 when the file is written or
unchanged; 2 when the run fails, has no reduction or cannot be read or compared, the store is locked
between the steps or the run command refuses the set after it is stored, an input changes, or the
run is interrupted (the set and run stored remain and are reused).

``benchmark`` states the emulator's validation and gates it before any set is stored
(:func:`mimic_bench.validation.emulator_gate`, read when the command starts, not taken from the
region): a fit that declares a validation criterion refuses an emulator with no passing record
under it or any failed one unless ``--allow-unvalidated``, and ``benchmark.json`` records the
result under ``validation``.

Usage:
    status = benchmark_command(spec_path, repo_root, fit_path, emulator_id, region_dir)
    status = check_command(spec_path, repo_root, check_path, run_key=key)
    status = confirm_command(spec_path, repo_root, benchmark_file, 0, 511)
"""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

import numpy as np
import scipy
from mimic_bench.agreement import Agreement, agreement, null_agreement
from mimic_bench.benchmark_base import (
    AGREEMENT_LEVEL,
    BENCHMARK_FORMAT_VERSION,
    BENCHMARK_JSON,
    DEFAULT_GENERATIONS,
    DEFAULT_POLISH_MAX_ITERATIONS,
    DEFAULT_POLISH_MAX_RUNS,
    DEFAULT_R_THRESHOLD,
    DEFAULT_SCORE_FRACTION,
    DEFAULT_SCORE_MARGIN,
    DEFAULT_SEEDS,
    DEFAULT_WIDTH_THRESHOLD,
    LOCKSTEP,
    MANIFEST_NOTE,
    POLISH,
    SCORE_NOTE,
    BenchmarkError,
    BenchmarkInterrupted,
    BenchmarkStopped,
    benchmark_directory,
    default_size,
    differences,
    file_sha256,
    posterior_classes,
    read_bytes,
)
from mimic_bench.calibration_spec import CalibrationSpec, load_calibration_spec
from mimic_bench.component_contracts import canonical_json
from mimic_bench.extensions import UnlistableDirectoryError, listed_spelling
from mimic_bench.fit_definition import (
    ONE_SIDED_NOTE,
    TWO_SIDED,
    FitDefinition,
    load_fit_definition,
)
from mimic_bench.multi_emulator import load_emulator
from mimic_bench.posterior import (
    CONSTRAINED_LEVEL,
    POSTERIOR_JSON,
    POSTERIOR_NPZ,
    ParameterClass,
    PosteriorRecord,
    read_posterior,
)
from mimic_bench.region import (
    REGION_JSON,
    RegionError,
    RegionRecord,
    emulator_training,
    read_region_directory,
)
from mimic_bench.scoring import (
    Consistency,
    Score,
    consistency,
    score,
    scoring_code_sha256,
)
from mimic_bench.search import DEFAULT_SEPARATION, DEFAULT_STARTS
from mimic_bench.searches import (
    SwarmPoint,
    SwarmRun,
    check_region_substeps,
    check_search_settings,
    check_swarm_settings,
    faces_of,
    planned_keys,
    polish_settings,
    run_searches,
    search_settings,
)
from mimic_bench.sensitivity import SensitivityError
from mimic_bench.store import KEY_FAILED, KEY_REUSED, KEY_VERIFIED, RUN_TIMEOUT_S
from mimic_bench.store_files import StoreError, StoreLock, _write_atomic
from mimic_bench.store_inputs import run_time_inputs
from mimic_bench.swarm import START_RULE_VERSION
from mimic_bench.training import run_columns
from mimic_bench.validation import emulator_gate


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
            missing (checked first, naming them); if the region is refused by
            :func:`mimic_bench.region.read_region_directory` (another fit definition, emulator,
            spec file or reducer-set identity, other searched parameters, SubSteps that is not a
            positive integer, or a bounding box that is not usable) or its SubSteps value is not
            one the spec's range and rows carry (:func:`check_region_substeps`); or if the
            posterior is refused by :func:`mimic_bench.posterior.read_posterior` (another format
            version, checked before any other of its fields, or another region, fit definition,
            searched parameters or inert coordinate, summary rows that are not the searched
            parameters then the inert coordinate, or draws that are not the file it records or
            not unit points of the searched parameters and the inert coordinate), or its levels
            lack 0.68 or 0.90, the intervals the benchmark reads.
    """
    directory = Path(directory)
    files = (REGION_JSON, POSTERIOR_JSON, POSTERIOR_NPZ)
    absent = [name for name in files if not (directory / name).is_file()]
    if absent:
        raise BenchmarkError(
            f"{directory}: no {', '.join(absent)}; a benchmark starts from a region directory "
            "with the posterior `region --posterior` writes beside region.json"
        )
    region = read_region_directory(
        directory,
        spec,
        fit,
        emulator=emulator_id,
        reducer_identity=reducer_identity,
        error=BenchmarkError,
    )
    where = str(region.path)
    if spec.substeps is not None and spec.substeps.range is not None:
        low, high = spec.substeps.range
        if not low <= region.substeps <= high:
            raise BenchmarkError(
                f"{where}: SubSteps {region.substeps} is outside the spec's range [{low}, {high}]"
            )
    check_region_substeps(spec, region.substeps, where)
    posterior = read_posterior(
        directory, region, spec, fit, reducer_identity=reducer_identity, error=BenchmarkError
    )
    for level in (AGREEMENT_LEVEL, CONSTRAINED_LEVEL):
        if not any(math.isclose(v, level, abs_tol=1e-12) for v in posterior.levels):
            raise BenchmarkError(
                f"{posterior.path}: levels {list(posterior.levels)} lack {level:g} (the benchmark "
                "reads the 68% and 90% intervals)"
            )
    return region, posterior


def settings_hash(
    region_sha256: str,
    posterior_sha256: str,
    emulator: str,
    seeds: Sequence[int],
    size: int,
    generations: int,
    thresholds: Mapping[str, float],
    keys: Mapping[str, str],
    search: Mapping[str, Any],
    polish: Mapping[str, Any],
) -> str:
    """The first 12 hex digits of the SHA-256 of the canonical JSON of the benchmark's settings
    (among them the particle start rule's version, :data:`mimic_bench.swarm.START_RULE_VERSION`,
    the search's settings, ``k`` included (:func:`search_settings`), and the polish's, its caps
    included (:func:`polish_settings`), so benchmarks of other search or polish settings never
    share a directory) and of what fixes its runs and scores (``keys``, ``run_keys_from`` in
    ``benchmark.json``: the executable's SHA-256, ``inputs_sha256``, the reducer-set identity and
    the scoring code's SHA-256), so a rebuilt Mimic, changed tree files, a reducer edit or an edited
    column transform give a new directory rather than replacing a ``benchmark.json``. The set
    hashes, and so the set names, do not cover ``keys``: after a rebuild or changed trees the same
    seeds would reuse the stored sets and stop where a batch diverges, so such a benchmark needs new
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
        "start_rule": START_RULE_VERSION,
        "search": dict(search),
        "polish": dict(polish),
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
    """Three distinct search seeds, each in [0, :data:`SEED_MAX`].

    Raises:
        BenchmarkError: As described.
    """
    seeds = tuple(seeds)
    if len(seeds) != 3 or len(set(seeds)) != 3:
        raise BenchmarkError(f"--seeds must be three distinct seeds, found {list(seeds)}")
    for seed in seeds:
        check_swarm_settings(seed, 1, 1)
    return seeds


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


def benchmark_verdict(
    agreed: Agreement, null: Agreement, constrained: Sequence[str], label: str | None
) -> dict[str, Any]:
    """The ``verdict`` of ``benchmark.json``: whether the searches agree and what differs, and
    whether an agreeing gate is vacuous because no parameter is constrained (only the scores are
    judged) or the null control agrees (the start batches already agree); ``label`` is the best
    run's, or None when no run has a score. A gate that does not agree is never vacuous."""
    reason = None
    if agreed.agree and not constrained:
        reason = "no parameter constrained"
    elif agreed.agree and null.agree:
        reason = "null control agrees"
    return {
        "searches": "agree" if agreed.agree else "disagree",
        "differ": ([] if agreed.scores_agree else ["scores"])
        + [entry.name for entry in agreed.parameters if not entry.agree],
        "vacuous": reason is not None,
        "vacuous_reason": reason,
        "best": label,
    }


def verdict_line(verdict: Mapping[str, Any]) -> str:
    """The printed ``benchmark verdict:`` line for a ``verdict``."""
    differing = f" in {', '.join(verdict['differ'])}" if verdict["differ"] else ""
    vacuous = f"; vacuous: {verdict['vacuous_reason']}" if verdict["vacuous"] else ""
    label = f"best run: {verdict['best']}" if verdict["best"] else "no run has a score"
    return f"benchmark verdict: searches {verdict['searches']}{differing}{vacuous}; {label}"


def benchmark_document(
    spec: CalibrationSpec,
    fit: FitDefinition,
    emulator: str,
    validation: Mapping[str, Any],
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
    null: Agreement,
) -> dict[str, Any]:
    """``benchmark.json``'s content (deterministic in its inputs; see the module docstring): each
    input file by its :func:`canonical_spelling` beside its SHA-256; ``validation`` is the emulator
    gate's result (:func:`mimic_bench.validation.emulator_gate`); ``null`` the agreement of the
    searches' start-batch bests (:func:`mimic_bench.agreement.null_agreement`)."""
    names = region.names
    convergence = posterior.document["convergence"]
    failed = [point for swarm in swarms for point in swarm.failed]
    constrained = [entry.name for entry in classes if entry.constrained]
    verdict = benchmark_verdict(
        agreed, null, constrained, None if best_consistency is None else best_consistency.label
    )

    def spelled(path: Path) -> str:
        return canonical_spelling(path, spec.store)

    return {
        "format_version": BENCHMARK_FORMAT_VERSION,
        "spec": {"source": spelled(spec.source), "sha256": file_sha256(spec.source)},
        "reducer_set_identity": reducer_identity,
        "fit_definition": {
            "name": fit.name,
            "source": spelled(fit.source),
            "sha256": file_sha256(fit.source),
            "identity": fit.identity,
            "implausibility_cut": float(fit.implausibility_cut),
        },
        "emulator": emulator,
        "validation": dict(validation),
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
            "convergence": {
                "converged": convergence["converged"],
                "draws_short": convergence["draws_short"],
                "shortfall": [
                    {"name": entry["name"], "kinds": entry.get("kinds")}
                    for entry in convergence["shortfall"]
                ],
            },
        },
        "settings": dict(settings),
        "substeps": region.substeps,
        "searched": list(names),
        "libraries": {"numpy": np.__version__, "scipy": scipy.__version__},
        "score_rule": (
            f"{SCORE_NOTE}. {ONE_SIDED_NOTE}"
            if any(statistic.sense != TWO_SIDED for statistic in fit.statistics)
            else SCORE_NOTE
        ),
        "best": {
            "seed": next(s.seed for s in swarms if s.best is best),
            **best.as_json(names),
            "score_breakdown": None if best_score is None else best_score.as_json(),
            "consistency": None if best_consistency is None else best_consistency.as_json(),
            "label": None if best_consistency is None else best_consistency.label,
            "on_face": faces_of(best.unit, names),
        },
        "classification": [entry.as_json() for entry in classes],
        "constrained": constrained,
        "agreement": {**agreed.as_json(), "null": null.as_json(), "vacuous": verdict["vacuous"]},
        "verdict": verdict,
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
    starts: int = DEFAULT_STARTS,
    start_separation: float = DEFAULT_SEPARATION,
    polish_max_iterations: int = DEFAULT_POLISH_MAX_ITERATIONS,
    polish_max_runs: int = DEFAULT_POLISH_MAX_RUNS,
    workers: int = 8,
    timeout_s: float = RUN_TIMEOUT_S,
    score_margin: float = DEFAULT_SCORE_MARGIN,
    score_fraction: float = DEFAULT_SCORE_FRACTION,
    width_threshold: float = DEFAULT_WIDTH_THRESHOLD,
    r_threshold: float = DEFAULT_R_THRESHOLD,
    schedule: str = LOCKSTEP,
    allow_unvalidated: bool = False,
    report: Callable[[str], None] = print,
) -> int:
    """Run ``benchmark`` (see the module docstring): three searches in lockstep rounds, each a
    swarm followed by the polishes of ``starts`` of its points, the best of all with its label,
    score breakdown and agreement, written to ``benchmark.json``.

    ``schedule`` groups the searches' batches into rounds (:func:`run_searches`); the file is the
    same either way, so it is not a setting of the benchmark and is not recorded.

    Returns:
        0 when every run succeeded; 2, ``benchmark.json`` still written, when any run failed or had
        no reduction.

    Raises:
        CalibrationSpecError, MetadataError, ExtensionError: If the spec is refused.
        FitDefinitionError: If the fit definition is refused.
        BenchmarkError: If a setting, the region directory or its files are refused, or the
            region's emulator is stale under the current code (:func:`check_emulator_current`;
            all before any run).
        EmulatorError: If the emulator is unknown or fails verification.
        ValidationError: If the fit declares a validation criterion and the emulator has no
            passing record or a failed one under it, and ``allow_unvalidated`` is not given, or a
            record is refused (before any run).
        PosteriorError: If the posterior's levels lack the 68% or 90% interval.
        StoreLockedError: If the store is locked before any set is stored.
        BenchmarkStopped: If a round stops after a set is stored, or a step after the searches is
            refused (exit 2; ``benchmark.json`` is not written).
        BenchmarkInterrupted: If SIGINT or SIGTERM halted a run (``benchmark.json`` is not
            written; the sets and runs stored remain and are reused).
    """
    seeds = check_seeds(seeds)
    check_swarm_settings(0, 1 if size is None else size, generations)
    check_search_settings(starts, start_separation, polish_max_iterations, polish_max_runs)
    thresholds = check_thresholds(score_margin, score_fraction, width_threshold, r_threshold)
    spec = load_calibration_spec(Path(spec_path), Path(repo_root))
    fit = load_fit_definition(Path(fit_path), spec)
    store = spec.store
    if not store.is_dir():
        raise BenchmarkError(f"{store}: the spec's run store does not exist")
    with StoreLock(store):
        # The region's own refusals first: they need no built Mimic.
        region, posterior = load_region_inputs(Path(region_dir), spec, fit, emulator_id)
        # Read now, not taken from the region: a validation that failed since refuses the benchmark.
        gate = emulator_gate(
            store, emulator_id, fit, allow_unvalidated=allow_unvalidated, report=report
        )
        keys = planned_keys(spec)
        identity = keys["reducer_set_identity"]
        check_region_reducer(region, identity)
        # Read before the emulator is accepted, so an edit after that stops the rounds.
        run_inputs = run_time_inputs(spec)
        check_emulator_current(spec, region, load_emulator(store, emulator_id))
    keys["scoring_code_sha256"] = scoring_code_sha256(spec, fit)
    parameters = spec.parameters.searched
    size = default_size(len(parameters)) if size is None else size
    summary, classes = posterior_classes(posterior, parameters, width_threshold, r_threshold)
    for entry in summary.parameters:
        entry.interval(AGREEMENT_LEVEL)  # refused before any run when the level is absent
    search = search_settings(starts, start_separation)
    polish = polish_settings(polish_max_iterations, polish_max_runs)
    settings = {
        "seeds": list(seeds),
        "size": size,
        "generations": generations,
        "start_rule": START_RULE_VERSION,
        "search": search,
        "polish": polish,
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
        search,
        polish,
    )
    settings["settings_sha256_12"] = digest
    directory = benchmark_directory(store, fit.identity, digest)
    report(
        f"benchmark of fit definition {fit.name!r} ({fit.identity[:12]}) in region "
        f"{region.path.parent.name}: seeds {list(seeds)}, size {size}, generations "
        f"{generations}, starts {starts} (separation {start_separation:g}), polish caps "
        f"{polish_max_iterations} iterations and {polish_max_runs} runs, SubSteps "
        f"{region.substeps}"
    )
    try:
        ran = run_searches(
            spec,
            store,
            fit,
            region,
            posterior,
            seeds,
            size,
            generations,
            starts=starts,
            start_separation=start_separation,
            polish_max_iterations=polish_max_iterations,
            polish_max_runs=polish_max_runs,
            width_threshold=width_threshold,
            r_threshold=r_threshold,
            workers=workers,
            timeout_s=timeout_s,
            run_keys=keys,
            run_inputs=run_inputs,
            schedule=schedule,
            report=report,
        )
    except BenchmarkStopped as exc:
        if exc.stored == 0 and isinstance(exc.__cause__, ValueError):
            # Nothing stored yet: a refused input (exit 1), its explanation kept.
            raise BenchmarkError(str(exc)) from exc.__cause__
        raise
    swarms = list(ran.searches)
    try:
        _finish(
            spec,
            fit,
            emulator_id,
            gate,
            region,
            posterior,
            identity,
            settings,
            ran,
            summary,
            classes,
            thresholds,
            directory,
            report,
        )
    except (ValueError, StoreError) as exc:
        raise BenchmarkStopped(
            f"the benchmark stopped after its searches ran: {type(exc).__name__}: {exc}"
        ) from exc
    failed = [point for swarm in swarms for point in swarm.failed]
    return 0 if not failed else 2


def _finish(
    spec,
    fit,
    emulator_id,
    gate,
    region,
    posterior,
    identity,
    settings,
    ran,
    summary,
    classes,
    thresholds,
    directory,
    report,
) -> Path:
    """Judge the searches' best point and write ``benchmark.json`` (see the module docstring)."""
    store = spec.store
    swarms = list(ran.searches)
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
    constrained = [entry.name for entry in classes if entry.constrained]
    margins = {key: thresholds[key] for key in ("score_margin", "score_fraction")}
    agreed = agreement(swarms, summary, constrained, **margins)
    null = null_agreement(swarms, summary, constrained, **margins)
    document = benchmark_document(
        spec,
        fit,
        emulator_id,
        gate,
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
        null,
    )
    data = (json.dumps(document, indent=2, allow_nan=False) + "\n").encode("utf-8")
    path = directory / BENCHMARK_JSON
    written = False
    try:
        with StoreLock(store):
            if path.exists():
                existing = read_bytes(path)
                if existing != data:
                    differing = differences(existing, document, ()) or ["its layout only"]
                    raise BenchmarkStopped(
                        f"{path} already holds a benchmark of other content (it differs in "
                        f"{', '.join(differing)}); a written benchmark.json is never replaced, "
                        "so move the old benchmark directory aside to rerun"
                    )
            else:
                directory.mkdir(parents=True, exist_ok=True)
                _write_atomic(path, data)
                written = True
        failed = [point for swarm in swarms for point in swarm.failed]
        _report(
            report,
            ran,
            best,
            best_score,
            best_consistency,
            agreed,
            document,
            failed,
            path,
            written,
            region.names,
        )
    except KeyboardInterrupt:
        if not written:
            raise
        raise BenchmarkInterrupted(
            f"interrupted after {path} was written (the file is complete; only the report was cut "
            "short)"
        ) from None
    return path


def _where(point: SwarmPoint) -> str:
    """Where in its search an evaluation was made, for a printed line."""
    if point.phase == POLISH:
        return f"start {point.start} polish batch {point.batch:02d} ({point.role})"
    return f"swarm generation {point.generation}"


def _report(
    report, ran, best, best_score, best_consistency, agreed, document, failed, path, written, names
) -> None:
    """Print the benchmark's outcome; the verdict and the posterior's convergence are read from
    ``document``."""
    faces = faces_of(best.unit, names)
    for swarm in ran.searches:
        counts: dict[str, int] = {}
        for point in swarm.history:
            counts[point.outcome] = counts.get(point.outcome, 0) + 1
        outcomes = ", ".join(f"{name} {count}" for name, count in sorted(counts.items()))
        report(
            f"search seed {swarm.seed}: {len(swarm.history)} evaluations ({outcomes}); best "
            f"score {swarm.best.score:.6g} (run {swarm.best.key}, {_where(swarm.best)}, from "
            f"{swarm.best_from}); {len(swarm.polish_starts)} polish starts"
            + (f", a shortfall of {swarm.shortfall}" if swarm.shortfall else "")
        )
        for record in swarm.polishes:
            result = record.result
            report(
                f"  start {record.start}: {len(result.iterations)} iterations, "
                f"{len(record.sets)} batches, {result.runs} runs counted, best score "
                f"{result.best.score:.6g}, stop {result.stop.reason!r}"
            )
    verified, reused = ran.outcomes.get(KEY_VERIFIED, 0), ran.outcomes.get(KEY_REUSED, 0)
    report(
        f"rounds {ran.rounds}; run keys verified {verified}, reused {reused}, failed "
        f"{ran.outcomes.get(KEY_FAILED, 0)}"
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
    on_faces = [f"{name} ({face})" for name, face in faces.items() if face]
    report(
        f"on a face of the search box: {', '.join(on_faces)}"
        if on_faces
        else "no parameter on a face"
    )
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
    report(verdict_line(document["verdict"]))
    convergence = document["posterior"]["convergence"]
    short = [entry["name"] for entry in convergence["shortfall"]]
    short += ["too few draws"] if convergence["draws_short"] else []
    report(
        "posterior: converged"
        if convergence["converged"]
        else f"posterior: not converged ({', '.join(short)})"
    )
    for point in failed:
        report(f"failed: run {point.key} ({point.set_name} {point.row_id}): {point.reason}")
    report(f"{'wrote' if written else 'unchanged (already written)'} {path}")
