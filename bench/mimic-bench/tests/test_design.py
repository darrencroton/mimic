"""The proposed design set: given unit points mapped exactly as a scrambled Sobol point is."""

import decimal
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
from mimic_bench import design as design_module  # noqa: E402
from mimic_bench.calibration_spec import load_calibration_spec  # noqa: E402
from mimic_bench.cli import REFUSED_INPUT_ERRORS  # noqa: E402
from mimic_bench.design import (  # noqa: E402
    SobolDesignError,
    parse_sobol_design,
    proposed_cells,
    proposed_design,
    same_design,
    sobol_design,
    sobol_design_text,
    substeps_drawn_unit,
    with_keep,
)

MINI_SPEC = Path(__file__).resolve().parent / "specs" / "mini-store-test.yaml"
"""The test calibration spec: 12 searched parameters, SubSteps a log range [10, 20], the inert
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

        By hand: a log parameter's midpoint is sqrt(low high), a linear one's (low + high) / 2; at 0
        each is its low. SfrEfficiency [0.001, 0.25] log: sqrt(0.001 x 0.25) = sqrt(0.00025) =
        0.015811388300841896, low 0.001. ThresholdMajorMerger [0.1, 0.5] linear: 0.3, low 0.1.
        RecycleFraction is held, so it has no column. SubSteps [10, 20] log, drawn over [9.5, 20.5]
        (mapping 2, the default): A's drawn value is sqrt(9.5 x 20.5) = 13.955..., rounded half up
        to 14, so u_SubSteps = log10(14 / 10) / log10(2) = 0.4854268271702417; B's is the end
        20.5 less the 40-digit decimal arithmetic's rounding error, 20.4999..., which rounds half
        up to 20, u_SubSteps 1. The inert unit coordinates are numpy's PCG64 draws seeded 7, and
        InertControl [0.1, 10] log is 10**(-1 + 2 u)."""
        spec = self.load()
        dimension = len(spec.parameters.searched) + 1
        design = proposed_design(
            spec, "prop", [[0.5] * dimension, [0.0] * (dimension - 1) + [1.0]], 7
        )
        searched = [p.name for p in spec.parameters.searched]
        expected = ["row_id"] + [c for name in searched for c in (f"u_{name}", name)]
        expected += [
            "u_SubSteps_drawn",
            "u_SubSteps",
            "SubSteps",
            "u_InertControl",
            "InertControl",
            "keep",
        ]
        self.assertEqual(list(design.columns), expected)
        self.assertEqual([row.row_id for row in design.rows], ["prop-0000", "prop-0001"])
        self.assertEqual({row.keep for row in design.rows}, {0})
        a, b = design.rows
        self.assertAlmostEqual(a.value("SfrEfficiency"), 0.015811388300841896, delta=1e-15)
        self.assertAlmostEqual(b.value("SfrEfficiency"), 0.001, delta=1e-15)
        self.assertAlmostEqual(a.value("ThresholdMajorMerger"), 0.3, delta=1e-15)
        self.assertEqual(b.value("ThresholdMajorMerger"), 0.1)
        self.assertNotIn("RecycleFraction", design.columns)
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
        """A caller that needs SubSteps v passes :func:`substeps_drawn_unit` of v as the drawn
        coordinate: for every integer of [10, 20] (the spec's range) and of [10, 1000], under each
        mapping, the row runs v. ``u_SubSteps`` is v's unit coordinate over [low, high] under both
        (under mapping 1 it is also the drawn coordinate, bit for bit). Known-bad control: mapping
        1's coordinates mapped under mapping 2 miss for at least 800 integers of [10, 1000]."""
        wide = self.load(substeps={"range": [10, 1000], "scale": "log"})
        for spec, (low, high) in ((self.load(), (10, 20)), (wide, (10, 1000))):
            searched = [0.25] * len(spec.parameters.searched)
            for mapping in (1, 2):
                for value in range(low, high + 1):
                    unit = substeps_drawn_unit(low, high, value, mapping)
                    cells = dict(proposed_cells(spec, [*searched, unit], 0.5, mapping))
                    self.assertEqual(cells["SubSteps"], value, (high, mapping))
                    expected = math.log10(value / low) / math.log10(high / low)
                    self.assertAlmostEqual(cells["u_SubSteps"], expected, delta=1e-15)
                    if mapping == 1:
                        self.assertEqual(cells["u_SubSteps"], unit)
        searched = [0.25] * len(wide.parameters.searched)
        missed = 0
        for value in range(10, 1001):
            point = [*searched, substeps_drawn_unit(10, 1000, value, 1)]
            missed += dict(proposed_cells(wide, point, 0.5, 2))["SubSteps"] != value
        self.assertGreaterEqual(missed, 800)

    def test_known_good_mapping_2_log_values_are_the_decimal_ones(self):
        """Mapping 2's log scale is decimal arithmetic: unit 0.5 on [0.001, 1] gives 10**-1.5, and
        0.25 and 0.75 on [0.1, 10] give 10**-0.5 and 10**0.5, each the float nearest the decimal
        value, as recorded. Mapping 1 and the linear scale are :func:`_from_unit`'s."""
        value = design_module._value_of
        self.assertEqual(repr(value(0.5, (0.001, 1.0), "log", 2)), "0.03162277660168379")
        self.assertEqual(repr(value(0.25, (0.1, 10.0), "log", 2)), "0.31622776601683794")
        self.assertEqual(repr(value(0.75, (0.1, 10.0), "log", 2)), "3.1622776601683795")
        for unit in (0.0, 0.3, 0.875, 1.0):
            for bounds, scale in (((0.2, 0.6), "linear"), ((0.001, 1.0), "log")):
                self.assertEqual(
                    value(unit, bounds, scale, 1), design_module._from_unit(unit, bounds, scale)
                )
            self.assertEqual(
                value(unit, (0.2, 0.6), "linear", 2),
                design_module._from_unit(unit, (0.2, 0.6), "linear"),
            )

    def test_substeps_cells_under_mapping_2_are_full_at_the_ends(self):
        """On [10, 20] mapping 2 moves from n - 1 to n at u = log10((n - 0.5) / 9.5) /
        log10(20.5 / 9.5), computed here in decimal: just below each of the 10|11 (0.130), 14|15
        and 19|20 (0.935) boundaries the row runs n - 1, just above it n; u = 0 runs 10 and u = 1
        runs 20. Known-bad control: mapping 1's 10|11 boundary is at 0.070, half a cell, where
        mapping 2 still runs 10."""
        spec = self.load()
        searched = [0.25] * len(spec.parameters.searched)

        def substeps(unit, mapping=2):
            return dict(proposed_cells(spec, [*searched, unit], 0.5, mapping))["SubSteps"]

        low, half = decimal.Decimal("9.5"), decimal.Decimal("0.5")
        with decimal.localcontext(prec=40):
            span = (decimal.Decimal("20.5") / low).log10()
            boundary = {n: float(((n - half) / low).log10() / span) for n in (11, 15, 20)}
        self.assertAlmostEqual(boundary[11], 0.130, delta=5e-4)
        self.assertAlmostEqual(boundary[20], 0.935, delta=5e-4)
        for n, unit in boundary.items():
            with self.subTest(boundary=n):
                self.assertEqual(substeps(unit - 1e-9), n - 1)
                self.assertEqual(substeps(unit + 1e-9), n)
        self.assertEqual((substeps(0.0), substeps(1.0)), (10, 20))
        half = math.log10(10.5 / 10) / math.log10(2)
        self.assertAlmostEqual(half, 0.070, delta=5e-4)
        self.assertEqual((substeps(half - 1e-9, 1), substeps(half + 1e-9, 1)), (10, 11))
        self.assertEqual(substeps(half + 1e-9), 10)

    def test_a_design_records_its_mapping(self):
        """The spec set built under mapping 1 and under mapping 2 differ in at least one cell, and
        each equals its own rebuild; the mapping survives :func:`with_keep` and is the one
        :func:`parse_sobol_design` is given (1 by default); mapping 3 is refused, naming
        ``mapping``, by every builder and the reader."""
        spec = self.load(design={"seed": 3, "sets": [{"name": "test", "size": 8}]})
        one, two = sobol_design(spec, "test", 1), sobol_design(spec, "test", 2)
        self.assertEqual((one.mapping, two.mapping), (1, 2))
        self.assertFalse(same_design(one, two))
        self.assertTrue(same_design(one, sobol_design(spec, "test", 1)))
        self.assertTrue(same_design(two, sobol_design(spec, "test")))
        self.assertEqual(with_keep(two, 3).mapping, 2)
        path = tmp_path(self) / "test.csv"
        path.write_text(sobol_design_text(two))
        self.assertEqual(parse_sobol_design(path).mapping, 1)
        self.assertEqual(parse_sobol_design(path, mapping=2), two)
        self.assertEqual(proposed_design(spec, "prop", design_units(spec, one), 0, 1).mapping, 1)
        units = design_units(spec, one)
        for value in (3, 2.0, True):
            refusals = [
                (sobol_design, (spec, "test", value)),
                (proposed_design, (spec, "prop", units, 0, value)),
                (proposed_cells, (spec, units[0], 0.5, value)),
                (parse_sobol_design, (path, value)),
                (substeps_drawn_unit, (10, 20, 12, value)),
            ]
            for refusal, arguments in refusals:
                with self.subTest(refusal=refusal.__name__, mapping=value):
                    with self.assertRaisesRegex(SobolDesignError, f"mapping {value!r} "):
                        refusal(*arguments)

    def test_mapping_2_ignores_the_callers_decimal_context(self):
        """Under a caller's context of 5 digits, rounding down, ``Emax`` 0 and ``Inexact`` trapped
        (which raises on, or overflows, the bare decimal arithmetic), mapping 2 gives the same log
        values, SubSteps cells and drawn coordinates as under the default context."""
        spec = self.load()
        searched = [0.25] * len(spec.parameters.searched)

        def values():
            return (
                design_module._value_of(0.5, (0.001, 1.0), "log", 2),
                proposed_cells(spec, [*searched, 0.875], 0.5, 2),
                [substeps_drawn_unit(10, 1000, n, 2) for n in (10, 11, 500, 1000)],
            )

        expected = values()
        hostile = decimal.Context(
            prec=5, rounding=decimal.ROUND_DOWN, Emax=0, traps=[decimal.Inexact]
        )
        with decimal.localcontext(hostile):
            with self.assertRaises(decimal.Inexact):  # the bare arithmetic is not safe here
                decimal.Decimal(10) ** decimal.Decimal("0.5")
            self.assertEqual(values(), expected)
        self.assertEqual(repr(expected[0]), "0.03162277660168379")

    def test_a_fixed_substeps_is_a_constant_column_and_takes_no_coordinate(self):
        spec = self.load(substeps={"fixed": 12})
        design = proposed_design(spec, "prop", [[0.5] * len(spec.parameters.searched)], 0)
        searched = [p.name for p in spec.parameters.searched]
        expected = ["row_id"] + [c for name in searched for c in (f"u_{name}", name)]
        expected += ["SubSteps", "u_InertControl", "InertControl", "keep"]
        self.assertEqual(list(design.columns), expected)
        self.assertEqual(design.rows[0].value("SubSteps"), 12)
        with self.assertRaisesRegex(SobolDesignError, "point 0 has 13"):
            proposed_design(spec, "prop", [[0.5] * (len(spec.parameters.searched) + 1)], 0)

    def test_known_bad_refused_inputs(self):
        """A spec set's name or one differing from it only in case, no points, a wrong dimension,
        a point outside the unit cube (or not finite) and a negative or non-integer seed are each
        refused, a refused input (exit 1); :func:`proposed_cells` refuses a point of the wrong
        dimension rather than truncate it."""
        spec = self.load()
        good = [0.5] * (len(spec.parameters.searched) + 1)
        cases = [
            (("test", [good], 0), ": 'test'"),
            (("TEST", [good], 0), "'TEST'"),
            (("prop", [], 0), "proposed set 'prop'"),
            (("prop", [good[:-1]], 0), "point 0 has 12"),
            (("prop", [good, [*good, 0.5]], 0), "point 1 has 14"),
            (("prop", [[*good[:-1], 1.5]], 0), "coordinate 1.5"),
            (("prop", [[-0.1, *good[1:]]], 0), "coordinate -0.1"),
            (("prop", [[math.nan, *good[1:]]], 0), "coordinate nan"),
            (("prop", [good], -1), "seed -1"),
            (("prop", [good], 1.5), "seed 1.5"),
            (("prop", [good], True), "seed True"),
        ]
        for arguments, message in cases:
            with self.subTest(arguments=arguments[0], message=message):
                with self.assertRaisesRegex(SobolDesignError, message):
                    proposed_design(spec, *arguments)
        for units in (good[:-1], [*good, 0.5]):
            with self.subTest(units=len(units)):
                with self.assertRaisesRegex(SobolDesignError, f"has {len(units)} unit"):
                    proposed_cells(spec, units, 0.5)
        self.assertTrue(issubclass(SobolDesignError, REFUSED_INPUT_ERRORS))


if __name__ == "__main__":
    unittest.main()
