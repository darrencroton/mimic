"""Parameter ranges in package metadata: the reader's records and each of its refusals.

A fixture package and run-file template are written to a temporary directory for the control and
the refusals; one test reads the real sage16 package against its Millennium run file.
"""

import os
import re
import sys
import unittest
from pathlib import Path

import yaml

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from common import REPO_ROOT, tmp_path  # noqa: E402
from mimic_bench.metadata import (  # noqa: E402
    RANGES_FILENAME,
    MetadataError,
    ParameterRange,
    read_parameter_modules,
    read_parameter_ranges,
)

TEMPLATE_TEXT = """\
model:
  name: fixture
modules:
  parameters:
    Alpha: 0.05
    Beta: 3.0
    Gamma: 0.0
    Delta: 2
    Switch: 2
    Label: some text
    Flag: true
"""
"""A fixture run-file template: four numeric parameters, a switch and two non-numbers."""

GOOD_ENTRIES = [
    {
        "name": "Alpha",
        "description": "An efficiency",
        "range": "[0.01, 0.25]",
        "scale": "log",
        "searched": "true",
        "reason": "searched in the fixture",
    },
    {
        "name": "Beta",
        "description": "A factor held fixed",
        "range": "[0.6, 10.0]",
        "scale": "log",
        "searched": "false",
        "reason": "held in the fixture",
    },
    {
        "name": "Gamma",
        "description": "A fraction whose default is the lower bound",
        "range": "[0.0, 0.6]",
        "scale": "linear",
        "searched": "true",
        "reason": "the default equals a bound",
    },
    {
        "name": "Delta",
        "description": "An integer-valued default",
        "range": "[1, 4]",
        "scale": "linear",
        "searched": "true",
        "reason": "integers read as numbers",
    },
]
"""The known-good entries, each value written as its YAML text."""

EXPECTED_RECORDS = [
    ParameterRange(
        name="Alpha",
        description="An efficiency",
        default=0.05,
        range=(0.01, 0.25),
        scale="log",
        searched=True,
        reason="searched in the fixture",
    ),
    ParameterRange(
        name="Beta",
        description="A factor held fixed",
        default=3.0,
        range=(0.6, 10.0),
        scale="log",
        searched=False,
        reason="held in the fixture",
    ),
    ParameterRange(
        name="Gamma",
        description="A fraction whose default is the lower bound",
        default=0.0,
        range=(0.0, 0.6),
        scale="linear",
        searched=True,
        reason="the default equals a bound",
    ),
    ParameterRange(
        name="Delta",
        description="An integer-valued default",
        default=2.0,
        range=(1.0, 4.0),
        scale="linear",
        searched=True,
        reason="integers read as numbers",
    ),
]
"""The records :data:`GOOD_ENTRIES` must give, written out by hand in file order."""

SAGE16_RULES = {
    "SfrEfficiency": ["factor 5 above", "factor 50 below", "0.05"],
    "StarFormingDiskFactor": ["factor 5 below", "10/3 above", "3.0"],
    "FeedbackReheatingEpsilon": ["factor 5 below", "10/3 above", "3.0"],
    "FeedbackEjectionEfficiency": ["factor 5 either side", "0.3"],
    "ReIncorporationFactor": ["factor 5 either side", "0.15"],
    "RadioModeEfficiency": ["factor 5 above", "factor 50 below", "0.08"],
    "BlackHoleGrowthRate": ["factor 5 either side", "0.015"],
    "QuasarModeEfficiency": ["factor 5 above", "factor 50 below", "0.005"],
    "FracZleaveDisk": ["from 0 to 0.6", "lower bound"],
    "ThresholdMajorMerger": ["from 0.1 to 0.5", "factor 3 below", "5/3 above", "0.3"],
    "ThresholdSatDisruption": ["factor 4 either side", "1.0"],
}
"""The words of the range rule each sage16 reason set about the shipped value must state, each
of them also stating that it is not a literature bound."""

SAGE16_OTHER_REASONS = {
    "RecycleFraction": ["0.43", "Chabrier (2003, PASP 115, 763)", "not searched"],
    "Yield": ["Vincenzo", "Krumholz", "Peeples", "Griffith", "Chabrier"],
}
"""The words the two sage16 reasons not set about the shipped value must state: the recycling
fraction held at the run file's value for a fixed initial mass function, and the yield range
read from the literature."""

SAGE16_EXPECTED = [
    ("GlobalBaryonFraction", (0.10, 0.20), "linear", False),
    ("SfrEfficiency", (0.001, 0.25), "log", True),
    ("StarFormingDiskFactor", (0.6, 10.0), "log", True),
    ("FeedbackReheatingEpsilon", (0.6, 10.0), "log", True),
    ("FeedbackEjectionEfficiency", (0.06, 1.5), "log", True),
    ("ReIncorporationFactor", (0.03, 0.75), "log", True),
    ("RadioModeEfficiency", (0.0016, 0.4), "log", True),
    ("BlackHoleGrowthRate", (0.003, 0.075), "log", True),
    ("QuasarModeEfficiency", (0.0001, 0.025), "log", True),
    ("RecycleFraction", (0.2, 0.6), "linear", False),
    ("Yield", (0.015, 0.040), "log", True),
    ("FracZleaveDisk", (0.0, 0.6), "linear", True),
    ("ThresholdMajorMerger", (0.1, 0.5), "linear", True),
    ("ThresholdSatDisruption", (0.25, 4.0), "log", True),
]
"""The sage16 entries, written out from the range file: name, range, scale, searched. Twelve are
searched: the fourteen less GlobalBaryonFraction and RecycleFraction, which are held."""

SAGE16_DESCRIPTIONS = {
    "Yield": "Metal yield per unit stellar mass formed",
}
"""The one sage16 description that is not the run file's comment beside the parameter: that
comment gives the yield per unit stellar mass where it is per unit mass of stars formed."""


def ranges_text(entries: list[dict], header: str = "parameters:\n") -> str:
    """The YAML text of a ranges file holding ``entries``, each key in its dict's order."""
    lines = [header.rstrip("\n")]
    for entry in entries:
        for position, (key, value) in enumerate(entry.items()):
            lines.append(f"  {'- ' if position == 0 else '  '}{key}: {value}")
    return "\n".join(lines) + "\n"


def with_change(index: int, **changes) -> list[dict]:
    """A copy of :data:`GOOD_ENTRIES` with entry ``index``'s values replaced by ``changes``."""
    entries = [dict(entry) for entry in GOOD_ENTRIES]
    entries[index].update(changes)
    return entries


class TestReadParameterRanges(unittest.TestCase):
    """The reader returns the declared records and refuses each malformed declaration."""

    def write_package(self, ranges: str | None, template: str = TEMPLATE_TEXT) -> tuple[Path, Path]:
        """Write a fixture package (with ``ranges`` unless None) and template; their paths."""
        root = tmp_path(self)
        package = root / "package"
        package.mkdir()
        if ranges is not None:
            (package / RANGES_FILENAME).write_text(ranges)
        template_path = root / "template.yaml"
        template_path.write_text(template)
        return package, template_path

    def assert_refused(self, ranges: str | None, *keys: str, template: str = TEMPLATE_TEXT):
        """Assert the fixture is refused with a message naming the file and each key."""
        package, template_path = self.write_package(ranges, template)
        with self.assertRaises(MetadataError) as caught:
            read_parameter_ranges(package, template_path)
        message = str(caught.exception)
        self.assertTrue(
            message.startswith(str(package / RANGES_FILENAME)), f"file not named: {message}"
        )
        for key in keys:
            self.assertIn(key, message)
        return message

    # Known-good control.

    def test_known_good_fixture_gives_the_written_out_records(self):
        """Every field comes back as written, defaults from the template, in file order."""
        package, template_path = self.write_package(ranges_text(GOOD_ENTRIES))
        records = read_parameter_ranges(package, template_path)
        self.assertEqual(records, EXPECTED_RECORDS)
        self.assertTrue(all(isinstance(record.default, float) for record in records))

    def test_metadata_error_is_a_value_error(self):
        """A refused input is a ``ValueError``, as every bench refusal is."""
        self.assertTrue(issubclass(MetadataError, ValueError))

    # The file and its top level.

    def test_missing_file_is_refused(self):
        """A package without the ranges file is refused, naming the path it looked for."""
        self.assert_refused(None)

    def test_top_level_key_other_than_parameters_is_refused(self):
        """A second top-level key is refused."""
        text = ranges_text(GOOD_ENTRIES) + "defaults:\n  Alpha: 0.05\n"
        self.assert_refused(text, "defaults")

    def test_repeated_yaml_key_is_refused(self):
        """The strict loader's repeated-key refusal surfaces as a ``MetadataError``."""
        text = ranges_text(GOOD_ENTRIES).replace(
            "    scale: log\n", "    scale: log\n    scale: linear\n", 1
        )
        self.assert_refused(text, "scale:")

    # An entry's keys.

    def test_entry_with_a_missing_key_is_refused(self):
        """An entry without ``reason`` is refused."""
        entries = [dict(entry) for entry in GOOD_ENTRIES]
        del entries[1]["reason"]
        self.assert_refused(ranges_text(entries), "parameters[1]", "reason")

    def test_entry_with_an_extra_key_is_refused(self):
        """An entry with a ``default`` key is refused: defaults are the run file's."""
        entries = with_change(2, default="0.0")
        self.assert_refused(ranges_text(entries), "parameters[2]", "default")

    def test_entry_with_keys_out_of_order_is_refused(self):
        """An entry whose keys are all present but out of order is refused."""
        entry = GOOD_ENTRIES[0]
        reordered = {key: entry[key] for key in ("description", "name", *list(entry)[2:])}
        entries = [reordered, *GOOD_ENTRIES[1:]]
        self.assert_refused(ranges_text(entries), "parameters[0]")

    # The name against the template.

    def test_name_absent_from_the_template_is_refused(self):
        """A name the template does not carry under ``modules.parameters`` is refused."""
        entries = with_change(3, name="Epsilon")
        self.assert_refused(
            ranges_text(entries), "parameters[3] (Epsilon).name", "modules.parameters.Epsilon"
        )

    def test_template_value_that_is_not_a_number_is_refused(self):
        """A template value of text, or a boolean, is not a number."""
        for name in ("Label", "Flag"):
            with self.subTest(name=name):
                entries = with_change(1, name=name)
                self.assert_refused(ranges_text(entries), f"parameters[1] ({name}).name")

    # The range and scale.

    def test_range_that_is_not_two_numbers_is_refused(self):
        """Three bounds, one bound, text, a boolean bound, a non-finite bound, or no list."""
        for text in ("[0.01, 0.1, 0.25]", "[0.01]", "[low, 0.25]", "[true, 0.25]", "[0.01, .inf]"):
            with self.subTest(range=text):
                entries = with_change(0, range=text)
                self.assert_refused(ranges_text(entries), "parameters[0] (Alpha).range")
        entries = with_change(0, range="0.01")
        self.assert_refused(ranges_text(entries), "parameters[0] (Alpha).range")

    def test_scale_other_than_log_or_linear_is_refused(self):
        """A scale of ``ln`` is refused."""
        entries = with_change(1, scale="ln")
        self.assert_refused(ranges_text(entries), "parameters[1] (Beta).scale", "'ln'")

    def test_low_not_below_high_is_refused(self):
        """Equal bounds and reversed bounds are both refused."""
        for text in ("[0.3, 0.3]", "[0.6, 0.0]"):
            with self.subTest(range=text):
                entries = with_change(2, range=text)
                self.assert_refused(ranges_text(entries), "parameters[2] (Gamma).range")

    def test_log_scale_with_low_not_positive_is_refused(self):
        """A log scale with a zero or negative lower bound is refused."""
        for text in ("[0.0, 0.6]", "[-0.1, 0.6]"):
            with self.subTest(range=text):
                entries = with_change(2, scale="log", range=text)
                self.assert_refused(ranges_text(entries), "parameters[2] (Gamma).range")

    def test_default_outside_the_range_is_refused(self):
        """Alpha's default 0.05 lies outside [0.06, 0.25] and outside [0.01, 0.04]."""
        for text in ("[0.06, 0.25]", "[0.01, 0.04]"):
            with self.subTest(range=text):
                entries = with_change(0, range=text)
                self.assert_refused(ranges_text(entries), "parameters[0] (Alpha).range")

    def test_default_equal_to_either_bound_is_accepted(self):
        """The range is closed: Alpha's 0.05 as the lower bound and as the upper bound."""
        for text, expected in (("[0.05, 0.25]", (0.05, 0.25)), ("[0.01, 0.05]", (0.01, 0.05))):
            with self.subTest(range=text):
                package, template_path = self.write_package(ranges_text(with_change(0, range=text)))
                self.assertEqual(read_parameter_ranges(package, template_path)[0].range, expected)

    # The flags and text.

    def test_searched_that_is_not_a_boolean_is_refused(self):
        """``yes`` (a string under the core schema) and ``1`` are not booleans."""
        for text in ("yes", "1"):
            with self.subTest(searched=text):
                entries = with_change(0, searched=text)
                self.assert_refused(ranges_text(entries), "parameters[0] (Alpha).searched")

    def test_empty_reason_or_description_is_refused(self):
        """An empty (or blank) ``reason`` or ``description`` is refused."""
        for key in ("reason", "description"):
            for text in ('""', '"   "'):
                with self.subTest(key=key, text=text):
                    entries = with_change(1, **{key: text})
                    self.assert_refused(ranges_text(entries), f"parameters[1] (Beta).{key}")

    def test_same_name_twice_is_refused(self):
        """A second entry for Alpha is refused, naming both positions."""
        entries = [*GOOD_ENTRIES, dict(GOOD_ENTRIES[0])]
        self.assert_refused(ranges_text(entries), "parameters[4] (Alpha).name", "parameters[0]")


class TestSage16ParameterRanges(unittest.TestCase):
    """The real sage16 package read against its Millennium run file."""

    def test_sage16_package_declares_the_fourteen_entries(self):
        """14 entries as listed, 12 searched, GlobalBaryonFraction and RecycleFraction held,
        defaults the run file's."""
        template_path = REPO_ROOT / "models" / "sage16" / "input" / "sage16_millennium.yaml"
        records = read_parameter_ranges(REPO_ROOT / "models" / "sage16", template_path)

        self.assertEqual(len(records), 14)
        self.assertEqual(sum(record.searched for record in records), 12)
        held = [record.name for record in records if not record.searched]
        self.assertEqual(held, ["GlobalBaryonFraction", "RecycleFraction"])
        self.assertEqual([(r.name, r.range, r.scale, r.searched) for r in records], SAGE16_EXPECTED)
        reasons = {record.name: record.reason for record in records}
        for name, words in SAGE16_RULES.items():
            with self.subTest(name=name):
                self.assertTrue(reasons[name])
                for word in words:
                    self.assertIn(word, reasons[name])
                self.assertIn("not a literature bound", reasons[name])
        for name, words in SAGE16_OTHER_REASONS.items():
            with self.subTest(name=name):
                for word in words:
                    self.assertIn(word, reasons[name])
        self.assertEqual(
            records[0].reason,
            "held at the run file's 0.17, the package's value; the cosmic baryon fraction is a "
            "property of the cosmology, not of the galaxy physics. The range, a design choice "
            "about the shipped value, is not searched.",
        )

        # Defaults read independently of the reader, with PyYAML's safe loader; descriptions
        # are the run file's comment beside each parameter, word for word, but for the one of
        # SAGE16_DESCRIPTIONS, which differs from that comment.
        text = template_path.read_text()
        run_file = yaml.safe_load(text)["modules"]["parameters"]
        comments = dict(re.findall(r"^ {4}(\w+): *\S+ +# *(.*?) *$", text, flags=re.MULTILINE))
        for record in records:
            with self.subTest(name=record.name):
                self.assertEqual(record.default, run_file[record.name])
                expected = SAGE16_DESCRIPTIONS.get(record.name, comments[record.name])
                self.assertEqual(record.description, expected)
        for name, description in SAGE16_DESCRIPTIONS.items():
            with self.subTest(name=name):
                self.assertNotEqual(comments[name], description)


def write_module(package: Path, directory: str, text: str) -> Path:
    """``<package>/modules/<directory>/module_info.yaml`` holding ``text``."""
    path = package / "modules" / directory / "module_info.yaml"
    path.parent.mkdir(parents=True)
    path.write_text(text)
    return path


class TestReadParameterModules(unittest.TestCase):
    """The module map of a package: each parameter and the modules that declare it."""

    def test_known_good_three_modules(self):
        """Two modules share Beta (listed sorted); a module with an empty parameter list and a
        utility directory with no dependencies add nothing."""
        package = tmp_path(self)
        write_module(
            package,
            "b",
            "module:\n  name: zeta\n  dependencies:\n    parameters: [Alpha, Beta]\n",
        )
        write_module(
            package,
            "a",
            "module:\n  name: eta\n  dependencies:\n    parameters: [Beta, Gamma]\n",
        )
        write_module(package, "c", "module:\n  name: theta\n  dependencies:\n    parameters: []\n")
        write_module(package, "_tests", "module:\n  name: _tests\n")
        self.assertEqual(
            read_parameter_modules(package),
            {"Alpha": ("zeta",), "Beta": ("eta", "zeta"), "Gamma": ("eta",)},
        )

    def test_a_package_without_modules_gives_nothing(self):
        self.assertEqual(read_parameter_modules(tmp_path(self)), {})

    def test_known_bad_a_file_that_is_not_yaml_or_has_no_name(self):
        for text in ("module: [unclosed\n", "module:\n  description: nameless\n", "[]\n"):
            with self.subTest(text=text):
                package = tmp_path(self)
                path = write_module(package, "m", text)
                with self.assertRaises(MetadataError) as caught:
                    read_parameter_modules(package)
                self.assertTrue(str(caught.exception).startswith(str(path)))


class TestShippedModuleMaps(unittest.TestCase):
    def test_every_shipped_package_reads(self):
        """Each shipped package's map gives, for one parameter stated here, the modules that
        declare it in the package's ``module_info.yaml`` files; ``halos-only`` has no module, so
        its map is empty. A package without a row here fails the test. A directory of ``models/``
        named ``archive`` or starting with ``_`` is no package, as Mimic's discovery passes it over
        (``live_model_roots()`` in ``scripts/discovery.py``)."""
        declared = {
            "halos-only": None,
            "hod": ("HODLogMmin", ("hod_populate",)),
            "sage16": ("SfrEfficiency", ("sage_calculate_star_formation",)),
            "sage16rate": ("SfrEfficiency", ("sage16rate_star_formation",)),
            "sage26": ("SfrEfficiency", ("sage26_calculate_star_formation",)),
            "sage26rate": ("SfrEfficiency", ("sage26rate_star_formation",)),
            "sham": (
                "ShamMinVpeak",
                ("sham_match_black_hole_mass", "sham_match_stellar_mass"),
            ),
        }
        packages = [
            path
            for path in sorted((REPO_ROOT / "models").iterdir())
            if path.is_dir() and not path.name.startswith("_") and path.name != "archive"
        ]
        self.assertEqual([package.name for package in packages], sorted(declared))
        for package in packages:
            with self.subTest(package=package.name):
                modules = read_parameter_modules(package)
                self.assertIsInstance(modules, dict)
                if declared[package.name] is None:
                    self.assertEqual(modules, {})
                else:
                    parameter, names = declared[package.name]
                    self.assertEqual(modules.get(parameter), names)


if __name__ == "__main__":
    unittest.main()
