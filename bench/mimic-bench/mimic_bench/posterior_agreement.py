"""Two independent posteriors of one calibration judged together: the rule ``plant score
--independent-region`` takes for its convergence clause, and ``posterior-agree`` prints.

Use is described in ``README.md``, *Commands* (``posterior-agree``, ``plant``), and the record's
fields in ``REFERENCE.md``.

What it is. A reproducibility check of the central intervals under one sampler: whether a second
posterior of the same calibration, started from another region sample and run with another
posterior seed, gives the same 5%, 50% and 95% quantiles of each searched coordinate, within what
both chains' Monte Carlo error can resolve. It is not a convergence test. It cannot see a bias both
chains share (the same sampler on the same posterior, both missing a mode, both trapped alike),
and it says little about a region of small mass both chains visit rarely, such as a tail below the
5% quantile: such a region moves the compared quantiles little, so a chain whose length falls short
there is tolerated, not repaired.

A posterior converges when its retained draws reach the minimum (``settings.min_draws``), its
retained chain is settled, and every sampled coordinate meets the four conditions of
:func:`mimic_bench.posterior.shortfalls`: its window found, its ESS at the target, its retained chain
at least ``min_chain_taus`` ``tau`` long and its split R-hat at most ``rhat_max``. A posterior that
misses only the chain length may be judged here. :func:`posterior_agreement` judges a pair, the
primary and the independent posterior:

- The rules (:func:`chain_rules`). Each posterior converged, or misses only the chain length:
  every sampled coordinate's window found, its ESS at least the recorded ``settings.ess_target``
  and its split R-hat at most the recorded ``settings.rhat_max``, its retained chain at least
  :data:`MIN_AGREEMENT_TAUS` ``tau`` long, its retained draws (``retained_steps`` times
  ``walkers``) at least ``settings.min_draws``, its retained chain settled (:func:`settling`), and
  no recorded shortfall of another kind than ``chain_length``. A condition the record cannot judge
  (the settling of a record without what it needs) is unjudged: the pair is then not tested.
- The quantiles (:func:`coordinate_agreement`). For each searched coordinate and each of
  :data:`AGREEMENT_QUANTILES`, the two posteriors' quantiles ``q(p)`` of their stored draws (unit
  coordinates) differ by ``delta``. Each posterior's resolution at ``p`` is an order-statistic
  interval in probability (:func:`quantile_resolution`): ``sigma = sqrt(p (1 - p) / ESS_p)``, with
  ``ESS_p`` the effective sample size of the indicator ``x <= q(p)`` along the stored chain, and
  the resolution the larger of ``q(p + 3 sigma) - q(p)`` and ``q(p) - q(p - 3 sigma)``, so a chain
  that mixes slowly between the centre and a tail, or a low-density gap near ``q(p)``, makes it
  large. The two posteriors' resolutions combine in quadrature. The integrated autocorrelation
  cannot see a walker held on one side of ``q(p)`` (its indicator is constant), so each
  posterior's indicator also has its split R-hat over every walker (:func:`indicator_rhat`), and
  its walkers held on the quantile's minority side throughout are counted. The coordinate's
  tolerance is the smaller of :data:`AGREEMENT_TOLERANCE` and :data:`WIDTH_FRACTION` of its pooled
  90% width. A quantile is ``not tested`` when either indicator's R-hat exceeds
  :data:`~mimic_bench.posterior.RHAT_MAX`, either posterior holds a walker on its minority side,
  or the resolution is not below the tolerance, else ``agree`` when ``|delta|`` is at most the
  tolerance, ``disagree`` when it exceeds the tolerance by more than the resolution, and ``not
  tested`` between (:func:`quantile_verdict`). ``agree`` then excludes, at about the
  three-standard-error level, a true difference above the tolerance plus the resolution (under
  twice the tolerance); the level is approximate, as the resolution is the larger side of an
  interval that is asymmetric where the density changes across it. The strict form, a resolved
  difference below the tolerance, would fail identical posteriors at the floor ESS. A coordinate
  disagrees when any quantile does, else is not tested when any is, else agrees.
- The inert coordinate is not judged with the searched ones: each posterior's inert quantiles are
  judged by the same rule against the uniform distribution's (``q(p) = p``, exact), and reported.

The verdict is :data:`PASS` when the rules are met and every searched coordinate agrees,
:data:`FAIL` when a rule is unmet or a searched coordinate disagrees, and :data:`NOT_TESTED`
otherwise (a rule unjudged, or a coordinate not tested), never a pass. The judgement's mode is
``converged`` when both posteriors converged and ``agreement`` otherwise.

The pair must be of one calibration and independent: the same spec file, fit definition, emulator,
training data, reducer set and sampled coordinates, the same region ``n``, ``substeps`` and
``inert`` value (:data:`SHARED`), the same prior support (``region_empty``), the same judging
settings (:data:`SETTINGS`), each at least the bench's defaults (:data:`SETTING_FLOORS`), and
another region seed and another posterior seed. A pair that is not is refused, naming the
field.

The stored draws may be thinned to every k-th retained step (``convergence.stored_thinning``);
their quantiles estimate the whole retained chain's, and each ``ESS_p`` is the stored draws over
the indicator's ``tau`` in stored steps, the retained chain's ESS when the thinning is shorter
than that ``tau``.

Usage:
    record = posterior_agreement(
        PosteriorDraws(str(path_a), document_a, chain_a),
        PosteriorDraws(str(path_b), document_b, chain_b),
    )
    print(verdict_line(record))
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Mapping, NamedTuple, Sequence

import numpy as np
from mimic_bench.posterior import (
    DEFAULT_ESS,
    DEFAULT_MIN_DRAWS,
    ESS_SHORT,
    LENGTH_SHORT,
    RHAT_MAX,
    RHAT_SHORT,
    RHAT_UNAVAILABLE,
    SETTLE_TAUS,
    WINDOW_SHORT,
    autocorrelation,
)
from mimic_bench.report_inputs import load_inputs
from mimic_bench.store_files import field_at

FORMAT_VERSION = 2
"""The version of the agreement record's layout. A record without ``format_version`` is format 1:
one absolute tolerance, no Monte Carlo error, no verdict but ``pass``."""
AGREEMENT_TOLERANCE = 0.02
"""The largest tolerance of a coordinate's quantiles, in its unit coordinate (a fraction of its
searched range, linear in log10 of the value for a log-scaled parameter)."""
WIDTH_FRACTION = 0.1
"""A coordinate's tolerance is at most this fraction of its pooled 90% width: a shift of a tenth of
the 90% interval, 0.33 standard deviation for a Gaussian, the smallest a reader of a central
interval would act on. At an indicator ESS of 1,000 per quantile in each posterior a Gaussian's
combined resolution is 0.17 sd at the median, which is tested, and 0.35 sd at the 5% and 95%
quantiles, which are not; they are from an indicator ESS of about 1,100."""
RESOLUTION_ERRORS = 3.0
"""The standard errors, in probability, of each side of a quantile's resolution interval."""
MIN_AGREEMENT_TAUS = 20
"""The shortest retained chain, in ``tau``, either posterior may have, whatever its walkers: the
length at which the bench's ``tau`` estimator is shown within 10% of the truth (test_posterior's
``TestAutocorrelationBias``, 18 ``tau``), so the ESS the rules and the resolutions rest on can be
trusted."""
AGREEMENT_QUANTILES = (0.05, 0.50, 0.95)
"""The quantiles compared: the 90% central interval's ends and the median."""
TOLERATED = (LENGTH_SHORT,)
"""The one shortfall kind a judged posterior may record."""
CONVERGED, AGREEMENT = "converged", "agreement"
"""The judgement's modes: both posteriors converged (their recorded flags), or at least one did not,
whatever it missed."""
AGREE, DISAGREE, NOT_TESTED = "agree", "disagree", "not tested"
"""A quantile's or a coordinate's verdict."""
PASS, FAIL = "PASS", "FAIL"
"""The pair's verdicts with :data:`NOT_TESTED`."""
SHARED = (
    ("spec.sha256", "the spec file"),
    ("fit_definition.identity", "the fit definition"),
    ("emulator", "the emulator"),
    ("training.identity", "the emulator's training data"),
    ("reducer_set_identity", "the reducer set"),
    ("sampled", "the sampled coordinates"),
    ("region_settings.n", "the region's sample size"),
    ("region_settings.substeps", "the region's SubSteps"),
    ("region_settings.inert", "the region's inert value"),
    ("region_empty", "the prior's support (the whole box of an empty region, else the region)"),
)
"""The fields the two posteriors must record alike, each with what it names."""
SETTINGS = ("ess_target", "rhat_max", "min_draws")
"""The judging settings the two posteriors must record alike."""
SETTING_FLOORS = {
    "ess_target": (DEFAULT_ESS, "at least"),
    "rhat_max": (RHAT_MAX, "at most"),
    "min_draws": (DEFAULT_MIN_DRAWS, "at least"),
}
"""Each judging setting's bound, the bench's default, and its side."""
DISTINCT = (
    ("region_settings.seed", "the region seed"),
    ("settings.posterior_seed", "the posterior seed"),
)
"""The fields the two posteriors must record differently, each with what it names."""
AGREEMENT_RULE = (
    "a reproducibility check of the central intervals under one sampler, not a convergence test, "
    "blind to a bias both chains share: each posterior converged, or misses only the chain length "
    "(every sampled coordinate's window found, ESS at least its settings.ess_target, split R-hat "
    "at most its settings.rhat_max, chain_taus at least min_chain_taus_floor, retained_steps x "
    "walkers at least min_draws, settled, no shortfall but chain_length; a condition the record "
    "cannot judge leaves the pair not tested); the two share the spec, fit definition, emulator, "
    "training, reducer set, sampled coordinates, the region's n, substeps and inert value, the "
    "prior's support and the judging settings (ess_target at least 1000, rhat_max at most 1.1, "
    "min_draws at least 200000), and differ in the region seed and the posterior seed; per "
    "searched coordinate and quantile p (5%, 50%, 95% of the stored draws, unit coordinates), "
    "delta the difference of the two quantiles q(p); each posterior's resolution the larger of "
    "q(p + 3 sigma) - q(p) and q(p) - q(p - 3 sigma), sigma = sqrt(p (1 - p) / ESS_p), ESS_p the "
    "effective sample size of the indicator x <= q(p) along its stored chain; the two combined in "
    "quadrature; tolerance min(0.02, 0.1 x the pooled 90% width): not tested when either "
    "posterior's split R-hat of the indicator over every walker exceeds 1.1, either holds a walker "
    "whose every draw lies on the quantile's minority side, or the resolution is not below the "
    "tolerance, else agree when |delta| <= tolerance, disagree when |delta| > "
    "tolerance + resolution, not tested between, so agree excludes at about the 3-se level "
    "(approximate where the interval is asymmetric) a true difference above tolerance + "
    "resolution (under twice the tolerance); PASS when the rules are "
    "met and every searched coordinate agrees, FAIL when a rule is unmet or one disagrees, else "
    "not tested; the inert coordinate is judged against the uniform distribution by the same rule "
    "and reported, not gated"
)
"""The rule, as recorded with each judgement."""


class PosteriorAgreementError(ValueError):
    """A pair of posteriors that cannot be judged together (a refused input)."""


class PosteriorDraws(NamedTuple):
    """One posterior as judged: its file (named in refusals and recorded), its ``posterior.json``
    document and its stored chain (``posterior-draws.npz``'s ``chain``: shape (steps, walkers,
    sampled coordinates), unit coordinates, the inert coordinate last)."""

    where: str
    document: Mapping[str, Any]
    chain: np.ndarray


def _finite(value: Any, where: str, key: str, error: type[ValueError]) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise error(f"{where}: {key}: {value!r} is not a finite number")
    return float(value)


def _positive_int(value: Any, where: str, key: str, error: type[ValueError]) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise error(f"{where}: {key}: {value!r} is not a positive integer")
    return value


KIND_NAMES = {bool: "true or false", str: "text"}


def _typed(value: Any, kind: type, where: str, key: str, error: type[ValueError]) -> Any:
    if isinstance(value, bool) is not (kind is bool) or not isinstance(value, kind):
        raise error(f"{where}: {key}: {value!r} is not {KIND_NAMES[kind]}")
    return value


def _entries(document: Any, key: str, where: str, error: type[ValueError]) -> list[Any]:
    entries = field_at(document, key, where, error)
    if not isinstance(entries, list) or not all(isinstance(e, Mapping) for e in entries):
        raise error(f"{where}: {key}: not a list of objects")
    return list(entries)


def _field(entry: Any, at: str, key: str, where: str, error: type[ValueError]) -> Any:
    if key not in entry:
        raise error(f"{where}: {at}.{key}: no such field")
    return entry[key]


def _typed_field(
    entry: Any, at: str, key: str, kind: type, where: str, error: type[ValueError]
) -> Any:
    return _typed(_field(entry, at, key, where, error), kind, where, f"{at}.{key}", error)


def chain_rules(posterior: PosteriorDraws, error: type[ValueError]) -> dict[str, Any]:
    """Whether one posterior converged or misses only the chain length, from its own record.

    Each sampled coordinate's ``window_found``, ``ess``, ``rhat`` and ``chain_taus`` are read from
    ``convergence.parameters``; the ESS and the split R-hat are judged against the posterior's
    recorded ``settings.ess_target`` and ``settings.rhat_max``, the chain length against
    :data:`MIN_AGREEMENT_TAUS`. The retained draws, ``convergence.retained_steps`` times
    ``settings.walkers``, must reach ``settings.min_draws``; the retained chain must be settled
    (:func:`settling`); and every recorded shortfall must be of kind ``chain_length``
    (:data:`TOLERATED`). Each condition missed is listed once in ``unmet``: first each
    coordinate's figures, in the sampled order, then the minimum draws and the settling, then each
    recorded shortfall kind but ``chain_length`` that its coordinate's figures do not already show.
    A settling the record cannot judge is listed in ``unjudged``.

    Returns:
        ``file``, ``converged`` (the recorded flag), the region and posterior seeds, the recorded
        judging settings (:data:`SETTINGS`), the recorded ``shortfall`` (each coordinate's
        ``name``, ``kinds`` and ``reason``), ``unmet`` and ``unjudged`` (each condition, as text)
        and ``rules_met`` (neither).

    Raises:
        error: If a field it reads is missing or not of its type (a flag not true or false, a
            figure not a finite number, a bool included, a name or reason not text, a format-4
            ``convergence.settled`` without its fields), the record has no convergence estimator,
            or its coordinates are not the sampled ones, naming the file and the field.
    """
    where, document = posterior.where, posterior.document
    convergence = field_at(document, "convergence", where, error)
    if not isinstance(convergence, Mapping) or "estimator" not in convergence:
        raise error(
            f"{where}: the posterior records no convergence estimator; compute a new region with "
            "region --posterior and another --seed to replace it (for plant score's --region, with "
            "the same --truth and a benchmark of that region)"
        )
    target = _setting(document, "ess_target", where, error)
    rhat_max = _setting(document, "rhat_max", where, error)
    min_draws = _setting(document, "min_draws", where, error)
    names = _coordinate_names(document, where, error)
    unmet, unjudged, shown = [], [], {name: set() for name in names}
    for i, entry in enumerate(_entries(document, "convergence.parameters", where, error)):
        at, name = f"convergence.parameters[{i}]", names[i]
        window = _typed_field(entry, at, "window_found", bool, where, error)
        ess = _finite(_field(entry, at, "ess", where, error), where, f"{at}.ess", error)
        rhat = _field(entry, at, "rhat", where, error)
        taus = _field(entry, at, "chain_taus", where, error)
        if not window:
            unmet.append(f"{name}: window not found")
            shown[name].add(WINDOW_SHORT)
        elif not ess >= target:
            unmet.append(f"{name}: ESS {ess:.0f} below {target:g}")
            shown[name].add(ESS_SHORT)
        if rhat is None:
            unmet.append(f"{name}: split R-hat unavailable")
            shown[name].add(RHAT_UNAVAILABLE)
        elif not _finite(rhat, where, f"{at}.rhat", error) <= rhat_max:
            unmet.append(f"{name}: split R-hat {rhat:.4f} above {rhat_max:g}")
            shown[name].add(RHAT_SHORT)
        if (
            taus is None
            or not _finite(taus, where, f"{at}.chain_taus", error) >= MIN_AGREEMENT_TAUS
        ):
            length = "unavailable" if taus is None else f"{taus:.3g} tau"
            unmet.append(f"{name}: chain length {length}, below {MIN_AGREEMENT_TAUS} tau")
    retained, walkers = (
        _positive_int(field_at(document, key, where, error), where, key, error)
        for key in ("convergence.retained_steps", "settings.walkers")
    )
    if retained * walkers < min_draws:
        unmet.append(
            f"the retained draws ({retained} steps x {walkers} walkers) are below the minimum "
            f"{min_draws}"
        )
    settled = settling(document, where, error)
    if settled is None:
        unjudged.append("the settling cannot be judged from the record")
    elif not settled:
        unmet.append("the retained chain is not settled")
    shortfall = []
    for i, entry in enumerate(_entries(document, "convergence.shortfall", where, error)):
        at = f"convergence.shortfall[{i}]"
        name = _typed_field(entry, at, "name", str, where, error)
        kinds = _field(entry, at, "kinds", where, error)
        if not isinstance(kinds, list) or not all(isinstance(k, str) for k in kinds):
            raise error(f"{where}: {at}.kinds: {kinds!r} is not a list of text")
        reason = _typed_field(entry, at, "reason", str, where, error)
        shortfall.append({"name": name, "kinds": list(kinds), "reason": reason})
        unmet.extend(
            f"{name}: shortfall {kind}"
            for kind in kinds
            if kind not in TOLERATED and kind not in shown.get(name, ())
        )
    return {
        "file": where,
        "converged": _typed_field(convergence, "convergence", "converged", bool, where, error),
        "region_seed": field_at(document, "region_settings.seed", where, error),
        "posterior_seed": field_at(document, "settings.posterior_seed", where, error),
        "ess_target": target,
        "rhat_max": rhat_max,
        "min_draws": min_draws,
        "shortfall": shortfall,
        "unmet": unmet,
        "unjudged": unjudged,
        "rules_met": not unmet and not unjudged,
    }


def settling(document: Any, where: str, error: type[ValueError]) -> bool | None:
    """Whether a posterior's retained chain is settled: format 4's recorded
    ``convergence.settled.met``; for formats 2 and 3, computed from the record as the sampler
    judges it, ``burn_in_steps`` less the last reset's step (``convergence.resets.last_step``,
    none in format 2) at least :data:`mimic_bench.posterior.SETTLE_TAUS` times the largest
    recorded ``tau``; None when the record does not hold what that needs.

    Raises:
        error: If a format-4 record's ``convergence.settled`` is missing, or its ``met`` is not
            true or false.
    """
    convergence = document["convergence"]
    if document.get("format_version") == 4:
        block = field_at(document, "convergence.settled", where, error)
        if not isinstance(block, Mapping):
            raise error(f"{where}: convergence.settled: {block!r} is not an object")
        return _typed_field(block, "convergence.settled", "met", bool, where, error)
    burn = convergence.get("burn_in_steps")
    resets = convergence.get("resets") if document.get("format_version") == 3 else {"last_step": 0}
    last = resets.get("last_step") if isinstance(resets, Mapping) else None
    taus = [entry.get("tau") for entry in convergence["parameters"] if isinstance(entry, Mapping)]
    usable = [t for t in taus if _is_number(t) and math.isfinite(t) and t > 0]
    if not (_is_count(burn) and _is_count(last) and usable and len(usable) == len(taus)):
        return None
    return burn - last >= SETTLE_TAUS * max(usable)


def _is_number(value: Any) -> bool:
    return not isinstance(value, bool) and isinstance(value, (int, float))


def _is_count(value: Any) -> bool:
    return not isinstance(value, bool) and isinstance(value, int) and value >= 0


def _setting(document: Any, key: str, where: str, error: type[ValueError]) -> float:
    value = field_at(document, f"settings.{key}", where, error)
    if key == "min_draws":
        return _positive_int(value, where, f"settings.{key}", error)
    return _finite(value, where, f"settings.{key}", error)


def _coordinate_names(document: Any, where: str, error: type[ValueError]) -> list[str]:
    """The names of ``convergence.parameters``, which must be the sampled coordinates."""
    sampled = list(field_at(document, "sampled", where, error))
    entries = _entries(document, "convergence.parameters", where, error)
    names = [
        _typed_field(entry, f"convergence.parameters[{i}]", "name", str, where, error)
        for i, entry in enumerate(entries)
    ]
    if names != sampled:
        raise error(
            f"{where}: convergence.parameters names {names}, not the sampled coordinates {sampled}"
        )
    return names


def stored_chain(posterior: PosteriorDraws, error: type[ValueError]) -> np.ndarray:
    """The stored chain, shape (stored steps, walkers, sampled coordinates), checked.

    Raises:
        error: If ``convergence.retained_steps``, ``convergence.stored_thinning`` or
            ``settings.walkers`` is not a positive integer, the stored chain's shape is not
            ``(ceil(retained_steps / stored_thinning), walkers, sampled coordinates)``, or it holds
            a non-finite value, naming the file.
    """
    where, document, chain = posterior.where, posterior.document, np.asarray(posterior.chain)
    sampled = list(field_at(document, "sampled", where, error))
    retained, thinning, walkers = (
        _positive_int(field_at(document, key, where, error), where, key, error)
        for key in ("convergence.retained_steps", "convergence.stored_thinning", "settings.walkers")
    )
    stored = math.ceil(retained / thinning)
    expected = (stored, walkers, len(sampled))
    if tuple(chain.shape) != expected:
        raise error(
            f"{where}: a stored chain of shape {tuple(chain.shape)}, not {expected} ({stored} "
            f"steps: the {retained} retained, every {thinning}; settings.walkers {walkers}; "
            f"{len(sampled)} sampled coordinates)"
        )
    if not np.all(np.isfinite(chain)):
        raise error(f"{where}: the stored chain holds a non-finite value")
    return chain


class Resolved(NamedTuple):
    """One posterior's quantiles of one coordinate (:func:`quantile_resolution`), each with its
    indicator's effective sample size, its resolution, its indicator's split R-hat and its held
    walkers, in :data:`AGREEMENT_QUANTILES` order."""

    quantiles: np.ndarray
    ess: np.ndarray
    resolution: np.ndarray
    rhat: np.ndarray
    held: np.ndarray


def indicator_rhat(indicator: np.ndarray) -> float:
    """The split R-hat of a 0/1 series ``indicator`` (steps, walkers): the local R-hat of Vehtari
    et al. (2021, Bayesian Analysis 16, 667) at one quantile. Each walker's ``n = steps // 2``
    first and last steps are two sequences, a sequence that never changes included, so a walker
    held on one side of the quantile raises the variance of the sequences' means; ``R = sqrt(((n -
    1) / n W + B / n) / W)``, ``W`` the mean of the sequences' variances and ``B / n`` the variance
    of their means. Infinite when every sequence is constant and they differ; NaN for fewer than 4
    steps or a series that never differs anywhere.

    The integrated autocorrelation of the indicator misses such a walker: its constant series has
    no autocorrelation to add, so a walker trapped in a tail makes the quantile look precise."""
    steps = indicator.shape[0]
    if steps < 4:
        return math.nan
    n = steps // 2
    sequences = np.concatenate([indicator[:n], indicator[steps - n :]], axis=1)
    within = float(sequences.var(axis=0, ddof=1).mean())
    between = float(sequences.mean(axis=0).var(ddof=1))
    if within == 0.0:
        return math.inf if between > 0.0 else math.nan
    return math.sqrt(((n - 1) / n * within + between) / within)


def quantile_resolution(walkers: np.ndarray) -> Resolved:
    """The :data:`AGREEMENT_QUANTILES` ``q(p)`` of a coordinate's stored chain ``walkers`` (steps,
    walkers), by ``np.quantile`` with ``method="linear"``, and at each its resolution: ``ESS_p`` is
    the stored draws over the ``tau`` of the indicator ``walkers <= q(p)``
    (:func:`mimic_bench.posterior.autocorrelation`, a walker whose indicator never changes counted
    as fully correlated; 0 when no window is found within the chain or that ``tau`` is not finite
    and positive), ``sigma = sqrt(p (1 - p) / ESS_p)``, and the resolution the larger of ``q(p + 3
    sigma) - q(p)`` and ``q(p) - q(p - 3 sigma)``, the probabilities clipped to [0, 1]; infinite
    when ``ESS_p`` is 0. Each quantile's indicator also has its :func:`indicator_rhat`, and its
    held walkers are counted: those whose every stored draw lies on the quantile's minority side
    (at or below ``q(p)`` for ``p`` below 0.5, above it for ``p`` above 0.5, either side throughout
    for the median). Among many walkers one held walker moves the R-hat little, so it is counted
    apart."""
    values = walkers.ravel()
    p = np.asarray(AGREEMENT_QUANTILES)
    quantiles = np.quantile(values, p, method="linear")
    ess = np.zeros(p.size)
    resolution = np.full(p.size, math.inf)
    rhat = np.full(p.size, math.nan)
    held = np.zeros(p.size, dtype=int)
    for k, q in enumerate(quantiles):
        below = (walkers <= q).astype(np.float64)
        rhat[k] = indicator_rhat(below)
        always_below, never_below = below.all(axis=0), ~below.any(axis=0)
        minority = (
            always_below
            if p[k] < 0.5
            else never_below if p[k] > 0.5 else always_below | never_below
        )
        held[k] = int(minority.sum())
        indicator = autocorrelation(below)
        # The window, not the still-walker flag: a walker whose indicator never changes (one that
        # never visits a tail in the stored steps) counts as fully correlated in tau.
        if indicator.window[0] < walkers.shape[0] - 1 and indicator.ess[0] > 0:
            ess[k] = float(indicator.ess[0])
            sigma = math.sqrt(p[k] * (1.0 - p[k]) / ess[k])
            span = RESOLUTION_ERRORS * sigma
            low, high = np.quantile(values, [max(0.0, p[k] - span), min(1.0, p[k] + span)])
            resolution[k] = max(float(high - q), float(q - low))
    return Resolved(quantiles, ess, resolution, rhat, held)


def mixed(rhats: Sequence[float], held: Sequence[int]) -> bool:
    """Whether each indicator's split R-hat is at most :data:`RHAT_MAX` (none NaN or infinite) and
    no walker is held on a quantile's minority side."""
    return all(math.isfinite(r) and r <= RHAT_MAX for r in rhats) and not any(held)


def quantile_verdict(delta: float, tolerance: float, resolution: float, is_mixed: bool) -> str:
    """One quantile's verdict: :data:`NOT_TESTED` when its walkers are not ``is_mixed``
    (:func:`mixed`) or ``resolution`` is not below ``tolerance``, else :data:`AGREE` when ``|delta|
    <= tolerance``, :data:`DISAGREE` when ``|delta| > tolerance + resolution`` and
    :data:`NOT_TESTED` between."""
    if not is_mixed or not resolution < tolerance:
        return NOT_TESTED
    if abs(delta) <= tolerance:
        return AGREE
    return DISAGREE if abs(delta) > tolerance + resolution else NOT_TESTED


def combined_verdict(verdicts: Sequence[str]) -> str:
    """:data:`DISAGREE` when any of ``verdicts`` is, else :data:`NOT_TESTED` when any is, else
    :data:`AGREE`."""
    for verdict in (DISAGREE, NOT_TESTED):
        if verdict in verdicts:
            return verdict
    return AGREE


def coordinate_agreement(name: str, mine: np.ndarray, theirs: np.ndarray) -> dict[str, Any]:
    """One searched coordinate's judgement (see the module docstring) from the two posteriors'
    stored chains of it, each (steps, walkers)."""
    primary, independent = quantile_resolution(mine), quantile_resolution(theirs)
    pooled = np.quantile(np.concatenate([mine.ravel(), theirs.ravel()]), [0.05, 0.95])
    width = float(pooled[1] - pooled[0])
    tolerance = min(AGREEMENT_TOLERANCE, WIDTH_FRACTION * width)
    rows = []
    for k, p in enumerate(AGREEMENT_QUANTILES):
        delta = float(primary.quantiles[k] - independent.quantiles[k])
        resolution = math.hypot(float(primary.resolution[k]), float(independent.resolution[k]))
        rhats = (float(primary.rhat[k]), float(independent.rhat[k]))
        held = (int(primary.held[k]), int(independent.held[k]))
        rows.append(
            {
                "quantile": p,
                "primary": float(primary.quantiles[k]),
                "independent": float(independent.quantiles[k]),
                "delta": delta,
                "ess": [float(primary.ess[k]), float(independent.ess[k])],
                "resolutions": [
                    _finite_or_none(float(primary.resolution[k])),
                    _finite_or_none(float(independent.resolution[k])),
                ],
                "resolution": _finite_or_none(resolution),
                "rhat": [_finite_or_none(r) for r in rhats],
                "held": list(held),
                "verdict": quantile_verdict(delta, tolerance, resolution, mixed(rhats, held)),
            }
        )
    return {
        "name": name,
        "pooled_width_90": width,
        "tolerance": tolerance,
        "quantiles": rows,
        "verdict": combined_verdict([row["verdict"] for row in rows]),
    }


def uniform_agreement(name: str, walkers: np.ndarray) -> dict[str, Any]:
    """One posterior's inert coordinate, its stored chain ``walkers`` (steps, walkers), judged
    against the uniform distribution on [0, 1] by :func:`quantile_verdict`: the uniform's quantile
    is exact, so the resolution is the posterior's own, and the tolerance
    :data:`AGREEMENT_TOLERANCE` (a uniform's 90% width is 0.9)."""
    resolved = quantile_resolution(walkers)
    rows = []
    for k, p in enumerate(AGREEMENT_QUANTILES):
        delta = float(resolved.quantiles[k] - p)
        resolution = float(resolved.resolution[k])
        rhat, held = float(resolved.rhat[k]), int(resolved.held[k])
        rows.append(
            {
                "quantile": p,
                "value": float(resolved.quantiles[k]),
                "delta": delta,
                "ess": float(resolved.ess[k]),
                "resolution": _finite_or_none(resolution),
                "rhat": _finite_or_none(rhat),
                "held": held,
                "verdict": quantile_verdict(
                    delta, AGREEMENT_TOLERANCE, resolution, mixed([rhat], [held])
                ),
            }
        )
    return {
        "name": name,
        "tolerance": AGREEMENT_TOLERANCE,
        "quantiles": rows,
        "verdict": combined_verdict([row["verdict"] for row in rows]),
    }


def _finite_or_none(value: float) -> float | None:
    return float(value) if math.isfinite(value) else None


def check_pair(
    primary: PosteriorDraws, independent: PosteriorDraws, error: type[ValueError]
) -> None:
    """Refuse a pair that is not of one calibration (:data:`SHARED`), records other judging
    settings or one below the bench's defaults (:data:`SETTINGS`, :data:`SETTING_FLOORS`), or
    shares its region or posterior seed (:data:`DISTINCT`).

    Raises:
        error: Naming the file, the field and the values.
    """
    for key, what in SHARED:
        mine = field_at(primary.document, key, primary.where, error)
        theirs = field_at(independent.document, key, independent.where, error)
        if mine != theirs:
            raise error(
                f"{independent.where}: {key} {theirs!r}, not the primary's {mine!r} ({what}); "
                "the two posteriors must be of one calibration"
            )
    for key in SETTINGS:
        bound, side = SETTING_FLOORS[key]
        values = []
        for posterior in (primary, independent):
            value = _setting(posterior.document, key, posterior.where, error)
            if not (value >= bound if side == "at least" else value <= bound):
                raise error(
                    f"{posterior.where}: settings.{key} {value:g}, not {side} the bench's default "
                    f"{bound:g}: compute the posterior again with the default or a stricter one"
                )
            values.append(value)
        if values[0] != values[1]:
            raise error(
                f"{independent.where}: settings.{key} {values[1]:g}, not the primary's "
                f"{values[0]:g}: the two posteriors must be judged by the same settings"
            )
    for key, what in DISTINCT:
        mine = field_at(primary.document, key, primary.where, error)
        theirs = field_at(independent.document, key, independent.where, error)
        if mine == theirs:
            raise error(
                f"{independent.where}: {key} {theirs!r}, the primary's: an independent posterior "
                f"needs another {what.removeprefix('the ')}"
            )


def posterior_agreement(
    primary: PosteriorDraws,
    independent: PosteriorDraws,
    error: type[ValueError] = PosteriorAgreementError,
) -> dict[str, Any]:
    """Judge a primary posterior and an independent one by the rule of the module docstring.

    Returns:
        The record: ``format_version`` (:data:`FORMAT_VERSION`), ``rule`` (:data:`AGREEMENT_RULE`),
        ``mode`` (:data:`CONVERGED` or :data:`AGREEMENT`), ``verdict`` (:data:`PASS`,
        :data:`FAIL` or :data:`NOT_TESTED`), ``rules_met``, ``quantiles``,
        ``min_chain_taus_floor``, ``largest_excess`` (the searched coordinate and quantile whose
        ``|delta|`` most exceeds its tolerance, with both), ``posteriors`` (``primary`` and
        ``independent``, each :func:`chain_rules`'s record), ``coordinates`` (each searched
        coordinate's :func:`coordinate_agreement`) and ``inert`` (each posterior's
        :func:`uniform_agreement`).

    Raises:
        error: As :func:`check_pair`, :func:`chain_rules` and :func:`stored_chain`.
    """
    check_pair(primary, independent, error)
    judged = {
        "primary": chain_rules(primary, error),
        "independent": chain_rules(independent, error),
    }
    chains = [stored_chain(side, error) for side in (primary, independent)]
    names = list(primary.document["sampled"])
    inert = len(names) - 1
    coordinates = [
        coordinate_agreement(names[d], chains[0][:, :, d], chains[1][:, :, d]) for d in range(inert)
    ]
    excess = max(
        (
            (abs(row["delta"]) - entry["tolerance"], entry["name"], row["quantile"])
            for entry in coordinates
            for row in entry["quantiles"]
        ),
        default=(math.nan, None, None),
    )
    unmet = any(side["unmet"] for side in judged.values())
    unjudged = any(side["unjudged"] for side in judged.values())
    agreement = combined_verdict([entry["verdict"] for entry in coordinates])
    if unmet or agreement == DISAGREE:
        verdict = FAIL
    elif unjudged or agreement == NOT_TESTED:
        verdict = NOT_TESTED
    else:
        verdict = PASS
    return {
        "format_version": FORMAT_VERSION,
        "rule": AGREEMENT_RULE,
        "mode": CONVERGED if all(side["converged"] for side in judged.values()) else AGREEMENT,
        "verdict": verdict,
        "rules_met": not unmet and not unjudged,
        "quantiles": list(AGREEMENT_QUANTILES),
        "min_chain_taus_floor": MIN_AGREEMENT_TAUS,
        "largest_excess": {"value": excess[0], "coordinate": excess[1], "quantile": excess[2]},
        "posteriors": judged,
        "coordinates": coordinates,
        "inert": {
            role: uniform_agreement(names[inert], chains[k][:, :, inert])
            for k, role in enumerate(("primary", "independent"))
        },
    }


def verdict_line(record: Mapping[str, Any]) -> str:
    """The judgement in one line: the verdict, the mode, each searched coordinate not agreeing
    (its verdict, largest ``|delta|`` and tolerance), the inert coordinate's verdicts, and each
    posterior's shortfalls, then its unmet and unjudged conditions under its role."""
    parts = [f"mode {record['mode']}"]
    others = []
    for entry in record["coordinates"]:
        if entry["verdict"] != AGREE:
            largest = max(abs(row["delta"]) for row in entry["quantiles"])
            others.append(
                f"{entry['name']} {entry['verdict']} (|delta| {largest:.4f}, tolerance "
                f"{entry['tolerance']:.4f})"
            )
    parts.append("every searched coordinate agrees" if not others else "; ".join(others))
    inert = record["inert"]
    parts.append(
        f"inert coordinate against uniform: primary {inert['primary']['verdict']}, independent "
        f"{inert['independent']['verdict']} (not gated)"
    )
    for role, side in record["posteriors"].items():
        short = ", ".join(f"{e['name']} {'+'.join(e['kinds'])}" for e in side["shortfall"])
        state = "converged" if side["converged"] else f"short {short or 'of a chain condition'}"
        parts.append(f"{role}: {state}")
        if side["unmet"]:
            parts.append(f"{role} unmet: {', '.join(side['unmet'])}")
        if side["unjudged"]:
            parts.append(f"{role} unjudged: {', '.join(side['unjudged'])}")
    return f"{record['verdict']} ({'; '.join(parts)})"


def _side(spec_path: Path, repo_root: Path, fit_path: Path, region: Path) -> PosteriorDraws:
    inputs = load_inputs(spec_path, repo_root, fit_path, region=region)
    return PosteriorDraws(str(inputs.files["posterior"][0]), inputs.posterior, inputs.chain)


def agreement_command(
    spec_path: Path, repo_root: Path, fit_path: Path, regions: Sequence[Path]
) -> int:
    """``posterior-agree``: judge the posteriors of two region directories, the primary first,
    each read and checked as ``report`` reads one, and print the verdict line then the record as
    JSON. Nothing is written and no store lock is taken.

    Returns 0 whatever the verdict.

    Raises:
        PosteriorAgreementError: For other than two regions; a pair :func:`check_pair` refuses;
            a posterior :func:`chain_rules` cannot read (no convergence estimator, coordinates
            that are not the sampled ones, a missing or mistyped field or setting); or a stored
            chain :func:`stored_chain` cannot read (a retained steps, thinning or walkers
            that is not a positive integer, a chain of another shape, a non-finite value).
        ReportError: For a region directory or posterior ``report`` refuses.
        CalibrationSpecError, FitDefinitionError: As the spec and fit definition are loaded.
    """
    if len(regions) != 2:
        raise PosteriorAgreementError(
            f"--region given {len(regions)} time(s), not twice (the primary, then the independent)"
        )
    primary, independent = (_side(spec_path, repo_root, fit_path, region) for region in regions)
    record = posterior_agreement(primary, independent)
    print(f"posterior-agree: {verdict_line(record)}")
    print(json.dumps(record, indent=2, allow_nan=False))
    return 0
