"""One search: a seeded particle swarm, then trust-region polishes of several of its points.

A search minimises a score over a box (one ``(low, high)`` per searched parameter, in the
parameters' unit coordinates) in two phases, through an ask/tell interface (:class:`Search`) that
never evaluates anything itself: each step gives the batches to evaluate and is told their scores
and residual vectors, so a caller can evaluate the batches of several searches together, and a
test can evaluate them in memory. It reads nothing but its arguments and what it is told: the
results of the batches it asked for.

**The swarm phase.** The particle swarm of :class:`mimic_bench.swarm.Swarm` (its particle start
rule, :data:`mimic_bench.swarm.START_RULE_VERSION`, and its update unchanged), ``size`` particles
for ``generations`` batches, the start batch counted as the first. Its starts are ``size``
distinct rows of ``draws`` (the posterior's draws over the searched parameters; drawn with
replacement only when there are fewer draws than particles), clipped to the box.

**The polish start rule** (:func:`choose_polish_starts`, version
:data:`POLISH_START_RULE_VERSION`; distinct from the swarm's particle start rule). The candidates
are the swarm phase's evaluations with a finite score, lowest first, the earlier in canonical order
on a tie. The first start is the lowest candidate; then, in turn, a candidate is taken when its
distance to every start already taken is both

* at least ``separation`` gate units (default :data:`DEFAULT_SEPARATION`): the gate distance of two
  points is the largest, over the judged parameters, of ``|delta u_d| / max(w_d, width_floor)``,
  ``w_d`` the parameter's 68% posterior interval width as a fraction of its searched range in the
  scale coordinate and ``width_floor`` :data:`WIDTH_FLOOR`; and
* at least ``unit_floor`` (:data:`UNIT_FLOOR`) as the largest ``|delta u_d|`` over the judged
  parameters,

until ``starts`` (``k``) are taken. The judged parameters are those classified constrained before
any run, or every searched parameter when none is. The gate distance is the agreement's metric:
a scale coordinate is affine in the unit coordinate, so a difference of scale coordinates divided
by the interval's width in the scale coordinate is the unit difference divided by the unit width.
Where no width floor binds, two points less than one gate unit apart agree in every judged
parameter as a pair; the floors keep starts apart where a posterior width is very narrow, since a
gate unit then shrinks to a distance over which the score cannot tell two points apart. Fewer
than ``k`` qualifying candidates is a shortfall, recorded and not an error. Each start depends
only on the candidates and the starts before it, so the first ``k`` starts are the same for every
larger ``k``.

**The polishes.** Each start ``j`` (from 1) is polished by a
:class:`mimic_bench.polish.TrustRegionPolish` driven by its ask/tell form, on the residual vectors
the search is told, with ``max_iterations`` and ``max_runs`` its caps. A polish is given only its
own points' residuals. A point it asks for that equals one of the search's swarm-phase points is
marked reused (:meth:`mimic_bench.polish.TrustRegionPolish.tell`): its run is one the search
already holds, and it does not count toward the polish's runs cap. Each polish depends only on its
start and the swarm phase's points, so start ``j``'s evaluations and records are the same whatever
``k`` is.

**Steps.** The swarm phase gives one step per generation, a batch of ``size`` points. Then every
polish is set up and each later step gives the next batch of every polish not yet stopped, in
start order (a search's polishes advance together, one batch each per step). A step's batches are
told together. The search is done when its last polish stops (at once, when no start qualifies).

**Canonical order** (:func:`canonical_key`): the swarm phase by generation, then row; then start
``j`` by batch, then row. The search's evaluations are reported in this order whatever order the
caller evaluated them in, and a tie between equal scores goes to the earlier.

**The search's best** is the lowest score of all its own evaluations, the earliest in canonical
order on a tie, so a polish's re-read of its start never displaces the swarm point it re-reads. It
records whether it came from the swarm or from start ``j``.

**Seeds** (:func:`seed_streams`). ``numpy.random.SeedSequence(seed).spawn(4)``: the swarm starts'
draws, the swarm's own draws (the first 32-bit state word seeds :class:`mimic_bench.swarm.Swarm`),
the swarm generations' inert-coordinate seeds, and a fourth stream spawned once more per start,
giving each start's polish batches their inert-coordinate seeds. ``spawn(4)``'s first three
children are ``spawn(3)``'s, so the swarm phase draws what a search without polishes drew; a
child's ``n``-th state word does not depend on how many are generated, and ``spawn(k)``'s first
children do not depend on ``k``, so start ``j``'s seeds are the same for every ``k``. The batch
numbered ``b`` (a generation from 1, or a polish batch from 1) takes its stream's ``b``-th state
word (:func:`inert_seed`). The search itself draws nothing for its polishes: they make no random
draw. The seeds are carried on each batch for a caller that stores the batch as a design.

Usage:
    search = Search(bounds, draws, widths, constrained, seed=4, size=18, generations=12)
    while batches := search.ask():
        evaluated = [evaluate(batch.points) for batch in batches]  # (scores, residuals) each
        search.tell([s for s, _ in evaluated], [r for _, r in evaluated])
    result = search.result()
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Callable, Sequence

import numpy as np
from mimic_bench.polish import (
    MAX_ITERATIONS,
    MAX_ITERATIONS_LIMIT,
    MAX_RUNS,
    TrrResult,
    TrustRegionPolish,
)
from mimic_bench.swarm import Swarm, SwarmError, SwarmResult, check_bounds

POLISH_START_RULE_VERSION = 2
"""The version of the polish start rule (:func:`choose_polish_starts`): its candidates, order,
distances and floors, and the widths it reads. A change to any of them changes which points a
search polishes, so it takes a new version. Version 2 reads the widths from the summary the
posterior records over its whole retained chain, where version 1 read them from the stored draws,
which are thinned when the retained chain is long."""

GATE_METRIC_VERSION = 1
"""The version of the distances the polish start rule judges candidates by (:func:`gate_distance`
and :func:`unit_distance`). A change to either takes a new version of this and, since it changes
which points a search polishes, of :data:`POLISH_START_RULE_VERSION` too."""

DEFAULT_STARTS = 3
"""The polished starts per search, ``k``, by default."""

DEFAULT_SEPARATION = 1.0
"""The least gate distance between two starts, in gate units, by default: starts closer than one
unit would, where no width floor binds, agree with each other as a pair in every judged parameter,
so a second start that near cannot lead the search anywhere the first does not."""

WIDTH_FLOOR = 0.05
"""The least width a gate unit divides by, as a fraction of the parameter's searched range: a
posterior interval narrower than this (a truncated or nearly degenerate parameter) would make a
gate unit shorter than the score can resolve, and the separation would pass near-duplicates."""

UNIT_FLOOR = 0.05
"""The least largest unit-coordinate difference between two starts over the judged parameters,
held independently of the width floor: a twentieth of each judged parameter's searched range, so
two starts are never closer than that in every judged parameter however narrow the posterior's
widths (and with them the gate unit) are, where two points that close would be polished over the
same ground. It is a length in unit coordinates, a fraction of the searched range; the polish
measures its trust radius in the search's box scaled to unit width, so in a box narrower than the
searched range the same floor is a longer distance to the polish."""

SEED_STREAMS = 4
"""The children :func:`seed_streams` spawns from a search's seed: starts, swarm, inert seeds of
the generations, and the per-start polish streams."""

SWARM = "swarm"
"""The phase of a swarm-phase evaluation or batch."""

POLISH = "polish"
"""The phase of a polish evaluation or batch."""

GENERATION = "generation"
"""The role of a swarm generation's batch and its evaluations. A polish batch's role is its kind,
``start``, ``repair`` or ``ladder``."""


class SearchError(ValueError):
    """Search arguments that cannot be used (a box, draws, widths, classes, seed, swarm settings,
    start rule settings or polish caps that are not usable), or scores and residuals told in
    another shape than the batches asked. A refusal of this library (the benchmark checks its own
    settings first)."""


@dataclass(frozen=True)
class SeedStreams:
    """A search's seed streams (:func:`seed_streams`).

    Attributes:
        starts: The stream that draws the swarm's starts from the draws.
        swarm: The stream whose first state word seeds the swarm.
        inert: The stream of the generations' inert-coordinate seeds.
        polish: One stream per start, in start order, of its polish batches' inert-coordinate seeds.
    """

    starts: np.random.SeedSequence
    swarm: np.random.SeedSequence
    inert: np.random.SeedSequence
    polish: tuple[np.random.SeedSequence, ...]


def seed_streams(seed: int, starts: int) -> SeedStreams:
    """A search's seed streams: ``SeedSequence(seed).spawn(4)``, the fourth spawned once more into
    ``starts`` per-start streams. Each call builds its sequences afresh (a ``SeedSequence`` spawns
    new children on every call), so equal arguments give equal streams.

    Raises:
        SearchError: If ``seed`` is not a non-negative integer or ``starts`` is negative.
    """
    seed = _integer(seed, "seed", 0)
    starts = _integer(starts, "starts", 0)
    children = np.random.SeedSequence(seed).spawn(SEED_STREAMS)
    return SeedStreams(children[0], children[1], children[2], tuple(children[3].spawn(starts)))


def inert_seed(stream: np.random.SeedSequence, batch: int) -> int:
    """The inert-coordinate seed of the batch numbered ``batch`` (from 1) on ``stream``: its
    ``batch``-th 32-bit state word, the same however many words are generated."""
    batch = _integer(batch, "batch", 1)
    return int(stream.generate_state(batch, dtype=np.uint32)[batch - 1])


@dataclass(frozen=True)
class SearchBatch:
    """A batch a :class:`Search` asks to be evaluated.

    Attributes:
        phase: :data:`SWARM` or :data:`POLISH`.
        role: :data:`GENERATION` for a swarm batch; the polish batch's kind otherwise.
        start: The polish's start ``j`` (from 1); None for a swarm batch.
        batch: The generation (from 1, the start batch first) or the polish's batch (from 1, the
            start's re-read first).
        iteration: The polish iteration that asked for it (0 for the re-read); None for a swarm
            batch.
        inert_seed: The batch's inert-coordinate seed (see the module docstring).
        points: The points, shape (n, dimensions), in the box's coordinates.
    """

    phase: str
    role: str
    start: int | None
    batch: int
    iteration: int | None
    inert_seed: int
    points: np.ndarray = field(repr=False)


@dataclass(frozen=True)
class SearchEvaluation:
    """One evaluated point of a search.

    Attributes:
        phase: :data:`SWARM` or :data:`POLISH`.
        role: As :attr:`SearchBatch.role`.
        start: The polish's start ``j``; None for a swarm point.
        batch: As :attr:`SearchBatch.batch`.
        row: The point's row in its batch (a swarm point's particle).
        iteration: As :attr:`SearchBatch.iteration`.
        point: The point, in the box's coordinates.
        score: The score told for it (``+inf`` for NaN: a point without a value).
        reused: For a polish point, whether it equals one of the search's swarm-phase points (its
            run is one the search already holds); False for a swarm point.
    """

    phase: str
    role: str
    start: int | None
    batch: int
    row: int
    iteration: int | None
    point: tuple[float, ...]
    score: float
    reused: bool = False

    @property
    def generation(self) -> int | None:
        """The swarm generation (from 1); None for a polish point."""
        return self.batch if self.phase == SWARM else None


def canonical_key(evaluation: SearchEvaluation) -> tuple[int, int, int]:
    """The evaluation's place in its search's canonical order: the swarm phase by generation and
    row, then each start ``j`` by batch and row. (Across searches, the search's own position comes
    first.)"""
    if evaluation.phase == SWARM:
        return (0, evaluation.batch, evaluation.row)
    return (int(evaluation.start), evaluation.batch, evaluation.row)


def canonical_order(evaluations: Sequence[SearchEvaluation]) -> tuple[SearchEvaluation, ...]:
    """``evaluations`` in canonical order (:func:`canonical_key`)."""
    return tuple(sorted(evaluations, key=canonical_key))


@dataclass(frozen=True)
class PolishStartChoice:
    """What :func:`choose_polish_starts` returns.

    Attributes:
        indices: The starts, as indices into the candidates' points, in the order taken.
        shortfall: ``k`` less the starts taken (0 when ``k`` were found).
    """

    indices: tuple[int, ...]
    shortfall: int


def judged_dimensions(constrained: Sequence[bool]) -> np.ndarray:
    """The dimensions the start rule's distances are taken over: the constrained ones, or every
    one when none is."""
    mask = np.asarray(constrained, dtype=bool)
    return mask if np.any(mask) else np.ones_like(mask)


def gate_distance(
    a: Sequence[float],
    b: Sequence[float],
    widths: Sequence[float],
    constrained: Sequence[bool],
    width_floor: float = WIDTH_FLOOR,
) -> float:
    """The gate distance of ``a`` and ``b`` in gate units: the largest, over the judged dimensions
    (:func:`judged_dimensions`), of ``|a_d - b_d| / max(widths_d, width_floor)``, with ``widths``
    the 68% interval widths as fractions of the searched ranges. Where that unit is zero (a zero
    width with no floor), a zero difference counts as 0 and any other as infinitely far: two points
    equal in a dimension do not differ in it, whatever its unit."""
    judged = judged_dimensions(constrained)
    difference = np.abs(np.asarray(a, dtype=np.float64) - np.asarray(b, dtype=np.float64))
    unit = np.maximum(np.asarray(widths, dtype=np.float64), width_floor)
    positive = unit > 0.0
    ratio = np.where(
        positive,
        difference / np.where(positive, unit, 1.0),
        np.where(difference > 0.0, math.inf, 0.0),
    )
    return float(np.max(ratio[judged]))


def unit_distance(a: Sequence[float], b: Sequence[float], constrained: Sequence[bool]) -> float:
    """The largest ``|a_d - b_d|`` over the judged dimensions (:func:`judged_dimensions`)."""
    judged = judged_dimensions(constrained)
    difference = np.abs(np.asarray(a, dtype=np.float64) - np.asarray(b, dtype=np.float64))
    return float(np.max(difference[judged]))


def choose_polish_starts(
    points: Sequence[Sequence[float]],
    scores: Sequence[float],
    k: int,
    widths: Sequence[float],
    constrained: Sequence[bool],
    *,
    separation: float = DEFAULT_SEPARATION,
    width_floor: float = WIDTH_FLOOR,
    unit_floor: float = UNIT_FLOOR,
) -> PolishStartChoice:
    """The polish start rule (see the module docstring) on candidates given in canonical order.

    Args:
        points: The candidates' points, shape (n, dimensions), in canonical order.
        scores: Their scores; a non-finite score (no value) is not a candidate.
        k: The starts wanted, at least 1.
        widths: Each dimension's 68% interval width as a fraction of its searched range.
        constrained: Each dimension's class: True when constrained.
        separation: The least gate distance, in gate units, at least 0.
        width_floor: The least width a gate unit divides by, at least 0.
        unit_floor: The least largest unit difference, at least 0.

    Returns:
        The :class:`PolishStartChoice`.

    Raises:
        SearchError: If an argument is refused.
    """
    P = _points(points, "points")
    n, dimension = P.shape
    values = _vector(scores, "scores", n, allow_nan=True)
    k = _integer(k, "k", 1)
    widths, mask = _classes(widths, constrained, dimension)
    separation = _non_negative(separation, "separation")
    width_floor = _non_negative(width_floor, "width_floor")
    unit_floor = _non_negative(unit_floor, "unit_floor")
    candidates = [i for i in np.argsort(values, kind="stable") if math.isfinite(values[i])]
    taken: list[int] = []
    for i in candidates:
        if len(taken) == k:
            break
        if all(
            gate_distance(P[i], P[j], widths, mask, width_floor) >= separation
            and unit_distance(P[i], P[j], mask) >= unit_floor
            for j in taken
        ):
            taken.append(int(i))
    return PolishStartChoice(tuple(taken), k - len(taken))


@dataclass(frozen=True)
class PolishStart:
    """One polish start: the swarm-phase evaluation it is.

    Attributes:
        start: Its index ``j``, from 1.
        evaluation: The swarm-phase evaluation (its generation, row, point and score).
    """

    start: int
    evaluation: SearchEvaluation


@dataclass(frozen=True)
class SearchResult:
    """What a :class:`Search` gives when it is done.

    Attributes:
        seed: The search's seed.
        evaluations: Every evaluation, in canonical order.
        swarm: The swarm phase's result (:class:`mimic_bench.swarm.SwarmResult`; its generations
            numbered from 0).
        starts: The polish starts, in start order.
        shortfall: The starts wanted less those found.
        polishes: Each start's polish result, in start order.
        best: The lowest-scoring evaluation, the earliest in canonical order on a tie.
    """

    seed: int
    evaluations: tuple[SearchEvaluation, ...] = field(repr=False)
    swarm: SwarmResult = field(repr=False)
    starts: tuple[PolishStart, ...]
    shortfall: int
    polishes: tuple[TrrResult, ...] = field(repr=False)
    best: SearchEvaluation

    @property
    def best_from(self) -> str:
        """Where the best came from: :data:`SWARM`, or ``start <j>``."""
        return SWARM if self.best.phase == SWARM else f"start {self.best.start}"


class Search:
    """One search, driven by :meth:`ask` and :meth:`tell` (see the module docstring)."""

    def __init__(
        self,
        bounds: Sequence[Sequence[float]],
        draws: Sequence[Sequence[float]],
        widths: Sequence[float],
        constrained: Sequence[bool],
        *,
        seed: int,
        size: int,
        generations: int,
        starts: int = DEFAULT_STARTS,
        separation: float = DEFAULT_SEPARATION,
        width_floor: float = WIDTH_FLOOR,
        unit_floor: float = UNIT_FLOOR,
        max_iterations: int = MAX_ITERATIONS,
        max_runs: int = MAX_RUNS,
    ):
        """Set up a search and its swarm.

        Args:
            bounds: The box, one ``(low, high)`` per searched parameter, in unit coordinates.
            draws: The posterior's draws over the searched parameters, shape (n, dimensions).
            widths: Each parameter's 68% interval width as a fraction of its searched range.
            constrained: Each parameter's class: True when constrained.
            seed: The search's seed, a non-negative integer.
            size: The swarm's particles, at least 1.
            generations: The swarm's batches, the start batch counted as the first, at least 1.
            starts: The polished starts ``k``, at least 1.
            separation, width_floor, unit_floor: The polish start rule's settings, each at least
                0 (:func:`choose_polish_starts`).
            max_iterations: Each polish's iterations cap, in [1,
                :data:`mimic_bench.polish.MAX_ITERATIONS_LIMIT`].
            max_runs: Each polish's runs cap, at least 1.

        Raises:
            SearchError: If an argument is refused.
        """
        try:
            box = check_bounds(bounds)
        except SwarmError as exc:
            raise SearchError(str(exc)) from exc
        dimension = box.shape[0]
        D = _points(draws, "draws")
        if D.shape[1] != dimension:
            raise SearchError(
                f"draws must have {dimension} coordinates (the box's), found {D.shape[1]}"
            )
        self._widths, self._constrained = _classes(widths, constrained, dimension)
        self._seed = _integer(seed, "seed", 0)
        size = _integer(size, "size", 1)
        generations = _integer(generations, "generations", 1)
        self._k = _integer(starts, "starts", 1)
        self._separation = _non_negative(separation, "separation")
        self._width_floor = _non_negative(width_floor, "width_floor")
        self._unit_floor = _non_negative(unit_floor, "unit_floor")
        self._max_iterations = _integer(max_iterations, "max_iterations", 1)
        if self._max_iterations > MAX_ITERATIONS_LIMIT:
            raise SearchError(
                f"max_iterations must be at most {MAX_ITERATIONS_LIMIT}, found {max_iterations!r}"
            )
        self._max_runs = _integer(max_runs, "max_runs", 1)
        self._box = box
        # The per-start streams are spawned once the starts are chosen, one per start taken (the
        # first children of a spawn do not depend on how many are spawned).
        self._streams = seed_streams(self._seed, 0)
        chosen = np.random.default_rng(self._streams.starts).choice(
            D.shape[0], size=size, replace=D.shape[0] < size
        )
        self._particle_starts = np.clip(D[chosen], box[:, 0], box[:, 1])
        swarm_seed = int(self._streams.swarm.generate_state(1, dtype=np.uint32)[0])
        self._swarm = Swarm(box, size, generations - 1, self._particle_starts, swarm_seed)
        self._columns: int | None = None
        self._evaluations: list[SearchEvaluation] = []
        self._swarm_points: set[tuple[float, ...]] = set()
        self._starts: tuple[PolishStart, ...] = ()
        self._shortfall = 0
        self._polishes: list[TrustRegionPolish] = []
        self._chosen = False
        self._pending: tuple[SearchBatch, ...] = ()
        self._advance()

    @property
    def seed(self) -> int:
        """The search's seed."""
        return self._seed

    @property
    def particle_starts(self) -> np.ndarray:
        """The swarm's starts, shape (size, dimensions), a copy."""
        return self._particle_starts.copy()

    @property
    def done(self) -> bool:
        """Whether the search has nothing more to evaluate."""
        return not self._pending

    def ask(self) -> tuple[SearchBatch, ...]:
        """The next step's batches (the same until told; see the module docstring), or ``()``
        once the search is done. Each batch's points are a copy."""
        return tuple(
            SearchBatch(
                b.phase, b.role, b.start, b.batch, b.iteration, b.inert_seed, b.points.copy()
            )
            for b in self._pending
        )

    def tell(
        self, scores: Sequence[Sequence[float]], residuals: Sequence[Sequence[Sequence[float]]]
    ) -> None:
        """Give the scores and residual vectors of the batches :meth:`ask` gave, one entry per
        batch in their order, and advance.

        Args:
            scores: Per batch, one score per point (NaN for a point without a value).
            residuals: Per batch, shape (n, m): one residual vector per point, the same ``m`` for
                every batch of the search; a non-finite residual marks a point without a value for
                the polish (whose sum of squares is the score).

        Raises:
            SearchError: If the scores or residuals are not one per batch, or not shaped as their
                batch.
            RuntimeError: If the search is done.
        """
        if not self._pending:
            raise RuntimeError("the search is done; there is no batch to tell")
        batches = self._pending
        if len(scores) != len(batches) or len(residuals) != len(batches):
            raise SearchError(
                f"{len(scores)} score lists and {len(residuals)} residual arrays were told for "
                f"{len(batches)} batches"
            )
        told = []
        for batch, batch_scores, batch_residuals in zip(batches, scores, residuals, strict=True):
            n = batch.points.shape[0]
            values = _vector(batch_scores, "scores", n, allow_nan=True)
            try:
                R = np.asarray(batch_residuals, dtype=np.float64)
            except (TypeError, ValueError) as exc:
                raise SearchError(f"residuals must be numbers, found {batch_residuals!r}") from exc
            columns = self._columns if self._columns is not None else (R.shape[-1] if R.ndim else 0)
            if R.ndim != 2 or columns < 1 or R.shape != (n, columns):
                raise SearchError(
                    f"residuals of shape {R.shape} were told for a batch of {n} points"
                    + (
                        " (at least one residual each)"
                        if self._columns is None
                        else f" of {self._columns} residuals"
                    )
                )
            self._columns = columns
            told.append((np.where(np.isnan(values), math.inf, values), R))
        for batch, (values, R) in zip(batches, told, strict=True):
            self._record(batch, values, R)
        self._advance()

    def result(self) -> SearchResult:
        """The search's result.

        Raises:
            RuntimeError: If the search is not done.
        """
        if self._pending:
            raise RuntimeError("the search is not done")
        evaluations = canonical_order(self._evaluations)
        best = evaluations[0]
        for evaluation in evaluations[1:]:
            if evaluation.score < best.score:
                best = evaluation
        return SearchResult(
            seed=self._seed,
            evaluations=evaluations,
            swarm=self._swarm.result(),
            starts=self._starts,
            shortfall=self._shortfall,
            polishes=tuple(polish.result() for polish in self._polishes),
            best=best,
        )

    # -- the steps -------------------------------------------------------------------------------

    def _record(self, batch: SearchBatch, values: np.ndarray, R: np.ndarray) -> None:
        """Record one told batch, and tell it to the swarm or its polish."""
        reused = [False] * len(values)
        if batch.phase == POLISH:
            reused = [
                tuple(float(v) for v in point) in self._swarm_points for point in batch.points
            ]
        for row, point in enumerate(batch.points):
            key = tuple(float(value) for value in point)
            self._evaluations.append(
                SearchEvaluation(
                    batch.phase,
                    batch.role,
                    batch.start,
                    batch.batch,
                    row,
                    batch.iteration,
                    key,
                    float(values[row]),
                    reused[row],
                )
            )
            if batch.phase == SWARM:
                self._swarm_points.add(key)
        if batch.phase == SWARM:
            self._swarm.tell(values)
        else:
            self._polishes[batch.start - 1].tell(R, reused)

    def _advance(self) -> None:
        """Set the next step's batches: the swarm's next generation, else (once, when the swarm
        is done) the polishes' set-up, then every unstopped polish's next batch."""
        if not self._swarm.done:
            generation = self._swarm.generation + 1
            self._pending = (
                SearchBatch(
                    SWARM,
                    GENERATION,
                    None,
                    generation,
                    None,
                    inert_seed(self._streams.inert, generation),
                    self._swarm.ask(),
                ),
            )
            return
        if not self._chosen:
            self._choose_starts()
        pending = []
        for j, polish in enumerate(self._polishes, start=1):
            asked = polish.ask()
            if asked is None:
                continue
            pending.append(
                SearchBatch(
                    POLISH,
                    asked.kind,
                    j,
                    asked.number,
                    asked.iteration,
                    inert_seed(self._streams.polish[j - 1], asked.number),
                    asked.points,
                )
            )
        self._pending = tuple(pending)

    def _choose_starts(self) -> None:
        """Choose the polish starts from the swarm phase's evaluations and set up their polishes."""
        swarm = canonical_order([e for e in self._evaluations if e.phase == SWARM])
        choice = choose_polish_starts(
            [e.point for e in swarm],
            [e.score for e in swarm],
            self._k,
            self._widths,
            self._constrained,
            separation=self._separation,
            width_floor=self._width_floor,
            unit_floor=self._unit_floor,
        )
        self._starts = tuple(
            PolishStart(j, swarm[i]) for j, i in enumerate(choice.indices, start=1)
        )
        self._shortfall = choice.shortfall
        self._streams = seed_streams(self._seed, len(self._starts))
        self._chosen = True
        self._polishes = [
            TrustRegionPolish(
                self._box,
                start.evaluation.point,
                max_iterations=self._max_iterations,
                max_runs=self._max_runs,
            )
            for start in self._starts
        ]


def run_search(
    evaluate: Callable[[np.ndarray], tuple[Sequence[float], np.ndarray]],
    bounds: Sequence[Sequence[float]],
    draws: Sequence[Sequence[float]],
    widths: Sequence[float],
    constrained: Sequence[bool],
    **settings,
) -> SearchResult:
    """Run a :class:`Search` to the end by its own ask/tell loop, each batch evaluated by
    ``evaluate(points) -> (scores, residuals)`` in the order :meth:`Search.ask` gives them.

    Args:
        evaluate: Maps points, shape (n, dimensions), to their scores (n,) and residuals (n, m).
        bounds, draws, widths, constrained: As :class:`Search` takes them.
        **settings: :class:`Search`'s keyword arguments (``seed``, ``size`` and ``generations``
            among them).

    Returns:
        The :class:`SearchResult`.

    Raises:
        SearchError: If an argument is refused, or ``evaluate`` gives another shape.
    """
    search = Search(bounds, draws, widths, constrained, **settings)
    while batches := search.ask():
        told = [evaluate(batch.points.copy()) for batch in batches]
        search.tell([scores for scores, _ in told], [residuals for _, residuals in told])
    return search.result()


# -- argument checks -----------------------------------------------------------------------------


def _integer(value: object, name: str, minimum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, np.integer)) or value < minimum:
        raise SearchError(f"{name} must be an integer of at least {minimum}, found {value!r}")
    return int(value)


def _non_negative(value: object, name: str) -> float:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float, np.integer, np.floating))
        or not math.isfinite(float(value))
        or float(value) < 0.0
    ):
        raise SearchError(f"{name} must be a finite number of at least 0, found {value!r}")
    return float(value)


def _points(points: object, name: str) -> np.ndarray:
    try:
        P = np.array(points, dtype=np.float64)
    except (TypeError, ValueError) as exc:
        raise SearchError(f"{name} must be points, found {points!r}") from exc
    if P.ndim != 2 or P.shape[0] < 1 or P.shape[1] < 1 or not np.all(np.isfinite(P)):
        raise SearchError(f"{name} must be one or more finite points, found shape {P.shape}")
    return P


def _vector(values: object, name: str, n: int, *, allow_nan: bool) -> np.ndarray:
    try:
        v = np.array(values, dtype=np.float64).reshape(-1)
    except (TypeError, ValueError) as exc:
        raise SearchError(f"{name} must be numbers, found {values!r}") from exc
    if v.shape != (n,):
        raise SearchError(f"{name} gave {v.size} values for {n} points")
    if not allow_nan and np.any(np.isnan(v)):
        raise SearchError(f"{name} must not hold NaN")
    return v


def _classes(widths: object, constrained: object, dimension: int) -> tuple[np.ndarray, np.ndarray]:
    try:
        w = np.array(widths, dtype=np.float64).reshape(-1)
    except (TypeError, ValueError) as exc:
        raise SearchError(f"widths must be numbers, found {widths!r}") from exc
    if w.shape != (dimension,) or not np.all(np.isfinite(w)) or np.any(w < 0.0):
        raise SearchError(
            f"widths must be {dimension} finite numbers of at least 0, found {w.tolist()}"
        )
    flags = list(np.asarray(constrained, dtype=object).reshape(-1))
    if len(flags) != dimension or not all(isinstance(f, (bool, np.bool_)) for f in flags):
        raise SearchError(f"constrained must be {dimension} True or False flags, found {flags}")
    return w, np.array(flags, dtype=bool)
