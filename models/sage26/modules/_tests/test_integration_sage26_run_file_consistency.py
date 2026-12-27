#!/usr/bin/env python3
"""
Integration test that every sage26 run file configures the same model as its driver's reference.

Validates: each of the package's run files (models/sage26/input/sage26_*.yaml), the full-physics
           baseline's input (input/test_physics_binary.yaml, beside this test) and the
           distributed identity gate's sage26 file (forest_blocks_sage26.yaml, under
           simulations/mini-millennium-horizontal/_tests/input/) holds the same modules block
           (every phase, every entry and its processing mode, in order), the same model
           parameters with the same values and the same timestep keys (TIMESTEP_KEYS) as the
           mini-Millennium run file of its driver: sage26_mini-millennium.yaml for a vertical
           simulation package, sage26_mini-millennium-horizontal.yaml for a horizontal one.
           Where a simulation package sets a parameter differently (PARAMETERS_BY_SIMULATION: the
           mini-Uchuu values of SAGE26 Paper I), its run files must carry that value and every
           other file the reference's.
           The driver is the file's simulation package's input.processing_order, read by
           scripts/discovery.py (package_processing_order), never inferred from a name.
           The model parameters are the keys the package's module_info.yaml files declare under
           dependencies.parameters, read from those files; a parameter is compared by presence, type
           and value (1 differs from 1.0 and from on), so an optional parameter absent from both
           files agrees. A parameter key in a run
           file that no module_info.yaml declares fails, naming it. The keys that legitimately
           differ by simulation are listed, with the reason, in NOT_COMPARED; a top-level key that
           is neither compared nor listed there fails, so no key escapes the comparison unnamed.
           The two references are also compared with each other, so a value changed in every file
           of one driver, references included, is caught.

The test reads files only: it runs no Mimic and needs no build, and it compares every file under
whichever pair runs it. Registered in this directory's module_info.yaml, it runs in the
integration tier of the pairs whose model tests are registered (FULL_MODEL_TEST_SIMULATIONS in
scripts/discovery.py), the horizontal files included, and from any pair when run directly. Each
file compared emits its own result marker, and known-bad copies, written to a temporary
directory, show that the comparisons fail naming the file and the key.

Test cases:
    - test_matches_reference__<file>: one per run file compared, the file agrees with its driver's
      reference (the two references are compared with themselves, which also checks their own
      keys against the declared parameters and NOT_COMPARED)
    - test_horizontal_reference_matches_vertical_reference: the horizontal reference holds the
      same modules block, model parameters with their values and timestep keys as the vertical
      one, so a value changed in every horizontal file, or in every vertical file, fails
    - test_known_bad_parameter_value_is_caught: a copy with SfrEfficiency changed fails naming
      the copy and modules.parameters.SfrEfficiency
    - test_known_bad_parameter_type_is_caught: copies with ReionizationOn written 1.0 and on
      instead of 1 fail naming the copy and modules.parameters.ReionizationOn
    - test_known_bad_horizontal_reference_is_caught: a copy of the horizontal reference with
      SfrEfficiency changed fails against the vertical reference, naming the copy, the vertical
      reference and the key
    - test_known_bad_simulation_value_is_caught: a mini-Uchuu copy with GlobalBaryonFraction 0.17
      instead of its package's 0.15 fails naming the copy and modules.parameters.GlobalBaryonFraction
    - test_known_bad_module_removed_is_caught: a copy with sage26_disk_instability removed from
      the galaxy_physics phase fails naming the copy and modules.phases.galaxy_physics
    - test_known_bad_scheme_removed_is_caught: a copy with the TimestepScheme line removed fails
      naming the copy and TimestepScheme
"""

import shutil
import sys
import tempfile
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "tests"))
sys.path.insert(0, str(REPO_ROOT / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from discovery import package_processing_order
from framework import run_test_suite
from sage26_run_helpers import TIMESTEP_KEYS

PACKAGE_DIR = REPO_ROOT / "models" / "sage26"
MODULES_DIR = PACKAGE_DIR / "modules"
INPUT_DIR = PACKAGE_DIR / "input"
BASELINE_INPUT_FILE = Path(__file__).resolve().parent / "input" / "test_physics_binary.yaml"
FOREST_BLOCKS_FILE = (
    REPO_ROOT / "simulations/mini-millennium-horizontal/_tests/input/forest_blocks_sage26.yaml"
)

# driver (input.processing_order) -> the driver's reference run file
REFERENCE_FILES = {
    "vertical": INPUT_DIR / "sage26_mini-millennium.yaml",
    "horizontal": INPUT_DIR / "sage26_mini-millennium-horizontal.yaml",
}

# The top-level keys not compared, each with the reason. Everything else in a run file is
# compared: the modules block and the timestep keys.
NOT_COMPARED = {
    "model": "the package selector, sage26 in every file; checked as such, not against the "
    "reference, because it names the package rather than configuring it",
    "simulation": "the simulation config: the package each file is written for",
    "input": "the catalogue's paths and file ranges (simulation_dir, snapshot_list_file, "
    "first_file, last_file), which differ by simulation",
    "output": "the output directory path and the output snapshots, which differ by simulation, "
    "and the output file's name and format, which say where and how a run writes, not what the "
    "model computes",
}

# The parameters a simulation package sets differently from the references, which every other run
# file takes. SAGE26 Paper I (Bradley et al. 2026, Table 2) uses a cosmic baryon fraction of 0.15
# and a radio-mode efficiency of 0.08 on mini-Uchuu; sage26 normalises the Bondi-Hoyle rate by
# RadioModeEfficiency / h, so that is 0.08 x 0.6774.
MINI_UCHUU_PARAMETERS = {"GlobalBaryonFraction": 0.15, "RadioModeEfficiency": 0.054192}
PARAMETERS_BY_SIMULATION = {
    "mini-uchuu": MINI_UCHUU_PARAMETERS,
    "mini-uchuu-horizontal": MINI_UCHUU_PARAMETERS,
}

# The modules block's parameter section, compared key by key over the declared parameters so a
# message names the parameter; every other section of the block is compared whole, in order.
PARAMETERS_SECTION = "parameters"

# A key one file carries and the other does not
ABSENT = "<absent>"

TEMP_DIRS = []


def load_yaml(path):
    with open(path, encoding="utf-8") as handle:
        return yaml.safe_load(handle) or {}


def rel(path):
    """The path relative to the repository root when it lies inside it, else the path."""
    try:
        return str(Path(path).resolve().relative_to(REPO_ROOT))
    except ValueError:
        return str(path)


def declared_parameters():
    """Every key a sage26 module's module_info.yaml declares under dependencies.parameters."""
    declared = set()
    for info_path in sorted(MODULES_DIR.glob("*/module_info.yaml")):
        module = load_yaml(info_path).get("module") or {}
        declared.update((module.get("dependencies") or {}).get("parameters") or [])
    if not declared:
        raise AssertionError(f"no module_info.yaml under {rel(MODULES_DIR)} declares a parameter")
    return frozenset(declared)


def ordered(value):
    """The value with every mapping turned into its list of items, so key order is compared."""
    if isinstance(value, dict):
        return [(key, ordered(item)) for key, item in value.items()]
    if isinstance(value, list):
        return [ordered(item) for item in value]
    return value


def as_value(value):
    """A value for comparison, equal only to a value of the same type and number.

    PyYAML (YAML 1.1) loads 6.0e11 as a string, so a numeric string compares as the float it
    spells and 6.0e11 equals 6e11. The type is part of the value: 1 differs from 1.0, and from
    the true that YAML 1.1 loads for on and yes, which Python would otherwise equate with it.
    """
    if isinstance(value, str):
        try:
            value = float(value)
        except ValueError:
            pass
    return (type(value).__name__, value)


def differences_from(document, reference, parameters, overrides=None):
    """The keys at which a run file's timestep keys, modules block and parameters differ.

    Args:
        document: the run file's contents
        reference: the contents of the file it is compared with
        parameters: the declared model parameters (declared_parameters())
        overrides: parameter values expected of the document in place of the reference's

    Returns:
        A list of (key, detail), empty when the two agree.
    """
    found = []
    for key in TIMESTEP_KEYS:
        value, expected = document.get(key, ABSENT), reference.get(key, ABSENT)
        if as_value(value) != as_value(expected):
            found.append((key, f"{value!r}, reference {expected!r}"))

    modules = document.get("modules") or {}
    reference_modules = reference.get("modules") or {}
    for section in dict.fromkeys([*reference_modules, *modules]):
        if section == PARAMETERS_SECTION:
            continue
        value, expected = modules.get(section, ABSENT), reference_modules.get(section, ABSENT)
        if isinstance(value, dict) and isinstance(expected, dict):
            # The named phases (modules.phases) are compared one by one, so the message names
            # the phase, and then their order, which sets the order they run in.
            for phase in dict.fromkeys([*expected, *value]):
                got, want = value.get(phase, ABSENT), expected.get(phase, ABSENT)
                if ordered(got) != ordered(want):
                    found.append((f"modules.{section}.{phase}", f"{got!r}, reference {want!r}"))
            if list(value) != list(expected):
                found.append(
                    (f"modules.{section}", f"in order {list(value)}, reference {list(expected)}")
                )
        elif ordered(value) != ordered(expected):
            found.append((f"modules.{section}", f"{value!r}, reference {expected!r}"))

    values = modules.get(PARAMETERS_SECTION) or {}
    reference_values = reference_modules.get(PARAMETERS_SECTION) or {}
    reference_values = {**reference_values, **(overrides or {})}
    for key in sorted(set(values) - parameters):
        found.append((f"modules.parameters.{key}", "declared by no module_info.yaml"))
    for key in sorted(parameters):
        value, expected = values.get(key, ABSENT), reference_values.get(key, ABSENT)
        if as_value(value) != as_value(expected):
            found.append((f"modules.parameters.{key}", f"{value!r}, reference {expected!r}"))
    return found


def differences(run_file, parameters):
    """The keys at which a run file differs from its driver's reference, each with its detail.

    Args:
        run_file: path of the run file to compare
        parameters: the declared model parameters (declared_parameters())

    Returns:
        (reference path, list of (key, detail)); the list is empty when the file agrees.
    """
    document = load_yaml(run_file)
    simulation = (document.get("simulation") or {}).get("name")
    if not simulation:
        return None, [("simulation.name", "missing: the driver cannot be read without it")]
    driver = package_processing_order(simulation)
    reference_file = REFERENCE_FILES[driver]
    found = []

    model = (document.get("model") or {}).get("name")
    if model != "sage26":
        found.append(("model.name", f"{model!r}, not 'sage26'"))

    compared = {"modules", *TIMESTEP_KEYS}
    for key in document:
        if key not in compared and key not in NOT_COMPARED:
            found.append((key, "a top-level key neither compared nor listed in NOT_COMPARED"))

    overrides = PARAMETERS_BY_SIMULATION.get(simulation)
    found.extend(differences_from(document, load_yaml(reference_file), parameters, overrides))
    return reference_file, found


def failure_text(run_file, reference_file, found):
    """The failure message: the first line names the file and every differing key."""
    reference = rel(reference_file) if reference_file else "its driver's reference"
    keys = ", ".join(key for key, _detail in found)
    details = "\n".join(f"  {key}: {detail}" for key, detail in found)
    return f"{rel(run_file)} differs from {reference} at {keys}\n{details}"


def assert_matches_reference(run_file, parameters):
    """Fail naming the file and every differing key; the first line carries both."""
    reference_file, found = differences(run_file, parameters)
    if found:
        raise AssertionError(failure_text(run_file, reference_file, found))


def assert_references_agree(horizontal_file, vertical_file, parameters):
    """Fail naming both files and every key at which the horizontal one differs."""
    found = differences_from(load_yaml(horizontal_file), load_yaml(vertical_file), parameters)
    if found:
        raise AssertionError(failure_text(horizontal_file, vertical_file, found))


def run_files():
    """The seventeen run files compared: the package's fifteen, the full-physics baseline's input
    and the distributed gate's sage26 file."""
    return [*sorted(INPUT_DIR.glob("sage26_*.yaml")), BASELINE_INPUT_FILE, FOREST_BLOCKS_FILE]


def file_case(run_file):
    """A test case comparing one run file with its driver's reference."""

    def case():
        assert run_file.is_file(), f"{rel(run_file)} is missing"
        assert_matches_reference(run_file, declared_parameters())

    case.__name__ = f"test_matches_reference__{run_file.name}"
    return case


def known_bad_copy(name, source, old, new):
    """Write a copy of a committed run file with one literal edit; return its path."""
    text = source.read_text(encoding="utf-8")
    assert text.count(old) == 1, f"{rel(source)} must hold {old!r} exactly once to edit it"
    temp_dir = Path(tempfile.mkdtemp(prefix=f"sage26_run_file_{name}_"))
    TEMP_DIRS.append(temp_dir)
    copy = temp_dir / source.name
    copy.write_text(text.replace(old, new), encoding="utf-8")
    return copy


def assert_caught(copy, key):
    """The comparison of the copy fails, naming the copy and the key on its first line."""
    try:
        assert_matches_reference(copy, declared_parameters())
    except AssertionError as error:
        first_line = str(error).splitlines()[0]
        assert str(copy) in first_line, f"the failure must name the copy {copy}: {first_line}"
        assert key in first_line, f"the failure must name {key}: {first_line}"
        print(f"  caught as expected: {first_line}")
        return
    raise AssertionError(f"{copy} must fail at {key}, but it was accepted")


def test_horizontal_reference_matches_vertical_reference():
    """The horizontal driver's reference configures the same model as the vertical one's: the
    same modules block, model parameters with their values and timestep keys."""
    assert_references_agree(
        REFERENCE_FILES["horizontal"], REFERENCE_FILES["vertical"], declared_parameters()
    )


def test_known_bad_parameter_type_is_caught():
    """Copies of the micro-Uchuu run file with ReionizationOn written 1.0 and on instead of 1 fail,
    naming the key: a value matches only a value of its own type."""
    for spelling in ("1.0", "on"):
        copy = known_bad_copy(
            f"type_{spelling}",
            INPUT_DIR / "sage26_micro-uchuu.yaml",
            "    ReionizationOn: 1 ",
            f"    ReionizationOn: {spelling} ",
        )
        assert_caught(copy, "modules.parameters.ReionizationOn")


def test_known_bad_horizontal_reference_is_caught():
    """A copy of the horizontal reference with SfrEfficiency changed fails against the vertical
    reference, naming the copy, the vertical reference and the key."""
    copy = known_bad_copy(
        "reference",
        REFERENCE_FILES["horizontal"],
        "    SfrEfficiency: 0.05 ",
        "    SfrEfficiency: 0.06 ",
    )
    try:
        assert_references_agree(copy, REFERENCE_FILES["vertical"], declared_parameters())
    except AssertionError as error:
        first_line = str(error).splitlines()[0]
        for expected in (
            str(copy),
            rel(REFERENCE_FILES["vertical"]),
            "modules.parameters.SfrEfficiency",
        ):
            assert expected in first_line, f"the failure must name {expected}: {first_line}"
        print(f"  caught as expected: {first_line}")
        return
    raise AssertionError(f"{copy} must differ from the vertical reference, but it was accepted")


def test_known_bad_parameter_value_is_caught():
    """A copy of the micro-Uchuu run file with SfrEfficiency changed fails, naming the key."""
    copy = known_bad_copy(
        "parameter",
        INPUT_DIR / "sage26_micro-uchuu.yaml",
        "    SfrEfficiency: 0.05 ",
        "    SfrEfficiency: 0.06 ",
    )
    assert_caught(copy, "modules.parameters.SfrEfficiency")


def test_known_bad_simulation_value_is_caught():
    """A copy of the mini-Uchuu run file with the reference's baryon fraction, not the one its
    simulation package sets, fails naming the key."""
    copy = known_bad_copy(
        "simulation",
        INPUT_DIR / "sage26_mini-uchuu.yaml",
        "    GlobalBaryonFraction: 0.15 ",
        "    GlobalBaryonFraction: 0.17 ",
    )
    assert_caught(copy, "modules.parameters.GlobalBaryonFraction")


def test_known_bad_module_removed_is_caught():
    """A copy of the horizontal Millennium run file with sage26_disk_instability removed from
    galaxy_physics fails, naming the phase."""
    copy = known_bad_copy(
        "module",
        INPUT_DIR / "sage26_millennium-horizontal.yaml",
        "      - sage26_disk_instability:        process_by_galaxy\n",
        "",
    )
    assert_caught(copy, "modules.phases.galaxy_physics")


def test_known_bad_scheme_removed_is_caught():
    """A copy of the forest_blocks gate file with the TimestepScheme line removed fails, naming
    the key."""
    source = FOREST_BLOCKS_FILE
    line = next(
        line
        for line in source.read_text(encoding="utf-8").splitlines(keepends=True)
        if line.startswith("TimestepScheme:")
    )
    copy = known_bad_copy("scheme", source, line, "")
    assert_caught(copy, "TimestepScheme")


def main():
    """Run this file's tests via the shared framework runner."""
    try:
        return run_test_suite(
            [
                *(file_case(run_file) for run_file in run_files()),
                test_horizontal_reference_matches_vertical_reference,
                test_known_bad_parameter_value_is_caught,
                test_known_bad_parameter_type_is_caught,
                test_known_bad_horizontal_reference_is_caught,
                test_known_bad_simulation_value_is_caught,
                test_known_bad_module_removed_is_caught,
                test_known_bad_scheme_removed_is_caught,
            ],
            "sage26 Run File Consistency (test_integration_sage26_run_file_consistency.py)",
        )
    finally:
        for temp_dir in TEMP_DIRS:
            shutil.rmtree(temp_dir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
