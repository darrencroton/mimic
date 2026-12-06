"""The emulator's validation measures on a held-out set of real runs, through a fit definition.

A saved emulator (:mod:`mimic_bench.multi_emulator`) is judged on runs it was never fitted to: a
design set (one of the spec's, or a stored proposed set) whose verified runs, reduced under the
emulator's reducer set, are read by :func:`mimic_bench.training.training_data` with the
emulator's fixed column list (its supported columns; no support screening). Only the columns a
fit definition masks are judged (:mod:`mimic_bench.fit_definition`), each pooled into its
statistic group (``Column.group``).

Rows, pairs and missing values. A held-out *run* below is one row of the held-out data: a design
row with its run's values (rows that share a run key differ in the inert coordinate, so each is its
own parameter point). A *pair* is a (run, column) pair of a usable column; a pair whose held-out
value is NaN (the run has no value there) is missing: excluded from every measure and counted, per
column and per group. A group is *usable* when it has at least :data:`MIN_GROUP_PAIRS` pairs; a
group with fewer is reported, never judged against a threshold.

Columns. The fit definition's masked columns that validation cannot use are listed with the reason
(:class:`DroppedColumn`): :data:`NOT_EMULATED` (the emulator has no such column),
:data:`NOT_SUPPORTED` (the emulator lists it as unsupported, with its reason) or
:data:`NO_HELD_OUT_VALUE` (no held-out run has a value there; it is still reported per column,
with no pair). Beside them stand the denominators
of the masked columns: *declared* (every masked column), *emulated* (supported by the emulator) and
*with real data* (emulated, with at least one held-out value). When none is emulated, or none has
real data, validation is a refused input (:class:`ValidationError`), unless the fit declares a
criterion: the record then holds a failed verdict (below).

With, for pair (run r, column k), the emulator's mean ``mu``, latent variance ``var_emu`` and
nugget at r's own parameter point, the held-out value ``y`` and its own noise variance ``V``, and
the predictive variance ``s^2 = var_emu + nugget + V``:

* (i) coverage, per group: the fraction of pairs with ``|z| < 2`` (:data:`COVERAGE_Z`),
  ``z = (y - mu) / s``; denominator the group's pairs. Its 95% interval is run-clustered
  (:func:`clustered_ratio_interval`; the pairs of one run key are one cluster, since they are
  correlated), None below two runs.
* (ii) false exclusion, joint over every usable masked column of the fit definition: the fraction
  of held-out runs whose own parameter point is implausible when the run's own values are the
  observations. Column k's implausibility is ``I_k = |mu_k - y_k| / sqrt(var_emu_k + nugget_k +
  V_k + sigma_obs_k^2 + sigma_disc_k^2)``: ``V_k`` counted once (the model-side noise at the point
  and the pseudo-observation's own noise are one quantity); ``sigma_obs_k`` the real target's sigma
  for that column through the fit definition's ``observed`` (never from the run's values);
  ``sigma_disc_k`` the fit definition's. A run is implausible when the second-largest ``I_k`` over
  its columns with a value is at least the fit definition's ``implausibility_cut`` (with one such
  column, that column's ``I``). Denominator: the runs with at least one such column; a run with
  none is excluded from (ii) and counted. Its 95% interval is the exact (Clopper-Pearson) interval
  of the count over the denominator, None when a run key repeats among the eligible rows (the rows
  are then not independent draws). The same rule within each group is reported per group as
  information only, never judged.
* (iii) sharpness, per column: ``RMS(s) / RMS(y - mu)`` over the column's pairs (exactly 1 for an
  exact predictive variance; above 1 overcautious, below 1 overconfident; infinite when every
  residual is zero, NaN with no pair). A group's sharpness is the largest of its columns', so an
  overstated column cannot hide behind wide ones; it is descriptive.
* per bin (column): its pairs, missing values, failures (``|z| >= 2``), median predictive sd and
  sharpness.

Every measure is two-sided, whatever ``sense`` a fit statistic declares
(:func:`mimic_bench.fit_definition.sided`): it measures the emulator at a run's own point, which
does not depend on how a target is scored.

No threshold is built in. :func:`compute_measures` judges each measure against the
:class:`Thresholds` a caller passes (the ``emulate`` command passes none, so every pass/fail of a
measure is None). The judgment of a validation is its *verdict* (:func:`judge`), made when the fit
definition declares a ``validation`` criterion
(:class:`~mimic_bench.fit_definition.ValidationBlock`): per fitted group (the ``Column.group`` of
the fit's masked columns) a ``group`` clause, failed when no masked column of it is usable or it has
fewer than :data:`MIN_GROUP_PAIRS` pairs, then for a usable group a ``coverage`` clause (at or above
``coverage_min``) and a ``sharpness`` clause per masked column with at least :data:`MIN_GROUP_PAIRS`
pairs (at or below ``sharpness_max``; a column with fewer has its sharpness reported, not judged);
then the joint ``false_exclusion`` clause (at or below ``false_exclusion_max``) and a ``runs``
clause (distinct held-out run keys at or above ``min_runs``). The point estimates are judged as
declared; a passing clause is *marginal* when its interval crosses its threshold, and so is a
passing verdict with a marginal clause. With no masked column emulated, or none with real data, the
verdict fails on the ``group`` clauses alone. A fit with no criterion is not judged (the verdict is
None).

The command side (:func:`validate_command`, ``mimic-bench.py emulate --validate SET --fit F``)
loads the spec and the fit definition, then, holding the store lock, loads and verifies the
emulator, refuses an emulator whose recorded reducer-set identity differs from the reloaded spec's
current one, a held-out run whose key is among the emulator's recorded training keys, and a
held-out set run by another executable than the emulator's training runs (the training executable
is read from the store records of the runs of the emulator's recorded training sets, through
:func:`mimic_bench.training.training_data`, since the emulator file records the sets and runs, not
the executable; a store whose re-read no longer gives exactly the recorded training runs is
refused rather than read for other runs' executable), computes
the measures and the verdict, writes them to ``<store>/emulators/<id>/validation/<fit identity>/
<SET>.json`` (the full fit-definition identity; replacing an earlier validation of the same set
under the same fit, atomically) and prints them per group with their denominators and the verdict.
A legacy ``validation-<SET>.json`` beside that directory is never read or written.

Commands that use an emulator state its validation through :func:`emulator_gate`: ``region``,
``benchmark`` and ``rescore`` refuse (unless ``--allow-unvalidated``) an emulator whose fit declares
a criterion and which has no passing record under that fit, or any failed one; ``sensitivity``
lists the records (:func:`recorded_verdicts`) and never refuses.

Usage:
    with StoreLock(spec.store):
        emulator = load_emulator(spec.store, identity)
        result = validate_emulator(emulator, spec, spec.store, "holdout", fit)
    result.measures.false_exclusion.value, result.measures.groups[0].coverage.denominator
    result.verdict.status if result.verdict else "not judged"
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Callable, Sequence

import numpy as np
from mimic_bench.calibration_spec import CalibrationSpec, load_calibration_spec
from mimic_bench.component_contracts import TargetColumn
from mimic_bench.design import SobolDesignError, sobol_design, spec_set_names
from mimic_bench.fit_definition import FitDefinition, ValidationBlock, load_fit_definition
from mimic_bench.multi_emulator import EMULATORS, MultiEmulator, load_emulator
from mimic_bench.reduction import reducer_set_identity
from mimic_bench.statistics import StatisticError, load_mimic_helpers
from mimic_bench.store_designs import check_set_name, stored_design
from mimic_bench.store_files import StoreLock, _write_json
from mimic_bench.training import (
    ExcludedRun,
    TrainingData,
    TrainingError,
    TrainingRun,
    column_id,
    training_data,
)
from scipy.stats import binomtest

FORMAT_VERSION = 2
"""The version of the layout of a validation record, ``validation/<fit identity>/<SET>.json``."""

MIN_GROUP_PAIRS = 200
"""The pairs a group needs to be usable (judged against a threshold), and a masked column to have
its sharpness judged."""

COVERAGE_Z = 2.0
"""A pair is covered when ``|z|`` is below this."""

INTERVAL_Z = 1.96
"""The normal quantile of the run-clustered coverage interval's 95%."""

NOT_EMULATED = "not emulated (the emulator has no such column)"
NOT_SUPPORTED = "not supported by the emulator"
NO_HELD_OUT_VALUE = "no held-out run has a value"
"""The reasons a masked column is dropped (:class:`DroppedColumn`)."""


class ValidationError(ValueError):
    """A validation that cannot be made as asked: an emulator of another reducer set, a held-out
    run that is a training run, held-out inputs that are not the emulator's, no usable masked
    column when the fit declares no criterion, a held-out set among the training sets, thresholds
    out of range, a held-out set run by another executable than the emulator's training runs, or a
    store that no longer shows the emulator's training runs (its training sets read again give
    other runs, or cannot be read). A refused input (exit 1)."""


@dataclass(frozen=True)
class Thresholds:
    """The pass/fail thresholds a caller passes (none is built in).

    Attributes:
        coverage: The smallest passing coverage, in (0, 1], or None.
        false_exclusion: The largest passing joint false exclusion, in [0, 1], or None.
        sharpness: The largest passing sharpness, above 0, or None.
    """

    coverage: float | None = None
    false_exclusion: float | None = None
    sharpness: float | None = None

    def __post_init__(self) -> None:
        for name, low, high, low_open in (
            ("coverage", 0.0, 1.0, True),
            ("false_exclusion", 0.0, 1.0, False),
            ("sharpness", 0.0, math.inf, True),
        ):
            value = getattr(self, name)
            if value is None:
                continue
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValidationError(f"threshold {name} must be a number, found {value!r}")
            inside = (value > low if low_open else value >= low) and value <= high
            if not (math.isfinite(value) and inside):
                interval = f"{'(' if low_open else '['}{low:g}, {high:g}]"
                raise ValidationError(f"threshold {name} {value!r} is outside {interval}")

    def as_json(self) -> dict[str, float | None]:
        """The thresholds as JSON-able data."""
        return {
            "coverage": self.coverage,
            "false_exclusion": self.false_exclusion,
            "sharpness": self.sharpness,
        }


@dataclass(frozen=True)
class Measure:
    """One measure's value with its denominator.

    Attributes:
        value: The value; NaN when the denominator is 0 (and sharpness infinite when every
            residual is zero).
        denominator: The pairs (coverage, sharpness) or runs (false exclusion) it is over.
        count: The pairs covered (coverage) or runs implausible (false exclusion); None for
            sharpness.
        threshold: The threshold it was judged against, or None.
        passed: Whether it passed; None when no threshold was passed or it was not judged.
        interval: Its 95% interval (low, high): run-clustered for a group's coverage, exact for
            the joint false exclusion; None for another measure or where it is undefined.
    """

    value: float
    denominator: int
    count: int | None = None
    threshold: float | None = None
    passed: bool | None = None
    interval: tuple[float, float] | None = None

    def as_json(self) -> dict[str, Any]:
        """The measure as JSON-able data (a non-finite value as null)."""
        return {
            "value": _finite_or_none(self.value),
            "denominator": self.denominator,
            "count": self.count,
            "threshold": self.threshold,
            "passed": self.passed,
            "interval": None if self.interval is None else [float(end) for end in self.interval],
        }


@dataclass(frozen=True)
class ColumnReport:
    """One masked column's (bin's) failures and predictive width.

    Attributes:
        column: The column.
        pairs: The held-out runs with a value there.
        missing: The held-out runs without one.
        failures: The pairs with ``|z| >= 2``.
        median_sd: The median predictive sd ``sqrt(var_emu + nugget + V)`` over its pairs (NaN
            when it has none).
        sharpness: (iii) ``RMS(s) / RMS(y - mu)`` over its pairs (infinite when every residual is
            zero, NaN when it has none).
        sigma_obs: The target's sigma for the column (through the fit definition's ``observed``).
        sigma_disc: The fit definition's discrepancy sigma for its statistic.
    """

    column: TargetColumn
    pairs: int
    missing: int
    failures: int
    median_sd: float
    sharpness: float
    sigma_obs: float
    sigma_disc: float

    def as_json(self) -> dict[str, Any]:
        """The report as JSON-able data."""
        return {
            "statistic": self.column.statistic,
            "label": self.column.label,
            "group": self.column.group,
            "pairs": self.pairs,
            "missing": self.missing,
            "failures": self.failures,
            "median_sd": _finite_or_none(self.median_sd),
            "sharpness": _finite_or_none(self.sharpness),
            "sigma_obs": self.sigma_obs,
            "sigma_disc": self.sigma_disc,
        }


@dataclass(frozen=True)
class GroupReport:
    """One statistic group's measures.

    Attributes:
        group: The group (``Column.group``).
        labels: Its usable masked columns' labels, in column order.
        pairs: Its pairs (held-out values present).
        missing: Its missing values, excluded and counted.
        usable: Whether it has at least :data:`MIN_GROUP_PAIRS` pairs.
        coverage: (i) over its pairs, with its run-clustered interval.
        sharpness: The largest (iii) of its columns with a pair (descriptive), over its pairs.
        false_exclusion: (ii) within the group, information only (never judged).
        runs_without_value: Held-out runs with no value in the group (left out of its (ii)).
    """

    group: str
    labels: tuple[str, ...]
    pairs: int
    missing: int
    usable: bool
    coverage: Measure
    sharpness: Measure
    false_exclusion: Measure
    runs_without_value: int

    def as_json(self) -> dict[str, Any]:
        """The report as JSON-able data."""
        return {
            "group": self.group,
            "columns": list(self.labels),
            "pairs": self.pairs,
            "missing": self.missing,
            "usable": self.usable,
            "coverage": self.coverage.as_json(),
            "sharpness": self.sharpness.as_json(),
            "false_exclusion_information": self.false_exclusion.as_json(),
            "runs_without_value": self.runs_without_value,
        }


@dataclass(frozen=True)
class Measures:
    """Every measure of one validation (see the module docstring).

    Attributes:
        groups: Per group, in first-column order.
        false_exclusion: (ii), joint over every usable masked column.
        runs_without_value: Held-out runs with no value in any usable masked column (left out of
            the joint (ii) and counted).
        columns: Per masked column (bin), in column order.
        implausibility_cut: The fit definition's cut.
        thresholds: The thresholds passed, or None.
    """

    groups: tuple[GroupReport, ...]
    false_exclusion: Measure
    runs_without_value: int
    columns: tuple[ColumnReport, ...]
    implausibility_cut: float
    thresholds: Thresholds | None

    def as_json(self) -> dict[str, Any]:
        """The measures as JSON-able data."""
        return {
            "minimum_group_pairs": MIN_GROUP_PAIRS,
            "coverage_z": COVERAGE_Z,
            "implausibility_cut": self.implausibility_cut,
            "groups": [group.as_json() for group in self.groups],
            "false_exclusion": {
                **self.false_exclusion.as_json(),
                "runs_without_value": self.runs_without_value,
            },
            "columns": [column.as_json() for column in self.columns],
        }


def _finite_or_none(value: float) -> float | None:
    return float(value) if math.isfinite(value) else None


def _judge(value: float, threshold: float | None, at_most: bool, judged: bool) -> bool | None:
    """Pass/fail of a value against a threshold: at or below it when ``at_most``, else at or
    above it; None when there is no threshold, the value is NaN or ``judged`` is False."""
    if threshold is None or not judged or math.isnan(value):
        return None
    return bool(value <= threshold) if at_most else bool(value >= threshold)


def _implausibility_scores(I: np.ndarray, present: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Per run, the second-largest ``I`` over its columns with a value (the largest with one), and
    whether it has any; ``I`` and ``present`` of shape (runs, columns)."""
    ranked = -np.sort(-np.where(present, I, -np.inf), axis=1)
    count = present.sum(axis=1)
    if ranked.shape[1] >= 2:
        score = np.where(count >= 2, ranked[:, 1], ranked[:, 0])
    else:
        score = ranked[:, 0]
    return score, count >= 1


def _false_exclusion(
    I: np.ndarray, present: np.ndarray, cut: float, threshold: float | None, judged: bool
) -> tuple[Measure, int]:
    """(ii) over the given columns: the Measure and the runs without a value."""
    score, has_value = _implausibility_scores(I, present)
    denominator = int(has_value.sum())
    count = int(np.sum(has_value & (score >= cut)))
    value = count / denominator if denominator else math.nan
    passed = _judge(value, threshold, at_most=True, judged=judged)
    measure = Measure(value, denominator, count, threshold if judged else None, passed)
    return measure, int(has_value.size - denominator)


def clustered_ratio_interval(
    covered: Sequence[float], totals: Sequence[float]
) -> tuple[float, tuple[float, float] | None]:
    """A ratio of clustered counts and its 95% interval.

    Cluster r (a run, whose pairs are correlated) has ``c_r`` of its ``n_r`` pairs counted (covered,
    say); a cluster with no pair is left out. The ratio is ``p = sum c_r / sum n_r``, its variance
    the cluster-robust ``R / (R - 1) sum (c_r - p n_r)^2 / (sum n_r)^2`` over the R clusters left,
    and the interval ``p +/- 1.96 sd`` (:data:`INTERVAL_Z`) clipped to [0, 1].

    Args:
        covered: ``c_r`` per cluster.
        totals: ``n_r`` per cluster, the same length.

    Returns:
        ``p`` (NaN with no pair) and the interval (None below two clusters with a pair).

    Raises:
        ValueError: If the two are not one-dimensional of one length.
    """
    c = np.asarray(covered, dtype=np.float64)
    n = np.asarray(totals, dtype=np.float64)
    if c.ndim != 1 or c.shape != n.shape:
        raise ValueError(f"covered of shape {c.shape}, totals of shape {n.shape}")
    c, n = c[n > 0], n[n > 0]
    total = float(n.sum())
    if not total:
        return math.nan, None
    p = float(c.sum()) / total
    clusters = len(n)
    if clusters < 2:
        return p, None
    variance = clusters / (clusters - 1) * float(np.sum((c - p * n) ** 2)) / total**2
    half = INTERVAL_Z * math.sqrt(variance)
    return p, (max(0.0, p - half), min(1.0, p + half))


def compute_measures(
    columns: Sequence[TargetColumn],
    Y: Any,
    V: Any,
    mean: Any,
    var_emu: Any,
    nugget: Any,
    sigma_obs: Any,
    sigma_disc: Any,
    cut: float,
    thresholds: Thresholds | None = None,
    *,
    runs: Sequence[Any] | None = None,
) -> Measures:
    """The validation measures of the module docstring, on arrays.

    Args:
        columns: The usable masked columns, in order.
        Y: The held-out values, shape (runs, columns), NaN where a run has none.
        V: Their noise variances, the same shape.
        mean: The emulator's mean at each run's point, the same shape.
        var_emu: Its latent variance there, the same shape.
        nugget: Its nugget variance per column, shape (columns,).
        sigma_obs: The target's sigma per column, shape (columns,).
        sigma_disc: The discrepancy sigma per column, shape (columns,).
        cut: The implausibility cut (> 0).
        thresholds: The pass/fail thresholds, or None.
        runs: Each row's run key, which clusters the intervals (None: each row its own run).

    Raises:
        ValueError: If the shapes disagree (``runs`` not one key per row among them), the cut is
            not positive, a term where a value is present is not finite, a variance or sigma is
            negative, or a predictive variance is not positive (a fault of the caller, not a
            refused input).
    """
    Y = np.asarray(Y, dtype=np.float64)
    if Y.ndim != 2 or Y.shape[1] != len(columns):
        raise ValueError(f"values of shape {Y.shape} for {len(columns)} columns")
    arrays = {name: np.asarray(a, dtype=np.float64) for name, a in (("V", V), ("mean", mean))}
    arrays["var_emu"] = np.asarray(var_emu, dtype=np.float64)
    per_column = {
        name: np.asarray(a, dtype=np.float64)
        for name, a in (("nugget", nugget), ("sigma_obs", sigma_obs), ("sigma_disc", sigma_disc))
    }
    for name, array in arrays.items():
        if array.shape != Y.shape:
            raise ValueError(f"{name} of shape {array.shape}, values of shape {Y.shape}")
    for name, array in per_column.items():
        if array.shape != (Y.shape[1],):
            raise ValueError(f"{name} of shape {array.shape}, expected ({Y.shape[1]},)")
        if not np.all(np.isfinite(array)) or np.any(array < 0):
            raise ValueError(f"{name} must be finite and non-negative, found {array}")
    if not (math.isfinite(cut) and cut > 0):
        raise ValueError(f"implausibility cut {cut!r} must be positive")
    keys = list(range(Y.shape[0])) if runs is None else list(runs)
    if len(keys) != Y.shape[0]:
        raise ValueError(f"{len(keys)} run keys for {Y.shape[0]} rows")
    index_of = {key: r for r, key in enumerate(dict.fromkeys(keys))}
    cluster = np.array([index_of[key] for key in keys], dtype=np.int64)
    present = np.isfinite(Y)
    V, mean, var_emu = arrays["V"], arrays["mean"], arrays["var_emu"]
    for name, array in (("V", V), ("mean", mean), ("var_emu", var_emu)):
        if not np.all(np.isfinite(array[present])):
            raise ValueError(f"{name} is not finite where a held-out value is present")
    if np.any(V[present] < 0) or np.any(var_emu[present] < 0):
        raise ValueError("a variance is negative where a held-out value is present")
    total = var_emu + per_column["nugget"][None, :] + V
    if np.any(total[present] <= 0):
        raise ValueError("a predictive variance is not positive where a value is present")
    residual = np.where(present, Y - mean, np.nan)
    sd = np.sqrt(np.where(present, total, np.nan))
    z = residual / sd
    covered = present & (np.abs(np.nan_to_num(z, nan=np.inf)) < COVERAGE_Z)
    full = total + per_column["sigma_obs"][None, :] ** 2 + per_column["sigma_disc"][None, :] ** 2
    I = np.abs(residual) / np.sqrt(np.where(present, full, np.nan))
    limits = thresholds or Thresholds()

    reports = []
    for k, column in enumerate(columns):
        pairs = int(present[:, k].sum())
        sharpness = math.nan
        if pairs:
            rms_sd = math.sqrt(float(np.mean(total[present[:, k], k])))
            rms_residual = math.sqrt(float(np.mean(residual[present[:, k], k] ** 2)))
            sharpness = rms_sd / rms_residual if rms_residual > 0 else math.inf
        reports.append(
            ColumnReport(
                column=column,
                pairs=pairs,
                missing=int(Y.shape[0] - pairs),
                failures=int(pairs - covered[:, k].sum()),
                median_sd=float(np.median(sd[present[:, k], k])) if pairs else math.nan,
                sharpness=sharpness,
                sigma_obs=float(per_column["sigma_obs"][k]),
                sigma_disc=float(per_column["sigma_disc"][k]),
            )
        )

    groups = []
    for group in dict.fromkeys(column.group for column in columns):
        index = [k for k, column in enumerate(columns) if column.group == group]
        mask = present[:, index]
        pairs = int(mask.sum())
        usable = pairs >= MIN_GROUP_PAIRS
        inside = int(covered[:, index].sum())
        coverage = inside / pairs if pairs else math.nan
        _, interval = clustered_ratio_interval(
            np.bincount(cluster, weights=covered[:, index].sum(axis=1), minlength=len(index_of)),
            np.bincount(cluster, weights=mask.sum(axis=1), minlength=len(index_of)),
        )
        widths = [reports[k].sharpness for k in index if reports[k].pairs]
        sharpness = max(widths) if widths else math.nan
        information, without = _false_exclusion(I[:, index], mask, cut, None, judged=False)
        groups.append(
            GroupReport(
                group=group,
                labels=tuple(columns[k].label for k in index),
                pairs=pairs,
                missing=int(mask.size - pairs),
                usable=usable,
                coverage=Measure(
                    coverage,
                    pairs,
                    inside,
                    limits.coverage,
                    _judge(coverage, limits.coverage, at_most=False, judged=usable),
                    interval,
                ),
                sharpness=Measure(
                    sharpness,
                    pairs,
                    None,
                    limits.sharpness,
                    _judge(sharpness, limits.sharpness, at_most=True, judged=usable),
                ),
                false_exclusion=information,
                runs_without_value=without,
            )
        )
    joint, without = _false_exclusion(I, present, cut, limits.false_exclusion, judged=True)
    eligible = cluster[present.any(axis=1)]  # the rows (ii) is over: independent when distinct
    if joint.denominator and len(np.unique(eligible)) == len(eligible):
        exact = binomtest(joint.count, joint.denominator).proportion_ci(method="exact")
        joint = replace(joint, interval=(float(exact.low), float(exact.high)))
    return Measures(
        groups=tuple(groups),
        false_exclusion=joint,
        runs_without_value=without,
        columns=tuple(reports),
        implausibility_cut=float(cut),
        thresholds=thresholds,
    )


@dataclass(frozen=True)
class Verdict:
    """The judgment of a validation against its fit's criterion (:func:`judge`).

    Attributes:
        status: ``"pass"`` when every clause passed, else ``"fail"``.
        marginal: Whether it passed with a marginal clause.
        clauses: Each judged clause in order, as ``{"clause", "group", "column", "value",
            "threshold", "passed", "marginal"}``: ``clause`` one of ``group`` (value the group's
            pairs, threshold :data:`MIN_GROUP_PAIRS`), ``coverage``, ``sharpness`` (naming its
            column's label), ``false_exclusion`` and ``runs`` (value the distinct held-out run
            keys); ``group`` and ``column`` null where they do not apply; a non-finite value null.
    """

    status: str
    marginal: bool
    clauses: tuple[dict[str, Any], ...]

    def as_json(self) -> dict[str, Any]:
        """The verdict as JSON-able data."""
        return {
            "status": self.status,
            "marginal": self.marginal,
            "clauses": [dict(clause) for clause in self.clauses],
        }

    def text(self) -> str:
        """The status, then each failed and each marginal clause by name (clause, group, column)."""

        def named(clauses) -> str:
            return ", ".join(
                " ".join(str(c[key]) for key in ("clause", "group", "column") if c[key] is not None)
                for c in clauses
            )

        failed = named(c for c in self.clauses if not c["passed"])
        marginal = named(c for c in self.clauses if c["marginal"])
        parts = ([f"failed: {failed}"] if failed else []) + (
            [f"marginal: {marginal}"] if marginal else []
        )
        return self.status + (f" ({'; '.join(parts)})" if parts else "")


def judge(measures: Measures, block: ValidationBlock, groups: Sequence[str], runs: int) -> Verdict:
    """The verdict of ``measures`` under ``block`` (see the module docstring).

    Args:
        measures: The validation's measures.
        block: The fit definition's criterion.
        groups: The fitted groups (the ``Column.group`` of the fit's masked columns), in order;
            one absent from ``measures`` fails its ``group`` clause.
        runs: The distinct held-out run keys.

    Returns:
        The verdict; with no pair in ``measures``, only the ``group`` clauses.
    """
    clauses: list[dict[str, Any]] = []

    def add(clause, value, threshold, passed, crosses=False, group=None, column=None) -> None:
        clauses.append(
            {
                "clause": clause,
                "group": group,
                "column": column,
                "value": value if isinstance(value, int) else _finite_or_none(value),
                "threshold": threshold,
                "passed": bool(passed),
                "marginal": bool(passed and crosses),
            }
        )

    reports = {report.group: report for report in measures.groups}
    for group in groups:
        report = reports.get(group)
        usable = report is not None and report.usable
        add("group", report.pairs if report else 0, MIN_GROUP_PAIRS, usable, group=group)
        if not usable:
            continue
        coverage = report.coverage
        crosses = coverage.interval is not None and coverage.interval[0] < block.coverage_min
        passed = coverage.value >= block.coverage_min
        add("coverage", coverage.value, block.coverage_min, passed, crosses, group=group)
        for column in measures.columns:
            if column.column.group == group and column.pairs >= MIN_GROUP_PAIRS:
                passed = column.sharpness <= block.sharpness_max
                add(
                    "sharpness",
                    column.sharpness,
                    block.sharpness_max,
                    passed,
                    group=group,
                    column=column.column.label,
                )
    if any(column.pairs for column in measures.columns):
        joint = measures.false_exclusion
        limit = block.false_exclusion_max
        crosses = joint.interval is not None and joint.interval[1] > limit
        add("false_exclusion", joint.value, limit, joint.value <= limit, crosses)
        add("runs", runs, block.min_runs, runs >= block.min_runs)
    status = "pass" if all(clause["passed"] for clause in clauses) else "fail"
    marginal = status == "pass" and any(clause["marginal"] for clause in clauses)
    return Verdict(status, marginal, tuple(clauses))


@dataclass(frozen=True)
class DroppedColumn:
    """A masked column validation cannot use.

    Attributes:
        statistic: Its statistic.
        label: Its label.
        reason: :data:`NOT_EMULATED`, :data:`NOT_SUPPORTED` (with the emulator's reason) or
            :data:`NO_HELD_OUT_VALUE`.
    """

    statistic: str
    label: str
    reason: str


@dataclass(frozen=True)
class Validation:
    """One validation of a saved emulator on a held-out set (see the module docstring).

    Attributes:
        emulator: The emulator id.
        held_out_set: The held-out design set.
        fit: The fit definition.
        reducer_set_identity: The reducer-set identity of the emulator and the held-out runs.
        runs: The held-out rows, in order.
        excluded: The held-out design rows excluded, with their reasons.
        declared, emulated, with_real_data: The masked columns' denominators.
        dropped: The masked columns validation cannot use, with their reasons.
        measures: The measures.
        verdict: The verdict under the fit's criterion, or None when it declares none.
    """

    emulator: str
    held_out_set: str
    fit: FitDefinition = field(repr=False)
    reducer_set_identity: str
    runs: tuple[TrainingRun, ...]
    excluded: tuple[ExcludedRun, ...]
    declared: int
    emulated: int
    with_real_data: int
    dropped: tuple[DroppedColumn, ...]
    measures: Measures
    verdict: Verdict | None

    @property
    def keys(self) -> tuple[str, ...]:
        """The held-out run keys, in first-appearance order."""
        return tuple(dict.fromkeys(run.key for run in self.runs))

    def as_json(self) -> dict[str, Any]:
        """The validation record's content (:func:`validation_path`)."""
        block = self.fit.validation
        return {
            "format_version": FORMAT_VERSION,
            "emulator": self.emulator,
            "held_out_set": self.held_out_set,
            "fit_definition": {
                "name": self.fit.name,
                "source": str(self.fit.source),
                "identity": self.fit.identity,
                "implausibility_cut": self.fit.implausibility_cut,
            },
            "reducer_set_identity": self.reducer_set_identity,
            "held_out": {
                "keys": list(self.keys),
                "runs": [{"key": r.key, "set": r.set, "row_id": r.row_id} for r in self.runs],
                "excluded": [
                    {"set": e.set, "row_id": e.row_id, "keys": list(e.keys), "reason": e.reason}
                    for e in self.excluded
                ],
            },
            "masked_columns": {
                "declared": self.declared,
                "emulated": self.emulated,
                "with_real_data": self.with_real_data,
                "dropped": [
                    {"statistic": d.statistic, "label": d.label, "reason": d.reason}
                    for d in self.dropped
                ],
            },
            "measures": self.measures.as_json(),
            "thresholds": None if block is None else block.as_json(),
            "verdict": None if self.verdict is None else self.verdict.as_json(),
        }


def _current_reducer_identity(spec: CalibrationSpec) -> str:
    try:
        return reducer_set_identity(spec, load_mimic_helpers(spec.repo_root))
    except StatisticError as exc:
        raise ValidationError(str(exc)) from exc


def _training_executable(emulator: MultiEmulator, spec: CalibrationSpec, store: Path) -> str | None:
    """The executable SHA-256 of the runs an emulator was trained on, from their store records.

    The emulator's recorded training sets are read again through
    :func:`mimic_bench.training.training_data`, and the runs that read gives (key, set and row id,
    in order) must be exactly the emulator's recorded training runs: only then is its one
    executable (None when the records give none) theirs. A store changed since the fit (a run
    added, re-run or removed, so a row now has another usable run or none) is refused rather than
    read for another run's executable.

    Raises:
        ValidationError: If the emulator records no training set or runs, its training sets can
            no longer be read (a :class:`~mimic_bench.training.TrainingError` or
            :class:`~mimic_bench.design.SobolDesignError` of the re-read, named), or the re-read
            gives other runs than the recorded ones.
    """
    record = emulator.training
    sets = [str(name) for name in record.get("sets") or []]
    runs = record.get("runs")
    if not sets or not isinstance(runs, list) or not runs:
        raise ValidationError(
            f"emulator {emulator.identity} records no training sets and runs, so the executable "
            "of its training runs cannot be read and the validation is refused"
        )
    try:
        recorded = [(str(run["key"]), str(run["set"]), str(run["row_id"])) for run in runs]
    except (KeyError, TypeError) as exc:
        raise ValidationError(
            f"emulator {emulator.identity}: a recorded training run is malformed ({exc!r}), so "
            "the executable of its training runs cannot be read and the validation is refused"
        ) from exc
    try:
        data = training_data(spec, store, sets, columns=list(emulator.supported))
    except (TrainingError, SobolDesignError) as exc:
        raise ValidationError(
            f"emulator {emulator.identity}: its training sets {sets} can no longer be read from "
            f"the store ({exc}), so the executable of its training runs cannot be shown and the "
            "validation is refused"
        ) from exc
    now = [(run.key, run.set, run.row_id) for run in data.runs]
    if now != recorded:
        raise ValidationError(
            f"emulator {emulator.identity}: its training sets {sets} now give {len(now)} usable "
            f"row(s), not its {len(recorded)} recorded training run rows "
            f"({training_run_changes(recorded, data)}), so the store no longer shows the runs it "
            "was trained on and the executable of its training runs cannot be shown: the "
            "validation is refused (refit it on the store as it stands)"
        )
    return data.executable_sha256


MAX_NAMED_ROWS = 10
"""The most rows a refusal of changed training runs names, the rest counted."""


def training_run_changes(recorded: Sequence[tuple[str, str, str]], data: TrainingData) -> str:
    """Each training row whose run differs between the emulator's record and a re-read of its
    sets, as ``<set>/<row id>: recorded <key> | none, now <key> | excluded (<reason>: <keys>)``,
    in the recorded order and then the re-read's; at most :data:`MAX_NAMED_ROWS` named, the rest
    counted. When no row's run differs (only the order does), it says so."""
    was = {(set_name, row_id): key for key, set_name, row_id in recorded}
    runs = {(run.set, run.row_id): run.key for run in data.runs}
    excluded = {(entry.set, entry.row_id): entry for entry in data.excluded}
    rows = list(dict.fromkeys([*was, *runs]))
    lines = []
    for row in rows:
        if was.get(row) == runs.get(row):
            continue
        if row in runs:
            now = runs[row]
        elif row in excluded:
            entry = excluded[row]
            now = f"excluded ({entry.reason}: {', '.join(entry.keys) or 'no run'})"
        else:
            now = "not a row of the set"
        lines.append(f"{row[0]}/{row[1]}: recorded {was.get(row, 'none')}, now {now}")
    if not lines:
        return "the same runs in another order"
    named = "; ".join(lines[:MAX_NAMED_ROWS])
    more = len(lines) - MAX_NAMED_ROWS
    return named + (f"; and {more} more row(s)" if more > 0 else "")


def validate_emulator(
    emulator: MultiEmulator,
    spec: CalibrationSpec,
    store: Path,
    held_out_set: str,
    fit: FitDefinition,
) -> Validation:
    """Validate ``emulator`` on the held-out set's runs through ``fit`` (the caller holds the
    store lock), and judge it when ``fit`` declares a criterion.

    Raises:
        ValidationError: If the emulator's recorded reducer-set identity differs from the spec's
            current one, the held-out inputs are not the emulator's, a held-out run's key is among
            the emulator's training keys (naming it), the store no longer shows the emulator's
            training runs (:func:`_training_executable`), the held-out runs were made by another
            executable than its training runs (naming both), or, when ``fit`` declares no
            criterion, no masked column is usable (with one, that is a failed verdict).
        TrainingError, SobolDesignError: If the held-out set or its data is refused (no usable
            row, or runs of more than one executable, say).
        ExtensionError: If a column transform breaks its contract.
    """
    current = _current_reducer_identity(spec)
    if emulator.reducer_set_identity != current:
        raise ValidationError(
            f"emulator {emulator.identity}: fitted under reducer set "
            f"{emulator.reducer_set_identity}, but the spec {spec.source} now gives reducer set "
            f"{current} (a changed statistic, reduction code or extension file); its training "
            "runs are not this spec's, so it is refused: refit it"
        )
    columns_by_id = {column_id(column): column for column in emulator.columns}
    supported = set(emulator.supported)
    unsupported = {column_id(entry.column): entry.reason for entry in emulator.unsupported}
    masked = []
    dropped = []
    for statistic in fit.statistics:
        for observed in statistic.observed:
            name = column_id(observed.column)
            if name not in columns_by_id:
                dropped.append(DroppedColumn(*name, NOT_EMULATED))
            elif name not in supported:
                reason = f"{NOT_SUPPORTED} ({unsupported.get(name, 'unknown')})"
                dropped.append(DroppedColumn(*name, reason))
            else:
                masked.append((name, observed.sigma, statistic.sigma_disc))
    declared = len(masked) + len(dropped)
    emulated = len(masked)
    if not masked and fit.validation is None:
        raise ValidationError(
            f"{fit.source}: none of the fit definition's {declared} masked column(s) is "
            f"supported by emulator {emulator.identity}, so there is nothing to validate"
        )

    data = training_data(spec, store, [held_out_set], columns=list(emulator.supported))
    if tuple(data.inputs) != tuple(emulator.inputs):
        raise ValidationError(
            f"held-out set {held_out_set!r}: inputs {list(data.inputs)} are not emulator "
            f"{emulator.identity}'s {list(emulator.inputs)}"
        )
    training_keys = set(emulator.training.get("keys") or [])
    overlap = [key for key in data.keys if key in training_keys]
    if overlap:
        raise ValidationError(
            f"held-out set {held_out_set!r}: run(s) {overlap} are among emulator "
            f"{emulator.identity}'s training runs; a held-out run is never one the emulator was "
            "fitted to, so the validation is refused"
        )
    trained_with = _training_executable(emulator, spec, store)
    if data.executable_sha256 != trained_with:
        raise ValidationError(
            f"held-out set {held_out_set!r}: its runs were made by executable SHA-256 "
            f"{data.executable_sha256 or 'unrecorded'}, but emulator {emulator.identity}'s "
            f"training runs by {trained_with or 'unrecorded'}; an emulator is validated only on "
            "runs of the executable it was trained on, so the validation is refused"
        )
    index = {column_id(column): k for k, column in enumerate(data.columns)}
    usable = []
    for name, sigma_obs, sigma_disc in masked:
        if np.any(np.isfinite(data.Y[:, index[name]])):
            usable.append((name, sigma_obs, sigma_disc))
        else:
            dropped.append(DroppedColumn(*name, NO_HELD_OUT_VALUE))
    if not usable and fit.validation is None:
        raise ValidationError(
            f"held-out set {held_out_set!r}: no held-out run has a value in any of the "
            f"{emulated} emulated masked column(s) of {fit.source}, so there is nothing to "
            "validate"
        )
    # Every emulated masked column is measured: one without a held-out value has no pair (and its
    # sharpness is NaN) but is reported beside its drop reason.
    names = [name for name, _, _ in masked]
    picks = [index[name] for name in names]
    keys = [run.key for run in data.runs]
    if masked:
        prediction = emulator.predict(data.X, columns=names)
        measures = compute_measures(
            [data.columns[k] for k in picks],
            data.Y[:, picks],
            data.V[:, picks],
            prediction.mean,
            prediction.var_emu,
            prediction.nugget,
            [sigma for _, sigma, _ in masked],
            [disc for _, _, disc in masked],
            fit.implausibility_cut,
            runs=keys,
        )
    else:  # a failed verdict: no column, every measure undefined
        nothing = Measure(math.nan, 0, 0)
        measures = Measures((), nothing, len(keys), (), fit.implausibility_cut, None)
    verdict = None
    if fit.validation is not None:
        groups = dict.fromkeys(
            observed.column.group for statistic in fit.statistics for observed in statistic.observed
        )
        verdict = judge(measures, fit.validation, list(groups), len(set(keys)))
    return Validation(
        emulator=str(emulator.identity),
        held_out_set=held_out_set,
        fit=fit,
        reducer_set_identity=current,
        runs=tuple(data.runs),
        excluded=tuple(data.excluded),
        declared=declared,
        emulated=emulated,
        with_real_data=len(usable),
        dropped=tuple(dropped),
        measures=measures,
        verdict=verdict,
    )


def validation_directory(store: Path, emulator: str, fit_identity: str) -> Path:
    """``<store>/emulators/<id>/validation/<full fit identity>``: the records of one fit."""
    return Path(store) / EMULATORS / emulator / "validation" / fit_identity


def validation_path(store: Path, emulator: str, held_out_set: str, fit_identity: str) -> Path:
    """``<store>/emulators/<id>/validation/<full fit identity>/<SET>.json``: one record per
    held-out set and fit definition, apart from the legacy ``validation-<SET>.json`` files."""
    return validation_directory(store, emulator, fit_identity) / f"{held_out_set}.json"


def write_validation(result: Validation, store: Path) -> tuple[Path, bool]:
    """Write ``result`` atomically (the caller holds the store lock); return the path and whether
    an earlier validation of the same set under the same fit definition was replaced."""
    path = validation_path(store, result.emulator, result.held_out_set, result.fit.identity)
    replaced = path.exists()
    _write_json(path, result.as_json())
    return path, replaced


def _refuse_constant(constant: str) -> Any:
    raise ValueError(f"{constant} is not strict JSON")


def _gate_record(path: Path, emulator: str, fit_identity: str) -> dict[str, Any]:
    """One record under a fit's directory as the gate reads it.

    Raises:
        ValidationError: If the file is unreadable, not strict JSON (a bare ``NaN`` or
            ``Infinity`` is refused, as the writer refuses them), not a format-2 record of this
            emulator, held-out set (its file name) and fit identity, or its verdict's status is
            neither ``pass`` nor ``fail`` or its ``marginal`` is not a JSON boolean.
    """
    try:
        data = path.read_bytes()
        document = json.loads(data, parse_constant=_refuse_constant)
    except (OSError, ValueError) as exc:
        raise ValidationError(f"{path}: cannot be read as a validation record ({exc})") from exc
    fit = document.get("fit_definition") if isinstance(document, dict) else None
    verdict = document.get("verdict") if isinstance(document, dict) else None
    if not isinstance(document, dict) or document.get("format_version") != FORMAT_VERSION:
        raise ValidationError(f"{path}: not a format {FORMAT_VERSION} validation record")
    if document.get("emulator") != emulator:
        raise ValidationError(f"{path}: a record of emulator {document.get('emulator')!r}")
    if document.get("held_out_set") != path.stem:
        raise ValidationError(f"{path}: a record of held-out set {document.get('held_out_set')!r}")
    if not isinstance(fit, dict) or fit.get("identity") != fit_identity:
        raise ValidationError(f"{path}: a record of another fit definition identity")
    status = verdict.get("status") if isinstance(verdict, dict) else None
    if status not in ("pass", "fail"):
        raise ValidationError(f"{path}: the verdict's status is {status!r}, not pass or fail")
    marginal = verdict.get("marginal")
    if not isinstance(marginal, bool):
        raise ValidationError(f"{path}: the verdict's marginal is {marginal!r}, not true or false")
    return {
        "set": path.stem,
        "file": path.name,
        "sha256": hashlib.sha256(data).hexdigest(),
        "verdict": status,
        "marginal": marginal,
    }


def emulator_gate(
    store: Path,
    emulator_id: str,
    fit: FitDefinition,
    *,
    allow_unvalidated: bool = False,
    report: Callable[[str], None] = print,
) -> dict[str, Any]:
    """The validation a command that uses an emulator under ``fit`` states, and refuses without.

    A fit with no ``validation`` block is ``not judged`` and no file is read. Otherwise the
    records under ``validation/<full fit identity>/`` are read (a legacy ``validation-<SET>.json``
    never is); the status is ``passed`` when one passes and none fails, so validating on further
    sets does not admit an emulator that failed one. Any other state is refused, unless
    ``allow_unvalidated``, which records ``overridden`` and why. The caller holds the store lock.

    Returns:
        ``{"status", "records": [{"set", "file", "sha256", "verdict", "marginal"}], "reason"}``,
        ``reason`` ("no record" or "a failed record") only when overridden. One line is reported.

    Raises:
        ValidationError: If a record is refused, or the emulator has no passing record or a
            failed one and ``allow_unvalidated`` is not given.
    """
    if fit.validation is None:
        report("emulator validation: not judged (the fit declares no validation criterion)")
        return {"status": "not judged", "records": []}
    directory = validation_directory(store, emulator_id, fit.identity)
    paths = sorted(directory.glob("*.json")) if directory.is_dir() else []
    records = [_gate_record(path, emulator_id, fit.identity) for path in paths]
    failed = any(record["verdict"] == "fail" for record in records)
    if records and not failed:
        passing = ", ".join(f"{r['file']} (sha256 {r['sha256'][:12]})" for r in records)
        report(f"emulator validation: passed by {passing}")
        return {"status": "passed", "records": records}
    reason = "a failed record" if failed else "no record"
    if allow_unvalidated:
        report(f"emulator validation: OVERRIDDEN (--allow-unvalidated): {reason}")
        return {"status": "overridden", "records": records, "reason": reason}
    found = ", ".join(f"{r['file']} {r['verdict']}" for r in records) or "none"
    if failed:
        remedy = "validating on further sets does not admit it; only --allow-unvalidated runs it"
    else:
        remedy = f"run `emulate --emulator {emulator_id} --validate <set> --fit {fit.source}`"
    raise ValidationError(
        f"emulator {emulator_id}: fit definition {fit.name!r} ({fit.identity}) declares a "
        f"validation criterion and the emulator has {reason} under it (records: {found}); {remedy}"
    )


def recorded_verdicts(store: Path, emulator_id: str) -> list[str]:
    """One line per validation record of an emulator, never refusing: the held-out set, the first
    12 hex digits of the fit identity (a fit-keyed record) and ``pass`` or ``fail``, read by the
    gate's own checks (:func:`_gate_record`), or ``not judged`` with the reason for a record the
    gate cannot trust. A legacy ``validation-<SET>.json`` has no verdict and is not read."""
    root = Path(store) / EMULATORS / emulator_id
    lines = []
    for path in sorted(root.glob("validation/*/*.json")):
        try:
            judged = _gate_record(path, emulator_id, path.parent.name)["verdict"]
        except ValidationError as exc:
            judged = f"not judged ({str(exc).removeprefix(f'{path}: ')})"
        lines.append(f"held-out set {path.stem}, fit {path.parent.name[:12]}: {judged}")
    for path in sorted(root.glob("validation-*.json")):
        lines.append(f"held-out set {path.stem.removeprefix('validation-')}: not judged")
    return lines


def _measure_text(measure: Measure, what: str) -> str:
    value = "n/a" if math.isnan(measure.value) else f"{measure.value:.3f}"
    if measure.count is None:
        text = f"{value} (over {measure.denominator} {what})"
    else:
        text = f"{value} ({measure.count} of {measure.denominator} {what})"
    if measure.passed is not None:
        verdict = "pass" if measure.passed else "FAIL"
        text += f" [{verdict}, threshold {measure.threshold:g}]"
    return text


def report_validation(result: Validation, path: Path, replaced: bool, report: Callable) -> None:
    """Print a validation: the held-out runs, the columns, the measures per group with their
    denominators, the joint false exclusion, the per-bin failures, widths and sharpness, and the
    verdict."""
    measures = result.measures
    report(
        f"validation of emulator {result.emulator} on held-out set {result.held_out_set!r} with "
        f"fit definition {result.fit.name!r} ({result.fit.identity[:12]}): {len(result.runs)} "
        f"rows from {len(result.keys)} runs, {len(result.excluded)} rows excluded"
    )
    for entry in result.excluded:
        report(f"  excluded {entry.set} {entry.row_id}: {entry.reason}")
    report(
        f"masked columns: declared {result.declared}, emulated {result.emulated}, with real data "
        f"{result.with_real_data}"
    )
    for entry in result.dropped:
        report(f"  dropped {entry.statistic} {entry.label}: {entry.reason}")
    for group in measures.groups:
        state = "usable" if group.usable else f"not usable (fewer than {MIN_GROUP_PAIRS} pairs)"
        report(f"group {group.group}: {group.pairs} pairs, {group.missing} missing, {state}")
        report(f"  coverage |z| < {COVERAGE_Z:g}: {_measure_text(group.coverage, 'pairs')}")
        widest = max(
            (c for c in measures.columns if c.column.group == group.group and c.pairs),
            key=lambda c: c.sharpness,
            default=None,
        )
        if widest is None:
            report("  sharpness: n/a (no column with a pair)")
        else:
            report(
                f"  sharpness: {widest.sharpness:.3f} (largest column, {widest.column.label}, "
                f"over its {widest.pairs} pairs)"
            )
        report(
            "  false exclusion (information): "
            f"{_measure_text(group.false_exclusion, 'runs')}, {group.runs_without_value} runs "
            "without a value"
        )
    report(
        f"false exclusion (joint over {result.with_real_data} columns, cut "
        f"{measures.implausibility_cut:g}): {_measure_text(measures.false_exclusion, 'runs')}, "
        f"{measures.runs_without_value} runs without a value excluded"
    )
    report("per bin (pairs, missing, failures |z| >= 2, median predictive sd, sharpness):")
    for column in measures.columns:
        width = "n/a" if math.isnan(column.median_sd) else f"{column.median_sd:.4g}"
        sharpness = "n/a" if math.isnan(column.sharpness) else f"{column.sharpness:.3f}"
        report(
            f"  {column.column.statistic} {column.column.label}: {column.pairs}, "
            f"{column.missing}, {column.failures}, {width}, {sharpness}"
        )
    verdict = result.verdict
    judged = verdict.text() if verdict else "not judged (the fit declares no validation criterion)"
    report(f"validation verdict: {judged}")
    report(f"{'replaced' if replaced else 'wrote'} {path}")


def check_validation_request(
    spec_path: Path, repo_root: Path, held_out_set: str, fit_path: Path, train_sets: Sequence[str]
) -> None:
    """Refuse, before a fit, a validation that cannot be made: an invalid spec or fit definition,
    a held-out set that is neither one of the spec's nor a stored proposed set the store's
    resolver accepts (:func:`mimic_bench.store_designs.stored_design`, read holding the store lock),
    or one among the training sets.

    Raises:
        CalibrationSpecError, MetadataError, ExtensionError: If the spec is refused.
        FitDefinitionError: If the fit definition is refused.
        SobolDesignError: If the held-out set name is neither the spec's nor an accepted stored
            proposed set.
        StoreLockedError: If a proposed set must be read and the store is locked.
        ValidationError: If the held-out set is a training set.
    """
    spec = load_calibration_spec(Path(spec_path), Path(repo_root))
    load_fit_definition(Path(fit_path), spec)
    check_set_name(spec, held_out_set)
    if held_out_set in spec_set_names(spec):
        sobol_design(spec, held_out_set)  # a spec set is checked as it always was: rebuilt
    elif spec.store.is_dir():
        with StoreLock(spec.store):
            stored_design(spec, spec.store, held_out_set)
    else:
        stored_design(spec, spec.store, held_out_set)  # refuses: the store holds nothing
    if held_out_set in set(train_sets):
        raise ValidationError(
            f"held-out set {held_out_set!r} is among the training sets {list(train_sets)}; a "
            "held-out run is never one the emulator is fitted to"
        )


def validate_command(
    spec_path: Path,
    repo_root: Path,
    emulator_id: str,
    held_out_set: str,
    fit_path: Path,
    *,
    report: Callable[[str], None] = print,
) -> int:
    """Run ``emulate --validate``: validate a stored emulator on a held-out set, judge it when the
    fit definition declares a criterion, and write and print the measures and the verdict (see the
    module docstring). Returns 0 whatever the verdict.

    Raises:
        CalibrationSpecError, MetadataError, ExtensionError: If the spec is refused.
        FitDefinitionError: If the fit definition is refused.
        EmulatorError: If the emulator is unknown or fails verification.
        SobolDesignError, TrainingError: If the held-out set or its data is refused; the set is
            resolved by :func:`mimic_bench.training.training_data` through the store's resolver
            (:func:`mimic_bench.store_designs.stored_design`), so a stored proposed set is accepted.
        ValidationError: As :func:`validate_emulator`.
        StoreLockedError: If the store is locked.
    """
    spec = load_calibration_spec(Path(spec_path), Path(repo_root))
    fit = load_fit_definition(Path(fit_path), spec)
    store = spec.store
    if not store.is_dir():
        raise TrainingError(f"{store}: the spec's run store does not exist")
    check_set_name(spec, held_out_set)
    with StoreLock(store):
        emulator = load_emulator(store, emulator_id)
        result = validate_emulator(emulator, spec, store, held_out_set, fit)
        path, replaced = write_validation(result, store)
    report_validation(result, path, replaced, report)
    return 0
