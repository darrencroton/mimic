"""Two independent posteriors of one calibration judged together: the rule ``plant score
--independent-region`` takes for its convergence clause, and ``posterior-agree`` prints.

Use is described in ``README.md``, *Commands* (``posterior-agree``, ``plant``), and the record's
fields in ``REFERENCE.md``.

A posterior converges when its retained draws reach the minimum (``settings.min_draws``) and every
sampled coordinate meets the four conditions of :func:`mimic_bench.posterior.shortfalls`: its window
found, its ESS at the target, its retained chain at least ``min_chain_taus`` ``tau`` long and its
split R-hat at most ``rhat_max``. A posterior that misses only the chain length is judged here
against a second, independent posterior of the same calibration. :func:`posterior_agreement` judges
such a pair, the primary and the independent posterior, and passes it when:

- each posterior converged, or its only shortfall is the chain length: every sampled
  coordinate's window found, its ESS at least the posterior's own recorded
  ``settings.ess_target`` and its split R-hat at most its own recorded ``settings.rhat_max``, its
  retained draws at the minimum (``draws_short`` false), and no recorded shortfall of another
  kind than ``chain_length``;
- each sampled coordinate's 5%, 50% and 95% quantiles (:data:`AGREEMENT_QUANTILES`) of the two
  posteriors' stored draws (the retained chain in the sampled unit coordinates, the inert one
  included) differ by at most :data:`AGREEMENT_TOLERANCE`, a fraction of the coordinate's unit
  range (the searched range, linear in log10 of the value for a log-scaled parameter).

The pair must be of one calibration and differ in the region seed: the same spec file, fit
definition, emulator, training data, reducer set and sampled coordinates, the same region ``n``,
``substeps`` and ``inert`` value (:data:`SHARED`), and another region seed. A pair that is not is
refused, naming the field. The judgement's mode is ``converged`` when both posteriors converged
and ``agreement`` otherwise; the quantiles are compared in both modes.

What it shows, and what it does not. The region seed sets the region's sample, from which each
posterior's starts are drawn, so the two chains start apart. The posterior seed sets the
sampler's random streams: they order the starts taken from the region's sample, draw the inert
coordinate's start and drive the moves and the burn-in resets. The two posterior seeds may be
equal, and each record states both seeds. Agreement of the central quantiles
says the 90% central interval and the median are reproduced by an independent chain. It says
little about a region of small mass that both chains visit rarely, such as a far tail: such a
region moves the 5% and 95% quantiles little, so an unconverged chain length there is tolerated,
not repaired. The stored draws may be thinned to every k-th retained step
(``convergence.stored_thinning``); their quantiles estimate the whole retained chain's.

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
    ESS_SHORT,
    LENGTH_SHORT,
    RHAT_SHORT,
    RHAT_UNAVAILABLE,
    WINDOW_SHORT,
)
from mimic_bench.report_inputs import load_inputs
from mimic_bench.store_files import field_at

AGREEMENT_TOLERANCE = 0.02
"""The largest difference allowed between the two posteriors' quantiles of one sampled
coordinate, in its unit coordinate (a fraction of its searched range, linear in log10 of the value
for a log-scaled parameter)."""
AGREEMENT_QUANTILES = (0.05, 0.50, 0.95)
"""The quantiles compared: the 90% central interval's ends and the median."""
TOLERATED = (LENGTH_SHORT,)
"""The one shortfall kind a judged posterior may record."""
CONVERGED, AGREEMENT = "converged", "agreement"
"""The judgement's modes: both posteriors converged (their recorded flags), or at least one did not,
whatever it missed."""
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
REGION_SEED = "region_settings.seed"
"""The field the two posteriors must record differently."""
AGREEMENT_RULE = (
    "each posterior converged, or misses only the chain length (every sampled coordinate's "
    "window found, ESS at least its settings.ess_target, split R-hat at most its "
    "settings.rhat_max, draws_short false, no shortfall but chain_length); the two share the "
    "spec, fit definition, emulator, training, reducer set, sampled coordinates and the region's "
    "n, substeps and inert value, and differ in the region seed; each sampled coordinate's 5%, "
    "50% and 95% quantiles of the two posteriors' stored draws, in unit coordinates, differ by "
    "at most the tolerance"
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

    Each sampled coordinate's ``window_found``, ``ess`` and ``rhat`` are read from
    ``convergence.parameters`` and judged against the posterior's recorded
    ``settings.ess_target`` and ``settings.rhat_max``; ``convergence.draws_short`` must be false
    and every recorded shortfall of kind ``chain_length`` (:data:`TOLERATED`). Each condition
    missed is listed once in ``unmet``: first each coordinate's figures, in the sampled order,
    then the minimum draws, then each recorded shortfall kind but ``chain_length`` that its
    coordinate's figures do not already show (a ``window``, ``ess``, ``rhat`` or
    ``rhat_unavailable`` kind beside the failing figure is listed once, as the figure).

    Returns:
        ``file``, ``converged`` (the recorded flag), the region and posterior seeds, the bounds
        judged by (``ess_target``, ``rhat_max``) and the recorded ``min_draws``, the recorded
        ``shortfall`` (each coordinate's ``name``, ``kinds`` and ``reason``), ``unmet`` (each
        condition missed, as text) and ``rules_met``.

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
    settings = {}
    for key in ("ess_target", "rhat_max"):
        settings[key] = _finite(
            field_at(document, f"settings.{key}", where, error), where, f"settings.{key}", error
        )
    min_draws = _positive_int(
        field_at(document, "settings.min_draws", where, error), where, "settings.min_draws", error
    )
    sampled = list(field_at(document, "sampled", where, error))
    entries = _entries(document, "convergence.parameters", where, error)
    names = []
    for i, entry in enumerate(entries):
        at = f"convergence.parameters[{i}]"
        names.append(_typed_field(entry, at, "name", str, where, error))
    if names != sampled:
        raise error(
            f"{where}: convergence.parameters names {names}, not the sampled coordinates {sampled}"
        )
    target, rhat_max = settings["ess_target"], settings["rhat_max"]
    unmet, shown = [], {name: set() for name in names}
    for i, entry in enumerate(entries):
        at, name = f"convergence.parameters[{i}]", names[i]
        window = _typed_field(entry, at, "window_found", bool, where, error)
        ess = _finite(_field(entry, at, "ess", where, error), where, f"{at}.ess", error)
        rhat = _field(entry, at, "rhat", where, error)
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
    if _typed_field(convergence, "convergence", "draws_short", bool, where, error):
        unmet.append("the retained draws are below the minimum")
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
    converged = _typed_field(convergence, "convergence", "converged", bool, where, error)
    return {
        "file": where,
        "converged": converged,
        "region_seed": field_at(document, REGION_SEED, where, error),
        "posterior_seed": field_at(document, "settings.posterior_seed", where, error),
        "ess_target": target,
        "rhat_max": rhat_max,
        "min_draws": min_draws,
        "shortfall": shortfall,
        "unmet": unmet,
        "rules_met": not unmet,
    }


def central_quantiles(posterior: PosteriorDraws, error: type[ValueError]) -> np.ndarray:
    """The :data:`AGREEMENT_QUANTILES` of each sampled coordinate over every stored draw (all
    steps and walkers), by ``np.quantile`` with ``method="linear"``, shape (sampled coordinates,
    quantiles).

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
    flat = chain.reshape(-1, chain.shape[2])
    return np.quantile(flat, AGREEMENT_QUANTILES, axis=0, method="linear").T


def check_pair(
    primary: PosteriorDraws, independent: PosteriorDraws, error: type[ValueError]
) -> None:
    """Refuse a pair that is not of one calibration (:data:`SHARED`) or shares its region seed.

    Raises:
        error: Naming the independent posterior's file, the field and both values.
    """
    for key, what in (*SHARED, (REGION_SEED, "the region seed")):
        mine = field_at(primary.document, key, primary.where, error)
        theirs = field_at(independent.document, key, independent.where, error)
        if key == REGION_SEED and mine == theirs:
            raise error(
                f"{independent.where}: {key} {theirs!r}, the primary's: an independent posterior "
                f"needs another region seed ({what})"
            )
        if key != REGION_SEED and mine != theirs:
            raise error(
                f"{independent.where}: {key} {theirs!r}, not the primary's {mine!r} ({what}); "
                "the two posteriors must be of one calibration"
            )


def posterior_agreement(
    primary: PosteriorDraws,
    independent: PosteriorDraws,
    error: type[ValueError] = PosteriorAgreementError,
) -> dict[str, Any]:
    """Judge a primary posterior and an independent one by the rule of the module docstring.

    Returns:
        The record: ``rule`` (:data:`AGREEMENT_RULE`), ``mode`` (:data:`CONVERGED` or
        :data:`AGREEMENT`), ``pass``, ``tolerance`` (:data:`AGREEMENT_TOLERANCE`), ``quantiles``,
        ``largest_difference`` (its ``value``, ``coordinate`` and ``quantile``), ``posteriors``
        (``primary`` and ``independent``, each :func:`chain_rules`'s record) and ``coordinates``
        (per sampled coordinate its ``name``, both posteriors' quantiles and its largest
        difference).

    Raises:
        error: As :func:`check_pair`, :func:`chain_rules` and :func:`central_quantiles`.
    """
    check_pair(primary, independent, error)
    judged = {
        "primary": chain_rules(primary, error),
        "independent": chain_rules(independent, error),
    }
    mine, theirs = central_quantiles(primary, error), central_quantiles(independent, error)
    differences = np.abs(mine - theirs)
    d, q = np.unravel_index(int(np.argmax(differences)), differences.shape)
    largest = float(differences[d, q])
    names = list(primary.document["sampled"])
    both = all(side["converged"] for side in judged.values())
    rules = all(side["rules_met"] for side in judged.values())
    return {
        "rule": AGREEMENT_RULE,
        "mode": CONVERGED if both else AGREEMENT,
        "pass": rules and largest <= AGREEMENT_TOLERANCE,
        "tolerance": AGREEMENT_TOLERANCE,
        "quantiles": list(AGREEMENT_QUANTILES),
        "largest_difference": {
            "value": largest,
            "coordinate": names[d],
            "quantile": AGREEMENT_QUANTILES[q],
        },
        "posteriors": judged,
        "coordinates": [
            {
                "name": name,
                "primary": [float(v) for v in mine[i]],
                "independent": [float(v) for v in theirs[i]],
                "largest_difference": float(differences[i].max()),
            }
            for i, name in enumerate(names)
        ],
    }


def verdict_line(record: Mapping[str, Any]) -> str:
    """The judgement in one line: ``PASS`` or ``FAIL``, the mode, the largest quantile
    difference against the tolerance, and each posterior's shortfalls, then its unmet conditions
    under its role (``primary unmet: ...``, ``independent unmet: ...``)."""
    largest = record["largest_difference"]
    parts = [
        f"mode {record['mode']}",
        f"largest quantile difference {largest['value']:.4f} ({largest['coordinate']}, "
        f"{largest['quantile']:g} quantile), tolerance {record['tolerance']:g}",
    ]
    for role, side in record["posteriors"].items():
        short = ", ".join(f"{e['name']} {'+'.join(e['kinds'])}" for e in side["shortfall"])
        parts.append(f"{role}: {'converged' if side['converged'] else 'short ' + short}")
        if side["unmet"]:
            parts.append(f"{role} unmet: {', '.join(side['unmet'])}")
    return f"{'PASS' if record['pass'] else 'FAIL'} ({'; '.join(parts)})"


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
