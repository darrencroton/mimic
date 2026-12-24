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
  :data:`MIN_AGREEMENT_TAUS` ``tau`` long, its retained draws at the minimum (``draws_short``
  false), its retained chain settled where the record says, and no recorded shortfall of another
  kind than ``chain_length``.
- The quantiles (:func:`coordinate_agreement`). For each searched coordinate and each of
  :data:`AGREEMENT_QUANTILES`, the two posteriors' quantiles of their stored draws (unit
  coordinates) differ by ``delta``; each quantile's Monte Carlo standard error is
  ``sqrt(p (1 - p) / ESS) / f``, ESS the coordinate's recorded effective sample size and ``f`` the
  draws' density at the quantile (:func:`quantile_errors`), and the two combine in quadrature to
  ``se``; the resolution is ``3 se``. The coordinate's tolerance is the smaller of
  :data:`AGREEMENT_TOLERANCE` and :data:`WIDTH_FRACTION` of its pooled 90% width. A quantile is
  ``not tested`` when the resolution is not below the tolerance, else ``agree`` when ``|delta|``
  is at most the tolerance, ``disagree`` when it exceeds the tolerance by more than the
  resolution, and ``not tested`` between (:func:`quantile_verdict`). A coordinate disagrees when
  any quantile does, else is not tested when any is, else agrees.
- The inert coordinate is not judged with the searched ones: each posterior's inert quantiles are
  judged by the same rule against the uniform distribution's (``p``, density 1), and reported.

The verdict is :data:`PASS` when the rules are met and every searched coordinate agrees,
:data:`FAIL` when a rule is unmet or a searched coordinate disagrees, and :data:`NOT_TESTED`
otherwise, never a pass. The judgement's mode is ``converged`` when both posteriors converged and
``agreement`` otherwise.

The pair must be of one calibration and independent: the same spec file, fit definition, emulator,
training data, reducer set and sampled coordinates, the same region ``n``, ``substeps`` and
``inert`` value (:data:`SHARED`), the same judging settings (:data:`SETTINGS`), each at least the
bench's defaults (:data:`SETTING_FLOORS`), and another region seed and another posterior seed. A
pair that is not is refused, naming the field.

The stored draws may be thinned to every k-th retained step (``convergence.stored_thinning``);
their quantiles estimate the whole retained chain's, and the recorded ESS, of the whole retained
chain, is the error's: the thinning keeps fewer than ``MAX_STORED_STEPS`` steps, far more than
``tau`` apart.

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
    WINDOW_SHORT,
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
the 90% interval, about a third of a standard deviation for a Gaussian, the smallest a reader of a
central interval would act on. At the floor ESS of 1,000 a Gaussian's resolution (three combined
standard errors) is about 0.28 sd at the 5% and 95% quantiles and 0.17 sd at the median, so a pair at
the floor can be tested."""
RESOLUTION_ERRORS = 3.0
"""The combined standard errors that make a quantile difference's resolution."""
DENSITY_SPAN = 0.025
"""The density at quantile ``p`` is ``2 DENSITY_SPAN`` over the distance between the draws'
``p - DENSITY_SPAN`` and ``p + DENSITY_SPAN`` quantiles."""
MIN_AGREEMENT_TAUS = 20
"""The shortest retained chain, in ``tau``, either posterior may have, whatever its walkers: the
length at which the bench's ``tau`` estimator is shown within 10% of the truth (test_posterior's
``TestAutocorrelationBias``, 18 ``tau``), so the recorded ESS the errors rest on can be trusted."""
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
    "at most its settings.rhat_max, chain_taus at least min_chain_taus_floor, draws_short false, "
    "settled where recorded, no shortfall but chain_length); the two share the spec, fit "
    "definition, emulator, training, reducer set, sampled coordinates, the region's n, substeps "
    "and inert value and the judging settings (ess_target at least 1000, rhat_max at most 1.1, "
    "min_draws at least 200000), and differ in the region seed and the posterior seed; per "
    "searched coordinate and quantile (5%, 50%, 95% of the stored draws, unit coordinates), delta "
    "the difference, se the two quantiles' Monte Carlo standard errors sqrt(p (1 - p) / ESS) / "
    "density combined in quadrature, resolution 3 se, tolerance min(0.02, 0.1 x the pooled 90% "
    "width): not tested when the resolution is not below the tolerance, else agree when |delta| "
    "<= tolerance, disagree when |delta| > tolerance + resolution, not tested between; PASS when "
    "the rules are met and every searched coordinate agrees, FAIL when a rule is unmet or one "
    "disagrees, else not tested; the inert coordinate is judged against the uniform distribution "
    "by the same rule and reported, not gated"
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
    :data:`MIN_AGREEMENT_TAUS`. ``convergence.draws_short`` must be false, ``convergence.settled``
    true where it is recorded, and every recorded shortfall of kind ``chain_length``
    (:data:`TOLERATED`). Each condition missed is listed once in ``unmet``: first each coordinate's
    figures, in the sampled order, then the minimum draws and the settling, then each recorded
    shortfall kind but ``chain_length`` that its coordinate's figures do not already show.

    Returns:
        ``file``, ``converged`` (the recorded flag), the region and posterior seeds, the recorded
        judging settings (:data:`SETTINGS`), the recorded ``shortfall`` (each coordinate's
        ``name``, ``kinds`` and ``reason``), ``unmet`` (each condition missed, as text) and
        ``rules_met``.

    Raises:
        error: If a field it reads is missing or not of its type (a flag not true or false, a
            figure not a finite number, a bool included, a name or reason not text), the record
            has no convergence estimator, or its coordinates are not the sampled ones, naming the
            file and the field.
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
    unmet, shown = [], {name: set() for name in names}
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
    if _typed_field(convergence, "convergence", "draws_short", bool, where, error):
        unmet.append("the retained draws are below the minimum")
    if "settled" in convergence:
        if not _typed_field(
            convergence["settled"], "convergence.settled", "met", bool, where, error
        ):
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
        "rules_met": not unmet,
    }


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


def stored_draws(posterior: PosteriorDraws, error: type[ValueError]) -> np.ndarray:
    """The stored chain as draws, shape (steps x walkers, sampled coordinates).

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
    return chain.reshape(-1, chain.shape[2])


def quantile_errors(values: np.ndarray, ess: float) -> tuple[np.ndarray, np.ndarray]:
    """The :data:`AGREEMENT_QUANTILES` of ``values`` (``np.quantile``, ``method="linear"``) and
    each one's Monte Carlo standard error ``sqrt(p (1 - p) / ess) / f``, ``f`` the density there
    (:data:`DENSITY_SPAN`); an error is infinite where ``ess`` is not positive and 0 where the
    draws around the quantile coincide."""
    p = np.asarray(AGREEMENT_QUANTILES)
    quantiles = np.quantile(values, p, method="linear")
    low = np.quantile(values, p - DENSITY_SPAN, method="linear")
    high = np.quantile(values, p + DENSITY_SPAN, method="linear")
    if not ess > 0:
        return quantiles, np.full(p.size, math.inf)
    spread = np.sqrt(p * (1.0 - p) / ess)
    return quantiles, spread * (high - low) / (2.0 * DENSITY_SPAN)


def quantile_verdict(delta: float, tolerance: float, resolution: float) -> str:
    """One quantile's verdict: :data:`NOT_TESTED` when ``resolution`` is not below
    ``tolerance``, else :data:`AGREE` when ``|delta| <= tolerance``, :data:`DISAGREE` when
    ``|delta| > tolerance + resolution`` and :data:`NOT_TESTED` between."""
    if not resolution < tolerance:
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


def coordinate_agreement(
    name: str, mine: np.ndarray, theirs: np.ndarray, ess: tuple[float, float]
) -> dict[str, Any]:
    """One searched coordinate's judgement (see the module docstring) from the two posteriors'
    draws of it and their recorded ESS."""
    mine_q, mine_se = quantile_errors(mine, ess[0])
    theirs_q, theirs_se = quantile_errors(theirs, ess[1])
    pooled = np.quantile(np.concatenate([mine, theirs]), [0.05, 0.95], method="linear")
    width = float(pooled[1] - pooled[0])
    tolerance = min(AGREEMENT_TOLERANCE, WIDTH_FRACTION * width)
    rows = []
    for k, p in enumerate(AGREEMENT_QUANTILES):
        delta = float(mine_q[k] - theirs_q[k])
        se = math.hypot(float(mine_se[k]), float(theirs_se[k]))
        resolution = RESOLUTION_ERRORS * se
        rows.append(
            {
                "quantile": p,
                "primary": float(mine_q[k]),
                "independent": float(theirs_q[k]),
                "delta": delta,
                "se": _finite_or_none(se),
                "resolution": _finite_or_none(resolution),
                "verdict": quantile_verdict(delta, tolerance, resolution),
            }
        )
    return {
        "name": name,
        "ess": list(ess),
        "pooled_width_90": width,
        "tolerance": tolerance,
        "quantiles": rows,
        "verdict": combined_verdict([row["verdict"] for row in rows]),
    }


def uniform_agreement(name: str, values: np.ndarray, ess: float) -> dict[str, Any]:
    """One posterior's inert coordinate judged against the uniform distribution on [0, 1] by
    :func:`quantile_verdict`, each quantile's error its own (the uniform's quantile is exact) and
    the tolerance :data:`AGREEMENT_TOLERANCE` (a uniform's 90% width is 0.9)."""
    quantiles, errors = quantile_errors(values, ess)
    rows = []
    for k, p in enumerate(AGREEMENT_QUANTILES):
        delta = float(quantiles[k] - p)
        resolution = RESOLUTION_ERRORS * float(errors[k])
        rows.append(
            {
                "quantile": p,
                "value": float(quantiles[k]),
                "delta": delta,
                "resolution": _finite_or_none(resolution),
                "verdict": quantile_verdict(delta, AGREEMENT_TOLERANCE, resolution),
            }
        )
    return {
        "name": name,
        "ess": ess,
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


def _ess(document: Any, where: str, error: type[ValueError]) -> list[float]:
    entries = _entries(document, "convergence.parameters", where, error)
    return [
        _finite(_field(e, f"convergence.parameters[{i}]", "ess", where, error), where,
                f"convergence.parameters[{i}].ess", error)
        for i, e in enumerate(entries)
    ]  # fmt: skip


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
        error: As :func:`check_pair`, :func:`chain_rules` and :func:`stored_draws`.
    """
    check_pair(primary, independent, error)
    judged = {
        "primary": chain_rules(primary, error),
        "independent": chain_rules(independent, error),
    }
    draws = [stored_draws(side, error) for side in (primary, independent)]
    ess = [_ess(side.document, side.where, error) for side in (primary, independent)]
    names = list(primary.document["sampled"])
    inert = len(names) - 1
    coordinates = [
        coordinate_agreement(names[d], draws[0][:, d], draws[1][:, d], (ess[0][d], ess[1][d]))
        for d in range(inert)
    ]
    excess = max(
        (
            (abs(row["delta"]) - entry["tolerance"], entry["name"], row["quantile"])
            for entry in coordinates
            for row in entry["quantiles"]
        ),
        default=(math.nan, None, None),
    )
    rules = all(side["rules_met"] for side in judged.values())
    agreement = combined_verdict([entry["verdict"] for entry in coordinates])
    verdict = (
        FAIL if not rules or agreement == DISAGREE else PASS if agreement == AGREE else NOT_TESTED
    )
    return {
        "format_version": FORMAT_VERSION,
        "rule": AGREEMENT_RULE,
        "mode": CONVERGED if all(side["converged"] for side in judged.values()) else AGREEMENT,
        "verdict": verdict,
        "rules_met": rules,
        "quantiles": list(AGREEMENT_QUANTILES),
        "min_chain_taus_floor": MIN_AGREEMENT_TAUS,
        "largest_excess": {"value": excess[0], "coordinate": excess[1], "quantile": excess[2]},
        "posteriors": judged,
        "coordinates": coordinates,
        "inert": {
            role: uniform_agreement(names[inert], draws[k][:, inert], ess[k][inert])
            for k, role in enumerate(("primary", "independent"))
        },
    }


def verdict_line(record: Mapping[str, Any]) -> str:
    """The judgement in one line: the verdict, the mode, each searched coordinate not agreeing
    (its verdict, largest ``|delta|`` and tolerance), the inert coordinate's verdicts, and each
    posterior's shortfalls, then its unmet conditions under its role."""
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
            chain :func:`central_quantiles` cannot read (a retained steps, thinning or walkers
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
