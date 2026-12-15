#!/usr/bin/env python3
"""Build and run the ladder's run files, and record each run.

Usage::

    python experiments/lab-ladder/drive.py link --work DIR [--replace]
    python experiments/lab-ladder/drive.py build [--pair PACKAGE:BOX ...]
    python experiments/lab-ladder/drive.py run [--box BOX] [--rung NAME ...] [--jobs N]
                                                [--first-file A --last-file B --tag TAG]
    python experiments/lab-ladder/drive.py status

``link`` makes ``experiments/lab-ladder/work`` (git-ignored) point at a work directory outside the
repository. Under it the driver keeps::

    builds/<package>-<box>/mimic, build.json, build.log
    runs/<box>/<run name>/output/, run.log, run.json, manifest.sha256
    probes/<box>/<run name>-<TAG>/       (a cost probe: a derived run file and the same files)

A run is started only after a check that every tree file in its range exists and is not empty
and that the executable is the one its build record describes. It is recorded ``complete`` only
when Mimic exited 0 and wrote exactly the files the range calls for. The driver never overwrites,
moves or deletes a run directory: a directory that is not a finished run of the same run file and
executable is refused, and the owner moves it to ``archive/`` by hand.

Every run starts Mimic from the repository root with ``--compress``, serially (one process, no
``mpirun``), at most ``--jobs`` processes side by side, and sends its standard output and error
unfiltered to ``run.log``. A driver that receives SIGINT, SIGTERM or SIGHUP (SIGHUP unless it
was ignored at start) stops every child, SIGTERM then SIGKILL, and records each started run
``failed`` with the reason ``interrupted``; ``build`` likewise stops make's whole process group,
starts no further pair, leaves no executable for the pair it was building and records that pair's
build with a non-zero exit status.

``run.json``'s ``run_file`` is the file Mimic read and ``run_file_sha256`` its digest. A probe's
``run_file`` is its derived ``runfile.yaml``, and its ``probe`` block names the source run file
and that file's digest.

``wall_seconds`` and ``finished`` are taken when the Mimic process ends, before its log is read
or its output hashed; ``hash_seconds`` is the time ``manifest.sha256`` took, null when none was
written. When no process was started, ``wall_seconds`` is null and ``finished`` is the time the
record was made.

Exit status: 0 when every selected run is complete or was skipped as already complete; 1 when
any run was refused, failed its pre-run check or failed; 2 for a refused argument or build;
128 plus the signal number after an interrupt.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import generate  # noqa: E402  (the path is set just above)

HERE = Path(__file__).resolve().parent
DEFAULT_ROOT = HERE.parent.parent

# The work link, relative to the repository root, as the run files spell their output paths.
LINK_REL = "experiments/lab-ladder/work"

PACKAGES = ("sage16", "sage26")
STATES = ("running", "complete", "failed")

# Seconds between a child's SIGTERM and its SIGKILL, and between checks of a running child.
TERM_GRACE = 5.0
POLL_SECONDS = 0.1

ANSI = re.compile(r"\x1b\[[0-9;]*m")
WARNING_LINE = re.compile(r"^(?:task \d+: )?(?:\[[^\]]*\] )?WARNING\b")
PEAK_RSS = re.compile(r"Peak process RSS:\s*([0-9]*\.?[0-9]+)\s*GB")
MISSING_FILE = re.compile(r"(?:is|are) missing and (?:was|were) skipped|Missing tree ")
TAG_FORM = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


class DriveError(Exception):
    """An argument, the work link or a build cannot be accepted."""


# ---------------------------------------------------------------------------------------------
# Places and small helpers
# ---------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Context:
    """Where the driver works: a repository root, taken as an argument so tests can stand one in."""

    root: Path

    @property
    def exp(self) -> Path:
        """The experiment directory."""
        return self.root / "experiments" / "lab-ladder"

    @property
    def link(self) -> Path:
        """The git-ignored link to the work directory."""
        return self.root / LINK_REL

    @property
    def runfiles(self) -> Path:
        """The generated run files."""
        return self.exp / "runfiles"

    def work(self) -> Path:
        """Return the work directory the link points at, or refuse when there is none."""
        if not self.link.is_symlink():
            raise DriveError(f"{LINK_REL} is not a link: run `drive.py link --work DIR` first")
        if not self.link.is_dir():
            raise DriveError(f"{LINK_REL} points at {os.readlink(self.link)}, not a directory")
        return self.link

    def build_dir(self, package: str, box: str) -> Path:
        """Return where a pair's executable and build record go."""
        return self.work() / "builds" / f"{package}-{box}"


def sha256_file(path: Path) -> str:
    """Return the SHA-256 of a file as lower-case hex."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def sha256_text(text: str) -> str:
    """Return the SHA-256 of text encoded as UTF-8."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def now_iso() -> str:
    """Return the current UTC time as an ISO-8601 string with a trailing Z."""
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def write_json_atomic(path: Path, data: dict[str, Any]) -> None:
    """Write JSON beside `path` and rename it over, so a reader never sees a half-written file."""
    tmp = path.with_name(f".{path.name}.tmp")
    with tmp.open("w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2, sort_keys=False)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, path)


def read_record(path: Path) -> dict[str, Any] | None:
    """Read a JSON object from `path`; None when it is missing, unreadable or not an object."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def git_state(root: Path) -> tuple[str, bool]:
    """Return the repository's HEAD commit and whether any tracked file is modified."""
    commit = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True, check=False
    )
    status = subprocess.run(
        ["git", "status", "--porcelain", "--untracked-files=no"],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    if commit.returncode != 0 or status.returncode != 0:
        raise DriveError(f"git could not describe {root}: {commit.stderr or status.stderr}")
    return commit.stdout.strip(), bool(status.stdout.strip())


# ---------------------------------------------------------------------------------------------
# link
# ---------------------------------------------------------------------------------------------


def do_link(ctx: Context, work: Path, replace: bool) -> str:
    """Make the work link point at `work`.

    Args:
        ctx: The repository context.
        work: The work directory; it must exist.
        replace: Allow replacing a link to somewhere else.

    Returns:
        A message saying what was done.

    Raises:
        DriveError: `work` is not a directory, the link points elsewhere and `replace` is not
            given, or something that is not a link is in the way.
    """
    target = work.resolve()
    if not target.is_dir():
        raise DriveError(f"{work} is not an existing directory")
    link = ctx.link
    if link.is_symlink():
        current = Path(os.path.realpath(link))
        if current == target:
            return f"{LINK_REL} already points at {target}"
        if not replace:
            raise DriveError(
                f"{LINK_REL} points at {os.readlink(link)}; give --replace to point it at {target}"
            )
        tmp = link.with_name(f".{link.name}.new")
        with contextlib.suppress(FileNotFoundError):
            tmp.unlink()
        os.symlink(target, tmp)
        os.replace(tmp, link)
        return f"{LINK_REL} now points at {target} (was {current})"
    if os.path.lexists(link):
        raise DriveError(f"{LINK_REL} exists and is not a link; it is never replaced")
    link.parent.mkdir(parents=True, exist_ok=True)
    os.symlink(target, link)
    return f"{LINK_REL} now points at {target}"


# ---------------------------------------------------------------------------------------------
# build
# ---------------------------------------------------------------------------------------------


def parse_pair(text: str, ctx: Context) -> tuple[str, str]:
    """Split ``PACKAGE:BOX``, checking both name a package and a simulation of this repository."""
    package, sep, box = text.partition(":")
    if not sep or package not in PACKAGES or not (ctx.root / "simulations" / box).is_dir():
        raise DriveError(f"pair {text!r} is not PACKAGE:BOX with package in {list(PACKAGES)}")
    return package, box


def all_pairs(ctx: Context) -> list[tuple[str, str]]:
    """List every (package, box) the generated run files cover, packages in ladder order."""
    boxes = (
        sorted(p.name for p in ctx.runfiles.iterdir() if p.is_dir())
        if ctx.runfiles.is_dir()
        else []
    )
    return [(package, box) for box in boxes for package in PACKAGES]


def run_logged(command: list[str], cwd: Path, log: Any, control: Control) -> int:
    """Run a command in its own process group, output to `log`; stop it if `control` says stop.

    Returns:
        The exit status, or 128 plus the signal number when the driver was interrupted.
    """
    if control.stop.is_set():
        return 128 + control.signum
    proc = subprocess.Popen(
        command,
        cwd=cwd,
        stdin=subprocess.DEVNULL,
        stdout=log,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    try:
        while True:
            try:
                return proc.wait(timeout=POLL_SECONDS)
            except subprocess.TimeoutExpired:
                pass
            if control.stop.is_set():
                terminate_group(proc, control)
                return 128 + control.signum
    finally:
        if proc.poll() is None:
            terminate_group(proc, control)


def build_pair(
    ctx: Context, package: str, box: str, jobs: int, control: Control | None = None
) -> dict[str, Any]:
    """Build one pair from a clean build tree and write its build record.

    The old executable and record are removed first, so a failed or interrupted build leaves
    neither executable nor a stale record. The same ``MODEL`` and ``SIMULATION`` are given to
    every make invocation. When `control` is told to stop, make's process group is stopped and
    the record is written with exit status 128 plus the signal number.

    Returns:
        The build record as written.
    """
    control = control or Control()
    pair = f"{package}:{box}"
    out = ctx.build_dir(package, box)
    out.mkdir(parents=True, exist_ok=True)
    for stale in ("mimic", "build.json"):
        with contextlib.suppress(FileNotFoundError):
            (out / stale).unlink()
    variables = [f"MODEL={package}", f"SIMULATION={box}"]
    clean = ["make", "clean", *variables]
    build = ["make", *variables, f"-j{jobs}"]
    status = 0
    with (out / "build.log").open("w", encoding="utf-8") as log:
        for command in (clean, build):
            log.write(f"$ {' '.join(command)}\n")
            log.flush()
            status = run_logged(command, ctx.root, log, control)
            if status != 0:
                break
        if control.stop.is_set():
            log.write(f"interrupted by signal {control.signum}\n")
    exe_sha = None
    produced = ctx.root / "mimic"
    if status == 0 and control.stop.is_set():
        status = 128 + control.signum
    if status == 0:
        if not produced.is_file():
            status = 1
            with (out / "build.log").open("a", encoding="utf-8") as log:
                log.write("make exited 0 but produced no ./mimic\n")
        else:
            shutil.copy2(produced, out / "mimic")
            exe_sha = sha256_file(out / "mimic")
    commit, modified = git_state(ctx.root)
    record = {
        "pair": pair,
        "package": package,
        "box": box,
        "source_commit": commit,
        "tracked_files_modified": modified,
        "clean_command": clean,
        "command": build,
        "exit_status": status,
        "executable": "mimic" if exe_sha else None,
        "executable_sha256": exe_sha,
        "built": now_iso(),
    }
    write_json_atomic(out / "build.json", record)
    return record


# ---------------------------------------------------------------------------------------------
# What a run is, and the checks before it starts
# ---------------------------------------------------------------------------------------------


@dataclass
class Job:
    """One run to make: a run file of a box, whole or as a cost probe."""

    name: str
    box: str
    package: str
    runfile: Path
    kind: str  # "run" or "probe"
    text: str  # the run file's text as Mimic will read it
    runfile_arg: str  # the run-file path given to Mimic, relative to the repository root
    run_dir: Path
    first: int
    last: int
    output_base: str
    probe: dict[str, Any] | None = None
    label: str = ""

    def __post_init__(self) -> None:
        self.label = f"{self.box}/{self.run_dir.name}"


def _int(value: Any, where: str) -> int:
    try:
        return int(str(value))
    except ValueError as err:
        raise DriveError(f"{where}: {value!r} is not an integer") from err


def make_job(ctx: Context, runfile: Path, box: str, probe: tuple[int, int, str] | None) -> Job:
    """Describe the run of one run file, deriving a probe's run file when asked.

    Args:
        ctx: The repository context.
        runfile: A generated run file.
        box: The box directory the file was found under.
        probe: ``(first_file, last_file, tag)`` for a cost probe, else None.

    Raises:
        DriveError: The run file cannot be read as a run file of this box.
    """
    try:
        doc = generate.load_yaml(runfile)
    except generate.LadderError as err:
        raise DriveError(str(err)) from err
    if not isinstance(doc, dict):
        raise DriveError(f"{runfile}: not a mapping")
    model = doc.get("model") or {}
    simulation = doc.get("simulation") or {}
    package, sim = model.get("name"), simulation.get("name")
    if package not in PACKAGES or sim != box:
        raise DriveError(
            f"{runfile}: model.name {package!r} / simulation.name {sim!r} do not fit {box}"
        )
    output = doc.get("output") or {}
    base = output.get("output_filename", "model")
    name = runfile.stem
    if probe is None:
        first, last = _range(ctx, doc, box)
        text = runfile.read_text(encoding="utf-8")
        run_dir = ctx.work() / "runs" / box / name
        arg = runfile.relative_to(ctx.root).as_posix()
        return Job(name, box, package, runfile, "run", text, arg, run_dir, first, last, base)
    first, last, tag = probe
    run_dir = ctx.work() / "probes" / box / f"{name}-{tag}"
    derived = generate._with_input_range(doc, str(first), str(last))
    derived_output = dict(derived["output"])
    derived_output["output_directory"] = f"{LINK_REL}/probes/{box}/{name}-{tag}/output"
    derived["output"] = derived_output
    text = generate.render(
        derived, f"{name} on {box}: cost probe of files {first} to {last}, tag {tag}"
    )
    arg = f"{LINK_REL}/probes/{box}/{name}-{tag}/runfile.yaml"
    info = {
        "tag": tag,
        "first_file": first,
        "last_file": last,
        "source_run_file": runfile.relative_to(ctx.root).as_posix(),
        "source_run_file_sha256": sha256_file(runfile),
    }
    return Job(name, box, package, runfile, "probe", text, arg, run_dir, first, last, base, info)


def _range(ctx: Context, doc: dict[str, Any], box: str) -> tuple[int, int]:
    """Return the tree-file range a run file asks for: its own, else the whole box's."""
    section = doc.get("input") or {}
    if "first_file" in section and "last_file" in section:
        first, last = section["first_file"], section["last_file"]
    else:
        try:
            first, last = generate.box_range(ctx.root, box)
        except generate.LadderError as err:
            raise DriveError(str(err)) from err
    return _int(first, "input.first_file"), _int(last, "input.last_file")


def tree_files(ctx: Context, box: str, first: int, last: int) -> list[Path]:
    """List the tree files a range needs, as paths under the box's ``snapshots`` link."""
    path = ctx.root / "simulations" / box / "simulation_info.yaml"
    try:
        info = generate.load_yaml(path)
    except generate.LadderError as err:
        raise DriveError(str(err)) from err
    section = (info or {}).get("input") or {}
    tree_name, tree_dir = section.get("tree_name"), section.get("simulation_dir")
    if section.get("tree_type") != "lhalo_binary" or not tree_name or not tree_dir:
        raise DriveError(f"{path}: the driver reads lhalo_binary boxes with a tree_name and dir")
    return [ctx.root / tree_dir / f"{tree_name}.{n}" for n in range(first, last + 1)]


def preflight(ctx: Context, job: Job) -> tuple[list[str], dict[str, Any] | None]:
    """Check everything that can be checked before Mimic starts.

    Returns:
        The causes found (empty when the run may start) and the build record.
    """
    problems: list[str] = []
    if job.first > job.last or job.first < 0:
        problems.append(f"file range {job.first}..{job.last} is empty or negative")
    else:
        try:
            files = tree_files(ctx, job.box, job.first, job.last)
        except DriveError as err:
            problems.append(str(err))
            files = []
        for path in files:
            try:
                size = path.stat().st_size
            except OSError:
                problems.append(f"tree file missing: {path}")
                continue
            if not path.is_file() or size == 0:
                problems.append(f"tree file empty or not a file: {path}")
    record = read_record(ctx.build_dir(job.package, job.box) / "build.json")
    exe = ctx.build_dir(job.package, job.box) / "mimic"
    if record is None:
        problems.append(f"no readable build record for {job.package}:{job.box}")
    else:
        if (
            record.get("pair") != f"{job.package}:{job.box}"
            or record.get("package") != job.package
            or record.get("box") != job.box
        ):
            problems.append(
                f"build record names {record.get('pair')!r}, not {job.package}:{job.box}"
            )
        if record.get("exit_status") != 0 or not record.get("executable_sha256"):
            problems.append(f"build record shows a failed build (exit {record.get('exit_status')})")
        elif not exe.is_file():
            problems.append(f"executable missing: {exe}")
        elif sha256_file(exe) != record["executable_sha256"]:
            problems.append(f"executable {exe} does not match the SHA-256 in its build record")
    return problems, record


def inspect_dir(run_dir: Path) -> tuple[str, dict[str, Any] | None]:
    """Return a run directory's state: running, complete, failed, or unreadable."""
    record = read_record(run_dir / "run.json") if run_dir.is_dir() else None
    if record is None or record.get("state") not in STATES:
        return "unreadable", None
    return record["state"], record


# ---------------------------------------------------------------------------------------------
# Running Mimic
# ---------------------------------------------------------------------------------------------


class Tracker:
    """Counts the runs of one driver in progress, and each run's largest count of the others."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._peak: dict[int, int] = {}

    def begin(self, key: int) -> int:
        """Register a run; return how many others are in progress."""
        with self._lock:
            others = len(self._peak)
            self._peak[key] = others
            for other in self._peak:
                self._peak[other] = max(self._peak[other], len(self._peak) - 1)
            return others

    def end(self, key: int) -> int:
        """Deregister a run; return the most other runs in progress during it."""
        with self._lock:
            return self._peak.pop(key)


@dataclass
class Control:
    """Shared state of one ``run`` invocation: stop flags, the tracker, the report lock."""

    stop: threading.Event = field(default_factory=threading.Event)
    force: threading.Event = field(default_factory=threading.Event)
    signum: int = 0
    tracker: Tracker = field(default_factory=Tracker)
    lock: threading.Lock = field(default_factory=threading.Lock)
    term_grace: float = TERM_GRACE

    def say(self, text: str) -> None:
        """Print one line without interleaving with another thread's."""
        with self.lock:
            print(text, flush=True)

    def handle(self, signum: int, _frame: object) -> None:
        """Signal handler: the first signal asks every run to stop, a second makes it abrupt."""
        if self.stop.is_set():
            self.force.set()
        else:
            self.signum = signum
            self.stop.set()


def terminate_group(proc: subprocess.Popen[bytes], control: Control) -> None:
    """Stop a child and its process group: SIGTERM, then SIGKILL after the grace period."""
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(proc.pid, signal.SIGTERM)
    deadline = time.monotonic() + control.term_grace
    while proc.poll() is None and time.monotonic() < deadline and not control.force.is_set():
        with contextlib.suppress(subprocess.TimeoutExpired):
            proc.wait(timeout=POLL_SECONDS)
    if proc.poll() is None:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(proc.pid, signal.SIGKILL)
        proc.wait()


def log_facts(text: str) -> tuple[list[str], float | None]:
    """Read a Mimic log: its warning lines, and the peak process memory in GB (None if absent)."""
    warnings = []
    peak = None
    for raw in text.splitlines():
        line = ANSI.sub("", raw)
        if WARNING_LINE.match(line):
            warnings.append(line)
        found = PEAK_RSS.search(line)
        if found:
            peak = float(found.group(1))
    return warnings, peak


def output_files(out: Path) -> list[Path]:
    """List every regular file under a run's ``output/``, sorted by relative path."""
    if not out.is_dir():
        return []
    return sorted((p for p in out.rglob("*") if p.is_file()), key=lambda p: p.as_posix())


def failure_reasons(job: Job, exit_status: int | None, out: Path, log_text: str) -> list[str]:
    """List every reason a finished run is not complete; empty means complete."""
    reasons = []
    if exit_status != 0:
        shown = (
            f"signal {-exit_status}" if exit_status is not None and exit_status < 0 else exit_status
        )
        reasons.append(f"Mimic exited with status {shown}")
    base = re.escape(job.output_base)
    present = {p.name for p in out.iterdir() if p.is_file()} if out.is_dir() else set()
    expected = {f"{job.output_base}_{n:03d}.hdf5" for n in range(job.first, job.last + 1)}
    pattern = re.compile(rf"^{base}_\d+\.hdf5$")
    found = {name for name in present if pattern.match(name)}
    if expected - found:
        names = sorted(expected - found)
        reasons.append(f"missing {len(names)} per-file output(s): {', '.join(names)}")
    if found - expected:
        reasons.append(f"unexpected per-file output(s): {', '.join(sorted(found - expected))}")
    if f"{job.output_base}.hdf5" not in present:
        reasons.append(f"master file {job.output_base}.hdf5 is missing")
    inflight = [p.name for p in output_files(out) if p.name.endswith(".inflight")]
    if inflight:
        reasons.append(f"in-flight marker(s) remain: {', '.join(inflight)}")
    if any(MISSING_FILE.search(ANSI.sub("", line)) for line in log_text.splitlines()):
        reasons.append("the log reports a missing tree file")
    return reasons


def write_manifest(job: Job) -> None:
    """Write ``manifest.sha256`` for a complete run, paths relative to ``output/``."""
    out = job.run_dir / "output"
    lines = [f"{sha256_file(p)}  {p.relative_to(out).as_posix()}\n" for p in output_files(out)]
    tmp = job.run_dir / ".manifest.sha256.tmp"
    try:
        tmp.write_text("".join(lines), encoding="utf-8")
        os.replace(tmp, job.run_dir / "manifest.sha256")
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            tmp.unlink()
        raise


def execute(ctx: Context, job: Job, control: Control) -> tuple[str, str]:
    """Check, then run, one job; return ``(outcome, message)``.

    Outcomes: ``skipped`` (already complete), ``refused`` (a directory in another state),
    ``preflight`` (a check failed; nothing was created), ``complete``, ``failed``, ``interrupted``.
    """
    exe = ctx.build_dir(job.package, job.box) / "mimic"
    run_sha = sha256_text(job.text)
    if os.path.lexists(job.run_dir):
        state, record = inspect_dir(job.run_dir)
        exe_sha = sha256_file(exe) if exe.is_file() else None
        if (
            state == "complete"
            and record is not None
            and record.get("run_file_sha256") == run_sha
            and exe_sha is not None
            and record.get("executable_sha256") == exe_sha
        ):
            return "skipped", f"{job.label}: already complete with these digests"
        detail = state
        if state == "complete":
            detail = "complete, with another run-file or executable digest"
        return "refused", f"{job.label}: {job.run_dir} is {detail}; move it to archive/ by hand"
    problems, build = preflight(ctx, job)
    if problems or build is None:
        return "preflight", f"{job.label}: not started: " + "; ".join(problems)
    if control.stop.is_set():
        return "interrupted", f"{job.label}: not started (interrupted)"
    snapshots = ctx.root / "simulations" / job.box / "snapshots"
    job.run_dir.parent.mkdir(parents=True, exist_ok=True)
    try:
        job.run_dir.mkdir()
    except FileExistsError:
        return "refused", f"{job.label}: {job.run_dir} appeared while starting; left untouched"
    if job.kind == "probe":
        (job.run_dir / "runfile.yaml").write_text(job.text, encoding="utf-8")
    command = [str(exe), "--compress", job.runfile_arg]
    key = threading.get_ident()
    at_start = control.tracker.begin(key)
    started = now_iso()
    clock = time.monotonic()
    record = {
        "name": job.name,
        "box": job.box,
        "package": job.package,
        "kind": job.kind,
        "probe": job.probe,
        "state": "running",
        "reason": None,
        "run_file": job.runfile_arg,
        "run_file_sha256": run_sha,
        "executable": str(exe),
        "executable_sha256": build["executable_sha256"],
        "source_commit": build["source_commit"],
        "command": command,
        "snapshots_target": os.path.realpath(snapshots),
        "started": started,
        "finished": None,
        "wall_seconds": None,
        "hash_seconds": None,
        "exit_status": None,
        "peak_memory_gb": None,
        "concurrent_at_start": at_start,
        "concurrent_max": at_start,
        "output_file_count": None,
        "output_bytes": None,
        "warnings": [],
    }
    reasons: list[str] = []
    exit_status: int | None = None
    proc: subprocess.Popen[bytes] | None = None
    try:
        write_json_atomic(job.run_dir / "run.json", record)
        if control.stop.is_set():
            reasons.append("interrupted")
        else:
            with (job.run_dir / "run.log").open("wb") as log:
                proc = subprocess.Popen(
                    command,
                    cwd=ctx.root,
                    stdin=subprocess.DEVNULL,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                )
                interrupted = False
                while True:
                    try:
                        exit_status = proc.wait(timeout=POLL_SECONDS)
                        break
                    except subprocess.TimeoutExpired:
                        pass
                    if control.stop.is_set():
                        interrupted = True
                        terminate_group(proc, control)
                        exit_status = proc.returncode
                        break
            if interrupted:
                reasons.append("interrupted")
    except BaseException as err:  # record and re-raise: nothing may stay "running"
        reasons.append(f"driver error: {err!r}")
        if proc is not None and proc.poll() is None:
            terminate_group(proc, control)
            exit_status = proc.returncode
        raise
    finally:
        finished = now_iso()
        wall_seconds = None if proc is None else round(time.monotonic() - clock, 3)
        hash_seconds = None
        concurrent_max = control.tracker.end(key)
        log_path = job.run_dir / "run.log"
        log_text = (
            log_path.read_text(encoding="utf-8", errors="replace") if log_path.exists() else ""
        )
        out = job.run_dir / "output"
        if not reasons:
            reasons = failure_reasons(job, exit_status, out, log_text)
        warnings, peak = log_facts(log_text)
        files = output_files(out)
        if not reasons:
            hash_clock = time.monotonic()
            try:
                write_manifest(job)
                hash_seconds = round(time.monotonic() - hash_clock, 3)
            except Exception as err:  # a full disk, say: the run is not complete without it
                reasons.append(f"manifest.sha256 could not be written: {err}")
        record.update(
            state="failed" if reasons else "complete",
            reason="; ".join(reasons) if reasons else None,
            finished=finished,
            wall_seconds=wall_seconds,
            hash_seconds=hash_seconds,
            exit_status=exit_status,
            peak_memory_gb=peak,
            concurrent_max=concurrent_max,
            output_file_count=len(files),
            output_bytes=sum(p.stat().st_size for p in files),
            warnings=warnings,
        )
        write_json_atomic(job.run_dir / "run.json", record)
    outcome = "interrupted" if reasons == ["interrupted"] else ("failed" if reasons else "complete")
    took = ", the run never started" if wall_seconds is None else f" in {wall_seconds} s"
    summary = f"{job.label}: {outcome}{took}"
    return outcome, summary + (f": {record['reason']}" if reasons else "")


@contextlib.contextmanager
def handling_signals(control: Control) -> Iterator[None]:
    """Route SIGINT, SIGTERM and SIGHUP to `control`, then restore the old handlers.

    SIGHUP is left alone when it was already ignored at start (for example under ``nohup``).
    """
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    old = {}
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        if sig == signal.SIGHUP and signal.getsignal(sig) == signal.SIG_IGN:
            continue
        old[sig] = signal.signal(sig, control.handle)
    try:
        yield
    finally:
        for sig, handler in old.items():
            signal.signal(sig, handler)


def run_jobs(
    ctx: Context, jobs: Sequence[Job], width: int, control: Control
) -> tuple[list[tuple[str, str]], int]:
    """Run `jobs`, at most `width` at a time; return their outcomes and the exit status."""
    queue = list(jobs)
    outcomes: list[tuple[str, str]] = []
    pending = threading.Lock()

    def worker() -> None:
        while not control.stop.is_set():
            with pending:
                if not queue:
                    return
                job = queue.pop(0)
            try:
                outcome = execute(ctx, job, control)
            except BaseException as err:  # keep the other workers and the report alive
                outcome = ("failed", f"{job.label}: driver error: {err!r}")
            control.say(outcome[1])
            with pending:
                outcomes.append(outcome)

    threads = [threading.Thread(target=worker) for _ in range(max(1, min(width, len(jobs) or 1)))]
    with handling_signals(control):
        for thread in threads:
            thread.start()
        while any(t.is_alive() for t in threads):
            for thread in threads:
                thread.join(timeout=0.2)
    if control.stop.is_set():
        control.say(
            f"interrupted by signal {control.signum}: {len(queue)} queued run(s) not started"
        )
        return outcomes, 128 + control.signum
    ok = all(kind in ("complete", "skipped") for kind, _ in outcomes)
    return outcomes, 0 if ok else 1


def select_jobs(
    ctx: Context,
    box: str | None,
    rungs: Sequence[str],
    probe: tuple[int, int, str] | None,
) -> list[Job]:
    """Choose the run files to run: a box's (or every box's), narrowed by name, in name order."""
    if not ctx.runfiles.is_dir():
        raise DriveError(f"no run files at {ctx.runfiles}")
    boxes = sorted(p.name for p in ctx.runfiles.iterdir() if p.is_dir())
    if box is not None:
        if box not in boxes:
            raise DriveError(f"no run files for box {box!r}; boxes with run files: {boxes}")
        boxes = [box]
    files = {
        each: {p.stem: p for p in sorted((ctx.runfiles / each).glob("*.yaml"))} for each in boxes
    }
    known = {name for stems in files.values() for name in stems}
    unknown = [name for name in rungs if name not in known]
    if unknown:
        raise DriveError(f"no run file named {unknown} in {boxes}")
    chosen = [
        make_job(ctx, path, each, probe)
        for each in boxes
        for name, path in files[each].items()
        if not rungs or name in rungs
    ]
    if not chosen:
        raise DriveError("no run file selected")
    return chosen


# ---------------------------------------------------------------------------------------------
# status
# ---------------------------------------------------------------------------------------------


def status_rows(ctx: Context) -> list[list[str]]:
    """List every run and probe directory under the work directory with its recorded facts."""
    work = ctx.work()
    rows = []
    for kind in ("runs", "probes"):
        for directory in sorted((work / kind).glob("*/*")):
            if not directory.is_dir():
                continue
            state, record = inspect_dir(directory)
            record = record or {}
            wall = record.get("wall_seconds")
            peak = record.get("peak_memory_gb")
            size = record.get("output_bytes")
            rows.append(
                [
                    f"{kind}/{directory.parent.name}/{directory.name}",
                    state,
                    "" if wall is None else f"{wall:.1f}",
                    "" if peak is None else f"{peak:.3f}",
                    "" if size is None else str(size),
                    str(record.get("reason") or ""),
                ]
            )
    return rows


def format_table(rows: list[list[str]]) -> str:
    """Format the status rows as aligned columns under a header."""
    table = [["run", "state", "wall_s", "peak_gb", "output_bytes", "reason"], *rows]
    widths = [max(len(row[i]) for row in table) for i in range(5)]
    lines = [
        "  ".join(cell.ljust(widths[i]) for i, cell in enumerate(row[:5])) + "  " + row[5]
        for row in table
    ]
    return "\n".join(line.rstrip() for line in lines)


# ---------------------------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    """Build the argument parser."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT, help=argparse.SUPPRESS)
    sub = parser.add_subparsers(dest="command", required=True)
    link = sub.add_parser("link", help="point experiments/lab-ladder/work at a directory")
    link.add_argument("--work", type=Path, required=True, help="the work directory")
    link.add_argument("--replace", action="store_true", help="replace a link to somewhere else")
    build = sub.add_parser("build", help="build executables")
    build.add_argument("--pair", action="append", metavar="PACKAGE:BOX", help="a pair (repeatable)")
    build.add_argument("--term-grace", type=float, default=TERM_GRACE, help=argparse.SUPPRESS)
    run = sub.add_parser("run", help="run run files")
    run.add_argument("--box", help="only this box (default: every box with run files)")
    run.add_argument("--rung", action="append", metavar="NAME", help="a run file stem (repeatable)")
    run.add_argument("--jobs", type=int, default=1, help="runs side by side (default 1)")
    run.add_argument("--first-file", type=int, help="cost probe: first tree file")
    run.add_argument("--last-file", type=int, help="cost probe: last tree file")
    run.add_argument("--tag", help="cost probe: name of this probe")
    run.add_argument("--term-grace", type=float, default=TERM_GRACE, help=argparse.SUPPRESS)
    sub.add_parser("status", help="list every run directory with its state")
    return parser


def probe_option(args: argparse.Namespace) -> tuple[int, int, str] | None:
    """Return the probe the options ask for, None for none; refuse a partial set."""
    given = [args.first_file is not None, args.last_file is not None, args.tag is not None]
    if not any(given):
        return None
    if not all(given):
        raise DriveError("--first-file, --last-file and --tag are given together or not at all")
    if not TAG_FORM.match(args.tag):
        raise DriveError(f"--tag {args.tag!r} must be one name of letters, digits, '.', '_' or '-'")
    if args.first_file < 0 or args.last_file < args.first_file:
        raise DriveError(f"file range {args.first_file}..{args.last_file} is empty or negative")
    return args.first_file, args.last_file, args.tag


def main(argv: Sequence[str] | None = None, control: Control | None = None) -> int:
    """Run the driver; return the process exit status."""
    args = build_parser().parse_args(argv)
    ctx = Context(args.root.resolve())
    try:
        return _dispatch(ctx, args, control or Control())
    except DriveError as err:
        print(f"refused: {err}", file=sys.stderr)
        return 2


def _dispatch(ctx: Context, args: argparse.Namespace, control: Control) -> int:
    """Carry out one parsed command."""
    if args.command == "link":
        print(do_link(ctx, args.work, args.replace))
        return 0
    if args.command == "status":
        print(format_table(status_rows(ctx)))
        return 0
    if args.command == "build":
        ctx.work()
        pairs = [parse_pair(p, ctx) for p in args.pair] if args.pair else all_pairs(ctx)
        failed = 0
        control.term_grace = args.term_grace
        with handling_signals(control):
            for package, box in pairs:
                if control.stop.is_set():
                    break
                record = build_pair(ctx, package, box, max(1, os.cpu_count() or 1), control)
                ok = record["exit_status"] == 0
                failed += 0 if ok else 1
                print(
                    f"{package}:{box}: {'built' if ok else 'FAILED'} "
                    f"(exit {record['exit_status']}, sha256 {record['executable_sha256']})",
                    flush=True,
                )
        if control.stop.is_set():
            print(f"interrupted by signal {control.signum}", flush=True)
            return 128 + control.signum
        return 2 if failed else 0
    if args.jobs < 1:
        raise DriveError("--jobs must be at least 1")
    control.term_grace = args.term_grace
    ctx.work()
    jobs = select_jobs(ctx, args.box, args.rung or [], probe_option(args))
    outcomes, status = run_jobs(ctx, jobs, args.jobs, control)
    tally: dict[str, int] = {}
    for kind, _ in outcomes:
        tally[kind] = tally.get(kind, 0) + 1
    print("summary: " + (", ".join(f"{n} {kind}" for kind, n in sorted(tally.items())) or "none"))
    return status


if __name__ == "__main__":
    sys.exit(main())
