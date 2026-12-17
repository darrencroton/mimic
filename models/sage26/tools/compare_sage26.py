#!/usr/bin/env python3
"""T1 parity instrument: compare a Mimic ``sage26`` run against SAGE26 galaxy by galaxy.

The reference is one SAGE26 worker file (``model_0.hdf5``: groups ``Snap_<N>`` of
one-dimensional datasets and of the two-dimensional history arrays, galaxies by L, where L
is the length of ``Header/snapshot_redshifts``; four of those arrays are *checked*, required
present and well formed but never compared, because the package writes no counterpart).
The candidate is a Mimic HDF5 run directory holding K partition files
``<basename>_<NNN>.hdf5``, each with ``Snap<NNN>/Galaxies`` compound tables, in which a
history array is a member of shape (L,). Galaxies are matched one to one per snapshot by
their position and type, every mapped property (every element of a history array) is
compared under the rules stated in this directory's README.md, and the run ends with a
numerical verdict:

    pass   every threshold holds at every compared snapshot       exit status 0
    fail   at least one threshold does not hold                   exit status 1
    error  the instrument cannot measure (no verdict tables)      exit status 2

The SAGE26-to-Mimic pairing is read from ``field_map.yaml`` beside this file. The
instrument depends only on the Python standard library, NumPy and h5py, so the field
map is written in, and parsed as, a strict YAML subset (see ``parse_field_map_text``).

The README is the specification: its numbered comparison rules are cited below as
"rule N", and its "Readings of the rules" section fixes the points the rules leave
open, cited below as "reading N".
"""

import argparse
import csv
import hashlib
import json
import math
import os
import re
import sys
import tempfile
from fractions import Fraction

try:
    import h5py
    import numpy as np
except Exception as _exc:  # noqa: BLE001 - rule 9: a missing dependency is 'error', never 'fail'
    h5py = np = None
    _IMPORT_ERROR = "%s: %s" % (type(_exc).__name__, _exc)
else:
    _IMPORT_ERROR = None

# ---------------------------------------------------------------------------
# Constants fixed by the comparison rules
# ---------------------------------------------------------------------------

#: SHA-256 of the T1 reference worker file (rule 10), the reference of record: SAGE26
#: v1.1.2 (``5523e99``) on mini-Millennium, from ``input/millennium.par`` with only its
#: paths and ``SaveFullSFH 1``, ``SaveFullMH 1``, ``SaveFullICS 1`` and ``NumOutputs -1``.
T1_REFERENCE_SHA256 = "b767692e90ac041bdfb801626c0c1760ed6f4af1f39541fbe531003810a73b31"

#: T1's eight snapshots, the default ``--snapshots`` (rule 10).
T1_SNAPSHOTS = (63, 37, 32, 27, 23, 20, 18, 16)

#: Relative tolerance of rule 6.
REL_TOL = 1e-6

#: Absolute zero band of rule 6 (r = 0) and of the M_sig cohort (rule 5).
ZERO_BAND = 1e-10

#: Rule 8 thresholds, as exact rationals.
COUNT_TOLERANCE = Fraction(1, 1000)  # |N_cand - N_ref| <= 0.001 N_ref
MATCH_MINIMUM = Fraction(999, 1000)  # M >= 0.999 N_ref and M >= 0.999 N_cand
FLOAT_GATE = Fraction(9, 10)  # >= 90% within tolerance: over M and M_sig, or over a history
#                               array's elements and its significant elements
INT_GATE = Fraction(995, 1000)  # >= 99.5% exactly equal, over M

#: The eight uncompared SAGE26 datasets (rule 7) and, where SAGE26's creation value is
#: fixed, that value.
UNCOMPARED_DATASETS = (
    "GalaxyIndex",
    "CentralGalaxyIndex",
    "SAGEHaloIndex",
    "SAGETreeIndex",
    "mergeType",
    "mergeIntoID",
    "mergeIntoSnapNum",
    "g_max",
)
CREATION_VALUES = {"mergeType": 0, "g_max": 0, "mergeIntoID": -1, "mergeIntoSnapNum": -1}

#: The four checked SAGE26 datasets (rule 7): each must be present in every compared
#: ``Snap_<N>`` as an (n, L) float32 dataset with a ``NumSnapshots`` attribute equal to L;
#: their values are never compared and no threshold is computed for them.
CHECKED_DATASETS = (
    "SFHMassICSDisrupt",
    "SFHMassICSAccrete",
    "MHMetalsICSDisrupt",
    "MHMetalsICSAccrete",
)

#: The storage type a checked dataset must have (rules 3 and 7).
CHECKED_TYPE = "float32"

#: The datasets the matching key and the snapshot check need (rules 3 and 4).
KEY_POSITION_DATASETS = ("Posx", "Posy", "Posz")

#: The field map's ``shape`` of a history array, the only shape it declares (rules 3 and 7).
HISTORY = "history"

#: The reference dataset whose length is L, a history array's second dimension (rule 3).
SNAPSHOT_REDSHIFTS = "Header/snapshot_redshifts"

#: The attribute of a reference history dataset that must equal L (rule 3).
NUM_SNAPSHOTS_ATTRIBUTE = "NumSnapshots"

EXIT_PASS, EXIT_FAIL, EXIT_ERROR = 0, 1, 2

FIELD_MAP_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "field_map.yaml")

STORAGE_TYPES = {
    "int32": ("i", 4),
    "int64": ("i", 8),
    "float32": ("f", 4),
    "float64": ("f", 8),
}


class InstrumentError(Exception):
    """The instrument cannot measure: the verdict is ``error`` (rule 9)."""


# ---------------------------------------------------------------------------
# Field map
# ---------------------------------------------------------------------------

_KEY_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_BARE_RE = re.compile(r"[A-Za-z0-9_.+\-]+")
_MAPPING_KEYS = {
    "kind",
    "mimic",
    "component",
    "source",
    "sage26_type",
    "mimic_type",
    "factor",
    "unit_check",
    "factor_citation",
    "transform",
    "shape",
}
_REQUIRED_MAPPING_KEYS = {"kind", "mimic", "source", "sage26_type", "mimic_type", "factor"}


def _parse_scalar(text, where):
    """Parse a field-map value: a double-quoted JSON string or a bare token."""
    if text.startswith('"'):
        try:
            value = json.loads(text)
        except ValueError as exc:
            raise InstrumentError("%s: malformed quoted string (%s)" % (where, exc)) from exc
        if not isinstance(value, str):
            raise InstrumentError("%s: quoted value is not a string" % where)
        return value
    if not _BARE_RE.fullmatch(text):
        raise InstrumentError(
            "%s: value %r is neither a bare token nor a quoted string" % (where, text)
        )
    return text


def parse_field_map_text(text, name="field_map.yaml"):
    """Parse the field map's strict YAML subset into ``{dataset: {key: str}}``.

    Accepted grammar (a subset of YAML, so the file is also valid YAML):
    full-line ``#`` comments and blank lines; ``format: 1`` and ``fields:`` at column
    0; one ``<Dataset>:`` per entry at column 2; ``<key>: <value>`` at column 4, the
    value a bare token ``[A-Za-z0-9_.+-]+`` or a double-quoted JSON string. Anything
    else (tabs, other indentation, inline comments, duplicate keys) is rejected, so a
    malformed map is an ``error``, never a silent misreading.
    """
    fmt = None
    fields = {}
    in_fields = False
    current = None
    for lineno, raw in enumerate(text.splitlines(), start=1):
        where = "%s:%d" % (name, lineno)
        if "\t" in raw:
            raise InstrumentError("%s: tab character" % where)
        line = raw.rstrip()
        if not line or line.lstrip().startswith("#"):
            continue
        indent = len(line) - len(line.lstrip(" "))
        body = line[indent:]
        key, sep, rest = body.partition(":")
        if not sep or not _KEY_RE.fullmatch(key):
            raise InstrumentError("%s: expected '<key>:' (got %r)" % (where, body))
        rest = rest.strip()
        if indent == 0:
            if key == "format" and fmt is None:
                fmt = _parse_scalar(rest, where)
            elif key == "fields" and not in_fields and rest == "":
                in_fields = True
            else:
                raise InstrumentError("%s: unexpected top-level key %r" % (where, key))
        elif indent == 2 and in_fields:
            if rest != "":
                raise InstrumentError("%s: dataset entry %r must open a block" % (where, key))
            if key in fields:
                raise InstrumentError("%s: duplicate entry for dataset %r" % (where, key))
            current = fields[key] = {}
        elif indent == 4 and current is not None:
            if key in current:
                raise InstrumentError("%s: duplicate key %r" % (where, key))
            if rest == "":
                raise InstrumentError("%s: key %r has no value" % (where, key))
            current[key] = _parse_scalar(rest, where)
        else:
            raise InstrumentError("%s: unexpected indentation %d" % (where, indent))
    if fmt != "1":
        raise InstrumentError("%s: 'format: 1' is required" % name)
    if not fields:
        raise InstrumentError("%s: no 'fields' entries" % name)
    return fields


def validate_field_map(raw):
    """Check the parsed map against rules 3, 4, 6 and 7 and return typed entries.

    Each returned entry is a dict: ``{"uncompared": reason}``, ``{"checked": reason}`` or
    ``{"kind", "mimic", "component" (int or None), "source", "sage26_type", "mimic_type",
    "factor" (float), "transform" (str or None), "shape" ("history" or None)}``.
    """
    entries = {}
    for ds, e in raw.items():
        if "uncompared" in e:
            if set(e) != {"uncompared"}:
                raise InstrumentError("field map %s: an uncompared entry takes no other key" % ds)
            entries[ds] = {"uncompared": e["uncompared"]}
            continue
        if "checked" in e:
            if set(e) != {"checked"}:
                raise InstrumentError("field map %s: a checked entry takes no other key" % ds)
            entries[ds] = {"checked": e["checked"]}
            continue
        unknown = set(e) - _MAPPING_KEYS
        missing = _REQUIRED_MAPPING_KEYS - set(e)
        if unknown or missing:
            raise InstrumentError(
                "field map %s: unknown keys %s, missing keys %s"
                % (ds, sorted(unknown), sorted(missing))
            )
        kind = e["kind"]
        if kind not in ("float", "int"):
            raise InstrumentError("field map %s: kind must be float or int" % ds)
        for side in ("sage26_type", "mimic_type"):
            if e[side] not in STORAGE_TYPES:
                raise InstrumentError(
                    "field map %s: %s %r is not one of %s"
                    % (ds, side, e[side], sorted(STORAGE_TYPES))
                )
            if STORAGE_TYPES[e[side]][0] != kind[0]:
                # Rule 3: no integer is converted to or from a float.
                raise InstrumentError(
                    "field map %s: %s %s does not suit kind %s" % (ds, side, e[side], kind)
                )
        component = None
        if "component" in e:
            if e["component"] not in ("0", "1", "2"):
                raise InstrumentError("field map %s: component must be 0, 1 or 2" % ds)
            component = int(e["component"])
        if e["source"] not in ("model", "core", "simulation"):
            raise InstrumentError("field map %s: source must be model, core or simulation" % ds)
        try:
            factor = float(e["factor"])
        except ValueError:
            raise InstrumentError(
                "field map %s: factor %r is not a number" % (ds, e["factor"])
            ) from None
        if not math.isfinite(factor) or factor == 0.0:
            raise InstrumentError("field map %s: factor must be finite and non-zero" % ds)
        if kind == "int" and e["factor"] != "1":
            raise InstrumentError("field map %s: an integer property takes factor 1" % ds)
        if e["source"] == "model" and factor != 1.0:
            raise InstrumentError(
                "field map %s: a sage26 package property takes factor 1 (rule 7)" % ds
            )
        if factor != 1.0 and not e.get("factor_citation"):
            raise InstrumentError("field map %s: a factor other than 1 needs factor_citation" % ds)
        if e["source"] in ("core", "simulation") and not e.get("unit_check"):
            raise InstrumentError("field map %s: a %s mapping needs unit_check" % (ds, e["source"]))
        transform = e.get("transform")
        if transform is not None and (transform != "abs" or kind != "int"):
            raise InstrumentError(
                "field map %s: the only transform is abs, on an int property" % ds
            )
        shape = e.get("shape")
        if shape is not None:
            if shape != HISTORY:
                raise InstrumentError("field map %s: the only shape is %s" % (ds, HISTORY))
            history_form = (
                kind == "float"
                and e["sage26_type"] == "float32"
                and e["mimic_type"] == "float32"
                and component is None
                and transform is None
                and e["source"] == "model"
                and factor == 1.0
            )
            if not history_form:
                # Rule 7: a history array is a float32 package property compared at factor 1.
                raise InstrumentError(
                    "field map %s: a history array takes kind float, sage26_type float32, "
                    "mimic_type float32, source model and factor 1, and no component or "
                    "transform (rule 7)" % ds
                )
        entries[ds] = {
            "kind": kind,
            "mimic": e["mimic"],
            "component": component,
            "source": e["source"],
            "sage26_type": e["sage26_type"],
            "mimic_type": e["mimic_type"],
            "factor": factor,
            "transform": transform,
            "shape": shape,
        }

    uncompared = {ds for ds, e in entries.items() if "uncompared" in e}
    if uncompared != set(UNCOMPARED_DATASETS):
        raise InstrumentError(
            "field map: the uncompared entries must be exactly %s (got %s)"
            % (list(UNCOMPARED_DATASETS), sorted(uncompared))
        )
    checked = {ds for ds, e in entries.items() if "checked" in e}
    if checked != set(CHECKED_DATASETS):
        raise InstrumentError(
            "field map: the checked entries must be exactly %s (missing %s, unexpected %s)"
            % (
                list(CHECKED_DATASETS),
                sorted(set(CHECKED_DATASETS) - checked),
                sorted(checked - set(CHECKED_DATASETS)),
            )
        )
    for ds, kind in (("SnapNum", "int"), ("Type", "int")):
        if ds not in entries or entries[ds].get("kind") != kind:
            raise InstrumentError("field map: %s must be mapped as an %s property" % (ds, kind))
    for ds in KEY_POSITION_DATASETS:
        e = entries.get(ds)
        if e is None or e.get("kind") != "float" or e.get("sage26_type") != "float32":
            # Reading 6: the key never narrows a stored value.
            raise InstrumentError(
                "field map: %s must be mapped as a float property with sage26_type float32" % ds
            )
    return entries


def is_compared(entry):
    """True for a mapping: an entry neither uncompared nor checked (rule 7)."""
    return "uncompared" not in entry and "checked" not in entry


def load_field_map(path=FIELD_MAP_PATH):
    """Read, parse and validate the field map; return ``(entries, sha256)``."""
    try:
        with open(path, "rb") as fh:
            data = fh.read()
    except OSError as exc:
        raise InstrumentError("cannot read field map %s: %s" % (path, exc)) from exc
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise InstrumentError("field map %s is not UTF-8: %s" % (path, exc)) from exc
    entries = validate_field_map(parse_field_map_text(text, os.path.basename(path)))
    return entries, hashlib.sha256(data).hexdigest()


# ---------------------------------------------------------------------------
# Inputs
# ---------------------------------------------------------------------------


def sha256_file(path):
    """SHA-256 of a file, streamed."""
    digest = hashlib.sha256()
    try:
        with open(path, "rb") as fh:
            for block in iter(lambda: fh.read(1 << 22), b""):
                digest.update(block)
    except OSError as exc:
        raise InstrumentError("cannot read %s: %s" % (path, exc)) from exc
    return digest.hexdigest()


def candidate_partition_files(directory, basename, partitions):
    """Rule 2: exactly ``<basename>_000.hdf5`` ... ``<basename>_<K-1>.hdf5``, nothing else."""
    try:
        names = os.listdir(directory)
    except OSError as exc:
        raise InstrumentError("cannot list candidate directory %s: %s" % (directory, exc)) from exc
    pattern = re.compile(re.escape(basename) + r"_.*\.hdf5")
    present = {n for n in names if pattern.fullmatch(n)}
    expected = ["%s_%03d.hdf5" % (basename, i) for i in range(partitions)]
    missing = [n for n in expected if n not in present]
    extra = sorted(present - set(expected))
    if missing or extra:
        raise InstrumentError(
            "candidate directory %s must hold exactly %s ... %s: missing %s, unexpected %s"
            % (directory, expected[0], expected[-1], missing, extra)
        )
    paths = [os.path.join(directory, n) for n in expected]
    for p in paths:
        if not os.path.isfile(p):
            raise InstrumentError("candidate partition %s is not a regular file" % p)
    return paths


def _type_matches(dtype, declared):
    """Reading 5: a storage type is its numeric kind and width; byte order is free."""
    kind, width = STORAGE_TYPES[declared]
    return dtype.kind == kind and dtype.itemsize == width


def _signed_int64(values):
    """Rule 3: widen a signed integer array losslessly to int64."""
    if values.dtype.kind != "i":
        raise InstrumentError("internal: %s is not a signed integer type" % values.dtype)
    return values.astype(np.int64)


def history_length(ref):
    """Rule 3: L, the length of the reference's ``Header/snapshot_redshifts``."""
    if SNAPSHOT_REDSHIFTS not in ref:
        raise InstrumentError(
            "reference has no %s, whose length L is a history array's (rule 3)" % SNAPSHOT_REDSHIFTS
        )
    obj = ref[SNAPSHOT_REDSHIFTS]
    if not isinstance(obj, h5py.Dataset) or obj.ndim != 1:
        raise InstrumentError("reference %s is not a one-dimensional dataset" % SNAPSHOT_REDSHIFTS)
    return int(obj.shape[0])


def _check_num_snapshots(obj, where, length):
    """Rule 3 and reading 11: a history dataset's ``NumSnapshots`` attribute equals L."""
    if NUM_SNAPSHOTS_ATTRIBUTE not in obj.attrs:
        raise InstrumentError(
            "reference %s has no %s attribute (rule 3)" % (where, NUM_SNAPSHOTS_ATTRIBUTE)
        )
    value = np.asarray(obj.attrs[NUM_SNAPSHOTS_ATTRIBUTE])
    if value.size != 1 or value.dtype.kind not in "iu" or int(value.reshape(-1)[0]) != length:
        raise InstrumentError(
            "reference %s has %s attribute %s, not L = %d (rule 3)"
            % (where, NUM_SNAPSHOTS_ATTRIBUTE, value.tolist(), length)
        )


def _check_checked(obj, where, n, length):
    """Rules 3 and 7: a checked dataset is (n, L), float32, with ``NumSnapshots`` = L.

    Returns what rule 11 reports for it: its row count, width and storage type. Its
    values are not read.
    """
    if obj.ndim != 2 or obj.shape[1] != length:
        raise InstrumentError(
            "reference %s has shape %s; the field map declares it a checked dataset, of shape "
            "(n, L) with L = %d (rules 3 and 7)" % (where, obj.shape, length)
        )
    if obj.shape[0] != n:
        raise InstrumentError(
            "reference %s, a checked dataset, has %d rows, not the group's galaxy count "
            "n = %d (rule 3)" % (where, obj.shape[0], n)
        )
    if not _type_matches(obj.dtype, CHECKED_TYPE):
        raise InstrumentError(
            "reference %s, a checked dataset, is stored as %s, not %s (rules 3 and 7)"
            % (where, obj.dtype, CHECKED_TYPE)
        )
    _check_num_snapshots(obj, where, length)
    return {
        "rows": int(obj.shape[0]),
        "width": int(obj.shape[1]),
        "storage_type": obj.dtype.newbyteorder("=").name,
    }


def read_reference_snapshot(ref, snap, fmap):
    """Read and check ``Snap_<N>`` (rules 3, 7 and 9); return ``(data, checked)``.

    ``data`` maps every mapped and uncompared dataset to its array: a one-dimensional
    dataset as an array of length n, a history array (a mapping the field map declares
    ``shape: history``) as a float array of shape (n, L), L being the length of the
    reference's ``Header/snapshot_redshifts``; every array is in native byte order.
    ``checked`` maps every checked dataset to its row count, width and storage type
    (rule 11); a checked dataset's values are never read.
    """
    group_name = "Snap_%d" % snap
    if group_name not in ref:
        raise InstrumentError("reference has no group %s" % group_name)
    group = ref[group_name]
    if not isinstance(group, h5py.Group):
        raise InstrumentError("reference %s is not a group" % group_name)
    history_len = history_length(ref)
    names = list(group.keys())
    unmapped = sorted(set(names) - set(fmap))
    if unmapped:
        raise InstrumentError(
            "reference %s datasets with no field-map entry: %s" % (group_name, unmapped)
        )
    absent = sorted(set(fmap) - set(names))
    if absent:
        raise InstrumentError(
            "field-map datasets absent from reference %s: %s" % (group_name, absent)
        )
    data = {}
    checked_objects = {}
    length = None
    for name in names:
        obj = group[name]
        where = "%s/%s" % (group_name, name)
        if not isinstance(obj, h5py.Dataset):
            raise InstrumentError("reference %s is not a dataset" % where)
        e = fmap[name]
        if "checked" in e:
            # Checked against n below, once every other dataset has fixed n.
            checked_objects[name] = (obj, where)
            continue
        if e.get("shape") == HISTORY:
            if obj.ndim != 2 or obj.shape[1] != history_len:
                raise InstrumentError(
                    "reference %s has shape %s; the field map declares a history array, "
                    "of shape (n, L) with L = %d (rule 3)" % (where, obj.shape, history_len)
                )
            _check_num_snapshots(obj, where, history_len)
        elif obj.ndim != 1:
            raise InstrumentError(
                "reference %s has shape %s: it is not one-dimensional, and the field map does "
                "not declare it a history array (rules 3 and 7)" % (where, obj.shape)
            )
        if length is None:
            length = obj.shape[0]
        elif obj.shape[0] != length:
            raise InstrumentError(
                "reference %s/%s has length %d, not %d" % (group_name, name, obj.shape[0], length)
            )
        if obj.dtype.kind not in "iuf":
            raise InstrumentError(
                "reference %s/%s has non-numeric type %s" % (group_name, name, obj.dtype)
            )
        if is_compared(e) and not _type_matches(obj.dtype, e["sage26_type"]):
            raise InstrumentError(
                "reference %s/%s is stored as %s, the field map declares %s"
                % (group_name, name, obj.dtype, e["sage26_type"])
            )
        arr = obj[()]
        data[name] = arr.astype(arr.dtype.newbyteorder("="))
    if length is None:
        raise InstrumentError("reference %s holds no dataset but checked ones" % group_name)
    checked = {
        name: _check_checked(obj, where, length, history_len)
        for name, (obj, where) in checked_objects.items()
    }
    return data, checked


def read_candidate_snapshot(handles, snap, fmap):
    """Read and check ``Snap<NNN>/Galaxies`` across all partitions (rules 2, 3 and 9).

    Returns ``{mimic_property: array}`` for every mapped Mimic property, concatenated
    over the partitions in partition order (the row order carries no meaning): of length
    n for a scalar member, of shape (n, 3) for a vector, and for a history array (a
    member of shape (L,)) a float array of shape (n, L). This reader does not know the
    reference's L; ``compare_snapshot`` checks that the two sides' L agree (rule 3).
    """
    table_name = "Snap%03d/Galaxies" % snap
    layout = None
    tables = []
    for path, handle in handles:
        if table_name not in handle:
            raise InstrumentError("candidate %s has no %s table" % (path, table_name))
        table = handle[table_name]
        if not isinstance(table, h5py.Dataset) or table.dtype.names is None or table.ndim != 1:
            raise InstrumentError(
                "candidate %s %s is not a one-dimensional compound table" % (path, table_name)
            )
        this = [
            (
                n,
                table.dtype.fields[n][0].base.kind,
                table.dtype.fields[n][0].base.itemsize,
                table.dtype.fields[n][0].shape,
            )
            for n in table.dtype.names
        ]
        if layout is None:
            layout = this
        elif this != layout:
            raise InstrumentError(
                "candidate %s %s: compound field names, types or shapes differ from the first partition"
                % (path, table_name)
            )
        tables.append(table)

    needed = {}
    for ds, e in fmap.items():
        if not is_compared(e):
            continue
        prop = e["mimic"]
        if prop not in tables[0].dtype.names:
            raise InstrumentError(
                "field-map property %s (for %s) absent from candidate %s" % (prop, ds, table_name)
            )
        sub = tables[0].dtype.fields[prop][0]
        if e.get("shape") == HISTORY:
            shape_ok, want_shape = len(sub.shape) == 1, "(L,)"
        else:
            want = (3,) if e["component"] is not None else ()
            shape_ok, want_shape = sub.shape == want, str(want)
        if not shape_ok or not _type_matches(sub.base, e["mimic_type"]):
            raise InstrumentError(
                "candidate %s field %s is stored as %s%s, the field map declares %s%s for %s"
                % (table_name, prop, sub.base, sub.shape, e["mimic_type"], want_shape, ds)
            )
        needed[prop] = sub

    columns = {prop: [] for prop in needed}
    for table in tables:
        rows = table[()]
        for prop in needed:
            col = rows[prop]
            columns[prop].append(col.astype(col.dtype.newbyteorder("=")))
    out = {}
    for prop, sub in needed.items():
        parts = columns[prop]
        if parts:
            out[prop] = np.concatenate(parts, axis=0)
        else:
            out[prop] = np.zeros((0,) + sub.shape, dtype=sub.base.newbyteorder("="))
    return out


# ---------------------------------------------------------------------------
# Rule 6 arithmetic
# ---------------------------------------------------------------------------


def candidate_values(cand, entry):
    """Mimic values for one mapped dataset, widened to float64 or int64 (rules 3 and 6).

    For a float: returns ``(m, m_unrounded)`` where ``m_unrounded`` is stored x factor
    in float64 and ``m`` is that rounded (nearest-even) to the SAGE26 dataset's precision
    and widened back. For an int: returns ``(m, None)``, the int64 widening, or its
    absolute value when the map declares ``transform: abs``.
    """
    values = cand[entry["mimic"]]
    if entry["component"] is not None:
        values = values[:, entry["component"]]
    if entry["kind"] == "int":
        widened = _signed_int64(values)
        return (np.abs(widened) if entry.get("transform") == "abs" else widened), None
    with np.errstate(all="ignore"):
        unrounded = values.astype(np.float64) * np.float64(entry["factor"])
        if STORAGE_TYPES[entry["sage26_type"]][1] == 4:
            rounded = unrounded.astype(np.float32).astype(np.float64)
        else:
            rounded = unrounded.copy()
    return rounded, unrounded


def within_tolerance(r, m):
    """Rule 6: the boolean within-tolerance mask for float64 arrays r and m."""
    with np.errstate(all="ignore"):
        both_nan = np.isnan(r) & np.isnan(m)
        same_inf = np.isinf(r) & np.isinf(m) & (r == m)
        zero_ref = (r == 0) & (np.abs(m) <= ZERO_BAND)
        finite_rel = (
            np.isfinite(r) & (r != 0) & np.isfinite(m) & (np.abs(m - r) <= REL_TOL * np.abs(r))
        )
    return both_nan | same_inf | zero_ref | finite_rel


def significant(r, m):
    """Rule 5: the M_sig cohort, pairs outside the zero band or with a non-finite value."""
    with np.errstate(all="ignore"):
        return (np.abs(r) > ZERO_BAND) | (np.abs(m) > ZERO_BAND) | ~np.isfinite(r) | ~np.isfinite(m)


def _zero_normalised_bits(values, dtype):
    """Bit patterns of ``values`` at ``dtype`` with -0.0 read as +0.0 (NaN bits kept)."""
    v = values.astype(dtype)
    v = np.where(v == 0, dtype.type(0), v)
    return v.view(np.uint32 if dtype.itemsize == 4 else np.uint64)


def bit_identical(r_stored, m, sage26_type):
    """Rule 6: equal bit patterns at SAGE26's stored precision after -0.0 normalisation."""
    dtype = np.dtype(sage26_type)
    with np.errstate(all="ignore"):
        return _zero_normalised_bits(r_stored, dtype) == _zero_normalised_bits(m, dtype)


def _stat(values):
    """Median and 99th percentile (NumPy's default linear interpolation; reading 3)."""
    if values.size == 0:
        return None, None
    return float(np.median(values)), float(np.percentile(values, 99))


def _difference_statistics(r, m):
    """Rule 11 and reading 1: the ungated difference statistics of float64 arrays r and m.

    Returns ``(relative_difference, abs_candidate_where_reference_zero)``, the two JSON
    blocks, over every pair (or, for a history array, every element) of r and m.
    """
    with np.errstate(all="ignore"):
        rel_set = np.isfinite(r) & (r != 0) & np.isfinite(m)
        rel = np.abs(m[rel_set] - r[rel_set]) / np.abs(r[rel_set])
        zero_set = (r == 0) & np.isfinite(m)
        zero_abs = np.abs(m[zero_set])
    rel_med, rel_p99 = _stat(rel)
    zero_med, zero_p99 = _stat(zero_abs)
    relative = {"pairs": int(rel_set.sum()), "median": rel_med, "p99": rel_p99}
    zero = {
        "pairs": int(zero_set.sum()),
        "pairs_nonfinite_candidate": int(((r == 0) & ~np.isfinite(m)).sum()),
        "median": zero_med,
        "p99": zero_p99,
    }
    return relative, zero


# ---------------------------------------------------------------------------
# Matching (rule 4)
# ---------------------------------------------------------------------------


def _key_side(positions, types):
    """Return (keys Nx4 int64, finite mask) for one side: float32 bits of x, y, z and Type."""
    finite = np.ones(types.shape[0], dtype=bool)
    cols = []
    for p in positions:
        p32 = p.astype(np.float32)
        finite &= np.isfinite(p32)
        cols.append(_zero_normalised_bits(p32, np.dtype(np.float32)).astype(np.int64))
    cols.append(types.astype(np.int64))
    keys = np.stack(cols, axis=1) if types.shape[0] else np.zeros((0, 4), dtype=np.int64)
    return keys, finite


def _unique_rows(keys, mask):
    """Indices (into keys) of rows inside ``mask`` whose key occurs once among them."""
    idx = np.nonzero(mask)[0]
    if idx.size == 0:
        return idx, 0
    _, inverse, counts = np.unique(keys[idx], axis=0, return_inverse=True, return_counts=True)
    inverse = inverse.reshape(-1)
    single = counts[inverse] == 1
    return idx[single], int((~single).sum())


def match_galaxies(ref_pos, ref_type, cand_pos, cand_type):
    """Match galaxies one to one by (Posx, Posy, Posz, Type) (rule 4).

    Positions are float32-valued float64 arrays as rule 6 treats each side. Returns
    ``(ref_index, cand_index, side_counts)`` with the pairs sorted by reference row.
    """
    rkeys, rfinite = _key_side(ref_pos, ref_type)
    ckeys, cfinite = _key_side(cand_pos, cand_type)
    rsingle, rdup = _unique_rows(rkeys, rfinite)
    csingle, cdup = _unique_rows(ckeys, cfinite)
    nr = rsingle.size
    if nr and csingle.size:
        both = np.concatenate([rkeys[rsingle], ckeys[csingle]], axis=0)
        _, inverse, counts = np.unique(both, axis=0, return_inverse=True, return_counts=True)
        inverse = inverse.reshape(-1)
        ref_of = np.full(counts.size, -1, dtype=np.int64)
        cand_of = np.full(counts.size, -1, dtype=np.int64)
        ref_of[inverse[:nr]] = rsingle
        cand_of[inverse[nr:]] = csingle
        paired = (ref_of >= 0) & (cand_of >= 0)
        ref_index, cand_index = ref_of[paired], cand_of[paired]
        order = np.argsort(ref_index, kind="stable")
        ref_index, cand_index = ref_index[order], cand_index[order]
    else:
        ref_index = cand_index = np.zeros(0, dtype=np.int64)
    m = ref_index.size
    sides = {
        "reference": {
            "nonfinite_position": int((~rfinite).sum()),
            "duplicate_key": rdup,
            "unmatched": int(ref_type.shape[0] - m),
        },
        "candidate": {
            "nonfinite_position": int((~cfinite).sum()),
            "duplicate_key": cdup,
            "unmatched": int(cand_type.shape[0] - m),
        },
    }
    return ref_index, cand_index, sides


# ---------------------------------------------------------------------------
# Per-snapshot comparison
# ---------------------------------------------------------------------------


def _at_least(count, denominator, fraction):
    """Exact rational test count >= fraction x denominator (rule 8)."""
    return count * fraction.denominator >= fraction.numerator * denominator


def _fraction(count, denominator):
    return None if denominator == 0 else count / denominator


def _scalar(value):
    """A JSON-safe number: non-finite floats become "nan", "inf", "-inf" (rule 11)."""
    if isinstance(value, int) or (np is not None and isinstance(value, np.integer)):
        return int(value)
    value = float(value)
    if math.isnan(value):
        return "nan"
    if math.isinf(value):
        return "inf" if value > 0 else "-inf"
    return value


def _check_snapnum(values, snap, side):
    bad = int((values != snap).sum())
    if bad:
        raise InstrumentError(
            "%s Snap %d: %d rows carry another SnapNum (snapshot mix-up)" % (side, snap, bad)
        )


def _check_history_lengths(snap, ref, cand, fmap):
    """Rule 3: every history array's L is the same on the two sides."""
    for ds, e in fmap.items():
        if e.get("shape") != HISTORY:
            continue
        ref_len = int(ref[ds].shape[1])
        cand_len = int(cand[e["mimic"]].shape[1])
        if cand_len != ref_len:
            raise InstrumentError(
                "Snap %d: candidate %s (for %s) has %d elements per galaxy, the reference's "
                "L is %d (rule 3)" % (snap, e["mimic"], ds, cand_len, ref_len)
            )


def _compare_history(ds, e, r_stored, m, m_unrounded, threshold):
    """The *History arrays* paragraph: compare one history array element by element.

    ``r_stored`` is the SAGE26 dataset at the M matched pairs, shape (M, L), as stored;
    ``m`` and ``m_unrounded`` are the Mimic values of rule 6 at the same pairs. Records the
    two element gates through ``threshold`` and returns ``(property, outlier_block)``,
    where the outlier block lists every element outside tolerance, row by row and, within
    a row, by index k.
    """
    r = r_stored.astype(np.float64)
    within = within_tolerance(r, m)
    sig = significant(r, m)
    n_elements = int(within.size)
    n_within = int(within.sum())
    n_sig = int(sig.sum())
    n_within_sig = int((within & sig).sum())
    ok_elements = _at_least(n_within, n_elements, FLOAT_GATE)
    ok_sig = n_sig == 0 or _at_least(n_within_sig, n_sig, FLOAT_GATE)
    threshold("float:%s:over_elements" % ds, ok_elements, within=n_within, denominator=n_elements)
    threshold("float:%s:over_elements_sig" % ds, ok_sig, within=n_within_sig, denominator=n_sig)
    n_bits = int(bit_identical(r_stored, m, e["sage26_type"]).sum())
    relative, zero = _difference_statistics(r, m)
    prop = {
        "kind": "float",
        "shape": HISTORY,
        "mimic": e["mimic"],
        "length": int(r.shape[1]),
        "elements": n_elements,
        "within_tolerance": n_within,
        "within_tolerance_fraction": _fraction(n_within, n_elements),
        "M_sig": n_sig,
        "within_tolerance_sig": n_within_sig,
        "within_tolerance_sig_fraction": _fraction(n_within_sig, n_sig),
        "bit_identical": n_bits,
        "bit_identical_fraction": _fraction(n_bits, n_elements),
        "relative_difference": relative,
        "abs_candidate_where_reference_zero": zero,
        "galaxies_within_tolerance": int(within.all(axis=1).sum()),
        "outside_tolerance_by_index": [int(c) for c in (~within).sum(axis=0)],
        "passed_over_elements": ok_elements,
        "passed_over_elements_sig": ok_sig,
        "passed": ok_elements and ok_sig,
    }
    if STORAGE_TYPES[e["mimic_type"]][1] > STORAGE_TYPES[e["sage26_type"]][1]:
        n_unr = int(within_tolerance(r, m_unrounded).sum())
        prop["within_tolerance_unrounded"] = n_unr
        prop["within_tolerance_unrounded_fraction"] = _fraction(n_unr, n_elements)
    rows, columns = np.nonzero(~within)
    return prop, (rows, columns, r[rows, columns], m[rows, columns])


def compare_snapshot(snap, ref, cand, fmap, checked):
    """Compare one snapshot (rules 3 to 8, 11 and the *History arrays* paragraph).

    ``checked`` is the reference reader's report of the checked datasets, which the table
    carries as it is (rule 11): they are never compared and no threshold is computed for
    them. Returns ``(table, outlier_blocks)``; each outlier block is ``(dataset, kind,
    reference rows, indices, r, m)``, with ``indices`` the history index k of each row, or
    None for a scalar property.
    """
    _check_history_lengths(snap, ref, cand, fmap)
    n_ref = int(ref["SnapNum"].shape[0])
    sn = fmap["SnapNum"]
    cand_snapnum, _ = candidate_values(cand, sn)
    n_cand = int(cand_snapnum.shape[0])
    _check_snapnum(_signed_int64(ref["SnapNum"]), snap, "reference")
    _check_snapnum(cand_snapnum, snap, "candidate")

    ref_pos = [ref[d].astype(np.float64) for d in KEY_POSITION_DATASETS]
    cand_pos = [candidate_values(cand, fmap[d])[0] for d in KEY_POSITION_DATASETS]
    ref_type = _signed_int64(ref["Type"])
    cand_type = candidate_values(cand, fmap["Type"])[0]
    ri, ci, sides = match_galaxies(ref_pos, ref_type, cand_pos, cand_type)
    m_pairs = int(ri.size)
    if m_pairs == 0:
        raise InstrumentError("Snap %d: no galaxy matched (M = 0)" % snap)

    thresholds = []

    def threshold(name, ok, **detail):
        thresholds.append(dict(name=name, passed=bool(ok), **detail))

    diff = abs(n_cand - n_ref)
    threshold(
        "count",
        diff * COUNT_TOLERANCE.denominator <= COUNT_TOLERANCE.numerator * n_ref,
        n_ref=n_ref,
        n_cand=n_cand,
    )
    threshold(
        "matching_vs_n_ref",
        _at_least(m_pairs, n_ref, MATCH_MINIMUM),
        matched=m_pairs,
        denominator=n_ref,
    )
    threshold(
        "matching_vs_n_cand",
        _at_least(m_pairs, n_cand, MATCH_MINIMUM),
        matched=m_pairs,
        denominator=n_cand,
    )

    properties = {}
    outliers = []
    for ds, e in fmap.items():
        if not is_compared(e):
            continue
        r_stored = ref[ds][ri]
        m_all, m_unrounded_all = candidate_values(cand, e)
        m = m_all[ci]
        if e.get("shape") == HISTORY:
            properties[ds], (rows, columns, r_out, m_out) = _compare_history(
                ds, e, r_stored, m, m_unrounded_all[ci], threshold
            )
            if rows.size:
                outliers.append((ds, "float", ri[rows], columns, r_out, m_out))
            continue
        if e["kind"] == "int":
            r = _signed_int64(r_stored)
            equal = r == m
            n_equal = int(equal.sum())
            ok = _at_least(n_equal, m_pairs, INT_GATE)
            threshold("int:%s" % ds, ok, equal=n_equal, denominator=m_pairs)
            properties[ds] = {
                "kind": "int",
                "mimic": e["mimic"],
                "exact_equal": n_equal,
                "exact_equal_fraction": _fraction(n_equal, m_pairs),
                "bit_identical": n_equal,
                "bit_identical_fraction": _fraction(n_equal, m_pairs),
                "passed": ok,
            }
            bad = np.nonzero(~equal)[0]
        else:
            r = r_stored.astype(np.float64)
            within = within_tolerance(r, m)
            sig = significant(r, m)
            n_within = int(within.sum())
            m_sig = int(sig.sum())
            n_within_sig = int((within & sig).sum())
            ok_m = _at_least(n_within, m_pairs, FLOAT_GATE)
            ok_sig = m_sig == 0 or _at_least(n_within_sig, m_sig, FLOAT_GATE)
            threshold("float:%s:over_M" % ds, ok_m, within=n_within, denominator=m_pairs)
            threshold("float:%s:over_M_sig" % ds, ok_sig, within=n_within_sig, denominator=m_sig)
            n_bits = int(bit_identical(r_stored, m, e["sage26_type"]).sum())
            relative, zero = _difference_statistics(r, m)
            prop = {
                "kind": "float",
                "mimic": e["mimic"],
                "component": e["component"],
                "within_tolerance": n_within,
                "within_tolerance_fraction": _fraction(n_within, m_pairs),
                "M_sig": m_sig,
                "within_tolerance_sig": n_within_sig,
                "within_tolerance_sig_fraction": _fraction(n_within_sig, m_sig),
                "bit_identical": n_bits,
                "bit_identical_fraction": _fraction(n_bits, m_pairs),
                "relative_difference": relative,
                "abs_candidate_where_reference_zero": zero,
                "passed_over_M": ok_m,
                "passed_over_M_sig": ok_sig,
                "passed": ok_m and ok_sig,
            }
            if STORAGE_TYPES[e["mimic_type"]][1] > STORAGE_TYPES[e["sage26_type"]][1]:
                n_unr = int(within_tolerance(r, m_unrounded_all[ci]).sum())
                prop["within_tolerance_unrounded"] = n_unr
                prop["within_tolerance_unrounded_fraction"] = _fraction(n_unr, m_pairs)
            properties[ds] = prop
            bad = np.nonzero(~within)[0]
        if bad.size:
            outliers.append((ds, e["kind"], ri[bad], None, r[bad], m[bad]))

    uncompared = {}
    for ds in UNCOMPARED_DATASETS:
        v = ref[ds]
        summary = {
            "nonzero": int((v != 0).sum()),
            "min": _scalar(v.min()) if v.size else None,
            "max": _scalar(v.max()) if v.size else None,
        }
        if ds in CREATION_VALUES:
            summary["creation_value"] = CREATION_VALUES[ds]
            summary["differ_from_creation"] = int((v != CREATION_VALUES[ds]).sum())
        uncompared[ds] = summary

    table = {
        "snapshot": snap,
        "n_ref": n_ref,
        "n_cand": n_cand,
        "matched": m_pairs,
        "sides": sides,
        "thresholds": thresholds,
        "failed_thresholds": [t["name"] for t in thresholds if not t["passed"]],
        "passed": all(t["passed"] for t in thresholds),
        "properties": properties,
        "uncompared": uncompared,
        "checked": {ds: dict(checked[ds]) for ds in CHECKED_DATASETS},
    }
    return table, outliers


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------


def _json_safe(obj):
    if isinstance(obj, dict):
        return {k: _json_safe(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_json_safe(v) for v in obj]
    if isinstance(obj, bool) or (np is not None and isinstance(obj, np.bool_)):
        return bool(obj)
    if obj is None or isinstance(obj, str):
        return obj
    return _scalar(obj)


def write_json(path, document):
    """Write the JSON report atomically: a temporary file beside ``path``, then a rename,
    so a failed write never leaves a partial JSON (the temporary file is removed)."""
    text = json.dumps(_json_safe(document), indent=1, allow_nan=False) + "\n"
    tmp = _temporary_beside(path)
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(tmp, path)
        tmp = None
    finally:
        _discard(tmp)


def _csv_number(value):
    if isinstance(value, (int, np.integer)):
        return str(int(value))
    value = float(value)
    if math.isnan(value):
        return "nan"
    if math.isinf(value):
        return "inf" if value > 0 else "-inf"
    return repr(value)


#: The outliers CSV's columns (rule 11, reading 2 and the *History arrays* paragraph).
OUTLIER_COLUMNS = (
    "snapshot",
    "Type",
    "Posx",
    "Posy",
    "Posz",
    "SimulationHaloIndex",
    "property",
    "index",
    "kind",
    "r",
    "m",
)


def write_outlier_rows(writer, snap, ref, block):
    """Rule 11 and reading 2: one row per matched pair and property outside tolerance.

    For a history array, one row per element outside tolerance, its index k in the
    ``index`` column, which is empty for a scalar property. Writes one snapshot's rows as
    soon as it is compared, so the run holds one snapshot's reference and candidate arrays
    at a time, never the whole run's.
    """
    for ds, kind, rows, indices, r, m in block:
        typ = ref["Type"][rows]
        px, py, pz = (ref[d][rows] for d in KEY_POSITION_DATASETS)
        shi = ref["SimulationHaloIndex"][rows]
        for i in range(rows.size):
            writer.writerow(
                [
                    snap,
                    int(typ[i]),
                    _csv_number(px[i]),
                    _csv_number(py[i]),
                    _csv_number(pz[i]),
                    int(shi[i]),
                    ds,
                    "" if indices is None else int(indices[i]),
                    kind,
                    _csv_number(r[i]),
                    _csv_number(m[i]),
                ]
            )


def _print_table(tables):
    print(
        "%5s %8s %8s %8s %7s  %s" % ("snap", "N_ref", "N_cand", "M", "result", "failed thresholds")
    )
    for t in tables:
        failed = t["failed_thresholds"]
        shown = ", ".join(failed[:6]) + (
            " ... (+%d)" % (len(failed) - 6) if len(failed) > 6 else ""
        )
        print(
            "%5d %8d %8d %8d %7s  %s"
            % (
                t["snapshot"],
                t["n_ref"],
                t["n_cand"],
                t["matched"],
                "pass" if t["passed"] else "fail",
                shown,
            )
        )


# ---------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------


def _snapshot_list(text):
    try:
        snaps = [int(s) for s in text.split(",")]
    except ValueError:
        raise argparse.ArgumentTypeError("snapshots must be comma-separated integers") from None
    if any(s < 0 for s in snaps) or len(set(snaps)) != len(snaps):
        raise argparse.ArgumentTypeError("snapshots must be distinct non-negative integers")
    return snaps


def _positive_int(text):
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError("must be a positive integer") from None
    if value < 1:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return value


def build_parser():
    parser = argparse.ArgumentParser(
        prog="compare_sage26.py",
        description=(
            "Compare a Mimic sage26 HDF5 run (candidate) against one SAGE26 worker file "
            "(reference) galaxy by galaxy under the T1 comparison rules of "
            "models/sage26/tools/README.md, using field_map.yaml beside this script."
        ),
        epilog=(
            "Exit status: 0 = pass (every threshold holds at every compared snapshot); "
            "1 = fail (at least one threshold does not hold); 2 = error (the instrument "
            "cannot measure: wrong reference digest, incomplete candidate, type or shape "
            "mismatch (a history array's length and a checked dataset's shape, type and "
            "NumSnapshots included), unmapped or absent field, "
            "snapshot mix-up, M = 0, unreadable file, or a usage error). An error writes "
            "the JSON with the verdict, message and input identities but no per-snapshot "
            "tables, and no outliers CSV. A pass whose "
            "inputs are not T1's (reference digest and all eight snapshots) prints "
            "'pass (not T1-eligible)'."
        ),
    )
    parser.add_argument(
        "--reference", required=True, metavar="FILE", help="SAGE26 worker file (model_0.hdf5)"
    )
    parser.add_argument(
        "--reference-sha256",
        required=True,
        metavar="HEX",
        help="expected SHA-256 of FILE; any other digest is an error before any snapshot is read",
    )
    parser.add_argument(
        "--candidate", required=True, metavar="DIR", help="Mimic HDF5 run output directory"
    )
    parser.add_argument(
        "--partitions",
        required=True,
        metavar="K",
        type=_positive_int,
        help="number of partition files DIR must hold: <basename>_000.hdf5 ... <basename>_<K-1>.hdf5 (8 for mini-Millennium)",
    )
    parser.add_argument(
        "--basename", default="model", help="candidate partition basename (default: model)"
    )
    parser.add_argument(
        "--snapshots",
        type=_snapshot_list,
        default=list(T1_SNAPSHOTS),
        metavar="LIST",
        help="comma-separated snapshots to compare (default: T1's eight, %s)"
        % ",".join(str(s) for s in T1_SNAPSHOTS),
    )
    parser.add_argument("--json", required=True, metavar="OUT.json", help="JSON report to write")
    parser.add_argument(
        "--outliers",
        required=True,
        metavar="OUT.csv",
        help="outliers CSV to write (pass or fail only)",
    )
    return parser


def new_document(args):
    """The report skeleton holding the input identities known before any work (rule 10)."""
    return {
        "instrument": "compare_sage26.py",
        "verdict": "error",
        "reference": {
            "path": os.path.abspath(args.reference),
            "sha256": None,
            "expected_sha256": args.reference_sha256,
        },
        "snapshots": list(args.snapshots),
        "partitions": args.partitions,
        "candidate": {
            "directory": os.path.abspath(args.candidate),
            "basename": args.basename,
            "files": [],
        },
        "field_map": {"path": FIELD_MAP_PATH, "sha256": None},
        "t1_eligible": False,
    }


def run(args, document, outliers_file):
    """Run the comparison, recording input identities in ``document`` as they are gathered.

    Writes the outliers CSV to the open text file ``outliers_file`` snapshot by snapshot.
    Returns ``(exit_status, printed_verdict, tables)`` for a pass or fail. Raises
    ``InstrumentError`` when the instrument cannot measure.
    """
    # Rule 1: reference identity, before any snapshot is read.
    digest = sha256_file(args.reference)
    document["reference"]["sha256"] = digest
    document["t1_eligible"] = digest == T1_REFERENCE_SHA256 and set(args.snapshots) == set(
        T1_SNAPSHOTS
    )
    if digest != args.reference_sha256.strip().lower():
        raise InstrumentError(
            "reference SHA-256 %s does not equal --reference-sha256 %s"
            % (digest, args.reference_sha256)
        )
    fmap, map_digest = load_field_map()
    document["field_map"]["sha256"] = map_digest

    # Rule 2: candidate completeness.
    paths = candidate_partition_files(args.candidate, args.basename, args.partitions)
    document["candidate"]["files"] = [
        {"name": os.path.basename(p), "sha256": sha256_file(p)} for p in paths
    ]

    tables = []
    writer = csv.writer(outliers_file)
    writer.writerow(OUTLIER_COLUMNS)
    try:
        ref_file = h5py.File(args.reference, "r")
    except OSError as exc:
        raise InstrumentError("cannot open reference %s: %s" % (args.reference, exc)) from exc
    handles = []
    try:
        for p in paths:
            try:
                handles.append((p, h5py.File(p, "r")))
            except OSError as exc:
                raise InstrumentError("cannot open candidate partition %s: %s" % (p, exc)) from exc
        for snap in args.snapshots:
            ref, checked = read_reference_snapshot(ref_file, snap, fmap)
            cand = read_candidate_snapshot(handles, snap, fmap)
            table, outliers = compare_snapshot(snap, ref, cand, fmap, checked)
            tables.append(table)
            write_outlier_rows(writer, snap, ref, outliers)
            del ref, cand, outliers  # hold one snapshot's arrays at a time
    finally:
        for _, h in handles:
            h.close()
        ref_file.close()

    passed = all(t["passed"] for t in tables)
    document["verdict"] = "pass" if passed else "fail"
    document["failures"] = [
        "Snap %d: %s" % (t["snapshot"], n) for t in tables for n in t["failed_thresholds"]
    ]
    document["snapshot_tables"] = tables
    if passed:
        printed = "pass" if document["t1_eligible"] else "pass (not T1-eligible)"
    else:
        printed = "fail"
    return (EXIT_PASS if passed else EXIT_FAIL), printed, tables


def finish_error(args, document, message):
    """Rule 9 and reading 7: write the error JSON and print the verdict line; return 2.

    The JSON keeps the input identities gathered so far, drops any verdict tables and
    reports ``t1_eligible`` false whatever the reference and snapshots (rule 10).
    No outliers CSV is written, and any file already at that path is left untouched
    (``main`` only ever writes the CSV to a temporary file, which it discards on error).
    If the JSON path itself cannot be written, the verdict line says so (reading 10).
    """
    for key in ("failures", "snapshot_tables"):
        document.pop(key, None)
    document["verdict"] = "error"
    document["error"] = message
    document["t1_eligible"] = False
    try:
        write_json(args.json, document)
    except Exception as exc:  # noqa: BLE001 - the verdict stays 'error' whatever happens here
        message = "%s (and the JSON report could not be written: %s: %s)" % (
            message,
            type(exc).__name__,
            exc,
        )
    try:
        print("verdict: error: %s" % message)
        sys.stdout.flush()
    except OSError:
        _silence_stdout()
    except Exception:  # noqa: BLE001 - an unprintable verdict must still exit 2
        pass
    return EXIT_ERROR


def _silence_stdout():
    """Point stdout at os.devnull after a failed write (e.g. a closed pipe), so the
    interpreter's final flush cannot fail and change the exit status (Python's
    documented SIGPIPE recipe)."""
    try:
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, sys.stdout.fileno())
    except Exception:  # noqa: BLE001 - best effort; the exit status is already decided
        pass


def _discard(path):
    """Remove a temporary file if there is one; never raises."""
    if path is not None:
        try:
            os.remove(path)
        except OSError:
            pass


def _temporary_beside(path):
    """Create an empty temporary file beside ``path`` (same directory, so the final
    ``os.replace`` is a rename within one file system) with the umask's usual mode."""
    directory = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(
        prefix="." + os.path.basename(path) + ".", suffix=".tmp", dir=directory
    )
    os.close(fd)
    umask = os.umask(0)
    os.umask(umask)
    os.chmod(tmp, 0o666 & ~umask)
    return tmp


def _same_file(a, b):
    """True when real paths ``a`` and ``b`` name, or on creation would name, one file.

    Equal paths, one existing file (``os.path.samefile``, which sees hard links), or the same
    directory and basenames equal ignoring case: a case-insensitive file system (macOS's
    default) opens ``Model_000.HDF5`` as ``model_000.hdf5``, so case variants are refused on
    every file system.
    """
    if a == b:
        return True
    try:
        if os.path.samefile(a, b):
            return True
    except OSError:
        pass
    if os.path.basename(a).casefold() != os.path.basename(b).casefold():
        return False
    da, db = os.path.dirname(a), os.path.dirname(b)
    try:
        return da == db or os.path.samefile(da, db)
    except OSError:
        return False


def check_output_paths(parser, args):
    """Reject output paths that collide with each other or with an input (usage error).

    ``--json`` and ``--outliers`` must name different files, and neither may name
    ``--reference``, the field map, this script, an expected
    ``<candidate>/<basename>_<NNN>.hdf5``, an existing candidate file ``<basename>.hdf5`` or
    ``<basename>_*.hdf5``, or a new file of either name (any case) in the candidate
    directory; otherwise writing a report could overwrite the other report, truncate an
    input or add a partition to the candidate (rule 2). Calls ``parser.error`` (exit 2,
    message on stderr, nothing written).
    """
    outputs = {"--json": os.path.realpath(args.json), "--outliers": os.path.realpath(args.outliers)}
    if _same_file(outputs["--json"], outputs["--outliers"]):
        parser.error("--json and --outliers resolve to the same file %s" % outputs["--json"])
    inputs = [
        (os.path.realpath(args.reference), "--reference"),
        (os.path.realpath(FIELD_MAP_PATH), "the field map"),
        (os.path.realpath(__file__), "the comparator"),
    ]
    names = ["%s_%03d.hdf5" % (args.basename, i) for i in range(args.partitions)]
    pattern = re.compile(re.escape(args.basename) + r"(_.*)?\.hdf5", re.IGNORECASE)
    try:
        names += [n for n in os.listdir(args.candidate) if pattern.fullmatch(n)]
    except OSError:
        pass  # an unreadable candidate directory is rule 2's error, reported by the run
    for name in names:
        inputs.append((os.path.realpath(os.path.join(args.candidate, name)), "candidate " + name))
    for option, path in outputs.items():
        for input_path, label in inputs:
            if _same_file(path, input_path):
                parser.error("%s resolves to an input file (%s): %s" % (option, label, path))
        in_candidate = _same_file(os.path.dirname(path), os.path.realpath(args.candidate))
        if in_candidate and pattern.fullmatch(os.path.basename(path)):
            parser.error("%s would add a candidate partition file: %s" % (option, path))


def main(argv=None):
    """Entry point.

    The last line printed to standard output is ``verdict: <verdict>`` on every path
    except ``--help`` (exit 0, the help text) and a usage error (argparse's message on
    standard error, exit 2; this includes output paths that collide, see
    ``check_output_paths``). The outputs are transactional: the outliers CSV is written,
    snapshot by snapshot, to a temporary file beside ``--outliers``, the JSON is written
    (itself atomically, see ``write_json``), and only then is the temporary file renamed
    onto ``--outliers``; on any error the temporary file is removed before the error JSON is written, so an
    error run never creates or replaces a file at ``--outliers``. The
    per-snapshot table is printed only after both outputs are in place, and a failure to
    print cannot change them: the exit status is still the verdict's.
    """
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
        check_output_paths(parser, args)
    except SystemExit:
        # --help and usage errors leave here: flush now, so that a closed standard output
        # cannot fail the interpreter's final flush and turn the exit status into 120.
        try:
            sys.stdout.flush()
        except OSError:
            _silence_stdout()
        raise
    document = new_document(args)
    if _IMPORT_ERROR is not None:
        return finish_error(args, document, "cannot import NumPy and h5py (%s)" % _IMPORT_ERROR)
    tmp_csv = None
    try:
        tmp_csv = _temporary_beside(args.outliers)
        with open(tmp_csv, "w", newline="", encoding="utf-8") as outliers_file:
            status, printed, tables = run(args, document, outliers_file)
        write_json(args.json, document)
        os.replace(tmp_csv, args.outliers)
        tmp_csv = None
    except InstrumentError as exc:
        _discard(tmp_csv)
        tmp_csv = None
        return finish_error(args, document, str(exc))
    except Exception as exc:  # noqa: BLE001 - any unexpected failure is 'error', never exit 1
        _discard(tmp_csv)
        tmp_csv = None
        return finish_error(args, document, "internal failure: %s: %s" % (type(exc).__name__, exc))
    finally:
        _discard(tmp_csv)
    try:
        _print_table(tables)
        print("verdict: %s" % printed)
        sys.stdout.flush()
    except OSError:
        _silence_stdout()
    except Exception:  # noqa: BLE001 - the JSON and CSV are already consistent and final
        pass
    return status


if __name__ == "__main__":
    sys.exit(main())
