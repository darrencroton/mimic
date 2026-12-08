"""The ``plant`` command's stages: ``plant points`` chooses, by a declared rule and a seed, the
parameter vectors at which truths will be planted and runs nothing; ``plant build`` makes the
planted spec, fit and truth for one of them; ``plant score`` states whether the instrument recovered
the planted truth. Usage, the rule file, the outputs and exit statuses: ``README.md``, *Commands*.

The candidates are the rows of ``scipy.stats.qmc.Sobol(d=n_searched + 1, scramble=True,
rng=seed).random_base2(candidates_log2)``: the searched parameters' unit coordinates in spec order,
then the inert control's. :func:`select_points` walks them in order and accepts one that passes the
rule's tests; the first test that fails names a rejected candidate's reason. A candidate's numerics
cell (when the spec has a SubSteps range) and physical values come from
:func:`mimic_bench.design.proposed_cells`, under the design mapping the points file records.

:func:`build_command` stores the chosen point as a one-row proposed set in a planted store (so the
ordinary ``run`` runs it) and, once that run is stored, writes the planted spec, fit and truth
(:func:`planted_documents`), then prints the commands that follow (:func:`following_commands`). The
planted spec keeps the real spec's reducer-set identity, so the calibration's emulators train on the
same reduction the planted run has; :func:`check_planted` proves that, and that each masked column
carries the run's value and the real fit's sigma, of what was written.

:func:`score_command` reads the stored outputs of a planted calibration once, through
:func:`mimic_bench.report.load_inputs`, and judges them by the rule file the points file records.
The gates (:func:`recovery_gate`, :func:`inert_gate`, :func:`agreement_gate`, joined by
:func:`score_gates`) are pure functions of the loaded records, so they run on stored JSON with no
spec or fit loaded; the one value they take from outside the records is the planted vector's
second-largest implausibility, which the command computes from the region's emulator and its
training data.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import re
import shlex
import shutil
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Mapping, NamedTuple, Sequence

import numpy as np
import scipy
import yaml
from mimic_bench import design
from mimic_bench.calibration_spec import CalibrationSpec, load_calibration_spec
from mimic_bench.component_contracts import target_columns
from mimic_bench.fit_definition import FitDefinition, load_fit_definition
from mimic_bench.multi_emulator import load_emulator
from mimic_bench.posterior import (
    AGREE,
    INSIDE,
    PosteriorError,
    TruthCheck,
    check_truth,
    default_split_bounds,
    read_truth,
)
from mimic_bench.reduction import model_edges, reducer_set_identity
from mimic_bench.region import emulator_training, implausibility
from mimic_bench.report import ReportError, load_inputs
from mimic_bench.statistics import load_mimic_helpers
from mimic_bench.store import RECORD, VERIFIED, read_record
from mimic_bench.store_designs import store_proposed_set
from mimic_bench.store_files import RUNS, StoreLock
from mimic_bench.training import (
    NO_RUN,
    RunColumns,
    TrainingError,
    run_columns,
    training_data,
)
from mimic_bench.yaml_loading import CoreSchemaLoader, SpecError

FORMAT_VERSION = 1
REASONS = ("domain", "shipped", "identifiable", "pair")
"""The reasons a candidate is rejected, in the order they are tested."""

TOP_KEYS = ("identifiable", "points")
OPTIONAL_TOP_KEYS = ("gates",)
POINT_KEYS = ("count", "domain", "min_distance", "candidates_log2")
"""The ``points`` keys every rule has; ``numerics`` is required exactly when the spec has a SubSteps
range, and ``fixed`` is optional."""
DISTANCE_KEYS = ("shipped", "identifiable", "pair")
FIXED_KEYS = ("parameter", "unit")
MAX_CANDIDATES_LOG2 = 24


class PlantError(ValueError):
    """A planting that cannot be made as asked (a refused input, exit 1); the message names the
    rule key, option or file at fault."""


@dataclass(frozen=True)
class PlantRule:
    """A read rule file (``gates`` is kept as read and validated by :func:`parse_gates`).

    Attributes:
        shipped: Least Euclidean distance from the shipped point over the searched coordinates.
        identifiable_distance: Least distance from the shipped value in each identifiable one.
        numerics: SubSteps of each point; empty when the spec has no SubSteps range.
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
    gates: Any = None


@dataclass(frozen=True)
class Chosen:
    """One accepted candidate.

    Attributes:
        distances: ``shipped``, ``identifiable`` ``{name: d}`` and ``pair`` ``{label: d}``.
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


def substeps_range(spec: CalibrationSpec) -> tuple[int, int] | None:
    """The spec's SubSteps range, or None when SubSteps is fixed or the spec declares none (a
    point then has no numerics coordinate)."""
    return None if spec.substeps is None else spec.substeps.range


def parse_rule(raw: Any, spec: CalibrationSpec) -> PlantRule:
    """The rule from its loaded YAML, checked against the spec: ``points.numerics`` is required
    when the spec has a SubSteps range and refused when it has none.

    Raises:
        PlantError: Naming the key, for any key or value the rule file's checks refuse.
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
    window = substeps_range(spec)
    required = (*POINT_KEYS, *(() if window is None else ("numerics",)))
    _keys(points, required, ("fixed", "numerics"), "points.")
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
    numerics: list[int] = []
    if window is not None:
        numerics = points["numerics"]
        if not isinstance(numerics, list) or len(numerics) != count:
            raise PlantError(f"points.numerics: {numerics!r} is not a list of {count} integers")
        for value in numerics:
            _integer(value, "points.numerics", *window)
    elif "numerics" in points:
        raise PlantError(f"points.numerics: {spec.source} has no SubSteps range to draw from")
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
        raw.get("gates"),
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


def points_document(
    spec: CalibrationSpec, rule: PlantRule, seed: int, mapping: int
) -> dict[str, Any]:
    """The ``points.json`` fields computed from a spec, rule and seed, under a design mapping.

    A point has ``numerics`` and ``u_numerics_drawn`` only when the spec has a SubSteps range.

    Raises:
        PlantError: If the rule cannot be met, a point's numerics cell is not its requested value,
            or a point's physical value lies outside its range (as ``plant build`` would refuse
            it, after the point's run).
    """
    searched = spec.parameters.searched
    names = [parameter.name for parameter in searched]
    candidates = _candidates(len(names) + 1, rule.candidates_log2, seed)
    chosen = select_points(candidates, names, [shipped_unit(p) for p in searched], rule)
    window = substeps_range(spec)
    inert = spec.inert_control.name
    points, rejections = [], {}
    for number, point in enumerate(chosen):
        label = f"P{number + 1}"
        units, extra = list(point.unit), {}
        if window is not None:
            numerics = rule.numerics[number]
            drawn = design.substeps_drawn_unit(*window, numerics, mapping)
            units.append(drawn)
            extra = {"numerics": numerics, "u_numerics_drawn": drawn}
        cells = dict(design.proposed_cells(spec, units, point.inert, mapping=mapping))
        if window is not None and cells[design.SUBSTEPS_COLUMN] != numerics:
            raise PlantError(
                f"points.numerics: {label} would run at {cells[design.SUBSTEPS_COLUMN]}, "
                f"not {numerics}"
            )
        physical = {name: cells[name] for name in names}
        try:
            check_truth({**physical, inert: cells[inert]}, searched, spec.inert_control)
        except PosteriorError as exc:
            raise PlantError(f"{label}: {exc} (points.domain, points.fixed)") from exc
        points.append(
            {
                "label": label,
                "candidate_index": point.index,
                "unit": dict(zip(names, point.unit, strict=True)),
                "physical": physical,
                **extra,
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
) -> int:
    """``plant points``: write ``points.json`` under the current design mapping (no timestamps, so
    one seed gives the same bytes).

    Raises:
        PlantError: As :func:`points_document` and :func:`load_rule`, and for an existing ``out``.
        CalibrationSpecError: If the spec cannot be loaded.
        SobolDesignError: If the inert control's name collides with a design column.
    """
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
        **points_document(spec, rule, seed, design.MAPPING_VERSION),
    }
    write_new(out, (json.dumps(document, indent=2, allow_nan=False) + "\n").encode("utf-8"))
    print(f"plant points: {len(document['points'])} points written to {out}")
    return 0


POINT_LABEL = re.compile(r"P([0-9]+)")
BUILD_FILES = ("spec.yaml", "fit.yaml", "truth.yaml")
"""What ``plant build`` writes into ``--out``, in the order :func:`planted_documents` returns."""
MASK_ATTRIBUTES = {"columns": "label", "centres": "centre", "snapshots": "snapshot"}
"""The attribute of a target column by which each form of a fit's ``mask`` names it."""


@dataclass(frozen=True)
class PlantedPoint:
    """One point of a points file, rebuilt under the design mapping the file records.

    Attributes:
        number: The point label's number ``N``; the point is stored as set ``plant-p<N>``.
        rule: The path of the rule file the points file records.
    """

    number: int
    mapping: int
    cells: tuple[tuple[str, float | int], ...]
    truth: dict[str, float]
    source_sha256: str
    rule: str

    @property
    def set_name(self) -> str:
        return f"plant-p{self.number}"

    @property
    def substeps(self) -> int | None:
        """The SubSteps the point's run uses, or None when the spec gives it no cell."""
        return dict(self.cells).get(design.SUBSTEPS_COLUMN)


class PointsFile(NamedTuple):
    """What the stages read of a points file: the point's mapping, the file's SHA-256 and the spec
    and rule it records (the rule's path and SHA-256)."""

    point: dict[str, Any]
    mapping: Any
    sha256: str
    spec_sha256: str
    rule_path: str
    rule_sha256: str


def _read_points(points_path: Path, label: str) -> PointsFile:
    """The point ``label`` of a points file, with what the file records.

    Raises:
        PlantError: If ``label`` is not a point label or not a point of the file, or the file is
            unreadable or not a points file.
    """
    if POINT_LABEL.fullmatch(label) is None:
        raise PlantError(f"--point: {label!r} is not a point label (P1, P2, ...)")
    try:
        data = points_path.read_bytes()
    except OSError as exc:
        raise PlantError(f"{exc.filename}: unreadable ({exc.strerror})") from exc
    try:
        document = json.loads(data.decode("utf-8"))
        point = next((p for p in document["points"] if p["label"] == label), None)
        found = (document["mapping"], _sha256(data), document["spec"]["sha256"])
        rule = (document["rule"]["path"], document["rule"]["sha256"])
    except (UnicodeDecodeError, ValueError, KeyError, TypeError) as exc:
        raise PlantError(f"--points: {points_path}: not a points file ({exc!r})") from exc
    if point is None:
        raise PlantError(f"--point: {label} is not a point of {points_path}")
    return PointsFile(point, *found, *rule)


def read_point(
    points_path: Path, spec_path: Path, spec: CalibrationSpec, label: str
) -> PlantedPoint:
    """The point ``label`` of a points file, rebuilt under the design mapping the file records.

    Raises:
        PlantError: If ``label`` is not a point of the file, the file is unreadable, not a points
            file or written for another spec, or the recorded mapping does not give the point's
            physical values, inert value and numerics bit for bit.
    """
    found = _read_points(points_path, label)
    point, mapping = found.point, found.mapping
    try:
        spec_sha256 = _sha256(spec_path.read_bytes())
    except OSError as exc:
        raise PlantError(f"{exc.filename}: unreadable ({exc.strerror})") from exc
    if found.spec_sha256 != spec_sha256:
        raise PlantError(f"--points: {points_path} was written for another spec (spec.sha256)")
    if mapping is None:  # resolve_mapping would take the current one
        raise PlantError(f"--points: {points_path}: mapping is null")
    names = [parameter.name for parameter in spec.parameters.searched]
    where = f"--points: {label}"
    try:
        unit, inert, physical = point["unit"], point["inert"], point["physical"]
    except KeyError as exc:
        raise PlantError(f"{where}.{exc.args[0]}: missing") from exc
    for field, value in (("unit", unit), ("inert", inert), ("physical", physical)):
        if not isinstance(value, dict):
            raise PlantError(f"{where}.{field}: must be a mapping, not {value!r}")
    missing = [f"unit.{name}" for name in names if name not in unit]
    missing += [f"inert.{key}" for key in ("unit", "physical") if key not in inert]
    if missing:
        raise PlantError(f"{where}.{missing[0]}: missing")
    units = [_number(unit[name], f"{where}.unit.{name}") for name in names]
    numerics = point.get("numerics")
    if substeps_range(spec) is not None:
        units.append(_number(point.get("u_numerics_drawn"), f"{where}.u_numerics_drawn"))
    inert_unit = _number(inert["unit"], f"{where}.inert.unit")
    cells = design.proposed_cells(spec, units, inert_unit, mapping=design.resolve_mapping(mapping))
    values, inert_name = dict(cells), spec.inert_control.name
    truth = {name: values[name] for name in [*names, inert_name]}
    if truth != {**physical, inert_name: inert["physical"]} or (
        numerics is not None and values[design.SUBSTEPS_COLUMN] != numerics
    ):
        raise PlantError(
            f"--points: the recorded values of {label} are not what design mapping {mapping} "
            "gives (physical, inert.physical, numerics)"
        )
    return PlantedPoint(int(label[1:]), mapping, cells, truth, found.sha256, found.rule_path)


def planted_documents(
    spec: CalibrationSpec,
    fit: FitDefinition,
    raw_spec: Mapping[str, Any],
    raw_fit: Mapping[str, Any],
    run: RunColumns,
    point: PlantedPoint,
    planted_store: Path,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, float]]:
    """The planted spec, fit and truth documents, from the real spec and fit (loaded, and as
    their files' mappings) and the planted run's columns.

    Each fitted statistic of the spec gets the planted run as its target (``model_run``) and, with
    bins, its model-space edges under ``bins.edges``; ``store`` is the calibration store in effect.
    The fit's name gains ``-planted-p<N>``; each statistic gets ``sigma_disc`` 0, the real fit's
    sigma of each masked column (``column_sigmas``, by the planted column's label) and a mask
    naming the same columns by position, in the form the real mask has.

    Raises:
        PlantError: If a statistic with bins does not declare its edges under ``bins.edges``, or a
            masked column has no value in the planted run, naming the statistic.
    """
    spec_document, fit_document = copy.deepcopy(dict(raw_spec)), copy.deepcopy(dict(raw_fit))
    spec_document["store"] = str(spec.store)
    fit_document["name"] = f"{raw_fit['name']}-planted-p{point.number}"
    declared = {entry["name"]: entry for entry in spec_document["statistics"]}
    by_name = {statistic.name: statistic for statistic in spec.statistics}
    for fitted, entry in zip(fit.statistics, fit_document["statistics"], strict=True):
        name, statistic = fitted.name, by_name[fitted.name]
        declared[name]["target"] = {
            "kind": "model_run",
            "run": run.key,
            "store": str(planted_store),
        }
        planted = statistic
        if statistic.needs.layout == "bins":
            bins = declared[name].get("bins")
            if not isinstance(bins, dict) or "edges" not in bins:
                raise PlantError(f"statistic {name!r}: its edges are not under bins.edges")
            edges = model_edges(spec, statistic)
            declared[name]["bins"] = {**bins, "edges": list(edges)}  # bins may be shared (anchor)
            planted = replace(statistic, edges=edges)
        labels = [column.label for column in target_columns(statistic)]
        positions = [labels.index(label) for label in fitted.mask]
        chosen = [target_columns(planted)[position] for position in positions]
        empty = [
            c.label
            for c, i in zip(chosen, positions, strict=True)
            if not math.isfinite(_y(run, name, i))
        ]
        if empty:
            raise PlantError(f"statistic {name!r}: the planted run has no value for {empty}")
        entry["sigma_disc"] = 0
        entry["error_model"] = {
            "kind": "column_sigmas",
            "sigmas": {
                c.label: float(o.sigma) for c, o in zip(chosen, fitted.observed, strict=True)
            },
            "label": f"the sigmas of fit {raw_fit['name']}",
        }
        form = next(key for key in entry["mask"] if key in MASK_ATTRIBUTES)
        entry["mask"] = {form: [getattr(c, MASK_ATTRIBUTES[form]) for c in chosen]}
    return spec_document, fit_document, dict(point.truth)


def _y(run: RunColumns, statistic: str, position: int) -> float:
    return run.statistics[statistic][position].y


def check_planted(
    fit: FitDefinition,
    planted_spec: CalibrationSpec,
    planted_fit: FitDefinition,
    run: RunColumns,
    point: PlantedPoint,
    truth_path: Path,
) -> None:
    """Check the written planted calibration, as loaded, against the real ``fit`` and the planted
    ``run``.

    Raises:
        PlantError: If the planted spec's reducer-set identity is not the run's, a statistic masks
            another number of columns than the real fit, a masked column's value is not the run's
            or its sigma not the real fit's (exactly), a ``sigma_disc`` is not 0, or the truth
            does not read back as the point's values.
    """
    identity = reducer_set_identity(planted_spec, load_mimic_helpers(planted_spec.repo_root))
    if identity != run.reducer_set_identity:
        raise PlantError(
            f"the planted spec's reducer-set identity {identity} is not the run's "
            f"{run.reducer_set_identity}"
        )
    for real, planted in zip(fit.statistics, planted_fit.statistics, strict=True):
        name = real.name
        if len(planted.mask) != len(real.mask):
            raise PlantError(
                f"statistic {name!r}: {len(planted.mask)} masked columns, not {len(real.mask)}"
            )
        statistic = next(s for s in planted_spec.statistics if s.name == name)
        labels = [column.label for column in target_columns(statistic)]
        for label, observed, wanted in zip(
            planted.mask, planted.observed, real.observed, strict=True
        ):
            value = _y(run, name, labels.index(label))
            if observed.value != value or observed.sigma != wanted.sigma:
                raise PlantError(
                    f"statistic {name!r} column {label!r}: observed {observed.value!r} (sigma "
                    f"{observed.sigma!r}), not the run's {value!r} (real fit: {wanted.sigma!r})"
                )
        if planted.sigma_disc != 0:
            raise PlantError(f"statistic {name!r}: sigma_disc is {planted.sigma_disc!r}, not 0")
    values, _ = read_truth(truth_path, planted_spec.parameters.searched, planted_spec.inert_control)
    if values != point.truth:
        raise PlantError(f"{truth_path}: reads back as {values}, not the point's {point.truth}")


def _split_existing(path: Path) -> tuple[Path, list[str]]:
    """The deepest existing ancestor of ``path`` (or itself) and the names below it."""
    names: list[str] = []
    while not path.exists():
        names.insert(0, path.name)
        path = path.parent
    return path, names


def _is_or_inside(path: Path, directory: Path) -> bool:
    """Whether ``path`` is ``directory`` or inside it, as directories: the deepest existing
    ancestor of each is compared by filesystem identity (case variants, firmlinks) and, when
    ``directory`` does not exist yet, the names below its ancestor are compared case-insensitively,
    so a spelling that may later be the same directory is refused."""
    anchor, rest = _split_existing(directory.resolve())
    base, tail = _split_existing(path.resolve())
    for candidate in (base, *base.parents):
        if os.path.samefile(candidate, anchor):
            names = [*base.relative_to(candidate).parts, *tail]
            return [n.casefold() for n in names[: len(rest)]] == [n.casefold() for n in rest]
    return False


def _write_build(
    fit: FitDefinition,
    repo_root: Path,
    documents: tuple[Mapping[str, Any], ...],
    run: RunColumns,
    point: PlantedPoint,
    out: Path,
) -> str:
    """Write ``documents`` as :data:`BUILD_FILES` beside ``out``, load and check them
    (:func:`check_planted`) and rename the directory to ``out``, so a failure leaves nothing.
    Returns the planted fit's identity."""
    staging = out.with_name(f".{out.name}.partial")
    try:
        staging.mkdir(parents=True)
    except FileExistsError as exc:
        raise PlantError(f"--out: {staging} exists (an interrupted build)") from exc
    try:
        for name, document in zip(BUILD_FILES, documents, strict=True):
            data = yaml.safe_dump(document, sort_keys=False)  # floats by repr: read back exactly
            (staging / name).write_text(data, encoding="utf-8")
        planted_spec = load_calibration_spec(staging / "spec.yaml", repo_root)
        planted_fit = load_fit_definition(staging / "fit.yaml", planted_spec)
        check_planted(fit, planted_spec, planted_fit, run, point, staging / "truth.yaml")
        staging.rename(out)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return planted_fit.identity


def following_commands(out: Path, points_path: Path, point: PlantedPoint) -> list[str]:
    """The commands that follow a built point, as shell lines: the planted spec, fit and truth,
    the points file and rule, and the point's SubSteps (``region`` and ``sensitivity`` default to
    the template's, and ``plant score`` refuses a planted run at another value) filled in; what an
    earlier command prints (the training sets, the emulator, the region, the benchmark and the
    sensitivity file, the output) stays a ``<placeholder>``."""
    spec, fit, truth = (shlex.quote(str(out / name)) for name in BUILD_FILES)
    steps = "" if point.substeps is None else f" --substeps {point.substeps}"
    emulator = " --emulator <emulator>"
    lines = [
        f"emulate --spec {spec} --train <sets>",
        f"region --spec {spec} --fit {fit}{emulator} --posterior --truth {truth}{steps}",
        f"sensitivity --spec {spec}{emulator}{steps}",
        f"benchmark --spec {spec} --fit {fit}{emulator} --region <region>",
        f"plant score --spec {spec} --fit {fit} --truth {truth} --region <region> "
        f"--benchmark <benchmark.json> --sensitivity <sensitivity.json> "
        f"--points {shlex.quote(str(points_path))} --point P{point.number} "
        f"--rule {shlex.quote(point.rule)} --out <plant-score.json>",
    ]
    return [f"mimic-bench.py {line}" for line in lines]


def build_command(
    spec_path: Path,
    repo_root: Path,
    fit_path: Path,
    points_path: Path,
    label: str,
    planted_store: Path,
    out: Path,
) -> int:
    """``plant build``: store a point as proposed set ``plant-p<N>`` in a planted store and, once
    its run is stored, write the planted spec, fit and truth into ``out``.

    Without that run it prints the ``run`` command and writes nothing more; with it, it prints
    the commands that follow (:func:`following_commands`).

    Raises:
        PlantError: As :func:`read_point`, :func:`planted_documents` and :func:`check_planted`,
            and, before anything is stored, for a planted store or ``out`` that is or lies inside a
            calibration store (compared as directories), a planted store at or inside ``out`` or an
            existing ``out``.
        CalibrationSpecError: If the spec cannot be loaded.
        FitDefinitionError: If the fit cannot be loaded.
        SobolDesignError: If a different proposed set is stored under the name.
        TrainingError: If the row's run exists and cannot be used (not verified, no reduction
            under the reducer set, several runs).
        StoreLockedError: If the planted store is locked.
    """
    spec = load_calibration_spec(spec_path, repo_root)
    fit = load_fit_definition(fit_path, spec)
    point = read_point(points_path, spec_path, spec, label)
    raw_spec, raw_fit = (
        yaml.load(path.read_text(encoding="utf-8"), Loader=CoreSchemaLoader)
        for path in (spec_path, fit_path)
    )
    declared = Path(raw_spec["store"])  # the spec's own store, and spec.store after an override
    stores = [spec.store, declared if declared.is_absolute() else spec_path.parent / declared]
    if any(_is_or_inside(planted_store, store) for store in stores):
        raise PlantError(f"--planted-store: {planted_store} is a calibration store or inside one")
    if any(_is_or_inside(out, store) for store in stores):
        raise PlantError(f"--out: {out} is a calibration store or inside one")
    if _is_or_inside(planted_store, out):
        raise PlantError(f"--planted-store: {planted_store} is --out or inside it")
    planted_store, out = planted_store.resolve(), out.resolve()
    if out.exists():
        raise PlantError(f"--out: {out} exists")
    planted = replace(spec, store=planted_store)
    row = design.SobolRow(f"{point.set_name}-0000", point.cells, 0)
    columns = tuple(design.sobol_columns(spec))
    one = design.with_keep(design.SobolDesign(point.set_name, columns, (row,), point.mapping), 1)
    provenance = {"source": str(points_path.resolve()), "sha256": point.source_sha256}
    store_proposed_set(planted, point.set_name, one, {**provenance, "point": label}, print)
    with StoreLock(planted_store):
        try:
            data = training_data(planted, planted_store, [point.set_name])
        except TrainingError as exc:
            if NO_RUN not in str(exc):
                raise
            command = ["mimic-bench.py", "--store", str(planted_store), "run"]
            command += ["--spec", str(spec_path), "--set", point.set_name]
            print(f"plant build: run the point, then build again: {shlex.join(command)}")
            return 0
        names = [statistic.name for statistic in fit.statistics]
        run = run_columns(
            spec, planted_store, data.runs[0].key, names, reducer_identity=data.reducer_set_identity
        )
        documents = planted_documents(spec, fit, raw_spec, raw_fit, run, point, planted_store)
        identity = _write_build(fit, repo_root, documents, run, point, out)
    print(f"plant build: planted run {run.key}, planted fit {identity}, written to {out}")
    print("then, with each <placeholder> what the command before it printed:")
    print("\n".join(f"  {line}" for line in following_commands(out, points_path.resolve(), point)))
    return 0


SCORE_FORMAT_VERSION = 1
GATE_GROUPS = {
    "recovery": ("chi2_per_bin", "sigma"),
    "inert": ("total_index", "unconstrained_width"),
    "agreement": ("score_margin", "score_fraction"),
}
"""The rule's ``gates`` keys that hold a mapping, with that mapping's keys; ``width_bound`` is the
one number beside them."""
OPTIONAL_GATE_KEYS = {"recovery": ("containment_level",)}
"""The gate keys that may be left out, by group."""
CONTAINMENT_LEVEL = 0.90
"""The level at which containment is judged when the rule gives none."""
CONTAINED = {"placed": INSIDE, "split_half": AGREE}
"""A truth's posterior placement that counts as recovered."""
NOT_RECORDED = "not recorded"


@dataclass(frozen=True)
class Gates:
    """The rule's ``gates``: the tolerances ``plant score`` judges by (none is built in).

    Attributes:
        width_bound: The largest 90% width of an identifiable parameter, as a fraction of its
            searched range.
        score_margin, score_fraction: The best scores' spread may be at most
            ``score_margin + score_fraction x`` the lowest.
        containment_level: The central level (one of the posterior's recorded levels) in which
            each searched parameter's truth must lie.
    """

    width_bound: float
    chi2_per_bin: float
    sigma: float
    total_index: float
    unconstrained_width: float
    score_margin: float
    score_fraction: float
    containment_level: float = CONTAINMENT_LEVEL


def parse_gates(raw: Any) -> Gates:
    """The rule's ``gates`` mapping, every key required but ``gates.recovery.containment_level``
    (:data:`CONTAINMENT_LEVEL` when absent).

    Raises:
        PlantError: If it is absent, a key is missing or unknown, or a value is not a finite
            non-negative number (the level: in (0, 1)), naming the key.
    """
    if raw is None:
        raise PlantError("gates: missing (plant score reads its tolerances there)")
    _keys(raw, ("width_bound", *GATE_GROUPS), (), "gates.")
    values = {"width_bound": _number(raw["width_bound"], "gates.width_bound")}
    for group, keys in GATE_GROUPS.items():
        optional = OPTIONAL_GATE_KEYS.get(group, ())
        _keys(raw[group], keys, optional, f"gates.{group}.")
        for key in (*keys, *(k for k in optional if k in raw[group])):
            values[key] = _number(raw[group][key], f"gates.{group}.{key}")
    negative = [key for key, value in values.items() if value < 0.0]
    if negative:
        raise PlantError(f"gates: {negative[0]} must be non-negative")
    if not 0.0 < values.get("containment_level", CONTAINMENT_LEVEL) < 1.0:
        raise PlantError("gates.recovery.containment_level: must be in (0, 1)")
    return Gates(**values)


def _clause(value: Any, threshold: Any, passed: bool, **information: Any) -> dict[str, Any]:
    return {"value": value, "threshold": threshold, "pass": bool(passed), **information}


PER_PARAMETER = {"recovery": ("width", "containment"), "agreement": ("parameters",)}
"""Each gate's clauses that are a mapping of clauses by parameter name; every other clause of a
gate is one clause."""


def _gate(name: str, clauses: Mapping[str, Any], not_tested: Sequence[str] = ()) -> dict[str, Any]:
    """Gate ``name`` of named clauses (:data:`PER_PARAMETER` says which are by parameter); it
    passes when every clause does. ``not_tested`` says what the gate could not judge: its
    clauses that judge nothing do not fail it, and are named here."""
    grouped = PER_PARAMETER.get(name, ())
    flags = [
        clause["pass"]
        for key, entry in clauses.items()
        for clause in (entry.values() if key in grouped else [entry])
    ]
    return {"pass": all(flags), "not_tested": list(not_tested), "clauses": dict(clauses)}


def _width_90(entry: Mapping[str, Any]) -> float:
    for interval in entry["intervals"]:
        if math.isclose(interval["level"], 0.90, abs_tol=1e-12):
            return float(interval["width_fraction_of_searched_range"])
    raise PlantError(f"posterior summary {entry['name']}: no 90% interval")


def _finite(value: Any, field: str) -> float:
    """A stored benchmark number, which must be finite (a non-finite one is stored as null).

    Raises:
        PlantError: Otherwise, naming ``--benchmark`` and the field.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise PlantError(f"--benchmark: {field}: {value!r} is not a finite number")
    return float(value)


def _rows(posterior: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    return {entry["name"]: entry for entry in posterior["summary"]["parameters"]}


def convergence_clause(convergence: Mapping[str, Any]) -> dict[str, Any]:
    """The posterior's recorded ``converged`` flag.

    Raises:
        PlantError: If the posterior records no ``estimator``: it was written before the estimator
            was corrected, and its flag does not say what a convergence claim needs.
    """
    if "estimator" not in convergence:
        raise PlantError(
            "--region: the posterior records no convergence estimator (it predates the corrected "
            "estimator); rerun region --posterior"
        )
    converged = convergence["converged"] is True
    return _clause(converged, True, converged)


def contained(truth: Mapping[str, Any], level: float) -> dict[str, Any]:
    """Whether a truth's recorded CDF values lie in the central ``level`` interval: ``placed`` is
    the whole chain's placement and ``split_half`` whether the chain's two halves place it alike
    (compare with :data:`CONTAINED`). The bounds are returned with them."""
    bounds = default_split_bounds([level])
    check = TruthCheck(
        truth["physical"],
        truth["unit"],
        truth["q"],
        truth["q_first_half"],
        truth["q_second_half"],
        bounds,
    )
    return {"placed": check.place(check.q), "split_half": check.verdict, "bounds": list(bounds)}


def recovery_gate(
    posterior: Mapping[str, Any],
    benchmark: Mapping[str, Any],
    gates: Gates,
    identifiable: Sequence[str],
    cut: float,
    second_largest: float,
) -> dict[str, Any]:
    """Gate ``recovery``: the planted vector is non-implausible (``second_largest`` below the
    ``cut``), each identifiable parameter's 90% width is at most ``width_bound``, the truth of
    every searched parameter, constrained or not, is :data:`CONTAINED` in the central
    ``containment_level`` interval, the posterior converged (its recorded flag), and the best
    run's score per masked column is at most ``chi2_per_bin`` with no column's standardised
    residual above ``sigma`` in magnitude.

    Raises:
        PlantError: If ``identifiable`` is empty, ``containment_level`` is not one of the
            posterior's recorded levels, or the best run's score or a masked column's residual is
            not a finite number (``benchmark_base.number`` writes a non-finite one as null),
            naming ``--benchmark``.
    """
    if not identifiable:
        raise PlantError("identifiable: no parameter, so the recovery gate would judge no width")
    levels = posterior["levels"]
    level = gates.containment_level
    if not any(math.isclose(recorded, level, abs_tol=1e-12) for recorded in levels):
        raise PlantError(
            f"gates.recovery.containment_level: {level} is not a level the posterior records "
            f"({levels})"
        )
    rows = _rows(posterior)
    widths = {}
    for name in identifiable:
        width = _width_90(rows[name])
        widths[name] = _clause(width, gates.width_bound, width <= gates.width_bound)
    held = {}
    for name, entry in rows.items():
        if not entry["inert"]:
            found = contained(entry["truth"], level)
            placed = {key: found[key] for key in CONTAINED}
            held[name] = _clause(
                placed, CONTAINED, placed == CONTAINED, q=entry["truth"]["q"],
                bounds=found["bounds"], level=level,
            )  # fmt: skip
    best = benchmark["best"]
    score = _finite(best["score"], "best.score")
    if best["score_breakdown"] is None:
        raise PlantError("--benchmark: best.score_breakdown: null (no scored best run)")
    columns = best["score_breakdown"]["columns"]
    per_bin = score / len(columns)
    magnitude, column = max(
        (
            abs(_finite(c["residual"], f"best.score_breakdown.columns.{i}.residual")),
            [c["statistic"], c["label"]],
        )
        for i, c in enumerate(columns)
    )
    residual = _clause(magnitude, gates.sigma, magnitude <= gates.sigma, column=column)
    return _gate(
        "recovery",
        {
            "implausibility": _clause(second_largest, cut, second_largest < cut),
            "width": widths,
            "containment": held,
            "convergence": convergence_clause(posterior["convergence"]),
            "chi2_per_bin": _clause(
                per_bin, gates.chi2_per_bin, per_bin <= gates.chi2_per_bin, columns=len(columns)
            ),
            "residual": residual,
        },
    )


def inert_gate(
    posterior: Mapping[str, Any], sensitivity: Mapping[str, Any], gates: Gates
) -> dict[str, Any]:
    """Gate ``inert``: the inert coordinate's total index is below ``total_index`` in every
    supported column of the sensitivity analysis (its largest is the value; none fails), and its
    posterior 90% width exceeds ``unconstrained_width``."""
    inert = posterior["inert"]
    totals = []
    for statistic in sensitivity["statistics"]:
        for entry in statistic["columns"]:
            found = {i["input"]: i for i in entry["inputs"]}
            if inert["input"] not in found:
                raise PlantError(
                    f"--sensitivity: column {statistic['name']} {entry['label']} has no "
                    f"{inert['input']}"
                )
            totals.append(
                (float(found[inert["input"]]["total"]), [statistic["name"], entry["label"]])
            )
    largest, column = max(totals, default=(None, None))
    passed = bool(totals) and largest < gates.total_index
    index = _clause(largest, gates.total_index, passed, column=column, columns=len(totals))
    width = _width_90(_rows(posterior)[inert["name"]])
    return _gate(
        "inert",
        {
            "total_index": index,
            "width": _clause(width, gates.unconstrained_width, width > gates.unconstrained_width),
        },
    )


def agreement_gate(benchmark: Mapping[str, Any], gates: Gates) -> dict[str, Any]:
    """Gate ``agreement``: the recorded best scores' spread is at most ``score_margin +
    score_fraction x`` the lowest, and each parameter the benchmark classifies constrained has
    its recorded ``spread`` at most its recorded 68% width. An agreement the benchmark flags
    ``vacuous``, or one with no constrained parameter, is listed as not tested.

    Raises:
        PlantError: If a best score is not a finite number, naming ``--benchmark``.
    """
    agreement = benchmark["agreement"]
    scores = [
        _finite(value, f"agreement.best_scores.{i}")
        for i, value in enumerate(agreement["best_scores"])
    ]
    lowest = min(scores)
    spread = max(scores) - lowest
    allowed = gates.score_margin + gates.score_fraction * lowest
    entries = {entry["name"]: entry for entry in agreement["parameters"]}
    parameters = {}
    for name in benchmark["constrained"]:
        entry = entries.get(name)
        if entry is None:
            raise PlantError(f"--benchmark: agreement.parameters has no {name}")
        value, width = float(entry["spread"]), float(entry["interval_68_width"])
        parameters[name] = _clause(value, width, value <= width)
    untested = []
    if agreement.get("vacuous") is True:
        reason = benchmark.get("verdict", {}).get("vacuous_reason")
        untested.append(f"the benchmark flags the agreement vacuous ({reason})")
    elif not parameters:
        untested.append("no parameter is constrained, so no spread is compared with a width")
    return _gate(
        "agreement",
        {
            "scores": _clause(spread, allowed, spread <= allowed, lowest=lowest),
            "parameters": parameters,
        },
        untested,
    )


def score_gates(
    posterior: Mapping[str, Any],
    benchmark: Mapping[str, Any],
    sensitivity: Mapping[str, Any],
    gates: Gates,
    identifiable: Sequence[str],
    cut: float,
    second_largest: float,
) -> dict[str, Any]:
    """The three gates, the verdict and what was not tested.

    The verdict is ``PASS`` only when all three gates pass. What a gate could not judge
    (``not_tested``, collected here as ``gate: reason``) does not fail it but is printed with the
    verdict. The recovery gate always judges the planted vector, the convergence, the best run's
    fit and every searched parameter's containment, so a verdict never rests on empty groups alone.
    """
    judged = {
        "recovery": recovery_gate(posterior, benchmark, gates, identifiable, cut, second_largest),
        "inert": inert_gate(posterior, sensitivity, gates),
        "agreement": agreement_gate(benchmark, gates),
    }
    verdict = "PASS" if all(gate["pass"] for gate in judged.values()) else "FAIL"
    untested = [f"{name}: {reason}" for name, g in judged.items() for reason in g["not_tested"]]
    return {"gates": judged, "verdict": verdict, "not_tested": untested}


def _planted_run(spec: CalibrationSpec, fit: FitDefinition) -> tuple[str, Path]:
    """The planted run's key and store: every fitted statistic's ``model_run`` target.

    Raises:
        PlantError: If a statistic's target is not ``model_run``, the targets name more than one
            run, or a ``sigma_disc`` is not 0, naming ``--fit``.
    """
    by_name = {statistic.name: statistic for statistic in spec.statistics}
    runs = set()
    for fitted in fit.statistics:
        statistic = by_name[fitted.name]
        if statistic.target_kind != "model_run":
            raise PlantError(
                f"--fit: statistic {fitted.name!r} has a {statistic.target_kind} target, not the "
                "planted run (model_run)"
            )
        if fitted.sigma_disc != 0:
            raise PlantError(f"--fit: statistic {fitted.name!r} has sigma_disc {fitted.sigma_disc}")
        runs.add((statistic.target.run, Path(statistic.target.store or spec.store)))
    if len(runs) != 1:
        raise PlantError(f"--fit: the targets name {len(runs)} runs, not one planted run")
    return runs.pop()


def _same_value(stored: Any, value: float) -> bool:
    try:
        return repr(float(stored)) == repr(float(value))
    except (TypeError, ValueError):
        return False


def _executables(record: Any) -> tuple[str | None, str | None]:
    """A run record's executable SHA-256s: its latest verified attempt's (the binary that made
    the run) and its ``key_fields``' (the store lineage's origin after an ``adopt``), each None
    where the record gives none."""
    record = record if isinstance(record, dict) else {}
    attempts = record.get("attempts") if isinstance(record.get("attempts"), list) else []
    verified = [a for a in attempts if isinstance(a, dict) and a.get("status") == VERIFIED]
    fields = record.get("key_fields") if isinstance(record.get("key_fields"), dict) else {}
    made = verified[-1].get("executable_sha256") if verified else None
    return made, fields.get("executable_sha256")


def _distinct(values: Sequence[str | None]) -> list[str | None]:
    return sorted(set(values), key=lambda value: (value is None, value or ""))


def _score_document(
    spec_path: Path,
    repo_root: Path,
    fit_path: Path,
    truth_path: Path,
    region: Path,
    benchmark: Path,
    sensitivity: Path,
    rule_path: Path,
    points_path: Path,
    label: str,
    out: Path,
) -> tuple[dict[str, Any], str]:
    """The ``plant-score.json`` document and the line printed (a refused field of a stored file
    is a ``ReportError``)."""
    inputs = load_inputs(
        spec_path,
        repo_root,
        fit_path,
        region=region,
        benchmark=benchmark,
        sensitivity=sensitivity,
        out=out,
    )
    spec, fit = inputs.spec, inputs.fit
    rule, rule_bytes = load_rule(rule_path, spec)
    gates = parse_gates(rule.gates)
    drawn = _read_points(points_path, label)
    if drawn.rule_sha256 != _sha256(rule_bytes):
        raise PlantError(
            f"--rule: {rule_path} is not the rule file that drew {label} (rule.sha256)"
        )
    searched = spec.parameters.searched
    try:
        values, truth_sha256 = read_truth(truth_path, searched, spec.inert_control)
    except PosteriorError as exc:
        raise PlantError(f"--truth: {exc}") from exc
    posterior, region_document = inputs.posterior, inputs.region
    recorded = posterior.get("truth")
    if not isinstance(recorded, dict):
        raise PlantError(f"--region: {inputs.files['posterior'][0]} has no truth (region --truth)")
    if recorded.get("sha256") != truth_sha256:
        raise PlantError(f"--truth: {truth_path} is not the truth the posterior records (sha256)")
    key, run_store = _planted_run(spec, fit)
    if any(_is_or_inside(out, store) for store in (spec.store, run_store)):
        raise PlantError(f"--out: {out} is the calibration or planted store or inside one")
    record_path = run_store / RUNS / key / RECORD
    try:
        record_bytes = record_path.read_bytes()
        record = json.loads(record_bytes.decode("utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        record = None
    fields = record.get("key_fields") if isinstance(record, dict) else None
    if not isinstance(fields, dict) or not isinstance(fields.get("parameters"), dict):
        raise PlantError(f"--fit: planted run {key} has no record with key_fields in {run_store}")
    differ = [
        p.name
        for p in searched
        if not _same_value(fields["parameters"].get(p.name), values[p.name])
    ]
    if differ:
        raise PlantError(
            f"--truth: the planted run {key}'s parameters {differ} are not the truth's"
        )
    substeps = {
        "planted run": fields.get("substeps"),
        "--region": region_document["settings"]["substeps"],
        "--sensitivity": inputs.sensitivity["settings"]["substeps"],
    }
    if len(set(substeps.values())) != 1:
        raise PlantError(f"SubSteps differ: {substeps}")
    with StoreLock(spec.store):
        emulator = load_emulator(spec.store, region_document["emulator"])
        training = emulator_training(spec, spec.store, emulator)
        trained = [_executables(read_record(spec.store, run.key)) for run in training.runs]
    made, lineage = _executables(record)
    units = check_truth(values, searched, spec.inert_control)
    conditioned = dict(region_document["conditioned"])
    if units[-1] is not None:
        conditioned[posterior["inert"]["input"]] = units[-1]
    point = emulator.full_inputs([units[: len(searched)]], conditioned)
    judged = implausibility(emulator, training, fit, point)
    second = float(judged.second[0])
    result = score_gates(
        posterior,
        inputs.benchmark,
        inputs.sensitivity,
        gates,
        rule.identifiable,
        float(fit.implausibility_cut),
        second,
    )
    result["gates"]["recovery"]["clauses"]["implausibility"]["largest"] = float(judged.largest[0])
    agreement = inputs.benchmark["agreement"]
    validation = {
        name: document.get("validation", NOT_RECORDED)
        for name, document in (("region", region_document), ("benchmark", inputs.benchmark))
    }
    statuses = [
        f"{name} {block if block == NOT_RECORDED else block['status']}"
        for name, block in validation.items()
    ]
    files = {
        tag: {"path": str(path), "sha256": digest} for tag, (path, digest) in inputs.files.items()
    }
    files["truth"] = {"path": str(Path(truth_path).resolve()), "sha256": truth_sha256}
    files["rule"] = {"path": str(Path(rule_path).resolve()), "sha256": _sha256(rule_bytes)}
    files["points"] = {"path": str(Path(points_path).resolve()), "sha256": drawn.sha256}
    files["planted_run"] = {"path": str(record_path), "sha256": _sha256(record_bytes)}
    document = {
        "format_version": SCORE_FORMAT_VERSION,
        "inputs": files,
        "point": label,
        "planted_run": {"key": key, "store": str(run_store)},
        "emulator": str(emulator.identity),
        "executables": {
            "planted_run": {"attempt": made, "lineage": lineage},
            "emulator_training": {
                "attempts": _distinct([attempt for attempt, _ in trained]),
                "lineage": _distinct([origin for _, origin in trained]),
            },
        },
        "validation": validation,
        "benchmark_flags": {
            "scores_agree": agreement.get("scores_agree", NOT_RECORDED),
            "vacuous": agreement.get("vacuous", NOT_RECORDED),
        },
        **result,
    }
    flags = ", ".join(
        f"{name} {'pass' if g['pass'] else 'fail'}" for name, g in result["gates"].items()
    )
    if result["not_tested"]:
        flags += f"; not tested: {'; '.join(result['not_tested'])}"
    line = (
        f"plant score: {result['verdict']} ({flags}); emulator validation: {', '.join(statuses)}; "
        f"written to {out}"
    )
    return document, line


def score_command(
    spec_path: Path,
    repo_root: Path,
    fit_path: Path,
    truth_path: Path,
    region: Path,
    benchmark: Path,
    sensitivity: Path,
    rule_path: Path,
    points_path: Path,
    label: str,
    out: Path,
) -> int:
    """``plant score``: judge a planted calibration's stored outputs against its truth, with the
    gates of the rule that drew point ``label`` of the points file.

    Returns 0 whatever the verdict, and writes ``plant-score.json`` only when nothing is refused.

    Raises:
        PlantError: For a rule file that is not the one the points file records, an input
            :func:`mimic_bench.report.load_inputs` refuses, an ``out`` that is or lies inside the
            calibration or the planted run's store (as directories), or an input that disagrees
            with another, naming it.
        CalibrationSpecError, FitDefinitionError, EmulatorError, RegionError, TrainingError,
            StoreLockedError: As the spec, fit, emulator and its training data are loaded.
    """
    arguments = (spec_path, repo_root, fit_path, truth_path, region, benchmark, sensitivity)
    try:
        document, line = _score_document(*arguments, rule_path, points_path, label, out)
    except ReportError as exc:
        raise PlantError(str(exc)) from exc
    write_new(out, (json.dumps(document, indent=2, allow_nan=False) + "\n").encode("utf-8"))
    print(line)
    return 0
