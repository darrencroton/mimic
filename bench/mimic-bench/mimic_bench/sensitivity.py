"""Sensitivity of a saved emulator's statistics to its inputs, and the ``sensitivity`` command.

What is measured. For every supported column of a saved emulator
(:mod:`mimic_bench.multi_emulator`), over the searched box (the unit cube of the emulator's free
inputs; ``u_SubSteps``, when the emulator has it, is conditioned at one declared value):

* the first-order and total Sobol indices of the emulator **mean**, by
  ``scipy.stats.sobol_indices`` (the Saltelli 2010 estimator) on a Saltelli design of base sample
  ``n`` (a power of two, as the estimator requires): matrices A and B are the two halves of one
  scrambled Sobol sample of ``2 d`` dimensions (``d`` the free inputs), and the design is A, B,
  then the ``d`` matrices AB_i (A with column i taken from B), ``n (d + 2)`` points in all, the
  estimator receiving the emulator's values there (:func:`saltelli_design`,
  :func:`saltelli_indices`);
* the main-effect curve of each input: the emulator mean at each value of a declared grid of the
  input, the other free inputs averaged over a declared scrambled Sobol sample
  (:func:`main_effects`), with the median latent sd ``sqrt(var_emu)`` over every point evaluated
  for the curve (the grid values times the sample);
* the spread of each index over the emulator's posterior: ``draws`` joint draws of the latent
  function (the kernel without its white-noise term: ``var_emu``, never the nugget) on a capped
  Saltelli design of at most :data:`DRAW_CAP` points, its base sample the largest power of two
  with ``base (d + 2) <= DRAW_CAP`` (``d = 14``: 2048 / 16 = 128, 2048 points), each draw ``mean +
  L z`` with ``L`` the Cholesky factor of the emulator's ``latent_covariance`` there plus a jitter
  on its diagonal of :attr:`SensitivitySettings.jitter` times the column's prior latent variance
  (the fitted kernel's signal variance at the points, in output units: the posterior covariance is
  computed as the prior minus a projection, so its rounding error, and its negative eigenvalues,
  scale with the prior, measured at about 1e-14 of it); a column whose prior latent variance is
  zero (an exact emulator) gives draws equal to the mean. Each index is
  recomputed per draw with the same estimator; the spread is the standard deviation over draws
  (``ddof=1``), reported beside the indices' mean over draws and the main-design value, so the
  small-sample bias of the capped design is visible (:func:`posterior_draws`). scikit-learn's
  ``sample_y`` and ``predict(return_cov=True)`` are never used: they include the white noise.

Classification of input i in column k (:class:`InputResult`), with S the first-order and T the
total index of the main design:

* *moves it*: ``T >= 0.05`` (:data:`MOVES`);
* *acts only together*: ``T - S >= 0.05`` with ``S < 0.05`` (:data:`TOGETHER`);
* *range*: the main-effect curve's maximum minus its minimum, in the column's output units (dex
  where the statistic's ``value_scale`` is ``log10``);
* *direction*: ``non-monotonic`` when, along the curve, both its largest rise from a running
  minimum and its largest fall from a running maximum exceed :data:`NON_MONOTONIC_SDS` (2) times
  the curve's median latent sd; otherwise ``rising`` or ``falling`` by the sign of the curve's
  last value minus its first, and ``flat`` when that change is exactly zero (an input the column
  ignores outright);
* *inert* (per input, over the whole emulator): ``T < 0.01`` (:data:`INERT`) in every supported
  column of every declared statistic.

The command side (:func:`sensitivity_command`, ``mimic-bench.py sensitivity --spec S --emulator
ID [--substeps N] [--n N] [--draws N] [--seed N]``) loads the spec, then, holding the store lock
throughout (as ``emulate --validate`` does), loads and verifies the emulator, refuses one whose
recorded reducer-set identity differs from the reloaded spec's current one or whose inputs are
not the spec's, computes the analysis, writes
``<store>/emulators/<id>/sensitivity-ss<SubSteps>-<settings hash>.json`` and a Markdown table per
statistic beside it (``.md``), and prints the inert inputs. SubSteps: when the emulator has a
``u_SubSteps`` input (the spec's ``substeps`` is a range), ``--substeps`` defaults to the
template's ``SubSteps`` and must lie in the range; it is conditioned at its unit value
``(log10 N - log10 low) / (log10 high - log10 low)``, as the design maps a run's SubSteps. When
the emulator has none (``substeps`` fixed or absent), ``--substeps`` is refused and SubSteps is the
fixed (or held) value, which names the file. The settings hash is the first 12 hex digits of the
SHA-256 of the canonical JSON of every declared setting (:meth:`SensitivitySettings.as_json`,
SubSteps included), which the file records.

Usage:
    settings = SensitivitySettings(n=4096, draws=100, seed=0)
    result = analyse_sensitivity(emulator, {"u_SubSteps": 0.5}, settings)
    result.columns[0].inputs[0].total, result.inert
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

import numpy as np
import yaml
from mimic_bench.calibration_spec import (
    SUBSTEPS_KEY,
    CalibrationSpec,
    is_held_substeps_text,
    load_calibration_spec,
)
from mimic_bench.design import SUBSTEPS_UNIT_COLUMN
from mimic_bench.multi_emulator import EMULATORS, MultiEmulator, load_emulator
from mimic_bench.reduction import reducer_set_identity
from mimic_bench.statistics import StatisticError, load_mimic_helpers
from mimic_bench.store_files import StoreLock, _write_atomic, _write_json
from mimic_bench.training import TrainingError, column_id, input_names
from mimic_bench.validation import recorded_verdicts
from scipy.linalg import LinAlgError, cholesky
from scipy.stats import qmc, sobol_indices

FORMAT_VERSION = 1
"""The version of the layout of ``sensitivity-ss<N>-<hash>.json``."""

MOVES = 0.05
"""An input moves a column when its total index is at least this."""

TOGETHER = 0.05
"""An input acts only together when its total minus first-order index is at least this, its
first-order index below :data:`MOVES`."""

INERT = 0.01
"""An input is inert when its total index is below this in every supported column."""

NON_MONOTONIC_SDS = 2.0
"""A curve is non-monotonic when its largest rise and its largest fall both exceed this many of its
median latent sds."""

DRAW_CAP = 2048
"""The most points of the capped Saltelli design the posterior draws are taken on."""

SEED_MAX = 2**32 - 1
"""The largest seed."""

RISING, FALLING, FLAT, NON_MONOTONIC = "rising", "falling", "flat", "non-monotonic"
"""The directions of a main-effect curve."""

DEX = "dex"
"""The unit of a range of a ``log10`` statistic."""


class SensitivityError(ValueError):
    """A sensitivity analysis that cannot be made as asked: settings out of range, an emulator of
    another reducer set or with inputs that are not the spec's, a SubSteps value refused, or a
    capped design with no room. A refused input (exit 1)."""


def _is_power_of_two(value: int) -> bool:
    return value >= 1 and value & (value - 1) == 0


@dataclass(frozen=True)
class SensitivitySettings:
    """The declared settings of one analysis.

    Attributes:
        n: The main design's base sample (a power of two): ``n (d + 2)`` points.
        draws: Posterior draws of each column (at least 2, so their sd is defined).
        seed: The seed of every sample (the main design, the main-effect sample, the capped
            design and the draws each take their own stream of it), 0 to 2**32 - 1.
        substeps: The SubSteps value the analysis is made at (recorded; it names the file).
        grid: Grid points of each main-effect curve, evenly spaced over [0, 1] (at least 2).
        effect_sample: Sobol points the other inputs are averaged over (a power of two).
        draw_cap: The most points of the capped design of the draws.
        jitter: Added to the latent covariance's diagonal before its Cholesky factor, as a
            fraction of the column's prior latent variance (its rounding error scales with it).
    """

    n: int = 4096
    draws: int = 100
    seed: int = 0
    substeps: int | None = None
    grid: int = 21
    effect_sample: int = 256
    draw_cap: int = DRAW_CAP
    jitter: float = 1e-10

    def __post_init__(self) -> None:
        for name, minimum in (("n", 1), ("draws", 2), ("grid", 2), ("effect_sample", 1)):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
                raise SensitivityError(
                    f"{name} must be an integer of at least {minimum}, found " f"{value!r}"
                )
        for name in ("n", "effect_sample"):
            if not _is_power_of_two(getattr(self, name)):
                raise SensitivityError(
                    f"{name} must be a power of two (the balance of Sobol points), found "
                    f"{getattr(self, name)}"
                )
        if isinstance(self.seed, bool) or not isinstance(self.seed, int):
            raise SensitivityError(f"seed must be an integer, found {self.seed!r}")
        if not 0 <= self.seed <= SEED_MAX:
            raise SensitivityError(
                f"seed must be in [0, {SEED_MAX}] (2**32 - 1), found {self.seed}"
            )
        if isinstance(self.draw_cap, bool) or not isinstance(self.draw_cap, int):
            raise SensitivityError(f"draw_cap must be an integer, found {self.draw_cap!r}")
        if not (isinstance(self.jitter, float) and math.isfinite(self.jitter) and self.jitter >= 0):
            raise SensitivityError(f"jitter must be a finite float >= 0, found {self.jitter!r}")

    def as_json(self) -> dict[str, Any]:
        """The settings as JSON-able data (what the settings hash covers)."""
        return asdict(self)

    def identity(self) -> str:
        """The SHA-256 of the canonical JSON of :meth:`as_json`."""
        text = json.dumps(self.as_json(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(text.encode()).hexdigest()


def capped_base(dimensions: int, cap: int = DRAW_CAP) -> int:
    """The largest power of two ``base`` with ``base (dimensions + 2) <= cap``.

    Example: 14 free inputs, cap 2048: 2048 / 16 = 128, so 128 (2048 points); 4 inputs: 2048 / 6
    = 341.3, so 256 (1536 points).

    Raises:
        SensitivityError: If even a base of 1 does not fit.
    """
    if dimensions < 1:
        raise SensitivityError(f"no free input to vary ({dimensions})")
    room = cap // (dimensions + 2)
    if room < 1:
        raise SensitivityError(
            f"a capped design of {cap} points has no room for {dimensions} free inputs (needs "
            f"{dimensions + 2} per base point)"
        )
    return 1 << (room.bit_length() - 1)


def _streams(seed: int) -> list[np.random.Generator]:
    """Four independent generators of one seed: the main design, the main-effect sample, the
    capped design and the draws."""
    return [np.random.default_rng(child) for child in np.random.SeedSequence(seed).spawn(4)]


def saltelli_design(dimensions: int, n: int, rng: np.random.Generator) -> np.ndarray:
    """The Saltelli design of ``dimensions`` unit-cube inputs, base sample ``n``.

    A and B are the two halves of one scrambled Sobol sample of ``2 d`` dimensions (as
    ``scipy.stats.sobol_indices`` samples them); the rows are A, then B, then each AB_i (A with
    column i from B), shape ``(n (d + 2), d)``.
    """
    sample = qmc.Sobol(d=2 * dimensions, scramble=True, rng=rng, bits=64).random(n)
    A, B = sample[:, :dimensions], sample[:, dimensions:]
    pages = []
    for i in range(dimensions):
        page = A.copy()
        page[:, i] = B[:, i]
        pages.append(page)
    return np.vstack([A, B, *pages])


def saltelli_indices(values: np.ndarray, n: int, dimensions: int) -> tuple[np.ndarray, np.ndarray]:
    """First-order and total indices of each output from its values on a Saltelli design.

    Args:
        values: Shape ``(outputs, n (d + 2))``, in :func:`saltelli_design`'s row order.
        n: The base sample.
        dimensions: d.

    Returns:
        ``(first, total)``, each shape ``(outputs, d)``, by ``scipy.stats.sobol_indices`` (an
        output that does not vary has zero indices, as scipy sets them).
    """
    values = np.atleast_2d(np.asarray(values, dtype=np.float64))
    outputs = values.shape[0]
    if values.shape[1] != n * (dimensions + 2):
        raise ValueError(f"values of shape {values.shape}: expected (s, {n * (dimensions + 2)})")
    f_A = values[:, :n]
    f_B = values[:, n : 2 * n]
    f_AB = values[:, 2 * n :].reshape(outputs, dimensions, n).transpose(1, 0, 2)
    result = sobol_indices(func={"f_A": f_A, "f_B": f_B, "f_AB": f_AB}, n=n)
    first = np.asarray(result.first_order, dtype=np.float64).reshape(outputs, dimensions)
    total = np.asarray(result.total_order, dtype=np.float64).reshape(outputs, dimensions)
    return first, total


def main_effects(
    emulator: Any,
    columns: Sequence[tuple[str, str]],
    conditioned: Mapping[str, float],
    dimensions: int,
    grid: np.ndarray,
    sample: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    """Each column's main-effect curve along each free input, and its median latent sd.

    For input i and grid value g, the curve is the emulator mean averaged over ``sample`` (the
    free inputs' points) with input i set to g.

    Returns:
        ``(curves, median_sd)``: shape ``(columns, d, grid)`` and ``(columns, d)``, the latter the
        median of ``sqrt(var_emu)`` over every point evaluated for the curve.
    """
    curves = np.empty((len(columns), dimensions, grid.size))
    median_sd = np.empty((len(columns), dimensions))
    for i in range(dimensions):
        points = np.tile(sample, (grid.size, 1))
        points[:, i] = np.repeat(grid, sample.shape[0])
        prediction = emulator.predict(points, conditioned, columns)
        mean = prediction.mean.reshape(grid.size, sample.shape[0], len(columns))
        curves[:, i, :] = mean.mean(axis=1).T
        median_sd[:, i] = np.median(np.sqrt(np.maximum(prediction.var_emu, 0.0)), axis=0)
    return curves, median_sd


def prior_variance(
    emulator: Any, column: tuple[str, str], points: np.ndarray, conditioned: Mapping[str, float]
) -> float:
    """The mean prior latent variance of one column at ``points``, in output units squared: the
    fitted signal kernel's diagonal (no white noise) times ``y_sd^2``, through the emulator's
    public ``model(column)`` and ``full_inputs``."""
    model = emulator.model(column)
    full = emulator.full_inputs(points, conditioned)
    return float(model.y_sd**2 * np.mean(model.signal.diag(full)))


def posterior_draws(
    emulator: Any,
    column: tuple[str, str],
    points: np.ndarray,
    conditioned: Mapping[str, float],
    draws: int,
    jitter: float,
    rng: np.random.Generator,
) -> np.ndarray:
    """``draws`` joint draws of one column's latent function at ``points``, shape
    ``(draws, points)``, in output units: ``mean + L z``, ``L`` the lower Cholesky factor of the
    emulator's ``latent_covariance`` (no nugget) plus ``jitter`` times the column's prior latent
    variance (:func:`prior_variance`) on its diagonal. A zero prior latent variance gives draws
    equal to the mean.

    Raises:
        RuntimeError: If the jittered covariance has no Cholesky factor (an internal failure).
    """
    mean = emulator.predict(points, conditioned, [column]).mean[:, 0]
    scale = prior_variance(emulator, column, points, conditioned)
    if not scale > 0:
        return np.tile(mean, (draws, 1))
    covariance = np.asarray(emulator.latent_covariance(points, column, conditioned))
    jittered = covariance + np.eye(points.shape[0]) * (jitter * scale)
    try:
        factor = cholesky(jittered, lower=True, check_finite=True)
    except LinAlgError as exc:
        raise RuntimeError(
            f"column {column}: the latent covariance on {points.shape[0]} points plus a jitter of "
            f"{jitter:g} times its prior latent variance ({scale:.3g}) has no Cholesky factor "
            f"({exc})"
        ) from exc
    z = rng.standard_normal((points.shape[0], draws))
    return (mean[:, None] + factor @ z).T


def curve_direction(curve: np.ndarray, median_sd: float) -> tuple[str, float, float]:
    """The direction of a main-effect curve, with its largest rise from a running minimum and its
    largest fall from a running maximum (see the module docstring)."""
    curve = np.asarray(curve, dtype=np.float64)
    rise = float(np.max(curve - np.minimum.accumulate(curve)))
    fall = float(np.max(np.maximum.accumulate(curve) - curve))
    threshold = NON_MONOTONIC_SDS * median_sd
    if rise > threshold and fall > threshold:
        return NON_MONOTONIC, rise, fall
    change = float(curve[-1] - curve[0])
    if change > 0:
        return RISING, rise, fall
    if change < 0:
        return FALLING, rise, fall
    return FLAT, rise, fall


@dataclass(frozen=True)
class Spread:
    """An index over the posterior draws: its mean and standard deviation (``ddof=1``)."""

    mean: float
    sd: float

    def as_json(self) -> dict[str, float]:
        return {"mean": self.mean, "sd": self.sd}


@dataclass(frozen=True)
class InputResult:
    """One input's indices and classification in one column.

    Attributes:
        input: The input's name.
        first, total: The first-order and total indices of the emulator mean (main design).
        first_draws, total_draws: Their mean and sd over the posterior draws (capped design).
        moves: ``total >= MOVES``.
        acts_only_together: ``total - first >= TOGETHER`` with ``first < MOVES``.
        range: The main-effect curve's maximum minus its minimum, in output units.
        direction: :data:`RISING`, :data:`FALLING`, :data:`FLAT` or :data:`NON_MONOTONIC`.
        rise, fall: The curve's largest rise from a running minimum and fall from a running
            maximum.
        median_sd: The median latent sd over the curve's points.
        curve: The main-effect curve on the grid.
    """

    input: str
    first: float
    total: float
    first_draws: Spread
    total_draws: Spread
    moves: bool
    acts_only_together: bool
    range: float
    direction: str
    rise: float
    fall: float
    median_sd: float
    curve: tuple[float, ...] = field(repr=False)

    @property
    def role(self) -> str:
        """``acts only together``, ``moves it`` or ``""``, as the Markdown table shows it."""
        if self.acts_only_together:
            return "acts only together"
        return "moves it" if self.moves else ""

    def as_json(self) -> dict[str, Any]:
        return {
            "input": self.input,
            "first": self.first,
            "total": self.total,
            "first_draws": self.first_draws.as_json(),
            "total_draws": self.total_draws.as_json(),
            "moves": self.moves,
            "acts_only_together": self.acts_only_together,
            "range": self.range,
            "direction": self.direction,
            "rise": self.rise,
            "fall": self.fall,
            "median_latent_sd": self.median_sd,
            "main_effect": list(self.curve),
        }


@dataclass(frozen=True)
class ColumnResult:
    """One supported column's results, one :class:`InputResult` per free input in order."""

    column: tuple[str, str]
    inputs: tuple[InputResult, ...]

    def input(self, name: str) -> InputResult:
        """The result of one input."""
        for entry in self.inputs:
            if entry.input == name:
                return entry
        raise KeyError(name)


@dataclass(frozen=True)
class Sensitivity:
    """What :func:`analyse_sensitivity` returns.

    Attributes:
        settings: The settings.
        free: The free inputs, in the emulator's order.
        conditioned: The conditioned inputs with their unit values.
        main_points: The main design's points, ``n (d + 2)``.
        draw_base, draw_points: The capped design's base sample and points.
        grid: The main-effect grid.
        columns: The supported columns' results, in the emulator's order.
        inert: The inputs inert in every column.
    """

    settings: SensitivitySettings
    free: tuple[str, ...]
    conditioned: Mapping[str, float]
    main_points: int
    draw_base: int
    draw_points: int
    grid: tuple[float, ...]
    columns: tuple[ColumnResult, ...]
    inert: tuple[str, ...]


def analyse_sensitivity(
    emulator: Any,
    conditioned: Mapping[str, float],
    settings: SensitivitySettings,
    columns: Sequence[tuple[str, str]] | None = None,
) -> Sensitivity:
    """The indices, main effects, classification and posterior spread of each supported column
    (or of ``columns``) of ``emulator`` (see the module docstring).

    ``emulator`` is a :class:`~mimic_bench.multi_emulator.MultiEmulator` or any object with its
    ``inputs``, ``supported``, ``full_inputs(points, conditioned)``, ``predict(points,
    conditioned, columns)``, ``latent_covariance(points, column, conditioned)`` and
    ``model(column)`` (with ``y_sd`` and the ``signal`` kernel).

    Raises:
        SensitivityError: If no input is free or the capped design has no room.
        EmulatorError: If a conditioned name is not an input.
    """
    conditioned = dict(conditioned)
    free = tuple(name for name in emulator.inputs if name not in conditioned)
    d = len(free)
    base = capped_base(d, settings.draw_cap)
    names = list(emulator.supported if columns is None else columns)
    if not names:
        raise SensitivityError("the emulator has no supported column to analyse")
    main_rng, effect_rng, draw_design_rng, draw_rng = _streams(settings.seed)

    design = saltelli_design(d, settings.n, main_rng)
    mean = emulator.predict(design, conditioned, names).mean
    first, total = saltelli_indices(mean.T, settings.n, d)

    grid = np.linspace(0.0, 1.0, settings.grid)
    sample = qmc.Sobol(d=d, scramble=True, rng=effect_rng, bits=64).random(settings.effect_sample)
    curves, median_sd = main_effects(emulator, names, conditioned, d, grid, sample)

    draw_design = saltelli_design(d, base, draw_design_rng)
    results = []
    for k, name in enumerate(names):
        values = posterior_draws(
            emulator, name, draw_design, conditioned, settings.draws, settings.jitter, draw_rng
        )
        first_draws, total_draws = saltelli_indices(values, base, d)
        entries = []
        for i, input_name in enumerate(free):
            s, t = float(first[k, i]), float(total[k, i])
            curve = curves[k, i]
            direction, rise, fall = curve_direction(curve, float(median_sd[k, i]))
            entries.append(
                InputResult(
                    input=input_name,
                    first=s,
                    total=t,
                    first_draws=Spread(
                        float(np.mean(first_draws[:, i])), float(np.std(first_draws[:, i], ddof=1))
                    ),
                    total_draws=Spread(
                        float(np.mean(total_draws[:, i])), float(np.std(total_draws[:, i], ddof=1))
                    ),
                    moves=t >= MOVES,
                    acts_only_together=(t - s >= TOGETHER) and s < MOVES,
                    range=float(np.max(curve) - np.min(curve)),
                    direction=direction,
                    rise=rise,
                    fall=fall,
                    median_sd=float(median_sd[k, i]),
                    curve=tuple(float(x) for x in curve),
                )
            )
        results.append(ColumnResult(tuple(name), tuple(entries)))
    inert = tuple(name for i, name in enumerate(free) if bool(np.all(total[:, i] < INERT)))
    return Sensitivity(
        settings=settings,
        free=free,
        conditioned=conditioned,
        main_points=int(design.shape[0]),
        draw_base=base,
        draw_points=int(draw_design.shape[0]),
        grid=tuple(float(x) for x in grid),
        columns=tuple(results),
        inert=inert,
    )


# The command.


def _template_substeps(spec: CalibrationSpec) -> int | None:
    """The template's ``SubSteps`` as the run files read it (``BaseLoader``), or None when it has
    none that :func:`~mimic_bench.calibration_spec.is_held_substeps_text` accepts."""
    try:
        content = yaml.load(spec.template.read_bytes().decode("utf-8"), Loader=yaml.BaseLoader)
    except (OSError, UnicodeDecodeError, yaml.YAMLError):
        return None
    if not isinstance(content, dict):
        return None
    value = content.get(SUBSTEPS_KEY)
    return int(value) if is_held_substeps_text(value) else None


def resolve_substeps(
    spec: CalibrationSpec, emulator: MultiEmulator, requested: int | None
) -> tuple[int, dict[str, float]]:
    """The SubSteps value of the analysis and the conditioned inputs it gives.

    Raises:
        SensitivityError: If ``requested`` is given for an emulator without a SubSteps input, lies
            outside the spec's range, or is absent while the template's value cannot be read or
            lies outside it.
    """
    if SUBSTEPS_UNIT_COLUMN not in emulator.inputs:
        if requested is not None:
            raise SensitivityError(
                f"--substeps: emulator {emulator.identity} has no {SUBSTEPS_UNIT_COLUMN} input "
                f"(the spec {spec.source} does not vary {SUBSTEPS_KEY}), so {SUBSTEPS_KEY} is the "
                "spec's fixed value and cannot be chosen"
            )
        if spec.substeps is not None and spec.substeps.fixed is not None:
            return int(spec.substeps.fixed), {}
        for held in spec.held_fixed:
            if held.key == SUBSTEPS_KEY:
                return int(held.value), {}
        raise SensitivityError(f"{spec.source}: no {SUBSTEPS_KEY} value is held")
    if spec.substeps is None or spec.substeps.range is None:
        raise SensitivityError(
            f"emulator {emulator.identity} has a {SUBSTEPS_UNIT_COLUMN} input but the spec "
            f"{spec.source} does not vary {SUBSTEPS_KEY}"
        )
    low, high = spec.substeps.range
    value = requested
    if value is None:
        value = _template_substeps(spec)
        if value is None:
            raise SensitivityError(
                f"{spec.template}: no {SUBSTEPS_KEY} value to default --substeps to; pass "
                f"--substeps in [{low}, {high}]"
            )
        origin = f"the template's {SUBSTEPS_KEY}"
    else:
        origin = "--substeps"
    if not low <= value <= high:
        raise SensitivityError(
            f"{origin} {value} is outside the spec's substeps range [{low}, {high}]"
        )
    unit = (math.log10(value) - math.log10(low)) / (math.log10(high) - math.log10(low))
    return int(value), {SUBSTEPS_UNIT_COLUMN: float(unit)}


def _current_reducer_identity(spec: CalibrationSpec) -> str:
    try:
        return reducer_set_identity(spec, load_mimic_helpers(spec.repo_root))
    except StatisticError as exc:
        raise SensitivityError(str(exc)) from exc


def check_emulator(spec: CalibrationSpec, emulator: MultiEmulator) -> None:
    """Refuse an emulator of another reducer set, or whose inputs are not the spec's.

    Raises:
        SensitivityError: As described.
    """
    current = _current_reducer_identity(spec)
    if emulator.reducer_set_identity != current:
        raise SensitivityError(
            f"emulator {emulator.identity}: fitted under reducer set "
            f"{emulator.reducer_set_identity}, but the spec {spec.source} now gives reducer set "
            f"{current} (a changed statistic, reduction code or extension file); its training "
            "runs are not this spec's, so it is refused: refit it"
        )
    expected = input_names(spec)
    if tuple(emulator.inputs) != tuple(expected):
        raise SensitivityError(
            f"emulator {emulator.identity}: inputs {list(emulator.inputs)} are not the spec's "
            f"{list(expected)}"
        )


def sensitivity_paths(
    store: Path, emulator: str, settings: SensitivitySettings
) -> tuple[Path, Path]:
    """``<store>/emulators/<id>/sensitivity-ss<N>-<hash12>.json`` and its ``.md``."""
    stem = f"sensitivity-ss{settings.substeps}-{settings.identity()[:12]}"
    directory = Path(store) / EMULATORS / emulator
    return directory / f"{stem}.json", directory / f"{stem}.md"


@dataclass(frozen=True)
class StatisticInfo:
    """What the report says of one declared statistic."""

    name: str
    kind: str
    value_scale: str
    output_space: str

    @property
    def range_units(self) -> str:
        """``dex`` for a ``log10`` statistic, else its output space's units."""
        return DEX if self.value_scale == "log10" else "output units"


def statistic_infos(spec: CalibrationSpec) -> tuple[StatisticInfo, ...]:
    """Each declared statistic's kind, value scale and output space (through the registry)."""
    infos = []
    for statistic in spec.statistics:
        kind = spec.registry.statistic_kind(statistic.kind)
        infos.append(
            StatisticInfo(
                statistic.name,
                statistic.kind,
                statistic.needs.value_scale,
                kind.output_space(statistic.definition),
            )
        )
    return tuple(infos)


def sensitivity_document(
    result: Sensitivity,
    emulator: MultiEmulator,
    spec: CalibrationSpec,
    infos: Sequence[StatisticInfo],
) -> dict[str, Any]:
    """The JSON record of an analysis."""
    by_column = {column.column: column for column in result.columns}
    statistics = []
    for info in infos:
        columns = []
        for column in emulator.columns:
            name = column_id(column)
            if column.statistic != info.name or name not in by_column:
                continue
            columns.append(
                {
                    "label": column.label,
                    "group": column.group,
                    "centre": column.centre,
                    "snapshot": column.snapshot,
                    "inputs": [entry.as_json() for entry in by_column[name].inputs],
                }
            )
        statistics.append(
            {
                "name": info.name,
                "kind": info.kind,
                "value_scale": info.value_scale,
                "output_space": info.output_space,
                "range_units": info.range_units,
                "columns": columns,
            }
        )
    settings = result.settings
    return {
        "format_version": FORMAT_VERSION,
        "emulator": emulator.identity,
        "spec": str(spec.source),
        "reducer_set_identity": emulator.reducer_set_identity,
        "settings": settings.as_json(),
        "settings_sha256": settings.identity(),
        "thresholds": {
            "moves": MOVES,
            "together": TOGETHER,
            "inert": INERT,
            "non_monotonic_sds": NON_MONOTONIC_SDS,
        },
        "free_inputs": list(result.free),
        "conditioned": dict(result.conditioned),
        "main_design": {
            "n": settings.n,
            "dimensions": len(result.free),
            "points": result.main_points,
        },
        "draw_design": {
            "cap": settings.draw_cap,
            "base": result.draw_base,
            "dimensions": len(result.free),
            "points": result.draw_points,
            "draws": settings.draws,
            "jitter": settings.jitter,
            "variance": "var_emu (the latent function; no nugget)",
        },
        "grid": list(result.grid),
        "inert_inputs": list(result.inert),
        "statistics": statistics,
        "unsupported": [
            {"statistic": e.column.statistic, "label": e.column.label, "reason": e.reason}
            for e in emulator.unsupported
        ],
    }


def _number(value: float) -> str:
    return f"{value:.3f}"


def sensitivity_markdown(document: Mapping[str, Any]) -> str:
    """A Markdown table per statistic of an analysis record."""
    lines = [
        f"# Sensitivity of emulator {document['emulator'][:12]}",
        "",
        f"SubSteps {document['settings']['substeps']}; main design n = "
        f"{document['main_design']['n']} ({document['main_design']['points']} points); "
        f"{document['draw_design']['draws']} posterior draws on a capped design of base "
        f"{document['draw_design']['base']} ({document['draw_design']['points']} points); "
        f"settings {document['settings_sha256'][:12]}.",
        "",
        "Indices are of the emulator mean; draws are mean ± sd over the posterior draws of the "
        "latent function (no nugget).",
        "",
        f"Inert inputs (total < {INERT:g} in every supported column): "
        + (", ".join(document["inert_inputs"]) or "none"),
        "",
    ]
    for statistic in document["statistics"]:
        lines += [
            f"## {statistic['name']} ({statistic['kind']})",
            "",
            f"Output space: {statistic['output_space']}. Ranges in {statistic['range_units']}.",
            "",
        ]
        if not statistic["columns"]:
            lines += ["No supported column.", ""]
            continue
        lines += [
            "| column | input | first | first (draws) | total | total (draws) | role | range "
            "| direction |",
            "|---|---|---|---|---|---|---|---|---|",
        ]
        for column in statistic["columns"]:
            for entry in column["inputs"]:
                first, total = entry["first_draws"], entry["total_draws"]
                role = (
                    "acts only together"
                    if entry["acts_only_together"]
                    else ("moves it" if entry["moves"] else "")
                )
                lines.append(
                    f"| {column['label']} | {entry['input']} | {_number(entry['first'])} | "
                    f"{_number(first['mean'])} ± {_number(first['sd'])} | "
                    f"{_number(entry['total'])} | {_number(total['mean'])} ± "
                    f"{_number(total['sd'])} | {role} | {entry['range']:.4g} | "
                    f"{entry['direction']} |"
                )
        lines.append("")
    if document["unsupported"]:
        lines += ["## Unsupported columns", ""]
        lines += [
            f"- {e['statistic']} {e['label']}: {e['reason']}" for e in document["unsupported"]
        ]
        lines.append("")
    return "\n".join(lines)


def sensitivity_command(
    spec_path: Path,
    repo_root: Path,
    emulator_id: str,
    *,
    substeps: int | None = None,
    n: int = SensitivitySettings.n,
    draws: int = SensitivitySettings.draws,
    seed: int = SensitivitySettings.seed,
    report: Callable[[str], None] = print,
) -> int:
    """Run ``sensitivity``: analyse a stored emulator, write the JSON and Markdown, print the
    inert inputs (see the module docstring). Returns 0.

    Raises:
        CalibrationSpecError, MetadataError, ExtensionError: If the spec is refused.
        EmulatorError: If the emulator is unknown or fails verification.
        SensitivityError: If the settings, the SubSteps value or the emulator are refused.
        TrainingError: If the spec's store does not exist.
        StoreLockedError: If the store is locked.
    """
    SensitivitySettings(n=n, draws=draws, seed=seed)  # refuse bad settings before any reading
    spec = load_calibration_spec(Path(spec_path), Path(repo_root))
    store = spec.store
    if not store.is_dir():
        raise TrainingError(f"{store}: the spec's run store does not exist")
    infos = statistic_infos(spec)
    with StoreLock(store):
        emulator = load_emulator(store, emulator_id)
        check_emulator(spec, emulator)
        for line in recorded_verdicts(store, emulator_id):
            report(f"validation: {line}")
        value, conditioned = resolve_substeps(spec, emulator, substeps)
        settings = SensitivitySettings(n=n, draws=draws, seed=seed, substeps=value)
        report(
            f"sensitivity of emulator {emulator.identity} at {SUBSTEPS_KEY} {value}: "
            f"{len(emulator.models)} columns, main design n = {n}, {draws} draws, seed {seed}"
        )
        result = analyse_sensitivity(emulator, conditioned, settings)
        document = sensitivity_document(result, emulator, spec, infos)
        json_path, markdown_path = sensitivity_paths(store, str(emulator.identity), settings)
        _write_json(json_path, document)
        _write_atomic(markdown_path, sensitivity_markdown(document).encode("utf-8"))
    report(
        f"free inputs {list(result.free)}, conditioned {dict(result.conditioned)}; capped design "
        f"of the draws: base {result.draw_base}, {result.draw_points} points (cap "
        f"{settings.draw_cap})"
    )
    report(f"inert inputs: {', '.join(result.inert) if result.inert else 'none'}")
    report(f"wrote {json_path}")
    report(f"wrote {markdown_path}")
    return 0
