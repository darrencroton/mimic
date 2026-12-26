"""The fit-definition loader: a known-good definition on fixture tables, value by value, and one
known-bad case per refusal, each naming the file and the dotted key.

The fixture spec is ``test_reduction``'s, with its binned median compared with the objects of
``fixobjects`` (min_count 3), its rate density with ``fixdens_err`` (two summable error columns),
its second mass function held back and its mass density without a target. The identity is shown to
be stable, and to change with a table's bytes, its sidecar's, the spec's target block and the
definition itself. The optional ``validation`` block and ``wave_stop_change`` parse, enter the
identity only when declared, and are refused naming their key when malformed; so does
``validation.substeps_bins``, also refused against a ``SubSteps`` range that leaves a bin empty.
The shipped Baldry fit, ``specs/sage16-fit-core.yaml``, and the shipped Driver fit,
``specs/sage16-fit-driver.yaml``, load against the shipped spec, and they and the shipped check keep
their identities against ``specs/sage16-substeps-calibration.yaml``; the shipped spec's four
held-back statistics cannot enter a fit. The held-out numbers the two sage26 fits on Millennium
state in their comment are recomputed from ``specs/sage26-millennium-calibration.yaml``.

Check definitions (:func:`~mimic_bench.fit_definition.load_check_definition`) are shown keeping
every matched row as its own point, refusing a fitted statistic, a weight, a cut, a validation block
and a masked point without a finite sigma; the shipped ``specs/sage16-check-heldback.yaml`` loads
against the shipped spec, its values checked by hand against the tables.
"""

import json
import math
import os
import shutil
import sys
import unittest
from itertools import pairwise
from unittest import mock

import numpy as np
import yaml

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from common import BENCH_DIR, REPO_ROOT, assert_approx, tmp_path, write_store_run  # noqa: E402
from fixtures import (  # noqa: E402
    ASSUMED,
    K0,
    K1,
    K2,
    K3,
    K4,
    OTHER_IDENTITY,
    TABLE_SUM,
    TEMPLATE,
    FitCase,
    HandStoreCase,
    TargetCase,
    analytic_spec_raw,
    analytic_target,
    check_raw,
    check_statistic,
    fit_raw,
    fit_spec_raw,
    fit_statistic,
    fraction_statistic,
    good_fit,
    model_run_spec_raw,
    none_conversion,
    rows_spec_raw,
    stored_k0,
)
from mimic_bench.calibration_spec import load_calibration_spec  # noqa: E402
from mimic_bench.code_versions import FIT, code_digests  # noqa: E402
from mimic_bench.component_contracts import ErrorModelUse, target_columns  # noqa: E402
from mimic_bench.error_models import AssumedModel, TableErrorModel  # noqa: E402
from mimic_bench.extensions import ExtensionError  # noqa: E402
from mimic_bench.fit_definition import (  # noqa: E402
    CENTRE_TOLERANCE,
    CheckDefinition,
    FitDefinitionError,
    ValidationBlock,
    load_check_definition,
    load_fit_definition,
    sided,
)
from mimic_bench.scoring import score  # noqa: E402
from mimic_bench.store_files import StoreLock  # noqa: E402
from mimic_bench.training import run_columns  # noqa: E402

H3 = 0.73**3
"""h^3 = 0.389017: the fixture mf's phi and sigma_phi are converted by it."""

LN10 = math.log(10.0)
"""ln 10."""

REAL_SPEC = BENCH_DIR / "specs" / "sage16-calibration.yaml"
"""The shipped sage16 calibration spec."""

SUBSTEPS_SPEC = BENCH_DIR / "specs" / "sage16-substeps-calibration.yaml"
"""The shipped sage16 calibration spec over a SubSteps range."""

SAGE26_SPEC = BENCH_DIR / "specs" / "sage26-millennium-calibration.yaml"
"""The shipped sage26 calibration spec on Millennium, over the same SubSteps range."""

SAGE26_FITS = tuple(
    BENCH_DIR / "specs" / f"sage26-millennium-fit-{survey}.yaml" for survey in ("core", "driver")
)
"""The shipped sage26 fits on Millennium, against Baldry et al. and Driver et al."""

REAL_FIT = BENCH_DIR / "specs" / "sage16-fit-core.yaml"
"""The shipped Baldry fit."""

REAL_DRIVER_FIT = BENCH_DIR / "specs" / "sage16-fit-driver.yaml"
"""The shipped Driver fit."""

REAL_CHECK = BENCH_DIR / "specs" / "sage16-check-heldback.yaml"
"""The shipped check definition of the held-back statistics."""


class TestKnownGood(FitCase):
    """The known-good definition, value by value."""

    def setUp(self):
        super().setUp()
        self.definition = self.fit(fit_spec_raw(), good_fit())

    def test_fit_preserves_statistic_order_weights_and_masks(self):
        fit = self.definition
        self.assertEqual(fit.name, "a fit")
        self.assertEqual(fit.implausibility_cut, 3.0)
        self.assertEqual([s.name for s in fit.statistics], ["mf", "median", "dens"])
        mf = fit.statistic("mf")
        self.assertEqual((mf.weight, mf.sigma_disc), (2.0, 0.05))
        self.assertEqual(mf.mask, ("[9, 9.1)", "[9.1, 9.2)"))
        self.assertEqual(mf.error_model.name, "table_linear")
        # The mask keeps the statistic's column order, whatever order it names them in.
        self.assertEqual(fit.statistic("dens").mask, ("snap004", "snap003", "snap002"))

    def test_mass_function_values_and_sigma(self):
        """log10(phi h^3): log10(0.02 x 0.389017) = -2.10900 and log10(0.01 x 0.389017) =
        -2.41003; sigma_phi / (phi ln 10) = 0.1 / ln 10 = 0.0434294 in both (h^3 cancels)."""
        observed = self.definition.observed("mf")
        assert_approx([e.value for e in observed], [math.log10(0.02 * H3), math.log10(0.01 * H3)])
        assert_approx([e.sigma for e in observed], [0.1 / LN10, 0.1 / LN10])
        self.assertEqual([e.provenance["rows"] for e in observed], [[0], [1]])
        self.assertEqual(observed[0].provenance["target"]["table"], "fixmf")

    def test_median_value_and_sigma(self):
        """Bin [9, 10) of fixobjects: median of 6.4, 7.0, 6.0, 6.2 = 6.3; sigma from the
        documented draws of default_rng(7), 200 resamples of the 4 values in table row order."""
        rng = np.random.default_rng(7)
        values = np.array([6.4, 7.0, 6.0, 6.2])
        expected = np.std(np.median(values[rng.integers(0, 4, size=(200, 4))], axis=1), ddof=1)
        (entry,) = self.definition.observed("median")
        assert_approx(entry.value, 6.3)
        assert_approx(entry.sigma, expected, rel_tol=1e-12)

    def test_density_values_and_sigma(self):
        """Rows 0, 1, 2 of fixdens_err: log10_rho -1.9, -1.8, -1.3; err_a + err_b 0.01 + 0.07,
        0.00 + 0.05, 0.02 + 0.09."""
        observed = self.definition.observed("dens")
        self.assertEqual([e.value for e in observed], [-1.9, -1.8, -1.3])
        assert_approx([e.sigma for e in observed], [0.08, 0.05, 0.11])
        self.assertEqual([e.provenance["rows"] for e in observed], [[0], [1], [2]])
        self.assertEqual(observed[0].provenance["window"], [0.0, 0.08])

    def test_identity_is_stable_and_hashes_its_inputs(self):
        """A second load gives the same identity; the document lists the tables' CSV and sidecar
        and the code."""
        again = self.fit(fit_spec_raw(), good_fit())
        self.assertEqual(again.identity, self.definition.identity)
        self.assertRegex(self.definition.identity, r"^[0-9a-f]{64}$")
        document = self.definition.identity_document
        self.assertEqual(
            sorted(document["files"]),
            sorted(
                f"observations/{stem}{suffix}"
                for stem in ("fixmf", "fixobjects", "fixdens_err")
                for suffix in (".csv", ".yaml")
            ),
        )
        self.assertEqual(
            sorted(document["code"]),
            sorted(code_digests(FIT)),
        )

    def test_identity_changes_with_each_input(self):
        """A table cell (even an unmasked one), a sidecar, the spec's target block and the
        definition each change the identity."""
        base = self.definition.identity
        observations = self.root / "observations"

        def edited(path, old, new):
            text = path.read_text()
            path.write_text(text.replace(old, new))
            try:
                return self.fit(fit_spec_raw(), good_fit()).identity
            finally:
                path.write_text(text)

        self.assertNotEqual(edited(observations / "fixmf.csv", "0.0005", "0.0006"), base)
        self.assertNotEqual(
            edited(
                observations / "fixdens_err.yaml",
                "not checked: a fixture",
                "not checked: an edited fixture",
            ),
            base,
        )
        raw = fit_spec_raw()
        raw["statistics"][3]["target"]["comparison_window"] = [0.0, 2.5]
        self.assertNotEqual(self.fit(raw, good_fit()).identity, base)
        fit = good_fit()
        fit["statistics"][0]["sigma_disc"] = 0.06
        self.assertNotEqual(self.fit(fit_spec_raw(), fit).identity, base)
        self.assertEqual(self.fit(fit_spec_raw(), good_fit()).identity, base)

    def test_a_centre_within_the_tolerance_names_its_bin(self):
        """9.05 + 5e-7 is within 1e-6 of the declared centre 9.05."""
        fit = good_fit()
        fit["statistics"][0]["mask"] = {"centres": [9.05 + 0.5 * CENTRE_TOLERANCE]}
        self.assertEqual(self.fit(fit_spec_raw(), fit).statistic("mf").mask, ("[9, 9.1)",))


class TestRefusals(FitCase):
    """One known-bad case per refusal, each naming the file and the dotted key."""

    def changed(self, index: int, **changes) -> dict:
        fit = good_fit()
        fit["statistics"][index].update(changes)
        return fit

    def test_an_extra_missing_or_invalid_top_level_key_is_refused(self):
        fit = good_fit()
        fit["extra"] = 1
        self.refused(fit, "extra:")
        fit = good_fit()
        del fit["implausibility_cut"]
        self.refused(fit, "implausibility_cut:")
        fit = good_fit()
        fit["statistics"] = []
        self.refused(fit, "statistics:")
        for cut in (0, -3, "3"):
            with self.subTest(cut=cut):
                fit = good_fit()
                fit["implausibility_cut"] = cut
                self.refused(fit, "implausibility_cut")

    def test_a_repeated_key_or_a_non_mapping(self):
        spec = self.load(fit_spec_raw())
        for text, key in (
            ("name: a\nname: b\nstatistics: []\nimplausibility_cut: 3\n", "name:"),
            ("- a list\n", "the fit definition:"),
        ):
            with self.subTest(text=text):
                path = tmp_path(self) / "fit.yaml"
                path.write_text(text)
                with self.assertRaises(FitDefinitionError) as caught:
                    load_fit_definition(path, spec)
                self.assertTrue(str(caught.exception).startswith(f"{path}: "))
                self.assertIn(key, str(caught.exception))

    def test_invalid_statistic_names_are_refused(self):
        for index, name in ((0, "absent"), (0, "multi"), (0, "mdens"), (1, "mf")):
            with self.subTest(name=name):
                message = self.refused(self.changed(index, name=name), f"statistics[{index}].name")
                self.assertIn(repr(name), message)
        fit = good_fit()
        fit["statistics"][0]["extra"] = 1
        self.refused(fit, "statistics[0].extra:")

    def test_invalid_weights_and_discrepancies_are_refused(self):
        for weight in (0, -1):
            with self.subTest(weight=weight):
                self.refused(self.changed(0, weight=weight), "statistics[0].weight")
        self.refused(self.changed(0, weight=True), "statistics[0].weight")
        self.refused(self.changed(0, sigma_disc=-0.1), "statistics[0].sigma_disc")

    def test_invalid_error_models_are_refused(self):
        for model, field in (
            ({"kind": "no_such_model"}, "kind"),
            ({"column": "sigma_phi"}, "kind"),
            ({"kind": "assumed", "sigma": 0.1}, "label"),
            ({"kind": "table_linear", "column": "sigma_phi", "x": 1}, "x"),
        ):
            with self.subTest(model=model):
                self.refused(
                    self.changed(0, error_model=model), f"statistics[0].error_model.{field}"
                )

    def test_invalid_masks_are_refused(self):
        cases = [
            ({"columns": ["[9, 9.3)"]}, "mask.columns[0]"),
            ({"centres": [9.05 + 2 * CENTRE_TOLERANCE]}, "mask.centres[0]"),
            ({"snapshots": [4]}, "mask.snapshots[0]"),
            ({"centres": [9.05, 9.05]}, "mask.centres[1]"),
            ({"columns": []}, "mask.columns"),
            ({"centres": [9.05], "columns": ["[9, 9.1)"]}, "mask"),
            ({"rows": [0]}, "mask.rows"),
        ]
        for mask, key in cases:
            with self.subTest(mask=mask):
                self.refused(self.changed(0, mask=mask), f"statistics[0].{key}:")
        self.refused(self.changed(2, mask={"centres": [0.5]}), "statistics[2].mask.centres[0]")
        self.refused(self.changed(2, mask={"snapshots": [1]}), "statistics[2].mask.snapshots[0]")

    def test_a_missing_or_negative_table_error(self):
        """fixgaps' err_log is empty at row 1 (NaN) and negative at row 0: each masked column is
        refused at the mask, naming it; row 2's 0.1 is accepted."""
        raw = fit_spec_raw()
        raw["statistics"][0]["target"] = {
            "table": "fixgaps",
            "x": "log10_mass",
            "y": "log10_phi",
            "err": "err_log",
            "comparison_window": [0.0, 0.2],
            "conversion": {
                "x": none_conversion(),
                "y": none_conversion(scale="log10"),
                "err": none_conversion(scale="log10"),
            },
        }
        model = {"kind": "table_log", "column": "err_log"}
        for centre, label in ((9.15, "[9.1, 9.2)"), (9.05, "[9, 9.1)")):
            message = self.refused(
                fit_raw(fit_statistic("mf", model, {"centres": [centre]})),
                "statistics[0].mask",
                spec_raw=raw,
            )
            self.assertIn(repr(label), message)
        fit = self.fit(raw, fit_raw(fit_statistic("mf", model, {"centres": [9.25]})))
        self.assertEqual([e.sigma for e in fit.observed("mf")], [0.1])


CRITERION = {"coverage_min": 0.9, "false_exclusion_max": 0.05, "sharpness_max": 1.3, "min_runs": 50}
"""A complete validation block."""


class TestValidationBlock(FitCase):
    """The optional ``validation`` block and ``wave_stop_change``: parsed, in the identity only when
    declared, and refused naming the key at fault."""

    def test_known_good_each_key_parses_and_moves_the_identity(self):
        """The block, the block with ``sharpness_min`` and ``wave_stop_change`` each give another
        identity whose document holds them; a definition with neither holds neither key, and a
        block without ``sharpness_min`` holds exactly its four keys."""
        base = self.fit(fit_spec_raw(), good_fit())
        self.assertIsNone(base.validation)
        self.assertIsNone(base.wave_stop_change)
        self.assertNotIn("validation", base.identity_document["definition"])
        self.assertNotIn("wave_stop_change", base.identity_document["definition"])
        judged = self.fit(fit_spec_raw(), {**good_fit(), "validation": CRITERION})
        self.assertEqual(judged.validation, ValidationBlock(0.9, 0.05, 1.3, 50))
        self.assertEqual(judged.identity_document["definition"]["validation"], CRITERION)
        windowed = {**CRITERION, "sharpness_min": 0.8}
        floored = self.fit(fit_spec_raw(), {**good_fit(), "validation": windowed})
        self.assertEqual(floored.validation, ValidationBlock(0.9, 0.05, 1.3, 50, 0.8))
        self.assertEqual(floored.identity_document["definition"]["validation"], windowed)
        stopping = self.fit(fit_spec_raw(), {**good_fit(), "wave_stop_change": 0.1})
        self.assertEqual(stopping.wave_stop_change, 0.1)
        self.assertNotIn("validation", stopping.identity_document["definition"])
        self.assertEqual(stopping.identity_document["definition"]["wave_stop_change"], 0.1)
        identities = {base.identity, judged.identity, floored.identity, stopping.identity}
        self.assertEqual(len(identities), 4)

    def test_known_bad_wave_stop_change(self):
        for value in (0, -0.1, True, "0.1"):
            with self.subTest(value=value):
                self.refused({**good_fit(), "wave_stop_change": value}, "wave_stop_change")

    def test_known_bad_an_integer_too_large_for_a_float(self):
        """A YAML integer of 1 followed by 309 zeros under ``validation.coverage_min``, and its
        negative under ``wave_stop_change``, are refused naming the key, not raised as an
        OverflowError."""
        huge = "1" + "0" * 309
        criterion = "".join(f"\n  {key}: {value}" for key, value in CRITERION.items())
        criterion = criterion.replace("coverage_min: 0.9", f"coverage_min: {huge}")
        for key, extra in (
            ("validation.coverage_min", f"validation:{criterion}\n"),
            ("wave_stop_change", f"wave_stop_change: -{huge}\n"),
        ):
            with self.subTest(key=key):
                path = self.write(good_fit(), "fit.yaml")
                path.write_text(path.read_text() + extra)
                with self.assertRaises(FitDefinitionError) as caught:
                    load_fit_definition(path, self.load(fit_spec_raw()))
                self.assertIn(f"{key}: ", str(caught.exception))

    def test_known_bad_a_malformed_block(self):
        """A missing or unknown key, a value out of its range, a boolean and a block that is not a
        mapping each name ``validation.<key>`` (or ``validation``)."""
        cases = [({k: v for k, v in CRITERION.items() if k != key}, key) for key in CRITERION]
        cases += [({**CRITERION, "extra": 1}, "extra")]
        for key, value in (
            ("coverage_min", 0),
            ("coverage_min", 1.2),
            ("false_exclusion_max", 1.2),
            ("false_exclusion_max", -0.1),
            ("sharpness_max", 0),
            ("min_runs", 0),
            ("min_runs", 1.5),
            ("sharpness_min", 0),
            ("sharpness_min", 1.3),
        ):
            cases.append(({**CRITERION, key: value}, key))
        cases += [({**CRITERION, key: True}, key) for key in (*CRITERION, "sharpness_min")]
        for block, key in cases:
            with self.subTest(block=block):
                self.refused({**good_fit(), "validation": block}, f"validation.{key}")
        self.refused({**good_fit(), "validation": [0.9]}, "validation")
        edges = {**CRITERION, "coverage_min": 1, "false_exclusion_max": 0, "min_runs": 1}
        self.assertEqual(
            self.fit(fit_spec_raw(), {**good_fit(), "validation": edges}).validation,
            ValidationBlock(1.0, 0.0, 1.3, 1),
        )


def substeps_spec_raw(substeps: dict | None) -> dict:
    """:func:`fit_spec_raw` with ``substeps`` set to ``substeps``, or removed when None."""
    raw = fit_spec_raw()
    if substeps is None:
        del raw["substeps"]
    else:
        raw["substeps"] = substeps
    return raw


class TestSubstepsBins(FitCase):
    """``validation.substeps_bins``: an integer of at least 2, in the identity only when declared,
    refused against a ``SubSteps`` range that leaves one of its bins no integer to run."""

    WIDE = {"range": [1, 200], "scale": "log"}
    """A range whose lowest integers own wide stretches of ``u_SubSteps``: 2 lies at 0.1308."""

    def test_known_bad_a_value_that_is_not_an_integer_of_at_least_2(self):
        for value in (1, 0, -2, 2.5, "4", True):
            with self.subTest(value=value):
                block = {**CRITERION, "substeps_bins": value}
                self.refused({**good_fit(), "validation": block}, "validation.substeps_bins")

    def test_known_bad_a_bin_no_integer_of_the_range_can_occupy(self):
        """Over [1, 200], 16 bins leave bin 1, [0.0625, 0.125), empty (1 is at 0, 2 at 0.1308)
        and 15 leave bin 2, [0.1333, 0.2) (3 is at 0.2073); 4 bins each hold one, and the key
        enters the identity."""
        spec_raw = substeps_spec_raw(self.WIDE)
        for bins, empty in ((16, "bin 1 "), (15, "bin 2 ")):
            block = {**CRITERION, "substeps_bins": bins}
            message = self.refused(
                {**good_fit(), "validation": block}, "validation.substeps_bins", spec_raw
            )
            self.assertIn(empty, message)
        block = {**CRITERION, "substeps_bins": 4}
        fit = self.fit(spec_raw, {**good_fit(), "validation": block})
        self.assertEqual(fit.validation.substeps_bins, 4)
        self.assertEqual(fit.identity_document["definition"]["validation"], block)
        without = self.fit(spec_raw, {**good_fit(), "validation": CRITERION})
        self.assertIsNone(without.validation.substeps_bins)
        self.assertEqual(without.identity_document["definition"]["validation"], CRITERION)
        self.assertNotEqual(fit.identity, without.identity)

    def test_known_bad_an_integer_exactly_on_a_bin_edge(self):
        """Over [1, 4], 2 lies at exactly ``u = 0.5`` (log 2 / log 4), the lower edge of bin 2 of
        4, so bin 1, [0.25, 0.5), holds no integer and 4 bins are refused; 2 bins load."""
        spec_raw = substeps_spec_raw({"range": [1, 4], "scale": "log"})
        block = {**CRITERION, "substeps_bins": 4}
        message = self.refused(
            {**good_fit(), "validation": block}, "validation.substeps_bins", spec_raw
        )
        self.assertIn("bin 1 ", message)
        block = {**CRITERION, "substeps_bins": 2}
        self.assertEqual(
            self.fit(spec_raw, {**good_fit(), "validation": block}).validation.substeps_bins, 2
        )

    def test_known_good_a_last_bin_holding_only_the_top_integer(self):
        """Over [1, 2], 2 bins load: bin 1 holds only 2, at ``u = 1``."""
        spec_raw = substeps_spec_raw({"range": [1, 2], "scale": "log"})
        block = {**CRITERION, "substeps_bins": 2}
        self.assertEqual(
            self.fit(spec_raw, {**good_fit(), "validation": block}).validation.substeps_bins, 2
        )

    def test_known_good_a_spec_without_a_range_accepts_the_key(self):
        """A fixed ``SubSteps`` and none at all (the template's held): 16 bins load too, to be not
        applied."""
        template = self.root / "models" / "fixmodel" / "input" / "run.yaml"
        template.write_text(TEMPLATE + "SubSteps: 20\n")
        for substeps in ({"fixed": 20}, None):
            for count in (4, 16):
                with self.subTest(substeps=substeps, bins=count):
                    block = {**CRITERION, "substeps_bins": count}
                    fit = self.fit(substeps_spec_raw(substeps), {**good_fit(), "validation": block})
                    self.assertEqual(fit.validation.substeps_bins, count)


class TestSense(FitCase):
    """A statistic's optional ``sense``: in the identity only when declared, refused naming
    ``statistics[i].sense`` otherwise, and :func:`sided`'s rule."""

    def with_sense(self, sense):
        raw = good_fit()
        raw["statistics"][1]["sense"] = sense
        return raw

    def test_known_good_the_sense_moves_the_identity_only_when_declared(self):
        """``upper`` and ``lower`` on the median give two more identities; the two-sided
        definition's document has no ``sense`` key, a sensed one has it on that statistic only."""
        base = self.fit(fit_spec_raw(), good_fit())
        upper = self.fit(fit_spec_raw(), self.with_sense("upper"))
        lower = self.fit(fit_spec_raw(), self.with_sense("lower"))
        self.assertEqual(len({base.identity, upper.identity, lower.identity}), 3)
        self.assertEqual([s.sense for s in base.statistics], ["two_sided"] * 3)
        self.assertEqual(upper.statistic("median").sense, "upper")
        entries = [base.identity_document["definition"]["statistics"]]
        entries.append(upper.identity_document["definition"]["statistics"])
        self.assertEqual(
            [["sense" in e for e in each] for each in entries],
            [[False, False, False], [False, True, False]],
        )
        self.assertEqual(entries[1][1]["sense"], "upper")

    def test_known_bad_another_sense_is_refused_naming_its_key(self):
        """``two_sided`` (the default, never declared), any other text, a boolean and a list."""
        for sense in ("two_sided", "Upper", "both", True, ["upper"]):
            with self.subTest(sense=sense):
                raw = good_fit()
                raw["statistics"][0]["sense"] = sense
                self.refused(raw, "statistics[0].sense")

    def test_known_bad_a_check_definition_refuses_another_sense(self):
        """A check definition takes the same key: ``lower`` moves its identity, ``middle`` is
        refused naming ``statistics[0].sense``."""
        mask = {"snapshots": [4, 3, 2]}
        base = self.check(rows_spec_raw(), check_raw(check_statistic("dens", TABLE_SUM, mask)))
        lower = self.check(
            rows_spec_raw(), check_raw(check_statistic("dens", TABLE_SUM, mask, sense="lower"))
        )
        self.assertEqual(
            (base.statistics[0].sense, lower.statistics[0].sense), ("two_sided", "lower")
        )
        self.assertNotEqual(base.identity, lower.identity)
        self.assertNotIn("sense", base.identity_document["definition"]["statistics"][0])
        bad = check_raw(check_statistic("dens", TABLE_SUM, mask, sense="middle"))
        path = self.write(bad, "check.yaml")
        with self.assertRaises(FitDefinitionError) as caught:
            load_check_definition(path, self.load(rows_spec_raw()))
        self.assertIn("statistics[0].sense", str(caught.exception))

    def test_known_good_sided(self):
        """Model minus target: ``upper`` keeps a positive difference and gives 0 at or below the
        target; ``lower`` mirrors it; two-sided returns every value bit for bit; NaN (no model
        value) stays NaN for every sense, never 0. Per-column senses apply column by column."""
        difference = np.array([-2.0, -0.0, 0.0, 1.5, np.nan, 1e-300, -np.inf, np.inf])
        upper = [0.0, 0.0, 0.0, 1.5, np.nan, 1e-300, 0.0, np.inf]
        lower = [-2.0, -0.0, 0.0, 0.0, np.nan, 0.0, -np.inf, 0.0]
        np.testing.assert_array_equal(sided(difference, "upper"), upper)
        np.testing.assert_array_equal(sided(difference, "lower"), lower)
        two_sided = sided(difference, "two_sided")
        self.assertEqual(two_sided.tobytes(), difference.tobytes())
        for sense in ("upper", "lower", "two_sided"):
            with self.subTest(sense=sense):
                self.assertTrue(math.isnan(sided(math.nan, sense)))
        rows = np.array([[-1.0, -1.0, -1.0], [2.0, 2.0, 2.0]])
        np.testing.assert_array_equal(
            sided(rows, ["upper", "lower", "two_sided"]), [[0.0, -1.0, -1.0], [2.0, 0.0, 2.0]]
        )


class TestAmbiguousCentre(TargetCase):
    def test_known_bad_a_centre_matching_two_bins_is_refused(self):
        """Edges [0, 1e-6, 2e-6, 3e-6] (an analytic target, so declared in model coordinates)
        have centres 5e-7, 1.5e-6 and 2.5e-6; the mask centre 1e-6 is within 1e-6 of the first
        two, so it names no single bin and is refused, naming both columns."""
        raw = analytic_spec_raw()
        raw["statistics"].append(
            {
                "name": "tiny",
                "kind": "mass_function",
                "property": "MassField",
                "snapshots": [4],
                "bins": {"edges": [0.0, 1e-6, 2e-6, 3e-6]},
                "target": analytic_target(),
            }
        )
        message = self.assert_fit_refused(
            raw,
            fit_raw(fit_statistic("tiny", ASSUMED, {"centres": [1e-6]})),
            "statistics[0].mask.centres[0]",
        )
        self.assertIn("'[0, 1e-06)'", message)
        self.assertIn("'[1e-06, 2e-06)'", message)
        fit = self.fit(raw, fit_raw(fit_statistic("tiny", ASSUMED, {"centres": [2.5e-6]})))
        self.assertEqual(fit.statistic("tiny").mask, ("[2e-06, 3e-06)",))


BAD_TARGET_SOURCE = """\
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Parsed:
    table_columns: dict = field(default_factory=dict)
    files: object = ()
    components: object = ()


class BadTarget:
    name = "bad_target"
    default = False

    def provides(self, target):
        return frozenset()

    def parse(self, entry, needs, definition, ctx):
        return Parsed(files=FILES, components=COMPONENTS)

    def model_coordinate(self, target, values, ctx):
        return tuple(values)

    def observed(self, target, target_columns, error_model):
        raise AssertionError("never reached")


def register(registry):
    registry.register_target_kind(BadTarget())
"""
"""A test target kind whose parsed target's ``files`` and ``components`` the test sets."""


class TestMalformedParsedTarget(TargetCase):
    def test_known_bad_files_and_components_shapes_are_refused(self):
        """files not (path, sha256) pairs, and components naming an unregistered component or
        an unknown type, are each refused as an ExtensionError naming the target kind's file."""
        good_hash = "0" * 64
        cases = [
            ("'observations/x.csv'", "()", "files"),
            ("(('observations/x.csv', 'abc'),)", "()", "files"),
            ("()", "(('target function', 'absent'),)", "'absent'"),
            ("()", "(('widget', 'constant_fraction'),)", "'widget'"),
            (f"(('observations/x.csv', '{good_hash}'),)", "[]", "components"),
        ]
        for files, components, name in cases:
            with self.subTest(files=files, components=components):
                source = BAD_TARGET_SOURCE.replace("FILES", files).replace("COMPONENTS", components)
                raw = analytic_spec_raw()
                raw["extensions"].append(self.write_extension("ext/bad_target.py", source))
                raw["statistics"][5] = fraction_statistic(target={"kind": "bad_target"})
                spec = self.load(raw)
                path = self.write(
                    fit_raw(fit_statistic("frac", ASSUMED, {"snapshots": [4]})), "fit.yaml"
                )
                with self.assertRaises(ExtensionError) as caught:
                    load_fit_definition(path, spec)
                message = str(caught.exception)
                self.assertTrue(
                    message.startswith(
                        f"{path}: statistics[0]: target kind 'bad_target' (ext/bad_target.py): "
                    ),
                    message,
                )
                self.assertIn(name, message)


MALFORMED_MODEL_SOURCE = """\
from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class Model:
    table_scale: None
    provenance: dict


class Malformed:
    name = "malformed"
    requires = REQUIRES
    scales = SCALES

    def parse(self, entry, target, ctx):
        return Model(None, {})

    def sigma(self, model, data, target_columns):
        return np.full(len(target_columns), 0.1)


def register(registry):
    registry.register_error_model(Malformed())
"""
"""A test error model whose ``requires`` and ``scales`` the test sets."""

TEXT_VALUE_TARGET_SOURCE = """\
from dataclasses import dataclass, field

from mimic_bench.component_contracts import Observed, ObservedColumn


@dataclass(frozen=True)
class Parsed:
    table_columns: dict = field(default_factory=dict)
    files: tuple = ()
    components: tuple = ()


class TextValue:
    name = "text_value"
    default = False

    def provides(self, target):
        return frozenset()

    def parse(self, entry, needs, definition, ctx):
        return Parsed()

    def model_coordinate(self, target, values, ctx):
        return tuple(values)

    def observed(self, target, target_columns, error_model):
        return Observed(
            tuple(ObservedColumn(c, "0.25", 0.05, {}, None) for c in target_columns), ()
        )


def register(registry):
    registry.register_target_kind(TextValue())
"""
"""A test target kind whose ``observed`` gives a string for a value."""


class TestMalformedComponents(TargetCase):
    """Contract-breaking components are refused as an ExtensionError naming them and their file,
    never a raw TypeError."""

    def test_known_bad_requires_or_scales_are_refused(self):
        cases = [
            ("'table_rows'", "frozenset({(None, 'linear')})", "requires"),
            ("frozenset({1})", "frozenset({(None, 'linear')})", "requires"),
            ("frozenset()", "frozenset({('linear',)})", "scales"),
            ("frozenset()", "[(None, 'linear')]", "scales"),
            ("frozenset()", "frozenset({(None, 2)})", "scales"),
        ]
        for requires, scales, attribute in cases:
            with self.subTest(requires=requires, scales=scales):
                source = MALFORMED_MODEL_SOURCE.replace("REQUIRES", requires).replace(
                    "SCALES", scales
                )
                raw = analytic_spec_raw()
                raw["extensions"].append(self.write_extension("ext/malformed.py", source))
                spec = self.load(raw)
                path = self.write(
                    fit_raw(fit_statistic("frac", {"kind": "malformed"}, {"snapshots": [4]})),
                    "fit.yaml",
                )
                with self.assertRaises(ExtensionError) as caught:
                    load_fit_definition(path, spec)
                message = str(caught.exception)
                self.assertTrue(
                    message.startswith(
                        f"{path}: statistics[0].error_model: error model 'malformed' "
                        "(ext/malformed.py): "
                    ),
                    message,
                )
                self.assertIn(attribute, message)

    def test_known_bad_a_non_numeric_observed_value_is_refused(self):
        raw = analytic_spec_raw()
        raw["extensions"].append(
            self.write_extension("ext/text_value.py", TEXT_VALUE_TARGET_SOURCE)
        )
        raw["statistics"][5] = fraction_statistic(target={"kind": "text_value"})
        spec = self.load(raw)
        path = self.write(fit_raw(fit_statistic("frac", ASSUMED, {"snapshots": [4]})), "fit.yaml")
        with self.assertRaises(ExtensionError) as caught:
            load_fit_definition(path, spec)
        message = str(caught.exception)
        self.assertTrue(
            message.startswith(
                f"{path}: statistics[0]: target kind 'text_value' (ext/text_value.py): "
            ),
            message,
        )
        self.assertIn("'snap004'", message)
        self.assertIn("'0.25'", message)


class TestCheckDefinition(FitCase):
    """Check definitions: held-back statistics only, every matched row its own point, never an
    objective (no weight, no cut)."""

    def good_check(self, **changes) -> dict:
        return check_raw(check_statistic("dens", TABLE_SUM, {"snapshots": [4, 3, 2]}, **changes))

    def assert_check_refused(self, spec_raw: dict, check: dict, key: str) -> str:
        """Assert ``check`` is refused, naming the check file first, then ``key``."""
        spec = self.load(spec_raw)
        path = self.write(check, "check.yaml")
        with self.assertRaises(FitDefinitionError) as caught:
            load_check_definition(path, spec)
        message = str(caught.exception)
        self.assertTrue(message.startswith(f"{path}: "), message)
        self.assertIn(key, message)
        return message

    def test_column_sigmas_give_each_row_wise_point_its_columns_entry(self):
        """A row-wise check asks the error model one column at a time: dens' five points take
        their snapshot's entry (0.1, then 0.2 three times, then 0.3), and an entry that is no
        column of the statistic is refused at load, naming its key."""
        sigmas = {"snap004": 0.1, "snap003": 0.2, "snap002": 0.3}
        model = {"kind": "column_sigmas", "sigmas": sigmas, "label": "x"}
        check = self.check(
            rows_spec_raw(), check_raw(check_statistic("dens", model, {"snapshots": [4, 3, 2]}))
        )
        self.assertEqual(
            [p.sigma for p in check.statistic("dens").points], [0.1, 0.2, 0.2, 0.2, 0.3]
        )
        model = {**model, "sigmas": {**sigmas, "snap009": 0.4}}
        self.assert_check_refused(
            rows_spec_raw(),
            check_raw(check_statistic("dens", model, {"snapshots": [4, 3, 2]})),
            "statistics[0].error_model.sigmas.snap009",
        )

    def test_known_good_every_row_kept_and_the_identity(self):
        """dens held back, snapshot 3 matched to rows 1, 2, 3: five points in column then row
        order (rows 0; 1, 2, 3; 4), values -1.9; -1.8, -1.7, -1.6; -1.3 and sigmas err_a + err_b
        0.08; 0.05, 0.06, 0.09; 0.11. The identity is stable, records every point and the code
        and table files a fit definition's records, and changes with a matched row's cell."""
        check = self.check(rows_spec_raw(), self.good_check(sigma_disc=0.02))
        self.assertIsInstance(check, CheckDefinition)
        dens = check.statistic("dens")
        self.assertTrue(dens.by_rows)
        self.assertEqual((dens.sigma_disc, dens.mask), (0.02, ("snap004", "snap003", "snap002")))
        self.assertEqual([p.value for p in dens.points], [-1.9, -1.8, -1.7, -1.6, -1.3])
        assert_approx([p.sigma for p in dens.points], [0.08, 0.05, 0.06, 0.09, 0.11])
        self.assertEqual([p.provenance["rows"] for p in dens.points], [[0], [1], [2], [3], [4]])
        self.assertEqual(dens.without_value, ())
        again = self.check(rows_spec_raw(), self.good_check(sigma_disc=0.02))
        self.assertEqual(again.identity, check.identity)
        document = check.identity_document
        self.assertEqual(len(document["observed"]["dens"]), 5)
        self.assertNotIn("weight", document["definition"]["statistics"][0])
        self.assertNotIn("implausibility_cut", document["definition"])
        self.assertEqual(
            sorted(document["code"]),
            sorted(code_digests(FIT)),
        )
        self.assertEqual(
            sorted(document["files"]),
            ["observations/fixdens_rows.csv", "observations/fixdens_rows.yaml"],
        )
        table = self.root / "observations" / "fixdens_rows.csv"
        text = table.read_text()
        table.write_text(text.replace("0.2,0.4,-1.7", "0.2,0.4,-1.71"))
        try:
            edited = self.check(rows_spec_raw(), self.good_check(sigma_disc=0.02))
        finally:
            table.write_text(text)
        self.assertNotEqual(edited.identity, check.identity)
        self.assertEqual(edited.statistic("dens").points[2].value, -1.71)

    def test_known_bad_a_fitted_statistic_is_refused(self):
        """A statistic that is not held back cannot enter a check definition (the converse of the
        fit definition's rule), nor can one without a target."""
        message = self.assert_check_refused(
            rows_spec_raw(held_back=False), self.good_check(), "statistics[0].name"
        )
        self.assertIn("'dens'", message)
        message = self.assert_check_refused(
            rows_spec_raw(),
            check_raw(
                check_statistic(
                    "mf", {"kind": "table_linear", "column": "sigma_phi"}, {"centres": [9.05]}
                )
            ),
            "statistics[0].name",
        )
        self.assertIn("'mf'", message)
        raw = rows_spec_raw()
        del raw["statistics"][4]["target"]
        raw["statistics"][4]["held_back"] = True
        message = self.assert_check_refused(
            raw,
            check_raw(check_statistic("mdens", ASSUMED, {"snapshots": [4]})),
            "statistics[0].name",
        )
        self.assertIn("'mdens'", message)

    def test_known_bad_a_weight_or_a_cut_is_refused(self):
        """No weight and no implausibility cut: a check definition is never an objective."""
        self.assert_check_refused(
            rows_spec_raw(), self.good_check(weight=1), "statistics[0].weight"
        )
        check = self.good_check()
        check["implausibility_cut"] = 3
        self.assert_check_refused(rows_spec_raw(), check, "implausibility_cut")

    def test_known_bad_a_validation_block_is_refused(self):
        check = {**self.good_check(), "validation": CRITERION}
        self.assert_check_refused(rows_spec_raw(), check, "validation:")

    def test_known_bad_a_fit_and_a_check_definition_are_not_interchangeable(self):
        """A fit definition's file is refused as a check definition (its weight), and a check
        definition's as a fit definition (a held-back statistic, no weight, no cut)."""
        fit = fit_raw(
            fit_statistic(
                "mf", {"kind": "table_linear", "column": "sigma_phi"}, {"centres": [9.05]}
            )
        )
        message = self.assert_check_refused(rows_spec_raw(), fit, "implausibility_cut")
        self.assertNotIn(".implausibility_cut", message)
        del fit["implausibility_cut"]
        self.assert_check_refused(rows_spec_raw(), fit, "statistics[0].weight")
        self.assert_fit_refused(rows_spec_raw(), self.good_check(), "implausibility_cut")

    def test_known_bad_a_masked_point_without_a_finite_sigma_is_refused(self):
        """Snapshot 3 matched to rows 1 and 5; row 5's err_b is empty, so its point's sigma is NaN:
        refused, naming the column and the row, though row 1's point is good."""
        message = self.assert_check_refused(
            rows_spec_raw(rows=(1, 5)), self.good_check(), "statistics[0].mask"
        )
        self.assertIn("'snap003'", message)
        self.assertIn("[5]", message)
        # Unmasked, the same column is not judged.
        check = self.check(
            rows_spec_raw(rows=(1, 5)),
            check_raw(check_statistic("dens", TABLE_SUM, {"snapshots": [4, 2]})),
        )
        self.assertEqual(len(check.statistic("dens").points), 2)


class TestModelRunFit(HandStoreCase):
    """A fit whose ``frac`` target is a stored run (``model_run``) with ``column_sigmas``: K0's
    ``frac`` is 0.3 at snapshot 4 (3 of 10, variance 0.021) and 0 at snapshot 3 (0 of 4), K1's 0.5
    (5 of 10, variance 0.025) and 1.0 (4 of 4)."""

    SIGMAS = {"kind": "column_sigmas", "sigmas": {"snap004": 0.05, "snap003": 0.1}, "label": "x"}

    def fit_of(self, run=K0, sigmas=SIGMAS, mask=(4,), **target):
        """The fit, read against the fixture spec with ``frac``'s target the run ``run`` (the spec
        file is rewritten in place, so the spec's store is the fixture's)."""
        self.spec_path.write_text(yaml.safe_dump(model_run_spec_raw(run, **target)))
        self.fit_path = self.write(
            fit_raw(fit_statistic("frac", sigmas, {"snapshots": list(mask)})), "fit.yaml"
        )
        return load_fit_definition(self.fit_path, load_calibration_spec(self.spec_path, self.root))

    def refused(self, run, **target) -> str:
        with self.assertRaises(FitDefinitionError) as caught:
            self.fit_of(run, **target)
        message = str(caught.exception)
        self.assertTrue(message.startswith(f"{self.fit_path}: "), message)
        return message

    def test_known_good_the_target_is_the_runs_own_values(self):
        """Masked at snapshot 4 only, the target is K0's 0.3 with sigma 0.05; both columns' values
        are kept for the unmasked information; the provenance names the run and the reducer set,
        not the store."""
        fit = self.fit_of()
        [masked] = fit.observed("frac")
        every = fit.statistic("frac").all_observed
        self.assertEqual(
            [(e.column.label, e.value, e.sigma) for e in every],
            [("snap004", 0.3, 0.05), ("snap003", 0.0, 0.1)],
        )
        self.assertEqual(masked, every[0])
        self.assertEqual(
            {key: value for key, value in masked.provenance.items() if key != "error_model"},
            {"target_kind": "model_run", "run": K0, "reducer_set_identity": self.identity},
        )
        self.assertNotIn(str(self.store), json.dumps(fit.identity_document))

    def test_the_identity_follows_the_values_and_sigmas_and_not_the_store_path(self):
        """The same on reload and for the same run read from a copy of the store named by
        ``store``; moved by K0's reduction values and by one sigma."""
        identity = self.fit_of().identity
        self.assertEqual(self.fit_of().identity, identity)
        copy = tmp_path(self) / "copy"
        shutil.copytree(self.store, copy)
        self.assertEqual(self.fit_of(store=str(copy)).identity, identity)
        moved = {**self.SIGMAS, "sigmas": {"snap004": 0.06, "snap003": 0.1}}
        self.assertNotEqual(self.fit_of(sigmas=moved).identity, identity)
        changed = stored_k0()
        changed["frac"]["satisfying"] = [4, 0]
        self.write_runs(k0=changed)
        self.assertNotEqual(self.fit_of().identity, identity)

    def test_a_run_that_failed_only_by_a_reduction_is_accepted(self):
        write_store_run(
            self.store,
            K4,
            [],
            stored_k0(),
            self.identity,
            status="failed",
            failed_reduction=OTHER_IDENTITY,
        )
        self.assertEqual(self.fit_of(K4).observed("frac")[0].value, 0.3)

    def test_known_bad_a_run_that_cannot_be_read_is_refused_naming_it(self):
        """Not stored, its latest attempt unverified or failed (not by a reduction), reduced only
        under another reducer set, and stored in another store than ``store`` names (or the
        spec's, when absent) each refuse."""
        other = tmp_path(self) / "other"
        write_store_run(other, K4, [], stored_k0(), self.identity)
        failed = f"{0xA5:064x}"
        write_store_run(self.store, failed, [], stored_k0(), self.identity, status="failed")
        cases = (
            ("9" * 64, {}),
            (K2, {}),
            (failed, {}),
            (K3, {}),
            (K4, {}),
            (K0, {"store": str(other)}),
        )
        for run, target in cases:
            with self.subTest(run=run, store=target):
                self.assertIn(run, self.refused(run, **target))

    def test_known_bad_a_masked_column_without_a_value_is_refused(self):
        """A run with no galaxy (N = 0) at snapshot 4 has no fraction there: NaN, refused when
        masked, naming the mask; unmasked, the fit loads."""
        empty = stored_k0()
        empty["frac"] = {"n": [0, 4], "satisfying": [0, 0]}
        write_store_run(self.store, K4, [], empty, self.identity)
        self.assertIn("statistics[0].mask", self.refused(K4))
        self.assertEqual(self.fit_of(K4, mask=(3,)).observed("frac")[0].value, 0.0)

    def test_scoring_never_reads_the_target_run_again(self):
        """Scoring K1 against K0's fit reads no run for the target, and replacing K0's reduction
        afterwards leaves the score and the unmasked columns' information as they were."""
        fit = self.fit_of()
        with StoreLock(self.store):
            run = run_columns(self.spec, self.store, K1, ["frac"])
        with mock.patch("mimic_bench.training.run_columns", side_effect=AssertionError) as read:
            before = score(fit, run)
            changed = stored_k0()
            changed["frac"]["satisfying"] = [4, 2]  # moves both the masked and the unmasked target
            self.write_runs(k0=changed)
            after = score(fit, run)
        read.assert_not_called()
        self.assertEqual(after.as_json(), before.as_json())
        self.assertEqual([c.label for c in after.unmasked], ["snap003"])
        reread = self.fit_of().statistic("frac").all_observed  # the control: a reload moves them
        self.assertEqual([e.value for e in reread], [0.4, 0.5])


def bhbm_observed(spec):
    """bhbm_z0's observed values under ``spec``, read through its target kind with an assumed
    error model."""
    statistic = next(s for s in spec.statistics if s.name == "bhbm_z0")
    kind = spec.registry.target_kind(statistic.target_kind)
    model = AssumedModel(0.1, "a test", None, {"assumed": True, "sigma": 0.1, "label": "t"})
    use = ErrorModelUse(
        "assumed", "mimic_bench.error_models", spec.registry.error_model("assumed"), model
    )
    return kind.observed(statistic.target, target_columns(statistic), use)


class TestShippedDefinitions(unittest.TestCase):
    """The shipped spec and the shipped Baldry and Driver fits."""

    @classmethod
    def setUpClass(cls):
        cls.spec = load_calibration_spec(REAL_SPEC, REPO_ROOT)

    def test_the_definitions_keep_their_identities_against_the_substeps_range_spec(self):
        """The shipped fits and check, unchanged, load against the spec that varies SubSteps with
        the identities and identity documents they have against the spec that holds it."""
        ranged = load_calibration_spec(SUBSTEPS_SPEC, REPO_ROOT)
        for loader, path in (
            (load_fit_definition, REAL_FIT),
            (load_fit_definition, REAL_DRIVER_FIT),
            (load_check_definition, REAL_CHECK),
        ):
            with self.subTest(path=path.name):
                held, varied = loader(path, self.spec), loader(path, ranged)
                self.assertEqual(varied.identity, held.identity)
                self.assertEqual(varied.identity_document, held.identity_document)

    def test_the_substeps_range_specs_held_out_set_meets_the_fits_limit_as_stated(self):
        """The chances the range spec's comment states: with n = 512 held-out runs and a
        false_exclusion_max of 0.075, at most 38 may be falsely excluded, and an emulator whose
        true fraction is p meets that with the binomial probability of at most 38 in 512, which is
        0.99, 0.35 and 0.03 for p of 0.05, 0.08 and 0.10."""
        ranged = load_calibration_spec(SUBSTEPS_SPEC, REPO_ROOT)
        runs = next(entry.size for entry in ranged.design.sets if entry.name == "validation")
        for path in (REAL_FIT, REAL_DRIVER_FIT):
            limit = load_fit_definition(path, ranged).validation.false_exclusion_max
            most = max(count for count in range(runs + 1) if count / runs <= limit)
            self.assertEqual((runs, most), (512, 38))
        for fraction, stated in ((0.05, 0.99), (0.08, 0.35), (0.10, 0.03)):
            chance = sum(
                math.comb(runs, k) * fraction**k * (1 - fraction) ** (runs - k)
                for k in range(most + 1)
            )
            self.assertEqual(round(chance, 2), stated, fraction)

    def test_the_sage26_fits_state_their_held_out_sets_numbers(self):
        """The numbers in the comment above the sage26 fits' ``validation``, for the spec's 512
        held-out runs. SubSteps rounds a draw over [0.5, 200.5) in log10, so the least-filled of
        four bins expects 512 log10(53.5 / 14.5) / log10(200.5 / 0.5) = 111.6 runs (15 to 53
        substeps). An exact emulator's coverage 0.9545 over 111 runs has the binomial standard
        deviation 0.020, and 0.88 lies 3.8 of those below. The limit 0.05 allows 25 false exclusions
        and 0.075 allows 38: a true fraction of 0.05 exceeds them with probability 0.50 and 0.01,
        and a true fraction of 0.08 stays within 38 with probability 0.35."""
        spec = load_calibration_spec(SAGE26_SPEC, REPO_ROOT)
        runs = next(entry.size for entry in spec.design.sets if entry.name == "validation")
        self.assertEqual((runs, spec.substeps.range), (512, (1, 200)))
        edges = [0.5, 3.5, 14.5, 53.5, 200.5]  # integers 1-3, 4-14, 15-53 and 54-200
        for integer, unit_edge in ((3, 0.25), (14, 0.5), (53, 0.75)):
            self.assertLess(math.log(integer, 200), unit_edge)
            self.assertGreater(math.log(integer + 1, 200), unit_edge)
        shares = [math.log(b / a, edges[-1] / edges[0]) for a, b in pairwise(edges)]
        smallest = math.floor(runs * min(shares))
        spread = math.sqrt(0.9545 * (1 - 0.9545) / smallest)

        def at_most(count, fraction):
            return sum(
                math.comb(runs, k) * fraction**k * (1 - fraction) ** (runs - k)
                for k in range(count + 1)
            )

        self.assertEqual((smallest, round(spread, 3)), (111, 0.020))
        for path, columns, pairs in zip(SAGE26_FITS, (23, 9), ("2,600", "1,000"), strict=True):
            with self.subTest(path=path.name):
                fit = load_fit_definition(path, spec)
                block = fit.validation
                self.assertEqual(len(fit.statistics[0].mask), columns)
                self.assertEqual(round(columns * smallest, -2), int(pairs.replace(",", "")))
                self.assertEqual(round((0.9545 - block.coverage_min) / spread, 1), 3.8)
                most = math.floor(runs * block.false_exclusion_max)
                self.assertEqual((math.floor(runs * 0.05), most), (25, 38))
                self.assertEqual(round(1 - at_most(25, 0.05), 2), 0.50)
                self.assertEqual(round(1 - at_most(38, 0.05), 2), 0.01)
                self.assertEqual(round(at_most(38, 0.08), 2), 0.35)
                words = " ".join(path.read_text().replace("#", " ").split())
                for stated in (
                    f"{columns} columns on 512",
                    "at least about 111 runs each",
                    f"{columns} columns give up to about {pairs} pairs",
                    "standard deviation is about 0.020",
                    "0.88 lies about 3.8 of those below it",
                    "more than 25 (the most that 0.05 allows) about half the time",
                    "more than 38 (the most that 0.075 allows) about once in 100",
                    "0.08 excludes at most 38 about 35 times in 100",
                ):
                    self.assertIn(stated, words)

    def test_the_held_back_statistics_are_marked(self):
        held = [s.name for s in self.spec.statistics if s.held_back]
        self.assertEqual(held, ["bhbm_z0", "sfrd", "smf_z1p25", "smf_z2p25"])

    def test_no_held_back_statistic_can_enter_a_fit(self):
        for name in ("bhbm_z0", "sfrd", "smf_z1p25", "smf_z2p25"):
            with self.subTest(name=name):
                path = tmp_path(self) / "fit.yaml"
                path.write_text(
                    "name: held\nstatistics:\n"
                    f"  - {{name: {name}, weight: 1, sigma_disc: 0, mask: {{columns: [x]}},\n"
                    "     error_model: {kind: assumed, sigma: 0.1, label: x}}\n"
                    "implausibility_cut: 3\n"
                )
                with self.assertRaises(FitDefinitionError) as caught:
                    load_fit_definition(path, self.spec)
                message = str(caught.exception)
                self.assertTrue(message.startswith(f"{path}: statistics[0].name: "), message)
                self.assertIn(repr(name), message)

    def test_the_baldry_fit_definition_loads(self):
        """smf_z0 alone, its 23 bins with declared centres 9.05 to 11.25 (9.0 <= log10 M < 11.3),
        labelled [9, 9.1) to [11.2, 11.3). Bin [10, 10.1) is Baldry's row 30: phi 0.0058246 and its
        Poisson error 0.00012380 per Mpc^3 per dex at H0 = 70, so
        log10(0.0058246 x (0.73 / 0.7)^3) = -2.180059 and 0.00012380 / (0.0058246 ln 10) =
        0.0092308 (the h factor cancels). Its sigma_disc is the declared 0.032638, its validation
        block the manual's starting thresholds but a false_exclusion_max of 0.075, with four
        SubSteps bins, and its wave_stop_change 0.1."""
        fit = load_fit_definition(REAL_FIT, self.spec)
        self.assertEqual(fit.name, "sage16-fit-core")
        self.assertEqual(fit.implausibility_cut, 3.0)
        self.assertEqual([s.name for s in fit.statistics], ["smf_z0"])
        labels = [e.column.label for e in fit.observed("smf_z0")]
        self.assertEqual(len(labels), 23)
        self.assertEqual(labels[0], "[9, 9.1)")
        self.assertEqual(labels[-1], "[11.2, 11.3)")
        smf = {e.column.label: e for e in fit.observed("smf_z0")}
        assert_approx(smf["[10, 10.1)"].value, math.log10(0.0058246 * (0.73 / 0.7) ** 3))
        assert_approx(smf["[10, 10.1)"].sigma, 0.00012380 / (0.0058246 * LN10))
        self.assertEqual(fit.statistics[0].sigma_disc, 0.032638)
        self.assertEqual(fit.validation, ValidationBlock(0.88, 0.075, 1.3, 200, None, 4))
        self.assertEqual(fit.wave_stop_change, 0.1)

    def test_the_driver_fit_definition_loads(self):
        """smf_z0_driver alone, its 9 bins lying wholly inside the core fit's mass range
        9.0 <= log10 M < 11.3, with declared centres 9.125 to 11.125, labelled [9, 9.25) to
        [11, 11.25). Bin [10, 10.25) is Driver's row 7 (log10_mass 10.125): log10_phi -2.274 at
        H0 = 70, so
        -2.274 + 3 log10(0.73 / 0.7) = -2.274 + 0.054674 = -2.219326, and its err_log10_phi 0.009,
        a log10 error the conversion leaves unchanged (the h factor cancels). Its sigma_disc is the
        declared 0.032657, its validation block the manual's starting thresholds but a
        false_exclusion_max of 0.075, with four SubSteps bins, and its wave_stop_change 0.1."""
        fit = load_fit_definition(REAL_DRIVER_FIT, self.spec)
        self.assertEqual(fit.name, "sage16-fit-driver")
        self.assertEqual(fit.implausibility_cut, 3.0)
        self.assertEqual([s.name for s in fit.statistics], ["smf_z0_driver"])
        labels = [e.column.label for e in fit.observed("smf_z0_driver")]
        self.assertEqual(len(labels), 9)
        self.assertEqual(labels[0], "[9, 9.25)")
        self.assertEqual(labels[-1], "[11, 11.25)")
        smf = {e.column.label: e for e in fit.observed("smf_z0_driver")}
        assert_approx(smf["[10, 10.25)"].value, -2.274 + 3 * math.log10(0.73 / 0.7))
        assert_approx(smf["[10, 10.25)"].sigma, 0.009)
        self.assertEqual(fit.statistics[0].sigma_disc, 0.032657)
        self.assertEqual(fit.validation, ValidationBlock(0.88, 0.075, 1.3, 200, None, 4))
        self.assertEqual(fit.wave_stop_change, 0.1)

    def test_the_sfrd_target_is_read_through_its_target_kind(self):
        """sfrd at snapshot 48 is the Driver row 6: -1.73 + log10(0.73 / 0.7) = -1.711775, with its
        three log errors (Poisson, cosmic variance, AGN classification) added linearly,
        0.01 + 0.09 + 0.03 = 0.13. The spec declares those error columns and no error model, so
        the table_sum model over them is built here as ``TableSum.parse`` builds it, and the
        column is read from the table target through its target kind."""
        statistic = next(s for s in self.spec.statistics if s.name == "sfrd")
        kind = self.spec.registry.target_kind(statistic.target_kind)
        columns = ("err_poisson", "err_cosmic_variance", "err_agn")
        model = TableErrorModel(
            columns,
            "log10",
            "log10",
            {"columns": list(columns), "rule": "summable log10 error components, added linearly"},
        )
        use = ErrorModelUse(
            "table_sum",
            "mimic_bench.error_models",
            self.spec.registry.error_model("table_sum"),
            model,
        )
        observed = kind.observed(statistic.target, target_columns(statistic), use)
        entry = next(e for e in observed.columns if e.column.label == "snap048")
        assert_approx(entry.value, -1.73 + math.log10(0.73 / 0.7), rel_tol=1e-12)
        assert_approx(entry.sigma, 0.01 + 0.09 + 0.03, rel_tol=1e-12)

    def test_known_good_a_bhbm_bin_by_hand(self):
        """bhbm_z0's bin [9.5, 10), read from the table target through its target kind: its
        conversions are ``none``, so the observed value is the raw median of log10_mbh over the
        table's objects whose log10_msph lies in the bin. The bins are half-open, [lo, hi) (the
        last, [11, 11.5], closed), as ``mimic_observations.binned_median`` takes the median and the
        target kind assigns rows (``reducers._bin_index``); no log10_msph in the table is 9.5 or
        10.0, so no value lies on either edge. From observations/bhbm_davis19_sahu19.csv, the 20
        rows asserted below:

            log10_msph 9.89 9.63 9.90 9.96 9.90 9.76 9.98 9.92 9.81 9.74
                       9.89 9.55 9.86 9.67 9.94 9.89 9.91 9.77 9.87 9.97
            log10_mbh  7.26 6.49 6.51 6.60 6.33 7.00 6.97 6.38 6.89 6.95
                       6.78 6.07 7.02 7.63 8.65 6.84 7.84 7.28 7.15 7.36

        Twenty objects (at least min_count 10); the tenth and eleventh of the sorted log10_mbh are
        6.95 and 6.97, so the median is 6.96. A median and its rows do not depend on the error
        model, so an assumed one is given and no sigma is asserted."""
        observed = bhbm_observed(self.spec)
        entry = next(e for e in observed.columns if e.column.label == "[9.5, 10)")
        assert_approx(entry.value, 6.96, rel_tol=1e-12)
        rows = [1, 2, 3, 4, 5, 7, 13, 17, 19, 21, 29, 30, 36, 55, 56, 58, 60, 64, 66, 68]
        self.assertEqual(entry.provenance["rows"], rows)
        self.assertIsNone(entry.note)

    def test_known_bad_the_bhbm_bin_shifted_by_one_width(self):
        """The shipped spec with bhbm_z0's edges shifted by one bin width (0.5), its first bin read
        from the table target through its target kind: the shifted [9.5, 10), [10, 10.5). It holds
        27 objects, not 20 (rows 0, 6, 8, 11, ..., 79), and its median, 7.68, is not 6.96."""
        raw = yaml.safe_load(REAL_SPEC.read_text())
        bhbm = next(entry for entry in raw["statistics"] if entry["name"] == "bhbm_z0")
        bhbm["bins"]["edges"] = [edge + 0.5 for edge in bhbm["bins"]["edges"]]
        spec_path = tmp_path(self) / "spec.yaml"
        spec_path.write_text(yaml.safe_dump(raw, sort_keys=False))
        spec = load_calibration_spec(spec_path, REPO_ROOT)
        observed = bhbm_observed(spec)
        entry = observed.columns[0]
        self.assertEqual(entry.column.label, "[10, 10.5)")
        self.assertEqual(len(entry.provenance["rows"]), 27)
        self.assertEqual(entry.provenance["rows"][:4], [0, 6, 8, 11])
        assert_approx(entry.value, 7.68, rel_tol=1e-12)
        self.assertFalse(math.isclose(entry.value, 6.96, rel_tol=1e-6))

    def test_the_check_definition_loads(self):
        """The held-back statistics, every column with a target masked: smf_z1p25's 24 bins,
        smf_z2p25's 13, sfrd's seven snapshots and bhbm_z0's four bins, each with its declared
        sigma_disc. smf_z1p25 bin [9.972, 10.0705) (declared edges, in the table's coordinates) is
        Muzzin's z_low 1.0 row at log10 M 10.021: log10_phi -2.540, converted to h = 0.73 by
        + 3 log10(0.73 / 0.7) = -2.485326, errors +0.026 / -0.028 (dex, unconverted), so sigma
        max(0.026, 0.028) = 0.028. sfrd snapshot 48 is the Driver row 6: -1.73 + log10(0.73 / 0.7)
        = -1.711775, with its three log errors (Poisson, cosmic variance, AGN classification)
        added linearly, 0.01 + 0.09 + 0.03 = 0.13. bhbm_z0 bin [9.5, 10) is the median of the 20
        rows :meth:`test_known_good_a_bhbm_bin_by_hand` lists, 6.96."""
        check = load_check_definition(REAL_CHECK, self.spec)
        self.assertEqual(
            [s.name for s in check.statistics], ["smf_z1p25", "smf_z2p25", "sfrd", "bhbm_z0"]
        )
        counts = {s.name: len(s.points) for s in check.statistics}
        self.assertEqual(counts, {"smf_z1p25": 24, "smf_z2p25": 13, "sfrd": 7, "bhbm_z0": 4})
        self.assertTrue(all(s.by_rows and not s.without_value for s in check.statistics))
        self.assertEqual(
            {s.name: s.sigma_disc for s in check.statistics},
            {"smf_z1p25": 0.060957, "smf_z2p25": 0.128389, "sfrd": 0.039639, "bhbm_z0": 0.0},
        )
        smf = {p.column.label: p for p in check.statistic("smf_z1p25").points}
        assert_approx(smf["[9.972, 10.0705)"].value, -2.540 + 3 * math.log10(0.73 / 0.7))
        self.assertEqual(smf["[9.972, 10.0705)"].sigma, 0.028)
        sfrd = [p for p in check.statistic("sfrd").points if p.column.label == "snap048"]
        self.assertEqual(len(sfrd), 1)
        assert_approx(sfrd[0].value, -1.73 + math.log10(0.73 / 0.7), rel_tol=1e-12)
        assert_approx(sfrd[0].sigma, 0.01 + 0.09 + 0.03, rel_tol=1e-12)
        bhbm = [p for p in check.statistic("bhbm_z0").points if p.column.label == "[9.5, 10)"]
        self.assertEqual(len(bhbm), 1)
        assert_approx(bhbm[0].value, 6.96, rel_tol=1e-12)
        model = check.statistic("smf_z1p25").error_model
        self.assertEqual(model.name, "table_log_asymmetric")
        provenance = model.provenance
        self.assertEqual(
            (provenance["low"], provenance["high"]), ("err_low_log10_phi", "err_up_log10_phi")
        )
        self.assertNotIn("assumed", provenance)

    def test_known_bad_the_table_error_model_needs_the_declared_columns(self):
        """Known-bad: the shipped spec with the smf_z1p25 target's err_low and err_high (and their
        conversions) removed leaves the shipped check definition's table error model nothing to
        read, so the check definition is refused naming the column."""
        raw = yaml.safe_load(REAL_SPEC.read_text())
        muzzin = next(entry for entry in raw["statistics"] if entry["name"] == "smf_z1p25")
        for role in ("err_low", "err_high"):
            del muzzin["target"][role]
            del muzzin["target"]["conversion"][role]
        path = tmp_path(self) / "spec.yaml"
        path.write_text(yaml.safe_dump(raw, sort_keys=False))
        spec = load_calibration_spec(path, REPO_ROOT)
        with self.assertRaises(FitDefinitionError) as caught:
            load_check_definition(REAL_CHECK, spec)
        message = str(caught.exception)
        self.assertTrue(message.startswith(f"{REAL_CHECK}: statistics[0].error_model"), message)
        self.assertIn("err_low_log10_phi", message)


if __name__ == "__main__":
    unittest.main()
