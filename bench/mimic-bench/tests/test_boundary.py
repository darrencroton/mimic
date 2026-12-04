"""The boundary checks without a Mimic run: manifests, the run-file checksum and the tree files.

Protects: a two-level manifest checks with ``shasum -a 256 -c`` in each directory, and
:func:`check_manifest` binds the files its manifest lists and not the files a listed manifest of a
subdirectory binds; a run whose recorded run-file MD5 is wrong, empty or missing does not verify;
:func:`tree_files` names every per-file tree file of a range, compares the ``tree_type`` as Mimic
does, names every snapshot file of a ``horizontal_hdf5`` dataset (one per scale factor of its
list, not its ``forests.h5``) and refuses every other reader (:class:`TreeLayoutError`);
:func:`tree_state` reports an absent tree file. The tree-file tests use a fake Mimic root
(:func:`common.fake_mimic_root`), with the committed ``horizontal_hdf5`` fixture copied into it
(:func:`common.use_horizontal_fixture`).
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

from common import fake_mimic_root, tmp_path, use_horizontal_fixture  # noqa: E402
from mimic_bench.capture import (  # noqa: E402
    CaptureError,
    ExpectedRun,
    TreeLayoutError,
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

    def horizontal(self) -> tuple[dict, Path]:
        """The fake root's simulation read as ``horizontal_hdf5`` on the committed fixture: its
        ``input`` block and the fixture copy's directory."""
        directory = use_horizontal_fixture(self.root, "mini-millennium")
        info = self.root / "simulations" / "mini-millennium" / "simulation_info.yaml"
        return yaml.load(info.read_text(), Loader=yaml.BaseLoader)["input"], directory

    def test_a_horizontal_dataset_names_one_snapshot_file_per_scale_factor(self):
        """Known-good: the fixture's list holds five scale factors, so the reader opens
        snapshot_000.h5 to snapshot_004.h5 (whatever first_file and last_file say); forests.h5,
        a sidecar it never opens, is not named. Every named file is there."""
        section, directory = self.horizontal()
        self.assertEqual(section["first_file"], "0")
        self.assertEqual(section["last_file"], "7")
        found, names = tree_files(self.root, section)
        self.assertEqual(found, directory)
        self.assertEqual(names, [f"snapshot_{n:03d}.h5" for n in range(5)])
        self.assertTrue((directory / "forests.h5").is_file())
        self.assertNotIn("forests.h5", names)
        state = tree_state(found, names)
        self.assertEqual(state["directory"], str(directory.resolve()))
        self.assertTrue(all(state["files"][name] is not None for name in names))

    def test_the_count_skips_blank_and_comment_lines_as_the_spec_loader_does(self):
        """A comment, a blank line and an indented comment add no snapshot; a sixth scale factor
        adds snapshot_005.h5, which is then reported absent (known-bad: the reader would stop)."""
        section, directory = self.horizontal()
        a_list = self.root / section["snapshot_list_file"]
        text = a_list.read_text()
        a_list.write_text(f"# scale factors\n\n{text}   # trailing note\n")
        self.assertEqual(len(tree_files(self.root, section)[1]), 5)
        a_list.write_text(a_list.read_text() + "1.0\n")
        found, names = tree_files(self.root, section)
        self.assertEqual(names[-1], "snapshot_005.h5")
        self.assertIsNone(tree_state(found, names)["files"]["snapshot_005.h5"])
        self.assertEqual(len(names), 6)

    def test_a_horizontal_dataset_with_an_unreadable_or_empty_list_cannot_be_named(self):
        """Known-bad: a scale-factor list that is absent or lists nothing is a CaptureError."""
        section, _ = self.horizontal()
        a_list = self.root / section["snapshot_list_file"]
        a_list.write_text("# nothing\n\n")
        with self.assertRaisesRegex(CaptureError, "lists no scale factors"):
            tree_files(self.root, section)
        a_list.unlink()
        with self.assertRaisesRegex(CaptureError, "input.snapshot_list_file: cannot read"):
            tree_files(self.root, section)

    def test_a_horizontal_tree_name_other_than_the_readers_is_refused(self):
        """Known-bad: Mimic accepts only ``snapshot_%03d.h5`` for horizontal_hdf5."""
        section, _ = self.horizontal()
        with self.assertRaisesRegex(TreeLayoutError, r"input.tree_name 'snap_%d.h5'"):
            tree_files(self.root, {**section, "tree_name": "snap_%d.h5"})

    def test_every_other_tree_type_is_refused_naming_it(self):
        """Known-bad: the consistent-trees readers, lhalo_hdf5 and an unknown type have no
        derivation of their file set, so their bytes could not reach the run key."""
        for tree_type in ("consistent_trees_ascii", "consistent_trees_hdf5", "lhalo_hdf5", "foo"):
            with self.subTest(tree_type=tree_type):
                with self.assertRaisesRegex(
                    TreeLayoutError,
                    rf"^input\.tree_type '{tree_type}': the bench cannot name that reader's",
                ):
                    tree_files(self.root, {**self.input, "tree_type": tree_type})

    def test_the_tree_type_is_compared_case_insensitively_as_mimic_does(self):
        """``LHALO_BINARY`` selects the same per-file reader, so a missing file is still named."""
        (self.snapshots / "trees_063.5").unlink()
        directory, names = tree_files(self.root, {**self.input, "tree_type": "LHALO_BINARY"})
        self.assertEqual(names, [f"trees_063.{n}" for n in range(8)])
        self.assertIsNone(tree_state(directory, names)["files"]["trees_063.5"])

    def test_a_missing_input_key_cannot_name_the_files(self):
        """Known-bad: an ``input`` key set by neither the simulation nor the run file."""
        section = {key: value for key, value in self.input.items() if key != "tree_name"}
        with self.assertRaisesRegex(CaptureError, "input.tree_name: set by neither"):
            tree_files(self.root, section)


if __name__ == "__main__":
    unittest.main()
