#!/usr/bin/env python3
"""
Galaxy Seeding Integration Tests

Validates: model.seed_all_subhalos through real runs with no physics modules, under both drivers

With the setting on, every input halo that no progenitor galaxy reaches gets a new galaxy, so at
every snapshot the output holds exactly one Type 0 row per FoF central of the trees and one
Type 1 row per other halo. With it off, a halo that first appears as a satellite gets none, and
its branch stays empty until a descendant is a central.

The trees are committed ones, chosen by the compiled simulation package, and any model runs:

  - mini-millennium (vertical driver): tests/data/input/trees_063.0, all 64 snapshots
  - mini-millennium-horizontal (horizontal driver): the package's forest_blocks fixture, all
    seven snapshots (snapshot 3 is empty)

Every test is not applicable (NA) under any other package. The expected counts are read from the
tree files by this test's own readers, never from a Mimic run.

Test cases:
  - test_seeded_run_has_one_galaxy_per_halo: the counts above, at every snapshot, setting on
  - test_unseeded_run_misses_satellite_branches: with the setting off, every FoF central still
    has its Type 0 row and some other halos have no Type 1 row
  - test_run_properties_record_the_setting: RunProperties/SeedAllSubhalos is the integer 1 in
    the master and every per-file output when on, and in none of them when off or absent
  - test_false_is_the_same_as_absent: the two runs write identical galaxy tables and the same
    RunProperties attributes

Each of the three configurations (setting on, false and absent) is run once and shared.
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

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "tests"))

from framework import (  # noqa: E402
    MIMIC_EXE,
    TEST_DATA_DIR,
    TestNotApplicable,
    TestSkipped,
    check_no_memory_leaks,
    compiled_simulation,
    core_input_file,
    create_test_param_file,
    run_mimic,
    run_test_suite,
)

ATTRIBUTE = "SeedAllSubhalos"

#: The three configurations: name -> the value of model.seed_all_subhalos, None for no key.
CONFIGURATIONS = {"on": True, "false": False, "absent": None}

LHALO_TREES = TEST_DATA_DIR / "input" / "trees_063.0"
FOREST_BLOCKS = (
    REPO_ROOT / "simulations" / "mini-millennium-horizontal" / "_tests" / "data" / "forest_blocks"
)

#: The L-Halo binary halo record of trees_063.0 (104 bytes, packed).
LHALO_RECORD = np.dtype(
    [
        ("Descendant", "<i4"),
        ("FirstProgenitor", "<i4"),
        ("NextProgenitor", "<i4"),
        ("FirstHaloInFOFgroup", "<i4"),
        ("NextHaloInFOFgroup", "<i4"),
        ("Len", "<i4"),
        ("Masses", "<f4", 3),
        ("Pos", "<f4", 3),
        ("Vel", "<f4", 3),
        ("VelDisp", "<f4"),
        ("Vmax", "<f4"),
        ("Spin", "<f4", 3),
        ("MostBoundID", "<i8"),
        ("SnapNum", "<i4"),
        ("FileNr", "<i4"),
        ("SubhaloIndex", "<i4"),
        ("SubHalfMass", "<f4"),
    ]
)


class Trees(NamedTuple):
    """The committed trees one package runs on."""

    nsnapshots: int
    read_counts: object  # callable returning {snapshot: (FoF centrals, other halos)}
    input_overrides: dict  # run-file input: keys that select them


def _count_lhalo_halos():
    """FoF centrals and other halos of trees_063.0 at each snapshot that has any."""
    data = LHALO_TREES.read_bytes()
    ntrees, nhalos = np.frombuffer(data, "<i4", 2)
    tree_sizes = np.frombuffer(data, "<i4", ntrees, offset=8)
    halos = np.frombuffer(data, LHALO_RECORD, offset=8 + 4 * int(ntrees))
    assert len(halos) == nhalos == tree_sizes.sum(), "trees_063.0 is not laid out as expected"

    # FirstHaloInFOFgroup counts from the start of the halo's own tree
    index_in_tree = np.concatenate([np.arange(size) for size in tree_sizes])
    is_central = halos["FirstHaloInFOFgroup"] == index_in_tree
    return {
        int(snap): (
            int(np.sum(is_central & (halos["SnapNum"] == snap))),
            int(np.sum(~is_central & (halos["SnapNum"] == snap))),
        )
        for snap in np.unique(halos["SnapNum"])
    }


def _count_forest_blocks_halos():
    """FoF centrals and other halos of the forest_blocks fixture at each snapshot."""
    counts = {}
    for path in sorted(FOREST_BLOCKS.glob("snapshot_*.h5")):
        with h5py.File(path, "r") as handle:
            first_in_fof = handle["halos/FirstHaloInFOFgroup"][()]
        centrals = int(np.sum(first_in_fof == np.arange(len(first_in_fof))))
        counts[int(path.stem.split("_")[1])] = (centrals, len(first_in_fof) - centrals)
    return counts


TREES = {
    "mini-millennium": Trees(64, _count_lhalo_halos, {}),
    "mini-millennium-horizontal": Trees(
        7,
        _count_forest_blocks_halos,
        {
            "simulation_dir": str(FOREST_BLOCKS),
            "snapshot_list_file": str(FOREST_BLOCKS / "forest_blocks.a_list"),
        },
    ),
}

TEMP_DIR = None


def _trees():
    """The compiled package's trees; NA for a package this test has none for."""
    simulation = compiled_simulation()
    if simulation not in TREES:
        raise TestNotApplicable(
            f"selected package is {simulation}; the trees are for {' and '.join(TREES)}"
        )
    if not MIMIC_EXE.exists():
        raise TestSkipped("Mimic not built")
    return TREES[simulation]


def _expected_counts():
    """{snapshot: (FoF centrals, other halos)} of the trees, for every output snapshot."""
    trees = _trees()
    counts = trees.read_counts()
    assert set(counts) <= set(range(trees.nsnapshots)), f"unexpected snapshots in {counts}"
    return {snap: counts.get(snap, (0, 0)) for snap in range(trees.nsnapshots)}


@functools.lru_cache(maxsize=None)
def _run(name):
    """Run configuration `name` once, writing every snapshot; return its output directory."""
    trees = _trees()
    param_file, output_dir, _ = create_test_param_file(
        f"seeding_{name}",
        ref_param_file=core_input_file("test_hdf5.yaml"),
        temp_dir=TEMP_DIR,
        output_format="hdf5",
        snapshot_list=range(trees.nsnapshots),
    )
    config = yaml.safe_load(param_file.read_text())
    if CONFIGURATIONS[name] is not None:
        config["model"]["seed_all_subhalos"] = CONFIGURATIONS[name]
    config["input"] = {**(config.get("input") or {}), **trees.input_overrides}
    param_file.write_text(yaml.safe_dump(config, sort_keys=False))

    returncode, stdout, stderr = run_mimic(param_file)
    assert returncode == 0, f"run '{name}' failed (rc={returncode}):\n{stdout}\n{stderr}"
    assert check_no_memory_leaks(stdout, stderr), f"run '{name}' leaked memory"
    return output_dir


def _output_files(name):
    """The run's master file and its per-file outputs."""
    output_dir = _run(name)
    master = output_dir / "model.hdf5"
    per_file = sorted(output_dir.glob("model_*.hdf5"))
    assert master.is_file() and per_file, f"run '{name}' wrote {sorted(output_dir.iterdir())}"
    return master, per_file


def _galaxies(name):
    """{snapshot: galaxy table} of a run, joined over its per-file outputs."""
    tables = {}
    for path in _output_files(name)[1]:
        with h5py.File(path, "r") as handle:
            for group in (key for key in handle if key.startswith("Snap")):
                tables.setdefault(int(group[4:]), []).append(handle[group]["Galaxies"][()])
    return {snap: np.concatenate(parts) for snap, parts in tables.items()}


def _type_counts(name):
    """{snapshot: (Type 0 rows, Type 1 rows)} of a run."""
    return {
        snap: (int(np.sum(rows["Type"] == 0)), int(np.sum(rows["Type"] == 1)))
        for snap, rows in _galaxies(name).items()
    }


def test_seeded_run_has_one_galaxy_per_halo():
    """
    Test that a seeded run gives every input halo a galaxy at every snapshot.

    Expected: at each output snapshot, as many Type 0 rows as the trees have FoF centrals and as
              many Type 1 rows as they have other halos.
    Validates: creation on satellites, and the later Type changes of the galaxies created there,
               under the compiled package's driver.
    """
    expected = _expected_counts()
    assert sum(others for _, others in expected.values()) > 0, "the trees hold no satellite"
    found = _type_counts("on")
    assert found == expected, "(Type 0, Type 1) rows differ from (centrals, others): " + ", ".join(
        f"snapshot {snap}: {found.get(snap)} for {expected[snap]}"
        for snap in expected
        if found.get(snap) != expected[snap]
    )


def test_unseeded_run_misses_satellite_branches():
    """
    Test that the counts above are the setting's doing.

    Expected: with the setting off, every FoF central has its Type 0 row at every snapshot, no
              snapshot has more Type 1 rows than other halos, and at least one has fewer.
    Validates: the trees hold satellites with no progenitor galaxy, so the seeded counts could
               not be met without creating galaxies on them.
    """
    expected = _expected_counts()
    found = _type_counts("absent")
    assert set(found) == set(expected), f"snapshots written: {sorted(found)}"
    for snap, (centrals, others) in expected.items():
        assert found[snap][0] == centrals, f"snapshot {snap}: {found[snap][0]} for {centrals}"
        assert found[snap][1] <= others, f"snapshot {snap}: {found[snap][1]} for {others}"
    missing = sum(expected[snap][1] - found[snap][1] for snap in expected)
    assert missing > 0, "every satellite has a galaxy with the setting off"


def test_run_properties_record_the_setting():
    """
    Test that HDF5 output records the setting when it is on, and only then.

    Expected: RunProperties/SeedAllSubhalos is the integer 1 in the master file and in every
              per-file output of the seeded run, and is absent from every file of the others.
    Validates: each output file is readable alone, and a run without the setting is unchanged.
    """
    for name in CONFIGURATIONS:
        master, per_file = _output_files(name)
        for path in [master, *per_file]:
            with h5py.File(path, "r") as handle:
                attributes = handle["RunProperties"].attrs
                if name != "on":
                    assert ATTRIBUTE not in attributes, f"run '{name}': {path.name} records it"
                    continue
                assert ATTRIBUTE in attributes, f"{path.name} does not record the setting"
                value = np.asarray(attributes[ATTRIBUTE])
            assert np.issubdtype(value.dtype, np.integer), f"{path.name}: type {value.dtype}"
            assert value.size == 1 and value.item() == 1, f"{path.name}: value {value}"


def test_false_is_the_same_as_absent():
    """
    Test that `seed_all_subhalos: false` is the default.

    Expected: the run with false and the run without the key write the same galaxy tables, byte
              for byte and in the same order, and the same RunProperties attribute names.
    Validates: the setting off changes no output.
    """
    false, absent = _galaxies("false"), _galaxies("absent")
    assert set(false) == set(absent), f"snapshots differ: {sorted(false)}, {sorted(absent)}"
    for snap, rows in absent.items():
        assert false[snap].dtype == rows.dtype, f"snapshot {snap}: the record differs"
        assert false[snap].tobytes() == rows.tobytes(), f"snapshot {snap}: the rows differ"
    assert sum(len(rows) for rows in absent.values()) > 0, "the runs wrote no galaxy"

    names = {}
    for name in ("false", "absent"):
        with h5py.File(_output_files(name)[0], "r") as handle:
            names[name] = set(handle["RunProperties"].attrs)
    assert names["false"] == names["absent"], f"attributes differ: {names}"


def main():
    """Run the tests, keeping every run's output under one temporary directory."""
    global TEMP_DIR
    TEMP_DIR = tempfile.mkdtemp(prefix="mimic_seeding_")
    try:
        return run_test_suite(
            [
                test_seeded_run_has_one_galaxy_per_halo,
                test_unseeded_run_misses_satellite_branches,
                test_run_properties_record_the_setting,
                test_false_is_the_same_as_absent,
            ],
            "Galaxy Seeding (test_galaxy_seeding.py)",
        )
    finally:
        shutil.rmtree(TEMP_DIR, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
