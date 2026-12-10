#!/usr/bin/env python3
"""
Byte identity of HEAD's galaxy output against a reference commit, on the real mini-Millennium data.

A manual acceptance test (tests/manual/ is never globbed into ``make tests``)::

    make tests-reference-identity REFERENCE_COMMIT=<hash>

It is the byte gate for any change that must not move a result: an optimisation, a build-flag
change, a refactor. ``REFERENCE_COMMIT`` is required (there is no pinned default: this is an
instrument, not a feature's own gate) and must be an ancestor of HEAD whose Makefile writes the
build-mode markers the gate asserts and that carries every
selected leg's package (``check_selected_paths()``) with run files of the same text as HEAD's
(``committed_run_file()``): a commit at or after the last change to those run files. The gate has
twelve legs, {halos-only, sage16, sage26} x {vertical, horizontal mini-Millennium} x {fixed,
dynamic}, and runs those of the selected models (every model unless ``REFERENCE_IDENTITY_MODELS``
names some, below): each is the committed run file
``models/<model>/input/<model>_mini-millennium.yaml`` (or ``...-horizontal``) with only
``output_directory`` redirected, taken through ``fixed_variant()`` for the fixed leg and
``dynamic_variant()`` for the dynamic leg (``tests/framework/parity_gate.py``). A file declaring no
``TimestepScheme`` runs as it is in the fixed leg and with one line ``TimestepScheme: dynamic``
added after its ``SubSteps:`` line in the dynamic leg; a file declaring one scheme runs as it is in
that scheme's leg and with that one line set to the other scheme in the other leg, every other
line (``MinDynamicSubsteps`` and ``MaxDynamicSubsteps`` included) unchanged. The
reference and HEAD each run that file on the real data the two simulation packages' ``snapshots``
links point to; the test fails, never skips, when a dataset is absent, because a gate whose only
defence is the data it verifies must not report success on an empty comparison.

Per leg, both runs must record the leg's model, simulation, commit and timestep scheme in
``RunProperties``; then the one output comparison shared with the snapshot-global battery
(``tests/framework/parity_gate.py``) must find the same files, HDF5 objects, master-file links,
attributes and ``metadata/`` files, byte-equal datasets including every partition's ``Galaxies``
(so row order inside a partition is checked), and per-``UniqueGalaxyID`` byte identity of every
Galaxies field, created rows included, through the unchanged
``scripts/compare_cross_format_identity.py`` with its ``--compare-created`` pairing (both runs of a
leg come from one driver). HDF5 creation properties (chunking, compression, fill value) are not
compared. The only permitted differences are named provenance (``RunProperties/Version`` build
attributes, ``RunEndTime``, ``metadata/version_info.json``, worktree or scratch path prefixes, and a
``metadata/output_schema.json`` that differs only in ``source_md5`` where each side's value is its
own build's digest (``tests/framework/parity_gate.py``)), and the ``RunProperties`` attributes
named in ``CANDIDATE_ONLY_ATTRIBUTES`` (``MinDynamicSubsteps``) where only HEAD's master file holds
them, so a reference from before they were recorded can be used.

The reference is built in a worktree cached per ``(commit, model, simulation)`` under
``output/snapshot-global-identity/worktrees/`` (the snapshot-global battery's cache and name
shape), verified a clean checkout. HEAD is built in one reusable worktree per pair
(``head__<model>__<simulation>``), detached to HEAD and rebuilt incrementally on every run, so
commits do not accumulate worktrees. Every worktree's ``snapshots`` links must resolve to the main
tree's targets. A cache entry that is a symlink, lies outside the cache, or is not a linked
worktree registered with this repository is refused, as is a worktree holding an untracked file
under the runtime paths (it would be compiled or run). The runtime paths (``src``, ``scripts``,
``models``, ``simulations``, ``Makefile``) must also carry no uncommitted edit in the main tree;
the gate's own Python (``tests/framework/``, ``tests/manual/``) is outside that refusal because it
is the instrument, while the comparator under ``scripts/`` is inside it. Each worktree's
``output`` points at a run's archived output only while that run executes and at the archive's
``scratch-output/`` afterwards, so a later manual ``./mimic`` there never writes into evidence. The
run holds an exclusive lock on the worktree cache (shared with the snapshot-global battery) and
refuses to start while another holds it. Nothing is ever removed by this test.

Two optional environment variables, ``REFERENCE_IDENTITY_HEAD_EXTRA_CFLAGS`` and
``REFERENCE_IDENTITY_HEAD_EXTRA_LDFLAGS``, are passed as ``EXTRA_CFLAGS``/``EXTRA_LDFLAGS`` to the
HEAD build only and named in the log, so a candidate build flag can be gated against the
reference without committing it; any ``EXTRA_CFLAGS``/``EXTRA_LDFLAGS`` of the caller's own are
dropped from both builds. The Makefile records each build's flags in its own mode markers
(``build/.last_compile_mode``, ``build/.last_exec_mode``) and recompiles and relinks when they
change, so flags never leak between runs; after every build the gate asserts that the markers
carry exactly the requested ``EXTRA_CFLAGS``/``EXTRA_LDFLAGS`` (empty for the reference) and
records both files in ``evidence.json``.

A third optional environment variable, ``REFERENCE_IDENTITY_MODELS``, selects the models whose
legs run: a comma-separated list of ``halos-only``, ``sage16`` and ``sage26``, case-sensitive, with
no repeats and spaces or tabs around a name ignored; unset, empty or only spaces and tabs selects
every model. Each selected model runs its four legs (both layouts, both schemes), in the gate's own
model order whatever the order of the list. A model that is not selected is not built, its legs
have no stage, and its package need not exist at either commit nor match between them; the
checks that concern the whole run, and every check of a selected leg, are unchanged. Any other
value (an unknown name, a different case, a repeat, an empty element, or a character other than a
space or tab around a name) is refused before the worktree lock is taken: the gate prints why on
standard error, then one ``REFUSED: tests-reference-identity: ...`` line naming the variable and
value, and exits 2, writing no log and no archive. The first stage logs the selection and
records it in ``evidence.json`` (``selection``: the value as given, or ``null`` when unset, and the
models selected); the verdict stage reports every leg that is not selected as ``not selected``,
never as a pass. When the selection excludes a leg the closing line names it, as
``PASS: tests-reference-identity [models: sage26; 4 of 12 legs] (log: ...)``; with every model
selected it reads ``PASS: tests-reference-identity (log: ...)``.

Runs, logs and ``evidence.json`` are archived under ``archive/reference-identity/<stamp>/``. The
console output is also written to ``build/reference_identity.log``. Every selected leg emits one
``MIMIC_RESULT:`` marker (a leg that is not selected emits none); any FAIL, ERROR, SKIP or NA
marker fails the target.
"""

from __future__ import annotations

import datetime
import json
import os
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Mapping

import h5py
import yaml

TESTS_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = TESTS_DIR.parent
sys.path.insert(0, str(TESTS_DIR))
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from framework import check_no_memory_leaks  # noqa: E402
from framework.parity_gate import (  # noqa: E402
    ERROR_CAP,
    RUNTIME_PATHS,
    WORKTREE_ROOT,
    OutputRun,
    assert_build_flags,
    assert_dataset_present,
    assert_untracked_free,
    build_pair,
    cached_worktree,
    compare_outputs,
    decoded,
    dynamic_variant,
    fixed_variant,
    git,
    head_worktree,
    point_output_at,
    read_run_file_output,
    resolve_reference,
    run_logged,
    run_manual_gate,
    runtime_tree_differences,
    snapshot_list_entries,
    worktree_env,
    worktree_root_lock,
)

MODELS = ("halos-only", "sage16", "sage26")
SCHEMES = ("fixed", "dynamic")
TREES = ("reference", "head")

#: The vertical and horizontal mini-Millennium packages, in leg order.
LAYOUTS = (("vertical", "mini-millennium"), ("horizontal", "mini-millennium-horizontal"))

#: Output location shared by every run, so the copied run YAML in ``metadata/`` of the two runs of
#: a leg is byte-identical.
RUN_FILE_NAME = "identity.yaml"
OUTPUT_DIRECTORY = "output/identity"

#: Environment variables carrying a candidate build's flags for HEAD only, and the make variables
#: they become.
HEAD_FLAG_VARIABLES = (
    ("REFERENCE_IDENTITY_HEAD_EXTRA_CFLAGS", "EXTRA_CFLAGS"),
    ("REFERENCE_IDENTITY_HEAD_EXTRA_LDFLAGS", "EXTRA_LDFLAGS"),
)

#: Environment variable selecting the models whose legs run; ``parse_model_selection`` reads its
#: value. Unset, empty or only spaces and tabs selects every model.
MODELS_VARIABLE = "REFERENCE_IDENTITY_MODELS"

#: The reported verdict of a leg whose model is not selected; it never counts as a pass.
NOT_SELECTED = "not selected"

#: The make target, named in the closing ``PASS:``/``FAIL:`` line and in the ``REFUSED:`` line.
TARGET = "tests-reference-identity"

#: Run-log lines worth keeping beside a leg's verdict: the dataset's population and the memory
#: profile's output-population and peak figures.
PROFILE_LINES = ("Peak process RSS", "Output population P", "Galaxy pool high-water G")

BUILD_TIMEOUT_S = 3600
RUN_TIMEOUT_S = 3600

ARCHIVE_ROOT = REPO_ROOT / "archive" / "reference-identity"
LOG_PATH = REPO_ROOT / "build" / "reference_identity.log"

STARTED = time.monotonic()


def log(message: str) -> None:
    """Print one progress line prefixed with elapsed wall time, unbuffered."""
    elapsed = int(time.monotonic() - STARTED)
    print(f"[reference {elapsed // 60:3d}m{elapsed % 60:02d}s] {message}", flush=True)


@dataclass(frozen=True)
class Leg:
    """One model on one layout's mini-Millennium package under one timestep scheme."""

    model: str
    layout: str
    simulation: str
    scheme: str

    @property
    def name(self) -> str:
        return f"{self.model}__{self.layout}__{self.scheme}".replace("-", "_")

    @property
    def run_file(self) -> str:
        """The committed run file this leg derives from, relative to the repository root."""
        return f"models/{self.model}/input/{self.model}_{self.simulation}.yaml"


LEGS = tuple(
    Leg(model, layout, simulation, scheme)
    for model in MODELS
    for layout, simulation in LAYOUTS
    for scheme in SCHEMES
)


# ---------------------------------------------------------------------------
# The model selection and the verdicts it implies
# ---------------------------------------------------------------------------


class SelectionError(ValueError):
    """A ``REFERENCE_IDENTITY_MODELS`` value the gate refuses; the message says why."""


def parse_model_selection(value: str | None) -> tuple[str, ...]:
    """The models ``value`` selects, in the gate's order, or SelectionError naming the reason.

    ``None`` (unset), an empty value or one holding only spaces and tabs selects every model.
    Otherwise ``value`` is a comma-separated list of model names, each exactly one of ``MODELS``,
    with no repeats; only spaces and tabs around a name are ignored, so an unknown name, a different
    case, a repeat, an empty element or any other character around a name is refused.
    """
    if value is None or not value.strip(" \t"):
        return MODELS
    names = [element.strip(" \t") for element in value.split(",")]
    problems = []
    if "" in names:
        problems.append("an empty element")
    unknown = [name for name in names if name and name not in MODELS]
    if unknown:
        problems.append(f"unknown name(s) {unknown}")
    repeated = sorted({name for name in names if name and names.count(name) > 1})
    if repeated:
        problems.append(f"repeated name(s) {repeated}")
    if problems:
        raise SelectionError(
            f"{MODELS_VARIABLE}={value!r} is refused ({'; '.join(problems)}): give a "
            f"comma-separated list of the accepted names {', '.join(MODELS)} (case-sensitive, "
            "no repeats, spaces and tabs around a name ignored), or leave it unset or empty to "
            "select every model"
        )
    return tuple(model for model in MODELS if model in names)


def selected_legs(models: tuple[str, ...]) -> tuple[Leg, ...]:
    """The legs of ``models``, in the gate's leg order."""
    return tuple(leg for leg in LEGS if leg.model in models)


def leg_verdicts(
    models: tuple[str, ...], verdicts: Mapping[str, str]
) -> tuple[dict[str, str], bool, str]:
    """Each leg's reported verdict, whether the gate passes, and its closing line or failure.

    ``verdicts`` holds the legs that had a stage, by name. Every leg of the gate is reported: a
    selected leg by its verdict (``did not run`` when absent or carrying ``NOT_SELECTED``), any
    other leg as ``NOT_SELECTED``. The gate passes only when every selected leg's verdict is
    ``PASS`` and ``verdicts`` holds no entry for an unselected leg or for a name that is not a leg;
    an empty selection fails.
    """
    chosen = [leg.name for leg in selected_legs(models)]
    reported = {}
    for leg in LEGS:
        if leg.name not in chosen:
            reported[leg.name] = NOT_SELECTED
        elif verdicts.get(leg.name, NOT_SELECTED) == NOT_SELECTED:
            reported[leg.name] = "did not run"
        else:
            reported[leg.name] = verdicts[leg.name]
    unexpected = [name for name in verdicts if name not in chosen]
    excluded = len(LEGS) - len(chosen)
    if not chosen:
        return reported, False, "no leg is selected; a gate that runs nothing cannot pass"
    bad = [name for name in chosen if reported[name] != "PASS"]
    extra = f"unexpected entries for unselected or unknown legs: {unexpected}"
    if bad:
        if excluded:
            message = f"{len(bad)} of {len(chosen)} selected legs did not pass: {bad}"
        else:
            message = f"{len(bad)} of {len(LEGS)} legs did not pass: {bad}"
        return reported, False, f"{message}; {extra}" if unexpected else message
    if unexpected:
        return reported, False, extra
    if excluded:
        return reported, True, f"{len(chosen)} of {len(LEGS)} legs passed, {excluded} not selected"
    return reported, True, f"all {len(LEGS)} legs passed"


def closing_target(models: tuple[str, ...]) -> str:
    """The target as the closing line names it: bare when every leg runs, else followed by the
    selection, e.g. ``tests-reference-identity [models: sage26; 4 of 12 legs]``."""
    legs = selected_legs(models)
    if len(legs) == len(LEGS):
        return TARGET
    return f"{TARGET} [models: {', '.join(models)}; {len(legs)} of {len(LEGS)} legs]"


def refusal_line(value: str) -> str:
    """The fixed line printed after a refused ``REFERENCE_IDENTITY_MODELS`` value, which exits 2
    with no gate run and no log written."""
    return (
        f"REFUSED: {TARGET}: {MODELS_VARIABLE}={value!r} selects no run (no gate ran and no log "
        "was written, so any earlier log is not this run's)"
    )


# ---------------------------------------------------------------------------
# Inputs: the reference, the committed run files and the real data
# ---------------------------------------------------------------------------


def reference_request() -> str:
    """The required ``REFERENCE_COMMIT``, naming the reason when it is absent."""
    value = os.environ.get("REFERENCE_COMMIT") or ""
    if not value:
        raise AssertionError(
            "REFERENCE_COMMIT is required: the commit HEAD's output must reproduce byte for "
            "byte, e.g. `make tests-reference-identity REFERENCE_COMMIT=<hash>`"
        )
    return value


def committed_run_file(leg: Leg, reference: str, head: str) -> str:
    """The leg's committed run file, which must be the same text at the reference and at HEAD."""
    texts = {commit: git("show", f"{commit}:{leg.run_file}").stdout for commit in (reference, head)}
    if texts[reference] != texts[head]:
        raise AssertionError(f"{leg.run_file} differs between the reference and HEAD")
    return texts[head]


def redirect_output(text: str, run_file: str) -> str:
    """``text`` with only ``output.output_directory`` set to the shared output location."""
    result, count = re.subn(
        r"^  output_directory: .*$",
        lambda _match: f"  output_directory: {OUTPUT_DIRECTORY}",
        text,
        flags=re.MULTILINE,
    )
    if count != 1:
        raise AssertionError(f"{run_file}: output_directory matched {count} time(s), expected 1")
    return result


def required_dataset_files(simulation: str) -> list[str]:
    """The data files a simulation package's ``snapshots`` directory must hold for the legs."""
    info = yaml.safe_load(
        (REPO_ROOT / "simulations" / simulation / "simulation_info.yaml").read_text()
    )
    section = info["input"]
    tree_name = section["tree_name"]
    if "%" in tree_name:  # horizontal: one file per a_list snapshot, plus the forest inventory
        listed = snapshot_list_entries(REPO_ROOT / section["snapshot_list_file"])
        return ["forests.h5", *(tree_name % number for number in range(len(listed)))]
    return [
        f"{tree_name}.{number}" for number in range(section["first_file"], section["last_file"] + 1)
    ]


def assert_snapshots_link(worktree: Path, simulation: str) -> None:
    """The worktree's ``snapshots`` link resolves to the main tree's target, else name both."""
    main = REPO_ROOT / "simulations" / simulation / "snapshots"
    link = worktree / "simulations" / simulation / "snapshots"
    target = link.resolve() if link.exists() else None
    if target != main.resolve():
        raise AssertionError(
            f"worktree {worktree}: simulations/{simulation}/snapshots resolves to "
            f"{target or 'nothing (no usable link)'}, the main tree's resolves to "
            f"{main.resolve()}; relink it to the main tree's target, or move the worktree "
            "directory to cold storage, run `git worktree prune`, and re-run"
        )


def first_line(error: BaseException) -> str:
    """The first line of an error's message, or its type name when it has none."""
    return str(error).splitlines()[0] if str(error) else type(error).__name__


def build_env(worktree: Path, model: str, simulation: str, flags: dict[str, str]) -> dict:
    """The worktree environment for a build (which drops the caller's ``EXTRA_*``), plus ``flags``.

    Only the ``REFERENCE_IDENTITY_HEAD_*`` values may reach a build, and only HEAD's.
    """
    env = worktree_env(worktree, model, simulation)
    env.update(flags)
    return env


def head_flags() -> dict[str, str]:
    """The candidate build flags for HEAD from the environment (empty when none are set)."""
    flags = {variable: os.environ.get(source, "") for source, variable in HEAD_FLAG_VARIABLES}
    return {variable: value for variable, value in flags.items() if value}


# ---------------------------------------------------------------------------
# The identity run
# ---------------------------------------------------------------------------


@dataclass
class RunRecord:
    tree: str
    output: OutputRun
    elapsed_s: float
    attributes: dict
    profile: list[str]


class ReferenceIdentity:
    """State and stages of one identity run. Nothing it creates is ever deleted."""

    def __init__(self, models: tuple[str, ...], selection_value: str | None):
        """``models`` from ``parse_model_selection(selection_value)``; ``None`` means unset."""
        self.models = tuple(model for model in MODELS if model in models)
        self.selection_value = selection_value
        self.legs = selected_legs(self.models)
        self.root: Path | None = None
        self.commits: dict[str, str] = {}
        self.run_texts: dict[str, str] = {}
        self.worktrees: dict[tuple[str, str, str], Path] = {}
        self.verdicts: dict[str, str] = {}
        self.prerequisite_failure: str | None = None
        self.evidence: dict = {"legs": {}, "timings_s": {}, "build_modes": {}}

    def scratch(self, *parts: str) -> Path:
        assert self.root is not None, "the resolution stage has not created the archive root"
        path = self.root.joinpath(*parts)
        path.mkdir(parents=True, exist_ok=True)
        return path

    def check_selected_paths(self, reference: str, head: str) -> None:
        """Both commits carry every package and run file the selected legs use."""
        paths = [leg.run_file for leg in self.legs]
        paths += [f"models/{model}/model_properties.yaml" for model in self.models]
        paths += [f"simulations/{simulation}/simulation_info.yaml" for _, simulation in LAYOUTS]
        for commit in (reference, head):
            for path in paths:
                if git("cat-file", "-e", f"{commit}:{path}", check=False).returncode != 0:
                    raise AssertionError(f"{commit} lacks {path}, which the legs select")

    def record_selection(self) -> None:
        """Log the model selection and keep it for ``evidence.json``."""
        given = "unset" if self.selection_value is None else repr(self.selection_value)
        log(f"{MODELS_VARIABLE}: {given}; models selected: {', '.join(self.models)}")
        self.evidence["selection"] = {"value": self.selection_value, "models": list(self.models)}

    def save_evidence(self) -> None:
        if self.root is not None:
            (self.root / "evidence.json").write_text(json.dumps(self.evidence, indent=2) + "\n")

    def prerequisite(self, stage: Callable[[], None]) -> None:
        """Run a stage the legs depend on, remembering why it failed for the legs to name."""
        try:
            stage()
        except BaseException as error:
            self.prerequisite_failure = self.prerequisite_failure or first_line(error)
            raise

    def test_reference_commit_resolution(self) -> None:
        """The reference is an ancestor of HEAD and the HEAD tree is what is built."""
        self.prerequisite(self.resolve)

    def resolve(self) -> None:
        self.record_selection()
        reference, head = resolve_reference(reference_request(), (self.check_selected_paths,))
        log(f"HEAD: {head}")
        log(f"reference (REFERENCE_COMMIT): {reference}")
        edits = runtime_tree_differences()  # no exemption: any edit counts
        if edits:
            raise AssertionError(
                f"runtime paths {', '.join(RUNTIME_PATHS)} differ from HEAD (uncommitted): {edits}"
            )
        for leg in self.legs:
            text = committed_run_file(leg, reference, head)
            self.run_texts[leg.run_file] = redirect_output(text, leg.run_file)
        self.commits = {"reference": reference, "head": head}
        stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        self.root = ARCHIVE_ROOT / f"{stamp}-ref{reference[:8]}-head{head[:8]}"
        self.root.mkdir(parents=True, exist_ok=False)
        self.evidence.update(
            {
                "head": head,
                "reference": reference,
                "archive": str(self.root),
                "worktrees": str(WORKTREE_ROOT),
            }
        )
        self.save_evidence()
        log(f"archive (runs, logs, evidence): {self.root}")
        log(f"worktree cache: {WORKTREE_ROOT}")

    def test_builds_name_their_commits(self) -> None:
        """One worktree per tree x model x simulation, built at its commit."""
        self.prerequisite(self.build)

    def build(self) -> None:
        if not self.commits:
            raise AssertionError(f"prerequisite stage failed: {self.prerequisite_failure}")
        flags = head_flags()
        log(
            "HEAD build flags: "
            + (", ".join(f"{name}={value!r}" for name, value in flags.items()) or "none")
        )
        self.evidence["head_build_flags"] = flags
        logs = self.scratch("logs")
        for tree in TREES:
            commit = self.commits[tree]
            for model in self.models:
                for _, simulation in LAYOUTS:
                    key = f"{tree}__{model}__{simulation}"
                    if tree == "reference":
                        worktree = cached_worktree(commit, model, simulation, log_line=log)
                        assert_untracked_free(worktree)
                        tree_flags = {}
                    else:
                        worktree = head_worktree(commit, model, simulation, log_line=log)
                        tree_flags = flags
                    started = time.monotonic()
                    env = build_env(worktree, model, simulation, tree_flags)
                    build_pair(worktree, model, simulation, env, logs, key, BUILD_TIMEOUT_S)
                    self.evidence["timings_s"][f"build:{key}"] = round(
                        time.monotonic() - started, 1
                    )
                    markers = assert_build_flags(worktree, tree_flags)
                    self.evidence["build_modes"][key] = {"worktree": str(worktree), **markers}
                    self.worktrees[(tree, model, simulation)] = worktree
        self.save_evidence()

    def execute(self, tree: str, leg: Leg, run_file: Path) -> RunRecord:
        """Run one executable from its worktree into its own archived output root.

        Afterwards, whatever the outcome, the worktree's ``output`` points at this run's scratch
        directory, so a later manual ``./mimic`` there never writes into archived evidence.
        """
        worktree = self.worktrees[(tree, leg.model, leg.simulation)]
        output_root = self.scratch("runs", f"{tree}__{leg.name}")
        point_output_at(worktree, output_root)
        try:
            return self.run_and_read(tree, leg, run_file, worktree, output_root)
        finally:
            point_output_at(worktree, self.scratch("scratch-output"))

    def run_and_read(
        self, tree: str, leg: Leg, run_file: Path, worktree: Path, output_root: Path
    ) -> RunRecord:
        """Run ``./mimic`` in ``worktree`` (its ``output`` at ``output_root``) and read the run."""
        log_path = self.scratch("logs") / f"{tree}__{leg.name}-run.log"
        elapsed = run_logged(
            ["./mimic", str(run_file)],
            worktree,
            worktree_env(worktree, leg.model, leg.simulation),
            log_path,
            f"{tree} {leg.name}: mimic run",
            RUN_TIMEOUT_S,
        )
        text = log_path.read_text(errors="replace")
        if not check_no_memory_leaks(text):
            raise AssertionError(f"{tree} {leg.name}: the run reported a memory leak")
        profile = [
            line.strip() for line in text.splitlines() if line.strip().startswith(PROFILE_LINES)
        ]
        for line in profile:
            log(f"     | {tree}: {line}")
        basename = read_run_file_output(run_file)[1]
        directory = output_root / Path(OUTPUT_DIRECTORY).name
        master = directory / f"{basename}.hdf5"
        if not master.is_file():
            raise AssertionError(f"{tree} {leg.name}: no master file at {master}")
        attributes = {}
        with h5py.File(master, "r") as handle:
            for path, name in (
                ("RunProperties/Version", "git_commit"),
                ("RunProperties", "TimestepScheme"),
                ("RunProperties", "ModelName"),
                ("RunProperties", "SimulationName"),
            ):
                attributes[name] = decoded(handle[path].attrs[name])
        digest_file = worktree / "build" / "generated" / "property_hash.txt"
        if not digest_file.is_file():
            raise AssertionError(f"{tree} {leg.name}: no generated digest at {digest_file}")
        prefixes = {
            str(worktree),
            str(worktree.resolve()),
            str(output_root),
            str(output_root.resolve()),
        }
        output = OutputRun(directory, tuple(prefixes), digest_file.read_text().strip(), basename)
        return RunRecord(tree, output, elapsed, attributes, profile)

    def check_provenance(self, record: RunRecord, leg: Leg) -> None:
        """The run came from the intended commit, model, simulation and timestepping scheme."""
        expected = {
            "git_commit": self.commits[record.tree],
            "TimestepScheme": leg.scheme,
            "ModelName": leg.model,
            "SimulationName": leg.simulation,
        }
        for key, value in expected.items():
            if record.attributes[key] != value:
                raise AssertionError(
                    f"{record.tree} {leg.name}: RunProperties {key} is "
                    f"{record.attributes[key]!r}, expected {value!r}"
                )

    def run_file_for(self, leg: Leg) -> Path:
        """The one run file both runs of a leg use: the committed file, output redirected.

        The redirected copy (``fixed/``) is taken through ``fixed_variant()`` for a fixed leg
        (variant, if any, in ``fixed-variant/``) and ``dynamic_variant()`` for a dynamic leg
        (variant, if any, in ``dynamic/``).
        """
        fixed = self.scratch("run-files", leg.name, "fixed") / RUN_FILE_NAME
        fixed.write_text(self.run_texts[leg.run_file])
        if leg.scheme == "fixed":
            return fixed_variant(fixed, self.scratch("run-files", leg.name, "fixed-variant"))
        return dynamic_variant(fixed, self.scratch("run-files", leg.name, "dynamic"))

    def leg(self, leg: Leg) -> None:
        try:
            self.run_leg(leg)
        except BaseException as error:
            self.verdicts[leg.name] = f"FAIL: {first_line(error)}"
            raise
        finally:
            self.evidence["legs"].setdefault(leg.name, {})["verdict"] = self.verdicts.get(leg.name)
            self.save_evidence()

    def run_leg(self, leg: Leg) -> None:
        missing = [t for t in TREES if (t, leg.model, leg.simulation) not in self.worktrees]
        if missing:
            raise AssertionError(
                f"prerequisite stages failed (no {missing} build): {self.prerequisite_failure}"
            )
        assert_dataset_present(leg.simulation, required_dataset_files(leg.simulation))
        for tree in TREES:
            assert_snapshots_link(self.worktrees[(tree, leg.model, leg.simulation)], leg.simulation)
        run_file = self.run_file_for(leg)
        evidence = self.evidence["legs"].setdefault(leg.name, {})
        evidence.update({"model": leg.model, "simulation": leg.simulation, "scheme": leg.scheme})
        started = time.monotonic()
        records = {tree: self.execute(tree, leg, run_file) for tree in TREES}
        for record in records.values():
            self.check_provenance(record, leg)
        evidence["run_seconds"] = {t: round(r.elapsed_s, 1) for t, r in records.items()}
        evidence["profile"] = {t: r.profile for t, r in records.items()}
        report = compare_outputs(
            records["reference"].output, records["head"].output, strict_galaxies=True
        )
        evidence["compare"] = {**report.summary(), "error_lines": report.errors[:ERROR_CAP]}
        log(
            f"  {leg.name}: {report.galaxies} galaxies over {report.snapshots} snapshot(s), "
            f"{report.fields} fields, {report.links} external link(s), "
            f"{report.galaxy_differences} galaxy difference(s), {len(report.errors)} error(s); "
            f"permitted: {sorted(report.permitted)}"
        )
        evidence["elapsed_s"] = round(time.monotonic() - started, 1)
        if report.errors:
            for line in report.errors[:ERROR_CAP]:
                log(f"  {leg.name} FAILURE: {line}")
            if len(report.errors) > ERROR_CAP:
                log(f"  {leg.name}: {len(report.errors) - ERROR_CAP} further failure(s) not logged")
            raise AssertionError(
                f"{leg.name}: {len(report.errors)} failure(s); first: {report.errors[0]}"
            )
        self.verdicts[leg.name] = "PASS"

    def leg_stages(self) -> list[Callable[[], None]]:
        stages = []
        for leg in self.legs:

            def stage(chosen=leg):
                self.leg(chosen)

            stage.__name__ = f"test_leg_{leg.name}"
            stages.append(stage)
        return stages

    def test_verdicts(self) -> None:
        staged = {leg.name: self.verdicts.get(leg.name, "did not run") for leg in self.legs}
        verdicts, passed, line = leg_verdicts(self.models, staged)
        for name, verdict in verdicts.items():
            log(f"  {name}: {verdict}")
        self.evidence["verdicts"] = verdicts
        self.evidence["total_elapsed_s"] = round(time.monotonic() - STARTED, 1)
        self.save_evidence()
        if not passed:
            raise AssertionError(line)
        log(f"{line}; evidence: {self.root}/evidence.json")

    def stages(self) -> list[Callable[[], None]]:
        return [
            self.test_reference_commit_resolution,
            self.test_builds_name_their_commits,
            *self.leg_stages(),
            self.test_verdicts,
        ]


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def main() -> int:
    """Run every stage while holding the worktree-root lock; see ``run_manual_gate``.

    The model selection is parsed first: a refused value returns 2 before the lock is taken, after
    the reason and a ``REFUSED:`` line on standard error. The closing ``PASS:``/``FAIL:`` line
    carries the selection (``closing_target``) when it excludes a leg.
    """
    value = os.environ.get(MODELS_VARIABLE)
    try:
        models = parse_model_selection(value)
    except SelectionError as error:
        print(error, file=sys.stderr)
        print(refusal_line(value), file=sys.stderr)
        return 2
    with worktree_root_lock():
        stages = ReferenceIdentity(models, value).stages()
        return run_manual_gate(stages, "Reference identity", LOG_PATH, closing_target(models))


if __name__ == "__main__":
    sys.exit(main())
