"""One search (:mod:`mimic_bench.search`): a swarm through its ask/tell form, the polish start rule,
k polished starts and the search's best, with no store and no Mimic, on test-local smooth
objectives evaluated in memory (row by row, so a point's residuals never depend on its batch).

The controls:

* **Two basins** (:class:`TestTwoBasins`): a search whose lowest swarm points lie in a shallow
  basin finds the deep one with three starts one gate unit apart, and not with one start or with
  no distance between starts.
* **The start rule** (:class:`TestStartRule`): the greedy list, ties, a shortfall, the judged
  dimensions, a zero width without a floor and each floor clause alone, against hand-worked
  answers and a recorded table.
* **Seed streams** (:class:`TestSeedStreams`): the first three of the four streams are the three a
  search without polishes drew, and the per-start streams are distinct and prefix-stable.
* **The search** (:class:`TestSearch`): the swarm phase is :class:`mimic_bench.swarm.Swarm`'s,
  each polish is a standalone trust-region polish from its start, the best is the lowest of all
  the search's evaluations in canonical order (and other orders are not it), the same inputs give
  the same records, and a k = 3 search's polishes are the first three of a k = 4 search's.

**The two-basin problem** (13 unit coordinates ``u``; ``y = u_0``; ``a = 0.3``, ``b = 0.8``; ``c =
sqrt(3.8 / ((b - a) / 2)^4)``, ``e = sqrt(0.8) / (b - a)``) has 14 residuals (:func:`basins`)::

    c (y - a) (y - b)
    e (y - a)
    15 (u_1 - 0.5 - 2 (y - 0.5)^2)
    5 (u_d - 0.5)        for d = 2 .. 9
    0.05 (u_d - 0.5)     for d = 10 .. 12

Along the valley floor (``u_1 = 0.5 + 2 (y - 0.5)^2``, the rest 0.5), ``S`` is the sum of the
first two residuals' squares: 0 at ``y = a`` (the deep basin), with a shallow minimum of 0.789
near ``y = b`` and a barrier of about 4 between them. Its pool of swarm points
(``numpy.random.default_rng(21)``, in this order): four points on the floor at ``y = 0.78, 0.79,
0.80, 0.81`` with ``u_2 .. u_9`` perturbed by ``N(0, 0.01)`` (the lowest points, in the shallow
basin); eight at ``y`` uniform in [0.2, 0.42] perturbed by ``N(0, 0.12)`` (in the deep basin's
reach, higher); eight at ``y`` uniform in [0.6, 0.95] perturbed by ``N(0, 0.12)``. The draw for
``y`` precedes the point's eight perturbations. The first ten parameters are constrained, each
with a 68% width of 0.25; the last three are not.
"""

import dataclasses
import math
import os
import sys
import unittest
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import mimic_bench.search as search_module  # noqa: E402
from common import minimise  # noqa: E402
from mimic_bench import polish as polish_module  # noqa: E402
from mimic_bench.search import (  # noqa: E402
    DEFAULT_SEPARATION,
    GENERATION,
    POLISH,
    POLISH_START_RULE_VERSION,
    SWARM,
    UNIT_FLOOR,
    WIDTH_FLOOR,
    Search,
    SearchError,
    SearchEvaluation,
    canonical_key,
    canonical_order,
    choose_polish_starts,
    gate_distance,
    inert_seed,
    seed_streams,
    unit_distance,
)
from mimic_bench.swarm import START_RULE_VERSION  # noqa: E402

N = 13
A, B = 0.3, 0.8
C = math.sqrt(3.8 / ((B - A) / 2) ** 4)
E = math.sqrt(0.8) / (B - A)
WIDTHS = np.full(N, 0.25)
CONSTRAINED = np.array([True] * 10 + [False] * 3)
UNIT_BOX = [(0.0, 1.0)] * N


def basins(u: np.ndarray) -> np.ndarray:
    """The two-basin problem's 14 residuals at one point (see the module docstring)."""
    y = u[0]
    head = [C * (y - A) * (y - B), E * (y - A), 15.0 * (u[1] - 0.5 - 2.0 * (y - 0.5) ** 2)]
    middle = [5.0 * (u[d] - 0.5) for d in range(2, 10)]
    tail = [0.05 * (u[d] - 0.5) for d in range(10, N)]
    return np.array(head + middle + tail)


def two_basin_pool() -> np.ndarray:
    """The two-basin problem's pool of 20 swarm points (see the module docstring)."""
    rng = np.random.default_rng(21)

    def floor_point(y, spread):
        u = np.full(N, 0.5)
        u[0] = y
        u[1] = 0.5 + 2.0 * (y - 0.5) ** 2
        u[2:10] += rng.normal(0.0, spread, 8)
        return u

    pool = [floor_point(0.78 + 0.01 * j, 0.01) for j in range(4)]
    pool += [floor_point(rng.uniform(0.2, 0.42), 0.12) for _ in range(8)]
    pool += [floor_point(rng.uniform(0.6, 0.95), 0.12) for _ in range(8)]
    return np.array(pool)


def row_wise(residuals_of):
    """An evaluator of a batch, row by row: its scores (the residuals' sum of squares, NaN when a
    residual is not finite) and residuals."""

    def evaluate(points):
        R = np.array([residuals_of(point) for point in points], dtype=np.float64)
        scores = np.sum(R**2, axis=1)
        return np.where(np.all(np.isfinite(R), axis=1), scores, np.nan), R

    return evaluate


def run_search(evaluate, bounds, draws, widths, constrained, **settings):
    """A :class:`Search` run to the end by its ask/tell loop, each batch evaluated by
    ``evaluate(points) -> (scores, residuals)``."""
    search = Search(bounds, draws, widths, constrained, **settings)
    while batches := search.ask():
        told = [evaluate(batch.points.copy()) for batch in batches]
        search.tell([scores for scores, _ in told], [residuals for _, residuals in told])
    return search.result()


def two_basin_search(**settings):
    """A search of the two-basin problem whose swarm phase is its pool: 20 particles, the start
    batch only, so the swarm evaluates exactly the 20 pool points (``size`` distinct draws of 20).
    """
    return run_search(
        row_wise(basins),
        UNIT_BOX,
        two_basin_pool(),
        WIDTHS,
        CONSTRAINED,
        seed=4,
        size=20,
        generations=1,
        **settings,
    )


# A smaller smooth problem for the search's own behaviour: 4 unit coordinates, 5 residuals, a
# curved valley whose minimum S = 0 is at (0.3, 0.55, 0.5, 0.7).
SMALL_BOX = [(0.0, 1.0), (0.1, 0.9), (0.0, 1.0), (0.2, 0.8)]


def valley(u: np.ndarray) -> np.ndarray:
    """``r = (4 (u_0 - 0.3), 6 (u_1 - 0.55 - 3 (u_0 - 0.3)^2), 2 (u_2 - 0.5), 3 (u_3 - 0.7), (u_0 -
    0.3)(u_3 - 0.7))``."""
    return np.array(
        [
            4.0 * (u[0] - 0.3),
            6.0 * (u[1] - 0.55 - 3.0 * (u[0] - 0.3) ** 2),
            2.0 * (u[2] - 0.5),
            3.0 * (u[3] - 0.7),
            (u[0] - 0.3) * (u[3] - 0.7),
        ]
    )


SMALL_DRAWS = np.random.default_rng(5).uniform(0.05, 0.95, size=(40, 4))
SMALL_WIDTHS = np.array([0.1, 0.2, 0.3, 0.02])
SMALL_CONSTRAINED = np.array([True, True, False, True])


def small_search(k=3, seed=7, **settings):
    """A search of :func:`valley`: 6 particles, 3 batches, polishes capped at 4 iterations."""
    return run_search(
        row_wise(valley),
        SMALL_BOX,
        SMALL_DRAWS,
        SMALL_WIDTHS,
        SMALL_CONSTRAINED,
        seed=seed,
        size=6,
        generations=3,
        starts=k,
        max_iterations=4,
        **settings,
    )


def records(result):
    """A search's evaluations and polish results as plain values, for equality."""
    return (
        [dataclasses.astuple(e) for e in result.evaluations],
        [
            (
                [dataclasses.astuple(e) for e in p.evaluations],
                [dataclasses.astuple(i) for i in p.iterations],
                dataclasses.astuple(p.stop),
                p.runs,
                p.batches,
            )
            for p in result.polishes
        ],
    )


class TestTwoBasins(unittest.TestCase):
    """C5 at search level, at the declared thresholds: k = 3 at separation 1 gives a best of at
    most 0.05; k = 1, and k = 3 with no distance between starts, give at least 0.7. Measured:
    0.000, 0.789 and 0.789 (starts' y 0.79, 0.36, 0.37; 0.79; 0.79, 0.80, 0.78)."""

    def test_the_pool(self):
        """The pool's lowest four are the shallow basin's, at S 0.82 to 0.87, and the deep basin
        is S = 0 at y = a on the floor (worked: the first two residuals are 0 there, and the
        third is 0 to rounding, 0.5 + 2 (a - 0.5)^2 being stored and recomputed)."""
        pool = two_basin_pool()
        S = np.array([float(np.sum(basins(u) ** 2)) for u in pool])
        lowest = np.argsort(S, kind="stable")[:4]
        self.assertEqual(sorted(lowest.tolist()), [0, 1, 2, 3])
        self.assertTrue(np.all((S[lowest] > 0.8) & (S[lowest] < 0.9)))
        floor = np.full(N, 0.5)
        floor[0], floor[1] = A, 0.5 + 2.0 * (A - 0.5) ** 2
        self.assertLess(float(np.sum(basins(floor) ** 2)), 1e-28)

    def test_known_good_three_starts_one_gate_unit_apart(self):
        result = two_basin_search(starts=3)
        self.assertEqual(result.shortfall, 0)
        self.assertEqual(len(result.swarm.history), 20)
        self.assertLessEqual(result.best.score, 0.05)
        self.assertEqual(result.best.phase, POLISH)
        ys = [round(start.evaluation.point[0], 2) for start in result.starts]
        self.assertEqual(ys, [0.79, 0.36, 0.37])

    def test_known_bad_one_start(self):
        result = two_basin_search(starts=1)
        self.assertGreaterEqual(result.best.score, 0.7)

    def test_known_bad_no_distance_between_starts(self):
        """Separation 0 with the unit floor off (so no distance clause applies, the width floor
        then being moot): the three lowest points, all in the shallow basin."""
        result = two_basin_search(starts=3, separation=0.0, unit_floor=0.0)
        ys = [round(start.evaluation.point[0], 2) for start in result.starts]
        self.assertEqual(ys, [0.79, 0.8, 0.78])
        self.assertGreaterEqual(result.best.score, 0.7)


class TestStartRule(unittest.TestCase):
    """C6: the polish start rule (:func:`choose_polish_starts`)."""

    # Hand-worked list: D = 2, both constrained, widths (0.1, 0.2) (above the 0.05 floor), so a
    # gate unit is 0.1 in u_0 and 0.2 in u_1. Candidates in canonical order with their scores:
    POINTS = [
        (0.50, 0.50),  # 0: S 1, the lowest: taken
        (0.55, 0.50),  # 1: S 2, 0.05 / 0.1 = 0.5 unit from 0: refused
        (0.50, 0.75),  # 2: S 3, 0.25 / 0.2 = 1.25 from 0: taken
        (0.62, 0.62),  # 3: S 4, 1.2 from 0 (0.12 / 0.1) and 1.2 from 2 (0.12 / 0.1): taken
        (0.10, 0.10),  # 4: no value: never a candidate
        (0.52, 0.40),  # 5: S 3.5, 0.5 from 0 (0.1 / 0.2) though 1.75 from 2: refused
    ]
    SCORES = [1.0, 2.0, 3.0, 4.0, math.nan, 3.5]

    def choose(self, k, **settings):
        return choose_polish_starts(
            self.POINTS, self.SCORES, k, [0.1, 0.2], [True, True], **settings
        )

    def test_the_constants(self):
        self.assertEqual(POLISH_START_RULE_VERSION, 2)
        self.assertEqual(START_RULE_VERSION, 2)  # the particle start rule's, unchanged
        self.assertEqual((DEFAULT_SEPARATION, WIDTH_FLOOR, UNIT_FLOOR), (1.0, 0.05, 0.05))

    def test_known_good_the_distances_worked_by_hand(self):
        self.assertAlmostEqual(
            gate_distance((0.5, 0.5), (0.62, 0.62), [0.1, 0.2], [True, True]), 1.2
        )
        # u_0 not constrained: only u_1 is judged, 0.12 / 0.2 = 0.6
        self.assertAlmostEqual(
            gate_distance((0.5, 0.5), (0.62, 0.62), [0.1, 0.2], [False, True]), 0.6
        )
        # a width of 0.01 floored at 0.05: 0.12 / 0.05 = 2.4 (unfloored, 12)
        self.assertAlmostEqual(gate_distance((0.5,), (0.62,), [0.01], [True]), 2.4)
        self.assertAlmostEqual(gate_distance((0.5,), (0.62,), [0.01], [True], 0.0), 12.0)
        self.assertAlmostEqual(unit_distance((0.5, 0.5), (0.62, 0.9), [True, False]), 0.12)

    def test_a_zero_width_without_a_floor(self):
        """A judged width of 0 with no width floor: a zero difference over it counts 0, a
        positive one infinitely far, so two candidates that differ only in another judged
        dimension are judged by that one. Known-good: points (0.5, 0.1) and (0.5, 0.9), widths 0
        and 0.2, separation 0: distance 0.8 / 0.2 = 4, both taken. Known-bad: dividing 0 by 0
        gives NaN, every comparison false, and the second refused (a shortfall of 1)."""
        points, widths = [(0.5, 0.1), (0.5, 0.9)], [0.0, 0.2]
        self.assertEqual(gate_distance(*points, widths, [True, True], 0.0), 4.0)
        self.assertEqual(gate_distance((0.5,), (0.6,), [0.0], [True], 0.0), math.inf)
        self.assertEqual(gate_distance((0.5,), (0.5,), [0.0], [True], 0.0), 0.0)
        choice = choose_polish_starts(
            points,
            [1, 2],
            2,
            widths,
            [True, True],
            separation=0.0,
            width_floor=0.0,
            unit_floor=0.0,
        )
        self.assertEqual((choice.indices, choice.shortfall), ((0, 1), 0))

        def nan_distance(a, b, widths, constrained, width_floor):
            difference = np.abs(np.asarray(a) - np.asarray(b))
            with np.errstate(invalid="ignore"):
                return float(np.max(difference / np.maximum(widths, width_floor)))

        with mock.patch.object(search_module, "gate_distance", nan_distance):
            bad = choose_polish_starts(
                points,
                [1, 2],
                2,
                widths,
                [True, True],
                separation=0.0,
                width_floor=0.0,
                unit_floor=0.0,
            )
        self.assertEqual((bad.indices, bad.shortfall), ((0,), 1))

    def test_known_good_the_greedy_list(self):
        self.assertEqual(self.choose(3).indices, (0, 2, 3))
        self.assertEqual(self.choose(3).shortfall, 0)
        self.assertEqual(self.choose(2).indices, (0, 2))  # a prefix of k = 3's
        self.assertEqual(self.choose(1).indices, (0,))

    def test_known_bad_a_rule_that_checks_only_the_last_start(self):
        """Candidate 5 is within one unit of start 0 but not of start 2: checking only the last
        start taken accepts it, the rule (every start) refuses it."""
        widths = np.array([0.1, 0.2])

        def last_only(k):
            order = [
                i for i in np.argsort(self.SCORES, kind="stable") if np.isfinite(self.SCORES[i])
            ]
            taken = []
            for i in order:
                if len(taken) < k and (
                    not taken
                    or np.max(np.abs(np.subtract(self.POINTS[i], self.POINTS[taken[-1]])) / widths)
                    >= 1.0
                ):
                    taken.append(int(i))
            return tuple(taken)

        self.assertEqual(last_only(3), (0, 2, 5))
        self.assertEqual(self.choose(3).indices, (0, 2, 3))

    def test_known_good_a_shortfall_is_recorded_not_raised(self):
        self.assertEqual(self.choose(5).indices, (0, 2, 3))
        self.assertEqual(self.choose(5).shortfall, 2)
        none = choose_polish_starts(
            [(0.5, 0.5)] * 2, [math.inf, math.nan], 2, [0.1] * 2, [True, True]
        )
        self.assertEqual((none.indices, none.shortfall), ((), 2))

    def test_known_good_ties_go_to_the_earlier(self):
        """Points 1 and 3 tie at S 1, far apart (2 units): with k = 1 the earlier in canonical
        order, 1, is taken; the same points given in reverse order take the other (now earlier)."""
        points = [(0.1, 0.1), (0.4, 0.4), (0.9, 0.9), (0.8, 0.4)]
        scores = [3.0, 1.0, 2.0, 1.0]
        self.assertEqual(
            choose_polish_starts(points, scores, 1, [0.1, 0.1], [True, True]).indices, (1,)
        )
        reversed_choice = choose_polish_starts(
            points[::-1], scores[::-1], 1, [0.1, 0.1], [True, True]
        )
        self.assertEqual(reversed_choice.indices, (0,))  # the old point 3
        self.assertEqual(
            choose_polish_starts(points, scores, 2, [0.1, 0.1], [True, True]).indices, (1, 3)
        )

    def test_known_good_every_dimension_is_judged_when_none_is_constrained(self):
        """Two points differing by 0.3 in u_1 only: with only u_0 constrained they are 0 apart
        (refused); with none constrained both dimensions are judged, 0.3 / 0.1 = 3 units (taken)."""
        points, scores = [(0.5, 0.2), (0.5, 0.5)], [1.0, 2.0]
        only_u0 = choose_polish_starts(points, scores, 2, [0.1, 0.1], [True, False])
        self.assertEqual(only_u0.indices, (0,))
        none = choose_polish_starts(points, scores, 2, [0.1, 0.1], [False, False])
        self.assertEqual(none.indices, (0, 1))

    def test_each_floor_clause_alone(self):
        """The two-basin pool with the width of y (u_0) truncated to 0.01, k = 3. Recorded table
        (starts' y): neither floor 0.79, 0.80, 0.78 (near-duplicates, the known-bad); the width
        floor alone, the unit floor alone, and both: 0.79, 0.36, 0.24."""
        pool = two_basin_pool()
        S = [float(np.sum(basins(u) ** 2)) for u in pool]
        widths = np.r_[0.01, np.full(N - 1, 0.25)]
        table = {
            (0.0, 0.0): [0.79, 0.8, 0.78],
            (WIDTH_FLOOR, 0.0): [0.79, 0.36, 0.24],
            (0.0, UNIT_FLOOR): [0.79, 0.36, 0.24],
            (WIDTH_FLOOR, UNIT_FLOOR): [0.79, 0.36, 0.24],
        }
        for (width_floor, unit_floor), expected in table.items():
            with self.subTest(width_floor=width_floor, unit_floor=unit_floor):
                choice = choose_polish_starts(
                    pool,
                    S,
                    3,
                    widths,
                    CONSTRAINED,
                    width_floor=width_floor,
                    unit_floor=unit_floor,
                )
                self.assertEqual([round(float(pool[i][0]), 2) for i in choice.indices], expected)

    def test_known_bad_refused_arguments(self):
        good = {
            "points": self.POINTS,
            "scores": self.SCORES,
            "k": 1,
            "widths": [0.1, 0.2],
            "constrained": [True, True],
        }
        cases = {
            "points": ([], [[0.5, math.nan]], "x"),
            "scores": ([1.0], ["a"] * 6),
            "k": (0, 1.5, True),
            "widths": ([0.1], [0.1, -0.1], [0.1, math.inf]),
            "constrained": ([True], [1, 0]),
            "separation": (-1.0, math.nan, True),
            "width_floor": (-0.01,),
            "unit_floor": (math.inf,),
        }
        for name, values in cases.items():
            for value in values:
                with self.subTest(name=name, value=value):
                    with self.assertRaisesRegex(SearchError, name):
                        choose_polish_starts(**{**good, name: value})


def stable_streams(make, seed):
    """Whether ``make(seed, k)``'s per-start streams are distinct for k = 6, each prefix-stable
    (its first m of 99 state words are generate_state(m)), and k = 3's are k = 6's first three."""
    six = make(seed, 6)
    words = [stream.generate_state(99, dtype=np.uint32) for stream in six]
    if len({tuple(w) for w in words}) != 6:
        return False
    for stream, full in zip(six, words, strict=True):
        for m in (1, 3, 41, 81):
            if not np.array_equal(full[:m], stream.generate_state(m, dtype=np.uint32)):
                return False
    three = make(seed, 3)
    return all(
        np.array_equal(a.generate_state(81, dtype=np.uint32), b.generate_state(81, dtype=np.uint32))
        for a, b in zip(three, six[:3], strict=True)
    )


class TestSeedStreams(unittest.TestCase):
    """C10, at numpy 2.3.4 (the pinned version), for seeds 0, 4, 5, 6, 7, 123456789 and
    9999999999."""

    SEEDS = (0, 4, 5, 6, 7, 123456789, 9_999_999_999)

    def test_known_good_the_first_three_streams_are_a_three_stream_search_s(self):
        for seed in self.SEEDS:
            with self.subTest(seed=seed):
                three = np.random.SeedSequence(seed).spawn(3)
                four = np.random.SeedSequence(seed).spawn(4)
                streams = seed_streams(seed, 2)
                for old, new, ours in zip(
                    three, four[:3], (streams.starts, streams.swarm, streams.inert), strict=True
                ):
                    expected = old.generate_state(64, dtype=np.uint32)
                    np.testing.assert_array_equal(new.generate_state(64, dtype=np.uint32), expected)
                    np.testing.assert_array_equal(
                        ours.generate_state(64, dtype=np.uint32), expected
                    )

    def test_known_good_per_start_streams_are_distinct_and_prefix_stable(self):
        for seed in self.SEEDS:
            with self.subTest(seed=seed):
                self.assertTrue(stable_streams(lambda s, k: seed_streams(s, k).polish, seed))

    def test_known_bad_streams_without_a_per_start_spawn_or_from_a_reused_sequence(self):
        """Every start given the fourth stream itself is not distinct; spawning from one reused
        sequence (a SeedSequence spawns new children on each call) is not stable in k."""

        def shared(seed, k):
            return [np.random.SeedSequence(seed).spawn(4)[3]] * k

        reused = np.random.SeedSequence(4).spawn(4)[3]

        def respawned(seed, k):
            return reused.spawn(k)

        self.assertFalse(stable_streams(shared, 4))
        self.assertFalse(stable_streams(respawned, 4))

    def test_inert_seeds(self):
        """Batch b's seed is its stream's b-th state word however many are generated, so a
        search's generation seeds equal the first words of one ``generate_state`` call (as the
        benchmark draws them today); and polish start j's are its own stream's."""
        streams = seed_streams(6, 3)
        words = np.random.SeedSequence(6).spawn(3)[2].generate_state(12 + 11, dtype=np.uint32)
        self.assertEqual([inert_seed(streams.inert, b) for b in range(1, 13)], words[:12].tolist())
        start_two = np.random.SeedSequence(6).spawn(4)[3].spawn(3)[1]
        self.assertEqual(
            inert_seed(streams.polish[1], 5), int(start_two.generate_state(81, dtype=np.uint32)[4])
        )
        with self.assertRaisesRegex(SearchError, "batch.*found 0"):
            inert_seed(streams.inert, 0)
        with self.assertRaisesRegex(SearchError, "seed.*found -1"):
            seed_streams(-1, 3)


class TestSearch(unittest.TestCase):
    """The search as a whole, on :func:`valley`."""

    def test_known_good_the_swarm_phase_is_minimise_s(self):
        """The swarm's starts, seed and history, worked as a search without polishes drew them
        (``SeedSequence(seed).spawn(3)``: ``size`` draws by the first stream, the swarm seeded by
        the second's first word) and run by :func:`minimise`, with batch b its generation b - 1."""
        result = small_search()
        starts_stream, swarm_stream, _ = np.random.SeedSequence(7).spawn(3)
        chosen = np.random.default_rng(starts_stream).choice(40, size=6, replace=False)
        box = np.array(SMALL_BOX)
        particle_starts = np.clip(SMALL_DRAWS[chosen], box[:, 0], box[:, 1])
        seed = int(swarm_stream.generate_state(1, dtype=np.uint32)[0])

        def scores(X):
            return row_wise(valley)(X)[0]

        expected = minimise(scores, SMALL_BOX, 6, 2, particle_starts, seed)
        self.assertEqual(result.swarm.history, expected.history)
        swarm = [e for e in result.evaluations if e.phase == SWARM]
        self.assertEqual(
            [(e.batch - 1, e.row, e.point, e.score) for e in swarm],
            [(h.generation, h.particle, h.point, h.score) for h in expected.history],
        )
        self.assertTrue(all(e.role == GENERATION and e.generation == e.batch for e in swarm))

    def test_known_good_each_polish_is_a_standalone_polish_of_its_start(self):
        """Start j's evaluations equal :func:`mimic_bench.polish.run` from its point, told reused
        exactly for the swarm's points: nothing else reaches a polish."""
        result = small_search()
        swarm_points = {e.point for e in result.evaluations if e.phase == SWARM}
        self.assertEqual(len(result.polishes), 3)
        for start, polished in zip(result.starts, result.polishes, strict=True):
            with self.subTest(start=start.start):
                alone = polish_module.run(
                    start.evaluation.point,
                    lambda P: row_wise(valley)(P)[1],
                    SMALL_BOX,
                    max_iterations=4,
                    reused=lambda P: [tuple(float(v) for v in p) in swarm_points for p in P],
                )
                self.assertEqual(polished.evaluations, alone.evaluations)
                self.assertEqual(polished.stop, alone.stop)
                mine = [e for e in result.evaluations if e.start == start.start]
                self.assertEqual(
                    [(e.batch, e.iteration, e.role, e.point, e.reused) for e in mine],
                    [(p.batch, p.iteration, p.kind, p.point, p.reused) for p in alone.evaluations],
                )
                self.assertTrue(mine[0].reused and mine[0].role == "start")

    def test_known_good_the_starts_are_the_start_rule_s_on_the_swarm_phase(self):
        result = small_search()
        swarm = [e for e in result.evaluations if e.phase == SWARM]
        choice = choose_polish_starts(
            [e.point for e in swarm], [e.score for e in swarm], 3, SMALL_WIDTHS, SMALL_CONSTRAINED
        )
        self.assertEqual([s.evaluation for s in result.starts], [swarm[i] for i in choice.indices])
        self.assertEqual([s.start for s in result.starts], [1, 2, 3])

    def test_known_good_the_best_is_the_lowest_of_all_evaluations(self):
        """The best worked directly: the lowest score over every evaluation, the first in
        canonical order on a tie (a polish's re-read of its start ties the swarm point)."""
        result = small_search()
        lowest = min(e.score for e in result.evaluations)
        first = next(e for e in result.evaluations if e.score == lowest)
        self.assertEqual(result.best, first)
        expected_from = SWARM if first.phase == SWARM else f"start {first.start}"
        self.assertEqual(result.best_from, expected_from)
        self.assertLess(result.best.score, result.swarm.best.score)  # a polish improved it

    def test_known_good_a_tie_goes_to_the_swarm_point(self):
        """A draw at the exact minimum (S = 0): the swarm evaluates it at once, and start 1's
        re-read ties it at 0, so the best is the swarm point; taking the last on a tie (the
        known-bad) would give the polish's."""
        draws = np.array([[0.3, 0.55, 0.5, 0.7]] * 6)
        result = run_search(
            row_wise(valley),
            SMALL_BOX,
            draws,
            SMALL_WIDTHS,
            SMALL_CONSTRAINED,
            seed=1,
            size=2,
            generations=1,
            starts=2,
            max_iterations=2,
        )
        self.assertEqual(result.best.score, 0.0)
        self.assertEqual((result.best_from, result.best.batch, result.best.row), (SWARM, 1, 0))
        last = [e for e in result.evaluations if e.score == 0.0][-1]
        self.assertEqual(last.phase, POLISH)
        self.assertEqual(result.shortfall, 1)  # the two particles coincide

    def test_canonical_order(self):
        result = small_search()
        keys = [canonical_key(e) for e in result.evaluations]
        self.assertEqual(keys, sorted(keys))
        self.assertEqual(len(set(keys)), len(keys))
        phases = [e.phase for e in result.evaluations]
        swarm_count = phases.count(SWARM)
        self.assertEqual(phases[:swarm_count], [SWARM] * swarm_count)
        starts = [e.start for e in result.evaluations[swarm_count:]]
        self.assertEqual(starts, sorted(starts))
        shuffled = list(result.evaluations)
        np.random.default_rng(0).shuffle(shuffled)
        self.assertEqual(canonical_order(shuffled), result.evaluations)

    def test_known_bad_other_orders_are_not_canonical(self):
        """The canonical order is the swarm phase, then start by start, each by batch then row.
        Known-bad: a key that puts the polishes first, or one that orders a polish point by
        batch before start (as the steps interleave the starts), orders a search with two
        polished starts differently."""
        result = small_search()
        self.assertGreaterEqual(len(result.polishes), 2)

        def polish_first(e):
            return (0 if e.phase == POLISH else 1, e.start or 0, e.batch, e.row)

        def batch_major(e):
            return (e.phase == POLISH, e.batch, e.start or 0, e.row)

        for key in (polish_first, batch_major):
            with self.subTest(key=key.__name__):
                self.assertNotEqual(tuple(sorted(result.evaluations, key=key)), result.evaluations)

    def test_known_good_the_same_inputs_give_the_same_records(self):
        self.assertEqual(records(small_search()), records(small_search()))

    def test_known_bad_another_seed_gives_other_records(self):
        self.assertNotEqual(records(small_search(seed=7)), records(small_search(seed=8)))

    def test_known_good_k3_polishes_are_the_first_three_of_k4(self):
        three, four = small_search(k=3), small_search(k=4)
        self.assertEqual(len(four.starts), 4)
        self.assertEqual(four.starts[:3], three.starts)
        self.assertEqual(records(four)[1][:3], records(three)[1])
        polished = [dataclasses.astuple(e) for e in four.evaluations if e.phase == POLISH]
        first_three = [dataclasses.astuple(e) for e in three.evaluations if e.phase == POLISH]
        self.assertEqual([e for e in polished if e[2] <= 3], first_three)

    def test_the_steps(self):
        """A swarm step is one generation; a polish step is the next batch of every unstopped
        start, in start order, each with its stream's inert seed; told batches advance."""
        search = Search(
            SMALL_BOX,
            SMALL_DRAWS,
            SMALL_WIDTHS,
            SMALL_CONSTRAINED,
            seed=7,
            size=6,
            generations=3,
            starts=3,
            max_iterations=2,
        )
        streams = seed_streams(7, 3)
        evaluate = row_wise(valley)
        for generation in (1, 2, 3):
            (batch,) = search.ask()
            self.assertEqual((batch.phase, batch.role, batch.start), (SWARM, GENERATION, None))
            self.assertEqual(batch.batch, generation)
            self.assertEqual(batch.inert_seed, inert_seed(streams.inert, generation))
            scores, residuals = evaluate(batch.points)
            search.tell([scores], [residuals])
        steps = 0
        while batches := search.ask():
            steps += 1
            self.assertEqual([b.start for b in batches], sorted(b.start for b in batches))
            for b in batches:
                self.assertEqual(b.phase, POLISH)
                self.assertEqual(b.inert_seed, inert_seed(streams.polish[b.start - 1], b.batch))
            if steps == 1:
                self.assertEqual(
                    [(b.start, b.batch, b.role) for b in batches],
                    [(1, 1, "start"), (2, 1, "start"), (3, 1, "start")],
                )
            told = [evaluate(b.points) for b in batches]
            search.tell([s for s, _ in told], [r for _, r in told])
        self.assertTrue(search.done)
        result = search.result()
        self.assertEqual(steps, max(p.batches for p in result.polishes))
        driven = run_search(
            row_wise(valley),
            SMALL_BOX,
            SMALL_DRAWS,
            SMALL_WIDTHS,
            SMALL_CONSTRAINED,
            seed=7,
            size=6,
            generations=3,
            starts=3,
            max_iterations=2,
        )
        self.assertEqual(records(result), records(driven))

    def test_no_value_anywhere(self):
        """Every point without a value: no start qualifies, the shortfall is k, nothing is
        polished, and the best is the first swarm point at +inf; nothing is raised."""
        result = run_search(
            lambda P: (np.full(len(P), np.nan), np.full((len(P), 2), np.nan)),
            SMALL_BOX,
            SMALL_DRAWS,
            SMALL_WIDTHS,
            SMALL_CONSTRAINED,
            seed=3,
            size=4,
            generations=2,
        )
        self.assertEqual((result.starts, result.shortfall, result.polishes), ((), 3, ()))
        self.assertEqual(result.best.score, math.inf)
        self.assertEqual((result.best_from, result.best.batch, result.best.row), (SWARM, 1, 0))

    def test_a_box_with_a_zero_width_dimension(self):
        box = [(0.0, 1.0), (0.55, 0.55), (0.0, 1.0), (0.2, 0.8)]
        result = run_search(
            row_wise(valley),
            box,
            SMALL_DRAWS,
            SMALL_WIDTHS,
            SMALL_CONSTRAINED,
            seed=2,
            size=5,
            generations=2,
            starts=2,
            max_iterations=3,
        )
        self.assertTrue(all(e.point[1] == 0.55 for e in result.evaluations))
        self.assertLessEqual(result.best.score, result.swarm.best.score)

    def test_the_interface(self):
        search = Search(
            SMALL_BOX,
            SMALL_DRAWS,
            SMALL_WIDTHS,
            SMALL_CONSTRAINED,
            seed=1,
            size=3,
            generations=1,
            starts=1,
            max_iterations=1,
            max_runs=1,
        )
        (batch,) = search.ask()
        batch.points[:] = 0.0  # a copy
        self.assertFalse(np.all(search.ask()[0].points == 0.0))
        with self.assertRaisesRegex(RuntimeError, "not done"):
            search.result()
        scores, residuals = row_wise(valley)(search.ask()[0].points)
        for bad_scores, bad_residuals, named in (
            ([], [], "0 score lists"),
            ([scores[:2]], [residuals], "scores"),
            ([scores], [residuals[:, :2].T], "residuals"),
            ([scores], [residuals[0]], "residuals"),
            ([scores], [np.zeros((3, 0))], "residuals"),
            ([["a"] * 3], [residuals], "scores"),
            ([scores], [[["a"] * 5] * 3], "residuals"),
        ):
            with self.subTest(scores=bad_scores, residuals=bad_residuals):
                with self.assertRaisesRegex(SearchError, named):
                    search.tell(bad_scores, bad_residuals)
        search.tell([scores], [residuals])
        self.assertEqual(search.ask()[0].phase, POLISH)
        # another residual count than the swarm's batch
        with self.assertRaisesRegex(SearchError, "residuals"):
            search.tell([np.zeros(1)], [np.zeros((1, 4))])
        while batches := search.ask():
            told = [row_wise(valley)(b.points) for b in batches]
            search.tell([s for s, _ in told], [r for _, r in told])
        with self.assertRaisesRegex(RuntimeError, "search is done"):
            search.tell([scores], [residuals])
        result = search.result()
        self.assertEqual(result.polishes[0].stop.reason, "iterations cap")
        self.assertIsInstance(result.best, SearchEvaluation)

    def test_known_bad_refused_arguments(self):
        good = {
            "bounds": SMALL_BOX,
            "draws": SMALL_DRAWS,
            "widths": SMALL_WIDTHS,
            "constrained": SMALL_CONSTRAINED,
            "seed": 1,
            "size": 3,
            "generations": 1,
        }
        cases = {
            "bounds": ([(1.0, 0.0)] * 4, "x"),
            "draws": (SMALL_DRAWS[:, :3], [], [[math.nan] * 4]),
            "widths": (SMALL_WIDTHS[:3], [math.nan] * 4),
            "constrained": (SMALL_CONSTRAINED[:3], [1, 0, 1, 0]),
            "seed": (-1, 1.0, True),
            "size": (0,),
            "generations": (0,),
            "starts": (0, 2.5),
            "separation": (-0.5,),
            "width_floor": (math.nan,),
            "unit_floor": (-1,),
            "max_iterations": (0, polish_module.MAX_ITERATIONS_LIMIT + 1),
            "max_runs": (0, False),
        }
        for name, values in cases.items():
            for value in values:
                with self.subTest(name=name, value=value):
                    with self.assertRaisesRegex(SearchError, name):
                        Search(**{**good, name: value})
        # a box of three dimensions: the draws' four coordinates are what no longer fit it
        with self.assertRaisesRegex(SearchError, "draws.*3 coordinates"):
            Search(**{**good, "bounds": [(0.0, 1.0)] * 3})


if __name__ == "__main__":
    unittest.main()
