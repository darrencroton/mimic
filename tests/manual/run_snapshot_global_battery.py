#!/usr/bin/env python3
"""
Run the snapshot-global fixture battery and gate every step on its declared case count.

Usage::

    MODEL=<caller model> SIMULATION=<caller simulation> \\
        python tests/manual/run_snapshot_global_battery.py \\
        [--only halos-only|halos-only-v3|sham|hod]

``make tests-snapshot-global`` runs every group; ``make tests-snapshot-global-sham`` and
``make tests-snapshot-global-hod`` run only the ``sham`` and ``hod`` groups. ``--only`` accepts
``halos-only``, ``halos-only-v3``, ``sham`` and ``hod`` and may be repeated. Each group builds
its model/simulation pair as a test build, then runs its declared tests by path (``sham`` names two
groups, one per pair):

  halos-only     halos-only x micro-uchuu-ascii-horizontal (its version 3 worked_ascii fixture):
                 tests/integration/test_snapshot_phase.py, the C unit test
                 test_snapshot_module_contract and tests/integration/test_snapshot_module_schema.py
  halos-only-v3  halos-only x mini-millennium-horizontal:
                 tests/integration/test_snapshot_phase.py
  sham           sham x micro-uchuu-ascii-horizontal: the package's C unit tests and the cases of
                 the sham_match_stellar_mass and sham_match_black_hole_mass Python integration
                 tests; then sham x mini-millennium-horizontal and sham x mini-millennium (the
                 horizontal and vertical drivers on the same committed trees): the integration
                 test of the halo-history pipeline
  hod            hod x micro-uchuu-ascii-horizontal: the hod_populate C unit test and the fixture
                 cases of its Python integration test (the vertical mini-Millennium cases run in
                 the integration tier of a hod x mini-millennium build)

Model tests are not registered for horizontal packages, which is why the tests are invoked by
path. Marker policy, per step: a non-zero exit, any ``MIMIC_RESULT: FAIL``, ``ERROR``, ``SKIP``
or ``NA`` (these batteries have no legitimate skip and every declared case applies), or a
PASS-plus-WARN count different from the cases the test file declares (``def test_`` or
``TEST_RUN(``) fails the step; a ``WARN`` is surfaced but not fatal, as in ``make tests``. The whole
output goes to one log under build/.

The caller's generated code (``MODEL``/``SIMULATION`` from the environment, else the Makefile
defaults) is regenerated in a ``finally`` block, and SIGHUP/SIGINT/SIGQUIT/SIGTERM are converted
to SystemExit so that block runs on an interrupt too; only SIGKILL can leave the test-build
selectors in place (``make generate`` with your selectors restores them). A failed restore fails
the run. The executable is left a TEST_BUILD binary: rebuild it with ``make``.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "tests"))

from framework.battery import Battery as BaseBattery  # noqa: E402

UNIT_DIR = REPO_ROOT / "tests" / "unit"
SHAM_MODULES = Path("models/sham/modules")
STELLAR_MASS_TESTS = SHAM_MODULES / "sham_match_stellar_mass" / "_tests"
BLACK_HOLE_MASS_TESTS = SHAM_MODULES / "sham_match_black_hole_mass" / "_tests"
HOD_TESTS = Path("models/hod/modules/hod_populate/_tests")
HISTORY_PIPELINE_TEST = SHAM_MODULES / "_tests/test_integration_sham_history_pipeline.py"
MARKER_RE = re.compile(r"^MIMIC_RESULT: (PASS|WARN|FAIL|ERROR|SKIP|NA)\b.*$", re.MULTILINE)
MAKE_STATE = ("MAKEFLAGS", "MFLAGS", "MAKELEVEL")  # what a group's builds must not inherit


@dataclass(frozen=True)
class Test:
    """One declared test file: a C unit test (run through run_tests.sh) or a Python test."""

    label: str
    source: Path
    unit_name: str | None = None
    #: A Python test file shared between packages names its cases ``test_<cases>_*`` and takes
    #: ``--cases <cases>``; only that subset is run and counted, so the cases written for another
    #: package (which would report NA here) stay out of this group.
    cases: str | None = None

    def declared(self) -> int:
        text = (REPO_ROOT / self.source).read_text()
        if self.source.suffix == ".c":
            return text.count("TEST_RUN(")
        prefix = f"test_{self.cases}_" if self.cases else "test_"
        return len(re.findall(rf"^def {prefix}", text, flags=re.MULTILINE))

    def command(self) -> tuple[list[str], Path]:
        if self.source.suffix == ".c":
            return ["./run_tests.sh", self.unit_name or str(self.source)], UNIT_DIR
        extra = ["--cases", self.cases] if self.cases else []
        return [sys.executable, str(self.source), *extra], REPO_ROOT


@dataclass(frozen=True)
class Group:
    name: str
    model: str
    simulation: str
    tests: tuple[Test, ...]


PHASE_TEST = Path("tests/integration/test_snapshot_phase.py")
GROUPS = (
    Group(
        "halos-only",
        "halos-only",
        "micro-uchuu-ascii-horizontal",
        (
            Test("post_snapshot phase tests on micro-uchuu-ascii-horizontal", PHASE_TEST),
            Test(
                "typed callback unit tests",
                Path("tests/unit/test_snapshot_module_contract.c"),
                "test_snapshot_module_contract",
            ),
            Test(
                "typed callback schema tests",
                Path("tests/integration/test_snapshot_module_schema.py"),
            ),
        ),
    ),
    Group(
        "halos-only-v3",
        "halos-only",
        "mini-millennium-horizontal",
        (Test("post_snapshot phase tests on mini-millennium-horizontal", PHASE_TEST),),
    ),
    Group(
        "sham",
        "sham",
        "micro-uchuu-ascii-horizontal",
        (
            Test(
                "sham_match_stellar_mass unit tests",
                STELLAR_MASS_TESTS / "test_unit_sham_match_stellar_mass.c",
            ),
            Test(
                "sham_match_stellar_mass integration tests",
                STELLAR_MASS_TESTS / "test_integration_sham_match_stellar_mass.py",
            ),
            Test(
                "sham_match_black_hole_mass unit tests",
                BLACK_HOLE_MASS_TESTS / "test_unit_sham_match_black_hole_mass.c",
            ),
            Test(
                "sham_match_black_hole_mass integration tests",
                BLACK_HOLE_MASS_TESTS / "test_integration_sham_match_black_hole_mass.py",
            ),
            Test(
                "sham_halo_history unit tests",
                SHAM_MODULES / "sham_halo_history/_tests/test_unit_sham_halo_history.c",
            ),
            Test(
                "sham history function unit tests",
                SHAM_MODULES / "sham_halo_history/_tests/test_unit_sham_history.c",
            ),
            Test(
                "sham_retire_orphans unit tests",
                SHAM_MODULES / "sham_retire_orphans/_tests/test_unit_sham_retire_orphans.c",
            ),
            Test(
                "sham pipeline order unit tests",
                SHAM_MODULES / "_tests/test_unit_sham_pipeline_order.c",
            ),
            Test(
                "sham random number unit tests",
                SHAM_MODULES / "_tests/test_unit_sham_random.c",
            ),
            Test(
                "sham mass function unit tests",
                SHAM_MODULES / "_tests/test_unit_sham_mass_function.c",
            ),
            Test(
                "sham target table unit tests",
                SHAM_MODULES / "_tests/test_unit_sham_target_table.c",
            ),
            Test(
                "sham scatter unit tests",
                SHAM_MODULES / "_tests/test_unit_sham_scatter.c",
            ),
            Test(
                "sham population unit tests",
                SHAM_MODULES / "_tests/test_unit_sham_population.c",
            ),
            Test(
                "sham ranking unit tests",
                SHAM_MODULES / "_tests/test_unit_sham_ranking.c",
            ),
            Test(
                "sham assignment unit tests",
                SHAM_MODULES / "_tests/test_unit_sham_assignment.c",
            ),
        ),
    ),
    Group(
        "sham",
        "sham",
        "mini-millennium-horizontal",
        (Test("sham history pipeline integration tests", HISTORY_PIPELINE_TEST),),
    ),
    Group(
        "sham",
        "sham",
        "mini-millennium",
        (Test("sham history pipeline integration tests, vertical", HISTORY_PIPELINE_TEST),),
    ),
    Group(
        "hod",
        "hod",
        "micro-uchuu-ascii-horizontal",
        (
            Test("hod_populate unit tests", HOD_TESTS / "test_unit_hod_populate.c"),
            Test(
                "hod_populate integration tests",
                HOD_TESTS / "test_integration_hod_populate.py",
                cases="fixture",
            ),
        ),
    ),
)


class Battery(BaseBattery):
    """Runs groups in sequence, appending every command's output to one log."""

    def __init__(self, log_path: Path):
        super().__init__(log_path)
        self.warnings: list[str] = []
        self.cases = 0

    def check(self, label: str, status: int, output: str, declared: int) -> None:
        """Apply the marker policy to one step's output."""
        markers = [(m.group(1), m.group(0)) for m in MARKER_RE.finditer(output)]
        passed = sum(1 for kind, _ in markers if kind in ("PASS", "WARN"))
        bad = [line for kind, line in markers if kind in ("FAIL", "ERROR", "SKIP", "NA")]
        warned = [line for kind, line in markers if kind == "WARN"]
        if status != 0:
            self.fail(f"{label} exited {status}")
        if bad:
            self.fail(f"{label} reported FAIL, ERROR, SKIP or NA cases:\n  " + "\n  ".join(bad))
        if passed != declared:
            self.fail(f"{label} ran {passed} passing cases, expected {declared}")
        for line in warned:
            self.say(f"WARN: {label}: {line}")
        self.warnings += warned
        self.cases += passed
        self.say(f"  {label}: {passed}/{declared} cases")

    def group(self, group: Group) -> None:
        self.say(f"--- {group.model} x {group.simulation}")
        env = {key: value for key, value in os.environ.items() if key not in MAKE_STATE}
        env.update(MODEL=group.model, SIMULATION=group.simulation)
        env["PATH"] = f"{Path(sys.executable).parent}{os.pathsep}{env.get('PATH', '')}"
        selectors = [f"MODEL={group.model}", f"SIMULATION={group.simulation}", "TEST_BUILD=yes"]
        make = ["make", "--no-print-directory", *selectors]
        status, _ = self.run([*make, "generate", "validate-build"], "generate", env=env)
        if status == 0:
            jobs = f"-j{os.cpu_count() or 4}"
            status, _ = self.run([*make, jobs, "mimic"], "build", env=env)
        if status != 0:
            self.fail(f"build {group.model} x {group.simulation} exited {status}; tests not run")
            return
        for test in group.tests:
            cmd, cwd = test.command()
            status, output = self.run(cmd, test.label, cwd=cwd, env=env)
            self.check(test.label, status, output, test.declared())


def main(argv=None, groups=GROUPS) -> int:
    parser = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    names = list(dict.fromkeys(group.name for group in groups))  # a name may cover several groups
    parser.add_argument("--only", choices=names, action="append")
    args = parser.parse_args(argv)
    selected = [group for group in groups if not args.only or group.name in args.only]
    # A partial selection is named for its groups, so it never reads as the full battery.
    chosen = list(dict.fromkeys(group.name for group in selected))
    target = "tests-snapshot-global" + ("" if chosen == names else f"-{'-'.join(chosen)}")
    log_path = REPO_ROOT / "build" / f"{target.replace('tests-', '').replace('-', '_')}_tests.log"
    battery = Battery(log_path)

    def steps():
        for group in selected:
            battery.group(group)

    battery.execute(steps)
    if battery.failed(target):
        return 1
    note = f", {len(battery.warnings)} warning(s) surfaced" if battery.warnings else ""
    battery.say(
        f"PASS: {target} ({battery.cases} cases, every step gated on its declared count, "
        f"no skips{note}; log: {log_path})"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
