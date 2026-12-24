#!/usr/bin/env python3
"""
Build identity query

Validates: ``./mimic --build-info`` prints one JSON object naming the model and simulation the
executable was built for, with the version, commit and build date Mimic records for output
provenance, and exits 0 without a run file. Tools use it instead of parsing the refusal
message a mismatched run file gets (src/util/version.c).
"""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

# Add framework to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from framework import (
    MIMIC_EXE,
    TestSkipped,
    compiled_model,
    compiled_simulation,
    run_test_suite,
)


def test_build_info_names_the_built_pair():
    """
    Test that --build-info reports the compiled model and simulation as structured output.

    Expected: exit 0, one JSON object on one line of stdout, no output on stderr, whose
    `model` and `simulation` are the selected pair and whose provenance fields are non-empty.
    Validates: print_build_info() (src/util/version.c) behind the --build-info option.
    """
    print("Testing --build-info...")

    # ===== SETUP =====
    if not MIMIC_EXE.exists():
        raise TestSkipped("Mimic not built")

    # ===== EXECUTE =====
    # From an empty directory with no run file: the query must need neither.
    with tempfile.TemporaryDirectory() as empty_dir:
        result = subprocess.run(
            [str(MIMIC_EXE), "--build-info"],
            cwd=empty_dir,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )

    # ===== VALIDATE =====
    assert result.returncode == 0, f"--build-info failed (rc={result.returncode}): {result.stderr}"
    assert result.stderr == "", f"--build-info should be silent on stderr: {result.stderr}"
    assert len(result.stdout.splitlines()) == 1, f"Expected one line:\n{result.stdout}"
    info = json.loads(result.stdout)
    assert info["model"] == compiled_model(), f"model {info['model']!r}"
    assert info["simulation"] == compiled_simulation(), f"simulation {info['simulation']!r}"
    for key in ("version", "git_commit", "build_date"):
        assert isinstance(info[key], str) and info[key], f"{key} should be a non-empty string"
    assert set(info) == {"model", "simulation", "version", "git_commit", "build_date"}

    print(f"  ✓ Reports {info['model']} on {info['simulation']} ({info['version']})")


def main():
    """Run this file's tests via the shared framework runner."""
    return run_test_suite(
        [test_build_info_names_the_built_pair],
        "Build Info (test_build_info.py)",
    )


if __name__ == "__main__":
    sys.exit(main())
