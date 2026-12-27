"""Tests for the verdict functions (``checks.py``): a control that passes and controls that fail.

Run with ``python -m unittest discover -s experiments/lab-ladder/tests``.

Each test states the verdict it expects from what it did to the files, never from a function of
``checks.py``. Runs are synthetic: this file writes their HDF5 and metadata itself, in the layout
Mimic writes, from run files and tables typed out below. The run files of the ladder are the
generated ones, copied with the ladder and the shipped run files into a temporary repository and
then damaged.
"""

from __future__ import annotations

import ast
import contextlib
import decimal
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tracemalloc
import unittest
from collections.abc import Callable
from pathlib import Path
from typing import Any
from unittest import mock

import h5py
import numpy as np
import yaml

HERE = Path(__file__).resolve().parent
LAB = HERE.parent
REPO = LAB.parent.parent
sys.path.insert(0, str(LAB))

import checks  # noqa: E402  (the path is set just above)
import generate  # noqa: E402  (only to show what the generator accepts)

BOX = "demo-box"
PACKAGES = ("sage16", "sage26")
BOXES = ("mini-millennium", "millennium", "mini-uchuu")

# ---------------------------------------------------------------------------------------------
# Synthetic runs: run files, and the tables Mimic would write for them, typed out side by side
# ---------------------------------------------------------------------------------------------

HEAD = """model:
  name: sage16
simulation:
  name: demo-box
{input}output:
  output_filename: model
  output_directory: experiments/lab-ladder/work/runs/demo-box/{name}/output
  output_format: hdf5
  snapshot_list: [63, 37]
"""
INPUT = "input:\n  first_file: 0\n  last_file: 1\n"

PIPELINE = """SubSteps: 10
modules:
  pre_timestep:
    - budget: process_full_halo
  phases:
    galaxy_physics:
      - cooling: process_by_galaxy
      - stars: process_by_galaxy
    satellite_mergers:
      - stars: process_per_event
  post_timestep:
    - finish: process_full_halo
  parameters:
    Efficiency: 0.05
    EnergySN: 1.0e51
    SwitchOn: 1
"""
MODULES = [
    ("budget", "pre_timestep", "process_full_halo"),
    ("cooling", "galaxy_physics", "process_by_galaxy"),
    ("stars", "galaxy_physics", "process_by_galaxy"),
    ("stars", "satellite_mergers", "process_per_event"),
    ("finish", "post_timestep", "process_full_halo"),
]
PARAMETERS = [("Efficiency", "0.05"), ("EnergySN", "1.0e51"), ("SwitchOn", "1")]

NO_PIPELINE = """SubSteps: 10
modules:
  pre_timestep:
  phases: {}
  post_timestep:
  parameters: {}
"""
DYNAMIC = """TimestepScheme: dynamic
MinDynamicSubsteps: 10
MaxDynamicSubsteps: 30
"""

FULL = "sage16-02-full"
EMPTY = "sage16-00-empty"
NO_RANGE = "shipped-sage16"
DYNAMIC_RUN = "sage26-01-dynamic"
PART = "sage16-03-part"  # tree file 0 of the demo box's 0 to 1
WIDE = "sage16-03-wide"  # tree files 0 to 2 of it
RUN_FILES = {
    FULL: HEAD.format(name=FULL, input=INPUT) + PIPELINE,
    EMPTY: HEAD.format(name=EMPTY, input=INPUT) + NO_PIPELINE,
    NO_RANGE: HEAD.format(name=NO_RANGE, input="") + PIPELINE,
    DYNAMIC_RUN: HEAD.format(name=DYNAMIC_RUN, input=INPUT) + DYNAMIC + PIPELINE,
}
# The run files above, and those that read other than the whole box, which only the tests of that
# write, each with the number of tree files its run holds.
RANGED_RUN_FILES = {
    PART: HEAD.format(name=PART, input="input:\n  first_file: 0\n  last_file: 0\n") + PIPELINE,
    WIDE: HEAD.format(name=WIDE, input="input:\n  first_file: 0\n  last_file: 2\n") + PIPELINE,
}
TREE_FILES = {PART: 1, WIDE: 3}
ALL_RUN_FILES = {**RUN_FILES, **RANGED_RUN_FILES}

# Build and run provenance of two builds of one thing, every kind of it different.
BUILD_A = {
    "version": "v1.7-478-gef1cd8e9",
    "git_commit": "ef1cd8e9f175c6ece4529e215f1188b9737b67bb",
    "git_branch": "feature/sample-run",
    "git_date": "2026-12-15",
    "build_date": "2026-12-15",
    "compiler_date": "Dec 15 2026",
    "run_end": "2026-12-15T06:30:51Z",
    "run_date": "2026-12-15T06:30:52Z",
    "run_file_md5": "731c609e50e2a2912b02c69c7d44d433",
    "schema_md5": "ca4900996ab5bebef207ad76de45bd0b",
}
BUILD_B = {
    "version": "v1.8-dirty",
    "git_commit": "0123456789abcdef0123456789abcdef01234567",
    "git_branch": "main",
    "git_date": "2027-01-03",
    "build_date": "2027-01-04",
    "compiler_date": "Jan  4 2027",
    "run_end": "2027-01-05T23:59:59Z",
    "run_date": "2027-01-06T00:00:00Z",
    "run_file_md5": "00000000000000000000000000000000",
    "schema_md5": "ffffffffffffffffffffffffffffffff",
}

# A record with the padding a C compiler leaves, and an array field, as Mimic's own has.
GALAXY = np.dtype(
    [
        ("SnapNum", "<i4"),
        ("UniqueGalaxyID", "<i8"),
        ("Type", "<i4"),
        ("Mvir", "<f8"),
        ("StellarMass", "<f4"),
        ("SFHMassDisk", "<f4", (4,)),
    ],
    align=True,
)


def text_attribute(owner: Any, name: str, value: str, size: int) -> None:
    """Write a fixed-length text attribute of one element, as Mimic does."""
    owner.attrs.create(name, np.array([value.encode()], dtype=f"S{size}"))


def text_table(group: Any, name: str, columns: tuple[str, ...], rows: list[tuple]) -> None:
    """Write a table of fixed-length text; none at all when it has no rows, as Mimic does."""
    if rows:
        data = [tuple(str(item).encode() for item in row) for row in rows]
        group[name] = np.array(data, dtype=[(column, "S1024") for column in columns])
        group[name].attrs["description"] = np.bytes_(b"a table")


def galaxies(snapshot: int, number: int, count: int, mass: float) -> np.ndarray:
    """Make the galaxies of one file and snapshot, with values that tell them apart."""
    rows = np.zeros(count, dtype=GALAXY)
    rows["SnapNum"] = snapshot
    rows["UniqueGalaxyID"] = np.arange(count) + 1000 * number
    rows["Mvir"] = np.linspace(1.0, 2.0, count) if count else []
    rows["StellarMass"] = mass
    rows["SFHMassDisk"] = mass
    return rows


def write_output(
    out: Path,
    name: str,
    build: dict[str, str],
    *,
    modules: list[tuple],
    parameters: list[tuple],
    scheme: tuple[int, str, int, int] = (10, "fixed", 1, 200),
    mass: float = 1.5,
    count: int = 12,
    chunks: int = 5,
    compression: str | None = "gzip",
    copy_text: str | None = None,
    files: int = 2,
) -> None:
    """Write an ``output/`` directory for the first `files` tree files and snapshots 63 and 37."""
    (out / "metadata").mkdir(parents=True)

    def properties(handle: h5py.File) -> h5py.Group:
        group = handle.create_group("RunProperties")
        text_table(group, "EnabledModules", ("module_name", "phase", "processing_mode"), modules)
        text_table(group, "Parameters", ("param_name", "value"), parameters)
        group["Redshifts"] = np.linspace(127.0, 0.0, 64)
        version = group.create_group("Version")
        for key in ("version", "git_commit", "git_branch", "git_date", "build_date"):
            text_attribute(version, key, build[key], 128)
        text_attribute(version, "hdf5_format_version", "1.2", 128)
        group.attrs.create("UniqueGalaxyIDMultiplier", np.array([10**9], dtype="i8"))
        return group

    for number in range(files):
        with h5py.File(out / f"model_{number:03d}.hdf5", "w") as handle:
            properties(handle)
            for snapshot in (63, 37):
                group = handle.create_group(f"Snap{snapshot:03d}")
                table = group.create_dataset(
                    "Galaxies",
                    data=galaxies(snapshot, number, count, mass),
                    chunks=(chunks,),
                    maxshape=(None,),
                    compression=compression,
                )
                table.attrs["CLASS"] = np.bytes_(b"TABLE")
                table.attrs.create("TotHalosPerSnap", np.array([count], dtype="i8"))
                group["TreeHalosPerSnap"] = np.array([count, 0], dtype="i4")
    with h5py.File(out / "model.hdf5", "w") as handle:
        group = properties(handle)
        substeps, rule, least, most = scheme
        for key, value in {
            "SubSteps": substeps,
            "MinDynamicSubsteps": least,
            "MaxDynamicSubsteps": most,
            "FirstFile": 0,
            "LastFile": files - 1,
        }.items():
            group.attrs.create(key, np.array([value], dtype="i4"))
        for key, value in {
            "TimestepScheme": rule,
            "ModelName": "sage16",
            "SimulationName": BOX,
            "SimulationDir": f"simulations/{BOX}/snapshots",
            "RunEndTime": build["run_end"],
        }.items():
            text_attribute(group, key, value, 1024)
        for snapshot in (63, 37):
            for number in range(files):
                links = handle.create_group(f"Snap{snapshot:03d}/File{number:03d}")
                for each in ("Galaxies", "TreeHalosPerSnap"):
                    links[each] = h5py.ExternalLink(
                        f"model_{number:03d}.hdf5", f"Snap{snapshot:03d}/{each}"
                    )
    (out / "example_plot.py").write_text("print('a first look')\n")
    meta = out / "metadata"
    meta.joinpath(f"{name}.yaml").write_text(copy_text or ALL_RUN_FILES[name])
    meta.joinpath("simulation_info.yaml").write_text(SIMULATION_INFO)
    meta.joinpath("demo-box.a_list").write_text("0.1\n1.0\n")
    write_json(
        meta / "version_info.json",
        {
            "version": build["version"],
            "git_commit": build["git_commit"],
            "git_branch": build["git_branch"],
            "build_date": build["compiler_date"],
            "run_date": build["run_date"],
            "parameters": {
                "file_path": f"experiments/lab-ladder/runfiles/{BOX}/{name}.yaml",
                "parameter_md5_checksum": build["run_file_md5"],
            },
            "compiler": "gcc 4.2.1",
        },
    )
    write_json(
        meta / "output_schema.json",
        {"schema_version": 1, "source_md5": build["schema_md5"], "model": "sage16"},
    )


SIMULATION_INFO = "input:\n  first_file: 0\n  last_file: 1\n  tree_name: trees_063\n"


def write_json(path: Path, data: dict[str, Any]) -> None:
    path.write_text(json.dumps(data, indent=2) + "\n")


def edit_json(path: Path, *keys: str, value: Any) -> None:
    """Set one field of a JSON file, given by the keys that lead to it."""
    data = json.loads(path.read_text())
    target = data
    for key in keys[:-1]:
        target = target[key]
    target[keys[-1]] = value
    write_json(path, data)


def replace_text(path: Path, old: str, new: str) -> None:
    """Replace text that a file holds exactly once."""
    text = path.read_text()
    if text.count(old) != 1:
        raise AssertionError(f"{path} holds {old!r} {text.count(old)} times")
    path.write_text(text.replace(old, new))


class Case(unittest.TestCase):
    """A temporary directory and the assertions every verdict is read with."""

    def setUp(self) -> None:
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.base = Path(holder.name).resolve()

    def passes(self, result: checks.Verdict) -> None:
        self.assertEqual((result.verdict, result.reasons), ("pass", []))

    def fails(self, result: checks.Verdict, pattern: str, count: int | None = None) -> None:
        """Assert a failure whose every reason is the fault that was put there."""
        self.assertEqual(result.verdict, "fail", result.reasons)
        for reason in result.reasons:
            self.assertRegex(reason, pattern)
        if count is not None:
            self.assertEqual(len(result.reasons), count, result.reasons)

    def errors(self, result: checks.Verdict, pattern: str) -> None:
        """Assert an error that the reason listed first explains."""
        self.assertEqual(result.verdict, "error", result.reasons)
        self.assertRegex(result.reasons[0], pattern)

    def lock(self, path: Path) -> None:
        """Make a file or directory unreadable until the test ends."""
        if os.geteuid() == 0:
            self.skipTest("root reads every file")
        mode = path.stat().st_mode
        path.chmod(0)

        def unlock() -> None:
            with contextlib.suppress(FileNotFoundError):
                path.chmod(mode)

        self.addCleanup(unlock)


# ---------------------------------------------------------------------------------------------
# verify_run
# ---------------------------------------------------------------------------------------------


class RunCase(Case):
    """A stand-in repository with run files, and a place for synthetic runs."""

    def setUp(self) -> None:
        super().setUp()
        self.root = self.base / "repo"
        self.runfiles = self.root / "experiments" / "lab-ladder" / "runfiles" / BOX
        self.runfiles.mkdir(parents=True)
        for name, text in RUN_FILES.items():
            (self.runfiles / f"{name}.yaml").write_text(text)
        self.info = self.root / "simulations" / BOX / "simulation_info.yaml"
        self.info.parent.mkdir(parents=True)
        self.info.write_text(SIMULATION_INFO)

    def make_run(self, name: str = FULL, **changes: Any) -> Path:
        """Write a complete run of one of the run files above, in place of an earlier one."""
        facts: dict[str, Any] = {"modules": MODULES, "parameters": PARAMETERS}
        if name == EMPTY:
            facts = {"modules": [], "parameters": [], "mass": 0.0}
        if name == DYNAMIC_RUN:
            facts["scheme"] = (10, "dynamic", 10, 30)
        if name in TREE_FILES:
            facts["files"] = TREE_FILES[name]
        run = self.base / "work" / "runs" / BOX / name
        shutil.rmtree(run, ignore_errors=True)
        write_output(run / "output", name, BUILD_A, **{**facts, **changes})
        (run / "run.log").write_text("Mimic completed successfully\n")
        digest = hashlib.sha256(ALL_RUN_FILES[name].encode()).hexdigest()
        record = {"state": "complete", "exit_status": 0, "run_file_sha256": digest}
        write_json(run / "run.json", record)
        self.seal(run)
        return run

    @staticmethod
    def seal(run: Path) -> None:
        """Write the manifest of what the output holds now, so that only other faults show."""
        out = run / "output"
        lines = [
            f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.relative_to(out)}\n"
            for path in sorted(out.rglob("*"))
            if path.is_file()
        ]
        (run / "manifest.sha256").write_text("".join(lines))

    def edit(self, run: Path, file: str, change: Callable[[h5py.File], None]) -> None:
        """Change one HDF5 output in place and seal the run again."""
        with h5py.File(run / "output" / file, "r+") as handle:
            change(handle)
        self.seal(run)

    def verify(self, run: Path) -> checks.Verdict:
        return checks.verify_run(run, self.root)


class VerifyRunTests(RunCase):
    def test_complete_runs_pass(self) -> None:
        for name in RUN_FILES:
            with self.subTest(name):
                self.passes(self.verify(self.make_run(name)))

    def test_lost_output_file_fails(self) -> None:
        for lost in ("model_001.hdf5", "model.hdf5"):
            with self.subTest(lost):
                run = self.make_run()
                (run / "output" / lost).unlink()
                self.fails(self.verify(run), re.escape(lost), 2)  # the range and the manifest
                self.seal(run)
                self.fails(self.verify(run), f"{re.escape(lost)} is missing", 1)
                shutil.rmtree(run)

    def test_range_comes_from_the_simulation_when_the_run_file_has_none(self) -> None:
        run = self.make_run(NO_RANGE)
        replace_text(self.info, "last_file: 1", "last_file: 2")
        result = self.verify(run)
        self.fails(result, r"model_002\.hdf5 is missing|LastFile is 1, and the run file has 2", 2)
        self.info.unlink()
        self.errors(self.verify(run), "simulation_info.yaml is absent")

    def test_whole_box_range_is_needed_even_when_the_run_file_has_its_own(self) -> None:
        run = self.make_run()
        self.passes(self.verify(run))
        self.info.unlink()
        self.errors(self.verify(run), "simulation_info.yaml is absent")

    def test_run_file_that_does_not_read_the_whole_box_fails(self) -> None:
        # Each run is faithful to its own run file, which is what makes the range the only fault.
        for name, (first, last) in ((PART, (0, 0)), (WIDE, (0, 2))):
            with self.subTest(name):
                (self.runfiles / f"{name}.yaml").write_text(ALL_RUN_FILES[name])
                run = self.make_run(name)
                self.fails(
                    self.verify(run),
                    rf"the run file reads tree files {first} to {last}, and the whole of "
                    rf"{BOX} is 0 to 1 \(.*simulation_info\.yaml\)",
                    1,
                )
                self.info.write_text(SIMULATION_INFO.replace("last_file: 1", f"last_file: {last}"))
                self.passes(self.verify(run))  # the same files, of a box that has them all
                self.info.write_text(SIMULATION_INFO)

    def test_output_outside_the_range_fails(self) -> None:
        for extra in ("model_002.hdf5", "model_1.hdf5"):
            with self.subTest(extra):
                run = self.make_run()
                shutil.copy(run / "output" / "model_001.hdf5", run / "output" / extra)
                self.seal(run)
                self.fails(self.verify(run), rf"{extra} is not an output of tree files 0 to 1", 1)
                shutil.rmtree(run)

    def test_parameter_value_that_differs_fails(self) -> None:
        changed = [("Efficiency", "0.050000000000000003"), ("EnergySN", "1e51"), PARAMETERS[2]]
        self.passes(self.verify(self.make_run(parameters=changed)))  # the same three numbers
        shutil.rmtree(self.base / "work")
        changed[0] = ("Efficiency", "0.05000000000000001")
        run = self.make_run(parameters=changed)
        self.fails(self.verify(run), "Parameters row 0 is Efficiency 0.05000000000000001", 3)

    def test_parameter_names_and_order_are_compared(self) -> None:
        for rows in (
            PARAMETERS[::-1],
            PARAMETERS[:2],
            [*PARAMETERS, ("Extra", "1")],
            [*PARAMETERS[:2], ("OtherSwitchOn", "1")],
        ):
            with self.subTest(rows):
                run = self.make_run(parameters=rows)
                self.fails(self.verify(run), "RunProperties/Parameters row")
                shutil.rmtree(run)

    def test_module_order_that_differs_fails(self) -> None:
        swapped = [MODULES[0], MODULES[2], MODULES[1], *MODULES[3:]]
        run = self.make_run(modules=swapped)
        self.fails(self.verify(run), r"EnabledModules row [12] is", 6)

    def test_module_phase_and_mode_are_compared(self) -> None:
        for row in (
            ("cooling", "satellite_mergers", "process_by_galaxy"),
            ("cooling", "galaxy_physics", "process_full_halo"),
        ):
            with self.subTest(row):
                run = self.make_run(modules=[MODULES[0], row, *MODULES[2:]])
                self.fails(self.verify(run), "EnabledModules row 1 is", 3)
                shutil.rmtree(run)

    def test_pipeline_is_read_in_every_file(self) -> None:
        def change(handle: h5py.File) -> None:
            table = handle["RunProperties/EnabledModules"]
            rows = table[:]
            rows["module_name"][0] = b"other"
            table[...] = rows

        for file in ("model.hdf5", "model_000.hdf5", "model_001.hdf5"):
            with self.subTest(file):
                run = self.make_run()
                self.edit(run, file, change)
                self.fails(self.verify(run), rf"{re.escape(file)}: .*row 0 is other", 1)
                shutil.rmtree(run)

    def test_absent_tables_pass_only_when_nothing_is_configured(self) -> None:
        run = self.make_run(EMPTY)
        with h5py.File(run / "output" / "model.hdf5") as handle:
            self.assertNotIn("EnabledModules", handle["RunProperties"])
            self.assertNotIn("Parameters", handle["RunProperties"])
        self.passes(self.verify(run))
        for table, changes in (
            ("EnabledModules", {"modules": []}),
            ("Parameters", {"parameters": []}),
        ):
            with self.subTest(table):
                run = self.make_run(FULL, **changes)
                self.fails(self.verify(run), f"{table} is absent, and the run file configures", 3)
                shutil.rmtree(run)

    def test_present_tables_fail_when_nothing_is_configured(self) -> None:
        for table, changes in (
            ("EnabledModules", {"modules": MODULES[:1]}),
            ("Parameters", {"parameters": PARAMETERS[:1]}),
        ):
            with self.subTest(table):
                run = self.make_run(EMPTY, **changes)
                self.fails(self.verify(run), f"{table} (is present, and .* none|row 0)")
                shutil.rmtree(run)

    def test_table_without_rows_fails_either_way(self) -> None:
        def empty_table(handle: h5py.File) -> None:
            group = handle["RunProperties"]
            if "EnabledModules" in group:
                del group["EnabledModules"]
            columns = [(name, "S1024") for name in ("module_name", "phase", "processing_mode")]
            group["EnabledModules"] = np.zeros(0, dtype=columns)

        for name in (FULL, EMPTY):
            with self.subTest(name):
                run = self.make_run(name)
                self.edit(run, "model.hdf5", empty_table)
                self.fails(self.verify(run), "model.hdf5: RunProperties/EnabledModules")

    def test_master_attributes_that_differ_fail(self) -> None:
        for name, value in {
            "SubSteps": 20,
            "MinDynamicSubsteps": 2,
            "MaxDynamicSubsteps": 100,
            "FirstFile": 1,
            "LastFile": 3,
            "TimestepScheme": "dynamic",
            "ModelName": "sage26",
            "SimulationName": "millennium",
        }.items():
            with self.subTest(name):
                run = self.make_run()

                def change(handle: h5py.File, name: str = name, value: Any = value) -> None:
                    group = handle["RunProperties"]
                    if isinstance(value, str):
                        text_attribute(group, name, value, 1024)
                    else:
                        group.attrs.create(name, np.array([value], dtype="i4"))

                self.edit(run, "model.hdf5", change)
                self.fails(self.verify(run), f"attribute {name} is {value}", 1)
                shutil.rmtree(run)

    def test_absent_master_attribute_fails(self) -> None:
        run = self.make_run()
        self.edit(run, "model.hdf5", lambda h: h["RunProperties"].attrs.__delitem__("SubSteps"))
        self.fails(self.verify(run), r"attribute SubSteps is \(absent\)", 1)

    def test_dynamic_scheme_of_the_run_file_is_the_reference(self) -> None:
        run = self.make_run(DYNAMIC_RUN, scheme=(10, "fixed", 1, 200))
        self.fails(self.verify(run), "TimestepScheme|MinDynamicSubsteps|MaxDynamicSubsteps", 3)

    def test_output_snapshots_are_exactly_those_listed(self) -> None:
        for file in ("model.hdf5", "model_001.hdf5"):
            with self.subTest(file):
                run = self.make_run()
                self.edit(run, file, lambda handle: handle.move("Snap037", "Snap036"))
                self.fails(
                    self.verify(run),
                    rf"{re.escape(file)}: (output snapshot Snap037 is missing|Snap036 is not)",
                    2,
                )
                shutil.rmtree(run)

    def test_output_snapshot_must_be_a_group_with_galaxies(self) -> None:
        def relink(link: Any) -> Callable[[h5py.File], None]:
            def change(handle: h5py.File) -> None:
                del handle["Snap037"]
                handle["Snap037"] = link

            return change

        def no_galaxies(handle: h5py.File) -> None:
            del handle["Snap037/Galaxies"]

        def linked_galaxies(handle: h5py.File) -> None:
            no_galaxies(handle)
            handle["Snap037/Galaxies"] = h5py.SoftLink("/nowhere")

        def borrowed_galaxies(handle: h5py.File) -> None:
            no_galaxies(handle)
            handle["Snap037/Galaxies"] = h5py.SoftLink("/Snap063/Galaxies")

        def grouped_galaxies(handle: h5py.File) -> None:
            no_galaxies(handle)
            handle.create_group("Snap037/Galaxies")

        outside = h5py.ExternalLink("gone.hdf5", "/Snap037")
        for case, file, change, pattern in (
            (
                "dangling soft link",
                "model_001.hdf5",
                relink(h5py.SoftLink("/nowhere")),
                "Snap037 is not a group",
            ),
            (
                "soft link to another snapshot",
                "model_001.hdf5",
                relink(h5py.SoftLink("/Snap063")),
                "Snap037 is not a group",
            ),
            ("external link", "model_001.hdf5", relink(outside), "Snap037 is not a group"),
            ("dataset", "model_001.hdf5", relink(np.arange(3)), "Snap037 is not a group"),
            (
                "dangling soft link",
                "model.hdf5",
                relink(h5py.SoftLink("/nowhere")),
                "Snap037 is not a group",
            ),
            ("no Galaxies", "model_001.hdf5", no_galaxies, "Snap037 has no Galaxies dataset"),
            (
                "Galaxies a dangling link",
                "model_001.hdf5",
                linked_galaxies,
                "Snap037 has no Galaxies dataset",
            ),
            (
                "Galaxies borrowed",
                "model_001.hdf5",
                borrowed_galaxies,
                "Snap037 has no Galaxies dataset",
            ),
            (
                "Galaxies a group",
                "model_001.hdf5",
                grouped_galaxies,
                "Snap037 has no Galaxies dataset",
            ),
        ):
            with self.subTest(case=case, file=file):
                run = self.make_run()
                self.edit(run, file, change)
                self.fails(self.verify(run), rf"{re.escape(file)}: output snapshot {pattern}", 1)
                shutil.rmtree(run)

    def test_output_snapshot_without_rows_passes(self) -> None:
        self.passes(self.verify(self.make_run(count=0)))

    def test_master_links_are_not_followed(self) -> None:
        run = self.make_run()
        opened = []
        real = h5py.File

        def record(path: Any, *args: Any, **kwargs: Any) -> h5py.File:
            opened.append(Path(path).name)
            return real(path, *args, **kwargs)

        def point_elsewhere(handle: h5py.File) -> None:
            del handle["Snap063/File000/Galaxies"]
            handle["Snap063/File000/Galaxies"] = h5py.ExternalLink("gone.hdf5", "/none")

        self.edit(run, "model.hdf5", point_elsewhere)
        with mock.patch.object(checks.h5py, "File", side_effect=record):
            self.passes(self.verify(run))
        self.assertEqual(sorted(opened), ["model.hdf5", "model_000.hdf5", "model_001.hdf5"])

    def test_record_that_is_not_of_a_complete_run_fails(self) -> None:
        for key, value in (
            ("state", "failed"),
            ("state", "running"),
            ("exit_status", 1),
            ("exit_status", None),
            ("exit_status", False),
            ("run_file_sha256", "0" * 64),
        ):
            with self.subTest(key=key, value=value):
                run = self.make_run()
                edit_json(run / "run.json", key, value=value)
                self.fails(self.verify(run), f"{key} is", 1)
                shutil.rmtree(run)

    def test_run_of_an_earlier_run_file_fails(self) -> None:
        run = self.make_run()
        with (self.runfiles / f"{FULL}.yaml").open("a") as handle:
            handle.write("# a comment changes the digest and not the content\n")
        self.fails(self.verify(run), "run_file_sha256", 1)

    def test_run_file_copy_is_compared_in_order(self) -> None:
        text = RUN_FILES[FULL]
        order = "    Efficiency: 0.05\n    EnergySN: 1.0e51\n"
        for changed in (
            text.replace("Efficiency: 0.05", "Efficiency: 0.06"),
            text.replace(order, "    EnergySN: 1.0e51\n    Efficiency: 0.05\n"),
        ):
            run = self.make_run(copy_text=changed)
            self.fails(self.verify(run), r"metadata/.*modules\.parameters", 1)
            shutil.rmtree(run)
        self.passes(self.verify(self.make_run(copy_text="# another comment\n" + text)))

    def test_lost_run_file_copy_fails(self) -> None:
        run = self.make_run()
        (run / "output" / "metadata" / f"{FULL}.yaml").unlink()
        self.seal(run)
        self.fails(self.verify(run), f"{FULL}.yaml is missing", 1)

    def test_missing_tree_file_in_the_log_fails(self) -> None:
        for line in (
            "Missing tree simulations/demo-box/snapshots/trees_063.1 ... skipping",
            "\x1b[33mWARNING\x1b[0m: 1 of 2 requested input files are missing and were skipped",
            "WARNING: 1 of 1 requested input files is missing and was skipped",
        ):
            with self.subTest(line):
                run = self.make_run()
                (run / "run.log").write_text(f"start\n{line}\nMimic completed successfully\n")
                self.fails(self.verify(run), "reports a missing tree file", 1)
                shutil.rmtree(run)

    def test_lost_log_fails(self) -> None:
        run = self.make_run()
        (run / "run.log").unlink()
        self.fails(self.verify(run), "run.log is missing", 1)

    def test_manifest_names_every_file_and_no_other(self) -> None:
        run = self.make_run()
        (run / "output" / "metadata" / "extra.txt").write_text("x")
        self.fails(self.verify(run), "does not name metadata/extra.txt", 1)
        self.seal(run)
        self.passes(self.verify(run))
        (run / "output" / "metadata" / "extra.txt").unlink()
        self.fails(self.verify(run), "names metadata/extra.txt, which the output does not hold", 1)

    def test_unreadable_file_the_manifest_omits_is_an_error(self) -> None:
        run = self.make_run()
        extra = run / "output" / "extra.txt"
        extra.write_text("x")
        self.lock(extra)
        result = self.verify(run)
        self.errors(result, "extra.txt: cannot be read")
        self.assertRegex("\n".join(result.reasons), "does not name extra.txt")

    def test_manifest_digest_that_differs_fails(self) -> None:
        run = self.make_run()
        (run / "output" / "example_plot.py").write_text("print('changed')\n")
        self.fails(self.verify(run), "example_plot.py does not have the SHA-256", 1)

    def test_absent_input_is_an_error(self) -> None:
        for lost in ("run.json", "manifest.sha256", "output", "output/metadata", "reference"):
            with self.subTest(lost):
                run = self.make_run()
                path = self.runfiles / f"{FULL}.yaml" if lost == "reference" else run / lost
                shutil.move(path, self.base / "moved")
                self.errors(self.verify(run), f"{re.escape(str(path))} is absent")
                shutil.move(self.base / "moved", path)
                shutil.rmtree(run)
        self.errors(self.verify(self.base / "work" / "runs" / BOX / "none"), "none is absent")

    def test_unreadable_file_is_an_error(self) -> None:
        for name in (
            "run.json",
            "run.log",
            "manifest.sha256",
            "output/example_plot.py",
            "output/model.hdf5",
            "output/model_001.hdf5",
            f"output/metadata/{FULL}.yaml",
        ):
            with self.subTest(name):
                run = self.make_run()
                self.lock(run / name)
                self.errors(self.verify(run), re.escape(name))
                shutil.rmtree(run)

    def test_unreadable_reference_is_an_error(self) -> None:
        run = self.make_run(NO_RANGE)
        for path in (self.runfiles / f"{NO_RANGE}.yaml", self.info):
            with self.subTest(path.name):
                text = path.read_text()
                path.write_text("a: [1")
                self.errors(self.verify(run), f"{re.escape(str(path))} is not readable YAML")
                path.write_text(text)
                self.lock(path)
                self.errors(self.verify(run), f"{re.escape(str(path))} cannot be read")
                path.chmod(0o644)
        self.passes(self.verify(run))

    def test_file_that_is_not_what_it_should_be_is_an_error(self) -> None:
        for name, text in (
            ("run.json", "{"),
            ("run.json", "[]"),
            ("manifest.sha256", "not a manifest\n"),
            ("output/model_000.hdf5", "not HDF5"),
            (f"output/metadata/{FULL}.yaml", "a: [1"),
            (f"output/metadata/{FULL}.yaml", "a: 1\na: 2\n"),
        ):
            with self.subTest(name=name, text=text):
                run = self.make_run()
                (run / name).write_text(text)
                if name.startswith("output"):
                    self.seal(run)
                self.errors(self.verify(run), re.escape(name))
                shutil.rmtree(run)

    def test_error_wins_and_every_reason_is_listed(self) -> None:
        run = self.make_run(parameters=PARAMETERS[:2])
        edit_json(run / "run.json", "state", value="failed")
        (run / "manifest.sha256").unlink()
        result = self.verify(run)
        self.errors(result, "manifest.sha256 is absent")
        text = "\n".join(result.reasons)
        self.assertIn("state is 'failed'", text)
        self.assertIn("Parameters row 2 is (absent)", text)


# ---------------------------------------------------------------------------------------------
# last_rung_is_shipped and one_group_apart
# ---------------------------------------------------------------------------------------------


class LadderCase(Case):
    """A copy of the ladder, its generated run files and the shipped run files."""

    def setUp(self) -> None:
        super().setUp()
        self.root = self.base / "repo"
        lab = self.root / "experiments" / "lab-ladder"
        shutil.copytree(LAB / "runfiles", lab / "runfiles")
        shutil.copy(LAB / "ladder.yaml", lab / "ladder.yaml")
        self.ladder = lab / "ladder.yaml"
        for package in PACKAGES:
            for box in BOXES:
                path = self.shipped(package, box)
                path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(REPO / path.relative_to(self.root), path)

    def shipped(self, package: str, box: str = BOXES[0]) -> Path:
        return self.root / "models" / package / "input" / f"{package}_{box}.yaml"

    def rung(self, name: str, box: str = BOXES[0]) -> Path:
        return self.ladder.parent / "runfiles" / box / f"{name}.yaml"


def assert_absent_inputs_are_errors(case: LastRungTests | OneGroupTests, rung: str) -> None:
    """Assert that ``case.judge`` errs when the run file of `rung`, the shipped run file or the
    ladder is absent, and on a package or box the ladder does not have."""
    for path in (case.rung(rung), case.shipped("sage16"), case.ladder):
        with case.subTest(path.name):
            shutil.move(path, case.base / "moved")
            try:
                case.errors(case.judge("sage16"), f"{re.escape(str(path))} is absent")
            finally:
                shutil.move(case.base / "moved", path)
    case.errors(case.judge("sham"), "no package 'sham'")
    case.errors(case.judge("sage16", "uchuu"), "no box 'uchuu'")


def assert_unreadable_inputs_are_errors(
    case: LastRungTests | OneGroupTests, rung: str, invalid_yaml: str
) -> None:
    """Assert that ``case.judge`` errs when the run file of `rung`, the shipped run file or the
    ladder holds `invalid_yaml`, and when it cannot be read."""
    for path in (case.rung(rung), case.shipped("sage16"), case.ladder):
        with case.subTest(path.name):
            text = path.read_text()
            path.write_text(invalid_yaml)
            try:
                case.errors(case.judge("sage16"), f"{re.escape(str(path))} is not readable YAML")
            finally:
                path.write_text(text)
            case.lock(path)
            try:
                case.errors(case.judge("sage16"), f"{re.escape(str(path))} cannot be read")
            finally:
                path.chmod(0o644)


class LastRungTests(LadderCase):
    def judge(self, package: str, box: str = BOXES[0]) -> checks.Verdict:
        return checks.last_rung_is_shipped(package, box, self.root)

    def test_every_last_rung_passes(self) -> None:
        for package in PACKAGES:
            for box in BOXES:
                with self.subTest(package=package, box=box):
                    self.passes(self.judge(package, box))

    def test_two_modules_exchanged_fail(self) -> None:
        heating = "      - sage_radio_mode_heating: process_by_galaxy\n"
        cooling = "      - sage_apply_cooling: process_by_galaxy\n"
        replace_text(self.rung("sage16-10-radio-mode"), heating + cooling, cooling + heating)
        self.fails(self.judge("sage16"), r"modules\.phases\.galaxy_physics\[[45]\]")

    def test_order_of_phases_and_parameters_counts(self) -> None:
        path = self.rung("sage16-10-radio-mode")
        text = path.read_text()
        physics, mergers = text.index("    galaxy_physics:"), text.index("    satellite_mergers:")
        end = text.index("  post_timestep:")
        path.write_text(text[:physics] + text[mergers:end] + text[physics:mergers] + text[end:])
        self.fails(self.judge("sage16"), r"key order of modules\.phases", 1)
        a, b = "    RecycleFraction: 0.43\n", "    Yield: 0.025\n"
        path.write_text(text.replace(a + b, b + a))
        self.fails(self.judge("sage16"), r"key order of modules\.parameters", 1)

    def test_parameter_value_that_differs_fails(self) -> None:
        replace_text(self.rung("sage26-06-ram-pressure"), "EtaSN: 5.0e-3", "EtaSN: 5.1e-3")
        self.fails(self.judge("sage26"), r"parameters\.EtaSN is 0\.0051", 1)

    def test_every_time_step_key_is_compared(self) -> None:
        path = self.rung("sage26-06-ram-pressure")
        text = path.read_text()
        for line in (
            "SubSteps: 10\n",
            "TimestepScheme: dynamic\n",
            "MinDynamicSubsteps: 10\n",
            "MaxDynamicSubsteps: 30\n",
        ):
            with self.subTest(line):
                path.write_text(text.replace("\n" + line, "\n"))
                self.fails(self.judge("sage26"), rf"{line.split(':')[0]} is \(absent\)", 1)

    def test_what_a_rung_may_change_is_not_compared(self) -> None:
        path = self.rung("sage16-10-radio-mode")
        replace_text(path, "last_file: 7", "last_file: 5")
        replace_text(path, "/sage16-10-radio-mode/output", "/elsewhere")
        replace_text(path, "snapshot_list: [63, ", "snapshot_list: [")
        self.passes(self.judge("sage16"))

    def test_input_block_of_the_file_range_alone_may_be_on_one_side(self) -> None:
        # The shipped sage16 run file has an input block on Millennium and none on mini-Millennium.
        block = "input:\n  first_file: 0\n  last_file: {}\n"
        self.assertNotIn("input:", self.shipped("sage16").read_text())
        self.passes(self.judge("sage16"))
        replace_text(self.rung("sage16-10-radio-mode", BOXES[1]), block.format(511), "")
        self.passes(self.judge("sage16", BOXES[1]))
        replace_text(self.rung("sage16-10-radio-mode"), block.format(7), "input: {}\n")
        self.passes(self.judge("sage16"))

    def test_other_content_that_differs_fails(self) -> None:
        path = self.rung("sage16-10-radio-mode")
        text = path.read_text()
        for old, new, reason in (
            ("output_format: hdf5", "output_format: binary", r"output\.output_format is binary"),
            ("output_filename: model", "output_filename: other", r"output\.output_filename is oth"),
            (
                "  last_file: 7\n",
                "  last_file: 7\n  tree_name: trees\n",
                r"input\.tree_name is trees in .* \(absent\) in the shipped",
            ),
            ("SubSteps: 10\n", "SubSteps: 10\nExtra: 1\n", r"value of Extra is 1 in .* \(absent\)"),
            ("name: sage16\n", "name: sage26\n", r"model\.name is sage26 in .* sage16 in the ship"),
            ("  output_format: hdf5\n", "", r"output\.output_format is \(absent\)"),
        ):
            with self.subTest(new or old):
                path.write_text(text)
                replace_text(path, old, new)
                self.fails(self.judge("sage16"), reason, 1)

    def test_key_the_shipped_run_file_alone_has_fails(self) -> None:
        path = self.shipped("sage16")
        text = path.read_text()
        for extra, reason in (
            ("Extra: 1\n", r"value of Extra is \(absent\) in .* and 1 in the shipped"),
            ("input:\n  tree_name: trees\n", r"input\.tree_name is \(absent\) in .* and trees"),
        ):
            with self.subTest(extra):
                path.write_text(text + extra)
                self.fails(self.judge("sage16"), reason, 1)

    def test_lost_output_block_fails(self) -> None:
        path = self.rung("sage16-10-radio-mode")
        text = path.read_text()
        start, end = text.index("output:\n"), text.index("SubSteps:")
        path.write_text(text[:start] + text[end:])
        self.fails(self.judge("sage16"), r"value of output is \(absent\)", 1)

    def test_output_key_order_matters_and_top_level_order_does_not(self) -> None:
        path = self.rung("sage16-10-radio-mode")
        text = path.read_text()
        start, end = text.index("model:\n"), text.index("output:\n")
        path.write_text(text[:start] + text[end:] + text[start:end])
        self.passes(self.judge("sage16"))
        path.write_text(text)
        replace_text(path, "  output_filename: model\n", "")
        replace_text(
            path, "  output_format: hdf5\n", "  output_format: hdf5\n  output_filename: model\n"
        )
        self.fails(self.judge("sage16"), "key order of output is", 1)

    def test_section_that_is_not_a_mapping_is_an_error(self) -> None:
        for path in (self.rung("sage16-10-radio-mode"), self.shipped("sage16")):
            text = path.read_text()
            for section in ("input", "output"):
                for value in ("", " [1]", " hdf5"):
                    with self.subTest(file=path.name, section=section, value=value):
                        lines = re.sub(rf"(?m)^{section}:\n(?:  .*\n)+", "", text)
                        path.write_text(f"{lines}{section}:{value}\n")
                        self.errors(self.judge("sage16"), f"{section} is not a mapping")
            path.write_text(text)

    def test_shipped_control_is_not_the_reference(self) -> None:
        replace_text(self.rung("shipped-sage16"), "Yield: 0.025", "Yield: 0.5")
        self.passes(self.judge("sage16"))
        replace_text(self.shipped("sage16"), "SfrEfficiency:", "SfrEfficiency: 9 #")
        self.fails(self.judge("sage16"), r"parameters\.SfrEfficiency is 0\.05", 1)

    def test_absent_input_is_an_error(self) -> None:
        assert_absent_inputs_are_errors(self, "sage16-10-radio-mode")

    def test_unreadable_file_is_an_error(self) -> None:
        assert_unreadable_inputs_are_errors(self, "sage16-10-radio-mode", "a: [1")


# A three-rung ladder and hand-written run files. It exercises one module in two modes, an early
# phase before a late phase, and a middle rung with its own time step.
SMALL_LADDER = """boxes:
  mini-millennium: {snapshots: shipped}
packages:
  sage16:
    rungs:
      - name: one
        entries: [{phase: late, module: stars}]
        parameters: [B]
      - name: two
        entries: [{phase: early, module: stars, mode: process_per_event}]
        parameters: [A]
        timestep: {set: {SubSteps: 5}, omit: [TimestepScheme]}
      - name: three
        entries:
          - {phase: early, module: stars, mode: process_by_galaxy}
          - {phase: post_timestep, module: finish}
        parameters: []
"""
SMALL_SHIPPED = """model: {name: sage16}
output: {output_directory: output/x}
SubSteps: 10
TimestepScheme: dynamic
modules:
  pre_timestep:
  phases:
    early:
      - stars: process_by_galaxy
      - stars: process_per_event
    late:
      - stars: process_by_galaxy
  post_timestep:
    - finish: process_full_halo
  parameters: {A: 1, B: 2}
"""
SMALL_RUNGS = {
    "one": """model: {name: sage16}
output: {output_directory: output/one}
SubSteps: 10
TimestepScheme: dynamic
modules:
  pre_timestep:
  phases:
    late:
      - stars: process_by_galaxy
  post_timestep:
  parameters: {B: 2}
""",
    "two": """model: {name: sage16}
output: {output_directory: output/two}
SubSteps: 5
modules:
  pre_timestep:
  phases:
    early:
      - stars: process_per_event
    late:
      - stars: process_by_galaxy
  post_timestep:
  parameters: {A: 1, B: 2}
""",
    "three": """model: {name: sage16}
output: {output_directory: output/three}
SubSteps: 10
TimestepScheme: dynamic
modules:
  pre_timestep:
  phases:
    early:
      - stars: process_by_galaxy
      - stars: process_per_event
    late:
      - stars: process_by_galaxy
  post_timestep:
    - finish: process_full_halo
  parameters: {A: 1, B: 2}
""",
}


class OneGroupTests(LadderCase):
    def judge(self, package: str, box: str = BOXES[0]) -> checks.Verdict:
        return checks.one_group_apart(package, box, self.root)

    def test_every_ladder_passes(self) -> None:
        for package in PACKAGES:
            for box in BOXES:
                with self.subTest(package=package, box=box):
                    self.passes(self.judge(package, box))

    def use_small_ladder(self) -> None:
        self.ladder.write_text(SMALL_LADDER)
        self.shipped("sage16").write_text(SMALL_SHIPPED)
        for name, text in SMALL_RUNGS.items():
            self.rung(name).write_text(text)

    def test_hand_written_ladder_passes(self) -> None:
        self.use_small_ladder()
        self.passes(self.judge("sage16"))

    def test_hand_written_ladder_fails_on_each_fault(self) -> None:
        for name, old, new, pattern in (
            ("two", "      - stars: process_per_event", "      - stars: process_by_galaxy", "two"),
            ("two", "{A: 1, B: 2}", "{B: 2, A: 1}", r"key order of modules\.parameters"),
            ("two", "{A: 1, B: 2}", "{A: 1.0, B: 2}", r"parameters\.A is 1(\.0 in two| in three)"),
            ("two", "SubSteps: 5", "SubSteps: 10", "SubSteps"),
            ("three", "TimestepScheme: dynamic\n", "", r"TimestepScheme is \(absent\) in three"),
            ("three", "{name: sage16}", "{name: sage26}", r"model\.name is sage26 in three"),
        ):
            with self.subTest(name=name, new=new):
                self.use_small_ladder()
                replace_text(self.rung(name), old, new)
                self.fails(self.judge("sage16"), pattern)

    def test_rung_that_adds_nothing_fails(self) -> None:
        """A rung whose run file is the one before it, as the ladder's change leaves it."""
        for what, spec_after, change in (
            ("an empty group", "", "        entries: []\n        parameters: []\n"),
            (
                "a switch restored to the shipped value",
                "    classic_switches: {B: 2}\n",
                "        restore: [B]\n",
            ),
        ):
            with self.subTest(what):
                self.use_small_ladder()
                text = SMALL_LADDER.replace("  sage16:\n", f"  sage16:\n{spec_after}")
                self.ladder.write_text(f"{text}      - name: four\n{change}")
                self.rung("four").write_text(SMALL_RUNGS["three"].replace("/three", "/four"))
                self.fails(self.judge("sage16"), "four adds nothing to three", 1)

    def test_second_group_added_fails(self) -> None:
        """A rung that holds the next rung's group too is two groups from the one before."""
        own, following = self.rung("sage16-03-star-formation"), self.rung("sage16-04-reionization")
        own.write_text(following.read_text())
        result = self.judge("sage16")
        self.fails(result, "sage_reionization|pre_timestep")
        text = "\n".join(result.reasons)
        self.assertRegex(text, "in sage16-03-star-formation, and sage16-02-cooling with")
        self.assertRegex(text, "sage16-03-star-formation already holds pre_timestep")

    def test_second_switch_restored_fails(self) -> None:
        replace_text(self.rung("sage26-02-cgm"), "SFprescription: 0", "SFprescription: 1")
        self.fails(self.judge("sage26"), r"SFprescription", 2)  # too early, then not at all

    def test_switch_not_restored_fails(self) -> None:
        replace_text(self.rung("sage26-04-fire"), "FIREmodeOn: 1", "FIREmodeOn: 0")
        self.fails(self.judge("sage26"), "FIREmodeOn", 2)

    def test_join_differs_by_the_time_step_alone(self) -> None:
        join = self.rung("sage26-00-join")
        text = join.read_text()
        for old, new, pattern in (
            ("TimestepScheme: fixed", "TimestepScheme: dynamic", "TimestepScheme"),
            ("TimestepScheme: fixed\n", "", "TimestepScheme"),
            ("modules:\n", "MinDynamicSubsteps: 10\nmodules:\n", "MinDynamicSubsteps"),
            ("SubSteps: 10", "SubSteps: 20", "SubSteps"),
            ("EtaSN: 5.0e-3", "EtaSN: 6.0e-3", "EtaSN"),
        ):
            with self.subTest(new):
                join.write_text(text.replace(old, new))
                self.fails(self.judge("sage26"), pattern, 1)

    def test_other_content_that_differs_fails(self) -> None:
        path = self.rung("sage16-05-supernova")
        text = path.read_text()
        for old, new in (
            ("last_file: 7", "last_file: 5"),
            ("[63, 37,", "[63, 36,"),
            ("SubSteps: 10", "SubSteps: 20"),
            ("Yield: 0.025", "Yield: 0.03"),
            ("output_format: hdf5", "output_format: binary"),
        ):
            with self.subTest(new):
                path.write_text(text.replace(old, new))
                self.fails(self.judge("sage16"), "sage16-05-supernova", 2)

    def test_output_directory_is_set_aside(self) -> None:
        path = self.rung("sage16-05-supernova")
        path.write_text(path.read_text().replace("output_directory: ", "output_directory: else/"))
        self.passes(self.judge("sage16"))

    def test_absent_input_is_an_error(self) -> None:
        assert_absent_inputs_are_errors(self, "sage16-05-supernova")

    def test_unreadable_file_is_an_error(self) -> None:
        assert_unreadable_inputs_are_errors(self, "sage16-05-supernova", "a: 1\na: 2\n")

    def test_ladder_that_the_shipped_file_does_not_bear_out_is_an_error(self) -> None:
        for old, new, pattern in (
            ("module: sage_apply_cooling}", "module: sage_none}", "is 0 entries"),
            ("parameters: [GlobalBaryonFraction]", "parameters: [None1]", "None1 .* not shipped"),
        ):
            with self.subTest(new):
                shutil.copy(LAB / "ladder.yaml", self.ladder)
                replace_text(self.ladder, old, new)
                self.errors(self.judge("sage16"), pattern)


# ---------------------------------------------------------------------------------------------
# join_control
# ---------------------------------------------------------------------------------------------

JOIN = "sage26-00-join"
JOIN_CONTROL = "sage26-00-join-control"
RUNS = "experiments/lab-ladder/work/runs"

# The parameters in which each box's join control differs from its join rung, with the join
# rung's value and the control's, as the run files have them.
JOIN_DIFFERENCES = {
    "mini-millennium": [
        ("FeedbackReheatingEpsilon", "2.9", "3.0"),
        ("ReIncorporationFactor", "0.19", "0.15"),
    ],
    "millennium": [
        ("FeedbackReheatingEpsilon", "2.9", "3.0"),
        ("ReIncorporationFactor", "0.19", "0.15"),
    ],
    "mini-uchuu": [
        ("FeedbackReheatingEpsilon", "2.9", "3.0"),
        ("ReIncorporationFactor", "0.19", "0.15"),
    ],
}


class JoinControlTests(LadderCase):
    def setUp(self) -> None:
        super().setUp()
        for box in BOXES:
            path = self.info(box)
            path.parent.mkdir(parents=True)
            shutil.copy(REPO / path.relative_to(self.root), path)

    def info(self, box: str = BOXES[0]) -> Path:
        return self.root / "simulations" / box / "simulation_info.yaml"

    def judge(self, box: str = BOXES[0]) -> checks.Verdict:
        return checks.join_control(box, self.root)

    def control(self, box: str = BOXES[0]) -> Path:
        return self.rung(JOIN_CONTROL, box)

    def edit_join_control(self, old: str, new: str) -> None:
        """Replace text in the ``join_control`` block of the ladder, which holds it once."""
        text = self.ladder.read_text()
        start, end = text.index("join_control:\n"), text.index("\npackages:\n")
        block = text[start:end]
        self.assertEqual(block.count(old), 1, old)
        self.ladder.write_text(text[:start] + block.replace(old, new) + text[end:])

    def test_checker_and_generator_hold_the_same_join_control_shape_rules(self) -> None:
        # The checker may not import the generator it checks, so each holds its own copy.
        self.assertEqual(checks.JOIN_CONTROL_FIELDS, generate.JOIN_CONTROL_FIELDS)
        self.assertEqual(checks.JOIN_CONTROL_RULES, generate.JOIN_CONTROL_RULES)
        self.assertEqual(checks.PLAIN_DECIMAL.pattern, generate.PLAIN_DECIMAL.pattern)
        self.assertEqual(checks.PLAIN_DECIMAL.flags, generate.PLAIN_DECIMAL.flags)

    def test_every_box_passes_and_reports_the_parameters_that_differ_from_the_join(self) -> None:
        for box, differences in JOIN_DIFFERENCES.items():
            with self.subTest(box=box):
                result = self.judge(box)
                self.passes(result)
                self.assertEqual(
                    result.differences,
                    [
                        {"parameter": name, "join": join, "join_control": control}
                        for name, join, control in differences
                    ],
                )

    def test_join_that_differs_in_all_three_parameters_reports_each(self) -> None:
        replace_text(
            self.rung(JOIN, "mini-uchuu"),
            "RadioModeEfficiency: 0.054192",
            "RadioModeEfficiency: 0.0584",
        )
        result = self.judge("mini-uchuu")
        self.passes(result)
        self.assertEqual(
            [item["parameter"] for item in result.differences],
            ["FeedbackReheatingEpsilon", "ReIncorporationFactor", "RadioModeEfficiency"],
        )
        self.assertEqual(
            result.differences[2],
            {"parameter": "RadioModeEfficiency", "join": "0.0584", "join_control": "0.054192"},
        )

    def test_fourth_parameter_changed_fails(self) -> None:
        replace_text(self.control(), "SfrEfficiency: 0.05", "SfrEfficiency: 0.06")
        self.fails(self.judge(), r"modules\.parameters\.SfrEfficiency is 0\.06 in the join cont", 1)

    def test_parameter_not_at_the_shipped_value_fails(self) -> None:
        for old, new, reason in (
            (
                "FeedbackReheatingEpsilon: 3.0",
                "FeedbackReheatingEpsilon: 2.9",
                r"parameter FeedbackReheatingEpsilon is 2\.9 .* rule shipped gives 3\.0 ",
            ),
            (
                "ReIncorporationFactor: 0.15",
                "ReIncorporationFactor: 0.19",
                r"parameter ReIncorporationFactor is 0\.19 .* rule shipped gives 0\.15 ",
            ),
        ):
            for box in BOXES:
                with self.subTest(new, box=box):
                    path = self.control(box)
                    text = path.read_text()
                    replace_text(path, old, new)
                    result = self.judge(box)
                    self.fails(result, reason, 1)
                    name = old.split(":")[0]
                    self.assertNotIn(name, [d["parameter"] for d in result.differences])
                    path.write_text(text)

    def test_radio_mode_efficiency_not_multiplied_by_hubble_h_fails(self) -> None:
        replace_text(
            self.control("mini-uchuu"), "RadioModeEfficiency: 0.054192", "RadioModeEfficiency: 0.08"
        )
        result = self.judge("mini-uchuu")
        self.fails(
            result,
            r"parameter RadioModeEfficiency is 0\.08 .* rule shipped_times_hubble_h gives "
            r"0\.054192 from sage16_mini-uchuu\.yaml and hubble_h 0\.6774$",
            1,
        )
        self.assertIn(
            {"parameter": "RadioModeEfficiency", "join": "0.054192", "join_control": "0.08"},
            result.differences,
        )

    def test_product_follows_the_box_hubble_h(self) -> None:
        # On mini-Millennium the product equals the join's value, so that value alone cannot tell
        # computing the product from copying the join's value.
        replace_text(self.info(), "hubble_h: 0.73", "hubble_h: 0.5")
        self.fails(
            self.judge(),
            r"parameter RadioModeEfficiency is 0\.0584 .* gives 0\.04 from .* 0\.5$",
            1,
        )

    def test_values_are_compared_as_decimals(self) -> None:
        path = self.control("mini-uchuu")
        text = path.read_text()
        for old, new in (
            ("FeedbackReheatingEpsilon: 3.0", "FeedbackReheatingEpsilon: 3"),
            ("FeedbackReheatingEpsilon: 3.0", "FeedbackReheatingEpsilon: 3.000"),
            ("RadioModeEfficiency: 0.054192", "RadioModeEfficiency: 0.0541920"),
        ):
            with self.subTest(new):
                path.write_text(text)
                replace_text(path, old, new)
                self.passes(self.judge("mini-uchuu"))
        # 0.08 times 0.6774 in binary floating point is 0.054192000000000004.
        self.assertNotEqual(0.08 * 0.6774, 0.054192)
        for old, new, reason in (
            (
                "RadioModeEfficiency: 0.054192",
                "RadioModeEfficiency: 0.054192000000000004",
                r"RadioModeEfficiency is 0\.054192000000000004",
            ),
            (
                "RadioModeEfficiency: 0.054192",
                "RadioModeEfficiency: 5.4192e-2",
                r"RadioModeEfficiency is '5\.4192e-2' in the join control's run file, which is "
                r"not a number written as a plain decimal, and the rule .* gives 0\.054192 ",
            ),
            (
                "ReIncorporationFactor: 0.15",
                "ReIncorporationFactor: '0.15'",
                r"ReIncorporationFactor is '0\.15' in the join control's run file, which is "
                r"quoted and not a number written as a plain decimal, and the rule shipped gives "
                r"0\.15 ",
            ),
        ):
            with self.subTest(new):
                path.write_text(text)
                replace_text(path, old, new)
                self.fails(self.judge("mini-uchuu"), reason, 1)

    def test_numbers_of_the_other_keys_are_compared_as_written(self) -> None:
        # YAML reads 012 as the octal 10; Mimic reads 12.
        replace_text(self.control(), "SubSteps: 10\n", "SubSteps: 012\n")
        self.fails(self.judge(), r"^value of SubSteps is 012 in the join control's run file", 1)

    def test_booleans_and_nulls_of_the_other_keys_are_compared_as_written(self) -> None:
        # YAML reads `on` and `true` as one boolean, and `~` and `null` as one null; Mimic reads
        # each as the text it is.
        join, control = self.rung(JOIN), self.control()
        texts = {path: path.read_text() for path in (join, control)}
        for section, key, join_value, control_value in (
            ("output", "output_filename", "on", "true"),
            ("output", "output_filename", "~", "null"),
        ):
            with self.subTest(join=join_value, control=control_value):
                for path, value in ((join, join_value), (control, control_value)):
                    path.write_text(texts[path])
                    replace_text(path, f"{key}: model\n", f"{key}: {value}\n")
                self.assertEqual(
                    *(yaml.safe_load(path.read_text())[section][key] for path in (join, control))
                )
                self.fails(
                    self.judge(),
                    rf"^value of {section}\.{key} is {control_value} in the join control's run "
                    rf"file, and {re.escape(join_value)} in {JOIN}'s$",
                    1,
                )

    def test_tagged_scalars_are_compared_as_written(self) -> None:
        # With their tags resolved, both would be the integer 10; Mimic reads 012 as 12.
        replace_text(self.rung(JOIN), "SubSteps: 10\n", "SubSteps: !!int 10\n")
        replace_text(self.control(), "SubSteps: 10\n", "SubSteps: !!int 012\n")
        self.fails(
            self.judge(),
            rf"^value of SubSteps is 012 in the join control's run file, and 10 in {JOIN}'s$",
            1,
        )

    def test_tagged_shipped_value_is_read_as_the_generator_reads_it(self) -> None:
        replace_text(
            self.shipped("sage16"),
            "FeedbackReheatingEpsilon: 3.0",
            "FeedbackReheatingEpsilon: !!float 3.0",
        )
        files = generate.build_runfiles(generate.load_ladder(self.ladder), self.root)
        self.assertEqual(files[f"{BOXES[0]}/{JOIN_CONTROL}.yaml"], self.control().read_text())
        result = self.judge()
        self.passes(result)
        self.assertEqual(
            result.differences,
            [
                {"parameter": name, "join": join, "join_control": control}
                for name, join, control in JOIN_DIFFERENCES[BOXES[0]]
            ],
        )

    def test_key_given_twice_in_the_control_is_an_error(self) -> None:
        replace_text(self.control(), "SubSteps: 10\n", "SubSteps: 10\nSubSteps: 10\n")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            status = checks.main(["join-control", BOXES[0], "--root", str(self.root)])
        data = json.loads(out.getvalue())
        self.assertEqual((status, data["verdict"]), (2, "error"))
        self.assertEqual(len(data["reasons"]), 1, data["reasons"])
        self.assertRegex(
            data["reasons"][0],
            rf"^{re.escape(str(self.control()))} line \d+: key 'SubSteps' is given twice$",
        )

    def test_quoted_scalar_against_the_same_plain_text_is_named_quoted(self) -> None:
        replace_text(self.control(), "output_filename: model\n", "output_filename: 'model'\n")
        self.fails(
            self.judge(),
            r"^value of output\.output_filename is 'model' \(quoted\) in the join control's run "
            rf"file, and model in {JOIN}'s$",
            1,
        )

    def test_shipped_decimal_that_yaml_reads_as_text_is_read_as_the_generator_reads_it(
        self,
    ) -> None:
        # 08 is no YAML number (it is neither octal nor decimal), and the generator takes it as 8.
        self.assertEqual(generate.plain_decimal("08", "a value"), decimal.Decimal(8))
        replace_text(
            self.shipped("sage16"), "FeedbackReheatingEpsilon: 3.0", "FeedbackReheatingEpsilon: 08"
        )
        files = generate.build_runfiles(generate.load_ladder(self.ladder), self.root)
        text = files[f"{BOXES[0]}/{JOIN_CONTROL}.yaml"]
        self.assertIn("    FeedbackReheatingEpsilon: 08\n", text)
        self.control().write_text(text)
        result = self.judge()
        self.passes(result)
        self.assertEqual(
            result.differences[0],
            {"parameter": "FeedbackReheatingEpsilon", "join": "2.9", "join_control": "08"},
        )
        quoted = text.replace("FeedbackReheatingEpsilon: 08", "FeedbackReheatingEpsilon: '08'")
        self.control().write_text(quoted)
        self.fails(
            self.judge(),
            r"parameter FeedbackReheatingEpsilon is '08' in the join control's run file, which is "
            r"quoted and not a number written as a plain decimal, and the rule shipped gives 08 ",
            1,
        )

    def test_join_value_equal_in_another_decimal_form_is_no_difference(self) -> None:
        replace_text(self.rung(JOIN), "RadioModeEfficiency: 0.0584", "RadioModeEfficiency: 5.84e-2")
        result = self.judge()
        self.passes(result)
        self.assertEqual(
            [item["parameter"] for item in result.differences],
            ["FeedbackReheatingEpsilon", "ReIncorporationFactor"],
        )
        replace_text(self.rung(JOIN), "RadioModeEfficiency: 5.84e-2", "RadioModeEfficiency: 5.8e-2")
        self.assertIn(
            {"parameter": "RadioModeEfficiency", "join": "5.8e-2", "join_control": "0.0584"},
            self.judge().differences,
        )

    def test_join_value_in_an_exponent_form_yaml_reads_as_text_is_no_difference(self) -> None:
        replace_text(self.rung(JOIN), "RadioModeEfficiency: 0.0584", "RadioModeEfficiency: 584e-4")
        self.assertIsInstance(
            yaml.safe_load(self.rung(JOIN).read_text())["modules"]["parameters"][
                "RadioModeEfficiency"
            ],
            str,
        )
        result = self.judge()
        self.passes(result)
        self.assertEqual(
            [item["parameter"] for item in result.differences],
            ["FeedbackReheatingEpsilon", "ReIncorporationFactor"],
        )

    def test_join_value_in_no_ascii_decimal_form_is_a_difference(self) -> None:
        # Python's decimal reads both as 0.0584; neither is a decimal in ASCII digits.
        path = self.rung(JOIN)
        text = path.read_text()
        for value in ("0.058_4", "\uff10.\uff10\uff15\uff18\uff14"):
            with self.subTest(value=value):
                self.assertEqual(decimal.Decimal(value), decimal.Decimal("0.0584"))
                path.write_text(
                    text.replace("RadioModeEfficiency: 0.0584", f"RadioModeEfficiency: {value}")
                )
                result = self.judge()
                self.passes(result)
                self.assertIn(
                    {"parameter": "RadioModeEfficiency", "join": value, "join_control": "0.0584"},
                    result.differences,
                )

    def test_whole_expected_product_is_written_as_the_generator_writes_it(self) -> None:
        shipped = self.shipped("sage16", "mini-uchuu")
        texts = {path: path.read_text() for path in (shipped, self.info("mini-uchuu"))}
        for value, hubble_h, wanted in (("2", "0.5", "1.0"), ("3", "100", "300.0")):
            with self.subTest(value=value, hubble_h=hubble_h):
                for path, text in texts.items():
                    path.write_text(text)
                self.assertEqual(generate.decimal_product(value, hubble_h), wanted)
                replace_text(shipped, "RadioModeEfficiency: 0.08", f"RadioModeEfficiency: {value}")
                replace_text(self.info("mini-uchuu"), "hubble_h: 0.6774", f"hubble_h: {hubble_h}")
                self.fails(
                    self.judge("mini-uchuu"),
                    rf"RadioModeEfficiency is 0\.054192 .* gives {re.escape(wanted)} from "
                    rf"sage16_mini-uchuu\.yaml and hubble_h {hubble_h}$",
                    1,
                )

    def test_expected_product_is_written_with_every_digit(self) -> None:
        shipped, hubble_h = "0.123456789012345678", "0.678901234567890123"
        with decimal.localcontext() as context:
            context.prec = 60
            product = decimal.Decimal(shipped) * decimal.Decimal(hubble_h)
        wanted = format(product, "f").rstrip("0")
        self.assertGreater(len(product.as_tuple().digits), 28)
        replace_text(
            self.shipped("sage16", "mini-uchuu"),
            "RadioModeEfficiency: 0.08",
            f"RadioModeEfficiency: {shipped}",
        )
        replace_text(self.info("mini-uchuu"), "hubble_h: 0.6774", f"hubble_h: {hubble_h}")
        self.fails(
            self.judge("mini-uchuu"),
            rf"RadioModeEfficiency is 0\.054192 .* gives {re.escape(wanted)} from "
            rf"sage16_mini-uchuu\.yaml and hubble_h {re.escape(hubble_h)}$",
            1,
        )

    def test_named_parameter_missing_fails(self) -> None:
        replace_text(self.control(), "    ReIncorporationFactor: 0.15\n", "")
        result = self.judge()
        self.fails(result, r"has no parameter ReIncorporationFactor, which join_control sets", 1)
        self.assertEqual([d["parameter"] for d in result.differences], ["FeedbackReheatingEpsilon"])

    def test_output_directory_of_the_join_fails(self) -> None:
        replace_text(self.control(), f"/{JOIN_CONTROL}/output", f"/{JOIN}/output")
        self.fails(
            self.judge(),
            rf"output\.output_directory is .*/mini-millennium/{JOIN}/output in the join control's "
            rf"run file, and its own is experiments/lab-ladder/work/runs/mini-millennium/"
            rf"{JOIN_CONTROL}/output",
            1,
        )
        replace_text(
            self.control(), f"  output_directory: {RUNS}/mini-millennium/{JOIN}/output\n", ""
        )
        self.fails(self.judge(), r"output\.output_directory is \(absent\)", 1)

    def test_other_content_that_differs_fails(self) -> None:
        path = self.control()
        text = path.read_text()
        for old, new, reason in (
            ("output_format: hdf5", "output_format: binary", r"output\.output_format is binary"),
            ("SubSteps: 10\n", "SubSteps: 10\nExtra: 1\n", r"value of Extra is 1 in .* \(absent\)"),
            (
                "    FeedbackReheatingEpsilon: 3.0\n    FeedbackEjectionEfficiency: 0.3\n",
                "    FeedbackEjectionEfficiency: 0.3\n    FeedbackReheatingEpsilon: 3.0\n",
                r"key order of modules\.parameters",
            ),
        ):
            with self.subTest(new):
                path.write_text(text)
                replace_text(path, old, new)
                self.fails(self.judge(), reason, 1)

    def test_model_and_simulation_must_be_the_join_rung_package_and_the_box(self) -> None:
        for section, old, new in (
            ("model", "name: sage26\n", "name: sage16\n"),
            ("simulation", "name: mini-millennium\n", "name: millennium\n"),
        ):
            with self.subTest(section):
                texts = {path: path.read_text() for path in (self.control(), self.rung(JOIN))}
                replace_text(self.control(), old, new)
                self.fails(self.judge(), rf"{section}\.name is .* in the join control's", 2)
                # The same name in the join rung's run file too: the files agree, and are wrong.
                replace_text(self.rung(JOIN), old, new)
                self.fails(self.judge(), rf"^{section}\.name is {new.split()[1]} in the join", 1)
                for path, text in texts.items():
                    path.write_text(text)

    def test_missing_or_malformed_join_control_is_an_error(self) -> None:
        text = self.ladder.read_text()
        start, end = text.index("join_control:\n"), text.index("\npackages:\n")
        for change, reason in (
            (lambda: self.ladder.write_text(text[:start] + text[end + 1 :]), "has no join_control"),
            (
                lambda: self.ladder.write_text(text[:start] + "join_control: [1]\n" + text[end:]),
                r"join_control is not a mapping",
            ),
            (lambda: self.edit_join_control("  rung: sage26-00-join\n", ""), r"\.rung is missing"),
            (
                lambda: self.edit_join_control(
                    "  package: sage16\n", "  package: sage16\n  x: 1\n"
                ),
                r"unknown field\(s\) \['x'\]",
            ),
            (
                lambda: self.edit_join_control("  name: sage26-00-join-control", "  name: 7"),
                r"\.name is not a name",
            ),
            (
                lambda: self.edit_join_control("    RadioModeEfficiency:", "    7:"),
                r"join_control\.parameters: the key 7 is not a parameter's name",
            ),
            (
                lambda: self.edit_join_control(": shipped_times_hubble_h", ": shipped_times_h"),
                r"RadioModeEfficiency: the rule 'shipped_times_h' is not one of",
            ),
            (
                lambda: self.edit_join_control(
                    "  parameters:\n    FeedbackReheatingEpsilon: shipped\n"
                    "    ReIncorporationFactor: shipped\n"
                    "    RadioModeEfficiency: shipped_times_hubble_h",
                    "  parameters: {}",
                ),
                r"join_control\.parameters is empty",
            ),
            (
                lambda: self.edit_join_control("rung: sage26-00-join", "rung: sage26-01-classic"),
                r"\.rung 'sage26-01-classic' is not the join rung, sage26-00-join",
            ),
            (
                lambda: self.edit_join_control("package: sage16", "package: sage26"),
                r"\.package 'sage26' is not the first package, sage16",
            ),
            (
                lambda: self.edit_join_control(f"name: {JOIN_CONTROL}", "name: sage26-01-classic"),
                r"\.name 'sage26-01-classic' is the name of a rung",
            ),
            (
                lambda: self.edit_join_control(f"name: {JOIN_CONTROL}", "name: shipped-sage26"),
                r"\.name 'shipped-sage26' does not begin with sage26-",
            ),
        ):
            with self.subTest(reason):
                self.ladder.write_text(text)
                change()
                result = self.judge()
                self.errors(result, reason)
                self.assertEqual(len(result.reasons), 1, result.reasons)

    def test_command_line_gives_each_verdict_its_exit_status(self) -> None:
        def call(*args: str) -> tuple[int, dict[str, Any]]:
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                status = checks.main(["join-control", *args, "--root", str(self.root)])
            return status, json.loads(out.getvalue())

        status, data = call("mini-uchuu")
        self.assertEqual((status, data["check"], data["verdict"]), (0, "join_control", "pass"))
        self.assertEqual(data["subject"], {"box": "mini-uchuu"})
        self.assertEqual(
            [item["parameter"] for item in data["differences"]],
            [name for name, _, _ in JOIN_DIFFERENCES["mini-uchuu"]],
        )
        replace_text(self.control("mini-uchuu"), "SfrEfficiency: 0.05", "SfrEfficiency: 0.06")
        self.assertEqual(call("mini-uchuu")[0], 1)
        shutil.move(self.control("mini-uchuu"), self.base / "moved")
        status, data = call("mini-uchuu")
        self.assertEqual((status, data["verdict"]), (2, "error"))
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as stop:
            checks.main(["join-control"])
        self.assertEqual(stop.exception.code, 64)

    def test_run_file_that_sets_hubble_h_or_config_is_an_error_and_other_cosmology_is_not(
        self,
    ) -> None:
        # Mimic runs with a run file's hubble_h in place of the box's, and loads the simulation
        # defaults from the file simulation.config names; the product is computed from the box's
        # simulation_info.yaml alone.
        paths = (self.control(), self.rung(JOIN), self.shipped("sage16"))
        old = f"simulation:\n  name: {BOXES[0]}\n"
        for path in paths:
            for setting, refusal in (
                ("  cosmology:\n    hubble_h: 0.5\n", "simulation.cosmology.hubble_h is set"),
                ("  config: other/simulation_info.yaml\n", "simulation.config is set"),
            ):
                with self.subTest(path.name, refusal=refusal):
                    text = path.read_text()
                    replace_text(path, old, old + setting)
                    try:
                        self.errors(self.judge(), rf"^{re.escape(str(path))}: {refusal}")
                    finally:
                        path.write_text(text)
        for path in paths:
            replace_text(path, old, f"{old}  cosmology:\n    omega_matter: 0.5\n")
        self.passes(self.judge())

    def test_ladder_of_one_package_is_an_error(self) -> None:
        text = self.ladder.read_text()
        self.ladder.write_text(text[: text.index("\n  sage26:\n")] + "\n")
        self.errors(self.judge(), r"join_control needs a ladder of two packages, and it has 1")

    def test_absent_or_unusable_input_is_an_error(self) -> None:
        for path in (
            self.control(),
            self.rung(JOIN),
            self.shipped("sage16"),
            self.info(),
            self.ladder,
        ):
            with self.subTest(path.name):
                shutil.move(path, self.base / "moved")
                try:
                    result = self.judge()
                    self.errors(result, f"{re.escape(str(path))} is absent")
                    if path == self.control():
                        self.assertEqual(len(result.reasons), 1, result.reasons)
                finally:
                    shutil.move(self.base / "moved", path)
        self.errors(self.judge("uchuu"), "no box 'uchuu'")
        for old, new in (("hubble_h: 0.73", "hubble_h: 0"), ("hubble_h: 0.73", "hubble_h: 7.3e-1")):
            with self.subTest(new):
                text = self.info().read_text()
                replace_text(self.info(), old, new)
                try:
                    self.errors(
                        self.judge(), r"simulation\.cosmology\.hubble_h is .*not a positive"
                    )
                finally:
                    self.info().write_text(text)
        for path in (self.rung(JOIN), self.shipped("sage16")):
            with self.subTest(f"{path.name} without the parameter"):
                text = path.read_text()
                replace_text(path, "    ReIncorporationFactor:", "    Other:")
                try:
                    self.errors(
                        self.judge(), r"has no parameter ReIncorporationFactor, which join_c"
                    )
                finally:
                    path.write_text(text)
        replace_text(
            self.shipped("sage16"),
            "FeedbackReheatingEpsilon: 3.0",
            "FeedbackReheatingEpsilon: .inf",
        )
        self.errors(self.judge(), r"parameter FeedbackReheatingEpsilon is \.inf, not a decimal")


# ---------------------------------------------------------------------------------------------
# no_stellar_mass
# ---------------------------------------------------------------------------------------------


class NoStellarMassTests(RunCase):
    def set_mass(self, run: Path, value: float, file: str = "model_001.hdf5") -> None:
        """Give one galaxy of one file and snapshot a stellar mass."""
        with h5py.File(run / "output" / file, "r+") as handle:
            table = handle["Snap037/Galaxies"]
            rows = table[:]
            rows["StellarMass"][7] = value
            table[...] = rows

    def test_run_without_stars_passes(self) -> None:
        self.passes(checks.no_stellar_mass(self.make_run(EMPTY)))

    def test_one_galaxy_with_a_mass_fails(self) -> None:
        for value in (1.0, -1.0, float("nan"), float("inf"), 1e-45):
            with self.subTest(value):
                run = self.make_run(EMPTY)
                self.set_mass(run, value)
                for block_rows in (checks.BLOCK_ROWS, 5, 1):
                    self.fails(
                        checks.no_stellar_mass(run, block_rows),
                        r"model_001\.hdf5: Snap037/Galaxies: 1 StellarMass .*; row 7 has",
                        1,
                    )
                shutil.rmtree(run)

    def test_run_without_galaxies_is_an_error(self) -> None:
        self.errors(checks.no_stellar_mass(self.make_run(EMPTY, count=0)), "holds no galaxy")

    def test_table_without_the_field_is_an_error(self) -> None:
        def drop(handle: h5py.File) -> None:
            rows = handle["Snap063/Galaxies"][:]
            del handle["Snap063/Galaxies"]
            handle["Snap063/Galaxies"] = rows[["SnapNum", "Mvir"]]

        run = self.make_run(EMPTY)
        self.edit(run, "model_000.hdf5", drop)
        self.errors(checks.no_stellar_mass(run), "Snap063/Galaxies has no StellarMass")
        run = self.make_run(FULL)
        self.edit(run, "model_000.hdf5", lambda handle: handle.__delitem__("Snap063/Galaxies"))
        self.errors(checks.no_stellar_mass(run), "Snap063/Galaxies is absent")

    def test_per_file_outputs_are_read_and_not_the_links(self) -> None:
        run = self.make_run(EMPTY)
        self.set_mass(run, 1.0)
        with h5py.File(run / "output" / "model.hdf5", "r+") as handle:
            for snapshot in ("Snap037", "Snap063"):
                del handle[snapshot]
        self.fails(checks.no_stellar_mass(run), "model_001.hdf5", 1)

    def test_lost_output_file_fails(self) -> None:
        for lost in ("model_001.hdf5", "model.hdf5"):
            with self.subTest(lost):
                run = self.make_run(EMPTY)
                (run / "output" / lost).unlink()
                self.fails(checks.no_stellar_mass(run), f"{re.escape(lost)} is missing", 1)
                shutil.rmtree(run)

    def test_recorded_range_that_is_no_range_is_an_error(self) -> None:
        for first, last in ((1, 0), (-1, 1), (5, 3)):
            with self.subTest(first=first, last=last):
                run = self.make_run(EMPTY)
                (run / "output" / "model_001.hdf5").unlink()

                def record(handle: h5py.File, values: tuple[int, int] = (first, last)) -> None:
                    for name, value in zip(("FirstFile", "LastFile"), values, strict=True):
                        handle["RunProperties"].attrs.create(name, np.array([value], dtype="i4"))

                self.edit(run, "model.hdf5", record)
                self.errors(checks.no_stellar_mass(run), "does not record a tree-file range")
                shutil.rmtree(run)

    def test_no_partition_left_is_an_error_that_lists_them(self) -> None:
        run = self.make_run(EMPTY)
        for number in range(2):
            (run / "output" / f"model_{number:03d}.hdf5").unlink()
        result = checks.no_stellar_mass(run)
        self.errors(result, "holds no galaxy")
        for reason, number in zip(result.reasons[1:], range(2), strict=True):
            self.assertIn(f"model_{number:03d}.hdf5 is missing", reason)

    def test_absent_directory_is_an_error(self) -> None:
        self.errors(checks.no_stellar_mass(self.base / "none"), "none/output is absent")

    def test_unreadable_file_is_an_error(self) -> None:
        for name in ("model.hdf5", "model_000.hdf5"):
            with self.subTest(name):
                run = self.make_run(EMPTY)
                (run / "output" / name).write_text("not HDF5")
                self.errors(checks.no_stellar_mass(run), re.escape(name))
                shutil.rmtree(run)

    def test_no_read_exceeds_the_block(self) -> None:
        run = self.make_run(EMPTY)
        with mock.patch.object(checks, "_read_rows", wraps=checks._read_rows) as reader:
            checks.no_stellar_mass(run, 5)
        spans = [call.args[2] - call.args[1] for call in reader.call_args_list]
        self.assertEqual((max(spans), sum(spans)), (5, 2 * 2 * 12))


# ---------------------------------------------------------------------------------------------
# same_content
# ---------------------------------------------------------------------------------------------

VERSION_KEYS = ("version", "git_commit", "git_branch", "git_date", "build_date")
HDF5_FILES = ("model.hdf5", "model_000.hdf5", "model_001.hdf5")
INFO = "metadata/version_info.json"
SCHEMA = "metadata/output_schema.json"
COPY = "metadata/(run-file copy)"


class SameContentCase(Case):
    """Two outputs of one run file, by default of two builds whose provenance all differs."""

    def setUp(self) -> None:
        super().setUp()
        self.a, self.b = self.base / "a", self.base / "b"

    def write(self, out: Path, build: dict[str, str] = BUILD_A, **changes: Any) -> None:
        name = changes.pop("name", FULL)
        write_output(out, name, build, **{"modules": MODULES, "parameters": PARAMETERS, **changes})

    def write_pair(self, **changes: Any) -> None:
        for out in (self.a, self.b):
            shutil.rmtree(out, ignore_errors=True)
        self.write(self.a)
        self.write(self.b, BUILD_B, **changes)

    def edit(self, file: str, change: Callable[[h5py.File], None], out: Path | None = None) -> None:
        with h5py.File((out or self.b) / file, "r+") as handle:
            change(handle)

    def judge(self, **options: Any) -> checks.Verdict:
        return checks.same_content(self.a, self.b, **options)

    @staticmethod
    def listed(result: checks.Verdict, accepted: bool) -> set[tuple[str, str]]:
        return {
            (item["file"], item["object"])
            for item in result.differences
            if item["accepted"] is accepted
        }


class SameContentTests(SameContentCase):
    def test_same_output_has_no_difference(self) -> None:
        self.write(self.a)
        self.write(self.b)
        result = self.judge()
        self.passes(result)
        self.assertEqual(result.differences, [])

    def test_every_kind_of_provenance_may_differ_at_once(self) -> None:
        self.write_pair()
        result = self.judge()
        self.passes(result)
        expected = {
            (file, f"/RunProperties/Version attribute {key}")
            for file in HDF5_FILES
            for key in VERSION_KEYS
        }
        expected.add(("model.hdf5", "/RunProperties attribute RunEndTime"))
        for key in ("version", "git_commit", "git_branch", "build_date", "run_date"):
            expected.add((INFO, key))
        expected.add((INFO, "parameters.parameter_md5_checksum"))
        expected.add((SCHEMA, "source_md5"))
        self.assertEqual(self.listed(result, accepted=True), expected)
        self.assertEqual(len(result.differences), len(expected))
        one = next(d for d in result.differences if d["object"] == "run_date")
        self.assertEqual((one["a"], one["b"]), (BUILD_A["run_date"], BUILD_B["run_date"]))

    def test_provenance_without_its_form_fails(self) -> None:
        bad = {
            "version": ("unknown", "", "1.7", "v1.7 478", "v1.7\nv"),
            "git_commit": ("unknown", "ef1cd8e9", BUILD_B["git_commit"].upper() + "A"),
            "git_branch": ("", "a b", "a..b", "-a", "a/", "a.lock", "a~1", "/a"),
            "git_date": ("unknown", "2026-13-01", "Dec 15 2026", "2026-12-15T00:00:00Z"),
            "build_date": ("", "2026-02-30", "Dec 15 2026"),
        }
        for key, values in bad.items():
            for value in values:
                with self.subTest(key=key, value=value):
                    self.write_pair()
                    self.edit(
                        "model_000.hdf5",
                        lambda h, k=key, v=value: text_attribute(
                            h["RunProperties/Version"], k, v, 128
                        ),
                    )
                    self.fails(self.judge(), f"model_000.hdf5: .*Version attribute {key}", 1)

    def test_versions_accept_release_tags_and_commit_forms(self) -> None:
        commit = "ef1cd8e9"
        for value, passes in (
            ("v1.8", True),
            ("v1.8+build", True),
            (f"v1.8+build-12-g{commit}-dirty", True),
            ("v2/rc1", True),
            (commit, True),
            (f"{commit}-dirty", True),
            ("v1..invalid", False),
            ("v1..invalid-3-gef1cd8e9", False),
            ("v1.8.lock", False),
            ("v1.8~1", False),
            ("v1.8/", False),
            ("version1", False),
            ("1.8+build", False),
        ):
            with self.subTest(value):
                self.write_pair()
                self.edit(
                    "model_000.hdf5",
                    lambda h, v=value: text_attribute(
                        h["RunProperties/Version"], "version", v, 128
                    ),
                )
                edit_json(self.b / INFO, "version", value=value)
                if passes:
                    self.passes(self.judge())
                else:
                    self.fails(self.judge(), "version", 2)

    def test_run_end_time_without_its_form_fails(self) -> None:
        for value in ("", "2026-12-15", "2026-12-15 06:30:51", "2026-12-15T25:00:00Z"):
            with self.subTest(value):
                self.write_pair()
                self.edit(
                    "model.hdf5",
                    lambda h, v=value: text_attribute(h["RunProperties"], "RunEndTime", v, 1024),
                )
                self.fails(self.judge(), "RunEndTime", 1)

    def test_metadata_provenance_without_its_form_fails(self) -> None:
        for file, keys, value in (
            (INFO, ("version",), "unknown"),
            (INFO, ("git_commit",), "0123"),
            (INFO, ("git_branch",), "two words"),
            (INFO, ("build_date",), "2027-01-04"),
            (INFO, ("build_date",), "Foo  4 2027"),
            (INFO, ("run_date",), "2027-01-06"),
            (INFO, ("run_date",), 20270106),
            (INFO, ("run_date",), None),
            (INFO, ("parameters", "parameter_md5_checksum"), "0" * 31),
            (SCHEMA, ("source_md5",), "g" * 32),
        ):
            with self.subTest(keys=keys, value=value):
                self.write_pair()
                edit_json(self.b / file, *keys, value=value)
                self.fails(self.judge(), re.escape(".".join(keys)), 1)

    def test_the_first_outputs_values_are_held_to_the_form_too(self) -> None:
        self.write_pair()
        edit_json(self.a / INFO, "git_commit", value="unknown")
        self.fails(self.judge(), "git_commit", 1)

    def test_provenance_one_output_lacks_fails(self) -> None:
        self.write_pair()
        self.edit("model.hdf5", lambda h: h["RunProperties"].attrs.__delitem__("RunEndTime"))
        data = json.loads((self.b / SCHEMA).read_text())
        del data["source_md5"]
        write_json(self.b / SCHEMA, data)
        self.fails(self.judge(), r"(RunEndTime|source_md5): .* against \(absent\)", 2)

    def test_other_attributes_that_differ_fail(self) -> None:
        def set_number(handle: h5py.File) -> None:
            handle["RunProperties"].attrs.create("SubSteps", np.array([20], dtype="i4"))

        def set_multiplier(handle: h5py.File) -> None:
            value = np.array([10**8], dtype="i8")
            handle["RunProperties"].attrs.create("UniqueGalaxyIDMultiplier", value)

        def set_text(where: str, name: str, size: int) -> Callable[[h5py.File], None]:
            return lambda handle: text_attribute(handle[where], name, "other", size)

        for file, name, change in (
            ("model.hdf5", "ModelName", set_text("RunProperties", "ModelName", 1024)),
            ("model.hdf5", "SubSteps", set_number),
            ("model.hdf5", "SimulationDir", set_text("RunProperties", "SimulationDir", 1024)),
            ("model_000.hdf5", "UniqueGalaxyIDMultiplier", set_multiplier),
            (
                "model_000.hdf5",
                "hdf5_format_version",
                set_text("RunProperties/Version", "hdf5_format_version", 128),
            ),
        ):
            with self.subTest(name):
                self.write_pair()
                self.edit(file, change)
                for control in (False, True):
                    self.fails(self.judge(control=control), f"attribute {name}", 1)

    def test_run_end_time_passes_in_the_master_alone(self) -> None:
        self.write_pair()
        for out, build in ((self.a, BUILD_A), (self.b, BUILD_B)):
            self.edit(
                "model_000.hdf5",
                lambda h, t=build["run_end"]: text_attribute(
                    h["RunProperties"], "RunEndTime", t, 1024
                ),
                out,
            )
        self.fails(self.judge(), "model_000.hdf5: /RunProperties attribute RunEndTime", 1)

    def test_version_attributes_pass_in_their_group_alone(self) -> None:
        self.write_pair()
        for out, build in ((self.a, BUILD_A), (self.b, BUILD_B)):
            self.edit(
                "model_000.hdf5",
                lambda h, t=build["git_date"]: text_attribute(h["Snap063"], "git_date", t, 128),
                out,
            )
        self.fails(self.judge(), "/Snap063 attribute git_date", 1)

    def test_other_metadata_fields_that_differ_fail(self) -> None:
        for file, key, value in ((INFO, "compiler", "clang"), (SCHEMA, "schema_version", 1.0)):
            with self.subTest(key):
                self.write_pair()
                edit_json(self.b / file, key, value=value)
                self.fails(self.judge(control=True), key, 1)

    def test_other_files_are_compared_as_bytes(self) -> None:
        self.write_pair()
        (self.b / "metadata" / "demo-box.a_list").write_text("0.1\n1.00\n")
        result = self.judge()
        self.fails(result, r"demo-box\.a_list: bytes differs", 1)
        (found,) = [item for item in result.differences if not item["accepted"]]
        self.assertEqual(found["first_byte"], 7)

    def test_one_value_changed_in_its_last_bit_fails(self) -> None:
        self.write_pair()

        def nudge(handle: h5py.File) -> None:
            table = handle["Snap037/Galaxies"]
            rows = table[:]
            rows["StellarMass"][8] = np.nextafter(rows["StellarMass"][8], np.float32(9))
            table[...] = rows

        self.edit("model_001.hdf5", nudge)
        for options in ({}, {"control": True}, {"block_rows": 1}, {"block_rows": 5}):
            with self.subTest(options):
                result = self.judge(**options)
                self.fails(result, "model_001.hdf5: /Snap037/Galaxies field StellarMass", 1)
                (found,) = [item for item in result.differences if not item["accepted"]]
                self.assertEqual((found["a"], found["b"]), ("1.5", "1.5000001"))
                self.assertEqual((found["first_row"], found["rows"]), (8, 1))

    def set_galaxies(self, out: Path, field: str, rows: Any, value: Any) -> None:
        def change(handle: h5py.File) -> None:
            table = handle["Snap063/Galaxies"]
            data = table[:]
            data[field][rows] = value
            table[...] = data

        self.edit("model_000.hdf5", change, out)

    def test_nan_equals_itself_and_zeros_have_signs(self) -> None:
        self.write_pair()
        for out in (self.a, self.b):
            self.set_galaxies(out, "Mvir", 3, np.nan)
        self.passes(self.judge())
        other_nan = np.frombuffer(np.uint64(0x7FF8000000000001).tobytes(), dtype="<f8")[0]
        self.set_galaxies(self.b, "Mvir", 3, other_nan)
        self.fails(self.judge(), r"field Mvir: .*nan \(bytes .* against nan \(bytes", 1)
        self.set_galaxies(self.a, "Mvir", 3, 0.0)
        self.set_galaxies(self.b, "Mvir", 3, -0.0)
        self.fails(self.judge(), r"field Mvir: data differs: 0\.0 against -0\.0", 1)

    def test_element_of_an_array_field_is_named(self) -> None:
        self.write_pair()
        self.set_galaxies(self.b, "SFHMassDisk", (slice(4, 7), 2), 9.0)
        self.fails(self.judge(block_rows=5), r"SFHMassDisk\[2\].* 1\.5 against 9\.0.*, rows 3", 1)

    def test_padding_is_part_of_the_stored_bytes(self) -> None:
        self.write_pair()

        def change(handle: h5py.File) -> None:
            table = handle["Snap063/Galaxies"]
            raw = bytearray(table[:].tobytes())
            raw[5] = 1  # between SnapNum and UniqueGalaxyID
            table[...] = np.frombuffer(bytes(raw), dtype=GALAXY)

        self.edit("model_000.hdf5", change)
        self.fails(self.judge(), r"/Snap063/Galaxies field \(padding\)", 1)

    def test_datasets_without_fields_are_compared(self) -> None:
        self.write_pair()

        def change(handle: h5py.File) -> None:
            handle["RunProperties/Redshifts"][40] += 1e-13
            handle["Snap063/TreeHalosPerSnap"][1] = 1

        self.edit("model_000.hdf5", change)
        self.fails(self.judge(), "/RunProperties/Redshifts: |/Snap063/TreeHalosPerSnap: ", 2)

    def test_chunks_and_compression_are_not_compared(self) -> None:
        self.write_pair(chunks=12, compression=None)
        self.passes(self.judge())

    def test_type_shape_and_kind_are_compared(self) -> None:
        def retype(handle: h5py.File) -> None:
            data = handle["Snap063/TreeHalosPerSnap"][:]
            del handle["Snap063/TreeHalosPerSnap"]
            handle["Snap063/TreeHalosPerSnap"] = data.astype("i8")

        def reshape(handle: h5py.File) -> None:
            handle["Snap063/Galaxies"].resize((11,))

        def regroup(handle: h5py.File) -> None:
            del handle["RunProperties/Redshifts"]
            handle.create_group("RunProperties/Redshifts")

        def retype_attribute(handle: h5py.File) -> None:
            text_attribute(handle["RunProperties/Version"], "version", BUILD_B["version"], 64)

        def repad_attribute(handle: h5py.File) -> None:
            kind = h5py.h5t.TypeID.copy(h5py.h5t.C_S1)
            kind.set_size(128)
            kind.set_strpad(h5py.h5t.STR_SPACEPAD)
            version = handle["RunProperties/Version"]
            del version.attrs["git_date"]
            space = h5py.h5s.create_simple((1,))
            stored = h5py.h5a.create(version.id, b"git_date", kind, space)
            stored.write(np.array([b"2027-01-03"], dtype="S128"), mtype=kind)

        for change, pattern in (
            (retype, "TreeHalosPerSnap: dtype differs: int32 against int64"),
            (reshape, r"Snap063/Galaxies: shape differs: \(12,\) against \(11,\)"),
            (regroup, "Redshifts: kind of object differs: Dataset against Group"),
            (retype_attribute, "Version attribute version: attribute dtype differs"),
            (repad_attribute, "Version attribute git_date: attribute dtype differs"),
        ):
            with self.subTest(pattern):
                self.write_pair()
                self.edit("model_000.hdf5", change)
                self.fails(self.judge(), pattern, 1)

    def test_objects_and_links_are_compared(self) -> None:
        def add(handle: h5py.File) -> None:
            handle.create_group("Snap036")

        def relink(handle: h5py.File) -> None:
            del handle["Snap063/File001/Galaxies"]
            link = h5py.ExternalLink("model_000.hdf5", "Snap063/Galaxies")
            handle["Snap063/File001/Galaxies"] = link

        def drop(handle: h5py.File) -> None:
            del handle["Snap063/File001/Galaxies"]

        for change, pattern in (
            (add, r"/Snap036: link differs: \(absent\) against hard link"),
            (relink, "Galaxies: link differs: .*model_001.* against .*model_000"),
            (drop, r"Galaxies: link differs: external link .* against \(absent\)"),
        ):
            with self.subTest(pattern):
                self.write_pair()
                self.edit("model.hdf5", change)
                self.fails(self.judge(control=True), pattern, 1)

    def test_external_link_is_compared_as_a_file_and_a_path(self) -> None:
        for pair in (
            (("x:y", "z"), ("x", "y:z")),
            (("x", "y"), ("x", "z")),
            (("x", "y"), ("z", "y")),
        ):
            with self.subTest(pair):
                self.write_pair()
                for out, target in zip((self.a, self.b), pair, strict=True):
                    link = h5py.ExternalLink(*target)
                    self.edit("model.hdf5", lambda h, t=link: h.__setitem__("Snap063/odd", t), out)
                self.fails(self.judge(), "/Snap063/odd: link differs", 1)

    def test_two_names_of_one_object_are_not_two_objects(self) -> None:
        def alias(handle: h5py.File) -> None:
            handle["Snap063/Again"] = handle["Snap063/TreeHalosPerSnap"]

        def duplicate(handle: h5py.File) -> None:
            handle["Snap063/Again"] = handle["Snap063/TreeHalosPerSnap"][:]

        for changes, differs in (
            ((alias, duplicate), True),
            ((duplicate, alias), True),
            ((alias, alias), False),
            ((duplicate, duplicate), False),
        ):
            with self.subTest([change.__name__ for change in changes]):
                self.write_pair()
                for out, change in zip((self.a, self.b), changes, strict=True):
                    self.edit("model_000.hdf5", change, out)
                if differs:
                    self.fails(self.judge(), "/Snap063/TreeHalosPerSnap: link differs", 1)
                else:
                    self.passes(self.judge())

    def test_group_that_holds_itself_is_compared_once(self) -> None:
        self.write_pair()
        for out in (self.a, self.b):
            self.edit("model_000.hdf5", lambda h: h.__setitem__("Snap063/up", h["/"]), out)
        self.passes(self.judge())

    def test_table_order_differs(self) -> None:
        self.write_pair(modules=[MODULES[0], MODULES[2], MODULES[1], *MODULES[3:]])
        self.fails(self.judge(), "/RunProperties/EnabledModules field module_name", 3)

    def test_outputs_of_galaxies_in_no_row_are_compared(self) -> None:
        for control in (False, True):
            with self.subTest(control=control):
                self.write(self.a, count=0)
                self.write(self.b, BUILD_B, count=0)
                result = self.judge(control=control)
                self.passes(result)
                self.assertGreater(len(result.differences), 0)  # the two builds' provenance differs
                shutil.rmtree(self.a)
                shutil.rmtree(self.b)

    def test_galaxy_datasets_without_a_dataspace_are_not_tables(self) -> None:
        def null_tables(handle: h5py.File) -> None:
            for snapshot in ("Snap063", "Snap037"):
                del handle[f"{snapshot}/Galaxies"]
                handle[f"{snapshot}/Galaxies"] = h5py.Empty("f4")

        for control in (False, True):
            with self.subTest(control=control):
                self.write_pair()
                for out in (self.a, self.b):
                    for name in HDF5_FILES[1:]:
                        self.edit(name, null_tables, out)
                self.errors(self.judge(control=control), "no Galaxies dataset in common")

    def test_outputs_with_no_galaxy_table_in_common_are_an_error(self) -> None:
        def without_tables(handle: h5py.File) -> None:
            for snapshot in ("Snap063", "Snap037"):
                del handle[f"{snapshot}/Galaxies"]

        for case, sides, lost, change in (
            ("no HDF5 output", (self.a, self.b), HDF5_FILES, None),
            ("the master alone", (self.a, self.b), HDF5_FILES[1:], None),
            ("HDF5 outputs of one only", (self.b,), HDF5_FILES, None),
            ("per-file outputs without a table", (self.a, self.b), (), without_tables),
        ):
            for control in (False, True):
                with self.subTest(case=case, control=control):
                    self.write_pair()
                    for out in sides:
                        for name in lost:
                            (out / name).unlink()
                        if change is not None:
                            for name in HDF5_FILES[1:]:
                                self.edit(name, change, out)
                    self.errors(self.judge(control=control), "no Galaxies dataset in common")

    def test_lost_output_file_fails(self) -> None:
        for lost in ("model.hdf5", "model_001.hdf5", INFO, "metadata/demo-box.a_list"):
            for out in (self.a, self.b):
                with self.subTest(lost=lost, side=out.name):
                    self.write_pair()
                    (out / lost).unlink()
                    self.fails(self.judge(), f"{re.escape(lost)}: file differs: .*absent", 1)

    def test_run_file_copy_must_be_one_file(self) -> None:
        self.write_pair()
        copied = self.b / "metadata" / f"{FULL}.yaml"
        shutil.copy(copied, copied.with_name("second.yaml"))
        self.errors(self.judge(), "holds 2 run-file copies")
        copied.with_name("second.yaml").unlink()
        copied.unlink()
        self.errors(self.judge(), "holds 0 run-file copies")

    def test_absent_directory_is_an_error(self) -> None:
        self.write(self.a)
        self.errors(self.judge(), f"{re.escape(str(self.b))} is absent")

    def test_unreadable_file_is_an_error(self) -> None:
        for name in ("model_000.hdf5", INFO, SCHEMA, f"metadata/{FULL}.yaml"):
            with self.subTest(name):
                self.write_pair()
                (self.b / name).write_text("{ not this")
                self.errors(self.judge(), re.escape(name))
        self.write_pair()
        self.lock(self.b / "example_plot.py")
        self.errors(self.judge(), "example_plot.py")

    def test_unreadable_file_of_one_output_alone_is_an_error(self) -> None:
        for out in (self.a, self.b):
            for name, damage in (
                ("extra.txt", self.lock),
                ("model_002.hdf5", lambda path: path.write_text("not HDF5")),
            ):
                with self.subTest(side=out.name, name=name):
                    self.write_pair()
                    (out / name).write_text("x")
                    damage(out / name)
                    result = self.judge()
                    self.errors(result, re.escape(name))
                    text = "\n".join(result.reasons)
                    self.assertRegex(text, f"{re.escape(name)}: file differs")
        for name in (INFO, SCHEMA):
            with self.subTest(name):
                self.write_pair()
                (self.a / name).unlink()
                (self.b / name).write_text("{ not this")
                self.errors(self.judge(), re.escape(name))

    def test_data_without_bytes_of_its_own_is_an_error(self) -> None:
        self.write_pair()
        for out in (self.a, self.b):
            self.edit("model_000.hdf5", lambda h: h["Snap063"].attrs.create("note", "text"), out)
        self.errors(self.judge(), "attribute note holds variable-length data")

    def test_no_read_exceeds_the_block(self) -> None:
        self.write_pair()
        with mock.patch.object(checks, "_read_rows", wraps=checks._read_rows) as reader:
            self.judge(block_rows=5)
        spans = [call.args[2] - call.args[1] for call in reader.call_args_list]
        # Every row of every dataset of both outputs is read once: the two tables and the
        # redshifts in three files, then the galaxies and the trees in two files and snapshots.
        rows = 3 * (len(MODULES) + len(PARAMETERS) + 64) + 2 * 2 * (12 + 2)
        self.assertEqual((max(spans), sum(spans)), (5, 2 * rows))

    def test_memory_follows_the_block_and_not_the_file(self) -> None:
        rows, width = 400_000, 8
        self.write_pair()
        for out in (self.a, self.b):
            self.edit(
                "model_000.hdf5",
                lambda h: h.create_dataset("Snap063/Long", data=np.arange(rows, dtype="i8")),
                out,
            )
        tracemalloc.start()
        self.addCleanup(tracemalloc.stop)
        self.passes(self.judge(block_rows=1000))
        small = tracemalloc.get_traced_memory()[1]
        tracemalloc.reset_peak()
        self.passes(self.judge(block_rows=rows))
        whole = tracemalloc.get_traced_memory()[1]
        self.assertGreater(whole, 2 * rows * width)  # the measure does see what is read
        self.assertLess(small, rows * width)


class ControlTests(SameContentCase):
    """A last rung against its shipped control, whose run file has three differences by design."""

    def write_control(self, text: str | None = None, **changes: Any) -> None:
        """Write a last rung's output and its control's, with another name, place and no range."""
        for out in (self.a, self.b):
            shutil.rmtree(out, ignore_errors=True)
        self.write(self.a)
        self.write(self.b, BUILD_B, name=NO_RANGE, copy_text=text, **changes)

    def test_control_passes_and_lists_the_three(self) -> None:
        self.write_control()
        result = self.judge(control=True)
        self.passes(result)
        listed = self.listed(result, accepted=True)
        by_design = {
            (COPY, ""),
            (COPY, "input"),
            (COPY, "output.output_directory"),
            (INFO, "parameters.file_path"),
        }
        self.assertLessEqual(by_design, listed)
        self.assertEqual(len(listed), 23 + len(by_design))
        self.a, self.b = self.b, self.a  # the range may be in either copy
        self.passes(self.judge(control=True))

    def test_each_of_the_three_fails_without_control(self) -> None:
        text = RUN_FILES[FULL]
        place = "output_directory: experiments"

        def rename() -> None:
            source = self.b / "metadata" / f"{FULL}.yaml"
            source.rename(source.with_name("other.yaml"))
            edit_json(self.b / INFO, "parameters", "file_path", value="runfiles/other.yaml")

        for what, changed, after, pattern, count in (
            ("name", text, rename, "copy's name differs|file_path", 2),
            ("output", text.replace(place, "output_directory: else"), None, "output_directory", 1),
            ("input", text.replace(INPUT, ""), None, r"input: .* against \(absent\)", 1),
        ):
            with self.subTest(what):
                self.write_pair(copy_text=changed)
                if after:
                    after()
                self.fails(self.judge(), pattern, count)
                self.passes(self.judge(control=True))

    def test_input_range_must_be_the_one_both_masters_record(self) -> None:
        for changed, pattern in (
            ("input:\n  first_file: 0\n  last_file: 2\n", "input"),
            ("input:\n  first_file: 0\n", "input"),
            (INPUT + "  max_tree_depth: 9\n", "input"),
        ):
            with self.subTest(changed):
                self.write_control()
                copied = self.a / "metadata" / f"{FULL}.yaml"
                replace_text(copied, INPUT, changed)
                self.fails(self.judge(control=True), pattern, 1)
        self.write_control()

        def widen(handle: h5py.File) -> None:
            handle["RunProperties"].attrs.create("LastFile", np.array([2], dtype="i4"))

        for out in (self.a, self.b):
            with self.subTest(out.name):
                self.write_control()
                self.edit("model.hdf5", widen, out)
                self.fails(self.judge(control=True), r"\): input: |attribute LastFile", 2)
        self.edit("model.hdf5", widen, self.a)  # both masters agree, and not with the block
        self.fails(self.judge(control=True), r"\): input: ", 1)

    def test_ranges_in_both_copies_must_agree(self) -> None:
        self.write_control(RUN_FILES[NO_RANGE] + "input:\n  first_file: 0\n  last_file: 0\n")
        self.fails(self.judge(control=True), r"input\.last_file|key order")

    def test_other_run_file_differences_fail_with_control(self) -> None:
        text = RUN_FILES[NO_RANGE]
        swapped = "      - stars: process_by_galaxy\n      - cooling: process_by_galaxy\n"
        order = "      - cooling: process_by_galaxy\n      - stars: process_by_galaxy\n"
        for old, new, pattern in (
            ("Efficiency: 0.05", "Efficiency: 0.06", r"modules\.parameters\.Efficiency"),
            ("SubSteps: 10", "SubSteps: 20", "SubSteps"),
            ("output_filename: model", "output_filename: other", r"output\.output_filename"),
            (order, swapped, r"modules\.phases\.galaxy_physics"),
        ):
            with self.subTest(new):
                self.assertEqual(text.count(old), 1)
                self.write_control(text.replace(old, new))
                self.fails(self.judge(control=True), pattern)

    def test_file_path_basename_must_match_the_run_file_copy(self) -> None:
        self.write_control()
        edit_json(self.b / INFO, "parameters", "file_path", value="runfiles/another.yaml")
        self.fails(self.judge(control=True), r"parameters\.file_path", 1)

    def test_lost_master_fails_with_control(self) -> None:
        self.write_control()
        (self.b / "model.hdf5").unlink()
        self.fails(self.judge(control=True), "model.hdf5: file differs|input")

    def test_control_of_outputs_without_galaxy_tables_is_an_error(self) -> None:
        self.write_control()
        for out in (self.a, self.b):
            for name in HDF5_FILES:
                (out / name).unlink()
        self.errors(self.judge(control=True), "no Galaxies dataset in common")

    def test_nothing_under_a_snapshot_may_differ(self) -> None:
        self.write_control(mass=1.25)
        self.fails(self.judge(control=True), "/Snap0(63|37)/Galaxies field", 2 * 2 * 2)


# ---------------------------------------------------------------------------------------------
# same_bytes
# ---------------------------------------------------------------------------------------------


class SameBytesTests(Case):
    def setUp(self) -> None:
        super().setUp()
        self.a, self.b = self.base / "a", self.base / "b"
        for tree in (self.a, self.b):
            (tree / "deep" / "er").mkdir(parents=True)
            (tree / "one.csv").write_text("1,2\n")
            (tree / "deep" / "er" / "two.csv").write_text("3,4\n" * 1000)

    def judge(self, *leave_out: str) -> checks.Verdict:
        return checks.same_bytes(self.a, self.b, leave_out)

    def test_same_trees_pass(self) -> None:
        (self.a / "nothing here").mkdir()  # an empty directory is ignored
        result = self.judge()
        self.passes(result)
        self.assertEqual(result.differences, [])

    def test_one_byte_changed_fails(self) -> None:
        path = self.b / "deep" / "er" / "two.csv"
        data = bytearray(path.read_bytes())
        data[2001] ^= 1
        path.write_bytes(data)
        result = self.judge()
        self.fails(result, r"deep/er/two\.csv: bytes differs: byte 2c .* against byte 2d", 1)
        self.assertEqual(result.differences[0]["first_byte"], 2001)

    def test_file_cut_short_fails(self) -> None:
        (self.b / "one.csv").write_text("1,2")
        self.fails(self.judge(), "one.csv: .* against the end of the file", 1)

    def test_one_file_missing_fails(self) -> None:
        for tree in (self.a, self.b):
            with self.subTest(tree.name):
                path = tree / "deep" / "er" / "two.csv"
                path.rename(self.base / "kept")
                self.fails(self.judge(), r"two\.csv: file differs: .*\(absent\)", 1)
                (self.base / "kept").rename(path)

    def test_two_trees_with_nothing_to_compare_are_an_error(self) -> None:
        self.errors(self.judge("one.csv", "deep/er/two.csv"), "neither .* holds a file to compare")
        for name in ("c", "d"):
            (self.base / name / "empty directory").mkdir(parents=True)
        result = checks.same_bytes(self.base / "c", self.base / "d")
        self.errors(result, "neither .* holds a file to compare")

    def test_one_tree_alone_empty_fails(self) -> None:
        (self.base / "c").mkdir()
        for trees in ((self.a, self.base / "c"), (self.base / "c", self.a)):
            with self.subTest(trees):
                self.fails(checks.same_bytes(*trees), r"csv: file differs: .*\(absent\)", 2)

    def test_left_out_paths_are_not_compared_and_are_reported(self) -> None:
        (self.b / "one.csv").write_text("other\n")
        (self.b / "log.txt").write_text("only here\n")
        result = self.judge("one.csv", "./log.txt")
        self.passes(result)
        self.assertEqual(result.subject["leave_out"], ["one.csv", "log.txt"])
        self.fails(self.judge("one.csv"), "log.txt", 1)
        self.fails(self.judge("two.csv", "one.csv"), "log.txt", 1)  # a path, not a name

    def test_path_outside_the_trees_is_refused(self) -> None:
        for path in ("/one.csv", "../a/one.csv", ""):
            with self.subTest(path), self.assertRaises(checks.Refused):
                self.judge(path)

    def test_symbolic_link_is_an_error(self) -> None:
        for tree, place, target in (
            (self.a, "link.csv", "one.csv"),
            (self.b, "deep/link", "er"),
            (self.b, "deep/er/broken", "none"),
        ):
            with self.subTest(place):
                (tree / place).symlink_to(target)
                self.errors(self.judge(), f"{place} is a symbolic link")
                self.errors(self.judge(place), f"{place} is a symbolic link")
                (tree / place).unlink()

    def test_absent_tree_is_an_error(self) -> None:
        self.errors(checks.same_bytes(self.a, self.base / "none"), "none is absent")
        self.errors(checks.same_bytes(self.base / "none", self.b), "none is absent")

    def test_unreadable_file_or_directory_is_an_error(self) -> None:
        self.lock(self.b / "one.csv")
        self.errors(self.judge(), "one.csv")
        (self.b / "one.csv").chmod(0o644)
        self.lock(self.a / "deep")
        self.errors(self.judge(), "deep cannot be read")

    def test_unreadable_file_of_one_tree_alone_is_an_error(self) -> None:
        for tree in (self.a, self.b):
            with self.subTest(tree.name):
                extra = tree / "extra.csv"
                extra.write_text("x")
                self.lock(extra)
                result = self.judge()
                self.errors(result, "extra.csv: cannot be read")
                self.assertRegex("\n".join(result.reasons), "extra.csv: file differs")
                self.passes(self.judge("extra.csv"))  # what is left out is not read
                extra.unlink()

    def test_tree_that_is_a_symbolic_link_is_an_error(self) -> None:
        link = self.base / "link"
        link.symlink_to(self.b)
        self.errors(checks.same_bytes(self.a, link), "link is a symbolic link")
        self.errors(checks.same_bytes(link, self.a), "link is a symbolic link")
        above = self.base / "above"
        above.symlink_to(self.base)
        self.passes(checks.same_bytes(above / "a", above / "b"))

    def test_thing_that_is_not_a_file_is_an_error(self) -> None:
        os.mkfifo(self.a / "pipe")
        self.errors(self.judge(), "pipe is not a regular file")


# ---------------------------------------------------------------------------------------------
# same_record
# ---------------------------------------------------------------------------------------------

# The records of two runs of one run file, as the driver writes them: every field that may differ
# does, and no other.
RECORD_A = {
    "name": "sage16-02-full",
    "box": "demo-box",
    "package": "sage16",
    "kind": "run",
    "probe": None,
    "state": "complete",
    "reason": None,
    "run_file": "runfiles/demo-box/sage16-02-full.yaml",
    "run_file_sha256": "fd6b3507722b4e0d5fd1e06dc4478d26b96116afc43145b19b56739fa93a3131",
    "executable": "/one/work/builds/sage16-demo-box/mimic",
    "executable_sha256": "421aeedcfed00e0867c4f7acf2e3621e0463b15913cf4f76cc984f0ed07f8dfd",
    "source_commit": "ef1cd8e9f175c6ece4529e215f1188b9737b67bb",
    "command": [
        "/one/work/builds/sage16-demo-box/mimic",
        "--compress",
        "runfiles/demo-box/sage16-02-full.yaml",
    ],
    "snapshots_target": "/data/demo-box",
    "started": "2026-12-15T06:30:30Z",
    "finished": "2026-12-15T06:30:31Z",
    "wall_seconds": 1.779,
    "hash_seconds": 0.25,
    "exit_status": 0,
    "peak_memory_gb": 0.078,
    "concurrent_at_start": 2,
    "concurrent_max": 3,
    "output_file_count": 15,
    "output_bytes": 25397001,
    "warnings": [],
}
CHANGES_B = {
    "executable": "/two/builds/sage16-demo-box/mimic",
    "executable_sha256": "0123456789abcdef" * 4,
    "source_commit": "0123456789abcdef0123456789abcdef01234567",
    "command": ["/two/builds/sage16-demo-box/mimic", *RECORD_A["command"][1:]],
    "started": "2027-01-05T23:59:58Z",
    "finished": "2027-01-06T00:00:00Z",
    "wall_seconds": 2,
    "hash_seconds": None,
    "peak_memory_gb": 0.08,
    "concurrent_at_start": 1,
    "concurrent_max": 1,
    "output_bytes": 25397002,
}


class SameRecordTests(Case):
    def setUp(self) -> None:
        super().setUp()
        self.a, self.b = self.base / "a", self.base / "b"
        for run in (self.a, self.b):
            run.mkdir()
        self.write()

    def write(self, *lost: str, **changes: Any) -> None:
        """Write both records, the second with fields changed or lost."""
        second = {**RECORD_A, **CHANGES_B, **changes}
        write_json(self.a / "run.json", RECORD_A)
        write_json(self.b / "run.json", {k: v for k, v in second.items() if k not in lost})

    def judge(self) -> checks.Verdict:
        return checks.same_record(self.a, self.b)

    def judge_both(self, pattern: str, count: int) -> None:
        """Assert that the second record fails against the first, and so the other way round."""
        self.fails(self.judge(), pattern, count)
        self.fails(checks.same_record(self.b, self.a), pattern, count)

    def refused(self, result: checks.Verdict) -> list[tuple[str, str, str, str]]:
        """List the differences that did not pass."""
        return [
            (item["object"], item["what"], item["a"], item["b"])
            for item in result.differences
            if not item["accepted"]
        ]

    def test_every_field_that_may_differ_does(self) -> None:
        result = self.judge()
        self.passes(result)
        self.assertEqual({item["object"] for item in result.differences}, set(CHANGES_B))
        self.assertEqual(len(result.differences), len(CHANGES_B))
        for item in result.differences:
            self.assertEqual(list(item), ["object", "what", "a", "b", "accepted"])
            self.assertEqual((item["what"], item["accepted"]), ("value", True))
        shown = {item["object"]: (item["a"], item["b"]) for item in result.differences}
        self.assertEqual(shown["wall_seconds"], ("1.779", "2"))
        self.assertEqual(shown["source_commit"][1], CHANGES_B["source_commit"])

    def test_same_record_in_another_order_has_no_difference(self) -> None:
        write_json(self.b / "run.json", dict(reversed(RECORD_A.items())))
        result = self.judge()
        self.passes(result)
        self.assertEqual(result.differences, [])

    def test_order_inside_an_object_does_not_count(self) -> None:
        for run, probe in ((self.a, {"tag": "x", "first": 0}), (self.b, {"first": 0, "tag": "x"})):
            write_json(run / "run.json", {**RECORD_A, "probe": probe})
        self.passes(self.judge())

    def test_other_field_that_differs_fails(self) -> None:
        for name, value, text in (
            ("run_file_sha256", "0" * 64, "0" * 64),
            ("warnings", ["a tree was odd"], "['a tree was odd']"),
            ("snapshots_target", "/data/other", "/data/other"),
            ("output_file_count", 14, "14"),
            ("output_file_count", 15.0, "15.0"),
            ("exit_status", False, "False"),
            ("a field of no driver", 1, "1"),
        ):
            with self.subTest(name, value=value):
                self.write(**{name: value})
                self.judge_both(f"^{name}: (value|field) differs: ", 1)
                ((field, what, _, shown),) = self.refused(self.judge())
                self.assertEqual((field, shown), (name, text))
                self.assertEqual(what, "value" if name in RECORD_A else "field")

    def test_every_field_that_must_be_equal_fails_when_it_is_not(self) -> None:
        for name, value in (
            ("name", "sage16-03-other"),
            ("box", "other-box"),
            ("package", "sage26"),
            ("kind", "probe"),
            ("probe", {"tag": "x", "first_file": 0, "last_file": 0}),
            ("reason", "interrupted"),
            ("run_file", "runfiles/demo-box/sage16-03-other.yaml"),
            ("run_file_sha256", "0" * 64),
            ("snapshots_target", "/data/other"),
            ("exit_status", 1),
            ("output_file_count", 14),
            ("warnings", ["a tree was odd"]),
        ):
            changes = {name: value}
            if name in ("box", "package"):
                # The executable is the pair's, so it moves with the pair, and the pair is then
                # the only fault.
                pair = {"package": "sage16", "box": "demo-box", name: value}
                executable = f"/two/builds/{pair['package']}-{pair['box']}/mimic"
                changes |= {"executable": executable}
                changes |= {"command": [executable, *RECORD_A["command"][1:]]}
            with self.subTest(name):
                self.write(**changes)
                self.judge_both(f"^{name}: value differs: ", 1)

    def test_every_field_the_driver_writes_is_classified(self) -> None:
        """The record's fields are those the driver's ``execute`` writes, read from its source."""
        tree = ast.parse((LAB / "drive.py").read_text())
        (execute,) = [
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef) and node.name == "execute"
        ]
        starts = [
            node.value
            for node in ast.walk(execute)
            if isinstance(node, ast.Assign)
            and [target.id for target in node.targets if isinstance(target, ast.Name)] == ["record"]
            and isinstance(node.value, ast.Dict)
        ]
        self.assertEqual(len(starts), 1, "one dict literal starts the run's record")
        written = {key.value for key in starts[0].keys if isinstance(key, ast.Constant)}
        self.assertEqual(len(written), len(starts[0].keys), "every key is a literal text")
        for node in ast.walk(execute):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "update"
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "record"
            ):
                written |= {keyword.arg for keyword in node.keywords}
        self.assertEqual(written, set(checks.RECORD_FIELDS))  # every one is required of a record
        self.assertEqual(written, set(RECORD_A))  # and the records above have each of them
        self.assertLessEqual(checks.RECORD_MAY_DIFFER, written)

    def test_values_that_read_alike_are_told_apart(self) -> None:
        self.write(exit_status="0")
        self.fails(self.judge(), "^exit_status: value differs: 0 against '0'$", 1)

    def test_state_must_be_complete_in_both(self) -> None:
        self.write(state="failed")
        self.judge_both("state is 'failed', not 'complete'|^state: value differs", 2)
        write_json(self.a / "run.json", {**RECORD_A, "state": "failed"})
        self.judge_both("state is 'failed', not 'complete'", 2)  # equal, and wrong in each

    def test_command_must_be_the_same_after_its_executable(self) -> None:
        own, *rest = CHANGES_B["command"]
        for command in (
            [own, rest[0], "runfiles/demo-box/sage16-01-other.yaml"],
            [own, rest[1]],
            [own, *rest, "--quiet"],
            [own, *reversed(rest)],
        ):
            with self.subTest(command):
                self.write(command=command)
                self.judge_both("^command: value differs", 1)
        self.write(command=RECORD_A["command"])  # the first record's executable, not its own
        self.fails(self.judge(), "b/run.json: command is .* the record's own executable", 1)
        self.assertNotIn("command", {item["object"] for item in self.judge().differences})

    def test_command_that_is_no_list_of_texts_fails(self) -> None:
        for command in ([], None, "mimic", {}, [CHANGES_B["executable"], 1], [None]):
            with self.subTest(command=command):
                self.write(command=command)
                self.judge_both("command is .* not a list of texts|^command: value differs", 2)

    def test_executable_must_be_of_the_records_own_pair(self) -> None:
        for executable in (
            "/two/builds/sage26-demo-box/mimic",
            "/two/builds/sage16-other-box/mimic",
            "/two/builds/sage16-demo-box/other",
            "/two/elsewhere/sage16-demo-box/mimic",
            "/two/builds/sage16-demo-box/mimic/mimic",
            "mimic",
            "",
        ):
            with self.subTest(executable):
                self.write(executable=executable, command=[executable, *RECORD_A["command"][1:]])
                self.judge_both("executable is .* own pair|^executable: value differs", 2)

    def test_malformed_value_fails(self) -> None:
        for name, value in (
            ("source_commit", "ef1cd8e"),
            ("source_commit", "g" * 40),
            ("source_commit", None),
            ("executable_sha256", "0" * 63),
            ("executable_sha256", 5),
            ("started", "2026-12-15 06:30:30"),
            ("started", "2026-02-30T06:30:30Z"),
            ("finished", "2026-12-15T06:30:31"),
            ("finished", None),
            ("wall_seconds", True),
            ("hash_seconds", "0.25"),
            ("peak_memory_gb", float("nan")),
            ("concurrent_at_start", False),
            ("concurrent_max", [3]),
            ("output_bytes", {"size": 1}),
        ):
            with self.subTest(name, value=value):
                self.write(**{name: value})
                self.judge_both(f"run.json: {name} is .*, not |^{name}: value differs", 2)
                self.assertEqual([item[0] for item in self.refused(self.judge())], [name])

    def test_malformed_value_fails_when_both_records_have_it(self) -> None:
        for name, value in (
            ("source_commit", "unknown"),
            ("started", "yesterday"),
            ("wall_seconds", True),
            ("executable_sha256", None),
            ("command", []),
        ):
            with self.subTest(name):
                for run in (self.a, self.b):
                    write_json(run / "run.json", {**RECORD_A, name: value})
                result = self.judge()
                self.fails(result, f"run.json: {name} is .*, not ", 2)
                self.assertEqual(result.differences, [])

    def test_field_one_record_lacks_fails(self) -> None:
        for name in ("warnings", "hash_seconds", "started", "reason"):
            with self.subTest(name):
                self.write(name)
                self.judge_both(rf"^{name}: field differs: .*\(absent\)", 1)
                ((field, what, _, shown),) = self.refused(self.judge())
                self.assertEqual((field, what, shown), (name, "field", "(absent)"))

    def test_field_both_records_lack_fails(self) -> None:
        for name in RECORD_A:
            with self.subTest(name):
                kept = {key: value for key, value in RECORD_A.items() if key != name}
                for run in (self.a, self.b):
                    write_json(run / "run.json", kept)
                result = self.judge()
                self.assertEqual(result.verdict, "fail")
                self.assertEqual(result.reasons[0], f"{name}: neither record has the field")
                self.assertEqual(result.differences, [])
                # Without its pair or its executable, what rests on one is wrong in each record.
                rests_on_it = name in ("package", "box", "executable")
                self.assertEqual(len(result.reasons), 3 if rests_on_it else 1, result.reasons)

    def test_null_pair_makes_no_executable_its_own(self) -> None:
        path = "/one/builds/None-demo-box/mimic"
        record = {**RECORD_A, "package": None, "executable": path}
        for run in (self.a, self.b):
            write_json(run / "run.json", {**record, "command": [path]})
        self.fails(self.judge(), "executable is .* own pair", 2)

    def test_absent_or_unreadable_record_is_an_error(self) -> None:
        for run in (self.a, self.b):
            path = run / "run.json"
            with self.subTest(run.name):
                path.unlink()
                self.errors(self.judge(), f"{re.escape(str(path))} is absent")
                for text in ("{", "[]", '{"name": 1, "name": 1}'):
                    path.write_text(text)
                    self.errors(self.judge(), f"{re.escape(str(path))} is not ")
                self.write()
                self.lock(path)
                self.errors(self.judge(), f"{re.escape(str(path))} cannot be read")
                path.chmod(0o644)
        self.errors(checks.same_record(self.base / "none", self.b), "none/run.json is absent")


# ---------------------------------------------------------------------------------------------
# The command line
# ---------------------------------------------------------------------------------------------


class CommandLineTests(RunCase):
    def call(self, *args: str | Path) -> tuple[int, str, str]:
        """Run the command line in this process; return its status, output and messages."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                status = checks.main([str(arg) for arg in args])
            except SystemExit as stop:
                status = int(stop.code or 0)
        return status, out.getvalue(), err.getvalue()

    def report(self, status: int, *args: str | Path) -> dict[str, Any]:
        """Run the command line, check its exit status and the keys it prints."""
        got, out, _ = self.call(*args)
        self.assertEqual(got, status, out)
        data = json.loads(out)
        self.assertEqual(list(data), ["check", "subject", "verdict", "reasons", "differences"])
        self.assertTrue(all(isinstance(reason, str) for reason in data["reasons"]))
        return data

    def test_each_verdict_has_its_exit_status(self) -> None:
        run = self.make_run()
        data = self.report(0, "verify-run", run, "--root", self.root)
        self.assertEqual(
            data,
            {
                "check": "verify_run",
                "subject": {"run_dir": str(run)},
                "verdict": "pass",
                "reasons": [],
                "differences": [],
            },
        )
        edit_json(run / "run.json", "state", value="failed")
        self.assertEqual(self.report(1, "verify-run", run, "--root", self.root)["verdict"], "fail")
        (run / "run.json").unlink()
        data = self.report(2, "verify-run", run, "--root", self.root)
        self.assertEqual(data["verdict"], "error")

    def test_every_check_is_a_command(self) -> None:
        run = self.make_run(EMPTY)
        out = run / "output"
        record = self.base / "record"
        record.mkdir()
        write_json(record / "run.json", RECORD_A)
        for args, subject in (
            (("no-stellar-mass", run, "--block-rows", "3"), {"run_dir": str(run)}),
            (
                ("same-content", out, out, "--control", "--block-rows", "3"),
                {"output_a": str(out), "output_b": str(out), "control": True},
            ),
            (
                ("same-bytes", out, out, "--leave-out", "model.hdf5", "example_plot.py"),
                {
                    "tree_a": str(out),
                    "tree_b": str(out),
                    "leave_out": ["model.hdf5", "example_plot.py"],
                },
            ),
            (("same-record", record, record), {"run_dir_a": str(record), "run_dir_b": str(record)}),
            # The default root is the repository that holds the script.
            (
                ("last-rung-is-shipped", "sage26", "mini-uchuu"),
                {"package": "sage26", "box": "mini-uchuu"},
            ),
            (
                ("one-group-apart", "sage16", "millennium"),
                {"package": "sage16", "box": "millennium"},
            ),
        ):
            with self.subTest(args[0]):
                data = self.report(0, *args)
                self.assertEqual(data["check"], str(args[0]).replace("-", "_"))
                self.assertEqual(data["subject"], subject)

    def test_same_record_has_the_exit_status_of_its_verdict(self) -> None:
        runs = self.base / "a", self.base / "b"
        for run, warnings in zip(runs, ([], ["one"]), strict=True):
            run.mkdir()
            write_json(run / "run.json", {**RECORD_A, "warnings": warnings})
        data = self.report(1, "same-record", *runs)
        self.assertEqual([item["object"] for item in data["differences"]], ["warnings"])
        self.report(2, "same-record", runs[0], self.base / "none")
        for args in ((runs[0],), (*runs, runs[0]), (*runs, "--control")):
            self.assertEqual(self.call("same-record", *args)[0], 64)

    def test_block_rows_reaches_the_reader(self) -> None:
        run = self.make_run(EMPTY)
        with mock.patch.object(checks, "_read_rows", wraps=checks._read_rows) as reader:
            self.report(0, "no-stellar-mass", run, "--block-rows", "3")
        spans = [call.args[2] - call.args[1] for call in reader.call_args_list]
        self.assertEqual(max(spans), 3)

    def test_differences_are_printed(self) -> None:
        for tree in ("a", "b"):
            (self.base / tree).mkdir()
            (self.base / tree / "file").write_text(tree)
        data = self.report(1, "same-bytes", self.base / "a", self.base / "b")
        self.assertEqual([item["file"] for item in data["differences"]], ["file"])

    def test_exception_that_escapes_a_check_is_an_error(self) -> None:
        def same_content(*_: Any, **__: Any) -> None:
            raise RuntimeError("something unforeseen")

        with mock.patch.object(checks, "same_content", same_content):
            data = self.report(2, "same-content", "x", "y", "--control", "--block-rows", "3")
        self.assertEqual((data["check"], data["verdict"]), ("same_content", "error"))
        self.assertEqual(data["subject"], {"output_a": "x", "output_b": "y", "control": True})
        self.assertRegex(data["reasons"][0], "RuntimeError: something unforeseen")

    def test_refused_arguments(self) -> None:
        for args in (
            (),
            ("verify_run", "x"),
            ("verify-run",),
            ("verify-run", "x", "y"),
            ("verify-run", "x", "--control"),
            ("verify-run", "x", "--block-rows", "5"),
            ("last-rung-is-shipped", "sage16"),
            ("last-rung-is-shipped", "sage16", "millennium", "--leave-out", "x"),
            ("one-group-apart", "sage16", "millennium", "--control"),
            ("no-stellar-mass", "x", "--root", "y"),
            ("no-stellar-mass", "x", "--block-rows", "0"),
            ("no-stellar-mass", "x", "--block-rows", "many"),
            ("same-content", "x", "y", "--root", "z"),
            ("same-content", "x", "y", "--cont"),
            ("same-bytes", "x", "y", "--control"),
            ("same-bytes", "x", "y", "--leave-out"),
            ("same-bytes", "x", "y", "--leave-out", "/z"),
        ):
            with self.subTest(args):
                status, out, err = self.call(*args)
                self.assertEqual((status, out), (64, ""))
                self.assertIn("refused", err)

    def test_script_runs_from_any_directory(self) -> None:
        done = subprocess.run(
            [sys.executable, str(LAB / "checks.py"), "one-group-apart", "sage16", "mini-uchuu"],
            cwd=self.base,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout)["verdict"], "pass")
        refused = subprocess.run(
            [sys.executable, str(LAB / "checks.py"), "no-such-check"],
            cwd=self.base,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual((refused.returncode, refused.stdout), (64, ""))

    def test_script_holds_no_absolute_path(self) -> None:
        text = (LAB / "checks.py").read_text()
        for place in ("/Users", "/Volumes", "/private", "/home"):
            self.assertNotIn(place, text)


if __name__ == "__main__":
    unittest.main()
