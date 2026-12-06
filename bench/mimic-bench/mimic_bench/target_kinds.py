"""The built-in target kinds: ``table``, a statistic compared with an observation table,
``analytic``, a statistic compared with a registered function's prediction, and ``model_run``, a
statistic compared with a stored run's own values.

A target kind (:class:`mimic_bench.component_contracts.TargetKind`) is registered by
:func:`register`, which :mod:`mimic_bench.builtin_components` calls for every spec load. ``table``
is the default target kind: a ``target`` block without ``kind`` is a table.

The ``table`` target
--------------------

The ``table`` target reads ``observations/<table>.csv`` and its sidecar with
``mimic_observations.read_table`` and is driven by the statistic's
:class:`~mimic_bench.extensions.TargetNeeds`, never by its kind's name:

* the roles: a ``bins`` layout names ``x`` (the bin coordinate) and ``y``; a ``snapshots`` layout
  names only ``y`` and matches its rows to each snapshot through ``matches``, which only it takes.
  Either may name ``err``, or ``err_low`` and ``err_high`` together, and selects the rows of one
  sample of a table holding several with ``label_column`` and ``label`` (to
  :data:`LABEL_TOLERANCE`);
* the rows: for ``bins`` with ``one_per_column``, the declared edges are checked against the
  table's bin centres (sorted ascending): the inner edges are the midpoints of adjacent centres,
  the outer edges mirror the nearest centre by half its gap, and each bin holds exactly one centre,
  all to :data:`BIN_TOLERANCE` in the table's own coordinates (every conversion is an affine and
  increasing map, so the same holds after it); for ``bins`` with ``objects`` the table holds one
  row per object; for ``snapshots`` with ``one_per_column`` each snapshot's ``matches`` entry names
  its rows, each row's ``[z_min, z_max]`` holding the snapshot's redshift unless the match carries
  its own ``window`` holding both. A ``snapshots`` layout with ``objects`` is refused;
* the comparison window: ``comparison_window: [z_low, z_high]`` must hold every snapshot's
  redshift;
* the conversions: ``conversion`` gives one entry per role named, and no other. Each entry is
  ``{function, h_power, table_h?, imf_shift_dex?, note?}`` with a function of
  :data:`CONVERSION_FUNCTIONS` but ``none``, or ``{function: none, note, scale}``. Every value or
  error role (``y``, ``err``, ``err_low``, ``err_high``) and every further column has a scale
  (:attr:`Conversion.scale`): ``linear`` for ``convert_density``, ``log10`` for
  ``convert_log_density`` or ``convert_log_mass``, and, for ``none``, the required ``scale:
  linear | log10``. The coordinate role ``x`` takes no ``scale``. An error column (``err``,
  ``err_low``, ``err_high`` or a ``columns`` entry) is a difference of values, which a log
  function's shift (:data:`LOG_FUNCTIONS`) does not convert, so one given a log function is
  refused; ``none`` and ``convert_density`` are accepted;
* further columns: the optional ``columns: {<column>: <conversion entry>}`` declares further table
  columns (error columns an error model reads), each converted as a role is, ``scale`` required
  for ``none``; a column already named by a role is refused;
* the model coordinate: the declared edges go through the ``x`` conversion at the simulation's
  ``hubble_h`` (a ``none`` conversion leaves them as declared; a conversion that is not a log10
  one cannot convert log10 edges and is refused).

Each conversion is checked in two layers, in this order:

1. the sidecar check: a conversion whose ``h_power`` differs from the column's numeric sidecar
   ``h_power``, or ``function: none`` on a column whose sidecar ``h_power`` is a non-zero number,
   is refused;
2. the witnesses: for every converted column, one table cell with its expected converted value,
   which the loader recomputes at the simulation's ``hubble_h`` and refuses unless it agrees to
   :data:`WITNESS_TOLERANCE` (absolute for a log function, relative for a linear one).

``function: none`` takes only a ``note`` and, for a value or error column, the required
``scale`` (``x`` takes none); ``convert_density`` takes no IMF shift; ``table_h`` is required when
the sidecar does not state one; a witness of a ``none`` column, or a second witness of one column,
is refused.

What it provides and observes. A table target holding one row per column provides
``table_rows``; one holding one row per object provides ``table_objects`` (a statistic whose rows
are objects gives its definition ``min_count``, which the target reads when it is parsed). Its
``observed`` gives, per target column:

* one row per column: the converted ``y`` cell of the column's row: for a bin, the row (of the rows
  the statistic uses) whose coordinate, in the declared coordinates, falls in the bin's declared
  edges ``[lo, hi)`` (the last bin closed, as the reducers bin), which the edge check at parse
  makes exactly one; for a snapshot, the rows of its match. A column matched to no row or to
  several has no single value: NaN, with a note;
* one row per object: the median of the converted ``y`` of the objects whose converted ``x`` falls
  in the bin of the model-space edges (``mimic_observations.binned_median``, as the model side
  bins), NaN where the bin holds fewer than ``min_count``.

It also has the optional ``observed_rows`` capability
(:data:`~mimic_bench.component_contracts.OBSERVED_ROWS`), which a held-back check uses: per column,
one observed value per matched row, each computed exactly as for a column matched to that row alone
(the one-row path above with the match narrowed to the row), its provenance naming the row; a table
of objects gives one point per bin, its ``observed`` value. So a snapshot matched to several rows
gives several points, never one combined value.

A ``linear`` value goes to a ``log10`` output space by log10, a non-positive value giving NaN
(counted, and reported in :attr:`~mimic_bench.component_contracts.Observed.notes`); a value whose
scale is the output space's is left as it is; a ``log10`` value with a ``linear`` output space is
refused (:class:`~mimic_bench.component_contracts.ObservedError`). The provenance names the kind,
the table and every key of the target block as parsed, and each column's rows.

The ``analytic`` target
-----------------------

``{kind: analytic, function, params, label, note}``, all required: ``function`` names a target
function registered in the spec's registry (by an extension file's ``register``; an unregistered
name is refused); ``params`` maps each of its keyword parameters (an identifier other than
``centres``, ``snapshots`` and ``redshifts``) to a finite number, a string or a boolean; ``label``
names the result (a fitting formula, a theoretical prediction) and ``note`` says where it comes
from, each one line. The function is called as ``function(centres, snapshots, redshifts,
**params)`` (:class:`~mimic_bench.component_contracts.TargetFunction`) with the statistic's
model-space column centres, or None for snapshot columns, its snapshots and their redshifts, and
returns one value per column in the statistic's output space. A statistic with an analytic target
declares its edges in model coordinates: ``model_coordinate`` is the identity. ``analytic``
provides no capability, so only an error model requiring none (an assumed error, its declared
tolerance) can serve it. Its provenance is the function, its params, the label and the note.

The ``model_run`` target
------------------------

``{kind: model_run, run, store}``: ``run`` is a run key (64 lowercase hex characters) and ``store``,
optional, the absolute directory of the run store holding it (the spec's own store when absent).
Parsing reads no store. When the fit definition is loaded, each column's value is the run's training
value (:func:`mimic_bench.training.run_columns`'s ``y``, in the statistic's output space, not
floored) under the spec's reducer-set identity; a run that is not stored, whose latest attempt did
not pass Mimic's checks or that has no reduction under that identity is refused
(:class:`~mimic_bench.component_contracts.ObservedError`), and a column the run has no value for is
NaN, with a note. The target declares its edges in model coordinates (``model_coordinate`` is the
identity) and provides no capability, so only an error model requiring none (``assumed``,
``column_sigmas``) can serve it. It has the optional
:data:`~mimic_bench.component_contracts.NEEDS_SPEC` capability. Its provenance is the kind, the run
key, the reducer-set identity and the error model, never the store's path, so a fit's identity
follows the run's values and not where the store sits.

Usage:
    register(registry)  # through mimic_bench.builtin_components
"""

from __future__ import annotations

import dataclasses
import hashlib
import keyword
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping

import numpy as np
import yaml
from mimic_bench.calibration_spec import _observations
from mimic_bench.component_contracts import (
    TABLE_OBJECTS,
    TABLE_ROWS,
    CoordinateContext,
    ErrorModelUse,
    Observed,
    ObservedColumn,
    ObservedError,
    ObservedRows,
    TableCells,
    TableColumn,
    TableObjects,
    TableRows,
    TableRowsColumn,
    TargetColumn,
    TargetParseContext,
)
from mimic_bench.extensions import TARGET_FUNCTION, ExtensionError, Registry, TargetNeeds
from mimic_bench.reducers import MEDIAN_N_BOOT, MEDIAN_SEED, ReductionError, _bin_index

ROLES = ("x", "y", "err", "err_low", "err_high")
"""The target keys that name a table column the statistic is compared with."""

COORDINATE_ROLE = "x"
"""The role holding the bin coordinate; it takes no ``scale``."""

CONVERSION_FUNCTIONS = ("convert_log_mass", "convert_density", "convert_log_density", "none")
"""The conversions a table column may declare (``none`` leaves it as the table has it)."""

LOG_FUNCTIONS = ("convert_log_mass", "convert_log_density")
"""The conversions of a log10 column, which shift its value; their witnesses agree to an absolute
tolerance. An error column may not take one (:data:`ERROR_ROLES`)."""

ERROR_ROLES = ("err", "err_low", "err_high")
"""The roles naming an error column. They, and every further column (``columns``, role
``columns.<name>``), hold differences of values, which a log function's shift does not convert."""

FUNCTION_SCALES = {
    "convert_density": "linear",
    "convert_log_density": "log10",
    "convert_log_mass": "log10",
}
"""The scale of a value or error column each converting function gives."""

SCALES = ("linear", "log10")
"""The scales a ``none`` value or error column may declare."""

WITNESS_TOLERANCE = 1e-6
"""A witness agrees to this: absolute for a log function, relative for a linear one."""

BIN_TOLERANCE = 1e-9
"""Bin edges agree with the table's centres to this, in the table's own coordinates."""

LABEL_TOLERANCE = 1e-9
"""A row belongs to a labelled sample when its label column equals the label to this."""

REDSHIFT_COLUMNS = ("z_min", "z_max")
"""The columns holding a row's own redshift interval, which a snapshot match reads."""

ANALYTIC_KEYS = ("function", "params", "label", "note")
"""The keys of an ``analytic`` target block beside ``kind``, all required."""

RESERVED_PARAMETERS = ("centres", "snapshots", "redshifts")
"""The arguments every target function receives, so no declared parameter may take their names."""

RUN_KEY = re.compile(r"[0-9a-f]{64}")
"""A run key: 64 lowercase hexadecimal characters."""


@dataclass(frozen=True)
class Conversion:
    """How one table column is brought to the simulation's h and IMF.

    Attributes:
        role: The target key naming the column (``x``, ``y``, ``err``, ...), or
            ``columns.<column>`` for a further column.
        column: The table column.
        function: One of :data:`CONVERSION_FUNCTIONS`.
        h_power: The column's power of h, or None for ``none``.
        table_h: The h the table's values assume (declared, or the sidecar's), or None for
            ``none``.
        imf_shift_dex: The IMF shift in dex (0 unless declared), or None for ``none``.
        note: Why the column is not converted (required for ``none``), or None.
        scale: ``linear`` or ``log10`` for a value or error column; None for ``x``.
    """

    role: str
    column: str
    function: str
    h_power: float | None
    table_h: float | None
    imf_shift_dex: float | None
    note: str | None
    scale: str | None


@dataclass(frozen=True)
class Witness:
    """One table cell whose converted value the loader recomputed and checked.

    Attributes:
        row: The 0-based data row of the table.
        column: The table column.
        expected: The converted value the spec declares.
        actual: The value the declared conversion gives at the simulation's ``hubble_h``.
    """

    row: int
    column: str
    expected: float
    actual: float


@dataclass(frozen=True)
class Match:
    """The table rows a snapshot is compared with.

    Attributes:
        snapshot: The snapshot.
        rows: The 0-based data rows of the table.
        window: ``(z_low, z_high)`` when the match is an explicit exception holding both the rows'
            intervals and the snapshot's redshift, else None (each row's interval holds the
            snapshot's redshift).
    """

    snapshot: int
    rows: tuple[int, ...]
    window: tuple[float, float] | None


@dataclass(frozen=True)
class TableTarget:
    """A statistic's ``table`` target, and how its columns are converted.

    Attributes:
        table: The table's stem in ``observations/``.
        x, y, err, err_low, err_high: The table columns of each role, or None when unused.
        label_column: The column selecting one sample of a table holding several, or None.
        label: The value selecting it, or None.
        rows: The 0-based data rows the statistic uses (all rows when no label is given).
        comparison_window: ``(z_low, z_high)``: the redshifts a snapshot may be compared at.
        matches: For a ``snapshots`` layout, one match per snapshot, in snapshot order; empty
            otherwise.
        conversions: One conversion per role used, in :data:`ROLES` order, then one per further
            column, in spec order.
        witnesses: One witness per converted column, in spec order.
        columns: The further columns ``columns:`` declares, in spec order.
        needs: The statistic's needs, which decide what the target provides and observes.
        hubble_h: The simulation's ``hubble_h``, at which the columns are converted.
        declared_edges: The statistic's declared bin edges, or None.
        min_count: For a table of objects, the statistic definition's ``min_count``; else None.
        cells: Every column a role or ``columns:`` names, as read (one float per data row).
        files: ``(path, sha256)`` of the table's CSV and sidecar, as read.
    """

    table: str
    x: str | None
    y: str
    err: str | None
    err_low: str | None
    err_high: str | None
    label_column: str | None
    label: float | None
    rows: tuple[int, ...]
    comparison_window: tuple[float, float]
    matches: tuple[Match, ...]
    conversions: tuple[Conversion, ...]
    witnesses: tuple[Witness, ...]
    columns: tuple[str, ...]
    needs: TargetNeeds
    hubble_h: float
    declared_edges: tuple[float, ...] | None
    min_count: int | None
    cells: Mapping[str, np.ndarray] = field(compare=False, repr=False)
    files: tuple[tuple[str, str], ...]

    @property
    def table_columns(self) -> dict[str, TableColumn]:
        """Each column a role or ``columns:`` names, with its role and scale."""
        return {c.column: TableColumn(c.column, c.role, c.scale) for c in self.conversions}

    @property
    def components(self) -> tuple[tuple[str, str], ...]:
        """None: a table target calls no other registered component."""
        return ()

    def describe(self) -> dict[str, Any]:
        """The target block as parsed, as canonical JSON-able data."""
        return {
            "table": self.table,
            "roles": {role: getattr(self, role) for role in ROLES},
            "label_column": self.label_column,
            "label": self.label,
            "comparison_window": list(self.comparison_window),
            "matches": [
                {"snapshot": m.snapshot, "rows": list(m.rows), "window": _listed(m.window)}
                for m in self.matches
            ],
            "conversions": [dataclasses.asdict(c) for c in self.conversions],
            "witnesses": [dataclasses.asdict(w) for w in self.witnesses],
            "columns": list(self.columns),
        }

    def conversion(self, role: str) -> Conversion:
        """The conversion of the column with ``role``.

        Raises:
            KeyError: If the target uses no column with that role.
        """
        for conversion in self.conversions:
            if conversion.role == role:
                return conversion
        raise KeyError(role)


def _listed(pair: tuple[float, float] | None) -> list[float] | None:
    """A pair as a list, or None."""
    return None if pair is None else list(pair)


def _contains(window: tuple[float, float], value: float) -> bool:
    """True when the closed interval ``window`` holds ``value``."""
    return window[0] <= value <= window[1]


def _is_number(value: Any) -> bool:
    """True for a finite int or float; a boolean is not a number."""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _read_table(
    stem: str, repo_root: Path, ctx: TargetParseContext
) -> tuple[dict, dict, tuple[tuple[str, str], ...]]:
    """Read one observation table with ``mimic_observations.read_table``; with it, the SHA-256 of
    its CSV and sidecar, each named relative to the repository root."""
    directory = Path(repo_root) / "observations"
    try:
        columns, meta = _observations().read_table(stem, directory=directory)
        files = tuple(
            (f"observations/{stem}{suffix}", hashlib.sha256(path.read_bytes()).hexdigest())
            for suffix in (".csv", ".yaml")
            for path in (directory / f"{stem}{suffix}",)
        )
    except (OSError, ValueError, yaml.YAMLError) as exc:
        ctx.refuse("table", f"cannot read table {stem!r} from {directory} ({exc})")
    return columns, meta, files


def _column(ctx: TargetParseContext, columns: dict, meta: dict, name: Any, key: str, table: str):
    """Return a named number column of the table."""
    name = ctx.text(name, key)
    if name not in columns:
        ctx.refuse(key, f"table {table!r} has no column {name!r}")
    entry = next(entry for entry in meta["columns"] if entry["name"] == name)
    if entry["kind"] != "number":
        ctx.refuse(key, f"column {name!r} of table {table!r} is not a number column")
    return name


def _parse_conversion(
    ctx: TargetParseContext, raw: Any, key: str, role: str, column: str, meta: dict, table: str
) -> Conversion:
    """Validate one column's conversion and apply the sidecar check (the first layer)."""
    raw = ctx.mapping(raw, key)
    if "function" not in raw:
        ctx.refuse(f"{key}.function", "required key is missing")
    function = raw["function"]
    if function not in CONVERSION_FUNCTIONS:
        ctx.refuse(
            f"{key}.function",
            f"must be one of {', '.join(CONVERSION_FUNCTIONS)}, found {function!r}",
        )
    if function in LOG_FUNCTIONS and (role in ERROR_ROLES or role.startswith("columns.")):
        ctx.refuse(
            f"{key}.function",
            f"{function} shifts a log10 value, but column {column!r} is an error column, a "
            "difference of values, which a shift does not convert; an error column takes none "
            "or convert_density",
        )
    sidecar_h_power = next(e["h_power"] for e in meta["columns"] if e["name"] == column)
    numeric_sidecar = _is_number(sidecar_h_power)
    coordinate = role == COORDINATE_ROLE

    if function == "none":
        ctx.check_keys(
            raw, ("function", "note") if coordinate else ("function", "note", "scale"), key=key
        )
        note = ctx.one_line(raw["note"], f"{key}.note")
        if numeric_sidecar and sidecar_h_power != 0:
            ctx.refuse(
                f"{key}.function",
                f"none, but table {table!r} column {column!r} has sidecar h_power "
                f"{sidecar_h_power!r}, so it must be converted",
            )
        scale = None
        if not coordinate:
            scale = raw["scale"]
            if scale not in SCALES:
                ctx.refuse(f"{key}.scale", f"must be one of {', '.join(SCALES)}, found {scale!r}")
        return Conversion(role, column, function, None, None, None, note, scale)

    ctx.check_keys(raw, ("function", "h_power"), ("table_h", "imf_shift_dex", "note"), key=key)
    h_power = ctx.number(raw["h_power"], f"{key}.h_power")
    if numeric_sidecar and h_power != float(sidecar_h_power):
        ctx.refuse(
            f"{key}.h_power",
            f"{h_power!r} contradicts table {table!r} column {column!r}, whose sidecar h_power "
            f"is {sidecar_h_power!r}",
        )
    if "table_h" in raw:
        table_h = ctx.number(raw["table_h"], f"{key}.table_h")
        if table_h <= 0:
            ctx.refuse(f"{key}.table_h", f"must be positive, found {table_h!r}")
    elif _is_number(meta["table_h"]):
        table_h = float(meta["table_h"])
    else:
        ctx.refuse(
            f"{key}.table_h",
            f"required, since table {table!r}'s sidecar table_h is {meta['table_h']!r}",
        )
    imf_shift_dex = ctx.number(raw.get("imf_shift_dex", 0.0), f"{key}.imf_shift_dex")
    if function == "convert_density" and imf_shift_dex != 0.0:
        ctx.refuse(f"{key}.imf_shift_dex", "convert_density applies no IMF shift")
    note = ctx.one_line(raw["note"], f"{key}.note") if "note" in raw else None
    scale = None if coordinate else FUNCTION_SCALES[function]
    return Conversion(role, column, function, h_power, table_h, imf_shift_dex, note, scale)


def _apply(conversion: Conversion, value: Any, hubble_h: float) -> Any:
    """Apply a declared conversion at the simulation's ``hubble_h``."""
    module = _observations()
    if conversion.function == "convert_density":
        return module.convert_density(value, conversion.h_power, hubble_h, conversion.table_h)
    function = getattr(module, conversion.function)
    return function(
        value, conversion.h_power, hubble_h, conversion.table_h, conversion.imf_shift_dex
    )


def _parse_witnesses(
    ctx: TargetParseContext,
    raw: Any,
    conversions: tuple[Conversion, ...],
    columns: dict,
    rows: tuple[int, ...],
) -> tuple[Witness, ...]:
    """Check one witness per converted column (the second layer)."""
    converted = {c.column: c for c in conversions if c.function != "none"}
    entries = ctx.sequence(raw, "witnesses", non_empty=False) if raw is not None else []
    witnesses: list[Witness] = []
    for index, entry in enumerate(entries):
        where = f"witnesses[{index}]"
        entry = ctx.mapping(entry, where)
        ctx.check_keys(entry, ("row", "column", "expected"), key=where)
        column = ctx.text(entry["column"], f"{where}.column")
        if column not in converted:
            ctx.refuse(
                f"{where}.column",
                f"{column!r} is not a converted column of this target "
                f"(converted: {', '.join(converted) or 'none'})",
            )
        if any(witness.column == column for witness in witnesses):
            ctx.refuse(f"{where}.column", f"{column!r} already has a witness")
        row = ctx.integer(entry["row"], f"{where}.row", minimum=0)
        if row not in rows:
            ctx.refuse(f"{where}.row", f"row {row} is not one of the rows the statistic uses")
        cell = float(columns[column][row])
        if not math.isfinite(cell):
            ctx.refuse(f"{where}.row", f"column {column!r} row {row} is empty")
        expected = ctx.number(entry["expected"], f"{where}.expected")
        conversion = converted[column]
        actual = float(_apply(conversion, cell, ctx.hubble_h))
        error = abs(actual - expected)
        if conversion.function in LOG_FUNCTIONS:
            agrees, kind = error <= WITNESS_TOLERANCE, "absolute"
        else:
            agrees, kind = error <= WITNESS_TOLERANCE * abs(expected), "relative"
        if not agrees:
            ctx.refuse(
                f"{where}.expected",
                f"{conversion.function} of {column!r} row {row} ({cell!r}) at hubble_h "
                f"{ctx.hubble_h!r} gives {actual!r}, not {expected!r} (to {kind} "
                f"{WITNESS_TOLERANCE:g})",
            )
        witnesses.append(Witness(row, column, expected, actual))
    missing = [column for column in converted if all(w.column != column for w in witnesses)]
    if missing:
        ctx.refuse("witnesses", f"converted column(s) {', '.join(missing)} have no witness")
    return tuple(witnesses)


def _select_rows(ctx: TargetParseContext, raw: dict, columns: dict, meta: dict, table: str):
    """The rows selected by ``label_column``/``label`` (all rows when neither is given)."""
    n_rows = len(next(iter(columns.values())))
    has_column, has_label = "label_column" in raw, "label" in raw
    if has_column != has_label:
        ctx.refuse("", "label_column and label are given together or not at all")
    if not has_column:
        return None, None, tuple(range(n_rows))
    label_column = _column(ctx, columns, meta, raw["label_column"], "label_column", table)
    label = ctx.number(raw["label"], "label")
    rows = tuple(
        int(row) for row in np.flatnonzero(np.abs(columns[label_column] - label) <= LABEL_TOLERANCE)
    )
    if not rows:
        ctx.refuse("label", f"no row of table {table!r} has {label_column} = {label!r}")
    return label_column, label, rows


def _parse_matches(
    ctx: TargetParseContext, raw: Any, columns: dict, rows: tuple[int, ...], table: str
) -> tuple[Match, ...]:
    """Validate the per-snapshot matches: one per snapshot, each row's interval checked."""
    for name in REDSHIFT_COLUMNS:
        if name not in columns:
            ctx.refuse("matches", f"table {table!r} has no column {name!r} for matching")
    z_of = dict(zip(ctx.statistic_snapshots, ctx.statistic_redshifts, strict=True))
    by_snapshot: dict[int, Match] = {}
    for index, entry in enumerate(ctx.sequence(raw, "matches")):
        where = f"matches[{index}]"
        entry = ctx.mapping(entry, where)
        ctx.check_keys(entry, ("snapshot", "rows"), ("window",), key=where)
        snapshot = ctx.integer(entry["snapshot"], f"{where}.snapshot", minimum=0)
        if snapshot not in z_of:
            ctx.refuse(f"{where}.snapshot", f"{snapshot} is not one of the statistic's snapshots")
        if snapshot in by_snapshot:
            ctx.refuse(f"{where}.snapshot", f"{snapshot} is matched twice")
        z = z_of[snapshot]
        window = ctx.pair(entry["window"], f"{where}.window") if "window" in entry else None
        if window is not None and not _contains(window, z):
            ctx.refuse(
                f"{where}.window",
                f"[{window[0]!r}, {window[1]!r}] does not hold snapshot {snapshot}'s redshift "
                f"{z!r}",
            )
        listed: list[int] = []
        for position, value in enumerate(ctx.sequence(entry["rows"], f"{where}.rows")):
            at = f"{where}.rows[{position}]"
            row = ctx.integer(value, at, minimum=0)
            if row not in rows:
                ctx.refuse(at, f"row {row} is not one of the rows the statistic uses")
            if row in listed:
                ctx.refuse(at, f"row {row} is repeated")
            interval = (float(columns["z_min"][row]), float(columns["z_max"][row]))
            if window is None and not _contains(interval, z):
                ctx.refuse(
                    at,
                    f"row {row}'s interval [{interval[0]!r}, {interval[1]!r}] does not hold "
                    f"snapshot {snapshot}'s redshift {z!r}",
                )
            if window is not None and not (window[0] <= interval[0] and interval[1] <= window[1]):
                ctx.refuse(
                    at,
                    f"row {row}'s interval [{interval[0]!r}, {interval[1]!r}] does not lie "
                    f"inside the match's window [{window[0]!r}, {window[1]!r}]",
                )
            listed.append(row)
        by_snapshot[snapshot] = Match(snapshot, tuple(listed), window)
    unmatched = [snapshot for snapshot in ctx.statistic_snapshots if snapshot not in by_snapshot]
    if unmatched:
        ctx.refuse("matches", f"snapshot(s) {', '.join(map(str, unmatched))} have no match")
    return tuple(by_snapshot[snapshot] for snapshot in ctx.statistic_snapshots)


def _check_bins_against_centres(ctx: TargetParseContext, centres: np.ndarray) -> None:
    """Refuse declared edges that are not the midpoints and mirrored ends of the table's
    centres."""
    edges = ctx.declared_edges
    centres = np.sort(centres)
    if centres.size < 2 or not np.all(np.diff(centres) > 0):
        ctx.refuse_edges(
            None,
            "the table's bin centres must be at least two distinct values, found "
            f"{centres.tolist()!r}",
        )
    if len(edges) != centres.size + 1:
        ctx.refuse_edges(
            None,
            f"{len(edges)} edges for {centres.size} table bins; one edge per bin boundary "
            f"({centres.size + 1}) is needed",
        )
    expected = [centres[0] - 0.5 * (centres[1] - centres[0])]
    expected += [0.5 * (centres[i] + centres[i + 1]) for i in range(centres.size - 1)]
    expected += [centres[-1] + 0.5 * (centres[-1] - centres[-2])]
    for index, (edge, want) in enumerate(zip(edges, expected, strict=True)):
        if abs(edge - want) > BIN_TOLERANCE:
            what = (
                "the mirror of the first centre"
                if index == 0
                else (
                    "the mirror of the last centre"
                    if index == len(edges) - 1
                    else f"the midpoint of centres {centres[index - 1]!r} and {centres[index]!r}"
                )
            )
            ctx.refuse_edges(
                index, f"{edge!r} is not {what} ({float(want)!r}, to {BIN_TOLERANCE:g})"
            )
    for index in range(len(edges) - 1):
        inside = int(np.count_nonzero((centres >= edges[index]) & (centres < edges[index + 1])))
        if inside != 1:
            ctx.refuse_edges(
                index,
                f"bin [{edges[index]!r}, {edges[index + 1]!r}) holds {inside} table centres, "
                "not one",
            )


def _min_count(needs: TargetNeeds, definition: Any) -> int | None:
    """The definition's ``min_count`` for a table of objects (the ``table_objects`` contract)."""
    if needs.rows != "objects":
        return None
    min_count = getattr(definition, "min_count", None)
    if isinstance(min_count, bool) or not isinstance(min_count, int) or min_count < 1:
        raise ExtensionError(
            "a statistic whose table rows are objects must give its definition min_count, an "
            f"integer of at least 1 (the table_objects contract), found {min_count!r}"
        )
    return min_count


def _read_only(values: np.ndarray) -> np.ndarray:
    """A read-only float64 copy of ``values``."""
    array = np.array(values, dtype=np.float64)
    array.setflags(write=False)
    return array


def _to_output(values: np.ndarray, scale: str, output: str) -> tuple[np.ndarray, np.ndarray]:
    """``values`` (of ``scale``) in the output space, and where a non-positive linear value became
    NaN.

    Raises:
        ObservedError: For a log10 value with a linear output space.
    """
    values = np.asarray(values, dtype=np.float64)
    non_positive = np.zeros(values.shape, dtype=bool)
    if scale == output:
        return values.copy(), non_positive
    if scale == "log10":
        raise ObservedError(
            "the table's values are log10 but the statistic's output space is linear; a log10 "
            "value is not mapped to a linear output space"
        )
    non_positive = np.isfinite(values) & (values <= 0)
    result = np.full(values.shape, np.nan)
    positive = np.isfinite(values) & (values > 0)
    result[positive] = np.log10(values[positive])
    return result, non_positive


def _non_positive_note(count: int) -> tuple[str, ...]:
    """The statistic-level report of non-positive linear values, if any."""
    if not count:
        return ()
    return (f"{count} non-positive linear value(s) gave NaN in the log10 output space",)


class Table:
    """The ``table`` target kind (see the module docstring)."""

    name = "table"
    default = True

    def parse(
        self,
        entry: Mapping[str, Any],
        needs: TargetNeeds,
        definition: Any,
        ctx: TargetParseContext,
    ) -> TableTarget:
        """Validate a ``table`` target block (its keys but ``kind``)."""
        by_snapshot = needs.layout == "snapshots"
        if by_snapshot and needs.rows == "objects":
            ctx.refuse(
                "",
                "a table target matches rows to snapshots one per column; it cannot serve a "
                "statistic with one column per snapshot whose rows are objects",
            )
        roles = ("y",) if by_snapshot else ("x", "y")
        optional = ["err", "err_low", "err_high", "label_column", "label", "witnesses", "columns"]
        optional += ["matches"] if by_snapshot else []
        ctx.check_keys(entry, ("table", *roles, "comparison_window", "conversion"), optional)
        table = ctx.text(entry["table"], "table")
        min_count = _min_count(needs, definition)
        columns, meta, files = _read_table(table, ctx.repo_root, ctx)

        named = {
            role: _column(ctx, columns, meta, entry[role], role, table)
            for role in ROLES
            if role in entry
        }
        if ("err_low" in named) != ("err_high" in named):
            ctx.refuse("", "err_low and err_high are given together or not at all")
        label_column, label, rows = _select_rows(ctx, entry, columns, meta, table)

        window = ctx.pair(entry["comparison_window"], "comparison_window")
        for snapshot, z in zip(ctx.statistic_snapshots, ctx.statistic_redshifts, strict=True):
            if not _contains(window, z):
                ctx.refuse(
                    "comparison_window",
                    f"snapshot {snapshot} (z = {z!r}) lies outside [{window[0]!r}, {window[1]!r}]",
                )
        matches: tuple[Match, ...] = ()
        if by_snapshot:
            if "matches" not in entry:
                ctx.refuse("matches", "required key is missing")
            matches = _parse_matches(ctx, entry["matches"], columns, rows, table)

        conversion_raw = ctx.mapping(entry["conversion"], "conversion")
        ctx.check_keys(conversion_raw, tuple(named), key="conversion")
        conversions = [
            _parse_conversion(
                ctx, conversion_raw[role], f"conversion.{role}", role, named[role], meta, table
            )
            for role in ROLES
            if role in named
        ]
        further: list[str] = []
        for name, raw in ctx.mapping(entry.get("columns", {}), "columns").items():
            key = f"columns.{name}"
            column = _column(ctx, columns, meta, name, key, table)
            role = next((r for r, c in named.items() if c == column), None)
            if role is not None:
                ctx.refuse(key, f"column {column!r} is already named by the role {role}")
            conversions.append(
                _parse_conversion(ctx, raw, key, f"columns.{column}", column, meta, table)
            )
            further.append(column)
        witnesses = _parse_witnesses(ctx, entry.get("witnesses"), tuple(conversions), columns, rows)
        if needs.layout == "bins" and needs.rows == "one_per_column":
            _check_bins_against_centres(ctx, columns[named["x"]][list(rows)])
        return TableTarget(
            table=table,
            x=named.get("x"),
            y=named["y"],
            err=named.get("err"),
            err_low=named.get("err_low"),
            err_high=named.get("err_high"),
            label_column=label_column,
            label=label,
            rows=rows,
            comparison_window=window,
            matches=matches,
            conversions=tuple(conversions),
            witnesses=witnesses,
            columns=tuple(further),
            needs=needs,
            hubble_h=ctx.hubble_h,
            declared_edges=ctx.declared_edges,
            min_count=min_count,
            cells={c.column: _read_only(columns[c.column]) for c in conversions},
            files=files,
        )

    def model_coordinate(
        self, target: TableTarget, values: tuple[float, ...], ctx: CoordinateContext
    ) -> tuple[float, ...]:
        """The declared edges through the ``x`` conversion at ``ctx.hubble_h``.

        Raises:
            ReductionError: If the ``x`` conversion is neither ``none`` nor a log10 conversion
                (the edges are log10 values).
        """
        conversion = target.conversion(COORDINATE_ROLE)
        edges = np.asarray(values, dtype=np.float64)
        if conversion.function == "none":
            return tuple(float(edge) for edge in edges)
        if conversion.function not in LOG_FUNCTIONS:
            raise ReductionError(
                f"x conversion {conversion.function} is not a log10 conversion, so it cannot "
                "convert log10 bin edges"
            )
        return tuple(float(edge) for edge in _apply(conversion, edges, ctx.hubble_h))

    def provides(self, target: TableTarget) -> frozenset[str]:
        """``table_objects`` for a table of objects, ``table_rows`` for one row per column."""
        return frozenset({TABLE_OBJECTS if target.needs.rows == "objects" else TABLE_ROWS})

    def observed(
        self,
        target: TableTarget,
        target_columns: tuple[TargetColumn, ...],
        error_model: ErrorModelUse,
    ) -> Observed:
        """Per target column: the table's value, its sigma and the provenance (see the module
        docstring).

        Raises:
            ObservedError: For a log10 value with a linear output space.
            ExtensionError: If the error model requires a capability this target does not provide,
                or the columns are not the statistic's bins (for a table of objects).
        """
        columns = tuple(target_columns)
        missing = error_model.requires - self.provides(target)
        if missing:
            raise ExtensionError(
                f"error model {error_model.name!r} requires {sorted(missing)}, which this table "
                f"target does not provide"
            )
        if target.needs.rows == "objects":
            return self._observe_objects(target, columns, error_model)
        return self._observe_rows(target, columns, error_model)

    def _converted(self, target: TableTarget, conversion: Conversion) -> np.ndarray:
        """Every cell of a declared column through its conversion (``none`` leaves it)."""
        cells = np.asarray(target.cells[conversion.column], dtype=np.float64)
        if conversion.function == "none":
            return cells.copy()
        return np.asarray(_apply(conversion, cells, target.hubble_h), dtype=np.float64)

    def _rows_of(self, target: TableTarget, column: TargetColumn) -> tuple[tuple[int, ...], Any]:
        """The rows matched to one column, and the match's window (snapshot columns only)."""
        if target.needs.layout == "snapshots":
            match = next(m for m in target.matches if m.snapshot == column.snapshot)
            return match.rows, match.window
        edges = target.declared_edges
        index = _bin_of(edges, column)
        low, high = edges[index], edges[index + 1]
        last = index == len(edges) - 2
        x = target.cells[target.x]
        rows = tuple(
            r for r in target.rows if low <= x[r] and (x[r] <= high if last else x[r] < high)
        )
        return rows, None

    def observed_rows(
        self,
        target: TableTarget,
        target_columns: tuple[TargetColumn, ...],
        error_model: ErrorModelUse,
    ) -> ObservedRows:
        """Per target column, one observed value per matched table row (the optional
        ``observed_rows`` capability; see the module docstring).

        Each row is observed by the same code as a column matched to that row alone: the column
        with its match narrowed to ``(row,)`` (and the match's window kept) goes through
        :meth:`observed`'s one-row-per-column path, so the row's converted value, its mapping to
        the output space and the error model's sigma from that one row are what a target matching
        the column to that row alone gives. The provenance is the target as parsed with
        ``rows: [row]``. A table of objects has one point per bin, its :meth:`observed` column; a
        column matched to no row keeps its :meth:`observed` column (NaN, with a note).

        Raises:
            ObservedError, ExtensionError: As :meth:`observed`.
        """
        columns = tuple(target_columns)
        whole = self.observed(target, columns, error_model)
        if target.needs.rows == "objects":
            return ObservedRows(tuple((entry,) for entry in whole.columns), whole.notes)
        result: list[tuple[ObservedColumn, ...]] = []
        non_positive = 0
        for column, entry in zip(columns, whole.columns, strict=True):
            rows, window = self._rows_of(target, column)
            if not rows:
                result.append((entry,))
                continue
            points = []
            for row in rows:
                single = self._observe_rows(target, (column,), error_model, [((row,), window)])
                points.append(single.columns[0])
                non_positive += 1 if single.notes else 0  # one column: a note means its row
            result.append(tuple(points))
        return ObservedRows(tuple(result), _non_positive_note(non_positive))

    def _observe_rows(
        self,
        target: TableTarget,
        columns: tuple[TargetColumn, ...],
        error_model: ErrorModelUse,
        matched: list[tuple[tuple[int, ...], Any]] | None = None,
    ) -> Observed:
        """One row per column: each column's value from its row (``matched``, each column's rows
        and window, when given; else the rows the target matches to it)."""
        output = target.needs.value_scale
        value_conversion = target.conversion("y")
        converted = {c.column: (c, self._converted(target, c)) for c in target.conversions}
        if matched is None:
            matched = [self._rows_of(target, column) for column in columns]
        values = np.full(len(columns), np.nan)
        notes: list[str | None] = [None] * len(columns)
        for index, (rows, _) in enumerate(matched):
            if len(rows) == 1:
                values[index] = converted[target.y][1][rows[0]]
            else:
                notes[index] = (
                    f"matched to {len(rows)} table rows {list(rows)}; a table target gives one "
                    "value per column only from exactly one row"
                )
        values, non_positive = _to_output(values, value_conversion.scale, output)
        for index in np.flatnonzero(non_positive):
            notes[index] = "its linear table value is not positive, so it has no log10"
        data: dict[str, Any] = {}
        if TABLE_ROWS in error_model.requires:
            data[TABLE_ROWS] = TableRows(
                table=target.table,
                columns=tuple(
                    TableRowsColumn(
                        label=column.label,
                        rows=rows,
                        value=_cells(converted[target.y], rows),
                        cells={name: _cells(pair, rows) for name, pair in converted.items()},
                    )
                    for column, (rows, _) in zip(columns, matched, strict=True)
                ),
            )
        sigma = error_model.sigma(data, columns)
        base = {"target_kind": self.name, "target": target.describe()}
        result = tuple(
            ObservedColumn(
                column=column,
                value=float(values[index]),
                sigma=float(sigma[index]),
                provenance={
                    **base,
                    "rows": list(rows),
                    "window": _listed(window),
                    "error_model": error_model.provenance,
                },
                note=notes[index],
            )
            for index, (column, (rows, window)) in enumerate(zip(columns, matched, strict=True))
        )
        return Observed(result, _non_positive_note(int(np.count_nonzero(non_positive))))

    def _observe_objects(
        self, target: TableTarget, columns: tuple[TargetColumn, ...], error_model: ErrorModelUse
    ) -> Observed:
        """One row per object: each bin's median of the objects in it."""
        edges = target.declared_edges
        if len(columns) != len(edges) - 1:
            raise ExtensionError(
                f"a table of objects observes the statistic's {len(edges) - 1} bins, all of "
                f"them in order; it was given {len(columns)} columns"
            )
        model_edges = self.model_coordinate(target, edges, CoordinateContext(target.hubble_h))
        rows = np.asarray(target.rows, dtype=np.int64)
        x = self._converted(target, target.conversion(COORDINATE_ROLE))[rows]
        y_conversion = target.conversion("y")
        y = self._converted(target, y_conversion)[rows]
        y_out, non_positive = _to_output(y, y_conversion.scale, target.needs.value_scale)
        try:
            _, median, _, count = _observations().binned_median(
                x, y_out, np.asarray(model_edges), target.min_count, MEDIAN_N_BOOT, MEDIAN_SEED
            )
        except ValueError as exc:
            raise ObservedError(f"table {target.table!r}: {exc}") from exc
        kept = np.isfinite(x) & np.isfinite(y_out)
        bins = np.full(rows.size, -1)
        bins[kept] = _bin_index(x[kept], np.asarray(model_edges))
        data: dict[str, Any] = {}
        if TABLE_OBJECTS in error_model.requires:
            data[TABLE_OBJECTS] = TableObjects(
                table=target.table,
                rows=target.rows,
                x=_read_only(x),
                y=_read_only(y),
                x_scale=None,
                y_scale=y_conversion.scale,
                declared_edges=tuple(edges),
                model_edges=tuple(model_edges),
                min_count=target.min_count,
            )
        sigma = error_model.sigma(data, columns)
        base = {
            "target_kind": self.name,
            "target": target.describe(),
            "min_count": target.min_count,
        }
        result = []
        for index, column in enumerate(columns):
            note = None
            if count[index] < target.min_count:
                note = (
                    f"the bin holds {int(count[index])} table object(s), fewer than min_count "
                    f"{target.min_count}"
                )
            result.append(
                ObservedColumn(
                    column=column,
                    value=float(median[index]),
                    sigma=float(sigma[index]),
                    provenance={
                        **base,
                        "rows": rows[bins == index].tolist(),
                        "error_model": error_model.provenance,
                    },
                    note=note,
                )
            )
        return Observed(tuple(result), _non_positive_note(int(np.count_nonzero(non_positive))))

    def __repr__(self) -> str:
        return f"<target kind {self.name}>"


def _bin_of(edges: tuple[float, ...], column: TargetColumn) -> int:
    """The index of the declared bin whose centre is the column's (as
    :func:`~mimic_bench.component_contracts.target_columns` computes it).

    Raises:
        ExtensionError: If no bin has that centre (the column is not one of the statistic's).
    """
    for index in range(len(edges) - 1):
        if 0.5 * (edges[index] + edges[index + 1]) == column.centre:
            return index
    raise ExtensionError(f"column {column.label!r} is not a bin of the statistic's declared edges")


def _cells(pair: tuple[Conversion, np.ndarray], rows: tuple[int, ...]) -> TableCells:
    """One declared column's converted cells at ``rows``."""
    conversion, values = pair
    return TableCells(
        column=conversion.column,
        role=conversion.role,
        scale=conversion.scale,
        values=tuple(float(values[row]) for row in rows),
    )


@dataclass(frozen=True)
class AnalyticTarget:
    """A statistic's ``analytic`` target.

    Attributes:
        function: The registered target function's name.
        params: Its declared parameters, ``(name, value)`` in spec order.
        label: What the result is (a fitting formula, a theoretical prediction).
        note: Where it comes from.
        layout: The statistic's layout (``bins`` or ``snapshots``).
        snapshots: The statistic's snapshots, in spec order.
        redshifts: Their redshifts.
        callable: The target function itself.
    """

    function: str
    params: tuple[tuple[str, Any], ...]
    label: str
    note: str
    layout: str
    snapshots: tuple[int, ...]
    redshifts: tuple[float, ...]
    callable: Callable[..., Any] = field(compare=False, repr=False)

    @property
    def table_columns(self) -> dict[str, TableColumn]:
        """None: an analytic target reads no table."""
        return {}

    @property
    def files(self) -> tuple[tuple[str, str], ...]:
        """None: an analytic target reads no file."""
        return ()

    @property
    def components(self) -> tuple[tuple[str, str], ...]:
        """Its target function."""
        return ((TARGET_FUNCTION, self.function),)


def _is_parameter_value(value: Any) -> bool:
    """True for a finite number, a string or a boolean."""
    if isinstance(value, (bool, str)):
        return True
    return isinstance(value, (int, float)) and math.isfinite(value)


class Analytic:
    """The ``analytic`` target kind (see the module docstring)."""

    name = "analytic"
    default = False

    def parse(
        self,
        entry: Mapping[str, Any],
        needs: TargetNeeds,
        definition: Any,
        ctx: TargetParseContext,
    ) -> AnalyticTarget:
        """Validate an ``analytic`` target block (its keys but ``kind``)."""
        ctx.check_keys(entry, ANALYTIC_KEYS)
        function, callable_ = ctx.target_function(entry["function"], "function")
        params = []
        for name, value in ctx.mapping(entry["params"], "params").items():
            key = f"params.{name}"
            if not isinstance(name, str) or not name.isidentifier() or keyword.iskeyword(name):
                ctx.refuse(key, "a parameter name must be a Python identifier")
            if name in RESERVED_PARAMETERS:
                ctx.refuse(key, f"{name!r} is an argument every target function receives")
            if not _is_parameter_value(value):
                ctx.refuse(key, f"must be a finite number, a string or a boolean, found {value!r}")
            params.append((name, value))
        return AnalyticTarget(
            function=function,
            params=tuple(params),
            label=ctx.one_line(entry["label"], "label"),
            note=ctx.one_line(entry["note"], "note"),
            layout=needs.layout,
            snapshots=tuple(ctx.statistic_snapshots),
            redshifts=tuple(ctx.statistic_redshifts),
            callable=callable_,
        )

    def provides(self, target: AnalyticTarget) -> frozenset[str]:
        """None: an analytic target hands an error model no data."""
        return frozenset()

    def model_coordinate(
        self, target: AnalyticTarget, values: tuple[float, ...], ctx: CoordinateContext
    ) -> tuple[float, ...]:
        """The identity: an analytic target's edges are declared in model coordinates."""
        return tuple(float(value) for value in values)

    def observed(
        self,
        target: AnalyticTarget,
        target_columns: tuple[TargetColumn, ...],
        error_model: ErrorModelUse,
    ) -> Observed:
        """Per target column: the function's value, its sigma and the provenance.

        Raises:
            ExtensionError: If the function does not give one number per column.
        """
        columns = tuple(target_columns)
        centres = None
        if target.layout == "bins":
            centres = np.array([column.centre for column in columns], dtype=np.float64)
        params = dict(target.params)
        answer = target.callable(centres, target.snapshots, target.redshifts, **params)
        try:
            values = np.asarray(answer, dtype=np.float64)
        except (TypeError, ValueError):
            values = None
        if values is None or values.shape != (len(columns),):
            raise ExtensionError(
                f"target function {target.function!r} gave {answer!r}; it must give one number "
                f"per column ({len(columns)})"
            )
        sigma = error_model.sigma({}, columns)
        provenance = {
            "target_kind": self.name,
            "function": target.function,
            "params": params,
            "label": target.label,
            "note": target.note,
            "error_model": error_model.provenance,
        }
        return Observed(
            tuple(
                ObservedColumn(
                    column=column,
                    value=float(values[index]),
                    sigma=float(sigma[index]),
                    provenance=provenance,
                    note=(
                        None
                        if math.isfinite(values[index])
                        else f"the target function gave {float(values[index])!r}"
                    ),
                )
                for index, column in enumerate(columns)
            ),
            (),
        )

    def __repr__(self) -> str:
        return f"<target kind {self.name}>"


@dataclass(frozen=True)
class ModelRunTarget:
    """A statistic's ``model_run`` target.

    Attributes:
        run: The run key.
        store: The absolute directory of the run store holding it, or None for the spec's own.
    """

    run: str
    store: Path | None

    @property
    def table_columns(self) -> dict[str, TableColumn]:
        """None: a model-run target reads no table."""
        return {}

    @property
    def files(self) -> tuple[tuple[str, str], ...]:
        """None: a model-run target reads no file when it is parsed."""
        return ()

    @property
    def components(self) -> tuple[tuple[str, str], ...]:
        """None: a model-run target calls no other registered component."""
        return ()


class ModelRun:
    """The ``model_run`` target kind (see the module docstring)."""

    name = "model_run"
    default = False
    needs_spec = True

    def parse(
        self,
        entry: Mapping[str, Any],
        needs: TargetNeeds,
        definition: Any,
        ctx: TargetParseContext,
    ) -> ModelRunTarget:
        """Validate a ``model_run`` target block (its keys but ``kind``); no store is read."""
        ctx.check_keys(entry, ("run",), ("store",))
        run = ctx.text(entry["run"], "run")
        if not RUN_KEY.fullmatch(run):
            ctx.refuse(
                "run", f"must be a run key of 64 lowercase hexadecimal characters, found {run!r}"
            )
        store = None
        if "store" in entry:
            store = Path(ctx.text(entry["store"], "store"))
            if not store.is_absolute():
                ctx.refuse("store", f"must be an absolute directory, found {str(store)!r}")
        return ModelRunTarget(run, store)

    def provides(self, target: ModelRunTarget) -> frozenset[str]:
        """None: a model-run target hands an error model no data."""
        return frozenset()

    def model_coordinate(
        self, target: ModelRunTarget, values: tuple[float, ...], ctx: CoordinateContext
    ) -> tuple[float, ...]:
        """The identity: a model-run target's edges are declared in model coordinates."""
        return tuple(float(value) for value in values)

    def observed(
        self,
        target: ModelRunTarget,
        target_columns: tuple[TargetColumn, ...],
        error_model: ErrorModelUse,
        *,
        spec: Any,
    ) -> Observed:
        """Per target column: the run's training value, its sigma and the provenance.

        Raises:
            ObservedError: If the run cannot be read (not stored, its latest attempt not passed,
                no reduction under the spec's reducer-set identity).
        """
        from mimic_bench.training import TrainingError, run_columns

        columns = tuple(target_columns)
        try:
            run = run_columns(spec, target.store or spec.store, target.run, [columns[0].statistic])
        except TrainingError as exc:
            raise ObservedError(f"model run {target.run}: {exc}") from exc
        values = run.statistics[columns[0].statistic]
        sigma = error_model.sigma({}, columns)
        provenance = {
            "target_kind": self.name,
            "run": target.run,
            "reducer_set_identity": run.reducer_set_identity,
            "error_model": error_model.provenance,
        }
        return Observed(
            tuple(
                ObservedColumn(
                    column=column,
                    value=float(value.y),
                    sigma=float(sigma[index]),
                    provenance=provenance,
                    note=None if math.isfinite(value.y) else "the model run has no value here",
                )
                for index, (column, value) in enumerate(zip(columns, values, strict=True))
            ),
            (),
        )

    def __repr__(self) -> str:
        return f"<target kind {self.name}>"


TARGET_KINDS = (Table(), Analytic(), ModelRun())
"""The built-in target kinds, in the order they are registered."""


def register(registry: Registry) -> None:
    """Register the built-in target kinds."""
    for kind in TARGET_KINDS:
        registry.register_target_kind(kind)
