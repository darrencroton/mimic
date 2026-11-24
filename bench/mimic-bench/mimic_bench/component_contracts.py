"""The observation-side and training-side component contracts.

:mod:`mimic_bench.extensions` holds the registry, the extension loader and the reduction-side
contracts (statistic kinds), and is hashed into the reducer-set identity. This module holds the
contracts of the components that compare a statistic with a target and turn its reductions into
training columns: target kinds and target columns here, and error models, the capability data a
target hands an error model, target functions and column transforms as they are added beside them.
It is not hashed into the reducer-set identity, so a change here, or in a component written against
it, never invalidates a stored reduction; such components live in their own extension files (the
file-split rule of :mod:`mimic_bench.extensions`).

The target-kind contract
------------------------

A statistic may name a ``target``: what its values are compared with. The block's ``kind`` names a
registered target kind; without ``kind`` the registry's single default target kind is used. A
statistic without a target is still reduced (its bin edges are then declared in model coordinates)
but cannot be compared with anything. A target kind (:class:`TargetKind`) has these attributes
(:data:`mimic_bench.extensions.TARGET_KIND_ATTRIBUTES`):

* ``name``: the kind's name, the value of a target's ``kind`` key;
* ``default``: a boolean; True for at most one registered target kind;
* ``provides``: the set of capability names it can hand an error model (for example
  ``table_rows``, ``table_objects``);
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
* ``observed(target, target_columns, error_model)``: per :class:`TargetColumn`, the target value
  in the statistic's output space, its sigma from the error model and the provenance.

Target columns
--------------

A statistic's columns are named by one function, :func:`target_columns`, and nowhere else: the
target side and the column transforms both receive its output, so their labels agree.

Usage:
    columns = target_columns(spec.statistics[0])
    [column.label for column in columns]
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, NoReturn, Protocol

from mimic_bench.extensions import ExtensionError, ParseContext, TargetNeeds

LABEL_FORMAT = "%.6g"
"""How each declared edge is written in a bin column's label."""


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


class TargetKind(Protocol):
    """A target kind: the contract in the module docstring, attribute by attribute."""

    name: str
    default: bool
    provides: frozenset[str]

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

    def observed(self, target: Any, target_columns: tuple[TargetColumn, ...], error_model: Any):
        """Per target column: the target value, its sigma and the provenance."""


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
