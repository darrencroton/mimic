"""The removal guard: the spike's modules, commands, spec, table, tests and helpers stay removed.

This is the only test file that names the removed features. It checks that each removed file is
gone; that no module under ``mimic_bench/`` and no other test imports a removed module; that the
text of every file under ``mimic_bench/``, of ``mimic-bench.py`` and of every other test file has
no match for :data:`REMOVED_NAMES`; that ``mimic-bench.py --help`` lists exactly the kept commands
and a removed one exits as an unknown command (argparse's exit 2). It also holds the controls of
the error handling and the manifest the removal kept: ``run`` meeting a
:class:`~mimic_bench.capture.CaptureError` (an ``input`` key missing) prints ``error: <message>``
and exits 2, not a traceback, and a run store's written manifest verifies with
:func:`~mimic_bench.manifest.check_manifest` while a changed stored file is reported.
"""

import argparse
import ast
import contextlib
import io
import os
import re
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

import yaml

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import mimic_bench.cli as cli  # noqa: E402
from common import (  # noqa: E402
    BENCH_DIR,
    MINI_STORE_SPEC,
    class_tmp_path,
    fake_calibration_mimic_script,
    fake_mimic_root,
    tmp_path,
)
from mimic_bench.manifest import MANIFEST, ManifestError, check_manifest  # noqa: E402

REMOVED_MODULES = (
    "analyse",
    "emulator",
    "implausibility",
    "diagnostics",
    "supplementary",
    "figures",
    "tables",
    "constraints",
    "spec",
)
"""The package modules the spike's removal deleted."""

REMOVED_HELPERS = ("analyse_doubles", "control_data", "stage_captures")
"""The test helper modules the removal deleted."""

REMOVED_TESTS = (
    "test_analyse_controls",
    "test_analyse_stage",
    "test_analyse_verdict",
    "test_diagnostics",
    "test_implausibility",
    "test_emulator",
    "test_emulator_noise",
    "test_count_control",
    "test_supplementary",
    "test_supplementary_controls",
    "test_spec",
    "test_noise_model",
    "test_constraints",
    "test_runfile",
)
"""The spike-only test modules the removal deleted."""

REMOVED_COMMANDS = ("design", "capture", "select-outputs", "analyse")
"""The command-line stages the removal deleted."""

KEPT_COMMANDS = (
    "run",
    "emulate",
    "sensitivity",
    "region",
    "benchmark",
    "check",
    "confirm",
    "rescore",
    "report",
)
"""The command-line stages, in the order ``--help`` lists them."""

REMOVED_NAMES = re.compile(
    r"mimic-bench(\.py)? +(design|capture|select-outputs|analyse)\b|select-outputs|sage16-smf"
    r"|constraints/baldry2008_smf|mimic_bench[./](analyse|emulator|implausibility|diagnostics"
    r"|supplementary|figures|tables|constraints|spec)\b|decide_verdict"
)
"""The removed-names pattern (the bench manual's slice greps the repository with it)."""

TESTS_DIR = BENCH_DIR / "tests"


def guarded_files() -> list[Path]:
    """Every file under ``mimic_bench/``, ``mimic-bench.py`` and every test file but this one
    (helpers, fixture specs and extension files included), byte-code caches excluded."""
    files = [BENCH_DIR / "mimic-bench.py"]
    for top in (BENCH_DIR / "mimic_bench", TESTS_DIR):
        files += [
            path
            for path in sorted(top.rglob("*"))
            if path.is_file() and "__pycache__" not in path.parts
        ]
    return [path for path in files if path != Path(__file__).resolve()]


def removed_imports(path: Path) -> list[str]:
    """Each import in a Python file of a removed package module or test helper, as
    ``<file>:<line>: <module>``."""
    found = []
    for node in ast.walk(ast.parse(path.read_text(), str(path))):
        modules: list[str] = []
        if isinstance(node, ast.Import):
            modules = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            modules = [node.module]
            if node.module == "mimic_bench":
                modules += [f"mimic_bench.{alias.name}" for alias in node.names]
        for module in modules:
            parts = module.split(".")
            package = parts[0] == "mimic_bench" and len(parts) > 1 and parts[1] in REMOVED_MODULES
            if package or parts[0] in REMOVED_HELPERS:
                found.append(f"{path.relative_to(BENCH_DIR)}:{node.lineno}: {module}")
    return found


class TestRemovedFeatures(unittest.TestCase):
    """Nothing the removal deleted exists, is imported or is named."""

    def test_every_removed_file_is_gone(self):
        paths = [BENCH_DIR / "mimic_bench" / f"{name}.py" for name in REMOVED_MODULES]
        paths += [TESTS_DIR / f"{name}.py" for name in (*REMOVED_HELPERS, *REMOVED_TESTS)]
        paths += [BENCH_DIR / "specs" / "sage16-smf.yaml", BENCH_DIR / "constraints"]
        self.assertEqual([str(path) for path in paths if path.exists()], [])

    def test_no_module_or_other_test_imports_a_removed_module(self):
        python = [path for path in guarded_files() if path.suffix == ".py"]
        self.assertGreater(len(python), 40)
        offenders = [line for path in python for line in removed_imports(path)]
        self.assertEqual(offenders, [])

    def test_the_guard_finds_a_removed_import(self):
        """Known-bad: each import form of a removed module or helper is found."""
        path = tmp_path(self) / "module.py"
        path.write_text(
            "import mimic_bench.spec\nfrom mimic_bench import tables\n"
            "from mimic_bench.emulator import X\nfrom control_data import y\n"
            "from mimic_bench import region\nimport mimic_bench.multi_emulator\n"
        )
        with mock.patch(f"{__name__}.BENCH_DIR", path.parent):
            found = removed_imports(path)
        self.assertEqual(
            [line.split(": ")[1] for line in found],
            ["mimic_bench.spec", "mimic_bench.tables", "mimic_bench.emulator", "control_data"],
        )

    def test_no_guarded_file_names_a_removed_feature(self):
        offenders = [
            f"{path.relative_to(BENCH_DIR)}:{number}: {line.strip()}"
            for path in guarded_files()
            for number, line in enumerate(path.read_text(errors="replace").splitlines(), start=1)
            if REMOVED_NAMES.search(line)
        ]
        self.assertEqual(offenders, [])

    def test_the_pattern_matches_each_removed_name(self):
        """Known-bad: each kind of removed name is a match; a kept name is not."""
        for text in (
            "mimic-bench.py capture --spec s",
            "mimic-bench analyse",
            "select-outputs",
            "specs/sage16-smf.yaml",
            "constraints/baldry2008_smf.csv",
            "mimic_bench.spec",
            "mimic_bench/tables.py",
            "decide_verdict",
        ):
            with self.subTest(text=text):
                self.assertIsNotNone(REMOVED_NAMES.search(text))
        for text in (
            "mimic_bench.multi_emulator",
            "bench/mimic-bench/specs/",
            "mimic-bench.py run",
        ):
            with self.subTest(text=text):
                self.assertIsNone(REMOVED_NAMES.search(text))


class TestCommands(unittest.TestCase):
    """The command line offers exactly the kept commands."""

    def test_help_lists_exactly_the_kept_commands(self):
        result = subprocess.run(
            [sys.executable, str(BENCH_DIR / "mimic-bench.py"), "--help"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        listed = re.findall(r"^    (\S+)(?:\s|$)", result.stdout, flags=re.MULTILINE)
        self.assertEqual(tuple(listed), KEPT_COMMANDS)
        (stages,) = [
            action
            for action in cli.build_parser()._actions
            if isinstance(action, argparse._SubParsersAction)
        ]
        self.assertEqual(tuple(stages.choices), KEPT_COMMANDS)

    def test_a_removed_command_exits_as_an_unknown_command(self):
        for name in REMOVED_COMMANDS:
            with self.subTest(command=name):
                stderr = io.StringIO()
                with contextlib.redirect_stderr(stderr), self.assertRaises(SystemExit) as exit:
                    cli.main([name, "--spec", str(MINI_STORE_SPEC)])
                self.assertEqual(exit.exception.code, 2)
                self.assertIn(f"invalid choice: '{name}'", stderr.getvalue())


def write_spec(directory: Path, store: Path) -> Path:
    """The test calibration spec with its store at ``store``."""
    raw = yaml.safe_load(MINI_STORE_SPEC.read_text())
    raw["store"] = str(store)
    path = directory / "spec.yaml"
    path.write_text(yaml.safe_dump(raw, sort_keys=False))
    return path


def run(root: Path, spec: Path) -> tuple[int, str, str]:
    """``run --set test`` on ``spec`` against the fake root; its status, stdout and stderr."""
    out, err = io.StringIO(), io.StringIO()
    with mock.patch.object(cli, "REPO_ROOT", root):
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = cli.main(["run", "--spec", str(spec), "--set", "test", "--workers", "1"])
    return status, out.getvalue(), err.getvalue()


class TestKeptBehaviour(unittest.TestCase):
    """The error handling and the manifest the removal kept, on a fake Mimic root."""

    @classmethod
    def setUpClass(cls):
        """A two-run store filled by the fake ``./mimic``."""
        cls.base = class_tmp_path(cls)
        cls.root = fake_mimic_root(cls.base, fake_calibration_mimic_script())
        cls.store = cls.base / "store"
        status, out, err = run(cls.root, write_spec(cls.base, cls.store))
        assert status == 0, out + err

    def test_run_meeting_a_capture_error_prints_it_and_exits_2(self):
        """Known-good: an ``input`` key the tree files are named from (``tree_name``), set by
        neither the simulation nor the template, stops ``run`` with ``error: <message>`` and exit
        2, before any run, and no traceback."""
        base = tmp_path(self)
        root = fake_mimic_root(base, fake_calibration_mimic_script())
        info = root / "simulations" / "mini-millennium" / "simulation_info.yaml"
        lines = info.read_text().splitlines(keepends=True)
        kept = [line for line in lines if not line.strip().startswith("tree_name:")]
        self.assertEqual(len(lines) - len(kept), 1)
        info.write_text("".join(kept))
        status, out, err = run(root, write_spec(base, base / "store"))
        self.assertEqual(status, 2, out + err)
        self.assertRegex(err, r"^error: input\.tree_name: set by neither the simulation nor")
        self.assertNotIn("Traceback", err)
        self.assertFalse((root / "fake_mimic_runs.log").exists())

    def test_the_store_manifest_verifies(self):
        """Known-good: every file the store's manifest lists is there with its SHA-256."""
        files = check_manifest(self.store, ())
        listed = sorted(name for name in files if name != MANIFEST)
        self.assertIn("designs/test.csv", listed)
        self.assertEqual(sum(name.endswith("/record.json") for name in listed), 2)

    def test_a_changed_stored_file_is_reported(self):
        """Known-bad: a stored file changed after the manifest was written is named."""
        copy = tmp_path(self) / "store"
        subprocess.run(["cp", "-R", str(self.store), str(copy)], check=True)
        record = next((copy / "runs").glob("*/record.json"))
        record.write_text(record.read_text() + " ")
        relative = record.relative_to(copy)
        with self.assertRaisesRegex(ManifestError, f"{re.escape(str(record))}: SHA-256 differs"):
            check_manifest(copy, ())
        self.assertIn(str(relative), (copy / MANIFEST).read_text())


if __name__ == "__main__":
    unittest.main()
