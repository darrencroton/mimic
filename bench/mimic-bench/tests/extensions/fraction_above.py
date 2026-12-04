"""An extension file outside ``mimic_bench``: the statistic kind ``fraction_above``.

The outside-kind control of the bench's modularity. A spec that lists this file in its
``extensions`` may declare::

    - name: <name>
      kind: fraction_above
      property: <an output field>
      threshold: <a number, in the property's units as the core passes them>
      snapshots: [<snapshot>, ...]

and each run is reduced, per snapshot, to the number of galaxies ``n`` and the number ``above``
whose value exceeds the threshold (strictly). The threshold is in the units the core hands the
kind: h-free ``Msun`` for a mass, ``Msun/yr`` for a rate, and, for a dimensionless property, the
value as the run wrote it. Mimic's output schema labels a dimensionless property
``dimensionless`` (``Type``, in ``src/core/core_properties.yaml``); the bench's synthetic outputs
label one ``none``; this kind lists both in ``raw_units``. Any other label (a position's
``Mpc/h``, say) is refused by the core before the kind sees it. It has no
bins; its columns are one per snapshot, its values the linear fraction ``above / n``.

It registers only a statistic kind, as the file-split rule requires of a reduction-side file; its
observation- and training-side components live in another file. The definition is a frozen
dataclass under ``from __future__ import annotations``, which the loader supports by entering the
module in ``sys.modules`` while it executes.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from mimic_bench.extensions import TargetNeeds

KIND_NAME = "fraction_above"
"""The kind's registered name."""

RAW_UNITS = ("dimensionless", "none")
"""The schema unit labels this kind accepts unconverted: a dimensionless property, as Mimic labels
it and as the bench's synthetic outputs label it."""


@dataclass(frozen=True)
class FractionAboveDefinition:
    """A ``fraction_above`` statistic's keys.

    Attributes:
        property: The output field compared with the threshold.
        threshold: The threshold, in the units the core passes the property in.
        snapshots: The snapshots, in spec order.
    """

    property: str
    threshold: float
    snapshots: tuple[int, ...]


class FractionAbove:
    """The ``fraction_above`` statistic kind."""

    name = KIND_NAME

    def parse(self, entry, ctx) -> FractionAboveDefinition:
        ctx.check_keys(entry, ("property", "threshold", "snapshots"))
        return FractionAboveDefinition(
            property=ctx.text(entry["property"], "property"),
            threshold=ctx.number(entry["threshold"], "threshold"),
            snapshots=ctx.snapshots(entry["snapshots"], "snapshots"),
        )

    def snapshots(self, definition: FractionAboveDefinition) -> tuple[int, ...]:
        return definition.snapshots

    def properties(self, definition: FractionAboveDefinition) -> tuple[str, ...]:
        return (definition.property,)

    def raw_units(self, definition: FractionAboveDefinition) -> tuple[str, ...]:
        return RAW_UNITS

    def declared_edges(self, definition: FractionAboveDefinition) -> None:
        return None

    def target_needs(self, definition: FractionAboveDefinition) -> TargetNeeds:
        return TargetNeeds("snapshots", "linear", "one_per_column")

    def identity(self, definition: FractionAboveDefinition) -> dict:
        return {
            "property": definition.property,
            "threshold": definition.threshold,
            "snapshots": list(definition.snapshots),
        }

    def reduce(self, definition: FractionAboveDefinition, fields, ctx) -> dict:
        rows = [fields[snapshot][definition.property] for snapshot in definition.snapshots]
        return {
            "kind": self.name,
            "snapshots": list(definition.snapshots),
            "property": definition.property,
            "unit_label": rows[0].unit_label,
            "units": rows[0].units,
            "threshold": definition.threshold,
            "n": np.array([row.values.size for row in rows], dtype=np.int64),
            "above": np.array(
                [np.count_nonzero(row.values > definition.threshold) for row in rows],
                dtype=np.int64,
            ),
        }

    def output_space(self, definition: FractionAboveDefinition) -> str:
        return "fraction (dimensionless)"


def register(registry) -> None:
    """Register the ``fraction_above`` statistic kind."""
    registry.register_statistic_kind(FractionAbove())
