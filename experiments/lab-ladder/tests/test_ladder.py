"""Tests for the one command (``ladder.py``) and for the README.

Run with ``python -m unittest discover -s experiments/lab-ladder/tests``.

Mimic is never built or run here. A stand-in repository under git holds copies of the ladder, the
shipped run files and the simulation metadata, and stand-ins for the commands the steps call: each
writes down how it was called and then passes, or fails, as ``steps.json`` says. The command runs
as a real subprocess. Where the driver itself matters, the real ``drive.py`` is copied in, with a
stand-in Makefile and the stand-in Mimic of the driver's own tests.
"""

from __future__ import annotations

import contextlib
import dataclasses
import io
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

import yaml

HERE = Path(__file__).resolve().parent
LAB = HERE.parent
REPO = LAB.parent.parent
sys.path[:0] = [str(LAB), str(HERE)]

import checks  # noqa: E402  (the path is set just above)
import drive  # noqa: E402
import generate  # noqa: E402
import ladder  # noqa: E402
import reduce  # noqa: E402
import test_drive  # noqa: E402

LAB_REL = "experiments/lab-ladder"
RUNS_REL = f"{LAB_REL}/work/runs"
SCRIPTS = ("generate.py", "checks.py", "drive.py", "reduce.py", "plot.py")
STEPS = (
    "generate",
    "check-runfiles",
    "link",
    "build",
    "run",
    "check-runs",
    "reduce",
    "draw",
)

# The ladder's own boxes and rungs, read from its file so that no list here can differ from it.
MINI = "mini-millennium"
LADDER = yaml.safe_load((LAB / "ladder.yaml").read_text(encoding="utf-8"))
BOXES = tuple(LADDER["boxes"])
SAGE16 = [rung["name"] for rung in LADDER["packages"]["sage16"]["rungs"]]
SAGE26 = [rung["name"] for rung in LADDER["packages"]["sage26"]["rungs"]]
CONTROLS = ["shipped-sage16", "shipped-sage26"]
JOIN_CONTROL = LADDER["join_control"]["name"]
# Every run file of mini-Millennium, the one box with the shipped controls.
MINI_RUNS = [*SAGE16, *SAGE26, *CONTROLS, JOIN_CONTROL]

# A stand-in for any step's command. ``steps.json`` maps a script's name, or a script's name and
# the start of its arguments, to what it does: an exit status, a verdict, text to print, or a file
# to wait for, for a while. The longest match wins.
STEP = """import json, os, sys, time
name = os.path.basename(sys.argv[0])
words = " ".join([name, *sys.argv[1:]])
with open("calls", "a") as handle:
    handle.write(json.dumps({"words": words, "python": sys.executable, "cwd": os.getcwd()}) + "\\n")
rules = json.load(open("steps.json"))
rule = rules.get(max((key for key in rules if words.startswith(key)), key=len, default=""), {})
print(rule.get("say", "stand-in for " + name) if name != "checks.py" else "", end="\\n")
deadline = time.time() + 10
while "wait" in rule and not os.path.exists(rule["wait"]):
    if time.time() > deadline:
        sys.exit("waited too long")
    time.sleep(0.02)
if name == "checks.py" and "exit" not in rule:
    verdict = rule.get("verdict", "pass")
    print(json.dumps({
        "check": sys.argv[1].replace("-", "_"), "subject": {"arguments": sys.argv[2:]},
        "verdict": verdict, "differences": [],
        "reasons": [] if verdict == "pass" else ["a reason from " + sys.argv[1]],
    }))
    sys.exit(rule.get("status", {"pass": 0, "fail": 1, "error": 2}[verdict]))
sys.exit(rule.get("exit", 0))
"""

MAKEFILE = """mimic: standin
\techo $(MODEL):$(SIMULATION) >> made
\tcp standin mimic

clean:
\trm -f mimic
"""

# No background maintenance: it repacks the stand-in repository while a test reads it.
QUIET_GIT = ("-c", "gc.auto=0", "-c", "maintenance.auto=false")

IGNORE = "work\nsnapshots\nmimic\nmade\nmarks\ncalls\nsteps.json\nstandin.json\n__pycache__\n"


def entries(top: Path) -> dict[str, str]:
    """Describe every file, link and directory under `top`, to show that nothing changed."""
    seen = {}
    for folder, directories, files in os.walk(top):
        for name in [*directories, *files]:
            path = Path(folder) / name
            if path.is_symlink():
                about = f"link to {os.readlink(path)}"
            elif path.is_dir():
                about = "directory"
            else:
                about = f"{drive.sha256_file(path)} {path.stat().st_mtime_ns}"
            seen[path.relative_to(top).as_posix()] = about
    return seen


class Rig(unittest.TestCase):
    """A stand-in repository; `REAL` names the scripts that are the real ones in it."""

    REAL: tuple[str, ...] = ()
    # The join control's name, as the stand-in ladder states it; None when it has no join control.
    join_control: str | None = JOIN_CONTROL
    maxDiff = None

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name).resolve()
        self.root = self.base / "repo"
        self.lab = self.root / LAB_REL
        self.work = self.base / "work"
        self.product = self.base / "product"
        self.figures = self.base / "figures"
        self.work.mkdir()
        self.lab.mkdir(parents=True)
        shutil.copytree(LAB / "runfiles", self.lab / "runfiles")
        shutil.copy2(LAB / "ladder.yaml", self.lab)
        for name in SCRIPTS:
            text = (LAB / name).read_text() if name in self.REAL else STEP
            (self.lab / name).write_text(text)
        for box in BOXES:
            simulation = self.root / "simulations" / box
            simulation.mkdir(parents=True)
            shutil.copy2(REPO / "simulations" / box / "simulation_info.yaml", simulation)
            trees = self.base / f"trees-{box}"
            trees.mkdir()
            (simulation / "snapshots").symlink_to(trees)
            for package in ("sage16", "sage26"):
                source = REPO / "models" / package / "input" / f"{package}_{box}.yaml"
                target = self.root / "models" / package / "input"
                target.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, target)
        for number in range(8):
            (self.base / f"trees-{MINI}" / f"trees_063.{number}").write_bytes(b"tree")
        standin = test_drive.STANDIN.replace("{python}", sys.executable)
        whole_box = standin.replace('grab("last_file", 1)', 'grab("last_file", 7)')
        self.assertNotEqual(standin, whole_box)
        (self.root / "standin").write_text(whole_box)
        (self.root / "standin").chmod(0o755)
        (self.root / "Makefile").write_text(MAKEFILE)
        (self.root / "source.c").write_text("int main;\n")
        (self.root / ".gitignore").write_text(IGNORE)
        self.git("init", "-q")
        self.commit_all()
        self.set_steps({})
        (self.root / "standin.json").write_text("{}")

    # ---- the stand-in repository ----------------------------------------------------------

    def git(self, *arguments: str) -> str:
        identity = ["-c", "user.name=t", "-c", "user.email=t@example.org", *QUIET_GIT]
        return subprocess.run(
            ["git", *identity, *arguments],
            cwd=self.root,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    def commit_all(self) -> str:
        self.git("add", ".")
        self.git("commit", "-q", "-m", "stand-in")
        return self.git("rev-parse", "HEAD")

    def set_steps(self, rules: dict[str, dict[str, Any]]) -> None:
        (self.root / "steps.json").write_text(json.dumps(rules))

    def install(self, pair: str, /, **changes: Any) -> Path:
        """Put a build of `pair` in the work directory, as made from the present commit."""
        package, box = pair.split(":")
        directory = self.work / "builds" / f"{package}-{box}"
        directory.mkdir(parents=True, exist_ok=True)
        executable = directory / "mimic"
        executable.write_text(f"the executable of {pair}")
        record = {
            "pair": pair,
            "package": package,
            "box": box,
            "source_commit": self.git("rev-parse", "HEAD"),
            "tracked_files_modified": False,
            "exit_status": 0,
            "executable_sha256": drive.sha256_file(executable),
            "toolchain": drive.present_toolchain(self.root, package, box),
            **changes,
        }
        drive.write_json_atomic(directory / "build.json", record)
        return directory

    def add_run(self, label: str, **changes: Any) -> Path:
        """Put a complete run in the work directory, made by the pair's installed build."""
        box, name = label.split("/")
        package = name.removeprefix("shipped-").split("-")[0]
        build = drive.read_record(self.work / "builds" / f"{package}-{box}" / "build.json") or {}
        directory = self.work / "runs" / label
        directory.mkdir(parents=True)
        record = {
            "name": name,
            "box": box,
            "package": package,
            "state": "complete",
            "run_file_sha256": drive.sha256_file(LAB / "runfiles" / f"{label}.yaml"),
            "executable_sha256": build.get("executable_sha256"),
            "wall_seconds": 1.5,
            "peak_memory_gb": 0.25,
            "concurrent_at_start": 0,
            "concurrent_max": 0,
            **changes,
        }
        drive.write_json_atomic(directory / "run.json", record)
        return directory

    def install_mini(self) -> None:
        for package in ("sage16", "sage26"):
            self.install(f"{package}:{MINI}")

    # ---- the command ----------------------------------------------------------------------

    def command(self, *options: str) -> list[str]:
        return [
            *(sys.executable, str(LAB / "ladder.py"), "--root", str(self.root), "all"),
            *("--work", str(self.work), "--product", str(self.product)),
            *("--figures", str(self.figures), *options),
        ]

    def ladder(self, *options: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(self.command(*options), capture_output=True, text=True, timeout=120)

    def mini(self, *options: str) -> subprocess.CompletedProcess[str]:
        return self.ladder("--box", MINI, *options)

    def calls(self) -> list[str]:
        path = self.root / "calls"
        lines = path.read_text().splitlines() if path.exists() else []
        return [json.loads(line)["words"] for line in lines]

    def printed(self, done: subprocess.CompletedProcess[str]) -> list[str]:
        """List the commands a dry run printed, from the script's name on."""
        commands = []
        for line in done.stdout.splitlines():
            if not line.startswith("#"):
                python, script, *arguments = shlex.split(line)
                self.assertEqual(python, sys.executable)
                commands.append(" ".join([script.removeprefix(f"{LAB_REL}/"), *arguments]))
        return commands

    def verdicts(self) -> list[dict[str, Any]]:
        return json.loads((self.work / "checks.json").read_text())["checks"]

    # ---- what the command should call -----------------------------------------------------

    def runfile_checks(self, *boxes: str) -> list[str]:
        expected = []
        for box in boxes:
            expected += [
                f"checks.py {check} {package} {box}"
                for package in ("sage16", "sage26")
                for check in ("last-rung-is-shipped", "one-group-apart")
            ]
            if self.join_control:
                expected.append(f"checks.py join-control {box}")
        return expected

    def run_checks(self, box: str) -> list[str]:
        runs = f"{RUNS_REL}/{box}"
        controls = CONTROLS if box == MINI else ["", ""]
        names = [*SAGE16, *controls[:1], *SAGE26, *controls[1:]]
        names.append(self.join_control or "")
        expected = [f"checks.py verify-run {runs}/{name}" for name in names if name]
        expected.append(f"checks.py no-stellar-mass {runs}/sage16-00-empty")
        if box == MINI:
            for last, control in zip((SAGE16[-1], SAGE26[-1]), CONTROLS, strict=True):
                outputs = f"{runs}/{last}/output {runs}/{control}/output"
                expected.append(f"checks.py same-content {outputs} --control")
        return expected

    def expected_calls(self, *boxes: str, jobs: int = 1) -> dict[str, list[str]]:
        pairs = [f"--pair {package}:{box}" for box in boxes for package in ("sage16", "sage26")]
        out = f"--out {self.product} --jobs {jobs}"
        return {
            "generate": ["generate.py"],
            "check-runfiles": self.runfile_checks(*boxes),
            "link": [f"drive.py link --work {self.work}"],
            "build": [f"drive.py build {' '.join(pairs)}"],
            "run": [f"drive.py run --box {box} --jobs {jobs}" for box in boxes],
            "check-runs": [check for box in boxes for check in self.run_checks(box)],
            "reduce": [f"reduce.py all --runs {RUNS_REL} {out}"],
            "draw": [f"plot.py --product {self.product} --figures {self.figures}"],
        }


def flat(expected: dict[str, list[str]], until: str | None = None) -> list[str]:
    """List the calls of the steps up to and including `until`."""
    calls: list[str] = []
    for name in STEPS:
        calls += expected[name]
        if name == until:
            break
    return calls


# ---------------------------------------------------------------------------------------------
# The steps
# ---------------------------------------------------------------------------------------------


class StepTests(Rig):
    def test_the_steps_are_called_in_order_for_one_box(self) -> None:
        done = self.mini("--jobs", "3")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.calls(), flat(self.expected_calls(MINI, jobs=3)))
        headings = re.findall(r"^== step (\d) of 8, ([a-z-]+)", done.stdout, re.M)
        self.assertEqual(headings, [(str(n), name) for n, name in enumerate(STEPS, 1)])

    def test_every_box_is_the_default(self) -> None:
        done = self.ladder()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.calls(), flat(self.expected_calls(*BOXES)))

    def test_boxes_are_named_together_or_one_by_one_and_taken_in_ladder_order(self) -> None:
        expected = flat(self.expected_calls(MINI, "mini-uchuu"))
        for options in (
            ("--box", "mini-uchuu", MINI),
            ("--box", "mini-uchuu", "--box", MINI, "--box", MINI),
        ):
            done = self.ladder(*options, "--dry-run")
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertEqual(self.printed(done), expected, options)

    def test_every_command_has_the_same_interpreter_and_starts_at_the_root(self) -> None:
        self.mini()
        lines = [json.loads(line) for line in (self.root / "calls").read_text().splitlines()]
        self.assertEqual({line["python"] for line in lines}, {sys.executable})
        self.assertEqual({line["cwd"] for line in lines}, {str(self.root)})

    def test_output_is_shown_as_it_comes(self) -> None:
        go = self.base / "go"
        self.set_steps({"generate.py": {"say": "half way", "wait": str(go)}})
        process = subprocess.Popen(
            self.command("--box", MINI), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
        )
        self.addCleanup(process.kill)
        assert process.stdout is not None
        seen = [process.stdout.readline() for _ in range(3)]
        self.assertFalse(go.exists())
        self.assertIn("step 1 of 8, generate", seen[0])
        self.assertIn("generate.py", seen[1])
        self.assertEqual(seen[2], "half way\n")
        go.touch()
        process.communicate(timeout=60)
        self.assertEqual(process.returncode, 0)

    def test_a_step_that_fails_stops_the_command_and_is_named(self) -> None:
        expected = self.expected_calls(MINI)
        for step, rule, status in (
            ("generate", "generate.py", 1),
            ("generate", "generate.py", 2),
            ("link", "drive.py link", 2),
            ("build", "drive.py build", 2),
            ("run", "drive.py run", 1),
            ("reduce", "reduce.py", 3),
            ("draw", "plot.py", 4),
        ):
            with self.subTest(step=step, status=status):
                (self.root / "calls").unlink(missing_ok=True)
                self.set_steps({rule: {"exit": status}})
                done = self.mini()
                self.assertEqual(done.returncode, status)
                self.assertEqual(self.calls(), flat(expected, until=step))
                number = STEPS.index(step) + 1
                self.assertIn(f"stopped at step {number} of 8, {step}: ", done.stderr)
                self.assertNotIn("refused:", done.stderr, "a step's own status 2 is no refusal")

    def test_a_box_whose_runs_fail_stops_the_next_box(self) -> None:
        self.set_steps({f"drive.py run --box {MINI}": {"exit": 1}})
        self.assertEqual(self.ladder().returncode, 1)
        self.assertEqual(self.calls()[-1], f"drive.py run --box {MINI} --jobs 1")


class CheckStepTests(Rig):
    BAD = {
        "a fail": ({"verdict": "fail"}, "fail"),
        "an error": ({"verdict": "error"}, "error"),
        "a refused argument": ({"exit": 64}, "error"),
        "a crash with the status of a fail": ({"exit": 1}, "error"),
        "nothing printed and exit 0": ({"exit": 0}, "error"),
        "a pass with the status of a fail": ({"verdict": "pass", "status": 1}, "error"),
        "a fail with the status of a pass": ({"verdict": "fail", "status": 0}, "error"),
    }

    def check_stops(self, step: str, bad: str, before: int) -> None:
        """Show that one bad check in `step` is recorded, does not stop the others, and stops all.

        Args:
            step: The check step.
            bad: The check that does not pass.
            before: How many verdicts the earlier check step left.
        """
        expected = self.expected_calls(MINI)
        position = before + expected[step].index(bad)
        for fault, (rule, verdict) in self.BAD.items():
            with self.subTest(step=step, fault=fault):
                (self.root / "calls").unlink(missing_ok=True)
                (self.work / "checks.json").write_text("an earlier one")
                self.set_steps({bad: rule})
                done = self.mini()
                self.assertEqual(done.returncode, 1)
                self.assertEqual(self.calls(), flat(expected, until=step))
                self.assertIn(f", {step}: 1 of {len(expected[step])} checks", done.stderr)
                found = [result["verdict"] for result in self.verdicts()]
                wanted = ["pass"] * (before + len(expected[step]))
                wanted[position] = verdict
                self.assertEqual(found, wanted)
                self.assertTrue(self.verdicts()[position]["reasons"])
                self.assertIn(f"{verdict:5}  {bad.removeprefix('checks.py ')}\n", done.stdout)

    def test_a_run_file_check_that_does_not_pass(self) -> None:
        self.check_stops("check-runfiles", f"checks.py one-group-apart sage16 {MINI}", 0)

    def test_a_join_control_check_that_does_not_pass(self) -> None:
        self.check_stops("check-runfiles", f"checks.py join-control {MINI}", 0)

    def test_a_run_check_that_does_not_pass(self) -> None:
        self.check_stops("check-runs", f"checks.py verify-run {RUNS_REL}/{MINI}/{SAGE16[4]}", 5)

    def test_the_join_control_is_checked_on_every_box_named(self) -> None:
        for boxes in ((MINI,), BOXES):
            with self.subTest(boxes=boxes):
                done = self.ladder("--box", *boxes, "--dry-run")
                self.assertEqual(done.returncode, 0, done.stderr)
                printed = self.printed(done)
                for box in boxes:
                    last_package_check = f"checks.py one-group-apart sage26 {box}"
                    position = printed.index(last_package_check) + 1
                    self.assertEqual(printed[position], f"checks.py join-control {box}")
                    self.assertIn(f"checks.py verify-run {RUNS_REL}/{box}/{JOIN_CONTROL}", printed)
                self.assertEqual(
                    sum(command.startswith("checks.py join-control") for command in printed),
                    len(boxes),
                )

    def test_every_verdict_is_printed_and_kept_in_order(self) -> None:
        done = self.mini()
        expected = self.expected_calls(MINI)
        made = [
            call.removeprefix("checks.py ")
            for call in expected["check-runfiles"] + expected["check-runs"]
        ]
        lines = re.findall(r"^pass   (.*)$", done.stdout, re.M)
        self.assertEqual(lines, made)
        kept = [
            " ".join([result["check"].replace("_", "-"), *result["subject"]["arguments"]])
            for result in self.verdicts()
        ]
        self.assertEqual(kept, made)


class RealCheckTests(Rig):
    REAL = ("checks.py",)

    def test_a_run_file_without_a_run_directory_is_an_error(self) -> None:
        done = self.mini()
        self.assertEqual(done.returncode, 1)
        self.assertIn("stopped at step 6 of 8, check-runs: 24 of 24 checks", done.stderr)
        verdicts = self.verdicts()
        self.assertEqual([v["verdict"] for v in verdicts], ["pass"] * 5 + ["error"] * 24)
        self.assertEqual(verdicts[4]["check"], "join_control")
        self.assertEqual(verdicts[4]["subject"], {"box": MINI})
        self.assertEqual(
            {Path(v["subject"]["run_dir"]).name for v in verdicts if v["check"] == "verify_run"},
            set(MINI_RUNS),
        )


class EmptyRungTests(unittest.TestCase):
    """The empty rung's check is planned for the ladder's empty rung, not by its run file."""

    TEXT = "modules:\n  pre_timestep: {pre}\n  phases: {{}}\n  post_timestep: []\n"

    def texts(self, **pre: str) -> dict[str, str]:
        """Run files of every rung of the box, ``pre_timestep`` being as ``pre`` says or empty."""
        return {
            f"{MINI}/{name}": self.TEXT.format(pre=pre.get(name, "[]"))
            for name in (*SAGE16, *SAGE26)
        }

    def scheduled(self, texts: dict[str, str], empty_rung: str | None, boxes=(MINI,)) -> list[str]:
        checks = ladder.run_checks(LADDER, boxes, texts, empty_rung)
        return [
            check[1].removeprefix(f"{RUNS_REL}/")
            for check in checks
            if check[0] == "no-stellar-mass"
        ]

    def test_the_empty_rung_is_checked_whatever_its_run_file_holds(self) -> None:
        # The first rung's run file gains a module; the second one still has none.
        texts = self.texts(**{SAGE16[0]: "[{sage_apply_infall: process}]"})
        for empty_rung, wanted in (
            (SAGE16[0], [f"{MINI}/{SAGE16[0]}"]),
            (SAGE16[1], [f"{MINI}/{SAGE16[1]}"]),
            (None, []),
        ):
            with self.subTest(empty_rung=empty_rung):
                self.assertEqual(self.scheduled(texts, empty_rung), wanted)

    def test_a_rung_that_configures_no_module_is_not_thereby_the_empty_rung(self) -> None:
        self.assertEqual(self.scheduled(self.texts(), SAGE16[0]), [f"{MINI}/{SAGE16[0]}"])

    def test_the_check_is_planned_on_every_box_named_and_follows_its_run_files(self) -> None:
        texts = {
            f"{box}/{name}": self.TEXT.format(pre="[]")
            for box in BOXES
            for name in (SAGE16[0], SAGE26[0])
        }
        for boxes, wanted in (
            (BOXES, [f"{box}/{SAGE16[0]}" for box in BOXES]),
            (BOXES[1:], [f"{box}/{SAGE16[0]}" for box in BOXES[1:]]),
        ):
            with self.subTest(boxes=boxes):
                self.assertEqual(self.scheduled(texts, SAGE16[0], boxes), wanted)


# ---------------------------------------------------------------------------------------------
# Refusals
# ---------------------------------------------------------------------------------------------


class RefusalRig(Rig):
    def assert_refused(self, *messages: str, options: tuple[str, ...] = ("--box", MINI)) -> str:
        """Show that the command and its dry run both refuse, and that nothing is called."""
        for extra in ((), ("--dry-run",)):
            before = entries(self.base)
            done = self.ladder(*options, *extra)
            self.assertEqual(done.returncode, 2, done.stderr)
            for message in messages:
                self.assertIn(message, done.stderr)
            self.assertNotIn("Traceback", done.stderr)
            self.assertEqual(entries(self.base), before)
        return done.stderr


class RefusalTests(RefusalRig):
    def test_a_work_directory_that_does_not_exist(self) -> None:
        self.work.rmdir()
        self.assert_refused(f"--work {self.work} is not an existing directory", ladder.NEEDS)
        self.work.write_text("a file")
        self.assert_refused(f"--work {self.work} is not an existing directory")

    def test_a_link_that_points_elsewhere(self) -> None:
        other = self.base / "other"
        (self.lab / "work").symlink_to(other)
        self.assert_refused(f"points at {other}", "--replace", ladder.NEEDS)
        other.mkdir()
        self.assert_refused(f"points at {other}", "--replace", ladder.NEEDS)

    def test_a_link_that_points_at_the_work_directory_is_used(self) -> None:
        (self.lab / "work").symlink_to(self.work)
        self.assertEqual(self.mini().returncode, 0)
        self.assertNotIn(f"drive.py link --work {self.work}", self.calls())

    def test_something_else_in_the_place_of_the_link(self) -> None:
        (self.lab / "work").write_text("a file")
        self.assert_refused("is not a link", ladder.NEEDS)

    def test_a_product_directory_that_holds_tables(self) -> None:
        (self.product / "tables").mkdir(parents=True)
        self.assert_refused("already holds tables", ladder.CONTINUE)

    def test_a_figures_directory_that_is_not_empty(self) -> None:
        self.figures.mkdir()
        (self.figures / "a.pdf").touch()
        self.assert_refused(f"--figures {self.figures} is not empty", ladder.CONTINUE)

    def test_a_file_in_the_place_of_a_directory(self) -> None:
        self.product.touch()
        self.figures.touch()
        self.assert_refused("--product", "--figures", "is not a directory")

    def test_directories_that_are_there_and_empty_are_accepted(self) -> None:
        self.product.mkdir()
        self.figures.mkdir()
        self.assertEqual(self.mini("--dry-run").returncode, 0)

    def test_a_missing_snapshots_link_of_a_box_it_needs(self) -> None:
        link = self.root / "simulations" / "millennium" / "snapshots"
        link.unlink()
        self.assert_refused("simulations/millennium/snapshots is missing", ladder.NEEDS, options=())
        self.assertEqual(self.mini("--dry-run").returncode, 0, "a box not named is not needed")
        link.symlink_to(self.base / "nowhere")
        self.assert_refused("simulations/millennium/snapshots is missing", options=())

    def test_an_interpreter_without_a_module(self) -> None:
        for module, package in (
            ("yaml", "PyYAML"),
            ("numpy", "numpy"),
            ("h5py", "h5py"),
            ("matplotlib", "matplotlib"),
        ):
            for extra in ([], ["--dry-run"]):
                script, *arguments = self.command("--box", MINI, *extra)[1:]
                code = (
                    f"import runpy, sys; sys.modules[{module!r}] = None; "
                    f"sys.argv = {[script, *arguments]!r}; "
                    f"runpy.run_path({script!r}, run_name='__main__')"
                )
                done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
                self.assertEqual(done.returncode, 2, done.stderr)
                self.assertIn(f"has no module {module}: ", done.stderr)
                self.assertIn(f"pip install {package}`", done.stderr)
                self.assertIn(ladder.NEEDS, done.stderr)
                self.assertNotIn("Traceback", done.stderr)
                self.assertEqual(self.calls(), [])

    def test_an_unknown_box(self) -> None:
        self.assert_refused("no box named ['nowhere']", options=("--box", "nowhere"))

    def test_a_ladder_that_does_not_fit_the_shipped_run_files(self) -> None:
        path = self.root / "models" / "sage16" / "input" / f"sage16_{MINI}.yaml"
        path.write_text(path.read_text().replace("SfrEfficiency", "Renamed"))
        self.assert_refused("the run files cannot be worked out", "SfrEfficiency")

    def test_a_file_among_the_run_files_that_the_generator_would_not_write(self) -> None:
        (self.lab / "runfiles" / MINI / "mine.yaml").touch()
        (self.lab / "runfiles" / "millennium" / "notes.txt").touch()
        stderr = self.assert_refused(
            f"{LAB_REL}/runfiles/{MINI}/mine.yaml",
            f"{LAB_REL}/runfiles/millennium/notes.txt",
            "archive/",
            ladder.EXTRA_FILE,
        )
        self.assertEqual(stderr.count("refused: "), 2)
        self.assertNotIn("warning", stderr, "an extra file is not one generate.py will modify")

    def test_a_missing_or_differing_run_file_is_no_refusal(self) -> None:
        (self.lab / "runfiles" / MINI / f"{SAGE16[1]}.yaml").unlink()
        (self.lab / "runfiles" / MINI / f"{SAGE16[2]}.yaml").write_text("out of date")
        done = self.mini("--dry-run")
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_jobs_below_one(self) -> None:
        done = self.mini("--jobs", "0")
        self.assertEqual(done.returncode, 2)
        self.assertIn("--jobs", done.stderr)

    def test_a_dry_run_reports_every_refusal_and_then_the_commands(self) -> None:
        self.install_mini()
        failed = self.add_run(f"{MINI}/{SAGE16[2]}", state="failed")
        (self.root / "simulations" / MINI / "snapshots").unlink()
        (self.product / "tables").mkdir(parents=True)
        self.figures.mkdir()
        (self.figures / "a.pdf").touch()
        stderr = self.assert_refused(
            "already holds tables", "is not empty", "snapshots is missing", f"{failed} is failed"
        )
        self.assertEqual(stderr.count("refused: "), 4)
        done = self.mini("--dry-run")
        expected = self.expected_calls(MINI)
        expected["build"] = []
        self.assertEqual(self.printed(done), flat(expected))


class ExtraFileTests(unittest.TestCase):
    def test_only_a_file_the_generator_would_not_write_is_refused(self) -> None:
        files = {f"{MINI}/a.yaml": "a\n", f"{MINI}/b.yaml": "b\n"}
        for present, extras in (
            ([f"{MINI}/a.yaml", f"{MINI}/b.yaml"], []),
            ([f"{MINI}/a.yaml"], []),  # a missing run file is written, not refused
            ([f"{MINI}/a.yaml", f"{MINI}/b.yaml", f"{MINI}/c.yaml"], [f"{MINI}/c.yaml"]),
        ):
            with self.subTest(present=present), tempfile.TemporaryDirectory() as tmp:
                runfiles = Path(tmp)
                for rel in present:
                    (runfiles / rel).parent.mkdir(parents=True, exist_ok=True)
                    (runfiles / rel).write_text("out of date\n")  # a differing file is no extra
                refusals = ladder.extra_file_refusals(files, runfiles)
                self.assertEqual(
                    [refusal.split(" is not a run file")[0] for refusal in refusals],
                    [f"{LAB_REL}/runfiles/{rel}" for rel in extras],
                )


# ---------------------------------------------------------------------------------------------
# A ladder that is not the committed one
# ---------------------------------------------------------------------------------------------


class ChangedLadderTests(RefusalRig):
    """What the command does when the ladder file of the repository it is given has been changed."""

    REAL = ("generate.py", "checks.py")
    NEW = "sage26-02-bulge"

    def split_a_group(self) -> None:
        """Split a switch group of the stand-in repository's ladder into two rungs of one switch.

        The group is hand-written: the stand-in ladder gains the classic switch ``BulgeSizeOn``,
        restored with ``CGMrecipeOn`` by ``sage26-02-cgm``, and that rung is then split in two.
        """
        path = self.lab / "ladder.yaml"
        text = path.read_text()
        switch = "      CGMrecipeOn: 0\n"
        rung = "      - name: sage26-02-cgm\n        restore: [CGMrecipeOn]\n"
        group = "      - name: sage26-02-cgm\n        restore: [CGMrecipeOn, BulgeSizeOn]\n"
        split = (
            "      - name: sage26-02-cgm\n        restore: [CGMrecipeOn]\n\n"
            f"      - name: {self.NEW}\n        restore: [BulgeSizeOn]\n"
        )
        for old in (switch, rung):
            self.assertEqual(text.count(old), 1, old)
        text = text.replace(switch, switch + "      BulgeSizeOn: 0\n").replace(rung, group)
        path.write_text(text.replace(group, split))

    def test_a_rung_split_from_a_group_is_generated_checked_and_planned(self) -> None:
        self.split_a_group()
        runs = f"{RUNS_REL}/{MINI}"
        done = self.mini("--dry-run")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertNotIn("refused", done.stderr)
        self.assertIn(f"checks.py verify-run {runs}/{self.NEW}", self.printed(done))
        self.assertIn(f"0 of {len(MINI_RUNS) + 1} on {MINI}", done.stdout)

        # The real generator and the real run-file verdicts; the steps after them are stand-ins,
        # and the run checks then find no run to verify.
        done = self.mini()
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertIn("stopped at step 6 of 8, check-runs", done.stderr)
        self.assertTrue((self.lab / "runfiles" / MINI / f"{self.NEW}.yaml").is_file())
        verdicts = self.verdicts()
        made = [(v["check"], v["subject"].get("arguments") or v["subject"]) for v in verdicts[:4]]
        self.assertEqual([v["verdict"] for v in verdicts[:4]], ["pass"] * 4, made)
        self.assertIn(
            "one_group_apart", [v["check"] for v in verdicts[:4] if "sage26" in json.dumps(v)]
        )
        checked = [
            Path(v["subject"]["run_dir"]).name for v in verdicts if v["check"] == "verify_run"
        ]
        self.assertIn(self.NEW, checked)

    def test_a_rung_that_adds_nothing_fails_the_real_check(self) -> None:
        path = self.lab / "ladder.yaml"
        path.write_text(
            path.read_text().rstrip("\n")
            + "\n\n      - name: sage26-08-extra\n        restore: []\n"
        )
        done = self.mini()
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertIn("stopped at step 2 of 8, check-runfiles", done.stderr)
        failed = [v for v in self.verdicts() if v["verdict"] != "pass"]
        self.assertEqual([v["check"] for v in failed], ["one_group_apart"], failed)
        self.assertIn("sage26-08-extra", json.dumps(failed[0]))

    def remove_the_join_control(self) -> None:
        """Take ``join_control`` out of the stand-in ladder, and its run files out of runfiles/."""
        path = self.lab / "ladder.yaml"
        text = path.read_text()
        start = text.index("join_control:\n")
        end = text.index("\npackages:\n", start)
        path.write_text(text[:start] + text[end + 1 :])
        self.assertNotIn("join_control", yaml.safe_load(path.read_text()))
        for box in BOXES:
            aside = self.root / "archive" / box
            aside.mkdir(parents=True)
            (self.lab / "runfiles" / box / f"{JOIN_CONTROL}.yaml").rename(
                aside / f"{JOIN_CONTROL}.yaml"
            )
        self.join_control = None

    def test_omitting_join_control_excludes_it_from_run_files_checks_and_grid(self) -> None:
        self.remove_the_join_control()
        done = self.mini("--dry-run")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.printed(done), flat(self.expected_calls(MINI)))
        self.assertIn(f"0 of {len(MINI_RUNS) - 1} on {MINI}", done.stdout)
        self.assertNotIn(JOIN_CONTROL, done.stdout)

        # The real generator writes no join control and finds no extra file; the real run-file
        # verdicts pass; the run checks are those of every rung and shipped control alone.
        done = self.mini()
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertIn("stopped at step 6 of 8, check-runs: 23 of 23 checks", done.stderr)
        self.assertEqual(
            sorted(path.name for path in (self.lab / "runfiles" / MINI).iterdir()),
            sorted(f"{name}.yaml" for name in MINI_RUNS if name != JOIN_CONTROL),
        )
        verdicts = self.verdicts()
        self.assertEqual([v["verdict"] for v in verdicts], ["pass"] * 4 + ["error"] * 23)
        self.assertEqual(
            {Path(v["subject"]["run_dir"]).name for v in verdicts if v["check"] == "verify_run"},
            {*SAGE16, *SAGE26, *CONTROLS},
        )

        # The reducer places the same rungs as for the ladder with a join control, and no control.
        without = reduce.grid_of(generate.load_ladder(self.lab / "ladder.yaml"))
        with_control = reduce.grid_of(generate.load_ladder(LAB / "ladder.yaml"))
        self.assertIsNone(without.join_control)
        self.assertEqual(with_control.join_control, JOIN_CONTROL)
        self.assertEqual(without, dataclasses.replace(with_control, join_control=None))
        self.assertEqual(without.runs, with_control.rungs)

    def test_a_package_the_reducer_does_not_know_is_refused_before_the_first_step(self) -> None:
        # A copy of sage26 under another name: the run files can be made, and no table can.
        path = self.lab / "ladder.yaml"
        path.write_text(path.read_text().replace("sage26", "sage27"))
        for box in BOXES:
            source = self.root / "models" / "sage26" / "input" / f"sage26_{box}.yaml"
            target = self.root / "models" / "sage27" / "input"
            target.mkdir(parents=True, exist_ok=True)
            (target / f"sage27_{box}.yaml").write_text(
                source.read_text().replace("sage26", "sage27")
            )
        stderr = self.assert_refused("the reducer cannot place the ladder's runs", "sage27")
        self.assertNotIn("the run files cannot be worked out", stderr)
        self.assertEqual(self.calls(), [])


# ---------------------------------------------------------------------------------------------
# Runs already there
# ---------------------------------------------------------------------------------------------


class ExistingRunTests(RefusalRig):
    """Runs in the work directory, looked at with no work link present."""

    LABEL = f"{MINI}/{SAGE16[5]}"

    def setUp(self) -> None:
        super().setUp()
        self.install_mini()
        self.assertFalse(os.path.lexists(self.lab / "work"))

    def test_a_complete_run_of_the_present_run_file_and_build_is_accepted(self) -> None:
        for name in (SAGE16[5], SAGE26[0], CONTROLS[1]):
            self.add_run(f"{MINI}/{name}")
        done = self.mini("--dry-run")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn(f"3 of {len(MINI_RUNS)} on {MINI}", done.stdout)

    def test_a_run_the_driver_would_refuse(self) -> None:
        for message, changes in (
            ("is failed", {"state": "failed"}),
            ("is running", {"state": "running"}),
            ("is unreadable", {"state": "odd"}),
            ("another run file", {"run_file_sha256": "0" * 64}),
            ("another executable", {"executable_sha256": "0" * 64}),
        ):
            with self.subTest(message):
                directory = self.add_run(self.LABEL, **changes)
                stderr = self.assert_refused(
                    str(directory), message, "archive/", ladder.CLEAR_RUN, ladder.README
                )
                self.assertEqual(stderr.count("refused: "), 1)
                shutil.rmtree(directory)

    def test_a_directory_without_a_record(self) -> None:
        directory = self.work / "runs" / self.LABEL
        directory.mkdir(parents=True)
        self.assert_refused(f"{directory} is unreadable")

    def test_every_such_run_is_named(self) -> None:
        bad = [self.add_run(f"{MINI}/{name}", state="failed") for name in SAGE16[3:6]]
        self.assert_refused(*map(str, bad))

    def test_a_run_of_a_box_not_named_that_the_reducer_would_refuse(self) -> None:
        bad = {
            self.add_run(f"millennium/{SAGE16[5]}", state="failed"): "failed",
            self.add_run(f"millennium/{SAGE16[6]}", state="running"): "running",
            self.add_run(f"mini-uchuu/{SAGE16[5]}", state="odd"): "unreadable",
        }
        empty = self.work / "runs" / "mini-uchuu" / SAGE16[7]
        empty.mkdir()
        bad[empty] = "unreadable"
        said = {"failed": "state is 'failed'", "running": "state is 'running'"}
        stderr = self.assert_refused(
            *(
                f"the reducer refuses the product with the run directory {path}, so move it to "
                "archive/"
                for path in bad
            ),
            *said.values(),
            "state is 'odd'",
            f"{empty / 'run.json'}: cannot be read",
            ladder.CLEAR_RUN,
        )
        self.assertEqual(stderr.count("refused: "), len(bad))
        self.assertNotIn("warning", stderr)

    def test_a_box_not_named_is_read_as_the_reducer_reads_it(self) -> None:
        # A link to no directory, and a complete record that the reducer cannot read, are refused;
        # a failed control is passed over, as the reducer passes it over.
        lost = self.work / "runs" / "millennium" / SAGE16[5]
        lost.parent.mkdir(parents=True)
        lost.symlink_to(self.base / "an-unmounted-disk")
        malformed = self.add_run(f"millennium/{SAGE16[6]}")
        record = drive.read_record(malformed / "run.json") or {}
        del record["wall_seconds"]
        drive.write_json_atomic(malformed / "run.json", record)
        control = self.work / "runs" / "millennium" / CONTROLS[0]
        control.mkdir()
        drive.write_json_atomic(control / "run.json", {"state": "failed"})
        stderr = self.assert_refused(
            f"{lost} is a link to no directory, and the reducer refuses the product",
            f"{malformed / 'run.json'}: lacks wall_seconds",
            ladder.CLEAR_RUN,
        )
        self.assertEqual(stderr.count("refused: "), 2)
        self.assertNotIn(str(control), stderr)

    def test_complete_runs_of_boxes_not_named_are_warned_of_and_not_judged(self) -> None:
        for box in ("millennium", "mini-uchuu"):
            self.add_run(f"{box}/{SAGE16[5]}", run_file_sha256="0" * 64, executable_sha256="0" * 64)
        (self.work / "runs" / "millennium" / "a-file").touch()
        done = self.mini("--dry-run")
        self.assertEqual(done.returncode, 0, done.stderr)
        warnings = [line for line in done.stderr.splitlines() if line.startswith("warning: ")]
        self.assertEqual(len(warnings), 1, done.stderr)
        self.assertIn(f": millennium/{SAGE16[5]}, mini-uchuu/{SAGE16[5]}. ", warnings[0])
        self.assertIn("unchecked", warnings[0])
        self.assertIn("name its box too", warnings[0])
        self.assertEqual(self.printed(done), flat({**self.expected_calls(MINI), "build": []}))
        self.assertEqual(self.mini().returncode, 0)
        self.assertEqual(len(self.verdicts()), 5 + 24, "the set of checks is that of the box named")

    def add_stray(self, state: str) -> Path:
        """Put a run directory that no run file has the name of beside the runs of a box."""
        stray = self.work / "runs" / MINI / "sage16-99-stray"
        stray.mkdir(parents=True)
        drive.write_json_atomic(stray / "run.json", {"state": state})
        return stray

    def test_a_stray_directory_of_a_box_named_that_is_not_complete(self) -> None:
        stray = self.add_stray("failed")
        stderr = self.assert_refused(
            f"the run directory {stray} is failed, of no run of the ladder (a rung or the join "
            "control), and the reducer refuses the product: move it to archive/",
            ladder.CLEAR_RUN,
        )
        self.assertEqual(stderr.count("refused: "), 1)

    def test_a_complete_directory_of_an_unrecognised_run_is_refused_on_any_box(self) -> None:
        self.add_run(f"{MINI}/{SAGE16[5]}")
        strays = [self.add_stray("complete")]
        other = self.work / "runs" / "millennium" / "sage16-99-renamed"
        other.mkdir(parents=True)
        drive.write_json_atomic(other / "run.json", {"state": "complete"})
        strays.append(other)
        stderr = self.assert_refused(
            f"the run directory {strays[0]} is complete, of no run of the ladder (a rung or the "
            "join control), and the reducer refuses the product: move it to archive/",
            "millennium/sage16-99-renamed is not a run of the ladder (a rung or the join control) "
            f"on one of the boxes: the reducer refuses the product with the run directory {other}",
            ladder.CLEAR_RUN,
        )
        self.assertEqual(stderr.count("refused: "), 2)
        self.assertNotIn("warning", stderr, "a refused directory is not also warned of")

    def test_a_complete_join_control_of_a_box_not_named_is_accepted_as_by_the_reducer(
        self,
    ) -> None:
        self.add_run(f"millennium/{JOIN_CONTROL}")
        done = self.mini("--dry-run")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertNotIn("refused", done.stderr)
        warnings = [line for line in done.stderr.splitlines() if line.startswith("warning: ")]
        self.assertEqual(len(warnings), 1, done.stderr)
        self.assertIn(f": millennium/{JOIN_CONTROL}. ", warnings[0])

    def test_a_directory_named_like_the_join_control_is_refused_on_any_box(self) -> None:
        strays = []
        for box in (MINI, "millennium"):
            stray = self.work / "runs" / box / f"{JOIN_CONTROL}-old"
            stray.mkdir(parents=True)
            drive.write_json_atomic(stray / "run.json", {"state": "complete"})
            strays.append(stray)
        stderr = self.assert_refused(
            f"the run directory {strays[0]} is complete, of no run of the ladder (a rung or the "
            "join control), and the reducer refuses the product: move it to archive/",
            f"millennium/{JOIN_CONTROL}-old is not a run of the ladder (a rung or the join "
            "control) on one of the boxes: the reducer refuses the product with the run directory "
            f"{strays[1]}",
        )
        self.assertEqual(stderr.count("refused: "), 2)

    def test_the_join_control_is_a_run_of_the_grid_in_a_box_named(self) -> None:
        # Its run file plans it in a box named; unplanned, it is accepted as a run of the grid
        # when the ladder has a join control and refused when it has none.
        self.add_run(f"{MINI}/{JOIN_CONTROL}")
        context = ladder.WorkContext(self.root, self.work)
        grid = reduce.grid_of(generate.load_ladder(LAB / "ladder.yaml"))
        found = ladder.inspect_other_runs(context, [], [MINI], grid)
        self.assertEqual(found, ([], [f"{MINI}/{JOIN_CONTROL}"]))
        no_control = dataclasses.replace(grid, join_control=None)
        refusals, complete = ladder.inspect_other_runs(context, [], [MINI], no_control)
        self.assertEqual(complete, [])
        self.assertEqual(len(refusals), 1)
        self.assertIn("complete, of no run of the ladder (a rung or the join control)", refusals[0])

    def test_a_complete_shipped_control_of_a_box_named_is_not_warned_of(self) -> None:
        # Millennium declares no shipped controls, so its run files plan none, and the reducer
        # passes over a shipped-* directory; an unplanned complete rung is still listed.
        control = self.work / "runs" / "millennium" / CONTROLS[0]
        control.mkdir(parents=True)
        drive.write_json_atomic(control / "run.json", {"state": "complete"})
        self.add_run(f"millennium/{SAGE16[5]}")
        context = ladder.WorkContext(self.root, self.work)
        grid = reduce.grid_of(generate.load_ladder(LAB / "ladder.yaml"))
        found = ladder.inspect_other_runs(context, [], ["millennium"], grid)
        self.assertEqual(found, ([], [f"millennium/{SAGE16[5]}"]))

    def test_a_directory_of_no_box_is_refused(self) -> None:
        nowhere = self.work / "runs" / "nowhere"
        (nowhere / SAGE16[5]).mkdir(parents=True)
        stderr = self.assert_refused(
            f"the directory {nowhere} is no box of the ladder, and the reducer refuses the product",
            ladder.CLEAR_RUN,
        )
        self.assertEqual(stderr.count("refused: "), 1)

    def test_runs_of_the_boxes_named_alone_bring_no_warning(self) -> None:
        self.add_run(f"{MINI}/{SAGE16[5]}")
        self.assertNotIn("warning", self.mini("--dry-run").stderr)

    def test_the_digest_is_that_of_what_the_generator_would_write(self) -> None:
        path = self.lab / "runfiles" / f"{self.LABEL}.yaml"
        path.write_text(path.read_text() + "# out of date\n")
        stale = path.read_bytes()
        directory = self.add_run(self.LABEL, run_file_sha256=drive.sha256_file(path))
        self.assert_refused(f"{directory} is complete, but of another run file")
        self.assertEqual(path.read_bytes(), stale)
        shutil.rmtree(directory)
        self.add_run(self.LABEL)
        self.assertEqual(self.mini("--dry-run").returncode, 0)


# ---------------------------------------------------------------------------------------------
# Builds already there
# ---------------------------------------------------------------------------------------------


class BuildTests(Rig):
    PAIR = f"sage16:{MINI}"

    def builds(self) -> list[str]:
        """List the build commands of a dry run that nothing stops."""
        done = self.mini("--dry-run")
        self.assertEqual(done.returncode, 0, done.stderr)
        return [call for call in self.printed(done) if call.startswith("drive.py build")]

    def assert_needed(self, reason: str) -> None:
        """Show that the one pair is built, and why; and that a complete run of it stops all."""
        self.assertEqual(self.builds(), [f"drive.py build --pair {self.PAIR}"], reason)
        self.assertIn(reason, self.mini("--dry-run").stdout)
        self.assertNotIn(reason, self.mini("--dry-run").stderr)
        run = self.add_run(f"{MINI}/{SAGE16[1]}")
        other = self.add_run(f"{MINI}/{SAGE26[1]}")
        for options in ((), ("--dry-run",)):
            done = self.mini(*options)
            self.assertEqual(done.returncode, 2)
            self.assertIn(f"{self.PAIR} needs building ({reason}", done.stderr)
            self.assertIn("archive/", done.stderr)
            self.assertIn(ladder.CLEAR_RUN, done.stderr)
            self.assertIn(str(run), done.stderr)
            self.assertNotIn(str(other), done.stderr)
        self.assertEqual(self.calls(), [])
        shutil.rmtree(self.work / "runs")

    def test_kept_builds_are_not_built(self) -> None:
        self.install_mini()
        self.assertEqual(self.builds(), [])
        self.assertEqual(self.mini().returncode, 0)
        self.assertFalse([call for call in self.calls() if call.startswith("drive.py build")])

    def test_exactly_the_pairs_that_need_it_are_built(self) -> None:
        self.install(f"sage26:{MINI}")
        self.assertEqual(self.mini().returncode, 0)
        self.assertEqual(
            [call for call in self.calls() if call.startswith("drive.py build")],
            [f"drive.py build --pair {self.PAIR}"],
        )

    def test_a_record_that_does_not_show_a_good_build(self) -> None:
        self.install_mini()
        for reason, changes in (
            ("its build record shows exit status 2", {"exit_status": 2}),
            (
                "its build record shows a modified tracked file, and such a build is never kept: "
                "commit first",
                {"tracked_files_modified": True},
            ),
            ("its executable does not have the SHA-256", {"executable_sha256": "0" * 64}),
            ("its build record is that of 'sage26:x'", {"pair": "sage26:x"}),
            ("git cannot compare the source", {"source_commit": "0" * 40}),
            ("git cannot compare the source", {"source_commit": "--stat"}),
            ("git cannot compare the source", {"source_commit": None}),
        ):
            with self.subTest(reason=reason, changes=changes):
                self.install(self.PAIR, **changes)
                self.assert_needed(reason)

    def test_files_that_are_missing_or_unreadable(self) -> None:
        self.install_mini()
        directory = self.install(self.PAIR)
        (directory / "mimic").unlink()
        self.assert_needed("its executable is missing")
        self.install(self.PAIR)
        (directory / "build.json").write_text("{")
        self.assert_needed("there is no readable build record")

    def test_source_changed_since_the_build(self) -> None:
        self.install_mini()
        source = self.root / "source.c"
        original = source.read_text()
        both = [f"drive.py build --pair {self.PAIR} --pair sage26:{MINI}"]
        source.write_text("int changed;\n")
        self.assertEqual(self.builds(), both, "a change not committed")
        self.commit_all()
        self.assertEqual(self.builds(), both, "a change committed")
        self.install(f"sage26:{MINI}")
        self.assert_needed("the source has changed since it was built from")
        source.write_text(original)
        self.commit_all()
        self.install(f"sage26:{MINI}")
        self.assertEqual(self.builds(), [], "another commit of the same source")

    def test_a_change_to_the_experiment_alone_keeps_a_build(self) -> None:
        self.install_mini()
        (self.lab / "plot.py").write_text(STEP + "# changed\n")
        self.assertEqual(self.builds(), [])
        self.commit_all()
        self.assertEqual(self.builds(), [])

    def test_an_untracked_source_file_goes_unseen_as_the_readme_says(self) -> None:
        self.install_mini()
        (self.root / "new.c").write_text("int added;\n")
        self.assertEqual(self.builds(), [])
        self.assertIn("goes unseen", (LAB / "README.md").read_text())

    def test_a_build_that_would_not_be_kept_is_warned_of(self) -> None:
        self.assertNotIn("warning", self.mini("--dry-run").stderr)
        (self.lab / "plot.py").write_text(STEP + "# changed\n")
        self.assertNotIn("warning", self.mini("--dry-run").stderr, "the experiment is no source")
        source = self.root / "source.c"
        original = source.read_text()
        source.write_text("int changed;\n")
        done = self.mini("--dry-run")
        self.assertEqual(done.returncode, 0)
        self.assertIn(f"warning: a tracked file outside {LAB_REL}/ is modified", done.stderr)
        self.assertIn("commit first", done.stderr)
        source.write_text(original)
        self.install_mini()
        self.assertNotIn("warning", self.mini("--dry-run").stderr, "nothing is to be built")

    def test_a_build_made_with_another_toolchain_is_not_kept(self) -> None:
        self.install_mini()
        for reason, change in (
            (
                "EXTRA_CFLAGS in the environment is now ",
                lambda toolchain: toolchain["environment"].update(EXTRA_CFLAGS="-O3 -recorded"),
            ),
            (
                "the compiler is now ",
                lambda toolchain: toolchain.update(
                    compiler={"command": "cc", "path": "/old/cc", "version": "an older cc"}
                ),
            ),
            (
                "the SDK is now ",
                lambda toolchain: toolchain.update(sdk_version="1.0-recorded"),
            ),
        ):
            with self.subTest(reason):
                toolchain = drive.present_toolchain(self.root, "sage16", MINI)
                change(toolchain)
                self.install(self.PAIR, toolchain=toolchain)
                self.assert_needed(reason)
                self.assertIn("and the build was made with ", self.mini("--dry-run").stdout)

    def test_a_record_without_a_toolchain_is_not_kept(self) -> None:
        self.install_mini()
        for toolchain in (None, "a text", []):
            with self.subTest(toolchain=toolchain):
                self.install(self.PAIR, toolchain=toolchain)
                self.assert_needed("its build record names no toolchain")
        directory = self.install(self.PAIR)
        record = drive.read_record(directory / "build.json") or {}
        del record["toolchain"]
        drive.write_json_atomic(directory / "build.json", record)
        self.assert_needed("its build record names no toolchain")


# ---------------------------------------------------------------------------------------------
# The dry run
# ---------------------------------------------------------------------------------------------


class DryRunTests(Rig):
    def test_it_prints_every_command_and_changes_nothing(self) -> None:
        source = self.root / "source.c"
        os.utime(source, (1, 1))  # git would refresh its index for this
        self.install_mini()
        self.add_run(f"{MINI}/{SAGE16[0]}")
        before = entries(self.base)
        done = self.mini("--dry-run")
        self.assertEqual(done.returncode, 0, done.stderr)
        expected = self.expected_calls(MINI)
        expected["build"] = []
        self.assertEqual(self.printed(done), flat(expected))
        self.assertEqual(entries(self.base), before)
        self.assertIn(f"1 of {len(MINI_RUNS)} on {MINI}", done.stdout)

    def test_it_says_how_much_space_the_work_directory_has(self) -> None:
        done = self.mini("--dry-run")
        self.assertEqual(done.returncode, 0, done.stderr)
        (line,) = [line for line in done.stdout.splitlines() if ", run (" in line]
        self.assertRegex(line, r"; \d+\.\d GB free in the work directory\)$")

    def test_the_link_is_made_only_when_absent(self) -> None:
        link = f"drive.py link --work {self.work}"
        self.assertIn(link, self.printed(self.mini("--dry-run")))
        (self.lab / "work").symlink_to(self.work)
        self.assertNotIn(link, self.printed(self.mini("--dry-run")))

    def test_it_leaves_no_compiled_module_beside_the_scripts(self) -> None:
        for name in ("ladder.py", "generate.py", "drive.py", "reduce.py", "ladder_tables.py"):
            shutil.copy2(LAB / name, self.lab)
        (self.root / "observations").mkdir()
        shutil.copy2(REPO / "observations" / "mimic_observations.py", self.root / "observations")
        before = entries(self.lab)
        command = self.command("--box", MINI, "--dry-run")
        command[1:4] = [str(self.lab / "ladder.py")]
        done = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(entries(self.lab), before)


# ---------------------------------------------------------------------------------------------
# Going on after an interruption, with the real driver
# ---------------------------------------------------------------------------------------------


class InterruptionTests(Rig):
    REAL = ("generate.py", "drive.py")
    HELD = SAGE16[3]

    def set_mode(self, mode: dict[str, Any]) -> None:
        (self.root / "standin.json").write_text(json.dumps(mode))

    def started(self) -> list[str]:
        lines = (self.root / "marks" / "invocations").read_text().splitlines()
        return [line.split()[0] for line in lines]

    def interrupt(self, sig: int) -> subprocess.CompletedProcess[str]:
        """Interrupt the command while the held run is going."""
        self.set_mode({"per": {self.HELD: {"sleep": 60}}})
        process = subprocess.Popen(
            self.command("--box", MINI),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=True,
        )
        self.addCleanup(process.kill)
        mark = self.root / "marks" / f"start.{self.HELD}"
        deadline = time.time() + 60
        while time.time() < deadline and not (mark.exists() and mark.read_text()):
            time.sleep(0.05)
        self.assertTrue(mark.exists(), "the held run did not start")
        process.send_signal(sig)
        out, err = process.communicate(timeout=60)
        with self.assertRaises(ProcessLookupError, msg="Mimic outlived the command"):
            os.kill(int(mark.read_text()), 0)
        return subprocess.CompletedProcess(process.args, process.returncode, out, err)

    def test_a_second_invocation_goes_on_where_the_first_stopped(self) -> None:
        done = self.interrupt(signal.SIGTERM)
        self.assertEqual(done.returncode, 128 + signal.SIGTERM)
        self.assertIn("stopped at step 5 of 8, run: interrupted by signal 15", done.stderr)
        self.assertEqual(self.started(), SAGE16[:4])
        held = self.work / "runs" / MINI / self.HELD
        record = drive.read_record(held / "run.json") or {}
        self.assertEqual((record["state"], record["reason"]), ("failed", "interrupted"))
        self.assertFalse([call for call in self.calls() if "verify-run" in call])

        self.set_mode({})
        again = self.mini()
        self.assertEqual(again.returncode, 2)
        self.assertIn(f"{held} is failed", again.stderr)
        self.assertIn(ladder.CLEAR_RUN, again.stderr)
        self.assertTrue(held.is_dir(), "the command moved a run itself")
        self.assertEqual(self.started(), SAGE16[:4])

        (self.work / "archive").mkdir()
        held.rename(self.work / "archive" / self.HELD)
        kept = [self.work / "runs" / MINI / name for name in SAGE16[:3]] + [self.work / "builds"]
        before = [entries(path) for path in kept]
        (self.root / "calls").unlink()
        final = self.mini()
        self.assertEqual(final.returncode, 0, final.stderr)
        self.assertEqual([entries(path) for path in kept], before)
        self.assertEqual(
            self.started(),
            [*SAGE16[:4], *sorted({*MINI_RUNS} - {*SAGE16[:3]}, key=lambda name: f"{name}.yaml")],
            "each run completed once, the interrupted one started twice, in run-file name order",
        )
        self.assertEqual(
            (self.root / "made").read_text().split(), [f"sage16:{MINI}", f"sage26:{MINI}"]
        )
        expected = self.expected_calls(MINI)
        self.assertEqual(
            self.calls(),
            [
                *expected["check-runfiles"],
                *expected["check-runs"],
                *expected["reduce"],
                *expected["draw"],
            ],
        )

    def test_a_terminal_interrupt_leaves_no_run_unrecorded(self) -> None:
        done = self.interrupt(signal.SIGINT)
        self.assertEqual(done.returncode, 128 + signal.SIGINT)
        self.assertIn(", run: interrupted by signal 2", done.stderr)
        record = drive.read_record(self.work / "runs" / MINI / self.HELD / "run.json") or {}
        self.assertEqual((record["state"], record["reason"]), ("failed", "interrupted"))


# ---------------------------------------------------------------------------------------------
# The README
# ---------------------------------------------------------------------------------------------


class ReadmeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.text = (LAB / "README.md").read_text(encoding="utf-8")

    def commands(self, script: str) -> list[list[str]]:
        """List the arguments of every command line of `script`, in code blocks and in prose."""
        blocks = re.findall(r"^```\w*\n(.*?)^```", self.text, re.M | re.S)
        lines = [
            line for block in blocks for line in block.replace("\\\n", " ").splitlines() if line
        ]
        prose = re.sub(r"^```.*?^```", "", self.text, flags=re.M | re.S)
        lines += re.findall(r"`([^`\n]+)`", prose)
        found = []
        for line in lines:
            words = shlex.split(line)
            for place, word in enumerate(words):
                if Path(word).name == script and words[place + 1 :]:
                    found.append(words[place + 1 :])
        return found

    def parse(self, script: str, arguments: list[str]) -> None:
        """Parse `arguments` with a script's own parser, and do nothing else."""
        if script != "generate.py":
            {"ladder.py": ladder, "drive.py": drive, "checks.py": checks}[
                script
            ].build_parser().parse_args(arguments)
            return

        class Parsed(Exception):
            """The generator's parser accepted its arguments, and its work would begin."""

        with mock.patch.object(generate, "load_ladder", side_effect=Parsed):
            with self.assertRaises(Parsed):
                generate.main(arguments)

    def test_its_commands_are_ones_the_scripts_accept(self) -> None:
        for script, least in (
            ("ladder.py", 3),
            ("drive.py", 6),
            ("generate.py", 1),
            ("checks.py", 3),
        ):
            commands = self.commands(script)
            self.assertGreaterEqual(len(commands), least, script)
            for arguments in commands:
                with self.subTest(script=script, arguments=arguments):
                    with contextlib.redirect_stderr(io.StringIO()) as stderr:
                        try:
                            self.parse(script, arguments)
                        except SystemExit:
                            self.fail(stderr.getvalue())

    def test_a_command_a_script_does_not_accept_is_found(self) -> None:
        for script in ("ladder.py", "drive.py", "generate.py", "checks.py"):
            with contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit, msg=script):
                    self.parse(script, ["--no-such-option"])

    def test_the_rungs_and_boxes_it_names_exist(self) -> None:
        named = [arguments for arguments in self.commands("drive.py") if "--rung" in arguments]
        self.assertTrue(named)
        for arguments in named:
            args = drive.build_parser().parse_args(arguments)
            for rung in args.rung:
                self.assertTrue((LAB / "runfiles" / args.box / f"{rung}.yaml").is_file(), rung)

    def test_it_has_the_sections_the_refusals_name(self) -> None:
        for section in (ladder.NEEDS, ladder.CLEAR_RUN, ladder.EXTRA_FILE, ladder.CONTINUE):
            self.assertIn(f"\n## {section}\n", self.text)

    def test_every_step_is_described(self) -> None:
        for step in STEPS:
            self.assertIn(f"\n| `{step}` |", self.text)

    def test_the_code_and_the_readme_hold_no_absolute_path(self) -> None:
        for name in ("ladder.py", "checks.py", "drive.py", "generate.py", "README.md"):
            text = (LAB / name).read_text(encoding="utf-8")
            for start in ("/Users", "/Volumes", "/private", "/home"):
                self.assertNotIn(start, text, name)


if __name__ == "__main__":
    unittest.main()
