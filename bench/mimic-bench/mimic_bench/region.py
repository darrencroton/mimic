"""Implausibility on a saved emulator, the non-implausible region, and the waves that refine it.

Implausibility. For a parameter point x and a usable column k of a fit definition
(:func:`usable_columns`)::

    I_k(x) = |E_k(x) - z_k|
             / sqrt(var_emu_k(x) + nugget_k + V_k(x) + sigma_obs_k^2 + sigma_disc_k^2)

with ``E_k`` the emulator's mean, ``var_emu_k`` its latent variance and ``nugget_k`` its fitted
nugget (:meth:`mimic_bench.multi_emulator.MultiEmulator.predict`), ``z_k`` and ``sigma_obs_k`` the
target's value and sigma (the fit definition's ``observed``), ``sigma_disc_k`` the fit definition's
discrepancy sigma of the column's statistic, and ``V_k(x)`` the noise variance of the training run
*nearest* to x, among the runs whose ``V`` for column k is finite: nearest in the searched
parameters' unit coordinates only (SubSteps and the inert coordinate left out), by
``scipy.spatial.cKDTree``. That ``V_k(x)`` is an approximation, stated in every output
(:data:`NEAREST_RUN_NOTE`): a real run's noise at x is not known before the run. A point is
*non-implausible* when its second-largest ``I_k`` is below the fit definition's
``implausibility_cut``, the largest reported beside it; with one usable column, that column's
``I`` is both (:func:`implausibility`).

Columns. A masked column of the fit definition (every one with a finite target, which
:func:`mimic_bench.fit_definition.load_fit_definition` requires) is *usable* when the emulator
supports it and at least one training run has a finite noise variance there; the others are
listed with their reasons (:data:`NOT_EMULATED`, :data:`NOT_SUPPORTED` with the emulator's reason,
:data:`NO_TRAINING_NOISE`). Every report states the three denominators: *declared* (the masked
columns), *emulated* (those the emulator supports) and *usable*. No usable column is a refused
input (:class:`RegionError`).

The region (:func:`region`). A scrambled Sobol sample of ``n = 2**m`` points (default
:data:`DEFAULT_N`) over the unit cube of the searched parameters, seeded by ``seed``, with
``u_SubSteps`` (when the emulator has it) conditioned at the unit value of one SubSteps value
(:func:`mimic_bench.sensitivity.resolve_substeps`: the template's value by default) and the inert
coordinate at ``inert`` (default :data:`DEFAULT_INERT`). Each point is predicted once, in chunks of
:data:`CHUNK` points, and that one prediction serves every use of it. Reported:

* the non-implausible set and its volume fraction (the fraction of the sample), with its
  Clopper-Pearson (exact binomial) 95% interval;
* each searched parameter's non-implausible minimum and maximum, in its unit coordinate, its scale
  coordinate (log10 of the value for a ``log`` parameter, the value for a ``linear`` one) and
  physical units; together they are the non-implausible set's bounding box;
* for every pair of searched parameters, the non-implausible fraction on a :data:`GRID` x
  :data:`GRID` grid of their unit square (the sample points in a cell that are non-implausible,
  over the sample points in it; NaN for a cell with none);
* the shipped point (each searched parameter at the template's value, the same SubSteps and inert
  coordinate) with its ``I`` per column, its largest and second-largest ``I`` and its verdict;
* when no sampled point is non-implausible, the best attainable point (the sample point with the
  smallest second-largest ``I``), labelled :data:`BEST_ATTAINABLE`, with the rule-of-three upper
  bound ``3 / n`` on the volume fraction beside the label, since "empty" is a Monte Carlo verdict.

Waves (:func:`propose_wave`). ``n_runs + n_holdout`` points are drawn without replacement from the
non-implausible sample points; each row's drawn SubSteps coordinate (``u_SubSteps_drawn``, when
SubSteps is a range) is drawn uniformly on [0, 1) as the spec's own Sobol sets draw it, so the
training data keeps the design's SubSteps mix (the region itself was judged at one SubSteps value,
recorded in the sets' provenance). The first ``n_runs`` points become the proposed set ``<name>``
(training) and the rest ``<name>-holdout`` (for ``emulate --validate``), stored through
:func:`mimic_bench.store_designs.store_proposed_design` with the written region file and its SHA-256
as their provenance. Both sets are built and checked against every refusal of the store's before
either is stored, so a refused wave stores neither (never half a wave). An empty region, or one
with fewer non-implausible points than requested, is a refused input. Each wave's region should be
computed with a new ``--seed``: the same seed draws the same Sobol sample and the same choice of
points, so a later wave would repeat earlier waves' points (and so their run keys, which exclude
the inert coordinate) wherever its region still holds them. :func:`region_change` gives the
relative change of the volume fraction between two regions of the same fit definition and SubSteps
beside both fractions' intervals, for the wave stopping rule (reported, never acted on); it is
undefined, and reported as such, when the previous fraction is zero.

The command (:func:`region_command`, ``mimic-bench.py region --spec S --fit F --emulator ID [--n
N] [--seed N] [--substeps N] [--inert U] [--previous FILE] [--propose-wave NAME --runs N
--holdout N]``) loads the spec and the fit definition; holding the store lock, it loads and
verifies the emulator and re-reads its training data (:func:`emulator_training`); it computes the
region with the lock released; then, holding the lock again, it writes
``<store>/regions/<fit id>-<emulator id>-ss<SubSteps>-<settings hash>/region.json`` and
``region.npz`` (each sample point's second-largest ``I``, its largest, the columns that gave both,
the non-implausible mask, and the pair grids), stores the wave's two sets when asked and rewrites
the store's manifest, and prints the volume fraction, the denominators, the ranges, the shipped
point's verdict and, with ``--previous``, the change (the previous region is read and checked first,
every field finite and in range, so a malformed one is refused before anything is written).
``regions/`` is outside the store's manifest (which covers ``runs/`` and ``designs/``):
``region.json`` records ``region.npz``'s SHA-256 and the SHA-256 of the spec and fit-definition
files, and the wave's sets record ``region.json``'s. The settings hash is the first 12 hex digits of
the SHA-256 of the canonical JSON of ``n``, ``seed``, ``substeps`` and ``inert``
(:func:`settings_hash`).

With ``--posterior`` (``[--walkers N] [--ess N] [--min-draws N] [--max-steps N]
[--posterior-seed N] [--truth FILE]``) the command also samples the posterior of the fit definition
inside the region (:mod:`mimic_bench.posterior`, which samples the inert coordinate the region
conditions), in the same call: its settings and truth file are refused before the sample is
computed, too few distinct starts for the walkers, or too few keeping a drawn inert coordinate,
after it but before anything is written, and the posterior is computed with the lock released and
written, holding it,
as ``posterior.json`` and ``posterior-draws.npz`` beside ``region.json`` (whose SHA-256
``posterior.json`` records), after the region and before a wave. A posterior that has not
converged (a coordinate short of its ESS target, of a retained chain of 50 autocorrelation times
or of a split R-hat of at most 1.1, or the draws short of their minimum) within ``--max-steps``
(default 300,000) is still written, its shortfall printed and recorded.

A written region is never replaced (the plan's decision D1): a wave's sets hold ``region.json``'s
SHA-256, and a rewritten file (its wall time and change block differ on every run) would leave
that provenance stale. So the command refuses, before the sample is computed (the emulator is
loaded and its training data re-read first) and again before writing, when ``<dir>/region.json``
already exists, naming it: read that region, or choose another ``--seed``. ``--propose-wave`` is
therefore given in the call that writes the region; a wave from a region already written needs a
new ``--seed``. Since a refused wave leaves its region written, and so spends its seed, the wave's
refusals that do not depend on the region are made before the sample is computed
(:func:`check_wave_names`, holding the store lock): either name outside the set-name pattern, a
spec set's name or one differing from a spec set's or a stored set's only in case, or a set
already stored under either name (under D1 one can only come from another region). The refusals
that need the region (empty, too few points) come after it is written. Whether or not the wave is
stored, the store's manifest is updated after the attempt; when the wave was refused, a failure
to update it is reported on stderr and the refusal stands.

The emulator's validation is stated and gated before the sample is computed
(:func:`mimic_bench.validation.emulator_gate`, holding the store lock, once for ``--posterior``
too): a fit that declares a validation criterion refuses an emulator with no passing record under
it or any failed one unless ``--allow-unvalidated``, and ``region.json`` records the result under
``validation``.

Usage:
    with StoreLock(spec.store):
        emulator = load_emulator(spec.store, identity)
        training = emulator_training(spec, spec.store, emulator)
    result = region(emulator, training, fit, 2**17, 0, None, 0.5)
    result.fraction, result.interval, result.shipped.non_implausible
"""

from __future__ import annotations

import hashlib
import io
import itertools
import json
import math
import time
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

import numpy as np
import scipy
from mimic_bench.calibration_spec import CalibrationSpec, load_calibration_spec
from mimic_bench.component_contracts import TargetColumn
from mimic_bench.design import (
    SUBSTEPS_UNIT_COLUMN,
    SobolDesign,
    _from_unit,
    proposed_design,
)
from mimic_bench.fit_definition import (
    TWO_SIDED,
    CheckDefinition,
    FitDefinition,
    load_fit_definition,
    sided,
)
from mimic_bench.multi_emulator import load_emulator
from mimic_bench.provenance import sha256_bytes
from mimic_bench.sensitivity import check_emulator, resolve_substeps
from mimic_bench.store_designs import (
    check_proposed_name,
    check_proposed_set,
    check_set_name,
    store_proposed_design,
)
from mimic_bench.store_files import DESIGNS, StoreLock, StoreManifest, write_atomic
from mimic_bench.training import TrainingData, TrainingOptions, column_id, training_data
from mimic_bench.validation import (
    NOT_EMULATED,
    NOT_SUPPORTED,
    DroppedColumn,
    emulator_gate,
    training_run_changes,
)
from scipy.spatial import cKDTree
from scipy.stats import binomtest, qmc

FORMAT_VERSION = 1
"""The version of ``region.json``'s layout."""

REGIONS = "regions"
"""The store's directory of region outputs (outside the store's manifest)."""

REGION_JSON = "region.json"
REGION_NPZ = "region.npz"

DEFAULT_N = 2**17
"""The default sample size."""

VOLUME_INTERVAL_SCOPE = (
    "sampling only, this emulator: the Monte Carlo error of the Sobol sample, not the emulator's "
    "own uncertainty and not the difference between two emulators"
)
"""What the volume fraction's interval covers (recorded as ``volume.interval_scope``)."""

MIN_USABLE_COLUMNS = 3
"""The fewest usable columns for which the second-largest ``I`` is a rank among others."""

DEFAULT_INERT = 0.5
"""The default unit coordinate of the inert control."""

GRID = 20
"""Cells per side of each pair's grid."""

CONFIDENCE = 0.95
"""The confidence level of the volume fraction's interval."""

CHUNK = 8192
"""The points predicted at once."""

SEED_MAX = 2**32 - 1
"""The largest seed."""

HOLDOUT_SUFFIX = "-holdout"
"""The suffix of a wave's hold-out set name."""

NO_TRAINING_NOISE = "no training run has a finite noise variance"
"""A masked column dropped because no training run gives it a noise variance."""

BEST_ATTAINABLE = "best attainable, not consistent"
"""The label of the best attainable point of an empty region."""

NEAREST_RUN_NOTE = (
    "V_k(x) is the noise variance of the training run nearest to x in the searched parameters' "
    "unit coordinates (SubSteps and the inert coordinate left out), among the runs with a finite "
    "V for column k: an approximation, since a run's noise at x is not known before it is run"
)
"""The statement of the noise approximation every output carries."""


class RegionError(ValueError):
    """A region or wave that cannot be made as asked: a check definition where a fit definition is
    needed, an emulator whose training data no longer has its recorded identity, no usable column,
    settings out of range, a previous region of another fit definition or SubSteps or holding a
    field that is not finite or out of range, or a wave from an empty or too small region. A
    refused input (exit 1)."""


def refuse_check_definition(fit: Any, what: str, error: type[ValueError] = RegionError) -> None:
    """Refuse a check definition passed where a fit definition is needed (a region, an
    implausibility, a likelihood or a prior): its held-back statistics are never an objective, and
    it has no weights and no implausibility cut. Through the Python API as through the command
    line, whose ``--fit`` loader refuses a check definition's file.

    Raises:
        error: :class:`RegionError` by default (:class:`~mimic_bench.posterior.PosteriorError` from
            the posterior), naming ``what``, the type found and the definition.
    """
    if isinstance(fit, CheckDefinition):
        raise error(
            f"{what} needs a fit definition, found a {type(fit).__name__} {fit.name!r} "
            f"({fit.source}): a check definition's held-back statistics are never an objective; "
            "give a fit definition"
        )


# Columns.


@dataclass(frozen=True)
class UsableColumn:
    """One usable masked column.

    Attributes:
        column: The column.
        target: The target value ``z`` (the fit definition's observed value).
        sigma_obs: The target's sigma.
        sigma_disc: The fit definition's discrepancy sigma of its statistic.
        index: Its index among the training data's columns (``V``'s column).
        sense: Its statistic's sense (:func:`mimic_bench.fit_definition.sided`).
    """

    column: TargetColumn
    target: float
    sigma_obs: float
    sigma_disc: float
    index: int
    sense: str = TWO_SIDED

    @property
    def name(self) -> tuple[str, str]:
        """``(statistic, label)``."""
        return column_id(self.column)


@dataclass(frozen=True)
class UsableColumns:
    """What :func:`usable_columns` returns.

    Attributes:
        columns: The usable columns, in the fit definition's order.
        dropped: The masked columns left out, with their reasons.
        declared: The masked columns.
        emulated: The masked columns the emulator supports.
    """

    columns: tuple[UsableColumn, ...]
    dropped: tuple[DroppedColumn, ...]
    declared: int
    emulated: int

    @property
    def usable(self) -> int:
        """The usable columns' count."""
        return len(self.columns)

    def as_json(self) -> dict[str, Any]:
        return {
            "declared": self.declared,
            "emulated": self.emulated,
            "usable": self.usable,
            "columns": [
                {
                    "statistic": c.column.statistic,
                    "label": c.column.label,
                    "target": c.target,
                    "sigma_obs": c.sigma_obs,
                    "sigma_disc": c.sigma_disc,
                    **({} if c.sense == TWO_SIDED else {"sense": c.sense}),
                }
                for c in self.columns
            ],
            "dropped": [
                {"statistic": d.statistic, "label": d.label, "reason": d.reason}
                for d in self.dropped
            ],
        }


def column_warnings(columns: UsableColumns) -> list[str]:
    """The warnings a region states about its usable columns (none from
    :data:`MIN_USABLE_COLUMNS` on)."""
    if columns.usable >= MIN_USABLE_COLUMNS:
        return []
    return [
        f"only {columns.usable} usable column(s): with fewer than {MIN_USABLE_COLUMNS} the "
        "second-largest I is the smaller of two, or the only one, so a point matching one "
        "column can pass"
    ]


def usable_columns(fit: FitDefinition, emulator: Any, training: TrainingData) -> UsableColumns:
    """The fit definition's masked columns that the emulator supports and that have at least one
    training run with a finite noise variance, the others with their reasons, and the
    denominators (see the module docstring).

    Raises:
        RegionError: If ``fit`` is a check definition, or no masked column is usable.
    """
    refuse_check_definition(fit, "the usable columns")
    known = {column_id(column) for column in emulator.columns}
    supported = set(emulator.supported)
    unsupported = {column_id(entry.column): entry.reason for entry in emulator.unsupported}
    index = {column_id(column): k for k, column in enumerate(training.columns)}
    usable = []
    dropped = []
    emulated = 0
    for statistic in fit.statistics:
        for observed in statistic.observed:
            name = column_id(observed.column)
            if name not in known:
                dropped.append(DroppedColumn(*name, NOT_EMULATED))
                continue
            if name not in supported:
                reason = f"{NOT_SUPPORTED} ({unsupported.get(name, 'unknown')})"
                dropped.append(DroppedColumn(*name, reason))
                continue
            emulated += 1
            k = index.get(name)
            if k is None or not np.any(np.isfinite(training.V[:, k])):
                dropped.append(DroppedColumn(*name, NO_TRAINING_NOISE))
                continue
            usable.append(
                UsableColumn(
                    observed.column,
                    float(observed.value),
                    float(observed.sigma),
                    float(statistic.sigma_disc),
                    k,
                    statistic.sense,
                )
            )
    declared = len(usable) + len(dropped)
    if not usable:
        raise RegionError(
            f"{fit.source}: none of the fit definition's {declared} masked column(s) is usable "
            f"({emulated} emulated; a usable column is supported by the emulator and has a "
            "training run with a finite noise variance), so there is no implausibility to compute"
        )
    return UsableColumns(tuple(usable), tuple(dropped), declared, emulated)


# Implausibility.


def searched_inputs(inputs: Sequence[str]) -> tuple[int, ...]:
    """The indices of the searched parameters among an emulator's inputs: every input but
    ``u_SubSteps`` and the inert coordinate (the last, :func:`mimic_bench.training.input_names`)."""
    return tuple(i for i, name in enumerate(inputs[:-1]) if name != SUBSTEPS_UNIT_COLUMN)


class NoiseLookup:
    """``V_k(x)`` of every usable column: the noise variance of the nearest training run with a
    finite ``V`` for the column, nearest in the searched parameters' unit coordinates."""

    def __init__(self, training: TrainingData, columns: Sequence[UsableColumn]) -> None:
        self.searched = list(searched_inputs(training.inputs))
        self.V = training.V
        self.columns = tuple(columns)
        self._trees: dict[bytes, tuple[cKDTree, np.ndarray]] = {}
        self._keys = []
        for column in self.columns:
            finite = np.isfinite(training.V[:, column.index])
            key = finite.tobytes()
            if key not in self._trees:
                rows = np.flatnonzero(finite)
                self._trees[key] = (cKDTree(training.X[np.ix_(rows, self.searched)]), rows)
            self._keys.append(key)

    def nearest(self, X: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """For points in the emulator's input space, each usable column's nearest training row and
        its ``V``, each of shape (points, columns)."""
        coordinates = np.asarray(X, dtype=np.float64)[:, self.searched]
        found: dict[bytes, np.ndarray] = {}
        rows = np.empty((coordinates.shape[0], len(self.columns)), dtype=np.int64)
        values = np.empty(rows.shape)
        for k, (column, key) in enumerate(zip(self.columns, self._keys, strict=True)):
            if key not in found:
                tree, candidates = self._trees[key]
                _, position = tree.query(coordinates)
                found[key] = candidates[position]
            rows[:, k] = found[key]
            values[:, k] = self.V[found[key], column.index]
        return rows, values


@dataclass(frozen=True)
class Implausibility:
    """What :func:`implausibility` returns.

    Attributes:
        columns: The usable columns (with the dropped ones and the denominators).
        I: ``I_k`` per point and usable column, shape (points, columns).
        largest: Each point's largest ``I``.
        second: Each point's second-largest ``I`` (the largest with one usable column).
        largest_column: The column index that gave the largest.
        second_column: The column index that gave the second-largest.
        nearest: Each point's nearest training row per column (whose ``V`` was used).
        note: :data:`NEAREST_RUN_NOTE`.
    """

    columns: UsableColumns
    I: np.ndarray = field(repr=False)
    largest: np.ndarray = field(repr=False)
    second: np.ndarray = field(repr=False)
    largest_column: np.ndarray = field(repr=False)
    second_column: np.ndarray = field(repr=False)
    nearest: np.ndarray = field(repr=False)
    note: str = NEAREST_RUN_NOTE


def _ranked(I: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """The largest and second-largest ``I`` per row and their columns (one column: itself)."""
    order = np.argsort(-I, axis=1, kind="stable")
    largest_column = order[:, 0]
    second_column = order[:, 1] if I.shape[1] >= 2 else order[:, 0]
    rows = np.arange(I.shape[0])
    return I[rows, largest_column], I[rows, second_column], largest_column, second_column


def _evaluate(emulator: Any, lookup: NoiseLookup, columns: UsableColumns, X: np.ndarray):
    """``I`` and its ranking at points ``X`` of the emulator's input space: one prediction."""
    X = np.asarray(X, dtype=np.float64)
    names = [column.name for column in columns.columns]
    prediction = emulator.predict(X, None, names)
    nearest, V = lookup.nearest(X)
    target = np.array([column.target for column in columns.columns])
    sigma = np.array([c.sigma_obs**2 + c.sigma_disc**2 for c in columns.columns])
    total = prediction.var_emu + prediction.nugget[None, :] + V + sigma[None, :]
    senses = [column.sense for column in columns.columns]
    I = np.abs(sided(prediction.mean - target[None, :], senses)) / np.sqrt(total)
    if not np.all(np.isfinite(I)):
        raise RuntimeError("an implausibility is not finite (a non-finite prediction or variance)")
    return I, nearest


def implausibility(
    emulator: Any, training: TrainingData, fit: FitDefinition, X: Any
) -> Implausibility:
    """``I_k`` at points ``X`` of the emulator's input space (with ``u_SubSteps`` when it is an
    input, and the inert coordinate), over the usable columns (see the module docstring).

    Raises:
        RegionError: If ``fit`` is a check definition, or no masked column is usable.
    """
    refuse_check_definition(fit, "the implausibility")
    columns = usable_columns(fit, emulator, training)
    lookup = NoiseLookup(training, columns.columns)
    I, nearest = _evaluate(emulator, lookup, columns, np.atleast_2d(X))
    largest, second, largest_column, second_column = _ranked(I)
    return Implausibility(columns, I, largest, second, largest_column, second_column, nearest)


# The region.


@dataclass(frozen=True)
class ParameterRange:
    """A searched parameter's non-implausible minimum and maximum.

    Attributes:
        name: The parameter.
        scale: Its scale, ``log`` or ``linear``.
        unit: ``(min, max)`` in its unit coordinate.
        scale_coordinate: ``(min, max)`` in its scale coordinate (log10 of the value for ``log``).
        physical: ``(min, max)`` in its physical units.
        bounds: Its searched range in physical units.
    """

    name: str
    scale: str
    unit: tuple[float, float]
    scale_coordinate: tuple[float, float]
    physical: tuple[float, float]
    bounds: tuple[float, float]

    def as_json(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "scale": self.scale,
            "unit": list(self.unit),
            "scale_coordinate": list(self.scale_coordinate),
            "physical": list(self.physical),
            "searched_range": list(self.bounds),
        }


@dataclass(frozen=True)
class PointResult:
    """One point's implausibility.

    Attributes:
        unit: Its searched parameters' unit coordinates.
        physical: Their physical values.
        I: ``I`` per usable column, or None when not kept (the best attainable point).
        largest, second: Its largest and second-largest ``I``.
        largest_column, second_column: The ``(statistic, label)`` that gave each.
        non_implausible: Whether its second-largest ``I`` is below the cut.
        label: :data:`BEST_ATTAINABLE` for the best attainable point, else None.
    """

    unit: tuple[float, ...]
    physical: tuple[float, ...]
    I: tuple[float, ...] | None
    largest: float
    second: float
    largest_column: tuple[str, str]
    second_column: tuple[str, str]
    non_implausible: bool
    label: str | None = None

    def as_json(self, names: Sequence[str], columns: UsableColumns) -> dict[str, Any]:
        document: dict[str, Any] = {
            "unit": dict(zip(names, self.unit, strict=True)),
            "physical": dict(zip(names, self.physical, strict=True)),
            "largest": self.largest,
            "largest_column": list(self.largest_column),
            "second_largest": self.second,
            "second_largest_column": list(self.second_column),
            "non_implausible": self.non_implausible,
        }
        if self.I is not None:
            document["I"] = [
                {"statistic": c.column.statistic, "label": c.column.label, "I": value}
                for c, value in zip(columns.columns, self.I, strict=True)
            ]
        if self.label is not None:
            document["label"] = self.label
        return document


@dataclass(frozen=True)
class Region:
    """What :func:`region` returns (see the module docstring).

    Attributes:
        n, seed: The sample size and seed.
        substeps: The SubSteps value it is conditioned at.
        inert: The inert coordinate's unit value.
        conditioned: The conditioned inputs with their unit values.
        names: The searched parameters, in the sample's column order.
        columns: The usable columns, dropped columns and denominators.
        cut: The fit definition's implausibility cut.
        points: The sample, shape (n, searched parameters), unit coordinates.
        largest, second: Each sample point's largest and second-largest ``I``.
        largest_column, second_column: The column indices that gave each.
        non_implausible: Each sample point's verdict (``second < cut``).
        count: The non-implausible points.
        interval: The volume fraction's Clopper-Pearson 95% interval.
        ranges: Each searched parameter's non-implausible range (None when the region is empty).
        pairs: The parameter pairs ``(i, j)``, ``i < j``, of the grids.
        grid_points, grid_inside: The sample points and non-implausible points per cell, shape
            (pairs, GRID, GRID), the first index the pair's first parameter.
        shipped: The shipped point.
        best: The best attainable point when the region is empty, else None.
        path, sha256: The written ``region.json`` and its SHA-256 (:func:`write_region`), or None.
    """

    n: int
    seed: int
    substeps: int
    inert: float
    conditioned: Mapping[str, float]
    names: tuple[str, ...]
    columns: UsableColumns
    cut: float
    points: np.ndarray = field(repr=False)
    largest: np.ndarray = field(repr=False)
    second: np.ndarray = field(repr=False)
    largest_column: np.ndarray = field(repr=False)
    second_column: np.ndarray = field(repr=False)
    non_implausible: np.ndarray = field(repr=False)
    count: int
    interval: tuple[float, float]
    ranges: tuple[ParameterRange, ...] | None
    pairs: tuple[tuple[int, int], ...]
    grid_points: np.ndarray = field(repr=False)
    grid_inside: np.ndarray = field(repr=False)
    shipped: PointResult
    best: PointResult | None
    path: Path | None = None
    sha256: str | None = None

    @property
    def fraction(self) -> float:
        """The volume fraction: the non-implausible share of the sample."""
        return self.count / self.n

    @property
    def rule_of_three(self) -> float:
        """``3 / n``: the rule-of-three 95% upper bound on the fraction when the region is empty."""
        return 3.0 / self.n

    @property
    def grid_fraction(self) -> np.ndarray:
        """The non-implausible fraction per cell (NaN for a cell with no sample point)."""
        with np.errstate(invalid="ignore", divide="ignore"):
            return np.where(self.grid_points > 0, self.grid_inside / self.grid_points, np.nan)

    def settings(self) -> dict[str, Any]:
        """The declared settings (what the settings hash covers)."""
        return {"n": self.n, "seed": self.seed, "substeps": self.substeps, "inert": self.inert}

    def settings_hash(self) -> str:
        """:func:`settings_hash` of the region's settings."""
        return settings_hash(self.n, self.seed, self.substeps, self.inert)


def settings_hash(n: int, seed: int, substeps: int, inert: float) -> str:
    """The first 12 hex digits of the SHA-256 of the canonical JSON of the settings ``n``,
    ``seed``, ``substeps`` and ``inert`` (a float)."""
    settings = {"n": n, "seed": seed, "substeps": substeps, "inert": float(inert)}
    text = json.dumps(settings, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def check_settings(n: Any, seed: Any, inert: Any) -> None:
    """Refuse settings out of range: ``n`` a power of two of at least 2, ``seed`` in [0, 2**32 -
    1], ``inert`` a finite number in [0, 1].

    Raises:
        RegionError: As described.
    """
    if isinstance(n, bool) or not isinstance(n, int) or n < 2 or n & (n - 1):
        raise RegionError(f"n must be a power of two of at least 2 (a Sobol sample), found {n!r}")
    if isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed <= SEED_MAX:
        raise RegionError(f"seed must be an integer in [0, {SEED_MAX}], found {seed!r}")
    if isinstance(inert, bool) or not isinstance(inert, (int, float)):
        raise RegionError(f"inert must be a unit coordinate in [0, 1], found {inert!r}")
    if not (math.isfinite(inert) and 0.0 <= inert <= 1.0):
        raise RegionError(f"inert must be a unit coordinate in [0, 1], found {inert!r}")


def _unit_of(value: float, bounds: tuple[float, float], scale: str) -> float:
    """A value's unit coordinate in its range (the inverse of the design's mapping)."""
    low, high = bounds
    if scale == "log":
        return (math.log10(value) - math.log10(low)) / (math.log10(high) - math.log10(low))
    return (value - low) / (high - low)


def _scale_coordinate(value: float, scale: str) -> float:
    return math.log10(value) if scale == "log" else value


def _interval(count: int, n: int) -> tuple[float, float]:
    """The Clopper-Pearson interval of ``count`` successes in ``n``, at :data:`CONFIDENCE`."""
    ci = binomtest(count, n).proportion_ci(confidence_level=CONFIDENCE, method="exact")
    return float(ci.low), float(ci.high)


def region(
    emulator: Any,
    training: TrainingData,
    fit: FitDefinition,
    n: int = DEFAULT_N,
    seed: int = 0,
    substeps: int | None = None,
    inert: float = DEFAULT_INERT,
) -> Region:
    """The non-implausible region of ``fit`` on ``emulator`` (see the module docstring).

    Args:
        emulator: A :class:`~mimic_bench.multi_emulator.MultiEmulator` (or an object with its
            ``inputs``, ``columns``, ``supported``, ``unsupported``, ``identity``,
            ``full_inputs`` and ``predict``).
        training: Its training data (:func:`emulator_training`).
        fit: The fit definition (its ``spec`` gives the searched parameters, the template's
            values and SubSteps).
        n: The sample size, a power of two.
        seed: The sample's seed.
        substeps: The SubSteps value to condition on (the template's when None), resolved by
            :func:`mimic_bench.sensitivity.resolve_substeps`.
        inert: The inert coordinate's unit value.

    Raises:
        RegionError: If ``fit`` is a check definition, a setting is out of range, the emulator's
            searched inputs are not the spec's searched parameters, or no masked column is usable.
        SensitivityError: If the SubSteps value is refused.
    """
    refuse_check_definition(fit, "a region")
    check_settings(n, seed, inert)
    spec = fit.spec
    value, conditioned = resolve_substeps(spec, emulator, substeps)
    conditioned = {**conditioned, emulator.inputs[-1]: float(inert)}
    names = tuple(name for name in emulator.inputs if name not in conditioned)
    parameters = spec.parameters.searched
    if names != tuple(f"u_{parameter.name}" for parameter in parameters):
        raise RegionError(
            f"emulator {emulator.identity}: searched inputs {list(names)} are not the spec's "
            f"searched parameters {[parameter.name for parameter in parameters]}"
        )
    columns = usable_columns(fit, emulator, training)
    lookup = NoiseLookup(training, columns.columns)
    cut = float(fit.implausibility_cut)

    points = qmc.Sobol(d=len(names), scramble=True, rng=seed).random_base2(n.bit_length() - 1)
    largest = np.empty(n)
    second = np.empty(n)
    largest_column = np.empty(n, dtype=np.int64)
    second_column = np.empty(n, dtype=np.int64)
    for start in range(0, n, CHUNK):
        chunk = slice(start, start + CHUNK)
        I, _ = _evaluate(
            emulator, lookup, columns, emulator.full_inputs(points[chunk], conditioned)
        )
        largest[chunk], second[chunk], largest_column[chunk], second_column[chunk] = _ranked(I)
    inside = second < cut
    count = int(inside.sum())

    ranges = None
    if count:
        ranges = []
        for i, parameter in enumerate(parameters):
            low, high = float(points[inside, i].min()), float(points[inside, i].max())
            physical = tuple(_from_unit(u, parameter.range, parameter.scale) for u in (low, high))
            ranges.append(
                ParameterRange(
                    parameter.name,
                    parameter.scale,
                    (low, high),
                    tuple(_scale_coordinate(v, parameter.scale) for v in physical),
                    physical,
                    tuple(float(b) for b in parameter.range),
                )
            )
        ranges = tuple(ranges)

    pairs = tuple(itertools.combinations(range(len(names)), 2))
    cells = np.minimum((points * GRID).astype(np.int64), GRID - 1)
    grid_points = np.zeros((len(pairs), GRID, GRID), dtype=np.int64)
    grid_inside = np.zeros_like(grid_points)
    for p, (i, j) in enumerate(pairs):
        flat = cells[:, i] * GRID + cells[:, j]
        grid_points[p] = np.bincount(flat, minlength=GRID * GRID).reshape(GRID, GRID)
        grid_inside[p] = np.bincount(flat[inside], minlength=GRID * GRID).reshape(GRID, GRID)

    labels = [column.name for column in columns.columns]
    shipped_unit = np.array(
        [[_unit_of(p.default, p.range, p.scale) for p in parameters]], dtype=np.float64
    )
    I, _ = _evaluate(emulator, lookup, columns, emulator.full_inputs(shipped_unit, conditioned))
    top, runner, top_k, runner_k = _ranked(I)
    shipped = PointResult(
        tuple(float(u) for u in shipped_unit[0]),
        tuple(float(p.default) for p in parameters),
        tuple(float(x) for x in I[0]),
        float(top[0]),
        float(runner[0]),
        labels[int(top_k[0])],
        labels[int(runner_k[0])],
        bool(runner[0] < cut),
    )

    best = None
    if count == 0:
        j = int(np.argmin(second))
        best = PointResult(
            tuple(float(u) for u in points[j]),
            tuple(
                _from_unit(float(u), p.range, p.scale)
                for u, p in zip(points[j], parameters, strict=True)
            ),
            None,
            float(largest[j]),
            float(second[j]),
            labels[int(largest_column[j])],
            labels[int(second_column[j])],
            False,
            BEST_ATTAINABLE,
        )

    return Region(
        n=n,
        seed=seed,
        substeps=value,
        inert=float(inert),
        conditioned=conditioned,
        names=tuple(parameter.name for parameter in parameters),
        columns=columns,
        cut=cut,
        points=points,
        largest=largest,
        second=second,
        largest_column=largest_column,
        second_column=second_column,
        non_implausible=inside,
        count=count,
        interval=_interval(count, n),
        ranges=ranges,
        pairs=pairs,
        grid_points=grid_points,
        grid_inside=grid_inside,
        shipped=shipped,
        best=best,
    )


# Training data, the change between waves, and the files.


def emulator_training(spec: CalibrationSpec, store: Path, emulator: Any) -> TrainingData:
    """Re-read an emulator's training data from its recorded sets (the caller holds the store
    lock) with the options it recorded (the defaults when it records none), refusing it unless its
    training identity equals the emulator's recorded one.

    Raises:
        SensitivityError: If the emulator was fitted under another reducer set, or its inputs are
            not the spec's (:func:`mimic_bench.sensitivity.check_emulator`).
        RegionError: If the emulator records no training sets or identity, or the training data
            read now has another identity (a changed run, reduction, transform or training code).
        TrainingError, SobolDesignError: If the sets cannot be read.
    """
    check_emulator(spec, emulator)
    record = emulator.training
    sets = record.get("sets") if isinstance(record, Mapping) else None
    recorded = record.get("identity") if isinstance(record, Mapping) else None
    if not sets or not isinstance(recorded, str):
        raise RegionError(f"emulator {emulator.identity}: records no training sets and identity")
    options = TrainingOptions.from_recorded(record.get("options"))
    data = training_data(spec, Path(store), list(sets), options=options)
    if data.identity != recorded:
        runs = record.get("runs")
        if (
            isinstance(runs, list)
            and runs
            and all(
                isinstance(run, Mapping)
                and all(isinstance(run.get(field), str) for field in ("key", "set", "row_id"))
                for run in runs
            )
        ):
            was = [(run["key"], run["set"], run["row_id"]) for run in runs]
            if was != [(run.key, run.set, run.row_id) for run in data.runs]:
                raise RegionError(
                    f"emulator {emulator.identity}: its training sets {list(sets)} now give other "
                    f"runs than the recorded ones ({training_run_changes(was, data)}): run the "
                    "missing or stale rows, then refit it"
                )
        raise RegionError(
            f"emulator {emulator.identity}: its training sets {list(sets)} now give training "
            f"identity {data.identity}, not the recorded {recorded} (a changed or added run, "
            "reduction, column transform or training code), so its noise variances are not the "
            "ones it was fitted with: refit it"
        )
    return data


@dataclass(frozen=True)
class RegionChange:
    """The change in volume fraction between two regions (:func:`region_change`).

    Attributes:
        previous, current: The two volume fractions.
        previous_interval, current_interval: Their 95% intervals.
        relative: ``(current - previous) / previous``, or None when the previous is zero.
        note: Why it is undefined, or None.
        stop_below: The fit's declared stopping rule (``wave_stop_change``), or None.
        stop_met: Whether ``abs(relative) < stop_below``; False when ``relative`` is undefined;
            None with no rule.
    """

    previous: float
    current: float
    previous_interval: tuple[float, float]
    current_interval: tuple[float, float]
    relative: float | None
    note: str | None
    stop_below: float | None = None
    stop_met: bool | None = None

    def as_json(self) -> dict[str, Any]:
        return {
            "previous_fraction": self.previous,
            "previous_interval": list(self.previous_interval),
            "current_fraction": self.current,
            "current_interval": list(self.current_interval),
            "relative_change": self.relative,
            "note": self.note,
            "stop_below": self.stop_below,
            "stop_met": self.stop_met,
        }


def _count(value: Any, name: str) -> int:
    """A region record's count field: an integer, not a bool, at least 0 (compared as an
    integer, so any JSON integer is judged without conversion)."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise RegionError(f"{name} {value!r} is not an integer")
    if value < 0:
        raise RegionError(f"{name} {value!r} is below 0")
    return value


def _fraction(value: Any, name: str) -> float:
    """A region record's fraction field: a finite number in [0, 1]. The range is checked by
    comparison, never by converting first: NaN compares false, and a JSON integer too large for a
    float (``10**400``) compares exactly, so every such value is refused here, never an
    ``OverflowError``."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise RegionError(f"{name} {value!r} is not a number")
    if not 0.0 <= value <= 1.0:
        raise RegionError(f"{name} {value!r} is not a finite fraction in [0, 1]")
    return float(value)


def _region_fields(
    document: Any, where: str, error: type[ValueError] = RegionError
) -> tuple[str, int, float, tuple[float, float]]:
    """A region document's fit identity, SubSteps, fraction and interval, checked: its format
    version :data:`FORMAT_VERSION`, the fraction and both interval ends finite and in [0, 1], the
    interval ordered, the non-implausible count and the sample size integers at least 0, SubSteps
    an integer at least 1. So a ``--previous`` region holding NaN, a fraction outside [0, 1], a
    negative count or a reversed interval is refused when it is read, before anything is computed
    or written.

    Raises:
        error: Naming ``where`` and the field.
    """
    try:
        if document["format_version"] != FORMAT_VERSION:
            raise RegionError(
                f"region format version {document['format_version']!r}, this instrument reads "
                f"{FORMAT_VERSION}"
            )
        volume = document["volume"]
        interval = volume["interval"]
        if not isinstance(interval, list) or len(interval) != 2:
            raise RegionError(f"volume.interval {interval!r} is not a pair")
        fraction = _fraction(volume["fraction"], "volume.fraction")
        low = _fraction(interval[0], "volume.interval[0]")
        high = _fraction(interval[1], "volume.interval[1]")
        if low > high:
            raise RegionError(f"volume.interval [{low!r}, {high!r}] is not ordered")
        _count(volume["non_implausible"], "volume.non_implausible")
        _count(volume["sample"], "volume.sample")
        substeps = _count(document["settings"]["substeps"], "settings.substeps")
        if substeps < 1:
            raise RegionError(f"settings.substeps {substeps!r} is below 1")
        return str(document["fit_definition"]["identity"]), substeps, fraction, (low, high)
    except RegionError as exc:
        raise error(f"{where}: not a usable region record: {exc}") from exc
    except (KeyError, TypeError, ValueError) as exc:
        raise error(f"{where}: not a region record ({exc!r})") from exc


def check_comparable(fit_a: str, substeps_a: int, fit_b: str, substeps_b: int) -> None:
    """Refuse comparing the volumes of regions of two fit definitions or two SubSteps values.

    Raises:
        RegionError: As described.
    """
    if fit_a != fit_b:
        raise RegionError(
            f"the previous region is of fit definition {fit_a}, this one of {fit_b}: a volume "
            "change is only compared under one fit definition"
        )
    if substeps_a != substeps_b:
        raise RegionError(
            f"the previous region is at SubSteps {substeps_a}, this one at {substeps_b}: a volume "
            "change is only compared at one SubSteps value"
        )


def region_change(
    previous: Mapping[str, Any], current: Mapping[str, Any], stop_below: float | None = None
) -> RegionChange:
    """The relative change in volume fraction from ``previous`` to ``current`` (two
    ``region.json`` documents), beside both fractions' intervals; undefined when the previous
    fraction is zero. With ``stop_below`` (the fit's ``wave_stop_change``) it also states whether
    the change is strictly below it. Reported, never acted on.

    Raises:
        RegionError: If either is not a region record, or they differ in fit-definition identity
            or SubSteps.
    """
    fit_a, substeps_a, fraction_a, interval_a = _region_fields(previous, "the previous region")
    fit_b, substeps_b, fraction_b, interval_b = _region_fields(current, "the current region")
    check_comparable(fit_a, substeps_a, fit_b, substeps_b)
    if fraction_a == 0:
        return RegionChange(
            fraction_a,
            fraction_b,
            interval_a,
            interval_b,
            None,
            "undefined: the previous volume fraction is zero",
            stop_below,
            None if stop_below is None else False,
        )
    relative = (fraction_b - fraction_a) / fraction_a
    return RegionChange(
        fraction_a,
        fraction_b,
        interval_a,
        interval_b,
        relative,
        None,
        stop_below,
        None if stop_below is None else abs(relative) < stop_below,
    )


def read_region(path: Path, error: type[ValueError] = RegionError) -> tuple[dict[str, Any], bytes]:
    """A ``region.json`` document and the file's bytes, its format and fields checked
    (:func:`_region_fields`).

    Raises:
        error: If the file is unreadable or not a region record.
    """
    path = Path(path)
    try:
        data = path.read_bytes()
        document = json.loads(data)
    except (OSError, ValueError) as exc:
        raise error(f"{path}: not a readable region record ({exc})") from exc
    if not isinstance(document, dict):
        raise error(f"{path}: not a region record")
    _region_fields(document, str(path), error)
    return document, data


@dataclass(frozen=True)
class RegionRecord:
    """A written region (``region.json``) as the benchmark and the report read it
    (:func:`read_region_directory`).

    Attributes:
        path, sha256: The file and its SHA-256.
        document: Its content.
        names: The searched parameters, in its order (the spec's).
        substeps: The SubSteps value it was judged at.
        bounds: Its bounding box in unit coordinates, one ``(low, high)`` per parameter (the
            whole box when it is empty).
        empty: Whether no sampled point is non-implausible.
        data: The file's bytes, as read and checked.
    """

    path: Path
    sha256: str
    document: Mapping[str, Any]
    names: tuple[str, ...]
    substeps: int
    bounds: tuple[tuple[float, float], ...]
    empty: bool
    data: bytes = field(repr=False)


def _field_at(document: Any, key: str, where: str, error: type[ValueError]) -> Any:
    """The field at the dotted ``key`` of a JSON document.

    Raises:
        error: Naming ``where`` and ``key`` when the field, or an object on its path, is missing.
    """
    value = document
    for part in key.split("."):
        if not isinstance(value, Mapping) or part not in value:
            raise error(f"{where}: {key}: no such field")
        value = value[part]
    return value


def _region_bounds(ranges: Any, names: Sequence[str]) -> tuple[tuple[float, float], ...]:
    """The bounding box ``ranges`` gives, one unit ``(low, high)`` per searched parameter in
    ``names``' order; the whole box when ``ranges`` is None (an empty region).

    Raises:
        RegionError: Naming the entry that is not its parameter's ordered unit range.
    """
    if ranges is None:
        return tuple((0.0, 1.0) for _ in names)
    if not isinstance(ranges, list) or len(ranges) != len(names):
        raise RegionError(f"ranges {ranges!r} do not give each searched parameter's range")
    bounds = []
    for index, (name, entry) in enumerate(zip(names, ranges, strict=True)):
        where = f"ranges[{index}]"
        if not isinstance(entry, dict) or entry.get("name") != name:
            raise RegionError(f"{where} is not the range of {name}, the searched parameter there")
        unit = entry.get("unit")
        if not isinstance(unit, list) or len(unit) != 2:
            raise RegionError(f"{where}.unit {unit!r} is not a pair")
        low, high = (_fraction(value, f"{where}.unit") for value in unit)
        if low > high:
            raise RegionError(f"{where}.unit [{low!r}, {high!r}] is reversed")
        bounds.append((low, high))
    return tuple(bounds)


def read_region_directory(
    directory: Path,
    spec: CalibrationSpec,
    fit: FitDefinition,
    *,
    emulator: str | None = None,
    reducer_identity: str | None = None,
    spec_sha256: str | None = None,
    error: type[ValueError] = RegionError,
) -> RegionRecord:
    """The ``region.json`` of a region directory, read once (:func:`read_region`) and checked
    against the spec and the fit definition: its encoding (UTF-8, no byte-order mark), its format
    and fields (:func:`_region_fields`), the spec file's SHA-256, the fit identity, the
    reducer-set identity and the emulator (each of the last two when given), the searched
    parameters (a list, the spec's, in its order) and its ``ranges`` (each searched parameter's
    ordered unit range, or none for an empty region), which become :attr:`RegionRecord.bounds`.
    The spec file's SHA-256 is ``spec_sha256`` when given (the digest of the bytes a caller read
    and cites), else that of the file read here. The caller holds the store lock.

    Raises:
        error: Naming the file and the field at fault, or the spec file when it is unreadable.
    """
    path = Path(directory) / REGION_JSON
    where = str(path)
    document, data = read_region(path, error)
    try:
        if data.decode("utf-8").startswith("\ufeff"):
            raise UnicodeError("it begins with a byte-order mark")
    except UnicodeError as exc:
        raise error(f"{where}: not UTF-8 JSON ({exc})") from exc
    keys = ("spec.sha256", "fit_definition.identity", "reducer_set_identity", "emulator")
    recorded_spec, recorded_fit, recorded_reducer, recorded_emulator = (
        _field_at(document, key, where, error) for key in keys
    )
    names = _field_at(document, "searched", where, error)
    if not isinstance(names, list):
        raise error(f"{where}: searched {names!r} is not a list")
    names = tuple(names)
    ranges = _field_at(document, "ranges", where, error)
    current = spec_sha256
    if current is None:
        try:
            current = sha256_bytes(Path(spec.source).read_bytes())
        except OSError as exc:
            raise error(f"{spec.source}: the spec file is unreadable ({exc.strerror})") from exc
    searched = [parameter.name for parameter in spec.parameters.searched]
    for key, recorded, expected, against in (
        ("spec.sha256", recorded_spec, current, f"the SHA-256 of {spec.source}"),
        ("reducer_set_identity", recorded_reducer, reducer_identity, "the spec's reducer set now"),
        ("fit_definition.identity", recorded_fit, fit.identity, f"the fit {fit.source}"),
        ("emulator", recorded_emulator, emulator, "the emulator given"),
        ("searched", list(names), searched, "the spec's searched parameters"),
    ):
        if expected is not None and recorded != expected:
            raise error(f"{where}: {key} {recorded!r}, not {expected!r} ({against})")
    try:
        bounds = _region_bounds(ranges, names)
    except RegionError as exc:
        raise error(f"{where}: {exc}") from exc
    substeps = document["settings"]["substeps"]
    return RegionRecord(
        path, sha256_bytes(data), document, names, substeps, bounds, ranges is None, data
    )


def region_directory(
    store: Path, fit_identity: str, emulator: str, substeps: int, settings: str
) -> Path:
    """``<store>/regions/<fit id>-<emulator id>-ss<SubSteps>-<settings hash>``."""
    return Path(store) / REGIONS / f"{fit_identity}-{emulator}-ss{substeps}-{settings}"


def refuse_written(directory: Path) -> None:
    """Refuse a region directory whose ``region.json`` is already written (a written region is
    never replaced; see the module docstring).

    Raises:
        RegionError: Naming the file.
    """
    path = Path(directory) / REGION_JSON
    if path.exists():
        raise RegionError(
            f"{path}: a region with these settings is already written, and a written region is "
            "never replaced (a wave's provenance holds its SHA-256); read that region, or choose "
            "another --seed"
        )


def region_npz_bytes(result: Region) -> bytes:
    """``region.npz``: each sample point's second-largest and largest ``I``, the column indices
    that gave them and its verdict, and the pair grids."""
    buffer = io.BytesIO()
    np.savez(
        buffer,
        second_largest=result.second,
        largest=result.largest,
        second_largest_column=result.second_column,
        largest_column=result.largest_column,
        non_implausible=result.non_implausible,
        pairs=np.array(result.pairs, dtype=np.int64).reshape(-1, 2),
        grid_points=result.grid_points,
        grid_inside=result.grid_inside,
        grid_fraction=result.grid_fraction,
    )
    return buffer.getvalue()


def _sha256_file(path: Path) -> str:
    try:
        return sha256_bytes(Path(path).read_bytes())
    except OSError as exc:
        raise RegionError(f"{path}: cannot read ({exc.strerror})") from exc


def region_document(
    result: Region,
    spec: CalibrationSpec,
    fit: FitDefinition,
    emulator: Any,
    training: TrainingData,
    validation: Mapping[str, Any],
    npz_sha256: str,
    wall_seconds: float,
) -> dict[str, Any]:
    """``region.json``'s content (without a change, which the caller adds); ``validation`` is the
    emulator gate's result (:func:`mimic_bench.validation.emulator_gate`)."""
    names = result.names
    columns = result.columns
    labels = [list(column.name) for column in columns.columns]
    return {
        "format_version": FORMAT_VERSION,
        "spec": {"source": str(spec.source), "sha256": _sha256_file(spec.source)},
        "reducer_set_identity": emulator.reducer_set_identity,
        "fit_definition": {
            "name": fit.name,
            "source": str(fit.source),
            "sha256": _sha256_file(fit.source),
            "identity": fit.identity,
            "implausibility_cut": result.cut,
        },
        "emulator": emulator.identity,
        "validation": dict(validation),
        "training": {"identity": training.identity, "sets": list(training.sets)},
        "settings": result.settings(),
        "settings_sha256_12": result.settings_hash(),
        "conditioned": dict(result.conditioned),
        "searched": list(names),
        "libraries": {"numpy": np.__version__, "scipy": scipy.__version__},
        "noise_approximation": NEAREST_RUN_NOTE,
        "masked_columns": columns.as_json(),
        "warnings": column_warnings(columns),
        "volume": {
            "fraction": result.fraction,
            "non_implausible": result.count,
            "sample": result.n,
            "interval": list(result.interval),
            "interval_method": f"Clopper-Pearson, {CONFIDENCE:g}",
            "interval_scope": VOLUME_INTERVAL_SCOPE,
        },
        "ranges": None if result.ranges is None else [r.as_json() for r in result.ranges],
        "bounding_box": (
            None
            if result.ranges is None
            else {
                r.name: {"unit": list(r.unit), "physical": list(r.physical)} for r in result.ranges
            }
        ),
        "grids": {
            "cells": GRID,
            "pairs": [[names[i], names[j]] for i, j in result.pairs],
            "file": REGION_NPZ,
        },
        "shipped": result.shipped.as_json(names, columns),
        "best_attainable": (
            None
            if result.best is None
            else {
                **result.best.as_json(names, columns),
                "rule_of_three_upper_bound": result.rule_of_three,
            }
        ),
        "columns_of_npz": labels,
        "npz": {"file": REGION_NPZ, "sha256": npz_sha256},
        "manifest": (
            "regions/ is outside the store's manifest (runs/ and designs/); this file records "
            "the SHA-256 of region.npz and of the spec and fit-definition files"
        ),
        "wall_seconds": wall_seconds,
    }


def write_region(directory: Path, document: Mapping[str, Any], npz: bytes) -> tuple[Path, str]:
    """Write ``region.npz`` then ``region.json`` atomically (the caller holds the store lock);
    return ``region.json``'s path and SHA-256.

    Raises:
        RegionError: If ``region.json`` is already written (:func:`refuse_written`).
    """
    refuse_written(directory)
    write_atomic(Path(directory) / REGION_NPZ, npz)
    data = (json.dumps(document, indent=2, allow_nan=False) + "\n").encode("utf-8")
    path = Path(directory) / REGION_JSON
    write_atomic(path, data)
    return path, sha256_bytes(data)


# Waves.


def propose_wave(
    spec: CalibrationSpec,
    store: Path,
    result: Region,
    name: str,
    n_runs: int,
    n_holdout: int,
    seed: int,
    report: Callable[[str], None] = print,
) -> tuple[SobolDesign, SobolDesign]:
    """Draw and store the next wave's training set ``name`` and hold-out set ``name-holdout`` from
    a written region's non-implausible sample (see the module docstring; the caller holds the
    store lock and updates the manifest afterwards). Both sets are built and checked against every
    refusal of :func:`~mimic_bench.store_designs.store_proposed_design` (:func:`check_storable`)
    before either is stored, so a refusal stores neither.

    The seed's :class:`numpy.random.SeedSequence` spawns four streams: the choice of points, the
    drawn SubSteps coordinates, and the two sets' inert draws (each set's seed for
    :func:`~mimic_bench.design.proposed_design` is its stream's first 32-bit state word).

    Raises:
        RegionError: If the region is not written, is empty or has fewer non-implausible points
            than ``n_runs + n_holdout``, a count is not a positive integer or the seed is out of
            range.
        SobolDesignError: If a set name is refused or a different set is stored under it.
        ValueError: If ``store`` is not the spec's store (a caller's fault).
    """
    if Path(store) != Path(spec.store):
        raise ValueError(f"store {store} is not the spec's store {spec.store}")
    if result.path is None or result.sha256 is None:
        raise RegionError("a wave is drawn from a written region (its file is the provenance)")
    try:
        written = sha256_bytes(Path(result.path).read_bytes())
    except OSError as exc:
        raise RegionError(f"{result.path}: the region file is unreadable ({exc.strerror})") from exc
    if written != result.sha256:
        raise RegionError(
            f"{result.path}: its SHA-256 is {written}, not the region's {result.sha256}; the "
            "file is not the one this region wrote, so no wave is drawn from it"
        )
    for label, count in (("runs", n_runs), ("holdout", n_holdout)):
        if isinstance(count, bool) or not isinstance(count, int) or count < 1:
            raise RegionError(f"--{label} must be a positive integer, found {count!r}")
    if isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed <= SEED_MAX:
        raise RegionError(f"seed must be an integer in [0, {SEED_MAX}], found {seed!r}")
    holdout_name = f"{name}{HOLDOUT_SUFFIX}"
    check_set_name(spec, name)
    check_set_name(spec, holdout_name)
    wanted = n_runs + n_holdout
    if result.count == 0:
        raise RegionError(
            f"{result.path}: the region is empty (no non-implausible point among {result.n}; the "
            f"volume fraction is below {result.rule_of_three:.3g} by the rule of three), so no "
            "wave can be drawn from it"
        )
    if result.count < wanted:
        raise RegionError(
            f"{result.path}: the region has {result.count} non-implausible point(s), fewer than "
            f"the {wanted} requested ({n_runs} runs + {n_holdout} hold-out)"
        )
    choice, drawn, training_inert, holdout_inert = np.random.SeedSequence(seed).spawn(4)
    available = np.flatnonzero(result.non_implausible)
    chosen = np.random.default_rng(choice).choice(available, size=wanted, replace=False)
    units = result.points[chosen]
    if spec.substeps is not None and spec.substeps.range is not None:
        units = np.column_stack([units, np.random.default_rng(drawn).random(wanted)])
    inert_seeds = [
        int(s.generate_state(1, dtype=np.uint32)[0]) for s in (training_inert, holdout_inert)
    ]
    designs = []
    for set_name, rows, inert_seed, role in (
        (name, units[:n_runs], inert_seeds[0], "training"),
        (holdout_name, units[n_runs:], inert_seeds[1], "holdout"),
    ):
        design = proposed_design(spec, set_name, rows.tolist(), inert_seed)
        provenance = {
            "source": str(result.path),
            "sha256": result.sha256,
            "seed": seed,
            "inert_seed": inert_seed,
            "settings": {
                "role": role,
                "runs": n_runs,
                "holdout": n_holdout,
                "judged_at_substeps": result.substeps,
                "inert_judged_at": result.inert,
                "sample": result.n,
                "sample_seed": result.seed,
            },
        }
        check_storable(spec, design, provenance)
        designs.append((set_name, design, provenance))
    stored = [store_proposed_design(spec, *entry, report) for entry in designs]
    return stored[0], stored[1]


def check_wave_names(spec: CalibrationSpec, name: str) -> None:
    """Refuse, before a region is computed, a wave whose set names ``name`` and ``name-holdout``
    cannot be stored (the caller holds the store lock): a name outside the set-name pattern, a
    spec set's name or one differing from a spec set's or a stored set's only in case, or a set
    already stored under either name (its JSON, or a CSV without it). Under D1 a set already
    stored under a wave's name can only come from another region, so it is refused outright.

    Raises:
        SobolDesignError: For the pattern, a spec set's name and the case rule.
        RegionError: For a set already stored under either name.
    """
    for set_name in (name, f"{name}{HOLDOUT_SUFFIX}"):
        check_proposed_name(spec, set_name)
        directory = spec.store / DESIGNS
        for path in (directory / f"{set_name}.json", directory / f"{set_name}.csv"):
            if path.exists():
                raise RegionError(
                    f"{path}: a set is already stored as {set_name!r}; a wave's sets are new, and "
                    "one under that name can only come from another region, so choose another "
                    "--propose-wave name"
                )


def check_storable(
    spec: CalibrationSpec, design: SobolDesign, provenance: Mapping[str, Any]
) -> None:
    """Refuse, writing nothing, a proposed set that
    :func:`~mimic_bench.store_designs.store_proposed_design` would refuse: every refusal is the
    store's own (:func:`~mimic_bench.store_designs.check_proposed_set`, the one function both call):
    a name outside the pattern, a spec set's name or one differing from a spec set's or a stored
    set's only in case, rows the spec does not map to, provenance that is not canonical JSON, or
    another set already stored under the name (with its JSON, or as a CSV left without it). The
    caller holds the store lock.

    Raises:
        SobolDesignError: As :func:`~mimic_bench.store_designs.check_proposed_set` raises it.
    """
    check_proposed_set(spec, design.set_name, design, provenance)


# The command.


def _format_range(entry: ParameterRange) -> str:
    low, high = entry.physical
    return (
        f"  {entry.name}: [{low:.6g}, {high:.6g}] (unit [{entry.unit[0]:.4f}, "
        f"{entry.unit[1]:.4f}]; searched [{entry.bounds[0]:.6g}, {entry.bounds[1]:.6g}], "
        f"{entry.scale})"
    )


def report_region(
    result: Region, path: Path, change: RegionChange | None, report: Callable
) -> None:
    """Print a region: the volume fraction, the denominators, the ranges, the shipped point's
    verdict, the best attainable point of an empty region and the change."""
    columns = result.columns
    low, high = result.interval
    report(
        f"volume fraction {result.fraction:.6g} ({result.count} of {result.n} sample points "
        f"non-implausible at cut {result.cut:g}; 95% interval [{low:.6g}, {high:.6g}], "
        f"sampling only, this emulator) at SubSteps {result.substeps}, inert {result.inert:g}"
    )
    report(
        f"masked columns: declared {columns.declared}, emulated {columns.emulated}, usable "
        f"{columns.usable}"
    )
    for entry in columns.dropped:
        report(f"  dropped {entry.statistic} {entry.label}: {entry.reason}")
    for warning in column_warnings(columns):
        report(f"warning: {warning}")
    if result.ranges is None:
        report("non-implausible ranges: none (the region is empty)")
    else:
        report("non-implausible ranges (physical units):")
        for entry in result.ranges:
            report(_format_range(entry))
    shipped = result.shipped
    verdict = "non-implausible" if shipped.non_implausible else "implausible"
    report(
        f"shipped point: {verdict} (second-largest I {shipped.second:.4g} from "
        f"{' '.join(shipped.second_column)}, largest {shipped.largest:.4g} from "
        f"{' '.join(shipped.largest_column)})"
    )
    if result.best is not None:
        best = result.best
        values = ", ".join(
            f"{name} {value:.6g}" for name, value in zip(result.names, best.physical, strict=True)
        )
        report(
            f"{BEST_ATTAINABLE} (rule-of-three upper bound on the volume fraction "
            f"{result.rule_of_three:.3g}): second-largest I {best.second:.4g}, largest "
            f"{best.largest:.4g}, at {values}"
        )
    if change is not None:
        rule = ""
        if change.stop_below is not None:
            met = "met" if change.stop_met else "not met"
            rule = f"; stopping rule (change below {change.stop_below:g}): {met}"
        if change.relative is None:
            report(f"volume change: {change.note} (current {change.current:.6g}){rule}")
        else:
            report(
                f"volume change: {change.relative:+.4f} relative (previous {change.previous:.6g}, "
                f"95% [{change.previous_interval[0]:.6g}, {change.previous_interval[1]:.6g}]; "
                f"current {change.current:.6g}, 95% [{change.current_interval[0]:.6g}, "
                f"{change.current_interval[1]:.6g}]){rule}"
            )
    report(f"wrote {path}")


def region_command(
    spec_path: Path,
    repo_root: Path,
    fit_path: Path,
    emulator_id: str,
    *,
    n: int = DEFAULT_N,
    seed: int = 0,
    substeps: int | None = None,
    inert: float = DEFAULT_INERT,
    previous: Path | None = None,
    wave: str | None = None,
    runs: int | None = None,
    holdout: int | None = None,
    posterior: Any = None,
    truth: Path | None = None,
    allow_unvalidated: bool = False,
    report: Callable[[str], None] = print,
) -> int:
    """Run ``region``: compute, write and print the region; with ``posterior`` (a
    :class:`mimic_bench.posterior.SamplerSettings`), compute its posterior in the same call and
    write it beside the region (``truth``, a truth file, adds each parameter's ``q``); with
    ``wave``, store the next wave's two proposed sets (see the module docstring). Returns 0, a
    posterior that has not converged included (the shortfall is printed and recorded).

    Raises:
        CalibrationSpecError, MetadataError, ExtensionError: If the spec is refused.
        FitDefinitionError: If the fit definition is refused.
        EmulatorError: If the emulator is unknown or fails verification.
        SensitivityError: If the emulator is of another reducer set or inputs, or SubSteps is
            refused.
        RegionError: If the settings, the training data's identity, the columns, the previous
            region (unreadable, of another fit definition or SubSteps, or holding a field that
            is not finite or out of range: refused before anything is written) or the wave are
            refused (a refused wave leaves the region written), or a region with these settings
            is already written or a wave's names are refused (both before the sample is
            computed).
        TrainingError, SobolDesignError: If the training sets or a wave's set are refused.
        StoreLockedError: If the store is locked.
        ValidationError: If the fit declares a validation criterion and the emulator has no
            passing record or a failed one under it, and ``allow_unvalidated`` is not given
            (before the sample is computed), or a record is refused.
        PosteriorError: If the posterior's settings or truth file are refused (before the sample
            is computed), or the region has too few distinct starts for the walkers, or fewer than
            half keep a drawn inert coordinate (after the sample is computed, before anything is
            written).
    """
    started = time.monotonic()
    check_settings(n, seed, inert)
    spec = load_calibration_spec(Path(spec_path), Path(repo_root))
    fit = load_fit_definition(Path(fit_path), spec)
    store = spec.store
    if not store.is_dir():
        raise RegionError(f"{store}: the spec's run store does not exist")
    truth_values = truth_sha256 = None
    if posterior is not None:
        # Imported here: the posterior module imports this one.
        from mimic_bench import posterior as posterior_module

        posterior.check(posterior_module.sampled_dimension(spec))
        if truth is not None:
            truth_values, truth_sha256 = posterior_module.read_truth(
                truth, spec.parameters.searched, spec.inert_control
            )
    elif truth is not None:
        raise RegionError("a truth file is only read with a posterior")
    previous_document = None
    if previous is not None:
        previous_document, previous_data = read_region(previous)
    with StoreLock(store):
        if wave is not None:
            check_wave_names(spec, wave)
        emulator = load_emulator(store, emulator_id)
        gate = emulator_gate(
            store, emulator_id, fit, allow_unvalidated=allow_unvalidated, report=report
        )
        training = emulator_training(spec, store, emulator)
    value, _ = resolve_substeps(spec, emulator, substeps)
    if previous_document is not None:
        # region_change's refusal, given before the sample is computed.
        recorded = _region_fields(previous_document, str(previous))
        check_comparable(recorded[0], recorded[1], fit.identity, value)
    settings = settings_hash(n, seed, value, float(inert))
    directory = region_directory(store, fit.identity, str(emulator.identity), value, settings)
    refuse_written(directory)
    if posterior is not None:
        posterior_module.refuse_written(directory)
    report(
        f"region of fit definition {fit.name!r} ({fit.identity[:12]}) on emulator "
        f"{emulator.identity}: n = {n}, seed {seed}, SubSteps {value}, inert {inert:g}"
    )
    result = region(emulator, training, fit, n, seed, substeps, inert)
    if result.settings_hash() != settings:
        raise RuntimeError(
            f"settings hash {result.settings_hash()} is not the directory's {settings}"
        )
    npz = region_npz_bytes(result)
    document = region_document(
        result, spec, fit, emulator, training, gate, sha256_bytes(npz), time.monotonic() - started
    )
    change = None
    if previous_document is not None:
        change = region_change(previous_document, document, fit.wave_stop_change)
        document["change"] = {
            **change.as_json(),
            "previous_file": str(previous),
            "previous_sha256": sha256_bytes(previous_data),
        }
    sampled = None
    if posterior is not None:
        sampled = _sample_posterior(
            posterior_module, emulator, training, fit, result, posterior, truth_values
        )
    with StoreLock(store):
        path, digest = write_region(directory, document, npz)
        result = replace(result, path=path, sha256=digest)
        report_region(result, path, change, report)
        if sampled is not None:
            prior, starts, chain, summary, posterior_npz, wall = sampled
            truth_record = None
            if truth is not None:
                truth_record = {"file": str(truth), "sha256": truth_sha256, "values": truth_values}
            posterior_path = posterior_module.write_posterior(
                directory,
                posterior_module.posterior_document(
                    document,
                    path,
                    digest,
                    prior,
                    chain,
                    summary,
                    starts,
                    truth_record,
                    sha256_bytes(posterior_npz),
                    wall,
                ),
                posterior_npz,
            )
            posterior_module.report_posterior(chain, summary, prior, report, starts)
            report(f"wrote {posterior_path}")
        if wave is not None:
            try:
                training_set, holdout_set = propose_wave(
                    spec, store, result, wave, int(runs), int(holdout), seed, report
                )
            except BaseException:
                # The refusal stands; the manifest's update is best effort and only reported.
                StoreManifest(store).update_after_error(report)
                raise
            StoreManifest(store).update(designs=True, report=report)
            report(
                f"wave {training_set.set_name}: {len(training_set.rows)} training rows and "
                f"{holdout_set.set_name} {len(holdout_set.rows)} hold-out rows, drawn from the "
                f"region judged at SubSteps {result.substeps}; run each with `mimic-bench.py run "
                f"--spec {spec.source} --set <set>`"
            )
    return 0


def _sample_posterior(posterior_module, emulator, training, fit, result, settings, truth):
    """The posterior of a computed region (the store lock released): its prior, the walkers'
    starts, the chain, the summary, ``posterior-draws.npz``'s bytes and the wall time. The chain
    samples the searched parameters and, last, the inert coordinate; the walkers are
    ``settings.walkers_for`` the sampled coordinates. The starts are refused (too few distinct
    points, or too few keeping a drawn inert coordinate) before the sampler runs."""
    started = time.monotonic()
    prior = posterior_module.prior_region(emulator, training, fit, result)
    walkers = settings.walkers_for(prior.dimension)
    starts = posterior_module.choose_starts(prior, result, walkers, settings.seed)
    chain = posterior_module.stretch_sampler(
        posterior_module.LogPosterior(prior), starts.unit, walkers, settings.seed, settings
    )
    draws = posterior_module.Draws(
        chain.chain, posterior_module.sampled_parameters(fit.spec), result.ranges, inert=True
    )
    summary = posterior_module.summarise(draws, posterior_module.DEFAULT_LEVELS, truth)
    npz = posterior_module.posterior_npz_bytes(chain, summary)
    return prior, starts, chain, summary, npz, time.monotonic() - started
