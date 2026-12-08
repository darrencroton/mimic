"""The agreement of the searches' best points, judged against their null control.

The null control is each search's start-batch best (:func:`start_batch_best`): what the searches'
starts already gave. The best scores agree when their spread (largest minus smallest) is at most
``score_null_fraction`` (:data:`~mimic_bench.benchmark_base.DEFAULT_SCORE_NULL_FRACTION` by
default) times the spread of the start-batch best scores, so the searches must narrow the spread
their starts had, and the null control, judged against itself, never agrees by chance. Each
constrained parameter agrees when the spread of the searches' best values, in its scale coordinate
(log10 of the value for a ``log`` parameter), is at most the width of its posterior's 68% central
interval in the same coordinate. The searches agree when the scores and every constrained parameter
do; every value is reported beside its comparison, and :func:`tightening` states how much the
searches narrowed each spread over the null's.

The rule is conservative in one case: when the start-batch bests already agree about as closely
as the final scores can, the searches cannot halve their spread and the scores read "differ"; the
tightening shows it.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Sequence

from mimic_bench.benchmark_base import (
    AGREEMENT_LEVEL,
    DEFAULT_SCORE_NULL_FRACTION,
    BenchmarkError,
)
from mimic_bench.posterior import Summary
from mimic_bench.search import SWARM
from mimic_bench.searches import SwarmPoint, SwarmRun
from mimic_bench.store_files import number


@dataclass(frozen=True)
class ParameterAgreement:
    """One constrained parameter's agreement across the swarms.

    Attributes:
        values: Each swarm's best value in the parameter's scale coordinate.
        spread: The largest of ``values`` minus the smallest.
        width: The posterior's 68% interval width in the scale coordinate.
        agree: ``spread <= width``.
    """

    name: str
    values: tuple[float, ...]
    spread: float
    width: float
    agree: bool

    def as_json(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "best_scale_coordinates": list(self.values),
            "spread": self.spread,
            "interval_68_width": self.width,
            "agree": self.agree,
        }


@dataclass(frozen=True)
class NullControl:
    """The searches' start-batch bests: their scores and spread (``+inf`` when one is not
    finite), and each judged parameter's values in its scale coordinate and spread. It is the
    reference the searches are judged against, not judged itself."""

    scores: tuple[float, ...]
    spread: float
    parameters: tuple[tuple[str, tuple[float, ...], float], ...]

    def as_json(self) -> dict[str, Any]:
        return {
            "best_scores": [number(value) for value in self.scores],
            "spread": number(self.spread),
            "parameters": [
                {"name": name, "best_scale_coordinates": list(values), "spread": spread}
                for name, values, spread in self.parameters
            ],
        }


@dataclass(frozen=True)
class Agreement:
    """What :func:`agreement` returns.

    Attributes:
        spread: The largest score minus the lowest (``+inf`` when one is not finite).
        allowed: ``score_null_fraction x null.spread`` (NaN when the null's spread is not finite).
        scores_agree: ``spread <= allowed`` (False when a score is not finite).
        null: The null control.
    """

    scores: tuple[float, ...]
    lowest: float
    spread: float
    allowed: float
    score_null_fraction: float
    scores_agree: bool
    parameters: tuple[ParameterAgreement, ...]
    null: NullControl

    @property
    def agree(self) -> bool:
        """The scores and every constrained parameter agree."""
        return self.scores_agree and all(entry.agree for entry in self.parameters)

    def as_json(self) -> dict[str, Any]:
        return {
            "best_scores": [number(value) for value in self.scores],
            "lowest": number(self.lowest),
            "spread": number(self.spread),
            "allowed": number(self.allowed),
            "score_null_fraction": self.score_null_fraction,
            "scores_agree": self.scores_agree,
            "parameters": [entry.as_json() for entry in self.parameters],
            "agree": self.agree,
            "null": self.null.as_json(),
        }


def _scale_coordinate(unit: float, bounds: Sequence[float], scale: str) -> float:
    """A unit coordinate's scale coordinate (log10 of the value for ``log``)."""
    low, high = (float(b) for b in bounds)
    if scale == "log":
        return math.log10(low) + unit * (math.log10(high) - math.log10(low))
    return low + unit * (high - low)


def _spreads(points: Sequence[SwarmPoint], posterior: Summary, constrained: Sequence[str]):
    """The points' scores and their spread, and each constrained parameter's posterior summary
    entry, values in its scale coordinate and spread."""
    scores = tuple(float(point.score) for point in points)
    finite = all(math.isfinite(value) for value in scores)
    spread = max(scores) - min(scores) if finite else math.inf
    by_name = {entry.name: (index, entry) for index, entry in enumerate(posterior.parameters)}
    parameters = []
    for name in constrained:
        if name not in by_name:
            raise BenchmarkError(f"constrained parameter {name!r} is not the posterior's")
        index, entry = by_name[name]
        values = tuple(
            _scale_coordinate(point.unit[index], entry.bounds, entry.scale) for point in points
        )
        parameters.append((entry, values, max(values) - min(values)))
    return scores, spread, parameters


def start_batch_best(swarm: SwarmRun) -> SwarmPoint:
    """The lowest-score point of the swarm's start batch (generation 1), the earliest on a tie."""
    return min(
        (p for p in swarm.history if p.phase == SWARM and p.generation == 1),
        key=lambda point: point.score,
    )


def agreement(
    swarms: Sequence[SwarmRun],
    posterior: Summary,
    constrained: Sequence[str],
    *,
    score_null_fraction: float = DEFAULT_SCORE_NULL_FRACTION,
) -> Agreement:
    """Whether the swarms' best points agree, by the rule in the module docstring.

    Args:
        swarms: The swarms (at least one).
        posterior: The posterior's summary, with a 68% interval per parameter.
        constrained: The parameters judged, by name.
        score_null_fraction: The scores' spread may be at most this fraction of the null's.

    Raises:
        BenchmarkError: If no swarm is given or a constrained parameter is not the posterior's.
        PosteriorError: If the summary has no 68% interval.
    """
    if not swarms:
        raise BenchmarkError("agreement needs at least one swarm")
    scores, spread, searched = _spreads([s.best for s in swarms], posterior, constrained)
    null_scores, null_spread, null = _spreads(
        [start_batch_best(s) for s in swarms], posterior, constrained
    )
    allowed = score_null_fraction * null_spread if math.isfinite(null_spread) else math.nan
    parameters = []
    for entry, values, value_spread in searched:
        interval = entry.interval(AGREEMENT_LEVEL)
        width = interval.scale_coordinate[1] - interval.scale_coordinate[0]
        parameters.append(
            ParameterAgreement(entry.name, values, value_spread, width, bool(value_spread <= width))
        )
    return Agreement(
        scores=scores,
        lowest=min(scores),
        spread=spread,
        allowed=allowed,
        score_null_fraction=float(score_null_fraction),
        scores_agree=bool(math.isfinite(spread) and spread <= allowed),
        parameters=tuple(parameters),
        null=NullControl(null_scores, null_spread, tuple((e.name, v, s) for e, v, s in null)),
    )


def tightening(agreed: Agreement) -> dict[str, Any]:
    """How much the searches tightened each spread over the null control's: the searches' spread
    over the null's, for the best scores (``scores``) and each judged parameter (``parameters``,
    by name), below 1 where the searches agree more closely than their start batches. A ratio is
    None when either spread is not finite or the null's is 0."""

    def ratio(spread: float, null_spread: float) -> float | None:
        finite = math.isfinite(spread) and math.isfinite(null_spread)
        return spread / null_spread if finite and null_spread > 0 else None

    return {
        "scores": ratio(agreed.spread, agreed.null.spread),
        "parameters": {
            entry.name: ratio(entry.spread, spread)
            for entry, (_, _, spread) in zip(agreed.parameters, agreed.null.parameters, strict=True)
        },
    }
