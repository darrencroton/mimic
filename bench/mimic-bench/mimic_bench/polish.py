"""The local polish: a trust-region regression polish (TRR) of a sum of squares from a start.

:class:`TrustRegionPolish` minimises ``S(x) = sum_j r_j(x)^2`` over a box (``bounds``, one ``(low,
high)`` per dimension, as :class:`mimic_bench.swarm.Swarm` takes it) from a start point by
trust-region Gauss-Newton steps. Its linear model of the residuals is a least-squares regression
over the polish's own evaluations near its iterate, never over any other point. A point with a
non-finite residual scores ``+inf`` and is never fitted on. It is driven through an ask/tell
interface: each step gives the next batch of points to evaluate and is told their residual
vectors, so a caller can evaluate the batches of several polishes together (a search,
:mod:`mimic_bench.search`, advances its polishes one batch each per step, and the benchmark
evaluates several searches' steps in one round), and :func:`run` drives one by its own loop.

The benchmark polishes each of a search's starts with it, every evaluation a stored run of the real
model, so that the low points a global search found are refined by steps that use the residuals'
structure rather than more random moves. Its steps, constants (:data:`TRR_CONSTANTS`, each with
its reason), radius rules, convergence rules and caps are stated in :class:`TrustRegionPolish`;
every stop reason is one of :data:`TRR_STOP_REASONS`. An iteration evaluates at most two batches,
one repair batch of at most ``2 D`` points and one ladder batch of at most four, ``D`` the
dimensions of non-zero width; the runs cap (:data:`MAX_RUNS` by default) is checked at the end of
an iteration, so a polish's runs are at most ``MAX_RUNS - 1 + 2 D + 4``. It makes no random draw:
the same arguments and residuals give the same batches, evaluations and records, whichever way it
is driven.

Usage:
    result = run(start, lambda X: (X - x0) @ A.T, [(0, 1)] * 3)
    result.best.point, result.best.score, result.stop.reason
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Callable, Sequence

import numpy as np
from mimic_bench.swarm import check_bounds


class PolishError(ValueError):
    """Polish arguments that cannot be used: bounds that are not a finite box, a start of the wrong
    shape or not finite, a cap out of range, or residuals of the wrong shape. A refusal of this
    library (the benchmark checks its own settings first)."""


def sum_of_squares(residuals: np.ndarray) -> np.ndarray:
    """Each row's ``sum_j r_j^2``, ``+inf`` where any residual is not finite."""
    residuals = np.asarray(residuals, dtype=np.float64)
    finite = np.all(np.isfinite(residuals), axis=1)
    safe = np.where(np.isfinite(residuals), residuals, 0.0)
    return np.where(finite, np.sum(safe * safe, axis=1), math.inf)


# ------------------------------------------------------------------------------------------------
# The trust-region regression polish (TRR): a trust-region Gauss-Newton on the residuals whose
# linear model is a least-squares regression over the polish's own evaluations near its iterate,
# driven through an ask/tell interface. Its steps, constants and stop rules are stated in
# :class:`TrustRegionPolish`.
# ------------------------------------------------------------------------------------------------
TRR_METHOD = "trr"
"""The trust-region regression polish's method name, as a record or a settings hash names it."""

TRR_VERSION = 1
"""The version of the trust-region regression polish's steps, constants and stop rules: a change to
any of them changes what a polish of the same start evaluates, so it takes a new version."""

DELTA_START = 0.10
"""The trust radius a polish starts with. Radii are lengths in the box scaled to unit width in
every dimension of non-zero width, so 0.10 is a tenth of the box: a polish starts from a low
point a global search found, typically a few tenths from the minimum along its softest
directions, and three halvings take this radius to :data:`DELTA_MIN`."""

DELTA_MIN = 0.015
"""The smallest trust radius, at which the convergence rules apply. Over steps of a few hundredths
of the box a regression's linear model is dominated by the residuals' curvature and roughness
rather than their slope (a ladder's trials then differ from their base by little more than the
model's error), so the polish does not go below this radius; it stops instead, by the rules of
:func:`trr_rule_stop`."""

DELTA_MAX = 0.15
"""The largest trust radius: it keeps the fit radius (:data:`FIT_RADIUS_FACTOR` x the radius) and
the ladder's top rung (twice the radius) at most :data:`FIT_RADIUS_CAP`, the scale over which a
regression over a polish's own evaluations still describes the residuals' changes."""

LADDER = (0.25, 0.5, 1.0, 2.0)
"""The ladder's rungs as multiples of the trust radius: one batch tries the model's step on each
ball, so a model that is right only over short steps still gives an improvement from the short
rungs, and one that is right over long steps gives the long rung, in one batch of at most four
runs instead of a sequence of shrinking trials."""

RUNG_FLOOR = 0.01
"""The shortest rung: a trial closer than a hundredth of the box to its base differs from it by
less than the residuals' roughness at that scale, so a shorter rung is raised to this length
(and rungs made equal by it are evaluated once)."""

FIT_RADIUS_FACTOR = 2.0
"""The fit radius as a multiple of the trust radius: the model is fitted over the ball the ladder's
top rung reaches, so every trial lies inside the region its model describes."""

FIT_RADIUS_CAP = 0.30
"""The largest fit radius: beyond it a single linear model would average residual slopes over
too much of the box to predict a step's change."""

MIN_FIT_FACTOR = 2
"""The fewest valued evaluations a model is fitted on, as a multiple of the free dimensions
``n_f``: ``2 n_f`` points over-determine the ``n_f`` slopes, so one rough evaluation does not set a
slope by itself, where ``n_f`` points would be interpolated exactly."""

POISE_THRESHOLD = 0.25
"""The least smallest singular value of the fit set's offsets in the free dimensions, divided by the
fit radius, for the set to be poised: every free direction is then spanned by offsets of at least
a quarter of the fit radius, so no slope of the model rests on a short, nearly collinear pair of
points. A weaker direction is repaired (:class:`TrustRegionPolish`, step 2)."""

SMALL_GAIN = 0.005
"""The realised decrease of the sum of squares below which an improving iteration at
:data:`DELTA_MIN` counts as small: :data:`SMALL_GAIN_ITERATIONS` such iterations in a row stop the
polish as converged, since each further one buys less than a two-hundredth of a unit of score at
the cost of an iteration's runs."""

SMALL_GAIN_ITERATIONS = 3
"""The improving iterations at :data:`DELTA_MIN`, each gaining under :data:`SMALL_GAIN`, that in a
row stop the polish as converged (three, so one or two lucky small gains do not)."""

MAX_ITERATIONS = 40
"""The default most iterations of one polish. An iteration evaluates at most two batches, so 40
iterations store at most 81 batches with the start's re-read."""

MAX_ITERATIONS_LIMIT = 49
"""The most iterations a polish may be given: ``1 + 2 x 49 = 99`` batches, so a batch number fits
two digits."""

MAX_RUNS = 240
"""The default most runs of one polish, checked at the end of each iteration (so a polish can end
at most one iteration's batches past it): the count is the distinct points the polish requested
whose runs the caller did not already hold (see :meth:`TrustRegionPolish.tell`'s ``reused``)."""

TRR_CONSTANTS = {
    "delta_start": DELTA_START,
    "delta_min": DELTA_MIN,
    "delta_max": DELTA_MAX,
    "ladder": LADDER,
    "rung_floor": RUNG_FLOOR,
    "fit_radius_factor": FIT_RADIUS_FACTOR,
    "fit_radius_cap": FIT_RADIUS_CAP,
    "min_fit_factor": MIN_FIT_FACTOR,
    "poise_threshold": POISE_THRESHOLD,
    "small_gain": SMALL_GAIN,
    "small_gain_iterations": SMALL_GAIN_ITERATIONS,
}
"""Every constant of the trust-region regression polish by name, for a record or a settings hash
(the caps, :data:`MAX_ITERATIONS` and :data:`MAX_RUNS`, are a polish's arguments)."""

TRR_CONVERGED = ("converged (radius)", "converged (small steps)")
"""The stop reasons that mean converged."""

TRR_STOP_REASONS = TRR_CONVERGED + (
    "stopped (radius, unpoised)",
    "iterations cap",
    "runs cap",
    "start without a value",
    "repair without a value",
    "model not finite",
)
"""Why a trust-region regression polish stopped (:func:`trr_rule_stop` and
:class:`TrustRegionPolish`): a poised ladder that failed at :data:`DELTA_MIN`; three small
improving iterations there; the same failure while unpoised (not converged, since the model that
failed was not supported in every free direction); the iterations cap; the runs cap; a start with
a non-finite residual; a repair batch of new points none of which has a value; and a model with a
non-finite coefficient (a guard: a fit on valued evaluations only is finite, so this stop means
something other than valued evaluations reached the fit, and the step is refused)."""

TRR_KINDS = ("start", "repair", "ladder")
"""The batches a trust-region regression polish evaluates: the start's re-read, a repair batch and a
ladder batch."""

_EIGEN_RCOND = 1e-12
"""Eigenvalues of ``M^T M`` below this fraction of the largest are treated as zero when the
unconstrained Gauss-Newton step is formed (its minimum-norm solution), a numerical guard: such a
direction's curvature is rounding, not information."""

_BISECTIONS = 200
"""The bisections of the damping that puts a ladder step on its sphere: each halves the bracket,
so the step's length meets the radius to rounding."""


@dataclass(frozen=True)
class TrrBatch:
    """A batch a :class:`TrustRegionPolish` asks to be evaluated.

    Attributes:
        number: The batch's number, 1 for the start's re-read and one more for each later batch.
        iteration: The iteration that asked for it (0 for the start).
        kind: One of :data:`TRR_KINDS`.
        points: The points, shape (n, dimensions), in the box's coordinates.
    """

    number: int
    iteration: int
    kind: str
    points: np.ndarray = field(repr=False)


@dataclass(frozen=True)
class TrrEvaluation:
    """One evaluated point of a trust-region regression polish.

    Attributes:
        batch: Its batch's number.
        iteration: Its iteration (0 for the start).
        kind: One of :data:`TRR_KINDS`.
        point: The point, in the box's coordinates.
        score: ``sum_j r_j^2`` (``+inf`` when a residual is not finite: the point has no value).
        rung: For a ladder point, the index of the first rung (shortest first) whose trial it is;
            otherwise None.
        reused: Whether the caller said it already held this point's run (not counted toward the
            runs cap).
    """

    batch: int
    iteration: int
    kind: str
    point: tuple[float, ...]
    score: float
    rung: int | None
    reused: bool


@dataclass(frozen=True)
class TrrIteration:
    """One completed iteration of a trust-region regression polish.

    Attributes:
        iteration: Its number, from 1.
        delta: The trust radius it used.
        delta_next: The trust radius after it.
        poised: Whether its model's fit set was poised.
        valued_fit: The valued evaluations its model was fitted on.
        repair: The repair points it evaluated (0 when none was needed, or every one was a
            duplicate).
        rungs: Its ladder's radii.
        on_sphere: Per rung, whether the model's step lay on that rung's sphere (the constrained
            solution) rather than inside it.
        ladder: The ladder points it evaluated (after de-duplication).
        held: The face dimensions it held.
        predicted_top: The model's predicted decrease of the sum of squares at the top rung.
        improved: Whether the iteration lowered the polish's lowest score.
        gain: The decrease it realised (0 when it did not improve).
        source: Where the new lowest point came from: ``repair``, ``ladder``, or None.
        rung: For a ladder improvement, the rung's index; otherwise None.
        score: The lowest score after it.
        runs: The runs counted toward the runs cap after it.
        projected_gradient: ``2 M^T r`` at its base, with held and zero-width dimensions zero, in
            the scaled box (per unit of a dimension's width).
    """

    iteration: int
    delta: float
    delta_next: float
    poised: bool
    valued_fit: int
    repair: int
    rungs: tuple[float, ...]
    on_sphere: tuple[bool, ...]
    ladder: int
    held: tuple[int, ...]
    predicted_top: float
    improved: bool
    gain: float
    source: str | None
    rung: int | None
    score: float
    runs: int
    projected_gradient: tuple[float, ...]


@dataclass(frozen=True)
class TrrStop:
    """Why and where a trust-region regression polish stopped.

    Attributes:
        reason: One of :data:`TRR_STOP_REASONS`.
        converged: Whether ``reason`` is one of :data:`TRR_CONVERGED`.
        delta: The trust radius of the iteration it stopped in.
        predicted_top: The model's predicted decrease at the top rung in that iteration (None when
            the polish stopped before a ladder was formed).
        last_gains: The realised decreases of the last (at most three) completed iterations.
        poised: Whether the fit set was poised when it stopped.
        valued_fit: The valued evaluations in the fit set when it stopped.
        held: The face dimensions held when it stopped.
        projected_gradient: As :attr:`TrrIteration.projected_gradient` (None when no model was
            formed).
    """

    reason: str
    converged: bool
    delta: float
    predicted_top: float | None
    last_gains: tuple[float, ...]
    poised: bool
    valued_fit: int
    held: tuple[int, ...]
    projected_gradient: tuple[float, ...] | None


@dataclass(frozen=True)
class TrrResult:
    """What a trust-region regression polish gives when it has stopped.

    Attributes:
        evaluations: Every evaluated point, in evaluation order (batch, then row).
        best: The evaluation with the lowest score, the earliest on a tie.
        iterations: Every completed iteration's record.
        stop: The stop record.
        runs: The runs counted toward the runs cap.
        batches: The batches evaluated.
        delta: The trust radius after the last completed iteration.
    """

    evaluations: tuple[TrrEvaluation, ...] = field(repr=False)
    best: TrrEvaluation
    iterations: tuple[TrrIteration, ...] = field(repr=False)
    stop: TrrStop
    runs: int
    batches: int
    delta: float


def trr_ladder(delta: float) -> tuple[float, ...]:
    """The ladder's radii at trust radius ``delta``: :data:`LADDER` x ``delta``, each at least
    :data:`RUNG_FLOOR`, de-duplicated and in increasing order."""
    return tuple(sorted({max(RUNG_FLOOR, factor * delta) for factor in LADDER}))


def trr_fit_radius(delta: float) -> float:
    """The fit radius at trust radius ``delta``: ``min(``:data:`FIT_RADIUS_FACTOR` ``x delta,``
    :data:`FIT_RADIUS_CAP` ``)``."""
    return min(FIT_RADIUS_FACTOR * delta, FIT_RADIUS_CAP)


def trr_next_radius(
    delta: float, *, improved: bool, rung: int | None = None, on_sphere: bool = False
) -> float:
    """The trust radius after an iteration at ``delta``.

    * No improvement: ``max(DELTA_MIN, delta / 2)``.
    * An improvement by the ladder's top rung, its step on its sphere: ``min(2 delta,
      DELTA_MAX)``.
    * An improvement by another rung on its sphere, of radius ``rho``: ``max(DELTA_MIN, delta /
      2, min(delta, rho))``, so a success never shrinks the radius below half.
    * An improvement by a step inside its rung's sphere, or by a repair point: ``delta``.

    Args:
        delta: The iteration's trust radius.
        improved: Whether the iteration lowered the lowest score.
        rung: The improving rung's index in :func:`trr_ladder` ``(delta)``, or None for a repair
            point (ignored without an improvement).
        on_sphere: Whether that rung's step lay on its sphere.
    """
    if not improved:
        return max(DELTA_MIN, delta / 2.0)
    if rung is None or not on_sphere:
        return delta
    rungs = trr_ladder(delta)
    if rung == len(rungs) - 1:
        return min(2.0 * delta, DELTA_MAX)
    return max(DELTA_MIN, delta / 2.0, min(delta, rungs[rung]))


def trr_rule_stop(iterations: Sequence[TrrIteration]) -> str | None:
    """The convergence rules' stop after the last of ``iterations``, or None.

    In this order: ``converged (radius)``, the last iteration failed to improve at
    :data:`DELTA_MIN` with a poised fit set; ``stopped (radius, unpoised)``, the same failure
    unpoised; ``converged (small steps)``, the last :data:`SMALL_GAIN_ITERATIONS` iterations all
    improved at :data:`DELTA_MIN`, each by less than :data:`SMALL_GAIN` (no poise is required:
    the rule judges realised gains, not the model). The caps are checked by the polish after
    these."""
    if not iterations:
        return None
    last = iterations[-1]
    if not last.improved and last.delta <= DELTA_MIN:
        return "converged (radius)" if last.poised else "stopped (radius, unpoised)"
    tail = iterations[-SMALL_GAIN_ITERATIONS:]
    if len(tail) == SMALL_GAIN_ITERATIONS and all(
        entry.improved and entry.delta <= DELTA_MIN and entry.gain < SMALL_GAIN for entry in tail
    ):
        return "converged (small steps)"
    return None


def trr_regression_model(offsets: np.ndarray, differences: np.ndarray) -> np.ndarray:
    """The minimum-norm least-squares ``M`` of ``differences ~ offsets M^T``: row ``i`` is a fit
    point's residual change ``r(y_i) - r(x)`` and its offset ``y_i - x``. Returns ``M``, shape
    (residuals, dimensions); NaN everywhere when the solve fails (a non-finite input)."""
    offsets = np.asarray(offsets, dtype=np.float64)
    differences = np.asarray(differences, dtype=np.float64)
    if offsets.shape[0] == 0:
        return np.zeros((differences.shape[1], offsets.shape[1]))
    try:
        solution = np.linalg.lstsq(offsets, differences, rcond=None)[0]
    except np.linalg.LinAlgError:
        return np.full((differences.shape[1], offsets.shape[1]), math.nan)
    return solution.T


def trr_held(g: np.ndarray, at_low: np.ndarray, at_high: np.ndarray) -> np.ndarray:
    """The face dimensions to hold, given the model's ``g = M^T r`` (the sum of squares' gradient
    is ``2 g``, and descent is along ``-g``): a dimension at its lower face is held when ``g_d >
    0`` (descent would leave the box downward), at its upper face when ``g_d < 0``."""
    return (at_low & (g > 0.0)) | (at_high & (g < 0.0))


def trr_step(M: np.ndarray, r: np.ndarray, radius: float) -> tuple[np.ndarray, bool]:
    """Moré's step on the ball: ``v = argmin |r + M v|`` subject to ``|v|_2 <= radius``.

    When the minimum-norm unconstrained minimiser lies in the ball it is the step (not on the
    sphere); otherwise the step is ``-(M^T M + mu I)^-1 M^T r`` with ``mu > 0`` the damping, found
    by bisection, that puts it on the sphere. Returns the step and whether it is on the sphere.
    """
    k = M.shape[1]
    if k == 0:
        return np.zeros(0), False
    g = M.T @ r
    if not np.any(g):
        return np.zeros(k), False
    lam, Q = np.linalg.eigh(M.T @ M)
    lam = np.clip(lam, 0.0, None)
    b = Q.T @ g
    positive = lam > _EIGEN_RCOND * max(float(np.max(lam)), 0.0)
    if np.any(positive):
        unconstrained = -(Q[:, positive] @ (b[positive] / lam[positive]))
        if float(np.linalg.norm(unconstrained)) <= radius:
            return unconstrained, False
    low, high = 0.0, float(np.linalg.norm(b)) / radius
    for _ in range(_BISECTIONS):
        middle = 0.5 * (low + high)
        if middle <= low or middle >= high:
            break
        if float(np.linalg.norm(b / (lam + middle))) > radius:
            low = middle
        else:
            high = middle
    return -(Q @ (b / (lam + high))), True


class TrustRegionPolish:
    """A trust-region regression polish of ``S(x) = sum_j r_j(x)^2`` over a box, from a start,
    driven by :meth:`ask` and :meth:`tell` (or by :func:`run`).

    Lengths are measured in the box scaled to unit width in every dimension of non-zero width;
    a dimension of zero width is held. A coordinate equal to a bound is at a face (trials are
    clipped to the box, so this is exact). ``n_f`` is the free dimensions: of non-zero width and
    not at a face.

    **The model's data** are this polish's own evaluations only: its start and every repair point,
    trial and re-read it requested. It is never given another point, and reads none.

    **The start.** Batch 1 re-reads the start (clipped to the box). A start without a value stops
    the polish at once (``start without a value``).

    **Each iteration**, at trust radius ``delta`` (from :data:`DELTA_START`) about the iterate
    ``x``, the polish's lowest evaluation, evaluates at most two batches:

    1. *The fit set*: the valued evaluations other than ``x`` within the fit radius
       (:func:`trr_fit_radius`) of it. It is *poised* when it holds at least
       :data:`MIN_FIT_FACTOR` x ``n_f`` points, the smallest singular value of their offsets in
       the free dimensions divided by the fit radius is at least :data:`POISE_THRESHOLD`, and
       each face dimension has a point offset inward. A point without a value counts towards
       neither the fit nor poise.
    2. *At most one repair batch*, when not poised: ``x + delta w`` for each weak direction ``w``
       of the fit set's offsets in the free subspace (scaled by the fit radius): of the ``n_f``
       right-singular directions of those offsets, each whose singular value is under
       :data:`POISE_THRESHOLD`, counting a direction beyond the number of singular values (fewer
       fit points than free dimensions) as singular value 0 (so every direction of the free
       subspace when the fit set is empty); then, while the fit set's valued points plus the
       directions taken so far are short of ``2 n_f``, the coordinate directions ``-e_d`` over the
       free dimensions and then ``+e_d``; then one inward point per face dimension that lacks one.
       A point ``x + delta w`` outside the box is placed at ``x - delta w`` if that is inside;
       else at the projection of ``x + delta w`` into the box if it moves at least ``delta /
       2``; else along the inward coordinate direction of ``w``'s largest component. Points
       equal to this polish's earlier evaluations, or to each other, are dropped. A repair
       emptied by that stores nothing and the iteration goes on unpoised; a repair whose new
       points all lack a value stops the polish (``repair without a value``).
    3. *The model*: ``r(y) - r(x) ~ M (y - x)``, the minimum-norm least-squares fit on the fit set
       (:func:`trr_regression_model`); a non-finite ``M`` stops the polish (``model not
       finite``).
    4. *Face holding*: :func:`trr_held` on ``g = M^T r``.
    5. *The ladder*, one batch: for each radius of :func:`trr_ladder` the step :func:`trr_step`
       over the unheld dimensions, the trial ``x + v`` clipped to the box, the trials
       de-duplicated (a trial equal to an earlier evaluation or an earlier rung's trial is not
       evaluated again). A ladder with no new trial stores nothing.
    6. *Rebase*: ``x`` becomes the polish's lowest evaluation, the earliest on a tie; the
       iteration improved if that lowered ``S(x)``.
    7. *The radius*: :func:`trr_next_radius`, a ladder point taking the first (shortest) rung
       whose trial it is.
    8. *The stops*: :func:`trr_rule_stop`; then ``iterations cap`` after ``max_iterations``
       iterations; then ``runs cap`` once the runs counted reach ``max_runs``. Both caps are
       checked only at the end of an iteration.

    The same arguments and residuals give the same batches, evaluations and records: the polish
    makes no random draw. The steps that are a rule of their own (``_fit_radius``, ``_ladder``,
    ``_fit_set``, ``_model``, ``_held``, ``_next_radius``, ``_rule_stop``) are methods, so a
    variant that differs in one rule is a subclass overriding one method.

    Usage:
        polish = TrustRegionPolish([(0.0, 1.0)] * 3, start)
        while (batch := polish.ask()) is not None:
            polish.tell(residuals(batch.points))
        result = polish.result()
    """

    def __init__(
        self,
        bounds: Sequence[Sequence[float]],
        start: Sequence[float],
        *,
        max_iterations: int = MAX_ITERATIONS,
        max_runs: int = MAX_RUNS,
    ):
        """Set up a polish of ``start`` (clipped to the box).

        Args:
            bounds: One ``(low, high)`` per dimension.
            start: The start point.
            max_iterations: The most iterations, in [1, :data:`MAX_ITERATIONS_LIMIT`].
            max_runs: The runs at which the polish stops at the end of an iteration, at least 1.

        Raises:
            PolishError: If an argument is refused.
        """
        try:
            box = check_bounds(bounds)
        except ValueError as exc:
            raise PolishError(str(exc)) from exc
        for name, value, high in (
            ("max_iterations", max_iterations, MAX_ITERATIONS_LIMIT),
            ("max_runs", max_runs, None),
        ):
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, np.integer))
                or value < 1
                or (high is not None and value > high)
            ):
                bound = f"in [1, {high}]" if high is not None else "of at least 1"
                raise PolishError(f"{name} must be an integer {bound}, found {value!r}")
        try:
            x = np.array(start, dtype=np.float64)
        except (TypeError, ValueError) as exc:
            raise PolishError(f"start must be a point, found {start!r}") from exc
        if x.shape != (box.shape[0],) or not np.all(np.isfinite(x)):
            raise PolishError(
                f"start must be a finite point of {box.shape[0]} coordinates, found shape {x.shape}"
            )
        self._low = box[:, 0].copy()
        self._high = box[:, 1].copy()
        self._width = self._high - self._low
        self._scaled = self._width > 0
        self._max_iterations = int(max_iterations)
        self._max_runs = int(max_runs)
        self._points: list[np.ndarray] = []
        self._residuals: list[np.ndarray] = []
        self._scores: list[float] = []
        self._evaluations: list[TrrEvaluation] = []
        self._index: dict[tuple[float, ...], int] = {}
        self._iterations: list[TrrIteration] = []
        self._runs = 0
        self._batches = 0
        self._columns: int | None = None
        self._delta = DELTA_START
        self._stop: TrrStop | None = None
        self._rungs_of: dict[tuple[float, ...], int] = {}
        self._procedure = self._steps(np.clip(x, self._low, self._high))
        self._pending: TrrBatch | None = next(self._procedure)

    # -- the ask/tell interface ------------------------------------------------------------------

    @property
    def done(self) -> bool:
        """Whether the polish has stopped."""
        return self._stop is not None

    def ask(self) -> TrrBatch | None:
        """The next batch to evaluate (the same one until it is told), or None once stopped."""
        if self._pending is None:
            return None
        pending = self._pending
        return TrrBatch(pending.number, pending.iteration, pending.kind, pending.points.copy())

    def tell(self, residuals: np.ndarray, reused: Sequence[bool] | None = None) -> None:
        """Give the residuals of the batch :meth:`ask` gave, and advance to the next batch.

        Args:
            residuals: Shape (n, m), one row per point of the batch in its order, the same ``m``
                for every batch; a non-finite residual marks a point without a value (its score
                is ``+inf`` and it is never fitted on).
            reused: Optional, one flag per point: True for a point whose run the caller already
                held from outside this polish (a point of the search the polish started from),
                which is evaluated and recorded as any other but not counted toward the runs cap.
                The start's re-read is never counted.

        Raises:
            PolishError: If the residuals or flags have another shape.
            RuntimeError: If the polish has stopped.
        """
        if self._pending is None:
            raise RuntimeError("the polish has stopped; there is no batch to tell")
        batch = self._pending
        n = batch.points.shape[0]
        R = np.asarray(residuals, dtype=np.float64)
        if (
            R.ndim != 2
            or R.shape[0] != n
            or (self._columns is not None and R.shape[1] != self._columns)
        ):
            raise PolishError(
                f"residuals gave shape {R.shape} for a batch of {n} points"
                + ("" if self._columns is None else f" of {self._columns} residuals")
            )
        if reused is None:
            flags = [False] * n
        else:
            flags = list(reused)
            if len(flags) != n or not all(isinstance(flag, (bool, np.bool_)) for flag in flags):
                raise PolishError(f"reused must give one True or False per point of the {n}")
        self._columns = R.shape[1]
        for point, row, score, flag in zip(batch.points, R, sum_of_squares(R), flags, strict=True):
            key = tuple(float(value) for value in point)
            self._index[key] = len(self._points)
            self._points.append(point.copy())
            self._residuals.append(row.copy())
            self._scores.append(float(score))
            self._evaluations.append(
                TrrEvaluation(
                    batch.number,
                    batch.iteration,
                    batch.kind,
                    key,
                    float(score),
                    self._rungs_of.get(key) if batch.kind == "ladder" else None,
                    bool(flag),
                )
            )
            if batch.kind != "start" and not flag:
                self._runs += 1
        try:
            self._pending = next(self._procedure)
        except StopIteration:
            self._pending = None

    def result(self) -> TrrResult:
        """The polish's result.

        Raises:
            RuntimeError: If the polish has not stopped.
        """
        if self._stop is None:
            raise RuntimeError("the polish has not stopped")
        best = int(np.argmin(self._scores))
        return TrrResult(
            tuple(self._evaluations),
            self._evaluations[best],
            tuple(self._iterations),
            self._stop,
            self._runs,
            self._batches,
            self._delta,
        )

    # -- the rules, one method each --------------------------------------------------------------

    def _fit_radius(self, delta: float) -> float:
        return trr_fit_radius(delta)

    def _ladder(self, delta: float) -> tuple[float, ...]:
        return trr_ladder(delta)

    def _next_radius(
        self, delta: float, improved: bool, rung: int | None, on_sphere: bool
    ) -> float:
        return trr_next_radius(delta, improved=improved, rung=rung, on_sphere=on_sphere)

    def _rule_stop(self, iterations: Sequence[TrrIteration]) -> str | None:
        return trr_rule_stop(iterations)

    def _held(self, g: np.ndarray, at_low: np.ndarray, at_high: np.ndarray) -> np.ndarray:
        return trr_held(g, at_low, at_high)

    def _fit_set(self, base: int, radius: float) -> np.ndarray:
        """The indices of the valued evaluations other than ``base`` within ``radius`` of it."""
        distance = np.linalg.norm(self._offsets(base), axis=1)
        valued = np.isfinite(np.array(self._scores))
        return np.flatnonzero(valued & (distance > 0.0) & (distance <= radius))

    def _model(self, base: int, fit: np.ndarray) -> np.ndarray:
        """``M``, shape (m, dimensions), fitted on the evaluations ``fit`` about ``base``; zero
        columns for dimensions of zero width."""
        M = np.zeros((self._residuals[base].size, self._width.size))
        offsets = self._offsets(base)[fit][:, self._scaled]
        columns = self._residuals[base].size
        differences = np.array([self._residuals[i] for i in fit]).reshape(len(fit), columns)
        M[:, self._scaled] = trr_regression_model(offsets, differences - self._residuals[base])
        return M

    # -- the procedure ---------------------------------------------------------------------------

    def _offsets(self, base: int) -> np.ndarray:
        """Every evaluation's offset from evaluation ``base`` in the scaled box (zero in a
        dimension of zero width), shape (evaluations, dimensions)."""
        P = np.array(self._points)
        width = np.where(self._scaled, self._width, 1.0)
        return np.where(self._scaled, (P - self._points[base]) / width, 0.0)

    def _batch(self, kind: str, iteration: int, points: list[np.ndarray]) -> TrrBatch:
        self._batches += 1
        P = np.array(points, dtype=np.float64).reshape(len(points), self._width.size)
        return TrrBatch(self._batches, iteration, kind, P)

    def _new(self, points: list[np.ndarray]) -> list[np.ndarray]:
        """``points`` without those equal to an earlier evaluation or to an earlier one of them."""
        kept, seen = [], set()
        for point in points:
            key = tuple(float(value) for value in point)
            if key not in self._index and key not in seen:
                seen.add(key)
                kept.append(point)
        return kept

    def _inside(self, point: np.ndarray) -> bool:
        return bool(np.all(point >= self._low) and np.all(point <= self._high))

    def _place(self, x: np.ndarray, delta: float, w: np.ndarray) -> np.ndarray:
        """A repair point along the scaled direction ``w`` (see step 2)."""
        forward = x + delta * w * self._width
        if self._inside(forward):
            return forward
        backward = x - delta * w * self._width
        if self._inside(backward):
            return backward
        projected = np.clip(forward, self._low, self._high)
        moved = np.linalg.norm(
            np.where(self._scaled, (projected - x), 0.0) / np.where(self._scaled, self._width, 1.0)
        )
        if moved >= delta / 2.0:
            return projected
        d = int(np.argmax(np.abs(w)))
        point = x.copy()
        up = x[d] + delta * self._width[d]
        point[d] = up if up <= self._high[d] else x[d] - delta * self._width[d]
        return np.clip(point, self._low, self._high)

    def _poise(
        self, base: int, fit: np.ndarray, radius: float, free: np.ndarray, at_low, at_high
    ) -> bool:
        n_free = int(np.sum(free))
        offsets = self._offsets(base)[fit]
        if fit.size < MIN_FIT_FACTOR * n_free:
            return False
        if n_free:
            singular = np.linalg.svd(offsets[:, free] / radius, compute_uv=False)
            if singular.size < n_free or singular[-1] < POISE_THRESHOLD:
                return False
        for d in np.flatnonzero(at_low | at_high):
            inward = offsets[:, d] > 0.0 if at_low[d] else offsets[:, d] < 0.0
            if not np.any(inward):
                return False
        return True

    def _repair(
        self, base: int, fit: np.ndarray, delta: float, radius: float, free, at_low, at_high
    ) -> list[np.ndarray]:
        """The repair batch's points, before de-duplication (see step 2)."""
        x = self._points[base]
        dims = np.flatnonzero(free)
        directions: list[np.ndarray] = []
        offsets = self._offsets(base)[fit]
        if dims.size:
            if fit.size:
                _, singular, vt = np.linalg.svd(offsets[:, dims] / radius, full_matrices=True)
                singular = np.concatenate([singular, np.zeros(dims.size - singular.size)])
                weak = [vt[i] for i in range(dims.size) if singular[i] < POISE_THRESHOLD]
            else:
                weak = list(np.eye(dims.size))
            for row in weak:
                w = np.zeros(self._width.size)
                w[dims] = row
                directions.append(w)
            short = MIN_FIT_FACTOR * dims.size - fit.size - len(directions)
            coordinates = [(-1.0, d) for d in dims] + [(1.0, d) for d in dims]
            for sign, d in coordinates[: max(short, 0)]:
                w = np.zeros(self._width.size)
                w[d] = sign
                directions.append(w)
        points = [self._place(x, delta, w) for w in directions]
        for d in np.flatnonzero(at_low | at_high):
            inward = offsets[:, d] > 0.0 if at_low[d] else offsets[:, d] < 0.0
            if not np.any(inward):
                point = x.copy()
                sign = 1.0 if at_low[d] else -1.0
                point[d] = x[d] + sign * delta * self._width[d]
                points.append(np.clip(point, self._low, self._high))
        return points

    def _finish(self, reason: str, *, delta, predicted_top, poised, valued_fit, held, gradient):
        self._stop = TrrStop(
            reason,
            reason in TRR_CONVERGED,
            float(delta),
            None if predicted_top is None else float(predicted_top),
            tuple(entry.gain for entry in self._iterations[-SMALL_GAIN_ITERATIONS:]),
            bool(poised),
            int(valued_fit),
            tuple(int(d) for d in held),
            None if gradient is None else tuple(float(v) for v in gradient),
        )

    def _steps(self, start: np.ndarray):
        """The procedure, as a generator of batches; :meth:`tell` records each batch's
        evaluations before resuming it."""
        yield self._batch("start", 0, [start])
        if not math.isfinite(self._scores[0]):
            self._finish(
                "start without a value",
                delta=self._delta,
                predicted_top=None,
                poised=False,
                valued_fit=0,
                held=(),
                gradient=None,
            )
            return
        base = 0
        while True:
            iteration = len(self._iterations) + 1
            delta = self._delta
            x, r, S = self._points[base], self._residuals[base], self._scores[base]
            at_low = self._scaled & (x == self._low)
            at_high = self._scaled & (x == self._high)
            free = self._scaled & ~(at_low | at_high)
            radius = self._fit_radius(delta)
            fit = self._fit_set(base, radius)
            poised = self._poise(base, fit, radius, free, at_low, at_high)
            repaired = 0
            if not poised:
                points = self._new(self._repair(base, fit, delta, radius, free, at_low, at_high))
                if points:
                    first = len(self._points)
                    yield self._batch("repair", iteration, points)
                    repaired = len(points)
                    fit = self._fit_set(base, radius)
                    if not any(math.isfinite(score) for score in self._scores[first:]):
                        self._finish(
                            "repair without a value",
                            delta=delta,
                            predicted_top=None,
                            poised=False,
                            valued_fit=fit.size,
                            held=(),
                            gradient=None,
                        )
                        return
                    poised = self._poise(base, fit, radius, free, at_low, at_high)
            M = self._model(base, fit)
            if not np.all(np.isfinite(M)):
                self._finish(
                    "model not finite",
                    delta=delta,
                    predicted_top=None,
                    poised=poised,
                    valued_fit=fit.size,
                    held=(),
                    gradient=None,
                )
                return
            g = M.T @ r
            held = self._held(g, at_low, at_high)
            moving = self._scaled & ~held
            gradient = np.where(moving, 2.0 * g, 0.0)
            rungs = self._ladder(delta)
            trials, on_sphere, steps = [], [], []
            for rho in rungs:
                v = np.zeros(self._width.size)
                v[moving], sphere = trr_step(M[:, moving], r, rho)
                steps.append(v)
                on_sphere.append(bool(sphere))
                trials.append(np.clip(x + v * self._width, self._low, self._high))
            predicted_top = S - float(np.sum((r + M @ steps[-1]) ** 2))
            self._rungs_of = {}
            for j, trial in enumerate(trials):
                self._rungs_of.setdefault(tuple(float(value) for value in trial), j)
            points = self._new(trials)
            if points:
                yield self._batch("ladder", iteration, points)
            self._rungs_of = {}
            best = int(np.argmin(self._scores))
            improved = self._scores[best] < S
            source = rung = None
            sphere = False
            if improved:
                source = self._evaluations[best].kind
                if source == "ladder":
                    rung = self._evaluations[best].rung
                    sphere = on_sphere[rung]
                base = best
            gain = S - self._scores[base] if improved else 0.0
            self._delta = self._next_radius(delta, improved, rung, sphere)
            self._iterations.append(
                TrrIteration(
                    iteration,
                    float(delta),
                    float(self._delta),
                    bool(poised),
                    int(fit.size),
                    repaired,
                    tuple(float(rho) for rho in rungs),
                    tuple(on_sphere),
                    len(points),
                    tuple(int(d) for d in np.flatnonzero(held)),
                    float(predicted_top),
                    bool(improved),
                    float(gain),
                    source,
                    rung,
                    float(self._scores[base]),
                    self._runs,
                    tuple(float(value) for value in gradient),
                )
            )
            reason = self._rule_stop(self._iterations)
            if reason is None and iteration >= self._max_iterations:
                reason = "iterations cap"
            if reason is None and self._runs >= self._max_runs:
                reason = "runs cap"
            if reason is not None:
                self._finish(
                    reason,
                    delta=delta,
                    predicted_top=predicted_top,
                    poised=poised,
                    valued_fit=fit.size,
                    held=np.flatnonzero(held),
                    gradient=gradient,
                )
                return


def run(
    start: Sequence[float],
    residuals_batch: Callable[[np.ndarray], np.ndarray],
    bounds: Sequence[Sequence[float]],
    *,
    max_iterations: int = MAX_ITERATIONS,
    max_runs: int = MAX_RUNS,
    reused: Callable[[np.ndarray], Sequence[bool]] | None = None,
) -> TrrResult:
    """Run a :class:`TrustRegionPolish` to its stop by its own ask/tell loop: each batch's points
    go to ``residuals_batch`` and its residuals back to :meth:`TrustRegionPolish.tell`, so the
    result is the one any other driver of the same batches gets.

    Args:
        start: The start point (clipped to the box).
        residuals_batch: Maps points, shape (n, dimensions), to residuals, shape (n, m).
        bounds: One ``(low, high)`` per dimension.
        max_iterations: The most iterations, in [1, :data:`MAX_ITERATIONS_LIMIT`].
        max_runs: The runs cap, at least 1.
        reused: Optional: maps a batch's points to their :meth:`TrustRegionPolish.tell` ``reused``
            flags.

    Returns:
        The :class:`TrrResult`.

    Raises:
        PolishError: If an argument is refused, or ``residuals_batch`` gives another shape.
    """
    polish_ = TrustRegionPolish(bounds, start, max_iterations=max_iterations, max_runs=max_runs)
    while (batch := polish_.ask()) is not None:
        points = batch.points
        residuals = residuals_batch(points.copy())
        polish_.tell(residuals, None if reused is None else reused(points.copy()))
    return polish_.result()
