#!/usr/bin/env python3
"""Draw the pipeline ladder's first-look figures from the reducer's tables.

Usage:
    plot.py --product PRODUCT_DIR --figures FIGURES_DIR [--box BOX ...]

For each box it draws four figures, each as PNG at 200 dpi and as PDF, named
``<figure>_<box>.<ext>``, and writes ``captions.md`` beside them with a draft caption for each:

    smf_ladder     the stellar mass function, four panels (the two packages by two redshifts)
    shmr_ladder    the median stellar mass of centrals against halo mass, the same four panels
    sfrd_ladder    the cosmic star formation rate density against redshift, a panel per package
    budget_ladder  the cosmic density of each reservoir at the lowest redshift, a panel per package

``PRODUCT_DIR`` is the reducer's output, with ``tables/<box>/<rung>/`` beneath it. The boxes are
those named with ``--box`` or, by default, every box that has the directory of at least one rung.
The names and order of the rungs come from ``ladder.yaml`` beside this file. The join control that
``ladder.yaml`` names under ``join_control`` is not a rung: its ``smf.csv``, ``shmr.csv`` and
``density.csv`` are read from ``tables/<box>/<join control>/``, and it is drawn as a curve of its
own beside the join rung, in the join rung's package's panels of ``smf_ladder``, ``shmr_ladder``
and ``sfrd_ladder``, and not in ``budget_ladder``, whose axis is the rungs. Any other directory
under a box that is not a rung of the ladder (a shipped control's, say) is ignored. Only
``smf.csv``, ``baryon_hmf.csv``, ``shmr.csv``, ``density.csv`` and ``observed_smf.csv`` are read.

Nothing is computed here: a value is drawn as the table gives it, multiplied by the one constant
that takes the table's unit to the axis's, and a bin is placed at the geometric mean of its edges.
A value on the vertical axis that is not finite and above zero (zero, negative, infinite or
``nan``) is not drawn and its line breaks there. A rung, or the join control, whose curve in a
panel is drawn exactly as an earlier rung's (the same points, with the same breaks between them)
lies on it, and is marked ``(= <earlier rung>)`` in the legend and listed in the caption under
"Curves that coincide exactly with an earlier one, so not seen separately:". In the budget figure a
rung is a position of its own, so a rung with at least one drawn density whose densities equal an
earlier rung's exactly is marked ``(= <earlier rung>)`` on its tick and listed under "Rungs whose
densities equal an earlier rung's exactly:", and is not said to lie on it; a rung with no drawn
density is marked as equal to none. ``SCHEMA.md`` describes every table, and the plan of the
figures' rules is in the constants below.

Exit status: 0 when the figures were written, also when a table is missing or a value lies outside
an axis (a table that is missing is reported on standard error; a value outside an axis on standard
error and, as a list under "Values outside the axes, so not seen:", in the figure's caption); 1 when
there is nothing to draw, a table is unreadable, two tables disagree on a redshift or a figure
cannot be written; 2 when the command refused to start: it was called wrongly or a file it would
write already exists, so that a second call goes to another figures directory. Every table the
figures use, of every box drawn, is read and checked before anything is drawn, so an error leaves
no figure and no ``captions.md``, and the figures directory is made only once every check has
passed.
"""

import argparse
import contextlib
import csv
import io
import math
import os
import sys
import textwrap
from dataclasses import dataclass, field
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import generate  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib import colormaps, rc_context  # noqa: E402
from matplotlib.backends.backend_agg import FigureCanvasAgg  # noqa: E402
from matplotlib.colors import to_hex  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.patches import Patch  # noqa: E402

LADDER_FILE = Path(__file__).resolve().with_name("ladder.yaml")
"""The ladder's definition: the boxes, and the rungs of each package in order."""

SCRIPT = "experiments/lab-ladder/plot.py"
"""The script's repository path, as the captions name it."""

DPI = 200
"""The resolution of every PNG."""

FIGURES = ("smf_ladder", "shmr_ladder", "sfrd_ladder", "budget_ladder")
FORMATS = ("png", "pdf")
CAPTIONS_FILE = "captions.md"

# ---------------------------------------------------------------------------------------------
# The tables: SCHEMA.md's headers, and the units the script scales by
# ---------------------------------------------------------------------------------------------

SMF_COLUMNS = (
    "snapshot",
    "redshift",
    "mass_lo",
    "mass_hi",
    "count",
    "count_type_0",
    "count_type_1",
    "count_type_2",
    "number_density",
)
BARYON_HMF_COLUMNS = (
    "snapshot",
    "redshift",
    "mass_lo",
    "mass_hi",
    "count",
    "number_density",
    "baryon_fraction",
)
SHMR_COLUMNS = (
    "snapshot",
    "redshift",
    "mvir_lo",
    "mvir_hi",
    "centrals",
    "centrals_zero_stellar_mass",
    "stellar_mass_median",
    "stellar_mass_p16",
    "stellar_mass_p84",
)
DENSITY_COLUMNS = ("snapshot", "redshift", "quantity", "unit", "density")
OBSERVED_COLUMNS = ("mass", "phi", "sigma_phi", "phi_min", "phi_max", "n_gal")

RESERVOIRS = {
    "sage16": ("HotGas", "ColdGas", "EjectedGas", "StellarMass", "ICS", "BlackHoleMass"),
    "sage26": ("HotGas", "ColdGas", "EjectedGas", "StellarMass", "ICS", "BlackHoleMass", "CGMgas"),
}
"""The baryon reservoirs of each package, in ``SCHEMA.md``'s order."""

SFR_QUANTITY = "StarFormationRate"
SFR_TABLE_UNIT = "Msun/yr per (Mpc/h)^3"
RESERVOIR_TABLE_UNIT = "1e10 Msun/h per (Mpc/h)^3"
DENSITY_UNITS = {
    SFR_QUANTITY: SFR_TABLE_UNIT,
    **{q: RESERVOIR_TABLE_UNIT for q in RESERVOIRS["sage26"]},
}
"""Every quantity of ``density.csv`` with the unit the script scales by."""

OBSERVED_LOWER_LIMIT_ROWS = 15
"""The first rows of ``observed_smf.csv``, which ``SCHEMA.md`` calls lower limits."""

# The factors from a table's unit to its axis's. Masses: 1e10 Msun/h to Msun/h. Number density:
# (Mpc/h)^-3 dex^-1 is h^3 Mpc^-3 dex^-1, one for one. Star formation rate density: Msun/yr per
# (Mpc/h)^3 is Msun/yr h^3 Mpc^-3, one for one. Mass density: 1e10 Msun/h per (Mpc/h)^3 is
# 1e10 h^2 Msun Mpc^-3.
MASS_FACTOR = 1e10
NUMBER_DENSITY_FACTOR = 1.0
SFR_DENSITY_FACTOR = 1.0
MASS_DENSITY_FACTOR = 1e10

# ---------------------------------------------------------------------------------------------
# The figures' rules
# ---------------------------------------------------------------------------------------------

SMF_XLIM = (10.0**6.5, 1e14)
SMF_YLIM = (1e-8, 10.0)
SHMR_XLIM = (1e10, 1e16)
SHMR_YLIM = (1e6, 1e13)
SFRD_XLIM = (-0.2, 8.0)
SFRD_YLIM = (1e-3, 1e1)
BUDGET_YLIM = (1e4, 1e11)
"""The axis limits, the same for every box and every package, so that figures of different boxes
compare by eye. The mass function's limits frame the stellar masses and number densities of
galaxies, and the baryon masses of halos. The stellar-to-halo limits frame halo masses and the
median stellar masses of their centrals; medians below the lower limit are left outside by choice.
The redshift axis runs from just below zero to 8, and the density limits span several decades about
the cosmic star formation rate density and the reservoirs' densities. A limit is never set from the
data it frames: a value outside an axis is not drawn, is reported on standard error and is listed
in the figure's caption under "Values outside the axes, so not seen:"."""

HIGH_REDSHIFT_TARGET = 2.0

RUNG_COLORMAP = "viridis"
RUNG_COLOR_RANGE = (0.1, 0.9)
RUNG_LINESTYLES = ("-", "--", "-.")
BARYON_COLOR = "black"
BARYON_LINESTYLE = ":"
BARYON_LINEWIDTH = 3.2
RUNG_LINEWIDTH = 1.6
BARYON_LABEL = "Baryon fraction x halo mass function (baryon mass)"
OBSERVED_COLOR = "#D55E00"
JOIN_CONTROL_COLOR = "#CC79A7"
JOIN_CONTROL_LINESTYLE = (0, (6, 2, 1, 2, 1, 2))
JOIN_CONTROL_LINEWIDTH = 2.0
JOIN_CONTROL_MARKER = "s"
JOIN_CONTROL_LOOK = "reddish-purple dash-dot-dot line with square markers"
"""The join control's curve: a colour that is no rung's, the baryon line's or the observed series',
a dash pattern that is no rung's and not the baryon line's dots, and a square at every drawn value,
a shape no rung's curve has (a rung's lone value is a dot, and the rungs of ``sfrd_ladder`` have
circles). ``JOIN_CONTROL_LOOK`` is how the captions describe it."""
JOIN_CONTROL_RULE_WORDS = {
    "shipped": "for the box",
    "shipped_times_hubble_h": "times the box's `hubble_h`",
}
"""How a caption words each rule of ``join_control.parameters``: the words after "at <package>'s
shipped value"."""
OBSERVED_LABEL = (
    "Baldry, Glazebrook & Driver 2008; mean of Kroupa and Chabrier masses, no shift; "
    "h = 0.7 converted to the box's h"
)
OBSERVED_WRAP = 40
"""The legend's line width for the observed label, which leaves no line of one short word."""
OBSERVED_ARROW_FACTOR = 2.0
"""The length of a lower limit's arrow, as a factor of its value; presentation only."""
RESERVOIR_COLORS = {
    "HotGas": "#D55E00",
    "ColdGas": "#0072B2",
    "EjectedGas": "#56B4E9",
    "StellarMass": "#000000",
    "ICS": "#CC79A7",
    "BlackHoleMass": "#E69F00",
    "CGMgas": "#009E73",
}
"""The Okabe-Ito palette without its yellow, the same in both packages."""

SMF_X_LABEL = "Stellar mass (Msun/h)"
SMF_Y_LABEL = "Number density (h^3 Mpc^-3 dex^-1)"
SHMR_X_LABEL = "Halo mass Mvir (Msun/h)"
SHMR_Y_LABEL = "Median stellar mass of centrals (Msun/h)"
SFRD_X_LABEL = "Redshift"
SFRD_Y_LABEL = "Star formation rate density (Msun/yr h^3 Mpc^-3)"
BUDGET_X_LABEL = "Ladder rung"
BUDGET_Y_LABEL = "Mass density of each reservoir (h^2 Msun Mpc^-3)"

NO_TABLE = "(no table)"
NOTHING = "(none)"

RC = {
    "font.family": "DejaVu Sans",
    "font.size": 10,
    "axes.titlesize": 11,
    "axes.labelsize": 10,
    "axes.grid": True,
    "grid.alpha": 0.25,
    "pdf.fonttype": 42,
    "savefig.facecolor": "white",
}
"""Matplotlib's own bundled font and no style sheet, so that nothing is looked for or fetched."""


class PlotError(Exception):
    """A reason the figures cannot be drawn (exit status 1); the message names what is wrong."""


class TableAbsent(Exception):
    """A table whose file does not exist."""


# ---------------------------------------------------------------------------------------------
# The ladder
# ---------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class JoinControl:
    """The ladder's ``join_control``: its run's name, the join rung it is made from, the package
    whose shipped values it takes, and the rule of each parameter it sets, in the file's order."""

    name: str
    rung: str
    package: str
    parameters: dict


@dataclass(frozen=True)
class Ladder:
    """The boxes, the rungs of each model package in ladder order, the empty rung, if any, and the
    join control, if any."""

    boxes: tuple
    packages: dict
    empty_rung: str | None = None
    join_control: JoinControl | None = None

    @property
    def rungs(self):
        """Return every rung, in ladder order."""
        return tuple(rung for rungs in self.packages.values() for rung in rungs)


def package_of(rung):
    """Return the model package a rung's name starts with."""
    return rung.partition("-")[0]


def short_name(rung):
    """Return a rung's name without its package, its hyphens written as spaces."""
    return rung.partition("-")[2].replace("-", " ")


def read_ladder(path=LADDER_FILE):
    """Read the boxes, rungs by package, empty rung and join control from ``ladder.yaml``.

    The file is read and checked, and its empty rung derived, by the generator's own functions.
    """
    try:
        document = generate.load_ladder(Path(path))
        boxes = tuple(document["boxes"])
        packages = {
            package: tuple(rung["name"] for rung in body["rungs"])
            for package, body in document["packages"].items()
        }
        empty = generate.empty_rung(document)
        control = None
        if "join_control" in document:
            spec = document["join_control"]
            control = JoinControl(
                name=spec["name"],
                rung=spec["rung"],
                package=spec["package"],
                parameters=dict(spec["parameters"]),
            )
    except (generate.LadderError, KeyError, TypeError, AttributeError) as error:
        raise PlotError(f"{path}: is not the ladder's definition: {error}") from error
    for package, rungs in packages.items():
        for rung in rungs:
            if package_of(rung) != package:
                raise PlotError(f"{path}: rung {rung} is not of package {package}")
    return Ladder(boxes=boxes, packages=packages, empty_rung=empty, join_control=control)


def rung_styles(ladder):
    """Return each rung's ``(colour, line style)``, fixed by its place in its package's ladder."""
    colormap = colormaps[RUNG_COLORMAP]
    styles = {}
    for rungs in ladder.packages.values():
        count = len(rungs)
        for place, rung in enumerate(rungs):
            fraction = 0.5 if count == 1 else place / (count - 1)
            low, high = RUNG_COLOR_RANGE
            colour = to_hex(colormap(low + (high - low) * fraction))
            styles[rung] = (colour, RUNG_LINESTYLES[place % len(RUNG_LINESTYLES)])
    return styles


# ---------------------------------------------------------------------------------------------
# Reading the tables
# ---------------------------------------------------------------------------------------------


@dataclass
class Table:
    """A table as read: ``data`` by snapshot (a binned table's columns as arrays, ``density.csv``'s
    values by quantity), or by column name for the observed table, which has no snapshots."""

    path: str
    redshift: dict
    data: dict
    baryon_fraction: str = None

    def has(self, snapshot):
        """Return whether the table has rows at ``snapshot``."""
        return snapshot in self.data


def _number(path, line, column, cell):
    """Return ``cell`` as a finite number or ``nan``, refusing anything else."""
    try:
        value = float(cell)
    except ValueError:
        raise PlotError(f"{path}: line {line}: {column} is {cell!r}, not a number") from None
    if math.isinf(value):
        raise PlotError(f"{path}: line {line}: {column} is {cell!r}")
    return value


def _read_rows(file, path, columns, text_columns=()):
    """Return the rows of a table as dicts, with each ``redshift`` also as its text.

    ``path`` names the table in messages. Raises :class:`TableAbsent` when the file is not there,
    and :class:`PlotError` when it is not the table that ``columns`` and the cell types describe.
    """
    try:
        raw = Path(file).read_bytes()
    except FileNotFoundError:
        raise TableAbsent(path) from None
    except OSError as error:
        raise PlotError(f"{path}: cannot be read: {error}") from error
    try:
        rows = list(csv.reader(io.StringIO(raw.decode("utf-8"), newline="")))
    except (UnicodeDecodeError, csv.Error) as error:
        raise PlotError(f"{path}: cannot be read: {error}") from error
    if not rows or tuple(rows[0]) != tuple(columns):
        raise PlotError(f"{path}: its header is not {','.join(columns)}")
    parsed = []
    for line, cells in enumerate(rows[1:], start=2):
        if len(cells) != len(columns):
            raise PlotError(f"{path}: line {line}: {len(cells)} cells for {len(columns)} columns")
        row = {}
        for column, cell in zip(columns, cells, strict=True):
            if column in text_columns:
                row[column] = cell
            elif column == "snapshot":
                try:
                    row[column] = int(cell)
                except ValueError:
                    raise PlotError(f"{path}: line {line}: snapshot is {cell!r}") from None
            else:
                row[column] = _number(path, line, column, cell)
                if column == "redshift" and math.isnan(row[column]):
                    raise PlotError(f"{path}: line {line}: redshift is {cell!r}, not a number")
        if "redshift" in row:
            row["redshift_text"] = cells[columns.index("redshift")]
        parsed.append(row)
    return parsed


def _snapshots(rows, path):
    """Return the rows grouped by snapshot, in order of appearance, and each snapshot's redshift."""
    groups, redshift = {}, {}
    for row in rows:
        snapshot, value = row["snapshot"], row["redshift"]
        if snapshot not in redshift:
            redshift[snapshot] = (value, row["redshift_text"])
        elif redshift[snapshot][0] != value:
            raise PlotError(
                f"{path}: snapshot {snapshot} has redshifts {redshift[snapshot][1]} "
                f"and {row['redshift_text']}"
            )
        groups.setdefault(snapshot, []).append(row)
    return groups, redshift


def _binned(file, path, columns, lo, hi, values):
    """Read a table of mass bins: per snapshot, the ``lo`` and ``hi`` edges and ``values``."""
    rows = _read_rows(file, path, columns)
    groups, redshift = _snapshots(rows, path)
    data = {}
    for snapshot, group in groups.items():
        arrays = {name: np.array([row[name] for row in group]) for name in (lo, hi, *values)}
        if not (np.all(arrays[lo] > 0) and np.all(arrays[hi] > arrays[lo])):
            raise PlotError(f"{path}: snapshot {snapshot}: a bin's edges are not 0 < low < high")
        data[snapshot] = {"lo": arrays[lo], "hi": arrays[hi]} | {v: arrays[v] for v in values}
    return Table(path, redshift, data)


def read_smf(file, path):
    """Read an ``smf.csv``."""
    return _binned(file, path, SMF_COLUMNS, "mass_lo", "mass_hi", ("number_density",))


def read_baryon_hmf(file, path):
    """Read a ``baryon_hmf.csv``, keeping its baryon fraction as written."""
    rows = _read_rows(file, path, BARYON_HMF_COLUMNS, text_columns=("baryon_fraction",))
    if not rows:
        return Table(path, {}, {})
    texts = {row["baryon_fraction"] for row in rows}
    if len(texts) != 1:
        raise PlotError(f"{path}: baryon_fraction is not one value in every row")
    fraction = texts.pop()
    _number(path, 2, "baryon_fraction", fraction)
    for row in rows:
        row["baryon_fraction"] = 0.0
    groups, redshift = _snapshots(rows, path)
    data = {}
    for snapshot, group in groups.items():
        lo = np.array([row["mass_lo"] for row in group])
        hi = np.array([row["mass_hi"] for row in group])
        if not (np.all(lo > 0) and np.all(hi > lo)):
            raise PlotError(f"{path}: snapshot {snapshot}: a bin's edges are not 0 < low < high")
        density = np.array([row["number_density"] for row in group])
        data[snapshot] = {"lo": lo, "hi": hi, "number_density": density}
    return Table(path, redshift, data, baryon_fraction=fraction)


def read_shmr(file, path):
    """Read a ``shmr.csv``."""
    return _binned(
        file,
        path,
        SHMR_COLUMNS,
        "mvir_lo",
        "mvir_hi",
        ("stellar_mass_median", "stellar_mass_p16", "stellar_mass_p84"),
    )


def read_density(file, path):
    """Read a ``density.csv``: per snapshot, the density of each quantity in the table's unit."""
    rows = _read_rows(file, path, DENSITY_COLUMNS, text_columns=("quantity", "unit"))
    groups, redshift = _snapshots(rows, path)
    data = {}
    for snapshot, group in groups.items():
        values = {}
        for row in group:
            quantity = row["quantity"]
            if quantity not in DENSITY_UNITS:
                raise PlotError(f"{path}: quantity {quantity!r} is not one of SCHEMA.md's")
            if row["unit"] != DENSITY_UNITS[quantity]:
                raise PlotError(
                    f"{path}: {quantity} is in {row['unit']!r}, "
                    f"the script scales from {DENSITY_UNITS[quantity]!r}"
                )
            if quantity in values:
                raise PlotError(f"{path}: snapshot {snapshot} has {quantity} twice")
            values[quantity] = row["density"]
        data[snapshot] = values
    return Table(path, redshift, data)


def read_observed(file, path):
    """Read an ``observed_smf.csv``, which has no snapshot."""
    rows = _read_rows(file, path, OBSERVED_COLUMNS)
    data = {name: np.array([row[name] for row in rows]) for name in OBSERVED_COLUMNS}
    if not np.all(data["mass"] > 0):
        raise PlotError(f"{path}: a mass is not above zero")
    return Table(path, {}, data)


READERS = {
    "smf.csv": read_smf,
    "baryon_hmf.csv": read_baryon_hmf,
    "shmr.csv": read_shmr,
    "density.csv": read_density,
}

TABLE_FIGURES = {
    "smf.csv": ("smf_ladder",),
    "baryon_hmf.csv": ("smf_ladder",),
    "shmr.csv": ("shmr_ladder",),
    "density.csv": ("sfrd_ladder", "budget_ladder"),
    "observed_smf.csv": ("smf_ladder",),
}
"""Which figures a table is drawn on."""

SNAPSHOT_FIGURES = {
    "smf.csv": ("smf_ladder",),
    "baryon_hmf.csv": ("smf_ladder",),
    "shmr.csv": ("shmr_ladder",),
    "density.csv": ("budget_ladder",),
}
"""Which figures need a table to have the chosen snapshots; ``sfrd_ladder`` uses every one."""

JOIN_CONTROL_FIGURES = {
    "smf.csv": ("smf_ladder",),
    "shmr.csv": ("shmr_ladder",),
    "density.csv": ("sfrd_ladder",),
}
"""Which figures a table of the join control is drawn on; ``budget_ladder`` draws no control."""


@dataclass(frozen=True)
class Absent:
    """A table that a figure leaves out: its file is absent, or it lacks a chosen snapshot."""

    path: str
    figures: tuple
    snapshot: int = None
    reason: str = None
    """Why there is no table to read, when the ladder has no file to name for it."""

    @property
    def caption_note(self):
        """The words after the path in a caption."""
        if self.reason is not None:
            return f": {self.reason}"
        return "" if self.snapshot is None else f": no table for snapshot {self.snapshot}"

    def __str__(self):
        if self.reason is not None:
            return f"{self.path}: {self.reason}"
        if self.snapshot is None:
            return f"{self.path}: no table"
        return f"{self.path}: no table for snapshot {self.snapshot}"


@dataclass
class BoxData:
    """Every table of one box, as read, with the snapshots chosen once for the box."""

    box: str
    ladder: Ladder
    tables: dict
    observed: Table
    redshift: dict
    z0: int
    z_high: int
    absent: list = field(default_factory=list)

    def table(self, rung, name):
        """Return a rung's table, or None when it has none."""
        return self.tables.get((rung, name))

    def usable(self, rung, name, snapshot):
        """Return a rung's table when it has ``snapshot``, else None."""
        table = self.table(rung, name)
        return table if table is not None and table.has(snapshot) else None

    def redshift_of(self, snapshot):
        """Return the redshift of a snapshot as ``(number, the table's own text)``."""
        return self.redshift[snapshot]


def rung_directories(product, ladder, box):
    """Return the rungs of the ladder that have a directory under ``tables/<box>``."""
    base = Path(product) / "tables" / box
    return tuple(rung for rung in ladder.rungs if (base / rung).is_dir())


def read_box(product, ladder, box, emit=None):
    """Read and check every table of ``box``, choose its snapshots and return a :class:`BoxData`.

    A missing table is named through ``emit`` (a function of one line) and left out. Raises
    :class:`PlotError` for an unreadable table, a snapshot that two tables give different redshifts,
    and a box in which no table has a snapshot.
    """
    emit = emit or (lambda line: None)
    product = Path(product)
    base = product / "tables" / box
    tables, absent = {}, []

    def relative(path):
        return path.relative_to(product).as_posix()

    def read(rung, name, figures=TABLE_FIGURES):
        path = base / rung / name
        try:
            tables[(rung, name)] = READERS[name](path, relative(path))
        except TableAbsent:
            absent.append(Absent(relative(path), figures[name]))

    for rung in ladder.rungs:
        for name in ("smf.csv", "shmr.csv", "density.csv"):
            read(rung, name)
    control = None if ladder.join_control is None else ladder.join_control.name
    if control is not None:
        for name in JOIN_CONTROL_FIGURES:
            read(control, name, JOIN_CONTROL_FIGURES)
    if ladder.empty_rung is None:
        reason = "the ladder has no empty rung, so there is no such table"
        absent.append(Absent("baryon_hmf.csv", TABLE_FIGURES["baryon_hmf.csv"], reason=reason))
    else:
        read(ladder.empty_rung, "baryon_hmf.csv")
    observed_path = base / "observed_smf.csv"
    try:
        observed = read_observed(observed_path, relative(observed_path))
    except TableAbsent:
        observed = None
        absent.append(Absent(relative(observed_path), TABLE_FIGURES["observed_smf.csv"]))

    redshift, origin = {}, {}
    for table in tables.values():
        for snapshot, value in table.redshift.items():
            if snapshot in redshift and redshift[snapshot][0] != value[0]:
                raise PlotError(
                    f"{box}: snapshot {snapshot} has redshift {redshift[snapshot][1]} in "
                    f"{origin[snapshot]} and {value[1]} in {table.path}"
                )
            if snapshot not in redshift:
                redshift[snapshot], origin[snapshot] = value, table.path
    if not redshift:
        raise PlotError(f"{box}: no snapshot in any table read")
    z0 = min(redshift, key=lambda s: (redshift[s][0], s))
    z_high = min(redshift, key=lambda s: (abs(redshift[s][0] - HIGH_REDSHIFT_TARGET), s))

    wanted = {
        "smf.csv": (z0, z_high),
        "baryon_hmf.csv": (z0, z_high),
        "shmr.csv": (z0, z_high),
        "density.csv": (z0,),
    }
    for (run, name), table in tables.items():
        figures = SNAPSHOT_FIGURES.get(name, ())
        if run == control:
            figures = tuple(f for f in figures if f in JOIN_CONTROL_FIGURES[name])
        if not figures:
            continue
        for snapshot in dict.fromkeys(wanted[name]):
            if not table.has(snapshot):
                absent.append(Absent(table.path, figures, snapshot))
    for item in absent:
        emit(f"{box}: {item}")
    return BoxData(box, ladder, tables, observed, redshift, z0, z_high, absent)


# ---------------------------------------------------------------------------------------------
# Drawing
# ---------------------------------------------------------------------------------------------


@dataclass
class FigureResult:
    """A drawn figure with what its caption needs to say."""

    name: str
    figure: Figure
    warnings: list = field(default_factory=list)
    sources: list = field(default_factory=list)
    absent: list = field(default_factory=list)
    nothing: list = field(default_factory=list)
    outside: list = field(default_factory=list)
    """``(curve, count)`` of each warning of values outside the limits, in the warnings' order."""
    coincide: list = field(default_factory=list)
    """``(curve, earlier rung)`` of each rung whose drawn series equals an earlier rung's."""
    xlim: tuple = (0.0, 0.0)
    ylim: tuple = (0.0, 0.0)


def _drawable(values):
    """Return which of ``values`` are drawn on a logarithmic axis: finite and above zero."""
    values = np.asarray(values, dtype=float)
    return np.isfinite(values) & (values > 0)


def _undrawn_to_nan(values):
    """Return ``values`` with every one that is not drawn replaced by ``nan``, so a line breaks."""
    values = np.asarray(values, dtype=float)
    return np.where(_drawable(values), values, np.nan)


def _isolated(values):
    """Return the indices of drawn values whose neighbours are both not drawn."""
    drawn = _drawable(values)
    before = np.concatenate(([False], drawn[:-1]))
    after = np.concatenate((drawn[1:], [False]))
    return np.flatnonzero(drawn & ~before & ~after)


def _outside(x, y, xlim, ylim):
    """Return how many drawable points lie outside the limits by either coordinate."""
    y = np.asarray(y, dtype=float)
    drawn = _drawable(y)
    outside = (y < ylim[0]) | (y > ylim[1])
    if x is not None:
        x = np.asarray(x, dtype=float)
        drawn &= _drawable(x) if xlim[0] > 0 else np.isfinite(x)
        outside |= (x < xlim[0]) | (x > xlim[1])
    return int(np.count_nonzero(drawn & outside))


def _warn(result, box, curve, count):
    """Record the warning for ``count`` drawable values of ``curve`` outside the limits."""
    if count:
        result.outside.append((curve, count))
        result.warnings.append(
            f"WARNING: {box}: {result.name}: {curve}: {count} value(s) outside the axis limits"
        )


def _line(ax, gid, x, y, colour, style, width=RUNG_LINEWIDTH, marker=None, zorder=3):
    """Draw a curve whose undrawn values break the line; a lone drawn value gets a dot."""
    y = _undrawn_to_nan(y)
    (line,) = ax.plot(
        x, y, color=colour, linestyle=style, linewidth=width, marker=marker, markersize=4, gid=gid
    )
    line.set_zorder(zorder)
    lone = _isolated(y) if marker is None else []
    if len(lone):
        (dots,) = ax.plot(
            np.asarray(x)[lone],
            y[lone],
            linestyle="",
            marker=".",
            markersize=5,
            color=colour,
            gid=f"{gid}:lone",
        )
        dots.set_zorder(zorder)
    return line


def _lone_intervals(ax, x, low, high, both, colour, alpha, gid):
    """Draw as a vertical bar each drawn interval whose neighbours are both undrawn.

    ``fill_between`` leaves such an interval a polygon of no width, so it would be in the legend
    and not on the figure. The bar runs from its low to its high end, without bridging the gap.
    """
    lone = _isolated(np.asarray(both, dtype=float))
    if len(lone):
        bars = ax.vlines(
            np.asarray(x)[lone],
            np.asarray(low)[lone],
            np.asarray(high)[lone],
            color=colour,
            alpha=alpha,
            linewidth=2.0,
            gid=gid,
        )
        bars.set_zorder(2)


def _mark(label, state):
    """Return a legend label followed by its state: ``(no table)``, ``(none)`` or nothing."""
    return f"{label} {state}" if state else label


def _state(table, values):
    """Return the mark of a curve: its table is missing, it has nothing to draw, or neither."""
    if table is None:
        return NO_TABLE
    return "" if np.any(_drawable(values)) else NOTHING


def _as_drawn(x, y):
    """Return what a series shows: its drawn points and where its line breaks between them.

    The result is ``(x, y, breaks)``: the coordinates of the drawn values (those of ``y`` that
    are finite and above zero), and for each pair of neighbouring drawn values whether an undrawn
    value lies between them. Values that are not drawn and are not between two drawn ones show
    nothing, so they are not part of it.
    """
    drawn = np.flatnonzero(_drawable(y))
    x, y = np.asarray(x, dtype=float), np.asarray(y, dtype=float)
    return x[drawn], y[drawn], np.diff(drawn) > 1


def _as_tabled(_, y):
    """Return the values of a series as tabled, a missing one as ``nan``, in a tuple to compare."""
    return (np.asarray(y, dtype=float),)


def _coincidences(series, form=_as_drawn):
    """Return ``{rung: earlier rung}`` for each rung whose series equals an earlier one's.

    ``series`` holds ``(rung, x, y)`` in ladder order, the values as drawn. Two series are equal
    when ``form`` of each, a tuple of arrays, is exactly equal, with no tolerance and a ``nan``
    equal to a ``nan``: by default what is drawn (:func:`_as_drawn`), so that a curve that
    cannot be seen apart from another coincides with it. A rung is named for the earliest rung it
    equals, which is itself different from every other. A series with nothing drawn equals none.
    """
    seen, found = [], {}
    for rung, x, y in series:
        if not np.any(_drawable(y)):
            continue
        shown = form(x, y)
        for earlier, other in seen:
            if all(np.array_equal(a, b, equal_nan=True) for a, b in zip(shown, other, strict=True)):
                found[rung] = earlier
                break
        else:
            seen.append((rung, shown))
    return found


def _note_coincident(result, rungs, labels, series, panel, form=_as_drawn):
    """Mark each rung that lies on an earlier one in ``labels`` (one per rung) and list it.

    ``panel`` names the panel after the rung in the caption's list, as the warnings name it, and
    ``form`` is how :func:`_coincidences` compares two series.
    """
    found = _coincidences(series, form)
    for place, rung in enumerate(rungs):
        if rung in found:
            labels[place] = _mark(labels[place], f"(= {short_name(found[rung])})")
            result.coincide.append((f"{rung} ({panel})", found[rung]))


def _legend(ax, handles, labels):
    """Place a legend outside the axes, at their right, so that it covers no curve."""
    ax.legend(
        handles,
        labels,
        loc="upper left",
        bbox_to_anchor=(1.02, 1.0),
        borderaxespad=0.0,
        frameon=False,
        fontsize=7.5,
        handlelength=2.6,
    )


def _rung_handle(colour, style):
    return Line2D([], [], color=colour, linestyle=style, linewidth=RUNG_LINEWIDTH)


def _control_package(data):
    """Return the package whose panels draw the join control: the join rung's; None without one."""
    control = data.ladder.join_control
    return None if control is None else package_of(control.rung)


def _draw_join_control(ax, data, result, table, points, limits, where, drawn):
    """Draw the join control's curve on a panel and add its legend entry and series to ``drawn``.

    ``table`` is the control's table for the panel, or None when it has none; ``points`` returns
    the curve's ``(x, y)`` from it, as drawn. ``limits`` are the panel's ``(xlim, ylim)``, and
    ``where`` names the curve's panel in the warnings and in the caption's lists. ``drawn`` holds
    the panel's ``(handles, labels, series)``, each a list to which the control's entry is added;
    its series only when it has a table.
    """
    name = data.ladder.join_control.name
    handles, labels, series = drawn
    values = []
    if table is not None:
        x, values = points(table)
        _line(
            ax,
            f"curve:{name}",
            x,
            values,
            JOIN_CONTROL_COLOR,
            JOIN_CONTROL_LINESTYLE,
            width=JOIN_CONTROL_LINEWIDTH,
            marker=JOIN_CONTROL_MARKER,
        )
        _warn(result, data.box, f"{name} ({where})", _outside(x, values, *limits))
        result.sources.append(table.path)
        series.append((name, x, values))
    state = _state(table, values)
    if state == NOTHING:
        result.nothing.append(f"{name}, {where}")
    handles.append(
        Line2D(
            [],
            [],
            color=JOIN_CONTROL_COLOR,
            linestyle=JOIN_CONTROL_LINESTYLE,
            linewidth=JOIN_CONTROL_LINEWIDTH,
            marker=JOIN_CONTROL_MARKER,
            markersize=4,
        )
    )
    labels.append(_mark(short_name(name), state))


def _finish_axes(ax, title, xlabel, ylabel, xlim, ylim, xscale="log", yscale="log"):
    ax.set_xscale(xscale)
    ax.set_yscale(yscale)
    ax.set_xlim(xlim)
    ax.set_ylim(ylim)
    ax.set_title(title)
    ax.set_xlabel(xlabel)
    ax.set_ylabel(ylabel)
    ax.tick_params(labelsize=9)


def _centres(table, snapshot):
    """Return the bins of ``snapshot`` as masses in Msun/h, each at the geometric mean of its edges."""
    data = table.data[snapshot]
    return np.sqrt(data["lo"] * data["hi"]) * MASS_FACTOR


def _title(data, package, snapshot):
    return f"{package}, z = {data.redshift_of(snapshot)[0]:.2f}"


def _new_figure(rows, cols, size, suptitle):
    figure = Figure(figsize=size)
    FigureCanvasAgg(figure)
    axes = figure.subplots(rows, cols, squeeze=False)
    figure.suptitle(suptitle, fontsize=13)
    return figure, axes


def _draw_baryon(ax, data, snapshot, result, package):
    """Draw the baryon-scaled halo mass function of the empty rung; return its legend entry.

    It is drawn on the panel of ``package`` at ``snapshot``, and its values outside the axes are
    counted for that panel as a rung's are.
    """
    table = data.usable(data.ladder.empty_rung, "baryon_hmf.csv", snapshot)
    values = [] if table is None else table.data[snapshot]["number_density"]
    if table is not None:
        x = _centres(table, snapshot)
        y = np.asarray(values) * NUMBER_DENSITY_FACTOR
        _line(
            ax,
            "baryon",
            x,
            y,
            BARYON_COLOR,
            BARYON_LINESTYLE,
            width=BARYON_LINEWIDTH,
            zorder=2,
        )
        _warn(
            result,
            data.box,
            f"{BARYON_LABEL}, {package}, snapshot {snapshot} panel",
            _outside(x, y, SMF_XLIM, SMF_YLIM),
        )
        result.sources.append(table.path)
    state = _state(table, values)
    if state == NOTHING:
        result.nothing.append(f"{BARYON_LABEL}, snapshot {snapshot}")
    handle = Line2D(
        [], [], color=BARYON_COLOR, linestyle=BARYON_LINESTYLE, linewidth=BARYON_LINEWIDTH
    )
    return handle, _mark("\n".join(textwrap.wrap(BARYON_LABEL, 38)), state)


def _draw_observed(ax, observed, data, result, panel):
    """Draw the observed series on a panel of the lowest redshift; return its legend entry."""
    handle = Line2D([], [], color=OBSERVED_COLOR, marker="o", linestyle="-", markersize=4)
    label = "\n".join(textwrap.wrap(OBSERVED_LABEL, OBSERVED_WRAP))
    if observed is None:
        return handle, _mark(label, NO_TABLE)
    result.sources.append(observed.path)
    table = observed.data
    here = f"{panel} panel"
    mass = table["mass"] * MASS_FACTOR
    split = OBSERVED_LOWER_LIMIT_ROWS

    # Lower limits: open symbols with an upward arrow, and nothing else.
    x, phi = mass[:split], table["phi"][:split] * NUMBER_DENSITY_FACTOR
    keep = _drawable(phi)
    x, phi = x[keep], phi[keep]
    (symbols,) = ax.plot(
        x,
        phi,
        linestyle="",
        marker="o",
        markersize=4.5,
        markerfacecolor="none",
        color=OBSERVED_COLOR,
        gid="observed:lower_limits",
    )
    shafts = ax.vlines(
        x,
        phi,
        phi * OBSERVED_ARROW_FACTOR,
        color=OBSERVED_COLOR,
        linewidth=1.0,
        gid="observed:arrows",
    )
    heads = ax.plot(
        x,
        phi * OBSERVED_ARROW_FACTOR,
        linestyle="",
        marker="^",
        markersize=4,
        color=OBSERVED_COLOR,
        gid="observed:arrow_heads",
    )[0]
    for artist in (symbols, shafts, heads):
        artist.set_zorder(4)
    _warn(
        result,
        data.box,
        f"observed lower limits, {here}",
        _outside(x, phi, result.xlim, result.ylim),
    )

    # The other rows: the band from phi_min to phi_max, and points with error bars.
    x = mass[split:]
    phi = table["phi"][split:] * NUMBER_DENSITY_FACTOR
    sigma = table["sigma_phi"][split:] * NUMBER_DENSITY_FACTOR
    low = table["phi_min"][split:] * NUMBER_DENSITY_FACTOR
    high = table["phi_max"][split:] * NUMBER_DENSITY_FACTOR
    both = _drawable(low) & _drawable(high)
    band = ax.fill_between(
        x,
        np.where(both, low, np.nan),
        np.where(both, high, np.nan),
        where=both,
        color=OBSERVED_COLOR,
        alpha=0.2,
        linewidth=0,
        gid="observed:band",
    )
    band.set_zorder(1)
    _lone_intervals(ax, x, low, high, both, OBSERVED_COLOR, 0.2, "observed:band:lone")
    keep = _drawable(phi)
    xk, pk, sk = x[keep], phi[keep], np.nan_to_num(sigma[keep], nan=0.0)
    below = np.where(pk - sk > 0, sk, 0.0)
    if len(xk):
        container = ax.errorbar(
            xk,
            pk,
            yerr=[below, sk],
            fmt="o",
            markersize=4,
            color=OBSERVED_COLOR,
            capsize=0,
            elinewidth=1.0,
        )
        container.lines[0].set_gid("observed:points")
        for bars in container.lines[2]:
            bars.set_gid("observed:error_bars")
        for artist in (container.lines[0], *container.lines[2]):
            artist.set_zorder(4)
    _warn(result, data.box, f"observed points, {here}", _outside(xk, pk, result.xlim, result.ylim))
    # The ends of the bars that are drawn: every upper end, and a lower end only where it is.
    drawn_lower = below > 0
    bar_ends = _outside(
        np.concatenate((xk[sk > 0], xk[drawn_lower])),
        np.concatenate(((pk + sk)[sk > 0], (pk - below)[drawn_lower])),
        result.xlim,
        result.ylim,
    )
    _warn(result, data.box, f"observed error bars, {here}", bar_ends)
    ends = _outside(
        np.concatenate((x[both], x[both])),
        np.concatenate((low[both], high[both])),
        result.xlim,
        result.ylim,
    )
    _warn(result, data.box, f"observed band, {here}", ends)
    nothing = not (
        np.any(_drawable(mass[:split]) & _drawable(table["phi"][:split])) or len(xk) or np.any(both)
    )
    if nothing:
        result.nothing.append(f"observed series, {here}")
    return handle, _mark(label, NOTHING if nothing else "")


def figure_smf(data):
    """Draw ``smf_ladder``: the stellar mass function, the packages by the two redshifts."""
    styles = rung_styles(data.ladder)
    figure, axes = _new_figure(
        2, 2, (17.0, 10.5), f"Stellar mass function of the {data.box} box, by pipeline rung"
    )
    result = FigureResult("smf_ladder", figure)
    result.xlim, result.ylim = SMF_XLIM, SMF_YLIM
    snapshots = (data.z0, data.z_high)
    for row, (package, rungs) in enumerate(data.ladder.packages.items()):
        for column, snapshot in enumerate(snapshots):
            ax = axes[row][column]
            handles, labels, series = [], [], []
            baryon = _draw_baryon(ax, data, snapshot, result, package)
            for rung in rungs:
                colour, style = styles[rung]
                table = data.usable(rung, "smf.csv", snapshot)
                values = [] if table is None else table.data[snapshot]["number_density"]
                if table is not None:
                    x = _centres(table, snapshot)
                    y = np.asarray(values) * NUMBER_DENSITY_FACTOR
                    _line(ax, f"curve:{rung}", x, y, colour, style)
                    _warn(
                        result,
                        data.box,
                        f"{rung} (snapshot {snapshot})",
                        _outside(x, y, SMF_XLIM, SMF_YLIM),
                    )
                    result.sources.append(table.path)
                    series.append((rung, x, y))
                state = _state(table, values)
                if state == NOTHING:
                    result.nothing.append(f"{rung}, snapshot {snapshot}")
                handles.append(_rung_handle(colour, style))
                labels.append(_mark(short_name(rung), state))
            curves = rungs
            if package == _control_package(data):
                control = data.ladder.join_control.name
                _draw_join_control(
                    ax,
                    data,
                    result,
                    data.usable(control, "smf.csv", snapshot),
                    lambda table, s=snapshot: (
                        _centres(table, s),
                        np.asarray(table.data[s]["number_density"]) * NUMBER_DENSITY_FACTOR,
                    ),
                    (SMF_XLIM, SMF_YLIM),
                    f"snapshot {snapshot}",
                    (handles, labels, series),
                )
                curves = (*rungs, control)
            _note_coincident(result, curves, labels, series, f"snapshot {snapshot}")
            handles.append(baryon[0])
            labels.append(baryon[1])
            if column == 0:
                handle, label = _draw_observed(
                    ax, data.observed, data, result, f"{package}, snapshot {snapshot}"
                )
                handles.append(handle)
                labels.append(label)
            _finish_axes(
                ax, _title(data, package, snapshot), SMF_X_LABEL, SMF_Y_LABEL, SMF_XLIM, SMF_YLIM
            )
            _legend(ax, handles, labels)
    figure.subplots_adjust(left=0.06, right=0.99, top=0.93, bottom=0.07, wspace=0.72, hspace=0.3)
    return result


def figure_shmr(data):
    """Draw ``shmr_ladder``: the median stellar mass of centrals against halo mass."""
    styles = rung_styles(data.ladder)
    figure, axes = _new_figure(
        2, 2, (17.0, 10.5), f"Stellar-to-halo mass relation of the {data.box} box, by pipeline rung"
    )
    result = FigureResult("shmr_ladder", figure)
    result.xlim, result.ylim = SHMR_XLIM, SHMR_YLIM
    snapshots = (data.z0, data.z_high)
    for row, (package, rungs) in enumerate(data.ladder.packages.items()):
        for column, snapshot in enumerate(snapshots):
            ax = axes[row][column]
            handles, labels, series = [], [], []
            for rung in rungs:
                colour, style = styles[rung]
                table = data.usable(rung, "shmr.csv", snapshot)
                values = [] if table is None else table.data[snapshot]["stellar_mass_median"]
                if table is not None:
                    x = _centres(table, snapshot)
                    y = np.asarray(values) * MASS_FACTOR
                    _line(ax, f"curve:{rung}", x, y, colour, style)
                    _warn(
                        result,
                        data.box,
                        f"{rung} (snapshot {snapshot})",
                        _outside(x, y, SHMR_XLIM, SHMR_YLIM),
                    )
                    result.sources.append(table.path)
                    series.append((rung, x, y))
                state = _state(table, values)
                if state == NOTHING:
                    result.nothing.append(f"{rung}, snapshot {snapshot}")
                handles.append(_rung_handle(colour, style))
                labels.append(_mark(short_name(rung), state))
            curves = rungs
            if package == _control_package(data):
                control = data.ladder.join_control.name
                _draw_join_control(
                    ax,
                    data,
                    result,
                    data.usable(control, "shmr.csv", snapshot),
                    lambda table, s=snapshot: (
                        _centres(table, s),
                        np.asarray(table.data[s]["stellar_mass_median"]) * MASS_FACTOR,
                    ),
                    (SHMR_XLIM, SHMR_YLIM),
                    f"snapshot {snapshot}",
                    (handles, labels, series),
                )
                curves = (*rungs, control)
            _note_coincident(result, curves, labels, series, f"snapshot {snapshot}")
            last = rungs[-1]
            colour = styles[last][0]
            table = data.usable(last, "shmr.csv", snapshot)
            state = _state(table, [])
            if table is not None:
                x = _centres(table, snapshot)
                p16 = np.asarray(table.data[snapshot]["stellar_mass_p16"]) * MASS_FACTOR
                p84 = np.asarray(table.data[snapshot]["stellar_mass_p84"]) * MASS_FACTOR
                both = _drawable(p16) & _drawable(p84)
                state = "" if np.any(both) else NOTHING
                band = ax.fill_between(
                    x,
                    np.where(both, p16, np.nan),
                    np.where(both, p84, np.nan),
                    where=both,
                    color=colour,
                    alpha=0.25,
                    linewidth=0,
                    gid=f"range:{last}",
                )
                band.set_zorder(2)
                _lone_intervals(ax, x, p16, p84, both, colour, 0.25, f"range:{last}:lone")
                ends = _outside(
                    np.concatenate((x[both], x[both])),
                    np.concatenate((p16[both], p84[both])),
                    SHMR_XLIM,
                    SHMR_YLIM,
                )
                _warn(
                    result, data.box, f"{last} 16th to 84th percentile (snapshot {snapshot})", ends
                )
                if state == NOTHING:
                    result.nothing.append(f"{last} range, snapshot {snapshot}")
            handles.append(Patch(facecolor=colour, alpha=0.25, linewidth=0))
            labels.append(_mark(f"{short_name(last)}, 16th to 84th percentile", state))
            _finish_axes(
                ax,
                _title(data, package, snapshot),
                SHMR_X_LABEL,
                SHMR_Y_LABEL,
                SHMR_XLIM,
                SHMR_YLIM,
            )
            _legend(ax, handles, labels)
    figure.subplots_adjust(left=0.06, right=0.99, top=0.93, bottom=0.07, wspace=0.72, hspace=0.3)
    return result


def _sfr_points(table):
    """Return the star formation rate density of a ``density.csv`` against redshift, as drawn."""
    snapshots = list(table.data)
    x = np.array([table.redshift[s][0] for s in snapshots])
    values = [table.data[s].get(SFR_QUANTITY, math.nan) for s in snapshots]
    return x, np.asarray(values) * SFR_DENSITY_FACTOR


def figure_sfrd(data):
    """Draw ``sfrd_ladder``: the star formation rate density against redshift, per package."""
    styles = rung_styles(data.ladder)
    figure, axes = _new_figure(
        1, 2, (15.0, 5.8), f"Cosmic star formation rate density of the {data.box} box"
    )
    result = FigureResult("sfrd_ladder", figure)
    result.xlim, result.ylim = SFRD_XLIM, SFRD_YLIM
    for column, (package, rungs) in enumerate(data.ladder.packages.items()):
        ax = axes[0][column]
        handles, labels, series = [], [], []
        for rung in rungs:
            colour, style = styles[rung]
            table = data.table(rung, "density.csv")
            values = []
            if table is not None:
                x, y = _sfr_points(table)
                values = y
                _line(ax, f"curve:{rung}", x, y, colour, style, marker="o")
                _warn(result, data.box, f"{rung} ({package})", _outside(x, y, SFRD_XLIM, SFRD_YLIM))
                result.sources.append(table.path)
                series.append((rung, x, y))
            state = _state(table, values)
            if state == NOTHING:
                result.nothing.append(rung)
            handles.append(
                Line2D(
                    [],
                    [],
                    color=colour,
                    linestyle=style,
                    linewidth=RUNG_LINEWIDTH,
                    marker="o",
                    markersize=4,
                )
            )
            labels.append(_mark(short_name(rung), state))
        curves = rungs
        if package == _control_package(data):
            control = data.ladder.join_control.name
            _draw_join_control(
                ax,
                data,
                result,
                data.table(control, "density.csv"),
                _sfr_points,
                (SFRD_XLIM, SFRD_YLIM),
                package,
                (handles, labels, series),
            )
            curves = (*rungs, control)
        _note_coincident(result, curves, labels, series, package)
        _finish_axes(ax, package, SFRD_X_LABEL, SFRD_Y_LABEL, SFRD_XLIM, SFRD_YLIM, xscale="linear")
        _legend(ax, handles, labels)
    figure.subplots_adjust(left=0.07, right=0.99, top=0.88, bottom=0.12, wspace=0.62)
    return result


def figure_budget(data):
    """Draw ``budget_ladder``: each reservoir's density at the lowest redshift, per package."""
    figure, axes = _new_figure(
        1,
        2,
        (15.0, 7.2),
        f"Cosmic baryon budget of the {data.box} box at z = {data.redshift_of(data.z0)[0]:.2f}",
    )
    result = FigureResult("budget_ladder", figure)
    result.xlim, result.ylim = (0.0, 0.0), BUDGET_YLIM
    for column, (package, rungs) in enumerate(data.ladder.packages.items()):
        ax = axes[0][column]
        places = np.arange(len(rungs))
        tables = [data.usable(rung, "density.csv", data.z0) for rung in rungs]
        for table in tables:
            if table is not None:
                result.sources.append(table.path)
        handles, labels, drawn = [], [], {}
        for quantity in RESERVOIRS[package]:
            values = [
                math.nan if table is None else table.data[data.z0].get(quantity, math.nan)
                for table in tables
            ]
            y = np.asarray(values) * MASS_DENSITY_FACTOR
            drawn[quantity] = y
            colour = RESERVOIR_COLORS[quantity]
            _line(ax, f"reservoir:{quantity}", places, y, colour, "-", marker="o", zorder=3)
            _warn(result, data.box, f"{quantity} ({package})", _outside(None, y, None, BUDGET_YLIM))
            state = "" if np.any(_drawable(y)) else NOTHING
            if state:
                result.nothing.append(f"{quantity} ({package})")
            handles.append(
                Line2D(
                    [],
                    [],
                    color=colour,
                    linestyle="-",
                    linewidth=RUNG_LINEWIDTH,
                    marker="o",
                    markersize=4,
                )
            )
            labels.append(_mark(quantity, state))
        _finish_axes(
            ax,
            _title(data, package, data.z0),
            BUDGET_X_LABEL,
            BUDGET_Y_LABEL,
            (-0.5, len(rungs) - 0.5),
            BUDGET_YLIM,
            xscale="linear",
        )
        ticks = [
            _mark(short_name(rung), NO_TABLE if table is None else "")
            for rung, table in zip(rungs, tables, strict=True)
        ]
        # A rung's series is its reservoirs' densities, in the package's order. Two rungs are
        # equal when every density is, as tabled: the figure states that, not what can be seen.
        series = [
            (rung, np.arange(len(drawn)), np.array([y[place] for y in drawn.values()]))
            for place, (rung, table) in enumerate(zip(rungs, tables, strict=True))
            if table is not None
        ]
        _note_coincident(result, rungs, ticks, series, package, _as_tabled)
        ax.set_xticks(places)
        ax.set_xticklabels(
            ticks,
            rotation=45,
            ha="right",
            fontsize=8.5,
        )
        _legend(ax, handles, labels)
    figure.subplots_adjust(left=0.07, right=0.99, top=0.90, bottom=0.22, wspace=0.55)
    return result


BUILDERS = {
    "smf_ladder": figure_smf,
    "shmr_ladder": figure_shmr,
    "sfrd_ladder": figure_sfrd,
    "budget_ladder": figure_budget,
}


def draw_box(data):
    """Draw the four figures of a box; return their :class:`FigureResult` s, in order."""
    results = []
    for name in FIGURES:
        result = BUILDERS[name](data)
        result.absent = [item for item in data.absent if name in item.figures]
        result.sources = list(dict.fromkeys(result.sources))
        results.append(result)
    return results


def render(figure, extension):
    """Return a figure as the bytes of a PNG or PDF that carry no date, time or path."""
    metadata = {"Software": None} if extension == "png" else {"CreationDate": None}
    buffer = io.BytesIO()
    with rc_context(RC):
        figure.savefig(
            buffer,
            format=extension,
            dpi=DPI,
            metadata=metadata,
            bbox_inches="tight",
            pad_inches=0.2,
        )
    return buffer.getvalue()


# ---------------------------------------------------------------------------------------------
# Captions
# ---------------------------------------------------------------------------------------------


def _width(data, name):
    """Return a table's bin width in dex from its first row's edges, or None without a table."""
    for (_, table_name), table in data.tables.items():
        if table_name == name and table.data:
            first = next(iter(table.data.values()))
            return round(math.log10(first["hi"][0] / first["lo"][0]), 3)
    return None


def _bins(width, table):
    """Return the clause that gives a bin width, or says there is none to give."""
    if width is None:
        return f"No `{table}` was read, so no bin width is stated."
    return f"A bin is drawn at the geometric mean of its edges and is {width:g} dex wide."


def _redshift_text(data, snapshot):
    return f"snapshot {snapshot}, redshift {data.redshift_of(snapshot)[0]:.2f}"


def _density_snapshots(data):
    """Return the snapshots of the ``density.csv`` tables read, each with its redshift."""
    found = {}
    for (_, name), table in data.tables.items():
        if name == "density.csv":
            found.update({snapshot: value for snapshot, (value, _) in table.redshift.items()})
    return [f"snapshot {s}, redshift {found[s]:.2f}" for s in sorted(found)]


def _baryon_sentence(data):
    """Return the caption's sentence on the baryon line, whether or not its table was read."""
    empty = data.ladder.empty_rung
    if empty is None:
        return (
            "The ladder has no empty rung, so there is no `baryon_hmf.csv` and no dotted black "
            "baryon line."
        )
    table = data.table(empty, "baryon_hmf.csv")
    if table is None or table.baryon_fraction is None:
        return (
            f"The dotted black line would be the halo mass function of `{empty}` with "
            "each halo placed at the baryon fraction times its `Mvir`; its `baryon_hmf.csv` is "
            "missing or has no chosen snapshot, so it is not drawn. The baryon line in both rows "
            f"is `{empty}`'s."
        )
    width = _width(data, "baryon_hmf.csv")
    return (
        "In each panel whose snapshot `baryon_hmf.csv` has, the dotted black line is the halo "
        f"mass function of `{empty}`, every `Type` 0 halo, with each halo placed at the baryon "
        f"fraction ({table.baryon_fraction}, as `baryon_hmf.csv` gives it) times its `Mvir`: the "
        f"fraction scales the mass coordinate and not the density. Its bins are {width:g} dex "
        f"wide in that baryon mass. The baryon line in both rows is `{empty}`'s."
    )


def _observed_sentence(data):
    """Return the caption's sentence on the observed series."""
    source = (
        "the observed field stellar mass function of Baldry, Glazebrook & Driver (2008), "
        "MNRAS 388, 945, from `observed_smf.csv`, with the mean of Kroupa and Chabrier masses "
        "and no IMF shift, and h = 0.7 converted to the box's h"
    )
    if data.observed is None:
        return f"The left panels would carry {source}; its table is missing, so it is not drawn."
    return (
        f"The left panels carry {source}. Its first 15 rows, which the table's documentation "
        "calls lower limits, are open symbols with an upward arrow, with no error bar and no "
        "band. The other rows are points with error bars of `sigma_phi`, the Poisson error, and "
        "a band from `phi_min` to `phi_max`, the range over the stellar mass estimates, "
        "`phi_max` raised by 1.13 by the authors to renormalise to z < 0.1. No point is drawn "
        "where `phi` is zero, no band where `phi_min` or `phi_max` is zero, and no lower error "
        "bar where `phi` minus `sigma_phi` is not above zero. A drawn interval whose neighbours "
        "are not drawn is a vertical bar."
    )


def _listed(words):
    """Return words joined as a list in prose: ``a``, ``a and b``, ``a, b and c``."""
    return words[0] if len(words) == 1 else f"{', '.join(words[:-1])} and {words[-1]}"


def _join_control_sentence(data, table, panels):
    """Return the caption's sentences on the join control and a space, or ``""`` without one.

    ``table`` is the file of the control that the figure draws, and ``panels`` the words that
    name the panels it is drawn on. The control's name, its join rung, its package and the rule of
    each of its parameters are the ladder's.
    """
    control = data.ladder.join_control
    if control is None:
        return ""
    package = f"`{control.package}`"
    clauses = []
    for rule, words in JOIN_CONTROL_RULE_WORDS.items():
        named = [f"`{p}`" for p, r in control.parameters.items() if r == rule]
        if named:
            value = "value" if len(named) == 1 else "values"
            clauses.append(f"{_listed(named)} at {package}'s shipped {value} {words}")
    where = f"{panels} of `{package_of(control.rung)}`"
    text = (
        f"The {JOIN_CONTROL_LOOK} in {where} is the join control, `{control.name}`, which is not "
        f"a rung: the join rung, `{control.rung}`, with {_listed(clauses)}. Its curve is its own "
        f"`{table}`, drawn by the same rules as a rung's."
    )
    if data.table(control.name, table) is None:
        text += (
            f" The join control's `{table}` is missing, so it is not drawn and is marked "
            "`(no table)`."
        )
    return text + " "


def _caption_body(name, data):
    """Return the text of a figure's caption, apart from its sources and what is missing."""
    z0, z_high = _redshift_text(data, data.z0), _redshift_text(data, data.z_high)
    package_list = " and ".join(f"the {package} rungs" for package in data.ladder.packages)
    panels = (
        f"Four panels: {package_list} in the top and bottom row, {z0} in the left column and "
        f"{z_high} in the right column."
    )
    if name == "smf_ladder":
        return (
            f"The stellar mass function of the {data.box} box: number density in h^3 Mpc^-3 dex^-1 "
            f"against stellar mass in Msun/h, one line per rung. {panels} "
            f"{_bins(_width(data, 'smf.csv'), 'smf.csv')} Each rung's line is `smf.csv`: every "
            f"galaxy of any `Type` with `StellarMass` above zero. "
            f"{_join_control_sentence(data, 'smf.csv', 'the panels')}{_baryon_sentence(data)} "
            f"{_observed_sentence(data)} A value that is not finite and above zero (zero, "
            "negative, infinite or `nan`) is not drawn and its line breaks there."
        )
    if name == "shmr_ladder":
        return (
            f"The stellar-to-halo mass relation of the {data.box} box: the median `StellarMass` of "
            "`Type` 0 galaxies, with and without stars, in Msun/h, against their own `Mvir` in "
            f"Msun/h, one line per rung, in `shmr.csv`. {panels} "
            f"{_bins(_width(data, 'shmr.csv'), 'shmr.csv')} Centrals without stars "
            "enter the quantiles as zeros, so a median of zero is not drawn and the line breaks "
            "there. The shaded range is the 16th to 84th percentile of the last rung of each "
            "package alone, and is broken where either end is not finite and above zero; a drawn "
            "interval whose neighbours are not drawn is a vertical bar. "
            f"{_join_control_sentence(data, 'shmr.csv', 'the panels')}"
        ).rstrip()
    if name == "sfrd_ladder":
        snapshots = _density_snapshots(data)
        listed = "; ".join(snapshots) if snapshots else "none, since no `density.csv` was read"
        return (
            f"The cosmic star formation rate density of the {data.box} box in Msun/yr h^3 Mpc^-3 "
            "against redshift, one line per rung with a marker at each positive rate, in "
            "`density.csv`: the sum of `StarFormationRate` over every galaxy of the box, over its "
            f"volume. One panel per package: {package_list}. The density tables cover {listed}. "
            f"{_join_control_sentence(data, 'density.csv', 'the panel')}"
            "The rate is an average over the interval before each snapshot (the mass of stars "
            "formed over the snapshot interval divided by the interval's length), not an "
            "instantaneous rate. A value that is not finite and above zero (zero, negative, "
            "infinite or `nan`) is not drawn and its line breaks there."
        )
    return (
        f"The cosmic density of each baryon reservoir of the {data.box} box at {z0}, in "
        "h^2 Msun Mpc^-3, along the rungs of each package, in `density.csv`: the sum of the "
        "reservoir's field over every galaxy of the box, over its volume, times 1e10 from the "
        f"table's `1e10 Msun/h per (Mpc/h)^3`. One panel per package: {package_list}, with "
        "one line and marker per reservoir its package has; `CGMgas` is a `sage26` reservoir. A "
        "value that is not finite and above zero (zero, negative, infinite or `nan`) is not drawn "
        "and its line breaks there; a rung without its table breaks every line."
    )


def caption(name, data, result):
    """Return a figure's draft caption for ``captions.md``, as Markdown without wrapping."""
    lines = [f"### `{name}`, {data.box}", "", _caption_body(name, data), ""]
    if result.absent:
        lines.append("No table, so the curve is left out and marked `(no table)`:")
        lines += [f"- `{item.path}`{item.caption_note}" for item in result.absent]
        lines.append("")
    if result.nothing:
        lines.append("Nothing to draw, so the curve is marked `(none)`:")
        lines += [f"- {item}" for item in result.nothing]
        lines.append("")
    if result.coincide:
        if name == "budget_ladder":
            lines.append("Rungs whose densities equal an earlier rung's exactly:")
            lines += [f"- {curve} equals {earlier}" for curve, earlier in result.coincide]
        else:
            lines.append(
                "Curves that coincide exactly with an earlier one, so not seen separately:"
            )
            lines += [f"- {curve} lies on {earlier}" for curve, earlier in result.coincide]
        lines.append("")
    if result.outside:
        lines.append("Values outside the axes, so not seen:")
        lines += [f"- {curve}: {count} value(s)" for curve, count in result.outside]
        lines.append("")
    lines.append("Drawn from these tables, as paths relative to the product directory:")
    lines += [f"- `{path}`" for path in result.sources]
    lines += ["", f"Script: `{SCRIPT}`", ""]
    return "\n".join(lines)


def captions_text(drawn):
    """Return ``captions.md`` for ``drawn``, a list of ``(BoxData, [FigureResult])`` in order."""
    parts = [
        "# Draft captions",
        "",
        "Each caption says what is drawn; none says what it shows.",
        "",
    ]
    for data, results in drawn:
        parts.append(f"## {data.box}")
        parts.append("")
        for result in results:
            parts.append(caption(result.name, data, result))
    return "\n".join(parts)


# ---------------------------------------------------------------------------------------------
# The command
# ---------------------------------------------------------------------------------------------


def choose_boxes(product, ladder, requested):
    """Return the boxes to draw, in ladder order: those named or, by default, every one with a rung."""
    have = {box: bool(rung_directories(product, ladder, box)) for box in ladder.boxes}
    if requested:
        for box in requested:
            if box not in have:
                raise PlotError(f"{box}: is not a box of the ladder ({', '.join(ladder.boxes)})")
            if not have[box]:
                raise PlotError(f"{box}: no directory of any rung under {product}/tables/{box}")
        return [box for box in ladder.boxes if box in requested]
    chosen = [box for box in ladder.boxes if have[box]]
    if not chosen:
        raise PlotError(f"no box to draw: no directory of any rung under {product}/tables")
    return chosen


def output_names(boxes):
    """Return every file name the command would write for ``boxes``, captions last."""
    names = [f"{name}_{box}.{ext}" for box in boxes for name in FIGURES for ext in FORMATS]
    return [*names, CAPTIONS_FILE]


def existing_outputs(figures, boxes):
    """Return the paths among the files the command would write that exist already."""
    figures = Path(figures)
    if os.path.lexists(figures) and not figures.is_dir():
        return [figures]
    return [figures / name for name in output_names(boxes) if os.path.lexists(figures / name)]


def parse_arguments(argv):
    parser = argparse.ArgumentParser(
        prog="plot.py",
        description="Draw the pipeline ladder's figures from the reducer's tables.",
    )
    parser.add_argument(
        "--product", required=True, type=Path, help="the reducer's output directory"
    )
    parser.add_argument("--figures", required=True, type=Path, help="where to write the figures")
    parser.add_argument(
        "--box",
        action="append",
        nargs="+",
        help="a box to draw, or several; may be repeated (default: every box with a rung)",
    )
    return parser.parse_args(argv)


def write_all(figures, files):
    """Make ``figures`` if need be and write ``files`` (name to bytes), refusing to overwrite."""
    figures = Path(figures)
    created = []
    try:
        figures.mkdir(parents=True, exist_ok=True)
        for name, content in files.items():
            with open(figures / name, "xb") as handle:
                created.append(figures / name)
                handle.write(content)
    except OSError as error:
        # Take back what this call made, so that a retry is not refused; nothing else is touched.
        for path in created:
            with contextlib.suppress(OSError):
                path.unlink()
        raise PlotError(f"{figures}: cannot be written: {error}") from error


def run(arguments, emit):
    """Do what the command says; ``emit`` writes a line to standard error. Return the exit status."""
    product, figures = arguments.product, arguments.figures
    ladder = read_ladder()
    requested = [box for group in arguments.box or [] for box in group]
    boxes = choose_boxes(product, ladder, requested)
    clashes = existing_outputs(figures, boxes)
    if clashes:
        for path in clashes:
            emit(f"plot.py: {path}: exists; nothing was drawn")
        return 2
    boxes_data = [
        read_box(product, ladder, box, lambda line: emit(f"plot.py: {line}")) for box in boxes
    ]

    drawn, files = [], {}
    with rc_context(RC):
        for data in boxes_data:
            results = draw_box(data)
            drawn.append((data, results))
            for result in results:
                for line in result.warnings:
                    emit(f"plot.py: {line}")
                for extension in FORMATS:
                    files[f"{result.name}_{data.box}.{extension}"] = render(
                        result.figure, extension
                    )
    files[CAPTIONS_FILE] = captions_text(drawn).encode("utf-8")
    write_all(figures, files)
    return 0


def main(argv=None):
    """Run the command on ``argv`` and return its exit status."""
    try:
        arguments = parse_arguments(argv)
    except SystemExit as error:
        return 2 if error.code else 0

    def emit(line):
        print(line, file=sys.stderr)

    try:
        return run(arguments, emit)
    except PlotError as error:
        emit(f"plot.py: {error}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
