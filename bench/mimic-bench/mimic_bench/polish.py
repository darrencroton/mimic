"""A local polish: a bounded Levenberg-Marquardt minimisation of a sum of squares from a start.

:func:`polish` minimises ``S(x) = sum_j r_j(x)^2`` over a box (``bounds``, one ``(low, high)`` per
dimension, as :func:`mimic_bench.swarm.minimise` takes it) from a start point, evaluating the
residuals one batch at a time through ``residuals_batch(points) -> array (n, m)``. A point with a
non-finite residual scores ``+inf``. The benchmark runs it from each swarm's best point, every
evaluation a stored run of the real model, so that a swarm's best is refined by a few steps that
use the residuals' structure rather than more random moves.

Batches, in order (the numbering a caller may rely on to label them):

* Batch 1, the start: the start point (clipped to the box) re-read through ``residuals_batch`` as
  a batch of one, so its residual vector is the one the iterations use.
* Batches ``2k`` and ``2k + 1``, iteration ``k``: the perturbations (one point per free dimension)
  and the trial point (a batch of one).

So ``N`` iterations evaluate at most ``1 + 2N`` batches and ``1 + N x (D + 1)`` points, ``D`` the
dimensions of non-zero width; the start re-reads a point its caller has already evaluated. At ``N``
= 0 nothing is evaluated.

The Jacobian. Each dimension ``d`` of non-zero width ``w_d`` is perturbed by ``h_d =``
:data:`POLISH_STEP` ``x w_d``, upward, or downward when the point lies within ``h_d`` of the upper
face, so the perturbed point stays in the box; column ``d`` is the forward difference ``(r(x + s_d
e_d) - r(x)) / s_d`` with ``s_d = +-h_d``. A dimension of zero width is held, as the swarm holds
it. A perturbed point with any non-finite residual gives its column zero and freezes its dimension
for that iteration (it does not move; the iteration and dimension are recorded).

The step. With ``J`` the Jacobian over the free (non-frozen) dimensions, ``A = J^T J`` and ``g =
J^T r``, Marquardt's scaled damping solves ``(A + mu diag(s)) delta = -g`` with ``s_d =
max(A_dd, ``:data:`DAMPING_FLOOR` ``x max_d A_dd)``: the floor keeps a dimension whose column is
nearly zero (a parameter the residuals barely respond to) damped like one whose column is a
thousandth of the largest, where an unfloored scale would leave its step set by noise. Each
component of ``delta`` is then clipped to ``+-``:data:`STEP_BOUND` ``x w_d``, and the trial point
``x + delta`` clipped to the box. A trial with a strictly lower ``S`` is accepted and ``mu``
divided by :data:`MU_FACTOR`; otherwise it is rejected, ``mu`` multiplied by :data:`MU_FACTOR`
(from at least :data:`MU_START`), and the iteration still counts. ``mu`` starts at
:data:`MU_START`; with ``mu`` = 0 the first step is the Gauss-Newton step, exact for a linear
residual.

It stops after ``iterations`` iterations (default :data:`POLISH_ITERATIONS`), or earlier, the
reason recorded (:data:`STOP_REASONS`): ``mu`` above :data:`MU_CAP`; an accepted step whose
relative decrease of ``S`` is below :data:`TOLERANCE`; an iteration whose every perturbed point
has a non-finite residual (every free dimension frozen), recorded apart from a zero step, since
no Jacobian was measured; a zero step, which has three causes (no free dimension, a zero gradient,
or a step the box clips to nothing: every moving dimension on a face with its step pointing out
of the box), and whose point is not necessarily a minimum (a zero gradient is a stationary point,
and a point held at a face can be bettered along it); a step that is not finite; in those three
the trial is not evaluated; or a start with a non-finite residual or an infinite score, where
nothing is iterated. It makes no random draw: the
same arguments and residuals give the same evaluations.

Usage:
    result = polish(lambda X: (X - x0) @ A.T, [(0, 1)] * 3, start, 5)
    result.best.point, result.best.score, result.stop
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Callable, Sequence

import numpy as np
from mimic_bench.swarm import check_bounds

POLISH_ITERATIONS = 5
"""The default number of iterations. A Levenberg-Marquardt polish from a point near a minimum of a
near-linear sum of squares reaches it in one or two accepted steps; five leaves room for rejected
trials, at a cost of at most ``5 x (D + 1)`` runs per swarm (70 for D = 13, under a third of the
swarm's own 18 x 12 = 216)."""

POLISH_STEP = 0.02
"""The finite-difference step, as a fraction of the box's width in each dimension. The benchmark's
starts fill a region of a few percent of the box, over which the residuals are near-linear, so a
step of two percent resolves their slope there; a much smaller one would difference two runs
whose outputs differ by little more than the model's response to tiny parameter changes."""

DAMPING_FLOOR = 1e-6
"""The floor of Marquardt's damping scale, as a fraction of the largest ``A_dd``: a dimension whose
Jacobian column is under a thousandth (the square root) of the largest column's norm is damped as
if it were a thousandth, so a nearly inert parameter's step is not set by the noise in its
column."""

STEP_BOUND = 0.1
"""The largest step component, as a fraction of the box's width. A Gauss-Newton step is trusted
only where the residuals are near-linear: five finite-difference steps, and about the size of the
region the starts fill, so one step never leaves the neighbourhood the Jacobian describes."""

MU_START = 1e-3
"""The starting damping, and the least ``mu`` a rejection multiplies (the conventional starting
value of Marquardt's method, as in Numerical Recipes' ``mrqmin``)."""

MU_FACTOR = 10.0
"""The factor ``mu`` is divided by on an accepted step and multiplied by on a rejected one."""

MU_CAP = 1e3
"""The largest ``mu`` the polish goes on with, a heuristic. Above it the damped step is roughly
``1 / (1 + mu)``, under a thousandth, of the unclipped Gauss-Newton step, so further trials are
expected to differ little from the current point, and runs spent on them buy little. Each
rejection raises ``mu`` at
most tenfold from at least :data:`MU_START` and an acceptance lowers it, so exceeding the cap takes
at least seven rejected iterations: never within the default :data:`POLISH_ITERATIONS`."""

TOLERANCE = 1e-3
"""The least relative decrease of ``S`` an accepted step must make for the polish to go on, a
heuristic. A decrease under a thousandth of the score is a fiftieth of the benchmark's
score-agreement fraction (0.05 of the lowest score); after such a step, further iterations are
expected to gain little, though one small decrease does not bound later ones, and it says
nothing about how far the parameters may still move."""

STOP_REASONS = (
    "not run",
    "iterations",
    "mu cap",
    "tolerance",
    "perturbations without a value",
    "zero step",
    "step not finite",
    "start without a value",
)
"""Why a polish stopped: no iterations asked for; the iterations asked for were made; ``mu`` above
:data:`MU_CAP`; an accepted step below :data:`TOLERANCE`; every perturbed point of an iteration
with a non-finite residual (all its free dimensions frozen); a zero step (no free dimension, a
zero gradient, or a step the box clips to nothing; not necessarily at a minimum); a step that is
not finite; a start with a non-finite residual or an infinite
score."""


class PolishError(ValueError):
    """Polish arguments that cannot be used: bounds that are not a finite box, a start of the wrong
    shape or not finite, a number of iterations or a setting out of range, or residuals of the
    wrong shape. A refusal of this library function (the benchmark checks its own settings
    first)."""


@dataclass(frozen=True)
class PolishEvaluation:
    """One evaluated point.

    Attributes:
        batch: Its batch (1 the start, ``2k`` and ``2k + 1`` iteration ``k``'s perturbations and
            trial).
        iteration: Its iteration (0 for the start).
        kind: ``start``, ``perturbation`` or ``trial``.
        point: The point, in the box's coordinates.
        score: ``sum_j r_j^2`` (``+inf`` when a residual is not finite).
    """

    batch: int
    iteration: int
    kind: str
    point: tuple[float, ...]
    score: float


@dataclass(frozen=True)
class PolishResult:
    """What :func:`polish` returns.

    Attributes:
        evaluations: Every evaluated point, in evaluation order.
        best: The start or an accepted trial with the lowest score (the start on a tie), or None
            when nothing was evaluated (zero iterations).
        iterations: The iterations made (each with its perturbation batch evaluated).
        accepted: The accepted steps.
        mu: The final damping.
        stop: Why it stopped (one of :data:`STOP_REASONS`).
        frozen: Per iteration that froze any, ``(iteration, dimensions)``.
        batches: The batches evaluated.
    """

    evaluations: tuple[PolishEvaluation, ...] = field(repr=False)
    best: PolishEvaluation | None
    iterations: int
    accepted: int
    mu: float
    stop: str
    frozen: tuple[tuple[int, tuple[int, ...]], ...]
    batches: int


def _number(value: object, name: str, low: float, high: float = math.inf) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float, np.floating, np.integer)):
        raise PolishError(f"{name} must be a number, found {value!r}")
    value = float(value)
    if not (low <= value <= high) or math.isnan(value):
        raise PolishError(f"{name} must be in [{low}, {high}], found {value!r}")
    return value


def sum_of_squares(residuals: np.ndarray) -> np.ndarray:
    """Each row's ``sum_j r_j^2``, ``+inf`` where any residual is not finite."""
    residuals = np.asarray(residuals, dtype=np.float64)
    finite = np.all(np.isfinite(residuals), axis=1)
    safe = np.where(np.isfinite(residuals), residuals, 0.0)
    return np.where(finite, np.sum(safe * safe, axis=1), math.inf)


def damped_step(
    J: np.ndarray,
    r: np.ndarray,
    mu: float,
    width: np.ndarray,
    *,
    damping_floor: float = DAMPING_FLOOR,
    step_bound: float = STEP_BOUND,
) -> np.ndarray:
    """The bounded Levenberg-Marquardt step over the columns of ``J`` (see the module docstring):
    ``(A + mu diag(s)) delta = -J^T r``, ``A = J^T J``, ``s_d = max(A_dd, damping_floor x max_d
    A_dd)``, each component then clipped to ``+-step_bound x width_d``. A zero gradient gives a
    zero step; a singular system gives NaN (never accepted by :func:`polish`).

    Args:
        J: The Jacobian, shape (m, k).
        r: The residuals at the point, shape (m,).
        mu: The damping, at least 0.
        width: The box's width in each of the ``k`` dimensions.
        damping_floor: The floor of the damping scale, a fraction of the largest ``A_dd``.
        step_bound: The largest component, a fraction of ``width`` (``inf`` for none).
    """
    k = J.shape[1]
    if k == 0:
        return np.zeros(0)
    A = J.T @ J
    g = J.T @ r
    if not np.any(g):
        return np.zeros(k)
    diagonal = np.diag(A)
    scale = np.maximum(diagonal, damping_floor * np.max(diagonal))
    try:
        delta = np.linalg.solve(A + mu * np.diag(scale), -g)
    except np.linalg.LinAlgError:
        return np.full(k, math.nan)
    bound = step_bound * np.asarray(width, dtype=np.float64)
    return np.clip(delta, -bound, bound)


def polish(
    residuals_batch: Callable[[np.ndarray], np.ndarray],
    bounds: Sequence[Sequence[float]],
    start: Sequence[float],
    iterations: int = POLISH_ITERATIONS,
    *,
    mu: float = MU_START,
    step: float = POLISH_STEP,
    damping_floor: float = DAMPING_FLOOR,
    step_bound: float = STEP_BOUND,
) -> PolishResult:
    """Polish ``start`` by bounded Levenberg-Marquardt steps (see the module docstring).

    Args:
        residuals_batch: Maps an array of points, shape (n, dimensions), to their residuals,
            shape (n, m), the same ``m`` for every batch; a non-finite residual marks a point
            without a value.
        bounds: One ``(low, high)`` per dimension.
        start: The start point (clipped to the box).
        iterations: The most iterations, at least 0.
        mu: The starting damping, at least 0.
        step: The finite-difference step as a fraction of the width, in (0, 0.5].
        damping_floor: The damping scale's floor, in [0, 1].
        step_bound: The largest step component as a fraction of the width, positive.

    Returns:
        The :class:`PolishResult`.

    Raises:
        PolishError: If an argument is refused, or ``residuals_batch`` returns another shape.
    """
    try:
        box = check_bounds(bounds)
    except ValueError as exc:
        raise PolishError(str(exc)) from exc
    if isinstance(iterations, bool) or not isinstance(iterations, (int, np.integer)):
        raise PolishError(f"iterations must be an integer of at least 0, found {iterations!r}")
    if iterations < 0:
        raise PolishError(f"iterations must be an integer of at least 0, found {iterations!r}")
    mu = _number(mu, "mu", 0.0)
    step = _number(step, "step", 0.0, 0.5)
    if step == 0.0:
        raise PolishError("step must be positive")
    damping_floor = _number(damping_floor, "damping_floor", 0.0, 1.0)
    step_bound = _number(step_bound, "step_bound", 0.0)
    if step_bound == 0.0:
        raise PolishError("step_bound must be positive")
    low, high = box[:, 0], box[:, 1]
    width = high - low
    try:
        x = np.array(start, dtype=np.float64)
    except (TypeError, ValueError) as exc:
        raise PolishError(f"start must be a point, found {start!r}") from exc
    if x.shape != (box.shape[0],) or not np.all(np.isfinite(x)):
        raise PolishError(
            f"start must be a finite point of {box.shape[0]} coordinates, found shape {x.shape}"
        )
    np.clip(x, low, high, out=x)
    free = np.flatnonzero(width > 0)
    evaluations: list[PolishEvaluation] = []
    frozen: list[tuple[int, tuple[int, ...]]] = []
    batches = 0
    columns: int | None = None

    def evaluate(X: np.ndarray, iteration: int, kind: str) -> np.ndarray:
        nonlocal batches, columns
        batches += 1
        R = np.asarray(residuals_batch(X.copy()), dtype=np.float64)
        if (
            R.ndim != 2
            or R.shape[0] != X.shape[0]
            or (columns is not None and R.shape[1] != columns)
        ):
            raise PolishError(
                f"residuals_batch gave shape {R.shape} for a batch of {X.shape[0]} points"
                + ("" if columns is None else f" of {columns} residuals")
            )
        columns = R.shape[1]
        for row, score in zip(X, sum_of_squares(R), strict=True):
            point = tuple(float(value) for value in row)
            evaluations.append(PolishEvaluation(batches, iteration, kind, point, float(score)))
        return R

    def result(best, made, accepted, stop) -> PolishResult:
        return PolishResult(
            tuple(evaluations), best, made, accepted, mu, stop, tuple(frozen), batches
        )

    if iterations == 0:
        return result(None, 0, 0, "not run")
    r = evaluate(x[None, :], 0, "start")[0]
    best = evaluations[-1]
    if not math.isfinite(best.score):
        return result(best, 0, 0, "start without a value")
    current = best.score
    accepted = 0
    for iteration in range(1, iterations + 1):
        h = step * width[free]
        signs = np.where(x[free] + h > high[free], -1.0, 1.0)
        X = np.repeat(x[None, :], free.size, axis=0)
        X[np.arange(free.size), free] += signs * h
        stopped = None
        J = np.zeros((r.size, free.size))
        if free.size:
            R = evaluate(X, iteration, "perturbation")
            finite = np.all(np.isfinite(R), axis=1)
            J[:, finite] = (R[finite] - r).T / (signs * h)[finite]
            if not np.all(finite):
                frozen.append((iteration, tuple(int(d) for d in free[~finite])))
            if not np.any(finite):
                return result(best, iteration, accepted, "perturbations without a value")
            moving = finite
        else:
            moving = np.zeros(0, dtype=bool)
        delta = np.zeros_like(x)
        delta[free[moving]] = damped_step(
            J[:, moving],
            r,
            mu,
            width[free[moving]],
            damping_floor=damping_floor,
            step_bound=step_bound,
        )
        if not np.all(np.isfinite(delta)):
            stopped = "step not finite"
        trial = np.clip(x + delta, low, high)
        if stopped is None and np.array_equal(trial, x):
            stopped = "zero step"
        if stopped is not None:
            return result(best, iteration, accepted, stopped)
        r_trial = evaluate(trial[None, :], iteration, "trial")[0]
        score = evaluations[-1].score
        if score < current:
            decrease = (current - score) / current
            x, r, current, best = trial, r_trial, score, evaluations[-1]
            accepted += 1
            mu /= MU_FACTOR
            if decrease < TOLERANCE:
                return result(best, iteration, accepted, "tolerance")
        else:
            mu = max(mu, MU_START) * MU_FACTOR
            if mu > MU_CAP:
                return result(best, iteration, accepted, "mu cap")
    return result(best, iterations, accepted, "iterations")
