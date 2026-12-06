"""The built-in error models: how a statistic's target columns get their sigma.

Each is an error model (:class:`mimic_bench.component_contracts.ErrorModel`) registered by
:func:`register`, which :mod:`mimic_bench.builtin_components` calls for every spec load. A fit
definition names one per statistic (``error_model: {kind, ...}``); the core checks that the
statistic's target provides every capability the model ``requires`` and that the scale of the
table cells it reads, paired with the statistic's output scale, is one of its ``scales``. Nothing
outside this module decides compatibility by a model's name.

The models and their keys, all required:

* ``table_linear`` ``{column}``: requires ``table_rows``; a linear table error (its declared
  conversion's scale ``linear``), converted as the column's conversion declares. To a ``log10``
  output space it is the symmetric log error ``sigma / (value ln 10)``, on the converted linear
  value of the same row (so the value column must be linear too); to a ``linear`` output space it
  is the converted sigma itself;
* ``table_log`` ``{column}``: requires ``table_rows``; a ``log10`` table error, used as the table
  gives it, for a ``log10`` output space;
* ``table_log_asymmetric`` ``{low, high}``: requires ``table_rows``; a pair of ``log10`` table
  errors (normally the columns of ``err_low`` and ``err_high``), positive magnitudes (a negative
  cell is refused, naming its column and row), of which the larger, per column, is used, as its
  provenance records;
* ``table_sum`` ``{columns: [...]}``: requires ``table_rows``; components of a ``log10`` error that
  the source table's header states are summable, added linearly (their plain sum), for a ``log10``
  output space; a negative component cell is refused, naming its column and row;
* ``bootstrap_median`` ``{n_boot, seed}``: requires ``table_objects``; for a table of objects, the
  standard error of each bin's median: the standard deviation (``ddof=1``) of ``n_boot`` bootstrap
  medians from ``mimic_observations.binned_median`` on the table's converted x and ``log10`` y,
  binned on the model-space edges with the statistic's ``min_count`` (NaN where a bin holds fewer),
  from ``numpy.random.default_rng(seed)``; for a ``log10`` output space;
* ``assumed`` ``{sigma, label}``: requires nothing and accepts any scale; an assumed error in the
  statistic's output space (``sigma`` finite and positive), the same for every column, labelled
  assumed (``assumed: true`` and its ``label`` in its provenance, so in every report): the declared
  tolerance of an analytic target, or an error a table does not give.
* ``column_sigmas`` ``{sigmas, label}``: requires nothing and accepts any scale; one sigma per
  column, ``sigmas`` mapping each masked column's label to a finite number of at least zero in the
  statistic's output space, ``label`` saying where they come from (``column_sigmas: true``, the
  ``sigmas`` and the ``label`` in its provenance). A column without an entry has a NaN sigma, which
  a fit definition refuses for a masked column; an entry whose label is no column of the statistic
  is refused.

A column a model names must be one the target declares, through an error role (``err``,
``err_low``, ``err_high``) or the table target's ``columns:``; the statistic's coordinate (role
``x``) or value (role ``y``) column is refused as an error column (``bootstrap_median`` reads x and
y as its objects, as it must); the columns one model reads share one scale. A table error column
matched to several rows, or an empty cell, gives a NaN sigma, which a fit definition refuses for a
masked column.

Usage:
    register(registry)  # through mimic_bench.builtin_components
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Mapping

import numpy as np
from mimic_bench.calibration_spec import _observations
from mimic_bench.component_contracts import (
    TABLE_OBJECTS,
    TABLE_ROWS,
    TABLE_SCALES,
    ErrorModelParseContext,
    ObservedError,
    TableColumn,
    TableObjects,
    TableRows,
    TargetColumn,
)
from mimic_bench.extensions import VALUE_SCALES, Registry

LINEAR = "linear"
LOG10 = "log10"


@dataclass(frozen=True)
class TableErrorModel:
    """A parsed table-cell error model.

    Attributes:
        columns: The table columns it reads, in the order its keys name them.
        table_scale: Their common scale.
        output_scale: The statistic's output scale.
        provenance: How its sigma is made (see the module docstring).
    """

    columns: tuple[str, ...]
    table_scale: str | None
    output_scale: str
    provenance: Mapping[str, Any] = field(compare=False)


@dataclass(frozen=True)
class BootstrapModel:
    """A parsed ``bootstrap_median``.

    Attributes:
        n_boot: The bootstrap medians per bin (at least 2).
        seed: The seed of the one generator drawn from in bin order.
        table_scale: The scale of the table's y.
        provenance: Its parameters.
    """

    n_boot: int
    seed: int
    table_scale: str | None
    provenance: Mapping[str, Any] = field(compare=False)


@dataclass(frozen=True)
class AssumedModel:
    """A parsed ``assumed`` error.

    Attributes:
        sigma: The assumed error, in the statistic's output space.
        label: What it is.
        table_scale: None: it reads no table.
        provenance: ``assumed: true``, its sigma and label.
    """

    sigma: float
    label: str
    table_scale: None
    provenance: Mapping[str, Any] = field(compare=False)


def _same_scale(ctx: ErrorModelParseContext, columns: list[TableColumn], key: str) -> str | None:
    """The one scale of the named columns, refusing a mixture."""
    scales = sorted({str(column.scale) for column in columns})
    if len(scales) > 1:
        named = ", ".join(f"{c.name} ({c.scale})" for c in columns)
        ctx.refuse(key, f"the columns one error model reads must share one scale, found {named}")
    return columns[0].scale


def _single(cells: Any) -> float:
    """The one converted cell of a one-row column; NaN for several rows or none."""
    return float(cells.values[0]) if len(cells.values) == 1 else math.nan


VALUE_ROLES = ("x", "y")
"""The roles of the statistic's coordinate and value, which no table error model takes as an error
column."""


def _error_column(ctx: ErrorModelParseContext, value: Any, key: str) -> TableColumn:
    """The error column ``value`` names, refusing the target's coordinate or value column."""
    column = ctx.column(value, key)
    if column.role in VALUE_ROLES:
        ctx.refuse(
            key,
            f"column {column.name!r} is the target's role {column.role} (its "
            f"{'coordinate' if column.role == 'x' else 'value'}), not an error column",
        )
    return column


def _refuse_negative(data: Mapping[str, Any], columns: tuple[str, ...], what: str) -> None:
    """Refuse a negative cell of ``columns`` in any matched row, naming the column and the row.

    Raises:
        ObservedError: For the first negative cell.
    """
    rows: TableRows = data[TABLE_ROWS]
    for column in columns:
        for entry in rows.columns:
            cells = entry.cells[column]
            for row, value in zip(entry.rows, cells.values, strict=True):
                if value < 0:
                    raise ObservedError(
                        f"table {rows.table!r} column {column!r} row {row} holds the negative "
                        f"error {value!r}; {what} are positive magnitudes"
                    )


def _row_values(data: Mapping[str, Any], column: str) -> np.ndarray:
    """Each target column's one cell of a table column (NaN where it has several rows)."""
    rows: TableRows = data[TABLE_ROWS]
    return np.array([_single(entry.cells[column]) for entry in rows.columns], dtype=np.float64)


class _TableColumnModel:
    """Shared by the one-column table models: ``{column}``."""

    name: str
    requires = frozenset({TABLE_ROWS})
    rule: str

    def parse(
        self, entry: Mapping[str, Any], target: Any, ctx: ErrorModelParseContext
    ) -> TableErrorModel:
        ctx.check_keys(entry, ("column",))
        column = _error_column(ctx, entry["column"], "column")
        return TableErrorModel(
            columns=(column.name,),
            table_scale=column.scale,
            output_scale=ctx.output_scale,
            provenance={"column": column.name, "role": column.role, "rule": self.rule},
        )

    def __repr__(self) -> str:
        return f"<error model {self.name}>"


class TableLinear(_TableColumnModel):
    """``table_linear`` (see the module docstring)."""

    name = "table_linear"
    scales = frozenset({(LINEAR, LOG10), (LINEAR, LINEAR)})
    rule = "linear table error; to log10 as sigma / (value ln 10), to linear as converted"

    def parse(
        self, entry: Mapping[str, Any], target: Any, ctx: ErrorModelParseContext
    ) -> TableErrorModel:
        """As the one-column models, and, for a log10 output space, the value column must be
        linear: sigma / (value ln 10) divides by the linear value."""
        model = super().parse(entry, target, ctx)
        if ctx.output_scale != LOG10:
            return model
        value = ctx.role("y")  # the value the log error divides by (a lookup, not the scale)
        if value is None or value.scale != LINEAR:
            found = "none" if value is None else f"{value.name} ({value.scale})"
            ctx.refuse(
                "column",
                "a linear error goes to a log10 output space as sigma / (value ln 10), which "
                f"needs a linear value column (role y); the target's is {found}",
            )
        return model

    def sigma(
        self,
        model: TableErrorModel,
        data: Mapping[str, Any],
        target_columns: tuple[TargetColumn, ...],
    ) -> np.ndarray:
        sigma = _row_values(data, model.columns[0])
        if model.output_scale == LINEAR:
            return sigma
        rows: TableRows = data[TABLE_ROWS]
        value = np.array([_single(entry.value) for entry in rows.columns], dtype=np.float64)
        result = np.full(value.shape, np.nan)
        positive = np.isfinite(value) & (value > 0)
        result[positive] = sigma[positive] / (value[positive] * math.log(10.0))
        return result


class TableLog(_TableColumnModel):
    """``table_log`` (see the module docstring)."""

    name = "table_log"
    scales = frozenset({(LOG10, LOG10)})
    rule = "log10 table error, as the table gives it"

    def sigma(
        self,
        model: TableErrorModel,
        data: Mapping[str, Any],
        target_columns: tuple[TargetColumn, ...],
    ) -> np.ndarray:
        return _row_values(data, model.columns[0])


class TableLogAsymmetric:
    """``table_log_asymmetric`` (see the module docstring)."""

    name = "table_log_asymmetric"
    requires = frozenset({TABLE_ROWS})
    scales = frozenset({(LOG10, LOG10)})

    def parse(
        self, entry: Mapping[str, Any], target: Any, ctx: ErrorModelParseContext
    ) -> TableErrorModel:
        ctx.check_keys(entry, ("low", "high"))
        low = _error_column(ctx, entry["low"], "low")
        high = _error_column(ctx, entry["high"], "high")
        if low.name == high.name:
            ctx.refuse("high", f"names the same column as low ({low.name!r})")
        scale = _same_scale(ctx, [low, high], "high")
        return TableErrorModel(
            columns=(low.name, high.name),
            table_scale=scale,
            output_scale=ctx.output_scale,
            provenance={
                "low": low.name,
                "high": high.name,
                "rule": "log10 table errors; the larger of low and high, per column, is used",
            },
        )

    def sigma(
        self,
        model: TableErrorModel,
        data: Mapping[str, Any],
        target_columns: tuple[TargetColumn, ...],
    ) -> np.ndarray:
        """The larger of low and high per column.

        Raises:
            ObservedError: If a low or high cell is negative (errors are positive magnitudes),
                naming the table column and row.
        """
        _refuse_negative(data, model.columns, "an asymmetric pair's errors")
        low, high = (_row_values(data, column) for column in model.columns)
        return np.maximum(low, high)  # NaN when either side is missing

    def __repr__(self) -> str:
        return f"<error model {self.name}>"


class TableSum:
    """``table_sum`` (see the module docstring)."""

    name = "table_sum"
    requires = frozenset({TABLE_ROWS})
    scales = frozenset({(LOG10, LOG10)})

    def parse(
        self, entry: Mapping[str, Any], target: Any, ctx: ErrorModelParseContext
    ) -> TableErrorModel:
        ctx.check_keys(entry, ("columns",))
        columns: list[TableColumn] = []
        for index, value in enumerate(ctx.sequence(entry["columns"], "columns")):
            column = _error_column(ctx, value, f"columns[{index}]")
            if any(existing.name == column.name for existing in columns):
                ctx.refuse(f"columns[{index}]", f"{column.name!r} is repeated")
            columns.append(column)
        scale = _same_scale(ctx, columns, "columns")
        names = tuple(column.name for column in columns)
        return TableErrorModel(
            columns=names,
            table_scale=scale,
            output_scale=ctx.output_scale,
            provenance={
                "columns": list(names),
                "rule": "summable log10 error components, added linearly",
            },
        )

    def sigma(
        self,
        model: TableErrorModel,
        data: Mapping[str, Any],
        target_columns: tuple[TargetColumn, ...],
    ) -> np.ndarray:
        """The components' plain sum per column.

        Raises:
            ObservedError: If a component cell is negative, naming the table column and row.
        """
        _refuse_negative(data, model.columns, "summable error components")
        return np.sum([_row_values(data, column) for column in model.columns], axis=0)

    def __repr__(self) -> str:
        return f"<error model {self.name}>"


class BootstrapMedian:
    """``bootstrap_median`` (see the module docstring)."""

    name = "bootstrap_median"
    requires = frozenset({TABLE_OBJECTS})
    scales = frozenset({(LOG10, LOG10)})

    def parse(
        self, entry: Mapping[str, Any], target: Any, ctx: ErrorModelParseContext
    ) -> BootstrapModel:
        ctx.check_keys(entry, ("n_boot", "seed"))
        n_boot = ctx.integer(entry["n_boot"], "n_boot", minimum=2)
        seed = ctx.integer(entry["seed"], "seed", minimum=0)
        value = ctx.role("y")
        if value is None:
            ctx.refuse("", "the target names no value column (role y) for a median")
        value = ctx.column(value.name, "")  # the column its sigma is made from: the table scale
        return BootstrapModel(
            n_boot=n_boot,
            seed=seed,
            table_scale=value.scale,
            provenance={
                "n_boot": n_boot,
                "seed": seed,
                "column": value.name,
                "rule": "standard deviation (ddof 1) of each bin's bootstrap medians",
            },
        )

    def sigma(
        self,
        model: BootstrapModel,
        data: Mapping[str, Any],
        target_columns: tuple[TargetColumn, ...],
    ) -> np.ndarray:
        objects: TableObjects = data[TABLE_OBJECTS]
        _, _, sigma, _ = _observations().binned_median(
            objects.x,
            objects.y,
            np.asarray(objects.model_edges, dtype=np.float64),
            objects.min_count,
            model.n_boot,
            model.seed,
        )
        return sigma

    def __repr__(self) -> str:
        return f"<error model {self.name}>"


class Assumed:
    """``assumed`` (see the module docstring)."""

    name = "assumed"
    requires = frozenset()
    scales = frozenset(
        (table, output) for table in (None, *TABLE_SCALES) for output in VALUE_SCALES
    )

    def parse(
        self, entry: Mapping[str, Any], target: Any, ctx: ErrorModelParseContext
    ) -> AssumedModel:
        ctx.check_keys(entry, ("sigma", "label"))
        sigma = ctx.number(entry["sigma"], "sigma")
        if sigma <= 0:
            ctx.refuse("sigma", f"must be positive, found {sigma!r}")
        label = ctx.one_line(entry["label"], "label")
        return AssumedModel(
            sigma=sigma,
            label=label,
            table_scale=None,
            provenance={"assumed": True, "sigma": sigma, "label": label},
        )

    def sigma(
        self,
        model: AssumedModel,
        data: Mapping[str, Any],
        target_columns: tuple[TargetColumn, ...],
    ) -> np.ndarray:
        return np.full(len(target_columns), model.sigma)

    def __repr__(self) -> str:
        return f"<error model {self.name}>"


@dataclass(frozen=True)
class ColumnSigmasModel:
    """A parsed ``column_sigmas`` error.

    Attributes:
        sigmas: Each named column's label and sigma, in the statistic's output space, in spec
            order.
        label: Where they come from.
        table_scale: None: it reads no table.
        provenance: ``column_sigmas: true``, the sigmas and the label.
    """

    sigmas: tuple[tuple[str, float], ...]
    label: str
    table_scale: None
    provenance: Mapping[str, Any] = field(compare=False)


class ColumnSigmas:
    """``column_sigmas`` (see the module docstring)."""

    name = "column_sigmas"
    requires = frozenset()
    scales = Assumed.scales

    def parse(
        self, entry: Mapping[str, Any], target: Any, ctx: ErrorModelParseContext
    ) -> ColumnSigmasModel:
        ctx.check_keys(entry, ("sigmas", "label"))
        raw = entry["sigmas"]
        if not isinstance(raw, Mapping) or not raw:
            ctx.refuse("sigmas", "must be a non-empty mapping of column labels to sigmas")
        sigmas = []
        for label, value in raw.items():
            key = f"sigmas.{label}"
            if not isinstance(label, str):
                ctx.refuse("sigmas", f"a column label must be text, found {label!r}")
            sigma = ctx.number(value, key)
            if sigma < 0:
                ctx.refuse(key, f"must not be negative, found {sigma!r}")
            sigmas.append((label, sigma))
        label = ctx.one_line(entry["label"], "label")
        return ColumnSigmasModel(
            sigmas=tuple(sigmas),
            label=label,
            table_scale=None,
            provenance={"column_sigmas": True, "sigmas": dict(sigmas), "label": label},
        )

    def sigma(
        self,
        model: ColumnSigmasModel,
        data: Mapping[str, Any],
        target_columns: tuple[TargetColumn, ...],
    ) -> np.ndarray:
        """Each column's entry, NaN where it has none.

        Raises:
            ObservedError: If an entry's label is no column of the statistic.
        """
        given = dict(model.sigmas)
        labels = {column.label for column in target_columns}
        unknown = [label for label in given if label not in labels]
        if unknown:
            raise ObservedError(
                f"sigmas: {unknown[0]!r} is no column of the statistic (columns: "
                f"{', '.join(column.label for column in target_columns)})"
            )
        return np.array([given.get(column.label, math.nan) for column in target_columns])

    def __repr__(self) -> str:
        return f"<error model {self.name}>"


ERROR_MODELS = (
    TableLinear(),
    TableLog(),
    TableLogAsymmetric(),
    TableSum(),
    BootstrapMedian(),
    Assumed(),
    ColumnSigmas(),
)
"""The built-in error models, in the order they are registered."""


def register(registry: Registry) -> None:
    """Register the built-in error models."""
    for model in ERROR_MODELS:
        registry.register_error_model(model)
