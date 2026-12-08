"""The agreement of the searches' best points, and its null control.

The best scores agree when their spread (largest minus smallest) is at most ``score_margin +
score_fraction x`` the lowest. Each constrained parameter agrees when the spread of the searches'
best values, in its scale coordinate (log10 of the value for a ``log`` parameter), is at most the
width of its posterior's 68% central interval in the same coordinate. The searches agree when the
scores and every constrained parameter do; every value is reported beside its comparison, and the
thresholds are passed in. Under the relative rule (``score_null_fraction`` given) the scores agree
instead when their spread is at most that fraction of the spread of the searches' start-batch best
scores, the null control's. The null control (:func:`null_agreement`) applies the rule to each
search's start-batch best, and :func:`tightening` states how much the searches narrowed each spread
over the null's.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from typing import Any, Sequence

from mimic_bench.benchmark_base import (
    AGREEMENT_LEVEL,
    DEFAULT_SCORE_FRACTION,
    DEFAULT_SCORE_MARGIN,
    BenchmarkError,
    number,
)
from mimic_bench.posterior import Summary
from mimic_bench.search import SWARM
from mimic_bench.searches import SwarmPoint, SwarmRun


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
class Agreement:
    """What :func:`agreement` returns.

    Attributes:
        spread: The largest score minus the lowest (``+inf`` when one is not finite).
        allowed: ``score_margin + score_fraction x lowest``, or under the relative rule
            ``score_null_fraction x`` the spread of the searches' start-batch best scores (NaN
            when that spread is not finite).
        scores_agree: ``spread <= allowed`` (False when a score is not finite).
        score_null_fraction: The relative rule's fraction, or None under the absolute rule.
    """

    scores: tuple[float, ...]
    lowest: float
    spread: float
    allowed: float
    score_margin: float
    score_fraction: float
    scores_agree: bool
    parameters: tuple[ParameterAgreement, ...]
    score_null_fraction: float | None = None

    @property
    def agree(self) -> bool:
        """The scores and every constrained parameter agree."""
        return self.scores_agree and all(entry.agree for entry in self.parameters)

    def as_json(self) -> dict[str, Any]:
        relative = self.score_null_fraction
        return {
            "best_scores": [number(value) for value in self.scores],
            "lowest": number(self.lowest),
            "spread": number(self.spread),
            "allowed": number(self.allowed),
            "score_margin": self.score_margin,
            "score_fraction": self.score_fraction,
            **({} if relative is None else {"score_null_fraction": relative}),
            "scores_agree": self.scores_agree,
            "parameters": [entry.as_json() for entry in self.parameters],
            "agree": self.agree,
        }


def _scale_coordinate(unit: float, bounds: Sequence[float], scale: str) -> float:
    """A unit coordinate's scale coordinate (log10 of the value for ``log``)."""
    low, high = (float(b) for b in bounds)
    if scale == "log":
        return math.log10(low) + unit * (math.log10(high) - math.log10(low))
    return low + unit * (high - low)


def agreement(
    swarms: Sequence[SwarmRun],
    posterior: Summary,
    constrained: Sequence[str],
    *,
    score_margin: float = DEFAULT_SCORE_MARGIN,
    score_fraction: float = DEFAULT_SCORE_FRACTION,
    score_null_fraction: float | None = None,
) -> Agreement:
    """Whether the swarms' best points agree, by the rule in the module docstring.

    Args:
        swarms: The swarms (at least one).
        posterior: The posterior's summary, with a 68% interval per parameter.
        constrained: The parameters judged, by name.
        score_margin, score_fraction: The score thresholds.
        score_null_fraction: When given, the relative rule replaces the score thresholds: the
            scores agree when their spread is at most this fraction of the spread of the swarms'
            start-batch best scores (:func:`start_batch_best`), so they must beat their starts.

    Raises:
        BenchmarkError: If no swarm is given or a constrained parameter is not the posterior's.
        PosteriorError: If the summary has no 68% interval.
    """
    if not swarms:
        raise BenchmarkError("agreement needs at least one swarm")
    scores = tuple(float(swarm.best.score) for swarm in swarms)
    lowest = min(scores)
    finite = all(math.isfinite(value) for value in scores)
    spread = max(scores) - lowest if finite else math.inf
    allowed = score_margin + score_fraction * lowest if math.isfinite(lowest) else math.inf
    if score_null_fraction is not None:
        starts = [start_batch_best(swarm).score for swarm in swarms]
        null_spread = max(starts) - min(starts)
        allowed = score_null_fraction * null_spread if math.isfinite(null_spread) else math.nan
    by_name = {entry.name: (index, entry) for index, entry in enumerate(posterior.parameters)}
    parameters = []
    for name in constrained:
        if name not in by_name:
            raise BenchmarkError(f"constrained parameter {name!r} is not the posterior's")
        index, entry = by_name[name]
        interval = entry.interval(AGREEMENT_LEVEL)
        width = interval.scale_coordinate[1] - interval.scale_coordinate[0]
        values = tuple(
            _scale_coordinate(swarm.best.unit[index], entry.bounds, entry.scale) for swarm in swarms
        )
        value_spread = max(values) - min(values)
        parameters.append(
            ParameterAgreement(name, values, value_spread, width, bool(value_spread <= width))
        )
    return Agreement(
        scores=scores,
        lowest=lowest,
        spread=spread,
        allowed=allowed,
        score_margin=float(score_margin),
        score_fraction=float(score_fraction),
        scores_agree=bool(finite and spread <= allowed),
        parameters=tuple(parameters),
        score_null_fraction=score_null_fraction,
    )


def start_batch_best(swarm: SwarmRun) -> SwarmPoint:
    """The lowest-score point of the swarm's start batch (generation 1), the earliest on a tie."""
    return min(
        (p for p in swarm.history if p.phase == SWARM and p.generation == 1),
        key=lambda point: point.score,
    )


def null_agreement(
    swarms: Sequence[SwarmRun],
    posterior: Summary,
    constrained: Sequence[str],
    *,
    score_margin: float = DEFAULT_SCORE_MARGIN,
    score_fraction: float = DEFAULT_SCORE_FRACTION,
    score_null_fraction: float | None = None,
) -> Agreement:
    """The null control: :func:`agreement`, with the same thresholds, applied to each swarm's
    start-batch best in place of its best, so the score allowance is the null's own
    (``score_margin + score_fraction x`` its lowest score). When the start batches already agree,
    the searches' agreement shows nothing about the search. Under the relative rule the null's
    scores agree only when its spread is 0, since it is judged against itself."""
    return agreement(
        [replace(swarm, best=start_batch_best(swarm)) for swarm in swarms],
        posterior,
        constrained,
        score_margin=score_margin,
        score_fraction=score_fraction,
        score_null_fraction=score_null_fraction,
    )


def tightening(agreed: Agreement, null: Agreement) -> dict[str, Any]:
    """How much the searches tightened each spread over the null control's: the searches' spread
    over the null's, for the best scores (``scores``) and each judged parameter (``parameters``,
    by name), below 1 where the searches agree more closely than their start batches. A ratio is
    None when either spread is not finite or the null's is 0."""

    def ratio(spread: float, null_spread: float) -> float | None:
        finite = math.isfinite(spread) and math.isfinite(null_spread)
        return spread / null_spread if finite and null_spread > 0 else None

    return {
        "scores": ratio(agreed.spread, null.spread),
        "parameters": {
            entry.name: ratio(entry.spread, other.spread)
            for entry, other in zip(agreed.parameters, null.parameters, strict=True)
        },
    }
