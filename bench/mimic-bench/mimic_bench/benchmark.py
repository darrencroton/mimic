"""The ``benchmark`` command: three searches on the real model, the agreement of their best points,
and ``benchmark.json``.

Each rule lives in the module that holds it: the score, the zero-count rule and the consistency
label in :mod:`mimic_bench.scoring`; a search in :mod:`mimic_bench.search`, with its swarm
(:mod:`mimic_bench.swarm`) and polishes (:mod:`mimic_bench.polish`); the unit-cube search box, the
rounds, the set names and hashes, run reuse and the stops in :mod:`mimic_bench.searches`; the
agreement gate and its null control in :mod:`mimic_bench.agreement`. The held-back check and the
confirmation are :mod:`mimic_bench.check` and :mod:`mimic_bench.confirm`. The options and exit
statuses of the three commands are in ``bench/mimic-bench/README.md``.

**The run.** Holding the store lock, :func:`benchmark_command` reads the region directory
(:func:`load_region_inputs`: ``region.json``, ``posterior.json`` and ``posterior-draws.npz``, which
``region --posterior`` writes) and refuses it unless it is of the fit definition, emulator, spec
file and reducer set now given. It states the emulator's validation and gates it before any set is
stored (:func:`mimic_bench.validation.emulator_gate`, read when the command starts, not taken from
the region), and refuses a stale emulator (:func:`check_emulator_current`). It then runs the
searches, takes the best point of all (the lowest score; the earlier search on a tie), labels it by
the consistency rule, breaks its score down over the fit's statistics, records for each searched
parameter whether its unit coordinate lies on a face of the search box
(:func:`mimic_bench.searches.faces_of`) and how far outside the region's bounding box
(:func:`outside_box`), and judges the agreement. The agreement is judged over the
searched parameters :func:`mimic_bench.posterior.classify` flags constrained (degenerate or not),
from the summary ``posterior.json`` records over the whole retained chain, with the thresholds
given (:func:`~mimic_bench.benchmark_base.posterior_classes`); the stored draws, which may be
thinned, give the swarms' start points only.

**The verdict.** ``benchmark.json`` records the agreement, its null control, how much the
searches tightened each spread over the null's (:func:`mimic_bench.agreement.tightening`), a
``verdict`` (:func:`benchmark_verdict`) and the posterior's convergence, which is recorded and
never enforced. A verdict is an answer, not a failure: the status of the command does not depend
on it.

**What a change invalidates.** ``benchmark.json`` records what fixes the runs and scores
(``run_keys_from``): the executable's SHA-256, ``inputs_sha256`` (the tree files and scale
factors), the reducer-set identity and the scoring code's SHA-256. A change to any of them (a
rebuild, changed trees, a change to the reducer set or to the scoring code) gives the benchmark a
new directory (:func:`settings_hash`) but not new set names. After a rebuild or changed trees the
same seeds reuse the stored sets and stop where a batch diverges, so such a benchmark needs new
``--seeds``. A change to the reducer set (a bump of the reducer-set version in ``code_versions.py``
or a changed statistic definition) or to the scoring code also makes the region stale: its reducer
set is not the spec's, or its emulator's recorded training identity is not the one its training
sets give under the current code, and the benchmark refuses it before any run. The remedy is to
refit the emulator (``emulate``) and recompute the region with its posterior (``region
--posterior``); new ``--seeds`` alone would reuse the stale region. The run-time inputs
(``simulation_info.yaml`` and the model's data files) read before the emulator check are held across
every round too: an edit after that check, or between rounds, stops the benchmark before the round
runs anything under the new file, and the remedy is to restore the file or use a new store, not new
``--seeds``.

**The file.** ``<store>/benchmarks/<fit id>-<settings hash>/benchmark.json`` is deterministic in its
inputs (no wall time, no worker count, no round count, no per-invocation outcome), so a rerun leaves
it as it is and a SHA-256 citing it stays valid. A written file is never replaced. A rerun's
document is compared with it without :data:`UNCOMPARED_FIELDS`: equal, the file is reported
unchanged; otherwise the rerun is refused (:class:`BenchmarkError`, naming the differing fields),
before its first round when a field known then differs, else after its searches, which replay
from the store. Each input file is recorded beside its SHA-256 by one canonical spelling
(:func:`canonical_spelling`), so a rerun naming the same files through other spellings writes the
same bytes. ``benchmarks/`` is outside the store's manifest. The layout is
:data:`BENCHMARK_FORMAT_VERSION`, which ``check``, ``confirm`` and ``report`` accept exactly.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

import numpy as np
import scipy
from mimic_bench.agreement import Agreement, agreement, tightening
from mimic_bench.benchmark_base import (
    AGREEMENT_LEVEL,
    BENCHMARK_FORMAT_VERSION,
    BENCHMARK_JSON,
    DEFAULT_GENERATIONS,
    DEFAULT_POLISH_MAX_ITERATIONS,
    DEFAULT_POLISH_MAX_RUNS,
    DEFAULT_R_THRESHOLD,
    DEFAULT_SCORE_NULL_FRACTION,
    DEFAULT_SEEDS,
    DEFAULT_WIDTH_THRESHOLD,
    LOCKSTEP,
    MANIFEST_NOTE,
    SCORE_NOTE,
    BenchmarkError,
    BenchmarkInterrupted,
    BenchmarkStopped,
    benchmark_directory,
    default_size,
    differences,
    file_sha256,
    posterior_classes,
    read_bytes,
)
from mimic_bench.calibration_spec import CalibrationSpec, load_calibration_spec
from mimic_bench.component_contracts import canonical_json
from mimic_bench.extensions import UnlistableDirectoryError, listed_spelling
from mimic_bench.fit_definition import (
    ONE_SIDED_NOTE,
    TWO_SIDED,
    FitDefinition,
    load_fit_definition,
)
from mimic_bench.multi_emulator import load_emulator
from mimic_bench.posterior import (
    CONSTRAINED_LEVEL,
    POSTERIOR_JSON,
    POSTERIOR_NPZ,
    ParameterClass,
    PosteriorRecord,
    Summary,
    read_posterior,
)
from mimic_bench.region import (
    REGION_JSON,
    RegionError,
    RegionRecord,
    check_trained_inputs,
    emulator_training,
    read_region_directory,
)
from mimic_bench.scoring import (
    Consistency,
    Score,
    consistency,
    score,
    scoring_code_sha256,
)
from mimic_bench.search import DEFAULT_SEPARATION, DEFAULT_STARTS, POLISH
from mimic_bench.searches import (
    SwarmPoint,
    SwarmRun,
    check_region_substeps,
    check_search_settings,
    check_swarm_settings,
    faces_of,
    planned_keys,
    polish_settings,
    run_searches,
    search_settings,
)
from mimic_bench.sensitivity import SensitivityError
from mimic_bench.store import KEY_FAILED, KEY_REUSED, KEY_VERIFIED, RUN_TIMEOUT_S
from mimic_bench.store_files import StoreError, StoreLock, write_atomic
from mimic_bench.store_inputs import run_time_inputs
from mimic_bench.swarm import START_RULE_VERSION
from mimic_bench.training import run_columns
from mimic_bench.validation import emulator_gate


def _check_reducer(where: str, recorded: Any, reducer_identity: str) -> None:
    if recorded != reducer_identity:
        raise BenchmarkError(
            f"{where}: the region records reducer set {recorded}, but the spec now gives "
            f"{reducer_identity}"
        )


def check_region_reducer(region: RegionRecord, reducer_identity: str) -> None:
    """Refuse a region recorded under another reducer-set identity than ``reducer_identity``.

    Raises:
        BenchmarkError: Naming both.
    """
    _check_reducer(str(region.path), region.document.get("reducer_set_identity"), reducer_identity)


def check_emulator_current(
    spec: CalibrationSpec, region: RegionRecord, emulator: Any, inputs_sha256: str
) -> None:
    """Refuse a region whose emulator cannot be used under the current code and spec
    (:func:`mimic_bench.region.emulator_training`, the check a region applies when it is
    computed): a stale emulator, whose recorded training identity is not the one its recorded
    training sets give now (a :class:`~mimic_bench.region.RegionError`), or one that does not fit
    the spec now, fitted under another reducer set or with inputs that are not the spec's (a
    :class:`~mimic_bench.sensitivity.SensitivityError`), or one trained on runs made under other
    inputs than ``inputs_sha256``, the one the benchmark's runs are planned with
    (:func:`~mimic_bench.region.check_trained_inputs`). The caller holds the store lock.

    Raises:
        BenchmarkError: Naming the region, the cause in its own words (the identity and both
            values for a stale emulator; the error kept as its cause), and the remedy: refit the
            emulator and recompute the region, since new ``--seeds`` alone would reuse the
            region; for other inputs, both hashes and the remedy of
            :func:`~mimic_bench.region.check_trained_inputs`.
        TrainingError, SobolDesignError: If the emulator's training sets cannot be read.
    """
    try:
        data = emulator_training(spec, spec.store, emulator)
    except RegionError as exc:
        cause: ValueError = exc
        why = f"the region's emulator is stale under the current code ({exc})"
    except SensitivityError as exc:
        cause = exc
        why = (
            "the region's emulator does not fit the spec now: another reducer set or other "
            f"inputs ({exc})"
        )
    else:
        check_trained_inputs(data, inputs_sha256, BenchmarkError, emulator.identity)
        return
    raise BenchmarkError(
        f"{region.path}: {why}; refit the emulator (emulate) and recompute the region with its "
        "posterior (region --posterior): new --seeds alone would reuse the stale region"
    ) from cause


def load_region_inputs(
    directory: Path,
    spec: CalibrationSpec,
    fit: FitDefinition,
    emulator_id: str,
    reducer_identity: str | None = None,
) -> tuple[RegionRecord, PosteriorRecord]:
    """The region and posterior a benchmark starts from, checked (the caller holds the store lock).
    With ``reducer_identity`` None the region's reducer set is left for
    :func:`check_region_reducer`.

    Raises:
        BenchmarkError: If ``region.json``, ``posterior.json`` or ``posterior-draws.npz`` is
            missing (checked first, naming them); if the region is refused by
            :func:`mimic_bench.region.read_region_directory` (another fit definition, emulator,
            spec file or reducer-set identity, other searched parameters, SubSteps that is not a
            positive integer, or a bounding box that is not usable) or its SubSteps value is not
            one the spec's range and rows carry (:func:`check_region_substeps`); or if the
            posterior is refused by :func:`mimic_bench.posterior.read_posterior` (another format
            version, checked before any other of its fields, or another region, fit definition,
            searched parameters or inert coordinate, summary rows that are not the searched
            parameters then the inert coordinate, or draws that are not the file it records or
            not unit points of the searched parameters and the inert coordinate), or its levels
            lack 0.68 or 0.90, the intervals the benchmark reads.
    """
    directory = Path(directory)
    files = (REGION_JSON, POSTERIOR_JSON, POSTERIOR_NPZ)
    absent = [name for name in files if not (directory / name).is_file()]
    if absent:
        raise BenchmarkError(
            f"{directory}: no {', '.join(absent)}; a benchmark starts from a region directory "
            "with the posterior `region --posterior` writes beside region.json"
        )
    region = read_region_directory(
        directory,
        spec,
        fit,
        emulator=emulator_id,
        reducer_identity=reducer_identity,
        error=BenchmarkError,
    )
    where = str(region.path)
    if spec.substeps is not None and spec.substeps.range is not None:
        low, high = spec.substeps.range
        if not low <= region.substeps <= high:
            raise BenchmarkError(
                f"{where}: SubSteps {region.substeps} is outside the spec's range [{low}, {high}]"
            )
    check_region_substeps(spec, region.substeps, where)
    posterior = read_posterior(
        directory, region, spec, fit, reducer_identity=reducer_identity, error=BenchmarkError
    )
    for level in (AGREEMENT_LEVEL, CONSTRAINED_LEVEL):
        if not any(math.isclose(v, level, abs_tol=1e-12) for v in posterior.levels):
            raise BenchmarkError(
                f"{posterior.path}: levels {list(posterior.levels)} lack {level:g} (the benchmark "
                "reads the 68% and 90% intervals)"
            )
    return region, posterior


def settings_hash(
    region_sha256: str,
    posterior_sha256: str,
    emulator: str,
    seeds: Sequence[int],
    size: int,
    generations: int,
    thresholds: Mapping[str, float],
    keys: Mapping[str, str],
    search: Mapping[str, Any],
    polish: Mapping[str, Any],
) -> str:
    """The first 12 hex digits of the SHA-256 of the canonical JSON of the region and posterior
    files' SHA-256, the emulator, the seeds, size, generations, the thresholds, the particle start
    rule's version (:data:`mimic_bench.swarm.START_RULE_VERSION`), the search's settings, ``k``
    included (:func:`~mimic_bench.searches.search_settings`), the polish's, its caps included
    (:func:`~mimic_bench.searches.polish_settings`), and ``keys`` (``run_keys_from`` in
    ``benchmark.json``: the executable's SHA-256, ``inputs_sha256``, the reducer-set identity and
    the scoring code's SHA-256). Benchmarks of other settings, or of runs and scores fixed by other
    ``keys``, never share a directory, so none replaces another's ``benchmark.json``. The set names
    do not cover ``keys`` (module docstring)."""
    document = {
        "keys": dict(keys),
        "region_sha256": region_sha256,
        "posterior_sha256": posterior_sha256,
        "emulator": emulator,
        "seeds": [int(seed) for seed in seeds],
        "size": int(size),
        "generations": int(generations),
        "start_rule": START_RULE_VERSION,
        "search": dict(search),
        "polish": dict(polish),
        "thresholds": {name: float(value) for name, value in thresholds.items()},
    }
    return hashlib.sha256(canonical_json(document).encode("utf-8")).hexdigest()[:12]


def check_thresholds(
    score_null_fraction: Any, width_threshold: Any, r_threshold: Any
) -> dict[str, float]:
    """The thresholds, each a finite number: the score's null fraction and the width threshold in
    (0, 1], the ``|r|`` threshold in [0, 1].

    Raises:
        BenchmarkError: As described.
    """
    checked = {}
    for name, value, low, high, open_low in (
        ("score_null_fraction", score_null_fraction, 0.0, 1.0, True),
        ("width_threshold", width_threshold, 0.0, 1.0, True),
        ("r_threshold", r_threshold, 0.0, 1.0, False),
    ):
        ok = not isinstance(value, bool) and isinstance(value, (int, float))
        ok = ok and math.isfinite(value) and value <= high
        ok = ok and (value > low if open_low else value >= low)
        if not ok:
            raise BenchmarkError(f"--{name.replace('_', '-')} {value!r} is out of range")
        checked[name] = float(value)
    return checked


def check_seeds(seeds: Sequence[Any]) -> tuple[int, ...]:
    """Three distinct search seeds, each in [0, :data:`SEED_MAX`].

    Raises:
        BenchmarkError: As described.
    """
    seeds = tuple(seeds)
    if len(seeds) != 3 or len(set(seeds)) != 3:
        raise BenchmarkError(f"--seeds must be three distinct seeds, found {list(seeds)}")
    for seed in seeds:
        check_swarm_settings(seed, 1, 1)
    return seeds


def _listed_spelling(path: Path) -> Path:
    """An absolute path with each component replaced by its spelling in its parent directory's
    listing (:func:`mimic_bench.extensions.listed_spelling`: the component itself when listed,
    else the one listed name it matches caselessly, else the component as given); a component
    whose parent cannot be listed is kept as given."""
    parent = Path(path.anchor)
    for component in path.parts[1:]:
        try:
            component, _ = listed_spelling(parent, component)
        except UnlistableDirectoryError:
            pass
        parent = parent / component
    return parent


def canonical_spelling(path: Path, store: Path) -> str:
    """The one spelling ``benchmark.json`` records an input file by: the path resolved
    (:meth:`pathlib.Path.resolve`, which settles a relative path and symlinks), then each
    component replaced by its spelling in its parent directory's listing (which settles case and
    Unicode normalisation on a filesystem that ignores them), then made relative to the store
    (spelled the same way) when it lies inside it, as a POSIX path. Two spellings of one file give
    one string, so a rerun naming the same files differently writes the same bytes."""
    spelled = _listed_spelling(Path(path).resolve())
    base = _listed_spelling(Path(store).resolve())
    if spelled.is_relative_to(base):
        return spelled.relative_to(base).as_posix()
    return spelled.as_posix()


def benchmark_verdict(
    agreed: Agreement, constrained: Sequence[str], label: str | None
) -> dict[str, Any]:
    """The ``verdict`` of ``benchmark.json``: whether the searches agree and what differs, and
    whether an agreeing gate is vacuous, which it is only when no parameter is constrained, so
    only the scores are judged (a gate that does not agree is never vacuous). ``label`` is the
    best run's, or None when no run has a score."""
    reason = "no parameter constrained" if agreed.agree and not constrained else None
    return {
        "searches": "agree" if agreed.agree else "disagree",
        "differ": ([] if agreed.scores_agree else ["scores"])
        + [entry.name for entry in agreed.parameters if not entry.agree],
        "vacuous": reason is not None,
        "vacuous_reason": reason,
        "best": label,
    }


def verdict_line(verdict: Mapping[str, Any]) -> str:
    """The printed ``benchmark verdict:`` line for a ``verdict``."""
    differing = f" in {', '.join(verdict['differ'])}" if verdict["differ"] else ""
    vacuous = (
        f"; vacuous: {verdict['vacuous_reason']}, only the scores are judged"
        if verdict["vacuous"]
        else ""
    )
    label = f"best run: {verdict['best']}" if verdict["best"] else "no run has a score"
    return f"benchmark verdict: searches {verdict['searches']}{differing}{vacuous}; {label}"


UNCOMPARED_FIELDS = (
    ("spec", "source"),
    ("fit_definition", "source"),
    ("fit_definition", "sha256"),
    ("region", "file"),
    ("posterior", "file"),
    ("posterior", "draws", "file"),
    ("validation",),
    ("libraries",),
    ("score_rule",),
    ("manifest",),
    ("agreement", "tightening"),
    ("best", "outside_region_box"),
)
"""The fields of ``benchmark.json`` (paths of keys) a rerun is compared without: how a path is
spelled; the fit file's SHA-256, whose meaning the fit identity holds; the emulator gate's result,
which a later validation record changes; the library versions; the rule prose, whose meaning the
scoring code's SHA-256 in ``settings`` holds; and two fields derived from compared ones, which a
file written before they were recorded lacks."""


def outside_box(
    unit: Sequence[float], bounds: Sequence[Sequence[float]], names: Sequence[str]
) -> dict[str, float | None]:
    """The parameters whose unit coordinate lies outside ``bounds`` (the region's bounding box),
    each with its distance from the box in box widths, negative below it and positive above it;
    None for a box of zero width."""
    outside: dict[str, float | None] = {}
    for name, value, (low, high) in zip(names, unit, bounds, strict=True):
        if not low <= value <= high:
            edge = low if value < low else high
            outside[name] = (value - edge) / (high - low) if high > low else None
    return outside


@dataclass(frozen=True)
class _Benchmark:
    """A benchmark as fixed before its searches: ``head`` holds the fields of ``benchmark.json``
    known then (:func:`benchmark_head`) and ``path`` is the file."""

    spec: CalibrationSpec
    fit: FitDefinition
    region: RegionRecord
    summary: Summary
    classes: tuple[ParameterClass, ...]
    thresholds: Mapping[str, float]
    path: Path
    head: Mapping[str, Any]


def benchmark_head(
    spec: CalibrationSpec,
    fit: FitDefinition,
    emulator: str,
    validation: Mapping[str, Any],
    region: RegionRecord,
    posterior: PosteriorRecord,
    reducer_identity: str,
    settings: Mapping[str, Any],
) -> dict[str, Any]:
    """The fields of ``benchmark.json`` known before the searches, deterministic in the inputs:
    each input file by its :func:`canonical_spelling` beside its SHA-256; ``validation`` is the
    emulator gate's result (:func:`mimic_bench.validation.emulator_gate`)."""
    convergence = posterior.document["convergence"]

    def spelled(path: Path) -> str:
        return canonical_spelling(path, spec.store)

    return {
        "format_version": BENCHMARK_FORMAT_VERSION,
        "spec": {"source": spelled(spec.source), "sha256": file_sha256(spec.source)},
        "reducer_set_identity": reducer_identity,
        "fit_definition": {
            "name": fit.name,
            "source": spelled(fit.source),
            "sha256": file_sha256(fit.source),
            "identity": fit.identity,
            "implausibility_cut": float(fit.implausibility_cut),
        },
        "emulator": emulator,
        "validation": dict(validation),
        "region": {
            "file": spelled(region.path),
            "sha256": region.sha256,
            "settings": region.document.get("settings"),
            "training": region.document.get("training"),
            "empty": region.empty,
            "bounding_box_unit": {
                name: list(pair) for name, pair in zip(region.names, region.bounds, strict=True)
            },
        },
        "posterior": {
            "file": spelled(posterior.path),
            "sha256": posterior.sha256,
            "draws": {"file": spelled(posterior.draws_path), "sha256": posterior.draws_sha256},
            "levels": list(posterior.levels),
            "settings": posterior.document.get("settings"),
            "convergence": {
                "converged": convergence["converged"],
                "draws_short": convergence["draws_short"],
                "shortfall": [
                    {"name": entry["name"], "kinds": entry.get("kinds")}
                    for entry in convergence["shortfall"]
                ],
            },
        },
        "settings": dict(settings),
        "substeps": region.substeps,
        "searched": list(region.names),
        "libraries": {"numpy": np.__version__, "scipy": scipy.__version__},
        "score_rule": (
            f"{SCORE_NOTE}. {ONE_SIDED_NOTE}"
            if any(statistic.sense != TWO_SIDED for statistic in fit.statistics)
            else SCORE_NOTE
        ),
    }


def benchmark_document(
    benchmark: _Benchmark,
    swarms: Sequence[SwarmRun],
    best: SwarmPoint,
    best_score: Score | None,
    best_consistency: Consistency | None,
    agreed: Agreement,
) -> dict[str, Any]:
    """``benchmark.json``'s content: ``benchmark.head``, then the searches' outcome."""
    names = benchmark.region.names
    failed = [point for swarm in swarms for point in swarm.failed]
    constrained = [entry.name for entry in benchmark.classes if entry.constrained]
    verdict = benchmark_verdict(
        agreed, constrained, None if best_consistency is None else best_consistency.label
    )
    return {
        **benchmark.head,
        "best": {
            "seed": next(s.seed for s in swarms if s.best is best),
            **best.as_json(names),
            "score_breakdown": None if best_score is None else best_score.as_json(),
            "consistency": None if best_consistency is None else best_consistency.as_json(),
            "label": None if best_consistency is None else best_consistency.label,
            "on_face": faces_of(best.unit, names),
            "outside_region_box": outside_box(best.unit, benchmark.region.bounds, names),
        },
        "classification": [entry.as_json() for entry in benchmark.classes],
        "constrained": constrained,
        "agreement": {
            **agreed.as_json(),
            "vacuous": verdict["vacuous"],
            "tightening": tightening(agreed),
        },
        "verdict": verdict,
        "failed_runs": {
            "count": len(failed),
            "runs": [
                {"key": p.key, "set": p.set_name, "row_id": p.row_id, "reason": p.reason}
                for p in failed
            ],
        },
        "swarms": [swarm.as_json() for swarm in swarms],
        "manifest": MANIFEST_NOTE,
    }


def run_bound(
    dimension: int,
    seeds: Sequence[int] = DEFAULT_SEEDS,
    size: int | None = None,
    generations: int = DEFAULT_GENERATIONS,
    starts: int = DEFAULT_STARTS,
    polish_max_iterations: int = DEFAULT_POLISH_MAX_ITERATIONS,
    polish_max_runs: int = DEFAULT_POLISH_MAX_RUNS,
    **others: Any,
) -> tuple[int, int]:
    """The most Mimic runs a benchmark of ``dimension`` searched parameters makes, in its swarms and
    in its polishes, under the settings :func:`benchmark_command` takes (``others``, its other
    settings, bound nothing). A polish's runs are at most its runs cap less one plus one
    iteration's batches (``2 D + 4``), and at most its iterations times that."""
    size = default_size(dimension) if size is None else size
    per_iteration = 2 * dimension + 4
    polish = min(polish_max_runs - 1 + per_iteration, polish_max_iterations * per_iteration)
    return len(seeds) * size * generations, len(seeds) * starts * polish


def benchmark_command(
    spec_path: Path,
    repo_root: Path,
    fit_path: Path,
    emulator_id: str,
    region_dir: Path,
    *,
    seeds: Sequence[int] = DEFAULT_SEEDS,
    size: int | None = None,
    generations: int = DEFAULT_GENERATIONS,
    starts: int = DEFAULT_STARTS,
    start_separation: float = DEFAULT_SEPARATION,
    polish_max_iterations: int = DEFAULT_POLISH_MAX_ITERATIONS,
    polish_max_runs: int = DEFAULT_POLISH_MAX_RUNS,
    workers: int = 8,
    timeout_s: float = RUN_TIMEOUT_S,
    score_null_fraction: float = DEFAULT_SCORE_NULL_FRACTION,
    width_threshold: float = DEFAULT_WIDTH_THRESHOLD,
    r_threshold: float = DEFAULT_R_THRESHOLD,
    schedule: str = LOCKSTEP,
    allow_unvalidated: bool = False,
    report: Callable[[str], None] = print,
) -> int:
    """Run the benchmark (module docstring): three searches, each a swarm followed by the polishes
    of ``starts`` of its points, then the best of all with its label, score breakdown and
    agreement, written to ``benchmark.json``.

    ``schedule`` groups the searches' batches into rounds
    (:func:`~mimic_bench.searches.run_searches`); the file is the same either way, so it is not a
    setting of the benchmark and is not recorded.

    Returns:
        0 when every run succeeded; 2, ``benchmark.json`` still written, when any run failed or had
        no reduction.

    Raises:
        CalibrationSpecError, MetadataError, ExtensionError: If the spec is refused.
        FitDefinitionError: If the fit definition is refused.
        BenchmarkError: If a setting, the region directory or its files (the posterior's levels
            included) are refused, or the region's emulator is stale under the current code
            (:func:`check_emulator_current`), all before any run; or a round stops before any set
            is stored for a reason that is a refused input; or ``benchmark.json`` already holds
            other content (module docstring; before any run when a field known then differs).
        EmulatorError: If the emulator is unknown or fails verification.
        ValidationError: If the fit declares a validation criterion and the emulator has no
            passing record or a failed one under it, and ``allow_unvalidated`` is not given, or a
            record is refused (before any run).
        StoreError: If the executable is missing or an input cannot be read (before any run).
        StoreLockedError: If the store is locked before any set is stored.
        BenchmarkStopped: If a round stops (a refusal of the store or a reader, a fatal error of
            the run, or run keys or run-time inputs that changed), or a step after the searches is
            refused; ``benchmark.json`` is not written.
        BenchmarkInterrupted: If SIGINT or SIGTERM halted a run; ``benchmark.json`` is not
            written, and the sets and runs stored remain and are reused.
    """
    seeds = check_seeds(seeds)
    check_swarm_settings(0, 1 if size is None else size, generations)
    check_search_settings(starts, start_separation, polish_max_iterations, polish_max_runs)
    thresholds = check_thresholds(score_null_fraction, width_threshold, r_threshold)
    spec = load_calibration_spec(Path(spec_path), Path(repo_root))
    fit = load_fit_definition(Path(fit_path), spec)
    store = spec.store
    if not store.is_dir():
        raise BenchmarkError(f"{store}: the spec's run store does not exist")
    with StoreLock(store):
        # The region's own refusals first: they need no built Mimic.
        region, posterior = load_region_inputs(Path(region_dir), spec, fit, emulator_id)
        # Read now, not taken from the region: a validation that failed since refuses the benchmark.
        gate = emulator_gate(
            store, emulator_id, fit, allow_unvalidated=allow_unvalidated, report=report
        )
        keys = planned_keys(spec)
        identity = keys["reducer_set_identity"]
        check_region_reducer(region, identity)
        # Read before the emulator is accepted, so an edit after that stops the rounds.
        run_inputs = run_time_inputs(spec)
        check_emulator_current(
            spec, region, load_emulator(store, emulator_id), keys["inputs_sha256"]
        )
    keys["scoring_code_sha256"] = scoring_code_sha256(spec, fit)
    parameters = spec.parameters.searched
    size = default_size(len(parameters)) if size is None else size
    summary, classes = posterior_classes(posterior, parameters, width_threshold, r_threshold)
    for entry in summary.parameters:
        entry.interval(AGREEMENT_LEVEL)  # refused before any run when the level is absent
    search = search_settings(starts, start_separation)
    polish = polish_settings(polish_max_iterations, polish_max_runs)
    settings = {
        "seeds": list(seeds),
        "size": size,
        "generations": generations,
        "start_rule": START_RULE_VERSION,
        "search": search,
        "polish": polish,
        **thresholds,
        "run_keys_from": keys,
    }
    digest = settings_hash(
        region.sha256,
        posterior.sha256,
        emulator_id,
        seeds,
        size,
        generations,
        thresholds,
        keys,
        search,
        polish,
    )
    settings["settings_sha256_12"] = digest
    benchmark = _Benchmark(
        spec,
        fit,
        region,
        summary,
        classes,
        thresholds,
        benchmark_directory(store, fit.identity, digest) / BENCHMARK_JSON,
        benchmark_head(spec, fit, emulator_id, gate, region, posterior, identity, settings),
    )
    # Unlocked: a benchmark.json is written once, atomically.
    if benchmark.path.exists():
        found = read_bytes(benchmark.path)
        differing = differences(found, benchmark.head, UNCOMPARED_FIELDS, keys=benchmark.head)
        if differing:
            raise _other_benchmark(benchmark.path, differing)
    report(
        f"benchmark of fit definition {fit.name!r} ({fit.identity[:12]}) in region "
        f"{region.path.parent.name}: seeds {list(seeds)}, size {size}, generations "
        f"{generations}, starts {starts} (separation {start_separation:g}), polish caps "
        f"{polish_max_iterations} iterations and {polish_max_runs} runs, SubSteps "
        f"{region.substeps}"
    )
    swarm_runs, polish_runs = run_bound(
        len(parameters), seeds, size, generations, starts, polish_max_iterations, polish_max_runs
    )
    report(
        f"at most {swarm_runs + polish_runs} Mimic runs ({swarm_runs} in the swarms, {polish_runs} "
        "in the polishes), fewer by those already stored"
    )
    try:
        ran = run_searches(
            spec,
            store,
            fit,
            region,
            posterior,
            seeds,
            size,
            generations,
            starts=starts,
            start_separation=start_separation,
            polish_max_iterations=polish_max_iterations,
            polish_max_runs=polish_max_runs,
            width_threshold=width_threshold,
            r_threshold=r_threshold,
            workers=workers,
            timeout_s=timeout_s,
            run_keys=keys,
            run_inputs=run_inputs,
            schedule=schedule,
            report=report,
        )
    except BenchmarkStopped as exc:
        if exc.stored == 0 and isinstance(exc.__cause__, ValueError):
            # Nothing stored yet: a refused input, its explanation kept.
            raise BenchmarkError(str(exc)) from exc.__cause__
        raise
    try:
        differing = _finish(benchmark, ran, report)
    except (ValueError, StoreError) as exc:
        raise BenchmarkStopped(
            f"the benchmark stopped after its searches ran: {type(exc).__name__}: {exc}"
        ) from exc
    if differing:
        raise _other_benchmark(benchmark.path, differing)
    failed = [point for swarm in ran.searches for point in swarm.failed]
    return 0 if not failed else 2


def _other_benchmark(path: Path, differing: Sequence[str]) -> BenchmarkError:
    """The refusal of a benchmark whose document differs from the one ``path`` holds."""
    return BenchmarkError(
        f"{path} already holds a benchmark of other content (it differs in "
        f"{', '.join(differing)}); a written benchmark.json is never replaced, so move the old "
        "benchmark directory aside to rerun"
    )


def _finish(benchmark: _Benchmark, ran, report) -> list[str]:
    """Judge the searches' best point and write ``benchmark.json`` (module docstring). Returns the
    fields in which a file already written differs from this document, empty when it does not;
    when it does, nothing is printed."""
    spec, fit, path = benchmark.spec, benchmark.fit, benchmark.path
    store = spec.store
    swarms = list(ran.searches)
    best = min((swarm.best for swarm in swarms), key=lambda point: point.score)
    best_score = best_consistency = None
    columns = None
    if math.isfinite(best.score):
        identity = benchmark.head["reducer_set_identity"]
        with StoreLock(store):
            statistics = [statistic.name for statistic in fit.statistics]
            columns = run_columns(spec, store, best.key, statistics, reducer_identity=identity)
    if columns is not None:
        best_score = score(fit, columns)
        best_consistency = consistency(fit, columns)
    constrained = [entry.name for entry in benchmark.classes if entry.constrained]
    fraction = benchmark.thresholds["score_null_fraction"]
    agreed = agreement(swarms, benchmark.summary, constrained, score_null_fraction=fraction)
    document = benchmark_document(benchmark, swarms, best, best_score, best_consistency, agreed)
    data = (json.dumps(document, indent=2, allow_nan=False) + "\n").encode("utf-8")
    written = False
    try:
        with StoreLock(store):
            if path.exists():
                differing = differences(read_bytes(path), document, UNCOMPARED_FIELDS)
                if differing:
                    return differing
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                write_atomic(path, data)
                written = True
        failed = [point for swarm in swarms for point in swarm.failed]
        _report(
            report,
            ran,
            best,
            best_score,
            best_consistency,
            agreed,
            document,
            failed,
            path,
            written,
            benchmark.region.names,
        )
    except KeyboardInterrupt:
        if not written:
            raise
        raise BenchmarkInterrupted(
            f"interrupted after {path} was written (the file is complete; only the report was cut "
            "short)"
        ) from None
    return []


def _where(point: SwarmPoint) -> str:
    """Where in its search an evaluation was made, for a printed line."""
    if point.phase == POLISH:
        return f"start {point.start} polish batch {point.batch:02d} ({point.role})"
    return f"swarm generation {point.generation}"


def _report(
    report, ran, best, best_score, best_consistency, agreed, document, failed, path, written, names
) -> None:
    """Print the benchmark's outcome; the verdict and the posterior's convergence are read from
    ``document``."""
    faces = faces_of(best.unit, names)
    for swarm in ran.searches:
        counts: dict[str, int] = {}
        for point in swarm.history:
            counts[point.outcome] = counts.get(point.outcome, 0) + 1
        outcomes = ", ".join(f"{name} {count}" for name, count in sorted(counts.items()))
        report(
            f"search seed {swarm.seed}: {len(swarm.history)} evaluations ({outcomes}); best "
            f"score {swarm.best.score:.6g} (run {swarm.best.key}, {_where(swarm.best)}, from "
            f"{swarm.best_from}); {len(swarm.polish_starts)} polish starts"
            + (f", a shortfall of {swarm.shortfall}" if swarm.shortfall else "")
        )
        for record in swarm.polishes:
            result = record.result
            report(
                f"  start {record.start}: {len(result.iterations)} iterations, "
                f"{len(record.sets)} batches, {result.runs} runs counted, best score "
                f"{result.best.score:.6g}, stop {result.stop.reason!r}"
            )
    verified, reused = ran.outcomes.get(KEY_VERIFIED, 0), ran.outcomes.get(KEY_REUSED, 0)
    report(
        f"rounds {ran.rounds}; run keys verified {verified}, reused {reused}, failed "
        f"{ran.outcomes.get(KEY_FAILED, 0)}"
    )
    if best_consistency is None:
        report("best: no run has a score (every run failed or had a column without a value)")
    else:
        largest = best_score.largest
        report(
            f"best: score {best.score:.6g}, run {best.key}, {best_consistency.label} (second-"
            f"largest I {best_consistency.second:.4g}, cut {best_consistency.cut:g}); largest "
            f"|residual| {abs(largest.residual) if largest else math.nan:.4g}"
        )
        for name, value in best_score.per_statistic().items():
            report(f"  {name}: weighted chi^2 {value:.6g}")
    on_faces = [f"{name} ({face})" for name, face in faces.items() if face]
    report(
        f"on a face of the search box: {', '.join(on_faces)}"
        if on_faces
        else "no parameter on a face"
    )
    outside = document["best"]["outside_region_box"]
    if outside:
        where = [
            f"{name} ({'zero-width box' if d is None else f'{d:+.3g} widths'})"
            for name, d in outside.items()
        ]
        report(f"outside the region's bounding box: {', '.join(where)}")
    tight = document["agreement"]["tightening"]

    def of_null(ratio: float | None) -> str:
        return "" if ratio is None else f"; {ratio:.3g} of the null's spread"

    report(
        f"agreement: best scores spread {agreed.spread:.4g} against {agreed.allowed:.4g} "
        f"({agreed.score_null_fraction:g} x the start-batch bests' spread "
        f"{agreed.null.spread:.4g}): {'agree' if agreed.scores_agree else 'differ'}"
        f"{of_null(tight['scores'])}"
    )
    for entry in agreed.parameters:
        report(
            f"  {entry.name}: best values spread {entry.spread:.4g} against the 68% width "
            f"{entry.width:.4g}: {'agree' if entry.agree else 'differ'}"
            f"{of_null(tight['parameters'][entry.name])}"
        )
    report(verdict_line(document["verdict"]))
    convergence = document["posterior"]["convergence"]
    short = [entry["name"] for entry in convergence["shortfall"]]
    short += ["too few draws"] if convergence["draws_short"] else []
    report(
        "posterior: converged"
        if convergence["converged"]
        else f"posterior: not converged ({', '.join(short)})"
    )
    for point in failed:
        report(f"failed: run {point.key} ({point.set_name} {point.row_id}): {point.reason}")
    report(f"{'wrote' if written else 'unchanged (already written)'} {path}")
