#!/usr/bin/env python3
"""Altered-map, altered-input and altered-comparator controls S7, S9, S11, S12j, S12k, S16
and S19 for the T1 parity instrument.

Each control runs beside the fixture that ``make_fixture.py`` built from its own literal
pairing, on S0's files (S7, S11, S16), on S8a's (S9, S12j, S12k) or on S15i's (S19), the
fixture as written. A map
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

S19, the eligibility of an ``error`` (rule 10 and reading 7):

- S19a: a comparator copy whose ``T1_REFERENCE_SHA256`` is the digest of S15i's reference,
  on S15i's files at T1's eight snapshots, so that both terms of eligibility hold; the run
  stops after the reference digest check, on the candidate's ``StellarMass`` stored as
  float64 (rule 3): ``error`` with that whole message, ``t1_eligible`` false, and the JSON's
  reference digest and snapshots those the control states.

S16, the map's rejections (the README's *Field map* section): each control breaks one
rule of the map's grammar or structure in one entry, on S0's files, and expects ``error``
with that rule's message, naming the line (a grammar rule) or the entry (a structure
rule): a tab character (S16a), an inline comment (S16b), a key given twice (S16c), a
dataset given twice (S16d), an indentation other than two or four spaces (S16e), no
``format: 1`` (S16f), a kind that does not suit the type (S16g), an integer with a factor
(S16h), a factor other than 1 without ``factor_citation`` (S16i), a core (S16j) or
simulation (S16k) mapping without ``unit_check``, a transform other than ``abs`` (S16l)
or on a float (S16m), a shape other than ``history`` (S16n), a history entry not of the
history form (S16o), ``SnapNum`` (S16p) or ``Type`` (S16q) not an int, ``Posx`` not
float32 (S16r), an unknown (S16s) or missing (S16t) key, an uncompared (S16u) or checked
(S16v) entry with another key, a component other than 0, 1 or 2 (S16w), a quoted value that
is not a JSON string (S16x), a line that is not ``<key>:`` (S16y), a top-level key other
than ``format`` and ``fields`` (S16z), a dataset line holding a value (S16za), a key with
no value (S16zb), no entries (S16zc), a kind other than ``float`` or ``int`` (S16zd), a
storage type not one of the four (S16ze), a ``source`` other than ``model``, ``core`` or
``simulation`` (S16zf), a factor that is not a number (S16zg) or is zero (S16zh), and a
``source: model`` factor other than 1 (S16zi); and each half of a rule that joins several
conditions: a key name that is not letters, digits and underscores (S16zj, beside S16y's
missing colon), a factor that is not finite (S16zk, beside S16zh's zero), ``format`` given
twice (S16zl), ``fields`` given twice (S16zm) or with a value (S16zn), a ``format`` other
than 1 (S16zo, beside S16f's none), a two-space line before ``fields:`` (S16zp) and a
four-space line before the first dataset line (S16zq, beside S16e's three spaces), an
unknown SAGE26 storage type (S16zr, beside S16ze's Mimic one) and a Mimic type that does
not suit the kind (S16zs, beside S16g's SAGE26 one), a history entry's ``sage26_type``
(S16zt), component (S16zu) and source (S16zv) (beside S16o's ``mimic_type``), an
uncompared set missing one of the eight (S16zw, beside S9e's extra one), ``SnapNum`` not
mapped (S16zx, beside S16p's float kind) and ``Posx`` not mapped (S16zy, beside S16r's
float64). Each that needs a ``factor_citation`` or a ``unit_check`` to leave its own rule
the only one broken has one. The map as written, S0's, is the
known-good: it parses and is accepted.
"""

import argparse
import json
import os
import re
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


def insert_in_block(ds, new_lines):
    """A map alteration inserting ``new_lines`` at the end of ``ds``'s entry."""

    def apply(text):
        lines = text.split("\n")
        _, end = block_bounds(lines, ds)
        lines[end:end] = new_lines
        return "\n".join(lines)

    return apply


def remove_key(ds, key):
    """A map alteration removing the one ``<key>: ...`` line of ``ds``'s entry."""

    def apply(text):
        lines = text.split("\n")
        start, end = block_bounds(lines, ds)
        hits = [i for i in range(start + 1, end) if lines[i].startswith("    %s: " % key)]
        if len(hits) != 1:
            raise AssertionError("%s: key %s occurs %d times in its block" % (ds, key, len(hits)))
        del lines[hits[0]]
        return "\n".join(lines)

    return apply


def duplicate_block(ds):
    """A map alteration writing ``ds``'s entry a second time, directly after the first."""

    def apply(text):
        lines = text.split("\n")
        start, end = block_bounds(lines, ds)
        lines[end:end] = lines[start:end]
        return "\n".join(lines)

    return apply


def remove_top_line(line):
    """A map alteration removing the one top-level line ``line``."""

    def apply(text):
        lines = text.split("\n")
        if lines.count(line) != 1:
            raise AssertionError("%r occurs %d times in the map" % (line, lines.count(line)))
        lines.remove(line)
        return "\n".join(lines)

    return apply


def edit_top_line(old, new):
    """A map alteration replacing the one line ``old`` (a top-level or dataset line) with
    ``new``, which may hold several lines."""

    def apply(text):
        lines = text.split("\n")
        if lines.count(old) != 1:
            raise AssertionError("%r occurs %d times in the map" % (old, lines.count(old)))
        lines[lines.index(old)] = new
        return "\n".join(lines)

    return apply


def no_entries(text):
    """A map alteration keeping every line up to ``fields:`` and no entry after it."""
    lines = text.split("\n")
    return "\n".join(lines[: lines.index("fields:") + 1]) + "\n"


def append_line(line):
    """A map alteration adding ``line`` after the map's last line."""
    return lambda text: text.rstrip("\n") + "\n" + line + "\n"


def line_number(text, line, occurrence=1):
    """The number, counted from 1, of the ``occurrence``-th line of ``text`` equal to
    ``line`` (the line a parse error names)."""
    hits = [n for n, value in enumerate(text.split("\n"), start=1) if value == line]
    if len(hits) < occurrence:
        raise AssertionError("%r occurs %d times in the altered map" % (line, len(hits)))
    return hits[occurrence - 1]


def at_line(line, message, occurrence=1):
    """An expectation naming the field map's line ``line`` (found in the altered map) and
    the parse error ``message``."""
    return lambda text: error_expectation(
        "field_map.yaml:%d: %s" % (line_number(text, line, occurrence), message)
    )


def in_block(ds, line, occurrence, message):
    """An expectation naming the ``occurrence``-th line ``line`` of ``ds``'s entry in the
    altered map and the parse error ``message``."""

    def expect(text):
        lines = text.split("\n")
        start, end = block_bounds(lines, ds)
        hits = [n + 1 for n in range(start + 1, end) if lines[n] == line]
        if len(hits) < occurrence:
            raise AssertionError("%s: %r occurs %d times in its block" % (ds, line, len(hits)))
        return error_expectation("field_map.yaml:%d: %s" % (hits[occurrence - 1], message))

    return expect


def naming(message):
    """An expectation naming ``message``, whatever the altered map."""
    return lambda text: error_expectation(message)


#: Rule 7's eight uncompared datasets, in the order the comparator's message lists them.
UNCOMPARED = (
    "GalaxyIndex",
    "CentralGalaxyIndex",
    "SAGEHaloIndex",
    "SAGETreeIndex",
    "mergeType",
    "mergeIntoID",
    "mergeIntoSnapNum",
    "g_max",
)

#: The message of a history entry that breaks rule 7's history form.
HISTORY_FORM = (
    "field map SFHMassDisk: a history array takes kind float, sage26_type float32, "
    "mimic_type float32, source model and factor 1, and no component or transform"
)


#: The field-map rejection controls (S16, the README's *Field map* section and rule 7):
#: (name, description, map alteration, expectation of the altered map). Each breaks one
#: rule of the map's grammar or structure in one entry, on S0's files, and expects
#: ``error`` with the message of that rule, naming the line or the entry.
REJECTIONS = (
    (
        "S16a",
        "a tab character (StellarMass's kind line)",
        edit_lines(("StellarMass", "    kind: float", "    kind:\tfloat")),
        at_line("    kind:\tfloat", "tab character"),
    ),
    (
        "S16b",
        "an inline comment (after StellarMass's kind)",
        edit_lines(("StellarMass", "    kind: float", "    kind: float  # an inline comment")),
        at_line(
            "    kind: float  # an inline comment",
            "value 'float  # an inline comment' is neither a bare token nor a quoted string",
        ),
    ),
    (
        "S16c",
        "a key given twice (StellarMass's kind)",
        edit_lines(("StellarMass", "    kind: float", "    kind: float\n    kind: float")),
        in_block("StellarMass", "    kind: float", 2, "duplicate key 'kind'"),
    ),
    (
        "S16d",
        "a dataset given twice (StellarMass's entry repeated)",
        duplicate_block("StellarMass"),
        at_line("  StellarMass:", "duplicate entry for dataset 'StellarMass'", occurrence=2),
    ),
    (
        "S16e",
        "an indentation of three spaces (StellarMass's kind line)",
        edit_lines(("StellarMass", "    kind: float", "   kind: float")),
        at_line("   kind: float", "unexpected indentation 3"),
    ),
    (
        "S16f",
        "no 'format: 1' line",
        remove_top_line("format: 1"),
        naming("field_map.yaml: 'format: 1' is required"),
    ),
    (
        "S16g",
        "a kind that does not suit the type (StellarMass kind int, sage26_type float32)",
        edit_lines(("StellarMass", "    kind: float", "    kind: int")),
        naming("field map StellarMass: sage26_type float32 does not suit kind int"),
    ),
    (
        "S16h",
        "an integer with a factor (Len factor 2)",
        edit_lines(("Len", "    factor: 1", "    factor: 2")),
        naming("field map Len: an integer property takes factor 1"),
    ),
    (
        "S16i",
        "a factor other than 1 without factor_citation (Mvir, a core property, factor 1.001)",
        edit_lines(("Mvir", "    factor: 1", "    factor: 1.001")),
        naming("field map Mvir: a factor other than 1 needs factor_citation"),
    ),
    (
        "S16j",
        "a core mapping without unit_check (Mvir)",
        remove_key("Mvir", "unit_check"),
        naming("field map Mvir: a core mapping needs unit_check"),
    ),
    (
        "S16k",
        "a simulation mapping without unit_check (Posx)",
        remove_key("Posx", "unit_check"),
        naming("field map Posx: a simulation mapping needs unit_check"),
    ),
    (
        "S16l",
        "a transform other than abs (SimulationHaloIndex transform neg)",
        edit_lines(("SimulationHaloIndex", "    transform: abs", "    transform: neg")),
        naming("field map SimulationHaloIndex: the only transform is abs, on an int property"),
    ),
    (
        "S16m",
        "abs on a float mapping (StellarMass transform abs)",
        insert_in_block("StellarMass", ["    transform: abs"]),
        naming("field map StellarMass: the only transform is abs, on an int property"),
    ),
    (
        "S16n",
        "a shape other than history (SFHMassDisk shape matrix)",
        edit_lines(("SFHMassDisk", "    shape: history", "    shape: matrix")),
        naming("field map SFHMassDisk: the only shape is history"),
    ),
    (
        "S16o",
        "a history entry that breaks the history form (SFHMassDisk mimic_type float64)",
        edit_lines(("SFHMassDisk", "    mimic_type: float32", "    mimic_type: float64")),
        naming(
            "field map SFHMassDisk: a history array takes kind float, sage26_type float32, "
            "mimic_type float32, source model and factor 1, and no component or transform"
        ),
    ),
    (
        "S16p",
        "SnapNum mapped as a float (kind float, both types float32)",
        edit_lines(
            ("SnapNum", "    kind: int", "    kind: float"),
            ("SnapNum", "    sage26_type: int32", "    sage26_type: float32"),
            ("SnapNum", "    mimic_type: int32", "    mimic_type: float32"),
        ),
        naming("field map: SnapNum must be mapped as an int property"),
    ),
    (
        "S16q",
        "Type mapped as a float (kind float, both types float32)",
        edit_lines(
            ("Type", "    kind: int", "    kind: float"),
            ("Type", "    sage26_type: int32", "    sage26_type: float32"),
            ("Type", "    mimic_type: int32", "    mimic_type: float32"),
        ),
        naming("field map: Type must be mapped as an int property"),
    ),
    (
        "S16r",
        "Posx with sage26_type float64",
        edit_lines(("Posx", "    sage26_type: float32", "    sage26_type: float64")),
        naming("field map: Posx must be mapped as a float property with sage26_type float32"),
    ),
    (
        "S16s",
        "an unknown key (StellarMass offset 0)",
        insert_in_block("StellarMass", ["    offset: 0"]),
        naming("field map StellarMass: unknown keys ['offset'], missing keys []"),
    ),
    (
        "S16t",
        "a missing key (StellarMass without mimic_type)",
        remove_key("StellarMass", "mimic_type"),
        naming("field map StellarMass: unknown keys [], missing keys ['mimic_type']"),
    ),
    (
        "S16u",
        "an uncompared entry with another key (GalaxyIndex kind int)",
        insert_in_block("GalaxyIndex", ["    kind: int"]),
        naming("field map GalaxyIndex: an uncompared entry takes no other key"),
    ),
    (
        "S16v",
        "a checked entry with another key (SFHMassICSDisrupt kind float)",
        insert_in_block("SFHMassICSDisrupt", ["    kind: float"]),
        naming("field map SFHMassICSDisrupt: a checked entry takes no other key"),
    ),
    (
        "S16w",
        "a component other than 0, 1 or 2 (Velx component 3)",
        edit_lines(("Velx", "    component: 0", "    component: 3")),
        naming("field map Velx: component must be 0, 1 or 2"),
    ),
    (
        "S16x",
        "a quoted value that is not a JSON string (StellarMass's mimic with no closing quote)",
        edit_lines(("StellarMass", "    mimic: StellarMass", '    mimic: "StellarMass')),
        at_line('    mimic: "StellarMass', "malformed quoted string"),
    ),
    (
        "S16y",
        "a line that is not '<key>:' (StellarMass's kind without its colon)",
        edit_lines(("StellarMass", "    kind: float", "    kind float")),
        at_line("    kind float", "expected '<key>:' (got 'kind float')"),
    ),
    (
        "S16z",
        "a top-level key other than format and fields (version: 2)",
        edit_top_line("format: 1", "format: 1\nversion: 2"),
        at_line("version: 2", "unexpected top-level key 'version'"),
    ),
    (
        "S16za",
        "a dataset line holding a value (StellarMass: float)",
        edit_top_line("  StellarMass:", "  StellarMass: float"),
        at_line("  StellarMass: float", "dataset entry 'StellarMass' must open a block"),
    ),
    (
        "S16zb",
        "a key with no value (StellarMass's factor)",
        edit_lines(("StellarMass", "    factor: 1", "    factor:")),
        at_line("    factor:", "key 'factor' has no value"),
    ),
    (
        "S16zc",
        "no entries under fields:",
        no_entries,
        naming("field_map.yaml: no 'fields' entries"),
    ),
    (
        "S16zd",
        "a kind other than float or int (StellarMass kind double)",
        edit_lines(("StellarMass", "    kind: float", "    kind: double")),
        naming("field map StellarMass: kind must be float or int"),
    ),
    (
        "S16ze",
        "a storage type other than int32, int64, float32 and float64 (StellarMass mimic_type "
        "float16)",
        edit_lines(("StellarMass", "    mimic_type: float32", "    mimic_type: float16")),
        naming(
            "field map StellarMass: mimic_type 'float16' is not one of "
            "['float32', 'float64', 'int32', 'int64']"
        ),
    ),
    (
        "S16zf",
        "a source other than model, core or simulation (StellarMass source catalogue)",
        edit_lines(("StellarMass", "    source: model", "    source: catalogue")),
        naming("field map StellarMass: source must be model, core or simulation"),
    ),
    (
        "S16zg",
        "a factor that is not a number (Mvir factor abc, with a factor_citation)",
        edit_lines(
            (
                "Mvir",
                "    factor: 1",
                '    factor: abc\n    factor_citation: "control S16zg: a factor that is not a '
                'number"',
            )
        ),
        naming("field map Mvir: factor 'abc' is not a number"),
    ),
    (
        "S16zh",
        "a factor of zero (Mvir factor 0, with a factor_citation)",
        edit_lines(
            (
                "Mvir",
                "    factor: 1",
                '    factor: 0\n    factor_citation: "control S16zh: a factor of zero"',
            )
        ),
        naming("field map Mvir: factor must be finite and non-zero"),
    ),
    (
        "S16zi",
        "a sage26 package property with a factor other than 1 (StellarMass factor 1.001, "
        "with a factor_citation)",
        edit_lines(
            (
                "StellarMass",
                "    factor: 1",
                '    factor: 1.001\n    factor_citation: "control S16zi: a model factor"',
            )
        ),
        naming("field map StellarMass: a sage26 package property takes factor 1 (rule 7)"),
    ),
    (
        "S16zj",
        "a key whose name starts with a digit (9kind, added to StellarMass)",
        insert_in_block("StellarMass", ["    9kind: float"]),
        at_line("    9kind: float", "expected '<key>:' (got '9kind: float')"),
    ),
    (
        "S16zk",
        "a factor that is not finite (Mvir factor inf, with a factor_citation)",
        edit_lines(
            (
                "Mvir",
                "    factor: 1",
                '    factor: inf\n    factor_citation: "control S16zk: an infinite factor"',
            )
        ),
        naming("field map Mvir: factor must be finite and non-zero"),
    ),
    (
        "S16zl",
        "format given twice",
        edit_top_line("format: 1", "format: 1\nformat: 1"),
        at_line("format: 1", "unexpected top-level key 'format'", occurrence=2),
    ),
    (
        "S16zm",
        "fields given twice (a second fields: after the last entry)",
        append_line("fields:"),
        at_line("fields:", "unexpected top-level key 'fields'", occurrence=2),
    ),
    (
        "S16zn",
        "fields with a value (fields: all)",
        edit_top_line("fields:", "fields: all"),
        at_line("fields: all", "unexpected top-level key 'fields'"),
    ),
    (
        "S16zo",
        "format with a value other than 1 (format: 2)",
        edit_top_line("format: 1", "format: 2"),
        naming("field_map.yaml: 'format: 1' is required"),
    ),
    (
        "S16zp",
        "a two-space line before fields: (early:)",
        edit_top_line("format: 1", "format: 1\n  early:"),
        at_line("  early:", "unexpected indentation 2"),
    ),
    (
        "S16zq",
        "a four-space line before the first dataset line (orphan: 1, directly after fields:)",
        edit_top_line("fields:", "fields:\n    orphan: 1"),
        at_line("    orphan: 1", "unexpected indentation 4"),
    ),
    (
        "S16zr",
        "a SAGE26 storage type other than the four (StellarMass sage26_type float16)",
        edit_lines(("StellarMass", "    sage26_type: float32", "    sage26_type: float16")),
        naming(
            "field map StellarMass: sage26_type 'float16' is not one of "
            "['float32', 'float64', 'int32', 'int64']"
        ),
    ),
    (
        "S16zs",
        "a Mimic type that does not suit the kind (StellarMass mimic_type int32)",
        edit_lines(("StellarMass", "    mimic_type: float32", "    mimic_type: int32")),
        naming("field map StellarMass: mimic_type int32 does not suit kind float"),
    ),
    (
        "S16zt",
        "a history entry with sage26_type float64 (SFHMassDisk)",
        edit_lines(("SFHMassDisk", "    sage26_type: float32", "    sage26_type: float64")),
        naming(HISTORY_FORM),
    ),
    (
        "S16zu",
        "a history entry with a component (SFHMassDisk component 0)",
        insert_in_block("SFHMassDisk", ["    component: 0"]),
        naming(HISTORY_FORM),
    ),
    (
        "S16zv",
        "a history entry labelled core (SFHMassDisk source core, with a unit_check)",
        edit_lines(
            (
                "SFHMassDisk",
                "    source: model",
                '    source: core\n    unit_check: "control S16zv: a history array labelled core"',
            )
        ),
        naming(HISTORY_FORM),
    ),
    (
        "S16zw",
        "an uncompared set missing one of the eight (no mergeType entry)",
        replace_block("mergeType", []),
        naming(
            "field map: the uncompared entries must be exactly %s (got %s)"
            % (list(UNCOMPARED), sorted(set(UNCOMPARED) - {"mergeType"}))
        ),
    ),
    (
        "S16zx",
        "SnapNum not mapped (no SnapNum entry)",
        replace_block("SnapNum", []),
        naming("field map: SnapNum must be mapped as an int property"),
    ),
    (
        "S16zy",
        "Posx not mapped (no Posx entry)",
        replace_block("Posx", []),
        naming("field map: Posx must be mapped as a float property with sage26_type float32"),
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


#: S19a's whole error message: rule 3's message for S15i's candidate, whose ``StellarMass``
#: is stored as float64 at every snapshot, so the comparator stops at the first, 63.
S19A_MESSAGE = (
    "candidate Snap063/Galaxies field StellarMass is stored as float64(), the field map "
    "declares float32() for StellarMass"
)


def error_eligibility_control(out, name, description, base, comparator, map_path, message):
    """One S19 control: an eligible comparator copy beside the map, on ``base``'s files at
    T1's eight snapshots, expecting ``error`` with the whole ``message`` and ``t1_eligible``
    false."""
    if base["args"]["snapshots"] is not None:
        raise AssertionError(
            "%s: %s's files are not run at T1's snapshots" % (name, base["control"])
        )
    cdir = os.path.join(out, name)
    os.makedirs(cdir)
    digest = base["args"]["reference_sha256"]
    copy = os.path.join(cdir, "compare_sage26.py")
    eligible_comparator(comparator, digest, copy)
    shutil.copyfile(map_path, os.path.join(cdir, "field_map.yaml"))
    doc = cl.expectation(
        name,
        "%s, run on %s's files" % (description, base["control"]),
        copy,
        base["args"]["reference"],
        digest,
        base["args"]["candidate"],
        partitions=base["args"]["partitions"],
        expect={
            "verdict": "error",
            "exit": 2,
            "error_matches": re.escape(message),
            "t1_eligible": False,
            "facts": [
                {
                    "label": "reference SHA-256, the copy's T1_REFERENCE_SHA256",
                    "path": ["reference", "sha256"],
                    "equals": digest,
                },
                {
                    "label": "snapshots, T1's eight",
                    "path": ["snapshots"],
                    "equals": list(cl.T1_SNAPSHOTS),
                },
            ],
        },
    )
    cl.write_expectation(cdir, doc)
    print("built %-5s %s" % (name, description))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument(
        "--out", required=True, help="directory holding the S0, S8a and S15i controls"
    )
    parser.add_argument("--comparator", required=True, help="compare_sage26.py to copy")
    args = parser.parse_args(argv)
    s0 = read_expectation(args.out, "S0")
    s8a = read_expectation(args.out, "S8a")
    s15i = read_expectation(args.out, "S15i")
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
    for name, description, alteration, expectation in REJECTIONS:
        altered = alteration(text)
        map_control(
            args.out,
            name,
            "field_map.yaml with " + description,
            s0,
            args.comparator,
            text,
            altered,
            expectation(altered),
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
    error_eligibility_control(
        args.out,
        "S19a",
        "a comparator whose T1_REFERENCE_SHA256 is S15i's reference digest, at T1's eight "
        "snapshots",
        s15i,
        args.comparator,
        map_path,
        S19A_MESSAGE,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
