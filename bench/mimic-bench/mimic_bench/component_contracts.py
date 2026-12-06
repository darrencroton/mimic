"""The observation-side and training-side component contracts.

:mod:`mimic_bench.extensions` holds the registry, the extension loader and the reduction-side
contracts (statistic kinds), and is hashed into the reducer-set identity. This module holds the
contracts of the components that compare a statistic with a target and turn its reductions into
training columns: target kinds, target columns, error models, the capability data a target hands
an error model, target functions and column transforms. It is not hashed into the reducer-set
identity, so a change here, or in a component written against it, never invalidates a stored
reduction; such components live in their own extension files (the file-split rule of
:mod:`mimic_bench.extensions`).

The target-kind contract
------------------------

A statistic may name a ``target``: what its values are compared with. The block's ``kind`` names a
registered target kind; without ``kind`` the registry's single default target kind is used. A
statistic without a target is still reduced (its bin edges are then declared in model coordinates)
but cannot be compared with anything. A target kind (:class:`TargetKind`) has these attributes
(:data:`mimic_bench.extensions.TARGET_KIND_ATTRIBUTES`):

* ``name``: the kind's name, the value of a target's ``kind`` key;
* ``default``: a boolean; True for at most one registered target kind;
* ``provides(target) -> frozenset[str]``: the capabilities (:data:`TABLE_ROWS`,
  :data:`TABLE_OBJECTS`) this parsed target can hand an error model; an error model whose
  ``requires`` it does not hold is refused for it;
* ``parse(entry, needs, definition, ctx) -> target``: validate the target block (every key but
  ``kind``) and return the parsed target, a frozen value. ``needs`` is the statistic kind's
  :class:`~mimic_bench.extensions.TargetNeeds`, which a target reads instead of the statistic
  kind's name; ``definition`` is the statistic's parsed definition, opaque to the target; ``ctx``
  is a :class:`TargetParseContext`, whose ``refuse`` raises the spec loader's
  ``CalibrationSpecError`` naming the file and dotted key;
* ``model_coordinate(target, values, ctx)``: the statistic's declared bin coordinates (its
  declared edges) in the model's coordinates, a tuple of floats; ``ctx`` is a
  :class:`CoordinateContext`. The result enters the reducer-set identity (as the statistic's
  model-space edges), so a change to this method shows in the identity although target-kind code
  is not hashed;
* ``observed(target, target_columns, error_model) -> Observed``: per :class:`TargetColumn` (in
  the order given), the target value in the statistic's output space
  (:attr:`~mimic_bench.extensions.TargetNeeds.value_scale`), its sigma from the error model and the
  provenance (:class:`Observed`). ``error_model`` is an :class:`ErrorModelUse`; the kind builds
  the capability data its ``requires`` names (each one the kind ``provides`` for the target) and
  calls ``error_model.sigma(data, target_columns)``. A value or sigma it cannot give is NaN, with
  a note saying why (:attr:`ObservedColumn.note`); an input it cannot serve at all is refused by
  raising :class:`ObservedError`. It must be pure, as every component method.

A target kind may also have one optional capability, :data:`OBSERVED_ROWS` (found by attribute;
the core never asks a target kind by its name):

* ``observed_rows(target, target_columns, error_model) -> ObservedRows``: per
  :class:`TargetColumn` (in the order given), a tuple of :class:`ObservedColumn`, one per table row
  matched to the column (one for a column matched to one row), each row's value and sigma computed
  exactly as for a column matched to that row alone, its provenance naming the row
  (:class:`ObservedRows`). It serves a held-back check, where a column matched to several rows
  (each snapshot to every survey's row holding its redshift, say) is compared row by row, the rows
  never combined (``mimic_bench.fit_definition.load_check_definition``); a fit never uses it. A
  target kind without it serves a check only through ``observed``, where such a column has no
  value. It must be pure.

A target kind may also have the optional capability :data:`NEEDS_SPEC` (found by attribute): a kind
with a true ``needs_spec`` is called as ``observed(target, columns, error_model, spec=spec)``, with
the loaded calibration spec, for a target read from the spec's run store; every other kind is
called as ``observed(target, columns, error_model)``.

A parsed target (what ``parse`` returns) is a frozen value with three attributes the core reads
(:class:`ParsedTarget`): ``table_columns``, ``files`` and ``components``.

Error models
------------

An error model (:class:`ErrorModel`) gives each column of a statistic its sigma, from what a target
hands it. It is registered under a unique name (a fit definition's ``error_model.kind``) and has
these attributes (:data:`mimic_bench.extensions.ERROR_MODEL_ATTRIBUTES`):

* ``name``: its name;
* ``requires``: the capabilities (a frozenset of :data:`TABLE_ROWS` and
  :data:`TABLE_OBJECTS`) it needs a target to provide; empty for one that reads no table;
* ``scales``: the ``(table scale, output scale)`` pairs it supports, a frozenset. The table scale
  is the scale of the table cells it reads (``linear`` or ``log10``, the scale of their declared
  conversion), or None for a model that reads none; the output scale is the statistic's
  :attr:`~mimic_bench.extensions.TargetNeeds.value_scale`;
* ``parse(entry, target, ctx) -> model``: validate the fit definition's ``error_model`` block (every
  key but ``kind``) for one statistic's parsed target and return the parsed model, a frozen value
  with the attributes of :class:`ParsedErrorModel` (``table_scale``, ``provenance``). ``ctx`` is an
  :class:`ErrorModelParseContext`: its ``refuse`` raises the fit-definition loader's error naming
  the file and dotted key, and its ``column`` (by name) and ``role`` (by role) resolve a table
  column the target declares (a column the target does not declare is refused, naming both). A
  model resolves by ``column`` every table column it makes its sigma from (its error columns; a
  median's value column), and only those (``role`` is a lookup, not recorded): the core records
  their scales, and refuses a model whose ``table_scale`` is not their one scale (or None when it
  resolved none);
* ``sigma(model, data, target_columns) -> numpy array``: one sigma per target column, in the
  statistic's output space; ``data`` maps each capability of ``requires`` to its data
  (:class:`TableRows` for ``table_rows``, :class:`TableObjects` for ``table_objects``). A sigma it
  cannot give (a sparse bin, a missing table error) is NaN; an input it must not use (a negative
  error magnitude) is refused by raising :class:`ObservedError`.

Compatibility is decided by the core from these attributes only, never from a name: an error model
whose ``requires`` the target does not ``provide`` is refused, and so is one whose table scale (the
one scale of the columns it resolved, which must equal its parsed ``table_scale``) paired with the
statistic's output scale is not in its ``scales``; each refusal names both components.

The capability data
-------------------

``table_rows`` (:data:`TABLE_ROWS`): for a table holding one row per column, :class:`TableRows`:
per target column, the matched row indices and each declared table column's converted cells
(:class:`TableCells`: the value ``y``, the coordinate ``x``, ``err``, ``err_low``, ``err_high`` and
every further column the target declares, each converted by its role's declared conversion, with
its scale). ``table_objects`` (:data:`TABLE_OBJECTS`): for a table holding one row per object,
:class:`TableObjects`: the converted per-object x and y arrays with their scales, the declared and
model-space bin edges and ``min_count``, the fewest objects a bin needs (a statistic kind whose
:class:`~mimic_bench.extensions.TargetNeeds` has ``rows: objects`` gives its definition a
``min_count`` attribute, which a table target reads).

Target functions
----------------

A target function (:class:`TargetFunction`) is a callable registered under a name
(:meth:`mimic_bench.extensions.Registry.register_target_function`), which an analytic target names.
It is called as ``function(centres, snapshots, redshifts, **params)``: ``centres`` the statistic's
model-space column centres (a float64 array, one per bin) or None for snapshot columns,
``snapshots`` and ``redshifts`` the statistic's snapshots and their redshifts (tuples, in spec
order), and ``params`` the target's declared parameters. It returns one target value per column in
the statistic's output space, and must be pure.

A statistic's columns are named by one function, :func:`target_columns`, and nowhere else: the
target side and the column transforms both receive its output, so their labels agree.

Column transforms
-----------------

A column transform (:class:`ColumnTransform`) turns one run's stored reduction of a statistic into
the statistic's training columns: one value and one noise variance per column, in the statistic's
output space (:attr:`~mimic_bench.extensions.TargetNeeds.value_scale`). It is registered under the
name of the statistic kind it serves
(:meth:`mimic_bench.extensions.Registry.register_column_transform`), one per kind (the registry
refuses a second), and has one attribute
(:data:`mimic_bench.extensions.COLUMN_TRANSFORM_ATTRIBUTES`):

* ``columns(definition, reduction, target_columns) -> Sequence[Column]``: ``definition`` is the
  statistic's parsed definition (its kind's ``parse``); ``reduction`` is the mapping the kind's
  ``reduce`` returned for one run, as the store holds it (read back from JSON, so arrays are lists
  and a NaN is None: :func:`stored_floats` reads such a list); ``target_columns`` is
  :func:`target_columns` of the statistic. It returns one :class:`Column` per target column, in
  the same order, each the target column with only ``y`` and ``variance`` attached
  (:func:`column_of`): the core refuses an answer whose columns differ from the target columns in
  number, order, label, statistic, group, centre or snapshot. ``y`` is the run's value, NaN where
  the run has none (an empty bin, a zero sum); ``variance`` is its noise variance in output units
  squared, which must be finite and non-negative wherever ``y`` is finite (the core refuses
  otherwise) and is ignored where ``y`` is NaN. The core floors every variance at its own floor
  (``mimic_bench.training.VARIANCE_FLOOR``) and counts what it floored, so a transform gives the
  formula's value (zero included). It must be pure.

A transform may also have two optional capabilities, :data:`FLOORED_COLUMNS` and :data:`COUNTS`
(each found by attribute; the core never asks a transform by its kind's name):

* ``floored_columns(definition, reduction, target_columns, volume) -> Sequence[Column]``: the
  same columns as ``columns``, but with each column that has no value there (an empty bin) given
  the value its statistic takes with its count floored at 1, as the count noise model floors it
  (design entry D4: "a model bin with zero galaxies is scored with the count floored at 1"), with
  its variance; a column it cannot floor stays NaN. ``volume`` is the statistic's volume as the
  stored reduction document records it under its top-level ``definition`` (the entry of
  ``definition.statistics`` with the statistic's name, its ``volume.value``), or None when the
  document records none (the transform then floors nothing that needs it). The core
  (``mimic_bench.training.run_columns``) checks the answer as it checks ``columns``, reads it only
  where ``columns`` gave NaN, and floors its variances as it floors theirs. Scores and
  consistency tests use it (``mimic_bench.scoring``); training uses it only when asked to floor
  empty values (``mimic_bench.training.TrainingOptions``). It must be pure.
* ``counts(definition, reduction, target_columns) -> Sequence[float]``: the count of objects
  behind each target column, in the same order, a non-negative number, or NaN where it is unknown.
  The core (``mimic_bench.training.training_data``) refuses an answer of another length or holding
  anything else, and reports each sparse column's counts over the training rows so that a stored
  pilot set shows whether a design will contain the objects. It must be pure.

A statistic whose kind has no column transform cannot be emulated: training refuses it, naming the
statistic. Transforms are not hashed into the reducer-set identity (a change to a variance formula
never forces a new Mimic run); they are hashed into the training identity
(``mimic_bench.training``) instead, so an emulator records which formulas made its data.

Usage:
    columns = target_columns(spec.statistics[0])
    [column.label for column in columns]
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping, NoReturn, Protocol, Sequence

import numpy as np
from mimic_bench.extensions import ExtensionError, ParseContext, TargetNeeds

LABEL_FORMAT = "%.6g"
"""How each declared edge is written in a bin column's label."""

FLOORED_COLUMNS = "floored_columns"
"""The optional capability of a column transform: the columns with each empty one floored (see
the module docstring)."""

COUNTS = "counts"
"""The optional capability of a column transform: the count of objects behind each column (see the
module docstring)."""

OBSERVED_ROWS = "observed_rows"
"""The optional capability of a target kind: each column's observed value per matched table row
(see the module docstring)."""

NEEDS_SPEC = "needs_spec"
"""The optional capability of a target kind: ``observed`` is also given the calibration spec (see
the module docstring)."""

TABLE_ROWS = "table_rows"
"""The capability of a table holding one row per column: :class:`TableRows`."""

TABLE_OBJECTS = "table_objects"
"""The capability of a table holding one row per object: :class:`TableObjects`."""

TABLE_SCALES = ("linear", "log10")
"""The scales of a table's value or error cells (a coordinate cell has none)."""


class ObservedError(ValueError):
    """An input a target kind's ``observed``, or an error model's ``sigma`` it calls, cannot serve
    (a log10 value for a linear output space, a negative error magnitude); the fit-definition
    loader reports it as a refusal naming the file and the statistic."""


@dataclass(frozen=True)
class CoordinateContext:
    """What a target kind's ``model_coordinate`` receives.

    Attributes:
        hubble_h: The simulation's ``hubble_h``.
    """

    hubble_h: float


class TargetParseContext(ParseContext, Protocol):
    """What a target kind's ``parse`` receives: the statistic-entry helpers of
    :class:`~mimic_bench.extensions.ParseContext`, with keys relative to the ``target`` block, and
    what the target needs of the statistic.

    Attributes:
        path: The dotted key of the target block, for example ``statistics[0].target``.
        statistic_path: The dotted key of the statistic's entry, for example ``statistics[0]``.
        repo_root: The repository root the spec is loaded against.
        hubble_h: The simulation's ``hubble_h``.
        statistic_snapshots: The statistic's snapshots, in spec order.
        statistic_redshifts: Each snapshot's redshift, in the same order.
        declared_edges: The statistic's declared bin edges, or None.
    """

    statistic_path: str
    repo_root: Path
    hubble_h: float
    statistic_snapshots: tuple[int, ...]
    statistic_redshifts: tuple[float, ...]
    declared_edges: tuple[float, ...] | None

    def refuse_edges(self, index: int | None, message: str) -> NoReturn:
        """Refuse the statistic's declared edges (edge ``index``, or all of them when None),
        under the key the statistic kind read them from."""

    def target_function(self, value: Any, key: str) -> tuple[str, Callable[..., Any]]:
        """The name and callable of the target function ``value`` names, refused under ``key``
        unless the spec's registry holds it."""


@dataclass(frozen=True)
class TableColumn:
    """A table column a parsed target declares, as an error model resolves it.

    Attributes:
        name: The table column.
        role: The role naming it (``x``, ``y``, ``err``, ``err_low``, ``err_high``), or
            ``columns.<name>`` for a further column.
        scale: ``linear`` or ``log10`` for a value or error column; None for the coordinate.
    """

    name: str
    role: str
    scale: str | None


class ParsedTarget(Protocol):
    """What the core reads of a parsed target (a target kind's ``parse`` result).

    Attributes:
        table_columns: Each table column the target declares (by a role or as a further column)
            to its :class:`TableColumn`; empty for a target that reads no table.
        files: ``(path, sha256)`` of each file the target read, the path relative to the
            repository root, the digest of the bytes read; empty for a target that reads none.
        components: ``(component type, name)`` of each registered component the target calls
            beyond its own kind (an analytic target's target function), so the fit-definition
            identity can hash the file that registered it.
    """

    table_columns: Mapping[str, TableColumn]
    files: tuple[tuple[str, str], ...]
    components: tuple[tuple[str, str], ...]


class TargetKind(Protocol):
    """A target kind: the contract in the module docstring, attribute by attribute."""

    name: str
    default: bool

    def provides(self, target: Any) -> frozenset[str]:
        """The capabilities this parsed target can hand an error model."""

    def parse(
        self,
        entry: Mapping[str, Any],
        needs: TargetNeeds,
        definition: Any,
        ctx: TargetParseContext,
    ) -> Any:
        """The parsed target of one statistic."""

    def model_coordinate(
        self, target: Any, values: tuple[float, ...], ctx: CoordinateContext
    ) -> tuple[float, ...]:
        """Declared coordinates in model space."""

    def observed(
        self, target: Any, target_columns: tuple[TargetColumn, ...], error_model: ErrorModelUse
    ) -> Observed:
        """Per target column: the target value, its sigma and the provenance."""


class RowsTargetKind(TargetKind, Protocol):
    """A target kind with the optional :data:`OBSERVED_ROWS` capability."""

    def observed_rows(
        self, target: Any, target_columns: tuple[TargetColumn, ...], error_model: ErrorModelUse
    ) -> ObservedRows:
        """Per target column: one observed value per matched table row."""


@dataclass(frozen=True)
class TargetColumn:
    """One column of a statistic, as :func:`target_columns` names it.

    Attributes:
        label: Unique within its statistic: ``"[lo, hi)"`` of the bin's declared edges, each
            written with :data:`LABEL_FORMAT`, for a bin; ``"snapNNN"`` for a snapshot.
        statistic: The statistic's name.
        group: The validation group: the statistic's name.
        centre: The bin's centre in declared coordinates (the mean of its two edges), or None for
            a snapshot column.
        snapshot: The snapshot of a snapshot column, or None for a bin.
    """

    label: str
    statistic: str
    group: str
    centre: float | None
    snapshot: int | None


@dataclass(frozen=True)
class Column(TargetColumn):
    """A :class:`TargetColumn` with one run's training value and its noise variance.

    Attributes:
        y: The value in the statistic's output space (NaN where the run has none).
        variance: Its noise variance, in output units squared.
    """

    y: float
    variance: float


def column_of(target_column: TargetColumn, y: float, variance: float) -> Column:
    """``target_column`` with a run's value ``y`` and noise variance ``variance`` attached: what a
    column transform returns per target column."""
    return Column(
        label=target_column.label,
        statistic=target_column.statistic,
        group=target_column.group,
        centre=target_column.centre,
        snapshot=target_column.snapshot,
        y=float(y),
        variance=float(variance),
    )


def stored_floats(values: Any, count: int | None = None) -> np.ndarray:
    """A stored reduction's list of numbers as a float64 array, each None (a NaN the store wrote
    as JSON null) as NaN.

    Args:
        values: A list of numbers or None (or a number, read as one element).
        count: The length it must have, or None for any.

    Raises:
        ValueError: If ``values`` is not numbers and None, or its length is not ``count``.
    """
    items = values if isinstance(values, (list, tuple, np.ndarray)) else [values]
    numbers = []
    for item in items:
        if item is None:
            numbers.append(np.nan)
        elif isinstance(item, (bool, np.bool_)) or not isinstance(item, (int, float, np.number)):
            raise ValueError(f"a stored value {item!r} is not a number or null")
        else:
            numbers.append(float(item))
    array = np.asarray(numbers, dtype=np.float64)
    if count is not None and array.size != count:
        raise ValueError(f"{array.size} stored values for {count} columns")
    return array


class ColumnTransform(Protocol):
    """A column transform: the contract in the module docstring."""

    def columns(
        self,
        definition: Any,
        reduction: Mapping[str, Any],
        target_columns: tuple[TargetColumn, ...],
    ) -> Sequence[Column]:
        """One :class:`Column` per target column, in order: the run's value and noise variance."""


class FlooredColumnTransform(ColumnTransform, Protocol):
    """A column transform with the optional :data:`FLOORED_COLUMNS` capability."""

    def floored_columns(
        self,
        definition: Any,
        reduction: Mapping[str, Any],
        target_columns: tuple[TargetColumn, ...],
        volume: float | None,
    ) -> Sequence[Column]:
        """The columns, each empty one given its value with its count floored at 1 (NaN where it
        cannot be floored)."""


class CountedColumnTransform(ColumnTransform, Protocol):
    """A column transform with the optional :data:`COUNTS` capability."""

    def counts(
        self,
        definition: Any,
        reduction: Mapping[str, Any],
        target_columns: tuple[TargetColumn, ...],
    ) -> Sequence[float]:
        """The count of objects behind each target column, in order (NaN where unknown)."""


def target_columns(statistic: Any) -> tuple[TargetColumn, ...]:
    """The columns of a loaded statistic, in order: one per declared bin when its
    :class:`~mimic_bench.extensions.TargetNeeds` layout is ``bins``, one per snapshot (in spec
    order) when it is ``snapshots``.

    Args:
        statistic: A :class:`mimic_bench.calibration_spec.Statistic`: its ``name``, ``needs``,
            ``edges`` (the kind's declared edges) and ``snapshots`` are read.

    Raises:
        ExtensionError: If a bins layout has no edges, or two labels coincide (two bins whose
            edges agree to :data:`LABEL_FORMAT`).
    """
    name = statistic.name
    if statistic.needs.layout == "bins":
        edges = statistic.edges
        if edges is None:
            raise ExtensionError(f"statistic {name!r}: a bins layout without declared edges")
        columns = tuple(
            TargetColumn(
                label=f"[{LABEL_FORMAT % low}, {LABEL_FORMAT % high})",
                statistic=name,
                group=name,
                centre=0.5 * (low + high),
                snapshot=None,
            )
            for low, high in zip(edges[:-1], edges[1:], strict=True)
        )
    else:
        columns = tuple(
            TargetColumn(f"snap{snapshot:03d}", name, name, None, snapshot)
            for snapshot in statistic.snapshots
        )
    labels = [column.label for column in columns]
    repeated = sorted({label for label in labels if labels.count(label) > 1})
    if repeated:
        raise ExtensionError(f"statistic {name!r}: column label(s) {repeated} are not unique")
    return columns


@dataclass(frozen=True)
class TableCells:
    """One declared table column's converted cells for one target column.

    Attributes:
        column: The table column.
        role: The role naming it, as :attr:`TableColumn.role`.
        scale: Its scale, as :attr:`TableColumn.scale`.
        values: The converted cell of each matched row, in row order (NaN for an empty cell).
    """

    column: str
    role: str
    scale: str | None
    values: tuple[float, ...]


@dataclass(frozen=True)
class TableRowsColumn:
    """The rows of a one-row-per-column table matched to one target column.

    Attributes:
        label: The target column's label.
        rows: The 0-based data rows matched to it: one, or none or several, which leave the column
            without a value (a bin's row is the one whose coordinate falls in its declared edges).
        value: The value column's (``y``) cells.
        cells: Every declared table column's cells, by table column.
    """

    label: str
    rows: tuple[int, ...]
    value: TableCells
    cells: Mapping[str, TableCells]


@dataclass(frozen=True)
class TableRows:
    """The ``table_rows`` capability data.

    Attributes:
        table: The table's stem.
        columns: One entry per target column, in the order of the target columns given.
    """

    table: str
    columns: tuple[TableRowsColumn, ...]


@dataclass(frozen=True)
class TableObjects:
    """The ``table_objects`` capability data.

    Attributes:
        table: The table's stem.
        rows: The 0-based data rows of the objects, in table order.
        x: The converted coordinate of each object (read-only float64), in model coordinates.
        y: The converted value of each object (read-only float64).
        x_scale: None: the coordinate has no scale.
        y_scale: ``linear`` or ``log10``: the scale of :attr:`y`.
        declared_edges: The statistic's bin edges as declared.
        model_edges: The same edges in model coordinates (the bins :attr:`x` falls in).
        min_count: The fewest objects a bin needs (the statistic definition's ``min_count``).
    """

    table: str
    rows: tuple[int, ...]
    x: np.ndarray = field(compare=False)
    y: np.ndarray = field(compare=False)
    x_scale: str | None
    y_scale: str
    declared_edges: tuple[float, ...]
    model_edges: tuple[float, ...]
    min_count: int


class TargetFunction(Protocol):
    """A target function: the contract in the module docstring."""

    def __call__(
        self,
        centres: np.ndarray | None,
        snapshots: tuple[int, ...],
        redshifts: tuple[float, ...],
        **params: Any,
    ) -> Sequence[float]:
        """One target value per column, in the statistic's output space."""


class ParsedErrorModel(Protocol):
    """What the core reads of a parsed error model (an error model's ``parse`` result).

    Attributes:
        table_scale: The scale of the table cells its ``sigma`` reads, or None when it reads none.
        provenance: How its sigma is made, as canonical JSON-able data (mappings with string keys,
            lists, strings, finite numbers, booleans, None): its parameters, the columns it
            reads, and, for an assumed error, ``assumed: true`` with its label.
    """

    table_scale: str | None
    provenance: Mapping[str, Any]


class ErrorModelParseContext(Protocol):
    """What an error model's ``parse`` receives. Every ``key`` is relative to the ``error_model``
    block; a refusal names the fit-definition file and the full dotted key.

    Attributes:
        path: The dotted key of the block, for example ``statistics[0].error_model``.
        statistic: The statistic's name.
        output_scale: The statistic's output scale (its ``TargetNeeds.value_scale``).
        column_labels: The labels of every target column of the statistic, masked or not.
    """

    path: str
    statistic: str
    output_scale: str
    column_labels: tuple[str, ...]

    def refuse(self, key: str, message: str) -> NoReturn:
        """Raise the loader's error naming the file and ``path.key``."""

    def check_keys(
        self, entry: Mapping[str, Any], required: Sequence[str], optional: Sequence[str] = ()
    ) -> None:
        """Refuse a key of ``entry`` that is neither required nor optional, then a missing one."""

    def number(self, value: Any, key: str) -> float:
        """``value`` if it is a finite number (not a boolean)."""

    def integer(self, value: Any, key: str, *, minimum: int) -> int:
        """``value`` if it is an integer of at least ``minimum``."""

    def sequence(self, value: Any, key: str) -> list:
        """``value`` if it is a non-empty list."""

    def one_line(self, value: Any, key: str) -> str:
        """``value`` if it is a non-empty, single-line string."""

    def column(self, value: Any, key: str) -> TableColumn:
        """The table column ``value`` names, refused under ``key`` unless the target declares it
        (naming the column and the target's declared columns); recorded as a column the model
        makes its sigma from, whose scale is its table scale."""

    def role(self, role: str) -> TableColumn | None:
        """The table column the target names with ``role``, or None (a lookup, not recorded)."""


class ErrorModel(Protocol):
    """An error model: the contract in the module docstring, attribute by attribute."""

    name: str
    requires: frozenset[str]
    scales: frozenset[tuple[str | None, str]]

    def parse(self, entry: Mapping[str, Any], target: Any, ctx: ErrorModelParseContext) -> Any:
        """The parsed model, a :class:`ParsedErrorModel`."""

    def sigma(
        self, model: Any, data: Mapping[str, Any], target_columns: tuple[TargetColumn, ...]
    ) -> np.ndarray:
        """One sigma per target column, in the statistic's output space."""


@dataclass(frozen=True)
class ErrorModelUse:
    """An error model parsed for one statistic of a fit definition: what a target kind's
    ``observed`` receives.

    Attributes:
        name: The error model's registered name.
        source: The file that registered it (a built-in module's name or an extension file).
        component: The registered :class:`ErrorModel`.
        model: Its parsed model (a :class:`ParsedErrorModel`).
    """

    name: str
    source: str
    component: Any = field(compare=False, repr=False)
    model: Any

    @property
    def requires(self) -> frozenset[str]:
        """The capabilities the error model needs."""
        return frozenset(self.component.requires)

    @property
    def provenance(self) -> dict[str, Any]:
        """The error model's name and its parsed model's provenance (a ``name`` key in the
        parsed provenance gives way to the registered name)."""
        return {**dict(self.model.provenance), "name": self.name}

    def sigma(
        self, data: Mapping[str, Any], target_columns: tuple[TargetColumn, ...]
    ) -> np.ndarray:
        """The error model's sigma per target column, checked against its contract.

        Raises:
            ExtensionError: Naming the model and its source, if ``data`` does not hold exactly the
                capabilities it requires, or the answer is not one number per column.
        """
        if set(data) != set(self.requires):
            raise ExtensionError(
                f"error model {self.name!r} ({self.source}) requires {sorted(self.requires)} but "
                f"was handed {sorted(data)}"
            )
        result = self.component.sigma(self.model, data, tuple(target_columns))
        try:
            sigma = np.asarray(result, dtype=np.float64)
        except (TypeError, ValueError):
            sigma = None
        if sigma is None or sigma.shape != (len(target_columns),):
            raise ExtensionError(
                f"error model {self.name!r} ({self.source}): sigma() gave {result!r}; it must give "
                f"one number per target column ({len(target_columns)})"
            )
        return sigma


@dataclass(frozen=True)
class ObservedColumn:
    """One target column's observed value.

    Attributes:
        column: The target column.
        value: The target value in the statistic's output space (NaN when there is none).
        sigma: Its sigma from the error model, in the same space (NaN when there is none).
        provenance: Where both come from, canonical JSON-able data: the target's provenance (its
            kind; the table and this column's rows, or the function, params and label) and the
            error model's.
        note: Why the value or sigma is NaN, or None.
    """

    column: TargetColumn
    value: float
    sigma: float
    provenance: Mapping[str, Any]
    note: str | None


@dataclass(frozen=True)
class Observed:
    """What a target kind's ``observed`` returns.

    Attributes:
        columns: One :class:`ObservedColumn` per target column, in the order given.
        notes: Statistic-level reports, for example how many non-positive linear values became
            NaN in a log10 output space.
    """

    columns: tuple[ObservedColumn, ...]
    notes: tuple[str, ...]


@dataclass(frozen=True)
class ObservedRows:
    """What a target kind's optional ``observed_rows`` returns.

    Attributes:
        columns: One tuple per target column, in the order given, of one :class:`ObservedColumn`
            per table row matched to it (each with that column), in the match's row order: the
            row's value and sigma as for a column matched to that row alone, the provenance naming
            the row.
        notes: Statistic-level reports, as :attr:`Observed.notes`.
    """

    columns: tuple[tuple[ObservedColumn, ...], ...]
    notes: tuple[str, ...]


def canonical_json(value: Any) -> str:
    """``value`` as canonical JSON: sorted keys, no spaces, NaN and infinity refused.

    Raises:
        ValueError: If ``value`` is not JSON-able or holds a non-finite number.
    """
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
