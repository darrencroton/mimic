"""Sensitivity of a saved emulator: Sobol indices, main effects, classification, posterior spread,
and the ``sensitivity`` command.

Known-good control: the Ishigami function (a = 7, b = 0.1) of three inputs on [-pi, pi], plus a
fourth, unused input, wrapped as an emulator with zero variance (:class:`FunctionEmulator`):

    f(x) = sin x1 + a sin^2 x2 + b x3^4 sin x1

Its variance and partial variances are known in closed form:

    V   = a^2/8 + b pi^4/5 + b^2 pi^8/18 + 1/2           = 13.844588
    V1  = (1 + b pi^4/5)^2 / 2                           = 4.345888
    V2  = a^2/8                                          = 6.125
    V13 = b^2 pi^8 (1/18 - 1/50)                         = 3.373700
    S1 = V1/V = 0.313905, S2 = V2/V = 0.442411, S3 = 0
    ST1 = (V1 + V13)/V = 0.557589, ST2 = 0.442411, ST3 = V13/V = 0.243684, S4 = ST4 = 0

The tolerance is worked out from the declared n (:data:`ISHIGAMI_N` = 2^16): four Monte Carlo
standard errors of the Saltelli estimator, ``4 sd(term) / (V sqrt(n))``, with ``sd(term)`` the
standard deviation of each estimator's summand (``f_B (f_AB - f_A)`` for S, ``(f_A - f_AB)^2 / 2``
for ST) measured on 2^16 independent uniform points (:func:`ishigami_tolerances`; at most about
1.07 V and 1.50 V, so the tolerances are at most 0.017 and 0.024). The scrambled Sobol design
converges faster than Monte Carlo, so this bound is conservative. The unused input's indices are
exactly zero (its AB matrix gives the same values as A), so it is reported inert.

Known-bad controls:

* a column driven only by the interaction (x1 - 1/2)(x2 - 1/2) (S1 = S2 = 0, ST1 = ST2 = 1): both
  inputs are reported as acting only together, not as single movers;
* independent per-point draws (each point's latent variance alone, the posterior correlation
  ignored) on an under-trained emulator of a smooth function understate the indices' spread: the
  mean spread over every index of the joint draws is at least twice the independent draws'
  (:class:`TestPosteriorSpread`, measured on a linear function with noise sd 0.05 fitted on 16
  points: the 16-point setting held the factor-2 margin, so the under-training was not
  strengthened).

The command is shown on test_training's fixture repository and spec (inputs u_Alpha, u_Gamma,
u_SubSteps in [10, 50], u_Inert) with an emulator fitted to analytic functions of u_Alpha,
u_Gamma and u_SubSteps (:func:`common.save_fixture_emulator`): the unused input u_Inert is
reported inert.
"""

import contextlib
import hashlib
import io
import json
import math
import os
import re
import sys
import unittest
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np
import yaml
from scipy.stats import qmc, sobol_indices, uniform

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import mimic_bench.cli as cli  # noqa: E402
import mimic_bench.region as region_module  # noqa: E402
import mimic_bench.sensitivity as sensitivity  # noqa: E402
from common import assert_approx, save_fixture_emulator  # noqa: E402
from fixtures import (  # noqa: E402
    FRACTION_FILE,
    HandStoreCase,
    analytic_spec_raw,
    write_gate_record,
)
from mimic_bench.calibration_spec import load_calibration_spec  # noqa: E402
from mimic_bench.component_contracts import TargetColumn  # noqa: E402
from mimic_bench.multi_emulator import (  # noqa: E402
    EMULATORS,
    FitSettings,
    Prediction,
    fit_emulator,
)
from mimic_bench.sensitivity import (  # noqa: E402
    FALLING,
    FLAT,
    INERT,
    MOVES,
    NON_MONOTONIC,
    RISING,
    SensitivityError,
    SensitivitySettings,
    analyse_sensitivity,
    capped_base,
    curve_direction,
    posterior_draws,
    saltelli_design,
    saltelli_indices,
)
from mimic_bench.store_files import LOCK_NAME  # noqa: E402
from mimic_bench.training import TrainingData  # noqa: E402

A, B = 7.0, 0.1
"""The Ishigami constants."""

V_TOTAL = A**2 / 8 + B * math.pi**4 / 5 + B**2 * math.pi**8 / 18 + 0.5
V1 = 0.5 * (1 + B * math.pi**4 / 5) ** 2
V2 = A**2 / 8
V13 = B**2 * math.pi**8 * (1 / 18 - 1 / 50)
ISHIGAMI_FIRST = (V1 / V_TOTAL, V2 / V_TOTAL, 0.0, 0.0)
ISHIGAMI_TOTAL = ((V1 + V13) / V_TOTAL, V2 / V_TOTAL, V13 / V_TOTAL, 0.0)
"""The closed forms of the module docstring, inputs x1 to x4."""

ISHIGAMI_N = 2**16
"""The known-good control's declared base sample."""


def ishigami(U: np.ndarray) -> np.ndarray:
    """The Ishigami function of the first three unit-cube columns mapped to [-pi, pi]."""
    x = -math.pi + 2 * math.pi * np.asarray(U)[:, :3]
    return np.sin(x[:, 0]) + A * np.sin(x[:, 1]) ** 2 + B * x[:, 2] ** 4 * np.sin(x[:, 0])


def ishigami_tolerances(n: int) -> tuple[np.ndarray, np.ndarray]:
    """Four Monte Carlo standard errors of each first-order and total index estimate at base
    sample ``n``: ``4 sd(summand) / (V sqrt(n))``, the summands' sd measured on 2^16 independent
    uniform points (seed 0), the variance being the closed-form V."""
    rng = np.random.default_rng(0)
    size = 2**16
    A_, B_ = rng.random((size, 4)), rng.random((size, 4))
    f_A, f_B = ishigami(A_), ishigami(B_)
    first, total = [], []
    for i in range(4):
        AB = A_.copy()
        AB[:, i] = B_[:, i]
        f_AB = ishigami(AB)
        first.append(np.std(f_B * (f_AB - f_A)))
        total.append(np.std(0.5 * (f_A - f_AB) ** 2))
    scale = 4 / (V_TOTAL * math.sqrt(n))
    return np.array(first) * scale, np.array(total) * scale


class FunctionEmulator:
    """An emulator of analytic functions of its unit-cube inputs, with a constant latent sd.

    ``columns`` maps ``(statistic, label)`` to ``(function of the full inputs array, sd)``. Its
    latent covariance is ``sd^2`` times the identity and its prior latent variance ``sd^2`` (an
    sd of 0 is an exact emulator: zero variance, draws equal to the mean).
    """

    def __init__(self, inputs, columns):
        self.inputs = tuple(inputs)
        self.columns = dict(columns)
        self.supported = tuple(self.columns)

    def full_inputs(self, points, conditioned=None):
        conditioned = dict(conditioned or {})
        points = np.asarray(points, dtype=float)
        full = np.empty((points.shape[0], len(self.inputs)))
        free = 0
        for index, name in enumerate(self.inputs):
            if name in conditioned:
                full[:, index] = conditioned[name]
            else:
                full[:, index] = points[:, free]
                free += 1
        return full

    def predict(self, points, conditioned=None, columns=None):
        names = list(self.supported if columns is None else columns)
        full = self.full_inputs(points, conditioned)
        mean = np.column_stack([self.columns[name][0](full) for name in names])
        var = np.column_stack(
            [np.full(full.shape[0], self.columns[name][1] ** 2) for name in names]
        )
        return Prediction(tuple(names), mean, var, np.zeros(len(names)))

    def latent_covariance(self, points, column, conditioned=None):
        return self.columns[tuple(column)][1] ** 2 * np.eye(np.asarray(points).shape[0])

    def model(self, column):
        sd = self.columns[tuple(column)][1]
        return SimpleNamespace(
            y_sd=1.0, signal=SimpleNamespace(diag=lambda X: np.full(len(X), sd**2))
        )


class TestDesign(unittest.TestCase):
    """The Saltelli design, the capped design's arithmetic and the estimator."""

    def test_known_good_capped_base(self):
        """The largest power of two with base (d + 2) <= 2048: d = 14 gives 2048 / 16 = 128
        exactly (2048 points); d = 3: 2048 / 5 = 409.6, so 256 (1280 points); d = 4: 341.3, so 256
        (1536 points); d = 2046: 1 (2048 points)."""
        self.assertEqual(capped_base(14), 128)
        self.assertEqual(128 * (14 + 2), 2048)
        self.assertEqual(capped_base(3), 256)
        self.assertEqual(capped_base(4), 256)
        self.assertEqual(capped_base(2046), 1)
        self.assertEqual(capped_base(6, cap=64), 8)

    def test_known_bad_capped_base_without_room(self):
        for dimensions in (0, 2047):
            with self.subTest(dimensions=dimensions), self.assertRaisesRegex(
                SensitivityError, rf"\b{dimensions}\b"
            ):
                capped_base(dimensions)

    def test_the_design_is_A_B_then_each_AB(self):
        design = saltelli_design(3, 8, np.random.default_rng(1))
        self.assertEqual(design.shape, (8 * 5, 3))
        A_, B_ = design[:8], design[8:16]
        for i in range(3):
            page = design[16 + 8 * i : 24 + 8 * i]
            expected = A_.copy()
            expected[:, i] = B_[:, i]
            np.testing.assert_array_equal(page, expected)

    def test_known_good_the_estimator_equals_scipys_own_sampling(self):
        """The design and the dict form of ``scipy.stats.sobol_indices`` give scipy's own
        callable-path indices for the same seeded generator (Ishigami, n = 1024)."""
        first, total = saltelli_indices(
            ishigami(saltelli_design(4, 1024, np.random.default_rng(5)))[None, :], 1024, 4
        )
        reference = sobol_indices(
            func=lambda x: ishigami(x.T),
            n=1024,
            dists=[uniform(0, 1)] * 4,
            rng=np.random.default_rng(5),
        )
        assert_approx(first[0], reference.first_order, rel_tol=1e-9, abs_tol=1e-12)
        assert_approx(total[0], reference.total_order, rel_tol=1e-9, abs_tol=1e-12)

    def test_known_bad_settings_refused(self):
        for changes in (
            {"n": 1000},
            {"n": 0},
            {"draws": 1},
            {"effect_sample": 100},
            {"seed": 2**32},
            {"seed": -1},
            {"grid": 1},
            {"jitter": -1.0},
        ):
            [(name, value)] = changes.items()
            with self.subTest(changes=changes), self.assertRaisesRegex(
                SensitivityError, f"{name}.*{re.escape(str(value))}"
            ):
                SensitivitySettings(**changes)

    def test_the_settings_identity_covers_every_setting(self):
        base = SensitivitySettings(substeps=10)
        self.assertEqual(base.identity(), SensitivitySettings(substeps=10).identity())
        for changes in ({"substeps": 11}, {"n": 2048}, {"draws": 99}, {"seed": 1}, {"grid": 11}):
            with self.subTest(changes=changes):
                self.assertNotEqual(
                    base.identity(), SensitivitySettings(**{"substeps": 10, **changes}).identity()
                )


class TestIshigami(unittest.TestCase):
    """The known-good control: indices within the tolerance worked out from n, the unused input
    inert, the main effect of x2 exact."""

    @classmethod
    def setUpClass(cls):
        cls.emulator = FunctionEmulator(("x1", "x2", "x3", "x4"), {("ish", "f"): (ishigami, 0.0)})
        cls.settings = SensitivitySettings(n=ISHIGAMI_N, draws=4)
        cls.result = analyse_sensitivity(cls.emulator, {}, cls.settings)
        cls.column = cls.result.columns[0]
        cls.first_tol, cls.total_tol = ishigami_tolerances(ISHIGAMI_N)

    def test_known_good_tolerances_are_small_enough_to_classify(self):
        """4 sd/(V sqrt(2^16)) is below 0.025 for every index: smaller than the 0.05 thresholds."""
        self.assertLess(float(np.max(self.first_tol)), 0.025)
        self.assertLess(float(np.max(self.total_tol)), 0.025)

    def test_known_good_indices_match_the_closed_forms(self):
        for i, entry in enumerate(self.column.inputs):
            with self.subTest(input=entry.input):
                assert_approx(entry.first, ISHIGAMI_FIRST[i], abs_tol=self.first_tol[i])
                assert_approx(entry.total, ISHIGAMI_TOTAL[i], abs_tol=self.total_tol[i])

    def test_known_good_the_unused_input_is_inert(self):
        x4 = self.column.input("x4")
        self.assertEqual((x4.first, x4.total), (0.0, 0.0))
        self.assertEqual(self.result.inert, ("x4",))
        self.assertEqual((x4.direction, x4.range, x4.moves), (FLAT, 0.0, False))

    def test_known_good_classification(self):
        """x1 and x2 move it alone; x3 (S3 = 0, ST3 = 0.24) acts only together."""
        roles = {entry.input: entry.role for entry in self.column.inputs}
        self.assertEqual(
            roles, {"x1": "moves it", "x2": "moves it", "x3": "acts only together", "x4": ""}
        )

    def test_known_good_main_effect_of_x2(self):
        """Along x2 the other terms are the same sample average at every grid value, so the curve
        is a sin^2(x2) plus a constant: on the 21-point grid, sin^2 is 1 at u = 0.25 and 0.75 and
        0 at u = 0, 0.5 and 1, so its range is a = 7, and it is non-monotonic (zero sd)."""
        x2 = self.column.input("x2")
        grid = np.linspace(0.0, 1.0, 21)
        expected = A * np.sin(-math.pi + 2 * math.pi * grid) ** 2
        assert_approx(np.array(x2.curve) - x2.curve[0], expected - expected[0], abs_tol=1e-9)
        assert_approx(x2.range, A, abs_tol=1e-9)
        self.assertEqual((x2.direction, x2.median_sd), (NON_MONOTONIC, 0.0))

    def test_known_good_zero_variance_gives_no_spread(self):
        self.assertEqual(self.result.draw_base, 256)
        self.assertEqual(self.result.draw_points, 256 * 6)
        for entry in self.column.inputs:
            self.assertEqual((entry.first_draws.sd, entry.total_draws.sd), (0.0, 0.0))

    def test_known_bad_an_input_inert_in_one_column_but_not_another_is_not_inert(self):
        emulator = FunctionEmulator(
            ("x1", "x2", "x3", "x4"),
            {("ish", "f"): (ishigami, 0.0), ("lin", "g"): (lambda U: U[:, 3], 0.0)},
        )
        result = analyse_sensitivity(emulator, {}, SensitivitySettings(n=1024, draws=2))
        self.assertEqual(result.inert, ())
        self.assertLess(result.columns[0].input("x4").total, INERT)
        self.assertGreater(result.columns[1].input("x4").total, 0.99)


class TestInteraction(unittest.TestCase):
    """The known-bad control: a column driven only by an interaction."""

    def test_known_bad_interaction_inputs_act_only_together(self):
        """(x1 - 1/2)(x2 - 1/2) has E[f | x1] = E[f | x2] = 0, so S1 = S2 = 0 and ST1 = ST2 = 1:
        a first-order reading would call both inert; both are reported as acting only together,
        neither as a single mover, and x3 (unused) is inert."""
        emulator = FunctionEmulator(
            ("x1", "x2", "x3"), {("int", "f"): (lambda U: (U[:, 0] - 0.5) * (U[:, 1] - 0.5), 0.0)}
        )
        result = analyse_sensitivity(emulator, {}, SensitivitySettings(n=4096, draws=2))
        column = result.columns[0]
        for name in ("x1", "x2"):
            entry = column.input(name)
            with self.subTest(input=name):
                self.assertLess(abs(entry.first), 0.01)
                assert_approx(entry.total, 1.0, abs_tol=0.02)
                self.assertTrue(entry.moves)
                self.assertTrue(entry.acts_only_together)
                self.assertEqual(entry.role, "acts only together")
                self.assertLess(entry.first, MOVES)
        self.assertEqual(result.inert, ("x3",))


def below(value: float) -> float:
    """The largest double below ``value``."""
    return float(np.nextafter(value, -math.inf))


def above(value: float) -> float:
    """The smallest double above ``value``."""
    return float(np.nextafter(value, math.inf))


class TestClassificationThresholds(unittest.TestCase):
    """The classification's three rules at their boundaries, with the module's own constants
    (:data:`MOVES` 0.05, ``TOGETHER`` 0.05, :data:`INERT` 0.01): moves when the total index is at
    least MOVES; acts only together when total minus first-order is at least TOGETHER and the
    first-order is below MOVES; inert when the total is below INERT in every supported column.

    The rules are inline in :func:`analyse_sensitivity`, so it is driven whole, on an exact
    emulator of two supported columns (c0 and c1, the inert rule's "every supported column"), with
    :func:`sensitivity.saltelli_indices` replaced: its first call (the main design's indices, one
    row per column) returns the chosen first-order and total indices, every later call (one per
    column, the posterior draws', two draws each) first-order 0.25 and total 0.75 per draw, so
    each input's draws' means show the draws were not given the chosen values. Every difference
    total - first-order the rules take is exact in binary floating point: a first-order index of
    0 (the difference is the total), or dyadic values (checked here with :class:`Fraction`)."""

    def classified(self, first, total):
        """The result for ``first`` and ``total`` (rows c0, c1; one column per input)."""
        first, total = np.array(first, dtype=float), np.array(total, dtype=float)
        d = first.shape[1]
        columns = {("s", "c0"): (lambda U: U[:, 0], 0.0), ("s", "c1"): (lambda U: U[:, 0], 0.0)}
        emulator = FunctionEmulator(tuple(f"x{i}" for i in range(d)), columns)
        calls = []

        def indices(values, n, dimensions):
            calls.append(np.shape(values))
            if len(calls) == 1:
                return first.copy(), total.copy()
            return np.full((2, dimensions), 0.25), np.full((2, dimensions), 0.75)

        settings = SensitivitySettings(n=8, draws=2, grid=2, effect_sample=8)
        with mock.patch.object(sensitivity, "saltelli_indices", side_effect=indices):
            result = analyse_sensitivity(emulator, {}, settings)
        self.assertEqual(len(calls), 3)  # the main design's, then each column's draws
        for column, row in zip(result.columns, range(2), strict=True):
            for i, entry in enumerate(column.inputs):
                self.assertEqual((entry.first, entry.total), (first[row, i], total[row, i]))
                self.assertEqual((entry.first_draws.mean, entry.total_draws.mean), (0.25, 0.75))
        return result

    def flags(self, first, total, flag):
        """``flag`` of every input in column c0."""
        result = self.classified([first, first], [total, total])
        return [getattr(entry, flag) for entry in result.columns[0].inputs]

    def assertExact(self, first, total):
        self.assertEqual(Fraction(total) - Fraction(first), Fraction(total - first))

    def test_known_good_moves_on_and_above_its_boundary(self):
        """total = MOVES (on it) and the next double above: both move."""
        self.assertEqual(MOVES, 0.05)
        self.assertEqual(self.flags([0.0, 0.0], [MOVES, above(MOVES)], "moves"), [True, True])

    def test_known_bad_moves_below_its_boundary(self):
        """total = the double just below MOVES: it does not move."""
        self.assertEqual(self.flags([0.0], [below(MOVES)], "moves"), [False])

    def test_known_good_together_difference_on_and_above_its_boundary(self):
        """first-order 0, so total - first-order = total exactly: total = TOGETHER (on it) and the
        next double above both act only together (first-order 0 < MOVES)."""
        self.assertEqual(sensitivity.TOGETHER, 0.05)
        totals = [sensitivity.TOGETHER, above(sensitivity.TOGETHER)]
        for total in totals:
            self.assertExact(0.0, total)
        flags = self.flags([0.0, 0.0], totals, "acts_only_together")
        self.assertEqual(flags, [True, True])

    def test_known_bad_together_difference_below_its_boundary(self):
        """first-order 0, total the double just below TOGETHER: it does not act only together."""
        total = below(sensitivity.TOGETHER)
        self.assertExact(0.0, total)
        self.assertEqual(self.flags([0.0], [total], "acts_only_together"), [False])

    def test_known_good_together_first_order_below_moves(self):
        """first-order 3/64 = 0.046875 < 0.05 with total 7/64 = 0.109375 (difference 4/64 =
        0.0625 >= 0.05, exact); and first-order the double just below MOVES with total 2 MOVES
        (the double below MOVES is MOVES - 2^-57 and 2 MOVES is MOVES doubled exactly, so the
        difference is MOVES + 2^-57, itself a double: the spacing of doubles in [2^-5, 2^-4) is
        2^-57): both act only together."""
        firsts, totals = [3 / 64, below(MOVES)], [7 / 64, 2 * MOVES]
        for first, total in zip(firsts, totals, strict=True):
            self.assertExact(first, total)
            self.assertGreaterEqual(total - first, sensitivity.TOGETHER)
        self.assertEqual(Fraction(7 / 64) - Fraction(3 / 64), Fraction(1, 16))
        self.assertEqual(self.flags(firsts, totals, "acts_only_together"), [True, True])

    def test_known_bad_together_first_order_on_moves(self):
        """first-order MOVES (on the strict boundary) with total 2 MOVES: the difference is MOVES
        exactly, at least TOGETHER, but the first-order is not below MOVES, so it does not act
        only together (it moves)."""
        self.assertExact(MOVES, 2 * MOVES)
        self.assertEqual(2 * MOVES - MOVES, sensitivity.TOGETHER)
        result = self.classified([[MOVES], [MOVES]], [[2 * MOVES], [2 * MOVES]])
        entry = result.columns[0].inputs[0]
        self.assertEqual((entry.acts_only_together, entry.moves), (False, True))

    def test_known_good_inert_below_its_boundary_in_every_column(self):
        """x0: totals 0 (c0) and the double just below INERT (c1); x1: just below INERT in both:
        both inert."""
        self.assertEqual(INERT, 0.01)
        just = below(INERT)
        result = self.classified([[0.0, 0.0], [0.0, 0.0]], [[0.0, just], [just, just]])
        self.assertEqual(result.inert, ("x0", "x1"))

    def test_known_bad_one_column_on_the_inert_boundary_is_not_inert(self):
        """x0: total INERT (on the strict boundary) in c1 only; x1: INERT in c0 only; x2: the
        double just above INERT in c1: none is inert; x3, below it in both, is."""
        just = below(INERT)
        total = [[0.0, INERT, 0.0, just], [INERT, 0.0, above(INERT), just]]
        result = self.classified([[0.0] * 4, [0.0] * 4], total)
        self.assertEqual(result.inert, ("x3",))


class TestDirection(unittest.TestCase):
    """The direction rule on hand-made curves and on emulated columns."""

    def test_known_good_hand_curves(self):
        """[0, 1, 0]: rise 1, fall 1. With sd 0.4 the threshold 0.8 is exceeded by both: non-
        monotonic. With sd 0.5 (threshold 1.0) neither exceeds it: the end-to-end change is 0,
        flat. [0, 2, 1]: rise 2, fall 1; sd 0.4: both exceed 0.8, non-monotonic; sd 0.6 (1.2):
        the fall does not, so rising (1 - 0 > 0)."""
        self.assertEqual(curve_direction(np.array([0.0, 1.0, 0.0]), 0.4), (NON_MONOTONIC, 1, 1))
        self.assertEqual(curve_direction(np.array([0.0, 1.0, 0.0]), 0.5), (FLAT, 1, 1))
        self.assertEqual(curve_direction(np.array([0.0, 2.0, 1.0]), 0.4)[0], NON_MONOTONIC)
        self.assertEqual(curve_direction(np.array([0.0, 2.0, 1.0]), 0.6)[0], RISING)
        self.assertEqual(curve_direction(np.array([3.0, 2.0, 1.0]), 0.0), (FALLING, 0.0, 2.0))

    def test_known_good_and_bad_emulated_columns(self):
        """Latent sd 0.1 everywhere (threshold 0.2). x1 rising; -x1 falling (ranges 1); 0.3
        sin(2 pi x1) + 0.01 x1 non-monotonic (rise and fall about 0.3 and 0.6); 0.15 sin(2 pi x1)
        + 0.01 x1, whose rise (about 0.15) is below the threshold, is not non-monotonic but rising
        by its end-to-end change of +0.01 (the known-bad: a wiggle within the emulator's own
        uncertainty is not called non-monotonic)."""
        wave = np.sin
        columns = {
            ("d", "up"): (lambda U: U[:, 0], 0.1),
            ("d", "down"): (lambda U: -U[:, 0], 0.1),
            ("d", "big"): (lambda U: 0.3 * wave(2 * math.pi * U[:, 0]) + 0.01 * U[:, 0], 0.1),
            ("d", "small"): (lambda U: 0.15 * wave(2 * math.pi * U[:, 0]) + 0.01 * U[:, 0], 0.1),
        }
        result = analyse_sensitivity(
            FunctionEmulator(("x1", "x2"), columns), {}, SensitivitySettings(n=256, draws=2)
        )
        x1 = {column.column[1]: column.input("x1") for column in result.columns}
        self.assertEqual(
            {label: entry.direction for label, entry in x1.items()},
            {"up": RISING, "down": FALLING, "big": NON_MONOTONIC, "small": RISING},
        )
        assert_approx(x1["up"].range, 1.0, abs_tol=1e-12)
        assert_approx(x1["down"].range, 1.0, abs_tol=1e-12)
        assert_approx(x1["up"].median_sd, 0.1)
        self.assertLess(x1["small"].rise, 0.2)
        self.assertGreater(x1["small"].fall, 0.2)


def linear(X: np.ndarray) -> np.ndarray:
    """The under-trained control's smooth function: x0 + 0.5 x1 + 0.25 x2."""
    return X[:, 0] + 0.5 * X[:, 1] + 0.25 * X[:, 2]


def synthetic_emulator(points: int, noise_sd: float, declared_sd: float, seed: int = 1):
    """An emulator of :func:`linear` fitted on ``points`` scrambled Sobol points (``seed``) with
    Gaussian noise ``noise_sd`` and V declared as ``declared_sd^2``."""
    X = qmc.Sobol(3, scramble=True, rng=seed).random(points)
    y = linear(X) + np.random.default_rng(seed).normal(0.0, noise_sd, points)
    data = TrainingData(
        sets=("synthetic",),
        inputs=("x0", "x1", "x2"),
        X=X,
        Y=y[:, None],
        V=np.full((points, 1), declared_sd**2),
        columns=(TargetColumn("s", "lin", "lin", None, None),),
        runs=(),
        excluded=(),
        supported=(True,),
        unsupported=(),
        floored=(0,),
        reducer_set_identity="0" * 64,
        code={},
        identity="1" * 64,
    )
    return fit_emulator(data, FitSettings(restarts=1))


SPREAD_POINTS = 16
"""The under-trained control's training points (not strengthened: the factor 2 held)."""


class TestPosteriorSpread(unittest.TestCase):
    """The draws are of the latent function, jointly; ignoring their correlation understates the
    spread."""

    def test_known_good_draws_have_the_latent_covariance_without_the_nugget(self):
        """128 training points with noise sd 0.1 declared as V = 1e-10, so the fitted nugget
        absorbs it (measured 0.0084, more than five times the largest var_emu at the 12 points,
        0.00135): 4000 joint draws there have the latent covariance (each variance within 15% of
        var_emu: about five chi-square sds, sqrt(2/3999) = 2.2%) and not var_emu + nugget (at
        least six times var_emu); their correlations match the latent covariance's within 0.1."""
        emulator = synthetic_emulator(128, 0.1, 1e-5)
        column = ("lin", "s")
        points = qmc.Sobol(3, scramble=True, rng=9).random(16)[:12]
        prediction = emulator.predict(points, columns=[column])
        nugget = float(prediction.nugget[0])
        var_emu = prediction.var_emu[:, 0]
        self.assertGreater(nugget, 5 * float(np.max(var_emu)))
        draws = posterior_draws(emulator, column, points, {}, 4000, 1e-10, np.random.default_rng(3))
        empirical = np.cov(draws, rowvar=False)
        assert_approx(np.diag(empirical), var_emu, rel_tol=0.15)
        covariance = emulator.latent_covariance(points, column)
        sd = np.sqrt(np.diag(covariance))
        assert_approx(
            empirical / np.outer(np.sqrt(np.diag(empirical)), np.sqrt(np.diag(empirical))),
            covariance / np.outer(sd, sd),
            abs_tol=0.1,
        )
        assert_approx(draws.mean(axis=0), prediction.mean[:, 0], abs_tol=5 * float(np.max(sd)))

    def test_known_bad_independent_draws_understate_the_spread(self):
        """The joint draws' mean index sd (over first and total of every input) against the
        independent draws' (each point drawn alone from N(mean, var_emu), the same capped design,
        estimator and number of draws): at least a factor 2 (measured 3.18 with 16 training
        points, noise sd 0.05, 200 draws, seed 0)."""
        emulator = synthetic_emulator(SPREAD_POINTS, 0.05, 0.05)
        settings = SensitivitySettings(n=256, draws=200, seed=0)
        result = analyse_sensitivity(emulator, {}, settings)
        joint = np.array([[e.first_draws.sd, e.total_draws.sd] for e in result.columns[0].inputs])
        _, _, design_rng, draw_rng = sensitivity._streams(settings.seed)
        design = saltelli_design(3, result.draw_base, design_rng)
        prediction = emulator.predict(design, columns=[("lin", "s")])
        z = draw_rng.standard_normal((settings.draws, design.shape[0]))
        values = prediction.mean[:, 0] + np.sqrt(prediction.var_emu[:, 0]) * z
        first, total = saltelli_indices(values, result.draw_base, 3)
        independent = np.column_stack([first.std(axis=0, ddof=1), total.std(axis=0, ddof=1)])
        ratio = float(joint.mean() / independent.mean())
        self.assertGreaterEqual(ratio, 2.0, f"joint / independent spread {ratio:.3f}")

    def test_the_spread_reports_the_mean_over_draws_beside_the_main_value(self):
        emulator = synthetic_emulator(SPREAD_POINTS, 0.05, 0.05)
        result = analyse_sensitivity(emulator, {}, SensitivitySettings(n=256, draws=20))
        for entry in result.columns[0].inputs:
            self.assertGreater(entry.total_draws.sd, 0.0)
            self.assertTrue(math.isfinite(entry.total_draws.mean))
            # The main-design value and the draws' mean estimate the same index of a smooth fit.
            assert_approx(entry.total_draws.mean, entry.total, abs_tol=0.1)


FUNCTIONS = {
    ("mf", "[9, 9.1)"): lambda v: -2.0 + 1.5 * v["u_Alpha"],
    ("frac", "snap004"): lambda v: 0.2 + 0.4 * v["u_Gamma"] + 0.2 * v["u_SubSteps"],
}
"""The fixture emulator's columns: functions of u_Alpha, u_Gamma and u_SubSteps, not u_Inert."""


class CommandCase(HandStoreCase):
    """test_training's repository and spec (SubSteps in [10, 50]), its template given ``SubSteps:
    20``, and an emulator of :data:`FUNCTIONS` saved in its store. The emulator is fitted to
    analytic functions, so no stored run gives its training data: the training identity its
    recorded set gives now is simulated as ``self.current_training``, the recorded one unless a
    test changes it."""

    def setUp(self):
        super().setUp()
        self.template = self.root / "models" / "fixmodel" / "input" / "run.yaml"
        self.template.write_text(self.template.read_text() + "SubSteps: 20\n")
        self.spec = load_calibration_spec(self.spec_path, self.root)
        self.emulator = save_fixture_emulator(self.spec, FUNCTIONS)
        self.current_training = "1" * 64  # what save_fixture_emulator records
        patcher = mock.patch.object(
            region_module,
            "training_data",
            side_effect=lambda *_, **__: SimpleNamespace(identity=self.current_training, runs=()),
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def main(self, *arguments, spec_path=None):
        stdout, stderr = io.StringIO(), io.StringIO()
        argv = ["sensitivity", "--spec", str(spec_path or self.spec_path), *arguments]
        with mock.patch.object(cli, "REPO_ROOT", self.root):
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                status = cli.main(argv)
        return status, stdout.getvalue(), stderr.getvalue()

    def run_ok(self, *arguments, emulator=None, spec_path=None):
        status, out, err = self.main(
            "--emulator",
            emulator or self.emulator,
            "--n",
            "512",
            "--draws",
            "10",
            *arguments,
            spec_path=spec_path,
        )
        self.assertEqual(status, 0, err)
        json_path = out.split("wrote ")[1].split()[0]
        return out, json.loads(Path(json_path).read_text()), json_path


class TestSensitivityCommand(CommandCase):
    """The written JSON and Markdown, the inert input, SubSteps and the lock."""

    def test_known_good_writes_json_and_markdown_and_names_the_unused_input(self):
        held = []
        real = sensitivity._write_json

        def write_checking_the_lock(*args, **kwargs):
            held.append((self.store / LOCK_NAME).exists())
            return real(*args, **kwargs)

        with mock.patch.object(sensitivity, "_write_json", write_checking_the_lock):
            out, document, json_path = self.run_ok()
        self.assertEqual(held, [True])
        self.assertFalse((self.store / LOCK_NAME).exists())
        self.assertIn("inert inputs: u_Inert", out)
        self.assertEqual(document["inert_inputs"], ["u_Inert"])
        # The file name: SubSteps 20 (the template's) and the settings hash.
        settings = document["settings"]
        self.assertEqual(
            (settings["substeps"], settings["n"], settings["draws"], settings["seed"]),
            (20, 512, 10, 0),
        )
        digest = hashlib.sha256(
            json.dumps(settings, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        self.assertEqual(document["settings_sha256"], digest)
        directory = self.store / EMULATORS / self.emulator
        self.assertEqual(json_path, str(directory / f"sensitivity-ss20-{digest[:12]}.json"))
        markdown = (directory / f"sensitivity-ss20-{digest[:12]}.md").read_text()
        # SubSteps conditioned at (log10 20 - log10 10) / (log10 50 - log10 10) = 0.430677.
        self.assertEqual(document["free_inputs"], ["u_Alpha", "u_Gamma", "u_Inert"])
        assert_approx(document["conditioned"]["u_SubSteps"], math.log10(2) / math.log10(5))
        # Three free inputs: the capped design's base 256 (2048 / 5 = 409.6), 1280 points.
        self.assertEqual(
            document["draw_design"],
            {
                "cap": 2048,
                "base": 256,
                "dimensions": 3,
                "points": 1280,
                "draws": 10,
                "jitter": 1e-10,
                "variance": "var_emu (the latent function; no nugget)",
            },
        )
        self.assertEqual(document["main_design"], {"n": 512, "dimensions": 3, "points": 2560})
        # Every declared statistic, described in its kind's output space.
        statistics = {s["name"]: s for s in document["statistics"]}
        self.assertEqual(list(statistics), [s.name for s in self.spec.statistics])
        self.assertEqual(statistics["frac"]["output_space"], "fraction (dimensionless)")
        self.assertEqual(statistics["mf"]["range_units"], "dex")
        self.assertEqual(statistics["frac"]["range_units"], "output units")
        self.assertEqual(statistics["median"]["columns"], [])
        mf = {e["input"]: e for e in statistics["mf"]["columns"][0]["inputs"]}
        self.assertTrue(mf["u_Alpha"]["moves"])
        self.assertEqual(mf["u_Alpha"]["direction"], RISING)
        assert_approx(mf["u_Alpha"]["range"], 1.5, rel_tol=0.1)
        self.assertLess(mf["u_Inert"]["total"], INERT)
        self.assertEqual(len(mf["u_Alpha"]["main_effect"]), 21)
        self.assertIn("## mf (mass_function)", markdown)
        self.assertIn("Ranges in dex.", markdown)
        self.assertIn("| [9, 9.1) | u_Alpha |", markdown)
        self.assertIn("Inert inputs (total < 0.01 in every supported column): u_Inert", markdown)
        self.assertIn("## median (binned_median)", markdown)
        self.assertIn("No supported column.", markdown)

    def test_known_good_substeps_given_and_settings_name_the_file(self):
        _, document, json_path = self.run_ok("--substeps", "30", "--seed", "4")
        self.assertIn("sensitivity-ss30-", json_path)
        assert_approx(document["conditioned"]["u_SubSteps"], math.log10(3) / math.log10(5))
        _, _, other = self.run_ok("--substeps", "30", "--seed", "5")
        self.assertNotEqual(json_path, other)

    def test_known_good_fixed_substeps_names_the_file_by_the_fixed_value(self):
        """A spec with ``substeps: {fixed: 12}``: the emulator has no u_SubSteps input, nothing is
        conditioned and the file is named ss12; ``--substeps`` is refused."""
        raw = analytic_spec_raw()
        raw["substeps"] = {"fixed": 12}
        spec_path = self.spec_path.parent / "fixed.yaml"  # beside the spec: the same store
        spec_path.write_text(yaml.safe_dump(raw, sort_keys=False))
        spec = load_calibration_spec(spec_path, self.root)
        functions = {
            ("mf", "[9, 9.1)"): lambda v: -2.0 + 1.5 * v["u_Alpha"],
            ("frac", "snap004"): lambda v: 0.2 + 0.4 * v["u_Gamma"],
        }
        identity = save_fixture_emulator(spec, functions)
        out, document, json_path = self.run_ok(emulator=identity, spec_path=spec_path)
        self.assertIn("sensitivity-ss12-", json_path)
        self.assertEqual(document["conditioned"], {})
        self.assertEqual(document["settings"]["substeps"], 12)
        self.assertIn("inert inputs: u_Inert", out)
        status, _, err = self.main("--emulator", identity, "--substeps", "12", spec_path=spec_path)
        self.assertEqual(status, 1, err)
        self.assertIn("u_SubSteps", err)
        # The same emulator under the spec that varies SubSteps: its inputs are not the spec's.
        status, _, err = self.main("--emulator", identity)
        self.assertEqual(status, 1, err)
        self.assertIn(f"emulator {identity}: inputs", err)

    def test_it_states_each_validation_record_and_never_refuses(self):
        """A failing record, a passing one under another fit and a legacy file are each one line,
        the exit status is 0 and the records are as they were."""
        root = self.store / EMULATORS / self.emulator
        failing, passing = "a" * 64, "b" * 64
        for identity, status in ((failing, "fail"), (passing, "pass")):
            write_gate_record(
                self.store, self.emulator, SimpleNamespace(identity=identity), status, "h"
            )
        (root / "validation-old.json").write_text('{"format_version": 1}')
        before = {path: path.read_bytes() for path in sorted(root.rglob("*.json"))}
        out, _, _ = self.run_ok()
        lines = [line for line in out.splitlines() if line.startswith("validation: ")]
        self.assertEqual(
            sorted(lines),
            sorted(
                [
                    f"validation: held-out set h, fit {failing[:12]}: fail",
                    f"validation: held-out set h, fit {passing[:12]}: pass",
                    "validation: held-out set old: not judged",
                ]
            ),
        )
        for path, data in before.items():
            self.assertEqual(path.read_bytes(), data)


class TestSensitivityRefusals(CommandCase):
    """Each refused input exits 1 with its reason; usage mistakes exit 2."""

    def test_known_bad_substeps_outside_the_range_or_no_template_value(self):
        for value in ("60", "5"):
            with self.subTest(value=value):
                status, _, err = self.main("--emulator", self.emulator, "--substeps", value)
                self.assertEqual(status, 1, err)
                self.assertIn(value, err)
                self.assertIn("[10, 50]", err)
        self.template.write_text(self.template.read_text().replace("SubSteps: 20\n", ""))
        status, _, err = self.main("--emulator", self.emulator)
        self.assertEqual(status, 1, err)
        self.assertIn("SubSteps", err)
        self.assertIn("--substeps", err)

    def test_known_bad_a_changed_reducer_set(self):
        path = self.root / FRACTION_FILE
        path.write_text(path.read_text() + "\n# an edit after the fit\n")
        status, _, err = self.main("--emulator", self.emulator)
        self.assertEqual(status, 1, err)
        self.assertIn(f"emulator {self.emulator}", err)
        self.assertIn("reducer set", err)
        self.assertFalse(list((self.store / EMULATORS / self.emulator).glob("sensitivity-*")))

    def test_known_bad_a_stale_emulator(self):
        """Its training set now gives another training identity (a template edit, simulated): it
        is refused, naming the emulator and both identities, and nothing is written."""
        self.current_training = "2" * 64
        status, _, err = self.main("--emulator", self.emulator)
        self.assertEqual(status, 1, err)
        for named in (f"emulator {self.emulator}", "2" * 64, "1" * 64):
            self.assertIn(named, err)
        self.assertFalse(list((self.store / EMULATORS / self.emulator).glob("sensitivity-*")))

    def test_known_bad_other_refusals(self):
        for arguments, fragment in (
            (("--emulator", "0" * 64), "0" * 64),
            (("--emulator", self.emulator, "--n", "1000"), "1000"),
            (("--emulator", self.emulator, "--seed", str(2**32)), str(2**32)),
        ):
            with self.subTest(arguments=arguments):
                status, _, err = self.main(*arguments)
                self.assertEqual(status, 1, err)
                self.assertIn(fragment, err)
        (self.store / LOCK_NAME).write_text("host: elsewhere\n")
        status, _, err = self.main("--emulator", self.emulator)
        self.assertEqual(status, 1)
        self.assertIn(str(self.store / LOCK_NAME), err)

    def test_known_bad_usage_mistakes_exit_2(self):
        for arguments in (("--seed", "-1"), ("--draws", "1"), ("--n", "0"), ("--substeps", "0")):
            with self.subTest(arguments=arguments):
                with contextlib.redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit) as caught:
                        self.main("--emulator", self.emulator, *arguments)
                self.assertEqual(caught.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
