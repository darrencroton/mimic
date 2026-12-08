#!/usr/bin/env python3
"""
Per-Snapshot Array Property Integration Tests

Validates: a per-snapshot galaxy property through real runs of the selected package's test
build, on the framework fixture's TestFixtureHistory (one float per snapshot of the compiled
snapshot list, test builds only)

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
  - test_created_records_hold_their_creation_snapshot: every created row holds exactly one
    non-zero element, -(c + 1) at c <= s; some were created at s itself
  - test_startup_guard_refuses_a_longer_list: a snapshot list one entry longer than the
    compiled length is refused naming both counts and the list's path; the committed
    fixture's own list is accepted
  - test_history_is_zero_by_default: without TestFixtureWriteHistory every element of every
    row at every output snapshot is 0

Each checker is also applied to a deliberately corrupted copy of the data it accepted (a
zeroed column, a column shifted by one snapshot, an array left at its initial value), which
it must reject, so a pass cannot come from a checker that accepts anything.
"""

import re
import shutil
import sys
import tempfile
from itertools import pairwise
from pathlib import Path

import h5py
import numpy as np
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "tests"))
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from framework import (  # noqa: E402
    MIMIC_EXE,
    TestSkipped,
    check_no_memory_leaks,
    compiled_model,
    compiled_simulation,
    core_input_file,
    create_test_param_file,
    run_mimic,
    run_test_suite,
)
from snapshot_arrays import count_snapshot_entries, snapshot_list_path  # noqa: E402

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

_SNAP_GROUP = re.compile(r"^Snap_?(\d+)$")
#: read_snap_list()'s verbose line (src/core/init.c), logged once the list is accepted.
_FOUND_SNAPSHOTS = re.compile(r"Found (\d+) defined times in snaplist")

_temp_root = []
_runs = {}


def _temp_dir():
    if not _temp_root:
        _temp_root.append(Path(tempfile.mkdtemp(prefix="mimic_snapshot_arrays_")))
    return _temp_root[0]


def _compiled_list():
    """The compiled package's snapshot list and its entry count, as the generator resolves it."""
    path = snapshot_list_path(REPO_ROOT / "simulations" / compiled_simulation())
    return path, count_snapshot_entries(path)


def _derived_run_file(name, model_params, input_overrides=None):
    """Write a run file derived from the selected committed one; return (run file, output dir).

    test_fixture is the only module, process_full_halo in pre_timestep, with model_params
    added to its two mandatory parameters; output is HDF5 under the temporary directory.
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
    param_file.write_text(yaml.safe_dump(config, sort_keys=False))
    return param_file, output_dir


def _run(name, model_params):
    """A successful run of the derived run file (cached by name): (log, snapshots).

    snapshots maps each output snapshot to its Galaxies rows, every output file concatenated.
    """
    if name not in _runs:
        param_file, output_dir = _derived_run_file(name, model_params)
        returncode, stdout, stderr = run_mimic(param_file)
        log = stdout + "\n" + stderr
        assert returncode == 0, f"Mimic failed (rc={returncode})\n{log}"
        assert check_no_memory_leaks(log), "the run reports no memory leak"
        _runs[name] = (log, _read_snapshots(output_dir))
    return _runs[name]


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
# The rule, as checkers returning a list of violations (empty when the data obey it)
# ---------------------------------------------------------------------------


def tree_row_violations(rows, s):
    """Violations of the tree-row rule at output snapshot s (rows: UniqueGalaxyID >= 0)."""
    history = rows[FIELD]
    n = history.shape[1]
    expected = np.arange(1, n + 1, dtype=history.dtype)
    problems = []
    past = np.flatnonzero((history[:, s + 1 :] != 0).any(axis=1))
    if len(past):
        problems.append(f"{len(past)} tree rows hold a non-zero element past snapshot {s}")
    nonzero = history[:, : s + 1] != 0
    wrong = nonzero & (history[:, : s + 1] != expected[: s + 1])
    if wrong.any():
        problems.append(f"{int(wrong.any(axis=1).sum())} tree rows hold a value other than k + 1")
    is_central = rows["Type"] == 0
    if (history[is_central, s] != s + 1).any():
        problems.append(f"a Type 0 tree row does not hold {s + 1} at snapshot {s}")
    if (history[~is_central, s] != 0).any():
        problems.append(f"a tree row of Type other than 0 holds a value at snapshot {s}")
    return problems


def created_row_violations(rows, s):
    """Violations of the created-row rule at output snapshot s (rows: UniqueGalaxyID < 0)."""
    history = rows[FIELD]
    problems = []
    count = (history != 0).sum(axis=1)
    if (count != 1).any():
        problems.append(f"{int((count != 1).sum())} created rows do not hold exactly one value")
        return problems
    c = np.argmax(history != 0, axis=1)
    values = history[np.arange(len(rows)), c]
    if (c > s).any():
        problems.append(f"a created row holds a value past snapshot {s}")
    if (values != -(c + 1).astype(history.dtype)).any():
        problems.append("a created row's value is not -(c + 1) at its snapshot c")
    return problems


def _check_with_controls(checker, rows, s, corruptions):
    """Assert checker accepts rows and rejects each corrupted copy of them."""
    problems = checker(rows, s)
    assert not problems, "; ".join(problems)
    for label, corrupt in corruptions.items():
        bad = rows.copy()
        bad[FIELD] = corrupt(bad[FIELD].copy())
        assert checker(bad, s), f"the checker accepts {label} column"
        print(f"  ✓ known-bad: {label} column is rejected")


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def test_history_is_inherited():
    """Every tree row at the last output snapshot obeys the tree-row rule."""
    _log, snapshots = _run("history", {"TestFixtureWriteHistory": 1})
    s, rows = _last_snapshot(snapshots)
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
        tree_row_violations,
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
    """Every created row holds -(c + 1) at its creation snapshot c and nothing else."""
    _log, snapshots = _run("created", {"TestFixtureWriteHistory": 1, "TestFixtureCreateRecords": 1})
    s, rows = _last_snapshot(snapshots)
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
        created_row_violations,
        created,
        s,
        {
            "an all-zero (initial-value)": lambda h: np.zeros_like(h),
            "a shifted": lambda h: np.roll(h, 1, axis=1),
        },
    )
    tree_problems = tree_row_violations(rows[rows["UniqueGalaxyID"] >= 0], s)
    assert not tree_problems, "tree rows beside created ones: " + "; ".join(tree_problems)
    assert at_s > 0, f"no created row was created at snapshot {s}"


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

    log, _ = _run("plain", {})  # the derived committed fixture run; _run asserts it succeeded
    found = _FOUND_SNAPSHOTS.search(log)
    assert found, f"the run logs its snapshot list's length:\n{log}"
    fixture_count = int(found.group(1))
    assert fixture_count <= compiled_count, "an accepted list is no longer than the compiled one"
    print(
        f"  ✓ committed fixture run accepted: {fixture_count} snapshots against "
        f"{compiled_count} compiled"
    )


def test_history_is_zero_by_default():
    """Without TestFixtureWriteHistory every element of every output row is 0."""
    _log, snapshots = _run("plain", {})
    rows = sum(len(galaxies) for galaxies in snapshots.values())
    nonzero = sum(int((galaxies[FIELD] != 0).any(axis=1).sum()) for galaxies in snapshots.values())
    print(
        f"  {rows} rows over {len(snapshots)} output snapshots, {nonzero} with a non-zero element"
    )
    assert rows > 0, "the run wrote no row"
    assert nonzero == 0, f"{nonzero} rows hold a non-zero {FIELD} without the parameter"


def _cleanup():
    for temp_dir in _temp_root:
        shutil.rmtree(temp_dir, ignore_errors=True)


def main():
    try:
        return run_test_suite(
            [
                test_history_is_inherited,
                test_created_records_hold_their_creation_snapshot,
                test_startup_guard_refuses_a_longer_list,
                test_history_is_zero_by_default,
            ],
            "Per-Snapshot Array Properties (test_snapshot_array_properties.py)",
        )
    finally:
        _cleanup()


if __name__ == "__main__":
    sys.exit(main())
