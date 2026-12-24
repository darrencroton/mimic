"""Shared helpers of the bench's unittest suite: paths, the test calibration spec, Mimic roots.

Helper module, not a test module. Test modules put the package directory on ``sys.path`` and
import what they need from here and from ``fixtures.py`` (the case classes and the spec and fit
builders that several modules share), never from one another. This module holds:

* :data:`BENCH_DIR` is ``bench/mimic-bench`` (where the shipped specs live); :data:`REPO_ROOT` is
  the Mimic repository the bench lives in; :data:`MINI_STORE_SPEC` is the test calibration spec,
  ``tests/specs/mini-store-test.yaml``.
* :func:`require_mimic_executable` skips a test, naming the reason, when ``./mimic`` is not built
  (or was built for another model or simulation than the calibration spec's, which it learns from
  ``./mimic --build-info``) or the tree files of a calibration spec's box are absent, and fails
  when ``./mimic`` exists but cannot answer ``--build-info``; :func:`fake_mimic_root` builds a
  stand-in Mimic root carrying a calibration spec's files (:func:`add_calibration_files`) for the
  tests that must run without them; :func:`fake_calibration_mimic_script` is a ``./mimic`` for it
  that writes a synthetic verified output (:func:`run_fake_mimic`); :func:`rebuild_fake_mimic`
  makes it another binary with the same output.
* :func:`in_process_mimic` runs such a fake in the calling thread instead of as a subprocess (a
  process start costs more than the run), for the classes that launch it hundreds of times;
  :func:`real_mimic` restores the real runner for a test that sleeps, signals or checks process
  groups.
* :func:`use_horizontal_fixture` points a fake root's simulation at a copy of the committed
  ``horizontal_hdf5`` fixture (:data:`HORIZONTAL_FIXTURE`), for the tree-file and input-hash tests.
* :func:`assert_approx` compares numbers to a relative and an absolute tolerance, whichever is
  larger.
* :func:`write_synthetic_output` writes a Mimic HDF5 output (master file, ``RunProperties`` and
  ``metadata/output_schema.json``) in the layout Mimic's ``hdf5_reader`` reads.
* :func:`tmp_path`, :func:`class_tmp_path`, :func:`module_tmp_path` and :func:`process_tmp_path`
  give a temporary directory removed at the end of the test, the class, the module or the test
  process.
* :func:`write_store_design` and :func:`write_store_run` write a calibration run store by hand (a
  design set's CSV; a run's ``record.json`` and its reduction under a reducer-set identity), for
  the tests that read a store without running anything; :func:`malform_record` rewrites a
  stored record's ``attempts`` into one of the shapes no reader can read
  (:data:`MALFORMED_ATTEMPTS`).
* :func:`summary_counts` and :func:`summary_lines` read the counts off the ``run`` command's
  summary line, so a test compares numbers and the line can be reworded in one place.
* :func:`run_named_set` runs one stored or spec set through the run store, as the ``run`` command
  does, and returns what it did with the set.
* :func:`minimise` runs a :class:`~mimic_bench.swarm.Swarm` to its result, each generation
  scored by one call of an objective.
* :func:`save_fixture_emulator` fits an emulator of a spec's inputs to analytic functions of them
  and saves it in the spec's store, for the tests that need a stored emulator with known inputs.
"""

import atexit
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import traceback
import unittest
from pathlib import Path
from typing import TextIO
from unittest import mock

import h5py
import numpy as np
import yaml

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from mimic_bench.calibration_spec import STORE_ENV  # noqa: E402

os.environ.pop(STORE_ENV, None)  # an exported store override must not redirect the suite

from mimic_bench.capture import (  # noqa: E402
    CaptureError,
    CaptureRunner,
    TreeLayoutError,
    tree_files,
)
from mimic_bench.statistics import HELPER_DIRECTORY, HELPER_MODULES  # noqa: E402
from mimic_bench.swarm import Swarm, SwarmResult  # noqa: E402

BENCH_DIR = Path(__file__).resolve().parents[1]
"""``bench/mimic-bench``: the bench's own directory."""

REPO_ROOT = Path(__file__).resolve().parents[3]
"""The Mimic repository the bench lives in (``bench/mimic-bench/tests/common.py``)."""

MINI_STORE_SPEC = Path(__file__).resolve().parent / "specs" / "mini-store-test.yaml"
"""The test calibration spec: sage16 on mini-Millennium files 0-7, ``smf_z0`` and ``sfrd``."""

HORIZONTAL_FIXTURE = REPO_ROOT / "simulations/micro-uchuu-horizontal/_tests/data/worked_graph"
"""The committed ``horizontal_hdf5`` fixture: ``snapshot_000.h5`` to ``snapshot_004.h5``, the
``forests.h5`` sidecar and ``worked_graph.a_list`` (five scale factors)."""


def mimic_root() -> Path:
    """The Mimic checkout the bench lives in, for tests that read its files but run nothing."""
    return REPO_ROOT


def built_pair(executable: Path) -> tuple[str, str]:
    """The ``(model, simulation)`` an executable was built for, from its ``--build-info``.

    An executable that does not answer correctly is a stale or broken build, not a reason to skip.

    Raises:
        AssertionError: When ``--build-info`` cannot run, times out, exits non-zero or by a signal,
            prints anything but a JSON object, or lacks a non-empty string ``model`` or
            ``simulation``. The message carries the exit status and the captured stdout and stderr
            and says to rebuild with ``make``.
    """
    rebuild = f"{executable} --build-info failed; rebuild it with make"
    try:
        result = subprocess.run(
            [str(executable), "--build-info"],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise AssertionError(f"{rebuild}: {exc}") from exc
    detail = (
        f"{rebuild}: exit status {result.returncode}, stdout {result.stdout.strip()[-200:]!r}, "
        f"stderr {result.stderr.strip()[-200:]!r}"
    )
    if result.returncode != 0:
        raise AssertionError(detail)
    try:
        info = json.loads(result.stdout)
        pair = (info["model"], info["simulation"])
    except (ValueError, KeyError, TypeError) as exc:
        raise AssertionError(f"{detail} (not a JSON object with model and simulation)") from exc
    if not all(isinstance(name, str) and name for name in pair):
        raise AssertionError(f"{detail} (model and simulation must be non-empty strings)")
    return pair


def require_mimic_executable(calibration_spec: Path = MINI_STORE_SPEC) -> Path:
    """Return the Mimic root, or skip the calling test when it cannot run ``./mimic`` here.

    Skips, with the reason, when ``<root>/mimic`` is not an executable file, when its
    ``--build-info`` names another model or simulation than the calibration spec's, or when a tree
    file of the calibration spec's box (:func:`mimic_bench.capture.tree_files` of its simulation's
    ``simulation_info.yaml`` input block with the box's first and last file) is absent. An
    executable that exists but does not answer ``--build-info`` validly fails instead (see
    :func:`built_pair`).

    Raises:
        unittest.SkipTest: When the executable is absent, was built for another pair, or the tree
            files are missing.
        AssertionError: When the executable is present but its ``--build-info`` is broken.
    """
    executable = REPO_ROOT / "mimic"
    if not (executable.is_file() and os.access(executable, os.X_OK)):
        raise unittest.SkipTest(f"{executable} is not built (run make): this test runs it")
    raw = yaml.safe_load(Path(calibration_spec).read_text())
    built = built_pair(executable)
    if built != (raw["model"], raw["simulation"]):
        raise unittest.SkipTest(
            f"./mimic was built for {built[0]} on {built[1]}, not {raw['model']} on "
            f"{raw['simulation']}, which this test runs"
        )
    info_path = REPO_ROOT / "simulations" / raw["simulation"] / "simulation_info.yaml"
    box = {"first_file": str(raw["box"]["first_file"]), "last_file": str(raw["box"]["last_file"])}
    try:
        info = yaml.load(info_path.read_text(), Loader=yaml.BaseLoader)["input"]
        directory, names = tree_files(REPO_ROOT, {**info, **box})
    except (OSError, yaml.YAMLError, KeyError, TypeError, CaptureError, TreeLayoutError) as exc:
        raise unittest.SkipTest(
            f"{info_path}: cannot read the simulation's file range ({exc})"
        ) from exc
    trees = [directory / name for name in names]
    missing = [path for path in trees if not path.is_file()]
    if missing:
        raise unittest.SkipTest(
            f"the simulation's tree files are absent ({len(missing)} of {len(trees)} missing, "
            f"first {missing[0]}): this test runs ./mimic on them"
        )
    return REPO_ROOT


def fake_mimic_root(
    directory: Path, script: str, *, calibration_spec: Path = MINI_STORE_SPEC
) -> Path:
    """A stand-in Mimic root under ``directory``, with ``script`` as ``./mimic``.

    It holds copies of Mimic's helper modules, an empty file for each tree file of the calibration
    spec's simulation's whole file range (``simulation_info.yaml``'s ``first_file`` to
    ``last_file``), and what the calibration spec is loaded and run against
    (:func:`add_calibration_files`): its template, its model's ``parameter_ranges.yaml``, its
    simulation's ``simulation_info.yaml`` and scale-factor list, its statistics' table targets'
    tables, its extension files, and an empty tree file for each file of its box.
    """
    root = directory / "root"
    for name in HELPER_MODULES:
        relative = HELPER_DIRECTORY / f"{name}.py"
        (root / relative).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPO_ROOT / relative, root / relative)
    raw = yaml.safe_load(Path(calibration_spec).read_text())
    simulation_info = REPO_ROOT / "simulations" / raw["simulation"] / "simulation_info.yaml"
    info = yaml.load(simulation_info.read_text(), Loader=yaml.BaseLoader)["input"]
    trees, names = tree_files(root, info)
    trees.mkdir(parents=True)
    for name in names:
        (trees / name).write_bytes(b"")
    add_calibration_files(root, Path(calibration_spec))
    executable = root / "mimic"
    executable.write_text(script)
    executable.chmod(0o755)
    return root


def add_calibration_files(root: Path, spec_path: Path) -> None:
    """Copy into ``root`` the repository files a calibration spec is loaded and run against.

    The spec's template, ``models/<model>/parameter_ranges.yaml``,
    ``simulations/<sim>/simulation_info.yaml`` and the scale-factor list it names, the table (CSV
    and sidecar) of each statistic whose ``target`` names one (a statistic may have no target, or
    a target that is not a table), and each extension file the spec's ``extensions`` lists are
    copied from this repository, at the same paths; an empty file is written for each tree file
    of the spec's box (``tree_files`` of the simulation's ``input`` block with the box's first and
    last file).
    """
    raw = yaml.safe_load(Path(spec_path).read_text())
    simulation_info = f"simulations/{raw['simulation']}/simulation_info.yaml"
    info = yaml.load((REPO_ROOT / simulation_info).read_text(), Loader=yaml.BaseLoader)["input"]
    relatives = [
        raw["template"],
        f"models/{raw['model']}/parameter_ranges.yaml",
        simulation_info,
        info["snapshot_list_file"],
    ]
    for statistic in raw["statistics"]:
        target = statistic.get("target")
        if isinstance(target, dict) and "table" in target:
            table = target["table"]
            relatives += [f"observations/{table}.csv", f"observations/{table}.yaml"]
    relatives += list(raw.get("extensions") or [])
    for relative in relatives:
        (root / relative).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPO_ROOT / relative, root / relative)
    box = {"first_file": str(raw["box"]["first_file"]), "last_file": str(raw["box"]["last_file"])}
    trees, names = tree_files(root, {**info, **box})
    trees.mkdir(parents=True, exist_ok=True)
    for name in names:
        (trees / name).write_bytes(b"")


def use_horizontal_fixture(root: Path, simulation: str) -> Path:
    """Point ``root``'s simulation at a copy of :data:`HORIZONTAL_FIXTURE`, read as
    ``horizontal_hdf5``; return the copy's directory.

    The fixture is copied to ``simulations/<simulation>/horizontal/`` under ``root``, and the
    ``input`` block of ``simulations/<simulation>/simulation_info.yaml`` gets the reader's keys
    (``tree_type: horizontal_hdf5``, ``tree_name: snapshot_%03d.h5``, ``processing_order:
    horizontal``, ``simulation_dir`` the copy and ``snapshot_list_file`` its
    ``worked_graph.a_list``, both relative to ``root``); its other keys and the ``simulation``
    block are kept. A spec loaded before this call keeps its own scale factors (the fixture's list
    has five).
    """
    relative = Path("simulations") / simulation / "horizontal"
    shutil.copytree(HORIZONTAL_FIXTURE, root / relative)
    info_path = root / "simulations" / simulation / "simulation_info.yaml"
    info = yaml.safe_load(info_path.read_text())
    info["input"].update(
        tree_type="horizontal_hdf5",
        tree_name="snapshot_%03d.h5",
        processing_order="horizontal",
        simulation_dir=str(relative),
        snapshot_list_file=str(relative / "worked_graph.a_list"),
    )
    info_path.write_text(yaml.safe_dump(info, sort_keys=False))
    return root / relative


FAKE_MIMIC_MODE = "fake_mimic_mode"
"""A file in the fake Mimic root whose text selects how :func:`run_fake_mimic` misbehaves."""

FAKE_MIMIC_RUNS = "fake_mimic_runs.log"
"""A file in the fake Mimic root to which :func:`run_fake_mimic` appends one line per run."""

FAKE_VERSION = "v0-fake"
FAKE_COMMIT = "0" * 40
"""The version and commit the fake Mimic records unless its mode says otherwise."""

FAKE_UNITS = {
    "Type": "none",
    "StellarMass": "1e10 Msun/h",
    "BulgeMass": "1e10 Msun/h",
    "BlackHoleMass": "1e10 Msun/h",
    "StarFormationRate": "Msun/yr",
}
"""The fake output's schema unit labels, as Mimic's sage16 output labels them."""


def fake_calibration_mimic_script() -> str:
    """A ``./mimic`` for a fake root: a Python script that calls :func:`run_fake_mimic`."""
    tests = Path(__file__).resolve().parent
    return (
        f"#!{sys.executable}\n"
        "import sys\n"
        f"sys.path.insert(0, {str(tests)!r})\n"
        "from common import run_fake_mimic\n"
        "sys.exit(run_fake_mimic(sys.argv[1:]))\n"
    )


def _fake_galaxies(seed: int, scale: float, count: int = 400) -> np.ndarray:
    """Synthetic galaxies: masses in 1e10 Msun/h (a tenth of them zero), rates in Msun/yr.

    Stellar masses are log-uniform up to about 10^11.6 h-free Msun, so the highest bins of a
    median out to 10^12 are empty (their medians NaN).
    """
    rng = np.random.default_rng(seed)
    dtype = [(name, "i4" if name == "Type" else "f4") for name in FAKE_UNITS]
    galaxies = np.zeros(count, dtype=dtype)
    galaxies["Type"] = rng.integers(0, 3, count)
    stellar = 10.0 ** rng.uniform(-3.0, 1.2, count) * scale
    stellar[rng.random(count) < 0.1] = 0.0
    galaxies["StellarMass"] = stellar
    galaxies["BulgeMass"] = stellar * rng.uniform(0.0, 1.0, count)
    galaxies["BlackHoleMass"] = galaxies["BulgeMass"] * 10.0 ** rng.uniform(-4.0, -2.0, count)
    galaxies["StarFormationRate"] = rng.uniform(0.0, 5.0, count) * scale
    return galaxies


def run_fake_mimic(
    arguments: list[str], root: Path | None = None, out: TextIO | None = None
) -> int:
    """Act as ``./mimic -q <run file>`` in a fake ``root``: write an output.

    ``root`` defaults to the working directory and ``out`` (where the log line goes) to standard
    output, as the subprocess entry uses them; the in-process runner (:func:`in_process_mimic`)
    passes both, so a run changes no process-global state and runs in a thread pool.

    The output is what a verified Mimic run writes, in Mimic's layout
    (:func:`write_synthetic_output`): a master file with ``RunProperties`` (``ModelName``,
    ``SimulationName``, ``FirstFile``, ``LastFile``, ``SubSteps`` from the run file, ``BoxSize``
    and ``Hubble_h`` from the simulation's metadata) and its ``Parameters`` table (every
    ``modules.parameters`` entry as the run file writes it), one ``SnapNNN`` group per snapshot of
    ``output.snapshot_list``, ``metadata/output_schema.json`` with :data:`FAKE_UNITS`, and
    ``metadata/version_info.json`` with the run file's MD5. The galaxies depend on the run file's
    parameters, so different runs reduce to different statistics. One line per run is appended to
    :data:`FAKE_MIMIC_RUNS`.

    The text of :data:`FAKE_MIMIC_MODE`, when present, selects a fault: ``exit1`` (exit 1, no
    output), ``unverified`` (a wrong parameter MD5), ``bad_unit`` (an unsupported unit label, so
    the reduction is refused), ``touch_tree`` (append a byte to the first tree file of the box),
    ``shift_sfr`` (one galaxy's star formation rate at the last snapshot raised by 1 Msun/yr, so
    one star formation rate density value moves), ``sleep`` (sleep 60 s first) or ``smooth`` (not
    a fault: every run draws the same galaxies and scales their star formation rates by
    ``SfrEfficiency / 0.05``, so the star formation rate density is a smooth function of that one
    parameter, which an emulator can learn and a planted truth can be recovered from). A mode
    ``<fault>@<text>`` applies the fault only to a run whose run file's path contains ``<text>``
    (a run key: the store writes ``runs/<key>/run.yaml``), and no fault to any other run, so one
    run of a command can fail or hang while the others verify.
    """
    run_file = Path(arguments[-1])
    data = run_file.read_bytes()
    document = yaml.load(data.decode("utf-8"), Loader=yaml.BaseLoader)
    root = Path.cwd() if root is None else Path(root)
    mode_path = root / FAKE_MIMIC_MODE
    mode = mode_path.read_text().strip() if mode_path.exists() else ""
    fault, _, target = mode.partition("@")
    if target:
        mode = fault if target in str(run_file) else ""
    with (root / FAKE_MIMIC_RUNS).open("a") as log:
        log.write(f"{run_file}\n")
    print(
        f"fake mimic: {run_file} (mode {mode or 'none'})", file=sys.stdout if out is None else out
    )
    if mode == "sleep":
        import time

        time.sleep(60)
    if mode == "exit1":
        return 1
    simulation = document["simulation"]["name"]
    info = yaml.safe_load((root / "simulations" / simulation / "simulation_info.yaml").read_text())
    if mode == "touch_tree":
        trees, names = tree_files(root, {**info["input"], **document["input"]})
        with (trees / names[0]).open("ab") as tree:
            tree.write(b"x")
    parameters = document["modules"]["parameters"]
    digest = hashlib.md5(json.dumps(parameters, sort_keys=True).encode(), usedforsecurity=False)
    seed = 0 if mode == "smooth" else int(digest.hexdigest()[:8], 16)
    scale = 1.0 + (seed % 1000) / 1000.0
    snapshots = [int(snapshot) for snapshot in document["output"]["snapshot_list"]]
    arrays = {snapshot: _fake_galaxies(seed + snapshot, scale) for snapshot in snapshots}
    if mode == "smooth":
        for galaxies in arrays.values():
            galaxies["StarFormationRate"] *= float(parameters["SfrEfficiency"]) / 0.05
    if mode == "shift_sfr":
        arrays[max(snapshots)]["StarFormationRate"][0] += 1.0
    units = dict(FAKE_UNITS)
    if mode == "bad_unit":
        units["StellarMass"] = "furlongs"
    output = Path(document["output"]["output_directory"])
    master = write_synthetic_output(
        output,
        arrays,
        units,
        {
            "ModelName": document["model"]["name"],
            "SimulationName": simulation,
            "FirstFile": np.int32(document["input"]["first_file"]),
            "LastFile": np.int32(document["input"]["last_file"]),
            "SubSteps": np.int32(document["SubSteps"]),
            "BoxSize": float(info["simulation"]["box_size"]["value"]),
            "Hubble_h": float(info["simulation"]["cosmology"]["hubble_h"]),
        },
        output_filename=document["output"]["output_filename"],
    )
    table = np.array(
        [(name.encode(), str(value).encode()) for name, value in parameters.items()],
        dtype=[("param_name", "S64"), ("value", "S64")],
    )
    with h5py.File(master, "a") as handle:
        handle["RunProperties"].create_dataset("Parameters", data=table)
    checksum = hashlib.md5(data, usedforsecurity=False).hexdigest()
    if mode == "unverified":
        checksum = "f" * 32
    version_info = {
        "version": FAKE_VERSION,
        "git_commit": FAKE_COMMIT,
        "parameters": {"file_path": str(run_file), "parameter_md5_checksum": checksum},
    }
    (output / "metadata" / "version_info.json").write_text(json.dumps(version_info, indent=2))
    return 0


def rebuild_fake_mimic(root: Path, tag: str = "rebuilt") -> str:
    """Make ``root``'s fake ``./mimic`` another binary with the same output (a comment line
    ``# <tag>`` appended), as a rebuild that changes nothing; return its SHA-256."""
    executable = Path(root) / "mimic"
    executable.write_text(executable.read_text() + f"# {tag}\n")
    return hashlib.sha256(executable.read_bytes()).hexdigest()


FAKE_MARKER = b"from common import run_fake_mimic"
"""The text every fake ``./mimic`` script holds (:func:`fake_calibration_mimic_script` and the
fixed script of the golden tests); any other executable is launched for real."""

_REAL_START = CaptureRunner.start


class _FinishedRun:
    """A stand-in for a finished ``Popen``: ``returncode`` and a ``wait`` that returns it."""

    def __init__(self, returncode: int) -> None:
        self.returncode = returncode

    def wait(self, timeout: float | None = None) -> int:
        return self.returncode


def _start_in_process(runner: CaptureRunner, arguments, **options):
    """:meth:`CaptureRunner.start` that runs a fake ``./mimic`` in the calling thread.

    A halted runner returns ``None`` first, under its lock, as the real one does. A root whose
    ``./mimic`` is not a fake (its first 4 KiB lack :data:`FAKE_MARKER`) goes to the real start.
    The run is never registered in the runner's running set, so ``halt`` cannot signal it; its log
    line and an exception's traceback go to the ``stdout`` option, and an exception gives return
    code 1, as a subprocess's traceback does.

    Raises:
        RuntimeError: If the root's mode file names ``sleep`` (a run that sleeps needs a real
            process: use :func:`real_mimic`).
    """
    with runner._lock:
        if runner.reason is not None:
            return None
    root = Path(options["cwd"])
    with (root / arguments[0]).open("rb") as handle:
        if FAKE_MARKER not in handle.read(4096):
            return _REAL_START(runner, arguments, **options)
    mode_path = root / FAKE_MIMIC_MODE
    if mode_path.exists() and mode_path.read_text().strip().partition("@")[0] == "sleep":
        raise RuntimeError(f"{mode_path}: a sleeping fake run needs the real runner (real_mimic)")
    log = io.StringIO()
    try:
        returncode = run_fake_mimic(list(arguments[1:]), root, log)
    except Exception:
        log.write(traceback.format_exc())
        returncode = 1
    options["stdout"].write(log.getvalue().encode())
    return _FinishedRun(returncode)


def in_process_mimic():
    """A context manager (``self.enterContext``, ``cls.enterClassContext``) under which a fake
    ``./mimic`` runs in-process (:func:`_start_in_process`), saving the subprocess start."""
    return mock.patch.object(CaptureRunner, "start", _start_in_process)


def real_mimic():
    """A context manager that restores the real runner inside :func:`in_process_mimic`, for a test
    that sleeps, signals or checks process groups."""
    return mock.patch.object(CaptureRunner, "start", _REAL_START)


def _new_directory() -> tuple[tempfile.TemporaryDirectory, Path]:
    """A new temporary directory and its resolved path."""
    directory = tempfile.TemporaryDirectory(prefix="mimic-bench-test-")
    return directory, Path(directory.name).resolve()


def tmp_path(owner: unittest.TestCase) -> Path:
    """A temporary directory removed when the test ``owner`` finishes (a ``tmp_path`` fixture)."""
    directory, path = _new_directory()
    owner.addCleanup(directory.cleanup)
    return path


def class_tmp_path(owner: type[unittest.TestCase]) -> Path:
    """A temporary directory removed when the test class ``owner`` finishes (in setUpClass)."""
    directory, path = _new_directory()
    owner.addClassCleanup(directory.cleanup)
    return path


def module_tmp_path() -> Path:
    """A temporary directory removed when the test module finishes (in setUpModule)."""
    directory, path = _new_directory()
    unittest.addModuleCleanup(directory.cleanup)
    return path


def process_tmp_path() -> Path:
    """A temporary directory removed when the test process exits: for a fixture built once and
    shared by every test module that needs it."""
    directory, path = _new_directory()
    atexit.register(directory.cleanup)
    return path


def assert_approx(actual, expected, *, rel_tol=None, abs_tol=None) -> None:
    """Assert ``actual`` equals ``expected`` within a relative or an absolute tolerance.

    Element by element (scalars or arrays; a scalar ``expected`` applies to every element), each
    difference must not exceed the larger of ``rel_tol * |expected|`` and ``abs_tol``. The
    defaults are ``rel_tol`` 1e-6 and ``abs_tol`` 1e-12; giving only
    ``abs_tol`` switches the relative tolerance off.

    Raises:
        AssertionError: If any element differs by more than the tolerance (the message shows the
            first offender).
    """
    actual_array = np.asarray(actual, dtype=float)
    expected_array = np.asarray(expected, dtype=float)
    if rel_tol is None and abs_tol is not None:
        tolerance = np.full(expected_array.shape, float(abs_tol))
    else:
        relative = 1e-6 if rel_tol is None else rel_tol
        absolute = 1e-12 if abs_tol is None else abs_tol
        tolerance = np.maximum(relative * np.abs(expected_array), absolute)
    difference = np.abs(actual_array - expected_array)
    bad = ~(difference <= tolerance)
    if np.any(bad):
        first = np.argwhere(bad)[0]
        index = tuple(first) if actual_array.ndim == expected_array.ndim else ()
        raise AssertionError(
            f"{actual_array[index] if actual_array.ndim else actual_array} != "
            f"{expected_array[index] if expected_array.ndim else expected_array} "
            f"(difference {difference[index] if difference.ndim else difference}, "
            f"tolerance {tolerance[index] if tolerance.ndim else tolerance}; "
            f"{int(bad.sum())} of {bad.size} elements differ)"
        )


def write_synthetic_store(store: Path, count: int) -> list[str]:
    """Write ``count`` synthetic run keys under ``<store>/runs/`` (each a record, a run file, a log
    and a reduction, holding only their own path) and two design files, for tests that need a
    store's layout and not its content; return the keys, sorted."""
    keys = sorted(hashlib.sha256(str(index).encode()).hexdigest() for index in range(count))
    for key in keys:
        directory = Path(store) / "runs" / key
        (directory / "reductions").mkdir(parents=True)
        for name in ("record.json", "run.yaml", "mimic.log", "reductions/r.json"):
            (directory / name).write_text(f"{key}/{name}\n")
    designs = Path(store) / "designs"
    designs.mkdir(parents=True, exist_ok=True)
    for name in ("s.csv", "s.json"):
        (designs / name).write_text(f"{name}\n")
    return keys


def write_synthetic_output(
    directory: Path,
    snapshots: dict[int, np.ndarray],
    units: dict[str, str],
    run_properties: dict,
    *,
    output_filename: str = "model",
    file_groups: int = 2,
) -> Path:
    """Write a synthetic Mimic HDF5 output under ``directory``; return its master file.

    The layout is the master-file one Mimic writes and ``hdf5_reader.read_hdf5_snapshot`` reads:
    ``<output_filename>.hdf5`` holding a ``RunProperties`` group with ``run_properties`` as its
    attributes (a ``str`` written as fixed-length bytes, as Mimic writes strings) and, per
    snapshot, ``SnapNNN/FileNNN/Galaxies``, the snapshot's galaxies split in order over
    ``file_groups`` file groups (the reader concatenates them). ``metadata/output_schema.json``
    (schema version 1) lists every field of the first snapshot's dtype with its unit label from
    ``units`` (``"none"`` when absent), NumPy type and offset.

    Args:
        directory: The output directory, created if absent.
        snapshots: Per snapshot number, a structured array of its galaxies; every array has the
            same dtype.
        units: The schema unit label of each field.
        run_properties: The ``RunProperties`` attributes, for example ``Hubble_h``, ``BoxSize``,
            ``FirstFile`` and ``LastFile``.
        output_filename: The master file's stem.
        file_groups: How many ``FileNNN`` groups each snapshot is split over.
    """
    directory = Path(directory)
    (directory / "metadata").mkdir(parents=True, exist_ok=True)
    dtype = next(iter(snapshots.values())).dtype
    fields = [
        {
            "name": name,
            "units": units.get(name, "none"),
            "numpy_type": dtype.fields[name][0].name,
            "offset": int(dtype.fields[name][1]),
        }
        for name in dtype.names
    ]
    schema = {
        "schema_version": 1,
        "record": {"binary_record_size": int(dtype.itemsize), "byte_order": "native"},
        "fields": fields,
    }
    (directory / "metadata" / "output_schema.json").write_text(json.dumps(schema, indent=2))
    master = directory / f"{output_filename}.hdf5"
    with h5py.File(master, "w") as handle:
        properties = handle.create_group("RunProperties")
        for name, value in run_properties.items():
            properties.attrs[name] = np.bytes_(value) if isinstance(value, str) else value
        for snapshot, galaxies in sorted(snapshots.items()):
            group = handle.create_group(f"Snap{snapshot:03d}")
            for number, part in enumerate(np.array_split(galaxies, file_groups)):
                group.create_group(f"File{number:03d}").create_dataset("Galaxies", data=part)
    return master


def write_store_design(store: Path, spec, set_name: str) -> list:
    """Write ``<store>/designs/<set>.csv`` alone, the design the spec builds for ``set_name``
    under design mapping 1 (the mapping a CSV without its JSON is read as), as the ``run`` command
    stored it before mappings were versioned; return its rows."""
    from mimic_bench.design import sobol_design, sobol_design_text

    design = sobol_design(spec, set_name, mapping=1)
    path = Path(store) / "designs" / f"{set_name}.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(sobol_design_text(design))
    return list(design.rows)


def write_proposed_design(spec, set_name: str, points, seed: int = 0, provenance=None):
    """Build and store, holding the store lock, the proposed set ``set_name`` of ``spec`` at unit
    ``points`` (:func:`mimic_bench.design.proposed_design`, inert draw seeded by ``seed``), with
    ``provenance`` (a fixed test record when None); return the stored design."""
    from mimic_bench.design import proposed_design
    from mimic_bench.store_designs import store_proposed_design
    from mimic_bench.store_files import StoreLock

    design = proposed_design(spec, set_name, points, seed)
    if provenance is None:
        provenance = {"source": "test", "sha256": "0" * 64, "seed": seed, "settings": {}}
    Path(spec.store).mkdir(parents=True, exist_ok=True)
    with StoreLock(spec.store):
        return store_proposed_design(spec, set_name, design, provenance, lambda _: None)


def design_units(spec, design) -> list[list[float]]:
    """Each row's unit point as :func:`mimic_bench.design.proposed_design` takes it: the searched
    ``u_*`` columns, then ``u_SubSteps_drawn`` when SubSteps is a range."""
    from mimic_bench.design import SUBSTEPS_DRAWN_COLUMN

    names = [f"u_{parameter.name}" for parameter in spec.parameters.searched]
    if spec.substeps is not None and spec.substeps.range is not None:
        names.append(SUBSTEPS_DRAWN_COLUMN)
    return [[float(row.value(name)) for name in names] for row in design.rows]


def write_store_run(
    store: Path,
    key: str,
    rows: list,
    statistics: dict,
    identity: str,
    *,
    status: str = "verified",
    failed_reduction: str | None = None,
    definition: dict | None = None,
    executable: str | None = None,
    key_fields: dict | None = None,
) -> None:
    """Write one stored run by hand: ``<store>/runs/<key>/record.json`` listing ``rows`` (``(set,
    row id)`` pairs) with one attempt of ``status`` (and ``failed_reduction``), and its reduction
    under ``identity`` holding ``statistics`` (per statistic name, its stored mapping, NaN written
    as None) and ``definition`` (the reducer set's definition; empty when None), as the store
    writes them (a record version 2 layout, trimmed to what readers use). ``executable``, when
    given, is the record's ``key_fields.executable_sha256``; otherwise ``key_fields`` is empty.
    ``key_fields``, when given, is the record's whole ``key_fields`` (a planned run's, as
    :func:`mimic_bench.store.plan_runs` gives it), and ``executable`` is then ignored.
    """
    directory = Path(store) / "runs" / key
    (directory / "reductions").mkdir(parents=True, exist_ok=True)
    attempt = {"status": status, "failed_reduction": failed_reduction}
    if key_fields is None:
        key_fields = {} if executable is None else {"executable_sha256": executable}
    record = {
        "record_version": 2,
        "key": key,
        "key_fields": key_fields,
        "rows": sorted([list(row) for row in rows]),
        "attempts": [attempt],
        "status": status,
        "output_kept": False,
        "reductions": {identity: {"written_utc": "2026-11-24T00:00:00+00:00"}},
        "reduction_failures": {},
    }
    (directory / "record.json").write_text(json.dumps(record, indent=2))
    reduction = {
        "identity": identity,
        "definition": definition or {},
        "code": {},
        "run": {},
        "statistics": statistics,
    }
    (directory / "reductions" / f"{identity}.json").write_text(json.dumps(reduction, indent=2))


MALFORMED_ATTEMPTS = {
    "missing": None,
    "empty": [],
    "not a list": {"status": "verified"},
    "a non-mapping entry": ["verified"],
    "an entry without a status": [{"failed_reduction": None}],
}
"""The shapes of a record's ``attempts`` that cannot be read, by name (``missing`` deletes the
key); each is a failed key, named, wherever a record's attempts are read."""


def malform_record(store: Path, key: str, shape: str) -> bytes:
    """Rewrite ``<store>/runs/<key>/record.json`` with its ``attempts`` in the named
    :data:`MALFORMED_ATTEMPTS` shape, every other field kept; return the bytes written."""
    path = Path(store) / "runs" / key / "record.json"
    record = json.loads(path.read_text())
    if shape == "missing":
        record.pop("attempts")
    else:
        record["attempts"] = json.loads(json.dumps(MALFORMED_ATTEMPTS[shape]))
    data = (json.dumps(record, indent=2) + "\n").encode("utf-8")
    path.write_bytes(data)
    return data


def save_fixture_emulator(
    spec,
    functions: dict,
    *,
    points: int = 32,
    seed: int = 0,
    noise_sd: float = 0.01,
    reducer_identity: str | None = None,
) -> str:
    """Fit an emulator of ``spec``'s inputs to analytic functions and save it in its store.

    The training inputs are ``points`` scrambled Sobol points (``seed``) over the unit cube of
    :func:`mimic_bench.training.input_names` (the store need hold no run); column ``(statistic,
    label)`` of ``functions`` is its function of a mapping from input name to the points' values,
    plus Gaussian noise of standard deviation ``noise_sd`` (declared as V). The emulator records
    ``reducer_identity`` (the spec's current reducer-set identity when None) and no training
    runs. Returns its id.
    """
    from mimic_bench.component_contracts import TargetColumn
    from mimic_bench.multi_emulator import FitSettings, fit_emulator, save_emulator
    from mimic_bench.reduction import reducer_set_identity
    from mimic_bench.training import TrainingData, input_names
    from scipy.stats import qmc

    inputs = input_names(spec)
    X = qmc.Sobol(len(inputs), scramble=True, rng=seed).random(points)
    values = dict(zip(inputs, X.T, strict=True))
    rng = np.random.default_rng(seed)
    names = list(functions)
    Y = np.column_stack(
        [functions[name](values) + rng.normal(0.0, noise_sd, points) for name in names]
    )
    if reducer_identity is None:
        reducer_identity = reducer_set_identity(spec)
    data = TrainingData(
        sets=("fixture",),
        inputs=inputs,
        X=X,
        Y=Y,
        V=np.full(Y.shape, noise_sd**2),
        columns=tuple(
            TargetColumn(label, statistic, statistic, None, None) for statistic, label in names
        ),
        runs=(),
        excluded=(),
        supported=(True,) * len(names),
        unsupported=(),
        floored=(0,) * len(names),
        reducer_set_identity=reducer_identity,
        code={},
        identity="1" * 64,
    )
    Path(spec.store).mkdir(parents=True, exist_ok=True)
    return save_emulator(fit_emulator(data, FitSettings(restarts=1, seed=seed)), spec.store)


def run_named_set(spec, set_name: str, *, keep: int | None = None, **options):
    """Run the set ``set_name`` (a spec set or a stored proposed set) alone through
    :func:`mimic_bench.store.run_round`, as the ``run`` command does, with ``keep`` as its
    ``--keep`` and ``options`` passed on; return the set's :class:`~mimic_bench.store.SetRun`."""
    from mimic_bench.store import RoundSet, run_round

    return run_round(spec, [RoundSet(set_name, keep=keep)], **options).sets[set_name]


SUMMARY_LINE = re.compile(
    r"reused (\d+), reduced from kept output (\d+), run (\d+), failed (\d+), "
    r"skipped failed (\d+)"
)
"""The ``run`` command's closing line, the one place a test reads its wording."""


def summary_lines(out: str) -> list[dict[str, int]]:
    """The counts on each summary line of ``out`` (:data:`SUMMARY_LINE`), in order: ``reused``,
    ``reduced`` (from kept output), ``run``, ``failed`` and ``skipped`` (failed)."""
    names = ("reused", "reduced", "run", "failed", "skipped")
    return [dict(zip(names, map(int, found))) for found in SUMMARY_LINE.findall(out)]


def summary_counts(out: str) -> dict[str, int]:
    """The counts on the one summary line of ``out``."""
    [counts] = summary_lines(out)
    return counts


def minimise(objective, bounds, size, generations, starts, seed) -> SwarmResult:
    """A :class:`~mimic_bench.swarm.Swarm` run to its result, each generation's points scored by
    one call ``objective(points)``."""
    swarm = Swarm(bounds, size, generations, starts, seed)
    while (X := swarm.ask()) is not None:
        swarm.tell(objective(X.copy()))
    return swarm.result()
