"""The fit-definition loader: a known-good definition on fixture tables, value by value, and one
known-bad case per refusal, each naming the file and the dotted key.

The fixture spec is ``test_reduction``'s, with its binned median compared with the objects of
``fixobjects`` (min_count 3), its rate density with ``fixdens_err`` (two summable error columns),
its second mass function held back and its mass density without a target. The identity is shown to
be stable, and to change with a table's bytes, its sidecar's, the spec's target block and the
definition itself. The optional ``validation`` block and ``wave_stop_change`` parse, enter the
identity only when declared, and are refused naming their key when malformed. The shipped
``specs/sage16-fit-core.yaml`` loads against the shipped spec, and the shipped spec's three
held-back statistics cannot enter a fit.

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
from unittest import mock

import numpy as np
import yaml

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from common import BENCH_DIR, REPO_ROOT, assert_approx, tmp_path, write_store_run  # noqa: E402
from mimic_bench.calibration_spec import load_calibration_spec  # noqa: E402
from mimic_bench.code_versions import FIT, code_digests  # noqa: E402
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
from test_calibration_spec import none_conversion, sidecar  # noqa: E402
from test_extensions import fraction_statistic  # noqa: E402
from test_reduction import fixture_spec_raw  # noqa: E402
from test_target_kinds import (  # noqa: E402
    ASSUMED,
    TABLE_SUM,
    TargetCase,
    analytic_spec_raw,
    analytic_target,
    check_raw,
    check_statistic,
    fit_raw,
    fit_statistic,
    model_run_spec_raw,
    rows_spec_raw,
)
from test_training import K0, K1, K2, K3, K4, OTHER_IDENTITY, StoreCase, stored_k0  # noqa: E402

H3 = 0.73**3
"""h^3 = 0.389017: the fixture mf's phi and sigma_phi are converted by it."""

LN10 = math.log(10.0)
"""ln 10."""

REAL_SPEC = BENCH_DIR / "specs" / "sage16-calibration.yaml"
"""The shipped sage16 calibration spec."""

REAL_FIT = BENCH_DIR / "specs" / "sage16-fit-core.yaml"
"""The shipped provisional fit definition."""

REAL_CHECK = BENCH_DIR / "specs" / "sage16-check-heldback.yaml"
"""The shipped provisional check definition of the held-back statistics."""

BOOTSTRAP = {"kind": "bootstrap_median", "n_boot": 200, "seed": 7}
"""The binned median's error model."""


def fit_spec_raw() -> dict:
    """The fixture spec for fits: mf (fixmf, converted), multi (held back), median (fixobjects,
    min_count 3), dens (fixdens_err with err_a and err_b) and mdens (no target)."""
    raw = fixture_spec_raw()
    statistics = raw["statistics"]
    statistics[1]["held_back"] = True
    statistics[2]["min_count"] = 3
    statistics[2]["target"]["table"] = "fixobjects"
    dens = statistics[3]["target"]
    dens.update(table="fixdens_err", y="log10_rho")
    dens["columns"] = {
        "err_a": none_conversion("summable", "log10"),
        "err_b": none_conversion("summable", "log10"),
    }
    del statistics[4]["target"]
    return raw


def good_fit() -> dict:
    """The known-good fit definition on :func:`fit_spec_raw`."""
    return fit_raw(
        fit_statistic(
            "mf",
            {"kind": "table_linear", "column": "sigma_phi"},
            {"centres": [9.05, 9.15]},
            weight=2,
            sigma_disc=0.05,
        ),
        fit_statistic("median", BOOTSTRAP, {"columns": ["[9, 10)"]}),
        fit_statistic(
            "dens", {"kind": "table_sum", "columns": ["err_a", "err_b"]}, {"snapshots": [3, 4, 2]}
        ),
    )


class FitCase(TargetCase):
    """TargetCase with a table of gaps (an empty and a negative error) written in."""

    def setUp(self):
        super().setUp()
        meta = sidecar(
            [
                ("log10_mass", "number", "not stated", "true"),
                ("log10_phi", "number", "not stated", "true"),
                ("err_log", "number", "not stated", "true"),
            ]
        )
        rows = "log10_mass,log10_phi,err_log\n9.05,-2.0,-0.1\n9.15,-2.2,\n9.25,-2.5,0.1\n"
        (self.root / "observations" / "fixgaps.yaml").write_text(meta)
        (self.root / "observations" / "fixgaps.csv").write_text(rows)

    def refused(self, fit: dict, key: str, *fragments: str, spec_raw: dict | None = None) -> str:
        return self.assert_fit_refused(spec_raw or fit_spec_raw(), fit, key, *fragments)


class TestKnownGood(FitCase):
    """The known-good definition, value by value."""

    def setUp(self):
        super().setUp()
        self.definition = self.fit(fit_spec_raw(), good_fit())

    def test_the_definition(self):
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
        """log10(phi h^3): log10(0.02 x 0.389017) = -2.10902 and log10(0.01 x 0.389017) =
        -2.41005; sigma_phi / (phi ln 10) = 0.1 / ln 10 = 0.0434294 in both (h^3 cancels)."""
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

    def test_top_level_keys(self):
        fit = good_fit()
        fit["extra"] = 1
        self.refused(fit, "extra: unknown key")
        fit = good_fit()
        del fit["implausibility_cut"]
        self.refused(fit, "implausibility_cut: required key is missing")
        fit = good_fit()
        fit["statistics"] = []
        self.refused(fit, "statistics: must not be empty")
        for cut in (0, -3, "3"):
            with self.subTest(cut=cut):
                fit = good_fit()
                fit["implausibility_cut"] = cut
                self.refused(fit, "implausibility_cut")

    def test_a_repeated_key_or_a_non_mapping(self):
        spec = self.load(fit_spec_raw())
        for text, fragment in (
            ("name: a\nname: b\nstatistics: []\nimplausibility_cut: 3\n", "name: key is repeated"),
            ("- a list\n", "expected a mapping"),
        ):
            with self.subTest(text=text):
                path = tmp_path(self) / "fit.yaml"
                path.write_text(text)
                with self.assertRaises(FitDefinitionError) as caught:
                    load_fit_definition(path, spec)
                self.assertTrue(str(caught.exception).startswith(f"{path}: "))
                self.assertIn(fragment, str(caught.exception))

    def test_statistic_names(self):
        self.refused(self.changed(0, name="absent"), "statistics[0].name", "'absent' is not a")
        self.refused(self.changed(0, name="multi"), "statistics[0].name", "'multi' is held back")
        self.refused(self.changed(0, name="mdens"), "statistics[0].name", "'mdens' has no target")
        self.refused(self.changed(1, name="mf"), "statistics[1].name", "'mf' is repeated")
        fit = good_fit()
        fit["statistics"][0]["extra"] = 1
        self.refused(fit, "statistics[0].extra: unknown key")

    def test_weight_and_sigma_disc(self):
        for weight in (0, -1):
            with self.subTest(weight=weight):
                self.refused(
                    self.changed(0, weight=weight), "statistics[0].weight: must be positive"
                )
        self.refused(self.changed(0, weight=True), "statistics[0].weight: expected a finite number")
        self.refused(self.changed(0, sigma_disc=-0.1), "statistics[0].sigma_disc: must not be")

    def test_error_models(self):
        self.refused(
            self.changed(0, error_model={"kind": "no_such_model"}),
            "statistics[0].error_model.kind: must be one of table_linear",
        )
        self.refused(
            self.changed(0, error_model={"column": "sigma_phi"}),
            "statistics[0].error_model.kind: required key is missing",
        )
        self.refused(
            self.changed(0, error_model={"kind": "assumed", "sigma": 0.1}),
            "statistics[0].error_model.label: required key is missing",
        )
        self.refused(
            self.changed(0, error_model={"kind": "table_linear", "column": "sigma_phi", "x": 1}),
            "statistics[0].error_model.x: unknown key",
        )

    def test_masks(self):
        cases = [
            ({"columns": ["[9, 9.3)"]}, "mask.columns[0]", "no column '[9, 9.3)'"),
            (
                {"centres": [9.05 + 2 * CENTRE_TOLERANCE]},
                "mask.centres[0]",
                "no bin has the declared centre",
            ),
            ({"snapshots": [4]}, "mask.snapshots[0]", "columns are bins, not snapshots"),
            ({"centres": [9.05, 9.05]}, "mask.centres[1]", "a second time"),
            ({"columns": []}, "mask.columns: must not be empty", ""),
            ({"centres": [9.05], "columns": ["[9, 9.1)"]}, "mask: give exactly one of", ""),
            ({"rows": [0]}, "mask.rows: unknown key", ""),
        ]
        for mask, key, fragment in cases:
            with self.subTest(mask=mask):
                self.refused(self.changed(0, mask=mask), f"statistics[0].{key}", fragment)
        self.refused(
            self.changed(2, mask={"centres": [0.5]}),
            "statistics[2].mask.centres[0]",
            "columns are snapshots, not bins",
        )
        self.refused(
            self.changed(2, mask={"snapshots": [1]}),
            "statistics[2].mask.snapshots[0]",
            "no snapshot 1",
        )

    def test_a_missing_or_negative_table_error(self):
        """fixgaps' err_log is empty at row 1 (NaN) and negative at row 0: each masked column is
        refused, naming it; row 2's 0.1 is accepted."""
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
        self.refused(
            fit_raw(fit_statistic("mf", model, {"centres": [9.15]})),
            "statistics[0].mask",
            "column '[9.1, 9.2)' of statistic 'mf' has the sigma nan",
            spec_raw=raw,
        )
        self.refused(
            fit_raw(fit_statistic("mf", model, {"centres": [9.05]})),
            "statistics[0].mask",
            "column '[9, 9.1)' of statistic 'mf' has the sigma -0.1",
            spec_raw=raw,
        )
        fit = self.fit(raw, fit_raw(fit_statistic("mf", model, {"centres": [9.25]})))
        self.assertEqual([e.sigma for e in fit.observed("mf")], [0.1])


CRITERION = {"coverage_min": 0.9, "false_exclusion_max": 0.05, "sharpness_max": 1.3, "min_runs": 50}
"""A complete validation block."""


class TestValidationBlock(FitCase):
    """The optional ``validation`` block and ``wave_stop_change``: parsed, in the identity only when
    declared, and refused naming the key at fault."""

    def test_known_good_each_key_parses_and_moves_the_identity(self):
        """The block and ``wave_stop_change`` each give another identity whose document holds
        them; a definition with neither holds neither key."""
        base = self.fit(fit_spec_raw(), good_fit())
        self.assertIsNone(base.validation)
        self.assertIsNone(base.wave_stop_change)
        self.assertNotIn("validation", base.identity_document["definition"])
        self.assertNotIn("wave_stop_change", base.identity_document["definition"])
        judged = self.fit(fit_spec_raw(), {**good_fit(), "validation": CRITERION})
        self.assertEqual(judged.validation, ValidationBlock(0.9, 0.05, 1.3, 50))
        self.assertEqual(judged.identity_document["definition"]["validation"], CRITERION)
        stopping = self.fit(fit_spec_raw(), {**good_fit(), "wave_stop_change": 0.1})
        self.assertEqual(stopping.wave_stop_change, 0.1)
        self.assertNotIn("validation", stopping.identity_document["definition"])
        self.assertEqual(stopping.identity_document["definition"]["wave_stop_change"], 0.1)
        identities = {base.identity, judged.identity, stopping.identity}
        self.assertEqual(len(identities), 3)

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
        ):
            cases.append(({**CRITERION, key: value}, key))
        cases += [({**CRITERION, key: True}, key) for key in CRITERION]
        for block, key in cases:
            with self.subTest(block=block):
                self.refused({**good_fit(), "validation": block}, f"validation.{key}")
        self.refused({**good_fit(), "validation": [0.9]}, "validation")
        edges = {**CRITERION, "coverage_min": 1, "false_exclusion_max": 0, "min_runs": 1}
        self.assertEqual(
            self.fit(fit_spec_raw(), {**good_fit(), "validation": edges}).validation,
            ValidationBlock(1.0, 0.0, 1.3, 1),
        )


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
        self.assert_fit_refused(
            raw,
            fit_raw(fit_statistic("tiny", ASSUMED, {"centres": [1e-6]})),
            "statistics[0].mask.centres[0]",
            "matches the declared centres of '[0, 1e-06)' and '[1e-06, 2e-06)'",
        )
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
            ("'observations/x.csv'", "()", "files is 'observations/x.csv'"),
            ("(('observations/x.csv', 'abc'),)", "()", "not a tuple of (path, sha256) pairs"),
            ("()", "(('target function', 'absent'),)", "components is (('target function'"),
            ("()", "(('widget', 'constant_fraction'),)", "the spec's registry holds"),
            (f"(('observations/x.csv', '{good_hash}'),)", "[]", "components is []"),
        ]
        for files, components, fragment in cases:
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
                self.assertIn(fragment, message)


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
            ("'table_rows'", "frozenset({(None, 'linear')})", "requires is 'table_rows'"),
            ("frozenset({1})", "frozenset({(None, 'linear')})", "not a set of capability names"),
            ("frozenset()", "frozenset({('linear',)})", "scales is frozenset({('linear',)})"),
            ("frozenset()", "[(None, 'linear')]", "string pairs"),
            ("frozenset()", "frozenset({(None, 2)})", "string pairs"),
        ]
        for requires, scales, fragment in cases:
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
                self.assertIn(fragment, message)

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
        self.assertIn("gave column 'snap004' the value '0.25' and sigma 0.05", message)
        self.assertIn("both must be real numbers", message)


class TestCheckDefinition(FitCase):
    """Check definitions: held-back statistics only, every matched row its own point, never an
    objective (no weight, no cut)."""

    def good_check(self, **changes) -> dict:
        return check_raw(check_statistic("dens", TABLE_SUM, {"snapshots": [4, 3, 2]}, **changes))

    def assert_check_refused(self, spec_raw: dict, check: dict, *fragments: str) -> str:
        spec = self.load(spec_raw)
        path = self.write(check, "check.yaml")
        with self.assertRaises(FitDefinitionError) as caught:
            load_check_definition(path, spec)
        message = str(caught.exception)
        self.assertTrue(message.startswith(f"{path}: "), message)
        for fragment in fragments:
            self.assertIn(fragment, message)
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
        self.assert_check_refused(
            rows_spec_raw(held_back=False),
            self.good_check(),
            "statistics[0].name: statistic 'dens' is not held back",
            "cannot enter a check definition",
        )
        self.assert_check_refused(
            rows_spec_raw(),
            check_raw(
                check_statistic(
                    "mf", {"kind": "table_linear", "column": "sigma_phi"}, {"centres": [9.05]}
                )
            ),
            "statistics[0].name: statistic 'mf' is not held back",
        )
        raw = rows_spec_raw()
        del raw["statistics"][4]["target"]
        raw["statistics"][4]["held_back"] = True
        self.assert_check_refused(
            raw,
            check_raw(check_statistic("mdens", ASSUMED, {"snapshots": [4]})),
            "'mdens' has no target, so it cannot enter a check definition",
        )

    def test_known_bad_a_weight_or_a_cut_is_refused(self):
        """No weight and no implausibility cut: a check definition is never an objective."""
        self.assert_check_refused(
            rows_spec_raw(),
            self.good_check(weight=1),
            "statistics[0].weight: a check definition takes no weight",
            "never an objective",
        )
        check = self.good_check()
        check["implausibility_cut"] = 3
        self.assert_check_refused(
            rows_spec_raw(), check, "implausibility_cut: a check definition takes no"
        )

    def test_known_bad_a_validation_block_is_refused(self):
        check = {**self.good_check(), "validation": CRITERION}
        self.assert_check_refused(rows_spec_raw(), check, "validation: unknown key")

    def test_known_bad_a_fit_and_a_check_definition_are_not_interchangeable(self):
        """A fit definition's file is refused as a check definition (its weight), and a check
        definition's as a fit definition (a held-back statistic, no weight, no cut)."""
        fit = fit_raw(
            fit_statistic(
                "mf", {"kind": "table_linear", "column": "sigma_phi"}, {"centres": [9.05]}
            )
        )
        message = self.assert_check_refused(
            rows_spec_raw(), fit, "implausibility_cut: a check definition takes no"
        )
        self.assertNotIn(".implausibility_cut", message)
        del fit["implausibility_cut"]
        self.assert_check_refused(rows_spec_raw(), fit, "statistics[0].weight: a check definition")
        self.assert_fit_refused(rows_spec_raw(), self.good_check(), "", "required key is missing")

    def test_known_bad_a_masked_point_without_a_finite_sigma_is_refused(self):
        """Snapshot 3 matched to rows 1 and 5; row 5's err_b is empty, so its point's sigma is NaN:
        refused, naming the column and the row, though row 1's point is good."""
        self.assert_check_refused(
            rows_spec_raw(rows=(1, 5)),
            self.good_check(),
            "statistics[0].mask: column 'snap003' (table rows [5]) of statistic 'dens' has the "
            "sigma nan",
        )
        # Unmasked, the same column is not judged.
        check = self.check(
            rows_spec_raw(rows=(1, 5)),
            check_raw(check_statistic("dens", TABLE_SUM, {"snapshots": [4, 2]})),
        )
        self.assertEqual(len(check.statistic("dens").points), 2)


class TestModelRunFit(StoreCase):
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
        changed["frac"]["above"] = [4, 0]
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
        empty["frac"] = {"n": [0, 4], "above": [0, 0]}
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
            changed["frac"]["above"] = [4, 2]  # moves both the masked and the unmasked target
            self.write_runs(k0=changed)
            after = score(fit, run)
        read.assert_not_called()
        self.assertEqual(after.as_json(), before.as_json())
        self.assertEqual([c.label for c in after.unmasked], ["snap003"])
        reread = self.fit_of().statistic("frac").all_observed  # the control: a reload moves them
        self.assertEqual([e.value for e in reread], [0.4, 0.5])


class TestShippedDefinitions(unittest.TestCase):
    """The shipped spec and provisional fit definition."""

    @classmethod
    def setUpClass(cls):
        cls.spec = load_calibration_spec(REAL_SPEC, REPO_ROOT)

    def test_the_held_back_statistics_are_marked(self):
        held = [s.name for s in self.spec.statistics if s.held_back]
        self.assertEqual(held, ["smf_z1p25", "smf_z2p25", "smd"])

    def test_no_held_back_statistic_can_enter_a_fit(self):
        for name in ("smf_z1p25", "smf_z2p25", "smd"):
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
                self.assertIn(f"{name!r} is held back", message)

    def test_the_provisional_fit_definition_loads(self):
        """smf_z0 bin [10, 10.1) is Baldry's row 30: phi 1.8865e-2, sigma 2.4624e-3 per
        (Mpc/h)^3, so log10(0.018865 x 0.73^3) = -2.134375 and 2.4624e-3 / (1.8865e-2 ln 10) =
        0.0566876; sfrd at snapshot 48 is the Driver row 6: -1.73 with 0.01 + 0.09 + 0.03 = 0.13."""
        fit = load_fit_definition(REAL_FIT, self.spec)
        self.assertEqual(fit.implausibility_cut, 3.0)
        self.assertEqual([s.name for s in fit.statistics], ["smf_z0", "bhbm_z0", "sfrd"])
        smf = {e.column.label: e for e in fit.observed("smf_z0")}
        self.assertEqual(len(smf), 20)
        assert_approx(smf["[10, 10.1)"].value, math.log10(0.018865 * H3))
        assert_approx(smf["[10, 10.1)"].sigma, 2.4624e-3 / (1.8865e-2 * LN10))
        self.assertEqual(len(fit.observed("bhbm_z0")), 7)
        sfrd = {e.column.label: e for e in fit.observed("sfrd")}
        self.assertEqual(sfrd["snap048"].value, -1.73)
        assert_approx(sfrd["snap048"].sigma, 0.13)

    def test_known_good_a_bhbm_bin_by_hand(self):
        """bhbm_z0's bin [9.5, 9.75): its conversions are ``none``, so the observed value is the
        raw median of log10_mbh over the table's objects whose log10_msph lies in the bin. The
        bins are half-open, [lo, hi) (the last, [11.75, 12], closed), as
        ``mimic_observations.binned_median`` takes the median and the target kind assigns rows
        (``reducers._bin_index``); no log10_msph in the table is 9.50 or 9.75, so no value lies on
        either edge. From observations/bhbm_scott13_davis19_sahu19.csv, rows 9 to 18 (file lines
        13 to 22; the row before, 9.4600, and the row after, 9.7600, lie outside):

            log10_msph 9.5076 9.5500 9.5546 9.5970 9.6263 9.6300 9.6700 9.7117 9.7400 9.7489
            log10_mbh  7.1396 6.0700 7.1097 6.7417 8.1097 6.4900 7.6300 7.5546 6.9500 6.9636

        Ten objects (at least min_count 5). Sorted, log10_mbh is 6.0700, 6.4900, 6.7417, 6.9500,
        6.9636, 7.1097, 7.1396, 7.5546, 7.6300, 8.1097; the median of ten is the mean of the fifth
        and sixth, (6.9636 + 7.1097) / 2 = 14.0733 / 2 = 7.03665."""
        fit = load_fit_definition(REAL_FIT, self.spec)
        bhbm = {e.column.label: e for e in fit.observed("bhbm_z0")}
        entry = bhbm["[9.5, 9.75)"]
        assert_approx(entry.value, 7.03665, rel_tol=1e-12)
        self.assertEqual(entry.provenance["rows"], list(range(9, 19)))
        self.assertEqual(len(entry.provenance["rows"]), 10)
        self.assertIsNone(entry.note)

    def test_known_bad_the_bhbm_bin_shifted_by_one_width(self):
        """The shipped spec with bhbm_z0's edges shifted by one bin width (0.25), and a fit of its
        second bin, the shifted [9.5, 9.75): [9.75, 10). It holds rows 19 to 44 (file lines 23 to
        48, log10_msph 9.7600 to 9.9800), 26 objects, not 10, and its median is not 7.03665."""
        raw = yaml.safe_load(REAL_SPEC.read_text())
        bhbm = next(entry for entry in raw["statistics"] if entry["name"] == "bhbm_z0")
        bhbm["bins"]["edges"] = [edge + 0.25 for edge in bhbm["bins"]["edges"]]
        base = tmp_path(self)
        spec_path = base / "spec.yaml"
        spec_path.write_text(yaml.safe_dump(raw, sort_keys=False))
        fit_path = base / "fit.yaml"
        shifted_fit = {
            "name": "shifted",
            "statistics": [
                {
                    "name": "bhbm_z0",
                    "weight": 1,
                    "sigma_disc": 0,
                    "error_model": {"kind": "bootstrap_median", "n_boot": 1000, "seed": 1},
                    "mask": {"centres": [9.875]},
                }
            ],
            "implausibility_cut": 3,
        }
        fit_path.write_text(yaml.safe_dump(shifted_fit, sort_keys=False))
        fit = load_fit_definition(fit_path, load_calibration_spec(spec_path, REPO_ROOT))
        [entry] = fit.observed("bhbm_z0")
        self.assertEqual(entry.column.label, "[9.75, 10)")
        self.assertEqual(entry.provenance["rows"], list(range(19, 45)))
        self.assertNotEqual(len(entry.provenance["rows"]), 10)
        self.assertFalse(math.isclose(entry.value, 7.03665, rel_tol=1e-6))

    def test_the_provisional_check_definition_loads(self):
        """The held-back statistics, every column with a target masked: smf_z1p25's 24 bins,
        smf_z2p25's 13, smd's six snapshots as 31 points (1 + 5 + 7 + 7 + 6 + 5 matched rows).
        smf_z1p25 bin [9.972, 10.0705) is Muzzin's z_low 1.0 row at log10 M 10.021: log10_phi
        -2.540, errors +0.026 / -0.028, so sigma max(0.026, 0.028) = 0.028. smd snapshot 48 is
        rows 4, 11, 25, 33, 37 of the compilation: log10_rho 8.30 (Drory), 8.37 (Perez-Gonzalez),
        8.26 (Fontana), 8.17 (Rudnick), 8.37 (Elsner), each with the larger of its table errors
        (R16: the table's asymmetric error model, err_minus / err_plus): 0.15 / 0.15, 0.04 / 0.04,
        0.03 / 0.03, 0.27 / 0.05 and 0.03 / 0.03, so 0.15, 0.04, 0.03, 0.27, 0.03."""
        check = load_check_definition(REAL_CHECK, self.spec)
        self.assertEqual([s.name for s in check.statistics], ["smf_z1p25", "smf_z2p25", "smd"])
        counts = {s.name: len(s.points) for s in check.statistics}
        self.assertEqual(counts, {"smf_z1p25": 24, "smf_z2p25": 13, "smd": 31})
        self.assertTrue(all(s.by_rows and not s.without_value for s in check.statistics))
        self.assertTrue(all(s.sigma_disc == 0 for s in check.statistics))
        smf = {p.column.label: p for p in check.statistic("smf_z1p25").points}
        self.assertEqual(smf["[9.972, 10.0705)"].value, -2.540)
        self.assertEqual(smf["[9.972, 10.0705)"].sigma, 0.028)
        smd = [p for p in check.statistic("smd").points if p.column.label == "snap048"]
        self.assertEqual([p.provenance["rows"] for p in smd], [[4], [11], [25], [33], [37]])
        self.assertEqual([p.value for p in smd], [8.3, 8.37, 8.26, 8.17, 8.37])
        self.assertEqual([p.sigma for p in smd], [0.15, 0.04, 0.03, 0.27, 0.03])
        model = check.statistic("smd").error_model
        self.assertEqual(model.name, "table_log_asymmetric")
        provenance = model.provenance
        self.assertEqual((provenance["low"], provenance["high"]), ("err_minus", "err_plus"))
        self.assertNotIn("assumed", provenance)

    def test_known_bad_the_table_error_model_needs_the_declared_columns(self):
        """R16's known-bad: the shipped spec with the smd target's err_low and err_high (and
        their conversions) removed, as it was before, leaves the shipped check definition's table
        error model nothing to read, so the check definition is refused naming the column."""
        raw = yaml.safe_load(REAL_SPEC.read_text())
        smd = next(entry for entry in raw["statistics"] if entry["name"] == "smd")
        for role in ("err_low", "err_high"):
            del smd["target"][role]
            del smd["target"]["conversion"][role]
        path = tmp_path(self) / "spec.yaml"
        path.write_text(yaml.safe_dump(raw, sort_keys=False))
        spec = load_calibration_spec(path, REPO_ROOT)
        with self.assertRaises(FitDefinitionError) as caught:
            load_check_definition(REAL_CHECK, spec)
        message = str(caught.exception)
        self.assertTrue(message.startswith(f"{REAL_CHECK}: statistics[2].error_model"), message)
        self.assertIn("err_minus", message)


if __name__ == "__main__":
    unittest.main()
