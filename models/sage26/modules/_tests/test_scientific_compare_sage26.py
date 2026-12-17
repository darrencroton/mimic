#!/usr/bin/env python3
"""
Self-test for the sage26 T1 parity comparator (models/sage26/tools/compare_sage26.py).

Validates: the T1 comparator meets every synthetic control's expectation (the instrument
           README's Controls table, S0-S19a): each control's verdict, exit status, printed
           verdict line, failed thresholds, per-snapshot counts and facts, as the control's own
           expect.json states them, checked by the instrument's own run_control.py
Tolerance: none; every expectation is exact (verdict, exit status, printed verdict line, failed
           thresholds, per-snapshot counts, facts)

A parity figure is only trustworthy if the comparator can report a difference, so this runs
the instrument's synthetic controls: inputs built from literal tables so that the comparator's
outcome is known in advance. It needs no SAGE26 or Mimic run and no T1 reference. Every
expectation comes from the controls' own expect.json; this test adds none of its own.

The 17 reference-derived controls (G1, G1s63, B1-B10c, G2) are not run here. They need the T1
reference, which lives outside the repository, so they stay with run_controls.sh, run by hand as
the instrument README says.

The instrument is protected: it is only run, never changed. This test writes nothing under it.
It sets sys.dont_write_bytecode and gives every child process PYTHONDONTWRITEBYTECODE=1, builds
the controls in a new temporary directory under $TMPDIR (removed when the suite ends), and its
last case checks that the tracked instrument's files are byte-identical to those listed at
import and that the suite added or changed no __pycache__ or *.pyc beside them (bytecode already
there at import, left by importing a script directly, is not the suite's and is ignored).

Instrument directory: the tracked models/sage26/tools/ unless SAGE26_INSTRUMENT_DIR names
another directory, which points the self-test at another copy of the instrument (one with a
deliberate fault, for example, to see the self-test fail on it); the test tier never sets it.
Every instrument script (make_fixture.py, alter_map.py, run_control.py, run_controls.sh,
compare_sage26.py) is taken from that directory, and the directory is printed as the first line.
The instrument-unchanged case always checks the tracked directory, whatever the variable names.
The mutation table is models/sage26/tools/controls/mutation_table.py, run by hand; it runs each
mutated copy's own scripts directly and does not use the variable.

Test cases:
  - test_control_set: make_fixture.py and alter_map.py each exit 0, and the control directories
    they build are exactly the 147 synthetic controls listed in SYNTHETIC_CONTROLS, which also
    equal the S-prefixed names of run_controls.sh's CONTROLS (so a synthetic control added to
    the instrument without this test fails here)
  - test_control_<name>, one per synthetic control (for example test_control_S3b):
    run_control.py on that control exits 0 and prints "result: MET"
  - test_instrument_unchanged: the SHA-256 of every file under the tracked instrument equals
    its value at import, and its bytecode (__pycache__ and *.pyc) is as it was at import

Run: python3 models/sage26/modules/_tests/test_scientific_compare_sage26.py
     (or make MODEL=sage26 SIMULATION=mini-millennium tests-scientific)
"""

import sys

# The instrument's scripts must leave no bytecode beside their sources; children get the
# matching environment variable in CHILD_ENV.
sys.dont_write_bytecode = True

import hashlib  # noqa: E402  (bytecode writing disabled above)
import os  # noqa: E402
import re  # noqa: E402
import subprocess  # noqa: E402
import tempfile  # noqa: E402
import time  # noqa: E402
from pathlib import Path  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "tests"))

from framework import run_test_suite  # noqa: E402  (path set up above)

#: The tracked instrument, checked by test_instrument_unchanged whatever the variable says.
TRACKED_INSTRUMENT = REPO_ROOT / "models" / "sage26" / "tools"

#: The environment variable naming another copy of the instrument to run instead of the tracked
#: one (controls/mutation_table.py does not use it).
INSTRUMENT_ENV = "SAGE26_INSTRUMENT_DIR"

#: The 147 synthetic controls: make_fixture.py builds S0-S6, S0e, S8a-S8e, S10a-S10g
#: (with S10c2), S12a-S12i, S12l, S13a-S13e, S14a-S14f, S15a-S15j, S17a-S17g and S18a-S18j,
#: alter_map.py S7a-S7c, S9a-S9g, S11a, S11b, S12j, S12k, S16a-S16zy and S19a (alter_map.py
#: needs S0, S8a and S15i).
SYNTHETIC_CONTROLS = (
    "S0 S0e S1a S1b S1c S1d S1e S1f S1g S2a S2b S3a S3b S3c S4a S4b S5a S5b S5c S6 S7a S7b S7c "
    "S8a S8b S8c S8d S8e S9a S9b S9c S9d S9e S9f S9g "
    "S10a S10b S10c S10c2 S10d S10e S10f S10g S11a S11b "
    "S12a S12b S12c S12d S12e S12f S12g S12h S12i S12j S12k S12l "
    "S13a S13b S13c S13d S13e "
    "S14a S14b S14c S14d S14e S14f "
    "S15a S15b S15c S15d S15e S15f S15g S15h S15i S15j "
    "S16a S16b S16c S16d S16e S16f S16g S16h S16i S16j S16k S16l "
    "S16m S16n S16o S16p S16q S16r S16s S16t S16u S16v S16w "
    "S16x S16y S16z S16za S16zb S16zc S16zd S16ze S16zf S16zg S16zh S16zi "
    "S16zj S16zk S16zl S16zm S16zn S16zo S16zp S16zq "
    "S16zr S16zs S16zt S16zu S16zv S16zw S16zx S16zy "
    "S17a S17b S17c S17d S17e S17f S17g "
    "S18a S18b S18c S18d S18e S18f S18g S18h S18i S18j "
    "S19a"
).split()

#: Environment of every child process: no bytecode caches beside the instrument's sources.
CHILD_ENV = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")


def instrument_dir():
    """The instrument directory to run: SAGE26_INSTRUMENT_DIR if set, else the tracked one."""
    named = os.environ.get(INSTRUMENT_ENV, "")
    if named:
        return Path(named).resolve(), f"from {INSTRUMENT_ENV}"
    return TRACKED_INSTRUMENT.resolve(), "tracked"


INSTRUMENT, INSTRUMENT_SOURCE = instrument_dir()
CONTROLS_DIR = INSTRUMENT / "controls"
COMPARATOR = INSTRUMENT / "compare_sage26.py"
MAKE_FIXTURE = CONTROLS_DIR / "make_fixture.py"
ALTER_MAP = CONTROLS_DIR / "alter_map.py"
RUN_CONTROL = CONTROLS_DIR / "run_control.py"
RUN_CONTROLS_SH = CONTROLS_DIR / "run_controls.sh"


def instrument_listing(root):
    """``{relative path: SHA-256}`` for every file under ``root``, split by kind.

    Returns ``(digests, bytecode)``: ``bytecode`` holds every ``*.pyc`` file (inside a
    ``__pycache__`` directory or not), ``digests`` every other file, both keyed by the path
    relative to ``root``.
    """
    digests, bytecode = {}, {}
    for directory, subdirs, files in os.walk(root):
        subdirs.sort()
        in_cache = os.path.basename(directory) == "__pycache__"
        for name in sorted(files):
            path = os.path.join(directory, name)
            rel = os.path.relpath(path, root)
            with open(path, "rb") as handle:
                digest = hashlib.sha256(handle.read()).hexdigest()
            if in_cache or name.endswith(".pyc"):
                bytecode[rel] = digest
            else:
                digests[rel] = digest
    return digests, bytecode


#: The tracked instrument as listed at import, before any instrument script runs.
LISTING_AT_IMPORT = instrument_listing(TRACKED_INSTRUMENT)


def run_child(argv, cwd):
    """Run ``argv`` with CHILD_ENV in ``cwd``; return ``(exit status, combined output)``."""
    proc = subprocess.run(
        argv,
        cwd=cwd,
        env=CHILD_ENV,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        universal_newlines=True,
    )
    return proc.returncode, proc.stdout


class Fixture:
    """The controls built once, in a temporary directory, for every case of the suite."""

    def __init__(self):
        self.out = None  # the temporary directory holding the control directories
        self.steps = None  # [(script name, exit status, output)] once built

    def built(self):
        """Build the controls on first use; return the list of build steps run."""
        if self.steps is None:
            self.steps = []
            for script in (MAKE_FIXTURE, ALTER_MAP):
                argv = [sys.executable, str(script), "--out", self.out]
                status, output = run_child(argv + ["--comparator", str(COMPARATOR)], self.out)
                self.steps.append((script.name, status, output))
                if status != 0:
                    # alter_map.py needs S0, S8a and S15i, which a failed make_fixture.py may lack.
                    break
        return self.steps

    def build_failure(self):
        """A message naming the first build step that did not exit 0, or None."""
        steps = self.built()
        for name, status, output in steps:
            if status != 0:
                return f"{name} exited {status}:\n{output}"
        if len(steps) != 2:
            return "the controls were not fully built"
        return None


FIXTURE = Fixture()


def run_controls_synthetic_names():
    """The S-prefixed names of the CONTROLS assignment in run_controls.sh, in order."""
    text = RUN_CONTROLS_SH.read_text(encoding="utf-8")
    assignments = re.findall(r'^CONTROLS="([^"]*)"', text, flags=re.MULTILINE)
    assert (
        len(assignments) == 1
    ), f"{RUN_CONTROLS_SH} holds {len(assignments)} CONTROLS assignments, expected 1"
    return [name for name in assignments[0].split() if name.startswith("S")]


def test_control_set():
    failure = FIXTURE.build_failure()
    if failure:
        print(failure)
        raise AssertionError(failure)
    for name, _, output in FIXTURE.built():
        print(f"{name}: exit 0, {len(output.splitlines())} lines printed")
    built = sorted(p.name for p in Path(FIXTURE.out).iterdir() if p.is_dir())
    assert set(built) == set(SYNTHETIC_CONTROLS), (
        f"control directories built differ from SYNTHETIC_CONTROLS: "
        f"only built {sorted(set(built) - set(SYNTHETIC_CONTROLS))}, "
        f"never built {sorted(set(SYNTHETIC_CONTROLS) - set(built))}"
    )
    listed = run_controls_synthetic_names()
    assert listed == SYNTHETIC_CONTROLS, (
        f"run_controls.sh's synthetic controls {listed} differ from SYNTHETIC_CONTROLS "
        f"{SYNTHETIC_CONTROLS}"
    )
    print(f"{len(built)} control directories built, equal to run_controls.sh's S controls")


def make_control_case(control):
    """A case running run_control.py on ``control``, named ``test_control_<control>``."""

    def case():
        failure = FIXTURE.build_failure()
        assert failure is None, f"{control}: controls not built ({failure.splitlines()[0]})"
        control_dir = os.path.join(FIXTURE.out, control)
        assert os.path.isfile(
            os.path.join(control_dir, "expect.json")
        ), f"{control}: not built (no {control}/expect.json)"
        status, output = run_child([sys.executable, str(RUN_CONTROL), control_dir], FIXTURE.out)
        lines = output.splitlines()
        results = [line.strip() for line in lines if line.strip().startswith("result:")]
        if status != 0 or results != ["result: MET"]:
            print("\n".join(lines))
            raise AssertionError(
                f"{control}: run_control.py exited {status}, printed {results or 'no result line'}"
            )
        print(lines[0] if lines else f"{control}: no output")

    case.__name__ = f"test_control_{control}"
    case.__doc__ = f"run_control.py on {control} exits 0 and prints 'result: MET'."
    return case


def test_instrument_unchanged():
    digests_before, bytecode_before = LISTING_AT_IMPORT
    digests_after, bytecode_after = instrument_listing(TRACKED_INSTRUMENT)
    assert bytecode_after == bytecode_before, (
        f"the suite wrote bytecode under the instrument: before {sorted(bytecode_before)}, "
        f"after {sorted(bytecode_after)}"
    )
    added = sorted(set(digests_after) - set(digests_before))
    removed = sorted(set(digests_before) - set(digests_after))
    changed = sorted(
        rel
        for rel in set(digests_before) & set(digests_after)
        if digests_before[rel] != digests_after[rel]
    )
    assert not (added or removed or changed), (
        f"the tracked instrument changed during the suite: added {added}, removed {removed}, "
        f"changed {changed}"
    )
    print(f"{len(digests_after)} files under {TRACKED_INSTRUMENT}, every SHA-256 unchanged")


def main():
    print(f"instrument directory: {INSTRUMENT} ({INSTRUMENT_SOURCE})")
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="sage26-compare-selftest-") as out:
        FIXTURE.out = out
        status = run_test_suite(
            [test_control_set]
            + [make_control_case(control) for control in SYNTHETIC_CONTROLS]
            + [test_instrument_unchanged],
            "sage26 T1 comparator controls (test_scientific_compare_sage26.py)",
        )
    print(f"suite wall time: {time.monotonic() - started:.1f} s")
    return status


if __name__ == "__main__":
    sys.exit(main())
