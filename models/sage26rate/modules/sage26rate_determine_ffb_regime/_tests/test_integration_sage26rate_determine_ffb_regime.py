#!/usr/bin/env python3
"""
sage26rate_determine_ffb_regime - Integration Test

Validates: SAGE26's feedback-free-burst classifier through real runs of mimic on the committed
test trees: it writes only its domain. The placement and cross-module refusals are in the module's C tests.

Every configuration sets every key its modules read, explicitly. The keys come from each configured
module's module_info.yaml `parameters` list, which `make lint-parameters` holds to the code, with
the vertical run file's values (models/sage26rate/input/sage26rate_mini-millennium.yaml). No CGM
classifier is configured, so every Regime is -1 and the star-formation modules route to the hot
gas. The run uses Mimic's fixed scheme at 10 substeps per interval, the value of
SubSteps in the vertical run file, whose dynamic scheme it does not use, and writes snapshots 63 and
16 (the FFB snapshot).

Minimal pipeline, in the run file's order:
  pre_timestep:   sage26rate_determine_ffb_regime
  galaxy_physics: sage26rate_ffb_star_formation, sage26rate_calculate_star_formation,
                  sage26rate_apply_star_formation_supernova
  - sage26rate_determine_ffb_regime: the module under test. Its reads Type, Mvir and MostBoundID are
    core and simulation halo properties.
  - sage26rate_ffb_star_formation: the module's guard requires it in a
    substep phase, by galaxy.
  - sage26rate_calculate_star_formation: the transaction's guard requires it immediately after.
  - sage26rate_apply_star_formation_supernova: sage26rate_calculate_star_formation refuses to run
    without it (sage26rate_calculate_star_formation.c, its init's dependency check).

The module writes its domain (the observable list):
  - FFBRegime: in {0, 1} on every output row of both snapshots (range [0, 1], creation value 0;
    README.md, "Properties": "Writes: FFBRegime").
  - Witness: at least one row with FFBRegime 1 at snapshot 16.
  - Exceptions: none. FFBRegime is the only output property the module writes (it also sets the
    internal FFBDraw, which is not output).

Run (from the repository root, after `make MODEL=sage26rate SIMULATION=mini-millennium`):
  MODEL=sage26rate SIMULATION=mini-millennium python3 models/sage26rate/modules/\\
sage26rate_determine_ffb_regime/_tests/test_integration_sage26rate_determine_ffb_regime.py
"""

import sys
from pathlib import Path

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[5]
sys.path.insert(0, str(REPO_ROOT / "tests"))

from framework import (  # noqa: E402
    run_test_suite,
)

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "_tests"))
from sage26rate_run_helpers import (  # noqa: E402
    PackageRuns,
    assert_runs,
    require_mimic,
    require_pair,
)

MODULE = "sage26rate_determine_ffb_regime"
TRANSACTION = "sage26rate_ffb_star_formation"
FH = "process_full_halo"
BG = "process_by_galaxy"

# The substeps per interval of Mimic's fixed scheme (the value of SubSteps in the vertical run
# file, whose dynamic scheme these runs do not use) and the snapshots written, with their binary
# output files on mini-millennium's committed test trees (16 is the FFB snapshot, z = 7.272)
SUBSTEPS = 10
FFB_SNAPSHOT = 16
OUTPUT_FILES = {63: "model_z0.000_0", FFB_SNAPSHOT: "model_z7.272_0"}

# The vertical run file's values for every key the configuration below reads
PARAMETER_VALUES = {
    "EnhancedSFEfficiency": 0.2,
    "StarFormingDiskFactor": 3.0,
    "RecycleFraction": 0.43,
    "EnergySN": 1.0e51,
    "EtaSN": 5.0e-3,
    "FeedbackReheatingEpsilon": 2.9,
    "FeedbackEjectionEfficiency": 0.3,
    "Yield": 0.025,
    "FracZleaveDisk": 0.0,
    "SfrEfficiency": 0.05,
}

STAR_FORMATION = [
    (TRANSACTION, BG),
    ("sage26rate_calculate_star_formation", BG),
    ("sage26rate_apply_star_formation_supernova", BG),
]
MINIMAL = {
    "pre_timestep": [(MODULE, FH)],
    "galaxy_physics": STAR_FORMATION,
}

# ============================================================================
# HELPERS
# ============================================================================


RUNS = PackageRuns(MODULE, PARAMETER_VALUES, OUTPUT_FILES, SUBSTEPS)
parameters_for = RUNS.parameters_for
mimic_run = RUNS.mimic_run
load_snapshot = RUNS.load_snapshot


# ============================================================================
# TEST CASES
# ============================================================================


def test_writes_domain():
    """Every FFBRegime is 0 or 1; snapshot 16 has an FFB row."""
    require_pair()
    require_mimic()
    with mimic_run(f"{MODULE}_domain", MINIMAL, parameters_for(MINIMAL)) as run:
        returncode, stdout, stderr, output_dir = run
        assert_runs(returncode, stdout, stderr)
        for snapshot in OUTPUT_FILES:
            halos = load_snapshot(output_dir, snapshot)
            outside = int((~np.isin(halos["FFBRegime"], (0, 1))).sum())
            assert outside == 0, f"snapshot {snapshot}: {outside} rows with FFBRegime not 0 or 1"
            ffb = int((halos["FFBRegime"] == 1).sum())
            print(f"  snapshot {snapshot}: {len(halos)} rows in domain, FFBRegime 1: {ffb}")
            if snapshot == FFB_SNAPSHOT:
                assert ffb > 0, f"witness: no FFBRegime 1 row at snapshot {FFB_SNAPSHOT}"


def main():
    return run_test_suite([test_writes_domain], f"{MODULE} Integration Tests")


if __name__ == "__main__":
    sys.exit(main())
