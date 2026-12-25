#!/usr/bin/env python3
"""
SHAM History Pipeline - Integration Test

Validates: sham_halo_history and sham_retire_orphans through real runs, under both drivers

The run starts from the shipped history-only run file of the compiled package and reads the
committed halo-history trees (simulations/mini-millennium-horizontal/_tests/data/sham_history),
whose source/generate_source.py describes three small trees and says what each is for:

  - mini-millennium (vertical driver): the L-Halo source, sham_history/source
  - mini-millennium-horizontal (horizontal driver): its conversion, sham_history/dataset

Both layouts hold the same trees, and both packages are compared with the one table below, so the
two drivers agree here if the test passes under each. Every value in the table was worked out by
hand from the trees, never taken from a Mimic run. Every test is not applicable (NA) under any
other package.

Test cases:
  - test_every_property_matches_the_table: every row of every snapshot, joined on UniqueGalaxyID
  - test_lost_branches_leave_the_output: no Type 2 row, and no row of a branch after it is lost
  - test_unmatched_rows_say_so: the masses, statuses and flag of a run without a matching module
  - test_broken_pipelines_are_refused_at_startup: the executable refuses a missing survival
    module, the wrong order and the setting off, and writes no output
"""

import functools
import shutil
import sys
import tempfile
from pathlib import Path
from typing import NamedTuple

import h5py
import numpy as np
import yaml

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "tests"))

from framework import (  # noqa: E402
    MIMIC_EXE,
    TestNotApplicable,
    TestSkipped,
    check_no_memory_leaks,
    compiled_model,
    compiled_simulation,
    run_mimic,
    run_test_suite,
    shipped_run_file,
)

FIXTURE = (
    REPO_ROOT / "simulations" / "mini-millennium-horizontal" / "_tests" / "data" / "sham_history"
)

#: The run-file input: keys that select the trees, in each package's layout.
INPUTS = {
    "mini-millennium": {
        "simulation_dir": str(FIXTURE / "source"),
        "tree_name": "trees_sham_history",
        "snapshot_list_file": str(FIXTURE / "source" / "sham_history.a_list"),
        "first_file": 0,
        "last_file": 0,
    },
    "mini-millennium-horizontal": {
        "simulation_dir": str(FIXTURE / "dataset"),
        "snapshot_list_file": str(FIXTURE / "dataset" / "sham_history.a_list"),
    },
}

NUM_SNAPSHOTS = 6

#: The table's own settings, so that a change to the shipped run file leaves it valid.
PARAMETERS = {"ShamHistoryMinParticles": 100, "ShamMajorMergerRatio": 0.25}

#: Relative tolerance on the two properties that are calculated, a sum and a virial velocity.
RTOL = 1e-6

#: Entry of ShamMpeakHistory at a snapshot where the branch was not observed.
UNOBSERVED = -1.0

#: UniqueGalaxyID of each branch: 10^9 x (tree + 1) + the index in its tree of its earliest halo.
BRANCH_IDS = {
    "H": 1_000_000_005,
    "A": 1_000_000_008,
    "B": 1_000_000_012,
    "C": 1_000_000_015,
    "K": 2_000_000_003,
    "L": 2_000_000_006,
    "G": 3_000_000_005,
    "R": 3_000_000_011,
    "P": 3_000_000_013,
    "T": 3_000_000_017,
}


class Row(NamedTuple):
    """One branch at one snapshot: its Type and what sham_halo_history has measured by then."""

    snap: int
    type: int
    vpeak: float  # [km/s]
    mpeak: float  # [1e10 Msun/h]
    npeak: int
    snap_resolved: int
    merger_mass: float  # [1e10 Msun/h]
    unmeasured: int
    vmax_at_mpeak: float  # [km/s]
    vvir_at_mpeak: float  # [km/s]
    was_satellite: int


#: Every row of the run. A central's mass is its catalogue mass, unless that is negative; then, as
#: for a satellite, it is Len x 0.0860657. The virial velocity of a mass M is that of 200 times the
#: critical density, V^3 = 10 G H(z) M, with G = 43.0070779 and H(z) = 100.0000664
#: sqrt(0.25 / a^3 + 0.75) in units of 1e10 Msun/h, Mpc/h and km/s. ShamMpeakHistory follows from
#: the mpeak column: at each snapshot up to the row's own, the branch's mpeak there, and -1 where
#: the branch has no row.
EXPECTED = {
    # The central of the merger tree. A (60 of 120 at A's peak) is counted at snapshot 3, B (8.2 of
    # 120) at 4 is minor, and C (50 of 160 at C's peak) at 5, two snapshots after C was last seen.
    "H": [
        Row(0, 0, 300.0, 100.0, 1162, 0, 0.0, 0, 300.0, 165.160354, 0),
        Row(1, 0, 310.0, 120.0, 1394, 0, 0.0, 0, 310.0, 174.856620, 0),
        Row(2, 0, 320.0, 140.0, 1627, 0, 0.0, 0, 320.0, 183.454428, 0),
        Row(3, 0, 330.0, 160.0, 1859, 0, 60.0, 0, 330.0, 191.216323, 0),
        Row(4, 0, 340.0, 180.0, 2091, 0, 60.0, 0, 340.0, 198.319932, 0),
        Row(5, 0, 350.0, 200.0, 2324, 0, 110.0, 0, 350.0, 204.891247, 0),
    ],
    # Peaks at snapshot 1, is stripped as a satellite at 2 and merges into H.
    "A": [
        Row(0, 0, 180.0, 40.0, 465, 0, 0.0, 0, 180.0, 121.691190, 0),
        Row(1, 0, 200.0, 60.0, 697, 0, 0.0, 0, 200.0, 138.783791, 0),
        Row(2, 1, 200.0, 60.0, 697, 0, 0.0, 0, 200.0, 138.783791, 1),
    ],
    # A satellite from its first snapshot, never resolved; Vmax peaks after the mass does.
    "B": [
        Row(0, 1, 95.0, 7.745913, 90, -1, 0.0, 0, 95.0, 70.403894, 1),
        Row(1, 1, 97.0, 8.1762415, 95, -1, 0.0, 0, 97.0, 71.417761, 1),
        Row(2, 1, 97.0, 8.1762415, 95, -1, 0.0, 0, 97.0, 71.417761, 1),
        Row(3, 1, 99.0, 8.1762415, 95, -1, 0.0, 0, 97.0, 71.417761, 1),
    ],
    # A central to its end, whose Descendant is two snapshots on.
    "C": [
        Row(1, 0, 150.0, 30.0, 349, 1, 0.0, 0, 150.0, 110.152768, 0),
        Row(2, 0, 170.0, 44.0, 511, 1, 0.0, 0, 170.0, 124.729662, 0),
        Row(3, 0, 175.0, 50.0, 581, 1, 0.0, 0, 175.0, 129.760239, 0),
    ],
    # Begins at snapshot 2, after L peaked, so L's merger at 3 cannot be measured. Its catalogue mass
    # at 4 is negative, so its mass there is 1046 x 0.0860657.
    "K": [
        Row(2, 0, 250.0, 80.0, 930, 2, 0.0, 0, 250.0, 152.235352, 0),
        Row(3, 0, 255.0, 85.0, 988, 2, 0.0, 1, 255.0, 154.866664, 0),
        Row(4, 0, 260.0, 90.0247222, 1046, 2, 0.0, 1, 260.0, 157.421046, 0),
        Row(5, 0, 265.0, 95.0, 1104, 2, 0.0, 1, 265.0, 159.865448, 0),
    ],
    "L": [
        Row(0, 0, 140.0, 25.0, 290, 0, 0.0, 0, 140.0, 104.044503, 0),
        Row(1, 0, 150.0, 30.0, 349, 0, 0.0, 0, 150.0, 110.152768, 0),
        Row(2, 1, 150.0, 30.0, 349, 0, 0.0, 0, 150.0, 110.152768, 1),
    ],
    # The host of R, P and T. P merges into R, not into G, so G gains nothing.
    "G": [
        Row(0, 0, 400.0, 300.0, 3486, 0, 0.0, 0, 400.0, 238.202450, 0),
        Row(1, 0, 405.0, 310.0, 3602, 0, 0.0, 0, 405.0, 239.925032, 0),
        Row(2, 0, 410.0, 320.0, 3718, 0, 0.0, 0, 410.0, 241.658558, 0),
        Row(3, 0, 415.0, 330.0, 3834, 0, 0.0, 0, 415.0, 243.401331, 0),
        Row(4, 0, 420.0, 340.0, 3950, 0, 0.0, 0, 420.0, 245.151846, 0),
        Row(5, 0, 425.0, 350.0, 4067, 0, 0.0, 0, 425.0, 246.908527, 0),
    ],
    # A satellite at 1 and 2, where P (15 of 40) merges into it; a central again from 3, above its
    # old peak at 4 and equal to the new one at 5.
    "R": [
        Row(0, 0, 190.0, 40.0, 465, 0, 0.0, 0, 190.0, 121.691190, 0),
        Row(1, 1, 200.0, 40.0, 465, 0, 0.0, 0, 190.0, 121.691190, 1),
        Row(2, 1, 200.0, 40.0, 465, 0, 15.0, 0, 190.0, 121.691190, 1),
        Row(3, 0, 200.0, 40.0, 465, 0, 15.0, 0, 190.0, 121.691190, 1),
        Row(4, 0, 200.0, 42.0, 488, 0, 15.0, 0, 185.0, 122.093336, 1),
        Row(5, 0, 200.0, 42.0, 490, 0, 15.0, 0, 185.0, 122.093336, 1),
    ],
    "P": [
        Row(0, 0, 120.0, 15.0, 174, 0, 0.0, 0, 120.0, 87.754533, 0),
        Row(1, 1, 120.0, 15.0, 174, 0, 0.0, 0, 120.0, 87.754533, 1),
    ],
    # A satellite from its first snapshot, resolved at its second and missing at snapshot 3.
    "T": [
        Row(1, 1, 90.0, 6.885256, 80, -1, 0.0, 0, 90.0, 67.441677, 1),
        Row(2, 1, 100.0, 10.327884, 120, 2, 0.0, 0, 100.0, 76.940671, 1),
        Row(4, 1, 100.0, 10.327884, 120, 2, 0.0, 0, 100.0, 76.940671, 1),
        Row(5, 1, 100.0, 11.188541, 130, 2, 0.0, 0, 99.0, 78.361828, 1),
    ],
}

#: Output field of each Row column that is compared exactly, a float after rounding to float32.
EXACT_FIELDS = {
    "type": "Type",
    "vpeak": "ShamVpeak",
    "mpeak": "ShamMpeak",
    "npeak": "ShamNpeak",
    "snap_resolved": "ShamSnapResolved",
    "unmeasured": "ShamUnmeasuredMergers",
    "vmax_at_mpeak": "ShamVmaxAtMpeak",
    "was_satellite": "ShamWasSatellite",
}

#: Output field of each Row column that is calculated, compared to RTOL (a zero exactly).
CALCULATED_FIELDS = {"merger_mass": "ShamMajorMergerMass", "vvir_at_mpeak": "ShamVvirAtMpeak"}

TEMP_DIR = None


def _run(name, pre_timestep=None, seed_all_subhalos=True):
    """Run the shipped run file on the trees; return (returncode, log, output directory).

    ``pre_timestep`` replaces that phase's modules, listed by name.
    """
    if compiled_model() != "sham":
        raise TestSkipped(f"selected model is {compiled_model()!r}, not sham")
    simulation = compiled_simulation()
    if simulation not in INPUTS:
        raise TestNotApplicable(
            f"selected package is {simulation}; the trees are for {' and '.join(INPUTS)}"
        )
    if not MIMIC_EXE.exists():
        raise TestSkipped("Mimic not built")

    config = yaml.safe_load(shipped_run_file().read_text())
    output_dir = TEMP_DIR / name
    output_dir.mkdir()
    config["model"]["seed_all_subhalos"] = seed_all_subhalos
    config["input"] = INPUTS[simulation]
    config["output"]["output_directory"] = str(output_dir)
    config["output"]["snapshot_list"] = list(range(NUM_SNAPSHOTS))
    config["modules"]["parameters"] = PARAMETERS
    if pre_timestep is not None:
        config["modules"]["pre_timestep"] = [{m: "process_full_halo"} for m in pre_timestep]
    run_file = TEMP_DIR / f"{name}.yaml"
    run_file.write_text(yaml.safe_dump(config, sort_keys=False))

    returncode, stdout, stderr = run_mimic(run_file)
    return returncode, stdout + stderr, output_dir


@functools.lru_cache(maxsize=None)
def _history_run():
    """The _run() of the shipped pipeline, made once whether or not it completes."""
    return _run("history")


@functools.lru_cache(maxsize=None)
def _history_rows():
    """{(snapshot, UniqueGalaxyID): output record} of the run with the shipped pipeline."""
    returncode, log, output_dir = _history_run()
    assert returncode == 0, f"the run failed (rc={returncode}):\n{log}"
    assert check_no_memory_leaks(log), "the run leaked memory"
    rows = {}
    for path in sorted(output_dir.glob("sham_*.hdf5")):
        with h5py.File(path, "r") as handle:
            for group in (key for key in handle if key.startswith("Snap")):
                for record in handle[group]["Galaxies"][()]:
                    key = (int(group[4:]), int(record["UniqueGalaxyID"]))
                    assert key not in rows, f"(snapshot, UniqueGalaxyID) {key} was written twice"
                    rows[key] = record
    assert rows, "the run wrote no galaxy"
    return rows


def _expected_history(branch, snap, length):
    """ShamMpeakHistory of a branch's row at ``snap``, from the table's mpeak column."""
    history = np.full(length, UNOBSERVED, dtype=np.float32)
    for row in EXPECTED[branch]:
        if row.snap <= snap:
            history[row.snap] = row.mpeak
    return history


def test_every_property_matches_the_table():
    """
    Test every output row against the hand-worked table.

    Expected: exactly the table's rows, joined on UniqueGalaxyID at each snapshot; integers, flags
              and float maxima equal, the merger sum and the virial velocity within RTOL.
    Validates: every property of sham_halo_history on trees with a major and a minor merger, one
               that cannot be measured, one onto a satellite, skipped snapshots, a satellite that
               becomes a central again and a branch that starts as a satellite.
    """
    found = _history_rows()
    expected = {
        (row.snap, BRANCH_IDS[branch]): (branch, row)
        for branch, rows in EXPECTED.items()
        for row in rows
    }
    missing, extra = sorted(set(expected) - set(found)), sorted(set(found) - set(expected))
    assert (
        not missing and not extra
    ), f"(snapshot, UniqueGalaxyID): missing {missing}, unexpected {extra}"

    for key, (branch, row) in expected.items():
        record = found[key]
        where = f"branch {branch}, snapshot {row.snap}"
        for column, field in EXACT_FIELDS.items():
            want = record[field].dtype.type(getattr(row, column))
            assert record[field] == want, f"{where}: {field} is {record[field]}, expected {want}"
        for column, field in CALCULATED_FIELDS.items():
            want = getattr(row, column)
            assert (
                abs(record[field] - want) <= RTOL * want
            ), f"{where}: {field} is {record[field]!r}, expected {want}"
        history = record["ShamMpeakHistory"]
        want = _expected_history(branch, row.snap, len(history))
        assert np.array_equal(
            history, want
        ), f"{where}: ShamMpeakHistory starts {history[:NUM_SNAPSHOTS]}, expected {want[:NUM_SNAPSHOTS]}"


def test_lost_branches_leave_the_output():
    """
    Test that sham_retire_orphans keeps no lost subhalo.

    Expected: no Type 2 row at any snapshot, and no row of A, B, C, L or P after the last snapshot
              at which its halo was in the catalogue.
    Validates: the Type 2 row the core leaves for each of the five is neither written nor inherited.
    """
    rows = _history_rows()
    types = sorted({int(record["Type"]) for record in rows.values()})
    assert types == [0, 1], f"Types written: {types}"
    for branch, last in (("A", 2), ("B", 3), ("C", 3), ("L", 2), ("P", 1)):
        snapshots = [snap for snap, unique_id in rows if unique_id == BRANCH_IDS[branch]]
        assert max(snapshots) == last, f"branch {branch} has rows at snapshots {snapshots}"


def test_unmatched_rows_say_so():
    """
    Test the matched properties of a run that lists no matching module.

    Expected: StellarMass and BlackHoleMass 0, their statuses -3 (not matched) and ShamGhost 1 on
              every row.
    Validates: the defaults reach the output, for new rows and for inherited ones.
    """
    expected = {
        "StellarMass": 0.0,
        "StellarMassStatus": -3,
        "ShamGhost": 1,
        "BlackHoleMass": 0.0,
        "BlackHoleMassStatus": -3,
    }
    for (snap, unique_id), record in _history_rows().items():
        found = {name: record[name] for name in expected}
        assert found == expected, f"snapshot {snap}, ID {unique_id}: {found}"


def test_broken_pipelines_are_refused_at_startup():
    """
    Test the startup refusals through the executable.

    Expected: a non-zero exit, a message naming the rule or the setting and the module, and no
              output file.
    Validates: the modules' init() runs the shared order check on the pipeline of a run file. Every
               violation is tested in test_unit_sham_pipeline_order.c.
    """
    history, retire = "sham_halo_history", "sham_retire_orphans"
    cases = {
        "no_survival_module": (
            [history],
            True,
            f"SHAM pipeline order: {history} needs exactly one survival module after it",
        ),
        "survival_module_first": (
            [retire, history],
            True,
            f"SHAM pipeline order: survival module {retire} must come after {history}",
        ),
        "setting_off": (
            [history, retire],
            False,
            f"{history} needs model.seed_all_subhalos: true",
        ),
    }
    for name, (pre_timestep, seed_all_subhalos, message) in cases.items():
        returncode, log, output_dir = _run(name, pre_timestep, seed_all_subhalos)
        assert returncode != 0, f"{name}: the run started"
        assert message in log, f"{name}: the log does not hold {message!r}:\n{log}"
        written = list(output_dir.glob("*.hdf5"))
        assert not written, f"{name}: the refused run wrote {written}"


def main():
    """Run every test in one temporary directory, with a subdirectory per run."""
    global TEMP_DIR
    TEMP_DIR = Path(tempfile.mkdtemp(prefix="mimic_sham_history_"))
    try:
        return run_test_suite(
            [
                test_every_property_matches_the_table,
                test_lost_branches_leave_the_output,
                test_unmatched_rows_say_so,
                test_broken_pipelines_are_refused_at_startup,
            ],
            "SHAM History Pipeline (test_integration_sham_history_pipeline.py)",
        )
    finally:
        shutil.rmtree(TEMP_DIR, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
