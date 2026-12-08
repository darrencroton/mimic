"""The three searches: their records, settings, set names and hashes, and the rounds that run
them.

Every evaluation is a stored Mimic run, scored on its stored reduction. A search
(:mod:`mimic_bench.search`) works in the unit coordinates of the searched parameters over the whole
unit cube; the region's bounding box is recorded for information, not as a limit. A box edge maps to
a log-scale parameter's range end within one ULP, as the Sobol design's mapping does, and nothing
bench-side clamps it. Every row runs at the region's SubSteps value (the drawn SubSteps coordinate
is that integer's ``u_SubSteps`` when the spec varies SubSteps). A search decides nothing from
another search's runs, starts or results: a stored run is used only as the cached value of a run
the search itself asked for.

**Rounds.** The three searches advance in lockstep (:data:`LOCKSTEP`): generation ``g`` of every
search is one round, then each round holds the next batch of every polish not yet stopped, search by
search in seed order and, within a search, start by start. Each round is one call of
:func:`~mimic_bench.store.run_round`, which, under one store lock, checks every set (a stored set of
the same name with other points refuses the whole round, nothing written), stores them, writes the
manifest once and runs each distinct key once in canonical order (search, then generation or start,
batch, row), in one pool of ``workers``. The runs' columns are then read holding the lock and scored
with it released, and each search is told its batches' scores and residuals. The batches, and so
``benchmark.json``, do not depend on the schedule: run one search after another
(:data:`ONE_AFTER_ANOTHER`) and every set, run and byte is the same.

**Set names.** Generation ``NN`` of seed ``s`` (01 the start batch) is the proposed set
``sw-<g>-s<s>-gNN`` and start ``j``'s polish batch ``NN`` (01 the start's re-read) is
``sw-<p>-s<s>-k<j>-pNN``. ``<g>`` (:func:`swarm_hash`) and ``<p>`` (:func:`polish_hash`) say what
each hashes; ``<p>`` leaves out ``k`` and the polish's caps, because start ``j``'s batches depend on
neither (the first ``j`` starts are the same for every larger ``k``, and a cap decides only where a
polish stops, at the end of an iteration), so a benchmark of another ``k`` or caps reuses the sets
and runs they share. A batch with nothing new (every point a duplicate of the polish's own earlier
evaluations) is never asked for, stores no set, and its number is not used. ``NN`` stays within two
digits: at most 99 generations, and at most ``1 + 2 x 49`` polish batches. A set is stored once and
never overwritten (storing equal points again writes nothing). Its provenance holds the region and
posterior files with their SHA-256, the swarm's settings, the seed, the batch (its generation, or
its start, polish batch, iteration and role) and its inert seed, never ``k`` or the caps.

**Reuse.** A run is reused when its key is stored, a failed one included: a key whose latest attempt
failed (``unverified``, or ``failed`` for the reducer set) is reused as a failure with its stored
reason and never re-run (``reuse_failures``), so a rerun reproduces the searches, their sets and
``benchmark.json`` exactly. Retrying failed runs is a new benchmark (new ``--seeds``): re-running a
search's key outside the benchmark (``run --set`` on one of its sets) changes a stored outcome, so
every later rerun of that benchmark would compute another next batch and stop. A run that fails, or
has no reduction, scores ``+inf``, is listed with its key and reason (the store's record of its
latest attempt), and its search continues.

**Run keys.** Every round must plan its keys with the executable, the inputs and the reducer set
the benchmark started with (``run_keys``), and under the run-time inputs read before the emulator
check (``run_inputs``). ``run_round`` checks this right after hashing its inputs, before any set is
stored or key run, so a rebuild, changed tree files, a changed reducer set or an edited run-time
input between rounds stops the benchmark, naming what changed, without spending a round of runs or
mixing builds.

**Stops.** A round that cannot go on stops the benchmark (:class:`BenchmarkStopped`, naming the
seed, the generation or the start and polish batch, and why; the sets and runs of earlier rounds
remain and are reused): a refusal of the store or a reader (a store locked by another command
between rounds; a stored set that differs from the one recomputed now, because the searches' inputs
or an earlier batch's stored run outcomes changed since it was stored or, at the first generation,
the design mapping or the stored file changed; the message says to use new ``--seeds``; the whole
round is then refused, nothing of it stored), a fatal error of the run (an input changed during
it), or a round whose run keys would be planned with another executable, inputs, reducer set or
run-time input (refused before any of its runs). A stop that is not one set's names the round's
first set. SIGINT at any step, and SIGTERM or SIGHUP during a round, interrupt the benchmark
(:class:`BenchmarkInterrupted`); SIGTERM or SIGHUP outside a round is not handled.
"""

from __future__ import annotations

import dataclasses
import hashlib
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

import numpy as np
from mimic_bench.benchmark_base import (
    AGREEMENT_LEVEL,
    DEFAULT_GENERATIONS,
    DEFAULT_POLISH_MAX_ITERATIONS,
    DEFAULT_POLISH_MAX_RUNS,
    DEFAULT_R_THRESHOLD,
    DEFAULT_WIDTH_THRESHOLD,
    LOCKSTEP,
    MAX_GENERATIONS,
    MAX_POLISH_ITERATIONS,
    SCHEDULES,
    SEED_MAX,
    SET_PREFIX,
    BenchmarkError,
    BenchmarkInterrupted,
    BenchmarkStopped,
    default_size,
    file_sha256,
    posterior_classes,
)
from mimic_bench.calibration_spec import SUBSTEPS_KEY, CalibrationSpec
from mimic_bench.capture import EXECUTABLE
from mimic_bench.component_contracts import canonical_json
from mimic_bench.design import (
    SUBSTEPS_COLUMN,
    SobolDesign,
    proposed_cells,
    proposed_design,
    resolve_mapping,
    substeps_drawn_unit,
)
from mimic_bench.fit_definition import FitDefinition
from mimic_bench.polish import TRR_CONSTANTS, TRR_METHOD, TRR_VERSION, TrrResult
from mimic_bench.posterior import PosteriorRecord
from mimic_bench.reduction import reducer_set_identity
from mimic_bench.region import RegionRecord
from mimic_bench.scoring import refuse_check_definition, score
from mimic_bench.search import (
    DEFAULT_SEPARATION,
    DEFAULT_STARTS,
    GATE_METRIC_VERSION,
    POLISH,
    POLISH_START_RULE_VERSION,
    SWARM,
    UNIT_FLOOR,
    WIDTH_FLOOR,
    Search,
    SearchBatch,
    canonical_key,
)
from mimic_bench.store import (
    EXIT_OK,
    KEY_FAILED,
    RECORD,
    RUN_TIMEOUT_S,
    UNREADABLE_RECORD,
    BinaryChanged,
    RoundSet,
    RoundSetError,
    RunInputsChanged,
    load_record,
    malformed_record,
    run_round,
    unreadable_record,
)
from mimic_bench.store_designs import recorded_mapping
from mimic_bench.store_files import (
    DESIGNS,
    RUNS,
    PlannedKeysChanged,
    StoreError,
    StoreLock,
    number,
)
from mimic_bench.store_inputs import INPUTS_HASH_CACHE, prepare_inputs
from mimic_bench.swarm import START_RULE_VERSION
from mimic_bench.training import RunColumns, TrainingError, run_columns


@dataclass(frozen=True)
class SwarmPoint:
    """One evaluation of a search, in its swarm phase or a polish (``phase``): a stored run, at the
    unit coordinates ``unit`` (physical values ``physical``) of design row ``row_id`` of set
    ``set_name``. ``start`` is a polish point's start ``j`` (from 1) and ``role``
    :data:`mimic_bench.search.GENERATION` for a swarm point, else the polish batch's kind
    (``start``, ``repair`` or ``ladder``).

    Attributes:
        generation: The swarm generation, 1 for the start batch; None for a polish point.
        score: ``+inf`` when the run failed or has no value.
        reason: Why it has no score (a failed run, no reduction, a column without a value); None
            when it has one.
        outcome: What the round did with its key this time (``verified``, ``reused`` or
            ``failed``); printed, not written to ``benchmark.json``.
        batch: The generation of a swarm point; the polish batch, from 1 (the start's re-read), of
            a polish point.
    """

    generation: int | None
    set_name: str
    row_id: str
    unit: tuple[float, ...]
    physical: tuple[float, ...]
    substeps: int | None
    key: str
    score: float
    reason: str | None
    outcome: str
    phase: str = SWARM
    start: int | None = None
    batch: int | None = None
    role: str | None = None

    @property
    def failed(self) -> bool:
        """Whether the run failed or has no reduction (a column without a value is a scored
        run whose score is ``+inf``, not a failure)."""
        return self.outcome == KEY_FAILED or (self.reason is not None and not self.scored)

    @property
    def scored(self) -> bool:
        return self.reason is None or self.reason.startswith(NO_VALUE_PREFIX)

    def as_json(self, names: Sequence[str]) -> dict[str, Any]:
        return {
            "generation": self.generation,
            "phase": self.phase,
            "start": self.start,
            "batch": self.batch,
            "role": self.role,
            "set": self.set_name,
            "row_id": self.row_id,
            "unit": dict(zip(names, self.unit, strict=True)),
            "physical": dict(zip(names, self.physical, strict=True)),
            "substeps": self.substeps,
            "key": self.key,
            "score": number(self.score),
            "reason": self.reason,
        }


NO_VALUE_PREFIX = "no value in "
"""The start of a scored run's reason when a masked column has no value."""


def _float_or_none(value: float | None) -> float | None:
    return None if value is None else number(float(value))


def _by_name(values: Sequence[float] | None, names: Sequence[str]) -> dict[str, Any] | None:
    if values is None:
        return None
    return {name: number(float(v)) for name, v in zip(names, values, strict=True)}


@dataclass(frozen=True)
class PolishRecord:
    """One start's polish, as ``benchmark.json`` records it
    (:class:`mimic_bench.polish.TrustRegionPolish`): the start ``j`` from 1, the proposed sets of
    its batches (``-p01``, the start's re-read, first) with their inert seeds, and the polish's
    ``result``. ``names`` are the searched parameters, which name the held parameters and the
    projected gradient's components."""

    start: int
    sets: tuple[str, ...]
    inert_seeds: tuple[int, ...]
    result: TrrResult
    names: tuple[str, ...]

    def as_json(self) -> dict[str, Any]:
        result, names = self.result, self.names
        stop = result.stop
        best = result.best
        return {
            "start": self.start,
            "method": TRR_METHOD,
            "sets": list(self.sets),
            "inert_seeds": list(self.inert_seeds),
            "batches": result.batches,
            "evaluations": len(result.evaluations),
            "runs": result.runs,
            "delta": number(result.delta),
            "best": {
                "batch": best.batch,
                "iteration": best.iteration,
                "role": best.kind,
                "set": self.sets[best.batch - 1],
                "score": number(best.score),
            },
            "stop": {
                "reason": stop.reason,
                "converged": stop.converged,
                "delta": number(stop.delta),
                "predicted_top": _float_or_none(stop.predicted_top),
                "last_gains": [number(gain) for gain in stop.last_gains],
                "poised": stop.poised,
                "valued_fit": stop.valued_fit,
                "held": [names[d] for d in stop.held],
                "projected_gradient": _by_name(stop.projected_gradient, names),
            },
            "iterations": [
                {
                    "iteration": entry.iteration,
                    "delta": number(entry.delta),
                    "delta_next": number(entry.delta_next),
                    "poised": entry.poised,
                    "valued_fit": entry.valued_fit,
                    "repair": entry.repair,
                    "rungs": [number(rho) for rho in entry.rungs],
                    "on_sphere": list(entry.on_sphere),
                    "ladder": entry.ladder,
                    "held": [names[d] for d in entry.held],
                    "predicted_top": number(entry.predicted_top),
                    "improved": entry.improved,
                    "gain": number(entry.gain),
                    "source": entry.source,
                    "rung": entry.rung,
                    "score": number(entry.score),
                    "runs": entry.runs,
                    "projected_gradient": _by_name(entry.projected_gradient, names),
                }
                for entry in result.iterations
            ],
        }


@dataclass(frozen=True)
class SwarmRun:
    """One search, as :func:`run_searches` returns it: its swarm phase, its polishes and its best.
    ``hash`` is ``<g>`` and ``polish_hash`` ``<p>`` of its set names; ``sets`` and ``inert_seeds``
    are the swarm phase's, one per generation; ``starts`` are the swarm's start points (unit
    coordinates, clipped to the box); ``polish_starts`` pairs each start ``j`` with its swarm point;
    ``best_from`` is ``swarm`` or ``start <j>``.

    Attributes:
        history: Every evaluation in canonical order: the swarm phase by generation and row, then
            each start by batch and row.
        best: The evaluation with the lowest score, the earliest in canonical order on a tie, so a
            swarm point over a polish's re-read of it.
        shortfall: The starts asked for less those the polish start rule found.
    """

    seed: int
    size: int
    generations: int
    bounds: tuple[tuple[float, float], ...]
    substeps: int
    hash: str
    polish_hash: str
    sets: tuple[str, ...]
    starts: tuple[tuple[float, ...], ...]
    inert_seeds: tuple[int, ...]
    names: tuple[str, ...]
    history: tuple[SwarmPoint, ...]
    best: SwarmPoint
    polish_starts: tuple[tuple[int, SwarmPoint], ...]
    shortfall: int
    polishes: tuple[PolishRecord, ...]
    best_from: str

    @property
    def failed(self) -> tuple[SwarmPoint, ...]:
        """The evaluations whose run failed or has no reduction, in canonical order."""
        return tuple(point for point in self.history if point.failed)

    def as_json(self) -> dict[str, Any]:
        return {
            "seed": self.seed,
            "size": self.size,
            "generations": self.generations,
            "bounds": [list(pair) for pair in self.bounds],
            "substeps": self.substeps,
            "swarm_sha256_12": self.hash,
            "polish_sha256_12": self.polish_hash,
            "sets": list(self.sets),
            "inert_seeds": list(self.inert_seeds),
            "starts": [list(point) for point in self.starts],
            "best": self.best.as_json(self.names),
            "best_from": self.best_from,
            "failed": [
                {"key": p.key, "set": p.set_name, "row_id": p.row_id, "reason": p.reason}
                for p in self.failed
            ],
            "polish_starts": [
                {
                    "start": start,
                    "generation": point.generation,
                    "set": point.set_name,
                    "row_id": point.row_id,
                    "key": point.key,
                    "score": number(point.score),
                    "unit": dict(zip(self.names, point.unit, strict=True)),
                }
                for start, point in self.polish_starts
            ],
            "polish_shortfall": self.shortfall,
            "polishes": [record.as_json() for record in self.polishes],
            "history": [point.as_json(self.names) for point in self.history],
        }


SEARCH_DOMAIN = "unit_cube"
"""The domain every search runs in, recorded under ``settings.search.domain``."""

FACE_TOLERANCE = 0.01
"""How near a face of the unit cube a coordinate lies to count as on it, in the unit range."""


def faces_of(unit: Sequence[float], names: Sequence[str]) -> dict[str, str | None]:
    """The face of the search box each parameter sits on: ``"lower"`` (its unit coordinate at most
    :data:`FACE_TOLERANCE`), ``"upper"`` (at least ``1 - FACE_TOLERANCE``) or None."""
    return {
        name: (
            "lower" if value <= FACE_TOLERANCE else "upper" if value >= 1 - FACE_TOLERANCE else None
        )
        for name, value in zip(names, unit, strict=True)
    }


def search_settings(starts: int, separation: float) -> dict[str, Any]:
    """The search's settings as ``benchmark.json`` records them under ``search``: the domain
    searched (``unit_cube``, the whole unit cube and not the region's bounding box), the polish
    start rule's version, ``k``, separation, floors and metric version
    (:data:`mimic_bench.search.GATE_METRIC_VERSION`, the version of the distances it judges by).
    The benchmark's settings hash covers them."""
    return {
        "domain": SEARCH_DOMAIN,
        "start_rule_version": POLISH_START_RULE_VERSION,
        "starts": int(starts),
        "separation": float(separation),
        "width_floor": WIDTH_FLOOR,
        "unit_floor": UNIT_FLOOR,
        "metric_version": GATE_METRIC_VERSION,
    }


def polish_settings(max_iterations: int, max_runs: int) -> dict[str, Any]:
    """The polish's settings as ``benchmark.json`` records them under ``polish``: its method,
    version, constants and caps."""
    return {
        "method": TRR_METHOD,
        "version": TRR_VERSION,
        "constants": _polish_constants(),
        "max_iterations": int(max_iterations),
        "max_runs": int(max_runs),
    }


def _polish_constants() -> dict[str, Any]:
    return {
        name: list(value) if isinstance(value, tuple) else value
        for name, value in TRR_CONSTANTS.items()
    }


def swarm_hash(
    fit_identity: str,
    region_sha256: str,
    posterior_sha256: str,
    size: int,
    generations: int,
    bounds: Sequence[Sequence[float]],
) -> str:
    """``<g>``: the first 12 hex digits of the SHA-256 of the canonical JSON of the fit-definition
    identity, the region and posterior files' SHA-256 and the swarm's own settings (size,
    generations, bounds and the particle start rule's version,
    :data:`mimic_bench.swarm.START_RULE_VERSION`), so swarms of other settings or another start
    rule never reuse each other's sets by name. It leaves out every polish setting and the run keys
    (the executable, inputs and reducer set), which the benchmark's own hash covers: after a rebuild
    or changed trees the same seeds reuse the stored sets and stop where a batch diverges, so such
    a benchmark needs new ``--seeds``."""
    document = {
        "fit_identity": fit_identity,
        "region_sha256": region_sha256,
        "posterior_sha256": posterior_sha256,
        "settings": {
            "size": int(size),
            "generations": int(generations),
            "bounds": [[float(low), float(high)] for low, high in bounds],
            "start_rule": START_RULE_VERSION,
        },
    }
    return hashlib.sha256(canonical_json(document).encode("utf-8")).hexdigest()[:12]


def polish_hash(
    swarm_hash12: str, posterior_sha256: str, width_threshold: float, separation: float
) -> str:
    """``<p>``: the first 12 hex digits of the SHA-256 of the canonical JSON of ``<g>``
    (:func:`swarm_hash`), the polish's method, version and constants, the polish start rule's
    version, separation and floors, the width threshold (which classifies the parameters the start
    rule judges) and the posterior's SHA-256 (whose widths it divides by), and nothing else. It
    leaves out ``k`` and the polish's caps, so benchmarks that differ only in them share their
    sets (module docstring). The distances the start rule judges by are covered by its version: a
    new metric version (:data:`mimic_bench.search.GATE_METRIC_VERSION`) takes a new start rule
    version."""
    document = {
        "swarm_sha256_12": swarm_hash12,
        "posterior_sha256": posterior_sha256,
        "width_threshold": float(width_threshold),
        "polish": {"method": TRR_METHOD, "version": TRR_VERSION, "constants": _polish_constants()},
        "start_rule": {
            "version": POLISH_START_RULE_VERSION,
            "separation": float(separation),
            "width_floor": WIDTH_FLOOR,
            "unit_floor": UNIT_FLOOR,
        },
    }
    return hashlib.sha256(canonical_json(document).encode("utf-8")).hexdigest()[:12]


def swarm_set_name(hash12: str, seed: int, generation: int) -> str:
    """``sw-<g>-s<seed>-g<NN>``, ``NN`` the generation from 01 (the start batch)."""
    return f"{SET_PREFIX}-{hash12}-s{seed}-g{generation:02d}"


def polish_set_name(hash12: str, seed: int, start: int, batch: int) -> str:
    """``sw-<p>-s<seed>-k<j>-p<NN>``, ``j`` the start from 1 and ``NN`` its polish batch from 01
    (the start's re-read).

    Raises:
        BenchmarkError: If ``batch`` is outside [1, 99] (two digits).
    """
    if not 1 <= batch <= 99:
        raise BenchmarkError(f"polish batch {batch} is not numbered with two digits (01 to 99)")
    return f"{SET_PREFIX}-{hash12}-s{seed}-k{start}-p{batch:02d}"


def check_search_settings(starts: Any, separation: Any, max_iterations: Any, max_runs: Any) -> None:
    """Refuse ``--starts`` below 1, a ``--start-separation`` that is not a positive finite number,
    ``--polish-max-iterations`` outside [1, :data:`MAX_POLISH_ITERATIONS`] and
    ``--polish-max-runs`` below 1.

    Raises:
        BenchmarkError: As described.
    """
    for flag, value, low, high in (
        ("--starts", starts, 1, None),
        ("--polish-max-iterations", max_iterations, 1, MAX_POLISH_ITERATIONS),
        ("--polish-max-runs", max_runs, 1, None),
    ):
        if (
            isinstance(value, bool)
            or not isinstance(value, int)
            or value < low
            or (high is not None and value > high)
        ):
            span = f"in [{low}, {high}]" if high is not None else f"of at least {low}"
            why = ""
            if flag == "--polish-max-iterations":
                why = " (a polish's 1 + 2N batches are numbered -p01 to -p99)"
            raise BenchmarkError(f"{flag} must be an integer {span}{why}, found {value!r}")
    if (
        isinstance(separation, bool)
        or not isinstance(separation, (int, float))
        or not math.isfinite(separation)
        or separation <= 0
    ):
        raise BenchmarkError(
            f"--start-separation must be a positive number of gate units, found {separation!r}"
        )


def check_swarm_settings(seed: Any, size: Any, generations: Any) -> None:
    """Refuse a seed outside [0, :data:`SEED_MAX`], a size below 1 or a number of generations
    outside [1, :data:`MAX_GENERATIONS`].

    Raises:
        BenchmarkError: As described.
    """
    for name, value, low, high in (
        ("seed", seed, 0, SEED_MAX),
        ("size", size, 1, None),
        ("generations", generations, 1, MAX_GENERATIONS),
    ):
        if (
            isinstance(value, bool)
            or not isinstance(value, int)
            or value < low
            or (high is not None and value > high)
        ):
            span = f"[{low}, {high}]" if high is not None else f"at least {low}"
            raise BenchmarkError(f"swarm {name} must be an integer {span}, found {value!r}")


def drawn_substeps(spec: CalibrationSpec, substeps: int, mapping: int) -> list[float]:
    """The drawn SubSteps coordinate that maps back to ``substeps`` exactly under a design mapping
    (:func:`~mimic_bench.design.substeps_drawn_unit`; none when the spec does not vary SubSteps)."""
    if spec.substeps is None or spec.substeps.range is None:
        return []
    low, high = spec.substeps.range
    return [substeps_drawn_unit(low, high, substeps, mapping)]


def _failure_reason(store: Path, key: str, fallback: str | None) -> str:
    """A failed key's reason from the store's record of its latest attempt (the same text on a
    rerun, where the key is skipped), else the run command's own. A record that cannot be read,
    or whose attempts cannot be, gives the store's ``unreadable run record`` or ``malformed run
    record`` reason (:func:`mimic_bench.store.unreadable_record`,
    :func:`mimic_bench.store.malformed_record`), the record named relative to the store, so the
    reason ``benchmark.json`` records is the same however the store's path is spelled. A key the
    round itself failed as an unreadable record (``fallback`` is the store's reason for it, the
    store spelled as here) keeps that diagnosis, whatever this later reading of the record finds."""
    diagnosed = f"{key}: {UNREADABLE_RECORD}: {Path(store) / RUNS / key / RECORD} ("
    if fallback is not None and fallback.startswith(diagnosed):
        problem = fallback[len(diagnosed) :].split("); ", 1)[0]
        return unreadable_record(store, key, problem, relative=True)
    record, problem = load_record(store, key)
    if problem is not None:
        return unreadable_record(store, key, problem, relative=True)
    if record is None:
        return fallback or "failed"
    malformed = malformed_record(store, key, record, relative=True)
    if malformed is not None:
        return malformed
    attempt = record["attempts"][-1]
    failures = "; ".join(attempt.get("failures") or []) or "no failure recorded"
    return f"{attempt['status']}: {failures}"


KEY_FIELDS = ("executable_sha256", "inputs_sha256", "reducer_set_identity")
"""What fixes a benchmark's run keys (:func:`planned_keys`)."""


def planned_keys(spec: CalibrationSpec) -> dict[str, str]:
    """The executable's SHA-256, ``inputs_sha256`` and the reducer-set identity the run command
    would plan its keys with now (:func:`mimic_bench.store_inputs.prepare_inputs`; the caller holds
    the store lock).

    Raises:
        StoreError, RunFileError, CaptureError, StatisticError: As ``prepare_inputs``.
        TreeLayoutError: If the run's ``tree_type`` is one whose tree files the bench cannot name.
    """
    inputs = prepare_inputs(spec, spec.store / INPUTS_HASH_CACHE)
    return {
        "executable_sha256": inputs.executable_sha256,
        "inputs_sha256": inputs.inputs_sha256,
        "reducer_set_identity": reducer_set_identity(spec, inputs.helpers),
    }


@dataclass(frozen=True)
class SearchRuns:
    """What :func:`run_searches` returns: each search in seed order, the ``rounds`` run
    (:func:`~mimic_bench.store.run_round` calls) and the ``outcomes`` over every round, the distinct
    keys it ``verified`` (ran or reduced), ``reused`` or found ``failed``.

    Attributes:
        rounds, outcomes: Printed, not written to ``benchmark.json``, since they depend on the
            schedule.
    """

    searches: tuple[SwarmRun, ...]
    rounds: int
    outcomes: Mapping[str, int]


@dataclass
class _SearchState:
    """One search's state while :func:`run_searches` drives it."""

    seed: int
    search: Search
    points: dict[tuple[int, int, int], SwarmPoint] = dataclasses.field(default_factory=dict)
    sets: list[str] = dataclasses.field(default_factory=list)
    inert_seeds: list[int] = dataclasses.field(default_factory=list)
    polish_sets: dict[int, list[str]] = dataclasses.field(default_factory=dict)
    polish_seeds: dict[int, list[int]] = dataclasses.field(default_factory=dict)


@dataclass(frozen=True)
class _Entry:
    """One batch of a round: its search, the batch, and the set it is stored as."""

    state: _SearchState
    batch: SearchBatch
    name: str
    design: SobolDesign | None
    provenance: Mapping[str, Any]

    @property
    def where(self) -> str:
        if self.batch.phase == SWARM:
            return f"generation {self.batch.batch}"
        return f"start {self.batch.start} polish batch {self.batch.batch:02d}"


def _stopped(
    entry: _Entry, why: str, stored: int, round_number: int | None = None
) -> BenchmarkStopped:
    """The :class:`BenchmarkStopped` for a stop at ``entry`` (the round's first set when the stop
    is the round's, not one set's: ``round_number`` then names the round)."""
    where = entry.where
    if round_number is not None:
        where += f" (round {round_number}, its first set)"
    return BenchmarkStopped(f"search seed {entry.state.seed} stopped at {where}: {why}", stored)


def run_searches(
    spec: CalibrationSpec,
    store: Path,
    fit: FitDefinition,
    region: RegionRecord,
    posterior: PosteriorRecord,
    seeds: Sequence[int],
    size: int | None = None,
    generations: int = DEFAULT_GENERATIONS,
    *,
    starts: int = DEFAULT_STARTS,
    start_separation: float = DEFAULT_SEPARATION,
    polish_max_iterations: int = DEFAULT_POLISH_MAX_ITERATIONS,
    polish_max_runs: int = DEFAULT_POLISH_MAX_RUNS,
    width_threshold: float = DEFAULT_WIDTH_THRESHOLD,
    r_threshold: float = DEFAULT_R_THRESHOLD,
    workers: int = 8,
    timeout_s: float = RUN_TIMEOUT_S,
    run_keys: Mapping[str, str] | None = None,
    run_inputs: Mapping[str, str] | None = None,
    schedule: str = LOCKSTEP,
    report: Callable[[str], None] = print,
) -> SearchRuns:
    """Run one search per seed on the real model, in the rounds the module docstring describes.
    The caller must not hold the store lock (it is not re-entrant).

    Args:
        spec: The loaded calibration spec (its store receives the sets and runs).
        store: The run store; must be ``spec.store``.
        fit: The fit definition the runs are scored under.
        region: The region (:func:`load_region_inputs`).
        posterior: Its posterior, whose draws the swarms' starts are drawn from and whose widths
            and classification the polish start rule judges distances with.
        seeds: The searches' seeds, one or more, distinct, each in [0, :data:`SEED_MAX`].
        size: Particles (:func:`default_size` when None).
        generations: Batches of each swarm, the start batch counted as the first.
        starts: The polished starts per search, ``k``, at least 1.
        start_separation: The polish start rule's separation in gate units, positive.
        polish_max_iterations: Each polish's iterations cap, in [1,
            :data:`MAX_POLISH_ITERATIONS`].
        polish_max_runs: Each polish's runs cap, at least 1.
        width_threshold, r_threshold: The classification's thresholds
            (:func:`posterior_classes`): the width threshold sets which parameters are
            constrained, whose distances the start rule judges.
        workers: Runs at once.
        timeout_s: Seconds one run may take.
        run_keys: What the run keys must be planned with (:func:`planned_keys`; computed here,
            holding the lock, when None); every round is checked against it, and against the
            binary's own SHA-256 as hashed when the searches start, so a binary switched between
            rounds stops them even when both binaries are members of the store's lineage.
        run_inputs: The run-time inputs the caller read
            (:func:`~mimic_bench.store_inputs.run_time_inputs`), or None; every round is checked
            against them.
        schedule: :data:`LOCKSTEP` (every unstopped search's next batches in one round) or
            :data:`ONE_AFTER_ANOTHER` (each search's rounds alone, one search after another). The
            searches' batches, sets, runs and records are the same either way; only the rounds
            differ.
        report: Where progress lines go.

    Returns:
        The :class:`SearchRuns`.

    Raises:
        BenchmarkError: If a setting is refused, or ``fit`` is a check definition (never an
            objective).
        BenchmarkInterrupted: If SIGINT or SIGTERM halted a round's runs.
        BenchmarkStopped: If a round cannot go on (the module docstring's Stops): a store or
            reader refusal (its cause chained, :attr:`BenchmarkStopped.stored` the sets of the
            rounds stored before it) or a fatal error of the run.
        ValueError: If ``store`` is not the spec's store or ``schedule`` is unknown (a caller's
            fault).
    """
    refuse_check_definition(fit, "run_searches()")
    if Path(store) != Path(spec.store):
        raise ValueError(f"store {store} is not the spec's store {spec.store}")
    if schedule not in SCHEDULES:
        raise ValueError(f"schedule {schedule!r} is not one of {SCHEDULES}")
    store = Path(store)
    dimension = len(region.names)
    size = default_size(dimension) if size is None else size
    seeds = tuple(seeds)
    if not seeds or len(set(seeds)) != len(seeds):
        raise BenchmarkError(f"the searches' seeds must be one or more distinct seeds: {seeds}")
    for seed in seeds:
        check_swarm_settings(seed, size, generations)
    check_search_settings(starts, start_separation, polish_max_iterations, polish_max_runs)
    check_region_substeps(spec, region.substeps, str(region.path))
    if run_keys is None:
        with StoreLock(store):
            run_keys = planned_keys(spec)
    run_keys = dict(run_keys)
    expected = {field_name: run_keys[field_name] for field_name in KEY_FIELDS}
    # The binary itself too, so a switch between two members of the store's lineage stops the
    # rounds; the keys keep the canonical executable.
    expected["binary_sha256"] = file_sha256(Path(spec.repo_root).resolve() / EXECUTABLE)
    identity = run_keys["reducer_set_identity"]
    bounds = ((0.0, 1.0),) * dimension
    summary, classes = posterior_classes(
        posterior, spec.parameters.searched, width_threshold, r_threshold
    )
    widths = [entry.interval(AGREEMENT_LEVEL).width for entry in summary.parameters]
    constrained = [entry.constrained for entry in classes]
    hash12 = swarm_hash(fit.identity, region.sha256, posterior.sha256, size, generations, bounds)
    polish12 = polish_hash(hash12, posterior.sha256, width_threshold, start_separation)
    states = [
        _SearchState(
            seed,
            Search(
                bounds,
                posterior.samples,
                widths,
                constrained,
                seed=seed,
                size=size,
                generations=generations,
                starts=starts,
                separation=start_separation,
                max_iterations=polish_max_iterations,
                max_runs=polish_max_runs,
            ),
        )
        for seed in seeds
    ]
    settings = {"size": size, "generations": generations, "bounds": [list(b) for b in bounds]}
    names = tuple(f"u_{name}" for name in region.names)
    statistics = [statistic.name for statistic in fit.statistics]
    masked = sum(len(statistic.observed) for statistic in fit.statistics)
    stored = 0
    rounds = 0
    outcomes: dict[str, int] = {}

    def entry_of(state: _SearchState, batch: SearchBatch) -> _Entry:
        """The batch's set: its name, design and provenance (the design None when it is
        refused; the refusal is raised by :func:`round_of`)."""
        provenance: dict[str, Any] = {
            "source": str(region.path),
            "sha256": region.sha256,
            "posterior": {"file": str(posterior.path), "sha256": posterior.sha256},
            "fit_identity": fit.identity,
            "seed": state.seed,
        }
        if batch.phase == SWARM:
            name = swarm_set_name(hash12, state.seed, batch.batch)
            provenance["generation"] = batch.batch
        else:
            name = polish_set_name(polish12, state.seed, batch.start, batch.batch)
            provenance.update(
                phase=POLISH,
                polish_sha256_12=polish12,
                start=batch.start,
                polish_batch=batch.batch,
                iteration=batch.iteration,
                role=batch.role,
            )
        provenance["inert_seed"] = batch.inert_seed
        provenance["settings"] = {**settings, "substeps": region.substeps}
        # A set already stored is rebuilt under its own mapping, a new one under the current.
        mapping = resolve_mapping(recorded_mapping(spec.store, name))
        drawn = drawn_substeps(spec, region.substeps, mapping)
        rows = [[*point, *drawn] for point in batch.points.tolist()]
        design = proposed_design(spec, name, rows, batch.inert_seed, mapping)
        _check_substeps(spec, design, region.substeps)
        return _Entry(state, batch, name, design, provenance)

    def round_of(chosen: Sequence[_SearchState]) -> None:
        """Ask each chosen search for its next batches, run them as one round, and tell each
        search its batches' scores and residuals."""
        nonlocal stored, rounds
        entries: list[_Entry] = []
        for state in chosen:
            for batch in state.search.ask():
                try:
                    entries.append(entry_of(state, batch))
                except (ValueError, StoreError) as exc:
                    placeholder = _Entry(state, batch, "", None, {})
                    why = f"{type(exc).__name__}: {exc}"
                    raise _stopped(placeholder, why, stored) from exc
        if not entries:
            return
        rounds += 1
        first = entries[0]
        try:
            outcome = run_round(
                spec,
                [RoundSet(entry.name, entry.design, entry.provenance) for entry in entries],
                workers=workers,
                timeout_s=timeout_s,
                expected_planned_with=expected,
                expected_run_inputs=run_inputs,
                reuse_failures=True,
                report=report,
            )
        except RoundSetError as exc:
            entry = next((e for e in entries if e.name == exc.set_name), first)
            raise _stopped(entry, _refused_set_why(store, entry, exc), stored) from exc
        except (RunInputsChanged, BinaryChanged) as exc:  # the run keys are unchanged
            raise _stopped(first, str(exc), stored, rounds) from exc
        except PlannedKeysChanged as exc:
            why = f"{exc}; a benchmark whose run keys change needs new --seeds"
            raise _stopped(first, why, stored, rounds) from exc
        except (ValueError, StoreError) as exc:
            raise _stopped(first, f"{type(exc).__name__}: {exc}", stored, rounds) from exc
        if outcome.interrupted:
            raise BenchmarkInterrupted(
                f"search seed {first.state.seed}: interrupted at round {rounds} ({first.where}, "
                f"set {first.name})"
            )
        stored += len(entries)
        for key_outcome in outcome.keys.values():
            outcomes[key_outcome.outcome] = outcomes.get(key_outcome.outcome, 0) + 1
        for entry in entries:
            ran = outcome.sets[entry.name]
            failed_keys = any(e.outcome == KEY_FAILED for e in ran.keys.values())
            if ran.errors or (ran.status != EXIT_OK and not failed_keys):
                why = "; ".join(ran.errors) or f"exit status {ran.status}"
                raise _stopped(entry, f"the run of set {entry.name} stopped: {why}", stored)
        read: dict[str, RunColumns | str] = {}
        try:
            with StoreLock(store):
                for entry in entries:
                    ran = outcome.sets[entry.name]
                    for _, key in ran.rows:
                        if key in read:
                            continue
                        if ran.keys[key].outcome == KEY_FAILED:
                            read[key] = _failure_reason(store, key, ran.keys[key].reason)
                            continue
                        try:
                            read[key] = run_columns(
                                spec, store, key, statistics, reducer_identity=identity
                            )
                        except TrainingError as exc:
                            read[key] = str(exc)
        except (ValueError, StoreError) as exc:
            raise _stopped(first, f"{type(exc).__name__}: {exc}", stored, rounds) from exc
        told: dict[int, tuple[list, list]] = {}
        for entry in entries:
            scores, residuals = _score_batch(
                entry, outcome.sets[entry.name], read, fit, spec, names, region.names, masked
            )
            values = [point.score for point in scores]
            batch = entry.batch
            if batch.phase == SWARM:
                what = f"generation {batch.batch}/{generations}"
            else:
                what = f"start {batch.start} polish batch {batch.batch:02d} ({batch.role})"
            report(
                f"search seed {entry.state.seed} {what} ({entry.name}): best score "
                f"{min(values):.6g}"
            )
            pair = told.setdefault(id(entry.state), ([], []))
            pair[0].append(values)
            pair[1].append(residuals)
        for state in chosen:
            if id(state) in told:
                state.search.tell(*told[id(state)])

    if schedule == LOCKSTEP:
        while active := [state for state in states if not state.search.done]:
            round_of(active)
    else:
        for state in states:
            while not state.search.done:
                round_of([state])
    searches = tuple(
        _search_run(
            state, size, generations, bounds, region.substeps, hash12, polish12, region.names
        )
        for state in states
    )
    return SearchRuns(searches, rounds, dict(sorted(outcomes.items())))


def _refused_set_why(store: Path, entry: _Entry, exc: Exception) -> str:
    """Why a round refused ``entry``'s set (:class:`~mimic_bench.store.RoundSetError`)."""
    if (store / DESIGNS / f"{entry.name}.json").exists():
        if entry.batch.phase == SWARM and entry.batch.batch == 1:
            cause = (
                "the stored set under its name holds other points: the design mapping (the "
                "spec) or the stored file changed since it was stored"
            )
        else:
            cause = (
                "the searches' inputs or an earlier batch's stored run outcomes changed since "
                "that set was stored"
            )
        return (
            f"the stored set {entry.name} differs from the one recomputed now: {cause}; use new "
            f"--seeds ({exc})"
        )
    return f"{type(exc).__name__}: {exc}"


def _score_batch(
    entry: _Entry,
    ran: Any,
    read: Mapping[str, RunColumns | str],
    fit: FitDefinition,
    spec: CalibrationSpec,
    names: Sequence[str],
    parameters: Sequence[str],
    masked: int,
) -> tuple[list[SwarmPoint], np.ndarray]:
    """Score one batch's rows: their :class:`SwarmPoint` (recorded in its search's state under
    its canonical key) and their weighted residuals, shape (rows, masked columns)."""
    state, batch = entry.state, entry.batch
    points, vectors = [], []
    for row_index, (row, (row_id, key)) in enumerate(zip(entry.design.rows, ran.rows, strict=True)):
        columns = read[key]
        if isinstance(columns, str):
            value, reason = math.inf, columns
            vector = np.full(masked, math.nan)
        else:
            result = score(fit, columns)
            value, reason = result.total, None
            vector = result.weighted_residuals
            if result.missing:
                labels = ", ".join(f"{s} {label}" for s, label in result.missing)
                reason = f"{NO_VALUE_PREFIX}{labels}"
        swarm = batch.phase == SWARM
        point = SwarmPoint(
            generation=batch.batch if swarm else None,
            set_name=entry.name,
            row_id=row_id,
            unit=tuple(float(row.value(n)) for n in names),
            physical=tuple(float(row.value(n)) for n in parameters),
            substeps=row_substeps(spec, row),
            key=key,
            score=value,
            reason=reason,
            outcome=ran.keys[key].outcome,
            phase=SWARM if swarm else POLISH,
            start=None if swarm else batch.start,
            batch=batch.batch,
            role=batch.role,
        )
        state.points[(0 if swarm else batch.start, batch.batch, row_index)] = point
        points.append(point)
        vectors.append(vector)
    if swarm:
        state.sets.append(entry.name)
        state.inert_seeds.append(batch.inert_seed)
    else:
        state.polish_sets.setdefault(batch.start, []).append(entry.name)
        state.polish_seeds.setdefault(batch.start, []).append(batch.inert_seed)
    return points, np.array(vectors, dtype=np.float64).reshape(len(points), masked)


def _search_run(
    state: _SearchState,
    size: int,
    generations: int,
    bounds: tuple[tuple[float, float], ...],
    substeps: int,
    hash12: str,
    polish12: str,
    names: tuple[str, ...],
) -> SwarmRun:
    """A finished search's :class:`SwarmRun`, its records in canonical order."""
    result = state.search.result()

    def point(evaluation) -> SwarmPoint:
        return state.points[canonical_key(evaluation)]

    return SwarmRun(
        seed=state.seed,
        size=size,
        generations=generations,
        bounds=bounds,
        substeps=substeps,
        hash=hash12,
        polish_hash=polish12,
        sets=tuple(state.sets),
        starts=tuple(tuple(float(v) for v in row) for row in state.search.particle_starts),
        inert_seeds=tuple(state.inert_seeds),
        names=names,
        history=tuple(point(evaluation) for evaluation in result.evaluations),
        best=point(result.best),
        polish_starts=tuple((start.start, point(start.evaluation)) for start in result.starts),
        shortfall=result.shortfall,
        polishes=tuple(
            PolishRecord(
                j,
                tuple(state.polish_sets.get(j, ())),
                tuple(state.polish_seeds.get(j, ())),
                polished,
                names,
            )
            for j, polished in enumerate(result.polishes, start=1)
        ),
        best_from=result.best_from,
    )


def row_substeps(spec: CalibrationSpec, row: Any) -> int | None:
    """A design row's SubSteps (None when the spec has none: the template's value runs)."""
    return None if spec.substeps is None else int(row.value(SUBSTEPS_COLUMN))


def check_region_substeps(spec: CalibrationSpec, substeps: int, where: str) -> None:
    """Refuse a region SubSteps value the spec's design rows cannot carry: with a range, the value
    a row's drawn coordinate for it maps back to (:func:`mimic_bench.design.proposed_cells`, both
    under the current design mapping); with a fixed value, that value; without ``substeps``, the
    template's held value when the spec records one.

    Raises:
        BenchmarkError: Naming the region, its value and the rows' value.
    """
    if spec.substeps is not None and spec.substeps.range is not None:
        mapping = resolve_mapping(None)
        units = [0.5] * len(spec.parameters.searched) + drawn_substeps(spec, substeps, mapping)
        carried = int(dict(proposed_cells(spec, units, 0.5, mapping))[SUBSTEPS_COLUMN])
    elif spec.substeps is not None:
        carried = int(spec.substeps.fixed)
    else:
        held = [h.value for h in spec.held_fixed if h.key == SUBSTEPS_KEY]
        if not held:
            return
        carried = int(held[0])
    if carried != substeps:
        raise BenchmarkError(
            f"{where}: the region was judged at SubSteps {substeps}, but the spec's rows run at "
            f"{carried}; its swarm cannot run at the region's value"
        )


def _check_substeps(spec: CalibrationSpec, design: SobolDesign, substeps: int) -> None:
    """Every row of a swarm's set runs at the region's SubSteps value (checked up front by
    :func:`check_region_substeps`; a refusal here too)."""
    if spec.substeps is None:
        return
    found = sorted({int(row.value(SUBSTEPS_COLUMN)) for row in design.rows})
    if found != [substeps]:
        raise BenchmarkError(
            f"set {design.set_name}: SubSteps {found}, not the region's {substeps}"
        )
