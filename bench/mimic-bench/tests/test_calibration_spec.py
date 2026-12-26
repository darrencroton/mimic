"""The calibration spec loader: a known-good fixture, each refusal, and the real sage16 spec.

A fixture repository (a model package with its parameter ranges and template, a simulation's
metadata and scale-factor list, and five small observation tables) is written to a temporary
directory; the known-good spec is checked field by field and each refusal uses a variant
of it. The real ``specs/sage16-calibration.yaml`` is loaded against this repository, and the
defects a spec can carry (a wrong snapshot, mislabelled bins, an h slip) are each shown refused;
``specs/sage16-substeps-calibration.yaml`` is shown to differ from it only in what it declares to.
A spec without the optional ``substeps`` or ``switches`` is loaded, its ``held_fixed`` listed,
and a run file and design built from it (against a fake Mimic root carrying the test store spec).
"""

import dataclasses
import math
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

import yaml

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from common import (  # noqa: E402
    BENCH_DIR,
    REPO_ROOT,
    fake_calibration_mimic_script,
    fake_mimic_root,
    tmp_path,
)
from fixtures import (  # noqa: E402
    TEMPLATE,
    WITNESS_MASS,
    WITNESS_PHI,
    WITNESS_SIGMA,
    good_spec,
    none_conversion,
    write_fixture_repository,
)
from mimic_bench.calibration_spec import (  # noqa: E402
    HELD_BY_RANGES,
    HELD_BY_SPEC,
    HELD_NO_SUBSTEPS,
    HELD_NOT_RANGED,
    HELD_NUMERICS,
    HELD_SWITCH,
    STORE_ENV,
    Box,
    CalibrationSpecError,
    Design,
    DesignSet,
    HeldValue,
    InertControl,
    Override,
    Substeps,
    Switch,
    is_held_substeps_text,
    load_calibration_spec,
)
from mimic_bench.design import (  # noqa: E402
    SUBSTEPS_COLUMN,
    sobol_columns,
    sobol_design,
    sobol_seed,
)
from mimic_bench.runfile import (  # noqa: E402
    RunFileError,
    build_calibration_run_file,
    check_calibration_template,
    parse_template,
)
from mimic_bench.target_kinds import Conversion, Match, Witness  # noqa: E402

REAL_SPEC = BENCH_DIR / "specs" / "sage16-calibration.yaml"
"""The shipped sage16 calibration spec."""

SUBSTEPS_SPEC = BENCH_DIR / "specs" / "sage16-substeps-calibration.yaml"
"""The shipped sage16 calibration spec over a SubSteps range."""

STORE_SPEC = BENCH_DIR / "tests" / "specs" / "mini-store-test.yaml"
"""The test store spec (sage16 on mini-Millennium), whose template carries ``SubSteps: 10``."""

H = 0.73
"""The fixture simulation's hubble_h."""

REDSHIFTS = {0: 3.0, 1: 1.5, 2: 1.0, 3: 0.25, 4: 0.0}
"""The fixture snapshots' redshifts, worked out by hand from :data:`A_LIST`."""


class LoaderCase(unittest.TestCase):
    """Shared helpers: a fixture repository and a refusal assertion."""

    def setUp(self):
        self.root = tmp_path(self)
        write_fixture_repository(self.root)

    def write_spec(self, raw: dict | str, repo_root: Path | None = None) -> Path:
        """Write ``raw`` (a mapping or YAML text) as a spec file; its path."""
        directory = tmp_path(self) if repo_root is not None else self.root
        path = directory / "spec.yaml"
        text = raw if isinstance(raw, str) else yaml.safe_dump(raw, sort_keys=False)
        path.write_text(text)
        return path

    def load(self, raw: dict | str, repo_root: Path | None = None):
        """Load ``raw`` against the fixture repository (or ``repo_root``)."""
        return load_calibration_spec(self.write_spec(raw, repo_root), repo_root or self.root)

    def assert_refused(self, raw: dict | str, *keys: str, repo_root=None) -> str:
        """Assert ``raw`` is refused, naming the spec file first, then each of ``keys``."""
        path = self.write_spec(raw, repo_root)
        with self.assertRaises(CalibrationSpecError) as caught:
            load_calibration_spec(path, repo_root or self.root)
        message = str(caught.exception)
        self.assertTrue(message.startswith(f"{path}: "), f"file not named first: {message}")
        for key in keys:
            self.assertIn(key, message)
        return message


class TestKnownGood(LoaderCase):
    """The known-good fixture spec, checked field by field."""

    def test_top_level_fields(self):
        """Names, template, h, box, substeps, inert control, switches, design and store."""
        spec = self.load(good_spec())
        self.assertEqual(spec.model, "fixmodel")
        self.assertEqual(spec.simulation, "fixsim")
        self.assertEqual(spec.template, self.root / "models/fixmodel/input/run.yaml")
        self.assertEqual(spec.repo_root, self.root)
        self.assertEqual(spec.source, self.root / "spec.yaml")
        self.assertEqual(spec.hubble_h, 0.73)
        # 62.5^3 x 4 files / 8 files = 244140.625 / 2 = 122070.3125 (Mpc/h)^3.
        self.assertEqual(spec.box, Box(0, 3, 4, 8, 62.5, 122070.3125))
        self.assertEqual(spec.substeps, Substeps(None, (10, 50), "log"))
        self.assertEqual(spec.inert_control, InertControl("Inert", (0.1, 10.0), "log"))
        self.assertEqual(spec.switches, (Switch("Mode", 2), Switch("Label", "some text")))
        self.assertEqual(spec.design, Design(7, (DesignSet("a", 4), DesignSet("b", 2))))
        self.assertEqual(spec.store, self.root / "store")
        self.assertEqual(spec.snapshot_redshifts, ((2, 1.0), (3, 0.25), (4, 0.0)))

    def test_parameters_come_from_metadata_with_the_override_applied(self):
        """Alpha and Gamma searched (Alpha's range overridden), Beta held at its default."""
        parameters = self.load(good_spec()).parameters
        self.assertEqual([p.name for p in parameters.searched], ["Alpha", "Gamma"])
        alpha, gamma = parameters.searched
        self.assertEqual((alpha.range, alpha.scale, alpha.default), ((0.02, 0.2), "log", 0.05))
        self.assertEqual((gamma.range, gamma.scale, gamma.default), ((0.0, 0.6), "linear", 0.0))
        self.assertEqual([(p.name, p.default) for p in parameters.held], [("Beta", 3.0)])
        self.assertEqual(parameters.overrides, (Override("Alpha", (0.02, 0.2), None),))

    def test_an_override_can_hold_a_searched_parameter(self):
        """Gamma held by the spec leaves the searched list and the design and is held at its
        template value, in template order between Beta (held by the ranges) and the switches."""
        raw = good_spec()
        raw["parameters"]["overrides"].append({"name": "Gamma", "searched": False})
        spec = self.load(raw)
        self.assertEqual([p.name for p in spec.parameters.searched], ["Alpha"])
        self.assertEqual([p.name for p in spec.parameters.held], ["Beta", "Gamma"])
        self.assertEqual(
            spec.held_fixed,
            (
                HeldValue("modules.parameters.Beta", 3.0, HELD_BY_RANGES),
                HeldValue("modules.parameters.Gamma", 0.0, HELD_BY_SPEC),
                HeldValue("modules.parameters.Mode", 2, HELD_SWITCH),
                HeldValue("modules.parameters.Label", "some text", HELD_SWITCH),
            ),
        )
        self.assertFalse(any("Gamma" in column for column in sobol_columns(spec)))

    def test_mass_function_with_conversions_and_witnesses(self):
        """The converted mass function: columns, conversions (table_h defaulted), witnesses."""
        mf = self.load(good_spec()).statistics[0]
        self.assertEqual(
            (mf.name, mf.kind, mf.definition.property), ("mf", "mass_function", "MassField")
        )
        self.assertEqual((mf.snapshots, mf.redshifts), ((4,), (0.0,)))
        self.assertEqual(mf.edges, (9.0, 9.1, 9.2, 9.3))
        self.assertFalse(hasattr(mf.definition, "min_count"))
        target = mf.target
        self.assertEqual(
            (target.table, target.x, target.y, target.err),
            ("fixmf", "log10_mass", "phi", "sigma_phi"),
        )
        self.assertEqual(target.rows, (0, 1, 2))
        self.assertEqual(target.comparison_window, (0.0, 0.2))
        self.assertEqual(
            target.conversions,
            (
                Conversion("x", "log10_mass", "convert_log_mass", -2.0, 1.0, -0.26, None, None),
                Conversion("y", "phi", "convert_density", 3.0, 1.0, 0.0, None, "linear"),
                Conversion("err", "sigma_phi", "convert_density", 3.0, 1.0, 0.0, None, "linear"),
            ),
        )
        self.assertEqual(target.conversion("y").column, "phi")
        self.assertEqual(
            [(w.row, w.column, w.expected) for w in target.witnesses],
            [
                (1, "log10_mass", WITNESS_MASS),
                (1, "phi", WITNESS_PHI),
                (1, "sigma_phi", WITNESS_SIGMA),
            ],
        )
        for witness in target.witnesses:
            self.assertAlmostEqual(witness.actual, witness.expected, delta=1e-12)

    def test_labelled_sample_with_unevenly_spaced_centres(self):
        """Muzzin-like rows: the label selects three rows; uneven spacing is accepted."""
        multi = self.load(good_spec()).statistics[1]
        self.assertEqual((multi.snapshots, multi.redshifts), ((2,), (1.0,)))
        self.assertEqual(multi.edges, (9.951, 10.049, 10.1475, 10.2465))
        self.assertEqual(multi.target.rows, (0, 1, 2))
        self.assertEqual((multi.target.label_column, multi.target.label), ("z_low", 1.0))
        self.assertEqual(
            [c.note for c in multi.target.conversions], ["not converted in the fixture"] * 2
        )
        self.assertEqual(multi.target.witnesses, ())

    def test_binned_median(self):
        """The binned median's properties, edges and minimum count."""
        median = self.load(good_spec()).statistics[2]
        definition = median.definition
        self.assertEqual(
            (median.kind, definition.x_property, definition.y_property),
            ("binned_median", "XField", "YField"),
        )
        self.assertFalse(hasattr(definition, "property"))
        self.assertEqual((median.edges, definition.min_count), ((9.0, 10.0, 11.0), 2))

    def test_density_matches(self):
        """Each density snapshot matched; z = 0 to row 0 through its own recorded window."""
        dens = self.load(good_spec()).statistics[3]
        self.assertEqual((dens.snapshots, dens.redshifts), ((4, 3, 2), (0.0, 0.25, 1.0)))
        self.assertIsNone(dens.edges)
        self.assertIsNone(dens.target.x)
        self.assertEqual(
            dens.target.matches,
            (Match(4, (0,), (0.0, 0.08)), Match(3, (1,), None), Match(2, (2,), None)),
        )
        self.assertEqual(dens.target.conversions[0].note, "h power not stated")

    def test_fixed_substeps_and_absolute_store(self):
        """``{fixed: n}`` and an absolute store path are accepted as written."""
        raw = good_spec()
        raw["substeps"] = {"fixed": 10}
        raw["store"] = str(self.root / "elsewhere")
        spec = self.load(raw)
        self.assertEqual(spec.substeps, Substeps(10, None, None))
        self.assertEqual(spec.store, self.root / "elsewhere")

    def test_witness_layer_passes_a_correct_conversion_on_an_unstated_sidecar(self):
        """With h powers "not stated", the correct conversion passes on its witnesses alone."""
        raw = good_spec()
        raw["statistics"][0]["target"]["table"] = "fixmf_ns"
        spec = self.load(raw)
        self.assertEqual(len(spec.statistics[0].target.witnesses), 3)

    def test_error_is_a_value_error(self):
        """A refused spec is a ``ValueError``, as every bench refusal is."""
        self.assertTrue(issubclass(CalibrationSpecError, ValueError))


class TestRefusals(LoaderCase):
    """One known-bad case per refusal, each a variant of the known-good spec."""

    def changed(self, edit) -> dict:
        """A copy of the known-good spec with ``edit(raw)`` applied."""
        raw = good_spec()
        edit(raw)
        return raw

    def target(self, raw: dict, index: int = 0) -> dict:
        """Statistic ``index``'s target mapping."""
        return raw["statistics"][index]["target"]

    # Top level and YAML.

    def test_unknown_key(self):
        """An unknown top-level key is refused."""
        raw = self.changed(lambda raw: raw.update(extra=1))
        self.assert_refused(raw, "extra:")

    def test_missing_key(self):
        """A missing top-level key is refused."""
        raw = self.changed(lambda raw: raw.pop("design"))
        self.assert_refused(raw, "design:")

    def test_repeated_key(self):
        """A key repeated in one mapping is refused, not silently overridden."""
        text = yaml.safe_dump(good_spec(), sort_keys=False) + "model: fixmodel\n"
        self.assert_refused(text, "model:")

    def test_template_identity_mismatches_are_refused(self):
        """A spec model or simulation that is not the template's ``model.name`` or
        ``simulation.name`` is refused, naming the field (and the model refused by value)."""
        for key, value, keys in (
            ("model", "other", ("model.name", "'other'")),
            ("simulation", "millennium", ("simulation.name",)),
        ):
            with self.subTest(key=key):
                raw = good_spec()
                raw[key] = value
                self.assert_refused(raw, "template:", *keys)

    # Box and substeps.

    def test_invalid_box_is_refused(self):
        """A last file beyond the simulation's ``input.last_file`` (7), or a first file after the
        last file, is refused."""
        for change in ({"last_file": 8}, {"first_file": 4}):
            with self.subTest(change=change):
                raw = good_spec()
                raw["box"].update(change)
                self.assert_refused(raw, "box:")

    def test_bad_substeps(self):
        """Reversed or non-integer bounds, a linear scale, and a fixed value of 0 are refused."""
        cases = [
            ({"range": [50, 10], "scale": "log"}, "substeps.range"),
            ({"range": [0, 10], "scale": "log"}, "substeps.range"),
            ({"range": [10.0, 50], "scale": "log"}, "substeps.range"),
            ({"range": [10, 50], "scale": "linear"}, "substeps.scale"),
            ({"fixed": 0}, "substeps.fixed"),
            ({"fixed": 10, "scale": "log"}, "substeps.scale:"),
        ]
        for value, key in cases:
            with self.subTest(value=value):
                raw = self.changed(lambda raw, value=value: raw.update(substeps=value))
                self.assert_refused(raw, key)

    # Parameters, inert control and switches.

    def test_override_of_an_unsearched_parameter(self):
        """Beta is held in the metadata, so it cannot be overridden."""
        raw = self.changed(lambda raw: raw["parameters"].update(overrides=[{"name": "Beta"}]))
        self.assert_refused(raw, "parameters.overrides[0].name")

    def test_override_of_an_unknown_parameter(self):
        """A name absent from the parameter ranges is refused."""
        overrides = [{"name": "Nope", "scale": "log"}]
        raw = self.changed(lambda raw: raw["parameters"].update(overrides=overrides))
        self.assert_refused(raw, "parameters.overrides[0].name", "'Nope'")

    def test_override_validated_as_in_metadata(self):
        """An override must leave a valid range: low < high, log above 0, default inside; a hold
        is ``searched: false`` alone."""
        cases = [
            ({"name": "Alpha", "range": [0.2, 0.02]}, "parameters.overrides[0].range"),
            ({"name": "Gamma", "scale": "log"}, "parameters.overrides[0].scale"),
            ({"name": "Alpha", "range": [0.1, 0.2]}, "parameters.overrides[0].range"),
            ({"name": "Alpha"}, "parameters.overrides[0]:"),
            ({"name": "Gamma", "searched": True}, "parameters.overrides[0].searched"),
            ({"name": "Gamma", "searched": "no"}, "parameters.overrides[0].searched"),
            ({"name": "Gamma", "searched": False, "scale": "linear"}, "overrides[0].searched"),
            (
                [{"name": "Alpha", "searched": False}, {"name": "Gamma", "searched": False}],
                "parameters.overrides",  # every searched parameter held: nothing to search
            ),
        ]
        for override, key in cases:
            with self.subTest(override=override):
                held = override if isinstance(override, list) else [override]
                raw = self.changed(lambda raw, o=held: raw["parameters"].update(overrides=o))
                self.assert_refused(raw, key)

    def test_inert_name_colliding_with_a_template_parameter(self):
        """The inert control must not be a parameter of the template."""
        raw = self.changed(lambda raw: raw["inert_control"].update(name="Mode"))
        self.assert_refused(raw, "inert_control.name")

    def test_switch_value_differing_from_the_template(self):
        """A switch held at a value other than the template's is refused."""
        raw = self.changed(lambda raw: raw["switches"].update(Mode=3))
        self.assert_refused(raw, "switches.Mode")

    def test_switch_compared_as_numbers_or_text(self):
        """2.0 equals 2 as numbers; text is compared as text."""
        raw = self.changed(lambda raw: raw["switches"].update(Mode=2.0))
        self.assertEqual(self.load(raw).switches[0], Switch("Mode", 2.0))
        raw = self.changed(lambda raw: raw["switches"].update(Label="other text"))
        self.assert_refused(raw, "switches.Label")

    def test_unaccounted_template_parameter(self):
        """A template parameter with neither a range nor a switch is refused."""
        raw = self.changed(lambda raw: raw["switches"].pop("Label"))
        self.assert_refused(raw, "switches:", "Label")

    def test_switch_with_a_declared_range(self):
        """A ranged parameter cannot also be declared a switch."""
        raw = self.changed(lambda raw: raw["switches"].update(Beta=3.0))
        self.assert_refused(raw, "switches.Beta")

    # Statistics.

    def test_duplicate_statistic_name(self):
        """Statistic names are unique."""
        raw = self.changed(lambda raw: raw["statistics"][1].update(name="mf"))
        self.assert_refused(raw, "statistics[1].name")

    def test_unknown_kind(self):
        """A kind outside mass_function, binned_median and density is refused."""
        raw = self.changed(lambda raw: raw["statistics"][0].update(kind="luminosity_function"))
        self.assert_refused(raw, "statistics[0].kind")

    def test_key_not_of_the_kind(self):
        """A mass function takes no ``min_count``; a density takes no bins."""
        raw = self.changed(lambda raw: raw["statistics"][0].update(min_count=5))
        self.assert_refused(raw, "statistics[0].min_count:")
        raw = self.changed(lambda raw: raw["statistics"][3].update(bins={"edges": [0, 1]}))
        self.assert_refused(raw, "statistics[3].bins:")

    def test_mass_function_takes_exactly_one_snapshot(self):
        """Two snapshots for a mass function are refused."""
        raw = self.changed(lambda raw: raw["statistics"][0].update(snapshots=[4, 3]))
        self.assert_refused(raw, "statistics[0].snapshots")

    def test_snapshot_beyond_the_scale_factor_list(self):
        """A snapshot the simulation's a_list does not list is refused."""
        raw = self.changed(lambda raw: raw["statistics"][3].update(snapshots=[4, 3, 5]))
        self.assert_refused(raw, "statistics[3].snapshots[2]")

    def test_missing_column(self):
        """A named column absent from the table is refused."""
        raw = self.changed(lambda raw: self.target(raw).update(y="nope"))
        self.assert_refused(raw, "statistics[0].target.y", "'nope'")

    def test_unknown_table(self):
        """A table stem absent from observations/ is refused."""
        raw = self.changed(lambda raw: self.target(raw).update(table="absent"))
        self.assert_refused(raw, "statistics[0].target.table", "'absent'")

    def test_label_selecting_no_row(self):
        """A label no row carries is refused; a label without its column is refused."""
        raw = self.changed(lambda raw: self.target(raw, 1).update(label=3.0))
        self.assert_refused(raw, "statistics[1].target.label")
        raw = self.changed(lambda raw: self.target(raw, 1).pop("label_column"))
        self.assert_refused(raw, "statistics[1].target", "label_column")

    def test_snapshot_outside_the_comparison_window(self):
        """Snapshot 2 (z = 1) cannot be compared with a table at 0 <= z <= 0.2."""
        raw = self.changed(lambda raw: raw["statistics"][0].update(snapshots=[2]))
        self.assert_refused(raw, "statistics[0].target.comparison_window")

    # Density matches.

    def test_density_snapshot_matched_to_a_row_for_another_redshift(self):
        """Snapshot 3 (z = 0.25) matched to row 2 (0.9-1.1) is refused."""
        raw = self.changed(lambda raw: self.target(raw, 3)["matches"][1].update(rows=[2]))
        self.assert_refused(raw, "statistics[3].target.matches[1].rows[0]")

    def test_density_z0_row_without_its_window(self):
        """Row 0 (0.02-0.08) does not hold z = 0 unless the match carries its own window."""
        raw = self.changed(lambda raw: self.target(raw, 3)["matches"][0].pop("window"))
        self.assert_refused(raw, "statistics[3].target.matches[0].rows[0]")

    def test_density_match_window_must_hold_the_rows_and_the_snapshot(self):
        """A match window narrower than its row, or excluding the snapshot, is refused."""
        raw = self.changed(lambda raw: self.target(raw, 3)["matches"][0].update(window=[0.0, 0.05]))
        self.assert_refused(raw, "statistics[3].target.matches[0].rows[0]")
        raw = self.changed(lambda raw: self.target(raw, 3)["matches"][1].update(window=[0.0, 0.2]))
        self.assert_refused(raw, "statistics[3].target.matches[1].window")

    def test_density_snapshot_without_a_match(self):
        """Every density snapshot needs a match, and a density needs matches."""
        raw = self.changed(lambda raw: self.target(raw, 3)["matches"].pop())
        self.assert_refused(raw, "statistics[3].target.matches")
        raw = self.changed(lambda raw: self.target(raw, 3).pop("matches"))
        self.assert_refused(raw, "statistics[3].target.matches:")

    def test_matches_only_for_a_density(self):
        """A mass function takes no matches."""
        raw = self.changed(lambda raw: self.target(raw).update(matches=[]))
        self.assert_refused(raw, "statistics[0].target.matches:")

    # Conversions: the sidecar layer.

    def test_conversion_contradicting_the_sidecar_h_power(self):
        """A mass conversion with h_power -1 where the sidecar says -2 is refused."""
        raw = self.changed(lambda raw: self.target(raw)["conversion"]["x"].update(h_power=-1))
        self.assert_refused(raw, "statistics[0].target.conversion.x.h_power")

    def test_none_on_a_column_with_a_non_zero_sidecar_h_power(self):
        """``none`` on phi (sidecar h_power 3) is refused."""
        raw = self.changed(
            lambda raw: self.target(raw)["conversion"].update(y=none_conversion(scale="linear"))
        )
        self.assert_refused(raw, "statistics[0].target.conversion.y.function")

    def test_none_without_a_note(self):
        """``function: none`` needs a one-line note saying why."""
        raw = self.changed(
            lambda raw: self.target(raw, 1)["conversion"].update(y={"function": "none"})
        )
        self.assert_refused(raw, "statistics[1].target.conversion.y.note:")
        note = {"function": "none", "note": "two\nlines", "scale": "log10"}
        raw = self.changed(lambda raw: self.target(raw, 1)["conversion"].update(y=note))
        self.assert_refused(raw, "statistics[1].target.conversion.y.note")

    def test_conversion_for_every_column_used_and_no_other(self):
        """A used column without a conversion, or a conversion for an unused role, is refused."""
        raw = self.changed(lambda raw: self.target(raw)["conversion"].pop("err"))
        self.assert_refused(raw, "statistics[0].target.conversion.err:")
        raw = self.changed(
            lambda raw: self.target(raw, 1)["conversion"].update(err=none_conversion())
        )
        self.assert_refused(raw, "statistics[1].target.conversion.err:")

    def test_unknown_conversion_function(self):
        """A function outside the observations module's conversions is refused."""
        raw = self.changed(
            lambda raw: self.target(raw)["conversion"]["y"].update(function="convert_phi")
        )
        self.assert_refused(raw, "statistics[0].target.conversion.y.function")

    def test_table_h_required_when_the_sidecar_does_not_state_it(self):
        """A conversion on a table whose sidecar table_h is not stated must declare its own."""
        raw = self.changed(
            lambda raw: self.target(raw, 2)["conversion"].update(
                x={"function": "convert_log_mass", "h_power": -2}
            )
        )
        self.assert_refused(raw, "statistics[2].target.conversion.x.table_h:")

    # Conversions: the witness layer.

    def test_converted_column_without_a_witness(self):
        """Every converted column needs a witness."""
        raw = self.changed(lambda raw: self.target(raw)["witnesses"].pop())
        self.assert_refused(raw, "statistics[0].target.witnesses", "sigma_phi")

    def test_witness_of_an_unconverted_column(self):
        """A witness of a ``none`` column would be tautological, so it is refused."""
        witness = [{"row": 0, "column": "log10_mass", "expected": 10.197}]
        raw = self.changed(lambda raw: self.target(raw, 1).update(witnesses=witness))
        self.assert_refused(raw, "statistics[1].target.witnesses[0].column")

    def test_mass_witness_off_by_1e_5(self):
        """A mass witness 1e-5 dex away from the conversion's value is refused (tolerance 1e-6)."""
        raw = self.changed(
            lambda raw: self.target(raw)["witnesses"][0].update(expected=WITNESS_MASS + 1e-5)
        )
        self.assert_refused(raw, "statistics[0].target.witnesses[0].expected")

    def test_zero_h_power_fails_the_corresponding_witness(self):
        """On a table with no stated h power, phi (witness 1) or the mass alone (witness 0)
        converted with h_power 0 fails its witness."""
        for coord, index in (("y", 1), ("x", 0)):
            with self.subTest(coord=coord):
                raw = good_spec()
                self.target(raw)["table"] = "fixmf_ns"
                self.target(raw)["conversion"][coord]["h_power"] = 0
                self.assert_refused(raw, f"statistics[0].target.witnesses[{index}].expected")

    # Bins.

    def test_edge_not_at_a_midpoint(self):
        """An inner edge away from the midpoint of its two centres is refused (uneven table)."""
        raw = self.changed(
            lambda raw: raw["statistics"][1]["bins"].update(edges=[9.951, 10.05, 10.1475, 10.2465])
        )
        self.assert_refused(raw, "statistics[1].bins.edges[1]")

    def test_outer_edge_not_mirrored(self):
        """An outer edge that is not mirrored from its centre is refused."""
        raw = self.changed(
            lambda raw: raw["statistics"][1]["bins"].update(edges=[9.95, 10.049, 10.1475, 10.2465])
        )
        self.assert_refused(raw, "statistics[1].bins.edges[0]")

    def test_bins_offset_by_one_table_bin(self):
        """Edges shifted by one bin (0.1) mislabel every bin and are refused."""
        raw = self.changed(
            lambda raw: raw["statistics"][0]["bins"].update(edges=[9.1, 9.2, 9.3, 9.4])
        )
        self.assert_refused(raw, "statistics[0].bins.edges[0]")

    def test_wrong_number_of_edges(self):
        """Fewer edges than table bins plus one are refused."""
        raw = self.changed(lambda raw: raw["statistics"][0]["bins"].update(edges=[9.0, 9.1, 9.2]))
        self.assert_refused(raw, "statistics[0].bins.edges")

    def test_unsorted_edges(self):
        """Edges that are not strictly increasing are refused, for any kind."""
        raw = self.changed(lambda raw: raw["statistics"][2]["bins"].update(edges=[9.0, 11.0, 10.0]))
        self.assert_refused(raw, "statistics[2].bins.edges[2]")

    def test_min_count_at_least_one(self):
        """A binned median's ``min_count`` must be at least 1."""
        raw = self.changed(lambda raw: raw["statistics"][2].update(min_count=0))
        self.assert_refused(raw, "statistics[2].min_count")

    # Design and store.

    def test_bad_design(self):
        """A negative seed, a set of size 0 and a repeated set name are refused."""
        cases = [
            (lambda raw: raw["design"].update(seed=-1), "design.seed"),
            (lambda raw: raw["design"]["sets"][0].update(size=0), "design.sets[0].size"),
            (lambda raw: raw["design"]["sets"][1].update(name="a"), "design.sets[1].name"),
        ]
        for edit, key in cases:
            with self.subTest(key=key):
                self.assert_refused(self.changed(edit), key)


class TestOptionalSubstepsAndSwitches(LoaderCase):
    """``substeps`` and ``switches`` may be left out; ``held_fixed`` lists every held key."""

    def with_substeps(self, text: str = "SubSteps: 10\n") -> None:
        """Give the fixture template a top-level ``SubSteps`` line."""
        template = self.root / "models" / "fixmodel" / "input" / "run.yaml"
        template.write_text(TEMPLATE + text)

    def without(self, *keys: str) -> dict:
        raw = good_spec()
        for key in keys:
            del raw[key]
        return raw

    def test_with_both_held_fixed_lists_the_ranges_held_and_the_switches(self):
        """Known-good: Beta held by the ranges, Mode and Label switches, in
        template order; SubSteps is drawn, so not held."""
        spec = self.load(good_spec())
        self.assertEqual(
            spec.held_fixed,
            (
                HeldValue("modules.parameters.Beta", 3.0, HELD_BY_RANGES),
                HeldValue("modules.parameters.Mode", 2, HELD_SWITCH),
                HeldValue("modules.parameters.Label", "some text", HELD_SWITCH),
            ),
        )

    def test_without_either_the_template_values_are_held_and_listed(self):
        """SubSteps (10) first, then every template key that is not searched: Beta by the ranges,
        Mode and Label because the ranges do not list them."""
        self.with_substeps()
        spec = self.load(self.without("substeps", "switches"))
        self.assertIsNone(spec.substeps)
        self.assertEqual(spec.switches, ())
        self.assertEqual(
            spec.held_fixed,
            (
                HeldValue("SubSteps", 10, HELD_NO_SUBSTEPS),
                HeldValue("modules.parameters.Beta", 3.0, HELD_BY_RANGES),
                HeldValue("modules.parameters.Mode", 2, HELD_NOT_RANGED),
                HeldValue("modules.parameters.Label", "some text", HELD_NOT_RANGED),
            ),
        )
        self.assertEqual([p.name for p in spec.parameters.searched], ["Alpha", "Gamma"])

    def test_each_may_be_left_out_alone(self):
        spec = self.load(self.without("switches"))
        self.assertEqual(spec.substeps, Substeps(None, (10, 50), "log"))
        self.assertEqual(
            [(h.key, h.reason) for h in spec.held_fixed],
            [
                ("modules.parameters.Beta", HELD_BY_RANGES),
                ("modules.parameters.Mode", HELD_NOT_RANGED),
                ("modules.parameters.Label", HELD_NOT_RANGED),
            ],
        )
        self.with_substeps("SubSteps: 25\n")
        spec = self.load(self.without("substeps"))
        self.assertEqual(spec.held_fixed[0], HeldValue("SubSteps", 25, HELD_NO_SUBSTEPS))
        self.assertEqual(spec.switches, (Switch("Mode", 2), Switch("Label", "some text")))

    def test_with_switches_the_strict_check_stands(self):
        """Known-bad: with switches declared, a template key neither ranged nor switched is still
        refused, even without substeps."""
        self.with_substeps()
        raw = self.without("substeps")
        raw["switches"].pop("Label")
        self.assert_refused(raw, "switches:", "Label")

    def test_without_substeps_the_template_must_carry_an_integer_substeps(self):
        """Known-bad: no SubSteps in the template, or one that is not an integer of at least 1."""
        self.assert_refused(self.without("substeps"), "substeps:", "SubSteps")
        for text in ("SubSteps: 0\n", "SubSteps: ten\n", "SubSteps: true\n", "SubSteps: 1.5\n"):
            with self.subTest(text=text):
                self.with_substeps(text)
                self.assert_refused(self.without("substeps"), "substeps:", "SubSteps")

    def test_the_real_spec_holds_its_ranges_held_parameters_and_its_switch(self):
        """Three held values, in the template's order: GlobalBaryonFraction, held by sage16's
        ranges at the run file's 0.17; the switch AGNrecipe at the template's 2; and
        RecycleFraction, held by sage16's ranges at the run file's 0.43."""
        spec = load_calibration_spec(REAL_SPEC, REPO_ROOT)
        self.assertEqual(
            spec.held_fixed,
            (
                HeldValue("modules.parameters.GlobalBaryonFraction", 0.17, HELD_BY_RANGES),
                HeldValue("modules.parameters.AGNrecipe", 2, HELD_SWITCH),
                HeldValue("modules.parameters.RecycleFraction", 0.43, HELD_BY_RANGES),
            ),
        )


class TestHeldNumerics(LoaderCase):
    """A template's numerics settings are listed after its parameters, only when it states them."""

    def write_template(self, text: str) -> None:
        template = self.root / "models" / "fixmodel" / "input" / "run.yaml"
        template.write_text(TEMPLATE + text)

    def numerics(self) -> list[HeldValue]:
        held = self.load(good_spec()).held_fixed
        return [h for h in held if h.reason == HELD_NUMERICS]

    def test_a_template_stating_none_lists_none(self):
        self.assertEqual(self.numerics(), [])

    def test_the_scheme_keys_follow_the_parameters_in_a_fixed_order(self):
        self.write_template("MaxDynamicSubsteps: 30\nTimestepScheme: dynamic\n")
        held = self.load(good_spec()).held_fixed
        self.assertEqual(
            held[-2:],
            (
                HeldValue("TimestepScheme", "dynamic", HELD_NUMERICS),
                HeldValue("MaxDynamicSubsteps", 30, HELD_NUMERICS),
            ),
        )
        self.assertEqual(held[0].key, "modules.parameters.Beta")

    def test_rate_integration_lists_each_key_in_template_order(self):
        self.write_template("  rate_integration:\n    Zeta: 1.0e-3\n    Eta: 5\n")
        self.assertEqual(
            self.numerics(),
            [
                HeldValue("modules.rate_integration.Zeta", 1.0e-3, HELD_NUMERICS),
                HeldValue("modules.rate_integration.Eta", 5, HELD_NUMERICS),
            ],
        )

    def test_a_rate_integration_that_is_not_a_mapping_is_one_entry(self):
        self.write_template("  rate_integration: 7\n")
        self.assertEqual(self.numerics(), [HeldValue("modules.rate_integration", 7, HELD_NUMERICS)])

    def test_the_shipped_dynamic_spec_ends_with_its_scheme(self):
        spec = load_calibration_spec(BENCH_DIR / "specs" / "sage26-calibration.yaml", REPO_ROOT)
        self.assertEqual(
            spec.held_fixed[-3:],
            (
                HeldValue("TimestepScheme", "dynamic", HELD_NUMERICS),
                HeldValue("MinDynamicSubsteps", 10, HELD_NUMERICS),
                HeldValue("MaxDynamicSubsteps", 30, HELD_NUMERICS),
            ),
        )


class TestHeldSubstepsRunFilesAndDesign(unittest.TestCase):
    """A spec without ``substeps``: its run file keeps the template's SubSteps and its design
    has no SubSteps column (against a fake Mimic root carrying the test store spec)."""

    def setUp(self):
        base = tmp_path(self)
        raw = yaml.safe_load(STORE_SPEC.read_text())
        raw["store"] = str(base / "store")
        self.drawn_path = base / "drawn.yaml"
        self.drawn_path.write_text(yaml.safe_dump(raw, sort_keys=False))
        del raw["substeps"], raw["switches"]
        self.held_path = base / "held.yaml"
        self.held_path.write_text(yaml.safe_dump(raw, sort_keys=False))
        self.root = fake_mimic_root(
            base, fake_calibration_mimic_script(), calibration_spec=self.held_path
        )
        self.spec = load_calibration_spec(self.held_path, self.root)
        self.template_path = self.spec.template
        self.template = parse_template(self.template_path.read_bytes(), self.template_path)

    def values(self, row) -> dict:
        return {p.name: float(row.value(p.name)) for p in self.spec.parameters.searched}

    def test_the_design_has_no_substeps_column_or_dimension(self):
        self.assertEqual(self.template["SubSteps"], "10")
        columns = sobol_columns(self.spec)
        self.assertNotIn(SUBSTEPS_COLUMN, columns)
        self.assertFalse(any("SubSteps" in column for column in columns))
        design = sobol_design(self.spec, "test")
        searched = [p.name for p in self.spec.parameters.searched]
        expected = ["row_id"]
        for name in searched:
            expected += [f"u_{name}", name]
        expected += ["u_InertControl", "InertControl", "keep"]
        self.assertEqual(list(design.columns), expected)
        with self.assertRaises(KeyError):
            design.rows[0].value(SUBSTEPS_COLUMN)
        # The drawn spec's design has the three SubSteps columns (the known-bad contrast).
        drawn = load_calibration_spec(self.drawn_path, self.root)
        self.assertIn(SUBSTEPS_COLUMN, sobol_columns(drawn))

    def test_the_run_file_keeps_the_templates_substeps(self):
        row = sobol_design(self.spec, "test").rows[0]
        document = build_calibration_run_file(
            self.template, self.spec, self.values(row), None, "/out"
        )
        self.assertEqual(document["SubSteps"], "10")
        self.assertEqual(self.spec.held_fixed[0], HeldValue("SubSteps", 10, HELD_NO_SUBSTEPS))
        check_calibration_template(self.template, self.spec)

    def test_the_loader_and_the_run_file_builder_apply_one_held_substeps_rule(self):
        """``+10`` and ``0x0A`` (read as 10 by the core schema, but not ASCII digits as the run
        file keeps them) are refused by both at load and by the run-file checks; a quoted
        ``"10"`` (text 10) is accepted by both and held at 10."""
        original = self.template_path.read_text()
        self.assertIn("SubSteps: 10\n", original)
        row = sobol_design(self.spec, "test").rows[0]
        for written, accepted in (("+10", False), ("0x0A", False), ('"10"', True)):
            with self.subTest(written=written):
                self.template_path.write_text(
                    original.replace("SubSteps: 10\n", f"SubSteps: {written}\n")
                )
                template = parse_template(self.template_path.read_bytes(), self.template_path)
                self.assertEqual(is_held_substeps_text(template["SubSteps"]), accepted)
                if accepted:
                    spec = load_calibration_spec(self.held_path, self.root)
                    self.assertEqual(
                        spec.held_fixed[0], HeldValue("SubSteps", 10, HELD_NO_SUBSTEPS)
                    )
                    check_calibration_template(template, spec)
                    document = build_calibration_run_file(
                        template, spec, self.values(row), None, "/out"
                    )
                    self.assertEqual(document["SubSteps"], "10")
                    continue
                with self.assertRaises(CalibrationSpecError) as caught:
                    load_calibration_spec(self.held_path, self.root)
                self.assertIn("substeps:", str(caught.exception))
                self.assertIn(repr(written), str(caught.exception))
                with self.assertRaises(RunFileError):
                    check_calibration_template(template, self.spec)
                with self.assertRaises(RunFileError):
                    build_calibration_run_file(template, self.spec, self.values(row), None, "/out")
        self.template_path.write_text(original)

    def test_a_substeps_value_that_disagrees_with_the_spec_is_refused(self):
        """Known-bad: a row SubSteps for a spec without substeps, None for one with it, and a
        held template SubSteps that is not a positive integer."""
        row = sobol_design(self.spec, "test").rows[0]
        with self.assertRaises(RunFileError):
            build_calibration_run_file(self.template, self.spec, self.values(row), 12, "/out")
        drawn = load_calibration_spec(self.drawn_path, self.root)
        with self.assertRaises(RunFileError):
            build_calibration_run_file(self.template, drawn, self.values(row), None, "/out")
        bad = dict(self.template, SubSteps="ten")
        with self.assertRaises(RunFileError):
            check_calibration_template(bad, self.spec)
        with self.assertRaises(RunFileError):
            build_calibration_run_file(bad, self.spec, self.values(row), None, "/out")

    def test_a_template_naming_a_simulation_config_is_refused_naming_the_key(self):
        """Mimic would read the named simulation config, but the bench reads and records only
        the package's own ``simulation_info.yaml``; the template without the key is accepted."""
        check_calibration_template(self.template, self.spec)
        simulation = dict(self.template["simulation"], config="other_simulation.yaml")
        bad = dict(self.template, simulation=simulation)
        with self.assertRaises(RunFileError) as caught:
            check_calibration_template(bad, self.spec)
        self.assertIn("simulation.config", str(caught.exception))
        self.assertIn("other_simulation.yaml", str(caught.exception))


class TestHeldBack(LoaderCase):
    """The optional common key held_back: false by default, a boolean, and never seen by a kind."""

    def test_known_good_default_and_true(self):
        raw = good_spec()
        raw["statistics"][1]["held_back"] = True
        raw["statistics"][2]["held_back"] = False
        spec = self.load(raw)
        self.assertEqual([s.held_back for s in spec.statistics], [False, True, False, False])
        # The kind's definition is unchanged: held_back is the loader's, not the kind's.
        self.assertEqual(
            spec.statistics[1].definition, self.load(good_spec()).statistics[1].definition
        )

    def test_known_bad_a_non_boolean_is_refused(self):
        for value in ("true", 1, None):
            with self.subTest(value=value):
                raw = good_spec()
                raw["statistics"][0]["held_back"] = value
                self.assert_refused(raw, "statistics[0].held_back")


class TestSelection(LoaderCase):
    """The optional common key select: a closed grammar in canonical form, never seen by a kind."""

    def test_known_good_canonical_form(self):
        """Numbers become floats and in values are sorted; absent select leaves None."""
        raw = good_spec()
        raw["statistics"][0]["select"] = [
            {"property": "Type", "in": [1, 0]},
            {"ratio": ["RateField", "MassField"], "below": 1e-11},
            {"property": "MassField", "above": 0},
        ]
        spec = self.load(raw)
        self.assertEqual(
            spec.statistics[0].selection,
            (
                {"property": "Type", "in": (0.0, 1.0)},
                {"ratio": ("RateField", "MassField"), "below": 1e-11},
                {"property": "MassField", "above": 0.0},
            ),
        )
        self.assertIsInstance(spec.statistics[0].selection[2]["above"], float)
        unselected = self.load(good_spec())
        self.assertEqual([s.selection for s in unselected.statistics], [None] * 4)
        self.assertEqual(spec.statistics[0].definition, unselected.statistics[0].definition)

    def test_known_bad_clauses_are_refused_naming_the_key(self):
        """Each clause outside the grammar is refused at statistics[0].select[1].<key>."""
        good = {"property": "Type", "in": [0]}
        cases = {
            "two comparators": ({"property": "Type", "above": 0, "below": 2}, "below"),
            "unknown key": ({"property": "Type", "in": [0], "over": 1}, "over"),
            "property with ratio": (
                {"property": "Type", "ratio": ["RateField", "MassField"], "below": 1},
                "ratio",
            ),
            "ratio of one name": ({"ratio": ["RateField"], "below": 1}, "ratio"),
            "ratio of a repeated name": (
                {"ratio": ["RateField", "RateField"], "below": 1},
                "ratio",
            ),
            "non-numeric threshold": ({"property": "Type", "above": "0"}, "above"),
            "infinite threshold": ({"property": "Type", "below": float("inf")}, "below"),
            "empty in": ({"property": "Type", "in": []}, "in"),
            "repeated in value": ({"property": "Type", "in": [0, 1, 0.0]}, "in"),
            "in on a ratio": ({"ratio": ["RateField", "MassField"], "in": [0]}, "in"),
            "no comparator": ({"property": "Type"}, "in"),
            "no subject": ({"below": 1}, "property"),
        }
        for label, (clause, key) in cases.items():
            with self.subTest(case=label):
                raw = good_spec()
                raw["statistics"][0]["select"] = [good, clause]
                self.assert_refused(raw, f"statistics[0].select[1].{key}:")

    def test_known_bad_an_empty_or_non_list_select_is_refused(self):
        for value in ([], {"property": "Type", "in": [0]}):
            with self.subTest(value=value):
                raw = good_spec()
                raw["statistics"][0]["select"] = value
                self.assert_refused(raw, "statistics[0].select:")


class TestStoreOverride(LoaderCase):
    """``MIMIC_BENCH_STORE`` replaces the spec's ``store`` and leaves its file alone."""

    def loaded_store(self, value: str | None) -> Path:
        """The fixture spec's store with the variable ``value`` (absent when None)."""
        with mock.patch.dict(os.environ):
            if value is None:
                os.environ.pop(STORE_ENV, None)
            else:
                os.environ[STORE_ENV] = value
            return self.load(good_spec()).store

    def test_the_variable_over_the_spec_as_a_table(self):
        own = self.root / "store"
        elsewhere = self.root / "elsewhere"
        for value, expected in (
            (None, own),
            ("", own),
            (str(elsewhere), elsewhere),
            ("relative-store", Path.cwd().resolve() / "relative-store"),
        ):
            with self.subTest(value=value):
                self.assertEqual(self.loaded_store(value), expected)

    def test_each_shipped_spec_takes_the_override_and_keeps_its_bytes(self):
        paths = sorted((BENCH_DIR / "specs").glob("*-calibration.yaml"))
        self.assertEqual(len(paths), 4)
        target = tmp_path(self) / "elsewhere"
        for path in paths:
            with self.subTest(spec=path.name):
                data = path.read_bytes()
                with mock.patch.dict(os.environ, {STORE_ENV: str(target)}):
                    overridden = load_calibration_spec(path, REPO_ROOT)
                with mock.patch.dict(os.environ):
                    os.environ.pop(STORE_ENV, None)
                    own = load_calibration_spec(path, REPO_ROOT)
                declared = yaml.safe_load(data)["store"]
                self.assertEqual(overridden.store, target)
                self.assertNotEqual(own.declared_store, target)
                self.assertEqual(own.declared_store, None if declared is None else Path(declared))
                self.assertEqual(overridden.source, path)
                self.assertEqual(path.read_bytes(), data)


class TestNullStore(LoaderCase):
    """A null ``store`` loads as no default store; reading it then needs ``MIMIC_BENCH_STORE``."""

    def loaded(self, store=None, *, env: str | None = None):
        raw = good_spec()
        raw["store"] = store
        with mock.patch.dict(os.environ):
            os.environ.pop(STORE_ENV, None)
            if env is not None:
                os.environ[STORE_ENV] = env
            return self.load(raw)

    def test_a_null_store_loads_and_refuses_to_be_read_naming_both_ways_to_give_one(self):
        spec = self.loaded()
        self.assertIsNone(spec.declared_store)
        with self.assertRaises(CalibrationSpecError) as caught:
            _ = spec.store
        message = str(caught.exception)
        self.assertTrue(message.startswith(f"{spec.source}: "), message)
        self.assertIn("--store", message)
        self.assertIn(STORE_ENV, message)

    def test_the_variable_gives_a_null_store_its_path(self):
        target = self.root / "from-env"
        self.assertEqual(self.loaded(env=str(target)).store, target)

    def test_a_store_that_is_neither_null_nor_text_is_refused(self):
        for value in (5, ["a"], {"path": "a"}, True):
            with self.subTest(value=value):
                raw = good_spec()
                raw["store"] = value
                self.assert_refused(raw, "store")

    def test_the_store_key_is_still_required(self):
        raw = good_spec()
        del raw["store"]
        self.assert_refused(raw, "store")


class TestSage16Spec(LoaderCase):
    """The shipped sage16 spec, and each defect (wrong snapshot, bins, h slip) refused by it."""

    def real(self) -> dict:
        """The shipped spec's mapping."""
        return yaml.safe_load(REAL_SPEC.read_text())

    def statistic(self, raw: dict, name: str) -> dict:
        """The named statistic's mapping."""
        return next(entry for entry in raw["statistics"] if entry["name"] == name)

    def test_real_spec_volume_and_snapshots(self):
        """Volume 500^3 x 8 / 512 = 1,953,125 (Mpc/h)^3; each statistic's snapshots as planned."""
        spec = load_calibration_spec(REAL_SPEC, REPO_ROOT)
        self.assertEqual(spec.box.volume, 1953125.0)
        self.assertEqual((spec.box.n_files, spec.box.total_files), (8, 512))
        self.assertEqual(
            {statistic.name: list(statistic.snapshots) for statistic in spec.statistics},
            {
                "smf_z0": [63],
                "smf_z0_driver": [63],
                "bhbm_z0": [63],
                "sfrd": [63, 58, 48, 41, 37, 32, 27],
                "smf_z1p25": [38],
                "smf_z2p25": [31],
            },
        )
        self.assertEqual(spec.inert_control, InertControl("InertControl", (0.1, 10.0), "log"))
        self.assertEqual(spec.switches, (Switch("AGNrecipe", 2),))
        self.assertEqual(spec.substeps, Substeps(10, None, None))
        # sage16's ranges hold 14 entries, 2 of them held, so 12 are searched.
        self.assertEqual(len(spec.parameters.searched), 12)
        self.assertEqual(
            [p.name for p in spec.parameters.held], ["GlobalBaryonFraction", "RecycleFraction"]
        )
        self.assertEqual(
            spec.design,
            Design(
                20261218,
                (
                    DesignSet("design", 1280),
                    DesignSet("validation", 256),
                    DesignSet("pilot", 128),
                    DesignSet("design2", 1280),
                    DesignSet("validation2", 256),
                ),
            ),
        )

    def test_real_spec_smf_z1p25_declares_the_tables_asymmetric_errors(self):
        """The smf_z1p25 target declares the table's err_low_log10_phi and err_up_log10_phi as
        err_low and err_high, each a log10 ``none`` conversion, beside its value column and its
        snapshots. Known-bad: the same declaration naming a column the table lacks is refused."""
        spec = load_calibration_spec(REAL_SPEC, REPO_ROOT)
        muzzin = next(statistic for statistic in spec.statistics if statistic.name == "smf_z1p25")
        target = muzzin.target
        self.assertEqual(
            (target.err_low, target.err_high), ("err_low_log10_phi", "err_up_log10_phi")
        )
        self.assertEqual((target.y, target.err), ("log10_phi", None))
        self.assertEqual(list(muzzin.snapshots), [38])
        errors = {c.role: c for c in target.conversions if c.role in ("err_low", "err_high")}
        self.assertEqual(
            {role: (c.column, c.function, c.scale) for role, c in errors.items()},
            {
                "err_low": ("err_low_log10_phi", "none", "log10"),
                "err_high": ("err_up_log10_phi", "none", "log10"),
            },
        )
        raw = self.real()
        self.statistic(raw, "smf_z1p25")["target"]["err_low"] = "err_lower"
        self.assert_refused(raw, "statistics[4].target", "err_lower", repo_root=REPO_ROOT)

    def test_real_spec_witnesses(self):
        """The Baldry witnesses at row 30 (log10_mass 10.05, phi 0.0058246, sigma_phi 0.00012380 at
        H0 = 70), recomputed here at h = 0.73; and one witness of each other converted table."""
        spec = load_calibration_spec(REAL_SPEC, REPO_ROOT)
        smf = spec.statistics[0].target
        self.assertEqual(
            smf.witnesses,
            (
                Witness(30, "log10_mass", 10.013550359787603, 10.013550359787603),
                Witness(30, "phi", 0.006606030373760934, 0.006606030373760934),
                Witness(30, "sigma_phi", 0.0001404090513119534, 0.0001404090513119534),
            ),
        )
        self.assertAlmostEqual(10.05 - 2 * math.log10(0.73 / 0.7), 10.013550359787603, places=12)
        self.assertAlmostEqual(0.0058246 * (0.73 / 0.7) ** 3, 0.006606030373760934, places=15)
        self.assertAlmostEqual(0.00012380 * (0.73 / 0.7) ** 3, 0.0001404090513119534, places=17)
        by_name = {statistic.name: statistic.target for statistic in spec.statistics}
        # Driver et al. (2022) row 7, 10.125 - 2 log10(0.73 / 0.7) and -2.274 + 3 log10(0.73 / 0.7);
        # Driver et al. (2018) row 9, -1.29 + log10(0.73 / 0.7); Muzzin row 84,
        # 10.021 - 2 log10(0.73 / 0.7) - 0.04 and -2.540 + 3 log10(0.73 / 0.7).
        expected = {
            "smf_z0_driver": [
                (7, "log10_mass", 10.125 - 2 * math.log10(0.73 / 0.7)),
                (7, "log10_phi", -2.274 + 3 * math.log10(0.73 / 0.7)),
            ],
            "sfrd": [(9, "log10_sfrd", -1.29 + math.log10(0.73 / 0.7))],
            "smf_z1p25": [
                (84, "log10_mass", 10.021 - 2 * math.log10(0.73 / 0.7) - 0.04),
                (84, "log10_phi", -2.540 + 3 * math.log10(0.73 / 0.7)),
            ],
        }
        for name, witnesses in expected.items():
            got = by_name[name].witnesses
            self.assertEqual([(w.row, w.column) for w in got], [w[:2] for w in witnesses], name)
            for witness, (_, _, value) in zip(got, witnesses, strict=True):
                self.assertAlmostEqual(witness.actual, value, places=12)
        self.assertEqual(by_name["bhbm_z0"].witnesses, ())

    def test_wrong_snapshot_refused(self):
        """smf_z0 at snapshot 48 (z = 0.509) lies outside its window [0, 0.2]."""
        raw = self.real()
        self.statistic(raw, "smf_z0")["snapshots"] = [48]
        self.assert_refused(raw, "statistics[0].target.comparison_window", repo_root=REPO_ROOT)

    def test_mislabelled_bins_refused(self):
        """smf_z0's edges offset by 0.1 are refused."""
        raw = self.real()
        bins = self.statistic(raw, "smf_z0")["bins"]
        bins["edges"] = [round(edge + 0.1, 10) for edge in bins["edges"]]
        self.assert_refused(raw, "statistics[0].bins.edges[0]", repo_root=REPO_ROOT)

    def test_mass_h_slip_refused_by_the_real_sidecar(self):
        """Baldry's mass converted with h_power 0 contradicts its sidecar's -2."""
        raw = self.real()
        self.statistic(raw, "smf_z0")["target"]["conversion"]["x"]["h_power"] = 0
        self.assert_refused(raw, "statistics[0].target.conversion.x.h_power", repo_root=REPO_ROOT)

    def test_phi_h_slip_refused_by_the_real_sidecar(self):
        """Baldry's phi converted with h_power 0 contradicts its sidecar's 3."""
        raw = self.real()
        self.statistic(raw, "smf_z0")["target"]["conversion"]["y"]["h_power"] = 0
        self.assert_refused(raw, "statistics[0].target.conversion.y.h_power", repo_root=REPO_ROOT)

    def test_density_snapshot_matched_to_the_wrong_driver_row(self):
        """sfrd snapshot 48 (z = 0.509) matched to Driver row 9 (0.82-1.00) is refused."""
        raw = self.real()
        self.statistic(raw, "sfrd")["target"]["matches"][2]["rows"] = [9]
        self.assert_refused(raw, "statistics[3].target.matches[2].rows[0]", repo_root=REPO_ROOT)


class TestSage16SubstepsSpec(unittest.TestCase):
    """The shipped sage16 spec over a SubSteps range, against the spec that holds SubSteps."""

    @classmethod
    def setUpClass(cls):
        with mock.patch.dict(os.environ):
            os.environ.pop(STORE_ENV, None)
            cls.spec = load_calibration_spec(SUBSTEPS_SPEC, REPO_ROOT)
            cls.held = load_calibration_spec(REAL_SPEC, REPO_ROOT)

    def test_substeps_is_1_to_200_on_a_log_scale(self):
        self.assertEqual(
            yaml.safe_load(SUBSTEPS_SPEC.read_text())["substeps"],
            {"range": [1, 200], "scale": "log"},
        )
        self.assertEqual(self.spec.substeps, Substeps(None, (1, 200), "log"))

    def test_only_substeps_sets_and_store_differ_from_the_held_spec(self):
        """Everything else loads alike: every other field of the loaded spec, the design's seed
        included, and every other entry of the YAML. Comments are not loaded."""
        different = {"source", "substeps", "design", "declared_store"}
        for field in dataclasses.fields(self.spec):
            if field.compare and field.name not in different:
                with self.subTest(field=field.name):
                    self.assertEqual(getattr(self.spec, field.name), getattr(self.held, field.name))
        self.assertEqual(self.spec.design.seed, self.held.design.seed)
        mappings = [yaml.safe_load(path.read_text()) for path in (SUBSTEPS_SPEC, REAL_SPEC)]
        for mapping in mappings:
            del mapping["substeps"], mapping["design"]["sets"], mapping["store"]
        self.assertEqual(*mappings)

    def test_the_store_is_null(self):
        self.assertIsNone(yaml.safe_load(SUBSTEPS_SPEC.read_text())["store"])
        self.assertIsNone(self.spec.declared_store)

    def test_the_sets_and_their_seeds(self):
        sizes = {entry.name: entry.size for entry in self.spec.design.sets}
        self.assertEqual(sizes, {"pilot": 128, "design": 2560, "validation": 512})
        self.assertEqual(len({sobol_seed(self.spec, name) for name in sizes}), 3)


if __name__ == "__main__":
    unittest.main()
