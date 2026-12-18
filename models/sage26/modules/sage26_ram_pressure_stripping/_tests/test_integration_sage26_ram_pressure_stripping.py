#!/usr/bin/env python3
"""
sage26_ram_pressure_stripping integration test.

Ram pressure can only strip cold gas a satellite already has, from a disc with a scale radius, in
a central that has hot gas. So the module runs in a small pipeline that supplies all three:
sage26_reionization, sage26_prepare_infall_budget and sage26_set_disk_scale_radius in
pre_timestep, then sage26_apply_infall, the module, sage26_calculate_cooling_budget and
sage26_apply_cooling in galaxy_physics (CGMrecipeOn 0). A central's hot gas cools into its disc,
and a central that becomes a satellite keeps its disc and its scale radius. The pipeline is run
on the trees of the simulation package the tier is built for (mini-Millennium, or micro-Uchuu in
one of its three formats) three times: without the module, with it at RamPressureStrippingOn 0
and with it at 1, and the z = 0 outputs are compared. The stripping arithmetic, its early
returns, the ratchet and the destinations are asserted by the unit tests.

Test cases:
  - test_switch_off_matches_the_pipeline_without_the_module: the three runs complete with no
    memory leak and finite values, and at RamPressureStrippingOn 0 every field of every galaxy
    equals the run without the module
  - test_stripping_moves_satellites_cold_gas_to_their_hot_gas: at RamPressureStrippingOn 1 the
    Type 1 satellites hold less cold gas and more hot gas than without the module, and the cold
    plus hot gas of the whole population differs from the run without it by less than a module
    deleting the stripped gas would make it (COLD_PLUS_HOT_TOLERANCES, one bound per simulation
    package)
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
    compiled_simulation,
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
#: fraction, for each simulation package the case runs on. Stripping moves gas from a satellite's
#: cold gas to its own hot gas and cooling moves it back, but gas held as hot is within reach of a
#: negative infall budget (sage26_apply_infall takes mass loss from a FoF central's ejected gas,
#: then from its hot gas, and clears a hot gas that goes negative), which gas held as cold is not,
#: and the budget rebalances each FoF group's total. So the sum is not conserved. Measured at
#: z = 0, with the shortfall also as a fraction of the cold gas the Type 1 satellites lose:
#:   - mini-millennium (9265 galaxies): the module falls 2.38e-4 short (0.095 of the cold gas
#:     lost; a shortfall of 2.50 in 1e10 Msun/h), split at z = 0 into a loss of 1.24 in the 520
#:     Type 1 galaxies and 1.41 in the 5069 Type 2, and a net gain of 0.14 in the 3676 Type 0, and
#:     a module that deletes the stripped gas falls 1.15e-3 short; 6e-4 is 2.5 times the first and
#:     1.9 times below the second.
#:   - micro-uchuu (309156 galaxies): the module falls 1.95e-3 short (0.33 of the cold gas lost),
#:     96 per cent of it in Type 1 and Type 2 galaxies, and a deleting module 5.48e-3; 3.3e-3 is
#:     1.7 times the first and 1.7 times below the second.
#:   - micro-uchuu-hdf5 (189221 galaxies) and micro-uchuu-ascii (279053 galaxies): the module
#:     falls 2.01e-3 and 2.00e-3 short (0.32 and 0.34 of the cold gas lost), both under the
#:     micro-uchuu bound they take, 3.3e-3, by a factor of 1.6; a deleting module was not run.
#: On mini-millennium and micro-uchuu, the module's shortfall falls below 5e-10 when
#: sage26_apply_infall is kept from taking a negative budget from hot gas, so the shortfall is
#: that removal acting on stripped gas, taken while its galaxy was a central.
COLD_PLUS_HOT_TOLERANCES = {
    "mini-millennium": 6e-4,
    "micro-uchuu": 3.3e-3,
    "micro-uchuu-hdf5": 3.3e-3,
    "micro-uchuu-ascii": 3.3e-3,
}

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
    it (see COLD_PLUS_HOT_TOLERANCES for why the sum is bounded, not conserved, and each simulation
    package's bound; a package with no bound fails). It cannot tell the amounts, the ratchet or the
    destination by regime (the unit tests assert those).
    """
    simulation = compiled_simulation()
    assert simulation in COLD_PLUS_HOT_TOLERANCES, (
        f"no cold plus hot bound is calibrated for {simulation}: measure the module and a module "
        "that deletes the stripped gas there and add a bound between the two"
    )
    tolerance = COLD_PLUS_HOT_TOLERANCES[simulation]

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
    assert abs(after - before) <= tolerance * before, (
        f"stripping should move gas, not create or destroy it: cold plus hot {before} without, "
        f"{after} with, a change of {(after - before) / before:.3g} against {tolerance:g} for "
        f"{simulation}"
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
