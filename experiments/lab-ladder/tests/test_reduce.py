"""Tests of the ladder's reducer command and of its schema document.

The end-to-end tests run the command itself, in its own processes, on a synthetic run tree that has
the whole boxes' file ranges and sizes. The other tests call it in this process on a two-file box,
so that a full grid of runs stays cheap. The galaxies are those of ``test_ladder_tables.py``, whose
comments work out the binned values; the values that depend on the real boxes are worked out here.

Run with ``python -m unittest discover -s experiments/lab-ladder/tests``.
"""

import contextlib
import csv
import errno
import io
import json
import math
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import unittest
import weakref
from pathlib import Path
from unittest import mock

import h5py
import yaml

LADDER_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(LADDER_DIR))
sys.path.insert(0, str(LADDER_DIR / "tests"))

import generate  # noqa: E402
import ladder_tables as lt  # noqa: E402
import reduce  # noqa: E402
import test_ladder_tables as synthetic  # noqa: E402

# The ladder's boxes and rungs, read from its file here so that no list in this module can differ
# from it. The rungs the tests single out are those at these places in their packages.
LADDER = yaml.safe_load((LADDER_DIR / "ladder.yaml").read_text(encoding="utf-8"))
BOXES = tuple(LADDER["boxes"])
SAGE16 = tuple(rung["name"] for rung in LADDER["packages"]["sage16"]["rungs"])
SAGE26 = tuple(rung["name"] for rung in LADDER["packages"]["sage26"]["rungs"])
EMPTY, STARS, RADIO, JOIN = SAGE16[0], SAGE16[3], SAGE16[-1], SAGE26[0]

EVERY_RUNG = ["smf.csv", "shmr.csv", "reservoirs.csv", "density.csv", "counts.csv"]
EMPTY_RUNG = ["smf.csv", "baryon_hmf.csv", "shmr.csv", "reservoirs.csv", "density.csv"]
EMPTY_RUNG.append("counts.csv")
JOIN_TABLES = ["join_match.csv", "join_match_bins.csv"]

# The whole boxes: files, side in Mpc/h, h.
WHOLE = {"mini-millennium": (8, 62.5, 0.73), "mini-uchuu": (128, 400.0, 0.6774)}

COMMIT = "0123456789abcdef0123456789abcdef01234567"
BARYONS = ("StellarMass", "HotGas", "ColdGas", "EjectedGas", "ICS", "BlackHoleMass", "CGMgas")


def full_grid():
    """Every (box, run, table) of the product's grid, in the order its tables list them."""
    grid = []
    for box in BOXES:
        for rung in (*SAGE16, *SAGE26):
            grid += [(box, rung, name) for name in (EMPTY_RUNG if rung == EMPTY else EVERY_RUNG)]
        grid += [(box, "join", name) for name in JOIN_TABLES]
        grid.append((box, "observed", "observed_smf.csv"))
    return grid


def run_record(box, name, **changes):
    """A sound ``run.json`` with the keys a driver may add beside the pinned ones."""
    record = {
        "name": name,
        "box": box,
        "package": name[:6],
        "state": "complete",
        "wall_seconds": 12.3,
        "peak_memory_gb": 0.1 + 0.2,
        "concurrent_at_start": 1,
        "concurrent_max": 3,
        "machine": socket.gethostname(),
        "commit": COMMIT,
        "version": "v1.7.3",
        "started": "2026-12-15T06:18:42Z",
        "command": "/somewhere/mimic run.yaml",
    }
    record.update(changes)
    return record


def write_record(directory, record):
    """Write ``record`` as a run directory's ``run.json``."""
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "run.json").write_text(json.dumps(record), encoding="utf-8")


def rows_of(path):
    """A table's rows as dicts of text."""
    with open(path, encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def header_of(path):
    """A table's column names."""
    return path.read_text(encoding="utf-8").splitlines()[0].split(",")


def contents(product):
    """Every file under a product directory: {relative path: bytes}."""
    files = (path for path in product.rglob("*") if path.is_file())
    return {path.relative_to(product).as_posix(): path.read_bytes() for path in files}


class FakeProcess:
    """A stand-in for ``subprocess.Popen`` that runs the command in this process at once."""

    def __init__(self, command):
        self.returncode = reduce.main(command[2:])

    def poll(self):
        """Return the exit status, known from the start."""
        return self.returncode


class ReduceCase(unittest.TestCase):
    """A test case with a temporary run tree and product directory."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.runs = self.tmp / "runs"
        self.runs.mkdir()
        self.product = self.tmp / "product"

    def add_run(self, name, galaxies=None, box="mini-millennium", **record):
        """Write a run of the two-file box and return its directory."""
        directory = self.runs / box / name
        write_record(directory, run_record(box, name, **record))
        synthetic.write_run(directory / "output", galaxies, name[:6])
        return directory

    def small_box(self):
        """Make every box the two-file synthetic one, and every process a call in this one."""
        for patch in (
            mock.patch.object(lt, "read_box", lambda simulation: synthetic.BOX),
            mock.patch.object(reduce.subprocess, "Popen", FakeProcess),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def call(self, *arguments):
        """Call the command in this process; return its exit status and standard error."""
        errors = io.StringIO()
        with contextlib.redirect_stderr(errors), contextlib.redirect_stdout(io.StringIO()):
            status = reduce.main([str(argument) for argument in arguments])
        return status, errors.getvalue()

    def call_all(self, *options, product=None):
        """Call ``all`` on the run tree."""
        out = self.product if product is None else product
        return self.call("all", "--runs", self.runs, "--out", out, *options)

    def call_run(self, directory):
        """Call ``run`` on one run directory."""
        return self.call("run", directory, "--out", self.product)

    def gaps(self):
        """The rows of ``gaps.csv`` as (box, run, table, reason)."""
        return [tuple(row.values()) for row in rows_of(self.product / "tables" / "gaps.csv")]

    def assert_no_partial(self):
        """Fail if a temporary directory was left in the product directory."""
        self.assertEqual([path.name for path in self.product.iterdir()], ["tables"])

    def assert_gaps_are_the_missing_tables(self):
        """Fail unless ``gaps.csv`` lists exactly the tables of the grid that are not there."""
        tables = self.product / "tables"
        missing = []
        for box, run, name in full_grid():
            directory = tables / box if run in ("join", "observed") else tables / box / run
            if not (directory / name).exists():
                missing.append((box, run, name))
        self.assertEqual([row[:3] for row in self.gaps()], missing)

    def failing_rename(self, target):
        """Make the rename of a file or directory to ``target`` fail."""
        rename = Path.rename

        def failing(path, destination):
            if Path(destination) == target:
                raise OSError(errno.EIO, "Input/output error")
            return rename(path, destination)

        return mock.patch.object(Path, "rename", failing)


class TestEndToEnd(unittest.TestCase):
    """The command, in its own processes, on whole-box file ranges."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        cls.addClassCleanup(shutil.rmtree, cls.tmp)
        cls.runs = cls.tmp / "runs"
        no_baryons = dict.fromkeys((*BARYONS, "StarFormationRate"), 0.0)
        cls.add_run("mini-millennium", EMPTY, synthetic.catalogue(**no_baryons))
        cls.add_run("mini-millennium", RADIO, synthetic.catalogue(), wall_seconds=100)
        cls.add_run("mini-millennium", JOIN, synthetic.partner_catalogue())
        cls.add_run("mini-uchuu", STARS, synthetic.catalogue())
        # A control: neither reduced nor looked into.
        (cls.runs / "mini-millennium" / "shipped-sage16").mkdir()
        cls.results = {
            name: cls.command("all", "--runs", cls.runs, "--out", cls.tmp / name, *options)
            for name, options in (
                ("first", ()),
                ("again", ("--jobs", "1")),
                ("two-jobs", ("--jobs", "2")),
            )
        }
        cls.tables = cls.tmp / "first" / "tables"

    @classmethod
    def add_run(cls, box, name, galaxies, **record):
        """Write a run of the whole ``box``, the files after the second holding no galaxy."""
        n_files, box_size, hubble_h = WHOLE[box]
        padded = {
            snapshot: files + [[] for _ in range(n_files - len(files))]
            for snapshot, files in galaxies.items()
        }
        directory = cls.runs / box / name
        write_record(directory, run_record(box, name, **record))
        synthetic.write_run(
            directory / "output",
            padded,
            name[:6],
            attributes={"BoxSize": box_size, "Hubble_h": hubble_h},
        )

    @classmethod
    def command(cls, *arguments):
        """Run ``reduce.py`` as a user does and return the finished process."""
        command = [sys.executable, str(LADDER_DIR / "reduce.py"), *map(str, arguments)]
        return subprocess.run(command, capture_output=True, text=True, cwd=cls.tmp, check=False)

    def row(self, table, **wanted):
        """The one row of a table with these cells: text as it is, a float as a number."""

        def matches(row):
            return all(
                float(row[name]) == value if isinstance(value, float) else row[name] == value
                for name, value in wanted.items()
            )

        (found,) = [row for row in rows_of(self.tables / table) if matches(row)]
        return found

    def assert_cells(self, row, **expected):
        """Compare a row's cells: integers as text, floats to 1e-13 relative."""
        for name, value in expected.items():
            with self.subTest(column=name):
                if isinstance(value, float):
                    self.assertTrue(math.isclose(float(row[name]), value, rel_tol=1e-13), row[name])
                else:
                    self.assertEqual(row[name], str(value))

    def test_a_partial_grid_succeeds(self):
        for name, result in self.results.items():
            with self.subTest(name):
                self.assertEqual((result.returncode, result.stderr), (0, ""))

    def test_the_files_written_are_those_of_the_runs_found(self):
        expected = {f"tables/mini-millennium/{EMPTY}/{name}" for name in EMPTY_RUNG}
        for box, rung in (
            ("mini-millennium", RADIO),
            ("mini-millennium", JOIN),
            ("mini-uchuu", STARS),
        ):
            expected |= {f"tables/{box}/{rung}/{name}" for name in EVERY_RUNG}
        expected |= {f"tables/mini-millennium/{name}" for name in JOIN_TABLES}
        expected |= {f"tables/{box}/observed_smf.csv" for box in BOXES}
        expected |= {"tables/run_costs.csv", "tables/gaps.csv"}
        self.assertEqual(set(contents(self.tmp / "first")), expected)
        self.assertEqual([path.name for path in (self.tmp / "first").iterdir()], ["tables"])

    def test_bytes_do_not_depend_on_the_call_or_the_jobs(self):
        first = contents(self.tmp / "first")
        self.assertEqual(contents(self.tmp / "again"), first)
        self.assertEqual(contents(self.tmp / "two-jobs"), first)

    def test_run_writes_the_same_tables_as_all(self):
        out = self.tmp / "single"
        directory = self.runs / "mini-millennium" / RADIO
        result = self.command("run", directory, "--out", out)
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        prefix = f"tables/mini-millennium/{RADIO}/"
        wanted = {
            name: data
            for name, data in contents(self.tmp / "first").items()
            if name.startswith(prefix)
        }
        self.assertEqual(contents(out), wanted)

    def test_no_table_says_where_when_or_from_what_it_was_made(self):
        # Every cell is a number or one of the words the tables are allowed.
        words = {*BOXES, *SAGE16, *SAGE26, *EMPTY_RUNG, *JOIN_TABLES, "observed_smf.csv"}
        words |= {"join", "observed", "no run", "partner missing"}
        words |= {*BARYONS, "StarFormationRate"}
        words |= {"Msun/yr per (Mpc/h)^3", "1e10 Msun/h per (Mpc/h)^3"}
        words |= {"galaxies", "galaxies_type_0", "galaxies_type_1", "galaxies_type_2"}
        words.add("galaxies_with_stellar_mass")
        for table in ("smf", "baryon_hmf", "shmr", "reservoirs_galaxies"):
            words |= {f"{table}_{part}" for part in synthetic.ACCOUNTING}
        for path in sorted(self.tables.rglob("*.csv")):
            with self.subTest(path.relative_to(self.tables).as_posix()):
                cells = {cell for row in rows_of(path) for cell in row.values()}
                for cell in cells - words:
                    float(cell)
                text = path.read_text(encoding="utf-8")
                for secret in (str(self.tmp), socket.gethostname(), COMMIT, "v1.7.3", "2026-12"):
                    self.assertNotIn(secret, text)

    # The values below are read back from the written tables. The mini-Millennium volume is 62.5^3 =
    # 244140.625 (Mpc/h)^3, so n galaxies in a bin of 0.1 dex have density n x 4.096e-5; the
    # mini-Uchuu volume is 400^3 = 6.4e7, and n x 1.5625e-7.

    def test_smf(self):
        # A and G, 2e10 Msun/h, are in the bin from 10^10.3.
        lower = 10.0 ** (103 / 10 - 10)
        cells = {"count": 2, "count_type_0": 1, "count_type_1": 1, "count_type_2": 0}
        for table, density in (
            (f"mini-millennium/{RADIO}/smf.csv", 8.192e-5),
            (f"mini-uchuu/{STARS}/smf.csv", 3.125e-7),
        ):
            row = self.row(table, snapshot="3", mass_lo=lower)
            self.assert_cells(row, redshift=0.0, **cells, number_density=density)
        empty = rows_of(self.tables / "mini-millennium" / EMPTY / "smf.csv")
        self.assertEqual(len(empty), 160)  # 80 bins at each of two snapshots
        self.assertEqual({(row["count"], row["number_density"]) for row in empty}, {("0", "0.0")})

    def test_baryon_hmf(self):
        # With the shipped fraction of 0.17: A 100 -> 17 (log10 1.230) and E 110 -> 18.7 (1.272)
        # are in the bin from 10^11.2, D 120 -> 20.4 (1.310) in the next.
        table = f"mini-millennium/{EMPTY}/baryon_hmf.csv"
        row = self.row(table, snapshot="3", mass_lo=10.0 ** (112 / 10 - 10))
        self.assert_cells(row, count=2, number_density=8.192e-5, baryon_fraction=0.17)
        row = self.row(table, snapshot="3", mass_lo=10.0 ** (113 / 10 - 10))
        self.assert_cells(row, count=1, number_density=4.096e-5, baryon_fraction=0.17)

    def test_shmr(self):
        # Centrals A, D and E with stellar masses 2, 0 and 4, in the bin from 10^12.
        row = self.row(f"mini-millennium/{RADIO}/shmr.csv", snapshot="3", mvir_lo=100.0)
        self.assert_cells(
            row,
            centrals=3,
            centrals_zero_stellar_mass=1,
            stellar_mass_median=2.0,
            stellar_mass_p16=0.64,
            stellar_mass_p84=3.36,
        )
        row = self.row(f"mini-millennium/{RADIO}/shmr.csv", snapshot="3", mvir_lo=1.0)
        self.assert_cells(row, centrals=0, stellar_mass_median="nan", stellar_mass_p84="nan")

    def test_reservoirs(self):
        # Hot gas of A, D and E: 8 + 16 + 4; of B, C and G: 0.5 + 0 + 0.25; Mvir 100 + 120 + 110.
        table = f"mini-millennium/{RADIO}/reservoirs.csv"
        row = self.row(table, snapshot="3", mvir_lo=100.0, reservoir="HotGas")
        self.assert_cells(
            row, groups=3, central_mvir_sum=330.0, mass_centrals=28.0, mass_satellites=0.75
        )
        # Outside every bin: J's cold gas, a satellite of the group above the range.
        row = self.row(table, snapshot="3", mvir_lo="nan", reservoir="ColdGas")
        self.assert_cells(row, mvir_hi="nan", groups=3, mass_centrals=0.0, mass_satellites=0.5)
        # Circumgalactic gas of A and E, 4 + 2, and of B and G, 1 + 0.5, in a sage26 run only.
        self.assertNotIn("CGMgas", {row["reservoir"] for row in rows_of(self.tables / table)})
        table = f"mini-millennium/{JOIN}/reservoirs.csv"
        row = self.row(table, snapshot="3", mvir_lo=100.0, reservoir="CGMgas")
        self.assert_cells(row, mass_centrals=6.0, mass_satellites=1.5)

    def test_density(self):
        # Star formation rates 2 + 0.5 + 1 + 0.25 = 3.75, over each volume.
        for table, density in (
            (f"mini-millennium/{RADIO}/density.csv", 1.536e-5),
            (f"mini-uchuu/{STARS}/density.csv", 5.859375e-8),
        ):
            row = self.row(table, snapshot="3", quantity="StarFormationRate")
            self.assert_cells(row, unit="Msun/yr per (Mpc/h)^3", density=density)

    def test_counts(self):
        table = f"mini-millennium/{RADIO}/counts.csv"
        for snapshot, quantity, count in (
            ("3", "galaxies", 10),
            ("3", "smf_binned", 5),
            ("3", "reservoirs_galaxies_above_range", 2),
            ("1", "galaxies", 2),
        ):
            row = self.row(table, snapshot=snapshot, quantity=quantity)
            self.assert_cells(row, count=count)
        quantities = {row["quantity"] for row in rows_of(self.tables / table)}
        self.assertNotIn("baryon_hmf_considered", quantities)
        row = self.row(
            f"mini-millennium/{EMPTY}/counts.csv", snapshot="3", quantity="baryon_hmf_considered"
        )
        self.assert_cells(row, count=6)

    def test_join_match(self):
        row = self.row("mini-millennium/join_match.csv", snapshot="3")
        self.assert_cells(
            row,
            galaxies_sage16=10,
            galaxies_sage26=10,
            matched=9,
            denominator=6,
            denominator_zero_sage26=1,
            agree=4,
            agree_fraction=4 / 6,
        )

    def test_join_match_bins(self):
        # A, 2.5 / 2, and G, 0 / 2: sage26 over sage16.
        row = self.row(
            "mini-millennium/join_match_bins.csv", snapshot="3", mass_lo=10.0 ** (103 / 10 - 10)
        )
        self.assert_cells(row, count=2, count_zero_sage26=1, ratio_median=0.625, ratio_p84=1.05)

    def test_observed_smf(self):
        # The row at log10 mass 10.05, by hand in test_ladder_tables.py: the mass depends on the
        # box's h and the density does not.
        for box, mass in (
            ("mini-millennium", 0.75313567480542751),
            ("millennium", 0.75313567480542751),
            ("mini-uchuu", 0.81161653765568657),
        ):
            row = rows_of(self.tables / box / "observed_smf.csv")[30]
            self.assert_cells(row, mass=mass, phi=0.0058246 / 0.343, n_gal=2284)

    def test_run_costs(self):
        rows = [tuple(row.values()) for row in rows_of(self.tables / "run_costs.csv")]
        measured = ("12.3", "0.30000000000000004", "1", "3")
        self.assertEqual(
            rows,
            [
                ("mini-millennium", EMPTY, *measured),
                ("mini-millennium", RADIO, "100", *measured[1:]),
                ("mini-millennium", JOIN, *measured),
                ("mini-uchuu", STARS, *measured),
            ],
        )

    def test_gaps(self):
        rows = [tuple(row.values()) for row in rows_of(self.tables / "gaps.csv")]
        # Of the grid's files, which full_grid() lists, are here 3 x 5 + 1 + 2 + 1 = 19 on
        # mini-Millennium, 1 on Millennium and 5 + 1 = 6 on mini-Uchuu.
        self.assertEqual(len(rows), len(full_grid()) - 26)
        self.assertEqual(rows[0], ("mini-millennium", SAGE16[1], "smf.csv", "no run"))
        self.assertIn(("millennium", "join", "join_match.csv", "partner missing"), rows)
        self.assertEqual(rows[-1], ("mini-uchuu", "join", "join_match_bins.csv", "partner missing"))


class TestRefusals(ReduceCase):
    """What stops the command before it writes anything."""

    def assert_refused(self, result, message):
        """Fail unless the command refused with ``message`` and wrote nothing."""
        status, errors = result
        self.assertEqual(status, 2)
        self.assertRegex(errors, message)
        self.assertFalse(self.product.exists())

    def test_a_run_whose_record_is_not_sound_is_refused_by_both_commands(self):
        directory = self.runs / "mini-millennium" / RADIO
        sound = run_record("mini-millennium", RADIO)
        self.add_run(STARS)
        cases = [
            ("failed", {"state": "failed"}, "state is 'failed'"),
            ("name", {"name": STARS}, "name is 'sage16-03-star-formation'"),
            ("box", {"box": "millennium"}, "box is 'millennium'"),
            ("package", {"package": "sage26"}, "package is 'sage26'"),
            ("text for a number", {"wall_seconds": "12"}, "wall_seconds has the wrong type"),
            ("a boolean", {"concurrent_max": True}, "concurrent_max has the wrong type"),
            ("a float", {"concurrent_at_start": 1.5}, "concurrent_at_start has the wrong type"),
            ("not finite", {"peak_memory_gb": math.nan}, "peak_memory_gb is nan"),
        ]
        records = [(what, json.dumps({**sound, **new}), message) for what, new, message in cases]
        for key in reduce.RECORD_KEYS:
            rest = {name: value for name, value in sound.items() if name != key}
            records.append((f"without {key}", json.dumps(rest), f"lacks {key}"))
        records += [
            ("cut short", json.dumps(sound)[:-5], "cannot be read"),
            ("not text", b"\xff\xfe\x00", "cannot be read"),
            ("a list", "[]", "is not a JSON object"),
            ("missing", None, "cannot be read"),
        ]
        directory.mkdir()
        for what, text, message in records:
            path = directory / "run.json"
            path.unlink(missing_ok=True)
            if text is not None:
                path.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))
            with self.subTest(what, command="all"):
                self.assert_refused(self.call_all(), message)
            with self.subTest(what, command="run"):
                self.assert_refused(self.call_run(directory), message)

    def test_the_pinned_keys_are_the_ones_required(self):
        pinned = {"name", "box", "package", "state", "wall_seconds", "peak_memory_gb"}
        pinned |= {"concurrent_at_start", "concurrent_max"}
        self.assertEqual(set(reduce.RECORD_KEYS), pinned)

    def test_a_directory_that_is_not_a_rung_on_a_box_is_refused(self):
        for place in ("mini-millennium/sage16-11-more", "mini-millennium/notes", "micro-uchuu"):
            directory = self.runs / place
            name = directory.name
            write_record(directory, run_record("mini-millennium", name))
            with self.subTest(place, command="all"):
                self.assert_refused(self.call_all(), name)
            with self.subTest(place, command="run"):
                self.assert_refused(self.call_run(directory), "not a ladder rung")
            shutil.rmtree(directory)
        elsewhere = self.runs / "micro-uchuu" / RADIO
        write_record(elsewhere, run_record("micro-uchuu", RADIO))
        self.assert_refused(self.call_all(), "micro-uchuu: is not one of the boxes")
        self.assert_refused(self.call_run(elsewhere), "not a ladder rung")

    def test_a_broken_link_is_refused(self):
        (self.runs / "mini-millennium").mkdir()
        (self.runs / "mini-millennium" / RADIO).symlink_to(self.tmp / "unmounted")
        self.assert_refused(self.call_all(), "link to no directory")

    def test_a_run_without_a_recorded_peak_memory_is_reduced_and_its_cost_is_nan(self):
        self.small_box()
        self.add_run(STARS, peak_memory_gb=None)
        status, errors = self.call_all()
        self.assertEqual((status, errors), (0, ""))
        (row,) = rows_of(self.product / "tables" / "run_costs.csv")
        self.assertEqual(
            (row["run"], row["peak_memory_gb"], row["wall_seconds"]), (STARS, "nan", "12.3")
        )

    def test_only_the_peak_memory_may_be_null(self):
        directory = self.runs / "mini-millennium" / STARS
        for key in ("wall_seconds", "concurrent_at_start", "concurrent_max"):
            with self.subTest(key):
                write_record(directory, run_record("mini-millennium", STARS, **{key: None}))
                self.assert_refused(self.call_all(), f"{key} has the wrong type")

    def test_controls_and_plain_files_are_ignored(self):
        self.small_box()
        self.add_run(STARS)
        for place in ("mini-millennium/shipped-sage16", "shipped-controls"):
            write_record(self.runs / place, {"state": "failed"})
        (self.runs / "README.md").write_text("notes\n", encoding="utf-8")
        status, errors = self.call_all()
        self.assertEqual((status, errors), (0, ""))
        self.assertEqual(len(rows_of(self.product / "tables" / "run_costs.csv")), 1)
        self.assertFalse(any("shipped" in name for name in contents(self.product)))

    def test_a_missing_run_tree_is_refused(self):
        self.runs.rmdir()
        self.assert_refused(self.call_all(), "no such directory")

    def test_a_directory_that_cannot_be_listed_is_refused(self):
        self.add_run(STARS)
        iterdir = Path.iterdir
        for closed in (self.runs, self.runs / "mini-millennium"):

            def denied(path, closed=closed):
                if path == closed:
                    raise PermissionError(errno.EACCES, "Permission denied")
                return iterdir(path)

            with self.subTest(closed=closed.name), mock.patch.object(Path, "iterdir", denied):
                self.assert_refused(self.call_all(), f"{closed}: cannot be listed")

    def test_tables_that_cannot_be_made_are_refused(self):
        self.add_run(STARS)
        self.product.mkdir()
        self.product.chmod(0o500)
        self.addCleanup(self.product.chmod, 0o700)
        status, errors = self.call_all()
        self.assertEqual(status, 2)
        self.assertIn("tables: cannot be made", errors)

    def test_all_refuses_a_product_with_tables(self):
        self.small_box()
        self.add_run(STARS)
        (self.product / "tables").mkdir(parents=True)
        status, errors = self.call_all()
        self.assertEqual(status, 2)
        self.assertIn("already exists", errors)
        self.assertEqual(contents(self.product), {})

    def test_run_refuses_only_the_run_already_there(self):
        self.small_box()
        stars, radio = self.add_run(STARS), self.add_run(RADIO)
        self.assertEqual(self.call_run(stars), (0, ""))
        before = contents(self.product)
        status, errors = self.call_run(stars)
        self.assertEqual(status, 2)
        self.assertIn("already exists", errors)
        self.assertEqual(contents(self.product), before)
        self.assertEqual(self.call_run(radio), (0, ""))
        self.assertEqual(len(contents(self.product)), 10)

    def test_a_product_that_cannot_be_made_is_refused(self):
        self.add_run(STARS)
        self.product.write_text("a file", encoding="utf-8")
        for status, errors in (
            self.call_all(),
            self.call_run(self.runs / "mini-millennium" / STARS),
        ):
            self.assertEqual(status, 2)
            self.assertIn("cannot be made", errors)

    def test_there_are_two_commands_and_jobs_is_positive(self):
        for arguments in (
            ("join", "--runs", self.runs, "--out", self.product),
            ("all", "--runs", self.runs, "--out", self.product, "--jobs", "0"),
            (),
        ):
            with self.subTest(arguments), self.assertRaises(SystemExit) as stop:
                self.call(*arguments)
            self.assertEqual(stop.exception.code, 2)


class TestLadderFile(ReduceCase):
    """The boxes and rungs are those of the ladder file, and nothing else."""

    NEW = "sage26-07-extra"

    def setUp(self):
        super().setUp()
        self.small_box()
        self.text = (LADDER_DIR / "ladder.yaml").read_text(encoding="utf-8")

    def use(self, text):
        """Make ``text`` the ladder file of the command."""
        path = self.tmp / "ladder.yaml"
        path.write_text(text, encoding="utf-8")
        patch = mock.patch.object(reduce, "LADDER_FILE", path)
        patch.start()
        self.addCleanup(patch.stop)

    def with_added_rung(self):
        """The committed ladder with one more, last rung."""
        return self.text.rstrip("\n") + f"\n\n      - name: {self.NEW}\n        restore: []\n"

    def ladder(self, change=None):
        """The committed ladder as a mapping, after ``change`` has altered it."""
        ladder = yaml.safe_load(self.text)
        if change:
            change(ladder)
        return ladder

    def test_a_rung_added_to_the_ladder_is_reduced(self):
        self.use(self.with_added_rung())
        self.add_run(RADIO)
        self.add_run(self.NEW)
        self.assertEqual(self.call_all(), (0, ""))
        written = {
            path.name for path in (self.product / "tables" / "mini-millennium" / self.NEW).iterdir()
        }
        self.assertEqual(written, set(EVERY_RUNG))
        costs = [row["run"] for row in rows_of(self.product / "tables" / "run_costs.csv")]
        self.assertEqual(costs, [RADIO, self.NEW], "the added rung comes last, as in the ladder")
        missing = [row for row in self.gaps() if row[1] == self.NEW]
        self.assertEqual(
            missing,
            [(box, self.NEW, name, "no run") for box in BOXES[1:] for name in EVERY_RUNG],
        )

    def test_the_run_of_an_added_rung_that_is_missing_is_a_gap_in_every_box(self):
        self.use(self.with_added_rung())
        self.add_run(RADIO)
        self.assertEqual(self.call_all(), (0, ""))
        rows = self.gaps()
        self.assertEqual(
            [row for row in rows if row[1] == self.NEW],
            [(box, self.NEW, name, "no run") for box in BOXES for name in EVERY_RUNG],
        )
        last = [i for i, row in enumerate(rows) if row[:2] == ("mini-millennium", SAGE26[-1])]
        first = [i for i, row in enumerate(rows) if row[:2] == ("mini-millennium", self.NEW)]
        self.assertEqual(first[0], last[-1] + 1, "the added rung follows the last one in the grid")

    def test_the_run_of_a_rung_the_ladder_does_not_name_is_refused(self):
        self.use(self.with_added_rung())
        directory = self.add_run("sage26-08-unnamed")
        for status, errors in (self.call_all(), self.call_run(directory)):
            self.assertEqual(status, 2)
            self.assertIn("is not a ladder rung", errors)
        self.assertFalse(self.product.exists())

    def test_a_rung_is_refused_when_the_ladder_does_not_name_it(self):
        directory = self.add_run(self.NEW)
        for result in (self.call_all(), self.call_run(directory)):
            self.assertEqual(result[0], 2)
        self.assertFalse(self.product.exists())

    def test_a_ladder_that_is_no_ladder_is_refused(self):
        self.add_run(STARS)
        for what, text in (
            ("not YAML", ": : :"),
            ("no packages", "boxes: {a: {snapshots: shipped}}"),
        ):
            self.use(text)
            with self.subTest(what):
                status, errors = self.call_all()
                self.assertEqual(status, 2)
                self.assertIn("is not the ladder's definition", errors)
                self.assertFalse(self.product.exists())

    def test_the_grid_is_read_from_the_ladder(self):
        grid = reduce.grid_of(self.ladder())
        self.assertEqual(grid.boxes, BOXES)
        self.assertEqual(grid.rungs, (*SAGE16, *SAGE26))
        self.assertEqual(grid.empty_rung, SAGE16[0])
        self.assertEqual(grid.join_rungs, (SAGE16[-1], SAGE26[0]))

    def test_boxes_and_rungs_keep_the_order_of_the_file(self):
        def reorder(ladder):
            ladder["boxes"] = dict(reversed(ladder["boxes"].items()))
            ladder["packages"]["sage16"]["rungs"].reverse()

        grid = reduce.grid_of(self.ladder(reorder))
        self.assertEqual(grid.boxes, BOXES[::-1])
        self.assertEqual(grid.rungs, (*SAGE16[::-1], *SAGE26))
        self.assertIsNone(
            grid.empty_rung, "a rung is the empty one only as the first of its package"
        )
        self.assertEqual(grid.join_rungs, (SAGE16[0], SAGE26[0]))

    def test_a_ladder_without_an_empty_rung_has_no_baryon_table(self):
        def give_entries(ladder):
            ladder["packages"]["sage16"]["rungs"][0]["entries"] = [
                {"phase": "pre_timestep", "module": "sage_prepare_infall_budget"}
            ]

        text = self.text.replace(
            "entries: []", "entries: [{phase: pre_timestep, module: sage_prepare_infall_budget}]", 1
        )
        self.use(text)
        grid = reduce.grid_of(self.ladder(give_entries))
        self.assertIsNone(grid.empty_rung)
        self.assertEqual(reduce.rung_tables(EMPTY, grid), tuple(EVERY_RUNG))
        self.assertNotIn("baryon_hmf.csv", {row[2] for row in reduce.gap_rows(set(), set(), grid)})
        self.add_run(EMPTY)
        self.assertEqual(self.call_all(), (0, ""))
        tables = self.product / "tables" / "mini-millennium" / EMPTY
        self.assertEqual({path.name for path in tables.iterdir()}, set(EVERY_RUNG))

    def test_a_switch_packages_first_rung_without_entries_is_not_the_empty_rung(self):
        def entries_of_nothing(ladder):
            ladder["packages"]["sage26"]["rungs"][0]["entries"] = []

        grid = reduce.grid_of(self.ladder(entries_of_nothing))
        self.assertEqual(grid.empty_rung, SAGE16[0])
        self.assertEqual(reduce.rung_tables(SAGE26[0], grid), tuple(EVERY_RUNG))

    def test_the_empty_rung_is_the_generators(self):
        ladder = self.ladder()
        self.assertEqual(reduce.grid_of(ladder).empty_rung, generate.empty_rung(ladder))

    def test_a_ladder_of_one_package_has_no_join(self):
        def drop(ladder):
            del ladder["packages"]["sage26"]

        grid = reduce.grid_of(self.ladder(drop))
        self.assertEqual(grid.rungs, SAGE16)
        self.assertIsNone(grid.join_rungs)
        tables = {row[2] for row in reduce.gap_rows(set(), set(), grid)}
        self.assertFalse(tables & set(JOIN_TABLES))
        self.assertEqual({row[1] for row in reduce.gap_rows(set(), set(), grid)}, set(SAGE16))

    def test_a_ladder_the_reducer_cannot_place_is_refused(self):
        def unknown_package(ladder):
            ladder["packages"]["sage99"] = ladder["packages"].pop("sage26")

        def another_prefix(ladder):
            ladder["packages"]["sage26"]["rungs"][1]["name"] = "sage16-99-misplaced"

        def no_rungs(ladder):
            ladder["packages"]["sage26"]["rungs"] = []

        def reversed_packages(ladder):
            ladder["packages"] = dict(reversed(ladder["packages"].items()))

        def two_empty_rungs(ladder):
            ladder["packages"]["sage27"] = {"rungs": [{"name": "sage27-00-empty", "entries": []}]}

        def three_packages(ladder):
            ladder["packages"]["sage27"] = {"rungs": [{"name": "sage27-00-a", "entries": [{}]}]}

        # sage27 is made a package that ladder_tables.py knows, so that the cases using it are
        # refused for what they are; sage99 stays unknown.
        with mock.patch.dict(lt.RESERVOIRS, {"sage27": lt.RESERVOIRS["sage26"]}):
            for what, change, message in (
                (
                    "an unknown package",
                    unknown_package,
                    "package 'sage99' of the ladder is not one",
                ),
                ("a rung named for another package", another_prefix, "does not begin with"),
                ("a package without rungs", no_rungs, "has no rungs"),
                ("packages the other way round", reversed_packages, "the join tables compare"),
                ("two empty rungs", two_empty_rungs, "more than one empty rung"),
                ("three packages", three_packages, "the join tables compare"),
            ):
                with self.subTest(what), self.assertRaisesRegex(reduce.Refusal, message):
                    reduce.grid_of(self.ladder(change))

    def test_a_package_ladder_tables_does_not_know_is_refused_before_a_run_is_reduced(self):
        self.use(self.text.replace("sage26", "sage27"))
        directory = self.add_run(RADIO)
        reads = mock.patch.object(lt, "read_snapshot", side_effect=AssertionError("a run was read"))
        with reads:
            results = [self.call_all(), self.call_run(directory)]
        for status, errors in results:
            self.assertEqual(status, 2)
            self.assertIn("package 'sage27' of the ladder is not one of sage16, sage26", errors)
        self.assertFalse(self.product.exists())


class TestFailures(ReduceCase):
    """What a failed reduction leaves behind, and what it does not stop."""

    def setUp(self):
        super().setUp()
        self.small_box()

    def spoil(self, directory):
        """Make one of a run's files unreadable."""
        (directory / "output" / "model_001.hdf5").write_bytes(b"not HDF5")

    def test_a_failed_run_leaves_nothing_and_stops_no_other(self):
        self.spoil(self.add_run(STARS))
        self.add_run(EMPTY)
        self.add_run(RADIO)
        status, errors = self.call_all()
        self.assertEqual(status, 1)
        self.assertIn(f"mini-millennium/{STARS}: reduction failed", errors)
        self.assert_no_partial()
        box = self.product / "tables" / "mini-millennium"
        self.assertEqual({path.name for path in box.iterdir()}, {EMPTY, RADIO, "observed_smf.csv"})
        failed = [row for row in self.gaps() if row[3] == "reduction failed"]
        self.assertEqual(
            failed,
            [("mini-millennium", STARS, name, "reduction failed") for name in EVERY_RUNG],
        )
        costs = [row["run"] for row in rows_of(self.product / "tables" / "run_costs.csv")]
        self.assertEqual(costs, [EMPTY, STARS, RADIO])

    def test_run_fails_the_same_way(self):
        directory = self.add_run(STARS)
        self.spoil(directory)
        status, errors = self.call_run(directory)
        self.assertEqual(status, 1)
        self.assertIn("reduction failed", errors)
        self.assertEqual(list(self.product.iterdir()), [])

    def test_a_failure_while_writing_leaves_no_table(self):
        directory = self.add_run(STARS)
        write_table = lt.write_table

        def full_disk(path, columns, rows):
            if path.name == "counts.csv":  # the last of the run's tables
                raise OSError("no space left")
            write_table(path, columns, rows)

        with mock.patch.object(lt, "write_table", full_disk):
            status, errors = self.call_run(directory)
        self.assertEqual(status, 1)
        self.assertIn("no space left", errors)
        self.assertEqual(list(self.product.iterdir()), [])

    def test_a_run_without_output_snapshots_fails(self):
        directory = self.add_run(STARS)
        for path in (directory / "output").glob("*.hdf5"):
            with h5py.File(path, "a") as handle:
                for name in ("Snap001", "Snap003"):
                    del handle[name]
        status, errors = self.call_run(directory)
        self.assertEqual(status, 1)
        self.assertIn("no output snapshot", errors)

    def test_a_failed_join_is_a_failure(self):
        # A repeated identifier stops the join and neither run's own tables.
        self.add_run(RADIO)
        self.add_run(JOIN, synthetic.with_field(synthetic.J, "UniqueGalaxyID", synthetic.A))
        status, errors = self.call_all()
        self.assertEqual(status, 1)
        self.assertIn("mini-millennium/join: reduction failed", errors)
        self.assert_no_partial()
        failed = [row for row in self.gaps() if row[3] == "reduction failed"]
        self.assertEqual(
            failed, [("mini-millennium", "join", name, "reduction failed") for name in JOIN_TABLES]
        )
        self.assertFalse((self.product / "tables" / "mini-millennium" / JOIN_TABLES[0]).exists())

    def test_a_join_that_is_half_placed_is_taken_back(self):
        self.add_run(RADIO)
        self.add_run(JOIN)
        for name in JOIN_TABLES:
            with self.subTest(failing=name):
                with self.failing_rename(self.product / "tables" / "mini-millennium" / name):
                    status, errors = self.call_all()
                self.assertEqual(status, 1)
                self.assertIn("mini-millennium/join: reduction failed", errors)
                self.assert_no_partial()
                self.assert_gaps_are_the_missing_tables()
                for table in JOIN_TABLES:
                    row = ("mini-millennium", "join", table, "reduction failed")
                    self.assertIn(row, self.gaps())
            shutil.rmtree(self.product)

    def test_the_costs_and_the_gaps_are_written_each_on_its_own(self):
        self.add_run(STARS)
        write_table = lt.write_table
        for failing, other in (("run_costs.csv", "gaps.csv"), ("gaps.csv", "run_costs.csv")):

            def full_disk(path, columns, rows, failing=failing):
                if path.name == failing:
                    raise OSError(errno.ENOSPC, "No space left on device")
                write_table(path, columns, rows)

            with self.subTest(failing=failing):
                with mock.patch.object(lt, "write_table", full_disk):
                    status, errors = self.call_all()
                self.assertEqual(status, 1)
                self.assertIn(f"{failing}: not written", errors)
                self.assert_no_partial()
                self.assertFalse((self.product / "tables" / failing).exists())
                self.assertTrue((self.product / "tables" / other).exists())
            shutil.rmtree(self.product)

    def test_a_missing_partner_is_not_a_failure(self):
        for present in (RADIO, JOIN):
            directory = self.add_run(present)
            with self.subTest(present=present):
                self.assertEqual(self.call_all(), (0, ""))
                for name in JOIN_TABLES:
                    row = ("mini-millennium", "join", name, "partner missing")
                    self.assertIn(row, self.gaps())
            shutil.rmtree(self.product)
            shutil.rmtree(directory)

    def test_a_failed_observed_table_is_a_failure(self):
        with mock.patch.object(lt, "observed_mass_function", side_effect=KeyError("table_h")):
            status, _ = self.call_all()
        self.assertEqual(status, 1)
        self.assert_no_partial()
        failed = [row for row in self.gaps() if row[3] == "reduction failed"]
        wanted = [(box, "observed", "observed_smf.csv", "reduction failed") for box in BOXES]
        self.assertEqual(failed, wanted)

    def test_an_empty_run_tree_gives_a_grid_of_gaps(self):
        self.assertEqual(self.call_all(), (0, ""))
        wanted = [row for row in full_grid() if row[1] != "observed"]
        self.assertEqual([row[:3] for row in self.gaps()], wanted)
        self.assertEqual({row[3] for row in self.gaps()}, {"no run", "partner missing"})

    def test_a_full_grid_has_no_gap(self):
        outputs = {"sage16": self.tmp / "sage16", "sage26": self.tmp / "sage26"}
        for package, output in outputs.items():
            synthetic.write_run(output, package=package)
        for box in BOXES:
            for name in (*SAGE16, *SAGE26):
                write_record(self.runs / box / name, run_record(box, name))
                (self.runs / box / name / "output").symlink_to(outputs[name[:6]])
        self.assertEqual(self.call_all(), (0, ""))
        gaps = self.product / "tables" / "gaps.csv"
        self.assertEqual(gaps.read_bytes(), b"box,run,table,reason\n")
        costs = rows_of(self.product / "tables" / "run_costs.csv")
        self.assertEqual(
            [(row["box"], row["run"]) for row in costs],
            [(box, name) for box in BOXES for name in (*SAGE16, *SAGE26)],
        )
        written = set(contents(self.product)) - {"tables/gaps.csv", "tables/run_costs.csv"}
        shared = ("join", "observed")
        wanted = {
            f"tables/{box}/{table}" if run in shared else f"tables/{box}/{run}/{table}"
            for box, run, table in full_grid()
        }
        self.assertEqual(written, wanted)


class TestProcesses(ReduceCase):
    """The processes that reduce the runs."""

    def test_at_most_n_run_at_once(self):
        runs = [self.add_run(name) for name in SAGE16[1:6]]
        live, most = set(), 0

        class SlowProcess:
            """A process that takes three polls to finish."""

            def __init__(self, command):
                nonlocal most
                self.returncode, self.polls = None, 0
                self.run_dir = command[3]
                live.add(self.run_dir)
                most = max(most, len(live))

            def poll(self):
                """Count down to a success."""
                self.polls += 1
                if self.polls == 3:
                    live.discard(self.run_dir)
                    self.returncode = 0
                return self.returncode

        for jobs, options in ((1, ()), (2, ("--jobs", "2")), (5, ("--jobs", "9"))):
            most = 0
            with (
                self.subTest(jobs=jobs),
                mock.patch.object(reduce.subprocess, "Popen", side_effect=SlowProcess) as popen,
                mock.patch.object(reduce, "POLL_SECONDS", 0),
            ):
                self.call_all(*options, product=self.tmp / f"product{jobs}")
                self.assertEqual(most, jobs)
                self.assertEqual(
                    [call.args[0][3] for call in popen.call_args_list], [*map(str, runs)]
                )

    def test_a_killed_process_is_a_failure_and_its_directory_is_removed(self):
        self.add_run(STARS)
        popen = subprocess.Popen
        script = (
            "import os, pathlib, signal, sys; pathlib.Path(sys.argv[1]).mkdir(); "
            "os.kill(os.getpid(), signal.SIGKILL)"
        )

        def killed(command):
            own = Path(command[-1])  # the process's --out
            own.mkdir(parents=True, exist_ok=True)
            return popen([sys.executable, "-c", script, str(own / ".partial-abc")])

        with mock.patch.object(reduce.subprocess, "Popen", side_effect=killed):
            status, errors = self.call_all()
        self.assertEqual(status, 1)
        self.assertIn(f"exit status {-signal.SIGKILL}", errors)
        self.assert_no_partial()
        self.assertIn(("mini-millennium", STARS, "smf.csv", "reduction failed"), self.gaps())

    def test_a_process_killed_after_placing_its_tables_leaves_none(self):
        self.small_box()
        self.add_run(STARS)
        self.add_run(RADIO)
        finished = []

        class KilledAtTheEnd(FakeProcess):
            """A process that does all its work and is killed before it exits."""

            def __init__(self, command):
                super().__init__(command)
                finished.append(self.returncode)
                if command[3].endswith(STARS):
                    self.returncode = -signal.SIGKILL

        with mock.patch.object(reduce.subprocess, "Popen", KilledAtTheEnd):
            status, _ = self.call_all()
        self.assertEqual(finished, [0, 0])  # the tables were in place before the kill
        self.assertEqual(status, 1)
        self.assert_no_partial()
        self.assert_gaps_are_the_missing_tables()
        self.assertIn(("mini-millennium", STARS, "smf.csv", "reduction failed"), self.gaps())

    def test_a_process_that_does_not_start_fails_its_run_only(self):
        self.small_box()
        runs = [self.add_run(name) for name in (EMPTY, STARS, RADIO)]
        for refused in runs:

            class NoProcess(FakeProcess):
                """A process that the system will not start for one of the runs."""

                def __init__(self, command, refused=str(refused)):
                    if command[3] == refused:
                        raise BlockingIOError(errno.EAGAIN, "Resource temporarily unavailable")
                    super().__init__(command)

            for jobs in ("1", "3"):
                with (
                    self.subTest(refused=refused.name, jobs=jobs),
                    mock.patch.object(reduce.subprocess, "Popen", NoProcess),
                ):
                    status, errors = self.call_all("--jobs", jobs)
                    self.assertEqual(status, 1)
                    self.assertIn(f"{refused.name}: reduction failed", errors)
                    self.assert_no_partial()
                    self.assert_gaps_are_the_missing_tables()
                    failed = {row[1] for row in self.gaps() if row[3] == "reduction failed"}
                    self.assertEqual(failed, {refused.name})
                shutil.rmtree(self.product)

    def test_tables_that_cannot_be_placed_are_a_failed_reduction(self):
        self.small_box()
        self.add_run(STARS)
        self.add_run(RADIO)
        target = self.product / "tables" / "mini-millennium" / STARS
        with self.failing_rename(target):
            status, errors = self.call_all()
        self.assertEqual(status, 1)
        self.assertIn(f"mini-millennium/{STARS}: reduction failed", errors)
        self.assert_no_partial()
        self.assert_gaps_are_the_missing_tables()

    def test_a_partial_directory_of_another_is_left_alone(self):
        self.small_box()
        directory = self.add_run(STARS)
        others = [
            self.product / f".partial-mini-millennium-{STARS}-mine" / "keep.txt",
            self.product / ".partial-mine" / "keep.txt",
        ]
        for spoiled in (False, True):
            if spoiled:
                (directory / "output" / "model_001.hdf5").write_bytes(b"not HDF5")
            for path in others:
                path.parent.mkdir(parents=True)
                path.write_text("mine", encoding="utf-8")
            with self.subTest(spoiled=spoiled):
                self.assertEqual(self.call_all()[0], int(spoiled))
                self.assertEqual(
                    [path.read_text(encoding="utf-8") for path in others], ["mine"] * 2
                )
                self.assertEqual(
                    {path.name for path in self.product.iterdir()},
                    {"tables", *(path.parent.name for path in others)},
                )
            shutil.rmtree(self.product)

    def test_an_interruption_stops_the_processes(self):
        self.add_run(STARS)
        self.add_run(RADIO)
        process = mock.Mock()
        process.poll.return_value = None
        with (
            mock.patch.object(reduce.subprocess, "Popen", side_effect=[process, KeyboardInterrupt]),
            self.assertRaises(KeyboardInterrupt),
        ):
            self.call_all("--jobs", "2")
        process.terminate.assert_called_once_with()
        process.wait.assert_called_once_with()
        self.assert_no_partial()


class TestMemory(ReduceCase):
    """What is read from disk and how long it is held."""

    COMMON = {"Type", "Mvir", "CentralMvir", "StarFormationRate"}
    SAGE16_FIELDS = COMMON | set(BARYONS) - {"CGMgas"}

    def setUp(self):
        super().setUp()
        self.small_box()

    def reads(self):
        """Record the galaxy fields of every read from disk, whole-record reads included."""
        requested = []
        read = h5py.Dataset.__getitem__

        def spy(dataset, selection, new_dtype=None):
            if dataset.name.endswith("/Galaxies"):
                dtype = dataset.dtype if new_dtype is None else new_dtype
                requested.append(set(dtype.names))
            return read(dataset, selection, new_dtype=new_dtype)

        return requested, mock.patch.object(h5py.Dataset, "__getitem__", spy)

    def test_only_the_tables_fields_are_read(self):
        for name, fields in (
            (STARS, self.SAGE16_FIELDS),
            (EMPTY, self.SAGE16_FIELDS),
            (JOIN, self.SAGE16_FIELDS | {"CGMgas"}),
        ):
            directory = self.add_run(name)
            with h5py.File(directory / "output" / "model_000.hdf5", "r") as handle:
                stored = set(handle["Snap003/Galaxies"].dtype.names)
            self.assertEqual("SFHMassDisk" in stored, name == JOIN)  # the history array
            requested, spy = self.reads()
            with self.subTest(name), spy:
                self.assertEqual(self.call_run(directory), (0, ""))
                # Two files at each of two snapshots, each read once.
                self.assertEqual(requested, [fields] * 4)

    def test_the_join_reads_two_fields(self):
        pair = [
            reduce.read_ladder_run(self.add_run(RADIO), reduce.read_grid()),
            reduce.read_ladder_run(self.add_run(JOIN), reduce.read_grid()),
        ]
        (self.product / "tables").mkdir(parents=True)
        requested, spy = self.reads()
        with spy:
            reduce.reduce_join(pair, self.product)
        self.assertEqual(requested, [{"UniqueGalaxyID", "StellarMass"}] * 8)

    def test_one_snapshot_is_freed_before_the_next_is_read(self):
        read_snapshot = lt.read_snapshot
        held, most = [], 0

        def watched(output_dir, box, snapshot, fields):
            nonlocal most
            galaxies = read_snapshot(output_dir, box, snapshot, fields)
            held.append((snapshot, weakref.ref(galaxies)))
            most = max(most, len({number for number, ref in held if ref() is not None}))
            return galaxies

        self.add_run(RADIO)
        self.add_run(JOIN)
        with mock.patch.object(lt, "read_snapshot", watched):
            self.assertEqual(self.call_all(), (0, ""))
        self.assertEqual(len(held), 8)  # two runs and the join of both, at two snapshots
        self.assertEqual(most, 1)


class TestSchema(ReduceCase):
    """``SCHEMA.md`` against the tables written."""

    def setUp(self):
        super().setUp()
        self.small_box()
        text = (LADDER_DIR / "SCHEMA.md").read_text(encoding="utf-8")
        self.sections = {}
        for section in re.split(r"^## ", text, flags=re.MULTILINE)[1:]:
            heading, _, body = section.partition("\n")
            if "`" in heading:
                self.assertRegex(heading, r"^`[^`]+`$")
                self.assertNotIn(heading.strip("`"), self.sections)
                self.sections[heading.strip("`")] = body
        self.text = text

    def listed(self, section, title):
        """The backticked first cells of the section's table whose first column is ``title``."""
        (table,) = re.findall(
            rf"^\| {title} \|.*\n\|[-| ]+\|\n((?:\|.*\n)+)", section, flags=re.MULTILINE
        )
        return re.findall(r"^\| `([^`]+)` \|", table, flags=re.MULTILINE)

    def test_headings_and_columns_are_those_of_the_tables_written(self):
        self.add_run(EMPTY)
        self.add_run(RADIO)
        self.add_run(JOIN)
        self.assertEqual(self.call_all(), (0, ""))
        written = {}
        for path in self.product.rglob("*.csv"):
            header = header_of(path)
            self.assertEqual(written.setdefault(path.name, header), header)
        self.assertEqual(set(self.sections), set(written))
        for name, header in written.items():
            with self.subTest(name):
                self.assertEqual(self.listed(self.sections[name], "Column"), header)

        box = self.product / "tables" / "mini-millennium"
        for table, run in (("counts.csv", EMPTY), ("density.csv", JOIN)):
            found = dict.fromkeys(row["quantity"] for row in rows_of(box / run / table))
            with self.subTest(table, what="quantities"):
                self.assertEqual(self.listed(self.sections[table], "Quantity"), list(found))

    def test_sources_are_cited_as_code(self):
        self.assertNotIn("](", self.text)


if __name__ == "__main__":
    unittest.main()
