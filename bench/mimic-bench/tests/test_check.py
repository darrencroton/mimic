"""The held-back check of a run (:mod:`mimic_bench.check`) and the ``check`` command.

The controls use the :func:`fixtures.rows_spec_raw` (the density ``dens`` held back, snapshot
3 matched to three rows of ``fixdens_rows``) with runs written by hand: the residuals and chi^2 per
point worked out here, every row its own point; a column without a model value; the thresholds
passed in; a target kind without ``observed_rows`` (its multi-row column counted without real
data); a check definition refused by every objective; and the ``check`` command's ``check.json``,
never replaced, and its exits.
"""

import contextlib
import io
import json
import math
import os
import sys
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import mimic_bench.check as check_module  # noqa: E402
import mimic_bench.cli as cli  # noqa: E402
import mimic_bench.scoring as scoring_module  # noqa: E402
from common import tmp_path, write_store_run  # noqa: E402
from fixtures import (  # noqa: E402
    ROWLESS_TARGET_SOURCE,
    TABLE_LINEAR,
    TABLE_SUM,
    FitCase,
    check_raw,
    check_statistic,
    fit_raw,
    fit_statistic,
    rows_spec_raw,
)
from mimic_bench.benchmark_base import (  # noqa: E402
    BENCHMARK_FORMAT_VERSION,
    CHECK_NOTE,
    BenchmarkError,
)
from mimic_bench.calibration_spec import load_calibration_spec  # noqa: E402
from mimic_bench.check import check, check_command, checks_directory  # noqa: E402
from mimic_bench.fit_definition import (  # noqa: E402
    FitDefinitionError,
    load_check_definition,
    load_fit_definition,
)
from mimic_bench.provenance import sha256_bytes  # noqa: E402
from mimic_bench.reduction import reducer_set_identity  # noqa: E402
from mimic_bench.scoring import consistency, score  # noqa: E402
from mimic_bench.searches import run_searches  # noqa: E402
from mimic_bench.statistic_columns import LOG10E  # noqa: E402
from mimic_bench.statistics import load_mimic_helpers  # noqa: E402
from mimic_bench.store_files import StoreLock
from mimic_bench.store_inputs import run_time_inputs
from mimic_bench.training import run_columns  # noqa: E402


def dens_stored(density=(10**-1.9, 10**-1.75, 10**-0.9), total=(100, 100, 100)) -> dict:
    """A run's stored density at snapshots 4, 3, 2: ``y = log10 density`` where the sum is
    positive, ``V = LOG10E^2 sum_sq / sum^2`` (sum_sq = sum, so LOG10E^2 / 100 = 0.00188612)."""
    return {"dens": {"density": list(density), "sum": list(total), "sum_sq": list(total)}}


CHECK_V = LOG10E**2 / 100
"""The fixture density's noise variance at every snapshot (sum = sum_sq = 100)."""


class CheckCase(FitCase):
    """A store of hand-made runs under :func:`fixtures.rows_spec_raw`'s spec (``dens``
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
        cases = (
            ((0, 3), "per-point limit 0"),
            ((1.5, math.nan), "sigma limit nan"),
            ((True, 3), "per-point limit True"),
            ((1.5, -1), "sigma limit -1"),
        )
        for limits, named in cases:
            with self.subTest(limits=limits):
                with self.assertRaisesRegex(BenchmarkError, named):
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
                with self.assertRaisesRegex(BenchmarkError, f"{judge.__name__}\\(\\)"):
                    judge(check_definition, run)
        with self.assertRaisesRegex(BenchmarkError, r"run_searches\(\)"):
            run_searches(self.spec, self.store, check_definition, None, None, (1,))
        raw = rows_spec_raw(held_back=False)
        spec = load_calibration_spec(self.write(raw, "spec.yaml"), self.root)
        fit = load_fit_definition(
            self.write(fit_raw(fit_statistic("dens", TABLE_SUM, {"snapshots": [4]})), "f.yaml"),
            spec,
        )
        with self.assertRaisesRegex(BenchmarkError, r"check\(\)"):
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
        self.assertIn("simulation_info", err)
        self.assertIn("0" * 12, err)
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
        self.assertIn("check, scoring_code_sha256", err)
        self.assertEqual(path.read_bytes(), altered)

    def test_paths_spelled_otherwise_are_the_same_check(self):
        """The same check run with relative paths from one working directory and with absolute
        paths from another exits 0 both times and leaves check.json byte-unchanged (the paths are
        recorded resolved). A written file whose recorded paths differ from this run's (the same
        files, identified by their SHA-256, recorded elsewhere) is the same check: unchanged, not
        rewritten. So is a rerun after a comment is added to the check file (its identity holds
        its meaning)."""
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
        self.check_path.write_text(self.check_path.read_text() + "# a comment\n")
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
                self.assertIn(str(benchmark), out)
                self.assertEqual(self.path().read_bytes(), written)

    def test_known_bad_refused_inputs_exit_1(self):
        """A run key that is not one, and one that is not stored (a refused benchmark file is
        tested with the readers, in test_report)."""
        for key in ("ABC", "2" * 64):
            with self.subTest(key=key):
                status, _, err = self.main("--run", key)
                self.assertEqual(status, 1, err)
                self.assertIn(key, err)
        self.assertFalse((self.store / "checks").exists())

    def test_known_bad_a_fit_definition_is_not_a_check(self):
        """A fit definition given as --check is refused (exit 1); the check command function also
        refuses both or neither of a run and a benchmark."""
        raw = fit_raw(fit_statistic("mf", TABLE_LINEAR, {"centres": [9.05]}))
        self.check_path = self.write(raw, "fit.yaml")
        status, _, err = self.main("--run", self.key)
        self.assertEqual(status, 1)
        self.assertIn("implausibility_cut", err)
        for keywords in ({}, {"run_key": self.key, "benchmark_file": Path("x")}):
            with self.subTest(keywords=keywords):
                with self.assertRaisesRegex(BenchmarkError, "--run.*--benchmark"):
                    check_command(self.spec_path, self.root, self.check_path, **keywords)

    def test_usage_mistakes_exit_2(self):
        for arguments in ((), ("--run", self.key, "--benchmark", "x.json")):
            with self.subTest(arguments=arguments):
                argv = ["check", "--spec", str(self.spec_path), "--check", str(self.check_path)]
                err = io.StringIO()
                with mock.patch.object(cli, "REPO_ROOT", self.root):
                    with self.assertRaises(SystemExit) as caught:
                        with contextlib.redirect_stderr(err):
                            cli.main(argv + list(arguments))
                self.assertEqual(caught.exception.code, 2)
                self.assertIn("--benchmark", err.getvalue())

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
        self.assertIn("implausibility_cut", err.getvalue())
        with self.assertRaisesRegex(FitDefinitionError, "implausibility_cut"):
            load_fit_definition(self.check_path, self.spec)
