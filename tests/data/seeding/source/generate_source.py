#!/usr/bin/env python3
"""Regenerate the L-Halo source of the galaxy-seeding fixture (tests/data/seeding).

Run from the repository root:

    mimic_venv/bin/python tests/data/seeding/source/generate_source.py

Deterministic and idempotent: re-running reproduces byte-identical ``trees_seeding.0``
and ``seeding.a_list``. The record layout is taken from
``convert/mimic-convert/adapters/source_inventory.LHALO_FIELDS`` (the shipped 104-byte
L-Halo record), not hand-counted. ``../regenerate.sh`` runs this script and converts the
result into ``../dataset``.

``TREES`` is the one description of the fixture: five trees over snapshots 0-4, each holding
one case of ``model.seed_all_subhalos`` (creating a galaxy on every halo that no progenitor
galaxy reaches). ``tests/integration/test_galaxy_seeding.py`` imports it, and its
hand-worked tables follow from it:

- ``satellite_born_without_progenitor`` -- S appears at snapshot 2 as a satellite of H with
  no progenitor, and merges into H at snapshot 4. Without seeding it never holds a galaxy;
  with it, its galaxy ends as an orphan whose infall values were never set.
- ``satellite_becomes_central`` -- S appears as a satellite at snapshot 0, is a central at
  snapshots 2 and 3 and a satellite again at 4, so its infall is recorded only then. Its mass
  falls from 60 to 50 between 2 and 3. A galaxy's stored virial velocity changes only when its
  halo's mass rises above the stored mass, so the infall velocity belongs to snapshot 2's
  halo while the infall mass and Vmax belong to snapshot 3's.
- ``branch_skips_a_snapshot`` -- S appears as a satellite at snapshot 1, is missing at 2 and
  is found again at 3, so its Descendant link spans two snapshots.
- ``empty_first_progenitor`` -- D at snapshot 3 has FirstProgenitor X, a satellite with no
  progenitor, whose NextProgenitor is Y, a central with more particles. Without seeding X is empty
  and Y's galaxy carries on in D; with it X's does, and Y's becomes an orphan.
- ``large_group`` -- a FoF group of one central and ``LARGE_GROUP_SATELLITES`` satellites with
  no progenitor, at snapshot 3. The first ``LARGE_GROUP_MERGERS`` of them merge into the central
  at snapshot 4 and become orphans; the others have no descendant. Without seeding
  the group holds one galaxy. With it the group outgrows the FoF workspace, which starts at
  ``INITIAL_FOF_HALOS`` rows for a tree this small. No satellite inherits a row at snapshot 3
  and the rows that reach snapshot 4 fit in the initial workspace, so only the rows reserved
  for the new galaxies can make it grow.

``check_cases`` asserts that the trees are well formed, and selected links and input conditions that
these cases need; what becomes of their galaxies is for the test to check.
"""

import os
import struct
import sys
from pathlib import Path
from typing import NamedTuple, Optional

_REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(_REPO / "convert" / "mimic-convert"))
from adapters.source_inventory import (  # noqa: E402
    LHALO_FIELDS,
    LHALO_RECORD_BYTES,
    lhalo_record_dtype,
)

SOURCE_DIR = Path(__file__).resolve().parent
TREES_PATH = SOURCE_DIR / "trees_seeding.0"
A_LIST_PATH = SOURCE_DIR / "seeding.a_list"

#: The little-endian L-Halo record, for the test that imports this file and reads such trees.
LHALO_RECORD = lhalo_record_dtype("<")

#: The last five mini-Millennium scale factors, renumbered as snapshots 0-4.
SCALE_FACTORS = ("0.918031", "0.939414", "0.960243", "0.980457", "1.000000")

#: The rows the FoF workspace starts with (src/include/constants.h).
INITIAL_FOF_HALOS = 1000

#: The large group's satellites, more than INITIAL_FOF_HALOS, and those that merge into its
#: central, far fewer.
LARGE_GROUP_SATELLITES = 1200
LARGE_GROUP_MERGERS = 200

#: The largest tree whose vertical FoF workspace, half the tree's halos, still starts at
#: INITIAL_FOF_HALOS rows (load_unit(), src/io/vertical/interface.c).
LARGEST_TREE_AT_INITIAL_WORKSPACE = 2 * INITIAL_FOF_HALOS + 1


class Halo(NamedTuple):
    """One halo: ``name`` is its branch's letter followed by its snapshot.

    ``central`` names the FoF central (itself for a central). The progenitors of a halo are
    chained in the order the tree lists them, so the first listed is its FirstProgenitor, and
    the members of a FoF group likewise after the central.
    """

    name: str
    snap: int
    descendant: Optional[str]
    central: str
    len: int
    m_crit200: float  # [1e10 Msun/h]; 0 for a satellite, whose virial mass comes from len
    vmax: float  # [km/s]


# Every value is exact in float32, so the expected tables can state it as a literal.
TREES = {
    "satellite_born_without_progenitor": [
        Halo("H4", 4, None, "H4", 11700, 1000.0, 400.0),
        Halo("H3", 3, "H4", "H3", 11100, 950.0, 390.0),
        Halo("H2", 2, "H3", "H2", 10500, 900.0, 380.0),
        Halo("H1", 1, "H2", "H1", 9900, 850.0, 370.0),
        Halo("S3", 3, "H4", "H3", 310, 0.0, 110.0),
        Halo("S2", 2, "S3", "H2", 330, 0.0, 115.0),
    ],
    "satellite_becomes_central": [
        Halo("H4", 4, None, "H4", 8200, 700.0, 350.0),
        Halo("H3", 3, "H4", "H3", 7900, 680.0, 345.0),
        Halo("H2", 2, "H3", "H2", 7700, 660.0, 340.0),
        Halo("H1", 1, "H2", "H1", 7400, 640.0, 335.0),
        Halo("H0", 0, "H1", "H0", 7200, 620.0, 330.0),
        Halo("S4", 4, None, "H4", 450, 0.0, 130.0),
        Halo("S3", 3, "S4", "S3", 580, 50.0, 140.0),
        Halo("S2", 2, "S3", "S2", 700, 60.0, 150.0),
        Halo("S1", 1, "S2", "H1", 500, 0.0, 135.0),
        Halo("S0", 0, "S1", "H0", 400, 0.0, 125.0),
    ],
    "branch_skips_a_snapshot": [
        Halo("H4", 4, None, "H4", 5900, 500.0, 310.0),
        Halo("H3", 3, "H4", "H3", 5700, 485.0, 305.0),
        Halo("H2", 2, "H3", "H2", 5500, 470.0, 300.0),
        Halo("H1", 1, "H2", "H1", 5300, 455.0, 295.0),
        Halo("S4", 4, None, "H4", 240, 0.0, 100.0),
        Halo("S3", 3, "S4", "H3", 260, 0.0, 104.0),
        Halo("S1", 1, "S3", "H1", 280, 0.0, 108.0),
    ],
    "empty_first_progenitor": [
        Halo("H4", 4, None, "H4", 4700, 400.0, 290.0),
        Halo("H3", 3, "H4", "H3", 4500, 385.0, 285.0),
        Halo("H2", 2, "H3", "H2", 4300, 370.0, 280.0),
        Halo("D4", 4, None, "D4", 930, 80.0, 170.0),
        Halo("D3", 3, "D4", "D3", 820, 70.0, 160.0),
        Halo("X2", 2, "D3", "H2", 290, 0.0, 112.0),
        Halo("Y2", 2, "D3", "Y2", 520, 45.0, 145.0),
    ],
    "large_group": [
        Halo("C4", 4, None, "C4", 24000, 2000.0, 520.0),
        Halo("C3", 3, "C4", "C3", 23000, 1950.0, 510.0),
        *(
            Halo(f"S3_{i}", 3, "C4" if i <= LARGE_GROUP_MERGERS else None, "C3", 20 + i, 0.0, 60.0)
            for i in range(1, LARGE_GROUP_SATELLITES + 1)
        ),
    ],
}


def most_bound_id(tree, index):
    """The MostBoundID of a halo: positive and unique over the fixture, so it names the halo."""
    return 10000 * (tree + 1) + index


def _successors(chains):
    """{name: the next name on its chain} over the given chains of names."""
    return {name: after for chain in chains for name, after in zip(chain, chain[1:], strict=False)}


def _links(halos):
    """{name: (Descendant, FirstProgenitor, NextProgenitor, FirstHaloInFOFgroup,
    NextHaloInFOFgroup)} of a tree, as within-tree indices, -1 for none."""
    index = {halo.name: i for i, halo in enumerate(halos)}
    progenitors = {halo.name: [] for halo in halos}
    groups = {halo.central: [] for halo in halos}
    for halo in halos:
        if halo.descendant is not None:
            progenitors[halo.descendant].append(halo.name)
        groups[halo.central].append(halo.name)
    next_progenitor = _successors(progenitors.values())
    next_in_group = _successors(groups.values())
    return {
        halo.name: (
            index.get(halo.descendant, -1),
            index[progenitors[halo.name][0]] if progenitors[halo.name] else -1,
            index.get(next_progenitor.get(halo.name), -1),
            index[halo.central],
            index.get(next_in_group.get(halo.name), -1),
        )
        for halo in halos
    }


def check_cases():
    """Assert that the trees are well formed, and selected links and input conditions of the
    cases."""
    for tree, halos in TREES.items():
        named = {halo.name: halo for halo in halos}
        assert len(named) == len(halos), f"{tree}: two halos share a name"
        listed = set()
        for halo in halos:
            listed.add(halo.name)
            assert 0 <= halo.snap < len(SCALE_FACTORS), f"{tree} {halo.name}: snapshot"
            if halo.descendant is not None:
                assert named[halo.descendant].snap > halo.snap, f"{tree} {halo.name}: descendant"
            central = named[halo.central]
            assert central.central == central.name, f"{tree} {halo.name}: central"
            assert central.snap == halo.snap, f"{tree} {halo.name}: central's snapshot"
            assert halo.central in listed, f"{tree} {halo.name}: listed before its central"

    def halo(tree, name):
        return next(halo for halo in TREES[tree] if halo.name == name)

    def progenitors(tree, name):
        return [halo.name for halo in TREES[tree] if halo.descendant == name]

    def is_satellite_without_progenitor(tree, name):
        return halo(tree, name).central != name and not progenitors(tree, name)

    tree = "satellite_born_without_progenitor"
    assert is_satellite_without_progenitor(tree, "S2")
    assert progenitors(tree, "H4") == ["H3", "S3"], "S merges into H"

    tree = "satellite_becomes_central"
    branch = [halo(tree, f"S{snap}") for snap in range(5)]
    assert is_satellite_without_progenitor(tree, "S0")
    assert [member.central == member.name for member in branch] == [False, False, True, True, False]
    assert branch[2].m_crit200 > branch[3].m_crit200, "S loses mass while it is a central"

    tree = "branch_skips_a_snapshot"
    assert is_satellite_without_progenitor(tree, "S1")
    assert halo(tree, "S1").descendant == "S3", "S skips snapshot 2"

    tree = "empty_first_progenitor"
    assert progenitors(tree, "D3") == ["X2", "Y2"]
    assert is_satellite_without_progenitor(tree, "X2")
    assert halo(tree, "Y2").central == "Y2" and halo(tree, "Y2").len > halo(tree, "X2").len

    tree = "large_group"
    satellites = [h for h in TREES[tree] if h.central == "C3" and h.name != "C3"]
    assert len(satellites) == LARGE_GROUP_SATELLITES >= 1200
    assert not {h.name for h in satellites} & {h.descendant for h in TREES[tree]}
    assert len(satellites) > INITIAL_FOF_HALOS
    # With the setting on, each progenitor of C4 brings the one galaxy created on it or on C3.
    assert 1 < len(progenitors(tree, "C4")) == 1 + LARGE_GROUP_MERGERS < INITIAL_FOF_HALOS
    assert max(map(len, TREES.values())) <= LARGEST_TREE_AT_INITIAL_WORKSPACE


_KIND_TO_STRUCT = {"i4": "i", "f4": "f", "i8": "q"}

_RECORD_FORMAT = "<" + "".join(
    _KIND_TO_STRUCT[kind] * (shape[0] if shape else 1) for _name, kind, shape in LHALO_FIELDS
)


def _record(tree, index, halo, links):
    """One little-endian L-Halo record; what the test does not read is a plain valid value."""
    values = {
        "Descendant": links[0],
        "FirstProgenitor": links[1],
        "NextProgenitor": links[2],
        "FirstHaloInFOFgroup": links[3],
        "NextHaloInFOFgroup": links[4],
        "Len": halo.len,
        "M_Mean200": halo.m_crit200,
        "M_Crit200": halo.m_crit200,
        "M_TopHat": halo.m_crit200,
        "Pos": (10.0 * (tree + 1), 20.0, 30.0),
        "Vel": (100.0, -50.0, 25.0),
        "VelDisp": 0.5 * halo.vmax,
        "Vmax": halo.vmax,
        "Spin": (1.0, -1.0, 0.5),
        "MostBoundID": most_bound_id(tree, index),
        "SnapNum": halo.snap,
        "FileNr": 0,
        "SubhaloIndex": index,
        "SubHalfMass": 0.0,
    }
    packed = []
    for name, _kind, shape in LHALO_FIELDS:
        packed.extend(values[name] if shape else (values[name],))
    data = struct.pack(_RECORD_FORMAT, *packed)
    assert len(data) == LHALO_RECORD_BYTES, len(data)
    return data


def main() -> int:
    check_cases()
    sizes = [len(halos) for halos in TREES.values()]
    with open(TREES_PATH, "wb") as handle:
        handle.write(struct.pack(f"<{2 + len(sizes)}i", len(sizes), sum(sizes), *sizes))
        for tree, halos in enumerate(TREES.values()):
            links = _links(halos)
            for index, halo in enumerate(halos):
                handle.write(_record(tree, index, halo, links[halo.name]))
    A_LIST_PATH.write_text("".join(f"{factor}\n" for factor in SCALE_FACTORS))
    for path in (TREES_PATH, A_LIST_PATH):
        print(f"wrote {os.path.relpath(path, _REPO)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
