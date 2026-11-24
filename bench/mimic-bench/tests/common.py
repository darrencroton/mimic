"""Shared helpers of the bench's unittest suite: paths, the shipped spec, the Mimic checkout.

Helper module, not a test module. Test modules put the package directory on ``sys.path`` and
import what they need from here. It holds what a shared fixture module would:

* :data:`BENCH_DIR` is ``bench/mimic-bench`` (where the shipped spec and constraint table
  live); :data:`REPO_ROOT` is the Mimic repository the bench lives in.
* :func:`shipped_spec` loads the shipped spec once; :func:`raw_spec` gives a fresh mutable copy of
  its parsed YAML.
* :func:`require_mimic_executable` skips a test, naming the reason, when ``./mimic`` is not built
  or the simulation's tree files are absent; :func:`fake_mimic_root` builds a stand-in Mimic root
  for the tests that must run without them, optionally carrying a calibration spec's files
  (:func:`add_calibration_files`); :func:`fake_calibration_mimic_script` is a ``./mimic`` for it
  that writes a synthetic verified output (:func:`run_fake_mimic`).
* :func:`load_template` and :func:`load_constraint_table` read a run-file template or a constraint
  table from a path, as the package parses them from bytes.
* :class:`BenchTestCase` switches the ``analyse`` stage's figure rendering off for every test
  except one decorated with :func:`renders_figures`.
* :func:`assert_approx` compares numbers to a relative and an absolute tolerance, whichever is
  larger.
* :func:`write_synthetic_output` writes a Mimic HDF5 output (master file, ``RunProperties`` and
  ``metadata/output_schema.json``) in the layout Mimic's ``hdf5_reader`` reads.
* :func:`tmp_path` and :func:`module_tmp_path` give a temporary directory removed at the end of
  the test, the class or the module.
* :func:`write_store_design` and :func:`write_store_run` write a calibration run store by hand (a
  design set's CSV; a run's ``record.json`` and its reduction under a reducer-set identity), for
  the tests that read a store without running anything.
* :func:`save_fixture_emulator` fits an emulator of a spec's inputs to analytic functions of them
  and saves it in the spec's store, for the tests that need a stored emulator with known inputs.
"""

import copy
import functools
import hashlib
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import h5py
import numpy as np
import yaml

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from mimic_bench.capture import CaptureError, tree_files  # noqa: E402
from mimic_bench.constraints import ConstraintTable, parse_constraint_table  # noqa: E402
from mimic_bench.runfile import parse_template  # noqa: E402
from mimic_bench.spec import Spec, load_spec  # noqa: E402
from mimic_bench.statistics import HELPER_DIRECTORY, HELPER_MODULES  # noqa: E402

BENCH_DIR = Path(__file__).resolve().parents[1]
"""``bench/mimic-bench``: the bench's own directory."""

REPO_ROOT = Path(__file__).resolve().parents[3]
"""The Mimic repository the bench lives in (``bench/mimic-bench/tests/common.py``)."""

SHIPPED_SPEC = BENCH_DIR / "specs" / "sage16-smf.yaml"
"""The spec the bench ships."""


@functools.cache
def shipped_spec() -> Spec:
    """The shipped spec, loaded and validated once per process."""
    return load_spec(SHIPPED_SPEC)


def raw_spec() -> dict:
    """A fresh, mutable copy of the shipped spec as parsed YAML."""
    return copy.deepcopy(yaml.safe_load(SHIPPED_SPEC.read_text()))


def mimic_root() -> Path:
    """The Mimic checkout the bench lives in, for tests that read its files but run nothing."""
    return REPO_ROOT


def require_mimic_executable() -> Path:
    """Return the Mimic root, or skip the calling test when it cannot run ``./mimic`` here.

    Skips, with the reason, when ``<root>/mimic`` is not an executable file or when a tree file
    of the shipped spec's simulation (:func:`mimic_bench.capture.tree_files` of its
    ``simulation_info.yaml``) is absent.

    Raises:
        unittest.SkipTest: Always, when the executable or the tree files are missing.
    """
    executable = REPO_ROOT / "mimic"
    if not (executable.is_file() and os.access(executable, os.X_OK)):
        raise unittest.SkipTest(f"{executable} is not built (run make): this test runs it")
    info_path = REPO_ROOT / "simulations" / shipped_spec().simulation / "simulation_info.yaml"
    try:
        info = yaml.load(info_path.read_text(), Loader=yaml.BaseLoader)["input"]
        directory, names = tree_files(REPO_ROOT, info)
    except (OSError, yaml.YAMLError, KeyError, TypeError, CaptureError) as exc:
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
    directory: Path, script: str, template_extra: str = "", *, calibration_spec: Path | None = None
) -> Path:
    """A stand-in Mimic root under ``directory``, with ``script`` as ``./mimic``.

    It holds copies of the files ``prepare`` reads (the shipped spec's template, with
    ``template_extra`` appended, the simulation's ``simulation_info.yaml`` and Mimic's helper
    modules) and an empty file for each tree file of the simulation's range.

    With ``calibration_spec`` (a calibration spec file), it also holds what that spec is loaded
    and run against (:func:`add_calibration_files`): its template, its model's
    ``parameter_ranges.yaml``, its simulation's ``simulation_info.yaml`` and scale-factor list,
    its statistics' table targets' tables, its extension files, and an empty tree file for each
    file of its box.
    """
    spec = shipped_spec()
    root = directory / "root"
    helpers = [(HELPER_DIRECTORY / f"{name}.py").as_posix() for name in HELPER_MODULES]
    simulation_info = f"simulations/{spec.simulation}/simulation_info.yaml"
    for relative in (spec.run_file.template, simulation_info, *helpers):
        (root / relative).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPO_ROOT / relative, root / relative)
    template = root / spec.run_file.template
    template.write_text(template.read_text() + template_extra)
    info = yaml.load((root / simulation_info).read_text(), Loader=yaml.BaseLoader)["input"]
    trees, names = tree_files(root, info)
    trees.mkdir(parents=True)
    for name in names:
        (trees / name).write_bytes(b"")
    if calibration_spec is not None:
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


def run_fake_mimic(arguments: list[str]) -> int:
    """Act as ``./mimic -q <run file>`` in a fake root (the working directory): write an output.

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
    the reduction is refused), ``commit=<text>`` (that git commit recorded), ``version=<text>``
    (that version recorded, the commit unchanged), ``touch_tree``
    (append a byte to the first tree file of the box) or ``sleep`` (sleep 60 s first).
    """
    run_file = Path(arguments[-1])
    data = run_file.read_bytes()
    document = yaml.load(data.decode("utf-8"), Loader=yaml.BaseLoader)
    root = Path.cwd()
    mode_path = root / FAKE_MIMIC_MODE
    mode = mode_path.read_text().strip() if mode_path.exists() else ""
    with (root / FAKE_MIMIC_RUNS).open("a") as log:
        log.write(f"{run_file}\n")
    print(f"fake mimic: {run_file} (mode {mode or 'none'})")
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
    seed = int(digest.hexdigest()[:8], 16)
    scale = 1.0 + (seed % 1000) / 1000.0
    snapshots = [int(snapshot) for snapshot in document["output"]["snapshot_list"]]
    arrays = {snapshot: _fake_galaxies(seed + snapshot, scale) for snapshot in snapshots}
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
    commit = mode.partition("=")[2] if mode.startswith("commit=") else FAKE_COMMIT
    version = mode.partition("=")[2] if mode.startswith("version=") else FAKE_VERSION
    version_info = {
        "version": version,
        "git_commit": commit,
        "parameters": {"file_path": str(run_file), "parameter_md5_checksum": checksum},
    }
    (output / "metadata" / "version_info.json").write_text(json.dumps(version_info, indent=2))
    return 0


def load_template(path: Path) -> dict:
    """A run-file template read from ``path`` (``parse_template`` of its bytes)."""
    return parse_template(Path(path).read_bytes(), Path(path))


def load_constraint_table(path: Path) -> ConstraintTable:
    """A constraint table read from ``path`` (``parse_constraint_table`` of its bytes)."""
    return parse_constraint_table(Path(path).read_bytes(), Path(path))


def renders_figures(test):
    """Mark a test method as one that draws the ``analyse`` stage's figures for real."""
    test.renders_figures = True
    return test


class BenchTestCase(unittest.TestCase):
    """A TestCase that skips the ``analyse`` stage's figures unless the test asks for them.

    Drawing the figures starts a subprocess that builds matplotlib's font cache in a fresh
    configuration directory, which takes seconds a run; the stage's tests that are not about the
    figures would pay it each time. A method decorated with :func:`renders_figures` gets the real
    rendering. Fixtures built in ``setUpClass`` or ``setUpModule`` run before this patch and so
    render for real, which is where their tests expect it.
    """

    def setUp(self) -> None:
        """Replace ``mimic_bench.figures.render_figures`` with a no-op unless the test is marked."""
        super().setUp()
        method = getattr(self, self._testMethodName)
        if not getattr(method, "renders_figures", False):
            import mimic_bench.figures as figures

            patcher = mock.patch.object(figures, "render_figures", lambda tables, directory: [])
            patcher.start()
            self.addCleanup(patcher.stop)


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
    """Write ``<store>/designs/<set>.csv``, the design the spec builds for ``set_name``, as the
    ``run`` command stores it; return its rows."""
    from mimic_bench.design import sobol_design, sobol_design_text

    design = sobol_design(spec, set_name)
    path = Path(store) / "designs" / f"{set_name}.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(sobol_design_text(design))
    return list(design.rows)


def write_proposed_design(spec, set_name: str, points, seed: int = 0, provenance=None):
    """Build and store, holding the store lock, the proposed set ``set_name`` of ``spec`` at unit
    ``points`` (:func:`mimic_bench.design.proposed_design`, inert draw seeded by ``seed``), with
    ``provenance`` (a fixed test record when None); return the stored design."""
    from mimic_bench.design import proposed_design
    from mimic_bench.store import StoreLock, store_proposed_design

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
) -> None:
    """Write one stored run by hand: ``<store>/runs/<key>/record.json`` listing ``rows`` (``(set,
    row id)`` pairs) with one attempt of ``status`` (and ``failed_reduction``), and its reduction
    under ``identity`` holding ``statistics`` (per statistic name, its stored mapping, NaN written
    as None) and ``definition`` (the reducer set's definition; empty when None), as the store
    writes them (a record version 2 layout, trimmed to what readers use).
    """
    directory = Path(store) / "runs" / key
    (directory / "reductions").mkdir(parents=True, exist_ok=True)
    attempt = {"status": status, "failed_reduction": failed_reduction}
    record = {
        "record_version": 2,
        "key": key,
        "key_fields": {},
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
    from mimic_bench.statistics import load_mimic_helpers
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
        reducer_identity = reducer_set_identity(spec, load_mimic_helpers(spec.repo_root))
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
