"""The second-package specs: sage26 and sham, their parameter ranges, the double-Schechter target
function and the whole-box rule of a horizontal tree type.

Each shipped spec and fit definition (``specs/sage26-calibration.yaml``, ``sage26-fit-core.yaml``,
``sham-calibration.yaml``, ``sham-fit.yaml``) is loaded against this repository, its parameters,
switches and statistics checked as the specs state them. Each of
``models/sage26/parameter_ranges.yaml``'s 21 entries is checked against ``SAGE26_RANGES``: its
range, scale and searched, and the words of its range's ground in its reason; its
``RecycleFraction`` and ``Yield`` entries are ``models/sage16/parameter_ranges.yaml``'s.
``models/sham/parameter_ranges.yaml``'s searched ranges are checked against their stated centres
and widths.
The extension ``specs/extensions/double_schechter.py`` reproduces the micro-Uchuu conversion of
``models/sham/README.md`` and three densities worked by hand in this file, and a wrong ``h_sim``
changes its value. A partial box on a ``horizontal_hdf5`` simulation is refused, at load and through
``with_box`` (which ``confirm`` uses), and a partial box on ``lhalo_binary`` is not. ``run`` takes
the sage26 spec end to end against the fake Mimic of ``tests/common.py``.

``specs/sage26-millennium-calibration.yaml`` and its template
``specs/templates/sage26_millennium-fixed.yaml`` are checked against what they declare: the
template is the package's ``sage26_millennium.yaml`` but for the fixed time-step scheme, and the
spec's statistics, box, substep range and set sizes are those of
``specs/sage16-substeps-calibration.yaml``. Its fits and check (``sage26-millennium-fit-core.yaml``,
``sage26-millennium-fit-driver.yaml``, ``sage26-millennium-check-heldback.yaml``) are the ``sage16``
ones but for their names and ``sigma_disc``, and each ``sigma_disc`` is the root of the sum of the
squares of the terms its comment lists.
"""

import contextlib
import copy
import dataclasses
import importlib.util
import inspect
import io
import json
import math
import os
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import yaml

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import mimic_bench.cli as cli  # noqa: E402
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
    HELD_NUMERICS,
    HELD_SWITCH,
    STORE_ENV,
    CalibrationSpecError,
    HeldValue,
    Substeps,
    load_calibration_spec,
    with_box,
)
from mimic_bench.fit_definition import (  # noqa: E402
    load_check_definition,
    load_fit_definition,
)
from mimic_bench.metadata import read_parameter_ranges  # noqa: E402
from mimic_bench.target_kinds import RESERVED_PARAMETERS  # noqa: E402

SPECS = BENCH_DIR / "specs"
SAGE16_SPEC = SPECS / "sage16-calibration.yaml"
SAGE16_FIT = SPECS / "sage16-fit-core.yaml"
SAGE26_SPEC = SPECS / "sage26-calibration.yaml"
SAGE26_FIT = SPECS / "sage26-fit-core.yaml"
SAGE16_SUBSTEPS_SPEC = SPECS / "sage16-substeps-calibration.yaml"
MILLENNIUM_SPEC = SPECS / "sage26-millennium-calibration.yaml"
MILLENNIUM_TEMPLATE = SPECS / "templates" / "sage26_millennium-fixed.yaml"
MILLENNIUM_SHIPPED = REPO_ROOT / "models/sage26/input/sage26_millennium.yaml"
MILLENNIUM_DEFINITIONS = (
    # (loader, the sage16 file, the sage26 file)
    (load_fit_definition, SAGE16_FIT, SPECS / "sage26-millennium-fit-core.yaml"),
    (
        load_fit_definition,
        SPECS / "sage16-fit-driver.yaml",
        SPECS / "sage26-millennium-fit-driver.yaml",
    ),
    (
        load_check_definition,
        SPECS / "sage16-check-heldback.yaml",
        SPECS / "sage26-millennium-check-heldback.yaml",
    ),
)
SHAM_SPEC = SPECS / "sham-calibration.yaml"
SHAM_FIT = SPECS / "sham-fit.yaml"
EXTENSION = SPECS / "extensions" / "double_schechter.py"

SAGE26_TEMPLATE = REPO_ROOT / "models/sage26/input/sage26_mini-millennium.yaml"
SHAM_TEMPLATE = REPO_ROOT / "models/sham/input/sham_micro-uchuu-horizontal.yaml"

SAGE26_SWITCHES = (
    "CGMrecipeOn",
    "EnhancedStarFormationOn",
    "ConcentrationOn",
    "SFprescription",
    "H2RadialIntegrationOn",
    "H2RadialNBins",
    "H2RadialRMaxFactor",
    "StarburstColdGasOn",
    "FIREmodeOn",
    "RamPressureStrippingOn",
    "AGNrecipe",
    "BulgeSizeOn",
    "ReionizationOn",
    "SupernovaRecipeOn",
    "DiskInstabilityOn",
    "DarkSAGEMode",
    "DustySAGEMode",
)
"""The sage26 flags and choices, and its single-valued settings (``models/sage26/README.md``)."""

DESIGN = "design choice about the shipped value"
"""The words of a range set about the run file's value, not from a cited source."""

SAGE26_RANGES = {
    # name: (range, scale, searched, the words of the range's ground in the reason)
    "GlobalBaryonFraction": ((0.10, 0.20), "linear", False, (DESIGN,)),
    "Reionization_z0": (
        (7.0, 80.0),
        "log",
        False,
        ("Kravtsov et al. (2004, ApJ 609, 482)", "Croton et al. (2016"),
    ),
    "Reionization_zr": (
        (0.7, 8.0),
        "log",
        False,
        ("Kravtsov et al. (2004, ApJ 609, 482)", "Croton et al. (2016"),
    ),
    "MShockMsun": ((2.0e11, 2.0e12), "log", True, ("Keres et al. (2009", "Dekel & Birnboim (2006")),
    "EnhancedSFEfficiency": (
        (0.2, 1.0),
        "linear",
        True,
        ("Li et al. (2024", "the module enforces", "cited range's lower end"),
    ),
    "SfrEfficiency": (
        (0.001, 0.25),
        "log",
        True,
        (DESIGN, "factor 50 below", "as sage16's rule has it"),
    ),
    "StarFormingDiskFactor": ((0.6, 10.0), "log", True, ("the bound the modules enforce",)),
    "EnergySN": ((1.0e50, 1.0e52), "log", False, ("Lagos et al. 2013",)),
    "EtaSN": ((5.0e-4, 5.0e-2), "log", False, ("Bradley et al. 2026",)),
    "FeedbackReheatingEpsilon": ((0.58, 9.667), "log", True, (DESIGN, "10/3 above")),
    "FeedbackEjectionEfficiency": ((0.06, 1.5), "log", True, (DESIGN,)),
    "ReIncorporationFactor": ((0.038, 0.95), "log", True, (DESIGN,)),
    "RadioModeEfficiency": (
        (0.001168, 0.292),
        "log",
        True,
        (DESIGN, "factor 50 below", "as sage16's rule has it", "Bondi rate", "/ h"),
    ),
    "BlackHoleGrowthRate": ((0.003, 0.075), "log", True, (DESIGN,)),
    "QuasarModeEfficiency": (
        (0.0001, 0.025),
        "log",
        True,
        (
            DESIGN,
            "factor 50 below",
            "as sage16's rule has it",
            "0.00099",
            "below its factor-5 bound",
        ),
    ),
    "RecycleFraction": ((0.2, 0.6), "linear", False, (DESIGN,)),
    "Yield": (
        (0.015, 0.040),
        "log",
        True,
        ("Vincenzo", "Krumholz", "Peeples", "Griffith", "Chabrier"),
    ),
    "FracZleaveDisk": ((0.0, 0.6), "linear", True, (DESIGN,)),
    "ThresholdMajorMerger": ((0.1, 0.5), "linear", True, (DESIGN,)),
    "ThresholdSatDisruption": ((0.25, 4.0), "log", True, (DESIGN,)),
    "MergerTimeFactor": (
        (0.8, 3.3),
        "log",
        True,
        ("Boylan-Kolchin et al. 2008", "the module enforces"),
    ),
}
"""``models/sage26/parameter_ranges.yaml``'s 21 entries in its order, written out from the
package's stated ranges: range, scale, searched, and the words its reason carries."""

SAGE26_HELD = [
    "GlobalBaryonFraction",
    "Reionization_z0",
    "Reionization_zr",
    "EnergySN",
    "EtaSN",
    "RecycleFraction",
]
"""The six parameters the sage26 ranges hold, in the ranges file's order."""

SAGE26_SEARCHED = [
    "MShockMsun",
    "EnhancedSFEfficiency",
    "SfrEfficiency",
    "StarFormingDiskFactor",
    "FeedbackReheatingEpsilon",
    "FeedbackEjectionEfficiency",
    "ReIncorporationFactor",
    "RadioModeEfficiency",
    "BlackHoleGrowthRate",
    "QuasarModeEfficiency",
    "Yield",
    "FracZleaveDisk",
    "ThresholdMajorMerger",
    "ThresholdSatDisruption",
    "MergerTimeFactor",
]
"""The 15 parameters the shipped sage26 spec searches (the ranges file's 21 entries less the six
of :data:`SAGE26_HELD`), in the ranges file's order."""

SHAM_SEARCHED = {
    # name: (scale, half-width: in the value for linear, in dex for log)
    "ShamTargetLogMstar": ("linear", 0.3),
    "ShamTargetPhi1": ("log", 0.3),
    "ShamTargetAlpha1": ("linear", 0.3),
    "ShamTargetPhi2": ("log", 0.3),
    "ShamTargetAlpha2": ("linear", 0.3),
}
SHAM_HELD = (
    "ShamTargetHubble",
    "ShamTargetLogMassFloor",
    "ShamTargetRedshiftMax",
    "ShamMinVpeak",
    "ShamHistoryMinParticles",
    "ShamMajorMergerRatio",
    "ShamSeed",
    "ShamPersistentScatter",
    "ShamStellarMassScatter",
)

SHAM_SWITCH = ("ShamStellarMassProperty", "vpeak")
"""The template parameter whose value is text, which the spec holds as a switch."""


def template_parameters(path: Path) -> dict:
    """A template's ``modules.parameters``."""
    return yaml.safe_load(path.read_text())["modules"]["parameters"]


def load_extension_module():
    """The double-Schechter extension file, imported as a module for its functions."""
    spec = importlib.util.spec_from_file_location("double_schechter_under_test", EXTENSION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TestSage26Ranges(unittest.TestCase):
    """``models/sage26/parameter_ranges.yaml``: its entries, in order, have the range, scale and
    searched of :data:`SAGE26_RANGES`, each reason carrying the words of its range's ground (a
    cited source, a bound a module enforces, or a design choice about the run file's value), and
    its ``RecycleFraction`` and ``Yield`` entries are sage16's."""

    @classmethod
    def setUpClass(cls):
        cls.sage16 = {
            r.name: r
            for r in read_parameter_ranges(
                REPO_ROOT / "models/sage16",
                REPO_ROOT / "models/sage16/input/sage16_millennium.yaml",
            )
        }
        cls.sage26 = read_parameter_ranges(REPO_ROOT / "models/sage26", SAGE26_TEMPLATE)

    def test_every_continuous_interval_parameter_and_nothing_else(self):
        """38 template parameters: 21 ranged (each a number), 17 switches or single values."""
        parameters = template_parameters(SAGE26_TEMPLATE)
        ranged = [record.name for record in self.sage26]
        self.assertEqual(len(parameters), 38)
        self.assertEqual(len(ranged), 21)
        self.assertEqual(sorted(ranged + list(SAGE26_SWITCHES)), sorted(parameters))
        self.assertEqual(ranged, [name for name in parameters if name in ranged])  # file order

    def test_each_entry_has_its_range_scale_searched_and_ground(self):
        """The 21 entries of :data:`SAGE26_RANGES`, in its order: each one's range, scale and
        searched as written there, and its reason carrying each of the words listed. 21 entries,
        6 held, so 15 searched."""
        self.assertEqual([record.name for record in self.sage26], list(SAGE26_RANGES))
        for record in self.sage26:
            with self.subTest(name=record.name):
                bounds, scale, searched, words = SAGE26_RANGES[record.name]
                self.assertEqual(
                    (record.range, record.scale, record.searched), (bounds, scale, searched)
                )
                for word in words:
                    self.assertIn(word, record.reason)
        held = [record.name for record in self.sage26 if not record.searched]
        self.assertEqual(held, SAGE26_HELD)
        self.assertEqual(len(self.sage26) - len(held), 15)

    def test_recycle_fraction_and_yield_are_sage16s(self):
        """RecycleFraction (held) and Yield (searched) have sage16's range, scale, searched and
        reason, word for word."""
        sage26 = {record.name: record for record in self.sage26}
        for name in ("RecycleFraction", "Yield"):
            with self.subTest(name=name):
                record, other = sage26[name], self.sage16[name]
                self.assertEqual(
                    (record.range, record.scale, record.searched, record.reason),
                    (other.range, other.scale, other.searched, other.reason),
                )

    def test_a_switch_with_a_range_is_refused(self):
        """Known-bad: declaring a ranged parameter under the sage26 spec's switches is refused."""
        raw = yaml.safe_load(SAGE26_SPEC.read_text())
        raw["switches"]["MShockMsun"] = 6.0e11
        path = tmp_path(self) / "spec.yaml"
        path.write_text(yaml.safe_dump(raw, sort_keys=False))
        with self.assertRaisesRegex(CalibrationSpecError, "cannot also be a switch"):
            load_calibration_spec(path, REPO_ROOT)


class TestSage26Spec(unittest.TestCase):
    """The shipped sage26 spec and fit load as they state."""

    @classmethod
    def setUpClass(cls):
        cls.spec = load_calibration_spec(SAGE26_SPEC, REPO_ROOT)
        cls.sage16 = load_calibration_spec(SAGE16_SPEC, REPO_ROOT)

    def test_sage26_uses_the_full_mini_millennium_box_and_holds_substeps_at_ten(self):
        spec = self.spec
        self.assertEqual((spec.model, spec.simulation), ("sage26", "mini-millennium"))
        self.assertEqual(
            spec.template, REPO_ROOT / "models/sage26/input/sage26_mini-millennium.yaml"
        )
        self.assertEqual((spec.box.first_file, spec.box.last_file, spec.box.total_files), (0, 7, 8))
        self.assertAlmostEqual(spec.box.volume, 62.5**3)
        self.assertIsNone(spec.substeps)
        self.assertEqual(spec.held_fixed[0], HeldValue("SubSteps", 10, HELD_NO_SUBSTEPS))
        self.assertEqual(spec.extensions, ())

    def test_parameters_and_switches(self):
        """The 15 of :data:`SAGE26_SEARCHED` searched and the six of :data:`SAGE26_HELD` held by
        the ranges (21 entries less six held, so 15 searched), every switch at the template's
        value."""
        spec = self.spec
        template = template_parameters(SAGE26_TEMPLATE)
        self.assertEqual([p.name for p in spec.parameters.searched], SAGE26_SEARCHED)
        self.assertEqual([p.name for p in spec.parameters.held], SAGE26_HELD)
        self.assertEqual(tuple(switch.name for switch in spec.switches), SAGE26_SWITCHES)
        for switch in spec.switches:
            self.assertEqual(switch.value, template[switch.name])
        reasons = {held.key.rpartition(".")[2]: held.reason for held in spec.held_fixed}
        for name in SAGE26_SWITCHES:
            self.assertEqual(reasons[name], HELD_SWITCH)
        for name in SAGE26_HELD:
            self.assertEqual(reasons[name], HELD_BY_RANGES)

    def test_the_sage16_specs_statistics_and_targets(self):
        """Every statistic is the sage16 spec's: name, kind, snapshots, redshifts, edges, target
        kind, target and held back."""
        self.assertEqual(len(self.spec.statistics), 6)
        for mine, theirs in zip(self.spec.statistics, self.sage16.statistics, strict=True):
            with self.subTest(statistic=mine.name):
                self.assertEqual(mine.name, theirs.name)
                self.assertEqual(mine.kind, theirs.kind)
                self.assertEqual(mine.snapshots, theirs.snapshots)
                self.assertEqual(mine.redshifts, theirs.redshifts)
                self.assertEqual(mine.edges, theirs.edges)
                self.assertEqual(mine.target_kind, theirs.target_kind)
                self.assertEqual(mine.target, theirs.target)
                self.assertEqual(mine.held_back, theirs.held_back)

    def test_small_design_and_no_default_store(self):
        design = self.spec.design
        self.assertEqual(
            [(s.name, s.size) for s in design.sets], [("design", 64), ("validation", 32)]
        )
        self.assertIsNone(self.spec.declared_store)

    def test_marked_second_package_check(self):
        for path in (SAGE26_SPEC, SAGE26_FIT):
            self.assertIn("NO RESULT IS QUOTED", path.read_text())

    def test_the_fit_is_sage16s_restated(self):
        """The fit definition's statistics, weights, error models and masked columns are the
        sage16 fit's, with the same observed values and sigmas."""
        fit = load_fit_definition(SAGE26_FIT, self.spec)
        theirs = load_fit_definition(SAGE16_FIT, self.sage16)
        self.assertEqual(fit.name, "sage26-fit-core")
        self.assertEqual(fit.implausibility_cut, theirs.implausibility_cut)
        self.assertEqual([s.name for s in fit.statistics], ["smf_z0"])
        for mine, other in zip(fit.statistics, theirs.statistics, strict=True):
            with self.subTest(statistic=mine.name):
                self.assertEqual((mine.name, mine.weight), (other.name, other.weight))
                self.assertEqual(mine.sigma_disc, other.sigma_disc)
                self.assertEqual(mine.error_model.provenance, other.error_model.provenance)
                ours = [(c.column.label, c.value, c.sigma) for c in fit.observed(mine.name)]
                sixteen = [(c.column.label, c.value, c.sigma) for c in theirs.observed(other.name)]
                self.assertEqual(ours, sixteen)


def ordered(value):
    """``value`` with every mapping as its list of items, so that key order is compared too."""
    if isinstance(value, dict):
        return [(key, ordered(item)) for key, item in value.items()]
    if isinstance(value, list):
        return [ordered(item) for item in value]
    return value


def comment_before_design(path: Path) -> str:
    """The comment block just above a spec's ``design:`` key, as one line of words."""
    lines = path.read_text().splitlines()
    block = []
    for line in reversed(lines[: lines.index("design:")]):
        if not line.startswith("#"):
            break
        block.append(line.lstrip("#"))
    return " ".join(" ".join(reversed(block)).split())


class TestSage26MillenniumTemplate(unittest.TestCase):
    """The fixed-scheme template of sage26 on Millennium against the package's run file."""

    def test_only_the_time_step_scheme_differs_from_the_shipped_run_file(self):
        """The template states the fixed scheme at 10 substeps and no dynamic clamp; with those
        three keys of the shipped run file replaced the two are equal, key order included, with
        every value as written."""
        template = yaml.load(MILLENNIUM_TEMPLATE.read_text(), Loader=yaml.BaseLoader)
        shipped = yaml.load(MILLENNIUM_SHIPPED.read_text(), Loader=yaml.BaseLoader)
        self.assertEqual(template["TimestepScheme"], "fixed")
        self.assertEqual(template["SubSteps"], "10")
        self.assertNotIn("MinDynamicSubsteps", template)
        self.assertNotIn("MaxDynamicSubsteps", template)
        self.assertEqual(shipped["TimestepScheme"], "dynamic")
        del shipped["MinDynamicSubsteps"], shipped["MaxDynamicSubsteps"]
        shipped["TimestepScheme"] = "fixed"
        self.assertEqual(ordered(template), ordered(shipped))


class TestSage26MillenniumSpec(unittest.TestCase):
    """The sage26 spec on Millennium, against what the sage16 range spec declares."""

    @classmethod
    def setUpClass(cls):
        with mock.patch.dict(os.environ):
            os.environ.pop(STORE_ENV, None)
            cls.spec = load_calibration_spec(MILLENNIUM_SPEC, REPO_ROOT)
            cls.sage16 = load_calibration_spec(SAGE16_SUBSTEPS_SPEC, REPO_ROOT)
        cls.raw = yaml.safe_load(MILLENNIUM_SPEC.read_text())
        cls.sage16_raw = yaml.safe_load(SAGE16_SUBSTEPS_SPEC.read_text())

    def test_model_simulation_and_template(self):
        spec = self.spec
        self.assertEqual((spec.model, spec.simulation), ("sage26", "millennium"))
        self.assertEqual(spec.template, MILLENNIUM_TEMPLATE)

    def test_parameters_come_from_the_package_with_no_override(self):
        """The 15 of :data:`SAGE26_SEARCHED` searched and the six of :data:`SAGE26_HELD` held by
        the ranges, and the other 17 template parameters switches at the template's values."""
        self.assertEqual(self.raw["parameters"], {"from_metadata": True, "overrides": []})
        self.assertEqual([p.name for p in self.spec.parameters.searched], SAGE26_SEARCHED)
        self.assertEqual([p.name for p in self.spec.parameters.held], SAGE26_HELD)
        self.assertEqual(tuple(s.name for s in self.spec.switches), SAGE26_SWITCHES)
        template = template_parameters(MILLENNIUM_TEMPLATE)
        for switch in self.spec.switches:
            self.assertEqual(switch.value, template[switch.name])
        self.assertEqual(len(SAGE26_SEARCHED) + len(SAGE26_HELD) + len(SAGE26_SWITCHES), 38)
        self.assertEqual(len(template), 38)

    def test_statistics_box_substeps_and_set_sizes_are_the_sage16_range_specs(self):
        """Equal as written and as loaded: the statistics with their observations and
        conversions, the box, the substep range and the sets' names, sizes and order."""
        for key in ("statistics", "box", "substeps"):
            with self.subTest(key=key):
                self.assertEqual(self.raw[key], self.sage16_raw[key])
        self.assertEqual(self.spec.statistics, self.sage16.statistics)
        self.assertEqual(self.spec.box, self.sage16.box)
        self.assertEqual(self.spec.substeps, Substeps(None, (1, 200), "log"))
        self.assertEqual(self.spec.design.sets, self.sage16.design.sets)
        self.assertEqual(self.raw["design"]["sets"], self.sage16_raw["design"]["sets"])

    def test_the_held_out_comment_states_the_sage16_specs_limit_and_chances(self):
        """From the limit's count on, the comment above ``design:`` is word for word the sage16
        range spec's; only the words naming whose fits declare the limit differ."""
        mine = comment_before_design(MILLENNIUM_SPEC)
        theirs = comment_before_design(SAGE16_SUBSTEPS_SPEC)
        for comment in (mine, theirs):
            self.assertIn("false_exclusion_max of 0.075", comment)
        anchor = "at most 38 of 512"
        self.assertEqual(mine[mine.index(anchor) :], theirs[theirs.index(anchor) :])

    def test_the_fixed_scheme_is_held_and_listed(self):
        """``TimestepScheme: fixed`` is the one numerics setting held; SubSteps is not held."""
        held = self.spec.held_fixed
        self.assertEqual(
            [h for h in held if h.reason == HELD_NUMERICS],
            [HeldValue("TimestepScheme", "fixed", HELD_NUMERICS)],
        )
        self.assertNotIn("SubSteps", [h.key for h in held])

    def test_the_store_is_null(self):
        self.assertIsNone(self.raw["store"])
        self.assertIsNone(self.spec.declared_store)


SURVEYS = "the scatter between surveys"
BOX_OFFSET = "the partial-box offset"
COSMOLOGY = "the cosmology residual"

MILLENNIUM_TERMS = {
    "smf_z0": ((0.010693, BOX_OFFSET), (0.030460, SURVEYS)),
    "smf_z0_driver": ((0.010795, BOX_OFFSET), (0.030460, SURVEYS)),
    "smf_z1p25": ((0.008471, BOX_OFFSET), (0.060243, COSMOLOGY), (0.0, SURVEYS)),
    "smf_z2p25": ((0.0, BOX_OFFSET), (0.065393, COSMOLOGY), (0.0, SURVEYS)),
    "sfrd": ((0.009052, BOX_OFFSET), (0.0381722, SURVEYS)),
    "bhbm_z0": ((0.0, BOX_OFFSET),),
}
"""The measured terms of each sage26 discrepancy on Millennium, in dex, in their comment's order: the
offsets measured for sage26, and the other terms, which do not depend on the model, those of the
sage16 files."""


def discrepancy_comment(path: Path, statistic: str) -> tuple[str, list[tuple[float, str]], float]:
    """What a definition file's comment states of one statistic's ``sigma_disc``.

    Returns:
        The terms inside its ``sqrt(...)``, as written; the ``(value, words)`` of each bullet
        ``* value, words``; and the value the ``sqrt(...)`` is said to equal.
    """
    lines = path.read_text().splitlines()
    block = []
    for line in lines[lines.index(f"  - name: {statistic}") + 1 :]:
        if line.startswith("    sigma_disc:"):
            break
        if line.startswith("    # "):
            block.append(line.removeprefix("    # "))
    root, stated = re.search(r"sqrt\((.*?)\) = ([0-9.]+[0-9]|0)\.", " ".join(block)).groups()
    bullets = [re.fullmatch(r"\* ([0-9.]+), (.*)", line) for line in block]
    return root, [(float(b[1]), b[2]) for b in bullets if b], float(stated)


class TestSage26MillenniumDefinitions(unittest.TestCase):
    """The sage26 fits and check on Millennium, against the sage16 ones over the same range."""

    @classmethod
    def setUpClass(cls):
        with mock.patch.dict(os.environ):
            os.environ.pop(STORE_ENV, None)
            spec = load_calibration_spec(MILLENNIUM_SPEC, REPO_ROOT)
            sage16 = load_calibration_spec(SAGE16_SUBSTEPS_SPEC, REPO_ROOT)
        cls.pairs = [
            (loader(mine, spec), loader(theirs, sage16))
            for loader, theirs, mine in MILLENNIUM_DEFINITIONS
        ]

    def test_only_the_names_and_discrepancies_differ_from_the_sage16_ones(self):
        """Every field of the loaded definitions, observed values and sigmas included, is equal
        once ``name`` and ``sigma_disc`` are set aside, and so is all that their identities hash;
        ``source``, ``spec`` and the identity follow from which files were read. Statistics are
        compared by ``repr``, exact for a float, since a column outside the mask that the table
        does not reach holds NaN."""

        def without_discrepancy(statistics):
            return [repr(dataclasses.replace(s, sigma_disc=0.0)) for s in statistics]

        def hashed(definition):
            document = copy.deepcopy(definition.identity_document)
            del document["definition"]["name"]
            for statistic in document["definition"]["statistics"]:
                del statistic["sigma_disc"]
            return document

        apart = {"source", "spec", "identity", "identity_document", "name", "statistics"}
        for mine, theirs in self.pairs:
            with self.subTest(definition=mine.name):
                self.assertEqual(mine.name, mine.source.stem)
                for field in dataclasses.fields(mine):
                    if field.name not in apart:
                        ours, others = getattr(mine, field.name), getattr(theirs, field.name)
                        self.assertEqual(ours, others, field.name)
                self.assertEqual(
                    without_discrepancy(mine.statistics), without_discrepancy(theirs.statistics)
                )
                self.assertEqual(hashed(mine), hashed(theirs))

    def test_each_discrepancy_is_the_root_of_the_terms_its_comment_lists(self):
        """The comment's ``sqrt(...)`` and its bullets hold the same terms, those of
        :data:`MILLENNIUM_TERMS`, each bullet naming its source and each term under the root
        squared, and their root sum of squares, to the six decimals written, is the value the
        comment states and the file declares."""
        seen = []
        for mine, _ in self.pairs:
            for statistic in mine.statistics:
                with self.subTest(statistic=statistic.name):
                    seen.append(statistic.name)
                    root, bullets, stated = discrepancy_comment(mine.source, statistic.name)
                    terms = MILLENNIUM_TERMS[statistic.name]
                    values = [value for value, _ in terms]
                    written = root.split(" + ")
                    for term in written:
                        self.assertRegex(term, r"\A[0-9.]+\^2\Z")
                    self.assertEqual([float(t.removesuffix("^2")) for t in written], values)
                    self.assertEqual([value for value, _ in bullets], values)
                    for (_, words), (_, source) in zip(bullets, terms, strict=True):
                        self.assertTrue(words.startswith(source), words)
                    self.assertEqual(round(math.hypot(*values), 6), statistic.sigma_disc)
                    self.assertEqual(stated, statistic.sigma_disc)
        self.assertEqual(sorted(seen), sorted(MILLENNIUM_TERMS))

    def test_the_terms_that_do_not_depend_on_the_model_are_the_sage16_files(self):
        """Every term of :data:`MILLENNIUM_TERMS` but the partial-box offset, read from the comment
        of the sage16 file. ``bhbm_z0`` is not read: its sage16 comment has no ``sqrt(...)``, and
        its one term is the offset, so it has none to compare."""
        for _, theirs in self.pairs:
            for statistic in theirs.statistics:
                shared = [t for t in MILLENNIUM_TERMS[statistic.name] if t[1] != BOX_OFFSET]
                if statistic.name == "bhbm_z0":
                    self.assertEqual(shared, [])
                    continue
                with self.subTest(statistic=statistic.name):
                    _, bullets, _ = discrepancy_comment(theirs.source, statistic.name)
                    others = [b for b in bullets if not b[1].startswith(BOX_OFFSET)]
                    self.assertEqual([value for value, _ in others], [v for v, _ in shared])
                    for (_, words), (_, source) in zip(others, shared, strict=True):
                        self.assertTrue(words.startswith(source), words)


class TestShamRanges(unittest.TestCase):
    """``models/sham/parameter_ranges.yaml``: the coefficients searched about the template."""

    @classmethod
    def setUpClass(cls):
        cls.records = {
            r.name: r for r in read_parameter_ranges(REPO_ROOT / "models/sham", SHAM_TEMPLATE)
        }

    def test_searched_ranges_are_centred_with_the_stated_widths(self):
        for name, (scale, half_width) in SHAM_SEARCHED.items():
            with self.subTest(name=name):
                record = self.records[name]
                self.assertTrue(record.searched)
                self.assertEqual(record.scale, scale)
                low, high = record.range
                if scale == "log":
                    self.assertGreater(low, 0.0)  # README domain: > 0
                    low, high, centre = (
                        math.log10(low),
                        math.log10(high),
                        math.log10(record.default),
                    )
                else:
                    centre = record.default
                self.assertAlmostEqual((low + high) / 2.0, centre, delta=1e-5)
                self.assertAlmostEqual((high - low) / 2.0, half_width, delta=1e-5)

    def test_the_others_are_held_with_a_reason(self):
        self.assertEqual(sorted(self.records), sorted([*SHAM_SEARCHED, *SHAM_HELD]))
        for name in SHAM_HELD:
            with self.subTest(name=name):
                record = self.records[name]
                self.assertFalse(record.searched)
                self.assertTrue(record.reason.strip())
        hubble = self.records["ShamTargetHubble"].range
        self.assertGreater(hubble[0], 0.0)  # README domain: > 0
        self.assertLess(hubble[1], 2.0)  # the range stays well inside what h can be

    def test_the_fixture_template_reads_too(self):
        """The ranges also hold the fixture template's values (ShamTargetRedshiftMax 0.2)."""
        fixture = REPO_ROOT / "models/sham/input/sham_micro-uchuu-ascii-horizontal.yaml"
        records = read_parameter_ranges(REPO_ROOT / "models/sham", fixture)
        self.assertEqual(len(records), len(SHAM_SEARCHED) + len(SHAM_HELD))
        defaults = {record.name: record.default for record in records}
        self.assertEqual(defaults["ShamTargetRedshiftMax"], 0.2)


class TestShamSpec(unittest.TestCase):
    """The shipped sham spec and fit load as they state."""

    @classmethod
    def setUpClass(cls):
        cls.spec = load_calibration_spec(SHAM_SPEC, REPO_ROOT)

    def test_sham_uses_the_full_horizontal_box_and_double_schechter_extension(self):
        spec = self.spec
        self.assertEqual((spec.model, spec.simulation), ("sham", "micro-uchuu-horizontal"))
        self.assertEqual((spec.box.first_file, spec.box.last_file), (0, 3))
        self.assertEqual(spec.box.n_files, spec.box.total_files)  # the whole box
        self.assertIsNone(spec.substeps)
        self.assertEqual(spec.held_fixed[0], HeldValue("SubSteps", 1, HELD_NO_SUBSTEPS))
        self.assertEqual([(s.name, s.value) for s in spec.switches], [SHAM_SWITCH])
        self.assertEqual(
            {*SHAM_SEARCHED, *SHAM_HELD, SHAM_SWITCH[0]}, set(template_parameters(SHAM_TEMPLATE))
        )
        self.assertEqual(
            spec.extensions, ("bench/mimic-bench/specs/extensions/double_schechter.py",)
        )
        self.assertEqual([p.name for p in spec.parameters.searched], list(SHAM_SEARCHED))
        self.assertEqual([p.name for p in spec.parameters.held], list(SHAM_HELD))
        design = spec.design
        self.assertEqual(
            [(s.name, s.size) for s in design.sets], [("design", 32), ("validation", 16)]
        )
        self.assertIsNone(spec.declared_store)
        for path in (SHAM_SPEC, SHAM_FIT):
            self.assertIn("NO RESULT IS QUOTED", path.read_text())

    def test_the_analytic_target_states_its_h_convention(self):
        """One stellar mass function at snapshot 49 against ``double_schechter`` with the
        template's coefficients, h_obs the template's ShamTargetHubble and h_sim the simulation's
        hubble_h; no parameter is one every target function receives."""
        (statistic,) = self.spec.statistics
        self.assertEqual((statistic.name, statistic.kind), ("smf_z0", "mass_function"))
        self.assertEqual(statistic.snapshots, (49,))
        self.assertEqual(statistic.target_kind, "analytic")
        self.assertEqual(statistic.target.function, "double_schechter")
        params = dict(statistic.target.params)
        template = template_parameters(SHAM_TEMPLATE)
        info = yaml.safe_load(
            (REPO_ROOT / "simulations/micro-uchuu-horizontal/simulation_info.yaml").read_text()
        )
        expected = {
            "log_mstar": template["ShamTargetLogMstar"],
            "phi1": template["ShamTargetPhi1"],
            "alpha1": template["ShamTargetAlpha1"],
            "phi2": template["ShamTargetPhi2"],
            "alpha2": template["ShamTargetAlpha2"],
            "h_obs": template["ShamTargetHubble"],
            "h_sim": info["simulation"]["cosmology"]["hubble_h"],
        }
        self.assertEqual(params, expected)
        self.assertFalse(set(params) & set(RESERVED_PARAMETERS))
        self.assertIs(
            self.spec.registry.target_function("double_schechter"), statistic.target.callable
        )

    def test_the_fit_uses_an_assumed_error_and_the_functions_values(self):
        fit = load_fit_definition(SHAM_FIT, self.spec)
        self.assertEqual(fit.name, "sham-fit")
        (statistic,) = fit.statistics
        self.assertEqual(statistic.error_model.provenance["assumed"], True)
        self.assertEqual(statistic.error_model.provenance["sigma"], 0.1)
        observed = fit.observed("smf_z0")
        self.assertEqual(len(observed), 14)
        centres = np.array([column.column.centre for column in observed])
        p = dict(self.spec.statistics[0].target.params)
        h = p["h_sim"] / p["h_obs"]
        r = 10.0 ** (centres - p["log_mstar"] + 2 * math.log10(h))
        expected = np.log10(
            math.log(10.0)
            * h**3
            * np.exp(-r)
            * (p["phi1"] * r ** (1 + p["alpha1"]) + p["phi2"] * r ** (1 + p["alpha2"]))
        )
        np.testing.assert_allclose([c.value for c in observed], expected, rtol=0, atol=1e-12)
        self.assertTrue(all(c.sigma == 0.1 for c in observed))


class TestDoubleSchechter(unittest.TestCase):
    """The target function: the README's conversion, hand-worked values, a wrong h_sim."""

    PUBLISHED = {
        "log_mstar": 10.66,
        "phi1": 3.96e-3,
        "alpha1": -0.35,
        "phi2": 0.79e-3,
        "alpha2": -1.47,
        "h_obs": 0.7,
    }

    # log10 phi per dex at log10 M = 9, 10 and 11 h-free Msun, h_sim = 0.6774, worked by hand
    # with 40-digit decimal arithmetic from the per-mass form ln(10) M Phi(M), Phi(M) =
    # exp(-M/Ms) [phi1 (M/Ms)^alpha1 + phi2 (M/Ms)^alpha2] / Ms, after the README's conversion.
    HAND_WORKED = {9.0: -1.9711075587329, 10.0: -2.2813427270003, 11.0: -2.7329836638981}

    @classmethod
    def setUpClass(cls):
        cls.module = load_extension_module()

    def test_the_readme_conversion_for_micro_uchuu(self):
        p = self.PUBLISHED
        log_ms, phi1, phi2 = self.module.at_simulation_h(
            p["log_mstar"], p["phi1"], p["phi2"], p["h_obs"], 0.6774
        )
        self.assertAlmostEqual(log_ms, 10.68851, delta=5e-6)
        self.assertAlmostEqual(phi1 / 3.58870e-3, 1.0, delta=2e-6)
        self.assertAlmostEqual(phi2 / 7.15927e-4, 1.0, delta=2e-6)

    def test_hand_worked_values_at_three_masses(self):
        centres = np.array(list(self.HAND_WORKED))
        values = self.module.double_schechter(
            centres, (49,), (0.0,), **self.PUBLISHED, h_sim=0.6774
        )
        np.testing.assert_allclose(values, list(self.HAND_WORKED.values()), rtol=0, atol=1e-10)

    def test_a_wrong_h_sim_gives_a_different_value(self):
        """Known-bad: h_sim = 0.7 (the conversion skipped) or 0.73 moves every value."""
        centres = np.array(list(self.HAND_WORKED))
        right = self.module.double_schechter(centres, (49,), (0.0,), **self.PUBLISHED, h_sim=0.6774)
        for wrong in (0.7, 0.73):
            with self.subTest(h_sim=wrong):
                values = self.module.double_schechter(
                    centres, (49,), (0.0,), **self.PUBLISHED, h_sim=wrong
                )
                self.assertTrue(np.all(np.abs(values - right) > 1e-3))

    def test_the_contracts_signature_and_its_refusals(self):
        signature = inspect.signature(self.module.double_schechter)
        self.assertEqual(list(signature.parameters)[:3], ["centres", "snapshots", "redshifts"])
        keywords = [
            name
            for name, parameter in signature.parameters.items()
            if parameter.kind is inspect.Parameter.KEYWORD_ONLY
        ]
        self.assertEqual(keywords, [*self.PUBLISHED, "h_sim"])
        with self.assertRaisesRegex(ValueError, "binned statistics only"):
            self.module.double_schechter(None, (49,), (0.0,), **self.PUBLISHED, h_sim=0.6774)
        with self.assertRaisesRegex(ValueError, "h_sim must be positive"):
            self.module.double_schechter(
                np.array([10.0]), (49,), (0.0,), **self.PUBLISHED, h_sim=0.0
            )


class TestHorizontalBoxIsWhole(unittest.TestCase):
    """A ``horizontal_hdf5`` run reads every snapshot file whatever the file range, so its box
    must be the simulation's whole file range: at load and through ``with_box``."""

    def test_a_partial_box_on_the_sham_spec_is_refused_at_load(self):
        """Known-bad: files 0-2 of micro-Uchuu's 0-3."""
        raw = yaml.safe_load(SHAM_SPEC.read_text())
        raw["box"] = {"first_file": 0, "last_file": 2}
        path = tmp_path(self) / "spec.yaml"
        path.write_text(yaml.safe_dump(raw, sort_keys=False))
        with self.assertRaises(CalibrationSpecError) as caught:
            load_calibration_spec(path, REPO_ROOT)
        message = str(caught.exception)
        self.assertIn("box: files 0-2 are not the simulation's whole file range 0-3", message)
        self.assertIn("'horizontal_hdf5'", message)

    def test_with_box_refuses_a_partial_box_and_accepts_the_whole(self):
        """Known-bad and known-good through ``with_box``, which ``confirm --box`` uses."""
        spec = load_calibration_spec(SHAM_SPEC, REPO_ROOT)
        for first, last in ((0, 2), (1, 3), (2, 2)):
            with self.subTest(box=(first, last)):
                with self.assertRaisesRegex(CalibrationSpecError, "overriding the box: box: files"):
                    with_box(spec, first, last)
        self.assertEqual(with_box(spec, 0, 3).box, spec.box)

    def test_a_partial_box_on_a_per_file_tree_type_is_accepted(self):
        """Known-good contrast: sage16 on Millennium (lhalo_binary), one file of 512."""
        spec = load_calibration_spec(SAGE16_SPEC, REPO_ROOT)
        box = with_box(spec, 0, 0).box
        self.assertEqual((box.n_files, box.total_files), (1, 512))

    def test_the_templates_tree_type_is_merged_over_the_simulations(self):
        """A template whose ``input`` block names the horizontal type (in any case) over an
        lhalo_binary simulation makes a partial box refused; without it, accepted."""
        base = tmp_path(self)
        root = fake_mimic_root(base, "#!/bin/sh\nexit 1\n")
        spec_path = Path(__file__).resolve().parent / "specs" / "mini-store-test.yaml"
        spec = load_calibration_spec(spec_path, root)
        self.assertEqual(with_box(spec, 0, 3).box.n_files, 4)
        template = yaml.safe_load(spec.template.read_text())
        template["input"] = {**(template.get("input") or {}), "tree_type": "HORIZONTAL_HDF5"}
        spec.template.write_text(yaml.safe_dump(template, sort_keys=False))
        with self.assertRaisesRegex(CalibrationSpecError, "'HORIZONTAL_HDF5' reads every"):
            with_box(spec, 0, 3)
        self.assertEqual(with_box(spec, 0, 7).box.n_files, 8)


class TestSage26RunEndToEnd(unittest.TestCase):
    """``run`` on the sage26 spec, against the fake Mimic, stores a verified reduction per row."""

    def test_run_reduces_every_statistic_of_every_row(self):
        base = tmp_path(self)
        raw = yaml.safe_load(SAGE26_SPEC.read_text())
        raw["store"] = str(base / "store")
        raw["design"]["sets"] = [{"name": "design", "size": 4}]  # a smaller set, for speed
        path = base / "sage26.yaml"
        path.write_text(yaml.safe_dump(raw, sort_keys=False))
        root = fake_mimic_root(base, fake_calibration_mimic_script(), calibration_spec=path)
        arguments = ["run", "--spec", str(path), "--set", "design", "--workers", "2"]
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(cli, "REPO_ROOT", root):
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                status = cli.main(arguments)
        self.assertEqual(status, 0, out.getvalue() + err.getvalue())
        runs = sorted((base / "store" / "runs").iterdir())
        self.assertEqual(len(runs), 4)
        names = ["smf_z0", "smf_z0_driver", "bhbm_z0", "sfrd", "smf_z1p25", "smf_z2p25"]
        template = template_parameters(SAGE26_TEMPLATE)
        for run in runs:
            record = json.loads((run / "record.json").read_text())
            self.assertEqual(record["status"], "verified")
            (reduction,) = sorted((run / "reductions").glob("*.json"))
            self.assertEqual(sorted(json.loads(reduction.read_text())["statistics"]), sorted(names))
            document = yaml.load((run / "run.yaml").read_text(), Loader=yaml.BaseLoader)
            self.assertEqual(document["model"]["name"], "sage26")
            self.assertEqual(document["SubSteps"], "10")
            parameters = document["modules"]["parameters"]
            for name in (*SAGE26_SWITCHES, *SAGE26_HELD):
                self.assertEqual(float(parameters[name]), float(template[name]), name)


if __name__ == "__main__":
    unittest.main()
