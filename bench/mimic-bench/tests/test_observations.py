"""The observations reader, its conversions and the binned-median reducer, with their controls."""

import ast
import copy
import math
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT / "observations"))

from mimic_observations import (  # noqa: E402
    binned_median,
    convert_density,
    convert_log_density,
    convert_log_mass,
    read_table,
)

MOVED_FIGURES = {
    "sage16_smf": "models/sage16/plots/figures/stellar_mass_function.py",
    "sage26_smf": "models/sage26/plots/figures/stellar_mass_function.py",
    "sham_smf": "models/sham/plots/figures/stellar_mass_function.py",
    "sage16_smd": "models/sage16/plots/figures/stellar_mass_density_evolution.py",
    "sage26_smd": "models/sage26/plots/figures/stellar_mass_density_evolution.py",
}
"""The figures that read their table through ``read_table``, by short name."""


def figure_source(relative_path):
    """Return the text of a figure module in the worktree."""
    return (REPO_ROOT / relative_path).read_text()


def _is_numeric_constant(node):
    """True for an int or float literal, signed or unsigned (a bool is not numeric)."""
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub | ast.UAdd):
        node = node.operand
    return (
        isinstance(node, ast.Constant)
        and isinstance(node.value, int | float)
        and not isinstance(node.value, bool)
    )


def nested_numeric_tables(source):
    """Return the line numbers of nested numeric literal tables in Python source.

    A table is a list or tuple literal of three or more elements that are all list or tuple
    literals of numeric constants (each row holding at least one element).
    """

    def is_row(node):
        return (
            isinstance(node, ast.List | ast.Tuple)
            and len(node.elts) > 0
            and all(_is_numeric_constant(element) for element in node.elts)
        )

    return [
        node.lineno
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.List | ast.Tuple)
        and len(node.elts) >= 3
        and all(is_row(element) for element in node.elts)
    ]


GOOD_CSV = """# a test table
# second comment line

name, mass ,phi
a, 9.0 ,1.5
b,10.0,

c,11.0,0.25
"""

GOOD_META = {
    "quantity": "test quantity",
    "paper": "Nobody 2000",
    "source": "a test",
    "redshift": "0.0",
    "columns": [
        {"name": "name", "kind": "label", "units": "none", "h_power": 0, "log": False},
        {"name": "mass", "kind": "number", "units": "Msun", "h_power": -2, "log": True},
        {"name": "phi", "kind": "number", "units": "not stated", "h_power": 3, "log": False},
    ],
    "table_h": 0.7,
    "imf": "not stated",
    "errors": "not stated",
    "checked": "not checked: a test table",
}


def write_table(directory, csv_text=GOOD_CSV, meta=GOOD_META, stem="t"):
    """Write ``<stem>.csv`` and ``<stem>.yaml`` into ``directory``; ``meta`` may be raw text."""
    Path(directory, f"{stem}.csv").write_text(csv_text, encoding="utf-8")
    text = meta if isinstance(meta, str) else yaml.safe_dump(meta, sort_keys=False)
    Path(directory, f"{stem}.yaml").write_text(text, encoding="utf-8")


def edited(mutate):
    """Return a deep copy of the good sidecar after ``mutate`` has edited it in place."""
    meta = copy.deepcopy(GOOD_META)
    mutate(meta)
    return meta


class TestReadTable(unittest.TestCase):
    """``read_table``: a known-good table and one known-bad edit for each refusal."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = self._tmp.name

    def assert_refused(self, filename, csv_text=GOOD_CSV, meta=GOOD_META):
        """Write the table, and require a ``ValueError`` that names ``filename``."""
        write_table(self.dir, csv_text, meta)
        with self.assertRaises(ValueError) as ctx:
            read_table("t", self.dir)
        self.assertIn(filename, str(ctx.exception))

    def test_known_good_table_value_by_value(self):
        """Labels come back as text, numbers as float64, the empty cell as NaN, with no conversion."""
        write_table(self.dir)
        columns, meta = read_table("t", self.dir)
        self.assertEqual(list(columns), ["name", "mass", "phi"])
        self.assertEqual(columns["name"].tolist(), ["a", "b", "c"])
        self.assertEqual(columns["name"].dtype.kind, "U")
        self.assertEqual(columns["mass"].dtype, np.float64)
        self.assertEqual(columns["phi"].dtype, np.float64)
        self.assertEqual(columns["mass"].tolist(), [9.0, 10.0, 11.0])
        self.assertEqual(columns["phi"][0], 1.5)
        self.assertTrue(math.isnan(columns["phi"][1]))
        self.assertEqual(columns["phi"][2], 0.25)
        self.assertEqual(meta, GOOD_META)

    def test_default_directory_is_the_module_directory(self):
        """Without ``directory`` the reader looks beside the module, where no ``t`` table exists."""
        with self.assertRaises(FileNotFoundError) as ctx:
            read_table("no_such_table_for_the_default_directory_control")
        self.assertIn(str(REPO_ROOT / "observations"), str(ctx.exception))

    def test_missing_sidecar_key(self):
        self.assert_refused("t.yaml", meta=edited(lambda m: m.pop("imf")))

    def test_key_outside_the_schema(self):
        self.assert_refused("t.yaml", meta=edited(lambda m: m.update(extra="x")))

    def test_keys_out_of_order(self):
        def swap(m):
            m["imf"] = m.pop("quantity")

        self.assert_refused("t.yaml", meta=edited(swap))

    def test_column_entry_missing_a_key(self):
        self.assert_refused("t.yaml", meta=edited(lambda m: m["columns"][1].pop("log")))

    def test_column_entry_keys_out_of_order(self):
        def reorder(m):
            m["columns"][1] = {
                "kind": "number",
                "name": "mass",
                "units": "Msun",
                "h_power": -2,
                "log": True,
            }

        self.assert_refused("t.yaml", meta=edited(reorder))

    def test_column_entry_extra_key(self):
        self.assert_refused("t.yaml", meta=edited(lambda m: m["columns"][1].update(extra=1)))

    def test_h_power_is_a_boolean(self):
        self.assert_refused("t.yaml", meta=edited(lambda m: m["columns"][1].update(h_power=True)))

    def test_h_power_is_other_text(self):
        self.assert_refused("t.yaml", meta=edited(lambda m: m["columns"][1].update(h_power="-2")))

    def test_h_power_not_stated_is_accepted(self):
        write_table(self.dir, meta=edited(lambda m: m["columns"][1].update(h_power="not stated")))
        read_table("t", self.dir)

    def test_log_is_other_text(self):
        self.assert_refused("t.yaml", meta=edited(lambda m: m["columns"][1].update(log="maybe")))

    def test_log_is_a_number(self):
        self.assert_refused("t.yaml", meta=edited(lambda m: m["columns"][1].update(log=1)))

    def test_label_units_not_none(self):
        self.assert_refused("t.yaml", meta=edited(lambda m: m["columns"][0].update(units="Msun")))

    def test_label_h_power_not_zero(self):
        self.assert_refused("t.yaml", meta=edited(lambda m: m["columns"][0].update(h_power=1)))

    def test_label_h_power_not_stated(self):
        self.assert_refused(
            "t.yaml", meta=edited(lambda m: m["columns"][0].update(h_power="not stated"))
        )

    def test_label_log_true(self):
        self.assert_refused("t.yaml", meta=edited(lambda m: m["columns"][0].update(log=True)))

    def test_table_h_zero(self):
        self.assert_refused("t.yaml", meta=edited(lambda m: m.update(table_h=0)))

    def test_table_h_negative(self):
        self.assert_refused("t.yaml", meta=edited(lambda m: m.update(table_h=-0.7)))

    def test_table_h_boolean(self):
        self.assert_refused("t.yaml", meta=edited(lambda m: m.update(table_h=True)))

    def test_table_h_other_text(self):
        self.assert_refused("t.yaml", meta=edited(lambda m: m.update(table_h="0.7")))

    def test_table_h_not_stated_is_accepted(self):
        write_table(self.dir, meta=edited(lambda m: m.update(table_h="not stated")))
        read_table("t", self.dir)

    def test_checked_with_neither_prefix(self):
        self.assert_refused("t.yaml", meta=edited(lambda m: m.update(checked="yes")))

    def test_checked_yes_prefix_is_accepted(self):
        write_table(self.dir, meta=edited(lambda m: m.update(checked="yes: against the paper")))
        read_table("t", self.dir)

    def test_duplicate_header_names(self):
        def duplicate(m):
            m["columns"][2]["name"] = "mass"

        self.assert_refused(
            "t.csv",
            csv_text=GOOD_CSV.replace("name, mass ,phi", "name,mass,mass"),
            meta=edited(duplicate),
        )

    def test_header_names_differ_from_sidecar(self):
        self.assert_refused("t.csv", csv_text=GOOD_CSV.replace("phi", "rho", 1))

    def test_header_order_differs_from_sidecar(self):
        self.assert_refused("t.csv", csv_text=GOOD_CSV.replace("name, mass ,phi", "name,phi,mass"))

    def test_kind_neither_number_nor_label(self):
        self.assert_refused("t.yaml", meta=edited(lambda m: m["columns"][1].update(kind="text")))

    def test_row_too_short(self):
        self.assert_refused("t.csv", csv_text=GOOD_CSV.replace("c,11.0,0.25", "c,11.0"))

    def test_row_too_long(self):
        self.assert_refused("t.csv", csv_text=GOOD_CSV.replace("c,11.0,0.25", "c,11.0,0.25,1"))

    def test_number_cell_not_a_float(self):
        self.assert_refused("t.csv", csv_text=GOOD_CSV.replace("10.0", "ten"))

    def test_number_cell_nan(self):
        self.assert_refused("t.csv", csv_text=GOOD_CSV.replace("10.0", "nan"))

    def test_number_cell_infinite(self):
        self.assert_refused("t.csv", csv_text=GOOD_CSV.replace("10.0", "-inf"))

    def test_label_cell_empty(self):
        self.assert_refused("t.csv", csv_text=GOOD_CSV.replace("b,10.0", ",10.0"))

    def test_comment_line_after_the_header(self):
        self.assert_refused("t.csv", csv_text=GOOD_CSV.replace("b,10.0", "# late\nb,10.0"))


# Worked values, computed with 30-digit decimal arithmetic outside the module:
#   log10(0.73)        = -0.136677139879544098925613...
#   log10(0.73 / 0.7)  =  0.018224820106199070362170...
LOG_M = 10.0
H = 0.73


class TestConversions(unittest.TestCase):
    """The three conversions: worked values, both table h, dtype, NaN and refused arguments."""

    def test_log_mass_table_h_one(self):
        # 10 - 2 * log10(0.73) = 10 + 0.273354279759... = 10.273354279759088
        self.assertAlmostEqual(float(convert_log_mass(LOG_M, -2, H)), 10.273354279759088, 12)

    def test_log_mass_table_h_seven_tenths(self):
        # 10 - 2 * log10(0.73 / 0.7) = 10 - 0.036449640212... = 9.963550359787602
        self.assertAlmostEqual(float(convert_log_mass(LOG_M, -2, H, 0.7)), 9.963550359787602, 12)

    def test_log_mass_imf_shift(self):
        # 9.963550359787602 - 0.26 = 9.703550359787602
        value = convert_log_mass(LOG_M, -2, H, 0.7, imf_shift_dex=-0.26)
        self.assertAlmostEqual(float(value), 9.703550359787602, 12)

    def test_log_mass_opposite_sign_is_excluded(self):
        # +2 gives 10 + 2 * log10(0.73) = 9.726645720240912, which differs from 10.273354...
        wrong = float(convert_log_mass(LOG_M, 2, H))
        self.assertAlmostEqual(wrong, 9.726645720240912, 12)
        self.assertNotAlmostEqual(wrong, 10.273354279759088, 3)

    def test_density_table_h_one(self):
        # 2 * 0.73**3 = 2 * 0.389017 = 0.778034
        self.assertAlmostEqual(float(convert_density(2.0, 3, H)), 0.778034, 12)

    def test_density_table_h_seven_tenths(self):
        # 2 * (0.73 / 0.7)**3 = 2.268320699708455
        self.assertAlmostEqual(float(convert_density(2.0, 3, H, 0.7)), 2.268320699708455, 12)

    def test_density_opposite_sign_is_excluded(self):
        # 2 * 0.73**-3 = 5.141163496710941, which differs from 0.778034
        wrong = float(convert_density(2.0, -3, H))
        self.assertAlmostEqual(wrong, 5.141163496710941, 12)
        self.assertNotAlmostEqual(wrong, 0.778034, 3)

    def test_log_density_table_h_one(self):
        # 10 - 2 * log10(0.73) = 10.273354279759088
        self.assertAlmostEqual(float(convert_log_density(LOG_M, -2, H)), 10.273354279759088, 12)

    def test_log_density_table_h_seven_tenths_with_imf_shift(self):
        # 10 - 2 * log10(0.73 / 0.7) - 0.26 = 9.703550359787602
        value = convert_log_density(LOG_M, -2, H, 0.7, imf_shift_dex=-0.26)
        self.assertAlmostEqual(float(value), 9.703550359787602, 12)

    def test_log_density_opposite_sign_is_excluded(self):
        # +2 at table_h 0.7: 10 + 0.036449640212... = 10.036449640212398
        wrong = float(convert_log_density(LOG_M, 2, H, 0.7))
        self.assertAlmostEqual(wrong, 10.036449640212398, 12)
        self.assertNotAlmostEqual(wrong, 9.963550359787602, 3)

    def test_default_table_h_is_one(self):
        self.assertEqual(
            float(convert_log_mass(LOG_M, -2, H)), float(convert_log_mass(LOG_M, -2, H, 1.0))
        )
        self.assertEqual(float(convert_density(2.0, 3, H)), float(convert_density(2.0, 3, H, 1.0)))

    def calls(self):
        """The three conversions as one-argument callables on the data."""
        return {
            "log_mass": lambda d: convert_log_mass(d, -2, H, 0.7),
            "density": lambda d: convert_density(d, 3, H, 0.7),
            "log_density": lambda d: convert_log_density(d, -2, H, 0.7),
        }

    def test_dtypes_and_nan_propagation(self):
        for name, call in self.calls().items():
            with self.subTest(name):
                self.assertEqual(call(np.array([1.0, 2.0], dtype=np.float32)).dtype, np.float32)
                self.assertEqual(call(np.array([1.0, 2.0], dtype=np.float64)).dtype, np.float64)
                scalar = call(1.5)
                self.assertIsInstance(scalar, np.float64)
                data = np.array([1.0, np.nan, 2.0])
                out = call(data)
                self.assertTrue(np.isnan(out[1]))
                self.assertFalse(np.isnan(out[0]) or np.isnan(out[2]))
                self.assertNotEqual(out[0], data[0])

    def test_numpy_scalars_are_accepted(self):
        value = convert_log_mass(LOG_M, np.int64(-2), np.float32(0.5), np.float64(1.0), np.int32(0))
        self.assertTrue(math.isfinite(float(value)))

    def test_refused_h_and_table_h(self):
        bad = [0, -0.7, math.nan, math.inf, True, "0.7", None]
        for name, call in {
            "log_mass": convert_log_mass,
            "density": convert_density,
            "log_density": convert_log_density,
        }.items():
            for value in bad:
                with self.subTest(name=name, argument="h", value=value):
                    with self.assertRaisesRegex(ValueError, r"\bh\b"):
                        call(1.0, -2, value)
                with self.subTest(name=name, argument="table_h", value=value):
                    with self.assertRaisesRegex(ValueError, "table_h"):
                        call(1.0, -2, H, value)

    def test_refused_h_power(self):
        for name, call in {
            "log_mass": convert_log_mass,
            "density": convert_density,
            "log_density": convert_log_density,
        }.items():
            for value in (True, math.nan, math.inf, -math.inf):
                with self.subTest(name=name, value=value):
                    with self.assertRaisesRegex(ValueError, "h_power"):
                        call(1.0, value, H)

    def test_refused_imf_shift_dex(self):
        for name, call in {
            "log_mass": convert_log_mass,
            "log_density": convert_log_density,
        }.items():
            for value in (True, math.nan, math.inf, -math.inf):
                with self.subTest(name=name, value=value):
                    with self.assertRaisesRegex(ValueError, "imf_shift_dex"):
                        call(1.0, -2, H, imf_shift_dex=value)


class TestBinnedMedian(unittest.TestCase):
    """``binned_median``: edges, NaN pairs, outside points, ``min_count``, sigma and refusals."""

    # Edges 0, 1, 2, 3 give bins [0,1), [1,2), [2,3].
    # x = 0.5, 0.5, 1.0 (interior edge), 2.5, 3.0 (last edge), 4.0 (outside), -1 (outside), nan pair
    X = np.array([0.5, 0.5, 1.0, 2.5, 3.0, 4.0, -1.0, 0.7, np.nan])
    Y = np.array([1.0, 3.0, 5.0, 7.0, 9.0, 100.0, 100.0, np.nan, 100.0])
    EDGES = [0.0, 1.0, 2.0, 3.0]

    def reduce(self, **kwargs):
        args = dict(x=self.X, y=self.Y, edges=self.EDGES, min_count=1, n_boot=50, seed=3)
        args.update(kwargs)
        return binned_median(**args)

    def test_median_count_and_centres(self):
        centres, median, _, count = self.reduce()
        # bin 0 holds y 1, 3 (the (0.7, nan) pair is dropped): median 2, count 2
        # bin 1 holds y 5 (x = 1.0 on the interior edge): median 5, count 1
        # bin 2 holds y 7 and 9 (x = 3.0 on the last edge): median 8, count 2
        self.assertEqual(count.tolist(), [2, 1, 2])
        self.assertEqual(median.tolist(), [2.0, 5.0, 8.0])
        self.assertEqual(centres.tolist(), [0.5, 1.5, 2.5])

    def test_sigma_zero_for_equal_values(self):
        x = np.full(6, 0.5)
        y = np.full(6, 4.0)
        _, median, sigma, count = binned_median(x, y, [0.0, 1.0], 1, 20, 1)
        self.assertEqual((median[0], sigma[0], count[0]), (4.0, 0.0, 6))

    def test_same_seed_same_output_and_different_seed_differs(self):
        x = np.full(8, 0.5)
        y = np.array([1.0, 2.0, 4.0, 8.0, 16.0, 32.0, 64.0, 128.0])
        first = binned_median(x, y, [0.0, 1.0], 1, 100, 11)
        again = binned_median(x, y, [0.0, 1.0], 1, 100, 11)
        other = binned_median(x, y, [0.0, 1.0], 1, 100, 12)
        self.assertEqual(first[2].tolist(), again[2].tolist())
        self.assertGreater(first[2][0], 0.0)
        self.assertNotEqual(first[2][0], other[2][0])

    def test_bin_below_min_count_is_nan_with_its_true_count(self):
        _, median, sigma, count = self.reduce(min_count=2)
        self.assertEqual(count.tolist(), [2, 1, 2])
        self.assertTrue(np.isnan(median[1]) and np.isnan(sigma[1]))
        self.assertEqual(median[0], 2.0)
        self.assertFalse(np.isnan(sigma[0]))

    def test_empty_bin(self):
        _, median, sigma, count = binned_median([0.5], [1.0], [0.0, 1.0, 2.0], 1, 10, 0)
        self.assertEqual(count.tolist(), [1, 0])
        self.assertTrue(np.isnan(median[1]) and np.isnan(sigma[1]))

    def test_refused_edges(self):
        for edges in ([[0.0, 1.0]], [1.0], [], [0.0, 1.0, 1.0], [0.0, 2.0, 1.0], [0.0, math.nan]):
            with self.subTest(edges=edges):
                with self.assertRaisesRegex(ValueError, "edges"):
                    self.reduce(edges=edges)

    def test_refused_x_and_y(self):
        for kwargs in (
            {"x": [[0.5]], "y": [[1.0]]},
            {"x": [0.5, 0.6], "y": [1.0]},
            {"x": [0.5], "y": [[1.0]]},
        ):
            with self.subTest(kwargs=kwargs):
                with self.assertRaisesRegex(ValueError, "x and y"):
                    self.reduce(**kwargs)

    def test_refused_min_count(self):
        for value in (0, -1, 1.5, 2.0, True, "2", None):
            with self.subTest(value=value):
                with self.assertRaisesRegex(ValueError, "min_count"):
                    self.reduce(min_count=value)
        self.reduce(min_count=np.int64(1))

    def test_refused_n_boot(self):
        for value in (1, 0, -3, 2.0, 10.5, True, "10", None):
            with self.subTest(value=value):
                with self.assertRaisesRegex(ValueError, "n_boot"):
                    self.reduce(n_boot=value)
        self.reduce(n_boot=np.int32(2))


NS = "not stated"


class TestShippedTables(unittest.TestCase):
    """Each shipped table loads through ``read_table`` with no override and has its stated shape.

    Loading with the default directory runs the reader's refusals (sidecar key order, column
    entries, the ``checked`` prefix) on the shipped sidecar. Every shipped table was checked
    against its paper on 2026-12-15, so every ``checked`` starts ``yes: ``.
    """

    def check_table(self, stem, expected_columns, n_rows):
        """Load ``stem``; require its columns (name, kind, units, h_power, log) and row count."""
        columns, meta = read_table(stem)
        got = [(e["name"], e["kind"], e["units"], e["h_power"], e["log"]) for e in meta["columns"]]
        self.assertEqual(got, expected_columns)
        self.assertEqual(list(columns), [c[0] for c in expected_columns])
        for name, array in columns.items():
            self.assertEqual(len(array), n_rows, name)
        self.assertTrue(meta["checked"].startswith("yes: "))
        return columns, meta

    def test_baldry2008_smf(self):
        """The authors' file gsmf-BGD08.txt unchanged: its six columns, at H0 = 70."""
        density = "Mpc^-3 dex^-1"
        columns, meta = self.check_table(
            "baldry2008_smf",
            [
                ("log10_mass", "number", "Msun", -2, True),
                ("n_gal", "number", "none", 0, False),
                ("phi", "number", density, 3, False),
                ("sigma_phi", "number", density, 3, False),
                ("phi_min", "number", density, 3, False),
                ("phi_max", "number", density, 3, False),
            ],
            50,
        )
        self.assertEqual(meta["table_h"], 0.7)
        self.assertIn("Kroupa (2001) and Chabrier (2003)", meta["imf"])
        # Row 30 as the file writes it: 10.05, 2284, 0.0058246, 0.00012380, 0.0056261, 0.0073153.
        row = [columns[name][30] for name in columns]
        self.assertEqual(row, [10.05, 2284.0, 0.0058246, 0.00012380, 0.0056261, 0.0073153])
        self.assertEqual(columns["log10_mass"][0], 7.05)
        self.assertEqual(columns["log10_mass"][-1], 11.95)

    def test_smd_marchesini2009_compilation(self):
        columns, meta = self.check_table(
            "smd_marchesini2009_compilation",
            [
                ("survey", "label", "none", 0, False),
                ("z_min", "number", "none", 0, False),
                ("z_max", "number", "none", 0, False),
                ("log10_rho", "number", "Msun Mpc^-3", 1, True),
                ("err_minus", "number", "dex", 0, False),
                ("err_plus", "number", "dex", 0, False),
            ],
            43,
        )
        surveys = columns["survey"].tolist()
        order = list(dict.fromkeys(surveys))
        self.assertEqual(
            order,
            [
                "dickinson2003",
                "drory2005",
                "pg2008",
                "glazebrook2004",
                "fontana2006",
                "rudnick2006",
                "elsner2008",
            ],
        )
        self.assertEqual([surveys.count(s) for s in order], [4, 6, 11, 4, 8, 4, 6])
        self.assertEqual(meta["table_h"], 0.7)

    def test_driver2018_csfrd(self):
        _, meta = self.check_table(
            "driver2018_csfrd",
            [
                ("age_gyr", "number", "Gyr", NS, False),
                ("z_min", "number", "none", 0, False),
                ("z_max", "number", "none", 0, False),
                ("log10_sfrd", "number", "Msun yr^-1 h_0.7 Mpc^-3", 1, True),
                ("edd_bias", "number", "dex", 0, False),
                ("err_poisson", "number", "dex", 0, False),
                ("err_cosmic_variance", "number", "dex", 0, False),
                ("err_agn", "number", "dex", 0, False),
            ],
            19,
        )
        self.assertEqual(meta["table_h"], 0.7)
        self.assertEqual(meta["imf"], "Chabrier (2003), time-invariant (section 1)")

    def test_bhbm_davis19_sahu19(self):
        """Davis et al. (2019) Table 3's 40 spirals with a bulge mass, Cygnus A excluded, and Sahu
        et al. (2019) Table 4's 41 early types; the masses as published."""
        columns, meta = self.check_table(
            "bhbm_davis19_sahu19",
            [
                ("galaxy", "label", "none", 0, False),
                ("source", "label", "none", 0, False),
                ("log10_msph", "number", "Msun", NS, True),
                ("log10_mbh", "number", "Msun", NS, True),
                ("err_msph", "number", "dex", 0, False),
                ("err_mbh", "number", "dex", 0, False),
            ],
            81,
        )
        sources = columns["source"].tolist()
        self.assertEqual((sources.count("davis2019"), sources.count("sahu2019")), (40, 41))
        galaxies = columns["galaxy"].tolist()
        self.assertEqual(len(set(galaxies)), 81)
        self.assertNotIn("Cygnus A", galaxies)
        for name in ("NGC 2748", "NGC 4395", "NGC 6926"):  # Davis's bulgeless galaxies
            self.assertNotIn(name, galaxies)
        # NGC 4151 (Davis Table 3): log10 Msph 10.27 +- 0.15, log10 MBH 7.68 +0.15 -0.58, so
        # err_mbh is the mean, 0.365.
        row = galaxies.index("NGC 4151")
        self.assertEqual(
            [columns[name][row] for name in ("log10_msph", "log10_mbh", "err_msph", "err_mbh")],
            [10.27, 7.68, 0.15, 0.365],
        )
        self.assertFalse(np.isnan(columns["err_mbh"]).any())
        self.assertEqual(meta["table_h"], NS)

    def test_muzzin2013_smf(self):
        columns, meta = self.check_table(
            "muzzin2013_smf",
            [
                ("z_low", "number", "none", 0, False),
                ("z_up", "number", "none", 0, False),
                ("log10_mass", "number", "Msun", -2, True),
                ("err_log10_mass", "number", "dex", 0, False),
                ("log10_phi", "number", "number / Mpc^3 / dex", 3, True),
                ("err_up_log10_phi", "number", "dex", 0, False),
                ("err_low_log10_phi", "number", "dex", 0, False),
            ],
            131,
        )
        bins = list(zip(columns["z_low"].tolist(), columns["z_up"].tolist(), strict=True))
        order = list(dict.fromkeys(bins))
        self.assertEqual([bins.count(b) for b in order], [37, 29, 24, 16, 13, 6, 6])
        self.assertFalse((columns["log10_phi"] == -99).any())
        self.assertEqual(meta["table_h"], 0.7)

    def test_driver2022_smf(self):
        columns, meta = self.check_table(
            "driver2022_smf",
            [
                ("log10_mass", "number", "Msun h70^-2", -2, True),
                ("log10_phi", "number", "number per dex per Mpc^3 h70^-3", 3, True),
                ("err_log10_phi", "number", "dex", 0, False),
            ],
            24,
        )
        # Table 6 has no detection in three of its 24 bins (its "-"), read as NaN.
        self.assertEqual(int(np.isnan(columns["log10_phi"]).sum()), 3)
        self.assertEqual(meta["table_h"], 0.7)


class TestFigureModules(unittest.TestCase):
    """The moved figures embed no table: each reads it through ``read_table``. Nothing renders."""

    def assert_no_embedded_table(self, name):
        """Fail when the figure module holds a nested numeric literal table."""
        path = MOVED_FIGURES[name]
        lines = nested_numeric_tables(figure_source(path))
        self.assertEqual(lines, [], f"{path} embeds a numeric table at line(s) {lines}")

    def test_checker_flags_three_rows_and_not_two(self):
        """Known-bad: a literal of three rows is flagged; two rows, or rows holding a name, are
        not; a signed number counts as a number."""
        three = "t = [[1, 2.5], (-3, +4), [5.0, 6]]"
        two = "t = [[1, 2.5], (-3, 4)]"
        three_with_a_name = "t = [[1, 2.5], (-3, 4), [5.0, x]]"
        self.assertEqual(nested_numeric_tables(three), [1])
        self.assertEqual(nested_numeric_tables(two), [])
        self.assertEqual(nested_numeric_tables(three_with_a_name), [])
        self.assertEqual(nested_numeric_tables("t = [1, 2, 3, 4]"), [])

    def test_sage16_stellar_mass_function_embeds_no_table(self):
        """sage16's stellar mass function reads Baldry through ``read_table``."""
        self.assert_no_embedded_table("sage16_smf")

    def test_sage26_stellar_mass_function_embeds_no_table(self):
        """sage26's stellar mass function reads Baldry through ``read_table``."""
        self.assert_no_embedded_table("sage26_smf")

    def test_sham_stellar_mass_function_embeds_no_table(self):
        """The sham stellar mass function reads Baldry through ``read_table``."""
        self.assert_no_embedded_table("sham_smf")

    def test_sage16_stellar_mass_density_evolution_embeds_no_table(self):
        """sage16's stellar mass density evolution reads the compilation through ``read_table``."""
        self.assert_no_embedded_table("sage16_smd")

    def test_sage26_stellar_mass_density_evolution_embeds_no_table(self):
        """sage26's stellar mass density evolution reads the compilation through ``read_table``."""
        self.assert_no_embedded_table("sage26_smd")


if __name__ == "__main__":
    unittest.main()
