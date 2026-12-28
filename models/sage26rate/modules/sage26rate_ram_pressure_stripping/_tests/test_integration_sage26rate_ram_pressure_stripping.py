#!/usr/bin/env python3
"""
sage26rate_ram_pressure_stripping integration test.

Ram pressure can only strip cold gas a satellite already has, from a disc with a scale radius, in
a central that has hot or CGM gas. So the module runs in a small pipeline that supplies all three:
sage26rate_determine_regime, sage26rate_reionization, sage26rate_prepare_infall_budget and
sage26rate_set_disk_scale_radius in pre_timestep, then sage26rate_apply_infall, the module and
sage26rate_regime_aware_cooling in galaxy_physics. A central's hot-phase gas cools into its disc,
and a central that becomes a satellite keeps its disc and its scale radius. The pipeline is run
on the trees of the simulation package the tier is built for (mini-Millennium has the bound below)
twice, without the module and with it, and the z = 0 outputs are compared. The stripping
arithmetic, its early returns, the ratchet and the destinations are asserted by the unit tests.

Test cases:
  - test_stripping_moves_satellites_cold_gas_to_their_hot_gas: the two runs complete with no memory
    leak and finite values; with the module the Type 1 satellites hold less cold gas and more hot
    plus CGM gas than without it, and the cold, hot and CGM gas of the whole population differs
    from the run without it by less than a module deleting the stripped gas would make it
    (GAS_TOLERANCES, one bound per simulation package)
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
    ("sage26rate_determine_regime", "process_full_halo"),
    ("sage26rate_reionization", "process_full_halo"),
    ("sage26rate_prepare_infall_budget", "process_full_halo"),
    ("sage26rate_set_disk_scale_radius", "process_full_halo"),
]
INFALL = [("sage26rate_apply_infall", "process_full_halo")]
STRIPPING = [("sage26rate_ram_pressure_stripping", "process_by_galaxy")]
COOLING = [("sage26rate_regime_aware_cooling", "process_by_galaxy")]
PARAMETERS = {
    "GlobalBaryonFraction": 0.17,
    "Reionization_z0": 8.0,
    "Reionization_zr": 7.0,
    "MShockMsun": 6.0e11,
    "RadioModeEfficiency": 0.0584,
}


def run_config(galaxy_physics):
    return {
        "phase_config": {
            "pre_timestep": PRE_TIMESTEP,
            "galaxy_physics": galaxy_physics,
            "satellite_mergers": [],
            "post_timestep": [],
        },
        "model_params": PARAMETERS,
    }


WITHOUT_RUN = run_config(INFALL + COOLING)
WITH_RUN = run_config(INFALL + STRIPPING + COOLING)

#: The most the population's cold, hot and CGM gas may differ from the run without the module, as a
#: fraction, for each simulation package the case runs on. Stripping moves gas from a satellite's
#: cold gas to its own hot or CGM gas and cooling moves it back, but gas held there is within reach
#: of a negative infall budget (sage26rate_apply_infall takes mass loss from a FoF central's ejected
#: gas, then from the hot or CGM gas its regime selects, and clears a reservoir that goes negative),
#: which gas held as cold is not, and the budget rebalances each FoF group's total. So the sum is
#: not conserved. Measured at z = 0, with the shortfall also as a fraction of the cold gas the
#: Type 1 satellites lose:
#:   - mini-millennium (9265 galaxies): the module falls 3.46e-4 short (0.14 of the cold gas lost;
#:     a shortfall of 3.65 in 1e10 Msun/h), split at z = 0 into 1.18 in the 520 Type 1 galaxies,
#:     1.46 in the 5069 Type 2 and 1.01 in the 3676 Type 0, and a module that deletes the stripped
#:     gas falls 1.28e-3 short; 6e-4 is 1.7 times the first and 2.1 times below the second.
#: On mini-millennium the sum is conserved to 2e-16 when sage26rate_apply_infall is kept from taking
#: a negative budget from the hot or CGM gas, so the shortfall is that removal acting on stripped
#: gas, taken while its galaxy was a central.
GAS_TOLERANCES = {
    "mini-millennium": 6e-4,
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


def test_stripping_moves_satellites_cold_gas_to_their_hot_gas():
    """Satellites lose cold gas to their own hot-phase gas.

    What it tells apart: the direction (satellites hold less cold gas and more hot plus CGM gas) and,
    through the population's cold, hot and CGM gas, a module that moves the gas from one that deletes
    it (see GAS_TOLERANCES for why the sum is bounded, not conserved, and each simulation
    package's bound; a package with no bound fails). It cannot tell the amounts, the ratchet or the
    destination by regime (the unit tests assert those).
    """
    simulation = compiled_simulation()
    assert simulation in GAS_TOLERANCES, (
        f"no gas bound is calibrated for {simulation}: measure the module and a module "
        "that deletes the stripped gas there and add a bound between the two"
    )
    tolerance = GAS_TOLERANCES[simulation]

    without = _final_galaxies("without", WITHOUT_RUN)
    on = _final_galaxies("with", WITH_RUN)
    assert len(without) == len(on), "the two runs should write the same galaxies"

    satellites = without["Type"] == 1
    assert np.array_equal(satellites, on["Type"] == 1), "the satellites should be the same rows"

    def total(halos, names, rows):
        return sum(float(np.sum(halos[name][rows], dtype=np.float64)) for name in names)

    cold, hot_phase = ("ColdGas",), ("HotGas", "CGMgas")

    # Without stripping the satellites keep the cold gas they cooled as centrals, so there is
    # gas to strip
    assert total(without, cold, satellites) > 0.0, "satellites should have cold gas"

    lost = total(without, cold, satellites) - total(on, cold, satellites)
    gained = total(on, hot_phase, satellites) - total(without, hot_phase, satellites)
    assert lost > 0.0, f"satellites should lose cold gas, lost {lost}"
    assert gained > 0.0, f"satellites should gain hot plus CGM gas, gained {gained}"

    everyone = np.ones(len(without), dtype=bool)
    before = total(without, cold + hot_phase, everyone)
    after = total(on, cold + hot_phase, everyone)
    assert abs(after - before) <= tolerance * before, (
        f"stripping should move gas, not create or destroy it: cold, hot and CGM {before} without, "
        f"{after} with, a change of {(after - before) / before:.3g} against {tolerance:g} for "
        f"{simulation}"
    )


def main():
    """Run the integration cases, removing the runs' temporary directories afterwards."""
    try:
        return run_test_suite(
            [
                test_stripping_moves_satellites_cold_gas_to_their_hot_gas,
            ],
            "sage26rate_ram_pressure_stripping Integration Tests",
        )
    finally:
        RUNS.cleanup()


if __name__ == "__main__":
    sys.exit(main())
