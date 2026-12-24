"""The posterior of a fit definition on a saved emulator, inside its non-implausible region.

Use is described in ``README.md``, *Commands* (``region --posterior``), and the stored files' fields
in ``REFERENCE.md``.

Likelihood (:func:`log_likelihood`). At a parameter point x, over the usable columns k of the fit
definition (:func:`mimic_bench.region.usable_columns`)::

    log L(x) = -1/2 sum_k [ w_s(k) (E_k(x) - z_k)^2 / S_k(x) + ln S_k(x) ]
    S_k(x)   = var_emu_k(x) + nugget_k + V_k(x) + sigma_obs_k^2 + sigma_disc_k^2

``S_k`` is the denominator of the implausibility (:mod:`mimic_bench.region`) and ``w_s(k)`` the
weight of column k's statistic. The weight multiplies the chi^2 term only. The ``ln S_k`` term is
kept, unweighted, because ``var_emu_k`` and ``V_k`` depend on x; the constant ``-1/2 ln 2 pi`` per
column is dropped. ``V_k(x)`` is the noise variance of the training run nearest to x, so the
likelihood has a jump wherever the nearest run changes (:data:`PIECEWISE_NOTE`). A statistic may
declare a ``sense`` (``upper`` or ``lower``, a limit; :func:`mimic_bench.fit_definition.sided`):
its columns contribute ``w_s(k) ln Phi(d_k)`` to ``log L``, in place of the whole two-sided
contribution, ``Phi`` the standard normal CDF and ``d_k`` the standardised distance on the
satisfied side (:data:`CENSORED_NOTE`), so a limit's term has no ``ln S_k`` term.

Prior (:func:`log_prior`). Flat in the sampled coordinates: each searched parameter's unit
coordinate, linear in its scale coordinate (flat in log10 of the value for a ``log`` parameter), and
the inert coordinate's on [0, 1] (the emulator's last input, a design coordinate no run file
carries, so its posterior width shows how much the emulator, not the model, makes of it;
:func:`mimic_bench.training.input_names`). The value is ``0`` inside the unit box where the point is
non-implausible (second-largest ``I`` below the fit definition's cut, with the point's own inert
value and SubSteps at the region's), ``-inf`` elsewhere, and ``0`` throughout the box when the
region is empty (:data:`PRIOR_NOTE`). A limit's ``I`` takes the one-sided residual
(:func:`mimic_bench.fit_definition.sided`). Because the region is judged with the inert coordinate
at its own value, draws can reach searched coordinates outside the region's ranges and bounding box
(:data:`REACH_NOTE`). The likelihood and the prior share one emulator prediction per point
(:class:`LogPosterior`).

Sampler (:func:`ensemble_sampler`). An ensemble sampler with the differential-evolution move (ter
Braak 2006; :data:`MOVE`), the walkers updated in two halves, each moved along the difference of
two walkers of the other, in the unit cube of the sampled coordinates. The move's step is adapted
in the burn-in, toward an acceptance fraction of :data:`ACCEPT_TARGET`, then frozen
(:data:`ADAPT_RULE`), and walkers far below the others are reset in the burn-in only
(:data:`RESET_RULE`). The starts (:func:`choose_starts`) take their searched coordinates from
distinct points of the region's sample and their inert coordinate from a uniform draw, redrawn
while the start has no posterior density, then the region's value; fewer than half the starts
keeping a drawn value is refused, because starts that share one inert value would leave it only by
the move's small added noise. The chain stops when every coordinate converges, the retained draws
reach a minimum and the retained chain is settled (checks at :data:`CHECK_RULE`), or at the step
limit; the first ``burn_fraction`` of the steps is burn-in. Settled means the retained steps begin
at least :data:`SETTLE_TAUS` ``tau`` after the last reset or adaptation update, so every retained
draw comes from one fixed kernel and none is a reset. A coordinate that misses a condition is a
:class:`Shortfall`, reported and never raised. Each check's progress line names the coordinate of
the largest ``tau`` and that ``tau`` without the walker contributing most to it (:func:`limiting`),
so one walker's long excursion shows as it happens.

Validity of the move. The step factor is a function of the steps run and of the acceptances up to
the last adaptation update, never of the current positions after it: from that update on the
proposal is one fixed symmetric kernel (the pair (j, i) proposes the way back with the same step),
so the Metropolis acceptance ``min(1, p(Y) / p(X_k))`` leaves the posterior invariant under each
half's update. The adaptation's steps are all in the burn-in, which no figure uses.

Bias of the resets. A reset moves a walker onto a copy of another, which is not a Markov move: it is
allowed in the burn-in only, and judged by log p, not by mass, so it can empty a real mode
(:data:`RESET_NOTE`, the one statement of the caveat). A chunk whose flagged walkers are half the
ensemble or more resets none, so a reset never copies from a minority. After sampling, the mode-loss
check (:func:`mode_loss`) measures each reset's position before the copy against the retained draws
and flags one after the first chunk that the retained chain never comes near; it reports, it does
not gate.

Effective sample size (:func:`autocorrelation`). ESS = retained draws (steps times walkers) /
``tau``, ``tau`` from the walker-averaged autocorrelation function of :func:`_walker_acf` with
Sokal's automatic window (``c`` = :data:`WINDOW_C`); when no lag satisfies the window rule, ``tau``
is a lower bound and a shortfall, as it is when any walker never moves. One ensemble mean is
subtracted from every moving walker: centring each walker on its own mean removes the part of a slow
excursion that the walker's mean absorbs, which biases ``tau`` low unless the chain is many ``tau``
long (on stationary AR(1) walkers, 56 of ``tau`` 39, about 0.64 of the true ``tau`` at a retained
chain of 18 ``tau``, where this estimator gives about 0.97, and 1.00 at 100 ``tau``).

Summaries (:func:`summarise`, :func:`classify`). Per sampled coordinate: central intervals at the
declared levels, the posterior mean and the mode of a 1-D kernel density, each in the unit
coordinate, the scale coordinate and physical units. The mean and mode are computed in the scale
coordinate and mapped to physical units, so for a ``log`` parameter the physical "mean" is 10 to
the mean of log10, the geometric mean. An interval's width is a fraction of the range in the scale
coordinate (its width in the unit coordinate).

Files. ``posterior.json`` (format :data:`FORMAT_VERSION`; :func:`write_posterior`) lies beside
``region.json``; ``searched`` lists the searched parameters, ``inert`` the inert coordinate's name
and its column in the chain, and ``sampled`` both, in the chain's order. ``posterior-draws.npz``
holds the retained chain (unit coordinates, in that order), thinned to every k-th retained step when
longer than :data:`MAX_STORED_STEPS` (``k`` is ``convergence.stored_thinning``); the summaries and
diagnostics use the whole retained chain, so the stored draws give start points, never widths.
:func:`read_posterior` is the one reader of a written posterior.

Usage:
    prior = prior_region(emulator, training, fit, result)
    starts = choose_starts(prior, result, n_walkers, seed)
    chain = ensemble_sampler(LogPosterior(prior), starts.unit, n_walkers, seed)
    draws = Draws(chain.chain, sampled_parameters(spec), result.ranges, inert=True)
    summary = summarise(draws, DEFAULT_LEVELS)
    classify(summary, 0.70, 0.5)
"""

from __future__ import annotations

import io
import json
import math
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

import numpy as np
import scipy
import yaml
from mimic_bench.fit_definition import TWO_SIDED, FitDefinition
from mimic_bench.provenance import sha256_bytes
from mimic_bench.region import (
    GRID,
    NEAREST_RUN_NOTE,
    REGION_JSON,
    SEED_MAX,
    NoiseLookup,
    ParameterRange,
    Region,
    RegionRecord,
    UsableColumns,
    _evaluate,
    _ranked,
    _unit_of,
    refuse_check_definition,
    searched_inputs,
    usable_columns,
)
from mimic_bench.store_files import field_at, read_json_object, write_atomic
from mimic_bench.training import TrainingData
from scipy.signal import fftconvolve
from scipy.special import log_ndtr

FORMAT_VERSION = 4
"""The version of ``posterior.json``'s layout. Format 4 records the step-size adaptation, the
burn-in resets and the settling rule in ``settings``, and the adapted step, the resets with their
mode-loss check, the skipped resets and the settling in ``convergence``. Formats 3 (a fixed
step-size mixture, the resets without the check) and 2 (one step size, no resets) are read too.
Format 1, which conditions the inert coordinate at the region's value, is refused."""

READ_FORMATS = (2, 3, 4)
"""The ``posterior.json`` formats :func:`read_posterior` reads (:func:`refuse_format`)."""

FORMAT_REMEDY = (
    "refit the emulator and compute a new region with --posterior (a written region is never "
    "replaced, and the old posterior's emulator is refused at load)"
)
"""What a reader of a posterior of another format version is told to do."""

POSTERIOR_JSON = "posterior.json"
POSTERIOR_NPZ = "posterior-draws.npz"

MOVE = "differential_evolution"
"""The sampler's move, recorded in ``settings.move``. A posterior whose ``settings`` record
``stretch_scale`` in place of the move fields (the stretch move of Goodman and Weare 2010, scale 2)
is read too."""

DE_SCALE = 2.38
"""The differential-evolution move's ``gamma`` is ``DE_SCALE / sqrt(2 D)`` for ``D`` sampled
coordinates (ter Braak 2006)."""

DE_JITTER = 1e-2
"""The relative sd of the Gaussian jitter of each proposal's ``gamma``."""

DE_NOISE = 1e-5
"""The sd, in unit coordinates, of the Gaussian added to each proposal, so the walkers' differences
need not span every direction."""

ACCEPT_TARGET = 0.2
"""The acceptance fraction the step-size adaptation steers the move toward. The full step,
``DE_SCALE / sqrt(2 D)``, is the random-walk Metropolis optimum for a Gaussian posterior (ter Braak
2006, after Roberts, Gelman and Gilks 1997), accepted about 0.23 of the time as ``D`` grows and more
often in few dimensions (about 0.44 in one; Roberts and Rosenthal 2001), the efficiency changing
little across that band. The target sits at its lower edge because, for this ensemble move, a step's
length is worth more than its acceptance: on test_posterior's curved ridge a target of 0.2 converges
in a median 21,500 steps over six seeds, 0.25 in 33,750 and 0.3 in 47,000. With the factor at most 1,
a near-Gaussian posterior, whose full step is accepted more often than 0.2, keeps the full step; one
whose full step overshoots (on a 13-coordinate calibration posterior with a thin non-convex lobe,
accepted 0.03 of the time) has it shrunk, there to 0.4 of it, which at 40,000 steps gave a largest
``tau`` of about 3,000 against about 3,800 for the full step and 6,900 for a fixed mixture of mostly
quarter steps."""

ADAPT_STEPS = 5_000
"""The default last step of the step-size adaptation (:attr:`SamplerSettings.adapt_steps`). The
adaptation ends at the smaller of this step and the step limit's burn-in, as the resets do
(:data:`RESET_STEPS`)."""

ADAPT_INTERVAL = 50
"""The steps between two updates of the adapted step factor: each update reads the acceptance
fraction of the ``50 x walkers`` proposals since the last."""

ADAPT_GAIN = 2.0
"""The adaptation's gain: the ``k``-th update (from 1) adds ``ADAPT_GAIN / sqrt(k)`` times the
interval's acceptance fraction less :data:`ACCEPT_TARGET` to the log of the step factor."""

ADAPT_FACTOR_BOUNDS = (1e-3, 1.0)
"""The adapted step factor's bounds. The upper bound keeps the step at most the full step, the
Gaussian optimum; the lower bound keeps a step that moves."""

ADAPT_RULE = (
    "each proposal's gamma is de_scale / sqrt(2 D) x (1 + de_jitter N(0, 1)) x f, f the step "
    "factor; f starts at 1 and, every adapt_interval steps up to step adapt_until_step, its log "
    "gains adapt_gain / sqrt(k) x (a - accept_target) at the k-th update, a the acceptance "
    "fraction since the last update, f kept within adapt_factor_bounds; f is then frozen, and a "
    "check stops the chain only when its retained steps begin at least settle_taus tau after the "
    "last update, so every retained draw comes from one fixed kernel whose proposal is symmetric "
    "and whose Metropolis acceptance keeps the posterior invariant"
)
"""The statement of the move's step every output carries."""

RESET_STEPS = 5_000
"""The default last step at which a walker may be reset (:attr:`SamplerSettings.reset_steps`). The
resets end at the smaller of this step and the step limit's burn-in, so the burn-in of a chain
stopped at the step limit covers them too."""

RESET_DELTA_RULE = "sqrt(D / 2), D the sampled coordinates"
"""How :func:`reset_delta` sets the reset threshold: ``sqrt(D / 2)`` is the sd of one draw's log p
under a D-dimensional Gaussian posterior, well above the spread of chunk means when ``tau`` is short
against a chunk; when it is long, a chunk mean is close to one draw and mixing walkers cross the
threshold too."""

RESET_RULE = (
    "at the end of each chunk up to step reset_until_step, a walker whose mean log p over the "
    "chunk is more than reset_delta_logp below the median of the walkers' chunk means, or that "
    "accepted no proposal in the chunk, is moved onto an exact copy (position and log p) of a "
    "walker not so flagged, chosen uniformly from a stream of the posterior seed apart from the "
    "move's; a chunk whose flagged walkers are half the walkers or more resets none and is "
    "reported. A check stops the chain only when its retained steps begin at least settle_taus "
    "tau after the last reset, so the retained chain holds no reset"
)
"""The statement of the resets every output carries."""

RESET_NOTE = (
    "a reset does not mean the walker was stuck: walkers that mix normally also fall that far "
    "below the median in some chunks and are reset; resets bias the posterior where a real mode "
    "of lower log p is one the move cannot cross back into once it is empty (for example behind "
    "a region of no or negligible density): its walkers are moved out and none may return, so "
    "the retained chain undersamples or misses that mode, and the split R-hat does not show it; "
    "the same holds, whatever its log p, for a mode too narrow for the move to step within, whose "
    "walkers accept nothing in a chunk; the mode-loss check flags each reset after the first chunk "
    "whose position before the copy the retained chain never comes near"
)
"""The resets' caveat, stated once: every output carries it beside the resets' events, and the
docstrings that mention the resets' bias refer to it."""

SETTLE_TAUS = 5
"""The fewest ``tau`` (the largest of the check's estimates) between the last reset or adaptation
update and the first retained step for a check to stop the chain. On an AR(1) process the lag-``t``
autocorrelation is about ``exp(-2 t / tau)``, so a disturbance at that step keeps about ``e^-10``
of itself in the first retained draw."""

WALKERS_PER_DIMENSION = 4
"""The default walkers per sampled coordinate (the searched parameters and the inert one)."""

DEFAULT_ESS = 1000
"""The default effective-sample-size target per sampled coordinate."""

DEFAULT_MIN_DRAWS = 200_000
"""The default minimum of retained draws (steps after burn-in times walkers)."""

DEFAULT_MAX_STEPS = 300_000
"""The default step limit (each step moves every walker once). The first half is burned
(:data:`DEFAULT_BURN`), so a retained chain of :data:`MIN_CHAIN_TAUS` ``tau`` needs ``2 x 50 tau``
steps: 300,000 steps cover a largest ``tau`` up to 3,000."""

DEFAULT_BURN = 0.5
"""The default burn-in: the first half of the steps."""

CHUNK_STEPS = 500
"""The steps run at a time; a convergence check falls only at the end of a chunk."""

CHECK_FACTOR = 1.25
"""The spacing of the convergence checks (:data:`CHECK_RULE`). Each check re-analyses the whole
retained chain, so geometric spacing keeps their total work a small multiple of the last one's."""

MIN_CHAIN_TAUS = 50
"""The shortest retained chain, in units of ``tau``, that can be declared converged: the ESS target
alone is met at about 18 ``tau`` with 56 walkers, too short a chain to trust its own ``tau``."""

RHAT_MAX = 1.1
"""The largest split R-hat (:func:`split_rhat`) a converged chain may have: a guard against
walkers that never mix (each keeping to its own mode, or a mean still drifting), not a statement
of precision. An unavailable R-hat is a shortfall too."""

MAX_STORED_STEPS = 30_000
"""The most retained steps ``posterior-draws.npz`` stores: a longer chain is stored thinned to every
k-th step, ``k = ceil(retained steps / MAX_STORED_STEPS)`` (:attr:`Chain.stored_thinning`)."""

CHECK_RULE = (
    "a check after the first chunk, then at the end of the first chunk at least check_factor x "
    "the steps of the last check and at least one chunk after it, and at max_steps (a check "
    "within one chunk of max_steps skipped)"
)
"""The statement of the checks' spacing every output carries."""

WINDOW_C = 5.0
"""Sokal's automatic window constant ``c``."""

DEFAULT_LEVELS = (0.68, 0.90, 0.9974)
"""The default central-interval levels: 68%, 90% and a containment level (0.9974 is a rounded
placeholder; a caller passes its own)."""

CONSTRAINED_LEVEL = 0.90
"""The level whose width :func:`classify` compares with its threshold."""

DEFAULT_R_THRESHOLD = 0.5
"""The default ``|r|`` above which :func:`summarise` lists a pair."""

KDE_BINS = 1024
"""The bins of the binned kernel density whose maximum is the mode."""

INERT_START_TRIES = 20
"""How many times a start's inert coordinate is redrawn while the start has no posterior density,
before it takes the region's value. A start whose draws land in the prior's support with
probability ``p`` fails all ``1 + 20`` draws with probability ``(1 - p)^21``, below 1% for
``p >= 0.2``, so it falls back only where less than about a fifth of the inert range is admissible
at its searched coordinates."""

LIKELIHOOD_NOTE = (
    "log L = -1/2 sum_k [w_s (E_k - z_k)^2 / S_k + ln S_k], S_k = var_emu_k + nugget_k + V_k + "
    "sigma_obs_k^2 + sigma_disc_k^2, over the usable columns; the statistic's weight w_s "
    "multiplies the chi^2 term only, and the ln S_k term is kept, unweighted, because var_emu_k "
    "and V_k depend on x; the constant -1/2 ln 2 pi per column is dropped"
)
"""The statement of the likelihood every output carries."""

CENSORED_NOTE = (
    "a column of a statistic with a sense is a limit, and its term is censored: w_s ln Phi(d_k) "
    "in place of the two-sided term, Phi the standard normal CDF and d_k = (z_k - E_k) / sqrt(S_k) "
    "for upper (the model must not exceed the target), (E_k - z_k) / sqrt(S_k) for lower, so it "
    "depends on the standardised distance alone, is near 0 well inside the limit and falls about "
    "as -w_s d_k^2 / 2 beyond it; the prior's I takes a limit's one-sided residual, max(E - z, 0) "
    "for upper and min(E - z, 0) for lower"
)
"""The statement of the likelihood's limits, which a posterior's ``likelihood`` gains when one of
its statistics has a sense."""

PIECEWISE_NOTE = (
    "V_k(x) is the noise variance of the nearest training run, so S_k, and so the likelihood, is "
    "piecewise constant in V_k, with a jump wherever the nearest run changes"
)
"""The statement of the likelihood's noise term every output carries."""

PRIOR_NOTE = (
    "flat in the sampled unit coordinates: each searched parameter's, which is linear in its "
    "scale coordinate (so flat in log10 of the value for a log parameter, in the value for a "
    "linear one), and the inert coordinate's, sampled flat on its unit range [0, 1]: 0 inside "
    "the sampled unit box where the second-largest I is below the cut (evaluated directly at "
    "each point, with its sampled inert value and SubSteps at the region's), -inf elsewhere; "
    "the whole box when the region is empty"
)
"""The statement of the prior every output carries."""

EMPTY_PRIOR = (
    "the whole box of the searched parameters and the inert coordinate: the region is empty, so "
    "the prior is not restricted"
)
"""The flag of a prior over the whole box."""

SUPPORT_NOTE = (
    "the non-implausible region, judged at each point with its sampled inert coordinate (flat "
    "on its unit range [0, 1])"
)
"""The prior's support when the region is not empty."""

REACH_NOTE = (
    "the region's sample, non-implausible ranges and bounding box are judged with the inert "
    "coordinate at the region's value; the posterior samples the inert coordinate, so its draws "
    "can reach searched coordinates outside the region's ranges and bounding box"
)
"""Why the posterior's draws are not bounded by the region's ranges."""

INERT_NOTE = (
    "the inert coordinate: a design coordinate written to no run file, sampled flat on its unit "
    "range [0, 1] as the chain's last column, so its width measures what the emulator, not the "
    "model, makes of it; it is not a searched parameter"
)
"""The statement of the inert coordinate every output carries."""

AGREE = "agree"
SPLIT = "split"
BELOW, INSIDE, ABOVE = "below", "inside", "above"


class PosteriorError(ValueError):
    """A posterior that cannot be made as asked: refused settings, starts or truth."""


def sampled_dimension(spec: Any) -> int:
    """The sampled coordinates of a spec's posterior: its searched parameters and the inert one."""
    return len(spec.parameters.searched) + 1


def sampled_parameters(spec: Any) -> tuple[Any, ...]:
    """The sampled coordinates' declarations (``name``, ``scale``, ``range``), in chain order."""
    return (*spec.parameters.searched, spec.inert_control)


def refuse_format(document: Any, path: Any, error: type[ValueError]) -> None:
    """Refuse a ``posterior.json`` of a layout not in :data:`READ_FORMATS`, before reading any
    other field; ``error`` names the file, the version found and :data:`FORMAT_REMEDY`."""
    found = document.get("format_version") if isinstance(document, Mapping) else None
    if type(found) is not int or found not in READ_FORMATS:
        readable = " or ".join(str(version) for version in READ_FORMATS)
        raise error(
            f"{path}: a posterior of format version {found!r}, not {readable} (each samples "
            f"the inert coordinate); {FORMAT_REMEDY}"
        )


# The likelihood and the prior.


def column_weights(fit: FitDefinition, columns: UsableColumns) -> np.ndarray:
    """The weight of each usable column's statistic, in the columns' order.

    Raises:
        PosteriorError: If ``fit`` is a check definition (it has no weights).
    """
    refuse_check_definition(fit, "the posterior's weights", PosteriorError)
    weights = {statistic.name: float(statistic.weight) for statistic in fit.statistics}
    return np.array([weights[column.column.statistic] for column in columns.columns])


@dataclass(frozen=True)
class Terms:
    """``log L`` and the second-largest ``I`` (the largest with one usable column) per point."""

    log_likelihood: np.ndarray = field(repr=False)
    second: np.ndarray = field(repr=False)


def _terms(
    emulator: Any,
    lookup: NoiseLookup,
    columns: UsableColumns,
    weights: np.ndarray,
    X: np.ndarray,
) -> Terms:
    """``log L`` and the second-largest ``I`` at points ``X``, from one prediction.

    ``I`` is as :func:`mimic_bench.region.implausibility` computes it (a limit's from the one-sided
    residual). ``log L`` is ``-1/2`` times the sum over the columns of ``w (E - z)^2 / S + ln S``
    for a two-sided column and of ``-2 w ln Phi(d)`` for a limit (:data:`CENSORED_NOTE`).

    Raises:
        RuntimeError: If a predicted mean or a total variance is not finite.
    """
    I, _, difference, total = _evaluate(emulator, lookup, columns, X)
    senses = np.array([column.sense for column in columns.columns])
    terms = weights * (difference**2 / total) + np.log(total)
    if np.any(senses != TWO_SIDED):
        # d: the standardised distance on the satisfied side (below z for upper, above for lower).
        d = np.where(senses == "upper", -1.0, 1.0) * difference / np.sqrt(total)
        terms = np.where(senses == TWO_SIDED, terms, -2.0 * weights * log_ndtr(d))
    _, second, _, _ = _ranked(I)
    return Terms(-0.5 * np.sum(terms, axis=1), second)


def log_likelihood(emulator: Any, training: TrainingData, fit: FitDefinition, X: Any) -> np.ndarray:
    """``log L`` at points ``X`` of the emulator's input space (with ``u_SubSteps`` when it is an
    input, and the inert coordinate), over the usable columns (see the module docstring).

    Raises:
        PosteriorError: If ``fit`` is a check definition.
        RegionError: If no masked column is usable.
    """
    refuse_check_definition(fit, "the likelihood", PosteriorError)
    columns = usable_columns(fit, emulator, training)
    lookup = NoiseLookup(training, columns.columns)
    weights = column_weights(fit, columns)
    return _terms(emulator, lookup, columns, weights, np.atleast_2d(X)).log_likelihood


@dataclass(frozen=True)
class PriorRegion:
    """The prior's support and what evaluates it (:func:`prior_region`).

    The support is the sampled unit box restricted to the non-implausible points of ``fit`` on
    ``emulator``, each judged at its own inert value, at the region's SubSteps; the whole sampled
    unit box when the region is empty.

    Attributes:
        sampled: The sampled coordinates' indices among the emulator's inputs, in the chain's
            order: ``searched``, then the inert coordinate's (the last input).
    """

    emulator: Any
    training: TrainingData = field(repr=False)
    fit: FitDefinition = field(repr=False)
    columns: UsableColumns
    lookup: NoiseLookup = field(repr=False)
    weights: np.ndarray = field(repr=False)
    cut: float
    empty: bool
    conditioned: Mapping[str, float]
    searched: tuple[int, ...]
    sampled: tuple[int, ...]

    @property
    def dimension(self) -> int:
        """The number of sampled coordinates."""
        return len(self.sampled)

    @property
    def inert_input(self) -> str:
        """The inert coordinate's input name (``u_<inert control>``)."""
        return self.emulator.inputs[self.sampled[-1]]


def prior_region(
    emulator: Any, training: TrainingData, fit: FitDefinition, result: Region
) -> PriorRegion:
    """The prior of ``result``, a region of ``fit`` on ``emulator``; the inert coordinate the region
    conditions is sampled.

    Raises:
        PosteriorError: If ``fit`` is a check definition.
        RegionError: If no masked column is usable.
        RuntimeError: If the emulator's last input is not the spec's inert control, or its free
            inputs are not the searched parameters and the inert coordinate.
    """
    refuse_check_definition(fit, "the posterior's prior", PosteriorError)
    inputs = tuple(emulator.inputs)
    inert = len(inputs) - 1
    if inputs[inert] != f"u_{fit.spec.inert_control.name}":
        raise RuntimeError(
            f"the emulator's last input {inputs[inert]!r} is not the spec's inert control "
            f"{fit.spec.inert_control.name!r}"
        )
    searched = searched_inputs(inputs)
    conditioned = {name: v for name, v in result.conditioned.items() if name != inputs[inert]}
    sampled = (*searched, inert)
    free = tuple(i for i, name in enumerate(inputs) if name not in conditioned)
    if free != sampled:
        raise RuntimeError(
            f"the emulator's free inputs {[inputs[i] for i in free]} are not the searched "
            "parameters and the inert coordinate"
        )
    columns = usable_columns(fit, emulator, training)
    return PriorRegion(
        emulator=emulator,
        training=training,
        fit=fit,
        columns=columns,
        lookup=NoiseLookup(training, columns.columns),
        weights=column_weights(fit, columns),
        cut=float(result.cut),
        empty=result.count == 0,
        conditioned=conditioned,
        searched=searched,
        sampled=sampled,
    )


def _prior_values(region: PriorRegion, second: np.ndarray) -> np.ndarray:
    """The prior at points inside the box whose second-largest ``I`` is ``second``."""
    if region.empty:
        return np.zeros(second.shape)
    return np.where(second < region.cut, 0.0, -np.inf)


def _in_box(unit: np.ndarray) -> np.ndarray:
    return np.all((unit >= 0.0) & (unit <= 1.0), axis=1)


def log_prior(region: PriorRegion, X: Any) -> np.ndarray:
    """The log prior at points ``X`` of the emulator's input space (:data:`PRIOR_NOTE`): 0 inside
    the sampled unit box where the second-largest ``I`` is below the cut (the whole box when the
    region is empty), ``-inf`` elsewhere."""
    X = np.atleast_2d(np.asarray(X, dtype=np.float64))
    values = np.full(X.shape[0], -np.inf)
    inside = _in_box(X[:, list(region.sampled)])
    if np.any(inside):
        terms = _terms(region.emulator, region.lookup, region.columns, region.weights, X[inside])
        values[inside] = _prior_values(region, terms.second)
    return values


class LogPosterior:
    """``log L + log prior`` at points of the sampled unit cube (one column per
    :attr:`PriorRegion.sampled` coordinate), from one emulator prediction per point inside the box;
    a point outside it is ``-inf`` without a prediction. ``evaluations`` counts the points
    predicted."""

    def __init__(self, region: PriorRegion) -> None:
        self.region = region
        self.sampled = region.sampled
        self.evaluations = 0

    def __call__(self, unit: Any) -> np.ndarray:
        unit = np.atleast_2d(np.asarray(unit, dtype=np.float64))
        values = np.full(unit.shape[0], -np.inf)
        inside = _in_box(unit)
        if np.any(inside):
            region = self.region
            X = region.emulator.full_inputs(unit[inside], region.conditioned)
            terms = _terms(region.emulator, region.lookup, region.columns, region.weights, X)
            self.evaluations += int(inside.sum())
            values[inside] = terms.log_likelihood + _prior_values(region, terms.second)
        return values


# Effective sample size.


@dataclass(frozen=True)
class Autocorrelation:
    """What :func:`autocorrelation` returns, per parameter.

    Attributes:
        tau: The integrated autocorrelation time (NaN for a chain of fewer than 2 steps).
        draws: Steps times walkers.
    """

    tau: np.ndarray
    window: np.ndarray
    window_found: np.ndarray
    draws: int
    c: float

    @property
    def _usable(self) -> np.ndarray:
        """Where ``tau`` is finite and positive (an anti-correlated chain can estimate zero or
        less)."""
        return np.isfinite(self.tau) & (self.tau > 0)

    @property
    def ess(self) -> np.ndarray:
        """Draws / ``tau`` per parameter (0 where ``tau`` is not finite and positive)."""
        return np.where(self._usable, self.draws / np.where(self._usable, self.tau, 1.0), 0.0)

    def chain_taus(self, steps: int) -> np.ndarray:
        """``steps`` / ``tau`` per parameter (NaN where ``tau`` is not finite and positive)."""
        return np.where(self._usable, steps / np.where(self._usable, self.tau, 1.0), np.nan)


def _walker_terms(x: np.ndarray) -> np.ndarray:
    """Each walker's normalised autocorrelation term of ``x`` (steps, walkers), whose mean over
    the walkers is :func:`_walker_acf`.

    Every moving walker is centred on the ensemble mean (over the moving walkers and steps) and its
    autocorrelation normalised by the pooled variance (the lag-0 term averaged over the moving
    walkers). A walker that never moves counts as fully correlated: its term is 1 at every lag (so
    is every walker's when none moves). The still walkers are kept out of the mean and the pooled
    variance, so the average is 1 at lag 0, never below the moving walkers' own average at any lag,
    and independent of where a still walker sits.
    """
    steps = x.shape[0]
    moving = ~np.all(x == x[0], axis=0)
    normalised = np.ones_like(x)
    if moving.any():
        centred = x[:, moving] - x[:, moving].mean()
        size = 1 << (2 * steps - 1).bit_length()
        spectrum = np.fft.rfft(centred, n=size, axis=0)
        acf = np.fft.irfft(spectrum * np.conj(spectrum), n=size, axis=0)[:steps]
        normalised[:, moving] = acf / acf[0].mean()
    return normalised


def _walker_acf(x: np.ndarray) -> np.ndarray:
    """The walker-averaged autocorrelation function of ``x`` (steps, walkers): the mean of
    :func:`_walker_terms` over the walkers."""
    return _walker_terms(x).mean(axis=1)


def autocorrelation(chain: Any, c: float = WINDOW_C) -> Autocorrelation:
    """Each parameter's integrated autocorrelation time, with Sokal's automatic window (see the
    module docstring). A parameter in which any walker never moves has its window reported as not
    found, with ``tau`` at the lag the rule selects.

    Args:
        chain: Shape (steps, walkers, parameters), or (steps, walkers) for one parameter.
        c: The window constant.
    """
    chain = np.asarray(chain, dtype=np.float64)
    if chain.ndim == 2:
        chain = chain[:, :, None]
    steps, walkers, dimension = chain.shape
    tau = np.full(dimension, np.nan)
    window = np.zeros(dimension, dtype=np.int64)
    found = np.zeros(dimension, dtype=bool)
    if steps >= 2:
        for d in range(dimension):
            x = chain[:, :, d]
            rho = _walker_acf(x)
            taus = 2.0 * np.cumsum(rho) - 1.0
            satisfied = np.flatnonzero(np.arange(steps) >= c * taus)
            window[d] = satisfied[0] if satisfied.size else steps - 1
            tau[d] = taus[window[d]]
            found[d] = satisfied.size > 0 and not np.all(x == x[0], axis=0).any()
    return Autocorrelation(tau, window, found, steps * walkers, float(c))


def split_rhat(chain: Any) -> np.ndarray:
    """Each parameter's split potential scale reduction factor (Gelman et al. 2013, sec. 11.4)
    over the two halves of every walker's chain.

    Each walker's ``n = steps // 2`` first and ``n`` last steps are two sequences (the middle step
    of an odd chain in neither), so ``m = 2 x walkers`` sequences of ``n``: with ``W`` the mean of
    the sequences' variances and ``B / n`` the variance of their means, ``R = sqrt(((n - 1) / n W
    + B / n) / W)``. Splitting each walker makes a mean that drifts within every walker raise
    ``R``, as walkers that disagree do. Each sequence's variance is taken on its draws less its own
    first draw, and the sequences' means after the parameter is centred on its overall mean, so a
    narrow parameter far from zero keeps the precision of its spread. One parameter at a time, so
    no whole-chain copy is made.

    Args:
        chain: Shape (steps, walkers, parameters), or (steps, walkers) for one parameter.

    Returns:
        ``R`` per parameter: NaN when the chain has fewer than 4 steps (a sequence needs 2) or a
        sequence never moves (its variance is zero).
    """
    chain = np.asarray(chain, dtype=np.float64)
    if chain.ndim == 2:
        chain = chain[:, :, None]
    steps, _, dimension = chain.shape
    rhat = np.full(dimension, np.nan)
    if steps < 4:
        return rhat
    n = steps // 2
    for d in range(dimension):
        x = chain[:, :, d]
        sequences = np.concatenate([x[:n], x[steps - n :]], axis=1)
        if np.all(sequences == sequences[0], axis=0).any():
            continue
        within = float((sequences - sequences[0]).var(axis=0, ddof=1).mean())
        between = n * float((sequences - sequences.mean()).mean(axis=0).var(ddof=1))
        rhat[d] = math.sqrt(((n - 1) / n * within + between / n) / within)
    return rhat


WINDOW_SHORT = "window"
ESS_SHORT = "ess"
LENGTH_SHORT = "chain_length"
RHAT_SHORT = "rhat"
RHAT_UNAVAILABLE = "rhat_unavailable"
"""The conditions a shortfall can name (:attr:`Shortfall.kinds`): ``tau`` not settled, the ESS
below its target, the retained chain shorter than :data:`MIN_CHAIN_TAUS` ``tau``, the split R-hat
above :data:`RHAT_MAX`, and the split R-hat unavailable."""


@dataclass(frozen=True)
class Shortfall:
    """One sampled coordinate's shortfall: every convergence condition it does not meet.

    Attributes:
        kinds: The conditions unmet, in the order of :data:`WINDOW_SHORT`, :data:`ESS_SHORT`
            (never with the window's: an unsettled ``tau`` gives no ESS to judge),
            :data:`LENGTH_SHORT`, and :data:`RHAT_SHORT` or :data:`RHAT_UNAVAILABLE`.
        chain_taus: The retained steps over ``tau`` (NaN when not judged).
        rhat: The split R-hat (NaN when not judged or unavailable).
    """

    index: int
    ess: float
    tau: float
    window_found: bool
    kinds: tuple[str, ...]
    chain_taus: float = math.nan
    rhat: float = math.nan

    def reason(self, target: int) -> str:
        """Each unmet condition's reason, joined by ``; ``."""
        texts = []
        for kind in self.kinds:
            if kind == WINDOW_SHORT:
                texts.append(
                    f"tau {self.tau:.4g} not settled: no Sokal window within the chain (tau is "
                    "then a lower bound) or a walker that never moves"
                )
            elif kind == ESS_SHORT:
                texts.append(f"ESS {self.ess:.0f} below the target {target}")
            elif kind == LENGTH_SHORT:
                if math.isfinite(self.chain_taus):
                    texts.append(
                        f"chain length {self.chain_taus:.3g} tau, below {MIN_CHAIN_TAUS} tau"
                    )
                else:
                    texts.append(f"chain length in tau unavailable (tau {self.tau:.4g})")
            elif kind == RHAT_SHORT:
                texts.append(f"split R-hat {self.rhat:.4f} above {RHAT_MAX:g}")
            else:
                texts.append(
                    "split R-hat unavailable (half of a walker's retained chain never moves, "
                    "or fewer than 4 steps are retained)"
                )
        return "; ".join(texts)


def shortfalls(
    correlation: Autocorrelation,
    target: int,
    rhat: Any = None,
    steps: int | None = None,
) -> tuple[Shortfall, ...]:
    """The coordinates that miss a convergence condition, each with every condition it misses.

    The window is always judged, and the ESS only when the window is found; the chain length only
    with ``steps`` (the retained steps) and the split R-hat only with ``rhat``
    (:func:`split_rhat`). The sampler passes both.
    """
    ess = correlation.ess
    dimension = ess.size
    chain_taus = np.full(dimension, np.nan) if steps is None else correlation.chain_taus(steps)
    rhats = np.full(dimension, np.nan) if rhat is None else np.asarray(rhat, dtype=np.float64)
    entries = []
    for d in range(dimension):
        kinds = []
        if not correlation.window_found[d]:
            kinds.append(WINDOW_SHORT)
        elif ess[d] < target:
            kinds.append(ESS_SHORT)
        if steps is not None and not chain_taus[d] >= MIN_CHAIN_TAUS:
            kinds.append(LENGTH_SHORT)
        if rhat is not None and not rhats[d] <= RHAT_MAX:
            kinds.append(RHAT_SHORT if math.isfinite(rhats[d]) else RHAT_UNAVAILABLE)
        if kinds:
            entries.append(
                Shortfall(
                    d,
                    float(ess[d]),
                    float(correlation.tau[d]),
                    bool(correlation.window_found[d]),
                    tuple(kinds),
                    float(chain_taus[d]),
                    float(rhats[d]),
                )
            )
    return tuple(entries)


# The sampler.


@dataclass(frozen=True)
class SamplerSettings:
    """The sampler's declared settings.

    Attributes:
        walkers: None for :data:`WALKERS_PER_DIMENSION` times the sampled coordinates.
        burn_fraction: The fraction of steps discarded as burn-in, in [0, 1).
        seed: The sampler's seed (also the starts' choice), 0 to 2**32 - 1.
        reset_steps: The last step at which a walker may be reset (:data:`RESET_RULE`), 0 for
            none; the resets also end at the step limit's burn-in (:meth:`reset_until`).
        adapt_steps: The last step of the step-size adaptation (:data:`ADAPT_RULE`), 0 for
            none (the full step throughout); it also ends at the step limit's burn-in
            (:meth:`adapt_until`).
    """

    walkers: int | None = None
    ess: int = DEFAULT_ESS
    min_draws: int = DEFAULT_MIN_DRAWS
    max_steps: int = DEFAULT_MAX_STEPS
    burn_fraction: float = DEFAULT_BURN
    seed: int = 0
    chunk: int = CHUNK_STEPS
    reset_steps: int = RESET_STEPS
    adapt_steps: int = ADAPT_STEPS

    def reset_until(self) -> int:
        """The last step at which a walker may be reset: the smaller of :attr:`reset_steps` and
        the step limit's burn-in, ``floor(burn_fraction x max_steps)``."""
        return min(self.reset_steps, math.floor(self.burn_fraction * self.max_steps))

    def adapt_until(self) -> int:
        """The last step of the step-size adaptation: the smaller of :attr:`adapt_steps` and the
        step limit's burn-in, so the burn-in of a chain stopped at the step limit covers it."""
        return min(self.adapt_steps, math.floor(self.burn_fraction * self.max_steps))

    def walkers_for(self, dimension: int) -> int:
        """The walkers for ``dimension`` sampled coordinates (:func:`sampled_dimension`)."""
        return WALKERS_PER_DIMENSION * dimension if self.walkers is None else self.walkers

    def check(self, dimension: int) -> None:
        """Refuse settings out of range for ``dimension`` sampled coordinates.

        Raises:
            PosteriorError: For a walker count below twice the sampled coordinates or 4, a target,
                minimum, step limit or chunk below 1, a reset or adaptation step below 0, a
                burn-in fraction outside [0, 1) or a seed outside [0, 2**32 - 1].
        """
        walkers = self.walkers_for(dimension)
        if _not_int(walkers) or walkers < max(2 * dimension, 4):
            raise PosteriorError(
                f"--walkers must be an integer of at least twice the {dimension} sampled "
                f"coordinate(s) ({2 * dimension}: the searched parameters and the inert "
                f"coordinate) and at least 4 (two in each half), found {walkers!r}"
            )
        for label, value in (
            ("--ess", self.ess),
            ("--min-draws", self.min_draws),
            ("--max-steps", self.max_steps),
            ("chunk", self.chunk),
        ):
            if _not_int(value) or value < 1:
                raise PosteriorError(f"{label} must be a positive integer, found {value!r}")
        for label, value in (("reset_steps", self.reset_steps), ("adapt_steps", self.adapt_steps)):
            if _not_int(value) or value < 0:
                raise PosteriorError(f"{label} must be a non-negative integer, found {value!r}")
        burn = self.burn_fraction
        if isinstance(burn, bool) or not isinstance(burn, (int, float)):
            raise PosteriorError(f"the burn-in fraction must be in [0, 1), found {burn!r}")
        if not (math.isfinite(burn) and 0.0 <= burn < 1.0):
            raise PosteriorError(f"the burn-in fraction must be in [0, 1), found {burn!r}")
        kept = self.max_steps - math.floor(burn * self.max_steps)
        if kept < 2:
            raise PosteriorError(
                f"--max-steps {self.max_steps} keeps {kept} step(s) after the burn-in fraction "
                f"{burn:g}; a summary needs at least 2"
            )
        if _not_int(self.seed) or not 0 <= self.seed <= SEED_MAX:
            raise PosteriorError(
                f"--posterior-seed must be an integer in [0, {SEED_MAX}], found {self.seed!r}"
            )

    def as_json(self, dimension: int) -> dict[str, Any]:
        return {
            "walkers": self.walkers_for(dimension),
            "walkers_default": f"{WALKERS_PER_DIMENSION} x the sampled coordinates",
            "sampled_coordinates": dimension,
            "ess_target": self.ess,
            "min_draws": self.min_draws,
            "max_steps": self.max_steps,
            "burn_fraction": self.burn_fraction,
            "posterior_seed": self.seed,
            "chunk_steps": self.chunk,
            "check_factor": CHECK_FACTOR,
            "check_rule": CHECK_RULE,
            "min_chain_taus": MIN_CHAIN_TAUS,
            "rhat_max": RHAT_MAX,
            "max_stored_steps": MAX_STORED_STEPS,
            "move": MOVE,
            "de_scale": DE_SCALE,
            "de_jitter": DE_JITTER,
            "de_noise": DE_NOISE,
            "accept_target": ACCEPT_TARGET,
            "adapt_steps": self.adapt_steps,
            "adapt_until_step": self.adapt_until(),
            "adapt_interval": ADAPT_INTERVAL,
            "adapt_gain": ADAPT_GAIN,
            "adapt_factor_bounds": list(ADAPT_FACTOR_BOUNDS),
            "adapt_rule": ADAPT_RULE,
            "settle_taus": SETTLE_TAUS,
            "window_c": WINDOW_C,
            "reset_steps": self.reset_steps,
            "reset_until_step": self.reset_until(),
            "reset_delta_logp": reset_delta(dimension),
            "reset_delta_rule": RESET_DELTA_RULE,
            "reset_stall_steps": self.chunk,
            "reset_rule": RESET_RULE,
        }


def _not_int(value: Any) -> bool:
    return isinstance(value, bool) or not isinstance(value, int)


def reset_delta(dimension: int) -> float:
    """The reset threshold in log p for ``dimension`` sampled coordinates
    (:data:`RESET_DELTA_RULE`)."""
    return math.sqrt(dimension / 2.0)


def adapted_factor(log_factor: float, acceptance: float, update: int) -> float:
    """The log step factor after the ``update``-th adaptation update (from 1) at an interval's
    acceptance fraction ``acceptance`` (:data:`ADAPT_RULE`), within :data:`ADAPT_FACTOR_BOUNDS`."""
    low, high = (math.log(bound) for bound in ADAPT_FACTOR_BOUNDS)
    step = ADAPT_GAIN / math.sqrt(update) * (acceptance - ACCEPT_TARGET)
    return min(high, max(low, log_factor + step))


@dataclass(frozen=True)
class Reset:
    """One walker's reset (:data:`RESET_RULE`).

    Attributes:
        step: The steps run when it was reset (a chunk's end).
        walker: The reset walker's index (0-based, in the chain's walker order).
        source: The source walker's index (the walker it was copied from).
        chunk_mean_logp: Its mean log p over the chunk.
        median: The median of the walkers' chunk means.
        accepts: Its accepted proposals in the chunk.
        position_before: Its unit coordinates before the copy.
        logp_before: Its log p before the copy.
    """

    step: int
    walker: int
    source: int
    chunk_mean_logp: float
    median: float
    accepts: int
    position_before: tuple[float, ...]
    logp_before: float

    def as_json(self) -> dict[str, Any]:
        return {
            "step": self.step,
            "walker": self.walker,
            "source": self.source,
            "chunk_mean_logp": self.chunk_mean_logp,
            "median": self.median,
            "accepts": self.accepts,
            "position_before": list(self.position_before),
            "logp_before": self.logp_before,
        }


@dataclass(frozen=True)
class SkippedResets:
    """A chunk whose resets were skipped: ``flagged`` of its walkers were flagged, half the walkers
    or more (:data:`RESET_RULE`)."""

    step: int
    flagged: int

    def as_json(self) -> dict[str, Any]:
        return {"step": self.step, "flagged": self.flagged}


@dataclass(frozen=True)
class ResetCheck:
    """The mode-loss check of one reset (:func:`mode_loss`).

    Attributes:
        distance: From the reset walker's position before the copy to the nearest stored retained
            draw, each coordinate in units of its retained standard deviation.
        radius: The largest such distance from a reference draw no denser than the reset walker
            to the nearest draw of the other walkers (:data:`MODE_LOSS_RULE`).
        logp_quantile: The fraction of the stored retained draws' log p below its log p before the
            copy.
        flagged: After the first chunk and farther than ``radius`` from every stored retained
            draw: a region the retained chain never comes near.
    """

    step: int
    walker: int
    distance: float
    radius: float
    logp_quantile: float
    flagged: bool

    def as_json(self) -> dict[str, Any]:
        return {
            "step": self.step,
            "walker": self.walker,
            "distance": self.distance,
            "radius": self.radius,
            "logp_quantile": self.logp_quantile,
            "flagged": self.flagged,
        }


MODE_LOSS_REFERENCES = 512
"""The stored retained draws, evenly spaced through them, whose distances to the other walkers'
draws set the mode-loss radii."""

MODE_LOSS_LEAST = 32
"""The fewest reference draws a radius is taken over: a reset less dense than all but these takes
the least dense 32."""

MODE_LOSS_BLOCK = 16_384
"""The draws compared with the queries at a time in :func:`mode_loss`, bounding its memory."""

MODE_LOSS_RULE = (
    "on the stored retained draws (every stored_thinning-th retained step), each coordinate in "
    "units of its retained standard deviation: a reset's distance is from its position_before to "
    "the nearest draw, and its logp_quantile the fraction of the draws' log p below its "
    "logp_before; its radius is the largest distance from a reference draw (512 evenly spaced "
    "through the draws) whose log p is at most its logp_before (at least the 32 of least log p) "
    "to the nearest draw of the other walkers: how far a draw of the posterior no denser than the "
    "reset walker lies from the rest; a reset after the first chunk farther than its radius is "
    "flagged: the retained chain never comes near where that walker was, which may be a mode the "
    "resets emptied (its logp_quantile says how dense); the check reports and does not gate, and "
    "cannot see a mode emptied in the first chunk"
)
"""The statement of the mode-loss check every output carries."""


@dataclass(frozen=True)
class ModeLoss:
    """The mode-loss check of a chain's resets (:data:`MODE_LOSS_RULE`)."""

    checks: tuple[ResetCheck, ...]

    @property
    def flagged(self) -> tuple[ResetCheck, ...]:
        return tuple(check for check in self.checks if check.flagged)

    def as_json(self) -> dict[str, Any]:
        return {
            "rule": MODE_LOSS_RULE,
            "flagged": len(self.flagged),
            "checks": [check.as_json() for check in self.checks],
        }


def _nearest(
    queries: np.ndarray, owners: np.ndarray, points: np.ndarray, walkers: int
) -> np.ndarray:
    """Each query's distance to the nearest of ``points`` (steps x walkers, in step order, so
    point ``i`` is walker ``i % walkers``'s), skipping the points of the walker ``owners`` names
    for it (-1 for none)."""
    nearest = np.full(queries.shape[0], np.inf)
    squared = np.sum(queries**2, axis=1)
    for begin in range(0, points.shape[0], MODE_LOSS_BLOCK):
        block = points[begin : begin + MODE_LOSS_BLOCK]
        d2 = squared[:, None] + np.sum(block**2, axis=1)[None, :] - 2.0 * queries @ block.T
        walker = np.arange(begin, begin + block.shape[0]) % walkers
        d2[owners[:, None] == walker[None, :]] = np.inf
        nearest = np.minimum(nearest, d2.min(axis=1))
    return np.sqrt(np.maximum(nearest, 0.0))


def mode_loss(
    chain: np.ndarray,
    log_prob: np.ndarray,
    resets: Sequence[Reset],
    first_chunk: int,
    thinning: int,
) -> ModeLoss:
    """The mode-loss check (:data:`MODE_LOSS_RULE`) of ``resets`` against the retained ``chain``
    (steps, walkers, coordinates) and its ``log_prob`` (steps, walkers), on every ``thinning``-th
    step; a reset at or before step ``first_chunk`` is never flagged."""
    draws = np.asarray(chain[::thinning], dtype=np.float64)
    values = np.asarray(log_prob[::thinning], dtype=np.float64).ravel()
    _, walkers, dimension = draws.shape
    spread = draws.reshape(-1, dimension).std(axis=0)
    spread = np.where(spread > 0.0, spread, 1.0)
    points = (draws / spread).reshape(-1, dimension)
    references = np.unique(np.linspace(0, points.shape[0] - 1, MODE_LOSS_REFERENCES).astype(int))
    before = np.array([event.position_before for event in resets], dtype=np.float64)
    queries = np.concatenate([points[references], before.reshape(-1, dimension) / spread])
    owners = np.concatenate([references % walkers, np.full(len(resets), -1)])
    distance = _nearest(queries, owners, points, walkers)
    reference_distance = distance[: references.size]
    reference_logp = values[references]
    least = np.argsort(reference_logp, kind="stable")[:MODE_LOSS_LEAST]
    checks = []
    for event, d in zip(resets, distance[references.size :], strict=True):
        no_denser = reference_logp <= event.logp_before
        pool = no_denser if np.count_nonzero(no_denser) >= least.size else least
        radius = float(reference_distance[pool].max())
        checks.append(
            ResetCheck(
                event.step,
                event.walker,
                float(d),
                radius,
                float(np.count_nonzero(values < event.logp_before) / values.size),
                bool(event.step > first_chunk and d > radius),
            )
        )
    return ModeLoss(tuple(checks))


@dataclass(frozen=True)
class Chain:
    """What :func:`ensemble_sampler` returns.

    Attributes:
        chain: The retained steps, shape (steps, walkers, parameters), unit coordinates.
        log_prob: Their log posterior, shape (steps, walkers).
        steps: The steps taken in all, burn-in included.
        projected: The steps the stop rule was projected to need at the last check
            (:func:`projected_steps`).
        resets: Every reset, in order (all in the burn-in).
        skipped: Every chunk whose resets were skipped.
        step_factor: The adapted step factor the retained chain was sampled with.
        adapted_at: The step of the last adaptation update (0 when none).
        retained_acceptance: The acceptance fraction over the retained steps.
        mode_loss: The resets' mode-loss check (:func:`mode_loss`; None without a reset).
    """

    chain: np.ndarray = field(repr=False)
    log_prob: np.ndarray = field(repr=False)
    steps: int
    burn: int
    accepted: float
    autocorrelation: Autocorrelation
    shortfalls: tuple[Shortfall, ...]
    settings: SamplerSettings
    stopped: str
    rhat: np.ndarray | None = field(default=None, repr=False)
    projected: int | None = None
    resets: tuple[Reset, ...] = ()
    skipped: tuple[SkippedResets, ...] = ()
    step_factor: float = 1.0
    adapted_at: int = 0
    retained_acceptance: float = math.nan
    mode_loss: ModeLoss | None = None

    @property
    def last_reset(self) -> int:
        """The step of the last reset (0 when none)."""
        return self.resets[-1].step if self.resets else 0

    @property
    def last_change(self) -> int:
        """The step of the last reset or adaptation update (0 when none)."""
        return max(self.last_reset, self.adapted_at)

    @property
    def settle_taus(self) -> float:
        """The burn-in steps after :attr:`last_change`, over the largest usable ``tau`` (NaN
        without one)."""
        return settle_taus(self.autocorrelation, self.burn - self.last_change)

    @property
    def settled(self) -> bool:
        """Whether the retained chain begins at least :data:`SETTLE_TAUS` ``tau`` after
        :attr:`last_change`."""
        return bool(self.settle_taus >= SETTLE_TAUS)

    @property
    def draws(self) -> int:
        """The retained draws (steps after burn-in times walkers)."""
        return int(self.chain.shape[0] * self.chain.shape[1])

    @property
    def draws_short(self) -> bool:
        """Whether the retained draws are below the declared minimum."""
        return self.draws < self.settings.min_draws

    @property
    def converged(self) -> bool:
        """No coordinate is short, the retained draws reach the minimum and the retained chain
        is settled."""
        return not self.shortfalls and not self.draws_short and self.settled

    @property
    def stored_thinning(self) -> int:
        """``k``: ``posterior-draws.npz`` stores every k-th retained step (1 for a chain of at
        most :data:`MAX_STORED_STEPS`)."""
        return max(1, math.ceil(self.chain.shape[0] / MAX_STORED_STEPS))


def settle_taus(correlation: Autocorrelation, gap: int) -> float:
    """``gap`` steps over the largest usable ``tau`` of ``correlation`` (NaN without one); 0 for
    ``gap`` 0, any ``tau``."""
    tau = correlation.tau[correlation._usable]
    if gap <= 0:
        return 0.0
    return gap / float(tau.max()) if tau.size else math.nan


def settling_shortfall(settled: Mapping[str, Any], number: Callable[[Any], str]) -> str:
    """The shortfall of an unmet ``convergence.settled`` block, each number written by
    ``number``."""
    taus = settled["taus"]
    begins = "an unmeasured number of" if taus is None else number(taus)
    return (
        f"the retained chain is not settled: its retained steps begin {begins} tau after the "
        f"last reset or step-size update, below {number(settled['required_taus'])}"
    )


def projected_steps(
    correlation: Autocorrelation, settings: SamplerSettings, walkers: int, last_change: int = 0
) -> int | None:
    """The steps the stop rule is projected to need from the current ``tau`` estimates: the
    retained steps that give every coordinate :data:`MIN_CHAIN_TAUS` ``tau`` and the ESS target and
    the minimum draws, over the retained fraction, and at least the steps whose burn-in begins
    :data:`SETTLE_TAUS` ``tau`` after ``last_change``; None when no ``tau`` is finite and positive.
    A ``tau`` whose window is not found is a lower bound, and so is the projection."""
    tau = correlation.tau[correlation._usable]
    if tau.size == 0:
        return None
    longest = float(tau.max())
    retained = max(MIN_CHAIN_TAUS * longest, settings.ess * longest / walkers)
    retained = max(retained, settings.min_draws / walkers)
    needed = math.ceil(retained / (1.0 - settings.burn_fraction))
    if last_change and settings.burn_fraction > 0.0:
        needed = max(
            needed, math.ceil((last_change + SETTLE_TAUS * longest) / settings.burn_fraction)
        )
    return int(needed)


@dataclass(frozen=True)
class Limiting:
    """The coordinate of a check's largest ``tau`` (:func:`limiting`), and that ``tau`` with the
    walker of the largest contribution left out.

    Attributes:
        walker: The walker whose term, summed over the coordinate's window, is the largest.
        tau_without: The coordinate's ``tau`` from the other walkers (NaN with fewer than 3).
    """

    index: int
    tau: float
    walker: int
    tau_without: float


def limiting(chain: np.ndarray, correlation: Autocorrelation) -> Limiting | None:
    """The coordinate of ``correlation``'s largest usable ``tau`` on ``chain`` (steps, walkers,
    coordinates), its walker of the largest contribution and its ``tau`` without that walker; None
    without a usable ``tau``. ``tau`` is the walkers' mean of each one's term summed over the
    window, so a single walker's long excursion shows as a contribution far above the rest and a
    ``tau`` without it far below the whole ensemble's."""
    usable = correlation._usable
    if not usable.any():
        return None
    index = int(np.flatnonzero(usable)[np.argmax(correlation.tau[usable])])
    x = chain[:, :, index]
    window = int(correlation.window[index])
    contribution = 2.0 * _walker_terms(x)[: window + 1].sum(axis=0) - 1.0
    walker = int(np.argmax(contribution))
    tau_without = math.nan
    if x.shape[1] >= 3:
        tau_without = float(autocorrelation(np.delete(x, walker, axis=1), correlation.c).tau[0])
    return Limiting(index, float(correlation.tau[index]), walker, tau_without)


def progress_line(
    steps: int,
    correlation: Autocorrelation,
    retained: int,
    projected: int | None,
    withheld: int | None = None,
    worst: Limiting | None = None,
    names: Sequence[str] | None = None,
) -> str:
    """One convergence check's progress: the steps run, the largest ``tau`` estimate with, given
    ``worst`` (:func:`limiting`), its coordinate (named from ``names``) and its ``tau`` without the
    walker of the largest contribution, the shortest retained chain in ``tau`` and the steps the
    stop rule is projected to need; with ``withheld`` (the last reset or adaptation update), that
    the stop rule is met but the stop withheld because the retained chain does not begin
    :data:`SETTLE_TAUS` ``tau`` after it."""
    usable = correlation._usable
    if not usable.any():
        line = f"posterior: {steps} steps; no tau estimate yet"
    else:
        bound = "" if correlation.window_found[usable].all() else ", a lower bound"
        shortest = float(np.nanmin(correlation.chain_taus(retained)))
        where = ""
        if worst is not None:
            name = names[worst.index] if names is not None else f"coordinate {worst.index}"
            where = f" ({name}; {worst.tau_without:.4g} without walker {worst.walker})"
        line = (
            f"posterior: {steps} steps; largest tau {float(correlation.tau[usable].max()):.4g}"
            f"{where}{bound}; shortest chain {shortest:.3g} tau; projected need about "
            f"{projected} steps"
        )
    if withheld is not None:
        line += (
            f"; stop withheld: the retained steps begin at step {steps - retained}, fewer than "
            f"{SETTLE_TAUS} tau after the last reset or adaptation update at step {withheld}"
        )
    return line


def ensemble_sampler(
    log_prob: Callable[[np.ndarray], np.ndarray],
    start: Any,
    n_walkers: int | None = None,
    seed: int = 0,
    settings: SamplerSettings | None = None,
    report: Callable[[str], None] | None = None,
    names: Sequence[str] | None = None,
) -> Chain:
    """Sample ``log_prob`` with the differential-evolution move until every coordinate has
    converged, the retained draws reach ``settings.min_draws`` and the retained chain is settled,
    or ``settings.max_steps`` steps are taken (see the module docstring). Each check analyses the
    retained steps in place, a view of the chain, never a copy of it, and, with ``report``, prints
    one progress line naming the limiting coordinate (from ``names``, else its index).

    Each step moves the first half of the walkers, each by ``Y = X_k + gamma (X_i - X_j) + e``
    with ``X_i`` and ``X_j`` two distinct walkers of the second half drawn uniformly, ``gamma`` =
    :data:`DE_SCALE` / sqrt(2 D) times ``1 + DE_JITTER N(0, 1)`` times the step factor, and ``e``
    Gaussian of sd :data:`DE_NOISE` in each coordinate, accepted with probability ``min(1,
    p(Y) / p(X_k))`` (the proposal is symmetric: the pair (j, i) proposes the way back with the
    same step); then the second half against the first, updated. A half never proposes from its
    own walkers, so each half's update leaves the posterior invariant given the other's.

    The step factor is adapted every :data:`ADAPT_INTERVAL` steps up to
    :meth:`SamplerSettings.adapt_until` (:func:`adapted_factor`) and frozen after. At the end of
    each chunk up to :meth:`SamplerSettings.reset_until`, walkers are reset by :data:`RESET_RULE`
    (each a :class:`Reset`, and one progress line through ``report`` for each chunk with a reset
    or whose resets are skipped), from the third stream spawned from
    ``numpy.random.SeedSequence(seed)`` (:func:`choose_starts` takes the first two). A check whose
    retained steps do not begin :data:`SETTLE_TAUS` ``tau`` after the last reset or adaptation
    update does not stop the chain; when it meets every other stop condition, its progress line
    says the stop is withheld. The resets' bias is :data:`RESET_NOTE`'s; the returned chain carries
    their mode-loss check (:func:`mode_loss`).

    Args:
        log_prob: The log posterior, vectorised: points of shape (n, D) to values of shape (n,).
        start: The walkers' starts, shape (walkers, D), one distinct point per walker.
        n_walkers: The walkers (``len(start)`` when None; it must equal it).
        seed: The seed (overrides ``settings.seed``).
        settings: The ESS target, minimum draws, step limit, burn-in fraction and chunk.
        report: Where each check's progress line goes (none when None).
        names: The coordinates' names, for the progress lines.

    Raises:
        PosteriorError: If the settings are refused, the starts are not ``n_walkers`` distinct
            points or a start has no posterior density.
    """
    start = np.array(start, dtype=np.float64, ndmin=2)
    walkers, dimension = start.shape
    n_walkers = walkers if n_walkers is None else n_walkers
    settings = replace(settings or SamplerSettings(), walkers=n_walkers, seed=seed)
    settings.check(dimension)
    if walkers != n_walkers:
        raise PosteriorError(f"{walkers} start(s) for {n_walkers} walkers")
    if np.unique(start, axis=0).shape[0] != walkers:
        raise PosteriorError("the walkers' starts are not distinct points")
    rng = np.random.default_rng(seed)
    reset_rng = np.random.default_rng(np.random.SeedSequence(seed).spawn(3)[2])
    reset_until = settings.reset_until()
    adapt_until = settings.adapt_until()
    delta = reset_delta(dimension)
    resets: list[Reset] = []
    skipped: list[SkippedResets] = []
    position = start.copy()
    current = np.asarray(log_prob(position), dtype=np.float64)
    if not np.all(np.isfinite(current)):
        raise PosteriorError(
            f"{int(np.sum(~np.isfinite(current)))} start(s) have no posterior density"
        )
    halves = (np.arange(walkers // 2), np.arange(walkers // 2, walkers))
    gamma = DE_SCALE / math.sqrt(2.0 * dimension)
    log_factor = 0.0
    updates = adapted_at = 0
    interval_accepts = 0
    # The chain, its log posterior and each step's accepted proposals, in buffers allocated for
    # the first check and grown geometrically (to at least twice their size, or the next check's
    # steps, never beyond the step limit) when full: memory follows the steps run, a buffer is
    # copied only when it grows, and a check's retained steps are a view of it.
    next_check = min(settings.chunk, settings.max_steps)
    positions = np.empty((next_check, walkers, dimension))
    log_values = np.empty((next_check, walkers))
    step_accepts = np.empty(next_check)
    steps = 0
    while True:
        length = min(settings.chunk, settings.max_steps - steps)
        if steps + length > positions.shape[0]:
            capacity = min(
                settings.max_steps, max(steps + length, 2 * positions.shape[0], next_check)
            )
            positions = _grown(positions, capacity, steps)
            log_values = _grown(log_values, capacity, steps)
            step_accepts = _grown(step_accepts, capacity, steps)
        chunk_accepts = np.zeros(walkers, dtype=np.int64)
        for step in range(steps, steps + length):
            scale_factor = math.exp(log_factor)
            taken = 0
            for moving, partners in (halves, halves[::-1]):
                n = moving.size
                i = rng.integers(partners.size, size=n)
                j = (i + 1 + rng.integers(partners.size - 1, size=n)) % partners.size
                scale = gamma * scale_factor * (1.0 + DE_JITTER * rng.standard_normal(n))
                difference = position[partners[i]] - position[partners[j]]
                proposal = position[moving] + scale[:, None] * difference
                proposal += DE_NOISE * rng.standard_normal((n, dimension))
                new = np.asarray(log_prob(proposal), dtype=np.float64)
                accept = np.log(rng.random(n)) < new - current[moving]
                position[moving[accept]] = proposal[accept]
                current[moving[accept]] = new[accept]
                taken += int(accept.sum())
                chunk_accepts[moving[accept]] += 1
            positions[step] = position
            log_values[step] = current
            step_accepts[step] = taken
            interval_accepts += taken
            if (step + 1) % ADAPT_INTERVAL == 0 and step + 1 <= adapt_until:
                updates += 1
                acceptance = interval_accepts / (ADAPT_INTERVAL * walkers)
                log_factor = adapted_factor(log_factor, acceptance, updates)
                adapted_at = step + 1
                interval_accepts = 0
        steps += length
        if steps <= reset_until:
            done, flagged = reset_walkers(
                position,
                current,
                log_values[steps - length : steps],
                chunk_accepts,
                steps,
                delta,
                reset_rng,
            )
            if report is not None and done:
                report(
                    f"posterior: {steps} steps; reset {len(done)} walker(s) "
                    f"{[event.walker for event in done]} (burn-in, until step {reset_until})"
                )
            if not done and flagged:
                skipped.append(SkippedResets(steps, flagged))
                if report is not None:
                    report(
                        f"posterior: {steps} steps; warning: {flagged} of {walkers} walkers "
                        "flagged for reset, half or more, so none is reset"
                    )
            resets.extend(done)
        # A scheduled check within one chunk of the step limit is left to the limit's own.
        scheduled = steps >= next_check and settings.max_steps - steps >= settings.chunk
        if not scheduled and steps < settings.max_steps:
            continue
        burn = int(math.floor(settings.burn_fraction * steps))
        retained = positions[burn:steps]
        correlation = autocorrelation(retained)
        rhat = split_rhat(retained)
        short = shortfalls(correlation, settings.ess, rhat, retained.shape[0])
        enough = retained.shape[0] * walkers >= settings.min_draws
        last_change = max(resets[-1].step if resets else 0, adapted_at)
        projected = projected_steps(correlation, settings, walkers, last_change)
        met = not short and enough
        settled = settle_taus(correlation, burn - last_change) >= SETTLE_TAUS
        withheld = last_change if met and not settled else None
        if report is not None:
            worst = limiting(retained, correlation)
            report(
                progress_line(
                    steps, correlation, retained.shape[0], projected, withheld, worst, names
                )
            )
        if (met and settled) or steps >= settings.max_steps:
            chain = retained
            values = log_values[burn:steps]
            return Chain(
                chain=chain,
                log_prob=values,
                steps=steps,
                burn=burn,
                accepted=float(step_accepts[:steps].sum()) / (steps * walkers),
                autocorrelation=correlation,
                shortfalls=short,
                settings=settings,
                stopped="converged" if met and settled else "max_steps",
                rhat=rhat,
                projected=projected,
                resets=tuple(resets),
                skipped=tuple(skipped),
                step_factor=math.exp(log_factor),
                adapted_at=adapted_at,
                retained_acceptance=float(step_accepts[burn:steps].sum())
                / (chain.shape[0] * walkers),
                mode_loss=(
                    mode_loss(
                        chain,
                        values,
                        resets,
                        settings.chunk,
                        max(1, math.ceil(chain.shape[0] / MAX_STORED_STEPS)),
                    )
                    if resets
                    else None
                ),
            )
        # Release the check's view, so a buffer replaced when it next grows is freed at once.
        del retained
        next_check = max(steps + settings.chunk, math.ceil(CHECK_FACTOR * steps))


def reset_walkers(
    position: np.ndarray,
    current: np.ndarray,
    chunk_values: np.ndarray,
    chunk_accepts: np.ndarray,
    steps: int,
    delta: float,
    rng: np.random.Generator,
) -> tuple[list[Reset], int]:
    """Reset the walkers :data:`RESET_RULE` flags after the chunk whose log p are ``chunk_values``
    (steps, walkers) and whose accepted proposals per walker are ``chunk_accepts``, in place, in
    increasing walker order, each copied from a walker drawn uniformly by ``rng`` from those not
    flagged. Returns the resets and the walkers flagged; none is reset when the flagged are half
    the walkers or more, so a reset never copies from fewer than half."""
    means = chunk_values.mean(axis=0)
    median = float(np.median(means))
    flagged = (means < median - delta) | (chunk_accepts == 0)
    count = int(flagged.sum())
    if count == 0 or 2 * count >= flagged.size:
        return [], count
    healthy = np.flatnonzero(~flagged)
    done = []
    for walker in np.flatnonzero(flagged):
        source = int(healthy[rng.integers(healthy.size)])
        done.append(
            Reset(
                steps,
                int(walker),
                source,
                float(means[walker]),
                median,
                int(chunk_accepts[walker]),
                tuple(float(v) for v in position[walker]),
                float(current[walker]),
            )
        )
        position[walker] = position[source]
        current[walker] = current[source]
    return done, count


def _grown(buffer: np.ndarray, capacity: int, filled: int) -> np.ndarray:
    """``buffer`` with room for ``capacity`` steps, its first ``filled`` steps copied."""
    grown = np.empty((capacity, *buffer.shape[1:]))
    grown[:filled] = buffer[:filled]
    return grown


@dataclass(frozen=True)
class Starts:
    """The walkers' starts (:func:`choose_starts`).

    Attributes:
        unit: Shape (walkers, sampled coordinates), unit coordinates: each start's searched
            parameters (a distinct point of the region's sample), then its inert coordinate.
    """

    unit: np.ndarray = field(repr=False)
    drawn: np.ndarray = field(repr=False)
    region_inert: float
    empty: bool
    tries: int = INERT_START_TRIES

    @property
    def fell_back(self) -> int:
        """The starts whose inert coordinate took the region's value."""
        return int(np.count_nonzero(~np.asarray(self.drawn, dtype=bool)))

    def as_json(self) -> dict[str, Any]:
        where = (
            "distinct sample points of the whole box (the region is empty)"
            if self.empty
            else "distinct non-implausible sample points"
        )
        return {
            "rule": (
                f"the searched parameters from {where}; each start's inert coordinate drawn "
                "uniformly on [0, 1] from a stream of the posterior seed and redrawn up to "
                f"{self.tries} times while the start has no posterior density, then set to the "
                "region's value (refused when fewer than half the starts keep a drawn value)"
            ),
            "unit": np.asarray(self.unit).tolist(),
            "inert_tries": self.tries,
            "inert_region_value": self.region_inert,
            "inert_fell_back": self.fell_back,
            "inert_drawn": [bool(value) for value in self.drawn],
        }


def choose_starts(region: PriorRegion, result: Region, n_walkers: int, seed: int) -> Starts:
    """``n_walkers`` starts with a finite posterior density, reproducible for a given ``seed``.

    Each start's searched coordinates are a distinct point of the region's sample (its
    non-implausible points, or every point when the region is empty), taken in a random order from
    the first stream spawned from ``numpy.random.SeedSequence(seed)``, so the order is independent
    of the sampler's ``default_rng(seed)``. Its inert coordinate is drawn uniformly on [0, 1] from
    the second spawned stream, redrawn up to :data:`INERT_START_TRIES` times while the start has no
    posterior density, then the region's value (``result.inert``, where a non-implausible point is
    inside the prior by construction). Fewer than half the starts keeping a drawn value is refused
    rather than sampling a collapsed coordinate (see the module docstring).

    Raises:
        PosteriorError: If fewer distinct candidates than walkers are left (naming a larger
            ``--n``), counting a candidate without posterior density even at the region's inert
            value as unusable (so a candidate that fell back counts), or if fewer than half the
            starts keep a drawn inert value.
    """
    candidates = result.points if region.empty else result.points[result.non_implausible]
    candidates = np.unique(candidates, axis=0)
    kind = "sample" if region.empty else "non-implausible sample"
    if candidates.shape[0] < n_walkers:
        raise PosteriorError(
            f"the region has {candidates.shape[0]} distinct {kind} point(s), fewer than the "
            f"{n_walkers} walkers' starts: give a larger --n (the region's sample size, now "
            f"{result.n}) or fewer --walkers"
        )
    order_stream, inert_stream = np.random.SeedSequence(seed).spawn(2)
    order = np.random.default_rng(order_stream).permutation(candidates.shape[0])
    draw = np.random.default_rng(inert_stream)
    probability = LogPosterior(region)

    def finite(points: np.ndarray, inert: np.ndarray) -> np.ndarray:
        return np.isfinite(probability(np.column_stack([points, inert])))

    chosen: list[np.ndarray] = []
    drawn: list[bool] = []
    for begin in range(0, order.size, n_walkers):
        batch = candidates[order[begin : begin + n_walkers]]
        inert = draw.random(batch.shape[0])
        dense = finite(batch, inert)
        for _ in range(INERT_START_TRIES):
            retry = np.flatnonzero(~dense)
            if retry.size == 0:
                break
            inert[retry] = draw.random(retry.size)
            dense[retry] = finite(batch[retry], inert[retry])
        usable = dense.copy()
        fallen = np.flatnonzero(~dense)
        if fallen.size:
            inert[fallen] = float(result.inert)
            usable[fallen] = finite(batch[fallen], inert[fallen])
        for i in np.flatnonzero(usable):
            chosen.append(np.append(batch[i], inert[i]))
            drawn.append(bool(dense[i]))
        if len(chosen) >= n_walkers:
            break
    else:
        raise PosteriorError(
            f"only {len(chosen)} of the region's {candidates.shape[0]} distinct {kind} points "
            f"have a posterior density, fewer than the {n_walkers} walkers' starts: give a "
            "larger --n"
        )
    starts = Starts(
        unit=np.array(chosen[:n_walkers]),
        drawn=np.array(drawn[:n_walkers], dtype=bool),
        region_inert=float(result.inert),
        empty=bool(region.empty),
    )
    kept = n_walkers - starts.fell_back
    if 2 * kept < n_walkers:
        raise PosteriorError(
            f"only {kept} of the {n_walkers} walkers' starts keep a drawn inert coordinate "
            f"({starts.fell_back} fell back to the region's value {result.inert:g} after "
            f"{1 + INERT_START_TRIES} draws each), fewer than half: the move proposes along "
            "differences between walkers, so starts sharing one inert value would barely leave "
            "it. The posterior density is finite over little of the inert "
            "coordinate's range, so the emulator responds to an input no run file carries: "
            "check it (sensitivity) and refit it (emulate) before computing a new region with "
            "--posterior"
        )
    return starts


# Summaries.


@dataclass(frozen=True)
class Draws:
    """Retained draws and what :func:`summarise` reads beside them.

    Attributes:
        chain: Shape (steps, walkers, parameters), unit coordinates, in step order.
    """

    chain: np.ndarray = field(repr=False)
    parameters: tuple[Any, ...]
    ranges: tuple[ParameterRange, ...] | None = None
    inert: bool = False

    @property
    def samples(self) -> np.ndarray:
        """The draws, shape (steps x walkers, parameters)."""
        return self.chain.reshape(-1, self.chain.shape[-1])


def _scale_of(unit: float, parameter: Any) -> float:
    """A unit coordinate's scale coordinate (log10 of the value for ``log``)."""
    low, high = (float(b) for b in parameter.range)
    if parameter.scale == "log":
        return math.log10(low) + unit * (math.log10(high) - math.log10(low))
    return low + unit * (high - low)


def _physical_of_scale(value: float, scale: str) -> float:
    return float(10.0**value) if scale == "log" else float(value)


@dataclass(frozen=True)
class Interval:
    """A central interval at one level in the unit coordinate, the scale coordinate and physical
    units; ``width`` is its unit width, the fraction of the searched range in the scale
    coordinate."""

    level: float
    unit: tuple[float, float]
    scale_coordinate: tuple[float, float]
    physical: tuple[float, float]

    @property
    def width(self) -> float:
        return self.unit[1] - self.unit[0]

    def as_json(self) -> dict[str, Any]:
        return {
            "level": self.level,
            "unit": list(self.unit),
            "scale_coordinate": list(self.scale_coordinate),
            "physical": list(self.physical),
            "width_fraction_of_searched_range": self.width,
        }


@dataclass(frozen=True)
class TruthCheck:
    """A truth's CDF values ``q`` on the whole chain and each half, each placed below, inside or
    above ``bounds``, and the split-half verdict (:data:`AGREE` or :data:`SPLIT`)."""

    physical: float
    unit: float
    q: float
    q_first: float
    q_second: float
    bounds: tuple[float, float]

    def place(self, q: float) -> str:
        low, high = self.bounds
        return BELOW if q < low else ABOVE if q > high else INSIDE

    @property
    def verdict(self) -> str:
        return AGREE if self.place(self.q_first) == self.place(self.q_second) else SPLIT

    def as_json(self) -> dict[str, Any]:
        return {
            "physical": self.physical,
            "unit": self.unit,
            "q": self.q,
            "q_first_half": self.q_first,
            "q_second_half": self.q_second,
            "bounds": list(self.bounds),
            "placed": self.place(self.q),
            "placed_first_half": self.place(self.q_first),
            "placed_second_half": self.place(self.q_second),
            "split_half": self.verdict,
        }


@dataclass(frozen=True)
class ParameterSummary:
    """One parameter's summary (:func:`summarise`)."""

    name: str
    scale: str
    bounds: tuple[float, float]
    intervals: tuple[Interval, ...]
    mean: tuple[float, float, float]
    mode: tuple[float, float, float]
    non_implausible: ParameterRange | None
    truth: TruthCheck | None = None
    inert: bool = False

    def interval(self, level: float) -> Interval:
        """The interval at ``level``.

        Raises:
            PosteriorError: If the summary has no interval at that level.
        """
        for entry in self.intervals:
            if math.isclose(entry.level, level, rel_tol=0.0, abs_tol=1e-12):
                return entry
        raise PosteriorError(
            f"{self.name}: no interval at level {level:g} (levels "
            f"{[entry.level for entry in self.intervals]})"
        )

    def as_json(self) -> dict[str, Any]:
        point = ("unit", "scale_coordinate", "physical")
        return {
            "name": self.name,
            "inert": self.inert,
            "scale": self.scale,
            "searched_range": list(self.bounds),
            "intervals": [entry.as_json() for entry in self.intervals],
            "mean": dict(zip(point, self.mean, strict=True)),
            "mode": dict(zip(point, self.mode, strict=True)),
            "non_implausible": (
                None
                if self.non_implausible is None
                else {
                    "unit": list(self.non_implausible.unit),
                    "scale_coordinate": list(self.non_implausible.scale_coordinate),
                    "physical": list(self.non_implausible.physical),
                }
            ),
            "truth": None if self.truth is None else self.truth.as_json(),
        }


@dataclass(frozen=True)
class Summary:
    """What :func:`summarise` returns.

    Attributes:
        strong_pairs: ``(i, j, r)`` for every pair ``i < j`` with ``|r| > r_threshold``.
        pairs: The parameter pairs ``(i, j)``, ``i < j``, of the histograms.
        histograms: The draws per cell of each pair's ``GRID`` x ``GRID`` grid of the unit square,
            shape (pairs, GRID, GRID), the first index the pair's first parameter.
    """

    levels: tuple[float, ...]
    parameters: tuple[ParameterSummary, ...]
    correlation: np.ndarray = field(repr=False)
    r_threshold: float
    strong_pairs: tuple[tuple[int, int, float], ...]
    pairs: tuple[tuple[int, int], ...]
    histograms: np.ndarray = field(repr=False)
    draws: int
    split_bounds: tuple[float, float] | None = None

    @property
    def names(self) -> tuple[str, ...]:
        return tuple(entry.name for entry in self.parameters)

    @property
    def inert_index(self) -> int | None:
        """The inert coordinate's row (the last), or None."""
        rows = [d for d, entry in enumerate(self.parameters) if entry.inert]
        return rows[0] if rows else None

    @property
    def searched_names(self) -> tuple[str, ...]:
        """The searched parameters' names, in their order (every row but the inert one)."""
        return tuple(entry.name for entry in self.parameters if not entry.inert)

    def as_json(self) -> dict[str, Any]:
        names = self.names
        return {
            "levels": list(self.levels),
            "draws": self.draws,
            "parameters": [entry.as_json() for entry in self.parameters],
            "correlation": {"names": list(names), "r": self.correlation.tolist()},
            "r_threshold": self.r_threshold,
            "strong_pairs": [
                {"pair": [names[i], names[j]], "r": r} for i, j, r in self.strong_pairs
            ],
            "histograms": {
                "cells": GRID,
                "pairs": [[names[i], names[j]] for i, j in self.pairs],
                "file": POSTERIOR_NPZ,
            },
            "split_bounds": None if self.split_bounds is None else list(self.split_bounds),
        }


def check_levels(levels: Sequence[float]) -> tuple[float, ...]:
    """The levels, sorted; each must lie in (0, 1) and be distinct, else :class:`PosteriorError`."""
    values = tuple(float(level) for level in levels)
    if not values or any(not (math.isfinite(v) and 0.0 < v < 1.0) for v in values):
        raise PosteriorError(f"interval levels must lie in (0, 1), found {list(levels)}")
    if len(set(values)) != len(values):
        raise PosteriorError(f"interval levels must be distinct, found {list(levels)}")
    return tuple(sorted(values))


def default_split_bounds(levels: Sequence[float]) -> tuple[float, float]:
    """The central bounds of the largest level: ``((1 - L) / 2, 1 - (1 - L) / 2)``.

    A truth's ``q`` (the fraction of draws below it) inside these bounds agrees with the truth
    inside the level's interval, whose ends are interpolated between draws, except for a truth
    between the two draws next to an end.
    """
    tail = (1.0 - max(levels)) / 2.0
    return tail, 1.0 - tail


def _mode(values: np.ndarray) -> float:
    """The maximum of a binned Gaussian kernel density of ``values`` (Scott's bandwidth) on
    :data:`KDE_BINS` bins over their range: the bin centre."""
    low, high = float(values.min()), float(values.max())
    if high <= low:
        return low
    counts, edges = np.histogram(values, bins=KDE_BINS, range=(low, high))
    spacing = edges[1] - edges[0]
    bandwidth = float(np.std(values)) * values.size ** (-1.0 / 5.0)
    sigma = max(bandwidth / spacing, 1e-3)
    half = int(math.ceil(4.0 * sigma))
    offsets = np.arange(-half, half + 1)
    kernel = np.exp(-0.5 * (offsets / sigma) ** 2)
    density = fftconvolve(counts.astype(np.float64), kernel, mode="same")
    centre = int(np.argmax(density))
    return float(0.5 * (edges[centre] + edges[centre + 1]))


def _q(values: np.ndarray, truth: float) -> float:
    return float(np.count_nonzero(values < truth) / values.size)


def summarise(
    draws: Draws,
    levels: Sequence[float] = DEFAULT_LEVELS,
    truth: Mapping[str, float] | None = None,
    *,
    r_threshold: float = DEFAULT_R_THRESHOLD,
    split_bounds: tuple[float, float] | None = None,
) -> Summary:
    """The posterior's summary (see the module docstring).

    Args:
        truth: Each parameter's planted value in physical units (the inert coordinate's
            optional), or None.
        r_threshold: The ``|r|`` above which a pair is listed.
        split_bounds: The bounds a truth's ``q`` is placed against (the largest level's central
            bounds when None, :func:`default_split_bounds`).

    Raises:
        PosteriorError: If a level is out of range, there are fewer than 2 retained steps, or the
            truth does not give every searched parameter (and only those, and optionally the inert
            coordinate) a value in its range.
    """
    levels = check_levels(levels)
    chain = np.asarray(draws.chain, dtype=np.float64)
    if chain.ndim != 3 or chain.shape[0] < 2 or chain.shape[2] != len(draws.parameters):
        raise PosteriorError(
            f"draws of shape {chain.shape}: expected (steps >= 2, walkers, "
            f"{len(draws.parameters)})"
        )
    samples = chain.reshape(-1, chain.shape[2])
    half = chain.shape[0] // 2
    first = chain[:half].reshape(-1, chain.shape[2])
    second = chain[half:].reshape(-1, chain.shape[2])
    searched = draws.parameters[:-1] if draws.inert else draws.parameters
    inert = draws.parameters[-1] if draws.inert else None
    units = None if truth is None else check_truth(truth, searched, inert)
    last = len(draws.parameters) - 1
    if split_bounds is None and truth is not None:
        split_bounds = default_split_bounds(levels)
    ranges = {entry.name: entry for entry in draws.ranges or ()}

    parameters = []
    for d, parameter in enumerate(draws.parameters):
        values = samples[:, d]
        intervals = []
        for level in levels:
            tail = (1.0 - level) / 2.0
            low, high = (float(v) for v in np.quantile(values, [tail, 1.0 - tail]))
            scaled = (_scale_of(low, parameter), _scale_of(high, parameter))
            physical = tuple(_physical_of_scale(v, parameter.scale) for v in scaled)
            intervals.append(Interval(level, (low, high), scaled, physical))
        points = []
        for unit in (float(values.mean()), _mode(values)):
            scaled = _scale_of(unit, parameter)
            points.append((unit, scaled, _physical_of_scale(scaled, parameter.scale)))
        check = None
        if units is not None and units[d] is not None:
            u = units[d]
            check = TruthCheck(
                float(truth[parameter.name]),
                u,
                _q(values, u),
                _q(first[:, d], u),
                _q(second[:, d], u),
                tuple(float(b) for b in split_bounds),
            )
        parameters.append(
            ParameterSummary(
                parameter.name,
                parameter.scale,
                tuple(float(b) for b in parameter.range),
                tuple(intervals),
                points[0],
                points[1],
                ranges.get(parameter.name),
                check,
                bool(draws.inert and d == last),
            )
        )

    dimension = samples.shape[1]
    if dimension >= 2:
        with np.errstate(invalid="ignore", divide="ignore"):
            correlation = np.atleast_2d(np.corrcoef(samples, rowvar=False))
    else:
        correlation = np.ones((1, 1))
    pairs = tuple((i, j) for i in range(dimension) for j in range(i + 1, dimension))
    strong = tuple(
        (i, j, float(correlation[i, j]))
        for i, j in pairs
        if np.isfinite(correlation[i, j]) and abs(correlation[i, j]) > r_threshold
    )
    # One uint8 column of cells per coordinate (GRID < 256: a draw at exactly 1.0 gives GRID,
    # which would wrap), so no temporary the size of the whole chain is made; a pair's flat cell
    # index needs uint16.
    cells = [
        np.minimum((samples[:, d] * GRID).astype(np.uint8), GRID - 1) for d in range(dimension)
    ]
    histograms = np.zeros((len(pairs), GRID, GRID), dtype=np.int64)
    for p, (i, j) in enumerate(pairs):
        flat = cells[i].astype(np.uint16) * GRID + cells[j]
        histograms[p] = np.bincount(flat, minlength=GRID * GRID).reshape(GRID, GRID)
    return Summary(
        levels=levels,
        parameters=tuple(parameters),
        correlation=correlation,
        r_threshold=float(r_threshold),
        strong_pairs=strong,
        pairs=pairs,
        histograms=histograms,
        draws=int(samples.shape[0]),
        split_bounds=None if split_bounds is None else tuple(float(b) for b in split_bounds),
    )


@dataclass(frozen=True)
class ParameterClass:
    """One coordinate's classification (:func:`classify`), the values beside each flag.

    Attributes:
        constrained: Its 90% width is at most ``width_threshold`` of its range.
        width: That width, as a fraction of the range in the scale coordinate.
        degenerate: ``|r|`` with a parameter it is judged against is above ``r_threshold``.
    """

    name: str
    constrained: bool
    width: float
    width_threshold: float
    degenerate: bool
    max_abs_r: float
    partners: tuple[str, ...]
    r_threshold: float
    inert: bool = False
    abs_r: tuple[tuple[str, float], ...] = ()

    def as_json(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "inert": self.inert,
            "constrained": self.constrained,
            "width_90_fraction": self.width,
            "width_threshold": self.width_threshold,
            "degenerate": self.degenerate,
            "max_abs_r": None if math.isnan(self.max_abs_r) else self.max_abs_r,
            "partners": list(self.partners),
            "abs_r": {name: _finite_or_none(value) for name, value in self.abs_r},
            "r_threshold": self.r_threshold,
        }


def classify(
    summary: Summary, width_threshold: float, r_threshold: float
) -> tuple[ParameterClass, ...]:
    """Per summary row, two separate flags: ``constrained`` (its 90% interval's width at most
    ``width_threshold`` of its range in its scale coordinate) and ``degenerate`` (``|r| >
    r_threshold`` with a parameter it is judged against), the values beside each. A searched
    parameter is judged against the other searched parameters only, so the inert coordinate never
    makes one degenerate; the inert coordinate is judged against the searched parameters.

    Raises:
        PosteriorError: If the summary has no 90% interval.
    """
    names = summary.names
    searched = [d for d, entry in enumerate(summary.parameters) if not entry.inert]
    result = []
    for d, entry in enumerate(summary.parameters):
        width = entry.interval(CONSTRAINED_LEVEL).width
        others = searched if entry.inert else [k for k in searched if k != d]
        r = np.array([abs(float(summary.correlation[d, k])) for k in others])
        finite = r[np.isfinite(r)]
        max_abs_r = float(finite.max()) if finite.size else math.nan
        partners = tuple(
            names[k] for k, value in zip(others, r, strict=True) if value > r_threshold
        )
        result.append(
            ParameterClass(
                entry.name,
                bool(width <= width_threshold),
                float(width),
                float(width_threshold),
                bool(partners),
                max_abs_r,
                partners,
                float(r_threshold),
                bool(entry.inert),
                tuple((names[k], float(value)) for k, value in zip(others, r, strict=True)),
            )
        )
    return tuple(result)


# The truth file.


def check_truth(
    truth: Mapping[str, Any], parameters: Sequence[Any], inert: Any | None = None
) -> list[float | None]:
    """Each parameter's planted value's unit coordinate, then, with ``inert`` (the inert
    control's declaration), the inert coordinate's, or None when the truth does not give it (it is
    optional: no run file carries it).

    Raises:
        PosteriorError: If a searched parameter has no value, a name is neither a searched
            parameter nor the inert coordinate, or a value is not a finite number inside its
            range.
    """
    if not isinstance(truth, Mapping):
        raise PosteriorError(f"a truth is a mapping of parameter to value, found {truth!r}")
    names = [parameter.name for parameter in parameters]
    allowed = [*names, *([] if inert is None else [inert.name])]
    missing = [name for name in names if name not in truth]
    unknown = sorted(str(name) for name in truth if name not in allowed)
    if missing or unknown:
        optional = "" if inert is None else f" (and optionally the inert coordinate {inert.name})"
        raise PosteriorError(
            f"a truth gives every searched parameter {names} a value{optional} and nothing else "
            f"(missing {missing}, unknown {unknown})"
        )
    given = [*parameters, *([] if inert is None or inert.name not in truth else [inert])]
    units: list[float | None] = []
    for parameter in given:
        value = truth[parameter.name]
        low, high = (float(b) for b in parameter.range)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise PosteriorError(f"truth {parameter.name}: not a number ({value!r})")
        if not (math.isfinite(value) and low <= value <= high):
            raise PosteriorError(
                f"truth {parameter.name}: {value!r} is not a finite value in its "
                f"{'range' if parameter is inert else 'searched range'} [{low:g}, {high:g}]"
            )
        units.append(float(_unit_of(float(value), (low, high), parameter.scale)))
    if inert is not None and inert.name not in truth:
        units.append(None)
    return units


TRUTH_SUBSTEPS = "run.SubSteps"
"""The optional truth-file key of the SubSteps the planted run was made at; the dot keeps it apart
from every parameter name (a template's ``modules.parameters`` key)."""


def read_truth(
    path: Path, parameters: Sequence[Any], inert: Any | None = None
) -> tuple[dict[str, float], str, int | None]:
    """A truth file (YAML or JSON: each searched parameter, and optionally the inert coordinate
    ``inert``, to its planted value in physical units, and optionally :data:`TRUTH_SUBSTEPS`), its
    SHA-256 and its SubSteps (None when it gives none).

    Raises:
        PosteriorError: If the file is unreadable, its truth is refused (:func:`check_truth`) or
            its SubSteps is not an integer of at least 1.
    """
    path = Path(path)
    try:
        data = path.read_bytes()
        document = yaml.safe_load(data.decode("utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        raise PosteriorError(f"{path}: not a readable truth file ({exc})") from exc
    substeps = document.pop(TRUTH_SUBSTEPS, None) if isinstance(document, dict) else None
    if substeps is not None and (type(substeps) is not int or substeps < 1):
        raise PosteriorError(
            f"{path}: {TRUTH_SUBSTEPS}: {substeps!r} is not an integer of at least 1"
        )
    try:
        check_truth(document, parameters, inert)
    except PosteriorError as exc:
        raise PosteriorError(f"{path}: {exc}") from exc
    values = {parameter.name: float(document[parameter.name]) for parameter in parameters}
    if inert is not None and inert.name in document:
        values[inert.name] = float(document[inert.name])
    return values, sha256_bytes(data), substeps


# The files.


def refuse_written(directory: Path) -> None:
    """Refuse a directory whose ``posterior.json`` is already written (never replaced)."""
    path = Path(directory) / POSTERIOR_JSON
    if path.exists():
        raise PosteriorError(
            f"{path}: a posterior with these settings is already written and is never replaced; "
            "choose another --seed"
        )


def posterior_npz_bytes(chain: Chain, summary: Summary) -> bytes:
    """``posterior-draws.npz``: the retained chain (unit coordinates) and its log posterior, both
    thinned to the same every k-th step (:attr:`Chain.stored_thinning`), the pairs and their
    histograms (computed on the whole retained chain)."""
    k = chain.stored_thinning
    buffer = io.BytesIO()
    np.savez(
        buffer,
        chain=chain.chain[::k],
        log_prob=chain.log_prob[::k],
        pairs=np.array(summary.pairs, dtype=np.int64).reshape(-1, 2),
        histograms=summary.histograms,
    )
    return buffer.getvalue()


def _finite_or_none(value: float) -> float | None:
    return float(value) if math.isfinite(value) else None


def convergence_json(
    chain: Chain, names: Sequence[str], inert: int | None = None
) -> dict[str, Any]:
    """The sampler's run and convergence, per sampled coordinate (``names``, in the chain's order;
    ``inert`` the inert coordinate's column), with any shortfall and the conditions it names.

    ``retained_steps`` and ``retained_draws`` describe the whole retained chain, on which every
    figure is computed; ``stored_thinning`` is the ``k`` of the every k-th step
    ``posterior-draws.npz`` stores.
    """
    correlation = chain.autocorrelation
    ess = correlation.ess
    target = chain.settings.ess
    retained = int(chain.chain.shape[0])
    rhat = split_rhat(chain.chain) if chain.rhat is None else chain.rhat
    chain_taus = correlation.chain_taus(retained)
    return {
        "estimator": (
            "tau: the integrated autocorrelation time of the walker-averaged autocorrelation "
            "function, every moving walker centred on the ensemble mean (over the moving walkers "
            "and retained steps) and normalised by the pooled variance (the lag-0 term averaged "
            "over the moving walkers), a walker that never moves counted as fully correlated "
            "(1 at every lag), with Sokal's automatic window (c = "
            f"{correlation.c:g}), a coordinate with a walker that never moves a shortfall (its "
            "window treated as not found); ess: retained draws / tau; chain_taus: "
            "retained steps / tau; rhat: the split potential scale reduction factor over the two "
            "halves of every walker's retained steps (null when a sequence never moves or the "
            "chain has fewer than 4 retained steps); a coordinate converges when its window is "
            "found, its ess reaches the target, its chain_taus min_chain_taus and its rhat is at "
            "most rhat_max (an unavailable rhat a shortfall); the chain converges when every "
            "coordinate does, its retained draws reach min_draws and it is settled (its retained "
            "steps begin settle_taus tau, the largest, after the last reset or adaptation update)"
        ),
        "steps": chain.steps,
        "burn_in_steps": chain.burn,
        "retained_steps": retained,
        "retained_draws": chain.draws,
        "stored_thinning": chain.stored_thinning,
        "acceptance_fraction": chain.accepted,
        "stopped": chain.stopped,
        "converged": chain.converged,
        "draws_short": chain.draws_short,
        "parameters": [
            {
                "name": name,
                "inert": d == inert,
                "tau": _finite_or_none(correlation.tau[d]),
                "window": int(correlation.window[d]),
                "window_found": bool(correlation.window_found[d]),
                "ess": float(ess[d]),
                "chain_taus": _finite_or_none(chain_taus[d]),
                "rhat": _finite_or_none(rhat[d]),
            }
            for d, name in enumerate(names)
        ],
        "shortfall": [
            {
                "name": names[entry.index],
                "reason": entry.reason(target),
                "kinds": list(entry.kinds),
            }
            for entry in chain.shortfalls
        ],
        "adaptation": {
            "step_factor": chain.step_factor,
            "last_update_step": chain.adapted_at,
            "retained_acceptance": _finite_or_none(chain.retained_acceptance),
        },
        "resets": {
            "count": len(chain.resets),
            "last_step": chain.last_reset,
            "events": [event.as_json() for event in chain.resets],
            "skipped": [entry.as_json() for entry in chain.skipped],
            "mode_loss": None if chain.mode_loss is None else chain.mode_loss.as_json(),
            "note": RESET_NOTE,
        },
        "settled": {
            "last_change_step": chain.last_change,
            "taus": _finite_or_none(chain.settle_taus),
            "required_taus": SETTLE_TAUS,
            "met": chain.settled,
        },
    }


def posterior_document(
    region_document: Mapping[str, Any],
    region_path: Path,
    region_sha256: str,
    prior: PriorRegion,
    chain: Chain,
    summary: Summary,
    starts: Starts,
    truth: Mapping[str, Any] | None,
    npz_sha256: str,
    wall_seconds: float,
) -> dict[str, Any]:
    """``posterior.json``'s content (see the module docstring): the identities the region rests on
    (copied from its document, beside its file's SHA-256), the settings and seeds, the statements,
    the convergence and the summary.

    ``conditioned`` holds only what the posterior conditions (SubSteps when it is an input).
    ``settings`` holds ``senses``, the sense of each one-sided statistic with a usable likelihood
    column, and ``likelihood`` gains :data:`CENSORED_NOTE`, only when there is such a statistic.

    Raises:
        RuntimeError: If the summary's last row is not its one inert row (an internal failure:
            the summary is built from the sampled parameters, so no input reaches it).
    """
    names = summary.names
    inert = summary.inert_index
    if inert is None or inert != len(names) - 1 or len(summary.searched_names) != inert:
        raise RuntimeError(
            f"the summary's rows {list(names)} do not end in the one inert coordinate"
        )
    settings = chain.settings.as_json(len(names))
    senses = {c.column.statistic: c.sense for c in prior.columns.columns if c.sense != TWO_SIDED}
    if senses:
        settings["senses"] = senses
    return {
        "format_version": FORMAT_VERSION,
        "region": {"file": str(region_path), "sha256": region_sha256},
        "spec": region_document["spec"],
        "reducer_set_identity": region_document["reducer_set_identity"],
        "fit_definition": region_document["fit_definition"],
        "emulator": region_document["emulator"],
        "training": region_document["training"],
        "region_settings": region_document["settings"],
        "conditioned": dict(prior.conditioned),
        "searched": list(summary.searched_names),
        "inert": {
            "name": names[inert],
            "input": prior.inert_input,
            "column": inert,
            "region_value": starts.region_inert,
            "note": INERT_NOTE,
        },
        "sampled": list(names),
        "settings": settings,
        "levels": list(summary.levels),
        "libraries": {"numpy": np.__version__, "scipy": scipy.__version__},
        "likelihood": f"{LIKELIHOOD_NOTE}. {CENSORED_NOTE}" if senses else LIKELIHOOD_NOTE,
        "likelihood_noise": PIECEWISE_NOTE,
        "noise_approximation": NEAREST_RUN_NOTE,
        "weights": [
            {"statistic": c.column.statistic, "label": c.column.label, "weight": float(w)}
            for c, w in zip(prior.columns.columns, prior.weights, strict=True)
        ],
        "prior": PRIOR_NOTE,
        "region_empty": prior.empty,
        "prior_support": EMPTY_PRIOR if prior.empty else SUPPORT_NOTE,
        "region_reach": REACH_NOTE,
        "starts": starts.as_json(),
        "convergence": convergence_json(chain, names, inert),
        "summary": summary.as_json(),
        "truth": truth,
        "npz": {"file": POSTERIOR_NPZ, "sha256": npz_sha256},
        "manifest": (
            "regions/ is outside the store's manifest (runs/ and designs/); this file records the "
            f"SHA-256 of {REGION_JSON} and of {POSTERIOR_NPZ}"
        ),
        "wall_seconds": wall_seconds,
    }


def write_posterior(directory: Path, document: Mapping[str, Any], npz: bytes) -> Path:
    """Write ``posterior-draws.npz`` then ``posterior.json``, each atomically (the caller holds
    the store lock); return ``posterior.json``'s path.

    Raises:
        PosteriorError: If ``posterior.json`` is already written.
    """
    refuse_written(directory)
    write_atomic(Path(directory) / POSTERIOR_NPZ, npz)
    path = Path(directory) / POSTERIOR_JSON
    data = (json.dumps(document, indent=2, allow_nan=False) + "\n").encode("utf-8")
    write_atomic(path, data)
    return path


# Reading a written posterior.


@dataclass(frozen=True)
class PosteriorRecord:
    """A written posterior, read and checked by :func:`read_posterior`.

    Attributes:
        chain: The stored chain without its inert column, shape (steps, walkers, searched
            parameters), unit coordinates. It may be thinned (:data:`MAX_STORED_STEPS`), so it
            gives start points, never widths.
        full: The whole stored chain, shape (steps, walkers, sampled coordinates): ``chain`` and the
            inert column.
    """

    path: Path
    sha256: str
    document: Mapping[str, Any]
    draws_path: Path
    draws_sha256: str
    chain: np.ndarray = field(repr=False)
    full: np.ndarray = field(repr=False)
    levels: tuple[float, ...]
    summary: Summary
    data: bytes = field(repr=False)
    draws: bytes = field(repr=False)

    @property
    def samples(self) -> np.ndarray:
        """The stored draws' searched coordinates, shape (steps x walkers, searched parameters)."""
        return self.chain.reshape(-1, self.chain.shape[-1])


def _number(value: Any) -> float:
    """A JSON number (not a bool) as a float, else a ``TypeError``."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{value!r} is not a number")
    return float(value)


def _pair(values: Any) -> tuple[float, float]:
    """A JSON list of two numbers as a pair of floats, else a ``TypeError``."""
    if not isinstance(values, list) or len(values) != 2:
        raise TypeError(f"{values!r} is not a pair of numbers")
    return _number(values[0]), _number(values[1])


def _correlation(value: Any) -> float:
    """A recorded Pearson ``r``: null (a non-finite ``r``) as NaN, else a number, else a
    ``TypeError``."""
    return math.nan if value is None else _number(value)


def summary_of(
    document: Mapping[str, Any], where: Any, error: type[ValueError] = PosteriorError
) -> Summary:
    """The :class:`Summary` a ``posterior.json`` document records, for :func:`classify`.

    It holds the levels, rows (name, scale, searched range, intervals, the inert flag), correlation
    matrix (a null entry, a non-finite ``r``, as NaN), ``r_threshold`` and draws; the points, the
    region's ranges, the truths, the strong pairs and the histograms are not rebuilt.

    Raises:
        error: Naming ``where`` and the field (``summary.parameters[i].intervals[j]``,
            ``summary.correlation.r`` and so on) if a field it reads is missing or not a number
            (a pair not two numbers), or the correlation matrix is not one row and one column per
            summary row.
    """
    at = "summary"
    try:
        recorded = document["summary"]
        parameters = []
        for p, entry in enumerate(recorded["parameters"]):
            at = f"summary.parameters[{p}]"
            intervals = []
            for i, interval in enumerate(entry["intervals"]):
                at = f"summary.parameters[{p}].intervals[{i}]"
                intervals.append(
                    Interval(
                        _number(interval["level"]),
                        _pair(interval["unit"]),
                        _pair(interval["scale_coordinate"]),
                        _pair(interval["physical"]),
                    )
                )
            at = f"summary.parameters[{p}]"
            point = (math.nan, math.nan, math.nan)
            inert = entry["inert"]
            if not isinstance(inert, bool):
                raise TypeError(f"inert {inert!r} is not true or false")
            parameters.append(
                ParameterSummary(
                    str(entry["name"]),
                    str(entry["scale"]),
                    _pair(entry["searched_range"]),
                    tuple(intervals),
                    point,
                    point,
                    None,
                    inert=inert,
                )
            )
        at = "summary.correlation.r"
        rows = recorded["correlation"]["r"]
        r = np.array([[_correlation(v) for v in row] for row in rows], dtype=float)
        if r.shape != (len(parameters), len(parameters)):
            raise ValueError(f"correlation.r of shape {r.shape} for {len(parameters)} rows")
        at = "summary"
        draws = recorded["draws"]
        if isinstance(draws, bool) or not isinstance(draws, int):
            raise TypeError(f"draws {draws!r} is not an integer")
        return Summary(
            levels=tuple(_number(level) for level in recorded["levels"]),
            parameters=tuple(parameters),
            correlation=r,
            r_threshold=_number(recorded["r_threshold"]),
            strong_pairs=(),
            pairs=(),
            histograms=np.zeros((0, 0, 0)),
            draws=draws,
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise error(f"{where}: {at}: not the summary a posterior records ({exc!r})") from exc


def check_summary_rows(
    document: Mapping[str, Any],
    where: Any,
    searched: Sequence[str],
    inert: str,
    error: type[ValueError] = PosteriorError,
) -> None:
    """Refuse a ``posterior.json`` document whose summary rows are not exactly the searched
    parameters in their order, then the inert coordinate, last and the only row marked inert."""
    try:
        found = [(entry["name"], entry["inert"]) for entry in document["summary"]["parameters"]]
    except (KeyError, TypeError) as exc:
        raise error(f"{where}: summary.parameters: not summary rows ({exc!r})") from exc
    expected = [*((name, False) for name in searched), (inert, True)]
    if found != expected or not all(isinstance(flag, bool) for _, flag in found):
        raise error(
            f"{where}: summary.parameters rows {found} (name, inert), not the searched "
            f"parameters {list(searched)} in their order then the inert coordinate {inert!r}, "
            "marked inert"
        )


def searched_summary(summary: Summary) -> Summary:
    """``summary`` without its inert row and column (the searched parameters' rows and correlation
    submatrix)."""
    keep = [d for d, entry in enumerate(summary.parameters) if not entry.inert]
    return replace(
        summary,
        parameters=tuple(summary.parameters[d] for d in keep),
        correlation=summary.correlation[np.ix_(keep, keep)],
    )


def read_posterior(
    directory: Path,
    region: RegionRecord,
    spec: Any,
    fit: FitDefinition,
    *,
    reducer_identity: str | None = None,
    error: type[ValueError] = PosteriorError,
) -> PosteriorRecord:
    """The posterior written beside ``region`` (:func:`mimic_bench.region.read_region_directory`),
    read once (UTF-8) and checked; the caller holds the store lock.

    The checks, in order: the format version (:func:`refuse_format`); the presence of the recorded
    fields; the levels (:func:`check_levels`); the spec file's SHA-256 (the region's), the fit
    identity, the reducer-set identity (when given), the region file's SHA-256, the searched
    parameters (the region's), and the inert coordinate's name (the spec's) and column (the last);
    the summary's rows (:func:`check_summary_rows`) and values (:func:`summary_of`), each row's
    scale and searched range against the spec's sampled coordinate (:func:`sampled_parameters`);
    the draws file's SHA-256; and its chain's shape: at least 2 steps of points of the searched
    parameters and the inert coordinate. The levels a consumer needs are its own check. The scales
    and ranges are checked because they come from the model's ranges file, which the spec's SHA-256
    does not cover; the other values the writer computed (the intervals, the chain's points) are not
    checked again.

    Raises:
        error: Naming the file and the field at fault.
    """
    directory = Path(directory)
    path = directory / POSTERIOR_JSON
    where = str(path)
    document, data = read_json_object(path, "posterior record", error)
    refuse_format(document, path, error)
    keys = (
        "spec.sha256",
        "fit_definition.identity",
        "reducer_set_identity",
        "region.sha256",
        "npz.sha256",
        "searched",
        "inert.name",
        "inert.column",
        "levels",
    )
    (
        recorded_spec,
        recorded_fit,
        recorded_reducer,
        recorded_region,
        draws_sha256,
        searched,
        inert_name,
        inert_column,
        recorded_levels,
    ) = (field_at(document, key, where, error) for key in keys)
    try:
        levels = tuple(_number(level) for level in recorded_levels)
        check_levels(levels)
    except (TypeError, PosteriorError) as exc:
        raise error(f"{where}: levels {recorded_levels!r}: {exc}") from exc
    names = list(region.names)
    inert = spec.inert_control.name
    for key, recorded, expected, against in (
        ("spec.sha256", recorded_spec, region.document["spec"]["sha256"], f"{spec.source}'s"),
        ("fit_definition.identity", recorded_fit, fit.identity, f"the fit {fit.source}"),
        ("reducer_set_identity", recorded_reducer, reducer_identity, "the spec's reducer set now"),
        ("region.sha256", recorded_region, region.sha256, f"the SHA-256 of {region.path}"),
        ("searched", searched, names, "the region's searched parameters"),
        ("inert.name", inert_name, inert, "the spec's inert control"),
        ("inert.column", inert_column, len(names), "the chain's last, after the searched"),
    ):
        if expected is not None and recorded != expected:
            raise error(f"{where}: {key} {recorded!r}, not {expected!r} ({against})")
    check_summary_rows(document, where, names, inert, error)
    summary = summary_of(document, where, error)
    for p, (row, parameter) in enumerate(
        zip(summary.parameters, sampled_parameters(spec), strict=True)
    ):
        for key, recorded, expected in (
            ("scale", row.scale, parameter.scale),
            ("searched_range", row.bounds, tuple(map(float, parameter.range))),
        ):
            if recorded != expected:
                raise error(
                    f"{where}: summary.parameters[{p}].{key} {recorded!r}, not {expected!r} "
                    f"(the spec's {parameter.name})"
                )
    draws_path = directory / POSTERIOR_NPZ
    try:
        draws = draws_path.read_bytes()
    except OSError as exc:
        raise error(f"{draws_path}: unreadable ({exc.strerror})") from exc
    if sha256_bytes(draws) != draws_sha256:
        raise error(
            f"{draws_path}: SHA-256 {sha256_bytes(draws)}, not {draws_sha256} ({path.name}'s "
            "npz.sha256)"
        )
    try:
        with np.load(io.BytesIO(draws)) as npz:
            chain = np.asarray(npz["chain"], dtype=np.float64)
    except (OSError, ValueError, KeyError) as exc:
        raise error(f"{draws_path}: no readable chain ({exc})") from exc
    if (
        chain.ndim != 3
        or chain.shape[2] != len(names) + 1
        or chain.shape[0] < 2
        or chain.shape[1] < 1
    ):
        raise error(
            f"{draws_path}: chain of shape {chain.shape} is not at least 2 steps of points of the "
            f"{len(names)} searched parameters and the inert coordinate"
        )
    return PosteriorRecord(
        path,
        sha256_bytes(data),
        document,
        draws_path,
        draws_sha256,
        chain[:, :, : len(names)],
        chain,
        levels,
        summary,
        data,
        draws,
    )


def report_posterior(
    chain: Chain,
    summary: Summary,
    prior: PriorRegion,
    report: Callable,
    starts: Starts | None = None,
) -> None:
    """Print the posterior through ``report``: the run, the adapted step, the resets and their
    mode-loss check, the starts, each coordinate's diagnostics and intervals, any shortfall and the
    strong pairs. A planted truth is never printed: the progress log is read without the truth
    (``plant score`` writes its placement)."""
    settings = chain.settings
    names = summary.names
    report(
        f"posterior: {settings.walkers} walkers, {chain.steps} steps ({chain.burn} burn-in), "
        f"{chain.draws} retained draws, acceptance {chain.accepted:.3f}; ESS target "
        f"{settings.ess}, minimum draws {settings.min_draws}, step limit {settings.max_steps}, "
        f"seed {settings.seed}"
    )
    report(
        f"prior: {EMPTY_PRIOR if prior.empty else 'flat on the non-implausible region'}; the "
        "inert coordinate sampled flat on [0, 1]"
    )
    report(
        f"step: factor {chain.step_factor:.4g} of the full step, adapted until step "
        f"{chain.adapted_at}; retained acceptance {chain.retained_acceptance:.3f} (target "
        f"{ACCEPT_TARGET:g})"
    )
    report(
        f"resets: {len(chain.resets)} in the burn-in"
        + (f", the last at step {chain.last_reset}" if chain.resets else "")
        + (
            f"; {len(chain.skipped)} chunk(s) skipped, half or more flagged"
            if chain.skipped
            else ""
        )
        + f"; retained steps begin {chain.settle_taus:.3g} tau after step {chain.last_change}"
        + f" (at least {SETTLE_TAUS} required)"
    )
    if chain.mode_loss is not None:
        flagged = chain.mode_loss.flagged
        report(
            f"mode-loss check: {len(flagged)} of {len(chain.mode_loss.checks)} reset(s) flagged"
            + "".join(
                f"; walker {c.walker} at step {c.step}, {c.distance:.3g} sd from every retained "
                f"draw (radius {c.radius:.3g}), log p at quantile {c.logp_quantile:.3g}"
                for c in flagged
            )
            + (
                ": the retained chain never comes near where these walkers were, which may be a "
                "mode the resets emptied"
                if flagged
                else ""
            )
        )
    if starts is not None:
        report(
            f"starts: {starts.fell_back} of {len(starts.drawn)} took the region's inert value "
            f"{starts.region_inert:g} (no posterior density in {1 + starts.tries} draws)"
        )
    report(f"levels: {', '.join(f'{level:g}' for level in summary.levels)}")
    ess = chain.autocorrelation.ess
    rhat = split_rhat(chain.chain) if chain.rhat is None else chain.rhat
    for d, entry in enumerate(summary.parameters):
        intervals = "; ".join(
            f"{i.level:g} [{i.physical[0]:.6g}, {i.physical[1]:.6g}] (width {i.width:.3f})"
            for i in entry.intervals
        )
        label = f"{entry.name} (inert coordinate)" if entry.inert else entry.name
        rhat_text = f"{rhat[d]:.4f}" if math.isfinite(rhat[d]) else "unavailable"
        report(
            f"  {label}: ESS {ess[d]:.0f} (tau {chain.autocorrelation.tau[d]:.4g}), split R-hat "
            f"{rhat_text}; mean {entry.mean[2]:.6g}, mode {entry.mode[2]:.6g}; {intervals}"
        )
    if chain.converged:
        report(
            "window found, ESS target, chain length, split R-hat and minimum draws reached for "
            "every sampled coordinate, and the retained chain settled"
        )
    else:
        if chain.draws_short:
            report(
                f"shortfall: {chain.draws} retained draws, below the minimum {settings.min_draws}"
            )
        if not chain.settled:
            report(
                f"shortfall: the retained steps begin {chain.settle_taus:.3g} tau after the last "
                f"reset or adaptation update at step {chain.last_change}, below {SETTLE_TAUS}"
            )
        for entry in chain.shortfalls:
            report(f"shortfall: {names[entry.index]}: {entry.reason(settings.ess)}")
        if chain.stopped == "max_steps":
            need = "an unknown number of" if chain.projected is None else f"about {chain.projected}"
            report(
                f"not converged at the step limit {settings.max_steps}: the stop rule is projected "
                f"to need {need} steps. This directory cannot be extended: compute a new region "
                "with another --seed and a larger --max-steps"
            )
    pairs = ", ".join(f"{names[i]}-{names[j]} r = {r:+.3f}" for i, j, r in summary.strong_pairs)
    report(f"pairs with |r| > {summary.r_threshold:g}: {pairs or 'none'}")
