#!/usr/bin/env python3
"""Regenerate the L-Halo source of the halo-history fixture (_tests/data/sham_history).

Run from the repository root:

    mimic_venv/bin/python \\
        simulations/mini-millennium-horizontal/_tests/data/sham_history/source/generate_source.py

Deterministic and idempotent: re-running reproduces byte-identical ``trees_sham_history.0``
and ``sham_history.a_list``. The record layout is that of
``convert/mimic-convert/adapters/source_inventory.lhalo_record_dtype`` (the shipped 104-byte
L-Halo record). ``../regenerate.sh`` runs this script and converts the result into ``../dataset``.

``TREES`` is the one description of the fixture: three trees over snapshots 0-5. The table of
``models/sham/modules/_tests/test_integration_sham_history_pipeline.py`` is worked out from it by
hand, for a major merger at a mass ratio of 0.25 or more. A branch is a letter, and masses are in
1e10 Msun/h:

- ``mergers`` -- three branches merge into the central H.
  A is a major merger: it peaks at snapshot 1 with 60 against H's 120, a ratio of 0.5. By the time
  it is lost it has been stripped to 30.1 against 140, a ratio below 0.25.
  B is a minor merger, a satellite from its first snapshot and never above 95 particles.
  C is a major merger, 50 against 160, whose Descendant link skips snapshot 4.
- ``late_main_branch`` -- L peaks at snapshot 1 and merges into K, which begins at snapshot 2, so
  the ratio cannot be measured. K4 is a central whose catalogue mass is negative, so its mass comes
  from its particles, as a satellite's does.
- ``returning_satellite`` -- R is a central, then a satellite of G at snapshots 1 and 2, then a
  central again that outgrows its old peak at snapshot 4 and equals it at 5. P merges into R while
  R is a satellite, a major merger, 15 against 40. T is a satellite at its first snapshot and is
  missing at snapshot 3.

``check_cases`` asserts which halo each of A, B, C, L and P merges into, the snapshots at which A,
C, L, P and R peak, on which side of 0.25 the ratios of A, B, C and P to their host's peak so far
lie, the first snapshot of K, that K4's catalogue mass is negative and its mass between those of K3
and K5, the snapshots at which R and T are satellites, that B starts as one, and B's largest
particle count. It does not assert the masses quoted above.
"""

import os
import struct
import sys
from pathlib import Path
from typing import NamedTuple, Optional

import numpy as np

_REPO = Path(__file__).resolve().parents[6]
sys.path.insert(0, str(_REPO / "convert" / "mimic-convert"))
from adapters.source_inventory import lhalo_record_dtype  # noqa: E402

SOURCE_DIR = Path(__file__).resolve().parent
TREES_PATH = SOURCE_DIR / "trees_sham_history.0"
A_LIST_PATH = SOURCE_DIR / "sham_history.a_list"

#: The last six mini-Millennium scale factors, renumbered as snapshots 0-5.
SCALE_FACTORS = ("0.896151", "0.918031", "0.939414", "0.960243", "0.980457", "1.000000")

#: mini-Millennium's particle mass [1e10 Msun/h]: the mass of a satellite, and of a central whose
#: catalogue mass is negative, is this times its Len.
PARTICLE_MASS = 0.0860657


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
    # [1e10 Msun/h]; 0 for a satellite, whose virial mass comes from len, as does that of a central
    # with a negative value
    m_crit200: float
    vmax: float  # [km/s]


# Every value is exact in float32, so the expected table can state it as a literal.
TREES = {
    "mergers": [
        Halo("H5", 5, None, "H5", 2324, 200.0, 350.0),
        Halo("H4", 4, "H5", "H4", 2091, 180.0, 340.0),
        Halo("H3", 3, "H4", "H3", 1859, 160.0, 330.0),
        Halo("H2", 2, "H3", "H2", 1627, 140.0, 320.0),
        Halo("H1", 1, "H2", "H1", 1394, 120.0, 310.0),
        Halo("H0", 0, "H1", "H0", 1162, 100.0, 300.0),
        Halo("A2", 2, "H3", "H2", 350, 0.0, 190.0),
        Halo("A1", 1, "A2", "A1", 697, 60.0, 200.0),
        Halo("A0", 0, "A1", "A0", 465, 40.0, 180.0),
        Halo("B3", 3, "H4", "H3", 60, 0.0, 99.0),
        Halo("B2", 2, "B3", "H2", 80, 0.0, 90.0),
        Halo("B1", 1, "B2", "H1", 95, 0.0, 97.0),
        Halo("B0", 0, "B1", "H0", 90, 0.0, 95.0),
        Halo("C3", 3, "H5", "C3", 581, 50.0, 175.0),
        Halo("C2", 2, "C3", "C2", 511, 44.0, 170.0),
        Halo("C1", 1, "C2", "C1", 349, 30.0, 150.0),
    ],
    "late_main_branch": [
        Halo("K5", 5, None, "K5", 1104, 95.0, 265.0),
        Halo("K4", 4, "K5", "K4", 1046, -1.0, 260.0),
        Halo("K3", 3, "K4", "K3", 988, 85.0, 255.0),
        Halo("K2", 2, "K3", "K2", 930, 80.0, 250.0),
        Halo("L2", 2, "K3", "K2", 200, 0.0, 130.0),
        Halo("L1", 1, "L2", "L1", 349, 30.0, 150.0),
        Halo("L0", 0, "L1", "L0", 290, 25.0, 140.0),
    ],
    "returning_satellite": [
        Halo("G5", 5, None, "G5", 4067, 350.0, 425.0),
        Halo("G4", 4, "G5", "G4", 3950, 340.0, 420.0),
        Halo("G3", 3, "G4", "G3", 3834, 330.0, 415.0),
        Halo("G2", 2, "G3", "G2", 3718, 320.0, 410.0),
        Halo("G1", 1, "G2", "G1", 3602, 310.0, 405.0),
        Halo("G0", 0, "G1", "G0", 3486, 300.0, 400.0),
        Halo("R5", 5, None, "R5", 490, 42.0, 188.0),
        Halo("R4", 4, "R5", "R4", 488, 42.0, 185.0),
        Halo("R3", 3, "R4", "R3", 418, 36.0, 175.0),
        Halo("R2", 2, "R3", "G2", 300, 0.0, 170.0),
        Halo("R1", 1, "R2", "G1", 400, 0.0, 200.0),
        Halo("R0", 0, "R1", "R0", 465, 40.0, 190.0),
        Halo("P1", 1, "R2", "G1", 150, 0.0, 115.0),
        Halo("P0", 0, "P1", "P0", 174, 15.0, 120.0),
        Halo("T5", 5, None, "G5", 130, 0.0, 99.0),
        Halo("T4", 4, "T5", "G4", 110, 0.0, 98.0),
        Halo("T2", 2, "T4", "G2", 120, 0.0, 100.0),
        Halo("T1", 1, "T2", "G1", 80, 0.0, 90.0),
    ],
}


def _mass(halo):
    """A halo's virial mass as sham_halo_history compares it, in float32: the catalogue mass of a
    central unless that is negative, else from Len."""
    from_catalogue = halo.central == halo.name and halo.m_crit200 >= 0.0
    return float(np.float32(halo.m_crit200 if from_catalogue else halo.len * PARTICLE_MASS))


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
    """Assert that the trees are well formed and hold what the module docstring lists."""
    for tree, halos in TREES.items():
        named = {halo.name: halo for halo in halos}
        assert len(named) == len(halos), f"{tree}: two halos share a name"
        listed = set()
        for halo in halos:
            listed.add(halo.name)
            assert halo.name == f"{halo.name[0]}{halo.snap}", f"{tree} {halo.name}: snapshot"
            assert 0 <= halo.snap < len(SCALE_FACTORS), f"{tree} {halo.name}: snapshot"
            if halo.descendant is not None:
                assert named[halo.descendant].snap > halo.snap, f"{tree} {halo.name}: descendant"
            central = named[halo.central]
            assert central.central == central.name, f"{tree} {halo.name}: central"
            assert central.snap == halo.snap, f"{tree} {halo.name}: central's snapshot"
            assert halo.central in listed, f"{tree} {halo.name}: listed before its central"

    every_halo = [halo for halos in TREES.values() for halo in halos]
    halos = {halo.name: halo for halo in every_halo}
    letters = [{halo.name[0] for halo in members} for members in TREES.values()]
    assert sum(map(len, letters)) == len(set().union(*letters)), "a letter is used in two trees"

    def progenitors(name):
        return [halo.name for halo in every_halo if halo.descendant == name]

    def members(branch):
        return sorted((h for h in every_halo if h.name[0] == branch), key=lambda h: h.snap)

    def types(branch):
        """The branch's snapshots, each with whether it is a central there."""
        return [(halo.snap, halo.central == halo.name) for halo in members(branch)]

    def peak(branch, last=None):
        """The first halo with the branch's highest mass, up to snapshot ``last`` if it is given."""
        seen = [halo for halo in members(branch) if last is None or halo.snap <= last]
        return max(seen, key=_mass)

    def ratio(name, host):
        """Smaller over larger of a halo's mass and its host branch's peak up to that snapshot."""
        masses = (_mass(halos[name]), _mass(peak(host, halos[name].snap)))
        return min(masses) / max(masses)

    assert progenitors("H3") == ["H2", "A2"] and progenitors("H4") == ["H3", "B3"]
    assert progenitors("H5") == ["H4", "C3"], "C skips snapshot 4"
    assert peak("A").snap == 1, "A peaks at 1"
    assert ratio("A1", "H") >= 0.25 > ratio("A2", "H"), "A is major at its peak and not later"
    assert max(ratio(halo.name, "H") for halo in members("B")) < 0.25, "B is minor"
    assert types("B")[0] == (0, False), "B starts as a satellite"
    assert max(halo.len for halo in members("B")) == 95, "B's most particles are 95"
    assert peak("C").snap == 3, "C peaks at 3"
    assert ratio("C3", "H") >= 0.25, "C is major"

    assert progenitors("K3") == ["K2", "L2"] and types("K")[0][0] == 2
    assert peak("L").snap == 1, "L peaks at 1"
    assert halos["K4"].m_crit200 < 0.0, "K4's catalogue mass is negative"
    assert _mass(halos["K3"]) < _mass(halos["K4"]) < _mass(halos["K5"]), "K grows through K4"

    assert types("R") == [(0, True), (1, False), (2, False), (3, True), (4, True), (5, True)]
    assert peak("R", last=3).snap == 0, "R peaks at 0 before it outgrows that"
    assert peak("R").snap == 4, "R outgrows its old peak at 4"
    assert _mass(halos["R4"]) == _mass(halos["R5"]), "R equals its new peak at 5"
    assert progenitors("R2") == ["R1", "P1"] and ratio("P0", "R") >= 0.25
    assert peak("P").snap == 0, "P peaks at 0"
    assert types("T") == [(1, False), (2, False), (4, False), (5, False)], "T skips snapshot 3"


_RECORD_DTYPE = lhalo_record_dtype("<")


def _record(tree, index, halo, links):
    """One little-endian L-Halo record; what the test does not read is a plain valid value.

    Pos is in Mpc/h, Vel, VelDisp and Vmax in km/s, Spin in (Mpc/h)(km/s) and masses in 1e10 Msun/h.
    """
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
        "MostBoundID": 10000 * (tree + 1) + index,
        "SnapNum": halo.snap,
        "FileNr": 0,
        "SubhaloIndex": index,
        "SubHalfMass": 0.0,
    }
    record = np.zeros((), dtype=_RECORD_DTYPE)
    for name in _RECORD_DTYPE.names:
        record[name] = values[name]
    return record.tobytes()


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
