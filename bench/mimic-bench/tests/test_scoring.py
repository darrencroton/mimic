"""The scoring of a run (:mod:`mimic_bench.scoring`): its columns under the zero-count rule, its
score, residuals and consistency label.

The controls use test_fit_definition's fixture repository with the outside statistic ``frac`` (an
analytic target 0.25 with the assumed sigma 0.05; its transform gives ``y = above / n`` and the
binomial variance ``y (1 - y) / n``) and runs written into a store by hand
(:func:`common.write_store_run`), each reduction's definition recording a volume of
:data:`VOLUME` for the mass function ``mf`` (bins [9, 9.1), [9.1, 9.2), [9.2, 9.3)).
"""

import math
import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

import numpy as np
import yaml

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import mimic_bench.scoring as scoring_module  # noqa: E402
from common import write_store_design, write_store_run  # noqa: E402
from fixtures import (  # noqa: E402
    ASSUMED,
    BOOTSTRAP,
    COLUMNS_FILE,
    CONSTANT_FILE,
    FRACTION_FILE,
    TABLE_LINEAR,
    FitCase,
    analytic_target,
    fit_raw,
    fit_spec_raw,
    fit_statistic,
    fraction_statistic,
)
from mimic_bench.benchmark_base import CONSISTENT, OUTSIDE, SCORE_NOTE  # noqa: E402
from mimic_bench.calibration_spec import load_calibration_spec  # noqa: E402
from mimic_bench.component_contracts import (  # noqa: E402
    ObservedColumn,
    TargetColumn,
    canonical_json,
    column_of,
)
from mimic_bench.fit_definition import FitStatistic, load_fit_definition  # noqa: E402
from mimic_bench.provenance import sha256_bytes  # noqa: E402
from mimic_bench.reduction import reducer_set_identity  # noqa: E402
from mimic_bench.scoring import consistency, score, weighted_residuals  # noqa: E402
from mimic_bench.statistic_columns import LOG10E  # noqa: E402
from mimic_bench.statistics import load_mimic_helpers  # noqa: E402
from mimic_bench.store_files import StoreLock
from mimic_bench.training import (  # noqa: E402
    VARIANCE_FLOOR,
    RunColumns,
    TrainingError,
    run_columns,
)

VOLUME = 1.0e6
"""The mass function's volume the fixture reductions record (Mpc^3)."""


EDGES = [9.0, 9.1, 9.2, 9.3]
"""The mass function's stored model edges."""


def spec_raw() -> dict:
    """test_fit_definition's fit spec with the outside kind and ``frac`` (analytic 0.25)."""
    raw = fit_spec_raw()
    raw["extensions"] = [FRACTION_FILE, COLUMNS_FILE, CONSTANT_FILE]
    raw["statistics"].append(fraction_statistic(target=analytic_target()))
    return raw


def definition(volume=VOLUME) -> dict:
    """A reduction document's definition recording ``volume`` for ``mf`` (and nothing for the
    others, which do not use one)."""
    return {"statistics": [{"name": "mf", "volume": {"value": volume}}], "volume": {}}


def stored(mf_counts=(778, 5, 5), median=(6.3, 5), frac=((25, 12.5), (4, 0))) -> dict:
    """A run's stored statistics: mf's counts (phi = count / (VOLUME x 0.1)), the median's value
    and count in [9, 10) (the bin [10, 11) empty), and frac's (n, above) at snapshots 4 and 3."""
    counts = list(mf_counts)
    value, count = median
    return {
        "mf": {
            "edges": EDGES,
            "counts": counts,
            "phi": [c / (VOLUME * 0.1) for c in counts],
        },
        "median": {
            "median": [value if count >= 3 else None, None],
            "p16": [value - 0.2 if count >= 3 else None, None],
            "p84": [value + 0.2 if count >= 3 else None, None],
            "count": [count, 0],
        },
        "frac": {"n": [frac[0][0], frac[1][0]], "satisfying": [frac[0][1], frac[1][1]]},
    }


class ScoreCase(FitCase):
    """The fixture spec, its store and a writer of hand-made runs."""

    STATISTICS = ("mf", "median", "frac")

    def setUp(self):
        super().setUp()
        self.spec_path = self.write(spec_raw(), "spec.yaml")
        self.spec = load_calibration_spec(self.spec_path, self.root)
        self.store = self.spec.store
        self.identity = reducer_set_identity(self.spec, load_mimic_helpers(self.root))
        write_store_design(self.store, self.spec, "a")

    def run_of(self, key_number: int, statistics: dict, **keywords):
        """Write run ``key_number`` with ``statistics`` and read its columns."""
        key = f"{key_number:064x}"
        keywords.setdefault("definition", definition())
        write_store_run(self.store, key, [], statistics, self.identity, **keywords)
        with StoreLock(self.store):
            return run_columns(self.spec, self.store, key, self.STATISTICS)

    def load_fit(self, *statistics, cut=3):
        return load_fit_definition(self.write(fit_raw(*statistics, cut=cut), "fit.yaml"), self.spec)


class TestRunColumns(ScoreCase):
    def test_known_good_floored_mass_function_against_the_closed_form(self):
        """An empty mf bin (count 0, stored phi 0) has no value; its floored value is log10 of phi
        with the count floored at 1: log10(1 / (VOLUME x width)), the width from the stored edges
        (9.1 - 9.0) and the volume the reduction records, so log10(1 / (1e6 x 0.1)) = -5 to
        rounding; its variance is LOG10E^2 / 1. A filled bin is the same in both answers."""
        run = self.run_of(1, stored(mf_counts=(0, 5, 5)))
        raw, floored = run.statistics["mf"], run.floored["mf"]
        self.assertTrue(math.isnan(raw[0].y))
        expected = math.log10(1.0 / (VOLUME * (EDGES[1] - EDGES[0])))
        self.assertAlmostEqual(expected, -5.0, places=12)
        self.assertEqual(floored[0].y, expected)
        self.assertAlmostEqual(floored[0].variance, LOG10E**2, places=15)
        self.assertEqual((floored[1].y, floored[1].variance), (raw[1].y, raw[1].variance))
        self.assertAlmostEqual(raw[1].y, math.log10(5 / (VOLUME * 0.1)), places=12)
        self.assertEqual(run.volumes["mf"], VOLUME)

    def test_known_bad_the_volume_is_read_not_back_computed(self):
        """Every bin empty: the floored values still come from the recorded volume (a volume
        back-computed from counts / phi would have no filled bin to use); with another volume
        recorded they move by log10 of the ratio; with none recorded, nothing is floored."""
        run = self.run_of(1, stored(mf_counts=(0, 0, 0)))
        self.assertEqual([round(c.y, 9) for c in run.floored["mf"]], [-5.0, -5.0, -5.0])
        other = self.run_of(2, stored(mf_counts=(0, 0, 0)), definition=definition(1.0e3))
        self.assertEqual([round(c.y, 9) for c in other.floored["mf"]], [-2.0, -2.0, -2.0])
        none = self.run_of(3, stored(mf_counts=(0, 0, 0)), definition={})
        self.assertTrue(all(math.isnan(c.y) for c in none.floored["mf"]))
        self.assertIsNone(none.volumes["mf"])

    def test_a_transform_without_the_capability_has_no_floored_columns(self):
        run = self.run_of(1, stored())
        self.assertIsNone(run.floored["median"])
        self.assertIsNone(run.floored["frac"])

    def test_known_bad_refusals(self):
        """Not verified, no reduction under the spec's identity, an unknown statistic, a bad
        recorded volume and no stored run are refused (TrainingError)."""
        write_store_run(self.store, "1" * 64, [], stored(), self.identity, status="unverified")
        write_store_run(self.store, "2" * 64, [], stored(), "f" * 64)
        write_store_run(
            self.store, "3" * 64, [], stored(), self.identity, definition=definition(-1.0)
        )
        cases = (
            ("1" * 64, self.STATISTICS, "1" * 64),
            ("2" * 64, self.STATISTICS, "2" * 64),
            ("3" * 64, self.STATISTICS, "3" * 64),
            ("4" * 64, self.STATISTICS, "4" * 64),
            ("2" * 64, ("nothing",), "nothing"),
        )
        for key, statistics, named in cases:
            with self.subTest(named=named), StoreLock(self.store):
                with self.assertRaisesRegex(TrainingError, named):
                    run_columns(self.spec, self.store, key, statistics)

    def test_a_run_of_no_named_set_is_read(self):
        """run_columns reads any stored run, whether or not a design row lists it."""
        run = self.run_of(1, stored())
        self.assertEqual(run.key, f"{1:064x}")
        self.assertEqual(run.reducer_set_identity, self.identity)


class TestScore(ScoreCase):
    def frac_fit(self, cut=3):
        return self.load_fit(
            fit_statistic("frac", ASSUMED, {"snapshots": [4, 3]}, weight=2), cut=cut
        )

    def test_known_good_score_residuals_and_consistency_by_hand(self):
        """frac, weight 2, target 0.25, sigma_obs 0.05 (sigma_obs^2 = 0.0025), sigma_disc 0:

        * snapshot 4, 12.5 of 25: y = 0.5, V = 0.5 x 0.5 / 25 = 0.01; r = 0.25 / sqrt(0.0125) =
          sqrt(5) = 2.2360680, weighted chi^2 = 2 x 5 = 10;
        * snapshot 3, 0 of 4: y = 0, V = 0 floored at 1e-10; r = -0.25 / sqrt(0.0025 + 1e-10) =
          -4.9999999, weighted chi^2 = 2 x 0.0625 / 0.0025000001 = 49.999998.

        Score 59.999998; the largest |r| is snapshot 3's. Consistency (no weight): I = (2.236,
        5.000), second-largest 2.236 below the cut 3: consistent; above a cut of 2: outside."""
        run = self.run_of(1, stored())
        result = score(self.frac_fit(), run)
        expected_chi2 = [10.0, 2.0 * 0.0625 / (0.0025 + VARIANCE_FLOOR)]
        self.assertAlmostEqual(expected_chi2[1], 49.999998, places=6)
        self.assertEqual([c.label for c in result.columns], ["snap004", "snap003"])
        for column, chi2 in zip(result.columns, expected_chi2, strict=True):
            self.assertAlmostEqual(column.chi2, chi2, places=9)
        self.assertAlmostEqual(result.columns[0].residual, math.sqrt(5.0), places=12)
        self.assertAlmostEqual(result.columns[1].residual, -0.25 / math.sqrt(0.0025 + 1e-10))
        self.assertEqual(result.columns[1].variance, VARIANCE_FLOOR)
        self.assertAlmostEqual(result.total, sum(expected_chi2), places=9)
        # Known-bad: without the weight the score would be half; it is not.
        self.assertNotAlmostEqual(result.total, sum(expected_chi2) / 2.0, places=3)
        self.assertEqual(result.largest.label, "snap003")
        self.assertEqual((result.floored, result.missing), ((), ()))
        self.assertEqual(result.per_statistic(), {"frac": result.total})
        judged = consistency(self.frac_fit(), run)
        self.assertAlmostEqual(judged.largest, 4.9999999, places=6)
        self.assertAlmostEqual(judged.second, math.sqrt(5.0), places=12)
        self.assertEqual(judged.largest_column, ("frac", "snap003"))
        self.assertEqual(judged.label, CONSISTENT)
        self.assertEqual(consistency(self.frac_fit(cut=2), run).label, OUTSIDE)

    def test_a_model_run_target_scores_zero_against_its_own_run_and_detects_another(self):
        """frac's target is run 1's own value, 12.5 of 25 = 0.5 at snapshot 4 (masked, sigma 0.05)
        and 0 at snapshot 3 (unmasked, sigma 0.1). Run 1 scores 0.0, every residual 0.0. Run 2, 15
        of 25 = 0.6 (V = 0.6 x 0.4 / 25 = 0.0096) at snapshot 4 and 1.0 at snapshot 3, scores
        0.1^2 / (0.05^2 + 0.0096) = 0.01 / 0.0121, its unmasked residual 1 / sqrt(0.1^2 + 1e-10)."""
        own = self.run_of(1, stored())
        other = self.run_of(2, stored(frac=((25, 15), (4, 4))))
        raw = spec_raw()
        raw["statistics"][-1]["target"] = {"kind": "model_run", "run": f"{1:064x}"}
        self.spec_path.write_text(yaml.safe_dump(raw))
        self.spec = load_calibration_spec(self.spec_path, self.root)
        sigmas = {
            "kind": "column_sigmas",
            "sigmas": {"snap004": 0.05, "snap003": 0.1},
            "label": "x",
        }
        fit = self.load_fit(fit_statistic("frac", sigmas, {"snapshots": [4]}))
        result = score(fit, own)
        self.assertEqual(result.total, 0.0)
        self.assertEqual([c.residual for c in result.columns], [0.0])
        self.assertEqual([(c.label, c.residual) for c in result.unmasked], [("snap003", 0.0)])
        result = score(fit, other)
        self.assertAlmostEqual(result.total, 0.01 / 0.0121, places=12)
        self.assertAlmostEqual(
            result.unmasked[0].residual, 1.0 / math.sqrt(0.01 + 1e-10), places=12
        )

    def test_known_bad_a_fit_with_no_masked_column_is_refused(self):
        """Nothing to score or judge: a refusal, not a score of 0 or an IndexError."""
        empty = SimpleNamespace(name="empty", statistics=(SimpleNamespace(observed=()),))
        run = self.run_of(1, stored())
        for judge in (score, consistency):
            with self.subTest(judge=judge.__name__):
                with self.assertRaisesRegex(TrainingError, "empty"):
                    judge(empty, run)

    def test_one_column_uses_its_own_implausibility(self):
        fit = self.load_fit(fit_statistic("frac", ASSUMED, {"snapshots": [4]}))
        judged = consistency(fit, self.run_of(1, stored()))
        self.assertEqual(judged.largest, judged.second)
        self.assertAlmostEqual(judged.second, math.sqrt(5.0), places=12)

    def test_known_bad_an_empty_mass_function_bin_is_floored_and_never_wins(self):
        """mf masked at [9, 9.1), target -2.1090014 with sigma_obs 0.0434294 (its table): a run
        with 778 galaxies there (log10(778 / 1e5) = -2.1090) fills it near the target; a run that
        empties it is scored at the floored -5 with the variance LOG10E^2: r = (-5 + 2.1090) /
        sqrt(0.0434294^2 + 0.1886117) = -6.62, so it scores worse, and is listed as floored."""
        fit = self.load_fit(fit_statistic("mf", TABLE_LINEAR, {"centres": [9.05]}))
        [observed] = fit.observed("mf")
        filled = score(fit, self.run_of(1, stored(mf_counts=(778, 5, 5))))
        empty = score(fit, self.run_of(2, stored(mf_counts=(0, 5, 5))))
        self.assertEqual(empty.floored, (("mf", "[9, 9.1)"),))
        self.assertEqual(empty.missing, ())
        denominator = observed.sigma**2 + LOG10E**2
        expected = (-5.0 - observed.value) / math.sqrt(denominator)
        self.assertAlmostEqual(empty.columns[0].residual, expected, places=9)
        self.assertAlmostEqual(expected, -6.62, places=2)
        self.assertGreater(empty.total, filled.total)
        self.assertLess(filled.total, 0.01)

    def test_an_empty_bin_satisfies_an_upper_limit(self):
        """mf masked at [9, 9.1), target z = -2.1090014, sigma_obs 0.0434294, the reduction
        recording a volume of 10 Mpc^3: the empty bin's floored value is log10(1 / (10 x 0.1)) = 0,
        above z. A bin with no objects satisfies an upper limit (residual, chi^2 and I 0, still
        listed as floored); two-sided it is (0 - z) / sqrt(sigma_obs^2 + LOG10E^2) = 4.83."""
        run = self.run_of(1, stored(mf_counts=(0, 5, 5)), definition=definition(10.0))
        for changes in ({"sense": "upper"}, {}):
            with self.subTest(**changes):
                fit = self.load_fit(
                    fit_statistic("mf", TABLE_LINEAR, {"centres": [9.05]}, **changes)
                )
                [observed] = fit.observed("mf")
                expected = (0.0 - observed.value) / math.sqrt(observed.sigma**2 + LOG10E**2)
                expected = 0.0 if changes else expected
                result = score(fit, run)
                self.assertAlmostEqual(result.columns[0].residual, expected, places=9)
                self.assertAlmostEqual(result.total, expected**2, places=9)
                self.assertEqual(result.floored, (("mf", "[9, 9.1)"),))
                self.assertAlmostEqual(consistency(fit, run).I[0], expected, places=9)
        self.assertAlmostEqual(expected, 4.83, places=2)

    def test_known_bad_an_empty_median_bin_scores_inf_and_never_wins(self):
        """The median's transform has no floored value: an empty fitted bin (count 1 below
        min_count 3) has no value, scores +inf, labels the run outside with the column named."""
        fit = self.load_fit(fit_statistic("median", BOOTSTRAP, {"columns": ["[9, 10)"]}))
        filled = score(fit, self.run_of(1, stored(median=(6.3, 5))))
        empty_run = self.run_of(2, stored(median=(6.3, 1)))
        empty = score(fit, empty_run)
        self.assertEqual(empty.total, math.inf)
        self.assertEqual(empty.missing, (("median", "[9, 10)"),))
        self.assertTrue(math.isfinite(filled.total))
        self.assertLess(filled.total, empty.total)
        judged = consistency(fit, empty_run)
        self.assertEqual((judged.second, judged.label), (math.inf, OUTSIDE))
        self.assertEqual(judged.missing, (("median", "[9, 10)"),))
        self.assertIsNone(empty.as_json()["score"])

    def test_unmasked_columns_are_reported_and_not_scored(self):
        """mf masked at [9, 9.1) only: [9.1, 9.2) and [9.2, 9.3) have targets and are reported with
        the residuals a fit masking all three gives them, and changing them leaves the score."""
        fit = self.load_fit(fit_statistic("mf", TABLE_LINEAR, {"centres": [9.05]}))
        everything = self.load_fit(
            fit_statistic("mf", TABLE_LINEAR, {"centres": [9.05, 9.15, 9.25]})
        )
        run = self.run_of(1, stored(mf_counts=(778, 5, 0)))
        other = self.run_of(2, stored(mf_counts=(778, 400, 300)))
        result = score(fit, run)
        self.assertEqual([c.label for c in result.columns], ["[9, 9.1)"])
        self.assertEqual([c.label for c in result.unmasked], ["[9.1, 9.2)", "[9.2, 9.3)"])
        reference = score(everything, run).columns
        for unmasked, scored in zip(result.unmasked, reference[1:], strict=True):
            self.assertAlmostEqual(unmasked.residual, scored.residual, places=12)
            self.assertEqual(unmasked.floored, scored.floored)
        self.assertTrue(result.unmasked[1].floored)
        self.assertEqual(score(fit, other).total, result.total)
        self.assertNotEqual(score(everything, other).total, score(everything, run).total)


def weighted_fit_of(weight_a: float, weight_b: float) -> SimpleNamespace:
    """A fit built directly: statistic ``a`` masked at a0 and a1 (weight ``weight_a``), ``b`` at
    b0 (weight ``weight_b``); every column's target 1, sigma_obs 0.5, sigma_disc 0.5."""
    statistics = []
    for name, labels, weight in (("a", ("a0", "a1"), weight_a), ("b", ("b0",), weight_b)):
        observed = tuple(
            ObservedColumn(TargetColumn(label, name, name, None, None), 1.0, 0.5, {}, None)
            for label in labels
        )
        statistics.append(FitStatistic(name, float(weight), 0.5, None, labels, observed, ()))
    return SimpleNamespace(name="weighted", statistics=tuple(statistics))


def weighted_run() -> RunColumns:
    """a0 = 2, a1 = 3, b0 = 1.5, each with the noise variance 0.5."""
    values = {"a": (("a0", 2.0), ("a1", 3.0)), "b": (("b0", 1.5),)}
    return RunColumns(
        key="c" * 64,
        reducer_set_identity="0" * 64,
        statistics={
            name: tuple(
                column_of(TargetColumn(label, name, name, None, None), y, 0.5)
                for label, y in entries
            )
            for name, entries in values.items()
        },
        floored={"a": None, "b": None},
        volumes={"a": None, "b": None},
    )


class TestWeightedScore(unittest.TestCase):
    """The weighted chi^2 per statistic (``chi2 = weight x residual^2``), on a fit and a run built
    directly. Every column's denominator is sigma_obs^2 + sigma_disc^2 + V = 0.25 + 0.25 + 0.5 = 1
    exactly (V 0.5 is above the variance floor), so the standardised residuals are y - 1:

        a: (2 - 1) / 1 = 1, (3 - 1) / 1 = 2;   b: (1.5 - 1) / 1 = 0.5.

    With weights 1 (a) and 3 (b): a 1 x (1^2 + 2^2) = 5, b 3 x 0.5^2 = 0.75, total 5.75; every
    value is dyadic, so the sums are exact. A fit built directly keeps no unmasked column's target,
    so its score has no unmasked information."""

    def scored(self, weight_a, weight_b):
        return score(weighted_fit_of(weight_a, weight_b), weighted_run())

    def test_known_good_the_weighted_chi2_per_statistic(self):
        result = self.scored(1, 3)
        self.assertEqual([c.residual for c in result.columns], [1.0, 2.0, 0.5])
        self.assertEqual(result.per_statistic(), {"a": 5.0, "b": 0.75})
        self.assertEqual(
            result.as_json()["statistics"],
            [
                {"statistic": "a", "weighted_chi2": 5.0},
                {"statistic": "b", "weighted_chi2": 0.75},
            ],
        )
        self.assertEqual(result.total, 5.75)

    def test_known_bad_the_weights_swapped_do_not_give_it(self):
        """Weights 3 (a) and 1 (b): a 3 x 5 = 15, b 1 x 0.25 = 0.25, not 5 and 0.75."""
        result = self.scored(3, 1)
        self.assertNotEqual(result.per_statistic(), {"a": 5.0, "b": 0.75})
        self.assertEqual(result.per_statistic(), {"a": 15.0, "b": 0.25})


def sensed_fit_and_run(values: dict, weight: float = 3.0):
    """A fit and a run built directly: per statistic ``name: (sense, [(label, y), ...])``, every
    column's target 1, sigma_obs 1.5, sigma_disc 0.5 and noise variance 1.5, so the denominator
    is sqrt(2.25 + 0.25 + 1.5) = 2 exactly; every statistic weighs ``weight``."""
    statistics, columns = [], {}
    for name, (sense, entries) in values.items():
        labels = tuple(label for label, _ in entries)
        observed = tuple(
            ObservedColumn(TargetColumn(label, name, name, None, None), 1.0, 1.5, {}, None)
            for label in labels
        )
        statistics.append(
            FitStatistic(name, weight, 0.5, None, labels, observed, (), observed, sense)
        )
        columns[name] = tuple(
            column_of(TargetColumn(label, name, name, None, None), y, 1.5) for label, y in entries
        )
    run = RunColumns(
        key="d" * 64,
        reducer_set_identity="0" * 64,
        statistics=columns,
        floored={name: None for name in values},
        volumes={name: None for name in values},
    )
    return SimpleNamespace(name="sensed", statistics=tuple(statistics), implausibility_cut=3), run


SENSED = {
    "up": ("upper", [("below", 0.5), ("at", 1.0), ("above", 3.0)]),
    "low": ("lower", [("above", 1.5), ("at", 1.0), ("below", -1.0)]),
    "both": ("two_sided", [("above", 3.0)]),
}
"""An upper, a lower and a two-sided statistic around the target 1: each limit satisfied below
(upper) or above (lower) it, at it, and violated by 2 on its wrong side."""


class TestOneSidedScore(unittest.TestCase):
    """A limit counts only on its wrong side (:func:`mimic_bench.fit_definition.sided`). With the
    denominator 2 of :func:`sensed_fit_and_run` and the weight 3:

        up:   y 0.5, 1.0 -> residual 0, chi2 0;   y 3.0  -> (3 - 1) / 2 = 1,   chi2 3 x 1 = 3
        low:  y 1.5, 1.0 -> residual 0, chi2 0;   y -1.0 -> (-1 - 1) / 2 = -1, chi2 3 x 1 = 3
        both: y 3.0      -> 1 (two-sided, as without a sense), chi2 3
    """

    def scored(self):
        return score(*sensed_fit_and_run(SENSED))

    def test_known_good_the_residual_is_zero_on_the_satisfied_side(self):
        result = self.scored()
        self.assertEqual(
            [(c.statistic, c.label, c.residual) for c in result.columns],
            [
                ("up", "below", 0.0),
                ("up", "at", 0.0),
                ("up", "above", 1.0),
                ("low", "above", 0.0),
                ("low", "at", 0.0),
                ("low", "below", -1.0),
                ("both", "above", 1.0),
            ],
        )
        judged = consistency(*sensed_fit_and_run(SENSED))
        self.assertEqual(judged.I, (0.0, 0.0, 1.0, 0.0, 0.0, 1.0, 1.0))

    def test_known_good_the_weighted_chi2_is_zero_on_the_satisfied_side(self):
        result = self.scored()
        self.assertEqual([c.chi2 for c in result.columns], [0.0, 0.0, 3.0, 0.0, 0.0, 3.0, 3.0])
        self.assertEqual(result.per_statistic(), {"up": 3.0, "low": 3.0, "both": 3.0})
        self.assertEqual(result.total, 9.0)

    def test_known_bad_a_sign_reversed_rule_fails_it(self):
        """The control: with upper and lower swapped, the satisfied side would count and the wrong
        side would not, so the residuals differ from the test's above."""
        real = scoring_module.sided
        swap = {"upper": "lower", "lower": "upper"}
        reversed_rule = mock.patch.object(
            scoring_module, "sided", lambda d, s: real(d, swap.get(s, s))
        )
        with reversed_rule:
            result = self.scored()
        self.assertEqual(
            [c.residual for c in result.columns], [-0.25, 0.0, 0.0, 0.25, 0.0, 0.0, 1.0]
        )

    def test_a_column_without_a_value_is_unevaluable_for_every_sense(self):
        """y NaN: residual NaN and chi2 +inf under upper, lower and two-sided alike, never 0."""
        for sense in ("upper", "lower", "two_sided"):
            with self.subTest(sense=sense):
                result = score(*sensed_fit_and_run({"s": (sense, [("x", math.nan)])}))
                [column] = result.columns
                self.assertTrue(math.isnan(column.residual))
                self.assertEqual((column.chi2, result.total), (math.inf, math.inf))
                self.assertEqual(result.missing, (("s", "x"),))

    def test_the_document_marks_the_sensed_columns_and_the_rule(self):
        """``sense`` on the limits' columns only; the rule gains the one-sided sentence."""
        document = self.scored().as_json()
        self.assertEqual(
            [c.get("sense") for c in document["columns"]],
            ["upper"] * 3 + ["lower"] * 3 + [None],
        )
        self.assertEqual(document["rule"], f"{SCORE_NOTE}. {scoring_module.ONE_SIDED_NOTE}")
        two_sided = score(*sensed_fit_and_run({"both": SENSED["both"]})).as_json()
        self.assertEqual(two_sided["rule"], SCORE_NOTE)
        self.assertNotIn("sense", two_sided["columns"][0])


class TestTwoSidedScoreUnchanged(ScoreCase):
    SHA256 = "982d309fb96ae49d37de2784f0f51bd0f15f947fb7aeb624045be45b07839783"
    """The SHA-256 of the canonical JSON of :meth:`test_the_score_document_is_bit_identical`'s
    score document, recorded with the code before ``sense`` existed."""

    def test_the_score_document_is_bit_identical(self):
        """mf masked at [9, 9.1) (an empty bin, scored at its floored value; two unmasked columns)
        and frac (weight 2) at snapshots 4 and 3: the document of a fit without a sense."""
        fit = self.load_fit(
            fit_statistic("mf", TABLE_LINEAR, {"centres": [9.05]}),
            fit_statistic("frac", ASSUMED, {"snapshots": [4, 3]}, weight=2),
        )
        result = score(fit, self.run_of(1, stored(mf_counts=(0, 5, 5))))
        document = canonical_json(result.as_json()).encode("utf-8")
        self.assertEqual(sha256_bytes(document), self.SHA256)


class TestWeightedResiduals(ScoreCase):
    """The polish's residuals (:func:`weighted_residuals`): ``sqrt(w_s) x r_k`` per masked column,
    from the score's own columns, so their sum of squares is the score."""

    def test_known_good_their_sum_of_squares_is_the_score(self):
        """``mf`` (weight 1) masked at [9, 9.1) and [9.1, 9.2), its first bin empty (a zero
        count, scored at its floored value), and ``frac`` (weight 2) at snapshots 4 and 3:
        snapshot 4's residual is sqrt(5) (worked in TestScore), so its weighted residual is
        sqrt(2) x sqrt(5) = sqrt(10). The sum of squares equals the score to a relative 1e-12."""
        fit = self.load_fit(
            fit_statistic("mf", TABLE_LINEAR, {"centres": [9.05, 9.15]}),
            fit_statistic("frac", ASSUMED, {"snapshots": [4, 3]}, weight=2),
        )
        run = self.run_of(1, stored(mf_counts=(0, 5, 5)))
        result = score(fit, run)
        self.assertEqual(result.floored, (("mf", "[9, 9.1)"),))
        vector = weighted_residuals(fit, run)
        self.assertEqual(vector.shape, (4,))
        self.assertAlmostEqual(vector[2], math.sqrt(10.0), places=12)
        np.testing.assert_allclose(
            vector, [math.sqrt(c.weight) * c.residual for c in result.columns], rtol=1e-15
        )
        self.assertTrue(math.isfinite(result.total))
        self.assertLessEqual(abs(float(np.sum(vector**2)) - result.total), 1e-12 * result.total)

    def test_known_bad_a_column_without_a_value_is_not_finite(self):
        """The median's empty fitted bin has no value: its residual is NaN, so the polish scores
        the point +inf, as the score does."""
        fit = self.load_fit(fit_statistic("median", BOOTSTRAP, {"columns": ["[9, 10)"]}))
        run = self.run_of(1, stored(median=(6.3, 1)))
        self.assertEqual(score(fit, run).total, math.inf)
        self.assertTrue(np.all(np.isnan(weighted_residuals(fit, run))))
