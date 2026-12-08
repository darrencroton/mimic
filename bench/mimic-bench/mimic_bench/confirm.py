"""The confirmation of a benchmark's best point on another box, and the ``confirm`` command.

The command re-runs a benchmark's best point on another box of tree files (the whole Millennium box,
0-511, say) and compares it with the same point's run on the spec's box.

The point is the one ``benchmark.json`` records (:func:`read_benchmark_best`): a one-row proposed
set ``cf-<h>`` (:func:`confirm_set_name`; ``<h>`` is :func:`confirm_hash`) built from its recorded
unit coordinates at the benchmark's SubSteps (:func:`confirm_design`). Its physical values are the
benchmark run's bit for bit, and on the spec's box its run key is the benchmark's best key; both are
checked, holding the store lock, before anything is stored. On the declared box the run has its own
key (the box is in the key) and its own reducer-set identity (the volume is in it). The set is
stored, the lock released and taken again to run it (safe: a stored proposed set is immutable and
the run re-resolves it through the digest-checking resolver). A stored run is reused, and a key
whose latest attempt failed is run again as a new attempt (``retry_failed``; the ``run`` command
cannot retry it, since its spec has the spec's own box).

The comparison rule (:data:`CONFIRM_NOTE`, version :data:`CONFIRM_RULE_VERSION`, part of ``<h>`` so
another rule version is another file) takes every column of every statistic of the two runs under
the zero-count rule (:mod:`mimic_bench.scoring`) and gives the difference ``y_box - y_spec_box`` in
three units (:func:`compare_runs`). A column floored in either run is listed but left out of its
statistic's summary, and each run is scored under the fit with the benchmark's own score.

``<store>/benchmarks/<benchmark directory>/confirm-<h>.json`` holds the spec and benchmark files
with their SHA-256, the two boxes, both runs' keys, reducer-set identities, executable and inputs,
the scoring code's SHA-256 and every column. It is never replaced: a rerun whose content equals it
but for the path fields (:data:`CONFIRM_PATH_FIELDS`) writes nothing, and other content is refused
after the run, which stays stored and is reused.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from mimic_bench.benchmark_base import (
    BENCHMARK_JSON,
    FORMAT_VERSION,
    BenchmarkError,
    BenchmarkInterrupted,
    BenchmarkStopped,
    benchmark_directory,
    differences,
    file_sha256,
    number,
    read_benchmark_file,
    read_bytes,
    unit_bound,
)
from mimic_bench.calibration_spec import CalibrationSpec, load_calibration_spec, with_box
from mimic_bench.component_contracts import canonical_json
from mimic_bench.design import MAPPINGS, SobolDesign, proposed_design, resolve_mapping
from mimic_bench.extensions import ExtensionError
from mimic_bench.fit_definition import FitDefinition, load_fit_definition
from mimic_bench.provenance import sha256_bytes
from mimic_bench.reduction import reducer_set_identity
from mimic_bench.scoring import RunValue, Score, run_value, score
from mimic_bench.searches import check_region_substeps, drawn_substeps, row_substeps
from mimic_bench.store import (
    EXIT_OK,
    RUN_TIMEOUT_S,
    RoundSet,
    check_run_arguments,
    plan_runs,
    read_record,
    run_round,
)
from mimic_bench.store_designs import SET_NAME_PATTERN, recorded_mapping, store_proposed_set
from mimic_bench.store_files import RUNS, StoreLock, StoreLockedError, write_atomic
from mimic_bench.store_inputs import (
    INPUTS_HASH_CACHE,
    StoreInputs,
    changed_run_inputs,
    compare_run_inputs,
    describe_run_inputs,
    prepare_inputs,
)
from mimic_bench.training import VARIANCE_FLOOR, RunColumns, TrainingError, code_sha256, run_columns

CONFIRM_PREFIX = "cf"
"""The prefix of a confirmation's one-row proposed set."""

CONFIRM_JSON_PREFIX = "confirm-"
"""``<store>/benchmarks/<the benchmark's directory>/confirm-<h>.json``."""

CONFIRM_INERT_SEED = 0
"""The seed of the one-row set's inert coordinate (it reaches no run file, so no run key)."""

FIT_IDENTITY_PATTERN = re.compile(r"[0-9a-f]{64}")
SETTINGS_HASH_PATTERN = re.compile(r"[0-9a-f]{12}")

CONFIRM_RULE_VERSION = 2
"""The version of the comparison rule, hashed into the confirmation's name and recorded."""

CONFIRM_NOTE = (
    "per column of every statistic: each run's value and noise variance from its column transform "
    f"under the zero-count rule (a column without a run value takes its count-floored value when "
    f"its transform gives one; the variance floored at {VARIANCE_FLOOR:g} as in training), and "
    "the difference y_box - y_spec_box in the column's output units (difference), in units of "
    "the larger noise sigma sqrt(max(V_spec_box, V_box)) (difference_sigma) and in units of the "
    "fit's observational sigma (difference_obs_sigma, null for a column the fit does not mask or "
    "whose sigma is 0), each null when either run has no value; a column floored in either run is "
    "listed but left out of its statistic's summary (compared, largest); scores: each run's "
    "score under the fit (the benchmark's own rule)"
)

CONFIRM_MANIFEST_NOTE = (
    "benchmarks/ is outside the store's manifest (runs/ and designs/); this file records the "
    "SHA-256 of the spec and benchmark files"
)

CONFIRM_PATH_FIELDS = (("spec", "source"), ("benchmark", "file"))
"""The fields of a confirmation file that spell a file's path (compared without them)."""


@dataclass(frozen=True)
class BenchmarkBest:
    """The best point a ``benchmark.json`` records, as ``confirm`` reads it: the file and its
    SHA-256, the best run's ``key`` on the spec's box, its searched parameters' ``unit``
    coordinates in the spec's order and their ``physical`` values as recorded, the ``substeps`` the
    benchmark ran at, the benchmark's ``directory`` and ``set_name``, the design set the best run is
    a row of (``best.set``), whose recorded design mapping gave ``physical`` and ``key``, and
    ``fit_source``, the fit definition file it records (``fit_definition.source``: relative to the
    store when inside it), or None when it records none."""

    path: Path
    sha256: str
    key: str
    unit: tuple[float, ...]
    physical: tuple[float, ...]
    substeps: int
    directory: Path
    set_name: str
    fit_source: str | None


def _physical_value(value: Any, where: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise BenchmarkError(f"{where}: {value!r} is not a finite parameter value")
    return float(value)


def read_benchmark_best(path: Path, spec: CalibrationSpec) -> BenchmarkBest:
    """The best point of a ``benchmark.json`` of ``spec``'s file, held in the spec's store.

    Raises:
        BenchmarkError: If the file is refused by :func:`read_benchmark_file`, records no unit
            coordinate in [0, 1], finite physical value or positive SubSteps for each, no best
            set name (``best.set``) a design set may have, names no benchmark directory (its fit
            identity and settings hash), or is not the ``benchmark.json`` the spec's store holds
            in that directory: the same file under any spelling
            (:meth:`pathlib.Path.samefile`) with the same bytes, so a copy elsewhere is refused.
    """
    path = Path(path)
    document, data = read_benchmark_file(path, spec)
    key, digest = document["best"]["key"], sha256_bytes(data)
    names = [parameter.name for parameter in spec.parameters.searched]
    best = document["best"]
    unit, physical = best.get("unit"), best.get("physical")
    if not isinstance(unit, dict) or not isinstance(physical, dict):
        raise BenchmarkError(f"{path}: the best point records no unit and physical values")
    if sorted(unit) != sorted(names) or sorted(physical) != sorted(names):
        raise BenchmarkError(f"{path}: the best point does not give every searched parameter")
    units = tuple(unit_bound(unit[name], f"{path}: best unit {name}") for name in names)
    values = tuple(_physical_value(physical[name], f"{path}: best {name}") for name in names)
    substeps = document.get("substeps")
    if isinstance(substeps, bool) or not isinstance(substeps, int) or substeps < 1:
        raise BenchmarkError(f"{path}: SubSteps {substeps!r} is not a positive integer")
    set_name = best.get("set")
    if not isinstance(set_name, str) or SET_NAME_PATTERN.fullmatch(set_name) is None:
        raise BenchmarkError(f"{path}: best.set {set_name!r} is not a design set's name")
    fit = document.get("fit_definition")
    settings = document.get("settings")
    fit_identity = fit.get("identity") if isinstance(fit, dict) else None
    digest12 = settings.get("settings_sha256_12") if isinstance(settings, dict) else None
    if not (
        isinstance(fit_identity, str)
        and FIT_IDENTITY_PATTERN.fullmatch(fit_identity)
        and isinstance(digest12, str)
        and SETTINGS_HASH_PATTERN.fullmatch(digest12)
    ):
        raise BenchmarkError(f"{path}: records no fit identity and settings hash")
    directory = benchmark_directory(spec.store, fit_identity, digest12)
    held = directory / BENCHMARK_JSON
    try:
        same_file = held.is_file() and path.samefile(held)
    except OSError:
        same_file = False
    if not same_file or file_sha256(held) != digest:
        raise BenchmarkError(
            f"{path}: not the benchmark.json the spec's store holds at {held} (a confirmation "
            "is written beside the store's own benchmark)"
        )
    source = fit.get("source")
    source = source if isinstance(source, str) else None
    return BenchmarkBest(
        path, digest, key, units, values, int(substeps), directory, set_name, source
    )


def confirm_hash(benchmark_sha256: str, first_file: int, last_file: int) -> str:
    """The first 12 hex digits of the SHA-256 of the canonical JSON of ``{"benchmark_sha256": ...,
    "box": [first, last], "rule": CONFIRM_RULE_VERSION}``."""
    document = {
        "benchmark_sha256": benchmark_sha256,
        "box": [int(first_file), int(last_file)],
        "rule": CONFIRM_RULE_VERSION,
    }
    return hashlib.sha256(canonical_json(document).encode("utf-8")).hexdigest()[:12]


def confirm_set_name(hash12: str) -> str:
    """``cf-<h>``."""
    return f"{CONFIRM_PREFIX}-{hash12}"


def confirm_design(spec: CalibrationSpec, best: BenchmarkBest, set_name: str) -> SobolDesign:
    """The one-row proposed set of the benchmark's best point: its recorded unit coordinates, the
    drawn SubSteps coordinate that maps back to the benchmark's SubSteps, and the inert coordinate
    drawn by :data:`CONFIRM_INERT_SEED`. The design mapping depends on the spec's parameters, not
    its box, so the row's physical values are the benchmark run's.

    The mapping is the one the best set records
    (:func:`~mimic_bench.store_designs.recorded_mapping`). When the store holds none of the best
    set's design files, it is a mapping whose row reproduces the recorded physical values exactly:
    the mapping of the confirmation set already stored as ``set_name`` when it is among them, else
    the first. When none reproduces them it is :data:`~mimic_bench.design.MAPPING_VERSION`, and the
    check below refuses.

    Raises:
        BenchmarkError: If a physical value or the SubSteps value is not the one the benchmark
            records, bit for bit (the spec's ranges or scales changed since the benchmark).
        SobolDesignError: As :func:`mimic_bench.design.proposed_design`, or if the best set records
            an unknown mapping.
    """
    names = [parameter.name for parameter in spec.parameters.searched]

    def design_under(mapping: int) -> SobolDesign:
        point = [*best.unit, *drawn_substeps(spec, best.substeps, mapping)]
        return proposed_design(spec, set_name, [point], CONFIRM_INERT_SEED, mapping)

    def reproduces(design: SobolDesign) -> bool:
        [row] = design.rows
        return tuple(float(row.value(name)) for name in names) == best.physical

    mapping = recorded_mapping(spec.store, best.set_name)
    if mapping is None:  # the best set's design files are absent
        found = [m for m in MAPPINGS if reproduces(design_under(m))]
        stored = recorded_mapping(spec.store, set_name)  # an earlier confirmation's own set
        mapping = stored if stored in found else found[0] if found else resolve_mapping(None)
    design = design_under(mapping)
    [row] = design.rows
    for name, recorded in zip(names, best.physical, strict=True):
        mapped = float(row.value(name))
        if mapped != recorded:
            raise BenchmarkError(
                f"{best.path}: {name}'s unit coordinate maps to {mapped!r} now, not the recorded "
                f"{recorded!r} (the spec's ranges or scales changed since the benchmark)"
            )
    found = row_substeps(spec, row)
    if found is not None and found != best.substeps:
        raise BenchmarkError(
            f"{best.path}: the row runs at SubSteps {found}, not the benchmark's {best.substeps}"
        )
    return design


@dataclass(frozen=True)
class ComparedColumn:
    """One column of a confirmation: the same point on the spec's box and on the declared box, each
    run's value under the zero-count rule (:class:`RunValue`).

    Attributes:
        larger_sigma: ``sqrt(max(V_spec_box, V_box))``.
        difference: ``y_box - y_spec_box`` in the column's output units.
        difference_sigma: ``difference / larger_sigma``.
        difference_obs_sigma: ``difference / sigma_obs`` from the fit's ``observed``; NaN for a
            column the fit does not mask, where ``sigma_obs`` is 0.

    Every difference and ``larger_sigma`` is NaN when either run has no value.
    """

    statistic: str
    label: str
    spec_box: RunValue
    box: RunValue
    larger_sigma: float
    difference: float
    difference_sigma: float
    difference_obs_sigma: float

    @property
    def floored(self) -> bool:
        """Whether either run's value is the count-floored one."""
        return self.spec_box.floored or self.box.floored

    def as_json(self) -> dict[str, Any]:
        def run(value: RunValue) -> dict[str, Any]:
            return {
                "y": number(value.y),
                "variance": number(value.variance),
                "floored": value.floored,
            }

        return {
            "statistic": self.statistic,
            "label": self.label,
            "spec_box": run(self.spec_box),
            "box": run(self.box),
            "larger_sigma": number(self.larger_sigma),
            "difference": number(self.difference),
            "difference_sigma": number(self.difference_sigma),
            "difference_obs_sigma": number(self.difference_obs_sigma),
        }


def compare_runs(
    spec_box: RunColumns, box: RunColumns, fit: FitDefinition
) -> tuple[ComparedColumn, ...]:
    """Every column of every statistic of ``spec_box`` (in its order) beside ``box``'s, with the
    difference in the three units of :data:`CONFIRM_NOTE`.

    Raises:
        BenchmarkError: If the two runs do not give the same statistics and columns.
    """
    sigma_obs = {
        (statistic.name, observed.column.label): observed.sigma
        for statistic in fit.statistics
        for observed in statistic.observed
    }
    compared = []
    for name, columns in spec_box.statistics.items():
        other = box.statistics.get(name)
        if other is None or [c.label for c in other] != [c.label for c in columns]:
            raise BenchmarkError(f"statistic {name!r}: the two runs give other columns")
        for index, column in enumerate(columns):
            first = run_value(columns, spec_box.floored.get(name), index)
            second = run_value(other, box.floored.get(name), index)
            sigma = difference = in_sigma = in_obs_sigma = math.nan
            if first.has_value and second.has_value:
                sigma = math.sqrt(max(first.variance, second.variance))
                difference = second.y - first.y
                in_sigma = difference / sigma
                obs = sigma_obs.get((name, column.label), 0.0)
                if math.isfinite(obs) and obs > 0:
                    in_obs_sigma = difference / obs
            compared.append(
                ComparedColumn(
                    name, column.label, first, second, sigma, difference, in_sigma, in_obs_sigma
                )
            )
    return tuple(compared)


def _box_json(spec: CalibrationSpec) -> dict[str, Any]:
    box = spec.box
    return {
        "first_file": box.first_file,
        "last_file": box.last_file,
        "n_files": box.n_files,
        "total_files": box.total_files,
        "volume_mpc3_h3": box.volume,
    }


def confirm_document(
    spec: CalibrationSpec,
    box_spec: CalibrationSpec,
    best: BenchmarkBest,
    set_name: str,
    runs: Mapping[str, Mapping[str, str]],
    scoring_code: str,
    compared: Sequence[ComparedColumn],
    fit: FitDefinition,
    scores: Mapping[str, Score],
) -> dict[str, Any]:
    """``confirm-<h>.json``'s content, deterministic in what the comparison rests on. ``floored``
    in a statistic's summary counts the columns left out of it; the largest difference in each unit
    is taken over the compared ones. ``scores`` holds each run's
    :class:`~mimic_bench.scoring.Score` under ``fit``."""
    names = [parameter.name for parameter in spec.parameters.searched]
    statistics: dict[str, list[ComparedColumn]] = {}
    for column in compared:
        statistics.setdefault(column.statistic, []).append(column)
    summary = []
    for name, columns in statistics.items():
        valued = [c for c in columns if math.isfinite(c.difference) and not c.floored]
        entry: dict[str, Any] = {
            "statistic": name,
            "columns": len(columns),
            "compared": len(valued),
            "floored": sum(1 for c in columns if math.isfinite(c.difference) and c.floored),
        }
        for attribute, largest_key, column_key in (
            ("difference_sigma", "largest_abs_difference_sigma", "largest_column"),
            ("difference", "largest_abs_difference", "largest_difference_column"),
            (
                "difference_obs_sigma",
                "largest_abs_difference_obs_sigma",
                "largest_obs_sigma_column",
            ),
        ):
            measured = [c for c in valued if math.isfinite(getattr(c, attribute))]
            largest = max(measured, key=lambda c: abs(getattr(c, attribute)), default=None)
            entry[largest_key] = None if largest is None else abs(getattr(largest, attribute))
            entry[column_key] = None if largest is None else largest.label
        summary.append(entry)
    return {
        "format_version": FORMAT_VERSION,
        "rule_version": CONFIRM_RULE_VERSION,
        "fit": {"name": fit.name, "identity": fit.identity},
        "spec": {"source": str(Path(spec.source).resolve()), "sha256": file_sha256(spec.source)},
        "benchmark": {
            "file": str(best.path.resolve()),
            "sha256": best.sha256,
            "directory": best.directory.name,
        },
        "set": set_name,
        "inert_seed": CONFIRM_INERT_SEED,
        "substeps": best.substeps,
        "searched": names,
        "unit": dict(zip(names, best.unit, strict=True)),
        "physical": dict(zip(names, best.physical, strict=True)),
        "spec_box": _box_json(spec),
        "box": _box_json(box_spec),
        "runs": {name: dict(entry) for name, entry in runs.items()},
        "scoring_code_sha256": scoring_code,
        "rule": CONFIRM_NOTE,
        "scores": {
            run: {
                "total": number(result.total),
                "per_statistic": {k: number(v) for k, v in result.per_statistic().items()},
                "floored": [list(column) for column in result.floored],
            }
            for run, result in scores.items()
        },
        "statistics": summary,
        "columns": [column.as_json() for column in compared],
        "manifest": CONFIRM_MANIFEST_NOTE,
    }


def _confirmation(
    spec: CalibrationSpec,
    box_spec: CalibrationSpec,
    best: BenchmarkBest,
    set_name: str,
    spec_columns: RunColumns,
    box_columns: RunColumns,
    key: str,
    expected: Mapping[str, str],
    inputs: StoreInputs,
    spec_identity: str,
    fit: FitDefinition,
) -> dict[str, Any]:
    """The confirmation's document from the two runs' columns (:func:`compare_runs`,
    :func:`confirm_document`), each run scored under ``fit``.

    Raises:
        BenchmarkError: If the two runs give other columns, or a file cannot be read.
        ValueError: If a value is not JSON-able.
        TrainingError: If a run lacks a statistic the fit scores (a ``ValueError``).
    """
    compared = compare_runs(spec_columns, box_columns, fit)
    runs = {
        "spec_box": {
            "key": best.key,
            "reducer_set_identity": spec_identity,
            "executable_sha256": inputs.executable_sha256,
            "inputs_sha256": inputs.inputs_sha256,
        },
        "box": {"key": key, **expected},
    }
    scoring_code = sha256_bytes(
        canonical_json(code_sha256(spec, list(spec.statistics))).encode("utf-8")
    )
    scores = {"spec_box": score(fit, spec_columns), "box": score(fit, box_columns)}
    return confirm_document(
        spec, box_spec, best, set_name, runs, scoring_code, compared, fit, scores
    )


def _refuse_other_confirmation(path: Path, expected: Mapping[str, str]) -> None:
    """Refuse, before anything is stored or run, a written ``confirm-<h>.json`` whose run was
    planned with another executable, inputs or reducer set than ``expected``: its comparison would
    differ, and a written confirmation is never replaced.

    Raises:
        BenchmarkError: If the file exists and is not a confirmation file (not JSON, not a JSON
            object, or without a ``runs.box`` mapping), or records another value.
    """
    if not path.exists():
        return
    try:
        document = json.loads(read_bytes(path).decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise BenchmarkError(
            f"{path}: exists and is not a confirmation file (not JSON: {exc})"
        ) from exc
    if not isinstance(document, dict):
        raise BenchmarkError(
            f"{path}: exists and is not a confirmation file (not a JSON object but a "
            f"{type(document).__name__})"
        )
    runs = document.get("runs")
    recorded = runs.get("box") if isinstance(runs, dict) else None
    if not isinstance(recorded, dict):
        raise BenchmarkError(f"{path}: exists and is not a confirmation file (no runs.box mapping)")
    differing = [name for name, value in expected.items() if recorded.get(name) != value]
    if differing:
        raise BenchmarkError(
            f"{path} already holds a confirmation whose run was planned with another "
            f"{', '.join(differing)} (a rebuild, changed tree files or a reducer edit); a written "
            "confirmation is never replaced, so move it aside to confirm again; nothing was run"
        )


def confirm_command(
    spec_path: Path,
    repo_root: Path,
    fit_path: Path | None,
    benchmark_file: Path,
    first_file: int,
    last_file: int,
    *,
    timeout_s: float = RUN_TIMEOUT_S,
    report: Callable[[str], None] = print,
) -> int:
    """Re-run the benchmark's best point on the box ``first_file`` to ``last_file`` and compare it,
    column by column, with its run on the spec's box (module docstring). ``fit_path`` is the fit
    definition the benchmark ran under; None takes the file the benchmark records
    (:attr:`BenchmarkBest.fit_source`). Either way its identity must be the benchmark's.

    Returns:
        0 when the confirmation run is verified and reduced and ``confirm-<h>.json`` is written or
        already holds this comparison.

    Raises:
        CalibrationSpecError, MetadataError, ExtensionError: If the spec is refused, or the box
            is not within the simulation's files.
        FitDefinitionError: If the fit definition is refused.
        BenchmarkError: If the store does not exist, the benchmark file is refused
            (:func:`read_benchmark_best`), no ``fit_path`` is given and the benchmark records no
            fit file, the fit's identity is not the benchmark's, the box is
            the spec's own, the spec's design mapping no longer gives the recorded point, the
            spec now plans another key for the point on its own box than the benchmark's best (a
            rebuild, changed tree files or template since the benchmark), the best run's latest
            attempt records run-time inputs other than the current ones
            (:func:`mimic_bench.store_inputs.changed_run_inputs`, naming each changed role; a run
            that records none is not checked), the run-time inputs changed while the two runs'
            inputs were prepared, or ``confirm-<h>.json`` already holds a confirmation whose run
            was planned with another executable, inputs or reducer set (all before any set is
            stored); or, after the run, ``confirm-<h>.json`` already holds a comparison of other
            content (the run stays stored and is reused).
        TrainingError: If the benchmark's best run is not stored, not verified or has no
            reduction under the spec's reducer set (before any set is stored).
        StoreLockedError: If the store is locked before the set is stored.
        StoreError: If ``timeout_s`` is not positive (a usage mistake, checked first, before
            anything is stored), the executable is missing or an input of either box cannot be
            read, or the run command stops on a changed input (``PlannedKeysChanged`` among
            them, raised before the box run when the run-time inputs differ from those read for
            the best run).
        BenchmarkStopped: If, after the set is stored, the store is locked between the steps or
            the run command refuses the set, the run fails, was made under other run-time inputs
            than the best run (a backstop: its key's run directory is then archived by hand), has
            no reduction or cannot be read or compared (a column transform's refusal among them).
        BenchmarkInterrupted: If SIGINT or SIGTERM halted the run.
    """
    check_run_arguments(1, timeout_s, None)  # the run's own check, before anything is stored
    spec = load_calibration_spec(Path(spec_path), Path(repo_root))
    store = spec.store
    if not store.is_dir():
        raise BenchmarkError(f"{store}: the spec's run store does not exist")
    box_spec = with_box(spec, first_file, last_file)
    if (box_spec.box.first_file, box_spec.box.last_file) == (
        spec.box.first_file,
        spec.box.last_file,
    ):
        raise BenchmarkError(
            f"--box {first_file},{last_file} is the spec's own box: the benchmark's run already "
            "is that run"
        )
    best = read_benchmark_best(Path(benchmark_file), spec)
    if fit_path is None:
        if best.fit_source is None:
            raise BenchmarkError(f"{best.path}: fit_definition.source records no file; give --fit")
        fit_path = store / best.fit_source  # an absolute source stays as it is
    fit = load_fit_definition(Path(fit_path), spec)
    recorded = best.directory.name.rsplit("-", 1)[0]  # the benchmark's fit identity
    if fit.identity != recorded:
        raise BenchmarkError(
            f"{fit_path}: the fit definition's identity {fit.identity} is not the benchmark's "
            f"{recorded} ({best.path})"
        )
    check_region_substeps(spec, best.substeps, str(best.path))
    hash12 = confirm_hash(best.sha256, box_spec.box.first_file, box_spec.box.last_file)
    set_name = confirm_set_name(hash12)
    path = best.directory / f"{CONFIRM_JSON_PREFIX}{hash12}.json"
    design = confirm_design(box_spec, best, set_name)
    statistics = [statistic.name for statistic in spec.statistics]
    with StoreLock(store):
        inputs = prepare_inputs(spec, store / INPUTS_HASH_CACHE)
        spec_identity = reducer_set_identity(spec, inputs.helpers)
        [planned] = plan_runs(
            spec, inputs.template, design, inputs.executable_sha256, inputs.inputs_sha256
        )
        if planned.key != best.key:
            raise BenchmarkError(
                f"{best.path}: the best run {best.key} is not the run the spec plans for its point "
                f"on its own box now ({planned.key}): Mimic was rebuilt, or the tree files or the "
                "template changed, since the benchmark"
            )
        changes = changed_run_inputs(read_record(store, best.key), inputs.run_inputs)
        if changes:
            raise BenchmarkError(
                f"{best.path}: the best run {best.key} was made under other run-time inputs "
                f"({describe_run_inputs(changes)}), so it cannot be the confirmation's reference: "
                "restore the file, or benchmark again in a new store"
            )
        spec_columns = run_columns(
            spec, store, best.key, statistics, reducer_identity=spec_identity
        )
        box_inputs = prepare_inputs(box_spec, store / INPUTS_HASH_CACHE)
        # The reference reading first ("recorded"), the box run's later reading second ("now").
        moved = compare_run_inputs(inputs.run_inputs, box_inputs.run_inputs)
        if moved:
            raise BenchmarkError(
                f"{best.path}: the run-time inputs changed while confirm prepared its run "
                f"({describe_run_inputs(moved)}), so the two runs would not share them: run "
                "confirm again"
            )
        expected = {
            "executable_sha256": box_inputs.executable_sha256,
            "inputs_sha256": box_inputs.inputs_sha256,
            "reducer_set_identity": reducer_set_identity(box_spec, box_inputs.helpers),
        }
        _refuse_other_confirmation(path, expected)
    report(
        f"confirm the best run {best.key} of {best.path} (SHA-256 {best.sha256[:12]}) on tree "
        f"files {box_spec.box.first_file}-{box_spec.box.last_file} (the spec's box "
        f"{spec.box.first_file}-{spec.box.last_file}), SubSteps {best.substeps}: set {set_name}"
    )
    provenance = {
        "source": str(best.path),
        "sha256": best.sha256,
        "best_key": best.key,
        "box": [box_spec.box.first_file, box_spec.box.last_file],
        "substeps": best.substeps,
        "inert_seed": CONFIRM_INERT_SEED,
    }
    store_proposed_set(box_spec, set_name, design, provenance, report)
    try:
        result = run_round(
            box_spec,
            [RoundSet(set_name)],
            workers=1,
            timeout_s=timeout_s,
            retry_failed=True,
            # The binary itself too, so a switch between two members of the lineage stops it.
            expected_planned_with={**expected, "binary_sha256": box_inputs.binary_sha256},
            expected_run_inputs=inputs.run_inputs,
            report=report,
        )
    except ValueError as exc:  # a store locked between the steps, or another refusal
        raise BenchmarkStopped(
            f"confirm: set {set_name} is stored but its run was refused: {type(exc).__name__}: "
            f"{exc}"
        ) from exc
    outcome = result.sets[set_name]
    if outcome.interrupted:
        raise BenchmarkInterrupted(f"confirm: interrupted at set {set_name}")
    [(_, key)] = outcome.rows
    if outcome.status != EXIT_OK:
        why = "; ".join(outcome.errors) or (outcome.keys[key].reason or "failed")
        raise BenchmarkStopped(f"confirm: the run {key} of set {set_name} failed: {why}")
    try:
        with StoreLock(store):
            # A backstop: run_round already refuses before any run when the run-time inputs moved.
            moved = changed_run_inputs(read_record(store, key), inputs.run_inputs)
            if moved:
                raise BenchmarkStopped(
                    f"confirm: the run {key} was made under other run-time inputs than the best "
                    f"run {best.key} ({describe_run_inputs(moved)}; a file changed during the "
                    f"command), so no comparison is written: archive {store / RUNS / key} by hand "
                    "(move it out of the store; the run command refuses that key now), restore "
                    "the file, and run confirm again"
                )
            box_columns = run_columns(
                box_spec,
                store,
                key,
                statistics,
                reducer_identity=expected["reducer_set_identity"],
            )
    except (StoreLockedError, TrainingError, ExtensionError) as exc:
        raise BenchmarkStopped(f"confirm: the run {key} cannot be read: {exc}") from exc
    try:
        document = _confirmation(
            spec,
            box_spec,
            best,
            set_name,
            spec_columns,
            box_columns,
            key,
            expected,
            inputs,
            spec_identity,
            fit,
        )
        data = (json.dumps(document, indent=2, allow_nan=False) + "\n").encode("utf-8")
    except ValueError as exc:  # after the run: a stop, never a refused input
        raise BenchmarkStopped(
            f"confirm: the run {key} is stored but its comparison failed: "
            f"{type(exc).__name__}: {exc}"
        ) from exc
    differing: list[str] = []
    written = False
    try:
        with StoreLock(store):
            if path.exists():
                differing = differences(read_bytes(path), document, CONFIRM_PATH_FIELDS)
            else:
                write_atomic(path, data)
                written = True
    except (StoreLockedError, BenchmarkError) as exc:
        raise BenchmarkStopped(f"confirm: {path} not written: {exc}") from exc
    if differing:
        raise BenchmarkError(
            f"{path} already holds a confirmation of other content (it differs in "
            f"{', '.join(differing)}); a written confirmation is never replaced, so move it aside "
            "to keep both (the run is stored and is reused)"
        )
    _report_confirm(report, document, path, written)
    return EXIT_OK


def _total(value: float | None) -> str:
    """A score for printing (``inf`` for the null of a run with a masked column unvalued)."""
    return "inf" if value is None else f"{value:.4g}"


def _report_confirm(report, document: Mapping[str, Any], path: Path, written: bool) -> None:
    """Print the confirmation's outcome."""
    runs = document["runs"]
    report(
        f"run {runs['box']['key']} on tree files {document['box']['first_file']}-"
        f"{document['box']['last_file']} beside {runs['spec_box']['key']} on "
        f"{document['spec_box']['first_file']}-{document['spec_box']['last_file']}"
    )
    for entry in document["statistics"]:
        largest = entry["largest_abs_difference_sigma"]
        text = "none" if largest is None else f"{largest:.4g} sigma ({entry['largest_column']})"
        report(
            f"  {entry['statistic']}: {entry['compared']} of {entry['columns']} columns compared "
            f"({entry['floored']} floored), largest |difference| {text}"
        )
    totals = {run: document["scores"][run]["total"] for run in ("spec_box", "box")}
    report(
        f"score under {document['fit']['name']}: spec box {_total(totals['spec_box'])}, "
        f"box {_total(totals['box'])}"
    )
    report(f"{'wrote' if written else 'unchanged (already written)'} {path}")
