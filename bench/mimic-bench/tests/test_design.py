"""The proposed design set: given unit points mapped exactly as a scrambled Sobol point is."""

import math
import os
import sys
import unittest
from pathlib import Path

import numpy as np
import yaml

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from common import (  # noqa: E402
    class_tmp_path,
    design_units,
    fake_calibration_mimic_script,
    fake_mimic_root,
    tmp_path,
)
from mimic_bench.calibration_spec import load_calibration_spec  # noqa: E402
from mimic_bench.cli import REFUSED_INPUT_ERRORS  # noqa: E402
from mimic_bench.design import (  # noqa: E402
    SobolDesignError,
    proposed_cells,
    proposed_design,
    sobol_columns,
    sobol_design,
    sobol_design_text,
)

MINI_SPEC = Path(__file__).resolve().parent / "specs" / "mini-store-test.yaml"
"""The test calibration spec: 13 searched parameters, SubSteps a log range [10, 20], the inert
control ``InertControl`` log in [0.1, 10], one design set ``test`` of 2 rows."""


class TestProposedDesign(unittest.TestCase):
    """A proposed design set: given unit points mapped exactly as a Sobol point is."""

    @classmethod
    def setUpClass(cls):
        cls.base = class_tmp_path(cls)
        cls.root = fake_mimic_root(
            cls.base, fake_calibration_mimic_script(), calibration_spec=MINI_SPEC
        )

    def load(self, **changes):
        raw = yaml.safe_load(MINI_SPEC.read_text())
        raw.update(changes)
        path = tmp_path(self) / "spec.yaml"
        path.write_text(yaml.safe_dump(raw, sort_keys=False))
        return load_calibration_spec(path, self.root)

    def test_known_good_two_points_worked_by_hand(self):
        """Point A is every searched coordinate and the drawn SubSteps at 0.5; point B every
        searched coordinate at 0 and the drawn SubSteps at 1.

        By hand: a log parameter's midpoint is sqrt(low high), a linear one's (low + high) / 2;
        at 0 each is its low. SfrEfficiency [0.01, 0.25] log: sqrt(0.0025) = 0.05, low 0.01.
        RecycleFraction [0.2, 0.6] linear: 0.4, low 0.2. SubSteps [10, 20] log: A's drawn value
        is sqrt(200) = 14.142..., rounded half up to 14, so u_SubSteps = log10(14 / 10) /
        log10(2) = 0.4854268271702417; B's is 20 exactly, u_SubSteps 1. The inert unit
        coordinates are numpy's PCG64 draws seeded 7, and InertControl [0.1, 10] log is
        10**(-1 + 2 u)."""
        spec = self.load()
        dimension = len(spec.parameters.searched) + 1
        design = proposed_design(
            spec, "prop", [[0.5] * dimension, [0.0] * (dimension - 1) + [1.0]], 7
        )
        self.assertEqual(list(design.columns), sobol_columns(spec))
        self.assertEqual([row.row_id for row in design.rows], ["prop-0000", "prop-0001"])
        self.assertEqual({row.keep for row in design.rows}, {0})
        a, b = design.rows
        self.assertAlmostEqual(a.value("SfrEfficiency"), 0.05, delta=1e-15)
        self.assertAlmostEqual(b.value("SfrEfficiency"), 0.01, delta=1e-15)
        self.assertAlmostEqual(a.value("RecycleFraction"), 0.4, delta=1e-15)
        self.assertEqual(b.value("RecycleFraction"), 0.2)
        for parameter in spec.parameters.searched:
            low, high = parameter.range
            middle = math.sqrt(low * high) if parameter.scale == "log" else (low + high) / 2
            self.assertAlmostEqual(a.value(parameter.name), middle, delta=abs(middle) * 1e-14)
            self.assertAlmostEqual(b.value(parameter.name), low, delta=abs(low) * 1e-14)
            self.assertEqual(
                (a.value(f"u_{parameter.name}"), b.value(f"u_{parameter.name}")), (0.5, 0.0)
            )
        self.assertEqual((a.value("u_SubSteps_drawn"), a.value("SubSteps")), (0.5, 14))
        self.assertAlmostEqual(a.value("u_SubSteps"), 0.4854268271702417, delta=1e-15)
        self.assertEqual((b.value("u_SubSteps_drawn"), b.value("SubSteps")), (1.0, 20))
        self.assertEqual(b.value("u_SubSteps"), 1.0)
        inert = np.random.default_rng(7).random(2)
        for row, unit in zip(design.rows, inert, strict=True):
            self.assertEqual(row.value("u_InertControl"), float(unit))
            value = 10 ** (-1 + 2 * float(unit))
            self.assertAlmostEqual(row.value("InertControl"), value, delta=value * 1e-14)
        self.assertEqual(
            design,
            proposed_design(spec, "prop", [[0.5] * dimension, [0.0] * (dimension - 1) + [1.0]], 7),
        )

    def test_known_good_sobol_points_map_bit_for_bit_as_the_sobol_design(self):
        """The spec set's own unit points, proposed, give its rows exactly (each cell's CSV text
        equal, so bit for bit) in every column but the inert pair, which is drawn here."""
        spec = self.load(design={"seed": 3, "sets": [{"name": "test", "size": 8}]})
        sobol = sobol_design(spec, "test")
        proposed = proposed_design(spec, "prop", design_units(spec, sobol), 1)
        sobol_lines = sobol_design_text(sobol).splitlines()[1:]
        proposed_lines = sobol_design_text(proposed).splitlines()[1:]
        for left, right in zip(sobol_lines, proposed_lines, strict=True):
            # Drop the row id and the last three cells (u_InertControl, InertControl, keep).
            self.assertEqual(left.split(",")[1:-3], right.split(",")[1:-3])
        for left, right in zip(sobol.rows, proposed.rows, strict=True):
            self.assertEqual(left.cells[:-2], right.cells[:-2])

    def test_every_integer_substeps_maps_back_to_itself(self):
        """A caller that needs SubSteps v passes v's u_SubSteps as the drawn coordinate: for every
        integer in [10, 20] the row runs v, with u_SubSteps that same coordinate, bit for bit."""
        spec = self.load()
        searched = [0.25] * len(spec.parameters.searched)
        for value in range(10, 21):
            unit = (math.log10(value) - math.log10(10)) / (math.log10(20) - math.log10(10))
            with self.subTest(substeps=value):
                row = proposed_design(spec, "prop", [[*searched, unit]], 0).rows[0]
                self.assertEqual(row.value("SubSteps"), value)
                self.assertEqual(row.value("u_SubSteps"), unit)
                again = proposed_design(spec, "prop", [[*searched, row.value("u_SubSteps")]], 0)
                self.assertEqual(again.rows[0].value("SubSteps"), value)

    def test_a_fixed_substeps_is_a_constant_column_and_takes_no_coordinate(self):
        spec = self.load(substeps={"fixed": 12})
        design = proposed_design(spec, "prop", [[0.5] * len(spec.parameters.searched)], 0)
        self.assertEqual(list(design.columns), sobol_columns(spec))
        self.assertEqual(design.rows[0].value("SubSteps"), 12)
        with self.assertRaisesRegex(SobolDesignError, "point 0 has 14 coordinate"):
            proposed_design(spec, "prop", [[0.5] * (len(spec.parameters.searched) + 1)], 0)

    def test_known_bad_refused_inputs(self):
        """A spec set's name or one differing from it only in case, no points, a wrong dimension,
        a point outside the unit cube (or not finite) and a negative or non-integer seed are each
        refused, a refused input (exit 1); :func:`proposed_cells` refuses a point of the wrong
        dimension rather than truncate it."""
        spec = self.load()
        good = [0.5] * (len(spec.parameters.searched) + 1)
        cases = [
            (("test", [good], 0), "one of the spec's design sets"),
            (("TEST", [good], 0), "differs only in case from the spec's design set 'test'"),
            (("prop", [], 0), "no points given"),
            (("prop", [good[:-1]], 0), "has 13 coordinate"),
            (("prop", [good, [*good, 0.5]], 0), "point 1 has 15 coordinate"),
            (("prop", [[*good[:-1], 1.5]], 0), "outside the unit cube"),
            (("prop", [[-0.1, *good[1:]]], 0), "outside the unit cube"),
            (("prop", [[math.nan, *good[1:]]], 0), "outside the unit cube"),
            (("prop", [good], -1), "not a non-negative integer"),
            (("prop", [good], 1.5), "not a non-negative integer"),
            (("prop", [good], True), "not a non-negative integer"),
        ]
        for arguments, message in cases:
            with self.subTest(arguments=arguments[0], message=message):
                with self.assertRaisesRegex(SobolDesignError, message):
                    proposed_design(spec, *arguments)
        for units in (good[:-1], [*good, 0.5]):
            with self.subTest(units=len(units)):
                with self.assertRaisesRegex(SobolDesignError, f"has {len(units)} unit coordinate"):
                    proposed_cells(spec, units, 0.5)
        self.assertTrue(issubclass(SobolDesignError, REFUSED_INPUT_ERRORS))


if __name__ == "__main__":
    unittest.main()
