#!/usr/bin/env python3
"""
sage26rate_set_halo_concentration - Integration Test

Validates: SAGE26's halo-concentration assignment at progenitor joining through a real run of
mimic on the committed test trees: it writes only its domain.

Every configuration sets every key its modules read, explicitly. The keys come from each configured
module's module_info.yaml `parameters` list, which `make lint-parameters` holds to the code, with
the vertical run file's values (models/sage26rate/input/sage26rate_mini-millennium.yaml). The run uses
Mimic's fixed scheme at 10 substeps per interval, the value of SubSteps in the vertical run file,
whose dynamic scheme it does not use, and writes snapshots 63 and 16.

Minimal pipeline, in the run file's order:
  pre_timestep:  sage26rate_set_halo_concentration
  post_timestep: sage26rate_record_transition_state
  - sage26rate_set_halo_concentration: the module under test. Of its reads, Type and Vvir are core
    properties and Vmax is the simulation package's halo property.
  - sage26rate_record_transition_state: the module's guard requires it in
    post_timestep (check_recorder); it writes PreviousType, which tells which new centrals
    joining reaches (without it every galaxy holds -1 and no central is assigned).

The module writes its domain (the observable list):
  - Concentration: finite and either 0 or within the bisection's bracket [2.1626, 200] (the
    float of its lower bound) on every output row of both snapshots. Domain: the NFW
    concentration of SAGE26's Vmax/Vvir inversion on that bracket, 0 if (Vmax/Vvir)^2 < 1, with
    creation value 0, and every other row keeps its value (README.md, the assignment table).
  - Witness: at least one Type 0 row with Concentration > 0 at snapshot 63.
  - Exceptions: none. Concentration is the only property the module writes.

Run (from the repository root, after `make MODEL=sage26rate SIMULATION=mini-millennium`):
  MODEL=sage26rate SIMULATION=mini-millennium python3 models/sage26rate/modules/\\
sage26rate_set_halo_concentration/_tests/test_integration_sage26rate_set_halo_concentration.py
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

MODULE = "sage26rate_set_halo_concentration"
RECORDER = "sage26rate_record_transition_state"
FH = "process_full_halo"

# The substeps per interval of Mimic's fixed scheme (the value of SubSteps in the vertical run
# file, whose dynamic scheme these runs do not use) and the snapshots written, with their binary
# output files on mini-millennium's committed test trees (16 is the FFB snapshot, z = 7.272)
SUBSTEPS = 10
OUTPUT_FILES = {63: "model_z0.000_0", 16: "model_z7.272_0"}
# The lower bound of SAGE26's bisection bracket, NFW_C_MIN, where A c / mu(c) is smallest
CONCENTRATION_C_MIN = 2.1626

# The configured modules read no run-file parameter
PARAMETER_VALUES = {}

MINIMAL = {
    "pre_timestep": [(MODULE, FH)],
    "post_timestep": [(RECORDER, FH)],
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
    """Every Concentration is finite and 0 or in [2.1626, 200]; a Type 0
    row has one above 0."""
    require_pair()
    require_mimic()
    with mimic_run(f"{MODULE}_domain", MINIMAL, parameters_for(MINIMAL)) as run:
        returncode, stdout, stderr, output_dir = run
        assert_runs(returncode, stdout, stderr)
        for snapshot in OUTPUT_FILES:
            halos = load_snapshot(output_dir, snapshot)
            values = halos["Concentration"]
            in_bracket = (values >= np.float32(CONCENTRATION_C_MIN)) & (values <= 200.0)
            bad = int((~np.isfinite(values) | ~((values == 0) | in_bracket)).sum())
            assert bad == 0, (
                f"snapshot {snapshot}: {bad} rows with Concentration not finite, or neither 0 nor "
                f"in [{CONCENTRATION_C_MIN}, 200]"
            )
            centrals = halos["Type"] == 0
            positive = int((centrals & (values > 0)).sum())
            print(
                f"  snapshot {snapshot}: {len(halos)} rows in domain; Type 0 rows: "
                f"{int(centrals.sum())}, with Concentration > 0: {positive}"
            )
            if snapshot == 63:
                assert positive > 0, "witness: no Type 0 row with Concentration > 0 at 63"


def main():
    return run_test_suite([test_writes_domain], f"{MODULE} Integration Tests")


if __name__ == "__main__":
    sys.exit(main())
