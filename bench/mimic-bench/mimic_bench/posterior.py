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

The sampled coordinates. The chain samples the searched parameters' unit coordinates and, last,
the inert coordinate's (the emulator's last input, a design coordinate no run file carries;
:func:`mimic_bench.training.input_names`), so the posterior reports how much the emulator
constrains an input that changes nothing in the model. SubSteps is conditioned at the region's
value.

Prior (:func:`log_prior`). Flat in the sampled unit coordinates: in each searched parameter's,
which are linear in its scale coordinate, so flat in log10 of the value for a ``log`` parameter and
in the value for a ``linear`` one, and in the inert coordinate's on its unit range [0, 1]
(:data:`PRIOR_NOTE`): ``0`` inside the sampled unit box where the point is non-implausible (its
second-largest ``I`` below the fit definition's cut, evaluated directly at the point with its
sampled inert value), ``-inf`` elsewhere. When the region is empty the prior is the whole box, and
every output flags it. The region itself (:class:`mimic_bench.region.Region`: its sample, ranges
and bounding box) is judged with the inert coordinate at the region's value, so the posterior's
draws can reach searched coordinates outside the region's ranges and bounding box
(:data:`REACH_NOTE`). The likelihood and the prior share one emulator prediction per point
(:class:`LogPosterior`).

Sampler (:func:`stretch_sampler`). The affine-invariant ensemble sampler with the stretch move
(Goodman and Weare 2010, scale ``a`` = :data:`STRETCH_SCALE`), the walkers updated in two halves,
each half moved against the other, in the unit cube of the sampled coordinates. The number of
walkers defaults to :data:`WALKERS_PER_DIMENSION` times the sampled coordinates. The starts
(:func:`choose_starts`) take their searched coordinates from distinct points of the region's sample
(non-implausible ones, or any when the region is empty) and their inert coordinate from a uniform
draw, redrawn up to :data:`INERT_START_TRIES` times while the start has no posterior density, then
the region's value; a posterior where fewer than half the starts keep a drawn inert value is
refused, since the stretch move moves walkers only along lines between walkers and starts that
share one inert value would never leave it. It runs in chunks of :data:`CHUNK_STEPS` steps,
checking for convergence at the end of a chunk, at geometrically spaced steps
(:data:`CHECK_FACTOR`), until every sampled coordinate converges and the retained draws reach a
minimum, or a step limit (:data:`DEFAULT_MAX_STEPS`) is reached; the first ``burn_fraction`` of
the steps (default half) is discarded as burn-in, and a shortfall is reported per coordinate,
naming each condition it misses, never raised. A coordinate converges when its window is found,
its effective sample size reaches a target, the retained chain is at least
:data:`MIN_CHAIN_TAUS` (50) times its ``tau``, and its split R-hat is at most :data:`RHAT_MAX`
(1.1; an unavailable one is a shortfall): the ESS target alone is met at about 18 ``tau`` with 56
walkers. The split R-hat is a second guard, independent of ``tau``: it compares the walkers and
the halves of each walker, so it also catches walkers that keep to separate modes and a mean
drifting within every walker, which a ``tau`` estimate can miss.

Cost. A chain stops at the first check after about ``100 x tau_max`` steps (50 ``tau_max``
retained), where ``tau_max`` is the largest ``tau`` (the ESS target binds first only below 20
walkers at the default target of 1,000), up to about a quarter more from the checks' spacing, and
never before the retained draws reach the minimum: at 56 walkers the default 200,000 retained
draws need at least about 7,143 steps, whatever ``tau``. One that runs to the default limit of
300,000 steps holds them all in memory (at 4 x 14 = 56 walkers, 300,000 x 56 x 14 x 8 bytes,
about 1.9 GB) and retains 150,000; ``posterior-draws.npz`` stores the retained chain thinned to
at most :data:`MAX_STORED_STEPS` steps (30,000 x 56 x 14 x 8 bytes, about 190 MB).

Effective sample size (:func:`autocorrelation`). Per coordinate, the autocorrelation function of
each moving walker's retained chain with one mean subtracted from every walker, the ensemble mean
(over the moving walkers and retained steps), each walker's autocorrelation normalised by the
pooled variance (the lag-0 term averaged over the moving walkers), then averaged over all the
walkers, a walker that never moves counting as fully correlated (``rho(t) = 1`` at every lag), so
``rho(0) = 1``. ``tau(M) = 1 + 2 sum_{t=1}^{M} rho(t)``, with Sokal's automatic window: the
smallest ``M >= c tau(M)``, ``c`` = :data:`WINDOW_C`. When no lag satisfies it the window is the
chain's last lag and ``tau`` is a lower bound, reported as a shortfall. A coordinate in which any
walker never moves is always a shortfall: its window is treated as not found, whatever lag
satisfies the rule (a moving walker's pooled term can exceed 1 in size, so a still walker's floor
of ``1 / walkers`` can neither be relied on to keep the window out of reach nor to keep ``tau``
from falling). ESS = retained draws (steps times walkers) / ``tau``.
Centring each walker on its own mean instead removes the part of the walker's slow excursion that
its own mean absorbs, which biases ``tau`` low unless the chain is many ``tau`` long: on
stationary AR(1) walkers (56, ``tau`` 39) it gives about 0.64 of the true ``tau`` at a retained
chain of 18 ``tau``, where this estimator gives about 0.97 (and 1.00 at 100 ``tau``). Beside
``tau``, two conditions of convergence: each coordinate's split R-hat (:func:`split_rhat`) over
the two halves of every walker's retained chain, and the retained steps as a multiple of ``tau``.

Summaries (:func:`summarise`, :func:`classify`). Per sampled coordinate (the inert one under the
spec's ``inert_control`` name, on its declared scale and range, and marked as the inert
coordinate), in its unit coordinate, its scale coordinate and physical units: central intervals at
the declared levels, the posterior mean and the mode of a 1-D kernel density (both computed in the
scale coordinate and mapped to physical units: for a ``log`` parameter the physical "mean" is 10 to
the mean of log10, the geometric mean), the region's non-implausible min-max (none for the inert
coordinate, which the region conditions), and each interval's width as a fraction of the range in
the scale coordinate (the width in the unit coordinate); the pairwise Pearson ``r`` with the pairs
above a threshold; the draws' 2-D histograms on the region's :data:`mimic_bench.region.GRID` grid;
with a truth, each coordinate's CDF value ``q`` (the fraction of draws below it) on the whole chain
and on each half of the retained steps, each placed below, inside or above bounds passed in, and a
split-half verdict: ``agree`` when the halves are placed alike, ``split`` otherwise (a truth need
not give the inert coordinate, whose row then has none). :func:`classify` flags each coordinate
``constrained`` (its 90% width at most a threshold of its range) and ``degenerate`` (``|r|`` above
a threshold with another), the values beside each; a searched parameter is judged against the
other searched parameters only, so the inert coordinate never makes one degenerate, and the inert
coordinate against the searched parameters.

Files. ``region --posterior`` (:func:`mimic_bench.region.region_command`) computes the posterior in
the call that writes the region and writes ``posterior.json`` and ``posterior-draws.npz`` beside
``region.json`` (:func:`write_posterior`); like a region, a written posterior is never replaced.
``posterior.json`` (format :data:`FORMAT_VERSION`) records the region file's SHA-256, the
identities the region rests on, the settings and seeds, the likelihood's and prior's statements,
the sampler's convergence and every summary; ``searched`` lists the searched parameters, ``inert``
the inert coordinate's name and its column in the chain, and ``sampled`` both, in the chain's
order. ``posterior-draws.npz`` holds the retained chain (unit coordinates: the searched parameters
in their order, then the inert coordinate) and its log posterior, thinned to every k-th retained
step when the retained chain is longer than :data:`MAX_STORED_STEPS` (``k`` recorded as
``convergence.stored_thinning``), and the pair histograms, and its SHA-256 is in
``posterior.json``. Every reader refuses another format version
(:func:`refuse_format`). :func:`read_posterior` is the one reader of a written posterior: it checks
it against its region, the spec and the fit definition and rebuilds the summary it records
(:func:`summary_of`), which the benchmark and the report classify; the stored draws, which may be
thinned, give the benchmark's starts and the report's CDF at the shipped value.

Usage:
    prior = prior_region(emulator, training, fit, result)
    starts = choose_starts(prior, result, n_walkers, seed)
    chain = stretch_sampler(LogPosterior(prior), starts.unit, n_walkers, seed)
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
from mimic_bench.fit_definition import ONE_SIDED_NOTE, TWO_SIDED, FitDefinition, sided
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
    _field_at,
    _ranked,
    _unit_of,
    refuse_check_definition,
    searched_inputs,
    usable_columns,
)
from mimic_bench.store_files import _write_atomic
from mimic_bench.training import TrainingData
from scipy.signal import fftconvolve

FORMAT_VERSION = 2
"""The version of ``posterior.json``'s layout. Format 2 samples the inert coordinate as the chain's
last column; format 1 conditioned it at the region's value. A reader refuses any other version
(:func:`refuse_format`)."""

FORMAT_REMEDY = (
    "refit the emulator and compute a new region with --posterior (a written region is never "
    "replaced, and the old posterior's emulator is refused at load)"
)
"""What a reader of a posterior of another format version is told to do."""

POSTERIOR_JSON = "posterior.json"
POSTERIOR_NPZ = "posterior-draws.npz"

STRETCH_SCALE = 2.0
"""The stretch move's scale ``a`` (Goodman and Weare 2010)."""

WALKERS_PER_DIMENSION = 4
"""The default walkers per sampled coordinate (the searched parameters and the inert one)."""

DEFAULT_ESS = 1000
"""The default effective-sample-size target per sampled coordinate."""

DEFAULT_MIN_DRAWS = 200_000
"""The default minimum of retained draws (steps after burn-in times walkers)."""

DEFAULT_MAX_STEPS = 300_000
"""The default step limit (each step moves every walker once). Every step counts and the first
half is burned (:data:`DEFAULT_BURN`), so a retained chain of :data:`MIN_CHAIN_TAUS` (50) ``tau``
needs ``2 x 50 tau = 100 tau`` steps: 300,000 steps cover a largest ``tau`` up to 3,000 (a
largest ``tau`` of 1,722 needs about 172,000 steps, one of 2,657 about 266,000). At 56 walkers
the ESS target of 1,000 needs only about ``2 x 1,000 tau / 56``, 36 ``tau`` of steps, so the
chain length binds first; the chain also stops no earlier than the minimum of retained draws
allows (at 56 walkers, 200,000 retained draws need at least about 7,143 steps, whatever
``tau``). A chain that runs to the limit holds 300,000 steps x 56 walkers x 14 coordinates x 8
bytes, about 1.9 GB, in memory, and stores its 150,000 retained steps thinned to at most
:data:`MAX_STORED_STEPS` (every 5th; about 190 MB of draws at 56 walkers and 14
coordinates)."""

DEFAULT_BURN = 0.5
"""The default burn-in: the first half of the steps."""

CHUNK_STEPS = 500
"""The steps run at a time; a convergence check falls only at the end of a chunk."""

CHECK_FACTOR = 1.25
"""The spacing of the convergence checks: the first after the first chunk, each later one at the
end of the first chunk at least ``CHECK_FACTOR`` times the steps of the last check and at least
one chunk after it, and one at the step limit (a scheduled check within one chunk of the limit is
skipped, so no two checks are closer than a chunk). Each check re-analyses the whole retained chain,
so geometric spacing keeps their total work a small multiple of the last one's."""

MIN_CHAIN_TAUS = 50
"""The shortest retained chain, in units of the largest ``tau``, that can be declared converged:
an ESS target alone is met at about 18 ``tau`` with 56 walkers, too short a chain to trust its own
``tau``."""

RHAT_MAX = 1.1
"""The largest split R-hat (:func:`split_rhat`) a converged chain may have: a guard against
walkers that never mix (each keeping to its own mode, or a mean still drifting), not a statement
of precision. An unavailable R-hat (a half-sequence that never moves) is a shortfall too."""

MAX_STORED_STEPS = 30_000
"""The most retained steps ``posterior-draws.npz`` stores: a longer retained chain is stored
thinned to every k-th step, ``k = ceil(retained steps / MAX_STORED_STEPS)``, its log posterior
taking the same steps (:attr:`Chain.stored_thinning`). The summaries, intervals and diagnostics
are computed on the whole retained chain."""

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
placeholder; a caller passes its own, for example ``1 - 0.10 / 39``)."""

CONSTRAINED_LEVEL = 0.90
"""The level whose width :func:`classify` compares with its threshold."""

DEFAULT_R_THRESHOLD = 0.5
"""The default ``|r|`` above which :func:`summarise` lists a pair."""

KDE_BINS = 1024
"""The bins of the binned kernel density whose maximum is the mode."""

INERT_START_TRIES = 20
"""How many times a start's inert coordinate is redrawn while the start has no posterior density,
before it takes the region's value. A draw that lands in the prior's support with probability
``p`` fails all ``1 + 20`` draws with probability ``(1 - p)^21``, below 1% for ``p >= 0.2``: a
start falls back only where less than about a fifth of the inert range is admissible at its
searched coordinates. Each redraw predicts only the starts still without density, a cost
negligible beside the sampler's."""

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
    """A posterior that cannot be made as asked: settings out of range, too few distinct starts,
    a start with no posterior density, fewer than half the starts keeping a drawn inert
    coordinate, or a truth file that is unreadable or does not give every searched parameter a
    value in its range. A refused input (exit 1)."""


def sampled_dimension(spec: Any) -> int:
    """The sampled coordinates of a spec's posterior: its searched parameters and the inert one."""
    return len(spec.parameters.searched) + 1


def sampled_parameters(spec: Any) -> tuple[Any, ...]:
    """The sampled coordinates' declarations (``name``, ``scale``, ``range``), in the chain's
    order: the searched parameters, then the spec's inert control."""
    return (*spec.parameters.searched, spec.inert_control)


def refuse_format(document: Any, path: Any, error: type[ValueError]) -> None:
    """Refuse a ``posterior.json`` of another layout than :data:`FORMAT_VERSION`, checked before
    any other field is read.

    Raises:
        error: Naming the file, the version found and the remedy (:data:`FORMAT_REMEDY`).
    """
    found = document.get("format_version") if isinstance(document, Mapping) else None
    if type(found) is not int or found != FORMAT_VERSION:
        raise error(
            f"{path}: a posterior of format version {found!r}, not {FORMAT_VERSION} (format "
            f"{FORMAT_VERSION} samples the inert coordinate); {FORMAT_REMEDY}"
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
    one prediction (``I`` exactly as :func:`mimic_bench.region.implausibility` computes it). The
    residual is :func:`mimic_bench.fit_definition.sided`'s, so a limit's chi^2 term is 0 on its
    satisfied side while its ``ln S_k`` term is kept."""
    X = np.asarray(X, dtype=np.float64)
    names = [column.name for column in columns.columns]
    prediction = emulator.predict(X, None, names)
    _, V = lookup.nearest(X)
    target = np.array([column.target for column in columns.columns])
    sigma = np.array([c.sigma_obs**2 + c.sigma_disc**2 for c in columns.columns])
    total = prediction.var_emu + prediction.nugget[None, :] + V + sigma[None, :]
    senses = [column.sense for column in columns.columns]
    residual = sided(prediction.mean - target[None, :], senses)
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
    """The prior's support and what evaluates it: the sampled unit box (the searched parameters
    and the inert coordinate) restricted to the non-implausible points of ``fit`` on ``emulator``,
    each judged at its own inert value, at the region's SubSteps (:func:`prior_region`).

    Attributes:
        emulator, training, fit: What the region was computed from.
        columns: The usable columns.
        lookup: Their nearest-run noise lookup.
        weights: Each usable column's statistic weight.
        cut: The fit definition's implausibility cut.
        empty: Whether the region is empty (the prior is then the whole box).
        conditioned: The conditioned inputs with their unit values (``u_SubSteps`` when it is an
            input; never the inert coordinate, which is sampled).
        searched: The searched parameters' indices among the emulator's inputs.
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
        """The number of sampled coordinates (the searched parameters and the inert one)."""
        return len(self.sampled)

    @property
    def inert_input(self) -> str:
        """The inert coordinate's input name (``u_<inert control>``)."""
        return self.emulator.inputs[self.sampled[-1]]


def prior_region(
    emulator: Any, training: TrainingData, fit: FitDefinition, result: Region
) -> PriorRegion:
    """The prior of ``result``, a region of ``fit`` on ``emulator`` (its cut, its conditioned
    SubSteps, and whether it is empty); the inert coordinate the region conditions is sampled.

    Raises:
        PosteriorError: If ``fit`` is a check definition.
        RegionError: If no masked column is usable.
        RuntimeError: If the emulator's last input is not the spec's inert control, or its free
            inputs are not the searched parameters and the inert coordinate (the region refuses
            such an emulator first).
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
    """The log prior at points ``X`` of the emulator's input space: 0 inside the sampled unit box
    (the searched parameters and the inert coordinate) where the second-largest ``I`` is below the
    cut (evaluated directly at each point, its inert value included; the whole box when the region
    is empty, :attr:`PriorRegion.empty`), ``-inf`` elsewhere. Flat in the unit coordinates, which
    are linear in each parameter's scale coordinate: flat in log10 of the value for a ``log``
    parameter, and in the inert coordinate on [0, 1] (:data:`PRIOR_NOTE`)."""
    X = np.atleast_2d(np.asarray(X, dtype=np.float64))
    values = np.full(X.shape[0], -np.inf)
    inside = _in_box(X[:, list(region.sampled)])
    if np.any(inside):
        terms = _terms(region.emulator, region.lookup, region.columns, region.weights, X[inside])
        values[inside] = _prior_values(region, terms.second)
    return values


class LogPosterior:
    """``log L + log prior`` at points of the sampled unit cube (one column per
    :attr:`PriorRegion.sampled` coordinate: the searched parameters, then the inert coordinate;
    SubSteps conditioned as the region was), from one emulator prediction per point inside the
    box; a point outside it is ``-inf`` without a prediction. Counts the points it predicts
    (:attr:`evaluations`).

    Attributes:
        region: The prior.
        sampled: The sampled coordinates' indices among the emulator's inputs (the region's).
        evaluations: The points predicted so far.
    """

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
        window: Sokal's window ``M``.
        window_found: Whether some lag satisfied ``M >= c tau(M)`` (else ``tau`` is a lower
            bound); also False where a walker never moves.
        draws: The draws (steps times walkers).
        c: The window constant.
    """

    tau: np.ndarray
    window: np.ndarray
    window_found: np.ndarray
    draws: int
    c: float

    @property
    def _usable(self) -> np.ndarray:
        """Where ``tau`` is finite and positive (an anti-correlated chain can estimate zero or
        less, which is no autocorrelation time to divide by)."""
        return np.isfinite(self.tau) & (self.tau > 0)

    @property
    def ess(self) -> np.ndarray:
        """Draws / ``tau`` per parameter (0 where ``tau`` is not finite and positive)."""
        return np.where(self._usable, self.draws / np.where(self._usable, self.tau, 1.0), 0.0)

    def chain_taus(self, steps: int) -> np.ndarray:
        """``steps`` / ``tau`` per parameter (NaN, not judged, where ``tau`` is not finite and
        positive)."""
        return np.where(self._usable, steps / np.where(self._usable, self.tau, 1.0), np.nan)


def _walker_acf(x: np.ndarray) -> np.ndarray:
    """The walker-averaged autocorrelation function of ``x`` (steps, walkers): every moving walker
    centred on the ensemble mean (over the moving walkers and steps) and its autocorrelation
    normalised by the pooled variance (the lag-0 term averaged over the moving walkers), then
    averaged over all the walkers. A walker that never moves counts as fully correlated: its term
    is 1 at every lag (so is every walker's when none moves). The still walkers are kept out of
    the mean and the pooled variance, so the average is 1 at lag 0 and never below the moving
    walkers' own average at any lag, and does not depend on where a still walker sits; the
    coordinate is still a shortfall (:func:`autocorrelation`)."""
    steps = x.shape[0]
    moving = ~np.all(x == x[0], axis=0)
    normalised = np.ones_like(x)
    if moving.any():
        centred = x[:, moving] - x[:, moving].mean()
        size = 1 << (2 * steps - 1).bit_length()
        spectrum = np.fft.rfft(centred, n=size, axis=0)
        acf = np.fft.irfft(spectrum * np.conj(spectrum), n=size, axis=0)[:steps]
        normalised[:, moving] = acf / acf[0].mean()
    return normalised.mean(axis=1)


def autocorrelation(chain: Any, c: float = WINDOW_C) -> Autocorrelation:
    """Each parameter's integrated autocorrelation time from the walker-averaged autocorrelation
    with Sokal's automatic window (see the module docstring), and the draws it rests on. A
    parameter in which any walker never moves has its window reported as not found (so it is a
    shortfall), with ``tau`` at the lag the rule selects.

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
    over the two halves of every walker's chain (the sampler's stop rule gates on it).

    Each walker's ``n = steps // 2`` first and ``n`` last steps are two sequences (the middle step
    of an odd chain in neither), so ``m = 2 x walkers`` sequences of ``n``: with ``W`` the mean of
    the sequences' variances and ``B / n`` the variance of their means, ``R = sqrt(((n - 1) / n W
    + B / n) / W)``. Splitting each walker makes a mean that drifts within every walker raise
    ``R``, as walkers that disagree do. A sequence that never moves is judged on the draws as
    given; each sequence's variance is taken on its draws less its own first draw (a shift that
    never turns a move into none, and is exact for draws within a factor of 2 of one another),
    and the sequences' means after the parameter is centred on its overall mean, so a narrow
    parameter far from zero keeps the precision of its spread. One parameter at a time, so no
    whole-chain copy is made.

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
"""The conditions a coordinate's shortfall can name (:attr:`Shortfall.kinds`): ``tau`` not
settled (no Sokal window within the chain, or a walker that never moves), the ESS below its
target, the retained chain shorter than :data:`MIN_CHAIN_TAUS` ``tau``, the split R-hat above
:data:`RHAT_MAX`, and the split R-hat unavailable."""


@dataclass(frozen=True)
class Shortfall:
    """One sampled coordinate's shortfall: every convergence condition it does not meet.

    Attributes:
        index: The coordinate's column in the chain.
        ess: Its ESS.
        tau: Its ``tau``.
        window_found: Whether its window was found (:class:`Autocorrelation`).
        kinds: The conditions unmet, in the order of :data:`WINDOW_SHORT`, :data:`ESS_SHORT`
            (never with the window's: an unsettled ``tau`` gives no ESS to judge),
            :data:`LENGTH_SHORT`, and :data:`RHAT_SHORT` or :data:`RHAT_UNAVAILABLE`.
        chain_taus: The retained steps over ``tau`` (NaN when not judged or ``tau`` is not
            finite and positive).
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
        """Each unmet condition by its own reason, joined by ``; ``."""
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
    """The coordinates that do not meet the convergence conditions, each with every condition it
    misses (:attr:`Shortfall.kinds`): its window not found, or its ESS below ``target``; with
    ``steps`` (the retained steps), a chain shorter than :data:`MIN_CHAIN_TAUS` times its ``tau``;
    with ``rhat`` (each coordinate's split R-hat, :func:`split_rhat`), an R-hat above
    :data:`RHAT_MAX` or unavailable (NaN). The sampler passes both; without them only the
    first two conditions are judged."""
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
        walkers: The walkers (None: :data:`WALKERS_PER_DIMENSION` times the sampled
            coordinates).
        ess: The ESS target per sampled coordinate.
        min_draws: The minimum of retained draws.
        max_steps: The step limit.
        burn_fraction: The fraction of steps discarded as burn-in, in [0, 1).
        seed: The sampler's seed (also the starts' choice), 0 to 2**32 - 1.
        chunk: The steps run at a time; a convergence check falls only at the end of a chunk
            (spaced geometrically, :data:`CHECK_FACTOR`).
    """

    walkers: int | None = None
    ess: int = DEFAULT_ESS
    min_draws: int = DEFAULT_MIN_DRAWS
    max_steps: int = DEFAULT_MAX_STEPS
    burn_fraction: float = DEFAULT_BURN
    seed: int = 0
    chunk: int = CHUNK_STEPS

    def walkers_for(self, dimension: int) -> int:
        """The walkers for ``dimension`` sampled coordinates (:func:`sampled_dimension`)."""
        return WALKERS_PER_DIMENSION * dimension if self.walkers is None else self.walkers

    def check(self, dimension: int) -> None:
        """Refuse settings out of range for ``dimension`` sampled coordinates (the searched
        parameters and the inert one, :func:`sampled_dimension`).

        Raises:
            PosteriorError: For a walker count below twice the sampled coordinates, a target,
                minimum, step limit or chunk below 1, a burn-in fraction outside [0, 1) or a seed
                outside [0, 2**32 - 1].
        """
        walkers = self.walkers_for(dimension)
        if _not_int(walkers) or walkers < 2 * dimension:
            raise PosteriorError(
                f"--walkers must be an integer of at least twice the {dimension} sampled "
                f"coordinate(s) ({2 * dimension}: the searched parameters and the inert "
                f"coordinate), found {walkers!r}"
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
        shortfalls: The coordinates short of a convergence condition (:func:`shortfalls`).
        settings: The settings it ran with.
        stopped: Why it stopped: ``converged`` or ``max_steps``.
        rhat: The retained chain's split R-hat per coordinate (:func:`split_rhat`), as the last
            check computed it (None: computed from ``chain`` when needed).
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
        """No coordinate is short (each one's window found, its ESS at the target, the retained
        chain at least :data:`MIN_CHAIN_TAUS` times its ``tau`` and its split R-hat at most
        :data:`RHAT_MAX`) and the retained draws reach the minimum."""
        return not self.shortfalls and not self.draws_short

    @property
    def stored_thinning(self) -> int:
        """``k``: ``posterior-draws.npz`` stores every k-th retained step, at most
        :data:`MAX_STORED_STEPS` of them (1 for a retained chain no longer)."""
        return max(1, math.ceil(self.chain.shape[0] / MAX_STORED_STEPS))


def stretch_sampler(
    log_prob: Callable[[np.ndarray], np.ndarray],
    start: Any,
    n_walkers: int | None = None,
    seed: int = 0,
    settings: SamplerSettings | None = None,
) -> Chain:
    """Sample ``log_prob`` (vectorised: points, shape (n, D), to values, shape (n,)) with the
    affine-invariant stretch move, from ``start`` (one distinct point per walker), until a check
    finds every coordinate converged (:func:`shortfalls` with the split R-hat and the retained
    steps: its window found, its ESS at ``settings.ess``, the retained chain at least
    :data:`MIN_CHAIN_TAUS` times its ``tau``, its split R-hat at most :data:`RHAT_MAX`) and the
    retained draws at ``settings.min_draws``, or ``settings.max_steps`` steps (see the module
    docstring). The checks are spaced geometrically (:data:`CHECK_FACTOR`), none within one chunk
    of the step limit but the limit's own, and each analyses the retained steps in place, a view
    of the chain, never a copy of it.

    Each step moves the first half of the walkers, each against a walker of the second half drawn
    uniformly, by ``Y = X_j + z (X_k - X_j)`` with ``z`` drawn from ``g(z) ~ 1 / sqrt(z)`` on [1/a,
    a], accepted with probability ``min(1, z^(D-1) p(Y) / p(X_k))``; then the second half against
    the first, updated.

    Args:
        log_prob: The log posterior.
        start: The walkers' starts, shape (walkers, D).
        n_walkers: The walkers (``len(start)`` when None; it must equal it).
        seed: The seed (overrides ``settings.seed``).
        settings: The ESS target, minimum draws, step limit, burn-in fraction and chunk. A check
            passes when every coordinate has its window found, its ESS at the target, the retained
            chain at least :data:`MIN_CHAIN_TAUS` tau and its split R-hat at most :data:`RHAT_MAX`,
            and the retained draws are at the minimum.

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
    # The chain and its log posterior, in buffers allocated for the first check and grown
    # geometrically (to at least twice their size, or the next check's steps, never beyond the
    # step limit) when full: memory follows the steps run, a buffer is copied only when it grows,
    # and a check's retained steps are a view of it.
    next_check = min(settings.chunk, settings.max_steps)
    positions = np.empty((next_check, walkers, dimension))
    log_values = np.empty((next_check, walkers))
    steps = accepted = 0
    while True:
        length = min(settings.chunk, settings.max_steps - steps)
        if steps + length > positions.shape[0]:
            capacity = min(
                settings.max_steps, max(steps + length, 2 * positions.shape[0], next_check)
            )
            positions = _grown(positions, capacity, steps)
            log_values = _grown(log_values, capacity, steps)
        for step in range(steps, steps + length):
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
        steps += length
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
        if (not short and enough) or steps >= settings.max_steps:
            stopped = "converged" if not short and enough else "max_steps"
            return Chain(
                chain=retained,
                log_prob=log_values[burn:steps],
                steps=steps,
                burn=burn,
                accepted=accepted / (steps * walkers),
                autocorrelation=correlation,
                shortfalls=short,
                settings=settings,
                stopped=stopped,
                rhat=rhat,
            )
        # Release the check's view, so a buffer replaced when it next grows is freed at once.
        del retained
        next_check = max(steps + settings.chunk, math.ceil(CHECK_FACTOR * steps))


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
        drawn: Per start, whether its inert coordinate is a uniform draw (False: no draw gave it
            a posterior density, and it took the region's value).
        region_inert: The region's inert value, the fallback.
        empty: Whether the region is empty (the starts are then points of its whole sample).
        tries: The redraws allowed per start (:data:`INERT_START_TRIES`).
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
    """``n_walkers`` starts with a finite posterior density: each start's searched coordinates a
    distinct point of the region's sample (its non-implausible points, or every point when the
    region is empty), drawn in a random order by ``seed`` (its
    :class:`numpy.random.SeedSequence`'s first spawned stream, so the order is independent of the
    sampler's ``default_rng(seed)``), and its inert coordinate drawn uniformly on [0, 1] from the
    second spawned stream, redrawn up to :data:`INERT_START_TRIES` times while the start has no
    posterior density, then the region's value (``result.inert``, where a non-implausible point
    is inside the prior by construction). The draws are reproducible for a given seed.

    The stretch move moves walkers only along lines between walkers, so starts that share one
    inert value would never leave it: fewer than half the starts keeping a drawn value is refused
    rather than sampling a collapsed coordinate.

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
            f"{1 + INERT_START_TRIES} draws each), fewer than half: the stretch move moves "
            "walkers only along lines between walkers, so starts sharing one inert value would "
            "never leave it. The posterior density is finite over little of the inert "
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
        parameters: The sampled coordinates (``name``, ``scale``, ``range``), in column order:
            the searched parameters, then, with ``inert``, the inert control
            (:func:`sampled_parameters`).
        ranges: The region's non-implausible ranges (None when the region is empty).
        inert: Whether the last column is the inert coordinate (its summary row is marked, and a
            truth need not give it).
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

    @property
    def inert_index(self) -> int | None:
        """The inert coordinate's row (the last), or None when the summary has none."""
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
    """One coordinate's classification (:func:`classify`), the values beside each flag.

    Attributes:
        name: The parameter (or the inert coordinate).
        constrained: Its 90% width is at most ``width_threshold`` of its range.
        width: That width, as a fraction of the range in the scale coordinate.
        width_threshold: The threshold.
        degenerate: ``|r|`` with a parameter it is judged against is above ``r_threshold``.
        max_abs_r: Its largest ``|r|`` with those (NaN when there are none).
        partners: Those with which ``|r|`` is above the threshold.
        r_threshold: The threshold.
        inert: Whether it is the inert coordinate (judged against the searched parameters; a
            searched parameter is judged against the other searched parameters only).
        abs_r: ``(name, |r|)`` with each parameter it is judged against, in their order.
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
    ``width_threshold`` of its range in its scale coordinate; the benchmark's and the report's
    default is 0.70) and
    ``degenerate`` (``|r| > r_threshold`` with a parameter it is judged against), the values
    beside each. A searched parameter is judged against the other searched parameters only (the
    searched rows' correlation submatrix), so the inert coordinate never makes one degenerate and
    a summary without it classifies the searched parameters alike; the inert coordinate is judged
    against the searched parameters, and its ``|r|`` with each is in :attr:`ParameterClass.abs_r`.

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
    control's declaration), the inert coordinate's, or None when the truth does not give it (it
    is optional: no run file carries it, so a truth planted in runs has no value for it).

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


def read_truth(
    path: Path, parameters: Sequence[Any], inert: Any | None = None
) -> tuple[dict[str, float], str]:
    """A truth file (YAML or JSON: a mapping of each searched parameter, and optionally the inert
    coordinate ``inert``, to its planted value in physical units) and its SHA-256.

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
        check_truth(document, parameters, inert)
    except PosteriorError as exc:
        raise PosteriorError(f"{path}: {exc}") from exc
    values = {parameter.name: float(document[parameter.name]) for parameter in parameters}
    if inert is not None and inert.name in document:
        values[inert.name] = float(document[inert.name])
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
    """``posterior-draws.npz``: the retained chain (unit coordinates) and its log posterior, both
    thinned to the same every k-th retained step (:attr:`Chain.stored_thinning`, at most
    :data:`MAX_STORED_STEPS` steps), the pairs and their histograms (computed on the whole
    retained chain)."""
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
    """The sampler's run and convergence, per sampled coordinate (``names``, in the chain's
    order; ``inert`` the inert coordinate's column, marked), with any shortfall and the conditions
    it names (``kinds``). ``retained_steps`` and ``retained_draws`` describe the whole retained
    chain, on which every figure is computed; ``stored_thinning`` is the ``k`` of the every k-th
    step ``posterior-draws.npz`` stores."""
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
            "most rhat_max (an unavailable rhat a shortfall)"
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
    """``posterior.json``'s content: the identities the region rests on (copied from its
    document, beside its file's SHA-256), the settings and seeds, the statements, the convergence
    and the summary. ``searched`` lists the searched parameters; ``inert`` names the inert
    coordinate and its column in the chain (the last); ``sampled`` lists both in the chain's
    order; ``conditioned`` holds only what the posterior conditions (SubSteps when it is an
    input). ``settings`` holds ``senses``, the sense of each statistic whose usable columns the
    likelihood used, and ``likelihood`` gains
    :data:`mimic_bench.fit_definition.ONE_SIDED_NOTE`, only when one of those statistics has a
    sense.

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
        "likelihood": f"{LIKELIHOOD_NOTE}. {ONE_SIDED_NOTE}" if senses else LIKELIHOOD_NOTE,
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


# Reading a written posterior.


@dataclass(frozen=True)
class PosteriorRecord:
    """A written posterior (``posterior.json`` and ``posterior-draws.npz``), read and checked by
    :func:`read_posterior`.

    Attributes:
        path, sha256: ``posterior.json`` and its SHA-256.
        document: Its content.
        draws_path, draws_sha256: ``posterior-draws.npz`` and its SHA-256.
        chain: The stored chain's searched columns, shape (steps, walkers, searched parameters),
            unit coordinates: the stored chain without its last column, the inert coordinate,
            which is not a run-file parameter. The stored chain is the retained chain thinned to
            every k-th step when it is longer than :data:`MAX_STORED_STEPS`
            (``convergence.stored_thinning``), so it gives start points, never widths.
        full: The whole stored chain, shape (steps, walkers, sampled coordinates): the searched
            parameters then the inert coordinate, unit coordinates (``chain`` and the inert column).
        levels: Its interval levels.
        summary: The summary the document records, over the whole retained chain
            (:func:`summary_of`): its rows are the searched parameters then the inert coordinate.
        data, draws: The bytes of ``posterior.json`` and ``posterior-draws.npz``, as read and
            checked.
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
    """A JSON number (not a bool) as a float, else a ``TypeError`` (an integer too large for a
    float included)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{value!r} is not a number")
    try:
        return float(value)
    except OverflowError as exc:
        raise TypeError(f"{value!r} is too large for a float") from exc


def _pair(values: Any) -> tuple[float, float]:
    """A JSON list of two numbers as a pair of floats, else a ``TypeError``."""
    if not isinstance(values, list) or len(values) != 2:
        raise TypeError(f"{values!r} is not a pair of numbers")
    return _number(values[0]), _number(values[1])


def _correlation(value: Any) -> float:
    """A recorded Pearson ``r``: null (a non-finite ``r``) as NaN, else a number in [-1, 1], else
    a ``TypeError`` or ``ValueError``."""
    if value is None:
        return math.nan
    r = _number(value)
    if not -1.0 <= r <= 1.0:
        raise ValueError(f"r {value!r} is not in [-1, 1]")
    return r


def summary_of(
    document: Mapping[str, Any], where: Any, error: type[ValueError] = PosteriorError
) -> Summary:
    """The :class:`Summary` a ``posterior.json`` document records, for :func:`classify`: its
    levels, rows (name, scale, searched range, intervals, the inert flag), correlation matrix (a
    null entry, a non-finite ``r``, as NaN), ``r_threshold`` and draws. The points, the region's
    ranges, the truths, the strong pairs and the histograms are not rebuilt.

    Raises:
        error: Naming ``where`` and the field (``summary.parameters[i].intervals[j]``,
            ``summary.correlation.r`` and so on) if a field it reads is missing or not a number, an
            interval's unit pair is not finite, ordered and inside [0, 1] or its scale-coordinate
            pair not finite and ordered, a non-null ``r`` is not in [-1, 1], or the correlation
            matrix is not one row and one column per summary row.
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
                unit = _pair(interval["unit"])
                if not 0.0 <= unit[0] <= unit[1] <= 1.0:
                    raise ValueError(f"unit {list(unit)} is not an ordered pair in [0, 1]")
                scaled = _pair(interval["scale_coordinate"])
                if (
                    not (math.isfinite(scaled[0]) and math.isfinite(scaled[1]))
                    or scaled[0] > scaled[1]
                ):
                    raise ValueError(
                        f"scale_coordinate {list(scaled)} is not a finite ordered pair"
                    )
                intervals.append(
                    Interval(_number(interval["level"]), unit, scaled, _pair(interval["physical"]))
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
    parameters in their order, then the inert coordinate, last and marked as such (and no other
    row marked).

    Raises:
        error: Naming ``where``, ``summary.parameters``, the rows found and the rows expected.
    """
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
    """A summary :func:`summary_of` rebuilt (it holds no pairs or histograms) without its inert
    row: the searched parameters' rows and the correlation matrix without the inert row and
    column."""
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
    read once (UTF-8) and checked: its format version first (:func:`refuse_format`), then the spec
    file's SHA-256 (the region's), the fit identity, the reducer-set identity (when given), the
    region file's SHA-256, the searched parameters (the region's), the inert coordinate's name (the
    spec's) and column (the last), the levels (:func:`check_levels`: numbers in (0, 1), distinct),
    the summary's rows (:func:`check_summary_rows`) and values (:func:`summary_of`), each row's
    scale and searched range (its sampled coordinate's in the spec, :func:`sampled_parameters`) and
    interval levels (the levels, in order, as are ``summary.levels``), the draws file's SHA-256,
    and its chain: at least 2 steps of one unit point per walker of the searched parameters and
    the inert coordinate, every value finite. The levels a consumer needs are its own check. The
    caller holds the store lock.

    Raises:
        error: Naming the file and the field at fault.
    """
    directory = Path(directory)
    path = directory / POSTERIOR_JSON
    where = str(path)
    try:
        data = path.read_bytes()
        document = json.loads(data.decode("utf-8"))
    except (OSError, ValueError) as exc:
        raise error(f"{where}: not a readable posterior record ({exc})") from exc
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
    ) = (_field_at(document, key, where, error) for key in keys)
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
    checks = [("summary.levels", summary.levels, levels, "the levels")]
    for p, (row, parameter) in enumerate(
        zip(summary.parameters, sampled_parameters(spec), strict=True)
    ):
        at = f"summary.parameters[{p}]"
        checks += [
            (f"{at}.scale", row.scale, parameter.scale, f"the spec's {parameter.name}"),
            (f"{at}.searched_range", row.bounds, tuple(map(float, parameter.range)), "the spec's"),
            (f"{at}.intervals levels", tuple(i.level for i in row.intervals), levels, "the levels"),
        ]
    for key, recorded, expected, against in checks:
        if recorded != expected:
            raise error(f"{where}: {key} {recorded!r}, not {expected!r} ({against})")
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
        or not np.all(np.isfinite(chain))
        or np.any((chain < 0.0) | (chain > 1.0))
    ):
        raise error(
            f"{draws_path}: chain of shape {chain.shape} is not at least 2 steps of finite unit "
            f"points of the {len(names)} searched parameters and the inert coordinate"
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
    """Print the posterior: the sampler's run, the starts' inert draws, each sampled coordinate's
    ESS, split R-hat and intervals (the inert one marked), any shortfall, the strong pairs and,
    with a truth, its ``q`` on the whole chain and both halves."""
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
    if starts is not None:
        report(
            f"starts: {starts.fell_back} of {len(starts.drawn)} took the region's inert value "
            f"{starts.region_inert:g} (no posterior density in {1 + starts.tries} draws)"
        )
    report(f"levels: {', '.join(f'{level:g}' for level in summary.levels)}")
    ess = chain.autocorrelation.ess
    rhat = split_rhat(chain.chain)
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
            "every sampled coordinate"
        )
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
