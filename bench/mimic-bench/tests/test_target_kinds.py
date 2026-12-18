"""The target kinds' observed values: the ``analytic`` kind, and the ``table`` kind's output scales.

The ``analytic`` control is the shipped extension kind ``selection_fraction``
(``specs/extensions/selection_fraction.py``) compared with the target function
``constant_fraction``, which the test file ``tests/extensions/constant_fraction.py`` registers;
nothing under ``mimic_bench/`` names either. Its observed values are worked out here, as are
those of a binned statistic whose analytic target reads its model-space centres and of a
snapshot statistic whose function reads its redshifts. The known-bad controls: an analytic target
with a table error model is refused through the capability check, an unregistered function is
refused, and a function giving the wrong number of values is refused as a broken component.

The ``table`` kind's mapping to the output space is shown on fixture tables: a linear value goes to
log10 (a non-positive one to NaN, counted and reported), a log10 value stays, and a log10 value
with a linear output space is refused.

The ``table`` kind's optional ``observed_rows`` is shown giving a snapshot matched to three rows
three points, each equal to a target matching it to that row alone (worked by hand), and a target
kind without it (``rowless``, the table kind's ``observed`` only) giving that column no value,
which a check definition keeps and reports.

This module also holds the fixture the error-model and fit-definition tests share:
:class:`TargetCase`, the fixture repository of ``test_reduction`` with both ``selection_fraction``
files, ``constant_fraction``'s and the further tables :data:`EXTRA_TABLES`.
"""

import math
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from common import REPO_ROOT, assert_approx, tmp_path  # noqa: E402
from fixtures import (  # noqa: E402
    ASSUMED,
    COLUMNS_FILE,
    FRACTION_FILE,
    ROWLESS_TARGET_SOURCE,
    TABLE_SUM,
    TargetCase,
    analytic_spec_raw,
    analytic_target,
    check_raw,
    check_statistic,
    fit_raw,
    fit_statistic,
    fixture_spec_raw,
    fraction_statistic,
    model_run_spec_raw,
    none_conversion,
    rows_spec_raw,
)
from mimic_bench.calibration_spec import CalibrationSpecError, load_calibration_spec  # noqa: E402
from mimic_bench.component_contracts import (  # noqa: E402
    OBSERVED_ROWS,
    CoordinateContext,
    ErrorModelUse,
    ObservedRows,
    target_columns,
)
from mimic_bench.error_models import AssumedModel  # noqa: E402
from mimic_bench.extensions import ExtensionError  # noqa: E402
from mimic_bench.fit_definition import (  # noqa: E402
    call_observed,
    load_check_definition,
    load_fit_definition,
)
from mimic_bench.reduction import reducer_set_definition  # noqa: E402


class TestAnalyticTarget(TargetCase):
    """The ``analytic`` kind with the outside kind and functions registered outside the core."""

    def test_known_good_constant_fraction_observed(self):
        """constant_fraction(value=0.25) at snapshots 4 and 3: 0.25 and 0.25, each with the
        assumed sigma 0.05, its label carried into the provenance."""
        fit = self.fit(
            analytic_spec_raw(),
            fit_raw(fit_statistic("frac", ASSUMED, {"snapshots": [4, 3]})),
        )
        observed = fit.observed("frac")
        self.assertEqual([entry.column.label for entry in observed], ["snap004", "snap003"])
        self.assertEqual([entry.value for entry in observed], [0.25, 0.25])
        self.assertEqual([entry.sigma for entry in observed], [0.05, 0.05])
        provenance = observed[0].provenance
        self.assertEqual(provenance["target_kind"], "analytic")
        self.assertEqual(provenance["function"], "constant_fraction")
        self.assertEqual(provenance["params"], {"value": 0.25})
        self.assertEqual(provenance["label"], "a constant fraction")
        self.assertEqual(provenance["note"], "the control's own constant")
        self.assertEqual(
            provenance["error_model"],
            {
                "name": "assumed",
                "assumed": True,
                "sigma": 0.05,
                "label": "a declared tolerance of 0.05",
            },
        )

    def test_known_good_centres_and_redshifts_reach_the_function(self):
        """A binned statistic receives its model-space centres and a snapshot statistic its
        redshifts. A mass function with edges [9.0, 9.5, 10.0] (declared in model coordinates)
        and intercept 2 - 0.5 x centre gives 2 - 4.625 = -2.625 and 2 - 4.875 = -2.875; the
        snapshot function echoes the redshifts of snapshots 4 and 3, 0.0 and 0.25."""
        source = (
            "import numpy as np\n"
            "def straight(centres, snapshots, redshifts, slope, intercept):\n"
            "    return intercept + slope * np.asarray(centres)\n"
            "def echo(centres, snapshots, redshifts):\n"
            "    assert centres is None and tuple(snapshots) == (4, 3)\n"
            "    return list(redshifts)\n"
            "def register(registry):\n"
            "    registry.register_target_function('straight', straight)\n"
            "    registry.register_target_function('echo', echo)\n"
        )
        relative = self.write_extension("ext/functions.py", source)
        raw = analytic_spec_raw(function="echo", params={})
        raw["extensions"].append(relative)
        raw["statistics"].append(
            {
                "name": "mf_analytic",
                "kind": "mass_function",
                "property": "MassField",
                "snapshots": [4],
                "bins": {"edges": [9.0, 9.5, 10.0]},
                "target": analytic_target(
                    function="straight", params={"slope": -0.5, "intercept": 2.0}
                ),
            }
        )
        fit = self.fit(
            raw,
            fit_raw(
                fit_statistic("frac", ASSUMED, {"snapshots": [4, 3]}),
                fit_statistic("mf_analytic", ASSUMED, {"columns": ["[9, 9.5)", "[9.5, 10)"]}),
            ),
        )
        assert_approx([e.value for e in fit.observed("frac")], [0.0, 0.25])
        assert_approx([e.value for e in fit.observed("mf_analytic")], [-2.625, -2.875])

    def test_model_coordinate_is_the_identity(self):
        """An analytic target's edges are model coordinates: the reducer-set definition carries
        them as declared, unconverted at h = 0.73."""
        raw = analytic_spec_raw()
        raw["statistics"].append(
            {
                "name": "mf_analytic",
                "kind": "mass_function",
                "property": "MassField",
                "snapshots": [4],
                "bins": {"edges": [9.0, 9.5, 10.0]},
                "target": analytic_target(),
            }
        )
        spec = self.load(raw)
        statistic = spec.statistics[-1]
        kind = spec.registry.target_kind("analytic")
        self.assertEqual(
            kind.model_coordinate(statistic.target, (9.0, 9.5, 10.0), CoordinateContext(0.73)),
            (9.0, 9.5, 10.0),
        )
        self.assertEqual(kind.provides(statistic.target), frozenset())
        entry = next(
            e for e in reducer_set_definition(spec)["statistics"] if e["name"] == "mf_analytic"
        )
        self.assertEqual(entry["edges"], [9.0, 9.5, 10.0])

    def test_known_bad_a_table_error_model_is_refused_by_capability(self):
        """table_linear requires table_rows, which an analytic target does not provide."""
        self.assert_fit_refused(
            analytic_spec_raw(),
            fit_raw(
                fit_statistic(
                    "frac", {"kind": "table_linear", "column": "frac"}, {"snapshots": [4]}
                )
            ),
            "statistics[0].error_model.kind",
        )

    def test_known_bad_an_unregistered_function_is_refused(self):
        """A function no listed file registers, and constant_fraction when the spec does not list
        its file, are each refused at the target's function key."""
        spec = analytic_spec_raw(function="no_such_function")
        path = self.write(spec, "spec.yaml")
        with self.assertRaises(CalibrationSpecError) as caught:
            load_calibration_spec(path, self.root)
        message = str(caught.exception)
        self.assertTrue(message.startswith(f"{path}: statistics[5].target.function: "), message)
        self.assertIn("'no_such_function'", message)
        spec = analytic_spec_raw()
        spec["extensions"] = [FRACTION_FILE]
        with self.assertRaises(CalibrationSpecError) as caught:
            load_calibration_spec(self.write(spec, "spec.yaml"), self.root)
        self.assertIn("statistics[5].target.function", str(caught.exception))
        self.assertIn("'constant_fraction'", str(caught.exception))

    def test_known_bad_parameters_and_keys_are_refused(self):
        """A parameter named like a fixed argument, a non-scalar parameter, a missing label and a
        multi-line note are each refused, naming the key."""
        cases = [
            (dict(params={"centres": 1}), "statistics[5].target.params.centres"),
            (dict(params={"value": [1]}), "statistics[5].target.params.value"),
            (dict(params={"value": math.inf}), "statistics[5].target.params.value"),
            (dict(label=None), "statistics[5].target.label"),
            (dict(note="two\nlines"), "statistics[5].target.note"),
        ]
        for changes, key in cases:
            with self.subTest(key=key):
                path = self.write(analytic_spec_raw(**changes), "spec.yaml")
                with self.assertRaises(CalibrationSpecError) as caught:
                    load_calibration_spec(path, self.root)
                self.assertIn(key, str(caught.exception))
        raw = analytic_spec_raw()
        del raw["statistics"][5]["target"]["note"]
        path = self.write(raw, "spec.yaml")
        with self.assertRaises(CalibrationSpecError) as caught:
            load_calibration_spec(path, self.root)
        self.assertIn("statistics[5].target.note", str(caught.exception))

    def test_known_bad_a_function_giving_the_wrong_count_is_a_broken_component(self):
        """A function giving one value for two columns is refused as a broken component."""
        source = (
            "def short(centres, snapshots, redshifts):\n"
            "    return [0.5]\n"
            "def register(registry):\n"
            "    registry.register_target_function('short', short)\n"
        )
        raw = analytic_spec_raw(function="short", params={})
        raw["extensions"].append(self.write_extension("ext/short.py", source))
        spec = self.load(raw)
        path = self.write(fit_raw(fit_statistic("frac", ASSUMED, {"snapshots": [4]})), "fit.yaml")
        with self.assertRaises(ExtensionError) as caught:
            load_fit_definition(path, spec)
        message = str(caught.exception)
        self.assertTrue(message.startswith(f"{path}: statistics[0]: target kind 'analytic'"))
        self.assertIn("'short'", message)

    def test_no_core_module_names_the_outside_components(self):
        """The control's names appear in no file under mimic_bench/."""
        package = REPO_ROOT / "bench" / "mimic-bench" / "mimic_bench"
        for path in sorted(package.rglob("*.py")):
            text = path.read_text()
            for name in ("selection_fraction", "constant_fraction"):
                self.assertNotIn(name, text, f"{path.name} names {name}")


class TestModelRunTarget(TargetCase):
    """The ``model_run`` kind's parsing, and how the loader calls a kind's ``observed``; its
    values, identity and scores are tested against a store in test_fit_definition."""

    def test_known_good_a_spec_loads_without_a_store(self):
        """Parsing reads no store: neither the spec's own nor a ``store`` that does not exist."""
        for changes in ({}, {"store": str(tmp_path(self) / "absent")}):
            with self.subTest(changes=changes):
                target = self.load(model_run_spec_raw(**changes)).statistics[5].target
                self.assertEqual(target.run, "ab" * 32)
                self.assertEqual(target.store, Path(changes["store"]) if changes else None)
                self.assertEqual(
                    (target.table_columns, target.files, target.components), ({}, (), ())
                )

    def test_known_bad_malformed_blocks_name_their_key(self):
        """An unknown or missing key, a run that is not 64 lowercase hex characters and a relative
        store are refused at spec load, naming the key."""
        cases = (
            (dict(extra=1), "statistics[5].target.extra"),
            (dict(run="ab" * 31), "statistics[5].target.run"),
            (dict(run="AB" * 32), "statistics[5].target.run"),
            (dict(run=7), "statistics[5].target.run"),
            (dict(store="relative/store"), "statistics[5].target.store"),
        )
        for changes, key in cases:
            with self.subTest(changes=changes):
                with self.assertRaises(CalibrationSpecError) as caught:
                    self.load(model_run_spec_raw(**changes))
                self.assertIn(key, str(caught.exception))
        raw = model_run_spec_raw()
        del raw["statistics"][5]["target"]["run"]
        with self.assertRaises(CalibrationSpecError) as caught:
            self.load(raw)
        self.assertIn("statistics[5].target.run", str(caught.exception))

    def test_a_kind_is_given_the_spec_only_when_it_asks_for_it(self):
        """``needs_spec`` is found by attribute: a kind with it true is called with ``spec=``, any
        other is called as before, and a fit that does not use model_run reads no store."""
        calls = []

        def observed(*arguments, **keywords):
            calls.append(keywords)

        kinds = {
            "asks": SimpleNamespace(needs_spec=True, observed=observed),
            "plain": SimpleNamespace(observed=observed),
            "declines": SimpleNamespace(needs_spec=False, observed=observed),
        }
        registry = SimpleNamespace(target_kind=kinds.__getitem__)
        spec = SimpleNamespace(registry=registry)
        for name in kinds:
            call_observed(spec, SimpleNamespace(target_kind=name, target=None), (), None)
        self.assertEqual(calls, [{"spec": spec}, {}, {}])
        with mock.patch("mimic_bench.training.run_columns") as read:
            fit = self.fit(
                analytic_spec_raw(), fit_raw(fit_statistic("frac", ASSUMED, {"snapshots": [4, 3]}))
            )
        self.assertFalse(fit.spec.store.exists())
        read.assert_not_called()


class TestErrorColumnConversions(TargetCase):
    """An error column (``err``, ``err_low``, ``err_high`` or a ``columns`` entry) holds a
    difference of values, which a log function's shift does not convert."""

    LOG_ERR = {"function": "convert_log_density", "h_power": 3, "table_h": 1}
    """A log function on the fixture mass function's ``sigma_phi``."""

    def assert_refused(self, raw: dict, key: str, function: str, column: str) -> None:
        path = self.write(raw, "spec.yaml")
        with self.assertRaises(CalibrationSpecError) as caught:
            load_calibration_spec(path, self.root)
        message = str(caught.exception)
        self.assertTrue(message.startswith(f"{path}: {key}: {function}"), message)
        self.assertIn(repr(column), message)

    def test_known_good_a_linear_or_no_conversion_on_an_error_column_is_accepted(self):
        """The fixture's err takes convert_density (linear), and rows_spec_raw's further columns
        take none; both load."""
        raw = fixture_spec_raw()
        self.assertEqual(
            raw["statistics"][0]["target"]["conversion"]["err"]["function"], "convert_density"
        )
        spec = self.load(raw)
        conversions = {c.role: c.function for c in spec.statistics[0].target.conversions}
        self.assertEqual(conversions["err"], "convert_density")
        spec = self.load(rows_spec_raw())
        functions = {c.column: c.function for c in spec.statistics[3].target.conversions}
        self.assertEqual((functions["err_a"], functions["err_b"]), ("none", "none"))

    def test_known_bad_a_log_function_on_an_error_role_is_refused(self):
        """convert_log_density and convert_log_mass on err are each refused, naming the key."""
        for function in ("convert_log_density", "convert_log_mass"):
            with self.subTest(function=function):
                raw = fixture_spec_raw()
                raw["statistics"][0]["target"]["conversion"]["err"] = {
                    **self.LOG_ERR,
                    "function": function,
                }
                self.assert_refused(
                    raw, "statistics[0].target.conversion.err.function", function, "sigma_phi"
                )

    def test_known_bad_a_log_function_on_err_low_and_err_high_is_refused(self):
        """err_low and err_high (sigma_phi twice) with a log function on err_low: refused."""
        raw = fixture_spec_raw()
        target = raw["statistics"][0]["target"]
        error = target.pop("err")
        conversion = target["conversion"]
        linear = conversion.pop("err")
        target.update(err_low=error, err_high=error)
        conversion.update(err_low=dict(self.LOG_ERR), err_high=dict(linear))
        self.assert_refused(
            raw,
            "statistics[0].target.conversion.err_low.function",
            "convert_log_density",
            "sigma_phi",
        )
        conversion.update(err_low=dict(linear))
        self.load(raw)  # known-good: both linear

    def test_known_bad_a_log_function_on_a_further_column_is_refused(self):
        """A ``columns`` entry is an error column an error model reads: refused too."""
        raw = rows_spec_raw()
        raw["statistics"][3]["target"]["columns"]["err_a"] = {
            "function": "convert_log_mass",
            "h_power": 0,
            "table_h": 1,
        }
        self.assert_refused(
            raw, "statistics[3].target.columns.err_a.function", "convert_log_mass", "err_a"
        )

    def test_known_bad_the_refusal_exits_1_through_the_cli(self):
        """``run`` on a spec with a log function on err prints the refusal and exits 1."""
        import contextlib
        import io
        from unittest import mock

        import mimic_bench.cli as cli

        raw = fixture_spec_raw()
        raw["statistics"][0]["target"]["conversion"]["err"] = dict(self.LOG_ERR)
        path = self.write(raw, "spec.yaml")
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(cli, "REPO_ROOT", self.root):
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                status = cli.main(["run", "--spec", str(path), "--set", "design"])
        self.assertEqual(status, 1, out.getvalue() + err.getvalue())
        self.assertRegex(
            err.getvalue(),
            r"^error: .*statistics\[0\]\.target\.conversion\.err\.function: convert_log_density",
        )
        self.assertNotIn("Traceback", err.getvalue())


class TestTableOutputSpace(TargetCase):
    """The ``table`` kind's values in the statistic's output space."""

    def mf_on(self, table: str, y: str, y_scale: str, err: str | None = None) -> dict:
        """The fixture spec with its mf statistic compared with ``table`` (``none`` conversions,
        h powers not stated)."""
        raw = fixture_spec_raw()
        target = {
            "table": table,
            "x": "log10_mass",
            "y": y,
            "comparison_window": [0.0, 0.2],
            "conversion": {"x": none_conversion(), "y": none_conversion(scale=y_scale)},
        }
        if err is not None:
            target["err"] = err
            target["conversion"]["err"] = none_conversion(scale="linear")
        raw["statistics"][0]["target"] = target
        return raw

    def test_known_good_linear_to_log10_counts_a_non_positive_value(self):
        """phi 0.02, 0.0, 0.005 to log10: -1.69897, NaN (counted and reported), -2.30103."""
        spec = self.load(self.mf_on("fixmfz", "phi", "linear"))
        fit = load_fit_definition(
            self.write(
                fit_raw(
                    fit_statistic(
                        "mf", {**ASSUMED, "sigma": 0.1}, {"columns": ["[9, 9.1)", "[9.2, 9.3)"]}
                    )
                ),
                "fit.yaml",
            ),
            spec,
        )
        statistic = fit.statistic("mf")
        assert_approx([e.value for e in statistic.observed], [math.log10(0.02), math.log10(0.005)])
        self.assertEqual(
            statistic.notes, ("1 non-positive linear value(s) gave NaN in the log10 output space",)
        )
        self.assertEqual([e.provenance["rows"] for e in statistic.observed], [[0], [2]])

    def test_known_bad_the_non_positive_column_cannot_be_masked(self):
        """The bin whose phi is 0 has no log10 value, so masking it is refused, naming it."""
        self.assert_fit_refused(
            self.mf_on("fixmfz", "phi", "linear"),
            fit_raw(fit_statistic("mf", ASSUMED, {"centres": [9.15]})),
            "statistics[0].mask",
        )

    def test_known_good_a_log10_value_stays(self):
        """log10_phi -2.0, -2.2, -2.5 into a log10 output space unchanged."""
        fit = self.fit(
            self.mf_on("fixlog", "log10_phi", "log10"),
            fit_raw(fit_statistic("mf", ASSUMED, {"centres": [9.05, 9.15, 9.25]})),
        )
        self.assertEqual([e.value for e in fit.observed("mf")], [-2.0, -2.2, -2.5])

    def test_known_bad_a_log10_value_with_a_linear_output_space_is_refused(self):
        """selection_fraction's output space is linear; a log10 table value is refused, not
        mapped."""
        raw = fixture_spec_raw()
        raw["extensions"] = [FRACTION_FILE, COLUMNS_FILE]
        raw["statistics"].append(
            fraction_statistic(
                target={
                    "table": "fixfrac",
                    "y": "log_frac",
                    "comparison_window": [0.0, 0.3],
                    "matches": [{"snapshot": 4, "rows": [0]}, {"snapshot": 3, "rows": [1]}],
                    "conversion": {"y": none_conversion(scale="log10")},
                }
            )
        )
        self.assert_fit_refused(
            raw,
            fit_raw(fit_statistic("frac", ASSUMED, {"snapshots": [4]})),
            "statistics[0]: target kind 'table'",
        )

    def test_known_good_unevenly_spaced_centres_each_find_their_row(self):
        """fixmulti's z_low = 1.0 sample has centres 10.0, 10.098, 10.197 (gaps 0.098 and 0.099),
        so the declared edges [9.951, 10.049, 10.1475, 10.2465] are their midpoints and mirrored
        ends, and the bin centres (10.0, 10.09825, 10.19700) are not all table centres: the middle
        bin's centre is 0.00025 from its row's 10.098. Each bin's row is the one whose coordinate
        falls in its [lo, hi): rows 2, 1, 0 (the table lists descending mass), log10_phi -2.6,
        -2.8, -3.0. (Matching a row by coordinate == bin centre gave NaN for the middle bin.)"""
        fit = self.fit(
            fixture_spec_raw(),
            fit_raw(
                fit_statistic(
                    "multi",
                    ASSUMED,
                    {"columns": ["[9.951, 10.049)", "[10.049, 10.1475)", "[10.1475, 10.2465)"]},
                )
            ),
        )
        observed = fit.observed("multi")
        self.assertEqual([e.value for e in observed], [-2.6, -2.8, -3.0])
        self.assertEqual([e.provenance["rows"] for e in observed], [[2], [1], [0]])

    def test_known_good_a_table_of_objects_gives_each_bins_median(self):
        """fixobjects, min_count 3: bin [9, 10) holds y 6.4, 7.0, 6.0, 6.2, median (6.2 + 6.4) /
        2 = 6.3 from rows 0-3; bin [10, 11] holds two objects, so no value, with a note."""
        raw = fixture_spec_raw()
        median = raw["statistics"][2]
        median["min_count"] = 3
        median["target"]["table"] = "fixobjects"
        spec = self.load(raw)
        statistic = spec.statistics[2]
        kind = spec.registry.target_kind("table")
        self.assertEqual(kind.provides(statistic.target), frozenset({"table_objects"}))
        self.assertEqual(kind.provides(spec.statistics[0].target), frozenset({"table_rows"}))
        fit = load_fit_definition(
            self.write(
                fit_raw(fit_statistic("median", ASSUMED, {"columns": ["[9, 10)"]})), "fit.yaml"
            ),
            spec,
        )
        (entry,) = fit.observed("median")
        assert_approx(entry.value, 6.3)
        self.assertEqual(entry.provenance["rows"], [0, 1, 2, 3])
        self.assertEqual(entry.provenance["min_count"], 3)
        message = self.assert_fit_refused(
            raw,
            fit_raw(fit_statistic("median", ASSUMED, {"columns": ["[10, 11)"]})),
            "statistics[0].mask",
        )
        self.assertIn("min_count", message)


class TestObservedRows(TargetCase):
    """The ``table`` kind's optional ``observed_rows``: one point per matched row, each as a column
    matched to that row alone, the rows never combined; a kind without it serves a check only
    through ``observed``."""

    def single_row(self, row: int):
        """Snapshot 3's observed value and sigma when the target matches it to ``row`` alone
        (through a fit definition, the statistic not held back)."""
        fit = self.fit(
            rows_spec_raw(rows=(row,), held_back=False),
            fit_raw(fit_statistic("dens", TABLE_SUM, {"snapshots": [3]})),
        )
        (entry,) = fit.observed("dens")
        return entry

    def test_known_good_three_rows_are_three_single_row_targets(self):
        """Snapshot 3 (z = 0.25) matched to rows 1, 2, 3 of fixdens_rows gives three points, by
        hand: log10_rho -1.8, -1.7, -1.6 with err_a + err_b = 0.00 + 0.05 = 0.05, 0.02 + 0.04 =
        0.06 and 0.03 + 0.06 = 0.09; each equal to the value and sigma of a target matching
        snapshot 3 to that row alone, its provenance naming the row. Snapshots 4 and 2 (one row
        each) give one point each, equal to ``observed``'s column. ``observed`` gives snapshot 3
        no value (several rows), so the points are not a combination of the rows."""
        spec = self.load(rows_spec_raw())
        statistic = spec.statistics[3]
        kind = spec.registry.target_kind(statistic.target_kind)
        self.assertTrue(callable(getattr(kind, OBSERVED_ROWS, None)))
        check = load_check_definition(
            self.write(check_raw(check_statistic("dens", TABLE_SUM, {"snapshots": [3]})), "c.yaml"),
            spec,
        )
        use = check.statistic("dens").error_model
        columns = target_columns(statistic)
        answer = kind.observed_rows(statistic.target, columns, use)
        self.assertIsInstance(answer, ObservedRows)
        self.assertEqual([len(points) for points in answer.columns], [1, 3, 1])
        points = answer.columns[1]
        self.assertEqual([p.value for p in points], [-1.8, -1.7, -1.6])
        assert_approx([p.sigma for p in points], [0.05, 0.06, 0.09])
        self.assertEqual([p.provenance["rows"] for p in points], [[1], [2], [3]])
        self.assertTrue(all(p.column == columns[1] for p in points))
        for point, row in zip(points, (1, 2, 3), strict=True):
            single = self.single_row(row)
            self.assertEqual((point.value, point.sigma), (single.value, single.sigma))
            self.assertEqual(point.provenance["rows"], single.provenance["rows"])
        whole = kind.observed(statistic.target, columns, use)
        for index in (0, 2):
            self.assertEqual(answer.columns[index], (whole.columns[index],))
        self.assertTrue(math.isnan(whole.columns[1].value))
        self.assertIn("matched to 3 table rows", whole.columns[1].note)
        # Known-bad: the rows' mean (-1.7) is never a point of its own.
        self.assertEqual(sum(1 for p in points if p.value == -1.7), 1)

    def test_a_table_of_objects_gives_one_point_per_bin(self):
        """fixobjects (min_count 3): bin [9, 10) is one point, the median 6.3 ``observed`` gives."""
        raw = fixture_spec_raw()
        median = raw["statistics"][2]
        median["min_count"] = 3
        median["target"]["table"] = "fixobjects"
        median["held_back"] = True
        check = self.check(
            raw, check_raw(check_statistic("median", ASSUMED, {"columns": ["[9, 10)"]}))
        )
        (point,) = check.statistic("median").points
        assert_approx(point.value, 6.3)
        self.assertEqual(point.provenance["rows"], [0, 1, 2, 3])

    def test_known_bad_a_kind_without_the_capability_gives_nan_for_a_multi_row_column(self):
        """The ``rowless`` kind (the table kind's ``observed`` only): snapshot 3, matched to three
        rows, has no observed value; the check definition keeps it as a column without a value,
        with ``observed``'s note, and its points are snapshots 4 and 2 only."""
        raw = rows_spec_raw(kind="rowless")
        raw["extensions"] = [self.write_extension("ext/rowless.py", ROWLESS_TARGET_SOURCE)]
        check = self.check(
            raw, check_raw(check_statistic("dens", TABLE_SUM, {"snapshots": [4, 3, 2]}))
        )
        statistic = check.statistic("dens")
        self.assertFalse(statistic.by_rows)
        self.assertEqual([p.column.label for p in statistic.points], ["snap004", "snap002"])
        self.assertEqual([p.value for p in statistic.points], [-1.9, -1.3])
        (missing,) = statistic.without_value
        self.assertEqual(missing.column.label, "snap003")
        self.assertTrue(math.isnan(missing.value))
        self.assertIn("matched to 3 table rows", missing.note)
        self.assertEqual(
            check.identity_document["without_value"]["dens"],
            [{"label": "snap003", "note": missing.note}],
        )


class TestShippedTargets(unittest.TestCase):
    """The table target's values on the shipped spec, every statistic, with an assumed error."""

    def test_every_one_per_column_bin_finds_its_row(self):
        """smf_z1p25 (24 bins, unevenly spaced centres), smf_z2p25 (13), bhbm_z0 (4 bins, each
        holding at least min_count 10 objects) and sfrd (7 snapshots) have a finite value in every
        column. Expected NaN: smf_z0's [11.7, 11.8) and [11.8, 11.9), whose Baldry rows hold no
        galaxy (phi 0, so no log10); smf_z0_driver's [6, 6.25), [6.5, 6.75) and [11.75, 12),
        whose rows of observations/driver2022_smf.csv (log10_mass 6.125, 6.625 and 11.875) have
        empty log10_phi and err_log10_phi cells, the paper's "-" for a bin with no detections."""
        spec = load_calibration_spec(
            REPO_ROOT / "bench" / "mimic-bench" / "specs" / "sage16-calibration.yaml", REPO_ROOT
        )
        model = AssumedModel(0.1, "a test", None, {"assumed": True, "sigma": 0.1, "label": "t"})
        use = ErrorModelUse(
            "assumed", "mimic_bench.error_models", spec.registry.error_model("assumed"), model
        )
        nan = {}
        for statistic in spec.statistics:
            kind = spec.registry.target_kind(statistic.target_kind)
            observed = kind.observed(statistic.target, target_columns(statistic), use)
            nan[statistic.name] = [
                e.column.label for e in observed.columns if not math.isfinite(e.value)
            ]
        self.assertEqual(
            nan,
            {
                "smf_z0": ["[11.7, 11.8)", "[11.8, 11.9)"],
                "smf_z0_driver": ["[6, 6.25)", "[6.5, 6.75)", "[11.75, 12)"],
                "bhbm_z0": [],
                "sfrd": [],
                "smf_z1p25": [],
                "smf_z2p25": [],
            },
        )


if __name__ == "__main__":
    unittest.main()
