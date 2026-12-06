"""The score of a run against the fit, and the consistency label of a best point."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Sequence

import numpy as np
from mimic_bench.benchmark_base import CONSISTENT, OUTSIDE, SCORE_NOTE, BenchmarkError, number
from mimic_bench.calibration_spec import CalibrationSpec
from mimic_bench.component_contracts import Column, ObservedColumn, canonical_json
from mimic_bench.fit_definition import (
    TWO_SIDED,
    CheckDefinition,
    FitDefinition,
    FitStatistic,
    sided,
)
from mimic_bench.provenance import sha256_bytes
from mimic_bench.training import VARIANCE_FLOOR, RunColumns, TrainingError, code_sha256

ONE_SIDED_NOTE = (
    "A statistic with a sense is a limit: its residual is taken from sided(y - z), max(y - z, 0) "
    "for upper (the model must not exceed the target) and min(y - z, 0) for lower, so a column on "
    "the satisfied side or at the target has residual 0 and I 0; a one-sided residual, not a "
    "censored likelihood"
)
"""The sentence appended to a score's, benchmark's or check's rule when a statistic has a
sense (:func:`mimic_bench.fit_definition.sided`)."""


@dataclass(frozen=True)
class RunValue:
    """One column's value for scoring: the run's, or its floored one, or none.

    Attributes:
        y: The value (NaN when the column has none).
        variance: Its noise variance, floored at :data:`VARIANCE_FLOOR` (NaN when none).
        floored: Whether ``y`` is the count-floored value.
    """

    y: float
    variance: float
    floored: bool

    @property
    def has_value(self) -> bool:
        return math.isfinite(self.y)


def run_value(columns: Sequence[Column], floored: Sequence[Column] | None, index: int) -> RunValue:
    """Column ``index``'s value under the zero-count rule (see the module docstring)."""
    column = columns[index]
    if math.isfinite(column.y):
        return RunValue(column.y, max(column.variance, VARIANCE_FLOOR), False)
    if floored is not None and math.isfinite(floored[index].y):
        return RunValue(floored[index].y, max(floored[index].variance, VARIANCE_FLOOR), True)
    return RunValue(math.nan, math.nan, False)


def _require_masked(fit: FitDefinition) -> None:
    """Refuse a fit definition with no masked column (nothing to score or judge).

    Raises:
        TrainingError: Naming the fit definition.
    """
    if not any(statistic.observed for statistic in fit.statistics):
        raise TrainingError(f"fit definition {fit.name!r} has no masked column to score")


def _masked(fit: FitDefinition, run: RunColumns):
    """Per masked column, in the fit's order: its statistic, observed column and run value."""
    for statistic in fit.statistics:
        if statistic.name not in run.statistics:
            raise TrainingError(f"run {run.key}: no columns of statistic {statistic.name!r}")
        columns = run.statistics[statistic.name]
        index = {column.label: i for i, column in enumerate(columns)}
        floored = run.floored.get(statistic.name)
        for observed in statistic.observed:
            yield statistic, observed, run_value(columns, floored, index[observed.column.label])


@dataclass(frozen=True)
class ScoredColumn:
    """One masked column's part of a score.

    Attributes:
        statistic, label: The column.
        weight: Its statistic's weight.
        y: The run's value (or floored value; NaN without one).
        target, sigma_obs: The observed value and sigma.
        sigma_disc: Its statistic's discrepancy sigma.
        variance: The run's noise variance (floored; NaN without a value).
        residual: ``sided(y - z) / sqrt(sigma_obs^2 + sigma_disc^2 + V)`` (NaN without a value).
        chi2: ``weight x residual^2`` (``+inf`` without a value).
        floored: Whether ``y`` is the count-floored value.
        sense: Its statistic's sense (:func:`mimic_bench.fit_definition.sided`).
    """

    statistic: str
    label: str
    weight: float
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

    def as_json(self) -> dict[str, Any]:
        return {
            "statistic": self.statistic,
            "label": self.label,
            "weight": self.weight,
            "y": number(self.y),
            "target": self.target,
            "sigma_obs": self.sigma_obs,
            "sigma_disc": self.sigma_disc,
            "variance": number(self.variance),
            "residual": number(self.residual),
            "weighted_chi2": number(self.chi2),
            "floored": self.floored,
            "has_value": self.has_value,
            **({} if self.sense == TWO_SIDED else {"sense": self.sense}),
        }


@dataclass(frozen=True)
class UnmaskedColumn:
    """A fitted statistic's column with a target value that the fit does not mask: reported,
    never scored.

    Attributes:
        statistic, label: The column.
        y: The run's value under the zero-count rule (NaN without one).
        target, sigma_obs: The target kind's value and sigma (the sigma may be NaN).
        residual: As :attr:`ScoredColumn.residual` (NaN without a value or a finite sigma).
        floored: Whether ``y`` is the count-floored value.
    """

    statistic: str
    label: str
    y: float
    target: float
    sigma_obs: float
    residual: float
    floored: bool

    def as_json(self) -> dict[str, Any]:
        return {
            "statistic": self.statistic,
            "label": self.label,
            "y": number(self.y),
            "target": self.target,
            "sigma_obs": number(self.sigma_obs),
            "residual": number(self.residual),
            "floored": self.floored,
        }


@dataclass(frozen=True)
class Score:
    """What :func:`score` returns (see the module docstring).

    Attributes:
        key: The run key.
        total: The score (``+inf`` when a masked column has no value).
        columns: Each masked column's part, in the fit's order.
        unmasked: The fitted statistics' unmasked columns with a target value (information).
    """

    key: str
    total: float
    columns: tuple[ScoredColumn, ...]
    unmasked: tuple[UnmaskedColumn, ...]

    @property
    def largest(self) -> ScoredColumn | None:
        """The column with the largest ``|residual|`` among those with a value (the first on a
        tie), or None when none has one."""
        valued = [column for column in self.columns if column.has_value]
        return max(valued, key=lambda column: abs(column.residual)) if valued else None

    @property
    def floored(self) -> tuple[tuple[str, str], ...]:
        """The columns scored at their count-floored value."""
        return tuple((c.statistic, c.label) for c in self.columns if c.floored)

    @property
    def missing(self) -> tuple[tuple[str, str], ...]:
        """The columns without a value (each scored ``+inf``)."""
        return tuple((c.statistic, c.label) for c in self.columns if not c.has_value)

    @property
    def weighted_residuals(self) -> np.ndarray:
        """Each masked column's weighted standardised residual ``sqrt(w_s) x r_k``, in the fit's
        order (NaN for a column without a value): the residuals whose sum of squares is
        :attr:`total` (to rounding), which the polish minimises."""
        return np.array(
            [math.sqrt(column.weight) * column.residual for column in self.columns],
            dtype=np.float64,
        )

    def per_statistic(self) -> dict[str, float]:
        """The weighted chi^2 summed per statistic, in the fit's order."""
        totals: dict[str, float] = {}
        for column in self.columns:
            totals[column.statistic] = totals.get(column.statistic, 0.0) + column.chi2
        return totals

    def as_json(self) -> dict[str, Any]:
        largest = self.largest
        return {
            "key": self.key,
            "score": number(self.total),
            "rule": (
                f"{SCORE_NOTE}. {ONE_SIDED_NOTE}"
                if any(column.sense != TWO_SIDED for column in self.columns)
                else SCORE_NOTE
            ),
            "statistics": [
                {"statistic": name, "weighted_chi2": number(value)}
                for name, value in self.per_statistic().items()
            ],
            "largest_abs_residual_column": (
                None
                if largest is None
                else {
                    "statistic": largest.statistic,
                    "label": largest.label,
                    "signed_residual": largest.residual,
                    "abs_residual": abs(largest.residual),
                }
            ),
            "floored": [list(column) for column in self.floored],
            "without_value": [list(column) for column in self.missing],
            "columns": [column.as_json() for column in self.columns],
            "unmasked_information": [column.as_json() for column in self.unmasked],
        }


def _all_observed(statistic: FitStatistic) -> tuple[ObservedColumn, ...]:
    """Every column's observed value of a fitted statistic, through its target kind and the fit's
    error model, as :func:`mimic_bench.fit_definition.load_fit_definition` read them (the target is
    not read again)."""
    return statistic.all_observed


def _unmasked(fit: FitDefinition, run: RunColumns) -> tuple[UnmaskedColumn, ...]:
    """The fitted statistics' unmasked columns with a finite target value, with their residuals."""
    result = []
    for statistic in fit.statistics:
        columns = run.statistics[statistic.name]
        floored = run.floored.get(statistic.name)
        for index, observed in enumerate(_all_observed(statistic)):
            if observed.column.label in statistic.mask or not math.isfinite(observed.value):
                continue
            value = run_value(columns, floored, index)
            residual = math.nan
            if value.has_value and math.isfinite(observed.sigma) and observed.sigma >= 0:
                denominator = observed.sigma**2 + statistic.sigma_disc**2 + value.variance
                difference = float(sided(value.y - observed.value, statistic.sense))
                residual = difference / math.sqrt(denominator)
            result.append(
                UnmaskedColumn(
                    statistic.name,
                    observed.column.label,
                    value.y,
                    float(observed.value),
                    float(observed.sigma),
                    residual,
                    value.floored,
                )
            )
    return tuple(result)


def score(fit: FitDefinition, run_columns: RunColumns) -> Score:
    """A run's score under a fit definition (see the module docstring): the weighted chi^2 over
    its masked columns (each residual from :func:`mimic_bench.fit_definition.sided`, so a limit
    counts only on its wrong side), each run variance floored at :data:`VARIANCE_FLOOR` as
    training floors it, under the zero-count rule, with the residuals, the per-column weighted
    chi^2, the floored and valueless columns and the unmasked columns' residuals (information).

    Args:
        fit: The fit definition.
        run_columns: The run's columns of (at least) the fit's statistics
            (:func:`mimic_bench.training.run_columns`).

    Raises:
        BenchmarkError: If ``fit`` is a check definition (never an objective).
        TrainingError: If the fit definition has no masked column, or the run's columns lack a
            fitted statistic.
    """
    refuse_check_definition(fit, "score()")
    _require_masked(fit)
    parts = []
    for statistic, observed, value in _masked(fit, run_columns):
        if value.has_value:
            denominator = observed.sigma**2 + statistic.sigma_disc**2 + value.variance
            difference = float(sided(value.y - observed.value, statistic.sense))
            residual = difference / math.sqrt(denominator)
            chi2 = statistic.weight * residual**2
        else:
            residual, chi2 = math.nan, math.inf
        parts.append(
            ScoredColumn(
                statistic.name,
                observed.column.label,
                float(statistic.weight),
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
    total = math.fsum(part.chi2 for part in parts) if all(p.has_value for p in parts) else math.inf
    return Score(run_columns.key, total, tuple(parts), _unmasked(fit, run_columns))


def weighted_residuals(fit: FitDefinition, run_columns: RunColumns) -> np.ndarray:
    """A run's weighted standardised residuals over the fit's masked columns, ``sqrt(w_s) (y_k -
    z_k) / sqrt(sigma_obs_k^2 + sigma_disc_s^2 + V_k)``, from :func:`score` itself
    (:attr:`Score.weighted_residuals`), so their sum of squares is the score; NaN for a column
    without a value.

    Raises:
        As :func:`score`.
    """
    return score(fit, run_columns).weighted_residuals


@dataclass(frozen=True)
class Consistency:
    """What :func:`consistency` returns.

    Attributes:
        key: The run key.
        columns: ``(statistic, label)`` of each masked column, in the fit's order.
        I: Each column's implausibility on the run's real values (``+inf`` without a value).
        largest, second: The largest and second-largest ``I`` (both the one ``I`` with one
            column).
        largest_column, second_column: The columns that gave them.
        cut: The fit definition's implausibility cut.
        missing: The columns without a value.
        floored: The columns judged at their count-floored value.
    """

    key: str
    columns: tuple[tuple[str, str], ...]
    I: tuple[float, ...]
    largest: float
    second: float
    largest_column: tuple[str, str]
    second_column: tuple[str, str]
    cut: float
    missing: tuple[tuple[str, str], ...]
    floored: tuple[tuple[str, str], ...]

    @property
    def label(self) -> str:
        """:data:`CONSISTENT` when the second-largest ``I`` is below the cut, else
        :data:`OUTSIDE`."""
        return CONSISTENT if self.second < self.cut else OUTSIDE

    def as_json(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "label": self.label,
            "cut": self.cut,
            "largest": number(self.largest),
            "largest_column": list(self.largest_column),
            "second_largest": number(self.second),
            "second_largest_column": list(self.second_column),
            "I": [
                {"statistic": s, "label": label, "I": number(value)}
                for (s, label), value in zip(self.columns, self.I, strict=True)
            ],
            "without_value": [list(column) for column in self.missing],
            "floored": [list(column) for column in self.floored],
            "variance": "no emulator variance (Var_k = 0): the run's real values",
        }


def consistency(fit: FitDefinition, run_columns: RunColumns) -> Consistency:
    """The consistency of a run's real values with a fit definition (see the module docstring):
    per masked column ``I_k = |sided(y_k - z_k)| / sqrt(V_k + sigma_obs_k^2 + sigma_disc^2)``
    (:func:`mimic_bench.fit_definition.sided`), ``V_k``
    floored at :data:`VARIANCE_FLOOR` as training floors it, under the zero-count rule, the run
    labelled by its second-largest ``I_k`` against the fit's cut.

    Raises:
        BenchmarkError: If ``fit`` is a check definition (never an objective).
        TrainingError: If the fit definition has no masked column, or the run's columns lack a
            fitted statistic.
    """
    refuse_check_definition(fit, "consistency()")
    _require_masked(fit)
    names, values, missing, floored = [], [], [], []
    for statistic, observed, value in _masked(fit, run_columns):
        name = (statistic.name, observed.column.label)
        names.append(name)
        if value.has_value:
            denominator = value.variance + observed.sigma**2 + statistic.sigma_disc**2
            difference = float(sided(value.y - observed.value, statistic.sense))
            values.append(abs(difference) / math.sqrt(denominator))
        else:
            values.append(math.inf)
            missing.append(name)
        if value.floored:
            floored.append(name)
    order = sorted(range(len(values)), key=lambda k: -values[k])  # stable: the first on a tie
    top = order[0]
    runner = order[1] if len(order) > 1 else top
    return Consistency(
        key=run_columns.key,
        columns=tuple(names),
        I=tuple(values),
        largest=values[top],
        second=values[runner],
        largest_column=names[top],
        second_column=names[runner],
        cut=float(fit.implausibility_cut),
        missing=tuple(missing),
        floored=tuple(floored),
    )


def refuse_check_definition(fit: Any, what: str) -> None:
    """Refuse a check definition where an objective is wanted (a score, a consistency label, a
    swarm): held-back statistics never enter an objective.

    Raises:
        BenchmarkError: Naming the check definition and ``what``.
    """
    if isinstance(fit, CheckDefinition):
        raise BenchmarkError(
            f"check definition {fit.name!r} ({fit.source}) given to {what}: a check definition's "
            "held-back statistics are never an objective; give a fit definition"
        )


def scoring_code_sha256(spec: CalibrationSpec, fit: FitDefinition) -> str:
    """The SHA-256 of the canonical JSON of the code files that turn the fit's statistics'
    stored reductions into scored columns (:func:`mimic_bench.training.code_sha256`: the column
    transforms' code and extension files, as the training identity hashes them)."""
    names = {statistic.name for statistic in fit.statistics}
    statistics = [statistic for statistic in spec.statistics if statistic.name in names]
    return sha256_bytes(canonical_json(code_sha256(spec, statistics)).encode("utf-8"))
