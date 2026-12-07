"""The run store: one verified, reduced Mimic run per physical run key, reused across commands.

This module holds the run keys, the records and the per-key rules. The lock, the manifest and the
errors are in ``store_files``, the hashed inputs and the lineage in ``store_inputs``, the designs in
``store_designs``. :func:`run_round` is the one run path: ``run`` (:func:`run_command`),
``confirm``, ``adopt`` and the benchmark's rounds all call it. The README's run store section states
the rules for the user; this docstring holds what the code cannot show.

A record, ``runs/<key>/record.json`` (:data:`RECORD_VERSION`), holds the key's fields, every
attempt, the ``(set, row)`` pairs mapped to it, the reductions present and ``reduction_failures``.
Its ``status`` is the latest attempt's, and the other top-level run fields (``verified``,
``wall_time_s``, ``exit_status``, ``failures``, ``git_commit``, ``version``, ``hubble_h``,
``box_size``) are copied from that attempt. ``verified`` means only that the checks of
:func:`verify_stored_run` passed: a run can pass them and still be ``failed``, because its reduction
failed, its executable's commit or version differed, or an input changed during it.

A reduction listed in ``reductions`` is usable when the latest attempt passed (``verified``, or
``failed`` only by a reduction). It is written only after Mimic's checks passed, so another reducer
set's failure on the same run does not undo it. An attempt ``failed`` only by its reduction names in
``failed_reduction`` the latest reducer-set identity whose reduction failed on it; the field stays
after the attempt recovers, so a reader checks ``status`` first. An attempt later reduced from kept
output under another identity is recorded ``verified``, its earlier failures appended to
``recovered`` (``utc``, ``identity``, ``failures``). ``reduction_failures`` holds, per identity, its
last failure not since followed by a success under it: not a history, and it decides nothing.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import shutil
import signal
import stat
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

import h5py
from mimic_bench import store_files
from mimic_bench.calibration_spec import CalibrationSpec, load_calibration_spec
from mimic_bench.capture import (
    EXECUTABLE,
    CaptureRunner,
    ExpectedRun,
    Verification,
    verify_run,
)
from mimic_bench.design import (
    SUBSTEPS_COLUMN,
    SobolDesign,
    SobolDesignError,
)
from mimic_bench.environment import environment
from mimic_bench.provenance import sha256_bytes
from mimic_bench.reducers import ReductionError
from mimic_bench.reduction import read_run_info, reduce_run, reducer_set_identity, reduction_json
from mimic_bench.runfile import (
    FIRST_FILE_PATH,
    LAST_FILE_PATH,
    OUTPUT_FILENAME_PATH,
    PARAMETERS_PATH,
    SUBSTEPS_PATH,
    build_calibration_run_file,
    calibration_snapshots,
    dump_calibration_run_file,
    get_path,
)
from mimic_bench.store_designs import (
    check_proposed_set,
    check_set_name,
    store_design,
    store_proposed_design,
)
from mimic_bench.store_files import (
    RUNS,
    PlannedKeysChanged,
    StoreError,
    StoreLock,
    StoreManifest,
    _canonical,
    _write_atomic,
    _write_json,
)
from mimic_bench.store_inputs import (
    INPUTS_HASH_CACHE,
    ORIGIN,
    RUN_INPUTS,
    Lineage,
    StoreInputs,
    _run_inputs_refusal,
    attempts_problem,
    changed_run_inputs,
    changed_store_inputs,
    compare_run_inputs,
    describe_run_inputs,
    prepare_inputs,
    read_lineage,
    write_lineage,
)

RUN_TIMEOUT_S = 900.0
"""Default seconds one run may take: sized for eight tree files at SubSteps 50 under contention."""

OUTPUT_PLACEHOLDER = "STORE_OUTPUT_DIRECTORY"
"""The ``output.output_directory`` value the run key hashes in place of the real one."""

OUTPUT = "output"
RECORD = "record.json"
REDUCTIONS = "reductions"
RECORD_VERSION = 2
"""The ``record.json`` layout version: 2 adds ``inputs_sha256`` to the key fields, and
``failed_reduction`` and ``recovered`` to an attempt. An attempt's ``run_inputs`` and
``executable_sha256`` are additive and leave the version unchanged."""

VERIFIED = "verified"
UNVERIFIED = "unverified"
FAILED = "failed"
INTERRUPTED = "interrupted"
"""An attempt's ``status``: ``verified`` (and reduced), ``unverified`` (a first failure), ``failed``
(a failing re-run after an ``unverified`` or a run-failed attempt, a reduction error, a commit or
version mismatch, or inputs changed during the run) or ``interrupted``."""

EXIT_OK = 0
EXIT_ERROR = 2

ACTIONS = ("reused", "reduced", "run", "failed", "skipped")
"""What a command did with a key (:class:`Outcome`), in the summary's order."""


class RunInputsChanged(PlannedKeysChanged):
    """:func:`run_round` would read other run-time inputs than its caller read; the keys are
    unchanged."""


class BinaryChanged(PlannedKeysChanged):
    """:func:`run_round` would run another binary than its caller started with; the keys are
    unchanged."""


# Keys and run files.


@dataclass(frozen=True)
class PlannedRun:
    """One physical run a command needs: its key, key fields, run file and the ``(set, row id)``
    rows mapped to it; ``keep`` is true when any of those rows says keep."""

    key: str
    fields: dict[str, Any]
    document: dict
    rows: tuple[tuple[str, str], ...]
    keep: bool


def key_fields(
    document: Mapping[str, Any], executable_sha256: str, inputs_sha256: str
) -> dict[str, Any]:
    """The fields a run key hashes, from a run file whose output directory is the placeholder.

    The inert control is not among them, because it reaches no run file; a changed snapshot list
    changes the run file and so re-keys every run. ``substeps`` is the run file's ``SubSteps``: the
    design row's, or the template's when the spec has no ``substeps``.

    Raises:
        StoreError: If ``output.output_directory`` is not :data:`OUTPUT_PLACEHOLDER`.
    """
    if get_path(document, ("output", "output_directory")) != OUTPUT_PLACEHOLDER:
        raise StoreError("a run key is computed from the run file with the placeholder directory")
    parameters = get_path(document, PARAMETERS_PATH)
    return {
        "model": get_path(document, ("model", "name")),
        "simulation": get_path(document, ("simulation", "name")),
        "first_file": int(get_path(document, FIRST_FILE_PATH)),
        "last_file": int(get_path(document, LAST_FILE_PATH)),
        "substeps": int(get_path(document, SUBSTEPS_PATH)),
        "parameters": {str(name): value for name, value in parameters.items()},
        "run_file_sha256": sha256_bytes(dump_calibration_run_file(document).encode("utf-8")),
        "executable_sha256": executable_sha256,
        "inputs_sha256": inputs_sha256,
    }


def run_key(fields: Mapping[str, Any]) -> str:
    """The run key: the SHA-256 of the canonical JSON of :func:`key_fields`."""
    return sha256_bytes(_canonical(dict(fields)).encode("utf-8"))


RUN_FILE_FIELDS = (
    "model",
    "simulation",
    "first_file",
    "last_file",
    "substeps",
    "parameters",
    "run_file_sha256",
)
"""The key fields a run file gives: :func:`key_fields` without the executable's and the inputs'
hashes."""

KEY_DIFFERS = "key"
"""What :func:`differing_key_fields` names when every field agrees but the record's key is not the
run key of its fields."""


def differing_key_fields(
    spec: CalibrationSpec,
    template: Mapping[str, Any],
    parameter_values: Mapping[str, float],
    substeps: int | None,
    key: str,
    fields: Mapping[str, Any],
    *,
    executable_sha256: str | None = None,
    inputs_sha256: str | None = None,
) -> list[str]:
    """The sorted names of the key fields in which a stored run differs from the run the spec and
    template plan for a design row; empty when it is that run.

    The run file is rebuilt as :func:`plan_runs` builds it and its key fields compared with
    ``fields``, the record's. ``executable_sha256`` and ``inputs_sha256`` are what the run is
    compared against; each left None is taken from ``fields``, so the run is not bound to it. When
    every field agrees but ``key`` is not the run key of the rebuilt fields, the answer is
    :data:`KEY_DIFFERS`.

    Raises:
        RunFileError: If the template cannot build the run file.
    """
    document = build_calibration_run_file(
        template, spec, parameter_values, substeps, OUTPUT_PLACEHOLDER
    )
    rebuilt = key_fields(
        document,
        fields.get("executable_sha256") if executable_sha256 is None else executable_sha256,
        fields.get("inputs_sha256") if inputs_sha256 is None else inputs_sha256,
    )
    differing = sorted(
        name for name in set(rebuilt) | set(fields) if rebuilt.get(name) != fields.get(name)
    )
    if not differing and run_key(rebuilt) != key:
        return [KEY_DIFFERS]
    return differing


def row_parameters(spec: CalibrationSpec, row: Any) -> dict[str, float]:
    """A design row's value of each searched parameter, by name."""
    return {
        parameter.name: float(row.value(parameter.name)) for parameter in spec.parameters.searched
    }


def plan_runs(
    spec: CalibrationSpec,
    template: Mapping[str, Any],
    design: SobolDesign,
    executable_sha256: str,
    inputs_sha256: str,
) -> list[PlannedRun]:
    """Group a design's rows by run key, in the order each key first appears."""
    grouped: dict[str, PlannedRun] = {}
    for row in design.rows:
        substeps = None if spec.substeps is None else int(row.value(SUBSTEPS_COLUMN))
        document = build_calibration_run_file(
            template, spec, row_parameters(spec, row), substeps, OUTPUT_PLACEHOLDER
        )
        fields = key_fields(document, executable_sha256, inputs_sha256)
        key = run_key(fields)
        entry = (design.set_name, row.row_id)
        if key in grouped:
            planned = grouped[key]
            grouped[key] = replace(
                planned, rows=(*planned.rows, entry), keep=planned.keep or bool(row.keep)
            )
        else:
            grouped[key] = PlannedRun(key, fields, document, (entry,), bool(row.keep))
    return list(grouped.values())


# Verification.


def verify_stored_run(
    output_directory: Path,
    exit_status: int | None,
    document: Mapping[str, Any],
    run_bytes: bytes,
    template: Mapping[str, Any],
) -> Verification:
    """Verify a finished run: every check of :func:`mimic_bench.capture.verify_run`, and that each
    other snapshot of ``output.snapshot_list`` has its group.

    Args:
        exit_status: The run's exit status, or None when it did not finish.
        document: The run file as written.
        run_bytes: The run file's bytes.
        template: The template, whose ``modules.parameters`` names (in order) Mimic must record.

    Returns:
        The verification, with every failed check listed.
    """
    snapshots = [int(s) for s in get_path(document, ("output", "snapshot_list"))]
    run_parameters = get_path(document, PARAMETERS_PATH)
    names = tuple(get_path(template, PARAMETERS_PATH))
    expected = ExpectedRun(
        parameter_names=names,
        parameter_values={name: run_parameters[name] for name in names},
        model=get_path(document, ("model", "name")),
        simulation=get_path(document, ("simulation", "name")),
        first_file=int(get_path(document, FIRST_FILE_PATH)),
        last_file=int(get_path(document, LAST_FILE_PATH)),
        substeps=int(get_path(document, SUBSTEPS_PATH)),
        snapshot=snapshots[0],
        output_filename=get_path(document, OUTPUT_FILENAME_PATH),
        run_file_md5=hashlib.md5(run_bytes, usedforsecurity=False).hexdigest(),
    )
    verification = verify_run(Path(output_directory), exit_status, expected)
    failures = list(verification.failures)
    master = Path(output_directory) / f"{expected.output_filename}.hdf5"
    try:
        with h5py.File(master, "r") as handle:
            failures.extend(
                f"snapshot {snapshot} is not in {master.name}"
                for snapshot in snapshots[1:]
                if f"Snap{snapshot:03d}" not in handle
            )
    except OSError:
        pass  # verify_run has already recorded that the master file cannot be read
    return replace(verification, verified=not failures, failures=tuple(failures))


# Records.


def load_record(store: Path, key: str) -> tuple[dict | None, str | None]:
    """A key's record and the reason it is unreadable: ``(record, None)``, ``(None, None)`` only
    when looking up ``record.json`` itself, without following a link, reports that it does not
    exist, and ``(None, reason)`` for anything else (a directory, a dangling link, a file that
    cannot be read, is not JSON, is not an object or is another key's, or a lookup that failed)."""
    path = Path(store) / RUNS / key / RECORD
    try:
        path.lstat()
    except FileNotFoundError:
        return None, None
    except OSError as error:
        return None, f"it cannot be looked up: {error.strerror or error}"
    try:
        record = json.loads(path.read_text())
    except OSError as error:
        return None, f"it cannot be read: {error.strerror or error}"
    except ValueError:
        return None, "it is not valid JSON"
    if not isinstance(record, dict):
        return None, "it is not a JSON object"
    if record.get("key") != key:
        return None, "it names another key"
    return record, None


def read_record(store: Path, key: str) -> dict | None:
    """A key's ``record.json``, or None when it is absent or cannot be read at all.

    For a caller that treats both as no record; a record it returns may still hold attempts that
    cannot be read (:func:`malformed_record`).
    """
    return load_record(store, key)[0]


UNREADABLE_RECORD = "unreadable run record"
"""The reason a present ``record.json`` that cannot be read is a failed key."""


def unreadable_record(store: Path, key: str, problem: str, *, relative: bool = False) -> str:
    """The failure reason of a key whose ``record.json`` exists but cannot be read, for the
    ``problem`` :func:`load_record` gave.

    The key is never re-run (a new attempt would overwrite a record that may only be unreadable for
    now), even with ``--retry-failed``; the reason states the remedy, archiving the directory by
    hand. With ``relative`` the record is named relative to the store.
    """
    path = (Path() if relative else Path(store)) / RUNS / key / RECORD
    temporary = (
        "; if the error was temporary, run the command again (the key is then judged by the "
        "usual rules)"
        if problem.startswith("it cannot be ")
        else ""
    )
    return (
        f"{UNREADABLE_RECORD}: {path} ({problem}); its history cannot be read, so the key is "
        f"never re-run: archive {path.parent} by hand (move it out of the store) to run it again"
        f"{temporary}"
    )


MALFORMED_RECORD = "malformed run record"
"""The reason a readable record whose attempts cannot be read is a failed key."""


def malformed_record(
    store: Path, key: str, record: Mapping[str, Any], *, relative: bool = False
) -> str | None:
    """The failure reason of a readable record whose attempts cannot be read
    (:func:`attempts_problem`), or None when they can.

    The key is never re-run, even with ``--retry-failed``, since a new attempt would append to a
    history that cannot be read; the reason states the remedy. With ``relative`` the record is named
    relative to the store, so the reason is the same however the store's path is spelled.
    """
    problem = attempts_problem(record)
    if problem is None:
        return None
    path = (Path() if relative else Path(store)) / RUNS / key / RECORD
    return (
        f"{MALFORMED_RECORD}: {path} ({problem}); its history cannot be read, so the key is "
        f"never re-run: archive {path.parent} by hand (move it out of the store) to run it again"
    )


def latest_status(record: Mapping[str, Any] | None) -> str | None:
    """The status of a record's latest attempt, or None when it has none or its attempts cannot be
    read."""
    if not record or attempts_problem(record) is not None:
        return None
    return record["attempts"][-1]["status"]


def _new_record(planned: PlannedRun) -> dict[str, Any]:
    """An empty record for a key."""
    return {
        "record_version": RECORD_VERSION,
        "key": planned.key,
        "key_fields": planned.fields,
        "rows": [],
        "attempts": [],
        "status": None,
        "output_kept": False,
        "reductions": {},
        "reduction_failures": {},
    }


def _add_rows(record: dict[str, Any], rows: Sequence[tuple[str, str]]) -> bool:
    """Add ``(set, row id)`` pairs to a record; return whether any was new."""
    present = {tuple(row) for row in record["rows"]}
    new = [list(row) for row in rows if tuple(row) not in present]
    record["rows"] = sorted([*record["rows"], *new])
    return bool(new)


def _summarise(record: dict[str, Any]) -> None:
    """Copy the latest attempt's outcome to the record's top level."""
    attempt = record["attempts"][-1]
    record["status"] = attempt["status"]
    for name in (
        "wall_time_s",
        "exit_status",
        "verified",
        "failures",
        "git_commit",
        "version",
        "hubble_h",
        "box_size",
    ):
        record[name] = attempt.get(name)


def write_record(store: Path, record: dict[str, Any]) -> None:
    """Write a key's ``record.json`` atomically."""
    _write_json(Path(store) / RUNS / record["key"] / RECORD, record)


# The lineage.


def recorded_executables(store: Path) -> dict[str, int]:
    """Each executable SHA-256 the store's readable records carry
    (``key_fields.executable_sha256``), with its count of runs.

    A store with no ``runs/`` has none. An entry of ``runs/`` positively known to be no run is
    skipped: a hidden name, or one that ``stat`` finds not a directory; a run directory without
    ``record.json``, or a record that gives no executable, counts for nothing. Every other
    unreadable state refuses, so a store is never read as empty because it could not be read.

    Raises:
        StoreError: Naming ``runs/``, an entry whose type cannot be established, or a record
            that exists but cannot be read.
    """
    counts: dict[str, int] = {}
    runs = Path(store) / RUNS
    try:
        entries = sorted(runs.iterdir())
    except FileNotFoundError:
        if not runs.is_symlink():  # no runs/: no run
            return counts
        raise StoreError(
            f"{runs}: a link whose target is missing, so the store's runs cannot be read"
        ) from None
    except OSError as exc:
        raise StoreError(f"{runs}: cannot list the store's runs ({exc.strerror or exc})") from exc
    for path in entries:
        if path.name.startswith("."):
            continue
        try:
            directory = stat.S_ISDIR(path.stat().st_mode)
        except OSError as exc:
            raise StoreError(
                f"{path}: cannot inspect an entry of the store's runs ({exc.strerror or exc}), so "
                "the executable of the store's runs cannot be established"
            ) from exc
        if not directory:
            continue
        record, problem = load_record(store, path.name)
        if problem is not None:
            raise StoreError(unreadable_record(store, path.name, problem))
        if record is None:
            continue
        fields = record.get("key_fields")
        executable = fields.get("executable_sha256") if isinstance(fields, Mapping) else None
        if isinstance(executable, str):
            counts[executable] = counts.get(executable, 0) + 1
    return counts


def inferred_origin(
    store: Path,
    binary_sha256: str,
    *,
    adopting: bool = False,
    counts: Mapping[str, int] | None = None,
) -> str:
    """The origin a store without a lineage takes; writes nothing. ``counts`` are
    :func:`recorded_executables`', when the caller has read them.

    No recorded executable gives the binary. Exactly one gives that executable when it is the
    binary, or, with ``adopting`` (``adopt`` admitting the binary to its runs), whatever the binary
    is.

    Raises:
        StoreError: If a record cannot be read, the records carry more than one executable, or
            the one they carry is not the binary and ``adopting`` is False.
    """
    counts = recorded_executables(store) if counts is None else counts
    if not counts:
        return binary_sha256
    if len(counts) > 1:
        listed = ", ".join(f"{executable}: {count} run(s)" for executable, count in counts.items())
        raise StoreError(
            f"{store}: the store's runs were made by {len(counts)} executables ({listed}), so no "
            "origin can be chosen for its lineage: use a new store"
        )
    [recorded] = counts
    if recorded != binary_sha256 and not adopting:
        raise StoreError(
            f"{store}: the executable {binary_sha256[:12]} did not make the store's runs (they "
            f"are {recorded[:12]}'s): run `adopt` to admit it to them, or use a new store"
        )
    return recorded


def ensure_lineage(store: Path, binary_sha256: str, *, report: Callable[[str], None]) -> Lineage:
    """The store's lineage, written first when it has none: its one member the origin
    :func:`inferred_origin` gives. The caller holds the store lock and has written no design or run.

    Raises:
        StoreError: If the lineage is refused or no origin can be inferred; nothing is written.
    """
    lineage = read_lineage(store)
    if lineage is not None:
        return lineage
    origin = inferred_origin(store, binary_sha256)
    lineage = Lineage(({"sha256": origin, "role": ORIGIN, "utc": store_files._utc_now()},))
    write_lineage(store, lineage)
    report(f"store lineage: origin {origin[:12]}")
    return lineage


# One command.


@dataclass
class Outcome:
    """What a command did with one key: an action from :data:`ACTIONS` and its messages."""

    key: str
    action: str
    messages: list[str] = field(default_factory=list)


class StoreCommand:
    """One ``run`` command over a locked store: classify, then run, verify, reduce and record each
    key."""

    def __init__(
        self,
        spec: CalibrationSpec,
        inputs: StoreInputs,
        identity: str,
        timeout_s: float,
        runner: CaptureRunner,
        manifest: StoreManifest,
        retry_failed: bool = False,
        reuse_failures: bool = False,
    ) -> None:
        """A command ready to run planned keys; ``retry_failed`` re-runs a key that failed for it
        (:meth:`failed_here`) instead of skipping it; ``reuse_failures`` also skips, as failed with
        its stored reason, a key whose latest attempt is ``unverified`` (never re-run)."""
        self.spec = spec
        self.inputs = inputs
        self.identity = identity
        self.timeout_s = timeout_s
        self.runner = runner
        self.manifest = manifest
        self.retry_failed = retry_failed
        self.reuse_failures = reuse_failures
        self.store = spec.store
        self._lock = threading.Lock()
        self.fatal: list[str] = []
        self._found: dict[str, tuple[dict | None, str | None]] = {}
        self._refused: dict[str, str] = {}
        self._builds: dict[str, tuple[Any, Any, str]] = {}
        for record in self._records():
            if malformed_record(self.store, record["key"], record) is not None:
                # Its builds are not trusted; its key is a failed key when a command plans it.
                continue
            fields = record.get("key_fields")
            fields = fields if isinstance(fields, Mapping) else {}
            for attempt in record["attempts"]:
                if attempt.get("status") == VERIFIED:
                    # The binary that made it; an attempt without the field, the origin.
                    binary = attempt.get("executable_sha256", fields.get("executable_sha256"))
                    self._builds.setdefault(
                        binary, (attempt.get("git_commit"), attempt.get("version"), record["key"])
                    )

    def _records(self) -> list[dict]:
        """Every readable record in the store."""
        runs = self.store / RUNS
        if not runs.is_dir():
            return []
        found = (read_record(self.store, path.name) for path in sorted(runs.iterdir()))
        return [record for record in found if record is not None]

    def _halt(self, message: str) -> None:
        """Record a reason the command must exit 2 and start no more runs."""
        with self._lock:
            self.fatal.append(message)
        self.runner.halt(message, kill=False)

    def classify(self, planned: Sequence[PlannedRun]) -> None:
        """Before any key is dispatched, read each distinct planned key's record once
        (:func:`load_record`).

        :meth:`process` acts on what this read and reads no record itself; the store lock is held,
        so no other command writes one. A key refused for changed run-time inputs
        (:meth:`_refused_run_inputs`) halts the runner, so that no key is run or reduced whatever
        order the keys are processed in; the refusal is one command error naming the first refused
        key and how many others.
        """
        for key in dict.fromkeys(entry.key for entry in planned):
            record, problem = load_record(self.store, key)
            self._found[key] = (record, problem)
            if record is None or malformed_record(self.store, key, record) is not None:
                continue
            changes = self._refused_run_inputs(record)
            if changes:
                self._refused[key] = _run_inputs_refusal(changes)
        if self._refused:
            first, *others = self._refused
            more = f" and {len(others)} other run keys" if others else ""
            self._halt(f"{self._refused[first]}; refused: run key {first}{more}")

    def failed_here(self, record: Mapping[str, Any]) -> bool:
        """Whether a key failed for this command, judged from its latest attempt only: that attempt
        is ``failed`` and either by its run (``failed_reduction`` is None) or by a reduction under
        the command's reducer-set identity. A record whose attempts cannot be read is a failure
        here."""
        if attempts_problem(record) is not None:
            return True
        attempt = record["attempts"][-1]
        return attempt.get("status") == FAILED and attempt.get("failed_reduction") in (
            None,
            self.identity,
        )

    @staticmethod
    def _attempt_passed(attempt: Mapping[str, Any]) -> bool:
        """Whether an attempt passed Mimic's checks: ``verified``, or ``failed`` only because its
        reduction failed."""
        status = attempt.get("status")
        return status == VERIFIED or (
            status == FAILED and attempt.get("failed_reduction") is not None
        )

    @staticmethod
    def _run_passed(record: Mapping[str, Any]) -> bool:
        """Whether the latest attempt passed; a record whose attempts cannot be read did not."""
        if attempts_problem(record) is not None:
            return False
        return StoreCommand._attempt_passed(record["attempts"][-1])

    def _refused_run_inputs(self, record: Mapping[str, Any]) -> list[tuple[str, Any, str | None]]:
        """The changed run-time inputs that refuse a key: those of a record with any attempt that
        passed, whose reductions were made under the superseded inputs. A key none of whose attempts
        passed holds no reduction and is judged by the status rules."""
        changes = changed_run_inputs(record, self.inputs.run_inputs)
        if changes and any(self._attempt_passed(attempt) for attempt in record["attempts"]):
            return changes
        return []

    def process(self, planned: PlannedRun) -> Outcome:
        """Bring one key to a verified run reduced under the command's reducer set, acting on the
        record :meth:`classify` read.

        The rules are the README's *Reuse*. A key whose record is unreadable or malformed, or that
        :meth:`classify` refused for changed run-time inputs, is a failed key: reported with its
        reason, never re-run or reduced (with ``--retry-failed`` too) and left unchanged. A record
        absent is a partial run, cleared and run.
        """
        record, problem = self._found.pop(planned.key)
        if problem is not None:
            self.manifest.touch_run(planned.key)  # its listed files are inspected again
            return Outcome(
                planned.key,
                "failed",
                [f"{planned.key}: {unreadable_record(self.store, planned.key, problem)}"],
            )
        if record is None:
            return self._run(planned, None, None)
        malformed = malformed_record(self.store, planned.key, record)
        if malformed is not None:
            return Outcome(planned.key, "failed", [f"{planned.key}: {malformed}"])
        if planned.key in self._refused:
            return Outcome(planned.key, "failed", [f"{planned.key}: {self._refused[planned.key]}"])
        status = latest_status(record)
        output = self.store / OUTPUT / planned.key
        failures = "; ".join(record["attempts"][-1].get("failures") or []) or status
        # Reused whenever the latest attempt's run passed: a reduction is written only after
        # Mimic's checks passed, and another identity's reduction failure does not undo it.
        if (
            self._run_passed(record)
            and self.identity in record.get("reductions", {})
            and self._reduction_path(planned.key).is_file()
        ):
            outcome = Outcome(planned.key, "reused")
            changed = _add_rows(record, planned.rows)
            if planned.keep and not record.get("output_kept"):
                outcome.messages.append(
                    f"{planned.key}: --keep has no effect, the run was already reduced and "
                    "its raw output deleted"
                )
            if changed:
                self.manifest.touch_run(planned.key)
                write_record(self.store, record)
            return outcome
        if self.reuse_failures and status == UNVERIFIED:
            # Reused as a failure: re-running it could change its outcome, and with it whatever
            # the caller derived from that outcome (the benchmark's swarm).
            return Outcome(
                planned.key,
                "skipped",
                [f"{planned.key}: {status} ({failures}); reused as a failure, not re-run"],
            )
        if self.failed_here(record):
            # The latest attempt's own failures: its run's, or its reduction's when that alone
            # failed (recorded there as "reduction failed: ..."), never an older attempt's.
            why = failures
            if not self.retry_failed:
                return Outcome(
                    planned.key,
                    "skipped",
                    [f"{planned.key}: failed ({why}); skipped, --retry-failed re-runs it"],
                )
            return self._run(planned, record, f"failed ({why}), re-run (--retry-failed)")
        if self._run_passed(record):
            if record.get("output_kept") and output.is_dir():
                return self._reduce_kept(planned, record)
            if status == VERIFIED:
                return self._run(planned, record, "re-run: no kept output for the new reducer set")
        return self._run(planned, record, f"previous attempt {status} ({failures}), re-run")

    def _reduction_path(self, key: str) -> Path:
        return self.store / RUNS / key / REDUCTIONS / f"{self.identity}.json"

    def _reduce(self, planned: PlannedRun, output: Path, record: dict) -> str | None:
        """Reduce a run's output under the command's reducer set; return an error or None.

        The reduction file is :func:`~mimic_bench.reduction.reduction_json`'s text re-dumped with
        one key appended last, ``environment``, so every other key's text is unchanged. It is
        provenance only: nothing reads it back and no identity depends on it.
        """
        try:
            master = output / f"{get_path(planned.document, OUTPUT_FILENAME_PATH)}.hdf5"
            reduction = reduce_run(self.spec, output, read_run_info(master))
            if reduction.identity != self.identity:
                raise ReductionError(
                    f"reducer-set identity {reduction.identity} differs from the command's "
                    f"{self.identity} (a code file changed during the command)"
                )
        except ReductionError as exc:
            record["reduction_failures"][self.identity] = str(exc)
            return str(exc)
        # The reducing process's environment is appended last, as provenance, by re-dumping the
        # finished text with reduction_json's own arguments: every other key's text is unchanged.
        document = json.loads(reduction_json(reduction))
        document["environment"] = environment()
        _write_json(self._reduction_path(planned.key), document)
        record["reductions"][self.identity] = {
            "written_utc": store_files._utc_now(),
            "volume": reduction.definition["volume"],
        }
        record["reduction_failures"].pop(self.identity, None)
        return None

    def _stored_run_file(self, planned: PlannedRun, output: Path) -> tuple[dict, bytes]:
        """The key's run file as :meth:`_run` writes it: the planned document with only the output
        directory changed."""
        document = copy.deepcopy(planned.document)
        document["output"]["output_directory"] = str(output.resolve())
        return document, dump_calibration_run_file(document).encode("utf-8")

    def _reduce_kept(self, planned: PlannedRun, record: dict) -> Outcome:
        """Verify a kept output again and reduce it under the command's reducer set, with no new
        run; keep the output only when a row of this command marks the key keep.

        A kept output that fails verification is re-run as a new attempt. A halted runner leaves the
        output and the record untouched.
        """
        malformed = malformed_record(self.store, planned.key, record)
        if malformed is not None:
            return Outcome(planned.key, "failed", [f"{planned.key}: {malformed}"])
        if self.runner.reason is not None:
            return Outcome(planned.key, "failed", [f"{planned.key}: not run: {self.runner.reason}"])
        output = self.store / OUTPUT / planned.key
        attempt = record["attempts"][-1]
        document, run_bytes = self._stored_run_file(planned, output)
        verification = verify_stored_run(
            output, attempt.get("exit_status"), document, run_bytes, self.inputs.template
        )
        if not verification.verified:
            reason = "; ".join(verification.failures)
            return self._run(planned, record, f"kept output failed verification ({reason}), re-run")
        self.manifest.touch_run(planned.key)
        _add_rows(record, planned.rows)
        error = self._reduce(planned, output, record)
        if error is not None:
            # Recorded on the latest attempt, as _run records it: failed by its reduction under
            # this identity, so failed_reduction names the latest identity that failed on it.
            attempt.update(
                status=FAILED,
                failed_reduction=self.identity,
                failures=[*(attempt.get("failures") or []), f"reduction failed: {error}"],
            )
            _summarise(record)
        elif attempt.get("status") == FAILED:
            attempt.setdefault("recovered", []).append(
                {
                    "utc": store_files._utc_now(),
                    "identity": self.identity,
                    "failures": attempt.get("failures") or [],
                }
            )
            attempt.update(status=VERIFIED, failures=[])
            _summarise(record)
        record["output_kept"] = planned.keep
        if not planned.keep:
            shutil.rmtree(output)
        write_record(self.store, record)
        if error:
            return Outcome(planned.key, "failed", [f"{planned.key}: reduction failed: {error}"])
        return Outcome(planned.key, "reduced")

    def _run(self, planned: PlannedRun, record: dict | None, reason: str | None) -> Outcome:
        """Run Mimic for a key as a new attempt, then verify, check, reduce and record it.

        ``record`` None is a key whose ``record.json`` :meth:`classify` found absent: a leftover run
        directory is cleared first. A record given here has readable attempts.
        """
        key = planned.key
        messages = [f"{key}: {reason}"] if reason else []
        if self.runner.reason is not None:
            return Outcome(key, "failed", [*messages, f"{key}: not run: {self.runner.reason}"])
        self.manifest.touch_run(key)  # before anything under it is cleared or written
        run_directory = self.store / RUNS / key
        output = self.store / OUTPUT / key
        if record is None:
            if run_directory.exists():  # a partial run: record.json found absent by classify
                shutil.rmtree(run_directory)
            record = _new_record(planned)
        if output.exists():  # never trusted: a leftover or superseded output
            shutil.rmtree(output)
        run_directory.mkdir(parents=True, exist_ok=True)
        # Only a previous run failure (unverified, or failed by its run rather than by a reduction)
        # makes a failing re-run failed; after anything else it is a first failure, unverified.
        last = record["attempts"][-1] if record["attempts"] else {}
        previous_run_failed = last.get("status") == UNVERIFIED or (
            last.get("status") == FAILED and last.get("failed_reduction") is None
        )
        # The key's document with only the output directory changed, written by the same
        # alias-free dumper, so the stored bytes with the placeholder hash to run_file_sha256.
        document, run_bytes = self._stored_run_file(planned, output)
        run_file = run_directory / "run.yaml"
        _write_atomic(run_file, run_bytes)
        attempt: dict[str, Any] = {
            "started_utc": store_files._utc_now(),
            "executable_sha256": self.inputs.binary_sha256,
            RUN_INPUTS: dict(self.inputs.run_inputs),
        }
        started = time.monotonic()
        exit_status = None
        failures: list[str] = []
        with (run_directory / "mimic.log").open("wb") as log:
            process = self.runner.start(
                [f"./{EXECUTABLE}", "-q", str(run_file.resolve())],
                cwd=self.inputs.mimic_root,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
            )
            if process is None:
                return Outcome(key, "failed", [*messages, f"{key}: not run: {self.runner.reason}"])
            try:
                exit_status = process.wait(timeout=self.timeout_s)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except OSError:  # the group has already gone
                    pass
                process.wait()
                failures.append(f"timed out after {self.timeout_s} s")
            finally:
                self.runner.finished(process)
        attempt["wall_time_s"] = round(time.monotonic() - started, 3)
        attempt["exit_status"] = exit_status
        if self.runner.interrupted and exit_status != 0:
            attempt.update(status=INTERRUPTED, verified=False, failures=[INTERRUPTED])
            return self._finish(
                record, planned, attempt, output, keep_output=False, messages=messages
            )
        verification = verify_stored_run(
            output, exit_status, document, run_bytes, self.inputs.template
        )
        failures.extend(verification.failures)
        attempt.update(
            verified=verification.verified and not failures,
            git_commit=verification.commit,
            version=verification.version,
            hubble_h=verification.hubble_h,
            box_size=verification.box_size,
        )
        if attempt["verified"]:
            status = VERIFIED
        elif previous_run_failed:  # the re-run of a key whose run failed failed too
            status = FAILED
        else:
            status = UNVERIFIED
        changed = changed_store_inputs(self.inputs)
        if changed:
            message = f"{', '.join(changed)} changed during the command"
            failures.append(message)
            self._halt(message)
            status = FAILED
        if attempt["verified"] and not changed:
            mismatch = self._check_build(planned, verification)
            if mismatch:
                failures.append(mismatch)
                status = FAILED
        if status == VERIFIED:
            error = self._reduce(planned, output, record)
            if error:
                failures.append(f"reduction failed: {error}")
                status = FAILED
                # Failed only by its reduction: kept output may be reduced under another identity.
                attempt["failed_reduction"] = self.identity
        attempt["status"] = status
        attempt["failures"] = failures
        # Kept only when a row of this command marks the key keep, and only an output Mimic's
        # own checks verified, even if its reduction or a later check then failed.
        keep_output = planned.keep and bool(attempt["verified"])
        return self._finish(record, planned, attempt, output, keep_output, messages)

    def _check_build(self, planned: PlannedRun, verification: Verification) -> str | None:
        """Compare a run's commit and version with the store's other runs of its binary; a
        difference halts the command (exit 2).

        Two member binaries of the lineage may report different commits, so the comparison is per
        binary.
        """
        executable = self.inputs.binary_sha256
        reported = (verification.commit, verification.version)
        with self._lock:
            known = self._builds.get(executable)
            if known is None:
                self._builds[executable] = (*reported, planned.key)
                return None
        if known[:2] == reported:
            return None
        message = (
            f"run {planned.key} recorded git commit {reported[0]!r} and version {reported[1]!r}, "
            f"but run {known[2]} of the same executable (SHA-256 {executable}) recorded "
            f"{known[0]!r} and {known[1]!r}"
        )
        self._halt(message)
        return message

    def _finish(
        self,
        record: dict,
        planned: PlannedRun,
        attempt: dict,
        output: Path,
        keep_output: bool,
        messages: list[str],
    ) -> Outcome:
        """Record an attempt and delete or keep the raw output; a record whose attempts cannot be
        read is left unchanged, the key failed."""
        if record.get("attempts") != [] and attempts_problem(record) is not None:
            malformed = malformed_record(self.store, planned.key, record)
            return Outcome(planned.key, "failed", [*messages, f"{planned.key}: {malformed}"])
        _add_rows(record, planned.rows)
        record["attempts"].append(attempt)
        _summarise(record)
        record["output_kept"] = keep_output
        if not keep_output and output.exists():
            shutil.rmtree(output)
        write_record(self.store, record)
        if attempt["status"] == VERIFIED:
            return Outcome(planned.key, "run", messages)
        failures = "; ".join(attempt.get("failures") or [])
        return Outcome(
            planned.key, "failed", [*messages, f"{planned.key}: {attempt['status']}: {failures}"]
        )


def report_held_fixed(spec: CalibrationSpec, report: Callable[[str], None]) -> None:
    """Report every run-file key the spec holds at the template's value."""
    report(f"held fixed at the template's values: {len(spec.held_fixed)} key(s)")
    for held in spec.held_fixed:
        report(f"  {held.key} = {held.value!r} ({held.reason})")


def check_run_arguments(workers: int, timeout_s: float, keep: int | None) -> None:
    """Refuse an unusable worker count, timeout or keep count; a caller that runs a set later checks
    its arguments with it before storing anything.

    Raises:
        StoreError: Naming the option and the value.
    """
    if isinstance(workers, bool) or not isinstance(workers, int) or workers < 1:
        raise StoreError(f"--workers: must be a positive integer, found {workers!r}")
    if not timeout_s > 0:
        raise StoreError(f"--timeout-s: must be positive, found {timeout_s!r}")
    if keep is not None and keep < 0:
        raise StoreError(f"--keep: must be zero or more, found {keep!r}")


def run_command(
    spec_path: Path,
    repo_root: Path,
    set_name: str,
    *,
    workers: int = 8,
    timeout_s: float = RUN_TIMEOUT_S,
    keep: int | None = None,
    retry_failed: bool = False,
    report: Callable[[str], None] = print,
) -> int:
    """Run the ``run`` command: make every row of a design set a verified, reduced stored run.

    The spec's ``held_fixed`` keys are reported first. The rest is :func:`run_round` for the one
    set, whose docstring holds the signal handling and the refusals.

    Args:
        set_name: The design set to run: one of the spec's, or a stored proposed set.
        keep: Mark the first ``keep`` rows of the set ``keep`` (raw output kept after
            reduction); None leaves the stored marks.

    Returns:
        :data:`EXIT_OK` when every row has a verified run reduced under the spec's reducer set,
            else :data:`EXIT_ERROR`.

    Raises:
        CalibrationSpecError, MetadataError, ExtensionError: If the spec, its metadata or an
            extension it names is refused.
        SobolDesignError, StoreLockedError, TreeLayoutError, StoreError, RunFileError,
            CaptureError, StatisticError: As :func:`run_round`.
    """
    check_run_arguments(workers, timeout_s, keep)
    spec = load_calibration_spec(Path(spec_path), Path(repo_root))
    result = run_round(
        spec,
        [RoundSet(set_name, keep=keep)],
        workers=workers,
        timeout_s=timeout_s,
        retry_failed=retry_failed,
        report=report,
    )
    return result.sets[set_name].status


KEY_VERIFIED = "verified"
KEY_REUSED = "reused"
KEY_FAILED = "failed"
"""A key's outcome in a :class:`SetRun`: run (or reduced from kept output) and verified now, reused
from the store, or failed (failed now, or skipped as failed before)."""


@dataclass(frozen=True)
class KeyOutcome:
    """What :func:`run_round` did with one run key: :data:`KEY_VERIFIED`, :data:`KEY_REUSED` or
    :data:`KEY_FAILED`, and the failure's reason (the command's messages for the key), or None."""

    outcome: str
    reason: str | None = None


@dataclass(frozen=True)
class SetRun:
    """What :func:`run_round` did with one of its sets (:attr:`RoundRun.sets`): its exit status,
    each design row's id with its run key, each key's :class:`KeyOutcome`, whether a signal
    interrupted the command, the command's fatal errors (each reported as ``error: ...``) and what
    it planned its run keys with."""

    status: int
    rows: tuple[tuple[str, str], ...]
    keys: Mapping[str, KeyOutcome]
    interrupted: bool = False
    errors: tuple[str, ...] = ()
    planned_with: Mapping[str, str] = field(default_factory=dict)


_KEY_OUTCOMES = {
    "reused": KEY_REUSED,
    "reduced": KEY_VERIFIED,
    "run": KEY_VERIFIED,
    "failed": KEY_FAILED,
    "skipped": KEY_FAILED,
}
"""How a command's :data:`ACTIONS` map to a :class:`KeyOutcome`."""


# Running sets: one resolved from the store, or a round of proposed sets.


class RoundSetError(SobolDesignError):
    """A set of a round that :func:`run_round` refuses before writing anything; ``set_name`` is the
    refused set's name."""

    def __init__(self, set_name: Any, message: str) -> None:
        """A refusal of the round's set ``set_name``."""
        super().__init__(message)
        self.set_name = set_name


@dataclass(frozen=True)
class RoundSet:
    """One set of a round (:func:`run_round`): its name, its design, the provenance of the design's
    points and ``keep``.

    A set with a ``design`` is stored as a proposed set before it runs. One without is run as the
    store resolves it (:func:`store_design`: a spec set, or a stored proposed set), which only a
    round of that one set may do. ``keep`` marks the first ``keep`` rows keep, as ``run --keep``
    does; None leaves the stored marks.
    """

    name: str
    design: SobolDesign | None = None
    provenance: Mapping[str, Any] | None = None
    keep: int | None = None


@dataclass(frozen=True)
class RoundRun:
    """What :func:`run_round` returns.

    Attributes:
        status: :data:`EXIT_ERROR` when any key of the round failed (failed now, or skipped as
            failed before), a fatal error stopped it or a signal interrupted it; :data:`EXIT_OK`
            otherwise.
        keys: Each distinct key of the round, in canonical order, with its outcome in the first
            set that maps to it.
        started: The keys whose run the round started and that passed, in canonical order: the
            keys the final ``run N`` line counts.
    """

    status: int
    sets: Mapping[str, SetRun]
    keys: Mapping[str, KeyOutcome]
    interrupted: bool = False
    errors: tuple[str, ...] = ()
    planned_with: Mapping[str, str] = field(default_factory=dict)
    started: tuple[str, ...] = ()


def run_round(
    spec: CalibrationSpec,
    sets: Sequence[RoundSet],
    *,
    workers: int = 8,
    timeout_s: float = RUN_TIMEOUT_S,
    retry_failed: bool = False,
    reuse_failures: bool = False,
    expected_planned_with: Mapping[str, str] | None = None,
    expected_run_inputs: Mapping[str, str] | None = None,
    report: Callable[[str], None] = print,
) -> RoundRun:
    """Run sets under one store lock: one set resolved from the store (``run``, ``confirm``), or the
    proposed sets of one round, stored first (the benchmark's rounds).

    ``sets`` are in the caller's canonical order. The lock is taken here and released before
    returning, so the caller must not hold it. SIGINT and SIGTERM halt the runner and kill the
    running Mimic process groups (the handlers are installed before the lock is taken and restored
    after it is released, in the main thread only); the round then records what it has and its
    status is :data:`EXIT_ERROR`. Before anything is written, a set without a design given in a
    round of several sets, or whose name does not match the pattern, is refused. With the lock held:

    0. **Guard.** The inputs are prepared and hashed, and a store without a lineage gets one
       (:func:`ensure_lineage`). ``expected_planned_with`` (``executable_sha256``, ``inputs_sha256``
       and ``reducer_set_identity``, as :attr:`SetRun.planned_with` reports them, and optionally
       ``binary_sha256``, the binary's own) must equal what the round plans with, else
       :class:`PlannedKeysChanged` (:class:`BinaryChanged` when only the binary differs).
       ``expected_run_inputs`` must equal the current run-time inputs, else
       :class:`RunInputsChanged` names each changed role. Either is raised before any set is stored
       or any key run; None checks nothing.
    1. **Check.** Every set given with a design is checked by :func:`check_proposed_set`, writing
       nothing. A refusal of any set refuses the whole round as :class:`RoundSetError`, as does a
       name given twice, exactly or but for case.
    2. **Store.** Each set given with a design is stored by :func:`store_proposed_design`.
    3. **Run.** Each set is resolved (:func:`store_design`) and its rows planned
       (:func:`plan_runs`). Each distinct key's record is read once (:meth:`StoreCommand.classify`),
       and each distinct key is then processed once, by :class:`StoreCommand`'s per-key rules, in
       one pool of ``workers`` threads, submitted in canonical order (the order of first appearance
       over the sets, then the rows). A key's record gets every ``(set, row)`` of the round that
       maps to it; its raw output is kept when a row of the first set that maps to it says keep.
    4. **Manifest.** The manifest is updated once (:meth:`StoreManifest.update`), when the round
       ends, however it ends.

    With ``retry_failed`` each key that failed for the command (:meth:`StoreCommand.failed_here`) is
    re-run as a new attempt instead of skipped. With ``reuse_failures`` every key whose latest
    attempt failed is reused as a failure with its stored reason and never re-run, so a caller that
    reruns sees the same outcome.

    For every key that does not fail, the records written and each set's :class:`SetRun` equal those
    of rounds of one set each, called set by set in the same order. A key shared by several sets is
    reported, in the first set that maps to it, as it was processed, and in each later set as reused
    (or failed). The difference is a shared key that fails in the round: it is processed once, and
    each later set reports it failed with the first set's reason, where set by set a later set might
    re-run it (without ``reuse_failures``) or add its own rows.

    A key that fails, or whose processing raises a Python exception, fails only its rows: it is
    :data:`KEY_FAILED` in each set that maps to it, not in ``errors``, and the round goes on. The
    exception is a key refused because its stored run was made under other run-time inputs, which is
    also a fatal error, found before any run starts, so the round runs or reduces no key. A fatal
    error (an input changed during the round, a commit or version mismatch, such a refused key) is
    in every set's ``errors``. A set's ``status`` is :data:`EXIT_OK` unless one of its keys failed
    or the round has a fatal error or was interrupted.

    Args:
        spec: The loaded calibration spec, whose ``store`` is used.
        expected_planned_with: What the caller requires the run keys to be planned with, or
            None.
        expected_run_inputs: The run-time inputs the caller read, or None.

    Returns:
        The round's results (:class:`RoundRun`).

    Raises:
        RoundSetError: If a set is refused; nothing is written.
        SobolDesignError: If a set without a design has a name outside
            :data:`~mimic_bench.store_designs.SET_NAME_PATTERN` (nothing is written), is neither
            the spec's nor a stored proposed set, or its stored design differs from the rebuilt
            one.
        PlannedKeysChanged, RunInputsChanged: As step 0; nothing is stored or run.
        StoreLockedError: If the store is locked.
        StoreError, TreeLayoutError, RunFileError, CaptureError, StatisticError: If a check
            before the first run fails or an argument is unusable, no lineage origin can be
            inferred, or the binary is not a member of the store's lineage; nothing is stored or
            run.
    """
    sets = tuple(sets)
    keeps = [entry.keep for entry in sets if entry.keep is not None]
    check_run_arguments(workers, timeout_s, min(keeps, default=None))
    for entry in sets:
        if entry.design is None:
            if len(sets) > 1:
                raise RoundSetError(
                    entry.name,
                    f"set {entry.name!r} is given without a design in a round of {len(sets)} "
                    "sets: a set resolved from the store is run alone, so the round is refused",
                )
            check_set_name(spec, entry.name)
    store = spec.store
    store.mkdir(parents=True, exist_ok=True)
    runner = CaptureRunner()
    previous: dict[int, Any] = {}
    # The handlers are installed before the lock is taken and restored after it is released, so
    # no signal arrives while the lock is held without them (which would leave a stale lock).
    if threading.current_thread() is threading.main_thread():
        for signum in (signal.SIGINT, signal.SIGTERM):
            previous[signum] = signal.signal(signum, lambda *_: runner.halt(INTERRUPTED, kill=True))
    try:
        with StoreLock(store):
            per_set, planned, first_set, outcomes, errors, planned_with = _round_locked(
                spec,
                sets,
                workers,
                timeout_s,
                runner,
                report,
                retry_failed,
                reuse_failures,
                expected_planned_with,
                expected_run_inputs,
            )
    finally:
        for signum, handler in previous.items():
            signal.signal(signum, handler)
    interrupted = runner.interrupted
    round_keys: dict[str, KeyOutcome] = {}
    for entry in planned:
        outcome = outcomes[entry.key]
        mapped = _KEY_OUTCOMES[outcome.action]
        reason = ("; ".join(outcome.messages) or outcome.action) if mapped == KEY_FAILED else None
        round_keys[entry.key] = KeyOutcome(mapped, reason)
    results: dict[str, SetRun] = {}
    for design, set_planned in per_set:
        name = design.set_name
        key_of = {row: entry.key for entry in set_planned for row in entry.rows}
        rows = tuple((row.row_id, key_of[(name, row.row_id)]) for row in design.rows)
        keys: dict[str, KeyOutcome] = {}
        for entry in set_planned:
            outcome = round_keys[entry.key]
            if outcome.outcome == KEY_VERIFIED and first_set[entry.key] != name:
                outcome = KeyOutcome(KEY_REUSED)  # processed for an earlier set of the round
            keys[entry.key] = outcome
        failed = any(outcome.outcome == KEY_FAILED for outcome in keys.values())
        status = EXIT_ERROR if failed or errors or interrupted else EXIT_OK
        results[name] = SetRun(status, rows, keys, interrupted, errors, planned_with)
    failed = any(outcome.outcome == KEY_FAILED for outcome in round_keys.values())
    status = EXIT_ERROR if failed or errors or interrupted else EXIT_OK
    started = tuple(entry.key for entry in planned if outcomes[entry.key].action == "run")
    return RoundRun(status, results, round_keys, interrupted, errors, planned_with, started)


def _check_round(spec: CalibrationSpec, sets: Sequence[RoundSet]) -> None:
    """Check every set of a round as :func:`store_proposed_design` would, writing nothing, and
    refuse a name the round holds twice, exactly or but for case.

    Raises:
        RoundSetError: Naming the first refused set, in the caller's order.
    """
    seen: dict[str, str] = {}
    for entry in sets:
        if entry.design is None:  # resolved from the store, alone in its round (run_round)
            continue
        try:
            check_proposed_set(spec, entry.name, entry.design, entry.provenance)
        except SobolDesignError as exc:
            raise RoundSetError(entry.name, str(exc)) from exc
        folded = entry.name.casefold()
        if folded in seen:
            raise RoundSetError(
                entry.name,
                f"proposed set {entry.name!r} is given twice in one round (as {seen[folded]!r} "
                "too, equal but for case or exactly); a case-insensitive filesystem gives both "
                "one file, so the round is refused",
            )
        seen[folded] = entry.name


def _plan_round(
    spec: CalibrationSpec, inputs: StoreInputs, designs: Sequence[SobolDesign]
) -> tuple[list[tuple[SobolDesign, list[PlannedRun]]], list[PlannedRun], dict[str, str]]:
    """Plan a round's rows set by set: each set with its own plan, the round's distinct keys in
    canonical order, and the first set that maps to each key.

    A round key's rows are every ``(set, row)`` of the round that maps to it; its ``keep`` is the
    first such set's, as a set-by-set run keeps or deletes a key's raw output when that set
    processes it.
    """
    per_set = []
    merged: dict[str, PlannedRun] = {}
    first_set: dict[str, str] = {}
    for design in designs:
        planned = plan_runs(
            spec, inputs.template, design, inputs.executable_sha256, inputs.inputs_sha256
        )
        per_set.append((design, planned))
        for entry in planned:
            known = merged.get(entry.key)
            if known is None:
                merged[entry.key] = entry
                first_set[entry.key] = design.set_name
            else:
                merged[entry.key] = replace(known, rows=(*known.rows, *entry.rows))
    return per_set, list(merged.values()), first_set


def _round_locked(
    spec: CalibrationSpec,
    sets: Sequence[RoundSet],
    workers: int,
    timeout_s: float,
    runner: CaptureRunner,
    report: Callable[[str], None],
    retry_failed: bool,
    reuse_failures: bool,
    expected: Mapping[str, str] | None,
    expected_run_inputs: Mapping[str, str] | None,
) -> tuple[
    list[tuple[SobolDesign, list[PlannedRun]]],
    list[PlannedRun],
    dict[str, str],
    dict[str, Outcome],
    tuple[str, ...],
    dict[str, str],
]:
    """The body of :func:`run_round`, with the store locked: each set's design and plan, the round's
    distinct keys, each key's first set and outcome, the fatal errors and what the keys were planned
    with."""
    report_held_fixed(spec, report)
    inputs = prepare_inputs(spec, spec.store / INPUTS_HASH_CACHE)
    inputs = replace(
        inputs, lineage=ensure_lineage(spec.store, inputs.binary_sha256, report=report)
    )
    identity = reducer_set_identity(spec, inputs.helpers)
    planned_with = {
        "executable_sha256": inputs.executable_sha256,
        "inputs_sha256": inputs.inputs_sha256,
        "reducer_set_identity": identity,
    }
    names = ", ".join(str(entry.name) for entry in sets) or "none"
    if expected is not None:
        # The binary itself too when the caller names it, so a switch between two members of
        # the lineage stops it; it is not one of what the keys were planned with.
        guarded = dict(planned_with)
        if "binary_sha256" in expected:
            guarded["binary_sha256"] = inputs.binary_sha256
        differing = [name for name, value in guarded.items() if expected.get(name) != value]
        changed = [f"{name} {expected.get(name)} -> {guarded[name]}" for name in differing]
        if differing == ["binary_sha256"]:
            raise BinaryChanged(
                f"round of sets {names}: {changed[0]}: the binary the command started with was "
                "replaced by another member of the store's lineage (the run keys are unchanged); "
                "nothing was stored or run: run the command again with one binary in place"
            )
        if changed:
            raise PlannedKeysChanged(
                f"round of sets {names}: its run keys would be planned with another "
                f"{'; '.join(changed)} than expected (a rebuild, changed tree files or a reducer "
                "edit); nothing was stored or run"
            )
    if expected_run_inputs is not None:
        moved = compare_run_inputs(expected_run_inputs, inputs.run_inputs)
        if moved:
            raise RunInputsChanged(
                f"round of sets {names}: its runs would read other run-time inputs than expected "
                f"({describe_run_inputs(moved)}; a file changed since the caller read it); "
                "nothing was stored or run: restore the file, or use a new store"
            )
    _check_round(spec, sets)
    manifest = StoreManifest(spec.store)
    # Updated once, however the body ends, so every key it wrote is listed.
    try:
        for entry in sets:
            if entry.design is not None:
                store_proposed_design(spec, entry.name, entry.design, entry.provenance, report)
        designs = [store_design(spec, entry.name, entry.keep, report) for entry in sets]
        per_set, planned, first_set = _plan_round(spec, inputs, designs)
        command = StoreCommand(
            spec, inputs, identity, timeout_s, runner, manifest, retry_failed, reuse_failures
        )
        # Decided before the pool starts, so no key is run in an order that reaches a refused
        # key late.
        command.classify(planned)
        report(
            f"store {spec.store}: sets {names}: "
            f"{sum(len(design.rows) for design in designs)} rows, {len(planned)} runs, "
            f"reducer set {identity[:12]}, inputs {inputs.inputs_sha256[:12]}, "
            f"snapshots {calibration_snapshots(spec)}"
        )
        outcomes: dict[str, Outcome] = {}
        with ThreadPoolExecutor(max_workers=workers) as pool:
            # Submitted in canonical order: the pool starts them in that order.
            futures = {pool.submit(command.process, entry): entry for entry in planned}
            for future in as_completed(futures):
                entry = futures[future]
                try:
                    outcome = future.result()
                except Exception as exc:  # recorded as that key's failure; the round goes on
                    manifest.touch_run(entry.key)  # whatever it wrote is listed
                    outcome = Outcome(entry.key, "failed", [f"{entry.key}: error: {exc!r}"])
                for message in outcome.messages:
                    report(message)
                outcomes[entry.key] = outcome
    except BaseException:  # listed too; an update failure does not replace the exception
        manifest.update_after_error(report)
        raise
    # Before the status is decided, so a signal that arrives during the update counts.
    manifest.update(designs=True, report=report)
    changed = changed_store_inputs(inputs)
    if changed:
        command.fatal.append(f"{', '.join(changed)} changed during the command")
    counts = {
        action: sum(1 for outcome in outcomes.values() if outcome.action == action)
        for action in ACTIONS
    }
    for message in dict.fromkeys(command.fatal):
        report(f"error: {message}")
    if runner.interrupted:
        report("error: interrupted")
    report(
        f"reused {counts['reused']}, reduced from kept output {counts['reduced']}, "
        f"run {counts['run']}, failed {counts['failed']}, skipped failed {counts['skipped']}"
    )
    errors = tuple(dict.fromkeys(command.fatal))
    return per_set, planned, first_set, outcomes, errors, planned_with
