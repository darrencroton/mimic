#!/usr/bin/env python3
"""Decide whether the ladder's run files and runs are what they should be.

Usage::

    python experiments/lab-ladder/checks.py verify-run RUN_DIR [--root DIR]
    python experiments/lab-ladder/checks.py last-rung-is-shipped PACKAGE BOX [--root DIR]
    python experiments/lab-ladder/checks.py one-group-apart PACKAGE BOX [--root DIR]
    python experiments/lab-ladder/checks.py join-control BOX [--root DIR]
    python experiments/lab-ladder/checks.py no-stellar-mass RUN_DIR [--block-rows N]
    python experiments/lab-ladder/checks.py same-content OUTPUT_A OUTPUT_B [--control]
                                                         [--block-rows N]
    python experiments/lab-ladder/checks.py same-bytes TREE_A TREE_B [--leave-out PATH ...]
    python experiments/lab-ladder/checks.py same-record RUN_DIR_A RUN_DIR_B

Each command runs the function of the same name and prints one JSON object: ``check``,
``subject`` (the arguments), ``verdict``, ``reasons`` and ``differences`` (empty but for
``join-control``, ``same-content``, ``same-bytes`` and ``same-record``). The exit status is 0 for
``pass``, 1 for ``fail``, 2 for ``error`` and 64 for a refused argument, which includes an option
the check does not take.

``fail`` means that the thing checked is wrong; a file that a run or a tree should hold but does
not is wrong. ``error`` means that the check could not be made, because an input to it is absent
(a reference run file, ``ladder.yaml``, ``simulation_info.yaml``, ``run.json``, the manifest, a
whole directory), any file is unreadable or not of the form the check relies on, or there is
nothing to check (a run without galaxies, two trees without a file to compare). Every reason found
is listed, those of an ``error`` first, and ``error`` wins over ``fail``.

Nothing here writes a file, applies a tolerance, or imports the generator or the driver, so that
a mistake in either is not repeated in the check of its work.
"""

from __future__ import annotations

import argparse
import contextlib
import copy
import datetime as dt
import decimal
import hashlib
import json
import math
import os
import re
import stat
import sys
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from itertools import zip_longest
from pathlib import Path, PurePosixPath
from typing import Any, NoReturn

import h5py
import numpy as np
import yaml

HERE = Path(__file__).resolve().parent
DEFAULT_ROOT = HERE.parent.parent

# Rows of a dataset read at once. A sage26 galaxy record is about 1.4 kB, so a block of them is
# about 100 MB in each of the files compared.
BLOCK_ROWS = 65536

PASS, FAIL, ERROR = "pass", "fail", "error"
EXIT_STATUS = {PASS: 0, FAIL: 1, ERROR: 2}
EXIT_REFUSED = 64

MASTER = "model.hdf5"
PER_FILE = re.compile(r"model_\d+\.hdf5")
SIMULATION_INFO = "simulation_info.yaml"
VERSION_INFO = "metadata/version_info.json"
OUTPUT_SCHEMA = "metadata/output_schema.json"

# Top-level run-file keys that set the substep scheme, each an attribute of the master file, and
# what Mimic takes for one that is absent. SubSteps has no entry: every run file states it.
TIMESTEP_KEYS = ("SubSteps", "TimestepScheme", "MinDynamicSubsteps", "MaxDynamicSubsteps")
TIMESTEP_DEFAULTS = {
    "TimestepScheme": "fixed",
    "MinDynamicSubsteps": 1,
    "MaxDynamicSubsteps": 200,
}

# Module phases outside ``modules.phases``: before the substeps, and after them.
PHASES_BEFORE = ("pre_timestep",)
PHASES_AFTER = ("post_timestep", "post_snapshot")

MODULE_COLUMNS = ("module_name", "phase", "processing_mode")
PARAMETER_COLUMNS = ("param_name", "value")

# The driver's two messages for a tree file that is not there, each of which leaves exit status 0.
MISSING_FILE = re.compile(r"(?:is|are) missing and (?:was|were) skipped|Missing tree ")
ANSI = re.compile(r"\x1b\[[0-9;]*m")
MANIFEST_LINE = re.compile(r"([0-9a-f]{64})  (.+)")


class CheckError(Exception):
    """An input to a check is absent, unreadable or not of the form the check relies on."""


class Refused(Exception):
    """An argument cannot be accepted."""


class _Absent:
    """The value of a key or object that one side does not hold."""

    def __repr__(self) -> str:
        return "(absent)"


ABSENT = _Absent()


# ---------------------------------------------------------------------------------------------
# Verdicts
# ---------------------------------------------------------------------------------------------


@dataclass
class Verdict:
    """What one check found, gathered while it is made.

    Attributes:
        check: The function's name.
        subject: Its arguments, by name, less the repository root and the block size.
        failures: Why the thing checked is wrong.
        errors: Why the check could not be made.
        differences: What differs, accepted or not, as JSON-ready mappings.
    """

    check: str
    subject: dict[str, Any]
    failures: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    differences: list[dict[str, Any]] = field(default_factory=list)

    @property
    def verdict(self) -> str:
        """``error`` if the check could not be made, else ``fail`` or ``pass``."""
        if self.errors:
            return ERROR
        return FAIL if self.failures else PASS

    @property
    def reasons(self) -> list[str]:
        """Every reason found, those of an error first."""
        return self.errors + self.failures

    def as_dict(self) -> dict[str, Any]:
        """Return the JSON object the command line prints."""
        return {
            "check": self.check,
            "subject": self.subject,
            "verdict": self.verdict,
            "reasons": self.reasons,
            "differences": self.differences,
        }

    @contextlib.contextmanager
    def step(self, what: str) -> Iterator[None]:
        """Make one part of a check, turning whatever stops it into a reason for ``error``.

        Every exception is caught: a part that could not be finished must neither pass nor keep
        the parts after it from being made, and an uncaught one would give the exit status of
        ``fail``.
        """
        try:
            yield
        except CheckError as err:
            self.errors.append(str(err))
        except Exception as err:
            self.errors.append(f"{what}: cannot be read or checked: {type(err).__name__}: {err}")


# ---------------------------------------------------------------------------------------------
# Files and directories
# ---------------------------------------------------------------------------------------------


def _sha256_file(path: Path) -> str:
    """Return the SHA-256 of a file as lower-case hex, reading it in blocks."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _read_input(path: Path) -> bytes:
    """Read a whole small file that a check cannot be made without."""
    try:
        return path.read_bytes()
    except FileNotFoundError as err:
        raise CheckError(f"{path} is absent") from err
    except OSError as err:
        raise CheckError(f"{path} cannot be read: {err.strerror}") from err


def _require_directory(path: Path) -> None:
    if not path.is_dir():
        raise CheckError(f"{path} is absent or not a directory")


def _list_files(top: Path, refuse_links: bool = False) -> tuple[dict[str, Path], list[str]]:
    """List every file under a directory; empty directories leave no trace.

    Args:
        top: The directory.
        refuse_links: Report a symbolic link as a problem. Otherwise a link to a file counts as
            that file, and a link to a directory is a problem, since it is not descended.

    Returns:
        The files by path relative to `top`, and a message for each entry that cannot be read as
        a file or a directory.
    """
    files: dict[str, Path] = {}
    problems: list[str] = []

    def walk(directory: Path) -> None:
        try:
            with os.scandir(directory) as scan:
                entries = sorted(scan, key=lambda entry: entry.name)
        except OSError as err:
            problems.append(f"{directory} cannot be read: {err.strerror}")
            return
        for entry in entries:
            path = directory / entry.name
            if entry.is_symlink() and refuse_links:
                problems.append(f"{path} is a symbolic link")
            elif entry.is_dir(follow_symlinks=False):
                walk(path)
            else:
                try:
                    regular = stat.S_ISREG(path.stat().st_mode)
                except OSError as err:
                    problems.append(f"{path} cannot be read: {err.strerror}")
                    continue
                if regular:
                    files[path.relative_to(top).as_posix()] = path
                else:
                    problems.append(f"{path} is not a regular file")

    walk(top)
    return files, problems


def _first_byte_apart(path_a: Path, path_b: Path) -> int | None:
    """Return the offset of the first byte that differs between two files; None when equal."""
    offset = 0
    with path_a.open("rb") as file_a, path_b.open("rb") as file_b:
        while True:
            block_a, block_b = file_a.read(1 << 20), file_b.read(1 << 20)
            if block_a != block_b:
                shared = min(len(block_a), len(block_b))
                for index in range(shared):
                    if block_a[index] != block_b[index]:
                        return offset + index
                return offset + shared
            if not block_a:
                return None
            offset += len(block_a)


# ---------------------------------------------------------------------------------------------
# YAML and JSON as ordered data
# ---------------------------------------------------------------------------------------------


class _StrictLoader(yaml.SafeLoader):
    """The safe loader, refusing a key given twice in one mapping, as Mimic does."""

    def construct_mapping(self, node: yaml.MappingNode, deep: bool = False) -> dict[Any, Any]:
        seen = set()
        for key_node, _ in node.value:
            key = self.construct_object(key_node, deep=True)
            if key in seen:
                raise yaml.constructor.ConstructorError(
                    None, None, f"key {key!r} is given twice", key_node.start_mark
                )
            seen.add(key)
        return super().construct_mapping(node, deep)


def _parse_yaml(data: bytes, path: Path) -> dict[str, Any]:
    """Parse a YAML document that is a mapping."""
    try:
        document = yaml.load(data, Loader=_StrictLoader)  # a SafeLoader subclass
    except (yaml.YAMLError, ValueError, TypeError) as err:
        raise CheckError(f"{path} is not readable YAML: {' '.join(str(err).split())}") from err
    return _mapping(document, str(path))


def _load_yaml(path: Path) -> dict[str, Any]:
    return _parse_yaml(_read_input(path), path)


def _load_json(path: Path) -> dict[str, Any]:
    """Read a JSON object, refusing a key given twice in one object."""

    def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        if len({key for key, _ in pairs}) != len(pairs):
            raise ValueError("a key is given twice in one object")
        return dict(pairs)

    try:
        document = json.loads(_read_input(path), object_pairs_hook=unique)
    except ValueError as err:
        raise CheckError(f"{path} is not readable JSON: {err}") from err
    return _mapping(document, str(path))


def _mapping(value: Any, where: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise CheckError(f"{where} is not a mapping")
    return value


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _same_value(a: Any, b: Any) -> bool:
    """Whether two parsed values have one type and one printed form, so 1, 1.0 and true differ."""
    return type(a) is type(b) and repr(a) == repr(b)


def _data_differences(
    a: Any, b: Any, path: tuple[Any, ...] = ()
) -> Iterator[tuple[str, tuple[Any, ...], Any, Any]]:
    """Yield every way two parsed documents differ, as (what, path, value in a, value in b).

    Values are equal when their types and their printed forms are, so 1, 1.0 and true are three
    values. The order of the keys two mappings share is compared, and a key or list item one
    side does not hold has the value `ABSENT` there.
    """
    if isinstance(a, dict) and isinstance(b, dict):
        for key in [*a, *(key for key in b if key not in a)]:
            yield from _data_differences(a.get(key, ABSENT), b.get(key, ABSENT), (*path, key))
        order_a, order_b = [key for key in a if key in b], [key for key in b if key in a]
        if order_a != order_b:
            yield "key order", path, order_a, order_b
    elif isinstance(a, list) and isinstance(b, list):
        for index, (item_a, item_b) in enumerate(zip_longest(a, b, fillvalue=ABSENT)):
            yield from _data_differences(item_a, item_b, (*path, index))
    elif not _same_value(a, b):
        yield "value", path, a, b


def _dotted(path: tuple[Any, ...]) -> str:
    """Write a path in a document as ``modules.phases.name[2]``."""
    text = ""
    for part in path:
        text += f"[{part}]" if isinstance(part, int) else f".{part}" if text else str(part)
    return text


def _show(value: Any) -> str:
    """Write a parsed value for a reader."""
    return value if isinstance(value, str) else repr(value)


# ---------------------------------------------------------------------------------------------
# Run files
# ---------------------------------------------------------------------------------------------


def _ladder_path(root: Path) -> Path:
    return root / "experiments" / "lab-ladder" / "ladder.yaml"


def _runfile_path(root: Path, box: str, name: str) -> Path:
    return root / "experiments" / "lab-ladder" / "runfiles" / box / f"{name}.yaml"


def _shipped_path(root: Path, package: str, box: str) -> Path:
    return root / "models" / package / "input" / f"{package}_{box}.yaml"


def _load_package(root: Path, package: str, box: str) -> dict[str, Any]:
    """Read one package's part of the ladder, checking that the ladder has the package and box."""
    path = _ladder_path(root)
    ladder = _load_yaml(path)
    if box not in _mapping(ladder.get("boxes"), f"{path}: boxes"):
        raise CheckError(f"{path} has no box {box!r}")
    packages = _mapping(ladder.get("packages"), f"{path}: packages")
    if package not in packages:
        raise CheckError(f"{path} has no package {package!r}")
    spec = _mapping(packages[package], f"{path}: packages.{package}")
    rungs = spec.get("rungs")
    if not isinstance(rungs, list) or not rungs:
        raise CheckError(f"{path}: packages.{package}.rungs is not a list of rungs")
    for rung in rungs:
        if not isinstance(_mapping(rung, f"{path}: a rung of {package}").get("name"), str):
            raise CheckError(f"{path}: a rung of {package} has no name")
    return spec


def _phases(modules: dict[str, Any], where: str) -> list[tuple[str, list[Any]]]:
    """List a ``modules`` section's phases, each with its entries, in the order they run."""
    phases = [(name, modules.get(name)) for name in PHASES_BEFORE]
    phases += _mapping(modules.get("phases") or {}, f"{where}: modules.phases").items()
    phases += [(name, modules.get(name)) for name in PHASES_AFTER]
    result = []
    for name, entries in phases:
        if entries is not None and not isinstance(entries, list):
            raise CheckError(f"{where}: phase {name} is not a list of modules")
        for entry in entries or []:
            if not isinstance(entry, dict) or len(entry) != 1:
                raise CheckError(f"{where}: an entry of phase {name} is not one `module: mode`")
        result.append((name, entries or []))
    return result


def _module_rows(document: dict[str, Any], where: str) -> list[tuple[str, str, str]]:
    """List a run file's module entries as (module, phase, processing mode), in order."""
    modules = _mapping(document.get("modules"), f"{where}: modules")
    return [
        (str(module), str(phase), str(mode))
        for phase, entries in _phases(modules, where)
        for entry in entries
        for module, mode in entry.items()
    ]


def _as_range(stated: dict[str, Any], where: str) -> tuple[int, int]:
    """Read ``first_file`` and ``last_file`` of an ``input`` block as a range of tree files."""
    first, last = stated.get("first_file"), stated.get("last_file")
    if not _is_int(first) or not _is_int(last) or not 0 <= first <= last:
        raise CheckError(f"{where}: the tree-file range {first!r} to {last!r} is not a range")
    return first, last


def _box_range(root: Path, box: str) -> tuple[int, int]:
    """Return the range of every tree file of a box, as its ``simulation_info.yaml`` gives it."""
    path = root / "simulations" / box / SIMULATION_INFO
    return _as_range(_mapping(_load_yaml(path).get("input"), f"{path}: input"), str(path))


def _file_range(document: dict[str, Any], root: Path, box: str, where: str) -> tuple[int, int]:
    """Return the tree-file range a run file asks for: its own, else the simulation's."""
    stated = _mapping(document.get("input") or {}, f"{where}: input")
    if "first_file" not in stated or "last_file" not in stated:
        path = root / "simulations" / box / SIMULATION_INFO
        stated = {**_mapping(_load_yaml(path).get("input"), f"{path}: input"), **stated}
        where = f"{where} with {path}"
    return _as_range(stated, where)


# ---------------------------------------------------------------------------------------------
# HDF5
# ---------------------------------------------------------------------------------------------


@contextlib.contextmanager
def _open_hdf5(path: Path) -> Iterator[h5py.File]:
    """Open an HDF5 file to read, saying which file it was when it cannot be."""
    try:
        handle = h5py.File(path, "r")
    except OSError as err:
        raise CheckError(f"{path} cannot be read as HDF5: {err}") from err
    with handle:
        yield handle


def _holds(group: h5py.Group, name: str, kind: type) -> bool:
    """Whether a group itself holds an object of a kind by a name; a link elsewhere is not one."""
    link = group.get(name, getlink=True)
    return isinstance(link, h5py.HardLink) and isinstance(group[name], kind)


def _read_rows(dataset: h5py.Dataset, start: int, stop: int, name: str | None = None) -> np.ndarray:
    """Read rows `start` to `stop` of a dataset; every read of a dataset with rows is made here.

    Args:
        dataset: A dataset with at least one dimension.
        start: The first row.
        stop: The row after the last.
        name: A field of a compound dataset, to read that field alone.

    Returns:
        The field's values, or, without `name`, the rows' stored bytes, unconverted and with any
        padding, one opaque item for each element.
    """
    if name is not None:
        return dataset.fields(name)[start:stop]
    count = (stop - start, *dataset.shape[1:])
    file_space = dataset.id.get_space()
    file_space.select_hyperslab((start,) + (0,) * (len(count) - 1), count)
    return _read_raw(dataset.id, count, h5py.h5s.create_simple(count), file_space)


def _read_raw(source: Any, shape: tuple[int, ...], *spaces: Any) -> np.ndarray:
    """Read a low-level dataset or attribute as opaque items holding its stored bytes."""
    stored_type = source.get_type()
    raw = np.zeros(shape, dtype=np.dtype((np.void, stored_type.get_size())))
    source.read(*spaces, raw, mtype=stored_type)
    return raw


def _read_table(
    group: h5py.Group, name: str, columns: tuple[str, ...]
) -> list[tuple[str, ...]] | None:
    """Read one of Mimic's text tables as tuples of text; None when the file has none.

    Raises:
        ValueError: What is there is not a one-dimensional table of those columns.
    """
    if name not in group:
        return None
    table = group[name]
    if (
        not isinstance(table, h5py.Dataset)
        or table.dtype.names != columns
        or len(table.shape or ()) != 1
    ):
        raise ValueError(f"{name} is not a table of {', '.join(columns)}")
    rows: list[tuple[str, ...]] = []
    for start in range(0, table.shape[0], BLOCK_ROWS):
        stop = min(start + BLOCK_ROWS, table.shape[0])
        values = [_read_rows(table, start, stop, column) for column in columns]
        rows += [tuple(_text(item) for item in row) for row in zip(*values, strict=True)]
    return rows


def _text(value: Any) -> str:
    """Write a stored value as text, with digits enough to tell two values of its type apart."""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="backslashreplace")
    return str(value)


def _scalar_attribute(attributes: h5py.AttributeManager, name: str) -> Any:
    """Return an attribute of one element as a Python value, `ABSENT` when there is none."""
    if name not in attributes:
        return ABSENT
    values = np.asarray(attributes[name]).ravel()
    if values.size != 1:
        return values.tolist()
    value = values[0].item() if isinstance(values[0], np.generic) else values[0]
    return _text(value) if isinstance(value, bytes) else value


# ---------------------------------------------------------------------------------------------
# verify_run
# ---------------------------------------------------------------------------------------------


@dataclass
class _Reference:
    """What a reference run file calls for in its run's output."""

    digest: str
    document: dict[str, Any]
    first: int
    last: int
    modules: list[tuple[str, str, str]]
    parameters: list[tuple[str, Any]]
    snapshots: set[str]
    attributes: dict[str, Any]


def _load_reference(root: Path, box: str, name: str) -> _Reference:
    """Read the reference run file and work out what its run must hold."""
    path = _runfile_path(root, box, name)
    data = _read_input(path)
    document = _parse_yaml(data, path)
    where = str(path)
    first, last = _file_range(document, root, box, where)
    modules = _mapping(document.get("modules"), f"{where}: modules")
    parameters = _mapping(modules.get("parameters") or {}, f"{where}: modules.parameters")
    output = _mapping(document.get("output"), f"{where}: output")
    snapshots = output.get("snapshot_list")
    if not isinstance(snapshots, list) or not snapshots or not all(map(_is_int, snapshots)):
        raise CheckError(f"{where}: output.snapshot_list does not list the output snapshots")
    if "SubSteps" not in document:
        raise CheckError(f"{where} states no SubSteps")
    attributes = {key: document.get(key, TIMESTEP_DEFAULTS.get(key)) for key in TIMESTEP_KEYS}
    attributes |= {"FirstFile": first, "LastFile": last}
    for key, section in (("ModelName", "model"), ("SimulationName", "simulation")):
        attributes[key] = _mapping(document.get(section), f"{where}: {section}").get("name")
    return _Reference(
        digest=hashlib.sha256(data).hexdigest(),
        document=document,
        first=first,
        last=last,
        modules=_module_rows(document, where),
        parameters=list(parameters.items()),
        snapshots={f"Snap{number:03d}" for number in snapshots},
        attributes=attributes,
    )


def _same_number(stored: str, wanted: Any) -> bool:
    """Compare a parameter's stored text with a run file's value, as numbers."""
    try:
        return int(stored) == int(str(wanted))
    except ValueError:
        pass
    try:
        return float(stored) == float(str(wanted))
    except ValueError:
        return False


def _check_record(result: Verdict, run_dir: Path, reference: _Reference | None) -> None:
    """Check what ``run.json`` says of the run."""
    path = run_dir / "run.json"
    record = _load_json(path)
    if record.get("state") != "complete":
        result.failures.append(f"{path}: state is {record.get('state')!r}, not 'complete'")
    status = record.get("exit_status")
    if not _is_int(status) or status != 0:
        result.failures.append(f"{path}: exit_status is {status!r}, not 0")
    if reference is not None and record.get("run_file_sha256") != reference.digest:
        result.failures.append(
            f"{path}: run_file_sha256 is {record.get('run_file_sha256')!r}, and the reference "
            f"run file's is {reference.digest!r}"
        )


def _check_run_file_copy(result: Verdict, path: Path, reference: _Reference) -> None:
    """Check the copy of the run file that Mimic left in its output."""
    if not path.is_file():
        result.failures.append(f"{path} is missing")
        return
    for what, where, a, b in _data_differences(_load_yaml(path), reference.document):
        result.failures.append(
            f"{path}: {what} of {_dotted(where) or 'the file'} is {_show(a)}, and the reference "
            f"run file has {_show(b)}"
        )


def _check_log(result: Verdict, path: Path) -> None:
    """Look in the run's log for a tree file that Mimic skipped."""
    if not path.is_file():
        result.failures.append(f"{path} is missing")
        return
    with path.open(encoding="utf-8", errors="replace") as handle:
        for line in handle:
            plain = ANSI.sub("", line).strip()
            if MISSING_FILE.search(plain):
                result.failures.append(f"{path} reports a missing tree file: {plain}")


def _check_pipeline(
    result: Verdict, path: Path, group: h5py.Group | dict[str, Any], reference: _Reference
) -> None:
    """Check the modules and parameters a file records against the reference's, row by row."""

    def compare(
        name: str,
        columns: tuple[str, ...],
        wanted: Sequence[tuple[Any, ...]],
        same: Callable[[tuple[str, ...], tuple[Any, ...]], bool],
    ) -> None:
        try:
            rows = _read_table(group, name, columns)
        except ValueError as err:
            result.failures.append(f"{path}: RunProperties/{err}")
            return
        if rows is None and wanted:
            result.failures.append(
                f"{path}: RunProperties/{name} is absent, and the run file configures {len(wanted)}"
            )
        elif rows is not None and not wanted:
            result.failures.append(
                f"{path}: RunProperties/{name} is present, and the run file configures none"
            )
        for index, (row, want) in enumerate(
            zip_longest(rows or [], wanted if rows is not None else [])
        ):
            if row is None or want is None or not same(row, want):
                result.failures.append(
                    f"{path}: RunProperties/{name} row {index} is {_row_text(row)}, and the run "
                    f"file has {_row_text(want)}"
                )

    compare("EnabledModules", MODULE_COLUMNS, reference.modules, lambda row, want: row == want)
    compare(
        "Parameters",
        PARAMETER_COLUMNS,
        reference.parameters,
        lambda row, want: row[0] == want[0] and _same_number(row[1], want[1]),
    )


def _row_text(row: tuple[Any, ...] | None) -> str:
    return "(absent)" if row is None else " ".join(str(item) for item in row)


def _check_hdf5(result: Verdict, path: Path, reference: _Reference, is_master: bool) -> None:
    """Check one HDF5 output file's pipeline, snapshots and, in the master, its settings."""
    with _open_hdf5(path) as handle:
        properties = handle["RunProperties"] if "RunProperties" in handle else {}
        _check_pipeline(result, path, properties, reference)
        snapshots = {name for name in handle if name.startswith("Snap")}
        for name in sorted(reference.snapshots):
            if name not in snapshots:
                fault = "is missing"
            elif not _holds(handle, name, h5py.Group):
                fault = "is not a group of this file"
            elif not is_master and not _holds(handle[name], "Galaxies", h5py.Dataset):
                fault = "has no Galaxies dataset"  # Mimic makes one even for no galaxy
            else:
                continue
            result.failures.append(f"{path}: output snapshot {name} {fault}")
        for name in sorted(snapshots - reference.snapshots):
            result.failures.append(f"{path}: {name} is not an output snapshot of the run file")
        if not is_master:
            return
        for name, wanted in reference.attributes.items():
            stored = _scalar_attribute(properties.attrs, name) if properties else ABSENT
            if type(stored) is not type(wanted) or stored != wanted:
                result.failures.append(
                    f"{path}: RunProperties attribute {name} is {_show(stored)}, and the run file "
                    f"has {_show(wanted)}"
                )


def _check_manifest(result: Verdict, path: Path, files: dict[str, Path]) -> None:
    """Check that the manifest names exactly the output's files, with the digests they have."""
    listed: dict[str, str] = {}
    for number, line in enumerate(
        _read_input(path).decode("utf-8").removesuffix("\n").split("\n"), 1
    ):
        match = MANIFEST_LINE.fullmatch(line)
        if match is None or match[2] in listed:
            raise CheckError(f"{path} line {number} is not a new file's `<SHA-256>  <path>`")
        listed[match[2]] = match[1]
    for name in sorted(set(listed) - set(files)):
        result.failures.append(f"{path} names {name}, which the output does not hold")
    for name, file in files.items():
        if name not in listed:
            result.failures.append(f"{path} does not name {name}, which the output holds")
            with result.step(str(file)):
                _sha256_file(file)  # an unreadable file is an error, whatever else is wrong
            continue
        with result.step(str(file)):
            if _sha256_file(file) != listed[name]:
                result.failures.append(f"{file} does not have the SHA-256 the manifest gives it")


def _check_whole_box(result: Verdict, reference: _Reference, root: Path, box: str) -> None:
    """Fail unless the reference run file reads every tree file of the box, and no other."""
    whole = _box_range(root, box)
    if (reference.first, reference.last) != whole:
        info = root / "simulations" / box / SIMULATION_INFO
        result.failures.append(
            f"the run file reads tree files {reference.first} to {reference.last}, and the whole of "
            f"{box} is {whole[0]} to {whole[1]} ({info})"
        )


def verify_run(run_dir: Path, root: Path = DEFAULT_ROOT) -> Verdict:
    """Decide whether a run is complete and is the run its run file describes, over a whole box.

    The reference is ``runfiles/<box>/<run name>.yaml`` in the repository, `box` and the run name
    being the last two parts of `run_dir`. Its tree-file range, its own or else the
    simulation's, must be the whole box's, ``input`` of ``simulations/<box>/simulation_info.yaml``;
    a run of part of a box, a cost probe, is not one this verifies, and a probe's directory, which
    carries a tag after the run name, has no reference run file to be found.

    Args:
        run_dir: The run's directory, which holds ``run.json``, ``run.log``, the manifest and
            ``output/``.
        root: The repository root.
    """
    result = Verdict("verify_run", {"run_dir": str(run_dir)})
    place = Path(os.path.abspath(run_dir))
    name, box = place.name, place.parent.name
    with result.step(str(run_dir)):
        _require_directory(run_dir)
    if result.errors:
        return result
    reference = None
    with result.step("the reference run file"):
        reference = _load_reference(root, box, name)
        _check_whole_box(result, reference, root, box)
    with result.step("run.json"):
        _check_record(result, run_dir, reference)
    with result.step("run.log"):
        _check_log(result, run_dir / "run.log")

    output = run_dir / "output"
    files: dict[str, Path] = {}
    with result.step(str(output)):
        _require_directory(output)
        files, problems = _list_files(output)
        result.errors.extend(problems)
        with result.step("the manifest"):
            _check_manifest(result, run_dir / "manifest.sha256", files)
        if reference is None:
            return result
        with result.step("the run file's copy"):
            _require_directory(output / "metadata")
            _check_run_file_copy(result, output / "metadata" / f"{name}.yaml", reference)
        expected = [f"model_{n:03d}.hdf5" for n in range(reference.first, reference.last + 1)]
        for wanted in [MASTER, *expected]:
            if not (output / wanted).is_file():
                result.failures.append(f"{output / wanted} is missing")
                continue
            with result.step(str(output / wanted)):
                _check_hdf5(result, output / wanted, reference, wanted == MASTER)
        for other in files:
            if other.endswith(".hdf5") and other not in {MASTER, *expected}:
                result.failures.append(
                    f"{files[other]} is not an output of tree files {reference.first} to "
                    f"{reference.last}"
                )
    return result


# ---------------------------------------------------------------------------------------------
# last_rung_is_shipped
# ---------------------------------------------------------------------------------------------

# The keys, by section, that a rung's run file sets for itself.
RUNG_OWN_KEYS = {
    "input": ("first_file", "last_file"),
    "output": ("output_directory", "snapshot_list"),
}


def _without_own_keys(document: dict[str, Any], section: str) -> Any:
    """Return a section of a run file less the keys a rung sets for itself.

    An absent ``input`` is an empty one, since a run file needs none to read a whole box.
    """
    if section not in document:
        return {} if section == "input" else ABSENT
    own = RUNG_OWN_KEYS[section]
    return {key: value for key, value in document[section].items() if key not in own}


def last_rung_is_shipped(package: str, box: str, root: Path = DEFAULT_ROOT) -> Verdict:
    """Decide whether a package's last rung is the run file the package ships, its own keys aside.

    The tree-file range, the output directory and the output snapshots are a rung's own. All else
    is compared. The order of the top-level keys and of the keys directly under ``modules``
    (``pre_timestep``, ``phases``, ``post_timestep``, ``parameters``) does not count; the order of
    everything below them, the phases inside ``modules.phases`` included, does.

    Args:
        package: A package of the ladder.
        box: A box of the ladder.
        root: The repository root.
    """
    result = Verdict("last_rung_is_shipped", {"package": package, "box": box})
    with result.step("the last rung"):
        name = _load_package(root, package, box)["rungs"][-1]["name"]
        documents = []
        for path in (_runfile_path(root, box, name), _shipped_path(root, package, box)):
            with result.step(str(path)):
                document = _load_yaml(path)
                _mapping(document.get("modules"), f"{path}: modules")
                for section in RUNG_OWN_KEYS:
                    if section in document:
                        _mapping(document[section], f"{path}: {section}")
                documents.append(document)
        if len(documents) < 2:
            return result
        rung, shipped = documents
        pairs = [
            ((key,), rung.get(key, ABSENT), shipped.get(key, ABSENT))
            for key in dict.fromkeys([*TIMESTEP_KEYS, *rung, *shipped])
            if key != "modules" and key not in RUNG_OWN_KEYS
        ]
        pairs += [
            ((section,), _without_own_keys(rung, section), _without_own_keys(shipped, section))
            for section in RUNG_OWN_KEYS
        ]
        # Section by section, so that the order of the phases, the modules and the parameters
        # counts and that of the sections themselves does not.
        modules_a, modules_b = rung["modules"], shipped["modules"]
        pairs += [
            (("modules", key), modules_a.get(key, ABSENT), modules_b.get(key, ABSENT))
            for key in dict.fromkeys([*modules_a, *modules_b])
        ]
        for where, value_a, value_b in pairs:
            for what, path, a, b in _data_differences(value_a, value_b, where):
                result.failures.append(
                    f"{what} of {_dotted(path)} is {_show(a)} in {name}, and {_show(b)} in the "
                    f"shipped run file"
                )
    return result


# ---------------------------------------------------------------------------------------------
# one_group_apart
# ---------------------------------------------------------------------------------------------


def _insert_keys(
    mapping: dict[str, Any], added: dict[str, Any], order: Sequence[str]
) -> dict[str, Any]:
    """Return `mapping` with `added` keys placed among its own as `order` has them."""
    keys = list(mapping)
    for key in added:
        _insert_one(keys, key, order)
    return {key: added[key] if key in added else mapping[key] for key in keys}


def _insert_one(items: list[Any], item: Any, order: Sequence[Any]) -> None:
    """Put an item before the first one that `order` has after it, else at the end."""
    if item in items:
        return
    rank = order.index(item)
    later = [i for i, other in enumerate(items) if other in order and order.index(other) > rank]
    items.insert(later[0] if later else len(items), item)


def _rung_entries(rung: dict[str, Any], shipped: dict[str, list[Any]]) -> list[tuple[str, Any]]:
    """Find a rung's module entries in the shipped pipeline, as (phase, ``{module: mode}``)."""
    found = []
    for spec in rung.get("entries") or []:
        spec = _mapping(spec, f"{rung['name']}: an entry")
        matches = [
            entry
            for entry in shipped.get(spec.get("phase"), [])
            for module, mode in entry.items()
            if module == spec.get("module") and spec.get("mode", mode) == mode
        ]
        if len(matches) != 1:
            raise CheckError(
                f"the ladder's entry {spec} of {rung['name']} is {len(matches)} entries of the "
                "shipped run file, not one"
            )
        found.append((spec["phase"], matches[0]))
    return found


def _timestep_block(rung: dict[str, Any], shipped: dict[str, Any]) -> tuple[set[str], dict]:
    """Return the time-step keys a rung's own block touches, and the rung's time-step keys."""
    block = _mapping(rung.get("timestep") or {}, f"{rung['name']}: timestep")
    changed = _mapping(block.get("set") or {}, f"{rung['name']}: timestep.set")
    omitted = block.get("omit") or []
    touched = {*changed, *omitted}
    if set(block) - {"set", "omit"} or not touched <= set(TIMESTEP_KEYS) & set(shipped):
        raise CheckError(f"the ladder's timestep block of {rung['name']} is not understood")
    keys = {key: shipped[key] for key in TIMESTEP_KEYS if key in shipped and key not in omitted}
    return touched, {**keys, **changed}


def _expected_later(
    result: Verdict,
    document: dict[str, Any],
    spec: dict[str, Any],
    earlier: dict[str, Any],
    later: dict[str, Any],
    shipped: dict[str, Any],
) -> dict[str, Any]:
    """Apply to the earlier rung's run file the change the ladder makes between two rungs.

    A change that the earlier run file does not leave room for (an entry it already holds, a
    switch not at its classic value) is a failure in itself, since the two files then do not
    differ by it.
    """
    name = earlier["name"]
    document = copy.deepcopy(document)
    modules = _mapping(document.get("modules"), f"{name}: modules")
    shipped_modules = _mapping(shipped.get("modules"), "the shipped run file: modules")
    shipped_phases = dict(_phases(shipped_modules, "the shipped run file"))
    unknown = set(later) - {"name", "entries", "parameters", "restore", "timestep"}
    if unknown:
        raise CheckError(f"the ladder's keys {sorted(unknown)} of {later['name']} are not known")

    for phase, entry in _rung_entries(later, shipped_phases):
        fixed = phase in PHASES_BEFORE + PHASES_AFTER
        section = modules if fixed else dict(modules.get("phases") or {})
        entries = list(section.get(phase) or [])
        if entry in entries:
            result.failures.append(
                f"{name} already holds {phase} {entry}, which {later['name']} adds"
            )
        _insert_one(entries, entry, shipped_phases[phase])
        if fixed:
            modules[phase] = entries
        else:
            modules["phases"] = _insert_keys(section, {phase: entries}, list(shipped_phases))

    shipped_parameters = shipped_modules.get("parameters") or {}
    parameters = _mapping(modules.get("parameters") or {}, f"{name}: modules.parameters")
    classic = spec.get("classic_switches") or {}
    for key in [*(later.get("parameters") or []), *(later.get("restore") or [])]:
        if key not in shipped_parameters:
            raise CheckError(f"the ladder's parameter {key} of {later['name']} is not shipped")
        restored = key in (later.get("restore") or [])
        if restored and key not in classic:
            raise CheckError(f"the ladder gives switch {key} of {later['name']} no classic value")
        before = classic[key] if restored else ABSENT
        held = parameters.get(key, ABSENT)
        if not _same_value(held, before):
            result.failures.append(
                f"{name} has parameter {key} {_show(held)}, and the ladder has {_show(before)} "
                f"until {later['name']}"
            )
        parameters = _insert_keys(
            parameters, {key: shipped_parameters[key]}, list(shipped_parameters)
        )
        modules["parameters"] = parameters

    touched_before, keys_before = _timestep_block(earlier, shipped)
    touched_after, keys_after = _timestep_block(later, shipped)
    for key in TIMESTEP_KEYS:
        if key not in touched_before | touched_after:
            continue
        held, before = document.get(key, ABSENT), keys_before.get(key, ABSENT)
        if not _same_value(held, before):
            result.failures.append(
                f"{name} has {key} {_show(held)}, and the ladder gives it {_show(before)}"
            )
        if key in keys_after:
            document = _insert_keys(document, {key: keys_after[key]}, list(shipped))
        else:
            document.pop(key, None)
    return document


def _without_output_directory(document: dict[str, Any]) -> dict[str, Any]:
    """Return a run file with its output directory blanked, its place kept."""
    document = copy.deepcopy(document)
    output = document.get("output")
    if isinstance(output, dict) and "output_directory" in output:
        output["output_directory"] = "(set aside)"
    return document


def one_group_apart(package: str, box: str, root: Path = DEFAULT_ROOT) -> Verdict:
    """Decide whether each rung differs from the one before by what the ladder says, and no more.

    A rung that the ladder's change leaves as the one before it was (an empty group, a restored
    switch whose classic value is the shipped one) fails too, since it adds nothing.

    Args:
        package: A package of the ladder.
        box: A box of the ladder.
        root: The repository root.
    """
    result = Verdict("one_group_apart", {"package": package, "box": box})
    with result.step("the ladder"):
        spec = _load_package(root, package, box)
        rungs = spec["rungs"]
        if len(rungs) < 2:
            raise CheckError(f"the ladder has no two rungs of {package} to compare")
        shipped = None
        with result.step("the shipped run file"):
            shipped = _load_yaml(_shipped_path(root, package, box))
        documents: dict[str, dict[str, Any]] = {}
        for rung in rungs:
            path = _runfile_path(root, box, rung["name"])
            with result.step(str(path)):
                documents[rung["name"]] = _load_yaml(path)
        if shipped is None:
            return result
        for earlier, later in zip(rungs, rungs[1:], strict=False):
            names = earlier["name"], later["name"]
            if not all(name in documents for name in names):
                continue  # the absent one is already an error
            with result.step(f"{names[0]} and {names[1]}"):
                failed_before = len(result.failures)
                expected = _expected_later(
                    result, documents[names[0]], spec, earlier, later, shipped
                )
                unchanged = not any(
                    _data_differences(
                        _without_output_directory(documents[names[0]]),
                        _without_output_directory(expected),
                    )
                )
                if unchanged and len(result.failures) == failed_before:
                    result.failures.append(
                        f"{names[1]} adds nothing to {names[0]}: the ladder's change between them "
                        f"leaves {names[0]}'s run file as it is"
                    )
                for what, path, a, b in _data_differences(
                    _without_output_directory(documents[names[1]]),
                    _without_output_directory(expected),
                ):
                    result.failures.append(
                        f"{what} of {_dotted(path) or 'the file'} is {_show(a)} in {names[1]}, and "
                        f"{names[0]} with the ladder's change has {_show(b)}"
                    )
    return result


# ---------------------------------------------------------------------------------------------
# join_control
# ---------------------------------------------------------------------------------------------

# The fields of the ladder's ``join_control``, and the rules by which it sets a parameter from the
# shipped value of its package for the box: ``shipped`` takes the value itself,
# ``shipped_times_hubble_h`` the value times the box's ``simulation.cosmology.hubble_h``.
JOIN_CONTROL_FIELDS = ("name", "rung", "package", "parameters")
JOIN_CONTROL_RULES = ("shipped", "shipped_times_hubble_h")

# Where a run file of the ladder writes its run's output, before the box and the run's name.
RUNS_DIRECTORY = "experiments/lab-ladder/work/runs"

# A finite decimal written without an exponent: the form a value the join control reads must have.
PLAIN_DECIMAL = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)")

# A finite decimal in ASCII digits, with or without an exponent: the form a value must have to be
# compared as a number in the differences.
FINITE_DECIMAL = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")


class _PlainText(str):
    """A plain (unquoted) scalar as the text it is written as, whatever YAML would read it as."""


def _scalar_texts(node: yaml.Node, path: Path) -> Any:
    """Convert a composed YAML node to ordered data whose every scalar is its written text.

    A scalar's tag, implicit or explicit (``!!int``, ``!!bool``, ``!!null``, ...), is ignored by
    this comparison: a plain scalar is a `_PlainText`, a quoted one a `str`. A key given
    twice in one mapping, or a key that is not a scalar, is refused.
    """
    if isinstance(node, yaml.ScalarNode):
        return _PlainText(node.value) if node.style is None else str(node.value)
    if isinstance(node, yaml.SequenceNode):
        return [_scalar_texts(item, path) for item in node.value]
    mapping: dict[str, Any] = {}
    for key_node, value_node in node.value:
        line = key_node.start_mark.line + 1
        if not isinstance(key_node, yaml.ScalarNode):
            raise CheckError(f"{path} line {line}: a key is not a scalar")
        key = _scalar_texts(key_node, path)
        if key in mapping:
            raise CheckError(f"{path} line {line}: key {str(key)!r} is given twice")
        mapping[key] = _scalar_texts(value_node, path)
    return mapping


def _parse_texts(data: bytes, path: Path) -> dict[str, Any]:
    """Parse a YAML document that is a mapping, keeping every scalar as its written text."""
    try:
        node = yaml.compose(data, Loader=yaml.SafeLoader)  # composed only: nothing is constructed
    except (yaml.YAMLError, ValueError, TypeError) as err:
        raise CheckError(f"{path} is not readable YAML: {' '.join(str(err).split())}") from err
    return _mapping(None if node is None else _scalar_texts(node, path), str(path))


@dataclass
class _JoinControl:
    """The ladder's ``join_control`` for one box, and the package of the join rung."""

    name: str
    rung: str
    package: str
    rules: dict[str, str]
    join_package: str


def _join_control_rules(spec: dict[str, Any], where: str) -> dict[str, str]:
    """Check the fields of a ``join_control`` mapping; return its rule for each parameter."""
    unknown = sorted(str(key) for key in set(spec) - set(JOIN_CONTROL_FIELDS))
    if unknown:
        raise CheckError(f"{where} has the unknown field(s) {unknown}")
    for key in JOIN_CONTROL_FIELDS:
        if key not in spec:
            raise CheckError(f"{where}.{key} is missing")
    for key in ("name", "rung", "package"):
        if not isinstance(spec[key], str) or not spec[key]:
            raise CheckError(f"{where}.{key} is not a name")
    rules = _mapping(spec["parameters"], f"{where}.parameters")
    if not rules:
        raise CheckError(f"{where}.parameters is empty")
    for parameter, rule in rules.items():
        if not isinstance(parameter, str):
            raise CheckError(f"{where}.parameters: the key {parameter!r} is not a parameter's name")
        if rule not in JOIN_CONTROL_RULES:
            raise CheckError(
                f"{where}.parameters.{parameter}: the rule {rule!r} is not one of "
                f"{', '.join(JOIN_CONTROL_RULES)}"
            )
    return rules


def _two_package_rung_names(ladder: dict[str, Any], path: Path, where: str) -> dict[str, list]:
    """Return the rung names of each of the ladder's two packages, in ladder order."""
    packages = _mapping(ladder.get("packages"), f"{path}: packages")
    if len(packages) != 2:
        raise CheckError(f"{where} needs a ladder of two packages, and it has {len(packages)}")
    names = {}
    for package in packages:
        rungs = _mapping(packages[package], f"{path}: packages.{package}").get("rungs")
        if not isinstance(rungs, list) or not rungs:
            raise CheckError(f"{path}: packages.{package}.rungs is not a list of rungs")
        names[package] = [
            _mapping(rung, f"{path}: a rung of {package}").get("name") for rung in rungs
        ]
    return names


def _load_join_control(root: Path, box: str) -> _JoinControl:
    """Read and check the ladder's ``join_control``: present, of its shape, and of this ladder.

    ``rung`` must be the join rung, the first rung of the second of the ladder's two packages, and
    ``package`` the first package; the name begins with the second package's name and a hyphen,
    and is neither a shipped control's (``shipped-``) nor a rung's.
    """
    path = _ladder_path(root)
    ladder = _load_yaml(path)
    if box not in _mapping(ladder.get("boxes"), f"{path}: boxes"):
        raise CheckError(f"{path} has no box {box!r}")
    if "join_control" not in ladder:
        raise CheckError(f"{path} has no join_control")
    where = f"{path}: join_control"
    spec = _mapping(ladder["join_control"], where)
    rules = _join_control_rules(spec, where)
    names = _two_package_rung_names(ladder, path, where)
    first, second = names
    name = spec["name"]
    if name.startswith("shipped-") or not name.startswith(f"{second}-"):
        raise CheckError(f"{where}.name {name!r} does not begin with {second}-, or is a control's")
    if any(name in listed for listed in names.values()):
        raise CheckError(f"{where}.name {name!r} is the name of a rung")
    if spec["rung"] != names[second][0]:
        raise CheckError(f"{where}.rung {spec['rung']!r} is not the join rung, {names[second][0]}")
    if spec["package"] != first:
        raise CheckError(f"{where}.package {spec['package']!r} is not the first package, {first}")
    return _JoinControl(name, spec["rung"], first, dict(rules), second)


def _plain_decimal(value: Any) -> decimal.Decimal | None:
    """Read a plain scalar as a decimal, as the generator does; None unless it is written as a
    finite decimal without an exponent."""
    if isinstance(value, _PlainText) and PLAIN_DECIMAL.fullmatch(value):
        return decimal.Decimal(value)
    return None


def _finite_decimal(value: Any) -> decimal.Decimal | None:
    """Read a plain scalar as a decimal in ASCII digits, with or without an exponent (``5.84e-2``,
    ``584e-4``); else None, so ``1_000`` and full-width digits are no number."""
    if isinstance(value, _PlainText) and FINITE_DECIMAL.fullmatch(value):
        return decimal.Decimal(value)
    return None


def _exact_product(a: decimal.Decimal, b: decimal.Decimal) -> decimal.Decimal:
    """Multiply two decimals with every digit of the product kept."""
    digits = len(a.as_tuple().digits) + len(b.as_tuple().digits)
    return decimal.Context(prec=digits + 1, traps=[decimal.Inexact, decimal.Rounded]).multiply(a, b)


def _decimal_text(value: decimal.Decimal) -> str:
    """Write a decimal as the generator writes a product: every digit, no exponent, no redundant
    fractional zeros and at least one digit after the point (``0.0584``, ``1.0``, ``300.0``)."""
    text = format(value, "f")
    text = text.rstrip("0").rstrip(".") if "." in text else text
    return f"{text}.0" if "." not in text else text


def _side(value: Any, other: Any) -> str:
    """Write one side of a difference, marking a quoted scalar whose text the other side shares."""
    quoted = isinstance(value, str) and not isinstance(value, _PlainText)
    if quoted and isinstance(other, _PlainText) and other == value:
        return f"{value!r} (quoted)"
    return _show(value)


def _not_plain_decimal(value: Any) -> tuple[str, str]:
    """Write a value the rules read as a plain decimal, and say why it is not one.

    Returns:
        The value's text, and the reason it is not a plain decimal, which is empty when it is one.
    """
    if _plain_decimal(value) is not None:
        return str(value), ""
    if isinstance(value, _PlainText):
        return repr(str(value)), ", which is not a number written as a plain decimal"
    if isinstance(value, str):
        return repr(value), ", which is quoted and not a number written as a plain decimal"
    return _show(value), ", which is not a number written as a plain decimal"


def _box_hubble_h(root: Path, box: str) -> decimal.Decimal:
    """Read a box's ``simulation.cosmology.hubble_h``, which must be a positive plain decimal."""
    path = root / "simulations" / box / SIMULATION_INFO
    value: Any = _parse_texts(_read_input(path), path)
    for key in ("simulation", "cosmology", "hubble_h"):
        value = value.get(key, ABSENT) if isinstance(value, dict) else ABSENT
    hubble_h = _plain_decimal(value)
    if hubble_h is None or hubble_h <= 0:
        raise CheckError(
            f"{path}: simulation.cosmology.hubble_h is {_show(value)}, not a positive decimal "
            "written without an exponent"
        )
    return hubble_h


def _set_aside(a: Any, b: Any, keys: Sequence[tuple[str, ...]]) -> tuple[Any, Any]:
    """Return two run files with the keys at each path set aside on both.

    A key both hold keeps its place with a blank value, so that the order of the keys around it is
    still compared; a key one alone holds is taken out of both.
    """
    a, b = copy.deepcopy(a), copy.deepcopy(b)
    for path in keys:
        *sections, key = path
        holders = [a, b]
        for section in sections:
            holders = [h.get(section) if isinstance(h, dict) else None for h in holders]
        if all(isinstance(holder, dict) and key in holder for holder in holders):
            for holder in holders:
                holder[key] = "(set aside)"
        else:
            for holder in holders:
                if isinstance(holder, dict):
                    holder.pop(key, None)
    return a, b


def _refuse_hubble_overrides(path: Path, document: dict[str, Any], box: str) -> None:
    """Refuse a run file that sets ``hubble_h``, or a simulation config that could set it.

    Raises:
        CheckError: ``simulation.cosmology.hubble_h`` or ``simulation.config`` is set.
    """
    simulation = document.get("simulation")
    if not isinstance(simulation, dict):
        return
    cosmology = simulation.get("cosmology")
    if isinstance(cosmology, dict) and "hubble_h" in cosmology:
        raise CheckError(
            f"{path}: simulation.cosmology.hubble_h is set, and the join control's "
            f"product reads hubble_h from simulations/{box}/{SIMULATION_INFO} alone"
        )
    if "config" in simulation:
        raise CheckError(
            f"{path}: simulation.config is set, so Mimic would load the simulation "
            "defaults, cosmology included, from that file, and the join control's "
            f"product reads hubble_h from simulations/{box}/{SIMULATION_INFO} alone"
        )


def _read_join_inputs(
    result: Verdict, paths: dict[str, Path], box: str
) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    """Read the three run files; return the documents and the ``modules.parameters`` of each.

    A file that cannot be read or checked is an error of ``result``. It is left out of the
    documents; its ``modules.parameters`` is kept when they were read before the check that failed
    (a bad ``output`` section, for instance).
    """
    documents: dict[str, dict[str, Any]] = {}
    parameters: dict[str, dict[str, Any]] = {}
    for key, path in paths.items():
        with result.step(str(path)):
            document = _parse_texts(_read_input(path), path)
            _refuse_hubble_overrides(path, document, box)
            modules = _mapping(document.get("modules"), f"{path}: modules")
            parameters[key] = _mapping(modules.get("parameters"), f"{path}: modules.parameters")
            if key != "shipped":
                _mapping(document.get("output"), f"{path}: output")
            documents[key] = document
    return documents, parameters


def _expected_values(
    result: Verdict,
    spec: _JoinControl,
    paths: dict[str, Path],
    parameters: dict[str, dict[str, Any]],
    hubble_h: decimal.Decimal | None,
) -> dict[str, tuple[decimal.Decimal, str]]:
    """Return each parameter's value by its rule, and the text it is written as.

    A parameter that the join rung or the shipped run file lacks is an error of ``result``, as is a
    shipped value that is not a plain decimal. The entry is missing only when the shipped run file
    gives no usable value (it lacks the parameter or its value is not a plain decimal) or, for a
    product rule, when ``hubble_h`` is unknown; a join rung that lacks the parameter still gets
    its entry from a valid shipped value.
    """
    expected: dict[str, tuple[decimal.Decimal, str]] = {}
    for parameter, rule in spec.rules.items():
        for key in ("join", "shipped"):
            if key in parameters and parameter not in parameters[key]:
                result.errors.append(
                    f"{paths[key]} has no parameter {parameter}, which join_control sets"
                )
        if "shipped" not in parameters or parameter not in parameters["shipped"]:
            continue
        shipped = _plain_decimal(parameters["shipped"][parameter])
        if shipped is None:
            result.errors.append(
                f"{paths['shipped']}: parameter {parameter} is "
                f"{_show(parameters['shipped'][parameter])}, not a decimal written without an "
                "exponent"
            )
        elif rule == "shipped":
            expected[parameter] = shipped, str(parameters["shipped"][parameter])
        elif hubble_h is not None:
            product = _exact_product(shipped, hubble_h)
            expected[parameter] = product, _decimal_text(product)
    return expected


def _structural_failures(
    result: Verdict,
    spec: _JoinControl,
    box: str,
    control: dict[str, Any],
    join: dict[str, Any],
) -> None:
    """Add a failure for each way the control differs from the join rung beyond its parameters.

    The run files must agree in every key but the output directory and the parameters; the output
    directory must be the control's own, and its model and simulation names the join rung's
    package and the box.
    """
    own = [("output", "output_directory"), *(("modules", "parameters", p) for p in spec.rules)]
    for what, path, a, b in _data_differences(*_set_aside(control, join, own)):
        result.failures.append(
            f"{what} of {_dotted(path) or 'the file'} is {_side(a, b)} in the join control's "
            f"run file, and {_side(b, a)} in {spec.rung}'s"
        )

    directory = f"{RUNS_DIRECTORY}/{box}/{spec.name}/output"
    held = control["output"].get("output_directory", ABSENT)
    if not (isinstance(held, str) and held == directory):
        result.failures.append(
            f"output.output_directory is {_show(held)} in the join control's run file, and its own "
            f"is {directory}"
        )
    for section, wanted, why in (
        ("model", spec.join_package, f"the package of the join rung {spec.rung}"),
        ("simulation", box, "the box"),
    ):
        value = control.get(section)
        held = value.get("name", ABSENT) if isinstance(value, dict) else ABSENT
        if not (isinstance(held, str) and held == wanted):
            result.failures.append(
                f"{section}.name is {_show(held)} in the join control's run file, and {why} is "
                f"{wanted}"
            )


def _parameter_verdicts(
    result: Verdict,
    spec: _JoinControl,
    shipped_path: Path,
    parameters: dict[str, dict[str, Any]],
    expected: dict[str, tuple[decimal.Decimal, str]],
    hubble_h: decimal.Decimal | None,
) -> None:
    """Add a failure for each parameter the control sets other than by its rule, and a difference
    for each whose value is not the join rung's."""
    for parameter, rule in spec.rules.items():
        if parameter not in parameters["control"]:
            result.failures.append(
                f"the join control's run file has no parameter {parameter}, which join_control "
                f"sets by the rule {rule}"
            )
            continue
        text, joined = parameters["control"][parameter], parameters["join"][parameter]
        wanted, wanted_text = expected[parameter]
        if _plain_decimal(text) != wanted:
            shown, why = _not_plain_decimal(text)
            source = shipped_path.name
            if rule == "shipped_times_hubble_h":
                source += f" and hubble_h {hubble_h}"
            result.failures.append(
                f"parameter {parameter} is {shown} in the join control's run file{why}, and the "
                f"rule {rule} gives {wanted_text} from {source}"
            )
        if _finite_decimal(text) is None or _finite_decimal(text) != _finite_decimal(joined):
            result.differences.append(
                {"parameter": parameter, "join": str(joined), "join_control": str(text)}
            )


def join_control(box: str, root: Path = DEFAULT_ROOT) -> Verdict:
    """Decide whether the join control's run file is the join rung's with the ladder's changes.

    The ladder's ``join_control`` names the control, the join rung it is made from, the package
    whose shipped run file for the box gives the values, and a rule for each parameter it sets.
    The control's run file must equal the join rung's in every key but its output directory and
    those parameters, each scalar as it is written (``012`` is not ``10``, ``on`` is not
    ``true``). Its output directory must be its own, under the box and the control's name in
    ``experiments/lab-ladder/work/runs``. Each parameter must equal, as a decimal, the shipped
    value (rule ``shipped``) or the exact product of the shipped value and the box's ``hubble_h``
    (rule ``shipped_times_hubble_h``), a value being read as a decimal only when written as one
    without an exponent, as the generator reads it. Its ``model.name`` and ``simulation.name``
    must be the join rung's package and the box. The differences list each named parameter whose
    value is not the join rung's as a decimal in any finite form, with both values as written.
    The product reads ``hubble_h`` from the box's simulation_info.yaml alone, so any of the three
    run files read that sets ``simulation.cosmology.hubble_h``, which Mimic would run with
    instead, or ``simulation.config``, from which Mimic would load the simulation defaults, is an
    error.

    Args:
        box: A box of the ladder.
        root: The repository root.
    """
    result = Verdict("join_control", {"box": box})
    spec = None
    with result.step("the ladder's join_control"):
        spec = _load_join_control(root, box)
    if spec is None:
        return result

    paths = {
        "control": _runfile_path(root, box, spec.name),
        "join": _runfile_path(root, box, spec.rung),
        "shipped": _shipped_path(root, spec.package, box),
    }
    documents, parameters = _read_join_inputs(result, paths, box)
    hubble_h = None
    if "shipped_times_hubble_h" in spec.rules.values():
        with result.step("the box's hubble_h"):
            hubble_h = _box_hubble_h(root, box)
    expected = _expected_values(result, spec, paths, parameters, hubble_h)
    if result.errors or len(documents) < len(paths):
        return result

    _structural_failures(result, spec, box, documents["control"], documents["join"])
    _parameter_verdicts(result, spec, paths["shipped"], parameters, expected, hubble_h)
    return result


# ---------------------------------------------------------------------------------------------
# no_stellar_mass
# ---------------------------------------------------------------------------------------------


def _check_stellar_masses(result: Verdict, path: Path, block_rows: int) -> int:
    """Check the stellar masses of one per-file output; return how many galaxies it holds."""
    galaxies = 0
    with _open_hdf5(path) as handle:
        for snapshot in (name for name in handle if name.startswith("Snap")):
            where = f"{path}: {snapshot}/Galaxies"
            dataset = handle.get(f"{snapshot}/Galaxies")
            if not isinstance(dataset, h5py.Dataset) or len(dataset.shape or ()) != 1:
                result.errors.append(f"{where} is absent or not a table")
                continue
            fields = dataset.dtype.fields or {}
            if "StellarMass" not in fields or fields["StellarMass"][0].kind not in "fiu":
                result.errors.append(f"{where} has no StellarMass field of one number")
                continue
            wrong, first = 0, ""
            for start in range(0, dataset.shape[0], block_rows):
                stop = min(start + block_rows, dataset.shape[0])
                masses = _read_rows(dataset, start, stop, "StellarMass")
                rows = np.flatnonzero(~(masses == 0))  # a NaN equals nothing, so it is found
                if rows.size and not wrong:
                    first = f"row {start + rows[0]} has {_text(masses[rows[0]])}"
                wrong += rows.size
            if wrong:
                result.failures.append(f"{where}: {wrong} StellarMass not exactly 0; {first}")
            galaxies += dataset.shape[0]
    return galaxies


def no_stellar_mass(run_dir: Path, block_rows: int = BLOCK_ROWS) -> Verdict:
    """Decide whether a run made no stars: every stellar mass it wrote is exactly 0.

    The per-file outputs are read. The master says only which of them there should be, by the
    tree-file range it records, so that a lost one is not passed over.

    Args:
        run_dir: The run's directory.
        block_rows: The most galaxies to read at once.
    """
    result = Verdict("no_stellar_mass", {"run_dir": str(run_dir)})
    output = run_dir / "output"
    with result.step(str(output)):
        _require_directory(output)
        present = {path.name for path in output.iterdir() if PER_FILE.fullmatch(path.name)}
        with result.step(str(output / MASTER)):
            if not (output / MASTER).is_file():
                result.failures.append(f"{output / MASTER} is missing")
            else:
                recorded = _recorded_range(output / MASTER)
                if recorded is None:
                    raise CheckError(
                        f"{output / MASTER} does not record a tree-file range, "
                        "0 <= FirstFile <= LastFile"
                    )
                for number in range(recorded[0], recorded[1] + 1):
                    if f"model_{number:03d}.hdf5" not in present:
                        result.failures.append(f"{output}/model_{number:03d}.hdf5 is missing")
        galaxies = 0
        for name in sorted(present):
            with result.step(str(output / name)):
                galaxies += _check_stellar_masses(result, output / name, block_rows)
        if galaxies == 0 and not result.errors:
            result.errors.append(f"{output} holds no galaxy, so there is nothing to check")
    return result


def _recorded_range(master: Path) -> tuple[int, int] | None:
    """Read the tree-file range a master file records; None when it records no such range."""
    with _open_hdf5(master) as handle:
        properties = handle.get("RunProperties")
        if properties is None:
            return None
        first, last = (_scalar_attribute(properties.attrs, n) for n in ("FirstFile", "LastFile"))
    if not _is_int(first) or not _is_int(last) or not 0 <= first <= last:
        return None
    return first, last


# ---------------------------------------------------------------------------------------------
# same_content: what differs
# ---------------------------------------------------------------------------------------------


@dataclass
class _Difference:
    """One object or field that differs between two outputs.

    Attributes:
        file: The file, relative to the output directory.
        where: The HDF5 object or the document's field; empty for the file as a whole.
        what: What of it differs.
        a: The first output's value, or `ABSENT`.
        b: The second's.
        key: For a document, the field's path; for an HDF5 attribute, the object and its name.
        shown: Text for the two values, where the values themselves do not read well.
        extra: More about the difference, for the report.
    """

    file: str
    where: str
    what: str
    a: Any
    b: Any
    key: tuple[Any, ...] = ()
    shown: tuple[str, str] | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    def texts(self) -> tuple[str, str]:
        """Return the two values as text."""
        return self.shown or (_show(self.a), _show(self.b))


def _told_apart(text_a: str, text_b: str, bytes_a: bytes, bytes_b: bytes) -> tuple[str, str]:
    """Return two texts, each with its bytes added when the two read alike."""
    if text_a == text_b:
        return f"{text_a} (bytes {bytes_a.hex()})", f"{text_b} (bytes {bytes_b.hex()})"
    return text_a, text_b


def _element_texts(raw_a: np.ndarray, raw_b: np.ndarray, dtype: np.dtype) -> tuple[str, str]:
    """Write two stored elements as text, with their bytes when the text does not tell them apart.

    That is so for two NaN of different bits, for instance.
    """
    bytes_a, bytes_b = raw_a.tobytes(), raw_b.tobytes()
    text_a, text_b = (_text(np.frombuffer(item, dtype=dtype)[0]) for item in (bytes_a, bytes_b))
    return _told_apart(text_a, text_b, bytes_a, bytes_b)


@dataclass
class _FieldTally:
    """Where a dataset's values first differ in one field, and in how many rows they do."""

    label: str
    row: int
    texts: tuple[str, str]
    rows: int = 0


def _data_tallies(a: h5py.Dataset, b: h5py.Dataset, block_rows: int) -> list[_FieldTally]:
    """Compare the stored bytes of two datasets of one type and shape, a block at a time."""
    size = a.id.get_type().get_size()
    dtype = a.dtype if a.dtype.itemsize == size else np.dtype((np.void, size))
    # (label, the bytes of an element it covers, its type); last, the bytes of no field.
    parts: list[tuple[str, np.ndarray, np.dtype]] = []
    if dtype.names:
        padding = np.ones(size, dtype=bool)
        for name in dtype.names:
            kind, offset = dtype.fields[name][:2]
            parts.append((name, np.arange(offset, offset + kind.itemsize), kind.base))
            padding[offset : offset + kind.itemsize] = False
        parts.append(("(padding)", np.flatnonzero(padding), np.dtype("u1")))
    else:
        parts.append(("", np.arange(size), dtype.base))

    tallies: dict[str, _FieldTally] = {}
    rows = a.shape[0] if a.shape else 1
    for start in range(0, rows, block_rows):
        stop = min(start + block_rows, rows)
        if a.shape:
            raw_a, raw_b = _read_rows(a, start, stop), _read_rows(b, start, stop)
        else:
            raw_a, raw_b = (_read_raw(d.id, (), h5py.h5s.ALL, h5py.h5s.ALL) for d in (a, b))
        bytes_a, bytes_b = (raw.reshape(-1).view("u1") for raw in (raw_a, raw_b))
        if np.array_equal(bytes_a, bytes_b):
            continue
        bytes_a, bytes_b = bytes_a.reshape(-1, size), bytes_b.reshape(-1, size)
        elements_per_row = len(bytes_a) // (stop - start)
        for label, columns, kind in parts:
            apart = bytes_a[:, columns] != bytes_b[:, columns]
            elements = np.flatnonzero(apart.any(axis=1))
            if not elements.size:
                continue
            if label not in tallies:
                element = elements[0]
                item = int(np.flatnonzero(apart[element])[0]) // kind.itemsize
                chosen = columns[item * kind.itemsize : (item + 1) * kind.itemsize]
                many = len(columns) > kind.itemsize
                tallies[label] = _FieldTally(
                    label=f"{label}[{item}]" if many else label,
                    row=start + int(element) // elements_per_row,
                    texts=_element_texts(
                        bytes_a[element, chosen], bytes_b[element, chosen], np.dtype(kind)
                    ),
                )
            tallies[label].rows += len(np.unique(elements // elements_per_row))
    return list(tallies.values())


def _refuse_indirect(dtype: np.dtype, where: str) -> None:
    """Refuse a type whose stored bytes are pointers: variable-length data and references."""
    if dtype.hasobject:
        raise CheckError(
            f"{where} holds variable-length data or references, which cannot be compared as "
            "fixed-size byte payloads"
        )


class _Hdf5Comparison:
    """Lists every difference between two HDF5 files, reading their datasets in blocks.

    Differences are added to `found` as they are met, and an object that cannot be compared is
    an error of `result`, so that neither hides what the rest of the file shows.
    """

    def __init__(
        self, result: Verdict, found: list[_Difference], name: str, block_rows: int
    ) -> None:
        self.result = result
        self.found = found
        self.name = name
        self.block_rows = block_rows
        # How many tables of galaxies, ``Galaxies`` datasets of one dimension (a table of no row is
        # one; a null dataspace is not), both files hold and were compared.
        self.galaxy_tables = 0
        # For each file, the address of every object reached and the first path that reached it.
        self.first_paths: tuple[dict[int, str], dict[int, str]] = ({}, {})

    def add(self, where: str, what: str, a: Any, b: Any, **more: Any) -> None:
        """Record one difference."""
        self.found.append(_Difference(self.name, where, what, a, b, **more))

    def compare(self, a: h5py.File, b: h5py.File) -> None:
        """Compare two whole files."""
        for file, first_paths in zip((a, b), self.first_paths, strict=True):
            first_paths[self.address(file["/"])] = "/"
        self.objects(a["/"], b["/"], "/")

    def objects(self, a: Any, b: Any, where: str, above: tuple[Any, ...] = ()) -> None:
        """Compare two objects of one path: their kind, attributes, contents."""
        kinds = tuple(type(item).__name__ for item in (a, b))
        if kinds[0] != kinds[1]:
            self.add(where, "kind of object", *kinds)
            return
        self.attributes(a, b, where)
        if isinstance(a, h5py.Group):
            # A group that holds itself, directly or not, is compared once.
            addresses = self.address(a), self.address(b)
            if addresses not in above:
                self.members(a, b, where, (*above, addresses))
        elif isinstance(a, h5py.Dataset):
            with self.result.step(f"{self.name}: {where}"):
                self.dataset(a, b, where)
        elif not a.id.equal(b.id):
            self.add(where, "dtype", *self.type_texts(a.dtype, b.dtype))

    def members(self, a: h5py.Group, b: h5py.Group, where: str, above: tuple[Any, ...]) -> None:
        """Compare two groups' links, then what their hard links lead to."""
        # Links are compared as links, and only a name that is a hard link in both groups is
        # followed, so an external target may be absent.
        names = set(a), set(b)
        for name in sorted(names[0] | names[1]):
            path = f"{where.rstrip('/')}/{name}"
            links = [
                self.link(group, name, path, first) if name in held else ABSENT
                for group, held, first in zip((a, b), names, self.first_paths, strict=True)
            ]
            if links[0] != links[1]:
                self.add(path, "link", *links, shown=tuple(map(self.link_text, links)))
            if all(link is not ABSENT and link[0] == "hard link" for link in links):
                self.objects(a[name], b[name], path, above)

    @staticmethod
    def address(item: Any) -> int:
        """Return where in its file an object is, which tells two names of it from two objects."""
        return h5py.h5o.get_info(item.id).addr

    def link(
        self, group: h5py.Group, name: str, path: str, first_paths: dict[int, str]
    ) -> tuple[str, ...]:
        """Return a link's kind and target: for a hard link, the first path to the same object."""
        link = group.get(name, getlink=True)
        if isinstance(link, h5py.ExternalLink):
            return "external link", link.path, link.filename
        if isinstance(link, h5py.SoftLink):
            return "soft link", link.path
        return "hard link", first_paths.setdefault(self.address(group[name]), path)

    @staticmethod
    def link_text(link: Any) -> str:
        """Write a link's kind and target so that two links that differ read differently."""
        if link is ABSENT:
            return repr(ABSENT)
        kind, target, *file = link
        return f"{kind} to {target!r}" + "".join(f" of file {name!r}" for name in file)

    @staticmethod
    def type_texts(a: np.dtype, b: np.dtype) -> tuple[str, str]:
        """Write two types that HDF5 holds to be different."""
        if str(a) == str(b):
            note = " (the HDF5 types differ in a property numpy does not show)"
            return f"{a}{note}", f"{b}{note}"
        return str(a), str(b)

    def same_form(self, a: Any, b: Any, where: str, prefix: str) -> bool:
        """Compare the type and shape of two datasets or attributes, given as low-level ids."""
        spaces = [item.get_space() for item in (a, b)]
        shapes = [
            (
                "no dataspace"
                if space.get_simple_extent_type() == h5py.h5s.NULL
                else space.get_simple_extent_dims()
            )
            for space in spaces
        ]
        same_type = a.get_type().equal(b.get_type())
        if not same_type:
            self.add(where, f"{prefix}dtype", *self.type_texts(a.dtype, b.dtype))
        if shapes[0] != shapes[1]:
            self.add(where, f"{prefix}shape", *map(str, shapes))
        return same_type and shapes[0] == shapes[1]

    def dataset(self, a: h5py.Dataset, b: h5py.Dataset, where: str) -> None:
        """Compare two datasets' types, shapes and stored bytes; not how they are chunked."""
        if PurePosixPath(where).name == "Galaxies" and all(len(d.shape or ()) == 1 for d in (a, b)):
            self.galaxy_tables += 1
        for item in (a, b):
            _refuse_indirect(item.dtype, f"{self.name}: {where}")
        if not self.same_form(a.id, b.id, where, "") or a.shape is None:
            return
        for tally in _data_tallies(a, b, self.block_rows):
            self.add(
                f"{where} field {tally.label}" if tally.label else where,
                "data",
                None,
                None,
                shown=tally.texts,
                extra={"first_row": tally.row, "rows": tally.rows},
            )

    def attributes(self, a: Any, b: Any, where: str) -> None:
        """Compare two objects' attributes."""
        for name in sorted({*a.attrs.keys(), *b.attrs.keys()}):
            path = f"{where} attribute {name}"
            with self.result.step(f"{self.name}: {path}"):
                if name in a.attrs and name in b.attrs:
                    self.attribute(a, b, where, name, path)
                else:
                    values = (_scalar_attribute(item.attrs, name) for item in (a, b))
                    self.add(path, "attribute", *values, key=(where, name))

    def attribute(self, a: Any, b: Any, where: str, name: str, path: str) -> None:
        """Compare an attribute two objects have by type, shape and stored bytes."""
        ids = [h5py.h5a.open(item.id, name.encode("utf-8")) for item in (a, b)]
        for item in ids:
            _refuse_indirect(item.dtype, f"{self.name}: {path}")
        if not self.same_form(*ids, path, "attribute "):
            return
        if ids[0].get_space().get_simple_extent_type() == h5py.h5s.NULL:
            return
        raw = [_read_raw(item, item.shape).tobytes() for item in ids]
        if raw[0] == raw[1]:
            return
        values = [_scalar_attribute(item.attrs, name) for item in (a, b)]
        texts = _told_apart(_show(values[0]), _show(values[1]), raw[0], raw[1])
        self.add(path, "attribute", *values, key=(where, name), shown=texts)


def _compare_documents(name: str, a: Any, b: Any) -> list[_Difference]:
    """List every difference between two parsed documents."""
    return [
        _Difference(name, _dotted(path), what, value_a, value_b, key=path)
        for what, path, value_a, value_b in _data_differences(a, b)
    ]


# ---------------------------------------------------------------------------------------------
# same_content: which differences pass
# ---------------------------------------------------------------------------------------------

MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def _matches(pattern: str) -> Callable[[str], bool]:
    """Return a test that a whole text has one form."""
    compiled = re.compile(pattern, re.ASCII)
    return lambda text: compiled.fullmatch(text) is not None


def _is_date(text: str) -> bool:
    """Whether a text is a day as 2026-12-15."""
    if not _matches(r"\d{4}-\d{2}-\d{2}")(text):
        return False
    try:
        dt.date.fromisoformat(text)
    except ValueError:
        return False
    return True


def _is_compiler_date(text: str) -> bool:
    """Whether a text is a day as the C preprocessor's ``__DATE__`` has it, ``Dec  5 2026``."""
    match = re.fullmatch(r"([A-Z][a-z]{2}) ([ \d]\d) (\d{4})", text, re.ASCII)
    if match is None or match[1] not in MONTHS or match[2].startswith("0"):
        return False
    return _is_date(f"{match[3]}-{MONTHS.index(match[1]) + 1:02d}-{int(match[2]):02d}")


def _is_time(text: str) -> bool:
    """Whether a text is a UTC time as 2026-12-15T06:30:51Z."""
    match = re.fullmatch(r"(\S{10})T(\d{2}):(\d{2}):(\d{2})Z", text, re.ASCII)
    return (
        match is not None
        and _is_date(match[1])
        and int(match[2]) < 24
        and int(match[3]) < 60
        and int(match[4]) <= 60  # a leap second
    )


def _is_ref_name(text: str) -> bool:
    """Whether a text can name a git branch or tag (the rules of ``git check-ref-format``)."""
    return (
        _matches(r"[^\x00-\x20\x7f~^:?*\[\\]+")(text)
        and text != "@"
        and not text.startswith(("-", "/"))
        and not text.endswith(("/", "."))
        and not any(bad in text for bad in ("..", "//", "@{"))
        and not any(part.startswith(".") or part.endswith(".lock") for part in text.split("/"))
    )


def _is_describe(text: str) -> bool:
    """Whether a text is what ``git describe`` gives a build.

    That is a release tag, ``v`` and a digit first, with the distance and commit of a later build
    and ``-dirty`` after it where they apply; or, in a checkout without tags, the commit alone.
    A tag with those endings is itself a name that a tag may have, so one rule covers both.
    """
    if _matches(r"[0-9a-f]{7,40}(?:-dirty)?")(text):
        return True
    return _matches(r"v[0-9].*")(text) and _is_ref_name(text)


_is_commit = _matches(r"[0-9a-f]{40}")
_is_md5 = _matches(r"[0-9a-f]{32}")

# What may differ between two builds or runs of one thing, and the form each must have.
VERSION_ATTRIBUTES: dict[str, Callable[[str], bool]] = {
    "version": _is_describe,
    "git_commit": _is_commit,
    "git_branch": _is_ref_name,
    "git_date": _is_date,
    "build_date": _is_date,
}
DOCUMENT_FIELDS: dict[tuple[str, tuple[str, ...]], Callable[[str], bool]] = {
    (VERSION_INFO, ("version",)): _is_describe,
    (VERSION_INFO, ("git_commit",)): _is_commit,
    (VERSION_INFO, ("git_branch",)): _is_ref_name,
    (VERSION_INFO, ("build_date",)): _is_compiler_date,
    (VERSION_INFO, ("run_date",)): _is_time,
    (VERSION_INFO, ("parameters", "parameter_md5_checksum")): _is_md5,
    (OUTPUT_SCHEMA, ("source_md5",)): _is_md5,
}


def _provenance_form(difference: _Difference) -> Callable[[str], bool] | None:
    """Return the form a difference's values must have to pass, None when it may not pass."""
    if difference.what == "value":
        return DOCUMENT_FIELDS.get((difference.file, difference.key))
    if difference.what == "attribute":
        where, name = difference.key
        if where == "/RunProperties/Version":
            return VERSION_ATTRIBUTES.get(name)
        if (difference.file, where, name) == (MASTER, "/RunProperties", "RunEndTime"):
            return _is_time
    return None


@dataclass
class _Control:
    """What a last rung and its shipped control differ in by design.

    Attributes:
        copies: The two run-file copies' names.
        masters: The two master files.
    """

    copies: tuple[str, str]
    masters: tuple[Path, Path]

    def allows(self, difference: _Difference) -> bool:
        """Whether a difference is one of the three that the two run files are meant to have."""
        values = difference.a, difference.b
        if difference.what == "run-file copy's name":
            return True
        if difference.what != "value":
            return False
        if (difference.file, difference.key) == (VERSION_INFO, ("parameters", "file_path")):
            return all(
                isinstance(value, str) and PurePosixPath(value).name == name
                for value, name in zip(values, self.copies, strict=True)
            )
        if difference.file != RUN_FILE_COPY:
            return False
        if difference.key == ("output", "output_directory"):
            return all(isinstance(value, str) and value for value in values)
        if difference.key == ("input",) and ABSENT in values:
            block = values[0] if values[1] is ABSENT else values[1]
            return (
                isinstance(block, dict)
                and set(block) == {"first_file", "last_file"}
                and all(map(_is_int, block.values()))
                and all(
                    master.is_file()
                    and _recorded_range(master) == (block["first_file"], block["last_file"])
                    for master in self.masters
                )
            )
        return False


# The name under which differences between the two run-file copies, which may have two names, are
# reported.
RUN_FILE_COPY = "metadata/(run-file copy)"


def _run_file_copy(files: dict[str, Path], output: Path) -> str:
    """Return the run-file copy among an output's files: the one other YAML file of metadata."""
    names = [
        name
        for name in files
        if PurePosixPath(name).parent == PurePosixPath("metadata")
        and name.endswith(".yaml")
        and PurePosixPath(name).name != SIMULATION_INFO
    ]
    if len(names) != 1:
        raise CheckError(
            f"{output}/metadata holds {len(names)} run-file copies, not one: {sorted(names)}"
        )
    return names[0]


def _compare_file(
    result: Verdict,
    found: list[_Difference],
    name: str,
    paths: tuple[Path, Path],
    block_rows: int,
) -> int:
    """Add the differences between two files of one name to `found`, by what kind of file it is.

    Returns:
        How many tables of galaxies were compared: those of an HDF5 file, none of any other.
    """
    path_a, path_b = paths
    if name.endswith(".hdf5"):
        with _open_hdf5(path_a) as file_a, _open_hdf5(path_b) as file_b:
            comparison = _Hdf5Comparison(result, found, name, block_rows)
            comparison.compare(file_a, file_b)
        return comparison.galaxy_tables
    if name in (VERSION_INFO, OUTPUT_SCHEMA):
        found += _compare_documents(name, _load_json(path_a), _load_json(path_b))
    else:
        offset = _first_byte_apart(path_a, path_b)
        if offset is not None:
            found.append(_byte_difference(name, path_a, path_b, offset))
    return 0


def _read_alone(name: str, path: Path) -> None:
    """Read a file that one output alone holds, since an unreadable one is an error even so."""
    _sha256_file(path)
    if name.endswith(".hdf5"):
        with _open_hdf5(path):
            pass
    elif name in (VERSION_INFO, OUTPUT_SCHEMA):
        _load_json(path)


def _byte_difference(name: str, path_a: Path, path_b: Path, offset: int) -> _Difference:
    """Describe two files that differ from one byte on."""
    texts = []
    for path in (path_a, path_b):
        with path.open("rb") as handle:
            handle.seek(offset)
            byte = handle.read(1)
        value = f"byte {byte.hex()}" if byte else "the end of the file"
        texts.append(f"{value} (SHA-256 {_sha256_file(path)})")
    return _Difference(
        name, "", "bytes", None, None, shown=(texts[0], texts[1]), extra={"first_byte": offset}
    )


def _report(result: Verdict, difference: _Difference, accepted: bool) -> None:
    """Add a difference to the report and, when it does not pass, to the reasons to fail."""
    text_a, text_b = difference.texts()
    entry = {
        "file": difference.file,
        "object": difference.where,
        "what": difference.what,
        "a": text_a,
        "b": text_b,
        **difference.extra,
        "accepted": accepted,
    }
    result.differences.append(entry)
    if not accepted:
        extra = "".join(f", {key} {value}" for key, value in difference.extra.items())
        place = f"{difference.file}: {difference.where}".removesuffix(": ")
        result.failures.append(
            f"{place}: {difference.what} differs: {text_a} against {text_b}{extra}"
        )


def same_content(
    output_a: Path, output_b: Path, control: bool = False, block_rows: int = BLOCK_ROWS
) -> Verdict:
    """Decide whether two runs wrote the same content, whatever build and day wrote it.

    Everything that differs is listed first, and then judged: only provenance of the expected
    form passes and, with `control`, what a last rung's run file and its shipped control's differ
    in by design.

    There is nothing to compare, and the verdict is an error, when no ``Galaxies`` dataset (the
    table of one snapshot's galaxies, which Mimic writes in every per-file output even for none,
    and which has one dimension) was compared: the outputs hold no such dataset at a common file
    and object path. A table of no row is a table, and is compared.

    Args:
        output_a: One run's ``output/`` directory.
        output_b: The other's.
        control: Compare a last rung with its shipped control.
        block_rows: The most rows of a dataset to read at once.
    """
    result = Verdict(
        "same_content",
        {"output_a": str(output_a), "output_b": str(output_b), "control": control},
    )
    listings: list[dict[str, Path]] = []
    copies: list[str] = []
    for output in (output_a, output_b):
        with result.step(str(output)):
            _require_directory(output)
            files, problems = _list_files(output)
            result.errors.extend(problems)
            listings.append(files)
            copies.append(_run_file_copy(files, output))
    if len(listings) < 2:
        return result
    files_a, files_b = listings

    found: list[_Difference] = []
    galaxy_tables = 0
    if len(copies) == 2:
        path_a, path_b = files_a.pop(copies[0]), files_b.pop(copies[1])
        if path_a.name != path_b.name:
            found.append(
                _Difference(RUN_FILE_COPY, "", "run-file copy's name", path_a.name, path_b.name)
            )
        with result.step("the run-file copies"):
            found += _compare_documents(RUN_FILE_COPY, _load_yaml(path_a), _load_yaml(path_b))
        names = path_a.name, path_b.name
    for name in sorted({*files_a, *files_b}):
        if name not in files_a or name not in files_b:
            held = ["present" if name in files else ABSENT for files in (files_a, files_b)]
            found.append(_Difference(name, "", "file", *held))
            path = files_a.get(name) or files_b[name]
            with result.step(str(path)):
                _read_alone(name, path)
            continue
        with result.step(f"{files_a[name]} and {files_b[name]}"):
            galaxy_tables += _compare_file(
                result, found, name, (files_a[name], files_b[name]), block_rows
            )
    if galaxy_tables == 0 and not result.errors:
        result.errors.append(
            f"{output_a} and {output_b} have no Galaxies dataset in common, so there is nothing "
            "to compare"
        )

    allowed = None
    if control and len(copies) == 2:
        allowed = _Control(names, (output_a / MASTER, output_b / MASTER))
    for difference in found:
        form = _provenance_form(difference)
        values = difference.a, difference.b
        accepted = form is not None and all(isinstance(v, str) and form(v) for v in values)
        if not accepted and allowed is not None:
            with result.step(f"{difference.file}: {difference.where}"):
                accepted = allowed.allows(difference)
        _report(result, difference, accepted)
    return result


# ---------------------------------------------------------------------------------------------
# same_bytes
# ---------------------------------------------------------------------------------------------


def same_bytes(tree_a: Path, tree_b: Path, leave_out: Sequence[str] = ()) -> Verdict:
    """Decide whether two directory trees hold the same files, byte for byte.

    Empty directories are ignored. A symbolic link anywhere in either tree, the tree itself
    included, is an error; one in the path that leads to a tree is not. Two
    trees that hold no file to compare between them are an error too.

    Args:
        tree_a: One directory.
        tree_b: The other.
        leave_out: Files not to compare, by path relative to the trees; the result's subject
            lists them.

    Raises:
        Refused: A path to leave out is absolute, is empty or holds ``..``.
    """
    left_out = []
    for text in leave_out:
        path = PurePosixPath(text)
        if path.is_absolute() or ".." in path.parts or not path.parts:
            raise Refused(f"{text!r} to leave out is not a path inside the trees")
        left_out.append(path.as_posix())
    result = Verdict(
        "same_bytes", {"tree_a": str(tree_a), "tree_b": str(tree_b), "leave_out": left_out}
    )
    listings = []
    for tree in (tree_a, tree_b):
        with result.step(str(tree)):
            if tree.is_symlink():
                raise CheckError(f"{tree} is a symbolic link")
            _require_directory(tree)
            files, problems = _list_files(tree, refuse_links=True)
            result.errors.extend(problems)
            listings.append(files)
    if len(listings) < 2:
        return result
    files_a, files_b = listings
    names = sorted({*files_a, *files_b} - set(left_out))
    if not names and not result.errors:
        result.errors.append(f"neither {tree_a} nor {tree_b} holds a file to compare")
    for name in names:
        if name not in files_a or name not in files_b:
            held = ["present" if name in files else ABSENT for files in (files_a, files_b)]
            _report(result, _Difference(name, "", "file", *held), accepted=False)
            path = files_a.get(name) or files_b[name]
            with result.step(str(path)):
                _sha256_file(path)  # an unreadable file is an error, whatever else is wrong
            continue
        with result.step(f"{files_a[name]} and {files_b[name]}"):
            offset = _first_byte_apart(files_a[name], files_b[name])
            if offset is not None:
                difference = _byte_difference(name, files_a[name], files_b[name], offset)
                _report(result, difference, accepted=False)
    return result


# ---------------------------------------------------------------------------------------------
# same_record
# ---------------------------------------------------------------------------------------------

# Every field the driver writes in a run's ``run.json``.
RECORD_FIELDS = (
    "name",
    "box",
    "package",
    "kind",
    "probe",
    "state",
    "reason",
    "run_file",
    "run_file_sha256",
    "executable",
    "executable_sha256",
    "source_commit",
    "command",
    "snapshots_target",
    "started",
    "finished",
    "wall_seconds",
    "hash_seconds",
    "exit_status",
    "peak_memory_gb",
    "concurrent_at_start",
    "concurrent_max",
    "output_file_count",
    "output_bytes",
    "warnings",
)

# What may differ between the records of two runs of one run file: text that says which build ran
# and when, with the form it must have, and measurements, each a number or null. The executable,
# and the first item of the command, which repeats it, may differ too.
RECORD_PROVENANCE: dict[str, Callable[[str], bool]] = {
    "executable_sha256": _matches(r"[0-9a-f]{64}"),
    "source_commit": _is_commit,
    "started": _is_time,
    "finished": _is_time,
}
# The size in bytes is of compressed files, so it moves with the provenance inside them.
RECORD_MEASUREMENTS = (
    "wall_seconds",
    "hash_seconds",
    "peak_memory_gb",
    "concurrent_at_start",
    "concurrent_max",
    "output_bytes",
)
RECORD_MAY_DIFFER = {"executable", "command", *RECORD_PROVENANCE, *RECORD_MEASUREMENTS}


def _is_own_executable(value: Any, record: dict[str, Any]) -> bool:
    """Whether a value is the path of the executable built for a record's package and box."""
    pair = record.get("package"), record.get("box")
    return (
        isinstance(value, str)
        and all(isinstance(part, str) for part in pair)
        and PurePosixPath(value).parts[-3:] == ("builds", "-".join(pair), "mimic")
    )


def _is_measurement(value: Any) -> bool:
    """Whether a value is a number or null; a boolean, a NaN and an infinity are not."""
    return value is None or _is_int(value) or (isinstance(value, float) and math.isfinite(value))


def _is_command(value: Any) -> bool:
    """Whether a value is a list of texts with at least one."""
    return isinstance(value, list) and bool(value) and all(isinstance(v, str) for v in value)


def _record_faults(record: dict[str, Any]) -> dict[str, str]:
    """Say, by field, which values of a run record are not what they must be in any record."""
    faults = {}
    for name, value in record.items():
        if name == "state" and value != "complete":
            faults[name] = "not 'complete'"
        elif name == "executable" and not _is_own_executable(value, record):
            faults[name] = "not the path builds/<package>-<box>/mimic of the record's own pair"
        elif name in RECORD_PROVENANCE:
            if not isinstance(value, str) or not RECORD_PROVENANCE[name](value):
                faults[name] = "not of the form it must have"
        elif name in RECORD_MEASUREMENTS and not _is_measurement(value):
            faults[name] = "not a number or null"
        elif name == "command" and not _is_command(value):
            faults[name] = "not a list of texts with at least one"
        elif name == "command" and value[0] != record.get("executable"):
            faults[name] = "not a command that starts with the record's own executable"
    return faults


def same_record(run_dir_a: Path, run_dir_b: Path) -> Verdict:
    """Decide whether two runs' records say the same, provenance and measurements aside.

    Both must be of complete runs and hold every field of `RECORD_FIELDS`, whose order does not
    count. Each field is one of four kinds, and what may differ must have its form in both
    records, whether or not it differs:

    - Provenance, compared by form: ``executable_sha256`` (64 lowercase hexadecimal digits),
      ``source_commit`` (40 lowercase hexadecimal digits), ``started`` and ``finished`` (a UTC
      time as 2026-12-15T06:30:51Z). The two records may hold any values of that form.
    - The executable: ``executable`` must end in ``builds/<package>-<box>/mimic`` of the record's
      own package and box, and ``command`` a list of texts that starts with the record's own
      ``executable``. Those two may differ between the records; the rest of the command, from its
      second item on, must be equal.
    - Measurements, not compared: ``wall_seconds``, ``hash_seconds``, ``peak_memory_gb``,
      ``concurrent_at_start``, ``concurrent_max`` and ``output_bytes`` (the size of compressed
      files, which moves with the provenance inside them). Each may hold any number or null, in
      either record, and neither a boolean, a NaN nor an infinity is a number.
    - Every other field must be equal in the two records, by type and printed form: ``name``,
      ``box``, ``package``, ``kind``, ``probe``, ``state`` (which must also be ``complete`` in
      each), ``reason``, ``run_file``, ``run_file_sha256``, ``snapshots_target``,
      ``exit_status``, ``output_file_count`` and ``warnings``, and any field not named here.

    Args:
        run_dir_a: One run's directory, which holds ``run.json``.
        run_dir_b: The other's.
    """
    result = Verdict("same_record", {"run_dir_a": str(run_dir_a), "run_dir_b": str(run_dir_b)})
    paths = run_dir_a / "run.json", run_dir_b / "run.json"
    records = []
    for path in paths:
        with result.step(str(path)):
            records.append(_load_json(path))
    if len(records) < 2:
        return result
    record_a, record_b = records

    for name in RECORD_FIELDS:
        if name not in record_a and name not in record_b:
            result.failures.append(f"{name}: neither record has the field")
    malformed = set()
    for path, record in zip(paths, records, strict=True):
        for name, fault in _record_faults(record).items():
            malformed.add(name)
            result.failures.append(f"{path}: {name} is {record[name]!r}, {fault}")

    for name in dict.fromkeys([*record_a, *record_b]):
        a, b = record_a.get(name, ABSENT), record_b.get(name, ABSENT)
        # JSON gives the keys of an object no order.
        if all(what == "key order" for what, *_ in _data_differences(a, b)):
            continue
        lacking = a is ABSENT or b is ABSENT
        accepted = name in RECORD_MAY_DIFFER and name not in malformed and not lacking
        if accepted and name == "command":
            accepted = a[1:] == b[1:]
        text_a, text_b = _show(a), _show(b)
        if text_a == text_b:  # a text and a number, say
            text_a, text_b = repr(a), repr(b)
        what = "field" if lacking else "value"
        result.differences.append(
            {"object": name, "what": what, "a": text_a, "b": text_b, "accepted": accepted}
        )
        if not accepted:
            result.failures.append(f"{name}: {what} differs: {text_a} against {text_b}")
    return result


# ---------------------------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------------------------


class _Parser(argparse.ArgumentParser):
    """A parser whose refusals have their own exit status, since 2 means ``error`` here."""

    def error(self, message: str) -> NoReturn:
        self.print_usage(sys.stderr)
        self.exit(EXIT_REFUSED, f"{self.prog}: refused: {message}\n")


def _positive(text: str) -> int:
    value = int(text)
    if value < 1:
        raise ValueError(text)
    return value


_positive.__name__ = "positive whole number"  # what argparse calls a value it refuses


def build_parser() -> argparse.ArgumentParser:
    """Build the argument parser: one subcommand for each check, with the options it takes."""
    parser = _Parser(description=(__doc__ or "").split("\n\n")[0], allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True, metavar="CHECK")

    def add(function: Callable[..., Verdict], *arguments: tuple[str, type]) -> _Parser:
        command = commands.add_parser(
            function.__name__.replace("_", "-"),
            help=(function.__doc__ or "").split("\n")[0],
            allow_abbrev=False,
        )
        command.set_defaults(function=function)
        for name, kind in arguments:
            command.add_argument(name, type=kind, metavar=name.upper())
        return command

    def add_root(command: _Parser) -> None:
        command.add_argument(
            "--root", type=Path, default=DEFAULT_ROOT, metavar="DIR", help="the repository root"
        )

    def add_block_rows(command: _Parser) -> None:
        command.add_argument(
            "--block-rows",
            type=_positive,
            default=BLOCK_ROWS,
            metavar="N",
            help="the most rows of a dataset to read at once (default %(default)s)",
        )

    add_root(add(verify_run, ("run_dir", Path)))
    add_root(add(last_rung_is_shipped, ("package", str), ("box", str)))
    add_root(add(one_group_apart, ("package", str), ("box", str)))
    add_root(add(join_control, ("box", str)))
    add_block_rows(add(no_stellar_mass, ("run_dir", Path)))
    content = add(same_content, ("output_a", Path), ("output_b", Path))
    content.add_argument(
        "--control", action="store_true", help="a last rung against its shipped control"
    )
    add_block_rows(content)
    add(same_bytes, ("tree_a", Path), ("tree_b", Path)).add_argument(
        "--leave-out",
        nargs="+",
        action="extend",
        default=[],
        metavar="PATH",
        help="files not to compare, relative to the trees",
    )
    add(same_record, ("run_dir_a", Path), ("run_dir_b", Path))
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run one check and print its result; return the process exit status.

    An exception that a check lets escape is an ``error`` too: a traceback would end with the
    exit status of ``fail``.
    """
    parser = build_parser()
    arguments = vars(parser.parse_args(argv))
    del arguments["command"]
    function = arguments.pop("function")
    try:
        result = function(**arguments)
    except Refused as err:
        parser.error(str(err))
    except Exception as err:
        subject = {
            name: str(value) if isinstance(value, Path) else value
            for name, value in arguments.items()
            if name not in ("root", "block_rows")
        }
        result = Verdict(function.__name__, subject)
        result.errors.append(f"the check could not be made: {type(err).__name__}: {err}")
    print(json.dumps(result.as_dict(), indent=2))
    return EXIT_STATUS[result.verdict]


if __name__ == "__main__":
    sys.exit(main())
