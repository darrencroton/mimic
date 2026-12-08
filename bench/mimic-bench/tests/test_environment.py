"""The environment record: its shape on this machine, ``None`` for every source that fails, git
run against the package's own directory, and the once-per-process cache shared by threads.

Known-good controls: on this machine, every installed library of :data:`LIBRARIES` is recorded
with the version :func:`importlib.metadata.version` gives, and ``bench.commit`` is the 40-hex HEAD
of the checkout (skipped, with the reason, when the checkout is not a git repository), from any
working directory. Known-bad controls: git that is missing or fails, a package that is absent,
threadpoolctl or a build configuration that raises: each gives ``None``, never an exception.
"""

import contextlib
import json
import os
import platform
import re
import subprocess
import sys
import threading
import time
import unittest
from importlib import metadata
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import mimic_bench.environment as environment_module  # noqa: E402
from common import tmp_path  # noqa: E402
from mimic_bench import __version__  # noqa: E402
from mimic_bench.code_versions import CODE_TABLE  # noqa: E402
from mimic_bench.environment import (  # noqa: E402
    LIBRARIES,
    OUTSIDE_HELPERS,
    PACKAGE_DIRECTORY,
    _compute_environment,
    _reset_cache,
    environment,
)

HEX40 = re.compile(r"[0-9a-f]{40}")


def git_head() -> str | None:
    """The package checkout's HEAD, asked independently of the module; None outside git."""
    try:
        return subprocess.run(
            ["git", "-C", str(PACKAGE_DIRECTORY), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def git_subcommand(arguments: list) -> str:
    """The git subcommand of an argument list: its first argument after ``-C <dir>`` that is not
    a global option."""
    return next(argument for argument in arguments[3:] if not argument.startswith("--"))


def fake_git(outputs: dict):
    """A ``subprocess.run`` stand-in answering each git subcommand from ``outputs``
    (:func:`git_subcommand`), recording every argument list it is called with."""
    calls = []

    def run(arguments, **options):
        calls.append(list(arguments))
        return subprocess.CompletedProcess(arguments, 0, outputs[git_subcommand(arguments)], "")

    return run, calls


class CacheIsolated(unittest.TestCase):
    """Each test starts and ends with an empty cache, so none depends on test order."""

    def setUp(self):
        _reset_cache()
        self.addCleanup(_reset_cache)


class TestRecordOnThisMachine(CacheIsolated):
    """Known-good: the record's shape and values where they can be checked independently."""

    def setUp(self):
        super().setUp()
        self.record = _compute_environment()

    def test_shape_and_json(self):
        self.assertEqual(list(self.record), ["bench", "libraries", "blas_lapack", "python"])
        self.assertEqual(list(self.record["bench"]), ["name", "version", "commit", "local_changes"])
        self.assertEqual(list(self.record["libraries"]), list(LIBRARIES))
        self.assertEqual(list(self.record["blas_lapack"]), ["loaded", "built_against"])
        self.assertEqual(list(self.record["python"]), ["version", "implementation", "platform"])
        text = json.dumps(self.record, allow_nan=False)
        self.assertEqual(json.loads(text), self.record)

    def test_libraries_equal_importlib_metadata(self):
        for name in LIBRARIES:
            with self.subTest(library=name):
                try:
                    expected = metadata.version(name)
                except metadata.PackageNotFoundError:
                    expected = None
                self.assertEqual(self.record["libraries"][name], expected)
        # The pinned requirements are installed in the bench's venv.
        for name in ("numpy", "scipy", "h5py", "PyYAML", "scikit-learn"):
            self.assertIsInstance(self.record["libraries"][name], str)

    def test_bench_identity(self):
        bench = self.record["bench"]
        self.assertEqual((bench["name"], bench["version"]), ("mimic_bench", __version__))
        head = git_head()
        if head is None:
            self.skipTest(f"{PACKAGE_DIRECTORY} is not in a git repository (or git is missing)")
        self.assertRegex(bench["commit"], HEX40)
        self.assertEqual(bench["commit"], head)
        self.assertIsInstance(bench["local_changes"], bool)

    def test_git_runs_in_the_package_directory_not_the_working_directory(self):
        """From a working directory outside any repository the commit is still the package's."""
        head = git_head()
        if head is None:
            self.skipTest(f"{PACKAGE_DIRECTORY} is not in a git repository (or git is missing)")
        elsewhere = tmp_path(self)
        previous = os.getcwd()
        os.chdir(elsewhere)
        self.addCleanup(os.chdir, previous)
        self.assertEqual(_compute_environment()["bench"]["commit"], head)

    def test_blas_lapack_and_python(self):
        loaded = self.record["blas_lapack"]["loaded"]
        self.assertIsInstance(loaded, list)  # threadpoolctl is installed here
        for entry in loaded:
            self.assertEqual(list(entry), ["internal_api", "version", "filepath"])
        built = self.record["blas_lapack"]["built_against"]
        self.assertEqual(list(built), ["numpy", "scipy"])
        for module, apis in built.items():
            with self.subTest(module=module):
                self.assertEqual(list(apis), ["blas", "lapack"])
                for api in apis.values():
                    self.assertEqual(list(api), ["name", "version"])
                    self.assertIsInstance(api["name"], str)
        python = self.record["python"]
        self.assertEqual(python["version"], platform.python_version())
        self.assertEqual(python["implementation"], platform.python_implementation())
        self.assertIsInstance(python["platform"], str)


class TestGitState(CacheIsolated):
    """The git fields from scripted git answers: an untracked file counts as a local change."""

    TRACKED = {"ls-files": "mimic_bench/__init__.py\n", "rev-parse": "a" * 40 + "\n"}

    def bench(self, outputs: dict):
        run, calls = fake_git(outputs)
        with mock.patch.object(environment_module.subprocess, "run", run):
            return _compute_environment()["bench"], calls

    def test_known_good_a_clean_checkout(self):
        bench, calls = self.bench({**self.TRACKED, "status": ""})
        self.assertEqual((bench["commit"], bench["local_changes"]), ("a" * 40, False))
        for arguments in calls:
            self.assertEqual(arguments[:3], ["git", "-C", str(PACKAGE_DIRECTORY)])
        status = next(arguments for arguments in calls if git_subcommand(arguments) == "status")
        # --no-optional-locks is git's global option, so it precedes the subcommand: the status
        # never takes the index lock or rewrites the index.
        self.assertEqual(
            status[3:],
            [
                "--no-optional-locks",
                "status",
                "--porcelain",
                "--untracked-files=all",
                "--",
                ".",
                *(f":(top){path}" for path in OUTSIDE_HELPERS),
            ],
        )

    def test_an_untracked_or_modified_file_is_a_local_change(self):
        for line in ("?? mimic_bench/new.py\n", " M README.md\n"):
            with self.subTest(status=line):
                bench, _ = self.bench({**self.TRACKED, "status": line})
                self.assertIs(bench["local_changes"], True)

    def test_known_bad_untracked_package_files_give_none(self):
        bench, calls = self.bench({"ls-files": ""})
        self.assertEqual((bench["commit"], bench["local_changes"]), (None, None))
        self.assertEqual(len(calls), 1)


class TestHelperChanges(CacheIsolated):
    """In a temporary git repository laid out as the checkout is, an edit of any of the three
    hashed helpers outside the package is a local change, and a clean tree is not."""

    def git(self, root, *arguments):
        subprocess.run(
            [
                "git",
                "-c",
                "user.name=t",
                "-c",
                "user.email=t@example.org",
                "-c",
                "commit.gpgsign=false",
                *arguments,
            ],
            cwd=root,
            check=True,
            capture_output=True,
        )

    def test_the_helpers_are_the_code_tables_files_outside_the_package(self):
        """The list the status covers is the hashed files outside ``bench/mimic-bench/``, as
        ``CODE_TABLE`` names them (so a mistyped or dropped path cannot change code and test
        together)."""
        outside = {row.path for row in CODE_TABLE if not row.path.startswith("bench/mimic-bench/")}
        self.assertEqual(set(OUTSIDE_HELPERS), outside)

    def test_an_edit_of_each_helper_outside_the_package_is_a_local_change(self):
        root = tmp_path(self)
        package = root / "bench" / "mimic-bench"
        (package / "mimic_bench").mkdir(parents=True)
        (package / "mimic_bench" / "__init__.py").write_text("")
        for relative in OUTSIDE_HELPERS:
            (root / relative).parent.mkdir(parents=True, exist_ok=True)
            (root / relative).write_text("original\n")
        try:
            self.git(root, "init", "-q")
            self.git(root, "add", ".")
            self.git(root, "commit", "-q", "-m", "start")
        except (OSError, subprocess.CalledProcessError):
            self.skipTest("git is unavailable or cannot commit here")
        with mock.patch.object(environment_module, "PACKAGE_DIRECTORY", package):
            self.assertIs(_compute_environment()["bench"]["local_changes"], False)
            for relative in OUTSIDE_HELPERS:
                with self.subTest(helper=relative):
                    (root / relative).write_text("edited\n")
                    self.assertIs(_compute_environment()["bench"]["local_changes"], True)
                    self.git(root, "checkout", "--", relative)
            self.assertIs(_compute_environment()["bench"]["local_changes"], False)


class TestFailingSources(CacheIsolated):
    """Known-bad: every source that fails is recorded as None, and nothing raises."""

    def test_each_failing_source_gives_none_and_the_others_are_kept(self):
        import numpy
        import scipy
        import threadpoolctl

        real_version = metadata.version

        def one_absent(name):
            if name == "matplotlib":
                raise metadata.PackageNotFoundError(name)
            return real_version(name)

        def git_is_none(record):
            bench = record["bench"]
            self.assertEqual((bench["commit"], bench["local_changes"]), (None, None))
            self.assertEqual(bench["version"], __version__)
            json.dumps(record, allow_nan=False)

        def libraries_are_none(record):
            self.assertEqual(record["libraries"], dict.fromkeys(LIBRARIES))

        def only_matplotlib_is_none(record):
            self.assertIsNone(record["libraries"]["matplotlib"])
            self.assertEqual(record["libraries"]["numpy"], real_version("numpy"))

        def blas_lapack_is_none(record):
            self.assertIsNone(record["blas_lapack"]["loaded"])
            self.assertEqual(record["blas_lapack"]["built_against"], {"numpy": None, "scipy": None})

        def numpy_lapack_is_none(record):
            built = record["blas_lapack"]["built_against"]["numpy"]
            self.assertEqual(
                built, {"blas": {"name": "openblas", "version": "0.3"}, "lapack": None}
            )

        def loaded_is_none(record):
            self.assertIsNone(record["blas_lapack"]["loaded"])

        broken = mock.Mock(side_effect=RuntimeError("unreadable"))
        other_shape = {"Build Dependencies": {"blas": {"name": "openblas", "version": "0.3"}}}
        rows = {
            "git not found": (
                [mock.patch("subprocess.run", side_effect=OSError("git not found"))],
                git_is_none,
            ),
            "git exits non-zero": (
                [
                    mock.patch(
                        "subprocess.run", side_effect=subprocess.CalledProcessError(128, "git")
                    )
                ],
                git_is_none,
            ),
            "git times out": (
                [mock.patch("subprocess.run", side_effect=subprocess.TimeoutExpired("git", 30.0))],
                git_is_none,
            ),
            "git fails otherwise": (
                [mock.patch("subprocess.run", side_effect=RuntimeError("anything else"))],
                git_is_none,
            ),
            "every package absent": (
                [
                    mock.patch(
                        "importlib.metadata.version", side_effect=metadata.PackageNotFoundError
                    )
                ],
                libraries_are_none,
            ),
            "every package broken": (
                [mock.patch("importlib.metadata.version", side_effect=RuntimeError("broken"))],
                libraries_are_none,
            ),
            "one package absent": (
                [mock.patch("importlib.metadata.version", one_absent)],
                only_matplotlib_is_none,
            ),
            "threadpoolctl and build configurations fail": (
                [
                    mock.patch.object(threadpoolctl, "threadpool_info", broken),
                    mock.patch.object(numpy, "show_config", broken),
                    mock.patch.object(scipy, "show_config", broken),
                ],
                blas_lapack_is_none,
            ),
            "a build configuration of another shape": (
                [mock.patch.object(numpy, "show_config", lambda mode: other_shape)],
                numpy_lapack_is_none,
            ),
            "threadpoolctl absent": (
                [mock.patch.dict(sys.modules, {"threadpoolctl": None})],
                loaded_is_none,
            ),
        }
        for label, (patches, check) in rows.items():
            with self.subTest(label):
                with contextlib.ExitStack() as stack:
                    for patch in patches:
                        stack.enter_context(patch)
                    record = _compute_environment()
                check(record)


class TestCache(CacheIsolated):
    """Computed once per process: every caller, in any thread, gets the same object."""

    def test_known_good_two_calls_and_two_threads_get_the_same_object(self):
        computed = []
        started = threading.Barrier(2)

        def compute():
            computed.append(1)
            time.sleep(0.05)  # long enough for the other thread to arrive while it computes
            return {"computed": len(computed)}

        results = [None, None]

        def call(index):
            started.wait()
            results[index] = environment()

        with mock.patch.object(environment_module, "_compute_environment", compute):
            threads = [threading.Thread(target=call, args=(index,)) for index in range(2)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
            self.assertIs(environment(), results[0])
        self.assertIs(results[0], results[1])
        self.assertEqual(len(computed), 1)

    def test_known_bad_a_reset_cache_is_computed_again(self):
        first = environment()
        self.assertIs(environment(), first)
        _reset_cache()
        second = environment()
        self.assertIsNot(second, first)
        self.assertEqual(second["libraries"], first["libraries"])


if __name__ == "__main__":
    unittest.main()
