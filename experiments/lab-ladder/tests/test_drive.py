"""Tests for the run driver (``drive.py``).

Run with ``python -m unittest discover -s experiments/lab-ladder/tests``.

Mimic is never built here. A stand-in repository (run files, simulation info, tree files, a work
directory) is made in a temporary directory, and the "executable" is a small Python script that
reads the run file it is given and behaves as a ``standin.json`` file beside the repository
says: write the output a good run writes, or fail in one chosen way, or hang, or wait for a file
that the test makes. The driver is
exercised through its functions and, for interrupts, as a real subprocess that is sent signals.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import io
import json
import os
import platform
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

HERE = Path(__file__).resolve().parent
LAB = HERE.parent
sys.path.insert(0, str(LAB))

import drive  # noqa: E402  (the path is set just above)

STANDIN = """#!{python}
import json, os, re, signal, sys, time
root = os.getcwd()
mode = json.load(open(os.path.join(root, "standin.json")))
text = open(sys.argv[-1]).read()


def grab(key, default=None):
    found = re.search(r"^\\s*%s:\\s*(\\S+)" % key, text, re.M)
    return found.group(1) if found else default


out = grab("output_directory")
name = out.split("/")[-2]
first, last = int(grab("first_file", 0)), int(grab("last_file", 1))
m = dict(mode)
m.update(mode.get("per", {}).get(name, {}))
marks = os.path.join(root, "marks")
os.makedirs(marks, exist_ok=True)
with open(os.path.join(marks, "start." + name), "w") as handle:
    handle.write(str(os.getpid()))
with open(os.path.join(marks, "invocations"), "a") as handle:
    handle.write(name + " " + " ".join(sys.argv[1:-1]) + "\\n")
if m.get("ignore_term"):
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
print("Mimic stand-in for " + name)
print("Run memory profile (GB = 1e9 B):")
print("  Peak process RSS: " + m.get("rss", "0.036 GB"))
for line in m.get("warn", []):
    sys.stderr.write(line + "\\n")
sys.stdout.flush()
sys.stderr.flush()
deadline = time.time() + m.get("sleep", 0)
while time.time() < deadline:
    time.sleep(0.05)
gate = m.get("wait_for")
deadline = time.time() + 30
while gate and not os.path.exists(os.path.join(root, gate)) and time.time() < deadline:
    time.sleep(0.05)
os.makedirs(os.path.join(out, "metadata"), exist_ok=True)
open(os.path.join(out, "metadata", "run.yaml"), "w").write(text)
for n in range(first, last + 1):
    if n not in m.get("skip", []):
        open(os.path.join(out, "model_%03d.hdf5" % n), "w").write("galaxies %d" % n)
for extra in m.get("extra", []):
    open(os.path.join(out, extra), "w").write("extra")
if not m.get("no_master"):
    open(os.path.join(out, "model.hdf5"), "w").write("master")
if m.get("inflight"):
    open(os.path.join(out, "model_000.inflight"), "w").write("")
sys.exit(m.get("exit", 0))
"""

RUNFILE = """model:
  name: {package}
simulation:
  name: {box}
{input}output:
  output_filename: model
  output_directory: experiments/lab-ladder/work/runs/{box}/{name}/output
  output_format: hdf5
SubSteps: 10
modules:
  pre_timestep:
  phases: {{}}
  post_timestep:
  parameters: {{}}
"""

INFO = """input:
  first_file: 0
  last_file: 1
  tree_name: trees_063
  tree_type: lhalo_binary
  simulation_dir: simulations/{box}/snapshots
"""


def drive_probe_path(name: str, tag: str) -> str:
    """Return the repository-relative path of a probe's derived run file on mini-Millennium."""
    return f"experiments/lab-ladder/work/probes/mini-millennium/{name}-{tag}/runfile.yaml"


def tree_digest(path: Path) -> dict[str, tuple[str, int]]:
    """Describe every file under `path` (content digest and mtime) to show it is untouched."""
    seen = {}
    for item in sorted(path.rglob("*")):
        if item.is_file():
            data = hashlib.sha256(item.read_bytes()).hexdigest()
            seen[item.relative_to(path).as_posix()] = (data, item.stat().st_mtime_ns)
    return seen


def wait_until(test: unittest.TestCase, ready: Any, what: str, seconds: float = 20.0) -> None:
    """Wait for `ready()` to be true, failing the test after `seconds`."""
    deadline = time.time() + seconds
    while time.time() < deadline:
        if ready():
            return
        time.sleep(0.05)
    test.fail(f"{what} did not happen within {seconds} s")


def text_of(path: Path) -> str:
    """Return a file's text, or nothing when it is not there yet."""
    return path.read_text() if path.exists() else ""


def dead_pid() -> int:
    """Return the id of a process that has ended."""
    child = subprocess.Popen([sys.executable, "-c", ""])
    child.wait()
    return child.pid


def ps_reads_own_start() -> bool:
    """Return whether ``ps -o lstart=`` can read this process's start, as the driver does."""
    try:
        done = subprocess.run(
            ["ps", "-o", "lstart=", "-p", str(os.getpid())],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return done.returncode == 0 and bool(done.stdout.strip())


needs_ps = unittest.skipUnless(
    ps_reads_own_start(), "ps cannot read a process's start (denied, as in a sandbox)"
)


class Rig(unittest.TestCase):
    """A stand-in repository with a work directory and stand-in executables."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        base = Path(self._tmp.name).resolve()
        self.root = base / "repo"
        self.workdir = base / "work"
        self.workdir.mkdir()
        (self.root / "experiments" / "lab-ladder" / "runfiles").mkdir(parents=True)
        self.ctx = drive.Context(self.root)
        drive.do_link(self.ctx, self.workdir, replace=False)
        self.set_mode({})

    # ---- building the stand-in repository -------------------------------------------------

    def set_mode(self, mode: dict[str, Any]) -> None:
        (self.root / "standin.json").write_text(json.dumps(mode))

    def add_box(self, box: str, names: tuple[str, ...] = ("sage16-00-empty",), files: int = 2):
        """Add a box with `files` non-empty tree files and one run file per name."""
        sim = self.root / "simulations" / box
        data = self.workdir.parent / f"data-{box}"
        data.mkdir()
        for n in range(files):
            (data / f"trees_063.{n}").write_bytes(b"tree")
        sim.mkdir(parents=True)
        os.symlink(data, sim / "snapshots")
        (sim / "simulation_info.yaml").write_text(INFO.format(box=box))
        for name in names:
            self.add_runfile(box, name)

    def add_runfile(self, box: str, name: str, package: str = "sage16", with_input: bool = True):
        section = "input:\n  first_file: 0\n  last_file: 1\n" if with_input else ""
        folder = self.ctx.runfiles / box
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{name}.yaml").write_text(
            RUNFILE.format(package=package, box=box, name=name, input=section)
        )

    def install(
        self,
        package: str,
        box: str,
        script: str | None = None,
        record: dict[str, Any] | None = None,
    ) -> Path:
        """Put a stand-in executable and its build record where the driver looks for them."""
        out = self.ctx.build_dir(package, box)
        out.mkdir(parents=True, exist_ok=True)
        exe = out / "mimic"
        exe.write_text(script or STANDIN.replace("{python}", sys.executable))
        exe.chmod(0o755)
        data = {
            "pair": f"{package}:{box}",
            "package": package,
            "box": box,
            "source_commit": "c0ffee",
            "tracked_files_modified": False,
            "command": ["make"],
            "exit_status": 0,
            "executable_sha256": drive.sha256_file(exe),
            "toolchain": drive.present_toolchain(self.root, package, box),
        }
        data.update(record or {})
        drive.write_json_atomic(out / "build.json", data)
        return exe

    # ---- driving ---------------------------------------------------------------------------

    def drive(self, *args: str, control: drive.Control | None = None) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        control = control or drive.Control(term_grace=0.5)
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = drive.main(["--root", str(self.root), *args], control)
        return status, out.getvalue(), err.getvalue()

    def run_dir(self, box: str, name: str, kind: str = "runs") -> Path:
        return self.workdir / kind / box / name

    def record(self, box: str, name: str) -> dict[str, Any]:
        return json.loads((self.run_dir(box, name) / "run.json").read_text())

    def invocations(self) -> list[str]:
        path = self.root / "marks" / "invocations"
        return path.read_text().splitlines() if path.exists() else []


# ---------------------------------------------------------------------------------------------
# link
# ---------------------------------------------------------------------------------------------


class LinkTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        base = Path(self._tmp.name).resolve()
        self.ctx = drive.Context(base / "repo")
        (base / "repo" / "experiments" / "lab-ladder").mkdir(parents=True)
        self.one = base / "one"
        self.two = base / "two"
        self.one.mkdir()
        self.two.mkdir()

    def test_creates_the_link(self) -> None:
        drive.do_link(self.ctx, self.one, replace=False)
        self.assertTrue(self.ctx.link.is_symlink())
        self.assertEqual(Path(os.path.realpath(self.ctx.link)), self.one)

    def test_same_target_is_accepted_without_replace(self) -> None:
        drive.do_link(self.ctx, self.one, replace=False)
        drive.do_link(self.ctx, self.one, replace=False)

    def test_link_elsewhere_is_refused_without_replace(self) -> None:
        drive.do_link(self.ctx, self.one, replace=False)
        with self.assertRaisesRegex(drive.DriveError, "--replace"):
            drive.do_link(self.ctx, self.two, replace=False)
        self.assertEqual(Path(os.path.realpath(self.ctx.link)), self.one)

    def test_replace_repoints_a_link(self) -> None:
        drive.do_link(self.ctx, self.one, replace=False)
        drive.do_link(self.ctx, self.two, replace=True)
        self.assertEqual(Path(os.path.realpath(self.ctx.link)), self.two)

    def test_a_directory_is_never_replaced(self) -> None:
        self.ctx.link.mkdir()
        (self.ctx.link / "keep").write_text("x")
        for replace in (False, True):
            with self.assertRaisesRegex(drive.DriveError, "not a link"):
                drive.do_link(self.ctx, self.one, replace=replace)
        self.assertTrue((self.ctx.link / "keep").exists())

    def test_a_file_is_never_replaced(self) -> None:
        self.ctx.link.write_text("x")
        with self.assertRaisesRegex(drive.DriveError, "not a link"):
            drive.do_link(self.ctx, self.one, replace=True)
        self.assertEqual(self.ctx.link.read_text(), "x")

    def test_missing_target_is_refused(self) -> None:
        with self.assertRaisesRegex(drive.DriveError, "not an existing directory"):
            drive.do_link(self.ctx, self.one / "nowhere", replace=False)

    def test_commands_need_the_link(self) -> None:
        with self.assertRaisesRegex(drive.DriveError, "link --work"):
            self.ctx.work()


# ---------------------------------------------------------------------------------------------
# build
# ---------------------------------------------------------------------------------------------

# No background maintenance: it repacks the stand-in repository while a test reads it.
QUIET_GIT = ("-c", "gc.auto=0", "-c", "maintenance.auto=false")

MAKEFILE = """mimic:
\tprintf '#!/bin/sh\\necho $(MODEL) $(SIMULATION)\\n' > mimic
\tchmod +x mimic
\tif [ "$(MODEL)" = "$(FAIL_MODEL)" ]; then echo broken; exit 3; fi

clean:
\trm -f mimic
\techo cleaned $(MODEL) $(SIMULATION)
"""


class BuildRig(Rig):
    """A stand-in repository under git with a stand-in Makefile."""

    def setUp(self) -> None:
        super().setUp()
        (self.root / "Makefile").write_text(MAKEFILE)
        (self.root / "tracked.txt").write_text("one\n")
        (self.root / ".gitignore").write_text("mimic\n")
        self.add_box("mini-millennium")
        self.add_box("millennium")
        git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.org", *QUIET_GIT]
        for args in (["init", "-q"], ["add", "."], ["commit", "-q", "-m", "stand-in"]):
            subprocess.run([*git, *args], cwd=self.root, check=True, capture_output=True)
        self.commit = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=self.root, capture_output=True, text=True
        ).stdout.strip()

    def commit_all(self, message: str) -> None:
        """Commit every change to a tracked file of the stand-in repository."""
        git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.org", *QUIET_GIT]
        subprocess.run([*git, "commit", "-q", "-am", message], cwd=self.root, check=True)


class BuildTests(BuildRig):
    def test_builds_every_pair_by_default_with_one_model_and_simulation_each(self) -> None:
        status, out, _ = self.drive("build")
        self.assertEqual(status, 0, out)
        for package in drive.PACKAGES:
            for box in ("mini-millennium", "millennium"):
                directory = self.ctx.build_dir(package, box)
                record = json.loads((directory / "build.json").read_text())
                self.assertEqual(record["pair"], f"{package}:{box}")
                self.assertEqual(record["source_commit"], self.commit)
                self.assertIs(record["tracked_files_modified"], False)
                self.assertEqual(record["exit_status"], 0)
                self.assertIn(f"MODEL={package}", record["command"])
                self.assertIn(f"SIMULATION={box}", record["command"])
                self.assertIn(f"MODEL={package}", record["clean_command"])
                self.assertEqual(
                    record["executable_sha256"], drive.sha256_file(directory / "mimic")
                )
                built = subprocess.run(
                    [str(directory / "mimic")], capture_output=True, text=True
                ).stdout
                self.assertEqual(built.strip(), f"{package} {box}")
                log = (directory / "build.log").read_text()
                self.assertLess(log.index("cleaned"), log.index("printf"))

    def test_pair_option_limits_the_build(self) -> None:
        status, _, _ = self.drive("build", "--pair", "sage26:millennium")
        self.assertEqual(status, 0)
        self.assertTrue((self.ctx.build_dir("sage26", "millennium") / "mimic").exists())
        self.assertFalse(self.ctx.build_dir("sage16", "millennium").exists())

    def test_bad_pairs_are_refused(self) -> None:
        for pair in ("sage16", "sage99:millennium", "sage16:nowhere"):
            status, _, err = self.drive("build", "--pair", pair)
            self.assertEqual(status, 2, pair)
            self.assertIn("refused", err)

    def test_a_change_made_as_the_index_is_written_is_seen(self) -> None:
        # A change of the same size in the same second as the commit leaves the file's times and
        # size as the index records them: only the index's own time tells git to read it.
        tracked = self.root / "tracked.txt"
        for number in range(5):
            with self.subTest(number=number):
                tracked.write_text(f"{number}a\n")
                self.commit_all(f"commit {number}")
                tracked.write_text(f"{number}b\n")
                self.assertIs(drive.git_state(self.root)[1], True)

    def test_modified_tracked_file_is_recorded(self) -> None:
        (self.root / "tracked.txt").write_text("two\n")
        self.drive("build", "--pair", "sage16:millennium")
        record = json.loads((self.ctx.build_dir("sage16", "millennium") / "build.json").read_text())
        self.assertIs(record["tracked_files_modified"], True)

    def test_failed_build_leaves_no_executable_and_a_failed_record(self) -> None:
        self.drive("build", "--pair", "sage16:millennium")
        directory = self.ctx.build_dir("sage16", "millennium")
        self.assertTrue((directory / "mimic").exists())
        env_make = MAKEFILE.replace("$(FAIL_MODEL)", "sage16")
        (self.root / "Makefile").write_text(env_make)
        status, out, _ = self.drive("build", "--pair", "sage16:millennium")
        self.assertEqual(status, 2)
        self.assertIn("FAILED", out)
        self.assertFalse((directory / "mimic").exists())
        record = json.loads((directory / "build.json").read_text())
        self.assertNotEqual(record["exit_status"], 0)
        self.assertIsNone(record["executable_sha256"])

    def test_the_record_names_the_toolchain_and_when_the_build_began(self) -> None:
        with mock.patch.dict(os.environ, {"EXTRA_CFLAGS": "-O0 -g3"}):
            status, out, _ = self.drive("build", "--pair", "sage16:millennium")
            present = drive.present_toolchain(self.root, "sage16", "millennium")
        self.assertEqual(status, 0, out)
        record = json.loads((self.ctx.build_dir("sage16", "millennium") / "build.json").read_text())
        toolchain = record["toolchain"]
        self.assertEqual(
            set(toolchain),
            {"compiler", "linker", "sdk_version", "environment", "system", "libraries"},
        )
        for key in drive.KEPT_TOOLCHAIN:
            self.assertEqual(toolchain[key], present[key], key)
        self.assertEqual(toolchain["environment"]["EXTRA_CFLAGS"], "-O0 -g3")
        self.assertEqual(list(toolchain["environment"]), list(drive.BUILD_ENVIRONMENT))
        self.assertEqual(toolchain["system"]["system"], platform.system())
        self.assertEqual(toolchain["system"]["machine"], platform.machine())
        self.assertIsNone(toolchain["libraries"], "the stand-in executable is a script")
        self.assertIsNone(record["reason"])
        self.assertTrue(record["started"].endswith("Z"))
        self.assertLessEqual(record["started"], record["built"])
        self.assertEqual(drive.toolchain_changes(toolchain, present), [])

    def test_a_commit_made_during_the_build_fails_it(self) -> None:
        commit = (
            "git -c user.name=t -c user.email=t@example.org -c gc.auto=0 -c maintenance.auto=false "
            "commit -q --allow-empty -m during"
        )
        (self.root / "Makefile").write_text(
            MAKEFILE.replace("\tchmod +x mimic\n", f"\t{commit}\n\tchmod +x mimic\n")
        )
        self.commit_all("a recipe that commits")
        status, out, _ = self.drive("build", "--pair", "sage16:millennium")
        record = self.assert_changed_during_the_build(status, out, "commit")
        self.assertIs(record["tracked_files_modified"], False)

    def test_a_tracked_file_changed_during_the_build_fails_it(self) -> None:
        (self.root / "Makefile").write_text(
            MAKEFILE.replace("\tchmod +x mimic\n", "\tchmod +x mimic\n\techo two >> tracked.txt\n")
        )
        self.commit_all("a recipe that changes a tracked file")
        status, out, _ = self.drive("build", "--pair", "sage16:millennium")
        record = self.assert_changed_during_the_build(status, out, "tracked_files_modified")
        self.assertIs(record["tracked_files_modified"], False, "the state before make is recorded")

    def assert_changed_during_the_build(self, status: int, out: str, what: str) -> dict[str, Any]:
        """Show that a build whose source changed while it ran failed and left no executable."""
        self.assertEqual(status, 2, out)
        self.assertIn("FAILED", out)
        directory = self.ctx.build_dir("sage16", "millennium")
        self.assertFalse((directory / "mimic").exists())
        record = json.loads((directory / "build.json").read_text())
        self.assertEqual(record["exit_status"], 1)
        self.assertIsNone(record["executable_sha256"])
        self.assertIn("the source changed while it was built", record["reason"])
        self.assertIn(what, record["reason"])
        self.assertIn(record["reason"], (directory / "build.log").read_text())
        return record

    def test_only_files_outside_the_experiment_are_the_source(self) -> None:
        runfile = self.ctx.runfiles / "millennium" / "sage16-00-empty.yaml"
        runfile.write_text(runfile.read_text() + "# changed\n")
        self.assertEqual(drive.git_state(self.root), (self.commit, False))
        (self.root / "Makefile").write_text(
            MAKEFILE.replace(
                "\tchmod +x mimic\n",
                f"\tchmod +x mimic\n\techo '# again' >> {runfile.relative_to(self.root)}\n",
            )
        )
        self.assertEqual(drive.git_state(self.root), (self.commit, True))
        self.commit_all("a recipe that changes a file of the experiment")
        status, out, _ = self.drive("build", "--pair", "sage16:millennium")
        self.assertEqual(status, 0, out)
        record = json.loads((self.ctx.build_dir("sage16", "millennium") / "build.json").read_text())
        self.assertIs(record["tracked_files_modified"], False)
        self.assertIn("# again", runfile.read_text(), "the recipe changed the experiment's file")

    def test_the_compiler_is_the_one_make_resolves(self) -> None:
        makefile = "CC = standin-cc --flavour\n" + MAKEFILE
        (self.root / "Makefile").write_text(makefile)
        self.commit_all("a Makefile that names its compiler")
        cases = (
            ({}, "standin-cc --flavour"),
            ({"MAKEFLAGS": "CC=flagged-cc"}, "flagged-cc"),
        )
        for environ, wanted in cases:
            with self.subTest(environ=environ), mock.patch.dict(os.environ, environ):
                os.environ.pop("CC", None)
                status, out, _ = self.drive("build", "--pair", "sage16:millennium")
                self.assertEqual(status, 0, out)
                path = self.ctx.build_dir("sage16", "millennium") / "build.json"
                compiler = json.loads(path.read_text())["toolchain"]["compiler"]
                self.assertEqual(compiler["command"], wanted)
                self.assertEqual(
                    compiler["resolved_by"], "make, and the compiler it names gave no version"
                )
                self.assertNotEqual(drive.compiler_command(dict(os.environ)), wanted.split())

    def test_the_compiler_falls_back_to_the_makefiles_rule_when_make_cannot_tell(self) -> None:
        (self.root / "Makefile").write_text("$(error no compiler for you)\n")
        with mock.patch.dict(os.environ, {"CC": "env-cc"}):
            words, how = drive.make_compiler(self.root, "sage16", "millennium")
        self.assertEqual((words, how), (["env-cc"], "driver"))

    def test_an_edit_during_a_build_from_modified_source_fails_it(self) -> None:
        (self.root / "Makefile").write_text(
            MAKEFILE.replace(
                "\tchmod +x mimic\n", "\tchmod +x mimic\n\techo three >> tracked.txt\n"
            )
        )
        self.commit_all("a recipe that changes a tracked file")
        (self.root / "tracked.txt").write_text("modified before the build\n")
        status, out, _ = self.drive("build", "--pair", "sage16:millennium")
        record = self.assert_changed_during_the_build(status, out, "changed again")
        self.assertIs(record["tracked_files_modified"], True)

    def test_a_stop_just_before_the_executable_is_published_leaves_none(self) -> None:
        control = drive.Control(term_grace=0.5)
        probe = drive.linked_libraries

        def stopping(executable: Path) -> list[str] | None:
            control.signum = signal.SIGTERM
            control.stop.set()
            return probe(executable)

        with mock.patch.object(drive, "linked_libraries", stopping):
            record, kept = drive.build_pair(self.ctx, "sage16", "millennium", 1, control)
        self.assertFalse(kept)
        self.assertEqual(record["exit_status"], 128 + signal.SIGTERM)
        self.assertIsNone(record["executable_sha256"])
        directory = self.ctx.build_dir("sage16", "millennium")
        self.assertFalse((directory / "mimic").exists())
        self.assertEqual(json.loads((directory / "build.json").read_text()), record)

    def test_a_build_publishes_a_new_file_and_never_writes_over_the_old(self) -> None:
        self.assertEqual(self.drive("build", "--pair", "sage16:millennium")[0], 0)
        exe = self.ctx.build_dir("sage16", "millennium") / "mimic"
        kept = self.workdir.parent / "a-link-to-the-old-executable"
        os.link(exe, kept)
        self.assertEqual(self.drive("build", "--pair", "sage16:millennium")[0], 0)
        self.assertEqual(kept.stat().st_nlink, 1, "the new executable is another file")
        self.assertFalse(list(exe.parent.glob(".mimic*")), "nothing staged is left")

    def test_the_source_is_read_before_the_toolchain(self) -> None:
        calls: list[str] = []
        for name in ("source_state", "present_toolchain"):
            real = getattr(drive, name)

            def recording(*args: Any, _real: Any = real, _name: str = name, **kwargs: Any) -> Any:
                calls.append(_name)
                return _real(*args, **kwargs)

            patcher = mock.patch.object(drive, name, recording)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.assertEqual(self.drive("build", "--pair", "sage16:millennium")[0], 0)
        self.assertEqual(calls, ["source_state", "present_toolchain", "source_state"])

    def test_how_the_compiler_was_found_is_not_compared(self) -> None:
        present = drive.present_toolchain(self.root, "sage16", "millennium")
        recorded = json.loads(json.dumps(present))
        recorded["compiler"]["resolved_by"] = "driver"
        self.assertEqual(drive.toolchain_changes(recorded, present), [])
        recorded["compiler"]["version"] = "another version"
        self.assertEqual(len(drive.toolchain_changes(recorded, present)), 1)

    def test_a_compiler_path_with_a_space_is_read_whole(self) -> None:
        tools = self.workdir.parent / "My Tools"
        tools.mkdir()
        compiler = tools / "cc"
        compiler.write_text("#!/bin/sh\necho 'standin cc 1.0'\n")
        compiler.chmod(0o755)
        for named, version, how in (
            (compiler, "standin cc 1.0", "make"),
            (tools / "absent", None, "make, and the compiler it names gave no version"),
        ):
            with self.subTest(named=named.name):
                (self.root / "Makefile").write_text(f"CC = '{named}'\n" + MAKEFILE)
                toolchain = drive.present_toolchain(self.root, "sage16", "millennium")
                self.assertEqual(
                    toolchain["compiler"]["command"], shlex.join([str(named)]), toolchain
                )
                self.assertEqual(toolchain["compiler"]["version"], version)
                self.assertEqual(toolchain["compiler"]["resolved_by"], how)

    def test_a_failed_build_blocks_the_run(self) -> None:
        (self.root / "Makefile").write_text(MAKEFILE.replace("$(FAIL_MODEL)", "sage16"))
        self.drive("build", "--pair", "sage16:mini-millennium")
        status, out, _ = self.drive("run", "--box", "mini-millennium")
        self.assertEqual(status, 1)
        self.assertIn("failed build", out)
        self.assertFalse(self.run_dir("mini-millennium", "sage16-00-empty").exists())


SLEEPING_MAKEFILE = """mimic:
\techo $$$$ > recipe.pid
\texec sleep 60

clean:
\trm -f mimic recipe.pid
"""


class BuildInterruptTests(BuildRig):
    def interrupt_build(self, sig: int) -> int:
        (self.root / "Makefile").write_text(SLEEPING_MAKEFILE)
        driver = subprocess.Popen(
            [
                sys.executable,
                str(LAB / "drive.py"),
                "--root",
                str(self.root),
                "build",
                "--term-grace",
                "0.5",
                "--pair",
                "sage16:millennium",
                "--pair",
                "sage26:millennium",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            start_new_session=True,
        )
        pid_file = self.root / "recipe.pid"
        deadline = time.time() + 20
        while time.time() < deadline and not (pid_file.exists() and pid_file.read_text().strip()):
            time.sleep(0.05)
        self.assertTrue(pid_file.exists(), "the build recipe did not start")
        recipe = int(pid_file.read_text())
        driver.send_signal(sig)
        driver.communicate(timeout=30)
        with self.assertRaises(ProcessLookupError):
            os.kill(recipe, 0)
        directory = self.ctx.build_dir("sage16", "millennium")
        self.assertFalse((directory / "mimic").exists())
        record = json.loads((directory / "build.json").read_text())
        self.assertEqual(record["exit_status"], 128 + sig)
        self.assertIsNone(record["executable_sha256"])
        self.assertFalse(self.ctx.build_dir("sage26", "millennium").exists(), "a later pair began")
        return driver.returncode

    def test_each_signal_stops_the_build(self) -> None:
        for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            with self.subTest(signal=sig.name):
                (self.root / "recipe.pid").unlink(missing_ok=True)  # the last build's recipe
                self.assertEqual(self.interrupt_build(sig), 128 + sig)

    def test_a_descendant_that_ignores_sigterm_is_stopped_too(self) -> None:
        # The recipe starts a process (30 s at most) that ignores SIGTERM and outlives make.
        (self.root / "Makefile").write_text(
            "mimic:\n"
            "\t(trap '' TERM; i=0; while [ $$i -lt 300 ]; do sleep 0.1; i=$$((i+1)); done) & "
            "echo $$! > stubborn.pid; echo $$$$ > recipe.pid; wait\n\n"
            "clean:\n\trm -f mimic recipe.pid stubborn.pid\n"
        )
        driver = subprocess.Popen(
            [sys.executable, str(LAB / "drive.py"), "--root", str(self.root), "build"]
            + ["--term-grace", "0.5", "--pair", "sage16:millennium"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            start_new_session=True,
        )
        self.addCleanup(BuildLockTests.stop, driver)
        pid_file = self.root / "recipe.pid"
        wait_until(self, lambda: bool(text_of(pid_file).strip()), "the build recipe")
        stubborn = int(text_of(self.root / "stubborn.pid"))
        driver.send_signal(signal.SIGTERM)
        out, _ = driver.communicate(timeout=30)
        self.assertEqual(driver.returncode, 128 + signal.SIGTERM, out)
        wait_until(self, lambda: not drive.pid_alive(stubborn), "the end of the stubborn one", 5)


# A recipe that writes down when it starts and ends, and in between waits (30 s at most) for `go`.
TURNS_MAKEFILE = """mimic:
\techo start $(MODEL) >> order
\ti=0; while [ ! -e go ] && [ $$i -lt 300 ]; do sleep 0.1; i=$$((i+1)); done
\techo end $(MODEL) >> order
\tprintf '#!/bin/sh\\n' > mimic
\tchmod +x mimic

clean:
\trm -f mimic
"""


class BuildLockTests(BuildRig):
    """Two builds in one checkout, each a real driver process."""

    def setUp(self) -> None:
        super().setUp()
        (self.root / "Makefile").write_text(TURNS_MAKEFILE)

    def start_build(self, pair: str, name: str) -> tuple[subprocess.Popen[str], Path]:
        out = self.workdir.parent / f"{name}.out"
        handle = out.open("w")
        self.addCleanup(handle.close)
        driver = subprocess.Popen(
            [sys.executable, str(LAB / "drive.py"), "--root", str(self.root), "build"]
            + ["--term-grace", "0.5", "--pair", pair],
            stdout=handle,
            stderr=subprocess.STDOUT,
            text=True,
            start_new_session=True,
        )
        self.addCleanup(self.stop, driver)
        return driver, out

    def start_builds(self, pairs: list[str], name: str) -> tuple[subprocess.Popen[str], Path]:
        """Start one build invocation of several pairs."""
        out = self.workdir.parent / f"{name}.out"
        handle = out.open("w")
        self.addCleanup(handle.close)
        words = [word for pair in pairs for word in ("--pair", pair)]
        driver = subprocess.Popen(
            [sys.executable, str(LAB / "drive.py"), "--root", str(self.root), "build"]
            + ["--term-grace", "0.5", *words],
            stdout=handle,
            stderr=subprocess.STDOUT,
            text=True,
            start_new_session=True,
        )
        self.addCleanup(self.stop, driver)
        return driver, out

    @staticmethod
    def stop(driver: subprocess.Popen[str]) -> None:
        if driver.poll() is None:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(driver.pid, signal.SIGKILL)
            driver.wait()

    def order(self) -> list[str]:
        return text_of(self.root / "order").splitlines()

    def test_a_second_build_waits_for_the_first(self) -> None:
        first, _ = self.start_build("sage16:millennium", "first")
        wait_until(self, lambda: self.order() == ["start sage16"], "the first build")
        second, out = self.start_build("sage26:millennium", "second")
        wait_until(self, lambda: "waiting for the build lock" in text_of(out), "the wait")
        self.assertIn("held by the build of sage16:millennium, pid", text_of(out))
        self.assertEqual(self.order(), ["start sage16"])
        (self.root / "go").touch()
        self.assertEqual(first.wait(timeout=60), 0)
        self.assertEqual(second.wait(timeout=60), 0, text_of(out))
        self.assertEqual(self.order(), ["start sage16", "end sage16", "start sage26", "end sage26"])
        for package in ("sage16", "sage26"):
            self.assertTrue((self.ctx.build_dir(package, "millennium") / "mimic").is_file())

    def test_a_waiting_build_stops_on_a_signal_and_touches_nothing(self) -> None:
        first, _ = self.start_build("sage16:millennium", "first")
        wait_until(self, lambda: self.order() == ["start sage16"], "the first build")
        second, out = self.start_build("sage16:millennium", "second")
        wait_until(self, lambda: "waiting for the build lock" in text_of(out), "the wait")
        directory = self.ctx.build_dir("sage16", "millennium")
        second.send_signal(signal.SIGTERM)
        self.assertEqual(second.wait(timeout=20), 128 + signal.SIGTERM, text_of(out))
        self.assertIn("interrupted by signal 15", text_of(out))
        self.assertFalse((directory / "build.json").exists(), "the waiting build wrote a record")
        self.assertEqual(self.order(), ["start sage16"])
        (self.root / "go").touch()
        self.assertEqual(first.wait(timeout=60), 0)
        record = json.loads((directory / "build.json").read_text())
        self.assertEqual(record["exit_status"], 0)
        self.assertTrue((directory / "mimic").is_file())
        self.assertEqual(self.order(), ["start sage16", "end sage16"])
        log = (directory / "build.log").read_text()
        self.assertEqual(log.count("$ make clean"), 1, "the waiting build began its own log")

    def test_the_lock_outlives_a_killed_driver_while_its_make_runs(self) -> None:
        first, _ = self.start_build("sage16:millennium", "first")
        wait_until(self, lambda: self.order() == ["start sage16"], "the first build")
        os.kill(first.pid, signal.SIGKILL)  # make, in its own session, goes on
        first.wait(timeout=20)
        second, out = self.start_build("sage26:millennium", "second")
        wait_until(self, lambda: "waiting for the build lock" in text_of(out), "the wait")
        (self.root / "go").touch()
        self.assertEqual(second.wait(timeout=60), 0, text_of(out))
        self.assertEqual(self.order(), ["start sage16", "end sage16", "start sage26", "end sage26"])

    def test_a_build_that_waited_keeps_the_build_made_meanwhile(self) -> None:
        self.commit_all("the recipe that takes turns")
        first, _ = self.start_build("sage16:millennium", "first")
        wait_until(self, lambda: self.order() == ["start sage16"], "the first build")
        second, out = self.start_build("sage16:millennium", "second")
        wait_until(self, lambda: "waiting for the build lock" in text_of(out), "the wait")
        (self.root / "go").touch()
        self.assertEqual(first.wait(timeout=60), 0)
        self.assertEqual(second.wait(timeout=60), 0, text_of(out))
        self.assertEqual(self.order(), ["start sage16", "end sage16"], "built once")
        record = json.loads((self.ctx.build_dir("sage16", "millennium") / "build.json").read_text())
        self.assertIn(
            "sage16:millennium: kept the build another invocation made after this one began (exit 0, sha256 "
            f"{record['executable_sha256']})",
            text_of(out),
        )

    def test_a_build_that_waited_builds_when_the_build_made_meanwhile_is_not_kept(self) -> None:
        first, _ = self.start_build("sage16:millennium", "first")
        wait_until(self, lambda: self.order() == ["start sage16"], "the first build")
        second, out = self.start_build("sage16:millennium", "second")
        wait_until(self, lambda: "waiting for the build lock" in text_of(out), "the wait")
        (self.root / "go").touch()
        self.assertEqual(first.wait(timeout=60), 0)
        self.assertEqual(second.wait(timeout=60), 0, text_of(out))
        self.assertEqual(
            self.order(),
            ["start sage16", "end sage16", "start sage16", "end sage16"],
            "a build from a modified Makefile is never kept",
        )

    def test_a_stop_that_comes_as_the_lock_is_taken_touches_nothing(self) -> None:
        (self.root / "go").touch()
        self.assertEqual(self.drive("build", "--pair", "sage16:millennium")[0], 0)
        directory = self.ctx.build_dir("sage16", "millennium")
        before = tree_digest(directory)
        control = drive.Control(term_grace=0.5)
        try_lock = drive._try_lock
        calls = []

        def racing(handle: Any) -> bool:
            calls.append(1)
            if len(calls) == 1:
                return False  # held by another build, so this one waits
            control.signum = signal.SIGTERM
            control.stop.set()  # the stop arrives during the wait, and the lock is free
            return try_lock(handle)

        with mock.patch.object(drive, "_try_lock", racing), contextlib.redirect_stdout(
            io.StringIO()
        ):
            record, kept = drive.build_pair(self.ctx, "sage16", "millennium", 1, control)
        self.assertEqual((record["exit_status"], kept), (128 + signal.SIGTERM, False))
        self.assertIn("while waiting for the build lock", record["reason"])
        self.assertEqual(tree_digest(directory), before)

    def test_a_second_command_keeps_every_build_the_first_made(self) -> None:
        self.commit_all("the recipe that takes turns")
        both = ["sage16:millennium", "sage26:millennium"]
        first, first_out = self.start_builds(both, "first")
        wait_until(self, lambda: self.order() == ["start sage16"], "the first build")
        second, second_out = self.start_builds(both, "second")
        wait_until(self, lambda: "waiting for the build lock" in text_of(second_out), "the wait")
        (self.root / "go").touch()
        self.assertEqual(first.wait(timeout=60), 0, text_of(first_out))
        self.assertEqual(second.wait(timeout=60), 0, text_of(second_out))
        starts = [line for line in self.order() if line.startswith("start")]
        self.assertEqual(sorted(starts), ["start sage16", "start sage26"], "each built once")
        said = text_of(first_out) + text_of(second_out)
        self.assertEqual(said.count("kept the build another invocation made"), 2)

    def test_an_older_build_is_built_again_after_waiting_behind_another_pair(self) -> None:
        self.commit_all("the recipe that takes turns")
        (self.root / "go").touch()
        self.assertEqual(self.drive("build", "--pair", "sage16:millennium")[0], 0)
        (self.root / "go").unlink()
        other, _ = self.start_build("sage26:millennium", "other")
        wait_until(self, lambda: self.order()[-1:] == ["start sage26"], "the other build")
        again, out = self.start_build("sage16:millennium", "again")
        wait_until(self, lambda: "waiting for the build lock" in text_of(out), "the wait")
        (self.root / "go").touch()
        self.assertEqual(other.wait(timeout=60), 0)
        self.assertEqual(again.wait(timeout=60), 0, text_of(out))
        self.assertEqual(
            self.order(),
            [
                "start sage16",
                "end sage16",
                "start sage26",
                "end sage26",
                "start sage16",
                "end sage16",
            ],
        )
        self.assertIn("sage16:millennium: built", text_of(out))

    def test_the_lock_is_in_the_git_directory_and_adds_nothing_to_the_tree(self) -> None:
        (self.root / "go").touch()
        self.assertEqual(self.drive("build", "--pair", "sage16:millennium")[0], 0)
        git_dir = subprocess.run(
            ["git", "rev-parse", "--absolute-git-dir"],
            cwd=self.root,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        self.assertEqual(drive.lock_path(self.root), Path(git_dir) / drive.BUILD_LOCK)
        self.assertTrue(drive.lock_path(self.root).is_file())
        self.assertEqual(drive.lock_path(self.root).read_text(), "", "emptied on release")
        untracked = subprocess.run(
            ["git", "status", "--porcelain", "--untracked-files=all"],
            cwd=self.root,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.split()
        self.assertFalse([name for name in untracked if "lock" in name], untracked)


# ---------------------------------------------------------------------------------------------
# Before a run starts
# ---------------------------------------------------------------------------------------------


class PreflightTests(Rig):
    def setUp(self) -> None:
        super().setUp()
        self.add_box("mini-millennium", ("sage16-00-empty", "sage16-01-infall"))
        self.install("sage16", "mini-millennium")
        self.name = "sage16-00-empty"

    def assert_not_started(self, status: int, out: str, *causes: str) -> None:
        self.assertEqual(status, 1, out)
        for cause in causes:
            self.assertIn(cause, out)
        self.assertEqual(self.invocations(), [])
        self.assertFalse((self.workdir / "runs").exists(), "a run directory was created")

    def test_missing_tree_file(self) -> None:
        (self.root / "simulations/mini-millennium/snapshots/trees_063.1").unlink()
        status, out, _ = self.drive("run", "--rung", self.name)
        self.assert_not_started(status, out, "tree file missing", "trees_063.1")

    def test_empty_tree_file(self) -> None:
        (self.root / "simulations/mini-millennium/snapshots/trees_063.0").write_bytes(b"")
        status, out, _ = self.drive("run", "--rung", self.name)
        self.assert_not_started(status, out, "empty", "trees_063.0")

    def test_missing_snapshots_link(self) -> None:
        (self.root / "simulations/mini-millennium/snapshots").unlink()
        status, out, _ = self.drive("run", "--rung", self.name)
        self.assert_not_started(status, out, "tree file missing")

    def test_a_file_outside_the_range_is_not_needed(self) -> None:
        self.add_runfile("mini-millennium", "narrow")
        path = self.ctx.runfiles / "mini-millennium" / "narrow.yaml"
        path.write_text(path.read_text().replace("last_file: 1", "last_file: 0"))
        (self.root / "simulations/mini-millennium/snapshots/trees_063.1").unlink()
        status, _, _ = self.drive("run", "--rung", "narrow")
        self.assertEqual(status, 0)

    def test_tampered_executable(self) -> None:
        exe = self.ctx.build_dir("sage16", "mini-millennium") / "mimic"
        exe.write_text(exe.read_text() + "\n# tampered\n")
        status, out, _ = self.drive("run", "--rung", self.name)
        self.assert_not_started(status, out, "does not match the SHA-256")

    def test_missing_executable(self) -> None:
        (self.ctx.build_dir("sage16", "mini-millennium") / "mimic").unlink()
        status, out, _ = self.drive("run", "--rung", self.name)
        self.assert_not_started(status, out, "executable missing")

    def test_build_record_for_another_pair(self) -> None:
        self.install("sage16", "mini-millennium", record={"pair": "sage26:mini-millennium"})
        status, out, _ = self.drive("run", "--rung", self.name)
        self.assert_not_started(status, out, "build record names 'sage26:mini-millennium'")

    def test_build_record_for_another_box(self) -> None:
        self.install(
            "sage16",
            "mini-millennium",
            record={"box": "millennium", "pair": "sage16:millennium"},
        )
        status, out, _ = self.drive("run", "--rung", self.name)
        self.assert_not_started(status, out, "build record names")

    def test_failed_build_with_a_leftover_executable(self) -> None:
        self.install("sage16", "mini-millennium", record={"exit_status": 2})
        status, out, _ = self.drive("run", "--rung", self.name)
        self.assert_not_started(status, out, "failed build (exit 2)")

    def test_no_build_record(self) -> None:
        (self.ctx.build_dir("sage16", "mini-millennium") / "build.json").unlink()
        status, out, _ = self.drive("run", "--rung", self.name)
        self.assert_not_started(status, out, "no readable build record")

    def test_unreadable_build_record(self) -> None:
        (self.ctx.build_dir("sage16", "mini-millennium") / "build.json").write_text("{nope")
        status, out, _ = self.drive("run", "--rung", self.name)
        self.assert_not_started(status, out, "no readable build record")

    def test_a_refused_run_does_not_stop_the_others(self) -> None:
        self.add_box("millennium", ("sage16-00-empty",))
        (self.root / "simulations/millennium/snapshots/trees_063.0").unlink()
        self.install("sage16", "millennium")
        status, out, _ = self.drive("run")
        self.assertEqual(status, 1)
        self.assertIn("millennium/sage16-00-empty: not started", out)
        self.assertFalse(self.run_dir("millennium", "sage16-00-empty").exists())
        for name in ("sage16-00-empty", "sage16-01-infall"):
            self.assertEqual(self.record("mini-millennium", name)["state"], "complete")

    def test_a_shipped_control_takes_its_range_from_simulation_info(self) -> None:
        self.add_runfile("mini-millennium", "shipped-sage16", with_input=False)
        status, _, _ = self.drive("run", "--rung", "shipped-sage16")
        self.assertEqual(status, 0)
        self.assertEqual(self.record("mini-millennium", "shipped-sage16")["state"], "complete")

    def test_a_build_made_with_another_toolchain_serves_no_run(self) -> None:
        toolchain = drive.present_toolchain(self.root, "sage16", "mini-millennium")
        toolchain["environment"]["EXTRA_CFLAGS"] = "-O3 -recorded"
        toolchain["compiler"] = {"command": "cc", "path": "/old/cc", "version": "an older cc"}
        self.install("sage16", "mini-millennium", record={"toolchain": toolchain})
        status, out, _ = self.drive("run", "--rung", self.name)
        self.assert_not_started(
            status,
            out,
            "the build of sage16:mini-millennium cannot serve",
            "EXTRA_CFLAGS in the environment is now ",
            "and the build was made with '-O3 -recorded'",
            "the compiler is now ",
            "and the build was made with an older cc (/old/cc)",
            "build the pair again",
        )

    def test_a_build_record_without_a_toolchain_serves_no_run(self) -> None:
        directory = self.ctx.build_dir("sage16", "mini-millennium")
        for absent in ("missing", None, "a text"):
            with self.subTest(toolchain=absent):
                record = json.loads((directory / "build.json").read_text())
                record.pop("toolchain", None)
                if absent != "missing":
                    record["toolchain"] = absent
                drive.write_json_atomic(directory / "build.json", record)
                status, out, _ = self.drive("run", "--rung", self.name)
                self.assert_not_started(status, out, "its build record names no toolchain")

    def test_unknown_rung_and_box_are_refused(self) -> None:
        self.assertEqual(self.drive("run", "--rung", "nothing")[0], 2)
        self.assertEqual(self.drive("run", "--box", "nowhere")[0], 2)
        self.assertEqual(self.drive("run", "--jobs", "0")[0], 2)


# ---------------------------------------------------------------------------------------------
# A good run
# ---------------------------------------------------------------------------------------------


class RunTests(Rig):
    def setUp(self) -> None:
        super().setUp()
        self.add_box("mini-millennium", ("sage16-00-empty",))
        self.install("sage16", "mini-millennium")
        self.name = "sage16-00-empty"

    def test_a_good_run_is_recorded_complete(self) -> None:
        self.set_mode({"warn": ["WARNING: first", "\x1b[33mWARNING: second\x1b[0m"]})
        status, _, _ = self.drive("run")
        self.assertEqual(status, 0)
        rec = self.record("mini-millennium", self.name)
        exe = self.ctx.build_dir("sage16", "mini-millennium") / "mimic"
        self.assertEqual(rec["state"], "complete")
        self.assertIsNone(rec["reason"])
        for key in ("name", "box", "package"):
            self.assertIsInstance(rec[key], str)
        self.assertEqual(
            (rec["name"], rec["box"], rec["package"]),
            (self.name, "mini-millennium", "sage16"),
        )
        self.assertEqual(
            rec["run_file"], f"experiments/lab-ladder/runfiles/mini-millennium/{self.name}.yaml"
        )
        self.assertEqual(rec["run_file_sha256"], drive.sha256_file(self.root / rec["run_file"]))
        self.assertEqual(rec["executable_sha256"], drive.sha256_file(exe))
        self.assertEqual(rec["source_commit"], "c0ffee")
        self.assertEqual(rec["command"], [str(exe), "--compress", rec["run_file"]])
        self.assertEqual(
            rec["snapshots_target"],
            os.path.realpath(self.root / "simulations/mini-millennium/snapshots"),
        )
        self.assertEqual(rec["exit_status"], 0)
        self.assertIsInstance(rec["wall_seconds"], float)
        self.assertEqual(rec["peak_memory_gb"], 0.036)
        self.assertEqual((rec["concurrent_at_start"], rec["concurrent_max"]), (0, 0))
        self.assertTrue(rec["started"].endswith("Z") and rec["finished"].endswith("Z"))
        files = [
            p
            for p in (self.run_dir("mini-millennium", self.name) / "output").rglob("*")
            if p.is_file()
        ]
        self.assertEqual(rec["output_file_count"], len(files))
        self.assertEqual(rec["output_bytes"], sum(p.stat().st_size for p in files))
        self.assertEqual(rec["warnings"], ["WARNING: first", "WARNING: second"])
        self.assertEqual(rec["kind"], "run")
        self.assertIsNone(rec["probe"])

    def test_run_file_digest_is_that_of_the_file_named(self) -> None:
        self.drive("run")
        rec = self.record("mini-millennium", self.name)
        self.assertEqual(rec["run_file_sha256"], drive.sha256_file(self.root / rec["run_file"]))
        self.drive(
            "run", "--first-file", "0", "--last-file", "1", "--tag", "d1", "--rung", self.name
        )
        directory = self.run_dir("mini-millennium", f"{self.name}-d1", kind="probes")
        probe = json.loads((directory / "run.json").read_text())
        self.assertEqual(probe["run_file"], drive_probe_path(self.name, "d1"))
        self.assertEqual(probe["run_file_sha256"], drive.sha256_file(self.root / probe["run_file"]))
        source = self.ctx.runfiles / "mini-millennium" / f"{self.name}.yaml"
        self.assertEqual(
            probe["probe"]["source_run_file"],
            f"experiments/lab-ladder/runfiles/mini-millennium/{self.name}.yaml",
        )
        self.assertEqual(probe["probe"]["source_run_file_sha256"], drive.sha256_file(source))
        self.assertNotEqual(probe["probe"]["source_run_file_sha256"], probe["run_file_sha256"])

    def test_a_manifest_that_cannot_be_written_fails_the_run(self) -> None:
        with mock.patch.object(drive, "write_manifest", side_effect=OSError("No space left")):
            status, _, _ = self.drive("run")
        self.assertEqual(status, 1)
        rec = self.record("mini-millennium", self.name)
        self.assertEqual(rec["state"], "failed")
        self.assertIn("manifest.sha256 could not be written: No space left", rec["reason"])
        self.assertFalse((self.run_dir("mini-millennium", self.name) / "manifest.sha256").exists())

    def test_a_failed_manifest_write_leaves_no_partial_file(self) -> None:
        self.drive("run")
        directory = self.run_dir("mini-millennium", self.name)
        (directory / "manifest.sha256").unlink()
        job = drive.make_job(
            self.ctx,
            self.ctx.runfiles / "mini-millennium" / f"{self.name}.yaml",
            "mini-millennium",
            None,
        )
        with mock.patch.object(drive.os, "replace", side_effect=OSError("No space left")):
            with self.assertRaises(OSError):
                drive.write_manifest(job)
        self.assertEqual(
            sorted(
                p.name
                for p in directory.iterdir()
                if p.name.startswith(".manifest") or p.name == "manifest.sha256"
            ),
            [],
        )

    def test_runs_start_in_the_repository_root_with_compress(self) -> None:
        self.drive("run")
        self.assertEqual(self.invocations(), [f"{self.name} --compress"])

    def test_log_is_the_unfiltered_output_and_error(self) -> None:
        self.set_mode({"warn": ["\x1b[33mWARNING: coloured\x1b[0m"]})
        self.drive("run")
        log = (self.run_dir("mini-millennium", self.name) / "run.log").read_text()
        self.assertIn("\x1b[33mWARNING: coloured\x1b[0m\n", log)
        self.assertIn(f"Mimic stand-in for {self.name}\n", log)
        self.assertIn("  Peak process RSS: 0.036 GB\n", log)

    def test_peak_memory_is_null_when_unavailable_or_absent(self) -> None:
        self.set_mode({"rss": "unavailable on this platform"})
        self.drive("run")
        self.assertIsNone(self.record("mini-millennium", self.name)["peak_memory_gb"])
        self.assertEqual(drive.log_facts("nothing here\n"), ([], None))
        self.assertEqual(drive.log_facts("  Peak process RSS: 1.250 GB\n"), ([], 1.25))

    def test_warning_lines_are_found_in_every_log_format(self) -> None:
        text = (
            "WARNING: plain\n"
            "[12:00:01] WARNING - file.c:12 - debug form\n"
            "task 3: WARNING: ranked\n"
            "INFO line mentioning WARNING later\n"
            "ERROR: not a warning\n"
        )
        warnings, _ = drive.log_facts(text)
        self.assertEqual(
            warnings,
            [
                "WARNING: plain",
                "[12:00:01] WARNING - file.c:12 - debug form",
                "task 3: WARNING: ranked",
            ],
        )

    def test_manifest_is_readable_by_shasum_and_lists_every_output_file(self) -> None:
        self.drive("run")
        directory = self.run_dir("mini-millennium", self.name)
        lines = (directory / "manifest.sha256").read_text().splitlines()
        listed = {}
        for line in lines:
            digest, _, rel = line.partition("  ")
            listed[rel] = digest
        out = directory / "output"
        on_disk = {p.relative_to(out).as_posix(): p for p in out.rglob("*") if p.is_file()}
        self.assertEqual(set(listed), set(on_disk))
        self.assertIn("metadata/run.yaml", listed)
        for rel, path in on_disk.items():
            self.assertEqual(listed[rel], drive.sha256_file(path))
        shasum = subprocess.run(
            ["shasum", "-a", "256", "-c", "../manifest.sha256"],
            cwd=out,
            capture_output=True,
            text=True,
        )
        self.assertEqual(shasum.returncode, 0, shasum.stderr)

    def test_state_is_running_while_mimic_runs_and_run_json_is_never_partial(self) -> None:
        self.set_mode({"sleep": 1.0})
        seen: list[str] = []
        stop = threading.Event()
        target = self.run_dir("mini-millennium", self.name) / "run.json"

        def watch() -> None:
            while not stop.is_set():
                try:
                    seen.append(json.loads(target.read_text())["state"])
                except FileNotFoundError:
                    pass
                time.sleep(0.01)

        watcher = threading.Thread(target=watch)
        watcher.start()
        self.drive("run")
        stop.set()
        watcher.join()
        self.assertIn("running", seen)
        self.assertEqual(json.loads(target.read_text())["state"], "complete")

    def test_a_log_without_peak_memory_gives_a_complete_run_and_a_warning(self) -> None:
        self.set_mode({"rss": "unavailable on this platform", "warn": ["WARNING: one"]})
        status, out, _ = self.drive("run")
        self.assertEqual(status, 0, out)
        rec = self.record("mini-millennium", self.name)
        self.assertEqual(rec["state"], "complete")
        self.assertIsNone(rec["peak_memory_gb"])
        self.assertEqual(rec["warnings"], ["WARNING: one"], "the record keeps Mimic's lines alone")
        self.assertIn(f"complete in {rec['wall_seconds']} s (warning: {drive.NO_PEAK_MEMORY})", out)

    def test_the_manifest_is_flushed_to_disk_before_it_is_renamed(self) -> None:
        self.drive("run")
        directory = self.run_dir("mini-millennium", self.name)
        (directory / "manifest.sha256").unlink()
        job = drive.make_job(
            self.ctx,
            self.ctx.runfiles / "mini-millennium" / f"{self.name}.yaml",
            "mini-millennium",
            None,
        )
        events: list[str] = []
        fsync, replace = os.fsync, os.replace

        def flushed(fd: int) -> None:
            events.append("fsync")
            fsync(fd)

        def renamed(source: Any, target: Any) -> None:
            events.append(f"replace {Path(target).name}")
            replace(source, target)

        with mock.patch.object(drive.os, "fsync", flushed), mock.patch.object(
            drive.os, "replace", renamed
        ):
            drive.write_manifest(job)
        self.assertEqual(events, ["fsync", "replace manifest.sha256"])

    def test_no_driver_marker_is_left_or_listed(self) -> None:
        self.assertEqual(self.drive("run")[0], 0)
        directory = self.run_dir("mini-millennium", self.name)
        self.assertFalse((directory / drive.DRIVER_MARKER).exists())
        self.assertNotIn(drive.DRIVER_MARKER, (directory / "manifest.sha256").read_text())

    def rebuild(self) -> None:
        """Publish a new executable of the pair as a build does: a new file renamed into place."""
        exe = self.ctx.build_dir("sage16", "mini-millennium") / "mimic"
        staged = exe.with_name(".mimic.tmp")
        staged.write_text(exe.read_text() + "\n# built again\n")
        staged.chmod(0o755)
        os.replace(staged, exe)

    def job(self) -> drive.Job:
        return drive.make_job(
            self.ctx,
            self.ctx.runfiles / "mini-millennium" / f"{self.name}.yaml",
            "mini-millennium",
            None,
        )

    def test_a_build_published_while_mimic_runs_does_not_touch_the_run(self) -> None:
        self.set_mode({"wait_for": "go"})
        marker = self.run_dir("mini-millennium", self.name) / drive.DRIVER_MARKER
        control = drive.Control(term_grace=0.5)
        results: list[tuple[str, str]] = []
        worker = threading.Thread(
            target=lambda: results.append(drive.execute(self.ctx, self.job(), control))
        )
        worker.start()
        self.addCleanup(worker.join, 60)
        wait_until(self, lambda: (drive.read_record(marker) or {}).get("mimic_pid"), "Mimic")
        self.rebuild()
        (self.root / "go").touch()
        worker.join(60)
        self.assertEqual(results[0][0], "complete", results)
        self.assertEqual(self.record("mini-millennium", self.name)["state"], "complete")

    def test_a_build_published_while_the_run_is_finished_does_not_touch_it(self) -> None:
        log_facts = drive.log_facts

        def rebuilding(text: str) -> tuple[list[str], float | None]:
            self.rebuild()
            return log_facts(text)

        with mock.patch.object(drive, "log_facts", rebuilding):
            status, out, _ = self.drive("run")
        self.assertEqual(status, 0, out)
        self.assertEqual(self.record("mini-millennium", self.name)["state"], "complete")

    def test_a_build_published_between_the_check_and_the_start_fails_the_run(self) -> None:
        self.set_mode({"wait_for": "go"})  # never made: Mimic must be stopped by the driver
        run_to_end = drive.run_to_end

        def launching(*args: Any, **kwargs: Any) -> tuple[int, bool]:
            self.rebuild()
            return run_to_end(*args, **kwargs)

        with mock.patch.object(drive, "run_to_end", launching):
            status, out, _ = self.drive("run")
        self.assertEqual(status, 1, out)
        rec = self.record("mini-millennium", self.name)
        self.assertEqual((rec["state"], rec["reason"]), ("failed", drive.REPLACED))
        self.assertLess(rec["wall_seconds"], 20, "Mimic was stopped, not waited for")
        mark = self.root / "marks" / f"start.{self.name}"
        if text_of(mark):
            self.assertFalse(drive.pid_alive(int(text_of(mark))))

    def test_a_stop_just_before_the_manifest_is_published_leaves_none(self) -> None:
        control = drive.Control(term_grace=0.5)
        fsync = os.fsync
        staged = self.run_dir("mini-millennium", self.name) / ".manifest.sha256.tmp"

        def stopping(fd: int) -> None:
            fsync(fd)
            if staged.exists():  # the manifest is written and flushed, and not yet published
                control.signum = signal.SIGTERM
                control.stop.set()

        job = drive.make_job(
            self.ctx,
            self.ctx.runfiles / "mini-millennium" / f"{self.name}.yaml",
            "mini-millennium",
            None,
        )
        with mock.patch.object(drive.os, "fsync", stopping):
            control.toolchain(self.root, "sage16", "mini-millennium")
            outcome, _ = drive.execute(self.ctx, job, control)
        self.assertEqual(outcome, "interrupted")
        rec = self.record("mini-millennium", self.name)
        self.assertEqual((rec["state"], rec["reason"]), ("failed", drive.INTERRUPTED_HASHING))
        directory = self.run_dir("mini-millennium", self.name)
        self.assertEqual(
            sorted(p.name for p in directory.iterdir()), ["output", "run.json", "run.log"]
        )

    def test_a_count_that_cannot_be_made_does_not_end_the_run(self) -> None:
        self.set_mode({"sleep": 0.6})
        control = drive.Control(term_grace=0.5, sample_seconds=0.0)
        runs_beside = drive.runs_beside
        calls = []

        def failing(work: Path, run_dir: Path) -> int:
            calls.append(1)
            if len(calls) > 1:
                raise OSError(5, "Input/output error")
            return runs_beside(work, run_dir)

        job = drive.make_job(
            self.ctx,
            self.ctx.runfiles / "mini-millennium" / f"{self.name}.yaml",
            "mini-millennium",
            None,
        )
        with mock.patch.object(drive, "runs_beside", failing):
            outcome, message = drive.execute(self.ctx, job, control)
        self.assertEqual(outcome, "complete", message)
        self.assertGreater(len(calls), 2, "the run was counted while it went on")
        rec = self.record("mini-millennium", self.name)
        self.assertEqual((rec["concurrent_at_start"], rec["concurrent_max"]), (0, 0))

    def test_an_error_while_a_run_is_finished_is_recorded_and_the_marker_removed(self) -> None:
        for name, target in (("output_files", drive), ("log_facts", drive)):
            with self.subTest(name):
                shutil.rmtree(self.run_dir("mini-millennium", self.name), ignore_errors=True)
                with mock.patch.object(target, name, side_effect=OSError(5, "Input/output error")):
                    status, out, _ = self.drive("run")
                self.assertEqual(status, 1, out)
                rec = self.record("mini-millennium", self.name)
                self.assertEqual(rec["state"], "failed")
                self.assertIn("the run could not be finished: OSError(5", rec["reason"])
                self.assertEqual(rec["exit_status"], 0, "what was measured is kept")
                self.assertIsInstance(rec["wall_seconds"], float)
                directory = self.run_dir("mini-millennium", self.name)
                self.assertFalse((directory / drive.DRIVER_MARKER).exists())
                self.assertFalse((directory / "manifest.sha256").exists())

    def test_second_invocation_skips_a_complete_run(self) -> None:
        self.drive("run")
        before = tree_digest(self.run_dir("mini-millennium", self.name))
        status, out, _ = self.drive("run")
        self.assertEqual(status, 0)
        self.assertIn("already complete", out)
        self.assertEqual(len(self.invocations()), 1)
        self.assertEqual(tree_digest(self.run_dir("mini-millennium", self.name)), before)


# ---------------------------------------------------------------------------------------------
# Failure reasons
# ---------------------------------------------------------------------------------------------


class FailureTests(Rig):
    def setUp(self) -> None:
        super().setUp()
        self.add_box("mini-millennium", ("sage16-00-empty",))
        self.install("sage16", "mini-millennium")
        self.name = "sage16-00-empty"

    def fails_with(self, mode: dict[str, Any], *reasons: str) -> dict[str, Any]:
        self.set_mode(mode)
        status, out, _ = self.drive("run")
        self.assertEqual(status, 1, out)
        rec = self.record("mini-millennium", self.name)
        self.assertEqual(rec["state"], "failed")
        for reason in reasons:
            self.assertIn(reason, rec["reason"])
        self.assertFalse((self.run_dir("mini-millennium", self.name) / "manifest.sha256").exists())
        return rec

    def test_nonzero_exit(self) -> None:
        rec = self.fails_with({"exit": 3}, "Mimic exited with status 3")
        self.assertEqual(rec["exit_status"], 3)

    def test_missing_per_file_output(self) -> None:
        self.fails_with({"skip": [1]}, "missing 1 per-file output(s): model_001.hdf5")

    def test_extra_per_file_output(self) -> None:
        self.fails_with(
            {"extra": ["model_002.hdf5"]}, "unexpected per-file output(s): model_002.hdf5"
        )

    def test_missing_master_file(self) -> None:
        self.fails_with({"no_master": True}, "master file model.hdf5 is missing")

    def test_remaining_inflight_marker(self) -> None:
        self.fails_with({"inflight": True}, "in-flight marker(s) remain: model_000.inflight")

    def test_missing_file_warning_in_the_log(self) -> None:
        line = "WARNING: 1 of 2 requested input files are missing and were skipped"
        self.fails_with({"warn": [line]}, "the log reports a missing tree file")

    def test_every_reason_is_listed(self) -> None:
        rec = self.fails_with(
            {"exit": 1, "skip": [0], "no_master": True}, "exited", "missing 1", "master"
        )
        self.assertEqual(rec["reason"].count(";"), 2)

    def test_failed_run_is_kept_and_then_refused(self) -> None:
        self.set_mode({"exit": 1})
        self.drive("run")
        before = tree_digest(self.run_dir("mini-millennium", self.name))
        self.set_mode({})
        status, out, _ = self.drive("run")
        self.assertEqual(status, 1)
        self.assertIn("is failed", out)
        self.assertIn(str(self.ctx.link / "runs" / "mini-millennium" / self.name), out)
        self.assertEqual(tree_digest(self.run_dir("mini-millennium", self.name)), before)
        self.assertEqual(len(self.invocations()), 1)


# ---------------------------------------------------------------------------------------------
# Directories in other states
# ---------------------------------------------------------------------------------------------


class RefusalTests(Rig):
    def setUp(self) -> None:
        super().setUp()
        self.add_box("mini-millennium", ("sage16-00-empty",))
        self.install("sage16", "mini-millennium")
        self.name = "sage16-00-empty"
        self.directory = self.run_dir("mini-millennium", self.name)

    def refused(self, state_text: str) -> None:
        before = tree_digest(self.directory)
        status, out, _ = self.drive("run")
        self.assertEqual(status, 1, out)
        self.assertIn(str(self.ctx.link / "runs" / "mini-millennium" / self.name), out)
        self.assertIn(f"is {state_text}", out)
        self.assertEqual(tree_digest(self.directory), before, "the directory was touched")
        self.assertEqual(self.invocations().count(self.name + " --compress"), self._starts)

    def finish_one_run(self) -> None:
        self.drive("run")
        self._starts = 1

    def test_running(self) -> None:
        self.finish_one_run()
        rec = self.record("mini-millennium", self.name)
        rec["state"] = "running"
        drive.write_json_atomic(self.directory / "run.json", rec)
        self.refused("running")

    def test_failed(self) -> None:
        self.finish_one_run()
        rec = self.record("mini-millennium", self.name)
        rec["state"] = "failed"
        drive.write_json_atomic(self.directory / "run.json", rec)
        self.refused("failed")

    def test_complete_with_another_run_file_digest(self) -> None:
        self.finish_one_run()
        path = self.ctx.runfiles / "mini-millennium" / f"{self.name}.yaml"
        path.write_text(path.read_text() + "# corrected\n")
        self.refused("complete, but of another run file")

    def test_complete_with_another_executable_digest(self) -> None:
        self.finish_one_run()
        self.install(
            "sage16",
            "mini-millennium",
            script=STANDIN.replace("{python}", sys.executable) + "\n# new\n",
        )
        self.refused("complete, but by another executable")

    def test_unreadable_run_json(self) -> None:
        self.finish_one_run()
        (self.directory / "run.json").write_text('{"state": "comp')
        self.refused("unreadable")

    def test_missing_run_json(self) -> None:
        self.finish_one_run()
        (self.directory / "run.json").unlink()
        self.refused("unreadable")

    def test_a_state_that_is_not_a_state(self) -> None:
        self.finish_one_run()
        (self.directory / "run.json").write_text('{"state": "done"}')
        self.refused("unreadable")

    def test_an_empty_directory(self) -> None:
        self.directory.mkdir(parents=True)
        self._starts = 0
        self.refused("unreadable")

    def test_the_rule_for_a_directory_that_is_there(self) -> None:
        self.finish_one_run()
        rec = self.record("mini-millennium", self.name)
        run, exe = rec["run_file_sha256"], rec["executable_sha256"]
        judge = drive.existing_run_faults
        self.assertEqual(judge(self.directory, run, exe), ("complete", []))
        self.assertEqual(
            judge(self.directory, "0" * 64, exe),
            ("complete", ["complete, but of another run file"]),
        )
        self.assertEqual(
            judge(self.directory, run, "0" * 64),
            ("complete", ["complete, but by another executable"]),
        )
        self.assertEqual(
            judge(self.directory, run, None),
            ("complete", ["complete, but its pair has no executable now"]),
        )
        self.assertEqual(judge(self.directory, run, None, judge_executable=False), ("complete", []))
        rec["state"] = "failed"
        drive.write_json_atomic(self.directory / "run.json", rec)
        self.assertEqual(judge(self.directory, run, exe), ("failed", ["failed"]))

    def test_a_file_where_a_directory_belongs(self) -> None:
        self.directory.parent.mkdir(parents=True)
        self.directory.write_text("x")
        status, out, _ = self.drive("run")
        self.assertEqual(status, 1)
        self.assertIn("unreadable", out)
        self.assertEqual(self.directory.read_text(), "x")


# ---------------------------------------------------------------------------------------------
# Probes
# ---------------------------------------------------------------------------------------------


class ProbeTests(Rig):
    def setUp(self) -> None:
        super().setUp()
        self.add_box("mini-millennium", ("sage16-00-empty",), files=4)
        self.install("sage16", "mini-millennium")
        self.name = "sage16-00-empty"
        self.probe = ("run", "--box", "mini-millennium", "--first-file", "1", "--last-file", "2")

    def test_a_probe_writes_a_derived_run_file_and_output_under_probes(self) -> None:
        status, out, _ = self.drive(*self.probe, "--tag", "p1")
        self.assertEqual(status, 0, out)
        directory = self.run_dir("mini-millennium", f"{self.name}-p1", kind="probes")
        self.assertFalse((self.workdir / "runs").exists())
        derived = (directory / "runfile.yaml").read_text()
        self.assertIn("first_file: 1", derived)
        self.assertIn("last_file: 2", derived)
        self.assertIn(
            "output_directory: experiments/lab-ladder/work/probes/mini-millennium/"
            f"{self.name}-p1/output",
            derived,
        )
        rec = json.loads((directory / "run.json").read_text())
        self.assertEqual(rec["state"], "complete")
        self.assertEqual(rec["kind"], "probe")
        self.assertEqual(
            {k: rec["probe"][k] for k in ("tag", "first_file", "last_file")},
            {"tag": "p1", "first_file": 1, "last_file": 2},
        )
        self.assertEqual(rec["name"], self.name)
        self.assertEqual(rec["run_file_sha256"], drive.sha256_text(derived))
        names = sorted(p.name for p in (directory / "output").glob("model*.hdf5"))
        self.assertEqual(names, ["model.hdf5", "model_001.hdf5", "model_002.hdf5"])
        self.assertTrue(
            rec["command"][-1].endswith(f"probes/mini-millennium/{self.name}-p1/runfile.yaml")
        )
        self.assertTrue((directory / "manifest.sha256").exists())

    def test_the_committed_run_file_is_not_changed(self) -> None:
        path = self.ctx.runfiles / "mini-millennium" / f"{self.name}.yaml"
        before = path.read_bytes()
        self.drive(*self.probe, "--tag", "p1")
        self.assertEqual(path.read_bytes(), before)

    def test_a_probe_checks_only_its_own_range(self) -> None:
        (self.root / "simulations/mini-millennium/snapshots/trees_063.3").unlink()
        self.assertEqual(self.drive(*self.probe, "--tag", "p1")[0], 0)
        status, out, _ = self.drive(
            "run",
            "--box",
            "mini-millennium",
            "--first-file",
            "2",
            "--last-file",
            "3",
            "--tag",
            "p2",
        )
        self.assertEqual(status, 1)
        self.assertIn("trees_063.3", out)

    def test_probe_is_skipped_when_complete_and_refused_when_not(self) -> None:
        self.drive(*self.probe, "--tag", "p1")
        status, out, _ = self.drive(*self.probe, "--tag", "p1")
        self.assertEqual((status, "already complete" in out), (0, True))
        status, out, _ = self.drive(
            "run",
            "--box",
            "mini-millennium",
            "--first-file",
            "0",
            "--last-file",
            "2",
            "--tag",
            "p1",
        )
        self.assertEqual(status, 1)
        self.assertIn("is complete, but of another run file", out)

    def test_options_come_together(self) -> None:
        for args in (
            ["--first-file", "0"],
            ["--last-file", "1"],
            ["--tag", "x"],
            ["--first-file", "0", "--last-file", "1"],
            ["--first-file", "0", "--tag", "x"],
            ["--last-file", "1", "--tag", "x"],
        ):
            status, _, err = self.drive("run", *args)
            self.assertEqual(status, 2, args)
            self.assertIn("together", err)
        self.assertFalse((self.workdir / "probes").exists())

    def test_a_tag_cannot_leave_probes(self) -> None:
        for tag in ("../x", "a/b", "..", ".", "/abs", "", ".hidden", "a b"):
            status, _, err = self.drive(*self.probe, "--tag", tag)
            self.assertEqual(status, 2, tag)
            self.assertIn("--tag", err)
        self.assertFalse((self.workdir / "probes").exists())
        self.assertFalse((self.workdir / "runs").exists())

    def test_an_empty_range_is_refused(self) -> None:
        status, _, err = self.drive("run", "--first-file", "3", "--last-file", "1", "--tag", "x")
        self.assertEqual(status, 2)
        self.assertIn("empty", err)

    def test_status_lists_a_probe_as_it_lists_a_run(self) -> None:
        self.drive(*self.probe, "--tag", "p1")
        _, out, _ = self.drive("status")
        self.assertIn(f"probes/mini-millennium/{self.name}-p1", out)
        self.assertIn("complete", out)


# ---------------------------------------------------------------------------------------------
# status
# ---------------------------------------------------------------------------------------------


class StatusTests(Rig):
    def test_lists_every_directory_with_its_state(self) -> None:
        self.add_box("mini-millennium", ("a-ok", "b-failed", "c-hand", "d-empty"))
        self.install("sage16", "mini-millennium")
        self.set_mode({"per": {"b-failed": {"exit": 1}}})
        self.drive("run", "--rung", "a-ok", "--rung", "b-failed")
        hand = self.run_dir("mini-millennium", "c-hand")
        hand.mkdir(parents=True)
        (hand / "run.json").write_text("not json")
        self.run_dir("mini-millennium", "d-empty").mkdir()
        status, out, _ = self.drive("status")
        self.assertEqual(status, 0)
        rows = {line.split()[0]: line.split()[1] for line in out.splitlines()[1:]}
        self.assertEqual(
            rows,
            {
                "runs/mini-millennium/a-ok": "complete",
                "runs/mini-millennium/b-failed": "failed",
                "runs/mini-millennium/c-hand": "unreadable",
                "runs/mini-millennium/d-empty": "unreadable",
            },
        )
        self.assertIn("run  ", out.splitlines()[0])

    def test_empty_work_directory(self) -> None:
        status, out, _ = self.drive("status")
        self.assertEqual(status, 0)
        self.assertEqual(len(out.splitlines()), 1)


# ---------------------------------------------------------------------------------------------
# Wall time and hashing time
# ---------------------------------------------------------------------------------------------


class RaisingEvent(threading.Event):
    """An event that reads as clear for its first `calls` tests and then raises."""

    def __init__(self, calls: int) -> None:
        super().__init__()
        self._left = calls

    def is_set(self) -> bool:
        self._left -= 1
        if self._left < 0:
            raise RuntimeError("a fault in the driver")
        return False


class WallTimeTests(Rig):
    """What follows the process is made slow by DELAY, far above what the stand-in takes."""

    DELAY = 3.0
    NAME = "r1"

    def setUp(self) -> None:
        super().setUp()
        self.add_box("mini-millennium", (self.NAME,))
        self.install("sage16", "mini-millennium")
        self.job = drive.make_job(
            self.ctx,
            self.ctx.runfiles / "mini-millennium" / f"{self.NAME}.yaml",
            "mini-millennium",
            None,
        )

    def seconds_to_finish(self, rec: dict[str, Any]) -> float:
        started, finished = (dt.datetime.fromisoformat(rec[key]) for key in ("started", "finished"))
        return (finished - started).total_seconds()

    def slow_log_read(self) -> Any:
        """Make reading ``run.log`` take DELAY longer."""
        read_text = Path.read_text

        def slow(path: Path, *args: Any, **kwargs: Any) -> str:
            if path.name == "run.log":
                time.sleep(self.DELAY)
            return read_text(path, *args, **kwargs)

        return mock.patch.object(Path, "read_text", slow)

    def assert_taken_at_the_end_of_the_process(self, rec: dict[str, Any]) -> None:
        self.assertGreater(rec["wall_seconds"], 0.0)
        self.assertLess(rec["wall_seconds"], self.DELAY - 1)
        self.assertLess(self.seconds_to_finish(rec), self.DELAY)

    def test_a_slow_manifest_is_in_hash_seconds_alone(self) -> None:
        write_manifest = drive.write_manifest

        def slow(job: drive.Job, stop: threading.Event | None = None) -> None:
            time.sleep(self.DELAY)
            write_manifest(job, stop)

        with mock.patch.object(drive, "write_manifest", slow):
            self.assertEqual(self.drive("run")[0], 0)
        rec = self.record("mini-millennium", self.NAME)
        self.assertEqual(rec["state"], "complete")
        self.assert_taken_at_the_end_of_the_process(rec)
        self.assertGreaterEqual(rec["hash_seconds"], self.DELAY)
        self.assertLess(rec["hash_seconds"], self.DELAY + 2)

    def test_a_slow_log_read_is_in_neither(self) -> None:
        with self.slow_log_read():
            self.assertEqual(self.drive("run")[0], 0)
        rec = self.record("mini-millennium", self.NAME)
        self.assert_taken_at_the_end_of_the_process(rec)
        self.assertLess(rec["hash_seconds"], 1.0)

    def test_an_interrupted_run_is_timed_to_the_end_of_its_process(self) -> None:
        self.set_mode({"sleep": 60})
        control = drive.Control(term_grace=0.5)
        control.stop = FlipEvent(3)
        with self.slow_log_read():
            outcome, message = drive.execute(self.ctx, self.job, control)
        self.assertEqual(outcome, "interrupted")
        rec = self.record("mini-millennium", self.NAME)
        self.assertEqual((rec["state"], rec["reason"]), ("failed", "interrupted"))
        self.assert_taken_at_the_end_of_the_process(rec)
        self.assertIsNone(rec["hash_seconds"])
        self.assertEqual(
            message, f"mini-millennium/r1: interrupted in {rec['wall_seconds']} s: interrupted"
        )

    def test_a_driver_error_is_timed_to_the_end_of_the_process(self) -> None:
        self.set_mode({"sleep": 60})
        control = drive.Control(term_grace=0.5)
        control.stop = RaisingEvent(3)
        with self.slow_log_read(), self.assertRaisesRegex(RuntimeError, "a fault in the driver"):
            drive.execute(self.ctx, self.job, control)
        rec = self.record("mini-millennium", self.NAME)
        self.assertEqual(rec["state"], "failed")
        self.assertIn("driver error", rec["reason"])
        self.assert_taken_at_the_end_of_the_process(rec)
        self.assertIsNone(rec["hash_seconds"])

    def assert_never_started(self, rec: dict[str, Any]) -> None:
        self.assertEqual(rec["state"], "failed")
        self.assertIsNone(rec["wall_seconds"])
        self.assertIsNone(rec["hash_seconds"])
        self.assertLess(self.seconds_to_finish(rec), self.DELAY)
        self.assertEqual(self.invocations(), [])

    def test_a_stop_before_the_process_starts_leaves_no_wall_time(self) -> None:
        control = drive.Control(term_grace=0.5)
        control.stop = FlipEvent(1)
        outcome, message = drive.execute(self.ctx, self.job, control)
        self.assertEqual(outcome, "interrupted")
        self.assertEqual(
            message, "mini-millennium/r1: interrupted, the run never started: interrupted"
        )
        self.assert_never_started(self.record("mini-millennium", self.NAME))
        self.assertEqual(self.drive("status")[0], 0)

    def test_a_process_that_cannot_be_started_leaves_no_wall_time(self) -> None:
        control = drive.Control()
        control.toolchain(self.root, "sage16", "mini-millennium")  # no program can start below
        with mock.patch.object(drive.subprocess, "Popen", side_effect=OSError("no more processes")):
            with self.assertRaisesRegex(OSError, "no more processes"):
                drive.execute(self.ctx, self.job, control)
        rec = self.record("mini-millennium", self.NAME)
        self.assertIn("no more processes", rec["reason"])
        self.assert_never_started(rec)

    def test_a_manifest_that_cannot_be_written_has_no_hash_seconds(self) -> None:
        with mock.patch.object(drive, "write_manifest", side_effect=OSError("No space left")):
            self.assertEqual(self.drive("run")[0], 1)
        rec = self.record("mini-millennium", self.NAME)
        self.assertEqual(rec["state"], "failed")
        self.assertEqual(rec["reason"], "manifest.sha256 could not be written: No space left")
        self.assertIsNone(rec["hash_seconds"])
        self.assertIsInstance(rec["wall_seconds"], float)

    def test_an_interrupt_while_the_output_is_hashed_fails_the_run(self) -> None:
        control = drive.Control(term_grace=0.5)
        sha256_file = drive.sha256_file

        def hashing(path: Path, stop: threading.Event | None = None) -> str:
            if "output" in path.parts:  # a signal arrives as the first output file is hashed
                control.signum = signal.SIGTERM
                control.stop.set()
            return sha256_file(path, stop)

        with mock.patch.object(drive, "sha256_file", hashing):
            outcome, message = drive.execute(self.ctx, self.job, control)
        self.assertEqual(outcome, "interrupted")
        self.assertIn(drive.INTERRUPTED_HASHING, message)
        rec = self.record("mini-millennium", self.NAME)
        self.assertEqual((rec["state"], rec["reason"]), ("failed", drive.INTERRUPTED_HASHING))
        self.assertIsNone(rec["hash_seconds"])
        self.assertIsInstance(rec["wall_seconds"], float)
        directory = self.run_dir("mini-millennium", self.NAME)
        self.assertEqual(
            sorted(p.name for p in directory.iterdir()), ["output", "run.json", "run.log"]
        )

    def test_a_record_without_hash_seconds_is_still_read_and_skipped(self) -> None:
        self.drive("run")
        rec = self.record("mini-millennium", self.NAME)
        del rec["hash_seconds"]
        path = self.run_dir("mini-millennium", self.NAME) / "run.json"
        drive.write_json_atomic(path, rec)
        status, out, _ = self.drive("status")
        self.assertEqual(status, 0)
        row = out.splitlines()[1].split()
        self.assertEqual(
            row[:3], ["runs/mini-millennium/r1", "complete", f"{rec['wall_seconds']:.1f}"]
        )
        status, out, _ = self.drive("run")
        self.assertEqual(status, 0)
        self.assertIn("already complete", out)
        self.assertEqual(len(self.invocations()), 1)
        self.assertEqual(json.loads(path.read_text()), rec)


# ---------------------------------------------------------------------------------------------
# Concurrency
# ---------------------------------------------------------------------------------------------


class ConcurrencyTests(Rig):
    NAMES = ("r1", "r2", "r3")

    def setUp(self) -> None:
        super().setUp()
        self.add_box("mini-millennium", self.NAMES)
        self.install("sage16", "mini-millennium")
        self.set_mode({"sleep": 0.8})

    def counts(self) -> list[tuple[int, int]]:
        return [
            (
                self.record("mini-millennium", n)["concurrent_at_start"],
                self.record("mini-millennium", n)["concurrent_max"],
            )
            for n in self.NAMES
        ]

    def test_one_job_runs_one_at_a_time(self) -> None:
        self.assertEqual(self.drive("run", "--jobs", "1")[0], 0)
        self.assertEqual(self.counts(), [(0, 0)] * 3)

    def test_jobs_above_one_are_counted(self) -> None:
        self.assertEqual(self.drive("run", "--jobs", "3")[0], 0)
        counts = self.counts()
        self.assertEqual(max(c[1] for c in counts), 2)
        self.assertEqual(sorted(c[0] for c in counts), [0, 1, 2])
        for at_start, largest in counts:
            self.assertGreaterEqual(largest, at_start)

    def test_jobs_never_exceeds_the_limit(self) -> None:
        self.assertEqual(self.drive("run", "--jobs", "2")[0], 0)
        counts = self.counts()
        self.assertEqual(max(c[1] for c in counts), 1)
        self.assertTrue(all(isinstance(v, int) for c in counts for v in c))


class BesideTests(Rig):
    """The runs counted beside a run are those of every driver of the work directory."""

    def setUp(self) -> None:
        super().setUp()
        self.add_box("mini-millennium", ("r1", "r2"))
        self.install("sage16", "mini-millennium")
        self.set_mode({"per": {name: {"wait_for": f"go.{name}"} for name in ("r1", "r2")}})

    def counts(self, name: str) -> tuple[int, int]:
        rec = self.record("mini-millennium", name)
        self.assertEqual(rec["state"], "complete", rec["reason"])
        return rec["concurrent_at_start"], rec["concurrent_max"]

    def start_driver(self, name: str) -> subprocess.Popen[str]:
        driver = subprocess.Popen(
            [sys.executable, str(LAB / "drive.py"), "--root", str(self.root), "run"]
            + ["--rung", name, "--term-grace", "0.5"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            start_new_session=True,
        )
        self.addCleanup(BuildLockTests.stop, driver)
        mark = self.root / "marks" / f"start.{name}"
        wait_until(self, lambda: bool(text_of(mark)), f"the stand-in run {name}")
        return driver

    def other_run(self, name: str, **marker: Any) -> Path:
        """Make a run directory recorded running, with a driver marker as given."""
        directory = self.run_dir("mini-millennium", name)
        directory.mkdir(parents=True)
        drive.write_json_atomic(directory / "run.json", {"state": "running"})
        if marker:
            drive.write_json_atomic(directory / drive.DRIVER_MARKER, marker)
        return directory

    def test_a_short_run_of_this_driver_is_counted_by_a_longer_one(self) -> None:
        control = drive.Control(term_grace=0.5, sample_seconds=3600.0)
        jobs = {
            name: drive.make_job(
                self.ctx,
                self.ctx.runfiles / "mini-millennium" / f"{name}.yaml",
                "mini-millennium",
                None,
            )
            for name in ("r1", "r2")
        }
        self.set_mode({"per": {"r1": {"wait_for": "go.r1"}}})
        results: list[tuple[str, str]] = []
        worker = threading.Thread(
            target=lambda: results.append(drive.execute(self.ctx, jobs["r1"], control))
        )
        worker.start()
        self.addCleanup(worker.join, 60)
        wait_until(self, lambda: bool(text_of(self.root / "marks" / "start.r1")), "the long run")
        self.assertEqual(drive.execute(self.ctx, jobs["r2"], control)[0], "complete")
        (self.root / "go.r1").touch()
        worker.join(60)
        self.assertEqual(results[0][0], "complete", results)
        self.assertEqual(self.counts("r2"), (1, 1))
        self.assertEqual(self.counts("r1"), (0, 1), "the short run began and ended between counts")

    @needs_ps
    def test_a_process_start_does_not_depend_on_the_time_zone(self) -> None:
        readings = []
        for zone in ("UTC", "Australia/Melbourne", "America/Los_Angeles"):
            with mock.patch.dict(os.environ, {"TZ": zone}):
                readings.append(drive.process_start(os.getpid()))
        self.assertNotIn(None, readings)
        self.assertLessEqual(max(readings) - min(readings), drive.START_TOLERANCE)
        with mock.patch.dict(os.environ, {"TZ": "Australia/Melbourne"}):
            self.assertTrue(drive.process_is(os.getpid(), readings[0]))

    def test_two_readings_of_a_start_may_differ_by_the_tolerance(self) -> None:
        started = 1_000_000
        for read, alive in ((started + 2, True), (started - 2, True), (started + 3, False)):
            with self.subTest(read=read), mock.patch.object(
                drive, "process_start", return_value=read
            ):
                self.assertIs(drive.process_is(os.getpid(), started), alive)

    def test_two_drivers_count_each_other(self) -> None:
        first = self.start_driver("r1")
        second = self.start_driver("r2")
        (self.root / "go.r1").touch()
        out, _ = first.communicate(timeout=60)
        self.assertEqual(first.returncode, 0, out)
        (self.root / "go.r2").touch()
        out, _ = second.communicate(timeout=60)
        self.assertEqual(second.returncode, 0, out)
        self.assertEqual(self.counts("r1"), (0, 1))
        self.assertEqual(self.counts("r2"), (1, 1))

    def test_the_count_is_taken_again_while_a_run_goes_on(self) -> None:
        control = drive.Control(term_grace=0.5, sample_seconds=0.0)
        job = drive.make_job(
            self.ctx, self.ctx.runfiles / "mini-millennium" / "r1.yaml", "mini-millennium", None
        )
        runs_beside = drive.runs_beside
        seen = threading.Event()

        def counting(work: Path, run_dir: Path) -> int:
            found = runs_beside(work, run_dir)
            if found:
                seen.set()
            return found

        results: list[tuple[str, str]] = []
        with mock.patch.object(drive, "runs_beside", counting):
            worker = threading.Thread(
                target=lambda: results.append(drive.execute(self.ctx, job, control))
            )
            worker.start()
            self.addCleanup(worker.join, 60)
            wait_until(self, lambda: bool(text_of(self.root / "marks" / "start.r1")), "the run")
            other = self.other_run(
                "elsewhere", pid=os.getpid(), host=socket.gethostname(), phase="running"
            )
            self.assertTrue(seen.wait(20), "the other run was never counted")
            (other / drive.DRIVER_MARKER).unlink()  # it ends before this one does
            (self.root / "go.r1").touch()
            worker.join(60)
        self.assertEqual(results[0][0], "complete", results)
        self.assertEqual(self.counts("r1"), (0, 1))

    @needs_ps
    def test_markers_that_name_no_live_driver_of_this_host_are_not_counted(self) -> None:
        here = socket.gethostname()
        self.other_run("r2", pid=dead_pid(), host=here, phase="running", mimic_pid=None)
        self.other_run("finishing", pid=os.getpid(), host=here, phase="finishing")
        self.other_run(
            "reused",
            pid=os.getpid(),
            pid_start=0,
            host=here,
            phase="running",
        )
        self.other_run("away", pid=os.getpid(), host=f"not-{here}", phase="running")
        self.other_run("unmarked")
        (self.root / "go.r1").touch()
        status, out, _ = self.drive("run")
        self.assertEqual(status, 1, out)
        self.assertEqual(self.counts("r1"), (0, 0))
        self.assertIn("mini-millennium/r2: ", out)
        self.assertIn("is running; move it to archive/", out, "a run left by a killed driver")

    @needs_ps
    def test_status_says_whether_the_driver_of_a_running_run_is_alive(self) -> None:
        here = socket.gethostname()
        gone = dead_pid()
        cases = {
            "alive": ({"pid": os.getpid(), "host": here, "phase": "running"}, "running"),
            "finishing": (
                {"pid": os.getpid(), "host": here, "phase": "finishing"},
                "running (Mimic has ended, and its driver is recording it)",
            ),
            "reused": (
                {"pid": os.getpid(), "pid_start": 0, "host": here},
                "running (its driver is gone)",
            ),
            "started": (
                {"pid": os.getpid(), "pid_start": drive.own_start(), "host": here},
                "running",
            ),
            "gone": (
                {"pid": gone, "host": here, "phase": "running"},
                "running (its driver is gone)",
            ),
            "orphan": (
                {"pid": gone, "host": here, "phase": "running", "mimic_pid": os.getpid()},
                f"running (its driver is gone, and its Mimic is still running as pid {os.getpid()})",
            ),
            "away": (
                {"pid": os.getpid(), "host": "elsewhere", "phase": "running"},
                "running (its driver is on elsewhere)",
            ),
            "unmarked": ({}, "running (no driver is recorded)"),
        }
        for name, (marker, _) in cases.items():
            self.other_run(name, **marker)
        status, out, _ = self.drive("status")
        self.assertEqual(status, 0)
        for name, (_, shown) in cases.items():
            with self.subTest(name):
                (line,) = [row for row in out.splitlines() if f"/{name} " in row]
                self.assertIn(f" {shown}", line)


# ---------------------------------------------------------------------------------------------
# Interrupts
# ---------------------------------------------------------------------------------------------


class FlipEvent(threading.Event):
    """An event that reads as clear for its first `calls` tests and as set afterwards."""

    def __init__(self, calls: int) -> None:
        super().__init__()
        self._left = calls

    def is_set(self) -> bool:
        if self._left > 0:
            self._left -= 1
            return super().is_set()
        return True


class InterruptTests(Rig):
    NAMES = ("r1", "r2", "r3", "r4")

    def setUp(self) -> None:
        super().setUp()
        self.add_box("mini-millennium", self.NAMES)
        self.install("sage16", "mini-millennium")

    def start_driver(self) -> subprocess.Popen[str]:
        return subprocess.Popen(
            [
                sys.executable,
                str(LAB / "drive.py"),
                "--root",
                str(self.root),
                "run",
                "--jobs",
                "2",
                "--term-grace",
                "0.5",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            start_new_session=True,
        )

    def wait_for_marks(self, names: tuple[str, ...]) -> list[int]:
        deadline = time.time() + 20
        while time.time() < deadline:
            marks = [self.root / "marks" / f"start.{n}" for n in names]
            if all(m.exists() and m.read_text() for m in marks):
                return [int(m.read_text()) for m in marks]
            time.sleep(0.05)
        self.fail("the stand-in runs did not start")

    def alive(self, pid: int) -> bool:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        return True

    def interrupt(self, sig: int, mode: dict[str, Any]) -> tuple[int, str]:
        self.set_mode(mode)
        driver = self.start_driver()
        pids = self.wait_for_marks(("r1", "r2"))
        driver.send_signal(sig)
        out, _ = driver.communicate(timeout=30)
        for pid in pids:
            self.assertFalse(self.alive(pid), "a child survived the driver")
        for name in ("r1", "r2"):
            rec = self.record("mini-millennium", name)
            self.assertEqual(rec["state"], "failed", name)
            self.assertIn("interrupted", rec["reason"])
            self.assertFalse((self.run_dir("mini-millennium", name) / "manifest.sha256").exists())
        for name in ("r3", "r4"):
            self.assertFalse(self.run_dir("mini-millennium", name).exists(), "a queued run started")
            self.assertFalse((self.root / "marks" / f"start.{name}").exists())
        return driver.returncode, out

    def test_each_signal_stops_every_run_and_records_it(self) -> None:
        for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            with self.subTest(signal=sig.name):
                # The last signal's runs, which the driver refuses, and its stand-ins' marks.
                shutil.rmtree(self.workdir / "runs", ignore_errors=True)
                shutil.rmtree(self.root / "marks", ignore_errors=True)
                status, out = self.interrupt(sig, {"sleep": 60})
                self.assertEqual(status, 128 + sig)
                self.assertIn("2 queued run(s) not started", out)

    def test_sighup_is_left_ignored_when_it_was_ignored_at_start(self) -> None:
        self.set_mode({"sleep": 1.5})
        driver = subprocess.Popen(
            [sys.executable, str(LAB / "drive.py"), "--root", str(self.root), "run", "--jobs", "2"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            start_new_session=True,
            preexec_fn=lambda: signal.signal(signal.SIGHUP, signal.SIG_IGN),
        )
        self.wait_for_marks(("r1", "r2"))
        driver.send_signal(signal.SIGHUP)
        driver.communicate(timeout=60)
        self.assertEqual(driver.returncode, 0)
        for name in self.NAMES:
            self.assertEqual(self.record("mini-millennium", name)["state"], "complete")

    def test_a_child_that_ignores_the_first_signal_is_still_stopped(self) -> None:
        status, _ = self.interrupt(signal.SIGINT, {"sleep": 60, "ignore_term": True})
        self.assertEqual(status, 128 + signal.SIGINT)

    def test_a_signal_between_the_pre_run_check_and_the_launch(self) -> None:
        self.set_mode({"sleep": 60})
        control = drive.Control(term_grace=0.5)
        control.stop = FlipEvent(1)
        control.signum = signal.SIGTERM
        job = drive.make_job(
            self.ctx, self.ctx.runfiles / "mini-millennium" / "r1.yaml", "mini-millennium", None
        )
        outcome, _ = drive.execute(self.ctx, job, control)
        self.assertEqual(outcome, "interrupted")
        rec = self.record("mini-millennium", "r1")
        self.assertEqual((rec["state"], rec["reason"]), ("failed", "interrupted"))
        self.assertEqual(self.invocations(), [], "Mimic started after the signal")

    def test_a_signal_just_after_the_launch(self) -> None:
        self.set_mode({"sleep": 60, "ignore_term": True})
        control = drive.Control(term_grace=0.3)
        control.stop = FlipEvent(3)
        job = drive.make_job(
            self.ctx, self.ctx.runfiles / "mini-millennium" / "r1.yaml", "mini-millennium", None
        )
        outcome, _ = drive.execute(self.ctx, job, control)
        self.assertEqual(outcome, "interrupted")
        rec = self.record("mini-millennium", "r1")
        self.assertEqual((rec["state"], rec["reason"]), ("failed", "interrupted"))
        pid = int((self.root / "marks" / "start.r1").read_text())
        self.assertFalse(self.alive(pid))

    def test_a_signal_before_any_run_starts_creates_nothing(self) -> None:
        control = drive.Control(term_grace=0.5)
        control.stop.set()
        control.signum = signal.SIGINT
        status, _, _ = self.drive("run", control=control)
        self.assertEqual(status, 128 + signal.SIGINT)
        self.assertFalse((self.workdir / "runs").exists())


if __name__ == "__main__":
    unittest.main()
