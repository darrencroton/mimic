"""The particle swarm (:mod:`mimic_bench.swarm`): convergence on known minima within the default
budget, no improvement claimed without moves, reflection at the bounds, and refused arguments.

The default budget in D dimensions is the benchmark's: ``ceil(10 + 2 sqrt(D))`` particles and 12
batches (the start batch and 11 moves). For D = 4 that is ceil(10 + 2 x 2) = 14 particles and 14 x
12 = 168 evaluations.
"""

import math
import os
import sys
import unittest
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import mimic_bench.swarm as swarm_module  # noqa: E402
from mimic_bench.benchmark import DEFAULT_GENERATIONS, default_size  # noqa: E402
from mimic_bench.swarm import (  # noqa: E402
    ACCELERATION,
    INERTIA,
    SwarmError,
    _reflect,
    minimise,
    start_velocities,
)

D = 4
SIZE = default_size(D)
MOVES = DEFAULT_GENERATIONS - 1
SEEDS = range(5)

SHIFT = np.array([0.3, 0.7, 0.45, 0.6])
"""The shifted sphere's minimum, inside the unit box: f(SHIFT) = 0."""


def sphere(X: np.ndarray) -> np.ndarray:
    """sum_i (x_i - SHIFT_i)^2, minimum 0 at SHIFT."""
    return np.sum((X - SHIFT) ** 2, axis=1)


def rosenbrock(U: np.ndarray) -> np.ndarray:
    """The Rosenbrock function on x = -2 + 4u (u in the unit box), sum_i 100 (x_{i+1} - x_i^2)^2 +
    (1 - x_i)^2, minimum 0 at x = (1, 1, 1, 1), that is u = 0.75 in every coordinate."""
    X = -2.0 + 4.0 * U
    return np.sum(100.0 * (X[:, 1:] - X[:, :-1] ** 2) ** 2 + (1.0 - X[:, :-1]) ** 2, axis=1)


def starts(seed: int, size: int = SIZE, dimension: int = D) -> np.ndarray:
    return np.random.default_rng(1000 + seed).random((size, dimension))


class TestConstants(unittest.TestCase):
    def test_the_constriction_coefficients(self):
        """Clerc and Kennedy's constriction: chi = 0.7298 and chi x 2.05 = 1.49618 (to five
        places), with phi = 4.1."""
        phi = 4.1
        chi = 2.0 / abs(2.0 - phi - math.sqrt(phi**2 - 4.0 * phi))
        self.assertAlmostEqual(INERTIA, chi, places=4)
        self.assertAlmostEqual(ACCELERATION, chi * 2.05, places=4)
        self.assertEqual(SIZE, 14)  # ceil(10 + 2 sqrt(4)) = 14
        self.assertEqual(default_size(13), 18)  # ceil(10 + 2 x 3.6056) = ceil(17.21) = 18


class TestConvergence(unittest.TestCase):
    """Known-good: the minimum within a stated tolerance in the default budget, for every seed."""

    def test_known_good_shifted_sphere(self):
        """The minimum is 0 at SHIFT; the tolerance is 0.02 in f (a distance of sqrt(0.02) =
        0.14 from SHIFT in a unit box), while the best of the random start batch is typically
        about 0.1 (14 uniform points, the nearest about 0.33 away). Each run makes 168
        evaluations."""
        for seed in SEEDS:
            with self.subTest(seed=seed):
                result = minimise(sphere, [(0.0, 1.0)] * D, SIZE, MOVES, starts(seed), seed)
                self.assertEqual(len(result.history), SIZE * DEFAULT_GENERATIONS)
                self.assertLess(result.best.score, 0.02)
                self.assertAlmostEqual(
                    result.best.score, float(sphere(np.array([result.best.point]))[0])
                )

    def test_known_good_rosenbrock_in_four_dimensions(self):
        """The minimum is 0 at u = 0.75 (x = 1); the tolerance is 10 in f, from a start batch
        whose best is typically about 150: 168 evaluations reach the curved valley but do not
        follow it to its end (a stated, measured tolerance; 50 seeds gave at most 8.6)."""
        for seed in SEEDS:
            with self.subTest(seed=seed):
                result = minimise(rosenbrock, [(0.0, 1.0)] * D, SIZE, MOVES, starts(seed), seed)
                first = min(entry.score for entry in result.history if entry.generation == 0)
                self.assertLess(result.best.score, 10.0)
                self.assertLess(result.best.score, first)

    def test_the_same_arguments_give_the_same_history(self):
        a = minimise(sphere, [(0.0, 1.0)] * D, SIZE, 3, starts(0), 7)
        b = minimise(sphere, [(0.0, 1.0)] * D, SIZE, 3, starts(0), 7)
        self.assertEqual(a.history, b.history)
        c = minimise(sphere, [(0.0, 1.0)] * D, SIZE, 3, starts(0), 8)
        self.assertNotEqual(a.history, c.history)


class TestNoMoves(unittest.TestCase):
    def test_known_bad_zero_generations_returns_the_best_start(self):
        """No move, no improvement claimed: the starts alone are evaluated and the best of them,
        exactly, is returned."""
        points = starts(3)
        result = minimise(sphere, [(0.0, 1.0)] * D, SIZE, 0, points, 0)
        self.assertEqual(len(result.history), SIZE)
        expected = int(np.argmin(sphere(points)))
        self.assertEqual(result.best.particle, expected)
        self.assertEqual(result.best.point, tuple(points[expected]))
        self.assertEqual(result.best.score, float(sphere(points)[expected]))

    def test_nan_scores_never_become_the_best(self):
        """A point without a value (NaN) is +inf; with every score NaN, the first point is
        returned with +inf."""
        result = minimise(lambda X: np.full(len(X), np.nan), [(0, 1)] * 2, 3, 2, starts(0, 3, 2), 0)
        self.assertEqual(result.best.score, math.inf)
        self.assertEqual((result.best.generation, result.best.particle), (0, 0))


class TestBounds(unittest.TestCase):
    def test_reflection_keeps_every_point_in_bounds(self):
        """A minimum outside the box (the objective pulls every particle to x = 2 in each
        dimension) drives the swarm into the upper bounds: every evaluated point stays inside the
        box, and the best lies at the bound, within 0.02 (5% of the narrower moving width, 0.4).
        The starts are distinct points of the box: the start rule moves a particle toward another's
        start, so coincident starts would not move, and its first moves are scaled to the starts'
        spread rather than the box, so the swarm nears the bound more slowly than a box-wide first
        move would (start draws from generators 0 to 9 gave at most 0.013 after 20 moves)."""
        low = np.array([0.2, 0.0, 0.4])
        high = np.array([0.6, 0.5, 0.4])  # the third dimension has zero width
        bounds = list(zip(low, high, strict=True))
        seen = []

        def pull(X):
            seen.append(X.copy())
            return np.sum((X - 2.0) ** 2, axis=1)

        points = np.random.default_rng(4).uniform(low, high, size=(6, 3))
        result = minimise(pull, bounds, 6, 20, points, 4)
        everything = np.vstack(seen)
        self.assertTrue(np.all(everything >= low) and np.all(everything <= high))
        np.testing.assert_allclose(result.best.point, high, rtol=0, atol=0.02)
        np.testing.assert_array_equal(everything[:, 2], 0.4)

    def test_known_good_one_reflection_step(self):
        """One step past each bound: x = 1.1 above high 1 reflects to 2 x 1 - 1.1 = 0.9, x = -0.2
        below low 0 to 2 x 0 + 0.2 = 0.2, each velocity component reversed; a point inside is left
        as it is (a plain clip would give 1.0 and 0.0 and keep the velocities)."""
        X = np.array([[1.1, -0.2, 0.5]])
        V = np.array([[0.3, -0.4, 0.1]])
        _reflect(X, V, np.zeros(3), np.ones(3))
        np.testing.assert_allclose(X, [[0.9, 0.2, 0.5]], rtol=0, atol=1e-15)
        np.testing.assert_array_equal(V, [[-0.3, 0.4, 0.1]])

    def test_starts_outside_the_box_are_clipped(self):
        result = minimise(sphere, [(0.0, 0.5)] * D, 2, 0, [[0.9] * D, [-1.0] * D], 0)
        self.assertEqual([entry.point for entry in result.history], [(0.5,) * D, (0.0,) * D])


def old_start_velocities(X, low, high, rng):
    """The start rule before (version 1), verbatim: half the distance to a point drawn uniformly in
    the box, within the clamp."""
    clamp = swarm_module.VELOCITY_CLAMP * (high - low)
    return np.clip((rng.uniform(low, high, size=X.shape) - X) / 2.0, -clamp, clamp)


class TestStartRule(unittest.TestCase):
    """The starting velocities: half the distance to another particle's start."""

    def test_known_good_each_velocity_points_at_another_start(self):
        """Every row of V is (X_j - X_i) / 2 for some j != i (worked here from the starts, row by
        row), and the same seed gives the same velocities; another seed other ones."""
        X = starts(0, 7, 3)
        low, high = np.zeros(3), np.ones(3)
        V = start_velocities(X, low, high, np.random.default_rng(11))
        for i in range(7):
            candidates = [j for j in range(7) if j != i and np.allclose(V[i], (X[j] - X[i]) / 2)]
            self.assertTrue(candidates, f"particle {i}'s velocity is toward no other start")
        again = start_velocities(X, low, high, np.random.default_rng(11))
        np.testing.assert_array_equal(V, again)
        other = start_velocities(X, low, high, np.random.default_rng(12))
        self.assertFalse(np.array_equal(V, other))

    def test_one_and_two_particles(self):
        """One particle: zero velocity. Two: each toward the other, and no draw is made (the
        generator's next value is the one a fresh generator gives first)."""
        low, high = np.zeros(2), np.ones(2)
        rng = np.random.default_rng(3)
        np.testing.assert_array_equal(start_velocities(np.array([[0.2, 0.7]]), low, high, rng), 0)
        X = np.array([[0.2, 0.7], [0.6, 0.3]])
        np.testing.assert_allclose(
            start_velocities(X, low, high, rng), [[0.2, -0.2], [-0.2, 0.2]], rtol=0, atol=1e-15
        )
        self.assertEqual(rng.random(), np.random.default_rng(3).random())

    def test_the_clamp(self):
        """Starts on opposite corners of a box of width 1 and 4: half their distance (0.5, 2) is
        the clamp (half the width) exactly; it is not exceeded."""
        low, high = np.zeros(2), np.array([1.0, 4.0])
        X = np.array([[0.0, 0.0], [1.0, 4.0]])
        V = start_velocities(X, low, high, np.random.default_rng(0))
        np.testing.assert_array_equal(np.abs(V), [[0.5, 2.0], [0.5, 2.0]])


class TestFirstMove(unittest.TestCase):
    """The first move after the start batch (generation 1 in :func:`minimise`'s numbering; the
    benchmark's set ``-g02``) from starts in a small ball inside the whole unit box.

    The bound, worked from the update: a start velocity component is at most half the largest
    difference of two starts, ``r`` (the ball's radius 0.05, so a diameter of 0.1); at generation
    1 every particle's own best is its start, so the cognitive term is zero, and the social term's
    ``|g - x|`` is at most the diameter ``2r``. So ``|x_1 - x_0|`` is at most ``w r + c 2r = 0.05
    x (0.7298 + 2 x 1.49618) = 0.1861`` in every component; no reflection is reached, since
    ``0.5 + 0.05 + 0.1861 < 1``."""

    RADIUS = 0.05
    BOUND = RADIUS * (INERTIA + 2.0 * ACCELERATION)

    def first_move(self, rule=None):
        rng = np.random.default_rng(21)
        size, dimension = default_size(13), 13
        direction = rng.normal(size=(size, dimension))
        direction /= np.linalg.norm(direction, axis=1, keepdims=True)
        radius = self.RADIUS * rng.random(size) ** (1.0 / dimension)
        points = 0.5 + direction * radius[:, None]
        batches = []

        def objective(X):
            batches.append(X.copy())
            return sphere_13(X)

        if rule is None:
            minimise(objective, [(0.0, 1.0)] * dimension, size, 1, points, 5)
        else:
            with mock.patch.object(swarm_module, "start_velocities", rule):
                minimise(objective, [(0.0, 1.0)] * dimension, size, 1, points, 5)
        self.assertTrue(np.all(np.linalg.norm(points - 0.5, axis=1) <= self.RADIUS))
        np.testing.assert_array_equal(batches[0], points)
        return np.max(np.abs(batches[1] - batches[0]))

    def test_known_good_the_first_move_stays_near_the_starts(self):
        self.assertAlmostEqual(self.BOUND, 0.186108, places=6)
        self.assertLessEqual(self.first_move(), self.BOUND)

    def test_known_bad_the_old_rule_throws_the_starts_out(self):
        self.assertGreater(self.first_move(old_start_velocities), self.BOUND)


def sphere_13(X: np.ndarray) -> np.ndarray:
    """A shifted sphere in 13 dimensions, its minimum 0.3 from the ball's centre in each."""
    return np.sum((X - 0.2) ** 2, axis=1)


class TestRefusals(unittest.TestCase):
    def test_known_bad_refused_arguments(self):
        good = {
            "bounds": [(0, 1)] * 2,
            "size": 2,
            "generations": 1,
            "starts": [[0.5, 0.5]] * 2,
            "seed": 0,
        }
        cases = {
            "bounds": ([(1, 0), (0, 1)], [(0, math.inf)] * 2, [], [[0, 1, 2]]),
            "size": (0, 1.5, True),
            "generations": (-1, 2.0),
            "starts": ([[0.5, 0.5]], [[0.5, math.nan]] * 2),
            "seed": (-1, "1"),
        }
        for name, values in cases.items():
            for value in values:
                with self.subTest(name=name, value=value):
                    with self.assertRaises(SwarmError):
                        minimise(sphere, **{**good, name: value})

    def test_known_bad_an_objective_with_the_wrong_number_of_scores(self):
        with self.assertRaisesRegex(SwarmError, "gave 1 scores for a batch of 2"):
            minimise(lambda X: [0.0], [(0, 1)], 2, 0, [[0.1], [0.2]], 0)


if __name__ == "__main__":
    unittest.main()
