#!/usr/bin/env python3
"""
Per-Snapshot Array Property Integration Tests

Validates: a per-snapshot galaxy property through real runs of the selected package's test
build, on the framework fixture's TestFixtureHistory (one float per snapshot of the compiled
snapshot list, test builds only), and its reading back through the plot package's readers

The framework fixture test_fixture runs as process_full_halo in pre_timestep. With its
TestFixtureWriteHistory parameter set to 1 it writes s + 1 into element s of every Type 0 row
it processes at snapshot s, and -(s + 1) into element s of every record it creates there
(TestFixtureCreateRecords). Inheritance copies the whole galaxy record, so for a row written
at output snapshot s:

  - a tree row's non-zero elements are k + 1 at the snapshots k <= s at which its lineage was
    a Type 0 row the fixture processed, and element s is s + 1 exactly when the row is Type 0;
  - a created row holds exactly one non-zero element, -(c + 1) at its creation snapshot c <= s;
  - every element past s is 0.

The run files are derived from a committed one: on mini-millennium-horizontal, the package
that owns it, the forest_blocks fixture's run file
(simulations/mini-millennium-horizontal/_tests/input/forest_blocks_halos-only.yaml, with
model.name set to the compiled model); on every other package, vertical or horizontal, the
package's committed test fixture through the generated core test_hdf5.yaml, as
test_record_creation.py selects it. A run file naming another simulation is refused at
start-up, so the forest_blocks file cannot run on any other package. Every derived run file
and its output are written under one temporary directory, removed at the end.

Test cases:
  - test_history_is_inherited: every tree row at the last output snapshot obeys the rule
    above; some hold an element written at an earlier snapshot and some s + 1 at s
  - test_created_records_hold_their_creation_snapshot: on the round-trip run, some created
    rows were created at the last output snapshot s itself
  - test_array_history_checker_reports_known_bad_files: tests/framework/array_history.py's
    check_array_history, the checker the distributed gate applies to its serial reference,
    accepts a synthetic master file that obeys the rule and reports each way of breaking it
    (no build or run needed)
  - test_startup_guard_refuses_a_longer_list: a snapshot list one entry longer than the
    compiled length is refused naming both counts and the list's path; the committed
    fixture's own list is accepted
  - test_history_is_zero_by_default: without TestFixtureWriteHistory every element of every
    row at every output snapshot is 0
  - test_round_trip: a run writing several output snapshots, read back through
    plot/mimic-plot/hdf5_reader.py, gives TestFixtureHistory the shape (ngal, N) with N the
    compiled MIMIC_SNAPSHOT_ARRAY_LENGTH; every row, tree and created, obeys the rule above at
    its snapshot, and a row present at two output snapshots holds at the later one, unchanged,
    every element it held at the earlier one
  - test_binary_round_trip: on a vertical package, the same run written as binary and read
    through plot/mimic-plot/output_schema.py's binary dtype gives every snapshot's array the
    shape (ngal, N), equal to the HDF5 one row for row by UniqueGalaxyID (not applicable on
    a horizontal package, which writes HDF5 output only)
  - test_chunks_write_identical_history: on a horizontal package, the run at
    input.forest_chunks 1, 2 and 3 writes identical TestFixtureHistory rows at every output
    snapshot, matched by UniqueGalaxyID (not applicable on a vertical package, whose driver
    has no forest chunks)
  - test_length_follows_the_simulation: the output's width, in the schema and in the HDF5
    table, is the length scripts/snapshot_arrays.py resolves for the compiled package (64 for
    mini-millennium and mini-millennium-horizontal, 50 for micro-uchuu)

Each checker is also applied to a deliberately corrupted copy of the data it accepted (a
zeroed column, a column shifted by one snapshot, an array left at its initial value, a
binary dtype built from a schema with the field's offset or shape altered, a perturbed
element in one chunked output, another package's length), which it must reject, so a pass
cannot come from a checker that accepts anything. The row rules themselves are the shared
implementation in tests/framework/array_history.py.

The runs are made once each (_run caches them by name): "history" (also the length test's),
"plain", the round-trip runs in each format (also the created-record test's) and one run per
forest_chunks value.
"""

import copy
import functools
import re
import shutil
import sys
import tempfile
from itertools import pairwise
from pathlib import Path
from typing import NamedTuple

import h5py
import numpy as np
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "tests"))
sys.path.insert(0, str(REPO_ROOT / "scripts"))
sys.path.insert(0, str(REPO_ROOT / "plot" / "mimic-plot"))

from framework import (  # noqa: E402
    MIMIC_EXE,
    TestNotApplicable,
    TestSkipped,
    check_no_memory_leaks,
    compiled_model,
    compiled_simulation,
    core_input_file,
    create_test_param_file,
    run_mimic,
    run_test_suite,
    selected_package_is_horizontal,
)
from framework.array_history import (  # noqa: E402
    ARRAY_COUNTS,
    check_array_history,
    created_row_violations,
    tree_row_violations,
    violation_summary,
)
from hdf5_reader import read_hdf5_snapshot  # noqa: E402
from output_schema import dtype_from_schema, load_schema  # noqa: E402
from snapshot_arrays import (  # noqa: E402
    count_snapshot_entries,
    resolve_snapshot_array_length,
    snapshot_list_path,
)

FIELD = "TestFixtureHistory"

#: The package that owns the forest_blocks fixture, and its run file.
FOREST_BLOCKS_PACKAGE = "mini-millennium-horizontal"
FOREST_BLOCKS_RUN_FILE = (
    REPO_ROOT
    / "simulations"
    / FOREST_BLOCKS_PACKAGE
    / "_tests"
    / "input"
    / "forest_blocks_halos-only.yaml"
)

#: The fixture's two mandatory parameters, as the existing fixture tests set them.
FIXTURE_PARAMS = {"TestFixtureDummyParameter": 0.25, "TestFixtureEnableLogging": 0}

#: The fixture parameters that write the array into every Type 0 row, and those that also create a
#: record per Type 0 row.
HISTORY_PARAMS = {"TestFixtureWriteHistory": 1}
RECORDS_PARAMS = {"TestFixtureWriteHistory": 1, "TestFixtureCreateRecords": 1}

#: The per-snapshot length each of these packages' snapshot lists gives.
EXPECTED_LENGTHS = {"mini-millennium": 64, "mini-millennium-horizontal": 64, "micro-uchuu": 50}

#: The forest_chunks values the chunk test compares, the first being the unchunked run.
FOREST_CHUNKS = (1, 2, 3)

#: The generated header defining the compiled per-snapshot length.
PROPERTY_DEFS = REPO_ROOT / "src" / "include" / "generated" / "property_defs.h"
_ARRAY_LENGTH_DEFINE = re.compile(r"^#define MIMIC_SNAPSHOT_ARRAY_LENGTH (\d+)$", re.MULTILINE)

#: The horizontal driver's partition headline for a run on one task in more than one chunk.
_CHUNKED_PARTITION = re.compile(r"Chunked horizontal partition: .* in (\d+) chunks each")

_SNAP_GROUP = re.compile(r"^Snap_?(\d+)$")
#: read_snap_list()'s verbose line (src/core/init.c), logged once the list is accepted.
_FOUND_SNAPSHOTS = re.compile(r"Found (\d+) defined times in snaplist")

_temp_root = []


def _temp_dir():
    if not _temp_root:
        _temp_root.append(Path(tempfile.mkdtemp(prefix="mimic_snapshot_arrays_")))
    return _temp_root[0]


def _compiled_list():
    """The compiled package's snapshot list and its entry count, as the generator resolves it."""
    path = snapshot_list_path(REPO_ROOT / "simulations" / compiled_simulation())
    return path, count_snapshot_entries(path)


def _derived_run_file(name, model_params, input_overrides=None, output_overrides=None):
    """Write a run file derived from the selected committed one; return (run file, output dir).

    test_fixture is the only module, process_full_halo in pre_timestep, with model_params
    added to its two mandatory parameters; output is HDF5 under the temporary directory
    unless output_overrides says otherwise.
    """
    if not MIMIC_EXE.exists():
        raise TestSkipped("Mimic not built")
    params = dict(FIXTURE_PARAMS, **model_params)
    temp_dir = _temp_dir()

    if compiled_simulation() == FOREST_BLOCKS_PACKAGE:
        config = yaml.safe_load(FOREST_BLOCKS_RUN_FILE.read_text())
        config["model"]["name"] = compiled_model()
        output_dir = temp_dir / name
        output_dir.mkdir(parents=True, exist_ok=True)
        config["output"]["output_directory"] = str(output_dir)
        config["output"]["output_format"] = "hdf5"
        config["modules"] = {
            "pre_timestep": [{"test_fixture": "process_full_halo"}],
            "parameters": params,
        }
        param_file = temp_dir / f"{name}.yaml"
    else:
        ref = core_input_file("test_hdf5.yaml")  # skips for a package with no committed fixture
        param_file, output_dir, _ = create_test_param_file(
            name,
            phase_config={"pre_timestep": [("test_fixture", "process_full_halo")]},
            model_params=params,
            ref_param_file=ref,
            temp_dir=temp_dir,
            output_format="hdf5",
        )
        param_file = Path(param_file)
        output_dir = Path(output_dir)
        config = yaml.safe_load(param_file.read_text())

    if input_overrides:
        if not isinstance(config.get("input"), dict):
            config["input"] = {}
        config["input"].update(input_overrides)
    if output_overrides:
        config["output"].update(output_overrides)
    param_file.write_text(yaml.safe_dump(config, sort_keys=False))
    return param_file, output_dir


class DerivedRun(NamedTuple):
    """A successful run of a derived run file: its log, output directory and run configuration."""

    log: str
    output_dir: Path
    config: dict


_runs = {}


def _run(name, model_params, input_overrides=None, output_overrides=None):
    """The run of the derived run file called ``name``, made on first request (a DerivedRun).

    Asserts the run succeeded and reported no memory leak; a name asked for again with another
    configuration is an error, so two tests cannot share a run by accident.
    """
    config = (model_params, input_overrides, output_overrides)
    if name in _runs:
        cached_config, result = _runs[name]
        if cached_config != config:
            raise ValueError(f"run '{name}' was already made with a different configuration")
        return result
    param_file, output_dir = _derived_run_file(
        name, model_params, input_overrides, output_overrides
    )
    returncode, stdout, stderr = run_mimic(param_file)
    log = stdout + "\n" + stderr
    assert returncode == 0, f"Mimic failed (rc={returncode})\n{log}"
    assert check_no_memory_leaks(log), "the run reports no memory leak"
    result = DerivedRun(log, output_dir, yaml.safe_load(param_file.read_text()))
    _runs[name] = (config, result)
    return result


def _read_snapshots(output_dir):
    """{snapnum: Galaxies rows} over every HDF5 file in output_dir that holds snapshot groups."""
    parts = {}
    for path in sorted(output_dir.glob("*.hdf5")):
        with h5py.File(path, "r") as handle:
            for key in handle.keys():
                match = _SNAP_GROUP.match(key)
                if match and "Galaxies" in handle[key]:
                    parts.setdefault(int(match.group(1)), []).append(handle[key]["Galaxies"][:])
    assert parts, f"no snapshot groups in {output_dir}"
    return {snap: np.concatenate(rows) for snap, rows in parts.items()}


def _last_snapshot(snapshots):
    """The last output snapshot holding at least one row, and its rows."""
    populated = [snap for snap, rows in snapshots.items() if len(rows)]
    assert populated, "no output snapshot holds a row"
    s = max(populated)
    return s, snapshots[s]


# ---------------------------------------------------------------------------
# The rule: tests/framework/array_history.py, summarised as a list of problems (empty when the data
# obey it)
# ---------------------------------------------------------------------------


def tree_problems(rows, s):
    """Violations of the tree-row rule at output snapshot s (rows: UniqueGalaxyID >= 0)."""
    return violation_summary(tree_row_violations(rows[FIELD], rows["Type"] == 0, s))


def created_problems(rows, s):
    """Violations of the created-row rule at output snapshot s (rows: UniqueGalaxyID < 0)."""
    return violation_summary(created_row_violations(rows[FIELD], s))


def _check_with_controls(checker, rows, s, corruptions):
    """Assert checker accepts rows and rejects each corrupted copy of them."""
    problems = checker(rows, s)
    assert not problems, "; ".join(problems)
    for label, corrupt in corruptions.items():
        bad = rows.copy()
        bad[FIELD] = corrupt(bad[FIELD].copy())
        assert checker(bad, s), f"the checker accepts {label} column"
        print(f"  \u2713 known-bad: {label} column is rejected")


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def test_history_is_inherited():
    """Every tree row at the last output snapshot obeys the tree-row rule."""
    s, rows = _last_snapshot(_read_snapshots(_run("history", HISTORY_PARAMS).output_dir))
    tree = rows[rows["UniqueGalaxyID"] >= 0]
    assert len(tree), f"no tree row at snapshot {s}"
    history = tree[FIELD]

    inherited = int((history[:, :s] != 0).any(axis=1).sum())
    current = int((history[:, s] == s + 1).sum())
    print(
        f"  snapshot {s}: {len(tree)} tree rows, {history.shape[1]} elements each; "
        f"{inherited} hold an element written at an earlier snapshot, {current} hold {s + 1} "
        f"at {s}"
    )
    _check_with_controls(
        tree_problems,
        tree,
        s,
        {
            "a zeroed": lambda h: np.zeros_like(h),
            "a shifted": lambda h: np.roll(h, 1, axis=1),
        },
    )
    assert inherited > 0, "no tree row holds an element written at an earlier snapshot"
    assert current > 0, f"no tree row holds {s + 1} at snapshot {s}"


def test_created_records_hold_their_creation_snapshot():
    """The round-trip run's created rows (every one obeys the rule, as test_round_trip checks)
    include some created at the last output snapshot, and the rule rejects an all-zero and a
    shifted copy of them."""
    run, _ = _round_trip_run("hdf5")
    s, rows = _last_snapshot(_read_snapshots(run.output_dir))
    created = rows[rows["UniqueGalaxyID"] < 0]
    assert len(created), f"no created row at snapshot {s}"
    history = created[FIELD]

    at_s = int((history[:, s] == -(s + 1)).sum())
    earlier = int((history[:, :s] != 0).any(axis=1).sum())
    print(
        f"  snapshot {s}: {len(created)} created rows; {at_s} created at {s}, {earlier} at an "
        f"earlier snapshot"
    )
    _check_with_controls(
        created_problems,
        created,
        s,
        {
            "an all-zero (initial-value)": lambda h: np.zeros_like(h),
            "a shifted": lambda h: np.roll(h, 1, axis=1),
        },
    )
    assert at_s > 0, f"no created row was created at snapshot {s}"


#: The synthetic master file of the checker test: width, output snapshots, and the rows each holds.
SYNTHETIC_WIDTH, SYNTHETIC_SNAPSHOTS = 4, (1, 2)


def _synthetic_rows(snap, with_field=True):
    """The rows of one output snapshot that obey the rule: two Type 0 tree rows (the second also
    holding the element written at snapshot 0), a Type 1 tree row holding only that earlier
    element, a record created at ``snap`` and one created at snapshot 0."""
    fields = [("UniqueGalaxyID", "<i8"), ("Type", "<i4")]
    if with_field:
        fields.append((FIELD, "<f4", (SYNTHETIC_WIDTH,)))
    rows = np.zeros(5, dtype=fields)
    rows["UniqueGalaxyID"] = [1, 2, 3, -1, -2]
    rows["Type"] = [0, 0, 1, 0, 0]
    if with_field:
        history = rows[FIELD]
        history[0, snap] = snap + 1
        history[1, 0], history[1, snap] = 1, snap + 1
        history[2, 0] = 1
        history[3, snap] = -(snap + 1)
        history[4, 0] = -1
    return rows


def _synthetic_master(directory, edits=None, with_field=True):
    """A master file holding ``_synthetic_rows`` at each snapshot of SYNTHETIC_SNAPSHOTS in one
    ``Snap<NNN>/File0/Galaxies`` table; ``edits`` ({(row, element): value}) is applied to the array
    at the last snapshot."""
    path = directory / "master.hdf5"
    with h5py.File(path, "w") as handle:
        for snap in SYNTHETIC_SNAPSHOTS:
            rows = _synthetic_rows(snap, with_field)
            if snap == SYNTHETIC_SNAPSHOTS[-1]:
                for (row, element), value in (edits or {}).items():
                    rows[FIELD][row, element] = value
            handle[f"Snap{snap:03d}/File0/Galaxies"] = rows
    return path


#: Each way a file can break the rule at snapshot 2: (case, the edits that break it, a fragment
#: the violations must name). Rows 0 and 1 are Type 0 tree rows, 2 a Type 1 tree row, 3 and 4
#: created rows.
KNOWN_BAD_FILES = [
    ("a Type 0 element zeroed", {(1, 2): 0}, "row 1 (UniqueGalaxyID 2): a Type 0 row holds 0.0"),
    (
        "an all-zero Type 0 tree row",
        {(0, 2): 0},
        "row 0 (UniqueGalaxyID 1): a Type 0 row holds 0.0",
    ),
    ("a tree row's element not k + 1", {(1, 0): 7}, "element 0 is 7.0, not 1"),
    ("a tree row's element past the snapshot", {(1, 3): 4}, "element 3 is 4.0, past the snapshot"),
    ("a Type 1 row holding a value", {(2, 2): 3}, "a row of Type other than 0 holds 3.0"),
    ("a created row holding two elements", {(3, 0): -1}, "holds 2 non-zero elements"),
    ("an all-zero created row", {(3, 2): 0}, "holds 0 non-zero elements"),
    ("a created row with the wrong value", {(3, 2): 3}, "element 2 is 3.0, not -3"),
    (
        "a created row's element past the snapshot",
        {(3, 2): 0, (3, 3): -4},
        "element 3 is non-zero, past the snapshot",
    ),
]


def test_array_history_checker_reports_known_bad_files():
    """check_array_history, the distributed gate's checker, accepts a synthetic master that obeys
    the rule and counts its rows, and reports every way of breaking it, naming the snapshot, the
    row and the element; a table without the array is a violation, not an exception."""
    args = (SYNTHETIC_SNAPSHOTS, SYNTHETIC_WIDTH, FIELD)
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp)
        good = check_array_history(_synthetic_master(directory), *args)
        assert good.violations == [], good.violations
        assert good.rows_checked == {1: 5, 2: 5}, good.rows_checked
        for key in ARRAY_COUNTS:
            assert sum(good.counts[key].values()) > 0, f"{key} counted no row: {good.counts}"

        for case, edits, fragment in KNOWN_BAD_FILES:
            report = check_array_history(_synthetic_master(directory, edits), *args)
            assert report.violations, f"{case}: accepted"
            assert any(
                fragment in line for line in report.violations
            ), f"{case}: no violation names {fragment!r}: {report.violations}"
            assert all(line.startswith("snapshot 2, row ") for line in report.violations), case

        fieldless = _synthetic_master(directory, with_field=False)
        report = check_array_history(fieldless, *args)
        assert [f"has no {FIELD} column" in line for line in report.violations] == [
            True
        ] * 2, report.violations
        wider = check_array_history(_synthetic_master(directory), SYNTHETIC_SNAPSHOTS, 5, FIELD)
        assert wider.violations and "expected (rows, 5)" in wider.violations[0], wider.violations
        absent = check_array_history(
            _synthetic_master(directory), (1, 2, 3), SYNTHETIC_WIDTH, FIELD
        )
        assert absent.violations == [
            "snapshot 3: the master holds no File* group"
        ], absent.violations
        missing = check_array_history(directory / "nothing.hdf5", *args)
        assert missing.violations and "does not exist" in missing.violations[0], missing.violations
    print(f"  \u2713 the good file and {len(KNOWN_BAD_FILES) + 3} known-bad files are judged")


def test_startup_guard_refuses_a_longer_list():
    """A list one entry longer than the compiled length is refused; the fixture's is accepted."""
    compiled_path, compiled_count = _compiled_list()
    scale_factors = [
        float(line.split("#", 1)[0])
        for line in compiled_path.read_text().splitlines()
        if line.split("#", 1)[0].strip()
    ]
    assert len(scale_factors) == compiled_count, "the compiled list parses to its count"
    assert compiled_count >= 2, "the compiled list has two entries to insert between"
    longer = scale_factors[:1] + [0.5 * (scale_factors[0] + scale_factors[1])] + scale_factors[1:]
    assert longer[0] > 0 and all(b > a for a, b in pairwise(longer)), "the longer list is valid"
    longer_path = _temp_dir() / "longer.a_list"
    longer_path.write_text("".join(f"{a:.10g}\n" for a in longer))

    param_file, _ = _derived_run_file(
        "longer_list",
        {},
        input_overrides={"snapshot_list_file": str(longer_path)},
    )
    returncode, stdout, stderr = run_mimic(param_file)
    log = stdout + "\n" + stderr
    assert returncode != 0, f"a {len(longer)}-entry list was accepted:\n{log}"
    refusal = (
        f"Snapshot list '{longer_path}' has {len(longer)} entries, more than the "
        f"{compiled_count} elements of this build's per-snapshot galaxy properties"
    )
    assert refusal in log, f"expected the refusal naming both counts and the path:\n{log}"
    print(f"  ✓ {len(longer)}-entry list refused: {refusal}")

    log = _run("plain", {}).log  # the derived committed fixture run, which succeeded
    found = _FOUND_SNAPSHOTS.search(log)
    assert found, f"the run logs its snapshot list's length:\n{log}"
    fixture_count = int(found.group(1))
    assert fixture_count <= compiled_count, "an accepted list is not longer than the compiled one"
    print(
        f"  ✓ committed fixture run accepted: {fixture_count} snapshots against "
        f"{compiled_count} compiled"
    )


def test_history_is_zero_by_default():
    """Without TestFixtureWriteHistory every element of every output row is 0."""
    snapshots = _read_snapshots(_run("plain", {}).output_dir)
    rows = sum(len(galaxies) for galaxies in snapshots.values())
    nonzero = sum(int((galaxies[FIELD] != 0).any(axis=1).sum()) for galaxies in snapshots.values())
    print(
        f"  {rows} rows over {len(snapshots)} output snapshots, {nonzero} with a non-zero element"
    )
    assert rows > 0, "the run wrote no row"
    assert nonzero == 0, f"{nonzero} rows hold a non-zero {FIELD} without the parameter"


# ---------------------------------------------------------------------------
# Reading back through the plot package's readers
# ---------------------------------------------------------------------------


def _compiled_array_length():
    """MIMIC_SNAPSHOT_ARRAY_LENGTH as the generated property_defs.h of this build defines it."""
    match = _ARRAY_LENGTH_DEFINE.search(PROPERTY_DEFS.read_text())
    assert match, f"{PROPERTY_DEFS} defines MIMIC_SNAPSHOT_ARRAY_LENGTH in a test build"
    return int(match.group(1))


def _round_trip_snapshots(config):
    """Output snapshots for the round trip: the run file's own, or three when it names one.

    A single output snapshot s (the generated core run files write only the last) becomes
    s, s - 1 and s // 2, so rows can be followed between output snapshots.
    """
    listed = config["output"]["snapshot_list"]
    if len(listed) > 1:
        return list(listed)
    last = int(listed[0])
    return sorted({last, last - 1, last // 2} - {-1}, reverse=True)


def _read_hdf5_through_reader(output_dir, config, snapshots):
    """{snapnum: rows} read through hdf5_reader.read_hdf5_snapshot from the run's master file."""
    master = output_dir / f"{config['output']['output_filename']}.hdf5"
    assert master.is_file(), f"the run wrote its master file {master}"
    result = {}
    for snap in snapshots:
        rows = read_hdf5_snapshot(master, snap)
        assert rows is not None, f"hdf5_reader read no Snap{snap:03d} from {master}"
        result[snap] = rows
    return result


def _read_binary_file(path, dtype, count=None):
    """The records of one binary galaxy file read with dtype: all of them, or the first count.

    A file is a header (int32 Ntrees, int32 TotHalos, Ntrees int32 halo counts) and then
    TotHalos records.
    """
    with path.open("rb") as handle:
        ntrees, total = (int(v) for v in np.fromfile(handle, np.int32, 2))
        per_tree = np.fromfile(handle, np.int32, ntrees)
        assert int(per_tree.sum()) == total, f"{path.name}: inconsistent header"
        wanted = total if count is None else min(count, total)
        rows = np.fromfile(handle, dtype, wanted)
    assert len(rows) == wanted, f"{path.name}: read {len(rows)} of {wanted} records"
    return rows


def _binary_files_by_snapshot(output_dir, config, dtype):
    """{snapnum: [binary galaxy files]}, each file's snapshot read from its first record.

    The files are <output_filename>_z<redshift>_<file>, each holding one output snapshot.
    """
    files = {}
    paths = sorted(output_dir.glob(f"{config['output']['output_filename']}_z*"))
    assert paths, f"no binary galaxy file in {output_dir}"
    for path in paths:
        first = _read_binary_file(path, dtype, count=1)
        if len(first):
            files.setdefault(int(first["SnapNum"][0]), []).append(path)
    return files


def _read_binary_snapshot(paths, dtype, snap):
    """The rows of one output snapshot, every one of its binary files concatenated."""
    rows = np.concatenate([_read_binary_file(path, dtype) for path in paths])
    assert (rows["SnapNum"] == snap).all(), f"a binary file of snapshot {snap} holds another"
    return rows


def _by_id(rows):
    """rows sorted by UniqueGalaxyID, asserting the IDs are unique."""
    ids = rows["UniqueGalaxyID"]
    assert len(np.unique(ids)) == len(ids), "UniqueGalaxyID is unique within a snapshot"
    return rows[np.argsort(ids, kind="stable")]


def history_mismatches(reference, other):
    """Differences in TestFixtureHistory between two {snapnum: rows} readings of one run.

    Rows are matched by UniqueGalaxyID; returns a list of problems, empty when every
    snapshot holds the same rows with equal arrays of equal shape.
    """
    problems = []
    if set(reference) != set(other):
        return [f"snapshots differ: {sorted(reference)} against {sorted(other)}"]
    for snap in sorted(reference):
        a, b = _by_id(reference[snap]), _by_id(other[snap])
        if not np.array_equal(a["UniqueGalaxyID"], b["UniqueGalaxyID"]):
            problems.append(f"snapshot {snap}: the two hold different galaxies")
        elif a[FIELD].shape != b[FIELD].shape:
            problems.append(f"snapshot {snap}: shapes {a[FIELD].shape} and {b[FIELD].shape}")
        elif not np.array_equal(a[FIELD], b[FIELD]):
            rows = int((a[FIELD] != b[FIELD]).any(axis=1).sum())
            problems.append(f"snapshot {snap}: {rows} rows hold different arrays")
    return problems


def carried_history_violations(snapshots):
    """Rows whose earlier elements changed between two output snapshots.

    A row present (by UniqueGalaxyID) at output snapshots s1 < s2 must hold at s2 every
    element 0..s1 it held at s1: nothing resets an inherited array.
    """
    problems = []
    ordered = sorted(snapshots)
    for s1, s2 in pairwise(ordered):
        a, b = snapshots[s1], snapshots[s2]
        _, ia, ib = np.intersect1d(
            a["UniqueGalaxyID"], b["UniqueGalaxyID"], assume_unique=True, return_indices=True
        )
        changed = (a[FIELD][ia, : s1 + 1] != b[FIELD][ib, : s1 + 1]).any(axis=1)
        if changed.any():
            problems.append(
                f"{int(changed.sum())} rows present at {s1} and {s2} changed elements 0..{s1}"
            )
    return problems


def rule_violations(snapshots):
    """Violations of the tree-row and created-row rules at every output snapshot."""
    problems = []
    for snap, rows in sorted(snapshots.items()):
        created = rows["UniqueGalaxyID"] < 0
        problems += [f"snapshot {snap}: {p}" for p in tree_problems(rows[~created], snap)]
        problems += [f"snapshot {snap}: {p}" for p in created_problems(rows[created], snap)]
    return problems


@functools.cache
def _round_trip_list():
    """The round-trip output snapshots, from the derived run file as it stands (not run)."""
    unmodified, _ = _derived_run_file("round_trip_unmodified", RECORDS_PARAMS)
    return _round_trip_snapshots(yaml.safe_load(unmodified.read_text()))


def _round_trip_run(output_format):
    """The round-trip run in output_format and its output snapshots: (DerivedRun, snapshots).

    Both formats write the same output snapshots, tree and created rows, from the same derived
    run file.
    """
    snapshots = _round_trip_list()
    output = {"snapshot_list": snapshots, "output_format": output_format}
    return _run(f"round_trip_{output_format}", RECORDS_PARAMS, None, output), snapshots


def test_round_trip():
    """TestFixtureHistory reads back whole through hdf5_reader, obeying the rule row by row."""
    run, snapshots = _round_trip_run("hdf5")
    hdf5 = _read_hdf5_through_reader(run.output_dir, run.config, snapshots)

    n = _compiled_array_length()
    rows = sum(len(r) for r in hdf5.values())
    nonzero = sum(int((r[FIELD] != 0).sum()) for r in hdf5.values())
    for snap, galaxies in sorted(hdf5.items()):
        assert galaxies[FIELD].shape == (len(galaxies), n), (
            f"snapshot {snap}: {FIELD} has shape {galaxies[FIELD].shape}, not "
            f"({len(galaxies)}, {n})"
        )
    assert rows > 0 and nonzero > 0, "the run wrote rows holding values"
    print(
        f"  HDF5 through hdf5_reader: snapshots {snapshots}, {rows} rows of shape (ngal, {n}), "
        f"{nonzero} non-zero elements"
    )
    problems = rule_violations(hdf5) + carried_history_violations(hdf5)
    assert not problems, "; ".join(problems)

    # Each control corrupts a copy of the least data that shows it: one snapshot's rows for
    # the shifted column, the latest snapshot's beside the (unaltered) earliest one's for the
    # dropped element.
    earliest, latest = min(hdf5), max(hdf5)
    shifted = hdf5[latest].copy()
    shifted[FIELD] = np.roll(shifted[FIELD], 1, axis=1)
    assert rule_violations({latest: shifted}), "the rule accepts a shifted column"
    del shifted
    print(f"  ✓ known-bad: snapshot {latest}'s column shifted by one snapshot is rejected")

    later = hdf5[latest].copy()
    present = np.isin(later["UniqueGalaxyID"], hdf5[earliest]["UniqueGalaxyID"])
    held = present & (later[FIELD][:, : earliest + 1] != 0).any(axis=1)
    assert held.any(), f"some row at {latest} carries an element written by {earliest}"
    row = int(np.flatnonzero(held)[0])
    k = int(np.flatnonzero(later[FIELD][row, : earliest + 1])[0])
    later[FIELD][row, k] = 0
    dropped = carried_history_violations({earliest: hdf5[earliest], latest: later})
    del later
    assert dropped, "a dropped earlier element is accepted"
    print(
        f"  ✓ known-bad: element {k} of one row zeroed at snapshot {latest} (held at {earliest}) "
        f"is rejected"
    )


def test_binary_round_trip():
    """Binary output read through the schema's binary dtype equals the HDF5 output."""
    if selected_package_is_horizontal():
        raise TestNotApplicable(
            f"selected package {compiled_simulation()} is horizontal, which writes HDF5 output "
            f"only; this test compares binary output with HDF5"
        )
    hdf5_run, snapshots = _round_trip_run("hdf5")
    binary_run, _ = _round_trip_run("binary")
    hdf5_dir, hdf5_config = hdf5_run.output_dir, hdf5_run.config
    binary_dir, binary_config = binary_run.output_dir, binary_run.config
    schema = load_schema(binary_dir)
    dtype = dtype_from_schema(schema, binary=True)
    files = _binary_files_by_snapshot(binary_dir, binary_config, dtype)
    assert sorted(files) == sorted(snapshots), f"binary snapshots {sorted(files)}"

    # One snapshot at a time, so only one snapshot's rows of each format are held.
    n = _compiled_array_length()
    rows = nonzero = 0
    for snap in snapshots:
        hdf5 = _read_hdf5_through_reader(hdf5_dir, hdf5_config, [snap])
        binary = {snap: _read_binary_snapshot(files[snap], dtype, snap)}
        shape = binary[snap][FIELD].shape
        assert shape == (len(binary[snap]), n), f"binary snapshot {snap}: {FIELD} has {shape}"
        problems = history_mismatches(hdf5, binary)
        assert not problems, "binary against HDF5: " + "; ".join(problems)
        rows += len(binary[snap])
        nonzero += int((binary[snap][FIELD] != 0).sum())
        del hdf5, binary
    print(
        f"  binary through output_schema's dtype: snapshots {snapshots}, {rows} rows, "
        f"{nonzero} non-zero elements, equal to HDF5 row for row"
    )

    (entry,) = [field for field in schema["fields"] if field["name"] == FIELD]
    assert entry["shape"] == [n], f"the schema gives {FIELD} the shape [{n}]"
    # The schema controls read one snapshot, the earliest (the fewest rows).
    snap = min(snapshots)
    hdf5 = _read_hdf5_through_reader(hdf5_dir, hdf5_config, [snap])
    for label, alter in {
        "an offset 4 bytes early": lambda f: f.update(offset=f["offset"] - 4),
        f"a shape [{n - 1}]": lambda f: f.update(shape=[n - 1]),
    }.items():
        bad_schema = copy.deepcopy(schema)
        alter(next(f for f in bad_schema["fields"] if f["name"] == FIELD))
        bad = {
            snap: _read_binary_snapshot(
                files[snap], dtype_from_schema(bad_schema, binary=True), snap
            )
        }
        caught = history_mismatches(hdf5, bad)
        del bad
        assert caught, f"a schema with {label} is accepted"
        print(f"  ✓ known-bad: a schema with {label} for {FIELD} is caught at snapshot {snap}")


def test_chunks_write_identical_history():
    """input.forest_chunks 1, 2 and 3 write the same TestFixtureHistory for every row."""
    if not selected_package_is_horizontal():
        raise TestNotApplicable(
            "input.forest_chunks belongs to the horizontal driver; the selected package "
            "is vertical"
        )
    runs = {}
    for chunks in FOREST_CHUNKS:
        run = _run(f"chunks_{chunks}", RECORDS_PARAMS, {"forest_chunks": chunks})
        headline = _CHUNKED_PARTITION.search(run.log)
        logged = int(headline.group(1)) if headline else 1
        assert logged == chunks, f"the forest_chunks {chunks} run logs {logged} chunks"
        runs[chunks] = _read_snapshots(run.output_dir)
    reference = runs[FOREST_CHUNKS[0]]
    rows = sum(len(r) for r in reference.values())
    nonzero = sum(int((r[FIELD] != 0).sum()) for r in reference.values())
    assert rows > 0 and nonzero > 0, "the unchunked run wrote rows holding values"
    for chunks in FOREST_CHUNKS[1:]:
        problems = history_mismatches(reference, runs[chunks])
        assert not problems, f"forest_chunks {chunks}: " + "; ".join(problems)
        print(
            f"  ✓ forest_chunks {chunks} equals forest_chunks {FOREST_CHUNKS[0]}: {rows} rows "
            f"over snapshots {sorted(reference)}, {nonzero} non-zero elements"
        )

    bad = copy.deepcopy(runs[FOREST_CHUNKS[-1]])
    snap = max(bad)
    bad[snap][FIELD][0, snap] += 1.0
    assert history_mismatches(reference, bad), "a perturbed chunked column is accepted"
    print(f"  ✓ known-bad: one element perturbed in the forest_chunks {FOREST_CHUNKS[-1]} output")


def width_violations(schema, snapshots, length):
    """Ways the output's TestFixtureHistory width differs from length."""
    (entry,) = [field for field in schema["fields"] if field["name"] == FIELD]
    problems = []
    if entry["shape"] != [length]:
        problems.append(f"the schema gives shape {entry['shape']}, not [{length}]")
    for snap, rows in sorted(snapshots.items()):
        if rows[FIELD].shape[1:] != (length,):
            problems.append(f"snapshot {snap} has width {rows[FIELD].shape[1:]}, not {length}")
    return problems


def test_length_follows_the_simulation():
    """The output's width is the length scripts/snapshot_arrays.py resolves for the package."""
    simulation = compiled_simulation()
    resolved = resolve_snapshot_array_length(REPO_ROOT / "simulations" / simulation).length
    if simulation in EXPECTED_LENGTHS:
        assert (
            resolved == EXPECTED_LENGTHS[simulation]
        ), f"{simulation} resolves {resolved}, not {EXPECTED_LENGTHS[simulation]}"
    run = _run("history", HISTORY_PARAMS)
    snapshots = _read_hdf5_through_reader(
        run.output_dir, run.config, run.config["output"]["snapshot_list"]
    )
    schema = load_schema(run.output_dir)
    problems = width_violations(schema, snapshots, resolved)
    assert not problems, "; ".join(problems)
    print(f"  ✓ {simulation}: {FIELD} is {resolved} wide in the schema and the HDF5 table")

    other = next(sim for sim, length in EXPECTED_LENGTHS.items() if length != resolved)
    other_length = resolve_snapshot_array_length(REPO_ROOT / "simulations" / other).length
    assert width_violations(schema, snapshots, other_length), "another package's length passes"
    print(f"  ✓ known-bad: {other}'s length {other_length} is rejected")


def _cleanup():
    for temp_dir in _temp_root:
        shutil.rmtree(temp_dir, ignore_errors=True)


def main():
    try:
        return run_test_suite(
            [
                test_history_is_inherited,
                test_created_records_hold_their_creation_snapshot,
                test_array_history_checker_reports_known_bad_files,
                test_startup_guard_refuses_a_longer_list,
                test_history_is_zero_by_default,
                test_round_trip,
                test_binary_round_trip,
                test_chunks_write_identical_history,
                test_length_follows_the_simulation,
            ],
            "Per-Snapshot Array Properties (test_snapshot_array_properties.py)",
        )
    finally:
        _cleanup()


if __name__ == "__main__":
    sys.exit(main())
