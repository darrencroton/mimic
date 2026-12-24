#!/usr/bin/env python3
"""Make the ladder's run files, runs, tables and figures with one command.

Usage::

    python experiments/lab-ladder/ladder.py all --work DIR --product DIR --figures DIR
                                                [--box BOX ...] [--jobs N] [--dry-run]

``all`` carries out these steps, in order, for the boxes named (default: every box of
``ladder.yaml``)::

    generate         generate.py            write the run files
    check-runfiles   checks.py              last-rung-is-shipped, one-group-apart, join-control
    link             drive.py link          when the work link is absent
    build            drive.py build         the pairs whose build cannot be kept
    run              drive.py run           every run file of a box, one box after another
    check-runs       checks.py              verify-run, no-stellar-mass and same-content
    reduce           reduce.py all          the tables
    draw             plot.py                the figures

Each step is the command named, run as a subprocess from the repository root by the interpreter
that runs this script. The first step that fails stops the command. A check step makes all its
checks before it fails, and the verdicts made so far are kept in ``checks.json`` in the work
directory.

Before anything runs, everything that would stop the command later and can be seen now is looked
for and reported: a missing directory, link or Python module, an output already there, a file that
does not belong among the run files, a run or build in the work directory that the driver would
refuse, any other run there that the reducer would, and a ladder whose boxes, packages or rungs the
reducer cannot place. Nothing is ever moved or deleted:
``README.md``, beside this script, says what to do about each. ``--dry-run`` reports the same and
prints the commands, and changes nothing.

Exit status: 0 when every step passed (for ``--dry-run``, when nothing would stop the command); 2
for a refusal before the first step; 1 when a check did not pass; a failed step's own status, which
is 2 when the driver or the reducer itself refuses; 128 plus the signal number after an interrupt,
which is passed on to the command running. A refusal before the first step prints ``refused:``
lines, and a step that stops the command prints ``stopped at step N of 8, NAME:`` and the reason, so
standard error tells the two apart.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import shlex
import shutil
import subprocess
import sys
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from importlib.util import find_spec
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
DEFAULT_ROOT = HERE.parent.parent

# The modules the steps import, by import name, and the name pip knows each by.
MODULES = {"yaml": "PyYAML", "numpy": "numpy", "h5py": "h5py", "matplotlib": "matplotlib"}
MISSING = [name for name in MODULES if find_spec(name) is None]

# Paths relative to the repository root, where every command runs.
LAB = "experiments/lab-ladder"
README = f"{LAB}/README.md"

# The README's sections that the refusals name.
NEEDS = "What you need"
CLEAR_RUN = "Clearing a run"
EXTRA_FILE = "Clearing an extra run file"
CONTINUE = "Continuing after a failed reduce or draw step"

# The exit status checks.py gives with each verdict.
VERDICT_STATUS = {"pass": 0, "fail": 1, "error": 2}

Pair = tuple[str, str]

if "yaml" not in MISSING:  # generate.py, and so drive.py, cannot be imported without it
    sys.path.insert(0, str(HERE))
    sys.dont_write_bytecode = True  # a dry run leaves no file, not even a compiled module

    import drive
    import generate
    import yaml

    if not MISSING:  # the reducer's grid needs numpy and h5py too
        import reduce

    @dataclass(frozen=True)
    class WorkContext(drive.Context):
        """The driver's context for a work directory that the work link need not reach yet."""

        directory: Path

        def work(self) -> Path:
            """Return the work directory itself."""
            return self.directory


@dataclass(frozen=True)
class Places:
    """The directories one invocation uses, as absolute paths."""

    root: Path
    work: Path
    product: Path
    figures: Path


@dataclass
class Step:
    """One step: the commands it runs, as arguments to the interpreter, and what it says first."""

    name: str
    commands: list[list[str]]
    is_check: bool = False
    note: str = ""


@dataclass
class Plan:
    """What an invocation would do: its steps, what stops it, and what the user should know."""

    boxes: list[str] = field(default_factory=list)
    steps: list[Step] = field(default_factory=list)
    refusals: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def see(section: str) -> str:
    """Name a section of the README."""
    return f'see "{section}" in {README}'


# ---------------------------------------------------------------------------------------------
# What can be refused before anything runs
# ---------------------------------------------------------------------------------------------


def module_refusals() -> list[str]:
    """Refuse an interpreter that lacks a module some step imports."""
    if not MISSING:
        return []
    packages = " ".join(MODULES[name] for name in MISSING)
    return [
        f"{sys.executable} has no module {', '.join(MISSING)}: install it with "
        f"`python -m pip install {packages}`, or use an interpreter that has it ({see(NEEDS)})"
    ]


def directory_refusals(places: Places) -> list[str]:
    """Refuse a work, product or figures directory, or a work link, that cannot be used."""
    refusals = []
    link = places.root / LAB / "work"
    if not places.work.is_dir():
        refusals.append(
            f"--work {places.work} is not an existing directory: make it first ({see(NEEDS)})"
        )
    elif link.is_symlink() and Path(os.path.realpath(link)) != places.work:
        refusals.append(
            f"the work link {LAB}/work points at {os.readlink(link)}, not at --work "
            f"{places.work}: name that directory, or point the link at this one with "
            f"`drive.py link --work DIR --replace` ({see(NEEDS)})"
        )
    if os.path.lexists(link) and not link.is_symlink():
        refusals.append(f"{LAB}/work is not a link: move it away by hand ({see(NEEDS)})")
    for option, path in (("--product", places.product), ("--figures", places.figures)):
        if os.path.lexists(path) and not path.is_dir():
            refusals.append(f"{option} {path} is not a directory ({see(NEEDS)})")
    if os.path.lexists(places.product / "tables"):
        refusals.append(
            f"--product {places.product} already holds tables: move them to an archive, or name "
            f"another directory ({see(CONTINUE)})"
        )
    if places.figures.is_dir() and any(places.figures.iterdir()):
        refusals.append(
            f"--figures {places.figures} is not empty: move what it holds to an archive, or name "
            f"another directory ({see(CONTINUE)})"
        )
    return refusals


def extra_file_refusals(files: Iterable[str], runfiles: Path) -> list[str]:
    """Refuse each file among the run files that generate.py would not write, as it would itself.

    Args:
        files: The run files generate.py writes, relative to `runfiles`.
        runfiles: The run-file directory.
    """
    return [
        f"{LAB}/runfiles/{extra} is not a run file of the ladder, and generate.py fails on it: "
        f"move it to archive/ by hand ({see(EXTRA_FILE)})"
        for extra in sorted(generate.existing_files(runfiles) - set(files))
    ]


def snapshot_refusals(root: Path, boxes: Iterable[str]) -> list[str]:
    """Refuse a box whose ``simulations/<box>/snapshots`` does not lead to a directory."""
    return [
        f"simulations/{box}/snapshots is missing or leads to no directory: make it a link to the "
        f"directory of the box's tree files ({see(NEEDS)})"
        for box in boxes
        if not (root / "simulations" / box / "snapshots").is_dir()
    ]


# ---------------------------------------------------------------------------------------------
# The builds and runs already there
# ---------------------------------------------------------------------------------------------


def free_space(work: Path) -> str:
    """Say how much space the work directory's file system has free, in GB of 1e9 bytes."""
    try:
        free = shutil.disk_usage(work).free
    except OSError:
        return "the work directory's free space cannot be read"
    return f"{free / 1e9:.1f} GB free in the work directory"


def package_of(text: str) -> str:
    """Return the model package a run file's text names."""
    return str(yaml.safe_load(text)["model"]["name"])


def refuse_run(directory: Path, fault: str) -> str:
    """Say why a run directory stops the command, and what to do about it."""
    return (
        f"the run directory {directory} is {fault}: move it to archive/ by hand ({see(CLEAR_RUN)})"
    )


def inspect_runs(
    ctx: WorkContext, texts: dict[str, str], builds: dict[Pair, str | None]
) -> tuple[list[str], dict[str, int]]:
    """Look at the run directory of every run file, before the driver does.

    Each is judged by the driver's own rule (:func:`drive.existing_run_faults`), against the run
    file generate.py would write now and the executable of its pair's build; the executable is
    not judged when that build is to be made again, which is refused on its own.

    Args:
        ctx: The driver's context for the work directory.
        texts: The run files, ``<box>/<run name>`` to text, as generate.py would write them now.
        builds: Why each pair needs building; None for one whose build is kept.

    Returns:
        The refusals, and how many complete runs each box has.
    """
    refusals = []
    complete: dict[str, int] = {}
    made_by: dict[Pair, list[str]] = {pair: [] for pair in builds}
    for label, text in texts.items():
        box = label.split("/")[0]
        pair = (package_of(text), box)
        directory = ctx.work() / "runs" / label
        if not os.path.lexists(directory):
            continue
        kept = builds[pair] is None
        build = drive.read_record(ctx.build_dir(*pair) / "build.json") if kept else None
        state, faults = drive.existing_run_faults(
            directory,
            drive.sha256_text(text),
            (build or {}).get("executable_sha256"),
            judge_executable=kept,
        )
        if state == "complete":
            complete[box] = complete.get(box, 0) + 1
            made_by[pair].append(str(directory))
        if faults:
            refusals.append(refuse_run(directory, "; ".join(faults)))
    for pair, directories in made_by.items():
        if builds[pair] is not None and directories:
            refusals.append(
                f"{':'.join(pair)} needs building ({builds[pair]}), and a new executable would "
                "make the driver refuse the complete runs of the old one: first move these run "
                f"directories to archive/ by hand ({see(CLEAR_RUN)}): {', '.join(directories)}"
            )
    return refusals, complete


def _broken_link(path: Path) -> str:
    """Refuse a link under ``runs/`` that leads to no directory, as the reducer does."""
    return (
        f"{path} is a link to no directory, and the reducer refuses the product with it: move it "
        f"to archive/ by hand ({see(CLEAR_RUN)})"
    )


def _reducer_refusals(box: Path, grid: Any) -> tuple[list[str], list[str]]:
    """Read a box this invocation does not select the way the reducer will read it.

    Every directory of the box but a shipped control (``shipped-*``), which the reducer passes
    over, is read with ``reduce.read_ladder_run``, which accepts a rung and the join control, and
    a link to no directory is refused, as ``reduce.find_runs`` does; each ``reduce.Refusal``
    becomes a refusal here.

    Returns:
        The refusals, and the labels of the runs the reducer accepts.
    """
    refusals, accepted = [], []
    try:
        entries = sorted(box.iterdir())
    except OSError as err:
        return [f"{box} cannot be listed ({err}), and the reducer refuses the product"], []
    for entry in entries:
        if entry.name.startswith(reduce.CONTROL_PREFIX):
            continue
        if entry.is_dir():
            try:
                reduce.read_ladder_run(entry, grid)
            except reduce.Refusal as err:
                refusals.append(
                    f"{err}: the reducer refuses the product with the run directory {entry}, so "
                    f"move it to archive/ by hand ({see(CLEAR_RUN)})"
                )
            else:
                accepted.append(f"{box.name}/{entry.name}")
        elif entry.is_symlink():
            refusals.append(_broken_link(entry))
    return refusals, accepted


def inspect_other_runs(
    ctx: WorkContext, planned: Iterable[str], boxes: Iterable[str], grid: Any
) -> tuple[list[str], list[str]]:
    """Look at every run directory that this invocation would not make: the reducer gets it too.

    Under ``runs/``, a directory that is no box of the ladder, and a link to no directory, are
    refused, as the reducer refuses the product for them. A box this invocation does not select
    is read as the reducer will read it (:func:`_reducer_refusals`). In a box it selects, whose
    runs are still to be made, a directory that is no run of the ladder's grid (a rung or the join
    control; a shipped control, ``shipped-*``, aside) is refused whatever its state, and any other
    run that is not complete; of a complete run, which run file and which build made it is not
    judged, and a complete shipped control is passed over, as the reducer passes it over.

    Args:
        ctx: The driver's context for the work directory.
        planned: The run files of the boxes named, each ``<box>/<run name>``.
        boxes: The boxes this invocation selects.
        grid: The reducer's grid of the ladder (``reduce.grid_of``); None when it cannot be made,
            and then only the states are judged.

    Returns:
        The refusals, and the labels of the complete runs that this invocation does not make and
        the reducer reads.
    """
    refusals: list[str] = []
    complete: list[str] = []
    prefix = "shipped-"
    selected = set(boxes)
    runs = ctx.work() / "runs"
    for box in sorted(runs.iterdir()) if runs.is_dir() else []:
        if box.name.startswith(prefix):
            continue
        if box.is_symlink() and not box.is_dir():
            refusals.append(_broken_link(box))
            continue
        if not box.is_dir():
            continue
        if grid is not None and box.name not in grid.boxes:
            refusals.append(
                f"the directory {box} is no box of the ladder, and the reducer refuses the "
                f"product: move it to archive/ by hand ({see(CLEAR_RUN)})"
            )
            continue
        if grid is not None and box.name not in selected:
            found, accepted = _reducer_refusals(box, grid)
            refusals += found
            complete += accepted
            continue
        for directory in sorted(box.iterdir()):
            label = f"{box.name}/{directory.name}"
            if label in planned:
                continue
            if directory.is_symlink() and not directory.is_dir():
                refusals.append(_broken_link(directory))
                continue
            if not directory.is_dir():
                continue
            state, _ = drive.inspect_dir(directory)
            if grid is not None and not directory.name.startswith(prefix):
                if directory.name not in grid.runs:
                    refusals.append(
                        refuse_run(
                            directory,
                            f"{state}, of no run of the ladder (a rung or the join control), "
                            "and the reducer refuses the product",
                        )
                    )
                    continue
            if state != "complete":
                refusals.append(refuse_run(directory, state))
            elif not directory.name.startswith(prefix):
                complete.append(label)
    return refusals, complete


# ---------------------------------------------------------------------------------------------
# The plan
# ---------------------------------------------------------------------------------------------


def runfile_checks(ladder: dict[str, Any], boxes: Iterable[str]) -> list[list[str]]:
    """List the checks of the run files, as arguments to checks.py.

    Each box has the two checks of each package, then, when the ladder has a join control, the
    check of the join control's run file.
    """
    checks = []
    for box in boxes:
        checks += [
            [check, package, box]
            for package in ladder["packages"]
            for check in ("last-rung-is-shipped", "one-group-apart")
        ]
        if "join_control" in ladder:
            checks.append(["join-control", box])
    return checks


def run_checks(
    ladder: dict[str, Any], boxes: Iterable[str], texts: dict[str, str], empty_rung: str | None
) -> list[list[str]]:
    """List the checks of the runs, as arguments to checks.py: every run file's, run or not.

    Args:
        ladder: The ladder.
        boxes: The boxes named.
        texts: The run files, ``<box>/<run name>`` to text.
        empty_rung: The ladder's empty rung, which is checked for stars on every box whatever its
            run file holds; None when the ladder has none.
    """
    checks = []
    for box in boxes:
        labels = [label for label in texts if label.startswith(f"{box}/")]
        checks += [["verify-run", f"{LAB}/work/runs/{label}"] for label in labels]
        if f"{box}/{empty_rung}" in labels:
            checks.append(["no-stellar-mass", f"{LAB}/work/runs/{box}/{empty_rung}"])
        for package, spec in ladder["packages"].items():
            control = f"{box}/shipped-{package}"
            if control in texts:
                last = f"{box}/{spec['rungs'][-1]['name']}"
                outputs = [f"{LAB}/work/runs/{label}/output" for label in (last, control)]
                checks.append(["same-content", *outputs, "--control"])
    return checks


def make_plan(places: Places, boxes: Sequence[str], jobs: int) -> Plan:
    """Work out the steps and everything that would stop them, changing nothing.

    Args:
        places: The directories to use.
        boxes: The boxes named; none for every box of the ladder.
        jobs: Runs, and reductions, side by side.
    """
    plan = Plan(refusals=directory_refusals(places) + module_refusals())
    if "yaml" in MISSING:
        plan.refusals.append("without yaml the ladder, the runs and the builds cannot be looked at")
        return plan
    root = places.root
    try:
        ladder = generate.load_ladder(root / LAB / "ladder.yaml")
        files = generate.build_runfiles(ladder, root)
    except generate.LadderError as err:
        plan.refusals.append(f"the run files cannot be worked out: {err}")
        return plan
    grid = None
    if not MISSING:
        try:
            grid = reduce.grid_of(ladder)
        except reduce.Refusal as err:
            plan.refusals.append(f"the reducer cannot place the ladder's runs: {err}")
    unknown = [box for box in boxes if box not in ladder["boxes"]]
    if unknown:
        plan.refusals.append(f"no box named {unknown}; the boxes are {list(ladder['boxes'])}")
        return plan
    plan.boxes = [box for box in ladder["boxes"] if not boxes or box in boxes]
    plan.refusals += snapshot_refusals(root, plan.boxes)
    plan.refusals += extra_file_refusals(files, root / LAB / "runfiles")

    texts = {
        name.removesuffix(".yaml"): text
        for name, text in files.items()
        if name.split("/")[0] in plan.boxes
    }
    ctx = WorkContext(root, places.work)
    pairs = [(package, box) for box in plan.boxes for package in ladder["packages"]]
    builds = {
        pair: drive.why_rebuild(ctx, *pair, drive.present_toolchain(root, *pair)) for pair in pairs
    }
    refusals, complete = inspect_runs(ctx, texts, builds)
    other_refusals, unchecked = inspect_other_runs(ctx, texts, plan.boxes, grid)
    plan.refusals += refusals + other_refusals
    if unchecked:
        plan.warnings.append(
            "the work directory holds complete runs that this invocation does not make, and they "
            f"will enter the tables and figures unchecked: {', '.join(unchecked)}. For a run of "
            "a box not named, name its box too or use another work directory; move one that no "
            f"run file has the name of to archive/ by hand ({see(CLEAR_RUN)})"
        )
    needed = [pair for pair in pairs if builds[pair] is not None]
    if needed and drive.source_differs(root, "HEAD") != 0:
        plan.warnings.append(
            f"a tracked file outside {LAB}/ is modified, so the builds made now will not be kept "
            f"by a later invocation, nor the runs made with them: commit first ({see(NEEDS)})"
        )

    def script(name: str, *arguments: str) -> list[str]:
        return [f"{LAB}/{name}", *arguments]

    has_link = ctx.link.is_symlink()
    build = [word for pair in needed for word in ("--pair", ":".join(pair))]
    done = ", ".join(
        f"{complete.get(box, 0)} of {sum(label.startswith(f'{box}/') for label in texts)} on {box}"
        for box in plan.boxes
    )
    plan.steps = [
        Step("generate", [script("generate.py")]),
        Step(
            "check-runfiles",
            [script("checks.py", *check) for check in runfile_checks(ladder, plan.boxes)],
            is_check=True,
        ),
        Step(
            "link",
            [] if has_link else [script("drive.py", "link", "--work", str(places.work))],
            note="the work link is there" if has_link else "",
        ),
        Step(
            "build",
            [script("drive.py", "build", *build)] if needed else [],
            note="; ".join(f"{':'.join(pair)}: {builds[pair] or 'kept'}" for pair in pairs),
        ),
        Step(
            "run",
            [script("drive.py", "run", "--box", box, "--jobs", str(jobs)) for box in plan.boxes],
            note=f"complete already, and skipped: {done}; {free_space(places.work)}",
        ),
        Step(
            "check-runs",
            [
                script("checks.py", *check)
                for check in run_checks(
                    ladder, plan.boxes, texts, None if grid is None else grid.empty_rung
                )
            ],
            is_check=True,
        ),
        Step(
            "reduce",
            [
                script(
                    "reduce.py",
                    *("all", "--runs", f"{LAB}/work/runs"),
                    *("--out", str(places.product), "--jobs", str(jobs)),
                )
            ],
        ),
        Step(
            "draw",
            [script("plot.py", "--product", str(places.product), "--figures", str(places.figures))],
        ),
    ]
    return plan


# ---------------------------------------------------------------------------------------------
# Carrying the plan out
# ---------------------------------------------------------------------------------------------


def say(text: str) -> None:
    """Print a line at once, so that it keeps its place among the commands' own output."""
    print(text, flush=True)


def call(
    arguments: Sequence[str], root: Path, control: drive.Control, capture: bool = False
) -> tuple[int, str]:
    """Run one command to its end, passing on to it each signal this process receives.

    The command has its own process group, so that a terminal's interrupt reaches it once, from
    here, and the driver has the time it takes to stop and record its runs.

    Args:
        arguments: A script and its arguments, for the interpreter that runs this one.
        root: The repository root, where the command runs.
        control: The signals received.
        capture: Return the standard output instead of showing it.

    Returns:
        The exit status (128 plus the signal number when a signal ended it) and the output.
    """
    process = subprocess.Popen(
        [sys.executable, *arguments],
        cwd=root,
        env={**os.environ, "PYTHONUNBUFFERED": "1"},
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE if capture else None,
        encoding="utf-8",
        errors="replace",
        start_new_session=True,
    )
    passed_on = 0
    while True:
        try:
            output, _ = process.communicate(timeout=drive.POLL_SECONDS)
            break
        except subprocess.TimeoutExpired:
            pass
        received = int(control.stop.is_set()) + int(control.force.is_set())
        if received > passed_on:
            passed_on = received
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(process.pid, control.signum)
    status = process.returncode
    return (128 - status if status < 0 else status), output or ""


def read_verdict(arguments: Sequence[str], status: int, output: str) -> dict[str, Any]:
    """Return the JSON object a check printed, or an ``error`` when it printed no usable one."""
    try:
        result = json.loads(output)
    except ValueError:
        result = None
    if isinstance(result, dict) and isinstance(result.get("verdict"), str):
        if VERDICT_STATUS.get(result["verdict"]) == status:
            return result
    return {
        "check": arguments[0].replace("-", "_"),
        "subject": {"arguments": list(arguments[1:])},
        "verdict": "error",
        "reasons": [f"checks.py exited with status {status} and no verdict that agrees with it"],
        "differences": [],
    }


def make_checks(
    step: Step, root: Path, control: drive.Control, verdicts: list[dict[str, Any]]
) -> int:
    """Make every check of a step, adding to `verdicts`; return how many did not pass."""
    failed = 0
    for command in step.commands:
        if control.stop.is_set():
            break
        arguments = command[1:]
        result = read_verdict(arguments, *call(command, root, control, capture=True))
        if control.stop.is_set():
            break  # the check was interrupted: what it returned is no verdict
        verdicts.append(result)
        say(f"{result['verdict']:5}  {' '.join(arguments)}")
        if result["verdict"] != "pass":
            failed += 1
            for reason in result.get("reasons") or ["no reason given"]:
                say(f"       {reason}")
    return failed


def carry_out(plan: Plan, places: Places, control: drive.Control) -> int:
    """Run the steps until one fails; return the exit status."""
    verdicts: list[dict[str, Any]] = []
    for number, step in enumerate(plan.steps, 1):
        title = f"step {number} of {len(plan.steps)}, {step.name}"
        say(f"== {title}" + (f" ({step.note})" if step.note else ""))
        status, why = 0, ""
        if step.is_check:
            failed = make_checks(step, places.root, control, verdicts)
            record = places.work / "checks.json"
            drive.write_json_atomic(record, {"boxes": plan.boxes, "checks": verdicts})
            why = f"{failed} of {len(step.commands)} checks did not pass; all are in {record}"
            status = 1 if failed else 0
        else:
            for command in step.commands:
                if control.stop.is_set():
                    break
                say(f"$ {shlex.join([sys.executable, *command])}")
                status, _ = call(command, places.root, control)
                why = f"{Path(command[0]).name} exited with status {status}"
                if status != 0:
                    break
        if control.stop.is_set():
            status, why = 128 + control.signum, f"interrupted by signal {control.signum}"
        if status != 0:
            print(f"stopped at {title}: {why}", file=sys.stderr, flush=True)
            return status
    say(f"done: tables in {places.product / 'tables'}, figures in {places.figures}")
    return 0


def show(plan: Plan) -> None:
    """Print the commands of a plan, to be run from the repository root."""
    for number, step in enumerate(plan.steps, 1):
        note = f" ({step.note})" if step.note else ""
        say(f"# step {number} of {len(plan.steps)}, {step.name}{note}")
        for command in step.commands:
            say(shlex.join([sys.executable, *command]))


# ---------------------------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------------------------


def _positive(text: str) -> int:
    value = int(text)
    if value < 1:
        raise ValueError(text)
    return value


_positive.__name__ = "positive whole number"  # what argparse calls a value it refuses


def build_parser() -> argparse.ArgumentParser:
    """Build the argument parser."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT, help=argparse.SUPPRESS)
    commands = parser.add_subparsers(dest="command", required=True)
    every = commands.add_parser("all", help="run files, runs, checks, tables and figures")
    every.add_argument(
        "--work", type=Path, required=True, metavar="DIR", help="builds and runs; it must exist"
    )
    every.add_argument(
        "--product", type=Path, required=True, metavar="DIR", help="where tables/ is written"
    )
    every.add_argument(
        "--figures", type=Path, required=True, metavar="DIR", help="where the figures are written"
    )
    every.add_argument(
        "--box",
        nargs="+",
        action="extend",
        default=[],
        metavar="BOX",
        help="only these boxes (default: every box of the ladder)",
    )
    every.add_argument(
        "--jobs",
        type=_positive,
        default=1,
        metavar="N",
        help="runs, and then reductions, side by side (default 1)",
    )
    every.add_argument(
        "--dry-run",
        action="store_true",
        help="report what would stop the command, print its commands, and change nothing",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command; return the process exit status."""
    args = build_parser().parse_args(argv)
    places = Places(
        *(path.resolve() for path in (args.root, args.work, args.product, args.figures))
    )
    plan = make_plan(places, args.box, args.jobs)
    for refusal in plan.refusals:
        print(f"refused: {refusal}", file=sys.stderr, flush=True)
    for warning in plan.warnings:
        print(f"warning: {warning}", file=sys.stderr, flush=True)
    if args.dry_run:
        show(plan)
    if plan.refusals:
        return 2
    if args.dry_run:
        return 0
    control = drive.Control()
    with drive.handling_signals(control):
        return carry_out(plan, places, control)


if __name__ == "__main__":
    sys.exit(main())
