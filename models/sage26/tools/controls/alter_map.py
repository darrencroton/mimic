#!/usr/bin/env python3
"""Altered-map, altered-input and altered-comparator controls S7, S9, S11, S12j and S12k
for the T1 parity instrument.

Each control runs beside the fixture that ``make_fixture.py`` built from its own literal
pairing, on S0's files (S7, S11) or on S8a's (S9, S12j, S12k), the fixture as written. A map
control is a copy of ``compare_sage26.py`` beside an altered copy of ``field_map.yaml``
(the comparator always reads the map beside itself); an input control runs the
comparator as given on an altered copy of one input; a comparator control is a copy of
``compare_sage26.py`` with one constant altered, beside an unaltered copy of the map.

S7, two scalar mappings altered:

- S7a: two float fields swapped (``ColdGas`` reads Mimic's ``StellarMass`` and
  ``StellarMass`` reads ``ColdGas``).
- S7b: two ``Pos`` components swapped (``Posx`` reads component 1, ``Posy`` component 0).
- S7c: a factor changed (``Mvir``, a core property, gets factor 1.001, with the
  ``factor_citation`` the map's structure requires, so the comparison runs).

None may give ``pass``. Each control is pinned to the outcome its alteration gives,
not merely "not pass", so a map the comparator rejects on structure before comparing
(an ``error`` of another kind) misses its expectation:

- S7a: ``fail``, failing exactly both float gates of ``ColdGas`` and ``StellarMass`` at
  every snapshot (the formula values of the fixture's 92 table rows differ by at least
  1/92 relative, the stored float32 values by 1/92 to within float32 rounding).
- S7b: ``error``, ``no galaxy matched (M = 0)``: the swapped components are the
  matching key, so no candidate key equals a reference key.
- S7c: ``fail``, failing exactly both float gates of ``Mvir`` at every snapshot.

S9, the history arrays' entries and inputs altered (the README's rules 3 and 7 and its
*History arrays* paragraph), each pinned to its outcome in the same way:

- S9a: the map with its four compared history entries in reverse order: the same result as S8a
  (S8a's whole expectation, on S8a's files).
- S9b: the map without its ``SFHMassDisk`` entry: ``error``, a reference dataset with no
  map entry.
- S9c: S8a's reference without ``MHMetalsBulge``: ``error``, a map entry absent from the
  reference.
- S9d: S8a's candidate with the ``SFHMassDisk`` and ``SFHMassBulge`` members swapped:
  ``fail``, both element gates of both arrays at every snapshot (the arrays differ in
  every non-empty bin, and at snapshot 16, where 47 of 64 bins are empty on both sides,
  fewer than 90% of the elements are within).
- S9e: the map with ``SFHMassBulge`` added to the uncompared set: ``error`` (rule 7's
  uncompared set).
- S9f: the map giving ``SFHMassDisk`` factor 1.001: ``error`` (a ``source: model``
  factor other than 1).
- S9g: the map without ``shape: history`` on ``SFHMassDisk``: ``error``, a
  two-dimensional reference dataset mapped as one-dimensional (rules 3 and 7).

S12j and S12k, the checked set altered (rule 7), on S8a's files, whose reference holds
the four checked datasets:

- S12j: the map without its ``MHMetalsICSAccrete`` entry, so its checked set names three
  of the four and one checked dataset has no map entry: ``error``, the checked set,
  naming ``MHMetalsICSAccrete`` as missing.
- S12k: the map with a fifth checked entry, ``SFHMassICSMerger``, a dataset the reference
  does not have: ``error``, the checked set, naming ``SFHMassICSMerger`` as unexpected.

S11, T1 eligibility (rule 10), on a comparator copy whose ``T1_REFERENCE_SHA256`` is the
digest of S0's reference:

- S11a: S0's files at T1's eight snapshots: ``pass``, ``t1_eligible`` true, printed
  ``verdict: pass``.
- S11b: the same with seven of the eight snapshots: ``pass (not T1-eligible)``.
"""

import argparse
import json
import os
import shutil
import sys

import control_lib as cl
import h5py

ALTERATIONS = (
    (
        "S7a",
        "field_map.yaml with two float fields swapped (ColdGas <-> StellarMass)",
        (
            ("ColdGas", "    mimic: ColdGas", "    mimic: StellarMass"),
            ("StellarMass", "    mimic: StellarMass", "    mimic: ColdGas"),
        ),
    ),
    (
        "S7b",
        "field_map.yaml with two Pos components swapped (Posx <-> Posy)",
        (
            ("Posx", "    component: 0", "    component: 1"),
            ("Posy", "    component: 1", "    component: 0"),
        ),
    ),
    (
        "S7c",
        "field_map.yaml with a factor changed (Mvir factor 1 -> 1.001)",
        (
            (
                "Mvir",
                "    factor: 1",
                '    factor: 1.001\n    factor_citation: "control S7c: a deliberately wrong factor"',
            ),
        ),
    ),
)

#: The four compared history arrays, in the field map's order.
HISTORIES = ("SFHMassDisk", "SFHMassBulge", "MHMetalsDisk", "MHMetalsBulge")

#: The four checked datasets, in the field map's order (rule 7).
CHECKED = ("SFHMassICSDisrupt", "SFHMassICSAccrete", "MHMetalsICSDisrupt", "MHMetalsICSAccrete")


def gate_failures(*datasets, gates=("over_M", "over_M_sig")):
    """Both gates of each dataset, at every T1 snapshot, as the JSON lists them."""
    return [
        "Snap %d: float:%s:%s" % (snap, ds, gate)
        for snap in cl.T1_SNAPSHOTS
        for ds in datasets
        for gate in gates
    ]


def fail_expectation(failures):
    return {"verdict": "fail", "exit": 1, "printed": "verdict: fail", "failures": failures}


def error_expectation(fragment):
    return {"verdict": "error", "exit": 2, "error_contains": fragment}


EXPECTED = {
    "S7a": fail_expectation(gate_failures("ColdGas", "StellarMass")),
    "S7b": error_expectation("no galaxy matched (M = 0)"),
    "S7c": fail_expectation(gate_failures("Mvir")),
}


def alter(text, edits):
    """Apply ``(dataset, old line, new text)`` edits, each inside its dataset's block."""
    lines = text.split("\n")
    for ds, old, new in edits:
        start, end = block_bounds(lines, ds)
        hits = [i for i in range(start + 1, end) if lines[i] == old]
        if len(hits) != 1:
            raise AssertionError("%s: %r occurs %d times in its block" % (ds, old, len(hits)))
        lines[hits[0]] = new
    return "\n".join(lines)


def block_bounds(lines, ds):
    """``(start, end)``: the lines of ``ds``'s entry are ``lines[start:end]``."""
    start = lines.index("  %s:" % ds)
    end = start + 1
    while end < len(lines) and lines[end].startswith("    "):
        end += 1
    return start, end


def reverse_histories(text):
    """S9a: the four history entries, which the map holds one after another, reversed."""
    lines = text.split("\n")
    bounds = [block_bounds(lines, ds) for ds in HISTORIES]
    for (_, end), (start, _) in zip(bounds[:-1], bounds[1:], strict=True):
        if end != start:
            raise AssertionError("the history entries are not consecutive in the map")
    blocks = [lines[start:end] for start, end in bounds]
    first, last = bounds[0][0], bounds[-1][1]
    lines[first:last] = [line for block in reversed(blocks) for line in block]
    return "\n".join(lines)


def replace_block(ds, new_lines):
    """A map alteration replacing ``ds``'s entry with ``new_lines`` (none: removed)."""

    def apply(text):
        lines = text.split("\n")
        start, end = block_bounds(lines, ds)
        lines[start:end] = new_lines
        return "\n".join(lines)

    return apply


def insert_after(ds, new_lines):
    """A map alteration inserting ``new_lines`` directly after ``ds``'s entry."""

    def apply(text):
        lines = text.split("\n")
        _, end = block_bounds(lines, ds)
        lines[end:end] = new_lines
        return "\n".join(lines)

    return apply


def edit_lines(*edits):
    """A map alteration applying ``alter``'s line edits."""
    return lambda text: alter(text, edits)


def remove_line(ds, old):
    """A map alteration removing the one line ``old`` from ``ds``'s entry."""

    def apply(text):
        lines = text.split("\n")
        start, end = block_bounds(lines, ds)
        hits = [i for i in range(start + 1, end) if lines[i] == old]
        if len(hits) != 1:
            raise AssertionError("%s: %r occurs %d times in its block" % (ds, old, len(hits)))
        del lines[hits[0]]
        return "\n".join(lines)

    return apply


#: The S9 map controls: (name, description, map alteration, expectation or None for
#: S8a's own).
MAP_CONTROLS = (
    (
        "S9a",
        "field_map.yaml with its four history entries in reverse order",
        reverse_histories,
        None,
    ),
    (
        "S9b",
        "field_map.yaml without its SFHMassDisk entry",
        replace_block("SFHMassDisk", []),
        error_expectation("datasets with no field-map entry"),
    ),
    (
        "S9e",
        "field_map.yaml with SFHMassBulge added to the uncompared set",
        replace_block(
            "SFHMassBulge",
            ["  SFHMassBulge:", '    uncompared: "control S9e: a history array left uncompared"'],
        ),
        error_expectation("the uncompared entries must be exactly"),
    ),
    (
        "S9f",
        "field_map.yaml giving SFHMassDisk factor 1.001",
        edit_lines(("SFHMassDisk", "    factor: 1", "    factor: 1.001")),
        error_expectation("a sage26 package property takes factor 1"),
    ),
    (
        "S9g",
        "field_map.yaml without shape: history on SFHMassDisk",
        remove_line("SFHMassDisk", "    shape: history"),
        error_expectation("the field map does not declare it a history array"),
    ),
    (
        "S12j",
        "field_map.yaml without its MHMetalsICSAccrete entry (three checked entries)",
        replace_block("MHMetalsICSAccrete", []),
        error_expectation(
            "the checked entries must be exactly %s (missing ['MHMetalsICSAccrete'], "
            "unexpected [])" % list(CHECKED)
        ),
    ),
    (
        "S12k",
        "field_map.yaml with a fifth checked entry, SFHMassICSMerger, absent from the reference",
        insert_after(
            "MHMetalsICSAccrete",
            ["  SFHMassICSMerger:", '    checked: "control S12k: a dataset the reference lacks"'],
        ),
        error_expectation(
            "the checked entries must be exactly %s (missing [], unexpected "
            "['SFHMassICSMerger'])" % list(CHECKED)
        ),
    ),
)


def read_expectation(out, name):
    with open(os.path.join(out, name, "expect.json"), encoding="utf-8") as fh:
        return json.load(fh)


def map_control(out, name, description, base, comparator, text, altered, expect):
    """One control: a comparator copy beside ``altered``, run on ``base``'s files."""
    if altered == text:
        raise AssertionError("%s: the map is unchanged" % name)
    cdir = os.path.join(out, name)
    os.makedirs(cdir)
    with open(os.path.join(cdir, "field_map.yaml"), "w", encoding="utf-8") as fh:
        fh.write(altered)
    copy = os.path.join(cdir, "compare_sage26.py")
    shutil.copyfile(comparator, copy)
    doc = cl.expectation(
        name,
        "%s, run on %s's files" % (description, base["control"]),
        copy,
        base["args"]["reference"],
        base["args"]["reference_sha256"],
        base["args"]["candidate"],
        partitions=base["args"]["partitions"],
        expect=expect,
    )
    cl.write_expectation(cdir, doc)
    print("built %-5s %s" % (name, description))


def copy_reference_without(source, target, dataset):
    """S9c: a copy of the reference ``source`` with ``dataset`` left out of every group."""
    with h5py.File(source, "r") as src, h5py.File(target, "w") as dst:
        for name, obj in src.items():
            if not name.startswith("Snap_"):
                src.copy(obj, dst, name=name)
                continue
            group = dst.create_group(name)
            for ds, dset in obj.items():
                if ds != dataset:
                    src.copy(dset, group, name=ds)


def copy_candidate_swapping(source, target, first, second):
    """S9d: a copy of the candidate directory ``source`` with two members' values swapped."""
    os.makedirs(target)
    for name in sorted(os.listdir(source)):
        with h5py.File(os.path.join(source, name), "r") as src:
            tables = {key: src[key + "/Galaxies"][()] for key in src}
        for table in tables.values():
            table[first], table[second] = table[second].copy(), table[first].copy()
        with h5py.File(os.path.join(target, name), "w") as dst:
            for key, table in tables.items():
                dst.create_dataset(key + "/Galaxies", data=table)


def input_control(out, name, description, base, comparator, reference, candidate, expect):
    """One control: the comparator as given, run on an altered copy of an input."""
    cdir = os.path.join(out, name)
    os.makedirs(cdir)
    ref_path, digest = base["args"]["reference"], base["args"]["reference_sha256"]
    if reference is not None:
        ref_path = os.path.join(cdir, "reference.hdf5")
        reference(ref_path)
        digest = cl.sha256_file(ref_path)
    cand_path = base["args"]["candidate"]
    if candidate is not None:
        cand_path = os.path.join(cdir, "candidate")
        candidate(cand_path)
    doc = cl.expectation(
        name,
        "%s (%s's other input)" % (description, base["control"]),
        comparator,
        ref_path,
        digest,
        cand_path,
        partitions=base["args"]["partitions"],
        expect=expect,
    )
    cl.write_expectation(cdir, doc)
    print("built %-5s %s" % (name, description))


def eligible_comparator(comparator, digest, target):
    """S11: a copy of ``comparator`` whose ``T1_REFERENCE_SHA256`` is ``digest``."""
    with open(comparator, encoding="utf-8") as fh:
        source = fh.read()
    head = 'T1_REFERENCE_SHA256 = "'
    if source.count(head) != 1:
        raise AssertionError("the comparator does not assign T1_REFERENCE_SHA256 exactly once")
    start = source.index(head) + len(head)
    end = source.index('"', start)
    with open(target, "w", encoding="utf-8") as fh:
        fh.write(source[:start] + digest + source[end:])


def t1_control(out, name, description, s0, comparator, map_path, snapshots, printed, eligible):
    """One S11 control: an eligible comparator copy beside the map, on S0's files."""
    cdir = os.path.join(out, name)
    os.makedirs(cdir)
    digest = s0["args"]["reference_sha256"]
    copy = os.path.join(cdir, "compare_sage26.py")
    eligible_comparator(comparator, digest, copy)
    shutil.copyfile(map_path, os.path.join(cdir, "field_map.yaml"))
    doc = cl.expectation(
        name,
        description + ", run on S0's files",
        copy,
        s0["args"]["reference"],
        digest,
        s0["args"]["candidate"],
        partitions=s0["args"]["partitions"],
        snapshots=snapshots,
        expect={
            "verdict": "pass",
            "exit": 0,
            "printed": printed,
            "t1_eligible": eligible,
            "failures": [],
        },
    )
    cl.write_expectation(cdir, doc)
    print("built %-5s %s" % (name, description))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--out", required=True, help="directory holding the S0 and S8a controls")
    parser.add_argument("--comparator", required=True, help="compare_sage26.py to copy")
    args = parser.parse_args(argv)
    s0 = read_expectation(args.out, "S0")
    s8a = read_expectation(args.out, "S8a")
    map_path = os.path.join(os.path.dirname(os.path.abspath(args.comparator)), "field_map.yaml")
    with open(map_path, encoding="utf-8") as fh:
        text = fh.read()
    for name, description, edits in ALTERATIONS:
        altered = alter(text, edits)
        map_control(args.out, name, description, s0, args.comparator, text, altered, EXPECTED[name])
    for name, description, alteration, expect in MAP_CONTROLS:
        expect = s8a["expect"] if expect is None else expect
        map_control(
            args.out, name, description, s8a, args.comparator, text, alteration(text), expect
        )
    input_control(
        args.out,
        "S9c",
        "a reference without MHMetalsBulge",
        s8a,
        args.comparator,
        lambda path: copy_reference_without(s8a["args"]["reference"], path, "MHMetalsBulge"),
        None,
        error_expectation("field-map datasets absent from reference"),
    )
    input_control(
        args.out,
        "S9d",
        "the candidate's SFHMassDisk and SFHMassBulge swapped",
        s8a,
        args.comparator,
        None,
        lambda path: copy_candidate_swapping(
            s8a["args"]["candidate"], path, "SFHMassDisk", "SFHMassBulge"
        ),
        fail_expectation(
            gate_failures(
                "SFHMassDisk", "SFHMassBulge", gates=("over_elements", "over_elements_sig")
            )
        ),
    )
    t1_control(
        args.out,
        "S11a",
        "a comparator whose T1_REFERENCE_SHA256 is S0's reference digest",
        s0,
        args.comparator,
        map_path,
        None,
        "verdict: pass",
        True,
    )
    t1_control(
        args.out,
        "S11b",
        "the S11a comparator on seven of T1's eight snapshots",
        s0,
        args.comparator,
        map_path,
        ",".join(str(s) for s in cl.T1_SNAPSHOTS[:-1]),
        "verdict: pass (not T1-eligible)",
        False,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
