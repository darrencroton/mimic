"""The extension points: the registry, the extension loader, the units boundary, an outside kind.

The outside-kind control is ``tests/extensions/fraction_above.py``, a statistic kind defined
outside ``mimic_bench`` (its definition a frozen dataclass under ``from __future__ import
annotations``). A spec listing it in ``extensions`` is loaded against the fixture repository of
``test_reduction`` (the file copied in at its repository path) and reduced on that module's
synthetic output, its counts worked out here. The registry is shown to be per spec load, the loader
to refuse each bad file, the core to pass a property unconverted only to a kind listing its unit
label, and the reducer-set identity to hash the reduction-side extension file (and
``statistic_kinds.py``) but not an observation-side one. The ``run`` command is shown to carry the
outside kind through the store, and to exit 1 on a bad extension file.
"""

import contextlib
import hashlib
import io
import json
import os
import shutil
import sys
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import yaml

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import mimic_bench.benchmark as benchmark_module  # noqa: E402
import mimic_bench.cli as cli  # noqa: E402
import mimic_bench.reduction as reduction_module  # noqa: E402
from common import (  # noqa: E402
    BENCH_DIR,
    REPO_ROOT,
    assert_approx,
    fake_calibration_mimic_script,
    fake_mimic_root,
    in_process_mimic,
    tmp_path,
    write_synthetic_output,
)
from mimic_bench.builtin_components import register_builtins  # noqa: E402
from mimic_bench.calibration_spec import CalibrationSpecError, load_calibration_spec  # noqa: E402
from mimic_bench.code_versions import CODE_VERSIONS, REDUCER_SET, code_digests  # noqa: E402
from mimic_bench.component_contracts import (  # noqa: E402
    ErrorModelUse,
    TargetColumn,
    target_columns,
)
from mimic_bench.error_models import AssumedModel  # noqa: E402
from mimic_bench.extensions import (  # noqa: E402
    COLUMN_TRANSFORM,
    STATISTIC_KIND,
    TARGET_KIND,
    ExtensionError,
    Registry,
    TargetNeeds,
    UnlistableDirectoryError,
    _caseless,
    _check_spelling,
    listed_spelling,
    load_extension_file,
    resolve_extension_path,
)
from mimic_bench.reducers import ReductionError  # noqa: E402
from mimic_bench.reduction import (  # noqa: E402
    model_edges,
    read_run_info,
    reduce_run,
    reducer_set_definition,
    reducer_set_identity,
)
from mimic_bench.statistics import load_mimic_helpers  # noqa: E402
from mimic_bench.target_kinds import TableTarget  # noqa: E402
from test_reduction import (  # noqa: E402
    RUN,
    SNAP2,
    SNAP3,
    SNAP4,
    UNITS,
    VOLUME_PHYS,
    H,
    fixture_spec_raw,
    galaxies,
    write_fixture_root,
)
from test_store import raw_mini_spec  # noqa: E402

FRACTION_FILE = "bench/mimic-bench/tests/extensions/fraction_above.py"
"""The outside kind's file, relative to the repository root (and to every fixture root)."""

FRACTION_SOURCE = REPO_ROOT / FRACTION_FILE
"""The file itself in this repository."""


def fraction_statistic(**changes) -> dict:
    """A ``fraction_above`` statistic of the galaxies' Type (schema label ``none``) above 0.5."""
    entry = {
        "name": "frac",
        "kind": "fraction_above",
        "property": "Type",
        "threshold": 0.5,
        "snapshots": [4, 3],
    }
    entry.update(changes)
    return entry


def with_fraction(raw: dict, **changes) -> dict:
    """``raw`` listing the outside kind's file and declaring one of its statistics."""
    raw = dict(raw)
    raw["extensions"] = [FRACTION_FILE]
    raw["statistics"] = [*raw["statistics"], fraction_statistic(**changes)]
    return raw


def model_only_statistic() -> dict:
    """A mass function without a target: its edges are declared in model coordinates."""
    return {
        "name": "mf_model",
        "kind": "mass_function",
        "property": "MassField",
        "snapshots": [4],
        "bins": {"edges": [9.0, 9.1, 9.2, 9.3]},
    }


class FixtureCase(unittest.TestCase):
    """test_reduction's fixture repository with the outside kind's file at its repository path."""

    def setUp(self):
        self.root = tmp_path(self)
        write_fixture_root(self.root)
        destination = self.root / FRACTION_FILE
        destination.parent.mkdir(parents=True)
        shutil.copyfile(FRACTION_SOURCE, destination)

    def write_spec(self, raw: dict) -> Path:
        path = tmp_path(self) / "spec.yaml"
        path.write_text(yaml.safe_dump(raw, sort_keys=False))
        return path

    def load(self, raw: dict):
        return load_calibration_spec(self.write_spec(raw), self.root)

    def write_extension(self, relative: str, text: str) -> str:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return relative

    def assert_extension_refused(self, raw: dict, *fragments: str) -> str:
        """Assert ``raw`` is refused with an ExtensionError naming the spec and ``fragments``."""
        path = self.write_spec(raw)
        with self.assertRaises(ExtensionError) as caught:
            load_calibration_spec(path, self.root)
        message = str(caught.exception)
        self.assertTrue(message.startswith(f"{path}: "), message)
        for fragment in fragments:
            self.assertIn(fragment, message)
        return message

    def assert_spec_refused(self, raw: dict, *fragments: str) -> str:
        path = self.write_spec(raw)
        with self.assertRaises(CalibrationSpecError) as caught:
            load_calibration_spec(path, self.root)
        message = str(caught.exception)
        self.assertTrue(message.startswith(f"{path}: "), message)
        for fragment in fragments:
            self.assertIn(fragment, message)
        return message

    def output(self, units=UNITS):
        """The synthetic output of test_reduction (snapshots 4, 3, 2); its directory and info."""
        directory = tmp_path(self) / "output"
        arrays = {snap: galaxies(rows) for snap, rows in {4: SNAP4, 3: SNAP3, 2: SNAP2}.items()}
        master = write_synthetic_output(directory, arrays, units, RUN)
        return directory, read_run_info(master)


class TestRegistry(unittest.TestCase):
    """The registry's structural checks, its uniqueness and its default target kind."""

    def registry(self) -> Registry:
        registry = Registry()
        register_builtins(registry)
        return registry

    def test_builtins_are_registered_in_order_with_their_module(self):
        """Known-good: the three kinds and the table and analytic targets, each recording its
        module."""
        registry = self.registry()
        self.assertEqual(
            registry.names(STATISTIC_KIND), ("mass_function", "binned_median", "density")
        )
        self.assertEqual(registry.names(TARGET_KIND), ("table", "analytic", "model_run"))
        self.assertEqual(registry.entry(TARGET_KIND, "analytic").source, "mimic_bench.target_kinds")
        self.assertEqual(
            registry.entry(STATISTIC_KIND, "density").source, "mimic_bench.statistic_kinds"
        )
        self.assertEqual(registry.entry(TARGET_KIND, "table").source, "mimic_bench.target_kinds")
        self.assertIs(registry.default_target_kind(), registry.target_kind("table"))

    def test_a_duplicate_name_is_refused(self):
        """Known-bad: a second statistic kind named mass_function, naming the first's source."""
        registry = self.registry()
        kind = registry.statistic_kind("mass_function")
        with self.assertRaises(ExtensionError) as caught:
            registry.register_from("a test", lambda r: r.register_statistic_kind(kind))
        self.assertIn(
            "'mass_function' is already registered by mimic_bench.statistic_kinds",
            str(caught.exception),
        )

    def test_two_column_transforms_for_one_kind_are_refused(self):
        """A column transform is keyed by its statistic kind, so a second one is a duplicate."""

        class Transform:
            def columns(self, definition, reduction, target_columns):
                return []

        registry = Registry()
        registry.register_column_transform("some_kind", Transform())
        with self.assertRaises(ExtensionError) as caught:
            registry.register_column_transform("some_kind", Transform())
        self.assertIn(
            "the column transform name 'some_kind' is already registered", str(caught.exception)
        )
        self.assertEqual(registry.names(COLUMN_TRANSFORM), ("some_kind",))

    def test_a_second_default_target_kind_is_refused(self):
        registry = self.registry()

        class Other:
            name = "other"
            default = True
            provides = frozenset()

            def parse(self, entry, needs, definition, ctx):
                return None

            def model_coordinate(self, target, values, ctx):
                return values

            def observed(self, target, columns, error_model):
                return None

        with self.assertRaises(ExtensionError) as caught:
            registry.register_target_kind(Other())
        self.assertIn("second default target kind", str(caught.exception))

    def test_a_component_lacking_an_attribute_is_refused(self):
        """A statistic kind without reduce, a target function that is not callable."""

        class Partial:
            name = "partial"

            def parse(self, entry, ctx):
                return None

        registry = Registry()
        with self.assertRaises(ExtensionError) as caught:
            registry.register_statistic_kind(Partial())
        self.assertIn("lacks snapshots", str(caught.exception))
        with self.assertRaises(ExtensionError):
            registry.register_target_function("f", 3)

    def test_target_needs_refuses_an_unknown_value(self):
        with self.assertRaises(ExtensionError):
            TargetNeeds("bins", "ln", "one_per_column")


class TestLoader(FixtureCase):
    """A spec's ``extensions``: the outside kind loads; each bad file is refused."""

    def test_the_outside_kind_loads_with_its_keys_validated_by_the_kind(self):
        """Known-good: fraction_above parsed by its own frozen dataclass; module unloaded."""
        before = {name for name in sys.modules if name.startswith("_mimic_bench_extension_")}
        spec = self.load(with_fraction(fixture_spec_raw()))
        statistic = spec.statistics[-1]
        self.assertEqual((statistic.kind, statistic.snapshots), ("fraction_above", (4, 3)))
        self.assertEqual(statistic.redshifts, (0.0, 0.25))
        self.assertEqual(statistic.definition.threshold, 0.5)
        self.assertEqual(type(statistic.definition).__name__, "FractionAboveDefinition")
        self.assertEqual(statistic.needs, TargetNeeds("snapshots", "linear", "one_per_column"))
        self.assertIsNone(statistic.target)
        self.assertEqual(spec.extensions, (FRACTION_FILE,))
        digest = hashlib.sha256(FRACTION_SOURCE.read_bytes()).hexdigest()
        self.assertEqual(spec.extension_hashes, ((FRACTION_FILE, digest),))
        hash(spec.extension_hashes)  # a tuple of pairs: the frozen spec holds no mutable map
        self.assertEqual(
            spec.registry.entry(STATISTIC_KIND, "fraction_above").source, FRACTION_FILE
        )
        after = {name for name in sys.modules if name.startswith("_mimic_bench_extension_")}
        self.assertEqual(after, before)
        with self.assertRaises(dataclass_errors()):
            statistic.definition.threshold = 1.0

    def test_the_kinds_own_refusals(self):
        """Known-bad: an unknown key, a missing threshold and a non-number threshold."""
        raw = with_fraction(fixture_spec_raw(), bins={"edges": [0, 1]})
        self.assert_spec_refused(raw, "statistics[5].bins: unknown key")
        raw = with_fraction(fixture_spec_raw())
        del raw["statistics"][-1]["threshold"]
        self.assert_spec_refused(raw, "statistics[5].threshold: required key is missing")
        raw = with_fraction(fixture_spec_raw(), threshold="high")
        self.assert_spec_refused(raw, "statistics[5].threshold", "finite number")

    def test_an_unknown_kind_is_refused_naming_the_registered_ones(self):
        """Known-bad: without the extension file, fraction_above is not a kind of this spec."""
        raw = with_fraction(fixture_spec_raw())
        del raw["extensions"]
        self.assert_spec_refused(
            raw,
            "statistics[5].kind: must be one of mass_function, binned_median, density, found "
            "'fraction_above'",
        )

    def test_a_path_spelled_in_another_case_is_refused(self):
        """Known-bad: ``EXT/Fraction.py`` for ``ext/fraction.py``. The recorded source, and so the
        identity key, must not depend on the spelling; skipped where the filesystem is case
        sensitive and the variant does not resolve."""
        self.write_extension("ext/fraction.py", FRACTION_SOURCE.read_text())
        if not (self.root / "EXT" / "Fraction.py").is_file():
            self.skipTest("case-sensitive filesystem: the case variant does not resolve")
        raw = with_fraction(fixture_spec_raw())
        raw["extensions"] = ["EXT/Fraction.py"]
        self.assert_extension_refused(
            raw,
            "extensions[0]",
            "EXT/Fraction.py resolves to EXT/Fraction.py, whose name on disk is ext/fraction.py",
            "in case and Unicode normalisation",
        )
        raw["extensions"] = ["ext/fraction.py"]  # known-good: the spelling on disk
        spec = self.load(raw)
        self.assertEqual([path for path, _ in spec.extension_hashes], ["ext/fraction.py"])

    def test_the_caseless_form_equates_case_and_unicode_normalisation_only(self):
        """Runs on every filesystem: the NFC and NFD spellings of one accented name, and the two
        cases, share the caseless form the spelling check matches on (the old ``casefold()``
        alone did not equate NFC with NFD); another letter does not."""
        nfc, nfd = "kind_\u00e9.py", "kind_e\u0301.py"
        self.assertNotEqual(nfc, nfd)
        self.assertNotEqual(nfc.casefold(), nfd.casefold())
        self.assertEqual(_caseless(nfc), _caseless(nfd))
        self.assertEqual(_caseless("KIND_\u00c9.py"), _caseless(nfd))
        self.assertNotEqual(_caseless(nfc), _caseless("kind_e.py"))

    def test_a_path_in_another_unicode_normalisation_is_refused_naming_the_name_on_disk(self):
        """Known-bad: the file is stored with an NFD name (``e`` and a combining acute) and the
        spec spells it NFC (one precomposed ``é``); the message names the NFD name on disk, not
        the spelling given. Known-good: the on-disk spelling loads. Skipped where the filesystem
        does not resolve one normalisation to the other."""
        nfd, nfc = "ext/kind_e\u0301.py", "ext/kind_\u00e9.py"
        self.write_extension(nfd, FRACTION_SOURCE.read_text())
        if not (self.root / nfc).is_file() or nfd not in [
            f"ext/{name}" for name in os.listdir(self.root / "ext")
        ]:
            self.skipTest("the filesystem does not keep NFD and resolve NFC to it")
        raw = with_fraction(fixture_spec_raw())
        raw["extensions"] = [nfc]
        self.assert_extension_refused(
            raw,
            "extensions[0]",
            f"{nfc} resolves to {nfc}, whose name on disk is {nfd}",
            "in case and Unicode normalisation",
        )
        raw["extensions"] = [nfd]
        spec = self.load(raw)
        self.assertEqual([path for path, _ in spec.extension_hashes], [nfd])

    def test_extensions_present_but_not_a_list_is_refused(self):
        """Known-bad: ``extensions: null`` (or a string) is refused under ``extensions``, as
        ``substeps: null`` is; only an absent key means no extension files."""
        for value in (None, FRACTION_FILE):
            with self.subTest(value=value):
                raw = fixture_spec_raw()
                raw["extensions"] = value
                self.assert_spec_refused(raw, "extensions: expected a list")
        self.assertEqual(self.load(fixture_spec_raw()).extensions, ())

    def test_a_memory_error_at_load_propagates(self):
        """MemoryError from a kind's code at load is never turned into a refusal."""
        relative = self.write_extension(
            "ext/memory_parse.py",
            FRACTION_SOURCE.read_text()
            + "def _full(self, entry, ctx):\n    raise MemoryError('full')\n"
            + "FractionAbove.parse = _full\n",
        )
        raw = with_fraction(fixture_spec_raw())
        raw["extensions"] = [relative]
        with self.assertRaises(MemoryError):
            self.load(raw)
        self.write_extension("ext/memory_exec.py", "raise MemoryError('full')\n")
        raw["extensions"] = ["ext/memory_exec.py"]
        with self.assertRaises(MemoryError):
            self.load(raw)
        self.write_extension(
            "ext/memory_register.py",
            "def register(registry):\n    raise MemoryError('full')\n",
        )
        raw["extensions"] = ["ext/memory_register.py"]
        with self.assertRaises(MemoryError):
            self.load(raw)

    def test_a_missing_file(self):
        raw = with_fraction(fixture_spec_raw())
        raw["extensions"] = ["ext/absent.py"]
        self.assert_extension_refused(raw, "extensions[0]", "ext/absent.py", "no such file")

    def test_a_path_escaping_the_repository_by_dotdot(self):
        outside = self.root.parent / "outside.py"
        outside.write_text("def register(registry):\n    pass\n")
        raw = with_fraction(fixture_spec_raw())
        raw["extensions"] = ["../outside.py"]
        self.assert_extension_refused(raw, "extensions[0]", "outside the repository root")

    def test_a_path_escaping_the_repository_by_a_symlink(self):
        outside = tmp_path(self) / "elsewhere.py"
        shutil.copyfile(FRACTION_SOURCE, outside)
        link = self.root / "ext" / "link.py"
        link.parent.mkdir()
        link.symlink_to(outside)
        raw = with_fraction(fixture_spec_raw())
        raw["extensions"] = ["ext/link.py"]
        self.assert_extension_refused(raw, "extensions[0]", "outside the repository root")

    def test_an_absolute_path_and_a_file_that_is_not_python(self):
        raw = with_fraction(fixture_spec_raw())
        raw["extensions"] = [str(self.root / FRACTION_FILE)]
        self.assert_extension_refused(raw, "must be relative to the repository root")
        self.write_extension("ext/kind.txt", "def register(registry):\n    pass\n")
        raw["extensions"] = ["ext/kind.txt"]
        self.assert_extension_refused(raw, "not a .py file")

    def test_an_exception_while_executing_the_file(self):
        self.write_extension("ext/broken.py", "raise RuntimeError('broken on purpose')\n")
        raw = with_fraction(fixture_spec_raw())
        raw["extensions"] = ["ext/broken.py"]
        message = self.assert_extension_refused(raw, "ext/broken.py", "RuntimeError")
        self.assertIn("broken on purpose", message)

    def test_an_exception_in_register(self):
        self.write_extension("ext/raises.py", "def register(registry):\n    raise KeyError('no')\n")
        raw = with_fraction(fixture_spec_raw())
        raw["extensions"] = ["ext/raises.py"]
        self.assert_extension_refused(raw, "ext/raises.py", "register(registry) raised KeyError")

    def test_an_extension_error_raised_by_the_files_own_register(self):
        """Known-bad: an ExtensionError the file's register raises itself (here, a bad
        TargetNeeds) is still named with the file."""
        self.write_extension(
            "ext/own.py",
            "from mimic_bench.extensions import TargetNeeds\n"
            "def register(registry):\n"
            "    TargetNeeds('rows', 'linear', 'objects')\n",
        )
        raw = with_fraction(fixture_spec_raw())
        raw["extensions"] = ["ext/own.py"]
        message = self.assert_extension_refused(
            raw, "extensions[0]: ext/own.py: TargetNeeds.layout"
        )
        self.assertEqual(message.count("ext/own.py"), 1)

    def test_a_missing_register(self):
        self.write_extension("ext/plain.py", "VALUE = 1\n")
        raw = with_fraction(fixture_spec_raw())
        raw["extensions"] = ["ext/plain.py"]
        self.assert_extension_refused(raw, "ext/plain.py", "no callable register(registry)")

    def test_a_file_registering_nothing(self):
        self.write_extension("ext/empty.py", "def register(registry):\n    pass\n")
        raw = with_fraction(fixture_spec_raw())
        raw["extensions"] = ["ext/empty.py"]
        self.assert_extension_refused(raw, "ext/empty.py", "registered nothing")

    def test_a_file_registering_a_statistic_kind_and_another_component(self):
        """The file-split rule: the outside kind and a target function in one file."""
        text = FRACTION_SOURCE.read_text() + (
            "\n\n_register_kind = register\n\n\ndef register(registry):\n"
            "    _register_kind(registry)\n"
            "    registry.register_target_function('constant', lambda *a, **k: 1.0)\n"
        )
        self.write_extension("ext/mixed.py", text)
        raw = with_fraction(fixture_spec_raw())
        raw["extensions"] = ["ext/mixed.py"]
        self.assert_extension_refused(
            raw,
            "ext/mixed.py",
            "registers a statistic kind beside other components (target function)",
        )

    def test_a_file_registering_a_builtin_name_or_listed_twice(self):
        """A duplicate of a built-in's name, and one file listed twice, are refused."""
        text = FRACTION_SOURCE.read_text().replace(
            'KIND_NAME = "fraction_above"', 'KIND_NAME = "density"'
        )
        self.write_extension("ext/density.py", text)
        raw = with_fraction(fixture_spec_raw())
        raw["extensions"] = ["ext/density.py"]
        self.assert_extension_refused(
            raw, "ext/density.py", "'density' is already registered by mimic_bench.statistic_kinds"
        )
        raw["extensions"] = [FRACTION_FILE, f"./{FRACTION_FILE}"]
        self.assert_extension_refused(raw, "extensions[1]", "listed twice")

    def broken_kind(self, name: str, patch: str) -> dict:
        """A spec using a test-local copy of fraction_above with ``patch`` appended (a method
        replaced on its class before ``register`` runs)."""
        relative = self.write_extension(f"ext/{name}.py", FRACTION_SOURCE.read_text() + patch)
        raw = with_fraction(fixture_spec_raw())
        raw["extensions"] = [relative]
        return raw

    def test_a_kind_breaking_its_contract_is_refused(self):
        """Known-bad, one per check of the kind's answers at load, each naming the spec, the
        statistic, the kind and the file that registered it."""
        cases = {
            "snapshots empty": (
                "FractionAbove.snapshots = lambda self, d: ()\n",
                "snapshots() gave ()",
            ),
            "snapshots repeated": (
                "FractionAbove.snapshots = lambda self, d: (4, 4)\n",
                "snapshots() gave (4, 4)",
            ),
            "snapshot out of range": (
                "FractionAbove.snapshots = lambda self, d: (5,)\n",
                "snapshots() gave (5,)",
            ),
            "properties empty": (
                "FractionAbove.properties = lambda self, d: ()\n",
                "properties() names no property",
            ),
            "raw_units not strings": (
                "FractionAbove.raw_units = lambda self, d: (1,)\n",
                "raw_units() gave (1,)",
            ),
            "edges not increasing": (
                "FractionAbove.declared_edges = lambda self, d: (1.0, 0.0)\n",
                "declared_edges() gave (1.0, 0.0)",
            ),
            "needs not TargetNeeds": (
                "FractionAbove.target_needs = lambda self, d: 'snapshots'\n",
                "not a TargetNeeds",
            ),
            "bins without edges": (
                "FractionAbove.target_needs = lambda self, d: TargetNeeds('bins', 'linear', "
                "'one_per_column')\n",
                "a bins layout, and only it, has edges",
            ),
            "identity not JSON-able": (
                "FractionAbove.identity = lambda self, d: {'x': object()}\n",
                "identity() is not canonical JSON-able data",
            ),
            "identity not finite": (
                "FractionAbove.identity = lambda self, d: {'x': float('nan')}\n",
                "identity() is not canonical JSON-able data",
            ),
        }
        for index, (label, (patch, fragment)) in enumerate(cases.items()):
            with self.subTest(case=label):
                raw = self.broken_kind(f"broken{index}", patch)
                self.assert_extension_refused(
                    raw,
                    "statistics[5]: statistic kind 'fraction_above'",
                    f"(ext/broken{index}.py)",
                    fragment,
                )

    def test_an_exception_in_a_kinds_code_at_load_is_an_extension_error(self):
        """Known-bad: parse raising KeyError, a method raising, TargetNeeds' own refusal, each
        refused naming the spec, the statistic and the source file; a refusal through ctx
        passes unchanged (a CalibrationSpecError)."""
        cases = {
            "parse": (
                "FractionAbove.parse = lambda self, e, c: {}['missing']\n",
                "parse() raised KeyError",
            ),
            "properties": (
                "FractionAbove.properties = lambda self, d: 1 / 0\n",
                "properties() raised ZeroDivisionError",
            ),
            "parse exits": (
                "import sys\nFractionAbove.parse = lambda self, e, c: sys.exit(0)\n",
                "parse() raised SystemExit",
            ),
            "needs": (
                "FractionAbove.target_needs = lambda self, d: TargetNeeds('snapshots', 'ln', "
                "'one_per_column')\n",
                "target_needs() raised ExtensionError: TargetNeeds.value_scale",
            ),
        }
        for label, (patch, fragment) in cases.items():
            with self.subTest(case=label):
                name = f"raising_{label.replace(' ', '_')}"
                raw = self.broken_kind(name, patch)
                self.assert_extension_refused(
                    raw,
                    "statistics[5]: statistic kind 'fraction_above'",
                    f"ext/{name}.py",
                    fragment,
                )
        raw = self.broken_kind(
            "refusing", "FractionAbove.parse = lambda self, e, c: c.refuse('threshold', 'no')\n"
        )
        self.assert_spec_refused(raw, "statistics[5].threshold: no")

    def test_an_exception_in_a_target_kinds_parse_is_an_extension_error(self):
        """Known-bad: a test-local target kind whose parse raises, naming its file."""
        relative = self.write_extension(
            "ext/target.py",
            "class Raising:\n"
            "    name = 'raising'\n"
            "    default = False\n"
            "    provides = frozenset()\n"
            "    def parse(self, entry, needs, definition, ctx):\n"
            "        raise RuntimeError('target parse broke')\n"
            "    def model_coordinate(self, target, values, ctx):\n"
            "        return values\n"
            "    def observed(self, target, columns, error_model):\n"
            "        return None\n"
            "def register(registry):\n"
            "    registry.register_target_kind(Raising())\n",
        )
        raw = fixture_spec_raw()
        raw["extensions"] = [relative]
        raw["statistics"][0]["target"] = {"kind": "raising"}
        self.assert_extension_refused(
            raw,
            "statistics[0].target: target kind 'raising' (ext/target.py)",
            "parse() raised RuntimeError: target parse broke",
        )

    def test_a_path_that_cannot_be_resolved(self):
        """Known-bad: an embedded NUL, directly and through a spec naming extensions[0]."""
        with self.assertRaises(ExtensionError) as caught:
            resolve_extension_path(self.root, "ext/bad\x00name.py")
        self.assertIn("not a usable path", str(caught.exception))
        raw = with_fraction(fixture_spec_raw())
        raw["extensions"] = ["ext/bad\x00name.py"]
        self.assert_extension_refused(raw, "extensions[0]", "not a usable path")

    def test_a_system_exit_while_executing_or_registering(self):
        """Known-bad: sys.exit(0) at execution, and in register, refuse the file (exit 1 later),
        never end the process."""
        for name, text in (
            ("exits", "import sys\nsys.exit(0)\n"),
            ("exits_in_register", "import sys\ndef register(registry):\n    sys.exit(0)\n"),
        ):
            with self.subTest(file=name):
                relative = self.write_extension(f"ext/{name}.py", text)
                raw = with_fraction(fixture_spec_raw())
                raw["extensions"] = [relative]
                self.assert_extension_refused(raw, f"ext/{name}.py", "raised SystemExit")

    def test_load_extension_file_returns_the_source_and_the_hash_of_the_bytes_run(self):
        registry = Registry()
        source, digest = load_extension_file(registry, self.root, FRACTION_FILE)
        self.assertEqual(source, FRACTION_FILE)
        self.assertEqual(digest, hashlib.sha256(FRACTION_SOURCE.read_bytes()).hexdigest())
        self.assertEqual(registry.names(STATISTIC_KIND), ("fraction_above",))


def dataclass_errors():
    """The error a frozen dataclass raises on assignment."""
    import dataclasses

    return dataclasses.FrozenInstanceError


class TestPerLoadRegistry(FixtureCase):
    """Each load has its own registry; a spec uses only what it lists."""

    def test_two_loads_of_one_spec_are_independent(self):
        raw = with_fraction(fixture_spec_raw())
        first, second = self.load(raw), self.load(raw)
        self.assertIsNot(first.registry, second.registry)
        kind_one = first.registry.statistic_kind("fraction_above")
        kind_two = second.registry.statistic_kind("fraction_above")
        self.assertIsNot(kind_one, kind_two)
        self.assertIsNot(type(kind_one), type(kind_two))
        # A registration into one is not seen by the other.
        first.registry.register_target_function("only_here", lambda *a, **k: 0.0)
        self.assertFalse(second.registry.has("target function", "only_here"))
        # Without extension files two loads are equal: the registry is not part of equality.
        path = self.write_spec(fixture_spec_raw())
        plain_one, plain_two = (load_calibration_spec(path, self.root) for _ in range(2))
        self.assertIsNot(plain_one.registry, plain_two.registry)
        self.assertEqual(plain_one, plain_two)

    def test_a_spec_not_listing_the_file_cannot_use_the_kind_after_another_loaded_it(self):
        self.load(with_fraction(fixture_spec_raw()))
        plain = self.load(fixture_spec_raw())
        self.assertFalse(plain.registry.has(STATISTIC_KIND, "fraction_above"))
        raw = with_fraction(fixture_spec_raw())
        del raw["extensions"]
        self.assert_spec_refused(raw, "statistics[5].kind", "'fraction_above'")


class TestOutsideKindReduction(FixtureCase):
    """fraction_above reduced on test_reduction's synthetic output, through the registry."""

    def test_counts_of_a_dimensionless_property_passed_unconverted(self):
        """Known-good: Type above 0.5. Snapshot 4's types 0, 1, 2, 0, 0, 1: 3 of 6 above;
        snapshot 3's types 0, 1: 1 of 2 above. Type's label ``none`` is listed in raw_units, so
        it arrives as written."""
        spec = self.load(with_fraction(fixture_spec_raw()))
        output, info = self.output()
        result = reduce_run(spec, output, info).statistics["frac"]
        self.assertEqual(result["n"].tolist(), [6, 2])
        self.assertEqual(result["above"].tolist(), [3, 1])
        self.assertEqual((result["unit_label"], result["units"]), ("none", "none"))
        self.assertEqual(result["snapshots"], [4, 3])
        # The other statistics are unchanged by the extension (n06's mass function counts).
        self.assertEqual(
            reduce_run(spec, output, info).statistics["mf"]["counts"].tolist(), [2, 1, 1]
        )

    def test_a_galaxy_at_the_threshold_is_excluded(self):
        """Known-good, pinning the strict >: Type above 1.0. Snapshot 4's types 0, 1, 2, 0, 0, 1
        hold two galaxies equal to 1, excluded: 1 above of 6 (2 equal would make 3 with >=);
        snapshot 3's types 0, 1: 0 above of 2 (1 with >=)."""
        spec = self.load(with_fraction(fixture_spec_raw(), threshold=1.0))
        output, info = self.output()
        result = reduce_run(spec, output, info).statistics["frac"]
        self.assertEqual((result["n"].tolist(), result["above"].tolist()), ([6, 2], [1, 0]))
        self.assertNotEqual(result["above"].tolist(), [3, 1])

    def test_mimics_dimensionless_label_is_passed_unconverted(self):
        """Known-good: Type labelled ``dimensionless``, as Mimic labels it, gives the same counts
        as with ``none``."""
        spec = self.load(with_fraction(fixture_spec_raw()))
        output, info = self.output(units={**UNITS, "Type": "dimensionless"})
        result = reduce_run(spec, output, info).statistics["frac"]
        self.assertEqual((result["n"].tolist(), result["above"].tolist()), ([6, 2], [3, 1]))
        self.assertEqual(result["units"], "dimensionless")

    def test_counts_of_a_mass_converted_to_h_free_msun(self):
        """Known-good: MassField (1e10 Msun/h, converted to Msun) above 10^9.1 Msun at snapshot 4:
        log10 masses 9.05, 9.105, 9.15, 9.25, zero and 8.5 give 3 above of 6. Unconverted (in
        1e10 Msun/h) every value would be below 10^9.1, giving 0."""
        threshold = 10**9.1
        spec = self.load(
            with_fraction(
                fixture_spec_raw(), property="MassField", threshold=threshold, snapshots=[4]
            )
        )
        output, info = self.output()
        result = reduce_run(spec, output, info).statistics["frac"]
        self.assertEqual((result["n"].tolist(), result["above"].tolist()), ([6], [3]))
        self.assertEqual((result["unit_label"], result["units"]), ("1e10 Msun/h", "Msun"))

    def test_a_label_neither_converted_nor_listed_is_refused(self):
        """Known-bad: Type labelled as a position (Mpc/h), which fraction_above does not list."""
        spec = self.load(with_fraction(fixture_spec_raw(), snapshots=[4]))
        output, info = self.output(units={**UNITS, "Type": "Mpc/h"})
        with self.assertRaises(ReductionError) as caught:
            reduce_run(spec, output, info)
        message = str(caught.exception)
        for fragment in (
            "'frac'",
            "Type at snapshot 4",
            "'Mpc/h'",
            "raw_units: ['dimensionless', 'none']",
        ):
            self.assertIn(fragment, message)

    def test_a_kind_without_the_label_in_raw_units_is_refused_it(self):
        """Known-bad: the built-in density lists no raw label, so Type (``none``) is refused."""
        raw = fixture_spec_raw()
        raw["statistics"][3]["property"] = "Type"
        spec = self.load(raw)
        output, info = self.output()
        with self.assertRaises(ReductionError) as caught:
            reduce_run(spec, output, info)
        self.assertIn("unit label 'none' is not supported", str(caught.exception))


def target_kind_source(name: str, model_coordinate: str) -> str:
    """An extension file registering a target kind ``name`` whose ``model_coordinate`` returns
    ``model_coordinate`` (a Python expression of ``values``)."""
    return (
        "class Shifty:\n"
        f"    name = {name!r}\n"
        "    default = False\n"
        "    provides = frozenset()\n"
        "    def parse(self, entry, needs, definition, ctx):\n"
        "        return None\n"
        "    def model_coordinate(self, target, values, ctx):\n"
        f"        return {model_coordinate}\n"
        "    def observed(self, target, columns, error_model):\n"
        "        return None\n"
        "def register(registry):\n"
        "    registry.register_target_kind(Shifty())\n"
    )


class TestKindFaultsAtReduction(FixtureCase):
    """A kind's faults while reducing are failed reductions naming the statistic and the kind."""

    def reduce_with(self, name: str, patch: str):
        relative = self.write_extension(f"ext/{name}.py", FRACTION_SOURCE.read_text() + patch)
        raw = with_fraction(fixture_spec_raw())
        raw["extensions"] = [relative]
        spec = self.load(raw)
        output, info = self.output()
        with self.assertRaises(ReductionError) as caught:
            reduce_run(spec, output, info)
        return str(caught.exception)

    def test_an_exception_from_reduce(self):
        message = self.reduce_with(
            "divides", "FractionAbove.reduce = lambda self, d, f, c: 1 / 0\n"
        )
        for fragment in ("'frac'", "statistic kind 'fraction_above'", "ZeroDivisionError"):
            self.assertIn(fragment, message)

    def test_an_in_place_change_of_a_field(self):
        """The arrays are read-only, so an in-place change raises and is refused."""
        patch = (
            "def _bump(self, d, fields, ctx):\n"
            "    fields[4]['Type'].values[:] += 1\n"
            "    return {}\n"
            "FractionAbove.reduce = _bump\n"
        )
        message = self.reduce_with("bumps", patch)
        self.assertIn("ValueError", message)
        self.assertIn("read-only", message)

    def test_a_result_that_is_not_a_mapping_or_not_json(self):
        cases = {
            "list": ("FractionAbove.reduce = lambda self, d, f, c: [1]\n", "not a mapping"),
            "infinity": (
                "FractionAbove.reduce = lambda self, d, f, c: {'x': float('inf')}\n",
                "JSON cannot write",
            ),
            "object": (
                "FractionAbove.reduce = lambda self, d, f, c: {'x': object()}\n",
                "JSON cannot write",
            ),
        }
        for label, (patch, fragment) in cases.items():
            with self.subTest(case=label):
                message = self.reduce_with(f"result_{label}", patch)
                self.assertIn("'frac'", message)
                self.assertIn(fragment, message)

    def test_a_nan_in_the_result_is_accepted(self):
        """Known-good: NaN is written as null, as n06's empty median bins are."""
        relative = self.write_extension(
            "ext/nan.py",
            FRACTION_SOURCE.read_text()
            + "FractionAbove.reduce = lambda self, d, f, c: {'x': float('nan')}\n",
        )
        raw = with_fraction(fixture_spec_raw())
        raw["extensions"] = [relative]
        output, info = self.output()
        result = reduce_run(self.load(raw), output, info).statistics["frac"]
        self.assertTrue(np.isnan(result["x"]))

    def test_a_system_exit_from_reduce(self):
        """Known-bad: sys.exit(0) in reduce is the kind's fault, a failed reduction."""
        message = self.reduce_with(
            "exits_in_reduce",
            "import sys\nFractionAbove.reduce = lambda self, d, f, c: sys.exit(0)\n",
        )
        self.assertIn("statistic kind 'fraction_above' raised SystemExit", message)

    def test_a_memory_error_from_reduce_propagates(self):
        """MemoryError is never recorded as a failed reduction: it propagates."""
        relative = self.write_extension(
            "ext/memory.py",
            FRACTION_SOURCE.read_text()
            + "def _full(self, d, f, c):\n    raise MemoryError('full')\n"
            + "FractionAbove.reduce = _full\n",
        )
        raw = with_fraction(fixture_spec_raw())
        raw["extensions"] = [relative]
        spec = self.load(raw)
        output, info = self.output()
        with self.assertRaises(MemoryError):
            reduce_run(spec, output, info)

    def test_a_core_fault_is_not_blamed_on_the_kind(self):
        """Known-bad: Mimic's mass_to_msun raising inside the core's conversion propagates as the
        core's own error, never as a kind's failed reduction."""
        real = reduction_module.load_mimic_helpers

        def broken_helpers(root):
            helpers = real(root)

            def mass_to_msun(*args, **kwargs):
                raise RuntimeError("core conversion broke")

            helpers.output_schema.mass_to_msun = mass_to_msun
            return helpers

        spec = self.load(fixture_spec_raw())
        output, info = self.output()
        with mock.patch.object(reduction_module, "load_mimic_helpers", broken_helpers):
            with self.assertRaises(RuntimeError) as caught:
                reduce_run(spec, output, info)
        self.assertNotIsInstance(caught.exception, ReductionError)
        self.assertEqual(str(caught.exception), "core conversion broke")

    def test_a_target_kinds_model_edges_are_checked_at_load(self):
        """Known-bad: model edges of the wrong length, not finite or decreasing, and a
        model_coordinate that raises, are refused when the spec is loaded, naming the spec, the
        statistic and the target kind's file."""
        cases = {
            "short": ("values[:-1]", "finite, strictly increasing"),
            "not finite": ("(float('nan'),) * len(values)", "finite, strictly increasing"),
            "decreasing": ("tuple(reversed(values))", "finite, strictly increasing"),
            "raises": ("1 / 0", "model_coordinate() raised ZeroDivisionError"),
            "exits": ("__import__('sys').exit(0)", "model_coordinate() raised SystemExit"),
        }
        for index, (label, (expression, fragment)) in enumerate(cases.items()):
            with self.subTest(case=label):
                relative = self.write_extension(
                    f"ext/coordinate{index}.py",
                    target_kind_source(f"shifty{index}", expression),
                )
                raw = fixture_spec_raw()
                raw["extensions"] = [relative]
                raw["statistics"][0]["target"] = {"kind": f"shifty{index}"}
                self.assert_extension_refused(
                    raw,
                    f"statistics[0].target: target kind 'shifty{index}' (ext/coordinate{index}.py)",
                    fragment,
                )

    def test_model_edges_backstop(self):
        """A target kind whose model_coordinate fails only after the load (here, patched) is
        refused by model_edges as a ReductionError naming the statistic and the target kind."""
        relative = self.write_extension("ext/later.py", target_kind_source("later", "values"))
        raw = fixture_spec_raw()
        raw["extensions"] = [relative]
        raw["statistics"][0]["target"] = {"kind": "later"}
        spec = self.load(raw)
        kind = spec.registry.target_kind("later")
        kind.model_coordinate = lambda target, values, ctx: 1 / 0
        with self.assertRaises(ReductionError) as caught:
            model_edges(spec, spec.statistics[0])
        message = str(caught.exception)
        for fragment in ("statistic 'mf'", "target kind 'later'", "ZeroDivisionError"):
            self.assertIn(fragment, message)


class TestIdentity(FixtureCase):
    """The reducer-set identity: hashed files and the core-added fields per statistic."""

    def identity(self, spec) -> str:
        return reducer_set_identity(spec, load_mimic_helpers(self.root))

    def test_the_extension_files_hash_is_in_the_identity_and_follows_its_bytes(self):
        spec = self.load(with_fraction(fixture_spec_raw()))
        output, info = self.output()
        code = reduce_run(spec, output, info).code
        digest = hashlib.sha256(FRACTION_SOURCE.read_bytes()).hexdigest()
        self.assertEqual(code[f"extension:{FRACTION_FILE}"], digest)
        self.assertEqual(
            set(code),
            {*code_digests(REDUCER_SET), f"extension:{FRACTION_FILE}"},
        )
        base = self.identity(spec)
        path = self.root / FRACTION_FILE
        path.write_bytes(path.read_bytes() + b"\n# an edit\n")
        self.assertNotEqual(self.identity(self.load(with_fraction(fixture_spec_raw()))), base)

    def test_statistic_kinds_and_extensions_are_hashed(self):
        """statistic_kinds.py and extensions.py are rows of the reducer-set code table
        (component_contracts.py and builtin_components.py are not), so a bump of the reducer-set
        code version, which a behavioural edit to either calls for, changes the identity."""
        code = code_digests(REDUCER_SET)
        self.assertIn("statistic_kinds.py", code)
        self.assertIn("extensions.py", code)
        self.assertNotIn("component_contracts.py", code)
        self.assertNotIn("builtin_components.py", code)
        spec = self.load(fixture_spec_raw())
        before = self.identity(spec)
        with mock.patch.dict(CODE_VERSIONS, {REDUCER_SET: CODE_VERSIONS[REDUCER_SET] + 1}):
            self.assertNotEqual(self.identity(spec), before)
        self.assertEqual(self.identity(spec), before)

    def test_an_observation_side_extension_file_is_not_hashed(self):
        """A file registering only a target function is loaded but changes no identity."""
        relative = self.write_extension(
            "ext/functions.py",
            "def register(registry):\n"
            "    registry.register_target_function('constant', lambda *a, **k: 1.0)\n",
        )
        raw = with_fraction(fixture_spec_raw())
        raw["extensions"].append(relative)
        spec = self.load(raw)
        base = self.identity(spec)
        self.assertIn(relative, dict(spec.extension_hashes))
        path = self.root / relative
        path.write_text(path.read_text() + "\n# an edit\n")
        self.assertEqual(self.identity(self.load(raw)), base)

    def test_every_statistic_carries_the_core_fields_with_or_without_a_target(self):
        """name, kind, snapshots, raw_units, model-space edges and the volume with its box
        fields."""
        raw = with_fraction(fixture_spec_raw())
        raw["statistics"].append(model_only_statistic())
        definition = reducer_set_definition(self.load(raw))
        volume = {
            "value": definition["volume"]["value"],
            "units": "Mpc^3 (comoving, h-free)",
            "box_size": 62.5,
            "hubble_h": H,
            "n_files": 4,
            "total_files": 8,
        }
        assert_approx(volume["value"], VOLUME_PHYS)
        core = {"name", "kind", "snapshots", "raw_units", "edges", "volume", "identity"}
        for entry in definition["statistics"]:
            with self.subTest(statistic=entry["name"]):
                self.assertEqual(set(entry), core)
                self.assertEqual(entry["volume"], volume)
        by_name = {entry["name"]: entry for entry in definition["statistics"]}
        self.assertEqual(by_name["frac"]["raw_units"], ["dimensionless", "none"])
        self.assertEqual(by_name["frac"]["kind"], "fraction_above")
        self.assertIsNone(by_name["frac"]["edges"])
        self.assertEqual(
            by_name["frac"]["identity"], {"property": "Type", "threshold": 0.5, "snapshots": [4, 3]}
        )
        self.assertEqual(by_name["mf_model"]["edges"], [9.0, 9.1, 9.2, 9.3])
        self.assertEqual(by_name["mf"]["raw_units"], [])
        self.assertEqual(by_name["frac"]["snapshots"], [4, 3])
        self.assertEqual(by_name["mf_model"]["snapshots"], [4])

    def test_a_kind_whose_identity_omits_its_snapshots_is_still_keyed_by_them(self):
        """The fraction kind with ``snapshots`` left out of its own ``identity()``: two specs
        differing only in the statistic's snapshots give the same kind identity (the known-bad
        the core guards against: alone, it would reduce other snapshots under one identity), but
        the core's ``snapshots`` field differs, and so does the reducer-set identity (known-good).
        """
        source = FRACTION_SOURCE.read_text()
        keyed = (
            '"threshold": definition.threshold,\n'
            '            "snapshots": list(definition.snapshots),\n'
        )
        self.assertEqual(source.count(keyed), 1)
        unkeyed = source.replace(keyed, '"threshold": definition.threshold,\n')
        relative = self.write_extension("ext/fraction_unkeyed.py", unkeyed)
        entries, identities = [], []
        for snapshots in ([4, 3], [4]):
            raw = with_fraction(fixture_spec_raw(), snapshots=snapshots)
            raw["extensions"] = [relative]
            spec = self.load(raw)
            entries.append(reducer_set_definition(spec)["statistics"][-1])
            identities.append(self.identity(spec))
        self.assertEqual(entries[0]["identity"], {"property": "Type", "threshold": 0.5})
        self.assertEqual(entries[0]["identity"], entries[1]["identity"])
        self.assertEqual([entry["snapshots"] for entry in entries], [[4, 3], [4]])
        self.assertNotEqual(identities[0], identities[1])


class TestStatisticWithoutTarget(FixtureCase):
    """A statistic without a target: reduced on model-coordinate edges."""

    def test_it_loads_and_is_reduced_on_its_declared_edges(self):
        """Known-good: edges 9.0-9.3 in h-free log10 Msun bin 9.05 | 9.105, 9.15 | 9.25: counts
        [1, 2, 1] (the converted mass function's [2, 1, 1] is the contrast)."""
        raw = fixture_spec_raw()
        raw["statistics"].append(model_only_statistic())
        spec = self.load(raw)
        statistic = spec.statistics[-1]
        self.assertIsNone(statistic.target_kind)
        self.assertIsNone(statistic.target)
        output, info = self.output()
        stats = reduce_run(spec, output, info).statistics
        self.assertEqual(stats["mf_model"]["counts"].tolist(), [1, 2, 1])
        self.assertEqual(stats["mf"]["counts"].tolist(), [2, 1, 1])
        assert_approx(stats["mf_model"]["phi"], np.array([1, 2, 1]) / (VOLUME_PHYS * 0.1))


class TestTargets(FixtureCase):
    """The target block's kind, the table target's scale and further columns, target columns."""

    def test_an_explicit_table_kind_equals_the_default(self):
        raw = fixture_spec_raw()
        raw["statistics"][0]["target"]["kind"] = "table"
        explicit = self.load(raw)
        self.assertEqual(explicit.statistics[0], self.load(fixture_spec_raw()).statistics[0])
        self.assertEqual(explicit.statistics[0].target_kind, "table")
        self.assertIsInstance(explicit.statistics[0].target, TableTarget)

    def test_a_binned_table_target_with_a_linear_x_conversion_is_refused_at_load(self):
        """Known-bad (n06's refusal, now at load): mf's x converted by convert_density, its
        witness recomputed for it (9.15 x 0.73^-2), so only the log10 edges cannot be
        converted."""
        raw = fixture_spec_raw()
        target = raw["statistics"][0]["target"]
        target["conversion"]["x"] = {"function": "convert_density", "h_power": -2, "table_h": 1}
        target["witnesses"][0]["expected"] = 9.15 * 0.73**-2
        message = self.assert_extension_refused(
            raw, "statistics[0].target: target kind 'table' (mimic_bench.target_kinds)"
        )
        self.assertIn("is not a log10 conversion", message)

    def test_an_unknown_target_kind_is_refused(self):
        raw = fixture_spec_raw()
        raw["statistics"][0]["target"]["kind"] = "no_such_kind"
        self.assert_spec_refused(
            raw,
            "statistics[0].target.kind: must be one of table, analytic, model_run, "
            "found 'no_such_kind'",
        )

    def test_scale_is_required_on_a_none_value_and_refused_on_x(self):
        raw = fixture_spec_raw()
        del raw["statistics"][1]["target"]["conversion"]["y"]["scale"]
        self.assert_spec_refused(raw, "statistics[1].target.conversion.y.scale: required key")
        raw = fixture_spec_raw()
        raw["statistics"][1]["target"]["conversion"]["x"]["scale"] = "log10"
        self.assert_spec_refused(raw, "statistics[1].target.conversion.x.scale: unknown key")
        raw = fixture_spec_raw()
        raw["statistics"][1]["target"]["conversion"]["y"]["scale"] = "ln"
        self.assert_spec_refused(raw, "statistics[1].target.conversion.y.scale", "linear, log10")
        raw = fixture_spec_raw()
        raw["statistics"][0]["target"]["conversion"]["y"]["scale"] = "linear"
        self.assert_spec_refused(raw, "statistics[0].target.conversion.y.scale: unknown key")

    def test_the_scales_of_converted_and_none_columns(self):
        spec = self.load(fixture_spec_raw())
        mf, multi = spec.statistics[0].target, spec.statistics[1].target
        self.assertEqual(
            [(c.role, c.scale) for c in mf.conversions],
            [("x", None), ("y", "linear"), ("err", "linear")],
        )
        self.assertEqual(
            [(c.role, c.scale) for c in multi.conversions], [("x", None), ("y", "log10")]
        )

    def test_further_columns(self):
        """Known-good: a further column of the multi table, converted none at log10; known-bad:
        a column already named by a role, one the table lacks, one without a scale."""
        raw = fixture_spec_raw()
        further = {"function": "none", "note": "a further column", "scale": "log10"}
        raw["statistics"][1]["target"]["columns"] = {"z_low": further}
        target = self.load(raw).statistics[1].target
        self.assertEqual(target.columns, ("z_low",))
        self.assertEqual(target.conversion("columns.z_low").scale, "log10")
        raw["statistics"][1]["target"]["columns"] = {"log10_phi": further}
        self.assert_spec_refused(raw, "statistics[1].target.columns.log10_phi", "role y")
        raw["statistics"][1]["target"]["columns"] = {"absent": further}
        self.assert_spec_refused(raw, "statistics[1].target.columns.absent", "no column 'absent'")
        raw["statistics"][1]["target"]["columns"] = {"z_low": {"function": "none", "note": "n"}}
        self.assert_spec_refused(raw, "statistics[1].target.columns.z_low.scale: required key")

    def test_the_real_spec_declares_the_driver_error_columns(self):
        spec = load_calibration_spec(BENCH_DIR / "specs" / "sage16-calibration.yaml", REPO_ROOT)
        sfrd = next(s for s in spec.statistics if s.name == "sfrd").target
        self.assertEqual(sfrd.columns, ("err_sum_1", "err_sum_2", "err_sum_3"))
        self.assertTrue(all(c.scale == "log10" for c in sfrd.conversions))

    def test_observed_gives_one_column_per_target_column(self):
        """The placeholder's successor: the table target's observed, with an assumed error model,
        gives one observed column per target column of the fixture's mf, in order (the values are
        checked in test_target_kinds, test_error_models and test_fit_definition)."""
        spec = self.load(fixture_spec_raw())
        statistic = spec.statistics[0]
        table = spec.registry.target_kind("table")
        model = AssumedModel(
            0.1, "a test", None, {"assumed": True, "sigma": 0.1, "label": "a test"}
        )
        use = ErrorModelUse(
            "assumed", "mimic_bench.error_models", spec.registry.error_model("assumed"), model
        )
        columns = target_columns(statistic)
        observed = table.observed(statistic.target, columns, use)
        self.assertEqual(tuple(entry.column for entry in observed.columns), columns)
        self.assertEqual([entry.sigma for entry in observed.columns], [0.1] * len(columns))

    def test_a_table_target_refuses_object_rows_for_snapshot_columns(self):
        """The table target is driven by the needs: snapshots with objects cannot be served."""
        text = FRACTION_SOURCE.read_text().replace(
            'TargetNeeds("snapshots", "linear", "one_per_column")',
            'TargetNeeds("snapshots", "linear", "objects")',
        )
        relative = self.write_extension("ext/objects.py", text)
        raw = with_fraction(fixture_spec_raw())
        raw["extensions"] = [relative]
        raw["statistics"][-1]["target"] = {"table": "fixdensity"}
        self.assert_spec_refused(raw, "statistics[5].target", "cannot serve")

    def test_target_columns_label_bins_and_snapshots(self):
        """Known-good: mf's bins [9, 9.1), [9.1, 9.2), [9.2, 9.3) with centres 9.05, 9.15,
        9.25; dens's snapshots 4, 3, 2 as snap004, snap003, snap002."""
        spec = self.load(fixture_spec_raw())
        mf = target_columns(spec.statistics[0])
        self.assertEqual([c.label for c in mf], ["[9, 9.1)", "[9.1, 9.2)", "[9.2, 9.3)"])
        assert_approx([c.centre for c in mf], [9.05, 9.15, 9.25])
        self.assertEqual({(c.statistic, c.group, c.snapshot) for c in mf}, {("mf", "mf", None)})
        self.assertEqual(
            target_columns(spec.statistics[3]),
            tuple(TargetColumn(f"snap00{s}", "dens", "dens", None, s) for s in (4, 3, 2)),
        )

    def test_edges_whose_labels_coincide_are_refused(self):
        """Known-bad: edges 1e-9 apart print alike at %.6g, so their labels would repeat."""
        raw = fixture_spec_raw()
        raw["statistics"].append(
            {**model_only_statistic(), "bins": {"edges": [9.0, 9.0000000001, 9.0000000002]}}
        )
        self.assert_spec_refused(raw, "statistics[5]", "not unique")


def fake_listdir(listings):
    """An ``os.listdir`` stand-in answering from ``listings`` (a directory's string to its names,
    or to the ``OSError`` listing it raises), so the spelling controls run on any volume."""

    def listdir(parent):
        names = listings[str(parent)]
        if isinstance(names, OSError):
            raise names
        return list(names)

    return listdir


class TestListedSpelling(unittest.TestCase):
    """n09-R2: the one caseless-spelling rule (:func:`listed_spelling`) and its two callers, the
    extension loader's spelling check and the benchmark's canonical spelling, with the directory
    listings patched. NFD is ``e`` and a combining acute, NFC the precomposed ``é``."""

    NFC, NFD = "kind_\u00e9.py", "kind_e\u0301.py"

    def spell(self, names, component):
        with mock.patch("mimic_bench.extensions.os.listdir", fake_listdir({"/r": names})):
            return listed_spelling(Path("/r"), component)

    def test_a_listed_name_or_a_unique_caseless_match_gives_the_name_on_disk(self):
        """Known-good: a listed component is its own spelling and listed as given; a case variant,
        another Unicode normalisation, or both, give the one listed name it matches caselessly,
        not listed as given."""
        names = ["fit.yaml", self.NFD, "spec.yaml"]
        self.assertEqual(self.spell(names, "fit.yaml"), ("fit.yaml", True))
        self.assertEqual(self.spell(names, self.NFD), (self.NFD, True))
        self.assertEqual(self.spell(names, "FIT.YAML"), ("fit.yaml", False))
        self.assertEqual(self.spell(names, self.NFC), (self.NFD, False))
        self.assertEqual(self.spell(names, self.NFC.upper()), (self.NFD, False))

    def test_no_caseless_match_or_several_give_the_component_as_given(self):
        """Known-bad: with no listed name of the same caseless form, or two (a case-sensitive
        directory holding ``fit.yaml`` and ``FIT.yaml``), the component is returned as given and
        not listed as given."""
        self.assertEqual(self.spell(["spec.yaml"], "Fit.yaml"), ("Fit.yaml", False))
        self.assertEqual(self.spell([], "Fit.yaml"), ("Fit.yaml", False))
        self.assertEqual(self.spell(["fit.yaml", "FIT.yaml"], "Fit.yaml"), ("Fit.yaml", False))
        self.assertEqual(
            self.spell([self.NFC, self.NFD], self.NFC.upper()), (self.NFC.upper(), False)
        )

    def test_an_unlistable_parent_is_reported_distinctly(self):
        """Known-bad: a parent ``os.listdir`` refuses raises :class:`UnlistableDirectoryError`
        (an ``OSError`` carrying the listing error's ``errno`` and ``strerror``, the directory and
        the error as its cause); a listable one does not."""
        refused = PermissionError(13, "Permission denied")
        with mock.patch("mimic_bench.extensions.os.listdir", fake_listdir({"/r": refused})):
            with self.assertRaises(UnlistableDirectoryError) as caught:
                listed_spelling(Path("/r"), "fit.yaml")
        self.assertIsInstance(caught.exception, OSError)
        self.assertEqual(caught.exception.errno, 13)
        self.assertEqual(caught.exception.strerror, "Permission denied")
        self.assertEqual(caught.exception.filename, "/r")
        self.assertIs(caught.exception.__cause__, refused)
        self.assertEqual(self.spell(["fit.yaml"], "fit.yaml"), ("fit.yaml", True))

    def callers(self, listings, relative):
        """The loader's check of ``/r/<relative>`` against the root ``/r`` (``None`` when it
        passes, else the refusal's message) and the benchmark's spelling of that path."""
        path = Path("/r") / relative
        listings = {"/": ["r"], **listings}
        with mock.patch("mimic_bench.extensions.os.listdir", fake_listdir(listings)):
            spelled = benchmark_module._listed_spelling(path)
            try:
                _check_spelling(Path("/r"), path, relative)
                refusal = None
            except ExtensionError as exc:
                refusal = str(exc)
        return refusal, spelled.as_posix()

    def test_an_unmatched_component_is_refused_by_the_loader_and_kept_by_the_benchmark(self):
        """Known-bad: ``ext/Kind.py`` where the directory lists no name of its caseless form, or
        two: the loader refuses it (the name on disk given as the component, as before) and the
        benchmark keeps it as given. Known-good: an exact spelling passes the loader and keeps its
        spelling; a unique case variant is refused naming the name on disk, which the benchmark
        spells."""
        mismatch = (
            "ext/Kind.py resolves to ext/Kind.py, whose name on disk is ext/Kind.py; the path's "
            "components must match the names on disk exactly (in case and Unicode normalisation)"
        )
        for names in (["other.py"], ["kind.py", "KIND.py"]):
            with self.subTest(names=names):
                listings = {"/r": ["ext"], "/r/ext": names}
                self.assertEqual(
                    self.callers(listings, "ext/Kind.py"), (mismatch, "/r/ext/Kind.py")
                )
        listings = {"/r": ["ext"], "/r/ext": ["kind.py"]}
        self.assertEqual(self.callers(listings, "ext/kind.py"), (None, "/r/ext/kind.py"))
        refusal, spelled = self.callers(listings, "ext/Kind.py")
        self.assertIn(
            "ext/Kind.py resolves to ext/Kind.py, whose name on disk is ext/kind.py", refusal
        )
        self.assertEqual(spelled, "/r/ext/kind.py")

    def test_an_unlistable_parent_is_refused_by_the_loader_and_kept_by_the_benchmark(self):
        """The callers' difference: an unlistable ``/r/ext`` makes the loader refuse with "cannot
        list", the listing error's text in parentheses, and leaves the benchmark's spelling of
        that component as given while it goes on spelling the components below it."""
        listings = {
            "/r": ["ext"],
            "/r/ext": PermissionError(13, "Permission denied"),
            "/r/ext/Sub": ["kind.py"],
        }
        refusal, spelled = self.callers(listings, "ext/Sub/KIND.py")
        self.assertEqual(refusal, "ext/Sub/KIND.py: cannot list /r/ext (Permission denied)")
        self.assertEqual(spelled, "/r/ext/Sub/kind.py")


class TestRunCommand(unittest.TestCase):
    """The run command carries the outside kind through the store, and refuses a bad file."""

    def setUp(self):
        self.enterContext(in_process_mimic())
        self.base = tmp_path(self)

    def command(self, raw: dict, root: Path | None = None):
        raw = {**raw, "store": str(self.base / "store")}
        path = self.base / "spec.yaml"
        path.write_text(yaml.safe_dump(raw, sort_keys=False))
        if root is None:
            root = fake_mimic_root(
                self.base, fake_calibration_mimic_script(), calibration_spec=path
            )
        arguments = ["run", "--spec", str(path), "--set", "test", "--workers", "1"]
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(cli, "REPO_ROOT", root):
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                status = cli.main(arguments)
        return status, out.getvalue(), err.getvalue(), root

    def test_the_outside_kind_is_reduced_into_the_store(self):
        """Known-good: the fake run's Type at snapshot 63, its fraction above 0.5 stored."""
        raw = raw_mini_spec()
        raw["extensions"] = [FRACTION_FILE]
        raw["statistics"].append(fraction_statistic(snapshots=[63]))
        status, out, err, _ = self.command(raw)
        self.assertEqual(status, 0, out + err)
        reductions = sorted((self.base / "store" / "runs").glob("*/reductions/*.json"))
        self.assertEqual(len(reductions), 2)  # two design rows, two runs
        for path in reductions:
            document = json.loads(path.read_text())
            frac = document["statistics"]["frac"]
            self.assertEqual(frac["n"], [400])
            self.assertTrue(0 < frac["above"][0] < 400)
            self.assertIn(f"extension:{FRACTION_FILE}", document["code"])

    def test_a_kind_that_raises_is_a_failed_reduction_then_skipped(self):
        """Known-bad: a test-local fraction_above whose reduce raises. The run verifies, its
        reduction fails (exit 2, the attempt failed with failed_reduction the identity); a second
        command skips the failed key (exit 2) under slice 1's policy."""
        raw = raw_mini_spec()
        status, out, err, root = self.command(raw)
        self.assertEqual(status, 0, out + err)
        relative = "ext/raising_reduce.py"
        (root / "ext").mkdir()
        (root / relative).write_text(
            FRACTION_SOURCE.read_text() + "FractionAbove.reduce = lambda self, d, f, c: 1 / 0\n"
        )
        raw["extensions"] = [relative]
        raw["statistics"].append(fraction_statistic(snapshots=[63]))
        status, out, err, _ = self.command(raw, root)
        self.assertEqual(status, 2, out + err)
        spec = load_calibration_spec(self.base / "spec.yaml", root)
        identity = reducer_set_identity(spec, load_mimic_helpers(root))
        records = [
            json.loads(path.read_text())
            for path in sorted((self.base / "store" / "runs").glob("*/record.json"))
        ]
        self.assertEqual(len(records), 2)
        for record in records:
            attempt = record["attempts"][-1]
            self.assertEqual(attempt["status"], "failed")
            self.assertEqual(attempt["failed_reduction"], identity)
            failure = record["reduction_failures"][identity]
            self.assertIn("statistic kind 'fraction_above' raised ZeroDivisionError", failure)
        status, out, err, _ = self.command(raw, root)
        self.assertEqual(status, 2, out + err)
        self.assertIn("skipped failed 2", out + err)

    def test_a_faulty_target_kind_exits_1_before_any_run(self):
        """Known-bad: a target kind whose model_coordinate raises is refused at load (exit 1),
        naming the target kind's file, and Mimic is not run."""
        raw = raw_mini_spec()
        status, out, err, root = self.command(raw)
        self.assertEqual(status, 0, out + err)
        runs_before = (root / "fake_mimic_runs.log").read_text().count("\n")
        (root / "ext").mkdir()
        (root / "ext" / "shifty.py").write_text(target_kind_source("shifty", "1 / 0"))
        raw["extensions"] = ["ext/shifty.py"]
        raw["statistics"][0]["target"] = {"kind": "shifty"}
        status, out, err, _ = self.command(raw, root)
        self.assertEqual(status, 1, out + err)
        self.assertIn("target kind 'shifty' (ext/shifty.py)", err)
        self.assertIn("model_coordinate() raised ZeroDivisionError", err)
        self.assertEqual((root / "fake_mimic_runs.log").read_text().count("\n"), runs_before)

    def test_a_bad_extension_file_exits_1(self):
        raw = raw_mini_spec()
        status, out, err, root = self.command(raw)
        self.assertEqual(status, 0, out + err)
        (root / "ext").mkdir()
        (root / "ext" / "bad.py").write_text("def register(registry):\n    pass\n")
        raw["extensions"] = ["ext/bad.py"]
        status, out, err, _ = self.command(raw, root)
        self.assertEqual(status, 1, out + err)
        self.assertIn("extensions[0]", err)
        self.assertIn("registered nothing", err)

    def test_extension_error_is_a_refused_input(self):
        self.assertIn(ExtensionError, cli.REFUSED_INPUT_ERRORS)


if __name__ == "__main__":
    unittest.main()
