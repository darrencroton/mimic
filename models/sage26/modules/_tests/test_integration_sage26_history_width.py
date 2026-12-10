#!/usr/bin/env python3
"""
Integration test that sage26's per-snapshot history arrays are as wide as the snapshot list.

SFHMassDisk, SFHMassBulge, MHMetalsDisk and MHMetalsBulge hold one element per snapshot, so a
build for a simulation must write them with one column per entry of that simulation's snapshot
list: 64 on mini-Millennium and 50 on micro-Uchuu. The widths are read from the written HDF5
table, not from the output schema or the build.

The case runs the binary once per process on the package's run file for the compiled simulation,
redirected to a temporary output directory, to HDF5 output, to the first tree file and to one
output snapshot, the last of the snapshot list. Both cases read that one run. The widths are
pinned for mini-millennium and micro-uchuu only, so the test does not apply to the other
simulations (on micro-uchuu-hdf5 the first tree file is the whole catalogue).

Test cases:
    - test_histories_have_one_column_per_snapshot: the snapshot list holds the pinned number of
      entries, and each of the four arrays in the last snapshot's Galaxies table is that wide,
      over a table holding at least one row
    - test_another_simulations_width_is_rejected: checked against the other pinned simulation's
      width, the same table is rejected for each of the four arrays
"""

import shutil
import sys
import tempfile
from pathlib import Path

import h5py
import yaml

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "tests"))
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from framework import (
    MIMIC_EXE,
    TestNotApplicable,
    TestSkipped,
    check_no_memory_leaks,
    compiled_model,
    compiled_simulation,
    run_mimic,
    run_test_suite,
    shipped_run_file,
)
from snapshot_arrays import resolve_snapshot_array_length

HISTORY_FIELDS = ("SFHMassDisk", "SFHMassBulge", "MHMetalsDisk", "MHMetalsBulge")

# Entries in each simulation's snapshot list (simulations/<sim>/<sim>.a_list), counted by hand
EXPECTED_WIDTHS = {"mini-millennium": 64, "micro-uchuu": 50}

TEMP_DIRS = []

# The one run of this process, shared by both cases: its table, or the failure it raised
_RUN = {}


def require_pair():
    """SKIP outside sage26; NA on a simulation whose width this test does not pin."""
    if compiled_model() != "sage26":
        raise TestSkipped(f"model-local sage26 test run under MODEL={compiled_model()}")
    if compiled_simulation() not in EXPECTED_WIDTHS:
        raise TestNotApplicable(
            f"selected pair (sage26, {compiled_simulation()}): the widths this test pins are "
            "those of mini-millennium and micro-uchuu; on micro-uchuu-hdf5 the first tree file "
            "is the whole catalogue"
        )
    if not MIMIC_EXE.exists():
        raise TestSkipped("Mimic not built")


def snapshot_list_width():
    """Return the number of entries in the compiled simulation's snapshot list."""
    return resolve_snapshot_array_length(REPO_ROOT / "simulations" / compiled_simulation()).length


def _run_and_read(width):
    """Run the package's run file on its first tree file; read the last snapshot's table.

    Returns:
        dict: ``shapes`` (field name -> element shape, for every field of the table), ``rows``
        (rows summed over the partition files) and ``group`` (the snapshot group read).
    """
    with open(shipped_run_file(), encoding="utf-8") as handle:
        document = yaml.safe_load(handle)

    temp_dir = Path(tempfile.mkdtemp(prefix="sage26_history_width_"))
    TEMP_DIRS.append(temp_dir)
    output_dir = temp_dir / "output"
    output = document["output"]
    output["output_directory"] = str(output_dir)
    output["output_format"] = "hdf5"
    output["snapshot_list"] = [width - 1]
    document.setdefault("input", {}).update({"first_file": 0, "last_file": 0})

    param_file = temp_dir / "history_width.yaml"
    with open(param_file, "w", encoding="utf-8") as handle:
        yaml.safe_dump(document, handle, sort_keys=False)
    returncode, stdout, stderr = run_mimic(param_file)
    log = stdout + stderr
    assert returncode == 0, f"the run exited {returncode}:\n{log[-1500:]}"
    assert "Mimic completed successfully" in log, f"the run did not complete:\n{log[-1500:]}"
    assert check_no_memory_leaks(stdout, stderr), "mimic reported a memory leak"

    # The partitions are <output_filename>_NNN.hdf5; the master <output_filename>.hdf5 is not one
    partitions = sorted(output_dir.glob(f"{output['output_filename']}_*.hdf5"))
    assert partitions, f"the run wrote no partition file in {output_dir}"
    group = f"Snap{width - 1:03d}"
    shapes = None
    rows = 0
    for partition in partitions:
        with h5py.File(partition, "r") as handle:
            table = handle[f"{group}/Galaxies"]
            partition_shapes = {name: spec[0].shape for name, spec in table.dtype.fields.items()}
            rows += table.shape[0]
        if shapes is None:
            shapes = partition_shapes
        assert (
            partition_shapes == shapes
        ), f"{partition.name}'s {group}/Galaxies fields differ from {partitions[0].name}'s"
    assert rows > 0, f"{group}/Galaxies holds no rows in any partition"
    return {"shapes": shapes, "rows": rows, "group": group}


def history_table(width):
    """Return the shared run's table, running Mimic on the first call of the process only."""
    if not _RUN:
        try:
            _RUN["table"] = _run_and_read(width)
        except AssertionError as error:
            _RUN["error"] = error
    if "error" in _RUN:
        raise _RUN["error"]
    return _RUN["table"]


def width_violations(shapes, width):
    """Return one message per history field that the table lacks or whose shape is not (width,)."""
    problems = []
    for name in HISTORY_FIELDS:
        if name not in shapes:
            problems.append(f"{name}: the table lacks it, expected shape ({width},)")
        elif shapes[name] != (width,):
            problems.append(f"{name} has shape {shapes[name]}, not ({width},)")
    return problems


def test_histories_have_one_column_per_snapshot():
    """Each history array is as wide as the compiled simulation's snapshot list has entries."""
    require_pair()
    simulation = compiled_simulation()
    width = snapshot_list_width()
    assert (
        width == EXPECTED_WIDTHS[simulation]
    ), f"{simulation}'s snapshot list has {width} entries, not {EXPECTED_WIDTHS[simulation]}"
    table = history_table(width)
    problems = width_violations(table["shapes"], width)
    assert not problems, f"{table['group']}/Galaxies: " + "; ".join(problems)
    print(
        f"  ✓ {simulation}: SFHMassDisk, SFHMassBulge, MHMetalsDisk and MHMetalsBulge are each "
        f"{width} wide over {table['rows']} rows at {table['group']}"
    )


def test_another_simulations_width_is_rejected():
    """Checked against the other pinned simulation's width, all four arrays are rejected."""
    require_pair()
    simulation = compiled_simulation()
    other = next(sim for sim in EXPECTED_WIDTHS if sim != simulation)
    other_width = EXPECTED_WIDTHS[other]
    table = history_table(snapshot_list_width())
    problems = width_violations(table["shapes"], other_width)
    assert len(problems) == len(HISTORY_FIELDS), (
        f"{other}'s width {other_width} gives {len(problems)} rejections, not "
        f"{len(HISTORY_FIELDS)}: {problems}"
    )
    for name in HISTORY_FIELDS:
        naming = [problem for problem in problems if name in problem]
        assert len(naming) == 1, f"{len(naming)} rejections name {name}, not one: {problems}"
    print(f"  ✓ known-bad: {other}'s width {other_width} is rejected for all four arrays")


def main():
    """Run this file's tests via the shared framework runner."""
    try:
        return run_test_suite(
            [
                test_histories_have_one_column_per_snapshot,
                test_another_simulations_width_is_rejected,
            ],
            "sage26 History Array Widths (test_integration_sage26_history_width.py)",
        )
    finally:
        for temp_dir in TEMP_DIRS:
            shutil.rmtree(temp_dir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
