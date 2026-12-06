"""Rescoring the stored runs under another fit definition, with no new Mimic run.

``mimic-bench.py rescore --spec S --fit F2 --emulator ID [--n N] [--seed N] [--substeps N]``
(:func:`rescore_command`) answers the benchmark's question again for a second fit definition F2
without running the model: it recomputes the non-implausible region of F2 on the emulator
(:func:`mimic_bench.region.region`, in memory: nothing is written under ``regions/``, where a
written region is never replaced), then scores every stored run compatible with F2 by F2's score
(:func:`mimic_bench.scoring.score`, under the zero-count rule), chooses the best real candidate
and labels it by F2's consistency rule (:func:`mimic_bench.scoring.consistency`).

Compatibility (:func:`incompatibility`). A stored run is a candidate when every field of its run key
but the searched parameters' values is what the spec gives now, read from the run's record
(``key_fields``) and checked in this order, the first difference naming the run's reason:

* the model and simulation (:data:`OTHER_MODEL`);
* the box, its first and last tree file (:data:`OTHER_BOX`);
* the SubSteps value, the one ``--substeps`` gives, resolved as the region resolves it
  (:func:`mimic_bench.sensitivity.resolve_substeps`: the template's value by default)
  (:data:`OTHER_SUBSTEPS`);
* the executable's SHA-256 and ``inputs_sha256`` (the tree files and scale factors), as the run
  command would hash them now (:func:`mimic_bench.store_inputs.prepare_inputs`)
  (:data:`OTHER_EXECUTABLE`, :data:`OTHER_INPUTS`);
* the run-time inputs its latest attempt records, when it records them, as the run command reads
  them now (:func:`mimic_bench.store_inputs.changed_run_inputs`; the changed roles in the detail; a
  run that records none is not checked) (:data:`OTHER_RUN_INPUTS`);
* every run-file parameter that is not searched (the switches among them) equal, as text, to the
  template's (:data:`OTHER_HELD_FIXED`, the parameters named in the detail);
* the searched parameters written as the store writes them (``repr`` of a float), and the whole
  run file the spec builds for those values (its SHA-256: the module pipeline, the snapshot list
  and every other key) and the run key it gives equal to the run's (:data:`OTHER_SEARCHED_TEXT`,
  :data:`OTHER_RUN_FILE`, :data:`OTHER_KEY`);
* then, for a run whose key fields all agree, its columns of F2's statistics are read through
  :func:`mimic_bench.training.run_columns` under the spec's reducer-set identity: a run it refuses
  (its latest attempt did not pass Mimic's checks, it has no reduction under the identity, or a
  column transform cannot read its stored reduction) is caught on its own and counted under the
  refusal's text, the run key replaced by ``<key>``, so one bad stored run never stops the scan.

A run directory without a readable record is counted under :data:`NO_RECORD` and one whose record
has no key fields under :data:`NO_KEY_FIELDS`. Each incompatible run is counted once, under its
first reason.

The best candidate is the lowest score among the candidates (the first in key order on a tie); a
candidate with a masked column without a value scores ``+inf`` and is never chosen when another
has a finite score; with no finite score there is no best. It is labelled by F2's consistency rule
on its real values. Rescoring starts no Mimic run: the number of stored runs (run directories
holding ``record.json``) is counted when the command starts and again when it has scanned them,
and both are recorded; if they differ (another command stored a run in between) nothing is written
and the command stops (:class:`RescoreStopped`, exit 2).

Lock sequence: the store lock is held while the emulator, its training data and the inputs are
read and the runs counted; it is released while the region is computed; it is taken again to scan
the runs, count them, and write the file.

The output, ``<store>/rescores/<F2 id>/rescore.json`` (:func:`rescore_path`), records everything
it rests on: the spec file's SHA-256, F2's file, SHA-256 and identity, the emulator and its
training identity, the region's settings (``n``, ``seed``, SubSteps, the inert coordinate), what
the runs were judged compatible with (the executable's SHA-256, ``inputs_sha256``, the box, the
reducer-set identity) and the scoring code's SHA-256, the store's run count before and after, the
region's volume, columns, ranges and best attainable point, every candidate with its score, the
incompatible runs by reason, and the best candidate with its score breakdown and label. Its path
is fixed by F2's identity and its content legitimately changes as the store gains runs, so a
rerun replaces it. ``rescores/`` is outside the store's manifest (which covers ``runs/`` and
``designs/``); the file records the SHA-256 of the spec and fit-definition files.

The emulator's validation is stated and gated, holding the store lock, before any region is
computed or run scanned (:func:`mimic_bench.validation.emulator_gate`): a fit that declares a
validation criterion refuses an emulator with no passing record under it or any failed one unless
``--allow-unvalidated``, and ``rescore.json`` records the result under ``validation``.

Exit status: 0 when ``rescore.json`` is written (no candidate and an empty region included); 1 for
a refused input (an invalid spec or fit definition, a store that does not exist, an unknown or
altered emulator, training data whose identity is not the emulator's, ``--substeps`` refused, the
region's settings out of range, a locked store); 2 for an error (a missing executable or unreadable
inputs, the run count changed during the rescore).

Usage:
    status = rescore_command(spec_path, repo_root, fit2_path, emulator_id, n=4096, seed=0)
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping

import numpy as np
import scipy
from mimic_bench.calibration_spec import CalibrationSpec, load_calibration_spec
from mimic_bench.extensions import ExtensionError
from mimic_bench.fit_definition import FitDefinition, load_fit_definition
from mimic_bench.multi_emulator import load_emulator
from mimic_bench.provenance import sha256_bytes
from mimic_bench.reduction import reducer_set_identity
from mimic_bench.region import (
    DEFAULT_INERT,
    DEFAULT_N,
    NEAREST_RUN_NOTE,
    Region,
    check_settings,
    emulator_training,
    region,
)
from mimic_bench.runfile import PARAMETERS_PATH, RunFileError, get_path
from mimic_bench.scoring import (
    Consistency,
    Score,
    consistency,
    score,
    scoring_code_sha256,
)
from mimic_bench.sensitivity import resolve_substeps
from mimic_bench.store import KEY_DIFFERS, RECORD, differing_key_fields, read_record, run_key
from mimic_bench.store_files import RUNS, StoreLock, _write_atomic
from mimic_bench.store_inputs import (
    INPUTS_HASH_CACHE,
    StoreInputs,
    changed_run_inputs,
    describe_run_inputs,
    prepare_inputs,
)
from mimic_bench.training import RunColumns, TrainingError, run_columns
from mimic_bench.validation import emulator_gate

FORMAT_VERSION = 1
"""The version of ``rescore.json``'s layout."""

RESCORES = "rescores"
RESCORE_JSON = "rescore.json"

NO_RECORD = "no readable record"
NO_KEY_FIELDS = "no key fields recorded"
OTHER_MODEL = "another model or simulation"
OTHER_BOX = "another box"
OTHER_SUBSTEPS = "another SubSteps"
OTHER_EXECUTABLE = "another executable"
OTHER_INPUTS = "another inputs_sha256"
OTHER_RUN_INPUTS = "other run-time inputs"
OTHER_HELD_FIXED = "another held-fixed run-file value"
OTHER_SEARCHED_TEXT = "searched values not written as the store writes them"
OTHER_RUN_FILE = "another run file"
OTHER_KEY = "another run key"
"""The reasons a stored run is not a candidate before its columns are read, in the order they are
checked (see the module docstring)."""

MANIFEST_NOTE = (
    "rescores/ is outside the store's manifest (runs/ and designs/); this file records the "
    "SHA-256 of the spec and fit-definition files; a rerun replaces it"
)


class RescoreError(ValueError):
    """A rescore that cannot be made as asked: a store that does not exist. A refused input
    (exit 1)."""


class RescoreStopped(RuntimeError):
    """The store's run count changed while the rescore scanned it (another command stored a run):
    nothing is written (exit 2)."""


@dataclass(frozen=True)
class Candidate:
    """A stored run compatible with the fit definition, scored.

    Attributes:
        key: The run key.
        parameters: Its searched parameters' values, as its record holds them.
        score: Its score under the fit definition.
    """

    key: str
    parameters: Mapping[str, float]
    score: Score

    def as_json(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "parameters": dict(self.parameters),
            "score": _number(self.score.total),
            "without_value": [list(column) for column in self.score.missing],
        }


@dataclass(frozen=True)
class Incompatible:
    """A stored run that is not a candidate.

    Attributes:
        key: The run's directory name.
        reason: Its reason (one of the module's constants, or a reader's refusal).
        detail: What differed, or None.
    """

    key: str
    reason: str
    detail: str | None = None

    def as_json(self) -> dict[str, Any]:
        return {"key": self.key, "reason": self.reason, "detail": self.detail}


@dataclass(frozen=True)
class Scan:
    """What :func:`scan_runs` returns.

    Attributes:
        candidates: The compatible runs, scored, in key order.
        incompatible: The others, in key order.
        runs: How many stored runs were scanned.
    """

    candidates: tuple[Candidate, ...]
    incompatible: tuple[Incompatible, ...]
    runs: int

    def counts(self) -> dict[str, int]:
        """The incompatible runs' count by reason, sorted by reason."""
        counts: dict[str, int] = {}
        for entry in self.incompatible:
            counts[entry.reason] = counts.get(entry.reason, 0) + 1
        return dict(sorted(counts.items()))

    @property
    def best(self) -> Candidate | None:
        """The candidate with the lowest finite score (the first in key order on a tie), or
        None when no candidate has a finite score."""
        scored = [c for c in self.candidates if math.isfinite(c.score.total)]
        return min(scored, key=lambda c: c.score.total) if scored else None


def _number(value: float) -> float | None:
    """A float for JSON: None for NaN or an infinity."""
    return float(value) if math.isfinite(value) else None


def stored_run_keys(store: Path) -> list[str]:
    """The names of the run directories holding ``record.json``, sorted: the stored runs."""
    directory = Path(store) / RUNS
    if not directory.is_dir():
        return []
    return sorted(path.name for path in directory.iterdir() if (path / RECORD).is_file())


@dataclass(frozen=True)
class Expected:
    """What a compatible run's key fields hold but for the searched parameters.

    Attributes:
        model, simulation: The spec's.
        first_file, last_file: The spec's box.
        substeps: The SubSteps value (resolved).
        executable_sha256, inputs_sha256: As the run command would hash them now.
        run_inputs: The run-time inputs, as the run command would hash them now
            (:attr:`~mimic_bench.store_inputs.StoreInputs.run_inputs`).
        held: Every run-file parameter that is not searched, with the template's text.
        searched: The searched parameters' names.
        template: The template, as the run command reads it.
        substeps_argument: What the run file is built with (None for a spec without
            ``substeps``, whose run files keep the template's).
    """

    model: str
    simulation: str
    first_file: int
    last_file: int
    substeps: int
    executable_sha256: str
    inputs_sha256: str
    run_inputs: Mapping[str, str]
    held: Mapping[str, Any]
    searched: tuple[str, ...]
    template: Mapping[str, Any]
    substeps_argument: int | None


def expected_fields(spec: CalibrationSpec, inputs: StoreInputs, substeps: int) -> Expected:
    """:class:`Expected` from the spec, the inputs
    :func:`~mimic_bench.store_inputs.prepare_inputs` read and the resolved SubSteps value."""
    searched = tuple(parameter.name for parameter in spec.parameters.searched)
    parameters = get_path(inputs.template, PARAMETERS_PATH)
    held = {str(name): value for name, value in parameters.items() if name not in searched}
    return Expected(
        model=spec.model,
        simulation=spec.simulation,
        first_file=spec.box.first_file,
        last_file=spec.box.last_file,
        substeps=int(substeps),
        executable_sha256=inputs.executable_sha256,
        inputs_sha256=inputs.inputs_sha256,
        run_inputs=dict(inputs.run_inputs),
        held=held,
        searched=searched,
        template=inputs.template,
        substeps_argument=None if spec.substeps is None else int(substeps),
    )


def _searched_values(
    fields: Mapping[str, Any], expected: Expected
) -> tuple[dict[str, float] | None, str | None]:
    """The searched parameters' values of a run's key fields, or None and why not."""
    parameters = fields.get("parameters")
    values = {}
    for name in expected.searched:
        text = parameters.get(name)
        try:
            value = float(text)
        except (TypeError, ValueError):
            return None, f"{name} {text!r}"
        if not isinstance(text, str) or repr(value) != text:
            return None, f"{name} {text!r}"
        values[name] = value
    return values, None


def incompatibility(
    spec: CalibrationSpec, expected: Expected, key: str, record: Mapping[str, Any] | None
) -> tuple[Incompatible | None, dict[str, float] | None]:
    """Why a stored run is not compatible with ``expected`` (see the module docstring), or
    ``(None, its searched parameters' values)`` when its key fields all agree."""
    if record is None:
        return Incompatible(key, NO_RECORD), None
    fields = record.get("key_fields")
    if not isinstance(fields, dict) or not isinstance(fields.get("parameters"), dict):
        return Incompatible(key, NO_KEY_FIELDS), None
    checks = (
        (
            OTHER_MODEL,
            (fields.get("model"), fields.get("simulation")),
            (expected.model, expected.simulation),
        ),
        (
            OTHER_BOX,
            (fields.get("first_file"), fields.get("last_file")),
            (expected.first_file, expected.last_file),
        ),
        (OTHER_SUBSTEPS, fields.get("substeps"), expected.substeps),
        (OTHER_EXECUTABLE, fields.get("executable_sha256"), expected.executable_sha256),
        (OTHER_INPUTS, fields.get("inputs_sha256"), expected.inputs_sha256),
    )
    for reason, found, wanted in checks:
        if found != wanted:
            return Incompatible(key, reason, f"{found!r}, not {wanted!r}"), None
    changes = changed_run_inputs(record, expected.run_inputs)
    if changes:
        return Incompatible(key, OTHER_RUN_INPUTS, describe_run_inputs(changes)), None
    parameters = fields["parameters"]
    held = [
        name
        for name in sorted(set(parameters) | set(expected.held))
        if name not in expected.searched and parameters.get(name) != expected.held.get(name)
    ]
    if held:
        detail = ", ".join(
            f"{name} {parameters.get(name)!r}, not {expected.held.get(name)!r}" for name in held
        )
        return Incompatible(key, OTHER_HELD_FIXED, detail), None
    values, why = _searched_values(fields, expected)
    if values is None:
        return Incompatible(key, OTHER_SEARCHED_TEXT, why), None
    try:
        differing = differing_key_fields(
            spec,
            expected.template,
            values,
            expected.substeps_argument,
            key,
            fields,
            executable_sha256=expected.executable_sha256,
            inputs_sha256=expected.inputs_sha256,
        )
    except RunFileError as exc:
        return Incompatible(key, OTHER_RUN_FILE, str(exc)), None
    if differing == [KEY_DIFFERS]:
        return Incompatible(key, OTHER_KEY, f"its fields give {run_key(fields)}"), None
    if differing:
        return Incompatible(key, OTHER_RUN_FILE, f"differs in {', '.join(differing)}"), None
    return None, values


def scan_runs(
    spec: CalibrationSpec,
    store: Path,
    fit: FitDefinition,
    expected: Expected,
    reducer_identity: str,
) -> Scan:
    """Every stored run, judged compatible with ``expected`` and, when it is, scored under
    ``fit`` (the caller holds the store lock). A run :func:`~mimic_bench.training.run_columns`
    refuses (a :class:`~mimic_bench.training.TrainingError`, or an
    :class:`~mimic_bench.extensions.ExtensionError` when a column transform cannot read its stored
    reduction) is counted under the refusal's text, the key replaced by ``<key>``; the scan goes
    on.

    Raises:
        BenchmarkError: If ``fit`` is a check definition (never an objective).
        TrainingError: If ``fit`` has no masked column.
    """
    statistics = [statistic.name for statistic in fit.statistics]
    candidates: list[Candidate] = []
    incompatible: list[Incompatible] = []
    keys = stored_run_keys(store)
    for key in keys:
        refused, values = incompatibility(spec, expected, key, read_record(store, key))
        if refused is not None:
            incompatible.append(refused)
            continue
        try:
            columns: RunColumns = run_columns(
                spec, store, key, statistics, reducer_identity=reducer_identity
            )
        except (TrainingError, ExtensionError) as exc:
            reason = str(exc).replace(f"run {key}: ", "").replace(key, "<key>")
            incompatible.append(Incompatible(key, reason))
            continue
        candidates.append(Candidate(key, values, score(fit, columns)))
    return Scan(tuple(candidates), tuple(incompatible), len(keys))


def rescore_path(store: Path, fit_identity: str) -> Path:
    """``<store>/rescores/<fit id>/rescore.json``."""
    return Path(store) / RESCORES / fit_identity / RESCORE_JSON


def _region_json(result: Region) -> dict[str, Any]:
    names = result.names
    columns = result.columns
    return {
        "settings": result.settings(),
        "settings_sha256_12": result.settings_hash(),
        "conditioned": dict(result.conditioned),
        "noise_approximation": NEAREST_RUN_NOTE,
        "masked_columns": columns.as_json(),
        "volume": {
            "fraction": result.fraction,
            "non_implausible": result.count,
            "sample": result.n,
            "interval": list(result.interval),
        },
        "empty": result.ranges is None,
        "ranges": None if result.ranges is None else [r.as_json() for r in result.ranges],
        "shipped": result.shipped.as_json(names, columns),
        "best_attainable": (
            None
            if result.best is None
            else {
                **result.best.as_json(names, columns),
                "rule_of_three_upper_bound": result.rule_of_three,
            }
        ),
    }


def rescore_document(
    spec: CalibrationSpec,
    fit: FitDefinition,
    emulator: Any,
    training_identity: str,
    validation: Mapping[str, Any],
    result: Region,
    expected: Expected,
    reducer_identity: str,
    scan: Scan,
    runs_before: int,
    runs_after: int,
    best_consistency: Consistency | None,
) -> dict[str, Any]:
    """``rescore.json``'s content (see the module docstring); ``validation`` is the emulator
    gate's result (:func:`mimic_bench.validation.emulator_gate`)."""
    best = scan.best
    return {
        "format_version": FORMAT_VERSION,
        "spec": {
            "source": str(spec.source),
            "sha256": sha256_bytes(Path(spec.source).read_bytes()),
        },
        "fit_definition": {
            "name": fit.name,
            "source": str(fit.source),
            "sha256": sha256_bytes(Path(fit.source).read_bytes()),
            "identity": fit.identity,
            "implausibility_cut": float(fit.implausibility_cut),
        },
        "emulator": str(emulator.identity),
        "validation": dict(validation),
        "training": {"identity": training_identity},
        "libraries": {"numpy": np.__version__, "scipy": scipy.__version__},
        "region": _region_json(result),
        "compatible_with": {
            "model": expected.model,
            "simulation": expected.simulation,
            "box": [expected.first_file, expected.last_file],
            "substeps": expected.substeps,
            "executable_sha256": expected.executable_sha256,
            "inputs_sha256": expected.inputs_sha256,
            "run_inputs": dict(expected.run_inputs),
            "held_fixed": dict(expected.held),
            "reducer_set_identity": reducer_identity,
        },
        "scoring_code_sha256": scoring_code_sha256(spec, fit),
        "store_runs": {"before": runs_before, "after": runs_after, "scanned": scan.runs},
        "candidates": {
            "count": len(scan.candidates),
            "runs": [candidate.as_json() for candidate in scan.candidates],
        },
        "incompatible": {
            "count": len(scan.incompatible),
            "by_reason": scan.counts(),
            "runs": [entry.as_json() for entry in scan.incompatible],
        },
        "best": (
            None
            if best is None
            else {
                "key": best.key,
                "parameters": dict(best.parameters),
                "score": best.score.total,
                "score_breakdown": best.score.as_json(),
                "consistency": best_consistency.as_json(),
                "label": best_consistency.label,
            }
        ),
        "manifest": MANIFEST_NOTE,
    }


def rescore_command(
    spec_path: Path,
    repo_root: Path,
    fit_path: Path,
    emulator_id: str,
    *,
    n: int = DEFAULT_N,
    seed: int = 0,
    substeps: int | None = None,
    inert: float = DEFAULT_INERT,
    allow_unvalidated: bool = False,
    report: Callable[[str], None] = print,
) -> int:
    """Run ``rescore`` (see the module docstring) and write ``rescore.json``, replacing an earlier
    one of the same fit definition.

    Returns:
        0 when ``rescore.json`` is written.

    Raises:
        CalibrationSpecError, MetadataError, ExtensionError: If the spec is refused.
        FitDefinitionError: If the fit definition is refused.
        RescoreError: If the store does not exist.
        RegionError: If the region's settings are out of range, the emulator records no training,
            or its training data's identity is not the recorded one.
        EmulatorError: If the emulator is unknown or fails verification.
        ValidationError: If the fit declares a validation criterion and the emulator has no
            passing record or a failed one under it, and ``allow_unvalidated`` is not given, or a
            record is refused (before any region is computed).
        SensitivityError: If the emulator is of another reducer set or inputs, or SubSteps is
            refused.
        TrainingError: If the fit definition has no masked column, or the training sets cannot be
            read.
        StoreLockedError: If the store is locked.
        StoreError: If the executable is missing or an input cannot be read.
        RescoreStopped: If the store's run count changed during the rescore.
    """
    check_settings(n, seed, inert)
    spec = load_calibration_spec(Path(spec_path), Path(repo_root))
    fit = load_fit_definition(Path(fit_path), spec)
    store = spec.store
    if not store.is_dir():
        raise RescoreError(f"{store}: the spec's run store does not exist")
    with StoreLock(store):
        emulator = load_emulator(store, emulator_id)
        gate = emulator_gate(
            store, emulator_id, fit, allow_unvalidated=allow_unvalidated, report=report
        )
        training = emulator_training(spec, store, emulator)
        inputs = prepare_inputs(spec, store / INPUTS_HASH_CACHE)
        identity = reducer_set_identity(spec, inputs.helpers)
        runs_before = len(stored_run_keys(store))
    value, _ = resolve_substeps(spec, emulator, substeps)
    expected = expected_fields(spec, inputs, value)
    report(
        f"rescore under fit definition {fit.name!r} ({fit.identity[:12]}) on emulator "
        f"{emulator.identity}: region n = {n}, seed {seed}, SubSteps {value}, inert {inert:g}"
    )
    result = region(emulator, training, fit, n, seed, substeps, inert)
    path = rescore_path(store, fit.identity)
    with StoreLock(store):
        scan = scan_runs(spec, store, fit, expected, identity)
        runs_after = len(stored_run_keys(store))
        if runs_after != runs_before:
            raise RescoreStopped(
                f"the store held {runs_before} runs when the rescore started and {runs_after} "
                "when it had scanned them (another command stored runs meanwhile); nothing is "
                "written: rescore again"
            )
        best = scan.best
        best_consistency = None
        if best is not None:
            columns = run_columns(
                spec, store, best.key, [s.name for s in fit.statistics], reducer_identity=identity
            )
            best_consistency = consistency(fit, columns)
        document = rescore_document(
            spec,
            fit,
            emulator,
            training.identity,
            gate,
            result,
            expected,
            identity,
            scan,
            runs_before,
            runs_after,
            best_consistency,
        )
        data = (json.dumps(document, indent=2, allow_nan=False) + "\n").encode("utf-8")
        path.parent.mkdir(parents=True, exist_ok=True)
        _write_atomic(path, data)
    _report(report, result, scan, best_consistency, runs_before, runs_after, path)
    return 0


def _report(
    report: Callable[[str], None],
    result: Region,
    scan: Scan,
    best_consistency: Consistency | None,
    runs_before: int,
    runs_after: int,
    path: Path,
) -> None:
    """Print the rescore's outcome."""
    columns = result.columns
    low, high = result.interval
    report(
        f"region: volume fraction {result.fraction:.4g} ({result.count} of {result.n}; 95% "
        f"interval [{low:.4g}, {high:.4g}]); masked columns: declared {columns.declared}, "
        f"emulated {columns.emulated}, usable {columns.usable}"
    )
    report(
        f"stored runs: {runs_before} before, {runs_after} after (no run started); "
        f"{len(scan.candidates)} candidates, {len(scan.incompatible)} incompatible"
    )
    for reason, count in scan.counts().items():
        report(f"  incompatible: {count} {reason}")
    best = scan.best
    if best is None:
        report("best: no candidate has a finite score")
    else:
        report(
            f"best: run {best.key}, score {best.score.total:.6g}, {best_consistency.label} "
            f"(second-largest I {best_consistency.second:.4g}, cut {best_consistency.cut:g})"
        )
    report(f"wrote {path}")
