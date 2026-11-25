"""Run verification, tree files and the run process group: what the run store checks with.

The run store (:mod:`mimic_bench.store`) runs ``./mimic`` through :class:`CaptureRunner`, checks
each finished run with :func:`verify_run`, and checks the tree files a run reads before and after
each command with :func:`tree_files` and :func:`tree_state`.

:func:`verify_run` verifies a run from what it recorded, because Mimic accepts a run file with a
misspelled key: the exit status, the completion marker and the MD5 of the run file Mimic records
in it, the ``RunProperties/Parameters`` names and values, the model, simulation, file range and
``SubSteps`` and a snapshot's group.

:func:`tree_files` names the tree files a run reads by ``input.tree_type``, compared
case-insensitively as Mimic does: for ``lhalo_binary``, a per-file reader that skips a missing
file with a warning, every tree file of the run's range, for the caller to check; for
``consistent_trees_ascii``, ``consistent_trees_hdf5`` and ``horizontal_hdf5``, which open one
dataset and stop with a fatal error when it is missing, none; any other ``tree_type``
(``lhalo_hdf5`` is a per-file reader the bench does not check) is refused, because a partial box
could pass. :func:`tree_state` records the tree directory, resolved, and each file's size and
modification time, so a later look can tell whether they changed.

:class:`CaptureRunner` starts each ``./mimic`` in its own process group and, on SIGINT or SIGTERM,
starts no more and terminates every group it started.

Usage:
    directory, names = tree_files(mimic_root, input_section)
    verification = verify_run(output_directory, exit_status, expected)
"""

from __future__ import annotations

import json
import os
import signal
import stat
import subprocess
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence

import h5py
import numpy as np

EXECUTABLE = "mimic"
"""The Mimic executable, relative to the Mimic root."""

PER_FILE_TREE_TYPE = "lhalo_binary"
"""The ``input.tree_type`` whose reader reads one ``<tree_name>.<n>`` file per number and skips a
missing file with a warning, and whose files the bench checks. Mimic's file extension for it is
empty."""

DATASET_TREE_TYPES = frozenset(
    {"consistent_trees_ascii", "consistent_trees_hdf5", "horizontal_hdf5"}
)
"""The ``input.tree_type`` values whose reader opens one dataset and stops with a fatal error when
it is missing, so the bench records only the tree directory for them. Any ``tree_type`` in neither
this set nor :data:`PER_FILE_TREE_TYPE` is refused: ``lhalo_hdf5``, for one, is a per-file reader
that skips a missing file with a warning, and the bench does not check its files."""

COMPLETION_MARKER = Path("metadata") / "version_info.json"
"""Written last by a successful run, relative to its output directory."""


class CaptureError(ValueError):
    """A run's tree files that cannot be named: a missing ``input`` key, a file range that is not
    two integers, or a ``tree_type`` whose files the bench does not check."""


@dataclass(frozen=True)
class ExpectedRun:
    """What a verified run must have recorded.

    Attributes:
        parameter_names: The template's ``modules.parameters`` names, in order.
        parameter_values: The text each parameter carried in the run file, by name.
        model: The run file's ``model.name``.
        simulation: The run file's ``simulation.name``.
        first_file: The run file's first tree file.
        last_file: The run file's last tree file.
        substeps: The run file's ``SubSteps``.
        snapshot: A snapshot whose group the master file must hold.
        output_filename: The run file's ``output.output_filename``.
        run_file_md5: The MD5 of the run file's bytes, which Mimic records.
    """

    parameter_names: tuple[str, ...]
    parameter_values: Mapping[str, str]
    model: str
    simulation: str
    first_file: int
    last_file: int
    substeps: int
    snapshot: int
    output_filename: str
    run_file_md5: str


@dataclass(frozen=True)
class Verification:
    """The outcome of :func:`verify_run`.

    Attributes:
        verified: True only when every check held.
        failures: One message per check that failed.
        version: The Mimic version the run reported, when it reported one.
        commit: The Mimic commit the run reported, when it reported one.
        box_size: The run's ``BoxSize``, when readable.
        hubble_h: The run's ``Hubble_h``, when readable.
    """

    verified: bool
    failures: tuple[str, ...]
    version: str | None = None
    commit: str | None = None
    box_size: float | None = None
    hubble_h: float | None = None


def _integer_text(text: Any, path: str) -> int:
    """Parse an integer from a YAML scalar, raising :class:`CaptureError` naming ``path``."""
    try:
        return int(text)
    except (TypeError, ValueError) as exc:
        raise CaptureError(f"{path}: {text!r} is not an integer") from exc


def tree_files(mimic_root: Path, input_section: Mapping[str, Any]) -> tuple[Path, list[str]]:
    """Return the directory and names of the tree files a run reads, as Mimic names them.

    ``tree_type`` is compared case-insensitively, as Mimic does. ``lhalo_binary`` is a per-file
    reader: it reads ``<simulation_dir>/<tree_name>.<n>`` for n from ``first_file`` to
    ``last_file``, skipping a missing file with a warning, so those names are returned for the
    caller to check. ``consistent_trees_ascii``, ``consistent_trees_hdf5`` and ``horizontal_hdf5``
    open one dataset and stop with a fatal error when it is missing, so their names are empty.
    Any other ``tree_type``, ``lhalo_hdf5`` included, is refused: the bench does not check that
    reader's tree files, so a run of a partial box could pass. A relative ``simulation_dir``
    is relative to the Mimic root, the runs' working directory.

    Args:
        mimic_root: The Mimic checkout.
        input_section: The run's ``input`` keys: the simulation's ``simulation_info.yaml``
            values, with the run file's over them.

    Raises:
        CaptureError: If a key is missing, the ``tree_type`` is one whose tree files the bench
            does not check or, for ``lhalo_binary``, the file range is not two integers.
    """
    try:
        directory = Path(mimic_root) / str(input_section["simulation_dir"])
        tree_type = str(input_section["tree_type"])
        kind = tree_type.lower()
        if kind in DATASET_TREE_TYPES:
            return directory, []
        if kind != PER_FILE_TREE_TYPE:
            raise CaptureError(
                f"input.tree_type {tree_type!r}: the bench does not check that reader's tree "
                f"files; it checks {PER_FILE_TREE_TYPE} and accepts "
                f"{', '.join(sorted(DATASET_TREE_TYPES))}"
            )
        tree_name = str(input_section["tree_name"])
    except KeyError as exc:
        raise CaptureError(
            f"input.{exc.args[0]}: set by neither the simulation nor the run file"
        ) from exc
    first = _integer_text(input_section.get("first_file"), "input.first_file")
    last = _integer_text(input_section.get("last_file"), "input.last_file")
    return directory, [f"{tree_name}.{n}" for n in range(first, last + 1)]


def tree_state(directory: Path, names: Sequence[str]) -> dict[str, Any]:
    """Return what the tree files are now: the directory with every link resolved, and per file
    name its ``[size in bytes, modification time in ns]``, or ``None`` when it is not a file."""
    files: dict[str, list[int] | None] = {}
    for name in names:
        try:
            status = (directory / name).stat()
        except OSError:
            status = None
        regular = status is not None and stat.S_ISREG(status.st_mode)
        files[name] = [status.st_size, status.st_mtime_ns] if regular else None
    return {"directory": str(directory.resolve()), "files": files}


def _attribute(attributes: h5py.AttributeManager, name: str) -> Any:
    """Return a ``RunProperties`` attribute as a Python scalar (bytes decoded), or KeyError."""
    value = attributes[name]
    if isinstance(value, np.ndarray):
        if value.size != 1:
            raise KeyError(f"{name} has {value.size} values")
        value = value.reshape(-1)[0]
    if isinstance(value, bytes):
        return value.decode()
    if isinstance(value, np.generic):
        return value.item()
    return value


def _values_match(recorded: str, carried: str) -> bool:
    """True when a recorded parameter value parses to the float the run file carried.

    A carried value that is not a number must be recorded as the same text.
    """
    try:
        carried_float = float(carried)
    except ValueError:
        return recorded == carried
    try:
        return float(recorded) == carried_float
    except ValueError:
        return False


def verify_run(
    output_directory: Path, exit_status: int | None, expected: ExpectedRun
) -> Verification:
    """Verify one finished run from what it recorded.

    A run is verified only when all hold: exit status 0; ``metadata/version_info.json`` exists and
    its ``parameters.parameter_md5_checksum`` is the MD5 of the run file written (so Mimic read
    those bytes); the master file's ``RunProperties/Parameters`` has exactly the expected
    parameter names in order, each value parsing to the float the run file carried;
    ``ModelName``, ``SimulationName``, ``FirstFile``, ``LastFile`` and ``SubSteps`` equal the
    expected ones; and the expected snapshot's group is present.

    Args:
        output_directory: The run's output directory.
        exit_status: The run's exit status, or None when it did not finish.
        expected: What the run must have recorded.

    Returns:
        The verification, with every failed check listed and, where readable, the version,
        commit, ``BoxSize`` and ``Hubble_h`` the run reported.
    """
    output_directory = Path(output_directory)
    failures: list[str] = []
    version = commit = None
    box_size = hubble_h = None
    if exit_status != 0:
        failures.append(f"exit status {exit_status}")
    marker = output_directory / COMPLETION_MARKER
    if not marker.is_file():
        failures.append(f"{COMPLETION_MARKER} is missing")
    else:
        try:
            info = json.loads(marker.read_text())
            version, commit = info.get("version"), info.get("git_commit")
            checksum = (info.get("parameters") or {}).get("parameter_md5_checksum")
            if checksum != expected.run_file_md5:
                failures.append(
                    f"{COMPLETION_MARKER} parameter_md5_checksum is {checksum!r}, the run file's "
                    f"MD5 is {expected.run_file_md5!r}"
                )
        except (OSError, ValueError, AttributeError) as exc:
            failures.append(f"{COMPLETION_MARKER} is unreadable ({exc})")
    master = output_directory / f"{expected.output_filename}.hdf5"
    try:
        with h5py.File(master, "r") as handle:
            properties = handle["RunProperties"]
            attributes = properties.attrs
            box_size = float(_attribute(attributes, "BoxSize"))
            hubble_h = float(_attribute(attributes, "Hubble_h"))
            table = properties["Parameters"][()]
            names = tuple(entry["param_name"].decode() for entry in table)
            values = {entry["param_name"].decode(): entry["value"].decode() for entry in table}
            if names != expected.parameter_names:
                failures.append(
                    f"RunProperties/Parameters names {list(names)} differ from the template's "
                    f"{list(expected.parameter_names)}"
                )
            else:
                for name in names:
                    if not _values_match(values[name], expected.parameter_values[name]):
                        failures.append(
                            f"parameter {name} recorded {values[name]!r}, the run file carried "
                            f"{expected.parameter_values[name]!r}"
                        )
            for name, wanted in (
                ("ModelName", expected.model),
                ("SimulationName", expected.simulation),
                ("FirstFile", expected.first_file),
                ("LastFile", expected.last_file),
                ("SubSteps", expected.substeps),
            ):
                found = _attribute(attributes, name)
                if found != wanted:
                    failures.append(f"RunProperties {name} is {found!r}, expected {wanted!r}")
            if f"Snap{expected.snapshot:03d}" not in handle:
                failures.append(f"snapshot {expected.snapshot} is not in {master.name}")
    except (OSError, KeyError, ValueError, TypeError) as exc:
        failures.append(f"{master.name}: cannot read RunProperties ({exc})")
    return Verification(not failures, tuple(failures), version, commit, box_size, hubble_h)


class CaptureRunner:
    """Starts a command's ``./mimic`` processes and stops them all on request.

    Each process gets its own process group, so :meth:`halt` with ``kill`` terminates whatever it
    started too. Once halted, :meth:`start` starts nothing; the lock makes "check, then start"
    atomic against a halt. The lock is re-entrant because :meth:`halt` runs in a signal handler,
    which may interrupt the main thread inside :meth:`halt` itself.
    """

    def __init__(self) -> None:
        """A runner that has started nothing and is not halted."""
        self._lock = threading.RLock()
        self._running: set[subprocess.Popen] = set()
        self.reason: str | None = None
        self.interrupted = False

    def start(self, arguments: Sequence[str], **options: Any) -> subprocess.Popen | None:
        """Start a process in a new session, or return ``None`` when the runner is halted."""
        with self._lock:
            if self.reason is not None:
                return None
            process = subprocess.Popen(arguments, start_new_session=True, **options)
            self._running.add(process)
            return process

    def finished(self, process: subprocess.Popen) -> None:
        """Forget a process that has been waited for."""
        with self._lock:
            self._running.discard(process)

    def halt(self, reason: str, *, kill: bool) -> None:
        """Start no more runs; with ``kill``, also terminate every running process group.

        Args:
            reason: Why, recorded on every run not started (the first reason given stands).
            kill: True for an interrupt, which also marks the runner interrupted.
        """
        with self._lock:
            self.reason = self.reason or reason
            if kill:
                self.interrupted = True
                for process in list(self._running):
                    _signal_group(process, signal.SIGTERM)


def _signal_group(process: subprocess.Popen, signum: int) -> None:
    """Send a signal to a process's group, ignoring a group that has already gone."""
    try:
        os.killpg(process.pid, signum)
    except OSError:
        pass
