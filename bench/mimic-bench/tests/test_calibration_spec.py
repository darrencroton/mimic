"""The calibration spec loader: a known-good fixture, each refusal, and the real sage16 spec.

A fixture repository (a model package with its parameter ranges and template, a simulation's
metadata and scale-factor list, and five small observation tables) is written to a temporary
directory; the known-good spec is checked field by field and each refusal is a one-change copy
of it. The real ``specs/sage16-calibration.yaml`` is loaded against this repository, and the
defects of D4 item 6(c) (a wrong snapshot, mislabelled bins, an h slip) are each shown refused.
A spec without the optional ``substeps`` or ``switches`` is loaded, its ``held_fixed`` listed,
and a run file and design built from it (against a fake Mimic root carrying the test store spec).
"""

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
from mimic_bench.calibration_spec import (  # noqa: E402
    HELD_BY_RANGES,
    HELD_NO_SUBSTEPS,
    HELD_NOT_RANGED,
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
from mimic_bench.design import SUBSTEPS_COLUMN, sobol_columns, sobol_design  # noqa: E402
from mimic_bench.runfile import (  # noqa: E402
    RunFileError,
    build_calibration_run_file,
    check_calibration_template,
    parse_template,
)
from mimic_bench.target_kinds import Conversion, Match, Witness  # noqa: E402

REAL_SPEC = BENCH_DIR / "specs" / "sage16-calibration.yaml"
"""The shipped sage16 calibration spec."""

STORE_SPEC = BENCH_DIR / "tests" / "specs" / "mini-store-test.yaml"
"""The test store spec (sage16 on mini-Millennium), whose template carries ``SubSteps: 10``."""

H = 0.73
"""The fixture simulation's hubble_h."""

TEMPLATE = """\
model:
  name: fixmodel
simulation:
  name: fixsim
modules:
  parameters:
    Alpha: 0.05
    Beta: 3.0
    Gamma: 0.0
    Mode: 2
    Label: some text
"""
"""The fixture run-file template: three ranged parameters and two switches."""

RANGES = """\
parameters:
  - name: Alpha
    description: An efficiency
    range: [0.01, 0.25]
    scale: log
    searched: true
    reason: searched in the fixture
  - name: Beta
    description: A factor held fixed
    range: [0.6, 10.0]
    scale: log
    searched: false
    reason: held in the fixture
  - name: Gamma
    description: A fraction
    range: [0.0, 0.6]
    scale: linear
    searched: true
    reason: searched in the fixture
"""
"""The fixture package's parameter ranges (slice 1's format): Alpha and Gamma searched."""

SIMULATION_INFO = """\
input:
  first_file: 0
  last_file: 7
  tree_name: trees_063
  tree_type: lhalo_binary
  simulation_dir: simulations/fixsim/snapshots
  snapshot_list_file: simulations/fixsim/fixsim.a_list
simulation:
  cosmology:
    omega_matter: 0.25
    omega_lambda: 0.75
    hubble_h: 0.73
  box_size:
    value: 62.5
    units: Mpc/h
    h_convention: carried
"""
"""The fixture simulation: eight tree files of a 62.5 Mpc/h box at h = 0.73."""

A_LIST = "0.25\n0.4\n0.5\n0.8\n1.0\n"
"""Snapshots 0-4 at z = 1/a - 1 = 3, 1.5, 1, 0.25 and 0."""

REDSHIFTS = {0: 3.0, 1: 1.5, 2: 1.0, 3: 0.25, 4: 0.0}
"""The fixture snapshots' redshifts, worked out by hand from :data:`A_LIST`."""


def sidecar(columns: list[tuple[str, str, object, object]], table_h: object = 1) -> str:
    """A sidecar in the observations schema; each column is ``(name, kind, h_power, log)``."""
    lines = [
        "quantity: a fixture",
        "paper: none",
        "source: the test",
        "redshift: not stated",
        "columns:",
    ]
    for name, kind, h_power, log in columns:
        lines.append(
            f"  - {{name: {name}, kind: {kind}, units: none, h_power: {h_power}, log: {log}}}"
        )
    lines += [f"table_h: {table_h}", "imf: not stated", "errors: not stated"]
    lines.append('checked: "not checked: a fixture"')
    return "\n".join(lines) + "\n"


MF_COLUMNS = [("log10_mass", "number", -2, "true"), ("phi", "number", 3, "false")]
MF_COLUMNS.append(("sigma_phi", "number", 3, "false"))
MF_ROWS = "log10_mass,phi,sigma_phi\n9.05,0.02,0.002\n9.15,0.01,0.001\n9.25,0.005,0.0005\n"
MF_NOT_STATED = [(name, kind, "not stated", log) for name, kind, _, log in MF_COLUMNS]

TABLES = {
    # A mass function with numeric sidecar h powers, as Baldry's: centres 9.05, 9.15, 9.25.
    "fixmf": (sidecar(MF_COLUMNS), MF_ROWS),
    # The same values with every h power "not stated", so only a witness can catch an h slip.
    "fixmf_ns": (sidecar(MF_NOT_STATED), MF_ROWS),
    # Two samples labelled by z_low, rows in descending mass, unevenly spaced (0.098, 0.099 dex).
    "fixmulti": (
        sidecar(
            [
                ("z_low", "number", 0, "false"),
                ("log10_mass", "number", "not stated", "not stated"),
                ("log10_phi", "number", "not stated", "true"),
            ],
            table_h=0.7,
        ),
        "z_low,log10_mass,log10_phi\n1.0,10.197,-3.0\n1.0,10.098,-2.8\n1.0,10.0,-2.6\n"
        "2.0,11.0,-4.0\n2.0,10.9,-3.8\n",
    ),
    # A density by redshift row, as Driver's.
    "fixdensity": (
        sidecar(
            [
                ("z_min", "number", 0, "false"),
                ("z_max", "number", 0, "false"),
                ("log10_sfrd", "number", "not stated", "true"),
            ],
            table_h=0.7,
        ),
        "z_min,z_max,log10_sfrd\n0.02,0.08,-1.9\n0.2,0.3,-1.8\n0.9,1.1,-1.3\n1.4,1.6,-1.2\n",
    ),
    # Individual galaxies for a binned median.
    "fixmedian": (
        sidecar(
            [
                ("log10_msph", "number", "not stated", "true"),
                ("log10_mbh", "number", "not stated", "true"),
            ],
            table_h="not stated",
        ),
        "log10_msph,log10_mbh\n9.5,6.5\n10.5,7.5\n",
    ),
}
"""The fixture observation tables: stem -> (sidecar, CSV)."""

# Witness values of fixmf row 1, worked out here rather than by the conversion functions:
# log10 M + h_power x log10(h / table_h) + imf_shift = 9.15 - 2 log10(0.73) - 0.26, and
# phi x (h / table_h)^3 = 0.01 x 0.73^3 = 0.00389017, sigma 0.001 x 0.73^3 = 0.000389017.
WITNESS_MASS = 9.15 - 2.0 * math.log10(0.73) - 0.26
WITNESS_PHI = 0.01 * 0.389017
WITNESS_SIGMA = 0.001 * 0.389017


def none_conversion(note: str = "not converted in the fixture", scale: str | None = None) -> dict:
    """A ``none`` conversion with its note, and its ``scale`` when given (a value or error column
    needs one; the coordinate ``x`` takes none)."""
    conversion = {"function": "none", "note": note}
    if scale is not None:
        conversion["scale"] = scale
    return conversion


def good_spec() -> dict:
    """The known-good fixture spec, as the mapping its YAML holds."""
    return {
        "model": "fixmodel",
        "simulation": "fixsim",
        "template": "models/fixmodel/input/run.yaml",
        "box": {"first_file": 0, "last_file": 3},
        "substeps": {"range": [10, 50], "scale": "log"},
        "parameters": {
            "from_metadata": True,
            "overrides": [{"name": "Alpha", "range": [0.02, 0.2]}],
        },
        "inert_control": {"name": "Inert", "range": [0.1, 10], "scale": "log"},
        "switches": {"Mode": 2, "Label": "some text"},
        "statistics": [
            {
                "name": "mf",
                "kind": "mass_function",
                "property": "MassField",
                "snapshots": [4],
                "bins": {"edges": [9.0, 9.1, 9.2, 9.3]},
                "target": {
                    "table": "fixmf",
                    "x": "log10_mass",
                    "y": "phi",
                    "err": "sigma_phi",
                    "comparison_window": [0.0, 0.2],
                    "conversion": {
                        "x": {
                            "function": "convert_log_mass",
                            "h_power": -2,
                            "table_h": 1,
                            "imf_shift_dex": -0.26,
                        },
                        "y": {"function": "convert_density", "h_power": 3},
                        "err": {"function": "convert_density", "h_power": 3, "table_h": 1},
                    },
                    "witnesses": [
                        {"row": 1, "column": "log10_mass", "expected": WITNESS_MASS},
                        {"row": 1, "column": "phi", "expected": WITNESS_PHI},
                        {"row": 1, "column": "sigma_phi", "expected": WITNESS_SIGMA},
                    ],
                },
            },
            {
                "name": "multi",
                "kind": "mass_function",
                "property": "MassField",
                "snapshots": [2],
                # Centres 10.0, 10.098, 10.197 (sorted): mirrored ends 10.0 - 0.049 and
                # 10.197 + 0.0495, midpoints 10.049 and 10.1475.
                "bins": {"edges": [9.951, 10.049, 10.1475, 10.2465]},
                "target": {
                    "table": "fixmulti",
                    "label_column": "z_low",
                    "label": 1.0,
                    "x": "log10_mass",
                    "y": "log10_phi",
                    "comparison_window": [0.9, 1.1],
                    "conversion": {"x": none_conversion(), "y": none_conversion(scale="log10")},
                },
            },
            {
                "name": "median",
                "kind": "binned_median",
                "x_property": "XField",
                "y_property": "YField",
                "snapshots": [4],
                "bins": {"edges": [9.0, 10.0, 11.0]},
                "min_count": 2,
                "target": {
                    "table": "fixmedian",
                    "x": "log10_msph",
                    "y": "log10_mbh",
                    "comparison_window": [0.0, 0.1],
                    "conversion": {"x": none_conversion(), "y": none_conversion(scale="log10")},
                },
            },
            {
                "name": "dens",
                "kind": "density",
                "property": "RateField",
                "snapshots": [4, 3, 2],
                "target": {
                    "table": "fixdensity",
                    "y": "log10_sfrd",
                    "comparison_window": [0.0, 2.0],
                    "matches": [
                        {"snapshot": 4, "rows": [0], "window": [0.0, 0.08]},
                        {"snapshot": 3, "rows": [1]},
                        {"snapshot": 2, "rows": [2]},
                    ],
                    "conversion": {"y": none_conversion("h power not stated", "log10")},
                },
            },
        ],
        "design": {"seed": 7, "sets": [{"name": "a", "size": 4}, {"name": "b", "size": 2}]},
        "store": "store",
    }


def write_fixture_repository(root: Path) -> None:
    """Write the fixture model package, simulation and observation tables under ``root``."""
    package = root / "models" / "fixmodel"
    (package / "input").mkdir(parents=True)
    (package / "input" / "run.yaml").write_text(TEMPLATE)
    (package / "parameter_ranges.yaml").write_text(RANGES)
    simulation = root / "simulations" / "fixsim"
    simulation.mkdir(parents=True)
    (simulation / "simulation_info.yaml").write_text(SIMULATION_INFO)
    (simulation / "fixsim.a_list").write_text(A_LIST)
    observations = root / "observations"
    observations.mkdir()
    for stem, (meta, rows) in TABLES.items():
        (observations / f"{stem}.yaml").write_text(meta)
        (observations / f"{stem}.csv").write_text(rows)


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

    def assert_refused(self, raw: dict | str, key: str, *fragments: str, repo_root=None) -> str:
        """Assert ``raw`` is refused, naming the spec file first, then ``key`` and ``fragments``."""
        path = self.write_spec(raw, repo_root)
        with self.assertRaises(CalibrationSpecError) as caught:
            load_calibration_spec(path, repo_root or self.root)
        message = str(caught.exception)
        self.assertTrue(message.startswith(f"{path}: "), f"file not named first: {message}")
        self.assertIn(key, message)
        for fragment in fragments:
            self.assertIn(fragment, message)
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
    """One known-bad case per refusal, each a one-change copy of the known-good spec."""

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
        self.assert_refused(raw, "extra: unknown key")

    def test_missing_key(self):
        """A missing top-level key is refused."""
        raw = self.changed(lambda raw: raw.pop("design"))
        self.assert_refused(raw, "design: required key is missing")

    def test_repeated_key(self):
        """A key repeated in one mapping is refused, not silently overridden."""
        text = yaml.safe_dump(good_spec(), sort_keys=False) + "model: fixmodel\n"
        self.assert_refused(text, "model: key is repeated")

    def test_model_mismatch(self):
        """A spec model that is not the template's ``model.name`` is refused."""
        raw = self.changed(lambda raw: raw.update(model="other"))
        self.assert_refused(raw, "template:", "model.name 'fixmodel'", "'other'")

    def test_simulation_mismatch(self):
        """A spec simulation that is not the template's ``simulation.name`` is refused."""
        raw = self.changed(lambda raw: raw.update(simulation="millennium"))
        self.assert_refused(raw, "template:", "simulation.name 'fixsim'")

    # Box and substeps.

    def test_box_outside_the_simulation_range(self):
        """A last file beyond the simulation's ``input.last_file`` (7) is refused."""
        raw = self.changed(lambda raw: raw["box"].update(last_file=8))
        self.assert_refused(raw, "box:", "last_file <= 7")

    def test_box_reversed(self):
        """A first file after the last file is refused."""
        raw = self.changed(lambda raw: raw["box"].update(first_file=4))
        self.assert_refused(raw, "box:", "first_file <= last_file")

    def test_bad_substeps(self):
        """Reversed or non-integer bounds, a linear scale, and a fixed value of 0 are refused."""
        cases = [
            ({"range": [50, 10], "scale": "log"}, "substeps.range"),
            ({"range": [0, 10], "scale": "log"}, "substeps.range"),
            ({"range": [10.0, 50], "scale": "log"}, "substeps.range"),
            ({"range": [10, 50], "scale": "linear"}, "substeps.scale"),
            ({"fixed": 0}, "substeps.fixed"),
            ({"fixed": 10, "scale": "log"}, "substeps.scale: unknown key"),
        ]
        for value, key in cases:
            with self.subTest(value=value):
                raw = self.changed(lambda raw, value=value: raw.update(substeps=value))
                self.assert_refused(raw, key)

    # Parameters, inert control and switches.

    def test_override_of_an_unsearched_parameter(self):
        """Beta is held in the metadata, so it cannot be overridden."""
        raw = self.changed(lambda raw: raw["parameters"].update(overrides=[{"name": "Beta"}]))
        self.assert_refused(raw, "parameters.overrides[0].name", "held, not searched")

    def test_override_of_an_unknown_parameter(self):
        """A name absent from the parameter ranges is refused."""
        overrides = [{"name": "Nope", "scale": "log"}]
        raw = self.changed(lambda raw: raw["parameters"].update(overrides=overrides))
        self.assert_refused(raw, "parameters.overrides[0].name", "'Nope'")

    def test_override_validated_as_in_metadata(self):
        """An override must leave a valid range: low < high, log above 0, default inside."""
        cases = [
            ({"name": "Alpha", "range": [0.2, 0.02]}, "parameters.overrides[0].range"),
            ({"name": "Gamma", "scale": "log"}, "parameters.overrides[0].scale"),
            ({"name": "Alpha", "range": [0.1, 0.2]}, "parameters.overrides[0].range"),
            ({"name": "Alpha"}, "parameters.overrides[0]: an override must replace"),
        ]
        for override, key in cases:
            with self.subTest(override=override):
                raw = self.changed(lambda raw, o=override: raw["parameters"].update(overrides=[o]))
                self.assert_refused(raw, key)

    def test_inert_name_colliding_with_a_template_parameter(self):
        """The inert control must not be a parameter of the template."""
        raw = self.changed(lambda raw: raw["inert_control"].update(name="Mode"))
        self.assert_refused(raw, "inert_control.name", "is a parameter of the template")

    def test_switch_value_differing_from_the_template(self):
        """A switch held at a value other than the template's is refused."""
        raw = self.changed(lambda raw: raw["switches"].update(Mode=3))
        self.assert_refused(raw, "switches.Mode", "differs from the template's value 2")

    def test_switch_compared_as_numbers_or_text(self):
        """2.0 equals 2 as numbers; text is compared as text."""
        raw = self.changed(lambda raw: raw["switches"].update(Mode=2.0))
        self.assertEqual(self.load(raw).switches[0], Switch("Mode", 2.0))
        raw = self.changed(lambda raw: raw["switches"].update(Label="other text"))
        self.assert_refused(raw, "switches.Label")

    def test_unaccounted_template_parameter(self):
        """A template parameter with neither a range nor a switch is refused."""
        raw = self.changed(lambda raw: raw["switches"].pop("Label"))
        self.assert_refused(raw, "switches:", "Label", "neither a declared range nor a switch")

    def test_switch_with_a_declared_range(self):
        """A ranged parameter cannot also be declared a switch."""
        raw = self.changed(lambda raw: raw["switches"].update(Beta=3.0))
        self.assert_refused(raw, "switches.Beta", "declared range")

    # Statistics.

    def test_duplicate_statistic_name(self):
        """Statistic names are unique."""
        raw = self.changed(lambda raw: raw["statistics"][1].update(name="mf"))
        self.assert_refused(raw, "statistics[1].name", "repeated")

    def test_unknown_kind(self):
        """A kind outside mass_function, binned_median and density is refused."""
        raw = self.changed(lambda raw: raw["statistics"][0].update(kind="luminosity_function"))
        self.assert_refused(raw, "statistics[0].kind")

    def test_key_not_of_the_kind(self):
        """A mass function takes no ``min_count``; a density takes no bins."""
        raw = self.changed(lambda raw: raw["statistics"][0].update(min_count=5))
        self.assert_refused(raw, "statistics[0].min_count: unknown key")
        raw = self.changed(lambda raw: raw["statistics"][3].update(bins={"edges": [0, 1]}))
        self.assert_refused(raw, "statistics[3].bins: unknown key")

    def test_mass_function_takes_exactly_one_snapshot(self):
        """Two snapshots for a mass function are refused."""
        raw = self.changed(lambda raw: raw["statistics"][0].update(snapshots=[4, 3]))
        self.assert_refused(raw, "statistics[0].snapshots", "exactly one snapshot")

    def test_snapshot_beyond_the_scale_factor_list(self):
        """A snapshot the simulation's a_list does not list is refused."""
        raw = self.changed(lambda raw: raw["statistics"][3].update(snapshots=[4, 3, 5]))
        self.assert_refused(raw, "statistics[3].snapshots[2]", "lists 5 scale factors")

    def test_missing_column(self):
        """A named column absent from the table is refused."""
        raw = self.changed(lambda raw: self.target(raw).update(y="nope"))
        self.assert_refused(raw, "statistics[0].target.y", "no column 'nope'")

    def test_unknown_table(self):
        """A table stem absent from observations/ is refused."""
        raw = self.changed(lambda raw: self.target(raw).update(table="absent"))
        self.assert_refused(raw, "statistics[0].target.table", "'absent'")

    def test_label_selecting_no_row(self):
        """A label no row carries is refused; a label without its column is refused."""
        raw = self.changed(lambda raw: self.target(raw, 1).update(label=3.0))
        self.assert_refused(raw, "statistics[1].target.label", "no row")
        raw = self.changed(lambda raw: self.target(raw, 1).pop("label_column"))
        self.assert_refused(raw, "statistics[1].target", "label_column and label")

    def test_snapshot_outside_the_comparison_window(self):
        """Snapshot 2 (z = 1) cannot be compared with a table at 0 <= z <= 0.2."""
        raw = self.changed(lambda raw: raw["statistics"][0].update(snapshots=[2]))
        self.assert_refused(raw, "statistics[0].target.comparison_window", "snapshot 2 (z = 1.0)")

    # Density matches.

    def test_density_snapshot_matched_to_a_row_for_another_redshift(self):
        """Snapshot 3 (z = 0.25) matched to row 2 (0.9-1.1) is refused."""
        raw = self.changed(lambda raw: self.target(raw, 3)["matches"][1].update(rows=[2]))
        self.assert_refused(
            raw, "statistics[3].target.matches[1].rows[0]", "does not hold snapshot 3"
        )

    def test_density_z0_row_without_its_window(self):
        """Row 0 (0.02-0.08) does not hold z = 0 unless the match carries its own window."""
        raw = self.changed(lambda raw: self.target(raw, 3)["matches"][0].pop("window"))
        self.assert_refused(raw, "statistics[3].target.matches[0].rows[0]")

    def test_density_match_window_must_hold_the_rows_and_the_snapshot(self):
        """A match window narrower than its row, or excluding the snapshot, is refused."""
        raw = self.changed(lambda raw: self.target(raw, 3)["matches"][0].update(window=[0.0, 0.05]))
        self.assert_refused(raw, "statistics[3].target.matches[0].rows[0]", "inside")
        raw = self.changed(lambda raw: self.target(raw, 3)["matches"][1].update(window=[0.0, 0.2]))
        self.assert_refused(raw, "statistics[3].target.matches[1].window")

    def test_density_snapshot_without_a_match(self):
        """Every density snapshot needs a match, and a density needs matches."""
        raw = self.changed(lambda raw: self.target(raw, 3)["matches"].pop())
        self.assert_refused(raw, "statistics[3].target.matches", "snapshot(s) 2")
        raw = self.changed(lambda raw: self.target(raw, 3).pop("matches"))
        self.assert_refused(raw, "statistics[3].target.matches: required key is missing")

    def test_matches_only_for_a_density(self):
        """A mass function takes no matches."""
        raw = self.changed(lambda raw: self.target(raw).update(matches=[]))
        self.assert_refused(raw, "statistics[0].target.matches: unknown key")

    # Conversions: the sidecar layer.

    def test_conversion_contradicting_the_sidecar_h_power(self):
        """A mass conversion with h_power -1 where the sidecar says -2 is refused."""
        raw = self.changed(lambda raw: self.target(raw)["conversion"]["x"].update(h_power=-1))
        self.assert_refused(raw, "statistics[0].target.conversion.x.h_power", "-2")

    def test_none_on_a_column_with_a_non_zero_sidecar_h_power(self):
        """``none`` on phi (sidecar h_power 3) is refused."""
        raw = self.changed(
            lambda raw: self.target(raw)["conversion"].update(y=none_conversion(scale="linear"))
        )
        self.assert_refused(raw, "statistics[0].target.conversion.y.function", "h_power 3")

    def test_none_without_a_note(self):
        """``function: none`` needs a one-line note saying why."""
        raw = self.changed(
            lambda raw: self.target(raw, 1)["conversion"].update(y={"function": "none"})
        )
        self.assert_refused(raw, "statistics[1].target.conversion.y.note: required key")
        note = {"function": "none", "note": "two\nlines", "scale": "log10"}
        raw = self.changed(lambda raw: self.target(raw, 1)["conversion"].update(y=note))
        self.assert_refused(raw, "statistics[1].target.conversion.y.note", "one line")

    def test_conversion_for_every_column_used_and_no_other(self):
        """A used column without a conversion, or a conversion for an unused role, is refused."""
        raw = self.changed(lambda raw: self.target(raw)["conversion"].pop("err"))
        self.assert_refused(raw, "statistics[0].target.conversion.err: required key")
        raw = self.changed(
            lambda raw: self.target(raw, 1)["conversion"].update(err=none_conversion())
        )
        self.assert_refused(raw, "statistics[1].target.conversion.err: unknown key")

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
        self.assert_refused(raw, "statistics[2].target.conversion.x.table_h: required")

    # Conversions: the witness layer.

    def test_converted_column_without_a_witness(self):
        """Every converted column needs a witness."""
        raw = self.changed(lambda raw: self.target(raw)["witnesses"].pop())
        self.assert_refused(raw, "statistics[0].target.witnesses", "sigma_phi have no witness")

    def test_witness_of_an_unconverted_column(self):
        """A witness of a ``none`` column would be tautological, so it is refused."""
        witness = [{"row": 0, "column": "log10_mass", "expected": 10.197}]
        raw = self.changed(lambda raw: self.target(raw, 1).update(witnesses=witness))
        self.assert_refused(raw, "statistics[1].target.witnesses[0].column", "not a converted")

    def test_mass_witness_off_by_1e_5(self):
        """A mass witness 1e-5 dex away from the conversion's value is refused (tolerance 1e-6)."""
        raw = self.changed(
            lambda raw: self.target(raw)["witnesses"][0].update(expected=WITNESS_MASS + 1e-5)
        )
        self.assert_refused(raw, "statistics[0].target.witnesses[0].expected")

    def test_density_witness_for_phi_converted_with_h_power_0(self):
        """On a table with no stated h power, phi converted with h_power 0 fails its witness."""

        def edit(raw):
            self.target(raw)["table"] = "fixmf_ns"
            self.target(raw)["conversion"]["y"]["h_power"] = 0

        message = self.assert_refused(
            self.changed(edit), "statistics[0].target.witnesses[1].expected"
        )
        self.assertIn("gives 0.01,", message)

    def test_mass_witness_catches_h_power_0_alone(self):
        """With no stated h power, the mass converted with h_power 0 fails its witness."""

        def edit(raw):
            self.target(raw)["table"] = "fixmf_ns"
            self.target(raw)["conversion"]["x"]["h_power"] = 0

        self.assert_refused(self.changed(edit), "statistics[0].target.witnesses[0].expected")

    # Bins.

    def test_edge_not_at_a_midpoint(self):
        """An inner edge away from the midpoint of its two centres is refused (uneven table)."""
        raw = self.changed(
            lambda raw: raw["statistics"][1]["bins"].update(edges=[9.951, 10.05, 10.1475, 10.2465])
        )
        self.assert_refused(raw, "statistics[1].bins.edges[1]", "midpoint")

    def test_outer_edge_not_mirrored(self):
        """An outer edge that is not mirrored from its centre is refused."""
        raw = self.changed(
            lambda raw: raw["statistics"][1]["bins"].update(edges=[9.95, 10.049, 10.1475, 10.2465])
        )
        self.assert_refused(raw, "statistics[1].bins.edges[0]", "mirror")

    def test_bins_offset_by_one_table_bin(self):
        """Edges shifted by one bin (0.1) mislabel every bin and are refused."""
        raw = self.changed(
            lambda raw: raw["statistics"][0]["bins"].update(edges=[9.1, 9.2, 9.3, 9.4])
        )
        self.assert_refused(raw, "statistics[0].bins.edges[0]")

    def test_wrong_number_of_edges(self):
        """Fewer edges than table bins plus one are refused."""
        raw = self.changed(lambda raw: raw["statistics"][0]["bins"].update(edges=[9.0, 9.1, 9.2]))
        self.assert_refused(raw, "statistics[0].bins.edges", "3 edges for 3 table bins")

    def test_unsorted_edges(self):
        """Edges that are not strictly increasing are refused, for any kind."""
        raw = self.changed(lambda raw: raw["statistics"][2]["bins"].update(edges=[9.0, 11.0, 10.0]))
        self.assert_refused(raw, "statistics[2].bins.edges[2]", "strictly increasing")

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
        """Known-good (n06's spec shape): Beta held by the ranges, Mode and Label switches, in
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
        self.assert_refused(raw, "switches:", "Label", "neither a declared range nor a switch")

    def test_without_substeps_the_template_must_carry_an_integer_substeps(self):
        """Known-bad: no SubSteps in the template, or one that is not an integer of at least 1."""
        self.assert_refused(self.without("substeps"), "substeps:", "has no SubSteps")
        for text in ("SubSteps: 0\n", "SubSteps: ten\n", "SubSteps: true\n", "SubSteps: 1.5\n"):
            with self.subTest(text=text):
                self.with_substeps(text)
                self.assert_refused(self.without("substeps"), "substeps:", "not an integer")

    def test_the_real_spec_holds_its_ranges_held_parameter_and_its_switch(self):
        spec = load_calibration_spec(REAL_SPEC, REPO_ROOT)
        self.assertEqual(
            spec.held_fixed,
            (
                HeldValue("modules.parameters.GlobalBaryonFraction", 0.17, HELD_BY_RANGES),
                HeldValue("modules.parameters.AGNrecipe", 2, HELD_SWITCH),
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
                self.assert_refused(raw, "statistics[0].held_back", "must be true or false")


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
        self.assertEqual(len(paths), 3)
        target = tmp_path(self) / "elsewhere"
        for path in paths:
            with self.subTest(spec=path.name):
                data = path.read_bytes()
                with mock.patch.dict(os.environ, {STORE_ENV: str(target)}):
                    overridden = load_calibration_spec(path, REPO_ROOT)
                with mock.patch.dict(os.environ):
                    os.environ.pop(STORE_ENV, None)
                    own = load_calibration_spec(path, REPO_ROOT)
                self.assertEqual(overridden.store, target)
                self.assertNotEqual(own.store, target)
                self.assertEqual(own.store, Path(yaml.safe_load(data)["store"]))
                self.assertEqual(overridden.source, path)
                self.assertEqual(path.read_bytes(), data)


class TestSage16Spec(LoaderCase):
    """The shipped sage16 spec, and the D4 item 6(c) defects each refused by the loader."""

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
                "bhbm_z0": [63],
                "sfrd": [63, 58, 48, 41, 37, 32, 27],
                "smf_z1p25": [37],
                "smf_z2p25": [32],
                "smd": [63, 48, 41, 37, 32, 27],
            },
        )
        self.assertEqual(spec.inert_control, InertControl("InertControl", (0.1, 10.0), "log"))
        self.assertEqual(spec.switches, (Switch("AGNrecipe", 2),))
        self.assertEqual(len(spec.parameters.searched), 13)
        self.assertEqual([p.name for p in spec.parameters.held], ["GlobalBaryonFraction"])
        self.assertEqual(
            spec.design, Design(20261124, (DesignSet("design", 1280), DesignSet("validation", 256)))
        )

    def test_real_spec_smd_declares_the_tables_asymmetric_errors(self):
        """R16: the smd target declares the table's err_minus and err_plus as err_low and
        err_high (the keys the Muzzin targets use), each a log10 ``none`` conversion; the
        statistic's snapshots, its value column and its matches are unchanged. Known-bad: the
        same declaration naming a column the table lacks is refused."""
        spec = load_calibration_spec(REAL_SPEC, REPO_ROOT)
        smd = next(statistic for statistic in spec.statistics if statistic.name == "smd")
        target = smd.target
        self.assertEqual((target.err_low, target.err_high), ("err_minus", "err_plus"))
        self.assertEqual((target.y, target.err), ("log10_rho", None))
        self.assertEqual(list(smd.snapshots), [63, 48, 41, 37, 32, 27])
        muzzin = next(s for s in spec.statistics if s.name == "smf_z1p25").target
        self.assertEqual(
            (muzzin.err_low, muzzin.err_high), ("err_low_log10_phi", "err_up_log10_phi")
        )
        raw = self.real()
        self.statistic(raw, "smd")["target"]["err_low"] = "err_lower"
        self.assert_refused(raw, "statistics[5].target", "err_lower", repo_root=REPO_ROOT)

    def test_real_spec_witnesses(self):
        """The Baldry witnesses at row 30 (log10_mass 10.05), recomputed here at h = 0.73."""
        spec = load_calibration_spec(REAL_SPEC, REPO_ROOT)
        smf = spec.statistics[0].target
        self.assertEqual(
            smf.witnesses,
            (
                Witness(30, "log10_mass", 10.06335427975909, 10.06335427975909),
                Witness(30, "phi", 0.007338805704999999, 0.007338805704999999),
                Witness(30, "sigma_phi", 0.0009579154607999999, 0.0009579154607999999),
            ),
        )
        self.assertAlmostEqual(10.05 - 2 * math.log10(0.73) - 0.26, 10.06335427975909, places=12)
        self.assertAlmostEqual(1.8865e-02 * 0.73**3, 0.007338805704999999, places=15)

    def test_wrong_snapshot_refused(self):
        """smf_z0 at snapshot 48 (z = 0.509) lies outside its window [0, 0.2]."""
        raw = self.real()
        self.statistic(raw, "smf_z0")["snapshots"] = [48]
        self.assert_refused(
            raw, "statistics[0].target.comparison_window", "snapshot 48", repo_root=REPO_ROOT
        )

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
        self.assert_refused(
            raw, "statistics[0].target.conversion.x.h_power", "-2", repo_root=REPO_ROOT
        )

    def test_phi_h_slip_refused_by_the_real_sidecar(self):
        """Baldry's phi converted with h_power 0 contradicts its sidecar's 3."""
        raw = self.real()
        self.statistic(raw, "smf_z0")["target"]["conversion"]["y"]["h_power"] = 0
        self.assert_refused(
            raw, "statistics[0].target.conversion.y.h_power", "3", repo_root=REPO_ROOT
        )

    def test_density_snapshot_matched_to_the_wrong_driver_row(self):
        """sfrd snapshot 48 (z = 0.509) matched to Driver row 9 (0.82-1.00) is refused."""
        raw = self.real()
        self.statistic(raw, "sfrd")["target"]["matches"][2]["rows"] = [9]
        self.assert_refused(raw, "statistics[2].target.matches[2].rows[0]", repo_root=REPO_ROOT)


if __name__ == "__main__":
    unittest.main()
