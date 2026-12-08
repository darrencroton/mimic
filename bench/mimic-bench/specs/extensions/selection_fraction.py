"""An extension file: the statistic kind ``selection_fraction``, the fraction of galaxies that
satisfy a declared selection, in bins of one property or per snapshot.

The worked example of a statistic kind; its training side is ``selection_fraction_columns.py``,
which a spec lists after this file. A spec declares::

    - name: quiescent_fraction
      kind: selection_fraction
      satisfy: [{ratio: [StarFormationRate, StellarMass], below: 1.0e-11}]
      property: StellarMass          # optional, with bins: the binned property
      bins: {edges: [9.0, 9.5, 10.0, 10.5, 11.0]}   # in log10 of it
      snapshots: [63]                # exactly one when binned, one or more otherwise
      select: [{property: Type, in: [0]}]           # optional: the core's own selection

``satisfy`` takes the grammar of ``select`` (the README's *Selections*), parsed by the context's
``selection``, and is evaluated by the core's :func:`mimic_bench.reduction.selection_mask`, so its
thresholds are in the units ``select``'s are: a mass in Msun, ``Msun/yr`` as it is, a label of
:data:`mimic_bench.reduction.SELECTION_RAW_UNITS` as written (the quiescent threshold above is in
1/yr). Unlike ``select``, an integer property beyond 2^53 in magnitude arrives as float64 and is
compared inexactly.

The galaxies counted are those the statistic's ``select`` keeps (the core applies it before
``reduce``). Binned, each bin of log10 of ``property`` (``[lo, hi)``, the last closed) counts its
galaxies ``n`` and those satisfying the clauses; a galaxy whose property is zero is in no bin, and
a negative one is refused. Per snapshot, ``n`` is every galaxy counted. The fraction and its
binomial variance are the columns file's.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from mimic_bench.extensions import TargetNeeds
from mimic_bench.reducers import log10_or_nan
from mimic_bench.reduction import SELECTION_RAW_UNITS, selection_mask

KIND_NAME = "selection_fraction"
"""The kind's registered name, the value of a statistic's ``kind``."""


# A definition is a frozen value (the contract's ``parse``); the loader keeps this module in
# ``sys.modules`` while it executes, so a dataclass under ``from __future__ import annotations``
# works.
@dataclass(frozen=True)
class SelectionFractionDefinition:
    """A ``selection_fraction`` statistic's keys: its canonical ``satisfy`` clauses, its
    snapshots in spec order, and the binned property with its declared log10 edges (both None
    for one column per snapshot)."""

    satisfy: tuple[dict, ...]
    snapshots: tuple[int, ...]
    property: str | None
    edges: tuple[float, ...] | None


def _clause_properties(clauses) -> tuple[str, ...]:
    """The properties the clauses read, in clause order, each once."""
    names = (name for clause in clauses for name in clause.get("ratio") or (clause["property"],))
    return tuple(dict.fromkeys(names))


def _satisfying(definition: SelectionFractionDefinition, row) -> np.ndarray:
    """One boolean per galaxy of one snapshot's fields: True when it satisfies every clause."""
    count = next(iter(row.values())).values.size
    return selection_mask(definition.satisfy, count, lambda name: row[name].values)


class SelectionFraction:
    """The ``selection_fraction`` statistic kind (see the module docstring)."""

    name = KIND_NAME

    def parse(self, entry, ctx) -> SelectionFractionDefinition:
        # Every refusal goes through ctx, so it names the spec file and the dotted key.
        ctx.check_keys(entry, ("satisfy", "snapshots"), ("property", "bins"))
        if ("property" in entry) != ("bins" in entry):
            ctx.refuse("bins" if "property" in entry else "property", "give property and bins")
        binned = "bins" in entry
        return SelectionFractionDefinition(
            satisfy=ctx.selection(entry["satisfy"], "satisfy"),
            snapshots=ctx.snapshots(entry["snapshots"], "snapshots", count=1 if binned else None),
            property=ctx.text(entry["property"], "property") if binned else None,
            edges=ctx.edges(entry["bins"], "bins") if binned else None,
        )

    def snapshots(self, definition: SelectionFractionDefinition) -> tuple[int, ...]:
        return definition.snapshots

    # Every field the kind reads, the binned property and each clause's, so the core reads and
    # converts them all.
    def properties(self, definition: SelectionFractionDefinition) -> tuple[str, ...]:
        binned = () if definition.property is None else (definition.property,)
        return tuple(dict.fromkeys((*binned, *_clause_properties(definition.satisfy))))

    # The units boundary: the labels select accepts beside the converted ones, taken as written.
    def raw_units(self, definition: SelectionFractionDefinition) -> tuple[str, ...]:
        return SELECTION_RAW_UNITS

    def declared_edges(self, definition: SelectionFractionDefinition) -> tuple[float, ...] | None:
        return definition.edges

    # A fraction is linear; layout bins exactly when declared_edges is not None.
    def target_needs(self, definition: SelectionFractionDefinition) -> TargetNeeds:
        layout = "snapshots" if definition.edges is None else "bins"
        return TargetNeeds(layout, "linear", "one_per_column")

    # The model-side keys; the core adds the snapshots, edges, raw units and volume itself.
    def identity(self, definition: SelectionFractionDefinition) -> dict:
        return {"satisfy": list(definition.satisfy), "property": definition.property}

    # Pure: one shared instance reduces every statistic of the kind, from several threads.
    def reduce(self, definition: SelectionFractionDefinition, fields, ctx) -> dict:
        kept = {snapshot: _satisfying(definition, fields[snapshot]) for snapshot in fields}
        first = fields[definition.snapshots[0]]
        if definition.property is None:
            n = [kept[snapshot].size for snapshot in definition.snapshots]
            satisfying = [np.count_nonzero(kept[snapshot]) for snapshot in definition.snapshots]
        else:
            # ctx.edges are the model-space edges, in log10 of the property's units.
            x = log10_or_nan(first[definition.property].values)
            binned = np.isfinite(x)
            n, _ = np.histogram(x[binned], bins=ctx.edges)
            satisfying, _ = np.histogram(x[binned & kept[definition.snapshots[0]]], bins=ctx.edges)
        return {
            "kind": self.name,
            "snapshots": list(definition.snapshots),
            "property": definition.property,
            "edges": None if ctx.edges is None else list(ctx.edges),
            "unit_labels": {name: field.unit_label for name, field in first.items()},
            "units": {name: field.units for name, field in first.items()},
            "n": np.asarray(n, dtype=np.int64),
            "satisfying": np.asarray(satisfying, dtype=np.int64),
        }

    def output_space(self, definition: SelectionFractionDefinition) -> str:
        return "fraction (dimensionless)"


def register(registry) -> None:
    """Register the ``selection_fraction`` statistic kind, and nothing else: a file that
    registers a statistic kind is reduction-side only, so its bytes alone enter the reducer-set
    identity."""
    registry.register_statistic_kind(SelectionFraction())
