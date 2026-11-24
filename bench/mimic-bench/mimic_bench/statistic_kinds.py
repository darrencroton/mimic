"""The built-in statistic kinds: a mass function, a binned median and a density.

Each is a statistic kind (:class:`mimic_bench.extensions.StatisticKind`) registered by
:func:`register`, which :mod:`mimic_bench.builtin_components` calls for every spec load. Each
validates its own keys of a ``statistics`` entry (the core reads the common keys, the loader's
:data:`mimic_bench.calibration_spec.COMMON_STATISTIC_KEYS`) and reduces through the pure reducers
of :mod:`mimic_bench.reducers`, whose units it records beside its values. This file is hashed into
the reducer-set identity: any edit to it, docstrings included, re-keys every stored reduction.

The kinds and their keys, all required:

* ``mass_function``: ``property`` (a mass), exactly one of ``snapshots``, ``bins: {edges}`` in
  log10 of the declared coordinate. Its result: the model-space ``edges``, the ``counts`` of
  galaxies with a positive mass per bin, ``phi`` in comoving h-free Mpc^-3 dex^-1 and ``n_zero``,
  the galaxies of zero mass. Columns: one per bin; values log10 phi; a table target holds one row
  per bin.
* ``binned_median``: ``x_property`` and ``y_property``, exactly one of ``snapshots``, ``bins:
  {edges}`` in log10 of x, ``min_count`` (at least 1). Its result: the ``median`` of log10 y per
  bin of log10 x over the galaxies with both positive and the 16th and 84th percentiles ``p16``
  and ``p84`` of the same values in the same log10 space (each NaN below ``min_count``), the
  ``count`` per bin, the galaxies ``dropped`` per bin (y zero) and ``dropped_no_x`` (x zero).
  Columns: one per bin; values log10; a table target holds one row per object, which it bins
  itself.
* ``density``: ``property``, one or more ``snapshots``. Its result: per snapshot, the sum of every
  galaxy's value (zeros included) over the comoving h-free volume, the galaxies summed, and the
  raw h-free ``sum`` of their values with the ``sum_sq`` of their squares (free of the volume, so
  a noise model's ratio ``sum_sq / sum^2`` needs no volume). Columns: one per snapshot; values
  log10 density; a table target holds the rows its per-snapshot ``matches`` name.

Every kind reads its properties converted by the core (masses in Msun, rates in Msun/yr) and lists
no raw unit label, so a property with any other label is refused before it reaches the kind.

Usage:
    register(registry)  # through mimic_bench.builtin_components
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

import numpy as np
from mimic_bench.extensions import Field, ParseContext, ReduceContext, Registry, TargetNeeds
from mimic_bench.reducers import (
    DENSITY_UNITS,
    MASS_FUNCTION_UNITS,
    binned_median,
    density,
    log10_or_nan,
    mass_function,
    sums,
)

STATISTIC_KEYS = {
    "mass_function": ("snapshots", "property", "bins"),
    "binned_median": ("snapshots", "x_property", "y_property", "bins", "min_count"),
    "density": ("snapshots", "property"),
}
"""For each kind, its keys of a ``statistics`` entry beside the loader's common keys
(:data:`mimic_bench.calibration_spec.COMMON_STATISTIC_KEYS`), all required; any other key is
refused."""


@dataclass(frozen=True)
class MassFunctionDefinition:
    """A mass function's keys.

    Attributes:
        property: The mass field counted.
        snapshots: Its one snapshot.
        edges: The bin edges as declared (log10 of the declared mass coordinate).
    """

    property: str
    snapshots: tuple[int, ...]
    edges: tuple[float, ...]


@dataclass(frozen=True)
class BinnedMedianDefinition:
    """A binned median's keys.

    Attributes:
        x_property: The field binned.
        y_property: The field whose median is taken.
        snapshots: Its one snapshot.
        edges: The bin edges as declared (log10 of the declared x coordinate).
        min_count: The fewest galaxies a bin needs for a median.
    """

    x_property: str
    y_property: str
    snapshots: tuple[int, ...]
    edges: tuple[float, ...]
    min_count: int


@dataclass(frozen=True)
class DensityDefinition:
    """A density's keys.

    Attributes:
        property: The field summed.
        snapshots: Its snapshots, in spec order.
    """

    property: str
    snapshots: tuple[int, ...]


class _Kind:
    """What the three built-in kinds share: snapshots from the definition, no raw units, the
    declared edges where the definition has them."""

    name = ""

    def snapshots(self, definition: Any) -> tuple[int, ...]:
        return definition.snapshots

    def raw_units(self, definition: Any) -> tuple[str, ...]:
        return ()

    def declared_edges(self, definition: Any) -> tuple[float, ...] | None:
        return getattr(definition, "edges", None)

    def __repr__(self) -> str:
        return f"<statistic kind {self.name}>"


class MassFunction(_Kind):
    """The ``mass_function`` kind (see the module docstring)."""

    name = "mass_function"

    def parse(self, entry: Mapping[str, Any], ctx: ParseContext) -> MassFunctionDefinition:
        ctx.check_keys(entry, STATISTIC_KEYS[self.name])
        snapshots = ctx.snapshots(entry["snapshots"], "snapshots", count=1)
        edges = ctx.edges(entry["bins"], "bins")
        return MassFunctionDefinition(ctx.text(entry["property"], "property"), snapshots, edges)

    def properties(self, definition: MassFunctionDefinition) -> tuple[str, ...]:
        return (definition.property,)

    def target_needs(self, definition: MassFunctionDefinition) -> TargetNeeds:
        return TargetNeeds("bins", "log10", "one_per_column")

    def identity(self, definition: MassFunctionDefinition) -> dict[str, Any]:
        return {"property": definition.property, "snapshots": list(definition.snapshots)}

    def reduce(
        self,
        definition: MassFunctionDefinition,
        fields: Mapping[int, Mapping[str, Field]],
        ctx: ReduceContext,
    ) -> dict[str, Any]:
        snapshot = definition.snapshots[0]
        mass = fields[snapshot][definition.property]
        counts, phi, n_zero = mass_function(mass.values, ctx.edges, ctx.volume)
        return {
            "kind": self.name,
            "snapshot": snapshot,
            "property": definition.property,
            "unit_label": mass.unit_label,
            "n_galaxies": int(mass.values.size),
            "edges": np.asarray(ctx.edges),
            "counts": counts,
            "phi": phi,
            "n_zero": n_zero,
            "units": {"edges": f"log10({mass.units})", "phi": MASS_FUNCTION_UNITS},
        }

    def output_space(self, definition: MassFunctionDefinition) -> str:
        return f"log10 phi, phi in {MASS_FUNCTION_UNITS}"


class BinnedMedian(_Kind):
    """The ``binned_median`` kind (see the module docstring)."""

    name = "binned_median"

    def parse(self, entry: Mapping[str, Any], ctx: ParseContext) -> BinnedMedianDefinition:
        ctx.check_keys(entry, STATISTIC_KEYS[self.name])
        snapshots = ctx.snapshots(entry["snapshots"], "snapshots", count=1)
        edges = ctx.edges(entry["bins"], "bins")
        min_count = ctx.integer(entry["min_count"], "min_count", minimum=1)
        return BinnedMedianDefinition(
            x_property=ctx.text(entry["x_property"], "x_property"),
            y_property=ctx.text(entry["y_property"], "y_property"),
            snapshots=snapshots,
            edges=edges,
            min_count=min_count,
        )

    def properties(self, definition: BinnedMedianDefinition) -> tuple[str, ...]:
        return (definition.x_property, definition.y_property)

    def target_needs(self, definition: BinnedMedianDefinition) -> TargetNeeds:
        return TargetNeeds("bins", "log10", "objects")

    def identity(self, definition: BinnedMedianDefinition) -> dict[str, Any]:
        return {
            "x_property": definition.x_property,
            "y_property": definition.y_property,
            "snapshots": list(definition.snapshots),
            "min_count": definition.min_count,
        }

    def reduce(
        self,
        definition: BinnedMedianDefinition,
        fields: Mapping[int, Mapping[str, Field]],
        ctx: ReduceContext,
    ) -> dict[str, Any]:
        snapshot = definition.snapshots[0]
        x = fields[snapshot][definition.x_property]
        y = fields[snapshot][definition.y_property]
        median = binned_median(
            log10_or_nan(x.values), log10_or_nan(y.values), ctx.edges, definition.min_count
        )
        return {
            "kind": self.name,
            "snapshot": snapshot,
            "x_property": definition.x_property,
            "y_property": definition.y_property,
            "unit_labels": {"x": x.unit_label, "y": y.unit_label},
            "n_galaxies": int(x.values.size),
            "edges": np.asarray(ctx.edges),
            "min_count": definition.min_count,
            "median": median.median,
            "p16": median.p16,
            "p84": median.p84,
            "count": median.count,
            "dropped": median.dropped,
            "dropped_no_x": median.dropped_no_x,
            "units": {
                "edges": f"log10({x.units})",
                "median": f"log10({y.units})",
                "p16": f"log10({y.units})",
                "p84": f"log10({y.units})",
            },
        }

    def output_space(self, definition: BinnedMedianDefinition) -> str:
        return f"log10 of the median {definition.y_property}, in h-free units (Msun or Msun/yr)"


class Density(_Kind):
    """The ``density`` kind (see the module docstring)."""

    name = "density"

    def parse(self, entry: Mapping[str, Any], ctx: ParseContext) -> DensityDefinition:
        ctx.check_keys(entry, STATISTIC_KEYS[self.name])
        snapshots = ctx.snapshots(entry["snapshots"], "snapshots")
        return DensityDefinition(ctx.text(entry["property"], "property"), snapshots)

    def properties(self, definition: DensityDefinition) -> tuple[str, ...]:
        return (definition.property,)

    def target_needs(self, definition: DensityDefinition) -> TargetNeeds:
        return TargetNeeds("snapshots", "log10", "one_per_column")

    def identity(self, definition: DensityDefinition) -> dict[str, Any]:
        return {"property": definition.property, "snapshots": list(definition.snapshots)}

    def reduce(
        self,
        definition: DensityDefinition,
        fields: Mapping[int, Mapping[str, Field]],
        ctx: ReduceContext,
    ) -> dict[str, Any]:
        rows = [fields[snapshot][definition.property] for snapshot in definition.snapshots]
        units = {row.units for row in rows}.pop()
        totals = np.array([sums(row.values) for row in rows], dtype=np.float64).reshape(-1, 2)
        return {
            "kind": self.name,
            "snapshots": list(definition.snapshots),
            "property": definition.property,
            "unit_label": rows[0].unit_label,
            "n_galaxies": np.array([row.values.size for row in rows], dtype=np.int64),
            "density": np.array([density(row.values, ctx.volume) for row in rows]),
            "sum": totals[:, 0],
            "sum_sq": totals[:, 1],
            "units": {"density": DENSITY_UNITS[units], "sum": units, "sum_sq": f"({units})^2"},
        }

    def output_space(self, definition: DensityDefinition) -> str:
        return (
            f"log10 density of {definition.property}, in {DENSITY_UNITS['Msun']} or "
            f"{DENSITY_UNITS['Msun/yr']}"
        )


KINDS = (MassFunction(), BinnedMedian(), Density())
"""The built-in statistic kinds, in the order they are registered."""


def register(registry: Registry) -> None:
    """Register the built-in statistic kinds."""
    for kind in KINDS:
        registry.register_statistic_kind(kind)
