"""Command-line entry point of the bench: ``mimic-bench.py <stage>``.

Stages:
    run             Make every row of a design set (one of the calibration spec's sets, or a
                    proposed set stored in its run store) a verified run reduced under the
                    spec's reducer set, in the spec's run store, running ``./mimic`` only for
                    what the store lacks: ``run --spec <calibration spec> --set <name>
                    [--workers 8] [--timeout-s 900] [--keep N] [--retry-failed]``
                    (:mod:`mimic_bench.store`). It first prints the run-file keys the spec holds
                    at the template's values. A key that failed before is reported and skipped
                    unless ``--retry-failed`` re-runs it as a new attempt.
    emulate         Fit the multi-output emulator to the store's verified runs of the named
                    design sets, reduced under the spec's reducer set, and save it in the store:
                    ``emulate --spec <calibration spec> --train <set>[,<set>] [--restarts 1]
                    [--seed 0] [--workers 1] [--calibrate-set <set>] [--validate <set> --fit
                    <fit definition>]`` (:mod:`mimic_bench.multi_emulator`). Each column's
                    latent and nugget variances are multiplied by a scale fitted on the
                    leave-one-run-out residuals of one training set (the last named, or
                    ``--calibrate-set``). It prints the emulator id, the supported and
                    unsupported columns and the scales; with ``--validate`` it then validates the
                    new emulator on that held-out set. ``emulate --spec <calibration spec>
                    --emulator <id> --validate <set> --fit <fit definition>`` validates a stored
                    emulator (:mod:`mimic_bench.validation`): it prints the coverage, sharpness
                    and false exclusion per statistic group with their denominators, the joint
                    false exclusion and the per-bin failures and widths, and writes them to
                    ``<store>/emulators/<id>/validation-<set>.json``. Exactly one of ``--train``
                    and ``--emulator`` is given; ``--emulator`` needs ``--validate``;
                    ``--validate`` and ``--fit`` go together; ``--restarts``, ``--seed``,
                    ``--workers`` and ``--calibrate-set`` only go with ``--train``.
    sensitivity     Analyse a stored emulator's sensitivity to its inputs:
                    ``sensitivity --spec <calibration spec> --emulator <id> [--substeps N]
                    [--n 4096] [--draws 100] [--seed 0]`` (:mod:`mimic_bench.sensitivity`). Per
                    supported column, the first-order and total Sobol indices of the emulator
                    mean, the main-effect curves, the classification of each input and each
                    index's spread over posterior draws of the latent function; it writes
                    ``<store>/emulators/<id>/sensitivity-ss<SubSteps>-<settings hash>.json`` and a
                    Markdown table per statistic beside it, holding the store lock, and prints
                    the inert inputs. ``--substeps`` defaults to the template's ``SubSteps`` and
                    must lie in the spec's ``substeps`` range; it is refused when the emulator has
                    no SubSteps input (the spec's ``substeps`` fixed or absent), whose fixed value
                    is then used.
    region          Compute the non-implausible region of a fit definition on a stored emulator
                    and, optionally, propose the next wave of runs inside it:
                    ``region --spec <calibration spec> --fit <fit definition> --emulator <id>
                    [--n 131072] [--seed 0] [--substeps N] [--inert 0.5] [--previous <region.json>]
                    [--propose-wave NAME --runs N --holdout N]`` (:mod:`mimic_bench.region`). It
                    re-reads the emulator's training data (refused unless its identity is the
                    recorded one), evaluates the implausibility of every usable masked column on a
                    scrambled Sobol sample of the searched parameters (SubSteps conditioned at the
                    template's value or ``--substeps``, the inert coordinate at ``--inert``),
                    writes ``<store>/regions/<fit id>-<emulator id>-ss<SubSteps>-<settings
                    hash>/region.json`` and ``region.npz``, and prints the volume fraction with
                    its interval, the denominators, the non-implausible ranges, the shipped
                    point's verdict and, with ``--previous``, the relative volume change. With
                    ``--propose-wave`` it stores the proposed sets ``NAME`` (``--runs`` rows) and
                    ``NAME-holdout`` (``--holdout`` rows) drawn from the non-implausible sample,
                    for ``run --set`` and ``emulate --validate``. A written region is never
                    replaced: a rerun with the same settings is refused before the sample is
                    computed, so ``--propose-wave`` is given in the call that writes the region (a
                    wave from a region already written needs a new ``--seed``), and each wave's
                    region should use a new ``--seed`` (the same seed draws the same sample points,
                    which can repeat earlier waves' run keys). A refused wave stores neither set.
                    With ``--posterior [--walkers N] [--ess 1000] [--min-draws 200000]
                    [--max-steps 300000] [--posterior-seed 0] [--truth FILE]`` it also samples the
                    posterior inside the region with an affine-invariant ensemble (stretch-move)
                    sampler (:mod:`mimic_bench.posterior`), the searched parameters and the inert
                    coordinate (sampled flat on its unit range, where the region conditions it),
                    until every sampled coordinate converges (its ESS at ``--ess``, the retained
                    chain at least 50 autocorrelation times, its split R-hat at most 1.1) and the
                    retained draws reach ``--min-draws``, or ``--max-steps``; writes
                    ``posterior.json`` and ``posterior-draws.npz`` beside ``region.json``, and
                    prints each sampled coordinate's ESS, split R-hat, intervals, any shortfall
                    and, with ``--truth``, its CDF value on the whole chain and each half.
    benchmark       Run three searches on the real model inside a region, each a particle swarm
                    followed by trust-region regression polishes of ``--starts`` of its own
                    points, and write the best point with its consistency label, score breakdown
                    and agreement: ``benchmark --spec <calibration spec> --fit <fit definition>
                    --emulator <id> --region <region directory> [--seeds 1,2,3] [--size N]
                    [--generations 12] [--starts 3] [--start-separation 1]
                    [--polish-max-iterations 40] [--polish-max-runs 240] [--workers 8]
                    [--score-margin 2] [--score-fraction 0.05] [--width-threshold 0.70]
                    [--r-threshold 0.5]`` (:mod:`mimic_bench.benchmark`). Every evaluation is a
                    stored run: the three searches advance in lockstep rounds, each round's
                    batches (a generation of every search, then the next batch of every polish
                    not yet stopped) proposed sets stored and run together through the store,
                    reusing stored keys. A swarm point is one run; a polish re-reads its start
                    (no new run), then each iteration runs at most one repair batch of ``2 D``
                    points and one ladder of four, until it converges or reaches its caps (checked
                    at the end of an iteration). It writes
                    ``<store>/benchmarks/<fit id>-<settings hash>/benchmark.json`` (format 3).
    check           Compare one stored run with a check definition's held-back statistics:
                    ``check --spec <calibration spec> --check <check definition> --run <key> |
                    --benchmark <benchmark.json>`` (:func:`mimic_bench.benchmark.check_command`).
                    The run is named by its key or as the best run of a ``benchmark.json`` of the
                    same spec file. Per statistic and per observed point (each matched table row
                    its own point, never combined) it gives the residual and chi^2, and per
                    statistic the chi^2 per point and the points beyond 3 sigma against D4's
                    thresholds (1.5, 3) and the masked columns without real data; it writes
                    ``<store>/checks/<check id>-<run key>/check.json``, never replaced.
    confirm         Re-run a benchmark's best point on another box of tree files and compare it,
                    column by column, with its run on the spec's box: ``confirm --spec
                    <calibration spec> --benchmark <benchmark.json> --box FIRST,LAST
                    [--timeout-s 900]`` (:func:`mimic_bench.benchmark.confirm_command`). The point
                    is stored as the one-row proposed set ``cf-<h>`` and run through the store on
                    the spec with its box replaced (its own run key and reducer set); each column's
                    difference is given in units of the larger noise sigma, written to
                    ``<store>/benchmarks/<the benchmark's directory>/confirm-<h>.json``, never
                    replaced.
    rescore         Score every stored run compatible with a second fit definition by its score,
                    with no new Mimic run: ``rescore --spec <calibration spec> --fit <fit
                    definition> --emulator <id> [--n 131072] [--seed 0] [--substeps N]``
                    (:mod:`mimic_bench.rescore`). It recomputes the fit's region on the emulator
                    in memory, counts the incompatible runs by reason, chooses the best candidate
                    with its consistency label and writes
                    ``<store>/rescores/<fit id>/rescore.json`` (a rerun replaces it).
    report          Write a report of the stored outputs, with no emulator fit and no Mimic run:
                    ``report --spec <calibration spec> --fit <fit definition> [--sensitivity FILE]
                    [--region DIR] [--benchmark FILE] [--check FILE] [--confirm FILE]
                    [--width-threshold 0.70] --out DIR`` (:mod:`mimic_bench.report`). It writes
                    ``report.md`` (the parameter table with each parameter's description, reason,
                    range, posterior intervals, non-implausible range, width and its constrained
                    and degenerate flags, and the inert coordinate's row last; the held values;
                    the shipped point's implausibility and posterior CDF values; the sensitivity
                    tables; the region; the benchmark; the held-back check; the confirmation),
                    ``figures/*.png`` and ``report.json``
                    under ``--out``, which must not exist. Every number is followed by the tag of
                    the file it comes from, resolved in its Sources table to the file's path
                    relative to the store and its SHA-256; an input whose identities do not match
                    the spec and fit definition is refused.

Exit status is 0 on success, 1 for a refused input (``error: <message>``) and 2 on any other error:
a usage mistake (through argparse), a failure a stage reports, or any unexpected exception
(``error: internal error:`` and the traceback on stderr). ``run`` exits 0 when every row has a
verified, reduced run; 1 for a refused input, which stops the command before any run (an invalid
calibration spec or parameter metadata, a refused extension file, a design set name that is not one
safe path component, a stored design that differs from the rebuilt one or an unknown set, a locked
store, a ``tree_type`` whose tree files the bench cannot name: any but ``lhalo_binary`` and
``horizontal_hdf5``, or a ``horizontal_hdf5`` ``tree_name`` other than ``snapshot_%03d.h5``
(:class:`~mimic_bench.capture.TreeLayoutError`)); 2 otherwise (a failed run or reduction, a failed
key skipped without ``--retry-failed``, a key whose ``record.json`` holds attempts that cannot be
read (``malformed run record: <path>``: never re-run, even with ``--retry-failed``, and left
unchanged; archive the record by hand), a failed check of the trees, executable, template,
simulation metadata or helpers before or during the command, a commit or version mismatch, an
interruption). ``emulate`` exits 0 when the emulator is fitted and saved; 1 for a refused input (an
invalid calibration spec or parameter metadata, a refused extension file or column transform, an
unknown or unstored design set or a stored design that differs from the spec's, a statistic without
a column transform, no usable run or no supported column, training rows whose runs were made by more
than one executable, a seed above 2**32 - 1, a ``--calibrate-set`` that is not one of the training
sets (refused before any column is fitted), a store that does not exist, a store locked when the
training data is read; with ``--validate``: a combination of options outside the two forms, an
invalid fit definition, a held-out set among the training sets, an unknown or altered emulator, an
emulator whose recorded reducer set differs from the spec's current one, a held-out run that is one
of the emulator's training runs, a held-out set run by another executable than the emulator's
training runs, a store that no longer shows the emulator's training runs (its recorded training
sets, read again, give other runs or cannot be read), no masked column the emulator supports with a
held-out value, a store locked when the validation starts); 2 otherwise (a usage mistake, a negative
seed among them, SIGINT or SIGTERM while waiting for a store lock another command took during the
fit, so the fitted emulator is not saved, SIGINT or SIGTERM during the save, which finishes, so the
emulator is saved, an unexpected exception). When the validation of a newly fitted emulator is
refused, the emulator is saved: the message names its id for ``--emulator``. ``sensitivity`` exits
0 when the analysis is written; 1 for a refused input (an invalid calibration spec or parameter
metadata, a refused extension file, a store that does not exist, an unknown or altered emulator, an
emulator whose recorded reducer set differs from the spec's current one or whose inputs are not the
spec's, ``--substeps`` outside the spec's range or given for an emulator without a SubSteps input,
no template ``SubSteps`` to default to, ``--n`` not a power of two, a seed above 2**32 - 1, a locked
store); 2 otherwise (a usage mistake, a negative seed, ``--draws`` below 2 or ``--n`` or
``--substeps`` below 1 among them, an unexpected exception). ``region`` exits 0 when the region is
written (and the wave stored and the posterior written when asked), an empty region and a posterior
that has not converged within ``--max-steps`` included; 1 for a refused input (an invalid
calibration spec, parameter metadata or fit definition, a check definition given as the fit
definition among them, a refused extension file, a store that does not exist, an unknown or
altered emulator, an emulator whose recorded reducer set differs from the spec's current one or
whose inputs are not the spec's, training data whose identity is not the emulator's recorded
one, no usable masked column,
``--substeps`` refused as for ``sensitivity``, ``--n`` not a power of two, a seed above 2**32 - 1,
``--inert`` outside [0, 1], a region already written with these settings (refused before the sample
is computed), a ``--previous`` region that is unreadable, of another fit definition or SubSteps, or
holds a field that is not finite or out of range (a fraction outside [0, 1], a count below 0, an
interval not ordered; refused before anything is written), wave options outside their form, a wave
from an empty region or one with fewer non-implausible points than requested (the region is
written), a wave set name refused or already holding a set (also before the sample is computed), the
posterior's options without ``--posterior``, ``--walkers`` below twice the sampled coordinates
(the searched parameters and the inert coordinate), a ``--posterior-seed`` above 2**32 - 1, a
``--truth`` file unreadable or not giving every searched parameter a value in its range (each
before the sample is computed), fewer distinct starts than walkers (after it, before anything is
written; the message names a larger ``--n``), fewer than half the starts keeping a drawn inert
coordinate (likewise), a locked store);
2 otherwise (a usage mistake, a negative seed or ``--n``, ``--runs``, ``--holdout``, ``--substeps``,
``--walkers``, ``--ess``, ``--min-draws`` or ``--max-steps`` below 1 among them, an unexpected
exception). ``benchmark`` exits 0 when every run succeeded and ``benchmark.json`` is written; 1 for
a refused input, before any set is stored (an invalid calibration spec, parameter metadata or fit
definition, a refused extension file, a store that does not exist, a region directory without
``region.json``, ``posterior.json`` or ``posterior-draws.npz``, a region of another fit definition,
emulator, spec file or reducer set or of other searched parameters, a region SubSteps value the
spec's rows cannot carry, a posterior of another format version (refit the emulator and compute a
new region with ``--posterior``), of other searched parameters or another inert coordinate, or whose
recorded region or draws file is not the one on disk, an unknown or altered emulator, a stale
emulator (its recorded training identity is not the one its training sets give under the current
code: a changed run, reduction, column transform or training
code; the message names the identity and both values), a ``tree_type`` whose tree files the bench
cannot name (:class:`~mimic_bench.capture.TreeLayoutError`), posterior levels without 0.68 or 0.9,
``--seeds`` not three distinct seeds or one above 9999999999, ``--generations`` above 99,
``--starts`` below 1, a ``--start-separation`` that is not a positive number,
``--polish-max-iterations`` outside [1, 49], ``--polish-max-runs`` below 1, a threshold out of
range, a locked store, another refusal before any set is stored, its message naming the seed, the
generation or start and polish batch, and the reason when it came from a search, such as a stored
first-generation set that differs from the one recomputed now); 2 otherwise (a run that failed or
had no reduction, with ``benchmark.json`` still written and the run listed; a store error before
any set is stored, such as a missing executable or unreadable inputs, as for ``run``; a round
stopped after a set is stored, by a store locked between rounds, a stored set that differs from the
one recomputed now (the searches' inputs or an earlier batch's stored run outcomes changed since it
was stored; use new ``--seeds``), another refusal, a fatal error of the run or a round whose run
keys would be planned with another executable, inputs or reducer set (refused before its runs),
with the seed, the generation or start and polish batch, and the reason named; an interruption
(SIGINT or Ctrl-C at any step, SIGTERM during a round; SIGTERM outside one is not handled); in those
three ``benchmark.json`` is not written (an interruption after it is written says so), and the sets
and runs stored remain and are reused; a change to what the run keys or scores rest on gives a new
benchmark directory: after a rebuild or changed trees use new ``--seeds``, since the same seeds
reuse the stored sets and stop where a batch diverges; after a reducer edit or a change to the
scoring code (an edited column transform, or the training code) the region is stale and refused
(exit 1): refit the emulator and recompute the region with its posterior, since new ``--seeds``
alone would reuse the stale region; a usage mistake; an unexpected exception). ``check`` exits 0
when ``check.json`` is written or already
holds the same bytes, whatever the statistics' verdicts; 1 for a refused input (an invalid
calibration spec, parameter metadata or check definition, a refused extension file, a fit definition
given as a check definition, a ``--run`` that is not a run key, a ``--benchmark`` file unreadable,
of another layout or spec file or without a best run key, a store that does not exist, a run not
stored, not verified or without a reduction under the spec's reducer set, a ``check.json`` already
holding other content, a locked store); 2 otherwise (a usage mistake, both or neither of ``--run``
and ``--benchmark`` among them, an unexpected exception). ``confirm`` exits 0 when the confirmation
run is verified and reduced and ``confirm-<h>.json`` is written or already holds the same
comparison; 1 for a refused input, before its set is stored (an invalid calibration spec or
parameter metadata, a refused extension file, a store that does not exist, a box outside the
simulation's files or equal to the spec's own, a ``--benchmark`` file unreadable, of another layout
or spec file, without a best point, or not the ``benchmark.json`` the store holds in its directory
(a copy elsewhere included), a recorded point the spec no longer maps to the recorded values, a best
run key the spec no longer plans for that point on its own box (a rebuild, changed tree files or
template since the benchmark), a best run not stored, not verified or without a reduction, a
``tree_type`` whose tree files the bench cannot name
(:class:`~mimic_bench.capture.TreeLayoutError`), a ``confirm-<h>.json`` already holding a
confirmation run planned with another executable, inputs or reducer set or that is not a
confirmation file (not JSON, not a JSON object, or without a ``runs.box`` mapping), a locked store;
the ``--benchmark`` file is the store's own by file, whatever its spelling: a relative, symlinked or
case-variant path to it is accepted); 2 otherwise (a usage mistake, ``--box`` not two
comma-separated non-negative integers and ``--timeout-s`` not positive among them, each before
anything is stored; a missing executable or an unreadable input of either box; after the set is
stored, a store locked between the steps or another refusal of the run command, a failed run or one
without a reduction or that cannot be read or compared, a changed input, an interruption, or a
``confirm-<h>.json`` already holding another comparison; an unexpected exception). ``rescore`` exits
0 when ``rescore.json`` is written, no candidate or an empty region included; 1 for a refused input
(an invalid calibration spec, parameter metadata or fit definition, a refused extension file, a
store that does not exist, an unknown or altered emulator, an emulator of another reducer set or
inputs, training data whose identity is not the emulator's recorded one (a stale emulator),
``--substeps`` refused as for ``sensitivity``, ``--n`` not a power of two, a seed above 2**32 - 1, a
``tree_type`` whose tree files the bench cannot name
(:class:`~mimic_bench.capture.TreeLayoutError`), a locked store; a stored run whose record holds
attempts that cannot be read is counted among the incompatible runs under the store's ``malformed
run record`` reason and the scan goes on); 2 otherwise (a usage mistake, a missing executable or an
unreadable input, the store's run count changed during the rescore, an unexpected exception).
``report`` exits 0 when the report is written; 1 for a refused input, before anything is written (an
invalid calibration spec, parameter metadata or fit definition, a refused extension file, a store
that does not exist, an ``--out`` that exists or lies inside the store, a ``--width-threshold``
outside (0, 1], an input file unreadable or not of its command's layout (a missing field, or not a
number or a flag where the report reads one), an input whose spec SHA-256, fit-definition identity,
reducer-set identity or searched parameters are not the spec's and fit definition's, a region
directory without its four files or whose archives are not the ones its JSON records, a posterior
of another format version (refit the emulator and compute a new region with ``--posterior``) or
another inert coordinate, or whose summary's rows are not the searched parameters then the inert
coordinate, a benchmark of
another region, posterior or emulator, a sensitivity analysis not under the store's directory of its
emulator or of another emulator or other inputs, a check of another run than the benchmark's best, a
confirmation without ``--benchmark`` or of another benchmark or best run, a locked store); 2
otherwise (a usage mistake, an unexpected exception, a fault in rendering included).
"""

from __future__ import annotations

import argparse
import re
import sys
import traceback
from pathlib import Path
from typing import Callable, Sequence

from mimic_bench import __version__
from mimic_bench.benchmark import (
    DEFAULT_GENERATIONS,
    DEFAULT_POLISH_MAX_ITERATIONS,
    DEFAULT_POLISH_MAX_RUNS,
    DEFAULT_R_THRESHOLD,
    DEFAULT_SCORE_FRACTION,
    DEFAULT_SCORE_MARGIN,
    DEFAULT_SEEDS,
    DEFAULT_SEPARATION,
    DEFAULT_STARTS,
    DEFAULT_WIDTH_THRESHOLD,
    MAX_GENERATIONS,
    MAX_POLISH_ITERATIONS,
    BenchmarkError,
    BenchmarkInterrupted,
    BenchmarkStopped,
    benchmark_command,
    check_command,
    confirm_command,
)
from mimic_bench.calibration_spec import CalibrationSpecError
from mimic_bench.capture import CaptureError, TreeLayoutError
from mimic_bench.design import SobolDesignError
from mimic_bench.extensions import ExtensionError
from mimic_bench.fit_definition import FitDefinitionError
from mimic_bench.manifest import ManifestError
from mimic_bench.metadata import MetadataError
from mimic_bench.multi_emulator import EmulatorError, emulate_command
from mimic_bench.posterior import (
    DEFAULT_ESS,
    DEFAULT_MAX_STEPS,
    DEFAULT_MIN_DRAWS,
    PosteriorError,
    SamplerSettings,
)
from mimic_bench.region import DEFAULT_INERT, DEFAULT_N, RegionError, region_command
from mimic_bench.report import DEFAULT_WIDTH_THRESHOLD as REPORT_WIDTH_THRESHOLD
from mimic_bench.report import ReportError, report_command
from mimic_bench.rescore import RescoreError, RescoreStopped, rescore_command
from mimic_bench.runfile import RunFileError
from mimic_bench.sensitivity import (
    SensitivityError,
    SensitivitySettings,
    sensitivity_command,
)
from mimic_bench.statistics import StatisticError
from mimic_bench.store import RUN_TIMEOUT_S, StoreError, StoreLockedError, run_command
from mimic_bench.training import TrainingError
from mimic_bench.validation import ValidationError, check_validation_request, validate_command

REPO_ROOT = Path(__file__).resolve().parents[3]
"""The Mimic repository this package lives in (``bench/mimic-bench/mimic_bench/cli.py`` is three
levels down); never the working directory."""

EXIT_OK = 0
EXIT_FAIL = 1
EXIT_ERROR = 2


STAGE_ERRORS = (
    ManifestError,
    RunFileError,
    StatisticError,
    CaptureError,
)
"""Errors a stage reports as ``error: <message>`` and exit status 2 rather than a traceback: a
manifest that cannot be used, a run-file template that cannot carry the spec's runs, Mimic's
helpers or a run's output schema that cannot be read, or a run's tree files that cannot be named
from its inputs (:class:`~mimic_bench.capture.CaptureError`: an ``input`` key missing, a file range
that is not two integers, a scale-factor list that cannot be read or lists none). A ``tree_type``
whose tree files the bench cannot name at all is a refused input instead
(:class:`~mimic_bench.capture.TreeLayoutError`, in :data:`REFUSED_INPUT_ERRORS`, exit 1)."""


REFUSED_INPUT_ERRORS = (
    CalibrationSpecError,
    ExtensionError,
    MetadataError,
    SobolDesignError,
    StoreLockedError,
    TrainingError,
    EmulatorError,
    FitDefinitionError,
    ValidationError,
    SensitivityError,
    RegionError,
    PosteriorError,
    BenchmarkError,
    RescoreError,
    ReportError,
    TreeLayoutError,
)
"""Errors the ``run``, ``emulate``, ``sensitivity``, ``region``, ``benchmark``, ``check``,
``confirm``, ``rescore`` and ``report`` stages
report as ``error: <message>`` and exit status 1: an input the user can fix (only those stages
raise them; an :class:`~mimic_bench.extensions.ExtensionError` is a refused extension file or a
component breaking its contract, raised as a spec is loaded or a column transform is called; a
:class:`~mimic_bench.training.TrainingError` or
:class:`~mimic_bench.multi_emulator.EmulatorError` is training data or an emulator that cannot be
made as asked; a :class:`~mimic_bench.fit_definition.FitDefinitionError` or
:class:`~mimic_bench.validation.ValidationError` is a fit definition or a validation that cannot
be made as asked; a :class:`~mimic_bench.sensitivity.SensitivityError` is a sensitivity analysis
that cannot be made as asked; a :class:`~mimic_bench.region.RegionError` is a region or wave that
cannot be made as asked; a :class:`~mimic_bench.posterior.PosteriorError` is a posterior that
cannot be made as asked; a :class:`~mimic_bench.benchmark.BenchmarkError` is a benchmark, a
check or a confirmation that cannot be made as asked; a :class:`~mimic_bench.rescore.RescoreError`
is a rescore that cannot be made as asked; a :class:`~mimic_bench.report.ReportError` is a report
that cannot be made as asked; a :class:`~mimic_bench.capture.TreeLayoutError` is a run's
``tree_type`` whose tree files the bench cannot name)."""


def _run_run(args: argparse.Namespace) -> int:
    """Run the ``run`` stage: fill the calibration store for one design set."""
    try:
        return run_command(
            args.spec,
            REPO_ROOT,
            args.set,
            workers=args.workers,
            timeout_s=args.timeout_s,
            keep=args.keep,
            retry_failed=args.retry_failed,
        )
    except REFUSED_INPUT_ERRORS as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_FAIL
    except StoreError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ERROR


EMULATE_DEFAULTS = {"restarts": 1, "seed": 0, "workers": 1, "calibrate_set": None}
"""The fitting options' defaults (given only with ``--train``; ``calibrate_set`` None is the last
training set)."""

SAVED_EMULATOR = re.compile(r"emulator ([0-9a-f]{64}) \(")
"""The line ``emulate_command`` reports once an emulator is saved, holding its id."""


def emulate_form_error(args: argparse.Namespace) -> str | None:
    """Why the ``emulate`` options are outside its two forms (a refused input), or None.

    The forms are ``--train SET[,SET] [--restarts N] [--seed N] [--workers N] [--calibrate-set
    SET] [--validate SET --fit F]`` and ``--emulator ID --validate SET --fit F``.
    """
    if (args.train is None) == (args.emulator is None):
        return (
            "give exactly one of --train (fit, save and optionally validate a new emulator) and "
            "--emulator (validate a stored one)"
        )
    if args.emulator is not None:
        fitting = [
            f"--{name.replace('_', '-')}"
            for name in EMULATE_DEFAULTS
            if getattr(args, name) is not None
        ]
        if fitting:
            return f"{', '.join(fitting)} only go with --train (they set a fit), not --emulator"
        if args.validate is None:
            return "--emulator needs --validate SET --fit F (a stored emulator is only validated)"
    if args.fit is not None and args.validate is None:
        return "--fit needs --validate SET (the held-out set it validates on)"
    if args.validate is not None and args.fit is None:
        return "--validate needs --fit F (the fit definition whose masked columns it validates)"
    return None


def _run_emulate(args: argparse.Namespace) -> int:
    """Run the ``emulate`` stage: fit and save the emulator of the named design sets and, with
    ``--validate``, validate it; or validate a stored emulator (``--emulator``)."""
    problem = emulate_form_error(args)
    if problem is not None:
        print(f"error: emulate: {problem}", file=sys.stderr)
        return EXIT_FAIL
    try:
        if args.emulator is not None:
            return validate_command(args.spec, REPO_ROOT, args.emulator, args.validate, args.fit)
        sets = [name.strip() for name in args.train.split(",")]
        if args.validate is not None:
            check_validation_request(args.spec, REPO_ROOT, args.validate, args.fit, sets)
        saved: list[str] = []

        def report(line: str) -> None:
            print(line)
            match = SAVED_EMULATOR.match(line)
            if match is not None:
                saved.append(match.group(1))

        options = {
            name: default if getattr(args, name) is None else getattr(args, name)
            for name, default in EMULATE_DEFAULTS.items()
        }
        status = emulate_command(args.spec, REPO_ROOT, sets, report=report, **options)
    except REFUSED_INPUT_ERRORS as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_FAIL
    if status != EXIT_OK or args.validate is None:
        return status
    if len(saved) != 1:
        raise RuntimeError(f"emulate reported {len(saved)} saved emulator ids, expected one")
    try:
        return validate_command(args.spec, REPO_ROOT, saved[0], args.validate, args.fit)
    except REFUSED_INPUT_ERRORS as exc:
        print(
            f"error: {exc}\nemulator {saved[0]} is saved; validate it again with --emulator "
            f"{saved[0]}",
            file=sys.stderr,
        )
        return EXIT_FAIL


def _run_sensitivity(args: argparse.Namespace) -> int:
    """Run the ``sensitivity`` stage: analyse a stored emulator and write the result."""
    try:
        return sensitivity_command(
            args.spec,
            REPO_ROOT,
            args.emulator,
            substeps=args.substeps,
            n=args.n,
            draws=args.draws,
            seed=args.seed,
        )
    except REFUSED_INPUT_ERRORS as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_FAIL


POSTERIOR_OPTIONS = ("walkers", "ess", "min_draws", "max_steps", "posterior_seed", "truth")
"""The ``region`` options that only go with ``--posterior``."""


def region_form_error(args: argparse.Namespace) -> str | None:
    """Why the ``region`` options are outside their form (a refused input), or None: none of
    ``--propose-wave``, ``--runs`` and ``--holdout``, or all three; the posterior's options only
    with ``--posterior``."""
    given = [args.propose_wave is not None, args.runs is not None, args.holdout is not None]
    if any(given) and not all(given):
        return "--propose-wave NAME, --runs N and --holdout N go together (all three or none)"
    if not args.posterior:
        extra = [name for name in POSTERIOR_OPTIONS if getattr(args, name) is not None]
        if extra:
            options = ", ".join(f"--{name.replace('_', '-')}" for name in extra)
            return f"{options} only go with --posterior"
    return None


def posterior_settings(args: argparse.Namespace) -> SamplerSettings | None:
    """The ``region`` command's posterior settings, or None without ``--posterior``."""
    if not args.posterior:
        return None
    defaults = SamplerSettings()
    return SamplerSettings(
        walkers=args.walkers,
        ess=defaults.ess if args.ess is None else args.ess,
        min_draws=defaults.min_draws if args.min_draws is None else args.min_draws,
        max_steps=defaults.max_steps if args.max_steps is None else args.max_steps,
        seed=defaults.seed if args.posterior_seed is None else args.posterior_seed,
    )


def _run_region(args: argparse.Namespace) -> int:
    """Run the ``region`` stage: compute and write the region, and propose a wave when asked."""
    problem = region_form_error(args)
    if problem is not None:
        print(f"error: region: {problem}", file=sys.stderr)
        return EXIT_FAIL
    try:
        return region_command(
            args.spec,
            REPO_ROOT,
            args.fit,
            args.emulator,
            n=args.n,
            seed=args.seed,
            substeps=args.substeps,
            inert=args.inert,
            previous=args.previous,
            wave=args.propose_wave,
            runs=args.runs,
            holdout=args.holdout,
            posterior=posterior_settings(args),
            truth=args.truth,
        )
    except REFUSED_INPUT_ERRORS as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_FAIL


def _run_benchmark(args: argparse.Namespace) -> int:
    """Run the ``benchmark`` stage: three searches in lockstep rounds through the store, the best
    point and its agreement, written to ``benchmark.json``."""
    try:
        return benchmark_command(
            args.spec,
            REPO_ROOT,
            args.fit,
            args.emulator,
            args.region,
            seeds=args.seeds,
            size=args.size,
            generations=args.generations,
            starts=args.starts,
            start_separation=args.start_separation,
            polish_max_iterations=args.polish_max_iterations,
            polish_max_runs=args.polish_max_runs,
            workers=args.workers,
            score_margin=args.score_margin,
            score_fraction=args.score_fraction,
            width_threshold=args.width_threshold,
            r_threshold=args.r_threshold,
        )
    except REFUSED_INPUT_ERRORS as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_FAIL
    except (BenchmarkInterrupted, BenchmarkStopped, StoreError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ERROR
    except KeyboardInterrupt:
        # Outside a run command (whose own handler halts its runs): the same interruption.
        print(
            "error: interrupted; benchmark.json is not written (the sets and runs stored remain "
            "and are reused)",
            file=sys.stderr,
        )
        return EXIT_ERROR


def _run_check(args: argparse.Namespace) -> int:
    """Run the ``check`` stage: one stored run against a check definition, written to
    ``check.json``."""
    try:
        return check_command(
            args.spec, REPO_ROOT, args.check, run_key=args.run, benchmark_file=args.benchmark
        )
    except REFUSED_INPUT_ERRORS as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_FAIL
    except StoreError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ERROR


def _run_confirm(args: argparse.Namespace) -> int:
    """Run the ``confirm`` stage: the benchmark's best point on another box, compared with its
    run on the spec's box and written to ``confirm-<h>.json``."""
    first, last = args.box
    try:
        return confirm_command(
            args.spec, REPO_ROOT, args.benchmark, first, last, timeout_s=args.timeout_s
        )
    except REFUSED_INPUT_ERRORS as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_FAIL
    except (BenchmarkInterrupted, BenchmarkStopped, StoreError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ERROR
    except KeyboardInterrupt:
        print("error: interrupted (the set and run stored remain and are reused)", file=sys.stderr)
        return EXIT_ERROR


def _run_rescore(args: argparse.Namespace) -> int:
    """Run the ``rescore`` stage: the stored runs compatible with a second fit definition, scored
    by it, with no new Mimic run."""
    try:
        return rescore_command(
            args.spec,
            REPO_ROOT,
            args.fit,
            args.emulator,
            n=args.n,
            seed=args.seed,
            substeps=args.substeps,
        )
    except REFUSED_INPUT_ERRORS as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_FAIL
    except (RescoreStopped, StoreError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ERROR


def _run_report(args: argparse.Namespace) -> int:
    """Run the ``report`` stage: the stored outputs written up as ``report.md`` and figures."""
    try:
        return report_command(
            args.spec,
            REPO_ROOT,
            args.fit,
            out=args.out,
            sensitivity=args.sensitivity,
            region=args.region,
            benchmark=args.benchmark,
            check=args.check,
            confirm=args.confirm,
            width_threshold=args.width_threshold,
        )
    except REFUSED_INPUT_ERRORS as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_FAIL


def _box(text: str) -> tuple[int, int]:
    """An argparse type: ``FIRST,LAST``, two non-negative integers (a usage mistake otherwise)."""
    parts = text.split(",")
    if len(parts) != 2:
        raise argparse.ArgumentTypeError(f"{text!r} is not FIRST,LAST")
    parse = _count(0)
    return parse(parts[0].strip()), parse(parts[1].strip())


def _seeds(text: str) -> tuple[int, ...]:
    """An argparse type: comma-separated non-negative integers (a usage mistake otherwise)."""
    parse = _count(0)
    return tuple(parse(part.strip()) for part in text.split(","))


def _count(minimum: int) -> Callable[[str], int]:
    """An argparse type: an integer of at least ``minimum`` (a usage mistake otherwise)."""

    def parse(text: str) -> int:
        try:
            value = int(text)
        except ValueError:
            value = None
        if value is None or value < minimum:
            raise argparse.ArgumentTypeError(f"must be an integer of at least {minimum}")
        return value

    return parse


def build_parser() -> argparse.ArgumentParser:
    """Build the argument parser, with one sub-command per stage."""
    parser = argparse.ArgumentParser(prog="mimic-bench.py", description=__doc__.split("\n")[0])
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    stages = parser.add_subparsers(dest="stage", required=True, metavar="<stage>")
    run = stages.add_parser(
        "run", help="run, verify and reduce a calibration design set into the run store"
    )
    run.add_argument("--spec", type=Path, required=True, help="calibration spec (YAML)")
    run.add_argument(
        "--set", required=True, help="the design set to run: a spec set or a stored proposed set"
    )
    run.add_argument("--workers", type=int, default=8, help="runs at once (default 8)")
    run.add_argument(
        "--timeout-s",
        type=float,
        default=RUN_TIMEOUT_S,
        help=f"seconds one run may take (default {RUN_TIMEOUT_S:g})",
    )
    run.add_argument(
        "--keep",
        type=int,
        help="keep the raw output of the set's first N rows (default: as the stored design says)",
    )
    run.add_argument(
        "--retry-failed",
        action="store_true",
        help="re-run, as a new attempt, each key whose last attempt failed: a failed run, or a "
        "failed reduction under this command's reducer set (a reduction failed only under another "
        "reducer set, with kept output, is re-reduced, not skipped); without it such a key is "
        "reported, skipped and counted, and run exits 2; a key whose record's attempts cannot be "
        "read is never re-run (archive the record by hand)",
    )
    run.set_defaults(handler=_run_run)
    emulate = stages.add_parser(
        "emulate",
        help="fit and save the multi-output emulator of a store's design sets, and validate it on "
        "a held-out set",
    )
    emulate.add_argument("--spec", type=Path, required=True, help="calibration spec (YAML)")
    emulate.add_argument(
        "--train", help="comma-separated design sets to train on, e.g. 'design' (or --emulator)"
    )
    emulate.add_argument(
        "--emulator", help="the id of a stored emulator to validate (needs --validate and --fit)"
    )
    emulate.add_argument(
        "--validate", help="the held-out design set to validate on (needs --fit)", metavar="SET"
    )
    emulate.add_argument(
        "--fit", type=Path, help="fit definition (YAML) whose masked columns are validated"
    )
    emulate.add_argument(
        "--restarts",
        type=_count(0),
        help="optimiser restarts per column beyond the first (default 1; --train only)",
    )
    emulate.add_argument(
        "--seed",
        type=_count(0),
        help="seed of the restarts, 0 to 2**32 - 1 (default 0; --train only; a negative seed is a "
        "usage mistake, one above 2**32 - 1 a refused input)",
    )
    emulate.add_argument(
        "--workers",
        type=_count(1),
        help="processes fitting columns (default 1; --train only)",
    )
    emulate.add_argument(
        "--calibrate-set",
        metavar="SET",
        help="the training set whose runs' leave-one-run-out residuals fit each column's variance "
        "scale, which multiplies its latent and nugget variances (default the last --train set; "
        "--train only)",
    )
    emulate.set_defaults(handler=_run_emulate)
    sensitivity = stages.add_parser(
        "sensitivity",
        help="Sobol indices, main effects and their posterior spread of a stored emulator",
    )
    sensitivity.add_argument("--spec", type=Path, required=True, help="calibration spec (YAML)")
    sensitivity.add_argument("--emulator", required=True, help="the id of a stored emulator")
    sensitivity.add_argument(
        "--substeps",
        type=_count(1),
        help="the SubSteps value to condition on (default the template's; only for an emulator "
        "with a SubSteps input, within the spec's range)",
    )
    sensitivity.add_argument(
        "--n",
        type=_count(1),
        default=SensitivitySettings.n,
        help="base sample of the main Saltelli design, a power of two (default "
        f"{SensitivitySettings.n})",
    )
    sensitivity.add_argument(
        "--draws",
        type=_count(2),
        default=SensitivitySettings.draws,
        help=f"posterior draws of each column (default {SensitivitySettings.draws})",
    )
    sensitivity.add_argument(
        "--seed",
        type=_count(0),
        default=SensitivitySettings.seed,
        help="seed of the samples and draws, 0 to 2**32 - 1 (default 0; a negative seed is a "
        "usage mistake, one above 2**32 - 1 a refused input)",
    )
    sensitivity.set_defaults(handler=_run_sensitivity)
    region = stages.add_parser(
        "region",
        help="the non-implausible region of a fit definition on a stored emulator, and the next "
        "wave inside it",
    )
    region.add_argument("--spec", type=Path, required=True, help="calibration spec (YAML)")
    region.add_argument("--fit", type=Path, required=True, help="fit definition (YAML)")
    region.add_argument("--emulator", required=True, help="the id of a stored emulator")
    region.add_argument(
        "--n",
        type=_count(1),
        default=DEFAULT_N,
        help=f"sample size, a power of two (default {DEFAULT_N})",
    )
    region.add_argument(
        "--seed",
        type=_count(0),
        default=0,
        help="seed of the sample and the wave, 0 to 2**32 - 1 (default 0; a negative seed is a "
        "usage mistake, one above 2**32 - 1 a refused input). Give each wave's region a new seed: "
        "the same seed draws the same sample points, which can repeat earlier waves' run keys, "
        "and a region already written with the same settings is refused, never replaced",
    )
    region.add_argument(
        "--substeps",
        type=_count(1),
        help="the SubSteps value to condition on (default the template's; only for an emulator "
        "with a SubSteps input, within the spec's range)",
    )
    region.add_argument(
        "--inert",
        type=float,
        default=DEFAULT_INERT,
        help=f"the inert coordinate's unit value, in [0, 1] (default {DEFAULT_INERT:g})",
    )
    region.add_argument(
        "--previous",
        type=Path,
        help="the previous wave's region.json (same fit definition and SubSteps), to report the "
        "relative volume change",
    )
    region.add_argument(
        "--propose-wave",
        metavar="NAME",
        help="store the proposed sets NAME and NAME-holdout drawn from the non-implausible "
        "sample (needs --runs and --holdout); given in the call that writes the region, since a "
        "written region is never replaced (a wave from one already written needs a new --seed)",
    )
    region.add_argument("--runs", type=_count(1), help="training rows of the wave")
    region.add_argument("--holdout", type=_count(1), help="hold-out rows of the wave")
    region.add_argument(
        "--posterior",
        action="store_true",
        help="also sample the posterior inside the region and write posterior.json and "
        "posterior-draws.npz beside region.json",
    )
    region.add_argument(
        "--walkers",
        type=_count(1),
        help="ensemble walkers, at least twice the sampled coordinates (the searched parameters "
        "and the inert coordinate; default 4 x their number; --posterior only)",
    )
    region.add_argument(
        "--ess",
        type=_count(1),
        help=f"effective-sample-size target per sampled coordinate (default {DEFAULT_ESS}; "
        "--posterior only)",
    )
    region.add_argument(
        "--min-draws",
        type=_count(1),
        help=f"minimum retained draws (default {DEFAULT_MIN_DRAWS}; --posterior only)",
    )
    region.add_argument(
        "--max-steps",
        type=_count(1),
        help=f"step limit; reaching it reports any shortfall and still exits 0 (default "
        f"{DEFAULT_MAX_STEPS}; --posterior only)",
    )
    region.add_argument(
        "--posterior-seed",
        type=_count(0),
        help="seed of the starts' choice and the sampler, separate from --seed, 0 to 2**32 - 1 "
        "(default 0; --posterior only)",
    )
    region.add_argument(
        "--truth",
        type=Path,
        help="planted values (YAML or JSON: each searched parameter, and optionally the inert "
        "coordinate, to its value in physical units), whose CDF value q is reported on the whole "
        "chain and each half (--posterior only)",
    )
    region.set_defaults(handler=_run_region)

    bench = stages.add_parser(
        "benchmark",
        help="three searches on the real model inside a region, each a particle swarm followed by "
        "trust-region polishes of several of its points, every evaluation a stored run, and the "
        "best point with its label, score breakdown and agreement",
    )
    bench.add_argument("--spec", type=Path, required=True, help="calibration spec (YAML)")
    bench.add_argument("--fit", type=Path, required=True, help="fit definition (YAML)")
    bench.add_argument("--emulator", required=True, help="the id of the region's stored emulator")
    bench.add_argument(
        "--region",
        type=Path,
        required=True,
        help="a region directory holding region.json, posterior.json and posterior-draws.npz "
        "(written by region --posterior)",
    )
    bench.add_argument(
        "--seeds",
        type=_seeds,
        default=DEFAULT_SEEDS,
        help="the three searches' seeds, comma-separated, distinct, 0 to 9999999999 (default "
        f"{','.join(str(seed) for seed in DEFAULT_SEEDS)})",
    )
    bench.add_argument(
        "--size",
        type=_count(1),
        help="particles per swarm (default ceil(10 + 2 sqrt(D)), D the searched parameters)",
    )
    bench.add_argument(
        "--generations",
        type=_count(1),
        default=DEFAULT_GENERATIONS,
        help=f"batches per swarm, the start batch counted as the first, at most "
        f"{MAX_GENERATIONS} (default {DEFAULT_GENERATIONS})",
    )
    bench.add_argument(
        "--starts",
        type=int,
        default=DEFAULT_STARTS,
        help="polished starts per search, k, at least 1: the search's own swarm points, lowest "
        "score first, each at least --start-separation gate units from every start already "
        f"taken (default {DEFAULT_STARTS})",
    )
    bench.add_argument(
        "--start-separation",
        type=float,
        default=DEFAULT_SEPARATION,
        help="the least distance between two polish starts, in gate units (the agreement's: a "
        "constrained parameter's difference over its posterior 68%% width), positive (default "
        f"{DEFAULT_SEPARATION:g})",
    )
    bench.add_argument(
        "--polish-max-iterations",
        type=int,
        default=DEFAULT_POLISH_MAX_ITERATIONS,
        help="each polish's iterations cap, 1 to "
        f"{MAX_POLISH_ITERATIONS}; an iteration runs at most 2 D + 4 points (default "
        f"{DEFAULT_POLISH_MAX_ITERATIONS})",
    )
    bench.add_argument(
        "--polish-max-runs",
        type=int,
        default=DEFAULT_POLISH_MAX_RUNS,
        help="each polish's runs cap, at least 1, checked at the end of an iteration (default "
        f"{DEFAULT_POLISH_MAX_RUNS})",
    )
    bench.add_argument("--workers", type=_count(1), default=8, help="runs at once (default 8)")
    bench.add_argument(
        "--score-margin",
        type=float,
        default=DEFAULT_SCORE_MARGIN,
        help=f"the best scores agree within margin + fraction x the lowest (default "
        f"{DEFAULT_SCORE_MARGIN:g})",
    )
    bench.add_argument(
        "--score-fraction",
        type=float,
        default=DEFAULT_SCORE_FRACTION,
        help=f"see --score-margin (default {DEFAULT_SCORE_FRACTION:g})",
    )
    bench.add_argument(
        "--width-threshold",
        type=float,
        default=DEFAULT_WIDTH_THRESHOLD,
        help="a parameter is constrained when its posterior 90%% width is at most this fraction "
        f"of its searched range (default {DEFAULT_WIDTH_THRESHOLD:g})",
    )
    bench.add_argument(
        "--r-threshold",
        type=float,
        default=DEFAULT_R_THRESHOLD,
        help=f"a parameter is degenerate above this |r| (default {DEFAULT_R_THRESHOLD:g})",
    )
    bench.set_defaults(handler=_run_benchmark)

    check = stages.add_parser(
        "check",
        help="one stored run against a check definition's held-back statistics, every matched "
        "table row its own point",
    )
    check.add_argument("--spec", type=Path, required=True, help="calibration spec (YAML)")
    check.add_argument(
        "--check", type=Path, required=True, help="check definition (YAML, held-back statistics)"
    )
    named = check.add_mutually_exclusive_group(required=True)
    named.add_argument("--run", help="the run key (64 lowercase hex digits)")
    named.add_argument(
        "--benchmark",
        type=Path,
        help="a benchmark.json (format 2 or 3) of the same spec file: its best run",
    )
    check.set_defaults(handler=_run_check)

    confirm = stages.add_parser(
        "confirm",
        help="the benchmark's best point re-run on another box and compared, column by column, "
        "with its run on the spec's box",
    )
    confirm.add_argument("--spec", type=Path, required=True, help="calibration spec (YAML)")
    confirm.add_argument(
        "--benchmark",
        type=Path,
        required=True,
        help="the benchmark.json (format 2 or 3, of the same spec file, held in its store) whose "
        "best point runs",
    )
    confirm.add_argument(
        "--box",
        type=_box,
        required=True,
        help="the tree files FIRST,LAST to run on, within the simulation's files (0,511 for the "
        "whole Millennium box)",
    )
    confirm.add_argument(
        "--timeout-s",
        type=float,
        default=RUN_TIMEOUT_S,
        help=f"seconds the run may take (default {RUN_TIMEOUT_S:g})",
    )
    confirm.set_defaults(handler=_run_confirm)

    rescore = stages.add_parser(
        "rescore",
        help="every stored run compatible with a second fit definition scored by it, the best "
        "labelled, with no new Mimic run",
    )
    rescore.add_argument("--spec", type=Path, required=True, help="calibration spec (YAML)")
    rescore.add_argument("--fit", type=Path, required=True, help="the second fit definition (YAML)")
    rescore.add_argument("--emulator", required=True, help="the id of a stored emulator")
    rescore.add_argument(
        "--n",
        type=_count(1),
        default=DEFAULT_N,
        help=f"the region's sample size, a power of two (default {DEFAULT_N})",
    )
    rescore.add_argument(
        "--seed", type=_count(0), default=0, help="the region's sample seed (default 0)"
    )
    rescore.add_argument(
        "--substeps",
        type=_count(1),
        help="the SubSteps value of the region and of the compatible runs (default the "
        "template's)",
    )
    rescore.set_defaults(handler=_run_rescore)

    written = stages.add_parser(
        "report",
        help="the stored outputs written up as report.md and figures, every number traced to its "
        "file, with no emulator fit and no Mimic run",
    )
    written.add_argument("--spec", type=Path, required=True, help="calibration spec (YAML)")
    written.add_argument("--fit", type=Path, required=True, help="fit definition (YAML)")
    written.add_argument(
        "--sensitivity", type=Path, help="a sensitivity-ss<N>-<hash>.json of the emulator"
    )
    written.add_argument(
        "--region",
        type=Path,
        help="a region directory holding region.json, region.npz, posterior.json and "
        "posterior-draws.npz (written by region --posterior)",
    )
    written.add_argument("--benchmark", type=Path, help="a benchmark.json (format 2 or 3)")
    written.add_argument("--check", type=Path, help="a check.json of the benchmark's best run")
    written.add_argument(
        "--confirm", type=Path, help="a confirm-<h>.json of the benchmark (needs --benchmark)"
    )
    written.add_argument(
        "--width-threshold",
        type=float,
        default=REPORT_WIDTH_THRESHOLD,
        help="a parameter is constrained when its posterior 90%% width is at most this fraction "
        f"of its searched range (default {REPORT_WIDTH_THRESHOLD:g})",
    )
    written.add_argument(
        "--out", type=Path, required=True, help="the report directory (must not exist)"
    )
    written.set_defaults(handler=_run_report)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run a stage and return its exit status.

    Args:
        argv: The command line without the program name; ``sys.argv[1:]`` when None.

    Returns:
        The stage's status: 0 on success, 1 for a refused input, 2 on any other error, an
        unexpected exception included. A usage mistake exits 2 through argparse.
    """
    args = build_parser().parse_args(argv)
    try:
        return args.handler(args)
    except STAGE_ERRORS as exc:
        print(f"error: {exc}", file=sys.stderr)
    except OSError as exc:
        print(f"error: {exc.filename or ''}: {exc.strerror}", file=sys.stderr)
    except Exception:  # never 1, which means a refused input
        print(f"error: internal error:\n{traceback.format_exc()}", file=sys.stderr, end="")
    return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main())
