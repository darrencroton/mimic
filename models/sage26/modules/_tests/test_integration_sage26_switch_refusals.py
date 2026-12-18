#!/usr/bin/env python3
"""
Integration test of the sage26 physics switches that act through the run file's contents.

Three switches are read by one module each: ReionizationOn (sage26_reionization), SupernovaRecipeOn
(sage26_calculate_supernova_feedback) and DiskInstabilityOn (sage26_disk_instability). Each
accepts only 1. A run file that leaves the module and the key out starts in all three cases;
ReionizationOn and DiskInstabilityOn at 0 are refused with the way to switch the physics off
(remove the module and the key), SupernovaRecipeOn at 0 as unsupported, because removing its
module removes only the disk path's feedback and the bursts keep theirs. Mimic refuses a run
file key that no configured module reads, in main() and not in any module's init(), so these
cases run the binary on the package's pipeline (the mini-Millennium run file's modules block,
model parameters and timestep keys) on the committed single-file test trees, redirected to a
temporary output directory.

Six parameters that only a mode the package refuses would read (H2DiskAreaOption,
ConcentrationScatter, DustSNIIYields, DustSNIaYields, DustBinaryFraction, DustGrowthMaxDtoZ) are
not package parameters, so a run file that carries one is refused naming it and its value.

Six more keys of SAGE26's parameter files and reader have no counterpart in the package: the
output switches SaveFullSFH, SaveFullMH, SaveFullICS and CompressOutputOn, and the reader keys
NumSimulationTreeFiles and ExponentForestDistributionScheme. No module reads them, so a run file
that carries one is refused at start-up naming the key and its value, each key in a run of its own.

SAGE26's UseM200c, which selects its halo mass definition, is not a package parameter either:
Mimic takes the definition from the simulation package, so a run file that carries the key is
refused at any value, naming it.

Test cases:
    - test_module_left_out_with_key_kept_is_refused: each module removed, its switch kept, the run
      is refused naming the switch as read by no module
    - test_module_and_key_removed_starts: each module removed with its switch (and for
      sage26_reionization the two redshifts only it reads), the run starts and completes
    - test_reionization_removed_without_its_redshifts_is_refused: removing sage26_reionization and
      ReionizationOn but not Reionization_z0 and Reionization_zr is refused naming the redshift
    - test_switch_zero_refusal_names_the_route: each switch at 0 with its module present is
      refused, naming the module, the key and the value: with the removal route for two switches,
      as unsupported for SupernovaRecipeOn
    - test_parameter_of_a_refused_mode_is_refused: each of the six parameters is refused naming
      the key and its value; the unedited run file starts
    - test_unread_output_and_reader_keys_are_refused: each of SaveFullSFH, SaveFullMH,
      SaveFullICS, CompressOutputOn, NumSimulationTreeFiles and ExponentForestDistributionScheme,
      at a value SAGE26's parameter files give it, is refused naming the key and the value, each
      in its own run; the unedited run file starts
    - test_halo_mass_definition_switch_is_refused: UseM200c at 1 and at 0 is refused naming the
      key and the value; the run file without it starts and completes
"""

import functools
import shutil
import sys
import tempfile
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "tests"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from framework import (
    MIMIC_EXE,
    TestNotApplicable,
    TestSkipped,
    check_no_memory_leaks,
    compiled_model,
    compiled_simulation,
    run_mimic,
    run_test_suite,
)
from sage26_run_helpers import package_pipeline_document

# switch -> (module it is read by, the other run-file keys only that module reads)
MODULE_SWITCHES = {
    "ReionizationOn": ("sage26_reionization", ("Reionization_z0", "Reionization_zr")),
    "SupernovaRecipeOn": ("sage26_calculate_supernova_feedback", ()),
    "DiskInstabilityOn": ("sage26_disk_instability", ()),
}

# parameters only a refused mode reads, with the value SAGE26's default run file gives them
REFUSED_MODE_PARAMETERS = {
    "H2DiskAreaOption": 0,
    "ConcentrationScatter": 0.0,
    "DustSNIIYields": 0,
    "DustSNIaYields": 0,
    "DustBinaryFraction": 0.0,
    "DustGrowthMaxDtoZ": 0.0,
}

# keys of SAGE26's parameter files and reader that the package has no counterpart for, with the
# value its parameter files give each (input/millennium.par: SaveFullSFH, SaveFullMH, SaveFullICS
# and CompressOutputOn at 0, NumSimulationTreeFiles at 8, ExponentForestDistributionScheme at 0.7)
UNREAD_KEYS = {
    "SaveFullSFH": 0,
    "SaveFullMH": 0,
    "SaveFullICS": 0,
    "CompressOutputOn": 0,
    "NumSimulationTreeFiles": 8,
    "ExponentForestDistributionScheme": 0.7,
}

TEMP_DIRS = []


def require_pair():
    """SKIP outside sage26; NA off mini-millennium, whose run file these cases edit."""
    if compiled_model() != "sage26":
        raise TestSkipped(f"model-local sage26 test run under MODEL={compiled_model()}")
    if compiled_simulation() != "mini-millennium":
        raise TestNotApplicable(
            f"selected pair (sage26, {compiled_simulation()}): the cases edit the "
            "mini-millennium run file"
        )
    if not MIMIC_EXE.exists():
        raise TestSkipped("Mimic not built")


def edited_run(name, remove_modules=(), remove_keys=(), set_keys=None):
    """Run Mimic on the package's pipeline on the test trees with the edits; return its result."""
    document = package_pipeline_document()

    temp_dir = Path(tempfile.mkdtemp(prefix=f"sage26_switch_{name}_"))
    TEMP_DIRS.append(temp_dir)
    document["output"]["output_directory"] = str(temp_dir / "output")

    def without(entries):
        return [entry for entry in entries if next(iter(entry)) not in remove_modules]

    modules = document["modules"]
    modules["pre_timestep"] = without(modules["pre_timestep"])
    for phase in modules["phases"]:
        modules["phases"][phase] = without(modules["phases"][phase])
    modules["post_timestep"] = without(modules["post_timestep"])
    parameters = modules["parameters"]
    for key in remove_keys:
        del parameters[key]
    parameters.update(set_keys or {})

    param_file = temp_dir / f"{name}.yaml"
    with open(param_file, "w", encoding="utf-8") as handle:
        yaml.safe_dump(document, handle, sort_keys=False)
    returncode, stdout, stderr = run_mimic(param_file)
    return returncode, stdout + stderr


@functools.cache
def unedited_run():
    """The package's unedited pipeline run once, the control of the cases that refuse one key."""
    return edited_run("unedited")


def test_module_left_out_with_key_kept_is_refused():
    """Each module removed with its switch kept: refused, the switch named as read by no module."""
    require_pair()
    for switch, (module, _own_keys) in MODULE_SWITCHES.items():
        returncode, output = edited_run(f"keep_{switch}", remove_modules=(module,))
        assert returncode != 0, f"{module} left out with {switch} kept must be refused"
        assert (
            f"'{switch}' is not read by any configured module" in output
        ), f"the refusal must name {switch} as read by no module:\n{output[-1500:]}"


def test_module_and_key_removed_starts():
    """Each module removed with its switch: the run starts and completes.

    The physics is then off for ReionizationOn and DiskInstabilityOn; for SupernovaRecipeOn only
    the disk path's feedback is, and the bursts keep theirs.
    """
    require_pair()
    for switch, (module, own_keys) in MODULE_SWITCHES.items():
        returncode, output = edited_run(
            f"remove_{switch}", remove_modules=(module,), remove_keys=(switch, *own_keys)
        )
        assert returncode == 0, f"{module} and {switch} removed must start:\n{output[-1500:]}"
        assert "Mimic completed successfully" in output
        assert check_no_memory_leaks(output), f"{module} removed: mimic reported a memory leak"


def test_reionization_removed_without_its_redshifts_is_refused():
    """sage26_reionization and ReionizationOn removed, its redshifts kept: refused, named."""
    require_pair()
    returncode, output = edited_run(
        "remove_reionization_keep_redshifts",
        remove_modules=("sage26_reionization",),
        remove_keys=("ReionizationOn",),
    )
    assert returncode != 0, "the redshifts only sage26_reionization reads must not be accepted"
    for key in ("Reionization_z0", "Reionization_zr"):
        assert f"'{key}' is not read by any configured module" in output, output[-1500:]


def test_switch_zero_refusal_names_the_route():
    """Each switch at 0 with its module present is refused, naming the module, key and value.

    ReionizationOn and DiskInstabilityOn say to remove the module with the key; SupernovaRecipeOn
    says the package does not support switching supernova feedback off, because the starburst and
    feedback-free-burst feedback stays on without sage26_calculate_supernova_feedback.
    """
    require_pair()
    for switch, (module, _own_keys) in MODULE_SWITCHES.items():
        returncode, output = edited_run(f"zero_{switch}", set_keys={switch: 0})
        assert returncode != 0, f"{switch} = 0 must be refused"
        assert f"{module}: {switch} = 0 is not supported" in output, output[-1500:]
        if switch == "SupernovaRecipeOn":
            assert (
                "the package does not support switching supernova feedback off" in output
            ), output[-1500:]
            assert "is switched off by removing" not in output, output[-1500:]
        else:
            assert (
                f"removing {module} from the run file's modules together with {switch}" in output
            ), output[-1500:]


def assert_unread_key_refused(name, key, value):
    """Run the package's pipeline carrying `key: value`: refused, naming the key and the value.

    The core prints the run file's scalar text, which is `value` as the file spells it.
    """
    returncode, output = edited_run(name, set_keys={key: value})
    assert returncode != 0, f"a run file carrying {key} = {value} must be refused"
    assert (
        f"'{key}' is not read by any configured module (value '{value}';" in output
    ), f"the refusal of {key} = {value} must name the key and the value:\n{output[-1500:]}"


def test_parameter_of_a_refused_mode_is_refused():
    """A run file carrying a parameter only a refused mode reads is refused, naming the key and
    the value; the run file without them starts."""
    require_pair()
    returncode, output = unedited_run()
    assert returncode == 0, f"the run file without them must start:\n{output[-1500:]}"
    assert "Mimic completed successfully" in output, output[-1500:]
    for key, value in REFUSED_MODE_PARAMETERS.items():
        assert_unread_key_refused(f"carries_{key}", key, value)


def test_unread_output_and_reader_keys_are_refused():
    """Each key of SAGE26's parameter files and reader that the package has no counterpart for is
    refused at start-up naming the key and the value, each in its own run so one refusal cannot
    mask another; the run file without them starts."""
    require_pair()
    returncode, output = unedited_run()
    assert returncode == 0, f"the run file without them must start:\n{output[-1500:]}"
    assert "Mimic completed successfully" in output, output[-1500:]
    for key, value in UNREAD_KEYS.items():
        assert_unread_key_refused(f"carries_{key}", key, value)


def test_halo_mass_definition_switch_is_refused():
    """SAGE26's UseM200c is refused at start-up naming the key, at 1 and at 0; the run file
    without it starts.

    Mimic takes the halo mass definition from the simulation package, so no module reads the key
    and a run file that carries it is refused at any value; the unread-key refusal names the key
    and the value the run file gave.
    """
    require_pair()
    returncode, output = unedited_run()
    assert returncode == 0, f"the run file without UseM200c must start:\n{output[-1500:]}"
    assert "Mimic completed successfully" in output, output[-1500:]
    assert check_no_memory_leaks(output), "the run file without UseM200c: mimic reported a leak"
    for value in (1, 0):
        returncode, output = edited_run(f"carries_UseM200c_{value}", set_keys={"UseM200c": value})
        assert returncode != 0, f"a run file carrying UseM200c = {value} must be refused"
        assert (
            f"'UseM200c' is not read by any configured module (value '{value}';" in output
        ), f"the refusal of UseM200c = {value} must name the key and the value:\n{output[-1500:]}"


def main():
    """Run this file's tests via the shared framework runner."""
    try:
        return run_test_suite(
            [
                test_module_left_out_with_key_kept_is_refused,
                test_module_and_key_removed_starts,
                test_reionization_removed_without_its_redshifts_is_refused,
                test_switch_zero_refusal_names_the_route,
                test_parameter_of_a_refused_mode_is_refused,
                test_unread_output_and_reader_keys_are_refused,
                test_halo_mass_definition_switch_is_refused,
            ],
            "sage26 Physics Switch Refusals (test_integration_sage26_switch_refusals.py)",
        )
    finally:
        for temp_dir in TEMP_DIRS:
            shutil.rmtree(temp_dir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
