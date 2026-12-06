"""The built-in error models: each sigma against a value worked out here, and each model's fault.

Every model is exercised through a fit definition on the fixture tables of ``test_target_kinds``
(and two more written here), so the core's compatibility check (``requires`` against the target's
``provides``, the parsed ``table_scale`` with the output scale against ``scales``) runs before each
sigma. The known-good values are worked out in each test's comment, never by the model under
test; the known-bad controls are each model's refusals. A test error model registered by a
test-local extension file serves an analytic target, so compatibility needs no core edit.
"""

import math
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from common import assert_approx  # noqa: E402
from mimic_bench.extensions import ExtensionError  # noqa: E402
from mimic_bench.fit_definition import load_fit_definition  # noqa: E402
from test_calibration_spec import MF_NOT_STATED, none_conversion, sidecar  # noqa: E402
from test_extensions import FRACTION_FILE, fraction_statistic  # noqa: E402
from test_reduction import fixture_spec_raw  # noqa: E402
from test_target_kinds import (  # noqa: E402
    COLUMNS_FILE,
    TargetCase,
    analytic_spec_raw,
    fit_raw,
    fit_statistic,
)

LN10 = math.log(10.0)
"""ln 10 = 2.302585092994046."""

MORE_TABLES = {
    # Linear phi and sigma whose ratios differ by row: 0.1, 0.3 and 0.5.
    "fixlin": (
        sidecar(MF_NOT_STATED),
        "log10_mass,phi,sigma_phi\n9.05,0.02,0.002\n9.15,0.01,0.003\n9.25,0.004,0.002\n",
    ),
    # Three objects of one y in bin [9, 10): every bootstrap median is 6.0, so sigma is 0.
    "fixflat": (
        sidecar(
            [
                ("log10_msph", "number", "not stated", "true"),
                ("log10_mbh", "number", "not stated", "true"),
            ],
            table_h="not stated",
        ),
        "log10_msph,log10_mbh\n9.1,6.0\n9.3,6.0\n9.5,6.0\n",
    ),
    # An asymmetric pair whose low error is negative in row 1 (a signed offset, not a magnitude).
    "fixasym": (
        sidecar(
            [
                ("log10_mass", "number", "not stated", "true"),
                ("log10_phi", "number", "not stated", "true"),
                ("err_up", "number", "not stated", "true"),
                ("err_low", "number", "not stated", "true"),
            ]
        ),
        "log10_mass,log10_phi,err_up,err_low\n9.05,-2.0,0.2,0.1\n9.15,-2.2,0.1,-0.3\n"
        "9.25,-2.5,0.2,0.2\n",
    ),
}
"""Three tables beyond test_target_kinds'."""

ALL_BINS = {"centres": [9.05, 9.15, 9.25]}
"""The mask of the fixture mass function's three bins."""


def mf_on(table: str, y: str, y_scale: str, **errors: tuple[str, str]) -> dict:
    """The fixture spec with its mf statistic compared with ``table``; each keyword is a role
    (``err``, ``err_low``, ``err_high``) or ``columns`` entry: ``(column, scale)``."""
    raw = fixture_spec_raw()
    target = {
        "table": table,
        "x": "log10_mass",
        "y": y,
        "comparison_window": [0.0, 0.2],
        "conversion": {"x": none_conversion(), "y": none_conversion(scale=y_scale)},
    }
    further = {}
    for role, (column, scale) in errors.items():
        if role.startswith("columns_"):
            further[column] = none_conversion(scale=scale)
        else:
            target[role] = column
            target["conversion"][role] = none_conversion(scale=scale)
    if further:
        target["columns"] = further
    raw["statistics"][0]["target"] = target
    return raw


def fixlog_spec() -> dict:
    """mf on fixlog: log10 values, a log10 err, a log10 asymmetric pair, two log10 summable
    components and a linear error column."""
    return mf_on(
        "fixlog",
        "log10_phi",
        "log10",
        err=("err_log", "log10"),
        err_low=("err_low", "log10"),
        err_high=("err_up", "log10"),
        columns_a=("comp_a", "log10"),
        columns_b=("comp_b", "log10"),
        columns_c=("sigma_lin", "linear"),
    )


def median_on(table: str, min_count: int = 3) -> dict:
    """The fixture spec with its binned median compared with the objects of ``table``."""
    raw = fixture_spec_raw()
    median = raw["statistics"][2]
    median["min_count"] = min_count
    median["target"]["table"] = table
    return raw


def frac_on_table() -> dict:
    """fraction_above (linear output) compared with fixfrac's linear frac and err_frac."""
    raw = fixture_spec_raw()
    raw["extensions"] = [FRACTION_FILE, COLUMNS_FILE]
    raw["statistics"].append(
        fraction_statistic(
            target={
                "table": "fixfrac",
                "y": "frac",
                "err": "err_frac",
                "comparison_window": [0.0, 0.3],
                "matches": [{"snapshot": 4, "rows": [0]}, {"snapshot": 3, "rows": [1]}],
                "conversion": {
                    "y": none_conversion(scale="linear"),
                    "err": none_conversion(scale="linear"),
                },
            }
        )
    )
    return raw


class ErrorModelCase(TargetCase):
    """TargetCase with :data:`MORE_TABLES`, and the masked sigmas of one statistic."""

    def setUp(self):
        super().setUp()
        for stem, (meta, rows) in MORE_TABLES.items():
            (self.root / "observations" / f"{stem}.yaml").write_text(meta)
            (self.root / "observations" / f"{stem}.csv").write_text(rows)

    def sigmas(self, spec_raw: dict, name: str, error_model: dict, mask: dict) -> list[float]:
        fit = self.fit(spec_raw, fit_raw(fit_statistic(name, error_model, mask)))
        return [entry.sigma for entry in fit.observed(name)]


class TestTableLinear(ErrorModelCase):
    def test_known_good_symmetric_log_error(self):
        """sigma / (phi ln 10): 0.002 / 0.02 = 0.1, 0.003 / 0.01 = 0.3 and 0.002 / 0.004 = 0.5,
        over ln 10: 0.0434294, 0.1302883, 0.2171472."""
        sigma = self.sigmas(
            mf_on("fixlin", "phi", "linear", err=("sigma_phi", "linear")),
            "mf",
            {"kind": "table_linear", "column": "sigma_phi"},
            ALL_BINS,
        )
        assert_approx(sigma, [0.1 / LN10, 0.3 / LN10, 0.5 / LN10])

    def test_known_good_converted_values_cancel_their_h(self):
        """The fixture mf converts phi and sigma_phi by h^3 alike, so the ratio, 0.1 per row,
        stands: 0.1 / ln 10 = 0.0434294 in every bin."""
        sigma = self.sigmas(
            fixture_spec_raw(), "mf", {"kind": "table_linear", "column": "sigma_phi"}, ALL_BINS
        )
        assert_approx(sigma, [0.1 / LN10] * 3)

    def test_known_good_linear_output_takes_sigma_as_converted(self):
        """fraction_above is linear: err_frac 0.02 and 0.03 as they are."""
        sigma = self.sigmas(
            frac_on_table(),
            "frac",
            {"kind": "table_linear", "column": "err_frac"},
            {"snapshots": [4, 3]},
        )
        self.assertEqual(sigma, [0.02, 0.03])

    def test_known_bad_the_value_or_coordinate_column_is_refused(self):
        """The fixture mf's value column phi (role y) and coordinate log10_mass (role x) are not
        error columns: table_linear on phi, and table_sum on log10_mass, are refused, naming the
        column and its role."""
        self.assert_fit_refused(
            fixture_spec_raw(),
            fit_raw(fit_statistic("mf", {"kind": "table_linear", "column": "phi"}, ALL_BINS)),
            "statistics[0].error_model.column",
            "column 'phi' is the target's role y (its value), not an error column",
        )
        self.assert_fit_refused(
            fixlog_spec(),
            fit_raw(
                fit_statistic(
                    "mf", {"kind": "table_sum", "columns": ["comp_a", "log10_mass"]}, ALL_BINS
                )
            ),
            "statistics[0].error_model.columns[1]",
            "column 'log10_mass' is the target's role x (its coordinate)",
        )

    def test_known_bad_a_log10_error_or_value_is_refused(self):
        """A log10 error column (fixlin's sigma_phi declared log10, beside a linear value) is an
        unsupported scale pair; a linear error on a log10 value column cannot be made a log
        error."""
        self.assert_fit_refused(
            mf_on("fixlin", "phi", "linear", err=("sigma_phi", "log10")),
            fit_raw(fit_statistic("mf", {"kind": "table_linear", "column": "sigma_phi"}, ALL_BINS)),
            "statistics[0].error_model.kind",
            "does not support the table scale log10 with statistic 'mf''s output scale log10",
            "(linear, linear), (linear, log10)",
        )
        self.assert_fit_refused(
            fixlog_spec(),
            fit_raw(fit_statistic("mf", {"kind": "table_linear", "column": "sigma_lin"}, ALL_BINS)),
            "statistics[0].error_model.column",
            "needs a linear value column (role y); the target's is log10_phi (log10)",
        )


class TestTableLog(ErrorModelCase):
    def test_known_good_log_error_as_given(self):
        """err_log 0.10, 0.12, 0.14 as the table gives them."""
        sigma = self.sigmas(
            fixlog_spec(), "mf", {"kind": "table_log", "column": "err_log"}, ALL_BINS
        )
        self.assertEqual(sigma, [0.10, 0.12, 0.14])

    def test_known_bad_a_linear_column_is_an_unsupported_scale_pair(self):
        """sigma_lin is linear: (linear, log10) is not one of table_log's scales."""
        self.assert_fit_refused(
            fixlog_spec(),
            fit_raw(fit_statistic("mf", {"kind": "table_log", "column": "sigma_lin"}, ALL_BINS)),
            "statistics[0].error_model.kind",
            "error model 'table_log' (mimic_bench.error_models) does not support the table scale "
            "linear",
            "target kind 'table'",
            "it supports (table scale, output scale) (log10, log10)",
        )


class TestTableLogAsymmetric(ErrorModelCase):
    def test_known_good_the_larger_side(self):
        """max(err_low, err_up) per row: max(0.15, 0.20) = 0.20, max(0.30, 0.10) = 0.30 and
        max(0.25, 0.25) = 0.25; the rule is recorded in the provenance."""
        fit = self.fit(
            fixlog_spec(),
            fit_raw(
                fit_statistic(
                    "mf",
                    {"kind": "table_log_asymmetric", "low": "err_low", "high": "err_up"},
                    ALL_BINS,
                )
            ),
        )
        observed = fit.observed("mf")
        self.assertEqual([e.sigma for e in observed], [0.20, 0.30, 0.25])
        self.assertIn("the larger of low and high", observed[0].provenance["error_model"]["rule"])

    def test_known_bad_one_column_twice_or_mixed_scales(self):
        """low and high naming one column, or columns of two scales, are refused."""
        for model, key, fragment in (
            ({"low": "err_low", "high": "err_low"}, "error_model.high", "same column as low"),
            ({"low": "err_low", "high": "sigma_lin"}, "error_model.high", "share one scale"),
        ):
            with self.subTest(model=model):
                self.assert_fit_refused(
                    fixlog_spec(),
                    fit_raw(
                        fit_statistic("mf", {"kind": "table_log_asymmetric", **model}, ALL_BINS)
                    ),
                    f"statistics[0].{key}",
                    fragment,
                )

    def test_known_bad_a_negative_error_cell_is_refused(self):
        """fixasym's err_low is -0.3 in row 1: refused at load, naming the column and the row,
        even with row 1's bin left out of the mask (every matched cell is checked)."""
        raw = mf_on(
            "fixasym",
            "log10_phi",
            "log10",
            err_low=("err_low", "log10"),
            err_high=("err_up", "log10"),
        )
        self.assert_fit_refused(
            raw,
            fit_raw(
                fit_statistic(
                    "mf",
                    {"kind": "table_log_asymmetric", "low": "err_low", "high": "err_up"},
                    {"centres": [9.05]},
                )
            ),
            "statistics[0]: target kind 'table'",
            "column 'err_low' row 1 holds the negative error -0.3",
            "positive magnitudes",
        )


class TestTableSum(ErrorModelCase):
    def test_known_good_components_added_linearly(self):
        """comp_a + comp_b: 0.01 + 0.05 = 0.06, 0.02 + 0.04 = 0.06, 0.00 + 0.07 = 0.07; and on
        the density table, err_a + err_b: 0.08, 0.05 and 0.11 at snapshots 4, 3 and 2."""
        sigma = self.sigmas(
            fixlog_spec(), "mf", {"kind": "table_sum", "columns": ["comp_a", "comp_b"]}, ALL_BINS
        )
        assert_approx(sigma, [0.06, 0.06, 0.07])
        raw = fixture_spec_raw()
        dens = raw["statistics"][3]["target"]
        dens.update(table="fixdens_err", y="log10_rho")
        dens["columns"] = {
            "err_a": none_conversion(scale="log10"),
            "err_b": none_conversion(scale="log10"),
        }
        sigma = self.sigmas(
            raw,
            "dens",
            {"kind": "table_sum", "columns": ["err_a", "err_b"]},
            {"snapshots": [4, 3, 2]},
        )
        assert_approx(sigma, [0.08, 0.05, 0.11])

    def test_known_bad_a_negative_component_cell_is_refused(self):
        """fixasym's err_low is -0.3 in row 1: summed with err_up it is refused at load, naming
        the column and the row, even with row 1's bin left out of the mask."""
        raw = mf_on(
            "fixasym",
            "log10_phi",
            "log10",
            err_low=("err_low", "log10"),
            err_high=("err_up", "log10"),
        )
        self.assert_fit_refused(
            raw,
            fit_raw(
                fit_statistic(
                    "mf",
                    {"kind": "table_sum", "columns": ["err_up", "err_low"]},
                    {"centres": [9.05]},
                )
            ),
            "statistics[0]: target kind 'table'",
            "column 'err_low' row 1 holds the negative error -0.3",
            "summable error components are positive magnitudes",
        )

    def test_known_bad_an_undeclared_or_repeated_column(self):
        """A column the target does not declare is refused naming both it and the target's
        declared columns; a repeated column is refused."""
        message = self.assert_fit_refused(
            fixlog_spec(),
            fit_raw(
                fit_statistic(
                    "mf", {"kind": "table_sum", "columns": ["comp_a", "err_frac"]}, ALL_BINS
                )
            ),
            "statistics[0].error_model.columns[1]",
            "column 'err_frac' is not declared by statistic 'mf''s target",
        )
        self.assertIn("declared: log10_mass, log10_phi, err_log", message)
        self.assert_fit_refused(
            fixlog_spec(),
            fit_raw(
                fit_statistic(
                    "mf", {"kind": "table_sum", "columns": ["comp_a", "comp_a"]}, ALL_BINS
                )
            ),
            "statistics[0].error_model.columns[1]",
            "'comp_a' is repeated",
        )


class TestBootstrapMedian(ErrorModelCase):
    MODEL = {"kind": "bootstrap_median", "n_boot": 200, "seed": 7}

    def test_known_good_bootstrap_standard_error(self):
        """Bin [9, 10) holds, in table row order, y 6.4, 7.0, 6.0, 6.2 (x 8.5 is outside the edges
        and bin [10, 11] holds two, below min_count 3). The documented draws, worked out here
        without the reader: one numpy default_rng(7), drawn in bin order, 200 resamples of the
        bin's 4 values with replacement, the drawn indices taken into the values in table row
        order; sigma is the standard deviation (ddof 1) of their medians: 0.2328564. The same
        draws into the sorted values give 0.2771893, which the fixture's unsorted order tells
        apart."""

        def bootstrap(values):
            rng = np.random.default_rng(7)
            picks = rng.integers(0, 4, size=(200, 4))
            return float(np.std(np.median(np.array(values)[picks], axis=1), ddof=1))

        expected = bootstrap([6.4, 7.0, 6.0, 6.2])
        sorted_order = bootstrap([6.0, 6.2, 6.4, 7.0])
        self.assertGreater(abs(expected - sorted_order), 0.01)
        sigma = self.sigmas(median_on("fixobjects"), "median", self.MODEL, {"columns": ["[9, 10)"]})
        assert_approx(sigma, [expected], rel_tol=1e-12)

    def test_known_good_identical_values_have_no_scatter(self):
        """Three objects all at y 6.0: every bootstrap median is 6.0, so sigma is exactly 0."""
        sigma = self.sigmas(median_on("fixflat"), "median", self.MODEL, {"columns": ["[9, 10)"]})
        self.assertEqual(sigma, [0.0])

    def test_known_bad_a_sparse_bin_or_a_table_of_rows(self):
        """Bin [10, 11] holds two objects, below min_count 3: no sigma, refused when masked. A
        one-row-per-column table does not provide table_objects."""
        message = self.assert_fit_refused(
            median_on("fixobjects"),
            fit_raw(fit_statistic("median", self.MODEL, {"columns": ["[10, 11)"]})),
            "statistics[0].mask",
            "column '[10, 11)' of statistic 'median'",
        )
        self.assertIn("fewer than min_count 3", message)
        self.assert_fit_refused(
            fixture_spec_raw(),
            fit_raw(fit_statistic("mf", self.MODEL, ALL_BINS)),
            "statistics[0].error_model.kind",
            "error model 'bootstrap_median' (mimic_bench.error_models) requires table_objects",
            "(it provides: table_rows)",
        )


class TestAssumed(ErrorModelCase):
    def test_known_good_the_same_sigma_with_its_label(self):
        """sigma 0.2 at each of the three bins, labelled assumed in the provenance."""
        fit = self.fit(
            fixture_spec_raw(),
            fit_raw(
                fit_statistic("mf", {"kind": "assumed", "sigma": 0.2, "label": "a guess"}, ALL_BINS)
            ),
        )
        observed = fit.observed("mf")
        self.assertEqual([e.sigma for e in observed], [0.2, 0.2, 0.2])
        self.assertEqual(
            observed[0].provenance["error_model"],
            {"name": "assumed", "assumed": True, "sigma": 0.2, "label": "a guess"},
        )

    def test_known_bad_no_label_or_no_positive_sigma(self):
        """An assumed error without a label, or with a sigma of 0, is refused."""
        for model, key, fragment in (
            ({"sigma": 0.1}, "error_model.label", "required key is missing"),
            ({"sigma": 0.0, "label": "x"}, "error_model.sigma", "must be positive"),
            ({"sigma": 0.1, "label": ""}, "error_model.label", "non-empty string"),
        ):
            with self.subTest(model=model):
                self.assert_fit_refused(
                    fixture_spec_raw(),
                    fit_raw(fit_statistic("mf", {"kind": "assumed", **model}, ALL_BINS)),
                    f"statistics[0].{key}",
                    fragment,
                )


SCALED_SOURCE = """\
from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class Scaled:
    base: float
    table_scale: None
    provenance: dict


class SnapshotScaled:
    name = "snapshot_scaled"
    requires = frozenset()
    scales = frozenset({SCALES})

    def parse(self, entry, target, ctx):
        ctx.check_keys(entry, ("base",))
        base = ctx.number(entry["base"], "base")
        return Scaled(base, None, {"base": base})

    def sigma(self, model, data, target_columns):
        return RESULT


def register(registry):
    registry.register_error_model(SnapshotScaled())
"""
"""A test error model: ``base x snapshot / 4`` per snapshot column, requiring nothing."""


class TestOutsideErrorModel(ErrorModelCase):
    """An error model registered by a test-local extension file, with no edit to the core."""

    def spec_with(self, scales: str = '(None, "linear")', result: str | None = None) -> dict:
        source = SCALED_SOURCE.replace("{SCALES}", "{" + scales + "}").replace(
            "RESULT",
            result or "np.array([model.base * c.snapshot / 4 for c in target_columns])",
        )
        raw = analytic_spec_raw()
        raw["extensions"].append(self.write_extension("ext/scaled.py", source))
        return raw

    def test_known_good_it_serves_an_analytic_target(self):
        """base 0.04 at snapshots 4 and 3: 0.04 x 4 / 4 = 0.04 and 0.04 x 3 / 4 = 0.03; the
        extension files of the error model and the target function enter the identity."""
        fit = self.fit(
            self.spec_with(),
            fit_raw(
                fit_statistic(
                    "frac", {"kind": "snapshot_scaled", "base": 0.04}, {"snapshots": [4, 3]}
                )
            ),
        )
        assert_approx([e.sigma for e in fit.observed("frac")], [0.04, 0.03])
        code = fit.identity_document["code"]
        self.assertIn("ext/scaled.py", code)
        self.assertIn(COLUMNS_FILE, code)
        self.assertNotIn(FRACTION_FILE, code)  # a reduction-side file: no component it uses

    def test_known_bad_its_scales_decide_compatibility(self):
        """The same model declaring only (None, log10) is refused for the linear fraction."""
        self.assert_fit_refused(
            self.spec_with(scales='(None, "log10")'),
            fit_raw(
                fit_statistic("frac", {"kind": "snapshot_scaled", "base": 0.04}, {"snapshots": [4]})
            ),
            "statistics[0].error_model.kind",
            "error model 'snapshot_scaled' (ext/scaled.py) does not support the table scale None",
            "output scale linear",
        )

    def test_known_bad_a_misreported_table_scale_is_refused(self):
        """A model that resolves fixlog's log10 err_log by name but reports the table scale
        'linear' is refused, naming both scales: the core derives the scale from what the model
        resolved, not from what it says."""
        source = (
            "from dataclasses import dataclass\n"
            "import numpy as np\n"
            "@dataclass(frozen=True)\n"
            "class Model:\n"
            "    table_scale: str\n"
            "    provenance: dict\n"
            "class Misreported:\n"
            "    name = 'misreported'\n"
            "    requires = frozenset({'table_rows'})\n"
            "    scales = frozenset({('linear', 'log10'), ('log10', 'log10')})\n"
            "    def parse(self, entry, target, ctx):\n"
            "        ctx.check_keys(entry, ('column',))\n"
            "        ctx.column(entry['column'], 'column')\n"
            "        return Model('linear', {})\n"
            "    def sigma(self, model, data, target_columns):\n"
            "        return np.full(len(target_columns), 0.1)\n"
            "def register(registry):\n"
            "    registry.register_error_model(Misreported())\n"
        )
        raw = fixlog_spec()
        raw["extensions"] = [self.write_extension("ext/misreported.py", source)]
        spec = self.load(raw)
        path = self.write(
            fit_raw(fit_statistic("mf", {"kind": "misreported", "column": "err_log"}, ALL_BINS)),
            "fit.yaml",
        )
        with self.assertRaises(ExtensionError) as caught:
            load_fit_definition(path, spec)
        message = str(caught.exception)
        self.assertTrue(message.startswith(f"{path}: statistics[0].error_model: "), message)
        self.assertIn("error model 'misreported' (ext/misreported.py)", message)
        self.assertIn("reports the table scale 'linear'", message)
        self.assertIn("(err_log (log10)) give 'log10'", message)

    def test_known_bad_a_sigma_of_the_wrong_length_is_a_broken_component(self):
        """A sigma with one value for two columns is refused as the component's fault."""
        spec = self.load(self.spec_with(result="np.array([0.1])"))
        path = self.write(
            fit_raw(
                fit_statistic("frac", {"kind": "snapshot_scaled", "base": 0.04}, {"snapshots": [4]})
            ),
            "fit.yaml",
        )
        with self.assertRaises(ExtensionError) as caught:
            load_fit_definition(path, spec)
        self.assertIn(
            "error model 'snapshot_scaled' (ext/scaled.py): sigma() gave", str(caught.exception)
        )
        self.assertIn("one number per target column (2)", str(caught.exception))


COLUMN_SIGMAS = {
    "kind": "column_sigmas",
    "sigmas": {"snap004": 0.2, "snap003": 0.0},
    "label": "copied from another fit",
}
"""A ``column_sigmas`` error model for the fixture fraction's two snapshot columns."""

BOTH = {"snapshots": [4, 3]}
"""The mask of the fixture fraction's two snapshot columns."""


class TestColumnSigmas(ErrorModelCase):
    def fit_of(self, error_model: dict, mask: dict = BOTH, spec_raw: dict | None = None):
        return self.fit(
            spec_raw or analytic_spec_raw(), fit_raw(fit_statistic("frac", error_model, mask))
        )

    def test_known_good_each_column_has_its_own_sigma_with_its_provenance(self):
        """snap004 0.2 and snap003 0.0 (a zero sigma loads), in the column order whatever the
        order of the entries."""
        swapped = {**COLUMN_SIGMAS, "sigmas": {"snap003": 0.0, "snap004": 0.2}}
        for model in (COLUMN_SIGMAS, swapped):
            observed = self.fit_of(model).observed("frac")
            self.assertEqual([e.sigma for e in observed], [0.2, 0.0])
        self.assertEqual(
            observed[0].provenance["error_model"],
            {
                "name": "column_sigmas",
                "column_sigmas": True,
                "sigmas": {"snap003": 0.0, "snap004": 0.2},
                "label": "copied from another fit",
            },
        )

    def test_a_column_without_an_entry_is_refused_only_when_masked(self):
        """snap003 has no entry: masked, it has no sigma; unmasked, the fit loads."""
        model = {**COLUMN_SIGMAS, "sigmas": {"snap004": 0.2}}
        self.assert_fit_refused(
            analytic_spec_raw(),
            fit_raw(fit_statistic("frac", model, BOTH)),
            "statistics[0].mask",
            "snap003",
        )
        self.assertEqual(
            [e.sigma for e in self.fit_of(model, {"snapshots": [4]}).observed("frac")], [0.2]
        )

    def test_known_bad_malformed_blocks_name_their_key(self):
        """Each refusal names the dotted key at fault (a zero sigma is not one)."""
        sigmas = COLUMN_SIGMAS["sigmas"]
        cases = (
            ({"sigmas": sigmas}, "error_model.label"),
            ({"label": "x"}, "error_model.sigmas"),
            ({"sigmas": {}, "label": "x"}, "error_model.sigmas"),
            ({"sigmas": [0.1], "label": "x"}, "error_model.sigmas"),
            ({"sigmas": {"snap004": -0.1}, "label": "x"}, "error_model.sigmas.snap004"),
            ({"sigmas": {"snap004": float("inf")}, "label": "x"}, "error_model.sigmas.snap004"),
            ({"sigmas": {"snap004": True}, "label": "x"}, "error_model.sigmas.snap004"),
            ({"sigmas": sigmas, "label": "x", "extra": 1}, "error_model.extra"),
        )
        for model, key in cases:
            with self.subTest(key=key, model=model):
                self.assert_fit_refused(
                    analytic_spec_raw(),
                    fit_raw(fit_statistic("frac", {"kind": "column_sigmas", **model}, BOTH)),
                    f"statistics[0].{key}",
                )

    def test_known_bad_an_entry_that_is_no_column_is_refused(self):
        """An entry for snap005, which the statistic does not have, names the label and sigmas."""
        model = {**COLUMN_SIGMAS, "sigmas": {**COLUMN_SIGMAS["sigmas"], "snap005": 0.1}}
        self.assert_fit_refused(
            analytic_spec_raw(),
            fit_raw(fit_statistic("frac", model, BOTH)),
            "sigmas",
            "snap005",
        )

    def test_it_loads_beside_an_extension_error_model_named_per_column(self):
        """An extension registering ``per_column`` and the built-in ``column_sigmas`` are both
        registered (no duplicate-name refusal), each usable; the built-in loads without it."""
        source = SCALED_SOURCE.replace("{SCALES}", "{(None, 'linear')}").replace(
            "RESULT", "np.full(len(target_columns), model.base)"
        )
        source = source.replace("snapshot_scaled", "per_column")
        extended = analytic_spec_raw()
        extended["extensions"].append(self.write_extension("ext/per_column.py", source))
        for raw in (extended, analytic_spec_raw()):
            self.assertEqual(
                [e.sigma for e in self.fit_of(COLUMN_SIGMAS, spec_raw=raw).observed("frac")],
                [0.2, 0.0],
            )
        outside = self.fit_of({"kind": "per_column", "base": 0.3}, spec_raw=extended)
        self.assertEqual([e.sigma for e in outside.observed("frac")], [0.3, 0.3])


if __name__ == "__main__":
    unittest.main()
