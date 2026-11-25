"""A particle swarm that minimises an objective evaluated one batch per generation.

:func:`minimise` moves ``size`` particles through a box (``bounds``, one ``(low, high)`` per
dimension; the benchmark's box is a sub-box of the searched parameters' unit cube) by the
constriction-coefficient update of Clerc and Kennedy (2002)::

    v <- w v + c1 r1 (p - x) + c2 r2 (g - x)
    x <- x + v

with the inertia ``w`` = :data:`INERTIA` (0.7298) and the cognitive and social coefficients ``c1``
= ``c2`` = :data:`ACCELERATION` (1.49618); ``r1`` and ``r2`` uniform on [0, 1), drawn per particle
and dimension; ``p`` a particle's own best point and ``g`` the swarm's best point (a global-best
topology: every particle sees the best point of the whole swarm). Each velocity component is
clamped to half the box's width in its dimension (:data:`VELOCITY_CLAMP`), so one step never
crosses more than half the box. A position that leaves the box is reflected back at the bound it
crossed (``x <- 2 low - x`` below, ``2 high - x`` above) and that velocity component reversed;
since a step is at most half the width, one reflection lands inside, and the result is clipped to
the box against rounding. A dimension of zero width (``low == high``) holds its value.

The start batch is the ``starts`` given (one row per particle, clipped to the box); the starting
velocities are half the distance from each start to a point drawn uniformly in the box (the
standard SPSO 2006 initialisation), within the clamp. Every generation, the start batch first, is
evaluated as one call ``objective_batch(points) -> scores`` on an array of shape (size,
dimensions); a NaN score is taken as ``+inf`` (a point without a value never becomes a best), and
the particles' and the swarm's bests change only on a strictly lower score (the earlier point
keeps a tie). ``generations`` counts the moves after the start batch: zero evaluates the starts
only and returns the best of them, so ``size x (generations + 1)`` points are evaluated in all.

The random draws come from ``numpy.random.default_rng(seed)``: the same arguments and objective
give the same history.

Usage:
    result = minimise(lambda X: np.sum((X - 0.3) ** 2, axis=1), [(0, 1)] * 4, 14, 11, starts, 0)
    result.best.point, result.best.score
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Callable, Sequence

import numpy as np

INERTIA = 0.7298
"""The constriction (inertia) coefficient ``w``."""

ACCELERATION = 1.49618
"""The cognitive and social coefficients ``c1`` = ``c2``."""

VELOCITY_CLAMP = 0.5
"""The largest velocity component, as a fraction of the box's width in its dimension."""


class SwarmError(ValueError):
    """Swarm arguments that cannot be used: bounds that are not a finite box, a size or a number
    of generations that is not a usable integer, starts of the wrong shape or not finite, a seed
    that is not a non-negative integer, or an objective that gives the wrong number of scores. A
    refusal of this library function (the benchmark checks its own settings first)."""


@dataclass(frozen=True)
class Evaluation:
    """One evaluated point.

    Attributes:
        generation: The batch it was evaluated in (0 for the start batch).
        particle: The particle's index.
        point: The point, in the box's coordinates.
        score: Its score (``+inf`` for a point without a value).
    """

    generation: int
    particle: int
    point: tuple[float, ...]
    score: float


@dataclass(frozen=True)
class SwarmResult:
    """What :func:`minimise` returns.

    Attributes:
        history: Every evaluated point, in evaluation order (generation, then particle).
        best: The point with the lowest score (the first evaluated on a tie).
        size, generations, seed: The arguments.
        bounds: The box, one ``(low, high)`` per dimension.
    """

    history: tuple[Evaluation, ...] = field(repr=False)
    best: Evaluation
    size: int
    generations: int
    seed: int
    bounds: tuple[tuple[float, float], ...]


def _check_integer(value: object, name: str, minimum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, np.integer)) or value < minimum:
        raise SwarmError(f"{name} must be an integer of at least {minimum}, found {value!r}")
    return int(value)


def check_bounds(bounds: Sequence[Sequence[float]]) -> np.ndarray:
    """``bounds`` as an array of shape (dimensions, 2), each row a finite ``low <= high``.

    Raises:
        SwarmError: If it is not that.
    """
    try:
        box = np.asarray(bounds, dtype=np.float64)
    except (TypeError, ValueError) as exc:
        raise SwarmError(f"bounds must be (low, high) pairs, found {bounds!r}") from exc
    if box.ndim != 2 or box.shape[1] != 2 or box.shape[0] < 1:
        raise SwarmError(f"bounds must be one (low, high) pair per dimension, found {bounds!r}")
    if not np.all(np.isfinite(box)) or np.any(box[:, 0] > box[:, 1]):
        raise SwarmError(f"bounds must be finite with low <= high, found {box.tolist()}")
    return box


def _scores(objective_batch: Callable[[np.ndarray], Sequence[float]], X: np.ndarray) -> np.ndarray:
    """The objective's scores of one batch, NaN as ``+inf``."""
    scores = np.asarray(objective_batch(X.copy()), dtype=np.float64).reshape(-1)
    if scores.shape != (X.shape[0],):
        raise SwarmError(
            f"the objective gave {scores.size} scores for a batch of {X.shape[0]} points"
        )
    return np.where(np.isnan(scores), math.inf, scores)


def _reflect(X: np.ndarray, V: np.ndarray, low: np.ndarray, high: np.ndarray) -> None:
    """Reflect positions that left the box at the bound crossed, reversing those velocities, in
    place."""
    below = X < low
    above = X > high
    X[below] = (2.0 * low - X)[below]
    X[above] = (2.0 * high - X)[above]
    V[below | above] *= -1.0
    np.clip(X, low, high, out=X)


def minimise(
    objective_batch: Callable[[np.ndarray], Sequence[float]],
    bounds: Sequence[Sequence[float]],
    size: int,
    generations: int,
    starts: Sequence[Sequence[float]],
    seed: int,
) -> SwarmResult:
    """Minimise ``objective_batch`` over ``bounds`` with a particle swarm (see the module
    docstring).

    Args:
        objective_batch: Scores a batch: an array of shape (size, dimensions) to one number per
            row, lower better; NaN or ``+inf`` for a point without a value.
        bounds: One ``(low, high)`` per dimension.
        size: The number of particles, at least 1.
        generations: The moves after the start batch, at least 0.
        starts: One start point per particle, inside the box (clipped to it).
        seed: The seed of the random draws, a non-negative integer.

    Returns:
        The :class:`SwarmResult`: every evaluated point with its score, and the best.

    Raises:
        SwarmError: If an argument is refused, or the objective gives the wrong number of scores.
    """
    box = check_bounds(bounds)
    size = _check_integer(size, "size", 1)
    generations = _check_integer(generations, "generations", 0)
    seed = _check_integer(seed, "seed", 0)
    low, high = box[:, 0], box[:, 1]
    width = high - low
    try:
        X = np.array(starts, dtype=np.float64)
    except (TypeError, ValueError) as exc:
        raise SwarmError(f"starts must be points, found {starts!r}") from exc
    if X.shape != (size, box.shape[0]) or not np.all(np.isfinite(X)):
        raise SwarmError(
            f"starts must be {size} finite points of {box.shape[0]} coordinates, found shape "
            f"{X.shape}"
        )
    np.clip(X, low, high, out=X)
    rng = np.random.default_rng(seed)
    clamp = VELOCITY_CLAMP * width
    V = np.clip((rng.uniform(low, high, size=X.shape) - X) / 2.0, -clamp, clamp)

    history: list[Evaluation] = []

    def evaluate(generation: int) -> np.ndarray:
        scores = _scores(objective_batch, X)
        for particle in range(size):
            point = tuple(float(value) for value in X[particle])
            history.append(Evaluation(generation, particle, point, float(scores[particle])))
        return scores

    scores = evaluate(0)
    personal = X.copy()
    personal_score = scores.copy()
    leader = int(np.argmin(personal_score))
    for generation in range(1, generations + 1):
        r1 = rng.random(X.shape)
        r2 = rng.random(X.shape)
        V = INERTIA * V
        V += ACCELERATION * r1 * (personal - X) + ACCELERATION * r2 * (personal[leader] - X)
        np.clip(V, -clamp, clamp, out=V)
        X += V
        _reflect(X, V, low, high)
        scores = evaluate(generation)
        better = scores < personal_score
        personal[better] = X[better]
        personal_score[better] = scores[better]
        candidate = int(np.argmin(personal_score))
        if personal_score[candidate] < personal_score[leader]:
            leader = candidate

    best = min(history, key=lambda entry: entry.score)  # the first on a tie
    return SwarmResult(
        history=tuple(history),
        best=best,
        size=size,
        generations=generations,
        seed=seed,
        bounds=tuple((float(a), float(b)) for a, b in box),
    )
