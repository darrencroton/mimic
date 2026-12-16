"""Controls of the ladder's table functions.

The controls run on one synthetic catalogue, written to disk in Mimic's HDF5 layout: two
``model_NNN.hdf5`` files, two output snapshots, all three galaxy types. Its numbers are small
enough to reduce by hand, and the expected values below are worked out in the comments beside them.
Every table function has a known-good control, which must return those values, and known-bad ones,
where the same catalogue carries one fault that must change the result or be refused.

Run with ``python -m unittest discover -s experiments/lab-ladder/tests``.
"""

import math
import os
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import h5py
import numpy as np
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT / "observations"))
sys.path.insert(0, str(REPO_ROOT / "experiments" / "lab-ladder"))

import ladder_tables as lt  # noqa: E402

MASS = "1e10 Msun/h"

# The stored record: name, dtype, unit. Pos and SFHMassDisk are not read by any table; they give
# the record the array members that Mimic's has.
RECORD = (
    ("Type", "<i4", "dimensionless"),
    ("UniqueGalaxyID", "<i8", "dimensionless"),
    ("Mvir", "<f8", MASS),
    ("CentralMvir", "<f8", MASS),
    ("Pos", ("<f4", (3,)), "Mpc/h"),
    ("StellarMass", "<f4", MASS),
    ("HotGas", "<f4", MASS),
    ("ColdGas", "<f4", MASS),
    ("EjectedGas", "<f4", MASS),
    ("ICS", "<f4", MASS),
    ("BlackHoleMass", "<f4", MASS),
    ("StarFormationRate", "<f4", "Msun/yr"),
    ("CGMgas", "<f4", MASS),
    ("SFHMassDisk", ("<f4", (4,)), MASS),
)
SAGE26_ONLY = ("CGMgas", "SFHMassDisk")

BOX = lt.Box(first_file=0, last_file=1, box_size=10.0, hubble_h=0.73)
VOLUME = 1000.0  # 10 Mpc/h cubed
REDSHIFTS = (5.0, 2.0, 1.0, 0.0)
EARLY, LATE = 1, 3  # the output snapshots, at redshifts 2 and 0
BARYON_FRACTION = 0.25

# The synthetic catalogue: CATALOGUE[snapshot][file number] is a list of galaxies. Masses are in
# 1e10 Msun/h, so a stellar mass of 1 is 10^10 Msun/h. Every float32 value is exact.
NAMES = (
    "UniqueGalaxyID",
    "Type",
    "Mvir",
    "CentralMvir",
    "StellarMass",
    "HotGas",
    "ColdGas",
    "EjectedGas",
    "ICS",
    "BlackHoleMass",
    "CGMgas",
    "StarFormationRate",
)
A, B, C, D, E, F, G, H, I, J, K, L = (10**9 + number for number in range(12))
CATALOGUE = {
    EARLY: [
        [(K, 0, 1.0, 1.0, 0.5, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 4.0)],
        [(L, 1, 0.5, 1.0, 0.0, 0.25, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)],
    ],
    LATE: [
        [
            (A, 0, 100.0, 100.0, 2.0, 8.0, 1.0, 0.5, 0.25, 0.125, 4.0, 2.0),
            (B, 1, 10.0, 100.0, 1.0, 0.5, 0.25, 0.0, 0.0, 0.0625, 1.0, 0.5),
            (C, 2, 0.0, 100.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0),
            (D, 0, 120.0, 120.0, 0.0, 16.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0),
        ],
        [
            (E, 0, 110.0, 110.0, 4.0, 4.0, 2.0, 1.0, 0.5, 0.25, 2.0, 1.0),
            (F, 0, 0.05, 0.05, 2.0**-11, 2.0**-10, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0),
            (G, 1, 20.0, 110.0, 2.0, 0.25, 0.5, 0.125, 0.0, 0.0, 0.5, 0.25),
            (H, 0, 2.0e6, 2.0e6, 2.0e5, 1024.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0),
            (I, 0, 0.0, 0.0, 0.0, 0.5, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0),
            (J, 2, 1.0, 2.0e6, 8.0, 0.0, 0.5, 0.0, 0.0, 0.0, 0.0, 0.0),
        ],
    ],
}


def edge(dex):
    """The value in 1e10 Msun/h of 10^dex Msun/h."""
    return 10.0 ** (dex - 10)


def catalogue(**changes):
    """A copy of the catalogue as dicts; ``changes`` scale a field everywhere by a factor."""
    galaxies = {
        snapshot: [[dict(zip(NAMES, row, strict=True)) for row in rows] for rows in files]
        for snapshot, files in CATALOGUE.items()
    }
    for files in galaxies.values():
        for row in (row for rows in files for row in rows):
            for name, factor in changes.items():
                row[name] *= factor
    return galaxies


def find(galaxies, identifier):
    """The row of one galaxy and the list that holds it."""
    for files in galaxies.values():
        for rows in files:
            for row in rows:
                if row["UniqueGalaxyID"] == identifier:
                    return row, rows
    raise AssertionError(f"no galaxy {identifier}")


def with_field(identifier, name, value):
    """The catalogue with one field of one galaxy changed."""
    galaxies = catalogue()
    find(galaxies, identifier)[0][name] = value
    return galaxies


def without(identifier):
    """The catalogue with one galaxy lost from its file."""
    galaxies = catalogue()
    row, rows = find(galaxies, identifier)
    rows.remove(row)
    return galaxies


def write_properties(handle, package, units, redshifts):
    """Write the ``RunProperties`` members that Mimic puts in every file."""
    properties = handle.create_group("RunProperties")
    properties.attrs["UniqueGalaxyIDMultiplier"] = np.array([10**9], dtype=np.int64)
    properties["Redshifts"] = np.array(redshifts, dtype=np.float64)
    rows = [
        (name.encode(), units.get(name, unit).encode(), b"")
        for name, _, unit in RECORD
        if (package == "sage26" or name not in SAGE26_ONLY) and units.get(name, unit) is not None
    ]
    properties["FieldMetadata"] = np.array(
        rows, dtype=[("field_name", "S64"), ("units", "S128"), ("description", "S256")]
    )
    return properties


def write_run(
    output_dir,
    galaxies=None,
    package="sage16",
    *,
    attributes=None,
    units=None,
    file_units=None,
    redshifts=REDSHIFTS,
    creation_order=1,
):
    """Write ``galaxies`` as a run's ``output`` directory, in Mimic's HDF5 layout.

    ``attributes`` overrides ``RunProperties`` attributes of the master file. ``units`` overrides
    the declared unit of a field in every file (``None`` leaves the field out) and ``file_units``
    only in ``model_001.hdf5``. ``creation_order`` -1 creates the files last first.
    """
    galaxies = catalogue() if galaxies is None else galaxies
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True)
    dtype = np.dtype(
        [
            (name, kind) if isinstance(kind, str) else (name, *kind)
            for name, kind, _ in RECORD
            if package == "sage26" or name not in SAGE26_ONLY
        ]
    )
    units = units or {}
    n_files = len(next(iter(galaxies.values())))
    for number in list(range(n_files))[::creation_order]:
        with h5py.File(output_dir / f"model_{number:03d}.hdf5", "w") as handle:
            own_units = {**units, **(file_units or {})} if number == 1 else units
            write_properties(handle, package, own_units, redshifts)
            for snapshot, files in galaxies.items():
                records = np.zeros(len(files[number]), dtype=dtype)
                for record, row in zip(records, files[number], strict=True):
                    for name in NAMES:
                        if name in dtype.names:
                            record[name] = row[name]
                group = handle.create_group(f"Snap{snapshot:03d}")
                dataset = group.create_dataset("Galaxies", data=records, maxshape=(None,))
                dataset.attrs["TotHalosPerSnap"] = np.array([records.size], dtype=np.int64)
                group["TreeHalosPerSnap"] = np.array([records.size], dtype=np.int32)
    with h5py.File(output_dir / "model.hdf5", "w") as handle:
        properties = write_properties(handle, package, units, redshifts)
        values = {
            "FirstFile": np.int32(0),
            "LastFile": np.int32(n_files - 1),
            "BoxSize": BOX.box_size,
            "Hubble_h": BOX.hubble_h,
            **(attributes or {}),
        }
        for name, value in values.items():
            properties.attrs[name] = np.array([value])
        for snapshot in galaxies:
            for number in range(n_files):
                handle[f"Snap{snapshot:03d}/File{number:03d}/Galaxies"] = h5py.ExternalLink(
                    f"model_{number:03d}.hdf5", f"Snap{snapshot:03d}/Galaxies"
                )
    return output_dir


def in_memory(box=BOX, **fields):
    """A one-snapshot :class:`ladder_tables.Galaxies` of given fields, for placement tests."""
    run = lt.Run(
        master=Path("memory/model.hdf5"),
        files=(),
        snapshots=(0,),
        redshifts=(0.0,),
        box_size=box.box_size,
        hubble_h=box.hubble_h,
        id_multiplier=10**9,
    )
    arrays = {name: np.asarray(values) for name, values in fields.items()}
    return lt.Galaxies(run=run, snapshot=0, fields=arrays)


def column(columns, rows, name):
    """One named column of a table's rows."""
    return [row[columns.index(name)] for row in rows]


# ---------------------------------------------------------------------------------------------
# Expected values, by hand
# ---------------------------------------------------------------------------------------------


def expected_bins(snapshot, redshift, dex_range, per_dex, empty, filled):
    """A full binned table: ``empty`` in every bin but those of ``filled``, {lower dex: values}."""
    first, last = dex_range
    rows = []
    for k in range(first * per_dex, last * per_dex):
        values = filled.get(k / per_dex, empty)
        rows.append((snapshot, redshift, edge(k / per_dex), edge((k + 1) / per_dex), *values))
    return rows


# log10 of the stellar masses: A and G 2 -> 10.301, B 1 -> 10.000, E 4 -> 10.602, J 8 -> 10.903;
# C, D and I have none, F (2^-11) is 10^6.69, below the range, and H (2e5) 10^15.3, above it.
# At the early snapshot K's 0.5 is 10^9.699 and L has none.
# A bin of n galaxies has density n / (1000 x 0.1) = n / 100.
EXPECTED_SMF = {
    LATE: expected_bins(
        LATE,
        0.0,
        (7, 15),
        10,
        (0, 0, 0, 0, 0.0),
        {
            10.0: (1, 0, 1, 0, 0.01),
            10.3: (2, 1, 1, 0, 0.02),
            10.6: (1, 1, 0, 0, 0.01),
            10.9: (1, 0, 0, 1, 0.01),
        },
    ),
    EARLY: expected_bins(EARLY, 2.0, (7, 15), 10, (0, 0, 0, 0, 0.0), {9.6: (1, 1, 0, 0, 0.01)}),
}

# A quarter of the centrals' Mvir: A 25 -> 11.398, D 30 -> 11.477, E 27.5 -> 11.439,
# F 0.0125 -> 8.097, H 5e5 -> 15.7 (above), I 0. Early: K 0.25 -> 9.398.
EXPECTED_BARYON_HMF = {
    LATE: expected_bins(
        LATE,
        0.0,
        (7, 15),
        10,
        (0, 0.0, 0.25),
        {8.0: (1, 0.01, 0.25), 11.3: (1, 0.01, 0.25), 11.4: (2, 0.02, 0.25)},
    ),
    EARLY: expected_bins(EARLY, 2.0, (7, 15), 10, (0, 0.0, 0.25), {9.3: (1, 0.01, 0.25)}),
}

# The centrals' Mvir: A 100 is the 10^12 edge, D 120 -> 12.079, E 110 -> 12.041, all in the bin
# from 10^12 to 10^12.2; F 0.05 is below 10^9, H 2e6 above 10^16, I 0. Their stellar masses in
# order are 0, 2, 4 (one zero): the median is 2, the 16th percentile lies at position 0.16 x 2 =
# 0.32, so 0.64, and the 84th at 1.68, so 2 + 0.68 x 2 = 3.36. Early: K at the 10^10 edge, 0.5.
NO_QUANTILES = (math.nan, math.nan, math.nan)
EXPECTED_SHMR = {
    LATE: expected_bins(
        LATE, 0.0, (9, 16), 5, (0, 0, *NO_QUANTILES), {12.0: (3, 1, 2.0, 0.64, 3.36)}
    ),
    EARLY: expected_bins(
        EARLY, 2.0, (9, 16), 5, (0, 0, *NO_QUANTILES), {10.0: (1, 0, 0.5, 0.5, 0.5)}
    ),
}

# Groups A (with B and C), D and E (with G) are in the bin from 10^12: 3 groups, Mvir 100 + 120 +
# 110 = 330. Groups F, H (with J) and I are in no bin: 3 groups, Mvir 0.05 + 2e6 + 0.
# {reservoir: (binned centrals A + D + E, binned satellites B + C + G,
#              other centrals F + H + I, other satellites J)}
LATE_RESERVOIRS = {
    "HotGas": (28.0, 0.75, 2.0**-10 + 1024.5, 0.0),  # 8 + 16 + 4; 0.5 + 0 + 0.25; F + H + I; 0
    "ColdGas": (3.0, 0.75, 0.0, 0.5),  # 1 + 0 + 2; 0.25 + 0 + 0.5; 0; J
    "EjectedGas": (1.5, 0.125, 0.0, 0.0),  # 0.5 + 0 + 1; G
    "StellarMass": (6.0, 3.0, 2.0**-11 + 200000.0, 8.0),  # 2 + 0 + 4; 1 + 0 + 2; F + H; J
    "ICS": (0.75, 0.0, 0.0, 0.0),  # 0.25 + 0 + 0.5
    "BlackHoleMass": (0.375, 0.0625, 1.0, 0.0),  # 0.125 + 0 + 0.25; B; H
    "CGMgas": (6.0, 1.5, 0.0, 0.0),  # 4 + 0 + 2; 1 + 0 + 0.5
}
# Early: group K (with L, from the other file) is at the 10^10 edge.
EARLY_RESERVOIRS = {
    "HotGas": (1.0, 0.25, 0.0, 0.0),
    "StellarMass": (0.5, 0.0, 0.0, 0.0),
}
PACKAGE_RESERVOIRS = {
    "sage16": ("HotGas", "ColdGas", "EjectedGas", "StellarMass", "ICS", "BlackHoleMass"),
    "sage26": ("HotGas", "ColdGas", "EjectedGas", "StellarMass", "ICS", "BlackHoleMass", "CGMgas"),
}


def expected_reservoirs(snapshot, package):
    """The full ``reservoirs.csv`` rows of one snapshot, from the hand-worked sums above."""
    if snapshot == LATE:
        redshift, sums, lower = 0.0, LATE_RESERVOIRS, 12.0
        inside, outside = (3, 330.0), (3, 2000000.05)
    else:
        redshift, sums, lower = 2.0, EARLY_RESERVOIRS, 10.0
        inside, outside = (1, 1.0), (0, 0.0)
    rows = []
    for k in range(45, 80):
        for name in PACKAGE_RESERVOIRS[package]:
            values = (0, 0.0, 0.0, 0.0)
            if k / 5 == lower:
                values = (*inside, *sums.get(name, (0.0, 0.0))[:2])
            rows.append((snapshot, redshift, edge(k / 5), edge((k + 1) / 5), name, *values))
    for name in PACKAGE_RESERVOIRS[package]:
        others = sums.get(name, (0.0,) * 4)[2:]
        rows.append((snapshot, redshift, math.nan, math.nan, name, *outside, *others))
    return rows


# Sums over all galaxies of a snapshot, divided by 1000 (Mpc/h)^3. Star formation rate: 2 + 0.5 +
# 1 + 0.25 = 3.75. Each reservoir: the four sums above added.
LATE_DENSITIES = {
    "StarFormationRate": 0.00375,
    "HotGas": 1.0532509765625,
    "ColdGas": 0.00425,
    "EjectedGas": 0.001625,
    "StellarMass": 200.01700048828125,
    "ICS": 0.00075,
    "BlackHoleMass": 0.0014375,
    "CGMgas": 0.0075,
}
EARLY_DENSITIES = {"StarFormationRate": 0.004, "HotGas": 0.00125, "StellarMass": 0.0005}


def expected_densities(snapshot, package):
    """The full ``density.csv`` rows of one snapshot."""
    redshift, values = (0.0, LATE_DENSITIES) if snapshot == LATE else (2.0, EARLY_DENSITIES)
    rows = [
        (
            snapshot,
            redshift,
            "StarFormationRate",
            "Msun/yr per (Mpc/h)^3",
            values["StarFormationRate"],
        )
    ]
    for name in PACKAGE_RESERVOIRS[package]:
        rows.append((snapshot, redshift, name, "1e10 Msun/h per (Mpc/h)^3", values.get(name, 0.0)))
    return rows


# Late: ten galaxies, six of them centrals (A, D, E, F, H, I), B and G type 1, C and J type 2.
# C, D and I have no stars. The placements are those of the comments above; by CentralMvir, A, B,
# C, D, E and G are binned, F is below, H and J are above and I is zero.
EXPECTED_COUNTS = {
    LATE: {
        "galaxies": 10,
        "galaxies_type_0": 6,
        "galaxies_type_1": 2,
        "galaxies_type_2": 2,
        "galaxies_with_stellar_mass": 7,
        "smf": (10, 5, 1, 1, 3),
        "baryon_hmf": (6, 4, 0, 1, 1),
        "shmr": (6, 3, 1, 1, 1),
        "reservoirs_galaxies": (10, 6, 1, 2, 1),
    },
    EARLY: {
        "galaxies": 2,
        "galaxies_type_0": 1,
        "galaxies_type_1": 1,
        "galaxies_type_2": 0,
        "galaxies_with_stellar_mass": 1,
        "smf": (2, 1, 0, 0, 1),
        "baryon_hmf": (1, 1, 0, 0, 0),
        "shmr": (1, 1, 0, 0, 0),
        "reservoirs_galaxies": (2, 2, 0, 0, 0),
    },
}
ACCOUNTING = ("considered", "binned", "below_range", "above_range", "zero_mass")


def expected_counts(snapshot, with_baryons):
    """The full ``counts.csv`` rows of one snapshot."""
    redshift = 0.0 if snapshot == LATE else 2.0
    rows = []
    for name, value in EXPECTED_COUNTS[snapshot].items():
        if name == "baryon_hmf" and not with_baryons:
            continue
        if isinstance(value, tuple):
            for part, count in zip(ACCOUNTING, value, strict=True):
                rows.append((snapshot, redshift, f"{name}_{part}", count))
        else:
            rows.append((snapshot, redshift, name, value))
    return rows


# The join partner: the catalogue with other stellar masses, I lost and X made. The ratios of the
# matched galaxies are A 2.5/2 = 1.25 (0.097 dex, agrees), B 1 (agrees), E 8/4 = 2 (0.301 dex),
# G 0/2 = 0 (disagrees), H 1 (agrees, above the bins), J 1 (agrees), F 1 (below 10^8, untested);
# C and D have no sage16 stars.
X = 10**9 + 100
PARTNER_MASSES = {A: 2.5, C: 1.0, E: 8.0, G: 0.0}


def partner_catalogue():
    """The catalogue of the run matched against the first, its rows in another order."""
    galaxies = catalogue()
    for identifier, mass in PARTNER_MASSES.items():
        find(galaxies, identifier)[0]["StellarMass"] = mass
    lost, rows = find(galaxies, I)
    rows.remove(lost)
    rows.append({**lost, "UniqueGalaxyID": X})
    rows.reverse()
    return galaxies


# Late: 10 galaxies in each run, 9 matched, I and X not. Of the 9, A, B, E, G and J are binned, F
# is below, H above, C and D zero. The denominator is A, B, E, G, H and J; G has no sage26 stars;
# A, B, H and J agree.
EXPECTED_JOIN = {
    LATE: [(LATE, 0.0, 10, 10, 9, 1, 1, 5, 1, 1, 2, 6, 1, 4, 4 / 6)],
    EARLY: [(EARLY, 2.0, 2, 2, 2, 0, 0, 1, 0, 0, 1, 1, 0, 1, 1.0)],
}
# The bin from 10^10.3 holds A (1.25) and G (0): median 0.625, percentiles 0.16 x 1.25 = 0.2 and
# 0.84 x 1.25 = 1.05.
EXPECTED_JOIN_BINS = {
    LATE: expected_bins(
        LATE,
        0.0,
        (7, 15),
        10,
        (0, 0, *NO_QUANTILES),
        {
            10.0: (1, 0, 1.0, 1.0, 1.0),
            10.3: (2, 1, 0.625, 0.2, 1.05),
            10.6: (1, 0, 2.0, 2.0, 2.0),
            10.9: (1, 0, 1.0, 1.0, 1.0),
        },
    ),
    EARLY: expected_bins(
        EARLY, 2.0, (7, 15), 10, (0, 0, *NO_QUANTILES), {9.6: (1, 0, 1.0, 1.0, 1.0)}
    ),
}

# A second pair of runs, for the two thresholds of the match: galaxies on each side of both. No
# float32 is 10^8 Msun/h, 0.01 in the stored unit: float32(0.01) is 0.00999999977648258, the last
# below it, and the next float32, 0.0100000007078052, is the first above.
LAST_BELOW = np.float32(0.01)
FIRST_ABOVE = np.nextafter(LAST_BELOW, np.float32(1.0))
# {galaxy: (sage16 mass, sage26 mass)}. A and B have one mass in both runs. C, D, E and G have
# the exact sage16 masses 1, 2, 4 and 8, each in a bin of its own, so that their ratios are
# 10^0.09, 10^0.11, 10^-0.09 and 10^-0.11 as float32 rounds them.
THRESHOLD_RATIOS = {
    name: float(np.float32(10.0**dex))
    for name, dex in ((C, 0.09), (D, 0.11), (E, -0.09), (G, -0.11))
}
THRESHOLD_MASSES = {
    A: (LAST_BELOW, LAST_BELOW),
    B: (FIRST_ABOVE, FIRST_ABOVE),
    C: (1.0, 1.0 * THRESHOLD_RATIOS[C]),
    D: (2.0, 2.0 * THRESHOLD_RATIOS[D]),
    E: (4.0, 4.0 * THRESHOLD_RATIOS[E]),
    G: (8.0, 8.0 * THRESHOLD_RATIOS[G]),
}


def threshold_catalogue(run):
    """The galaxies of `THRESHOLD_MASSES` with their masses in run 0 (``sage16``) or 1."""
    rows = [
        {**dict.fromkeys(NAMES, 0.0), "UniqueGalaxyID": name, "StellarMass": masses[run]}
        for name, masses in THRESHOLD_MASSES.items()
    ]
    return {LATE: [rows[:3], rows[3:]]}


def expected_threshold_row(denominator, agree):
    """The ``join_match.csv`` row: 6 galaxies in each run, all matched and binned."""
    fraction = agree / denominator
    return (LATE, 0.0, 6, 6, 6, 0, 0, 6, 0, 0, 0, denominator, 0, agree, fraction)


# A is below 10^8 and not tested, so the denominator is B, C, D, E and G: 5. B (0 dex), C (0.09)
# and E (-0.09) are within 0.1 dex, D (0.11) and G (-0.11) are not: 3 agree.
EXPECTED_THRESHOLD_ROW = expected_threshold_row(5, 3)
# The same with one threshold moved:
#   10^7.9 (0.00794): A is tested too, and agrees: 6 and 4.
#   10^8.1 (0.0126): B is not tested: C, D, E and G, of which C and E agree: 4 and 2.
#   0.08 dex: C and E no longer agree, B alone does: 5 and 1.
#   0.12 dex: D and G agree too: 5 and 5.
MOVED_THRESHOLDS = (
    ("AGREEMENT_MASS_MIN", 10.0**-2.1, expected_threshold_row(6, 4)),
    ("AGREEMENT_MASS_MIN", 10.0**-1.9, expected_threshold_row(4, 2)),
    ("AGREEMENT_DEX", 0.08, expected_threshold_row(5, 1)),
    ("AGREEMENT_DEX", 0.12, expected_threshold_row(5, 5)),
)
# Each galaxy is alone in its bin: A in the last below 10^8, B in the first from it, and C, D, E
# and G (1, 2, 4 and 8) in those from 10^10, 10^10.3, 10^10.6 and 10^10.9.
EXPECTED_THRESHOLD_BINS = expected_bins(
    LATE,
    0.0,
    (7, 15),
    10,
    (0, 0, *NO_QUANTILES),
    {
        7.9: (1, 0, 1.0, 1.0, 1.0),
        8.0: (1, 0, 1.0, 1.0, 1.0),
        10.0: (1, 0, *[THRESHOLD_RATIOS[C]] * 3),
        10.3: (1, 0, *[THRESHOLD_RATIOS[D]] * 3),
        10.6: (1, 0, *[THRESHOLD_RATIOS[E]] * 3),
        10.9: (1, 0, *[THRESHOLD_RATIOS[G]] * 3),
    },
)


# ---------------------------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------------------------


class TableCase(unittest.TestCase):
    """A test case with a temporary directory and row-by-row table comparison."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)

    def same_rows(self, rows, expected):
        """True when the rows have the expected types and values (floats to 1e-13 relative)."""
        if len(rows) != len(expected):
            return False
        for row, wanted in zip(rows, expected, strict=True):
            if [type(value) for value in row] != [type(value) for value in wanted]:
                return False
            for value, want in zip(row, wanted, strict=True):
                if isinstance(want, float):
                    both_nan = math.isnan(value) and math.isnan(want)
                    if not both_nan and not math.isclose(value, want, rel_tol=1e-13):
                        return False
                elif value != want:
                    return False
        return True

    def assert_rows(self, rows, expected):
        """Fail naming the first row that differs from the expected one."""
        self.assertEqual(len(rows), len(expected))
        for row, wanted in zip(rows, expected, strict=True):
            self.assertTrue(self.same_rows([row], [wanted]), f"\n got {row}\nwant {wanted}")

    def read(self, name, galaxies=None, package="sage16", snapshot=LATE, **options):
        """Write a run and read every field the tables use at one snapshot."""
        output_dir = self.tmp / name
        if not output_dir.exists():
            write_run(output_dir, galaxies, package, **options)
        fields = [field for field in NAMES if package == "sage26" or field != "CGMgas"]
        return lt.read_snapshot(output_dir, BOX, snapshot, fields)


class TestReadSnapshot(TableCase):
    """Reading one snapshot of a whole-box run, and every refusal."""

    def test_rows_come_in_file_number_and_stored_order(self):
        run_dir = write_run(self.tmp / "run", creation_order=-1)
        galaxies = lt.read_snapshot(run_dir, BOX, LATE, ("UniqueGalaxyID", "StellarMass", "Mvir"))
        self.assertEqual(galaxies.fields["UniqueGalaxyID"].tolist(), [A, B, C, D, E, F, G, H, I, J])
        self.assertEqual(
            galaxies.fields["StellarMass"].tolist(), [2, 1, 0, 0, 4, 2**-11, 2, 2e5, 0, 8]
        )
        self.assertEqual(set(galaxies.fields), {"UniqueGalaxyID", "StellarMass", "Mvir"})
        self.assertEqual(galaxies.fields["StellarMass"].dtype, np.float32)
        self.assertEqual(galaxies.run.snapshots, (EARLY, LATE))
        self.assertEqual(galaxies.run.volume, VOLUME)

    def test_redshift_is_indexed_by_snapshot_number(self):
        self.assertEqual(self.read("run", snapshot=EARLY).redshift, 2.0)
        self.assertEqual(self.read("run", snapshot=LATE).redshift, 0.0)

    def test_a_run_that_is_not_the_whole_box_is_refused(self):
        run_dir = write_run(self.tmp / "run")
        cases = (
            ("last file", lt.Box(0, 2, 10.0, 0.73), "LastFile is 1"),
            ("first file", lt.Box(1, 1, 10.0, 0.73), "FirstFile is 0"),
            ("box size", lt.Box(0, 1, 20.0, 0.73), "BoxSize is 10.0"),
            ("hubble", lt.Box(0, 1, 10.0, 0.6774), "Hubble_h is 0.73"),
        )
        for name, box, message in cases:
            with self.subTest(name), self.assertRaisesRegex(lt.ReductionError, message):
                lt.read_snapshot(run_dir, box, LATE, ("Type",))

    def test_a_missing_file_is_refused(self):
        run_dir = write_run(self.tmp / "run")
        (run_dir / "model_001.hdf5").rename(self.tmp / "elsewhere.hdf5")
        with self.assertRaisesRegex(lt.ReductionError, "model_001.hdf5"):
            lt.read_snapshot(run_dir, BOX, LATE, ("Type",))
        with self.assertRaisesRegex(lt.ReductionError, "model.hdf5: no such file"):
            lt.read_snapshot(self.tmp / "absent", BOX, LATE, ("Type",))

    def test_files_with_other_snapshots_are_refused(self):
        run_dir = write_run(self.tmp / "run")
        with h5py.File(run_dir / "model_001.hdf5", "a") as handle:
            handle.move("Snap001", "Snap002")
        with self.assertRaisesRegex(lt.ReductionError, "model_001.hdf5: output snapshots differ"):
            lt.read_snapshot(run_dir, BOX, LATE, ("Type",))

    def test_a_snapshot_that_was_not_written_is_refused(self):
        run_dir = write_run(self.tmp / "run")
        with self.assertRaisesRegex(lt.ReductionError, "snapshot 2 is not an output snapshot"):
            lt.read_snapshot(run_dir, BOX, 2, ("Type",))

    def test_a_wrong_or_missing_unit_is_refused_naming_the_field(self):
        cases = (
            ("every file", {"units": {"StellarMass": "Msun"}}, "model.hdf5: field StellarMass"),
            ("one file", {"file_units": {"ColdGas": "Msun"}}, "model_001.hdf5: field ColdGas"),
            ("rate", {"units": {"StarFormationRate": "Msun/h/yr"}}, "field StarFormationRate"),
            ("type", {"units": {"Type": "none"}}, "field Type"),
            ("no metadata", {"file_units": {"ICS": None}}, "field ICS is not in FieldMetadata"),
        )
        for name, options, message in cases:
            with self.subTest(name), self.assertRaisesRegex(lt.ReductionError, message):
                self.read(name, **options)

    def test_a_field_missing_from_the_record_is_refused(self):
        run_dir = write_run(self.tmp / "run")
        with h5py.File(run_dir / "model_001.hdf5", "a") as handle:
            records = handle["Snap003/Galaxies"][:]
            names = [name for name in records.dtype.names if name != "ICS"]
            del handle["Snap003/Galaxies"]
            handle["Snap003/Galaxies"] = np.array(
                records[names].tolist(), dtype=[(name, records.dtype[name]) for name in names]
            )
        with self.assertRaisesRegex(lt.ReductionError, "model_001.hdf5: field ICS is not in"):
            lt.read_snapshot(run_dir, BOX, LATE, ("Type", "ICS"))

    def test_a_bad_value_is_refused_naming_field_file_and_snapshot(self):
        cases = (
            ("StellarMass", math.nan),
            ("HotGas", math.inf),
            ("Mvir", -math.inf),
            ("ColdGas", -1.0),
            ("StarFormationRate", -0.5),
            ("Type", 3),
            ("Type", -1),
            ("UniqueGalaxyID", -5),
        )
        for number, (name, value) in enumerate(cases):
            with self.subTest(field=name, value=value):
                message = f"model_001.hdf5: field {name} at snapshot 3"
                with self.assertRaisesRegex(lt.ReductionError, message):
                    self.read(f"run{number}", with_field(E, name, value))

    def test_mimics_own_output_is_read(self):
        # The repository's stored HDF5 baseline: one file of mini-Millennium, snapshot 63.
        baseline = REPO_ROOT / "tests" / "data" / "output" / "baseline" / "hdf5"
        fields = lt.reservoir_fields("sage16")
        galaxies = lt.read_snapshot(baseline, lt.Box(0, 0, 62.5, 0.73), 63, fields)
        with h5py.File(baseline / "model_000.hdf5", "r") as handle:
            written = handle["Snap063/Galaxies"].attrs["TotHalosPerSnap"][0]
        self.assertGreater(written, 0)
        self.assertEqual(galaxies.fields["Mvir"].size, written)
        self.assertGreater(galaxies.fields["Mvir"].max(), 0.0)


class TestRunTables(TableCase):
    """The tables of one run against the hand-worked values, and against single faults."""

    def tables(self, galaxies, package="sage16"):
        """Every table of one snapshot, by file name."""
        return {
            "smf": lt.stellar_mass_function(galaxies),
            "baryon_hmf": lt.baryon_mass_function(galaxies, BARYON_FRACTION),
            "shmr": lt.stellar_to_halo_relation(galaxies),
            "reservoirs": lt.reservoir_sums(galaxies, package),
            "density": lt.cosmic_densities(galaxies, package),
            "counts": lt.galaxy_counts(galaxies, BARYON_FRACTION),
        }

    def expected(self, snapshot, package="sage16"):
        """The hand-worked values of the same tables."""
        return {
            "smf": EXPECTED_SMF[snapshot],
            "baryon_hmf": EXPECTED_BARYON_HMF[snapshot],
            "shmr": EXPECTED_SHMR[snapshot],
            "reservoirs": expected_reservoirs(snapshot, package),
            "density": expected_densities(snapshot, package),
            "counts": expected_counts(snapshot, with_baryons=True),
        }

    def test_known_good(self):
        for package in ("sage16", "sage26"):
            for snapshot in (EARLY, LATE):
                galaxies = self.read(package, package=package, snapshot=snapshot)
                expected = self.expected(snapshot, package)
                for table, rows in self.tables(galaxies, package).items():
                    with self.subTest(package=package, snapshot=snapshot, table=table):
                        self.assert_rows(rows, expected[table])

    def test_rows_have_the_documented_columns(self):
        tables = self.tables(self.read("run"))
        for table, columns in (
            ("smf", lt.SMF_COLUMNS),
            ("baryon_hmf", lt.BARYON_HMF_COLUMNS),
            ("shmr", lt.SHMR_COLUMNS),
            ("reservoirs", lt.RESERVOIRS_COLUMNS),
            ("density", lt.DENSITY_COLUMNS),
            ("counts", lt.COUNTS_COLUMNS),
        ):
            with self.subTest(table):
                self.assertEqual({len(row) for row in tables[table]}, {len(columns)})

    def test_counts_omit_the_baryon_table_without_a_fraction(self):
        rows = lt.galaxy_counts(self.read("run"))
        self.assert_rows(rows, expected_counts(LATE, with_baryons=False))

    def test_known_bad(self):
        # Each fault must show in every table named with it. The faults in h divide by 0.73 a mass
        # that is still labelled 1e10 Msun/h, as a mass in 1e10 Msun would be.
        per_h = 1.0 / 0.73
        all_tables = ("smf", "baryon_hmf", "shmr", "reservoirs", "density", "counts")
        faults = (
            ("galaxy lost from one file", without(E), all_tables),
            (
                "central written as a satellite",
                with_field(E, "Type", 1),
                ("smf", "baryon_hmf", "shmr", "reservoirs", "counts"),
            ),
            (
                "stellar mass without its h",
                catalogue(StellarMass=per_h),
                ("smf", "shmr", "reservoirs", "density"),
            ),
            (
                "halo mass without its h",
                catalogue(Mvir=per_h, CentralMvir=per_h),
                ("baryon_hmf", "shmr", "reservoirs"),
            ),
            ("stellar mass in Msun/h", catalogue(StellarMass=1e10), ("smf", "shmr", "counts")),
            ("halo mass in Msun/h", catalogue(Mvir=1e10, CentralMvir=1e10), ("counts",)),
            ("star formation rate per h", catalogue(StarFormationRate=per_h), ("density",)),
        )
        expected = self.expected(LATE)
        for number, (fault, galaxies, tables) in enumerate(faults):
            found = self.tables(self.read(f"run{number}", galaxies))
            for table in tables:
                with self.subTest(fault=fault, table=table):
                    self.assertFalse(self.same_rows(found[table], expected[table]))

    def test_a_wrong_baryon_fraction_changes_the_baryon_table(self):
        rows = lt.baryon_mass_function(self.read("run"), 0.5)
        self.assertFalse(self.same_rows(rows, EXPECTED_BARYON_HMF[LATE]))

    def test_sage16_reservoirs_of_a_sage26_run_lack_the_circumgalactic_gas(self):
        galaxies = self.read("run", package="sage26")
        rows = lt.cosmic_densities(galaxies, "sage16")
        self.assertFalse(self.same_rows(rows, expected_densities(LATE, "sage26")))

    def test_an_empty_snapshot_gives_zeros_and_undefined_quantiles(self):
        galaxies = catalogue()
        galaxies[LATE] = [[], []]
        tables = self.tables(self.read("run", galaxies))
        self.assertEqual(set(column(lt.SMF_COLUMNS, tables["smf"], "number_density")), {0.0})
        self.assertEqual(set(column(lt.COUNTS_COLUMNS, tables["counts"], "count")), {0})
        self.assertEqual(set(column(lt.DENSITY_COLUMNS, tables["density"], "density")), {0.0})
        medians = column(lt.SHMR_COLUMNS, tables["shmr"], "stellar_mass_median")
        self.assertTrue(all(math.isnan(value) for value in medians))


class TestPlacement(TableCase):
    """Where a mass on an edge, of zero, or out of range goes, in each binning."""

    def smf(self, masses):
        """The mass function's counts and accounting of float32 stellar masses."""
        masses = np.array(masses, dtype=np.float32)
        zeros = np.zeros(masses.size)
        galaxies = in_memory(
            Type=zeros.astype(np.int32), StellarMass=masses, Mvir=zeros, CentralMvir=zeros
        )
        counts = column(lt.SMF_COLUMNS, lt.stellar_mass_function(galaxies), "count")
        return counts, self.accounting(galaxies, "smf")

    def baryons(self, masses):
        """The baryon mass function's counts and accounting of float64 masses."""
        masses = np.array(masses, dtype=np.float64)
        zeros = np.zeros(masses.size)
        galaxies = in_memory(
            Type=zeros.astype(np.int32), StellarMass=zeros, Mvir=masses, CentralMvir=masses
        )
        counts = column(lt.BARYON_HMF_COLUMNS, lt.baryon_mass_function(galaxies, 1.0), "count")
        return counts, self.accounting(galaxies, "baryon_hmf")

    def halos(self, masses):
        """The two halo-mass tables' counts and accounting, which must agree."""
        masses = np.array(masses, dtype=np.float64)
        zeros = np.zeros(masses.size, dtype=np.float32)
        fields = {name: zeros for name in PACKAGE_RESERVOIRS["sage16"]}
        galaxies = in_memory(Type=zeros.astype(np.int32), Mvir=masses, CentralMvir=masses, **fields)
        counts = column(lt.SHMR_COLUMNS, lt.stellar_to_halo_relation(galaxies), "centrals")
        accounting = self.accounting(galaxies, "shmr")
        reservoirs = lt.reservoir_sums(galaxies, "sage16")[:: len(PACKAGE_RESERVOIRS["sage16"])]
        groups = column(lt.RESERVOIRS_COLUMNS, reservoirs, "groups")
        self.assertEqual(groups, [*counts, masses.size - sum(counts)])
        self.assertEqual(self.accounting(galaxies, "reservoirs_galaxies"), accounting)
        return counts, accounting

    def accounting(self, galaxies, table):
        """One table's accounting from ``counts.csv``, in the order of :data:`ACCOUNTING`."""
        counts = {row[2]: row[3] for row in lt.galaxy_counts(galaxies, 1.0)}
        return tuple(counts[f"{table}_{part}"] for part in ACCOUNTING)

    def binnings(self):
        """(name, counting function, lowest dex, highest dex, bins per dex) of each binning."""
        return (
            ("0.1 dex", self.baryons, 7, 15, 10),
            ("0.2 dex", self.halos, 9, 16, 5),
        )

    def test_an_object_on_an_edge_belongs_to_the_bin_above_it(self):
        for name, count, first, last, per_dex in self.binnings():
            edges = [10.0 ** (k / per_dex - 10) for k in range(first * per_dex, last * per_dex + 1)]
            size = len(edges) - 1
            with self.subTest(name, where="one on each edge"):
                counts, accounting = count(edges)
                self.assertEqual(counts, [1] * size)  # the last edge is out of range
                self.assertEqual(accounting, (size + 1, size, 0, 1, 0))
            with self.subTest(name, where="one just below each edge"):
                counts, accounting = count(np.nextafter(edges, 0.0))
                self.assertEqual(counts, [1] * size)  # the first is below the range
                self.assertEqual(accounting, (size + 1, size, 1, 0, 0))

    def test_one_edge_by_hand(self):
        # 10^10 Msun/h is exactly 1: the 31st bin from 10^7 at 0.1 dex, the 6th from 10^9 at 0.2.
        for name, count, number in (("0.1 dex", self.baryons, 30), ("0.2 dex", self.halos, 5)):
            with self.subTest(name):
                counts, _ = count([1.0])
                self.assertEqual([i for i, n in enumerate(counts) if n], [number])
                counts, _ = count([np.nextafter(1.0, 0.0)])
                self.assertEqual([i for i, n in enumerate(counts) if n], [number - 1])

    def test_a_zero_mass_is_neither_binned_nor_below_range(self):
        for name, count, *_ in self.binnings():
            with self.subTest(name):
                counts, accounting = count([0.0, 1.0])
                self.assertEqual(sum(counts), 1)
                self.assertEqual(accounting, (2, 1, 0, 0, 1))

    def test_a_mass_below_the_range_is_counted_as_below(self):
        for name, count, first, *_ in self.binnings():
            with self.subTest(name):
                counts, accounting = count([0.5 * edge(first), 1e-300])
                self.assertEqual(sum(counts), 0)
                self.assertEqual(accounting, (2, 0, 2, 0, 0))

    def test_a_mass_at_or_above_the_last_edge_is_counted_as_above(self):
        for name, count, _, last, _ in self.binnings():
            with self.subTest(name):
                counts, accounting = count([edge(last), 2.0 * edge(last)])
                self.assertEqual(sum(counts), 0)
                self.assertEqual(accounting, (2, 0, 0, 2, 0))

    def test_stellar_masses_are_placed_at_their_stored_value(self):
        # In float32, 0.001 is 0.00100000004749745, above the 10^7 edge, and 0.01 is
        # 0.00999999977648258, below the 10^8 edge (the 11th). 1 and 1e5 are exact.
        counts, accounting = self.smf([0.001, 0.01, 1.0, 1e5, 2e5, 0.0005, 0.0])
        self.assertEqual([i for i, n in enumerate(counts) if n], [0, 9, 30])
        self.assertEqual(accounting, (7, 3, 1, 2, 1))


class TestAccounting(TableCase):
    """No object of a catalogue goes missing between a table and its accounting."""

    def random_galaxies(self, seed):
        """A catalogue with masses in, on, below and above every range, and zeros."""
        rng = np.random.default_rng(seed)
        size = int(rng.integers(1, 2000))

        def masses(dtype):
            values = 10.0 ** rng.uniform(-6, 8, size)
            on_edge = rng.random(size) < 0.2
            values[on_edge] = 10.0 ** (rng.integers(60, 170, on_edge.sum()) / 10 - 10)
            values[rng.random(size) < 0.1] = 0.0
            return values.astype(dtype)

        fields = {name: masses(np.float32) for name in PACKAGE_RESERVOIRS["sage26"]}
        return in_memory(
            Type=rng.integers(0, 3, size, dtype=np.int32),
            UniqueGalaxyID=rng.permutation(size * 2)[:size],
            Mvir=masses(np.float64),
            CentralMvir=masses(np.float64),
            StarFormationRate=masses(np.float32),
            **fields,
        )

    def test_every_object_considered_is_accounted_for(self):
        for seed in range(20):
            galaxies = self.random_galaxies(seed)
            kind = galaxies.fields["Type"]
            n_groups = int((kind == 0).sum())
            counts = {row[2]: row[3] for row in lt.galaxy_counts(galaxies, 0.2)}
            reservoirs = lt.reservoir_sums(galaxies, "sage26")[::7]
            groups = column(lt.RESERVOIRS_COLUMNS, reservoirs, "groups")
            self.assertEqual(sum(groups), n_groups)
            # (table, objects its selection names, objects its own rows hold)
            tables = (
                (
                    "smf",
                    kind.size,
                    sum(column(lt.SMF_COLUMNS, lt.stellar_mass_function(galaxies), "count")),
                ),
                (
                    "baryon_hmf",
                    n_groups,
                    sum(
                        column(
                            lt.BARYON_HMF_COLUMNS, lt.baryon_mass_function(galaxies, 0.2), "count"
                        )
                    ),
                ),
                (
                    "shmr",
                    n_groups,
                    sum(column(lt.SHMR_COLUMNS, lt.stellar_to_halo_relation(galaxies), "centrals")),
                ),
                # reservoirs.csv counts groups, so its galaxies are counted here from their masses.
                (
                    "reservoirs_galaxies",
                    kind.size,
                    sum(0.1 <= mass < 1e6 for mass in galaxies.fields["CentralMvir"].tolist()),
                ),
            )
            for table, considered, in_table in tables:
                with self.subTest(seed=seed, table=table):
                    self.assertEqual(counts[f"{table}_considered"], considered)
                    self.assertEqual(counts[f"{table}_binned"], in_table)
                    outside = sum(counts[f"{table}_{part}"] for part in ACCOUNTING[2:])
                    self.assertEqual(in_table + outside, considered)

    def test_reservoir_rows_sum_to_the_density_totals(self):
        for seed in range(20):
            galaxies = self.random_galaxies(seed)
            densities = {row[2]: row[4] for row in lt.cosmic_densities(galaxies, "sage26")}
            rows = lt.reservoir_sums(galaxies, "sage26")
            for name in PACKAGE_RESERVOIRS["sage26"]:
                with self.subTest(seed=seed, reservoir=name):
                    total = math.fsum(row[7] + row[8] for row in rows if row[4] == name)
                    self.assertTrue(
                        math.isclose(total, densities[name] * VOLUME, rel_tol=1e-12),
                        f"{total} and {densities[name] * VOLUME}",
                    )

    def test_join_bins_and_the_rest_sum_to_the_matched_count(self):
        for seed in range(20):
            sage16, sage26 = self.random_galaxies(seed), self.random_galaxies(seed + 100)
            (match,), bin_rows = lt.join_match(sage16, sage26)
            row = dict(zip(lt.JOIN_MATCH_COLUMNS, match, strict=True))
            ids16 = set(sage16.fields["UniqueGalaxyID"].tolist())
            ids26 = set(sage26.fields["UniqueGalaxyID"].tolist())
            binned = sum(column(lt.JOIN_MATCH_BINS_COLUMNS, bin_rows, "count"))
            with self.subTest(seed=seed):
                self.assertEqual(row["matched"], len(ids16 & ids26))
                self.assertEqual(row["unmatched_sage16"], len(ids16 - ids26))
                self.assertEqual(row["unmatched_sage26"], len(ids26 - ids16))
                self.assertEqual(row["matched_binned"], binned)
                others = ("matched_below_range", "matched_above_range", "matched_zero_sage16")
                self.assertEqual(binned + sum(row[name] for name in others), row["matched"])


class TestJoinMatch(TableCase):
    """The match of two runs on the same trees."""

    def join(self, galaxies=None, snapshot=LATE, name="partner", **options):
        """Match the catalogue with a ``sage26`` run of ``galaxies``."""
        galaxies = partner_catalogue() if galaxies is None else galaxies
        return lt.join_match(
            self.read("sage16", snapshot=snapshot),
            self.read(name, galaxies, "sage26", snapshot=snapshot, **options),
        )

    def test_known_good(self):
        for snapshot in (EARLY, LATE):
            with self.subTest(snapshot=snapshot):
                match_rows, bin_rows = self.join(snapshot=snapshot)
                self.assert_rows(match_rows, EXPECTED_JOIN[snapshot])
                self.assert_rows(bin_rows, EXPECTED_JOIN_BINS[snapshot])
                self.assertEqual(len(match_rows[0]), len(lt.JOIN_MATCH_COLUMNS))
                self.assertEqual(len(bin_rows[0]), len(lt.JOIN_MATCH_BINS_COLUMNS))

    def join_at_thresholds(self):
        """Match the two runs whose galaxies lie on each side of both thresholds."""
        return lt.join_match(
            self.read("threshold16", threshold_catalogue(0)),
            self.read("threshold26", threshold_catalogue(1), "sage26"),
        )

    def test_masses_and_ratios_on_each_side_of_the_thresholds(self):
        self.assertLess(float(LAST_BELOW), 0.01)
        self.assertGreater(float(FIRST_ABOVE), 0.01)
        match_rows, bin_rows = self.join_at_thresholds()
        self.assert_rows(match_rows, [EXPECTED_THRESHOLD_ROW])
        self.assert_rows(bin_rows, EXPECTED_THRESHOLD_BINS)

    def test_a_threshold_that_moves_changes_the_row(self):
        for name, value, expected in MOVED_THRESHOLDS:
            with self.subTest(name, value=value), mock.patch.object(lt, name, value):
                match_rows, _ = self.join_at_thresholds()
                self.assert_rows(match_rows, [expected])
                self.assertFalse(self.same_rows(match_rows, [EXPECTED_THRESHOLD_ROW]))

    def test_a_match_without_sage26_stars_disagrees_and_is_counted(self):
        # G alone changes from 0 to its sage16 mass: the denominator stays, one more agrees.
        galaxies = partner_catalogue()
        before = dict(zip(lt.JOIN_MATCH_COLUMNS, self.join(galaxies)[0][0], strict=True))
        find(galaxies, G)[0]["StellarMass"] = 2.0
        after = dict(
            zip(lt.JOIN_MATCH_COLUMNS, self.join(galaxies, name="other")[0][0], strict=True)
        )
        names = ("denominator", "denominator_zero_sage26", "agree")
        self.assertEqual([before[name] for name in names], [6, 1, 4])
        self.assertEqual([after[name] for name in names], [6, 0, 5])

    def test_known_bad(self):
        wrong_identifier = partner_catalogue()
        find(wrong_identifier, A)[0]["UniqueGalaxyID"] = X + 1
        without_h = partner_catalogue()
        for row in (row for rows in without_h[LATE] for row in rows):
            row["StellarMass"] /= 0.73
        lost = partner_catalogue()
        row, rows = find(lost, B)
        rows.remove(row)
        faults = (
            ("wrong identifier", wrong_identifier),
            ("sage26 mass without its h", without_h),
            ("galaxy lost from one file", lost),
        )
        for number, (fault, galaxies) in enumerate(faults):
            with self.subTest(fault):
                match_rows, bin_rows = self.join(galaxies, name=f"run{number}")
                self.assertFalse(self.same_rows(match_rows, EXPECTED_JOIN[LATE]))
                self.assertFalse(self.same_rows(bin_rows, EXPECTED_JOIN_BINS[LATE]))

    def test_a_duplicate_identifier_is_refused_in_either_run(self):
        sage16, sage26 = self.read("sage16"), self.read("sage26", package="sage26")
        doubled = self.read("doubled", with_field(J, "UniqueGalaxyID", A))
        for pair in ((doubled, sage26), (sage16, doubled)):
            with self.assertRaisesRegex(lt.ReductionError, f"UniqueGalaxyID {A} is not unique"):
                lt.join_match(*pair)

    def test_runs_that_differ_in_setup_are_refused(self):
        sage16 = self.read("sage16")
        other_snapshots = catalogue()
        other_snapshots[2] = other_snapshots.pop(EARLY)
        runs = (
            ("box_size", BOX.box_size * 2, {"attributes": {"BoxSize": BOX.box_size * 2}}),
            ("hubble_h", 0.6774, {"attributes": {"Hubble_h": 0.6774}}),
            ("id_multiplier", None, {"attributes": {"UniqueGalaxyIDMultiplier": 10**10}}),
            ("snapshots", None, {"galaxies": other_snapshots}),
            ("redshifts", None, {"redshifts": (5.0, 2.5, 1.0, 0.0)}),
        )
        for name, value, options in runs:
            box = BOX
            if value is not None:
                box = lt.Box(**{**vars(BOX), name: value})
            run_dir = write_run(self.tmp / name, package="sage26", **options)
            sage26 = lt.read_snapshot(run_dir, box, LATE, lt.JOIN_FIELDS)
            with self.subTest(name), self.assertRaisesRegex(lt.ReductionError, f"differ in {name}"):
                lt.join_match(sage16, sage26)

    def test_two_snapshots_of_the_runs_are_refused(self):
        with self.assertRaisesRegex(lt.ReductionError, "snapshots 3 and 1 differ"):
            lt.join_match(self.read("sage16"), self.read("sage16", snapshot=EARLY))

    def test_an_empty_denominator_gives_an_undefined_fraction(self):
        galaxies = catalogue(StellarMass=0.0)
        sage16, sage26 = self.read("run", galaxies), self.read("partner", package="sage26")
        (match,), _ = lt.join_match(sage16, sage26)
        row = dict(zip(lt.JOIN_MATCH_COLUMNS, match, strict=True))
        self.assertEqual((row["denominator"], row["agree"]), (0, 0))
        self.assertTrue(math.isnan(row["agree_fraction"]))


class TestObservedMassFunction(TableCase):
    """The conversion of the published stellar mass function."""

    # The row at log10 mass 10.05, for h0 = 0.7:
    #   mass  10^10.05 (h/0.7)^-2 Msun = 10^10.05 x 0.49 / h^2 Msun; times h / 1e10, that is
    #         10^0.05 x 0.49 / h = 1.1220184543019635 x 0.49 / h in 1e10 Msun/h:
    #         0.75313567480542751 at h = 0.73 and 0.81161653765568657 at h = 0.6774.
    #   phi   0.0058246 (h/0.7)^3 per Mpc^3, over h^3: 0.0058246 / 0.343, whatever h is. The same
    #         for sigma_phi 0.00012380, phi_min 0.0056261 and phi_max 0.0073153.
    MASS = {0.73: 0.75313567480542751, 0.6774: 0.81161653765568657}
    DENSITIES = (
        0.016981341107871720,
        0.00036093294460641400,
        0.016402623906705539,
        0.021327405247813411,
    )
    N_GAL = 2284
    ROW = 30  # the table starts at 7.05 in steps of 0.1

    def copy_of_table(self, **changes):
        """A directory with the published table, its sidecar changed by ``changes``."""
        source = REPO_ROOT / "observations"
        sidecar = yaml.safe_load((source / "baldry2008_smf.yaml").read_text(encoding="utf-8"))
        for entry in sidecar["columns"]:
            if entry["name"] in changes:
                entry["h_power"] = changes[entry["name"]]
        sidecar["table_h"] = changes.get("table_h", sidecar["table_h"])
        directory = Path(tempfile.mkdtemp(dir=self.tmp))
        shutil.copy(source / "baldry2008_smf.csv", directory)
        text = yaml.safe_dump(sidecar, sort_keys=False)
        (directory / "baldry2008_smf.yaml").write_text(text, encoding="utf-8")
        return directory

    def is_expected(self, row, hubble_h):
        """True when a row is the hand-worked one to 1e-12 relative."""
        wanted = (self.MASS[hubble_h], *self.DENSITIES)
        close = [
            math.isclose(value, want, rel_tol=1e-12)
            for value, want in zip(row[:-1], wanted, strict=True)
        ]
        return all(close) and row[-1] == self.N_GAL

    def test_known_good(self):
        for hubble_h in self.MASS:
            with self.subTest(h=hubble_h):
                rows = lt.observed_mass_function(hubble_h)
                self.assertTrue(self.is_expected(rows[self.ROW], hubble_h), rows[self.ROW])
                self.assertEqual(len(rows[0]), len(lt.OBSERVED_SMF_COLUMNS))
                self.assertEqual({type(value) for value in rows[0][:-1]}, {float})

    def test_every_published_row_is_kept(self):
        rows = lt.observed_mass_function(0.73)
        self.assertEqual(len(rows), 50)  # 7.05 to 11.95
        empty = [row for row in rows if row[-1] == 0]
        self.assertEqual([row[1] for row in empty], [0.0, 0.0])  # 11.75 and 11.85

    def test_known_bad(self):
        self.assertFalse(self.is_expected(lt.observed_mass_function(0.6774)[self.ROW], 0.73))
        # The unchanged copy must pass, so that only the fault can fail.
        rows = lt.observed_mass_function(0.73, self.copy_of_table())
        self.assertTrue(self.is_expected(rows[self.ROW], 0.73))
        for fault in ({"log10_mass": 2}, {"phi": -3}, {"phi_max": 0}, {"table_h": 1.0}):
            with self.subTest(fault, where="sidecar"), self.assertRaises(lt.ReductionError):
                lt.observed_mass_function(0.73, self.copy_of_table(**fault))
        # The same wrong h powers in the code as well, so that they reach the arithmetic.
        faults = (
            ("OBSERVED_MASS_H_POWER", -1, {"log10_mass": -1}),
            ("OBSERVED_DENSITY_H_POWER", 2, dict.fromkeys(lt.OBSERVED_DENSITIES, 2)),
            ("OBSERVED_TABLE_H", 1.0, {"table_h": 1.0}),
        )
        for constant, value, changes in faults:
            directory = self.copy_of_table(**changes)
            with self.subTest(constant), mock.patch.object(lt, constant, value):
                rows = lt.observed_mass_function(0.73, directory)
                self.assertFalse(self.is_expected(rows[self.ROW], 0.73))


class TestRepositoryFiles(TableCase):
    """The values read from the simulation packages and the shipped run files."""

    def test_whole_boxes(self):
        self.assertEqual(lt.read_box("mini-millennium"), lt.Box(0, 7, 62.5, 0.73))
        self.assertEqual(lt.read_box("millennium"), lt.Box(0, 511, 500.0, 0.73))
        self.assertEqual(lt.read_box("mini-uchuu"), lt.Box(0, 127, 400.0, 0.6774))

    def test_baryon_fraction_follows_the_shipped_run_file(self):
        for box in ("mini-millennium", "millennium", "mini-uchuu"):
            path = REPO_ROOT / "models" / "sage16" / "input" / f"sage16_{box}.yaml"
            text = path.read_text(encoding="utf-8")
            (stated,) = re.findall(r"^\s*GlobalBaryonFraction:\s*(\S+)", text, re.MULTILINE)
            with self.subTest(box):
                self.assertEqual(lt.read_baryon_fraction(box), float(stated))
        other = self.tmp / "models" / "sage16" / "input"
        other.mkdir(parents=True)
        (other / "sage16_box.yaml").write_text(
            "modules:\n  parameters:\n    GlobalBaryonFraction: 0.125\n", encoding="utf-8"
        )
        self.assertEqual(lt.read_baryon_fraction("box", self.tmp), 0.125)


class TestWriting(TableCase):
    """The written bytes."""

    def write_all(self, run_dir, partner_dir, out):
        """Reduce a pair of runs and return every table's bytes by name."""
        out.mkdir()
        sage16 = lt.read_snapshot(run_dir, BOX, LATE, [n for n in NAMES if n != "CGMgas"])
        sage26 = lt.read_snapshot(partner_dir, BOX, LATE, NAMES)
        match_rows, bin_rows = lt.join_match(sage16, sage26)
        tables = {
            "smf.csv": (lt.SMF_COLUMNS, lt.stellar_mass_function(sage16)),
            "baryon_hmf.csv": (lt.BARYON_HMF_COLUMNS, lt.baryon_mass_function(sage16, 0.25)),
            "shmr.csv": (lt.SHMR_COLUMNS, lt.stellar_to_halo_relation(sage16)),
            "reservoirs.csv": (lt.RESERVOIRS_COLUMNS, lt.reservoir_sums(sage26, "sage26")),
            "density.csv": (lt.DENSITY_COLUMNS, lt.cosmic_densities(sage26, "sage26")),
            "counts.csv": (lt.COUNTS_COLUMNS, lt.galaxy_counts(sage16, 0.25)),
            "join_match.csv": (lt.JOIN_MATCH_COLUMNS, match_rows),
            "join_match_bins.csv": (lt.JOIN_MATCH_BINS_COLUMNS, bin_rows),
            "observed_smf.csv": (lt.OBSERVED_SMF_COLUMNS, lt.observed_mass_function(0.73)),
        }
        for name, (columns, rows) in tables.items():
            lt.write_table(out / name, columns, rows)
        return {name: (out / name).read_bytes() for name in tables}

    def test_bytes_do_not_depend_on_the_call_or_on_directory_order(self):
        runs = [write_run(self.tmp / "a"), write_run(self.tmp / "b", partner_catalogue(), "sage26")]
        reversed_runs = [
            write_run(self.tmp / "c", creation_order=-1),
            write_run(self.tmp / "d", partner_catalogue(), "sage26", creation_order=-1),
        ]
        first = self.write_all(*runs, self.tmp / "out1")
        self.assertEqual(self.write_all(*runs, self.tmp / "out2"), first)
        self.assertEqual(self.write_all(*reversed_runs, self.tmp / "out3"), first)

        listdir, scandir = os.listdir, os.scandir

        class ReversedScan:
            """``os.scandir`` with its entries last first."""

            def __init__(self, path="."):
                with scandir(path) as entries:
                    self.entries = list(entries)[::-1]

            def __enter__(self):
                return iter(self.entries)

            def __exit__(self, *exc):
                return None

            def __iter__(self):
                return iter(self.entries)

        with (
            mock.patch("os.listdir", lambda path=".": listdir(path)[::-1]),
            mock.patch("os.scandir", ReversedScan),
        ):
            self.assertEqual(self.write_all(*runs, self.tmp / "out4"), first)

    def test_a_written_table_reads_back_exactly(self):
        path = self.tmp / "table.csv"
        row = (3, 0.1 + 0.2, np.float64(1e-300), np.int64(7), math.nan, 0.0, "HotGas")
        lt.write_table(path, ("a", "b", "c", "d", "e", "f", "g"), [row])
        self.assertEqual(
            path.read_bytes(), b"a,b,c,d,e,f,g\n3,0.30000000000000004,1e-300,7,nan,0.0,HotGas\n"
        )

    def test_a_row_that_does_not_fit_the_header_is_refused(self):
        with self.assertRaises(ValueError):
            lt.write_table(self.tmp / "table.csv", ("a", "b"), [(1,)])


if __name__ == "__main__":
    unittest.main()
