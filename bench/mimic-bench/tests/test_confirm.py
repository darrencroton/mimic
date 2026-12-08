"""The confirmation of a benchmark's best run (:mod:`mimic_bench.confirm`): the comparison of two
runs, its summary and hash, and the ``confirm`` command on a fake Mimic root.
"""

import contextlib
import dataclasses
import io
import json
import math
import os
import shutil
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import yaml

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import mimic_bench.cli as cli  # noqa: E402
import mimic_bench.confirm as confirm_module  # noqa: E402
import mimic_bench.design as design_module  # noqa: E402
import mimic_bench.scoring as scoring_module  # noqa: E402
import mimic_bench.searches as searches_module  # noqa: E402
from common import FAKE_MIMIC_MODE, rebuild_fake_mimic, tmp_path  # noqa: E402
from fixtures import SUBSTEPS, BenchmarkCase, mini_fit  # noqa: E402
from mimic_bench.benchmark_base import BenchmarkError  # noqa: E402
from mimic_bench.calibration_spec import with_box  # noqa: E402
from mimic_bench.component_contracts import TargetColumn, column_of  # noqa: E402
from mimic_bench.fit_definition import load_fit_definition  # noqa: E402
from mimic_bench.provenance import sha256_bytes  # noqa: E402
from mimic_bench.reduction import reducer_set_identity  # noqa: E402
from mimic_bench.scoring import score  # noqa: E402
from mimic_bench.statistics import load_mimic_helpers  # noqa: E402
from mimic_bench.store import plan_runs, read_record
from mimic_bench.store_designs import SET_NAME_PATTERN, recorded_mapping, stored_design
from mimic_bench.store_files import PlannedKeysChanged, StoreLock
from mimic_bench.store_inputs import (
    INPUTS_HASH_CACHE,
    Lineage,
    prepare_inputs,
    read_lineage,
    write_lineage,
)
from mimic_bench.training import VARIANCE_FLOOR, RunColumns, run_columns  # noqa: E402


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
        with self.assertRaisesRegex(BenchmarkError, "statistic .s."):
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
            base / "benchmark.json", "0" * 64, "a" * 64, (), (), 10, base, "set", None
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
        for arguments, named in (
            ((path, "0,8"), "files 0-8"),
            ((path, "3,1"), "files 3-1"),
            ((path, "0,3"), "--box 0,3"),
            ((copy, "0,7"), str(copy)),
            ((exact, "0,7"), str(exact)),
        ):
            status, _, err = self.confirm(*arguments)
            self.assertEqual(status, 1, err)
            self.assertIn(named, err)
        for box in ("0", "a,b", "0,-1"):
            with self.subTest(box=box):
                usage = io.StringIO()
                with contextlib.redirect_stderr(usage), self.assertRaises(SystemExit) as caught:
                    cli.main(
                        ["confirm", "--spec", str(self.spec_path), "--benchmark", str(path)]
                        + ["--fit", str(self.fit_path), "--box", box]
                    )
                self.assertEqual(caught.exception.code, 2)
                self.assertIn("--box", usage.getvalue())
        rebuild_fake_mimic(self.root)
        status, _, err = self.confirm(path)
        self.assertEqual(status, 2, err)
        self.assertIn("adopt", err)
        self.assertEqual((self.runs_logged(), self.designs()), before)
        self.assertEqual(self.confirmations(), [])

    def test_known_bad_the_fit_must_be_the_benchmarks_and_defaults_to_it(self):
        """A fit of another identity than the benchmark's is a BenchmarkError naming both
        identities, before anything is stored or run; without ``--fit`` the fit definition file the
        benchmark records scores the confirmation."""
        path = self.benchmark()
        before = (self.runs_logged(), self.designs())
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
        argv = ["confirm", "--spec", str(self.spec_path), "--benchmark", str(path), "--box", "0,7"]
        with mock.patch.object(cli, "REPO_ROOT", self.root), contextlib.redirect_stdout(
            io.StringIO()
        ):
            self.assertEqual(cli.main(argv), 0)
        [written] = self.confirmations()
        self.assertEqual(json.loads(written.read_text())["fit"]["identity"], self.fit.identity)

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
        self.assertIn("BenchmarkError", err)
        self.assertIn("other columns", err)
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
        self.assertIn(key, err)
        self.assertIn("simulation_info", err)
        self.assertIn("0" * 12, err)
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
        self.assertIn("simulation_info", err)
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
        self.assertIn(str(self.store / "runs" / key), err)
        status, _, err = self.confirm(path)
        self.assertEqual(status, 2, err)  # the run command refuses that key now
        self.assertIn("simulation_info", err)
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
        self.assertIn("inputs_sha256", err)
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
        self.assertEqual(status, 1, err)
        self.assertIn(str(written), err)
        self.assertIn("columns", err)
        self.assertEqual(written.read_bytes(), edited)

    def test_any_spelling_of_the_stores_benchmark_file_is_accepted(self):
        """The store's own benchmark.json named through a symlinked directory and (on a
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
        """An existing confirm-<h>.json that is not JSON, or is JSON but not an object, or
        an object without runs.box, exits 1 with the documented message before the set is run,
        the file untouched. The known-good: the written confirmation, accepted unchanged."""
        path = self.benchmark()
        status, _, err = self.confirm(path)
        self.assertEqual(status, 0, err)
        [written] = self.confirmations()
        good = written.read_bytes()
        runs = self.runs_logged()
        for content, fragment in (
            (b"not json\n", "not a readable confirmation file"),
            (b"[1, 2]\n", "not a JSON object"),
            (b'"text"\n', "not a JSON object"),
            (b'{"runs": []}\n', "runs.box"),
        ):
            written.write_bytes(content)
            with self.subTest(content=content):
                with mock.patch.object(confirm_module, "run_round") as run_round:
                    status, _, err = self.confirm(path)
                self.assertEqual(status, 1, err)
                self.assertIn(str(written), err)
                self.assertIn(fragment, err)
                run_round.assert_not_called()
                self.assertEqual(written.read_bytes(), content)
        self.assertEqual(self.runs_logged(), runs)
        written.write_bytes(good)
        status, out, err = self.confirm(path)
        self.assertEqual(status, 0, err)
        self.assertIn("unchanged (already written)", out)

    def test_known_bad_a_timeout_that_is_not_positive_is_refused_before_anything(self):
        """--timeout-s 0, -5 or nan is the run command's own usage mistake (exit 2), refused
        before the spec is read, so no set is stored and nothing run; --timeout-s 60 runs."""
        path = self.benchmark()
        before = (self.runs_logged(), self.designs())
        for value in ("0", "-5", "nan"):
            with self.subTest(value=value):
                status, _, err = self.confirm(path, "0,7", "--timeout-s", value)
                self.assertEqual(status, 2, err)
                self.assertIn("--timeout-s", err)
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
