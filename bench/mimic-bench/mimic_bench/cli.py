"""Command-line entry point of the bench: ``mimic-bench.py <stage>``.

Each command's usage, options and exit statuses are in the *Commands* section of
``bench/mimic-bench/README.md``. Status 1 means only a refused input: a handler catches
:data:`REFUSED_INPUT_ERRORS` for it, and :func:`main` gives every other failure status 2.
"""

from __future__ import annotations

import argparse
import os
import sys
import traceback
from pathlib import Path
from typing import Callable, Sequence

from mimic_bench import __version__
from mimic_bench.adopt import AdoptError, adopt_command
from mimic_bench.benchmark import benchmark_command
from mimic_bench.benchmark_base import (
    DEFAULT_GENERATIONS,
    DEFAULT_POLISH_MAX_ITERATIONS,
    DEFAULT_POLISH_MAX_RUNS,
    DEFAULT_R_THRESHOLD,
    DEFAULT_SCORE_NULL_FRACTION,
    DEFAULT_SEEDS,
    DEFAULT_WIDTH_THRESHOLD,
    MAX_GENERATIONS,
    MAX_POLISH_ITERATIONS,
    BenchmarkError,
    BenchmarkInterrupted,
    BenchmarkStopped,
)
from mimic_bench.calibration_spec import STORE_ENV, CalibrationSpecError
from mimic_bench.capture import CaptureError, TreeLayoutError
from mimic_bench.check import check_command
from mimic_bench.compare import CompareError, compare_command
from mimic_bench.confirm import confirm_command
from mimic_bench.design import SobolDesignError
from mimic_bench.extensions import ExtensionError
from mimic_bench.fit_definition import FitDefinitionError
from mimic_bench.metadata import MetadataError
from mimic_bench.multi_emulator import SAVED_EMULATOR, EmulatorError, emulate_command
from mimic_bench.plant import PlantError, build_command, points_command
from mimic_bench.plant import run_command as plant_run_command
from mimic_bench.plant import score_command
from mimic_bench.posterior import (
    DEFAULT_ESS,
    DEFAULT_MAX_STEPS,
    DEFAULT_MIN_DRAWS,
    PosteriorError,
    SamplerSettings,
)
from mimic_bench.predict import DEFAULT_DRAWS, PredictError, predict_command
from mimic_bench.region import DEFAULT_INERT, DEFAULT_N, RegionError, region_command
from mimic_bench.report import DEFAULT_WIDTH_THRESHOLD as REPORT_WIDTH_THRESHOLD
from mimic_bench.report import ReportError, report_command
from mimic_bench.rescore import RescoreError, RescoreStopped, rescore_command
from mimic_bench.runfile import RunFileError
from mimic_bench.search import DEFAULT_SEPARATION, DEFAULT_STARTS
from mimic_bench.sensitivity import (
    SensitivityError,
    SensitivitySettings,
    sensitivity_command,
)
from mimic_bench.statistics import StatisticError
from mimic_bench.store import RUN_TIMEOUT_S, run_command
from mimic_bench.store_files import StoreError, StoreLockedError
from mimic_bench.training import MIN_FINITE_FRACTION, TrainingError
from mimic_bench.validation import ValidationError, check_validation_request, validate_command

REPO_ROOT = Path(__file__).resolve().parents[3]
"""The Mimic repository this package lives in, never the working directory."""

EXIT_OK = 0
EXIT_FAIL = 1
EXIT_ERROR = 2


STAGE_ERRORS = (
    RunFileError,
    StatisticError,
    CaptureError,
)
"""Errors :func:`main` reports as ``error: <message>`` with exit status 2 rather than a traceback.

A :class:`~mimic_bench.capture.TreeLayoutError` (a ``tree_type`` whose tree files the bench cannot
name at all) is a refused input instead."""


REFUSED_INPUT_ERRORS = (
    AdoptError,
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
    CompareError,
    PredictError,
    PlantError,
    TreeLayoutError,
)
"""Errors a stage handler reports as ``error: <message>`` with exit status 1: an input the user
can fix."""


def _run_run(args: argparse.Namespace) -> int:
    """Run the ``run`` stage."""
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


EMULATE_DEFAULTS = {
    "restarts": 1,
    "seed": 0,
    "workers": 1,
    "calibrate_set": None,
    "min_finite_fraction": MIN_FINITE_FRACTION,
    "floor_empty": False,
}
"""The fitting options' defaults, which go only with ``--train``.

The options are None in the parsed arguments when not given, which :func:`emulate_form_error`
needs to refuse them with ``--emulator``. ``calibrate_set`` None is the last training set.
"""


def _run_adopt(args: argparse.Namespace) -> int:
    """Run the ``adopt`` stage."""
    try:
        return adopt_command(args.spec, REPO_ROOT, workers=args.workers, timeout_s=args.timeout_s)
    except REFUSED_INPUT_ERRORS as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_FAIL
    except StoreError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ERROR
    except KeyboardInterrupt:
        print(
            "error: interrupted; the binary is adopted only if the store's lineage.json lists it",
            file=sys.stderr,
        )
        return EXIT_ERROR


def emulate_form_error(args: argparse.Namespace) -> str | None:
    """Why the ``emulate`` options are outside its two forms (a refused input), or None.

    The forms are ``--train`` (with the fitting options, and ``--validate`` with ``--fit``) and
    ``--emulator`` (with ``--validate`` and ``--fit``).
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
    """Run the ``emulate`` stage: train (and optionally validate) or validate a stored emulator."""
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
    """Run the ``sensitivity`` stage."""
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
    """Why the ``region`` options are outside their form (a refused input), or None.

    ``--propose-wave``, ``--runs`` and ``--holdout`` go all together or not at all, and the
    posterior's options only with ``--posterior``.
    """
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
    """Run the ``region`` stage."""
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
            allow_unvalidated=args.allow_unvalidated,
        )
    except REFUSED_INPUT_ERRORS as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_FAIL


def _run_benchmark(args: argparse.Namespace) -> int:
    """Run the ``benchmark`` stage."""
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
            width_threshold=args.width_threshold,
            r_threshold=args.r_threshold,
            score_null_fraction=args.score_null_fraction,
            allow_unvalidated=args.allow_unvalidated,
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
    """Run the ``check`` stage."""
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
    """Run the ``confirm`` stage."""
    first, last = args.box
    try:
        return confirm_command(
            args.spec, REPO_ROOT, args.fit, args.benchmark, first, last, timeout_s=args.timeout_s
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
    """Run the ``rescore`` stage."""
    try:
        return rescore_command(
            args.spec,
            REPO_ROOT,
            args.fit,
            args.emulator,
            n=args.n,
            seed=args.seed,
            substeps=args.substeps,
            allow_unvalidated=args.allow_unvalidated,
        )
    except REFUSED_INPUT_ERRORS as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_FAIL
    except (RescoreStopped, StoreError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ERROR


def _run_report(args: argparse.Namespace) -> int:
    """Run the ``report`` stage."""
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


def _run_compare(args: argparse.Namespace) -> int:
    """Run the ``compare`` stage."""
    try:
        return compare_command(
            args.spec,
            REPO_ROOT,
            args.fit,
            a_region=args.a_region,
            b_region=args.b_region,
            out=args.out,
            b_spec=args.b_spec,
            b_fit=args.b_fit,
            b_store=args.b_store,
            a_benchmark=args.a_benchmark,
            b_benchmark=args.b_benchmark,
            a_check=args.a_check,
            b_check=args.b_check,
            a_confirm=args.a_confirm,
            b_confirm=args.b_confirm,
        )
    except REFUSED_INPUT_ERRORS as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_FAIL


def _run_predict(args: argparse.Namespace) -> int:
    """Run the ``predict`` stage."""
    try:
        return predict_command(
            args.spec,
            REPO_ROOT,
            args.fit,
            args.region,
            statistics=args.statistic,
            draws=args.draws,
            seed=args.seed,
            confirm=args.confirm,
            workers=args.workers,
            timeout_s=args.timeout_s,
        )
    except REFUSED_INPUT_ERRORS as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_FAIL
    except StoreError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ERROR
    except KeyboardInterrupt:
        print("error: interrupted (the set and runs stored remain and are reused)", file=sys.stderr)
        return EXIT_ERROR


def _run_plant(args: argparse.Namespace) -> int:
    """Run one of the ``plant`` stages: ``run``, ``points``, ``build`` or ``score``."""
    try:
        if args.plant_stage == "run":
            return plant_run_command(
                args.spec,
                REPO_ROOT,
                args.fit,
                args.rule,
                args.points,
                args.seed,
                args.planted_store,
                args.out,
                [name.strip() for name in args.train.split(",")],
                validate=args.validate,
                workers=args.workers,
                timeout_s=args.timeout_s,
                allow_unvalidated=args.allow_unvalidated,
                settings={
                    "posterior": {"max_steps": args.max_steps},
                    "region": {"seed": args.region_seed},
                },
            )
        if args.plant_stage == "score":
            return score_command(
                args.spec,
                REPO_ROOT,
                args.fit,
                args.truth,
                args.region,
                args.benchmark,
                args.sensitivity,
                args.rule,
                args.points,
                args.point,
                args.out,
            )
        if args.plant_stage == "build":
            return build_command(
                args.spec,
                REPO_ROOT,
                args.fit,
                args.points,
                args.point,
                args.planted_store,
                args.out,
            )
        return points_command(args.spec, REPO_ROOT, args.rule, args.seed, args.out)
    except REFUSED_INPUT_ERRORS as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_FAIL
    except (BenchmarkInterrupted, BenchmarkStopped, StoreError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ERROR
    except KeyboardInterrupt:
        if args.plant_stage != "run":
            raise
        print(
            "error: interrupted; plant run again goes on from its finished steps", file=sys.stderr
        )
        return EXIT_ERROR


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


def _number_or_text(text: str) -> float | str:
    """An argparse type: numeric text as a float, any other text unchanged, so the command that
    uses the value refuses it as a refused input (exit 1) rather than as a usage mistake."""
    try:
        return float(text)
    except ValueError:
        return text


def _store_path(text: str) -> str:
    """The ``--store`` value: any non-empty text."""
    if not text:
        raise argparse.ArgumentTypeError("the store path is empty")
    return text


def _add_allow_unvalidated(parser: argparse.ArgumentParser) -> None:
    """Add ``--allow-unvalidated`` to a stage that needs a validated emulator."""
    parser.add_argument(
        "--allow-unvalidated",
        action="store_true",
        help="run although the fit definition declares a validation criterion and the emulator has "
        "no passing record under it, or a failed one; the override is recorded in the output",
    )


def build_parser() -> argparse.ArgumentParser:
    """Build the argument parser, with one sub-command per stage."""
    parser = argparse.ArgumentParser(prog="mimic-bench.py", description=__doc__.split("\n")[0])
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument(
        "--store",
        type=_store_path,
        metavar="PATH",
        help=f"the run store, in place of the spec's `store:` and the {STORE_ENV} variable "
        "(relative to the working directory); give it before the stage",
    )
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
    adopt = stages.add_parser(
        "adopt",
        help="admit a rebuilt ./mimic to the run store once it reproduces stored runs exactly",
    )
    adopt.add_argument("--spec", type=Path, required=True, help="calibration spec (YAML)")
    adopt.add_argument("--workers", type=int, default=8, help="runs at once (default 8)")
    adopt.add_argument(
        "--timeout-s",
        type=float,
        default=RUN_TIMEOUT_S,
        help=f"seconds one run may take (default {RUN_TIMEOUT_S:g})",
    )
    adopt.set_defaults(handler=_run_adopt)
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
        "--min-finite-fraction",
        type=_number_or_text,
        metavar="F",
        help="the fraction of training rows in which a column must be finite to be supported, in "
        "(0, 1] (default 0.95; --train only; a value other than the default changes the training "
        "identity)",
    )
    emulate.add_argument(
        "--floor-empty",
        action="store_const",
        const=True,
        help="train each empty mass-function bin as a count-floored upper bound, log10(1 / "
        "(volume x width)) with the variance of one object (--train only; changes the training "
        "identity)",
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
    _add_allow_unvalidated(region)
    region.set_defaults(handler=_run_region)

    bench = stages.add_parser(
        "benchmark",
        help="three searches on the real model over the searched parameters' unit cube, started "
        "from the region's posterior draws, each a particle swarm followed by trust-region "
        "polishes of several of its points, every evaluation a stored run, and the best point "
        "with its label, score breakdown and agreement",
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
        "--score-null-fraction",
        type=float,
        default=DEFAULT_SCORE_NULL_FRACTION,
        help="the best scores agree when their spread is at most this fraction, in (0, 1], of "
        "the spread of the searches' start-batch best scores (default "
        f"{DEFAULT_SCORE_NULL_FRACTION:g})",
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
    _add_allow_unvalidated(bench)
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
        help="a benchmark.json (format 3) of the same spec file: its best run",
    )
    check.set_defaults(handler=_run_check)

    confirm = stages.add_parser(
        "confirm",
        help="the benchmark's best point re-run on another box and compared, column by column, "
        "with its run on the spec's box",
    )
    confirm.add_argument("--spec", type=Path, required=True, help="calibration spec (YAML)")
    confirm.add_argument(
        "--fit",
        type=Path,
        help="the fit definition (YAML) the benchmark was run under: it scores both runs "
        "(default the file the benchmark records; its identity must be the benchmark's)",
    )
    confirm.add_argument(
        "--benchmark",
        type=Path,
        required=True,
        help="the benchmark.json (format 3, of the same spec file, held in its store) whose "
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
    _add_allow_unvalidated(rescore)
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
    written.add_argument("--benchmark", type=Path, help="a benchmark.json (format 3)")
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

    compared = stages.add_parser(
        "compare",
        help="two calibrations' stored outputs set side by side, the differences reported with "
        "their noise references and never judged, with no emulator fit and no Mimic run",
    )
    compared.add_argument(
        "--spec", type=Path, required=True, help="calibration spec (YAML), side A's"
    )
    compared.add_argument("--fit", type=Path, required=True, help="fit definition (YAML), side A's")
    compared.add_argument("--b-spec", type=Path, help="side B's calibration spec (default: --spec)")
    compared.add_argument("--b-fit", type=Path, help="side B's fit definition (default: --fit)")
    compared.add_argument(
        "--b-store",
        type=_store_path,
        metavar="PATH",
        help="side B's run store, in place of its spec's `store:` and of the top-level --store "
        f"and {STORE_ENV} (which then serve side A only)",
    )
    for side in ("a", "b"):
        compared.add_argument(
            f"--{side}-region",
            type=Path,
            required=True,
            help=f"side {side.upper()}'s region directory (written by region --posterior)",
        )
        compared.add_argument(
            f"--{side}-benchmark",
            type=Path,
            help=f"side {side.upper()}'s benchmark.json (given for both sides or neither)",
        )
        compared.add_argument(
            f"--{side}-check",
            type=Path,
            help=f"side {side.upper()}'s check.json (given for both sides or neither)",
        )
        compared.add_argument(
            f"--{side}-confirm",
            type=Path,
            help=f"side {side.upper()}'s confirm-<h>.json (given for both sides or neither)",
        )
    compared.add_argument(
        "--out", type=Path, required=True, help="the comparison directory (must not exist)"
    )
    compared.set_defaults(handler=_run_compare)

    predicted = stages.add_parser(
        "predict",
        help="the band an emulator predicts for the statistics over a region's posterior, tested "
        "against real runs at random posterior draws with --confirm, judging nothing",
    )
    predicted.add_argument("--spec", type=Path, required=True, help="calibration spec (YAML)")
    predicted.add_argument("--fit", type=Path, required=True, help="fit definition (YAML)")
    predicted.add_argument(
        "--region",
        type=Path,
        required=True,
        help="a region directory of the store written by region --posterior",
    )
    predicted.add_argument(
        "--statistic",
        action="append",
        default=[],
        help="a spec statistic to predict, repeatable (default: every one with a supported column)",
    )
    predicted.add_argument(
        "--draws",
        type=_count(1),
        default=DEFAULT_DRAWS,
        help=f"posterior draws the band is made from (default {DEFAULT_DRAWS})",
    )
    predicted.add_argument(
        "--seed", type=_count(0), default=0, help="the seed choosing the draws (default 0)"
    )
    predicted.add_argument(
        "--confirm",
        type=_count(1),
        help="run the first K draws on Mimic and state how the runs sit in the band "
        "(at most --draws)",
    )
    predicted.add_argument(
        "--workers",
        type=_count(1),
        default=1,
        help="concurrent runs for --confirm (default 1)",
    )
    predicted.add_argument(
        "--timeout-s",
        type=float,
        default=RUN_TIMEOUT_S,
        help=f"seconds each run may take (default {RUN_TIMEOUT_S:g})",
    )
    predicted.set_defaults(handler=_run_predict)

    planted = stages.add_parser(
        "plant", help="the planted-truth control: run it whole, or choose, build and score truths"
    )
    plant_stages = planted.add_subparsers(dest="plant_stage", required=True, metavar="<stage>")
    control = plant_stages.add_parser(
        "run",
        help="the whole control: every point of a points file built, run, emulated, sampled, "
        "analysed, benchmarked and scored, with one verdict over the points; a rerun goes on "
        "from the finished steps",
    )
    control.add_argument("--spec", type=Path, required=True, help="calibration spec (YAML)")
    control.add_argument("--fit", type=Path, required=True, help="fit definition (YAML)")
    control.add_argument("--rule", type=Path, required=True, help="plant rule file (YAML)")
    control.add_argument(
        "--points", type=Path, required=True, help="points.json (chosen first if it is absent)"
    )
    control.add_argument(
        "--seed", type=_count(0), help="the seed of the points (needed when --points is absent)"
    )
    control.add_argument(
        "--planted-store", type=Path, required=True, help="the run store of planted runs"
    )
    control.add_argument(
        "--out", type=Path, required=True, help="directory of the builds, scores and verdict"
    )
    control.add_argument(
        "--train",
        required=True,
        help="comma-separated design sets of the calibration store to fit the planted emulator on",
    )
    control.add_argument(
        "--validate",
        metavar="SET",
        help="the held-out set the planted emulator is validated on (needed when the fit declares "
        "a validation criterion)",
    )
    control.add_argument(
        "--max-steps",
        type=_count(1),
        default=DEFAULT_MAX_STEPS,
        help=f"each posterior's step limit (default {DEFAULT_MAX_STEPS}); a point whose posterior "
        "does not converge stops the control before its benchmark",
    )
    control.add_argument(
        "--region-seed",
        type=_count(0),
        default=0,
        help="the regions' --seed (default 0); another seed names new regions, so a rerun "
        "samples new posteriors",
    )
    control.add_argument("--workers", type=_count(1), default=8, help="runs at once (default 8)")
    control.add_argument(
        "--timeout-s",
        type=float,
        default=RUN_TIMEOUT_S,
        help=f"seconds one run may take (default {RUN_TIMEOUT_S:g})",
    )
    _add_allow_unvalidated(control)
    control.set_defaults(handler=_run_plant)
    points = plant_stages.add_parser(
        "points",
        help="choose by a rule and a seed the parameter vectors truths will be planted at, "
        "running nothing",
    )
    points.add_argument("--spec", type=Path, required=True, help="calibration spec (YAML)")
    points.add_argument("--rule", type=Path, required=True, help="plant rule file (YAML)")
    points.add_argument(
        "--seed", type=_count(0), required=True, help="the seed of the Sobol candidates"
    )
    points.add_argument("--out", type=Path, required=True, help="points.json (must not exist)")
    points.set_defaults(handler=_run_plant)
    built = plant_stages.add_parser(
        "build",
        help="store a chosen point as a proposed set in a planted store and, once it has run, "
        "write the planted spec, fit and truth",
    )
    built.add_argument("--spec", type=Path, required=True, help="calibration spec (YAML)")
    built.add_argument("--fit", type=Path, required=True, help="fit definition (YAML)")
    built.add_argument("--points", type=Path, required=True, help="points.json of plant points")
    built.add_argument("--point", required=True, help="the point's label in the file (P1, ...)")
    built.add_argument(
        "--planted-store",
        type=Path,
        required=True,
        help="the run store of planted runs (never the spec's store, nor inside it)",
    )
    built.add_argument(
        "--out",
        type=Path,
        required=True,
        help="directory for spec.yaml, fit.yaml and truth.yaml (must not exist)",
    )
    built.set_defaults(handler=_run_plant)
    scored = plant_stages.add_parser(
        "score",
        help="state from a rule's gates whether a planted calibration's stored outputs recovered "
        "its truth",
    )
    scored.add_argument("--spec", type=Path, required=True, help="the planted spec (YAML)")
    scored.add_argument("--fit", type=Path, required=True, help="the planted fit (YAML)")
    scored.add_argument(
        "--truth", type=Path, required=True, help="the truth file region --truth read"
    )
    scored.add_argument(
        "--region",
        type=Path,
        required=True,
        help="the region directory with its posterior (region --posterior --truth)",
    )
    scored.add_argument("--benchmark", type=Path, required=True, help="the benchmark.json")
    scored.add_argument(
        "--sensitivity", type=Path, required=True, help="the emulator's sensitivity analysis"
    )
    scored.add_argument(
        "--rule", type=Path, required=True, help="the plant rule file that drew the points"
    )
    scored.add_argument("--points", type=Path, required=True, help="points.json of plant points")
    scored.add_argument("--point", required=True, help="the point's label in the file (P1, ...)")
    scored.add_argument(
        "--out",
        type=Path,
        required=True,
        help="plant-score.json (must not exist; outside the store)",
    )
    scored.set_defaults(handler=_run_plant)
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
    previous = os.environ.get(STORE_ENV)
    if args.store is not None:
        os.environ[STORE_ENV] = args.store
    try:
        return args.handler(args)
    except STAGE_ERRORS as exc:
        print(f"error: {exc}", file=sys.stderr)
    except OSError as exc:
        print(f"error: {exc.filename or ''}: {exc.strerror}", file=sys.stderr)
    except Exception:  # never 1, which means a refused input
        print(f"error: internal error:\n{traceback.format_exc()}", file=sys.stderr, end="")
    finally:
        if previous is None:
            os.environ.pop(STORE_ENV, None)
        else:
            os.environ[STORE_ENV] = previous
    return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main())
