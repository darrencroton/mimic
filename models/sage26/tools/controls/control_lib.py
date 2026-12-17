"""Shared machinery for the T1 parity instrument's controls.

The control generators (``make_fixture.py``, ``alter_map.py``, ``to_mimic_layout.py``,
``perturb.py``) build inputs for ``compare_sage26.py`` and, for each control, an
``expect.json`` holding the comparator's command line and the outcome the control
expects. ``run_control.py`` then runs the comparator and checks its JSON against it.

This module holds what they share:

- ``Mapping``: one SAGE26 dataset paired with its Mimic property, with the map's
  ``transform`` (``abs`` or none) for an integer. The generators build the pairing
  themselves (the synthetic fixture from literal tables, the reference-derived controls
  from ``field_map.yaml``); nothing here reads the map.
- ``evaluate``: the control's own computation of the expected per-snapshot counts, their
  fractions, each property's gate outcomes and the verdict under the README's rules 5, 6,
  8 and 11 and its *History arrays* paragraph (a history array judged element by
  element). It computes no median or percentile: a control states those itself, from
  the values it plants. It is written separately from the
  comparator and does not match galaxies by key: each candidate row carries the
  reference row it was built from (its *origin*), or -1 when the control made it
  unmatched on purpose, so the expected pairing is known by construction.
- ``csv_text``: a value as the outliers CSV writes it (README, *Outputs*), so that a
  control can state the CSV's rows from its own construction.
- Writers for a SAGE26-layout reference file (with the ``Header/snapshot_redshifts``
  whose length L is a history array's, and each history dataset's ``NumSnapshots``
  attribute, the checked datasets' included: a reference holds datasets no mapping
  names, the uncompared and the checked ones) and a Mimic-layout candidate directory (a
  history array as a compound member of shape (L,)).

Every array a control builds is in *reference row order* (candidate row j was built
from reference row ``origin[j]``); ``write_candidate`` alone shuffles rows into
partitions, so the comparator never sees the construction order.
"""

import hashlib
import importlib.util
import json
import os
from fractions import Fraction

import h5py
import numpy as np
from numpy.lib.recfunctions import repack_fields

#: T1's eight snapshots, in the comparator's default order.
T1_SNAPSHOTS = (63, 37, 32, 27, 23, 20, 18, 16)

#: Rule 6 and rule 8 constants, restated here so the expectation is the control's own.
REL_TOL = 1e-6
ZERO_BAND = 1e-10
COUNT_TOLERANCE = Fraction(1, 1000)
MATCH_MINIMUM = Fraction(999, 1000)
FLOAT_GATE = Fraction(9, 10)
INT_GATE = Fraction(995, 1000)

#: The fixed SAGE26 creation values of four uncompared datasets (rule 7).
CREATION_VALUES = {"mergeType": 0, "g_max": 0, "mergeIntoID": -1, "mergeIntoSnapNum": -1}

#: The outliers CSV's header: the README's reading 2 columns, ``index`` after ``property``
#: and ``kind`` after ``index``.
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

#: Seed of the documented shuffle that assigns candidate rows to partitions.
PARTITION_SEED = 20261103

#: L, the length of a synthetic control's history arrays and of the
#: ``Header/snapshot_redshifts`` its reference holds: 64, as in SAGE26's mini-Millennium
#: output.
HISTORY_LENGTH = 64

#: The field map's ``shape`` value of a history array.
HISTORY = "history"


def import_comparator(path):
    """Import ``compare_sage26.py`` from ``path`` (for its constants and map parser).

    Importing it reads nothing: the field map is read only when ``load_field_map`` is
    called.
    """
    spec = importlib.util.spec_from_file_location("compare_sage26", os.path.abspath(path))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Mapping:
    """One compared SAGE26 dataset and the Mimic property it is compared with."""

    def __init__(
        self,
        ds,
        kind,
        sage26_type,
        mimic,
        component,
        mimic_type,
        factor,
        shape=None,
        transform=None,
    ):
        if transform not in (None, "abs") or (transform is not None and kind != "int"):
            raise ValueError("%s: the only transform is abs, on an int mapping" % ds)
        self.ds = ds
        self.kind = kind
        self.sage26_type = np.dtype(sage26_type)
        self.mimic = mimic
        self.component = component
        self.mimic_type = np.dtype(mimic_type)
        self.factor = float(factor)
        self.shape = shape
        self.transform = transform

    @property
    def history(self):
        """True for a history array: (n, L) in SAGE26, a member of shape (L,) in Mimic."""
        return self.shape == HISTORY

    @property
    def wider(self):
        """True when Mimic stores the property wider than SAGE26 (rule 11)."""
        return self.mimic_type.itemsize > self.sage26_type.itemsize


def mimic_dtype(mappings):
    """The Mimic ``Galaxies`` compound type holding every mapped property once."""
    fields, seen = [], set()
    for mp in mappings:
        if mp.mimic in seen:
            continue
        seen.add(mp.mimic)
        if mp.history:
            shape = (HISTORY_LENGTH,)
        else:
            shape = (3,) if mp.component is not None else ()
        fields.append((mp.mimic, mp.mimic_type.newbyteorder("<"), shape))
    return np.dtype(fields)


# ---------------------------------------------------------------------------
# The control's own evaluation
# ---------------------------------------------------------------------------


def _within(r, m):
    """Rule 6's within-tolerance test, pair by pair, on float64 arrays."""
    nan_r, nan_m = np.isnan(r), np.isnan(m)
    inf_r, inf_m = np.isinf(r), np.isinf(m)
    finite = ~(nan_r | inf_r) & ~(nan_m | inf_m)
    with np.errstate(all="ignore"):
        ok = nan_r & nan_m
        ok = ok | (inf_r & inf_m & (np.sign(r) == np.sign(m)))
        ok = ok | (finite & (r == 0) & (np.abs(m) <= ZERO_BAND))
        ok = ok | (finite & (r != 0) & (np.abs(m - r) <= REL_TOL * np.abs(r)))
    return ok


def _significant(r, m):
    """Rule 5's M_sig cohort."""
    with np.errstate(all="ignore"):
        return (np.abs(r) > ZERO_BAND) | (np.abs(m) > ZERO_BAND) | ~np.isfinite(r) | ~np.isfinite(m)


def _bits(values, dtype):
    """Bit patterns at ``dtype`` with -0.0 read as +0.0."""
    v = np.asarray(values).astype(dtype)
    v = np.where(v == 0, dtype.type(0), v)
    return v.view(np.uint32 if dtype.itemsize == 4 else np.uint64)


def candidate_column(cand, mp):
    """The candidate's stored values for one mapping (one component of a vector)."""
    col = cand[mp.mimic]
    return col[:, mp.component] if mp.component is not None else col


def _fraction(count, denominator):
    """A reported fraction: the count over its denominator, or None over an empty set."""
    return None if denominator == 0 else count / denominator


def _history_entry(r_stored, m_stored, mp):
    """Expected counts of one history array (the README's *History arrays* paragraph).

    ``r_stored`` and ``m_stored`` are (M, L): the reference rows and the candidate rows
    paired with them. Returns ``(entry, failed gate names)``.
    """
    r = r_stored.astype(np.float64)
    with np.errstate(all="ignore"):
        m_unrounded = m_stored.astype(np.float64) * np.float64(mp.factor)
        m = m_unrounded.astype(np.float32).astype(np.float64)
    within = _within(r, m)
    sig = _significant(r, m)
    elements = int(r.size)
    n_within = int(within.sum())
    n_sig = int(sig.sum())
    n_within_sig = int((within & sig).sum())
    n_bits = int((_bits(r_stored, mp.sage26_type) == _bits(m, mp.sage26_type)).sum())
    ok_elements = n_within * FLOAT_GATE.denominator >= FLOAT_GATE.numerator * elements
    ok_sig = n_sig == 0 or n_within_sig * FLOAT_GATE.denominator >= FLOAT_GATE.numerator * n_sig
    entry = {
        "length": int(r_stored.shape[1]),
        "elements": elements,
        "within_tolerance": n_within,
        "within_tolerance_fraction": _fraction(n_within, elements),
        "M_sig": n_sig,
        "within_tolerance_sig": n_within_sig,
        "within_tolerance_sig_fraction": _fraction(n_within_sig, n_sig),
        "bit_identical": n_bits,
        "bit_identical_fraction": _fraction(n_bits, elements),
        "galaxies_within_tolerance": int(np.all(within, axis=1).sum()),
        "outside_tolerance_by_index": [int(v) for v in np.sum(~within, axis=0)],
        "passed_over_elements": ok_elements,
        "passed_over_elements_sig": ok_sig,
        "passed": ok_elements and ok_sig,
    }
    if mp.wider:
        n_unrounded = int(_within(r, m_unrounded).sum())
        entry["within_tolerance_unrounded"] = n_unrounded
        entry["within_tolerance_unrounded_fraction"] = _fraction(n_unrounded, elements)
    failed = []
    if not ok_elements:
        failed.append("float:%s:over_elements" % mp.ds)
    if not ok_sig:
        failed.append("float:%s:over_elements_sig" % mp.ds)
    return entry, failed


def csv_text(value):
    """``value`` as the outliers CSV writes it (README, *Outputs*): an integer in decimal,
    a float as the shortest decimal that round-trips its float64 value (Python's
    ``repr``), and a non-finite float as ``nan``, ``inf`` or ``-inf``."""
    if isinstance(value, (np.integer, int)) and not isinstance(value, bool):
        return str(int(value))
    value = float(value)
    if np.isnan(value):
        return "nan"
    if np.isinf(value):
        return "inf" if value > 0 else "-inf"
    return repr(value)


def _python_number(value):
    if isinstance(value, (np.integer, int)):
        return int(value)
    value = float(value)
    if np.isnan(value):
        return "nan"
    if np.isinf(value):
        return "inf" if value > 0 else "-inf"
    return value


def evaluate_snapshot(snap, ref, cand, origin, mappings, uncompared):
    """Expected table for one snapshot.

    ``ref`` maps SAGE26 dataset names to arrays; ``cand`` is the candidate's structured
    array; ``origin[j]`` is the reference row candidate row j pairs with, or -1.
    Returns ``(table, failed_threshold_names)``.
    """
    n_ref = int(ref["SnapNum"].shape[0])
    n_cand = int(cand.shape[0])
    ci = np.nonzero(origin >= 0)[0]
    ri = origin[ci]
    if np.unique(ri).size != ri.size:
        raise AssertionError("control construction pairs a reference row twice")
    matched = int(ri.size)
    failed = []
    if abs(n_cand - n_ref) * COUNT_TOLERANCE.denominator > COUNT_TOLERANCE.numerator * n_ref:
        failed.append("count")
    if matched * MATCH_MINIMUM.denominator < MATCH_MINIMUM.numerator * n_ref:
        failed.append("matching_vs_n_ref")
    if matched * MATCH_MINIMUM.denominator < MATCH_MINIMUM.numerator * n_cand:
        failed.append("matching_vs_n_cand")

    properties = {}
    for mp in mappings:
        r_stored = ref[mp.ds][ri]
        m_stored = candidate_column(cand, mp)[ci]
        if mp.history:
            properties[mp.ds], gates = _history_entry(r_stored, m_stored, mp)
            failed.extend(gates)
            continue
        if mp.kind == "int":
            m_int = m_stored.astype(np.int64)
            if mp.transform == "abs":
                m_int = np.abs(m_int)
            equal = int((r_stored.astype(np.int64) == m_int).sum())
            ok = equal * INT_GATE.denominator >= INT_GATE.numerator * matched
            properties[mp.ds] = {
                "exact_equal": equal,
                "exact_equal_fraction": _fraction(equal, matched),
                "bit_identical": equal,
                "bit_identical_fraction": _fraction(equal, matched),
                "passed": ok,
            }
            if not ok:
                failed.append("int:%s" % mp.ds)
            continue
        r = r_stored.astype(np.float64)
        with np.errstate(all="ignore"):
            m_unrounded = m_stored.astype(np.float64) * np.float64(mp.factor)
            if mp.sage26_type.itemsize == 4:
                m = m_unrounded.astype(np.float32).astype(np.float64)
            else:
                m = m_unrounded
        within = _within(r, m)
        sig = _significant(r, m)
        n_within = int(within.sum())
        m_sig = int(sig.sum())
        n_within_sig = int((within & sig).sum())
        n_bits = int((_bits(r_stored, mp.sage26_type) == _bits(m, mp.sage26_type)).sum())
        ok_m = n_within * FLOAT_GATE.denominator >= FLOAT_GATE.numerator * matched
        ok_sig = m_sig == 0 or n_within_sig * FLOAT_GATE.denominator >= FLOAT_GATE.numerator * m_sig
        entry = {
            "within_tolerance": n_within,
            "within_tolerance_fraction": _fraction(n_within, matched),
            "M_sig": m_sig,
            "within_tolerance_sig": n_within_sig,
            "within_tolerance_sig_fraction": _fraction(n_within_sig, m_sig),
            "bit_identical": n_bits,
            "bit_identical_fraction": _fraction(n_bits, matched),
            "passed_over_M": ok_m,
            "passed_over_M_sig": ok_sig,
            "passed": ok_m and ok_sig,
        }
        if mp.wider:
            n_unrounded = int(_within(r, m_unrounded).sum())
            entry["within_tolerance_unrounded"] = n_unrounded
            entry["within_tolerance_unrounded_fraction"] = _fraction(n_unrounded, matched)
        properties[mp.ds] = entry
        if not ok_m:
            failed.append("float:%s:over_M" % mp.ds)
        if not ok_sig:
            failed.append("float:%s:over_M_sig" % mp.ds)

    summaries = {}
    for ds in uncompared:
        v = ref[ds]
        s = {
            "nonzero": int((v != 0).sum()),
            "min": _python_number(v.min()),
            "max": _python_number(v.max()),
        }
        if ds in CREATION_VALUES:
            s["creation_value"] = CREATION_VALUES[ds]
            s["differ_from_creation"] = int((v != CREATION_VALUES[ds]).sum())
        summaries[ds] = s

    table = {
        "n_ref": n_ref,
        "n_cand": n_cand,
        "matched": matched,
        "unmatched_reference": n_ref - matched,
        "unmatched_candidate": n_cand - matched,
        "properties": properties,
        "uncompared": summaries,
    }
    return table, failed


def evaluate(snapshots, mappings, uncompared):
    """Expected tables, failures and verdict for a pass-or-fail control.

    ``snapshots`` is an ordered list of ``(snap, ref, cand, origin)``.
    """
    tables, failures = {}, []
    for snap, ref, cand, origin in snapshots:
        table, failed = evaluate_snapshot(snap, ref, cand, origin, mappings, uncompared)
        tables[str(snap)] = table
        failures.extend("Snap %d: %s" % (snap, name) for name in failed)
    return {"tables": tables, "failures": failures, "verdict": "fail" if failures else "pass"}


# ---------------------------------------------------------------------------
# Writers
# ---------------------------------------------------------------------------


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 22), b""):
            digest.update(block)
    return digest.hexdigest()


def snapshot_redshifts():
    """The synthetic ``Header/snapshot_redshifts``: HISTORY_LENGTH values, 127 down to 0.

    Only its length matters to the comparator (rule 3); the values are placeholders.
    """
    return np.linspace(127.0, 0.0, HISTORY_LENGTH)


def write_reference(path, snapshots, order, history=(), redshifts=True, num_snapshots=None):
    """Write a SAGE26-layout worker file: ``Snap_<N>`` groups of datasets.

    ``snapshots`` maps a snapshot number to ``{dataset: array}``; ``order`` is the
    dataset order to write, and may name datasets no mapping pairs (uncompared, checked or
    unknown ones). The file holds ``Header/snapshot_redshifts`` (length HISTORY_LENGTH)
    and every dataset named in ``history`` carries a ``NumSnapshots`` attribute equal to
    HISTORY_LENGTH, as SAGE26 writes them. Options build the rule 3 error controls:
    ``redshifts=False`` leaves out ``Header/snapshot_redshifts``, an array given as
    ``redshifts`` is written in its place, and ``num_snapshots = {dataset: value}`` writes
    that ``NumSnapshots`` instead, or none for a value of None. Each array is written with
    the shape, storage type and byte order it has, so a history dataset given as a 1-D
    array is written one-dimensional.
    """
    num_snapshots = num_snapshots or {}
    with h5py.File(path, "w") as f:
        if redshifts is True:
            f.create_dataset("Header/snapshot_redshifts", data=snapshot_redshifts())
        elif redshifts is not False:
            f.create_dataset("Header/snapshot_redshifts", data=np.asarray(redshifts))
        for snap, data in snapshots.items():
            group = f.create_group("Snap_%d" % snap)
            for ds in order:
                dataset = group.create_dataset(ds, data=data[ds])
                if ds in history:
                    value = num_snapshots.get(ds, HISTORY_LENGTH)
                    if value is not None:
                        dataset.attrs.create("NumSnapshots", value, dtype=np.int32)


def partition_rows(n, partitions, snap):
    """The documented shuffle: the rows partition p receives, for a table of n rows.

    Rows are permuted with ``numpy.random.default_rng(PARTITION_SEED + snap)
    .permutation(n)`` and the permutation is cut into ``partitions`` contiguous,
    near-equal chunks with ``numpy.array_split``; partition p holds chunk p, in order.
    """
    perm = np.random.default_rng(PARTITION_SEED + snap).permutation(n)
    return np.array_split(perm, partitions)


def write_candidate(
    directory,
    tables,
    partitions,
    basename="model",
    skip_partition=None,
    extra_partition=False,
    drop_field=None,
    drop_table=None,
    plain_table=None,
):
    """Write a Mimic-layout candidate: ``<basename>_<NNN>.hdf5`` partition files.

    ``tables`` maps a snapshot number to the candidate's structured array (rows in any
    order; a history array is a member of shape (L,)); each table's rows are spread over
    the partitions by ``partition_rows``.
    Options build the partition-defect controls: ``skip_partition`` leaves one file
    unwritten, ``extra_partition`` also writes ``<basename>_<K>.hdf5`` (a copy of the
    last partition's tables), ``drop_field = (partition, snap, field)`` writes that
    one partition's table without that field, ``drop_table = (partition, snap)`` leaves
    that one partition's table out, and ``plain_table = (partition, snap)`` writes it as a
    plain float64 array of its row count instead of a compound table.
    """
    os.makedirs(directory)
    contents = {p: {} for p in range(partitions)}
    for snap, table in tables.items():
        for p, rows in enumerate(partition_rows(table.shape[0], partitions, snap)):
            part = table[rows]
            if drop_field is not None and drop_field[:2] == (p, snap):
                keep = [n for n in part.dtype.names if n != drop_field[2]]
                part = repack_fields(part[keep])
            contents[p][snap] = part
    if extra_partition:
        contents[partitions] = contents[partitions - 1]
    for p, snaps in contents.items():
        if p == skip_partition:
            continue
        with h5py.File(os.path.join(directory, "%s_%03d.hdf5" % (basename, p)), "w") as f:
            for snap, part in snaps.items():
                if (p, snap) == drop_table:
                    continue
                if (p, snap) == plain_table:
                    part = np.zeros(part.shape[0], dtype=np.float64)
                f.create_dataset("Snap%03d/Galaxies" % snap, data=part)


def write_expectation(control_dir, document):
    """Write ``expect.json`` for one control."""
    with open(os.path.join(control_dir, "expect.json"), "w", encoding="utf-8") as fh:
        json.dump(document, fh, indent=1, allow_nan=False)
        fh.write("\n")


def expectation(name, description, comparator, reference, reference_sha256, candidate, **kw):
    """The common skeleton of an ``expect.json`` document.

    Keyword arguments: ``partitions`` (int), ``snapshots`` (None for the default, or a
    comma-separated string), ``expect`` (the expected-outcome block read by
    ``run_control.py``), and, for a control of the command line alone, ``json`` and
    ``outliers`` (the output paths, instead of the control directory's ``report.json``
    and ``outliers.csv``) and ``basename`` (passed as ``--basename``); each of these three
    is recorded only when given.
    """
    args = {
        "reference": os.path.abspath(reference),
        "reference_sha256": reference_sha256,
        "candidate": os.path.abspath(candidate),
        "partitions": kw["partitions"],
        "snapshots": kw.get("snapshots"),
    }
    for key in ("json", "outliers"):
        if kw.get(key) is not None:
            args[key] = os.path.abspath(kw[key])
    if kw.get("basename") is not None:
        args["basename"] = kw["basename"]
    return {
        "control": name,
        "description": description,
        "comparator": os.path.abspath(comparator),
        "args": args,
        "expect": kw["expect"],
    }
