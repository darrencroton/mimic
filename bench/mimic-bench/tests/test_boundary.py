"""The boundary checks without a Mimic run: manifests, the run-file checksum and the tree files.

Protects: a two-level manifest checks with ``shasum -a 256 -c`` in each directory, and
:func:`check_manifest` binds the files its manifest lists and not the files a listed manifest of a
subdirectory binds; a run whose recorded run-file MD5 is wrong, empty or missing does not verify;
:func:`tree_files` names every per-file tree file of a range, compares the ``tree_type`` as Mimic
does, names none for a dataset reader and refuses a reader whose files the bench does not check;
:func:`tree_state` reports an absent tree file. The tree-file tests use a fake Mimic root
(:func:`common.fake_mimic_root`).
"""

import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

import yaml

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from common import fake_mimic_root, tmp_path  # noqa: E402
from mimic_bench.capture import (  # noqa: E402
    CaptureError,
    ExpectedRun,
    tree_files,
    tree_state,
    verify_run,
)
from mimic_bench.manifest import (  # noqa: E402
    MANIFEST,
    ManifestError,
    check_manifest,
    write_manifest,
)

SUBDIRECTORY = "runs"


def write_two_manifests(directory: Path) -> None:
    """Write ``runs/manifest.sha256`` over every file under ``runs/``, then the top-level
    manifest over the files directly in ``directory`` and ``runs/manifest.sha256``."""
    runs = directory / SUBDIRECTORY
    write_manifest(
        runs,
        (
            path.relative_to(runs).as_posix()
            for path in runs.rglob("*")
            if path.is_file() and path != runs / MANIFEST
        ),
    )
    small = [p.name for p in directory.iterdir() if p.is_file() and p.name != MANIFEST]
    write_manifest(directory, [*small, f"{SUBDIRECTORY}/{MANIFEST}"])


class TestManifests(unittest.TestCase):
    """A two-level manifest and its checker."""

    def setUp(self):
        """A directory with two small files and two files under ``runs/``."""
        self.directory = tmp_path(self) / "directory"
        for relative, text in {
            "context.json": "{}\n",
            "runs.csv": "id,set\na,pilot\n",
            "runs/a/mimic.log": "a\n",
            "runs/b/output/model.hdf5": "b\n",
        }.items():
            (self.directory / relative).parent.mkdir(parents=True, exist_ok=True)
            (self.directory / relative).write_text(text)
        write_two_manifests(self.directory)

    def test_each_manifest_checks_with_shasum_in_its_own_directory(self):
        if shutil.which("shasum") is None:
            self.skipTest("shasum is not installed")
        for directory in (self.directory, self.directory / "runs"):
            with self.subTest(directory=directory.name):
                result = subprocess.run(
                    ["shasum", "-a", "256", "-c", MANIFEST],
                    cwd=directory,
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        listed = [
            line.split("  ")[1] for line in (self.directory / MANIFEST).read_text().split("\n")[:-1]
        ]
        self.assertEqual(listed, ["context.json", "runs.csv", "runs/manifest.sha256"])
        runs = (self.directory / "runs" / MANIFEST).read_text()
        self.assertEqual(
            [line.split("  ")[1] for line in runs.splitlines()],
            ["a/mimic.log", "b/output/model.hdf5"],
        )

    def test_the_checker_binds_the_listed_files_and_not_the_subdirectory_files(self):
        files = check_manifest(self.directory, ("context.json", "runs.csv"))
        self.assertEqual(files["runs.csv"], b"id,set\na,pilot\n")
        (self.directory / "runs" / "a" / "mimic.log").write_text("altered\n")
        check_manifest(self.directory, ("runs.csv",))
        with self.assertRaisesRegex(ManifestError, "has no entry for bins.csv"):
            check_manifest(self.directory, ("bins.csv",))
        (self.directory / "context.json").write_text('{"altered": true}\n')
        with self.assertRaisesRegex(ManifestError, "context.json: SHA-256 differs"):
            check_manifest(self.directory, ())
        write_two_manifests(self.directory)
        (self.directory / "runs.csv").unlink()
        with self.assertRaisesRegex(ManifestError, "runs.csv: listed in manifest.sha256"):
            check_manifest(self.directory, ())


class TestRunFileChecksum(unittest.TestCase):
    """A run verifies only when Mimic recorded the MD5 of the run file written."""

    def test_a_wrong_empty_or_missing_checksum_fails_verification(self):
        expected = ExpectedRun(
            parameter_names=(),
            parameter_values={},
            model="m",
            simulation="s",
            first_file=0,
            last_file=0,
            substeps=1,
            snapshot=0,
            output_filename="model",
            run_file_md5="0123456789abcdef0123456789abcdef",
        )
        for name, parameters in {
            "right": {"parameter_md5_checksum": expected.run_file_md5},
            "wrong": {"parameter_md5_checksum": "f" * 32},
            "empty": {"parameter_md5_checksum": ""},
            "missing": {},
        }.items():
            with self.subTest(checksum=name):
                output = tmp_path(self)
                (output / "metadata").mkdir()
                info = {"version": "v", "git_commit": "c", "parameters": parameters}
                (output / "metadata" / "version_info.json").write_text(json.dumps(info))
                failures = verify_run(output, 0, expected).failures
                flagged = any("parameter_md5_checksum" in failure for failure in failures)
                self.assertEqual(flagged, name != "right", failures)


class TestTreeFiles(unittest.TestCase):
    """The tree files a run reads, named and looked at as the run store checks them."""

    def setUp(self):
        """A fake Mimic root with the mini-Millennium tree files 0-7, and its ``input`` block."""
        self.root = fake_mimic_root(tmp_path(self), "#!/bin/sh\nexit 1\n")
        info = self.root / "simulations" / "mini-millennium" / "simulation_info.yaml"
        self.input = yaml.load(info.read_text(), Loader=yaml.BaseLoader)["input"]
        self.snapshots = self.root / "simulations" / "mini-millennium" / "snapshots"

    def test_a_range_with_a_tree_file_absent_is_reported(self):
        """Mimic only warns when a tree file is missing, and the statistic divides by the whole
        box, so the absent file is named for the caller to refuse."""
        (self.snapshots / "trees_063.5").unlink()
        directory, names = tree_files(self.root, self.input)
        self.assertEqual(names, [f"trees_063.{n}" for n in range(8)])
        state = tree_state(directory, names)
        self.assertEqual(state["directory"], str(self.snapshots.resolve()))
        missing = [name for name, found in state["files"].items() if found is None]
        self.assertEqual(missing, ["trees_063.5"])
        self.assertTrue(all(found[0] == 0 for found in state["files"].values() if found))

    def test_a_tree_type_of_a_dataset_reader_needs_no_per_file_trees_and_records_the_directory(
        self,
    ):
        """Only ``lhalo_binary`` is checked per file; a reader that opens its own dataset and stops
        when it is missing names no ``<tree_name>.<n>`` and records the directory alone."""
        for tree in self.snapshots.glob("trees_063.*"):
            tree.unlink()
        directory, names = tree_files(
            self.root, {**self.input, "tree_type": "consistent_trees_ascii"}
        )
        self.assertEqual(names, [])
        self.assertEqual(
            tree_state(directory, names), {"directory": str(self.snapshots.resolve()), "files": {}}
        )

    def test_the_tree_type_is_compared_case_insensitively_as_mimic_does(self):
        """``LHALO_BINARY`` selects the same per-file reader, so a missing file is still named."""
        (self.snapshots / "trees_063.5").unlink()
        directory, names = tree_files(self.root, {**self.input, "tree_type": "LHALO_BINARY"})
        self.assertEqual(names, [f"trees_063.{n}" for n in range(8)])
        self.assertIsNone(tree_state(directory, names)["files"]["trees_063.5"])

    def test_a_tree_type_whose_files_the_bench_does_not_check_is_refused(self):
        """``lhalo_hdf5`` is a per-file reader that skips a missing file with a warning, and the
        bench checks no file of it, so a partial box could pass."""
        with self.assertRaisesRegex(CaptureError, r"lhalo_hdf5.*does not check that reader"):
            tree_files(self.root, {**self.input, "tree_type": "lhalo_hdf5"})


if __name__ == "__main__":
    unittest.main()
