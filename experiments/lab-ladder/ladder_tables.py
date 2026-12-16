"""Reduction of Mimic HDF5 output to the tables of the pipeline ladder.

Every function that computes a tabled value is here. A reduction reads one output snapshot of a
whole-box run with :func:`read_snapshot`, which refuses anything but the complete box in the
expected units, and passes it to the table functions, each of which returns the rows of one table
for that snapshot in the column order of the matching ``*_COLUMNS`` constant. :func:`write_table`
writes rows so that every float reads back exactly.

Conventions, common to every table:

- Masses are in the output's own unit, ``1e10 Msun/h``; number densities are per ``(Mpc/h)^3`` per
  dex and cosmic densities per ``(Mpc/h)^3``. The volume is ``BoxSize`` cubed.
- Stored values are widened to float64 before they are compared, multiplied or summed. A bin holds
  its lower edge and not its upper edge.
- Sums run over files in increasing file number and rows in stored order.
- A count or sum of nothing is 0; an undefined quantile or ratio is ``nan``.
"""

import csv
import io
import re
import sys
from dataclasses import dataclass
from numbers import Integral, Real
from pathlib import Path
from typing import NamedTuple

import h5py
import numpy as np
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
"""The Mimic repository this module belongs to."""

sys.path.insert(0, str(REPO_ROOT / "observations"))
from mimic_observations import convert_density, convert_log_mass, read_table  # noqa: E402

MASS_UNIT = "1e10 Msun/h"
RATE_UNIT = "Msun/yr"

RESERVOIRS = {
    "sage16": ("HotGas", "ColdGas", "EjectedGas", "StellarMass", "ICS", "BlackHoleMass"),
    "sage26": ("HotGas", "ColdGas", "EjectedGas", "StellarMass", "ICS", "BlackHoleMass", "CGMgas"),
}
"""The baryon reservoirs of each model package. ``BulgeMass``, ``H2gas`` and ``H1gas`` are parts of
these, so they are not reservoirs of their own."""

FIELD_UNITS = {
    "Type": "dimensionless",
    "UniqueGalaxyID": "dimensionless",
    "Mvir": MASS_UNIT,
    "CentralMvir": MASS_UNIT,
    "StarFormationRate": RATE_UNIT,
    **{name: MASS_UNIT for name in RESERVOIRS["sage26"]},
}
"""Every galaxy field a table may read, with the unit the output must declare for it."""

GALAXY_TYPES = (0, 1, 2)
"""``Type`` 0 is a central; 1 and 2 are satellites."""

QUANTILES = (0.5, 0.16, 0.84)
"""The quantiles of every ``*_median``, ``*_p16`` and ``*_p84`` column, in that order."""

AGREEMENT_DEX = 0.1
"""Two matched stellar masses agree when ``|log10(ratio)|`` is at most this."""

OBSERVED_TABLE = "baldry2008_smf"
OBSERVED_TABLE_H = 0.7
OBSERVED_MASS_H_POWER = -2
OBSERVED_DENSITY_H_POWER = 3
OBSERVED_DENSITIES = ("phi", "sigma_phi", "phi_min", "phi_max")
"""The observed table and its conversion, as the ``sage16`` stellar mass function figure applies it
to a Chabrier run (the ``plot`` function of
``models/sage16/plots/figures/stellar_mass_function.py``: the block that reads
``baldry2008_smf`` and sets ``baldry_xval``, ``baldry_yvalU`` and ``baldry_yvalL``)."""

SMF_FIELDS = ("Type", "StellarMass")
BARYON_HMF_FIELDS = ("Type", "Mvir")
SHMR_FIELDS = ("Type", "Mvir", "StellarMass")
COUNTS_FIELDS = ("Type", "StellarMass", "Mvir", "CentralMvir")
JOIN_FIELDS = ("UniqueGalaxyID", "StellarMass")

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
RESERVOIRS_COLUMNS = (
    "snapshot",
    "redshift",
    "mvir_lo",
    "mvir_hi",
    "reservoir",
    "groups",
    "central_mvir_sum",
    "mass_centrals",
    "mass_satellites",
)
DENSITY_COLUMNS = ("snapshot", "redshift", "quantity", "unit", "density")
COUNTS_COLUMNS = ("snapshot", "redshift", "quantity", "count")
JOIN_MATCH_COLUMNS = (
    "snapshot",
    "redshift",
    "galaxies_sage16",
    "galaxies_sage26",
    "matched",
    "unmatched_sage16",
    "unmatched_sage26",
    "matched_binned",
    "matched_below_range",
    "matched_above_range",
    "matched_zero_sage16",
    "denominator",
    "denominator_zero_sage26",
    "agree",
    "agree_fraction",
)
JOIN_MATCH_BINS_COLUMNS = (
    "snapshot",
    "redshift",
    "mass_lo",
    "mass_hi",
    "count",
    "count_zero_sage26",
    "ratio_median",
    "ratio_p16",
    "ratio_p84",
)
OBSERVED_SMF_COLUMNS = ("mass", *OBSERVED_DENSITIES, "n_gal")


class ReductionError(Exception):
    """A run or a pair of runs that must not be reduced; the message names what is wrong."""


# ---------------------------------------------------------------------------------------------
# Reading the repository's own files
# ---------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Box:
    """What a simulation package says of its whole box.

    Attributes:
        box_size: side in Mpc/h.
    """

    first_file: int
    last_file: int
    box_size: float
    hubble_h: float


def read_box(simulation, repo_root=REPO_ROOT):
    """Read the whole box's :class:`Box` from ``simulations/<simulation>/simulation_info.yaml``."""
    path = Path(repo_root) / "simulations" / simulation / "simulation_info.yaml"
    info = yaml.safe_load(path.read_text(encoding="utf-8"))
    return Box(
        first_file=int(info["input"]["first_file"]),
        last_file=int(info["input"]["last_file"]),
        box_size=float(info["simulation"]["box_size"]["value"]),
        hubble_h=float(info["simulation"]["cosmology"]["hubble_h"]),
    )


def read_baryon_fraction(simulation, repo_root=REPO_ROOT):
    """Read ``GlobalBaryonFraction`` from the ``sage16`` run file shipped for ``simulation``."""
    path = Path(repo_root) / "models" / "sage16" / "input" / f"sage16_{simulation}.yaml"
    run_file = yaml.safe_load(path.read_text(encoding="utf-8"))
    return float(run_file["modules"]["parameters"]["GlobalBaryonFraction"])


# ---------------------------------------------------------------------------------------------
# Reading a run
# ---------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Run:
    """A whole-box run's identity, from the ``RunProperties`` of its ``model.hdf5``.

    Attributes:
        files: the ``model_NNN.hdf5`` paths in increasing file number.
        snapshots: the output snapshot numbers, increasing.
        redshifts: the redshift of every snapshot number from 0, not only the output ones.
    """

    master: Path
    files: tuple[Path, ...]
    snapshots: tuple[int, ...]
    redshifts: tuple[float, ...]
    box_size: float
    hubble_h: float
    id_multiplier: int

    @property
    def volume(self):
        """The box's volume in (Mpc/h)^3."""
        return self.box_size**3


@dataclass(frozen=True)
class Galaxies:
    """Selected fields of every galaxy of a run at one output snapshot, as stored."""

    run: Run
    snapshot: int
    fields: dict[str, np.ndarray]

    @property
    def redshift(self):
        """The snapshot's redshift."""
        return self.run.redshifts[self.snapshot]

    def wide(self, name):
        """Return field ``name`` in float64."""
        return self.fields[name].astype(np.float64)


def _member(group, name, path):
    """Return ``group[name]``, refusing a file that lacks it."""
    if name not in group:
        raise ReductionError(f"{path}: no {group.name.rstrip('/')}/{name}")
    return group[name]


def _attribute(properties, name, path):
    """Return a one-element attribute of ``RunProperties`` as a Python scalar."""
    if name not in properties.attrs:
        raise ReductionError(f"{path}: RunProperties has no attribute {name}")
    return np.asarray(properties.attrs[name]).item()


def _snapshot_numbers(handle):
    """Return the numbers of a file's ``Snap%03d`` groups, increasing."""
    matches = (re.fullmatch(r"Snap(\d{3,})", name) for name in handle)
    return tuple(sorted(int(match.group(1)) for match in matches if match))


def read_run(output_dir, box):
    """Check that ``output_dir`` holds the whole of ``box`` and return its :class:`Run`.

    ``box`` is the :class:`Box` the caller read from the simulation package. Raises
    :class:`ReductionError` when the file range, ``BoxSize`` or ``Hubble_h`` differs from it or
    when a file of the range is missing: Mimic skips a missing tree file and still succeeds.
    """
    output_dir = Path(output_dir)
    master = output_dir / "model.hdf5"
    if not master.is_file():
        raise ReductionError(f"{master}: no such file")
    with h5py.File(master, "r") as handle:
        properties = _member(handle, "RunProperties", master)
        expected = {
            "FirstFile": box.first_file,
            "LastFile": box.last_file,
            "BoxSize": box.box_size,
            "Hubble_h": box.hubble_h,
        }
        for name, value in expected.items():
            found = _attribute(properties, name, master)
            if found != value:
                raise ReductionError(f"{master}: {name} is {found}, the whole box has {value}")
        id_multiplier = _attribute(properties, "UniqueGalaxyIDMultiplier", master)
        redshifts = tuple(_member(properties, "Redshifts", master)[:].tolist())
        snapshots = _snapshot_numbers(handle)

    if snapshots and snapshots[-1] >= len(redshifts):
        raise ReductionError(f"{master}: Redshifts has no entry for snapshot {snapshots[-1]}")
    files = tuple(
        output_dir / f"model_{number:03d}.hdf5"
        for number in range(box.first_file, box.last_file + 1)
    )
    missing = [path.name for path in files if not path.is_file()]
    if missing:
        raise ReductionError(f"{output_dir}: missing output file(s) {', '.join(missing)}")
    return Run(
        master=master,
        files=files,
        snapshots=snapshots,
        redshifts=redshifts,
        box_size=box.box_size,
        hubble_h=box.hubble_h,
        id_multiplier=id_multiplier,
    )


def _check_units(handle, fields, path):
    """Refuse a file whose ``FieldMetadata`` lacks a field or gives it another unit."""
    metadata = _member(_member(handle, "RunProperties", path), "FieldMetadata", path)[:]
    units = {row["field_name"].decode(): row["units"].decode() for row in metadata}
    for name in fields:
        if name not in units:
            raise ReductionError(f"{path}: field {name} is not in FieldMetadata")
        if units[name] != FIELD_UNITS[name]:
            raise ReductionError(
                f"{path}: field {name} has unit {units[name]!r}, expected {FIELD_UNITS[name]!r}"
            )


def _check_values(name, values, snapshot, path):
    """Refuse a value that no galaxy of these runs can have."""
    if not np.all(np.isfinite(values)):
        problem = "a NaN or an infinity"
    elif name == "Type" and not np.all(np.isin(values, GALAXY_TYPES)):
        problem = "a value other than 0, 1 or 2"
    elif np.any(values < 0):
        # A negative UniqueGalaxyID marks a created record, which no rung of the ladder makes.
        problem = "a negative value"
    else:
        return
    raise ReductionError(f"{path}: field {name} at snapshot {snapshot} holds {problem}")


def read_snapshot(output_dir, box, snapshot, fields):
    """Read ``fields`` of every galaxy of a whole-box run at one output snapshot.

    Returns a :class:`Galaxies`, its rows in increasing file number and stored order. Only the
    named members of the galaxy record are kept in memory: HDF5 reads whole compound records from
    disk, so the I/O of a reduction is that of the snapshot's whole dataset. Raises
    :class:`ReductionError` for a run that is not the whole of ``box`` (:func:`read_run`), a file
    whose output snapshots differ from ``model.hdf5``'s, a field that is missing or not in its
    expected unit, and a bad value (a NaN, an infinity, a negative mass, rate or identifier, or a
    ``Type`` other than 0, 1 or 2).
    """
    run = read_run(output_dir, box)
    if snapshot not in run.snapshots:
        raise ReductionError(f"{run.master}: snapshot {snapshot} is not an output snapshot")
    with h5py.File(run.master, "r") as handle:
        _check_units(handle, fields, run.master)

    parts = {name: [] for name in fields}
    for path in run.files:
        with h5py.File(path, "r") as handle:
            if _snapshot_numbers(handle) != run.snapshots:
                raise ReductionError(f"{path}: output snapshots differ from {run.master.name}'s")
            _check_units(handle, fields, path)
            dataset = _member(handle[f"Snap{snapshot:03d}"], "Galaxies", path)
            for name in fields:
                if name not in dataset.dtype.names:
                    raise ReductionError(f"{path}: field {name} is not in {dataset.name}")
            records = dataset.fields(list(fields))[:]
        for name in fields:
            values = records[name].copy()
            _check_values(name, values, snapshot, path)
            parts[name].append(values)
    # One field at a time, so that only one is ever held twice.
    columns = {name: np.concatenate(parts.pop(name)) for name in fields}
    return Galaxies(run=run, snapshot=snapshot, fields=columns)


# ---------------------------------------------------------------------------------------------
# Binning
# ---------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Bins:
    """Mass bins of equal width in dex, their edges in 1e10 Msun/h."""

    edges: np.ndarray
    width_dex: float

    @property
    def size(self):
        """The number of bins."""
        return self.edges.size - 1


def _mass_bins(first_dex, last_dex, per_dex):
    """Return the :class:`Bins` from ``10^first_dex`` to ``10^last_dex`` Msun/h."""
    steps = range(first_dex * per_dex, last_dex * per_dex + 1)
    edges = np.array([10.0 ** (k / per_dex - 10) for k in steps])
    return Bins(edges=edges, width_dex=1.0 / per_dex)


GALAXY_BINS = _mass_bins(7, 15, 10)
"""Galaxy and baryon mass: 0.1 dex from 10^7 to 10^15 Msun/h."""

HALO_BINS = _mass_bins(9, 16, 5)
"""Halo mass: 0.2 dex from 10^9 to 10^16 Msun/h."""

AGREEMENT_MASS_MIN = 10.0 ** (80 / 10 - 10)
"""The 10^8 Msun/h bin edge, in 1e10 Msun/h: the least ``sage16`` mass tested for agreement."""


class Accounting(NamedTuple):
    """Where the objects considered for a binned table went."""

    considered: int
    binned: int
    below_range: int
    above_range: int
    zero_mass: int


def _place(masses, bins):
    """Return each float64 mass's bin number and the :class:`Accounting` of them all.

    A mass outside the range, or zero, gets the number one past the last bin.
    """
    slots = np.searchsorted(bins.edges, masses, side="right") - 1
    slots[slots < 0] = bins.size
    zero = masses == 0.0
    accounting = Accounting(
        considered=masses.size,
        binned=int(np.count_nonzero(slots < bins.size)),
        below_range=int(np.count_nonzero((masses < bins.edges[0]) & ~zero)),
        above_range=int(np.count_nonzero(masses >= bins.edges[-1])),
        zero_mass=int(np.count_nonzero(zero)),
    )
    return slots, accounting


def _slot_counts(slots, bins):
    """Count the objects in each bin, then those outside every bin."""
    return np.bincount(slots, minlength=bins.size + 1)


def _slot_sums(slots, values, bins):
    """Sum float64 ``values`` in each bin, then over the objects outside every bin."""
    return np.bincount(slots, weights=values, minlength=bins.size + 1)


def _bin_quantiles(slots, values, bins):
    """Return the median, 16th and 84th percentile of ``values`` in each bin, as three arrays."""
    ordered = values[np.argsort(slots, kind="stable")]
    stops = np.cumsum(_slot_counts(slots, bins))[: bins.size]
    quantiles = np.full((len(QUANTILES), bins.size), np.nan)
    start = 0
    for number, stop in enumerate(stops):
        if stop > start:
            quantiles[:, number] = np.quantile(ordered[start:stop], QUANTILES, method="linear")
        start = stop
    return quantiles


def _bin_rows(galaxies, bins, *columns):
    """Return one row per bin: snapshot, redshift, the bin's edges, then ``columns``."""
    edges = bins.edges.tolist()
    values = [column[: bins.size].tolist() for column in columns]
    return [
        (galaxies.snapshot, galaxies.redshift, *row)
        for row in zip(edges[:-1], edges[1:], *values, strict=True)
    ]


# ---------------------------------------------------------------------------------------------
# The tables of one run
# ---------------------------------------------------------------------------------------------


def reservoir_fields(package):
    """Return the fields :func:`reservoir_sums` reads for ``package``."""
    return ("Type", "Mvir", "CentralMvir", *RESERVOIRS[package])


def density_fields(package):
    """Return the fields :func:`cosmic_densities` reads for ``package``."""
    return ("StarFormationRate", *RESERVOIRS[package])


def _baryon_masses(galaxies, baryon_fraction):
    """Return ``baryon_fraction`` times ``Mvir`` of every ``Type`` 0 galaxy."""
    return baryon_fraction * galaxies.wide("Mvir")[galaxies.fields["Type"] == 0]


def stellar_mass_function(galaxies):
    """Return the ``smf.csv`` rows: every galaxy with stellar mass, per 0.1 dex of it."""
    slots, _ = _place(galaxies.wide("StellarMass"), GALAXY_BINS)
    by_type = [
        _slot_counts(slots[galaxies.fields["Type"] == kind], GALAXY_BINS) for kind in GALAXY_TYPES
    ]
    count = _slot_counts(slots, GALAXY_BINS)
    density = count / (galaxies.run.volume * GALAXY_BINS.width_dex)
    return _bin_rows(galaxies, GALAXY_BINS, count, *by_type, density)


def baryon_mass_function(galaxies, baryon_fraction):
    """Return the ``baryon_hmf.csv`` rows: ``Type`` 0 halos per 0.1 dex of their baryon share.

    The mass binned is ``baryon_fraction`` times ``Mvir``; the caller reads the fraction with
    :func:`read_baryon_fraction`.
    """
    slots, _ = _place(_baryon_masses(galaxies, baryon_fraction), GALAXY_BINS)
    count = _slot_counts(slots, GALAXY_BINS)
    density = count / (galaxies.run.volume * GALAXY_BINS.width_dex)
    fraction = np.full(GALAXY_BINS.size, baryon_fraction, dtype=np.float64)
    return _bin_rows(galaxies, GALAXY_BINS, count, density, fraction)


def stellar_to_halo_relation(galaxies):
    """Return the ``shmr.csv`` rows: the stellar mass of centrals per 0.2 dex of their ``Mvir``.

    Centrals without stars are counted and enter the quantiles as zeros.
    """
    central = galaxies.fields["Type"] == 0
    stellar_mass = galaxies.wide("StellarMass")[central]
    slots, _ = _place(galaxies.wide("Mvir")[central], HALO_BINS)
    return _bin_rows(
        galaxies,
        HALO_BINS,
        _slot_counts(slots, HALO_BINS),
        _slot_counts(slots[stellar_mass == 0.0], HALO_BINS),
        *_bin_quantiles(slots, stellar_mass, HALO_BINS),
    )


def reservoir_sums(galaxies, package):
    """Return the ``reservoirs.csv`` rows: each reservoir's mass per 0.2 dex of group mass.

    A galaxy belongs to its group's ``CentralMvir`` bin and a group is counted by its ``Type`` 0
    galaxy. The rows run over bins and, within a bin, over the package's reservoirs. The last row
    of each reservoir, its edges ``nan``, holds every group that no bin holds, so a reservoir's
    rows sum to its total in the box.
    """
    central = galaxies.fields["Type"] == 0
    slots, _ = _place(galaxies.wide("CentralMvir"), HALO_BINS)
    groups = _slot_counts(slots[central], HALO_BINS).tolist()
    mvir = _slot_sums(slots[central], galaxies.wide("Mvir")[central], HALO_BINS).tolist()
    masses = {}
    for name in RESERVOIRS[package]:
        values = galaxies.wide(name)
        masses[name] = [
            _slot_sums(slots[members], values[members], HALO_BINS).tolist()
            for members in (central, ~central)
        ]

    edges = HALO_BINS.edges.tolist()
    bounds = [*zip(edges[:-1], edges[1:], strict=True), (np.nan, np.nan)]
    return [
        (
            galaxies.snapshot,
            galaxies.redshift,
            *bounds[slot],
            name,
            groups[slot],
            mvir[slot],
            in_centrals[slot],
            in_satellites[slot],
        )
        for slot in range(HALO_BINS.size + 1)
        for name, (in_centrals, in_satellites) in masses.items()
    ]


def cosmic_densities(galaxies, package):
    """Return the ``density.csv`` rows: each field's sum over every galaxy, over the volume."""
    return [
        (
            galaxies.snapshot,
            galaxies.redshift,
            name,
            f"{FIELD_UNITS[name]} per (Mpc/h)^3",
            float(np.sum(galaxies.wide(name)) / galaxies.run.volume),
        )
        for name in density_fields(package)
    ]


def galaxy_counts(galaxies, baryon_fraction=None):
    """Return the ``counts.csv`` rows: the galaxies, and where each binned table placed them.

    The rows of ``baryon_hmf.csv``'s accounting are given only with a ``baryon_fraction``, for the
    run that has that table. The ``reservoirs_galaxies_*`` rows count every galaxy, not groups, each
    placed by its group's ``CentralMvir``; the groups that no bin holds are in the ``nan``-edged
    rows of ``reservoirs.csv``.
    """
    kind = galaxies.fields["Type"]
    stellar_mass = galaxies.wide("StellarMass")
    mvir = galaxies.wide("Mvir")
    counts = {"galaxies": kind.size}
    for value in GALAXY_TYPES:
        counts[f"galaxies_type_{value}"] = int(np.count_nonzero(kind == value))
    counts["galaxies_with_stellar_mass"] = int(np.count_nonzero(stellar_mass > 0.0))

    placed = {"smf": _place(stellar_mass, GALAXY_BINS)[1]}
    if baryon_fraction is not None:
        placed["baryon_hmf"] = _place(_baryon_masses(galaxies, baryon_fraction), GALAXY_BINS)[1]
    placed["shmr"] = _place(mvir[kind == 0], HALO_BINS)[1]
    placed["reservoirs_galaxies"] = _place(galaxies.wide("CentralMvir"), HALO_BINS)[1]
    for table, accounting in placed.items():
        for name, count in accounting._asdict().items():
            counts[f"{table}_{name}"] = count
    return [
        (galaxies.snapshot, galaxies.redshift, quantity, count)
        for quantity, count in counts.items()
    ]


# ---------------------------------------------------------------------------------------------
# The two comparisons
# ---------------------------------------------------------------------------------------------


def _refuse_duplicates(galaxies):
    """Refuse a snapshot in which two galaxies share a ``UniqueGalaxyID``."""
    ordered = np.sort(galaxies.fields["UniqueGalaxyID"])
    repeated = ordered[1:][ordered[1:] == ordered[:-1]]
    if repeated.size:
        raise ReductionError(
            f"{galaxies.run.master.parent}: UniqueGalaxyID {repeated[0]} is not unique at "
            f"snapshot {galaxies.snapshot}"
        )


def join_match(sage16, sage26):
    """Match two runs on the same trees by ``UniqueGalaxyID`` and compare their stellar masses.

    Takes the two runs' :class:`Galaxies` at one snapshot and returns ``(match_rows, bin_rows)``,
    the rows of ``join_match.csv`` and ``join_match_bins.csv``. Ratios are ``sage26`` over
    ``sage16``. Agreement is tested on the matched galaxies of ``sage16`` mass at least 10^8 Msun/h
    (the denominator), where a galaxy without ``sage26`` stars disagrees.

    Raises :class:`ReductionError` when the runs differ in ``BoxSize``, ``Hubble_h``,
    ``UniqueGalaxyIDMultiplier``, output snapshots or redshifts, when the two snapshots differ, or
    when an identifier repeats within a run.
    """
    for name in ("box_size", "hubble_h", "id_multiplier", "snapshots", "redshifts"):
        if getattr(sage16.run, name) != getattr(sage26.run, name):
            raise ReductionError(
                f"{sage16.run.master.parent} and {sage26.run.master.parent} differ in {name}"
            )
    if sage16.snapshot != sage26.snapshot:
        raise ReductionError(f"snapshots {sage16.snapshot} and {sage26.snapshot} differ")
    _refuse_duplicates(sage16)
    _refuse_duplicates(sage26)

    ids16, ids26 = sage16.fields["UniqueGalaxyID"], sage26.fields["UniqueGalaxyID"]
    _, rows16, rows26 = np.intersect1d(ids16, ids26, assume_unique=True, return_indices=True)
    mass16 = sage16.wide("StellarMass")[rows16]
    mass26 = sage26.wide("StellarMass")[rows26]
    slots, accounting = _place(mass16, GALAXY_BINS)

    tested = mass16 >= AGREEMENT_MASS_MIN
    with np.errstate(divide="ignore"):  # log10(0) is -inf, which never agrees
        offset_dex = np.log10(mass26[tested] / mass16[tested])
    denominator = int(np.count_nonzero(tested))
    agree = int(np.count_nonzero(np.abs(offset_dex) <= AGREEMENT_DEX))
    match_row = (
        sage16.snapshot,
        sage16.redshift,
        ids16.size,
        ids26.size,
        accounting.considered,
        ids16.size - accounting.considered,
        ids26.size - accounting.considered,
        accounting.binned,
        accounting.below_range,
        accounting.above_range,
        accounting.zero_mass,
        denominator,
        int(np.count_nonzero(mass26[tested] == 0.0)),
        agree,
        agree / denominator if denominator else np.nan,
    )

    inside = slots < GALAXY_BINS.size
    slots, ratio = slots[inside], mass26[inside] / mass16[inside]
    bin_rows = _bin_rows(
        sage16,
        GALAXY_BINS,
        _slot_counts(slots, GALAXY_BINS),
        _slot_counts(slots[ratio == 0.0], GALAXY_BINS),
        *_bin_quantiles(slots, ratio, GALAXY_BINS),
    )
    return [match_row], bin_rows


def observed_mass_function(hubble_h, directory=None):
    """Return the ``observed_smf.csv`` rows: Baldry, Glazebrook & Driver (2008) in output units.

    The published masses and densities are taken from the table's h to ``hubble_h`` and then put
    in ``1e10 Msun/h`` and per ``(Mpc/h)^3`` per dex. No IMF shift is applied. ``directory``
    defaults to the repository's ``observations``. Raises :class:`ReductionError` when the sidecar
    states another h convention than the conversion assumes.
    """
    table, sidecar = read_table(OBSERVED_TABLE, directory)
    h_powers = {column["name"]: column["h_power"] for column in sidecar["columns"]}
    expected = {name: OBSERVED_DENSITY_H_POWER for name in OBSERVED_DENSITIES}
    expected["log10_mass"] = OBSERVED_MASS_H_POWER
    for name, h_power in expected.items():
        if h_powers[name] != h_power:
            raise ReductionError(
                f"{OBSERVED_TABLE}: {name} has h_power {h_powers[name]}, expected {h_power}"
            )
    if sidecar["table_h"] != OBSERVED_TABLE_H:
        raise ReductionError(
            f"{OBSERVED_TABLE}: table_h is {sidecar['table_h']}, expected {OBSERVED_TABLE_H}"
        )

    log_mass = convert_log_mass(
        table["log10_mass"], OBSERVED_MASS_H_POWER, hubble_h, table_h=OBSERVED_TABLE_H
    )
    mass = 10.0**log_mass * hubble_h / 1e10
    densities = [
        convert_density(table[name], OBSERVED_DENSITY_H_POWER, hubble_h, table_h=OBSERVED_TABLE_H)
        / hubble_h**3
        for name in OBSERVED_DENSITIES
    ]
    columns = [mass, *densities, table["n_gal"].astype(np.int64)]
    return list(zip(*(column.tolist() for column in columns), strict=True))


# ---------------------------------------------------------------------------------------------
# Writing
# ---------------------------------------------------------------------------------------------


def _cell(value):
    """Return a table cell as text: a float by ``repr``, so that it reads back exactly."""
    if isinstance(value, str):
        return value
    if isinstance(value, Integral):
        return str(int(value))
    if isinstance(value, Real):
        return repr(float(value))
    raise TypeError(f"{value!r} is not a table value")


def write_table(path, columns, rows):
    """Write a CSV table: one header line of ``columns``, then ``rows`` in the order given."""
    text = io.StringIO()
    writer = csv.writer(text, lineterminator="\n")
    writer.writerow(columns)
    for row in rows:
        if len(row) != len(columns):
            raise ValueError(f"{path}: a row of {len(row)} cells for {len(columns)} columns")
        writer.writerow([_cell(value) for value in row])
    Path(path).write_bytes(text.getvalue().encode("utf-8"))
