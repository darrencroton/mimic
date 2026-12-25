"""
Writes the synthetic L-Halo source of a fixture whose trees are described halo by halo.

A fixture's ``source/generate_source.py`` gives ``TREES``, {name: [Halo, ...]}, and its scale
factors, asserts its own cases, and calls :func:`write_source`. The record layout is that of
``convert/mimic-convert/adapters/source_inventory`` (the shipped 104-byte L-Halo record), and the
files are byte-identical from run to run.
"""

from __future__ import annotations

import os
import struct
import sys
from pathlib import Path
from typing import NamedTuple, Optional

import numpy as np

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "convert" / "mimic-convert"))
from adapters.source_inventory import lhalo_record_dtype  # noqa: E402

#: The little-endian L-Halo record.
LHALO_RECORD = lhalo_record_dtype("<")


class Halo(NamedTuple):
    """One halo: ``name`` is its branch's letter followed by its snapshot, or one of its own.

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


def most_bound_id(tree, index):
    """The MostBoundID of a halo: positive and unique over a fixture, so it names the halo."""
    return 10000 * (tree + 1) + index


def check_trees(trees, nsnapshots):
    """Assert that the trees are well formed: unique names, snapshots in range, descendants later,
    and every FoF central a central of the same snapshot listed before its members."""
    for tree, halos in trees.items():
        named = {halo.name: halo for halo in halos}
        assert len(named) == len(halos), f"{tree}: two halos share a name"
        listed = set()
        for halo in halos:
            listed.add(halo.name)
            assert 0 <= halo.snap < nsnapshots, f"{tree} {halo.name}: snapshot"
            if halo.descendant is not None:
                assert named[halo.descendant].snap > halo.snap, f"{tree} {halo.name}: descendant"
            central = named[halo.central]
            assert central.central == central.name, f"{tree} {halo.name}: central"
            assert central.snap == halo.snap, f"{tree} {halo.name}: central's snapshot"
            assert halo.central in listed, f"{tree} {halo.name}: listed before its central"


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


def _record(tree, index, halo, links):
    """One L-Halo record; what the tests do not read is a plain valid value.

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
        "MostBoundID": most_bound_id(tree, index),
        "SnapNum": halo.snap,
        "FileNr": 0,
        "SubhaloIndex": index,
        "SubHalfMass": 0.0,
    }
    record = np.zeros((), dtype=LHALO_RECORD)
    for name in LHALO_RECORD.names:
        record[name] = values[name]
    return record.tobytes()


def write_source(trees, scale_factors, trees_path, a_list_path):
    """Write the trees as one L-Halo file, and the scale factors as its snapshot list."""
    sizes = [len(halos) for halos in trees.values()]
    with open(trees_path, "wb") as handle:
        handle.write(struct.pack(f"<{2 + len(sizes)}i", len(sizes), sum(sizes), *sizes))
        for tree, halos in enumerate(trees.values()):
            links = _links(halos)
            for index, halo in enumerate(halos):
                handle.write(_record(tree, index, halo, links[halo.name]))
    Path(a_list_path).write_text("".join(f"{factor}\n" for factor in scale_factors))
    for path in (trees_path, a_list_path):
        print(f"wrote {os.path.relpath(path, _REPO)}")
