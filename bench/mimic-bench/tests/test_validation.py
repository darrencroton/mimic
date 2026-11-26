"""The emulator's validation measures and ``emulate --validate``.

The measures (:func:`mimic_bench.validation.compute_measures`) are shown on arrays:

* a hand-worked case: two groups, a run with no value, missing values, the second-largest rule,
  the one-column rule and the cut's boundary, every count and value worked out in the test;
* the implausibility's denominator: two one-column runs whose verdicts flip if any of ``var_emu``,
  the nugget, ``V``, ``sigma_obs`` or ``sigma_disc`` is left out or ``V`` is counted twice;
* the known-good control: a synthetic emulator whose predictions and variances are exact (the
  held-out values are the mean plus a normal error of exactly the predictive variance ``var_emu +
  nugget + V``, ``V`` half of it or more), so coverage is near P(|Z| < 2) = 0.9545 within a
  binomial bound worked out below, sharpness near 1, and false exclusion 0 on noise-free
  pseudo-observations;
* the known-bad controls on a second split (``V`` 5% of the predictive variance): the emulator's
  variance deflated by 4 (coverage below 0.88), inflated by 4 (sharpness above 1.3), and the mean
  biased by three times the full implausibility denominator (false exclusion above 0.05);
* the same pair at the emulator's level, through ``fit_emulator``, ``ColumnModel`` and its fitted
  variance scale: a GP fitted to its own generating process passes coverage and sharpness on fresh
  hold-outs with its fitted scale, and fails coverage with the scale forced to 1/4 and sharpness
  with it forced to 4.

The command is shown on test_training's fixture store (:class:`test_training.StoreCase`): an
emulator trained on set ``a`` (runs K0 and K1) and validated on set ``b``, whose row b-0000 has only
a run reduced under another reducer set (excluded and counted) and whose row b-0001 is run K5,
written here. Both forms, the refusals and the usage text are tested.
"""

import contextlib
import dataclasses
import io
import json
import math
import os
import sys
import unittest
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import mimic_bench.cli as cli  # noqa: E402
import mimic_bench.validation as validation  # noqa: E402
from common import (  # noqa: E402
    BENCH_DIR,
    assert_approx,
    write_proposed_design,
    write_store_run,
)
from mimic_bench.component_contracts import TargetColumn  # noqa: E402
from mimic_bench.fit_definition import load_fit_definition  # noqa: E402
from mimic_bench.multi_emulator import (  # noqa: E402
    EMULATOR_JSON,
    EMULATORS,
    SOLVED,
    FitSettings,
    fit_emulator,
    load_emulator,
)
from mimic_bench.store import LOCK_NAME  # noqa: E402
from mimic_bench.training import TrainingData, TrainingRun, training_data  # noqa: E402
from mimic_bench.validation import (  # noqa: E402
    MIN_GROUP_PAIRS,
    NO_HELD_OUT_VALUE,
    NOT_SUPPORTED,
    Thresholds,
    ValidationError,
    compute_measures,
)
from scipy.stats import qmc  # noqa: E402
from test_extensions import FRACTION_FILE  # noqa: E402
from test_target_kinds import ASSUMED, fit_raw, fit_statistic  # noqa: E402
from test_training import K0, K1, StoreCase, stored_k0, stored_k1  # noqa: E402

P_COVERED = math.erf(2 / math.sqrt(2))
"""P(|Z| < 2) for a standard normal Z: 0.9544997361036416."""

D4 = Thresholds(coverage=0.88, false_exclusion=0.05, sharpness=1.3)
"""The design's provisional thresholds, passed by the caller (never built in)."""

RUNS = 1000
"""Held-out runs of the statistical controls."""

GROUPS = (("alpha", 4, 0.04), ("beta", 2, 0.01))
"""The statistical controls' groups: name, columns, predictive variance T (output units^2)."""

SIGMA_OBS = 0.1
SIGMA_DISC = 0.05
"""The statistical controls' target and discrepancy sigmas, every column."""


def control_columns() -> list:
    """The statistical controls' six columns: four in group alpha, two in beta."""
    return [
        TargetColumn(f"c{k}", name, name, None, k)
        for name, count, _ in GROUPS
        for k in range(count)
    ]


def control_arrays(split: str, seed: int = 11) -> dict:
    """The statistical controls' arrays for :func:`compute_measures`.

    Every pair's predictive variance is its group's T. ``split`` "good" spreads it as var_emu
    uniform in [0, 0.4 T], nugget 0.1 T and V = 0.9 T - var_emu (so V is at least half of it, and
    leaving V out would show); "bad" as var_emu 0.85 T, nugget 0.1 T and V 0.05 T (the emulator's
    own variance dominates, so deflating or inflating it shows). The held-out value is the
    emulator's mean plus a normal error of variance exactly T: an exact emulator.
    """
    rng = np.random.default_rng(seed)
    total = np.concatenate([np.full(count, T) for _, count, T in GROUPS])
    shape = (RUNS, total.size)
    mean = rng.normal(0.0, 1.0, shape)
    if split == "good":
        var_emu = rng.uniform(0.0, 0.4, shape) * total
        nugget = 0.1 * total
        V = 0.9 * total - var_emu
    else:
        var_emu = np.broadcast_to(0.85 * total, shape).copy()
        nugget = 0.1 * total
        V = np.broadcast_to(0.05 * total, shape).copy()
    Y = mean + rng.standard_normal(shape) * np.sqrt(total)
    return {
        "Y": Y,
        "V": V,
        "mean": mean,
        "var_emu": var_emu,
        "nugget": nugget,
        "sigma_obs": np.full(total.size, SIGMA_OBS),
        "sigma_disc": np.full(total.size, SIGMA_DISC),
    }


def measures(arrays: dict, thresholds=None, cut=3.0):
    return compute_measures(control_columns(), **arrays, cut=cut, thresholds=thresholds)


def binomial_bound(p: float, n: int) -> float:
    """Four binomial standard deviations of a fraction p over n trials, sqrt(p (1 - p) / n)."""
    return 4 * math.sqrt(p * (1 - p) / n)


class TestHandWorked(unittest.TestCase):
    """Two groups, four runs, every value worked out by hand.

    Columns c1, c2 (group g1; sigma_obs 1, sigma_disc sqrt 2) and c3 (group g2; both 0). The mean
    is 0 and every predictive variance var_emu + nugget + V is 1 (split differently per column), so
    z = y and the implausibility denominators are sqrt(1 + 1 + 2) = 2 for g1 and 1 for g2:

        run   y (c1, c2, c3)       z failures         I (c1, c2, c3)
        r0    1.0, 6.5, 0.5        c2                 0.5, 3.25, 0.5
        r1    7.0, nan, 3.0        c1, c3             3.5, -,    3.0
        r2    nan, nan, nan        -                  -
        r3    -3.0, -1.5, nan      c1                 1.5, 0.75, -

    Joint (ii), second-largest I (the largest with one column): r0 0.5, r1 3.0 (>= 3, the cut's
    boundary: implausible), r3 0.75; r2 has no value: 1 of 3 runs, 1 without a value.
    g1: pairs 5 (missing 3 of 8), covered r0 c1 and r3 c2: 2 of 5; residuals 1, 6.5, 7, -3, -1.5,
    mean square 103.5 / 5 = 20.7, sharpness 1 / sqrt(20.7) = 0.219793; its (ii) r0 0.5, r1 3.5
    (one column), r3 0.75: 1 of 3, 1 without a value.
    g2: pairs 2 (missing 2 of 4), covered r0: 1 of 2; mean square (0.25 + 9) / 2 = 4.625,
    sharpness 1 / sqrt(4.625) = 0.464991; its (ii) r0 0.5, r1 3.0: 1 of 2, 2 without a value.
    """

    def setUp(self):
        nan = math.nan
        self.columns = [
            TargetColumn("c1", "g1", "g1", 1.0, None),
            TargetColumn("c2", "g1", "g1", 2.0, None),
            TargetColumn("c3", "g2", "g2", None, 3),
        ]
        Y = np.array([[1.0, 6.5, 0.5], [7.0, nan, 3.0], [nan, nan, nan], [-3.0, -1.5, nan]])
        var_emu = np.tile([0.5, 0.25, 0.5], (4, 1))
        nugget = np.array([0.25, 0.25, 0.25])
        V = 1.0 - var_emu - nugget
        self.result = compute_measures(
            self.columns,
            Y,
            V,
            np.zeros((4, 3)),
            var_emu,
            nugget,
            [1.0, 1.0, 0.0],
            [math.sqrt(2), math.sqrt(2), 0.0],
            3.0,
            D4,
        )

    def test_groups(self):
        g1, g2 = self.result.groups
        self.assertEqual((g1.group, g1.labels, g1.pairs, g1.missing), ("g1", ("c1", "c2"), 5, 3))
        self.assertEqual((g1.coverage.count, g1.coverage.denominator), (2, 5))
        assert_approx(g1.coverage.value, 0.4)
        assert_approx(g1.sharpness.value, 1 / math.sqrt(20.7))
        self.assertEqual(g1.sharpness.denominator, 5)
        self.assertEqual((g2.group, g2.labels, g2.pairs, g2.missing), ("g2", ("c3",), 2, 2))
        self.assertEqual((g2.coverage.count, g2.coverage.denominator), (1, 2))
        assert_approx(g2.sharpness.value, 1 / math.sqrt(4.625))

    def test_false_exclusion_joint_and_per_group(self):
        joint = self.result.false_exclusion
        self.assertEqual(
            (joint.count, joint.denominator, self.result.runs_without_value), (1, 3, 1)
        )
        assert_approx(joint.value, 1 / 3)
        g1, g2 = self.result.groups
        self.assertEqual((g1.false_exclusion.count, g1.false_exclusion.denominator), (1, 3))
        self.assertEqual(g1.runs_without_value, 1)
        self.assertEqual((g2.false_exclusion.count, g2.false_exclusion.denominator), (1, 2))
        self.assertEqual(g2.runs_without_value, 2)

    def test_per_bin_failures_and_widths(self):
        rows = [(c.column.label, c.pairs, c.missing, c.failures) for c in self.result.columns]
        self.assertEqual(rows, [("c1", 3, 1, 2), ("c2", 2, 2, 1), ("c3", 2, 2, 1)])
        assert_approx([c.median_sd for c in self.result.columns], [1.0, 1.0, 1.0])

    def test_thresholds_judge_only_usable_groups_and_the_joint_value(self):
        """Both groups have fewer than 200 pairs: reported, not judged; the joint 1/3 > 0.05
        fails; per-group false exclusion is never judged."""
        for group in self.result.groups:
            self.assertFalse(group.usable)
            self.assertIsNone(group.coverage.passed)
            self.assertIsNone(group.sharpness.passed)
            self.assertIsNone(group.false_exclusion.passed)
            self.assertIsNone(group.false_exclusion.threshold)
        self.assertIs(self.result.false_exclusion.passed, False)
        self.assertEqual(self.result.false_exclusion.threshold, 0.05)

    def test_without_thresholds_nothing_is_judged(self):
        result = compute_measures(
            self.columns[2:],
            [[0.5]],
            [[0.25]],
            [[0.0]],
            [[0.5]],
            [0.25],
            [0.0],
            [0.0],
            3.0,
        )
        self.assertIsNone(result.thresholds)
        self.assertIsNone(result.false_exclusion.passed)
        self.assertIsNone(result.groups[0].coverage.passed)


class TestImplausibilityDenominator(unittest.TestCase):
    """One column, two runs, var_emu 0.5, nugget 0.5, V 1, sigma_obs 1, sigma_disc 1: the full
    denominator is sqrt(0.5 + 0.5 + 1 + 1 + 1) = 2. A residual of 6.0 gives I = 3.0, implausible
    (at the cut); one of 5.9 gives 2.95, plausible. Leaving out any term (the denominator becomes
    sqrt 3 or sqrt 3.5) makes 5.9 implausible (3.41, 3.15); counting V twice (sqrt 5) makes 6.0
    plausible (2.68). So exactly one run, the first, is implausible only with the stated
    denominator."""

    def run_measures(self, var_emu=0.5, nugget=0.5, V=1.0, sigma_obs=1.0, sigma_disc=1.0):
        return compute_measures(
            [TargetColumn("c", "g", "g", None, 1)],
            [[6.0], [5.9]],
            [[V], [V]],
            [[0.0], [0.0]],
            [[var_emu], [var_emu]],
            [nugget],
            [sigma_obs],
            [sigma_disc],
            3.0,
        ).false_exclusion

    def test_known_good_the_full_denominator(self):
        result = self.run_measures()
        self.assertEqual((result.count, result.denominator), (1, 2))

    def test_known_bad_a_term_left_out_or_v_counted_twice(self):
        for changes in (
            {"var_emu": 0.0},
            {"nugget": 0.0},
            {"V": 1e-300},
            {"sigma_obs": 0.0},
            {"sigma_disc": 0.0},
        ):
            with self.subTest(changes=changes):
                self.assertEqual(self.run_measures(**changes).count, 2)
        # V counted twice: var_emu 0.5, nugget 0.5 + V 1 again = the variance with V doubled.
        self.assertEqual(self.run_measures(nugget=1.5).count, 0)


class TestKnownGood(unittest.TestCase):
    """The exact emulator (see :func:`control_arrays`, split "good").

    Coverage: each pair is covered with probability p = P(|Z| < 2) = 0.9544997, independently, so
    a group of n pairs has coverage within four binomial standard deviations 4 sqrt(p (1 - p) / n)
    of p: for alpha n = 4 x 1000 = 4000, sqrt(0.9545 x 0.0455 / 4000) = sqrt(1.0857e-5) =
    0.0032951, so 0.0131803; for beta n = 2000, 0.0046599, so 0.0186397. (Leaving V out, at least
    half of each variance, would give at most P(|Z| < 2 sqrt 0.5) = 0.843, far outside.)
    Sharpness: every pair's predictive sd is sqrt(T), so the median is sqrt(T); the RMS of n
    normal residuals of variance T is sqrt(T) with relative sd about 1 / sqrt(2 n): 0.0112 for
    alpha, 0.0158 for beta; four of those bound sharpness about 1.
    False exclusion: on noise-free pseudo-observations (each run's values are the emulator's mean
    there) every I is 0, so 0 of 1000 runs; on the noisy values (I below |z|; P(|z| >= 3) =
    0.0027 per column, at least two of six about 15 x 0.0027^2 = 1.1e-4) at most 5 of 1000.
    """

    @classmethod
    def setUpClass(cls):
        cls.arrays = control_arrays("good")
        cls.result = measures(cls.arrays, D4)

    def test_coverage_within_the_binomial_bound(self):
        for (name, count, _), group in zip(GROUPS, self.result.groups, strict=True):
            with self.subTest(group=name):
                n = count * RUNS
                self.assertEqual((group.group, group.coverage.denominator), (name, n))
                bound = binomial_bound(P_COVERED, n)
                self.assertLess(abs(group.coverage.value - P_COVERED), bound)
                self.assertTrue(group.usable)
                self.assertIs(group.coverage.passed, True)
        assert_approx(binomial_bound(P_COVERED, 4000), 0.0131803, rel_tol=1e-5)
        assert_approx(binomial_bound(P_COVERED, 2000), 0.0186397, rel_tol=1e-5)

    def test_sharpness_near_one(self):
        for (name, count, _), group in zip(GROUPS, self.result.groups, strict=True):
            with self.subTest(group=name):
                self.assertLess(abs(group.sharpness.value - 1), 4 / math.sqrt(2 * count * RUNS))
                self.assertIs(group.sharpness.passed, True)

    def test_false_exclusion_zero_on_noise_free_pseudo_observations(self):
        noise_free = dict(self.arrays, Y=self.arrays["mean"].copy())
        result = measures(noise_free, D4)
        self.assertEqual(
            (result.false_exclusion.count, result.false_exclusion.denominator), (0, RUNS)
        )
        self.assertEqual(result.false_exclusion.value, 0.0)
        self.assertIs(result.false_exclusion.passed, True)
        self.assertLessEqual(self.result.false_exclusion.count, 5)
        self.assertEqual(self.result.false_exclusion.denominator, RUNS)

    def test_missing_values_are_excluded_and_counted(self):
        """Every tenth run's alpha c0 removed: 100 missing, 3900 pairs, coverage still within the
        bound."""
        arrays = dict(self.arrays, Y=self.arrays["Y"].copy())
        arrays["Y"][::10, 0] = math.nan
        alpha = measures(arrays).groups[0]
        self.assertEqual(
            (alpha.pairs, alpha.missing, alpha.coverage.denominator), (3900, 100, 3900)
        )
        self.assertLess(abs(alpha.coverage.value - P_COVERED), binomial_bound(P_COVERED, 3900))
        self.assertEqual(measures(arrays).columns[0].missing, 100)

    def test_a_group_needs_200_pairs_to_be_judged(self):
        """The beta columns of the first 100 runs: 200 pairs, judged; of the first 99: 198, not."""
        for runs, usable in ((100, True), (99, False)):
            with self.subTest(runs=runs):
                arrays = {
                    name: (value[:runs, 4:] if value.ndim == 2 else value[4:])
                    for name, value in self.arrays.items()
                }
                group = compute_measures(control_columns()[4:], **arrays, cut=3.0, thresholds=D4)
                group = group.groups[0]
                self.assertEqual(group.pairs, 2 * runs)
                self.assertEqual(group.usable, usable)
                self.assertEqual(group.coverage.passed is None, not usable)
        self.assertEqual(MIN_GROUP_PAIRS, 200)


class TestKnownBad(unittest.TestCase):
    """The faults the measures must show (see :func:`control_arrays`, split "bad")."""

    @classmethod
    def setUpClass(cls):
        cls.arrays = control_arrays("bad")

    def scaled(self, factor: float) -> dict:
        """The emulator's own variances (var_emu and nugget) multiplied by ``factor``."""
        return dict(
            self.arrays,
            var_emu=self.arrays["var_emu"] * factor,
            nugget=self.arrays["nugget"] * factor,
        )

    def test_variance_deflated_by_4_coverage_falls_below_088(self):
        """Predictive variance (0.95 / 4 + 0.05) T = 0.2875 T for a true T: z has sd
        1 / sqrt(0.2875) = 1.8650, coverage P(|Z| < 2 sqrt 0.2875 = 1.0724) = 0.7165."""
        result = measures(self.scaled(0.25), D4)
        expected = math.erf(2 * math.sqrt(0.2875) / math.sqrt(2))
        assert_approx(expected, 0.7165, abs_tol=5e-4)
        for (name, count, _), group in zip(GROUPS, result.groups, strict=True):
            with self.subTest(group=name):
                self.assertLess(group.coverage.value, 0.88)
                self.assertLess(
                    abs(group.coverage.value - expected), binomial_bound(expected, count * RUNS)
                )
                self.assertIs(group.coverage.passed, False)

    def test_variance_inflated_by_4_sharpness_rises_above_13(self):
        """Predictive variance (0.95 x 4 + 0.05) T = 3.85 T for a true T: sharpness sqrt 3.85 =
        1.9621."""
        result = measures(self.scaled(4.0), D4)
        for (name, count, _), group in zip(GROUPS, result.groups, strict=True):
            with self.subTest(group=name):
                self.assertGreater(group.sharpness.value, 1.3)
                bound = math.sqrt(3.85) * 4 / math.sqrt(2 * count * RUNS)
                self.assertLess(abs(group.sharpness.value - math.sqrt(3.85)), bound)
                self.assertIs(group.sharpness.passed, False)

    def test_biased_mean_false_exclusion_rises_above_005(self):
        """sigma_obs 0.1, sigma_disc 0.05: the full denominator D = sqrt(T + 0.01 + 0.0025) is
        sqrt(0.0525) = 0.229129 for alpha (T 0.04) and sqrt(0.0225) = 0.15 for beta (T 0.01).
        Each column's mean is biased by 3 D: I = |3 D - e| / D with e ~ N(0, T), at least 3 when
        e <= 0 (or e >= 6 D, negligible), probability 1/2; the second-largest of six is at least
        3 when two or more are, 1 - (1 + 6) / 2^6 = 0.890625, within 4 sqrt(0.89 x 0.11 / 1000)
        = 0.0395."""
        total = np.array([T for _, count, T in GROUPS for _ in range(count)])
        D = np.sqrt(total + SIGMA_OBS**2 + SIGMA_DISC**2)
        assert_approx(D[[0, 4]], [0.229129, 0.15], rel_tol=1e-5)
        biased = dict(self.arrays, mean=self.arrays["mean"] + 3 * D[None, :])
        result = measures(biased, D4).false_exclusion
        self.assertGreater(result.value, 0.05)
        self.assertEqual(result.denominator, RUNS)
        self.assertLess(abs(result.value - 0.890625), binomial_bound(0.890625, RUNS))
        self.assertIs(result.passed, False)
        unbiased = measures(self.arrays, D4).false_exclusion
        self.assertLessEqual(unbiased.value, 0.05)


SCALE_SCATTER, SCALE_NOISE = 0.3, 0.01
"""The emulator-level pair's generating process: a smooth function of three inputs plus a scatter
of sd 0.3 that the declared noise does not describe (the nugget absorbs it), and a declared
counting noise of sd 0.01, so the emulator's own variance is 99.9% of the predictive variance and
scaling it shows."""


def scale_process(X: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    """The pair's outputs at ``X``: the function, its scatter and the counting noise."""
    smooth = 0.5 * np.sin(2 * np.pi * X[:, 0]) + X[:, 1] ** 2 + np.cos(np.pi * X[:, 2])
    scatter = SCALE_SCATTER * rng.standard_normal(len(X))
    return (smooth + scatter + SCALE_NOISE * rng.standard_normal(len(X)))[:, None]


class TestEmulatorLevelScale(unittest.TestCase):
    """The deflated and inflated controls through a fitted emulator: 128 runs (each its own run,
    one set, which calibrates), judged on 256 fresh hold-outs of the same process against the
    design's thresholds (coverage at least 0.88, sharpness at most 1.3). With the scale forced to
    1/4 the sd halves (coverage near P(|Z| < 1) = 0.68); forced to 4 it doubles (sharpness near
    2). Measured: fitted scale 1.0166, coverage 0.9219 and sharpness 0.884; at 1/4 coverage
    0.6172; at 4 sharpness 1.7528."""

    @classmethod
    def setUpClass(cls):
        rng = np.random.default_rng(21)
        X = qmc.Sobol(3, scramble=True, rng=21).random(128)
        column = TargetColumn("y", "process", "process", None, None)
        data = TrainingData(
            sets=("design",),
            inputs=("x0", "x1", "x2"),
            X=X,
            Y=scale_process(X, rng),
            V=np.full((128, 1), SCALE_NOISE**2),
            columns=(column,),
            runs=tuple(TrainingRun(f"k{i:04d}", "design", f"design-{i:04d}") for i in range(128)),
            excluded=(),
            supported=(True,),
            unsupported=(),
            floored=(0,),
            reducer_set_identity="0" * 64,
            code={},
            identity="1" * 64,
        )
        cls.emulator = fit_emulator(data, FitSettings(restarts=1))
        cls.held = qmc.Sobol(3, scramble=True, rng=22).random(256)
        cls.held_y = scale_process(cls.held, rng)

    def group(self, scale=None):
        emulator = self.emulator
        if scale is not None:
            model = emulator.models[0]
            calibration = dataclasses.replace(model.calibration, scale=scale)
            emulator = dataclasses.replace(
                emulator, models=(dataclasses.replace(model, calibration=calibration),)
            )
        prediction = emulator.predict(self.held)
        result = compute_measures(
            prediction.columns,
            self.held_y,
            np.full((256, 1), SCALE_NOISE**2),
            prediction.mean,
            prediction.var_emu,
            prediction.nugget,
            np.zeros(1),
            np.zeros(1),
            3.0,
            D4,
        )
        return result.groups[0]

    def test_known_good_the_fitted_scale_passes(self):
        self.assertEqual(self.emulator.models[0].calibration.flag, SOLVED)
        group = self.group()
        self.assertTrue(group.usable)
        self.assertIs(group.coverage.passed, True, group.coverage)
        self.assertIs(group.sharpness.passed, True, group.sharpness)

    def test_known_bad_the_scale_forced_to_a_quarter_fails_coverage(self):
        self.assertIs(self.group(0.25).coverage.passed, False)

    def test_known_bad_the_scale_forced_to_4_fails_sharpness(self):
        self.assertIs(self.group(4.0).sharpness.passed, False)


class TestRefusedArguments(unittest.TestCase):
    """Thresholds out of range are refused inputs; broken arrays are the caller's faults."""

    def test_thresholds_out_of_range(self):
        for changes in (
            {"coverage": 0.0},
            {"coverage": 1.5},
            {"false_exclusion": -0.1},
            {"sharpness": 0.0},
            {"sharpness": math.inf},
            {"coverage": True},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValidationError):
                Thresholds(**changes)
        self.assertEqual(Thresholds(coverage=1.0, false_exclusion=0.0).coverage, 1.0)

    def test_broken_arrays(self):
        columns = [TargetColumn("c", "g", "g", None, 1)]
        good = dict(
            Y=[[1.0]],
            V=[[0.1]],
            mean=[[0.0]],
            var_emu=[[0.1]],
            nugget=[0.1],
            sigma_obs=[0.1],
            sigma_disc=[0.0],
        )
        for changes in (
            {"V": [[0.1, 0.1]]},
            {"nugget": [0.1, 0.1]},
            {"mean": [[math.nan]]},
            {"var_emu": [[-1.0]]},
            {"sigma_obs": [-0.1]},
            {"V": [[0.0]], "var_emu": [[0.0]], "nugget": [0.0]},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                compute_measures(columns, **dict(good, **changes), cut=3.0)
        with self.assertRaises(ValueError):
            compute_measures(columns, **good, cut=0.0)


def stored_k5() -> dict:
    """Held-out run K5's statistics: K1's, with other mass-function and fraction values, and no
    galaxy at the fraction's snapshot 3 (so that column has no held-out value)."""
    statistics = stored_k1()
    statistics["mf"] = {"counts": [3, 0, 1], "phi": [3e-3, 0.0, 1e-3]}
    statistics["frac"] = {"n": [10, 0], "above": [4, 0]}
    return statistics


K5 = f"{0xA5:064x}"
"""The held-out run of row b-0001."""


def cli_fit() -> dict:
    """The command tests' fit definition: mf's three bins (two unsupported by an emulator trained
    on set a: [9.1, 9.2) sparse, [9.2, 9.3) constant) and frac's two snapshots (snap003 without a
    held-out value)."""
    return fit_raw(
        fit_statistic(
            "mf",
            {"kind": "table_linear", "column": "sigma_phi"},
            {"centres": [9.05, 9.15, 9.25]},
            sigma_disc=0.05,
        ),
        fit_statistic("frac", ASSUMED, {"snapshots": [4, 3]}),
    )


class CommandCase(StoreCase):
    """test_training's store with K5 listing b-0001, and a fit definition."""

    def setUp(self):
        super().setUp()
        write_store_run(self.store, K5, [("b", "b-0001")], stored_k5(), self.identity)
        self.fit_path = self.write(cli_fit(), "fit.yaml")

    def main(self, *arguments):
        stdout, stderr = io.StringIO(), io.StringIO()
        argv = ["emulate", "--spec", str(self.spec_path), *arguments]
        with mock.patch.object(cli, "REPO_ROOT", self.root):
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                status = cli.main(argv)
        return status, stdout.getvalue(), stderr.getvalue()

    def fitted(self) -> str:
        """Fit and save an emulator on set a; return its id."""
        status, out, err = self.main("--train", "a", "--restarts", "0")
        self.assertEqual(status, 0, err)
        return out.split("emulator ")[1].split()[0]

    def validation_file(self, identity: str):
        path = self.store / EMULATORS / identity / "validation-b.json"
        return json.loads(path.read_text())


class TestValidateCommand(CommandCase):
    """Both forms, the written file and the printed measures."""

    def check_written(self, identity: str, out: str):
        document = self.validation_file(identity)
        self.assertEqual(document["emulator"], identity)
        self.assertEqual(document["held_out_set"], "b")
        fit = document["fit_definition"]
        self.assertEqual((fit["name"], fit["implausibility_cut"]), ("a fit", 3.0))
        self.assertRegex(fit["identity"], "^[0-9a-f]{64}$")
        self.assertEqual(document["held_out"]["keys"], [K5])
        self.assertEqual(
            [(e["row_id"], e["reason"]) for e in document["held_out"]["excluded"]],
            [("b-0000", "no reduction under the reducer-set identity")],
        )
        columns = document["masked_columns"]
        self.assertEqual(
            (columns["declared"], columns["emulated"], columns["with_real_data"]), (5, 3, 2)
        )
        self.assertEqual(
            [(d["statistic"], d["label"], d["reason"]) for d in columns["dropped"]],
            [
                ("mf", "[9.1, 9.2)", f"{NOT_SUPPORTED} (sparse)"),
                ("mf", "[9.2, 9.3)", f"{NOT_SUPPORTED} (constant)"),
                ("frac", "snap003", NO_HELD_OUT_VALUE),
            ],
        )
        measures = document["measures"]
        self.assertEqual([g["group"] for g in measures["groups"]], ["mf", "frac"])
        for group in measures["groups"]:
            self.assertEqual((group["pairs"], group["missing"], group["usable"]), (1, 0, False))
            self.assertEqual(group["coverage"]["denominator"], 1)
            self.assertEqual(group["sharpness"]["denominator"], 1)
            self.assertIsNone(group["coverage"]["passed"])
        joint = measures["false_exclusion"]
        self.assertEqual((joint["denominator"], joint["runs_without_value"]), (1, 0))
        self.assertIsNone(joint["passed"])
        self.assertEqual([c["label"] for c in measures["columns"]], ["[9, 9.1)", "snap004"])
        self.assertEqual(measures["columns"][1]["sigma_obs"], 0.05)
        self.assertEqual(measures["columns"][0]["sigma_disc"], 0.05)
        self.assertIsNone(document["thresholds"])
        self.assertIn("masked columns: declared 5, emulated 3, with real data 2", out)
        self.assertIn("group mf: 1 pairs, 0 missing, not usable (fewer than 200 pairs)", out)
        self.assertIn("group frac: 1 pairs, 0 missing", out)
        self.assertIn("false exclusion (joint over 2 columns, cut 3):", out)
        self.assertIn("dropped frac snap003: no held-out run has a value", out)
        self.assertIn("validation-b.json", out)
        self.assertFalse((self.store / LOCK_NAME).exists())

    def test_known_good_train_then_validate(self):
        status, out, err = self.main(
            "--train", "a", "--restarts", "0", "--validate", "b", "--fit", str(self.fit_path)
        )
        self.assertEqual(status, 0, err)
        identity = out.split("emulator ")[1].split()[0]
        self.check_written(identity, out)
        self.assertIn(f"validation of emulator {identity} on held-out set 'b'", out)

    def test_known_good_validate_a_stored_emulator_holding_the_lock(self):
        identity = self.fitted()
        real = validation.write_validation
        held = []

        def write_checking_the_lock(*args, **kwargs):
            held.append((self.store / LOCK_NAME).exists())
            return real(*args, **kwargs)

        with mock.patch.object(validation, "write_validation", write_checking_the_lock):
            status, out, err = self.main(
                "--emulator", identity, "--validate", "b", "--fit", str(self.fit_path)
            )
        self.assertEqual(status, 0, err)
        self.assertEqual(held, [True])
        self.check_written(identity, out)
        self.assertIn("wrote ", out)
        status, out, _ = self.main(
            "--emulator", identity, "--validate", "b", "--fit", str(self.fit_path)
        )
        self.assertEqual(status, 0)
        self.assertIn("replaced ", out)

    def test_the_measures_follow_the_emulators_predictions(self):
        """The written coverage and per-bin values agree with the emulator's own prediction at
        K5's row (z = (y - mu) / sqrt(var_emu + nugget + V), V from frac's transform: f(1 - f)/N
        = 0.4 x 0.6 / 10 = 0.024)."""
        identity = self.fitted()
        status, _, err = self.main(
            "--emulator", identity, "--validate", "b", "--fit", str(self.fit_path)
        )
        self.assertEqual(status, 0, err)
        document = self.validation_file(identity)
        emulator = load_emulator(self.store, identity)
        data = training_data(self.spec, self.store, ["b"], columns=list(emulator.supported))
        k = [(c.statistic, c.label) for c in data.columns].index(("frac", "snap004"))
        assert_approx(data.V[0, k], 0.024)
        assert_approx(data.Y[0, k], 0.4)
        prediction = emulator.predict(data.X, columns=[("frac", "snap004")])
        sd = math.sqrt(prediction.var_emu[0, 0] + prediction.nugget[0] + 0.024)
        z = (0.4 - prediction.mean[0, 0]) / sd
        frac = document["measures"]["groups"][1]
        self.assertEqual(frac["coverage"]["count"], int(abs(z) < 2))
        assert_approx(document["measures"]["columns"][1]["median_sd"], sd)
        assert_approx(frac["sharpness"]["value"], sd / abs(0.4 - prediction.mean[0, 0]))

    def test_thresholds_passed_by_a_caller_are_recorded(self):
        identity = self.fitted()
        spec = self.spec
        fit = load_fit_definition(self.fit_path, spec)
        result = validation.validate_emulator(
            load_emulator(self.store, identity), spec, self.store, "b", fit, D4
        )
        path, _ = validation.write_validation(result, self.store)
        document = json.loads(path.read_text())
        self.assertEqual(
            document["thresholds"], {"coverage": 0.88, "false_exclusion": 0.05, "sharpness": 1.3}
        )
        self.assertIn(document["measures"]["false_exclusion"]["passed"], (True, False))


class TestValidateRefusals(CommandCase):
    """Each refused input exits 1 with its reason."""

    def test_known_bad_a_held_out_run_that_is_a_training_run(self):
        """K0, a training run, also lists b-0001 (and K5 does not exist): refused naming K0."""

        identity = self.fitted()
        (self.store / "runs" / K5 / "record.json").unlink()
        write_store_run(
            self.store,
            K0,
            [("a", "a-0000"), ("a", "a-0001"), ("b", "b-0001")],
            stored_k0(),
            self.identity,
        )
        status, _, err = self.main(
            "--emulator", identity, "--validate", "b", "--fit", str(self.fit_path)
        )
        self.assertEqual(status, 1, err)
        self.assertIn(f"run(s) ['{K0}'] are among emulator {identity}'s training runs", err)
        self.assertFalse((self.store / EMULATORS / identity / "validation-b.json").exists())

    def test_known_bad_a_held_out_set_among_the_training_sets_before_the_fit(self):
        status, out, err = self.main("--train", "a", "--validate", "a", "--fit", str(self.fit_path))
        self.assertEqual(status, 1, err)
        self.assertIn("held-out set 'a' is among the training sets", err)
        self.assertNotIn("emulator ", out)

    def test_known_bad_a_changed_reducer_set(self):
        """The hashed extension file fraction_above.py changes after the fit: the reloaded spec's
        reducer set differs from the emulator's, which is refused."""
        identity = self.fitted()
        path = self.root / FRACTION_FILE
        path.write_text(path.read_text() + "\n# an edit after the fit\n")
        status, _, err = self.main(
            "--emulator", identity, "--validate", "b", "--fit", str(self.fit_path)
        )
        self.assertEqual(status, 1, err)
        self.assertIn(f"emulator {identity}: fitted under reducer set", err)
        self.assertIn("refit it", err)

    def test_known_bad_a_refused_validation_after_a_fit_names_the_saved_emulator(self):
        """The fit's frac column is dropped and mf has no held-out value: nothing to validate,
        after the fit; the new emulator is saved and named."""
        statistics = stored_k5()
        statistics["mf"] = {"counts": [0, 0, 0], "phi": [0.0, 0.0, 0.0]}
        statistics["frac"] = {"n": [0, 0], "above": [0, 0]}
        write_store_run(self.store, K5, [("b", "b-0001")], statistics, self.identity)
        status, out, err = self.main(
            "--train", "a", "--restarts", "0", "--validate", "b", "--fit", str(self.fit_path)
        )
        self.assertEqual(status, 1, err)
        identity = out.split("emulator ")[1].split()[0]
        self.assertIn("no held-out run has a value in any of the 3 emulated", err)
        self.assertIn(f"emulator {identity} is saved; validate it again with --emulator", err)
        self.assertTrue((self.store / EMULATORS / identity / EMULATOR_JSON).is_file())

    def test_known_bad_no_masked_column_is_emulated(self):
        identity = self.fitted()
        fit = fit_raw(
            fit_statistic(
                "mf", {"kind": "table_linear", "column": "sigma_phi"}, {"centres": [9.15, 9.25]}
            )
        )
        status, _, err = self.main(
            "--emulator", identity, "--validate", "b", "--fit", str(self.write(fit, "f2.yaml"))
        )
        self.assertEqual(status, 1, err)
        self.assertIn("none of the fit definition's 2 masked column(s) is supported", err)

    def test_known_bad_other_refusals(self):
        identity = self.fitted()
        fit = str(self.fit_path)
        for arguments, fragment in (
            (("--emulator", "0" * 64, "--validate", "b", "--fit", fit), "no emulator"),
            (("--emulator", identity, "--validate", "zz", "--fit", fit), "not one of the spec"),
            (("--emulator", identity, "--validate", "b", "--fit", "nope.yaml"), "nope.yaml"),
        ):
            with self.subTest(arguments=arguments):
                status, _, err = self.main(*arguments)
                self.assertEqual(status, 1, err)
                self.assertIn(fragment, err)
        (self.store / LOCK_NAME).write_text("host: elsewhere\n")
        status, _, err = self.main("--emulator", identity, "--validate", "b", "--fit", fit)
        self.assertEqual(status, 1)
        self.assertIn("the store is locked", err)


class TestHeldOutExecutable(CommandCase):
    """A held-out set run by another executable than the emulator's training runs is refused
    (R13); the training executable is read from the store records of the runs of the emulator's
    recorded training sets."""

    EXE_A = "a" * 64
    EXE_B = "b" * 64

    def record(self, training: str, held_out: str) -> None:
        """K0 and K1 (set a, the training runs) by ``training``; K5 (set b) by ``held_out``."""
        write_store_run(
            self.store,
            K0,
            [("a", "a-0000"), ("a", "a-0001")],
            stored_k0(),
            self.identity,
            executable=training,
        )
        write_store_run(
            self.store, K1, [("a", "a-0002")], stored_k1(), self.identity, executable=training
        )
        write_store_run(
            self.store, K5, [("b", "b-0001")], stored_k5(), self.identity, executable=held_out
        )

    def validate(self, identity: str):
        return self.main("--emulator", identity, "--validate", "b", "--fit", str(self.fit_path))

    def test_known_good_one_executable_validates(self):
        self.record(self.EXE_A, self.EXE_A)
        identity = self.fitted()
        status, out, err = self.validate(identity)
        self.assertEqual(status, 0, out + err)
        self.assertEqual(self.validation_file(identity)["held_out"]["keys"], [K5])

    def test_known_bad_a_held_out_set_of_another_executable_is_refused(self):
        """Trained on EXE_A's runs, validated on EXE_B's: exit 1 naming both; nothing written.
        The emulator file records no executable, so the refusal follows the store records: with
        K5 re-recorded as EXE_A's run, the same emulator validates."""
        self.record(self.EXE_A, self.EXE_B)
        identity = self.fitted()
        status, out, err = self.validate(identity)
        self.assertEqual(status, 1, out + err)
        self.assertRegex(
            err,
            rf"^error: held-out set 'b': its runs were made by executable SHA-256 {self.EXE_B}, "
            rf"but emulator {identity}'s training runs by {self.EXE_A}",
        )
        self.assertFalse((self.store / EMULATORS / identity / "validation-b.json").exists())
        emulator_file = (self.store / EMULATORS / identity / EMULATOR_JSON).read_text()
        self.assertNotIn(self.EXE_A, emulator_file)
        write_store_run(
            self.store, K5, [("b", "b-0001")], stored_k5(), self.identity, executable=self.EXE_A
        )
        status, out, err = self.validate(identity)
        self.assertEqual(status, 0, out + err)

    def test_known_bad_a_store_rebuilt_since_the_fit_is_refused(self):
        """Trained on EXE_A's runs (K0, K1); then the executable is rebuilt and ``run --set a``
        runs every row of a again by EXE_B, a-0003 (whose K2 was unverified) included. Re-read
        now, a-0000 to a-0002 each have two usable runs (excluded) and a-0003 only EXE_B's, so the
        sets would give EXE_B, the held-out runs' executable. The store no longer shows the runs
        the emulator was trained on, so the validation is refused (exit 1), nothing written."""
        self.record(self.EXE_A, self.EXE_B)
        identity = self.fitted()
        rebuilt = [f"{n:064x}" for n in (0xC0, 0xC1, 0xC2)]
        for key, rows in zip(
            rebuilt,
            ([("a", "a-0000"), ("a", "a-0001")], [("a", "a-0002")], [("a", "a-0003")]),
            strict=True,
        ):
            write_store_run(
                self.store, key, rows, stored_k1(), self.identity, executable=self.EXE_B
            )
        status, out, err = self.validate(identity)
        self.assertEqual(status, 1, out + err)
        self.assertRegex(
            err,
            rf"^error: emulator {identity}: its training sets \['a'\] now give 1 usable row\(s\), "
            r"not its 3 recorded training run rows",
        )
        self.assertIn("the validation is refused", err)
        for row, key in (("a-0000", K0), ("a-0001", K0), ("a-0002", K1)):
            self.assertIn(f"a/{row}: recorded {key}, now excluded (several usable", err)
        self.assertIn(f"a/a-0003: recorded none, now {rebuilt[2]}", err)
        self.assertFalse((self.store / EMULATORS / identity / "validation-b.json").exists())

    def test_known_bad_a_row_that_gains_a_second_usable_run_is_refused_naming_it(self):
        """After the fit on K0 and K1 (EXE_A), another usable run lists a-0002 (EXE_A's too, so
        no executable differs): the re-read excludes a-0002 as listed by two usable runs, so the
        store no longer shows its training run. Refused (exit 1), naming the row, its recorded
        key and the exclusion with both keys; the other rows are not named; nothing written."""
        self.record(self.EXE_A, self.EXE_A)
        identity = self.fitted()
        second = f"{0xC9:064x}"
        write_store_run(
            self.store, second, [("a", "a-0002")], stored_k1(), self.identity, executable=self.EXE_A
        )
        status, out, err = self.validate(identity)
        self.assertEqual(status, 1, out + err)
        self.assertIn(
            f"a/a-0002: recorded {K1}, now excluded (several usable stored runs list the row: "
            f"{K1}, {second})",
            err,
        )
        self.assertNotIn("a/a-0000", err)
        self.assertNotIn("a/a-0001", err)
        self.assertIn("now give 2 usable row(s), not its 3 recorded training run rows", err)
        self.assertFalse((self.store / EMULATORS / identity / "validation-b.json").exists())

    def test_known_bad_training_runs_whose_records_are_gone_are_refused(self):
        """K1's record removed after the fit: the store cannot show that training run, so the
        validation is refused (exit 1) rather than taking the executable from K0 alone."""
        self.record(self.EXE_A, self.EXE_A)
        identity = self.fitted()
        (self.store / "runs" / K1 / "record.json").unlink()
        status, out, err = self.validate(identity)
        self.assertEqual(status, 1, out + err)
        self.assertIn(f"emulator {identity}: its training sets ['a'] now give 2 usable", err)
        self.assertIn(f"a/a-0002: recorded {K1}, now excluded (no stored run lists the row", err)
        self.assertFalse((self.store / EMULATORS / identity / "validation-b.json").exists())

    def test_known_bad_the_same_refusal_after_a_fit(self):
        """``--train a --validate b``: the emulator is saved, the validation refused (exit 1)."""
        self.record(self.EXE_A, self.EXE_B)
        status, out, err = self.main(
            "--train", "a", "--restarts", "0", "--validate", "b", "--fit", str(self.fit_path)
        )
        self.assertEqual(status, 1, out + err)
        self.assertIn(f"its runs were made by executable SHA-256 {self.EXE_B}", err)


K7 = f"{0xA7:064x}"
"""The run of the proposed held-out set ``p``'s first row."""


class TestProposedHeldOut(CommandCase):
    """``emulate --validate`` on a stored proposed set: accepted in both forms, and still refused
    when its runs are training runs or it is not stored."""

    POINTS = [[0.3, 0.6, 0.2], [0.7, 0.1, 0.9]]
    """``p``'s unit points: u_Alpha, u_Gamma and the drawn SubSteps coordinate."""

    def setUp(self):
        super().setUp()
        write_proposed_design(self.spec, "p", self.POINTS, seed=5)
        write_store_run(self.store, K7, [("p", "p-0000")], stored_k5(), self.identity)

    def test_known_good_a_proposed_held_out_set_in_both_forms(self):
        """Train on a and validate on p before and after the fit: p-0000's run K7 is the held-out
        run (p-0001 has none), and the lock is released."""
        fit = str(self.fit_path)
        status, out, err = self.main(
            "--train", "a", "--restarts", "0", "--validate", "p", "--fit", fit
        )
        self.assertEqual(status, 0, err)
        identity = out.split("emulator ")[1].split()[0]
        self.assertIn(f"validation of emulator {identity} on held-out set 'p'", out)
        path = self.store / EMULATORS / identity / "validation-p.json"
        document = json.loads(path.read_text())
        self.assertEqual((document["held_out_set"], document["held_out"]["keys"]), ("p", [K7]))
        self.assertEqual(
            [(e["row_id"], e["reason"]) for e in document["held_out"]["excluded"]],
            [("p-0001", "no stored run lists the row")],
        )
        path.unlink()
        status, out, err = self.main("--emulator", identity, "--validate", "p", "--fit", fit)
        self.assertEqual(status, 0, err)
        self.assertEqual(json.loads(path.read_text())["held_out"]["keys"], [K7])
        self.assertFalse((self.store / LOCK_NAME).exists())

    def test_known_bad_a_proposed_set_overlapping_the_training_runs(self):
        """Proposed set q's only row is listed by K0, a training run of set a: refused naming K0
        (exit 1), and no validation is written."""
        write_proposed_design(self.spec, "q", [self.POINTS[0]], seed=1)
        write_store_run(
            self.store,
            K0,
            [("a", "a-0000"), ("a", "a-0001"), ("q", "q-0000")],
            stored_k0(),
            self.identity,
        )
        identity = self.fitted()
        status, _, err = self.main(
            "--emulator", identity, "--validate", "q", "--fit", str(self.fit_path)
        )
        self.assertEqual(status, 1, err)
        self.assertIn(f"run(s) ['{K0}'] are among emulator {identity}'s training runs", err)
        self.assertFalse((self.store / EMULATORS / identity / "validation-q.json").exists())

    def test_known_bad_an_unstored_or_altered_proposed_set_before_the_fit(self):
        """An unstored name, and p with its JSON no longer ``kind: proposed``, are refused before
        any fit (exit 1, no emulator), holding and releasing the lock; a held-out proposed set
        among the training sets is refused too."""
        fit = str(self.fit_path)
        status, out, err = self.main("--train", "a", "--validate", "zz", "--fit", fit)
        self.assertEqual((status, "emulator " in out), (1, False), err)
        self.assertIn("holds no proposed set", err)
        status, out, err = self.main("--train", "a,p", "--validate", "p", "--fit", fit)
        self.assertEqual((status, "emulator " in out), (1, False), err)
        self.assertIn("held-out set 'p' is among the training sets", err)
        path = self.store / "designs" / "p.json"
        path.write_text(json.dumps({**json.loads(path.read_text()), "kind": "other"}))
        status, out, err = self.main("--train", "a", "--validate", "p", "--fit", fit)
        self.assertEqual((status, "emulator " in out), (1, False), err)
        self.assertIn("does not say kind: proposed", err)
        self.assertFalse((self.store / LOCK_NAME).exists())
        (self.store / LOCK_NAME).write_text("host: elsewhere\n")
        status, _, err = self.main("--train", "a", "--validate", "p", "--fit", fit)
        self.assertEqual(status, 1)
        self.assertIn("the store is locked", err)


class TestUsage(CommandCase):
    """Every combination of options outside the two forms is a refused input (exit 1), decided
    before anything is read; the usage text documents both forms and ``--emulator``."""

    def test_combinations_outside_the_forms_exit_1(self):
        fit = str(self.fit_path)
        identity = "0" * 64
        for arguments, fragment in (
            (("--validate", "b", "--fit", fit), "exactly one of --train"),
            (("--train", "a", "--emulator", identity), "exactly one of --train"),
            (("--emulator", identity), "--emulator needs --validate"),
            (("--emulator", identity, "--fit", fit), "--emulator needs --validate"),
            (("--train", "a", "--fit", fit), "--fit needs --validate"),
            (("--train", "a", "--validate", "b"), "--validate needs --fit"),
            (("--emulator", identity, "--validate", "b"), "--validate needs --fit"),
            (
                ("--emulator", identity, "--validate", "b", "--fit", fit, "--restarts", "0"),
                "--restarts only go with --train",
            ),
            (
                ("--emulator", identity, "--validate", "b", "--fit", fit, "--seed", "0"),
                "--seed only go with --train",
            ),
            (
                ("--emulator", identity, "--validate", "b", "--fit", fit, "--workers", "1"),
                "--workers only go with --train",
            ),
            (
                ("--emulator", identity, "--validate", "b", "--fit", fit, "--calibrate-set", "a"),
                "--calibrate-set only go with --train",
            ),
        ):
            with self.subTest(arguments=arguments), mock.patch.object(
                validation, "load_calibration_spec", side_effect=AssertionError("read")
            ):
                status, out, err = self.main(*arguments)
                self.assertEqual(status, 1, err)
                self.assertIn(fragment, err)
                self.assertEqual(out, "")

    def test_seed_text_and_bounds(self):
        """A negative seed is a usage mistake (exit 2); one above 2**32 - 1 a refused input."""
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as caught:
            self.main("--train", "a", "--seed", "-1")
        self.assertEqual(caught.exception.code, 2)
        status, _, err = self.main("--train", "a", "--seed", str(2**32))
        self.assertEqual(status, 1, err)

    def test_the_usage_text_documents_both_forms(self):
        text = (BENCH_DIR / "mimic-bench.py").read_text()
        for fragment in (
            "[--workers 1] [--validate <set> --fit <fit definition>]",
            "emulate --spec <calibration spec> --emulator <id> --validate <set>",
            "--emulator=<id>",
            "--validate=<set>",
            "--fit=<file>",
            "validation-<set>.json",
            "an interruption during the save (the save finishes: the\n     emulator is saved)",
            "a negative seed\n                    is a usage mistake (exit 2), one above 2**32 - 1 "
            "a refused input (exit 1)",
            "Exactly one of --train and --emulator; --emulator needs --validate; --validate\n"
            "                  and --fit go together; --restarts, --seed and --workers only with "
            "--train",
        ):
            with self.subTest(fragment=fragment):
                self.assertIn(fragment, text)
        self.assertIn("--emulator <id> --validate <set> --fit <fit definition>", cli.__doc__)


if __name__ == "__main__":
    unittest.main()
