"""The emulator's validation measures and ``emulate --validate``.

The measures (:func:`mimic_bench.validation.compute_measures`) are shown on arrays:

* a hand-worked case: two groups, a run with no value, missing values, the second-largest rule,
  the one-column rule and the cut's boundary, every count and value worked out in the test;
* hand-worked per-column sharpness, the run-clustered coverage interval and the exact interval of
  the joint false exclusion, with the verdict's ``marginal`` label;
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
* the verdict: the exact emulator passes a criterion its measures meet; every sd halved fails its
  groups' coverage, doubled its columns' sharpness, and one overstated column beside a wide exact
  one fails sharpness alone; a fitted group with no usable column or too few pairs, and too few
  runs, fail; a column with too few pairs is reported, not judged;
* the same pair at the emulator's level, through ``fit_emulator``, ``ColumnModel`` and its fitted
  variance scale: a GP fitted to its own generating process passes coverage and sharpness on fresh
  hold-outs with its fitted scale, and fails coverage with the scale forced to 1/4 and sharpness
  with it forced to 4.

The command is shown on test_training's fixture store (:class:`test_training.StoreCase`): an
emulator trained on set ``a`` (runs K0 and K1) and validated on set ``b``, whose row b-0000 has only
a run reduced under another reducer set (excluded and counted) and whose row b-0001 is run K5,
written here. Both forms, the record under the fit identity, the verdict with and without a
criterion, the refusals and the usage text are tested.
"""

import contextlib
import dataclasses
import hashlib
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
    assert_approx,
    write_proposed_design,
    write_store_run,
)
from mimic_bench.component_contracts import TargetColumn  # noqa: E402
from mimic_bench.fit_definition import ValidationBlock  # noqa: E402
from mimic_bench.fit_definition import load_fit_definition  # noqa: E402
from mimic_bench.multi_emulator import (  # noqa: E402
    EMULATOR_JSON,
    EMULATORS,
    SOLVED,
    FitSettings,
    fit_emulator,
    load_emulator,
)
from mimic_bench.store_files import LOCK_NAME  # noqa: E402
from mimic_bench.training import TrainingData, TrainingRun, training_data  # noqa: E402
from mimic_bench.validation import (  # noqa: E402
    MIN_GROUP_PAIRS,
    NO_HELD_OUT_VALUE,
    NOT_SUPPORTED,
    Thresholds,
    ValidationError,
    clustered_ratio_interval,
    compute_measures,
    emulator_gate,
    judge,
    recorded_verdicts,
)
from scipy.stats import qmc  # noqa: E402
from test_extensions import FRACTION_FILE  # noqa: E402
from test_target_kinds import ASSUMED, fit_raw, fit_statistic  # noqa: E402
from test_training import K0, K1, StoreCase, stored_k0, stored_k1  # noqa: E402

P_COVERED = math.erf(2 / math.sqrt(2))
"""P(|Z| < 2) for a standard normal Z: 0.9544997361036416."""

D4 = Thresholds(coverage=0.88, false_exclusion=0.05, sharpness=1.3)
"""The design's provisional thresholds, passed by the caller (never built in)."""

BLOCK = ValidationBlock(coverage_min=0.88, false_exclusion_max=0.05, sharpness_max=1.3, min_runs=1)
"""A criterion with the same values, as a fit definition declares it."""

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
    Sharpness, per column, is RMS(s) / RMS(residual) = 1 / RMS(residual), every s being 1: c1
    residuals 1, 7, -3, mean square 59 / 3, sharpness sqrt(3 / 59) = 0.225494; c2 6.5, -1.5, mean
    square 44.5 / 2 = 22.25, sharpness 1 / sqrt(22.25) = 0.212000; c3 0.5, 3, mean square 9.25 / 2 =
    4.625, sharpness 1 / sqrt(4.625) = 0.464991.
    g1: pairs 5 (missing 3 of 8), covered r0 c1 and r3 c2: 2 of 5; sharpness the larger of c1's and
    c2's, sqrt(3 / 59); its (ii) r0 0.5, r1 3.5 (one column), r3 0.75: 1 of 3, 1 without a value.
    g2: pairs 2 (missing 2 of 4), covered r0: 1 of 2; sharpness c3's, 1 / sqrt(4.625); its (ii)
    r0 0.5, r1 3.0: 1 of 2, 2 without a value.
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
        assert_approx(g1.sharpness.value, math.sqrt(3 / 59))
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
        assert_approx(
            [c.sharpness for c in self.result.columns],
            [math.sqrt(3 / 59), 1 / math.sqrt(22.25), 1 / math.sqrt(4.625)],
        )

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


def column_measures(residuals, sds, runs=None, labels=None):
    """:func:`compute_measures` of one group whose columns have these residuals and predictive
    sds, each of shape (rows, columns): the mean 0, the whole variance the emulator's latent one,
    no nugget, ``V`` or sigma, and the cut 3."""
    residuals = np.asarray(residuals, dtype=np.float64)
    sds = np.broadcast_to(np.asarray(sds, dtype=np.float64), residuals.shape)
    count = residuals.shape[1]
    labels = labels or [f"c{k}" for k in range(count)]
    zeros = np.zeros(count)
    return compute_measures(
        [TargetColumn(label, "g", "g", None, k) for k, label in enumerate(labels)],
        residuals,
        np.zeros(residuals.shape),
        np.zeros(residuals.shape),
        sds**2,
        zeros,
        zeros,
        zeros,
        3.0,
        runs=runs,
    )


def failed(verdict) -> list:
    """The verdict's failed clauses as (clause, group, column)."""
    return [(c["clause"], c["group"], c["column"]) for c in verdict.clauses if not c["passed"]]


class TestSharpnessAndIntervals(unittest.TestCase):
    """Per-column sharpness, the run-clustered coverage interval and the exact interval of the
    joint false exclusion, each worked by hand."""

    def test_column_sharpness(self):
        """sd (1, 1, 2, 2) over residuals (1, -1, 2, -2): RMS(s) and RMS(residual) are both
        sqrt(2.5), so exactly 1; every sd times 1.5 gives 1.5; all-zero residuals give inf; a
        column with no pair NaN."""
        sd = np.array([[1.0], [1.0], [2.0], [2.0]])
        residual = np.array([[1.0], [-1.0], [2.0], [-2.0]])
        self.assertEqual(column_measures(residual, sd).columns[0].sharpness, 1.0)
        assert_approx(column_measures(residual, 1.5 * sd).columns[0].sharpness, 1.5)
        self.assertEqual(column_measures(0 * residual, sd).columns[0].sharpness, math.inf)
        self.assertTrue(math.isnan(column_measures(residual * math.nan, sd).columns[0].sharpness))

    def test_a_groups_sharpness_is_the_largest_of_its_columns(self):
        """Columns of sharpness 1 and 1.5 (the second's sd times 1.5): the group's is 1.5, though
        its pairs pooled would give less."""
        residual = np.array([[1.0, 1.0], [-1.0, -1.0], [2.0, 2.0], [-2.0, -2.0]])
        sd = np.array([[1.0, 1.5], [1.0, 1.5], [2.0, 3.0], [2.0, 3.0]])
        result = column_measures(residual, sd)
        assert_approx([c.sharpness for c in result.columns], [1.0, 1.5])
        assert_approx(result.groups[0].sharpness.value, 1.5)

    def test_the_run_clustered_coverage_interval(self):
        """Pairs covered (2, 3, 1) of (3, 3, 3): p = 6 / 9 = 2 / 3; c - p n is 0, 1, -1, so the
        variance is 3 / 2 x 2 / 81 = 1 / 27, sd 0.192450 and 1.96 sd 0.377202: [0.289465,
        1.043869], the upper end clipped to 1. ``compute_measures`` gives the same for nine rows in
        three runs of three (rows 2, 7 and 8 not covered); below two runs there is no interval."""
        p, interval = clustered_ratio_interval([2, 3, 1], [3, 3, 3])
        assert_approx(p, 2 / 3)
        self.assertEqual([round(end, 4) for end in interval], [0.2895, 1.0])
        self.assertEqual(clustered_ratio_interval([2], [3]), (2 / 3, None))
        residual = np.zeros((9, 1))
        residual[[2, 7, 8], 0] = 3.0
        runs = ["r0"] * 3 + ["r1"] * 3 + ["r2"] * 3
        coverage = column_measures(residual, 1.0, runs=runs).groups[0].coverage
        self.assertEqual((coverage.count, coverage.denominator), (6, 9))
        assert_approx(coverage.interval, interval)
        self.assertIsNone(
            column_measures(residual, 1.0, runs=["r0"] * 9).groups[0].coverage.interval
        )

    def excluding(self, count: int, runs=None):
        """256 one-column runs, ``count`` of them with residual 5 (I = 5, implausible at cut 3)."""
        residual = np.zeros((256, 1))
        residual[:count, 0] = 5.0
        return column_measures(residual, 1.0, runs=runs)

    def test_the_exact_false_exclusion_interval_makes_a_pass_marginal(self):
        """7 of 256 (0.0273) passes 0.05; the exact 95% upper end is 0.0555, above it, so the
        clause and the verdict are marginal. Coverage 249 of 256 has a lower end of 0.95, far above
        0.88, and sharpness 1 / sqrt(7 x 25 / 256) = 1.209 passes 1.3."""
        result = self.excluding(7)
        joint = result.false_exclusion
        self.assertEqual((joint.count, joint.denominator), (7, 256))
        assert_approx(joint.value, 7 / 256)
        self.assertEqual(round(joint.interval[1], 4), 0.0555)
        verdict = judge(result, BLOCK, ["g"], 256)
        self.assertEqual((verdict.status, verdict.marginal), ("pass", True))
        marginal = [c["clause"] for c in verdict.clauses if c["marginal"]]
        self.assertEqual(marginal, ["false_exclusion"])

    def test_a_coverage_interval_crossing_its_threshold(self):
        """Two one-column groups of 256 runs, each run its own cluster, failures |z| = 3 in
        disjoint runs (so no run is implausible: false exclusion 0 of 256, exact upper end 0.0143).
        ga covers 236 of 256 = 0.921875: sd sqrt(256 / 255 x (236 x 0.078125^2 + 20 x
        0.921875^2)) / 256 = 0.016806, so [0.888935, 0.954815]; it passes 0.9 and its lower end is
        below it: marginal. gb covers 228 of 256 = 0.890625, [0.852317, 0.928933]: it fails 0.9
        though its interval crosses it, and a failed clause is never marginal. Sharpness
        sqrt(256 / 180) = 1.193 and sqrt(256 / 252) = 1.008 pass 1.3. The verdict fails, so it is
        not marginal, and its text names the failed and the marginal clause."""
        residual = np.zeros((256, 2))
        residual[:20, 0] = 3.0
        residual[20:48, 1] = 3.0
        zeros = np.zeros(2)
        result = compute_measures(
            [TargetColumn("a", "ga", "ga", None, 0), TargetColumn("b", "gb", "gb", None, 1)],
            residual,
            np.zeros((256, 2)),
            np.zeros((256, 2)),
            np.ones((256, 2)),
            zeros,
            zeros,
            zeros,
            3.0,
        )
        ga, gb = result.groups
        assert_approx(ga.coverage.interval, (0.888935, 0.954815), rel_tol=1e-5)
        assert_approx(gb.coverage.interval, (0.852317, 0.928933), rel_tol=1e-5)
        self.assertEqual(result.false_exclusion.count, 0)
        verdict = judge(result, dataclasses.replace(BLOCK, coverage_min=0.9), ["ga", "gb"], 256)
        coverage = {c["group"]: c for c in verdict.clauses if c["clause"] == "coverage"}
        self.assertEqual((coverage["ga"]["passed"], coverage["ga"]["marginal"]), (True, True))
        self.assertEqual((coverage["gb"]["passed"], coverage["gb"]["marginal"]), (False, False))
        self.assertEqual((verdict.status, verdict.marginal), ("fail", False))
        self.assertEqual(verdict.text(), "fail (failed: coverage gb; marginal: coverage ga)")

    def test_repeated_run_keys_give_no_interval_and_no_marginal(self):
        """Rows in pairs of one run key are not independent draws: no interval, so the clause is
        never marginal, whether the count passes (7, 12) or fails (20)."""
        runs = [f"k{row // 2}" for row in range(256)]
        for count, status in ((7, "pass"), (12, "pass"), (20, "fail")):
            with self.subTest(count=count):
                result = self.excluding(count, runs=runs)
                self.assertIsNone(result.false_exclusion.interval)
                verdict = judge(result, BLOCK, ["g"], 128)
                (clause,) = [c for c in verdict.clauses if c["clause"] == "false_exclusion"]
                self.assertEqual((clause["passed"], clause["marginal"]), (status == "pass", False))
                self.assertEqual((verdict.status, verdict.marginal), (status, False))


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
    Sharpness, per column: every pair's predictive sd is sqrt(T), so their RMS is sqrt(T); the RMS
    of a column's n = 1000 normal residuals of variance T is sqrt(T) with relative sd about
    1 / sqrt(2 n) = 0.0224; four of those, 0.0894, bound each column's sharpness about 1, and so
    each group's (the largest of its columns').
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
        bound = 4 / math.sqrt(2 * RUNS)
        for column in self.result.columns:
            with self.subTest(column=column.column.label):
                self.assertLess(abs(column.sharpness - 1), bound)
        for group in self.result.groups:
            labels = [c.sharpness for c in self.result.columns if c.column.group == group.group]
            self.assertEqual(group.sharpness.value, max(labels))
            self.assertIs(group.sharpness.passed, True)

    def test_the_verdict_passes(self):
        """Under a criterion its measures meet (0.88, 0.05, 1.3, 1000 runs): every clause passes
        (each group, its coverage and its columns' sharpness, the joint false exclusion and the
        runs), none marginal."""
        verdict = judge(
            self.result, dataclasses.replace(BLOCK, min_runs=RUNS), ["alpha", "beta"], RUNS
        )
        self.assertEqual((verdict.status, verdict.marginal), ("pass", False))
        self.assertEqual(
            [(c["clause"], c["group"]) for c in verdict.clauses],
            [("group", "alpha"), ("coverage", "alpha")]
            + [("sharpness", "alpha")] * 4
            + [("group", "beta"), ("coverage", "beta")]
            + [("sharpness", "beta")] * 2
            + [("false_exclusion", None), ("runs", None)],
        )
        self.assertEqual(failed(verdict), [])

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


class TestVerdict(unittest.TestCase):
    """The verdict's known-bad cases on the exact emulator (:func:`control_arrays`, split "good"),
    each failing for the clause it names."""

    @classmethod
    def setUpClass(cls):
        cls.arrays = control_arrays("good")

    def scaled_sd(self, factor: float):
        """The measures with every predictive sd times ``factor`` (each variance term times its
        square)."""
        square = factor**2
        arrays = dict(self.arrays)
        for name in ("var_emu", "nugget", "V"):
            arrays[name] = self.arrays[name] * square
        return measures(arrays)

    def test_known_bad_every_sd_halved_fails_coverage(self):
        """z has sd 2: coverage P(|Z| < 1) = 0.683, below 0.88, in both groups; sharpness 0.5
        passes."""
        verdict = judge(self.scaled_sd(0.5), BLOCK, ["alpha", "beta"], RUNS)
        self.assertEqual(verdict.status, "fail")
        self.assertEqual(failed(verdict), [("coverage", "alpha", None), ("coverage", "beta", None)])

    def test_known_bad_every_sd_doubled_fails_sharpness(self):
        """Every column's sharpness is near 2, above 1.3; coverage near P(|Z| < 4) passes."""
        verdict = judge(self.scaled_sd(2.0), BLOCK, ["alpha", "beta"], RUNS)
        self.assertEqual(verdict.status, "fail")
        self.assertEqual(
            failed(verdict),
            [("sharpness", "alpha", f"c{k}") for k in range(4)]
            + [("sharpness", "beta", f"c{k}") for k in range(2)],
        )

    def test_known_bad_one_overstated_column_beside_a_wide_exact_one(self):
        """Column ``wide`` is exact with sd 100; column ``narrow`` has true sd 1 and predictive sd
        1.5 (sharpness near 1.5, within 4 / sqrt(2000) x 1.5 = 0.134). Only ``narrow`` fails
        sharpness at 1.3; the group's coverage (about (0.9545 + 0.9973) / 2) passes."""
        rng = np.random.default_rng(5)
        true_sd = np.array([100.0, 1.0])
        residual = rng.standard_normal((RUNS, 2)) * true_sd
        result = column_measures(residual, true_sd * [1.0, 1.5], labels=["wide", "narrow"])
        wide, narrow = result.columns
        self.assertLess(abs(wide.sharpness - 1), 4 / math.sqrt(2 * RUNS))
        self.assertLess(abs(narrow.sharpness - 1.5), 1.5 * 4 / math.sqrt(2 * RUNS))
        verdict = judge(result, BLOCK, ["g"], RUNS)
        self.assertEqual(failed(verdict), [("sharpness", "g", "narrow")])

    def test_known_bad_an_absent_or_small_group_and_too_few_runs_fail(self):
        """A fitted group with no usable column (gamma) fails its group clause with 0 pairs; beta
        over its first 99 runs (198 pairs) fails its group clause and is not judged further;
        fewer distinct runs (1000) than ``min_runs`` (1001) fails the runs clause. None is
        skipped."""
        result = measures(self.arrays)
        verdict = judge(result, BLOCK, ["alpha", "beta", "gamma"], RUNS)
        (gamma,) = [c for c in verdict.clauses if c["group"] == "gamma"]
        self.assertEqual((gamma["clause"], gamma["value"], gamma["passed"]), ("group", 0, False))
        self.assertEqual(failed(verdict), [("group", "gamma", None)])
        small = {
            name: (value[:99, 4:] if value.ndim == 2 else value[4:])
            for name, value in self.arrays.items()
        }
        result = compute_measures(control_columns()[4:], **small, cut=3.0)
        verdict = judge(result, BLOCK, ["beta"], 99)
        self.assertEqual(failed(verdict), [("group", "beta", None)])
        self.assertEqual(
            [c["clause"] for c in verdict.clauses], ["group", "false_exclusion", "runs"]
        )
        verdict = judge(
            measures(self.arrays),
            dataclasses.replace(BLOCK, min_runs=RUNS + 1),
            ["alpha", "beta"],
            RUNS,
        )
        self.assertEqual(failed(verdict), [("runs", None, None)])

    def test_a_column_with_too_few_pairs_is_reported_not_judged(self):
        """alpha c0 with values in only 150 runs: its sharpness is in the record, and it has no
        sharpness clause while alpha's other columns have theirs."""
        arrays = dict(self.arrays, Y=self.arrays["Y"].copy())
        arrays["Y"][150:, 0] = math.nan
        result = measures(arrays)
        column = result.as_json()["columns"][0]
        self.assertEqual((column["label"], column["pairs"]), ("c0", 150))
        self.assertIsInstance(column["sharpness"], float)
        verdict = judge(result, BLOCK, ["alpha", "beta"], RUNS)
        judged = [c["column"] for c in verdict.clauses if c["clause"] == "sharpness"]
        self.assertEqual(judged, ["c1", "c2", "c3", "c0", "c1"])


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
    2). Measured: fitted scale 1.0166, coverage 0.9219 and sharpness 0.896; at 1/4 coverage
    0.6172; at 4 sharpness 1.776."""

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


CRITERION = {"coverage_min": 0.9, "false_exclusion_max": 0.05, "sharpness_max": 1.3, "min_runs": 2}
"""A validation criterion for the command tests' fit definitions."""


def strict_json(path):
    """``path`` read as strict JSON (NaN and infinities refused)."""

    def refuse(constant):
        raise ValueError(f"{path}: {constant} is not strict JSON")

    return json.loads(path.read_text(), parse_constant=refuse)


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


def write_gate_record(store, emulator_id, fit, status, held_out_set="b", **changes):
    """A format-2 validation record with the fields the gate reads, for ``fit``, written under the
    fit's directory; ``changes`` replace top-level fields. Returns its path."""
    document = {
        "format_version": 2,
        "emulator": emulator_id,
        "held_out_set": held_out_set,
        "fit_definition": {"identity": fit.identity},
        "verdict": {"status": status, "marginal": False, "clauses": []},
        **changes,
    }
    path = validation.validation_path(store, emulator_id, held_out_set, fit.identity)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document))
    return path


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

    def record_path(self, identity: str, held_out_set: str = "b", fit_path=None):
        """The validation record of emulator ``identity`` on ``held_out_set`` under the fit."""
        fit = load_fit_definition(fit_path or self.fit_path, self.spec)
        return validation.validation_path(self.store, identity, held_out_set, fit.identity)

    def records(self, identity: str) -> list:
        """Every validation record of emulator ``identity``, legacy files included."""
        directory = self.store / EMULATORS / identity
        return sorted(directory.glob("validation*.json")) + sorted(
            (directory / "validation").rglob("*.json")
        )

    def validation_file(self, identity: str):
        return strict_json(self.record_path(identity))


class TestValidateCommand(CommandCase):
    """Both forms, the written file and the printed measures."""

    def check_written(self, identity: str, out: str):
        document = self.validation_file(identity)
        self.assertEqual(document["format_version"], 2)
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
        # frac's snap003 has no held-out value: measured with no pair, so it is missing in frac.
        for group, missing in zip(measures["groups"], (0, 1), strict=True):
            self.assertEqual(
                (group["pairs"], group["missing"], group["usable"]), (1, missing, False)
            )
            self.assertEqual(group["coverage"]["denominator"], 1)
            self.assertEqual(group["sharpness"]["denominator"], 1)
            self.assertIsNone(group["coverage"]["passed"])
            self.assertIsNone(group["coverage"]["interval"])  # one run: no interval
        joint = measures["false_exclusion"]
        self.assertEqual((joint["denominator"], joint["runs_without_value"]), (1, 0))
        self.assertIsNone(joint["passed"])
        labels = [c["label"] for c in measures["columns"]]
        self.assertEqual(sorted(labels), sorted(["[9, 9.1)", "snap004", "snap003"]))
        self.assertEqual(labels[0], "[9, 9.1)")
        snap004 = measures["columns"][labels.index("snap004")]
        self.assertEqual(snap004["sigma_obs"], 0.05)
        self.assertEqual(measures["columns"][0]["sigma_disc"], 0.05)
        self.assertIsInstance(measures["columns"][0]["sharpness"], float)
        # The zero-pair boundary: a dropped column is still reported, with 0 pairs and no sharpness.
        snap003 = measures["columns"][labels.index("snap003")]
        self.assertEqual((snap003["pairs"], snap003["missing"], snap003["sharpness"]), (0, 1, None))
        self.assertIsNone(document["thresholds"])
        self.assertIsNone(document["verdict"])
        self.assertIn(
            "validation verdict: not judged (the fit declares no validation criterion)", out
        )
        self.assertIn("masked columns: declared 5, emulated 3, with real data 2", out)
        self.assertIn("group mf: 1 pairs, 0 missing, not usable (fewer than 200 pairs)", out)
        self.assertIn("group frac: 1 pairs, 1 missing", out)
        self.assertIn("false exclusion (joint over 2 columns, cut 3):", out)
        self.assertIn("dropped frac snap003: no held-out run has a value", out)
        self.assertIn(str(self.record_path(identity)), out)
        self.assertEqual(self.records(identity), [self.record_path(identity)])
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
        assert_approx(document["measures"]["columns"][1]["sharpness"], frac["sharpness"]["value"])

    def test_a_declared_criterion_is_recorded_and_judged(self):
        """With a criterion, the record holds it under ``thresholds`` and a verdict: each group
        has 1 pair, under 200, so both group clauses fail and neither group is judged further (no
        coverage or sharpness clause, though each column's sharpness is recorded); the joint false
        exclusion is judged, and 1 distinct run is below ``min_runs`` 2. Exit 0."""
        identity = self.fitted()
        fit_path = self.write({**cli_fit(), "validation": CRITERION}, "judged.yaml")
        status, out, err = self.main(
            "--emulator", identity, "--validate", "b", "--fit", str(fit_path)
        )
        self.assertEqual(status, 0, err)
        document = strict_json(self.record_path(identity, fit_path=fit_path))
        self.assertEqual(document["thresholds"], CRITERION)
        verdict = document["verdict"]
        self.assertEqual((verdict["status"], verdict["marginal"]), ("fail", False))
        clauses = [(c["clause"], c["group"], c["column"]) for c in verdict["clauses"]]
        self.assertEqual(
            clauses,
            [
                ("group", "mf", None),
                ("group", "frac", None),
                ("false_exclusion", None, None),
                ("runs", None, None),
            ],
        )
        groups, runs = verdict["clauses"][:2], verdict["clauses"][3]
        self.assertEqual(
            [(c["value"], c["threshold"], c["passed"]) for c in groups], [(1, 200, False)] * 2
        )
        self.assertEqual((runs["value"], runs["threshold"], runs["passed"]), (1, 2, False))
        sharpness = {c["label"]: c["sharpness"] for c in document["measures"]["columns"]}
        self.assertIsInstance(sharpness["[9, 9.1)"], float)
        self.assertIsInstance(sharpness["snap004"], float)
        self.assertIsNone(sharpness["snap003"])  # no held-out value: 0 pairs, no clause
        self.assertIn("validation verdict: fail (failed: group mf, group frac", out)
        self.assertIn("runs)", out)

    def test_two_held_out_rows_of_one_run(self):
        """K5 lists b-0000 and b-0001: two held-out rows, one run key. The runs clause counts 1
        distinct run, and the joint false exclusion, over rows that are not independent draws,
        has no interval."""
        write_store_run(
            self.store, K5, [("b", "b-0000"), ("b", "b-0001")], stored_k5(), self.identity
        )
        identity = self.fitted()
        fit_path = self.write({**cli_fit(), "validation": CRITERION}, "judged.yaml")
        status, _, err = self.main(
            "--emulator", identity, "--validate", "b", "--fit", str(fit_path)
        )
        self.assertEqual(status, 0, err)
        document = strict_json(self.record_path(identity, fit_path=fit_path))
        self.assertEqual([r["key"] for r in document["held_out"]["runs"]], [K5, K5])
        joint = document["measures"]["false_exclusion"]
        self.assertEqual(joint["denominator"], 2)
        self.assertIsNone(joint["interval"])
        (runs,) = [c for c in document["verdict"]["clauses"] if c["clause"] == "runs"]
        self.assertEqual(runs["value"], 1)
        (clause,) = [c for c in document["verdict"]["clauses"] if c["clause"] == "false_exclusion"]
        self.assertFalse(clause["marginal"])

    def test_records_are_kept_per_fit_and_apart_from_a_legacy_file(self):
        """A legacy ``validation-b.json`` is neither read nor overwritten (bytes and modification
        time unchanged); validating b under a second fit writes a second record and leaves the
        first one's bytes as they were."""
        identity = self.fitted()
        legacy = self.store / EMULATORS / identity / "validation-b.json"
        legacy.write_text('{"format_version": 1, "not": "read"}\n')
        os.utime(legacy, (1_000_000_000, 1_000_000_000))
        before = (legacy.read_bytes(), legacy.stat().st_mtime_ns)
        status, _, err = self.main(
            "--emulator", identity, "--validate", "b", "--fit", str(self.fit_path)
        )
        self.assertEqual(status, 0, err)
        first = self.record_path(identity)
        first_bytes = first.read_bytes()
        second_fit = self.write({**cli_fit(), "validation": CRITERION}, "second.yaml")
        status, out, err = self.main(
            "--emulator", identity, "--validate", "b", "--fit", str(second_fit)
        )
        self.assertEqual(status, 0, err)
        second = self.record_path(identity, fit_path=second_fit)
        self.assertNotEqual(first, second)
        self.assertEqual(first.read_bytes(), first_bytes)
        self.assertEqual((legacy.read_bytes(), legacy.stat().st_mtime_ns), before)
        self.assertEqual(self.records(identity), sorted([legacy]) + sorted([first, second]))
        self.assertIn("wrote ", out)

    def test_with_a_criterion_nothing_to_validate_is_a_failed_verdict(self):
        """With a criterion, an emulator supporting none of the fit's masked columns, and a held-out
        set with no value in any usable masked column, each write a strict-JSON record whose verdict
        fails on a group clause per fitted group (exit 0); the undefined joint false exclusion is
        null. Without a criterion both are refused (``TestValidateRefusals``)."""
        identity = self.fitted()
        unsupported = fit_raw(
            fit_statistic(
                "mf", {"kind": "table_linear", "column": "sigma_phi"}, {"centres": [9.15, 9.25]}
            )
        )
        fit_path = self.write({**unsupported, "validation": CRITERION}, "unsupported.yaml")
        status, out, err = self.main(
            "--emulator", identity, "--validate", "b", "--fit", str(fit_path)
        )
        self.assertEqual(status, 0, err)
        document = strict_json(self.record_path(identity, fit_path=fit_path))
        verdict = document["verdict"]
        self.assertEqual(verdict["status"], "fail")
        self.assertEqual(
            [(c["clause"], c["group"], c["passed"]) for c in verdict["clauses"]],
            [("group", "mf", False)],
        )
        self.assertEqual(document["masked_columns"]["emulated"], 0)
        self.assertIsNone(document["measures"]["false_exclusion"]["value"])
        self.assertIn("validation verdict: fail (failed: group mf)", out)

        statistics = stored_k5()
        statistics["mf"] = {"counts": [0, 0, 0], "phi": [0.0, 0.0, 0.0]}
        statistics["frac"] = {"n": [0, 0], "above": [0, 0]}
        write_store_run(self.store, K5, [("b", "b-0001")], statistics, self.identity)
        fit_path = self.write({**cli_fit(), "validation": CRITERION}, "judged.yaml")
        status, out, err = self.main(
            "--emulator", identity, "--validate", "b", "--fit", str(fit_path)
        )
        self.assertEqual(status, 0, err)
        document = strict_json(self.record_path(identity, fit_path=fit_path))
        self.assertEqual(document["masked_columns"]["with_real_data"], 0)
        self.assertEqual(
            [(c["clause"], c["group"], c["passed"]) for c in document["verdict"]["clauses"]],
            [("group", "mf", False), ("group", "frac", False)],
        )
        groups = document["measures"]["groups"]
        self.assertEqual([(g["group"], g["pairs"]) for g in groups], [("mf", 0), ("frac", 0)])
        self.assertTrue(all(c["sharpness"] is None for c in document["measures"]["columns"]))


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
        self.assertEqual(self.records(identity), [])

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
        self.assertEqual(self.records(identity), [])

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
        self.assertEqual(self.records(identity), [])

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
        self.assertEqual(self.records(identity), [])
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
        self.assertEqual(self.records(identity), [])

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
        self.assertEqual(self.records(identity), [])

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
        self.assertEqual(self.records(identity), [])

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
        path = self.record_path(identity, "p")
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
        self.assertEqual(self.records(identity), [])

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


class TestEmulatorGate(CommandCase):
    """The gate's states under a fit with and without a criterion, and the records it refuses."""

    EMULATOR = "e" * 64

    def setUp(self):
        super().setUp()
        self.judged = load_fit_definition(
            self.write({**cli_fit(), "validation": CRITERION}, "judged.yaml"), self.spec
        )
        self.second = load_fit_definition(
            self.write({**cli_fit(), "validation": {**CRITERION, "min_runs": 3}}, "second.yaml"),
            self.spec,
        )
        self.lines = []

    def gate(self, fit=None, **options):
        return emulator_gate(
            self.store, self.EMULATOR, fit or self.judged, report=self.lines.append, **options
        )

    def record(self, status, fit=None, held_out_set="b", **changes):
        return write_gate_record(
            self.store, self.EMULATOR, fit or self.judged, status, held_out_set, **changes
        )

    def altered_record(self, changes):
        """A passing record whose top-level fields ``changes`` replace, after it is written."""
        path = self.record("pass")
        path.write_text(json.dumps({**json.loads(path.read_text()), **changes}))
        return path

    def test_a_fit_without_a_block_is_not_judged_and_reads_no_file(self):
        plain = load_fit_definition(self.fit_path, self.spec)
        directory = validation.validation_directory(self.store, self.EMULATOR, plain.identity)
        directory.mkdir(parents=True)
        (directory / "b.json").write_text("not json")
        self.assertEqual(self.gate(plain), {"status": "not judged", "records": []})
        self.assertIn("not judged", self.lines[0])

    def test_a_block_with_no_record_is_refused_naming_the_emulator_and_fit(self):
        with self.assertRaises(ValidationError) as caught:
            self.gate()
        self.assertIn(self.EMULATOR, str(caught.exception))
        self.assertIn(self.judged.identity, str(caught.exception))
        self.assertIn("--validate", str(caught.exception))
        self.assertEqual(self.lines, [])

    def test_a_passing_record_passes_with_its_file_and_sha256(self):
        path = self.record("pass")
        result = self.gate()
        self.assertEqual(result["status"], "passed")
        self.assertNotIn("reason", result)
        [entry] = result["records"]
        self.assertEqual(
            entry,
            {
                "set": "b",
                "file": "b.json",
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                "verdict": "pass",
                "marginal": False,
            },
        )
        self.assertIn(entry["sha256"][:12], self.lines[0])

    def test_the_same_record_with_a_failed_verdict_is_refused(self):
        self.record("fail")
        with self.assertRaises(ValidationError) as caught:
            self.gate()
        self.assertIn("b.json fail", str(caught.exception))
        self.assertIn("--allow-unvalidated", str(caught.exception))

    def test_a_failed_record_beside_a_passing_one_is_refused(self):
        self.record("pass", held_out_set="b")
        self.record("fail", held_out_set="c")
        with self.assertRaises(ValidationError) as caught:
            self.gate()
        self.assertIn("c.json fail", str(caught.exception))
        self.assertIn("b.json pass", str(caught.exception))

    def test_a_passing_record_under_another_fit_does_not_count(self):
        self.record("pass", fit=self.second)
        self.assertEqual(self.gate(self.second)["status"], "passed")
        with self.assertRaises(ValidationError) as caught:
            self.gate()
        self.assertIn(self.judged.identity, str(caught.exception))

    def test_allowing_unvalidated_runs_a_refusal_and_records_why(self):
        none = self.gate(allow_unvalidated=True)
        self.assertEqual(
            (none["status"], none["reason"], none["records"]), ("overridden", "no record", [])
        )
        self.assertIn("OVERRIDDEN", self.lines[0])
        self.record("fail")
        failed = self.gate(allow_unvalidated=True)
        self.assertEqual((failed["status"], failed["reason"]), ("overridden", "a failed record"))
        self.assertEqual([r["verdict"] for r in failed["records"]], ["fail"])

    def test_allowing_unvalidated_beside_a_passing_record_is_passed(self):
        self.record("pass")
        result = self.gate(allow_unvalidated=True)
        self.assertEqual(result["status"], "passed")
        self.assertNotIn("reason", result)

    def test_a_legacy_record_is_not_read_and_not_counted(self):
        legacy = self.store / EMULATORS / self.EMULATOR / "validation-b.json"
        legacy.parent.mkdir(parents=True)
        legacy.write_text('{"format_version": 1, "verdict": {"status": "pass"}}\n')
        before = legacy.read_bytes()
        with self.assertRaises(ValidationError) as caught:
            self.gate()
        self.assertIn("no record", str(caught.exception))
        self.assertEqual(legacy.read_bytes(), before)

    def test_a_record_the_gate_cannot_trust_is_refused_naming_the_file(self):
        other_fit = {"identity": "0" * 64}
        for label, changes in (
            ("format_version", {"format_version": 1}),
            ("emulator", {"emulator": "f" * 64}),
            ("held-out set", {"held_out_set": "other"}),
            ("fit identity", {"fit_definition": other_fit}),
            ("status", {"verdict": {"status": "indeterminate"}}),
            ("no verdict", {"verdict": None}),
            ("marginal", {"verdict": {"status": "pass", "marginal": "false"}}),
            ("NaN", {"measures": {"coverage": math.nan}}),
            ("Infinity", {"measures": {"sharpness": math.inf}}),
        ):
            with self.subTest(label), self.assertRaises(ValidationError) as caught:
                path = self.altered_record(changes)
                self.gate()
            self.assertIn(str(path), str(caught.exception))
        path = self.record("pass")
        path.write_text("not json")
        with self.assertRaises(ValidationError) as caught:
            self.gate()
        self.assertIn(str(path), str(caught.exception))

    def test_a_record_written_by_validate_is_read_by_the_gate(self):
        """The real writer's record under a criterion the tiny held-out set cannot meet is a
        failed verdict, refused; with its status edited to pass it is admitted."""
        identity = self.fitted()
        status, _, err = self.main(
            "--emulator", identity, "--validate", "b", "--fit", str(self.judged.source)
        )
        self.assertEqual(status, 0, err)
        with self.assertRaises(ValidationError):
            emulator_gate(self.store, identity, self.judged, report=self.lines.append)
        path = self.record_path(identity, fit_path=self.judged.source)
        document = json.loads(path.read_text())
        document["verdict"]["status"] = "pass"
        path.write_text(json.dumps(document))
        result = emulator_gate(self.store, identity, self.judged, report=self.lines.append)
        self.assertEqual(result["status"], "passed")

    def test_recorded_verdicts_never_lists_a_record_the_gate_refuses_as_pass(self):
        for label, changes in (
            ("held-out set", {"held_out_set": "other"}),
            ("NaN", {"measures": {"coverage": math.nan}}),
        ):
            with self.subTest(label):
                self.altered_record(changes)
                [line] = recorded_verdicts(self.store, self.EMULATOR)
                self.assertIn("not judged", line)
                self.assertNotIn("pass", line)
        self.record("pass").write_text("not json")
        [line] = recorded_verdicts(self.store, self.EMULATOR)
        self.assertIn("not judged", line)
        self.assertEqual(recorded_verdicts(self.store, "0" * 64), [])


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


if __name__ == "__main__":
    unittest.main()
