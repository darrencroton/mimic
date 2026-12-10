"""The emulator's validation measures on a held-out set of real runs, through a fit definition.

A saved emulator (:mod:`mimic_bench.multi_emulator`) is judged on runs it was never fitted to: the
verified runs of a held-out design set (one of the spec's, or a stored proposed set), read by
:func:`mimic_bench.training.training_data` with the emulator's fixed column list (its supported
columns; no support screening). Only the columns a fit definition masks are judged
(:mod:`mimic_bench.fit_definition`), each pooled into its statistic group (``Column.group``). Use is
described in ``README.md``, *Commands* (``emulate --validate``).

A held-out *run* is one run key: the first row of a key is kept and a later row of the same run (one
that differs only in the inert coordinate, or a repeated posterior draw of a proposed set) is
excluded (:data:`REPEATS_RUN`), so the floors count distinct runs. A *pair* is a (run, column) pair
of a usable column; a pair whose held-out value is NaN is missing: excluded from every measure and
counted. A group is *usable* with at least :data:`MIN_GROUP_PAIRS` pairs; a smaller one is reported,
never judged against a threshold.

A masked column validation cannot use is listed with its reason (:class:`DroppedColumn`). The
denominators are *declared* (every masked column), *emulated* (supported by the emulator) and
*with real data* (emulated, with a held-out value). When none is emulated, or none has real data,
validation is a refused input (:class:`ValidationError`), unless the fit declares a criterion: the
record then holds a failed verdict.

With, for pair (run r, column k), the emulator's mean ``mu``, latent variance ``var_emu`` and
nugget at r's own parameter point, the held-out value ``y`` and its own noise variance ``V``, and
the predictive variance ``s^2 = var_emu + nugget + V``:

* (i) coverage, per group: the fraction of pairs with ``|z| < 2`` (:data:`COVERAGE_Z`),
  ``z = (y - mu) / s``. Its 95% interval is run-clustered (:func:`clustered_ratio_interval`; the
  pairs of one run key are correlated), None below two runs.
* (ii) false exclusion, joint over every usable masked column: the fraction of held-out runs whose
  own parameter point is implausible when the run's own values are the observations. Column k's
  implausibility is ``I_k = |mu_k - y_k| / sqrt(var_emu_k + nugget_k + V_k + sigma_obs_k^2 +
  sigma_disc_k^2)``: ``V_k`` is counted once (the model-side noise at the point and the
  pseudo-observation's own noise are one quantity), ``sigma_obs_k`` is the real target's sigma
  through the fit definition's ``observed`` (never from the run's values). A run is implausible
  when the second-largest ``I_k`` over its columns with a value (with one, that ``I_k``) is at
  least the fit definition's ``implausibility_cut``; a run with no such column is left out and
  counted. Its 95% interval is the exact (Clopper-Pearson) interval of the count, None when a run
  key repeats among the eligible rows (the rows are then not independent draws). The same rule
  within each group is information only, never judged.
* (iii) sharpness, per column: ``RMS(s) / RMS(y - mu)`` over its pairs (1 for an exact predictive
  variance; above 1 overcautious, below 1 overconfident; infinite when every residual is zero, NaN
  with no pair). A group's sharpness is the largest of its columns', so an overstated column
  cannot hide behind wide ones; it is descriptive.

Every measure is two-sided, whatever ``sense`` a fit statistic declares
(:func:`mimic_bench.fit_definition.sided`): it measures the emulator at a run's own point, which
does not depend on how a target is scored.

No threshold is built in, and :func:`compute_measures` judges nothing. The *verdict* (:func:`judge`)
is made when the fit definition declares a ``validation`` criterion
(:class:`~mimic_bench.fit_definition.ValidationBlock`), through clauses: per fitted group a
``group`` clause (failed when no masked column of it is usable or it has fewer than
:data:`MIN_GROUP_PAIRS` pairs), then for a usable group a ``coverage`` clause and, per masked
column of it, a ``sharpness`` clause (at or below ``sharpness_max``) and, when the criterion
declares ``sharpness_min``, a ``sharpness_min`` clause (at or above it), each failed whatever its
value when the column has fewer than :data:`MIN_COLUMN_PAIRS` pairs; then the joint
``false_exclusion`` clause and a ``runs`` clause (distinct held-out run keys at or above
``min_runs``). When the criterion declares ``substeps_bins: K`` and the emulator has a
``u_SubSteps`` input, the held-out runs are also partitioned into K bins of equal width in
``u_SubSteps`` (:func:`substeps_bins`), each measured alone, and per bin and fitted group a
``bin_group`` clause (failed below :data:`MIN_GROUP_PAIRS` pairs or with them from fewer than
:data:`MIN_COLUMN_PAIRS` distinct runs, so one run's many columns cannot carry a bin) and a
``bin_coverage`` clause are judged; with no ``u_SubSteps`` input the bins are not applied
(:data:`BINS_NOT_APPLIED`). A held-out set that leaves a bin with no run is a refused input, and
no record is written: it could not pass, and a failed record would block the emulator under the
fit (:func:`emulator_gate`), so a set whose runs all share one ``SubSteps`` is not validated under
such a fit. The point estimates are judged as declared; a passing clause is *marginal* when its
interval crosses its threshold, and a passing verdict with a marginal clause is marginal too. With
no masked column emulated, or none with real data, the verdict fails on the ``group`` clauses alone
(and, when it is judged in bins, the ``bin_group`` and ``bin_coverage`` clauses). A fit with no
criterion is not judged (the verdict is None).

The record is ``<store>/emulators/<id>/validation/<fit identity>/<SET>.json`` (the full
fit-definition identity), replaced atomically by a validation of the same set under the same fit. A
record of an earlier format (:data:`EARLIER_FORMATS`) is read as ``not judged``. The emulator file
records its training sets and runs but not their executable or inputs, so :func:`validate_emulator`
reads those from the store records (:func:`_training_origin`). Commands that use an emulator state
its validation through :func:`emulator_gate`.
"""

from __future__ import annotations

import hashlib
import math
import operator
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Callable, Sequence

import numpy as np
from mimic_bench.calibration_spec import CalibrationSpec, load_calibration_spec
from mimic_bench.component_contracts import TargetColumn
from mimic_bench.design import (
    SUBSTEPS_UNIT_COLUMN,
    SobolDesignError,
    sobol_design,
    spec_set_names,
)
from mimic_bench.fit_definition import FitDefinition, ValidationBlock, load_fit_definition
from mimic_bench.multi_emulator import EMULATORS, MultiEmulator, load_emulator
from mimic_bench.reduction import reducer_set_identity
from mimic_bench.store_designs import check_set_name, stored_design
from mimic_bench.store_files import StoreLock, _write_json, number, read_json_object
from mimic_bench.training import (
    ExcludedRun,
    TrainingData,
    TrainingError,
    TrainingRun,
    column_id,
    training_data,
)
from scipy.stats import binomtest

FORMAT_VERSION = 3
"""The version of the layout of a validation record, ``validation/<fit identity>/<SET>.json``."""

EARLIER_FORMATS = (2,)
"""The record formats an earlier bench wrote under a fit's directory. Their verdicts were reached
under an earlier rule (a column's sharpness judged only from :data:`MIN_GROUP_PAIRS` pairs), so the
gate admits none: such a record is ``not judged`` until its set is validated again."""

NOT_JUDGED = "not judged"
"""The verdict the gate reads from a record of an earlier format."""

MIN_GROUP_PAIRS = 200
"""The pairs a group needs to be usable: its coverage judged against a threshold."""

MIN_COLUMN_PAIRS = 30
"""The pairs a masked column of a usable group needs for its sharpness to be judged; below it the
column's sharpness clauses fail. Over n pairs the sharpness has a relative standard deviation of
about 1/sqrt(2n), 0.13 at 30, so a variance four times too large (sharpness near 2) or too small
(near 0.5) lies several standard deviations from 1: a higher floor would fail columns that can
already show such an error."""

COVERAGE_Z = 2.0
"""A pair is covered when ``|z|`` is below this."""

INTERVAL_Z = 1.96
"""The normal quantile of the run-clustered coverage interval's 95%."""

NOT_EMULATED = "not emulated (the emulator has no such column)"
NOT_SUPPORTED = "not supported by the emulator"
NO_HELD_OUT_VALUE = "no held-out run has a value"
"""The reasons a masked column is dropped (:class:`DroppedColumn`)."""
BINS_NOT_APPLIED = "not applied: the spec holds SubSteps"
"""The record's ``measures.bins`` when the fit declares ``substeps_bins`` and the emulator has no
``u_SubSteps`` input."""

REPEATS_RUN = "repeats the run of an earlier row"
"""The reason a held-out row is left out (:class:`ExcludedRun`) when an earlier row is the same
run: rows that differ only in the inert coordinate share a run key, and a proposed set holds
posterior draws, which repeat a point wherever a walker did not move."""


class ValidationError(ValueError):
    """A validation that cannot be made as asked: a refused input (exit 1)."""


@dataclass(frozen=True)
class Measure:
    """One measure's value with its denominator.

    Attributes:
        value: NaN when the denominator is 0 (a sharpness is infinite when every residual is 0).
        interval: The 95% interval (low, high): run-clustered for a group's coverage, exact for the
            joint false exclusion; None for another measure or where it is undefined.
    """

    value: float
    denominator: int
    count: int | None = None
    interval: tuple[float, float] | None = None

    def as_json(self) -> dict[str, Any]:
        """The measure as JSON-able data (a non-finite value as null)."""
        return {
            "value": number(self.value),
            "denominator": self.denominator,
            "count": self.count,
            "interval": None if self.interval is None else [float(end) for end in self.interval],
        }


@dataclass(frozen=True)
class ColumnReport:
    """One masked column's (bin's) pair counts, failures (``|z| >= 2``) and predictive width.

    ``median_sd`` is the median predictive sd ``sqrt(var_emu + nugget + V)`` over its pairs (NaN
    with none) and ``sharpness`` is (iii); see the module docstring.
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
            "median_sd": number(self.median_sd),
            "sharpness": number(self.sharpness),
            "sigma_obs": self.sigma_obs,
            "sigma_disc": self.sigma_disc,
        }


@dataclass(frozen=True)
class GroupReport:
    """One statistic group's measures (``Column.group``; see the module docstring)."""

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

    ``groups`` are in first-column order and ``columns`` in column order; ``runs_without_value``
    counts the held-out runs with no value in any usable masked column, left out of the joint (ii).
    """

    groups: tuple[GroupReport, ...]
    false_exclusion: Measure
    runs_without_value: int
    columns: tuple[ColumnReport, ...]
    implausibility_cut: float

    def as_json(self) -> dict[str, Any]:
        """The measures as JSON-able data."""
        return {
            "minimum_group_pairs": MIN_GROUP_PAIRS,
            "minimum_column_pairs": MIN_COLUMN_PAIRS,
            "coverage_z": COVERAGE_Z,
            "implausibility_cut": self.implausibility_cut,
            "groups": [group.as_json() for group in self.groups],
            "false_exclusion": {
                **self.false_exclusion.as_json(),
                "runs_without_value": self.runs_without_value,
            },
            "columns": [column.as_json() for column in self.columns],
        }


def _implausibility_scores(I: np.ndarray, present: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Per run, the second-largest ``I`` over its columns with a value (the largest with one), and
    whether it has any; ``I`` and ``present`` have shape (runs, columns)."""
    ranked = -np.sort(-np.where(present, I, -np.inf), axis=1)
    count = present.sum(axis=1)
    if ranked.shape[1] >= 2:
        score = np.where(count >= 2, ranked[:, 1], ranked[:, 0])
    else:
        score = ranked[:, 0]
    return score, count >= 1


def _false_exclusion(I: np.ndarray, present: np.ndarray, cut: float) -> tuple[Measure, int]:
    """(ii) over the given columns: the Measure and the runs without a value."""
    score, has_value = _implausibility_scores(I, present)
    denominator = int(has_value.sum())
    count = int(np.sum(has_value & (score >= cut)))
    value = count / denominator if denominator else math.nan
    return Measure(value, denominator, count), int(has_value.size - denominator)


def clustered_ratio_interval(
    covered: Sequence[float], totals: Sequence[float]
) -> tuple[float, tuple[float, float] | None]:
    """A ratio of clustered counts and its 95% interval.

    Cluster r (a run) has ``c_r`` of its ``n_r`` pairs counted; a cluster with no pair is left out.
    The ratio is ``p = sum c_r / sum n_r``, its variance the cluster-robust ``R / (R - 1) sum (c_r
    - p n_r)^2 / (sum n_r)^2`` over the R clusters left, and the interval ``p +/- 1.96 sd``
    (:data:`INTERVAL_Z`) clipped to [0, 1].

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
        runs: Each row's run key, which clusters the intervals (None: each row its own run).

    Raises:
        ValueError: If the shapes disagree (``runs`` not one key per row among them), the cut is
            not positive, a term where a value is present is not finite, a variance or sigma is
            negative, or a predictive variance is not positive: a fault of the caller, not a
            refused input.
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
        inside = int(covered[:, index].sum())
        coverage = inside / pairs if pairs else math.nan
        _, interval = clustered_ratio_interval(
            np.bincount(cluster, weights=covered[:, index].sum(axis=1), minlength=len(index_of)),
            np.bincount(cluster, weights=mask.sum(axis=1), minlength=len(index_of)),
        )
        widths = [reports[k].sharpness for k in index if reports[k].pairs]
        sharpness = max(widths) if widths else math.nan
        information, without = _false_exclusion(I[:, index], mask, cut)
        groups.append(
            GroupReport(
                group=group,
                labels=tuple(columns[k].label for k in index),
                pairs=pairs,
                missing=int(mask.size - pairs),
                usable=pairs >= MIN_GROUP_PAIRS,
                coverage=Measure(coverage, pairs, inside, interval),
                sharpness=Measure(sharpness, pairs),
                false_exclusion=information,
                runs_without_value=without,
            )
        )
    joint, without = _false_exclusion(I, present, cut)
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
    )


@dataclass(frozen=True)
class Verdict:
    """The judgment of a validation against its fit's criterion (:func:`judge`).

    Attributes:
        status: ``"pass"`` when every clause passed, else ``"fail"``.
        clauses: Each judged clause in order, as ``{"clause", "group", "column", "value",
            "threshold", "passed", "marginal"}``: ``clause`` is ``group`` (value the group's
            pairs, threshold :data:`MIN_GROUP_PAIRS`), ``coverage``, ``sharpness`` or
            ``sharpness_min`` (``column`` its label, and ``pairs`` its pair count, failed below
            :data:`MIN_COLUMN_PAIRS`), ``false_exclusion`` or ``runs`` (value the distinct held-out
            run keys); ``group`` and ``column`` are null where they do not apply, and a non-finite
            value is. Then, when the validation is judged in ``SubSteps`` bins, per bin and group
            ``bin_group`` (value the bin's pairs of the group) and ``bin_coverage``, which alone
            carry ``bin``, the bin's index from 0.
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
        """The status, then each failed and each marginal clause by name (and bin)."""

        def named(clauses) -> str:
            return ", ".join(
                " ".join(str(c[key]) for key in ("clause", "group", "column") if c[key] is not None)
                + (f" bin {c['bin']}" if "bin" in c else "")
                for c in clauses
            )

        failed = named(c for c in self.clauses if not c["passed"])
        marginal = named(c for c in self.clauses if c["marginal"])
        parts = ([f"failed: {failed}"] if failed else []) + (
            [f"marginal: {marginal}"] if marginal else []
        )
        return self.status + (f" ({'; '.join(parts)})" if parts else "")


def judge(
    measures: Measures,
    block: ValidationBlock,
    groups: Sequence[str],
    runs: int,
    bins: Sequence[Measures] = (),
) -> Verdict:
    """The verdict of ``measures`` under ``block`` (see the module docstring).

    Args:
        groups: The fitted groups, in order; one absent from ``measures`` fails its ``group``
            clause.
        runs: The number of distinct held-out run keys.
        bins: The measures of each ``SubSteps`` bin in order, one row per distinct run, judged
            after the whole set: per bin and group a ``bin_group`` clause (a group's distinct runs
            are the bin's rows with a value in it) and a ``bin_coverage`` clause, whose ``bin`` is
            the bin's position. Empty when the validation is not judged in bins.

    Returns:
        The verdict; with no pair in ``measures``, only the ``group`` clauses, then the bin
        clauses of ``bins``.
    """
    clauses: list[dict[str, Any]] = []
    bounds = [("sharpness", block.sharpness_max, operator.le)]
    if block.sharpness_min is not None:
        bounds.append(("sharpness_min", block.sharpness_min, operator.ge))

    def add(clause, value, threshold, passed, crosses=False, group=None, column=None, **extra):
        clauses.append(
            {
                "clause": clause,
                "group": group,
                "column": column,
                "value": value if isinstance(value, int) else number(value),
                "threshold": threshold,
                "passed": bool(passed),
                "marginal": bool(passed and crosses),
                **extra,  # a column clause's pairs, a bin clause's bin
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
            if column.column.group != group:
                continue
            for clause, threshold, meets in bounds:
                passed = column.pairs >= MIN_COLUMN_PAIRS and meets(column.sharpness, threshold)
                add(
                    clause,
                    column.sharpness,
                    threshold,
                    passed,
                    group=group,
                    column=column.column.label,
                    pairs=column.pairs,
                )
    if any(column.pairs for column in measures.columns):
        joint = measures.false_exclusion
        limit = block.false_exclusion_max
        crosses = joint.interval is not None and joint.interval[1] > limit
        add("false_exclusion", joint.value, limit, joint.value <= limit, crosses)
        add("runs", runs, block.min_runs, runs >= block.min_runs)
    for index, binned in enumerate(bins):
        reports = {report.group: report for report in binned.groups}
        for group in groups:
            report = reports.get(group)
            pairs = report.pairs if report else 0
            distinct = report.false_exclusion.denominator if report else 0
            floor = pairs >= MIN_GROUP_PAIRS and distinct >= MIN_COLUMN_PAIRS
            add("bin_group", pairs, MIN_GROUP_PAIRS, floor, group=group, bin=index)
            coverage = report.coverage if report else Measure(math.nan, 0)
            crosses = coverage.interval is not None and coverage.interval[0] < block.coverage_min
            met = coverage.value >= block.coverage_min
            add("bin_coverage", coverage.value, block.coverage_min, met, crosses, group, bin=index)
    status = "pass" if all(clause["passed"] for clause in clauses) else "fail"
    marginal = status == "pass" and any(clause["marginal"] for clause in clauses)
    return Verdict(status, marginal, tuple(clauses))


@dataclass(frozen=True)
class DroppedColumn:
    """A masked column validation cannot use, with its reason (:data:`NOT_SUPPORTED` carries the
    emulator's own)."""

    statistic: str
    label: str
    reason: str


@dataclass(frozen=True)
class Validation:
    """One validation of a saved emulator on a held-out set (see the module docstring).

    ``runs`` are the held-out rows in order and ``excluded`` the design rows left out with their
    reasons; ``verdict`` is None when the fit declares no criterion. ``bins`` holds, per
    ``SubSteps`` bin, its record entry without its groups and its measures; it is
    :data:`BINS_NOT_APPLIED` when the fit declares bins and the emulator has no ``u_SubSteps``
    input, and None when the fit declares none.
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
    bins: tuple[tuple[dict[str, Any], Measures], ...] | str | None = None

    @property
    def keys(self) -> tuple[str, ...]:
        """The held-out run keys, in first-appearance order."""
        return tuple(dict.fromkeys(run.key for run in self.runs))

    def as_json(self) -> dict[str, Any]:
        """The validation record's content (:func:`validation_path`)."""
        block = self.fit.validation
        measures = self.measures.as_json()
        if isinstance(self.bins, str):
            measures["bins"] = self.bins
        elif self.bins is not None:
            measures["bins"] = [
                {**entry, "groups": [group.as_json() for group in binned.groups]}
                for entry, binned in self.bins
            ]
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
            "measures": measures,
            "thresholds": None if block is None else block.as_json(),
            "verdict": None if self.verdict is None else self.verdict.as_json(),
        }


def _training_origin(
    emulator: MultiEmulator, spec: CalibrationSpec, store: Path
) -> tuple[str | None, str | None]:
    """The executable SHA-256 and the ``inputs_sha256`` (tree files and scale-factor list) of the
    runs an emulator was trained on, from their store records.

    The recorded training sets are read again through :func:`mimic_bench.training.training_data`,
    and the runs that read gives (key, set and row id, in order) must be exactly the recorded
    training runs: only then are its one executable and one inputs hash (None when the records give
    none) theirs. A store changed since the fit (a run added, re-run or removed) is refused rather
    than read for another run's origin.

    Raises:
        ValidationError: If the emulator records no training set or runs, its training sets can no
            longer be read, or the re-read gives other runs than the recorded ones.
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
    return data.executable_sha256, data.inputs_sha256


MAX_NAMED_ROWS = 10
"""The most rows a refusal of changed training runs names, the rest counted."""


def training_run_changes(recorded: Sequence[tuple[str, str, str]], data: TrainingData) -> str:
    """Each training row whose run differs between the emulator's record and a re-read of its
    sets, as ``<set>/<row id>: recorded <key> | none, now <key> | excluded (<reason>: <keys>)``,
    in the recorded order then the re-read's; at most :data:`MAX_NAMED_ROWS` named, the rest
    counted. When only the order differs, it says so."""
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


def substeps_bins(units: Sequence[float], count: int) -> list[np.ndarray]:
    """The rows of each of ``count`` bins of equal width in ``u_SubSteps`` over [0, 1]: bin k holds
    the rows with ``k / count <= u < (k + 1) / count``, the last also ``u = 1``."""
    edges = np.arange(1, count) / count
    index = np.searchsorted(edges, np.asarray(units, dtype=np.float64), side="right")
    return [np.flatnonzero(index == k) for k in range(count)]


def _held_out_bins(
    data: TrainingData,
    spec: CalibrationSpec,
    count: int | None,
    held_out_set: str,
    measure: Callable[[np.ndarray], Measures],
) -> tuple[tuple[dict[str, Any], Measures], ...] | str | None:
    """The held-out runs (one row each) in ``count`` ``SubSteps`` bins (:func:`substeps_bins`),
    as :attr:`Validation.bins` holds them: per bin its record entry and ``measure`` of its rows.

    Returns:
        One ``(entry, measures)`` per bin in order; None when ``count`` is None (the fit declares
        no bins) and :data:`BINS_NOT_APPLIED` when the held-out inputs have no ``u_SubSteps``.

    Raises:
        ValidationError: Naming the first bin with no run, if the held-out runs leave one empty.
    """
    if count is None:
        return None
    if SUBSTEPS_UNIT_COLUMN not in data.inputs:
        return BINS_NOT_APPLIED
    units = data.X[:, data.inputs.index(SUBSTEPS_UNIT_COLUMN)]
    partition = substeps_bins(units, count)
    for k, rows in enumerate(partition):
        if not rows.size:
            close = "]" if k == count - 1 else ")"
            raise ValidationError(
                f"held-out set {held_out_set!r}: SubSteps bin {k} of {count} (u_SubSteps "
                f"[{k / count:g}, {(k + 1) / count:g}{close}) holds none of its runs; a set judged "
                "in SubSteps bins needs a run in every bin, so the validation is refused"
            )
    low, high = (math.log10(bound) for bound in spec.substeps.range)
    # u_SubSteps is the log unit coordinate of the integer run, so rounding recovers it.
    values = np.rint(10.0 ** (low + units * (high - low))).astype(int)
    entries = []
    for k, rows in enumerate(partition):
        entry = {
            "bin": k,
            "u_SubSteps": [k / count, (k + 1) / count],
            "substeps_min": int(values[rows].min()),
            "substeps_max": int(values[rows].max()),
            "runs": int(rows.size),
        }
        entries.append((entry, measure(rows)))
    return tuple(entries)


def _first_row_of_each_run(data: TrainingData) -> TrainingData:
    """``data`` with each run key kept at its first row; a later row of the same run is left out
    of the rows and listed as excluded (:data:`REPEATS_RUN`), so a run counts once in the floors.
    ``data`` itself when no key repeats."""
    first: dict[str, int] = {}
    repeats = []
    for row, run in enumerate(data.runs):
        if run.key in first:
            repeats.append(ExcludedRun(run.set, run.row_id, (run.key,), REPEATS_RUN))
        else:
            first[run.key] = row
    if not repeats:
        return data
    keep = list(first.values())
    return replace(
        data,
        X=data.X[keep],
        Y=data.Y[keep],
        V=data.V[keep],
        runs=tuple(data.runs[row] for row in keep),
        excluded=(*data.excluded, *repeats),
    )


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
        ValidationError: If the emulator's reducer-set identity differs from the spec's current
            one, the held-out inputs are not the emulator's, a held-out run is a training run, the
            store no longer shows the training runs (:func:`_training_origin`), the held-out
            runs were made by another executable or from other inputs than the training runs, the
            fit's ``SubSteps`` bins apply and the held-out runs leave one of them with no run, or,
            when ``fit`` declares no criterion, no masked column is usable (with one, that is a
            failed verdict).
        TrainingError, SobolDesignError: If the held-out set or its data is refused.
        ExtensionError: If a column transform breaks its contract.
    """
    current = reducer_set_identity(spec)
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
    data = _first_row_of_each_run(data)
    trained_with, trained_inputs = _training_origin(emulator, spec, store)
    if data.executable_sha256 != trained_with:
        raise ValidationError(
            f"held-out set {held_out_set!r}: its runs were made by executable SHA-256 "
            f"{data.executable_sha256 or 'unrecorded'}, but emulator {emulator.identity}'s "
            f"training runs by {trained_with or 'unrecorded'}; an emulator is validated only on "
            "runs of the executable it was trained on, so the validation is refused"
        )
    if data.inputs_sha256 and trained_inputs and data.inputs_sha256 != trained_inputs:
        raise ValidationError(
            f"held-out set {held_out_set!r}: its runs were made from inputs SHA-256 "
            f"{data.inputs_sha256}, but emulator {emulator.identity}'s training runs from "
            f"{trained_inputs}; an emulator is validated only on runs of the tree files and "
            "scale-factor list it was trained on, so the validation is refused"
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
    prediction = emulator.predict(data.X, columns=names) if masked else None

    def measure(rows: np.ndarray) -> Measures:
        """The measures of the held-out rows ``rows``."""
        if prediction is None:  # a failed verdict: no column, every measure undefined
            nothing = Measure(math.nan, 0, 0)
            return Measures((), nothing, len(rows), (), fit.implausibility_cut)
        return compute_measures(
            [data.columns[k] for k in picks],
            data.Y[np.ix_(rows, picks)],
            data.V[np.ix_(rows, picks)],
            prediction.mean[rows],
            prediction.var_emu[rows],
            prediction.nugget,
            [sigma for _, sigma, _ in masked],
            [disc for _, _, disc in masked],
            fit.implausibility_cut,
            runs=[keys[row] for row in rows],
        )

    measures = measure(np.arange(len(keys)))
    count = None if fit.validation is None else fit.validation.substeps_bins
    bins = _held_out_bins(data, spec, count, held_out_set, measure)
    verdict = None
    if fit.validation is not None:
        groups = dict.fromkeys(
            observed.column.group for statistic in fit.statistics for observed in statistic.observed
        )
        binned = [entry[1] for entry in bins] if isinstance(bins, tuple) else []
        verdict = judge(measures, fit.validation, list(groups), len(set(keys)), binned)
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
        bins=bins,
    )


def validation_directory(store: Path, emulator: str, fit_identity: str) -> Path:
    """``<store>/emulators/<id>/validation/<full fit identity>``: the records of one fit."""
    return Path(store) / EMULATORS / emulator / "validation" / fit_identity


def validation_path(store: Path, emulator: str, held_out_set: str, fit_identity: str) -> Path:
    """``<store>/emulators/<id>/validation/<full fit identity>/<SET>.json``: one record per
    held-out set and fit definition."""
    return validation_directory(store, emulator, fit_identity) / f"{held_out_set}.json"


def write_validation(result: Validation, store: Path) -> tuple[Path, bool]:
    """Write ``result`` atomically (the caller holds the store lock); return the path and whether
    it replaced an earlier record."""
    path = validation_path(store, result.emulator, result.held_out_set, result.fit.identity)
    replaced = path.exists()
    _write_json(path, result.as_json())
    return path, replaced


def _gate_record(path: Path, emulator: str, fit_identity: str) -> dict[str, Any]:
    """One record under a fit's directory as the gate reads it: its verdict ``pass`` or ``fail``,
    or :data:`NOT_JUDGED` (never marginal) for a record of one of the :data:`EARLIER_FORMATS`.

    Raises:
        ValidationError: If the file is unreadable, not strict JSON (a bare ``NaN`` or
            ``Infinity`` is refused, as the writer refuses them), not a record of this or an
            earlier format, emulator, held-out set (its file name) and fit identity, has no verdict
            (its fit declares no criterion), or its verdict's status is neither ``pass`` nor
            ``fail`` or its ``marginal`` is not a JSON boolean.
    """
    document, data = read_json_object(path, "validation record", ValidationError, strict=True)
    fit = document.get("fit_definition")
    verdict = document.get("verdict")
    version = document.get("format_version")
    if version not in (FORMAT_VERSION, *EARLIER_FORMATS):
        raise ValidationError(f"{path}: not a format {FORMAT_VERSION} validation record")
    if document.get("emulator") != emulator:
        raise ValidationError(f"{path}: a record of emulator {document.get('emulator')!r}")
    if document.get("held_out_set") != path.stem:
        raise ValidationError(f"{path}: a record of held-out set {document.get('held_out_set')!r}")
    if not isinstance(fit, dict) or fit.get("identity") != fit_identity:
        raise ValidationError(f"{path}: a record of another fit definition identity")
    entry = {"set": path.stem, "file": path.name, "sha256": hashlib.sha256(data).hexdigest()}
    if version != FORMAT_VERSION:
        return {**entry, "verdict": NOT_JUDGED, "marginal": False}
    if verdict is None:
        raise ValidationError(f"{path}: no criterion declared, so no verdict")
    status = verdict.get("status") if isinstance(verdict, dict) else None
    if status not in ("pass", "fail"):
        raise ValidationError(f"{path}: the verdict's status is {status!r}, not pass or fail")
    marginal = verdict.get("marginal")
    if not isinstance(marginal, bool):
        raise ValidationError(f"{path}: the verdict's marginal is {marginal!r}, not true or false")
    return {**entry, "verdict": status, "marginal": marginal}


def emulator_gate(
    store: Path,
    emulator_id: str,
    fit: FitDefinition,
    *,
    allow_unvalidated: bool = False,
    report: Callable[[str], None] = print,
) -> dict[str, Any]:
    """The validation a command that uses an emulator under ``fit`` states, and refuses without.

    A fit with no ``validation`` block is ``not judged`` and no file is read. Otherwise the records
    under ``validation/<full fit identity>/`` are read; the status is ``passed`` when one passes
    and none fails or is of an earlier format, so validating on further sets does not admit an
    emulator that failed one. Any other state is refused, unless ``allow_unvalidated``, which
    records ``overridden`` and why. The caller holds the store lock and one line is reported.

    Returns:
        ``{"status", "records": [{"set", "file", "sha256", "verdict", "marginal"}], "reason"}``,
        ``reason`` ("no record", "a failed record" or "a record of an earlier format") only when
        overridden.

    Raises:
        ValidationError: If a record is refused, or the emulator has no passing record, a failed
            one or one of an earlier format and ``allow_unvalidated`` is not given.
    """
    if fit.validation is None:
        report("emulator validation: not judged (the fit declares no validation criterion)")
        return {"status": "not judged", "records": []}
    directory = validation_directory(store, emulator_id, fit.identity)
    paths = sorted(directory.glob("*.json")) if directory.is_dir() else []
    records = [_gate_record(path, emulator_id, fit.identity) for path in paths]
    failed = any(record["verdict"] == "fail" for record in records)
    earlier = [record["set"] for record in records if record["verdict"] == NOT_JUDGED]
    if records and not failed and not earlier:
        passing = ", ".join(
            f"{r['file']} ({'marginal, ' if r['marginal'] else ''}sha256 {r['sha256'][:12]})"
            for r in records
        )
        report(f"emulator validation: passed by {passing}")
        return {"status": "passed", "records": records}
    reason = "a failed record" if failed else "no record"
    if earlier and not failed:
        reason = "a record of an earlier format"
    if allow_unvalidated:
        report(f"emulator validation: OVERRIDDEN (--allow-unvalidated): {reason}")
        return {"status": "overridden", "records": records, "reason": reason}
    found = ", ".join(f"{r['file']} {r['verdict']}" for r in records) or "none"
    if failed:
        remedy = "validating on further sets does not admit it; only --allow-unvalidated runs it"
    else:
        sets = f" for set(s) {', '.join(earlier)}" if earlier else ""
        remedy = f"run `emulate --emulator {emulator_id} --validate <set> --fit {fit.source}`{sets}"
    raise ValidationError(
        f"emulator {emulator_id}: fit definition {fit.name!r} ({fit.identity}) declares a "
        f"validation criterion and the emulator has {reason} under it (records: {found}); {remedy}"
    )


def recorded_verdicts(store: Path, emulator_id: str) -> list[str]:
    """One line per validation record of an emulator, never refusing: the held-out set, the first
    12 hex digits of the fit identity and ``pass`` or ``fail`` as the gate reads it
    (:func:`_gate_record`), or ``not judged`` with the reason for a record of an earlier format, one
    under a fit that declares no criterion, or one the gate cannot trust. A legacy
    ``validation-<SET>.json`` has no verdict and is listed ``not judged``."""
    root = Path(store) / EMULATORS / emulator_id
    lines = []
    for path in sorted(root.glob("validation/*/*.json")):
        try:
            judged = _gate_record(path, emulator_id, path.parent.name)["verdict"]
            if judged == NOT_JUDGED:
                judged += " (a record of an earlier format: validate the set again)"
        except ValidationError as exc:
            judged = f"not judged ({str(exc).removeprefix(f'{path}: ')})"
        lines.append(f"held-out set {path.stem}, fit {path.parent.name[:12]}: {judged}")
    for path in sorted(root.glob("validation-*.json")):
        lines.append(f"held-out set {path.stem.removeprefix('validation-')}: not judged")
    return lines


def _measure_text(measure: Measure, what: str) -> str:
    value = "n/a" if math.isnan(measure.value) else f"{measure.value:.3f}"
    if measure.count is None:
        return f"{value} (over {measure.denominator} {what})"
    return f"{value} ({measure.count} of {measure.denominator} {what})"


def report_validation(result: Validation, path: Path, replaced: bool, report: Callable) -> None:
    """Print a validation (the measures with their denominators, then the verdict)."""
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
    if isinstance(result.bins, str):
        report(f"SubSteps bins: {result.bins}")
    elif result.bins is not None:
        for entry, _ in result.bins:
            k, (low, high) = entry["bin"], entry["u_SubSteps"]
            failed = any(not c["passed"] for c in verdict.clauses if c.get("bin") == k)
            report(
                f"SubSteps bin {k} (u_SubSteps {low:.4g} to {high:.4g}): SubSteps "
                f"{entry['substeps_min']} to {entry['substeps_max']}, {entry['runs']} runs, "
                f"{'failed' if failed else 'passed'}"
            )
    judged = verdict.text() if verdict else "not judged (the fit declares no validation criterion)"
    report(f"validation verdict: {judged}")
    report(f"{'replaced' if replaced else 'wrote'} {path}")


def check_validation_request(
    spec_path: Path, repo_root: Path, held_out_set: str, fit_path: Path, train_sets: Sequence[str]
) -> None:
    """Refuse, before a fit, a validation that cannot be made: an invalid spec or fit definition,
    a held-out set that is neither one of the spec's nor a stored proposed set the store's resolver
    accepts (:func:`mimic_bench.store_designs.stored_design`, read holding the store lock), or one
    among the training sets.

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
    """Run ``emulate --validate``: validate a stored emulator, write the record and print it.
    Returns 0 whatever the verdict.

    Raises:
        CalibrationSpecError, MetadataError, ExtensionError: If the spec is refused.
        FitDefinitionError: If the fit definition is refused.
        EmulatorError: If the emulator is unknown or fails verification.
        SobolDesignError, TrainingError: If the held-out set or its data is refused.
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
