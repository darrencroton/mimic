"""Command-line entry point of the bench: ``mimic-bench.py <stage>``.

Stages:
    design          Write the design table of a spec: ``design --spec <spec> --out <file.csv>``.
    capture         Run the evaluations of a design with the ``./mimic`` of the repository the
                    bench lives in, verify each and record its counts:
                    ``capture --spec <spec> --sets <names> --out <dir> [--workers 8]
                    [--timeout-s 120] [--design <csv>]``. ``--sets`` is comma-separated and
                    required for the spec's design; with ``--design`` it filters the CSV's rows
                    by set label, and every row runs when it is omitted.
    select-outputs  Print the core and exploratory outputs the spec's rule gives for a pilot
                    capture, with the per-bin counts behind them: ``select-outputs --spec <spec>
                    --capture <dir>``. It writes nothing.
    analyse         Fit the candidate emulators to a capture, judge them on its holdout and
                    write the verdict and tables: ``analyse --spec <spec> --capture <dir>
                    --out <dir>``; exits 0, 1 or 2 for a verdict of pass, fail or error.
    run             Make every row of a calibration spec's design set a verified run reduced
                    under the spec's reducer set, in the spec's run store, running ``./mimic``
                    only for what the store lacks: ``run --spec <calibration spec> --set <name>
                    [--workers 8] [--timeout-s 900] [--keep N] [--retry-failed]``
                    (:mod:`mimic_bench.store`). It first prints the run-file keys the spec holds
                    at the template's values. A key that failed before is reported and skipped
                    unless ``--retry-failed`` re-runs it as a new attempt.
    emulate         Fit the multi-output emulator to the store's verified runs of the named
                    design sets, reduced under the spec's reducer set, and save it in the store:
                    ``emulate --spec <calibration spec> --train <set>[,<set>] [--restarts 1]
                    [--seed 0] [--workers 1]`` (:mod:`mimic_bench.multi_emulator`). It prints the
                    emulator id and the supported and unsupported columns.

Exit status is 0 on success, 1 when a stage's verdict is a fail (stages that give one) and 2
on an error: an invalid spec, design or constraint table, an unreadable or altered file, a
usage mistake, an interrupted capture, or any unexpected exception (``error: internal error:``
and the traceback on stderr). ``run`` exits 0 when every row has a verified, reduced run; 1 for
a refused input, which stops the command before any run (an invalid calibration spec or parameter
metadata, a refused extension file, a design set name that is not one safe path component, a
stored design that differs from the rebuilt one or an unknown set, a locked store); 2 otherwise (a
failed run or reduction, a failed key skipped without ``--retry-failed``, a failed check of the
trees, executable, template, simulation metadata or helpers before or during the command, a commit
or version mismatch, an interruption). ``emulate`` exits 0 when the emulator is fitted and saved; 1
for a refused input (an invalid calibration spec or parameter metadata, a refused extension file or
column transform, an unknown or unstored design set or a stored design that differs from the
spec's, a statistic without a column transform, no usable run or no supported column, a seed
outside 0 to 2**32 - 1, a store that does not exist, a store locked when the training data is
read); 2 otherwise (a usage mistake, SIGINT or SIGTERM while waiting for a store lock another
command took during the fit, so the fitted emulator is not saved, an unexpected exception).
"""

from __future__ import annotations

import argparse
import sys
import traceback
from pathlib import Path
from typing import Callable, Sequence

from mimic_bench import __version__
from mimic_bench.analyse import AnalyseError, run_analyse
from mimic_bench.calibration_spec import CalibrationSpecError
from mimic_bench.capture import (
    CaptureError,
    format_selection,
    run_capture,
    select_from_capture,
)
from mimic_bench.constraints import ConstraintError
from mimic_bench.design import DesignError, SobolDesignError, build_design, write_design
from mimic_bench.extensions import ExtensionError
from mimic_bench.manifest import ManifestError
from mimic_bench.metadata import MetadataError
from mimic_bench.multi_emulator import EmulatorError, emulate_command
from mimic_bench.provenance import read_spec_inputs
from mimic_bench.runfile import RunFileError
from mimic_bench.spec import SpecError, load_spec
from mimic_bench.statistics import StatisticError
from mimic_bench.store import RUN_TIMEOUT_S, StoreError, StoreLockedError, run_command
from mimic_bench.training import TrainingError

REPO_ROOT = Path(__file__).resolve().parents[3]
"""The Mimic repository this package lives in (``bench/mimic-bench/mimic_bench/cli.py`` is three
levels down); never the working directory."""

EXIT_OK = 0
EXIT_FAIL = 1
EXIT_ERROR = 2


def _run_design(args: argparse.Namespace) -> int:
    """Run the ``design`` stage: load and validate the spec, then write its design table."""
    spec = load_spec(args.spec)
    rows = build_design(spec)
    write_design(rows, spec, args.out)
    print(f"wrote {len(rows)} rows to {args.out}")
    return EXIT_OK


STAGE_ERRORS = (
    SpecError,
    ConstraintError,
    DesignError,
    ManifestError,
    RunFileError,
    StatisticError,
    CaptureError,
    AnalyseError,
)
"""Errors a stage reports as ``error: <message>`` and exit status 2."""


def _run_capture(args: argparse.Namespace) -> int:
    """Run the ``capture`` stage; a capture that cannot start exits 2 having written nothing."""
    sets = None
    if args.sets is not None:
        sets = [name.strip() for name in args.sets.split(",") if name.strip()]
    status = run_capture(
        args.spec,
        REPO_ROOT,
        sets,
        args.out,
        workers=args.workers,
        timeout_s=args.timeout_s,
        design_path=args.design,
    )
    verdict = "complete" if status == EXIT_OK else "FAILED (see runs.csv)"
    print(f"capture {verdict}: {args.out}")
    return status


def _run_select_outputs(args: argparse.Namespace) -> int:
    """Run the ``select-outputs`` stage: print the rule's result for a pilot capture."""
    selections = select_from_capture(read_spec_inputs(args.spec), args.capture)
    print(format_selection(selections), end="")
    return EXIT_OK


def _run_analyse(args: argparse.Namespace) -> int:
    """Run the ``analyse`` stage; an output directory that exists is refused, writing nothing."""
    return run_analyse(args.spec, args.capture, args.out)


REFUSED_INPUT_ERRORS = (
    CalibrationSpecError,
    ExtensionError,
    MetadataError,
    SobolDesignError,
    StoreLockedError,
    TrainingError,
    EmulatorError,
)
"""Errors the ``run`` and ``emulate`` stages report as ``error: <message>`` and exit status 1: an
input the user can fix (only those stages raise them; an
:class:`~mimic_bench.extensions.ExtensionError` is a refused extension file or a component breaking
its contract, raised as a spec is loaded or a column transform is called; a
:class:`~mimic_bench.training.TrainingError` or
:class:`~mimic_bench.multi_emulator.EmulatorError` is training data or an emulator that cannot be
made as asked)."""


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


def _run_emulate(args: argparse.Namespace) -> int:
    """Run the ``emulate`` stage: fit and save the emulator of the named design sets."""
    sets = [name.strip() for name in args.train.split(",")]
    try:
        return emulate_command(
            args.spec,
            REPO_ROOT,
            sets,
            restarts=args.restarts,
            seed=args.seed,
            workers=args.workers,
        )
    except REFUSED_INPUT_ERRORS as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_FAIL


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
    design = stages.add_parser("design", help="write the design table of a spec")
    design.add_argument("--spec", type=Path, required=True, help="campaign spec (YAML)")
    design.add_argument("--out", type=Path, required=True, help="design table to write (CSV)")
    design.set_defaults(handler=_run_design)
    capture = stages.add_parser("capture", help="run, verify and count a spec's evaluations")
    capture.add_argument("--spec", type=Path, required=True, help="campaign spec (YAML)")
    capture.add_argument(
        "--sets",
        help="comma-separated design sets, e.g. 'pilot' or 'train,holdout' (with --design: set "
        "labels to keep, all rows when omitted)",
    )
    capture.add_argument(
        "--out", type=Path, required=True, help="capture directory (must not exist)"
    )
    capture.add_argument("--workers", type=int, default=8, help="runs at once (default 8)")
    capture.add_argument(
        "--timeout-s", type=float, default=120.0, help="seconds one run may take (default 120)"
    )
    capture.add_argument(
        "--design", type=Path, help="design CSV to run instead of the spec's design"
    )
    capture.set_defaults(handler=_run_capture)
    select = stages.add_parser(
        "select-outputs", help="print the core and exploratory outputs of a pilot capture"
    )
    select.add_argument("--spec", type=Path, required=True, help="campaign spec (YAML)")
    select.add_argument("--capture", type=Path, required=True, help="pilot capture directory")
    select.set_defaults(handler=_run_select_outputs)
    analyse = stages.add_parser(
        "analyse", help="fit, judge and write the verdict for a train and holdout capture"
    )
    analyse.add_argument("--spec", type=Path, required=True, help="campaign spec (YAML)")
    analyse.add_argument("--capture", type=Path, required=True, help="capture directory")
    analyse.add_argument(
        "--out", type=Path, required=True, help="analysis directory (must not exist)"
    )
    analyse.set_defaults(handler=_run_analyse)
    run = stages.add_parser(
        "run", help="run, verify and reduce a calibration design set into the run store"
    )
    run.add_argument("--spec", type=Path, required=True, help="calibration spec (YAML)")
    run.add_argument("--set", required=True, help="the spec's design set to run")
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
        "reported, skipped and counted, and run exits 2",
    )
    run.set_defaults(handler=_run_run)
    emulate = stages.add_parser(
        "emulate", help="fit and save the multi-output emulator of a store's design sets"
    )
    emulate.add_argument("--spec", type=Path, required=True, help="calibration spec (YAML)")
    emulate.add_argument(
        "--train", required=True, help="comma-separated design sets to train on, e.g. 'design'"
    )
    emulate.add_argument(
        "--restarts",
        type=_count(0),
        default=1,
        help="optimiser restarts per column beyond the first (default 1)",
    )
    emulate.add_argument(
        "--seed", type=_count(0), default=0, help="seed of the restarts, 0 to 2**32 - 1 (default 0)"
    )
    emulate.add_argument(
        "--workers", type=_count(1), default=1, help="processes fitting columns (default 1)"
    )
    emulate.set_defaults(handler=_run_emulate)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run a stage and return its exit status.

    Args:
        argv: The command line without the program name; ``sys.argv[1:]`` when None.

    Returns:
        The stage's status: 0 on success, 1 for a verdict of fail, 2 on any error, an
        unexpected exception included. A usage mistake exits 2 through argparse.
    """
    args = build_parser().parse_args(argv)
    try:
        return args.handler(args)
    except STAGE_ERRORS as exc:
        print(f"error: {exc}", file=sys.stderr)
    except OSError as exc:
        print(f"error: {exc.filename or ''}: {exc.strerror}", file=sys.stderr)
    except Exception:  # never 1, which means "fail" in this contract
        print(f"error: internal error:\n{traceback.format_exc()}", file=sys.stderr, end="")
    return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main())
