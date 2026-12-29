#!/usr/bin/env python3
"""
sage_radio_mode_heating - Integration Test

Validates the radio-mode AGN module through real Mimic runs on the committed test trees.

One pipeline, the gas pipeline: infall, cooling, the star-formation chain and the disk
instability's quasar-mode growth (which seeds the black holes the radio mode heats with) around the
radio mode. It is run at RadioModeEfficiency 0.08 with the Bondi recipe, with the radio mode off
(AGNrecipe 0) and at the higher efficiency 0.20, each configured once and shared between the cases.

Test cases:
  - test_agn_physics_correctness: on the Bondi run the outputs are finite and non-negative, black
    holes exist in massive halos, centrals hold hot gas below their halo mass, radio-mode heating
    acts on some galaxies, and the run leaves no memory leak
  - test_parameter_sensitivity: AGNrecipe 0 heats no row and seeds no black hole; the two
    efficiencies heat some rows and give different Heating and BlackHoleMass
  - test_published_radio_heating: the shipped pipeline with PublishedRadioHeating 1 starts at
    RadioModeEfficiency 2.0 and 10, heats galaxies, and leaves finite, non-negative reservoirs

Run (from the repository root, after `make MODEL=sage16 SIMULATION=mini-millennium`):
  MODEL=sage16 SIMULATION=mini-millennium python3 \\
    models/sage16/modules/sage_radio_mode_heating/_tests/test_integration_sage_radio_mode_heating.py
"""

import sys
from pathlib import Path

import numpy as np
import yaml

REPO_ROOT = Path(__file__).resolve().parents[5]
sys.path.insert(0, str(REPO_ROOT / "tests"))
from framework import (  # noqa: E402
    MIMIC_EXE,
    SharedRuns,
    TestSkipped,
    check_no_memory_leaks,
    load_binary_halos,
    run_test_suite,
    shipped_run_file,
)

RUNS = SharedRuns()

# The gas supply, the star-formation chain and the disk instability's quasar-mode growth, which
# seeds the black holes the radio mode heats with
GAS_PHASES = {
    "pre_timestep": [
        ("sage_set_disk_scale_radius", "process_full_halo"),
        ("sage_reionization", "process_full_halo"),
        ("sage_prepare_infall_budget", "process_full_halo"),
    ],
    "galaxy_physics": [
        ("sage_apply_infall", "process_full_halo"),
        ("sage_calculate_cooling_budget", "process_by_galaxy"),
        ("sage_radio_mode_heating", "process_by_galaxy"),
        ("sage_apply_cooling", "process_by_galaxy"),
        ("sage_calculate_star_formation", "process_by_galaxy"),
        ("sage_calculate_supernova_feedback", "process_by_galaxy"),
        ("sage_apply_star_formation_supernova", "process_by_galaxy"),
        ("sage_disk_instability", "process_by_galaxy"),
        ("sage_quasar_mode", "process_by_galaxy"),
    ],
    "satellite_mergers": [],
    "post_timestep": [],
}


def gas_params(radio_mode_efficiency, agn_recipe):
    """The gas pipeline's parameters with the two radio-mode parameters."""
    return {
        "RadioModeEfficiency": radio_mode_efficiency,
        "AGNrecipe": agn_recipe,
        "GlobalBaryonFraction": 0.17,
        "SfrEfficiency": 0.02,
        "StarFormingDiskFactor": 3.0,
        "FeedbackReheatingEpsilon": 3.0,
        "FeedbackEjectionEfficiency": 0.3,
        "RecycleFraction": 0.43,
        "BlackHoleGrowthRate": 0.01,
        "QuasarModeEfficiency": 0.001,
    }


GAS_BONDI = ("gas_bondi", GAS_PHASES, gas_params(0.08, 2))
GAS_OFF = ("gas_off", GAS_PHASES, gas_params(0.08, 0))
GAS_HIGH_EFFICIENCY = ("gas_high_efficiency", GAS_PHASES, gas_params(0.20, 2))


def run_configuration(name, phases, params):
    """Run (once) and return the named configuration, asserting a clean exit."""
    if not MIMIC_EXE.exists():
        raise TestSkipped("Mimic not built")
    run = RUNS.run(name, phase_config=phases, model_params=params)
    assert run.returncode == 0, f"Mimic should execute successfully\nSTDERR: {run.stderr}"
    return run


def load_z0_halos(configuration):
    """The z = 0 output rows of a configuration."""
    run = run_configuration(*configuration)
    halos, _metadata = load_binary_halos(run.output_dir / "model_z0.000_0")
    assert len(halos) > 0, "Should have output halos"
    return halos


def test_agn_physics_correctness():
    """AGN physics is physically reasonable on the gas pipeline.

    Validates:
    - the black hole, hot gas and Heating outputs are finite and non-negative
    - black holes exist in massive halos and are a small fraction of the halo mass
    - centrals hold hot gas, bounded by the halo mass
    - radio-mode heating acts on some galaxies
    - the run leaves no memory leak

    The radio-mode rate is proportional to the black hole mass and acts only on cooling hot gas, so
    the pipeline supplies both: infall and cooling give the hot and cold gas, the star-formation
    chain the stellar disk, and the disk instability's quasar-mode growth seeds the black holes.

    The hot gas bound applies to centrals: a central's hot gas is part of its FoF group's baryons,
    which the infall budget sets to HaloBaryonFraction * Mvir (sage_prepare_infall_budget), far
    below Mvir. A satellite keeps the hot gas it held as a central while its subhalo's Mvir is
    stripped (only sage_satellite_stripping, not in this pipeline, removes it), so its hot gas
    can exceed its current Mvir and is not bounded by it.
    """
    halos = load_z0_halos(GAS_BONDI)
    run = run_configuration(*GAS_BONDI)
    assert check_no_memory_leaks(run.stdout, run.stderr), "Should not have memory leaks"

    bh_mass = halos["BlackHoleMass"]
    hot_gas = halos["HotGas"]
    heating = halos["Heating"]
    mvir = halos["Mvir"]

    for name, values in (("BlackHoleMass", bh_mass), ("HotGas", hot_gas), ("Heating", heating)):
        assert np.all(np.isfinite(values)), f"{name} should be finite"
        assert np.all(values >= 0.0), f"{name} should be non-negative"

    # Typical M_BH / M_halo is 1e-3 to 1e-5; the largest value on this run is about 5e-5
    bh_in_massive_halos = (mvir > 10.0) & (bh_mass > 0)
    assert np.sum(bh_in_massive_halos) > 0, "massive halos should host black holes"
    bh_fraction = bh_mass[bh_in_massive_halos] / mvir[bh_in_massive_halos]
    assert np.all(
        bh_fraction < 1e-3
    ), "BH mass should be < 1e-3 of the halo mass (run maximum 5e-5)"
    print(f"  BH mass fraction in massive halos: {np.mean(bh_fraction):.4e}")

    centrals = (mvir > 1.0) & (halos["Type"] == 0)
    assert np.sum(centrals & (hot_gas > 0)) > 0, "some centrals should hold hot gas"
    assert np.all(hot_gas[centrals] / mvir[centrals] <= 1.0), "Hot gas cannot exceed the halo mass"

    assert np.sum(heating > 0) > 0, "radio-mode heating should act on some galaxies"


def test_parameter_sensitivity():
    """The radio-mode parameters act on the gas pipeline.

    Validates:
    - AGNrecipe 0 turns the radio mode off: no row is heated and, as in SAGE, the quasar-mode
      growth seeds no black hole
    - RadioModeEfficiency is read and acts: 0.08 and 0.20 both heat some rows and give different
      Heating and BlackHoleMass. No direction is asserted: the radio mode's feedback on the cooling
      that feeds it and the quasar-mode growth makes the z = 0 totals non-monotonic
    """
    off = load_z0_halos(GAS_OFF)
    middle = load_z0_halos(GAS_BONDI)
    high = load_z0_halos(GAS_HIGH_EFFICIENCY)

    for name, halos in (("off", off), ("0.08", middle), ("0.20", high)):
        print(
            f"  {name}: BlackHoleMass {np.sum(halos['BlackHoleMass']):.3e}, "
            f"Heating {np.sum(halos['Heating']):.3e} on {int(np.sum(halos['Heating'] > 0))} rows"
        )

    assert np.all(off["Heating"] == 0.0), "AGNrecipe 0 should heat no row"
    assert np.all(off["BlackHoleMass"] == 0.0), "AGNrecipe 0 should seed no black hole"
    assert np.sum(middle["Heating"]) > 0, "the efficiency 0.08 should heat some rows"
    assert np.sum(high["Heating"]) > 0, "the efficiency 0.20 should heat some rows"
    for field in ("Heating", "BlackHoleMass"):
        assert not np.array_equal(
            middle[field], high[field]
        ), f"RadioModeEfficiency should change {field}"


def shipped_configuration(name, **params):
    """The shipped run file's pipeline and parameters, with the given parameters changed."""
    modules = yaml.safe_load(shipped_run_file().read_text())["modules"]
    phases = {"pre_timestep": modules["pre_timestep"], **modules["phases"]}
    phases["post_timestep"] = modules["post_timestep"] or []
    pipeline = {
        phase: [entry for item in entries for entry in item.items()]
        for phase, entries in phases.items()
    }
    return name, pipeline, {**modules["parameters"], **params}


def test_published_radio_heating():
    """The shipped pipeline runs with the published heating at efficiencies above 1.

    Validates:
    - with PublishedRadioHeating 1 the whole pipeline starts and finishes at RadioModeEfficiency
      2.0 and at 10, without a memory leak
    - some galaxies are heated, and every reservoir and Heating is finite and non-negative; the hot
      metals may be negative by a rounding residue, which the supernova ejection leaves (about
      1e-20) when it empties the hot gas, with or without the published heating
    - the parameter acts: at the shipped efficiency it changes Heating and StellarMass
    """
    lowest = dict.fromkeys(("StellarMass", "ColdGas", "HotGas", "BlackHoleMass", "Heating"), 0.0)
    lowest["MetalsHotGas"] = -1e-15
    published = {"PublishedRadioHeating": 1}
    configurations = (
        shipped_configuration("published_2", RadioModeEfficiency=2.0, **published),
        shipped_configuration("published_10", RadioModeEfficiency=10, **published),
    )
    for configuration in configurations:
        name = configuration[0]
        halos = load_z0_halos(configuration)
        run = run_configuration(*configuration)
        assert check_no_memory_leaks(run.stdout, run.stderr), f"{name}: memory leak"
        assert np.sum(halos["Heating"] > 0) > 0, f"{name}: some galaxies should be heated"
        for field, minimum in lowest.items():
            assert np.all(np.isfinite(halos[field])), f"{name}: {field} should be finite"
            assert np.all(halos[field] >= minimum), f"{name}: {field} should be non-negative"

    default = load_z0_halos(shipped_configuration("shipped_default"))
    corrected = load_z0_halos(shipped_configuration("shipped_published", **published))
    for field in ("Heating", "StellarMass"):
        assert not np.array_equal(
            default[field], corrected[field]
        ), f"PublishedRadioHeating should change {field}"


def main():
    """Run this file's tests via the shared framework runner."""
    try:
        return run_test_suite(
            [
                test_agn_physics_correctness,
                test_parameter_sensitivity,
                test_published_radio_heating,
            ],
            "sage_radio_mode_heating Integration Tests",
        )
    finally:
        RUNS.cleanup()


if __name__ == "__main__":
    sys.exit(main())
