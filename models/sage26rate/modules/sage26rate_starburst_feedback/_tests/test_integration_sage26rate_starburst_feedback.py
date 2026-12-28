#!/usr/bin/env python3
"""
sage26rate_starburst_feedback - Integration Test

Validates: the disk-instability burst through a full gas-supply pipeline.

The merger-event channel of the module is integration-tested with the other merger event
consumers in sage26rate_resolve_mergers_and_disruption/_tests/
test_integration_sage26rate_merger_event_consumers.py; its parameters, guards and exact
reservoir arithmetic are unit-tested in test_unit_sage26rate_starburst_feedback.c.

Test cases:
  - test_full_pipeline_burst: reionization, infall, reincorporation, cooling, disk instability
    and the burst run in one pipeline that supplies cold gas. Some galaxies must burst (a
    positive StarFormationRate, which no other module in this pipeline writes), a bursting row
    must carry stars, bulge, instability-channel bulge and outflow, no row may carry
    merger-channel bulge (the pipeline has no mergers), BulgeMass must not exceed StellarMass, and
    every written reservoir must be finite and non-negative.
    The run also reports no memory leak.

Author: Mimic Development Team
Date: 2025-12-23
"""

import sys
from pathlib import Path

import numpy as np

# Repository root and paths
REPO_ROOT = Path(__file__).parent.parent.parent.parent.parent.parent
sys.path.insert(0, str(REPO_ROOT / "tests"))
from framework import (
    MIMIC_EXE,
    SharedRuns,
    TestSkipped,
    check_no_memory_leaks,
    load_binary_halos,
    run_test_suite,
)

RUNS = SharedRuns()

# Lowest MetalsEjectedGas allowed on a row whose EjectedGas is itself a cancellation residue (at
# most EJECTED_RESIDUE_CEILING): about 1,000 times the -8.5e-19 measured on the parent sage26,
# whose reservoirs are float (its residue rows carry EjectedGas up to 6e-23). The reservoirs here
# are double, so the floor is far looser than their rounding
METALS_EJECTED_RESIDUE_FLOOR = -1.0e-15
EJECTED_RESIDUE_CEILING = 1.0e-15
FLOAT_TINY = np.finfo(np.float32).tiny

# The gas supply (reionization, infall, reincorporation, cooling), the instability trigger and
# the burst. There is no disk star formation module and no merger module, so every star in the
# output comes from the burst module's disk-instability channel.
FULL_PIPELINE_PHASES = {
    "pre_timestep": [
        ("sage26rate_reionization", "process_full_halo"),
        ("sage26rate_prepare_infall_budget", "process_full_halo"),
        ("sage26rate_set_disk_scale_radius", "process_full_halo"),
    ],
    "galaxy_physics": [
        # Gas accretion chain
        ("sage26rate_apply_infall", "process_full_halo"),
        ("sage26rate_reincorporation", "process_full_halo"),
        # Cooling chain
        ("sage26rate_calculate_cooling_budget", "process_by_galaxy"),
        ("sage26rate_apply_cooling", "process_by_galaxy"),
        # Disk instability sets UnstableDiskGasFraction; the burst consumes it
        ("sage26rate_disk_instability", "process_by_galaxy"),
        ("sage26rate_starburst_feedback", "process_by_galaxy"),
    ],
    "satellite_mergers": [],
    "post_timestep": [],
}

FULL_PIPELINE_PARAMS = {
    # Required by the burst module: SFprescription 0, cold-gas bursts, fixed-epsilon feedback,
    # no CGM routing, no bulge sizes
    "SFprescription": 0,
    "StarburstColdGasOn": 1,
    "FIREmodeOn": 0,
    "CGMrecipeOn": 0,
    "BulgeSizeOn": 0,
    # Infall and reionization
    "GlobalBaryonFraction": 0.17,
    "Reionization_z0": 8.0,
    "Reionization_zr": 7.0,
    # No AGNrecipe: no module here reads it (no radio mode, quasar mode or regime-aware cooling,
    # and the burst module reads it only for a process_per_event quasar mode), and Mimic refuses
    # a key that no configured module reads
    # Reincorporation
    "ReIncorporationFactor": 0.15,
    # Disk instability
    "StarFormingDiskFactor": 3.0,
    # The burst
    "EnergySN": 1.0e51,
    "EtaSN": 5.0e-3,
    "ReionizationOn": 1,
    "DiskInstabilityOn": 1,
    "DarkSAGEMode": 0,
    "FeedbackReheatingEpsilon": 3.0,
    "FeedbackEjectionEfficiency": 0.5,
    "RecycleFraction": 0.43,
    "Yield": 0.03,
    "FracZleaveDisk": 0.5,
    "ThresholdMajorMerger": 0.3,
}


def test_full_pipeline_burst():
    """Disk-instability bursts happen in a pipeline that supplies gas, and credit one channel

    The only writer of StarFormationRate in this pipeline is the burst, so a positive rate
    marks a galaxy that burst in its last snapshot. Such a galaxy formed stars, put them in
    its bulge through the instability channel (the pipeline has no mergers, so the merger
    channel's MergerBulgeMass stays 0 in every row) and reheated gas into its outflow.

    Every written reservoir is held to 0 except MetalsEjectedGas, which may be negative only on a
    row with EjectedGas at most EJECTED_RESIDUE_CEILING and down to
    METALS_EJECTED_RESIDUE_FLOOR. sage26rate_reincorporation subtracts Z * reincorporated after
    clamping reincorporated to EjectedGas, which can leave a cancellation residue in
    MetalsEjectedGas (a SAGE-parity behaviour). Measured on the parent sage26, whose reservoirs are
    float, on micro-Uchuu: 10 of 309,156 rows, minimum -8.5e-19; mini-Millennium is too small to
    show it.

    The outflow check skips a StarFormationRate below the smallest normal float: measured on the
    parent sage26 on micro-Uchuu, 3 orphans of 309,156 carry about 1e-44 with ColdGas 0 and an
    outflow rate of exactly 0 (underflow). The stars, bulge and instability-channel checks still
    cover them.

    BulgeMass <= StellarMass holds exactly. The pipeline has no disk star formation, no mergers
    and no stellar stripping, so a galaxy's StellarMass and BulgeMass change only through its own
    bursts and instability transfers, and each ends with BulgeMass clamped to StellarMass: the
    burst after it adds its locked stars to both, the instability after its transfer (the
    post-merger recheck does not run: the pipeline has no mergers).
    """
    if not MIMIC_EXE.exists():
        raise TestSkipped("Mimic not built")

    run = RUNS.run(
        "starburst_full_pipeline",
        phase_config=FULL_PIPELINE_PHASES,
        model_params=FULL_PIPELINE_PARAMS,
    )
    assert run.returncode == 0, f"Mimic should execute successfully\nSTDERR: {run.stderr}"
    assert check_no_memory_leaks(run.stdout, run.stderr), "Should not have memory leaks"

    halos, _metadata = load_binary_halos(run.output_dir / "model_z0.000_0")
    assert len(halos) > 0, "Should have output halos"

    # The supply pipeline gives the galaxies cold gas to burst
    assert np.sum(halos["ColdGas"]) > 0.0, "Infall and cooling should supply cold gas"

    # Every reservoir the burst writes is finite and non-negative
    for name in (
        "StellarMass",
        "BulgeMass",
        "InstabilityBulgeMass",
        "MergerBulgeMass",
        "ColdGas",
        "HotGas",
        "EjectedGas",
        "StarFormationRate",
        "SupernovaOutflowRate",
        "MetalsStellarMass",
        "MetalsBulgeMass",
        "MetalsColdGas",
        "MetalsHotGas",
        "MetalsEjectedGas",
    ):
        values = halos[name]
        assert np.all(np.isfinite(values)), f"{name} should be finite"
        if name == "MetalsEjectedGas":
            residue = (halos["EjectedGas"] <= EJECTED_RESIDUE_CEILING) & (
                values >= METALS_EJECTED_RESIDUE_FLOOR
            )
            assert np.all((values >= 0.0) | residue), (
                f"{name} should be non-negative, or a residue down to "
                f"{METALS_EJECTED_RESIDUE_FLOOR} where EjectedGas is a residue"
            )
        else:
            assert np.all(values >= 0.0), f"{name} should be non-negative"

    # Some galaxies burst, and a bursting galaxy carries the burst's products
    bursting = halos["StarFormationRate"] > 0.0
    assert np.any(bursting), "Some galaxy should burst in the full pipeline"
    assert np.all(halos["StellarMass"][bursting] > 0.0), "A bursting galaxy has formed stars"
    assert np.all(halos["BulgeMass"][bursting] > 0.0), "A burst's stars go to the bulge"
    assert np.all(
        halos["InstabilityBulgeMass"][bursting] > 0.0
    ), "A disk-instability burst credits the instability channel"
    # A rate below the smallest normal float is underflow residue and carries no outflow
    normal_burst = halos["StarFormationRate"] >= FLOAT_TINY
    assert np.any(normal_burst), "Some galaxy should burst at a normal star formation rate"
    assert np.all(
        halos["SupernovaOutflowRate"][normal_burst] > 0.0
    ), "A burst reheats gas into the outflow"
    assert np.all(
        halos["MergerBulgeMass"] == 0.0
    ), "Without mergers no burst credits the merger channel"

    # Every burst and every instability transfer clamps BulgeMass to StellarMass
    assert np.all(
        halos["BulgeMass"] <= halos["StellarMass"]
    ), "BulgeMass should not exceed StellarMass"


def main():
    """Run this file's tests via the shared framework runner."""
    try:
        return run_test_suite(
            [test_full_pipeline_burst], "sage26rate_starburst_feedback Integration Tests"
        )
    finally:
        RUNS.cleanup()


if __name__ == "__main__":
    sys.exit(main())
