"""The held-back check of a run, and the ``check`` command.

A check definition (:func:`mimic_bench.fit_definition.load_check_definition`) holds held-back
statistics only and is never an objective: :func:`mimic_bench.scoring.score`,
:func:`mimic_bench.scoring.consistency` and the searches refuse one, and the ``benchmark`` command's
fit-definition loader refuses its file. Per held-back statistic and per observed point ``p`` of a
masked column ``k`` (one point per matched table row when the statistic's target kind has
``observed_rows``, so a snapshot matched to several surveys' rows gives several points, never one
combined value), the residual ``r_p = (y_k - z_p) / sqrt(sigma_p^2 + sigma_disc^2 + V_k)`` and
``chi2_p = r_p^2``, with ``V_k`` floored and the zero-count rule as for the score
(:mod:`mimic_bench.scoring`): a point whose column has no model value has ``chi2_p = +inf`` and
counts as beyond any limit. Each statistic reports its ``chi^2`` per point, the points with
``|r_p|`` above the sigma limit, its masked columns without real data (no observed value: a target
kind without ``observed_rows`` gives a column matched to several rows none) and its denominators,
judged against the thresholds passed in.

The command compares one stored run, named by its key or as the best run a ``benchmark.json`` of the
same spec file records, and writes ``<store>/checks/<check id>-<run key>/check.json``. The file's
content is deterministic in what the comparison rests on (the spec file's SHA-256, the reducer-set
identity, the check definition's file, SHA-256 and identity, the run key, the scoring code's SHA-256
and the thresholds) and does not record how the run was named, so the same check of the same run
gives the same bytes either way. ``checks/`` is outside the store's manifest. A written file is
never replaced: a rerun whose document equals it but for the path fields (:data:`CHECK_PATH_FIELDS`)
writes nothing, and any other difference is refused, naming the fields.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping

from mimic_bench.benchmark_base import (
    CHECK_JSON,
    CHECK_MANIFEST_NOTE,
    CHECK_NOTE,
    CHECKS,
    DEFAULT_CHECK_CHI2_PER_POINT,
    DEFAULT_CHECK_SIGMA,
    FORMAT_VERSION,
    RUN_KEY_PATTERN,
    BenchmarkError,
    file_sha256,
    number,
    read_benchmark_file,
    read_bytes,
)
from mimic_bench.calibration_spec import CalibrationSpec, load_calibration_spec
from mimic_bench.component_contracts import canonical_json, target_columns
from mimic_bench.fit_definition import (
    ONE_SIDED_NOTE,
    TWO_SIDED,
    CheckDefinition,
    load_check_definition,
    sided,
)
from mimic_bench.provenance import sha256_bytes
from mimic_bench.scoring import run_value
from mimic_bench.store import EXIT_OK, read_record
from mimic_bench.store_files import StoreLock, _write_atomic
from mimic_bench.store_inputs import changed_run_inputs, describe_run_inputs, run_time_inputs
from mimic_bench.training import RunColumns, TrainingError, code_sha256, run_columns


@dataclass(frozen=True)
class CheckedPoint:
    """One observed point of a held-back statistic, compared with a run: ``rows`` are the table rows
    it stands for (from its provenance), ``sense`` its statistic's
    (:func:`mimic_bench.fit_definition.sided`).

    Attributes:
        residual: ``sided(y - z_p) / sqrt(sigma_p^2 + sigma_disc^2 + V)``; NaN without a value.
        chi2: ``residual^2``; ``+inf`` without a value.
    """

    statistic: str
    label: str
    rows: tuple[int, ...] | None
    y: float
    target: float
    sigma_obs: float
    sigma_disc: float
    variance: float
    residual: float
    chi2: float
    floored: bool
    sense: str = TWO_SIDED

    @property
    def has_value(self) -> bool:
        return math.isfinite(self.y)

    def beyond(self, sigma_limit: float) -> bool:
        """Whether ``|residual|`` exceeds ``sigma_limit``; a point without a model value is beyond
        (its ``I`` is ``+inf`` under the zero-count rule)."""
        return not self.has_value or abs(self.residual) > sigma_limit

    def as_json(self, sigma_limit: float) -> dict[str, Any]:
        return {
            "label": self.label,
            "rows": None if self.rows is None else list(self.rows),
            "y": number(self.y),
            "target": self.target,
            "sigma_obs": self.sigma_obs,
            "sigma_disc": self.sigma_disc,
            "variance": number(self.variance),
            "residual": number(self.residual),
            "chi2": number(self.chi2),
            "floored": self.floored,
            "has_value": self.has_value,
            "beyond_sigma_limit": self.beyond(sigma_limit),
            **({} if self.sense == TWO_SIDED else {"sense": self.sense}),
        }


@dataclass(frozen=True)
class CheckedStatistic:
    """One held-back statistic's comparison with a run: ``declared`` and ``masked`` count its
    columns, ``without_real_data`` is ``(label, note)`` of each masked column without an observed
    value, and ``by_rows`` says its points are its target kind's ``observed_rows``."""

    name: str
    declared: int
    masked: int
    points: tuple[CheckedPoint, ...]
    without_real_data: tuple[tuple[str, str | None], ...]
    by_rows: bool
    chi2_per_point_limit: float
    sigma_limit: float

    @property
    def chi2(self) -> float:
        """The sum of the points' chi^2 (``+inf`` when a point has no model value; 0 with no
        point)."""
        if not all(point.has_value for point in self.points):
            return math.inf
        return math.fsum(point.chi2 for point in self.points)

    @property
    def chi2_per_point(self) -> float:
        """:attr:`chi2` over the number of points (NaN with no point)."""
        return self.chi2 / len(self.points) if self.points else math.nan

    @property
    def beyond(self) -> int:
        """The points whose ``|residual|`` exceeds :attr:`sigma_limit` (or that have no model
        value)."""
        return sum(point.beyond(self.sigma_limit) for point in self.points)

    @property
    def without_model_value(self) -> tuple[str, ...]:
        """The labels of the points without a model value (repeated per row)."""
        return tuple(point.label for point in self.points if not point.has_value)

    @property
    def passes(self) -> bool | None:
        """Whether ``chi2_per_point <= chi2_per_point_limit`` and no point is beyond
        :attr:`sigma_limit`; None (not judged) with no point."""
        if not self.points:
            return None
        return self.chi2_per_point <= self.chi2_per_point_limit and self.beyond == 0

    def as_json(self) -> dict[str, Any]:
        with_data = self.masked - len(self.without_real_data)
        return {
            "statistic": self.name,
            "points_from": "observed_rows" if self.by_rows else "observed",
            "denominators": {
                "declared_columns": self.declared,
                "masked_columns": self.masked,
                "columns_with_real_data": with_data,
                "columns_without_real_data": len(self.without_real_data),
                "points": len(self.points),
            },
            "chi2": number(self.chi2),
            "chi2_per_point": number(self.chi2_per_point),
            "chi2_per_point_limit": self.chi2_per_point_limit,
            "points_beyond_sigma_limit": self.beyond,
            "sigma_limit": self.sigma_limit,
            "passes": self.passes,
            "without_model_value": list(self.without_model_value),
            "without_real_data": [
                {"label": label, "note": note} for label, note in self.without_real_data
            ],
            "points": [point.as_json(self.sigma_limit) for point in self.points],
        }


@dataclass(frozen=True)
class Check:
    """What :func:`check` returns: each held-back statistic's comparison, in the check
    definition's order, and the thresholds as passed in."""

    key: str
    statistics: tuple[CheckedStatistic, ...]
    chi2_per_point_limit: float
    sigma_limit: float

    def as_json(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "rule": (
                f"{CHECK_NOTE}. {ONE_SIDED_NOTE}"
                if any(p.sense != TWO_SIDED for s in self.statistics for p in s.points)
                else CHECK_NOTE
            ),
            "chi2_per_point_limit": self.chi2_per_point_limit,
            "sigma_limit": self.sigma_limit,
            "statistics": [statistic.as_json() for statistic in self.statistics],
        }


def _limit(value: Any, name: str) -> float:
    """A threshold: a finite positive number."""
    ok = not isinstance(value, bool) and isinstance(value, (int, float))
    if not (ok and math.isfinite(value) and value > 0):
        raise BenchmarkError(f"{name} {value!r} is not a finite positive number")
    return float(value)


def check(
    check_definition: CheckDefinition,
    run_columns: RunColumns,
    *,
    chi2_per_point_limit: float,
    sigma_limit: float,
) -> Check:
    """A run compared with a check definition's held-back statistics, by the rule in the module
    docstring (``y_k - z_p`` through :func:`mimic_bench.fit_definition.sided`). The thresholds are
    the caller's; ``check_command`` passes :data:`DEFAULT_CHECK_CHI2_PER_POINT` and
    :data:`DEFAULT_CHECK_SIGMA`.

    Args:
        check_definition: The check definition
            (:func:`~mimic_bench.fit_definition.load_check_definition`).
        run_columns: The run's columns of (at least) its statistics
            (:func:`mimic_bench.training.run_columns`).
        chi2_per_point_limit: A statistic passes only with ``chi^2`` per point at most this.
        sigma_limit: ... and no point with ``|r_p|`` above this.

    Raises:
        BenchmarkError: If ``check_definition`` is not a check definition (a fit definition), has
            no point at all, or a threshold is not a finite positive number.
        TrainingError: If the run's columns lack a statistic of the check.
    """
    if not isinstance(check_definition, CheckDefinition):
        raise BenchmarkError(
            f"check() takes a check definition, not {type(check_definition).__name__}"
        )
    chi2_limit = _limit(chi2_per_point_limit, "the chi^2-per-point limit")
    sigma = _limit(sigma_limit, "the sigma limit")
    if not any(statistic.points for statistic in check_definition.statistics):
        raise BenchmarkError(
            f"check definition {check_definition.name!r} has no observed point to compare"
        )
    spec = check_definition.spec
    results = []
    for statistic in check_definition.statistics:
        if statistic.name not in run_columns.statistics:
            raise TrainingError(
                f"run {run_columns.key}: no columns of statistic {statistic.name!r}"
            )
        columns = run_columns.statistics[statistic.name]
        index = {column.label: i for i, column in enumerate(columns)}
        floored = run_columns.floored.get(statistic.name)
        points = []
        for observed in statistic.points:
            value = run_value(columns, floored, index[observed.column.label])
            if value.has_value:
                denominator = observed.sigma**2 + statistic.sigma_disc**2 + value.variance
                difference = float(sided(value.y - observed.value, statistic.sense))
                residual = difference / math.sqrt(denominator)
                chi2 = residual**2
            else:
                residual, chi2 = math.nan, math.inf
            rows = observed.provenance.get("rows")
            points.append(
                CheckedPoint(
                    statistic.name,
                    observed.column.label,
                    tuple(int(row) for row in rows) if isinstance(rows, list) else None,
                    value.y,
                    float(observed.value),
                    float(observed.sigma),
                    float(statistic.sigma_disc),
                    value.variance,
                    residual,
                    chi2,
                    value.floored,
                    statistic.sense,
                )
            )
        definition = next(s for s in spec.statistics if s.name == statistic.name)
        results.append(
            CheckedStatistic(
                name=statistic.name,
                declared=len(target_columns(definition)),
                masked=len(statistic.mask),
                points=tuple(points),
                without_real_data=tuple(
                    (entry.column.label, entry.note) for entry in statistic.without_value
                ),
                by_rows=statistic.by_rows,
                chi2_per_point_limit=chi2_limit,
                sigma_limit=sigma,
            )
        )
    return Check(run_columns.key, tuple(results), chi2_limit, sigma)


def checks_directory(store: Path, check_identity: str, key: str) -> Path:
    """``<store>/checks/<check id>-<run key>``."""
    return Path(store) / CHECKS / f"{check_identity}-{key}"


def check_document(
    spec: CalibrationSpec,
    check_definition: CheckDefinition,
    result: Check,
    reducer_identity: str,
    scoring_code: str,
) -> dict[str, Any]:
    """``check.json``'s content: deterministic in what the comparison rests on; how the run was
    named (a key or a benchmark's best) is not part of it."""
    return {
        "format_version": FORMAT_VERSION,
        "spec": {"source": str(Path(spec.source).resolve()), "sha256": file_sha256(spec.source)},
        "reducer_set_identity": reducer_identity,
        "check_definition": {
            "name": check_definition.name,
            "source": str(Path(check_definition.source).resolve()),
            "sha256": file_sha256(check_definition.source),
            "identity": check_definition.identity,
        },
        "run": result.key,
        "scoring_code_sha256": scoring_code,
        "check": result.as_json(),
        "manifest": CHECK_MANIFEST_NOTE,
    }


CHECK_PATH_FIELDS = (("spec", "source"), ("check_definition", "source"))
"""The fields of ``check.json`` that spell a file's path, which a rerun may spell differently; the
file's SHA-256 beside each identifies it."""


def _without_paths(document: Any) -> Any:
    """``document`` with the :data:`CHECK_PATH_FIELDS` removed (a copy; anything that is not a
    ``check.json`` mapping is returned as it is)."""
    if not isinstance(document, dict):
        return document
    stripped = dict(document)
    for section, field in CHECK_PATH_FIELDS:
        if isinstance(stripped.get(section), dict):
            stripped[section] = {k: v for k, v in stripped[section].items() if k != field}
    return stripped


def _check_differences(existing: bytes, document: Mapping[str, Any]) -> list[str]:
    """The top-level fields in which a written ``check.json`` differs from ``document``, the
    path fields (:data:`CHECK_PATH_FIELDS`) ignored: empty when the check is the same one, its
    paths perhaps spelled otherwise; ``["the whole file (not JSON)"]`` when it does not parse."""
    try:
        written = json.loads(existing.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return ["the whole file (not JSON)"]
    old, new = _without_paths(written), _without_paths(json.loads(json.dumps(document)))
    if not isinstance(old, dict):
        return ["the whole file (not a JSON object)"]
    return sorted(key for key in set(old) | set(new) if old.get(key) != new.get(key))


def check_command(
    spec_path: Path,
    repo_root: Path,
    check_path: Path,
    *,
    run_key: str | None = None,
    benchmark_file: Path | None = None,
    chi2_per_point_limit: float = DEFAULT_CHECK_CHI2_PER_POINT,
    sigma_limit: float = DEFAULT_CHECK_SIGMA,
    report: Callable[[str], None] = print,
) -> int:
    """Compare one stored run (``run_key``, or the best run ``benchmark_file`` records) with a check
    definition and write ``check.json``.

    Returns:
        0 when ``check.json`` is written or already holds the same comparison, whatever the
        verdicts.

    Raises:
        CalibrationSpecError, MetadataError, ExtensionError: If the spec is refused.
        FitDefinitionError: If the check definition is refused.
        BenchmarkError: If not exactly one of ``run_key`` and ``benchmark_file`` is given, the key
            is not a run key, the benchmark file is refused, the store does not exist, the check
            has no point, the run records run-time inputs other than the current ones
            (:func:`~mimic_bench.store_inputs.changed_run_inputs`; a run that records none is
            checked as before), or ``check.json`` already holds other content.
        TrainingError: If the run is not stored, not verified or has no reduction under the
            spec's reducer set.
        StoreError: If a run-time input cannot be read for that comparison.
        StoreLockedError: If the store is locked.
    """
    if (run_key is None) == (benchmark_file is None):
        raise BenchmarkError("give exactly one of --run and --benchmark")
    if run_key is not None and not RUN_KEY_PATTERN.fullmatch(str(run_key)):
        raise BenchmarkError(f"--run {run_key!r} is not a run key (64 lowercase hex digits)")
    chi2_per_point_limit = _limit(chi2_per_point_limit, "the chi^2-per-point limit")
    sigma_limit = _limit(sigma_limit, "the sigma limit")
    spec = load_calibration_spec(Path(spec_path), Path(repo_root))
    check_definition = load_check_definition(Path(check_path), spec)
    if not any(statistic.points for statistic in check_definition.statistics):
        raise BenchmarkError(
            f"check definition {check_definition.name!r} has no observed point to compare"
        )
    store = spec.store
    if not store.is_dir():
        raise BenchmarkError(f"{store}: the spec's run store does not exist")
    if benchmark_file is not None:
        document, data = read_benchmark_file(Path(benchmark_file), spec)
        key, digest = document["best"]["key"], sha256_bytes(data)
        report(f"run {key}: the best run of {benchmark_file} (SHA-256 {digest})")
    else:
        key = str(run_key)
    names = [statistic.name for statistic in check_definition.statistics]
    with StoreLock(store):
        changes = changed_run_inputs(read_record(store, key), lambda: run_time_inputs(spec))
        if changes:
            raise BenchmarkError(
                f"run {key} was made under other run-time inputs ({describe_run_inputs(changes)}), "
                "so it cannot be checked: restore the file, or run again in a new store"
            )
        columns = run_columns(spec, store, key, names)
    statistics = [statistic for statistic in spec.statistics if statistic.name in names]
    scoring_code = sha256_bytes(canonical_json(code_sha256(spec, statistics)).encode("utf-8"))
    result = check(
        check_definition,
        columns,
        chi2_per_point_limit=chi2_per_point_limit,
        sigma_limit=sigma_limit,
    )
    document = check_document(
        spec, check_definition, result, columns.reducer_set_identity, scoring_code
    )
    data = (json.dumps(document, indent=2, allow_nan=False) + "\n").encode("utf-8")
    directory = checks_directory(store, check_definition.identity, key)
    path = directory / CHECK_JSON
    with StoreLock(store):
        if path.exists():
            differing = _check_differences(read_bytes(path), document)
            if differing:
                raise BenchmarkError(
                    f"{path} already holds a check of other content (it differs in "
                    f"{', '.join(differing)}); a written check.json is never replaced, so move it "
                    "aside to keep both"
                )
            written = False
        else:
            directory.mkdir(parents=True, exist_ok=True)
            _write_atomic(path, data)
            written = True
    _report_check(report, check_definition, result, path, written)
    return EXIT_OK


def _report_check(report, check_definition, result: Check, path: Path, written: bool) -> None:
    """Print the check's outcome."""
    report(
        f"check {check_definition.name!r} ({check_definition.identity[:12]}) of run {result.key}: "
        f"chi^2 per point limit {result.chi2_per_point_limit:g}, sigma limit "
        f"{result.sigma_limit:g}"
    )
    for statistic in result.statistics:
        verdict = {True: "passes", False: "fails", None: "not judged (no point)"}[statistic.passes]
        report(
            f"  {statistic.name}: {len(statistic.points)} points ({statistic.masked} masked "
            f"columns, {len(statistic.without_real_data)} without real data), chi^2 per point "
            f"{statistic.chi2_per_point:.4g}, {statistic.beyond} beyond {statistic.sigma_limit:g} "
            f"sigma: {verdict}"
        )
        for label in statistic.without_model_value:
            report(f"    {label}: no model value (chi^2 +inf)")
        for label, note in statistic.without_real_data:
            report(f"    {label}: no observed value ({note})")
    report(f"{'wrote' if written else 'unchanged (already written)'} {path}")
