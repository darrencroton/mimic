"""The run store: one verified, reduced Mimic run per physical run key, reused across commands.

The store lives at a calibration spec's ``store`` path. The ``run`` command
(:func:`run_command`) builds a design set (:func:`mimic_bench.design.sobol_design`), or resolves
a stored proposed set (:func:`stored_design`), turns each row into a run file, groups the rows by
run key and makes sure each key has a verified run reduced under the spec's reducer set, running
Mimic only where the store does not already hold one.

Run key. A physical run's key (:func:`run_key`) is the SHA-256 of a canonical JSON of the model,
simulation, first and last tree file, ``SubSteps`` (the design row's, or the template's when the
spec has no ``substeps``), the run file's parameter vector (every ``modules.parameters`` value as
the run file writes it, a searched one as ``repr`` of its float), the SHA-256 of the whole run
file's bytes with ``output.output_directory`` set to :data:`OUTPUT_PLACEHOLDER` (so the module
pipeline, the snapshot list and every other key are covered), the executable's SHA-256 and
``inputs_sha256``. The inert control is not in it (it reaches no run file). Adding a snapshot to
any statistic changes ``output.snapshot_list`` and so re-keys every run: new output is needed for
it. The executable's SHA-256 is the store's canonical one
(:attr:`~mimic_bench.store_inputs.StoreInputs.executable_sha256`): the lineage's origin, whichever
member binary runs (see :mod:`mimic_bench.store_inputs`). The first writing command of a store with
no ``lineage.json`` writes it (:func:`ensure_lineage`); each new attempt records the binary that
made it under ``executable_sha256``.

Layout::

    <store>/.lock                        held by one command at a time (host, PID, start time)
    <store>/inputs-hash-cache.json       the tree files' SHA-256 by path, size and mtime (above)
    <store>/lineage.json                 the binaries whose runs are one executable's
                                         (mimic_bench.store_inputs); not in the manifest
    <store>/adoptions/<trial>/           adopt's evidence runs, one trial store each
                                         (mimic_bench.adopt); not in the manifest
    <store>/manifest.sha256              every file under runs/ and designs/ (``shasum`` format)
    <store>/designs/<set>.csv            the design rows (mimic_bench.design's columns)
    <store>/designs/<set>.json           its provenance: seed, set index, size, scipy and numpy
                                         (a proposed set's: kind, CSV SHA-256, the caller's
                                         provenance; see store_proposed_design)
    <store>/runs/<key>/run.yaml          the run file of the latest attempt
    <store>/runs/<key>/mimic.log         its stdout and stderr
    <store>/runs/<key>/record.json       the key's fields, every attempt (a new one with its
                                         run_inputs and its binary's executable_sha256), the rows
                                         mapped to it, the reductions present (see RECORD_VERSION)
    <store>/runs/<key>/reductions/<reducer-set id>.json   NaN written as null; ``environment``
                                         last (below)
    <store>/output/<key>/                raw output while it is reduced; deleted after each run
                                         or reduction unless a row of that command for the key
                                         says keep

A stored reduction is :func:`mimic_bench.reduction.reduction_json`'s text re-dumped with its own
arguments and one key appended last, ``environment``: the record
(:func:`mimic_bench.environment.environment`) of the process that reduced it (the bench's version,
commit and local changes, the libraries', BLAS and LAPACK versions and the interpreter), so every
other key's text is unchanged. It is provenance only: no command reads it, and neither the
reducer-set identity (definitions and code) nor training (the ``statistics`` entries) depends on
it. It is written each time the key is reduced; a reused reduction keeps its record. Because it
describes the machine, two stores holding the same runs reduced on different machines (or under
other library versions or bench states) have different ``manifest.sha256`` files: such a
difference is not a difference of content.

In ``record.json``, ``status`` is the latest attempt's. A reduction listed in ``reductions`` (with
its file) is usable when the latest attempt's run passed: its status is ``verified``, or
``failed`` only by a reduction (``failed_reduction`` set). A reduction is only ever written after
Mimic's checks passed, so a later reducer set's failure on the same run does not undo it. The
top-level ``verified``
(copied from the latest attempt, as are ``wall_time_s``, ``exit_status``, ``failures``,
``git_commit``, ``version``, ``hubble_h`` and ``box_size``) means only that the checks of
:func:`verify_stored_run` passed; a run can pass them and still be ``failed`` (its reduction
failed, its executable's commit or version differed, or an input changed during it). An attempt
``failed`` only by its reduction names in ``failed_reduction`` the latest reducer-set identity
whose reduction failed on it (a reduction of its kept output that fails later is recorded on it
too, its failure appended); one later reduced from kept output under another identity is recorded
``verified``, its earlier failures appended to the list ``recovered`` (``utc``, ``identity``,
``failures``). ``failed_reduction`` stays on an attempt after it recovers (the recovering identity
is in ``recovered[-1]``), so a reader checks ``status`` first. ``reduction_failures`` holds, per
reducer-set identity, that identity's last reduction failure not since followed by a success under
it (an entry is removed when that identity's reduction succeeds); it is not a complete history,
and it decides nothing. ``output_kept`` says whether ``output/<key>/`` was kept.

Rules, for each key a command needs:

* a readable record whose latest attempt records ``run_inputs`` other than the current ones, and
  of which any attempt passed (``verified``, or ``failed`` only by a reduction), is a failed key,
  reported as ``run-time inputs changed:`` with each changed role and its recorded and
  current SHA-256 (shortened), saying the stored run was made under other run-time inputs, so the
  file must be restored or a new store used (its reductions were made under the superseded
  inputs, and a reduction is not bound to the attempt that made it); the reason is also a command
  error (one ``error: ...`` for the command, naming the first refused key and how many others
  were refused, in :attr:`SetRun.errors`). The command looks for such keys among all it needs
  before any run starts, so when there is one it runs nothing: no key is run or reduced (each
  needing it is reported ``not run``, naming the first refused key), while stored keys are
  still judged and reported (a design, its keep marks and a key's rows may still be written).
  The command exits 2, and nothing is re-run, reduced or rewritten for the key, with or without
  ``--retry-failed``. A key whose attempts all failed, were ``unverified`` or were ``interrupted``
  holds no reduction, so changed inputs refuse it nothing: it follows the rules below (the
  retry it needs after the broken input is fixed), and each re-run records the current inputs.
  Every rule below applies to the other records;
* a record whose latest attempt's run passed (``verified``, or ``failed`` only by a reduction,
  under whatever identity) and that holds a reduction under the requested reducer set, with its
  file, is reused, never re-run: a reduction failure under another identity does not undo it;
* a key that failed for the command (:meth:`StoreCommand.failed_here`, judged from the latest
  attempt only: it is ``failed``, and either by its run or with ``failed_reduction`` the
  command's own reducer-set identity) is reported with that attempt's failures and skipped,
  counted in the summary, and the command exits 2; a skipped key's record is left unchanged
  (the command's rows are not added to it); only the ``--retry-failed`` flag (``retry_failed``)
  re-runs it, as a new attempt under the same key;
* a run whose latest attempt passed Mimic's checks (``verified``, or ``failed`` only because its
  reduction under another reducer-set identity failed) and whose raw output was kept is verified
  again (:func:`verify_stored_run`, with the stored exit status and the run file rebuilt as
  :meth:`StoreCommand._run` builds it) and then reduced from the kept output under the command's
  identity, with no new run; a kept output that fails that verification is re-run as a new
  attempt. A reduction that fails is recorded on the latest attempt (``failed``,
  ``failed_reduction`` the command's identity); a ``failed`` attempt whose reduction now succeeds
  is recorded ``verified``, with what it failed on appended to ``recovered``;
* a verified record without the requested reducer set and with no kept output is re-run as a new
  attempt under the same key (``record.json`` keeps every attempt);
* a record whose latest attempt is ``unverified`` or ``interrupted`` (or ``failed`` only by a
  reduction under another identity, with no kept output) is reported and re-run, and a failing
  re-run exits 2. A re-run that fails its checks is recorded by the previous attempt's status:
  ``failed`` after an ``unverified`` or a run-failed attempt (``failed`` with no
  ``failed_reduction``), ``unverified`` after an ``interrupted``, ``verified`` or
  reduction-only ``failed`` attempt (a first failure of the run). A ``verified`` latest attempt
  is never skipped, whatever ``reduction_failures`` holds from earlier attempts;
* a readable record whose attempts cannot be read (``attempts`` missing, empty or not a list, or
  an entry that is not a mapping, has no string ``status`` or has ``failures`` that are not a list
  of strings; :func:`malformed_record`) is a failed key, reported as ``malformed run record:
  <path>`` with the remedy (archive the record by hand), and the command exits 2; it is never
  re-run, even with ``--retry-failed``, and its record is left byte-unchanged, since a new attempt
  would append to, or overwrite, a history that cannot be read;
* a ``record.json`` that exists but cannot be read (truncated, not JSON, not an object, another
  key's, a directory, a dangling link, or an operating-system refusal: permission denied, a link
  loop, a link below a regular file; decided by :func:`load_record`, the one lookup of each key a
  command needs, made before any run starts) is a failed key, reported as
  ``unreadable run record: <path>`` with the same remedy (archive the key's directory by hand),
  and the command exits 2; it is never re-run, even with ``--retry-failed``, and nothing under the
  key's directory is deleted or rewritten: records are written by temporary file and rename, so
  a present record that cannot be read is corruption or a transient read error;
* a key with no record is run; a leftover ``output/<key>/`` or a ``runs/<key>/`` without a
  ``record.json`` (found absent by the command's one lookup of the key), from an interrupted run,
  is removed before the key runs, never trusted.

Each key is run at most once per command, by one worker, so two workers never write the same
``output/<key>/``. A finished run is verified by :func:`verify_stored_run` (every check
:func:`mimic_bench.capture.verify_run` makes, plus every declared snapshot's group), then reduced
(:func:`mimic_bench.reduction.reduce_run`); a :class:`~mimic_bench.reducers.ReductionError` makes
it a failed run. The git commit and version a run records in ``metadata/version_info.json`` must
equal those of every other run of the same binary in the store (an attempt's ``executable_sha256``,
or for an attempt without one, its key's, the origin's); a difference stops the command (exit 2).

In-process entries. :func:`store_proposed_set` takes the lock, stores a proposed set, updates
the manifest and releases the lock, for a caller that does not hold it. :func:`run_round` is the
one way to run sets, on an already loaded spec (one built in memory with another box, say), under
one lock: either one set resolved from the store (a spec set or a stored proposed set; the ``run``
command, which :func:`run_command` calls after loading the spec, and ``confirm``), or several
proposed sets given with their designs (the benchmark's rounds), which it checks before writing
any and stores. It runs each distinct key once, by :class:`StoreCommand`'s per-key rules, and
returns one :class:`SetRun` per set (:class:`RoundRun`): each design row's run key and each key's
outcome (verified, reused, or failed with its reason) beside the exit status.

Usage:
    status = run_command(spec_path, repo_root, "design", workers=8, timeout_s=900.0, keep=None)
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
``failed_reduction`` and the ``recovered`` list to an attempt. An attempt's ``run_inputs``
(:data:`RUN_INPUTS`) and ``executable_sha256`` (the binary that made it) are additive and leave the
version unchanged."""

VERIFIED = "verified"
UNVERIFIED = "unverified"
FAILED = "failed"
INTERRUPTED = "interrupted"
"""An attempt's ``status``: ``verified`` (and reduced), ``unverified`` (a first failure),
``failed`` (a failing re-run after an ``unverified`` or a run-failed attempt, a reduction error, a
commit or version mismatch, or inputs changed during the run) or ``interrupted``."""

EXIT_OK = 0
EXIT_ERROR = 2

ACTIONS = ("reused", "reduced", "run", "failed", "skipped")
"""What a command did with a key (:class:`Outcome`), in the summary's order."""


class RunInputsChanged(PlannedKeysChanged):
    """:func:`run_round` would read other run-time inputs than its caller requires
    (``expected_run_inputs``): the run keys are unchanged, so the caller tells this stop from a
    changed key by the class. Nothing was stored or run. Exit status 2."""


class BinaryChanged(PlannedKeysChanged):
    """:func:`run_round` would run another binary than its caller requires (its
    ``expected_planned_with`` names ``binary_sha256``) while the run keys are unchanged: another
    member of the store's lineage replaced the binary the caller started with. Nothing was stored
    or run. Exit status 2."""


# Keys and run files.


@dataclass(frozen=True)
class PlannedRun:
    """One physical run a command needs: a key and the design rows that map to it.

    Attributes:
        key: The run key (:func:`run_key`).
        fields: The fields the key hashes.
        document: The run file with ``output.output_directory`` set to :data:`OUTPUT_PLACEHOLDER`.
        rows: ``(set, row id)`` of every row of this command that maps to the key.
        keep: True when any of those rows has ``keep`` 1.
    """

    key: str
    fields: dict[str, Any]
    document: dict
    rows: tuple[tuple[str, str], ...]
    keep: bool


def key_fields(
    document: Mapping[str, Any], executable_sha256: str, inputs_sha256: str
) -> dict[str, Any]:
    """The fields a run key hashes, from a run file whose output directory is the placeholder.

    ``substeps`` is the run file's ``SubSteps``: the design row's, or the template's when the spec
    has no ``substeps``. ``inputs_sha256`` is :attr:`StoreInputs.inputs_sha256`.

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
"""The key fields a run file gives (:func:`key_fields` without the executable's and the inputs'
hashes)."""

KEY_DIFFERS = "key"
"""What :func:`differing_key_fields` names when every field agrees but the record's key is not
the run key of its fields."""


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
    """The names of the key fields in which a stored run differs from the run the spec and
    template plan for a design row, sorted; empty when the run is that one.

    The run file is rebuilt as :func:`plan_runs` builds it (``parameter_values`` and ``substeps``
    as :func:`row_parameters` and the design row give them) and its key fields compared with
    ``fields``, the record's. ``executable_sha256`` and ``inputs_sha256`` are what the run is
    compared against; each left None is taken from ``fields``, so the run is not bound to it.
    When every field agrees but ``key`` is not the run key of the rebuilt fields, the answer is
    :data:`KEY_DIFFERS`.

    Raises:
        RunFileError: If the template cannot build the run file (see
            :func:`~mimic_bench.runfile.build_calibration_run_file`).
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
    """Group a design's rows by run key, in the order each key first appears.

    A spec without ``substeps`` has no SubSteps column; its run files keep the template's.
    """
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
    """Verify a finished run with every check :func:`mimic_bench.capture.verify_run` makes, and
    every declared snapshot.

    ``capture.verify_run`` checks the exit status, the parameter MD5 Mimic recorded against the
    run file's bytes, ``RunProperties/Parameters`` (the template's names in order, each value the
    run file's), ``ModelName`` and ``SimulationName`` against the run file's ``model.name`` and
    ``simulation.name`` (so an executable built for another model or simulation fails),
    ``FirstFile``, ``LastFile`` and ``SubSteps`` against the run file's, and the first declared
    snapshot's group; each other snapshot of ``output.snapshot_list`` must have its group too.

    Args:
        output_directory: The run's output directory.
        exit_status: Its exit status, or None when it did not finish.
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
    """A key's record and the reason it is unreadable: ``(record, None)`` for a readable one,
    ``(None, None)`` only when looking up ``record.json`` itself, without following a link, reports
    that it does not exist, and ``(None, reason)`` for anything else (a directory, a dangling
    link, a file that cannot be read, is not JSON, is not an object or is another key's, or a
    lookup that failed for another reason)."""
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
    """A key's ``record.json``, or None when it is absent or cannot be read at all (not a file,
    not JSON, not an object, or another key's). Callers that only want the record treat both as no
    record; the ``run`` command tells them apart (:func:`load_record`): only an absent record
    is a partial run, which it clears and runs (:meth:`StoreCommand._run`). A record it returns may
    still hold attempts that cannot be read (:func:`malformed_record`), which is another case:
    never cleared, never re-run."""
    return load_record(store, key)[0]


UNREADABLE_RECORD = "unreadable run record"
"""The reason a present ``record.json`` that cannot be read is a failed key
(:func:`unreadable_record`)."""


def unreadable_record(store: Path, key: str, problem: str, *, relative: bool = False) -> str:
    """The failure reason of a key whose ``record.json`` exists but cannot be read, for the
    ``problem`` :func:`load_record` gave. It starts ``unreadable run record: <path>`` and states
    the remedy: records are written by temporary file and rename, so a present record that cannot
    be read is corruption or a transient read error, and the key is never re-run (a new attempt
    would overwrite it), even with ``--retry-failed``; the directory is archived by hand. A
    problem that is an operating-system error adds that, if it was temporary, the command can be
    run again, which judges the key by the usual rules. With ``relative`` the record is named
    relative to the store, as :func:`malformed_record` names it."""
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
"""The reason a readable record whose attempts cannot be read is a failed key
(:func:`malformed_record`)."""


def malformed_record(
    store: Path, key: str, record: Mapping[str, Any], *, relative: bool = False
) -> str | None:
    """The failure reason of a readable record whose attempts cannot be read
    (:func:`attempts_problem`), or None when they can. The reason starts ``malformed run record:
    <path>`` and states the remedy: such a key is a failed key wherever a record's attempts are
    read, and never re-run, even with ``--retry-failed``, since a new attempt would append to (or
    overwrite) a history that cannot be read; the record is archived by hand. With ``relative``
    the record is named relative to the store (``runs/<key>/record.json``), so the reason is the
    same however the store's path is spelled (for a hashed output: ``benchmark.json``)."""
    problem = attempts_problem(record)
    if problem is None:
        return None
    path = (Path() if relative else Path(store)) / RUNS / key / RECORD
    return (
        f"{MALFORMED_RECORD}: {path} ({problem}); its history cannot be read, so the key is "
        f"never re-run: archive {path.parent} by hand (move it out of the store) to run it again"
    )


def latest_status(record: Mapping[str, Any] | None) -> str | None:
    """The status of a record's latest attempt, or None when it has none or its attempts cannot
    be read (:func:`attempts_problem`; the callers that act on a record check that first)."""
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
    (``key_fields.executable_sha256``), with its count of runs. A store with no ``runs/`` has
    none. An entry of ``runs/`` positively known to be no run is skipped: one whose name is
    hidden (``.DS_Store``, say), or one whose type, found with ``stat``, is not a directory; a
    run directory without ``record.json`` (:func:`load_record` finds it absent), or a record that
    gives no executable, counts for nothing. Every other unreadable state refuses, so a store is
    never read as empty because it could not be read.

    Raises:
        StoreError: Naming ``runs/``, if it exists but cannot be listed (a dangling link, a file,
            a refused read); naming the entry, if its type cannot be established (a refused or
            failed ``stat``, a dangling link); or naming the record, if one exists but cannot be
            read (:func:`unreadable_record`): what the store's runs were made by cannot then be
            established.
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
    """The origin a store without a lineage takes (:func:`recorded_executables`, or ``counts``
    when the caller has already read them); writes nothing.

    No recorded executable (no record) gives the binary. Exactly one gives that executable when it
    is the binary, or with ``adopting`` (``adopt`` admitting the binary to its runs) whatever the
    binary is.

    Raises:
        StoreError: If a record cannot be read (naming it), if the records carry more than one
            executable (naming each with its count of runs), or if the one they carry is not the
            binary and ``adopting`` is False (naming both and ``adopt``).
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
    :func:`inferred_origin` gives (reported as ``store lineage: origin <12 digits>``). The caller
    holds the store lock and has written no design or run.

    Raises:
        StoreError: If the lineage is refused (:func:`~mimic_bench.store_inputs.read_lineage`)
            or no origin can be inferred; nothing is written.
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
    """What a command did with one key.

    Attributes:
        key: The run key.
        action: One of :data:`ACTIONS`: ``reused``, ``reduced`` (from kept output), ``run``,
            ``failed`` or ``skipped`` (it failed before and ``--retry-failed`` was not given).
        messages: What to report.
    """

    key: str
    action: str
    messages: list[str] = field(default_factory=list)


class StoreCommand:
    """One ``run`` command over a locked store: plan, run, verify, reduce and record each key."""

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
        (:func:`load_record`): absent, unreadable with its reason, or readable (its attempts
        readable or not, :func:`malformed_record`). :meth:`process` acts on what this read and
        reads no record itself; the store lock is held, so no other command writes one, and each
        key is processed by one worker.

        A readable record whose latest attempt records other run-time inputs than the command's
        and of which any attempt passed (:meth:`_refused_run_inputs`) refuses its key and halts
        the runner (:meth:`_halt`), so that no key is run or reduced when the command will exit 2
        on such a key, whatever order the keys are processed in. The refusal is one command error:
        the first refused key's reason, naming that key and how many others were refused. The
        keys are then processed as usual: each refused key is reported with its own changed roles,
        each key that needs a run or a reduction is reported ``not run``, and stored keys are
        judged and reported.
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
        """Whether a key failed for this command, judged from its latest attempt only: that
        attempt is ``failed`` and either failed by its run (``failed_reduction`` is None) or its
        ``failed_reduction`` is the command's reducer-set identity. An ``unverified``,
        ``interrupted`` or ``verified`` latest attempt, and one ``failed`` only by a reduction
        under another identity, are not failures here; the record-wide ``reduction_failures``
        map is never consulted. A record whose attempts cannot be read (:func:`malformed_record`)
        is a failure here."""
        if attempts_problem(record) is not None:
            return True
        attempt = record["attempts"][-1]
        return attempt.get("status") == FAILED and attempt.get("failed_reduction") in (
            None,
            self.identity,
        )

    @staticmethod
    def _attempt_passed(attempt: Mapping[str, Any]) -> bool:
        """Whether an attempt passed Mimic's checks and every other check of the run:
        ``verified``, or ``failed`` only because its reduction failed."""
        status = attempt.get("status")
        return status == VERIFIED or (
            status == FAILED and attempt.get("failed_reduction") is not None
        )

    @staticmethod
    def _run_passed(record: Mapping[str, Any]) -> bool:
        """Whether the latest attempt passed (:meth:`_attempt_passed`). A record whose attempts
        cannot be read (:func:`malformed_record`) did not pass."""
        if attempts_problem(record) is not None:
            return False
        return StoreCommand._attempt_passed(record["attempts"][-1])

    def _refused_run_inputs(self, record: Mapping[str, Any]) -> list[tuple[str, Any, str | None]]:
        """The changed run-time inputs (:func:`changed_run_inputs`) that refuse a key: those of a
        record with any attempt that passed, whose reductions were made under the superseded
        inputs. A key whose attempts all failed, were unverified or were interrupted holds no
        reduction: it is judged by the status rules, and its re-run records the current inputs."""
        changes = changed_run_inputs(record, self.inputs.run_inputs)
        if changes and any(self._attempt_passed(attempt) for attempt in record["attempts"]):
            return changes
        return []

    def process(self, planned: PlannedRun) -> Outcome:
        """Bring one key to a verified run reduced under the command's reducer set, acting on
        the key's record as :meth:`classify` read it (called first, for every planned key).

        A key whose ``record.json`` is absent is a partial run, cleared and run (:meth:`_run`). A
        ``record.json`` that exists but cannot be read (:func:`unreadable_record`) is a failed key,
        reported with its reason, never re-run (with ``--retry-failed`` too) and left, with the
        rest of the key's directory, unchanged. A readable record whose attempts cannot be read
        (:func:`malformed_record`) is a failed key, reported with its reason, never re-run (with
        ``--retry-failed`` too) and left byte-unchanged: a new attempt would append to, or
        overwrite, a history that cannot be read. A key :meth:`classify` refused for changed
        run-time inputs is a failed key, naming each changed role, never re-run, reduced or
        rewritten (with ``--retry-failed`` too); its reason is already one of the command's errors
        (``fatal``, so :attr:`SetRun.errors` names it). Every other record is judged by the rules
        that follow."""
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
        """Reduce a run's output under the command's reducer set; return an error or None."""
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
        """The key's run file as :meth:`_run` writes it: the planned document with only the
        output directory changed, dumped by the alias-free dumper."""
        document = copy.deepcopy(planned.document)
        document["output"]["output_directory"] = str(output.resolve())
        return document, dump_calibration_run_file(document).encode("utf-8")

    def _reduce_kept(self, planned: PlannedRun, record: dict) -> Outcome:
        """Verify a kept output again and reduce it under the command's reducer set, with no new
        run; then keep the output only when a row of this command marks the key keep.

        The kept output is verified (:func:`verify_stored_run`) with the latest attempt's exit
        status and the run file rebuilt as :meth:`_run` writes it; one that fails is re-run as a
        new attempt. A reduction that fails is recorded on the latest attempt (``failed``,
        ``failed_reduction`` the command's identity, the failure appended to ``failures``). A
        latest attempt ``failed`` only by a reduction under another identity whose reduction now
        succeeds is recorded ``verified``, its earlier failures appended to ``recovered``. A
        halted runner (a signal or a fatal check) leaves the kept output and its
        record untouched, as is a record whose attempts cannot be read (:func:`malformed_record`;
        the key failed)."""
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
        """Run Mimic for a key as a new attempt, then verify, check, reduce and record it. The
        attempt records the binary's SHA-256 under ``executable_sha256`` and the command's run-time
        inputs under ``run_inputs``.

        ``record`` None is a key whose ``record.json`` the command's one lookup
        (:meth:`classify`, under the store lock) found absent: a leftover run directory is cleared
        first. A record given here has readable attempts: :meth:`process` has already reported a
        record whose attempts cannot be read (:func:`malformed_record`) failed, and every record
        that reaches this function comes through it."""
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
        """Compare a run's commit and version with the store's other runs of its binary (two
        member binaries of the lineage may report different commits)."""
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
        """Record an attempt and delete or keep the raw output. A record
        whose attempts cannot be read (:func:`malformed_record`) is left unchanged, the key
        failed."""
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
    """Report every run-file key the spec holds at the template's value (``held_fixed``)."""
    report(f"held fixed at the template's values: {len(spec.held_fixed)} key(s)")
    for held in spec.held_fixed:
        report(f"  {held.key} = {held.value!r} ({held.reason})")


def check_run_arguments(workers: int, timeout_s: float, keep: int | None) -> None:
    """Refuse an unusable worker count, timeout or keep count (exit 2, a usage mistake); a caller
    that runs a set later (``confirm``) checks its arguments with it before storing anything.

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

    The spec's ``held_fixed`` keys (held at the template's values) are reported first.

    SIGINT and SIGTERM, handled while this runs in the main thread (installed before the store
    lock is taken, and the previous handlers restored after it is released), halt the runner and
    kill the running Mimic process groups; the command then records what it has and exits 2.

    Args:
        spec_path: The calibration spec.
        repo_root: The Mimic checkout the spec is loaded against and whose ``./mimic`` runs.
        set_name: The design set to run: one of the spec's, or a stored proposed set.
        workers: Runs at once.
        timeout_s: Seconds one run may take.
        keep: Mark the first ``keep`` rows of the set ``keep`` (raw output kept after reduction);
            None leaves the stored marks.
        retry_failed: Re-run, as a new attempt, each key that failed for the command
            (:meth:`StoreCommand.failed_here`) instead of reporting and skipping it.
        report: Where progress lines and the final counts go.

    Returns:
        0 when every row of the set has a verified run reduced under the spec's reducer set; 2
        otherwise (a failed run or reduction, a failed key skipped without ``retry_failed``, an
        input changed during the command, a commit or version mismatch, an interruption).

    Raises:
        CalibrationSpecError, MetadataError: If the spec or its metadata is refused.
        ExtensionError: If an extension file the spec names, or a component it registers, is
            refused while the spec is loaded.
        SobolDesignError: If the set's name does not match :data:`SET_NAME_PATTERN` (refused
            before any file is written), the set is neither the spec's nor a stored proposed set,
            the stored design differs from the rebuilt one, or a proposed set is refused by
            :func:`stored_design`.
        StoreLockedError: If the store is locked.
        TreeLayoutError: If the run's ``tree_type`` is one whose tree files the bench cannot
            name.
        StoreError, RunFileError, CaptureError, StatisticError: If a check before the first run
            fails or an argument is unusable.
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
"""A key's outcome in a :class:`SetRun`: run (or reduced from kept output) and verified now,
reused from the store, or failed (failed now, or skipped as failed before)."""


@dataclass(frozen=True)
class KeyOutcome:
    """What :func:`run_round` did with one run key.

    Attributes:
        outcome: :data:`KEY_VERIFIED`, :data:`KEY_REUSED` or :data:`KEY_FAILED`.
        reason: Why it failed (the command's messages for the key), or None.
    """

    outcome: str
    reason: str | None = None


@dataclass(frozen=True)
class SetRun:
    """What :func:`run_round` did with one of its sets (:attr:`RoundRun.sets`).

    Attributes:
        status: The ``run`` command's exit status (:data:`EXIT_OK` or :data:`EXIT_ERROR`).
        rows: Each design row's id with its run key, in the design's order.
        keys: Each key's :class:`KeyOutcome`.
        interrupted: Whether SIGINT or SIGTERM halted the command.
        errors: The command's fatal errors (an input changed during it, a commit or version
            mismatch, a stored run made under other run-time inputs), each reported as
            ``error: ...``.
        planned_with: What the command planned its run keys with: ``executable_sha256``,
            ``inputs_sha256`` and ``reducer_set_identity``.
    """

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
    """A set of a round that :func:`run_round` refuses before writing anything: the refusal
    :func:`check_proposed_set` raised for it (its message unchanged, the original exception as
    ``__cause__``), a name the round already holds, exactly or but for case, or a set given
    without a design in a round of several sets.

    Attributes:
        set_name: The refused set's name, as the caller gave it.
    """

    def __init__(self, set_name: Any, message: str) -> None:
        """A refusal of the round's set ``set_name``."""
        super().__init__(message)
        self.set_name = set_name


@dataclass(frozen=True)
class RoundSet:
    """One set of a round (:func:`run_round`).

    Attributes:
        name: The set's name (:func:`check_set_name`; with a design, the rules of
            :func:`check_proposed_set` too).
        design: Its design (:func:`~mimic_bench.design.proposed_design`), stored as a proposed
            set before it is run; None runs the set as the store resolves it
            (:func:`store_design`: a spec set, rebuilt and compared, or a stored proposed set),
            which only a round of this one set may do.
        provenance: Where a design's points came from, as a JSON-writable mapping
            (:func:`store_proposed_design`); None without a design.
        keep: Mark the first ``keep`` rows of the set ``keep`` (raw output kept after reduction),
            as ``run --keep`` does; None leaves the stored marks.
    """

    name: str
    design: SobolDesign | None = None
    provenance: Mapping[str, Any] | None = None
    keep: int | None = None


@dataclass(frozen=True)
class RoundRun:
    """What :func:`run_round` returns.

    Attributes:
        status: The round's aggregate status: :data:`EXIT_ERROR` when any key of the round failed
            (failed now, or skipped as failed before), a fatal error stopped it or a signal
            interrupted it; :data:`EXIT_OK` otherwise.
        sets: Per set, by name in the caller's order, what the round did with it
            (:class:`SetRun`), with the shared-key rule of :func:`run_round`.
        keys: Each distinct key of the round, in canonical order (the order of first appearance
            over the sets, then the rows), with its outcome in the first set that maps to it; for
            printing.
        interrupted: Whether SIGINT or SIGTERM halted the round.
        errors: The round's fatal errors (as :attr:`SetRun.errors`).
        planned_with: What the round planned its run keys with (as :attr:`SetRun.planned_with`).
        started: The keys whose run the round started and that passed, in canonical order: the
            keys the final ``run N`` line counts (a reused key, one reduced from kept output and a
            failed one are not among them).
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
    """Run sets under one store lock: one set resolved from the store (the ``run`` command and
    ``confirm``), or the proposed sets of one round, stored first (the benchmark's rounds).

    ``sets`` are in the caller's canonical order. A set without a design is resolved from the
    store and may only be run alone: in a round of several sets it is refused, as
    :class:`RoundSetError` naming it, and its name is checked (:func:`check_set_name`); both
    before anything is written, the store directory included. Then, with the lock held (taken
    here and released before returning; the caller must not hold it; SIGINT and SIGTERM are
    handled as :func:`run_command` describes, the handlers installed before the lock is taken and
    restored after it is released):

    0. **Guard.** The inputs are prepared and hashed, and a store without a lineage gets one
       (:func:`ensure_lineage`). With ``expected_planned_with`` (the ``executable_sha256``,
       ``inputs_sha256`` and ``reducer_set_identity`` a caller requires, as
       :attr:`SetRun.planned_with` reports them, and optionally ``binary_sha256``, the binary's
       own SHA-256, which :attr:`SetRun.planned_with` does not hold), any that differs raises
       :class:`PlannedKeysChanged` (:class:`BinaryChanged` when only the binary differs); with
       ``expected_run_inputs`` (the run-time inputs a caller read, :attr:`StoreInputs.run_inputs`),
       run-time inputs that differ (:func:`compare_run_inputs`) raise :class:`RunInputsChanged`,
       naming each changed role, so no run is made under inputs the caller did not read. Either
       is raised before any set is stored or any key run; None checks nothing.
    1. **Check.** Every set given with a design is checked by :func:`check_proposed_set`, writing
       nothing. A refusal of any set (a different set already stored under its name, say)
       refuses the whole round before anything is written, as :class:`RoundSetError` (a
       :class:`~mimic_bench.design.SobolDesignError`) naming the set in ``set_name``. So is a
       name given twice in the round, or twice but for case (one file on a case-insensitive
       filesystem).
    2. **Store.** Each set given with a design is stored by :func:`store_proposed_design` (every
       rule its own; a set already stored identically writes nothing).
    3. **Run.** Each set is resolved (:func:`store_design`, which marks a set's first ``keep``
       rows) and its rows planned (:func:`plan_runs`). Each distinct key's record is read once
       (:meth:`StoreCommand.classify`), and a key refused for changed run-time inputs halts the
       runner before any run starts. Each distinct key of the round is then processed once, by
       :class:`StoreCommand`'s per-key rules, in one pool of ``workers`` threads, submitted in
       canonical order (the order of first appearance over the sets, then the rows). A key's
       record gets every ``(set, row)`` of the round that maps to it; its raw output is kept
       when a row of the first set mapping to it says keep, as a run of the sets one after
       another keeps it.
    4. **Manifest.** Once the sets are checked, the manifest is updated once
       (:meth:`StoreManifest.update`), when the round ends, however it ends: every key the round
       wrote is listed, with the design files.

    With ``retry_failed`` each key that failed for the command (:meth:`StoreCommand.failed_here`)
    is re-run as a new attempt instead of skipped. With ``reuse_failures`` every key whose latest
    attempt failed (``unverified``, or ``failed`` for this command) is reused as a failure with
    its stored reason and never re-run, so a caller that reruns sees the same outcome (the default
    is the ``run`` command's behaviour: an ``unverified`` key is re-run).

    So, for every key that does not fail, the records written and each set's :class:`SetRun`
    equal those of rounds of one set each, called set by set in the same order (with the same
    ``reuse_failures``). A key shared by several sets is reported, in the first set that maps to
    it, as it was processed, and in each later set as reused (or failed).

    The differences are confined to a shared key that fails in the round. In every case it is
    processed once here, and each later set reports it failed with the first set's reason. How the
    set-by-set calls differ depends on how it failed:

    * Its run failed (Mimic's exit status, a failed check, a timeout), recorded ``unverified``.
      Here its record's ``rows`` are every ``(set, row)`` of the round that maps to it. Set by
      set, a later set with ``reuse_failures`` (the benchmark's setting) reuses the failure without
      running it or adding its rows, so the record lists the first set's rows only and the reason
      ends ``reused as a failure, not re-run``; without ``reuse_failures`` it re-runs the key as a
      further attempt, adding its own rows and reporting that re-run's failure (a failing re-run is
      recorded ``failed``, and is then skipped as below by any set after it).
    * It is recorded ``failed`` (:meth:`StoreCommand.failed_here`): its reduction under the round's
      reducer set failed (``failed_reduction``), or its run failed again after an earlier run
      failure, or its commit or version differed, or an input changed during it (the last two
      also stop the round). Here, too, its record's ``rows`` are the round's every
      ``(set, row)``. Set by set, a later set skips it as failed under either
      ``reuse_failures``, adding no rows (the record lists the first set's rows only), its reason
      ending ``skipped, --retry-failed re-runs it``.
    * A Python exception was raised while it was processed. Whatever its processing wrote stands,
      usually no record, so no rows. Set by set, a later set would process it again.

    A key that had failed before the round and is skipped, or reused as a failure, is processed
    without a new attempt and adds no rows, here as set by set.

    A key that fails (or a Python exception raised while processing it) fails only its rows: it
    is :data:`KEY_FAILED` in each set mapping to it, not in ``errors``, and the round goes on;
    the exception is a key refused because its stored run was made under other run-time inputs,
    which is also a fatal error, found among the round's keys before any run starts, so the
    round runs or reduces no key. A set's ``status`` is :data:`EXIT_OK` unless one of its keys
    failed, or the round has a fatal error or was interrupted; the round's own ``status`` is
    :data:`EXIT_ERROR` when any key failed. A fatal error (an input changed during the round, a
    commit or version mismatch, a stored run made under other run-time inputs) is in every set's
    ``errors``.

    Args:
        spec: The loaded calibration spec, whose ``store`` is used (one built in memory with
            another box, say).
        sets: The round's sets, in canonical order.
        workers: Runs at once.
        timeout_s: Seconds one run may take.
        retry_failed: Re-run each key that failed for the command (above).
        reuse_failures: Reuse each key whose latest attempt failed as a failure (above).
        expected_planned_with: What the caller requires the run keys to be planned with, or None.
        expected_run_inputs: The run-time inputs the caller read, or None.
        report: Where progress lines and the final counts go.

    Returns:
        The round's results (:class:`RoundRun`).

    Raises:
        RoundSetError: If a set is refused (above); nothing is written.
        SobolDesignError: If a set without a design has a name that does not match
            :data:`SET_NAME_PATTERN` (nothing is written), is neither the spec's nor a stored
            proposed set, or its stored design differs from the rebuilt one or is refused by
            :func:`stored_design`.
        PlannedKeysChanged: If ``expected_planned_with`` differs (:class:`BinaryChanged` when
            only ``binary_sha256`` does); nothing is stored or run.
        RunInputsChanged: If ``expected_run_inputs`` differs; nothing is stored or run.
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
    """Plan a round's rows (:func:`plan_runs`, set by set): each set with its own plan, the
    round's distinct keys in canonical order, and the first set that maps to each key.

    A round key's rows are every ``(set, row)`` of the round that maps to it, in canonical order;
    its ``keep`` is the first such set's, since a set-by-set run keeps or deletes a key's raw
    output when that set processes it, and a later set only reuses the reduction.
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
    """The body of :func:`run_round`, with the store locked: each set's design and plan, the
    round's distinct keys, each key's first set, each key's outcome, the fatal errors and what
    the keys were planned with."""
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
