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
it.

``inputs_sha256`` (:func:`inputs_digest`) is the SHA-256 of the canonical JSON of the SHA-256 of
each tree file the runs read, by file name, and of the scale-factor list they read, so a tree file
or scale-factor list replaced between commands changes every key. The tree files are those
:func:`mimic_bench.capture.tree_files` names for the ``tree_type`` the run's ``input`` block
resolves to (``simulation_info.yaml``'s, with the template's over it): for ``lhalo_binary``, files
``first_file`` to ``last_file`` of the box; for ``horizontal_hdf5``, one ``snapshot_NNN.h5`` per
scale factor of the list (not the dataset's ``forests.h5``, which the reader never opens). Every
other tree type is refused (:class:`~mimic_bench.capture.TreeLayoutError`, exit 1) before any
run. It is computed once per command, in :func:`prepare_inputs`.

Hashing every tree file is costly for a large box (the whole-box confirmation hashes 512 files; a
``horizontal_hdf5`` dataset's snapshot files can hold gigabytes), so :func:`prepare_inputs` may
use a cache, ``<store>/inputs-hash-cache.json``: per tree file, by its resolved path, the size,
``st_mtime_ns`` and SHA-256 last hashed. A file whose size and modification time equal the cached
ones takes the cached SHA-256 without being read. The trade-off:
a file replaced by one of the same size and the same modification time (a copy that preserves
times, or a clock set back) is not detected, and keeps its old key. The cache is read and written
only under the store lock, written atomically (a temporary file, then a rename), and ignored and
rebuilt when it is corrupt or unreadable; a write that fails is not fatal (its temporary file is
removed and the hashes just computed are used). It is not in the manifest.

Run-time inputs. Besides what the key hashes, a run reads two kinds of file at run time, which
:func:`run_time_inputs` hashes into a mapping from a role to a SHA-256:

* ``simulation_info``: ``simulations/<simulation.name>/simulation_info.yaml`` (cosmology, box and
  input metadata), hashed as the SHA-256 of the canonical JSON (sorted keys, no spaces) of its
  content read with YAML's base loader, which keeps every scalar as its text (so ``8`` and
  ``0o10`` stay distinct, as Mimic's reader treats them), and with a repeated key refused
  (:class:`StoreError`, naming the key), as the bench's own loader refuses one (a base loader keeps
  the last of two repeated keys, where Mimic reads the first). The two path-valued keys
  ``input.simulation_dir`` and ``input.snapshot_list_file`` are left out of the content: the
  files they name are already hashed (the tree files and the scale-factor list, in
  ``inputs_sha256``), so moving the data names nothing new, and a relocation edit refuses nothing
  (the mid-command check, on the file's bytes, still reports one made while a command runs). An
  edit to a comment or the layout changes nothing.
* ``data:<path relative to the repository>``: every regular file below
  ``models/<model.name>/modules/`` with no path component (below ``modules/``) beginning with
  ``.``, not under a ``_tests`` or ``__pycache__`` directory, and whose suffix is not one of
  :data:`NOT_DATA_SUFFIXES` (``.c``, ``.h``, ``.md``, ``.txt``, ``.py``, ``.yaml``, and an
  editor's or a patch's leftovers: ``.orig``, ``.bak``, ``.rej``, ``.swp``, ``.tmp``) and does not
  end in ``~``, hashed by its bytes: the package's data files (tables a module reads when it
  starts, such as cooling-function tables). Directory links below ``modules/`` are followed (a
  file is named by its path through the link; a loop is not followed again). A link whose target
  is missing is no data file (a recorded role is then reported ``absent``); a directory that
  cannot be listed or a candidate file that cannot be inspected for another reason is a
  :class:`StoreError`. A package with none records only ``simulation_info``.

Everything else a run reads is in the key: the compiled-in sources (the executable's hash), the
run file, the tree files and the scale-factor list. Mimic reads another simulation config when the
run file sets ``simulation.config``; the bench reads only the package's own, so a template that
sets it is refused (:func:`~mimic_bench.runfile.check_calibration_template`). The run-time inputs
are not in the key, so the stored runs keep their keys: each new attempt records them in
``record.json`` under ``run_inputs`` (:data:`RUN_INPUTS`), and a key whose latest attempt records
other ones is refused when any of its attempts passed (a key none of whose attempts passed follows
the status rules) (below; :func:`changed_run_inputs`, the one comparison, which the readers of
a stored run, :func:`mimic_bench.training.training_data`,
:func:`mimic_bench.rescore.incompatibility` and ``confirm`` in :mod:`mimic_bench.benchmark`, apply
too). A latest attempt that records none
(every attempt written before they were recorded) is unrecorded: reused as before, never stamped,
since nothing shows its inputs were the current ones. The record's layout version is unchanged: the
field is additive.

Layout::

    <store>/.lock                        held by one command at a time (host, PID, start time)
    <store>/inputs-hash-cache.json       the tree files' SHA-256 by path, size and mtime (above)
    <store>/manifest.sha256              every file under runs/ and designs/ (``shasum`` format)
    <store>/designs/<set>.csv            the design rows (mimic_bench.design's columns)
    <store>/designs/<set>.json           its provenance: seed, set index, size, scipy and numpy
                                         (a proposed set's: kind, CSV SHA-256, the caller's
                                         provenance; see store_proposed_design)
    <store>/runs/<key>/run.yaml          the run file of the latest attempt
    <store>/runs/<key>/mimic.log         its stdout and stderr
    <store>/runs/<key>/record.json       the key's fields, every attempt (a new one with its
                                         run_inputs), the rows mapped to it, the reductions
                                         present (see RECORD_VERSION)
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
  error (``error: ...``, in :attr:`SetRun.errors`). The command looks for such keys among all it
  needs before it starts any work, so when there is one it runs nothing: no key is run or reduced
  (each needing it is reported ``not run``), while stored keys are still judged and reported. The
  command exits 2, and nothing is re-run, reduced or rewritten for the key, with or without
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
  key's, a directory, a dangling link; decided by :func:`_load_record`) is a failed key, reported as
  ``unreadable run record: <path>`` with the same remedy (archive the key's directory by hand),
  and the command exits 2; it is never re-run, even with ``--retry-failed``, and nothing under the
  key's directory is deleted or rewritten: records are written by temporary file and rename, so
  a present record that cannot be read is corruption or a transient read error;
* a key with no record is run; a leftover ``output/<key>/`` or a ``runs/<key>/`` without a
  ``record.json`` (confirmed absent), from an interrupted run, is removed before the key runs,
  never trusted.

Each key is run at most once per command, by one worker, so two workers never write the same
``output/<key>/``. A finished run is verified by :func:`verify_stored_run` (every check
:func:`mimic_bench.capture.verify_run` makes, plus every declared snapshot's group), then reduced
(:func:`mimic_bench.reduction.reduce_run`); a :class:`~mimic_bench.reducers.ReductionError` makes
it a failed run. The git commit and version a run records in ``metadata/version_info.json`` must
equal those of every other run of the same executable SHA-256 in the store; a difference stops the
command (exit 2).

Before a command the tree files the runs read are checked (as :func:`mimic_bench.capture.tree_files`
and :func:`~mimic_bench.capture.tree_state` do) and hashed, and the executable, the template,
``simulation_info.yaml`` (its bytes), the model package's data files, the scale-factor list and
Mimic's two helpers are hashed; after each run and after the command they are checked again, and any
change stops the command (exit 2), so an executable swapped mid-command cannot mislabel runs.

The manifest (:class:`StoreManifest`) is updated once per storing step, when the step ends,
however it ends (temp file and rename): once per command for ``run``, once per round for the
benchmark, and once for each proposed set or region wave stored on its own (so ``confirm``, which
stores its set and then runs it, updates it twice). The lines under each key the step wrote, and
under ``designs/``, are recomputed, and every other line is kept as it was. A file present that
cannot be read is left out, counted and reported in one line, and never fails the command. When
``manifest.sha256`` is absent, unreadable or malformed, the step rebuilds it from every file under
``runs/`` and ``designs/``. It is not verified when a command starts: a key's directory edited or
archived by hand keeps its old lines until a command writes under that key, and a command killed,
or whose manifest write failed, leaves it behind; removing ``manifest.sha256`` makes the next
command that writes to the store rebuild it in full.

A command holds ``<store>/.lock``, created with ``O_EXCL``, and removes it when it ends, interrupted
or not. An existing lock refuses the command (:class:`StoreLockedError`); a stale lock, left only
by a crash or SIGKILL, is never removed by the instrument.

A design set's name must match :data:`SET_NAME_PATTERN` in full (one path component of ASCII
letters, digits, ``.``, ``_`` and ``-``, starting with a letter or digit, at most 64 characters);
any other name is refused before any file is written.

Proposed sets. Besides the spec's own Sobol sets, the store holds *proposed* sets: rows at points
an analysis chose (:func:`mimic_bench.design.proposed_design`), stored once by
:func:`store_proposed_design` and never overwritten. Every reader of a stored set (the ``run``
command, :func:`mimic_bench.training.training_data`, ``emulate --validate``) goes through one
resolver, :func:`stored_design`: a spec set is rebuilt and compared with its stored CSV; any other
name must be a stored proposed set whose CSV still hashes as recorded and whose every row the
current spec maps from its unit coordinates to the stored values, bit for bit.

In-process entries. :func:`store_proposed_set` takes the lock, stores a proposed set, updates
the manifest and releases the lock, for a caller that does not hold it. :func:`run_set` is the
``run`` command on an already loaded spec (one built in memory with another box, say), returning
beside the exit status each design row's run key and each key's outcome (verified, reused, or
failed with its reason); :func:`run_command` loads the spec and calls it. :func:`run_round` stores
and runs several proposed sets as one round under one lock: it checks every set before writing
any, stores them, then runs each distinct key of the round once, with
:func:`run_set`'s per-key rules, returning one :class:`SetRun` per set (:class:`RoundRun`).

Usage:
    status = run_command(spec_path, repo_root, "design", workers=8, timeout_s=900.0, keep=None)
"""

from __future__ import annotations

import copy
import datetime
import hashlib
import json
import os
import re
import shutil
import signal
import socket
import stat
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

import h5py
import numpy as np
import scipy
import yaml
from mimic_bench.calibration_spec import CalibrationSpec, load_calibration_spec
from mimic_bench.capture import (
    EXECUTABLE,
    PER_FILE_TREE_TYPE,
    CaptureRunner,
    ExpectedRun,
    Verification,
    tree_files,
    tree_state,
    verify_run,
)
from mimic_bench.design import (
    SUBSTEPS_COLUMN,
    SUBSTEPS_DRAWN_COLUMN,
    SobolDesign,
    SobolDesignError,
    cell_text,
    parse_sobol_design,
    proposed_cells,
    refuse_spec_set_name,
    same_design,
    sobol_columns,
    sobol_design,
    sobol_design_text,
    sobol_seed,
    spec_set_names,
    with_keep,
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
    check_calibration_template,
    dump_calibration_run_file,
    get_path,
    parse_template,
)
from mimic_bench.statistics import MimicHelpers, load_mimic_helpers

RUN_TIMEOUT_S = 900.0
"""Default seconds one run may take: sized for eight tree files at SubSteps 50 under contention."""

OUTPUT_PLACEHOLDER = "STORE_OUTPUT_DIRECTORY"
"""The ``output.output_directory`` value the run key hashes in place of the real one."""

LOCK_NAME = ".lock"
RUNS = "runs"
OUTPUT = "output"
DESIGNS = "designs"
RECORD = "record.json"
REDUCTIONS = "reductions"
MANIFEST = "manifest.sha256"
"""The store manifest's name: the format ``shasum -a 256 -c`` reads from inside the store."""
INPUTS_HASH_CACHE = "inputs-hash-cache.json"
"""The tree files' hash cache, in the store's top directory (see the module docstring)."""
INPUTS_HASH_CACHE_VERSION = 1
"""The hash cache's layout version; a cache of any other version is ignored."""
HASH_CHUNK_BYTES = 1 << 20
"""Bytes read at a time when a tree file is hashed."""
RECORD_VERSION = 2
"""The ``record.json`` layout version: 2 adds ``inputs_sha256`` to the key fields, and
``failed_reduction`` and the ``recovered`` list to an attempt. An attempt's ``run_inputs``
(:data:`RUN_INPUTS`) is additive and leaves the version unchanged."""

RUN_INPUTS = "run_inputs"
"""The attempt field holding the run-time inputs it ran under (:func:`run_time_inputs`)."""
SIMULATION_INFO_ROLE = "simulation_info"
"""The run-time input role of the simulation package's ``simulation_info.yaml``."""
DATA_ROLE_PREFIX = "data:"
"""The prefix of a model package data file's role, followed by its path relative to the
repository."""
NOT_DATA_SUFFIXES = frozenset(
    {".c", ".h", ".md", ".txt", ".py", ".yaml", ".orig", ".bak", ".rej", ".swp", ".tmp"}
)
"""The suffixes of the files below a package's ``modules/`` that are not run-time data: sources
(compiled into the executable), documentation and metadata, and the leftovers of an editor or a
patch (a name ending ``~`` is one too)."""
PATH_VALUED_INPUT_KEYS = ("simulation_dir", "snapshot_list_file")
"""The ``input`` keys of ``simulation_info.yaml`` that hold a path and are left out of the
``simulation_info`` hash (see the module docstring)."""
NOT_DATA_DIRECTORIES = frozenset({"_tests", "__pycache__"})
"""The directories below a package's ``modules/`` whose files are not run-time data."""
RUN_INPUTS_CHANGED = "run-time inputs changed"
"""The reason a key whose latest attempt recorded other run-time inputs, and of which any attempt
passed, is a failed key (a key none of whose attempts passed follows the status rules)."""

SET_NAME_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
"""What a design set's name must match in full (``re.fullmatch``): it names files in
``designs/``. The ASCII-only class excludes newlines, control characters and Unicode
normalization variants."""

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


class StoreLockedError(ValueError):
    """The store is locked by another command (or by a crashed one, whose lock is stale)."""


class StoreError(RuntimeError):
    """A command that cannot start or must stop: a failed check of the trees, executable,
    template, simulation metadata or helpers, or an unusable argument. Exit status 2."""


class PlannedKeysChanged(StoreError):
    """:func:`run_set` (or :func:`run_round`) would plan its run keys with another executable,
    inputs or reducer set than its caller requires (``expected_planned_with``); nothing was run.
    Exit status 2."""


class RunInputsChanged(PlannedKeysChanged):
    """:func:`run_round` would read other run-time inputs than its caller requires
    (``expected_run_inputs``): the run keys are unchanged, so the caller tells this stop from a
    changed key by the class. Nothing was stored or run. Exit status 2."""


def _utc_now() -> str:
    """The current UTC time in ISO 8601."""
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def _canonical(document: Any) -> str:
    """Canonical JSON: sorted keys, no whitespace, no NaN."""
    return json.dumps(document, sort_keys=True, separators=(",", ":"), allow_nan=False)


def write_atomic(path: Path, data: bytes) -> None:
    """Write ``data`` to ``path`` through a hidden temporary file in the same directory and a
    rename, so a reader (or a crash) never sees a partial file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.parent / f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp"
    temporary.write_bytes(data)
    os.replace(temporary, path)


_write_atomic = write_atomic
"""The name this module's own writes, and the other modules that import it, use for
:func:`write_atomic`."""


def _write_json(path: Path, document: Any) -> None:
    """Write a JSON document atomically, indented, NaN refused."""
    _write_atomic(path, (json.dumps(document, indent=2, allow_nan=False) + "\n").encode("utf-8"))


# The lock.


class StoreLock:
    """``<store>/.lock``, created with ``O_EXCL``; a context manager that removes it on exit.

    The file holds the host, PID and start time. An existing file refuses the lock: it is either
    another command's or a stale one left by a crash or SIGKILL, which only a person may remove.
    """

    def __init__(self, store: Path) -> None:
        """A lock on ``store``, not yet taken."""
        self.path = Path(store) / LOCK_NAME
        self._held = False

    def __enter__(self) -> StoreLock:
        """Take the lock.

        Raises:
            StoreLockedError: If the lock file exists; the message names it and its contents.
        """
        content = f"host: {socket.gethostname()}\npid: {os.getpid()}\nstarted_utc: {_utc_now()}\n"
        try:
            descriptor = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        except FileExistsError:
            try:
                held = self.path.read_text().strip()
            except OSError as exc:
                held = f"(unreadable: {exc.strerror})"
            raise StoreLockedError(
                f"{self.path}: the store is locked ({held.replace(chr(10), ', ')}); another "
                "command is using it. If that process is gone (a crash or SIGKILL leaves a stale "
                "lock, which the instrument never removes), remove the lock by hand"
            ) from None
        # The lock is ours from here: a failure writing its content must not leave it behind.
        try:
            handle = os.fdopen(descriptor, "w")
        except BaseException:
            os.close(descriptor)
            self._remove()
            raise
        try:
            with handle:
                handle.write(content)
        except BaseException:
            self._remove()
            raise
        self._held = True
        return self

    def _remove(self) -> None:
        try:
            self.path.unlink()
        except FileNotFoundError:
            pass

    def __exit__(self, *exc_info: Any) -> None:
        """Remove the lock file this command created."""
        if self._held:
            self._held = False
            self._remove()


# Inputs checked before and after a command.


@dataclass(frozen=True)
class StoreInputs:
    """What a command checks before its first run and re-checks after each run and at the end.

    Attributes:
        mimic_root: The Mimic checkout (the spec's ``repo_root``), absolute.
        template: The run-file template as read with ``BaseLoader``.
        helpers: Mimic's reader and unit conversion.
        files: Per role (``executable``, ``template``, ``simulation_info``, ``scale_factors``,
            ``helper:<name>``), the path read and its SHA-256.
        tree_directory: The directory the runs read their tree files from.
        trees: The tree directory and files as :func:`mimic_bench.capture.tree_state` found them.
        tree_sha256: Each tree file's SHA-256, by file name.
        inputs_sha256: :func:`inputs_digest` of the tree files and the scale-factor list.
        run_inputs: The run-time inputs (:func:`run_time_inputs`), as each new attempt records
            them; each data file is also in ``files``, as ``data:<path>``.
    """

    mimic_root: Path
    template: dict
    helpers: MimicHelpers
    files: Mapping[str, Mapping[str, str]]
    tree_directory: Path
    trees: Mapping[str, Any]
    tree_sha256: Mapping[str, str]
    inputs_sha256: str
    run_inputs: Mapping[str, str]

    @property
    def executable_sha256(self) -> str:
        """The executable's SHA-256, as hashed before the first run."""
        return self.files["executable"]["sha256"]


def _read(path: Path, what: str) -> bytes:
    """A file's bytes, or :class:`StoreError` naming it."""
    try:
        return Path(path).read_bytes()
    except OSError as exc:
        raise StoreError(f"{path}: cannot read {what} ({exc.strerror})") from exc


def inputs_digest(tree_sha256: Mapping[str, str], scale_factors_sha256: str) -> str:
    """``inputs_sha256``: the SHA-256 of the canonical JSON ``{"scale_factors": <SHA-256 of the
    scale-factor list>, "tree_files": {<file name>: <its SHA-256>, ...}}``."""
    document = {"scale_factors": scale_factors_sha256, "tree_files": dict(tree_sha256)}
    return sha256_bytes(_canonical(document).encode("utf-8"))


def _sha256_file(path: Path) -> str:
    """A file's SHA-256, read in :data:`HASH_CHUNK_BYTES` chunks."""
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while chunk := handle.read(HASH_CHUNK_BYTES):
            digest.update(chunk)
    return digest.hexdigest()


def _read_hash_cache(path: Path) -> dict[str, dict[str, Any]]:
    """The hash cache's entries by resolved path; empty when the file is absent, unreadable,
    corrupt or of another version. A malformed entry is dropped, never trusted."""
    try:
        document = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(document, dict) or document.get("version") != INPUTS_HASH_CACHE_VERSION:
        return {}
    entries = document.get("files")
    if not isinstance(entries, dict):
        return {}

    def valid(entry: Any) -> bool:
        return (
            isinstance(entry, dict)
            and all(
                isinstance(entry.get(name), int) and not isinstance(entry.get(name), bool)
                for name in ("size", "mtime_ns")
            )
            and isinstance(entry.get("sha256"), str)
            and re.fullmatch(r"[0-9a-f]{64}", entry["sha256"]) is not None
        )

    return {name: entry for name, entry in entries.items() if valid(entry)}


def _hash_tree_files(
    directory: Path, trees: Mapping[str, Any], cache_path: Path | None
) -> dict[str, str]:
    """Each tree file's SHA-256, by file name, through the hash cache when one is given.

    A file is hashed only when the cache has no entry with its resolved path, size and
    ``st_mtime_ns``; the cache is rewritten (:func:`_write_hash_cache`) when an entry was added or
    changed. A cache that cannot be written does not stop the command: the hashes just computed
    are returned all the same, and the next command hashes those files again.

    Raises:
        StoreError: If a tree file cannot be read, or its size or modification time differs
            from what :func:`mimic_bench.capture.tree_state` found (it changed as the command
            started).
    """
    cache = _read_hash_cache(cache_path) if cache_path is not None else {}
    changed = False
    hashes: dict[str, str] = {}
    for name, found in trees["files"].items():
        path = (directory / name).resolve()
        entry = cache.get(str(path))
        if entry is not None and [entry["size"], entry["mtime_ns"]] == found:
            hashes[name] = entry["sha256"]
            continue
        try:
            digest = _sha256_file(path)
            status = path.stat()
        except OSError as exc:
            raise StoreError(f"{path}: cannot read the tree file ({exc.strerror})") from exc
        if [status.st_size, status.st_mtime_ns] != found:
            raise StoreError(f"{path}: the tree file changed while the command started")
        hashes[name] = digest
        cache[str(path)] = {"size": found[0], "mtime_ns": found[1], "sha256": digest}
        changed = True
    if cache_path is not None and changed:
        _write_hash_cache(
            cache_path, {"version": INPUTS_HASH_CACHE_VERSION, "files": dict(sorted(cache.items()))}
        )
    return hashes


def _write_hash_cache(path: Path, document: Mapping[str, Any]) -> bool:
    """Write the hash cache atomically (a hidden temporary file, then a rename); return whether
    it was written. An ``OSError`` (an unwritable store, or a directory where the cache should
    be) is not fatal: the temporary file is removed and False returned, since the cache only
    saves rereading tree files."""
    temporary = path.parent / f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp"
    try:
        temporary.write_text(json.dumps(document, indent=2, allow_nan=False) + "\n")
        os.replace(temporary, path)
    except OSError:
        try:
            temporary.unlink()
        except OSError:  # never created, or already gone
            pass
        return False
    return True


class _RepeatedKeyError(yaml.YAMLError):
    """A repeated key in one mapping of ``simulation_info.yaml``; the message names it."""


class _UniqueKeyBaseLoader(yaml.BaseLoader):
    """YAML's base loader (every scalar kept as its text) that refuses a repeated key."""

    def construct_mapping(self, node: yaml.MappingNode, deep: bool = False) -> dict:
        """Build a mapping, raising :class:`_RepeatedKeyError` when a scalar key repeats."""
        seen = set()
        for key_node, _ in node.value:
            if isinstance(key_node, yaml.ScalarNode):
                if key_node.value in seen:
                    raise _RepeatedKeyError(
                        f"key {key_node.value!r} is repeated in one mapping (line "
                        f"{key_node.start_mark.line + 1})"
                    )
                seen.add(key_node.value)
        return super().construct_mapping(node, deep)


def _simulation_info_path(mimic_root: Path, simulation: str) -> Path:
    """``simulations/<simulation>/simulation_info.yaml`` under the Mimic root."""
    return Path(mimic_root) / "simulations" / simulation / "simulation_info.yaml"


def _parse_simulation_info(data: bytes, path: Path) -> dict:
    """``simulation_info.yaml``'s content, read with :class:`_UniqueKeyBaseLoader`.

    Raises:
        StoreError: Naming the file, if it is not UTF-8 YAML whose top level is a mapping, or a
            key repeats in one mapping (naming the key).
    """
    try:
        document = yaml.load(data.decode("utf-8"), Loader=_UniqueKeyBaseLoader)
    except (UnicodeDecodeError, yaml.YAMLError) as exc:
        raise StoreError(f"{path}: cannot read the simulation's metadata ({exc})") from exc
    if not isinstance(document, dict):
        raise StoreError(f"{path}: cannot read the simulation's metadata (not a mapping)")
    return document


def _is_dangling_link(path: Path) -> bool:
    """Whether ``path`` is itself found, without following it, as a symbolic link: called once
    following it reported the target missing, so its target is confirmed missing."""
    try:
        return stat.S_ISLNK(os.lstat(path).st_mode)
    except OSError:
        return False


def _model_data_files(mimic_root: Path, model: str) -> dict[str, Path]:
    """The model package's data files below ``models/<model>/modules/`` (see the module
    docstring), by role ``data:<path relative to the Mimic root>``, sorted; empty when the package
    has no ``modules/`` directory.

    Directory links are followed, as Mimic follows them when it opens a file through one, and a
    file is named by its path through the link; a link back to a directory already on the path
    being walked (a loop) is not followed again. A link whose target is confirmed missing (the
    link itself is found, its target is not) is no data file, so a role recorded for it compares
    as absent.

    Raises:
        StoreError: Naming the path, if a directory below ``modules/`` cannot be listed, or a
            candidate file in it cannot be inspected for any other reason (an unsearchable
            directory, a link loop).
    """
    root = Path(mimic_root)
    modules = root / "models" / model / "modules"
    found: dict[str, Path] = {}
    if not modules.is_dir():
        return found

    def refuse(error: OSError) -> None:
        raise StoreError(
            f"{error.filename}: cannot list a directory of the model package's modules "
            f"({error.strerror or error})"
        ) from error

    ancestors = {str(modules): (os.path.realpath(modules),)}
    for directory, subdirectories, names in os.walk(modules, onerror=refuse, followlinks=True):
        chain = ancestors[directory]
        kept = []
        for name in sorted(subdirectories):
            if name.startswith(".") or name in NOT_DATA_DIRECTORIES:
                continue
            real = os.path.realpath(os.path.join(directory, name))
            if real in chain:  # a link back to a directory on this path: a loop
                continue
            ancestors[os.path.join(directory, name)] = (*chain, real)
            kept.append(name)
        subdirectories[:] = kept
        for name in names:
            path = Path(directory) / name
            if name.startswith(".") or name.endswith("~") or path.suffix in NOT_DATA_SUFFIXES:
                continue
            try:
                regular = stat.S_ISREG(os.stat(path).st_mode)
            except FileNotFoundError as error:
                if _is_dangling_link(path):  # its target was removed: no data file
                    continue
                raise StoreError(
                    f"{path}: cannot inspect a file of the model package's modules "
                    f"({error.strerror or error})"
                ) from error
            except OSError as error:  # an unsearchable directory, a link loop
                raise StoreError(
                    f"{path}: cannot inspect a file of the model package's modules "
                    f"({error.strerror or error})"
                ) from error
            if regular:
                found[f"{DATA_ROLE_PREFIX}{path.relative_to(root).as_posix()}"] = path
    return dict(sorted(found.items()))


def _run_time_digests(
    mimic_root: Path, model: str, info_document: Mapping[str, Any]
) -> tuple[dict[str, str], dict[str, Path]]:
    """The run-time inputs from ``simulation_info.yaml``'s parsed content and the package's data
    files, read here: the mapping :func:`run_time_inputs` returns, and each data file's path.

    Raises:
        StoreError: If a data file cannot be read.
    """
    info = dict(info_document)
    if isinstance(info.get("input"), Mapping):
        info["input"] = {
            key: value for key, value in info["input"].items() if key not in PATH_VALUED_INPUT_KEYS
        }
    digests = {SIMULATION_INFO_ROLE: sha256_bytes(_canonical(info).encode("utf-8"))}
    paths = _model_data_files(mimic_root, model)
    for role, path in paths.items():
        digests[role] = sha256_bytes(_read(path, "a model data file"))
    return dict(sorted(digests.items())), paths


def run_time_inputs(spec: CalibrationSpec) -> dict[str, str]:
    """The run-time inputs of a spec's runs (see the module docstring): per role,
    ``simulation_info`` and ``data:<path relative to the repository>`` for each data file of the
    model package, its SHA-256, sorted by role. Reads only those files (no executable, no tree
    files), so any reader of a stored run can call it.

    Raises:
        StoreError: If ``simulation_info.yaml`` cannot be read or parsed, a key repeats in one of
            its mappings (naming the key), or a data file cannot be read.
    """
    mimic_root = Path(spec.repo_root).resolve()
    info_path = _simulation_info_path(mimic_root, spec.simulation)
    document = _parse_simulation_info(_read(info_path, "the simulation's metadata"), info_path)
    return _run_time_digests(mimic_root, spec.model, document)[0]


def _run_inputs_refusal(changes: Sequence[tuple[str, Any, str | None]]) -> str:
    """The reason a key whose stored run records other run-time inputs (``changes``, from
    :func:`changed_run_inputs`) is refused by the ``run`` command."""
    return (
        f"{RUN_INPUTS_CHANGED}: {describe_run_inputs(changes)}; the stored run was made "
        "under other run-time inputs, so it is neither reused nor re-run: restore the "
        "file, or use a new store (a different `store` in the spec)"
    )


def changed_run_inputs(
    record: Mapping[str, Any] | None,
    current: Mapping[str, str] | Callable[[], Mapping[str, str]],
) -> list[tuple[str, Any, str | None]]:
    """The run-time inputs in which a stored run's latest attempt differs from ``current``: each
    role, sorted, with its recorded and current SHA-256 (None where one side has no such role).
    The one comparison of run-time inputs: the ``run`` command, training, rescoring and
    ``confirm`` all use it.

    Empty when the latest attempt records no ``run_inputs`` (an unrecorded run, reused as before),
    when there is no record, or when its attempts cannot be read (:func:`attempts_problem`; the
    callers that act on a record report that first). A recorded ``run_inputs`` that is not a
    mapping differs in every current role. ``current`` may be a callable, called only when the
    latest attempt records ``run_inputs``, so an unrecorded store costs no hashing.
    """
    if not record or attempts_problem(record) is not None:
        return []
    attempt = record["attempts"][-1]
    if RUN_INPUTS not in attempt:
        return []
    return compare_run_inputs(attempt[RUN_INPUTS], current() if callable(current) else current)


def compare_run_inputs(
    recorded: Any, current: Mapping[str, str]
) -> list[tuple[str, Any, str | None]]:
    """The roles in which two run-time input mappings differ, sorted, each with its recorded and
    current SHA-256 (None where one side has no such role); a ``recorded`` that is not a mapping
    differs in every current role. The comparison :func:`changed_run_inputs` makes of a stored
    run, for a caller that holds two mappings (``confirm``'s two runs)."""
    recorded = recorded if isinstance(recorded, Mapping) else {}
    return [
        (role, recorded.get(role), current.get(role))
        for role in sorted(set(recorded) | set(current))
        if recorded.get(role) != current.get(role)
    ]


def describe_run_inputs(changes: Sequence[tuple[str, Any, str | None]]) -> str:
    """:func:`changed_run_inputs`'s answer for a message: each role with its recorded and current
    SHA-256 shortened to 12 digits (``absent`` where it has none)."""

    def short(value: Any) -> str:
        return "absent" if value is None else str(value)[:12]

    return "; ".join(
        f"{role} recorded {short(recorded)}, now {short(now)}" for role, recorded, now in changes
    )


def _tree_files_read(merged_input: Mapping[str, Any], spec: CalibrationSpec) -> str:
    """What the runs' tree files are, for a message: the tree type, with the box's file range
    only for ``lhalo_binary`` (the one type whose files are a range)."""
    tree_type = str(merged_input.get("tree_type"))
    if tree_type.lower() == PER_FILE_TREE_TYPE:
        return f"{tree_type} files {spec.box.first_file}-{spec.box.last_file}"
    return tree_type


def prepare_inputs(spec: CalibrationSpec, hash_cache: Path | None = None) -> StoreInputs:
    """Read, hash and check every Mimic input of a command, before any run.

    Every tree file the runs read (:func:`mimic_bench.capture.tree_files`) and the scale-factor list
    are hashed into ``inputs_sha256`` (:func:`inputs_digest`), and the run-time inputs into
    ``run_inputs`` (as :func:`run_time_inputs` hashes them, ``simulation_info.yaml`` read once for
    both); each data file also joins ``files``, so the mid-command check covers it. With
    ``hash_cache`` (the store's :data:`INPUTS_HASH_CACHE`, which the caller passes only while it
    holds the store lock), a tree file whose resolved path, size and modification time the cache
    holds is not read again, and the cache is rewritten atomically when a file had to be hashed; it
    is the only file this writes, and a failure to write it is not fatal (the computed hashes are
    used). Without it, nothing is written and every tree file is read.

    Args:
        spec: The loaded calibration spec.
        hash_cache: The hash cache's path, or None to hash every tree file and write nothing.

    Raises:
        StoreError: If the executable is missing, a file cannot be read, ``simulation_info.yaml``
            cannot be parsed or repeats a key, the simulation's ``input`` block is unreadable or
            names no scale-factor list, a tree file the runs read is absent, or a tree file
            changed while it was hashed.
        RunFileError: If the template cannot carry the spec's runs.
        TreeLayoutError: If the run's ``tree_type`` is one whose tree files the bench cannot name
            (:func:`mimic_bench.capture.tree_files`).
        CaptureError: If an ``input`` key the tree files are named from is missing or unusable.
        StatisticError: If Mimic's helpers cannot be imported.
    """
    mimic_root = Path(spec.repo_root).resolve()
    executable = mimic_root / EXECUTABLE
    if not (executable.is_file() and os.access(executable, os.X_OK)):
        raise StoreError(f"{executable}: no Mimic executable (build Mimic first)")
    template_bytes = _read(spec.template, "the run-file template")
    template = parse_template(template_bytes, spec.template)
    check_calibration_template(template, spec)
    info_path = _simulation_info_path(mimic_root, spec.simulation)
    info_bytes = _read(info_path, "the simulation's metadata")
    info_document = _parse_simulation_info(info_bytes, info_path)
    try:
        info_input = info_document["input"]
        if not isinstance(info_input, dict):
            raise TypeError("input is not a mapping")
    except (KeyError, TypeError) as exc:
        raise StoreError(f"{info_path}: cannot read the simulation's input block ({exc})") from exc
    run_input = dict(template.get("input") or {})
    run_input.update(first_file=str(spec.box.first_file), last_file=str(spec.box.last_file))
    merged_input = {**info_input, **run_input}
    tree_directory, names = tree_files(mimic_root, merged_input)
    trees = tree_state(tree_directory, names)
    missing = [name for name, found in trees["files"].items() if found is None]
    if missing:
        raise StoreError(
            f"{tree_directory / missing[0]}: {len(missing)} of the {len(names)} tree files the "
            f"runs read ({_tree_files_read(merged_input, spec)}) are absent"
        )
    a_list = merged_input.get("snapshot_list_file")
    if not isinstance(a_list, str) or not a_list.strip():
        raise StoreError(f"{info_path}: input.snapshot_list_file names no scale-factor list")
    a_list_path = mimic_root / a_list
    a_list_bytes = _read(a_list_path, "the scale-factor list")
    tree_sha256 = _hash_tree_files(tree_directory, trees, hash_cache)
    helpers = load_mimic_helpers(mimic_root)
    files = {
        "executable": {
            "path": str(executable),
            "sha256": sha256_bytes(_read(executable, "the executable")),
        },
        "template": {
            "path": str(Path(spec.template).resolve()),
            "sha256": sha256_bytes(template_bytes),
        },
        "simulation_info": {"path": str(info_path), "sha256": sha256_bytes(info_bytes)},
        "scale_factors": {"path": str(a_list_path), "sha256": sha256_bytes(a_list_bytes)},
    }
    for name, path in helpers.paths.items():
        files[f"helper:{name}"] = {"path": str(path), "sha256": helpers.sha256[name]}
    run_inputs, data_files = _run_time_digests(mimic_root, spec.model, info_document)
    for role, path in data_files.items():
        files[role] = {"path": str(path), "sha256": run_inputs[role]}
    inputs_sha256 = inputs_digest(tree_sha256, files["scale_factors"]["sha256"])
    return StoreInputs(
        mimic_root,
        template,
        helpers,
        files,
        tree_directory,
        trees,
        tree_sha256,
        inputs_sha256,
        run_inputs,
    )


def changed_store_inputs(inputs: StoreInputs) -> list[str]:
    """The inputs that differ from what :func:`prepare_inputs` found: each hashed file whose
    SHA-256 differs or that cannot be read (the executable at the launched path, through a
    symlink), and the tree directory or each tree file whose resolved directory, size or
    modification time differs (:func:`mimic_bench.capture.tree_state`)."""
    changed = []
    for recorded in inputs.files.values():
        path = Path(recorded["path"])
        try:
            same = sha256_bytes(path.read_bytes()) == recorded["sha256"]
        except OSError:
            same = False
        if not same:
            changed.append(str(path))
    now = tree_state(inputs.tree_directory, list(inputs.trees["files"]))
    if now["directory"] != inputs.trees["directory"]:
        changed.append(str(inputs.tree_directory))
    changed.extend(
        str(inputs.tree_directory / name)
        for name, found in inputs.trees["files"].items()
        if now["files"][name] != found
    )
    return changed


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


def _load_record(store: Path, key: str) -> tuple[dict | None, str | None]:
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
    record; the ``run`` command tells them apart (:func:`_load_record`): only an absent record
    is a partial run, which it clears and runs (:meth:`StoreCommand._run`). A record it returns may
    still hold attempts that cannot be read (:func:`malformed_record`), which is another case:
    never cleared, never re-run."""
    return _load_record(store, key)[0]


UNREADABLE_RECORD = "unreadable run record"
"""The reason a present ``record.json`` that cannot be read is a failed key
(:func:`unreadable_record`)."""


def unreadable_record(store: Path, key: str, problem: str) -> str:
    """The failure reason of a key whose ``record.json`` exists but cannot be read, for the
    ``problem`` :func:`_load_record` gave. It starts ``unreadable run record: <path>`` and states
    the remedy: records are written by temporary file and rename, so a present record that cannot
    be read is corruption or a transient read error, and the key is never re-run (a new attempt
    would overwrite it), even with ``--retry-failed``; the directory is archived by hand. A
    problem that is an operating-system error adds that, if it was temporary, running the command
    again reuses the key untouched."""
    path = Path(store) / RUNS / key / RECORD
    temporary = (
        "; if the error was temporary, run the command again (the key is reused untouched)"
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


def attempts_problem(record: Mapping[str, Any]) -> str | None:
    """Why a readable record's ``attempts`` cannot be read, or None when they can: missing, not
    a list, empty, or holding an entry that is not a mapping, has no string ``status`` or has
    ``failures`` that are not a list of strings (the fields every reader of an attempt reads).
    Every attempt is checked, not only the latest: the run executor reads them all."""
    if "attempts" not in record:
        return "it has no attempts"
    attempts = record["attempts"]
    if not isinstance(attempts, list):
        return f"its attempts are a {type(attempts).__name__}, not a list"
    if not attempts:
        return "its attempts are empty"
    for number, attempt in enumerate(attempts):
        if not isinstance(attempt, Mapping):
            return f"attempt {number} is a {type(attempt).__name__}, not a mapping"
        if not isinstance(attempt.get("status"), str):
            return f"attempt {number} has no status"
        failures = attempt.get("failures")
        if failures is not None and (
            not isinstance(failures, list) or not all(isinstance(f, str) for f in failures)
        ):
            return f"attempt {number}'s failures are not a list of strings"
    return None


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


# The manifest.


MANIFEST_LINE = re.compile(r"([0-9a-f]{64})  (.+)")
"""One line of ``manifest.sha256`` (without its newline): the SHA-256, two spaces, the path."""


class StoreManifest:
    """The store's one flat manifest of every file under ``runs/`` and ``designs/``.

    Lines are ``<sha256>  <path relative to the store>``, sorted by path, as the format
    ``shasum -a 256 -c`` reads. The file is written through a temporary file and a rename. Hidden
    names (the temporary files of atomic writes) are not listed. ``runs/`` and ``designs/`` are
    followed when they are links; no link below them is (a linked directory is neither listed nor
    entered, a linked file is listed by its target's bytes). An entry gone while it is listed (its
    ``lstat`` finds nothing) is left out; one present that cannot be inspected, read or (a
    directory) scanned, any other ``OSError`` such as permission denied, a link loop, a link below
    a regular file or a dangling link, is left out and counted, and the count is reported in one
    line after the manifest is written; neither raises. A failure writing the manifest itself
    raises.

    Each storing step (a ``run`` command, a benchmark round, a stored proposed set, a region wave)
    updates the manifest once, when it ends (:meth:`update`): only the lines under the keys it
    wrote (:meth:`touch_run`) and, when asked, under ``designs/`` are recomputed, by the same walk
    as :meth:`write`; every other line is kept as the existing manifest has it.
    """

    def __init__(self, store: Path) -> None:
        """A writer for ``store``'s manifest, with no key touched yet."""
        self.store = Path(store)
        self._lock = threading.Lock()
        self._touched: set[str] = set()

    def touch_run(self, key: str) -> None:
        """Record that this command writes, or may have written, under ``runs/<key>/``; safe to
        call from any thread."""
        with self._lock:
            self._touched.add(key)

    def write(self, report: Callable[[str], None] = print) -> Path:
        """Write ``<store>/manifest.sha256`` from every file under ``runs/`` and ``designs/``;
        return its path. The count of entries that could not be read goes to ``report``."""
        with self._lock:
            return self._list({}, [self.store / RUNS, self.store / DESIGNS], report)

    def update(self, *, designs: bool = False, report: Callable[[str], None] = print) -> Path:
        """Rewrite ``<store>/manifest.sha256`` with the lines under each touched key, and with
        ``designs`` under ``designs/``, recomputed (the lines of files gone are dropped) and every
        other existing line kept; return its path. An absent, unreadable or malformed manifest
        (:meth:`_read`) is rebuilt in full, as :meth:`write` does. The count of entries that could
        not be read goes to ``report``."""
        with self._lock:
            lines = self._read()
            if lines is None:
                return self._list({}, [self.store / RUNS, self.store / DESIGNS], report)
            kept = {}
            for name, digest in lines.items():
                top, _, rest = name.partition("/")
                if top == DESIGNS and designs:
                    continue
                if top == RUNS and rest.partition("/")[0] in self._touched:
                    continue
                kept[name] = digest
            entries = [self.store / RUNS / key for key in sorted(self._touched)]
            if designs:
                entries.append(self.store / DESIGNS)
            return self._list(kept, entries, report)

    def _read(self) -> dict[str, str] | None:
        """The existing manifest's SHA-256 by path, or None when it is absent, unreadable or
        malformed: empty, without a final newline, a line not ``<64 hex digits>  <path>``, a path
        given twice, or a path not relative below ``runs/`` or ``designs/`` with no empty or
        hidden component and no NUL (so not absolute, and with no ``..``)."""
        try:
            text = (self.store / MANIFEST).read_bytes().decode("utf-8")
        except (OSError, UnicodeDecodeError):
            return None
        if not text.endswith("\n"):
            return None
        lines: dict[str, str] = {}
        for line in text.split("\n")[:-1]:
            match = MANIFEST_LINE.fullmatch(line)
            if match is None or match[2] in lines:
                return None
            parts = match[2].split("/")
            if parts[0] not in (RUNS, DESIGNS) or len(parts) < 2:
                return None
            if any(not part or part.startswith(".") or "\0" in part for part in parts):
                return None
            lines[match[2]] = match[1]
        return lines

    def _list(
        self, lines: dict[str, str], entries: list[Path], report: Callable[[str], None]
    ) -> Path:
        """Add to ``lines`` every listed file at or below ``entries`` (``runs/``, ``designs/``
        or a key's directory), write the manifest, then report the entries that could not be
        read."""
        unreadable = 0
        pending = list(entries)
        while pending:
            path = pending.pop()
            relative = path.relative_to(self.store)
            if any(part.startswith(".") for part in relative.parts):
                continue
            try:
                if path.parent == self.store:  # runs/ or designs/, followed when a link
                    if stat.S_ISDIR(path.stat().st_mode):
                        pending.extend(path.iterdir())
                elif stat.S_ISDIR(path.lstat().st_mode):  # a link below them is never entered
                    pending.extend(path.iterdir())
                elif stat.S_ISREG(path.stat().st_mode):
                    lines[relative.as_posix()] = sha256_bytes(path.read_bytes())
            except OSError:
                if not _gone(path):  # present (a dangling link too) but unreadable
                    unreadable += 1
        text = "".join(f"{lines[name]}  {name}\n" for name in sorted(lines))
        path = self.store / MANIFEST
        _write_atomic(path, text.encode("utf-8"))
        if unreadable:
            report(f"manifest: {unreadable} files could not be read and are not listed")
        return path

    def update_after_error(self, report: Callable[[str], None]) -> None:
        """Update the manifest, with the designs, while another exception propagates, which the
        caller then re-raises: nothing here replaces it. The count line goes to ``report`` and a
        failed update is reported on stderr, each as far as it can be (a report that fails after
        the manifest is written is not a failed update)."""

        def count(line: str) -> None:
            try:
                report(line)
            except Exception:  # best effort: the manifest is written
                pass

        try:
            self.update(designs=True, report=count)
        except Exception as exc:
            try:
                print(
                    f"error: the store's manifest could not be updated "
                    f"({type(exc).__name__}: {exc})",
                    file=sys.stderr,
                )
            except Exception:  # best effort (a closed stderr): the caller's exception stands
                pass


def _gone(path: Path) -> bool:
    """Whether ``path`` no longer exists: its ``lstat`` finds nothing. Any other error means it is
    present."""
    try:
        path.lstat()
    except FileNotFoundError:
        return True
    except OSError:
        return False
    return False


# The design in the store.


def design_provenance(spec: CalibrationSpec, set_name: str) -> dict[str, Any]:
    """A design set's provenance: seed, set index, size, and the scipy and numpy that built it."""
    index = [entry.name for entry in spec.design.sets].index(set_name)
    return {
        "set": set_name,
        "seed": sobol_seed(spec, set_name),
        "design_seed": spec.design.seed,
        "set_index": index,
        "size": spec.design.sets[index].size,
        "scipy": scipy.__version__,
        "numpy": np.__version__,
    }


def check_set_name(spec: CalibrationSpec, set_name: str) -> None:
    """Refuse a design set name that does not match :data:`SET_NAME_PATTERN` in full.

    Raises:
        SobolDesignError: Naming the spec, the name and the pattern.
    """
    if not isinstance(set_name, str) or SET_NAME_PATTERN.fullmatch(set_name) is None:
        raise SobolDesignError(
            f"{spec.source}: design set name {set_name!r} cannot name a file in "
            f"{spec.store / DESIGNS}: it must be one path component matching "
            f"{SET_NAME_PATTERN.pattern} (an ASCII letter or digit, then at most 63 ASCII "
            "letters, digits, '.', '_' or '-')"
        )


PROPOSED = "proposed"
"""The ``kind`` a proposed design set's ``<set>.json`` records."""


class SpecSetNotStoredError(SobolDesignError):
    """A spec set whose design the store does not hold, or holds different from the one the spec
    builds (:func:`stored_design`); a reader may report it as its own refusal."""


def _refuse_case_variant(store: Path, set_name: str) -> None:
    """Refuse a set name that differs only in case from a set stored in ``store``: a
    case-insensitive filesystem (macOS's default) would give both one file."""
    directory = Path(store) / DESIGNS
    if not directory.is_dir():
        return
    for path in sorted(directory.iterdir()):
        if (
            path.suffix in (".csv", ".json")
            and path.stem != set_name
            and path.stem.casefold() == set_name.casefold()
        ):
            raise SobolDesignError(
                f"{path}: design set name {set_name!r} differs only in case from the stored "
                f"set {path.stem!r}; a case-insensitive filesystem would give both one file, "
                "so it is refused"
            )


def _keep_zero_bytes(design: SobolDesign) -> bytes:
    """The design's CSV bytes with every ``keep`` 0: the form a proposed set's SHA-256 covers."""
    return sobol_design_text(with_keep(design, 0)).encode("utf-8")


def _check_proposed_rows(spec: CalibrationSpec, design: SobolDesign, where: str) -> None:
    """Refuse a proposed design the current spec does not map to, bit for bit.

    The columns must be :func:`~mimic_bench.design.sobol_columns`'s, the rows at least one, the
    row ids ``<set>-NNNN`` in order, every unit coordinate in [0, 1], and every row's cells equal,
    written as the CSV writes them (so bit for bit), to those
    :func:`~mimic_bench.design.proposed_cells` computes under the spec from the row's searched
    ``u_*`` columns, its ``u_SubSteps_drawn`` and its inert unit coordinate.

    Raises:
        SobolDesignError: Naming ``where``, the row and the first column that differs.
    """
    columns = sobol_columns(spec)
    if list(design.columns) != columns:
        raise SobolDesignError(
            f"{where}: columns {list(design.columns)} are not the ones the spec's design has "
            f"{columns}"
        )
    if not design.rows:
        raise SobolDesignError(f"{where}: the proposed set has no rows")
    drawn = spec.substeps is not None and spec.substeps.range is not None
    unit_columns = [f"u_{parameter.name}" for parameter in spec.parameters.searched]
    unit_columns += [SUBSTEPS_DRAWN_COLUMN] if drawn else []
    inert_column = f"u_{spec.inert_control.name}"
    for number, row in enumerate(design.rows):
        expected_id = f"{design.set_name}-{number:04d}"
        if row.row_id != expected_id:
            raise SobolDesignError(
                f"{where}: row {number} has id {row.row_id!r}, not {expected_id!r}"
            )
        units = [float(row.value(column)) for column in unit_columns]
        inert_unit = float(row.value(inert_column))
        for column, unit in zip([*unit_columns, inert_column], [*units, inert_unit], strict=True):
            if not 0.0 <= unit <= 1.0:
                raise SobolDesignError(
                    f"{where}: row {row.row_id}: {column} {unit!r} is outside the unit cube [0, 1]"
                )
        expected = proposed_cells(spec, units, inert_unit)
        for (column, value), (_, wanted) in zip(row.cells, expected, strict=True):
            if cell_text(value) != cell_text(wanted):
                raise SobolDesignError(
                    f"{where}: row {row.row_id}: {column} is {value!r}, but the spec maps the "
                    f"row's unit coordinates to {wanted!r} (a spec whose ranges or scales changed "
                    "since the set was stored, or an edited set), so it is refused"
                )


def _refuse_non_string_keys(document: Any, where: str) -> None:
    """Refuse a mapping key that is not a string, at any depth of ``document``: ``json.dumps``
    would write an integer, float, bool or ``None`` key silently as a string.

    Raises:
        SobolDesignError: Naming ``where`` and the key.
    """
    if isinstance(document, Mapping):
        for key, value in document.items():
            if not isinstance(key, str):
                raise SobolDesignError(
                    f"{where}: key {key!r} is not a string; canonical JSON needs string keys"
                )
            _refuse_non_string_keys(value, f"{where}[{key!r}]")
    elif isinstance(document, (list, tuple)):
        for index, value in enumerate(document):
            _refuse_non_string_keys(value, f"{where}[{index}]")


def _proposed_record(
    spec: CalibrationSpec, design: SobolDesign, provenance: Mapping[str, Any]
) -> dict[str, Any]:
    """A proposed set's ``<set>.json``: kind, set, size, the keep-0 CSV's SHA-256, the spec's
    source and design seed, the caller's provenance (canonical JSON) and the numpy and scipy
    versions.

    Raises:
        SobolDesignError: If ``provenance`` is not a mapping that canonical JSON can write (string
            keys at every depth, no NaN or infinity, only JSON types).
    """
    if not isinstance(provenance, Mapping):
        raise SobolDesignError(
            f"proposed set {design.set_name!r}: provenance must be a mapping, found "
            f"{type(provenance).__name__}"
        )
    _refuse_non_string_keys(provenance, f"proposed set {design.set_name!r}: provenance")
    try:
        canonical = json.loads(_canonical(dict(provenance)))
    except (TypeError, ValueError) as exc:
        raise SobolDesignError(
            f"proposed set {design.set_name!r}: provenance cannot be written as canonical JSON "
            f"({exc})"
        ) from exc
    return {
        "kind": PROPOSED,
        "set": design.set_name,
        "size": len(design.rows),
        "csv_sha256": sha256_bytes(_keep_zero_bytes(design)),
        "spec": str(spec.source),
        "design_seed": spec.design.seed,
        "provenance": canonical,
        "numpy": np.__version__,
        "scipy": scipy.__version__,
    }


def stored_design(spec: CalibrationSpec, store: Path, set_name: str) -> SobolDesign:
    """Resolve a stored design set: the one reader of ``<store>/designs/<set>.csv``.

    A spec set is rebuilt (:func:`~mimic_bench.design.sobol_design`) and its stored CSV must equal
    it in every column but ``keep``. Any other name must be a stored proposed set: its
    ``<set>.json`` says ``kind: proposed``; its CSV is in the form the store writes, and with every
    ``keep`` 0 has the recorded SHA-256 (so ``run --keep`` may change ``keep`` and nothing else);
    and the current spec maps every row's unit coordinates to its stored values bit for bit
    (:func:`_check_proposed_rows`), so a spec whose ranges or scales changed after the set was
    stored is refused, as a changed spec set is. Read only; the caller holds the store lock.

    Args:
        spec: The loaded calibration spec.
        store: The run store (normally ``spec.store``).
        set_name: A spec set's or a stored proposed set's name.

    Returns:
        The stored design, with its stored ``keep`` marks.

    Raises:
        SpecSetNotStoredError: If a spec set's design is not stored or differs from the rebuilt
            one.
        SobolDesignError: If the name does not match :data:`SET_NAME_PATTERN`, a spec set's CSV
            cannot be parsed or its columns collide, or the name is neither a spec set nor a
            stored proposed set that passes every check above; the message names the reason.
    """
    check_set_name(spec, set_name)
    directory = Path(store) / DESIGNS
    csv_path = directory / f"{set_name}.csv"
    json_path = directory / f"{set_name}.json"
    names = list(spec_set_names(spec))
    if set_name in names:
        rebuilt = sobol_design(spec, set_name)
        if not csv_path.is_file():
            raise SpecSetNotStoredError(
                f"{csv_path}: the store holds no design for set {set_name!r} (run `run --set "
                f"{set_name}` first)"
            )
        stored = parse_sobol_design(csv_path)
        if not same_design(stored, rebuilt):
            raise SpecSetNotStoredError(
                f"{csv_path}: the stored design differs from the one the spec builds for set "
                f"{set_name!r}; its runs are not this spec's"
            )
        return stored
    if not json_path.is_file():
        raise SobolDesignError(
            f"{spec.source}: design set {set_name!r} is not one of the spec's sets {names}, and "
            f"the store {store} holds no proposed set of that name ({json_path} is absent)"
        )
    _refuse_case_variant(store, set_name)
    try:
        record = json.loads(json_path.read_text())
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise SobolDesignError(f"{json_path}: unreadable design provenance ({exc})") from exc
    if not isinstance(record, dict) or record.get("kind") != PROPOSED:
        found = record.get("kind") if isinstance(record, dict) else None
        raise SobolDesignError(
            f"{json_path}: set {set_name!r} is not one of the spec's sets {names}, and its "
            f"provenance does not say kind: {PROPOSED} (found {found!r}), so it is refused"
        )
    if not csv_path.is_file():
        raise SobolDesignError(f"{csv_path}: the proposed set {set_name!r} has no stored CSV")
    stored = parse_sobol_design(csv_path)
    if csv_path.read_bytes() != sobol_design_text(stored).encode("utf-8"):
        raise SobolDesignError(
            f"{csv_path}: the proposed set's CSV is not in the form the store writes (an edited "
            "file), so it is refused"
        )
    digest = sha256_bytes(_keep_zero_bytes(stored))
    if digest != record.get("csv_sha256"):
        raise SobolDesignError(
            f"{csv_path}: SHA-256 {digest} (every keep 0) differs from the recorded "
            f"{record.get('csv_sha256')!r} in {json_path.name}; the set was changed after it was "
            "stored, so it is refused"
        )
    _check_proposed_rows(spec, stored, str(csv_path))
    return stored


def check_proposed_name(spec: CalibrationSpec, set_name: str) -> None:
    """Refuse a name a proposed set cannot be stored under, writing nothing: one outside
    :data:`SET_NAME_PATTERN` (:func:`check_set_name`), a spec set's name or one differing from a
    spec set's only in case (:func:`~mimic_bench.design.refuse_spec_set_name`), or one differing
    only in case from a set stored in the spec's store (a case-insensitive filesystem would give
    both one file). The name refusals of :func:`check_proposed_set`, for a caller that has no
    design yet (a wave's names, checked before its region is computed).

    Raises:
        SobolDesignError: Naming the rule.
    """
    check_set_name(spec, set_name)
    refuse_spec_set_name(spec, set_name)
    _refuse_case_variant(spec.store, set_name)


@dataclass(frozen=True)
class ProposedSetCheck:
    """What :func:`check_proposed_set` found for a proposed set it accepts.

    Attributes:
        record: The ``<set>.json`` the set is stored with (:func:`_proposed_record`).
        stored: The set already stored under the name with its JSON, equal to the new one but for
            ``keep`` (nothing is to be written), or None.
        left: A CSV left without its JSON (an interrupted store), in the form the store writes and
            equal to the new set but for ``keep`` (only the JSON is to be written), or None.
    """

    record: dict[str, Any]
    stored: SobolDesign | None
    left: SobolDesign | None


def check_proposed_set(
    spec: CalibrationSpec,
    set_name: str,
    design: SobolDesign,
    provenance: Mapping[str, Any],
) -> ProposedSetCheck:
    """Every refusal :func:`store_proposed_design` applies to a proposed set, writing nothing (the
    caller holds the store lock): the name (:func:`check_proposed_name`, and the design's own
    name), the rows (:func:`_check_proposed_rows`: the ones the spec maps their unit coordinates
    to, bit for bit), the provenance (:func:`_proposed_record`: a mapping canonical JSON can
    write), and a set already stored under the name: accepted only when its CSV equals the new
    one but for ``keep``; a CSV left without its JSON only when it is also in the form the store
    writes. The one home of these rules: the store and a wave's check before either of its sets is
    stored (:func:`mimic_bench.region.check_storable`) both call it.

    Returns:
        The record to write, and the set already stored or the CSV left without its JSON.

    Raises:
        SobolDesignError: Naming the rule that refuses the set or its provenance.
    """
    check_proposed_name(spec, set_name)
    if design.set_name != set_name:
        raise SobolDesignError(
            f"proposed design {design.set_name!r} cannot be stored as set {set_name!r}"
        )
    _check_proposed_rows(spec, design, f"proposed set {set_name!r}")
    record = _proposed_record(spec, design, provenance)
    directory = spec.store / DESIGNS
    csv_path = directory / f"{set_name}.csv"
    json_path = directory / f"{set_name}.json"
    new = _keep_zero_bytes(design)
    if json_path.exists():
        existing = stored_design(spec, spec.store, set_name)
        if _keep_zero_bytes(existing) != new:
            raise SobolDesignError(
                f"{csv_path}: a different proposed set is already stored as {set_name!r}; a "
                "proposed set is never overwritten, so give the new one another name"
            )
        return ProposedSetCheck(record, existing, None)
    if csv_path.exists():
        left = parse_sobol_design(csv_path)
        if csv_path.read_bytes() != sobol_design_text(left).encode("utf-8"):
            raise SobolDesignError(
                f"{csv_path}: is left without its provenance {json_path.name} and is not in the "
                "form the store writes (an edited file), so it is refused"
            )
        if _keep_zero_bytes(left) != new:
            raise SobolDesignError(
                f"{csv_path}: holds another design without its provenance {json_path.name}; a "
                "proposed set is never overwritten, so it is refused"
            )
        return ProposedSetCheck(record, None, left)
    return ProposedSetCheck(record, None, None)


def store_proposed_design(
    spec: CalibrationSpec,
    set_name: str,
    design: SobolDesign,
    provenance: Mapping[str, Any],
    report: Callable[[str], None],
) -> SobolDesign:
    """Store a proposed design set in ``<store>/designs/`` (the caller holds the store lock).

    Writes ``<set>.csv`` (:func:`~mimic_bench.design.sobol_design_text`'s bytes), then
    ``<set>.json`` (:func:`_proposed_record`: ``kind: proposed``, the SHA-256 of the CSV with
    every ``keep`` 0, the spec's source and design seed, ``provenance`` as canonical JSON (the
    caller records there the file and SHA-256 the points were drawn from, the seed given to
    :func:`~mimic_bench.design.proposed_design` and the settings), and the numpy and scipy
    versions). Every refusal is :func:`check_proposed_set`'s, made before anything is written: the
    design must be the one the spec maps its unit coordinates to (:func:`_check_proposed_rows`); a
    set already stored under the name is accepted only when its CSV bytes equal the new ones but for
    ``keep``, and nothing is written; otherwise it is refused: a proposed set is never overwritten.
    A CSV left without its JSON (an interrupted store) is completed only when it is in the form the
    store writes and equals the new set but for ``keep``; otherwise it is refused and nothing is
    written. The store's manifest is the caller's to write.

    Args:
        spec: The loaded calibration spec, whose ``store`` receives the set.
        set_name: The set's name: :data:`SET_NAME_PATTERN`, not a spec set's, not differing only
            in case from a spec set's or a stored set's, and the design's own.
        design: The proposed design (:func:`~mimic_bench.design.proposed_design`).
        provenance: Where the points came from, as a JSON-writable mapping.
        report: Where the line saying what was done goes.

    Returns:
        The stored design (the one already stored, with its ``keep`` marks, when it was).

    Raises:
        SobolDesignError: If any rule above refuses the set or its provenance.
    """
    checked = check_proposed_set(spec, set_name, design, provenance)
    if checked.stored is not None:
        report(f"design {set_name}: the proposed set is already stored, unchanged")
        return checked.stored
    directory = spec.store / DESIGNS
    if checked.left is not None:
        design = checked.left
    else:
        write_atomic(directory / f"{set_name}.csv", sobol_design_text(design).encode("utf-8"))
    _write_json(directory / f"{set_name}.json", checked.record)
    report(
        f"design {set_name}: stored proposed set, {len(design.rows)} rows, CSV SHA-256 "
        f"{checked.record['csv_sha256'][:12]}"
    )
    return design


def store_proposed_set(
    spec: CalibrationSpec,
    set_name: str,
    design: SobolDesign,
    provenance: Mapping[str, Any],
    report: Callable[[str], None],
) -> SobolDesign:
    """Take the store lock, store a proposed set (:func:`store_proposed_design`, every rule and
    refusal its own), update the store's manifest, and release the lock.

    For a caller that does not hold the lock (the benchmark's swarm, which then runs the set
    through :func:`run_set`, taking the lock again). The store directory is created when absent.

    Raises:
        StoreLockedError: If the store is locked.
        SobolDesignError: As :func:`store_proposed_design`.
    """
    spec.store.mkdir(parents=True, exist_ok=True)
    with StoreLock(spec.store):
        manifest = StoreManifest(spec.store)
        try:
            stored = store_proposed_design(spec, set_name, design, provenance, report)
        except BaseException:  # its files may be written: listed, as the run bodies list theirs
            manifest.update_after_error(report)
            raise
        manifest.update(designs=True, report=report)
    return stored


def store_design(
    spec: CalibrationSpec, set_name: str, keep: int | None, report: Callable[[str], None]
) -> SobolDesign:
    """Build a set's design and bring ``<store>/designs/<set>.csv`` and ``.json`` up to date.

    A stored design must equal the rebuilt one exactly in every column but ``keep``; then ``keep``
    is the stored one, or, with ``keep`` given, 1 on the first ``keep`` rows only, and the CSV is
    rewritten when that changes it. The provenance file records the seed, set index, size and the
    scipy and numpy versions that built the stored design; a later command run with other
    versions, whose rebuilt design is still equal, is recorded in it and not refused.

    A name that is not one of the spec's sets must be a stored proposed set, which is resolved
    (:func:`stored_design`) rather than rebuilt; with ``keep`` given only its ``keep`` column is
    rewritten, and its ``.json`` is left as stored.

    Raises:
        SobolDesignError: If the set's name does not match :data:`SET_NAME_PATTERN`
            (:func:`check_set_name`), differs only in case from a stored set's (a
            case-insensitive filesystem, such as macOS's default, would give both one file), the
            set is unknown, the stored design differs from the rebuilt one, or a proposed set is
            refused by :func:`stored_design`.
    """
    check_set_name(spec, set_name)
    directory = spec.store / DESIGNS
    csv_path = directory / f"{set_name}.csv"
    if set_name not in spec_set_names(spec):
        _refuse_case_variant(spec.store, set_name)
        design = stored_design(spec, spec.store, set_name)
        if keep is not None:
            design = with_keep(design, keep)
        text = sobol_design_text(design).encode("utf-8")
        if csv_path.read_bytes() != text:
            _write_atomic(csv_path, text)
        return design
    rebuilt = sobol_design(spec, set_name)
    _refuse_case_variant(spec.store, set_name)
    json_path = directory / f"{set_name}.json"
    design = rebuilt
    if csv_path.exists():
        stored = parse_sobol_design(csv_path)
        if not same_design(stored, rebuilt):
            raise SobolDesignError(
                f"{csv_path}: the stored design differs from the one the spec builds for set "
                f"{set_name!r}; the store holds runs of another design (a changed spec, seed or "
                "library), so it is refused"
            )
        design = stored
    if keep is not None:
        design = with_keep(design, keep)
    text = sobol_design_text(design).encode("utf-8")
    if not csv_path.exists() or csv_path.read_bytes() != text:
        _write_atomic(csv_path, text)
    provenance = design_provenance(spec, set_name)
    if json_path.exists():
        try:
            recorded = json.loads(json_path.read_text())
        except (OSError, ValueError) as exc:
            raise SobolDesignError(f"{json_path}: unreadable design provenance ({exc})") from exc
        current = {"scipy": provenance["scipy"], "numpy": provenance["numpy"]}
        built = {"scipy": recorded.get("scipy"), "numpy": recorded.get("numpy")}
        if current != built:
            later = recorded.setdefault("rebuilt_with", [])
            if not any({k: e.get(k) for k in current} == current for e in later):
                later.append({**current, "utc": _utc_now()})
                _write_json(json_path, recorded)
            report(
                f"design {set_name}: rebuilt with scipy {current['scipy']}, numpy "
                f"{current['numpy']} (built with scipy {built['scipy']}, numpy {built['numpy']}); "
                "the rebuilt design is equal, recorded"
            )
    else:
        _write_json(json_path, provenance)
    return design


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
        self._builds: dict[str, tuple[Any, Any, str]] = {}
        for record in self._records():
            if malformed_record(self.store, record["key"], record) is not None:
                # Its builds are not trusted; its key is a failed key when a command plans it.
                continue
            fields = record.get("key_fields")
            fields = fields if isinstance(fields, Mapping) else {}
            for attempt in record["attempts"]:
                if attempt.get("status") == VERIFIED:
                    self._builds.setdefault(
                        fields.get("executable_sha256"),
                        (attempt.get("git_commit"), attempt.get("version"), record["key"]),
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

    def refuse_changed_run_inputs(self, planned: Sequence[PlannedRun]) -> list[str]:
        """Before any key is dispatched: halt the runner (:meth:`_halt`) for each planned key
        whose stored latest attempt records other run-time inputs than the command's and of which
        any attempt passed (:meth:`_refused_run_inputs`), as
        :meth:`process` would refuse it, so that no key is run or reduced when the command will
        exit 2 on such a key, whatever order the keys are processed in. Each such key's reason
        (the one :meth:`process` reports for it) is a command error; the keys are then processed
        as usual: each refused key is reported with its changed roles, each key that needs a run
        or a reduction is reported ``not run``, and stored keys are judged and reported. A record
        that cannot be read, or whose attempts cannot be read, is left to :meth:`process`.

        Returns:
            The refused keys, in planned order (empty when none).
        """
        refused = []
        for key in dict.fromkeys(entry.key for entry in planned):
            record, problem = _load_record(self.store, key)
            if record is None or problem is not None:
                continue
            if malformed_record(self.store, key, record) is not None:
                continue
            changes = self._refused_run_inputs(record)
            if changes:
                self._halt(_run_inputs_refusal(changes))
                refused.append(key)
        return refused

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
        """Bring one key to a verified run reduced under the command's reducer set.

        A key whose ``record.json`` is absent is a partial run, cleared and run (:meth:`_run`). A
        ``record.json`` that exists but cannot be read (:func:`unreadable_record`) is a failed key,
        reported with its reason, never re-run (with ``--retry-failed`` too) and left, with the
        rest of the key's directory, unchanged. A readable record whose attempts cannot be read
        (:func:`malformed_record`) is a failed key, reported with its reason, never re-run (with
        ``--retry-failed`` too) and left byte-unchanged: a new attempt would append to, or
        overwrite, a history that cannot be read. A record whose latest attempt records other
        run-time inputs than the command's (:func:`changed_run_inputs`) and of which any attempt
        passed (:meth:`_refused_run_inputs`) is a failed key, naming
        each changed role, never re-run, reduced or rewritten (with ``--retry-failed`` too), and
        its reason is also one of the command's errors (``fatal``, so :attr:`SetRun.errors`
        names it) that halts the runner: no further run starts, while stored keys are still
        judged and reported (:meth:`refuse_changed_run_inputs` has already halted it before any
        key was dispatched; this is the per-key backstop); one that records none is judged by
        the rules that follow, as before."""
        record, problem = _load_record(self.store, planned.key)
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
        changes = self._refused_run_inputs(record)
        if changes:
            reason = _run_inputs_refusal(changes)
            # Also a command error that starts no further run: a key with no record run now
            # would be recorded under the changed inputs and refused for good once the file is
            # restored. Stored keys are still judged and reported, and a caller that treats a
            # failed key as a failed model run (the benchmark's search) stops on the error.
            # :meth:`refuse_changed_run_inputs` has halted the runner before any key was
            # dispatched; this is the per-key backstop (a record written since).
            self._halt(reason)
            return Outcome(planned.key, "failed", [f"{planned.key}: {reason}"])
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
            "written_utc": _utc_now(),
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
                    "utc": _utc_now(),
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
        attempt records the command's run-time inputs under ``run_inputs``.

        ``record`` None is a key with no ``record.json``: a leftover run directory is cleared
        first, but only when this function's own lookup confirms ``record.json`` absent; one that
        exists, readable or not (:func:`unreadable_record`), is never cleared, run or rewritten.
        A record whose attempts cannot be read (:func:`malformed_record`) is never run here
        (:meth:`process` reports it failed); this refuses it again, writing nothing."""
        key = planned.key
        if record is not None:
            malformed = malformed_record(self.store, key, record)
            if malformed is not None:
                return Outcome(key, "failed", [f"{key}: {malformed}"])
        if record is None:
            found, problem = _load_record(self.store, key)
            if problem is not None:
                self.manifest.touch_run(key)  # its listed files are inspected again
                return Outcome(
                    key, "failed", [f"{key}: {unreadable_record(self.store, key, problem)}"]
                )
            if found is not None:
                path = self.store / RUNS / key / RECORD
                return Outcome(
                    key,
                    "failed",
                    [f"{key}: {path} exists, so nothing was cleared or run; run the command again"],
                )
        messages = [f"{key}: {reason}"] if reason else []
        if self.runner.reason is not None:
            return Outcome(key, "failed", [*messages, f"{key}: not run: {self.runner.reason}"])
        self.manifest.touch_run(key)  # before anything under it is cleared or written
        run_directory = self.store / RUNS / key
        output = self.store / OUTPUT / key
        if record is None:
            if run_directory.exists():  # a partial run: record.json confirmed absent above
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
            "started_utc": _utc_now(),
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
        """Compare a run's commit and version with the store's other runs of its executable."""
        executable = planned.fields["executable_sha256"]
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
    return run_set(
        spec,
        set_name,
        workers=workers,
        timeout_s=timeout_s,
        keep=keep,
        retry_failed=retry_failed,
        report=report,
    ).status


KEY_VERIFIED = "verified"
KEY_REUSED = "reused"
KEY_FAILED = "failed"
"""A key's outcome in a :class:`SetRun`: run (or reduced from kept output) and verified now,
reused from the store, or failed (failed now, or skipped as failed before)."""


@dataclass(frozen=True)
class KeyOutcome:
    """What :func:`run_set` did with one run key.

    Attributes:
        outcome: :data:`KEY_VERIFIED`, :data:`KEY_REUSED` or :data:`KEY_FAILED`.
        reason: Why it failed (the command's messages for the key), or None.
    """

    outcome: str
    reason: str | None = None


@dataclass(frozen=True)
class SetRun:
    """What :func:`run_set` returns.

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


def run_set(
    spec: CalibrationSpec,
    set_name: str,
    *,
    workers: int = 8,
    timeout_s: float = RUN_TIMEOUT_S,
    keep: int | None = None,
    retry_failed: bool = False,
    reuse_failures: bool = False,
    expected_planned_with: Mapping[str, str] | None = None,
    expected_run_inputs: Mapping[str, str] | None = None,
    report: Callable[[str], None] = print,
) -> SetRun:
    """The ``run`` command on an already loaded spec, in-process: what :func:`run_command` does
    after loading the spec, returning beside the exit status each design row's run key and each
    key's outcome (:class:`SetRun`). A caller may pass a spec built in memory (another box, say);
    its ``store`` is the store used.

    The store lock is taken here and released before returning (it is not re-entrant: the caller
    must not hold it). Signals are handled as :func:`run_command` describes.

    With ``reuse_failures`` every key whose latest attempt failed (``unverified``, or ``failed``
    for this command: :meth:`StoreCommand.failed_here`) is reused as a failure with its stored
    reason and never re-run, so a caller that reruns sees the same outcome (the default is the
    ``run`` command's behaviour: an ``unverified`` key is re-run).

    With ``expected_planned_with`` (the ``executable_sha256``, ``inputs_sha256`` and
    ``reducer_set_identity`` a caller requires, as :attr:`SetRun.planned_with` reports them) the
    command is refused (:class:`PlannedKeysChanged`) right after the inputs are hashed, before any
    key is planned or run, when any differs; None (the ``run`` command) checks nothing. With
    ``expected_run_inputs`` (the run-time inputs a caller read, :attr:`StoreInputs.run_inputs`)
    the command is refused the same way, at the same point, when the run-time inputs it reads
    differ from them (:func:`compare_run_inputs`, naming each role), so no run is made under
    inputs the caller did not read (``confirm``'s run against its reference run).

    Once the keys are planned, and before any is dispatched, a planned key whose stored run records
    other run-time inputs halts the command (:meth:`StoreCommand.refuse_changed_run_inputs`): no key
    is run or reduced, each refused key is reported with its changed roles, and the status is
    :data:`EXIT_ERROR`.

    Raises:
        As :func:`run_command`, but for the spec's loading.
    """
    check_run_arguments(workers, timeout_s, keep)
    check_set_name(spec, set_name)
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
            status, design, planned, outcomes, errors, planned_with = _run_locked(
                spec,
                set_name,
                workers,
                timeout_s,
                keep,
                retry_failed,
                runner,
                report,
                reuse_failures,
                expected_planned_with,
                expected_run_inputs,
            )
    finally:
        for signum, handler in previous.items():
            signal.signal(signum, handler)
    key_of = {row: entry.key for entry in planned for row in entry.rows}
    rows = tuple((row.row_id, key_of[(set_name, row.row_id)]) for row in design.rows)
    keys = {}
    for outcome in outcomes:
        mapped = _KEY_OUTCOMES[outcome.action]
        reason = ("; ".join(outcome.messages) or outcome.action) if mapped == KEY_FAILED else None
        keys[outcome.key] = KeyOutcome(mapped, reason)
    return SetRun(status, rows, keys, runner.interrupted, errors, planned_with)


def _run_locked(
    spec: CalibrationSpec,
    set_name: str,
    workers: int,
    timeout_s: float,
    keep: int | None,
    retry_failed: bool,
    runner: CaptureRunner,
    report: Callable[[str], None],
    reuse_failures: bool = False,
    expected: Mapping[str, str] | None = None,
    expected_run_inputs: Mapping[str, str] | None = None,
) -> tuple[int, SobolDesign, list[PlannedRun], list[Outcome], tuple[str, ...], dict[str, str]]:
    """The body of :func:`run_set`, with the store locked: the exit status, the design, the
    planned runs, each key's outcome, the fatal errors and what the keys were planned with. A
    spec set is rebuilt and a proposed set resolved (:func:`stored_design`) by
    :func:`store_design`."""
    report_held_fixed(spec, report)
    inputs = prepare_inputs(spec, spec.store / INPUTS_HASH_CACHE)
    identity = reducer_set_identity(spec, inputs.helpers)
    planned_with = {
        "executable_sha256": inputs.executable_sha256,
        "inputs_sha256": inputs.inputs_sha256,
        "reducer_set_identity": identity,
    }
    if expected is not None:
        changed = [
            f"{name} {expected.get(name)} -> {value}"
            for name, value in planned_with.items()
            if expected.get(name) != value
        ]
        if changed:
            raise PlannedKeysChanged(
                f"set {set_name}: its run keys would be planned with another {'; '.join(changed)} "
                "than expected (a rebuild, changed tree files or a reducer edit); nothing was run"
            )
    if expected_run_inputs is not None:
        moved = compare_run_inputs(expected_run_inputs, inputs.run_inputs)
        if moved:
            raise PlannedKeysChanged(
                f"set {set_name}: its runs would read other run-time inputs than expected "
                f"({describe_run_inputs(moved)}; a file changed since the caller read it); "
                "nothing was run: restore the file, or run again"
            )
    manifest = StoreManifest(spec.store)
    # Updated once, however the body ends, so every key it wrote is listed.
    try:
        design = store_design(spec, set_name, keep, report)
        planned = plan_runs(
            spec, inputs.template, design, inputs.executable_sha256, inputs.inputs_sha256
        )
        command = StoreCommand(
            spec, inputs, identity, timeout_s, runner, manifest, retry_failed, reuse_failures
        )
        # Decided before the pool starts, so no key is run in an order that reaches a refused
        # key late.
        command.refuse_changed_run_inputs(planned)
        report(
            f"store {spec.store}: set {set_name}, {len(design.rows)} rows, {len(planned)} runs, "
            f"reducer set {identity[:12]}, inputs {inputs.inputs_sha256[:12]}, "
            f"snapshots {calibration_snapshots(spec)}"
        )
        outcomes: list[Outcome] = []
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(command.process, entry): entry for entry in planned}
            for future in as_completed(futures):
                entry = futures[future]
                try:
                    outcome = future.result()
                except Exception as exc:  # recorded as that key's failure; the command goes on
                    manifest.touch_run(entry.key)  # whatever it wrote is listed
                    outcome = Outcome(entry.key, "failed", [f"{entry.key}: error: {exc!r}"])
                for message in outcome.messages:
                    report(message)
                outcomes.append(outcome)
    except BaseException:  # listed too; an update failure does not replace the exception
        manifest.update_after_error(report)
        raise
    # Before the status is decided, so a signal that arrives during the update counts.
    manifest.update(designs=True, report=report)
    changed = changed_store_inputs(inputs)
    if changed:
        command.fatal.append(f"{', '.join(changed)} changed during the command")
    counts = {
        action: sum(1 for outcome in outcomes if outcome.action == action) for action in ACTIONS
    }
    for message in dict.fromkeys(command.fatal):
        report(f"error: {message}")
    if runner.interrupted:
        report("error: interrupted")
    report(
        f"reused {counts['reused']}, reduced from kept output {counts['reduced']}, "
        f"run {counts['run']}, failed {counts['failed']}, skipped failed {counts['skipped']}"
    )
    ok = (
        counts["failed"] == 0
        and counts["skipped"] == 0
        and not command.fatal
        and not runner.interrupted
    )
    errors = tuple(dict.fromkeys(command.fatal))
    return EXIT_OK if ok else EXIT_ERROR, design, planned, outcomes, errors, planned_with


# A round of several proposed sets.


class RoundSetError(SobolDesignError):
    """A set of a round that :func:`run_round` refuses before writing anything: the refusal
    :func:`check_proposed_set` raised for it (its message unchanged, the original exception as
    ``__cause__``), or a name the round already holds, exactly or but for case.

    Attributes:
        set_name: The refused set's name, as the caller gave it.
    """

    def __init__(self, set_name: Any, message: str) -> None:
        """A refusal of the round's set ``set_name``."""
        super().__init__(message)
        self.set_name = set_name


@dataclass(frozen=True)
class RoundSet:
    """One proposed set of a round (:func:`run_round`).

    Attributes:
        name: The set's name (the rules of :func:`check_proposed_set`).
        design: Its design (:func:`~mimic_bench.design.proposed_design`).
        provenance: Where its points came from, as a JSON-writable mapping
            (:func:`store_proposed_design`).
    """

    name: str
    design: SobolDesign
    provenance: Mapping[str, Any]


@dataclass(frozen=True)
class RoundRun:
    """What :func:`run_round` returns.

    Attributes:
        status: The round's aggregate status: :data:`EXIT_ERROR` when any key of the round failed
            (failed now, or skipped as failed before), a fatal error stopped it or a signal
            interrupted it; :data:`EXIT_OK` otherwise.
        sets: Per set, by name in the caller's order, what :func:`run_set` would return for it
            (:class:`SetRun`), with the shared-key rule of :func:`run_round`.
        keys: Each distinct key of the round, in canonical order (the order of first appearance
            over the sets, then the rows), with its outcome in the first set that maps to it; for
            printing.
        interrupted: Whether SIGINT or SIGTERM halted the round.
        errors: The round's fatal errors (as :attr:`SetRun.errors`).
        planned_with: What the round planned its run keys with (as :attr:`SetRun.planned_with`).
    """

    status: int
    sets: Mapping[str, SetRun]
    keys: Mapping[str, KeyOutcome]
    interrupted: bool = False
    errors: tuple[str, ...] = ()
    planned_with: Mapping[str, str] = field(default_factory=dict)


def run_round(
    spec: CalibrationSpec,
    sets: Sequence[RoundSet],
    *,
    workers: int = 8,
    timeout_s: float = RUN_TIMEOUT_S,
    expected_planned_with: Mapping[str, str] | None = None,
    expected_run_inputs: Mapping[str, str] | None = None,
    reuse_failures: bool = False,
    report: Callable[[str], None] = print,
) -> RoundRun:
    """Store and run the proposed sets of one round under one store lock.

    ``sets`` are in the caller's canonical order. With the lock held (taken here and released
    before returning; the caller must not hold it; SIGINT and SIGTERM are handled as
    :func:`run_command` describes, the handlers installed before the lock is taken and restored
    after it is released):

    0. **Guard.** The inputs are prepared and hashed, and ``expected_planned_with`` and
       ``expected_run_inputs`` are checked as :func:`run_set` checks them: a difference raises
       :class:`PlannedKeysChanged` (:class:`RunInputsChanged` for the run-time inputs, naming each
       changed role) before any set is stored or any key run.
    1. **Check.** Every set is checked by :func:`check_proposed_set`, writing nothing. A refusal
       of any set (a different set already stored under its name, say) refuses the whole round
       before anything is written, as :class:`RoundSetError` (a
       :class:`~mimic_bench.design.SobolDesignError`) naming the set in ``set_name``. So is a
       name given twice in the round, or twice but for case (one file on a case-insensitive
       filesystem).
    2. **Store.** Each set is stored by :func:`store_proposed_design` (every rule its own; a set
       already stored identically writes nothing).
    3. **Run.** Each set is resolved as :func:`run_set` resolves it (:func:`store_design`) and
       its rows planned (:func:`plan_runs`). Each distinct key of the round is processed once, by
       :func:`run_set`'s per-key rules (:class:`StoreCommand`), in one pool of ``workers``
       threads, submitted in canonical order (the order of first appearance over the sets, then
       the rows). A key's record gets every ``(set, row)`` of the round that maps to it; its
       raw output is kept when a row of the first set mapping to it says keep, as a run of the
       sets one after another keeps it.
    4. **Manifest.** Once the sets are checked, the manifest is updated once
       (:meth:`StoreManifest.update`), when the round ends, however it ends: every key the round
       wrote is listed, with the design files.

    So, for every key that does not fail, the records written and each set's :class:`SetRun`
    equal those of :func:`store_proposed_set` and :func:`run_set` called set by set in the same
    order (with the same ``reuse_failures``). A key shared by several sets is reported, in the
    first set that maps to it, as it was processed, and in each later set as reused (or failed).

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
    which is also a fatal error, found among the round's keys before any is dispatched, so the
    round runs or reduces no key. A set's ``status`` is
    :func:`run_set`'s rule over its own keys (:data:`EXIT_OK` unless one of them failed, or the
    round has a fatal error or was interrupted); the round's own ``status`` is
    :data:`EXIT_ERROR` when any key failed. A fatal error (an input changed during the round, a
    commit or version mismatch, a stored run made under other run-time inputs) is in every set's
    ``errors``.

    Args:
        spec: The loaded calibration spec, whose ``store`` is used.
        sets: The round's proposed sets, in canonical order.
        workers: Runs at once.
        timeout_s: Seconds one run may take.
        expected_planned_with: As :func:`run_set`'s: the ``executable_sha256``,
            ``inputs_sha256`` and ``reducer_set_identity`` the caller requires, or None.
        expected_run_inputs: As :func:`run_set`'s: the run-time inputs the caller read, or None.
        reuse_failures: As :func:`run_set`'s.
        report: Where progress lines and the final counts go.

    Returns:
        The round's results (:class:`RoundRun`).

    Raises:
        RoundSetError: If a set is refused (above); nothing is written.
        PlannedKeysChanged: If ``expected_planned_with`` differs; nothing is stored or run.
        RunInputsChanged: If ``expected_run_inputs`` differs; nothing is stored or run.
        StoreLockedError: If the store is locked.
        StoreError, TreeLayoutError, RunFileError, CaptureError, StatisticError: As
            :func:`run_set`, for a check before the first run or an unusable argument.
    """
    check_run_arguments(workers, timeout_s, None)
    sets = tuple(sets)
    store = spec.store
    store.mkdir(parents=True, exist_ok=True)
    runner = CaptureRunner()
    previous: dict[int, Any] = {}
    # As in run_set: installed before the lock is taken and restored after it is released, so no
    # signal arrives while the lock is held without them (which would leave a stale lock).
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
    return RoundRun(status, results, round_keys, interrupted, errors, planned_with)


def _check_round(spec: CalibrationSpec, sets: Sequence[RoundSet]) -> None:
    """Check every set of a round as :func:`store_proposed_design` would, writing nothing, and
    refuse a name the round holds twice, exactly or but for case.

    Raises:
        RoundSetError: Naming the first refused set, in the caller's order.
    """
    seen: dict[str, str] = {}
    for entry in sets:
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
    identity = reducer_set_identity(spec, inputs.helpers)
    planned_with = {
        "executable_sha256": inputs.executable_sha256,
        "inputs_sha256": inputs.inputs_sha256,
        "reducer_set_identity": identity,
    }
    names = ", ".join(str(entry.name) for entry in sets) or "no sets"
    if expected is not None:
        changed = [
            f"{name} {expected.get(name)} -> {value}"
            for name, value in planned_with.items()
            if expected.get(name) != value
        ]
        if changed:
            raise PlannedKeysChanged(
                f"round ({names}): its run keys would be planned with another "
                f"{'; '.join(changed)} than expected (a rebuild, changed tree files or a reducer "
                "edit); nothing was stored or run"
            )
    if expected_run_inputs is not None:
        moved = compare_run_inputs(expected_run_inputs, inputs.run_inputs)
        if moved:
            raise RunInputsChanged(
                f"round ({names}): its runs would read other run-time inputs than expected "
                f"({describe_run_inputs(moved)}; a file changed since the caller read it); "
                "nothing was stored or run: restore the file, or use a new store"
            )
    _check_round(spec, sets)
    manifest = StoreManifest(spec.store)
    # As in run_set: updated once, however the body ends.
    try:
        for entry in sets:
            store_proposed_design(spec, entry.name, entry.design, entry.provenance, report)
        designs = [store_design(spec, entry.name, None, report) for entry in sets]
        per_set, planned, first_set = _plan_round(spec, inputs, designs)
        command = StoreCommand(
            spec, inputs, identity, timeout_s, runner, manifest, False, reuse_failures
        )
        # As in run_set: decided before the pool starts.
        command.refuse_changed_run_inputs(planned)
        report(
            f"store {spec.store}: round of {len(sets)} sets ({names}), "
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
        f"round: reused {counts['reused']}, reduced from kept output {counts['reduced']}, "
        f"run {counts['run']}, failed {counts['failed']}, skipped failed {counts['skipped']}"
    )
    errors = tuple(dict.fromkeys(command.fatal))
    return per_set, planned, first_set, outcomes, errors, planned_with
