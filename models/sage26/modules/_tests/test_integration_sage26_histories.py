#!/usr/bin/env python3
"""
Integration test of sage26's per-snapshot history arrays: their width, their sums and their reach.

SFHMassDisk, SFHMassBulge, MHMetalsDisk and MHMetalsBulge hold one element per snapshot, binned
by the snapshot a galaxy was evolved to. The test reads them from the written HDF5 table, not
from the output schema or the build, and checks three things of them:

  - width: a build for a simulation writes them with one column per entry of that simulation's
    snapshot list, 64 on mini-Millennium and 50 on micro-Uchuu
  - closure: over the bins, the stellar histories sum to StellarMass (disk and bulge together)
    and BulgeMass (bulge alone), and the metal histories to MetalsStellarMass, row by row; the
    arrays are accumulated apart from those masses by every write context (star formation,
    merger, disk instability, disk-to-bulge moves), so a context that updates one and not the
    other breaks the identity
  - reach: an element past the column of the snapshot a row is written at is zero, since a galaxy
    has not formed stars in a snapshot it has not been evolved to

The run is the package's own pipeline: the modules block, the model parameters and the timestep
keys of the package's run file for the compiled simulation (models/sage26/input), on the
committed test trees (the input block of the generated test run file, with the package's
committed test config where it has one, which is micro-Uchuu's fixture), redirected to a
temporary output directory and to HDF5 output at two snapshots: the last of the snapshot list and
an earlier one, EARLIER_SNAPSHOTS. The binary runs once per process and every case reads that one
run. The widths are pinned for mini-millennium and micro-uchuu only, so the test does not apply
to the other simulations (on micro-uchuu-hdf5 the first tree file is the whole catalogue).

Test cases:
    - test_histories_have_one_column_per_snapshot: the snapshot list holds the pinned number of
      entries, and each of the four arrays in the last snapshot's Galaxies table is that wide,
      over a table holding at least one row
    - test_another_simulations_width_is_rejected: checked against the other pinned simulation's
      width, the same table is rejected for each of the four arrays
    - test_history_sums_close_on_the_stellar_bulge_and_metal_masses: at both snapshots, every row
      satisfies the three identities within CLOSURE_RTOL, after showing that the run formed
      stars (non-zero StellarMass and MetalsStellarMass, and non-zero BulgeMass where the
      simulation's test trees form bulges)
    - test_histories_hold_nothing_past_the_output_snapshot: at both snapshots, no element of the
      four arrays lies past the snapshot's column, over a run that holds rows at the earlier
      snapshot
    - test_known_bad_histories_are_rejected: the two checks above, judged on copies of the run's
      table with a mass, a history bin or a future bin perturbed, flag exactly what was
      perturbed
"""

import shutil
import sys
import tempfile
from pathlib import Path

import h5py
import numpy as np
import yaml

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "tests"))
sys.path.insert(0, str(REPO_ROOT / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from framework import (
    MIMIC_EXE,
    TestNotApplicable,
    TestSkipped,
    check_no_memory_leaks,
    compiled_model,
    compiled_simulation,
    run_mimic,
    run_test_suite,
    selected_package_test_config,
)
from sage26_run_helpers import package_pipeline_document
from snapshot_arrays import resolve_snapshot_array_length

HISTORY_FIELDS = ("SFHMassDisk", "SFHMassBulge", "MHMetalsDisk", "MHMetalsBulge")

# Entries in each simulation's snapshot list (simulations/<sim>/<sim>.a_list), counted by hand
EXPECTED_WIDTHS = {"mini-millennium": 64, "micro-uchuu": 50}

# The earlier output snapshot of each simulation: one at which its committed test trees hold
# galaxies and that has snapshots after it (32 of 64 on mini-Millennium, 48 of 50 on micro-Uchuu,
# whose four-halo fixture holds galaxies only in its last two snapshots)
EARLIER_SNAPSHOTS = {"mini-millennium": 32, "micro-uchuu": 48}

# The simulations whose committed test trees form bulges (mini-Millennium's do, on 1105 of the
# 4195 rows of snapshot 63; micro-Uchuu's four-halo fixture forms none)
BULGE_SIMULATIONS = frozenset({"mini-millennium"})

# Each closure identity: its label, the history arrays that sum to it, and the mass they sum to
IDENTITIES = (
    ("SFHMassDisk + SFHMassBulge = StellarMass", ("SFHMassDisk", "SFHMassBulge"), "StellarMass"),
    ("SFHMassBulge = BulgeMass", ("SFHMassBulge",), "BulgeMass"),
    (
        "MHMetalsDisk + MHMetalsBulge = MetalsStellarMass",
        ("MHMetalsDisk", "MHMetalsBulge"),
        "MetalsStellarMass",
    ),
)
MASS_FIELDS = ("StellarMass", "BulgeMass", "MetalsStellarMass")

# Per-row tolerance of the identities. The histories and the masses are float32 values accumulated
# by different routes, so they agree to rounding, not exactly: the sums close to 3e-6 relative on
# mini-Millennium's rows and 1e-7 on micro-Uchuu's; 1e-5 is a few times that and far below any
# error a missed update leaves. The floor (1e10 Msun/h, so 1e-10 Msun/h) matters only on rows whose
# mass is zero, and is far below any stellar mass
CLOSURE_RTOL = 1e-5
CLOSURE_ATOL = 1e-20

TEMP_DIRS = []

# The one run of this process, shared by every case: its tables, or the failure it raised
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


def run_document(output_dir, snapshots):
    """Return the run file's contents: the package's pipeline on the committed test trees.

    The modules block, model parameters and timestep keys are the package run file's; everything
    else (model and simulation names, the simulation config, the input file range) is the
    generated test run file's, so the run reads the committed trees and not the production
    catalogue. A simulation package's committed test config replaces the generated run file's
    where it has one, since the generated run file of a micro-Uchuu package names the production
    catalogue.
    """
    document = package_pipeline_document()
    test_config = selected_package_test_config()
    if test_config is not None:
        document["simulation"]["config"] = str(test_config)
    document["output"].update(
        output_directory=str(output_dir), output_format="hdf5", snapshot_list=snapshots
    )
    return document


def _run_and_read(width):
    """Run the package's pipeline on the committed trees; read the two snapshots' tables.

    Returns:
        dict keyed by snapshot (the last of the snapshot list and EARLIER_SNAPSHOTS), each a dict
        of ``shapes`` (field name -> element shape, for every field of the table), ``rows`` (rows
        summed over the partition files), ``group`` (the snapshot group read) and ``columns``
        (the HISTORY_FIELDS and MASS_FIELDS as float64 arrays over all the partitions' rows).
    """
    temp_dir = Path(tempfile.mkdtemp(prefix="sage26_histories_"))
    TEMP_DIRS.append(temp_dir)
    output_dir = temp_dir / "output"
    last = width - 1
    earlier = EARLIER_SNAPSHOTS[compiled_simulation()]
    document = run_document(output_dir, [earlier, last])

    param_file = temp_dir / "histories.yaml"
    with open(param_file, "w", encoding="utf-8") as handle:
        yaml.safe_dump(document, handle, sort_keys=False)
    returncode, stdout, stderr = run_mimic(param_file)
    log = stdout + stderr
    assert returncode == 0, f"the run exited {returncode}:\n{log[-1500:]}"
    assert "Mimic completed successfully" in log, f"the run did not complete:\n{log[-1500:]}"
    assert check_no_memory_leaks(stdout, stderr), "mimic reported a memory leak"

    # The partitions are <output_filename>_NNN.hdf5; the master <output_filename>.hdf5 is not one
    filename = document["output"]["output_filename"]
    partitions = sorted(output_dir.glob(f"{filename}_*.hdf5"))
    assert partitions, f"the run wrote no partition file in {output_dir}"
    tables = {}
    for snapshot in (earlier, last):
        group = f"Snap{snapshot:03d}"
        shapes = None
        rows = 0
        pieces = {name: [] for name in (*HISTORY_FIELDS, *MASS_FIELDS)}
        for partition in partitions:
            with h5py.File(partition, "r") as handle:
                table = handle[f"{group}/Galaxies"]
                partition_shapes = {
                    name: spec[0].shape for name, spec in table.dtype.fields.items()
                }
                rows += table.shape[0]
                for name, chunks in pieces.items():
                    chunks.append(np.asarray(table[name], dtype=np.float64))
            if shapes is None:
                shapes = partition_shapes
            assert (
                partition_shapes == shapes
            ), f"{partition.name}'s {group}/Galaxies fields differ from {partitions[0].name}'s"
        columns = {name: np.concatenate(chunks) for name, chunks in pieces.items()}
        tables[snapshot] = {"shapes": shapes, "rows": rows, "group": group, "columns": columns}
    assert tables[last]["rows"] > 0, f"{tables[last]['group']}/Galaxies holds no rows"
    return tables


def history_tables(width):
    """Return the shared run's tables, running Mimic on the first call of the process only."""
    if not _RUN:
        try:
            _RUN["tables"] = _run_and_read(width)
        except AssertionError as error:
            _RUN["error"] = error
    if "error" in _RUN:
        raise _RUN["error"]
    return _RUN["tables"]


def width_violations(shapes, width):
    """Return one message per history field that the table lacks or whose shape is not (width,)."""
    problems = []
    for name in HISTORY_FIELDS:
        if name not in shapes:
            problems.append(f"{name}: the table lacks it, expected shape ({width},)")
        elif shapes[name] != (width,):
            problems.append(f"{name} has shape {shapes[name]}, not ({width},)")
    return problems


def closure_violations(columns):
    """Return one message per identity that some row breaks beyond CLOSURE_RTOL.

    A row whose sum or mass is not finite breaks the identity.

    Args:
        columns: field name -> float64 array over the rows (HISTORY_FIELDS two-dimensional)
    """
    problems = []
    for label, parts, target in IDENTITIES:
        summed = sum(columns[part].sum(axis=1) for part in parts)
        want = columns[target]
        excess = np.abs(summed - want) - (CLOSURE_RTOL * np.abs(want) + CLOSURE_ATOL)
        failing = int(np.count_nonzero(~(excess <= 0)))
        if failing:
            worst = int(np.argmax(excess))
            problems.append(
                f"{label}: {failing} of {len(want)} rows differ by more than {CLOSURE_RTOL} "
                f"relative; worst row {worst}: histories sum to {summed[worst]:.9g}, "
                f"{target} is {want[worst]:.9g}"
            )
    return problems


def reach_violations(columns, snapshot):
    """Return one message per history field with a non-zero element past the snapshot's column."""
    problems = []
    for name in HISTORY_FIELDS:
        past = columns[name][:, snapshot + 1 :]
        count = int(np.count_nonzero(past))
        if count:
            problems.append(
                f"{name}: {count} non-zero elements past column {snapshot}, "
                f"largest {np.abs(past).max():.9g}"
            )
    return problems


def test_histories_have_one_column_per_snapshot():
    """Each history array is as wide as the compiled simulation's snapshot list has entries."""
    require_pair()
    simulation = compiled_simulation()
    width = snapshot_list_width()
    assert (
        width == EXPECTED_WIDTHS[simulation]
    ), f"{simulation}'s snapshot list has {width} entries, not {EXPECTED_WIDTHS[simulation]}"
    table = history_tables(width)[width - 1]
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
    width = snapshot_list_width()
    problems = width_violations(history_tables(width)[width - 1]["shapes"], other_width)
    assert len(problems) == len(HISTORY_FIELDS), (
        f"{other}'s width {other_width} gives {len(problems)} rejections, not "
        f"{len(HISTORY_FIELDS)}: {problems}"
    )
    for name in HISTORY_FIELDS:
        naming = [problem for problem in problems if name in problem]
        assert len(naming) == 1, f"{len(naming)} rejections name {name}, not one: {problems}"
    print(f"  ✓ known-bad: {other}'s width {other_width} is rejected for all four arrays")


def test_history_sums_close_on_the_stellar_bulge_and_metal_masses():
    """Each row's histories sum to its StellarMass, BulgeMass and MetalsStellarMass."""
    require_pair()
    simulation = compiled_simulation()
    for table in history_tables(snapshot_list_width()).values():
        columns = table["columns"]
        # A pipeline that forms no stars writes zeros everywhere, on which every identity holds
        for mass in ("StellarMass", "MetalsStellarMass"):
            assert np.any(columns[mass] > 0), f"{table['group']}: no row has a non-zero {mass}"
        stars = int(np.count_nonzero(columns["StellarMass"] > 0))
        bulges = int(np.count_nonzero(columns["BulgeMass"] > 0))
        if simulation in BULGE_SIMULATIONS:
            assert bulges > 0, f"{table['group']}: no row has a non-zero BulgeMass"
        problems = closure_violations(columns)
        assert not problems, f"{table['group']}: " + "; ".join(problems)
        print(
            f"  ✓ {table['group']}: the three identities hold on {table['rows']} rows "
            f"({stars} with stars, {bulges} with a bulge) to {CLOSURE_RTOL}"
            + ("; with no bulge the BulgeMass identity holds as 0 = 0" if bulges == 0 else "")
        )


def test_histories_hold_nothing_past_the_output_snapshot():
    """No history element past a snapshot's own column is non-zero at either output snapshot."""
    require_pair()
    tables = history_tables(snapshot_list_width())
    earlier = EARLIER_SNAPSHOTS[compiled_simulation()]
    assert tables[earlier]["rows"] > 0, f"{tables[earlier]['group']}/Galaxies holds no rows"
    for snapshot, table in tables.items():
        problems = reach_violations(table["columns"], snapshot)
        assert not problems, f"{table['group']}: " + "; ".join(problems)
        past = table["shapes"][HISTORY_FIELDS[0]][0] - snapshot - 1
        print(f"  ✓ {table['group']}: the {past} columns past it are zero on {table['rows']} rows")


def test_known_bad_histories_are_rejected():
    """Perturbed copies of the run's tables are flagged for exactly what was perturbed."""
    require_pair()
    width = snapshot_list_width()
    tables = history_tables(width)
    last = width - 1
    earlier = EARLIER_SNAPSHOTS[compiled_simulation()]

    def copied(snapshot):
        """Return a copy of the snapshot's columns, which a test may edit."""
        return {name: values.copy() for name, values in tables[snapshot]["columns"].items()}

    def raised(snapshot, field):
        """Return a copy of the snapshot's columns with a thousandth of each row's StellarMass
        added to every element of the field."""
        columns = copied(snapshot)
        thousandth = 1e-3 * columns["StellarMass"]
        if columns[field].ndim == 2:
            thousandth = thousandth[:, np.newaxis]
        columns[field] = columns[field] + thousandth
        return columns

    stellar, bulge, metals = (label for label, _parts, _target in IDENTITIES)
    # (field raised, the identities that must then fail)
    cases = [
        ("StellarMass", {stellar}),
        ("BulgeMass", {bulge}),
        ("MetalsStellarMass", {metals}),
        ("SFHMassBulge", {stellar, bulge}),
        ("MHMetalsDisk", {metals}),
    ]
    assert not closure_violations(tables[last]["columns"]), "the unperturbed run must close"
    for field, expected in cases:
        flagged = {problem.split(":")[0] for problem in closure_violations(raised(last, field))}
        assert (
            flagged == expected
        ), f"{field} raised: flagged {sorted(flagged)}, expected {sorted(expected)}"
    not_finite = copied(last)
    not_finite["SFHMassDisk"][0, 0] = np.nan
    flagged = {problem.split(":")[0] for problem in closure_violations(not_finite)}
    assert flagged == {stellar}, f"a NaN bin of SFHMassDisk: flagged {sorted(flagged)}"
    print(
        f"  ✓ known-bad: {len(cases)} perturbations and a NaN bin each break exactly the "
        "identities they touch"
    )

    assert not reach_violations(tables[earlier]["columns"], earlier), "the earlier run must reach"
    for field in HISTORY_FIELDS:
        columns = copied(earlier)
        columns[field][0, earlier + 1] = 1e-3
        problems = reach_violations(columns, earlier)
        assert len(problems) == 1 and problems[0].startswith(
            f"{field}: 1 non-zero elements past column {earlier}"
        ), f"{field} written one column past snapshot {earlier}: {problems}"
    print(f"  ✓ known-bad: a bin written past snapshot {earlier} is flagged for each of the four")


def main():
    """Run this file's tests via the shared framework runner."""
    try:
        return run_test_suite(
            [
                test_histories_have_one_column_per_snapshot,
                test_another_simulations_width_is_rejected,
                test_history_sums_close_on_the_stellar_bulge_and_metal_masses,
                test_histories_hold_nothing_past_the_output_snapshot,
                test_known_bad_histories_are_rejected,
            ],
            "sage26 History Arrays (test_integration_sage26_histories.py)",
        )
    finally:
        for temp_dir in TEMP_DIRS:
            shutil.rmtree(temp_dir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
