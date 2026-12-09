#!/usr/bin/env python3
"""
Gate the distributed horizontal driver on per-UniqueGalaxyID identity with the serial run.

Usage::

    MODEL=<caller model> SIMULATION=<caller simulation> [MPIRUN="mpirun --oversubscribe"] \\
        python tests/manual/test_distributed_identity.py \\
        [--only halos-only|sage16|sage26|sham|hod|array-fixture]

``make tests-distributed`` runs it. ``--only`` (repeatable) is a development aid: a filtered run
is not the gate, so it ends with a ``PARTIAL:`` summary and exit status 3 even when every check
it ran passed. ``MPIRUN`` is the launcher command (default ``mpirun``;
CI uses ``mpirun --oversubscribe``), split with shell quoting rules and given ``-np <N>``.
Needs Open MPI (or another MPI whose ``mpicc``/``mpirun`` are on PATH), HDF5 and libyaml; needs
no real dataset.

Steps, each reported as ``MIMIC_RESULT:`` markers and gated:

1. The MPI control test ``tests/mpi/test_snapshot_collectives_mpi.c``: compiled with
   ``mpicc -DMPI -O2`` and the house warning set against ``src/core/snapshot_collectives.c`` and
   the util sources only (none includes ``yaml.h``, so no libyaml flags), after refreshing
   ``build/generated/git_version.h`` (the test file stubs the running-callback accessor as NONE;
   ``module_registry.c`` is not linked), and run at ``-np 3`` under a timeout; all
   ``CONTROL_CASES`` cases must pass, so a case removed from the test fails the gate.
2. For each of ``halos-only``, ``sage16``, ``sage26``, ``sham`` and ``hod`` on
   ``mini-millennium-horizontal`` (the committed ``forest_blocks`` fixture, six forests over seven
   gapped snapshots, through
   ``simulations/mini-millennium-horizontal/_tests/input/forest_blocks_<model>.yaml``):
   build the non-MPI binary and run the fixture serially (for ``sham`` the serial ``SHAM audit``
   lines must each show ``assigned >= 1`` and ``masked >= 1``); build with ``USE-MPI=yes`` and run
   under ``$MPIRUN -np N`` for N in 1, 2, 3, 4, 8. At ``-np 1`` the output must use today's
   unsuffixed partition names (``<base>_<snap>.hdf5``, master groups ``File<snap>``) and the log
   must hold no partition line. At every other count the master must hold, for every requested
   snapshot, exactly ``File<snap>_task<t>`` for t in [0, N) whose ``TotHalosPerSnap`` sum to the
   serial master's, every expected partition file ``<base>_<snap>_task<t>.hdf5`` must exist and
   every master ``Galaxies`` external link must resolve, and the log must hold task 0's
   ``Distributed horizontal partition`` line naming N tasks. Every leg is checked for vacuity: the
   serial master must hold halos, and every count's comparison must report ``PASSED: N galaxies``
   with N > 0. Every count's output must pass
   ``scripts/compare_cross_format_identity.py --compare-created`` against the serial output, and
   for ``hod`` the comparator must report created rows (``UniqueGalaxyID < 0``) on both sides, so
   the created-record path is never compared vacuously. Both binaries of a model leg are
   production builds (``TEST_BUILD=no``; the array-fixture leg of step 4 alone is a test build);
   the non-MPI one is built with ``USE-MPI=`` given explicitly and any ``USE-MPI`` in the
   environment removed, so the serial reference is non-MPI whatever the caller exported (the
   Makefile enables MPI for any non-empty value).
3. Chunked legs (``input.forest_chunks``, set by editing the parsed run file) for ``halos-only``,
   ``sage16``, ``sage26`` and ``hod``: with the non-MPI binary, serial runs at ``forest_chunks`` 2,
   3 and 8 (run directories ``chunks<G>``), and with the MPI binary, ``-np 2`` at
   ``forest_chunks: 2`` and ``-np 3`` at ``forest_chunks: 3`` (``np2_chunks2``, ``np3_chunks3``).
   Each is compared with the serial ``forest_chunks: 1`` run through the comparator with the same
   identity, ``galaxies_compared_`` and (for ``hod``) ``created_rows_compared_`` markers as the rank counts;
   every chunked run must also hold, for every snapshot, the reference's ``UniqueGalaxyID`` column
   in the same file order (``row_order_``; an MPI run's task partitions are concatenated in task
   order, since tasks own ascending forest ranges); each MPI chunked run also gets the task-layout
   checks above. Every chunked run's task 0 partition headline must name its task and chunk counts
   (``Chunked horizontal partition: ... over 1 task in G chunks each`` serially, ``Distributed
   horizontal partition: ... over N tasks in G chunks each`` with more than one rank;
   ``chunk_log_``), so a run that swept unchunked fails. The shipped ``hod`` fixture run file
   configures the snapshot audit, which chunking refuses, so ``hod``'s chunked legs run
   ``forest_blocks_hod_chunked.yaml`` (the same run without ``modules.post_snapshot``, so the
   full-halo creation path is gated with created rows on both sides) against a serial reference of
   that variant (``chunked_reference``, itself checked for halos). For ``sham`` and the shipped
   ``hod`` run file, one serial launch at ``forest_chunks: 2`` must fail at configuration with the
   snapshot-scope refusal (``never holds a whole snapshot`` and ``needs forest_chunks: 1``) and
   never log ``Opened horizontal run`` (``chunked_refused_``).
4. The ``array-fixture`` leg, after the model legs: ``halos-only`` built as a test build
   (``TEST_BUILD=yes``, both binaries, labelled ``array-fixture_<simulation>``), running
   ``simulations/mini-millennium-horizontal/_tests/input/forest_blocks_array_fixture.yaml``, in
   which the framework fixture ``test_fixture`` (``process_full_halo`` in ``pre_timestep``) writes
   the per-snapshot array ``TestFixtureHistory`` and creates one record per Type 0 row at every
   snapshot. It runs every step of step 2 and the chunked legs of step 3 (no refusal), with the
   leg name ``array-fixture`` where a model leg's markers carry the model and run directories under
   ``array-fixture/``, and the comparator must report created rows on both sides at every
   comparison, so the array is compared byte for byte on tree and created rows across every task
   and chunk count. Its serial reference is also checked by ``check_array_history`` at the
   compiled width (``scripts/snapshot_arrays.py`` on the simulation package's snapshot list, 64
   here; the run file's own list holds 7): at every output snapshot s a created row
   (``UniqueGalaxyID < 0``) holds exactly one non-zero element, ``-(c + 1)`` at c <= s, and a tree
   row's non-zero elements are ``k + 1`` at k <= s (``array_fixture_rows``, naming any offending
   snapshot, row and element); and four totals over the output snapshots must each be above zero,
   created rows with c = s, tree rows holding s + 1 at s, tree rows holding an element written
   before s, and created rows with c < s (``array_fixture_counts``).

Every build and launch runs in its own session (process group) under a timeout (``RUN_TIMEOUT``
for a run, short because the fixture runs take seconds; ``BUILD_TIMEOUT`` for a build). The first
launch or comparison of a leg that times out is recorded as that leg's failure and ends the leg
(no further build or launch for that model, chunked legs included), so a collective deadlock costs
one timeout per model rather than one per rank count or chunk count; a build that times out is
recorded and ends the whole gate, since the same build would hang again for every later model and
the job's budget must leave room for the log step. On a timeout or an
interrupt the whole group (``mpirun`` and its ranks, or ``make`` and its compilers) gets SIGTERM
and, after a short grace, SIGKILL whether or not its leader has exited, and is reaped before the
gate continues or restores the generated code, so a hang fails the gate instead of stalling it or
leaving ranks behind. Any FAIL, ERROR, SKIP or NA marker fails the run; the gate has no
legitimate skip (a missing ``mpicc`` or ``mpirun`` is a failure). The whole output goes to
``build/distributed_tests.log``; run outputs go to ``output/distributed-identity/gate/`` (replaced
on each run).

The caller's generated code (``MODEL``/``SIMULATION`` from the environment, else the Makefile
defaults) is regenerated in a ``finally`` block, and SIGHUP/SIGINT/SIGQUIT/SIGTERM are converted
to SystemExit so that block runs on an interrupt too. A failed restore fails the run. The
executable is left the last leg's MPI build (after a full run, the array-fixture leg's MPI test
build): rebuild it with ``make``.
"""

from __future__ import annotations

import argparse
import os
import re
import shlex
import sys
from pathlib import Path
from typing import NamedTuple

import h5py

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "tests"))

from framework.battery import (  # noqa: E402
    BUILD_TIMEOUT,
    CHUNK_COUNTS,
    CHUNKED_PARTITION_LINE,
    NP_CHUNK_PAIRS,
    NP_COUNTS,
    PARTITION_LINE,
    SIMULATION,
    TIMEOUT_STATUS,
    Battery,
    BatteryStopped,
    LegStopped,
    chunk_log_phrase,
    expected_layout,
    load_run_file,
    partition_files,
    read_master,
    with_forest_chunks,
    write_run_file,
)
from framework.fs import remove_tree  # noqa: E402

MODELS = ("halos-only", "sage16", "sage26", "sham", "hod")
# Models with chunked legs; models whose fixture run file is refused under chunking (it configures
# modules.post_snapshot); and the variant run file whose chunked legs stand in for a refused one
# (hod without its audit, so its full-halo creation path is gated). sham has no chunkable form.
CHUNKED_MODELS = ("halos-only", "sage16", "sage26", "hod")
CHUNK_REFUSED_MODELS = ("sham", "hod")
CHUNKED_RUN_FILE = {"hod": "forest_blocks_hod_chunked.yaml"}
# The array-fixture leg, after the model legs: halos-only as a test build, whose framework fixture
# writes the per-snapshot array ARRAY_FIELD and creates records. Its name keys its markers, run
# directories and build label; its model is the build's MODEL. It is not a model, so it is in none
# of the model lists above: it has chunked legs and needs created rows in every comparison.
ARRAY_LEG = "array-fixture"
ARRAY_LEG_MODEL = "halos-only"
ARRAY_LEG_RUN_FILE = "forest_blocks_array_fixture.yaml"
ARRAY_FIELD = "TestFixtureHistory"
LEGS = (*MODELS, ARRAY_LEG)
# How many of the array-fixture reference's rule violations a failing marker quotes.
VIOLATIONS_SHOWN = 10
WORK_ROOT = REPO_ROOT / "output" / "distributed-identity" / "gate"
LOG_PATH = REPO_ROOT / "build" / "distributed_tests.log"

CONTROL_SOURCE = Path("tests") / "mpi" / "test_snapshot_collectives_mpi.c"
CONTROL_BINARY = REPO_ROOT / "build" / "test_snapshot_collectives_mpi"
CONTROL_TASKS = 3
# The TEST_RUN cases of tests/mpi/test_snapshot_collectives_mpi.c. A constant rather than a count
# of the source's TEST_RUN( substrings (which also matches comments) or of the summary line (which
# reports whatever ran): a case dropped from the test then fails the gate instead of passing it.
CONTROL_CASES = 9
GIT_VERSION_H = REPO_ROOT / "build" / "generated" / "git_version.h"
# The house warning set (AGENTS.md: compile clean under these on Clang and GCC).
HOUSE_WARNINGS = ["-Wall", "-Wextra", "-Wshadow", "-Wformat-security", "-Wundef"]
CONTROL_SOURCES = [REPO_ROOT / "src" / "core" / "snapshot_collectives.c"] + sorted(
    (REPO_ROOT / "src" / "util").glob("*.c"), key=str
)
CONTROL_INCLUDES = [
    "src",
    "src/include",
    "src/include/generated",
    "src/util",
    "src/core",
    "src/io",
    "src/module_system",
    "tests",
    "build/generated",
]

CHUNK_REFUSAL_MESSAGES = ("never holds a whole snapshot", "needs forest_chunks: 1")
OPENED_LINE = "Opened horizontal run"
SHAM_AUDIT_RE = re.compile(r"SHAM audit z=\S+ candidates=(\d+) assigned=(\d+) masked=(\d+)")
MARKER_RE = re.compile(r"^MIMIC_RESULT: (PASS|WARN|FAIL|ERROR|SKIP|NA)\b.*$", re.MULTILINE)
RUN_TIMEOUT = 60  # fixture runs take seconds; a hang must cost little of the CI job's budget


class LegSpec(NamedTuple):
    """What one leg runs, keyed by its name (a model leg's name is its model's)."""

    name: str  # the leg's name: its markers, run directories and build label carry it
    model: str  # the build's MODEL
    run_file: str  # the fixture run file under the battery's RUN_FILE_DIR
    test_build: bool  # TEST_BUILD=yes for both binaries
    chunked: bool  # the chunked serial and MPI legs run
    chunk_refused: bool  # the run file at forest_chunks: 2 must be refused
    need_created: bool  # every comparison must report created rows on both sides


def leg_spec(name: str) -> LegSpec:
    """The spec of one of LEGS: a model leg as the model lists set it, or the array-fixture leg."""
    if name == ARRAY_LEG:
        return LegSpec(ARRAY_LEG, ARRAY_LEG_MODEL, ARRAY_LEG_RUN_FILE, True, True, False, True)
    return LegSpec(
        name,
        name,
        f"forest_blocks_{name}.yaml",
        False,
        name in CHUNKED_MODELS,
        name in CHUNK_REFUSED_MODELS,
        name == "hod",
    )


def compiled_array_width() -> int:
    """The compiled length of SIMULATION's per-snapshot properties, as the generator resolves it
    from the package's snapshot list (scripts/snapshot_arrays.py), not from a run file's list."""
    scripts_dir = str(REPO_ROOT / "scripts")
    if scripts_dir not in sys.path:
        sys.path.append(scripts_dir)
    import snapshot_arrays

    return snapshot_arrays.resolve_snapshot_array_length(
        REPO_ROOT / "simulations" / SIMULATION
    ).length


class ArrayHistoryReport(NamedTuple):
    """What check_array_history found in one run's ARRAY_FIELD."""

    rows_checked: dict[int, int]  # output snapshot -> rows read
    counts: dict[str, dict[int, int]]  # count name -> output snapshot -> rows counted
    violations: list[str]  # each names the snapshot, the row and the element (or the width)


# The four counts check_array_history keeps, each of which must total above zero over the output
# snapshots: a record created at s, a tree row written at s, a tree row holding an element written
# at an earlier snapshot (inheritance), and a record created at an earlier snapshot (inherited).
ARRAY_COUNTS = ("created_at_s", "tree_at_s", "tree_inherited", "created_inherited")


def check_array_history(master: Path, snapshots, width: int) -> ArrayHistoryReport:
    """Check ARRAY_FIELD at every output snapshot of one run against the fixture's rules.

    ``master`` is the run's master file (``<run dir>/<base>.hdf5``, the form ``read_master`` is
    given); every ``Snap<NNN>/File*/Galaxies`` table it links is read, in group order. At output
    snapshot s the field's width (the second dimension of its ``Galaxies`` column) must be
    ``width``; a created row (``UniqueGalaxyID < 0``) must hold exactly one non-zero element, at an
    index c <= s, equal to -(c + 1); and a tree row's non-zero elements must be k + 1 at indices
    k <= s. Every departure is a violation naming the snapshot, the row (its index in the
    snapshot's concatenated tables and its UniqueGalaxyID) and the element. Returns the rows read,
    the ARRAY_COUNTS per snapshot and the violations, and emits nothing, so it can be called on
    its own.
    """
    rows_checked: dict[int, int] = {}
    counts: dict[str, dict[int, int]] = {key: {} for key in ARRAY_COUNTS}
    violations: list[str] = []
    if not master.exists():
        violations.append(f"master {master} does not exist")
        return ArrayHistoryReport(rows_checked, counts, violations)
    with h5py.File(master, "r") as handle:
        for snap in snapshots:
            for key in ARRAY_COUNTS:
                counts[key][snap] = 0
            rows_checked[snap] = 0
            group = handle.get(f"Snap{snap:03d}", {})
            names = sorted(key for key in group if key.startswith("File"))
            if not names:
                violations.append(f"snapshot {snap}: the master holds no File* group")
            row = 0
            for name in names:
                galaxies = group[name].get("Galaxies")
                if galaxies is None:
                    violations.append(f"snapshot {snap}: {name}/Galaxies does not resolve")
                    continue
                uids = galaxies["UniqueGalaxyID"][()]
                history = galaxies[ARRAY_FIELD][()]
                if history.ndim != 2 or history.shape[1] != width:
                    violations.append(
                        f"snapshot {snap}: {name}/Galaxies {ARRAY_FIELD} has shape "
                        f"{history.shape}, expected (rows, {width})"
                    )
                    row += len(uids)
                    continue
                for uid, values in zip(uids, history, strict=True):
                    where = f"snapshot {snap}, row {row} (UniqueGalaxyID {int(uid)})"
                    nonzero = [int(index) for index in values.nonzero()[0]]
                    if uid < 0:
                        violations += created_row_violations(where, snap, values, nonzero)
                        if len(nonzero) == 1:
                            created = nonzero[0]
                            counts["created_at_s"][snap] += int(created == snap)
                            counts["created_inherited"][snap] += int(created < snap)
                    else:
                        violations += tree_row_violations(where, snap, values, nonzero)
                        counts["tree_at_s"][snap] += int(snap < width and values[snap] == snap + 1)
                        counts["tree_inherited"][snap] += int(
                            any(k < snap and values[k] == k + 1 for k in nonzero)
                        )
                    row += 1
            rows_checked[snap] = row
    return ArrayHistoryReport(rows_checked, counts, violations)


def created_row_violations(where: str, snap: int, values, nonzero: list[int]) -> list[str]:
    """A created row holds exactly one non-zero element: -(c + 1) at its creation snapshot c <= s,
    the snapshot s it is read at."""
    if len(nonzero) != 1:
        found = {k: float(values[k]) for k in nonzero}
        return [f"{where}: a created row holds {len(nonzero)} non-zero elements {found}, not 1"]
    created = nonzero[0]
    found = []
    if created > snap:
        found.append(f"{where}: element {created} is non-zero, past the snapshot")
    if values[created] != -(created + 1):
        found.append(
            f"{where}: element {created} is {float(values[created])}, not {-(created + 1)}"
        )
    return found


def tree_row_violations(where: str, snap: int, values, nonzero: list[int]) -> list[str]:
    """A tree row's non-zero elements are k + 1 at indices k <= s."""
    found = []
    for k in nonzero:
        if k > snap:
            found.append(f"{where}: element {k} is {float(values[k])}, past the snapshot")
        elif values[k] != k + 1:
            found.append(f"{where}: element {k} is {float(values[k])}, not {k + 1}")
    return found


class Gate(Battery):
    """Runs the steps in sequence, appending every command's output to one log."""

    default_timeout = RUN_TIMEOUT

    # ------------------------------------------------------------------ steps

    def control_test(self) -> None:
        """Compile and run the MPI control test of the collectives at -np 3."""
        self.say("--- MPI control test")
        if self.make("halos-only", SIMULATION, "generate") != 0:
            self.marker(False, "mpi_control_test_build", "make generate failed")
            return
        # version.c and run_log.c include git_version.h, which `make generate` does not write
        # and a clean tree lacks; refresh it with the project's generator, as run_tests.sh does.
        status, _ = self.run(
            ["scripts/generate_git_version.sh", str(GIT_VERSION_H)], "generate git_version.h"
        )
        if status != 0:
            self.marker(False, "mpi_control_test_build", f"generate_git_version.sh exited {status}")
            return
        cmd = ["mpicc", "-DMPI", "-O2", *HOUSE_WARNINGS]
        cmd += [f"-I{path}" for path in CONTROL_INCLUDES]
        cmd += [str(REPO_ROOT / CONTROL_SOURCE), *map(str, CONTROL_SOURCES)]
        cmd += ["-lm", "-o", str(CONTROL_BINARY)]
        status, _ = self.run(cmd, "compile the MPI control test", timeout=BUILD_TIMEOUT)
        if not self.marker(status == 0, "mpi_control_test_build", f"mpicc exited {status}"):
            if status == TIMEOUT_STATUS:
                raise BatteryStopped("the MPI control test compile timed out")
            return
        status, output = self.run(
            [*self.mpirun, "-np", str(CONTROL_TASKS), str(CONTROL_BINARY)],
            f"MPI control test at -np {CONTROL_TASKS}",
        )
        markers = [m.group(1) for m in MARKER_RE.finditer(output)]
        passed = markers.count("PASS")
        bad = len(markers) - passed
        self.marker(
            status == 0 and bad == 0 and passed == CONTROL_CASES,
            "mpi_control_test",
            f"exit {status}, {passed}/{CONTROL_CASES} cases passed, "
            f"{bad} FAIL/ERROR/SKIP/NA/WARN markers",
        )

    def leg(self, name: str) -> None:
        """Serial reference, the chunked serial runs, then the MPI build at every rank count and
        every chunked rank count, for one of LEGS. The first launch or comparison that times out
        ends the leg (LegStopped), with no further build or launch for the leg."""
        spec = leg_spec(name)
        title = name if name == spec.model else f"{name} ({spec.model} test build)"
        self.say(f"--- {title} x {SIMULATION}")
        try:
            self.leg_steps(spec)
        except LegStopped:
            pass

    def leg_steps(self, spec: LegSpec) -> None:
        model = spec.name  # every marker, run directory and label below carries the leg's name
        config = load_run_file(spec.run_file)
        base = config["output"]["output_filename"]
        snapshots = sorted(int(snap) for snap in config["output"]["snapshot_list"])

        if not self.build_pair(spec, mpi=False):
            return
        serial_dir = WORK_ROOT / model / "serial"
        status, output = self.launch(None, write_run_file(config, serial_dir), f"{model} serial")
        if not self.marker(status == 0, f"serial_run_{model}", f"exit {status}"):
            return
        if model == "sham":
            self.check_sham_audit(output)
        serial_totals = read_master(serial_dir / f"{base}.hdf5", snapshots).totals
        serial_halos = sum(serial_totals.values())
        self.marker(
            serial_halos > 0,
            f"serial_halos_{model}",
            f"the serial master's TotHalosPerSnap sums to {serial_halos}; "
            "every later comparison would be vacuous",
        )
        if model == ARRAY_LEG:
            self.check_array_fixture(serial_dir / f"{base}.hdf5", snapshots)
        if spec.chunk_refused:
            self.chunked_refusal(model, config)
        chunked = None
        if spec.chunked:
            chunked = self.chunked_serial(spec, config, serial_dir, serial_totals)

        if not self.build_pair(spec, mpi=True):
            return
        for ntask in NP_COUNTS:
            run_dir = WORK_ROOT / model / f"np{ntask}"
            run_file = write_run_file(config, run_dir)
            status, output = self.launch(ntask, run_file, f"{model} at -np {ntask}")
            name = f"{model}_np{ntask}"
            if not self.run_marker(status, f"mpi_run_{name}"):
                continue
            if ntask == 1:
                self.check_serial_layout(name, run_dir, base, snapshots, output)
            else:
                self.check_task_layout(name, run_dir, base, snapshots, ntask, serial_totals, output)
            self.compare_run(spec, name, serial_dir / base, run_dir / base)
        if chunked is not None:
            self.chunked_mpi(spec, *chunked)

    def build_pair(self, spec: LegSpec, mpi: bool) -> bool:
        """Build one binary of a leg's model on the fixture package: a production build for a
        model leg, a test build for the array-fixture leg; labelled with the leg's name."""
        return self.build(spec.model, SIMULATION, mpi, spec.test_build, f"{spec.name}_{SIMULATION}")

    def run_marker(self, status: int, name: str) -> bool:
        """The PASS/FAIL marker for one launch's exit status; a timeout also ends the leg (a hang
        repeats at every later launch of the model)."""
        ok = self.marker(status == 0, name, f"exit {status}")
        if status == TIMEOUT_STATUS:
            raise LegStopped(name)
        return ok

    def chunked_serial(self, spec, config, serial_dir, serial_totals):
        """Serial runs at every CHUNK_COUNTS value against the serial forest_chunks: 1 run.

        Each must be identical per UniqueGalaxyID and hold every partition's rows in the
        reference's order. A model whose fixture run file is refused under chunking runs its
        variant instead, against its own serial reference (a non-vacuous one). Returns the
        (config, reference directory, reference totals) the chunked MPI runs compare with, or None
        when the variant's reference failed and the chunked legs are recorded as not run.
        """
        model = spec.name
        if model in CHUNKED_RUN_FILE:
            config = load_run_file(CHUNKED_RUN_FILE[model])
            base = config["output"]["output_filename"]
            snapshots = sorted(int(snap) for snap in config["output"]["snapshot_list"])
            serial_dir = WORK_ROOT / model / "chunked_reference"
            status, _ = self.launch(
                None, write_run_file(config, serial_dir), f"{model} chunked variant serial"
            )
            if not self.run_marker(status, f"serial_run_{model}_chunked"):
                return None
            serial_totals = read_master(serial_dir / f"{base}.hdf5", snapshots).totals
            serial_halos = sum(serial_totals.values())
            self.marker(
                serial_halos > 0,
                f"serial_halos_{model}_chunked",
                f"the variant's serial master's TotHalosPerSnap sums to {serial_halos}; "
                "every chunked comparison would be vacuous",
            )
        base = config["output"]["output_filename"]
        for nchunk in CHUNK_COUNTS:
            run_dir = WORK_ROOT / model / f"chunks{nchunk}"
            run_file = write_run_file(with_forest_chunks(config, nchunk), run_dir)
            status, output = self.launch(
                None, run_file, f"{model} serial at forest_chunks {nchunk}"
            )
            name = f"{model}_chunks{nchunk}"
            if not self.run_marker(status, f"serial_run_{name}"):
                continue
            self.check_chunk_log(name, output, CHUNKED_PARTITION_LINE, 1, nchunk)
            self.compare_run(spec, name, serial_dir / base, run_dir / base)
            self.check_row_order(name, serial_dir, run_dir, base)
        return config, serial_dir, serial_totals

    def chunked_mpi(self, spec, config, serial_dir, serial_totals) -> None:
        """MPI runs at each NP_CHUNK_PAIRS (rank count, forest_chunks) against the serial
        forest_chunks: 1 run, with the task-layout checks and the row order of every snapshot
        (the task partitions concatenated in task order against the serial partition)."""
        model = spec.name
        base = config["output"]["output_filename"]
        snapshots = sorted(int(snap) for snap in config["output"]["snapshot_list"])
        for ntask, nchunk in NP_CHUNK_PAIRS:
            run_dir = WORK_ROOT / model / f"np{ntask}_chunks{nchunk}"
            run_file = write_run_file(with_forest_chunks(config, nchunk), run_dir)
            status, output = self.launch(
                ntask, run_file, f"{model} at -np {ntask} with forest_chunks {nchunk}"
            )
            name = f"{model}_np{ntask}_chunks{nchunk}"
            if not self.run_marker(status, f"mpi_run_{name}"):
                continue
            self.check_task_layout(
                name, run_dir, base, snapshots, ntask, serial_totals, output, nchunk=nchunk
            )
            self.compare_run(spec, name, serial_dir / base, run_dir / base)
            self.check_row_order(name, serial_dir, run_dir, base)

    def chunked_refusal(self, model: str, config: dict) -> None:
        """The fixture run file at forest_chunks: 2 fails at configuration, before the run opens."""
        run_dir = WORK_ROOT / model / "chunked-refusal"
        run_file = write_run_file(with_forest_chunks(config, 2), run_dir)
        status, output = self.launch(None, run_file, f"{model} chunked refusal at forest_chunks 2")
        self.marker(
            status not in (0, TIMEOUT_STATUS)
            and all(message in output for message in CHUNK_REFUSAL_MESSAGES)
            and OPENED_LINE not in output,
            f"chunked_refused_{model}",
            f"exit {status}; expected a configuration failure naming "
            f"{' and '.join(map(repr, CHUNK_REFUSAL_MESSAGES))} before '{OPENED_LINE}'",
        )
        if status == TIMEOUT_STATUS:
            raise LegStopped(f"chunked_refused_{model}")

    def compare_run(self, spec: LegSpec, name: str, reference: Path, output: Path) -> None:
        """Compare one run with its serial reference, created rows included (and required on
        both sides for hod and the array-fixture leg)."""
        label = name.removeprefix(f"{spec.name}_")
        self.compare(name, reference, output, "serial", label, True, spec.need_created)

    def check_array_fixture(self, master: Path, snapshots) -> None:
        """The array-fixture leg's serial reference against the fixture's rules
        (check_array_history), at the compiled width: no violation, and every ARRAY_COUNTS total
        above zero."""
        try:
            width = compiled_array_width()
        except (ValueError, ImportError) as error:
            self.marker(False, "array_fixture_rows", f"cannot resolve the compiled width: {error}")
            self.marker(False, "array_fixture_counts", "not counted: no compiled width")
            return
        report = check_array_history(master, snapshots, width)
        shown = "; ".join(report.violations[:VIOLATIONS_SHOWN])
        more = len(report.violations) - VIOLATIONS_SHOWN
        self.marker(
            not report.violations,
            "array_fixture_rows",
            f"{len(report.violations)} violation(s) of the {ARRAY_FIELD} rules at width {width} "
            f"(rows checked per snapshot {report.rows_checked}): {shown}"
            + (f"; and {more} more" if more > 0 else ""),
        )
        totals = {key: sum(per_snap.values()) for key, per_snap in report.counts.items()}
        self.marker(
            all(total > 0 for total in totals.values()),
            "array_fixture_counts",
            "; ".join(
                f"{key} total {totals[key]} (per snapshot {report.counts[key]})"
                for key in ARRAY_COUNTS
            )
            + " -- every total must be above zero",
        )

    def check_sham_audit(self, output: str) -> None:
        audits = [tuple(map(int, m.groups())) for m in SHAM_AUDIT_RE.finditer(output)]
        ok = bool(audits) and all(assigned >= 1 and masked >= 1 for _, assigned, masked in audits)
        self.marker(
            ok,
            "serial_sham_audit_assigns_and_masks",
            f"SHAM audit (candidates, assigned, masked) lines: {audits}",
        )

    def check_serial_layout(self, name, run_dir, base, snapshots, output) -> None:
        """-np 1: today's unsuffixed partition names and no partition log."""
        want_files, want_groups = expected_layout(base, snapshots, 1)
        found = partition_files(run_dir, base)
        groups = read_master(run_dir / f"{base}.hdf5", snapshots).groups
        self.marker(
            found == want_files and groups == want_groups,
            f"layout_{name}",
            f"partitions {sorted(found)}, master groups {groups}",
        )
        self.marker(
            PARTITION_LINE not in output, f"no_partition_log_{name}", "a partition line was logged"
        )

    def check_task_layout(
        self, name, run_dir, base, snapshots, ntask, serial_totals, output, nchunk=None
    ):
        """-np N > 1: every partition file, N resolving task groups per snapshot summing to the
        serial count, and the log line; with nchunk, also task 0's headline naming the chunks."""
        want_files, want_groups = expected_layout(base, snapshots, ntask)
        found = partition_files(run_dir, base)
        master = read_master(run_dir / f"{base}.hdf5", snapshots)
        self.marker(
            found == want_files,
            f"partition_files_{name}",
            f"missing {sorted(want_files - found)}, unexpected {sorted(found - want_files)}",
        )
        self.marker(
            master.groups == want_groups and master.totals == serial_totals,
            f"layout_{name}",
            f"master groups {master.groups}, TotHalosPerSnap sums {master.totals} "
            f"vs serial {serial_totals}",
        )
        self.marker(
            not master.dangling and bool(master.groups),
            f"master_links_{name}",
            f"unresolvable master Galaxies links: {master.dangling}",
        )
        line = next(
            (text for text in output.splitlines() if f"task 0: {PARTITION_LINE}" in text), ""
        )
        self.marker(
            f"over {ntask} tasks" in line,
            f"partition_log_{name}",
            f"task 0's partition line naming {ntask} tasks is missing (got {line!r})",
        )
        if nchunk is not None:
            self.check_chunk_log(name, output, f"task 0: {PARTITION_LINE}", ntask, nchunk)

    def check_chunk_log(self, name, output, headline, ntask, nchunk) -> None:
        """Task 0's partition headline names the task count and the chunk count, so a run that
        parsed forest_chunks but swept unchunked fails (an unchunked run's headline names no
        chunks, and a serial unchunked run logs none)."""
        phrase = chunk_log_phrase(ntask, nchunk)
        line = next((text for text in output.splitlines() if headline in text), "")
        self.marker(
            phrase in line,
            f"chunk_log_{name}",
            f"task 0's partition headline {headline!r} with {phrase!r} is missing (got {line!r})",
        )


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    parser.add_argument("--only", choices=LEGS, action="append")
    args = parser.parse_args(argv)
    legs = [name for name in LEGS if not args.only or name in args.only]
    models = [name for name in legs if name in MODELS]

    if WORK_ROOT.exists():
        remove_tree(WORK_ROOT)
    mpirun = shlex.split(os.environ.get("MPIRUN", "mpirun"))
    gate = Gate(LOG_PATH, mpirun)
    gate.say(f"Launcher: {shlex.join(mpirun)}; log: {LOG_PATH}")

    def steps():
        gate.control_test()
        for name in legs:
            gate.leg(name)

    gate.execute(steps)

    if gate.failed("tests-distributed"):
        return 1
    if args.only:
        gate.say(
            f"PARTIAL: tests-distributed (models {', '.join(legs)} only; {gate.passes} checks "
            f"passed, but a filtered run is not the gate; log: {LOG_PATH})"
        )
        return 3
    pairs = ", ".join(f"-np {ntask} x {nchunk}" for ntask, nchunk in NP_CHUNK_PAIRS)
    gate.say(
        f"PASS: tests-distributed ({gate.passes} checks: MPI control test, "
        f"{len(models)} model(s) and the {ARRAY_LEG} leg ({ARRAY_LEG_MODEL} test build, "
        f"{ARRAY_FIELD} and created rows) at -np {', '.join(map(str, NP_COUNTS))}, "
        f"chunked legs ({', '.join(CHUNKED_MODELS)}, {ARRAY_LEG}) at forest_chunks "
        f"{', '.join(map(str, CHUNK_COUNTS))} serial and {pairs}, "
        f"chunked refusal ({', '.join(CHUNK_REFUSED_MODELS)}); "
        f"no skips; log: {LOG_PATH})"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
