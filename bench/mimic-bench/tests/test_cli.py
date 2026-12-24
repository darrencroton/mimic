"""The command line: the commands it offers and how a stage's refusal is reported.

``--help`` lists exactly the fifteen commands, an unknown command exits 2 as argparse's usage
error, and ``run`` meeting a :class:`~mimic_bench.capture.CaptureError` prints
``error: <message>`` and exits 2 rather than raising a traceback.
"""

import argparse
import contextlib
import io
import os
import re
import shutil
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
    REPO_ROOT,
    fake_calibration_mimic_script,
    fake_mimic_root,
    tmp_path,
)
from mimic_bench.calibration_spec import STORE_ENV  # noqa: E402

SAGE16_SPEC = BENCH_DIR / "specs" / "sage16-calibration.yaml"
SAGE16_RULE = BENCH_DIR / "specs" / "sage16-plant-rule.yaml"

COMMANDS = (
    "run",
    "adopt",
    "emulate",
    "sensitivity",
    "region",
    "benchmark",
    "check",
    "confirm",
    "rescore",
    "report",
    "compare",
    "trend",
    "predict",
    "posterior-agree",
    "plant",
)
"""The command-line stages, in the order ``--help`` lists them."""


class TestCommands(unittest.TestCase):
    """The command line offers exactly the fifteen commands."""

    def test_help_lists_exactly_the_commands(self):
        result = subprocess.run(
            [sys.executable, str(BENCH_DIR / "mimic-bench.py"), "--help"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        listed = re.findall(r"^    (\S+)(?:\s|$)", result.stdout, flags=re.MULTILINE)
        self.assertEqual(tuple(listed), COMMANDS)
        (stages,) = [
            action
            for action in cli.build_parser()._actions
            if isinstance(action, argparse._SubParsersAction)
        ]
        self.assertEqual(tuple(stages.choices), COMMANDS)

    def test_an_unknown_command_exits_2(self):
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr), self.assertRaises(SystemExit) as exit:
            cli.main(["no-such-command", "--spec", str(MINI_STORE_SPEC)])
        self.assertEqual(exit.exception.code, 2)
        self.assertIn("invalid choice: 'no-such-command'", stderr.getvalue())


NESTED = {"plant": ("run", "points", "build", "score")}
"""The commands that take a sub-stage, each with its sub-stages; their README usage blocks hold
one ``<command> <sub-stage> ...`` entry per sub-stage."""


def readme_block(text: str, command: str) -> str:
    """The first usage block under ``### <command>`` ("" when there is none)."""
    section = re.search(rf"^### {command}\n(.*?)(?=^#{{2,3}} |\Z)", text, re.M | re.S)
    block = re.search(r"```[^\n]*\n(.*?)```", section.group(1), re.S) if section else None
    return block.group(1) if block else ""


def options_of(block: str) -> set[str]:
    return set(re.findall(r"--[a-z][a-z0-9-]*", block))


def readme_options(text: str) -> dict[str, set[str]]:
    """The ``--option`` names in the first usage block under each ``### <command>`` heading; a
    nested command's block is split into one entry per sub-stage, keyed ``<command> <sub-stage>``.
    """
    found = {}
    for command in COMMANDS:
        block = readme_block(text, command)
        if command not in NESTED:
            found[command] = options_of(block)
            continue
        for stage in NESTED[command]:
            entry = re.search(rf"^{command} {stage} .*?(?=^{command} |\Z)", block, re.M | re.S)
            found[f"{command} {stage}"] = options_of(entry.group(0)) if entry else set()
    return found


def parser_options(command: str) -> set[str]:
    """The option strings of ``command``'s sub-parser (``<command> <sub-stage>`` for a nested
    one), ``--help`` excluded."""
    (stages,) = [
        action
        for action in cli.build_parser()._actions
        if isinstance(action, argparse._SubParsersAction)
    ]
    name, _, stage = command.partition(" ")
    parser = stages.choices[name]
    if stage:
        (nested,) = [
            action for action in parser._actions if isinstance(action, argparse._SubParsersAction)
        ]
        parser = nested.choices[stage]
    options = {s for action in parser._actions for s in action.option_strings}
    return options - {"--help", "-h"}


class TestReadmeUsage(unittest.TestCase):
    """The README's usage block of each command names the options the parser has."""

    README = (BENCH_DIR / "README.md").read_text()

    def disagreements(self, text: str) -> list[str]:
        return [
            f"{command}: {option}"
            for command, options in readme_options(text).items()
            for option in sorted(options ^ parser_options(command))
        ]

    def test_each_usage_block_names_the_parsers_options(self):
        self.assertEqual(self.disagreements(self.README), [])

    def test_each_nested_stage_is_checked_against_its_own_sub_parser(self):
        checked = readme_options(self.README)
        for command, stages in NESTED.items():
            for stage in stages:
                self.assertTrue(checked[f"{command} {stage}"], f"{command} {stage}")

    def test_missing_usage_option_names_its_stage(self):
        for anchor, option, stage in (
            ("### run\n", "--workers", "run"),
            ("plant points --spec", "--seed", "plant points"),
        ):
            with self.subTest(stage=stage):
                start = self.README.index(anchor)
                end = self.README.index(option, start)
                text = self.README[:end] + self.README[end + len(option) :]
                self.assertEqual(self.disagreements(text), [f"{stage}: {option}"])


def write_spec(directory: Path, store: Path | None) -> Path:
    """The test calibration spec with its store at ``store`` (null when None)."""
    raw = yaml.safe_load(MINI_STORE_SPEC.read_text())
    raw["store"] = None if store is None else str(store)
    path = directory / "spec.yaml"
    path.write_text(yaml.safe_dump(raw, sort_keys=False))
    return path


class TestStageErrors(unittest.TestCase):
    """A stage's refusal is an ``error:`` line and exit 2, not a traceback."""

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
        spec = write_spec(base, base / "store")
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(cli, "REPO_ROOT", root):
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                status = cli.main(["run", "--spec", str(spec), "--set", "test", "--workers", "1"])
        self.assertEqual(status, 2, out.getvalue() + err.getvalue())
        self.assertRegex(err.getvalue(), r"^error: input\.tree_name: set by neither the simulation")
        self.assertNotIn("Traceback", err.getvalue())
        self.assertFalse((root / "fake_mimic_runs.log").exists())

    def test_region_and_adopt_interruptions_exit_2_with_default_and_custom_messages(self):
        """Ctrl-C ends a command with ``error: <message>`` and exit 2, never a traceback: the
        message is the command's own (``adopt``) or the default (``region``, which sets none)."""
        cases = (
            (
                "_run_region",
                ["region", "--spec", "s.yaml", "--fit", "f.yaml", "--emulator", "e"],
                "interrupted",
            ),
            ("_run_adopt", ["adopt", "--spec", "s.yaml"], "interrupted; the binary is adopted"),
        )
        for handler, argv, message in cases:
            with self.subTest(command=argv[0]):
                err = io.StringIO()
                with mock.patch.object(cli, handler, side_effect=KeyboardInterrupt):
                    with contextlib.redirect_stderr(err):
                        status = cli.main(argv)
                self.assertEqual(status, 2)
                self.assertTrue(err.getvalue().startswith(f"error: {message}"), err.getvalue())


class TestStoreOverride(unittest.TestCase):
    """The top-level ``--store`` names the store, over the variable and the spec's own."""

    def setUp(self):
        self.base = tmp_path(self)
        self.root = fake_mimic_root(self.base, fake_calibration_mimic_script())
        self.own = self.base / "own-store"
        self.spec = write_spec(self.base, self.own)

    def run_stage(self, *arguments: str, root: Path | None = None) -> tuple[int, str]:
        err = io.StringIO()
        with mock.patch.object(cli, "REPO_ROOT", root or self.root):
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                try:
                    status = cli.main(list(arguments))
                except SystemExit as exit:
                    status = exit.code
        return status, err.getvalue()

    def run_arguments(self) -> list[str]:
        return ["run", "--spec", str(self.spec), "--set", "test", "--workers", "1"]

    def test_the_flag_fills_the_named_store_and_not_the_specs(self):
        target = self.base / "flag-store"
        status, err = self.run_stage("--store", str(target), *self.run_arguments())
        self.assertEqual(status, 0, err)
        self.assertTrue(any((target / "runs").iterdir()))
        self.assertFalse(self.own.exists())

    def test_precedence_flag_then_variable_then_spec_as_a_table(self):
        flag, variable = self.base / "flag-store", self.base / "variable-store"
        for flag_value, variable_value, expected in (
            (flag, variable, flag),
            (None, variable, variable),
            (None, "", self.own),
            (None, None, self.own),
        ):
            with self.subTest(flag=flag_value, variable=variable_value):
                arguments = [] if flag_value is None else ["--store", str(flag_value)]
                with mock.patch.dict(os.environ):
                    os.environ.pop(STORE_ENV, None)
                    if variable_value is not None:
                        os.environ[STORE_ENV] = str(variable_value)
                    status, err = self.run_stage(*arguments, *self.run_arguments())
                self.assertEqual(status, 0, err)
                self.assertTrue((Path(expected) / "runs").is_dir())
                for other in {flag, variable, self.own} - {Path(expected)}:
                    self.assertFalse(other.exists(), other)
                shutil.rmtree(expected)

    def test_a_null_store_spec_needs_the_flag_or_the_variable_as_a_table(self):
        """``run`` refuses a null-store spec without the flag or the variable; ``plant points``,
        which reads and writes no store, does not."""
        spec = write_spec(self.base, None)
        run = ["run", "--spec", str(spec), "--set", "test", "--workers", "1"]
        sage16 = yaml.safe_load(SAGE16_SPEC.read_text())
        sage16["store"] = None
        points_spec = self.base / "sage16-null-store.yaml"
        points_spec.write_text(yaml.safe_dump(sage16, sort_keys=False))
        points_out = self.base / "points.json"
        points = [
            *("plant", "points", "--spec", str(points_spec), "--rule", str(SAGE16_RULE)),
            *("--seed", "7", "--out", str(points_out)),
        ]
        flag, variable = self.base / "flag-store", self.base / "variable-store"
        for arguments, root, flag_value, variable_value, produced in (
            (run, self.root, None, None, None),
            (run, self.root, None, "", None),
            (run, self.root, flag, None, flag / "runs"),
            (run, self.root, None, variable, variable / "runs"),
            (points, REPO_ROOT, None, None, points_out),
        ):
            with self.subTest(command=arguments[0], flag=flag_value, variable=variable_value):
                given = [] if flag_value is None else ["--store", str(flag_value)]
                with mock.patch.dict(os.environ):
                    os.environ.pop(STORE_ENV, None)
                    if variable_value is not None:
                        os.environ[STORE_ENV] = variable_value and str(variable_value)
                    status, err = self.run_stage(*given, *arguments, root=root)
                if produced is None:
                    self.assertEqual(status, 1, err)
                    self.assertIn("--store", err)
                    self.assertIn(STORE_ENV, err)
                else:
                    self.assertEqual(status, 0, err)
                    self.assertTrue(produced.exists(), produced)

    def test_a_relative_flag_is_made_absolute_against_the_working_directory(self):
        with mock.patch.dict(os.environ):
            cwd = os.getcwd()
            self.addCleanup(os.chdir, cwd)
            os.chdir(self.base)
            status, err = self.run_stage("--store", "relative-store", *self.run_arguments())
        self.assertEqual(status, 0, err)
        self.assertTrue((self.base / "relative-store" / "runs").is_dir())

    def test_the_environment_is_restored_on_success_and_on_error(self):
        target = str(self.base / "flag-store")
        for previous in (None, "previous-value"):
            with self.subTest(previous=previous), mock.patch.dict(os.environ):
                os.environ.pop(STORE_ENV, None)
                if previous is not None:
                    os.environ[STORE_ENV] = previous
                before = dict(os.environ)
                self.assertEqual(self.run_stage("--store", target, *self.run_arguments())[0], 0)
                self.assertEqual(dict(os.environ), before)
                with mock.patch.object(cli, "_run_run", side_effect=RuntimeError("boom")):
                    status, err = self.run_stage("--store", target, *self.run_arguments())
                self.assertEqual(status, 2, err)
                self.assertEqual(dict(os.environ), before)

    def test_an_empty_flag_and_a_flag_after_the_stage_exit_2(self):
        for arguments in (
            ["--store", "", *self.run_arguments()],
            [*self.run_arguments(), "--store", str(self.base / "late")],
        ):
            with self.subTest(arguments=arguments):
                self.assertEqual(self.run_stage(*arguments)[0], 2)
        self.assertFalse((self.base / "late").exists())


if __name__ == "__main__":
    unittest.main()
