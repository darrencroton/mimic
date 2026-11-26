"""The local polish (:mod:`mimic_bench.polish`) and the swarm's start rule against a synthetic
ridge problem, with no Mimic.

The polish controls: a linear least-squares problem solved in one accepted step (the answer worked
by :func:`numpy.linalg.lstsq`); a trial that raises the sum of squares rejected with ``mu``
raised; a non-finite residual never accepted; the box respected; a zero Jacobian column and a
frozen dimension giving bounded, finite steps where an unfloored, unbounded step would not; and the
batch numbering, each stop reason (the all-frozen iteration apart from the zero step) and the
determinism.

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
"""

import math
import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import mimic_bench.swarm as swarm_module  # noqa: E402
from mimic_bench.benchmark import (  # noqa: E402
    DEFAULT_SCORE_FRACTION,
    DEFAULT_SCORE_MARGIN,
    agreement,
    default_size,
)
from mimic_bench.polish import (  # noqa: E402
    DAMPING_FLOOR,
    MU_CAP,
    MU_FACTOR,
    MU_START,
    POLISH_ITERATIONS,
    POLISH_STEP,
    STEP_BOUND,
    STOP_REASONS,
    PolishError,
    damped_step,
    polish,
    sum_of_squares,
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


def linear(A: np.ndarray, x0: np.ndarray, e: np.ndarray):
    """The batch residual function ``r(x) = A (x - x0) + e``."""

    def residuals(X: np.ndarray) -> np.ndarray:
        return (np.atleast_2d(X) - x0) @ A.T + e

    return residuals


class Recorder:
    """A batch residual function that records each batch it is given."""

    def __init__(self, function):
        self.function = function
        self.batches = []

    def __call__(self, X):
        self.batches.append(np.array(X))
        return self.function(X)


class TestConstants(unittest.TestCase):
    def test_the_stated_values(self):
        self.assertEqual(
            (POLISH_ITERATIONS, POLISH_STEP, DAMPING_FLOOR, STEP_BOUND),
            (5, 0.02, 1e-6, 0.1),
        )
        self.assertEqual((MU_START, MU_FACTOR, MU_CAP), (1e-3, 10.0, 1e3))
        self.assertEqual(swarm_module.START_RULE_VERSION, 2)


class TestLinearStep(unittest.TestCase):
    """Known-good: the Levenberg-Marquardt step with ``mu = 0`` on a linear least-squares problem
    is the Gauss-Newton step, which reaches the least-squares solution in one accepted step; the
    forward differences of a linear residual are its matrix exactly, up to rounding."""

    def test_known_good_one_step_to_the_lstsq_solution(self):
        rng = np.random.default_rng(5)
        A = rng.normal(size=(7, 3))
        start = np.array([0.5, 0.5, 0.5])
        # b = A x_near + n, x_near within the step bound of the start and n a residual the
        # columns of A cannot fit, so the minimum's sum of squares is not zero.
        x_near = start + 0.03 * np.array([1.0, -2.0, 1.5])
        b = A @ x_near + (np.eye(7) - A @ np.linalg.pinv(A)) @ rng.normal(size=7)
        # The answer, independently: minimise |A x - b|^2 by numpy's least squares.
        solution, *_ = np.linalg.lstsq(A, b, rcond=None)
        residual_min = float(np.sum((A @ solution - b) ** 2))
        self.assertGreater(residual_min, 0.1)
        function = Recorder(lambda X: np.atleast_2d(X) @ A.T - b)
        result = polish(function, [(0.0, 1.0)] * 3, start, 1, mu=0.0)
        self.assertEqual(result.accepted, 1)
        self.assertEqual(result.iterations, 1)
        trial = result.evaluations[-1]
        self.assertEqual(trial.kind, "trial")
        np.testing.assert_allclose(trial.point, solution, rtol=0, atol=1e-10)
        self.assertAlmostEqual(result.best.score, residual_min, places=10)
        self.assertIs(result.best, trial)
        # Batches: the start (one point), three perturbations, the trial (one point).
        self.assertEqual([len(batch) for batch in function.batches], [1, 3, 1])
        self.assertEqual(result.batches, 3)
        np.testing.assert_array_equal(function.batches[0], [start])
        steps = function.batches[1] - start
        np.testing.assert_allclose(steps, POLISH_STEP * np.eye(3), rtol=0, atol=1e-15)

    def test_known_bad_the_default_damping_is_not_the_exact_step(self):
        """With the default ``mu`` (``1e-3``) the first step is damped, so it misses the solution
        by more than 1e-10 (a test that passed at any ``mu`` would not be testing the step)."""
        A = np.array([[2.0, 0.0], [0.0, 1.0], [1.0, 1.0]])
        x0 = np.array([0.55, 0.47])
        result = polish(linear(A, x0, np.zeros(3)), [(0, 1)] * 2, [0.5, 0.5], 1)
        self.assertEqual(result.accepted, 1)
        self.assertGreater(np.max(np.abs(np.array(result.evaluations[-1].point) - x0)), 1e-10)


class TestRejection(unittest.TestCase):
    def test_known_bad_a_trial_that_raises_the_sum_of_squares_is_rejected(self):
        """A residual function linear everywhere but at the trial points, where it is 10 in every
        residual (a sum of squares of 300, far above the start's): the trial is rejected, the best
        stays the start, ``mu`` rises from 1e-3 to 1e-2 and the iteration counts. The second
        iteration's trial is rejected too (mu 1e-1)."""
        A = np.array([[1.0, 0.0], [0.0, 1.0], [1.0, 1.0]])
        x0 = np.array([0.52, 0.46])
        base = linear(A, x0, np.zeros(3))

        def residuals(X):
            R = base(X)
            if len(calls) % 2 == 0 and len(calls) > 0:  # batches 3, 5, ...: the trials
                R = np.full_like(R, 10.0)
            calls.append(len(X))
            return R

        calls = []
        result = polish(residuals, [(0, 1)] * 2, [0.5, 0.5], 2)
        trials = [e for e in result.evaluations if e.kind == "trial"]
        self.assertEqual([t.score for t in trials], [300.0, 300.0])
        self.assertEqual(result.accepted, 0)
        self.assertEqual(result.iterations, 2)
        self.assertEqual(result.best.kind, "start")
        self.assertAlmostEqual(result.mu, MU_START * MU_FACTOR**2)
        self.assertEqual(result.stop, "iterations")

    def test_known_bad_a_non_finite_residual_is_never_accepted(self):
        """A trial with a NaN residual scores +inf and is rejected; a start with one skips the
        polish after its one batch, the reason recorded."""
        A = np.eye(2)
        base = linear(A, np.array([0.53, 0.47]), np.zeros(2))
        calls = []

        def residuals(X):
            calls.append(len(X))
            R = base(X)
            return np.full_like(R, np.nan) if len(calls) == 3 else R

        result = polish(residuals, [(0, 1)] * 2, [0.5, 0.5], 1)
        trial = result.evaluations[-1]
        self.assertEqual((trial.kind, trial.score), ("trial", math.inf))
        self.assertEqual(result.accepted, 0)
        self.assertEqual(result.best.kind, "start")
        nowhere = polish(lambda X: np.full((len(X), 2), np.nan), [(0, 1)] * 2, [0.5, 0.5], 3)
        self.assertEqual(
            (nowhere.stop, nowhere.iterations, nowhere.batches), ("start without a value", 0, 1)
        )
        self.assertIn(nowhere.stop, STOP_REASONS)
        self.assertEqual(nowhere.best.score, math.inf)
        infinite = polish(lambda X: np.full((len(X), 1), np.inf), [(0, 1)], [0.5], 3)
        self.assertEqual(infinite.stop, "start without a value")


class TestBox(unittest.TestCase):
    def test_known_good_every_point_stays_in_the_box(self):
        """A minimum outside the box (x* = (1.4, 0.3, 0.5) in the box [0, 1] x [0.2, 0.6] x
        [0.5, 0.5]): every evaluated point is inside, the third (zero-width) dimension is held,
        the first ends on its upper face, and a point on that face is perturbed downward (toward
        the interior)."""
        A = np.array([[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [1.0, 1.0, 0.0]])
        function = Recorder(linear(A, np.array([1.4, 0.3, 0.5]), np.zeros(3)))
        bounds = [(0.0, 1.0), (0.2, 0.6), (0.5, 0.5)]
        result = polish(function, bounds, [0.95, 0.4, 0.5], 5)
        everything = np.vstack(function.batches)
        low, high = np.array(bounds).T
        self.assertTrue(np.all(everything >= low) and np.all(everything <= high))
        np.testing.assert_array_equal(everything[:, 2], 0.5)
        self.assertEqual(result.best.point[0], 1.0)
        # Two free dimensions: two perturbed points per iteration (batches 2, 4, ...), the first
        # row the first dimension's; from a point on the upper face it steps down by 0.02.
        perturbations = function.batches[1::2]
        self.assertTrue(all(len(batch) == 2 for batch in perturbations))
        points = function.batches[0::2]
        downward = [
            p[0, 0] - x[0, 0] for p, x in zip(perturbations, points, strict=False) if x[0, 0] == 1.0
        ]
        self.assertTrue(downward)
        np.testing.assert_allclose(downward, -POLISH_STEP, rtol=1e-12)

    def test_known_bad_refused_arguments(self):
        good = {"bounds": [(0, 1)], "start": [0.5], "iterations": 1}
        cases = {
            "bounds": ([(1, 0)], [(0, math.inf)]),
            "start": ([0.5, 0.5], [math.nan]),
            "iterations": (-1, 1.5, True),
        }
        for name, values in cases.items():
            for value in values:
                with self.subTest(name=name, value=value):
                    with self.assertRaises(PolishError):
                        polish(lambda X: X, **{**good, name: value})
        for keyword, value in (("mu", -1.0), ("step", 0.0), ("step_bound", 0.0)):
            with self.subTest(keyword=keyword):
                with self.assertRaises(PolishError):
                    polish(lambda X: X, [(0, 1)], [0.5], 1, **{keyword: value})
        with self.assertRaisesRegex(PolishError, "shape"):
            polish(lambda X: np.zeros(len(X)), [(0, 1)], [0.5], 1)


class TestDampingAndFreezing(unittest.TestCase):
    """A dimension the residuals do not respond to (a zero Jacobian column) and one whose
    perturbed point has no value."""

    def test_known_good_a_zero_column_gives_a_bounded_step(self):
        """The second parameter is inert (its column zero): its step is 0, within the bound. The
        first takes the damped one-dimensional step: ``(a + mu a) delta = a x 0.05`` gives
        ``delta = 0.05 / (1 + mu)``, from 0.55 toward its least-squares value 0.6."""
        A = np.array([[1.0, 0.0], [2.0, 0.0]])
        result = polish(linear(A, np.array([0.6, 0.3]), np.zeros(2)), [(0, 1)] * 2, [0.55, 0.4], 1)
        trial = result.evaluations[-1]
        self.assertEqual(result.accepted, 1)
        self.assertEqual(trial.point[1], 0.4)
        self.assertAlmostEqual(trial.point[0], 0.55 + 0.05 / (1.0 + MU_START), places=12)

    def test_known_bad_unfloored_and_unbounded_steps(self):
        """The same Jacobian with a nearly inert column (1e-9) and a residual pulling it: with the
        floor and the bound disabled, the step in that dimension is about 1e8 widths, far beyond
        :data:`STEP_BOUND`; with them, it is within it. A zero column with the floor disabled
        makes the system singular: a step that is not finite (NaN)."""
        J = np.array([[1.0, 1e-9], [2.0, 0.0], [0.0, 1e-9]])
        r = np.array([0.1, 0.2, 0.3])
        width = np.ones(2)
        loose = damped_step(J, r, MU_START, width, damping_floor=0.0, step_bound=math.inf)
        self.assertGreater(abs(loose[1]), 1e6)
        held = damped_step(J, r, MU_START, width)
        self.assertTrue(np.all(np.isfinite(held)))
        self.assertLessEqual(np.max(np.abs(held)), STEP_BOUND)
        zero = np.array([[1.0, 0.0], [2.0, 0.0], [0.0, 0.0]])
        singular = damped_step(zero, r, MU_START, width, damping_floor=0.0, step_bound=math.inf)
        self.assertFalse(np.all(np.isfinite(singular)))
        self.assertEqual(damped_step(zero, r, MU_START, width)[1], 0.0)

    def test_known_bad_a_nan_perturbation_freezes_its_dimension(self):
        """The second parameter's perturbed point has a NaN residual: its column is zero, the
        dimension frozen in iteration 1 and recorded, and the trial moves the first parameter
        only, by a finite step."""
        A = np.array([[1.0, 0.5], [0.5, 1.0], [1.0, 1.0]])
        base = linear(A, np.array([0.56, 0.43]), np.zeros(3))
        start = np.array([0.5, 0.5])

        def residuals(X):
            R = base(X)
            R[(X[:, 1] != start[1]) & (X[:, 0] == start[0])] = np.nan
            return R

        result = polish(residuals, [(0, 1)] * 2, start, 1)
        self.assertEqual(result.frozen, ((1, (1,)),))
        trial = result.evaluations[-1]
        self.assertEqual(trial.kind, "trial")
        self.assertTrue(all(math.isfinite(v) for v in trial.point))
        self.assertEqual(trial.point[1], 0.5)
        self.assertNotEqual(trial.point[0], 0.5)


class TestStops(unittest.TestCase):
    def test_zero_iterations_evaluate_nothing(self):
        function = Recorder(lambda X: X)
        result = polish(function, [(0, 1)], [0.5], 0)
        self.assertEqual((result.batches, result.evaluations, result.stop), (0, (), "not run"))
        self.assertIsNone(result.best)
        self.assertEqual(function.batches, [])

    def test_tolerance_and_mu_cap(self):
        """A linear problem whose minimum's sum of squares is 0.03 stops on the tolerance after its
        second accepted step (the first takes nearly all the decrease); a residual that only rises
        stops at the mu cap after seven rejections (the sixth leaves mu at 1e-3 x 10^6 = 1e3, not
        above the cap; the seventh makes it 1e4)."""
        A = np.array([[1.0, 0.0], [0.0, 1.0], [1.0, 1.0]])
        e = 0.1 * np.array([1.0, 1.0, -1.0])  # orthogonal to A's columns: S at the minimum 0.03
        converged = polish(linear(A, np.array([0.55, 0.47]), e), [(0, 1)] * 2, [0.5, 0.5], 9)
        self.assertEqual((converged.stop, converged.accepted), ("tolerance", 2))
        calls = []

        def rising(X):
            calls.append(len(X))
            if len(calls) % 2 == 1 and len(calls) > 1:
                return np.full((len(X), 1), 10.0)
            return np.full((len(X), 1), 1.0) + 0.1 * (np.atleast_2d(X)[:, :1] - 0.5)

        capped = polish(rising, [(0, 1)], [0.5], 20)
        self.assertEqual((capped.stop, capped.iterations, capped.accepted), ("mu cap", 7, 0))
        self.assertGreater(capped.mu, MU_CAP)
        self.assertEqual(capped.batches, 1 + 2 * 7)

    def test_known_bad_every_perturbation_without_a_value_is_its_own_stop(self):
        """A perturbation batch whose every point has a NaN residual: every free dimension is
        frozen in iteration 1, recorded, and the polish stops with its own reason, never "zero
        step" (whose Jacobian was measured); no trial is evaluated (two batches), and the best is
        the start."""
        A = np.array([[1.0, 0.0], [0.0, 1.0], [1.0, 1.0]])
        base = linear(A, np.array([0.55, 0.47]), np.zeros(3))
        calls = []

        def residuals(X):
            calls.append(len(X))
            return np.full((len(X), 3), np.nan) if len(calls) == 2 else base(X)

        result = polish(residuals, [(0, 1)] * 2, [0.5, 0.5], 5)
        self.assertEqual(result.stop, "perturbations without a value")
        self.assertIn(result.stop, STOP_REASONS)
        self.assertEqual((result.iterations, result.accepted, result.batches), (1, 0, 2))
        self.assertEqual(result.frozen, ((1, (0, 1)),))
        self.assertEqual(result.best.kind, "start")
        self.assertEqual(calls, [1, 2])

    def test_known_good_a_zero_gradient_is_a_zero_step(self):
        """Residuals that do not depend on the point (every Jacobian column zero, nothing frozen):
        a zero gradient, so the step is zero and the polish stops as "zero step" after its
        perturbations, with no trial and nothing frozen."""
        result = polish(lambda X: np.ones((len(X), 2)), [(0, 1)] * 2, [0.5, 0.5], 5)
        self.assertEqual((result.stop, result.iterations, result.batches), ("zero step", 1, 2))
        self.assertEqual(result.frozen, ())

    def test_known_bad_a_singular_undamped_step_is_not_finite(self):
        """At ``mu = 0`` a zero Jacobian column beside a moving one makes the normal equations
        singular: the step is not finite, the polish stops as "step not finite" and no trial is
        evaluated."""
        A = np.array([[1.0, 0.0], [2.0, 0.0]])
        result = polish(
            linear(A, np.array([0.6, 0.3]), np.zeros(2)), [(0, 1)] * 2, [0.55, 0.4], 3, mu=0.0
        )
        self.assertEqual(
            (result.stop, result.iterations, result.batches), ("step not finite", 1, 2)
        )

    def test_the_same_arguments_give_the_same_evaluations(self):
        A = np.array([[1.0, 0.3], [0.2, 1.0], [1.0, 1.0]])
        function = linear(A, np.array([0.58, 0.41]), np.array([0.1, -0.1, 0.0]))
        a = polish(function, [(0, 1)] * 2, [0.5, 0.5], 5)
        b = polish(function, [(0, 1)] * 2, [0.5, 0.5], 5)
        self.assertEqual(a, b)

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
            refined = polish(self.residuals, [(0.0, 1.0)] * self.D, result.best.point)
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
    and the polish alone, from each of the old rule's three bests, reaches it within 1e-9 too: the
    minimum's score is ``|e|^2 = 21`` by construction, and the residuals are linear, so forward
    differences give their matrix up to rounding."""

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
                refined = polish(self.ridge.residuals, [(0.0, 1.0)] * Ridge.D, swarm.best.unit)
                self.assertAlmostEqual(refined.best.score, Ridge.MINIMUM, delta=1e-9)
                self.assertLessEqual(
                    len(refined.evaluations), 1 + POLISH_ITERATIONS * (Ridge.D + 1)
                )


if __name__ == "__main__":
    unittest.main()
