#!/usr/bin/env python3
"""
sage26_ram_pressure_stripping integration test.

Ram pressure can only strip cold gas a satellite already has, from a disc with a scale radius, in
a central that has hot gas. So the module runs in a small pipeline that supplies all three:
sage26_reionization, sage26_prepare_infall_budget and sage26_set_disk_scale_radius in
pre_timestep, then sage26_apply_infall, the module, sage26_calculate_cooling_budget and
sage26_apply_cooling in galaxy_physics (CGMrecipeOn 0). A central's hot gas cools into its disc,
and a central that becomes a satellite keeps its disc and its scale radius. The pipeline is run
on the committed mini-Millennium test trees three times: without the module, with it at
RamPressureStrippingOn 0 and with it at 1, and the z = 0 outputs are compared. The stripping
arithmetic, its early returns, the ratchet and the destinations are asserted by the unit tests.

Test cases:
  - test_switch_off_matches_the_pipeline_without_the_module: the three runs complete with no
    memory leak and finite values, and at RamPressureStrippingOn 0 every field of every galaxy
    equals the run without the module
  - test_stripping_moves_satellites_cold_gas_to_their_hot_gas: at RamPressureStrippingOn 1 the
    Type 1 satellites hold less cold gas and more hot gas than without the module, and the cold
    plus hot gas of the whole population differs from the run without it by less than a module
    deleting the stripped gas would make it (COLD_PLUS_HOT_TOLERANCE)
"""

import sys
from pathlib import Path

import numpy as np

REPO_ROOT = Path(__file__).parent.parent.parent.parent.parent.parent
sys.path.insert(0, str(REPO_ROOT / "tests"))
from framework import (  # noqa: E402
    MIMIC_EXE,
    SharedRuns,
    TestSkipped,
    assert_no_infs,
    assert_no_nans,
    check_no_memory_leaks,
    load_binary_halos,
    run_test_suite,
)

PRE_TIMESTEP = [
    ("sage26_reionization", "process_full_halo"),
    ("sage26_prepare_infall_budget", "process_full_halo"),
    ("sage26_set_disk_scale_radius", "process_full_halo"),
]
INFALL = [("sage26_apply_infall", "process_full_halo")]
STRIPPING = [("sage26_ram_pressure_stripping", "process_by_galaxy")]
COOLING = [
    ("sage26_calculate_cooling_budget", "process_by_galaxy"),
    ("sage26_apply_cooling", "process_by_galaxy"),
]
PARAMETERS = {
    "GlobalBaryonFraction": 0.17,
    "Reionization_z0": 8.0,
    "Reionization_zr": 7.0,
    "ReionizationOn": 1,
    "CGMrecipeOn": 0,
    "DarkSAGEMode": 0,
    "BulgeSizeOn": 0,
}


def run_config(galaxy_physics, parameters):
    return {
        "phase_config": {
            "pre_timestep": PRE_TIMESTEP,
            "galaxy_physics": galaxy_physics,
            "satellite_mergers": [],
            "post_timestep": [],
        },
        "model_params": parameters,
    }


WITHOUT_RUN = run_config(INFALL + COOLING, PARAMETERS)
OFF_RUN = run_config(INFALL + STRIPPING + COOLING, {**PARAMETERS, "RamPressureStrippingOn": 0})
ON_RUN = run_config(INFALL + STRIPPING + COOLING, {**PARAMETERS, "RamPressureStrippingOn": 1})

#: The most the population's cold plus hot gas may differ from the run without the module, as a
#: fraction. Stripping moves gas from a satellite's cold gas to its own hot gas and cooling moves
#: it back, but gas held as hot is within reach of a negative infall budget (sage26_apply_infall
#: takes mass loss from the ejected gas, then from the hot gas, and clears a hot gas that goes
#: negative), which gas held as cold is not, and the budget rebalances each FoF group's total. So
#: the sum is not conserved exactly: measured on the test trees, the stripped run's cold plus hot
#: gas is 2.4e-4 below the run without the module, the shortfall in centrals that were once
#: stripped satellites (1420 of 9265 galaxies differ). A module that deleted the stripped gas
#: instead, measured the same way, falls 1.15e-3 short; 6e-4 lies between the two.
COLD_PLUS_HOT_TOLERANCE = 6e-4

RUNS = SharedRuns()


def _final_galaxies(name, config):
    """Run the named configuration (SKIP without a built Mimic) and load its z = 0 galaxies."""
    if not MIMIC_EXE.exists():
        raise TestSkipped("Mimic not built")
    run = RUNS.run(name, **config)
    assert run.returncode == 0, f"{name} should run\nStderr: {run.stderr}"
    assert check_no_memory_leaks(run.stdout, run.stderr), f"{name} should not leak memory"
    halos, _metadata = load_binary_halos(run.output_dir / "model_z0.000_0")
    assert len(halos) > 0, f"{name} should write galaxies"
    assert_no_nans(halos)
    assert_no_infs(halos)
    return halos


def test_switch_off_matches_the_pipeline_without_the_module():
    """RamPressureStrippingOn 0 changes no galaxy: the output equals the run without the module.

    What it tells apart: a switch that still strips, or a module that writes any output field at
    0. RamPressureRadius is not written, so its reset on centrals cannot show here (the unit
    tests assert it).
    """
    without = _final_galaxies("without", WITHOUT_RUN)
    off = _final_galaxies("switch_off", OFF_RUN)

    assert without.dtype == off.dtype, "the two runs should write the same fields"
    assert len(without) == len(off), "the two runs should write the same galaxies"
    for name in without.dtype.names:
        assert np.array_equal(
            without[name], off[name]
        ), f"{name} should be identical with RamPressureStrippingOn 0 and without the module"


def test_stripping_moves_satellites_cold_gas_to_their_hot_gas():
    """At RamPressureStrippingOn 1 satellites lose cold gas to their own hot gas.

    What it tells apart: the direction (satellites hold less cold gas and more hot gas) and,
    through the population's cold plus hot gas, a module that moves the gas from one that deletes
    it (see COLD_PLUS_HOT_TOLERANCE for why the sum is bounded, not conserved). It cannot tell the
    amounts, the ratchet or the destination by regime (the unit tests assert those).
    """
    without = _final_galaxies("without", WITHOUT_RUN)
    on = _final_galaxies("switch_on", ON_RUN)
    assert len(without) == len(on), "the two runs should write the same galaxies"

    satellites = without["Type"] == 1
    assert np.array_equal(satellites, on["Type"] == 1), "the satellites should be the same rows"

    def total(halos, name, rows):
        return float(np.sum(halos[name][rows], dtype=np.float64))

    # Without stripping the satellites keep the cold gas they cooled as centrals, so there is
    # gas to strip
    assert total(without, "ColdGas", satellites) > 0.0, "satellites should have cold gas"

    lost = total(without, "ColdGas", satellites) - total(on, "ColdGas", satellites)
    gained = total(on, "HotGas", satellites) - total(without, "HotGas", satellites)
    assert lost > 0.0, f"satellites should lose cold gas, lost {lost}"
    assert gained > 0.0, f"satellites should gain hot gas, gained {gained}"

    everyone = np.ones(len(without), dtype=bool)
    before = total(without, "ColdGas", everyone) + total(without, "HotGas", everyone)
    after = total(on, "ColdGas", everyone) + total(on, "HotGas", everyone)
    assert abs(after - before) <= COLD_PLUS_HOT_TOLERANCE * before, (
        f"stripping should move gas, not create or destroy it: cold plus hot {before} without, "
        f"{after} with, a change of {(after - before) / before:.3g}"
    )


def main():
    """Run the integration cases, removing the runs' temporary directories afterwards."""
    try:
        return run_test_suite(
            [
                test_switch_off_matches_the_pipeline_without_the_module,
                test_stripping_moves_satellites_cold_gas_to_their_hot_gas,
            ],
            "sage26_ram_pressure_stripping Integration Tests",
        )
    finally:
        RUNS.cleanup()


if __name__ == "__main__":
    sys.exit(main())
