"""The ``plant`` command's first stage, ``plant points``: the parameter vectors at which truths will
be planted, chosen by a declared rule and a seed, running nothing (the README's ``plant`` section
states the rule file and the output).

The candidates are the rows of ``scipy.stats.qmc.Sobol(d=n_searched + 1, scramble=True,
rng=seed).random_base2(candidates_log2)``: the searched parameters' unit coordinates in spec order,
then the inert control's. :func:`select_points` walks them in order and accepts one when its
searched coordinates are inside the rule's domain, far enough from the shipped point, far enough
from it in each identifiable coordinate and far enough from every point already accepted; the
first rule that fails names a rejected candidate's reason. A candidate's numerics cell and physical
values come from :func:`mimic_bench.design.proposed_cells`, the mapping the confirmation design
uses, under the design mapping the file records.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

import numpy as np
import scipy
import yaml
from mimic_bench import design
from mimic_bench.calibration_spec import CalibrationSpec, load_calibration_spec
from mimic_bench.yaml_loading import CoreSchemaLoader, SpecError

FORMAT_VERSION = 1
REASONS = ("domain", "shipped", "identifiable", "pair")
"""The reasons a candidate is rejected, in the order they are tested."""

TOP_KEYS = ("identifiable", "points")
OPTIONAL_TOP_KEYS = ("gates",)
POINT_KEYS = ("count", "domain", "min_distance", "numerics", "candidates_log2")
DISTANCE_KEYS = ("shipped", "identifiable", "pair")
FIXED_KEYS = ("parameter", "unit")
MAX_CANDIDATES_LOG2 = 24


class PlantError(ValueError):
    """A planting that cannot be made as asked (a refused input, exit 1); the message names the
    rule key, option or file at fault."""


@dataclass(frozen=True)
class PlantRule:
    """A read rule file (``gates`` is validated by ``plant score``, not here).

    Attributes:
        identifiable: Searched-parameter names whose coordinate must differ from the shipped one.
        count: Points to choose.
        domain: ``(low, high)`` bounding the searched unit coordinates.
        shipped: Least Euclidean distance from the shipped point over the searched coordinates.
        identifiable_distance: Least distance from the shipped value in each identifiable one.
        pair: Least Euclidean distance between two chosen points.
        numerics: The numerics value of each point, in order.
        candidates_log2: The candidates are ``2 ** candidates_log2`` Sobol rows.
        fixed: ``(parameter, unit)`` set on the first point, exempt from ``domain``, or None.
    """

    identifiable: tuple[str, ...]
    count: int
    domain: tuple[float, float]
    shipped: float
    identifiable_distance: float
    pair: float
    numerics: tuple[int, ...]
    candidates_log2: int
    fixed: tuple[str, float] | None


@dataclass(frozen=True)
class Chosen:
    """One accepted candidate.

    Attributes:
        index: Its row in the candidate matrix.
        unit: The searched unit coordinates as tested (the fixed one applied on the first point).
        inert: The inert coordinate.
        distances: ``shipped``, ``identifiable`` ``{name: d}`` and ``pair`` ``{label: d}``.
        rejections: Candidates rejected while seeking it, by reason.
    """

    index: int
    unit: tuple[float, ...]
    inert: float
    distances: dict[str, Any]
    rejections: dict[str, int]


def _number(value: Any, where: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise PlantError(f"{where}: {value!r} is not a finite number")
    return float(value)


def _integer(value: Any, where: str, low: int, high: int | None = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < low:
        raise PlantError(f"{where}: {value!r} is not an integer of at least {low}")
    if high is not None and value > high:
        raise PlantError(f"{where}: {value!r} is above {high}")
    return value


def _keys(mapping: Any, required: Sequence[str], optional: Sequence[str], where: str) -> None:
    if not isinstance(mapping, dict):
        raise PlantError(f"{where}: must be a mapping, not {mapping!r}")
    for key in required:
        if key not in mapping:
            raise PlantError(f"{where}{key}: missing")
    for key in mapping:
        if key not in (*required, *optional):
            raise PlantError(f"{where}{key}: unknown key")


def parse_rule(raw: Any, spec: CalibrationSpec) -> PlantRule:
    """The rule from its loaded YAML, checked against the spec.

    Raises:
        PlantError: On a missing or unknown key, a value of the wrong kind or outside its range, an
            ``identifiable`` or ``fixed`` name that is not a searched parameter, or ``numerics``
            of the wrong length or outside the spec's SubSteps range (none: refused), naming the
            key.
    """
    _keys(raw, TOP_KEYS, OPTIONAL_TOP_KEYS, "")
    names = [parameter.name for parameter in spec.parameters.searched]
    identifiable = raw["identifiable"]
    if not isinstance(identifiable, list):
        raise PlantError(f"identifiable: must be a list, not {identifiable!r}")
    for name in identifiable:
        if name not in names:
            raise PlantError(f"identifiable: {name!r} is not a searched parameter")
    points = raw["points"]
    _keys(points, POINT_KEYS, ("fixed",), "points.")
    count = _integer(points["count"], "points.count", 1)
    domain = points["domain"]
    if not isinstance(domain, list) or len(domain) != 2:
        raise PlantError(f"points.domain: {domain!r} is not [low, high]")
    low, high = (_number(value, "points.domain") for value in domain)
    if not 0.0 <= low < high <= 1.0:
        raise PlantError(f"points.domain: {domain!r} does not satisfy 0 <= low < high <= 1")
    distances = points["min_distance"]
    _keys(distances, DISTANCE_KEYS, (), "points.min_distance.")
    least = {key: _number(distances[key], f"points.min_distance.{key}") for key in DISTANCE_KEYS}
    if min(least.values()) < 0.0:
        raise PlantError("points.min_distance: distances must be non-negative")
    substeps = spec.substeps
    if substeps is None or substeps.range is None:
        raise PlantError(f"points.numerics: {spec.source} has no SubSteps range to draw from")
    numerics = points["numerics"]
    if not isinstance(numerics, list) or len(numerics) != count:
        raise PlantError(f"points.numerics: {numerics!r} is not a list of {count} integers")
    for value in numerics:
        _integer(value, "points.numerics", substeps.range[0], substeps.range[1])
    log2 = _integer(points["candidates_log2"], "points.candidates_log2", 1, MAX_CANDIDATES_LOG2)
    fixed = None
    if "fixed" in points:
        _keys(points["fixed"], FIXED_KEYS, (), "points.fixed.")
        parameter = points["fixed"]["parameter"]
        if parameter not in names:
            raise PlantError(f"points.fixed.parameter: {parameter!r} is not a searched parameter")
        unit = _number(points["fixed"]["unit"], "points.fixed.unit")
        if not 0.0 <= unit <= 1.0:
            raise PlantError(f"points.fixed.unit: {unit!r} is not in [0, 1]")
        fixed = (parameter, unit)
    return PlantRule(
        tuple(identifiable),
        count,
        (low, high),
        least["shipped"],
        least["identifiable"],
        least["pair"],
        tuple(numerics),
        log2,
        fixed,
    )


def load_rule(path: Path, spec: CalibrationSpec) -> tuple[PlantRule, bytes]:
    """The rule file's :func:`parse_rule` and the bytes it was read from.

    Raises:
        PlantError: As :func:`parse_rule`, or if the file is unreadable or not YAML.
    """
    try:
        data = path.read_bytes()
        raw = yaml.load(data.decode("utf-8"), Loader=CoreSchemaLoader)  # a SafeLoader subclass
    except OSError as exc:
        raise PlantError(f"{path}: unreadable ({exc.strerror})") from exc
    except (UnicodeDecodeError, yaml.YAMLError, SpecError) as exc:
        raise PlantError(f"{path}: not readable as YAML ({exc})") from exc
    if not isinstance(raw, dict):
        raise PlantError(f"{path}: the rule must be a mapping, not {raw!r}")
    return parse_rule(raw, spec), data


def shipped_unit(parameter: Any) -> float:
    """A searched parameter's template default as its unit coordinate, linear in its scale."""
    low, high = parameter.range
    value = parameter.default
    if parameter.scale == "log":
        return (math.log10(value) - math.log10(low)) / (math.log10(high) - math.log10(low))
    return (value - low) / (high - low)


def select_points(
    candidates: np.ndarray, names: Sequence[str], shipped: Sequence[float], rule: PlantRule
) -> list[Chosen]:
    """Choose the rule's points from ``candidates``, in order.

    Args:
        candidates: One row per candidate: the searched unit coordinates in ``names`` order, then
            the inert coordinate.
        names: The searched parameters' names.
        shipped: Their shipped unit coordinates.
        rule: The rule.

    Returns:
        ``rule.count`` points. A candidate that would be the first point has the rule's ``fixed``
        coordinate applied before any test, and that coordinate is exempt from the domain.

    Raises:
        PlantError: If the candidates run out first, naming how many points were found.
    """
    low, high = rule.domain
    reference = np.asarray(shipped, dtype=float)
    watched = [names.index(name) for name in rule.identifiable]
    fixed_at = names.index(rule.fixed[0]) if rule.fixed else None
    chosen: list[Chosen] = []
    counts = dict.fromkeys(REASONS, 0)
    for index, row in enumerate(candidates):
        unit = np.array(row[:-1], dtype=float)
        exempt = None
        if not chosen and rule.fixed:
            unit[fixed_at] = rule.fixed[1]
            exempt = fixed_at
        inside = (unit >= low) & (unit <= high)
        if exempt is not None:
            inside[exempt] = True
        if not inside.all():
            counts["domain"] += 1
            continue
        from_shipped = float(np.linalg.norm(unit - reference))
        if from_shipped < rule.shipped:
            counts["shipped"] += 1
            continue
        from_each = {names[i]: abs(float(unit[i] - reference[i])) for i in watched}
        if any(value < rule.identifiable_distance for value in from_each.values()):
            counts["identifiable"] += 1
            continue
        pairs = {
            f"P{number + 1}": float(np.linalg.norm(unit - np.array(point.unit)))
            for number, point in enumerate(chosen)
        }
        if any(value < rule.pair for value in pairs.values()):
            counts["pair"] += 1
        else:
            distances = {"shipped": from_shipped, "identifiable": from_each, "pair": pairs}
            chosen.append(
                Chosen(index, tuple(float(u) for u in unit), float(row[-1]), distances, counts)
            )
            counts = dict.fromkeys(REASONS, 0)
            if len(chosen) == rule.count:
                return chosen
    raise PlantError(
        f"found {len(chosen)} of {rule.count} points in {len(candidates)} candidates "
        "(points.count, points.candidates_log2)"
    )


def _candidates(dimension: int, log2: int, seed: int) -> np.ndarray:
    from scipy.stats import qmc

    return qmc.Sobol(d=dimension, scramble=True, rng=seed).random_base2(log2)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def write_new(path: Path, data: bytes) -> None:
    """Create ``path`` with ``data``, failing if it exists, so two runs never overwrite each other.

    Raises:
        PlantError: If ``path`` exists, naming ``--out``.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with open(path, "xb") as handle:
            handle.write(data)
    except FileExistsError as exc:
        raise PlantError(f"--out: {path} exists") from exc


def _mapping(mapping: int | None) -> int:
    resolved = design.MAPPING_VERSION if mapping is None else mapping
    if isinstance(resolved, bool) or resolved not in design.MAPPINGS:
        raise PlantError(f"--mapping: {resolved!r} is not one of {list(design.MAPPINGS)}")
    return resolved


def points_document(
    spec: CalibrationSpec, rule: PlantRule, seed: int, mapping: int
) -> dict[str, Any]:
    """The ``points.json`` fields computed from a spec, rule and seed, under a design mapping.

    Raises:
        PlantError: If the rule cannot be met, or a point's numerics cell is not its requested
            value.
    """
    searched = spec.parameters.searched
    names = [parameter.name for parameter in searched]
    candidates = _candidates(len(names) + 1, rule.candidates_log2, seed)
    chosen = select_points(candidates, names, [shipped_unit(p) for p in searched], rule)
    low, high = spec.substeps.range
    points, rejections = [], {}
    for number, (point, numerics) in enumerate(zip(chosen, rule.numerics, strict=True)):
        label = f"P{number + 1}"
        drawn = design.substeps_drawn_unit(low, high, numerics, mapping)
        cells = dict(
            design.proposed_cells(spec, [*point.unit, drawn], point.inert, mapping=mapping)
        )
        if cells[design.SUBSTEPS_COLUMN] != numerics:
            raise PlantError(
                f"points.numerics: {label} would run at {cells[design.SUBSTEPS_COLUMN]}, "
                f"not {numerics}"
            )
        inert = spec.inert_control.name
        points.append(
            {
                "label": label,
                "candidate_index": point.index,
                "unit": dict(zip(names, point.unit, strict=True)),
                "physical": {name: cells[name] for name in names},
                "numerics": numerics,
                "u_numerics_drawn": drawn,
                "inert": {"name": inert, "unit": point.inert, "physical": cells[inert]},
                "distances": point.distances,
            }
        )
        rejections[label] = point.rejections
    return {
        "seed": seed,
        "mapping": mapping,
        "sobol": {"dimension": len(names) + 1, "candidates": len(candidates)},
        "libraries": {"numpy": np.__version__, "scipy": scipy.__version__},
        "points": points,
        "rejections": rejections,
    }


def points_command(
    spec_path: Path,
    repo_root: Path,
    rule_path: Path,
    seed: int,
    out: Path,
    mapping: int | None = None,
) -> int:
    """Write ``points.json`` for a spec, rule and seed; the ``plant points`` command.

    Raises:
        PlantError: As :func:`points_document`, :func:`load_rule` and for an existing ``out`` or
            a mapping that is not one of :data:`mimic_bench.design.MAPPINGS`.
        CalibrationSpecError: If the spec cannot be loaded.
        SobolDesignError: If the inert control's name collides with a design column.
    """
    mapping = _mapping(mapping)
    if out.exists():
        raise PlantError(f"--out: {out} exists")
    spec = load_calibration_spec(spec_path, repo_root)
    design.sobol_columns(spec)  # refuses an inert name that collides with a design column
    rule, rule_bytes = load_rule(rule_path, spec)
    try:
        spec_bytes = spec_path.read_bytes()
    except OSError as exc:
        raise PlantError(f"{spec_path}: unreadable ({exc.strerror})") from exc
    document = {
        "format_version": FORMAT_VERSION,
        "spec": {"path": str(spec_path.resolve()), "sha256": _sha256(spec_bytes)},
        "rule": {"path": str(rule_path.resolve()), "sha256": _sha256(rule_bytes)},
        **points_document(spec, rule, seed, mapping),
    }
    write_new(out, (json.dumps(document, indent=2, allow_nan=False) + "\n").encode("utf-8"))
    print(f"plant points: {len(document['points'])} points written to {out}")
    return 0
