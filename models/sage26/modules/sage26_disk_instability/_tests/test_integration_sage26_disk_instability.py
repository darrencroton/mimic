#!/usr/bin/env python3
"""
sage26_disk_instability - Integration Test

Validates the disk instability module through one real Mimic run on the committed test trees, in a
pipeline that supplies the disks an instability needs.

The supply pipeline (CGMrecipeOn 0, SFprescription 0): infall supplies the hot gas, cooling the
cold gas, and the star-formation chain the stellar disk; sage26_disk_instability then moves the
stars of unstable disks to the bulge. Disk instability alone would act on empty galaxies and write
zeros, so no case runs it that way. The run is configured once and shared by the cases.

Test cases:
  - test_property_values_physical: the run reports no memory leak; unstable disks occur (some rows
    hold a bulge), and every row's BulgeMass and MetalsBulgeMass are non-negative and within
    float rounding of the stellar totals

UnstableDiskGasFraction is an internal hand-off to the downstream modules (not an output
property), so the instability's gas branch is asserted in the C unit tests.

Run (from the repository root, after `make MODEL=sage26 SIMULATION=mini-millennium`):
  MODEL=sage26 SIMULATION=mini-millennium python3 \\
    models/sage26/modules/sage26_disk_instability/_tests/test_integration_sage26_disk_instability.py
"""

import sys
from pathlib import Path

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[5]
sys.path.insert(0, str(REPO_ROOT / "tests"))
from framework import (  # noqa: E402
    MIMIC_EXE,
    SharedRuns,
    TestSkipped,
    check_no_memory_leaks,
    load_binary_halos,
    run_test_suite,
)

RUNS = SharedRuns()

# The gas supply and the star-formation chain, then the disk instability and the metal yield that
# gives the stars, and so the bulge, their metals
SUPPLY_PHASES = {
    "pre_timestep": [
        ("sage26_set_disk_scale_radius", "process_full_halo"),
        ("sage26_reionization", "process_full_halo"),
        ("sage26_prepare_infall_budget", "process_full_halo"),
    ],
    "galaxy_physics": [
        ("sage26_apply_infall", "process_full_halo"),
        ("sage26_calculate_cooling_budget", "process_by_galaxy"),
        ("sage26_apply_cooling", "process_by_galaxy"),
        ("sage26_calculate_star_formation", "process_by_galaxy"),
        ("sage26_calculate_supernova_feedback", "process_by_galaxy"),
        ("sage26_apply_star_formation_supernova", "process_by_galaxy"),
        ("sage26_disk_instability", "process_by_galaxy"),
        ("sage26_apply_metal_enrichment", "process_by_galaxy"),
    ],
    "satellite_mergers": [],
    "post_timestep": [],
}
SUPPLY_PARAMS = {
    "BulgeSizeOn": 0,
    "StarFormingDiskFactor": 3.0,
    "SFprescription": 0,
    "CGMrecipeOn": 0,
    "GlobalBaryonFraction": 0.17,
    "Reionization_z0": 8.0,
    "Reionization_zr": 7.0,
    "H2RadialIntegrationOn": 1,
    "H2RadialNBins": 25,
    "H2RadialRMaxFactor": 5.0,
    "SfrEfficiency": 0.02,
    "EnergySN": 1.0e51,
    "EtaSN": 5.0e-3,
    "ReionizationOn": 1,
    "SupernovaRecipeOn": 1,
    "DiskInstabilityOn": 1,
    "DarkSAGEMode": 0,
    "DustySAGEMode": 0,
    "FeedbackReheatingEpsilon": 3.0,
    "FeedbackEjectionEfficiency": 0.3,
    "FIREmodeOn": 0,
    "RecycleFraction": 0.43,
    "Yield": 0.025,
    "FracZleaveDisk": 0.0,
}


# Largest excess of the bulge over the stellar total, in units of ColdGas + StellarMass: twice
# the float32 rounding of the disk mass (2^-23), the measured maximum being 1.09 * 2^-24
BULGE_EXCESS_SCALE = 2.0**-22


def supply_run():
    """Run (once) and return the supply pipeline, asserting a clean exit."""
    if not MIMIC_EXE.exists():
        raise TestSkipped("Mimic not built")
    run = RUNS.run("supply", phase_config=SUPPLY_PHASES, model_params=SUPPLY_PARAMS)
    assert run.returncode == 0, f"Mimic should execute successfully\nSTDERR: {run.stderr}"
    return run


def test_property_values_physical():
    """The run leaks nothing, unstable disks occur, and the bulge stays within SAGE26's rounding.

    SAGE26 caps neither the transfer nor the bulge (the SAGE parity marker on the transfer in
    sage_disk_instability_physics.h): the disk mass ColdGas + (StellarMass - BulgeMass) is summed
    in float, unstable_stars follows from it, and the transfer goes straight into the float
    BulgeMass with no clamp to StellarMass. The one float32 rounding of the disk mass can so leave
    BulgeMass above StellarMass by about 2^-24 of (ColdGas + StellarMass), and once it is above no
    further transfer follows. The bound is therefore BULGE_EXCESS_SCALE * (ColdGas + StellarMass),
    2^-22, and the same mass scale bounds the metals, since the transferred stars' metallicity is at
    most 1. A disk with no stars transfers exactly nothing, so a row with StellarMass = 0 has no
    allowance. Measured on micro-Uchuu (95 rows with the bulge above StellarMass): at most
    1.09 * 2^-24 of that scale; a wrong transfer would exceed the bound by orders of magnitude.
    """
    run = supply_run()
    assert check_no_memory_leaks(run.stdout, run.stderr), "Should not have memory leaks"
    halos, _metadata = load_binary_halos(run.output_dir / "model_z0.000_0")
    assert len(halos) > 0, "Should have output halos"

    bulge = np.asarray(halos["BulgeMass"], dtype=np.float32)
    metals_bulge = np.asarray(halos["MetalsBulgeMass"], dtype=np.float32)
    print(f"  {int(np.sum(bulge > 0))} of {len(halos)} rows hold a bulge")
    assert np.sum(bulge > 0) > 0, "unstable disks should move stars to the bulge on some rows"
    assert np.sum(metals_bulge > 0) > 0, "the moved stars should carry metals to the bulge"

    stellar_mass = np.asarray(halos["StellarMass"], dtype=np.float32)
    disk_scale = np.float32(BULGE_EXCESS_SCALE) * (
        np.asarray(halos["ColdGas"], dtype=np.float32) + stellar_mass
    )
    disk_scale[stellar_mass == 0] = 0  # no stars, no transfer, no rounding

    def within_rounding(bulge_values, stellar_values):
        """Bulge at most the disk-mass rounding allowance above the stellar total."""
        return bulge_values <= np.asarray(stellar_values, dtype=np.float32) + disk_scale

    assert (bulge >= 0).all(), "BulgeMass should be >= 0"
    assert within_rounding(
        bulge, halos["StellarMass"]
    ).all(), "BulgeMass should exceed StellarMass by at most 2^-22 of (ColdGas + StellarMass)"
    assert (metals_bulge >= 0).all(), "MetalsBulgeMass should be >= 0"
    assert within_rounding(
        metals_bulge, halos["MetalsStellarMass"]
    ).all(), "MetalsBulgeMass should exceed MetalsStellarMass by at most the same allowance"


def main():
    """Run this file's tests via the shared framework runner."""
    try:
        return run_test_suite(
            [test_property_values_physical],
            "sage26_disk_instability Integration Tests",
        )
    finally:
        RUNS.cleanup()


if __name__ == "__main__":
    sys.exit(main())
