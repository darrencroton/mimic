#!/usr/bin/env python3
"""Reduce the runs of the pipeline ladder to tables.

Usage:
    reduce.py run RUN_DIR --out PRODUCT_DIR
    reduce.py all --runs RUNS_DIR --out PRODUCT_DIR [--jobs N]

``run`` writes the tables of one run, ``RUN_DIR`` being ``<box>/<run name>`` with the run's
``run.json`` and ``output/``. ``all`` reduces every ladder run under ``RUNS_DIR``, at most ``N`` at
a time and each in its own process, then writes each box's comparison and observed tables, the
runs' costs and the list of missing tables. ``SCHEMA.md`` beside this file describes every table.

The boxes and rungs are those of ``ladder.yaml`` beside this file, boxes in the file's order and
rungs by package and then by rung. Two are derived from it. The empty rung, the only one with
``baryon_hmf.csv``, is ``generate.empty_rung``'s: the first rung of a package of cumulative groups
when it lists no ``entries``, which is to say when it configures no module. The join compares the
last rung of the first package with the first rung of the second, a ladder of exactly those two
packages, ``sage16`` and ``sage26``, having one. A ladder without an empty rung has no ``baryon_hmf.csv`` in
its grid and one of a single package has no join tables. The command refuses to start, before any
run is reduced, for a ladder it cannot place: a package that ``ladder_tables.py`` has no reservoirs
for, a rung whose name does not begin with its package's, a package without rungs, more than one
empty rung, or two packages other than ``sage16`` and ``sage26``, or three or more, or a join
control without a join.

The join control, named by ``ladder.yaml``'s ``join_control``, is a run of the ladder on every box
and no rung: the join rung with some parameters of the first package. Its run is reduced to the
tables of a rung, and two more comparisons are made with ``ladder_tables.join_match``: the join
control against the last rung of the first package (``join_control_match*.csv``, the join tables'
columns) and the join rung against the join control (``join_vs_control_match*.csv``, ratios the
join control's over the join rung's, in columns that name the two runs). A ladder without
``join_control`` has neither its run nor its tables.

Nothing is computed here: ``ladder_tables.py`` returns the rows and this command chooses the runs
and writes them. A table is never overwritten. The tables of one run are written to a temporary
directory beside ``tables`` and renamed into place together, so they are all there or none is.

Exit status: 0 when every reduction succeeded, also when the grid of runs is partial; 1 when a
reduction failed or the costs or the gaps could not be written; 2 when the command refused to start
(or its arguments were wrong).
"""

import argparse
import contextlib
import json
import math
import os
import subprocess
import sys
import tempfile
import time
import traceback
from dataclasses import dataclass
from pathlib import Path

import generate
import ladder_tables as lt

LADDER_FILE = Path(__file__).resolve().with_name("ladder.yaml")
"""The ladder's definition: the one place that names its boxes, packages and rungs."""

JOIN_PACKAGES = ("sage16", "sage26")
"""The two packages whose rungs the join tables compare, in the order of the tables' columns."""

CONTROL_PREFIX = "shipped-"
"""Directories with this prefix hold shipped control runs, which are not rungs and are never
reduced. The join control is not one of them."""

RUN_COSTS_COLUMNS = (
    "box",
    "run",
    "wall_seconds",
    "peak_memory_gb",
    "concurrent_at_start",
    "concurrent_max",
)
GAPS_COLUMNS = ("box", "run", "table", "reason")

RUN_TABLES = {
    "smf.csv": lt.SMF_COLUMNS,
    "baryon_hmf.csv": lt.BARYON_HMF_COLUMNS,
    "shmr.csv": lt.SHMR_COLUMNS,
    "reservoirs.csv": lt.RESERVOIRS_COLUMNS,
    "density.csv": lt.DENSITY_COLUMNS,
    "counts.csv": lt.COUNTS_COLUMNS,
}
JOIN_TABLES = {
    "join_match.csv": lt.JOIN_MATCH_COLUMNS,
    "join_match_bins.csv": lt.JOIN_MATCH_BINS_COLUMNS,
}
JOIN_CONTROL_TABLES = {
    "join_control_match.csv": lt.JOIN_MATCH_COLUMNS,
    "join_control_match_bins.csv": lt.JOIN_MATCH_BINS_COLUMNS,
}

JOIN_VS_CONTROL_NAMES = dict(zip(JOIN_PACKAGES, ("join", "join_control"), strict=True))
"""The runs that the join-against-control tables compare, by the package whose columns
``ladder_tables.join_match`` gives each: the join rung in the first's, the join control in the
second's."""


def named_columns(columns, names):
    """Return ``columns`` with each that ends ``_<package>`` ending ``_<names[package]>`` instead.

    Raises ValueError for a column that names a package of ``JOIN_PACKAGES`` after the renaming, so
    that no column of the result names a package.
    """
    renamed = []
    for column in columns:
        for package, name in names.items():
            if column.endswith(f"_{package}"):
                column = column.removesuffix(package) + name
        if any(package in column for package in JOIN_PACKAGES):
            raise ValueError(f"column {column!r} names a package that {names} does not rename")
        renamed.append(column)
    return tuple(renamed)


JOIN_VS_CONTROL_TABLES = {
    "join_vs_control_match.csv": named_columns(lt.JOIN_MATCH_COLUMNS, JOIN_VS_CONTROL_NAMES),
    "join_vs_control_match_bins.csv": named_columns(
        lt.JOIN_MATCH_BINS_COLUMNS, JOIN_VS_CONTROL_NAMES
    ),
}
OBSERVED_TABLES = {"observed_smf.csv": lt.OBSERVED_SMF_COLUMNS}

RECORD_KEYS = {
    "name": str,
    "box": str,
    "package": str,
    "state": str,
    "wall_seconds": (int, float),
    "peak_memory_gb": (int, float, type(None)),
    "concurrent_at_start": int,
    "concurrent_max": int,
}
"""The keys read from ``run.json``, with their types. The driver records a null peak memory for a
complete run whose log does not give one."""

POLL_SECONDS = 0.1

REDUCTION_FAILED = 1
REFUSED = 2


class Refusal(Exception):
    """A reason not to start; the message names what is wrong."""


# ---------------------------------------------------------------------------------------------
# The ladder
# ---------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Grid:
    """The boxes and rungs of a ladder, the two rung roles derived from it, and its join control.

    Attributes:
        boxes: The boxes, in the order of every product-wide table; also Mimic's simulation
            packages.
        rungs: Every rung, by package and then by rung, in the order of the ladder. A name's prefix
            is the rung's model package.
        empty_rung: The one rung that has ``baryon_hmf.csv``, or None when the ladder has none.
        join_rungs: The two rungs that the join tables compare, the ratios being the second over
            the first, or None when the ladder has no join.
        join_control: The name of the join control's run, which is not a rung, or None when the
            ladder has none. Its name's prefix is its model package, as a rung's is.
    """

    boxes: tuple
    rungs: tuple
    empty_rung: str | None
    join_rungs: tuple | None
    join_control: str | None = None

    @property
    def runs(self):
        """Every run of the ladder on a box, in grid order: the rungs, then the join control."""
        return self.rungs if self.join_control is None else (*self.rungs, self.join_control)


@dataclass(frozen=True)
class Comparison:
    """Two runs of one box that ``ladder_tables.join_match`` compares, and the tables it gives.

    Attributes:
        name: The comparison's run in ``gaps.csv`` and its name in messages.
        runs: The names of the two runs, the ratios being the second's over the first's.
        tables: The columns of its two tables, by file name: the match rows', then the bins'.
    """

    name: str
    runs: tuple
    tables: dict


def comparisons(grid):
    """Return the comparisons of a box of ``grid``, in the order of ``gaps.csv``.

    The join, when the ladder has one; then, when it has a join control, the join control against
    the last rung of the first package (the first of the join's two rungs), and the join rung
    against the join control.
    """
    if grid.join_rungs is None:
        return ()
    found = [Comparison("join", grid.join_rungs, JOIN_TABLES)]
    if grid.join_control is not None:
        last, join = grid.join_rungs
        found.append(Comparison("join-control", (last, grid.join_control), JOIN_CONTROL_TABLES))
        found.append(
            Comparison("join-vs-control", (join, grid.join_control), JOIN_VS_CONTROL_TABLES)
        )
    return tuple(found)


def package_of(rung):
    """Return the model package a rung's name starts with."""
    return rung.partition("-")[0]


def grid_of(ladder):
    """Return the :class:`Grid` of a ladder read by ``generate.load_ladder``.

    Raises :class:`Refusal` for a ladder whose runs this command cannot place.
    """
    packages = {}
    for package, spec in ladder["packages"].items():
        if package not in lt.RESERVOIRS:
            raise Refusal(
                f"package {package!r} of the ladder is not one of {', '.join(lt.RESERVOIRS)}, "
                "the packages whose reservoirs ladder_tables.py knows"
            )
        if not spec["rungs"]:
            raise Refusal(f"package {package!r} of the ladder has no rungs")
        packages[package] = [rung["name"] for rung in spec["rungs"]]
        for name in packages[package]:
            if package_of(name) != package:
                raise Refusal(f"rung {name!r} does not begin with its package's name, {package!r}")
    try:
        empty = generate.empty_rung(ladder)
    except generate.LadderError as error:
        raise Refusal(str(error)) from error
    if len(packages) > 2 or (len(packages) == 2 and tuple(packages) != JOIN_PACKAGES):
        raise Refusal(
            f"the ladder's packages are {', '.join(packages)}; the join tables compare "
            f"{' then '.join(JOIN_PACKAGES)}, or the ladder has one package and no join"
        )
    first, *later = packages.values()
    control = ladder["join_control"]["name"] if "join_control" in ladder else None
    if control is not None and not later:
        raise Refusal(f"the ladder's join control {control!r} needs a join, and it has none")
    return Grid(
        boxes=tuple(ladder["boxes"]),
        rungs=tuple(name for names in packages.values() for name in names),
        empty_rung=empty,
        join_rungs=(first[-1], later[0][0]) if later else None,
        join_control=control,
    )


def read_grid(path=None):
    """Read the :class:`Grid` from ``ladder.yaml`` (:data:`LADDER_FILE` unless ``path`` is given).

    Raises :class:`Refusal` when the file is not a ladder or is one this command cannot place.
    """
    path = LADDER_FILE if path is None else path
    try:
        ladder = generate.load_ladder(Path(path))
    except generate.LadderError as error:
        raise Refusal(f"{path}: is not the ladder's definition: {error}") from error
    return grid_of(ladder)


# ---------------------------------------------------------------------------------------------
# Choosing runs
# ---------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class LadderRun:
    """A complete run of one rung, or of the join control, on one box, with its ``run.json``."""

    directory: Path
    box: str
    name: str
    record: dict

    @property
    def package(self):
        """The run's model package."""
        return package_of(self.name)

    @property
    def output(self):
        """The directory of Mimic's own output."""
        return self.directory / "output"


def read_record(path):
    """Read a ``run.json``, refusing one that is not the sound record of a complete run."""
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise Refusal(f"{path}: cannot be read: {error}") from error
    if not isinstance(record, dict):
        raise Refusal(f"{path}: is not a JSON object")
    missing = [key for key in RECORD_KEYS if key not in record]
    if missing:
        raise Refusal(f"{path}: lacks {', '.join(missing)}")
    if record["state"] != "complete":
        raise Refusal(f"{path}: state is {record['state']!r}, not 'complete'")
    for key, kind in RECORD_KEYS.items():
        value = record[key]
        # bool is a subclass of int, and JSON as Python reads it allows NaN and Infinity.
        if not isinstance(value, kind) or isinstance(value, bool):
            raise Refusal(f"{path}: {key} has the wrong type: {value!r}")
        if isinstance(value, float) and not math.isfinite(value):
            raise Refusal(f"{path}: {key} is {value!r}")
    return record


def read_ladder_run(directory, grid):
    """Return the :class:`LadderRun` in ``directory``, refusing anything not a run of ``grid``.

    A run of ``grid`` is a rung or the join control, on one of its boxes.
    """
    directory = Path(os.path.abspath(directory))
    name, box = directory.name, directory.parent.name
    if name not in grid.runs or box not in grid.boxes:
        raise Refusal(
            f"{directory}: {box}/{name} is not a run of the ladder (a rung or the join control) on "
            "one of the boxes"
        )
    path = directory / "run.json"
    record = read_record(path)
    for key, expected in (("name", name), ("box", box), ("package", package_of(name))):
        if record[key] != expected:
            raise Refusal(f"{path}: {key} is {record[key]!r}, its directory says {expected!r}")
    return LadderRun(directory=directory, box=box, name=name, record=record)


def _subdirectories(directory):
    """Return the directories in ``directory`` by name, without the shipped control runs."""
    found = []
    try:
        for entry in sorted(directory.iterdir()):
            if entry.name.startswith(CONTROL_PREFIX):
                continue
            if entry.is_dir():
                found.append(entry)
            elif entry.is_symlink():
                # A run whose link is broken must not pass for one that was never made.
                raise Refusal(f"{entry}: is a link to no directory")
    except OSError as error:
        raise Refusal(f"{directory}: cannot be listed: {error}") from error
    return found


def find_runs(runs_dir, grid):
    """Return every :class:`LadderRun` under ``runs_dir`` by (box, name), in grid order.

    Refuses a directory that is neither a shipped control nor a run of ``grid`` on one of its
    boxes. A box's join control follows its last rung.
    """
    if not os.path.isdir(runs_dir):
        raise Refusal(f"{runs_dir}: no such directory, or it cannot be reached")
    found = {}
    for box in _subdirectories(runs_dir):
        if box.name not in grid.boxes:
            raise Refusal(f"{box}: is not one of the boxes")
        for directory in _subdirectories(box):
            found[box.name, directory.name] = read_ladder_run(directory, grid)
    return {
        place: found[place]
        for box in grid.boxes
        for name in grid.runs
        if (place := (box, name)) in found
    }


# ---------------------------------------------------------------------------------------------
# Placing tables
# ---------------------------------------------------------------------------------------------


@contextlib.contextmanager
def _temporary_directory(product):
    """Give a temporary directory beside ``tables``, removed on leaving the context.

    One that cannot be removed is reported and no more: the tables already renamed out of it stand.
    """
    with tempfile.TemporaryDirectory(
        prefix=".partial-", dir=product, ignore_cleanup_errors=True
    ) as name:
        yield Path(name)
    if os.path.lexists(name):
        print(f"reduce.py: {name}: could not be removed", file=sys.stderr)


def place_files(product, box, columns, rows):
    """Write tables and rename them into ``tables``, or into ``tables/<box>`` unless box is None.

    ``columns`` and ``rows`` are by file name. Nothing is renamed until every table is written, and
    a rename that fails takes back those before it, so the tables are all there or none is.
    """
    target = product / "tables" if box is None else product / "tables" / box
    target.mkdir(exist_ok=True)
    with _temporary_directory(product) as partial:
        for name, header in columns.items():
            lt.write_table(partial / name, header, rows[name])
        placed = []
        try:
            for name in columns:
                (partial / name).rename(target / name)
                placed.append(target / name)
        except BaseException:
            for path in placed:
                path.unlink()
            raise


def place_run(product, run, rows):
    """Write a run's tables and rename their directory to ``tables/<box>/<run name>``."""
    target = product / "tables" / run.box / run.name
    with _temporary_directory(product) as partial:
        # A directory of its own, because the temporary one is readable by its owner only.
        directory = partial / run.name
        directory.mkdir()
        for name, table_rows in rows.items():
            lt.write_table(directory / name, RUN_TABLES[name], table_rows)
        target.parent.mkdir(parents=True, exist_ok=True)
        directory.rename(target)


# ---------------------------------------------------------------------------------------------
# Reductions
# ---------------------------------------------------------------------------------------------


def rung_tables(rung, grid):
    """Return the file names of a rung's tables, in order."""
    return tuple(name for name in RUN_TABLES if name != "baryon_hmf.csv" or rung == grid.empty_rung)


def run_fields(rung, grid):
    """Return every galaxy field that the tables of ``rung`` use, each once."""
    package = package_of(rung)
    fields = (
        *lt.SMF_FIELDS,
        *(lt.BARYON_HMF_FIELDS if rung == grid.empty_rung else ()),
        *lt.SHMR_FIELDS,
        *lt.reservoir_fields(package),
        *lt.density_fields(package),
        *lt.COUNTS_FIELDS,
    )
    return tuple(dict.fromkeys(fields))


def _output_snapshots(run, box):
    """Return the output snapshots of a run, refusing a run that has none."""
    snapshots = lt.read_run(run.output, box).snapshots
    if not snapshots:
        raise lt.ReductionError(f"{run.output}: no output snapshot")
    return snapshots


def _run_snapshot(run, box, snapshot, fields, baryon_fraction):
    """Return the rows of a run's tables at one snapshot, by file name.

    A function of its own so that one snapshot's galaxies are freed before the next are read.
    """
    galaxies = lt.read_snapshot(run.output, box, snapshot, fields)
    rows = {
        "smf.csv": lt.stellar_mass_function(galaxies),
        "shmr.csv": lt.stellar_to_halo_relation(galaxies),
        "reservoirs.csv": lt.reservoir_sums(galaxies, run.package),
        "density.csv": lt.cosmic_densities(galaxies, run.package),
        "counts.csv": lt.galaxy_counts(galaxies, baryon_fraction),
    }
    if baryon_fraction is not None:
        rows["baryon_hmf.csv"] = lt.baryon_mass_function(galaxies, baryon_fraction)
    return rows


def reduce_run(run, product, grid):
    """Reduce one run and place its tables."""
    box = lt.read_box(run.box)
    baryon_fraction = lt.read_baryon_fraction(run.box) if run.name == grid.empty_rung else None
    fields = run_fields(run.name, grid)
    rows = {name: [] for name in rung_tables(run.name, grid)}
    for snapshot in _output_snapshots(run, box):
        for name, more in _run_snapshot(run, box, snapshot, fields, baryon_fraction).items():
            rows[name].extend(more)
    place_run(product, run, rows)


def _join_snapshot(pair, box, snapshot):
    """Return the rows of a pair's two tables at one snapshot, freeing the galaxies after it."""
    return lt.join_match(
        *(lt.read_snapshot(run.output, box, snapshot, lt.JOIN_FIELDS) for run in pair)
    )


def reduce_join(pair, product, tables=JOIN_TABLES):
    """Compare two runs of a box with ``ladder_tables.join_match`` and place the two tables.

    ``tables`` gives the tables' file names and columns, the match rows' then the bins', as a
    :class:`Comparison` does; the join tables unless it is given.
    """
    box = lt.read_box(pair[0].box)
    rows = {name: [] for name in tables}
    for snapshot in _output_snapshots(pair[0], box):
        for name, more in zip(tables, _join_snapshot(pair, box, snapshot), strict=True):
            rows[name].extend(more)
    place_files(product, pair[0].box, tables, rows)


def reduce_observed(box, product):
    """Convert the observed mass function to the units of ``box`` and place its table."""
    rows = {"observed_smf.csv": lt.observed_mass_function(lt.read_box(box).hubble_h)}
    place_files(product, box, OBSERVED_TABLES, rows)


def _succeeds(function, failure, *arguments):
    """Call a function and return whether it succeeded, reporting ``failure`` if it did not.

    Any exception is a failure and none is passed on, so that one bad run does not stop the others.
    """
    try:
        function(*arguments)
    except lt.ReductionError as error:
        print(f"reduce.py: {failure}: {error}", file=sys.stderr)
    except Exception:
        print(f"reduce.py: {failure}:", file=sys.stderr)
        traceback.print_exc()
    else:
        return True
    return False


def reduce_side_by_side(runs, product, jobs):
    """Reduce ``runs``, at most ``jobs`` at a time, each in a process of its own.

    Each process is given a product directory of its own, inside a temporary one, and its tables
    are moved to ``product`` only once it has succeeded. So nothing that a process leaves, however
    it ends, is taken for a table, and only what was made here is removed.

    Returns the (box, name) of every run whose reduction failed.
    """
    waiting, running, failed = list(runs), [], set()

    def fail(run, why):
        failed.add((run.box, run.name))
        print(f"reduce.py: {run.box}/{run.name}: reduction failed: {why}", file=sys.stderr)

    with _temporary_directory(product) as partial:
        try:
            while waiting or running:
                while waiting and len(running) < jobs:
                    run = waiting.pop(0)
                    own = partial / f"{run.box}-{run.name}"
                    command = [sys.executable, os.path.abspath(__file__), "run"]
                    command += [str(run.directory), "--out", str(own)]
                    try:
                        running.append((run, own, subprocess.Popen(command)))
                    except OSError as error:
                        fail(run, f"its process did not start: {error}")
                finished = [entry for entry in running if entry[2].poll() is not None]
                if running and not finished:
                    time.sleep(POLL_SECONDS)
                for entry in finished:
                    running.remove(entry)
                    run, own, process = entry
                    if process.returncode != 0:
                        fail(run, f"exit status {process.returncode}")
                        continue
                    place = Path("tables", run.box, run.name)
                    try:
                        (product / place).parent.mkdir(exist_ok=True)
                        (own / place).rename(product / place)
                    except OSError as error:
                        fail(run, f"its tables could not be placed: {error}")
        finally:
            # Only an interruption leaves processes here.
            for _, _, process in running:
                process.terminate()
            for _, _, process in running:
                process.wait()
    return failed


# ---------------------------------------------------------------------------------------------
# The two tables of the whole product
# ---------------------------------------------------------------------------------------------


def cost_rows(runs):
    """Return the ``run_costs.csv`` rows: what each run's ``run.json`` says it took.

    A peak memory the driver could not record is ``nan``, as every undefined value is.
    """
    rows = []
    for run in runs:
        costs = [run.record[key] for key in RUN_COSTS_COLUMNS[2:]]
        rows.append((run.box, run.name, *(math.nan if cost is None else cost for cost in costs)))
    return rows


def gap_rows(runs, failed, grid):
    """Return the ``gaps.csv`` rows: every missing table of the full grid, with the reason.

    ``runs`` and ``failed`` hold the (box, name) of the runs found and of the reductions that
    failed, a box's comparisons being named as :func:`comparisons` names them and its observed
    table ``observed``. A box's groups are its rungs, its join control, its comparisons and its
    observed table, in that order.
    """
    rows = []
    for box in grid.boxes:
        groups = [(name, rung_tables(name, grid), (name,), "no run") for name in grid.runs]
        groups += [
            (comparison.name, comparison.tables, comparison.runs, "partner missing")
            for comparison in comparisons(grid)
        ]
        groups.append(("observed", OBSERVED_TABLES, (), ""))
        for name, tables, needed, absent in groups:
            if any((box, rung) not in runs for rung in needed):
                reason = absent
            elif (box, name) in failed:
                reason = "reduction failed"
            else:
                continue
            rows.extend((box, name, table, reason) for table in tables)
    return rows


# ---------------------------------------------------------------------------------------------
# The commands
# ---------------------------------------------------------------------------------------------


def command_run(run_dir, product):
    """Write the tables of one run; return the exit status."""
    grid = read_grid()
    run = read_ladder_run(run_dir, grid)
    target = product / "tables" / run.box / run.name
    if os.path.lexists(target):
        raise Refusal(f"{target}: already exists")
    _make_product(product)
    succeeded = _succeeds(reduce_run, f"{run.box}/{run.name}: reduction failed", run, product, grid)
    return 0 if succeeded else REDUCTION_FAILED


def command_all(runs_dir, product, jobs):
    """Write every table that the runs under ``runs_dir`` allow; return the exit status."""
    grid = read_grid()
    runs = find_runs(runs_dir, grid)
    if os.path.lexists(product / "tables"):
        raise Refusal(f"{product / 'tables'}: already exists")
    _make_product(product)
    try:
        (product / "tables").mkdir()
    except OSError as error:
        raise Refusal(f"{product / 'tables'}: cannot be made: {error}") from error

    failed = reduce_side_by_side(runs.values(), product, jobs)
    for box in grid.boxes:
        for comparison in comparisons(grid):
            failure = f"{box}/{comparison.name}: reduction failed"
            pair = [runs[box, name] for name in comparison.runs if (box, name) in runs]
            if len(pair) == 2 and not _succeeds(
                reduce_join, failure, pair, product, comparison.tables
            ):
                failed.add((box, comparison.name))
        failure = f"{box}/observed: reduction failed"
        if not _succeeds(reduce_observed, failure, box, product):
            failed.add((box, "observed"))

    gaps = gap_rows(runs, failed, grid)
    written = [
        _succeeds(place_files, f"{name}: not written", product, None, {name: columns}, {name: rows})
        for name, columns, rows in (
            ("run_costs.csv", RUN_COSTS_COLUMNS, cost_rows(runs.values())),
            ("gaps.csv", GAPS_COLUMNS, gaps),
        )
    ]
    print(f"{len(runs)} run(s), {len(failed)} failed reduction(s), {len(gaps)} gap(s)")
    return REDUCTION_FAILED if failed or not all(written) else 0


def _make_product(product):
    """Make the product directory unless it is there."""
    try:
        product.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise Refusal(f"{product}: cannot be made: {error}") from error


def _absolute(text):
    """Return a path argument as an absolute path, its links kept."""
    return Path(os.path.abspath(text))


def _positive(text):
    """Return a positive integer argument."""
    value = int(text)
    if value < 1:
        raise ValueError(text)
    return value


def main(arguments=None):
    """Run the command line and return its exit status."""
    parser = argparse.ArgumentParser(description="Reduce the runs of the pipeline ladder to tables")
    commands = parser.add_subparsers(dest="command", required=True)
    one = commands.add_parser("run", help="write the tables of one run")
    one.add_argument("run_dir", metavar="RUN_DIR", type=_absolute)
    every = commands.add_parser("all", help="write every table of every ladder run")
    every.add_argument("--runs", metavar="RUNS_DIR", type=_absolute, required=True)
    every.add_argument("--jobs", metavar="N", type=_positive, default=1, help="runs side by side")
    for command in (one, every):
        command.add_argument("--out", metavar="PRODUCT_DIR", type=_absolute, required=True)
    options = parser.parse_args(arguments)
    try:
        if options.command == "run":
            return command_run(options.run_dir, options.out)
        return command_all(options.runs, options.out, options.jobs)
    except Refusal as error:
        print(f"reduce.py: refused: {error}", file=sys.stderr)
        return REFUSED


if __name__ == "__main__":
    sys.exit(main())
