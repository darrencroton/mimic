"""Tests of the ladder's plotting script, on the real ``ladder.yaml`` and synthetic tables.

The tables are small and worked out by hand: every rung, and the join control after the last rung,
has three mass bins at three snapshots, and its number density in bin ``j`` of run ``k`` is
``1e-3 (k + 1) (j + 1)``, so a drawn value can be compared with the table's number times the one
constant that takes the table's unit to the axis's.
Most tests inspect the artists of a figure drawn in this process; the command tests write figures at
a low resolution (the PNG's resolution is a constant of the script).

Run with ``python -m unittest discover -s experiments/lab-ladder/tests``.
"""

import contextlib
import csv
import dataclasses
import io
import math
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import matplotlib
import numpy as np
from matplotlib.colors import to_hex

LADDER_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(LADDER_DIR))

import generate  # noqa: E402
import ladder_tables as lt  # noqa: E402

import plot  # noqa: E402

BOX = "mini-millennium"
SNAPSHOTS = {63: "0.0", 32: "2.0700273232431767", 16: "7.272188076468106"}
LADDER = plot.read_ladder()
SAGE16, SAGE26 = LADDER.packages["sage16"], LADDER.packages["sage26"]
RUNGS = LADDER.rungs
LAST16, LAST26 = SAGE16[-1], SAGE26[-1]
EMPTY = LADDER.empty_rung
CONTROL = LADDER.join_control.name
JOIN = LADDER.join_control.rung
RUNS = (*RUNGS, CONTROL)
SMF_LO = (0.01, 0.01 * 10**0.1, 0.01 * 10**0.2)
SMF_HI = (0.01 * 10**0.1, 0.01 * 10**0.2, 0.01 * 10**0.3)
SHMR_LO = (0.1, 0.1 * 10**0.2, 0.1 * 10**0.4)
SHMR_HI = (0.1 * 10**0.2, 0.1 * 10**0.4, 0.1 * 10**0.6)
# The plotter's resolution as shipped, read before any test patches it.
DEFAULT_DPI = plot.DPI


def density(rung, bin_):
    """The synthetic number density of ``rung`` (or the join control) in bin ``bin_``."""
    return 1e-3 * (RUNS.index(rung) + 1) * (bin_ + 1)


def write(path, columns, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(columns)
        writer.writerows(rows)


def smf_rows(rung, snapshots=SNAPSHOTS, values=None):
    rows = []
    for snapshot, z in snapshots.items():
        for j in range(3):
            value = density(rung, j) if values is None else values[j]
            rows.append([snapshot, z, SMF_LO[j], SMF_HI[j], 5, 3, 1, 1, value])
    return rows


def baryon_rows(snapshots=SNAPSHOTS):
    rows = []
    for snapshot, z in snapshots.items():
        for j in range(3):
            rows.append([snapshot, z, SMF_LO[j], SMF_HI[j], 4, 0.5 * (j + 1), "0.17"])
    return rows


def shmr_rows(rung, snapshots=SNAPSHOTS, p16=None):
    k = RUNS.index(rung) + 1
    rows = []
    for snapshot, z in snapshots.items():
        for j in range(3):
            low = 1e-3 * k * (j + 1) if p16 is None else p16[j]
            rows.append(
                [
                    snapshot,
                    z,
                    SHMR_LO[j],
                    SHMR_HI[j],
                    9,
                    1,
                    2e-3 * k * (j + 1),
                    low,
                    5e-3 * k * (j + 1),
                ]
            )
    return rows


def density_rows(rung, snapshots=SNAPSHOTS, sfr=None):
    k = RUNS.index(rung) + 1
    package = plot.package_of(rung)
    rows = []
    for i, (snapshot, z) in enumerate(snapshots.items()):
        value = 0.1 * k * (i + 1) if sfr is None else sfr[i]
        rows.append([snapshot, z, plot.SFR_QUANTITY, plot.SFR_TABLE_UNIT, value])
        for n, name in enumerate(plot.RESERVOIRS[package]):
            rows.append([snapshot, z, name, plot.RESERVOIR_TABLE_UNIT, 1e-3 * k * (n + 1)])
    return rows


def observed_rows():
    rows = []
    for i in range(20):
        phi = 1e-2
        row = [1e-3 * (i + 1), phi, 0.3 * phi, 0.5 * phi, 2.0 * phi, 10]
        if i == 15:
            row[1] = 0.0
        if i == 16:
            row[3] = 0.0
        if i == 17:
            row[2] = phi
        rows.append(row)
    return rows


def caption_sections(text):
    """Return the sections of a ``captions.md`` text by figure name."""
    return {
        m.group(1): m.group(2)
        for m in re.finditer(r"### `(\w+)`, \S+\n(.*?)(?=\n### |\Z)", text, re.S)
    }


def expected_label(name):
    """The label of a run in a legend or on a tick: its name without the package, hyphens as
    spaces."""
    return " ".join(name.split("-")[1:])


class Product:
    """A synthetic product directory with every table the plotter uses for one box, and ways to
    spoil it.

    The join control's tables are written beside the rungs' unless ``control`` is false.
    """

    def __init__(self, root, box=BOX, rungs=RUNGS, control=True):
        self.root, self.box = Path(root), box
        self.base = self.root / "tables" / box
        for rung in (*rungs, CONTROL) if control else rungs:
            self.put(rung, "smf.csv", plot.SMF_COLUMNS, smf_rows(rung))
            self.put(rung, "shmr.csv", plot.SHMR_COLUMNS, shmr_rows(rung))
            self.put(rung, "density.csv", plot.DENSITY_COLUMNS, density_rows(rung))
        self.put(EMPTY, "baryon_hmf.csv", plot.BARYON_HMF_COLUMNS, baryon_rows())
        write(self.base / "observed_smf.csv", plot.OBSERVED_COLUMNS, observed_rows())

    def put(self, rung, name, columns, rows):
        write(self.base / rung / name, columns, rows)

    def remove(self, rung, name):
        (self.base / rung / name).unlink()

    def read(self, emit=None):
        return plot.read_box(self.root, LADDER, self.box, emit)


class PlotTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="test-plot-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.product = Product(self.tmp / "product")
        patcher = mock.patch.object(plot, "DPI", 30)
        patcher.start()
        self.addCleanup(patcher.stop)

    def command(self, *args, figures="figures"):
        """Run the command in this process; return its status, standard error and figures path."""
        path = self.tmp / figures
        argv = ["--product", str(self.product.root), "--figures", str(path), *args]
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            status = plot.main(argv)
        return status, err.getvalue(), path

    def draw(self, name):
        return plot.BUILDERS[name](self.product.read())

    @staticmethod
    def captions_of(figures):
        """Return the sections of a written ``captions.md`` by figure name."""
        text = (figures / "captions.md").read_text()
        return caption_sections(text)

    @staticmethod
    def line(ax, gid):
        found = [line for line in ax.get_lines() if line.get_gid() == gid]
        assert len(found) == 1, (gid, [line.get_gid() for line in ax.get_lines()])
        return found[0]

    @staticmethod
    def legend_labels(ax):
        return [text.get_text() for text in ax.get_legend().get_texts()]


class TestTables(PlotTestCase):
    def test_headers_are_the_reducers(self):
        self.assertEqual(plot.SMF_COLUMNS, lt.SMF_COLUMNS)
        self.assertEqual(plot.BARYON_HMF_COLUMNS, lt.BARYON_HMF_COLUMNS)
        self.assertEqual(plot.SHMR_COLUMNS, lt.SHMR_COLUMNS)
        self.assertEqual(plot.DENSITY_COLUMNS, lt.DENSITY_COLUMNS)
        self.assertEqual(plot.OBSERVED_COLUMNS, lt.OBSERVED_SMF_COLUMNS)
        self.assertEqual(plot.RESERVOIRS, lt.RESERVOIRS)

    def test_rungs_come_from_ladder_yaml(self):
        self.assertEqual(len(SAGE16), 11)
        self.assertEqual(len(SAGE26), 7)
        self.assertEqual(plot.short_name("sage16-03-star-formation"), "03 star formation")

    def test_unreadable_tables_are_errors(self):
        spoilt = [
            (plot.SMF_COLUMNS[::-1], smf_rows(RUNGS[1])),
            (plot.SMF_COLUMNS, [row[:-1] + ["abc"] for row in smf_rows(RUNGS[1])]),
            (plot.SMF_COLUMNS, [row[:-1] + ["inf"] for row in smf_rows(RUNGS[1])]),
        ]
        for columns, rows in spoilt:
            with self.subTest(columns=columns[0], cell=rows[0][-1]):
                self.product.put(RUNGS[1], "smf.csv", columns, rows)
                with self.assertRaises(plot.PlotError):
                    self.product.read()
        self.product.put(RUNGS[1], "smf.csv", plot.SMF_COLUMNS, smf_rows(RUNGS[1]))
        rows = density_rows(RUNGS[1])
        rows[1][3] = "1e10 Msun per Mpc^3"
        self.product.put(RUNGS[1], "density.csv", plot.DENSITY_COLUMNS, rows)
        with self.assertRaisesRegex(plot.PlotError, "scales from"):
            self.product.read()

    def test_a_table_unreadable_as_a_file_is_an_error(self):
        path = self.product.base / RUNGS[1] / "smf.csv"
        path.unlink()
        path.mkdir()
        with self.assertRaises(plot.PlotError):
            self.product.read()

    def test_other_directories_and_tables_are_ignored(self):
        (self.product.base / "shipped-sage16").mkdir()
        write(self.product.base / "shipped-sage16" / "smf.csv", ("junk",), [["x"]])
        write(self.product.base / RUNGS[1] / "reservoirs.csv", ("junk",), [["x"]])
        write(self.product.base / RUNGS[1] / "baryon_hmf.csv", ("junk",), [["x"]])
        data = self.product.read()
        self.assertEqual(data.z0, 63)
        self.assertEqual(data.z_high, 32)

    def test_snapshots_are_chosen_once_for_the_box(self):
        data = self.product.read()
        self.assertEqual((data.z0, data.z_high), (63, 32))
        # A table of another snapshot list, with a snapshot nearer 2, moves the box's choice.
        extra = {**SNAPSHOTS, 30: "2.01"}
        self.product.put(RUNGS[1], "smf.csv", plot.SMF_COLUMNS, smf_rows(RUNGS[1], extra))
        data = self.product.read()
        self.assertEqual(data.z_high, 30)
        # The other rungs' tables lack it: they are missing for that panel only.
        self.assertTrue(any(a.snapshot == 30 for a in data.absent))
        self.assertIsNone(data.usable(RUNGS[2], "smf.csv", 30))
        self.assertIsNotNone(data.usable(RUNGS[2], "smf.csv", 63))

    def test_rungs_that_disagree_on_a_redshift_are_an_error(self):
        other = {**SNAPSHOTS, 32: "2.07"}
        self.product.put(RUNGS[3], "smf.csv", plot.SMF_COLUMNS, smf_rows(RUNGS[3], other))
        with self.assertRaisesRegex(plot.PlotError, "snapshot 32 has redshift"):
            self.product.read()
        status, err, figures = self.command()
        self.assertEqual(status, 1)
        self.assertFalse(figures.exists())

    def test_no_snapshot_is_an_error(self):
        for rung in RUNS:
            for name in ("smf.csv", "shmr.csv", "density.csv"):
                self.product.remove(rung, name)
        self.product.remove(EMPTY, "baryon_hmf.csv")
        with self.assertRaisesRegex(plot.PlotError, "no snapshot"):
            self.product.read()


class TestFigures(PlotTestCase):
    def test_axis_labels_state_quantity_unit_and_h(self):
        expected = {
            "smf_ladder": ("Stellar mass (Msun/h)", "Number density (h^3 Mpc^-3 dex^-1)"),
            "shmr_ladder": ("Halo mass", "Median stellar mass of centrals (Msun/h)"),
            "sfrd_ladder": ("Redshift", "Star formation rate density (Msun/yr h^3 Mpc^-3)"),
            "budget_ladder": ("Ladder rung", "Mass density of each reservoir (h^2 Msun Mpc^-3)"),
        }
        data = self.product.read()
        for name, (xlabel, ylabel) in expected.items():
            result = plot.BUILDERS[name](data)
            axes = result.figure.axes
            self.assertEqual(len(axes), 4 if name in ("smf_ladder", "shmr_ladder") else 2)
            for ax in axes:
                with self.subTest(figure=name):
                    self.assertTrue(ax.get_xlabel().startswith(xlabel), ax.get_xlabel())
                    self.assertEqual(ax.get_ylabel(), ylabel)
        self.assertIn("(Msun/h)", plot.SHMR_X_LABEL)
        self.assertNotIn("(", plot.SFRD_X_LABEL)

    def test_axes_scales_and_shared_limits(self):
        data = self.product.read()
        cases = {
            "smf_ladder": ("log", "log", plot.SMF_XLIM, plot.SMF_YLIM),
            "shmr_ladder": ("log", "log", plot.SHMR_XLIM, plot.SHMR_YLIM),
            "sfrd_ladder": ("linear", "log", plot.SFRD_XLIM, plot.SFRD_YLIM),
            "budget_ladder": ("linear", "log", None, plot.BUDGET_YLIM),
        }
        for name, (xscale, yscale, xlim, ylim) in cases.items():
            for ax in plot.BUILDERS[name](data).figure.axes:
                with self.subTest(figure=name):
                    self.assertEqual((ax.get_xscale(), ax.get_yscale()), (xscale, yscale))
                    self.assertEqual(ax.get_ylim(), ylim)
                    if xlim:
                        self.assertEqual(ax.get_xlim(), xlim)
        self.assertEqual(plot.SMF_XLIM, (10**6.5, 1e14))
        self.assertEqual(plot.SFRD_XLIM, (-0.2, 8.0))

    def test_titles_give_package_and_redshift(self):
        axes = self.draw("smf_ladder").figure.axes
        self.assertEqual(
            [ax.get_title() for ax in axes],
            ["sage16, z = 0.00", "sage16, z = 2.07", "sage26, z = 0.00", "sage26, z = 2.07"],
        )
        self.assertEqual(
            [ax.get_title() for ax in self.draw("sfrd_ladder").figure.axes], ["sage16", "sage26"]
        )

    def test_smf_draws_the_table_times_the_unit_factor(self):
        ax = self.draw("smf_ladder").figure.axes[0]
        line = self.line(ax, f"curve:{LAST16}")
        centres = [math.sqrt(lo * hi) * 1e10 for lo, hi in zip(SMF_LO, SMF_HI, strict=True)]
        np.testing.assert_allclose(line.get_xdata(), centres, rtol=1e-12)
        np.testing.assert_allclose(line.get_ydata(), [density(LAST16, j) for j in range(3)])
        baryon = self.line(ax, "baryon")
        np.testing.assert_allclose(baryon.get_ydata(), [0.5, 1.0, 1.5])
        # the table is in 1e10 Msun/h and the axis in Msun/h: one constant factor
        self.assertEqual(plot.MASS_FACTOR, 1e10)

    def test_shmr_draws_median_and_range(self):
        ax = self.draw("shmr_ladder").figure.axes[0]
        k = RUNGS.index(LAST16) + 1
        line = self.line(ax, f"curve:{LAST16}")
        np.testing.assert_allclose(line.get_ydata(), [2e-3 * k * (j + 1) * 1e10 for j in range(3)])
        np.testing.assert_allclose(
            line.get_xdata(),
            [math.sqrt(lo * hi) * 1e10 for lo, hi in zip(SHMR_LO, SHMR_HI, strict=True)],
        )
        shaded = [c for c in ax.collections if c.get_gid() == f"range:{LAST16}"]
        self.assertEqual(len(shaded), 1)
        # only the package's last rung is shaded
        self.assertEqual(
            [c.get_gid() for c in ax.collections if str(c.get_gid()).startswith("range:")],
            [f"range:{LAST16}"],
        )
        ys = np.concatenate([p.vertices[:, 1] for p in shaded[0].get_paths()])
        self.assertAlmostEqual(ys.min() / (1e-3 * k * 1e10), 1.0)
        self.assertAlmostEqual(ys.max() / (5e-3 * k * 3 * 1e10), 1.0)
        labels = self.legend_labels(ax)
        self.assertEqual(labels[-1], "10 radio mode, 16th to 84th percentile")

    def test_sfrd_draws_every_snapshot(self):
        ax = self.draw("sfrd_ladder").figure.axes[0]
        line = self.line(ax, f"curve:{LAST16}")
        k = RUNGS.index(LAST16) + 1
        np.testing.assert_allclose(line.get_xdata(), [0.0, 2.0700273232431767, 7.272188076468106])
        np.testing.assert_allclose(line.get_ydata(), [0.1 * k * i for i in (1, 2, 3)])
        self.assertEqual(line.get_marker(), "o")

    def test_budget_draws_z0_densities_in_ladder_order(self):
        figure = self.draw("budget_ladder").figure
        ax16, ax26 = figure.axes
        k = RUNGS.index(SAGE16[2]) + 1
        hot = self.line(ax16, "reservoir:HotGas")
        self.assertEqual(len(hot.get_xdata()), 11)
        self.assertAlmostEqual(hot.get_ydata()[2], 1e-3 * k * 1 * plot.MASS_DENSITY_FACTOR)
        self.assertEqual(plot.MASS_DENSITY_FACTOR, 1e10)
        names16 = [g.get_gid() for g in ax16.get_lines()]
        names26 = [g.get_gid() for g in ax26.get_lines()]
        self.assertEqual(names16, [f"reservoir:{q}" for q in plot.RESERVOIRS["sage16"]])
        self.assertEqual(names26[-1], "reservoir:CGMgas")
        self.assertNotIn("reservoir:CGMgas", names16)
        ticks = [t.get_text() for t in ax16.get_xticklabels()]
        self.assertEqual(ticks, [expected_label(r) for r in SAGE16])
        colours = [line.get_color() for line in ax26.get_lines()]
        self.assertEqual(colours, [plot.RESERVOIR_COLORS[q] for q in plot.RESERVOIRS["sage26"]])

    def test_a_zero_and_a_nan_break_a_line(self):
        rung = SAGE16[5]
        self.product.put(
            rung, "smf.csv", plot.SMF_COLUMNS, smf_rows(rung, values=[0.0, 0.5, math.nan])
        )
        ax = self.draw("smf_ladder").figure.axes[0]
        y = self.line(ax, f"curve:{rung}").get_ydata()
        self.assertTrue(math.isnan(y[0]) and math.isnan(y[2]))
        self.assertEqual(y[1], 0.5)
        # a lone drawn value between two undrawn ones is drawn as a dot, not lost
        lone = self.line(ax, f"curve:{rung}:lone")
        np.testing.assert_allclose(lone.get_ydata(), [0.5])
        # nothing is clipped to the axis floor
        self.assertNotIn(0.0, list(y))

    def test_a_range_with_a_zero_end_is_broken(self):
        self.product.put(
            LAST16, "shmr.csv", plot.SHMR_COLUMNS, shmr_rows(LAST16, p16=[1e-3, 0.0, 1e-3])
        )
        ax = self.draw("shmr_ladder").figure.axes[0]
        (shaded,) = [c for c in ax.collections if c.get_gid() == f"range:{LAST16}"]
        xs = np.concatenate([p.vertices[:, 0] for p in shaded.get_paths()])
        middle = math.sqrt(SHMR_LO[1] * SHMR_HI[1]) * 1e10
        self.assertFalse(np.any(np.isclose(xs, middle)))
        self.assertTrue(np.any(np.isclose(xs, math.sqrt(SHMR_LO[0] * SHMR_HI[0]) * 1e10)))

    def test_a_curve_with_nothing_to_draw_is_marked_none(self):
        zero = smf_rows(SAGE16[0], values=[0.0, 0.0, 0.0])
        self.product.put(SAGE16[0], "smf.csv", plot.SMF_COLUMNS, zero)
        ax = self.draw("smf_ladder").figure.axes[0]
        labels = self.legend_labels(ax)
        self.assertEqual(labels[0], "00 empty (none)")
        self.assertEqual(labels[1], "01 infall")

    def test_observed_rows_have_three_treatments(self):
        ax = self.draw("smf_ladder").figure.axes[0]
        mass = np.array([1e-3 * (i + 1) for i in range(20)]) * 1e10
        limits = self.line(ax, "observed:lower_limits")
        self.assertEqual(len(limits.get_xdata()), 15)
        self.assertEqual(limits.get_markerfacecolor(), "none")
        np.testing.assert_allclose(limits.get_xdata(), mass[:15])
        (arrows,) = [c for c in ax.collections if c.get_gid() == "observed:arrows"]
        self.assertEqual(len(arrows.get_segments()), 15)
        for segment in arrows.get_segments():
            self.assertGreater(segment[1][1], segment[0][1])
        points = self.line(ax, "observed:points")
        # no point where phi is zero (row 15)
        self.assertEqual(len(points.get_xdata()), 4)
        self.assertFalse(np.any(np.isclose(points.get_xdata(), mass[15])))
        (bars,) = [c for c in ax.collections if c.get_gid() == "observed:error_bars"]
        segments = bars.get_segments()
        for segment, upper in zip(segments, (1.3e-2, 2.0e-2, 1.3e-2, 1.3e-2), strict=True):
            self.assertAlmostEqual(segment[1][1], upper)
        # no lower bar where phi minus sigma_phi is not above zero (row 17, sigma = phi)
        row17 = [s for s in segments if np.isclose(s[0][0], mass[17])][0]
        self.assertEqual(row17[0][1], 1e-2)
        row18 = [s for s in segments if np.isclose(s[0][0], mass[18])][0]
        self.assertAlmostEqual(row18[0][1], 0.7e-2)
        # no band over the lower limits, and none where phi_min is zero (row 16)
        (band,) = [c for c in ax.collections if c.get_gid() == "observed:band"]
        xs = np.concatenate([p.vertices[:, 0] for p in band.get_paths()])
        self.assertGreaterEqual(xs.min(), mass[15] * (1 - 1e-9))
        self.assertFalse(np.any(np.isclose(xs, mass[16])))
        self.assertTrue(np.any(np.isclose(xs, mass[17])))

    def test_observed_series_is_labelled_and_on_z0_panels_only(self):
        axes = self.draw("smf_ladder").figure.axes
        label = " ".join(self.legend_labels(axes[0])[-1].split())
        self.assertEqual(label, plot.OBSERVED_LABEL)
        for index in (0, 2):
            self.assertTrue(any(c.get_gid() == "observed:band" for c in axes[index].collections))
        for index in (1, 3):
            self.assertFalse(
                [a for a in axes[index].get_lines() if str(a.get_gid()).startswith("observed")]
            )
            self.assertFalse(
                [c for c in axes[index].collections if str(c.get_gid()).startswith("observed")]
            )
            self.assertFalse(any("Baldry" in t for t in self.legend_labels(axes[index])))
        # the observed colour belongs to no rung and not to the baryon line
        colours = {c for c, _ in plot.rung_styles(LADDER).values()}
        self.assertNotIn(plot.OBSERVED_COLOR.lower(), colours)
        self.assertNotEqual(plot.OBSERVED_COLOR, plot.BARYON_COLOR)

    def test_rung_looks_are_distinct_and_fixed_by_place(self):
        styles = plot.rung_styles(LADDER)
        for rungs in (SAGE16, SAGE26):
            looks = [styles[r] for r in rungs]
            self.assertEqual(len(set(looks)), len(rungs))
            self.assertEqual(len({c for c, _ in looks}), len(rungs))
            self.assertEqual([s for _, s in looks[:4]], ["-", "--", "-.", "-"])
        self.assertNotIn(":", {s for _, s in styles.values()})
        self.assertGreater(plot.BARYON_LINEWIDTH, plot.RUNG_LINEWIDTH)
        # a missing table changes no other rung's look
        self.product.remove(SAGE16[4], "smf.csv")
        ax = self.draw("smf_ladder").figure.axes[0]
        self.assertEqual(self.line(ax, f"curve:{SAGE16[5]}").get_color(), styles[SAGE16[5]][0])
        self.assertEqual(self.line(ax, f"curve:{SAGE16[5]}").get_linestyle(), "-.")

    def test_legend_is_in_ladder_order_with_short_names(self):
        # The join control follows the rungs in the panels of the join rung's package.
        for ax, curves in zip(
            self.draw("smf_ladder").figure.axes,
            (SAGE16, SAGE16, (*SAGE26, CONTROL), (*SAGE26, CONTROL)),
            strict=True,
        ):
            labels = self.legend_labels(ax)
            self.assertEqual(labels[: len(curves)], [expected_label(r) for r in curves])
            self.assertTrue(labels[len(curves)].startswith("Baryon fraction x halo mass function"))
        axes = self.draw("sfrd_ladder").figure.axes
        self.assertEqual(self.legend_labels(axes[0]), [expected_label(r) for r in SAGE16])
        self.assertEqual(
            self.legend_labels(axes[1]), [expected_label(r) for r in (*SAGE26, CONTROL)]
        )

    def test_legend_sits_outside_the_axes(self):
        for ax in self.draw("smf_ladder").figure.axes:
            anchor = ax.get_legend().get_bbox_to_anchor().transformed(ax.transAxes.inverted())
            self.assertAlmostEqual(anchor.x0, 1.02)

    def test_a_missing_table_leaves_its_curve_out_and_is_named(self):
        self.product.remove(SAGE16[3], "smf.csv")
        self.product.remove(EMPTY, "baryon_hmf.csv")
        self.product.remove(SAGE26[2], "density.csv")
        notes = []
        data = self.product.read(notes.append)
        self.assertIn(f"{BOX}: tables/{BOX}/{SAGE16[3]}/smf.csv: no table", notes)
        smf = plot.figure_smf(data)
        ax = smf.figure.axes[0]
        self.assertEqual(self.legend_labels(ax)[3], "03 star formation (no table)")
        self.assertIn(
            "Baryon fraction x halo mass function (baryon mass) (no table)",
            " ".join(self.legend_labels(ax)).replace("\n", " "),
        )
        self.assertNotIn("curve:" + SAGE16[3], [line.get_gid() for line in ax.get_lines()])
        self.assertNotIn("baryon", [line.get_gid() for line in ax.get_lines()])
        budget = plot.figure_budget(data).figure.axes[1]
        self.assertEqual([t.get_text() for t in budget.get_xticklabels()][2], "02 cgm (no table)")
        hot = self.line(budget, "reservoir:HotGas").get_ydata()
        self.assertTrue(math.isnan(hot[2]))

    def test_missing_observed_table(self):
        (self.product.base / "observed_smf.csv").unlink()
        ax = self.draw("smf_ladder").figure.axes[0]
        self.assertTrue(self.legend_labels(ax)[-1].endswith("(no table)"))
        self.assertFalse([a for a in ax.get_lines() if str(a.get_gid()).startswith("observed")])

    def test_values_outside_the_limits_warn_and_do_not_fail(self):
        big = smf_rows(SAGE16[6], values=[20.0, 0.5, 1e-12])
        self.product.put(SAGE16[6], "smf.csv", plot.SMF_COLUMNS, big)
        status, err, figures = self.command()
        self.assertEqual(status, 0, err)
        self.assertIn(
            f"WARNING: {BOX}: smf_ladder: {SAGE16[6]} (snapshot 63): 2 value(s) outside", err
        )

    def test_a_baryon_line_inside_the_limits_is_not_listed(self):
        status, err, figures = self.command()
        self.assertEqual(status, 0, err)
        self.assertNotIn("Baryon fraction", err)
        self.assertNotIn("Values outside the axes", self.captions_of(figures)["smf_ladder"])
        self.assertEqual(self.draw("smf_ladder").outside, [])

    def test_baryon_line_past_the_x_limit_is_counted_in_every_panel(self):
        # Bins from 1e5 to 2e5 in 1e10 Msun/h are centred near 1.4e15 Msun/h, past the 1e14 limit,
        # so each of the three bins is outside in each of the four panels (two packages by the
        # snapshots 63 and 32); the densities 0.5, 1.0 and 1.5 are inside the vertical limits.
        rows = baryon_rows()
        for row in rows:
            row[2], row[3] = 1e5, 2e5
        self.product.put(EMPTY, "baryon_hmf.csv", plot.BARYON_HMF_COLUMNS, rows)
        status, err, figures = self.command()
        self.assertEqual(status, 0, err)
        label = plot.BARYON_LABEL
        expected = [
            f"plot.py: WARNING: {BOX}: smf_ladder: {label}, {package}, snapshot {snapshot} panel: "
            "3 value(s) outside the axis limits"
            for package in ("sage16", "sage26")
            for snapshot in (63, 32)
        ]
        self.assertEqual([line for line in err.splitlines() if "Baryon" in line], expected)
        smf = self.captions_of(figures)["smf_ladder"]
        block = smf.split("Values outside the axes, so not seen:\n")[1].split("\n\n")[0]
        self.assertEqual(
            block.splitlines(),
            [
                f"- {label}, {package}, snapshot {snapshot} panel: 3 value(s)"
                for package in ("sage16", "sage26")
                for snapshot in (63, 32)
            ],
        )

    def test_baryon_values_above_the_y_limit_are_counted_only_in_their_snapshot(self):
        # One bin of snapshot 63 holds a density of 20, above the limit of 10: it is outside in
        # the two panels of that snapshot and in none of snapshot 32.
        rows = baryon_rows()
        rows[1][5] = 20.0
        self.product.put(EMPTY, "baryon_hmf.csv", plot.BARYON_HMF_COLUMNS, rows)
        result = self.draw("smf_ladder")
        self.assertEqual(
            result.outside,
            [
                (f"{plot.BARYON_LABEL}, sage16, snapshot 63 panel", 1),
                (f"{plot.BARYON_LABEL}, sage26, snapshot 63 panel", 1),
            ],
        )

    def test_axis_limits_do_not_depend_on_the_data(self):
        spoilt = smf_rows(SAGE16[6], values=[5e-12, 7e-12, 1e-11])
        self.product.put(SAGE16[6], "smf.csv", plot.SMF_COLUMNS, spoilt)
        for ax in self.draw("smf_ladder").figure.axes:
            self.assertEqual(ax.get_ylim(), plot.SMF_YLIM)

    def test_agg_backend_and_no_display(self):
        self.assertEqual(matplotlib.get_backend().lower(), "agg")
        self.assertEqual(plot.RC["font.family"], "DejaVu Sans")


class TestCommand(PlotTestCase):
    def test_full_set_is_written(self):
        status, err, figures = self.command()
        self.assertEqual(status, 0, err)
        names = sorted(p.name for p in figures.iterdir())
        expected = sorted(
            [f"{n}_{BOX}.{e}" for n in plot.FIGURES for e in ("png", "pdf")] + ["captions.md"]
        )
        self.assertEqual(names, expected)
        self.assertTrue((figures / f"smf_ladder_{BOX}.png").read_bytes().startswith(b"\x89PNG"))
        self.assertTrue((figures / f"smf_ladder_{BOX}.pdf").read_bytes().startswith(b"%PDF"))

    def test_png_is_drawn_at_200_dpi(self):
        self.assertEqual(DEFAULT_DPI, 200)
        with mock.patch.object(plot, "DPI", DEFAULT_DPI):
            data = self.product.read()
            png = plot.render(plot.figure_sfrd(data).figure, "png")
        self.assertEqual(plot.DPI, 30)
        from PIL import Image

        image = Image.open(io.BytesIO(png))
        self.assertGreater(image.size[0], 2500)
        self.assertAlmostEqual(image.info["dpi"][0], 200, delta=0.1)
        self.assertAlmostEqual(image.info["dpi"][1], 200, delta=0.1)

    def test_second_run_gives_the_same_bytes(self):
        self.assertEqual(self.command(figures="one")[0], 0)
        self.assertEqual(self.command(figures="two")[0], 0)
        for first in (self.tmp / "one").iterdir():
            second = self.tmp / "two" / first.name
            self.assertEqual(first.read_bytes(), second.read_bytes(), first.name)
            if first.suffix == ".pdf":
                self.assertNotIn(b"CreationDate", first.read_bytes())
        for path in (self.tmp / "one").iterdir():
            self.assertNotIn(str(self.tmp).encode(), path.read_bytes(), path.name)

    def test_existing_output_refuses_with_status_2_and_draws_nothing(self):
        figures = self.tmp / "figures"
        figures.mkdir()
        (figures / "captions.md").write_text("mine")
        status, err, _ = self.command()
        self.assertEqual(status, 2)
        self.assertIn("captions.md", err)
        self.assertEqual([p.name for p in figures.iterdir()], ["captions.md"])
        self.assertEqual((figures / "captions.md").read_text(), "mine")
        # a figure file of another box than those selected does not count
        (figures / "captions.md").unlink()
        (figures / "smf_ladder_millennium.png").write_text("other box")
        self.assertEqual(self.command()[0], 0)
        # a second call goes to another figures directory
        self.assertEqual(self.command()[0], 2)
        self.assertEqual(self.command(figures="elsewhere")[0], 0)

    def test_status_1_errors_leave_no_figures_directory(self):
        figures = self.tmp / "figures"
        cases = {
            "box without a rung's directory": ("--box", "millennium"),
            "an unknown box": ("--box", "../etc"),
        }
        for label, args in cases.items():
            with self.subTest(label):
                status, err, _ = self.command(*args)
                self.assertEqual(status, 1, err)
                self.assertFalse(figures.exists())
        self.product.put(RUNGS[2], "shmr.csv", plot.SHMR_COLUMNS, [["x"]])
        status, err, _ = self.command()
        self.assertEqual(status, 1)
        self.assertFalse(figures.exists())

    def test_no_box_to_draw_is_status_1(self):
        shutil.rmtree(self.product.root / "tables")
        (self.product.root / "tables").mkdir()
        status, err, figures = self.command()
        self.assertEqual(status, 1)
        self.assertIn("no box to draw", err)
        self.assertFalse(figures.exists())

    def test_an_error_in_a_later_box_leaves_no_figure_of_an_earlier_one(self):
        other = Product(self.product.root, box="mini-uchuu", rungs=RUNGS[:2])
        other.put(RUNGS[1], "smf.csv", plot.SMF_COLUMNS, [["x"]])
        status, err, figures = self.command()
        self.assertEqual(status, 1, err)
        self.assertFalse(figures.exists())

    def test_default_boxes_and_named_boxes(self):
        Product(self.product.root, box="mini-uchuu", rungs=RUNGS[:2])
        status, _, figures = self.command()
        self.assertEqual(status, 0)
        self.assertTrue((figures / "smf_ladder_mini-uchuu.png").exists())
        self.assertTrue((figures / "smf_ladder_mini-millennium.png").exists())
        status, _, figures = self.command("--box", "mini-uchuu", figures="only")
        self.assertEqual(status, 0)
        self.assertFalse((figures / "smf_ladder_mini-millennium.png").exists())

    def test_missing_table_exits_0_and_is_in_the_caption(self):
        self.product.remove(SAGE16[3], "smf.csv")
        status, err, figures = self.command()
        self.assertEqual(status, 0)
        self.assertIn(f"tables/{BOX}/{SAGE16[3]}/smf.csv: no table", err)
        text = (figures / "captions.md").read_text()
        self.assertIn(f"`tables/{BOX}/{SAGE16[3]}/smf.csv`", text.split("### `shmr_ladder`")[0])
        self.assertIn("No table", text)

    def test_captions(self):
        self.assertEqual(self.command()[0], 0)
        text = (self.tmp / "figures" / "captions.md").read_text()
        sections = caption_sections(text)
        self.assertEqual(sorted(sections), sorted(plot.FIGURES))
        smf = sections["smf_ladder"]
        self.assertIn(BOX, smf)
        self.assertIn("snapshot 63, redshift 0.00", smf)
        self.assertIn("snapshot 32, redshift 2.07", smf)
        self.assertNotIn("2.0700273232431767", text)
        self.assertNotIn("7.272188076468106", text)
        self.assertIn("0.1 dex", smf)
        self.assertIn("baryon fraction (0.17", smf)
        self.assertIn("baryon line in both rows is `sage16-00-empty`'s", smf)
        self.assertIn(f"`tables/{BOX}/{EMPTY}/baryon_hmf.csv`", smf)
        self.assertIn(f"`tables/{BOX}/observed_smf.csv`", smf)
        self.assertIn(f"`{plot.SCRIPT}`", smf)
        self.assertIn("0.2 dex", sections["shmr_ladder"])
        self.assertIn("average over the interval before each snapshot", sections["sfrd_ladder"])
        self.assertIn("Type", sections["shmr_ladder"])
        for body in sections.values():
            self.assertNotIn(str(self.tmp), body)
        self.assertNotRegex(text, r"\d{4}-\d{2}-\d{2}")


class TestCaptionsWarningsAndInputHandling(PlotTestCase):
    """Captions and warnings of values outside the axes, the drawing of broken lines and bars, and
    the command's handling of absent tables and of its arguments."""

    def put_observed(self, rows):
        write(self.product.base / "observed_smf.csv", plot.OBSERVED_COLUMNS, rows)

    def captions(self):
        data = self.product.read()
        results = plot.draw_box(data)
        text = plot.captions_text([(data, results)])
        return text, data, results

    @staticmethod
    def section(text, name):
        return text.split(f"### `{name}`")[1].split("\n### ")[0]

    def test_outside_values_are_listed_in_the_caption_as_the_warning_gives_them(self):
        big = smf_rows(SAGE16[6], values=[20.0, 0.5, 1e-12])
        self.product.put(SAGE16[6], "smf.csv", plot.SMF_COLUMNS, big)
        text, data, results = self.captions()
        smf = self.section(text, "smf_ladder")
        result = [r for r in results if r.name == "smf_ladder"][0]
        self.assertTrue(result.outside)
        pattern = re.compile(rf"WARNING: {BOX}: smf_ladder: (.*): (\d+) value\(s\) outside")
        pairs = [(m.group(1), int(m.group(2))) for m in map(pattern.match, result.warnings)]
        self.assertEqual(pairs, result.outside)
        header = "Values outside the axes, so not seen:"
        self.assertEqual(smf.count(header), 1)
        block = smf.split(header + "\n")[1].split("\n\n")[0]
        self.assertEqual(block.splitlines(), [f"- {c}: {n} value(s)" for c, n in pairs])
        self.assertIn(f"- {SAGE16[6]} (snapshot 63): 2 value(s)", block)
        # just before "Drawn from these tables", with a blank line after it
        self.assertIn(block + "\n\nDrawn from these tables", smf)

    def test_a_figure_without_outside_values_has_no_such_paragraph(self):
        # The synthetic halo masses lie below the halo-mass axis's lower limit, so only
        # `shmr_ladder` has values outside its axes and the paragraph for them.
        text, _, results = self.captions()
        for result in results:
            if result.name != "shmr_ladder":
                self.assertEqual(result.outside, [], result.name)
                self.assertNotIn("Values outside the axes", self.section(text, result.name))
        shmr = [r for r in results if r.name == "shmr_ladder"][0]
        self.assertIn("Values outside the axes", self.section(text, "shmr_ladder"))
        self.assertEqual(len(shmr.outside), len(shmr.warnings))

    def test_the_outside_paragraph_follows_the_no_table_and_nothing_paragraphs(self):
        self.product.remove(SAGE16[2], "smf.csv")
        nothing = smf_rows(SAGE16[4], values=[0.0, 0.0, 0.0])
        self.product.put(SAGE16[4], "smf.csv", plot.SMF_COLUMNS, nothing)
        big = smf_rows(SAGE16[6], values=[20.0, 0.5, 1e-12])
        self.product.put(SAGE16[6], "smf.csv", plot.SMF_COLUMNS, big)
        smf = self.section(self.captions()[0], "smf_ladder")
        order = [
            smf.index("No table, so the curve"),
            smf.index("Nothing to draw"),
            smf.index("Values outside the axes"),
            smf.index("Drawn from these tables"),
        ]
        self.assertEqual(order, sorted(order))

    def test_a_mass_function_just_inside_the_limits_gives_no_warning(self):
        # 1.1 h^3 Mpc^-3 dex^-1 is below the upper limit of 10, and a bin at 10^13.5 Msun/h
        # (10^3.5 in the table's 1e10 Msun/h) is below the limit of 10^14
        rows = smf_rows(SAGE16[6], values=[1.1, 0.5, 1e-3])
        rows[2][2], rows[2][3] = 10**3.45, 10**3.55
        self.product.put(SAGE16[6], "smf.csv", plot.SMF_COLUMNS, rows)
        result = plot.figure_smf(self.product.read())
        self.assertEqual(result.warnings, [])
        self.assertEqual(result.outside, [])

    def test_sfrd_caption_lists_every_snapshot_with_its_redshift(self):
        text, _, _ = self.captions()
        sfrd = self.section(text, "sfrd_ladder")
        for snapshot, z in {63: "0.00", 32: "2.07", 16: "7.27"}.items():
            self.assertIn(f"snapshot {snapshot}, redshift {z}", sfrd)

    def test_smf_caption_says_the_fraction_scales_the_mass(self):
        text, _, _ = self.captions()
        smf = self.section(text, "smf_ladder")
        self.assertIn(
            "each halo placed at the baryon fraction (0.17, as `baryon_hmf.csv` gives it)", smf
        )
        self.assertIn(
            "times its `Mvir`: the fraction scales the mass coordinate and not the density", smf
        )
        ax = self.draw("smf_ladder").figure.axes[0]
        self.assertTrue(
            self.legend_labels(ax)[len(SAGE16)].startswith("Baryon fraction x halo mass function")
        )

    def test_captions_read_properly_when_each_kind_of_table_is_absent(self):
        broken = ("not stated (no table", "no baryon fraction (no table", "(no table), as")
        cases = {
            "baryon_hmf.csv": (
                "smf_ladder",
                "is missing or has no chosen snapshot, so it is not drawn",
            ),
            "observed_smf.csv": ("smf_ladder", "its table is missing, so it is not drawn"),
            "smf.csv": ("smf_ladder", "No `smf.csv` was read, so no bin width is stated."),
            "shmr.csv": ("shmr_ladder", "No `shmr.csv` was read, so no bin width is stated."),
            "density.csv": ("sfrd_ladder", "none, since no `density.csv` was read"),
        }
        for name, (figure, phrase) in cases.items():
            with self.subTest(table=name):
                product = Product(self.tmp / f"p-{name}")
                if name == "observed_smf.csv":
                    (product.base / name).unlink()
                elif name == "baryon_hmf.csv":
                    product.remove(EMPTY, name)
                else:
                    for rung in RUNS:
                        product.remove(rung, name)
                data = product.read()
                text = plot.captions_text([(data, plot.draw_box(data))])
                self.assertIn(phrase, self.section(text, figure))
                for fragment in broken:
                    self.assertNotIn(fragment, text)

    def test_a_lone_range_is_visible(self):
        self.product.put(
            LAST16, "shmr.csv", plot.SHMR_COLUMNS, shmr_rows(LAST16, p16=[1e-3, 0.0, 1e-3])
        )
        ax = self.draw("shmr_ladder").figure.axes[0]
        (bars,) = [c for c in ax.collections if c.get_gid() == f"range:{LAST16}:lone"]
        k = RUNGS.index(LAST16) + 1
        segments = bars.get_segments()
        self.assertEqual(len(segments), 2)
        for (bottom, top), j in zip(segments, (0, 2), strict=True):
            centre = math.sqrt(SHMR_LO[j] * SHMR_HI[j]) * 1e10
            self.assertAlmostEqual(bottom[0] / centre, 1.0)
            self.assertAlmostEqual(top[0] / centre, 1.0)
            self.assertAlmostEqual(bottom[1] / (1e-3 * 1e10), 1.0)
            self.assertAlmostEqual(top[1] / (5e-3 * k * (j + 1) * 1e10), 1.0)
        self.assertGreaterEqual(bars.get_linewidth()[0], 1.0)
        self.assertEqual(bars.get_alpha(), 0.25)

    def test_a_lone_observed_band_interval_is_visible(self):
        rows = observed_rows()
        for i in (16, 18):
            rows[i][3] = 0.0
        self.put_observed(rows)
        ax = self.draw("smf_ladder").figure.axes[0]
        (bars,) = [c for c in ax.collections if c.get_gid() == "observed:band:lone"]
        mass = [1e-3 * (i + 1) * 1e10 for i in range(20)]
        found = {round(seg[0][0] / mass[17], 6) for seg in bars.get_segments()}
        self.assertIn(1.0, found)
        seg = [s for s in bars.get_segments() if abs(s[0][0] / mass[17] - 1) < 1e-9][0]
        self.assertAlmostEqual(seg[0][1], 0.5e-2)
        self.assertAlmostEqual(seg[1][1], 2e-2)

    def test_an_observed_table_with_nothing_to_draw_is_marked_none(self):
        for rows in ([[r[0], 0.0, 0.0, 0.0, 0.0, 0] for r in observed_rows()], []):
            with self.subTest(rows=len(rows)):
                self.put_observed(rows)
                text, data, results = self.captions()
                ax = results[0].figure.axes[0]
                self.assertTrue(self.legend_labels(ax)[-1].endswith("(none)"))
                self.assertIn(
                    "observed series, sage16, snapshot 63 panel", self.section(text, "smf_ladder")
                )

    def test_error_bar_ends_count_in_the_warning(self):
        rows = observed_rows()
        rows[16] = [rows[16][0], 9.9, 0.3, 0.5, 9.95, 10]
        for i in range(15, 20):
            if i != 16:
                rows[i] = [rows[i][0], 1.5e-8, 1.5e-8, 1e-8, 2e-8, 10]
        self.put_observed(rows)
        data = self.product.read()
        warnings = plot.figure_smf(data).warnings
        bars = [w for w in warnings if "observed error bars" in w]
        self.assertEqual(len(bars), 2)
        self.assertTrue(all(": 1 value(s)" in w for w in bars), bars)

    def test_a_suppressed_lower_bar_does_not_count(self):
        rows = observed_rows()
        for i in range(15, 20):
            rows[i] = [rows[i][0], 1.5e-8, 1.5e-8, 1.5e-8, 1.5e-8, 10]
        self.put_observed(rows)
        warnings = plot.figure_smf(self.product.read()).warnings
        self.assertEqual([w for w in warnings if "error bars" in w], [])

    def test_observed_warnings_name_their_panel_and_are_not_repeated(self):
        rows = observed_rows()
        rows[18][1] = 50.0
        self.put_observed(rows)
        warnings = plot.figure_smf(self.product.read()).warnings
        self.assertEqual(len(warnings), len(set(warnings)))
        points = [w for w in warnings if "observed points" in w]
        self.assertEqual(len(points), 2)
        self.assertIn("sage16, snapshot 63 panel", points[0])
        self.assertIn("sage26, snapshot 63 panel", points[1])

    def test_the_observed_label_wraps_without_a_lone_word(self):
        ax = self.draw("smf_ladder").figure.axes[0]
        label = self.legend_labels(ax)[-1]
        self.assertEqual(" ".join(label.split()), plot.OBSERVED_LABEL)
        for line in label.splitlines():
            self.assertGreater(len(line.split()), 1, line)

    def test_a_header_only_baryon_table_has_no_snapshot(self):
        self.product.put(EMPTY, "baryon_hmf.csv", plot.BARYON_HMF_COLUMNS, [])
        notes = []
        data = self.product.read(notes.append)
        self.assertEqual(sum("baryon_hmf.csv: no table for snapshot" in n for n in notes), 2)
        ax = plot.figure_smf(data).figure.axes[0]
        self.assertIn("(no table)", " ".join(self.legend_labels(ax)))
        status, err, figures = self.command()
        self.assertEqual(status, 0, err)
        self.assertIn("is missing or has no chosen snapshot", (figures / "captions.md").read_text())

    def test_a_nan_redshift_is_unreadable(self):
        # One table of one row, so that no other row or table can disagree with the nan.
        only = Product(self.tmp / "only", rungs=(), control=False)
        rows = smf_rows(SAGE16[0], {63: "nan"})[:1]
        only.put(SAGE16[0], "smf.csv", plot.SMF_COLUMNS, rows)
        only.remove(EMPTY, "baryon_hmf.csv")
        with self.assertRaisesRegex(plot.PlotError, "redshift is 'nan'"):
            only.read()
        self.product = only
        status, err, figures = self.command()
        self.assertEqual(status, 1, err)
        self.assertFalse(figures.exists())

    def test_box_takes_several_names_in_either_form(self):
        Product(self.product.root, box="mini-uchuu", rungs=RUNGS[:2])
        for index, args in enumerate(
            (
                ("--box", "mini-uchuu", "mini-millennium"),
                ("--box", "mini-uchuu", "--box", "mini-millennium"),
            )
        ):
            status, err, figures = self.command(*args, figures=f"both{index}")
            self.assertEqual(status, 0, err)
            self.assertTrue((figures / "smf_ladder_mini-uchuu.png").exists())
            self.assertTrue((figures / "smf_ladder_mini-millennium.png").exists())

    def test_a_failed_write_takes_back_only_what_it_made(self):
        figures = self.tmp / "out"
        figures.mkdir()
        (figures / "mine.txt").write_text("keep")
        with self.assertRaises(plot.PlotError):
            plot.write_all(figures, {"a.png": b"1", "b.pdf": b"2", "no/such/dir.md": b"3"})
        self.assertEqual([p.name for p in figures.iterdir()], ["mine.txt"])
        plot.write_all(figures, {"a.png": b"1", "b.pdf": b"2"})
        # a file that already exists is not this call's to remove
        with self.assertRaises(plot.PlotError):
            plot.write_all(figures, {"c.png": b"3", "a.png": b"9"})
        self.assertEqual(sorted(p.name for p in figures.iterdir()), ["a.png", "b.pdf", "mine.txt"])
        self.assertEqual((figures / "a.png").read_bytes(), b"1")


class TestEmptyRung(PlotTestCase):
    """The empty rung, which has the baryon line's table, is the ladder's, not a fixed name."""

    def ladder_with(self, name, old, new):
        """Write a copy of ``ladder.yaml`` with ``old`` replaced by ``new``; return its path."""
        text = (LADDER_DIR / "ladder.yaml").read_text(encoding="utf-8")
        assert text.count(old) == 1, old
        path = self.tmp / name
        path.write_text(text.replace(old, new), encoding="utf-8")
        return path

    def test_the_ladders_empty_rung_is_the_first_of_the_package_of_groups(self):
        self.assertEqual(EMPTY, SAGE16[0])
        self.assertEqual(LADDER.empty_rung, SAGE16[0])

    def test_a_renamed_empty_rung_has_its_baryon_line_drawn_and_named(self):
        path = self.ladder_with("renamed.yaml", "sage16-00-empty", "sage16-00-halos")
        read = plot.read_ladder
        renamed = read(path)
        self.assertEqual(renamed.empty_rung, "sage16-00-halos")
        shutil.move(self.product.base / EMPTY, self.product.base / "sage16-00-halos")
        with mock.patch.object(plot, "read_ladder", lambda: read(path)):
            status, err, figures = self.command()
        self.assertEqual(status, 0, err)
        self.assertNotIn("no table", err)
        smf = self.captions_of(figures)["smf_ladder"]
        self.assertIn("halo mass function of `sage16-00-halos`", smf)
        self.assertIn("`tables/mini-millennium/sage16-00-halos/baryon_hmf.csv`", smf)
        self.assertNotIn("sage16-00-empty", smf)
        data = plot.read_box(self.product.root, renamed, BOX)
        axes = plot.figure_smf(data).figure.axes
        for ax in axes:
            np.testing.assert_allclose(self.line(ax, "baryon").get_ydata(), [0.5, 1.0, 1.5])
            self.assertFalse(any(label.endswith("(no table)") for label in self.legend_labels(ax)))

    def test_a_ladder_without_an_empty_rung_draws_no_baryon_line_and_says_so(self):
        path = self.ladder_with(
            "full.yaml",
            "entries: []",
            "entries: [{phase: pre_timestep, module: sage_prepare_infall_budget}]",
        )
        ladder = plot.read_ladder(path)
        self.assertIsNone(ladder.empty_rung)
        notes = []
        data = plot.read_box(self.product.root, ladder, BOX, notes.append)
        self.assertIn(
            f"{BOX}: baryon_hmf.csv: the ladder has no empty rung, so there is no such table", notes
        )
        result = plot.figure_smf(data)
        for ax in result.figure.axes:
            self.assertNotIn("baryon", [line.get_gid() for line in ax.get_lines()])
            self.assertIn("(no table)", " ".join(self.legend_labels(ax)))
        results = plot.draw_box(data)
        text = plot.captions_text([(data, results)])
        smf = text.split("### `smf_ladder`")[1].split("\n### ")[0]
        self.assertIn("The ladder has no empty rung", smf)
        self.assertIn("- `baryon_hmf.csv`: the ladder has no empty rung", smf)
        self.assertEqual(results[0].outside, [])
        with mock.patch.object(plot, "read_ladder", lambda: ladder):
            status, err, figures = self.command()
        self.assertEqual(status, 0, err)
        self.assertTrue((figures / f"smf_ladder_{BOX}.png").exists())

    def test_a_switch_packages_first_rung_without_entries_is_not_empty(self):
        # sage26 is a package of switches, whose rungs have no entries to list: not an empty rung.
        path = self.ladder_with(
            "switch.yaml",
            "      - name: sage26-00-join\n",
            "      - name: sage26-00-join\n        entries: []\n",
        )
        self.assertEqual(plot.read_ladder(path).empty_rung, SAGE16[0])

    def test_a_ladder_with_two_empty_rungs_is_refused(self):
        path = self.ladder_with(
            "two.yaml",
            "  sage26:\n",
            "  sage27:\n    rungs:\n      - name: sage27-00-empty\n        entries: []\n\n  sage26:\n",
        )
        # A ladder of three packages has no join control.
        text = path.read_text(encoding="utf-8")
        start = text.index("join_control:\n")
        end = text.index("\npackages:\n", start) + 1
        path.write_text(text[:start] + text[end:], encoding="utf-8")
        with self.assertRaisesRegex(plot.PlotError, "more than one empty rung"):
            plot.read_ladder(path)


class TestCoincidentCurves(PlotTestCase):
    """Rungs whose drawn series equal an earlier rung's exactly are marked and listed.

    In the fixture every rung's tables differ from every other's, so a coincidence is made by
    giving a rung a copy of an earlier rung's table. ``COPY`` and ``LATER_COPY`` are exact copies of
    ``EARLIER``'s table, and ``ONE_OFF`` is a copy that differs in one value of snapshot 63.
    """

    EARLIER, COPY, ONE_OFF, LATER_COPY, SHIFTED = SAGE16[1:6]
    HEADER = "Curves that coincide exactly with an earlier one, so not seen separately:"
    BUDGET_HEADER = "Rungs whose densities equal an earlier rung's exactly:"

    def copy_table(self, name, targets=(COPY, ONE_OFF, LATER_COPY)):
        for target in targets:
            shutil.copyfile(
                self.product.base / self.EARLIER / name, self.product.base / target / name
            )

    def edit(self, rung, name, change):
        """Apply ``change`` to the rows of a table, header first, and write it back."""
        path = self.product.base / rung / name
        with open(path, newline="", encoding="utf-8") as handle:
            rows = list(csv.reader(handle))
        change(rows)
        write(path, rows[0], rows[1:])

    def listed(self, figures, name):
        """Return the lines of the coincidence list of a figure's caption section."""
        section = self.captions_of(figures)[name]
        header = self.BUDGET_HEADER if name == "budget_ladder" else self.HEADER
        if header not in section:
            return []
        return section.split(header + "\n")[1].split("\n\n")[0].splitlines()

    def marked(self, rung, earlier=None):
        earlier = earlier or self.EARLIER
        return f"{expected_label(rung)} (= {expected_label(earlier)})"

    def test_mass_function_copies_are_marked_and_listed_per_panel(self):
        self.copy_table("smf.csv", (self.COPY, self.ONE_OFF, self.LATER_COPY, self.SHIFTED))
        # Row 2 is snapshot 63, bin 1 (column 8 is the number density): the next float above it,
        # so that only an exact comparison tells the series apart.
        self.edit(
            self.ONE_OFF,
            "smf.csv",
            lambda rows: rows[2].__setitem__(8, repr(float(np.nextafter(float(rows[2][8]), 1.0)))),
        )

        def shift(rows):
            for row in rows[1:]:
                row[2], row[3] = str(float(row[2]) * 1.01), str(float(row[3]) * 1.01)

        # The same densities in bins moved by 1 per cent are not the same series: x differs.
        self.edit(self.SHIFTED, "smf.csv", shift)
        status, err, figures = self.command()
        self.assertEqual(status, 0, err)
        earlier = self.EARLIER
        self.assertEqual(
            self.listed(figures, "smf_ladder"),
            [
                f"- {self.COPY} (snapshot 63) lies on {earlier}",
                f"- {self.LATER_COPY} (snapshot 63) lies on {earlier}",
                f"- {self.COPY} (snapshot 32) lies on {earlier}",
                f"- {self.ONE_OFF} (snapshot 32) lies on {earlier}",
                f"- {self.LATER_COPY} (snapshot 32) lies on {earlier}",
            ],
        )
        axes = self.draw("smf_ladder").figure.axes
        z0 = self.legend_labels(axes[0])
        self.assertEqual(z0[SAGE16.index(earlier)], expected_label(earlier))
        self.assertEqual(z0[SAGE16.index(self.COPY)], self.marked(self.COPY))
        self.assertEqual(z0[SAGE16.index(self.ONE_OFF)], expected_label(self.ONE_OFF))
        self.assertEqual(z0[SAGE16.index(self.LATER_COPY)], self.marked(self.LATER_COPY))
        self.assertEqual(z0[SAGE16.index(self.SHIFTED)], expected_label(self.SHIFTED))
        z_high = self.legend_labels(axes[1])
        self.assertEqual(z_high[SAGE16.index(self.ONE_OFF)], self.marked(self.ONE_OFF))
        self.assertEqual(z_high[SAGE16.index(self.SHIFTED)], expected_label(self.SHIFTED))
        # The other package's panels have no coincidence.
        for ax in axes[2:]:
            self.assertEqual(
                self.legend_labels(ax)[: len(SAGE26)], [expected_label(r) for r in SAGE26]
            )

    def test_stellar_to_halo_copies_are_marked_and_listed_per_panel(self):
        self.copy_table("shmr.csv")
        # Row 2 is snapshot 63, bin 1 (column 6 is the median).
        self.edit(self.ONE_OFF, "shmr.csv", lambda rows: rows[2].__setitem__(6, "0.5"))
        status, err, figures = self.command()
        self.assertEqual(status, 0, err)
        earlier = self.EARLIER
        self.assertEqual(
            self.listed(figures, "shmr_ladder"),
            [
                f"- {self.COPY} (snapshot 63) lies on {earlier}",
                f"- {self.LATER_COPY} (snapshot 63) lies on {earlier}",
                f"- {self.COPY} (snapshot 32) lies on {earlier}",
                f"- {self.ONE_OFF} (snapshot 32) lies on {earlier}",
                f"- {self.LATER_COPY} (snapshot 32) lies on {earlier}",
            ],
        )
        axes = self.draw("shmr_ladder").figure.axes
        z0 = self.legend_labels(axes[0])
        self.assertEqual(z0[SAGE16.index(self.COPY)], self.marked(self.COPY))
        self.assertEqual(z0[SAGE16.index(self.ONE_OFF)], expected_label(self.ONE_OFF))
        self.assertEqual(
            self.legend_labels(axes[1])[SAGE16.index(self.ONE_OFF)], self.marked(self.ONE_OFF)
        )

    def test_star_formation_rate_density_copies_are_marked_and_listed(self):
        self.copy_table("density.csv")
        # Row 1 is snapshot 63's star formation rate, so the whole line of ONE_OFF differs.
        self.edit(self.ONE_OFF, "density.csv", lambda rows: rows[1].__setitem__(4, "0.77"))
        status, err, figures = self.command()
        self.assertEqual(status, 0, err)
        self.assertEqual(
            self.listed(figures, "sfrd_ladder"),
            [
                f"- {self.COPY} (sage16) lies on {self.EARLIER}",
                f"- {self.LATER_COPY} (sage16) lies on {self.EARLIER}",
            ],
        )
        labels = self.legend_labels(self.draw("sfrd_ladder").figure.axes[0])
        self.assertEqual(labels[SAGE16.index(self.COPY)], self.marked(self.COPY))
        self.assertEqual(labels[SAGE16.index(self.ONE_OFF)], expected_label(self.ONE_OFF))
        self.assertEqual(labels[SAGE16.index(self.LATER_COPY)], self.marked(self.LATER_COPY))

    def test_reservoir_density_copies_are_marked_on_the_rung_axis_and_listed(self):
        self.copy_table("density.csv")
        # Row 2 is snapshot 63's HotGas, so ONE_OFF's densities at z = 0 differ in one reservoir.
        self.edit(self.ONE_OFF, "density.csv", lambda rows: rows[2].__setitem__(4, "0.77"))
        status, err, figures = self.command()
        self.assertEqual(status, 0, err)
        self.assertEqual(
            self.listed(figures, "budget_ladder"),
            [
                f"- {self.COPY} (sage16) equals {self.EARLIER}",
                f"- {self.LATER_COPY} (sage16) equals {self.EARLIER}",
            ],
        )
        # Each rung is a place of its own on the axis, so the figure does not say they coincide.
        self.assertNotIn(self.HEADER, self.captions_of(figures)["budget_ladder"])
        self.assertNotIn("lies on", self.captions_of(figures)["budget_ladder"])
        ticks = [t.get_text() for t in self.draw("budget_ladder").figure.axes[0].get_xticklabels()]
        self.assertEqual(ticks[SAGE16.index(self.EARLIER)], expected_label(self.EARLIER))
        self.assertEqual(ticks[SAGE16.index(self.COPY)], self.marked(self.COPY))
        self.assertEqual(ticks[SAGE16.index(self.ONE_OFF)], expected_label(self.ONE_OFF))
        self.assertEqual(ticks[SAGE16.index(self.LATER_COPY)], self.marked(self.LATER_COPY))

    def test_reservoir_densities_equal_only_as_tabled_in_the_budget(self):
        # At z = 0 (snapshot 63, rows 2 to 7 of the table) the last reservoir, BlackHoleMass, is
        # row 7. EARLIER and LATER_COPY have no value for it, ONE_OFF has a nan, COPY has zero,
        # and the other densities are the same. A zero is a value; a nan and an absence are not.
        def black_hole_row(rows):
            self.assertEqual(rows[7][2], "BlackHoleMass")
            return rows[7]

        def drop(rows):
            black_hole_row(rows)
            del rows[7]

        self.copy_table("density.csv")
        self.edit(self.EARLIER, "density.csv", drop)
        self.edit(self.LATER_COPY, "density.csv", drop)
        self.edit(self.COPY, "density.csv", lambda rows: black_hole_row(rows).__setitem__(4, "0.0"))
        self.edit(
            self.ONE_OFF, "density.csv", lambda rows: black_hole_row(rows).__setitem__(4, "nan")
        )
        status, err, figures = self.command()
        self.assertEqual(status, 0, err)
        self.assertEqual(
            self.listed(figures, "budget_ladder"),
            [
                f"- {self.ONE_OFF} (sage16) equals {self.EARLIER}",
                f"- {self.LATER_COPY} (sage16) equals {self.EARLIER}",
            ],
        )
        ticks = [t.get_text() for t in self.draw("budget_ladder").figure.axes[0].get_xticklabels()]
        self.assertEqual(ticks[SAGE16.index(self.COPY)], expected_label(self.COPY))
        self.assertEqual(ticks[SAGE16.index(self.ONE_OFF)], self.marked(self.ONE_OFF))
        self.assertEqual(ticks[SAGE16.index(self.LATER_COPY)], self.marked(self.LATER_COPY))

    def test_a_curve_equal_to_another_packages_is_not_coincident(self):
        # The panels are by package: a sage26 curve on top of a sage16 one is in another panel.
        shutil.copyfile(
            self.product.base / self.EARLIER / "smf.csv", self.product.base / SAGE26[0] / "smf.csv"
        )
        result = self.draw("smf_ladder")
        self.assertEqual(result.coincide, [])
        for ax in result.figure.axes:
            self.assertFalse(any("(=" in label for label in self.legend_labels(ax)))

    def test_rungs_with_nothing_to_draw_or_no_table_are_not_coincident(self):
        zero = smf_rows(self.EARLIER, values=[0.0, 0.0, 0.0])
        for rung in (self.EARLIER, self.COPY):
            self.product.put(rung, "smf.csv", plot.SMF_COLUMNS, zero)
        self.product.remove(self.ONE_OFF, "smf.csv")
        self.product.remove(self.LATER_COPY, "smf.csv")
        result = self.draw("smf_ladder")
        self.assertEqual(result.coincide, [])
        labels = self.legend_labels(result.figure.axes[0])
        self.assertEqual(labels[SAGE16.index(self.COPY)], f"{expected_label(self.COPY)} (none)")
        self.assertEqual(
            labels[SAGE16.index(self.ONE_OFF)], f"{expected_label(self.ONE_OFF)} (no table)"
        )

    def test_undrawn_values_do_not_tell_drawn_curves_apart(self):
        # EARLIER's bin 1 is zero, and so is undrawn; LATER_COPY's is nan, with other bin edges.
        # Both draw the same points of bins 0 and 2 with a break between them.
        def hole(rows):
            for row in rows[2::3]:
                row[8] = "0.0"

        def other_hole(rows):
            for row in rows[2::3]:
                row[2], row[3], row[8] = str(float(row[2]) * 1.5), str(float(row[3]) * 1.5), "nan"

        self.copy_table("smf.csv", (self.LATER_COPY,))
        self.edit(self.EARLIER, "smf.csv", hole)
        self.edit(self.LATER_COPY, "smf.csv", other_hole)
        self.assertEqual(
            self.draw("smf_ladder").coincide,
            [
                (f"{self.LATER_COPY} (snapshot 63)", self.EARLIER),
                (f"{self.LATER_COPY} (snapshot 32)", self.EARLIER),
            ],
        )

    def test_an_undrawn_extra_bin_does_not_tell_drawn_curves_apart(self):
        # COPY has a fourth bin above the others in each snapshot, its value zero: not drawn.
        def add_tail(rows):
            body = rows[1:]
            del rows[1:]
            for i, row in enumerate(body):
                rows.append(row)
                if i % 3 == 2:
                    tail = [row[0], row[1], row[3], str(float(row[3]) * 10**0.1), *row[4:8], "0.0"]
                    rows.append(tail)

        self.copy_table("smf.csv", (self.COPY,))
        self.edit(self.COPY, "smf.csv", add_tail)
        self.assertEqual(
            self.draw("smf_ladder").coincide,
            [
                (f"{self.COPY} (snapshot 63)", self.EARLIER),
                (f"{self.COPY} (snapshot 32)", self.EARLIER),
            ],
        )

    def test_a_break_in_another_place_is_not_a_coincidence(self):
        # Both draw bins 0 and 2 with the same values. EARLIER's bin 1 is zero, so its line breaks
        # between them; COPY has no bin 1 at all, so its line runs straight from bin 0 to bin 2.
        # LATER_COPY is EARLIER's table again, and the only one that lies on it.
        def hole(rows):
            for row in rows[2::3]:
                row[8] = "0.0"

        def drop_middle(rows):
            rows[:] = [row for i, row in enumerate(rows) if i == 0 or (i - 1) % 3 != 1]

        self.copy_table("smf.csv", (self.COPY, self.LATER_COPY))
        for rung in (self.EARLIER, self.COPY, self.LATER_COPY):
            self.edit(rung, "smf.csv", hole)
        self.edit(self.COPY, "smf.csv", drop_middle)
        result = self.draw("smf_ladder")
        self.assertEqual(
            result.coincide,
            [
                (f"{self.LATER_COPY} (snapshot 63)", self.EARLIER),
                (f"{self.LATER_COPY} (snapshot 32)", self.EARLIER),
            ],
        )
        line = self.line(result.figure.axes[0], f"curve:{self.COPY}")
        self.assertFalse(np.any(np.isnan(line.get_ydata())))
        line = self.line(result.figure.axes[0], f"curve:{self.EARLIER}")
        self.assertTrue(np.isnan(line.get_ydata()[1]))

    def test_the_list_precedes_the_values_outside_the_axes(self):
        self.copy_table("smf.csv", (self.COPY,))
        big = smf_rows(SAGE16[6], values=[20.0, 0.5, 1e-12])
        self.product.put(SAGE16[6], "smf.csv", plot.SMF_COLUMNS, big)
        status, err, figures = self.command()
        self.assertEqual(status, 0, err)
        smf = self.captions_of(figures)["smf_ladder"]
        order = [
            smf.index(self.HEADER),
            smf.index("Values outside the axes, so not seen:"),
            smf.index("Drawn from these tables"),
        ]
        self.assertEqual(order, sorted(order))

    def test_a_product_without_coincidence_has_no_such_paragraph_or_mark(self):
        status, err, figures = self.command()
        self.assertEqual(status, 0, err)
        for name in plot.FIGURES:
            self.assertNotIn("coincide", self.captions_of(figures)[name])
        for result in plot.draw_box(self.product.read()):
            self.assertEqual(result.coincide, [])
            for ax in result.figure.axes:
                self.assertFalse(any("(=" in t for t in self.legend_labels(ax)))


class TestJoinControl(PlotTestCase):
    """The join control: drawn beside the join rung in its package's panels of the three figures
    of curves, in a look of its own, named in their captions, and never in ``budget_ladder``."""

    CURVES = {"smf_ladder": (2, 3), "shmr_ladder": (2, 3), "sfrd_ladder": (1,)}
    """The figures that draw the control, with the indices of the join rung's package's panels."""
    TABLES = {"smf_ladder": "smf.csv", "shmr_ladder": "shmr.csv", "sfrd_ladder": "density.csv"}
    SENTENCE = (
        f"is the join control, `{CONTROL}`, which is not a rung: the join rung, `{JOIN}`, with "
        "`FeedbackReheatingEpsilon` and `ReIncorporationFactor` at `sage16`'s shipped values for "
        "the box and `RadioModeEfficiency` at `sage16`'s shipped value times the box's `hubble_h`."
    )

    def captions(self, data=None):
        data = data or self.product.read()
        text = plot.captions_text([(data, plot.draw_box(data))])
        return caption_sections(text)

    def control_lines(self, ax):
        return [
            line for line in ax.get_lines() if str(line.get_gid()).startswith(f"curve:{CONTROL}")
        ]

    def test_the_ladder_names_the_control_and_its_join_rung(self):
        self.assertEqual(CONTROL, "sage26-00-join-control")
        self.assertEqual(JOIN, SAGE26[0])
        self.assertNotIn(CONTROL, RUNGS)
        self.assertEqual(LADDER.join_control.package, "sage16")
        self.assertEqual(
            LADDER.join_control.parameters,
            {
                "FeedbackReheatingEpsilon": "shipped",
                "ReIncorporationFactor": "shipped",
                "RadioModeEfficiency": "shipped_times_hubble_h",
            },
        )
        self.assertEqual(tuple(plot.JOIN_CONTROL_RULE_WORDS), generate.JOIN_CONTROL_RULES)

    def test_the_control_is_drawn_in_the_join_rungs_panels_of_three_figures(self):
        data = self.product.read()
        for name, panels in self.CURVES.items():
            axes = plot.BUILDERS[name](data).figure.axes
            for index, ax in enumerate(axes):
                with self.subTest(figure=name, panel=index):
                    lines = self.control_lines(ax)
                    labels = self.legend_labels(ax)
                    if index in panels:
                        self.assertEqual([line.get_gid() for line in lines], [f"curve:{CONTROL}"])
                        self.assertEqual(labels.count("00 join control"), 1)
                        self.assertEqual(labels[len(SAGE26)], "00 join control")
                    else:
                        self.assertEqual(lines, [])
                        self.assertNotIn("00 join control", labels)

    def test_the_control_is_drawn_as_its_table_gives_it(self):
        k = RUNS.index(CONTROL) + 1
        smf = self.line(self.draw("smf_ladder").figure.axes[2], f"curve:{CONTROL}")
        np.testing.assert_allclose(
            smf.get_xdata(),
            [math.sqrt(lo * hi) * 1e10 for lo, hi in zip(SMF_LO, SMF_HI, strict=True)],
        )
        np.testing.assert_allclose(smf.get_ydata(), [density(CONTROL, j) for j in range(3)])
        shmr = self.line(self.draw("shmr_ladder").figure.axes[3], f"curve:{CONTROL}")
        np.testing.assert_allclose(shmr.get_ydata(), [2e-3 * k * (j + 1) * 1e10 for j in range(3)])
        sfrd = self.line(self.draw("sfrd_ladder").figure.axes[1], f"curve:{CONTROL}")
        np.testing.assert_allclose(sfrd.get_xdata(), [0.0, 2.0700273232431767, 7.272188076468106])
        np.testing.assert_allclose(sfrd.get_ydata(), [0.1 * k * i for i in (1, 2, 3)])
        # The shaded range stays the last rung's alone.
        ax = self.draw("shmr_ladder").figure.axes[2]
        ranges = [c.get_gid() for c in ax.collections if str(c.get_gid()).startswith("range:")]
        self.assertEqual(ranges, [f"range:{LAST26}"])

    def test_the_controls_look_is_its_own(self):
        styles = plot.rung_styles(LADDER)
        colours = {colour for colour, _ in styles.values()}
        self.assertNotIn(plot.JOIN_CONTROL_COLOR.lower(), colours)
        self.assertNotIn(
            plot.JOIN_CONTROL_COLOR.lower(),
            {plot.BARYON_COLOR.lower(), plot.OBSERVED_COLOR.lower(), to_hex(plot.BARYON_COLOR)},
        )
        self.assertNotIn(
            plot.JOIN_CONTROL_LINESTYLE, (*plot.RUNG_LINESTYLES, plot.BARYON_LINESTYLE)
        )
        self.assertNotIn(plot.JOIN_CONTROL_MARKER, (None, "", "o"))
        data = self.product.read()
        for name, panels in self.CURVES.items():
            result = plot.BUILDERS[name](data)
            for index in panels:
                ax = result.figure.axes[index]
                with self.subTest(figure=name, panel=index):
                    line = self.line(ax, f"curve:{CONTROL}")
                    self.assertEqual(line.get_color(), plot.JOIN_CONTROL_COLOR)
                    self.assertEqual(line.get_marker(), plot.JOIN_CONTROL_MARKER)
                    self.assertEqual(line.get_linewidth(), plot.JOIN_CONTROL_LINEWIDTH)
                    # No rung's curve in the panel has the control's look.
                    for other in ax.get_lines():
                        if other.get_gid() == f"curve:{CONTROL}":
                            continue
                        self.assertFalse(
                            other.get_color() == line.get_color()
                            and other.get_marker() == line.get_marker(),
                            other.get_gid(),
                        )
                    handle = ax.get_legend().legend_handles[len(SAGE26)]
                    self.assertEqual(handle.get_color(), plot.JOIN_CONTROL_COLOR)
                    self.assertEqual(handle.get_marker(), plot.JOIN_CONTROL_MARKER)

    def test_the_budget_draws_no_control(self):
        result = self.draw("budget_ladder")
        for ax, rungs in zip(result.figure.axes, (SAGE16, SAGE26), strict=True):
            self.assertEqual(self.control_lines(ax), [])
            ticks = [t.get_text() for t in ax.get_xticklabels()]
            self.assertEqual(ticks, [expected_label(r) for r in rungs])
            self.assertEqual(len(self.line(ax, "reservoir:HotGas").get_xdata()), len(rungs))
        self.assertFalse([path for path in result.sources if CONTROL in path])
        self.assertNotIn(CONTROL, self.captions()["budget_ladder"])

    def test_each_caption_of_the_three_figures_names_the_control(self):
        status, err, figures = self.command()
        self.assertEqual(status, 0, err)
        sections = self.captions_of(figures)
        for name, table in self.TABLES.items():
            with self.subTest(figure=name):
                body = sections[name]
                self.assertIn(self.SENTENCE, body)
                self.assertIn(f"The {plot.JOIN_CONTROL_LOOK} in the panel", body)
                self.assertIn("of `sage26` is the join control", body)
                self.assertIn(f"- `tables/{BOX}/{CONTROL}/{table}`", body)
                self.assertNotIn("missing, so it is not drawn and is marked", body)
                self.assertNotIn("  ", body)
        self.assertNotIn(CONTROL, sections["budget_ladder"])

    def test_the_captions_word_the_ladders_rules(self):
        one = dataclasses.replace(
            LADDER.join_control, parameters={"RadioModeEfficiency": "shipped_times_hubble_h"}
        )
        ladder = dataclasses.replace(LADDER, join_control=one)
        data = plot.read_box(self.product.root, ladder, BOX)
        body = self.captions(data)["sfrd_ladder"]
        self.assertIn(
            f"the join rung, `{JOIN}`, with `RadioModeEfficiency` at `sage16`'s shipped value "
            "times the box's `hubble_h`.",
            body,
        )
        self.assertNotIn("FeedbackReheatingEpsilon", body)

    def test_a_product_without_the_controls_tables_draws_and_says_so(self):
        shutil.move(self.product.base / CONTROL, self.tmp / "set-aside")
        status, err, figures = self.command()
        self.assertEqual(status, 0, err)
        sections = self.captions_of(figures)
        for name, table in self.TABLES.items():
            with self.subTest(figure=name):
                body = sections[name]
                self.assertIn(self.SENTENCE, body)
                self.assertIn(
                    f"The join control's `{table}` is missing, so it is not drawn and is marked "
                    "`(no table)`.",
                    body,
                )
                self.assertIn(f"- `tables/{BOX}/{CONTROL}/{table}`\n", body.split("Drawn")[0])
                self.assertIn(f"tables/{BOX}/{CONTROL}/{table}: no table", err)
        self.assertNotIn(CONTROL, sections["budget_ladder"])
        data = self.product.read()
        for name, panels in self.CURVES.items():
            axes = plot.BUILDERS[name](data).figure.axes
            for index in panels:
                self.assertEqual(self.control_lines(axes[index]), [])
                self.assertIn("00 join control (no table)", self.legend_labels(axes[index]))

    def test_a_control_table_without_a_chosen_snapshot_is_left_out_of_that_panel(self):
        only = {63: SNAPSHOTS[63], 16: SNAPSHOTS[16]}
        self.product.put(CONTROL, "smf.csv", plot.SMF_COLUMNS, smf_rows(CONTROL, only))
        self.product.put(CONTROL, "density.csv", plot.DENSITY_COLUMNS, density_rows(CONTROL, only))
        data = self.product.read()
        missing = [item for item in data.absent if CONTROL in item.path]
        self.assertEqual(
            missing, [plot.Absent(f"tables/{BOX}/{CONTROL}/smf.csv", ("smf_ladder",), 32)]
        )
        axes = plot.figure_smf(data).figure.axes
        self.assertEqual(len(self.control_lines(axes[2])), 1)
        self.assertEqual(self.control_lines(axes[3]), [])
        self.assertIn("00 join control (no table)", self.legend_labels(axes[3]))
        # sfrd_ladder draws every snapshot the table has, as for a rung.
        sfrd = self.line(plot.figure_sfrd(data).figure.axes[1], f"curve:{CONTROL}")
        np.testing.assert_allclose(sfrd.get_xdata(), [0.0, 7.272188076468106])

    def test_a_ladder_without_a_join_control_draws_none(self):
        ladder = dataclasses.replace(LADDER, join_control=None)
        data = plot.read_box(self.product.root, ladder, BOX)
        self.assertFalse([key for key in data.tables if key[0] == CONTROL])
        for result in plot.draw_box(data):
            for ax in result.figure.axes:
                self.assertEqual(self.control_lines(ax), [])
                self.assertFalse(any("control" in label for label in self.legend_labels(ax)))
        for name, body in self.captions(data).items():
            self.assertNotIn("join control", body, name)
            self.assertNotIn("  ", body, name)

    def test_a_ladder_file_without_join_control_reads_as_none(self):
        text = (LADDER_DIR / "ladder.yaml").read_text(encoding="utf-8")
        start = text.index("join_control:\n")
        end = text.index("\npackages:\n", start) + 1
        path = self.tmp / "no-control.yaml"
        path.write_text(text[:start] + text[end:], encoding="utf-8")
        ladder = plot.read_ladder(path)
        self.assertIsNone(ladder.join_control)
        self.assertEqual(ladder.packages, LADDER.packages)

    def test_a_control_that_lies_on_a_rung_is_marked_and_listed(self):
        for name in ("smf.csv", "density.csv"):
            shutil.copyfile(self.product.base / JOIN / name, self.product.base / CONTROL / name)
        smf = self.draw("smf_ladder")
        self.assertEqual(
            smf.coincide,
            [(f"{CONTROL} (snapshot 63)", JOIN), (f"{CONTROL} (snapshot 32)", JOIN)],
        )
        labels = self.legend_labels(smf.figure.axes[2])
        self.assertEqual(labels[len(SAGE26)], "00 join control (= 00 join)")
        sfrd = self.draw("sfrd_ladder")
        self.assertEqual(sfrd.coincide, [(f"{CONTROL} (sage26)", JOIN)])
        self.assertEqual(self.draw("shmr_ladder").coincide, [])

    def test_the_controls_directory_alone_gives_a_box_nothing_to_draw(self):
        base = self.product.root / "tables" / "mini-uchuu" / CONTROL
        write(base / "smf.csv", plot.SMF_COLUMNS, smf_rows(CONTROL))
        write(base / "shmr.csv", plot.SHMR_COLUMNS, shmr_rows(CONTROL))
        write(base / "density.csv", plot.DENSITY_COLUMNS, density_rows(CONTROL))
        status, err, figures = self.command("--box", "mini-uchuu")
        self.assertEqual(status, 1, err)
        self.assertIn("no directory of any rung", err)
        self.assertFalse(figures.exists())


if __name__ == "__main__":
    unittest.main()
