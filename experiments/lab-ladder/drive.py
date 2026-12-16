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

``build`` builds the pairs it is given, one at a time in a checkout: it holds a lock in the
checkout's git directory while it cleans, makes, copies ``./mimic`` and writes the record, and
``make`` holds the lock too, so it lasts as long as the build's processes. A second invocation
waits for the lock. An invocation keeps, without building, a pair's build that another
invocation published after this one began and that the keep rule below accepts; a build
published before it began is always built again. ``build.json`` keeps the commit and
``tracked_files_modified`` (whether a tracked file outside ``experiments/lab-ladder/``, the only
files ``make`` reads, differs from that commit); the toolchain (the C compiler ``make`` resolves
for the pair and its version, the version of the ``ld`` on ``PATH``, the macOS SDK, the
environment variables that change what make builds, through which a linker chosen by a flag
would show, the libraries the executable links, the system); the exit status and the reason of a
failure; the executable's digest; and the start and end times. A build whose commit, modified
state or modified content changed while ``make`` ran fails and leaves no executable. A build
serves a run only while its record shows a good build of the pair, its executable has the
recorded digest, and the compiler, linker, SDK and build environment are those it was made with;
otherwise the run is not started. The keep rule (:func:`why_rebuild`), which the one command and
``build`` apply, asks as well that the build was made from unmodified source and that the source
is still that commit's. A work directory belongs to one checkout: the build lock is per checkout,
so two checkouts (linked worktrees included) must not share one work directory.

A run is started only after a check that every tree file in its range exists and is not empty
and that its pair's build serves it, and is stopped and ``failed`` when, once started, its
executable no longer has the digest it was checked with. It is recorded ``complete`` only when
Mimic exited 0 and wrote exactly the files the range calls for, and its output was hashed into
``manifest.sha256``. A stop that arrives once the last record of a finished build or run is being
written does not undo it. The driver never overwrites, moves or
deletes a run directory: one that is not a complete run of the same run file and executable is
refused, and the owner moves it to ``archive/`` by hand. While a run is in progress its
directory holds ``driver.json``, naming the driver's and Mimic's processes by id and start, which
``status`` reads to say whether a run recorded ``running`` still has its driver.

Every run starts Mimic from the repository root with ``--compress``, serially (one process, no
``mpirun``), at most ``--jobs`` processes side by side, and sends its standard output and error
unfiltered to ``run.log``. A driver that receives SIGINT, SIGTERM or SIGHUP (SIGHUP unless it
was ignored at start) stops every child's process group, SIGTERM then SIGKILL, and records each
started run ``failed`` with the reason ``interrupted``, or ``interrupted while its output was
hashed``, which a signal up to the publication of the manifest gives; ``build`` likewise stops
make's whole process group, starts no further pair, leaves no executable for the pair it was
building and records that pair's build with a non-zero exit status.

``run.json``'s ``run_file`` is the file Mimic read and ``run_file_sha256`` its digest. A probe's
``run_file`` is its derived ``runfile.yaml``, and its ``probe`` block names the source run file
and that file's digest. ``concurrent_at_start`` and ``concurrent_max`` count the other runs of
the work directory whose Mimic was running on this host, whichever driver started them: when
this one started, and the most at any count while it ran (counted every few seconds, when Mimic
ends, and whenever this driver starts another run). ``warnings`` holds Mimic's warning lines;
when the log gives no peak memory, the driver says so in its own output.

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
import calendar
import contextlib
import datetime as dt
import fcntl
import hashlib
import json
import os
import platform
import re
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, BinaryIO

sys.path.insert(0, str(Path(__file__).resolve().parent))

import generate  # noqa: E402  (the path is set just above)

HERE = Path(__file__).resolve().parent
DEFAULT_ROOT = HERE.parent.parent

# This directory and the work link, relative to the repository root, as the run files spell them.
EXPERIMENT_REL = "experiments/lab-ladder"
LINK_REL = f"{EXPERIMENT_REL}/work"

PACKAGES = ("sage16", "sage26")
STATES = ("running", "complete", "failed")

# Seconds between a child's SIGTERM and its SIGKILL, and between checks of a running child.
TERM_GRACE = 5.0
POLL_SECONDS = 0.1

# Seconds between two counts of the runs in progress beside a run.
SAMPLE_SECONDS = 5.0

# Seconds a toolchain probe may take; one that takes longer is recorded as unknown.
PROBE_SECONDS = 30.0

# The environment variables that decide what `make` builds: those the Makefile reads (CC, the
# EXTRA_ flags, the HDF5, MPI and test-build switches; CFLAGS and LDFLAGS, which it sets itself
# unless make is given -e), those it passes on to its tools (MIMIC_TEST_BUILD, read by the code
# generators; PKG_CONFIG_PATH, read by pkg-config; CPATH, LIBRARY_PATH and, on macOS,
# MACOSX_DEPLOYMENT_TARGET, read by the compiler and linker) and MAKEFLAGS, which can carry any
# of them. A linker chosen through a flag (-fuse-ld=...) shows here, in the flags, and is not
# probed.
BUILD_ENVIRONMENT = (
    "CC",
    "CFLAGS",
    "EXTRA_CFLAGS",
    "LDFLAGS",
    "EXTRA_LDFLAGS",
    "USE-HDF5",
    "USE-MPI",
    "TEST_BUILD",
    "MIMIC_TEST_BUILD",
    "PKG_CONFIG_PATH",
    "CPATH",
    "LIBRARY_PATH",
    "MACOSX_DEPLOYMENT_TARGET",
    "MAKEFLAGS",
)

# A makefile read after the repository's: it prints the compiler make resolved as it is read
# ($(info), no shell between make and the text), and its one rule does nothing.
COMPILER_QUERY = "lab-ladder-compiler"
COMPILER_MAKEFILE = f"$(info LAB_LADDER_CC=$(CC))\n{COMPILER_QUERY}: ;@:\n"

# The parts of a build record's toolchain that must be the same now for the build to be kept,
# and how each is named in a reason.
KEPT_TOOLCHAIN = {
    "compiler": "the compiler",
    "linker": "the linker",
    "sdk_version": "the SDK",
    "environment": "the build environment",
}

# The file, in the per-checkout git directory, that one build at a time holds locked.
BUILD_LOCK = "lab-ladder-build.lock"

# The file in a run directory that names the driver of a run in progress; never under output/.
DRIVER_MARKER = "driver.json"

# The reasons of a run stopped by a signal, before its output was hashed and while it was.
INTERRUPTED = "interrupted"
INTERRUPTED_HASHING = "interrupted while its output was hashed"

# The reason of a run whose executable no longer had the digest it was checked with.
REPLACED = "its executable was replaced as it started"

# Seconds by which two readings of one process's start may differ: ps can derive the start from
# the uptime and round it differently from one call to the next.
START_TOLERANCE = 2

# What the driver says, beside a run's outcome, when Mimic's log gives no peak memory.
NO_PEAK_MEMORY = "run.log has no 'Peak process RSS' line, so peak_memory_gb is null"

ANSI = re.compile(r"\x1b\[[0-9;]*m")
WARNING_LINE = re.compile(r"^(?:task \d+: )?(?:\[[^\]]*\] )?WARNING\b")
PEAK_RSS = re.compile(r"Peak process RSS:\s*([0-9]*\.?[0-9]+)\s*GB")
MISSING_FILE = re.compile(r"(?:is|are) missing and (?:was|were) skipped|Missing tree ")
TAG_FORM = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


class DriveError(Exception):
    """An argument, the work link or a build cannot be accepted."""


class Stopped(Exception):
    """The driver was told to stop while it read a file."""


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


def sha256_file(path: Path, stop: threading.Event | None = None) -> str:
    """Return the SHA-256 of a file as lower-case hex.

    Raises:
        Stopped: `stop` was set before a block was read.
    """
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            if stop is not None and stop.is_set():
                raise Stopped(f"stopped while {path} was hashed")
            block = handle.read(1 << 20)
            if not block:
                return digest.hexdigest()
            digest.update(block)


def sha256_text(text: str) -> str:
    """Return the SHA-256 of text encoded as UTF-8."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def now_iso() -> str:
    """Return the current UTC time as an ISO-8601 string with a trailing Z."""
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def now_precise() -> str:
    """Return the current UTC time as an ISO-8601 string with microseconds and a trailing Z."""
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def parse_time(text: Any) -> dt.datetime | None:
    """Read a UTC time written by :func:`now_iso` or :func:`now_precise`; None for anything else."""
    for form in ("%Y-%m-%dT%H:%M:%S.%fZ", "%Y-%m-%dT%H:%M:%SZ"):
        with contextlib.suppress(TypeError, ValueError):
            return dt.datetime.strptime(text, form).replace(tzinfo=dt.timezone.utc)
    return None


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


def git_text(root: Path, *arguments: str) -> str:
    """Return what a git command that only reads prints, stripped; refuse when git fails."""
    done = subprocess.run(
        ["git", *arguments], cwd=root, capture_output=True, text=True, check=False
    )
    if done.returncode != 0:
        raise DriveError(f"git {' '.join(arguments)} failed in {root}: {done.stderr.strip()}")
    return done.stdout.strip()


def _source_diff(root: Path, commit: str, *options: str) -> subprocess.CompletedProcess[bytes]:
    """Run ``git diff`` between a commit and the executable's source in the working tree.

    The source is every tracked file outside ``experiments/lab-ladder/``, the only files ``make``
    reads; a file that git does not track is not seen. Staged and unstaged changes both count.
    ``git diff`` writes what it learns of the files' times into the index, so it is given a copy:
    the comparison changes nothing. The copy keeps the index's own time, by which git knows to
    read the content of a file changed in the second the index was written rather than trust its
    times and size. A status of 128 stands for an index that cannot be copied.
    """
    index = subprocess.run(
        ["git", "rev-parse", "--git-path", "index"],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    if index.returncode != 0:
        return subprocess.CompletedProcess(index.args, index.returncode, b"", b"")
    with tempfile.TemporaryDirectory() as scratch:
        copy = Path(scratch) / "index"
        try:
            shutil.copy2(root / index.stdout.rstrip("\n"), copy)
        except OSError:
            return subprocess.CompletedProcess(index.args, 128, b"", b"")
        return subprocess.run(
            ["git", "diff", *options, commit, "--", ".", f":!{EXPERIMENT_REL}"],
            cwd=root,
            env={**os.environ, "GIT_INDEX_FILE": str(copy)},
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            check=False,
        )


def source_differs(root: Path, commit: str) -> int:
    """Compare the source of the executable in the working tree with a commit.

    See :func:`_source_diff` for what the source is.

    Returns:
        0 when they are the same, 1 when they differ, anything else when git cannot tell.
    """
    return _source_diff(root, commit, "--quiet").returncode


def git_state(root: Path) -> tuple[str, bool]:
    """Return the HEAD commit and whether the executable's source differs from it.

    The second value is ``tracked_files_modified`` of a build record: True when a tracked file
    outside ``experiments/lab-ladder/`` differs from the commit (see :func:`source_differs`).
    """
    commit = git_text(root, "rev-parse", "HEAD")
    status = source_differs(root, commit)
    if status not in (0, 1):
        raise DriveError(f"git cannot compare {root} with its HEAD commit {commit}")
    return commit, status == 1


def source_state(root: Path) -> tuple[str, bool, str]:
    """Return :func:`git_state` and the SHA-256 of the source's difference from the commit.

    Two states are equal only when the commit is the same and every modified source file has the
    same content, so an edit made while the source was already modified is seen too.
    """
    commit, modified = git_state(root)
    diff = _source_diff(root, commit, "--binary", "--no-ext-diff", "--no-color")
    if diff.returncode != 0:
        raise DriveError(f"git cannot list how {root} differs from its HEAD commit {commit}")
    return commit, modified, hashlib.sha256(diff.stdout).hexdigest()


# ---------------------------------------------------------------------------------------------
# The toolchain
# ---------------------------------------------------------------------------------------------


def probe(command: Sequence[str]) -> str | None:
    """Run a program that describes itself; return the first line it prints.

    Standard output and error are read together, since some tools (``ld -v``) answer on the
    second. None when the program is missing, fails or takes longer than PROBE_SECONDS.
    """
    try:
        done = subprocess.run(
            list(command),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=PROBE_SECONDS,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode != 0:
        return None
    lines = [line.strip() for line in (done.stdout + "\n" + done.stderr).splitlines()]
    return next((line for line in lines if line), None)


def compiler_command(environ: dict[str, str]) -> list[str]:
    """Return the C compiler the Makefile's rule names for an environment, split into words.

    ``mpicc`` when ``USE-MPI`` is set; else ``CC`` from the environment; else ``cc``. This is the
    fallback of :func:`make_compiler`, and does not see a ``CC`` given through ``MAKEFLAGS``.
    """
    if environ.get("USE-MPI"):
        return ["mpicc"]
    try:
        words = shlex.split(environ.get("CC") or "cc")
    except ValueError:
        words = [environ["CC"]]
    return words or ["cc"]


def make_compiler(root: Path, package: str, box: str) -> tuple[list[str], str]:
    """Ask ``make`` which C compiler it uses to build a pair, as it would build it now.

    The repository's Makefile is read with the pair's ``MODEL`` and ``SIMULATION`` and the
    present environment (``MAKEFLAGS`` included), followed by COMPILER_MAKEFILE, which prints
    ``$(CC)`` as make expands it, quotes and all, with no shell in between; nothing is built.
    The text is split into words as a shell would. When make cannot tell (it fails, or takes
    longer than PROBE_SECONDS), the Makefile's rule is applied by :func:`compiler_command`.

    Returns:
        The compiler's command in words, and how it was resolved: ``make`` or ``driver``.
    """
    with tempfile.TemporaryDirectory() as scratch:
        query = Path(scratch) / "query.mk"
        query.write_text(COMPILER_MAKEFILE, encoding="utf-8")
        try:
            done = subprocess.run(
                ["make", "-s", "-f", "Makefile", "-f", str(query)]
                + [f"MODEL={package}", f"SIMULATION={box}", COMPILER_QUERY],
                cwd=root,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                errors="replace",
                timeout=PROBE_SECONDS,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            done = None
    if done is not None and done.returncode == 0:
        for line in done.stdout.splitlines():
            if line.startswith("LAB_LADDER_CC="):
                with contextlib.suppress(ValueError):
                    words = shlex.split(line.removeprefix("LAB_LADDER_CC="))
                    if words:
                        return words, "make"
    return compiler_command(dict(os.environ)), "driver"


def present_toolchain(root: Path, package: str, box: str) -> dict[str, Any]:
    """Describe the toolchain a build of a pair made now would use, by asking each tool.

    The compiler is the one make resolves for the pair (:func:`make_compiler`), found on
    ``PATH``; the linker is the ``ld`` on ``PATH`` (``ld -v`` on macOS, ``ld --version``
    elsewhere), which is the one the compiler runs unless a flag in the recorded environment
    names another; the SDK is macOS's (``xcrun --show-sdk-version``). A tool that is missing or
    does not answer is null. ``resolved_by`` says how the compiler was found, and says so when
    the compiler make names gave no version.
    """
    environ = dict(os.environ)
    words, resolved_by = make_compiler(root, package, box)
    version = probe([*words, "--version"])
    if version is None and resolved_by == "make":
        resolved_by = "make, and the compiler it names gave no version"
    darwin = platform.system() == "Darwin"
    system = platform.uname()
    return {
        "compiler": {
            "command": shlex.join(words),
            "resolved_by": resolved_by,
            "path": shutil.which(words[0]),
            "version": version,
        },
        "linker": {
            "path": shutil.which("ld"),
            "version": probe(["ld", "-v"] if darwin else ["ld", "--version"]),
        },
        "sdk_version": probe(["xcrun", "--show-sdk-version"]) if darwin else None,
        "environment": {name: environ.get(name) for name in BUILD_ENVIRONMENT},
        "system": {"system": system.system, "release": system.release, "machine": system.machine},
    }


def linked_libraries(executable: Path) -> list[str] | None:
    """List the dynamic libraries an executable links, by path, sorted.

    Read with ``otool -L`` on macOS and ``ldd`` elsewhere; None when the tool is missing or does
    not read the file (a script, say).
    """
    darwin = platform.system() == "Darwin"
    command = ["otool", "-L", str(executable)] if darwin else ["ldd", str(executable)]
    try:
        done = subprocess.run(
            command,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=PROBE_SECONDS,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    lines = done.stdout.splitlines()
    if done.returncode != 0 or not lines:
        return None
    if darwin:
        # The first line names the file, and ends with a colon only when otool could read it.
        if not lines[0].rstrip().endswith(":"):
            return None
        lines = lines[1:]
    found = set()
    for raw in lines:
        line = raw.strip()
        if not line or line.endswith(":") or line == "statically linked":
            continue
        if "=>" in line:
            line = line.split("=>", 1)[1].strip()
        found.add(line.split(" (", 1)[0].strip())
    return sorted(found)


def _describe(key: str, value: Any) -> str:
    """Say what one kept part of a toolchain is, for a reason."""
    if key in ("compiler", "linker") and isinstance(value, dict):
        version = value.get("version") or "an unknown version"
        return f"{version} ({value.get('path') or value.get('command') or 'not found'})"
    if key == "sdk_version":
        return "unknown" if value is None else str(value)
    return "missing" if value is None else repr(value)


def toolchain_changes(recorded: Any, present: dict[str, Any]) -> list[str]:
    """Say, in words, how the present toolchain differs from the one a build record names.

    The compiler (its command, path and version; not how it was found), the linker, the SDK and
    each variable of BUILD_ENVIRONMENT must be the same; the libraries and the system are
    recorded for the reader and not compared.

    Returns:
        One sentence per difference; empty when the build may be kept.
    """
    if not isinstance(recorded, dict):
        return ["its build record names no toolchain"]
    changes = []
    for key, what in KEPT_TOOLCHAIN.items():
        then, now = recorded.get(key), present[key]
        if key == "compiler" and isinstance(then, dict) and isinstance(now, dict):
            # How the compiler was found is not the compiler.
            then, now = ({k: v for k, v in d.items() if k != "resolved_by"} for d in (then, now))
        if then == now:
            continue
        if key == "environment" and isinstance(then, dict):
            for name in BUILD_ENVIRONMENT:
                before, after = then.get(name), now.get(name)
                if before != after:
                    shown = [("unset" if v is None else repr(v)) for v in (after, before)]
                    changes.append(
                        f"{name} in the environment is now {shown[0]} and the build was made with "
                        f"{shown[1]}"
                    )
            continue
        changes.append(
            f"{what} is now {_describe(key, now)} and the build was made with "
            f"{_describe(key, then)}"
        )
    return changes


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


def run_to_end(
    command: list[str],
    cwd: Path,
    log: BinaryIO | Any,
    control: Control,
    on_start: Callable[[subprocess.Popen[bytes]], None] | None = None,
    on_poll: Callable[[], None] | None = None,
    pass_fds: Sequence[int] = (),
) -> tuple[int, bool]:
    """Run a command in its own process group, output to `log`, until it ends or must stop.

    When `control` says stop, the group is stopped (:func:`terminate_group`); it is stopped too
    when anything raises while it runs, so no child outlives this call.

    Args:
        command: The program and its arguments.
        cwd: Where it runs.
        log: The open file that takes its standard output and error.
        control: The driver's stop flags.
        on_start: Called with the process as soon as it is started.
        on_poll: Called at each check of the running process.
        pass_fds: Open file descriptors the process inherits.

    Returns:
        The exit status (negative for a signal, as ``Popen`` gives it) and whether the process was
        stopped because the driver was told to stop.
    """
    proc = subprocess.Popen(
        command,
        cwd=cwd,
        stdin=subprocess.DEVNULL,
        stdout=log,
        stderr=subprocess.STDOUT,
        start_new_session=True,
        pass_fds=tuple(pass_fds),
    )
    try:
        if on_start is not None:
            on_start(proc)
        while True:
            try:
                return proc.wait(timeout=POLL_SECONDS), False
            except subprocess.TimeoutExpired:
                pass
            if control.stop.is_set():
                terminate_group(proc, control)
                return proc.returncode, True
            if on_poll is not None:
                on_poll()
    finally:
        if proc.poll() is None:
            terminate_group(proc, control)


def lock_path(root: Path) -> Path:
    """Return the build lock of a checkout: a file in its own git directory.

    A worktree has a git directory of its own, so each checkout has one lock, and the lock adds
    nothing to the working tree.
    """
    return Path(git_text(root, "rev-parse", "--absolute-git-dir")) / BUILD_LOCK


def _try_lock(handle: Any) -> bool:
    """Take the lock on an open file without waiting; return whether it was taken."""
    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    return True


@dataclass(frozen=True)
class Held:
    """What :func:`build_lock` yields: whether the lock is held, and the descriptor of the locked
    file, which the build's processes are given."""

    held: bool
    fd: int = -1


@contextlib.contextmanager
def build_lock(ctx: Context, pair: str, control: Control) -> Iterator[Held]:
    """Hold the checkout's build lock while the body runs; wait for it while another build has it.

    ``make clean``, ``make`` and the copy of ``./mimic`` all use the repository root, so two
    builds in one checkout must not overlap. A build that has to wait prints one line naming the
    build that holds the lock, and waits until it is released or `control` says stop; the stop
    flag is read again once the lock is taken, before anything is touched. The lock file holds
    the pair, process and host of the build that has it, and is emptied on release.

    The lock belongs to the open file, and ``make`` is given its descriptor
    (:func:`build_pair`), so it is released only when this driver and every process of the build
    have closed it: a ``make`` that outlives a killed driver keeps the lock until it ends.
    """
    path = lock_path(ctx.root)
    with os.fdopen(os.open(path, os.O_RDWR | os.O_CREAT, 0o644), "r+", encoding="utf-8") as handle:
        held = _try_lock(handle)
        waited = not held
        if waited:
            holder = handle.read().strip() or "a build that did not say which"
            control.say(f"{pair}: waiting for the build lock {path}, held by {holder}")
            while not held and not control.stop.is_set():
                time.sleep(POLL_SECONDS)
                held = _try_lock(handle)
        if not held or control.stop.is_set():
            yield Held(False)
            return
        try:
            handle.seek(0)
            handle.truncate()
            handle.write(f"the build of {pair}, pid {os.getpid()} on {socket.gethostname()}\n")
            handle.flush()
            yield Held(True, handle.fileno())
        finally:
            handle.seek(0)
            handle.truncate()
            handle.flush()


COMMIT = re.compile(r"^[0-9a-f]+$")


def why_rebuild(ctx: Context, package: str, box: str, toolchain: dict[str, Any]) -> str | None:
    """Return why a pair's build cannot be kept, or None when it can.

    A build is kept when its record shows that it succeeded with no source file modified
    (:func:`git_state`), `toolchain`, the present one, is the one it was made with
    (:func:`toolchain_changes`), its executable is the one recorded, and no source file has
    changed since (:func:`source_differs`).
    """
    directory = ctx.build_dir(package, box)
    record = read_record(directory / "build.json")
    if record is None:
        return "there is no readable build record"
    if record.get("pair") != f"{package}:{box}":
        return f"its build record is that of {record.get('pair')!r}"
    if record.get("exit_status") != 0:
        return f"its build record shows exit status {record.get('exit_status')}"
    if record.get("tracked_files_modified") is not False:
        return (
            "its build record shows a modified tracked file, and such a build is never kept: "
            "commit first"
        )
    changes = toolchain_changes(record.get("toolchain"), toolchain)
    if changes:
        return "; ".join(changes)
    executable = directory / "mimic"
    if not executable.is_file():
        return "its executable is missing"
    if sha256_file(executable) != record.get("executable_sha256"):
        return "its executable does not have the SHA-256 its build record gives"
    commit = str(record.get("source_commit"))
    status = source_differs(ctx.root, commit) if COMMIT.fullmatch(commit) else None
    if status == 0:
        return None
    if status == 1:
        return f"the source has changed since it was built from {commit}"
    return f"git cannot compare the source with the commit it was built from, {commit}"


def _source_change(before: tuple[str, bool, str], after: tuple[str, bool, str]) -> str:
    """Say how the source state after a build differs from the one before it."""
    parts = []
    if before[0] != after[0]:
        parts.append(f"the commit was {before[0]} before make and {after[0]} after")
    if before[1] != after[1]:
        parts.append(f"tracked_files_modified was {before[1]} before make and {after[1]} after")
    if not parts:
        parts.append("a modified source file was changed again")
    return "the source changed while it was built: " + "; ".join(parts)


def build_pair(
    ctx: Context, package: str, box: str, jobs: int, control: Control | None = None
) -> tuple[dict[str, Any], bool]:
    """Build one pair from a clean build tree and write its build record.

    Everything below happens while the checkout's build lock is held (:func:`build_lock`), and
    ``make`` holds it too. The source state (:func:`source_state`) is read first, then the
    toolchain (:func:`present_toolchain`), so the two describe one checkout. When the build now
    there was published after this invocation began (``control.began``), so by another
    invocation, and is one :func:`why_rebuild` keeps, it is kept and nothing is touched; a build
    published before always is built again. Otherwise the old executable and record are removed
    first, so a failed or interrupted build leaves neither executable nor a stale record. The same
    ``MODEL`` and ``SIMULATION`` are given to every make invocation. The source state is read
    again after ``make``; when it differs the build fails, since its source is not known. The
    executable is copied to a new file renamed into place, never written over, so a run started
    from the old one keeps it. When `control` is
    told to stop, make's process group is stopped, and the stop flag is read again just before
    the executable is published; the record is then written with exit status 128 plus the
    signal number and no executable. The record's ``toolchain`` is :func:`present_toolchain` as
    it was when make started, with the libraries the executable links (:func:`linked_libraries`).

    Returns:
        The build record, and whether it is a kept one. When `control` says stop while the lock
        is awaited, nothing is touched and the record returned is not written.
    """
    control = control or Control()
    pair = f"{package}:{box}"
    variables = [f"MODEL={package}", f"SIMULATION={box}"]
    clean = ["make", "clean", *variables]
    build = ["make", *variables, f"-j{jobs}"]
    record: dict[str, Any] = {
        "pair": pair,
        "package": package,
        "box": box,
        "source_commit": None,
        "tracked_files_modified": None,
        "clean_command": clean,
        "command": build,
        "exit_status": None,
        "reason": None,
        "executable": None,
        "executable_sha256": None,
        "toolchain": None,
        "started": None,
        "built": None,
    }
    with build_lock(ctx, pair, control) as lock:
        if not lock.held:
            record.update(
                exit_status=128 + control.signum,
                reason=f"interrupted by signal {control.signum} while waiting for the build lock",
            )
            return record, False
        out = ctx.build_dir(package, box)
        record.update(started=now_precise())
        before = source_state(ctx.root)  # first, so the toolchain is that of this source
        toolchain = present_toolchain(ctx.root, package, box)
        existing = read_record(out / "build.json")
        built = parse_time((existing or {}).get("built"))
        if (
            built is not None
            and built > control.began
            and why_rebuild(ctx, package, box, toolchain) is None
        ):
            return existing or {}, True
        out.mkdir(parents=True, exist_ok=True)
        for stale in ("mimic", "build.json"):
            with contextlib.suppress(FileNotFoundError):
                (out / stale).unlink()
        record.update(
            source_commit=before[0],
            tracked_files_modified=before[1],
            toolchain={**toolchain, "libraries": None},
        )
        status, reason, libraries = 0, None, None
        with (out / "build.log").open("w", encoding="utf-8") as log:
            for name, command in (("make clean", clean), ("make", build)):
                log.write(f"$ {' '.join(command)}\n")
                log.flush()
                if control.stop.is_set():
                    break
                status, _ = run_to_end(command, ctx.root, log, control, pass_fds=(lock.fd,))
                if status != 0:
                    reason = f"{name} exited with status {status}"
                    break
            if status == 0 and not control.stop.is_set():
                after = source_state(ctx.root)
                if after != before:
                    status, reason = 1, _source_change(before, after)
                elif not (ctx.root / "mimic").is_file():
                    status, reason = 1, "make exited 0 but produced no ./mimic"
                else:
                    libraries = linked_libraries(ctx.root / "mimic")
            exe_sha = None
            if status == 0 and not control.stop.is_set():
                # A new file renamed into place: a run started from the old one keeps it.
                staged = out / ".mimic.tmp"
                shutil.copy2(ctx.root / "mimic", staged)
                os.replace(staged, out / "mimic")
                exe_sha = sha256_file(out / "mimic")
            if control.stop.is_set():  # read last just before the executable is published
                with contextlib.suppress(FileNotFoundError):
                    (out / "mimic").unlink()
                status, exe_sha = 128 + control.signum, None
                reason = f"interrupted by signal {control.signum}"
            if reason is not None:
                log.write(f"{reason}\n")
        record["toolchain"]["libraries"] = libraries if exe_sha else None
        record.update(
            exit_status=status,
            reason=reason,
            executable="mimic" if exe_sha else None,
            executable_sha256=exe_sha,
            built=now_precise(),
        )
        write_json_atomic(out / "build.json", record)
    return record, False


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
    derived = generate.with_input_range(doc, str(first), str(last))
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


def preflight(
    ctx: Context, job: Job, toolchain: dict[str, Any]
) -> tuple[list[str], dict[str, Any] | None]:
    """Check everything that can be checked before Mimic starts.

    The pair's build serves the run only when its record shows a good build of that pair, its
    executable has the recorded digest, and `toolchain`, the present one, is the one the build
    was made with (:func:`toolchain_changes`).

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
        changes = toolchain_changes(record.get("toolchain"), toolchain)
        if changes:
            problems.append(
                f"the build of {job.package}:{job.box} cannot serve: {'; '.join(changes)}; "
                "build the pair again"
            )
    return problems, record


def inspect_dir(run_dir: Path) -> tuple[str, dict[str, Any] | None]:
    """Return a run directory's state: running, complete, failed, or unreadable."""
    record = read_record(run_dir / "run.json") if run_dir.is_dir() else None
    if record is None or record.get("state") not in STATES:
        return "unreadable", None
    return record["state"], record


def existing_run_faults(
    run_dir: Path,
    run_file_sha256: str,
    executable_sha256: str | None,
    judge_executable: bool = True,
) -> tuple[str, list[str]]:
    """Judge a run directory that is already there, as the driver does before making the run.

    The driver skips the run when there is no fault and refuses it otherwise. A run is skipped
    only when it is complete, of the run file with digest `run_file_sha256`, and made by the
    executable with digest `executable_sha256`.

    Args:
        run_dir: The run directory, which exists.
        run_file_sha256: The digest of the run file the run would be made from.
        executable_sha256: The digest of the executable that would make it; None when there is
            none.
        judge_executable: Whether the executable is judged; the one command leaves it to the
            pair's build when that build is to be made again.

    Returns:
        The directory's state (:func:`inspect_dir`) and the faults, each to follow "is".
    """
    state, record = inspect_dir(run_dir)
    if state != "complete" or record is None:
        return state, [state]
    faults = []
    if record.get("run_file_sha256") != run_file_sha256:
        faults.append("complete, but of another run file")
    if judge_executable and executable_sha256 is None:
        faults.append("complete, but its pair has no executable now")
    elif judge_executable and record.get("executable_sha256") != executable_sha256:
        faults.append("complete, but by another executable")
    return state, faults


# ---------------------------------------------------------------------------------------------
# The runs in progress
# ---------------------------------------------------------------------------------------------


def pid_alive(pid: Any) -> bool:
    """Whether a process with this id is running on this host."""
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def process_start(pid: Any) -> int | None:
    """Return when a process started, in seconds since the epoch; None when ps cannot tell.

    The start is read with ``ps -o lstart=`` in the C locale and in UTC, so the reading does not
    depend on the time zone of the process that asks, and parsed from that text. With the
    process id it identifies one process: an id that is used again after a kill or a restart
    belongs to a process with another start.
    """
    if not pid_alive(pid):
        return None
    try:
        done = subprocess.run(
            ["ps", "-o", "lstart=", "-p", str(pid)],
            env={**os.environ, "LC_ALL": "C", "TZ": "UTC"},
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=PROBE_SECONDS,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode != 0:
        return None
    try:
        started = time.strptime(" ".join(done.stdout.split()), "%a %b %d %H:%M:%S %Y")
    except ValueError:
        return None
    return calendar.timegm(started)


_OWN_START: dict[int, int | None] = {}


def own_start() -> int | None:
    """Return this process's start (:func:`process_start`), read once."""
    pid = os.getpid()
    if pid not in _OWN_START:
        _OWN_START[pid] = process_start(pid)
    return _OWN_START[pid]


def process_is(pid: Any, started: Any) -> bool:
    """Whether the process a marker names is alive: its id is in use, by a process whose start is
    within START_TOLERANCE seconds of the one the marker records. A marker without a start, or a
    start ps cannot read now, is judged by the id alone."""
    if not pid_alive(pid):
        return False
    if not isinstance(started, int) or isinstance(started, bool):
        return True
    now = process_start(pid)
    return now is None or abs(now - started) <= START_TOLERANCE


def write_marker(run_dir: Path, phase: str, mimic: subprocess.Popen[bytes] | None = None) -> None:
    """Write the driver marker of a run in progress: this driver, its host, the run's phase and,
    once it is started, Mimic's process, each process with its id and its start.

    The phase is ``running`` while Mimic may run and ``finishing`` once Mimic has ended and the
    driver reads its log, hashes its output and records it.
    """
    marker = {
        "pid": os.getpid(),
        "pid_start": own_start(),
        "host": socket.gethostname(),
        "phase": phase,
        "mimic_pid": None if mimic is None else mimic.pid,
        "mimic_start": None if mimic is None else process_start(mimic.pid),
    }
    write_json_atomic(run_dir / DRIVER_MARKER, marker)


def remove_marker(run_dir: Path) -> None:
    """Remove a run's driver marker, if it is there."""
    with contextlib.suppress(FileNotFoundError):
        (run_dir / DRIVER_MARKER).unlink()


def driver_alive(marker: dict[str, Any]) -> bool:
    """Whether the driver a marker names is alive (:func:`process_is`)."""
    return process_is(marker.get("pid"), marker.get("pid_start"))


def mimic_alive(marker: dict[str, Any]) -> bool:
    """Whether the Mimic a marker names is alive (:func:`process_is`)."""
    return process_is(marker.get("mimic_pid"), marker.get("mimic_start"))


def runs_beside(work: Path, run_dir: Path) -> int:
    """Count the other runs of a work directory whose Mimic is running on this host.

    A run counts while its marker is in the ``running`` phase, names this host, and names a
    driver or a Mimic that is alive, whichever driver started it. A marker left by a driver that
    was killed names processes that are gone, and does not count; their ids being used again by
    other processes is told apart by their start (:func:`process_is`).
    """
    count = 0
    host = socket.gethostname()
    for kind in ("runs", "probes"):
        for directory in (work / kind).glob("*/*"):
            if directory == run_dir:
                continue
            marker = read_record(directory / DRIVER_MARKER)
            if (
                marker is not None
                and marker.get("host") == host
                and marker.get("phase") == "running"
                and (driver_alive(marker) or mimic_alive(marker))
            ):
                count += 1
    return count


def driver_state(run_dir: Path) -> str:
    """Say of a run recorded ``running`` whether its driver is alive, from its marker."""
    marker = read_record(run_dir / DRIVER_MARKER)
    if marker is None:
        return "running (no driver is recorded)"
    if marker.get("host") != socket.gethostname():
        return f"running (its driver is on {marker.get('host')})"
    if driver_alive(marker):
        if marker.get("phase") == "finishing":
            return "running (Mimic has ended, and its driver is recording it)"
        return "running"
    if mimic_alive(marker):
        return (
            "running (its driver is gone, and its Mimic is still running as pid "
            f"{marker.get('mimic_pid')})"
        )
    return "running (its driver is gone)"


class Beside:
    """The most other runs in progress during one run: counted at its start and then sampled.

    A count that cannot be made (a directory that cannot be read, say) is skipped and the last
    one kept: counting never ends a run.
    """

    def __init__(self, work: Path, run_dir: Path, every: float) -> None:
        self.work = work
        self.run_dir = run_dir
        self.every = every
        self.most = 0
        self._last = time.monotonic()

    def _count(self) -> int:
        with contextlib.suppress(OSError):
            return runs_beside(self.work, self.run_dir)
        return self.most

    def start(self) -> int:
        """Count the others as the run starts; return the count."""
        self.most = self._count()
        self._last = time.monotonic()
        return self.most

    def sample(self, force: bool = False) -> None:
        """Count the others again when `every` seconds have passed since the last count."""
        if force or time.monotonic() - self._last >= self.every:
            self._last = time.monotonic()
            self.most = max(self.most, self._count())


class Tracker:
    """The runs of one driver in progress, and the most of the others each has had beside it.

    Every start raises the count of every run already in progress, so a neighbour that begins
    and ends between two samples of :class:`Beside` is counted too.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._most: dict[object, int] = {}

    def begin(self, key: object) -> None:
        """Register a run."""
        with self._lock:
            self._most[key] = 0
            others = len(self._most) - 1
            for each in self._most:
                self._most[each] = max(self._most[each], others)

    def end(self, key: object) -> int:
        """Deregister a run; return the most other runs of this driver in progress during it."""
        with self._lock:
            return self._most.pop(key, 0)


# ---------------------------------------------------------------------------------------------
# Running Mimic
# ---------------------------------------------------------------------------------------------


@dataclass
class Control:
    """Shared state of one invocation: stop flags, the report lock, and what the runs share."""

    stop: threading.Event = field(default_factory=threading.Event)
    force: threading.Event = field(default_factory=threading.Event)
    signum: int = 0
    lock: threading.Lock = field(default_factory=threading.Lock)
    term_grace: float = TERM_GRACE
    sample_seconds: float = SAMPLE_SECONDS
    # Taken while a run writes its marker and counts the others, so that the runs one driver
    # starts together are counted one after another.
    marking: threading.Lock = field(default_factory=threading.Lock)
    tracker: Tracker = field(default_factory=Tracker)
    # When the invocation began: a build published after it, by another invocation, is kept.
    began: dt.datetime = field(default_factory=lambda: dt.datetime.now(dt.timezone.utc))
    _toolchains: dict[tuple[str, str], dict[str, Any]] = field(
        default_factory=dict, init=False, repr=False
    )
    _toolchain_lock: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)

    def say(self, text: str) -> None:
        """Print one line without interleaving with another thread's."""
        with self.lock:
            print(text, flush=True)

    def toolchain(self, root: Path, package: str, box: str) -> dict[str, Any]:
        """Return the present toolchain of a pair, probed once for the invocation."""
        with self._toolchain_lock:
            if (package, box) not in self._toolchains:
                self._toolchains[package, box] = present_toolchain(root, package, box)
            return self._toolchains[package, box]

    def handle(self, signum: int, _frame: object) -> None:
        """Signal handler: the first signal asks every run to stop, a second makes it abrupt."""
        if self.stop.is_set():
            self.force.set()
        else:
            self.signum = signum
            self.stop.set()


def group_alive(pgid: int) -> bool:
    """Whether any process is left in a process group."""
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def terminate_group(proc: subprocess.Popen[bytes], control: Control) -> None:
    """Stop a child and every process of its group: SIGTERM, then SIGKILL after the grace period.

    The group is waited for as a whole, so a descendant that outlives the child (a compiler under
    ``make``, say) is stopped too before this returns.
    """
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(proc.pid, signal.SIGTERM)
    deadline = time.monotonic() + control.term_grace
    while time.monotonic() < deadline and not control.force.is_set():
        if proc.poll() is None:
            with contextlib.suppress(subprocess.TimeoutExpired):
                proc.wait(timeout=POLL_SECONDS)
        elif group_alive(proc.pid):
            time.sleep(POLL_SECONDS)
        else:
            return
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


def write_manifest(job: Job, stop: threading.Event | None = None) -> None:
    """Write ``manifest.sha256`` for a complete run, paths relative to ``output/``.

    Every file is hashed before anything is written, then the manifest is written beside its
    place, flushed to disk and renamed over, so a reader never sees a part of one.

    Raises:
        Stopped: `stop` was set between two blocks of the output, or before the rename; no
            manifest is left.
    """
    out = job.run_dir / "output"
    lines = [
        f"{sha256_file(p, stop)}  {p.relative_to(out).as_posix()}\n" for p in output_files(out)
    ]
    tmp = job.run_dir / ".manifest.sha256.tmp"
    try:
        with tmp.open("w", encoding="utf-8") as handle:
            handle.write("".join(lines))
            handle.flush()
            os.fsync(handle.fileno())
        if stop is not None and stop.is_set():  # read last just before the manifest is published
            raise Stopped("stopped before the manifest was published")
        os.replace(tmp, job.run_dir / "manifest.sha256")
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            tmp.unlink()
        raise


def execute(ctx: Context, job: Job, control: Control) -> tuple[str, str]:
    """Check, then run, one job; return ``(outcome, message)``.

    Outcomes: ``skipped`` (already complete), ``refused`` (a directory in another state),
    ``preflight`` (a check failed; nothing was created), ``complete``, ``failed``, ``interrupted``.

    While the run is in progress its directory holds DRIVER_MARKER (:func:`write_marker`), from
    which this and every other driver on the host count the runs beside theirs: once when the
    run starts and then every ``control.sample_seconds`` and when Mimic ends. Each start of
    another run of this driver counts too (:class:`Tracker`), and ``concurrent_max`` is the
    larger of the two. The marker is removed once the run is recorded finished.

    As soon as Mimic is started the executable is hashed again: when it no longer has the digest
    it was checked with, Mimic is stopped and the run is ``failed`` (REPLACED). Once started,
    Mimic holds the file it was started from, and a build replaces the executable by a new file,
    so nothing about the executable is checked after that. Anything that goes wrong while the
    run is being finished is recorded as a reason, and the run as ``failed``, with what was
    measured. When Mimic's log gives no peak memory, the message says so.
    """
    exe = ctx.build_dir(job.package, job.box) / "mimic"
    run_sha = sha256_text(job.text)
    if os.path.lexists(job.run_dir):
        exe_sha = sha256_file(exe) if exe.is_file() else None
        _, faults = existing_run_faults(job.run_dir, run_sha, exe_sha)
        if not faults:
            return "skipped", f"{job.label}: already complete with these digests"
        detail = "; ".join(faults)
        return "refused", f"{job.label}: {job.run_dir} is {detail}; move it to archive/ by hand"
    problems, build = preflight(ctx, job, control.toolchain(ctx.root, job.package, job.box))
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
    beside = Beside(ctx.work(), job.run_dir, control.sample_seconds)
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
        "concurrent_at_start": 0,
        "concurrent_max": 0,
        "output_file_count": None,
        "output_bytes": None,
        "warnings": [],
    }
    reasons: list[str] = []
    exit_status: int | None = None
    proc: subprocess.Popen[bytes] | None = None
    key = object()

    replaced = False

    def launched(process: subprocess.Popen[bytes]) -> None:
        nonlocal proc, replaced
        proc = process
        if (sha256_file(exe) if exe.is_file() else None) != build["executable_sha256"]:
            replaced = True
            terminate_group(process, control)
            return
        write_marker(job.run_dir, "running", process)

    try:
        with control.marking:
            write_marker(job.run_dir, "running")
            at_start = beside.start()
            control.tracker.begin(key)
        record.update(concurrent_at_start=at_start, concurrent_max=at_start)
        write_json_atomic(job.run_dir / "run.json", record)
        if control.stop.is_set():
            reasons.append(INTERRUPTED)
        else:
            with (job.run_dir / "run.log").open("wb") as log:
                exit_status, interrupted = run_to_end(
                    command, ctx.root, log, control, on_start=launched, on_poll=beside.sample
                )
            if replaced:
                reasons.append(REPLACED)
            elif interrupted:
                reasons.append(INTERRUPTED)
    except BaseException as err:  # record and re-raise: nothing may stay "running"
        reasons.append(f"driver error: {err!r}")
        if proc is not None:
            exit_status = proc.returncode  # run_to_end has stopped it
        raise
    finally:
        finished = now_iso()
        wall_seconds = None if proc is None else round(time.monotonic() - clock, 3)
        hash_seconds = None
        tracked = control.tracker.end(key)
        if proc is not None:
            beside.sample(force=True)
            with contextlib.suppress(OSError):
                write_marker(job.run_dir, "finishing")
        warnings: list[str] = []
        peak = None
        file_count = output_bytes = None
        try:
            log_path = job.run_dir / "run.log"
            log_text = (
                log_path.read_text(encoding="utf-8", errors="replace") if log_path.exists() else ""
            )
            out = job.run_dir / "output"
            if not reasons:
                reasons = failure_reasons(job, exit_status, out, log_text)
            warnings, peak = log_facts(log_text)
            files = output_files(out)
            file_count, output_bytes = len(files), sum(p.stat().st_size for p in files)
            if not reasons:
                hash_clock = time.monotonic()
                try:
                    write_manifest(job, control.stop)
                    hash_seconds = round(time.monotonic() - hash_clock, 3)
                except Stopped:
                    reasons.append(INTERRUPTED_HASHING)
                except Exception as err:  # a full disk, say: the run is not complete without it
                    reasons.append(f"manifest.sha256 could not be written: {err}")
        except Exception as err:  # an unreadable log or output: the run cannot be complete
            reasons.append(f"the run could not be finished: {err!r}")
        record.update(
            state="failed" if reasons else "complete",
            reason="; ".join(reasons) if reasons else None,
            finished=finished,
            wall_seconds=wall_seconds,
            hash_seconds=hash_seconds,
            exit_status=exit_status,
            peak_memory_gb=peak,
            concurrent_max=max(beside.most, tracked),
            output_file_count=file_count,
            output_bytes=output_bytes,
            warnings=warnings,
        )
        try:
            write_json_atomic(job.run_dir / "run.json", record)
        finally:
            with contextlib.suppress(OSError):
                remove_marker(job.run_dir)
    stopped = reasons in ([INTERRUPTED], [INTERRUPTED_HASHING])
    outcome = "interrupted" if stopped else ("failed" if reasons else "complete")
    took = ", the run never started" if wall_seconds is None else f" in {wall_seconds} s"
    summary = f"{job.label}: {outcome}{took}" + (f": {record['reason']}" if reasons else "")
    if peak is None and proc is not None:
        summary += f" (warning: {NO_PEAK_MEMORY})"
    return outcome, summary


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
    """List every run and probe directory under the work directory with its recorded facts.

    A run recorded ``running`` is shown with what its driver marker says (:func:`driver_state`):
    ``running`` while its driver is alive on this host, ``running (its driver is gone)`` once
    it is not.
    """
    work = ctx.work()
    rows = []
    for kind in ("runs", "probes"):
        for directory in sorted((work / kind).glob("*/*")):
            if not directory.is_dir():
                continue
            state, record = inspect_dir(directory)
            if state == "running":
                state = driver_state(directory)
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
                jobs = max(1, os.cpu_count() or 1)
                record, kept = build_pair(ctx, package, box, jobs, control)
                ok = record.get("exit_status") == 0
                failed += 0 if ok else 1
                done = (
                    "kept the build another invocation made after this one began"
                    if kept
                    else "built"
                )
                print(
                    f"{package}:{box}: {done if ok else 'FAILED'} "
                    f"(exit {record.get('exit_status')}, sha256 {record.get('executable_sha256')})",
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
