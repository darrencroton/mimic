"""Implausibility, the non-implausible region, waves and the ``region`` command.

The functions are shown on synthetic emulators (:class:`FakeEmulator`) whose means and variances
are exact functions of the inputs, with training data and fit definitions built directly, over
test_target_kinds' analytic fixture spec (searched Alpha, log on [0.02, 0.2], and Gamma, linear on
[0, 0.6]; SubSteps a range [10, 50]; the inert coordinate Inert):

* a hand-worked point with three columns, every term of the denominator and the nearest run of
  each column worked out in the test, and the second-largest and one-column rules;
* the columns dropped (not emulated, not supported, no training run with a finite noise
  variance) and counted, and no usable column refused;
* the nearest run found in the searched coordinates only: a point whose SubSteps and inert
  coordinates match another run would pick that run if they counted;
* a disc emulator whose non-implausible set is the disc of radius 0.3 about (0.5, 0.5) in the unit
  square (known-good: its area within the volume fraction's interval, its ranges within one grid
  spacing), and the same emulator with its variance deflated by 100 (known-bad: an empty region
  with the best attainable point and the rule-of-three bound);
* waves drawn from the disc region: every point non-implausible, SubSteps spread over the range,
  the two sets disjoint with the requested sizes, the refusals; and, on test_store's fake Mimic
  root and test spec, both sets run by ``run --set`` and the hold-out set accepted by
  ``emulate --validate``.

The command is shown on test_validation's fixture store (:class:`test_validation.CommandCase`): an
emulator fitted on set ``a`` by ``emulate``, its region written and printed, a previous region's
change, a wave stored and validated on, and every refusal exiting 1.
"""

import ast
import codecs
import contextlib
import dataclasses
import io
import json
import math
import os
import sys
import traceback
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

import numpy as np
from scipy.spatial import cKDTree

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import mimic_bench.cli as cli  # noqa: E402
import mimic_bench.region as region_module  # noqa: E402
import mimic_bench.store_designs as store_designs_module  # noqa: E402
from common import assert_approx, write_proposed_design, write_store_run  # noqa: E402
from mimic_bench.calibration_spec import load_calibration_spec  # noqa: E402
from mimic_bench.component_contracts import ObservedColumn, TargetColumn  # noqa: E402
from mimic_bench.design import SobolDesignError, _from_unit, proposed_design  # noqa: E402
from mimic_bench.fit_definition import (  # noqa: E402
    CheckDefinition,
    FitDefinition,
    FitStatistic,
    load_fit_definition,
)
from mimic_bench.multi_emulator import (  # noqa: E402
    EMULATOR_JSON,
    EMULATORS,
    MultiEmulator,
    Prediction,
    load_emulator,
)
from mimic_bench.region import (  # noqa: E402
    BEST_ATTAINABLE,
    NO_TRAINING_NOISE,
    REGION_JSON,
    REGION_NPZ,
    REGIONS,
    VOLUME_INTERVAL_SCOPE,
    RegionError,
    column_warnings,
    emulator_training,
    implausibility,
    propose_wave,
    read_region,
    read_region_directory,
    region,
    region_change,
    region_document,
    region_npz_bytes,
    usable_columns,
    write_region,
)
from mimic_bench.sensitivity import SensitivityError  # noqa: E402
from mimic_bench.store_designs import store_proposed_design, stored_design
from mimic_bench.store_files import LOCK_NAME, StoreLock, StoreManifest
from mimic_bench.training import (  # noqa: E402
    TrainingData,
    TrainingOptions,
    Unsupported,
    input_names,
    training_data,
)
from mimic_bench.validation import NOT_EMULATED, NOT_SUPPORTED  # noqa: E402
from test_benchmark import BOX, BenchmarkCase  # noqa: E402
from test_store import InProcessStoreCase as FakeMimicCase  # noqa: E402
from test_target_kinds import (  # noqa: E402
    ASSUMED,
    TargetCase,
    analytic_spec_raw,
    fit_raw,
    fit_statistic,
)
from test_training import K0, K1, stored_k0, stored_k1  # noqa: E402
from test_validation import (  # noqa: E402
    CRITERION,
    K5,
    CommandCase,
    cli_fit,
    stored_k5,
    write_gate_record,
)

U_SUBSTEPS_20 = (math.log10(20) - math.log10(10)) / (math.log10(50) - math.log10(10))
"""SubSteps 20's unit coordinate in [10, 50], as the design maps a run's SubSteps: log10(2) /
log10(5) = 0.4306765580733931 (to the rounding of that formula)."""

RADIUS = 0.3
"""The disc emulator's non-implausible radius in the unit square."""


def print_none(_line: str) -> None:
    """A report that prints nothing."""


def column(label: str, statistic: str = "s") -> TargetColumn:
    return TargetColumn(label, statistic, statistic, None, None)


class FakeEmulator:
    """An emulator with exact means and variances: ``mean(X)`` of the full inputs gives every
    column's mean, ``var_emu`` and ``nugget`` are per column (``var_emu`` constant over points).
    It counts and keeps every point it predicts."""

    def __init__(self, inputs, columns, mean, var_emu, nugget, unsupported=()):
        self.inputs = tuple(inputs)
        self.columns = tuple(columns)
        self.unsupported = tuple(Unsupported(c, "sparse", 0.5) for c in unsupported)
        skipped = {(c.statistic, c.label) for c in unsupported}
        self.supported = tuple(
            (c.statistic, c.label) for c in self.columns if (c.statistic, c.label) not in skipped
        )
        self.mean = mean
        self.var_emu = np.asarray(var_emu, dtype=np.float64)
        self.nugget = np.asarray(nugget, dtype=np.float64)
        self.identity = "e" * 64
        self.reducer_set_identity = "r" * 64
        self.predicted = []

    def full_inputs(self, points, conditioned=None):
        return MultiEmulator.full_inputs(self, points, conditioned)

    def predict(self, points, conditioned=None, columns=None):
        full = self.full_inputs(points, conditioned)
        self.predicted.append(full)
        names = [(c.statistic, c.label) for c in self.columns]
        picks = [names.index(tuple(name)) for name in (columns or self.supported)]
        mean = self.mean(full)[:, picks]
        var = np.broadcast_to(self.var_emu[picks], mean.shape).copy()
        return Prediction(tuple(self.columns[k] for k in picks), mean, var, self.nugget[picks])


def training(inputs, X, V, columns) -> TrainingData:
    X = np.asarray(X, dtype=np.float64)
    V = np.asarray(V, dtype=np.float64)
    return TrainingData(
        sets=("fixture",),
        inputs=tuple(inputs),
        X=X,
        Y=np.where(np.isfinite(V), 0.0, np.nan),
        V=V,
        columns=tuple(columns),
        runs=(),
        excluded=(),
        supported=(True,) * len(columns),
        unsupported=(),
        floored=(0,) * len(columns),
        reducer_set_identity="r" * 64,
        code={},
        identity="1" * 64,
    )


def fit(spec, statistics, cut=3.0) -> FitDefinition:
    """A fit definition built directly: ``statistics`` is ``[(name, sigma_disc, [(column, z,
    sigma_obs), ...]), ...]``."""
    entries = tuple(
        FitStatistic(
            name,
            1.0,
            sigma_disc,
            None,
            tuple(c.label for c, _, _ in observed),
            tuple(ObservedColumn(c, z, sigma, {}, None) for c, z, sigma in observed),
            (),
        )
        for name, sigma_disc, observed in statistics
    )
    return FitDefinition(Path("fit.yaml"), "direct", entries, cut, "d" * 64, {}, spec)


class AnalyticCase(TargetCase):
    """test_target_kinds' repository and the analytic fixture spec (inputs u_Alpha, u_Gamma,
    u_SubSteps, u_Inert)."""

    def setUp(self):
        super().setUp()
        self.spec = self.load(analytic_spec_raw())
        self.inputs = input_names(self.spec)
        self.assertEqual(self.inputs, ("u_Alpha", "u_Gamma", "u_SubSteps", "u_Inert"))


# Hand-worked implausibility.

C0, C1, C2 = column("c0"), column("c1"), column("c2", "t")
C3, C4, C5 = column("c3"), column("c4"), column("c5")
"""c0..c3 and c4 (unsupported) are emulated; c5 is not; c3 has no finite training noise."""

POINT = [0.2, 0.2, 1.0, 0.0]
"""The hand-worked point: u_Alpha, u_Gamma 0.2; u_SubSteps 1; u_Inert 0."""

HAND_X = [[0.1, 0.1, 0.0, 0.9], [0.9, 0.9, 1.0, 0.1], [0.5, 0.5, 0.5, 0.5]]
HAND_V = [
    [0.04, np.nan, 0.01, np.nan, 0.5],
    [0.09, 0.16, np.nan, np.nan, 0.5],
    [np.nan, np.nan, 0.25, np.nan, 0.5],
]
"""Three training runs r0, r1, r2 and their noise variances in c0, c1, c2, c3, c4.

From POINT, in the searched coordinates (u_Alpha, u_Gamma): r0 at distance sqrt(0.02) = 0.141,
r1 at sqrt(0.98) = 0.990, r2 at sqrt(0.18) = 0.424. In all four coordinates, r1 is nearest
(sqrt(0.49 + 0.49 + 0 + 0.01) = 0.995 against r0's sqrt(0.01 + 0.01 + 1 + 0.81) = 1.353)."""


class TestHandWorked(AnalyticCase):
    """Means (1, 2.5, 3) and variances var_emu (0.05, 0.04, 0.10), nugget (0.01, 0, 0.05); targets
    z (0, 0.5, 2), sigma_obs (0.1, 0.3, 0.2); sigma_disc 0.2 for statistic s (c0, c1), 0 for t
    (c2). V from the nearest run with a finite V per column: c0 r0 (0.04; r1 is farther), c1 r1
    (0.16; the only finite one), c2 r0 (0.01; r2 is farther):

        c0: |1 - 0|   / sqrt(0.05 + 0.01 + 0.04 + 0.01 + 0.04) = 1 / sqrt(0.15)   = 2.5819888974716
        c1: |2.5-0.5| / sqrt(0.04 + 0    + 0.16 + 0.09 + 0.04) = 2 / sqrt(0.33)   = 3.4815531191140
        c2: |3 - 2|   / sqrt(0.10 + 0.05 + 0.01 + 0.04 + 0)    = 1 / sqrt(0.20)   = 2.2360679774998

    The largest is c1's 3.48 (above the cut 3), the second-largest c0's 2.58: non-implausible by
    the second-largest rule.
    """

    I_EXPECTED = (1 / math.sqrt(0.15), 2 / math.sqrt(0.33), 1 / math.sqrt(0.20))

    def setUp(self):
        super().setUp()
        self.emulator = FakeEmulator(
            self.inputs,
            [C0, C1, C2, C3, C4],
            lambda X: np.tile([1.0, 2.5, 3.0, 0.0, 0.0], (X.shape[0], 1)),
            [0.05, 0.04, 0.10, 0.1, 0.1],
            [0.01, 0.0, 0.05, 0.0, 0.0],
            unsupported=[C4],
        )
        self.training = training(self.inputs, HAND_X, HAND_V, [C0, C1, C2, C3, C4])

    def fit_of(self, *columns):
        targets = {"c0": (0.0, 0.1), "c1": (0.5, 0.3), "c2": (2.0, 0.2)}
        targets.update({"c3": (0.0, 0.1), "c4": (0.0, 0.1), "c5": (0.0, 0.1)})
        s = [(c, *targets[c.label]) for c in columns if c.statistic == "s"]
        t = [(c, *targets[c.label]) for c in columns if c.statistic == "t"]
        statistics = [entry for entry in (("s", 0.2, s), ("t", 0.0, t)) if entry[2]]
        return fit(self.spec, statistics)

    def test_known_good_every_term_and_the_nearest_run(self):
        result = implausibility(self.emulator, self.training, self.fit_of(C0, C1, C2), [POINT])
        for value, expected in zip(result.I[0], self.I_EXPECTED, strict=True):
            assert_approx(value, expected, rel_tol=1e-12)
        self.assertEqual(result.nearest[0].tolist(), [0, 1, 0])
        assert_approx(result.largest[0], 2 / math.sqrt(0.33), rel_tol=1e-12)
        assert_approx(result.second[0], 1 / math.sqrt(0.15), rel_tol=1e-12)
        self.assertEqual((result.largest_column[0], result.second_column[0]), (1, 0))
        self.assertIn("approximation", result.note)

    def test_the_one_column_rule(self):
        """With c1 alone, its I (3.48) is both the largest and the second-largest: implausible."""
        result = implausibility(self.emulator, self.training, self.fit_of(C1), [POINT])
        assert_approx(result.largest[0], 2 / math.sqrt(0.33), rel_tol=1e-12)
        assert_approx(result.second[0], 2 / math.sqrt(0.33), rel_tol=1e-12)
        self.assertEqual((result.largest_column[0], result.second_column[0]), (0, 0))

    def test_two_columns_pass_a_point_matching_one_and_warn_with_fewer_than_three(self):
        """With c0 and c1 alone the second-largest of two I is the smaller: c1's 3.48 is above the
        cut 3 but c0's 2.58 is the second-largest, so the point is non-implausible. Two usable
        columns and one each give one warning naming the count; three give none."""
        two = self.fit_of(C0, C1)
        result = implausibility(self.emulator, self.training, two, [POINT])
        assert_approx(result.second[0], 1 / math.sqrt(0.15), rel_tol=1e-12)
        self.assertLess(result.second[0], two.implausibility_cut)
        self.assertGreater(result.largest[0], two.implausibility_cut)
        for chosen, count in (((C0, C1), 2), ((C1,), 1), ((C0, C1, C2), 3)):
            columns = usable_columns(self.fit_of(*chosen), self.emulator, self.training)
            warnings = column_warnings(columns)
            self.assertEqual(len(warnings), 1 if count < 3 else 0)
            for warning in warnings:
                self.assertIn(f"only {count} usable", warning)

    def test_known_bad_the_inert_coordinate_and_substeps_do_not_choose_the_run(self):
        """Counted in the distance, SubSteps and the inert coordinate would make r1 nearest for c0
        (V 0.09, I = 1 / sqrt(0.20) = 2.236); the searched coordinates keep r0 (V 0.04, 2.582).
        Moving only the point's SubSteps and inert coordinates changes nothing."""
        all_four = cKDTree(np.asarray(HAND_X)[:2]).query(POINT)[1]
        self.assertEqual(all_four, 1)
        fit_ = self.fit_of(C0, C1, C2)
        for substeps, inert in ((1.0, 0.0), (0.0, 0.9), (0.5, 0.5)):
            moved = [0.2, 0.2, substeps, inert]
            result = implausibility(self.emulator, self.training, fit_, [moved])
            self.assertEqual(result.nearest[0].tolist(), [0, 1, 0])
            assert_approx(result.I[0, 0], 1 / math.sqrt(0.15), rel_tol=1e-12)

    def test_columns_dropped_and_counted(self):
        """c3 (no training run with a finite V), c4 (unsupported) and c5 (not emulated) are dropped
        with their reasons: declared 6, emulated 4 (c0..c3), usable 3."""
        columns = usable_columns(self.fit_of(C0, C1, C3, C4, C5, C2), self.emulator, self.training)
        self.assertEqual([c.column.label for c in columns.columns], ["c0", "c1", "c2"])
        self.assertEqual(
            [(d.label, d.reason) for d in columns.dropped],
            [
                ("c3", NO_TRAINING_NOISE),
                ("c4", f"{NOT_SUPPORTED} (sparse)"),
                ("c5", NOT_EMULATED),
            ],
        )
        self.assertEqual((columns.declared, columns.emulated, columns.usable), (6, 4, 3))

    def test_known_bad_no_usable_column_is_refused(self):
        with self.assertRaisesRegex(RegionError, "none of the fit definition's 3 masked"):
            usable_columns(self.fit_of(C3, C4, C5), self.emulator, self.training)
        with self.assertRaises(RegionError):
            implausibility(self.emulator, self.training, self.fit_of(C3, C4, C5), [POINT])


# The disc region.


class TestOneSidedImplausibility(AnalyticCase):
    """c0's emulator mean is the point's u_Alpha (target 0.5, sigma_obs 0.1, sigma_disc 0.2); c2's
    is 3 (target 2, statistic t, two-sided). With ``upper`` on statistic s, c0's I is 0 where
    the mean is at or under the target and the two-sided I above it; c2's never changes."""

    ALPHAS = np.linspace(0.0, 1.0, 11)

    def setUp(self):
        super().setUp()
        self.emulator = FakeEmulator(
            self.inputs,
            [C0, C2],
            lambda X: np.column_stack([X[:, 0], np.full(X.shape[0], 3.0)]),
            [0.05, 0.10],
            [0.01, 0.05],
        )
        self.training = training(self.inputs, HAND_X, np.asarray(HAND_V)[:, [0, 2]], [C0, C2])
        self.X = [[alpha, 0.2, 1.0, 0.0] for alpha in self.ALPHAS]

    def fit_of(self, sense):
        two_sided = fit(self.spec, [("s", 0.2, [(C0, 0.5, 0.1)]), ("t", 0.0, [(C2, 2.0, 0.2)])])
        first, second = two_sided.statistics
        return dataclasses.replace(
            two_sided, statistics=(dataclasses.replace(first, sense=sense), second)
        )

    def test_known_good_an_upper_limit_is_never_above_the_two_sided_I(self):
        two = implausibility(self.emulator, self.training, self.fit_of("two_sided"), self.X).I
        upper = implausibility(self.emulator, self.training, self.fit_of("upper"), self.X).I
        under = self.ALPHAS < 0.5
        self.assertTrue(np.all(upper <= two))
        self.assertTrue(np.all(upper[under, 0] < two[under, 0]))
        np.testing.assert_array_equal(upper[under, 0], 0.0)
        np.testing.assert_array_equal(upper[~under, 0], two[~under, 0])
        np.testing.assert_array_equal(upper[:, 1], two[:, 1])
        assert_approx(two[0, 0], 0.5 / math.sqrt(0.15), rel_tol=1e-12)

    def test_the_region_columns_carry_the_sense_of_a_limit_only(self):
        for sense, expected in (("upper", ["upper", None]), ("two_sided", [None, None])):
            with self.subTest(sense=sense):
                columns = usable_columns(self.fit_of(sense), self.emulator, self.training)
                self.assertEqual([c.get("sense") for c in columns.as_json()["columns"]], expected)


def write_result(spec, fit_, emulator, data, result, name):
    """Write ``result`` to ``<store>/regions/<name>/`` (holding the store lock); return the region
    carrying its file and SHA-256."""
    npz = region_npz_bytes(result)
    document = region_document(
        result, spec, fit_, emulator, data, {"status": "not judged", "records": []}, "0" * 64, 0.0
    )
    Path(spec.store).mkdir(parents=True, exist_ok=True)
    with StoreLock(spec.store):
        path, digest = write_region(Path(spec.store) / REGIONS / name, document, npz)
    return replace(result, path=path, sha256=digest)


def disc_mean(X: np.ndarray) -> np.ndarray:
    """Two equal columns, 1 + 2 r^2 / R^2 with r the distance from (0.5, 0.5) in (u_Alpha,
    u_Gamma): with z = 0 and a total variance of 1, I < 3 exactly inside the disc of radius R."""
    r2 = (X[:, 0] - 0.5) ** 2 + (X[:, 1] - 0.5) ** 2
    value = 1.0 + 2.0 * r2 / RADIUS**2
    return np.column_stack([value, value])


class DiscCase(AnalyticCase):
    """The disc emulator: var_emu 1, nugget 0, every training V 1e-10 (the floor), sigma_obs and
    sigma_disc 0, so the denominator is sqrt(1 + 1e-10), which moves the disc's edge by a relative
    7.5e-11 (negligible)."""

    N = 2**14

    def setUp(self):
        super().setUp()
        self.columns = [column("d0"), column("d1")]
        self.training = training(
            self.inputs,
            [[0.1, 0.2, 0.3, 0.4], [0.6, 0.5, 0.2, 0.7], [0.9, 0.8, 0.9, 0.1]],
            np.full((3, 2), 1e-10),
            self.columns,
        )
        self.fit = fit(self.spec, [("s", 0.0, [(c, 0.0, 0.0) for c in self.columns])])

    def emulator(self, var_emu=1.0):
        return FakeEmulator(self.inputs, self.columns, disc_mean, [var_emu] * 2, [0.0, 0.0])

    def disc(self, var_emu=1.0, n=None):
        emulator = self.emulator(var_emu)
        result = region(emulator, self.training, self.fit, n or self.N, 7, 20, 0.25)
        return emulator, result

    def written(self, result, emulator, name="disc"):
        """``result`` written to the spec's store; the returned region carries its file."""
        return write_result(self.spec, self.fit, emulator, self.training, result, name)


class TestDiscRegion(DiscCase):
    """Known-good: the disc's area pi R^2 = pi 0.09 = 0.2827433388 within the volume fraction's
    95% interval, each range [0.5 - R, 0.5 + R] = [0.2, 0.8] within one grid spacing (0.05)."""

    def setUp(self):
        super().setUp()
        self.fit = replace(self.fit, source=self.write({}, "fit.yaml"))
        self.emulator_, self.result = self.disc()

    def test_known_good_volume_ranges_and_box(self):
        result = self.result
        area = math.pi * RADIUS**2
        low, high = result.interval
        self.assertTrue(low <= area <= high, (low, area, high))
        self.assertAlmostEqual(result.fraction, area, delta=0.01)
        self.assertEqual(result.count, int(result.non_implausible.sum()))
        self.assertEqual(result.names, ("Alpha", "Gamma"))
        for entry, parameter in zip(result.ranges, self.spec.parameters.searched, strict=True):
            self.assertLess(abs(entry.unit[0] - 0.2), 1 / 20)
            self.assertLess(abs(entry.unit[1] - 0.8), 1 / 20)
            for unit, physical in zip(entry.unit, entry.physical, strict=True):
                assert_approx(physical, _from_unit(unit, parameter.range, parameter.scale))
        alpha, gamma = result.ranges
        # Alpha is log: its scale coordinate is log10 of the value; Gamma is linear.
        assert_approx(alpha.scale_coordinate[0], math.log10(alpha.physical[0]), rel_tol=1e-12)
        self.assertEqual(gamma.scale_coordinate, gamma.physical)
        # Every non-implausible point lies inside the disc (to the 7.5e-11 shift), every other
        # point outside it.
        r = np.hypot(result.points[:, 0] - 0.5, result.points[:, 1] - 0.5)
        np.testing.assert_array_equal(result.non_implausible, r < RADIUS * (1 + 1e-9))

    def test_conditioning_and_one_prediction_per_point(self):
        """Every point predicted had u_SubSteps at SubSteps 20's unit value and u_Inert 0.25; the
        sample's n points and the shipped point were each predicted once."""
        predicted = np.vstack(self.emulator_.predicted)
        self.assertEqual(predicted.shape[0], self.N + 1)
        np.testing.assert_array_equal(predicted[:, 2], U_SUBSTEPS_20)
        np.testing.assert_array_equal(predicted[:, 3], 0.25)
        self.assertEqual(self.result.substeps, 20)
        self.assertEqual(self.result.conditioned, {"u_SubSteps": U_SUBSTEPS_20, "u_Inert": 0.25})

    def test_projection_grid(self):
        """The cell [0.5, 0.55)^2 lies inside the disc (fraction 1), the corner cell [0, 0.05)^2
        outside it (0); every cell holds sample points, n in all."""
        fraction = self.result.grid_fraction
        self.assertEqual(self.result.pairs, ((0, 1),))
        self.assertEqual(fraction.shape, (1, 20, 20))
        self.assertEqual((fraction[0, 10, 10], fraction[0, 0, 0]), (1.0, 0.0))
        self.assertEqual(int(self.result.grid_points.sum()), self.N)
        self.assertEqual(int(self.result.grid_inside.sum()), self.result.count)

    def test_the_shipped_point(self):
        """Alpha 0.05 is u = log10(0.05 / 0.02) / log10(0.2 / 0.02) = log10(2.5) = 0.39794; Gamma
        0 is u = 0. r^2 = (0.39794 - 0.5)^2 + 0.25 = 0.2604162; I = 1 + 2 r^2 / 0.09 = 6.787028
        (over sqrt(1 + 1e-10)): implausible, in both columns."""
        shipped = self.result.shipped
        u = math.log10(2.5)
        r2 = (u - 0.5) ** 2 + 0.25
        expected = (1 + 2 * r2 / 0.09) / math.sqrt(1 + 1e-10)
        assert_approx(shipped.unit[0], u, rel_tol=1e-12)
        self.assertEqual((shipped.unit[1], shipped.physical), (0.0, (0.05, 0.0)))
        for value in (*shipped.I, shipped.largest, shipped.second):
            assert_approx(value, expected, rel_tol=1e-12)
        self.assertFalse(shipped.non_implausible)
        self.assertIsNone(self.result.best)

    def test_the_written_files_record_their_identities(self):
        result = self.written(self.result, self.emulator_)
        document, data = read_region(result.path)
        self.assertEqual(region_module.sha256_bytes(data), result.sha256)
        self.assertEqual(document["volume"]["non_implausible"], result.count)
        self.assertEqual(document["masked_columns"]["usable"], 2)
        self.assertEqual(
            document["settings"], {"n": self.N, "seed": 7, "substeps": 20, "inert": 0.25}
        )
        self.assertEqual(document["fit_definition"]["identity"], "d" * 64)
        self.assertEqual(document["emulator"], "e" * 64)
        self.assertEqual(document["training"]["identity"], "1" * 64)
        self.assertIn("approximation", document["noise_approximation"])
        arrays = np.load(result.path.parent / REGION_NPZ)
        np.testing.assert_array_equal(arrays["second_largest"], result.second)
        self.assertEqual(arrays["grid_fraction"].shape, (1, 20, 20))


class TestDeflatedVariance(DiscCase):
    """Known-bad: var_emu deflated by 100 (to 0.01) makes the denominator sqrt(0.01 + 1e-10) =
    0.1, so the smallest I, at the disc's centre, is 1 / 0.1 = 10: no point is non-implausible."""

    def test_known_bad_an_empty_region_and_the_best_attainable_point(self):
        _, result = self.disc(var_emu=0.01)
        self.assertEqual((result.count, result.fraction, result.ranges), (0, 0.0, None))
        self.assertEqual(result.interval[0], 0.0)
        best = result.best
        self.assertEqual(best.label, BEST_ATTAINABLE)
        self.assertEqual(result.rule_of_three, 3 / self.N)
        self.assertGreaterEqual(best.second, 10.0 - 1e-6)
        self.assertLess(best.second, 10.5)  # a sample point near the centre
        self.assertEqual(best.second, float(result.second.min()))
        self.assertTrue(np.all(np.isnan(result.grid_fraction) | (result.grid_fraction == 0)))


class TestRefusedSettings(DiscCase):
    def test_settings_out_of_range(self):
        emulator = self.emulator()
        for n, seed, inert, fragment in (
            (100, 0, 0.5, "power of two"),
            (1, 0, 0.5, "power of two"),
            (64, -1, 0.5, "seed"),
            (64, 2**32, 0.5, "seed"),
            (64, 0, 1.5, "inert"),
            (64, 0, float("nan"), "inert"),
        ):
            with self.assertRaisesRegex(RegionError, fragment):
                region(emulator, self.training, self.fit, n, seed, 20, inert)


# Waves.


class TestProposeWave(DiscCase):
    """Waves from the disc region at SubSteps 20."""

    def setUp(self):
        super().setUp()
        self.fit = replace(self.fit, source=self.write({}, "fit.yaml"))
        Path(self.spec.store).mkdir(parents=True, exist_ok=True)
        self.emulator_, result = self.disc(n=1024)
        self.result = self.written(result, self.emulator_)

    def propose(self, result, name="w1", runs=6, holdout=4, seed=3):
        with StoreLock(self.spec.store):
            return propose_wave(
                self.spec, self.spec.store, result, name, runs, holdout, seed, lambda _: None
            )

    def searched(self, design):
        return [(row.value("u_Alpha"), row.value("u_Gamma")) for row in design.rows]

    def test_known_good_points_inside_substeps_spread_sets_disjoint(self):
        train, holdout = self.propose(self.result)
        self.assertEqual((train.set_name, holdout.set_name), ("w1", "w1-holdout"))
        self.assertEqual((len(train.rows), len(holdout.rows)), (6, 4))
        a, b = self.searched(train), self.searched(holdout)
        self.assertFalse(set(a) & set(b))
        self.assertEqual(len(set(a + b)), 10)
        # Each point is non-implausible at the region's SubSteps and inert coordinate.
        X = [[ua, ug, U_SUBSTEPS_20, 0.25] for ua, ug in a + b]
        result = implausibility(self.emulator_, self.training, self.fit, X)
        self.assertTrue(np.all(result.second < 3.0), result.second)
        # The SubSteps column spreads over the spec's range [10, 50].
        substeps = [row.value("SubSteps") for row in train.rows + holdout.rows]
        self.assertGreater(len(set(substeps)), 1)
        self.assertTrue(all(10 <= value <= 50 for value in substeps))
        for name in ("w1", "w1-holdout"):
            record = json.loads((Path(self.spec.store) / "designs" / f"{name}.json").read_text())
            provenance = record["provenance"]
            self.assertEqual(provenance["source"], str(self.result.path))
            self.assertEqual(provenance["sha256"], self.result.sha256)
            self.assertEqual(provenance["settings"]["judged_at_substeps"], 20)
            self.assertEqual(record["mapping"], 2)  # a wave's sets take the current mapping
            stored = stored_design(self.spec, self.spec.store, name)
            self.assertEqual((stored.set_name, stored.mapping), (name, 2))

    def test_the_same_seed_gives_the_same_wave_another_seed_another(self):
        first = self.propose(self.result)
        again = self.propose(self.result)  # stored already, unchanged: accepted
        self.assertEqual(self.searched(first[0]), self.searched(again[0]))
        other = self.propose(self.result, name="w2", seed=4)
        self.assertNotEqual(self.searched(first[0]), self.searched(other[0]))

    def test_known_bad_a_written_region_is_never_replaced(self):
        """Writing a region into a directory that holds one is refused, the file byte-unchanged
        (plan decision D1: a wave's provenance holds its SHA-256)."""
        before = self.result.path.read_bytes()
        with self.assertRaisesRegex(RegionError, "already written"):
            self.written(self.result, self.emulator_)
        self.assertEqual(self.result.path.read_bytes(), before)

    def test_known_bad_a_holdout_name_holding_another_set_stores_neither(self):
        """w1-holdout already holds another set: the wave is refused before either set is stored,
        so w1 is not stored either (never half a wave)."""
        with StoreLock(self.spec.store):
            design = proposed_design(self.spec, "w1-holdout", [[0.5, 0.5, 0.5]], 9)
            store_proposed_design(self.spec, "w1-holdout", design, {"source": "x"}, print_none)
        with self.assertRaisesRegex(SobolDesignError, "a different proposed set is already"):
            self.propose(self.result)
        designs = Path(self.spec.store) / "designs"
        self.assertEqual(
            sorted(p.name for p in designs.iterdir()), ["w1-holdout.csv", "w1-holdout.json"]
        )

    def test_known_bad_refusals(self):
        _, empty = self.disc(var_emu=0.01, n=1024)
        empty = self.written(empty, self.emulator_, "empty")
        with self.assertRaisesRegex(RegionError, "the region is empty"):
            self.propose(empty)
        with self.assertRaisesRegex(RegionError, "fewer than the"):
            self.propose(self.result, runs=self.result.count, holdout=1)
        with self.assertRaisesRegex(RegionError, "written region"):
            self.propose(replace(self.result, path=None, sha256=None))
        with self.assertRaisesRegex(RegionError, "positive integer"):
            self.propose(self.result, holdout=0)
        # A Region whose recorded SHA-256 is not its file's (stale), or whose file is gone.
        with self.assertRaisesRegex(RegionError, "not the one this region wrote"):
            self.propose(replace(self.result, sha256="0" * 64))
        missing = self.result.path.parent / "missing.json"
        with self.assertRaisesRegex(RegionError, "the region file is unreadable"):
            self.propose(replace(self.result, path=missing))
        self.assertFalse((Path(self.spec.store) / "designs").exists())


class TestOneStoreRefusal(DiscCase):
    """R5: a wave's proposed-set refusals are the store's own, raised once, from the store."""

    def setUp(self):
        super().setUp()
        Path(self.spec.store).mkdir(parents=True, exist_ok=True)
        self.design = proposed_design(self.spec, "w1", [[0.5, 0.5, 0.5]], 9)

    def test_region_uses_no_private_store_name(self):
        tree = ast.parse(Path(region_module.__file__).read_text())
        imported = [
            alias.name
            for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom) and node.module == "mimic_bench.store_designs"
            for alias in node.names
        ]
        self.assertIn("check_proposed_set", imported)
        self.assertEqual([name for name in imported if name.startswith("_")], [])
        attributes = [
            node.attr
            for node in ast.walk(tree)
            if isinstance(node, ast.Attribute) and node.attr.startswith("_store")
        ]
        self.assertEqual(attributes, [])

    def checked(self, provenance):
        """check_storable on the design, counting the store's check and returning the refusal."""
        counted = mock.Mock(wraps=store_designs_module.check_proposed_set)
        with mock.patch.object(region_module, "check_proposed_set", counted):
            with StoreLock(self.spec.store):
                try:
                    region_module.check_storable(self.spec, self.design, provenance)
                except SobolDesignError as exc:
                    return counted, exc
        return counted, None

    def test_known_good_a_storable_set_passes_once_writing_nothing(self):
        counted, refusal = self.checked({"source": "x"})
        self.assertIsNone(refusal)
        self.assertEqual(counted.call_count, 1)
        self.assertFalse((Path(self.spec.store) / "designs").exists())

    def test_known_bad_a_refusal_raised_once_from_the_store(self):
        """Provenance that canonical JSON cannot write (a NaN): the refusal through the region's
        check is raised in store_designs.py, by the one store check, called once, and is the message
        store_proposed_design gives for the same set; nothing is written."""
        counted, refusal = self.checked({"source": "x", "value": math.nan})
        self.assertIsNotNone(refusal)
        self.assertEqual(counted.call_count, 1)
        frames = traceback.extract_tb(refusal.__traceback__)
        self.assertEqual(Path(frames[-1].filename).name, "store_designs.py")
        self.assertIn("check_proposed_set", [frame.name for frame in frames])
        with StoreLock(self.spec.store):
            with self.assertRaises(SobolDesignError) as caught:
                store_proposed_design(
                    self.spec, "w1", self.design, {"source": "x", "value": math.nan}, print_none
                )
        self.assertEqual(str(caught.exception), str(refusal))
        self.assertFalse((Path(self.spec.store) / "designs").exists())


class TestCheckDefinitionRefused(DiscCase):
    """R12 through the Python API: region, implausibility and usable_columns refuse a check
    definition (RegionError), naming the type found; the known-good is the same call with the fit
    definition (TestDiscRegion)."""

    def test_known_bad_a_check_definition_is_refused_by_name(self):
        check = CheckDefinition(Path("held.yaml"), "held", (), "c" * 64, {}, self.spec)
        emulator = self.emulator()
        calls = (
            ("a region", lambda: region(emulator, self.training, check, 64, 7, 20, 0.25)),
            ("the implausibility", lambda: implausibility(emulator, self.training, check, [POINT])),
            ("the usable columns", lambda: usable_columns(check, emulator, self.training)),
        )
        for what, call in calls:
            with self.subTest(what=what):
                with self.assertRaises(RegionError) as caught:
                    call()
                message = str(caught.exception)
                self.assertIn(f"{what} needs a fit definition, found a CheckDefinition", message)
                self.assertIn("'held' (held.yaml)", message)
        self.assertEqual(emulator.predicted, [])
        region(emulator, self.training, self.fit, 64, 7, 20, 0.25)  # the known-good


class TestWithoutSubStepsInput(TargetCase):
    """A spec with a fixed SubSteps, and one without ``substeps`` (SubSteps held at the template's
    value): the emulator has no ``u_SubSteps`` input, the region is at that one value (a requested
    ``--substeps`` refused), and a wave's SubSteps is the constant (fixed) or absent (held)."""

    def case(self, raw):
        spec = self.load(raw)
        inputs = input_names(spec)
        self.assertEqual(inputs, ("u_Alpha", "u_Gamma", "u_Inert"))
        columns = [column("d0"), column("d1")]
        emulator = FakeEmulator(inputs, columns, disc_mean, [1.0, 1.0], [0.0, 0.0])
        data = training(inputs, [[0.1, 0.2, 0.4], [0.6, 0.5, 0.7]], np.full((2, 2), 1e-10), columns)
        fit_ = fit(spec, [("s", 0.0, [(c, 0.0, 0.0) for c in columns])])
        return spec, emulator, data, replace(fit_, source=self.write({}, "fit.yaml"))

    def check(self, raw, substeps):
        """The region at ``substeps``, conditioned on the inert coordinate alone, the disc's area
        within its interval, and a wave of 3 + 2 non-implausible points; return the wave's rows."""
        spec, emulator, data, fit_ = self.case(raw)
        result = region(emulator, data, fit_, 1024, 0, None, 0.5)
        self.assertEqual((result.substeps, dict(result.conditioned)), (substeps, {"u_Inert": 0.5}))
        np.testing.assert_array_equal(np.vstack(emulator.predicted)[:, 2], 0.5)
        low, high = result.interval
        self.assertTrue(low <= math.pi * RADIUS**2 <= high, (low, high))
        with self.assertRaisesRegex(SensitivityError, "has no u_SubSteps input"):
            region(emulator, data, fit_, 1024, 0, substeps, 0.5)
        written = write_result(spec, fit_, emulator, data, result, "r")
        with StoreLock(spec.store):
            train, holdout = propose_wave(spec, spec.store, written, "w", 3, 2, 1, print_none)
        rows = train.rows + holdout.rows
        self.assertNotIn("u_SubSteps_drawn", train.columns)
        X = [[row.value("u_Alpha"), row.value("u_Gamma"), 0.5] for row in rows]
        self.assertTrue(np.all(implausibility(emulator, data, fit_, X).second < 3.0))
        return train.columns, rows

    def test_a_fixed_substeps(self):
        raw = analytic_spec_raw()
        raw["substeps"] = {"fixed": 20}
        columns, rows = self.check(raw, 20)
        self.assertIn("SubSteps", columns)
        self.assertEqual({row.value("SubSteps") for row in rows}, {20})

    def test_substeps_held_at_the_templates_value(self):
        raw = analytic_spec_raw()
        del raw["substeps"]
        template = self.root / "models" / "fixmodel" / "input" / "run.yaml"
        template.write_text(template.read_text() + "SubSteps: 25\n")
        columns, _ = self.check(raw, 25)
        self.assertFalse(any("SubSteps" in name for name in columns))


class TestWaveRuns(FakeMimicCase):
    """On test_store's fake Mimic root and test spec: a wave from a disc region over the spec's
    searched parameters (in its first two), both sets run by ``run --set``, and the hold-out set
    accepted by ``emulate --validate`` for an emulator trained on ``test`` and the wave."""

    def test_both_sets_run_and_the_holdout_validates(self):
        spec = self.spec()
        inputs = input_names(spec)
        columns = [column("d0"), column("d1")]
        emulator = FakeEmulator(inputs, columns, disc_mean, [1.0, 1.0], [0.0, 0.0])
        X = np.full((2, len(inputs)), 0.5)
        data = training(inputs, X, np.full((2, 2), 1e-10), columns)
        fit_path = self.base / "fit.yaml"
        fit_path.write_text("{}\n")
        fit_ = replace(fit(spec, [("s", 0.0, [(c, 0.0, 0.0) for c in columns])]), source=fit_path)
        result = region(emulator, data, fit_, 1024, 0, None, 0.5)
        self.assertEqual(result.substeps, 10)  # the template's SubSteps
        self.assertGreater(result.count, 5)
        self.store.mkdir(parents=True, exist_ok=True)
        document = region_document(
            result,
            spec,
            fit_,
            emulator,
            data,
            {"status": "not judged", "records": []},
            "0" * 64,
            0.0,
        )
        with StoreLock(self.store):
            path, digest = write_region(
                self.store / REGIONS / "disc", document, region_npz_bytes(result)
            )
            propose_wave(
                spec,
                self.store,
                replace(result, path=path, sha256=digest),
                "w",
                3,
                2,
                0,
                lambda _: None,
            )
            StoreManifest(self.store).write()
        for name, rows in (("test", 2), ("w", 3), ("w-holdout", 2)):
            status, out, err = self.command(set_name=name)
            self.assertEqual(status, 0, err)
            self.assertIn(f"sets {name}: {rows} rows", out)
        self.assertEqual(self.runs_logged(), 7)
        validation_fit = self.base / "smf-fit.yaml"
        validation_fit.write_text(
            "name: smf\n"
            "statistics:\n"
            "  - name: smf_z0\n"
            "    weight: 1\n"
            "    sigma_disc: 0\n"
            "    error_model: {kind: table_linear, column: sigma_phi}\n"
            "    mask: {centres: [9.05, 9.15, 9.25, 9.35, 9.45, 9.55, 9.65, 9.75, 9.85, 9.95]}\n"
            "implausibility_cut: 3\n"
        )
        arguments = ["emulate", "--spec", str(self.spec_path), "--train", "test,w"]
        arguments += ["--restarts", "0", "--validate", "w-holdout", "--fit", str(validation_fit)]
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(cli, "REPO_ROOT", self.root):
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                status = cli.main(arguments)
        self.assertEqual(status, 0, err.getvalue())
        self.assertIn("on held-out set 'w-holdout'", out.getvalue())


# The change between waves.


def change_document(fraction, interval=(0.1, 0.3), fit_identity="f" * 64, substeps=20):
    return {
        "format_version": 1,
        "fit_definition": {"identity": fit_identity},
        "settings": {"substeps": substeps},
        "volume": {
            "fraction": fraction,
            "interval": list(interval),
            "non_implausible": round(fraction * 1024),
            "sample": 1024,
        },
    }


class TestVolumeInterval(unittest.TestCase):
    """The volume fraction's interval (:func:`region._interval`, two-sided exact Clopper-Pearson at
    :data:`region.CONFIDENCE` 0.95, so alpha / 2 = 0.025 in each tail), at the two counts where it
    has a closed form. With 0 of n the lower bound is 0 and the upper p solves P(X = 0) = (1 -
    p)^n = 0.025, so p = 1 - 0.025^(1/n); with n of n the upper bound is 1 and the lower p solves
    P(X = n) = p^n = 0.025, so p = 0.025^(1/n). For n = 256: 0.025^(1/256) = exp(ln 0.025 / 256) =
    exp(-3.6888794541 / 256) = exp(-0.0144096854) = 0.98569364, so the zero count's upper bound
    is 0.01430636 and the full count's lower bound 0.98569364."""

    N = 256

    def test_known_good_the_closed_forms_at_0_and_n_of_256(self):
        self.assertEqual(region_module.CONFIDENCE, 0.95)
        upper = 1 - 0.025 ** (1 / 256)
        lower = 0.025 ** (1 / 256)
        assert_approx(upper, 0.01430636, abs_tol=1e-8)
        assert_approx(lower, 0.98569364, abs_tol=1e-8)
        zero_low, zero_high = region_module._interval(0, self.N)
        full_low, full_high = region_module._interval(self.N, self.N)
        self.assertEqual((zero_low, full_high), (0.0, 1.0))
        self.assertLessEqual(abs(zero_high - upper), 1e-12)
        self.assertLessEqual(abs(full_low - lower), 1e-12)

    def test_known_bad_the_zero_count_upper_bound_is_not_walds(self):
        """A Wald interval, p_hat +- 1.96 sqrt(p_hat (1 - p_hat) / n), collapses to (0, 0) at a
        zero count (and to (1, 1) at a full one): the exact interval does not."""
        p_hat = 0.0
        half = 1.96 * math.sqrt(p_hat * (1 - p_hat) / self.N)
        wald = (p_hat - half, p_hat + half)
        self.assertEqual(wald, (0.0, 0.0))
        _, zero_high = region_module._interval(0, self.N)
        self.assertNotEqual(zero_high, wald[1])
        self.assertGreater(zero_high, 0.01)
        full_low, _ = region_module._interval(self.N, self.N)
        self.assertLess(full_low, 0.99)


class TestRegionChange(unittest.TestCase):
    def test_known_good_relative_change(self):
        """0.2 to 0.25: (0.25 - 0.2) / 0.2 = +0.25, beside both intervals."""
        change = region_change(change_document(0.2), change_document(0.25, (0.2, 0.3)))
        assert_approx(change.relative, 0.25, rel_tol=1e-12)
        self.assertEqual(
            (change.previous_interval, change.current_interval), ((0.1, 0.3), (0.2, 0.3))
        )
        self.assertIsNone(change.note)

    def test_the_stop_rule_is_strict_and_not_met_when_undefined(self):
        """Rule 0.125 (exact in binary, so 0.5 to 0.5625 is a change of exactly 0.125): +0.04 is
        met; +0.25, -0.25, exactly 0.125 and an undefined change are not; no rule gives None."""
        cases = ((0.5, 0.52, True), (0.5, 0.625, False), (0.5, 0.375, False), (0.5, 0.5625, False))
        exact = region_change(change_document(0.625), change_document(0.6875), stop_below=0.1)
        self.assertEqual((exact.relative, exact.stop_met), (0.1, False))
        for previous, current, met in cases:
            with self.subTest(previous=previous, current=current):
                change = region_change(
                    change_document(previous), change_document(current), stop_below=0.125
                )
                self.assertEqual((change.stop_below, change.stop_met), (0.125, met))
                self.assertEqual(change.as_json()["stop_met"], met)
        change = region_change(change_document(0.0), change_document(0.1), stop_below=0.125)
        self.assertEqual((change.relative, change.stop_met), (None, False))
        change = region_change(change_document(0.5), change_document(0.52))
        self.assertEqual((change.stop_below, change.stop_met), (None, None))

    def test_known_bad_undefined_from_zero_and_refused_across_fits_or_substeps(self):
        change = region_change(change_document(0.0), change_document(0.1))
        self.assertIsNone(change.relative)
        self.assertIn("undefined", change.note)
        with self.assertRaisesRegex(RegionError, "fit definition"):
            region_change(change_document(0.2), change_document(0.2, fit_identity="a" * 64))
        with self.assertRaisesRegex(RegionError, "SubSteps"):
            region_change(change_document(0.2), change_document(0.2, substeps=30))
        with self.assertRaisesRegex(RegionError, "not a region record"):
            region_change({"format_version": 1}, change_document(0.2))

    def test_known_bad_a_region_record_with_fields_not_finite_or_out_of_range(self):
        """R7: a fraction NaN, infinite, outside [0, 1] or a JSON integer too large for a float
        (10**400, which math.isfinite cannot take), an interval end NaN or that large, a reversed
        interval, a count below 0 are each refused as a RegionError naming the field, never an
        OverflowError; the known-good is the documents above."""
        cases = []
        for value in (math.nan, math.inf, -0.1, 1.5, 10**400, -(10**400)):
            cases.append(("volume.fraction", lambda d, v=value: d["volume"].update(fraction=v)))
        cases.append(("volume.interval[0]", lambda d: d["volume"].update(interval=[math.nan, 0.3])))
        cases.append(("volume.interval[1]", lambda d: d["volume"].update(interval=[0.1, 10**400])))
        cases.append(("not ordered", lambda d: d["volume"].update(interval=[0.3, 0.1])))
        cases.append(("volume.non_implausible", lambda d: d["volume"].update(non_implausible=-1)))
        cases.append(("volume.sample", lambda d: d["volume"].update(sample=-1)))
        for fragment, change in cases:
            document = change_document(0.2)
            change(document)
            with self.subTest(fragment=fragment, volume=document["volume"]):
                with self.assertRaisesRegex(RegionError, "not a usable region record") as caught:
                    region_change(document, change_document(0.2))
                self.assertIn(fragment, str(caught.exception))


# The command.


def wide_fit() -> dict:
    """cli_fit's columns with sigma_disc 100 for both statistics: every I is below 0.01, so the
    whole box is non-implausible."""
    return fit_raw(
        fit_statistic(
            "mf",
            {"kind": "table_linear", "column": "sigma_phi"},
            {"centres": [9.05, 9.15, 9.25]},
            sigma_disc=100,
        ),
        fit_statistic("frac", ASSUMED, {"snapshots": [4, 3]}, sigma_disc=100),
    )


class RegionCommandCase(CommandCase):
    """test_validation's store, an emulator fitted on set a, and the region command."""

    def setUp(self):
        super().setUp()
        self.emulator_id = self.fitted()
        self.wide_path = self.write(wide_fit(), "wide.yaml")

    def region(self, *arguments, fit=None):
        stdout, stderr = io.StringIO(), io.StringIO()
        argv = ["region", "--spec", str(self.spec_path), "--fit", str(fit or self.fit_path)]
        argv += ["--emulator", self.emulator_id, "--substeps", "20", "--n", "256", *arguments]
        with mock.patch.object(cli, "REPO_ROOT", self.root):
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                status = cli.main(argv)
        return status, stdout.getvalue(), stderr.getvalue()

    def region_files(self):
        return sorted((self.store / REGIONS).glob(f"*/{REGION_JSON}"))


class TestRegionCommand(RegionCommandCase):
    def test_known_good_writes_and_prints_with_denominators_and_identities(self):
        status, out, err = self.region()
        self.assertEqual(status, 0, err)
        [path] = self.region_files()
        document = json.loads(path.read_text())
        spec = load_calibration_spec(self.spec_path, self.root)
        with StoreLock(self.store):
            emulator = load_emulator(self.store, self.emulator_id)
            data = emulator_training(spec, self.store, emulator)
        fit_identity = document["fit_definition"]["identity"]
        settings = document["settings_sha256_12"]
        self.assertEqual(path.parent.name, f"{fit_identity}-{self.emulator_id}-ss20-{settings}")
        self.assertEqual(document["emulator"], self.emulator_id)
        self.assertEqual(document["training"], {"identity": data.identity, "sets": ["a"]})
        self.assertEqual(document["reducer_set_identity"], emulator.reducer_set_identity)
        self.assertEqual(document["settings"], {"n": 256, "seed": 0, "substeps": 20, "inert": 0.5})
        self.assertEqual(
            document["spec"]["sha256"], region_module.sha256_bytes(self.spec_path.read_bytes())
        )
        npz = path.parent / REGION_NPZ
        self.assertEqual(document["npz"]["sha256"], region_module.sha256_bytes(npz.read_bytes()))
        self.assertEqual(np.load(npz)["second_largest"].shape, (256,))
        self.assertGreaterEqual(document["wall_seconds"], 0.0)
        columns = document["masked_columns"]
        self.assertEqual((columns["declared"], columns["emulated"]), (5, 3))
        self.assertIn(f"masked columns: declared 5, emulated 3, usable {columns['usable']}", out)
        self.assertIn("volume fraction", out)
        self.assertIn("sampling only, this emulator", out)
        self.assertEqual(document["volume"]["interval_scope"], VOLUME_INTERVAL_SCOPE)
        self.assertEqual(document["warnings"], [])
        self.assertNotIn("warning:", out)
        self.assertIn("shipped point:", out)
        self.assertIn(str(path), out)
        self.assertFalse((self.store / LOCK_NAME).exists())

    def test_previous_reports_the_change(self):
        status, _, err = self.region()
        self.assertEqual(status, 0, err)
        [first] = self.region_files()
        status, out, err = self.region("--seed", "1", "--previous", str(first))
        self.assertEqual(status, 0, err)
        self.assertIn("volume change:", out)
        self.assertNotIn("stopping rule", out)
        second = [path for path in self.region_files() if path != first][0]
        change = json.loads(second.read_text())["change"]
        self.assertEqual(change["previous_file"], str(first))
        self.assertEqual(change["previous_sha256"], region_module.sha256_bytes(first.read_bytes()))
        self.assertEqual((change["stop_below"], change["stop_met"]), (None, None))

    def test_a_met_stop_rule_is_reported_and_changes_nothing_else(self):
        """The fit declares wave_stop_change 1e6, so any change is below it: the region is written
        with ``met``, the wave is proposed and the command returns 0."""
        raw = wide_fit()
        raw["wave_stop_change"] = 1e6
        fit_path = self.write(raw, "stop.yaml")
        status, _, err = self.region(fit=fit_path)
        self.assertEqual(status, 0, err)
        [first] = self.region_files()
        status, out, err = self.region(
            "--seed",
            "1",
            "--previous",
            str(first),
            "--propose-wave",
            "w",
            "--runs",
            "2",
            "--holdout",
            "1",
            fit=fit_path,
        )
        self.assertEqual(status, 0, err)
        self.assertIn("stopping rule (change below 1e+06): met", out)
        second = [path for path in self.region_files() if path != first][0]
        change = json.loads(second.read_text())["change"]
        self.assertEqual((change["stop_below"], change["stop_met"]), (1e6, True))
        self.assertTrue((self.store / "designs" / "w-holdout.json").is_file())

    def test_known_good_propose_wave_stores_sets_emulate_validate_accepts(self):
        status, out, err = self.region(
            "--propose-wave", "w", "--runs", "2", "--holdout", "1", fit=self.wide_path
        )
        self.assertEqual(status, 0, err)
        self.assertIn("wave w: 2 training rows and w-holdout 1 hold-out rows", out)
        [path] = self.region_files()
        record = json.loads((self.store / "designs" / "w-holdout.json").read_text())
        self.assertEqual(record["provenance"]["source"], str(path))
        self.assertEqual(
            record["provenance"]["sha256"], region_module.sha256_bytes(path.read_bytes())
        )
        manifest = (self.store / "manifest.sha256").read_text()
        self.assertIn("designs/w-holdout.json", manifest)
        write_store_run(
            self.store, K5, [("w-holdout", "w-holdout-0000")], stored_k5(), self.identity
        )
        status, out, err = self.main(
            "--emulator", self.emulator_id, "--validate", "w-holdout", "--fit", str(self.fit_path)
        )
        self.assertEqual(status, 0, err)
        self.assertIn("on held-out set 'w-holdout'", out)
        # A rerun with the same settings (and another wave) is refused: the region file, and so
        # the wave's provenance SHA-256, are unchanged, and no new set is stored.
        before = path.read_bytes()
        status, _, err = self.region(
            "--propose-wave", "w2", "--runs", "1", "--holdout", "1", fit=self.wide_path
        )
        self.assertEqual(status, 1, err)
        self.assertIn("already written", err)
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(record["provenance"]["sha256"], region_module.sha256_bytes(before))
        self.assertFalse((self.store / "designs" / "w2.csv").exists())

    def test_known_bad_a_rerun_with_the_same_settings_is_refused_before_computing(self):
        """D1: a second run with the same settings, with or without ``--previous`` naming the
        first, exits 1 naming the file, which is byte-unchanged; the sample is never computed (the
        region function is never called). Another --seed writes a new directory."""
        status, _, err = self.region()
        self.assertEqual(status, 0, err)
        [path] = self.region_files()
        before = path.read_bytes()
        with mock.patch.object(region_module, "region", side_effect=AssertionError("computed")):
            for extra in ((), ("--previous", str(path))):
                status, out, err = self.region(*extra)
                self.assertEqual(status, 1, (extra, err))
                self.assertIn(f"{path}: a region with these settings is already written", err)
                self.assertIn("choose another --seed", err)
                self.assertNotIn("region of fit definition", out)
        self.assertEqual(path.read_bytes(), before)
        status, _, err = self.region("--seed", "2", "--previous", str(path))
        self.assertEqual(status, 0, err)
        self.assertEqual(len(self.region_files()), 2)

    def test_a_fit_without_a_block_proceeds_and_records_not_judged(self):
        status, out, err = self.region()
        self.assertEqual(status, 0, err)
        self.assertIn("not judged", out)
        [path] = self.region_files()
        self.assertEqual(
            json.loads(path.read_text())["validation"], {"status": "not judged", "records": []}
        )

    def test_an_emulator_fitted_with_a_non_default_fraction_is_re_read_with_it(self):
        """Fitted with 0.5 it records the option and ``emulator_training`` accepts it; the same
        sets read with the default options give another identity. The emulator fitted with the
        default records none and is read as before."""
        status, out, err = self.main(
            "--train", "a", "--restarts", "0", "--min-finite-fraction", "0.5"
        )
        self.assertEqual(status, 0, err)
        spec = load_calibration_spec(self.spec_path, self.root)
        with StoreLock(self.store):
            plain = load_emulator(self.store, self.emulator_id)
            emulator = load_emulator(self.store, out.split("emulator ")[1].split()[0])
            data = emulator_training(spec, self.store, emulator)
            default = training_data(spec, self.store, ["a"])
            self.assertNotIn("options", plain.training)
            self.assertEqual(emulator_training(spec, self.store, plain).options, TrainingOptions())
        self.assertEqual(emulator.training["options"], {"min_finite_fraction": 0.5})
        self.assertEqual(data.identity, emulator.training["identity"])
        self.assertNotEqual(default.identity, emulator.training["identity"])


class TestRegionGate(RegionCommandCase):
    """A fit that declares a validation criterion: ``region`` needs a passing record under it."""

    def setUp(self):
        super().setUp()
        judged = self.write({**cli_fit(), "validation": CRITERION}, "judged.yaml")
        self.judged = load_fit_definition(judged, self.spec)
        self.judged_path = judged

    def test_known_bad_no_record_refuses_and_writes_nothing(self):
        with mock.patch.object(region_module, "region", side_effect=AssertionError("computed")):
            status, out, err = self.region("--posterior", fit=self.judged_path)
        self.assertEqual(status, 1, err)
        self.assertIn(self.emulator_id, err)
        self.assertIn(self.judged.identity, err)
        self.assertEqual(self.region_files(), [])
        self.assertFalse((self.store / LOCK_NAME).exists())

    def test_known_good_a_passing_record_runs_and_is_recorded(self):
        path = write_gate_record(self.store, self.emulator_id, self.judged, "pass")
        status, out, err = self.region(fit=self.judged_path)
        self.assertEqual(status, 0, err)
        [written] = self.region_files()
        recorded = json.loads(written.read_text())["validation"]
        self.assertEqual(recorded["status"], "passed")
        [entry] = recorded["records"]
        self.assertEqual(
            (entry["file"], entry["sha256"], entry["verdict"]),
            ("b.json", region_module.sha256_bytes(path.read_bytes()), "pass"),
        )

    def test_known_bad_a_failed_record_refuses_unless_allowed(self):
        write_gate_record(self.store, self.emulator_id, self.judged, "fail")
        status, _, err = self.region(fit=self.judged_path)
        self.assertEqual(status, 1, err)
        self.assertEqual(self.region_files(), [])
        status, out, err = self.region("--allow-unvalidated", fit=self.judged_path)
        self.assertEqual(status, 0, err)
        self.assertIn("OVERRIDDEN", out)
        [written] = self.region_files()
        recorded = json.loads(written.read_text())["validation"]
        self.assertEqual(
            (recorded["status"], recorded["reason"]), ("overridden", "a failed record")
        )


class TestRegionRefusals(RegionCommandCase):
    """Every refusal exits 1, naming why."""

    def test_known_bad_no_usable_column(self):
        unsupported = self.write(
            fit_raw(
                fit_statistic(
                    "mf",
                    {"kind": "table_linear", "column": "sigma_phi"},
                    {"centres": [9.15, 9.25]},
                )
            ),
            "unsupported.yaml",
        )
        status, _, err = self.region(fit=unsupported)
        self.assertEqual(status, 1, err)
        self.assertIn("none of the fit definition's 2 masked column(s) is usable", err)
        self.assertEqual(self.region_files(), [])

    def test_known_bad_training_data_whose_identity_changed(self):
        """K0's stored statistics are rewritten after the fit: the training identity read now is
        not the recorded one."""
        changed = stored_k0()
        changed["frac"] = {"n": [10, 4], "above": [6, 1]}
        write_store_run(self.store, K0, [("a", "a-0000"), ("a", "a-0001")], changed, self.identity)
        status, _, err = self.region()
        self.assertEqual(status, 1, err)
        self.assertIn("not the recorded", err)
        self.assertNotIn("a/a-0", err)
        self.assertEqual(self.region_files(), [])

    def assert_row_named(self, change):
        """After ``change`` to the store, ``emulator_training`` raises RegionError naming row
        a-0002 (K1's) and neither of the unchanged rows."""
        change()
        spec = load_calibration_spec(self.spec_path, self.root)
        with StoreLock(self.store):
            emulator = load_emulator(self.store, self.emulator_id)
            with self.assertRaises(RegionError) as raised:
                emulator_training(spec, self.store, emulator)
        message = str(raised.exception)
        self.assertIn("a/a-0002", message)
        self.assertNotIn("a/a-0000", message)
        self.assertNotIn("a/a-0001", message)

    def test_known_bad_a_training_row_whose_run_is_gone_is_named(self):
        self.assert_row_named(lambda: (self.store / "runs" / K1 / "record.json").unlink())

    def test_known_bad_a_training_row_listed_by_a_second_run_is_named(self):
        """The row is now excluded as listed by two usable runs."""
        self.assert_row_named(
            lambda: write_store_run(
                self.store, f"{0xC9:064x}", [("a", "a-0002")], stored_k1(), self.identity
            )
        )

    def test_known_bad_a_training_row_replaced_by_a_run_of_other_statistics_is_named(self):
        """A new run key lists a-0002 with other statistics: the identity changes and the row is
        named (a key-only replacement with the same statistics keeps the identity)."""
        changed = stored_k1()
        changed["frac"] = {"n": [10, 4], "above": [1, 1]}

        def replace_row():
            (self.store / "runs" / K1 / "record.json").unlink()
            write_store_run(self.store, f"{0xCA:064x}", [("a", "a-0002")], changed, self.identity)

        self.assert_row_named(replace_row)

    def test_known_bad_training_runs_empty_or_malformed_keep_the_identity_explanation(self):
        """With ``training.runs`` ``[]``, ``{}`` or holding a null row id, a changed row is not
        named: the refusal is the identity's, naming no row."""
        (self.store / "runs" / K1 / "record.json").unlink()
        spec = load_calibration_spec(self.spec_path, self.root)
        with StoreLock(self.store):
            emulator = load_emulator(self.store, self.emulator_id)
            runs = emulator.training["runs"]
            for value in ([], {}, [{**runs[0], "row_id": None}, *runs[1:]]):
                with self.subTest(runs=value):
                    edited = replace(emulator, training={**emulator.training, "runs": value})
                    with self.assertRaises(RegionError) as raised:
                        emulator_training(spec, self.store, edited)
                    self.assertNotIn("a/a-", str(raised.exception))
                    self.assertIn("not the recorded", str(raised.exception))

    def test_known_bad_an_emulator_unknown_altered_or_of_another_reducer_set(self):
        self.emulator_id, real = "0" * 64, self.emulator_id
        status, _, err = self.region()
        self.assertEqual(status, 1, err)
        self.assertIn("no emulator", err)
        self.emulator_id = real
        path = self.store / EMULATORS / real / EMULATOR_JSON
        original = path.read_bytes()
        document = json.loads(original)
        document["reducer_set_identity"] = "f" * 64
        path.write_bytes(json.dumps(document).encode())
        status, _, err = self.region()
        self.assertEqual(status, 1, err)
        self.assertIn("has been altered", err)
        path.write_bytes(original)
        with mock.patch.object(region_module, "check_emulator") as check:
            check.side_effect = SensitivityError("fitted under reducer set x")
            status, _, err = self.region()
        self.assertEqual(status, 1, err)
        self.assertIn("fitted under reducer set", err)

    def test_known_bad_a_previous_region_of_another_fit_or_unreadable(self):
        status, _, err = self.region()
        self.assertEqual(status, 0, err)
        [first] = self.region_files()
        status, _, err = self.region("--previous", str(first), fit=self.wide_path)
        self.assertEqual(status, 1, err)
        self.assertIn("is of fit definition", err)
        status, _, err = self.region("--previous", str(first), "--substeps", "30")
        self.assertEqual(status, 1, err)
        self.assertIn("at SubSteps 20, this one at 30", err)
        broken = self.write({}, "broken.json")
        status, _, err = self.region("--previous", str(broken))
        self.assertEqual(status, 1, err)
        self.assertIn("not a region record", err)
        self.assertEqual(self.region_files(), [first])

    def test_known_bad_a_previous_region_not_finite_or_out_of_range_writes_nothing(self):
        """R7: a --previous region.json (a copy of a written one) whose volume fraction is NaN, 1.5
        or the JSON integer 10**400 (too large for a float), whose count is below 0 or whose
        interval is reversed exits 1 naming the field (never an internal error, exit 2), before
        any file is written: no region.json and no orphan region.npz appear under regions/. The
        known-good control is test_previous_reports_the_change."""
        status, _, err = self.region()
        self.assertEqual(status, 0, err)
        [first] = self.region_files()
        regions = self.store / REGIONS

        def listing():
            return sorted(p.relative_to(regions).as_posix() for p in regions.rglob("*"))

        before = listing()
        for fragment, change in (
            ("volume.fraction", lambda v: v.update(fraction=math.nan)),
            ("volume.fraction", lambda v: v.update(fraction=1.5)),
            ("volume.fraction", lambda v: v.update(fraction=10**400)),
            ("volume.non_implausible", lambda v: v.update(non_implausible=-1)),
            ("not ordered", lambda v: v.update(interval=list(reversed(v["interval"])))),
        ):
            document = json.loads(first.read_text())
            change(document["volume"])
            if document["volume"]["interval"][0] == document["volume"]["interval"][1]:
                document["volume"]["interval"] = [0.5, 0.25]
            bad = first.parent.parent / "bad-previous.json"
            bad.write_text(json.dumps(document))  # NaN written as the NaN literal json reads
            with self.subTest(fragment=fragment):
                status, out, err = self.region("--seed", "1", "--previous", str(bad))
                self.assertEqual(status, 1, err)
                self.assertIn(f"{bad}: not a usable region record", err)
                self.assertIn(fragment, err)
                self.assertNotIn("region of fit definition", out)
            bad.unlink()
            self.assertEqual(listing(), before)

    def test_previous_is_held_to_the_shared_format_and_fields_check_only(self):
        """``--previous`` takes a file and refuses (exit 1), through the shared format and fields
        check, a region of another format version or without its volume; a region of another spec
        file and other searched parameters, which it does not check, is read (exit 0)."""
        status, _, err = self.region()
        self.assertEqual(status, 0, err)
        [first] = self.region_files()
        previous = first.parent.parent / "previous.json"
        for fragment, change in (
            ("format version 2", lambda d: d.update(format_version=2)),
            ("KeyError('volume')", lambda d: d.pop("volume")),
        ):
            document = json.loads(first.read_text())
            change(document)
            previous.write_text(json.dumps(document))
            with self.subTest(fragment=fragment):
                status, _, err = self.region("--seed", "1", "--previous", str(previous))
                self.assertEqual(status, 1, err)
                self.assertIn(f"{previous}: not a", err)
                self.assertIn(fragment, err)
        document = json.loads(first.read_text())
        document["spec"]["sha256"] = "0" * 64
        document["searched"] = document["searched"][::-1]
        previous.write_text(json.dumps(document))
        status, out, err = self.region("--seed", "1", "--previous", str(previous))
        self.assertEqual(status, 0, err)
        self.assertEqual(len(self.region_files()), 2)

    def test_known_bad_a_check_definition_as_the_fit_definition(self):
        """R12 through the command line: a check definition's file given as --fit exits 1 (the
        fit-definition loader refuses it: no weight, no implausibility cut) and writes nothing.
        The Python API's refusal is TestCheckDefinitionRefused."""
        check = self.write(
            {
                "name": "held",
                "statistics": [
                    {
                        "name": "mf",
                        "sigma_disc": 0,
                        "error_model": {"kind": "table_linear", "column": "sigma_phi"},
                        "mask": {"centres": [9.05]},
                    }
                ],
            },
            "check.yaml",
        )
        status, _, err = self.region(fit=check)
        self.assertEqual(status, 1, err)
        self.assertIn(str(check), err)
        self.assertEqual(self.region_files(), [])

    def test_known_bad_a_wave_from_an_empty_or_too_small_region(self):
        """An implausibility everywhere above the cut (every I multiplied by 1e6): the region is
        written, empty, with the best attainable point, and the wave refused. Then a wave larger
        than the sample."""
        real = region_module._evaluate

        def inflated(*args, **kwargs):
            I, nearest = real(*args, **kwargs)
            return I * 1e6 + 10.0, nearest

        with mock.patch.object(region_module, "_evaluate", side_effect=inflated):
            status, out, err = self.region(
                "--propose-wave", "w", "--runs", "1", "--holdout", "1", fit=self.wide_path
            )
        self.assertEqual(status, 1, err)
        self.assertIn("the region is empty", err)
        self.assertIn(BEST_ATTAINABLE, out)
        [path] = self.region_files()
        document = json.loads(path.read_text())
        self.assertEqual(document["best_attainable"]["label"], BEST_ATTAINABLE)
        self.assertEqual(document["best_attainable"]["rule_of_three_upper_bound"], 3 / 256)
        self.assertFalse((self.store / "designs" / "w.csv").exists())
        status, _, err = self.region(
            "--n", "2", "--propose-wave", "w", "--runs", "2", "--holdout", "1", fit=self.wide_path
        )
        self.assertEqual(status, 1, err)
        self.assertIn("fewer than the 3 requested", err)

    def manifest_matches_disk(self):
        """The manifest lists exactly the files under runs/ and designs/."""
        listed = {
            line.split("  ", 1)[1]
            for line in (self.store / "manifest.sha256").read_text().splitlines()
        }
        on_disk = {
            path.relative_to(self.store).as_posix()
            for top in ("runs", "designs")
            for path in (self.store / top).rglob("*")
            if path.is_file() and not any(part.startswith(".") for part in path.parts)
        }
        self.assertEqual(listed, on_disk)

    def test_known_bad_wave_names_refused_before_the_sample_is_computed(self):
        """Each refusal of a wave's names exits 1 before the sample is computed (region() is never
        called), so no region.json is written and the seed is not spent: NAME-holdout longer than
        the set-name pattern's 64 characters (NAME 60), a spec set's name, one differing from a
        spec set's only in case, one whose NAME-holdout differs from a stored set's only in case,
        a hold-out name holding a stored set (its JSON), and a name holding a CSV without it."""
        write_proposed_design(self.spec, "w-holdout", [[0.3, 0.6, 0.2]], seed=5)
        designs = self.store / "designs"
        (designs / "v.csv").write_text("row_id\n")
        stored = sorted(path.name for path in designs.iterdir())
        cases = (
            ("x" * 60, "x" * 60 + "-holdout"),
            ("a", "one of the spec's design sets"),
            ("A", "differs only in case from the spec's design set 'a'"),
            ("W", "differs only in case from the stored set 'w-holdout'"),
            ("w", "a set is already stored as 'w-holdout'"),
            ("v", "a set is already stored as 'v'"),
        )
        with mock.patch.object(region_module, "region", side_effect=AssertionError("computed")):
            for name, fragment in cases:
                status, out, err = self.region(
                    "--propose-wave", name, "--runs", "2", "--holdout", "1", fit=self.wide_path
                )
                self.assertEqual(status, 1, (name, err))
                self.assertIn(fragment, err)
                self.assertNotIn("region of fit definition", out)
        self.assertEqual(self.region_files(), [])
        self.assertEqual(sorted(path.name for path in designs.iterdir()), stored)

    def test_a_refused_wave_updates_the_manifest_and_its_failure_does_not_mask_it(self):
        """A wave larger than the sample is refused after the region is written: the manifest is
        updated and lists exactly the files on disk. When the manifest write fails as well, the
        failure is reported on stderr and the wave's refusal stands (exit 1); after a stored wave,
        a manifest failure is an error (exit 2)."""
        wave = ("--n", "2", "--propose-wave", "w", "--runs", "2", "--holdout", "1")
        status, _, err = self.region(*wave, fit=self.wide_path)
        self.assertEqual(status, 1, err)
        self.assertIn("fewer than the 3 requested", err)
        self.manifest_matches_disk()

        broken = OSError(28, "No space left on device")
        with mock.patch.object(StoreManifest, "update", side_effect=broken):
            status, _, err = self.region(*wave, "--seed", "1", fit=self.wide_path)
            self.assertEqual(status, 1, err)
            self.assertIn("fewer than the 3 requested", err)
            self.assertIn("the store's manifest could not be updated", err)
            status, _, err = self.region(
                "--propose-wave",
                "w",
                "--runs",
                "1",
                "--holdout",
                "1",
                "--seed",
                "2",
                fit=self.wide_path,
            )
            self.assertEqual(status, 2, err)
            self.assertIn("No space left on device", err)
        self.assertTrue((self.store / "designs" / "w.csv").exists())

    def test_a_stored_wave_leaves_the_manifest_a_full_rebuild_writes(self):
        wave = ("--propose-wave", "w", "--runs", "2", "--holdout", "1")
        status, _, err = self.region(*wave, fit=self.wide_path)
        self.assertEqual(status, 0, err)
        manifest = self.store / "manifest.sha256"
        listed = manifest.read_bytes()
        StoreManifest(self.store).write()
        self.assertEqual(manifest.read_bytes(), listed)
        self.manifest_matches_disk()

    def test_known_bad_settings_and_forms(self):
        for arguments, fragment in (
            (("--n", "100"), "power of two"),
            (("--inert", "1.5"), "inert"),
            (("--seed", str(2**32)), "seed"),
            (("--runs", "2"), "go together"),
            (("--propose-wave", "w", "--runs", "2"), "go together"),
        ):
            status, _, err = self.region(*arguments)
            self.assertEqual(status, 1, (arguments, err))
            self.assertIn(fragment, err)
        status, _, err = self.region("--substeps", "60")
        self.assertEqual(status, 1, err)
        self.assertIn("outside the spec's substeps range", err)
        (self.store / LOCK_NAME).write_text("host: elsewhere\n")
        status, _, err = self.region()
        self.assertEqual(status, 1, err)
        self.assertIn("the store is locked", err)

    def test_usage_mistakes_exit_2_and_usage_text(self):
        for arguments in (("--seed", "-1"), ("--runs", "0", "--propose-wave", "w")):
            with contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as caught:
                    cli.main(["region", "--spec", "s", "--fit", "f", "--emulator", "e", *arguments])
            self.assertEqual(caught.exception.code, 2)
        text = cli.build_parser().format_help()
        self.assertIn("region", text)


class Refused(ValueError):
    """The error class the shared readers are given in the reader tables (here and in
    test_posterior), to show they raise the caller's."""


UNREADABLE = object()
"""A reader-table row's result: a directory where its file should be, so reading it fails."""


def write_row(path: Path, document: dict, result) -> None:
    """Write a reader-table row's file: the bytes the row returned, a directory (``UNREADABLE``),
    or else the document as JSON."""
    if result is UNREADABLE:
        path.mkdir()
    elif isinstance(result, bytes):
        path.write_bytes(result)
    else:
        path.write_text(json.dumps(document, indent=2) + "\n")


class TestReadRegionDirectory(BenchmarkCase):
    """:func:`read_region_directory`, the one reader of a region directory's ``region.json``."""

    def read(self, directory: Path):
        return read_region_directory(
            directory,
            self.spec,
            self.fit,
            emulator=self.emulator,
            reducer_identity=self.identity,
            error=Refused,
        )

    def test_known_good_and_each_check_refused(self):
        """The fixture region is read with its bytes and bounding box; each check of the union,
        broken alone in a copy, is refused with the error class given, naming the file and the
        field (a file that is unreadable, not JSON or not UTF-8, a format or field the shared fields
        check refuses, a field whose parent is not an object, another spec file, reducer set, fit
        identity, emulator or searched parameters, ``searched`` not a list, and a malformed
        ``ranges``)."""
        path = self.region / REGION_JSON
        region = self.read(self.region)
        self.assertEqual(region.data, path.read_bytes())
        self.assertEqual(region.sha256, region_module.sha256_bytes(region.data))
        self.assertEqual(region.bounds[: self.FREE], (BOX,) * self.FREE)
        names = list(region.names)
        rows = (
            ("format version 2", lambda d: d.update(format_version=2)),
            ("KeyError('volume')", lambda d: d.pop("volume")),
            ("settings.substeps 0", lambda d: d["settings"].update(substeps=0)),
            ("spec.sha256", lambda d: d["spec"].update(sha256="0" * 64)),
            ("reducer_set_identity", lambda d: d.update(reducer_set_identity="f" * 64)),
            ("fit_definition.identity", lambda d: d["fit_definition"].update(identity="d" * 64)),
            ("emulator", lambda d: d.update(emulator="e" * 64)),
            ("searched", lambda d: d.update(searched=names[::-1])),
            ("ranges [", lambda d: d.update(ranges=d["ranges"][:-1])),
            ("ranges[0] is not", lambda d: d["ranges"][0].update(name="Other")),
            ("ranges[0].unit [0.7, 0.3]", lambda d: d["ranges"][0].update(unit=[0.7, 0.3])),
            ("ranges[1].unit 1.5", lambda d: d["ranges"][1].update(unit=[0.3, 1.5])),
            ("ranges[1].unit [0.3] is not a pair", lambda d: d["ranges"][1].update(unit=[0.3])),
            ("spec.sha256: no such field", lambda d: d.update(spec=[])),
            ("is not a list", lambda d: d.update(searched={name: name for name in names})),
            ("not UTF-8 JSON", lambda d: json.dumps(d).encode("utf-16")),
            ("byte-order mark", lambda d: codecs.BOM_UTF8 + json.dumps(d).encode()),
            ("not a readable region record", lambda d: UNREADABLE),
            ("not a readable region record", lambda d: b"{"),
        )
        for index, (field, change) in enumerate(rows):
            with self.subTest(field=field):
                directory = self.base / f"case-{index}"
                directory.mkdir()
                document = json.loads(path.read_text())
                write_row(directory / REGION_JSON, document, change(document))
                with self.assertRaises(Refused) as caught:
                    self.read(directory)
                self.assertIn(f"{directory / REGION_JSON}: ", str(caught.exception))
                self.assertIn(field, str(caught.exception))


if __name__ == "__main__":
    unittest.main()
