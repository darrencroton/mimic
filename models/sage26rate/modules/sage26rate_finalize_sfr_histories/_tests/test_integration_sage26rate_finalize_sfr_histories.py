#!/usr/bin/env python3
"""
sage26rate_finalize_sfr_histories - Integration Test

Validates: the module's effect on a real run, in post_timestep of the physics pipeline.

sage26rate_sample_disk_history adds the stars each substep's rate phase formed, over the substep,
to the per-substep history SfrDisk[bin], and the finaliser averages the bins into SfrDisk,
SfrBulge, SfrDiskZ and SfrBulgeZ once per FoF, as SAGE26's writer does. Without bursts in the
pipeline, the mean disk rate over the substeps is the snapshot's disk stellar mass formed over
its interval, which StarFormationRate also holds (sage26rate_record_rates forms it from the whole
snapshot's stars); the two are formed in different float orders, so they agree to float rounding,
not bit for bit.

Each distinct configuration is run once and shared between the cases: the pipeline with the
finaliser at 10 substeps, the same without it, and the pipeline with the finaliser at 13.

Test cases:
  - test_only_sfr_outputs_change: with and without the finaliser, every field but the
    four averages is identical, and without it the four stay zero
  - test_disk_average_matches_formed_mass: SfrDisk equals StarFormationRate to float
    rounding at 10 and at 13 substeps (bins shared) on every row, orphans included, whose
    histories the merger clock zeroes at joining; SfrBulge and SfrBulgeZ are zero without bursts,
    and SfrDiskZ is a metallicity in [0, 1]
"""

import sys
from pathlib import Path

import numpy as np

# Add tests directory to path to import framework
REPO_ROOT = Path(__file__).parent.parent.parent.parent.parent.parent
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

SFR_OUTPUTS = ("SfrDisk", "SfrBulge", "SfrDiskZ", "SfrBulgeZ")

# The merger clock zeroes the histories of every carried row at joining: the histories are
# inherited, so without it they would accumulate over the snapshots. The disk scale radius sets
# the star-forming disk (reff = 3 r_s): without it no stars form
PRE_TIMESTEP = [
    ("sage26rate_initialise_merger_clock", "process_full_halo"),
    ("sage26rate_set_disk_scale_radius", "process_full_halo"),
    ("sage26rate_reionization", "process_full_halo"),
    ("sage26rate_determine_regime", "process_full_halo"),
    ("sage26rate_prepare_infall_budget", "process_full_halo"),
]

# The rate phase feeds the cold disk and forms its stars and metals
FLOWS = [
    ("sage26rate_infall", "process_rates"),
    ("sage26rate_cooling", "process_rates"),
    ("sage26rate_star_formation", "process_rates"),
    ("sage26rate_metal_yield", "process_rates"),
]

# StarFormationRate, with which SfrDisk is compared
RECORD_RATES = ("sage26rate_record_rates", "process_by_galaxy")

# The pipeline with the finaliser, and the same without it: the disk history is sampled around the
# rate phase, and there is no burst module
WITH_FINALISER = {
    "pre_timestep": PRE_TIMESTEP,
    "heating_before_flows": [("sage26rate_remember_heating", "process_by_galaxy")],
    "segment_start": [("sage26rate_note_segment_start", "process_by_galaxy")],
    "flows": FLOWS,
    "disk_history": [("sage26rate_sample_disk_history", "process_by_galaxy")],
    "heating_after_flows": [("sage26rate_remember_heating", "process_by_galaxy")],
    "post_timestep": [RECORD_RATES, ("sage26rate_finalize_sfr_histories", "process_full_halo")],
}
WITHOUT_FINALISER = {**WITH_FINALISER, "post_timestep": [RECORD_RATES]}

MODEL_PARAMS = {
    "GlobalBaryonFraction": 0.17,
    "Reionization_z0": 8.0,
    "Reionization_zr": 7.0,
    "MShockMsun": 6.0e11,
    "RadioModeEfficiency": 0.0584,
    "SfrEfficiency": 0.05,
    "EnhancedSFEfficiency": 0.2,
    "FFBMaxMassLoading": 4.0,
    "StarFormingDiskFactor": 3.0,
    "EnergySN": 1.0e51,
    "EtaSN": 5.0e-3,
    "FeedbackReheatingEpsilon": 2.9,
    "FeedbackEjectionEfficiency": 0.3,
    "RecycleFraction": 0.43,
    "Yield": 0.025,
    "FracZleaveDisk": 0.0,
}


def _run(with_finaliser, substeps):
    """The shared run of the pipeline, with or without the finaliser, at the substep count."""
    if not MIMIC_EXE.exists():
        raise TestSkipped("Mimic not built")
    name = f"sage26rate_finalize_sfr_{'with' if with_finaliser else 'without'}_{substeps}"
    run = RUNS.run(
        name,
        phase_config=WITH_FINALISER if with_finaliser else WITHOUT_FINALISER,
        model_params=MODEL_PARAMS,
        substeps=substeps,
    )
    assert run.returncode == 0, f"{name} should succeed\nStderr: {run.stderr}"
    assert check_no_memory_leaks(run.stdout, run.stderr), f"{name} reported a memory leak"
    galaxies, _ = load_binary_halos(run.output_dir / "model_z0.000_0")
    assert len(galaxies) > 0, f"{name} should write galaxies"
    return galaxies


def test_only_sfr_outputs_change():
    """
    The finaliser writes the four averages and nothing else

    Expected: identical rows in both runs; every field but the four averages is
    bit-identical; without the finaliser the four are zero; with it SfrDisk is
    positive somewhere.
    """
    raw = _run(False, 10)
    fin = _run(True, 10)

    assert len(raw) == len(fin), "both runs should write the same rows"
    assert raw.dtype == fin.dtype, "both runs should write the same fields"

    for field in raw.dtype.names:
        if field in SFR_OUTPUTS:
            continue
        same = np.array_equal(raw[field], fin[field], equal_nan=True)
        assert same, f"{field} should not depend on the finaliser"

    for field in SFR_OUTPUTS:
        assert np.all(raw[field] == 0), f"without the finaliser {field} should stay zero"
    forming = int(np.sum(fin["SfrDisk"] > 0))
    assert forming > 0, "some galaxies should form disk stars"
    print(f"  only the four averages change ({forming} forming)")


def test_disk_average_matches_formed_mass():
    """
    SfrDisk is the snapshot's mean disk rate at any substep count

    Expected: at 10 and at 13 substeps (where several substeps share a bin and the
    rate divisor is 13), SfrDisk equals StarFormationRate to float rounding on every
    row, whose histories the merger clock zeroes at joining, whatever its Type. This pipeline has
    no merger pass, so orphans persist; an orphan's histories are zeroed like any other row's,
    so its SfrDisk equals the snapshot's own StarFormationRate too. With no burst module
    SfrBulge and SfrBulgeZ are zero; SfrDiskZ lies in [0, 1] (a disk forming from
    metal-free gas has SfrDiskZ 0).
    """
    for substeps in (10, 13):
        gal = _run(True, substeps)

        sfr = gal["StarFormationRate"].astype(np.float64)
        disk = gal["SfrDisk"].astype(np.float64)
        orphan = gal["Type"] == 2
        assert np.all(np.isfinite(disk)) and np.all(disk >= 0), "SfrDisk is finite, >= 0"
        assert np.sum(orphan) > 0, "the run should write orphan rows"
        assert np.allclose(
            disk, sfr, rtol=1e-4, atol=1e-10
        ), f"SfrDisk should equal StarFormationRate to float rounding ({substeps} substeps)"
        assert np.all(gal["SfrBulge"] == 0), "no burst module: SfrBulge is zero"
        assert np.all(gal["SfrBulgeZ"] == 0), "no burst module: SfrBulgeZ is zero"
        z = gal["SfrDiskZ"]
        assert np.all((z >= 0) & (z <= 1)), "SfrDiskZ is a metallicity in [0, 1]"
        forming = disk > 0
        assert np.sum(forming) > 0, f"some galaxies should form disk stars ({substeps} substeps)"
        worst = np.max(np.abs(disk - sfr) / np.maximum(sfr, 1e-30))
        print(
            f"  {substeps} substeps: {int(np.sum(forming))} of {len(gal)} forming, "
            f"max relative difference {worst:.2e} on {len(gal)} rows "
            f"({int(np.sum(orphan))} orphans)"
        )


def main():
    """Run this file's tests via the shared framework runner."""
    try:
        return run_test_suite(
            [test_only_sfr_outputs_change, test_disk_average_matches_formed_mass],
            "sage26rate_finalize_sfr_histories Integration Tests",
        )
    finally:
        RUNS.cleanup()


if __name__ == "__main__":
    sys.exit(main())
