#!/usr/bin/env python3
"""
sage26rate_disk_instability - Integration Test

Validates the disk instability module through one real Mimic run on the committed test trees, in a
pipeline that supplies the disks an instability needs.

The supply pipeline (CGMrecipeOn 0, SFprescription 0): infall supplies the hot gas, cooling the
cold gas, and the star-formation chain the stellar disk; sage26rate_disk_instability then moves the
stars of unstable disks to the bulge. Disk instability alone would act on empty galaxies and write
zeros, so no case runs it that way. The run is configured once and shared by the cases.

Test cases:
  - test_property_values_physical: the run reports no memory leak; unstable disks occur (some rows
    hold a bulge), and every row's BulgeMass and MetalsBulgeMass are non-negative, BulgeMass at
    most StellarMass and MetalsBulgeMass within double rounding of MetalsStellarMass

UnstableDiskGasFraction is an internal hand-off to the downstream modules (not an output
property), so the instability's gas branch is asserted in the C unit tests.

Run (from the repository root, after `make MODEL=sage26rate SIMULATION=mini-millennium`):
  MODEL=sage26rate SIMULATION=mini-millennium python3 \\
    models/sage26rate/modules/sage26rate_disk_instability/_tests/test_integration_sage26rate_disk_instability.py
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
        ("sage26rate_set_disk_scale_radius", "process_full_halo"),
        ("sage26rate_reionization", "process_full_halo"),
        ("sage26rate_prepare_infall_budget", "process_full_halo"),
    ],
    "galaxy_physics": [
        ("sage26rate_apply_infall", "process_full_halo"),
        ("sage26rate_calculate_cooling_budget", "process_by_galaxy"),
        ("sage26rate_apply_cooling", "process_by_galaxy"),
        ("sage26rate_calculate_star_formation", "process_by_galaxy"),
        ("sage26rate_calculate_supernova_feedback", "process_by_galaxy"),
        ("sage26rate_apply_star_formation_supernova", "process_by_galaxy"),
        ("sage26rate_disk_instability", "process_by_galaxy"),
        ("sage26rate_apply_metal_enrichment", "process_by_galaxy"),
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


# Allowance for MetalsBulgeMass above MetalsStellarMass, in units of ColdGas + StellarMass: 16
# double roundings (u = 2^-53), derived in test_property_values_physical
METALS_EXCESS_SCALE = 2.0**-49


def supply_run():
    """Run (once) and return the supply pipeline, asserting a clean exit."""
    if not MIMIC_EXE.exists():
        raise TestSkipped("Mimic not built")
    run = RUNS.run("supply", phase_config=SUPPLY_PHASES, model_params=SUPPLY_PARAMS)
    assert run.returncode == 0, f"Mimic should execute successfully\nSTDERR: {run.stderr}"
    return run


def test_property_values_physical():
    """The run leaks nothing, unstable disks occur, and the bulge stays within SAGE26's bounds.

    SAGE26 clamps BulgeMass to StellarMass after the transfer, and in this pipeline nothing else
    moves BulgeMass or lowers StellarMass (star formation only adds to StellarMass, and there are
    no mergers), so BulgeMass <= StellarMass holds exactly on every row.

    The transfer itself is not capped (the SAGE parity marker on the transfer in
    sage_disk_instability_physics.h), and MetalsBulgeMass has no clamp, so the double roundings
    of one transfer can leave it above MetalsStellarMass. With u = 2^-53: the disk stars
    StellarMass - BulgeMass and the disk mass ColdGas + stars round once each, and so do the gas
    fraction, its complement and the product with disk mass - mcrit (mcrit >= 0), so the moved
    stars exceed the disk's stars by at most u (2 ColdGas + 5 StellarMass). Their metallicity (a
    difference and a quotient, at most 1) and the fused addition to MetalsBulgeMass add at most
    4 u StellarMass, about 9 u (ColdGas + StellarMass) together. The excess does not build up: a
    disk whose metals are not positive moves none, and one whose metals are positive starts
    below MetalsStellarMass again. The bound is METALS_EXCESS_SCALE * (ColdGas + StellarMass),
    16 u, on the row as written. A disk with no stars transfers exactly nothing, so a row with
    StellarMass = 0 has no allowance.
    """
    run = supply_run()
    assert check_no_memory_leaks(run.stdout, run.stderr), "Should not have memory leaks"
    halos, _metadata = load_binary_halos(run.output_dir / "model_z0.000_0")
    assert len(halos) > 0, "Should have output halos"

    bulge = np.asarray(halos["BulgeMass"], dtype=np.float64)
    metals_bulge = np.asarray(halos["MetalsBulgeMass"], dtype=np.float64)
    print(f"  {int(np.sum(bulge > 0))} of {len(halos)} rows hold a bulge")
    assert np.sum(bulge > 0) > 0, "unstable disks should move stars to the bulge on some rows"
    assert np.sum(metals_bulge > 0) > 0, "the moved stars should carry metals to the bulge"

    stellar_mass = np.asarray(halos["StellarMass"], dtype=np.float64)
    disk_scale = METALS_EXCESS_SCALE * (
        np.asarray(halos["ColdGas"], dtype=np.float64) + stellar_mass
    )
    disk_scale[stellar_mass == 0] = 0  # no stars, no transfer, no rounding

    assert (bulge >= 0).all(), "BulgeMass should be >= 0"
    assert (bulge <= stellar_mass).all(), "BulgeMass should not exceed StellarMass"
    assert (metals_bulge >= 0).all(), "MetalsBulgeMass should be >= 0"
    metals_stellar = np.asarray(halos["MetalsStellarMass"], dtype=np.float64)
    assert (
        metals_bulge <= metals_stellar + disk_scale
    ).all(), "MetalsBulgeMass should exceed MetalsStellarMass by at most 2^-49 of the disk scale"


def main():
    """Run this file's tests via the shared framework runner."""
    try:
        return run_test_suite(
            [test_property_values_physical],
            "sage26rate_disk_instability Integration Tests",
        )
    finally:
        RUNS.cleanup()


if __name__ == "__main__":
    sys.exit(main())
