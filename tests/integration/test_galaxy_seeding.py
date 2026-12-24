#!/usr/bin/env python3
"""
Galaxy Seeding Integration Tests

Validates: model.seed_all_subhalos through real runs with no physics modules, under both drivers

With the setting on, every input halo that no progenitor galaxy reaches gets a new galaxy, so at
every snapshot the output holds exactly one Type 0 row per FoF central of the trees and one
Type 1 row per other halo. With it off, a satellite that no progenitor galaxy reaches gets none,
and its branch stays empty until a descendant is a central or inherits a galaxy from another
progenitor.

The trees are committed ones, chosen by the compiled simulation package, and any model runs:

  - mini-millennium (vertical driver): tests/data/input/trees_063.0, all 64 snapshots, and the
    L-Halo source of the worked trees, tests/data/seeding/source
  - mini-millennium-horizontal (horizontal driver): the package's forest_blocks fixture, all
    seven snapshots (snapshot 3 is empty), and the converted worked trees,
    tests/data/seeding/dataset

Every test is not applicable (NA) under any other package. No expected value comes from a Mimic
run: the counts are read from the tree files by this test's own readers, and the worked trees'
rows are literals worked out by hand from the trees that tests/data/seeding/source/
generate_source.py describes (its docstring says what each tree is for), or, for the large FoF
group, derived from that description. The two layouts hold the same trees, so one table serves
both drivers.

Test cases on the first set of trees:
  - test_seeded_run_has_one_galaxy_per_halo: the counts above, at every snapshot, setting on
  - test_unseeded_run_misses_satellite_branches: with the setting off, every FoF central still
    has its Type 0 row and some other halos have no Type 1 row
  - test_run_properties_record_the_setting: RunProperties/SeedAllSubhalos is the integer 1 in
    the master and every per-file output when on, and in none of them when off or absent
  - test_false_is_the_same_as_absent: the two runs write identical galaxy tables and the same
    RunProperties attributes

Test cases on the worked trees:
  - test_worked_trees_give_the_expected_rows: every output row, setting on and absent
  - test_every_halo_holds_its_branch_galaxy: with the setting on, each halo holds one Type 0 or 1
    galaxy, whose ID is the creation ID of the earliest halo on its FirstProgenitor chain
  - test_empty_first_progenitor_changes_the_main_branch: the descendant whose FirstProgenitor is
    empty without the setting carries a different galaxy with it
  - test_seeding_grows_the_workspace: the large group's new galaxies outgrow the FoF workspace

Each configuration (setting on, false and absent) is run once per set of trees and shared.
"""

import functools
import math
import re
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
    load_module_from_path,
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

SEEDING_DIR = TEST_DATA_DIR / "seeding"

#: The worked trees' description: TREES, one list of halos per tree, and their identities.
WORKED = load_module_from_path(
    SEEDING_DIR / "source" / "generate_source.py", "seeding_fixture_source"
)

#: The run-file input: keys that select the worked trees, in each package's layout.
WORKED_INPUTS = {
    "mini-millennium": {
        "simulation_dir": str(SEEDING_DIR / "source"),
        "tree_name": "trees_seeding",
        "snapshot_list_file": str(SEEDING_DIR / "source" / "seeding.a_list"),
    },
    "mini-millennium-horizontal": {
        "simulation_dir": str(SEEDING_DIR / "dataset"),
        "snapshot_list_file": str(SEEDING_DIR / "dataset" / "seeding.a_list"),
    },
}


class Row(NamedTuple):
    """One expected galaxy of the worked trees at one snapshot."""

    snap: int
    type: int
    unique_id: int  # 10^9 x (tree + 1) + the index in its tree of the halo it was created on
    len: int
    infall_mvir: float  # [1e10 Msun/h]
    infall_vvir: float  # [km/s]
    infall_vmax: float  # [km/s]


CENTRAL = (0.0, 0.0, 0.0)  # the infall values written for every Type 0 row
UNSET = (-1.0, -1.0, -1.0)  # those of a galaxy created on a satellite and never yet a central

# An infall records the galaxy's stored state before it: the Mvir and Vmax of its last halo as a
# central, and the Vvir of the last halo whose mass rose above the stored one. For the 200c mass
# M, V^3 = 10 G H(z) M, with G = 43.0070779 and H(z) = 100.0000664 sqrt(0.25 / a^3 + 0.75) in
# units of 1e10 Msun/h, Mpc/h and km/s.
S_INFALL = (50.0, 137.890830, 140.0)  # M and Vmax at snapshot 3, V of M = 60 at a = 0.960243
Y_INFALL = (45.0, 125.282133, 145.0)  # all of snapshot 2, V of M = 45 at a = 0.960243

#: The FoF centrals H of the four small trees, whose galaxies the setting does not change.
HOST_ROWS = [
    # satellite_born_without_progenitor: created on H1
    Row(1, 0, 1_000_000_003, 9900, *CENTRAL),
    Row(2, 0, 1_000_000_003, 10500, *CENTRAL),
    Row(3, 0, 1_000_000_003, 11100, *CENTRAL),
    Row(4, 0, 1_000_000_003, 11700, *CENTRAL),
    # satellite_becomes_central: created on H0
    Row(0, 0, 2_000_000_004, 7200, *CENTRAL),
    Row(1, 0, 2_000_000_004, 7400, *CENTRAL),
    Row(2, 0, 2_000_000_004, 7700, *CENTRAL),
    Row(3, 0, 2_000_000_004, 7900, *CENTRAL),
    Row(4, 0, 2_000_000_004, 8200, *CENTRAL),
    # branch_skips_a_snapshot: created on H1
    Row(1, 0, 3_000_000_003, 5300, *CENTRAL),
    Row(2, 0, 3_000_000_003, 5500, *CENTRAL),
    Row(3, 0, 3_000_000_003, 5700, *CENTRAL),
    Row(4, 0, 3_000_000_003, 5900, *CENTRAL),
    # empty_first_progenitor: created on H2
    Row(2, 0, 4_000_000_002, 4300, *CENTRAL),
    Row(3, 0, 4_000_000_002, 4500, *CENTRAL),
    Row(4, 0, 4_000_000_002, 4700, *CENTRAL),
]

#: The other galaxies of the small trees, by the setting.
BRANCH_ROWS = {
    "on": [
        # satellite_born_without_progenitor: created on S2, an orphan once S merges into H
        Row(2, 1, 1_000_000_005, 330, *UNSET),
        Row(3, 1, 1_000_000_005, 310, *UNSET),
        Row(4, 2, 1_000_000_005, 0, *UNSET),
        # satellite_becomes_central: created on S0
        Row(0, 1, 2_000_000_009, 400, *UNSET),
        Row(1, 1, 2_000_000_009, 500, *UNSET),
        Row(2, 0, 2_000_000_009, 700, *CENTRAL),
        Row(3, 0, 2_000_000_009, 580, *CENTRAL),
        Row(4, 1, 2_000_000_009, 450, *S_INFALL),
        # branch_skips_a_snapshot: created on S1, no halo and so no row at snapshot 2
        Row(1, 1, 3_000_000_006, 280, *UNSET),
        Row(3, 1, 3_000_000_006, 260, *UNSET),
        Row(4, 1, 3_000_000_006, 240, *UNSET),
        # empty_first_progenitor: X2's galaxy carries on in D, Y2's is an orphan there
        Row(2, 1, 4_000_000_005, 290, *UNSET),
        Row(3, 0, 4_000_000_005, 820, *CENTRAL),
        Row(4, 0, 4_000_000_005, 930, *CENTRAL),
        Row(2, 0, 4_000_000_006, 520, *CENTRAL),
        Row(3, 2, 4_000_000_006, 0, *Y_INFALL),
        Row(4, 2, 4_000_000_006, 0, *Y_INFALL),
    ],
    "absent": [
        # satellite_born_without_progenitor and branch_skips_a_snapshot: S never has a galaxy
        # satellite_becomes_central: created on S2, the first of the branch that is a central
        Row(2, 0, 2_000_000_007, 700, *CENTRAL),
        Row(3, 0, 2_000_000_007, 580, *CENTRAL),
        Row(4, 1, 2_000_000_007, 450, *S_INFALL),
        # empty_first_progenitor: X2 is empty, so Y2's galaxy carries on in D
        Row(2, 0, 4_000_000_006, 520, *CENTRAL),
        Row(3, 0, 4_000_000_006, 820, *CENTRAL),
        Row(4, 0, 4_000_000_006, 930, *CENTRAL),
    ],
}

#: Relative tolerance on a recorded infallVvir, whose literals above carry six decimals.
INFALL_RTOL = 1e-6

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
def _run(name, *, worked):
    """Run configuration `name` once, on the worked trees or the package's others, writing every
    snapshot; return its output directory and its log. `worked` is a required keyword, so that a
    configuration has one cache key however it is reached."""
    trees = _trees()
    nsnapshots, input_overrides = trees.nsnapshots, trees.input_overrides
    if worked:
        nsnapshots = len(WORKED.SCALE_FACTORS)
        input_overrides = WORKED_INPUTS[compiled_simulation()]
    param_file, output_dir, _ = create_test_param_file(
        f"seeding_{name}_worked" if worked else f"seeding_{name}",
        ref_param_file=core_input_file("test_hdf5.yaml"),
        temp_dir=TEMP_DIR,
        output_format="hdf5",
        snapshot_list=range(nsnapshots),
    )
    config = yaml.safe_load(param_file.read_text())
    if CONFIGURATIONS[name] is not None:
        config["model"]["seed_all_subhalos"] = CONFIGURATIONS[name]
    config["input"] = {**(config.get("input") or {}), **input_overrides}
    param_file.write_text(yaml.safe_dump(config, sort_keys=False))

    returncode, stdout, stderr = run_mimic(param_file)
    assert returncode == 0, f"run '{name}' failed (rc={returncode}):\n{stdout}\n{stderr}"
    assert check_no_memory_leaks(stdout, stderr), f"run '{name}' leaked memory"
    return output_dir, stdout + stderr


def _output_files(name, *, worked=False):
    """The run's master file and its per-file outputs."""
    output_dir, _ = _run(name, worked=worked)
    master = output_dir / "model.hdf5"
    per_file = sorted(output_dir.glob("model_*.hdf5"))
    assert master.is_file() and per_file, f"run '{name}' wrote {sorted(output_dir.iterdir())}"
    return master, per_file


def _galaxies(name, *, worked=False):
    """{snapshot: galaxy table} of a run, joined over its per-file outputs."""
    tables = {}
    for path in _output_files(name, worked=worked)[1]:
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


def _worked_id(tree, index):
    """The UniqueGalaxyID of a galaxy created on halo `index` of worked tree `tree`."""
    return 1_000_000_000 * (tree + 1) + index


def _large_group_rows(seeded):
    """The expected rows of the large_group tree, derived from its description.

    Its central's galaxy is created at snapshot 3 and carries on at 4. With the setting on, each
    satellite of snapshot 3 also gets a galaxy, which is an orphan of the central at 4 if the
    satellite descends to it and ends with a satellite that has no descendant.
    """
    tree = list(WORKED.TREES).index("large_group")
    halos = WORKED.TREES["large_group"]
    index = {halo.name: i for i, halo in enumerate(halos)}
    first, last = halos[index["C3"]], halos[index["C4"]]
    central_id = _worked_id(tree, index["C3"])
    rows = [Row(3, 0, central_id, first.len, *CENTRAL), Row(4, 0, central_id, last.len, *CENTRAL)]
    if seeded:
        for halo in halos:
            if halo.central != halo.name:
                unique_id = _worked_id(tree, index[halo.name])
                rows.append(Row(3, 1, unique_id, halo.len, *UNSET))
                if halo.descendant == "C4":
                    rows.append(Row(4, 2, unique_id, 0, *UNSET))
    return rows


def _found_rows(name):
    """The rows a run on the worked trees wrote, as Row tuples."""
    rows = []
    for snap, table in _galaxies(name, worked=True).items():
        assert np.all(table["SnapNum"] == snap), f"snapshot {snap}: SnapNum differs"
        columns = ("Type", "UniqueGalaxyID", "Len", "infallMvir", "infallVvir", "infallVmax")
        rows += [
            Row(snap, *values) for values in zip(*(table[c].tolist() for c in columns), strict=True)
        ]
    return rows


def _infall_matches(found, expected):
    """Whether a row's infall values are the expected ones: exactly, as they are sentinels or
    copies of a halo's values, except a recorded infallVvir, which is calculated."""
    if found[4:] == expected[4:]:
        return True
    return (
        expected.infall_vvir > 0.0
        and (found.infall_mvir, found.infall_vmax) == (expected.infall_mvir, expected.infall_vmax)
        and math.isclose(found.infall_vvir, expected.infall_vvir, rel_tol=INFALL_RTOL)
    )


def _chain_start(halos, halo):
    """The earliest halo on a halo's FirstProgenitor chain: itself when it has no progenitor."""
    first = next((other for other in halos if other.descendant == halo.name), None)
    return halo if first is None else _chain_start(halos, first)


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


def test_worked_trees_give_the_expected_rows():
    """
    Test every output row of the worked trees against the hand-worked tables.

    Expected: with the setting on and absent, exactly the tables' rows: snapshot, Type,
              UniqueGalaxyID, Len and the infall values equal, except that a recorded
              infallVvir, which is calculated, is held to INFALL_RTOL.
    Validates: where a galaxy is created and where none is, its later Type changes, the infall
               values it starts with and those it records, and the same rows from both drivers.
    """
    for name in ("on", "absent"):
        expected = HOST_ROWS + BRANCH_ROWS[name] + _large_group_rows(seeded=name == "on")
        by_key = {(row.snap, row.unique_id): row for row in expected}
        assert len(by_key) == len(expected), f"'{name}': the expected table repeats a galaxy"
        found = _found_rows(name)
        keys = [(row.snap, row.unique_id) for row in found]
        assert len(set(keys)) == len(keys), f"run '{name}' wrote a galaxy twice at one snapshot"
        missing, extra = sorted(set(by_key) - set(keys)), sorted(set(keys) - set(by_key))
        assert not missing and not extra, (
            f"run '{name}', (snapshot, UniqueGalaxyID): {len(missing)} missing {missing[:5]}, "
            f"{len(extra)} unexpected {extra[:5]}"
        )
        for row in found:
            want = by_key[(row.snap, row.unique_id)]
            assert row[:4] == want[:4], f"run '{name}': {row}, expected {want}"
            assert _infall_matches(row, want), f"run '{name}': {row}, expected {want}"


def test_every_halo_holds_its_branch_galaxy():
    """
    Test the setting's contract halo by halo, from the trees' description alone.

    Expected: at each snapshot, one Type 0 or 1 row per halo of the worked trees and no other,
              paired by MostBoundID, which the fixture makes unique; Type 0 on FoF centrals and 1
              elsewhere; UniqueGalaxyID that of a galaxy created on the earliest halo of the
              FirstProgenitor chain.
    Validates: that with every halo occupied the main branch is the FirstProgenitor chain.
    """
    expected = {}
    for tree, halos in enumerate(WORKED.TREES.values()):
        for index, halo in enumerate(halos):
            expected[(halo.snap, WORKED.most_bound_id(tree, index))] = (
                0 if halo.central == halo.name else 1,
                _worked_id(tree, halos.index(_chain_start(halos, halo))),
            )
    found = {}
    for snap, table in _galaxies("on", worked=True).items():
        for row in table[np.isin(table["Type"], (0, 1))]:
            key = (snap, int(row["MostBoundID"]))
            assert key not in found, f"two Type 0 or 1 rows for halo {key}"
            found[key] = (int(row["Type"]), int(row["UniqueGalaxyID"]))
    assert set(found) == set(expected), (
        f"(snapshot, MostBoundID) of halos without a galaxy: "
        f"{sorted(set(expected) - set(found))[:5]}, of rows without a halo: "
        f"{sorted(set(found) - set(expected))[:5]}"
    )
    for key, want in expected.items():
        assert found[key] == want, f"halo {key}: (Type, ID) {found[key]}, expected {want}"


def test_empty_first_progenitor_changes_the_main_branch():
    """
    Test the identity of the descendant whose FirstProgenitor is empty without the setting.

    Expected: halo D3 of empty_first_progenitor carries the galaxy created on Y2, its second
              progenitor, with the setting absent, and the one created on X2, its
              FirstProgenitor, with it on.
    Validates: that a galaxy created on the FirstProgenitor takes the main branch.
    """
    tree = list(WORKED.TREES).index("empty_first_progenitor")
    d3 = [halo.name for halo in WORKED.TREES["empty_first_progenitor"]].index("D3")
    expected = {"absent": 4_000_000_006, "on": 4_000_000_005}
    for name, unique_id in expected.items():
        table = _galaxies(name, worked=True)[3]
        on_d3 = table[table["MostBoundID"] == WORKED.most_bound_id(tree, d3)]
        ids = on_d3["UniqueGalaxyID"].tolist()
        assert ids == [unique_id], f"run '{name}': D3 holds {ids}, expected {unique_id}"


def test_seeding_grows_the_workspace():
    """
    Test that the galaxies created on satellites are counted when the workspace is sized.

    Expected: the seeded run logs that the FoF workspace grew, from fewer rows than the large
              group has galaxies to at least as many, and the rows that its descendant C4
              inherits fit in the first size; the run without the setting logs no growth.
    Validates: the row each driver reserves for a new galaxy on a satellite. The group's
               satellites inherit no row and C4's inherited rows fit, so nothing else makes the
               workspace grow.
    """
    group_rows = 1 + WORKED.LARGE_GROUP_SATELLITES
    pattern = re.compile(r"Growing FoF workspace from (\d+) to (\d+) elements")
    sizes = [int(size) for pair in pattern.findall(_run("on", worked=True)[1]) for size in pair]
    assert sizes, "the seeded run's workspace did not grow"
    assert sizes[0] < group_rows <= sizes[-1], f"sizes {sizes} for a group of {group_rows}"
    inherited = sum(halo.descendant == "C4" for halo in WORKED.TREES["large_group"])
    assert inherited <= sizes[0], f"C4 inherits {inherited} rows, enough to grow {sizes[0]}"
    assert not pattern.search(_run("absent", worked=True)[1]), "it grew without the setting"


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
                test_worked_trees_give_the_expected_rows,
                test_every_halo_holds_its_branch_galaxy,
                test_empty_first_progenitor_changes_the_main_branch,
                test_seeding_grows_the_workspace,
            ],
            "Galaxy Seeding (test_galaxy_seeding.py)",
        )
    finally:
        shutil.rmtree(TEMP_DIR, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
