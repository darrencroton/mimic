"""The local polish (:mod:`mimic_bench.polish`) and the swarm's start rule against a synthetic
ridge problem, with no Mimic.

The ridge problem (:class:`Ridge`): 13 parameters and 34 residuals ``r(x) = A (x - x*) + e``, ``e``
orthogonal to the columns of ``A``, so the minimum is ``x*`` with ``S(x*) = |e|^2 = 21`` exactly,
and the posterior ``exp(-S / 2)`` is the Gaussian of covariance ``C = (A^T A)^-1``. ``C`` is built
first: standard deviations 0.015 to 0.035 of the unit box (68% widths 3% to 7% of it) and a
correlation of -0.78 between the first two parameters (the ridge); ``A = Q U``, ``U^T U = C^-1``
(a Cholesky factor) and ``Q`` the first 13 columns of a random orthogonal matrix whose other 21
columns give ``e``. ``S`` does not depend on the QR factorisation's sign conventions (``|A (x -
x*) + e|^2 = (x - x*)^T C^-1 (x - x*) + |e|^2`` for any orthogonal ``Q``), nor do the polish's
steps, which see the residuals only through ``J^T J`` and ``J^T r``. The minimum is 0.03 from
the lower face in the first parameter (two of its standard deviations), and the box is the whole
unit cube. The starts are 18 Gaussian draws of the posterior around the minimum (a seeded
standard-normal stream times the Cholesky factor of ``C``), and each swarm has 18 particles and
12 batches, the benchmark's default size and generations for 13 parameters. Each parameter's 68%
width is ``2 x 0.99446 x sqrt(C_dd)`` (the normal quantile at 0.84), worked from ``C`` and not
from any draw, and every parameter is judged (each 90% width is under 12% of its range).

The trust-region regression polish (:class:`mimic_bench.polish.TrustRegionPolish`) has controls,
each with its synthetic problem stated in full in its class: the curved valleys, the full run
against one capped at three iterations (:class:`TestTrrValleys`); the model, its step, faces, poise
and points without a value (:class:`TestTrrModel`, :class:`TestTrrStep`, :class:`TestTrrFaces`,
:class:`TestTrrValues`); an empty fit set, a repair emptied by de-duplication and the last
placement fallback (:class:`TestTrrRepairRules`); the radius and stop rules
(:class:`TestTrrRadiusAndStops`, :class:`TestTrrShoulder`, :class:`TestTrrStopReasons`); and the
ask/tell interface and determinism (:class:`TestTrrInterface`, :class:`TestTrrDeterminism`).
"""

import dataclasses
import json
import math
import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import mimic_bench.swarm as swarm_module  # noqa: E402
from mimic_bench.agreement import agreement  # noqa: E402
from mimic_bench.benchmark_base import (  # noqa: E402
    DEFAULT_SCORE_FRACTION,
    DEFAULT_SCORE_MARGIN,
    default_size,
)
from mimic_bench.polish import (  # noqa: E402
    DELTA_MAX,
    DELTA_MIN,
    DELTA_START,
    FIT_RADIUS_CAP,
    FIT_RADIUS_FACTOR,
    LADDER,
    MAX_ITERATIONS,
    MAX_ITERATIONS_LIMIT,
    MAX_RUNS,
    MIN_FIT_FACTOR,
    POISE_THRESHOLD,
    RUNG_FLOOR,
    SMALL_GAIN,
    SMALL_GAIN_ITERATIONS,
    TRR_CONVERGED,
    TRR_STOP_REASONS,
    PolishError,
    TrrIteration,
    TrustRegionPolish,
    run,
    sum_of_squares,
    trr_fit_radius,
    trr_held,
    trr_ladder,
    trr_next_radius,
    trr_regression_model,
    trr_rule_stop,
    trr_step,
)
from mimic_bench.posterior import Interval, ParameterSummary, Summary  # noqa: E402
from mimic_bench.swarm import minimise  # noqa: E402

Z84 = 0.9944578832097535
"""The standard normal's 0.84 quantile: a 68% central interval is +-Z84 standard deviations."""


def old_start_velocities(X, low, high, rng):
    """The start rule the swarm used before (version 1), verbatim: half the distance to a point
    drawn uniformly in the box, within the clamp."""
    clamp = swarm_module.VELOCITY_CLAMP * (high - low)
    return np.clip((rng.uniform(low, high, size=X.shape) - X) / 2.0, -clamp, clamp)


class TestSumOfSquares(unittest.TestCase):
    def test_sum_of_squares(self):
        np.testing.assert_array_equal(
            sum_of_squares(np.array([[3.0, 4.0], [1.0, np.nan], [np.inf, 0.0]])),
            [25.0, math.inf, math.inf],
        )


# The ridge problem.


class Ridge:
    """The synthetic 13-parameter, 34-residual ridge problem (see the module docstring)."""

    D, M = 13, 34
    MINIMUM = 21.0

    def __init__(self):
        rng = np.random.default_rng(20261127)
        self.sigma = np.linspace(0.015, 0.035, self.D)
        correlation = np.eye(self.D)
        correlation[0, 1] = correlation[1, 0] = -0.78
        self.C = correlation * np.outer(self.sigma, self.sigma)
        U = np.linalg.cholesky(np.linalg.inv(self.C)).T
        Q, _ = np.linalg.qr(rng.normal(size=(self.M, self.M)))
        self.A = Q[:, : self.D] @ U
        self.minimum = rng.uniform(0.2, 0.8, self.D)
        self.minimum[0] = 0.03
        v = rng.normal(size=self.M - self.D)
        self.e = Q[:, self.D :] @ (v * math.sqrt(self.MINIMUM) / np.linalg.norm(v))
        self.width68 = 2.0 * Z84 * self.sigma

    def residuals(self, X: np.ndarray) -> np.ndarray:
        return (np.atleast_2d(X) - self.minimum) @ self.A.T + self.e

    def score(self, X: np.ndarray) -> np.ndarray:
        return np.sum(self.residuals(X) ** 2, axis=1)

    def starts(self, seed: int) -> np.ndarray:
        """18 draws of the posterior: a seeded standard-normal stream times the Cholesky factor
        of ``C`` (unique for a positive-definite matrix, so the draw does not depend on a
        decomposition's sign conventions)."""
        rng = np.random.default_rng(1000 + seed)
        z = rng.standard_normal((default_size(self.D), self.D))
        return self.minimum + z @ np.linalg.cholesky(self.C).T

    def summary(self) -> Summary:
        """A posterior summary with each parameter's 68% interval of width :attr:`width68`, on a
        linear scale over [0, 1] (so a unit coordinate is its own scale coordinate)."""
        parameters = []
        for d in range(self.D):
            low = self.minimum[d] - self.width68[d] / 2.0
            interval = (low, low + self.width68[d])
            parameters.append(
                ParameterSummary(
                    f"p{d}",
                    "linear",
                    (0.0, 1.0),
                    (Interval(0.68, interval, interval, interval),),
                    (0.0, 0.5, 1.0),
                    (0.0, 0.5, 1.0),
                    None,
                )
            )
        return Summary((0.68,), tuple(parameters), np.eye(self.D), 0.5, (), (), np.zeros(0), 0)

    def swarm(self, seed: int, polished: bool) -> SimpleNamespace:
        """One swarm of the benchmark's default size and generations, then (when ``polished``)
        the polish from its best point; the best of both, as the benchmark takes it."""
        size = default_size(self.D)
        result = minimise(self.score, [(0.0, 1.0)] * self.D, size, 11, self.starts(seed), seed)
        best = SimpleNamespace(score=result.best.score, unit=result.best.point)
        if polished:
            refined = run(result.best.point, self.residuals, [(0.0, 1.0)] * self.D)
            if refined.best.score < best.score:
                best = SimpleNamespace(score=refined.best.score, unit=refined.best.point)
        return SimpleNamespace(best=best, swarm=result)

    def agreement(self, swarms):
        return agreement(
            swarms,
            self.summary(),
            [f"p{d}" for d in range(self.D)],
            score_margin=DEFAULT_SCORE_MARGIN,
            score_fraction=DEFAULT_SCORE_FRACTION,
        )


class TestRidge(unittest.TestCase):
    """The agreement rule on the ridge problem at the seeds 31, 32 and 33.

    Measured over the seed triples (1, 2, 3) to (88, 89, 90): the old start rule without the
    polish fails the agreement rule in 21 of 30, the new start rule with the polish meets it in
    all 30. The seeds are a triple where the old rule's failure has a margin in both of the rule's
    parts (at the benchmark's default seeds 1, 2 and 3 its score spread exceeds the allowance by
    only 2%), so the precondition does not rest on the last digits of a swarm.

    Known-bad (the precondition): the old start rule, without the polish, fails. Its best scores
    24.00, 27.82 and 28.01 spread 4.01 against the allowed 2 + 0.05 x 24.00 = 3.20 (1.25 times),
    and three parameters' best values spread beyond their 68% widths, the worst (p1, on the ridge)
    1.47 times; the test asserts both by at least 1.2 times. Known-good: the new start rule with the
    polish meets it, every swarm's polished best at the minimum's score 21 within 1e-9 (score
    spread under a hundredth of the allowance, every parameter's under a hundredth of its width),
    and the polish alone (:func:`mimic_bench.polish.run`), from each of the old rule's three bests,
    reaches it within 1e-9 too, within :data:`MAX_RUNS`: the minimum's score is ``|e|^2 = 21`` by
    construction, and the residuals are linear, so the polish's regression model is exact."""

    SEEDS = (31, 32, 33)
    MARGIN = 1.2

    @classmethod
    def setUpClass(cls):
        cls.ridge = Ridge()
        with mock.patch.object(swarm_module, "start_velocities", old_start_velocities):
            cls.old = [cls.ridge.swarm(seed, polished=False) for seed in cls.SEEDS]
        cls.new = [cls.ridge.swarm(seed, polished=True) for seed in cls.SEEDS]

    def test_the_problem_as_stated(self):
        ridge = self.ridge
        correlation = ridge.C[0, 1] / math.sqrt(ridge.C[0, 0] * ridge.C[1, 1])
        self.assertAlmostEqual(correlation, -0.78, places=12)
        np.testing.assert_allclose(np.linalg.inv(ridge.A.T @ ridge.A), ridge.C, rtol=0, atol=1e-15)
        self.assertAlmostEqual(float(ridge.score(ridge.minimum[None])[0]), 21.0, places=10)
        np.testing.assert_allclose(ridge.A.T @ ridge.e, 0.0, atol=1e-12)
        self.assertTrue(np.all(2.0 * 1.6448536 * ridge.sigma < 0.12))

    def test_known_bad_the_old_start_rule_disagrees(self):
        result = self.ridge.agreement(self.old)
        self.assertFalse(result.agree)
        self.assertFalse(result.scores_agree)
        self.assertGreater(result.spread, self.MARGIN * result.allowed)
        worst = max(entry.spread / entry.width for entry in result.parameters)
        self.assertGreater(worst, self.MARGIN)

    def test_known_good_the_new_start_rule_with_the_polish_agrees(self):
        result = self.ridge.agreement(self.new)
        self.assertTrue(result.agree)
        self.assertLess(result.spread, 0.01 * result.allowed)
        for entry in result.parameters:
            self.assertLess(entry.spread, 0.01 * entry.width)
        for swarm in self.new:
            self.assertAlmostEqual(swarm.best.score, Ridge.MINIMUM, delta=1e-9)

    def test_known_good_the_polish_alone_from_the_old_bests(self):
        for swarm in self.old:
            with self.subTest(start=swarm.best.score):
                self.assertGreater(swarm.best.score, Ridge.MINIMUM + 1.0)
                refined = run(swarm.best.unit, self.ridge.residuals, [(0.0, 1.0)] * Ridge.D)
                self.assertAlmostEqual(refined.best.score, Ridge.MINIMUM, delta=1e-9)
                self.assertLessEqual(refined.runs, MAX_RUNS)


# ------------------------------------------------------------------------------------------------
# The trust-region regression polish.
# ------------------------------------------------------------------------------------------------

DIMENSIONS = 13
UNIT_BOX = [(0.0, 1.0)] * DIMENSIONS


def drive(polish_object: TrustRegionPolish, function):
    """Run ``polish_object`` to its stop by its ask/tell interface, ``function`` mapping a batch's
    points to their residuals."""
    while (batch := polish_object.ask()) is not None:
        polish_object.tell(function(batch.points))
    return polish_object.result()


def result_bytes(result) -> bytes:
    """A result, every field (evaluations and iteration records included), as bytes: JSON of its
    fields, floats written by ``repr`` (which round-trips them exactly)."""
    return json.dumps(dataclasses.asdict(result), sort_keys=True).encode()


def rowwise(function):
    """``function`` evaluated one point at a time, so a point's residuals do not depend on the
    batch it arrives in (a matrix product over a whole batch may round differently from one
    over a single row)."""

    def evaluate(X):
        return np.array([function(np.asarray(point)[None, :])[0] for point in X])

    return evaluate


def free_count(point, bounds) -> int:
    """``n_f`` at ``point``: dimensions of non-zero width not at a face."""
    box = np.asarray(bounds, dtype=np.float64)
    point = np.asarray(point)
    at_face = (point == box[:, 0]) | (point == box[:, 1])
    return int(np.sum((box[:, 1] > box[:, 0]) & ~at_face))


class Valley:
    """A calibrated curved-valley problem: 13 parameters in the unit box, 16 residuals, every one
    zero at ``u*`` so ``S(u*) = 0`` is the global minimum. With ``z = u - u*``:

    * three curved valleys in soft directions, ``W (z_1 - kappa z_0^2)``, ``W (z_3 - kappa
      z_2^2)``, ``W (z_5 - kappa z_4^2)``, and their soft floors ``1.5 z_0``, ``1.5 z_2``,
      ``1.5 z_4``;
    * four moderate parameters, ``c_j z_d`` for ``d`` = 6 to 9 and ``c`` = 6, 9, 12, 15;
    * three near-inert parameters, ``0.05 z_d`` for ``d`` = 10 to 12;
    * three quadratic couplings, ``a z_0 z_2``, ``a z_2 z_4``, ``a z_0 z_4``;
    * a small-scale ripple added to every residual, ``eps (sin(2 pi (u . w_i) / 0.03 + phi_i) -
      sin(2 pi (u* . w_i) / 0.03 + phi_i))``, zero at ``u*``: ``w_i`` the rows of a
      ``default_rng(seed).normal(size=(16, 13))`` draw each scaled to unit length, then ``phi_i``
      the same stream's ``uniform(0, 2 pi, 16)``.

    ``u*`` = (0.35, 0.40, 0.45, 0.50, 0.40, 0.55, 0.45, 0.60, 0.50, 0.40, 0.50, 0.50, 0.50).

    The starts lie mainly along the soft valleys: from ``default_rng(start_seed)``, for each
    valley pair (0, 1), (2, 3), (4, 5) in turn ``z_s = uniform(-0.3, 0.3)`` and ``z_w = kappa z_s^2
    + normal(0, 0.03)``; then ``z_6..9 = normal(0, 0.06, 4)`` and ``z_10..12 = uniform(-0.4, 0.4,
    3)``; a draw is kept when it lies in the box with ``3 <= S <= 8``, until ``count`` are kept.

    The two settings: (A) ``W`` 20, ``kappa`` 4, ``a`` 10, ``eps`` 0.12; (B) ``W`` 15, ``kappa`` 8,
    ``a`` 20, ``eps`` 0.08; each at problem seed 11 and start seed 5, 20 starts.
    """

    USTAR = np.array([0.35, 0.40, 0.45, 0.50, 0.40, 0.55, 0.45, 0.60, 0.50, 0.40, 0.50, 0.50, 0.50])
    MODERATE = np.array([6.0, 9.0, 12.0, 15.0])
    SOFT, INERT, WAVELENGTH, RESIDUALS = 1.5, 0.05, 0.03, 16

    def __init__(self, W: float, kappa: float, a: float, eps: float, seed: int = 11):
        self.W, self.kappa, self.a, self.eps = W, kappa, a, eps
        rng = np.random.default_rng(seed)
        w = rng.normal(size=(self.RESIDUALS, DIMENSIONS))
        self.w = w / np.linalg.norm(w, axis=1, keepdims=True)
        self.phase = rng.uniform(0.0, 2.0 * math.pi, self.RESIDUALS)

    def residuals(self, U: np.ndarray) -> np.ndarray:
        U = np.atleast_2d(np.asarray(U, dtype=np.float64))
        z = U - self.USTAR
        W, k, s, a = self.W, self.kappa, self.SOFT, self.a
        columns = [
            W * (z[:, 1] - k * z[:, 0] ** 2),
            W * (z[:, 3] - k * z[:, 2] ** 2),
            W * (z[:, 5] - k * z[:, 4] ** 2),
            s * z[:, 0],
            s * z[:, 2],
            s * z[:, 4],
        ]
        columns += [c * z[:, d] for c, d in zip(self.MODERATE, range(6, 10), strict=True)]
        columns += [self.INERT * z[:, d] for d in (10, 11, 12)]
        columns += [a * z[:, 0] * z[:, 2], a * z[:, 2] * z[:, 4], a * z[:, 0] * z[:, 4]]
        R = np.stack(columns, axis=1)
        if self.eps:
            argument = 2.0 * math.pi * (U @ self.w.T) / self.WAVELENGTH + self.phase
            at_minimum = 2.0 * math.pi * (self.USTAR @ self.w.T) / self.WAVELENGTH + self.phase
            R = R + self.eps * (np.sin(argument) - np.sin(at_minimum))
        return R

    def score(self, U: np.ndarray) -> np.ndarray:
        R = self.residuals(U)
        return np.sum(R * R, axis=1)

    def starts(self, count: int = 20, seed: int = 5) -> list[np.ndarray]:
        rng = np.random.default_rng(seed)
        kept = []
        while len(kept) < count:
            z = np.zeros(DIMENSIONS)
            for soft, curved in ((0, 1), (2, 3), (4, 5)):
                z[soft] = rng.uniform(-0.3, 0.3)
                z[curved] = self.kappa * z[soft] ** 2 + rng.normal(0.0, 0.03)
            z[6:10] = rng.normal(0.0, 0.06, 4)
            z[10:13] = rng.uniform(-0.4, 0.4, 3)
            u = self.USTAR + z
            if np.any(u < 0.0) or np.any(u > 1.0):
                continue
            if 3.0 <= float(self.score(u[None])[0]) <= 8.0:
                kept.append(u)
        return kept


VALLEYS = {
    "A": dict(W=20.0, kappa=4.0, a=10.0, eps=0.12),
    "B": dict(W=15.0, kappa=8.0, a=20.0, eps=0.08),
}


CAPPED_ITERATIONS = 3
"""The iteration cap of the capped run the valley controls compare with the full one."""

FLOOR_SCORE = 0.15
"""A start ends at the floor when its best score is at most this."""

FLOOR_SHARE = 0.35
"""The least share of starts that must end at the floor: the full run's measured shares are 0.45
(A) and 0.80 (B), the capped run's 0 and 0.25, so the bound is two starts of 20 clear of the
nearest of each."""


def valley_table(name: str) -> list[dict]:
    """Per start of valley ``name``: the start's score, and the end score, stop and runs of the
    full trust-region polish and of the polish capped at :data:`CAPPED_ITERATIONS` iterations."""
    problem = Valley(**VALLEYS[name])
    rows = []
    for start in problem.starts():
        full = run(start, problem.residuals, UNIT_BOX)
        capped = run(start, problem.residuals, UNIT_BOX, max_iterations=CAPPED_ITERATIONS)
        rows.append(
            dict(
                start=float(problem.score(start[None])[0]),
                full=full.best.score,
                full_stop=full.stop.reason,
                capped=capped.best.score,
            )
        )
    return rows


class TestTrrConstants(unittest.TestCase):
    def test_the_stated_values(self):
        self.assertEqual((DELTA_START, DELTA_MIN, DELTA_MAX), (0.10, 0.015, 0.15))
        self.assertEqual((LADDER, RUNG_FLOOR), ((0.25, 0.5, 1.0, 2.0), 0.01))
        self.assertEqual((FIT_RADIUS_FACTOR, FIT_RADIUS_CAP, MIN_FIT_FACTOR), (2.0, 0.30, 2))
        self.assertEqual((POISE_THRESHOLD, SMALL_GAIN, SMALL_GAIN_ITERATIONS), (0.25, 0.005, 3))
        self.assertEqual((MAX_ITERATIONS, MAX_ITERATIONS_LIMIT, MAX_RUNS), (40, 49, 240))


class TestTrrValleys(unittest.TestCase):
    """The curved valleys (:class:`Valley`), 20 starts each, run to their stop and capped at
    :data:`CAPPED_ITERATIONS` iterations.

    Known-good, per problem: the share of starts whose full run ends with ``S <=``
    :data:`FLOOR_SCORE` is at least :data:`FLOOR_SHARE`, and at most 2 of 20 stop on a cap.
    Known-bad: the capped run's share is below the same bound in both problems, so the bound tells
    a run that stops early on a valley from one that follows it to the floor."""

    @classmethod
    def setUpClass(cls):
        cls.tables = {name: valley_table(name) for name in VALLEYS}

    def share(self, name: str, key: str) -> float:
        return float(np.mean([row[key] <= FLOOR_SCORE for row in self.tables[name]]))

    def test_the_problems_as_stated(self):
        for name, settings in VALLEYS.items():
            problem = Valley(**settings)
            self.assertEqual(float(problem.score(Valley.USTAR[None])[0]), 0.0)
            scores = [row["start"] for row in self.tables[name]]
            self.assertEqual(len(scores), 20)
            self.assertTrue(all(3.0 <= score <= 8.0 for score in scores))
        # The first four starts' scores, to one decimal, as the stated draws give them.
        self.assertEqual([round(r["start"], 1) for r in self.tables["A"][:4]], [3.7, 4.4, 3.0, 4.8])
        self.assertEqual([round(r["start"], 1) for r in self.tables["B"][:4]], [3.8, 3.3, 5.8, 3.8])

    def test_known_good_the_full_run_reaches_the_floor_from_enough_starts(self):
        for name, rows in self.tables.items():
            with self.subTest(problem=name):
                self.assertGreaterEqual(self.share(name, "full"), FLOOR_SHARE)
                caps = sum(row["full_stop"] in ("iterations cap", "runs cap") for row in rows)
                self.assertLessEqual(caps, 2)

    def test_known_bad_the_capped_run_does_not(self):
        for name in self.tables:
            with self.subTest(problem=name):
                self.assertLess(self.share(name, "capped"), FLOOR_SHARE)


class ModelSpy(TrustRegionPolish):
    """The polish, recording each model it fits (it changes nothing)."""

    def __init__(self, *args, **kwargs):
        self.models = []
        super().__init__(*args, **kwargs)

    def _model(self, base, fit):
        M = super()._model(base, fit)
        self.models.append((base, tuple(int(i) for i in fit), M))
        return M


class ForeignFit(TrustRegionPolish):
    """A known-bad variant: its model is also fitted on one foreign point and residual vector (a
    run the polish never requested, as a stored run near its start would be)."""

    foreign_point: np.ndarray
    foreign_residuals: np.ndarray

    def _model(self, base, fit):
        M = np.zeros((self._residuals[base].size, self._width.size))
        offsets = np.vstack(
            [
                self._offsets(base)[fit],
                ((self.foreign_point - self._points[base]) / self._width)[None, :],
            ]
        )
        differences = np.vstack(
            [
                np.array([self._residuals[i] for i in fit]).reshape(
                    len(fit), self._residuals[base].size
                ),
                self.foreign_residuals,
            ]
        )
        M[:] = trr_regression_model(offsets, differences - self._residuals[base])
        return M


class OneSidedRepair(ModelSpy):
    """A known-bad variant: its repair keeps only the points offset upward in every coordinate
    (in an empty fit set, ``x + delta e_d`` alone, a forward-difference design on ``n_f`` points
    rather than ``2 n_f``); it records its models as :class:`ModelSpy` does."""

    def _repair(self, base, fit, delta, radius, free, at_low, at_high):
        points = super()._repair(base, fit, delta, radius, free, at_low, at_high)
        return [point for point in points if np.all(point >= self._points[base])]


class TestTrrModel(unittest.TestCase):
    """The model: a regression over the polish's own valued evaluations only."""

    def test_known_good_linear_residuals_reach_the_gauss_newton_minimiser_in_the_first_ladder(self):
        """``r(x) = A x - b`` in four dimensions, ``b`` with a part the columns of ``A`` cannot fit
        (so the minimum's sum of squares is not zero), its minimiser 0.0274 from the start: inside
        every rung at ``DELTA_START`` but the shortest (0.025). The repair makes the fit set poised,
        the regression on a linear residual is exact, so the first ladder evaluates the minimiser
        (worked by :func:`numpy.linalg.lstsq`) from rung 1 on (rungs 1 to 3 give the same point,
        evaluated once) and rung 0's step lies on its sphere."""
        rng = np.random.default_rng(5)
        A = rng.normal(size=(7, 4))
        start = np.full(4, 0.5)
        x_near = start + 0.01 * np.array([1.0, -2.0, 1.5, 0.5])
        b = A @ x_near + (np.eye(7) - A @ np.linalg.pinv(A)) @ rng.normal(size=7)
        solution, *_ = np.linalg.lstsq(A, b, rcond=None)
        minimum = float(np.sum((A @ solution - b) ** 2))
        self.assertGreater(minimum, 0.1)
        result = run(start, lambda X: np.atleast_2d(X) @ A.T - b, [(0.0, 1.0)] * 4)
        first = result.iterations[0]
        self.assertTrue(first.poised)
        self.assertEqual(first.repair, 2 * 4)
        self.assertEqual(first.on_sphere, (True, False, False, False))
        self.assertEqual(first.ladder, 2)
        ladder = [e for e in result.evaluations if e.iteration == 1 and e.kind == "ladder"]
        np.testing.assert_allclose(ladder[1].point, solution, rtol=0, atol=1e-10)
        self.assertEqual(ladder[1].rung, 1)
        # A later iteration can evaluate the minimiser again, its score differing in the last bit
        # with the platform's linear algebra, so the best is the minimiser, not that evaluation.
        np.testing.assert_allclose(result.best.point, ladder[1].point, rtol=0, atol=1e-10)
        self.assertAlmostEqual(result.best.score, ladder[1].score, places=12)
        self.assertAlmostEqual(result.best.score, minimum, places=10)
        # An improvement by a step inside its rung's sphere keeps the radius.
        self.assertEqual((first.source, first.rung, first.delta_next), ("ladder", 1, DELTA_START))

    def test_known_good_quadratic_residuals_give_the_exact_jacobian(self):
        """``r_i(x) = sum_d A_id z_d + sum_(d <= e) Q_ide z_d z_e``, ``z = x - c``, in three
        dimensions: the first repair is ``x +- DELTA_START e_d`` (every direction is weak in an
        empty fit set, then ``-e_d`` to make up ``2 n_f``), and a regression on those symmetric
        pairs is the central difference, exact for a quadratic: the model is the analytic Jacobian
        ``A_id + sum_e dQ/dz_d`` at the start, to rounding."""
        rng = np.random.default_rng(7)
        A = rng.normal(size=(5, 3))
        Q = rng.normal(size=(5, 3, 3)) * 4.0
        Q = np.triu(Q)
        c = np.array([0.42, 0.55, 0.47])

        def residuals(X):
            Z = np.atleast_2d(X) - c
            return Z @ A.T + np.einsum("pd,ide,pe->pi", Z, Q, Z)

        start = np.array([0.5, 0.5, 0.5])
        z = start - c
        jacobian = A + np.einsum("ide,e->id", Q, z) + np.einsum("ide,d->ie", Q, z)
        spy = ModelSpy([(0.0, 1.0)] * 3, start, max_iterations=1)
        result = drive(spy, residuals)
        repair = np.array([e.point for e in result.evaluations if e.kind == "repair"])
        expected = np.vstack([start + DELTA_START * np.eye(3), start - DELTA_START * np.eye(3)])
        np.testing.assert_allclose(repair, expected, rtol=0, atol=1e-15)
        _, fit, M = spy.models[0]
        self.assertEqual(len(fit), 6)
        np.testing.assert_allclose(M, jacobian, rtol=0, atol=1e-10)
        # Known-bad: the polish driven with a one-sided repair (a forward difference, as a fit
        # on n_f points would be) fits a model off by Q_dd x DELTA_START.
        one_sided = OneSidedRepair([(0.0, 1.0)] * 3, start, max_iterations=1)
        drive(one_sided, residuals)
        _, fit, forward = one_sided.models[0]
        self.assertEqual(len(fit), 3)
        self.assertGreater(float(np.max(np.abs(forward - jacobian))), 1e-2)
        # The same, worked by hand from the forward points.
        by_hand = trr_regression_model(
            DELTA_START * np.eye(3), residuals(start + DELTA_START * np.eye(3)) - residuals(start)
        )
        np.testing.assert_allclose(forward, by_hand, rtol=0, atol=1e-12)

    def test_known_good_a_stored_point_the_polish_did_not_request_changes_nothing(self):
        """A caller holding a run of a foreign point within the fit radius of the start (start +
        0.15 e_0 on valley (A)'s first start) gives the polish the same batches and records as one
        holding nothing: the polish never requests that point, and is never given it."""
        problem = Valley(**VALLEYS["A"])
        start = problem.starts(1)[0]
        foreign = start.copy()
        foreign[0] += 0.15
        requested = []
        store = {tuple(foreign): problem.residuals(foreign[None])[0]}

        def store_backed(X):
            rows = []
            for point in X:
                requested.append(tuple(point))
                if tuple(point) not in store:
                    store[tuple(point)] = problem.residuals(point[None])[0]
                rows.append(store[tuple(point)])
            return np.array(rows)

        held = run(start, store_backed, UNIT_BOX)
        fresh = run(start, rowwise(problem.residuals), UNIT_BOX)
        self.assertEqual(result_bytes(held), result_bytes(fresh))
        self.assertNotIn(tuple(foreign), requested)

    def test_known_bad_a_model_fitted_on_a_foreign_point_changes_the_polish(self):
        problem = Valley(**VALLEYS["A"])
        start = problem.starts(1)[0]
        foreign = start.copy()
        foreign[0] += 0.15
        fresh = run(start, problem.residuals, UNIT_BOX)
        variant = ForeignFit(UNIT_BOX, start)
        variant.foreign_point = foreign
        variant.foreign_residuals = problem.residuals(foreign[None])
        bad = drive(variant, problem.residuals)
        self.assertNotEqual(result_bytes(bad), result_bytes(fresh))
        fresh_points = [e.point for e in fresh.evaluations]
        bad_points = [e.point for e in bad.evaluations]
        self.assertNotEqual(fresh_points, bad_points)


class TestTrrStep(unittest.TestCase):
    """Moré's step on the ball, against answers worked another way."""

    def test_known_good_inside_the_ball_the_least_squares_step(self):
        rng = np.random.default_rng(11)
        M = rng.normal(size=(6, 3))
        r = rng.normal(size=6)
        expected, *_ = np.linalg.lstsq(M, -r, rcond=None)
        v, on_sphere = trr_step(M, r, 10.0 * float(np.linalg.norm(expected)))
        np.testing.assert_allclose(v, expected, rtol=0, atol=1e-12)
        self.assertFalse(on_sphere)

    def test_known_good_on_the_sphere_the_constrained_minimum(self):
        """In two dimensions the constrained minimum on the circle of radius 0.05 is found by
        brute force over 200,000 angles; the step reaches it (to the brute force's resolution) and
        lies on the circle. Known-bad: the unconstrained step leaves the ball, and the
        unconstrained step scaled back to the circle is worse than the constrained minimum."""
        M = np.array([[8.0, 0.0], [0.0, 1.0], [1.0, 0.5]])
        r = np.array([1.0, 1.0, -0.3])
        radius = 0.05

        def value(v):
            return float(np.sum((r + M @ v) ** 2))

        angles = np.linspace(0.0, 2.0 * math.pi, 200_000, endpoint=False)
        circle = radius * np.stack([np.cos(angles), np.sin(angles)], axis=1)
        brute = min(value(v) for v in circle)
        v, on_sphere = trr_step(M, r, radius)
        self.assertTrue(on_sphere)
        self.assertAlmostEqual(float(np.linalg.norm(v)), radius, places=12)
        self.assertLessEqual(value(v), brute + 1e-9)
        unconstrained, *_ = np.linalg.lstsq(M, -r, rcond=None)
        self.assertGreater(float(np.linalg.norm(unconstrained)), radius)
        scaled = unconstrained * radius / np.linalg.norm(unconstrained)
        self.assertGreater(value(scaled), value(v) + 1e-3)

    def test_a_dimension_the_model_does_not_see_does_not_move(self):
        M = np.array([[2.0, 0.0], [1.0, 0.0]])
        v, _ = trr_step(M, np.array([0.3, -0.1]), 1.0)
        self.assertEqual(v[1], 0.0)
        v, on_sphere = trr_step(np.zeros((2, 2)), np.array([0.3, -0.1]), 1.0)
        np.testing.assert_array_equal(v, [0.0, 0.0])
        self.assertFalse(on_sphere)


def corner_residuals(U):
    """The corner problem: 13 parameters, residuals ``20 (u_1 - 0.5 - 4 (u_0 - 0.4)^2)``, ``1.5
    (u_0 - 0.4)`` and ``6 (u_d - t_d)`` for ``d`` = 2 to 12, ``t_d`` = 0.5 except ``t_6 = -0.2``,
    ``t_7 = 1.2`` and ``t_8 = -0.1``, outside the unit box. The constrained minimum holds
    ``(u_6, u_7, u_8)`` on the faces (0, 1, 0), with ``S = 36 (0.2^2 + 0.2^2 + 0.1^2) = 3.24``."""
    U = np.atleast_2d(U)
    target = np.full(DIMENSIONS, 0.5)
    target[6], target[7], target[8] = -0.2, 1.2, -0.1
    columns = [20.0 * (U[:, 1] - 0.5 - 4.0 * (U[:, 0] - 0.4) ** 2), 1.5 * (U[:, 0] - 0.4)]
    columns += [6.0 * (U[:, d] - target[d]) for d in range(2, DIMENSIONS)]
    return np.stack(columns, axis=1)


CORNER_MINIMUM = 36.0 * (0.2**2 + 0.2**2 + 0.1**2)


def corner_starts():
    """Eight starts: ``clip(0.5 + normal(0, 0.12, 13), 0.05, 0.95)`` from ``default_rng(3)``."""
    rng = np.random.default_rng(3)
    return [np.clip(0.5 + rng.normal(0.0, 0.12, DIMENSIONS), 0.05, 0.95) for _ in range(8)]


class NoFaceHolding(TrustRegionPolish):
    """A known-bad variant: no face dimension is ever held."""

    def _held(self, g, at_low, at_high):
        return np.zeros_like(at_low)


class TestTrrFaces(unittest.TestCase):
    def test_the_sign_convention(self):
        """Descent is along ``-g``: a lower face is held when ``g_d > 0``, an upper one when ``g_d
        < 0``; a dimension off its faces never. Known-bad: the reversed convention holds the other
        two."""
        g = np.array([1.0, -1.0, 1.0, -1.0, 0.5, 0.0])
        at_low = np.array([True, True, False, False, False, True])
        at_high = np.array([False, False, True, True, False, False])
        held = trr_held(g, at_low, at_high)
        np.testing.assert_array_equal(held, [True, False, False, True, False, False])
        reversed_ = (at_low & (g < 0)) | (at_high & (g > 0))
        self.assertFalse(np.array_equal(held, reversed_))

    def test_known_good_the_corner_with_three_face_bound_dimensions(self):
        """With face holding, in at least 7 of 8 starts: all three bound dimensions end exactly on
        their faces, ``S <= 3.25`` (the minimum, 3.24, worked in closed form), a converged stop, and
        fewer than 200 runs."""
        self.assertAlmostEqual(CORNER_MINIMUM, 3.24, places=12)
        good = 0
        for start in corner_starts():
            result = run(start, corner_residuals, UNIT_BOX)
            point = np.array(result.best.point)
            good += bool(
                np.array_equal(point[6:9], [0.0, 1.0, 0.0])
                and result.best.score <= 3.25
                and result.stop.converged
                and result.runs < 200
            )
        self.assertGreaterEqual(good, 7)

    def test_known_bad_without_face_holding_the_corner_costs_200_runs(self):
        """Without face holding at least 200 runs in at least 7 of 8. The fault is cost only:
        every start still ends on all three faces with ``S <= 3.30``. The bound is looser than the
        known-good's 3.25 because this variant stops at the runs cap before it converges, so its
        last score depends on the path, and the path on the linear-algebra library's last bits
        (3.2400 to 3.2473 on one machine, 3.2551 on another)."""
        results = [
            drive(NoFaceHolding(UNIT_BOX, start), corner_residuals) for start in corner_starts()
        ]
        self.assertGreaterEqual(sum(result.runs >= 200 for result in results), 7)
        for result in results:
            self.assertTrue(np.array_equal(np.array(result.best.point)[6:9], [0.0, 1.0, 0.0]))
            self.assertLessEqual(result.best.score, 3.30)


def no_value_region(U):
    """The corner problem with no value (every residual NaN) where ``u_9 > 0.56``: beside the
    descent from the starts below, which hold ``u_9 = 0.5``."""
    U = np.atleast_2d(U)
    R = corner_residuals(U).copy()
    R[U[:, 9] > 0.56] = np.nan
    return R


def no_value_starts():
    """Four starts on the corner problem's curved valley: 0.5 everywhere but ``u_0 = y`` and ``u_1
    = 0.5 + 4 (y - 0.4)^2``, for ``y`` = 0.7, 0.8, 0.9, 0.95."""
    starts = []
    for y in (0.7, 0.8, 0.9, 0.95):
        start = np.full(DIMENSIONS, 0.5)
        start[0], start[1] = y, 0.5 + 4.0 * (y - 0.4) ** 2
        starts.append(start)
    return starts


class FitWithoutValues(TrustRegionPolish):
    """A known-bad variant: points without a value are admitted to the fit set (and so to poise and
    the fit)."""

    def _fit_set(self, base, radius):
        distance = np.linalg.norm(self._offsets(base), axis=1)
        return np.flatnonzero((distance > 0.0) & (distance <= radius))


class TestTrrValues(unittest.TestCase):
    def test_known_good_descent_beside_a_region_without_values(self):
        """In at least 3 of 4 starts the polish ends within 0.02 of the minimum (``S <= 3.26``)
        with a recorded stop, and at a converged stop with a valued fit of at least ``2 n_f``
        (``n_f`` counted at its end point)."""
        good = 0
        for start in no_value_starts():
            result = run(start, no_value_region, UNIT_BOX)
            minimum_fit = MIN_FIT_FACTOR * free_count(result.best.point, UNIT_BOX)
            good += bool(
                result.best.score <= CORNER_MINIMUM + 0.02
                and result.stop.reason in TRR_STOP_REASONS
                and (not result.stop.converged or result.stop.valued_fit >= minimum_fit)
            )
        self.assertGreaterEqual(good, 3)

    def test_known_bad_points_without_a_value_in_the_fit(self):
        """Admitting them makes the model non-finite: the step is refused and the polish stops
        ``model not finite`` in its first iteration, before any ladder, in 4 of 4."""
        for start in no_value_starts():
            with self.subTest(start=start[0]):
                result = drive(FitWithoutValues(UNIT_BOX, start), no_value_region)
                self.assertEqual(result.stop.reason, "model not finite")
                self.assertFalse(result.stop.converged)
                self.assertEqual(result.iterations, ())
                self.assertEqual({e.kind for e in result.evaluations}, {"start", "repair"})

    def test_a_start_surrounded_by_points_without_a_value(self):
        """Every point but the start lacks a value: the first repair (``2 n_f`` = 26 points, none
        valued) stops the polish ``repair without a value`` with no iteration completed."""
        start = np.full(DIMENSIONS, 0.5)

        def isolated(U):
            U = np.atleast_2d(U)
            R = corner_residuals(U).copy()
            R[np.any(U != start, axis=1)] = np.nan
            return R

        result = run(start, isolated, UNIT_BOX)
        self.assertEqual(result.stop.reason, "repair without a value")
        self.assertEqual(result.iterations, ())
        self.assertEqual(result.runs, 2 * DIMENSIONS)
        self.assertIs(result.best, result.evaluations[0])

    def test_poise_counts_valued_points_only(self):
        """``r(x) = x - (0.5, 0.5)`` from its exact minimum, in two dimensions, so every ladder
        fails. Known-good: every point valued; the fit sets are poised and the fourth failure, at
        ``DELTA_MIN``, stops ``converged (radius)``. Known-bad (no value where ``x_1 < 0.5``): the
        first repair asks ``2 n_f`` = 4 points, one without a value, so the fit set holds 3 valued
        points and is unpoised (hand-worked); at ``DELTA_MIN`` the fit set again holds 3 valued
        points, so the failure there stops ``stopped (radius, unpoised)`` with that size."""
        centre = np.array([0.5, 0.5])

        def linear_residuals(X):
            return np.atleast_2d(X) - centre

        def without_values(X):
            R = (np.atleast_2d(X) - centre).astype(np.float64)
            R[np.atleast_2d(X)[:, 1] < 0.5] = np.nan
            return R

        good = run(centre, linear_residuals, [(0.0, 1.0)] * 2)
        self.assertEqual(good.stop.reason, "converged (radius)")
        self.assertTrue(good.stop.poised)
        self.assertGreaterEqual(good.stop.valued_fit, 4)
        bad = run(centre, without_values, [(0.0, 1.0)] * 2)
        first = bad.iterations[0]
        self.assertEqual((first.repair, first.valued_fit, first.poised), (4, 3, False))
        self.assertEqual(bad.stop.reason, "stopped (radius, unpoised)")
        self.assertFalse(bad.stop.converged)
        self.assertEqual((bad.stop.poised, bad.stop.valued_fit), (False, 3))
        self.assertEqual(bad.stop.delta, DELTA_MIN)


class EvaluateDuplicates(TrustRegionPolish):
    """A known-bad variant: it does not de-duplicate, so a batch may ask a point it has already
    evaluated."""

    def _new(self, points):
        return list(points)


class ProjectAnyway(TrustRegionPolish):
    """A known-bad variant: a repair point whose ``x + delta w`` and ``x - delta w`` both leave the
    box is always the projection of ``x + delta w``, however little it moves."""

    def _place(self, x, delta, w):
        forward = x + delta * w * self._width
        if self._inside(forward) or self._inside(x - delta * w * self._width):
            return super()._place(x, delta, w)
        return np.clip(forward, self._low, self._high)


class TestTrrRepairRules(unittest.TestCase):
    """An empty fit set, a repair emptied by de-duplication, and the last placement fallback, each
    on a scripted case worked by hand."""

    def test_an_empty_fit_set_gives_a_zero_model(self):
        """Every dimension of zero width, residuals constant: nothing can move, so the fit set is
        always empty, the model zero, every ladder trial the start itself (de-duplicated to
        nothing) and every iteration a failure. The radius halves 0.1, 0.05, 0.025, then 0.015 by
        the floor, and the fourth failure stops ``converged (radius)`` (poised: no free dimension
        and no face), with no run and the start the best."""
        bounds = [(0.5, 0.5), (0.5, 0.5)]
        for residual in ((0.0, 0.0), (1.0, 2.0)):
            with self.subTest(residual=residual):
                result = run([0.5, 0.5], lambda X, r=residual: np.tile(r, (len(X), 1)), bounds)
                self.assertEqual(result.stop.reason, "converged (radius)")
                self.assertEqual([it.delta for it in result.iterations], [0.1, 0.05, 0.025, 0.015])
                for it in result.iterations:
                    self.assertEqual(
                        (it.improved, it.poised, it.valued_fit, it.repair, it.ladder),
                        (False, True, 0, 0, 0),
                    )
                self.assertEqual((result.runs, result.batches), (0, 1))
                self.assertIs(result.best, result.evaluations[0])
                self.assertEqual(result.best.score, float(np.sum(np.square(residual))))
                self.assertEqual(result.stop.projected_gradient, (0.0, 0.0))

    def lookup(self, X):
        """One residual, 3 at x = 5 and 2 at x = 6 (scores 9 and 4), no value anywhere else."""
        table = {5.0: 3.0, 6.0: 2.0}
        return np.array([[table.get(float(point[0]), math.nan)] for point in X])

    def batches(self, polish_object):
        seen = []
        while (batch := polish_object.ask()) is not None:
            seen.append((batch.number, batch.iteration, batch.kind, batch.points[:, 0].tolist()))
            polish_object.tell(self.lookup(batch.points))
        return seen, polish_object.result()

    def test_known_good_an_empty_fit_set_with_a_free_dimension(self):
        """One dimension, box [0, 1], from 1 (its upper face), one residual ``r = x - 0.97`` with
        a value at 1 and at every ``x <= 0.9``, none in (0.9, 1). Worked by hand:

        * Iteration 1 (radius 0.1, fit radius 0.2): no inward point, so the repair is the inward
          point 0.9 (r = -0.07). The model, fitted on it, has slope (-0.07 - 0.03) / -0.1 = 1, so
          ``g = 0.03 > 0`` at the upper face: not held. The step -0.03 is inside every rung but
          the first, whose step is -0.025: the trials 0.975 and 0.97 (the others duplicates), no
          value. A failure: radius 0.05.
        * Iteration 2 (fit radius 0.1): 0.9 is in the fit set, poised; the one new trial 0.9875
          has no value. Radius 0.025.
        * Iteration 3 (fit radius 0.05): 0.9 is out, so the fit set is empty and unpoised, and the
          repair is the inward point 0.975, iteration 1's trial: a duplicate, so the repair is
          emptied. The model is fitted on the empty set: zero, so every trial is the iterate (a
          duplicate) and the iteration fails with no batch. Radius max(0.015, 0.0125) = 0.015.
        * Iteration 4 (fit radius 0.03): the fit set is still empty; the repair is 0.985, new and
          without a value: ``repair without a value``.

        The known-bad: the same polish with the model's differences shaped by ``reshape(len(fit),
        -1)``, which cannot shape an empty fit set, raises at iteration 3."""

        def residuals(X):
            return np.array([[x[0] - 0.97 if x[0] == 1.0 or x[0] <= 0.9 else math.nan] for x in X])

        def batches(polish_object):
            seen = []
            while (batch := polish_object.ask()) is not None:
                seen.append(
                    (batch.number, batch.iteration, batch.kind, batch.points[:, 0].tolist())
                )
                polish_object.tell(residuals(batch.points))
            return seen

        polish_object = TrustRegionPolish([(0.0, 1.0)], [1.0])
        self.assertEqual(
            batches(polish_object),
            [
                (1, 0, "start", [1.0]),
                (2, 1, "repair", [0.9]),
                (3, 1, "ladder", [0.975, 0.97]),
                (4, 2, "ladder", [0.9875]),
                (5, 4, "repair", [0.985]),
            ],
        )
        result = polish_object.result()
        self.assertEqual(result.stop.reason, "repair without a value")
        third = result.iterations[2]
        self.assertEqual(
            (third.delta, third.poised, third.valued_fit, third.repair, third.ladder),
            (0.025, False, 0, 0, 0),
        )
        self.assertEqual(third.projected_gradient, (0.0,))
        self.assertEqual([it.delta for it in result.iterations], [0.1, 0.05, 0.025])
        self.assertEqual(result.delta, 0.015)

        class ReshapedByCount(TrustRegionPolish):
            def _model(self, base, fit):
                M = np.zeros((self._residuals[base].size, self._width.size))
                offsets = self._offsets(base)[fit][:, self._scaled]
                differences = np.array([self._residuals[i] for i in fit]).reshape(len(fit), -1)
                M[:, self._scaled] = trr_regression_model(
                    offsets, differences - self._residuals[base]
                )
                return M

        with self.assertRaisesRegex(ValueError, "reshape"):
            batches(ReshapedByCount([(0.0, 1.0)], [1.0]))

    def test_known_good_a_repair_emptied_by_de_duplication(self):
        """One dimension, box [0, 10] (so the radii 0.1, 0.05 and 0.025 are steps of exactly 1,
        0.5 and 0.25), from 5, with values only at 5 and 6 (:meth:`lookup`). Worked by hand:

        * Iteration 1 (radius 0.1, fit radius 2 units): the fit set is empty, so the repair is
          ``+e`` (6, valued, score 4) then ``-e`` (4, no value). The model, fitted on 6 alone,
          steps up: the trials 5.25, 5.5, 7 (and 6, a duplicate) have no value. The lowest point
          is the repair point 6, so the radius stays 0.1.
        * Iteration 2 (at 6, radius 0.1): the fit set is {5}, one point of the two needed, its
          singular value 0.5 not weak; the repair is ``-e``: 6 - 1 = 5, the start, a duplicate.
          The repair is emptied: no batch, ``repair`` 0, unpoised. The trials 6.25, 6.5, 8 (7 a
          duplicate) have no value: a failure, radius 0.05.
        * Iteration 3 (radius 0.05, fit radius 1 unit): the fit set is again {5}; the repair is
          5.5, a duplicate of iteration 1's trial: emptied again. Only 6.125 is new: a failure.
        * Iteration 4 (radius 0.025, fit radius 0.5 units): no valued point within it, so the
          repair is 6.25 (``+e``, a duplicate) and 5.75 (``-e``), which has no value: the polish
          stops ``repair without a value``.

        Batch numbers advance only on batches asked."""
        seen, result = self.batches(TrustRegionPolish([(0.0, 10.0)], [5.0]))
        self.assertEqual(
            seen,
            [
                (1, 0, "start", [5.0]),
                (2, 1, "repair", [6.0, 4.0]),
                (3, 1, "ladder", [5.25, 5.5, 7.0]),
                (4, 2, "ladder", [6.25, 6.5, 8.0]),
                (5, 3, "ladder", [6.125]),
                (6, 4, "repair", [5.75]),
            ],
        )
        summary = [
            (it.delta, it.poised, it.valued_fit, it.repair, it.improved, it.source)
            for it in result.iterations
        ]
        self.assertEqual(
            summary,
            [
                (0.1, False, 1, 2, True, "repair"),
                (0.1, False, 1, 0, False, None),
                (0.05, False, 1, 0, False, None),
            ],
        )
        self.assertEqual(result.stop.reason, "repair without a value")
        self.assertEqual(result.best.point, (6.0,))

    def test_known_bad_evaluating_the_duplicate(self):
        """Without de-duplication iteration 2 asks the start again: a batch is stored and the
        numbers advance, and the repeated point counts twice, so a fit set of one distinct point
        passes for poised."""
        seen, result = self.batches(EvaluateDuplicates([(0.0, 10.0)], [5.0]))
        self.assertIn((4, 2, "repair", [5.0]), seen)
        second = result.iterations[1]
        self.assertEqual((second.repair, second.valued_fit, second.poised), (1, 2, True))

    def test_known_good_the_last_placement_fallback(self):
        """In the unit square at ``x = (0.97, 0.98)``, radius 0.1, ``w = (0.96, -0.28)`` (unit
        length): ``x + delta w = (1.066, 0.952)`` and ``x - delta w = (0.874, 1.008)`` both leave
        the box, and the projection of the first, (1, 0.952), moves only ``sqrt(0.03^2 + 0.028^2)
        = 0.041 < delta / 2``. So the point is along the inward coordinate direction of ``w``'s
        largest component (dimension 0): ``0.97 + 0.1`` leaves the box, so ``0.97 - 0.1``, giving
        (0.87, 0.98), a full radius from ``x``."""
        x = np.array([0.97, 0.98])
        w = np.array([0.96, -0.28])
        polish_object = TrustRegionPolish([(0.0, 1.0)] * 2, x)
        point = polish_object._place(x, 0.1, w)
        np.testing.assert_allclose(point, [0.87, 0.98], rtol=0, atol=1e-15)
        self.assertAlmostEqual(float(np.linalg.norm(point - x)), 0.1, places=15)

    def test_known_bad_the_projection_anyway(self):
        """The projection, (1, 0.952), lies under half a radius from ``x``: a repair point too close
        to resolve its direction."""
        x = np.array([0.97, 0.98])
        w = np.array([0.96, -0.28])
        point = ProjectAnyway([(0.0, 1.0)] * 2, x)._place(x, 0.1, w)
        np.testing.assert_allclose(point, [1.0, 0.952], rtol=0, atol=1e-15)
        self.assertLess(float(np.linalg.norm(point - x)), 0.05)


def iteration_record(number, delta, delta_next, *, improved, poised=True, gain=0.0):
    """A :class:`TrrIteration` with the fields the radius and stop rules read set, the rest
    neutral."""
    return TrrIteration(
        number, delta, delta_next, poised, 0, 0, (), (), 0, (), 0.0, improved, gain,
        None, None, 0.0, 0, (),
    )  # fmt: skip


def scripted(delta, events):
    """Apply scripted iteration outcomes from ``delta``: ``("fail", poised)`` or ``("rung", j,
    on_sphere, gain)``. Returns the radii after each event and ``(event number, reason)`` at the
    first stop, or None."""
    records, radii = [], []
    for number, event in enumerate(events, 1):
        if event[0] == "fail":
            improved, rung, sphere, poised, gain = False, None, False, event[1], 0.0
        else:
            improved, rung, sphere, poised, gain = True, event[1], event[2], True, event[3]
        after = trr_next_radius(delta, improved=improved, rung=rung, on_sphere=sphere)
        records.append(
            iteration_record(number, delta, after, improved=improved, poised=poised, gain=gain)
        )
        radii.append(after)
        reason = trr_rule_stop(records)
        if reason is not None:
            return radii, (number, reason)
        delta = after
    return radii, None


class TestTrrRadiusAndStops(unittest.TestCase):
    """The radius and stop rules on scripted iteration histories, every answer worked by hand."""

    def test_the_ladder_and_fit_radius(self):
        self.assertEqual(trr_ladder(0.1), (0.025, 0.05, 0.1, 0.2))
        self.assertEqual(trr_ladder(0.015), (0.01, 0.015, 0.03))
        self.assertEqual(trr_ladder(0.02), (0.01, 0.02, 0.04))
        self.assertEqual(trr_fit_radius(0.1), 0.2)
        self.assertEqual(trr_fit_radius(0.2), FIT_RADIUS_CAP)
        self.assertEqual(trr_fit_radius(DELTA_MIN), 0.03)

    def test_the_radius_rules(self):
        self.assertEqual(trr_next_radius(0.1, improved=False), 0.05)
        self.assertEqual(trr_next_radius(0.025, improved=False), DELTA_MIN)
        self.assertEqual(trr_next_radius(0.1, improved=True, rung=3, on_sphere=True), DELTA_MAX)
        self.assertEqual(trr_next_radius(0.05, improved=True, rung=3, on_sphere=True), 0.1)
        self.assertEqual(trr_next_radius(0.1, improved=True, rung=2, on_sphere=True), 0.1)
        self.assertEqual(trr_next_radius(0.1, improved=True, rung=0, on_sphere=True), 0.05)
        self.assertEqual(trr_next_radius(0.1, improved=True, rung=3, on_sphere=False), 0.1)
        self.assertEqual(trr_next_radius(0.1, improved=True, rung=None), 0.1)

    def test_failures_from_the_start(self):
        radii, stop = scripted(0.1, [("fail", True)] * 3)
        self.assertEqual(radii, [0.05, 0.025, DELTA_MIN])
        self.assertIsNone(stop)
        self.assertEqual(scripted(0.1, [("fail", True)] * 4)[1], (4, "converged (radius)"))
        self.assertEqual(
            scripted(0.1, [("fail", True)] * 3 + [("fail", False)])[1],
            (4, "stopped (radius, unpoised)"),
        )

    def test_small_rung_successes(self):
        """A success on the shortest rung at 0.1 sets 0.05 (the half bound, not the rung's 0.025),
        and the third failure after it stops; at 0.06, 0.03 and a stop at the second; at 0.03
        (rung 0.01, raised to ``DELTA_MIN`` by the bound) one poised failure stops."""
        success = ("rung", 0, True, 0.5)
        radii, stop = scripted(0.1, [success] + [("fail", True)] * 4)
        self.assertEqual(radii[0], 0.05)
        self.assertEqual(stop, (4, "converged (radius)"))
        radii, stop = scripted(0.06, [success] + [("fail", True)] * 3)
        self.assertAlmostEqual(radii[0], 0.03, places=15)
        self.assertEqual(stop, (3, "converged (radius)"))
        radii, stop = scripted(0.03, [success, ("fail", True)])
        self.assertEqual(radii[0], DELTA_MIN)
        self.assertEqual(stop, (2, "converged (radius)"))

    def test_known_bad_a_success_that_shrinks_to_its_rung(self):
        """Without the half bound (``max(DELTA_MIN, min(delta, rho))``) the success at 0.1 on the
        0.025 rung would set 0.025, and the second failure would stop; the rule keeps 0.05."""
        unbounded = max(DELTA_MIN, min(0.1, trr_ladder(0.1)[0]))
        self.assertEqual(unbounded, 0.025)
        self.assertNotEqual(trr_next_radius(0.1, improved=True, rung=0, on_sphere=True), unbounded)

    def test_small_steps(self):
        """Three improving iterations at ``DELTA_MIN``, each under ``SMALL_GAIN``, converge with or
        without poise; a gain of ``SMALL_GAIN`` or an iteration above ``DELTA_MIN`` does not."""
        small = [
            iteration_record(n, DELTA_MIN, DELTA_MIN, improved=True, poised=False, gain=0.004)
            for n in (1, 2, 3)
        ]
        self.assertEqual(trr_rule_stop(small), "converged (small steps)")
        self.assertIsNone(trr_rule_stop(small[:2]))
        large = small[:2] + [iteration_record(3, DELTA_MIN, DELTA_MIN, improved=True, gain=0.005)]
        self.assertIsNone(trr_rule_stop(large))
        wide = [iteration_record(1, 0.03, DELTA_MIN, improved=True, gain=0.001)] + small[1:]
        self.assertIsNone(trr_rule_stop(wide))

    def test_an_exact_minimum_stops_converged_after_four_failures(self):
        """``r(x) = A (x - x0)``, five dimensions, from ``x0``: every ladder fails, so the radius
        halves 0.1, 0.05, 0.025, then 0.015 by the floor, and the fourth failure stops."""
        x0 = np.linspace(0.3, 0.7, 5)
        A = np.random.default_rng(1).normal(size=(8, 5))
        result = run(x0, lambda X: (np.atleast_2d(X) - x0) @ A.T, [(0.0, 1.0)] * 5)
        self.assertEqual(result.stop.reason, "converged (radius)")
        self.assertEqual([it.delta for it in result.iterations], [0.1, 0.05, 0.025, DELTA_MIN])
        self.assertFalse(any(it.improved for it in result.iterations))
        self.assertEqual(result.best.score, 0.0)


def shoulder_residuals(U):
    """The shoulder: 13 parameters, residuals ``25 (u_1 - 0.4 - 1.5 (y - 0.3)^2)``, ``1.6 q(y)`` and
    ``8 (u_d - 0.5)`` for ``d`` = 2 to 12, ``y = u_0``, with ``q(y) = (y - 0.3) - s (erf((y - 0.6)
    / 0.06) - erf(-0.3 / 0.06))`` and ``s = 0.97 x sqrt(pi) / 2 x 0.06``: 97% of the slope of
    ``q`` is cut over ``y`` in 0.6 +- 0.06, a slow, barrier-free descent to the minimum ``S = 0``
    at ``y = 0.3``."""
    U = np.atleast_2d(U)
    y = U[:, 0]
    s = math.sqrt(math.pi) / 2.0 * 0.06 * 0.97
    erf = np.vectorize(math.erf)
    q = (y - 0.3) - s * (erf((y - 0.6) / 0.06) - math.erf(-0.3 / 0.06))
    columns = [25.0 * (U[:, 1] - 0.4 - 1.5 * (y - 0.3) ** 2), 1.6 * q]
    columns += [8.0 * (U[:, d] - 0.5) for d in range(2, DIMENSIONS)]
    return np.stack(columns, axis=1)


def shoulder_starts():
    """Four starts on the valley: 0.5 everywhere but ``u_0 = y0`` and ``u_1 = 0.4 + 1.5 (y0 -
    0.3)^2``, for ``y0`` = 0.70, 0.80, 0.90, 0.95."""
    starts = []
    for y0 in (0.70, 0.80, 0.90, 0.95):
        start = np.full(DIMENSIONS, 0.5)
        start[0], start[1] = y0, 0.4 + 1.5 * (y0 - 0.3) ** 2
        starts.append(start)
    return starts


class DecreaseRateStop(TrustRegionPolish):
    """A known-bad variant with a rate stop above the smallest radius: the radius floor 0.005, a
    failure setting the radius to half the shortest rung, a success to the improving rung (twice it
    for the top rung, at most 0.30), rungs without a floor, a fit radius of at most 0.60; and a
    stop ``converged (radius)`` below 0.005 or ``converged (decrease)`` once the last three
    iterations' decreases sum under 0.05."""

    def _fit_radius(self, delta):
        return min(2.0 * delta, 0.60)

    def _ladder(self, delta):
        return tuple(sorted({factor * delta for factor in LADDER}))

    def _next_radius(self, delta, improved, rung, on_sphere):
        rungs = self._ladder(delta)
        if not improved:
            return rungs[0] / 2.0
        if rung is None:
            return delta
        return min(2.0 * rungs[rung], 0.30) if rung == len(rungs) - 1 else rungs[rung]

    def _rule_stop(self, iterations):
        if iterations[-1].delta_next < 0.005:
            return "converged (radius)"
        if len(iterations) >= 3 and sum(entry.gain for entry in iterations[-3:]) < 0.05:
            return "converged (decrease)"
        return None


class TestTrrShoulder(unittest.TestCase):
    """A slow descent: no rate test above ``DELTA_MIN`` lets the polish cross the shoulder."""

    def test_known_good_the_polish_crosses_the_shoulder(self):
        """``S <= 0.02`` in at least 3 of 4 starts (the minimum is 0, worked in closed form)."""
        self.assertEqual(float(np.sum(shoulder_residuals(np.r_[0.3, 0.4, [0.5] * 11]) ** 2)), 0.0)
        ends = [run(start, shoulder_residuals, UNIT_BOX).best.score for start in shoulder_starts()]
        self.assertGreaterEqual(sum(score <= 0.02 for score in ends), 3)

    def test_known_bad_a_rate_stop_halts_on_the_shoulder(self):
        """The rate-stop variant stops with ``S >= 0.1`` in at least 3 of 4."""
        ends = [
            drive(DecreaseRateStop(UNIT_BOX, start), shoulder_residuals)
            for start in shoulder_starts()
        ]
        self.assertGreaterEqual(sum(end.best.score >= 0.1 for end in ends), 3)
        self.assertTrue(all(end.stop.reason.startswith("converged") for end in ends))


class TestTrrStopReasons(unittest.TestCase):
    """Every stop reason, each reached by a problem stated here, and the stop record."""

    def check_record(self, result):
        stop = result.stop
        self.assertIn(stop.reason, TRR_STOP_REASONS)
        self.assertEqual(stop.converged, stop.reason in TRR_CONVERGED)
        gains = tuple(it.gain for it in result.iterations[-3:])
        self.assertEqual(stop.last_gains, gains)
        if result.iterations and stop.reason not in ("repair without a value", "model not finite"):
            last = result.iterations[-1]
            self.assertEqual(stop.delta, last.delta)
            self.assertEqual(stop.predicted_top, last.predicted_top)
            self.assertEqual((stop.poised, stop.valued_fit), (last.poised, last.valued_fit))
            self.assertEqual(stop.held, last.held)
            self.assertEqual(stop.projected_gradient, last.projected_gradient)
            self.assertEqual(len(stop.projected_gradient), len(result.best.point))

    def test_every_reason(self):
        problem = Valley(**VALLEYS["A"])
        start = problem.starts(1)[0]
        x0 = np.linspace(0.3, 0.7, 5)
        A = np.random.default_rng(1).normal(size=(8, 5))
        reached = {}
        reached["converged (radius)"] = run(
            x0, lambda X: (np.atleast_2d(X) - x0) @ A.T, [(0.0, 1.0)] * 5
        )
        reached["converged (small steps)"] = run(shoulder_starts()[0], shoulder_residuals, UNIT_BOX)
        centre = np.array([0.5, 0.5])

        def without_values(X):
            R = (np.atleast_2d(X) - centre).astype(np.float64)
            R[np.atleast_2d(X)[:, 1] < 0.5] = np.nan
            return R

        reached["stopped (radius, unpoised)"] = run(centre, without_values, [(0.0, 1.0)] * 2)
        reached["iterations cap"] = run(start, problem.residuals, UNIT_BOX, max_iterations=2)
        reached["runs cap"] = run(start, problem.residuals, UNIT_BOX, max_runs=1)
        reached["start without a value"] = run(
            start, lambda X: np.full((len(X), 3), np.nan), UNIT_BOX
        )

        def isolated(X):
            R = problem.residuals(X)
            R[np.any(np.atleast_2d(X) != start, axis=1)] = np.nan
            return R

        reached["repair without a value"] = run(start, isolated, UNIT_BOX)
        reached["model not finite"] = drive(
            FitWithoutValues(UNIT_BOX, no_value_starts()[0]), no_value_region
        )
        self.assertEqual(set(reached), set(TRR_STOP_REASONS))
        for reason, result in reached.items():
            with self.subTest(reason=reason):
                self.assertEqual(result.stop.reason, reason)
                self.check_record(result)
        self.assertEqual(len(reached["iterations cap"].iterations), 2)
        runs_cap = reached["runs cap"]
        self.assertEqual(len(runs_cap.iterations), 1)
        self.assertEqual(
            runs_cap.runs, runs_cap.iterations[0].repair + runs_cap.iterations[0].ladder
        )
        unvalued = reached["start without a value"]
        self.assertEqual((len(unvalued.evaluations), unvalued.batches), (1, 1))
        self.assertEqual(unvalued.stop.delta, DELTA_START)
        self.assertIsNone(unvalued.stop.predicted_top)


class TestTrrInterface(unittest.TestCase):
    """The ask/tell interface: the same result whichever way it is driven, its batches, its run
    count and its refusals."""

    def test_any_driver_gives_the_same_result(self):
        """The plain driver; a driver evaluating each batch's points one at a time in reverse
        order and reassembling them; and two polishes driven in lockstep (alternating batches)
        each give byte-identical results (every driver evaluates a point alone, so its residuals
        are the same bits whichever batch carries it)."""
        problem = Valley(**VALLEYS["B"])
        evaluate = rowwise(problem.residuals)
        first, second = problem.starts(2)
        plain = [run(start, evaluate, UNIT_BOX) for start in (first, second)]
        one_by_one = TrustRegionPolish(UNIT_BOX, first)
        while (batch := one_by_one.ask()) is not None:
            rows = [evaluate(point[None])[0] for point in batch.points[::-1]]
            one_by_one.tell(np.array(rows[::-1]))
        self.assertEqual(result_bytes(one_by_one.result()), result_bytes(plain[0]))
        pair = [TrustRegionPolish(UNIT_BOX, first), TrustRegionPolish(UNIT_BOX, second)]
        while not all(p.done for p in pair):
            for p in pair:
                batch = p.ask()
                if batch is not None:
                    p.tell(evaluate(batch.points))
        for p, expected in zip(pair, plain, strict=True):
            self.assertEqual(result_bytes(p.result()), result_bytes(expected))

    def test_known_bad_a_driver_that_reorders_residuals_differs(self):
        problem = Valley(**VALLEYS["B"])
        start = problem.starts(1)[0]
        plain = run(start, problem.residuals, UNIT_BOX)
        shuffled = run(start, lambda X: problem.residuals(X)[::-1], UNIT_BOX)
        self.assertNotEqual(result_bytes(shuffled), result_bytes(plain))

    def test_batches_kinds_and_numbering(self):
        problem = Valley(**VALLEYS["A"])
        start = problem.starts(1)[0]
        polish_object = TrustRegionPolish(UNIT_BOX, start)
        self.assertEqual(polish_object.ask().number, polish_object.ask().number)
        np.testing.assert_array_equal(polish_object.ask().points, [start])
        seen = []
        while (batch := polish_object.ask()) is not None:
            seen.append((batch.number, batch.iteration, batch.kind))
            polish_object.tell(problem.residuals(batch.points))
        result = polish_object.result()
        self.assertEqual([number for number, _, _ in seen], list(range(1, len(seen) + 1)))
        self.assertEqual(seen[0], (1, 0, "start"))
        per_iteration = {}
        for _, iteration, kind in seen[1:]:
            per_iteration.setdefault(iteration, []).append(kind)
        for kinds in per_iteration.values():
            self.assertIn(kinds, (["repair", "ladder"], ["ladder"], ["repair"]))
        self.assertEqual(result.batches, len(seen))
        points = [e.point for e in result.evaluations]
        self.assertEqual(len(points), len(set(points)))
        self.assertTrue(all(0.0 <= v <= 1.0 for point in points for v in point))
        self.assertEqual(result.runs, len(points) - 1)
        self.assertIs(result.best, min(result.evaluations, key=lambda e: e.score))

    def test_reused_points_are_not_counted(self):
        """A point the caller says it already held is evaluated as any other but not counted:
        with every point reused, the runs cap of 1 never fires, and the batches are the same."""
        problem = Valley(**VALLEYS["A"])
        start = problem.starts(1)[0]
        counted = run(start, problem.residuals, UNIT_BOX)
        reused = run(
            start,
            problem.residuals,
            UNIT_BOX,
            max_runs=1,
            reused=lambda X: [True] * len(X),
        )
        self.assertEqual(reused.runs, 0)
        self.assertEqual(reused.stop.reason, counted.stop.reason)
        self.assertEqual(
            [e.point for e in reused.evaluations], [e.point for e in counted.evaluations]
        )
        self.assertTrue(all(e.reused for e in reused.evaluations))

    def test_the_runs_cap_is_checked_at_the_end_of_an_iteration(self):
        """At most one iteration's batches past the cap: at most ``max_runs - 1 + (D + n_f) + 4``
        runs (a repair holds at most ``2 n_f`` points and one per face dimension, a ladder 4)."""
        problem = Valley(**VALLEYS["A"])
        for max_runs in (1, 30, 60):
            with self.subTest(max_runs=max_runs):
                result = run(problem.starts(1)[0], problem.residuals, UNIT_BOX, max_runs=max_runs)
                self.assertEqual(result.stop.reason, "runs cap")
                self.assertGreaterEqual(result.runs, max_runs)
                self.assertLessEqual(result.runs, max_runs - 1 + 2 * DIMENSIONS + 4)
                before = result.iterations[-2].runs if len(result.iterations) > 1 else 0
                self.assertLess(before, max_runs)

    def test_refusals(self):
        for kwargs in (
            dict(max_iterations=0),
            dict(max_iterations=MAX_ITERATIONS_LIMIT + 1),
            dict(max_iterations=True),
            dict(max_iterations=2.0),
            dict(max_runs=0),
        ):
            with self.subTest(**kwargs):
                [named] = kwargs
                with self.assertRaisesRegex(PolishError, named):
                    TrustRegionPolish([(0.0, 1.0)] * 2, [0.5, 0.5], **kwargs)
        for bounds, start, named in (
            ([(1.0, 0.0)], [0.5], "bounds"),
            ([(0.0, 1.0)] * 2, [0.5], "start"),
            ([(0, 1)], [math.nan], "start"),
        ):
            with self.assertRaisesRegex(PolishError, named):
                TrustRegionPolish(bounds, start)
        polish_object = TrustRegionPolish([(0.0, 1.0)] * 2, [0.5, 0.5])
        with self.assertRaisesRegex(RuntimeError, "not stopped"):
            polish_object.result()
        with self.assertRaisesRegex(PolishError, "residuals"):
            polish_object.tell(np.zeros((2, 3)))
        with self.assertRaisesRegex(PolishError, "reused"):
            polish_object.tell(np.zeros((1, 3)), reused=[True, False])
        polish_object.tell(np.full((1, 3), np.nan))
        self.assertTrue(polish_object.done)
        self.assertIsNone(polish_object.ask())
        with self.assertRaisesRegex(RuntimeError, "no batch"):
            polish_object.tell(np.zeros((1, 3)))

    def test_a_zero_width_dimension_is_held(self):
        problem = Valley(**VALLEYS["A"])
        start = problem.starts(1)[0]
        bounds = list(UNIT_BOX)
        bounds[12] = (start[12], start[12])
        result = run(start, problem.residuals, bounds)
        self.assertTrue(all(e.point[12] == start[12] for e in result.evaluations))
        self.assertEqual(result.stop.projected_gradient[12], 0.0)


class RandomRungs(TrustRegionPolish):
    """A known-bad variant that makes a random draw (an unseeded jitter of its rungs)."""

    def _ladder(self, delta):
        jitter = np.random.default_rng().uniform(0.9, 1.1)
        return tuple(rho * jitter for rho in super()._ladder(delta))


class TestTrrDeterminism(unittest.TestCase):
    def test_known_good_the_same_arguments_give_the_same_bytes(self):
        problem = Valley(**VALLEYS["A"])
        for start in problem.starts(3):
            with self.subTest(start=float(problem.score(start[None])[0])):
                first = run(start, problem.residuals, UNIT_BOX)
                second = run(start.copy(), problem.residuals, UNIT_BOX)
                self.assertEqual(result_bytes(first), result_bytes(second))

    def test_known_bad_a_random_draw_breaks_it(self):
        problem = Valley(**VALLEYS["A"])
        start = problem.starts(1)[0]
        first = drive(RandomRungs(UNIT_BOX, start), problem.residuals)
        second = drive(RandomRungs(UNIT_BOX, start), problem.residuals)
        self.assertNotEqual(result_bytes(first), result_bytes(second))


if __name__ == "__main__":
    unittest.main()
