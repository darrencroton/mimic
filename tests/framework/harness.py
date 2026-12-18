"""
Test Harness Utilities for Mimic

Centralized test utilities for integration and scientific testing.
Eliminates code duplication across test files.

"""

import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import namedtuple
from pathlib import Path

import yaml

from .markers import TestNotApplicable, TestSkipped

# Repository paths
REPO_ROOT = Path(__file__).parent.parent.parent
TEST_DATA_DIR = REPO_ROOT / "tests" / "data"
MIMIC_EXE = REPO_ROOT / "mimic"

# Single source of truth for Makefile DEFAULT_* parsing lives with the
# generator scripts' discovery helpers.
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from discovery import (
    makefile_default,
    module_system_dir,
    package_is_horizontal,
    package_test_config,
)


def compiled_model():
    """Return the model selected for this test run."""
    return os.environ.get("MODEL") or makefile_default("DEFAULT_MODEL", "sage16")


def compiled_simulation():
    """Return the simulation property package selected for this test run."""
    return (
        os.environ.get("SIMULATION")
        or os.environ.get("SIM")
        or makefile_default("DEFAULT_SIMULATION", "mini-millennium")
    )


def selected_package_is_horizontal():
    """Whether the selected simulation package declares ``processing_order: horizontal``.

    Read from the package's own metadata (discovery.package_processing_order), never
    from its name, so a new horizontal package is recognised without an edit here.
    """
    return package_is_horizontal(compiled_simulation())


def selected_package_test_config():
    """Return the selected package's committed ``_tests/input/test_simulation.yaml``, or None."""
    return package_test_config(compiled_simulation())


def not_applicable_if_selected_package_is_horizontal(needs):
    """Raise TestNotApplicable when the selected package is horizontal, naming the need.

    The one guard for tests that inherently need the vertical path: binary galaxy output,
    ``--skip`` resume, an input file range, forest partitioning, MPI ranks or a vertical
    reader. A horizontal run is HDF5-only and has none of these, so such a test does not
    apply there: the outcome is NA (not a SKIP), a deterministic consequence of the package's
    kind. ``needs`` completes the sentence "this test needs ...".
    """
    if selected_package_is_horizontal():
        raise TestNotApplicable(
            f"selected package {compiled_simulation()} is horizontal; this test needs {needs}, "
            f"which only a vertical package has"
        )


def default_model():
    """Return the Makefile default model package used by committed baselines."""
    return makefile_default("DEFAULT_MODEL", "sage16")


def default_simulation():
    """Return the Makefile default simulation package used by committed baselines."""
    return makefile_default("DEFAULT_SIMULATION", "mini-millennium")


def is_default_baseline_combo():
    """Whether the selected build matches the committed baseline package pair."""
    return compiled_model() == default_model() and compiled_simulation() == default_simulation()


def fixture_output_field_names():
    """Return the test fixtures' output field names, in declaration order.

    The framework test fixtures' galaxy properties
    (``src/module_system/test_fixture/test_properties.yaml``) are appended after
    every model property in a test build, which is what every test tier runs, so a
    test build's output schema is the production schema followed by these names in
    this order. Read from the YAML itself rather than discovery's
    ``test_property_files()``, which is empty unless ``MIMIC_TEST_BUILD`` is set in
    the test's own environment.

    Returns:
        tuple[str, ...]: Names of the fixture properties with a truthy ``output``, the
        generator's own rule.
    """
    path = module_system_dir() / "test_fixture" / "test_properties.yaml"
    with open(path, encoding="utf-8") as handle:
        data = yaml.safe_load(handle) or {}
    return tuple(prop["name"] for prop in data.get("galaxy_properties", []) if prop.get("output"))


def _name_difference(names_now, expected):
    """Describe how two name lists differ: the set differences, or the first differing position.

    When both lists hold the same names, the set differences are empty, so the
    first position where the order differs is named instead.
    """
    only_now = sorted(set(names_now) - set(expected))
    only_expected = sorted(set(expected) - set(names_now))
    if only_now or only_expected:
        return f"Only in current: {only_now}\nOnly in expected: {only_expected}"
    names_now, expected = tuple(names_now), tuple(expected)
    index = next(
        (i for i, (now, want) in enumerate(zip(names_now, expected, strict=False)) if now != want),
        min(len(names_now), len(expected)),
    )
    current = names_now[index] if index < len(names_now) else "<end of list>"
    wanted = expected[index] if index < len(expected) else "<end of list>"
    return (
        f"Same names in a different order: first difference at position {index}, "
        f"current {current!r}, expected {wanted!r}"
    )


def check_output_names(names_now, names_ref, where=""):
    """Assert a test build's output names are the baseline's followed by the fixture outputs.

    A test build appends the test fixtures' output fields after every production
    field, so any other difference (a production field added, removed, renamed or
    moved) is a schema change the baseline does not cover. Output that holds exactly
    the baseline's names came from a production binary, which these tests do not
    accept, and the failure says so.

    Args:
        names_now: The run's output field names, in order.
        names_ref: The committed baseline's output field names, in order.
        where: Optional prefix naming what was checked (for example ``"snapshot 16: "``).

    Raises:
        AssertionError: naming the difference when the names are not the expected ones.
    """
    fixture_names = fixture_output_field_names()
    expected = tuple(names_ref) + fixture_names
    if tuple(names_now) == expected:
        return
    if tuple(names_now) == tuple(names_ref):
        # The runner reports a failure's first line, so the explanation leads.
        headline = (
            f"{where}the output schema holds none of the test fixtures' output fields "
            f"{list(fixture_names)}: the binary is a production build, and this test expects a "
            "test build (make TEST_BUILD=yes)."
        )
    else:
        headline = (
            f"{where}output property names differ from the baseline's followed by the test "
            f"fixtures' output fields {list(fixture_names)}."
        )
    message = f"{headline}\n{_name_difference(names_now, expected)}"
    raise AssertionError(message)


def check_output_names_reject_doctoring(names_ref):
    """Assert check_output_names fails, naming the difference, on doctored name lists.

    The true list passes; a production field added, removed, renamed or moved, and
    fixture fields missing (a production binary), are each rejected.

    Args:
        names_ref: The committed baseline's output field names, in order.

    Returns:
        int: The number of doctored lists rejected.
    """
    names_ref = tuple(names_ref)
    fixture = fixture_output_field_names()
    assert len(names_ref) >= 2 and fixture, "need production and fixture names to doctor"

    check_output_names(names_ref + fixture, names_ref)

    middle = len(names_ref) // 2
    renamed = names_ref[:middle] + (names_ref[middle] + "Renamed",) + names_ref[middle + 1 :]
    swapped = (
        names_ref[: middle - 1]
        + (names_ref[middle], names_ref[middle - 1])
        + names_ref[middle + 1 :]
    )
    position = (
        f"first difference at position {middle - 1}, current {names_ref[middle]!r}, "
        f"expected {names_ref[middle - 1]!r}"
    )
    # (label, doctored current names, fragments the failure message must hold, fragments its
    # first line, which is all the test runner reports, must hold)
    doctored = [
        ("production field added", names_ref + ("DoctoredField",) + fixture, ["DoctoredField"], []),
        (
            "production field removed",
            names_ref[:middle] + names_ref[middle + 1 :] + fixture,
            [repr(names_ref[middle])],
            [],
        ),
        ("production field renamed", renamed + fixture, [names_ref[middle] + "Renamed"], []),
        ("production fields reordered", swapped + fixture, [position], []),
        # The first line lists the fixture names, so check the difference part, which
        # lists the missing names sorted, and, in the first line, the explanation.
        (
            "fixture fields missing",
            names_ref,
            [f"Only in expected: {sorted(fixture)}"],
            ["production build", "this test expects a test build"],
        ),
    ]
    for label, names_now, fragments, headline in doctored:
        try:
            check_output_names(names_now, names_ref)
        except AssertionError as exc:
            for fragment in fragments:
                assert fragment in str(exc), f"{label}: failure does not name {fragment}: {exc}"
            first_line = str(exc).splitlines()[0]
            for fragment in headline:
                assert fragment in first_line, f"{label}: first line lacks {fragment}: {exc}"
            continue
        raise AssertionError(f"{label}: the name check accepted a doctored name list")
    return len(doctored)


def schema_differences(fresh, baseline):
    """Return one line per difference between a fresh output schema and the committed baseline's.

    The schema's own content is compared: every top-level key, and every field's every key (type,
    offset, units, description, ...), so a changed unit or description is a difference. Three
    things are not content: ``source_md5``, a digest of the generator's build inputs; the test
    fixtures' fields, which a test build appends; and the record's byte size those fields grow.
    A key present on one side and absent on the other is a difference, even where the present value
    is null.
    """
    fixtures = set(fixture_output_field_names())

    class Absent:
        """Stand-in for a missing key, which no schema value (null included) equals."""

        def __repr__(self):
            return "<absent>"

    absent = Absent()

    def content(schema):
        top = {key: value for key, value in schema.items() if key not in ("source_md5", "fields")}
        top["record"] = {k: v for k, v in top["record"].items() if k != "binary_record_size"}
        fields = {f["name"]: f for f in schema["fields"] if f["name"] not in fixtures}
        return top, fields

    def line(where, then, now):
        return f"{where}: baseline {then!r}, fresh {now!r}"[:240]

    fresh_top, fresh_fields = content(fresh)
    base_top, base_fields = content(baseline)
    found = [
        line(key, base_top.get(key, absent), fresh_top.get(key, absent))
        for key in sorted(set(base_top) | set(fresh_top))
        if base_top.get(key, absent) != fresh_top.get(key, absent)
    ]
    for name in sorted(set(base_fields) | set(fresh_fields)):
        then, now = base_fields.get(name), fresh_fields.get(name)
        if then is None or now is None:
            side = "the baseline" if then is None else "the fresh schema"
            found.append(f"field {name}: absent from {side}")
            continue
        found.extend(
            line(f"field {name} {key}", then.get(key, absent), now.get(key, absent))
            for key in sorted(set(then) | set(now))
            if then.get(key, absent) != now.get(key, absent)
        )
    return found


def not_applicable_to_non_default_baseline():
    """Raise TestNotApplicable for default-package baseline regressions.

    The committed baselines belong to the Makefile's default MODEL/SIMULATION pair, so under
    any other pair the comparison does not apply (NA), however the test is registered.
    """
    raise TestNotApplicable(
        f"committed baseline is for MODEL={default_model()} "
        f"SIMULATION={default_simulation()}, but this run selected "
        f"MODEL={compiled_model()} SIMULATION={compiled_simulation()}"
    )


# Strict default tolerance for comparisons against a committed baseline. The
# baseline reproduces bit-for-bit on the platform that generated it, so the
# default is deliberately tight.
BASELINE_RTOL_DEFAULT = 1e-6

# Absolute floor for committed-baseline float comparisons. Sits well above the
# floating-point noise floor (~1e-13) yet well below the smallest physically
# meaningful field (~1e-7), so near-zero "dust" values are treated as equal
# instead of producing meaningless huge ratios.
BASELINE_ATOL_DEFAULT = 1e-10


def baseline_rtol(default=BASELINE_RTOL_DEFAULT):
    """Relative tolerance for comparisons against a committed baseline.

    Returns the strict ``default`` unless the ``MIMIC_BASELINE_RTOL`` environment
    variable overrides it. Use this only where a committed reference may not
    reproduce bit-for-bit across platforms (e.g. CI on a different compiler or
    libm); keep same-run equivalence checks (such as binary vs HDF5 from one run)
    at the strict default so they cannot be masked.
    """
    override = os.environ.get("MIMIC_BASELINE_RTOL")
    if override is None or override.strip() == "":
        return default
    try:
        value = float(override)
    except ValueError:
        raise ValueError(f"MIMIC_BASELINE_RTOL must be a number, got {override!r}")
    if not math.isfinite(value) or value < 0:
        raise ValueError(
            f"MIMIC_BASELINE_RTOL must be a finite, non-negative number, got {value!r}"
        )
    return value


def _generated_input_root():
    return (
        REPO_ROOT / "build" / "generated" / "test_inputs" / compiled_model() / compiled_simulation()
    )


def _run_test_input_generator():
    env = os.environ.copy()
    env.setdefault("MODEL", compiled_model())
    env.setdefault("SIMULATION", compiled_simulation())
    result = subprocess.run(
        ["python3", str(REPO_ROOT / "scripts" / "generate_test_inputs.py")],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(
            "Failed to generate test input files\n"
            f"STDOUT:\n{result.stdout}\nSTDERR:\n{result.stderr}"
        )


def _generated_input_manifest(root):
    """Return the generator's manifest for this selection, or None if absent or stale."""
    manifest_path = root / "manifest.json"
    if not manifest_path.exists():
        return None
    try:
        with manifest_path.open(encoding="utf-8") as handle:
            manifest = json.load(handle)
    except (OSError, json.JSONDecodeError):
        return None
    if (
        manifest.get("model") != compiled_model()
        or manifest.get("simulation") != compiled_simulation()
        or "run_files" not in manifest
    ):
        return None
    return manifest


def _ensure_generated_test_inputs():
    """
    Materialize generated run files for the selected MODEL/SIMULATION and return the manifest.

    Tests can be run directly by path, outside Make. In that case the generated
    input files may not exist yet, so the harness regenerates them on demand. The
    manifest lists the run files the generator wrote for the selected package kind;
    only those are trusted, so a file an earlier generation left behind is never used.
    """
    root = _generated_input_root()
    manifest = _generated_input_manifest(root)
    if manifest is not None and all((root / name).exists() for name in manifest["run_files"]):
        return manifest

    _run_test_input_generator()
    manifest = _generated_input_manifest(root)
    if manifest is None:
        raise RuntimeError(f"test input generator wrote no usable manifest under {root}")
    return manifest


def _generated_input(relative_parts, error_hint):
    """Return a generated test input file, or report why the selected package has none.

    Both outcomes are recorded by the generator rather than decided here. When the
    package's generic tier cannot run at all (the manifest's skip_reason, e.g. a
    horizontal package with no committed fixture) this raises TestSkipped: that is a
    coverage gap and stays loud. When the requested file does not exist for the
    package's kind (a horizontal package has no binary-output or UniqueGalaxyID run
    file of its own) it raises TestNotApplicable.
    """
    manifest = _ensure_generated_test_inputs()
    if manifest.get("skip_reason"):
        raise TestSkipped(manifest["skip_reason"])
    name = "/".join(relative_parts)
    path = _generated_input_root().joinpath(*relative_parts)
    if name not in manifest["run_files"]:
        if manifest.get("processing_order") == "horizontal":
            raise TestNotApplicable(
                f"selected package {compiled_simulation()} is horizontal; the generated run "
                f"file {name} exists only for vertical packages"
            )
        raise FileNotFoundError(f"{error_hint}: {path}")
    return path


def core_input_file(filename):
    """Return a generated core-owned test input file."""
    return _generated_input(("core", filename), "Generated core test input not found")


def default_run_file():
    """Return the generated core run file that runs on the selected package.

    ``test_binary.yaml`` for a vertical package, which keeps every existing default
    unchanged, and ``test_hdf5.yaml`` for a horizontal one, whose runs are HDF5-only.
    Use it for a test that needs *a* run and does not read the output format.
    """
    if selected_package_is_horizontal():
        return core_input_file("test_hdf5.yaml")
    return core_input_file("test_binary.yaml")


def shipped_run_file():
    """Return the committed run file of the selected model and simulation.

    ``models/<model>/input/<model>_<simulation>.yaml``, the file a user runs. A test that
    mirrors the shipped pipeline, parameters or output snapshots reads them from here, so that
    it follows the selected pair instead of assuming mini-Millennium's snapshot indices.

    Raises:
        TestSkipped: the selected pair ships no run file (the case applies but cannot run).
    """
    model = compiled_model()
    path = REPO_ROOT / "models" / model / "input" / f"{model}_{compiled_simulation()}.yaml"
    if not path.is_file():
        raise TestSkipped(f"selected pair ships no run file at {path.relative_to(REPO_ROOT)}")
    return path


def simulation_input_file(filename):
    """Return a generated input file owned by the selected simulation tests."""
    return _generated_input(
        ("simulations", compiled_simulation(), filename),
        f"Generated simulation test input (SIMULATION={compiled_simulation()}) not found",
    )


def ensure_output_dirs():
    """
    Create output directories if they don't exist

    Creates the binary and HDF5 output directories required by test parameter files.
    This ensures tests work correctly after make test-clean or in fresh clones.

    Usage:
        ensure_output_dirs()  # Call once at module level or in setUpClass
    """
    (TEST_DATA_DIR / "output" / "binary").mkdir(parents=True, exist_ok=True)
    (TEST_DATA_DIR / "output" / "hdf5").mkdir(parents=True, exist_ok=True)


def run_mimic(param_file, cwd=None, extra_args=None):
    """
    Execute Mimic with specified parameter file

    Args:
        param_file (str or Path): Path to parameter file
        cwd (str or Path): Working directory for execution (default: repo root)
        extra_args (list[str], optional): Additional command-line arguments before the parameter file.

    Returns:
        tuple: (returncode, stdout, stderr)

    Raises:
        FileNotFoundError: If Mimic executable not found

    Usage:
        returncode, stdout, stderr = run_mimic(core_input_file("test_binary.yaml"))
        assert returncode == 0, f"Mimic failed: {stderr}"
    """
    if cwd is None:
        cwd = REPO_ROOT

    if not MIMIC_EXE.exists():
        raise FileNotFoundError(
            f"Mimic executable not found at {MIMIC_EXE}. " f"Build it first with: make"
        )

    cmd = [str(MIMIC_EXE), "--verbose"]
    if extra_args is not None:
        cmd.extend(extra_args)
    cmd.append(str(param_file))

    result = subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True)

    return result.returncode, result.stdout, result.stderr


def run_mimic_fresh(param_file, expected_output=None, cwd=None, extra_args=None):
    """
    Run Mimic, always (re)generating output for the selected model.

    Unlike a bare ``run_mimic`` call guarded by ``if not output.exists()``, this
    helper removes any pre-existing ``expected_output`` first, then runs Mimic
    and asserts a clean exit. This prevents a stale output file from a previous
    run -- possibly produced by a different ``MODEL`` writing to the same shared
    output path -- from silently satisfying a later assertion (a false positive).

    Args:
        param_file (str or Path): Run/input YAML for the selected model.
        expected_output (str or Path, optional): The output file this test will
            validate. Removed before the run so a stale file cannot survive a
            failed or skipped regeneration.
        cwd (str or Path): Working directory for execution (default: repo root).
        extra_args (list[str], optional): Additional command-line arguments before the parameter file.

    Returns:
        tuple: (returncode, stdout, stderr) from the Mimic run.

    Usage:
        run_mimic_fresh(core_input_file("test_binary.yaml"), output_file)
    """
    if expected_output is not None:
        expected_output = Path(expected_output)
        if expected_output.exists():
            expected_output.unlink()

    returncode, stdout, stderr = run_mimic(param_file, cwd=cwd, extra_args=extra_args)
    assert returncode == 0, (
        f"Mimic execution failed (rc={returncode})\n" f"STDOUT:\n{stdout}\nSTDERR:\n{stderr}"
    )
    return returncode, stdout, stderr


#: One finished Mimic run: its exit status, captured output and output directory.
MimicRun = namedtuple("MimicRun", "returncode stdout stderr output_dir")


class SharedRuns:
    """
    Run each named Mimic configuration once and share the result between test cases.

    A test file whose cases assert different things about the same configuration
    declares one instance at module level and asks it for the run by name. The
    first request runs Mimic; later requests return the same result. Asking for a
    name again with a different configuration is an error, so two cases cannot
    share a run by accident.

    Usage:
        RUNS = SharedRuns()

        def test_cold_gas_forms():
            run = RUNS.run("cooling_chain", phase_config=CHAIN, model_params=PARAMS)
            assert run.returncode == 0, run.stderr
            halos, _metadata = load_binary_halos(run.output_dir / "model_z0.000_0")

        def main():
            try:
                return run_test_suite([test_cold_gas_forms], "My module")
            finally:
                RUNS.cleanup()
    """

    def __init__(self):
        self._runs = {}
        self._temp_dirs = []

    def run(self, name, **config):
        """
        Return the run called `name`, executing it on first request.

        Args:
            name (str): Name of the configuration, also its output directory name
            **config: Keyword arguments of create_test_param_file()

        Returns:
            MimicRun: (returncode, stdout, stderr, output_dir)
        """
        if name in self._runs:
            cached_config, result = self._runs[name]
            if cached_config != config:
                raise ValueError(f"run '{name}' was already made with a different configuration")
            return result

        param_file, output_dir, temp_dir = create_test_param_file(output_name=name, **config)
        self._temp_dirs.append(temp_dir)
        returncode, stdout, stderr = run_mimic(param_file)
        result = MimicRun(returncode, stdout, stderr, output_dir)
        self._runs[name] = (config, result)
        return result

    def cleanup(self):
        """Remove every run's temporary directory."""
        for temp_dir in self._temp_dirs:
            shutil.rmtree(temp_dir, ignore_errors=True)
        self._runs.clear()
        self._temp_dirs.clear()


def resolve_sim_config_path(sim_config_path, param_file):
    """
    Resolve a ``simulation.config`` path identically across harness code paths.

    Absolute paths are used as-is. Relative paths are tried against the repo
    root first, then against the parameter file's parent directory. This matches
    runtime behaviour and lets model-local input YAMLs reference their
    simulation config relative to either location.

    Args:
        sim_config_path (str or Path): The ``simulation.config`` value from a run file.
        param_file (str or Path): The run file the config path was read from.

    Returns:
        Path: Resolved simulation config path.
    """
    sim_config_path = Path(sim_config_path)
    if sim_config_path.is_absolute():
        return sim_config_path
    resolved = REPO_ROOT / sim_config_path
    if not resolved.exists():
        resolved = Path(param_file).parent / sim_config_path
    return resolved


def final_snapshot_index_from_a_list(a_list_path):
    """Infer the last snapshot index from a Mimic scale-factor list."""
    expansion_factors = []
    with Path(a_list_path).open() as handle:
        for line_number, raw_line in enumerate(handle, start=1):
            line = raw_line.split("#", 1)[0].strip()
            if not line:
                continue

            try:
                scale_factor = float(line)
            except ValueError as exc:
                raise ValueError(
                    f"Invalid scale factor in '{a_list_path}' at line {line_number}"
                ) from exc

            if not math.isfinite(scale_factor):
                raise ValueError(
                    f"Scale factor in '{a_list_path}' at line {line_number} must be finite"
                )
            if scale_factor <= 0:
                raise ValueError(
                    f"Scale factor in '{a_list_path}' at line {line_number} must be positive"
                )
            if expansion_factors and scale_factor <= expansion_factors[-1]:
                raise ValueError(
                    f"Scale factors in '{a_list_path}' must be strictly increasing; "
                    f"line {line_number} is not greater than the previous snapshot"
                )

            expansion_factors.append(scale_factor)

    if not expansion_factors:
        raise ValueError(f"Snapshot scale-factor list '{a_list_path}' is empty")

    return len(expansion_factors) - 1


def read_param_file(param_file):
    """
    Read YAML parameter file and return as dictionary

    Parses a Mimic YAML parameter file and returns key-value pairs.

    Args:
        param_file (str or Path): Path to YAML parameter file

    Returns:
        dict: Parameter name -> value mapping

    Usage:
        params = read_param_file(core_input_file("test_binary.yaml"))
        output_dir = params['OutputDir']
        hubble_h = float(params['Hubble_h'])
    """
    param_file = Path(param_file)

    with open(param_file, "r") as f:
        config = yaml.safe_load(f)

    sim_config = {}
    sim_config_path = config.get("simulation", {}).get("config")
    if sim_config_path:
        sim_config_path = resolve_sim_config_path(sim_config_path, param_file)
        with open(sim_config_path, "r") as f:
            sim_config = yaml.safe_load(f) or {}

    # Flatten hierarchical structure
    params = {}
    if "output" in config:
        params["OutputDir"] = config["output"].get("output_directory", "./")
        params["OutputFileBaseName"] = config["output"].get("output_filename", "model")
        params["OutputFormat"] = config["output"].get("output_format", "binary")

    input_config = dict(sim_config.get("input", {}) or {})
    input_config.update(config.get("input", {}) or {})
    if input_config:
        params["FirstFile"] = str(input_config.get("first_file", 0))
        params["LastFile"] = str(input_config.get("last_file", 0))
        params["TreeName"] = input_config.get("tree_name", "")
        params["TreeType"] = input_config.get("tree_type", "lhalo_binary")
        params["SimulationDir"] = input_config.get("simulation_dir", "./")
        params["FileWithSnapList"] = input_config.get("snapshot_list_file", "")
        a_list_path = Path(params["FileWithSnapList"])
        if not a_list_path.is_absolute():
            a_list_path = REPO_ROOT / a_list_path
        params["LastSnapshotNr"] = str(final_snapshot_index_from_a_list(a_list_path))

    def scalar_value(value):
        if isinstance(value, dict):
            return value.get("value", 0.0)
        return value

    simulation_config = sim_config.get("simulation", config.get("simulation", {}))
    if simulation_config:
        params["BoxSize"] = str(scalar_value(simulation_config.get("box_size", 0.0)))
        params["PartMass"] = str(scalar_value(simulation_config.get("particle_mass", 0.0)))
        if "cosmology" in simulation_config:
            params["Omega"] = str(simulation_config["cosmology"].get("omega_matter", 0.0))
            params["OmegaLambda"] = str(simulation_config["cosmology"].get("omega_lambda", 0.0))
            params["Hubble_h"] = str(simulation_config["cosmology"].get("hubble_h", 0.0))

    return params


def input_tree_file_for_run(param_file, file_number=None):
    """Return the tree file path used by a generated run file.

    This mirrors the run-time config load order: simulation config defaults are
    loaded first, then any run-file input overrides apply on top.
    """
    params = read_param_file(param_file)
    if file_number is None:
        file_number = int(params["FirstFile"])

    simulation_dir = Path(params["SimulationDir"])
    if not simulation_dir.is_absolute():
        simulation_dir = REPO_ROOT / simulation_dir
    return simulation_dir / f"{params['TreeName']}.{file_number}"


def create_test_param_file(
    output_name,
    phase_config=None,
    model_params=None,
    first_file=None,
    last_file=None,
    ref_param_file=None,
    temp_dir=None,
    output_format=None,
    substeps=None,
    timestep_scheme=None,
    min_dynamic_substeps=None,
    max_dynamic_substeps=None,
    snapshot_list=None,
    rate_integration=None,
):
    """
    Create a test YAML parameter file with multi-phase module configuration

    Generates a YAML parameter file for testing, based on a reference parameter file
    with custom module configuration and file range.

    Args:
        output_name (str): Name for output directory (created in temp_dir)
        phase_config (dict): Pipeline configuration. 'pre_timestep' and
                            'post_timestep' are the fixed lifecycle phases and
                            'post_snapshot' is the fixed snapshot-wide phase
                            (emitted after post_timestep; entries use
                            'process_snapshot'); every other key is a user-named
                            substep phase emitted under 'phases:' in declaration
                            order.
                            Format: {
                                'pre_timestep': [('module1', 'process_full_halo')],
                                'galaxy_physics': [('module3', 'process_by_galaxy')],
                                'satellite_mergers': [('module5', 'process_full_halo')],
                                'post_timestep': [('module6', 'process_full_halo')]
                            }
                            Each tuple is (module_name, processing_mode) where processing_mode is
                            'process_full_halo', 'process_per_event', or 'process_by_galaxy'
                            ('process_snapshot' is used only under 'post_snapshot'; a
                            user-named phase whose entries are all 'process_rates' is the
                            run's one rate phase)
        model_params (dict): Dict of {parameter_name: value} for modules.parameters section
        first_file (int): First file to process (default: keep the reference run file's)
        last_file (int): Last file to process (default: keep the reference run file's)
                         Written into the generated run file's input: section, which
                         takes precedence over the simulation config, and into the
                         generated simulation config alongside it.
                         A horizontal package has no input file range: a single-file
                         request (0..0) is not written, and any other range skips the
                         test (TestNotApplicable), since only the vertical readers have one.
        ref_param_file (str or Path): Reference YAML parameter file
                                      (default: default_run_file(), the generated core
                                      run file that runs on the selected package)
        temp_dir (str or Path): Temporary directory for outputs (default: create new)
        output_format (str): Output format override ('binary' or 'hdf5', default: from ref file)
        substeps (int, optional): SubSteps override (default: value from ref file, or 1)
        timestep_scheme (str, optional): TimestepScheme override (default: value from ref file)
        min_dynamic_substeps (int, optional): MinDynamicSubsteps override (emitted only when given)
        max_dynamic_substeps (int, optional): MaxDynamicSubsteps override (default: from ref file)
        snapshot_list (list[int], optional): Output snapshots (default: the ref file's list)
        rate_integration (dict, optional): The modules.rate_integration section, emitted
                                           verbatim when given (keys scheme,
                                           relative_tolerance, absolute_tolerance,
                                           max_steps_per_segment, max_rejections_per_step,
                                           check_purity); omitted otherwise, so the defaults
                                           apply

    Returns:
        tuple: (param_file_path, output_dir_path, temp_dir_path)
               - param_file_path: Path to created parameter file
               - output_dir_path: Path to output directory
               - temp_dir_path: Path to temporary directory (for cleanup)

    Usage:
        # Physics-free mode
        param_file, output_dir, temp_dir = create_test_param_file("test_run")

        # Multi-phase configuration (preferred; use modules from the selected model)
        param_file, output_dir, temp_dir = create_test_param_file(
            output_name="infall_test",
            phase_config={
                'pre_timestep': [('my_prepare_module', 'process_full_halo')],
                'galaxy_physics': [('my_process_module', 'process_by_galaxy')],
                'satellite_mergers': [],
                'post_timestep': []
            },
            model_params={
                "GlobalBaryonFraction": 0.17
            },
            first_file=0,
            last_file=0
        )

        # Cleanup when done
        import shutil
        shutil.rmtree(temp_dir)
    """
    # Set defaults
    horizontal = selected_package_is_horizontal()
    if horizontal and (first_file, last_file) not in ((None, None), (0, 0)):
        not_applicable_if_selected_package_is_horizontal(
            f"an input file range ({first_file}..{last_file}) across several tree files"
        )
    if ref_param_file is None:
        ref_param_file = default_run_file()
    if temp_dir is None:
        temp_dir = tempfile.mkdtemp(prefix="mimic_test_")
    else:
        temp_dir = Path(temp_dir)

    # Read reference parameter file (YAML)
    with open(ref_param_file, "r") as f:
        config = yaml.safe_load(f)

    # Create output directory
    output_dir = Path(temp_dir) / output_name
    output_dir.mkdir(parents=True, exist_ok=True)

    # Update run configuration
    config["output"]["output_directory"] = str(output_dir)
    if output_format is not None:
        config["output"]["output_format"] = output_format  # Override format if specified
    if snapshot_list is not None:
        config["output"]["snapshot_list"] = [int(snapshot) for snapshot in snapshot_list]

    sim_config_path = resolve_sim_config_path(config["simulation"]["config"], ref_param_file)
    with open(sim_config_path, "r") as f:
        sim_config = yaml.safe_load(f)
    # The horizontal reader derives its file set from the snapshot list, so the
    # single-file request every test makes by convention has nothing to set there.
    # A run file's input: range takes precedence over the simulation config's, so a
    # requested range goes into both, keeping the two in agreement.
    for key, value in (("first_file", first_file), ("last_file", last_file)):
        if value is not None and not horizontal:
            sim_config["input"][key] = value
            if not isinstance(config.get("input"), dict):  # absent, or a blank `input:`
                config["input"] = {}
            config["input"][key] = value

    generated_sim_config = Path(temp_dir) / f"{output_name}_simulation.yaml"
    with open(generated_sim_config, "w") as f:
        yaml.dump(sim_config, f, default_flow_style=False, sort_keys=False)
    config["simulation"]["config"] = str(generated_sim_config)

    # Set SubSteps (default to 1 if not in reference file; explicit override wins)
    if "SubSteps" not in config:
        config["SubSteps"] = 1
    if substeps is not None:
        config["SubSteps"] = int(substeps)
    if timestep_scheme is not None:
        config["TimestepScheme"] = str(timestep_scheme)
    if min_dynamic_substeps is not None:
        config["MinDynamicSubsteps"] = int(min_dynamic_substeps)
    if max_dynamic_substeps is not None:
        config["MaxDynamicSubsteps"] = int(max_dynamic_substeps)

    # Rebuild the modules section in the current named-substep-phase form:
    #   pre_timestep (lifecycle) -> phases: { <name>: [...] } -> post_timestep
    #   -> post_snapshot (snapshot-wide).
    # Any phase_config key other than these three fixed keys is a user-named
    # substep phase and is emitted under 'phases:' in declaration order.
    def _entries(items):
        return [{module_name: processing_mode} for module_name, processing_mode in items]

    modules_section = {}
    if phase_config is not None:
        pre = phase_config.get("pre_timestep", [])
        post = phase_config.get("post_timestep", [])
        post_snapshot = phase_config.get("post_snapshot", [])
        if pre:
            modules_section["pre_timestep"] = _entries(pre)

        phases = {}
        for phase_name, phase_modules in phase_config.items():
            if phase_name in ("pre_timestep", "post_timestep", "post_snapshot"):
                continue
            if phase_modules:
                phases[phase_name] = _entries(phase_modules)
        if phases:
            modules_section["phases"] = phases

        if post:
            modules_section["post_timestep"] = _entries(post)
        if post_snapshot:
            modules_section["post_snapshot"] = _entries(post_snapshot)
    # else: physics-free mode — leave modules with no phases

    if rate_integration is not None:
        modules_section["rate_integration"] = rate_integration

    config["modules"] = modules_section

    # Initialize modules.parameters section if model_params provided
    if model_params:
        if "parameters" not in config["modules"]:
            config["modules"]["parameters"] = {}
        for param_name, value in model_params.items():
            # Try to convert to appropriate type
            try:
                value_float = float(value)
                if value_float.is_integer():
                    value = int(value_float)
                else:
                    value = value_float
            except (ValueError, TypeError):
                pass  # Keep as string
            config["modules"]["parameters"][param_name] = value

    # Write test parameter file as YAML
    param_path = Path(temp_dir) / f"{output_name}.yaml"
    with open(param_path, "w") as f:
        f.write("#" + "=" * 77 + "\n")
        f.write("# Mimic Test Configuration\n")
        f.write("#" + "=" * 77 + "\n")
        f.write("# Auto-generated test parameter file\n")
        f.write("# Pipeline: pre_timestep, named substep phases, post_timestep\n")
        f.write("#" + "=" * 77 + "\n\n")
        yaml.dump(config, f, default_flow_style=False, sort_keys=False)

    return param_path, output_dir, Path(temp_dir)


def check_no_memory_leaks(stdout, stderr=""):
    """
    Check that a Mimic run reported no memory leaks.

    The allocator's end-of-run leak report (check_memory_leaks() in
    src/util/memory.c: "Memory leak detected: N blocks ...") goes to the run's
    own stdout/stderr -- Mimic writes no log files -- so the captured output
    from run_mimic() is the only place the report exists.

    Args:
        stdout (str): Captured stdout from the Mimic run.
        stderr (str): Captured stderr from the Mimic run.

    Returns:
        bool: True if no leak was reported, False if a leak report was found.

    Usage:
        returncode, stdout, stderr = run_mimic(param_file)
        assert check_no_memory_leaks(stdout, stderr), "Memory leaks detected"
    """
    for line in (stdout + "\n" + stderr).splitlines():
        line_lower = line.lower()
        # "No memory leaks detected" is the allocator's success message.
        if "memory leak" in line_lower and "no memory leak" not in line_lower:
            print(f"Memory leak reported by Mimic run: {line.strip()}")
            return False
    return True


# The framework test fixture module (src/module_system/test_fixture) logs one
# line per process() call in this exact format; this parser is the Python side
# of that contract. Keep the two in sync.
_TEST_FIXTURE_EXEC_PATTERN = re.compile(
    r"TEST_FIXTURE_EXEC: count=(\d+) ngal=(\d+) substep=(\d+)/(\d+) "
    r"substep_dt=([\d.e+-]+) z=([\d.]+)"
)


def parse_test_fixture_executions(stdout):
    """
    Parse test_fixture execution log lines from a Mimic run's output.

    Args:
        stdout (str): Captured stdout containing TEST_FIXTURE_EXEC log lines.

    Returns:
        list[dict]: One dict per module execution with keys 'count', 'ngal',
        'substep_number', 'num_substeps', 'substep_dt', 'redshift'.
    """
    executions = []
    for match in _TEST_FIXTURE_EXEC_PATTERN.finditer(stdout):
        executions.append(
            {
                "count": int(match.group(1)),
                "ngal": int(match.group(2)),
                "substep_number": int(match.group(3)),
                "num_substeps": int(match.group(4)),
                "substep_dt": float(match.group(5)),
                "redshift": float(match.group(6)),
            }
        )
    return executions
