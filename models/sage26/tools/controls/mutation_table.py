#!/usr/bin/env python3
"""The comparator's mutation table: show that the controls report a planted fault MISSED.

Usage, from the repository root (a full run takes about 20 minutes; run it in the background
with its output captured to a log under ``output/``):

    mimic_venv/bin/python -B models/sage26/tools/controls/mutation_table.py \\
        > output/mutation-table.log 2>&1

Each row of ``ROWS`` is one mutation of ``compare_sage26.py``: an exact text, which must
occur exactly once in the comparator (a row whose text does not is refused), and its
replacement. The row names the controls that the mutation must turn MISSED and witness
controls that it must leave MET, so that a mutation which breaks the comparator outright,
or makes every run an ``error``, is not counted as killed. The rows come from the
controls' own assertions (``run_control.py``'s checks of each control's ``expect.json``,
and the README's Controls table): a mutation alters the value or verdict a control
asserts, and the control is expected to see it.

The script copies the instrument (``models/sage26/tools/``, without bytecode) into a new
subdirectory of one temporary root it creates under ``$TMPDIR``, applies one row's
mutation to the copy's ``compare_sage26.py``, compiles it (``py_compile``), rebuilds the
synthetic controls with the copy's own ``make_fixture.py`` and ``alter_map.py``, and runs
the copy's ``run_control.py`` on each named and witness control; every child process runs
with ``PYTHONDONTWRITEBYTECODE=1``. A control is MET when ``run_control.py`` exits 0 and
its last line is ``result: MET``, and MISSED when it exits 1 and its last line starts
``result: MISSED``; anything else (a crash of the judge, a missing control) is neither. A
row is killed only when the mutated file compiles, every named control is MISSED and every
witness is MET. Before any row, the unmutated copy is built the same way and every named
and witness control must be MET on it.

Each row's subdirectory (2.3 GB once its controls are built) is removed with
``shutil.rmtree`` as soon as the row's line is printed, and the emptied root at the end:
the script removes only what it created under its own root in that run, never the tracked
instrument, ``output/`` or anything else. ``--keep`` keeps every build (for a short
``--rows`` run). The tracked instrument is only read: its files' SHA-256 are listed before
and after the run, and the run fails if any changed or if bytecode appeared under it.

Output: the unmutated copy's line, one line per row (``killed`` or ``NOT KILLED`` with the
reason), then a summary line. Exit status: 0 when the unmutated copy meets every named
and witness control, every selected row is killed and the tracked instrument is
unchanged; 1 otherwise; 2 for a usage error or a table that names an unknown row.

Options: ``--rows ID,ID`` runs only the named rows (the unmutated copy is then checked on
their controls only); ``--keep`` keeps the builds; ``--list`` prints each row's id and how
many times its text occurs in the tracked comparator, and exits 0 only when every text
occurs exactly once (it builds nothing).
"""

import argparse
import hashlib
import os
import py_compile
import shutil
import subprocess
import sys
import tempfile
import time
from collections import namedtuple

HERE = os.path.dirname(os.path.abspath(__file__))
INSTRUMENT = os.path.dirname(HERE)
COMPARATOR = "compare_sage26.py"

#: Environment of every child process: no bytecode beside any source.
CHILD_ENV = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")

#: One mutation: its id, what it breaks, the exact text and its replacement, the controls
#: it must make MISSED and the witnesses it must leave MET.
Row = namedtuple("Row", "id what old new missed met")


def row(rid, what, old, new, missed, met):
    return Row(rid, what, old, new, tuple(missed.split()), tuple(met.split()))


def _unrelated_usage(indent, phrase):
    """A replacement printing ``phrase`` to stderr, then a different argparse error, so
    only a control that pins argparse's last line sees the difference."""
    return "%sprint(%s, file=sys.stderr)\n%sparser.error(%r)" % (
        indent,
        phrase,
        indent,
        "--partitions: an unrelated argument error",
    )


_SCALAR_TAIL = (
    '    if math.isnan(value):\n        return "nan"\n    if math.isinf(value):\n'
    '        return "inf" if value > 0 else "-inf"\n    return value\n'
)
_FACTOR_GUARD = "if not math.isfinite(factor) or factor == 0.0:"
_KEY_GUARD = "if not sep or not _KEY_RE.fullmatch(key):"
_FIELDS_GUARD = 'elif key == "fields" and not in_fields and rest == "":'
_SIDES = 'for side in ("sage26_type", "mimic_type"):'
_SAME_FILE_PHRASE = '"--json and --outliers resolve to the same file %s" % outputs["--json"]'
_INPUT_PHRASE = '"%s resolves to an input file (%s): %s" % (option, label, path)'
_PARTITION_PHRASE = '"%s would add a candidate partition file: %s" % (option, path)'

ROWS = (
    # --- The gates and rule constants -------------------------------------------------
    row(
        "rel-tol-doubled",
        "REL_TOL 1e-6 to 2e-6",
        "REL_TOL = 1e-6",
        "REL_TOL = 2e-6",
        "S2b S4b",
        "S0",
    ),
    row(
        "zero-band-wider",
        "ZERO_BAND 1e-10 to 1e-9",
        "ZERO_BAND = 1e-10",
        "ZERO_BAND = 1e-9",
        "S3b S14b",
        "S0",
    ),
    row(
        "zero-band-below-edge",
        "ZERO_BAND just below 1e-10",
        "ZERO_BAND = 1e-10",
        "ZERO_BAND = 9.9999e-11",
        "S14a",
        "S0",
    ),
    row(
        "zero-band-above-edge",
        "ZERO_BAND just above 1e-10",
        "ZERO_BAND = 1e-10",
        "ZERO_BAND = 1.00001e-10",
        "S14b",
        "S0",
    ),
    row(
        "count-gate-removed",
        "the count gate removed",
        '    threshold(\n        "count",\n'
        "        diff * COUNT_TOLERANCE.denominator <= COUNT_TOLERANCE.numerator * n_ref,\n"
        "        n_ref=n_ref,\n        n_cand=n_cand,\n    )\n",
        "",
        "S14d S1f S14c",
        "S0",
    ),
    row(
        "count-gate-exclusive",
        "the count gate's <= made <",
        "diff * COUNT_TOLERANCE.denominator <= COUNT_TOLERANCE.numerator * n_ref,",
        "diff * COUNT_TOLERANCE.denominator < COUNT_TOLERANCE.numerator * n_ref,",
        "S14c",
        "S0",
    ),
    row(
        "count-gate-over-n-cand",
        "the count gate taken over N_cand",
        "COUNT_TOLERANCE.numerator * n_ref,",
        "COUNT_TOLERANCE.numerator * n_cand,",
        "S14d",
        "S0",
    ),
    row(
        "match-minimum-lowered",
        "MATCH_MINIMUM 0.999 to 0.998",
        "MATCH_MINIMUM = Fraction(999, 1000)",
        "MATCH_MINIMUM = Fraction(998, 1000)",
        "S14f S1g S1f",
        "S14e S0",
    ),
    row(
        "match-n-cand-exclusive",
        "matching_vs_n_cand's >= made >",
        "_at_least(m_pairs, n_cand, MATCH_MINIMUM),",
        "m_pairs * MATCH_MINIMUM.denominator > MATCH_MINIMUM.numerator * n_cand,",
        "S14e",
        "S0",
    ),
    row(
        "match-n-cand-over-n-ref",
        "matching_vs_n_cand taken over N_ref",
        "_at_least(m_pairs, n_cand, MATCH_MINIMUM),",
        "_at_least(m_pairs, n_ref, MATCH_MINIMUM),",
        "S14f",
        "S0",
    ),
    row(
        "float-gate-lowered",
        "FLOAT_GATE 0.90 to 0.89",
        "FLOAT_GATE = Fraction(9, 10)",
        "FLOAT_GATE = Fraction(89, 100)",
        "S1b S2b S3b S5b",
        "S1a S0",
    ),
    row(
        "int-gate-lowered",
        "INT_GATE 0.995 to 0.99",
        "INT_GATE = Fraction(995, 1000)",
        "INT_GATE = Fraction(99, 100)",
        "S1d S6 S13b",
        "S1c S0",
    ),
    row(
        "history-sig-gate-removed",
        "the history over_elements_sig gate removed",
        '    threshold("float:%s:over_elements_sig" % ds, ok_sig, within=n_within_sig, '
        "denominator=n_sig)\n",
        "",
        "S10c S10d",
        "S8a S0",
    ),
    row(
        "history-elements-gate-removed",
        "the history over_elements gate removed",
        '    threshold("float:%s:over_elements" % ds, ok_elements, within=n_within, '
        "denominator=n_elements)\n",
        "",
        "S10e S10g S10c",
        "S8a S0",
    ),
    # --- Eligibility and the reference digest -----------------------------------------
    row(
        "t1-eligible-forced",
        "t1_eligible forced true for every run",
        '    document["t1_eligible"] = digest == T1_REFERENCE_SHA256 and set(args.snapshots) '
        "== set(\n        T1_SNAPSHOTS\n    )\n",
        '    document["t1_eligible"] = True\n',
        "S0 S11b",
        "S11a S19a",
    ),
    row(
        "t1-digest-term-dropped",
        "t1_eligible without its digest term",
        '    document["t1_eligible"] = digest == T1_REFERENCE_SHA256 and set(args.snapshots)',
        '    document["t1_eligible"] = set(args.snapshots)',
        "S0",
        "S11a S11b",
    ),
    row(
        "t1-snapshot-term-dropped",
        "t1_eligible without its snapshot term",
        "digest == T1_REFERENCE_SHA256 and set(args.snapshots) == set(\n"
        "        T1_SNAPSHOTS\n    )\n",
        "digest == T1_REFERENCE_SHA256\n",
        "S11b",
        "S11a S0",
    ),
    row(
        "error-keeps-eligibility",
        "an error JSON keeps t1_eligible as run set it",
        '    document["error"] = message\n    document["t1_eligible"] = False\n',
        '    document["error"] = message\n',
        "S19a",
        "S11a S0e",
    ),
    row(
        "digest-check-skipped",
        "the reference digest check skipped",
        "if digest != args.reference_sha256.strip().lower():",
        "if False:",
        "S0e",
        "S0",
    ),
    row(
        "digest-error-uncaught",
        "the digest error raised as ValueError (the catch-all)",
        '        raise InstrumentError(\n            "reference SHA-256 %s does not equal',
        '        raise ValueError(\n            "reference SHA-256 %s does not equal',
        "S0e",
        "S0",
    ),
    # --- The readers' guards ----------------------------------------------------------
    row(
        "checked-checks-skipped",
        "the checked datasets' shape, rows, type and attribute " "checks skipped",
        "    checked = {\n        name: _check_checked(obj, where, length, history_len)\n"
        "        for name, (obj, where) in checked_objects.items()\n    }\n",
        '    checked = {\n        name: {\n            "rows": int(obj.shape[0]),\n'
        '            "width": int(obj.shape[-1]),\n'
        '            "storage_type": obj.dtype.newbyteorder("=").name,\n        }\n'
        "        for name, (obj, where) in checked_objects.items()\n    }\n",
        "S12b S12c S12d S12e S12f S12g S12h",
        "S12a S12l",
    ),
    row(
        "reference-snapnum-unchecked",
        "the reference SnapNum check removed",
        '    _check_snapnum(_signed_int64(ref["SnapNum"]), snap, "reference")\n',
        "",
        "S17e",
        "S17f",
    ),
    row(
        "candidate-snapnum-unchecked",
        "the candidate SnapNum check removed",
        '    _check_snapnum(cand_snapnum, snap, "candidate")\n',
        "",
        "S17f",
        "S17e",
    ),
    row(
        "snapnum-count-any",
        "the SnapNum check counting all-or-nothing",
        "bad = int((values != snap).sum())",
        "bad = int((values != snap).all())",
        "S17f",
        "S0",
    ),
    row(
        "byte-order-checked",
        "the storage type made to require native byte order",
        "return dtype.kind == kind and dtype.itemsize == width",
        "return dtype.kind == kind and dtype.itemsize == width and dtype.isnative",
        "S15f",
        "S0",
    ),
    row(
        "reference-length-unchecked",
        "the reference dataset length check removed",
        "elif obj.shape[0] != length:",
        "elif False:",
        "S15b",
        "S0",
    ),
    row(
        "candidate-type-unchecked",
        "the candidate member type check removed",
        'if not shape_ok or not _type_matches(sub.base, e["mimic_type"]):',
        "if not shape_ok:",
        "S15i S19a",
        "S0",
    ),
    row(
        "reference-group-unchecked",
        "the reference group check removed",
        "if group_name not in ref:",
        "if False:",
        "S15a",
        "S0",
    ),
    row(
        "reference-group-uncaught",
        "the missing-group error raised as ValueError",
        'raise InstrumentError("reference has no group %s" % group_name)',
        'raise ValueError("reference has no group %s" % group_name)',
        "S15a",
        "S0",
    ),
    row(
        "reference-numeric-unchecked",
        "the reference non-numeric check removed",
        'if obj.dtype.kind not in "iuf":',
        "if False:",
        "S15c",
        "S0",
    ),
    # --- The field map's rules --------------------------------------------------------
    row(
        "map-tab-accepted",
        "a tab in the map accepted",
        'if "\\t" in raw:',
        "if False:",
        "S16a",
        "S0",
    ),
    row(
        "map-tab-uncaught",
        "the tab error raised as ValueError",
        'raise InstrumentError("%s: tab character" % where)',
        'raise ValueError("%s: tab character" % where)',
        "S16a",
        "S0",
    ),
    row(
        "map-duplicate-key-accepted",
        "a key given twice accepted",
        "if key in current:",
        "if False:",
        "S16c",
        "S0",
    ),
    row(
        "map-core-unit-check-dropped",
        "unit_check required of simulation mappings only",
        'if e["source"] in ("core", "simulation") and not e.get("unit_check"):',
        'if e["source"] == "simulation" and not e.get("unit_check"):',
        "S16j",
        "S0",
    ),
    row(
        "map-duplicate-dataset-accepted",
        "a dataset given twice accepted",
        "if key in fields:",
        "if False:",
        "S16d",
        "S0",
    ),
    row(
        "map-malformed-quote-accepted",
        "a malformed quoted string kept as text",
        'raise InstrumentError("%s: malformed quoted string (%s)" % (where, exc)) from exc',
        "return text",
        "S16x",
        "S0",
    ),
    row(
        "map-key-line-accepted",
        "a line that is not '<key>:' accepted",
        _KEY_GUARD,
        "if False:",
        "S16y",
        "S0",
    ),
    row(
        "map-key-name-accepted",
        "a key name starting with a digit accepted",
        _KEY_GUARD,
        "if not sep:",
        "S16zj",
        "S0",
    ),
    row(
        "map-top-level-key-accepted",
        "an unknown top-level key accepted",
        'raise InstrumentError("%s: unexpected top-level key %r" % (where, key))',
        "pass",
        "S16z",
        "S0",
    ),
    row(
        "map-dataset-value-accepted",
        "a dataset line with a value accepted",
        'if rest != "":',
        "if False:",
        "S16za",
        "S0",
    ),
    row(
        "map-empty-value-accepted",
        "a key with no value accepted",
        'if rest == "":',
        "if False:",
        "S16zb",
        "S0",
    ),
    row(
        "map-no-fields-accepted",
        "a map with no entries accepted",
        "if not fields:",
        "if False:",
        "S16zc",
        "S0",
    ),
    row(
        "map-kind-unchecked",
        "a kind other than float or int accepted",
        'if kind not in ("float", "int"):',
        "if False:",
        "S16zd",
        "S0",
    ),
    row(
        "map-storage-type-unchecked",
        "a storage type outside the four accepted",
        "if e[side] not in STORAGE_TYPES:",
        "if False:",
        "S16ze",
        "S0",
    ),
    row(
        "map-source-unchecked",
        "a source other than model, core or simulation accepted",
        'if e["source"] not in ("model", "core", "simulation"):',
        "if False:",
        "S16zf",
        "S0",
    ),
    row(
        "map-factor-parse-uncaught",
        "a non-numeric factor raised as ValueError",
        "        except ValueError:\n            raise InstrumentError(\n"
        '                "field map %s: factor %r is not a number"',
        "        except TypeError:\n            raise InstrumentError(\n"
        '                "field map %s: factor %r is not a number"',
        "S16zg",
        "S0",
    ),
    row(
        "map-zero-factor-accepted",
        "a zero factor accepted",
        _FACTOR_GUARD,
        "if not math.isfinite(factor):",
        "S16zh",
        "S0",
    ),
    row(
        "map-infinite-factor-accepted",
        "an infinite factor accepted",
        _FACTOR_GUARD,
        "if factor == 0.0:",
        "S16zk",
        "S0",
    ),
    row(
        "map-model-factor-accepted",
        "a package property with a factor accepted",
        'if e["source"] == "model" and factor != 1.0:',
        "if False:",
        "S16zi",
        "S0",
    ),
    row(
        "map-format-twice-accepted",
        "format given twice accepted",
        'if key == "format" and fmt is None:',
        'if key == "format":',
        "S16zl",
        "S0",
    ),
    row(
        "map-fields-twice-accepted",
        "fields given twice accepted",
        _FIELDS_GUARD,
        'elif key == "fields" and rest == "":',
        "S16zm",
        "S0",
    ),
    row(
        "map-fields-value-accepted",
        "fields with a value accepted",
        _FIELDS_GUARD,
        'elif key == "fields" and not in_fields:',
        "S16zn",
        "S0",
    ),
    row(
        "map-format-value-unchecked",
        "a format other than 1 accepted",
        'if fmt != "1":',
        "if fmt is None:",
        "S16zo",
        "S0",
    ),
    row(
        "map-early-indent-accepted",
        "a two-space line before fields: accepted",
        "elif indent == 2 and in_fields:",
        "elif indent == 2:",
        "S16zp",
        "S0",
    ),
    row(
        "map-orphan-indent-accepted",
        "a four-space line before any dataset accepted",
        "elif indent == 4 and current is not None:",
        "elif indent == 4:",
        "S16zq",
        "S0",
    ),
    row(
        "map-sage26-type-unchecked",
        "the SAGE26 storage type left unchecked",
        _SIDES,
        'for side in ("mimic_type",):',
        "S16zr",
        "S0",
    ),
    row(
        "map-mimic-type-unchecked",
        "the Mimic storage type left unchecked",
        _SIDES,
        'for side in ("sage26_type",):',
        "S16zs",
        "S0",
    ),
    row(
        "map-history-sage26-type",
        "the history form without its sage26_type term",
        '                and e["sage26_type"] == "float32"\n',
        "",
        "S16zt",
        "S0",
    ),
    row(
        "map-history-component",
        "the history form without its component term",
        "                and component is None\n",
        "",
        "S16zu",
        "S0",
    ),
    row(
        "map-history-source",
        "the history form without its source term",
        '                and e["source"] == "model"\n',
        "",
        "S16zv",
        "S0",
    ),
    row(
        "map-uncompared-subset",
        "an uncompared set missing an entry accepted",
        "if uncompared != set(UNCOMPARED_DATASETS):",
        "if uncompared - set(UNCOMPARED_DATASETS):",
        "S16zw",
        "S0",
    ),
    row(
        "map-snapnum-absent-accepted",
        "SnapNum unmapped accepted",
        'if ds not in entries or entries[ds].get("kind") != kind:',
        'if ds in entries and entries[ds].get("kind") != kind:',
        "S16zx",
        "S0",
    ),
    row(
        "map-posx-absent-accepted",
        "Posx unmapped accepted",
        'if e is None or e.get("kind") != "float" or e.get("sage26_type") != "float32":',
        'if e is not None and (e.get("kind") != "float" or e.get("sage26_type") != "float32"):',
        "S16zy",
        "S0",
    ),
    # --- Matching ---------------------------------------------------------------------
    row(
        "key-negative-zero",
        "-0.0 kept apart from +0.0 in the key",
        "cols.append(_zero_normalised_bits(p32, np.dtype(np.float32)).astype(np.int64))",
        "cols.append(p32.view(np.uint32).astype(np.int64))",
        "S17a",
        "S0",
    ),
    row(
        "key-nonfinite-matched",
        "non-finite positions matched",
        "finite &= np.isfinite(p32)",
        "finite &= np.ones_like(finite)",
        "S17b",
        "S0",
    ),
    row(
        "key-reference-duplicates",
        "reference-side duplicate keys not set aside",
        "rsingle, rdup = _unique_rows(rkeys, rfinite)",
        "rsingle, rdup = np.nonzero(rfinite)[0], 0",
        "S17c",
        "S0",
    ),
    row(
        "key-without-type",
        "Type left out of the key",
        "cols.append(types.astype(np.int64))",
        "cols.append(np.zeros_like(types, dtype=np.int64))",
        "S17d",
        "S0",
    ),
    row(
        "opposite-infinities-within",
        "opposite infinities counted within tolerance",
        "same_inf = np.isinf(r) & np.isinf(m) & (r == m)",
        "same_inf = np.isinf(r) & np.isinf(m)",
        "S17g",
        "S0",
    ),
    # --- The outliers CSV -------------------------------------------------------------
    row(
        "csv-r-m-swapped",
        "the CSV's r and m swapped",
        "                    _csv_number(r[i]),\n                    _csv_number(m[i]),",
        "                    _csv_number(m[i]),\n                    _csv_number(r[i]),",
        "S1b S10c S13b S13d",
        "S0",
    ),
    row(
        "csv-type-wrong",
        "the CSV's Type one higher",
        "                    int(typ[i]),",
        "                    int(typ[i]) + 1,",
        "S1b",
        "S0",
    ),
    row(
        "csv-posx-wrong",
        "the CSV's Posx holding Posy",
        "                    _csv_number(px[i]),",
        "                    _csv_number(py[i]),",
        "S1b",
        "S0",
    ),
    row(
        "csv-halo-index-wrong",
        "the CSV's SimulationHaloIndex one higher",
        "                    int(shi[i]),",
        "                    int(shi[i]) + 1,",
        "S1b S13b",
        "S0",
    ),
    row(
        "csv-property-wrong",
        "the CSV's property in lower case",
        '                    ds,\n                    "" if indices',
        '                    ds.lower(),\n                    "" if indices',
        "S1b",
        "S0",
    ),
    row(
        "csv-kind-wrong",
        "the CSV's kind always int",
        "                    kind,\n                    _csv_number(r[i]),",
        '                    "int",\n                    _csv_number(r[i]),',
        "S1b S13d",
        "S0",
    ),
    row(
        "csv-index-wrong",
        "the CSV's history index one higher",
        '"" if indices is None else int(indices[i]),',
        '"" if indices is None else int(indices[i]) + 1,',
        "S10c",
        "S1b",
    ),
    row(
        "csv-header-order",
        "the CSV header's kind and r swapped",
        '    "kind",\n    "r",',
        '    "r",\n    "kind",',
        "S1b",
        "S0",
    ),
    row(
        "csv-row-order",
        "the CSV's rows reversed",
        "        for i in range(rows.size):",
        "        for i in reversed(range(rows.size)):",
        "S1b",
        "S0",
    ),
    row(
        "csv-snapshot-wrong",
        "the CSV's snapshot one higher",
        "                    snap,\n                    int(typ[i]),",
        "                    snap + 1,\n                    int(typ[i]),",
        "S1b",
        "S0",
    ),
    row(
        "csv-float-format",
        "the CSV's numbers written to 7 digits",
        "    return repr(value)",
        '    return "%.7g" % value',
        "S1b",
        "S0",
    ),
    # --- The reported statistics ------------------------------------------------------
    row(
        "relative-pairs-wrong",
        "relative_difference pairs counting every pair",
        'relative = {"pairs": int(rel_set.sum()),',
        'relative = {"pairs": int(rel_set.size),',
        "S5b S10c S13d",
        "S0",
    ),
    row(
        "median-is-mean",
        "the median replaced by the mean",
        "return float(np.median(values)),",
        "return float(np.mean(values)),",
        "S13c S13d S10c",
        "S0",
    ),
    row(
        "p99-at-98",
        "the p99 computed at the 98th percentile",
        "np.percentile(values, 99)",
        "np.percentile(values, 98)",
        "S13c S13d",
        "S0",
    ),
    row(
        "relative-over-m",
        "the relative difference taken over |m|",
        "rel = np.abs(m[rel_set] - r[rel_set]) / np.abs(r[rel_set])",
        "rel = np.abs(m[rel_set] - r[rel_set]) / np.abs(m[rel_set])",
        "S13c",
        "S0",
    ),
    row(
        "zero-pairs-off-by-one",
        "the zero-reference pairs one too many",
        '        "pairs": int(zero_set.sum()),',
        '        "pairs": int(zero_set.sum()) + 1,',
        "S3a S13d S10c",
        "S0",
    ),
    row(
        "nonfinite-off-by-one",
        "pairs_nonfinite_candidate one too many",
        '"pairs_nonfinite_candidate": int(((r == 0) & ~np.isfinite(m)).sum()),',
        '"pairs_nonfinite_candidate": int(((r == 0) & ~np.isfinite(m)).sum()) + 1,',
        "S13d S3a S5b",
        "S0",
    ),
    row(
        "nonfinite-any-reference",
        "pairs_nonfinite_candidate not limited to r = 0",
        "int(((r == 0) & ~np.isfinite(m)).sum())",
        "int((~np.isfinite(m)).sum())",
        "S5b",
        "S13d",
    ),
    row(
        "zero-abs-dropped",
        "the zero-reference |m| without the absolute value",
        "        zero_abs = np.abs(m[zero_set])",
        "        zero_abs = m[zero_set]",
        "S13d",
        "S3a",
    ),
    row(
        "zero-set-nonfinite",
        "the zero-reference set including non-finite m",
        "zero_set = (r == 0) & np.isfinite(m)",
        "zero_set = r == 0",
        "S13d",
        "S3a",
    ),
    row(
        "float-fraction-over-n-ref",
        "within_tolerance_fraction taken over N_ref",
        '"within_tolerance_fraction": _fraction(n_within, m_pairs),',
        '"within_tolerance_fraction": _fraction(n_within, n_ref),',
        "S1e",
        "S0",
    ),
    row(
        "float-sig-fraction-over-m",
        "within_tolerance_sig_fraction taken over M",
        '"within_tolerance_sig_fraction": _fraction(n_within_sig, m_sig),',
        '"within_tolerance_sig_fraction": _fraction(n_within_sig, m_pairs),',
        "S3a",
        "S1b",
    ),
    row(
        "float-bits-fraction-over-n-ref",
        "a float's bit_identical_fraction taken over N_ref",
        '"bit_identical_fraction": _fraction(n_bits, m_pairs),',
        '"bit_identical_fraction": _fraction(n_bits, n_ref),',
        "S1e",
        "S0",
    ),
    row(
        "int-fraction-over-n-ref",
        "exact_equal_fraction taken over N_ref",
        '"exact_equal_fraction": _fraction(n_equal, m_pairs),',
        '"exact_equal_fraction": _fraction(n_equal, n_ref),',
        "S1e",
        "S0",
    ),
    row(
        "int-bits-fraction-over-n-ref",
        "an integer's bit_identical_fraction taken over N_ref",
        '"bit_identical_fraction": _fraction(n_equal, m_pairs),',
        '"bit_identical_fraction": _fraction(n_equal, n_ref),',
        "S1e",
        "S0",
    ),
    row(
        "unrounded-fraction-over-n-ref",
        "within_tolerance_unrounded_fraction over N_ref",
        "_fraction(n_unr, m_pairs)",
        "_fraction(n_unr, n_ref)",
        "S1e",
        "S0",
    ),
    row(
        "history-fraction-wrong",
        "a history's within_tolerance_fraction over elements + 1",
        '"within_tolerance_fraction": _fraction(n_within, n_elements),',
        '"within_tolerance_fraction": _fraction(n_within, n_elements + 1),',
        "S10c",
        "S8b",
    ),
    row(
        "history-sig-fraction-wrong",
        "a history's within_tolerance_sig_fraction over " "elements",
        '"within_tolerance_sig_fraction": _fraction(n_within_sig, n_sig),',
        '"within_tolerance_sig_fraction": _fraction(n_within_sig, n_elements),',
        "S10c",
        "S8b",
    ),
    row(
        "history-bits-fraction-wrong",
        "a history's bit_identical_fraction over elements + 1",
        '"bit_identical_fraction": _fraction(n_bits, n_elements),',
        '"bit_identical_fraction": _fraction(n_bits, n_elements + 1),',
        "S8a",
        "S8b",
    ),
    row(
        "history-length-wrong",
        "a history's length reporting M",
        '"length": int(r.shape[1]),',
        '"length": int(r.shape[0]),',
        "S8a",
        "S8b",
    ),
    row(
        "passed-over-m-wrong",
        "passed_over_M carrying the M_sig gate",
        '"passed_over_M": ok_m,',
        '"passed_over_M": ok_sig,',
        "S3c",
        "S0",
    ),
    row(
        "passed-over-m-sig-wrong",
        "passed_over_M_sig carrying the M gate",
        '"passed_over_M_sig": ok_sig,',
        '"passed_over_M_sig": ok_m,',
        "S3c",
        "S0",
    ),
    row(
        "float-passed-either",
        "a float's passed true when either gate holds",
        '"passed": ok_m and ok_sig,',
        '"passed": ok_m or ok_sig,',
        "S3c",
        "S0",
    ),
    row(
        "passed-over-elements-wrong",
        "passed_over_elements carrying the sig gate",
        '"passed_over_elements": ok_elements,',
        '"passed_over_elements": ok_sig,',
        "S10c",
        "S0",
    ),
    row(
        "passed-over-elements-sig-wrong",
        "passed_over_elements_sig carrying the elements gate",
        '"passed_over_elements_sig": ok_sig,',
        '"passed_over_elements_sig": ok_elements,',
        "S10c",
        "S0",
    ),
    row(
        "history-passed-either",
        "a history's passed true when either gate holds",
        '"passed": ok_elements and ok_sig,',
        '"passed": ok_elements or ok_sig,',
        "S10c",
        "S0",
    ),
    row(
        "int-passed-inverted",
        "an integer's passed inverted",
        '                "passed": ok,',
        '                "passed": not ok,',
        "S1d S0",
        "S8b",
    ),
    row(
        "abs-transform-removed",
        "the abs transform removed",
        'return (np.abs(widened) if entry.get("transform") == "abs" else widened), None',
        "return widened, None",
        "S13a S13b",
        "S0",
    ),
    # --- The uncompared reports and the JSON's non-finite strings ---------------------
    row(
        "differ-from-creation-off-by-one",
        "differ_from_creation one too many",
        'summary["differ_from_creation"] = int((v != CREATION_VALUES[ds]).sum())',
        'summary["differ_from_creation"] = int((v != CREATION_VALUES[ds]).sum()) + 1',
        "S13e",
        "S8b",
    ),
    row(
        "nan-not-nonzero",
        "NaN not counted as non-zero",
        '"nonzero": int((v != 0).sum()),',
        '"nonzero": int(((v > 0) | (v < 0)).sum()),',
        "S13e",
        "S0",
    ),
    row(
        "min-ignores-nan",
        "the uncompared minimum ignoring NaN",
        '"min": _scalar(v.min()) if v.size else None,',
        '"min": _scalar(np.nanmin(v)) if v.size else None,',
        "S13e",
        "S0",
    ),
    row(
        "json-nan-string",
        'the JSON\'s "nan" written "NaN"',
        _SCALAR_TAIL,
        _SCALAR_TAIL.replace('return "nan"', 'return "NaN"'),
        "S13e",
        "S0",
    ),
    row(
        "json-inf-strings",
        'the JSON\'s "inf" and "-inf" written "Infinity"',
        _SCALAR_TAIL,
        _SCALAR_TAIL.replace(
            '"inf" if value > 0 else "-inf"', '"Infinity" if value > 0 else "-Infinity"'
        ),
        "S13e",
        "S0",
    ),
    # --- The printed per-snapshot table -----------------------------------------------
    row(
        "stdout-result-inverted",
        "the printed result column inverted",
        '                "pass" if t["passed"] else "fail",',
        '                "fail" if t["passed"] else "pass",',
        "S0 S1g",
        "S1b",
    ),
    row(
        "stdout-m-is-n-ref",
        "the printed M column showing N_ref",
        '                t["matched"],\n                "pass"',
        '                t["n_ref"],\n                "pass"',
        "S1g S1f",
        "S0",
    ),
    row(
        "stdout-failed-truncated",
        "the printed failed list cut at one",
        'shown = ", ".join(failed[:6])',
        'shown = ", ".join(failed[:1])',
        "S1f",
        "S1g",
    ),
    # --- Outputs, errors and the command line -----------------------------------------
    row(
        "json-written-in-place",
        "the JSON written in place, without a temporary file",
        "    tmp = _temporary_beside(path)\n    try:\n"
        '        with open(tmp, "w", encoding="utf-8") as fh:\n            fh.write(text)\n'
        "        os.replace(tmp, path)\n        tmp = None\n    finally:\n"
        "        _discard(tmp)\n",
        '    with open(path, "w", encoding="utf-8") as fh:\n        fh.write(text)\n',
        "S18j S18a",
        "S0",
    ),
    row(
        "outliers-older-file-aborts",
        "the run aborting on an older file at --outliers",
        "        tmp_csv = _temporary_beside(args.outliers)\n",
        "        tmp_csv = _temporary_beside(args.outliers)\n"
        "        if os.path.exists(args.outliers):\n"
        '            raise InstrumentError("an older file at --outliers")\n',
        "S18a",
        "S0",
    ),
    row(
        "temporary-kept",
        "a temporary file never removed",
        "            os.remove(path)",
        "            pass",
        "S18a",
        "S0",
    ),
    row(
        "temporary-dir-unlistable",
        "the temporary's directory left unlistable",
        "            os.remove(path)",
        "            os.chmod(os.path.dirname(path), 0o300)",
        "S18a",
        "S0",
    ),
    row(
        "outliers-before-json",
        "the outliers CSV put in place before the JSON",
        "        write_json(args.json, document)\n        os.replace(tmp_csv, args.outliers)\n",
        "        os.replace(tmp_csv, args.outliers)\n        write_json(args.json, document)\n",
        "S18a",
        "S0",
    ),
    row(
        "unwritable-json-unreported",
        "the unwritable JSON left out of the error message",
        'message = "%s (and the JSON report could not be written: %s: %s)" % (',
        'message = "%s%.0s%.0s" % (',
        "S18a",
        "S0",
    ),
    row(
        "temporary-in-cwd",
        "the temporary file made in the working directory",
        "directory = os.path.dirname(os.path.abspath(path))",
        "directory = os.getcwd()",
        "S18b",
        "S0",
    ),
    row(
        "catch-all-narrowed",
        "the catch-all narrowed to ValueError",
        "    except Exception as exc:  # noqa: BLE001 - any unexpected failure is 'error', "
        "never exit 1",
        "    except ValueError as exc:  # noqa: BLE001 - any unexpected failure is 'error', "
        "never exit 1",
        "S18b",
        "S0",
    ),
    row(
        "error-printed-otherwise",
        "the printed error line differing from the JSON's",
        'print("verdict: error: %s" % message)',
        'print("verdict: error: unrelated failure")',
        "S18b",
        "S0",
    ),
    row(
        "import-error-ignored",
        "the import error not reported",
        "if _IMPORT_ERROR is not None:",
        "if False:",
        "S18c",
        "S0",
    ),
    row(
        "same-file-phrase",
        "the same-file usage error replaced by another",
        "        parser.error(%s)" % _SAME_FILE_PHRASE,
        _unrelated_usage("        ", _SAME_FILE_PHRASE),
        "S18d",
        "S0",
    ),
    row(
        "same-file-accepted",
        "--json and --outliers naming one file accepted",
        'if _same_file(outputs["--json"], outputs["--outliers"]):',
        "if False:",
        "S18d",
        "S0",
    ),
    row(
        "input-file-phrase",
        "the input-file usage error replaced by another",
        "                parser.error(%s)" % _INPUT_PHRASE,
        _unrelated_usage("                ", _INPUT_PHRASE),
        "S18e S18f",
        "S0",
    ),
    row(
        "reference-output-accepted",
        "an output naming the reference accepted",
        '        (os.path.realpath(args.reference), "--reference"),\n',
        "",
        "S18e",
        "S0",
    ),
    row(
        "partition-output-accepted",
        "an output naming a candidate partition accepted",
        "inputs.append((os.path.realpath(os.path.join(args.candidate, name)), "
        '"candidate " + name))',
        'inputs.append(("", "candidate " + name))',
        "S18f",
        "S0",
    ),
    row(
        "new-partition-phrase",
        "the new-partition usage error replaced by another",
        "            parser.error(%s)" % _PARTITION_PHRASE,
        _unrelated_usage("            ", _PARTITION_PHRASE),
        "S18g",
        "S0",
    ),
    row(
        "new-partition-accepted",
        "an output adding a partition accepted",
        "if in_candidate and pattern.fullmatch(os.path.basename(path)):",
        "if False:",
        "S18g",
        "S0",
    ),
    row(
        "basename-ignored",
        "--basename ignored",
        "paths = candidate_partition_files(args.candidate, args.basename, args.partitions)",
        'paths = candidate_partition_files(args.candidate, "model", args.partitions)',
        "S18h",
        "S0",
    ),
    row(
        "basename-default",
        "the default basename galaxies",
        '"--basename", default="model"',
        '"--basename", default="galaxies"',
        "S18i",
        "S18h",
    ),
    row(
        "partition-error-uncaught",
        "the rule-2 error raised as ValueError",
        '        raise InstrumentError(\n            "candidate directory %s must hold exactly',
        '        raise ValueError(\n            "candidate directory %s must hold exactly',
        "S18i",
        "S0",
    ),
    row(
        "program-name",
        "argparse's program name changed",
        'prog="compare_sage26.py",',
        'prog="compare.py",',
        "S18d S18e S18f S18g",
        "S0",
    ),
)


def occurrences(text, old):
    return text.count(old)


def validate_table(rows):
    """Problems with the table itself (a duplicate id, a row naming no control, a control
    both named and witness), as messages."""
    problems, seen = [], set()
    for r in rows:
        if r.id in seen:
            problems.append("row %s given twice" % r.id)
        seen.add(r.id)
        if not r.missed or not r.met:
            problems.append("row %s names no control or no witness" % r.id)
        if set(r.missed) & set(r.met):
            problems.append("row %s names a control as both MISSED and MET" % r.id)
        if not r.old or r.old == r.new:
            problems.append("row %s changes nothing" % r.id)
    return problems


def listing(root):
    """``{relative path: SHA-256}`` of every file under ``root`` and the bytecode under it
    (``__pycache__`` directories and ``*.pyc`` files)."""
    digests, bytecode = {}, []
    for directory, subdirs, files in os.walk(root):
        subdirs.sort()
        bytecode.extend(os.path.join(directory, d) for d in subdirs if d == "__pycache__")
        for name in sorted(files):
            path = os.path.join(directory, name)
            if name.endswith(".pyc"):
                bytecode.append(path)
            with open(path, "rb") as fh:
                digests[os.path.relpath(path, root)] = hashlib.sha256(fh.read()).hexdigest()
    return digests, sorted(set(bytecode))


def make_listable(top):
    """Give every directory under ``top`` owner read, write and search permission (a
    mutation can leave one unlistable), so that the build can be inspected or removed."""
    os.chmod(top, 0o700)
    for directory, subdirs, _ in os.walk(top):
        for d in subdirs:
            path = os.path.join(directory, d)
            if not os.path.islink(path):
                os.chmod(path, 0o700)


def release(root, path, keep):
    """Remove one row's build directory ``path``, a subdirectory this run created under
    its own temporary ``root``; with ``keep``, leave it. Nothing else is ever removed."""
    if os.path.dirname(os.path.abspath(path)) != os.path.abspath(root):
        raise RuntimeError("refusing to remove %s: not a build under %s" % (path, root))
    make_listable(path)
    if not keep:
        shutil.rmtree(path)


def judge(copy, build, control):
    """``MET``, ``MISSED`` or a description of anything else, for one control run by the
    copy's ``run_control.py``."""
    cdir = os.path.join(build, control)
    if not os.path.isfile(os.path.join(cdir, "expect.json")):
        return "not built"
    proc = subprocess.run(
        [sys.executable, os.path.join(copy, "controls", "run_control.py"), cdir],
        env=CHILD_ENV,
        cwd=os.path.dirname(build),
        capture_output=True,
        text=True,
    )
    with open(os.path.join(os.path.dirname(build), "judge-%s.log" % control), "w") as fh:
        fh.write(proc.stdout + proc.stderr)
    lines = proc.stdout.strip().splitlines()
    last = lines[-1].strip() if lines else ""
    if proc.returncode == 0 and last == "result: MET":
        return "MET"
    if proc.returncode == 1 and last.startswith("result: MISSED"):
        return "MISSED"
    return "judge exit %d, last line %r" % (proc.returncode, last)


def prepare(root, name, mutation):
    """Copy the instrument into ``root/name``, apply ``mutation`` (a row or None), compile
    the comparator and build the synthetic controls. Returns ``(copy, build, problem)``,
    ``problem`` None when the controls were built."""
    work = os.path.join(root, name)
    os.mkdir(work)
    copy = os.path.join(work, "tools")
    shutil.copytree(INSTRUMENT, copy, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    comparator = os.path.join(copy, COMPARATOR)
    if mutation is not None:
        with open(comparator, encoding="utf-8") as fh:
            text = fh.read()
        count = occurrences(text, mutation.old)
        if count != 1:
            return copy, None, "refused: its text occurs %d times in the comparator" % count
        with open(comparator, "w", encoding="utf-8") as fh:
            fh.write(text.replace(mutation.old, mutation.new))
    try:
        py_compile.compile(comparator, cfile=os.path.join(work, "compile-check.pyc"), doraise=True)
    except py_compile.PyCompileError as exc:
        return copy, None, "the mutated comparator does not compile (%s)" % exc.msg.strip()
    build = os.path.join(work, "controls")
    os.mkdir(build)
    for script in ("make_fixture.py", "alter_map.py"):
        proc = subprocess.run(
            [
                sys.executable,
                os.path.join(copy, "controls", script),
                "--out",
                build,
                "--comparator",
                comparator,
            ],
            env=CHILD_ENV,
            cwd=work,
            capture_output=True,
            text=True,
        )
        with open(os.path.join(work, "build-%s.log" % script), "w") as fh:
            fh.write(proc.stdout + proc.stderr)
        if proc.returncode != 0:
            tail = (proc.stdout + proc.stderr).strip().splitlines()[-1:] or [""]
            return copy, None, "%s exited %d (%s)" % (script, proc.returncode, tail[0])
    return copy, build, None


def run_row(root, r, keep):
    """Run one row; returns ``(killed, line)``."""
    copy, build, problem = prepare(root, r.id, r)
    if problem is None:
        missed = {c: judge(copy, build, c) for c in r.missed}
        met = {c: judge(copy, build, c) for c in r.met}
        bad = ["%s %s (expected MISSED)" % (c, v) for c, v in missed.items() if v != "MISSED"]
        bad += ["witness %s %s (expected MET)" % (c, v) for c, v in met.items() if v != "MET"]
        problem = "; ".join(bad) or None
    release(root, os.path.join(root, r.id), keep)
    if problem is None:
        return True, "killed      %-34s %s: MISSED %s; witnesses MET %s" % (
            r.id,
            r.what,
            " ".join(r.missed),
            " ".join(r.met),
        )
    return False, "NOT KILLED  %-34s %s: %s" % (r.id, r.what, problem)


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="mutation_table.py",
        description="Run the comparator's mutation table (see the module docstring).",
    )
    parser.add_argument("--rows", help="comma-separated row ids to run (default: every row)")
    parser.add_argument("--keep", action="store_true", help="keep every row's build")
    parser.add_argument("--list", action="store_true", help="print each row's text count and exit")
    args = parser.parse_args(argv)

    problems = validate_table(ROWS)
    if problems:
        for p in problems:
            print("mutation_table.py: table: %s" % p)
        return 2
    by_id = {r.id: r for r in ROWS}
    if args.rows:
        wanted = [s.strip() for s in args.rows.split(",") if s.strip()]
        unknown = [w for w in wanted if w not in by_id]
        if unknown:
            print("mutation_table.py: unknown rows %s" % unknown, file=sys.stderr)
            return 2
        rows = [by_id[w] for w in wanted]
    else:
        rows = list(ROWS)

    with open(os.path.join(INSTRUMENT, COMPARATOR), encoding="utf-8") as fh:
        source = fh.read()
    if args.list:
        counts = [(r.id, occurrences(source, r.old)) for r in rows]
        for rid, n in counts:
            print("%-34s %d" % (rid, n))
        return 0 if all(n == 1 for _, n in counts) else 1

    start = time.monotonic()
    before = listing(INSTRUMENT)
    root = tempfile.mkdtemp(prefix="mutation-table-")
    print("instrument: %s" % INSTRUMENT)
    print("temporary root: %s%s" % (root, " (builds kept)" if args.keep else ""))
    print("rows: %d" % len(rows))
    sys.stdout.flush()

    controls = sorted({c for r in rows for c in r.missed + r.met})
    copy, build, problem = prepare(root, "unmutated", None)
    if problem is None:
        verdicts = {c: judge(copy, build, c) for c in controls}
        not_met = ["%s %s" % (c, v) for c, v in verdicts.items() if v != "MET"]
        problem = ("controls not MET: " + "; ".join(not_met)) if not_met else None
    release(root, os.path.join(root, "unmutated"), args.keep)
    clean = problem is None
    if clean:
        print("unmutated copy: all %d named and witness controls MET" % len(controls))
    else:
        print("unmutated copy: NOT CLEAN: %s" % problem)
    sys.stdout.flush()

    killed = []
    if clean:
        for r in rows:
            ok, line = run_row(root, r, args.keep)
            killed.append(ok)
            print(line)
            sys.stdout.flush()
    if not args.keep:
        os.rmdir(root)

    after = listing(INSTRUMENT)
    unchanged = after == before
    if not unchanged:
        changed = sorted(set(before[0].items()) ^ set(after[0].items()))
        print("the tracked instrument changed during the run: %s" % changed[:10])
        if after[1]:
            print("bytecode under the tracked instrument: %s" % after[1][:10])
    survivors = [r.id for r, ok in zip(rows, killed, strict=False) if not ok]
    minutes, seconds = divmod(int(time.monotonic() - start), 60)
    print(
        "mutation table: %d of %d rows killed%s; unmutated copy %s; tracked instrument %s; "
        "%d min %02d s"
        % (
            sum(killed),
            len(rows),
            (" (not killed: %s)" % " ".join(survivors)) if survivors else "",
            "clean" if clean else "NOT CLEAN (no row run)",
            "unchanged" if unchanged else "CHANGED",
            minutes,
            seconds,
        )
    )
    return 0 if clean and unchanged and all(killed) and len(killed) == len(rows) else 1


if __name__ == "__main__":
    sys.exit(main())
