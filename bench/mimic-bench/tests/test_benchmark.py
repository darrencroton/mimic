"""The benchmark (:mod:`mimic_bench.benchmark`): a run's columns under the zero-count rule, its
score, residuals and consistency label, the swarms' agreement, and the ``benchmark`` command end to
end.

The score controls use test_fit_definition's fixture repository with the outside statistic
``frac`` (an analytic target 0.25 with the assumed sigma 0.05; its transform gives ``y = above /
n`` and the binomial variance ``y (1 - y) / n``) and runs written into a store by hand
(:func:`common.write_store_run`), each reduction's definition recording a volume of
:data:`VOLUME` for the mass function ``mf`` (bins [9, 9.1), [9.1, 9.2), [9.2, 9.3)).

The command runs on a fake Mimic root (:func:`common.fake_mimic_root`) carrying the test spec
``tests/specs/mini-store-test.yaml``, an emulator fitted to analytic functions
(:func:`common.save_fixture_emulator`) and a region directory written here with the fields
``region --posterior`` writes and the benchmark reads (:func:`write_region_directory`).

The held-back check controls use test_target_kinds' :func:`rows_spec_raw` (the density ``dens``
held back, snapshot 3 matched to three rows of ``fixdens_rows``) with runs written by hand: the
residuals and chi^2 per point worked out here, every row its own point; a column without a model
value; the thresholds passed in; a target kind without ``observed_rows`` (its multi-row column
counted without real data); a check definition refused by every objective; and the ``check``
command's ``check.json``, never replaced, and its exits.
"""

import ast
import contextlib
import dataclasses
import io
import json
import math
import os
import re
import shutil
import sys
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np
import yaml

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import mimic_bench.benchmark as benchmark_module  # noqa: E402
import mimic_bench.benchmark_base as base_module  # noqa: E402
import mimic_bench.check as check_module  # noqa: E402
import mimic_bench.cli as cli  # noqa: E402
import mimic_bench.confirm as confirm_module  # noqa: E402
import mimic_bench.design as design_module  # noqa: E402
import mimic_bench.polish as polish_module  # noqa: E402
import mimic_bench.region as region_module  # noqa: E402
import mimic_bench.scoring as scoring_module  # noqa: E402
import mimic_bench.search as search_module  # noqa: E402
import mimic_bench.searches as searches_module  # noqa: E402
import test_store  # noqa: E402
from common import (  # noqa: E402
    FAKE_MIMIC_MODE,
    FAKE_MIMIC_RUNS,
    MALFORMED_ATTEMPTS,
    assert_approx,
    class_tmp_path,
    fake_calibration_mimic_script,
    fake_mimic_root,
    in_process_mimic,
    malform_record,
    rebuild_fake_mimic,
    require_mimic_executable,
    run_named_set,
    save_fixture_emulator,
    tmp_path,
    write_proposed_design,
    write_store_design,
    write_store_run,
)
from mimic_bench.adopt import adopt_command  # noqa: E402
from mimic_bench.agreement import (  # noqa: E402
    agreement,
    null_agreement,
    start_batch_best,
)
from mimic_bench.benchmark import (  # noqa: E402
    benchmark_verdict,
    load_region_inputs,
    verdict_line,
)
from mimic_bench.benchmark_base import (  # noqa: E402
    BENCHMARK_FORMAT_VERSION,
    CHECK_NOTE,
    CONSISTENT,
    OUTSIDE,
    POLISH,
    SCORE_NOTE,
    SWARM,
    BenchmarkError,
    default_size,
)
from mimic_bench.calibration_spec import load_calibration_spec, with_box  # noqa: E402
from mimic_bench.check import check, check_command, checks_directory  # noqa: E402
from mimic_bench.component_contracts import (  # noqa: E402
    ObservedColumn,
    TargetColumn,
    canonical_json,
    column_of,
)
from mimic_bench.fit_definition import (  # noqa: E402
    FitDefinitionError,
    FitStatistic,
    load_check_definition,
    load_fit_definition,
)
from mimic_bench.polish import TRR_STOP_REASONS  # noqa: E402
from mimic_bench.posterior import (  # noqa: E402
    Draws,
    Interval,
    ParameterSummary,
    Summary,
    classify,
    sampled_parameters,
    summarise,
)
from mimic_bench.provenance import sha256_bytes  # noqa: E402
from mimic_bench.reduction import reducer_set_identity  # noqa: E402
from mimic_bench.scoring import consistency, score, weighted_residuals  # noqa: E402
from mimic_bench.searches import (  # noqa: E402
    SwarmPoint,
    SwarmRun,
    check_region_substeps,
    faces_of,
    planned_keys,
    polish_set_name,
    run_searches,
    swarm_hash,
    swarm_set_name,
)
from mimic_bench.sensitivity import SensitivityError  # noqa: E402
from mimic_bench.statistic_columns import LOG10E  # noqa: E402
from mimic_bench.statistics import load_mimic_helpers  # noqa: E402
from mimic_bench.store import (
    load_record,
    malformed_record,
    plan_runs,
    read_record,
    unreadable_record,
)
from mimic_bench.store_designs import SET_NAME_PATTERN, recorded_mapping, stored_design
from mimic_bench.store_files import LOCK_NAME, PlannedKeysChanged, StoreLock
from mimic_bench.store_inputs import (
    INPUTS_HASH_CACHE,
    Lineage,
    prepare_inputs,
    read_lineage,
    run_time_inputs,
    write_lineage,
)
from mimic_bench.swarm import minimise  # noqa: E402
from mimic_bench.training import (  # noqa: E402
    VARIANCE_FLOOR,
    RunColumns,
    TrainingError,
    run_columns,
)
from mimic_bench.validation import emulator_gate  # noqa: E402
from test_extensions import FRACTION_FILE, fraction_statistic  # noqa: E402
from test_fit_definition import BOOTSTRAP, FitCase, fit_spec_raw  # noqa: E402
from test_store import raw_mini_spec  # noqa: E402
from test_target_kinds import (  # noqa: E402
    ASSUMED,
    COLUMNS_FILE,
    ROWLESS_TARGET_SOURCE,
    TABLE_SUM,
    analytic_target,
    check_raw,
    check_statistic,
    fit_raw,
    fit_statistic,
    rows_spec_raw,
)
from test_validation import CRITERION, write_gate_record  # noqa: E402

VOLUME = 1.0e6
"""The mass function's volume the fixture reductions record (Mpc^3)."""

EDGES = [9.0, 9.1, 9.2, 9.3]
"""The mass function's stored model edges."""

TABLE_LINEAR = {"kind": "table_linear", "column": "sigma_phi"}


def spec_raw() -> dict:
    """test_fit_definition's fit spec with the outside kind and ``frac`` (analytic 0.25)."""
    raw = fit_spec_raw()
    raw["extensions"] = [FRACTION_FILE, COLUMNS_FILE]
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
        "frac": {"n": [frac[0][0], frac[1][0]], "above": [frac[0][1], frac[1][1]]},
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
            ("1" * 64, self.STATISTICS, "not verified"),
            ("2" * 64, self.STATISTICS, "no reduction"),
            ("3" * 64, self.STATISTICS, "not a finite positive number"),
            ("4" * 64, self.STATISTICS, "no stored run"),
            ("2" * 64, ("nothing",), "not the spec's"),
        )
        for key, statistics, fragment in cases:
            with self.subTest(fragment=fragment), StoreLock(self.store):
                with self.assertRaisesRegex(TrainingError, fragment):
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
                with self.assertRaisesRegex(TrainingError, "no masked column"):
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


def dens_stored(density=(10**-1.9, 10**-1.75, 10**-0.9), total=(100, 100, 100)) -> dict:
    """A run's stored density at snapshots 4, 3, 2: ``y = log10 density`` where the sum is
    positive, ``V = LOG10E^2 sum_sq / sum^2`` (sum_sq = sum, so LOG10E^2 / 100 = 0.00188612)."""
    return {"dens": {"density": list(density), "sum": list(total), "sum_sq": list(total)}}


CHECK_V = LOG10E**2 / 100
"""The fixture density's noise variance at every snapshot (sum = sum_sq = 100)."""


class CheckCase(FitCase):
    """A store of hand-made runs under :func:`test_target_kinds.rows_spec_raw`'s spec (``dens``
    held back, snapshot 3 matched to rows 1, 2, 3 of ``fixdens_rows``) and its check definitions."""

    def setUp(self):
        super().setUp()
        self.spec_path = self.write(self.spec_raw(), "spec.yaml")
        self.spec = load_calibration_spec(self.spec_path, self.root)
        self.store = self.spec.store
        self.store.mkdir(parents=True, exist_ok=True)
        self.identity = reducer_set_identity(self.spec, load_mimic_helpers(self.root))
        self.check_path = self.write(self.check_raw(), "check.yaml")

    def spec_raw(self) -> dict:
        return rows_spec_raw()

    def check_raw(self, **changes) -> dict:
        return check_raw(check_statistic("dens", TABLE_SUM, {"snapshots": [4, 3, 2]}, **changes))

    def load_check(self, **changes):
        return load_check_definition(self.write(self.check_raw(**changes), "c.yaml"), self.spec)

    def run_of(self, key_number: int, statistics: dict):
        key = f"{key_number:064x}"
        write_store_run(self.store, key, [], statistics, self.identity)
        with StoreLock(self.store):
            return run_columns(self.spec, self.store, key, ("dens",))


class TestCheck(CheckCase):
    def test_known_good_residuals_and_chi2_by_hand_every_row_its_own_point(self):
        """The run: y = -1.9, -1.75, -0.9 at snapshots 4, 3, 2, V = LOG10E^2 / 100 = 0.00188612;
        sigma_disc 0. r = (y - z) / sqrt(sigma^2 + V) per point:

        * snap004, row 0 (z -1.9, sigma 0.08): 0;
        * snap003, row 1 (-1.8, 0.05): 0.05 / sqrt(0.0025 + 0.00188612) = 0.754970;
        * snap003, row 2 (-1.7, 0.06): -0.05 / sqrt(0.0036 + 0.00188612) = -0.675052;
        * snap003, row 3 (-1.6, 0.09): -0.15 / sqrt(0.0081 + 0.00188612) = -1.501042;
        * snap002, row 4 (-1.3, 0.11): 0.4 / sqrt(0.0121 + 0.00188612) = 3.382294.

        chi^2 = 0 + 0.569980 + 0.455695 + 2.253127 + 11.439913 = 14.718720 over 5 points: 2.943744
        per point, above 1.5; one point beyond 3 sigma: fails. Known-bad: the rows were never
        combined into one snap003 point (three points, five in all, each with its own target)."""
        result = check(
            self.load_check(),
            self.run_of(1, dens_stored()),
            chi2_per_point_limit=1.5,
            sigma_limit=3,
        )
        (dens,) = result.statistics
        expected = [0.0, 0.754970, -0.675052, -1.501042, 3.382294]
        self.assertEqual(len(dens.points), 5)
        self.assertEqual(
            [p.label for p in dens.points], ["snap004", "snap003", "snap003", "snap003", "snap002"]
        )
        self.assertEqual([p.rows for p in dens.points], [(0,), (1,), (2,), (3,), (4,)])
        self.assertEqual([p.target for p in dens.points], [-1.9, -1.8, -1.7, -1.6, -1.3])
        for point, residual in zip(dens.points, expected, strict=True):
            self.assertAlmostEqual(point.residual, residual, places=6)
            self.assertAlmostEqual(point.chi2, point.residual**2, places=15)
            self.assertAlmostEqual(point.variance, CHECK_V, places=15)
        self.assertAlmostEqual(dens.chi2, 14.718720, places=5)
        self.assertAlmostEqual(dens.chi2_per_point, 2.943744, places=5)
        self.assertEqual((dens.beyond, dens.passes), (1, False))
        self.assertEqual((dens.declared, dens.masked, dens.without_real_data), (3, 3, ()))
        document = result.as_json()["statistics"][0]
        self.assertEqual(document["denominators"]["points"], 5)
        self.assertEqual(document["points_from"], "observed_rows")
        self.assertEqual(document["points_beyond_sigma_limit"], 1)

    def test_sigma_disc_enters_every_point(self):
        """sigma_disc 0.1 adds 0.01 to each denominator: snap003 row 1 r = 0.05 / sqrt(0.0025 +
        0.01 + 0.00188612) = 0.416868; snap002 0.4 / sqrt(0.0121 + 0.01 + 0.00188612) = 2.582736."""
        result = check(
            self.load_check(sigma_disc=0.1),
            self.run_of(1, dens_stored()),
            chi2_per_point_limit=1.5,
            sigma_limit=3,
        )
        points = result.statistics[0].points
        self.assertAlmostEqual(points[1].residual, 0.416868, places=6)
        self.assertAlmostEqual(points[4].residual, 2.582736, places=6)
        self.assertEqual(result.statistics[0].beyond, 0)

    def test_the_thresholds_are_passed_in(self):
        """The same run passes with limits 3.0 and 3.5 (2.943744 <= 3, 3.382294 <= 3.5); no
        threshold is built in, and an invalid one is refused."""
        run = self.run_of(1, dens_stored())
        loose = check(self.load_check(), run, chi2_per_point_limit=3.0, sigma_limit=3.5)
        self.assertEqual((loose.statistics[0].beyond, loose.statistics[0].passes), (0, True))
        for limits in ((0, 3), (1.5, math.nan), (True, 3), (1.5, -1)):
            with self.subTest(limits=limits):
                with self.assertRaisesRegex(BenchmarkError, "finite positive"):
                    check(
                        self.load_check(),
                        run,
                        chi2_per_point_limit=limits[0],
                        sigma_limit=limits[1],
                    )

    def test_known_bad_a_column_without_a_model_value_is_inf_and_beyond(self):
        """Snapshot 3's sum 0: no run value, and the density transform has no floored value, so
        each of its three points has chi^2 +inf, counts beyond the limit and is listed."""
        run = self.run_of(1, dens_stored(total=(100, 0, 100)))
        result = check(self.load_check(), run, chi2_per_point_limit=1.5, sigma_limit=3)
        dens = result.statistics[0]
        self.assertEqual(dens.without_model_value, ("snap003",) * 3)
        self.assertEqual((dens.chi2, dens.beyond, dens.passes), (math.inf, 4, False))
        self.assertTrue(all(math.isnan(p.residual) for p in dens.points[1:4]))
        self.assertIsNone(result.as_json()["statistics"][0]["chi2"])

    def test_known_bad_a_check_definition_never_reaches_an_objective(self):
        """score, consistency and run_searches refuse a check definition; check refuses a fit
        definition."""
        check_definition = self.load_check()
        run = self.run_of(1, dens_stored())
        for judge in (score, consistency):
            with self.subTest(judge=judge.__name__):
                with self.assertRaisesRegex(BenchmarkError, "never an objective"):
                    judge(check_definition, run)
        with self.assertRaisesRegex(BenchmarkError, "never an objective"):
            run_searches(self.spec, self.store, check_definition, None, None, (1,))
        raw = rows_spec_raw(held_back=False)
        spec = load_calibration_spec(self.write(raw, "spec.yaml"), self.root)
        fit = load_fit_definition(
            self.write(fit_raw(fit_statistic("dens", TABLE_SUM, {"snapshots": [4]})), "f.yaml"),
            spec,
        )
        with self.assertRaisesRegex(BenchmarkError, "takes a check definition"):
            check(fit, run, chi2_per_point_limit=1.5, sigma_limit=3)


class TestOneSidedCheck(CheckCase):
    def test_a_sensed_check_statistic_counts_only_its_wrong_side(self):
        """TestCheck's run and points (residuals 0, 0.754970, -0.675052, -1.501042, 3.382294):
        ``upper`` keeps the positive ones and gives 0 to the rest, ``lower`` the reverse; each
        point records the sense, and the rule gains the one-sided sentence."""
        run = self.run_of(1, dens_stored())
        two_sided = check(self.load_check(), run, chi2_per_point_limit=1.5, sigma_limit=3)
        residuals = [p.residual for p in two_sided.statistics[0].points]
        for sense, kept in (("upper", lambda r: r > 0), ("lower", lambda r: r < 0)):
            with self.subTest(sense=sense):
                result = check(
                    self.load_check(sense=sense), run, chi2_per_point_limit=1.5, sigma_limit=3
                )
                points = result.statistics[0].points
                expected = [r if kept(r) else 0.0 for r in residuals]
                self.assertEqual([p.residual for p in points], expected)
                self.assertEqual([p.chi2 for p in points], [r**2 for r in expected])
                document = result.as_json()
                self.assertEqual({p["sense"] for p in document["statistics"][0]["points"]}, {sense})
                self.assertEqual(document["rule"], f"{CHECK_NOTE}. {scoring_module.ONE_SIDED_NOTE}")
        self.assertEqual(sum(1 for r in residuals if r > 0), 2)
        self.assertEqual(sum(1 for r in residuals if r < 0), 2)
        self.assertEqual(two_sided.as_json()["rule"], CHECK_NOTE)
        self.assertNotIn("sense", two_sided.as_json()["statistics"][0]["points"][0])


class TestCheckWithoutRows(CheckCase):
    """A target kind without ``observed_rows``: the multi-row column has no observed value and is
    counted among the columns without real data; the others are compared."""

    def spec_raw(self) -> dict:
        raw = rows_spec_raw(kind="rowless")
        raw["extensions"] = [self.write_extension("ext/rowless.py", ROWLESS_TARGET_SOURCE)]
        return raw

    def test_known_bad_the_multi_row_column_is_reported_without_real_data(self):
        result = check(
            self.load_check(),
            self.run_of(1, dens_stored()),
            chi2_per_point_limit=1.5,
            sigma_limit=3,
        )
        dens = result.statistics[0]
        self.assertEqual([p.label for p in dens.points], ["snap004", "snap002"])
        self.assertEqual([label for label, _ in dens.without_real_data], ["snap003"])
        self.assertIn("matched to 3 table rows", dens.without_real_data[0][1])
        # chi^2 per point over the two points with data: (0 + 3.382294^2) / 2 = 5.719957.
        self.assertAlmostEqual(dens.chi2_per_point, 3.382294**2 / 2, places=4)
        denominators = result.as_json()["statistics"][0]["denominators"]
        self.assertEqual(
            denominators,
            {
                "declared_columns": 3,
                "masked_columns": 3,
                "columns_with_real_data": 2,
                "columns_without_real_data": 1,
                "points": 2,
            },
        )


class TestCheckCommand(CheckCase):
    def setUp(self):
        super().setUp()
        self.key = f"{1:064x}"
        self.run_of(1, dens_stored())

    def main(self, *arguments):
        argv = ["check", "--spec", str(self.spec_path), "--check", str(self.check_path)]
        argv += list(arguments)
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(cli, "REPO_ROOT", self.root):
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                status = cli.main(argv)
        return status, out.getvalue(), err.getvalue()

    def path(self) -> Path:
        identity = load_check_definition(self.check_path, self.spec).identity
        return checks_directory(self.store, identity, self.key) / "check.json"

    def test_known_good_writes_check_json_with_every_identity(self):
        status, out, err = self.main("--run", self.key)
        self.assertEqual(status, 0, err)
        path = self.path()
        self.assertEqual(path.parent.name, f"{path.parent.name[:64]}-{self.key}")
        document = json.loads(path.read_text())
        check_definition = load_check_definition(self.check_path, self.spec)
        self.assertEqual(document["run"], self.key)
        self.assertEqual(document["spec"]["sha256"], sha256_bytes(self.spec_path.read_bytes()))
        self.assertEqual(document["reducer_set_identity"], self.identity)
        self.assertEqual(document["check_definition"]["identity"], check_definition.identity)
        self.assertEqual(
            document["check_definition"]["sha256"], sha256_bytes(self.check_path.read_bytes())
        )
        self.assertRegex(document["scoring_code_sha256"], r"^[0-9a-f]{64}$")
        statistic = document["check"]["statistics"][0]
        self.assertEqual(
            (document["check"]["chi2_per_point_limit"], document["check"]["sigma_limit"]),
            (1.5, 3.0),
        )
        self.assertAlmostEqual(statistic["chi2_per_point"], 2.943744, places=5)
        self.assertEqual([p["rows"] for p in statistic["points"]], [[0], [1], [2], [3], [4]])
        self.assertIn("wrote", out)
        self.assertIn("dens: 5 points", out)

    def record_run_inputs(self, key: str, run_inputs: dict) -> None:
        path = self.store / "runs" / key / "record.json"
        record = json.loads(path.read_text())
        record["attempts"][-1]["run_inputs"] = run_inputs
        path.write_text(json.dumps(record, indent=2))

    def test_a_simulation_info_that_cannot_be_read_is_an_error_not_an_internal_error(self):
        """``check`` reads the run-time inputs of a run that records them; a file that cannot be
        read then (removed after the spec was loaded, which itself refuses a spec whose file is
        absent) is the command's error, exit 2 with the file named, not an uncaught exception."""
        self.record_run_inputs(self.key, run_time_inputs(self.spec))
        info = self.root / "simulations" / self.spec.simulation / "simulation_info.yaml"
        real = check_module.run_time_inputs

        def removed_then_read(spec):
            info.unlink()
            return real(spec)

        with mock.patch.object(check_module, "run_time_inputs", removed_then_read):
            status, _, err = self.main("--run", self.key)
        self.assertEqual(status, 2)
        self.assertIn(str(info), err)
        self.assertNotIn("internal error", err)
        self.assertFalse((self.store / "checks").exists())

    def test_a_run_made_under_other_run_time_inputs_is_refused_and_writes_nothing(self):
        """A run whose latest attempt records the current run-time inputs is checked; one that
        records other ones exits 1 naming the role, before anything is written; one that records
        none is checked as before."""
        current = run_time_inputs(self.spec)
        self.record_run_inputs(self.key, current)
        self.assertEqual(self.main("--run", self.key)[0], 0)
        other = f"{2:064x}"
        self.run_of(2, dens_stored())
        self.record_run_inputs(other, {**current, "simulation_info": "0" * 64})
        status, _, err = self.main("--run", other)
        self.assertEqual(status, 1)
        self.assertIn("simulation_info recorded " + "0" * 12, err)
        [written] = (self.store / "checks").iterdir()  # only the first run's check
        self.assertTrue(written.name.endswith(self.key))

    def test_a_rerun_writes_nothing_and_other_content_is_refused(self):
        """The same check again: the same bytes, nothing rewritten (exit 0). A check.json of other
        content under the name is refused (exit 1) and kept: a written check is never replaced."""
        self.assertEqual(self.main("--run", self.key)[0], 0)
        path = self.path()
        before = path.stat().st_mtime_ns
        status, out, _ = self.main("--run", self.key)
        self.assertEqual(status, 0)
        self.assertIn("unchanged", out)
        self.assertEqual(path.stat().st_mtime_ns, before)
        document = json.loads(path.read_text())
        document["scoring_code_sha256"] = "0" * 64
        document["check"]["sigma_limit"] = 2.0
        path.write_text(json.dumps(document, indent=2) + "\n")
        altered = path.read_bytes()
        status, _, err = self.main("--run", self.key)
        self.assertEqual(status, 1)
        self.assertIn("it differs in check, scoring_code_sha256", err)
        self.assertIn("never replaced", err)
        self.assertEqual(path.read_bytes(), altered)

    def test_paths_spelled_otherwise_are_the_same_check(self):
        """The same check run with relative paths from one working directory and with absolute
        paths from another exits 0 both times and leaves check.json byte-unchanged (the paths are
        recorded resolved). A written file whose recorded paths differ from this run's (the same
        files, identified by their SHA-256, recorded elsewhere) is the same check: unchanged, not
        rewritten."""
        here = Path.cwd()
        self.addCleanup(os.chdir, here)
        os.chdir(self.spec_path.parent)
        argv = ["check", "--spec", self.spec_path.name]
        argv += ["--check", os.path.relpath(self.check_path), "--run", self.key]
        with mock.patch.object(cli, "REPO_ROOT", self.root):
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(
                io.StringIO()
            ):
                self.assertEqual(cli.main(argv), 0)
        path = self.path()
        written, before = path.read_bytes(), path.stat().st_mtime_ns
        document = json.loads(written)
        self.assertEqual(document["spec"]["source"], str(self.spec_path.resolve()))
        self.assertEqual(document["check_definition"]["source"], str(self.check_path.resolve()))
        os.chdir(tmp_path(self))
        status, out, err = self.main("--run", self.key)  # absolute paths
        self.assertEqual(status, 0, err)
        self.assertIn("unchanged", out)
        self.assertEqual((path.read_bytes(), path.stat().st_mtime_ns), (written, before))
        document["spec"]["source"] = "/elsewhere/spec.yaml"
        document["check_definition"]["source"] = "relative/check.yaml"
        path.write_text(json.dumps(document, indent=2) + "\n")
        recorded = path.read_bytes()
        status, out, err = self.main("--run", self.key)
        self.assertEqual(status, 0, err)
        self.assertIn("unchanged", out)
        self.assertEqual(path.read_bytes(), recorded)

    def test_the_benchmarks_best_run_gives_the_same_file(self):
        """--benchmark names the best run a benchmark.json of the same spec file records, of
        format 3; the file is the one --run writes (how the run was named is not part of it)."""
        self.assertEqual(self.main("--run", self.key)[0], 0)
        written = self.path().read_bytes()
        spec_sha = sha256_bytes(self.spec_path.read_bytes())
        names = [p.name for p in self.spec.parameters.searched]
        recorded = {
            "without on_face and domain": ({"key": self.key}, {}),
            "with on_face and domain": (
                {"key": self.key, "on_face": dict.fromkeys(names)},
                {"search": {"domain": "unit_cube"}},
            ),
        }
        for label, (best, settings) in recorded.items():
            with self.subTest(label):
                benchmark = tmp_path(self) / "benchmark.json"
                benchmark.write_text(
                    json.dumps(
                        {
                            "format_version": BENCHMARK_FORMAT_VERSION,
                            "spec": {"sha256": spec_sha},
                            "searched": names,
                            "settings": settings,
                            "best": best,
                        }
                    )
                )
                status, out, err = self.main("--benchmark", str(benchmark))
                self.assertEqual(status, 0, err)
                self.assertIn(f"the best run of {benchmark}", out)
                self.assertEqual(self.path().read_bytes(), written)

    def test_known_bad_refused_inputs_exit_1(self):
        """A run key that is not one, and one that is not stored (a refused benchmark file is
        tested with the readers, in test_report)."""
        cases = ((("--run", "ABC"), "is not a run key"), (("--run", "2" * 64), "no stored run"))
        for arguments, fragment in cases:
            with self.subTest(fragment=fragment):
                status, _, err = self.main(*arguments)
                self.assertEqual(status, 1, err)
                self.assertIn(fragment, err)
        self.assertFalse((self.store / "checks").exists())

    def test_known_bad_a_fit_definition_is_not_a_check(self):
        """A fit definition given as --check is refused (exit 1); the check command function also
        refuses both or neither of a run and a benchmark."""
        raw = fit_raw(fit_statistic("mf", TABLE_LINEAR, {"centres": [9.05]}))
        self.check_path = self.write(raw, "fit.yaml")
        status, _, err = self.main("--run", self.key)
        self.assertEqual(status, 1)
        self.assertIn("a check definition takes no implausibility_cut", err)
        for keywords in ({}, {"run_key": self.key, "benchmark_file": Path("x")}):
            with self.subTest(keywords=keywords):
                with self.assertRaisesRegex(BenchmarkError, "exactly one of --run and --benchmark"):
                    check_command(self.spec_path, self.root, self.check_path, **keywords)

    def test_usage_mistakes_exit_2(self):
        for arguments in ((), ("--run", self.key, "--benchmark", "x.json")):
            with self.subTest(arguments=arguments):
                with self.assertRaises(SystemExit) as caught:
                    with contextlib.redirect_stderr(io.StringIO()):
                        self.main(*arguments)
                self.assertEqual(caught.exception.code, 2)

    def test_known_bad_a_check_definition_given_to_benchmark_is_refused(self):
        """``benchmark --fit <check definition>`` exits 1 before anything is read from the store:
        the fit-definition loader refuses the file (no implausibility_cut)."""
        argv = ["benchmark", "--spec", str(self.spec_path), "--fit", str(self.check_path)]
        argv += ["--emulator", "0" * 64, "--region", str(tmp_path(self))]
        err = io.StringIO()
        with mock.patch.object(cli, "REPO_ROOT", self.root):
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                status = cli.main(argv)
        self.assertEqual(status, 1)
        self.assertIn("implausibility_cut: required key is missing", err.getvalue())
        with self.assertRaises(FitDefinitionError):
            load_fit_definition(self.check_path, self.spec)


def summary_of(widths: dict) -> Summary:
    """A posterior summary with, per parameter, a ``log`` scale on [1, 100] (scale coordinates
    0 to 2) and its 68% interval of the given width in the scale coordinate, starting at 0.5."""
    parameters = tuple(
        ParameterSummary(
            name,
            "log",
            (1.0, 100.0),
            (
                Interval(
                    0.68,
                    (0.25, 0.25 + width / 2.0),
                    (0.5, 0.5 + width),
                    (10**0.5, 10 ** (0.5 + width)),
                ),
            ),
            (0.5, 1.0, 10.0),
            (0.5, 1.0, 10.0),
            None,
        )
        for name, width in widths.items()
    )
    return Summary((0.68,), parameters, np.eye(len(widths)), 0.5, (), (), np.zeros(0), 0)


def swarms_of(scores, units):
    """Stand-in swarms: only each best point's score and unit coordinates are read."""
    return [
        SimpleNamespace(best=SimpleNamespace(score=s, unit=u))
        for s, u in zip(scores, units, strict=True)
    ]


class TestAgreement(unittest.TestCase):
    def test_known_good_agreement_with_the_values(self):
        """Scores 10, 11, 12.4: spread 2.4 against 2 + 0.05 x 10 = 2.5, agree. Parameter A (68%
        width 0.5 in log10) best at unit 0.3, 0.4, 0.45: scale 2u = 0.6, 0.8, 0.9, spread 0.3 <=
        0.5, agree; B is not passed as constrained, so it is not judged."""
        result = agreement(
            swarms_of([10.0, 11.0, 12.4], [(0.3, 0.0), (0.4, 1.0), (0.45, 0.5)]),
            summary_of({"A": 0.5, "B": 0.1}),
            ["A"],
            score_margin=2.0,
            score_fraction=0.05,
        )
        self.assertAlmostEqual(result.spread, 2.4, places=12)
        self.assertEqual((result.lowest, result.allowed), (10.0, 2.5))
        self.assertTrue(result.scores_agree)
        [a] = result.parameters
        np.testing.assert_allclose(a.values, [0.6, 0.8, 0.9])
        self.assertAlmostEqual(a.spread, 0.3, places=12)
        self.assertEqual(a.width, 0.5)
        self.assertTrue(a.agree and result.agree)

    def test_known_bad_disagreement_both_ways_and_thresholds_passed_in(self):
        """Scores 10, 12.6: spread 2.6 > 2.5; parameter A at unit 0.1 and 0.45: spread 0.7 > 0.5.
        A margin of 3 passes the scores; an infinite best score never agrees."""
        swarms = swarms_of([10.0, 12.6], [(0.1,), (0.45,)])
        summary = summary_of({"A": 0.5})
        result = agreement(swarms, summary, ["A"], score_margin=2.0, score_fraction=0.05)
        self.assertFalse(result.scores_agree)
        self.assertAlmostEqual(result.parameters[0].spread, 0.7, places=12)
        self.assertFalse(result.parameters[0].agree)
        self.assertFalse(result.agree)
        wider = agreement(swarms, summary, ["A"], score_margin=3.0, score_fraction=0.05)
        self.assertTrue(wider.scores_agree)
        infinite = agreement(
            swarms_of([10.0, math.inf], [(0.1,), (0.1,)]), summary, [], score_margin=100.0
        )
        self.assertFalse(infinite.scores_agree)
        self.assertEqual(infinite.spread, math.inf)


def swarm_run(start_scores, best_score, unit=(0.5,), start_unit=None):
    """A real :class:`SwarmRun` of a start batch scoring ``start_scores`` (generation 1, at
    ``start_unit``, by default ``unit``), a second generation point scoring ``best_score`` (its
    best, at ``unit``) and a polish point scoring far lower, which is no part of the start batch."""

    def point(generation, score, key, phase=SWARM, at=unit):
        return SwarmPoint(
            generation, "set", key, at, at, SUBSTEPS, key, score, None, "verified", phase=phase
        )

    start = tuple(
        point(1, score, f"k{i}", at=start_unit or unit) for i, score in enumerate(start_scores)
    )
    history = (*start, point(2, best_score, "best"), point(None, 0.5, "polish", phase=POLISH))
    return SwarmRun(
        1,
        len(start),
        2,
        ((0.0, 1.0),) * len(unit),
        SUBSTEPS,
        "h",
        "p",
        (),
        (),
        (),
        ("A",),
        history,
        history[-2],
        (),
        0,
        (),
        "swarm",
    )


class TestNullAgreement(unittest.TestCase):
    def test_the_start_batch_best_is_the_lowest_generation_one_point_the_earliest_on_a_tie(self):
        """Scores 3, 2, 2 at generation 1, 1 at generation 2 and 0.5 in a polish: the second
        point, not the later tie, the later generation or the polish. With every generation-1 point
        at +inf, the null best is +inf."""
        self.assertEqual(start_batch_best(swarm_run([3.0, 2.0, 2.0], 1.0)).key, "k1")
        self.assertEqual(start_batch_best(swarm_run([math.inf] * 2, 1.0)).score, math.inf)

    def test_known_good_the_null_is_the_agreement_of_the_start_batch_bests(self):
        """Start-batch bests 6.84, 5.55 and 6.05 spread 1.29 against 2 + 0.05 x 5.55 = 2.2775: the
        null's scores agree. It is :func:`agreement` of those bests, not of the searches' (5.0,
        5.1, 5.2, which spread 0.2 against 2.25), and of their coordinates: the start-batch bests
        sit at units 0.1, 0.5 and 0.9, so the null's parameter A differs, while the searches' bests
        all sit at 0.5 and agree. The thresholds are the ones passed (1 and 0 allow 1: differ)."""
        swarms = [
            swarm_run([7.5, 6.84, 9.0], 5.0, start_unit=(0.1,)),
            swarm_run([5.55, 8.0], 5.1, start_unit=(0.5,)),
            swarm_run([6.05, 6.5], 5.2, start_unit=(0.9,)),
        ]
        summary = summary_of({"A": 0.5})
        thresholds = {"score_margin": 2.0, "score_fraction": 0.05}
        null = null_agreement(swarms, summary, ["A"], **thresholds)
        self.assertEqual(null.scores, (6.84, 5.55, 6.05))
        self.assertAlmostEqual(null.spread, 1.29, places=12)
        self.assertAlmostEqual(null.allowed, 2.2775, places=12)
        self.assertTrue(null.scores_agree)
        self.assertEqual(
            null.as_json(),
            agreement(
                swarms_of([6.84, 5.55, 6.05], [(0.1,), (0.5,), (0.9,)]),
                summary,
                ["A"],
                **thresholds,
            ).as_json(),
        )
        self.assertFalse(null.parameters[0].agree or null.agree)
        searched = agreement(swarms, summary, ["A"], **thresholds)
        self.assertEqual(searched.scores, (5.0, 5.1, 5.2))
        self.assertTrue(searched.parameters[0].agree)
        strict = null_agreement(swarms, summary, ["A"], score_margin=1.0, score_fraction=0.0)
        self.assertEqual(
            (strict.score_margin, strict.score_fraction, strict.allowed), (1.0, 0.0, 1.0)
        )
        self.assertFalse(strict.scores_agree)

    def test_known_bad_a_start_batch_of_infinite_scores_never_agrees(self):
        null = null_agreement(
            [swarm_run([math.inf, math.inf], 1.0)] * 2, summary_of({"A": 0.5}), ["A"]
        )
        self.assertEqual(null.scores, (math.inf, math.inf))
        self.assertFalse(null.scores_agree)


class TestVerdict(unittest.TestCase):
    SUMMARY = summary_of({"A": 0.5})

    def verdict(
        self, scores, null_scores, constrained=("A",), units=((0.3,), (0.4,)), label=CONSISTENT
    ):
        """The verdict of searches scoring ``scores`` at ``units`` whose start batches scored
        ``null_scores`` (the null's parameter values are the searches')."""
        agreed = agreement(swarms_of(scores, units), self.SUMMARY, constrained)
        null = agreement(swarms_of(null_scores, units), self.SUMMARY, constrained)
        return benchmark_verdict(agreed, null, list(constrained), label)

    def test_known_good_an_agreement_the_null_does_not_share_is_not_vacuous(self):
        """Three searches whose bests (5.0, 5.1, 5.2) agree and whose start-batch bests (6, 12, 8)
        spread 6 against 2 + 0.05 x 6 = 2.3: the null's scores differ."""
        swarms = [swarm_run([6.0, 9.0], 5.0), swarm_run([12.0, 13.0], 5.1), swarm_run([8.0], 5.2)]
        agreed = agreement(swarms, self.SUMMARY, ["A"])
        null = null_agreement(swarms, self.SUMMARY, ["A"])
        self.assertTrue(agreed.agree)
        self.assertFalse(null.scores_agree)
        verdict = benchmark_verdict(agreed, null, ["A"], CONSISTENT)
        self.assertEqual(verdict["searches"], "agree")
        self.assertEqual(verdict["differ"], [])
        self.assertFalse(verdict["vacuous"])
        self.assertIsNone(verdict["vacuous_reason"])

    def test_known_bad_a_vacuous_pass_is_flagged_with_its_reason(self):
        """Start batches that already agree; no constrained parameter (also when the null agrees,
        and then that reason wins); a gate that does not agree is never vacuous."""
        cases = {
            "null control agrees": self.verdict([10.0, 11.0], [10.0, 11.5]),
            "no parameter constrained": self.verdict([10.0, 11.0], [10.0, 11.5], constrained=()),
        }
        for reason, verdict in cases.items():
            with self.subTest(reason):
                self.assertEqual(verdict["searches"], "agree")
                self.assertTrue(verdict["vacuous"])
                self.assertEqual(verdict["vacuous_reason"], reason)
        self.assertEqual(
            self.verdict([10.0, 11.0], [10.0, 20.0], constrained=())["vacuous_reason"],
            "no parameter constrained",
        )
        for null_scores in ([10.0, 11.0], [10.0, 20.0]):
            verdict = self.verdict([10.0, 20.0], null_scores)
            self.assertEqual(verdict["searches"], "disagree")
            self.assertFalse(verdict["vacuous"])
            self.assertIsNone(verdict["vacuous_reason"])

    def test_the_verdict_names_what_differs_and_the_line_states_it(self):
        """Scores differ; parameter A differs (units 0.1 and 0.45 spread 0.7 > 0.5); a best
        outside the region keeps its label; no run with a score has no label."""
        both = self.verdict([10.0, 20.0], [10.0, 20.0], units=((0.1,), (0.45,)), label=OUTSIDE)
        self.assertEqual((both["searches"], both["differ"]), ("disagree", ["scores", "A"]))
        self.assertEqual(both["best"], OUTSIDE)
        only_parameter = self.verdict([10.0, 11.0], [10.0, 20.0], units=((0.1,), (0.45,)))
        self.assertEqual(only_parameter["differ"], ["A"])
        for verdict in (both, self.verdict([10.0, 11.0], [10.0, 20.0], label=None)):
            line = verdict_line(verdict)
            self.assertTrue(line.startswith("benchmark verdict:"), line)
            self.assertIn(verdict["searches"], line)
            for name in verdict["differ"]:
                self.assertIn(name, line)
            self.assertIn(verdict["best"] or "no run has a score", line)
        vacuous = verdict_line(self.verdict([10.0, 11.0], [10.0, 11.5]))
        self.assertIn("null control agrees", vacuous)


# The command, end to end.

SUBSTEPS = 14
"""The region's SubSteps value (the test spec's range is [10, 20])."""

BOX = (0.3, 0.7)
"""Every searched parameter's unit range in the fixture region."""


def mini_fit() -> dict:
    """A fit definition on the test spec: smf_z0 at two bins of Baldry et al.'s table."""
    return {
        "name": "mini fit",
        "statistics": [
            {
                "name": "smf_z0",
                "weight": 1,
                "sigma_disc": 0.1,
                "error_model": TABLE_LINEAR,
                "mask": {"centres": [9.55, 10.05]},
            }
        ],
        "implausibility_cut": 3,
    }


def write_region_directory(
    directory: Path,
    spec,
    fit,
    emulator: str,
    *,
    empty: bool = False,
    seed: int = 0,
    substeps: int = SUBSTEPS,
    changes: dict | None = None,
    free: int | None = None,
    chain: np.ndarray | None = None,
    thinning: int = 1,
    levels: tuple[float, ...] = (0.68, 0.9, 0.9974),
) -> Path:
    """A region directory with the fields ``region --posterior`` writes and the benchmark reads:
    ``region.json`` (the spec file's SHA-256 and current reducer-set identity, SubSteps
    ``substeps``, each parameter's unit range :data:`BOX`, or none when ``empty``; with ``free``,
    only the first ``free`` parameters' ranges are :data:`BOX` and every other one is the single
    value [0.5, 0.5], a width that only shapes this record, since a search covers the whole unit
    cube; ``changes`` replaces top-level fields), ``posterior-draws.npz`` (``chain`` stored every
    ``thinning``-th step; by default a chain of 50 steps x 8 walkers uniform in the box, then the
    inert coordinate's column uniform on [0, 1], drawn after the searched columns so those are the
    same as without it) and ``posterior.json`` (format 2, recording the region's identities and
    SHA-256, the draws' SHA-256, the searched parameters, the inert coordinate's name and column and
    the summary of the whole ``chain`` at ``levels``)."""
    names = [parameter.name for parameter in spec.parameters.searched]
    identity = reducer_set_identity(spec, load_mimic_helpers(spec.repo_root))
    ranges = None
    if not empty:
        ranges = [
            {
                "name": name,
                "scale": "linear",
                "unit": list(BOX) if free is None or index < free else [0.5, 0.5],
            }
            for index, name in enumerate(names)
        ]
    region = {
        "format_version": 1,
        "fit_definition": {"identity": fit.identity},
        "emulator": emulator,
        "searched": names,
        "settings": {"n": 256, "seed": seed, "substeps": substeps, "inert": 0.5},
        "spec": {"source": str(spec.source), "sha256": sha256_bytes(spec.source.read_bytes())},
        "reducer_set_identity": identity,
        "training": {"identity": "1" * 64, "sets": ["fixture"]},
        "volume": {
            "fraction": 0.0 if empty else 0.1,
            "interval": [0.0, 0.2],
            "non_implausible": 0 if empty else 26,
            "sample": 256,
        },
        "ranges": ranges,
        **(changes or {}),
    }
    directory.mkdir(parents=True, exist_ok=True)
    region_bytes = (json.dumps(region, indent=2) + "\n").encode()
    (directory / "region.json").write_bytes(region_bytes)
    if chain is None:
        low, high = (0.0, 1.0) if empty else BOX
        rng = np.random.default_rng(seed)
        searched = rng.uniform(low, high, size=(50, 8, len(names)))
        chain = np.concatenate([searched, rng.uniform(0.0, 1.0, size=(50, 8, 1))], axis=2)
    buffer = io.BytesIO()
    np.savez(buffer, chain=chain[::thinning])
    (directory / "posterior-draws.npz").write_bytes(buffer.getvalue())
    levels = list(levels)
    summary = summarise(Draws(chain, sampled_parameters(spec), None, inert=True), levels)
    posterior = {
        "format_version": 2,
        "spec": region["spec"],
        "reducer_set_identity": region["reducer_set_identity"],
        "fit_definition": region["fit_definition"],
        "searched": names,
        "inert": {"name": spec.inert_control.name, "column": len(names)},
        "region": {"file": str(directory / "region.json"), "sha256": sha256_bytes(region_bytes)},
        "npz": {"file": "posterior-draws.npz", "sha256": sha256_bytes(buffer.getvalue())},
        "levels": levels,
        "settings": {"walkers": 8},
        "convergence": {"converged": True, "draws_short": False, "shortfall": []},
        "summary": summary.as_json(),
    }
    (directory / "posterior.json").write_text(json.dumps(posterior, indent=2) + "\n")
    return directory


class BenchmarkCase(unittest.TestCase):
    """A fake Mimic root with the test spec, a fixture emulator, a fit and a region directory.

    The fake ``./mimic`` runs in-process (:func:`common.in_process_mimic`): these classes launch it
    hundreds of times.

    The fixture emulator records training set ``fixture`` with training identity
    :data:`FIXTURE_TRAINING` and is fitted to analytic functions, so no stored run gives it
    training data: the training identity its sets give now under the current code (what
    :func:`mimic_bench.region.emulator_training` reads) is simulated, as
    ``self.current_training`` (the recorded one unless a test changes it, to simulate a stale
    emulator)."""

    FIXTURE_TRAINING = "1" * 64
    """The training identity :func:`common.save_fixture_emulator` records."""

    FREE = 2
    """The fixture region's free parameters (:func:`write_region_directory`'s ``free``): the
    other eleven are held at 0.5 in the region's ranges. A search covers the whole unit cube, so
    they do not limit it: every polish is over all thirteen parameters."""

    @staticmethod
    def cube(region):
        """The unit cube over the region's searched parameters: every search's box."""
        return ((0.0, 1.0),) * len(region.names)

    QUICK = (
        "--size",
        "3",
        "--generations",
        "2",
        "--workers",
        "3",
        "--starts",
        "1",
        "--polish-max-iterations",
        "1",
    )
    """Three searches of 3 particles and 2 batches, each polishing one start for one iteration."""

    SMALL = (
        "--size",
        "2",
        "--generations",
        "1",
        "--workers",
        "3",
        "--starts",
        "1",
        "--polish-max-iterations",
        "1",
    )
    """Three searches of 2 particles and 1 batch, each polishing one start for one iteration."""

    POLISHED = (
        "--size",
        "5",
        "--generations",
        "1",
        "--workers",
        "4",
        "--starts",
        "2",
        "--start-separation",
        "0.25",
        "--polish-max-iterations",
        "2",
    )
    """Three searches of 5 particles and 1 batch, each polishing two starts (at least a quarter of a
    gate unit apart) for at most two iterations."""

    BOX = None
    """The spec's box ``(first, last)``, or None for the test spec's own (files 0-7)."""

    def setUp(self):
        self.enterContext(in_process_mimic())
        self.base = tmp_path(self)
        raw = raw_mini_spec()
        raw["store"] = str(self.base / "store")
        if self.BOX is not None:
            raw["box"] = {"first_file": self.BOX[0], "last_file": self.BOX[1]}
        self.spec_path = self.base / "spec.yaml"
        self.spec_path.write_text(yaml.safe_dump(raw, sort_keys=False))
        self.root = fake_mimic_root(
            self.base, fake_calibration_mimic_script(), calibration_spec=self.spec_path
        )
        self.spec = load_calibration_spec(self.spec_path, self.root)
        self.store = self.spec.store
        self.fit_path = self.base / "fit.yaml"
        self.fit_path.write_text(yaml.safe_dump(mini_fit(), sort_keys=False))
        self.fit = load_fit_definition(self.fit_path, self.spec)
        label = [o.column.label for o in self.fit.observed("smf_z0")][0]
        self.emulator = save_fixture_emulator(
            self.spec, {("smf_z0", label): lambda v: v["u_SubSteps"]}, points=16
        )
        self.region = write_region_directory(
            self.store / "regions" / "fixture", self.spec, self.fit, self.emulator, free=self.FREE
        )
        self.identity = reducer_set_identity(self.spec, load_mimic_helpers(self.root))
        self.current_training = self.FIXTURE_TRAINING
        self.training_reads = []

        def training_now(spec, store, sets, options=None):
            self.training_reads.append(list(sets))
            return SimpleNamespace(identity=self.current_training, runs=())

        patcher = mock.patch.object(region_module, "training_data", side_effect=training_now)
        patcher.start()
        self.addCleanup(patcher.stop)

    def main(self, *arguments, region=None):
        argv = ["benchmark", "--spec", str(self.spec_path), "--fit", str(self.fit_path)]
        argv += ["--emulator", self.emulator, "--region", str(region or self.region), *arguments]
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(cli, "REPO_ROOT", self.root):
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                status = cli.main(argv)
        return status, out.getvalue(), err.getvalue()

    def runs_logged(self) -> int:
        path = self.root / FAKE_MIMIC_RUNS
        return len(path.read_text().splitlines()) if path.exists() else 0

    def designs(self) -> dict:
        directory = self.store / "designs"
        if not directory.is_dir():
            return {}
        return {path.name: path.read_bytes() for path in sorted(directory.iterdir())}

    def benchmark_files(self) -> list:
        return sorted((self.store / "benchmarks").glob("*/benchmark.json"))

    def set_names(self) -> set:
        return {name[:-4] for name in self.designs() if name.endswith(".csv")}


class TestRunSearches(BenchmarkCase):
    def region_inputs(self):
        with StoreLock(self.store):
            return load_region_inputs(
                self.region, self.spec, self.fit, self.emulator, self.identity
            )

    def searched(self, seeds, size, generations, **settings):
        region, posterior = self.region_inputs()
        ran = run_searches(
            self.spec,
            self.store,
            self.fit,
            region,
            posterior,
            seeds,
            size,
            generations,
            workers=3,
            report=str,
            **settings,
        )
        return region, posterior, ran

    def test_known_good_the_swarm_phase_through_the_store(self):
        """One search of size 3 and 3 batches: its swarm starts are the posterior draws the starts
        stream (the first of the seed's SeedSequence children) chooses, clipped to the unit
        cube (worked here from the seed, as the swarm drew them before the polishes), and replaying
        its scores through :func:`mimic_bench.swarm.minimise`, seeded from the second child, asks
        for exactly the points it stored; its generations' inert seeds are the third child's
        words; each batch is the set sw-<g>-s9-gNN, every row at the region's SubSteps, and every
        point a stored run scored by its reduction, its weighted residuals' sum of squares its
        score."""
        region, posterior, ran = self.searched((9,), 3, 3, starts=1, polish_max_iterations=1)
        [result] = ran.searches
        # The starts are drawn from the draws' searched coordinates only: the stored chain's
        # last column, the inert coordinate, is not a run-file parameter.
        stored = np.load(self.region / "posterior-draws.npz")["chain"]
        names = [parameter.name for parameter in self.spec.parameters.searched]
        self.assertEqual(stored.shape[2], len(names) + 1)
        np.testing.assert_array_equal(posterior.chain, stored[:, :, : len(names)])
        starts_stream, swarm_stream, inert_stream = np.random.SeedSequence(9).spawn(3)
        samples = posterior.samples
        chosen = np.random.default_rng(starts_stream).choice(samples.shape[0], 3, replace=False)
        box = np.asarray(self.cube(region))
        expected = np.clip(samples[chosen], box[:, 0], box[:, 1])
        swarm = [p for p in result.history if p.phase == "swarm"]
        self.assertEqual(list(result.starts), [tuple(r) for r in expected])
        self.assertEqual([p.unit for p in swarm[:3]], [tuple(r) for r in expected])
        scores = {}
        for point in swarm:
            scores.setdefault(point.generation, []).append(point.score)
        asked = []

        def replay(X):
            asked.append([tuple(row) for row in X.tolist()])
            return scores[len(asked)]

        seed = int(swarm_stream.generate_state(1, dtype=np.uint32)[0])
        minimise(replay, self.cube(region), 3, 2, expected, seed)
        self.assertEqual(asked, [[p.unit for p in swarm if p.generation == g] for g in (1, 2, 3)])
        self.assertEqual(
            list(result.inert_seeds),
            [int(w) for w in inert_stream.generate_state(3, dtype=np.uint32)],
        )
        self.assertEqual(result.sets, tuple(swarm_set_name(result.hash, 9, g) for g in (1, 2, 3)))
        self.assertEqual(
            [p.set_name for p in swarm], [result.sets[p.generation - 1] for p in swarm]
        )
        self.assertEqual({p.substeps for p in result.history}, {SUBSTEPS})
        self.assertEqual(
            {(p.phase, p.start, p.batch, p.role) for p in swarm},
            {("swarm", None, g, "generation") for g in (1, 2, 3)},
        )
        with StoreLock(self.store):
            for point in result.history:
                columns = run_columns(self.spec, self.store, point.key, ["smf_z0"])
                self.assertEqual(score(self.fit, columns).total, point.score)
                total = float(np.sum(weighted_residuals(self.fit, columns) ** 2))
                self.assertLessEqual(abs(total - point.score), 1e-12 * point.score)
        self.assertEqual(result.failed, ())
        self.assertEqual(ran.rounds, 3 + len(result.polishes[0].sets))

    def test_a_search_runs_over_the_unit_cube_whatever_the_regions_box(self):
        """A region whose bounding box is [0.4, 0.6] on every parameter: the box handed to every
        ``Search``, each ``SwarmRun.bounds``, its record and the stored sets' provenance are the
        unit cube. Known-bad control: the set names hash that cube, not the region's box (the
        name a search over the box had)."""
        names = [parameter.name for parameter in self.spec.parameters.searched]
        ranges = [{"name": name, "scale": "linear", "unit": [0.4, 0.6]} for name in names]
        narrow = write_region_directory(
            self.store / "regions" / "narrow",
            self.spec,
            self.fit,
            self.emulator,
            changes={"ranges": ranges},
        )
        with StoreLock(self.store):
            region, posterior = load_region_inputs(
                narrow, self.spec, self.fit, self.emulator, self.identity
            )
        self.assertEqual(region.bounds, ((0.4, 0.6),) * len(names))
        cube = self.cube(region)
        boxes = []
        real = searches_module.Search

        def spying(bounds, *args, **kwargs):
            boxes.append(bounds)
            return real(bounds, *args, **kwargs)

        with mock.patch.object(searches_module, "Search", spying):
            ran = run_searches(
                self.spec,
                self.store,
                self.fit,
                region,
                posterior,
                (9,),
                2,
                1,
                starts=1,
                polish_max_iterations=1,
                workers=3,
                report=str,
            )
        [result] = ran.searches
        self.assertEqual(boxes, [cube])
        self.assertEqual(result.bounds, cube)
        self.assertEqual(result.as_json()["bounds"], [[0.0, 1.0]] * len(names))
        args = (self.fit.identity, region.sha256, posterior.sha256, 2, 1)
        self.assertEqual(result.hash, swarm_hash(*args, cube))
        self.assertNotEqual(result.hash, swarm_hash(*args, region.bounds))
        design = json.loads((self.store / "designs" / f"{result.sets[0]}.json").read_text())
        self.assertEqual(design["provenance"]["settings"]["bounds"], [[0.0, 1.0]] * len(names))

    def test_known_good_a_polish_through_the_store(self):
        """One search of size 2 and 2 batches polishing one start for at most two iterations. The
        start is the lowest swarm point; the polish's first set, sw-<p>-s7-k1-p01, re-reads it (its
        key, no new run). Its sets are -k1-p01 to -k1-pNN, NN its batches, each with an inert seed
        the per-start stream gives (the fourth SeedSequence child spawned once, worked here) and
        a provenance naming its start, batch, iteration and role and neither k nor the caps. The
        polish's evaluations are those :func:`mimic_bench.polish.run` makes from the start on the
        stored runs' weighted residuals (each point's run looked up by its coordinates), and the
        runs it counts are the runs the fake Mimic logged in the polish's rounds."""
        real = searches_module.run_round
        logged = []

        def counting(spec, sets, **keywords):
            before = self.runs_logged()
            try:
                return real(spec, sets, **keywords)
            finally:
                logged.append(([entry.name for entry in sets], self.runs_logged() - before))

        with mock.patch.object(searches_module, "run_round", counting):
            region, _, ran = self.searched((7,), 2, 2, starts=1, polish_max_iterations=2)
        [result] = ran.searches
        swarm = [p for p in result.history if p.phase == "swarm"]
        polished = [p for p in result.history if p.phase == "polish"]
        [(j, start)] = result.polish_starts
        self.assertEqual(j, 1)
        self.assertIs(start, min(swarm, key=lambda point: point.score))
        [record] = result.polishes
        batches = record.result.batches
        names = [polish_set_name(result.polish_hash, 7, 1, b) for b in range(1, batches + 1)]
        self.assertEqual(record.sets, tuple(names))
        first = polished[0]
        self.assertEqual(
            (first.set_name, first.generation, first.start, first.batch, first.role),
            (names[0], None, 1, 1, "start"),
        )
        self.assertEqual((first.unit, first.key, first.score), (start.unit, start.key, start.score))
        rounds = {tuple(sets): runs for sets, runs in logged}
        self.assertEqual(rounds[(names[0],)], 0)
        self.assertEqual([sets for sets, _ in logged[2:]], [[name] for name in names])
        stream = np.random.SeedSequence(7).spawn(4)[3].spawn(1)[0]
        words = [int(w) for w in stream.generate_state(batches, dtype=np.uint32)]
        self.assertEqual(list(record.inert_seeds), words)
        for name, seed, b in zip(
            record.sets, record.inert_seeds, range(1, batches + 1), strict=True
        ):
            provenance = json.loads((self.store / "designs" / f"{name}.json").read_text())
            provenance = provenance["provenance"]
            self.assertEqual(
                {k: provenance[k] for k in ("phase", "start", "polish_batch", "inert_seed")},
                {"phase": "polish", "start": 1, "polish_batch": b, "inert_seed": seed},
            )
            self.assertEqual(provenance["role"], [p.role for p in polished if p.batch == b][0])
            text = json.dumps(provenance)
            for absent in ("starts", "max_iterations", "max_runs"):
                self.assertNotIn(absent, text)
        with StoreLock(self.store):
            stored = {
                p.unit: weighted_residuals(
                    self.fit, run_columns(self.spec, self.store, p.key, ["smf_z0"])
                )
                for p in result.history
            }
        swarm_units = {p.unit for p in swarm}
        replayed = polish_module.run(
            start.unit,
            lambda X: np.array([stored[tuple(x)] for x in X.tolist()]),
            self.cube(region),
            max_iterations=2,
            reused=lambda X: [tuple(x) in swarm_units for x in X.tolist()],
        )
        self.assertEqual([e.point for e in replayed.evaluations], [p.unit for p in polished])
        self.assertEqual([e.batch for e in replayed.evaluations], [p.batch for p in polished])
        self.assertEqual(replayed.stop, record.result.stop)
        self.assertEqual(replayed.iterations, record.result.iterations)
        self.assertEqual(record.result.runs, sum(runs for _, runs in logged[2:]))
        self.assertIs(result.best, min(result.history, key=lambda point: point.score))

    def test_known_bad_a_setting_out_of_range_is_refused(self):
        """run_searches refuses repeated seeds, an unknown schedule and each search setting out
        of range before anything is stored or run."""
        region, posterior = self.region_inputs()
        cases = (
            (dict(seeds=(1, 1)), BenchmarkError, "distinct"),
            (dict(seeds=(1,), schedule="sideways"), ValueError, "schedule"),
            (dict(seeds=(1,), starts=0), BenchmarkError, "--starts"),
            (dict(seeds=(1,), start_separation=0.0), BenchmarkError, "--start-separation"),
            (dict(seeds=(1,), polish_max_iterations=50), BenchmarkError, "-p01 to -p99"),
            (dict(seeds=(1,), polish_max_runs=0), BenchmarkError, "--polish-max-runs"),
        )
        for arguments, error, fragment in cases:
            with self.subTest(arguments=arguments):
                with self.assertRaisesRegex(error, fragment):
                    run_searches(
                        self.spec, self.store, self.fit, region, posterior, size=2, **arguments
                    )
        self.assertEqual((self.designs(), self.runs_logged()), ({}, 0))


def canonical(point: dict) -> tuple:
    """A benchmark.json history point's place in its search's canonical order, worked from its
    fields: 0 for a swarm point or its start j, its batch, and its row (the last field of its
    row id)."""
    return (point["start"] or 0, point["batch"], int(point["row_id"].rsplit("-", 1)[1]))


class TestBenchmarkCommand(BenchmarkCase):
    def test_known_good_end_to_end_then_every_run_reused(self):
        """Three searches of 3 particles and 2 batches, each polishing one start for one
        iteration: 18 swarm evaluations in six proposed sets named sw-<g>-s<seed>-gNN and the
        polishes' in sets sw-<p>-s<seed>-k1-pNN, every evaluation a stored, verified run reduced
        under the spec's reducer set, every row inside the unit cube at its SubSteps;
        benchmark.json holds every identity, setting and seed and the best run. A second
        invocation runs nothing, stores no new set and rewrites the same bytes."""
        status, out, err = self.main(*self.QUICK)
        self.assertEqual(status, 0, err + out)
        [path] = self.benchmark_files()
        document = json.loads(path.read_text())
        identity = reducer_set_identity(self.spec, load_mimic_helpers(self.root))
        names = self.set_names()
        generation_sets = {name for name in names if re.search(r"-g\d\d$", name)}
        self.assertEqual(len(generation_sets), 6)
        polish_sets = names - generation_sets
        self.assertEqual(
            polish_sets,
            {name for swarm in document["swarms"] for name in swarm["polishes"][0]["sets"]},
        )
        for name in names:
            self.assertIsNotNone(SET_NAME_PATTERN.fullmatch(name), name)
            self.assertRegex(name, r"^sw-[0-9a-f]{12}-s[123]-(g0[12]|k1-p0[1-3])$")
            self.assertLessEqual(len(name), 34)
        history = [point for swarm in document["swarms"] for point in swarm["history"]]
        self.assertEqual(len([point for point in history if point["phase"] == "swarm"]), 18)
        for point in history:
            record = read_record(self.store, point["key"])
            self.assertEqual(record["status"], "verified")
            self.assertIn(identity, record["reductions"])
            self.assertIn([point["set"], point["row_id"]], record["rows"])
            self.assertEqual(point["substeps"], SUBSTEPS)
            for value in point["unit"].values():
                self.assertTrue(0.0 <= value <= 1.0, value)
            self.assertTrue(math.isfinite(point["score"]))
        searched = document["searched"]
        best = document["best"]
        self.assertEqual(list(best["on_face"]), searched)
        self.assertEqual(best["on_face"], faces_of(list(best["unit"].values()), searched))
        self.assertEqual(len([line for line in out.splitlines() if "on a face" in line]), 1)
        self.assertEqual(document["settings"]["search"]["domain"], "unit_cube")
        self.assertEqual([swarm["bounds"] for swarm in document["swarms"]], [[[0.0, 1.0]] * 13] * 3)
        keys = {point["key"] for point in history}
        self.assertEqual(self.runs_logged(), len(keys))
        for name, data in self.designs().items():
            if name.endswith(".csv"):
                rows = data.decode().splitlines()
                column = rows[0].split(",").index("SubSteps")
                self.assertEqual({row.split(",")[column] for row in rows[1:]}, {str(SUBSTEPS)})
        best = document["best"]
        self.assertEqual(best["score"], min(point["score"] for point in history))
        self.assertIn(best["key"], keys)
        self.assertEqual(set(best["unit"]), {p.name for p in self.spec.parameters.searched})
        self.assertIn(best["label"], (CONSISTENT, OUTSIDE))
        self.assertEqual(best["consistency"]["label"], best["label"])
        self.assertEqual(best["score_breakdown"]["score"], best["score"])
        largest = best["score_breakdown"]["largest_abs_residual_column"]
        self.assertEqual(largest["abs_residual"], abs(largest["signed_residual"]))
        self.assertEqual(
            largest["abs_residual"],
            max(abs(c["residual"]) for c in best["score_breakdown"]["columns"]),
        )
        self.assertEqual(
            set(document["settings"]["run_keys_from"]),
            {"executable_sha256", "inputs_sha256", "reducer_set_identity", "scoring_code_sha256"},
        )
        self.assertEqual(
            [s["statistic"] for s in best["score_breakdown"]["statistics"]], ["smf_z0"]
        )
        self.assertEqual(document["fit_definition"]["identity"], self.fit.identity)
        self.assertEqual(document["emulator"], self.emulator)
        self.assertEqual(document["reducer_set_identity"], identity)
        region_bytes = (self.region / "region.json").read_bytes()
        self.assertEqual(document["region"]["sha256"], sha256_bytes(region_bytes))
        self.assertEqual(
            document["posterior"]["sha256"],
            sha256_bytes((self.region / "posterior.json").read_bytes()),
        )
        self.assertEqual(document["spec"]["sha256"], sha256_bytes(self.spec_path.read_bytes()))
        settings = document["settings"]
        self.assertEqual(
            (settings["seeds"], settings["size"], settings["generations"]), ([1, 2, 3], 3, 2)
        )
        self.assertEqual(
            {k: settings[k] for k in ("score_margin", "score_fraction")},
            {"score_margin": 2.0, "score_fraction": 0.05},
        )
        self.assertEqual(path.parent.name, f"{self.fit.identity}-{settings['settings_sha256_12']}")
        self.assertEqual([s["seed"] for s in document["swarms"]], [1, 2, 3])
        self.assertEqual(document["failed_runs"]["count"], 0)
        agreed, verdict = document["agreement"], document["verdict"]
        self.assertEqual(
            agreed["null"]["best_scores"],
            [
                min(p["score"] for p in swarm["history"] if p["generation"] == 1)
                for swarm in document["swarms"]
            ],
        )
        self.assertEqual(verdict["searches"], "agree" if agreed["agree"] else "disagree")
        self.assertEqual((verdict["vacuous"], verdict["best"]), (agreed["vacuous"], best["label"]))
        self.assertEqual(
            document["posterior"]["convergence"],
            {"converged": True, "draws_short": False, "shortfall": []},
        )
        expected = (
            f"benchmark verdict: searches {verdict['searches']}"
            + (f" in {', '.join(verdict['differ'])}" if verdict["differ"] else "")
            + (f"; vacuous: {verdict['vacuous_reason']}" if verdict["vacuous"] else "")
            + f"; best run: {best['label']}"
        )
        self.assertEqual([l for l in out.splitlines() if "benchmark verdict:" in l], [expected])
        self.assertIn("posterior: converged", out)
        self.assertIn(f"wrote {path}", out)
        self.assertFalse((self.store / ".lock").exists())

        before = (self.runs_logged(), self.designs(), path.read_bytes())
        status, out, err = self.main(*self.QUICK)
        self.assertEqual(status, 0, err + out)
        self.assertEqual((self.runs_logged(), self.designs(), path.read_bytes()), before)
        self.assertIn("reused 9, reduced from kept output 0, run 0", out)

    def test_known_good_format_3_end_to_end_then_every_run_reused(self):
        """Three searches of 5 particles and 1 batch, each polishing two starts for at most two
        iterations: benchmark.json is format 3. Its settings drop polish_iterations and record the
        search's settings (the polish start rule's version, k, separation, floors and metric
        version, :data:`mimic_bench.search.GATE_METRIC_VERSION`) and
        the polish's (method, version, constants and caps). Each search records its polish starts
        (each one of its own swarm points), its shortfall, each start's polish (sets -k<j>-p01 to
        -pNN, numbered without a gap, their inert seeds, its batches, runs, iteration records and
        stop record) and where its best came from; every history point carries generation (null
        for a polish point), start, batch and role, in canonical order (the swarm by generation and
        row, then each start by batch and row); the best and the agreement's best scores are each
        search's lowest, the earliest in that order on a tie. A rerun runs nothing, stores no new
        set and rewrites the same bytes."""
        status, out, err = self.main(*self.POLISHED)
        self.assertEqual(status, 0, err + out)
        [path] = self.benchmark_files()
        document = json.loads(path.read_text())
        self.assertEqual(document["format_version"], 3)
        settings = document["settings"]
        self.assertNotIn("polish_iterations", settings)
        self.assertEqual(settings["start_rule"], 2)
        self.assertEqual(
            settings["search"],
            {
                "domain": "unit_cube",
                "start_rule_version": 2,
                "starts": 2,
                "separation": 0.25,
                "width_floor": 0.05,
                "unit_floor": 0.05,
                "metric_version": 1,
            },
        )
        self.assertEqual(
            settings["polish"],
            {
                "method": "trr",
                "version": 1,
                "constants": {
                    "delta_start": 0.1,
                    "delta_min": 0.015,
                    "delta_max": 0.15,
                    "ladder": [0.25, 0.5, 1.0, 2.0],
                    "rung_floor": 0.01,
                    "fit_radius_factor": 2.0,
                    "fit_radius_cap": 0.3,
                    "min_fit_factor": 2,
                    "poise_threshold": 0.25,
                    "small_gain": 0.005,
                    "small_gain_iterations": 3,
                },
                "max_iterations": 2,
                "max_runs": 240,
            },
        )
        searched = [parameter.name for parameter in self.spec.parameters.searched]
        best_scores = []
        for swarm in document["swarms"]:
            seed = swarm["seed"]
            history = swarm["history"]
            self.assertEqual(
                [canonical(point) for point in history], sorted(canonical(p) for p in history)
            )
            swarm_points = [p for p in history if p["phase"] == "swarm"]
            self.assertEqual(len(swarm_points), 5)
            for point in swarm_points:
                self.assertEqual(
                    (point["start"], point["batch"], point["role"]),
                    (None, point["generation"], "generation"),
                )
            self.assertEqual(swarm["polish_shortfall"], 2 - len(swarm["polish_starts"]))
            self.assertEqual(len(swarm["polish_starts"]), len(swarm["polishes"]))
            for j, (chosen, record) in enumerate(
                zip(swarm["polish_starts"], swarm["polishes"], strict=True), start=1
            ):
                self.assertEqual((chosen["start"], record["start"]), (j, j))
                [point] = [p for p in swarm_points if p["key"] == chosen["key"]]
                self.assertEqual((point["set"], point["row_id"]), (chosen["set"], chosen["row_id"]))
                self.assertEqual(chosen["unit"], point["unit"])
                prefix = f"sw-{swarm['polish_sha256_12']}-s{seed}-k{j}-p"
                self.assertEqual(
                    record["sets"], [f"{prefix}{b:02d}" for b in range(1, record["batches"] + 1)]
                )
                self.assertEqual(len(record["inert_seeds"]), record["batches"])
                for name in record["sets"]:
                    self.assertIsNotNone(SET_NAME_PATTERN.fullmatch(name), name)
                self.assertIn(record["stop"]["reason"], TRR_STOP_REASONS)
                self.assertLessEqual(len(record["iterations"]), 2)
                self.assertEqual(
                    set(record["stop"]),
                    {
                        "reason",
                        "converged",
                        "delta",
                        "predicted_top",
                        "last_gains",
                        "poised",
                        "valued_fit",
                        "held",
                        "projected_gradient",
                    },
                )
                self.assertTrue(set(record["stop"]["held"]) <= set(searched))
                points = [p for p in history if p["start"] == j]
                self.assertEqual(record["evaluations"], len(points))
                self.assertEqual(
                    sorted({p["batch"] for p in points}), list(range(1, len(record["sets"]) + 1))
                )
                for point in points:
                    self.assertEqual(point["generation"], None)
                    self.assertEqual(point["phase"], "polish")
                    self.assertEqual(point["set"], record["sets"][point["batch"] - 1])
                    self.assertIn(point["role"], ("start", "repair", "ladder"))
                self.assertEqual((points[0]["key"], points[0]["role"]), (chosen["key"], "start"))
            lowest = min(point["score"] for point in history)
            first = next(point for point in history if point["score"] == lowest)
            self.assertEqual(swarm["best"], first)
            expected_from = "swarm" if first["phase"] == "swarm" else f"start {first['start']}"
            self.assertEqual(swarm["best_from"], expected_from)
            best_scores.append(lowest)
        self.assertEqual(document["agreement"]["best_scores"], best_scores)
        best = document["best"]
        self.assertEqual(best["score"], min(best_scores))
        winner = document["swarms"][best_scores.index(min(best_scores))]
        self.assertEqual(best["seed"], winner["seed"])
        self.assertEqual(
            {k: best[k] for k in ("generation", "phase", "start", "batch", "role", "key")},
            {
                k: winner["best"][k]
                for k in ("generation", "phase", "start", "batch", "role", "key")
            },
        )
        failed = [entry for swarm in document["swarms"] for entry in swarm["failed"]]
        self.assertEqual(document["failed_runs"]["runs"], failed)

        before = (self.runs_logged(), self.designs(), path.read_bytes())
        status, out, err = self.main(*self.POLISHED)
        self.assertEqual(status, 0, err + out)
        self.assertEqual((self.runs_logged(), self.designs(), path.read_bytes()), before)

    def test_other_settings_give_other_directories_sharing_what_they_can(self):
        """A benchmark at other polish caps writes another directory but stores no new set and
        runs nothing (<p> leaves the caps out: here both polishes stop at their one iteration);
        one at another start separation writes another directory and other polish sets (<p>
        covers the separation) but shares every generation set (<g> covers no polish setting)."""
        status, _, err = self.main(*self.SMALL)
        self.assertEqual(status, 0, err)
        first, runs = self.set_names(), self.runs_logged()
        [one] = self.benchmark_files()
        status, _, err = self.main(*self.SMALL, "--polish-max-runs", "5")
        self.assertEqual(status, 0, err)
        self.assertEqual((self.set_names(), self.runs_logged()), (first, runs))
        files = self.benchmark_files()
        self.assertEqual(len(files), 2)
        [capped] = [path for path in files if path != one]
        self.assertEqual(json.loads(capped.read_text())["settings"]["polish"]["max_runs"], 5)
        status, _, err = self.main(*self.SMALL, "--start-separation", "0.5")
        self.assertEqual(status, 0, err)
        self.assertEqual(len(self.benchmark_files()), 3)
        added = self.set_names() - first
        self.assertTrue(added)
        self.assertTrue(all(re.search(r"-k1-p\d\d$", name) for name in added), added)
        hashes = {name.split("-")[1] for name in added} | {name.split("-")[1] for name in first}
        self.assertEqual(len(hashes), 3)  # one <g>, two <p>

    def test_the_set_hashes_and_names_worked_out(self):
        """<g> and <p>: the first 12 hex digits of the SHA-256 of the canonical JSON written out
        here. <p> covers exactly <g>, the polish's method, version and constants, the start rule's
        version, separation and floors, the width threshold and the posterior's SHA-256: it takes
        no k, no cap and no metric version (a new metric version leaves it unchanged, while the
        settings hash covers k, the caps and the metric version). A polish set name at the largest
        seed, start 4 and batch 81 is 34 characters; a batch outside 01 to 99 is refused."""
        g = swarm_hash("f" * 64, "a" * 64, "b" * 64, 3, 2, [(0.0, 1.0)])
        text = (
            '{"fit_identity":"' + "f" * 64 + '","posterior_sha256":"' + "b" * 64 + '",'
            '"region_sha256":"' + "a" * 64 + '","settings":{"bounds":[[0.0,1.0]],'
            '"generations":2,"size":3,"start_rule":2}}'
        )
        self.assertEqual(g, sha256_bytes(text.encode())[:12])
        p = searches_module.polish_hash(g, "b" * 64, 0.8, 1.0)
        text = (
            '{"polish":{"constants":{"delta_max":0.15,"delta_min":0.015,"delta_start":0.1,'
            '"fit_radius_cap":0.3,"fit_radius_factor":2.0,"ladder":[0.25,0.5,1.0,2.0],'
            '"min_fit_factor":2,"poise_threshold":0.25,"rung_floor":0.01,"small_gain":0.005,'
            '"small_gain_iterations":3},"method":"trr","version":1},'
            '"posterior_sha256":"' + "b" * 64 + '","start_rule":{"separation":1.0,'
            '"unit_floor":0.05,"version":2,"width_floor":0.05},"swarm_sha256_12":"' + g + '",'
            '"width_threshold":0.8}'
        )
        self.assertEqual(p, sha256_bytes(text.encode())[:12])
        with mock.patch.object(searches_module, "GATE_METRIC_VERSION", 2):
            self.assertEqual(searches_module.polish_hash(g, "b" * 64, 0.8, 1.0), p)
            self.assertEqual(searches_module.search_settings(3, 1.0)["metric_version"], 2)
        self.assertNotEqual(p, searches_module.polish_hash(g, "b" * 64, 0.8, 0.5))
        self.assertNotEqual(p, searches_module.polish_hash(g, "b" * 64, 0.7, 1.0))
        name = polish_set_name(p, 9999999999, 4, 81)
        self.assertEqual(name, f"sw-{p}-s9999999999-k4-p81")
        self.assertEqual(len(name), 34)
        self.assertIsNotNone(SET_NAME_PATTERN.fullmatch(name))
        for batch in (0, 100):
            with self.assertRaisesRegex(BenchmarkError, "two digits"):
                polish_set_name(p, 1, 1, batch)
        hashes = {
            benchmark_module.settings_hash(
                "a" * 64,
                "b" * 64,
                "e" * 64,
                (1, 2, 3),
                3,
                2,
                {"score_margin": 2.0},
                {"executable_sha256": "c" * 64},
                searches_module.search_settings(starts, 1.0),
                searches_module.polish_settings(40, runs),
            )
            for starts, runs in ((3, 240), (4, 240), (3, 239))
        }
        with mock.patch.object(searches_module, "GATE_METRIC_VERSION", 2):
            hashes.add(
                benchmark_module.settings_hash(
                    "a" * 64,
                    "b" * 64,
                    "e" * 64,
                    (1, 2, 3),
                    3,
                    2,
                    {"score_margin": 2.0},
                    {"executable_sha256": "c" * 64},
                    searches_module.search_settings(3, 1.0),
                    searches_module.polish_settings(40, 240),
                )
            )
        self.assertEqual(len(hashes), 4)

    def test_a_rerun_on_a_full_store_leaves_benchmark_json_unchanged(self):
        """The same benchmark again: the bytes and modification time are as they were and the last
        line is ``unchanged (already written)`` and the path."""
        self.assertEqual(self.main(*self.SMALL)[0], 0)
        [path] = self.benchmark_files()
        before = (path.read_bytes(), path.stat().st_mtime_ns)
        status, out, err = self.main(*self.SMALL)
        self.assertEqual(status, 0, err + out)
        self.assertEqual((path.read_bytes(), path.stat().st_mtime_ns), before)
        self.assertEqual(out.splitlines()[-1], f"unchanged (already written) {path}")

    def test_known_bad_a_rerun_never_replaces_a_benchmark_of_other_content(self):
        """The stored file changed by one byte: the rerun raises ``BenchmarkStopped`` (exit 2
        through ``cli.main``) naming the file, and the file is as the test left it."""
        self.assertEqual(self.main(*self.SMALL)[0], 0)
        [path] = self.benchmark_files()
        altered = path.read_bytes().replace(b'"format_version": 3', b'"format_version": 4', 1)
        path.write_bytes(altered)
        status, out, err = self.main(*self.SMALL)
        self.assertEqual(status, 2, out)
        self.assertIn(str(path), err)
        self.assertIn("format_version", err)
        self.assertEqual(path.read_bytes(), altered)

    def test_two_benchmarks_with_other_settings_store_disjoint_sets(self):
        """The same seeds with another size store other sets (the swarm hash covers the
        settings); both run. The hash of a known document is worked out here too."""
        status, _, err = self.main(*self.SMALL, "--seeds", "1,2,3")
        self.assertEqual(status, 0, err)
        first = self.set_names()
        status, _, err = self.main(*self.SMALL, "--size", "3", "--seeds", "1,2,3")
        self.assertEqual(status, 0, err)
        second = self.set_names() - first

        def generations(names):
            return {name for name in names if re.search(r"-g\d\d$", name)}

        self.assertEqual((len(generations(first)), len(generations(second))), (3, 3))
        self.assertEqual(len(self.benchmark_files()), 2)
        for name in first | second:
            self.assertIsNotNone(SET_NAME_PATTERN.fullmatch(name), name)
        # The swarm hash: SHA-256 of the canonical JSON, first 12 hex digits.
        h = swarm_hash("f" * 64, "a" * 64, "b" * 64, 3, 2, [(0.0, 1.0)])
        text = (
            '{"fit_identity":"' + "f" * 64 + '","posterior_sha256":"' + "b" * 64 + '",'
            '"region_sha256":"' + "a" * 64 + '","settings":{"bounds":[[0.0,1.0]],'
            '"generations":2,"size":3,"start_rule":2}}'
        )
        self.assertEqual(h, sha256_bytes(text.encode())[:12])
        self.assertEqual(swarm_set_name(h, 9999999999, 12), f"sw-{h}-s9999999999-g12")
        self.assertEqual(len(swarm_set_name(h, 9999999999, 12)), 31)

    def test_known_bad_failed_runs_are_listed_scored_inf_and_exit_2(self):
        """Every run fails (the fake Mimic exits 1): each scores +inf and is listed with its key
        and reason, the swarm goes on to its second batch, no swarm point is a polish start (none
        has a score: a shortfall of one per search, recorded), benchmark.json is written and the
        command exits 2."""
        (self.root / FAKE_MIMIC_MODE).write_text("exit1")
        status, out, err = self.main(*self.SMALL, "--generations", "2", "--seeds", "4,5,6")
        self.assertEqual(status, 2, err + out)
        [path] = self.benchmark_files()
        document = json.loads(path.read_text())
        self.assertEqual(len(self.set_names()), 6)
        failed = document["failed_runs"]
        history = [point for swarm in document["swarms"] for point in swarm["history"]]
        self.assertEqual(len(history), 12)
        self.assertEqual(failed["count"], 12)
        for point in history:
            self.assertIsNone(point["score"])
            self.assertIn("exit status 1", point["reason"])
        self.assertIn("failed: run", out)
        for swarm in document["swarms"]:
            self.assertEqual(
                (swarm["polish_starts"], swarm["polish_shortfall"], swarm["polishes"]), ([], 1, [])
            )
            self.assertEqual(swarm["best_from"], "swarm")
        self.assertIsNone(document["best"]["score_breakdown"])
        self.assertFalse(document["agreement"]["scores_agree"])
        verdict = document["verdict"]
        self.assertEqual(verdict["searches"], "disagree")
        self.assertIn("scores", verdict["differ"])
        self.assertIsNone(verdict["best"])
        self.assertFalse(verdict["vacuous"])
        self.assertIn(
            "no run has a score", [l for l in out.splitlines() if "benchmark verdict:" in l][0]
        )

    def test_an_unconverged_posterior_is_recorded_not_refused_and_a_disagreement_exits_0(self):
        """A posterior short of its draws and of Alpha's and Gamma's convergence (Gamma's entry as
        an older posterior wrote it, without ``kinds``, recorded as null): the benchmark runs,
        records them and prints the not-converged line. With both thresholds zero the searches'
        scores differ, a verdict of disagreement, and the exit status is still 0."""

        def unconverged(document):
            document["convergence"] = {
                "converged": False,
                "draws_short": True,
                "shortfall": [
                    {"name": "Alpha", "reason": "ess", "kinds": ["ess"]},
                    {"name": "Gamma", "reason": "ess below its target"},
                ],
            }

        directory = self.rewrite_posterior("unconverged", unconverged)
        status, out, err = self.main(
            *self.SMALL, "--score-margin", "0", "--score-fraction", "0", region=directory
        )
        self.assertEqual(status, 0, err + out)
        [path] = self.benchmark_files()
        document = json.loads(path.read_text())
        self.assertEqual(
            document["posterior"]["convergence"],
            {
                "converged": False,
                "draws_short": True,
                "shortfall": [
                    {"name": "Alpha", "kinds": ["ess"]},
                    {"name": "Gamma", "kinds": None},
                ],
            },
        )
        line = [line for line in out.splitlines() if line.startswith("posterior:")]
        self.assertEqual(len(line), 1)
        self.assertIn("not converged", line[0])
        for text in ("Alpha", "Gamma", "too few draws"):
            self.assertIn(text, line[0])
        self.assertEqual(document["verdict"]["searches"], "disagree")
        self.assertEqual(document["agreement"]["agree"], False)
        null = document["agreement"]["null"]
        self.assertEqual((null["score_margin"], null["score_fraction"], null["allowed"]), (0, 0, 0))

    def test_known_bad_a_rerun_after_failures_reuses_them_and_reproduces_the_benchmark(self):
        """PM decision D2: the fake Mimic fails only the second round's runs (the three searches'
        second generation, its fault set for that one round); the searches go on, polishing their
        first generation's points. With the fault cleared, a rerun runs nothing (an unverified key
        is reused as a failure, never re-run), stores no new set, rewrites the same bytes and exits
        2 again with the same failures listed, in canonical order."""
        real = searches_module.run_round
        calls = []

        def faulty(spec, sets, **keywords):
            calls.append([entry.name for entry in sets])
            mode = self.root / FAKE_MIMIC_MODE
            if len(calls) == 2:
                mode.write_text("exit1")
            try:
                return real(spec, sets, **keywords)
            finally:
                if mode.exists():
                    mode.unlink()

        with mock.patch.object(searches_module, "run_round", faulty):
            status, out, err = self.main(*self.QUICK)
        self.assertEqual(status, 2, err + out)
        [path] = self.benchmark_files()
        document = json.loads(path.read_text())
        failed = document["failed_runs"]["runs"]
        self.assertEqual(len(failed), 9)
        self.assertEqual({entry["set"] for entry in failed}, set(calls[1]))
        self.assertEqual(
            [entry["set"] for entry in failed], sorted(entry["set"] for entry in failed)
        )
        for entry in failed:
            self.assertTrue(entry["reason"].startswith("unverified: exit status 1"), entry)
        before = (self.runs_logged(), self.designs(), path.read_bytes())
        status, out, err = self.main(*self.QUICK)
        self.assertEqual(status, 2, err + out)
        self.assertEqual((self.runs_logged(), self.designs(), path.read_bytes()), before)
        self.assertIn("reused as a failure, not re-run", out)

    def test_known_bad_a_differing_stored_generation_set_stops_with_exit_2(self):
        """A set already stored under seed 1's second generation name with other points (as if
        the searches' inputs had changed since): the first round (every search's first
        generation) is stored and run, then the second round is refused whole, nothing of it
        stored (seed 2's and 3's second generations neither), and the benchmark stops, exit 2,
        naming the seed, the generation and why; no benchmark.json."""
        with StoreLock(self.store):
            region, posterior = load_region_inputs(
                self.region, self.spec, self.fit, self.emulator, self.identity
            )
        h = swarm_hash(self.fit.identity, region.sha256, posterior.sha256, 3, 2, self.cube(region))
        name = swarm_set_name(h, 1, 2)
        dimension = len(self.spec.parameters.searched) + 1
        write_proposed_design(self.spec, name, [[0.5] * dimension] * 3, 0)
        status, out, err = self.main(*self.QUICK)
        self.assertEqual(status, 2, err + out)
        self.assertIn("search seed 1 stopped at generation 2: the stored set", err)
        self.assertIn(
            "the searches' inputs or an earlier batch's stored run outcomes changed since "
            "that set was stored; use new --seeds",
            err,
        )
        self.assertEqual(
            self.set_names(), {swarm_set_name(h, seed, 1) for seed in (1, 2, 3)} | {name}
        )
        self.assertEqual(self.benchmark_files(), [])

    def test_known_bad_a_lock_taken_between_steps_exits_2_and_before_any_set_exits_1(self):
        """Another command's lock taken after the first round is run: the benchmark stops when it
        next takes the lock (to read the round's runs), exit 2, naming the round and its first set
        (seed 1, generation 1). The same lock held before the benchmark starts is a refusal before
        any set is stored: exit 1, nothing stored."""
        lock = self.store / ".lock"
        real = searches_module.run_round

        def then_locked(spec, sets, **keywords):
            result = real(spec, sets, **keywords)
            lock.write_text("host: other\n")
            return result

        with mock.patch.object(searches_module, "run_round", then_locked):
            status, out, err = self.main(*self.QUICK)
        self.assertEqual(status, 2, err + out)
        self.assertIn(
            "search seed 1 stopped at generation 1 (round 1, its first set): StoreLockedError", err
        )
        self.assertEqual(self.benchmark_files(), [])
        self.assertEqual(len(self.set_names()), 3)
        lock.unlink()
        for path in (self.store / "designs").iterdir():
            path.unlink()
        lock.write_text("host: other\n")
        status, _, err = self.main(*self.QUICK)
        self.assertEqual(status, 1, err)
        self.assertIn("the store is locked", err)
        self.assertEqual(self.designs(), {})
        lock.unlink()

    def test_known_bad_a_differing_stored_polish_set_stops_with_exit_2(self):
        """A set already stored under seed 1's start 1's second polish batch name (-k1-p02,
        iteration 1's first batch) with other points: every search's generation and its polish's
        start re-read (-k1-p01) are stored and run, then the third round is refused whole (no
        search's -k1-p02 stored) and the benchmark stops, exit 2, naming the seed, the start, the
        polish batch and why; no benchmark.json."""
        with StoreLock(self.store):
            region, posterior = load_region_inputs(
                self.region, self.spec, self.fit, self.emulator, self.identity
            )
        g = swarm_hash(self.fit.identity, region.sha256, posterior.sha256, 2, 1, self.cube(region))
        h = searches_module.polish_hash(g, posterior.sha256, 0.7, 1.0)
        name = polish_set_name(h, 1, 1, 2)
        dimension = len(self.spec.parameters.searched) + 1
        write_proposed_design(self.spec, name, [[0.5] * dimension] * 3, 0)
        status, out, err = self.main(*self.SMALL)
        self.assertEqual(status, 2, err + out)
        self.assertIn("search seed 1 stopped at start 1 polish batch 02", err)
        self.assertIn(f"the stored set {name} differs from the one recomputed now", err)
        self.assertIn("use new --seeds", err)
        self.assertEqual(self.benchmark_files(), [])
        stored = sorted(n.split("-", 2)[2] for n in self.set_names() if n != name)
        self.assertEqual(stored, sorted(f"s{s}-{b}" for s in (1, 2, 3) for b in ("g01", "k1-p01")))

    def test_known_bad_a_lock_taken_during_the_polish_exits_2_naming_its_batch(self):
        """Another command's lock taken after the round of the polishes' start re-reads (-k1-p01)
        is run: the benchmark stops, exit 2, naming the round and its first set (seed 1's start 1,
        polish batch 01); no benchmark.json, and the sets stored so far (g01 and -k1-p01 of every
        search) remain."""
        lock = self.store / ".lock"
        real = searches_module.run_round

        def then_locked(spec, sets, **keywords):
            result = real(spec, sets, **keywords)
            if sets[0].name.endswith("-p01"):
                lock.write_text("host: other\n")
            return result

        with mock.patch.object(searches_module, "run_round", then_locked):
            status, out, err = self.main(*self.SMALL)
        self.assertEqual(status, 2, err + out)
        self.assertIn(
            "search seed 1 stopped at start 1 polish batch 01 (round 2, its first set): "
            "StoreLockedError",
            err,
        )
        self.assertEqual(self.benchmark_files(), [])
        stored = sorted(name.split("-", 2)[2] for name in self.set_names())
        self.assertEqual(stored, sorted(f"s{s}-{b}" for s in (1, 2, 3) for b in ("g01", "k1-p01")))
        lock.unlink()

    def test_known_bad_a_fatal_run_command_error_without_failed_keys_exits_2(self):
        """The round reports a fatal error (an input changed, say) with every key verified, in
        every set's errors: the benchmark stops, exit 2, naming the round's first set, with the
        round's message."""
        real = searches_module.run_round

        def fatal(spec, sets, **keywords):
            result = real(spec, sets, **keywords)
            changed = {
                name: dataclasses.replace(ran, status=2, errors=("simulated input change",))
                for name, ran in result.sets.items()
            }
            return dataclasses.replace(result, sets=changed, errors=("simulated input change",))

        with mock.patch.object(searches_module, "run_round", fatal):
            status, out, err = self.main(*self.QUICK)
        self.assertEqual(status, 2, err + out)
        self.assertIn("search seed 1 stopped at generation 1: the run of set", err)
        self.assertIn("simulated input change", err)
        self.assertEqual(self.benchmark_files(), [])

    def test_an_adopted_rebuild_keeps_the_keys_and_another_is_refused(self):
        """The settings hash covers the store's canonical executable: a rebuilt ./mimic outside
        the store's lineage is refused (exit 2, naming ``adopt``) before any run; once adopted,
        ``planned_keys`` equal their values before, the benchmark reruns nothing and its
        benchmark.json is unchanged."""
        status, _, err = self.main(*self.SMALL)
        self.assertEqual(status, 0, err)
        [first] = self.benchmark_files()
        first_bytes = first.read_bytes()
        with StoreLock(self.store):
            before = planned_keys(self.spec)
        quiet = lambda _: None  # noqa: E731
        run_named_set(self.spec, "test", report=quiet, workers=2, timeout_s=60)  # the evidence
        runs = self.runs_logged()
        rebuilt = rebuild_fake_mimic(self.root)
        status, _, err = self.main(*self.SMALL)
        self.assertEqual(status, 2, err)
        self.assertIn(rebuilt[:12], err)
        self.assertIn("`adopt`", err)
        self.assertEqual(self.runs_logged(), runs)
        self.assertEqual(adopt_command(self.spec_path, self.root, workers=2, report=quiet), 0)
        with StoreLock(self.store):
            self.assertEqual(planned_keys(self.spec), before)
        runs = self.runs_logged()
        status, out, err = self.main(*self.SMALL)
        self.assertEqual(status, 0, err)
        self.assertEqual(self.benchmark_files(), [first])
        self.assertEqual(first.read_bytes(), first_bytes)
        self.assertEqual(self.runs_logged(), runs)

    def test_a_best_on_both_faces_records_and_prints_both(self):
        """A best whose first parameter is at unit 0 and second at unit 1 records ``lower`` and
        ``upper`` under ``best.on_face`` and prints both on the one face line."""
        real = benchmark_module.faces_of
        self.enterContext(
            mock.patch.object(
                benchmark_module, "faces_of", lambda unit, names: real([0.0, 1.0, *unit[2:]], names)
            )
        )
        status, out, err = self.main(*self.SMALL)
        self.assertEqual(status, 0, err + out)
        [path] = self.benchmark_files()
        on_face = json.loads(path.read_text())["best"]["on_face"]
        first, second = list(on_face)[:2]
        self.assertEqual((on_face[first], on_face[second]), ("lower", "upper"))
        self.assertIn(f"on a face of the search box: {first} (lower), {second} (upper)", out)

    def test_a_benchmark_from_before_the_domain_marker_is_never_rewritten(self):
        """The same inputs as a stored benchmark whose settings lack ``search.domain`` give
        another settings hash, so the rerun writes a new directory and leaves the old file's bytes
        as they were."""
        real = benchmark_module.search_settings
        with mock.patch.object(
            benchmark_module,
            "search_settings",
            lambda *args: {k: v for k, v in real(*args).items() if k != "domain"},
        ):
            status, out, err = self.main(*self.SMALL)
        self.assertEqual(status, 0, err + out)
        [old] = self.benchmark_files()
        old_bytes = old.read_bytes()
        self.assertNotIn("domain", json.loads(old_bytes)["settings"]["search"])
        status, out, err = self.main(*self.SMALL)
        self.assertEqual(status, 0, err + out)
        [new] = [path for path in self.benchmark_files() if path != old]
        self.assertNotEqual(new.parent.name, old.parent.name)
        self.assertEqual(old.read_bytes(), old_bytes)
        self.assertEqual(json.loads(new.read_text())["settings"]["search"]["domain"], "unit_cube")

    def test_an_empty_region_searches_the_whole_box(self):
        region = write_region_directory(
            self.store / "regions" / "empty", self.spec, self.fit, self.emulator, empty=True
        )
        status, _, err = self.main(*self.SMALL, region=region)
        self.assertEqual(status, 0, err)
        [path] = self.benchmark_files()
        document = json.loads(path.read_text())
        self.assertTrue(document["region"]["empty"])
        self.assertEqual(document["swarms"][0]["bounds"][0], [0.0, 1.0])

    def test_known_bad_refused_before_any_run(self):
        """A region directory without posterior.json or posterior-draws.npz, a region of another
        emulator, altered draws, two seeds, 100 generations, and each search setting out of range
        (--starts 0 or -1; a --start-separation of 0, -1, nan or inf; --polish-max-iterations 0
        or 50, above the 49 whose 1 + 2N = 99 batches keep two-digit -pNN names;
        --polish-max-runs 0) are refused (exit 1) before any set is stored or run; a --starts that
        is not an integer is a usage mistake (exit 2)."""
        cases = []
        for missing in ("posterior.json", "posterior-draws.npz"):
            directory = write_region_directory(
                self.base / f"no-{missing}", self.spec, self.fit, self.emulator
            )
            (directory / missing).unlink()
            cases.append(((), directory, missing))
        other = write_region_directory(self.base / "other", self.spec, self.fit, "e" * 64)
        cases.append(((), other, f"{other / 'region.json'}: emulator"))
        altered = write_region_directory(self.base / "altered", self.spec, self.fit, self.emulator)
        with (altered / "posterior-draws.npz").open("ab") as handle:
            handle.write(b"x")
        cases.append(((), altered, f"{altered / 'posterior-draws.npz'}: SHA-256"))
        other_spec = write_region_directory(
            self.base / "other-spec",
            self.spec,
            self.fit,
            self.emulator,
            changes={"spec": {"source": "x", "sha256": "0" * 64}},
        )
        cases.append(((), other_spec, f"{other_spec / 'region.json'}: spec.sha256"))
        other_reducer = write_region_directory(
            self.base / "other-reducer",
            self.spec,
            self.fit,
            self.emulator,
            changes={"reducer_set_identity": "f" * 64},
        )
        cases.append(((), other_reducer, "records reducer set"))
        cases.append((("--seeds", "1,2"), self.region, "three distinct seeds"))
        cases.append((("--generations", "100"), self.region, "generations"))
        for flag, values in (
            ("--starts", ("0", "-1")),
            ("--start-separation", ("0", "-1", "nan", "inf")),
            ("--polish-max-iterations", ("0", "50")),
            ("--polish-max-runs", ("0",)),
        ):
            for value in values:
                cases.append(((flag, value), self.region, f"{flag} must be"))
        for arguments, region, fragment in cases:
            with self.subTest(fragment=fragment):
                status, _, err = self.main(*arguments, region=region)
                self.assertEqual(status, 1, err)
                self.assertIn(fragment, err)
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as caught:
            self.main("--starts", "two")
        self.assertEqual(caught.exception.code, 2)
        self.assertEqual(self.designs(), {})
        self.assertEqual(self.runs_logged(), 0)

    def rewrite_posterior(self, name: str, change=None, chain=None) -> Path:
        """A copy of the fixture's region directory whose ``posterior.json`` is changed by
        ``change`` (a function of its document) and, with ``chain``, whose draws are ``chain``
        (``posterior.json`` then records their SHA-256)."""
        directory = write_region_directory(self.base / name, self.spec, self.fit, self.emulator)
        document = json.loads((directory / "posterior.json").read_text())
        if chain is not None:
            buffer = io.BytesIO()
            np.savez(buffer, chain=chain)
            (directory / "posterior-draws.npz").write_bytes(buffer.getvalue())
            document["npz"]["sha256"] = sha256_bytes(buffer.getvalue())
        if change is not None:
            change(document)
        (directory / "posterior.json").write_text(json.dumps(document, indent=2) + "\n")
        return directory

    def test_known_bad_a_posterior_of_another_format_version_is_refused(self):
        """A posterior of format 1 (the inert coordinate conditioned, the chain of the searched
        parameters only), and a format-2 record stamped 1, 3, "2" or nothing: each refused
        (exit 1) by the version check, naming the file, the version found and the remedy, never
        by a later shape check, before any set is stored."""
        names = [parameter.name for parameter in self.spec.parameters.searched]
        stored = np.load(self.region / "posterior-draws.npz")["chain"]

        def format_1(document):
            document["format_version"] = 1
            del document["inert"]

        cases = [("format-1", format_1, stored[:, :, : len(names)], "1")]
        for value in (1, 3, "2", None):

            def stamp(document, value=value):
                if value is None:
                    del document["format_version"]
                else:
                    document["format_version"] = value

            cases.append((f"stamped-{value}", stamp, None, repr(value)))
        for name, change, chain, found in cases:
            with self.subTest(case=name):
                directory = self.rewrite_posterior(name, change, chain)
                status, _, err = self.main(*self.QUICK, region=directory)
                self.assertEqual(status, 1, err)
                self.assertIn(
                    f"{directory / 'posterior.json'}: a posterior of format version {found}, not 2",
                    err,
                )
                self.assertIn(
                    "refit the emulator and compute a new region with --posterior (a written "
                    "region is never replaced, and the old posterior's emulator is refused at "
                    "load)",
                    err,
                )
        self.assertEqual(self.designs(), {})
        self.assertEqual(self.runs_logged(), 0)

    def test_the_classification_reads_the_searched_columns_only(self):
        """The inert column set equal to the first searched parameter's (r = 1 with it) and the
        stored summary rewritten from that chain: the classification the agreement rests on
        (:func:`posterior_classes`) is the searched parameters' alone, the first parameter has no
        inert partner, and every class equals the one the same draws without the inert column
        give (``|r|`` to 1e-12, the correlation of 13 columns against that of 14)."""
        names = [parameter.name for parameter in self.spec.parameters.searched]
        chain = np.load(self.region / "posterior-draws.npz")["chain"].copy()
        chain[:, :, -1] = chain[:, :, 0]
        directory = write_region_directory(
            self.base / "correlated", self.spec, self.fit, self.emulator, chain=chain
        )
        with StoreLock(self.store):
            _, posterior = load_region_inputs(
                directory, self.spec, self.fit, self.emulator, self.identity
            )
        self.assertGreater(posterior.summary.correlation[0, -1], 0.999)
        parameters = self.spec.parameters.searched
        summary, classes = base_module.posterior_classes(posterior, parameters, 0.7, 0.5)
        self.assertEqual(summary.names, tuple(names))
        self.assertEqual([c.name for c in classes], names)
        self.assertNotIn(self.spec.inert_control.name, classes[0].partners)
        alone = classify(
            summarise(Draws(chain[:, :, : len(names)], parameters, None), posterior.levels),
            0.7,
            0.5,
        )
        for ours, theirs in zip(classes, alone, strict=True):
            self.assertEqual(
                dataclasses.replace(ours, max_abs_r=0.0, abs_r=()),
                dataclasses.replace(theirs, max_abs_r=0.0, abs_r=()),
            )
            assert_approx(ours.max_abs_r, theirs.max_abs_r, rel_tol=1e-12)
            self.assertEqual([n for n, _ in ours.abs_r], [n for n, _ in theirs.abs_r])
            for (_, value), (_, other) in zip(ours.abs_r, theirs.abs_r, strict=True):
                assert_approx(value, other, rel_tol=1e-12)

    def test_known_bad_a_posterior_without_the_levels_the_benchmark_reads(self):
        """A posterior whose levels (and so its summary's intervals) lack 0.68 is refused, exit 1,
        naming its levels, before any set is stored or run."""
        directory = write_region_directory(
            self.base / "levels", self.spec, self.fit, self.emulator, levels=(0.5, 0.9)
        )
        status, _, err = self.main(*self.QUICK, region=directory)
        self.assertEqual(status, 1, err)
        self.assertIn(f"{directory / 'posterior.json'}: levels [0.5, 0.9] lack 0.68", err)
        self.assertEqual(self.designs(), {})
        self.assertEqual(self.runs_logged(), 0)

    def test_known_good_widths_come_from_the_summary_not_the_thinned_draws(self):
        """A posterior whose draws are stored thinned (every 10th of 100 steps) while its summary
        is of the whole chain: the first parameter is narrow ([0.49, 0.51]) at every stored step
        and spans the box at the others, so its 90% width is about 0.36 over the chain and 0.02
        over the stored draws. With --width-threshold between the two, the benchmark classifies it
        as the summary says, not constrained, its width the summary's."""
        names = [parameter.name for parameter in self.spec.parameters.searched]
        rng = np.random.default_rng(7)
        chain = np.concatenate(
            [rng.uniform(*BOX, (100, 8, len(names))), rng.uniform(0.0, 1.0, (100, 8, 1))], axis=2
        )
        chain[::10, :, 0] = rng.uniform(0.49, 0.51, (10, 8))
        directory = write_region_directory(
            self.base / "thinned", self.spec, self.fit, self.emulator, chain=chain, thinning=10
        )
        document = json.loads((directory / "posterior.json").read_text())
        full = document["summary"]["parameters"][0]["intervals"][1]
        stored = np.quantile(chain[::10, :, 0], [0.05, 0.95])
        self.assertGreater(full["width_fraction_of_searched_range"], 0.3)
        self.assertLess(stored[1] - stored[0], 0.03)
        status, _, err = self.main(*self.QUICK, "--width-threshold", "0.2", region=directory)
        self.assertEqual(status, 0, err)
        [path] = self.benchmark_files()
        written = json.loads(path.read_text())
        self.assertNotIn(names[0], written["constrained"])
        first = written["classification"][0]
        self.assertEqual((first["name"], first["constrained"]), (names[0], False))
        self.assertEqual(first["width_90_fraction"], full["width_fraction_of_searched_range"])

    def test_known_bad_a_region_substeps_the_rows_cannot_carry_is_refused(self):
        """A spec holding SubSteps fixed at 12 cannot run a region judged at 14: refused, exit 1,
        before any set is stored."""
        raw = raw_mini_spec()
        raw["store"] = str(self.store)
        raw["substeps"] = {"fixed": 12}
        path = self.base / "fixed.yaml"
        path.write_text(yaml.safe_dump(raw, sort_keys=False))
        spec = load_calibration_spec(path, self.root)
        fit = load_fit_definition(self.fit_path, spec)
        region = write_region_directory(self.base / "fixed-region", spec, fit, self.emulator)
        argv = ["benchmark", "--spec", str(path), "--fit", str(self.fit_path)]
        argv += ["--emulator", self.emulator, "--region", str(region), *self.QUICK]
        err = io.StringIO()
        with mock.patch.object(cli, "REPO_ROOT", self.root):
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                status = cli.main(argv)
        self.assertEqual(status, 1, err.getvalue())
        self.assertIn("judged at SubSteps 14, but the spec's rows run at 12", err.getvalue())
        self.assertEqual(self.designs(), {})

    def test_known_bad_a_differing_first_generation_set_is_refused_with_its_reason(self):
        """A set already stored under seed 1's first generation name with other points: nothing
        is stored by the benchmark, so it is a refused input (exit 1), its message naming the seed,
        the generation and why."""
        with StoreLock(self.store):
            region, posterior = load_region_inputs(
                self.region, self.spec, self.fit, self.emulator, self.identity
            )
        h = swarm_hash(self.fit.identity, region.sha256, posterior.sha256, 3, 2, self.cube(region))
        dimension = len(self.spec.parameters.searched) + 1
        write_proposed_design(self.spec, swarm_set_name(h, 1, 1), [[0.5] * dimension] * 3, 0)
        status, out, err = self.main(*self.QUICK)
        self.assertEqual(status, 1, err + out)
        self.assertIn("search seed 1 stopped at generation 1", err)
        self.assertIn("the stored set under its name holds other points", err)
        self.assertIn("use new --seeds", err)
        self.assertEqual(self.runs_logged(), 0)

    def test_known_bad_a_rebuild_between_generations_stops_with_exit_2(self):
        """./mimic rebuilt after the first round is run: the second round's binary is not in the
        store's lineage, so it is refused before any of its runs and the benchmark stops, exit 2,
        naming the round and its first set and ``adopt``."""
        real = searches_module.run_round
        executable = self.root / "mimic"

        def then_rebuilt(spec, sets, **keywords):
            result = real(spec, sets, **keywords)
            executable.write_text(executable.read_text() + "# rebuilt\n")
            return result

        with mock.patch.object(searches_module, "run_round", then_rebuilt):
            status, out, err = self.main(*self.QUICK)
        self.assertEqual(status, 2, err + out)
        self.assertIn("search seed 1 stopped at generation 2 (round 2, its first set)", err)
        self.assertIn("`adopt`", err)
        self.assertEqual(self.runs_logged(), 9)  # the first round's runs only
        self.assertEqual(self.benchmark_files(), [])

    def test_known_bad_a_switch_between_member_binaries_between_generations_stops_it(self):
        """The binary replaced after the first round by another member of the store's lineage:
        the keys are the same, but the rounds are held to the binary they started with, so the
        second round stops before any of its runs (exit 2, naming ``binary_sha256``)."""
        executable = self.root / "mimic"
        origin = sha256_bytes(executable.read_bytes())
        member = sha256_bytes((executable.read_text() + "# rebuilt\n").encode())
        write_lineage(
            self.store,
            Lineage(
                (
                    {"sha256": origin, "role": "origin", "utc": "t"},
                    {"sha256": member, "role": "adopted", "utc": "t"},
                )
            ),
        )
        real = searches_module.run_round

        def then_switched(spec, sets, **keywords):
            result = real(spec, sets, **keywords)
            rebuild_fake_mimic(self.root)
            return result

        with mock.patch.object(searches_module, "run_round", then_switched):
            status, out, err = self.main(*self.QUICK)
        self.assertEqual(status, 2, err + out)
        self.assertIn("search seed 1 stopped at generation 2 (round 2, its first set)", err)
        self.assertIn(f"binary_sha256 {origin} -> {member}", err)
        self.assertIn("the run keys are unchanged", err)
        self.assertNotIn("would be planned with another", err)
        self.assertNotIn("new --seeds", err)
        self.assertEqual(self.runs_logged(), 9)  # the first round's runs only
        self.assertEqual(self.benchmark_files(), [])

    def edit_simulation_info(self) -> None:
        info = self.root / "simulations" / self.spec.simulation / "simulation_info.yaml"
        info.write_text(info.read_text().replace("omega_matter: 0.25", "omega_matter: 0.26", 1))

    def assert_stopped_on_the_file(self, status: int, out: str, err: str) -> None:
        """Exit 2, the changed role named, the remedy the file or a new store, not new seeds."""
        self.assertEqual(status, 2, err + out)
        self.assertIn("simulation_info recorded ", err)
        self.assertIn("restore the file, or use a new store", err)
        self.assertNotIn("--seeds", err)
        self.assertEqual(self.benchmark_files(), [])

    def test_known_bad_a_run_time_input_edited_between_rounds_stops_the_second(self):
        """``simulation_info.yaml`` edited after the first round is run: the second round is
        refused before any of its runs, and the benchmark stops naming the role."""
        real = searches_module.run_round
        calls = []

        def then_edited(spec, sets, **keywords):
            calls.append(keywords.get("expected_run_inputs"))
            result = real(spec, sets, **keywords)
            if len(calls) == 1:
                self.edit_simulation_info()
            return result

        with mock.patch.object(searches_module, "run_round", then_edited):
            status, out, err = self.main(*self.QUICK)
        self.assert_stopped_on_the_file(status, out, err)
        self.assertIn("search seed 1 stopped at generation 2 (round 2, its first set)", err)
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0], calls[1])
        self.assertEqual(self.runs_logged(), 9)  # the first round's runs only

    def test_known_bad_a_run_time_input_edited_after_the_emulator_check_runs_nothing(self):
        """The snapshot of the run-time inputs is taken before the emulator is accepted, so a file
        edited after that check and before the first round stops the benchmark with no run."""
        real = benchmark_module.check_emulator_current

        def then_edited(*arguments, **keywords):
            real(*arguments, **keywords)
            self.edit_simulation_info()

        with mock.patch.object(benchmark_module, "check_emulator_current", then_edited):
            status, out, err = self.main(*self.QUICK)
        self.assert_stopped_on_the_file(status, out, err)
        self.assertEqual(self.runs_logged(), 0)

    def test_known_bad_ctrl_c_outside_a_run_command_is_the_interruption(self):
        """Ctrl-C while a batch's design is built (outside a round's own handler): exit 2, the
        documented interruption, benchmark.json not written."""
        with mock.patch.object(searches_module, "proposed_design", side_effect=KeyboardInterrupt):
            status, _, err = self.main(*self.QUICK)
        self.assertEqual(status, 2, err)
        self.assertIn("interrupted; benchmark.json is not written", err)
        self.assertEqual(self.benchmark_files(), [])

    def test_known_bad_region_substeps_against_a_spec_without_substeps(self):
        """A spec without ``substeps`` runs at the template's held SubSteps: a region judged
        there is accepted, one judged at another value is refused."""
        raw = raw_mini_spec()
        del raw["substeps"]
        raw["store"] = str(self.store)
        path = self.base / "plain.yaml"
        path.write_text(yaml.safe_dump(raw, sort_keys=False))
        spec = load_calibration_spec(path, self.root)
        [held] = [int(h.value) for h in spec.held_fixed if h.key == "SubSteps"]
        check_region_substeps(spec, held, "region.json")
        with self.assertRaisesRegex(
            BenchmarkError, f"judged at SubSteps {held + 1}, but the spec's rows run at {held}"
        ):
            check_region_substeps(spec, held + 1, "region.json")

    def test_known_bad_a_region_without_posterior_files_is_refused_without_mimic(self):
        """The region's refusals come before the inputs are hashed: with no ./mimic at all, a
        region directory without posterior.json is still refused, exit 1."""
        (self.root / "mimic").unlink()
        (self.region / "posterior.json").unlink()
        status, _, err = self.main(*self.QUICK)
        self.assertEqual(status, 1, err)
        self.assertIn("no posterior.json", err)

    def test_known_bad_a_stale_emulator_is_refused_before_any_run(self):
        """R9: the region's emulator records training identity 1...1, but its training sets now
        give 2...2 under the current code (a changed run, reduction, column transform or training
        code, simulated): refused (exit 1) before any set is stored or run, naming the identity,
        both values and the remedy; the read is made holding the store lock. The known-good: the
        current identity, accepted and run."""
        locked = []
        real = region_module.training_data.side_effect

        def read(spec, store, sets, options=None):
            locked.append((Path(store) / LOCK_NAME).exists())
            return real(spec, store, sets, options=options)

        region_module.training_data.side_effect = read
        self.current_training = "2" * 64
        status, _, err = self.main(*self.QUICK)
        self.assertEqual(status, 1, err)
        for fragment in (
            "the region's emulator is stale under the current code",
            f"training identity {'2' * 64}, not the recorded {self.FIXTURE_TRAINING}",
            "refit the emulator (emulate) and recompute the region",
            "new --seeds alone would reuse the stale region",
        ):
            self.assertIn(fragment, err)
        self.assertEqual((self.designs(), self.runs_logged()), ({}, 0))
        self.assertEqual(self.benchmark_files(), [])
        self.current_training = self.FIXTURE_TRAINING
        status, _, err = self.main(*self.SMALL)
        self.assertEqual(status, 0, err)
        self.assertEqual(len(self.benchmark_files()), 1)
        self.assertEqual(locked, [True, True])

    def test_known_bad_an_emulator_of_another_reducer_set_is_stale_too(self):
        """R9: the check is region.emulator_training's whole check: a SensitivityError (an
        emulator fitted under another reducer set, or with inputs that are not the spec's) becomes
        a BenchmarkError (exit 1), its message kept and worded as a mismatch with the spec, not as
        staleness."""
        with mock.patch.object(region_module, "check_emulator") as check_emulator:
            check_emulator.side_effect = SensitivityError("fitted under reducer set x")
            status, _, err = self.main(*self.QUICK)
        self.assertEqual(status, 1, err)
        self.assertIn(
            "the region's emulator does not fit the spec now: another reducer set or other inputs "
            "(fitted under reducer set x)",
            err,
        )
        self.assertNotIn("stale under the current code", err)
        self.assertEqual((self.designs(), self.runs_logged()), ({}, 0))

    def test_two_spellings_of_the_inputs_write_the_same_bytes(self):
        """R11: the same spec, fit and region files named through a symlinked directory and a
        '..' component (and, on a case-insensitive filesystem, a case variant) write a
        byte-identical benchmark.json, each input recorded by one canonical spelling (the region's
        files relative to the store). The known-bad control: the spellings given differ."""
        status, _, err = self.main(*self.SMALL)
        self.assertEqual(status, 0, err)
        [path] = self.benchmark_files()
        first = path.read_bytes()
        document = json.loads(first)
        self.assertEqual(document["region"]["file"], "regions/fixture/region.json")
        self.assertEqual(document["posterior"]["file"], "regions/fixture/posterior.json")
        self.assertEqual(
            document["posterior"]["draws"]["file"], "regions/fixture/posterior-draws.npz"
        )
        canonical = benchmark_module.canonical_spelling
        self.assertEqual(document["spec"]["source"], canonical(self.spec_path, self.store))
        self.assertTrue(Path(document["spec"]["source"]).is_absolute())
        link = self.base.parent / f"{self.base.name}-link"
        link.symlink_to(self.base, target_is_directory=True)
        self.addCleanup(link.unlink)
        spellings = {
            "spec": link / "spec.yaml",
            "fit": self.base / "store" / ".." / "fit.yaml",
            "region": link / "store" / "regions" / "fixture",
        }
        if (self.base / "FIT.YAML").exists():  # a case-insensitive filesystem
            spellings["fit"] = self.base / "store" / ".." / "FIT.YAML"
        self.assertNotEqual(str(spellings["spec"]), str(self.spec_path))
        self.assertNotEqual(str(spellings["fit"]), str(self.fit_path))
        self.spec_path, self.fit_path = spellings["spec"], spellings["fit"]
        status, _, err = self.main(*self.SMALL, region=spellings["region"])
        self.assertEqual(status, 0, err)
        self.assertEqual(self.benchmark_files(), [path])
        self.assertEqual(path.read_bytes(), first)

    def test_canonical_spelling_settles_symlinks_case_and_the_store(self):
        """R11 by unit: a file through a symlinked directory, '..' and (where the filesystem
        ignores case) a case variant gives one spelling; a file in the store is relative to it;
        another file gives another spelling."""
        canonical = benchmark_module.canonical_spelling
        link = self.base.parent / f"{self.base.name}-alias"
        link.symlink_to(self.base, target_is_directory=True)
        self.addCleanup(link.unlink)
        expected = canonical(self.fit_path, self.store)
        self.assertEqual(expected, (self.base.resolve() / "fit.yaml").as_posix())
        for spelled in (link / "fit.yaml", self.base / "store" / ".." / "fit.yaml"):
            self.assertEqual(canonical(spelled, self.store), expected)
        if (self.base / "FIT.YAML").exists():
            self.assertEqual(canonical(self.base / "FIT.YAML", self.store), expected)
            upper = self.base / "STORE" / "regions" / "fixture" / "REGION.JSON"
            self.assertEqual(canonical(upper, link / "store"), "regions/fixture/region.json")
        self.assertEqual(
            canonical(self.region / "region.json", link / "store"), "regions/fixture/region.json"
        )
        self.assertNotEqual(canonical(self.spec_path, self.store), expected)

    def test_edited_scoring_code_writes_a_new_benchmark_directory(self):
        """The settings hash covers the scoring code: other column-transform code hashes give a
        second directory, the first benchmark.json left as it was."""
        status, _, err = self.main(*self.SMALL)
        self.assertEqual(status, 0, err)
        [first] = self.benchmark_files()
        first_bytes = first.read_bytes()
        with mock.patch.object(
            scoring_module, "code_sha256", lambda spec, statistics: {"edited": "0" * 64}
        ):
            status, _, err = self.main(*self.SMALL)
        self.assertEqual(status, 0, err)
        self.assertEqual(len(self.benchmark_files()), 2)
        self.assertEqual(first.read_bytes(), first_bytes)

    def test_ctrl_c_after_the_file_is_written_says_so(self):
        """Ctrl-C while the report prints (benchmark.json already written): exit 2, the message
        says the file was written, and it is there."""
        with mock.patch.object(benchmark_module, "_report", side_effect=KeyboardInterrupt):
            status, _, err = self.main(*self.SMALL)
        self.assertEqual(status, 2, err)
        [path] = self.benchmark_files()
        self.assertIn(f"interrupted after {path} was written", err)
        self.assertNotIn("is not written", err)

    def test_default_size(self):
        self.assertEqual(default_size(len(self.spec.parameters.searched)), 18)
        self.assertEqual(len(self.spec.parameters.searched), 13)
        self.assertTrue(re.fullmatch(r"[0-9a-f]{64}", self.emulator))


class TestOneSidedBenchmark(BenchmarkCase):
    def test_benchmark_json_marks_a_limit_and_leaves_a_two_sided_fit_unmarked(self):
        """The fixture fit, then the same fit with smf_z0 ``upper`` (its own region directory):
        the two-sided benchmark.json has no ``sense`` and the plain score rule; the sensed one has
        ``sense`` on each of smf_z0's columns and the one-sided sentence in both rules."""
        status, out, err = self.main(*self.SMALL)
        self.assertEqual(status, 0, err + out)
        raw = mini_fit()
        raw["statistics"][0]["sense"] = "upper"
        self.fit_path = self.base / "upper.yaml"
        self.fit_path.write_text(yaml.safe_dump(raw, sort_keys=False))
        sensed = load_fit_definition(self.fit_path, self.spec)
        region = write_region_directory(
            self.store / "regions" / "upper", self.spec, sensed, self.emulator, free=self.FREE
        )
        status, out, err = self.main(*self.SMALL, region=region)
        self.assertEqual(status, 0, err + out)
        documents = {
            json.loads(path.read_text())["fit_definition"]["identity"]: json.loads(path.read_text())
            for path in self.benchmark_files()
        }
        two_sided, upper = documents[self.fit.identity], documents[sensed.identity]
        one_sided = f"{SCORE_NOTE}. {scoring_module.ONE_SIDED_NOTE}"
        for document, sense, rule in ((two_sided, None, SCORE_NOTE), (upper, "upper", one_sided)):
            breakdown = document["best"]["score_breakdown"]
            self.assertEqual({c.get("sense") for c in breakdown["columns"]}, {sense})
            self.assertEqual((document["score_rule"], breakdown["rule"]), (rule, rule))


class TestBenchmarkGate(BenchmarkCase):
    """A fit that declares a validation criterion: ``benchmark`` needs a passing record under it,
    read when the benchmark starts."""

    def gate_fit(self):
        """Switch to the fit with a criterion; its region is written by :meth:`write_region`."""
        self.fit_path.write_text(
            yaml.safe_dump({**mini_fit(), "validation": CRITERION}, sort_keys=False)
        )
        self.fit = load_fit_definition(self.fit_path, self.spec)
        self.write_region()

    def write_region(self, **changes):
        self.region = write_region_directory(
            self.store / "regions" / "gated",
            self.spec,
            self.fit,
            self.emulator,
            free=self.FREE,
            changes=changes,
        )

    def record(self, status):
        return write_gate_record(self.store, self.emulator, self.fit, status)

    def assert_nothing_written(self):
        self.assertEqual(self.benchmark_files(), [])
        self.assertEqual(self.designs(), {})
        self.assertEqual(self.runs_logged(), 0)

    def test_a_fit_without_a_block_records_not_judged(self):
        status, out, err = self.main(*self.SMALL)
        self.assertEqual(status, 0, err + out)
        [path] = self.benchmark_files()
        self.assertEqual(
            json.loads(path.read_text())["validation"], {"status": "not judged", "records": []}
        )
        self.assertIn("not judged", out)

    def test_known_bad_no_record_refuses_before_any_set_or_run(self):
        self.gate_fit()
        status, _, err = self.main(*self.SMALL)
        self.assertEqual(status, 1, err)
        self.assertIn(self.emulator, err)
        self.assertIn(self.fit.identity, err)
        self.assert_nothing_written()

    def test_known_good_a_passing_record_runs_and_is_recorded(self):
        self.gate_fit()
        record = self.record("pass")
        status, out, err = self.main(*self.SMALL)
        self.assertEqual(status, 0, err + out)
        [path] = self.benchmark_files()
        recorded = json.loads(path.read_text())["validation"]
        self.assertEqual(recorded["status"], "passed")
        [entry] = recorded["records"]
        self.assertEqual(
            (entry["file"], entry["sha256"]), ("b.json", sha256_bytes(record.read_bytes()))
        )

    def test_known_bad_a_record_replaced_by_a_failing_one_after_the_region_refuses(self):
        self.gate_fit()
        self.record("pass")
        passed = emulator_gate(self.store, self.emulator, self.fit, report=lambda _: None)
        self.assertEqual(passed["status"], "passed")
        self.write_region(validation=passed)  # the region and its posterior record the pass
        self.record("fail")  # the same set's record, replaced after the region was written
        status, _, err = self.main(*self.SMALL)
        self.assertEqual(status, 1, err)
        self.assertIn("b.json fail", err)
        self.assert_nothing_written()

    def test_allowing_unvalidated_runs_a_refusal_and_records_the_override(self):
        self.gate_fit()
        self.record("fail")
        status, out, err = self.main(*self.SMALL, "--allow-unvalidated")
        self.assertEqual(status, 0, err + out)
        self.assertIn("OVERRIDDEN", out)
        [path] = self.benchmark_files()
        recorded = json.loads(path.read_text())["validation"]
        self.assertEqual(
            (recorded["status"], recorded["reason"]), ("overridden", "a failed record")
        )


class TestSearchControls(BenchmarkCase):
    """The benchmark's searches through the store: determinism (C4), independence (C7), the
    schedule, reruns, the runs cap and k (C8), the rounds' composition and the set numbering.

    Each benchmark here is three searches of 4 particles and 1 batch on the fixture region's two
    free parameters (:data:`CONTROL`), polishing two starts at least a quarter of a gate unit apart
    (one gate unit is about 0.27 of the fixture's 0.4-wide box, so a full unit would often leave
    the second start unfound) for one iteration unless a test says otherwise. A fresh store
    (:meth:`fresh_store`) holds only the region and the emulator, at the same paths, so a benchmark
    run there is made from nothing with the same inputs."""

    CONTROL = (
        "--size",
        "4",
        "--generations",
        "1",
        "--workers",
        "4",
        "--starts",
        "2",
        "--start-separation",
        "0.25",
        "--polish-max-iterations",
        "1",
    )

    def fresh_store(self) -> None:
        """Move the store aside and start a new one at the same path holding only its region and
        emulator directories."""
        aside = self.base / f"store-aside-{len(list(self.base.glob('store-aside-*')))}"
        os.rename(self.store, aside)
        self.store.mkdir()
        for name in ("regions", "emulators"):
            shutil.copytree(aside / name, self.store / name)

    def written(self, *arguments) -> tuple[bytes, dict]:
        status, out, err = self.main(*self.CONTROL, *arguments)
        self.assertEqual(status, 0, err + out)
        [path] = [p for p in self.benchmark_files() if self.settings_of(p) == arguments]
        return path.read_bytes(), json.loads(path.read_text())

    def settings_of(self, path: Path) -> tuple:
        """Which of this class's benchmarks a file is: the arguments it was run with beyond
        :data:`CONTROL`, read back from its settings."""
        settings = json.loads(path.read_text())["settings"]
        arguments = []
        if settings["search"]["starts"] != 2:
            arguments += ["--starts", str(settings["search"]["starts"])]
        if settings["search"]["separation"] != 0.25:
            arguments += ["--start-separation", f"{settings['search']['separation']:g}"]
        if settings["polish"]["max_iterations"] != 1:
            arguments += ["--polish-max-iterations", str(settings["polish"]["max_iterations"])]
        if settings["polish"]["max_runs"] != 240:
            arguments += ["--polish-max-runs", str(settings["polish"]["max_runs"])]
        if settings["seeds"] != [1, 2, 3]:
            arguments += ["--seeds", ",".join(str(seed) for seed in settings["seeds"])]
        return tuple(arguments)

    def command(self, **settings) -> tuple[int, list[str]]:
        """``benchmark_command`` called directly with :data:`CONTROL`'s settings (and
        ``settings``), its printed lines returned."""
        lines: list[str] = []
        status = benchmark_module.benchmark_command(
            self.spec_path,
            self.root,
            self.fit_path,
            self.emulator,
            self.region,
            size=4,
            generations=1,
            workers=4,
            starts=2,
            start_separation=0.25,
            polish_max_iterations=1,
            report=lines.append,
            **settings,
        )
        return status, lines

    def rounds_of(self, call) -> tuple[object, list[list[str]]]:
        """``call()`` with every round's set names recorded, in order."""
        real = searches_module.run_round
        rounds: list[list[str]] = []

        def recording(spec, sets, **keywords):
            rounds.append([entry.name for entry in sets])
            return real(spec, sets, **keywords)

        with mock.patch.object(searches_module, "run_round", recording):
            return call(), rounds

    def test_c4_the_same_inputs_give_the_same_bytes(self):
        """C4. The benchmark from nothing twice (a fresh store between, the same inputs at the same
        paths) writes the same benchmark.json bytes, the second time at another worker count, and
        makes the same number of runs.

        Known-bad: an implementation whose output varies between runs of identical inputs (here a
        writer that also records when it wrote, as a wall-clock time would): run twice, each in a
        fresh store, with the same arguments, its two files fail the same byte comparison. A
        sensitivity check besides: other seeds write other bytes."""
        runs = self.runs_logged()
        first, _ = self.written()
        made = self.runs_logged() - runs
        self.assertGreater(made, 12)
        self.fresh_store()
        runs = self.runs_logged()
        status, out, err = self.main(*self.CONTROL, "--workers", "1")
        self.assertEqual(status, 0, err + out)
        [path] = self.benchmark_files()
        self.assertEqual(path.read_bytes(), first)
        self.assertEqual(self.runs_logged() - runs, made)

        real = benchmark_module.benchmark_document

        def stamped(*arguments, **keywords):
            return {**real(*arguments, **keywords), "written_ns": time.monotonic_ns()}

        varying = []
        with mock.patch.object(benchmark_module, "benchmark_document", stamped):
            for _ in range(2):
                self.fresh_store()
                status, out, err = self.main(*self.CONTROL, "--workers", "1")
                self.assertEqual(status, 0, err + out)
                varying.append(path.read_bytes())
        self.assertNotEqual(varying[0], varying[1])
        self.assertNotEqual(varying[0], first)
        # A sensitivity check of the comparison, not a determinism control: other inputs.
        other, _ = self.written("--seeds", "4,5,6")
        self.assertNotEqual(other, first)

    def test_c8_lockstep_and_one_after_another_write_the_same_file(self):
        """C8. The benchmark in lockstep rounds (every search's generation, then the next batch of
        every unstopped polish of every search) and, from a fresh store, one search after
        another (each search's rounds alone) write the same bytes and make the same runs. The
        rounds themselves differ (the known-bad: a file that recorded them, or the round count,
        would differ between the schedules)."""
        runs = self.runs_logged()
        (status, _), lockstep_rounds = self.rounds_of(self.command)
        self.assertEqual(status, 0)
        [path] = self.benchmark_files()
        lockstep, made = path.read_bytes(), self.runs_logged() - runs
        self.fresh_store()
        runs = self.runs_logged()
        (status, _), sequential_rounds = self.rounds_of(
            lambda: self.command(schedule=base_module.ONE_AFTER_ANOTHER)
        )
        self.assertEqual(status, 0)
        self.assertEqual(path.read_bytes(), lockstep)
        self.assertEqual(self.runs_logged() - runs, made)
        self.assertEqual(sorted(sum(lockstep_rounds, [])), sorted(sum(sequential_rounds, [])))
        self.assertNotEqual(lockstep_rounds, sequential_rounds)
        self.assertGreater(len(sequential_rounds), len(lockstep_rounds))

    def test_c8_the_rounds_are_lockstep(self):
        """The rounds, worked from the written records: the first holds the three searches'
        generation 1 in seed order; round 1 + t holds, search by search and start by start, the
        t-th set of every polish that has one. Known-bad: one search after another does not
        (its first round holds one search's generation alone)."""
        (status, _), rounds = self.rounds_of(self.command)
        self.assertEqual(status, 0)
        [path] = self.benchmark_files()
        document = json.loads(path.read_text())
        swarms = document["swarms"]
        expected = [[swarm["sets"][0] for swarm in swarms]]
        longest = max(len(record["sets"]) for swarm in swarms for record in swarm["polishes"])
        for t in range(longest):
            expected.append(
                [
                    record["sets"][t]
                    for swarm in swarms
                    for record in swarm["polishes"]
                    if len(record["sets"]) > t
                ]
            )
        self.assertEqual(rounds, expected)
        self.assertEqual(len({len(swarm["polishes"]) for swarm in swarms} - {0}), 1)
        self.fresh_store()
        (status, _), sequential = self.rounds_of(
            lambda: self.command(schedule=base_module.ONE_AFTER_ANOTHER)
        )
        self.assertEqual(status, 0)
        self.assertNotEqual(sequential, expected)
        self.assertEqual(sequential[0], [swarms[0]["sets"][0]])

    def test_c8_a_rerun_on_a_full_store_makes_no_run_and_the_same_bytes(self):
        """C8. A rerun on the full store rewrites the same bytes, and the fake Mimic's run log (a
        counting runner) shows no new run and no new set. Known-bad: the same counter shows the
        runs a benchmark that asks for more (a second iteration) makes."""
        first, _ = self.written()
        before = (self.runs_logged(), self.designs())
        again, _ = self.written()
        self.assertEqual(again, first)
        self.assertEqual((self.runs_logged(), self.designs()), before)
        self.written("--polish-max-iterations", "2")
        self.assertGreater(self.runs_logged(), before[0])

    def test_c8_a_runs_cap_of_one_stops_at_the_end_of_the_first_iteration(self):
        """C8. --polish-max-runs 1 (with two iterations allowed): every polish stops "runs cap"
        after exactly one iteration, which ran at least one run of its own; its rerun is identical
        and makes no run. Known-bad: the same benchmark without the cap makes a second iteration
        in every polish that did not converge or stop by its own rule."""
        capped, document = self.written("--polish-max-iterations", "2", "--polish-max-runs", "1")
        polishes = [record for swarm in document["swarms"] for record in swarm["polishes"]]
        self.assertTrue(polishes)
        for record in polishes:
            self.assertEqual(record["stop"]["reason"], "runs cap")
            self.assertEqual(len(record["iterations"]), 1)
            self.assertGreaterEqual(record["runs"], 1)
        runs = self.runs_logged()
        again, _ = self.written("--polish-max-iterations", "2", "--polish-max-runs", "1")
        self.assertEqual((again, self.runs_logged()), (capped, runs))
        _, uncapped = self.written("--polish-max-iterations", "2")
        for record in [r for swarm in uncapped["swarms"] for r in swarm["polishes"]]:
            self.assertEqual(len(record["iterations"]), 2, record["stop"])

    def test_c8_k_3_is_a_prefix_of_k_4_and_reuses_its_sets(self):
        """C8. A k = 4 benchmark (six particles, so four starts are found in every search), then a
        k = 3 one: each search's polish starts and polish records at k = 3 equal the first three
        at k = 4, its history equals k = 4's without start 4, and it stores no new set and makes
        no run (its sets are k = 4's). Known-bad: k = 3 at another separation shares no polish
        set (another <p>) and its starts after the first need not be k = 4's."""
        status, out, err = self.main(*self.CONTROL, "--size", "6", "--starts", "4")
        self.assertEqual(status, 0, err + out)
        [four_path] = self.benchmark_files()
        four = json.loads(four_path.read_text())
        before = (self.runs_logged(), self.set_names())
        status, out, err = self.main(*self.CONTROL, "--size", "6", "--starts", "3")
        self.assertEqual(status, 0, err + out)
        [three_path] = [p for p in self.benchmark_files() if p != four_path]
        three = json.loads(three_path.read_text())
        self.assertEqual((self.runs_logged(), self.set_names()), before)
        for big, small in zip(four["swarms"], three["swarms"], strict=True):
            self.assertEqual((big["polish_shortfall"], len(big["polishes"])), (0, 4))
            self.assertEqual(small["polish_starts"], big["polish_starts"][:3])
            self.assertEqual(small["polishes"], big["polishes"][:3])
            self.assertEqual(
                small["history"], [p for p in big["history"] if (p["start"] or 0) <= 3]
            )
        self.assertNotEqual(three_path.parent, four_path.parent)
        status, out, err = self.main(
            *self.CONTROL, "--size", "6", "--starts", "3", "--start-separation", "0.5"
        )
        self.assertEqual(status, 0, err + out)
        [other] = [p for p in self.benchmark_files() if p not in (four_path, three_path)]
        polish_sets = {
            name
            for swarm in json.loads(other.read_text())["swarms"]
            for record in swarm["polishes"]
            for name in record["sets"]
        }
        self.assertTrue(polish_sets)
        self.assertEqual(polish_sets & before[1], set())
        self.assertEqual(self.set_names() - before[1], polish_sets)

    def test_c7_a_foreign_stored_run_near_a_start_changes_nothing(self):
        """C7. The benchmark from nothing (bytes A); then, in a fresh store, a foreign run stored
        first (a one-row proposed set at seed 1's first polish start moved by 0.02 of the unit
        range, 0.05 of BOX, in the first parameter: within the polish's first fit radius, 2 x 0.10
        of the unit-cube box) and the benchmark run again: the same bytes A, and the foreign run is
        in no record. Known-bad: a polish whose model is fitted on every stored run (its own
        evaluations, the foreign run and every other search's runs within its fit radius) changes
        seed 1's start 1 polish."""
        first, document = self.written()
        start = document["swarms"][0]["polish_starts"][0]
        foreign = [start["unit"][name] for name in document["searched"]]
        step = 0.05 * (BOX[1] - BOX[0])
        foreign[0] += step if foreign[0] + step <= BOX[1] else -step
        self.fresh_store()
        drawn = searches_module.drawn_substeps(self.spec, SUBSTEPS, design_module.MAPPING_VERSION)
        write_proposed_design(self.spec, "foreign", [[*foreign, *drawn]], 0)
        ran = run_named_set(self.spec, "foreign", workers=1, report=lambda _: None)
        self.assertEqual(ran.status, 0)
        [(_, foreign_key)] = ran.rows
        [row] = stored_design(self.spec, self.store, "foreign").rows
        names = [f"u_{name}" for name in document["searched"]]
        self.assertEqual([float(row.value(n)) for n in names], foreign)
        again, document = self.written()
        self.assertEqual(again, first)
        keys = {p["key"] for s in document["swarms"] for p in s["history"]}
        self.assertNotIn(foreign_key, keys)

        with StoreLock(self.store):
            stored = [(foreign, foreign_key)] + [
                ([p["unit"][n] for n in document["searched"]], p["key"])
                for s in document["swarms"]
                for p in s["history"]
            ]
            extra = [
                (
                    np.array(unit, dtype=np.float64),
                    weighted_residuals(
                        self.fit, run_columns(self.spec, self.store, key, ["smf_z0"])
                    ),
                )
                for unit, key in stored
            ]

        class FittedOnStoredRuns(polish_module.TrustRegionPolish):
            """The known-bad: the stored runs join the polish's own evaluations before its first
            model is fitted (a point it already holds is not added twice)."""

            def _fit_set(self, base, radius):
                if not getattr(self, "_joined", False):
                    self._joined = True
                    for unit, residuals in extra:
                        key = tuple(float(v) for v in unit)
                        if key in self._index:
                            continue
                        self._index[key] = len(self._points)
                        self._points.append(unit.copy())
                        self._residuals.append(residuals.copy())
                        self._scores.append(float(np.sum(residuals**2)))
                        self._evaluations.append(
                            polish_module.TrrEvaluation(0, 0, "start", key, math.inf, None, True)
                        )
                return super()._fit_set(base, radius)

        hashes = mock.patch.object(searches_module, "polish_hash", lambda *arguments: "0" * 12)
        self.fresh_store()
        with mock.patch.object(search_module, "TrustRegionPolish", FittedOnStoredRuns), hashes:
            status, out, err = self.main(*self.CONTROL)
        self.assertEqual(status, 0, err + out)
        variant = json.loads(
            [p for p in self.benchmark_files() if self.settings_of(p) == ()][0].read_text()
        )
        good = json.loads(first)["swarms"][0]
        bad = variant["swarms"][0]
        self.assertEqual(bad["polish_starts"][0]["key"], good["polish_starts"][0]["key"])
        self.assertNotEqual(
            [p["unit"] for p in bad["history"] if p["start"] == 1],
            [p["unit"] for p in good["history"] if p["start"] == 1],
        )

    def test_a_batch_with_nothing_new_stores_no_set(self):
        """A polish whose first iteration asks for nothing new (its repair proposes only its
        iterate, a point it holds, which de-duplication drops; with no fit point its model is zero,
        so every ladder trial is the iterate too): that iteration stores no set, and the next
        batch, iteration 2's repair, is -p02, so each polish's sets are -p01 to -pNN without a gap.
        Known-bad: the unchanged polish stores a set for iteration 1's repair, so its second
        iteration's repair is not -p02."""

        class FirstIterationEmpty(polish_module.TrustRegionPolish):
            def _repair(self, base, fit, delta, radius, free, at_low, at_high):
                if not self._iterations:
                    return [self._points[base].copy()]
                return super()._repair(base, fit, delta, radius, free, at_low, at_high)

        def check(document, first_iteration_empty):
            for swarm in document["swarms"]:
                for record in swarm["polishes"]:
                    iterations = record["iterations"]
                    asked = sum((it["repair"] > 0) + (it["ladder"] > 0) for it in iterations)
                    self.assertEqual(record["batches"], 1 + asked)
                    prefix = record["sets"][0][:-2]
                    self.assertEqual(
                        record["sets"], [f"{prefix}{b:02d}" for b in range(1, 2 + asked)]
                    )
                    points = [p for p in swarm["history"] if p["start"] == record["start"]]
                    self.assertEqual({p["batch"] for p in points}, set(range(1, 2 + asked)))
                    second = [p for p in points if p["batch"] == 2]
                    self.assertEqual({p["role"] for p in second}, {"repair"})
                    # -p02 is iteration 2's repair when iteration 1 asked for nothing, iteration
                    # 1's otherwise.
                    which = 1 if first_iteration_empty else 0
                    self.assertEqual(len(second), iterations[which]["repair"])
                    empty = (iterations[0]["repair"], iterations[0]["ladder"]) == (0, 0)
                    self.assertEqual(empty, first_iteration_empty)

        with mock.patch.object(search_module, "TrustRegionPolish", FirstIterationEmpty):
            _, document = self.written("--polish-max-iterations", "2")
        check(document, True)
        self.fresh_store()
        _, unchanged = self.written("--polish-max-iterations", "2")
        check(unchanged, False)


# The confirm command.


class TestBenchmarkWithMimic(unittest.TestCase):
    """A real ``benchmark`` with this repository's ``./mimic`` on the test spec's mini-Millennium
    box (skipped, with the reason, where ``./mimic`` is not built for sage16 on mini-Millennium or
    its tree files are absent: the store test's probe): the fixture emulator and region directory
    of :class:`BenchmarkCase`, three searches of 2 particles and 1 batch,
    each polishing one start for one iteration. Every polish evaluation is a verified, reduced
    run; each polish's start re-reads its search's best swarm run (the same key, so no new run);
    and the best run's weighted residuals' sum of squares is its recorded score to a relative
    1e-12."""

    @classmethod
    def setUpClass(cls):
        cls.root = require_mimic_executable()
        cls.base = class_tmp_path(cls)
        test_store.TestStoreWithMimic._probe.__func__(cls)

    def test_a_polished_benchmark_on_the_real_model(self):
        raw = raw_mini_spec()
        raw["store"] = str(self.base / "store")
        spec_path = self.base / "spec.yaml"
        spec_path.write_text(yaml.safe_dump(raw, sort_keys=False))
        spec = load_calibration_spec(spec_path, self.root)
        fit_path = self.base / "fit.yaml"
        fit_path.write_text(yaml.safe_dump(mini_fit(), sort_keys=False))
        fit = load_fit_definition(fit_path, spec)
        label = [o.column.label for o in fit.observed("smf_z0")][0]
        emulator = save_fixture_emulator(
            spec, {("smf_z0", label): lambda v: v["u_SubSteps"]}, points=16
        )
        region = write_region_directory(
            spec.store / "regions" / "fixture", spec, fit, emulator, free=BenchmarkCase.FREE
        )
        training = SimpleNamespace(identity=BenchmarkCase.FIXTURE_TRAINING)
        argv = ["benchmark", "--spec", str(spec_path), "--fit", str(fit_path)]
        argv += ["--emulator", emulator, "--region", str(region), "--size", "2"]
        argv += ["--generations", "1", "--starts", "1", "--polish-max-iterations", "1"]
        argv += ["--workers", "4"]
        out = io.StringIO()
        with mock.patch.object(region_module, "training_data", return_value=training):
            with mock.patch.object(cli, "REPO_ROOT", self.root), contextlib.redirect_stdout(out):
                status = cli.main(argv)
        self.assertEqual(status, 0, out.getvalue()[-3000:])
        [path] = sorted((spec.store / "benchmarks").glob("*/benchmark.json"))
        document = json.loads(path.read_text())
        self.assertEqual(document["format_version"], BENCHMARK_FORMAT_VERSION)
        identity = reducer_set_identity(spec, load_mimic_helpers(self.root))
        free = len(spec.parameters.searched)  # a search's box is the whole unit cube
        for swarm in document["swarms"]:
            [record] = swarm["polishes"]
            self.assertEqual(len(record["iterations"]), 1)
            history = swarm["history"]
            swarm_points = [p for p in history if p["phase"] == "swarm"]
            polish_points = [p for p in history if p["phase"] == "polish"]
            self.assertEqual(len(swarm_points), 2)
            self.assertEqual(record["evaluations"], len(polish_points))
            self.assertLessEqual(len(polish_points), 1 + 2 * free + 4)
            best_swarm = min(swarm_points, key=lambda point: point["score"])
            self.assertEqual(polish_points[0]["key"], best_swarm["key"])
            self.assertEqual(polish_points[0]["set"], record["sets"][0])
            for point in polish_points:
                stored = read_record(spec.store, point["key"])
                self.assertEqual(stored["status"], "verified")
                self.assertIn(identity, stored["reductions"])
        best = document["best"]
        with StoreLock(spec.store):
            columns = run_columns(spec, spec.store, best["key"], ["smf_z0"])
        total = float(np.sum(weighted_residuals(fit, columns) ** 2))
        self.assertLessEqual(abs(total - best["score"]), 1e-12 * best["score"])


def run_columns_of(key: str, columns: dict, floored: dict | None = None) -> RunColumns:
    """A :class:`RunColumns` of statistic ``s`` built by hand: per label ``(y, variance)``."""

    def made(entries):
        return tuple(
            column_of(TargetColumn(label, "s", "s", None, None), y, v)
            for label, (y, v) in entries.items()
        )

    return RunColumns(
        key=key,
        reducer_set_identity="0" * 64,
        statistics={"s": made(columns)},
        floored={"s": None if floored is None else made(floored)},
        volumes={"s": None},
    )


class TestFacesOf(unittest.TestCase):
    def test_the_boundary_of_each_face(self):
        """At most 0.01 of the unit range from 0 is the lower face and at least 0.99 the upper;
        anything between is on neither."""
        units = [0.0, 0.01, 0.0101, 0.5, 0.9899, 0.99, 1.0]
        names = [f"p{i}" for i in range(len(units))]
        self.assertEqual(
            list(faces_of(units, names).values()),
            ["lower", "lower", None, None, None, "upper", "upper"],
        )


def fit_of(sigma_obs: dict) -> SimpleNamespace:
    """A stand-in fit of statistic ``s`` masking the labels of ``sigma_obs`` at those sigmas."""
    observed = tuple(
        SimpleNamespace(column=SimpleNamespace(label=label), sigma=sigma)
        for label, sigma in sigma_obs.items()
    )
    return SimpleNamespace(statistics=(SimpleNamespace(name="s", observed=observed),))


class TestCompareRuns(unittest.TestCase):
    def test_known_good_differences_in_the_three_units(self):
        """Worked by hand: a (masked, sigma_obs 0.05): -1.9 - -2.0 = 0.1, / sqrt(max(0.01, 0.04))
        = 0.1 / 0.2 = 0.5 sigma, 0.1 / 0.05 = 2 obs sigma; b (not masked): 0.4 - 1.0 = -0.6, /
        sqrt(max(0.09, 0.01)) = -0.6 / 0.3 = -2 sigma, no obs sigma; c: the spec-box run has no
        value and no floored one, so no difference; d (masked): the spec-box run's empty bin takes
        its floored value -3.0 (variance 0.25), -2.0 - -3.0 = 1, / sqrt(0.25) = 2 sigma."""
        nan = math.nan
        spec_box = run_columns_of(
            "a" * 64,
            {"a": (-2.0, 0.01), "b": (1.0, 0.09), "c": (nan, nan), "d": (nan, 0.25)},
            floored={"a": (-2.0, 0.01), "b": (1.0, 0.09), "c": (nan, nan), "d": (-3.0, 0.25)},
        )
        box = run_columns_of(
            "b" * 64, {"a": (-1.9, 0.04), "b": (0.4, 0.01), "c": (1.0, 0.04), "d": (-2.0, 0.04)}
        )
        compared = confirm_module.compare_runs(spec_box, box, fit_of({"a": 0.05, "d": 0.5}))
        self.assertEqual([c.label for c in compared], ["a", "b", "c", "d"])
        a, b, c, d = compared
        self.assertAlmostEqual(a.larger_sigma, 0.2, places=15)
        self.assertAlmostEqual(a.difference, 0.1, places=12)
        self.assertAlmostEqual(a.difference_sigma, 0.5, places=12)
        self.assertAlmostEqual(a.difference_obs_sigma, 2.0, places=12)
        self.assertAlmostEqual(b.larger_sigma, 0.3, places=15)
        self.assertAlmostEqual(b.difference, -0.6, places=12)
        self.assertAlmostEqual(b.difference_sigma, -2.0, places=12)
        self.assertTrue(math.isnan(b.difference_obs_sigma))
        self.assertTrue(math.isnan(c.difference) and math.isnan(c.larger_sigma))
        self.assertIsNone(c.as_json()["difference_sigma"])
        self.assertAlmostEqual(d.difference_sigma, 2.0, places=12)
        self.assertAlmostEqual(d.difference_obs_sigma, 2.0, places=12)
        self.assertTrue(d.spec_box.floored and d.floored)
        self.assertFalse(d.box.floored)

    def test_a_masked_column_of_sigma_obs_zero_has_no_obs_sigma_difference(self):
        """A masked column whose sigma_obs is 0 has a null ``difference_obs_sigma`` (a division
        by zero would be an infinity), and its JSON is strict."""
        spec_box = run_columns_of("a" * 64, {"a": (1.0, 0.1)})
        box = run_columns_of("b" * 64, {"a": (2.0, 0.1)})
        [column] = confirm_module.compare_runs(spec_box, box, fit_of({"a": 0.0}))
        self.assertEqual(column.difference, 1.0)
        self.assertTrue(math.isnan(column.difference_obs_sigma))
        entry = json.loads(json.dumps(column.as_json(), allow_nan=False))
        self.assertIsNone(entry["difference_obs_sigma"])
        self.assertEqual(entry["difference"], 1.0)

    def test_known_bad_other_columns_are_refused(self):
        spec_box = run_columns_of("a" * 64, {"a": (1.0, 0.1)})
        box = run_columns_of("b" * 64, {"z": (1.0, 0.1)})
        with self.assertRaisesRegex(BenchmarkError, "other columns"):
            confirm_module.compare_runs(spec_box, box, fit_of({}))


def compared_of(
    statistic: str,
    differences: dict,
    floored: tuple = (),
    in_units: dict | None = None,
    in_obs_sigma: dict | None = None,
) -> list:
    """:class:`ComparedColumn` entries built by hand: per label its difference in sigma (NaN for
    a column either run has no value in, its larger sigma then NaN too); the difference in output
    units (``in_units``) and in obs sigma (``in_obs_sigma``) by label, by default twice and half the
    sigma difference; the labels in ``floored`` floored in the box."""
    units, obs = in_units or {}, in_obs_sigma or {}
    return [
        confirm_module.ComparedColumn(
            statistic,
            label,
            scoring_module.RunValue(0.0, 1.0, False),
            scoring_module.RunValue(0.0, 1.0, label in floored),
            math.nan if math.isnan(d) else 1.0,
            units.get(label, 2 * d),
            d,
            obs.get(label, d / 2),
        )
        for label, d in differences.items()
    ]


class TestConfirmSummary(unittest.TestCase):
    """``confirm_document``'s per-statistic summary on compared columns built by hand (the spec,
    the declared box's spec, the best point and the fit are stand-ins: only the summary and the
    scores are read)."""

    def document(self, compared) -> dict:
        base = tmp_path(self)
        source = base / "spec.yaml"
        source.write_text("stand-in\n")
        box = SimpleNamespace(first_file=0, last_file=3, n_files=4, total_files=8, volume=1.0)
        spec = SimpleNamespace(parameters=SimpleNamespace(searched=()), source=source, box=box)
        best = confirm_module.BenchmarkBest(
            base / "benchmark.json", "0" * 64, "a" * 64, (), (), 10, base, "set"
        )
        fit = SimpleNamespace(name="fit", identity="f" * 64)
        result = SimpleNamespace(
            total=3.5, per_statistic=lambda: {"p": 3.5}, floored=(("p", "p1"),)
        )
        scores = {"spec_box": result, "box": result}
        return confirm_module.confirm_document(
            spec, spec, best, "cf-x", {}, "0" * 64, compared, fit, scores
        )

    def test_known_good_counts_and_largest_by_hand(self):
        """p: differences in sigma (0.5, -2, NaN), twice that in output units, half in obs sigma:
        3 columns, 2 compared (the NaN has no value), 0 floored; the largest |d| is 2 at p1 in
        sigma, 4 in output units and 1 in obs sigma. q: (1, NaN): 2 columns, 1 compared, the
        largest |1| at q0 (2 and 0.5)."""
        nan = math.nan
        compared = compared_of("p", {"p0": 0.5, "p1": -2.0, "p2": nan})
        compared += compared_of("q", {"q0": 1.0, "q1": nan})
        summary = self.document(compared)["statistics"]
        self.assertEqual(
            summary,
            [
                {
                    "statistic": "p",
                    "columns": 3,
                    "compared": 2,
                    "floored": 0,
                    "largest_abs_difference_sigma": 2.0,
                    "largest_column": "p1",
                    "largest_abs_difference": 4.0,
                    "largest_difference_column": "p1",
                    "largest_abs_difference_obs_sigma": 1.0,
                    "largest_obs_sigma_column": "p1",
                },
                {
                    "statistic": "q",
                    "columns": 2,
                    "compared": 1,
                    "floored": 0,
                    "largest_abs_difference_sigma": 1.0,
                    "largest_column": "q0",
                    "largest_abs_difference": 2.0,
                    "largest_difference_column": "q0",
                    "largest_abs_difference_obs_sigma": 0.5,
                    "largest_obs_sigma_column": "q0",
                },
            ],
        )

    def test_known_bad_a_nan_column_is_neither_compared_nor_largest(self):
        """A NaN first in its statistic, where ``max`` over every column would keep it (each
        comparison with NaN is false), and a statistic of NaN only: neither NaN is counted as
        compared, chosen as largest or written as a largest value, in any unit."""
        nan = math.nan
        compared = compared_of("r", {"r0": nan, "r1": 0.5, "r2": -2.0})
        compared += compared_of("s", {"s0": nan})
        r, s = self.document(compared)["statistics"]
        self.assertEqual((r["columns"], r["compared"]), (3, 2))
        self.assertEqual((r["largest_column"], r["largest_abs_difference_sigma"]), ("r2", 2.0))
        self.assertEqual((s["columns"], s["compared"]), (1, 0))
        for key in ("largest_column", "largest_difference_column", "largest_obs_sigma_column"):
            self.assertIsNone(s[key])
        for key in (
            "largest_abs_difference_sigma",
            "largest_abs_difference",
            "largest_abs_difference_obs_sigma",
        ):
            self.assertIsNone(s[key])

    def test_known_bad_a_floored_column_is_not_the_largest(self):
        """f has the largest difference of its statistic but is floored in the box run: the
        largest is the next column, ``compared`` leaves f out, ``floored`` counts it and the
        document still lists it with its flag."""
        compared = compared_of("t", {"t0": 0.5, "f": 9.0, "t2": -2.0}, floored=("f",))
        document = self.document(compared)
        [entry] = document["statistics"]
        self.assertEqual((entry["columns"], entry["compared"], entry["floored"]), (3, 2, 1))
        self.assertEqual(entry["largest_column"], "t2")
        self.assertEqual(entry["largest_difference_column"], "t2")
        self.assertEqual(entry["largest_obs_sigma_column"], "t2")
        self.assertEqual(entry["largest_abs_difference_sigma"], 2.0)
        listed = {c["label"]: c for c in document["columns"]}
        self.assertEqual(list(listed), ["t0", "f", "t2"])
        self.assertTrue(listed["f"]["box"]["floored"])

    def test_each_unit_chooses_its_own_largest_column(self):
        """x0, x1, x2: the sigma differences (3, 1, 2) have their largest at x0, the output-unit
        ones (1, 5, 2) at x1 and the obs-sigma ones (1, 2, 4) at x2; the sign does not matter."""
        compared = compared_of(
            "x",
            {"x0": 3.0, "x1": -1.0, "x2": 2.0},
            in_units={"x0": 1.0, "x1": -5.0, "x2": 2.0},
            in_obs_sigma={"x0": 1.0, "x1": 2.0, "x2": -4.0},
        )
        [entry] = self.document(compared)["statistics"]
        self.assertEqual(
            (entry["largest_column"], entry["largest_abs_difference_sigma"]), ("x0", 3.0)
        )
        self.assertEqual(
            (entry["largest_difference_column"], entry["largest_abs_difference"]), ("x1", 5.0)
        )
        self.assertEqual(
            (entry["largest_obs_sigma_column"], entry["largest_abs_difference_obs_sigma"]),
            ("x2", 4.0),
        )

    def test_a_statistic_with_no_obs_sigma_difference_is_strict_json(self):
        """Every ``difference_obs_sigma`` null (the fit masks none of its columns): the whole
        document serialises with ``allow_nan=False`` and the obs-sigma largest is null, the other
        two units' not."""
        nan = math.nan
        compared = compared_of("u", {"u0": 1.0, "u1": -2.0}, in_obs_sigma={"u0": nan, "u1": nan})
        document = self.document(compared)
        entry = json.loads(json.dumps(document, allow_nan=False))["statistics"][0]
        self.assertIsNone(entry["largest_abs_difference_obs_sigma"])
        self.assertIsNone(entry["largest_obs_sigma_column"])
        self.assertEqual(entry["largest_column"], "u1")
        self.assertEqual(entry["largest_difference_column"], "u1")
        self.assertEqual([c["difference_obs_sigma"] for c in document["columns"]], [None, None])

    def test_the_document_records_the_fit_the_scores_and_the_rule_version(self):
        document = self.document(compared_of("p", {"p0": 1.0}))
        self.assertEqual(document["fit"], {"name": "fit", "identity": "f" * 64})
        self.assertEqual(document["rule_version"], 2)
        for run in ("spec_box", "box"):
            self.assertEqual(
                document["scores"][run],
                {"total": 3.5, "per_statistic": {"p": 3.5}, "floored": [["p", "p1"]]},
            )


class TestConfirmHash(unittest.TestCase):
    BENCHMARK = "64fa88d6bc3645343f0b540192d6d8db119d66fed0b6ed1e1dbde166353a1dc7"

    def test_known_good_the_rule_is_in_the_hash(self):
        """The campaign's benchmark on files 0-511: the hash with the rule is 4f959ee9d6a6, and
        the document without it hashes to the earlier rule's 4378c400c74d."""
        self.assertEqual(confirm_module.confirm_hash(self.BENCHMARK, 0, 511), "4f959ee9d6a6")
        unversioned = {"benchmark_sha256": self.BENCHMARK, "box": [0, 511]}
        text = json.dumps(unversioned, sort_keys=True, separators=(",", ":"))
        self.assertEqual(sha256_bytes(text.encode())[:12], "4378c400c74d")

    def test_another_benchmark_or_box_is_another_hash(self):
        hashes = {
            confirm_module.confirm_hash(benchmark, first, last)
            for benchmark in (self.BENCHMARK, "0" * 64)
            for first, last in ((0, 511), (0, 255))
        }
        self.assertEqual(len(hashes), 4)


class TestFailureReason(unittest.TestCase):
    """R13: the benchmark's failure-reason formatter reads a run record's attempts as the store
    does: a malformed record (each shape) gives the store's named reason, never an exception. The
    reason, which benchmark.json records, names the record relative to the store, so it is the same
    however the store's path is spelled; the run command's own message keeps the full path."""

    def test_known_good_and_known_bad_records(self):
        base = tmp_path(self)
        store = base / "store"
        link = base / "link"
        link.symlink_to(base, target_is_directory=True)
        spellings = (store, link / "store", store / ".." / "store")
        key = "a" * 64
        reason = searches_module._failure_reason
        self.assertEqual(reason(store, key, "the run's own"), "the run's own")
        write_store_run(store, key, [("s", "s-0000")], {}, "f" * 64, status="unverified")
        for spelled in spellings:
            self.assertEqual(reason(spelled, key, None), "unverified: no failure recorded")
        path = store / "runs" / key / "record.json"
        original = path.read_bytes()
        for shape in MALFORMED_ATTEMPTS:
            with self.subTest(shape=shape):
                written = malform_record(store, key, shape)
                texts = {reason(spelled, key, "fallback") for spelled in spellings}
                self.assertEqual(len(texts), 1, texts)
                [text] = texts
                self.assertTrue(
                    text.startswith(f"malformed run record: runs/{key}/record.json ("), text
                )
                self.assertIn(f"archive runs/{key} by hand", text)
                self.assertNotIn(str(base), text)
                full = malformed_record(store, key, json.loads(path.read_text()))
                self.assertTrue(full.startswith(f"malformed run record: {path} ("), full)
                self.assertEqual(path.read_bytes(), written)
                path.write_bytes(original)

    def test_an_unreadable_record_is_named_relative_to_the_store(self):
        """A record that cannot be read gives the store's ``unreadable run record`` reason with
        the record relative to the store, the same for every spelling of the store's path (known
        bad: the absolute path, which differs between spellings); the store's own message keeps
        the full path."""
        base = tmp_path(self)
        store = base / "store"
        link = base / "link"
        link.symlink_to(base, target_is_directory=True)
        spellings = (store, link / "store", store / ".." / "store")
        key = "a" * 64
        write_store_run(store, key, [("s", "s-0000")], {}, "f" * 64, status="unverified")
        path = store / "runs" / key / "record.json"
        path.write_text("{")
        texts = {searches_module._failure_reason(spelled, key, "fallback") for spelled in spellings}
        self.assertEqual(len(texts), 1, texts)
        [text] = texts
        self.assertTrue(text.startswith(f"unreadable run record: runs/{key}/record.json ("), text)
        self.assertIn(f"archive runs/{key} by hand", text)
        self.assertNotIn(str(base), text)
        record, problem = load_record(store, key)
        self.assertIsNone(record)
        full = unreadable_record(store, key, problem)
        self.assertTrue(full.startswith(f"unreadable run record: {path} ("), full)


class ConfirmCase(BenchmarkCase):
    """BenchmarkCase on tree files 0-3, so a confirmation can run on the whole box, 0-7."""

    BOX = (0, 3)

    def benchmark(self) -> Path:
        status, out, err = self.main(*self.SMALL)
        self.assertEqual(status, 0, err + out)
        [path] = self.benchmark_files()
        return path

    def confirm(self, benchmark: Path, box: str = "0,7", *extra, fit: Path | None = None):
        argv = ["confirm", "--spec", str(self.spec_path), "--fit", str(fit or self.fit_path)]
        argv += ["--benchmark", str(benchmark), "--box", box, *extra]
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(cli, "REPO_ROOT", self.root):
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                status = cli.main(argv)
        return status, out.getvalue(), err.getvalue()

    def confirmations(self) -> list:
        return sorted((self.store / "benchmarks").glob("*/confirm-*.json"))


class TestConfirm(ConfirmCase):
    def test_known_good_the_best_point_on_the_declared_box(self):
        """The benchmark's best point, stored as the one-row set cf-<h> with physical values
        equal to the benchmark run's bit for bit (and, on the spec's box 0-3, its key), runs on
        files 0-7 as a run of its own key and reducer set; confirm-<h>.json compares every
        column. A rerun runs nothing and writes nothing."""
        path = self.benchmark()
        best = json.loads(path.read_text())["best"]
        runs = self.runs_logged()
        status, out, err = self.confirm(path)
        self.assertEqual(status, 0, err + out)
        self.assertEqual(self.runs_logged(), runs + 1)

        # <h>: the SHA-256 of the canonical JSON of the benchmark file's SHA-256 and the box.
        digest = sha256_bytes(path.read_bytes())
        text = '{"benchmark_sha256":"' + digest + '","box":[0,7],"rule":2}'
        h = sha256_bytes(text.encode())[:12]
        self.assertEqual(confirm_module.confirm_hash(digest, 0, 7), h)
        name = f"cf-{h}"
        self.assertIn(name, self.set_names())
        self.assertIsNotNone(SET_NAME_PATTERN.fullmatch(name))
        [written] = self.confirmations()
        self.assertEqual(written, path.parent / f"confirm-{h}.json")
        document = json.loads(written.read_text())

        with StoreLock(self.store):
            design = stored_design(self.spec, self.store, name)
            inputs = prepare_inputs(self.spec, self.store / INPUTS_HASH_CACHE)
            [planned] = plan_runs(
                self.spec, inputs.template, design, inputs.executable_sha256, inputs.inputs_sha256
            )
        [row] = design.rows
        for parameter in self.spec.parameters.searched:
            value = float(row.value(parameter.name))
            self.assertEqual(value.hex(), float(best["physical"][parameter.name]).hex())
        self.assertEqual(int(row.value("SubSteps")), SUBSTEPS)
        self.assertEqual(planned.key, best["key"])  # its key on the spec's box

        box_key = document["runs"]["box"]["key"]
        self.assertNotEqual(box_key, best["key"])
        record = read_record(self.store, box_key)
        self.assertEqual(record["status"], "verified")
        fields = record["key_fields"]
        self.assertEqual((fields["first_file"], fields["last_file"]), (0, 7))
        spec_fields = read_record(self.store, best["key"])["key_fields"]
        self.assertEqual((spec_fields["first_file"], spec_fields["last_file"]), (0, 3))
        run_file = yaml.safe_load((self.store / "runs" / box_key / "run.yaml").read_text())
        self.assertEqual(run_file["input"]["first_file"], 0)
        self.assertEqual(run_file["input"]["last_file"], 7)
        box_spec = with_box(self.spec, 0, 7)
        box_identity = reducer_set_identity(box_spec, load_mimic_helpers(self.root))
        self.assertNotEqual(box_identity, self.identity)
        self.assertEqual(document["runs"]["box"]["reducer_set_identity"], box_identity)
        self.assertEqual(document["runs"]["spec_box"]["reducer_set_identity"], self.identity)
        self.assertIn(box_identity, record["reductions"])
        # The whole box holds twice the volume of files 0-3 (8 of 8 files against 4 of 8).
        self.assertEqual(document["box"]["volume_mpc3_h3"], 62.5**3)
        self.assertEqual(document["spec_box"]["volume_mpc3_h3"], 62.5**3 * 4 / 8)
        self.assertEqual(document["benchmark"]["sha256"], digest)
        self.assertEqual(document["set"], name)

        # Each column against its two runs' values, read again here.
        statistics = [statistic.name for statistic in self.spec.statistics]
        with StoreLock(self.store):
            first = run_columns(self.spec, self.store, best["key"], statistics)
            second = run_columns(box_spec, self.store, box_key, statistics)
        columns = {(c["statistic"], c["label"]): c for c in document["columns"]}
        self.assertEqual(len(columns), sum(len(v) for v in first.statistics.values()))
        compared = 0
        for statistic in statistics:
            pairs = zip(first.statistics[statistic], second.statistics[statistic], strict=True)
            for a, b in pairs:
                entry = columns[(statistic, a.label)]
                if math.isfinite(a.y) and math.isfinite(b.y):
                    larger = max(a.variance, b.variance, VARIANCE_FLOOR)
                    expected = (b.y - a.y) / math.sqrt(larger)
                    self.assertAlmostEqual(entry["difference_sigma"], expected, places=9)
                    self.assertEqual(entry["difference"], b.y - a.y)
                    compared += 1
        self.assertGreater(compared, 0)
        # The fit, the rule version and each run's score under the fit.
        self.assertEqual(document["fit"], {"name": self.fit.name, "identity": self.fit.identity})
        self.assertEqual(document["rule_version"], 2)
        for run, columns_of_run in (("spec_box", first), ("box", second)):
            result = score(self.fit, columns_of_run)
            self.assertEqual(document["scores"][run]["total"], result.total)
            self.assertEqual(document["scores"][run]["per_statistic"], dict(result.per_statistic()))
            self.assertEqual(document["scores"][run]["floored"], [list(c) for c in result.floored])
        self.assertIn(f"wrote {written}", out)

        before = (self.runs_logged(), self.designs(), written.read_bytes())
        respelled = path.parent / ".." / path.parent.name / path.name
        status, out, err = self.confirm(respelled)
        self.assertEqual(status, 0, err + out)
        self.assertEqual((self.runs_logged(), self.designs(), written.read_bytes()), before)
        self.assertIn("unchanged (already written)", out)
        self.assertFalse((self.store / ".lock").exists())

    def test_known_bad_refused_before_any_set_is_stored(self):
        """A box outside the simulation's files (0-7), the spec's own box, a benchmark file the
        store does not hold exit 1, and a rebuilt Mimic outside the store's lineage exits 2 naming
        ``adopt``, storing no set and running nothing; a malformed --box is a usage mistake (2)."""
        path = self.benchmark()
        before = (self.runs_logged(), self.designs())
        copy = self.base / "elsewhere.json"
        copy.write_bytes(path.read_bytes() + b"\n")
        exact = self.base / "exact-copy.json"
        exact.write_bytes(path.read_bytes())
        for arguments, fragment in (
            ((path, "0,8"), "box: files 0-8"),
            ((path, "3,1"), "box: files 3-1"),
            ((path, "0,3"), "the spec's own box"),
            ((copy, "0,7"), "not the benchmark.json the spec's store holds"),
            ((exact, "0,7"), "not the benchmark.json the spec's store holds"),
        ):
            status, _, err = self.confirm(*arguments)
            self.assertEqual(status, 1, err)
            self.assertIn(fragment, err)
        for box in ("0", "a,b", "0,-1"):
            with self.subTest(box=box):
                with self.assertRaises(SystemExit) as caught:
                    self.confirm(path, box)
                self.assertEqual(caught.exception.code, 2)
        rebuild_fake_mimic(self.root)
        status, _, err = self.confirm(path)
        self.assertEqual(status, 2, err)
        self.assertIn("`adopt`", err)
        self.assertEqual((self.runs_logged(), self.designs()), before)
        self.assertEqual(self.confirmations(), [])

    def test_known_bad_the_fit_is_required_and_must_be_the_benchmarks(self):
        """No ``--fit`` is a usage error (exit 2); a fit of another identity than the
        benchmark's is a BenchmarkError naming both identities, before anything is stored or
        run."""
        path = self.benchmark()
        before = (self.runs_logged(), self.designs())
        argv = ["confirm", "--spec", str(self.spec_path), "--benchmark", str(path), "--box", "0,7"]
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as caught:
            cli.main(argv)
        self.assertEqual(caught.exception.code, 2)
        other = mini_fit()
        other["statistics"][0]["weight"] = 2
        other_path = self.base / "other-fit.yaml"
        other_path.write_text(yaml.safe_dump(other, sort_keys=False))
        other_identity = load_fit_definition(other_path, self.spec).identity
        self.assertNotEqual(other_identity, self.fit.identity)
        with self.assertRaises(BenchmarkError) as raised:
            confirm_module.confirm_command(
                self.spec_path, self.root, other_path, path, 0, 7, report=lambda _: None
            )
        self.assertIn(other_identity, str(raised.exception))
        self.assertIn(self.fit.identity, str(raised.exception))
        status, _, err = self.confirm(path, fit=other_path)
        self.assertEqual(status, 1, err)
        self.assertEqual((self.runs_logged(), self.designs()), before)
        self.assertEqual(self.confirmations(), [])

    def test_known_bad_a_member_binary_switched_before_the_run_stops_it(self):
        """The binary replaced by another member of the lineage after confirm prepared its run
        stops it (PlannedKeysChanged, exit 2) before the run; the member binary then confirms, and
        the confirmation records the canonical executable."""
        path = self.benchmark()
        origin = sha256_bytes((self.root / "mimic").read_bytes())
        member = sha256_bytes(((self.root / "mimic").read_text() + "# rebuilt\n").encode())
        members = read_lineage(self.store).members
        adopted = {"sha256": member, "role": "adopted", "utc": "t"}
        write_lineage(self.store, Lineage((*members, adopted)))
        real = confirm_module.run_round

        def switched(spec, sets, **keywords):
            rebuild_fake_mimic(self.root)
            return real(spec, sets, **keywords)

        runs = self.runs_logged()
        with mock.patch.object(confirm_module, "run_round", switched):
            with self.assertRaises(PlannedKeysChanged) as caught:
                confirm_module.confirm_command(
                    self.spec_path, self.root, self.fit_path, path, 0, 7, report=lambda _: None
                )
        self.assertIn("binary_sha256", str(caught.exception))
        self.assertEqual(self.runs_logged(), runs)
        self.assertEqual(self.confirmations(), [])
        status, out, err = self.confirm(path)
        self.assertEqual(status, 0, err + out)
        [written] = self.confirmations()
        box = json.loads(written.read_text())["runs"]["box"]
        self.assertEqual(box["executable_sha256"], origin)

    def test_known_bad_a_failed_run_exits_2_and_a_rerun_retries_it(self):
        path = self.benchmark()
        (self.root / FAKE_MIMIC_MODE).write_text("exit1")
        status, _, err = self.confirm(path)
        self.assertEqual(status, 2, err)
        self.assertIn("failed", err)
        self.assertEqual(self.confirmations(), [])
        (self.root / FAKE_MIMIC_MODE).unlink()
        runs = self.runs_logged()
        status, out, err = self.confirm(path)
        self.assertEqual(status, 0, err + out)
        self.assertEqual(self.runs_logged(), runs + 1)
        self.assertEqual(len(self.confirmations()), 1)

    def test_known_bad_a_comparison_failure_after_the_run_exits_2(self):
        """A failure after the set is stored and run (here the comparison) is never a refused
        input: exit 2, the run made, no file written."""
        path = self.benchmark()
        runs = self.runs_logged()
        failing = mock.patch.object(
            confirm_module, "compare_runs", side_effect=BenchmarkError("other columns")
        )
        with failing:
            status, _, err = self.confirm(path)
        self.assertEqual(status, 2, err)
        self.assertIn("is stored but its comparison failed: BenchmarkError: other columns", err)
        self.assertEqual(self.runs_logged(), runs + 1)
        self.assertEqual(self.confirmations(), [])

    def test_known_bad_a_reference_run_of_other_run_time_inputs_is_refused(self):
        """A best run whose latest attempt records another simulation_info.yaml is refused as the
        reference (exit 1, naming the role), storing no set and running nothing; the same run with
        no run-time inputs recorded (one stored before they were) is confirmed."""
        path = self.benchmark()
        key = confirm_module.read_benchmark_best(path, self.spec).key
        record_path = self.store / "runs" / key / "record.json"
        record = json.loads(record_path.read_text())
        self.assertIn("run_inputs", record["attempts"][-1])
        record["attempts"][-1]["run_inputs"]["simulation_info"] = "0" * 64
        edited = (json.dumps(record, indent=2) + "\n").encode()
        record_path.write_bytes(edited)
        before = (self.runs_logged(), self.designs())
        status, _, err = self.confirm(path)
        self.assertEqual(status, 1, err)
        self.assertIn(f"the best run {key} was made under other run-time inputs", err)
        self.assertIn(f"simulation_info recorded {'0' * 12}, now ", err)
        self.assertEqual((self.runs_logged(), self.designs()), before)
        self.assertEqual(self.confirmations(), [])
        self.assertEqual(record_path.read_bytes(), edited)
        del record["attempts"][-1]["run_inputs"]
        record_path.write_text(json.dumps(record, indent=2) + "\n")
        status, out, err = self.confirm(path)
        self.assertEqual(status, 0, err + out)
        self.assertEqual(len(self.confirmations()), 1)

    def test_known_bad_run_time_inputs_changing_between_the_two_runs_are_refused(self):
        """The box run must share the reference run's run-time inputs. Inputs that differ when
        the box run's are prepared refuse before anything is stored (exit 1); a file edited after
        that is refused by the run command's guard before the box run (exit 2, nothing run), and
        confirm succeeds once it is restored; a box run recorded under other inputs anyway stops
        confirm without writing a comparison, and archiving its run directory is the remedy."""
        path = self.benchmark()
        real_prepare = confirm_module.prepare_inputs
        calls = []

        def second_differs(spec, *arguments, **keywords):
            inputs = real_prepare(spec, *arguments, **keywords)
            calls.append(spec)
            if len(calls) == 2:  # the box run's inputs
                moved = {**inputs.run_inputs, "simulation_info": "0" * 64}
                return dataclasses.replace(inputs, run_inputs=moved)
            return inputs

        before = (self.runs_logged(), self.designs())
        with mock.patch.object(confirm_module, "prepare_inputs", second_differs):
            status, _, err = self.confirm(path)
        self.assertEqual(status, 1, err)
        self.assertIn("the run-time inputs changed while confirm prepared its run", err)
        self.assertRegex(err, r"simulation_info recorded [0-9a-f]{12}, now 0{12}\)")
        self.assertEqual((self.runs_logged(), self.designs()), before)

        info = self.root / "simulations" / self.spec.simulation / "simulation_info.yaml"
        original = info.read_text()
        self.assertIn("omega_matter: 0.25", original)
        real_run_round = confirm_module.run_round

        def edit_then_run(*arguments, **keywords):
            info.write_text(original.replace("omega_matter: 0.25", "omega_matter: 0.26"))
            return real_run_round(*arguments, **keywords)

        runs = self.runs_logged()
        with mock.patch.object(confirm_module, "run_round", edit_then_run):
            status, _, err = self.confirm(path)
        info.write_text(original)
        # The run command's guard refuses before Mimic starts: no box run is made or stored, so
        # restoring the file is enough.
        self.assertEqual(status, 2, err)
        self.assertIn("its runs would read other run-time inputs than expected", err)
        self.assertIn("simulation_info recorded ", err)
        self.assertEqual(self.runs_logged(), runs)
        self.assertEqual(self.confirmations(), [])
        status, out, err = self.confirm(path)
        self.assertEqual(status, 0, err + out)
        self.assertEqual(self.runs_logged(), runs + 1)
        [written] = self.confirmations()
        key = json.loads(written.read_text())["runs"]["box"]["key"]

        # The backstop: a box run recorded under other run-time inputs (written here by hand)
        # stops confirm, and its remedy holds: archive the key's run directory, run again.
        def run_then_move_inputs(*arguments, **keywords):
            outcome = real_run_round(*arguments, **keywords)
            record_path = self.store / "runs" / key / "record.json"
            record = json.loads(record_path.read_text())
            record["attempts"][-1]["run_inputs"]["simulation_info"] = "0" * 64
            record_path.write_text(json.dumps(record, indent=2) + "\n")
            return outcome

        with mock.patch.object(confirm_module, "run_round", run_then_move_inputs):
            status, _, err = self.confirm(path)
        self.assertEqual(status, 2, err)
        self.assertIn("was made under other run-time inputs than the best run", err)
        self.assertIn(f"archive {self.store / 'runs' / key} by hand", err)
        status, _, err = self.confirm(path)
        self.assertEqual(status, 2, err)  # the run command refuses that key now
        self.assertIn("run-time inputs changed", err)
        shutil.move(self.store / "runs" / key, self.base / "archived-run")
        status, out, err = self.confirm(path)
        self.assertEqual(status, 0, err + out)
        self.assertEqual(self.runs_logged(), runs + 2)

    def test_known_bad_a_confirmation_of_other_inputs_is_refused_before_any_run(self):
        """A written confirm-<h>.json whose run was planned with other inputs is refused (exit 1)
        before the set is run, the file untouched and nothing run."""
        path = self.benchmark()
        status, _, err = self.confirm(path)
        self.assertEqual(status, 0, err)
        [written] = self.confirmations()
        document = json.loads(written.read_text())
        document["runs"]["box"]["inputs_sha256"] = "0" * 64
        edited = (json.dumps(document, indent=2) + "\n").encode()
        written.write_bytes(edited)
        runs = self.runs_logged()
        with mock.patch.object(confirm_module, "run_round") as run_round:
            status, _, err = self.confirm(path)
        self.assertEqual(status, 1, err)
        self.assertIn("planned with another inputs_sha256", err)
        run_round.assert_not_called()
        self.assertEqual(self.runs_logged(), runs)
        self.assertEqual(written.read_bytes(), edited)

    def test_known_bad_a_written_confirmation_of_other_content_is_never_replaced(self):
        path = self.benchmark()
        status, _, err = self.confirm(path)
        self.assertEqual(status, 0, err)
        [written] = self.confirmations()
        document = json.loads(written.read_text())
        document["columns"][0]["difference_sigma"] = 99.0
        edited = (json.dumps(document, indent=2) + "\n").encode()
        written.write_bytes(edited)
        status, _, err = self.confirm(path)
        self.assertEqual(status, 2, err)
        self.assertIn("already holds a confirmation of other content (it differs in columns)", err)
        self.assertEqual(written.read_bytes(), edited)

    def test_any_spelling_of_the_stores_benchmark_file_is_accepted(self):
        """R14: the store's own benchmark.json named through a symlinked directory and (on a
        case-insensitive filesystem) a case variant is the same file (Path.samefile): accepted,
        the same confirmation (written once, then unchanged). The known-bad controls (a copy
        elsewhere, exact or not) are test_known_bad_refused_before_any_set_is_stored."""
        path = self.benchmark()
        link = self.base.parent / f"{self.base.name}-link"
        link.symlink_to(self.base, target_is_directory=True)
        self.addCleanup(link.unlink)
        symlinked = link / path.relative_to(self.base)
        status, out, err = self.confirm(symlinked)
        self.assertEqual(status, 0, err + out)
        [written] = self.confirmations()
        first = written.read_bytes()
        spellings = [path]
        if (path.parent / "BENCHMARK.JSON").exists():  # a case-insensitive filesystem
            spellings.append(path.parent / "BENCHMARK.JSON")
        for spelled in spellings:
            with self.subTest(spelled=spelled):
                status, out, err = self.confirm(spelled)
                self.assertEqual(status, 0, err + out)
                self.assertIn("unchanged (already written)", out)
        self.assertEqual(written.read_bytes(), first)

    def test_known_bad_a_confirm_file_that_is_not_a_confirmation_is_refused(self):
        """R14: an existing confirm-<h>.json that is not JSON, or is JSON but not an object, or
        an object without runs.box, exits 1 with the documented message before the set is run,
        the file untouched. The known-good: the written confirmation, accepted unchanged."""
        path = self.benchmark()
        status, _, err = self.confirm(path)
        self.assertEqual(status, 0, err)
        [written] = self.confirmations()
        good = written.read_bytes()
        runs = self.runs_logged()
        for content, fragment in (
            (b"not json\n", "not JSON"),
            (b"[1, 2]\n", "not a JSON object but a list"),
            (b'"text"\n', "not a JSON object but a str"),
            (b'{"runs": []}\n', "no runs.box mapping"),
        ):
            written.write_bytes(content)
            with self.subTest(content=content):
                with mock.patch.object(confirm_module, "run_round") as run_round:
                    status, _, err = self.confirm(path)
                self.assertEqual(status, 1, err)
                self.assertIn(f"{written}: exists and is not a confirmation file", err)
                self.assertIn(fragment, err)
                run_round.assert_not_called()
                self.assertEqual(written.read_bytes(), content)
        self.assertEqual(self.runs_logged(), runs)
        written.write_bytes(good)
        status, out, err = self.confirm(path)
        self.assertEqual(status, 0, err)
        self.assertIn("unchanged (already written)", out)

    def test_known_bad_a_timeout_that_is_not_positive_is_refused_before_anything(self):
        """R14: --timeout-s 0, -5 or nan is the run command's own usage mistake (exit 2), refused
        before the spec is read, so no set is stored and nothing run; --timeout-s 60 runs."""
        path = self.benchmark()
        before = (self.runs_logged(), self.designs())
        for value in ("0", "-5", "nan"):
            with self.subTest(value=value):
                status, _, err = self.confirm(path, "0,7", "--timeout-s", value)
                self.assertEqual(status, 2, err)
                self.assertIn("--timeout-s: must be positive", err)
        self.assertEqual((self.runs_logged(), self.designs()), before)
        self.assertEqual(self.confirmations(), [])
        status, out, err = self.confirm(path, "0,7", "--timeout-s", "60")
        self.assertEqual(status, 0, err + out)
        self.assertEqual(len(self.confirmations()), 1)

    def test_a_benchmark_without_on_face_and_domain_gives_the_same_best(self):
        """``confirm`` reads the best point of a file that lacks ``best.on_face`` and
        ``settings.search.domain`` as it does of one that has them."""
        path = self.benchmark()
        document = json.loads(path.read_text())
        self.assertIn("on_face", document["best"])
        del document["best"]["on_face"]
        del document["settings"]["search"]["domain"]
        best = confirm_module.read_benchmark_best(path, self.spec)
        path.write_text(json.dumps(document, indent=2) + "\n")
        same = confirm_module.read_benchmark_best(path, self.spec)
        self.assertEqual((same.key, same.unit, same.physical), (best.key, best.unit, best.physical))


COMMAND_MODULES = {"benchmark", "check", "confirm", "searches"}


def command_modules_imported(source: str) -> set[str]:
    """The names among :data:`COMMAND_MODULES` that ``source`` imports from ``mimic_bench``."""
    found = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ImportFrom) and node.module:
            parts = node.module.split(".")
            if parts[0] == "mimic_bench":
                found.update(parts[1:2] or [alias.name for alias in node.names])
        elif isinstance(node, ast.Import):
            for alias in node.names:
                parts = alias.name.split(".")
                if parts[0] == "mimic_bench":
                    found.update(parts[1:2])
    return found & COMMAND_MODULES


class TestDesignMappingsOfBenchmarks(ConfirmCase):
    """A benchmark written under design mapping 1 reruns and confirms under mapping 2: its sets
    are rebuilt under the mapping each records, and its best point under its own set's."""

    def legacy_benchmark(self) -> Path:
        """A benchmark written under mapping 1 (every set it stored records mapping 1)."""
        with mock.patch.object(design_module, "MAPPING_VERSION", 1):
            return self.benchmark()

    def planned_key(self, design) -> str:
        with StoreLock(self.store):
            inputs = prepare_inputs(self.spec, self.store / INPUTS_HASH_CACHE)
            [planned] = plan_runs(
                self.spec, inputs.template, design, inputs.executable_sha256, inputs.inputs_sha256
            )
        return planned.key

    def test_known_good_a_rerun_against_mapping_1_sets_runs_nothing(self):
        """The rerun rebuilds each stored set under mapping 1: no set is refused, nothing runs and
        benchmark.json is unchanged. Known-bad control: the sets rebuilt under mapping 2 instead
        are refused as different sets already stored, naming both mappings."""
        path = self.legacy_benchmark()
        before = (path.read_bytes(), self.runs_logged(), self.designs())
        status, out, err = self.main(*self.SMALL)
        self.assertEqual(status, 0, err + out)
        self.assertEqual((path.read_bytes(), self.runs_logged(), self.designs()), before)
        with mock.patch.object(searches_module, "recorded_mapping", return_value=None):
            status, out, err = self.main(*self.SMALL)
        self.assertNotEqual(status, 0)
        self.assertIn("design mapping 1", err + out)
        self.assertIn("design mapping 2", err + out)
        self.assertEqual((self.runs_logged(), self.designs()), before[1:])

    def test_known_good_confirm_of_a_mapping_1_best_plans_its_key(self):
        """The best point of a mapping-1 benchmark, rebuilt by ``confirm_design`` under its set's
        recorded mapping 1, plans the best run's key, and ``confirm`` runs it on the declared box.
        Known-bad control: the same point built under mapping 2 plans another key."""
        path = self.legacy_benchmark()
        best = confirm_module.read_benchmark_best(path, self.spec)
        self.assertEqual(recorded_mapping(self.store, best.set_name), 1)
        design = confirm_module.confirm_design(self.spec, best, "cf-x")
        self.assertEqual(design.mapping, 1)
        self.assertEqual(self.planned_key(design), best.key)
        point = [*best.unit, *searches_module.drawn_substeps(self.spec, best.substeps, 2)]
        other = design_module.proposed_design(self.spec, "cf-x", [point], 0, 2)
        self.assertNotEqual(self.planned_key(other), best.key)
        status, out, err = self.confirm(path)
        self.assertEqual(status, 0, err + out)
        [written] = self.confirmations()
        self.assertEqual(json.loads(written.read_text())["runs"]["spec_box"]["key"], best.key)

    def test_confirm_without_the_best_sets_design_files_resolves_its_mapping(self):
        """With the best set's design files removed, ``confirm_design`` takes the mapping whose
        row reproduces the recorded physical values: a mapping-1 benchmark's best plans its key.
        Known-bad control: a recorded value neither mapping reproduces is refused, naming it."""
        path = self.legacy_benchmark()
        best = confirm_module.read_benchmark_best(path, self.spec)
        for suffix in (".csv", ".json"):
            (self.store / "designs" / f"{best.set_name}{suffix}").unlink()
        self.assertIsNone(recorded_mapping(self.store, best.set_name))
        design = confirm_module.confirm_design(self.spec, best, "cf-x")
        self.assertEqual(design.mapping, 1)
        self.assertEqual(self.planned_key(design), best.key)
        name = self.spec.parameters.searched[0].name
        # A one-ulp neighbour of the recorded value that is also not mapping 2's value for the
        # point (one ulp from the recorded one here, but which side depends on the platform's
        # libm), so that neither mapping reproduces it.
        point = [*best.unit, *searches_module.drawn_substeps(self.spec, best.substeps, 2)]
        [row] = design_module.proposed_design(
            self.spec, "cf-x", [point], confirm_module.CONFIRM_INERT_SEED, 2
        ).rows
        both = {best.physical[0], float(row.value(name))}
        [value, *_] = [
            v
            for v in (math.nextafter(best.physical[0], d) for d in (math.inf, -math.inf))
            if v not in both
        ]
        self.assertNotIn(value, both)
        moved = dataclasses.replace(best, physical=(value, *best.physical[1:]))
        with self.assertRaises(BenchmarkError) as caught:
            confirm_module.confirm_design(self.spec, moved, "cf-x")
        self.assertIn(name, str(caught.exception))
        self.assertIn(repr(value), str(caught.exception))

    def test_a_tie_between_mappings_takes_the_stored_confirmation_sets(self):
        """When both mappings reproduce the best point (here every value maps the same under both,
        as a spec of linear parameters would) and the best set's design files are gone, a rerun of
        ``confirm`` takes the mapping of the confirmation set it stored before (2), so it runs and
        writes nothing. Known-bad control: preferring mapping 1 builds another set under that
        name, which the store refuses, naming both mappings."""
        same = design_module._from_unit
        self.enterContext(
            mock.patch.object(
                design_module, "_value_of", lambda unit, bounds, scale, _: same(unit, bounds, scale)
            )
        )
        path = self.benchmark()
        status, out, err = self.confirm(path)
        self.assertEqual(status, 0, err + out)
        best = confirm_module.read_benchmark_best(path, self.spec)
        [written] = self.confirmations()
        set_name = json.loads(written.read_text())["set"]
        self.assertEqual(recorded_mapping(self.store, set_name), 2)
        for suffix in (".csv", ".json"):
            (self.store / "designs" / f"{best.set_name}{suffix}").unlink()
        box_spec = with_box(self.spec, 0, 7)
        self.assertEqual(confirm_module.confirm_design(box_spec, best, set_name).mapping, 2)
        before = (self.runs_logged(), self.designs(), written.read_bytes())
        status, out, err = self.confirm(path)
        self.assertEqual(status, 0, err + out)
        self.assertEqual((self.runs_logged(), self.designs(), written.read_bytes()), before)
        with mock.patch.object(confirm_module, "recorded_mapping", return_value=None):
            status, out, err = self.confirm(path)
        self.assertEqual(status, 1, err + out)
        self.assertIn("design mapping 1", err)
        self.assertIn("design mapping 2", err)

    def test_known_bad_a_best_set_that_is_no_set_name_is_refused(self):
        """``best.set`` must be a design set's name: a number, a path and null are each refused,
        naming ``best.set``."""
        path = self.benchmark()
        document = json.loads(path.read_text())
        for value in (5, "../designs/x", None):
            with self.subTest(value=value):
                path.write_text(
                    json.dumps({**document, "best": {**document["best"], "set": value}})
                )
                with self.assertRaises(BenchmarkError) as caught:
                    confirm_module.read_benchmark_best(path, self.spec)
                self.assertIn("best.set", str(caught.exception))


class TestImportBoundary(unittest.TestCase):
    """``rescore`` and ``report`` read the score and the benchmark file without importing a
    command module or the searches, so the commands can import them without a cycle."""

    def test_known_good_rescore_and_report_import_no_command_module(self):
        package = Path(__file__).resolve().parents[1] / "mimic_bench"
        for name in ("rescore", "report"):
            with self.subTest(module=name):
                source = (package / f"{name}.py").read_text(encoding="utf-8")
                self.assertEqual(command_modules_imported(source), set())

    def test_known_bad_each_way_of_importing_a_command_module_is_flagged(self):
        for source in (
            "import mimic_bench.benchmark",
            "from mimic_bench.confirm import compare_runs",
            "from mimic_bench import check",
            "from mimic_bench.searches import run_searches",
        ):
            with self.subTest(source=source):
                self.assertEqual(len(command_modules_imported(source)), 1)


if __name__ == "__main__":
    unittest.main()
