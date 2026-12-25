#!/usr/bin/env python3
"""
sham_match_black_hole_mass - Integration Test

Validates: the module, alone and beside sham_match_stellar_mass, through the executable, on the
committed micro-Uchuu horizontal fixture (three small forests over six snapshots, at most six halos
in a snapshot)

Every expected rank, status and mass is calculated from the halo properties in the run's own output
and from the definitions of the matching as the package's headers state them, never by the package's
code. The hashes, rank properties, mass functions and deconvolution come from the calculation in
sham_match_stellar_mass's integration test; the coupled order (sham_ranking.h) is written here. The
tables are made up.

Test cases:
  - test_every_row_follows_the_definitions: rank, status and mass of every row of every run of RUNS
  - test_log_lines: every line of both modules in the same runs, the pairs line included
  - test_each_module_leaves_the_other_alone: neither, either and both, column by column
  - test_one_property_gives_one_order: two quantities ranked on one property agree, ties included
  - test_persistent_scatter: what a branch keeps between two snapshots, and what it does not
  - test_wrong_order_is_refused: the executable refuses the black hole module listed first

Every case is not applicable (NA) under another simulation than the fixture's.
"""

import functools
import math
import shutil
import sys
import tempfile
from pathlib import Path

import h5py
import numpy as np
import yaml
from scipy.special import ndtri

REPO_ROOT = Path(__file__).resolve().parents[5]
sys.path.insert(0, str(REPO_ROOT / "tests"))
sys.path.insert(0, str(REPO_ROOT / "models/sham/modules/sham_match_stellar_mass/_tests"))

import test_integration_sham_match_stellar_mass as reference  # noqa: E402
from framework import (  # noqa: E402
    MIMIC_EXE,
    TestNotApplicable,
    TestSkipped,
    check_no_memory_leaks,
    compiled_model,
    compiled_simulation,
    run_mimic,
    run_test_suite,
)

STARS = "sham_match_stellar_mass"
BLACK_HOLES = "sham_match_black_hole_mass"
ALL_SNAPSHOTS = list(range(len(reference.REDSHIFTS)))

#: Steep and changing with redshift, with more objects than the fixture has halos.
reference.TABLES["black_holes"] = (
    0.7,
    -2.0,
    3.0,
    (5.0, 6.5, 8.0, 9.0, 10.0),
    {0.0: (-1.8, -2.2, -2.8, -4.3, -7.6), 0.2: (-2.0, -2.4, -3.3, -5.1, -8.4)},
)

TEMP_DIR = None

# ---------------------------------------------------------------------------
# The runs
# ---------------------------------------------------------------------------

HISTORY = {"ShamHistoryMinParticles": 20, "ShamMajorMergerRatio": 0.25}
SHARED = {"ShamSeed": 42, "ShamPersistentScatter": 0, "ShamMinVpeak": 80}


def _quantity(prefix, rank_property, scatter, target, others):
    """The parameters of one module; ``target`` is None for a Schechter target or (table, z)."""
    parameters = {f"{prefix}Property": rank_property, f"{prefix}Scatter": scatter}
    if target is None:
        schechter = "ShamTarget" if prefix == "ShamStellarMass" else "ShamBlackHoleTarget"
        for name, value in reference.SCHECHTER.items():
            parameters[name.replace("ShamTarget", schechter)] = value
    else:
        parameters[f"{prefix}TargetTable"], parameters[f"{prefix}TargetRedshift"] = target
    parameters.update({f"{prefix}{name}": value for name, value in others.items()})
    return parameters


def stars(rank_property, scatter, target, **others):
    """The stellar module's own parameters."""
    return _quantity("ShamStellarMass", rank_property, scatter, target, others)


def black_holes(rank_property, rho_s, scatter, target, **others):
    """The black hole module's own parameters."""
    return _quantity("ShamBlackHoleMass", rank_property, scatter, target, {"RhoS": rho_s, **others})


EVOLVING = ("evolving", "snapshot")
BLACK_HOLE_TABLE = ("black_holes", "snapshot")
SPARSE = ("sparse", 0.15)  # some three objects in the fixture's volume

#: The runs, as (parameters of the two modules, changes to SHARED and HISTORY). The orders of the
#: halos in ShamVpeak and ShamMpeak are nearly each other's reverse at snapshots 4 and 5, so a rank
#: taken from the other quantity's property shows.
RUNS = {
    "kept": (black_holes("vpeak", 1, 0, BLACK_HOLE_TABLE), {}),
    "reversed": (black_holes("vpeak", -1, 0, None), {}),
    "coupled": (black_holes("mpeak", 0.6, 0, None), {"ShamSeed": 7}),
    "reversed_scatter": (
        black_holes("mvir", -1, 0.3, BLACK_HOLE_TABLE) | stars("mpeak", 0.2, EVOLVING),
        {"ShamPersistentScatter": 1},
    ),
    "both": (black_holes("mpeak", 0.6, 0.3, BLACK_HOLE_TABLE) | stars("vpeak", 0.2, None), {}),
    # The stellar target runs out first, then the black hole target.
    "few_stars": (black_holes("vpeak", 0.6, 0.1, BLACK_HOLE_TABLE) | stars("mpeak", 0, SPARSE), {}),
    "few_black_holes": (
        black_holes("vmax", 0.6, 0, SPARSE) | stars("vpeak", 0, EVOLVING),
        {"ShamMinVpeak": 193.5},
    ),
    # 1000 particles leave the smallest halo unresolved; only two snapshots are output.
    "unresolved": (
        black_holes("mass_at_epoch", 1, 0.2, BLACK_HOLE_TABLE, Epoch=0.05)
        | stars("vpeak", 0, ("evolving", 0.1)),
        {"ShamHistoryMinParticles": 1000},
    ),
}

#: Output snapshots, where they are not all six: an epoch may not come after one.
OUTPUT_SNAPSHOTS = {"unresolved": [3, 5]}


def _execute(name, parameters, snapshots=ALL_SNAPSHOTS, modules=None):
    """Run a pipeline on the fixture; return (returncode, log, output directory).

    The matching modules are those whose parameters are given, or ``modules`` in that order.
    """
    if compiled_model() != "sham":
        raise TestSkipped(f"selected model is {compiled_model()!r}, not sham")
    if compiled_simulation() != reference.PACKAGE_SIMULATION:
        raise TestNotApplicable(
            f"selected package is {compiled_simulation()}; the fixture is "
            f"{reference.PACKAGE_SIMULATION}'s"
        )
    if not MIMIC_EXE.exists():
        raise TestSkipped("Mimic not built")

    if modules is None:
        prefixes = {STARS: "ShamStellarMass", BLACK_HOLES: "ShamBlackHoleMass"}
        modules = [m for m, prefix in prefixes.items() if f"{prefix}Property" in parameters]
    parameters = dict(parameters)
    for key in ("ShamStellarMassTargetTable", "ShamBlackHoleMassTargetTable"):
        if key in parameters:
            parameters[key] = reference._write_table(parameters[key])

    config = yaml.safe_load(reference.RUN_FILE.read_text())
    output_dir = TEMP_DIR / name
    output_dir.mkdir()
    config["model"]["seed_all_subhalos"] = True
    config["output"]["output_directory"] = str(output_dir)
    config["output"]["snapshot_list"] = snapshots
    config["modules"] = {
        "pre_timestep": [
            {"sham_halo_history": "process_full_halo"},
            {"sham_retire_orphans": "process_full_halo"},
        ],
        "parameters": parameters,
    }
    if modules:
        config["modules"]["post_snapshot"] = [{m: "process_snapshot"} for m in modules]
    run_file = TEMP_DIR / f"{name}.yaml"
    run_file.write_text(yaml.safe_dump(config, sort_keys=False))
    returncode, stdout, stderr = run_mimic(run_file)
    return returncode, stdout + stderr, output_dir


def _read(name, execution, snapshots=ALL_SNAPSHOTS):
    """Check that a run completed; return ({snapshot: Galaxies rows}, log lines of the modules)."""
    returncode, log, output_dir = execution
    assert returncode == 0, f"{name}: the run failed (rc={returncode}):\n{log}"
    assert check_no_memory_leaks(log), f"{name}: the run leaked memory"
    rows = {}
    for path in sorted(output_dir.glob("sham_*.hdf5")):
        with h5py.File(path, "r") as handle:
            for group in (key for key in handle if key.startswith("Snap")):
                rows[int(group[4:])] = handle[group]["Galaxies"][()]
    assert sorted(rows) == snapshots, f"{name}: {sorted(rows)}"
    prefixes = ("SHAM setup ", "SHAM floor ", "SHAM audit ")
    return rows, [line for line in log.splitlines() if line.startswith(prefixes)]


def _run(name, parameters, snapshots=ALL_SNAPSHOTS):
    """Run to completion; return what _read() does."""
    return _read(name, _execute(name, parameters, snapshots), snapshots)


def _parameters(name):
    """Every module parameter of a run of RUNS."""
    own, changes = RUNS[name]
    return {**HISTORY, **SHARED, **own, **changes}


@functools.lru_cache(maxsize=None)
def _shared_execution(name):
    """The _execute() of one run of RUNS, made once whether or not it completes."""
    return _execute(name, _parameters(name), OUTPUT_SNAPSHOTS.get(name, ALL_SNAPSHOTS))


@functools.lru_cache(maxsize=None)
def _shared_run(name):
    """What _read() gives for one run of RUNS, used by every test that reads it."""
    return _read(name, _shared_execution(name), OUTPUT_SNAPSHOTS.get(name, ALL_SNAPSHOTS))


# ---------------------------------------------------------------------------
# The expected matching
# ---------------------------------------------------------------------------


def as_stellar(parameters):
    """The black hole module's parameters under the names of the stellar module's.

    The reference calculation reads the stellar names, and the definitions of a rank property, a
    target and a log line are the same for both quantities.
    """
    renamed = {
        name: value
        for name, value in parameters.items()
        if not name.startswith(("ShamStellarMass", "ShamTarget"))
    }
    return {
        name.replace("ShamBlackHoleMass", "ShamStellarMass").replace(
            "ShamBlackHoleTarget", "ShamTarget"
        ): value
        for name, value in renamed.items()
    }


def _signed(value):
    return value - (1 << 64) if value >> 63 else value


def coupled_order(order, ids, rho_s, seed, snapshot):
    """Reorder rows, given from rank 0 up: kept at rho_s = 1, reversed at -1, and otherwise by a
    Gaussian copula whose population rank correlation is rho_s."""
    if rho_s == 1:
        return list(order)
    if rho_s == -1:
        return list(order)[::-1]
    r = 2.0 * math.sin(math.pi * rho_s / 6.0)
    q = {}
    for k, i in enumerate(order):
        noise = reference.gaussian(seed, "black_hole_mass.coupling", snapshot, ids[i])
        u = 1.0 - (k + 0.5) / len(order)
        q[i] = r * float(ndtri(u)) + math.sqrt(1.0 - r * r) * noise
    tie = reference.mix(reference.mix(seed) ^ reference.hash_name("coupling_tie"))
    return sorted(order, key=lambda i: (-q[i], _signed(reference.mix(tie ^ ids[i]))))


def expected_black_holes(rows, snapshot, parameters):
    """Rank before and after the coupling, status, and log10 M before and after scatter, by row."""
    names = as_stellar(parameters)
    seed, sigma = names["ShamSeed"], names["ShamStellarMassScatter"]
    redshift = names.get("ShamStellarMassTargetRedshift")
    if redshift == "snapshot":
        redshift = float(reference.REDSHIFTS[snapshot])
    function = reference.target_function(names.get("ShamStellarMassTargetTable"), redshift, sigma)

    ids = [int(i) for i in rows["UniqueGalaxyID"]]
    catalogue = [i for i, v in enumerate(rows["ShamVpeak"]) if v >= names["ShamMinVpeak"]]
    values = {i: reference.rank_value(rows[i], snapshot, names) for i in catalogue}
    bits = reference.tie_parameter(names)

    def key(i):
        value = 0.0 if values[i] is None else -float(np.float32(values[i]))
        tie = reference.tie_hash(seed, names["ShamStellarMassProperty"], bits, ids[i])
        return values[i] is None, value, tie

    order = sorted(catalogue, key=key)
    final = coupled_order(order, ids, names["ShamStellarMassRhoS"], seed, snapshot)

    expected = [{"rank": None, "final": None, "status": 0} for _ in ids]
    stream_snapshot = reference.PERSISTENT if names["ShamPersistentScatter"] else snapshot
    for rank, i in enumerate(final):
        intrinsic = function.inverse((rank + 0.5) / reference.VOLUME)
        row = expected[i]
        row.update(rank=order.index(i), final=rank)
        row["status"] = -1 if values[i] is None else (-2 if intrinsic is None else 1)
        if row["status"] == 1:
            deviate = reference.gaussian(seed, "black_hole_mass.scatter", stream_snapshot, ids[i])
            row.update(intrinsic=intrinsic, log_mass=intrinsic + sigma * deviate)
    return expected


def log_mass(value):
    """log10 M [Msun] of an output mass [1e10 Msun/h]."""
    return math.log10(float(value) * 1.0e10 / reference.HUBBLE)


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def test_every_row_follows_the_definitions():
    """
    Test the status and the mass of every row of every run of RUNS, for both quantities.

    Expected: the status equal, and log10 M within MASS_TOLERANCE, of what this file calculates for
              the row's final rank; without scatter the mass shows the rank.
    Validates: the order kept, reversed and coupled at 0.6, with and without scatter, on the black
               holes' own rank property where the stellar one differs; all four statuses.
    """
    seen, moved = set(), set()
    for name in RUNS:
        parameters = _parameters(name)
        for snapshot, rows in _shared_run(name)[0].items():
            expected = expected_black_holes(rows, snapshot, parameters)
            for row, want in zip(rows, expected, strict=True):
                where = f"{name}, snapshot {snapshot}, ID {row['UniqueGalaxyID']}"
                found = row["BlackHoleMassStatus"]
                assert found == want["status"], f"{where}: status {found}, expected {want}"
                seen.add((parameters["ShamBlackHoleMassRhoS"], int(found)))
                if want["final"] != want["rank"]:
                    moved.add(name)
                if found != 1:
                    assert row["BlackHoleMass"] == 0.0, f"{where}: mass {row['BlackHoleMass']}"
                    continue
                mass = log_mass(row["BlackHoleMass"])
                assert (
                    abs(mass - want["log_mass"]) <= reference.MASS_TOLERANCE
                ), f"{where}: log10 M {mass:.8f}, expected {want}"
            if "ShamStellarMassProperty" in parameters:
                statuses, masses, _ = reference.expected_matching(rows, snapshot, parameters)
                for row, status, mass in zip(rows, statuses, masses, strict=True):
                    where = f"{name}, snapshot {snapshot}, ID {row['UniqueGalaxyID']}, stars"
                    assert row["StellarMassStatus"] == status, where
                    if status != 1:
                        assert row["StellarMass"] == 0.0, f"{where}: mass {row['StellarMass']}"
                        continue
                    assert (
                        abs(log_mass(row["StellarMass"]) - mass) <= reference.MASS_TOLERANCE
                    ), where
    assert {(rho_s, 1) for rho_s in (1, -1, 0.6)} <= seen, f"not every coupling: {seen}"
    assert {(1, -1), (0.6, -2), (0.6, 0)} <= seen, f"not every status: {seen}"
    unmoved = {name for name in RUNS if _parameters(name)["ShamBlackHoleMassRhoS"] == 1}
    # The two runs at -1 move whatever the draws. The four at 0.6 draw their noise from two seeds
    # (7, and 42 in three runs, which therefore are not independent). Independent noise leaves an
    # order of 6 rows as it is with probability 0.022, of 5 with 0.071, of 4 with 0.196 and of 3
    # with 0.441, so a run stays unmoved at both of its snapshots of more than one row with
    # probability 0.0043 (6 and 4 rows) or 0.031 (5 and 3, few_black_holes). Summing over the four,
    # which holds however they share draws, the check passes with probability at least 0.955.
    assert moved == set(RUNS) - unmoved, f"the coupling changed the order only in {moved}"


def test_log_lines():
    """
    Test every log line of both modules in every run of RUNS.

    Expected: a setup line for each module; at each output snapshot, for each module in turn, a
              floor and an audit line; then, only in a run of both, the pairs line, whose number is
              that of the rows with BlackHoleMassStatus 1 and StellarMassStatus not 1.
    Validates: the lines of both modules describe the output that was written, and the pairs count
               is right where the two targets reach different densities, whichever runs out first.
    """
    pairs, beyond = {}, {}
    for name in RUNS:
        parameters = _parameters(name)
        rows, lines = _shared_run(name)
        with_stars = "ShamStellarMassProperty" in parameters
        kinds = [(line.split(" quantity=")[0].split(" snapshot=")[0]) for line in lines]
        quantities = 2 if with_stars else 1
        per_snapshot = ["SHAM floor", "SHAM audit"] * quantities + ["SHAM audit pairs"] * with_stars
        assert kinds == ["SHAM setup"] * quantities + per_snapshot * len(rows), f"{name}: {kinds}"

        names = as_stellar(parameters)
        if with_stars:
            reference.assert_setup_line(f"{name}, stars", lines[0], parameters)
        reference.assert_setup_line(name, lines[quantities - 1], names, "black_hole_mass")

        for i, (snapshot, galaxies) in enumerate(sorted(rows.items())):
            where = f"{name}, snapshot {snapshot}"
            block = lines[quantities + i * len(per_snapshot) :][: len(per_snapshot)]
            if with_stars:
                reference.assert_snapshot_lines(
                    f"{where}, stars", *block[:2], galaxies, snapshot, parameters
                )
            expected = reference.assert_snapshot_lines(
                where,
                *block[2 * quantities - 2 : 2 * quantities],
                galaxies,
                snapshot,
                names,
                "black_hole_mass",
            )
            beyond.setdefault(name, []).append(expected["beyond"])
            if with_stars:
                holes = [w["status"] for w in expected_black_holes(galaxies, snapshot, parameters)]
                stellar = reference.expected_matching(galaxies, snapshot, parameters)[0]
                count = sum(h == 1 and s != 1 for h, s in zip(holes, stellar, strict=True))
                assert block[-1] == (
                    f"SHAM audit pairs snapshot={snapshot} black_holes_without_stellar_mass={count}"
                ), f"{where}: {block[-1]!r}, expected {count}"
                pairs.setdefault(name, []).append(count)
    # No draw decides this one: at snapshot 4 of few_stars the black hole target reaches all 6 rows
    # and the stellar target, without scatter, 3, so 3 rows have a black hole and no stars whatever
    # the noise: it passes with probability 1.
    assert max(pairs["few_stars"]) >= 2, f"few_stars: {pairs}"
    assert max(beyond["few_black_holes"]) >= 1, f"few_black_holes: {beyond}"
    assert set(pairs["both"]) == {0}, f"both targets reach every row of this run: {pairs}"


def test_each_module_leaves_the_other_alone():
    """
    Test the four pipelines: history alone, with either matching module and with both.

    Expected: every column of the first three equal, bit for bit, to that of the run with both,
              except the columns of a module that did not run: mass 0, status -3, ShamGhost 1.
    Validates: a matching module is optional, and changes no result of another.
    """
    parameters = _parameters("both")
    both = _shared_run("both")[0]
    prefixes = {
        "stars": ("ShamStellarMass", "ShamTarget"),
        "black_holes": ("ShamBlackHoleMass", "ShamBlackHoleTarget"),
    }
    columns = {
        "stars": {"StellarMass": 0, "StellarMassStatus": -3, "ShamGhost": 1},
        "black_holes": {"BlackHoleMass": 0, "BlackHoleMassStatus": -3},
    }
    for listed in ((), ("stars",), ("black_holes",)):
        absent = [quantity for quantity in prefixes if quantity not in listed]
        without = tuple(prefix for quantity in absent for prefix in prefixes[quantity])
        kept = {
            key: value
            for key, value in parameters.items()
            if not key.startswith(without) and (listed or key not in SHARED)
        }
        defaults = {field: v for quantity in absent for field, v in columns[quantity].items()}
        name = "only_" + ("_".join(listed) or "history")
        rows, lines = _run(name, kept)
        assert not any("audit pairs" in line for line in lines), f"{name}: {lines}"
        for snapshot, galaxies in rows.items():
            assert galaxies.dtype == both[snapshot].dtype, name
            for field in galaxies.dtype.names:
                where = f"{name}, snapshot {snapshot}, {field}"
                if field in defaults:
                    assert (galaxies[field] == defaults[field]).all(), f"{where}: {galaxies[field]}"
                    if len(galaxies):
                        assert (both[snapshot][field] != defaults[field]).any(), f"{where}: both"
                else:
                    assert galaxies[field].tobytes() == both[snapshot][field].tobytes(), where


def test_one_property_gives_one_order():
    """
    Test two quantities that rank on one property, with a correlation of 1 and no scatter.

    Expected: the rows assigned both masses are in the same order in each, and no two of them have
              equal masses, so that rows with equal values were put in one order by both.
    Validates: the order of equal values depends on the property with its parameter, and not on the
               module.
    """
    cases = {
        "vpeak": ({}, {}),
        "valpha": ({"Alpha": 0.5}, {}),
        "mass_at_epoch": ({"Epoch": 0.02}, {"snapshots": [4, 5]}),
        # no halo but one has had a major merger, so nearly every rank is a tie
        "major_merger_mass": ({}, {}),
    }
    ties = 0
    for rank_property, (own, options) in cases.items():
        parameters = {
            **HISTORY,
            **SHARED,
            **stars(rank_property, 0, EVOLVING, **own),
            **black_holes(rank_property, 1, 0, None, **own),
        }
        rows, _ = _run(f"same_{rank_property}", parameters, **options)
        compared = 0
        for snapshot, galaxies in rows.items():
            where = f"{rank_property}, snapshot {snapshot}"
            assigned = galaxies[
                (galaxies["StellarMassStatus"] == 1) & (galaxies["BlackHoleMassStatus"] == 1)
            ]
            by_stars = np.argsort(assigned["StellarMass"])
            by_black_holes = np.argsort(assigned["BlackHoleMass"])
            assert np.array_equal(by_stars, by_black_holes), f"{where}: {assigned}"
            for field in ("StellarMass", "BlackHoleMass"):
                assert len(set(assigned[field])) == len(assigned), f"{where}: equal {field}"
            compared = max(compared, len(assigned))
            if rank_property == "major_merger_mass":
                ties += len(assigned) - len(set(assigned["ShamMajorMergerMass"]))
        assert compared >= 5, f"{rank_property}: at most {compared} rows were compared"
    assert ties > 0, "no two rows had an equal rank property"


def _residuals(rows, snapshot, parameters):
    """{ID: log10 M less that of the row's rank} for each quantity of one snapshot."""
    expected = expected_black_holes(rows, snapshot, parameters)
    holes = {
        int(row["UniqueGalaxyID"]): log_mass(row["BlackHoleMass"]) - want["intrinsic"]
        for row, want in zip(rows, expected, strict=True)
    }
    # the reference gives the stellar mass after scatter; less its deviate, it is that of the rank
    sigma = parameters["ShamStellarMassScatter"]
    stream = reference.PERSISTENT if parameters["ShamPersistentScatter"] else snapshot
    stellar = {}
    for row, mass in zip(
        rows, reference.expected_matching(rows, snapshot, parameters)[1], strict=True
    ):
        galaxy_id = int(row["UniqueGalaxyID"])
        deviate = reference.gaussian(
            parameters["ShamSeed"], "stellar_mass.scatter", stream, galaxy_id
        )
        stellar[galaxy_id] = log_mass(row["StellarMass"]) - (mass - sigma * deviate)
    return {"stars": stellar, "black_holes": holes}


def test_persistent_scatter():
    """
    Test what a branch keeps from snapshot 4 to snapshot 5, with the switch on and off.

    Expected: on, the residual of each quantity, its log10 M less that of its rank, is the same at
              both to 2e-5 dex, and at snapshot 4 the two quantities' residuals, scaled to one
              width, differ by more than 1e-3 dex; off, each changes by more than 1e-3 dex. The
              coupled order is that of the same run without the switch at every snapshot, and the
              branches change order in it between the two: at a correlation of 0 the order is that
              of the noise alone, so noise that persisted would keep it.
    Validates: the persistence of both scatter streams and never of the coupling's noise.
    """
    residuals = {}
    for persistent in (1, 0):
        parameters = {
            **HISTORY,
            **SHARED,
            **stars("vpeak", 0.2, EVOLVING),
            **black_holes("vpeak", 0.6, 0.3, BLACK_HOLE_TABLE),
            "ShamPersistentScatter": persistent,
        }
        rows, _ = _run(f"persistent_{persistent}", parameters)
        early, late = (_residuals(rows[s], s, parameters) for s in (4, 5))
        for quantity in ("stars", "black_holes"):
            branches = sorted(set(early[quantity]) & set(late[quantity]))
            assert len(branches) == 4, f"{quantity}: {branches}"
            for branch in branches:
                change = abs(late[quantity][branch] - early[quantity][branch])
                where = f"switch {persistent}, {quantity}, ID {branch}: changed by {change:.3g} dex"
                # Drawn anew, a residual of width sigma changes by more than 1e-3 dex with
                # probability erfc(1e-3 / (2 sigma)): all eight, four at 0.2 and four at 0.3 dex,
                # with probability 0.981.
                assert change <= 2.0e-5 if persistent else change > 1.0e-3, where
        residuals[persistent] = early
    # Independent residuals of width 0.2 dex differ by more than 1e-3 dex with probability
    # erfc(1e-3 / 0.4): on all six branches with probability 0.983.
    for branch, deviate in residuals[1]["stars"].items():
        other = residuals[1]["black_holes"][branch] * 0.2 / 0.3
        assert abs(deviate - other) > 1.0e-3, f"ID {branch}: one deviate for both quantities"

    noise = {}
    for persistent in (1, 0):
        parameters = {
            **HISTORY,
            **SHARED,
            **black_holes("vpeak", 0, 0, BLACK_HOLE_TABLE),
            "ShamPersistentScatter": persistent,
        }
        noise[persistent] = _run(f"noise_{persistent}", parameters)[0]
    for snapshot, rows in noise[1].items():
        assert rows["BlackHoleMass"].tobytes() == noise[0][snapshot]["BlackHoleMass"].tobytes()
    orders = []
    branches = set(noise[1][4]["UniqueGalaxyID"]) & set(noise[1][5]["UniqueGalaxyID"])
    for snapshot in (4, 5):
        rows = np.sort(noise[1][snapshot], order="BlackHoleMass")
        orders.append([int(i) for i in rows["UniqueGalaxyID"] if i in branches])
    # Two independent orders of four branches differ with probability 23/24.
    assert len(branches) == 4 and orders[0] != orders[1], f"the noise persisted: {orders}"


def test_wrong_order_is_refused():
    """
    Test a run file that lists the black hole module before the stellar module.

    Expected: a non-zero exit, a message that names the rule and both modules, and no output file.
    Validates: the order rule reaches the exit status. Every other refusal is tested in
               test_unit_sham_match_black_hole_mass.c.
    """
    returncode, log, output_dir = _execute(
        "wrong_order", _parameters("both"), modules=[BLACK_HOLES, STARS]
    )
    message = f"SHAM pipeline order: matching module {BLACK_HOLES} must come after {STARS}"
    assert returncode != 0, "the run started"
    assert message in log, f"the log does not hold {message!r}:\n{log}"
    assert not list(output_dir.glob("*.hdf5")), "the refused run wrote output"


def main():
    """Run every test in one temporary directory, with a subdirectory per run."""
    global TEMP_DIR
    TEMP_DIR = Path(tempfile.mkdtemp(prefix="mimic_sham_match_"))
    reference.TEMP_DIR = TEMP_DIR
    try:
        return run_test_suite(
            [
                test_every_row_follows_the_definitions,
                test_log_lines,
                test_each_module_leaves_the_other_alone,
                test_one_property_gives_one_order,
                test_persistent_scatter,
                test_wrong_order_is_refused,
            ],
            "sham_match_black_hole_mass (test_integration_sham_match_black_hole_mass.py)",
        )
    finally:
        shutil.rmtree(TEMP_DIR, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
