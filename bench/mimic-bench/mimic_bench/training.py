"""Training data for the emulator: a store's verified, reduced runs as inputs, outputs and noise.

:func:`training_data` reads, for the named design sets of a calibration spec, every run the store
holds reduced under the spec's reducer-set identity and returns:

* the inputs ``X``, one row per design row: the unit-cube coordinates of the searched parameters
  (the design's ``u_<name>`` columns, in metadata order), ``u_SubSteps`` when the spec varies
  SubSteps, and the inert coordinate, in that order (:func:`input_names`);
* the outputs ``Y`` and noise variances ``V``, one column per :class:`Column` that each
  statistic's column transform returns (resolved through ``spec.registry``; this module never
  names a statistic kind), in spec order and the transform's column order;
* each column's metadata (a :class:`~mimic_bench.component_contracts.TargetColumn`: label,
  statistic, group, centre, snapshot), each row's run key, set and row id, the runs excluded with
  their reasons, the columns supported and unsupported with their reasons, the variances floored
  per column, and the training identity.

Rows and runs. The design rows are read from ``<store>/designs/<set>.csv`` through the store's
resolver (:func:`mimic_bench.store_designs.stored_design`): a spec set's must equal the design the
spec builds, and a proposed set's must pass the resolver's checks. They are mapped to runs through
each ``<store>/runs/<key>/record.json``'s ``(set, row id)`` list
(:func:`mimic_bench.store.read_record`). A run key excludes the inert coordinate, so several design
rows may share one run: each gives its own X row (its own inert coordinate) with the run's outputs.
A run is usable for a row only when it is the run the current spec and template plan for it: its
record's ``key_fields`` are those :func:`mimic_bench.store.differing_key_fields` rebuilds from the
spec, the run-file template (read once per call) and the design row, apart from the executable's
and the inputs' SHA-256, which are taken from the record. A run that differs is stale: it neither
trains nor counts among the usable runs of its rows, and a row whose runs are all stale is excluded
with :data:`STALE_RUN`, naming the key fields that differ. A record whose ``key_fields`` give none
of the run file's fields (only a hand-written record has none) is not checked. A run whose latest
attempt records run-time inputs other than the current ones
(:func:`mimic_bench.store_inputs.changed_run_inputs` against
:func:`mimic_bench.store_inputs.run_time_inputs`, read only when a record holds them) is stale too,
the reason naming each changed role as ``run-time input <role>``; a run that records none is not
checked. When several usable runs still list a row, it is excluded, the reason naming the key fields
in which they differ; when they differ in ``executable_sha256`` or ``inputs_sha256`` (the two hashes
training does not bind) the refusal says runs of two executables or inputs are not combined and the
remedy is a new store, not new runs, since a re-run in the same store reuses the existing key
(``adopt`` joins a rebuilt binary to a store, but not runs already keyed under another
executable). A
template that cannot be read or cannot carry the spec's runs, when a record is checked, is a
:class:`TrainingError`. A run is usable for training when its latest attempt passed Mimic's checks
(the store's reuse rule: ``verified``, or ``failed`` only by a reduction) and it holds a reduction
under the spec's reducer-set identity (a run reduced under another reducer set is never mixed in). A
row is trained on when exactly one usable run lists it; other runs listing it that are not usable (a
failed, unverified or unreduced record of an earlier attempt or executable) do not stand in its way.
A row is excluded, with its reason, when no stored run lists it, when two or more usable runs do
(two executables' runs of one row: which to train on is not the instrument's to guess), or when none
of the runs listing it is usable: the store's ``malformed run record: <path>`` reason when a record
listing it holds attempts that cannot be read (:func:`mimic_bench.store.malformed_record`: such a
run is a failed run, named, never a crash), else ``unverified`` when none passed Mimic's checks,
otherwise no reduction under the reducer-set identity. When no row is usable, the refusal counts the
exclusions by reason and says what the operator can do. The rows trained on must all be the runs of
one executable and one set of tree files: when their runs' records (``key_fields.executable_sha256``
or ``key_fields.inputs_sha256``) name more than one, the request is refused
(:class:`TrainingError`), naming the field and each value with its count of runs, since an emulator
fitted across executables or inputs would mix two models. The executable is the store's canonical
one (its lineage's origin), whichever member binary made a run; the one executable is
:attr:`TrainingData.executable_sha256`. This module reads the store and changes nothing in it; the
caller holds the store lock (:mod:`mimic_bench.multi_emulator`).

Columns. A column transform returns, for one run, one column per target column of its statistic
(:func:`mimic_bench.component_contracts.target_columns`), in the same order with the same labels:
the core refuses any other answer, or a value that is neither finite nor NaN (an infinity), as a
broken component (:class:`~mimic_bench.extensions.ExtensionError`, naming the transform and the
column), and refuses a statistic whose kind has no transform (:class:`TrainingError`, naming it).
Where a value is NaN its
variance is set to NaN (it is not used); where a value is finite its variance must be finite and
non-negative, and is floored at :data:`VARIANCE_FLOOR` (output units squared), the number floored
counted per column.

Support. A column is supported when it is finite in at least ``options.min_finite_fraction``
(:class:`TrainingOptions`, default :data:`MIN_FINITE_FRACTION`) of the training rows and its
finite values have a standard deviation (population, ddof 0) of at least
:data:`MIN_STANDARD_DEVIATION`; otherwise it is listed as unsupported with the reason ``sparse``
(checked first) or ``constant``, never silently dropped. With ``columns=`` a fixed list (a held-out
set read for a stored emulator's columns), exactly those columns are read, the variance floor
applied, and no support screening done.

One run. :func:`run_columns` reads any stored run's columns (whether or not a row of a named set
lists it), refusing a run that did not pass Mimic's checks or has no reduction under the spec's
reducer set; beside each statistic's columns it gives, when the column transform has the optional
``floored_columns`` capability (:data:`~mimic_bench.component_contracts.FLOORED_COLUMNS`), the
columns with each empty one floored, passing the volume the reduction document records for the
statistic under its top-level ``definition``. Scores and consistency labels read runs through it
(:mod:`mimic_bench.scoring`).

Floored training. By default training never uses the floored columns: an empty bin is NaN in
``Y``. With ``options.floor_empty`` (``emulate --floor-empty``), a statistic whose transform has
the ``floored_columns`` capability and whose volume the reduction records takes each value its
``columns`` leave NaN from ``floored_columns``: an empty mass-function bin trains on ``log10(1 /
(volume x width))`` with the variance of one object, ``LOG10E^2``, an upper bound rather than a
measurement. Any other statistic is read as by default. :attr:`TrainingData.count_floored` counts
the values so floored per column.

Counts. With ``read_counts`` and no fixed column list, :attr:`TrainingData.counts` gives per column
the fraction of the training rows in which it is finite before flooring and the minimum and median
over the rows of the count of objects behind it, read through the transform's optional ``counts``
capability (:data:`~mimic_bench.component_contracts.COUNTS`) and checked as ``columns`` is (one
non-negative number or NaN per target column; otherwise an
:class:`~mimic_bench.extensions.ExtensionError` naming the transform); NaN where the transform has
none or every row's count is NaN.

Identity. The training identity is the SHA-256 of the canonical JSON of the reducer-set identity;
the code mapping (:func:`code_sha256`): the frozen SHA-256 of ``statistic_columns.py``,
``training.py`` and ``component_contracts.py`` from the table of :mod:`mimic_bench.code_versions`
(never read from the files), with the training code version when that is above 1, and the SHA-256
of each extension file that registered a column transform the spec's statistics use, hashed as the
spec was loaded; and the SHA-256 of ``X``, ``Y`` and ``V`` as little-endian float64 bytes with the
column labels (:func:`data_sha256`). So a changed column (through ``Y`` and ``V``, whatever code
changed it), a changed transform extension file, a bump of the training code version or a changed
stored value changes it, while none of them changes the reducer-set identity. The version governs
only the code mapping's part: an edit to one of the three files enters the mapping only through a
bump, which the bump rule asks for when the edit changes a column. The options that differ from
the defaults (:meth:`TrainingOptions.non_default`) enter the identity document as one ``options``
mapping and an emulator records them; with every option default the document has no such key, so a
default fit's identity is what it always was.

Usage:
    with StoreLock(spec.store):
        data = training_data(spec, spec.store, ["train"])
    data.X, data.Y, data.V, data.columns, data.supported, data.identity
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

import numpy as np
from mimic_bench.calibration_spec import CalibrationSpec, Statistic
from mimic_bench.code_versions import TRAINING, code_digests
from mimic_bench.component_contracts import (
    COUNTS,
    FLOORED_COLUMNS,
    Column,
    TargetColumn,
    canonical_json,
    target_columns,
)
from mimic_bench.design import SUBSTEPS_COLUMN, SUBSTEPS_UNIT_COLUMN, SobolDesign
from mimic_bench.extensions import COLUMN_TRANSFORM, ExtensionError
from mimic_bench.provenance import sha256_bytes
from mimic_bench.reduction import reducer_set_identity
from mimic_bench.runfile import RunFileError, check_calibration_template, parse_template
from mimic_bench.statistics import StatisticError, load_mimic_helpers
from mimic_bench.store import (
    FAILED,
    MALFORMED_RECORD,
    RECORD,
    REDUCTIONS,
    RUN_FILE_FIELDS,
    VERIFIED,
    differing_key_fields,
    malformed_record,
    read_record,
    row_parameters,
)
from mimic_bench.store_designs import SpecSetNotStoredError, check_set_name, stored_design
from mimic_bench.store_files import RUNS, StoreError
from mimic_bench.store_inputs import changed_run_inputs, run_time_inputs

VARIANCE_FLOOR = 1e-10
"""The smallest noise variance a training value carries, in output units squared."""

MIN_FINITE_FRACTION = 0.95
"""The fraction of training rows in which a column must be finite to be supported."""

MIN_STANDARD_DEVIATION = 1e-12
"""The smallest standard deviation of a supported column's finite training values."""

SPARSE = "sparse"
"""Unsupported: finite in fewer than ``min_finite_fraction`` of the training rows."""

CONSTANT = "constant"
"""Unsupported: its finite training values vary by less than :data:`MIN_STANDARD_DEVIATION`."""

NO_RUN = "no stored run lists the row"
SEVERAL_RUNS = "several usable stored runs list the row"
STALE_RUN = "no stored run listing the row is the one the spec plans"
UNVERIFIED = "unverified"
NO_REDUCTION = "no reduction under the reducer-set identity"
"""The reasons a design row is excluded (:class:`ExcludedRun`)."""

RUN_INPUT_PREFIX = "run-time input "
"""How a :data:`STALE_RUN` reason names a run-time input role that changed."""

EXTENSION_PREFIX = "extension:"
"""The prefix of an extension file's entry among the training identity's code hashes."""


class TrainingError(ValueError):
    """A training request that cannot be served: an unknown or unstored design set, a stored design
    that differs from the spec's, a statistic without a column transform, an unknown fixed column,
    a run-file template that cannot be used to check the stored runs, no usable run, or usable runs
    of more than one executable. A refused input (exit 1)."""


@dataclass(frozen=True)
class TrainingOptions:
    """The settings of how training data is read that are not the store's or the spec's.

    Attributes:
        min_finite_fraction: The fraction of the training rows in which a column must be finite to
            be supported, in (0, 1] (``--min-finite-fraction``), stored as a float so that 1 and
            1.0 are one setting; applied only when no fixed column list is given.
        floor_empty: Whether a value its transform leaves empty is trained on as floored
            (``--floor-empty``; see the module docstring).

    Raises:
        TrainingError: If ``min_finite_fraction`` is not a number in (0, 1] (NaN, infinity and a
            boolean included), or ``floor_empty`` is not a boolean.
    """

    min_finite_fraction: float = MIN_FINITE_FRACTION
    floor_empty: bool = False

    def __post_init__(self) -> None:
        value = self.min_finite_fraction
        # The range check compares the original value (a huge int, NaN and infinity all fail it),
        # so nothing is converted to float before it is known to be in range.
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 < value <= 1:
            raise TrainingError(
                f"--min-finite-fraction: must be a number in (0, 1], found {value!r}"
            )
        object.__setattr__(self, "min_finite_fraction", float(value))
        if not isinstance(self.floor_empty, bool):
            raise TrainingError(f"--floor-empty: must be a boolean, found {self.floor_empty!r}")

    def non_default(self) -> dict[str, Any]:
        """The options that differ from the defaults, by name (empty when none does): what the
        training identity hashes and an emulator records."""
        return {
            item.name: getattr(self, item.name)
            for item in fields(self)
            if getattr(self, item.name) != item.default
        }

    @classmethod
    def from_recorded(cls, recorded: Mapping[str, Any] | None) -> TrainingOptions:
        """The options of a :meth:`non_default` mapping; None (an emulator that records none) is
        the defaults."""
        return cls(**(recorded or {}))


DEFAULT_OPTIONS = TrainingOptions()
"""The default options: every option at its default."""


@dataclass(frozen=True)
class TrainingRun:
    """One row of ``X``: the design row and the run whose outputs it carries.

    Attributes:
        key: The run key.
        set: The design set.
        row_id: The design row's id.
    """

    key: str
    set: str
    row_id: str


@dataclass(frozen=True)
class ExcludedRun:
    """A design row left out of the training data.

    Attributes:
        set: The design set.
        row_id: The design row's id.
        keys: The run keys behind the reason: the usable runs for :data:`SEVERAL_RUNS`, else
            every run that lists the row (none for :data:`NO_RUN`).
        reason: :data:`NO_RUN`; :data:`SEVERAL_RUNS`, with ``(differ in <fields>)`` naming the key
            fields in which the usable runs differ when they do; :data:`STALE_RUN` with ``(differs
            in <fields>)`` naming the key fields in which the runs listing the row differ from the
            run the spec plans; the store's ``malformed run record: <path>`` reason
            (:func:`mimic_bench.store.malformed_record`) naming each record listing the row whose
            attempts cannot be read; :data:`UNVERIFIED` (with the latest status); or
            :data:`NO_REDUCTION`.
    """

    set: str
    row_id: str
    keys: tuple[str, ...]
    reason: str


@dataclass(frozen=True)
class Unsupported:
    """A column the emulator does not fit.

    Attributes:
        column: The column.
        reason: :data:`SPARSE` or :data:`CONSTANT`.
        finite_fraction: The fraction of training rows in which it is finite.
    """

    column: TargetColumn
    reason: str
    finite_fraction: float


@dataclass(frozen=True)
class TrainingData:
    """What :func:`training_data` returns (see the module docstring).

    Attributes:
        sets: The design sets read, in the order given.
        inputs: The names of ``X``'s columns (:func:`input_names`).
        X: The inputs, shape (rows, inputs).
        Y: The outputs, shape (rows, columns), NaN where a run has no value.
        V: The noise variances, the same shape, NaN where ``Y`` is, floored elsewhere.
        columns: Each column's metadata, in ``Y``'s column order.
        runs: Each row's run key, set and row id, in ``X``'s row order.
        excluded: The design rows excluded, with their reasons.
        supported: Whether each column is supported (all True for a fixed column list).
        unsupported: The unsupported columns with their reasons.
        floored: How many variances were raised to :data:`VARIANCE_FLOOR`, per column.
        reducer_set_identity: The spec's reducer-set identity, under which the runs were reduced.
        code: The training identity's code mapping (:func:`code_sha256`): each code file's frozen
            SHA-256 from :mod:`mimic_bench.code_versions` and each transform extension file's, by
            name.
        identity: The training identity.
        executable_sha256: The one executable SHA-256 the rows' runs were made by, as their
            records' ``key_fields`` give it; None when they give none (a record written by hand,
            or data not read from a store).
        options: The :class:`TrainingOptions` the data was read with.
        count_floored: Per column, the rows whose value ``options.floor_empty`` floored (empty
            for data not read by :func:`training_data`).
        counts: Per column, ``(finite fraction before flooring, minimum count, median count)``
            over the rows, a count NaN where none is recorded; empty unless read with
            ``read_counts`` and no fixed column list.
    """

    sets: tuple[str, ...]
    inputs: tuple[str, ...]
    X: np.ndarray = field(compare=False, repr=False)
    Y: np.ndarray = field(compare=False, repr=False)
    V: np.ndarray = field(compare=False, repr=False)
    columns: tuple[TargetColumn, ...]
    runs: tuple[TrainingRun, ...]
    excluded: tuple[ExcludedRun, ...]
    supported: tuple[bool, ...]
    unsupported: tuple[Unsupported, ...]
    floored: tuple[int, ...]
    reducer_set_identity: str
    code: Mapping[str, str]
    identity: str
    executable_sha256: str | None = None
    options: TrainingOptions = DEFAULT_OPTIONS
    count_floored: tuple[int, ...] = ()
    counts: tuple[tuple[float, float, float], ...] = ()

    @property
    def keys(self) -> tuple[str, ...]:
        """The distinct run keys of the rows, in first-appearance order."""
        return tuple(dict.fromkeys(run.key for run in self.runs))


def column_id(column: TargetColumn) -> tuple[str, str]:
    """A column's identity across statistics: ``(statistic, label)``."""
    return (column.statistic, column.label)


def input_names(spec: CalibrationSpec) -> tuple[str, ...]:
    """The emulator's inputs: ``u_<name>`` of each searched parameter (metadata order), then
    ``u_SubSteps`` when the spec varies SubSteps, then ``u_<inert control>``."""
    names = [f"u_{parameter.name}" for parameter in spec.parameters.searched]
    if spec.substeps is not None and spec.substeps.range is not None:
        names.append(SUBSTEPS_UNIT_COLUMN)
    names.append(f"u_{spec.inert_control.name}")
    return tuple(names)


def _stored_design(spec: CalibrationSpec, store: Path, set_name: str) -> SobolDesign:
    """A set's stored design through the store's resolver
    (:func:`mimic_bench.store_designs.stored_design`): a spec set's must equal the one the spec
    builds, a proposed set's must pass the resolver's checks. A spec set's design that is not
    stored or differs is a :class:`TrainingError`, as it always was; every other refusal stays the
    resolver's :class:`~mimic_bench.design.SobolDesignError`."""
    check_set_name(spec, set_name)
    try:
        return stored_design(spec, store, set_name)
    except SpecSetNotStoredError as exc:
        raise TrainingError(str(exc)) from exc


def _row_keys(store: Path) -> dict[tuple[str, str], list[str]]:
    """Every ``(set, row id)`` the store's records list, with the keys that list it."""
    rows: dict[tuple[str, str], list[str]] = {}
    directory = store / RUNS
    if not directory.is_dir():
        return rows
    for path in sorted(directory.iterdir()):
        if not (path / RECORD).is_file():
            continue
        record = read_record(store, path.name)
        if record is None:
            continue
        for entry in record.get("rows") or []:
            if isinstance(entry, list) and len(entry) == 2:
                rows.setdefault((str(entry[0]), str(entry[1])), []).append(record["key"])
    return rows


def _run_passed(store: Path, key: str, record: Mapping[str, Any] | None) -> tuple[bool, str | None]:
    """Whether a stored run's latest attempt passed Mimic's checks (the store's reuse rule:
    ``verified``, or ``failed`` only by a reduction), and why it did not: its latest status, or
    the store's ``malformed run record: <path>`` reason (:func:`mimic_bench.store.malformed_record`)
    for a readable record whose attempts cannot be read, which is a failed run, never a crash. A
    record that cannot be read at all (None) did not pass, with status None."""
    if record is None:
        return False, None
    malformed = malformed_record(store, key, record)
    if malformed is not None:
        return False, malformed
    attempt = record["attempts"][-1]
    status = attempt["status"]
    passed = status == VERIFIED or (
        status == FAILED and attempt.get("failed_reduction") is not None
    )
    return passed, status


def _usability(store: Path, key: str, identity: str) -> tuple[str | None, dict | None]:
    """``(status, reduction)`` of a stored run: why it did not pass Mimic's checks (its latest
    attempt's status, or the malformed-record reason) when it did not (else None), and its
    reduction under ``identity`` when it is usable (else None)."""
    passed, status = _run_passed(store, key, read_record(store, key))
    if not passed:
        return str(status), None
    return None, _reduction(store, key, identity)


def _key_fields_of(store: Path, key: str) -> dict:
    """A stored run's record's ``key_fields`` (empty when it gives none)."""
    fields = (read_record(store, key) or {}).get("key_fields")
    return fields if isinstance(fields, dict) else {}


def _one_executable(store: Path, keys: Sequence[str], sets: Sequence[str]) -> str | None:
    """The one executable SHA-256 of the runs ``keys`` (None when their records give none), once
    their records are checked to give one ``executable_sha256`` and one ``inputs_sha256``.

    Raises:
        TrainingError: If the runs' records give more than one value of either field, naming the
            field and each value with its count of runs (a run whose record gives none counted
            as ``unrecorded``).
    """
    fields = {key: _key_fields_of(store, key) for key in keys}
    found = {}
    for name, made in (
        ("executable_sha256", "by {} executables"),
        ("inputs_sha256", "from {} inputs hashes"),
    ):
        counts: dict[str | None, int] = {}
        for key in keys:
            value = fields[key].get(name)
            value = value if isinstance(value, str) else None
            counts[value] = counts.get(value, 0) + 1
        found[name] = next(iter(counts), None)
        if len(counts) <= 1:
            continue
        listed = ", ".join(
            f"{value or 'unrecorded'}: {count} run(s)"
            for value, count in sorted(counts.items(), key=lambda item: (-item[1], item[0] or ""))
        )
        raise TrainingError(
            f"{store}: the usable runs of set(s) {list(sets)} were made "
            f"{made.format(len(counts))} ({name} {listed}); an emulator is trained on runs of one "
            "executable and one set of tree files, so the request is refused. Such runs are not "
            "combined, and the remedy is a new store (a different `store` in the spec), not new "
            "runs in this one: `adopt` joins a rebuilt binary to a store, but not runs already "
            "keyed under another executable"
        )
    return found["executable_sha256"]


def _unusable_reason(statuses: Sequence[str | None]) -> str:
    """The exclusion reason of a row none of whose runs is usable: the store's malformed-record
    reason when a run listing it has a record whose attempts cannot be read (naming each such
    record), else :data:`UNVERIFIED` with the latest statuses when none passed Mimic's checks,
    else :data:`NO_REDUCTION`."""
    malformed = [s for s in statuses if s is not None and s.startswith(MALFORMED_RECORD)]
    if malformed:
        return "; ".join(dict.fromkeys(malformed))
    if all(status is not None for status in statuses):
        return f"{UNVERIFIED} (latest attempt {', '.join(sorted(set(statuses)))})"
    return NO_REDUCTION


def _read_template(spec: CalibrationSpec) -> dict:
    """The spec's run-file template, read and checked as the ``run`` command reads it.

    Raises:
        TrainingError: If it cannot be read or cannot carry the spec's runs.
    """
    try:
        template = parse_template(spec.template.read_bytes(), spec.template)
        check_calibration_template(template, spec)
    except (OSError, RunFileError) as exc:
        raise TrainingError(
            f"{spec.template}: the run-file template cannot be used to check the stored runs "
            f"({exc})"
        ) from exc
    return template


def _stale_fields(
    spec: CalibrationSpec,
    template: Callable[[], Mapping[str, Any]],
    row: Any,
    record: Mapping[str, Any] | None,
) -> list[str]:
    """The key fields in which a stored run differs from the run the spec plans for ``row``
    (:func:`mimic_bench.store.differing_key_fields`, the executable's and the inputs' hash taken
    from the record); empty when it is that run, and when the record's ``key_fields`` give none
    of the run file's fields, which is not checked (``template`` is then not called).

    Raises:
        TrainingError: If the template cannot be used or cannot build the row's run file.
    """
    fields = (record or {}).get("key_fields")
    if not isinstance(fields, dict) or not any(name in fields for name in RUN_FILE_FIELDS):
        return []
    substeps = None if spec.substeps is None else int(row.value(SUBSTEPS_COLUMN))
    try:
        return differing_key_fields(
            spec,
            template(),
            row_parameters(spec, row),
            substeps,
            record["key"],
            fields,
        )
    except RunFileError as exc:
        raise TrainingError(
            f"{spec.template}: cannot rebuild row {row.row_id}'s run file ({exc})"
        ) from exc


def _differing_between(records: Sequence[Mapping[str, Any] | None]) -> list[str]:
    """The key fields in which the records' ``key_fields`` are not all equal, sorted."""
    fields = [
        record.get("key_fields") if record and isinstance(record.get("key_fields"), dict) else {}
        for record in records
    ]
    names = {name for given in fields for name in given}
    return sorted(
        name for name in names if any(given.get(name) != fields[0].get(name) for given in fields)
    )


def _exclusion(
    keys: Sequence[str],
    stale: Mapping[str, Sequence[str]],
    current: Sequence[str],
    usable: Sequence[str],
    usability: Mapping[str, tuple[str | None, dict | None]],
    records: Mapping[str, Mapping[str, Any] | None],
) -> tuple[str, tuple[str, ...]]:
    """``(reason, keys)`` of a design row that is not trained on: ``keys`` all list the row,
    ``stale`` maps each of them that is not the run the spec plans to the fields that differ,
    ``current`` are the others and ``usable`` those of them that are usable."""
    if not keys:
        return NO_RUN, tuple(keys)
    if usable:
        differing = _differing_between([records[key] for key in usable])
        if not differing:
            return SEVERAL_RUNS, tuple(usable)
        return f"{SEVERAL_RUNS} (differ in {', '.join(differing)})", tuple(usable)
    if not current:
        names = sorted({name for fields in stale.values() for name in fields})
        return f"{STALE_RUN} (differs in {', '.join(names)})", tuple(keys)
    return _unusable_reason([usability[key][0] for key in current]), tuple(keys)


def _needs_new_store(reason: str) -> bool:
    """Whether an exclusion reason is that of usable runs listing a row that differ in the
    executable or the inputs. The older run stays in the store and still lists the row, so a re-run
    in the same store cannot clear the ambiguity; only a new store can."""
    return reason.startswith(SEVERAL_RUNS) and any(
        name in reason for name in ("executable_sha256", "inputs_sha256")
    )


def _no_usable_row(
    store: Path,
    spec: CalibrationSpec,
    sets: Sequence[str],
    reducer_identity: str,
    excluded: Sequence[ExcludedRun],
) -> TrainingError:
    """The refusal of a request none of whose rows has a usable run: the exclusions counted by
    reason (a stale or several-runs reason with the key fields that differ) and what the operator
    can do: restore the changed file or use a new store when any run is stale by a changed
    run-time input (the run command refuses such keys), else run the requested sets in a new store
    when any row is listed by usable runs that differ in the executable or the inputs (one remedy
    for the whole request, since ``run`` works on a set), else run or reduce the rows."""
    counts: dict[str, int] = {}
    for entry in excluded:
        keeps_detail = entry.reason.startswith((STALE_RUN, SEVERAL_RUNS))
        category = entry.reason if keeps_detail else entry.reason.split(" (")[0]
        counts[category] = counts.get(category, 0) + 1
    by_reason = "; ".join(f"{reason}: {count}" for reason, count in sorted(counts.items()))
    if any(RUN_INPUT_PREFIX in entry.reason for entry in excluded):
        remedy = (
            "Runs made under other run-time inputs are not re-run in this store (the run command "
            "refuses their keys, with --retry-failed too): restore the changed file named above, "
            "or run the requested sets in a new store (a different `store` in the spec)"
        )
    elif any(_needs_new_store(entry.reason) for entry in excluded):
        remedy = (
            "Runs of two executables or two inputs hashes are not combined, and a re-run in this "
            "store leaves the older run listing the row: the remedy is to run the requested sets "
            "in a new store (a different `store` in the spec), not new runs in this one (`adopt` "
            "joins a rebuilt binary to a store, but not runs already keyed under another "
            "executable)"
        )
    else:
        remedy = (
            f"Run `mimic-bench.py run --spec {spec.source} --set <set>` for each set to run or "
            "reduce its rows under this reducer set (with --retry-failed to re-run rows whose "
            "runs failed)"
        )
    return TrainingError(
        f"{store}: no row of set(s) {list(sets)} has a usable run (verified, or failed only "
        f"by a reduction, and reduced under reducer set {reducer_identity}); "
        f"{len(excluded)} row(s) excluded ({by_reason}). {remedy}"
    )


def _reduction(store: Path, key: str, identity: str) -> dict | None:
    """A run's reduction under ``identity``, or None when its record or file lacks it.

    Raises:
        TrainingError: If the file the record lists is unreadable or names another identity.
    """
    record = read_record(store, key)
    if record is None or identity not in (record.get("reductions") or {}):
        return None
    path = store / RUNS / key / REDUCTIONS / f"{identity}.json"
    if not path.is_file():
        return None
    try:
        document = json.loads(path.read_text())
    except (OSError, ValueError) as exc:
        raise TrainingError(f"{path}: unreadable reduction ({exc})") from exc
    if not isinstance(document, dict) or document.get("identity") != identity:
        raise TrainingError(f"{path}: the reduction does not name identity {identity}")
    if not isinstance(document.get("statistics"), dict):
        raise TrainingError(f"{path}: the reduction has no statistics")
    return document


def statistic_columns_of(
    spec: CalibrationSpec, statistic: Statistic, reduction: Mapping[str, Any]
) -> list[Column]:
    """One run's columns of one statistic, through its kind's column transform, checked.

    Raises:
        TrainingError: If the statistic's kind has no column transform.
        ExtensionError: If the transform raises, or its answer differs from the statistic's target
            columns in number, order, label, statistic, group, centre or snapshot, or holds a value
            that is not a number; naming the statistic and the transform's source.
    """
    if not spec.registry.has(COLUMN_TRANSFORM, statistic.kind):
        raise TrainingError(
            f"statistic {statistic.name!r}: its kind {statistic.kind!r} has no column transform, "
            "so it cannot be emulated"
        )
    entry = spec.registry.entry(COLUMN_TRANSFORM, statistic.kind)
    where = f"statistic {statistic.name!r}: column transform of {statistic.kind!r} ({entry.source})"
    expected = target_columns(statistic)
    return _checked_columns(
        where,
        "columns()",
        lambda: entry.component.columns(statistic.definition, reduction, expected),
        expected,
    )


def statistic_floored_columns_of(
    spec: CalibrationSpec,
    statistic: Statistic,
    reduction: Mapping[str, Any],
    volume: float | None,
) -> list[Column] | None:
    """One run's columns of one statistic with each empty column floored, through its column
    transform's optional ``floored_columns`` capability
    (:data:`~mimic_bench.component_contracts.FLOORED_COLUMNS`), checked as
    :func:`statistic_columns_of` checks ``columns``; None when the transform lacks it.

    Args:
        spec: The loaded calibration spec.
        statistic: The statistic.
        reduction: Its stored result for one run.
        volume: Its volume as the reduction document records it (:func:`run_columns`), or None.

    Raises:
        TrainingError: If the statistic's kind has no column transform.
        ExtensionError: As :func:`statistic_columns_of`, for ``floored_columns()``.
    """
    if not spec.registry.has(COLUMN_TRANSFORM, statistic.kind):
        raise TrainingError(
            f"statistic {statistic.name!r}: its kind {statistic.kind!r} has no column transform"
        )
    entry = spec.registry.entry(COLUMN_TRANSFORM, statistic.kind)
    floored = getattr(entry.component, FLOORED_COLUMNS, None)
    if floored is None:
        return None
    where = f"statistic {statistic.name!r}: column transform of {statistic.kind!r} ({entry.source})"
    expected = target_columns(statistic)
    return _checked_columns(
        where,
        f"{FLOORED_COLUMNS}()",
        lambda: floored(statistic.definition, reduction, expected, volume),
        expected,
    )


def _checked_columns(
    where: str,
    method: str,
    call: Callable[[], Sequence[Column]],
    expected: tuple[TargetColumn, ...],
) -> list[Column]:
    """A transform method's answer, checked against the statistic's target columns (see
    :func:`statistic_columns_of`)."""
    try:
        answer = list(call())
    except (KeyboardInterrupt, MemoryError):
        raise
    except BaseException as exc:  # a transform's own fault, refused as a broken component
        raise ExtensionError(f"{where}: {method} raised {type(exc).__name__}: {exc}") from exc
    if len(answer) != len(expected):
        raise ExtensionError(
            f"{where}: gave {len(answer)} columns for the statistic's {len(expected)} target "
            "columns"
        )
    checked = []
    for number, (column, target) in enumerate(zip(answer, expected, strict=True)):
        if not isinstance(column, Column):
            raise ExtensionError(f"{where}: column {number} is {column!r}, not a Column")
        found = (column.label, column.statistic, column.group, column.centre, column.snapshot)
        wanted = (target.label, target.statistic, target.group, target.centre, target.snapshot)
        if found != wanted:
            raise ExtensionError(
                f"{where}: column {number} is {found}, the target column is {wanted} (a transform "
                "attaches only y and variance, in the target columns' order)"
            )
        for name in ("y", "variance"):
            value = getattr(column, name)
            if isinstance(value, bool) or not isinstance(value, (int, float, np.floating)):
                raise ExtensionError(f"{where}: column {target.label!r} {name} {value!r}")
        if not (math.isfinite(column.y) or math.isnan(column.y)):
            raise ExtensionError(
                f"{where}: column {target.label!r} has value {column.y!r}; a value is finite, or "
                "NaN where the run has none"
            )
        if math.isfinite(column.y) and not (
            math.isfinite(column.variance) and column.variance >= 0
        ):
            raise ExtensionError(
                f"{where}: column {target.label!r} has value {column.y!r} with variance "
                f"{column.variance!r}; a finite value needs a finite, non-negative variance"
            )
        checked.append(column)
    return checked


def _transform_extension_hashes(spec: CalibrationSpec, statistics: Sequence[Statistic]) -> dict:
    """The SHA-256 of each extension file that registered a column transform of ``statistics``."""
    files = dict(spec.extension_hashes)
    hashes = {}
    for statistic in statistics:
        if spec.registry.has(COLUMN_TRANSFORM, statistic.kind):
            source = spec.registry.entry(COLUMN_TRANSFORM, statistic.kind).source
            if source in files:
                hashes[f"{EXTENSION_PREFIX}{source}"] = files[source]
    return hashes


def data_sha256(
    X: np.ndarray, Y: np.ndarray, V: np.ndarray, columns: Sequence[TargetColumn]
) -> str:
    """The SHA-256 of ``X``, ``Y`` and ``V`` as little-endian float64 bytes (C order) with their
    shapes and the column labels (``(statistic, label)`` as canonical JSON)."""
    digest = hashlib.sha256()
    labels = [list(column_id(column)) for column in columns]
    digest.update(canonical_json({"labels": labels, "shapes": [X.shape, Y.shape]}).encode())
    for array in (X, Y, V):
        digest.update(np.ascontiguousarray(array, dtype="<f8").tobytes())
    return digest.hexdigest()


def training_identity(
    reducer_identity: str,
    code: Mapping[str, str],
    data: str,
    options: TrainingOptions = DEFAULT_OPTIONS,
) -> str:
    """The training identity: the SHA-256 of the canonical JSON of the reducer-set identity, the
    code files' SHA-256s, the data's SHA-256 (:func:`data_sha256`) and, only when any is not
    default, the options (:meth:`TrainingOptions.non_default`)."""
    document = {"reducer_set_identity": reducer_identity, "code": dict(code), "data": data}
    if options.non_default():
        document["options"] = options.non_default()
    return sha256_bytes(canonical_json(document).encode("utf-8"))


def code_sha256(spec: CalibrationSpec, statistics: Sequence[Statistic]) -> dict[str, str]:
    """The SHA-256 of each code file that turns a stored reduction of ``statistics`` into columns:
    the frozen digests of the training rows of :mod:`mimic_bench.code_versions` and the training
    code version above 1, then each extension file that registered one of their column transforms
    (what the training identity hashes as its code; a score of a run rests on the same files). No
    code file is read.
    """
    return _code_sha256(spec, statistics)


def _code_sha256(spec: CalibrationSpec, statistics: Sequence[Statistic]) -> dict[str, str]:
    digests = code_digests(TRAINING)
    digests.update(_transform_extension_hashes(spec, statistics))
    return digests


def _support(
    Y: np.ndarray, columns: Sequence[TargetColumn], min_finite_fraction: float
) -> tuple[tuple[bool, ...], tuple[Unsupported, ...]]:
    """Screen each column for support (see the module docstring)."""
    supported = []
    unsupported = []
    rows = Y.shape[0]
    for index, column in enumerate(columns):
        values = Y[:, index]
        finite = values[np.isfinite(values)]
        fraction = finite.size / rows if rows else 0.0
        if fraction < min_finite_fraction:
            reason = SPARSE
        elif float(np.std(finite)) < MIN_STANDARD_DEVIATION:
            reason = CONSTANT
        else:
            reason = None
        supported.append(reason is None)
        if reason is not None:
            unsupported.append(Unsupported(column, reason, fraction))
    return tuple(supported), tuple(unsupported)


def training_data(
    spec: CalibrationSpec,
    store: Path,
    sets: Sequence[str],
    *,
    columns: Sequence[tuple[str, str]] | None = None,
    options: TrainingOptions = DEFAULT_OPTIONS,
    read_counts: bool = False,
) -> TrainingData:
    """Read a store's verified runs of the named design sets, reduced under the spec's reducer
    set, as training data (see the module docstring).

    Args:
        spec: The loaded calibration spec.
        store: The run store (normally ``spec.store``); the caller holds its lock.
        sets: The design sets, at least one, none repeated.
        columns: A fixed list of ``(statistic, label)`` columns to read, with no support
            screening; None reads every column of every statistic and screens them.
        options: How the data is read (:class:`TrainingOptions`); a non-default one is part of the
            training identity.
        read_counts: Whether to fill :attr:`TrainingData.counts` (only when ``columns`` is None).

    Returns:
        The :class:`TrainingData`.

    Raises:
        TrainingError: If no set is named or one is repeated, a set's design is not stored or
            differs from the spec's, a statistic has no column transform, a fixed column is
            unknown, a stored reduction is unreadable, the run-file template cannot be used to
            check the stored runs, the current run-time inputs cannot be read when a stored run
            records its own, no row has a usable run, or the rows' runs were made by more than
            one executable, or a recorded volume read for ``options.floor_empty`` is not a finite
            positive number.
        SobolDesignError: If a set name is not one safe path component, or neither the spec's
            nor a stored proposed set that the resolver accepts.
        ExtensionError: If a column transform breaks its contract (its counts' included).
    """
    store = Path(store)
    sets = tuple(sets)
    if not sets:
        raise TrainingError(f"{spec.source}: no design set named to train on")
    repeated = sorted({name for name in sets if sets.count(name) > 1})
    if repeated:
        raise TrainingError(f"{spec.source}: design set(s) {repeated} named more than once")
    try:
        reducer_identity = reducer_set_identity(spec, load_mimic_helpers(spec.repo_root))
    except StatisticError as exc:
        raise TrainingError(str(exc)) from exc

    statistics = list(spec.statistics)
    requested = None
    if columns is not None:
        requested = [(str(statistic), str(label)) for statistic, label in columns]
        if not requested or len(set(requested)) != len(requested):
            raise TrainingError(f"{spec.source}: a fixed column list is empty or repeats a column")
        statistics = [s for s in statistics if s.name in {name for name, _ in requested}]
    for statistic in statistics:
        if not spec.registry.has(COLUMN_TRANSFORM, statistic.kind):
            raise TrainingError(
                f"statistic {statistic.name!r}: its kind {statistic.kind!r} has no column "
                "transform, so it cannot be emulated"
            )
    by_id = {column_id(column): column for s in statistics for column in target_columns(s)}
    if requested is None:
        selected = list(by_id.values())
    else:
        unknown = [name for name in requested if name not in by_id]
        if unknown:
            raise TrainingError(f"{spec.source}: column(s) {unknown} are not the spec's")
        selected = [by_id[name] for name in requested]
    names = input_names(spec)

    row_keys = _row_keys(store)
    records: dict[str, dict | None] = {}
    planned_template: list[dict] = []

    def template() -> dict:
        """The template, read on the first record that is checked."""
        if not planned_template:
            planned_template.append(_read_template(spec))
        return planned_template[0]

    current_inputs: list[dict[str, str]] = []

    def run_inputs() -> dict[str, str]:
        """The current run-time inputs, read on the first record that records its own."""
        if not current_inputs:
            try:
                current_inputs.append(run_time_inputs(spec))
            except StoreError as exc:
                raise TrainingError(str(exc)) from exc
        return current_inputs[0]

    x_rows: list[list[float]] = []
    runs: list[TrainingRun] = []
    excluded: list[ExcludedRun] = []
    outputs: dict[str, tuple[np.ndarray, ...]] = {}
    read_counts = read_counts and requested is None
    usability: dict[str, tuple[str | None, dict | None]] = {}
    for set_name in sets:
        design = _stored_design(spec, store, set_name)
        for row in design.rows:
            keys = tuple(row_keys.get((set_name, row.row_id), ()))
            stale: dict[str, list[str]] = {}
            for key in keys:
                if key not in records:
                    records[key] = read_record(store, key)
                differing = _stale_fields(spec, template, row, records[key])
                differing += [
                    f"{RUN_INPUT_PREFIX}{role}"
                    for role, _, _ in changed_run_inputs(records[key], run_inputs)
                ]
                if differing:
                    stale[key] = differing
            current = tuple(key for key in keys if key not in stale)
            for key in current:
                if key not in usability:
                    usability[key] = _usability(store, key, reducer_identity)
                    if usability[key][1] is not None:
                        outputs[key] = _run_outputs(
                            spec,
                            statistics,
                            selected,
                            usability[key][1],
                            floor_where=(
                                str(store / RUNS / key / REDUCTIONS / f"{reducer_identity}.json")
                                if options.floor_empty
                                else None
                            ),
                            read_counts=read_counts,
                        )
            usable = tuple(key for key in current if usability[key][1] is not None)
            if len(usable) == 1:
                x_rows.append([float(row.value(name)) for name in names])
                runs.append(TrainingRun(usable[0], set_name, row.row_id))
                continue
            reason, listed = _exclusion(keys, stale, current, usable, usability, records)
            excluded.append(ExcludedRun(set_name, row.row_id, listed, reason))
    if not runs:
        raise _no_usable_row(store, spec, sets, reducer_identity, excluded)
    executable = _one_executable(store, tuple(dict.fromkeys(run.key for run in runs)), sets)
    X = np.asarray(x_rows, dtype=np.float64)
    Y = np.vstack([outputs[run.key][0] for run in runs])
    V = np.vstack([outputs[run.key][1] for run in runs])
    floored_by_option = np.vstack([outputs[run.key][2] for run in runs])
    V[~np.isfinite(Y)] = np.nan
    low = np.isfinite(Y) & (V < VARIANCE_FLOOR)
    floored = tuple(int(count) for count in low.sum(axis=0))
    V[low] = VARIANCE_FLOOR
    if requested is None:
        supported, unsupported = _support(Y, selected, options.min_finite_fraction)
    else:
        supported, unsupported = tuple(True for _ in selected), ()
    counts: tuple[tuple[float, float, float], ...] = ()
    if read_counts:
        finite = (np.isfinite(Y) & ~floored_by_option).sum(axis=0) / Y.shape[0]
        count = np.vstack([outputs[run.key][3] for run in runs])
        counts = tuple(
            (float(fraction), *_count_range(count[:, index]))
            for index, fraction in enumerate(finite)
        )
    code = _code_sha256(spec, statistics)
    identity = training_identity(reducer_identity, code, data_sha256(X, Y, V, selected), options)
    return TrainingData(
        sets=sets,
        inputs=names,
        X=X,
        Y=Y,
        V=V,
        columns=tuple(selected),
        runs=tuple(runs),
        excluded=tuple(excluded),
        supported=supported,
        unsupported=unsupported,
        floored=floored,
        reducer_set_identity=reducer_identity,
        code=code,
        identity=identity,
        executable_sha256=executable,
        options=options,
        count_floored=tuple(int(n) for n in floored_by_option.sum(axis=0)),
        counts=counts,
    )


def _count_range(counts: np.ndarray) -> tuple[float, float]:
    """The minimum and median of a column's counts over the rows, ignoring NaN; NaN for both
    when every count is NaN."""
    known = counts[~np.isnan(counts)]
    if not known.size:
        return math.nan, math.nan
    return float(known.min()), float(np.median(known))


def _run_outputs(
    spec: CalibrationSpec,
    statistics: Sequence[Statistic],
    selected: Sequence[TargetColumn],
    reduction: Mapping[str, Any],
    *,
    floor_where: str | None = None,
    read_counts: bool = False,
) -> tuple[np.ndarray, ...]:
    """One run's values, variances, whether each value was floored and its count (NaN where
    none is recorded, or where not ``read_counts``), in the order of ``selected``. With
    ``floor_where`` (the reduction file's path, which a refused volume names) each value
    ``columns`` leaves NaN is taken from ``floored_columns`` when the transform has it and the
    reduction records the statistic's volume."""
    values: dict[tuple[str, str], tuple[float, float, bool, float]] = {}
    stored = reduction["statistics"]
    volumes = {} if floor_where is None else _recorded_volumes(reduction, floor_where)
    for statistic in statistics:
        if statistic.name not in stored or not isinstance(stored[statistic.name], dict):
            raise TrainingError(
                f"reduction {reduction.get('identity')}: no stored result for statistic "
                f"{statistic.name!r}"
            )
        columns = statistic_columns_of(spec, statistic, stored[statistic.name])
        floored: Sequence[Column | None] = [None] * len(columns)
        if volumes.get(statistic.name) is not None:
            answer = statistic_floored_columns_of(
                spec, statistic, stored[statistic.name], volumes[statistic.name]
            )
            floored = floored if answer is None else answer
        counts = _statistic_counts(spec, statistic, stored[statistic.name]) if read_counts else None
        for index, (column, floor) in enumerate(zip(columns, floored, strict=True)):
            count = math.nan if counts is None else counts[index]
            if math.isnan(column.y) and floor is not None and math.isfinite(floor.y):
                values[column_id(column)] = (floor.y, floor.variance, True, count)
            else:
                values[column_id(column)] = (column.y, column.variance, False, count)
    return tuple(
        np.array([values[column_id(column)][part] for column in selected], dtype=dtype)
        for part, dtype in enumerate((np.float64, np.float64, bool, np.float64))
    )


def _statistic_counts(
    spec: CalibrationSpec, statistic: Statistic, reduction: Mapping[str, Any]
) -> list[float] | None:
    """One run's count of objects behind each column of one statistic, through its column
    transform's optional ``counts`` capability (:data:`~mimic_bench.component_contracts.COUNTS`);
    None when the transform lacks it.

    Raises:
        ExtensionError: If ``counts()`` raises, or gives other than one non-negative number or NaN
            per target column; naming the statistic and the transform's source.
    """
    entry = spec.registry.entry(COLUMN_TRANSFORM, statistic.kind)
    method = getattr(entry.component, COUNTS, None)
    if method is None:
        return None
    where = f"statistic {statistic.name!r}: column transform of {statistic.kind!r} ({entry.source})"
    expected = target_columns(statistic)
    try:
        answer = list(method(statistic.definition, reduction, expected))
    except (KeyboardInterrupt, MemoryError):
        raise
    except BaseException as exc:  # a transform's own fault, refused as a broken component
        raise ExtensionError(f"{where}: {COUNTS}() raised {type(exc).__name__}: {exc}") from exc
    if len(answer) != len(expected):
        raise ExtensionError(
            f"{where}: gave {len(answer)} counts for the statistic's {len(expected)} target "
            "columns"
        )
    for value, target in zip(answer, expected, strict=True):
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float, np.integer, np.floating))
            or not (math.isnan(value) or (math.isfinite(value) and value >= 0))
        ):
            raise ExtensionError(
                f"{where}: column {target.label!r} count {value!r}; a count is a non-negative "
                "number, or NaN where it is unknown"
            )
    return [float(value) for value in answer]


@dataclass(frozen=True)
class RunColumns:
    """One stored run's columns (:func:`run_columns`).

    Attributes:
        key: The run key.
        reducer_set_identity: The reducer-set identity its reduction was read under.
        statistics: Per statistic name, its columns (``columns()``), in the target columns'
            order: the run's values (NaN where it has none) and noise variances as the transform
            gives them (not yet floored at :data:`VARIANCE_FLOOR`).
        floored: Per statistic name, its columns with each empty one floored
            (``floored_columns()``), or None when its transform lacks the capability.
        volumes: Per statistic name, the volume the reduction document records for it, or None.
    """

    key: str
    reducer_set_identity: str
    statistics: Mapping[str, tuple[Column, ...]]
    floored: Mapping[str, tuple[Column, ...] | None]
    volumes: Mapping[str, float | None]


def _recorded_volumes(document: Mapping[str, Any], where: str) -> dict[str, float | None]:
    """Per statistic name, the volume a reduction document records under its top-level
    ``definition`` (``definition.statistics[i].volume.value``, matched by name); a statistic
    without one is absent.

    Raises:
        TrainingError: If a recorded volume is not a finite positive number.
    """
    definition = document.get("definition")
    entries = definition.get("statistics") if isinstance(definition, dict) else None
    volumes: dict[str, float | None] = {}
    for entry in entries if isinstance(entries, list) else []:
        if not isinstance(entry, dict) or not isinstance(entry.get("volume"), dict):
            continue
        value = entry["volume"].get("value")
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise TrainingError(f"{where}: statistic {entry.get('name')!r} volume {value!r}")
        if not (math.isfinite(value) and value > 0):
            raise TrainingError(
                f"{where}: statistic {entry.get('name')!r} records the volume {value!r}, not a "
                "finite positive number"
            )
        volumes[str(entry.get("name"))] = float(value)
    return volumes


def run_columns(
    spec: CalibrationSpec,
    store: Path,
    key: str,
    statistics: Sequence[str],
    *,
    reducer_identity: str | None = None,
) -> RunColumns:
    """One stored run's columns of the named statistics: its reduction under the spec's reducer
    set, through each statistic's column transform (and its optional ``floored_columns``, given
    the volume the reduction document records for the statistic; never back-computed from a
    filled bin), for any stored run, whether or not a row of a named set lists it. The caller
    holds the store lock. Scores, consistency labels, checks and rescores read runs through it.

    Args:
        spec: The loaded calibration spec.
        store: The run store (normally ``spec.store``).
        key: The run key.
        statistics: The names of spec statistics, none repeated.
        reducer_identity: The spec's reducer-set identity, when the caller has computed it (it
            is computed when None).

    Raises:
        TrainingError: If the run is not stored, its latest attempt did not pass Mimic's checks
            (the store's reuse rule: ``verified``, or ``failed`` only by a reduction), it has no
            reduction under the reducer-set identity, a statistic is unknown, repeated, has no
            column transform or no stored result, or a recorded volume is not a positive number.
        ExtensionError: If a column transform breaks its contract.
    """
    store = Path(store)
    names = [str(name) for name in statistics]
    if len(set(names)) != len(names):
        raise TrainingError(f"statistics {names} name one more than once")
    by_name = {statistic.name: statistic for statistic in spec.statistics}
    unknown = [name for name in names if name not in by_name]
    if unknown:
        raise TrainingError(f"{spec.source}: statistic(s) {unknown} are not the spec's")
    if reducer_identity is None:
        try:
            reducer_identity = reducer_set_identity(spec, load_mimic_helpers(spec.repo_root))
        except StatisticError as exc:
            raise TrainingError(str(exc)) from exc
    record = read_record(store, key)
    if record is None:
        raise TrainingError(f"{store}: no stored run {key}")
    passed, status = _run_passed(store, key, record)
    if not passed:
        if status is not None and status.startswith(MALFORMED_RECORD):
            raise TrainingError(f"run {key}: {status}")
        raise TrainingError(f"run {key}: not verified (latest attempt {status})")
    document = _reduction(store, key, reducer_identity)
    if document is None:
        raise TrainingError(f"run {key}: {NO_REDUCTION} {reducer_identity}")
    where = str(store / RUNS / key / REDUCTIONS / f"{reducer_identity}.json")
    volumes = _recorded_volumes(document, where)
    columns: dict[str, tuple[Column, ...]] = {}
    floored: dict[str, tuple[Column, ...] | None] = {}
    for name in names:
        statistic = by_name[name]
        stored = document["statistics"].get(name)
        if not isinstance(stored, dict):
            raise TrainingError(f"{where}: no stored result for statistic {name!r}")
        columns[name] = tuple(statistic_columns_of(spec, statistic, stored))
        answer = statistic_floored_columns_of(spec, statistic, stored, volumes.get(name))
        floored[name] = None if answer is None else tuple(answer)
    return RunColumns(
        key=key,
        reducer_set_identity=reducer_identity,
        statistics=columns,
        floored=floored,
        volumes={name: volumes.get(name) for name in names},
    )
