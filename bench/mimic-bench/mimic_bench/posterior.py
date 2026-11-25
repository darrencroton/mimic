"""The posterior of a fit definition on a saved emulator, inside its non-implausible region.

Likelihood (:func:`log_likelihood`). At a parameter point x, over the usable columns k of the fit
definition (:func:`mimic_bench.region.usable_columns`)::

    log L(x) = -1/2 sum_k [ w_s(k) (E_k(x) - z_k)^2 / S_k(x) + ln S_k(x) ]
    S_k(x)   = var_emu_k(x) + nugget_k + V_k(x) + sigma_obs_k^2 + sigma_disc_k^2

with the terms of the implausibility's denominator (:mod:`mimic_bench.region`) and ``w_s(k)`` the
weight of column k's statistic. The weight multiplies the chi^2 term only, as design entry D4
states; the ``ln S_k`` term is kept, unweighted, because ``var_emu_k`` and ``V_k`` depend on x (a
Gaussian's normalisation is not a constant here), and the constant ``-1/2 ln 2 pi`` per column is
dropped. ``V_k(x)`` is the noise variance of the training run nearest to x
(:data:`mimic_bench.region.NEAREST_RUN_NOTE`), so ``S_k``, and so the likelihood, are piecewise
constant in ``V_k``, with a jump wherever the nearest run changes (:data:`PIECEWISE_NOTE`).

Prior (:func:`log_prior`). Flat in the searched parameters' unit coordinates, which are linear in
each parameter's scale coordinate, so flat in log10 of the value for a ``log`` parameter and in the
value for a ``linear`` one (:data:`PRIOR_NOTE`): ``0`` inside the searched unit box where the
point is non-implausible (its second-largest ``I`` below the fit definition's cut, evaluated
directly at the point), ``-inf`` elsewhere. When the region is empty the prior is the whole box,
and every output flags it. SubSteps and the inert coordinate are conditioned at the region's values
(:class:`mimic_bench.region.Region`). The likelihood and the prior share one emulator prediction
per point (:class:`LogPosterior`).

Sampler (:func:`stretch_sampler`). The affine-invariant ensemble sampler with the stretch move
(Goodman and Weare 2010, scale ``a`` = :data:`STRETCH_SCALE`), the walkers updated in two halves,
each half moved against the other, in the unit cube of the searched parameters. The number of
walkers defaults to :data:`WALKERS_PER_DIMENSION` times the dimension; the starts are distinct
points of the region's sample (:func:`choose_starts`: non-implausible ones, or any when the region
is empty). It runs in chunks of :data:`CHUNK_STEPS` steps until every parameter's effective sample
size reaches a target and the retained draws a minimum, or a step limit is reached; the first
``burn_fraction`` of the steps (default half) is discarded as burn-in, and a shortfall is reported
per parameter, never raised.

Effective sample size (:func:`autocorrelation`). Per parameter, the autocorrelation function of
each walker's retained chain (its own mean subtracted, normalised at lag 0), averaged over the
walkers; ``tau(M) = 1 + 2 sum_{t=1}^{M} rho(t)``, with Sokal's automatic window: the smallest
``M >= c tau(M)``, ``c`` = :data:`WINDOW_C`. When no lag satisfies it the window is the chain's
last lag and ``tau`` is a lower bound, reported as a shortfall. ESS = retained draws (steps times
walkers) / ``tau``.

Summaries (:func:`summarise`, :func:`classify`). Per parameter, in its unit coordinate, its scale
coordinate and physical units: central intervals at the declared levels, the posterior mean and the
mode of a 1-D kernel density (both computed in the scale coordinate and mapped to physical units:
for a ``log`` parameter the physical "mean" is 10 to the mean of log10, the geometric mean), the
region's non-implausible min-max, and each interval's width as a fraction of the searched range in
the scale coordinate (the width in the unit coordinate); the pairwise Pearson ``r`` with the pairs
above a threshold; the draws' 2-D histograms on the region's :data:`mimic_bench.region.GRID` grid;
with a truth, each parameter's CDF value ``q`` (the fraction of draws below it) on the whole chain
and on each half of the retained steps, each placed below, inside or above bounds passed in, and a
split-half verdict: ``agree`` when the halves are placed alike, ``split`` otherwise.
:func:`classify` flags each parameter ``constrained`` (its 90% width at most a threshold of its
searched range) and ``degenerate`` (``|r|`` above a threshold with another parameter), the values
beside each.

Files. ``region --posterior`` (:func:`mimic_bench.region.region_command`) computes the posterior in
the call that writes the region and writes ``posterior.json`` and ``posterior-draws.npz`` beside
``region.json`` (:func:`write_posterior`); like a region, a written posterior is never replaced.
``posterior.json`` records the region file's SHA-256, the identities the region rests on, the
settings and seeds, the likelihood's and prior's statements, the sampler's convergence and every
summary; ``posterior-draws.npz`` holds the retained chain (unit coordinates), its log posterior and
the pair histograms, and its SHA-256 is in ``posterior.json``.

Usage:
    prior = prior_region(emulator, training, fit, result)
    starts = choose_starts(prior, result, n_walkers, seed)
    chain = stretch_sampler(LogPosterior(prior), starts, n_walkers, seed)
    summary = summarise(Draws(chain.chain, parameters, result.ranges), DEFAULT_LEVELS)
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
from mimic_bench.fit_definition import FitDefinition
from mimic_bench.provenance import sha256_bytes
from mimic_bench.region import (
    GRID,
    NEAREST_RUN_NOTE,
    REGION_JSON,
    SEED_MAX,
    NoiseLookup,
    ParameterRange,
    Region,
    UsableColumns,
    _ranked,
    _unit_of,
    refuse_check_definition,
    searched_inputs,
    usable_columns,
)
from mimic_bench.store import _write_atomic
from mimic_bench.training import TrainingData
from scipy.signal import fftconvolve

FORMAT_VERSION = 1
"""The version of ``posterior.json``'s layout."""

POSTERIOR_JSON = "posterior.json"
POSTERIOR_NPZ = "posterior-draws.npz"

STRETCH_SCALE = 2.0
"""The stretch move's scale ``a`` (Goodman and Weare 2010)."""

WALKERS_PER_DIMENSION = 4
"""The default walkers per searched parameter."""

DEFAULT_ESS = 1000
"""The default effective-sample-size target per parameter."""

DEFAULT_MIN_DRAWS = 200_000
"""The default minimum of retained draws (steps after burn-in times walkers)."""

DEFAULT_MAX_STEPS = 20_000
"""The default step limit (each step moves every walker once)."""

DEFAULT_BURN = 0.5
"""The default burn-in: the first half of the steps."""

CHUNK_STEPS = 500
"""The steps run between two convergence checks."""

WINDOW_C = 5.0
"""Sokal's automatic window constant ``c``."""

DEFAULT_LEVELS = (0.68, 0.90, 0.9974)
"""The default central-interval levels: 68%, 90% and a containment level (0.9974 is a rounded
placeholder; a caller passes its own, for example ``1 - 0.10 / 39``)."""

CONSTRAINED_LEVEL = 0.90
"""The level whose width :func:`classify` compares with its threshold."""

DEFAULT_R_THRESHOLD = 0.5
"""The default ``|r|`` above which :func:`summarise` lists a pair."""

KDE_BINS = 1024
"""The bins of the binned kernel density whose maximum is the mode."""

LIKELIHOOD_NOTE = (
    "log L = -1/2 sum_k [w_s (E_k - z_k)^2 / S_k + ln S_k], S_k = var_emu_k + nugget_k + V_k + "
    "sigma_obs_k^2 + sigma_disc_k^2, over the usable columns; the statistic's weight w_s "
    "multiplies the chi^2 term only, and the ln S_k term is kept, unweighted, because var_emu_k "
    "and V_k depend on x; the constant -1/2 ln 2 pi per column is dropped"
)
"""The statement of the likelihood every output carries."""

PIECEWISE_NOTE = (
    "V_k(x) is the noise variance of the nearest training run, so S_k, and so the likelihood, is "
    "piecewise constant in V_k, with a jump wherever the nearest run changes"
)
"""The statement of the likelihood's noise term every output carries."""

PRIOR_NOTE = (
    "flat in the searched parameters' unit coordinates, which are linear in each parameter's "
    "scale coordinate (so flat in log10 of the value for a log parameter, in the value for a "
    "linear one): 0 inside the searched unit box where the second-largest I is below the cut "
    "(evaluated directly at each point), -inf elsewhere; the whole box when the region is empty"
)
"""The statement of the prior every output carries."""

EMPTY_PRIOR = "the whole searched box: the region is empty, so the prior is not restricted"
"""The flag of a prior over the whole box."""

AGREE = "agree"
SPLIT = "split"
BELOW, INSIDE, ABOVE = "below", "inside", "above"


class PosteriorError(ValueError):
    """A posterior that cannot be made as asked: settings out of range, too few distinct starts,
    a start with no posterior density, or a truth file that is unreadable or does not give every
    searched parameter a value in its range. A refused input (exit 1)."""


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
    """What one emulator prediction gives at a set of points.

    Attributes:
        log_likelihood: ``log L`` per point.
        second: The second-largest ``I`` per point (the largest with one usable column).
    """

    log_likelihood: np.ndarray = field(repr=False)
    second: np.ndarray = field(repr=False)


def _terms(
    emulator: Any,
    lookup: NoiseLookup,
    columns: UsableColumns,
    weights: np.ndarray,
    X: np.ndarray,
) -> Terms:
    """``log L`` and the second-largest ``I`` at points ``X`` of the emulator's input space, from
    one prediction (``I`` exactly as :func:`mimic_bench.region.implausibility` computes it)."""
    X = np.asarray(X, dtype=np.float64)
    names = [column.name for column in columns.columns]
    prediction = emulator.predict(X, None, names)
    _, V = lookup.nearest(X)
    target = np.array([column.target for column in columns.columns])
    sigma = np.array([c.sigma_obs**2 + c.sigma_disc**2 for c in columns.columns])
    total = prediction.var_emu + prediction.nugget[None, :] + V + sigma[None, :]
    residual = prediction.mean - target[None, :]
    I = np.abs(residual) / np.sqrt(total)
    if not np.all(np.isfinite(I)):
        raise RuntimeError("an implausibility is not finite (a non-finite prediction or variance)")
    chi2 = residual**2 / total
    log_likelihood = -0.5 * np.sum(weights[None, :] * chi2 + np.log(total), axis=1)
    _, second, _, _ = _ranked(I)
    return Terms(log_likelihood, second)


def log_likelihood(emulator: Any, training: TrainingData, fit: FitDefinition, X: Any) -> np.ndarray:
    """``log L`` at points ``X`` of the emulator's input space (with ``u_SubSteps`` when it is an
    input, and the inert coordinate), over the usable columns (see the module docstring: the
    weight multiplies the chi^2 term only, the ``ln S_k`` term is kept unweighted because
    ``var_emu_k`` and ``V_k`` depend on x, and ``V_k`` from the nearest training run makes the
    likelihood piecewise constant in ``V_k``, jumping between runs' cells).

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
    """The prior's support and what evaluates it: the searched unit box restricted to the
    non-implausible points of ``fit`` on ``emulator`` at the region's SubSteps and inert
    coordinate (:func:`prior_region`).

    Attributes:
        emulator, training, fit: What the region was computed from.
        columns: The usable columns.
        lookup: Their nearest-run noise lookup.
        weights: Each usable column's statistic weight.
        cut: The fit definition's implausibility cut.
        empty: Whether the region is empty (the prior is then the whole box).
        conditioned: The conditioned inputs with their unit values.
        searched: The searched parameters' indices among the emulator's inputs.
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

    @property
    def dimension(self) -> int:
        """The number of searched parameters."""
        return len(self.searched)


def prior_region(
    emulator: Any, training: TrainingData, fit: FitDefinition, result: Region
) -> PriorRegion:
    """The prior of ``result``, a region of ``fit`` on ``emulator`` (its cut, its conditioned
    SubSteps and inert coordinate, and whether it is empty).

    Raises:
        PosteriorError: If ``fit`` is a check definition.
        RegionError: If no masked column is usable.
    """
    refuse_check_definition(fit, "the posterior's prior", PosteriorError)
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
        conditioned=dict(result.conditioned),
        searched=searched_inputs(emulator.inputs),
    )


def _prior_values(region: PriorRegion, second: np.ndarray) -> np.ndarray:
    """The prior at points inside the box whose second-largest ``I`` is ``second``."""
    if region.empty:
        return np.zeros(second.shape)
    return np.where(second < region.cut, 0.0, -np.inf)


def _in_box(unit: np.ndarray) -> np.ndarray:
    return np.all((unit >= 0.0) & (unit <= 1.0), axis=1)


def log_prior(region: PriorRegion, X: Any) -> np.ndarray:
    """The log prior at points ``X`` of the emulator's input space: 0 inside the searched unit box
    where the second-largest ``I`` is below the cut (evaluated directly at each point; the whole
    box when the region is empty, :attr:`PriorRegion.empty`), ``-inf`` elsewhere. Flat in the
    unit coordinates, which are linear in each parameter's scale coordinate: flat in log10 of the
    value for a ``log`` parameter (:data:`PRIOR_NOTE`)."""
    X = np.atleast_2d(np.asarray(X, dtype=np.float64))
    values = np.full(X.shape[0], -np.inf)
    inside = _in_box(X[:, list(region.searched)])
    if np.any(inside):
        terms = _terms(region.emulator, region.lookup, region.columns, region.weights, X[inside])
        values[inside] = _prior_values(region, terms.second)
    return values


class LogPosterior:
    """``log L + log prior`` at points of the searched unit cube (SubSteps and the inert
    coordinate conditioned as the region was), from one emulator prediction per point inside
    the box; a point outside it is ``-inf`` without a prediction. Counts the points it predicts
    (:attr:`evaluations`)."""

    def __init__(self, region: PriorRegion) -> None:
        self.region = region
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
        window: Sokal's window ``M``.
        window_found: Whether some lag satisfied ``M >= c tau(M)`` (else ``tau`` is a lower
            bound).
        draws: The draws (steps times walkers).
        c: The window constant.
    """

    tau: np.ndarray
    window: np.ndarray
    window_found: np.ndarray
    draws: int
    c: float

    @property
    def ess(self) -> np.ndarray:
        """Draws / ``tau`` per parameter (0 where ``tau`` is not finite)."""
        with np.errstate(invalid="ignore", divide="ignore"):
            return np.where(np.isfinite(self.tau), self.draws / self.tau, 0.0)


def _walker_acf(x: np.ndarray) -> np.ndarray:
    """The autocorrelation function of each column of ``x`` (steps, walkers), each walker's mean
    subtracted and normalised at lag 0 (a walker that never moves counts as fully correlated),
    averaged over the walkers."""
    steps = x.shape[0]
    centred = x - x.mean(axis=0, keepdims=True)
    size = 1 << (2 * steps - 1).bit_length()
    spectrum = np.fft.rfft(centred, n=size, axis=0)
    acf = np.fft.irfft(spectrum * np.conj(spectrum), n=size, axis=0)[:steps]
    zero = acf[0] <= 0.0
    with np.errstate(invalid="ignore", divide="ignore"):
        normalised = acf / acf[0]
    normalised[:, zero] = 1.0
    return normalised.mean(axis=1)


def autocorrelation(chain: Any, c: float = WINDOW_C) -> Autocorrelation:
    """Each parameter's integrated autocorrelation time from the walker-averaged autocorrelation
    with Sokal's automatic window (see the module docstring), and the draws it rests on.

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
            rho = _walker_acf(chain[:, :, d])
            taus = 2.0 * np.cumsum(rho) - 1.0
            satisfied = np.flatnonzero(np.arange(steps) >= c * taus)
            found[d] = satisfied.size > 0
            window[d] = satisfied[0] if found[d] else steps - 1
            tau[d] = taus[window[d]]
    return Autocorrelation(tau, window, found, steps * walkers, float(c))


@dataclass(frozen=True)
class Shortfall:
    """One parameter's shortfall: its ESS below the target, or its window not found."""

    index: int
    ess: float
    tau: float
    window_found: bool

    def reason(self, target: int) -> str:
        if not self.window_found:
            return f"no Sokal window within the chain (tau >= {self.tau:.4g} is a lower bound)"
        return f"ESS {self.ess:.0f} below the target {target}"


def shortfalls(correlation: Autocorrelation, target: int) -> tuple[Shortfall, ...]:
    """The parameters whose ESS is below ``target`` or whose window was not found."""
    ess = correlation.ess
    return tuple(
        Shortfall(d, float(ess[d]), float(correlation.tau[d]), bool(correlation.window_found[d]))
        for d in range(ess.size)
        if ess[d] < target or not correlation.window_found[d]
    )


# The sampler.


@dataclass(frozen=True)
class SamplerSettings:
    """The sampler's declared settings.

    Attributes:
        walkers: The walkers (None: :data:`WALKERS_PER_DIMENSION` times the dimension).
        ess: The ESS target per parameter.
        min_draws: The minimum of retained draws.
        max_steps: The step limit.
        burn_fraction: The fraction of steps discarded as burn-in, in [0, 1).
        seed: The sampler's seed (also the starts' choice), 0 to 2**32 - 1.
        chunk: The steps between convergence checks.
    """

    walkers: int | None = None
    ess: int = DEFAULT_ESS
    min_draws: int = DEFAULT_MIN_DRAWS
    max_steps: int = DEFAULT_MAX_STEPS
    burn_fraction: float = DEFAULT_BURN
    seed: int = 0
    chunk: int = CHUNK_STEPS

    def walkers_for(self, dimension: int) -> int:
        """The walkers for ``dimension`` searched parameters."""
        return WALKERS_PER_DIMENSION * dimension if self.walkers is None else self.walkers

    def check(self, dimension: int) -> None:
        """Refuse settings out of range.

        Raises:
            PosteriorError: For a walker count below twice the dimension, a target, minimum, step
                limit or chunk below 1, a burn-in fraction outside [0, 1) or a seed outside [0,
                2**32 - 1].
        """
        walkers = self.walkers_for(dimension)
        if _not_int(walkers) or walkers < 2 * dimension:
            raise PosteriorError(
                f"--walkers must be an integer of at least twice the {dimension} searched "
                f"parameter(s) ({2 * dimension}), found {walkers!r}"
            )
        for label, value in (
            ("--ess", self.ess),
            ("--min-draws", self.min_draws),
            ("--max-steps", self.max_steps),
            ("chunk", self.chunk),
        ):
            if _not_int(value) or value < 1:
                raise PosteriorError(f"{label} must be a positive integer, found {value!r}")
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
            "walkers_default": f"{WALKERS_PER_DIMENSION} x the searched parameters",
            "ess_target": self.ess,
            "min_draws": self.min_draws,
            "max_steps": self.max_steps,
            "burn_fraction": self.burn_fraction,
            "posterior_seed": self.seed,
            "chunk_steps": self.chunk,
            "stretch_scale": STRETCH_SCALE,
            "window_c": WINDOW_C,
        }


def _not_int(value: Any) -> bool:
    return isinstance(value, bool) or not isinstance(value, int)


@dataclass(frozen=True)
class Chain:
    """What :func:`stretch_sampler` returns.

    Attributes:
        chain: The retained steps, shape (steps, walkers, parameters), unit coordinates.
        log_prob: Their log posterior, shape (steps, walkers).
        steps: The steps taken in all.
        burn: The steps discarded as burn-in.
        accepted: The fraction of proposals accepted, over every step.
        autocorrelation: The retained chain's autocorrelation (:func:`autocorrelation`).
        shortfalls: The parameters short of the ESS target (:func:`shortfalls`).
        settings: The settings it ran with.
        stopped: Why it stopped: ``converged`` or ``max_steps``.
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
        """Every parameter's ESS reached the target and the retained draws the minimum."""
        return not self.shortfalls and not self.draws_short


def stretch_sampler(
    log_prob: Callable[[np.ndarray], np.ndarray],
    start: Any,
    n_walkers: int | None = None,
    seed: int = 0,
    settings: SamplerSettings | None = None,
) -> Chain:
    """Sample ``log_prob`` (vectorised: points, shape (n, D), to values, shape (n,)) with the
    affine-invariant stretch move, from ``start`` (one distinct point per walker), until every
    parameter's ESS reaches ``settings.ess`` and the retained draws ``settings.min_draws``, or
    ``settings.max_steps`` steps (see the module docstring).

    Each step moves the first half of the walkers, each against a walker of the second half drawn
    uniformly, by ``Y = X_j + z (X_k - X_j)`` with ``z`` drawn from ``g(z) ~ 1 / sqrt(z)`` on [1/a,
    a], accepted with probability ``min(1, z^(D-1) p(Y) / p(X_k))``; then the second half against
    the first, updated.

    Args:
        log_prob: The log posterior.
        start: The walkers' starts, shape (walkers, D).
        n_walkers: The walkers (``len(start)`` when None; it must equal it).
        seed: The seed (overrides ``settings.seed``).
        settings: The ESS target, minimum draws, step limit, burn-in fraction and chunk.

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
    position = start.copy()
    current = np.asarray(log_prob(position), dtype=np.float64)
    if not np.all(np.isfinite(current)):
        raise PosteriorError(
            f"{int(np.sum(~np.isfinite(current)))} start(s) have no posterior density"
        )
    halves = (np.arange(walkers // 2), np.arange(walkers // 2, walkers))
    a = STRETCH_SCALE
    chunks: list[np.ndarray] = []
    values: list[np.ndarray] = []
    steps = accepted = 0
    while True:
        length = min(settings.chunk, settings.max_steps - steps)
        positions = np.empty((length, walkers, dimension))
        log_values = np.empty((length, walkers))
        for step in range(length):
            for moving, partners in (halves, halves[::-1]):
                z = ((a - 1.0) * rng.random(moving.size) + 1.0) ** 2 / a
                partner = position[partners[rng.integers(partners.size, size=moving.size)]]
                proposal = partner + z[:, None] * (position[moving] - partner)
                new = np.asarray(log_prob(proposal), dtype=np.float64)
                with np.errstate(invalid="ignore"):
                    ratio = (dimension - 1) * np.log(z) + new - current[moving]
                accept = np.log(rng.random(moving.size)) < ratio
                position[moving[accept]] = proposal[accept]
                current[moving[accept]] = new[accept]
                accepted += int(accept.sum())
            positions[step] = position
            log_values[step] = current
        chunks.append(positions)
        values.append(log_values)
        steps += length
        burn = int(math.floor(settings.burn_fraction * steps))
        retained = np.concatenate(chunks)[burn:]
        correlation = autocorrelation(retained)
        short = shortfalls(correlation, settings.ess)
        enough = retained.shape[0] * walkers >= settings.min_draws
        if (not short and enough) or steps >= settings.max_steps:
            stopped = "converged" if not short and enough else "max_steps"
            return Chain(
                chain=retained,
                log_prob=np.concatenate(values)[burn:],
                steps=steps,
                burn=burn,
                accepted=accepted / (steps * walkers),
                autocorrelation=correlation,
                shortfalls=short,
                settings=settings,
                stopped=stopped,
            )


def choose_starts(region: PriorRegion, result: Region, n_walkers: int, seed: int) -> np.ndarray:
    """``n_walkers`` distinct points of the region's sample with a finite posterior density,
    drawn in a random order by ``seed`` (its :class:`numpy.random.SeedSequence`'s first spawned
    stream, so the order is independent of the sampler's ``default_rng(seed)``): from its
    non-implausible points, or from every point when the region is empty.

    Raises:
        PosteriorError: If fewer distinct candidates than walkers are left (naming a larger
            ``--n``), counting a candidate without posterior density as unusable.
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
    stream = np.random.SeedSequence(seed).spawn(1)[0]
    order = np.random.default_rng(stream).permutation(candidates.shape[0])
    probability = LogPosterior(region)
    chosen: list[np.ndarray] = []
    for begin in range(0, order.size, n_walkers):
        batch = candidates[order[begin : begin + n_walkers]]
        chosen.extend(batch[np.isfinite(probability(batch))])
        if len(chosen) >= n_walkers:
            return np.array(chosen[:n_walkers])
    raise PosteriorError(
        f"only {len(chosen)} of the region's {candidates.shape[0]} distinct {kind} points have a "
        f"posterior density, fewer than the {n_walkers} walkers' starts: give a larger --n"
    )


# Summaries.


@dataclass(frozen=True)
class Draws:
    """Retained draws and what :func:`summarise` reads beside them.

    Attributes:
        chain: Shape (steps, walkers, parameters), unit coordinates, in step order.
        parameters: The searched parameters (``name``, ``scale``, ``range``), in column order.
        ranges: The region's non-implausible ranges (None when the region is empty).
    """

    chain: np.ndarray = field(repr=False)
    parameters: tuple[Any, ...]
    ranges: tuple[ParameterRange, ...] | None = None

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
    """A central interval at one level, in the unit coordinate, the scale coordinate and physical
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
    """A truth's CDF values: ``q`` on the whole chain and each half, each placed below, inside or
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
        levels: The interval levels.
        parameters: Each parameter's summary, in column order.
        correlation: The Pearson ``r`` matrix.
        r_threshold: The ``|r|`` above which a pair is listed.
        strong_pairs: ``(i, j, r)`` for every pair ``i < j`` with ``|r| > r_threshold``.
        pairs: The parameter pairs ``(i, j)``, ``i < j``, of the histograms.
        histograms: The draws per cell of each pair's ``GRID`` x ``GRID`` grid of the unit square,
            shape (pairs, GRID, GRID), the first index the pair's first parameter.
        draws: The draws summarised.
        split_bounds: The bounds the truth's ``q`` is placed against, or None without a truth.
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
    """The levels, each in (0, 1), distinct, in increasing order.

    Raises:
        PosteriorError: Otherwise.
    """
    values = tuple(float(level) for level in levels)
    if not values or any(not (math.isfinite(v) and 0.0 < v < 1.0) for v in values):
        raise PosteriorError(f"interval levels must lie in (0, 1), found {list(levels)}")
    if len(set(values)) != len(values):
        raise PosteriorError(f"interval levels must be distinct, found {list(levels)}")
    return tuple(sorted(values))


def default_split_bounds(levels: Sequence[float]) -> tuple[float, float]:
    """The central bounds of the largest level: ``((1 - L) / 2, 1 - (1 - L) / 2)``, so a truth's
    ``q`` is inside exactly when the truth lies in the containment interval."""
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
        draws: The retained draws.
        levels: The central-interval levels.
        truth: Each parameter's planted value in physical units, or None.
        r_threshold: The ``|r|`` above which a pair is listed.
        split_bounds: The bounds a truth's ``q`` is placed against (the largest level's central
            bounds when None, :func:`default_split_bounds`).

    Raises:
        PosteriorError: If a level is out of range, there are fewer than 2 retained steps, or the
            truth does not give every parameter (and only those) a value in its range.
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
    units = None if truth is None else check_truth(truth, draws.parameters)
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
        if units is not None:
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
    cells = np.minimum((samples * GRID).astype(np.int64), GRID - 1)
    histograms = np.zeros((len(pairs), GRID, GRID), dtype=np.int64)
    for p, (i, j) in enumerate(pairs):
        flat = cells[:, i] * GRID + cells[:, j]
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
    """One parameter's classification (:func:`classify`), the values beside each flag.

    Attributes:
        name: The parameter.
        constrained: Its 90% width is at most ``width_threshold`` of its searched range.
        width: That width, as a fraction of the searched range in the scale coordinate.
        width_threshold: The threshold.
        degenerate: ``|r|`` with another parameter is above ``r_threshold``.
        max_abs_r: Its largest ``|r|`` with another parameter (NaN with one parameter).
        partners: The parameters with which ``|r|`` is above the threshold.
        r_threshold: The threshold.
    """

    name: str
    constrained: bool
    width: float
    width_threshold: float
    degenerate: bool
    max_abs_r: float
    partners: tuple[str, ...]
    r_threshold: float

    def as_json(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "constrained": self.constrained,
            "width_90_fraction": self.width,
            "width_threshold": self.width_threshold,
            "degenerate": self.degenerate,
            "max_abs_r": None if math.isnan(self.max_abs_r) else self.max_abs_r,
            "partners": list(self.partners),
            "r_threshold": self.r_threshold,
        }


def classify(
    summary: Summary, width_threshold: float, r_threshold: float
) -> tuple[ParameterClass, ...]:
    """Per parameter, two separate flags: ``constrained`` (its 90% interval's width at most
    ``width_threshold`` of its searched range in its scale coordinate; D4 item 6(a) uses 0.70)
    and ``degenerate`` (``|r| > r_threshold`` with another parameter), the values beside each.

    Raises:
        PosteriorError: If the summary has no 90% interval.
    """
    names = summary.names
    result = []
    for d, entry in enumerate(summary.parameters):
        width = entry.interval(CONSTRAINED_LEVEL).width
        others = [k for k in range(len(names)) if k != d]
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
            )
        )
    return tuple(result)


# The truth file.


def check_truth(truth: Mapping[str, Any], parameters: Sequence[Any]) -> list[float]:
    """Each parameter's planted value's unit coordinate.

    Raises:
        PosteriorError: If a searched parameter has no value, a name is not a searched parameter,
            or a value is not a finite number inside its searched range.
    """
    if not isinstance(truth, Mapping):
        raise PosteriorError(f"a truth is a mapping of parameter to value, found {truth!r}")
    names = [parameter.name for parameter in parameters]
    missing = [name for name in names if name not in truth]
    unknown = sorted(str(name) for name in truth if name not in names)
    if missing or unknown:
        raise PosteriorError(
            f"a truth gives every searched parameter {names} a value and nothing else (missing "
            f"{missing}, unknown {unknown})"
        )
    units = []
    for parameter in parameters:
        value = truth[parameter.name]
        low, high = (float(b) for b in parameter.range)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise PosteriorError(f"truth {parameter.name}: not a number ({value!r})")
        if not (math.isfinite(value) and low <= value <= high):
            raise PosteriorError(
                f"truth {parameter.name}: {value!r} is not a finite value in its searched range "
                f"[{low:g}, {high:g}]"
            )
        units.append(float(_unit_of(float(value), (low, high), parameter.scale)))
    return units


def read_truth(path: Path, parameters: Sequence[Any]) -> tuple[dict[str, float], str]:
    """A truth file (YAML or JSON: a mapping of each searched parameter to its planted value in
    physical units) and its SHA-256.

    Raises:
        PosteriorError: If the file is unreadable or its truth is refused (:func:`check_truth`).
    """
    path = Path(path)
    try:
        data = path.read_bytes()
        document = yaml.safe_load(data.decode("utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        raise PosteriorError(f"{path}: not a readable truth file ({exc})") from exc
    try:
        check_truth(document, parameters)
    except PosteriorError as exc:
        raise PosteriorError(f"{path}: {exc}") from exc
    values = {parameter.name: float(document[parameter.name]) for parameter in parameters}
    return values, sha256_bytes(data)


# The files.


def refuse_written(directory: Path) -> None:
    """Refuse a directory whose ``posterior.json`` is already written (never replaced).

    Raises:
        PosteriorError: Naming the file.
    """
    path = Path(directory) / POSTERIOR_JSON
    if path.exists():
        raise PosteriorError(
            f"{path}: a posterior with these settings is already written and is never replaced; "
            "choose another --seed"
        )


def posterior_npz_bytes(chain: Chain, summary: Summary) -> bytes:
    """``posterior-draws.npz``: the retained chain (unit coordinates), its log posterior, the
    pairs and their histograms."""
    buffer = io.BytesIO()
    np.savez(
        buffer,
        chain=chain.chain,
        log_prob=chain.log_prob,
        pairs=np.array(summary.pairs, dtype=np.int64).reshape(-1, 2),
        histograms=summary.histograms,
    )
    return buffer.getvalue()


def _finite_or_none(value: float) -> float | None:
    return float(value) if math.isfinite(value) else None


def convergence_json(chain: Chain, names: Sequence[str]) -> dict[str, Any]:
    """The sampler's run and convergence, per parameter, with any shortfall."""
    correlation = chain.autocorrelation
    ess = correlation.ess
    target = chain.settings.ess
    return {
        "steps": chain.steps,
        "burn_in_steps": chain.burn,
        "retained_steps": int(chain.chain.shape[0]),
        "retained_draws": chain.draws,
        "acceptance_fraction": chain.accepted,
        "stopped": chain.stopped,
        "converged": chain.converged,
        "draws_short": chain.draws_short,
        "parameters": [
            {
                "name": name,
                "tau": _finite_or_none(correlation.tau[d]),
                "window": int(correlation.window[d]),
                "window_found": bool(correlation.window_found[d]),
                "ess": float(ess[d]),
            }
            for d, name in enumerate(names)
        ],
        "shortfall": [
            {"name": names[entry.index], "reason": entry.reason(target)}
            for entry in chain.shortfalls
        ],
    }


def posterior_document(
    region_document: Mapping[str, Any],
    region_path: Path,
    region_sha256: str,
    prior: PriorRegion,
    chain: Chain,
    summary: Summary,
    starts: np.ndarray,
    truth: Mapping[str, Any] | None,
    npz_sha256: str,
    wall_seconds: float,
) -> dict[str, Any]:
    """``posterior.json``'s content: the identities the region rests on (copied from its
    document, beside its file's SHA-256), the settings and seeds, the statements, the convergence
    and the summary."""
    names = summary.names
    return {
        "format_version": FORMAT_VERSION,
        "region": {"file": str(region_path), "sha256": region_sha256},
        "spec": region_document["spec"],
        "reducer_set_identity": region_document["reducer_set_identity"],
        "fit_definition": region_document["fit_definition"],
        "emulator": region_document["emulator"],
        "training": region_document["training"],
        "region_settings": region_document["settings"],
        "conditioned": region_document["conditioned"],
        "searched": list(names),
        "settings": chain.settings.as_json(len(names)),
        "levels": list(summary.levels),
        "libraries": {"numpy": np.__version__, "scipy": scipy.__version__},
        "likelihood": LIKELIHOOD_NOTE,
        "likelihood_noise": PIECEWISE_NOTE,
        "noise_approximation": NEAREST_RUN_NOTE,
        "weights": [
            {"statistic": c.column.statistic, "label": c.column.label, "weight": float(w)}
            for c, w in zip(prior.columns.columns, prior.weights, strict=True)
        ],
        "prior": PRIOR_NOTE,
        "region_empty": prior.empty,
        "prior_support": EMPTY_PRIOR if prior.empty else "the non-implausible region",
        "starts": {
            "rule": (
                "distinct sample points of the whole box (the region is empty)"
                if prior.empty
                else "distinct non-implausible sample points"
            ),
            "unit": starts.tolist(),
        },
        "convergence": convergence_json(chain, names),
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
    """Write ``posterior-draws.npz`` then ``posterior.json`` atomically (the caller holds the store
    lock); return ``posterior.json``'s path.

    Raises:
        PosteriorError: If ``posterior.json`` is already written.
    """
    refuse_written(directory)
    _write_atomic(Path(directory) / POSTERIOR_NPZ, npz)
    path = Path(directory) / POSTERIOR_JSON
    data = (json.dumps(document, indent=2, allow_nan=False) + "\n").encode("utf-8")
    _write_atomic(path, data)
    return path


def report_posterior(chain: Chain, summary: Summary, prior: PriorRegion, report: Callable) -> None:
    """Print the posterior: the sampler's run, each parameter's ESS and intervals, any shortfall,
    the strong pairs and, with a truth, its ``q`` on the whole chain and both halves."""
    settings = chain.settings
    names = summary.names
    report(
        f"posterior: {settings.walkers} walkers, {chain.steps} steps ({chain.burn} burn-in), "
        f"{chain.draws} retained draws, acceptance {chain.accepted:.3f}; ESS target "
        f"{settings.ess}, minimum draws {settings.min_draws}, step limit {settings.max_steps}, "
        f"seed {settings.seed}"
    )
    report(f"prior: {EMPTY_PRIOR if prior.empty else 'flat on the non-implausible region'}")
    report(f"levels: {', '.join(f'{level:g}' for level in summary.levels)}")
    ess = chain.autocorrelation.ess
    for d, entry in enumerate(summary.parameters):
        intervals = "; ".join(
            f"{i.level:g} [{i.physical[0]:.6g}, {i.physical[1]:.6g}] (width {i.width:.3f})"
            for i in entry.intervals
        )
        report(
            f"  {entry.name}: ESS {ess[d]:.0f} (tau {chain.autocorrelation.tau[d]:.4g}); mean "
            f"{entry.mean[2]:.6g}, mode {entry.mode[2]:.6g}; {intervals}"
        )
    if chain.converged:
        report("ESS target and minimum draws reached for every parameter")
    else:
        if chain.draws_short:
            report(
                f"shortfall: {chain.draws} retained draws, below the minimum {settings.min_draws}"
            )
        for entry in chain.shortfalls:
            report(f"shortfall: {names[entry.index]}: {entry.reason(settings.ess)}")
    pairs = ", ".join(f"{names[i]}-{names[j]} r = {r:+.3f}" for i, j, r in summary.strong_pairs)
    report(f"pairs with |r| > {summary.r_threshold:g}: {pairs or 'none'}")
    for entry in summary.parameters:
        truth = entry.truth
        if truth is not None:
            report(
                f"truth {entry.name} {truth.physical:.6g}: q {truth.q:.4f} ({truth.place(truth.q)}"
                f"), first half {truth.q_first:.4f}, second half {truth.q_second:.4f}: "
                f"{truth.verdict} (bounds [{truth.bounds[0]:.4g}, {truth.bounds[1]:.4g}])"
            )
