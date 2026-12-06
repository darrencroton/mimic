"""The multi-output emulator: one Gaussian process per supported training column, and ``emulate``.

Model. For each supported column of a :class:`~mimic_bench.training.TrainingData` (fitted on the
rows where that column is finite), a scikit-learn ``GaussianProcessRegressor`` with the kernel
``ConstantKernel x Matern(nu=2.5, one length scale per input) + WhiteKernel``: the first term is
the latent function (its signal), the white-noise term the fitted nugget, which absorbs scatter the
declared noise does not describe. ``y`` is standardised (its training mean and population standard
deviation ``sd_y``); the declared noise enters as ``alpha = V / sd_y^2`` per training point; the
hyperparameters are fitted by maximum marginal likelihood (ML-II: L-BFGS-B from the declared
initial values, then from ``restarts`` points drawn log-uniformly within the declared bounds with
the declared seed). :class:`FitSettings` holds every declared value. The inputs are the unit-cube
coordinates of :func:`mimic_bench.training.input_names`, used as given.

Prediction. :meth:`MultiEmulator.predict` returns, in output units, for every supported column, the
mean, the latent variance ``var_emu`` (the posterior variance of the latent function alone, without
the white-noise term, as the n03 probe separated its signal from its nugget, multiplied by the
column's variance scale ``lambda_k``) and the nugget variance (the fitted nugget times
``lambda_k``), separately. The predictive variance of a new run's value at a point is ``var_emu +
nugget + V``, V that run's own noise variance, unscaled; each later command states which terms it
uses. :meth:`MultiEmulator.latent_covariance` returns the joint posterior covariance of the latent
function at given points for one column (no white-noise term), times ``lambda_k``, whose diagonal
is ``var_emu``.
Conditioned inputs (for example ``u_SubSteps``) are fixed at a given unit-cube value and left out
of the points passed.

Variance calibration. Maximum marginal likelihood sizes the latent and nugget variances for the
training data as a whole; nothing guarantees that they describe the emulator's actual error. So
after the fits, each column's latent and nugget variances are multiplied by one scale
``lambda_k`` (:class:`VarianceCalibration`), fitted on the *calibration set*: by default the
newest training set (the last one named), or the set ``emulate --calibrate-set`` names. For each
calibration run the closed-form leave-one-run-out (LORO) residual ``e_i`` and its latent-plus-nugget
variance ``s_i^2`` are read off the fitted model (:func:`leave_one_run_out`: rows that share a run
key, which differ only in the inert coordinate, are left out together, so a run is never predicted
from its own copies), and ``lambda_k`` solves ``mean_i e_i^2 / (lambda s_i^2 + V_i) = 1``
(:func:`fit_variance_scale`), ``V_i`` the run's own counting variance, never scaled. The scale
may be below 1 (an overcautious fit) or above it (an overconfident one), within
[:data:`LAMBDA_MIN`, :data:`LAMBDA_MAX`]; a column with fewer than
:data:`CALIBRATION_MIN_ROWS` calibration runs with a value in it (counted before any row is
dropped for want of a usable variance) keeps 1. It multiplies :meth:`ColumnModel.latent`'s
variance or covariance and :attr:`ColumnModel.nugget`, so every later use of the predictive
variance (validation, region, posterior, sensitivity, benchmark) carries it; the mean and V are
unchanged. It is one number per column, applied over the whole input space although it is fitted
on the calibration set's runs: where that set is a focused wave in a small region, the variance is
calibrated for that region and may be too small far from it.

Storage. :func:`save_emulator` writes ``<store>/emulators/<id>/``: one ``model-NNNN.joblib`` per
fitted column (``joblib.dump`` of the fitted regressor) and ``emulator.json``, which records the
inputs, the columns, the supported list, the unsupported columns with their reasons, the variances
floored, each model's file, SHA-256, hyperparameters, its fitted (unscaled) ``nugget``, its
``calibrated_nugget`` (``lambda_k`` times it, what :attr:`ColumnModel.nugget` returns) and its
``calibration`` record (:meth:`VarianceCalibration.as_json`), the settings with the worker
count, the record's format version (:data:`FORMAT_VERSION`), the scikit-learn and
joblib versions, the training identity, sets, run keys and exclusions, and the reducer-set
identity. Beside them, ``environment.json`` holds the fitting process's environment record
(:func:`mimic_bench.environment.environment`: the bench's commit and local changes, the
libraries', BLAS and LAPACK versions and the interpreter); it is unverified provenance, outside
the id, the store's manifest and the model files' SHA-256 checks, and :func:`load_emulator`
neither reads nor requires it (an emulator saved without it loads as before). The emulator id is
the SHA-256 of ``emulator.json``'s bytes, so it changes whenever a training value, a transform's
code (through the training identity) or a fitted model changes, and not with the environment
record. It is exact to the bytes of the fit: refitting the same data gives the same id in one
process, but a fit in another process (``workers`` above 1, another run) may round its linear
algebra differently and so give another id for an emulator whose predictions agree to rounding.
:func:`load_emulator`, before unpickling anything, recomputes the id from ``emulator.json`` and
requires it to equal both the requested id and the directory's name, then requires the installed
scikit-learn and joblib versions to equal the recorded ones and every model file's SHA-256 to equal
the recorded one (hashed in chunks), refusing any mismatch (:class:`EmulatorError`); only then does
it unpickle the models, one file at a time, each from bytes it hashes again as it reads them (a file
changed after the first check is refused), releasing each file's bytes once its model is built, so
its memory holds the models and one file, not every file as well.
joblib, scikit-learn's own dependency, is not pinned by the bench, so the version check is its only
control. Unpickling runs code: load only emulators this instrument wrote into a store you trust.

The ``emulate`` command (:func:`emulate_command`) loads a spec, reads the training data while
holding the store lock (a locked store is refused then), fits with the lock released (so a long fit
does not block ``run``), columns in parallel over ``workers`` processes (each given plain arrays
only, its BLAS and OpenMP threads limited to ``cpu_count // workers``, at least 1), then saves
while holding the lock again, and prints the id, the supported and unsupported columns and, per
statistic, the median and range of ``lambda_k`` and the count of each calibration flag. A
``calibrate_set`` that is not one of the training sets is refused after the training data is read
and before any column is fitted. A
lock another command takes during the fit does not discard the finished fit: the command waits for
it, polling every :data:`LOCK_POLL_S` seconds and reporting on stdout that it is waiting,
and for which holder, every :data:`LOCK_REPORT_S` seconds, and saves once it is free. SIGINT or
SIGTERM while it waits ends the command (exit 2) with a message that the fitted emulator was not
saved; one arriving while it holds the lock and saves lets the save finish, and then the command
reports it and exits 2, saying the emulator was saved.

Usage:
    emulator = fit_emulator(data, FitSettings(restarts=1, seed=0), workers=4)
    identity = save_emulator(emulator, spec.store)
    emulator = load_emulator(spec.store, identity)
    prediction = emulator.predict(points, {"u_SubSteps": 0.5})
"""

from __future__ import annotations

import hashlib
import io
import json
import math
import multiprocessing
import os
import re
import shutil
import signal
import sys
import threading
import time
import uuid
import warnings
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

import joblib
import numpy as np
import sklearn
from mimic_bench.calibration_spec import load_calibration_spec
from mimic_bench.component_contracts import TargetColumn
from mimic_bench.environment import environment
from mimic_bench.store_files import LOCK_NAME, StoreLock, StoreLockedError
from mimic_bench.training import (
    MIN_FINITE_FRACTION,
    VARIANCE_FLOOR,
    TrainingData,
    TrainingError,
    TrainingOptions,
    Unsupported,
    column_id,
    training_data,
)
from scipy.linalg import cho_solve, solve_triangular
from scipy.optimize import brentq
from sklearn.exceptions import ConvergenceWarning
from sklearn.gaussian_process import GaussianProcessRegressor
from sklearn.gaussian_process.kernels import ConstantKernel, Matern, WhiteKernel
from threadpoolctl import threadpool_limits

EMULATORS = "emulators"
"""The store's directory of saved emulators."""

EMULATOR_JSON = "emulator.json"
"""The file in an emulator's directory that its id hashes."""

ENVIRONMENT_JSON = "environment.json"
"""The sidecar in an emulator's directory holding the fitting process's environment record
(:func:`mimic_bench.environment.environment`): unverified provenance, outside the id."""

FORMAT_VERSION = 3
"""The version of ``emulator.json``'s layout: 3 records each model's variance calibration
(``calibration``, ``calibrated_nugget``); 2 recorded the worker count in ``settings`` (1 did
not). A record of another version is refused, naming both versions."""

LAMBDA_MIN = 1e-3
LAMBDA_MAX = 1e3
"""The range of a column's variance scale. A scale outside it would say the fitted variance is
off by more than a factor of about 30 in sd either way, which is no longer a calibration of the
GP's variance but a sign that it does not describe the emulator's error at all; the scale is then
held at the bound and flagged (:data:`LOWER`, :data:`UPPER`) rather than extrapolated."""

CALIBRATION_MIN_ROWS = 30
"""The fewest calibration runs that fit a scale, counting the runs with a value in the column (one
row each), before any row is dropped for want of a usable variance (:data:`S2_FLOOR`). The scale
rests on a mean of ``e^2 / variance`` terms; for Gaussian residuals that mean has a relative
standard deviation of ``sqrt(2 / n)``, 0.26 at 30 runs, so fewer runs would give a scale that is
mostly noise. A column with fewer keeps 1 (:data:`TOO_FEW_ROWS`)."""

S2_FLOOR = 1e-12
"""A calibration row's latent-plus-nugget variance ``s^2`` at or below this fraction of the
column's latent prior variance (the fitted constant, in output units) is treated as none. ``s^2``
is a difference of floating-point numbers (the LORO predictive variance minus the row's noise),
and at the default bounds a true one is never this small (the nugget is at least 1e-8 and the
constant at most 1e3, standardised, a ratio of 1e-11), so anything at or below it is rounding."""

FLOORED_V_MULTIPLE = 10.0
"""A row's counting variance V at most this multiple of :data:`~mimic_bench.training.VARIANCE_FLOOR`
is a floored (noise-free) value. A calibration row with such a V and ``s^2`` at or below
:data:`S2_FLOOR` has no usable variance: its ``e^2 / V`` would be enormous and force the scale to
:data:`UPPER`, so it is dropped from the mean and counted. Ten times the floor separates the floor
and its rounding from any counting variance a real statistic carries."""

SOLVED = "solved"
LOWER = "lower"
UPPER = "upper"
TOO_FEW_ROWS = "too_few_rows"
"""A column's calibration flag: its scale solved inside the range, held at :data:`LAMBDA_MIN`
(the emulator is still overcautious there), held at :data:`LAMBDA_MAX` (still overconfident
there), or left at 1 for want of calibration runs."""

CALIBRATION_FLAGS = (SOLVED, LOWER, UPPER, TOO_FEW_ROWS)
"""Every calibration flag, in the order ``emulate`` reports their counts."""

MODEL_FILE = re.compile(r"model-\d{4}\.joblib")
"""What a model file's name must be (a plain name inside the emulator's directory)."""

EMULATOR_ID = re.compile(r"[0-9a-f]{64}")
"""What an emulator id is: a lower-case SHA-256."""

PREDICT_CHUNK = 2048
"""The most points one prediction step holds in memory per column."""

HASH_CHUNK_BYTES = 1 << 20
"""The chunk a model file is hashed in before anything is unpickled."""

SEED_MAX = 2**32 - 1
"""The largest seed (scikit-learn's ``random_state`` takes a 32-bit unsigned integer)."""

LOCK_POLL_S = 1.0
"""How often ``emulate`` tries again for a store lock taken during its fit."""

LOCK_REPORT_S = 60.0
"""How often ``emulate`` reports that it is still waiting for the store lock."""

EXIT_OK = 0
EXIT_ERROR = 2

_sleep = time.sleep
"""The wait between lock polls (a module attribute, so a test can replace it)."""


class EmulatorError(ValueError):
    """An emulator that cannot be fitted, saved, loaded or evaluated as asked: no supported column,
    an unknown or tampered emulator, a library-version mismatch, or inputs of the wrong shape. A
    refused input (exit 1)."""


@dataclass(frozen=True)
class FitSettings:
    """The declared settings of every column's fit.

    Attributes:
        restarts: Optimiser restarts beyond the first run from the initial values.
        seed: The seed of the restarts' starting points (the same for every column).
        constant_initial, constant_bounds: The signal variance's start and bounds (standardised).
        length_scale_initial, length_scale_bounds: Each input's length scale's start and bounds
            (unit-cube units).
        nugget_initial, nugget_bounds: The white-noise variance's start and bounds
            (standardised).
    """

    restarts: int = 1
    seed: int = 0
    constant_initial: float = 1.0
    constant_bounds: tuple[float, float] = (1e-2, 1e3)
    length_scale_initial: float = 0.3
    length_scale_bounds: tuple[float, float] = (1e-2, 1e2)
    nugget_initial: float = 1e-4
    nugget_bounds: tuple[float, float] = (1e-8, 1.0)

    def __post_init__(self) -> None:
        if isinstance(self.restarts, bool) or not isinstance(self.restarts, int):
            raise EmulatorError(f"restarts must be an integer, found {self.restarts!r}")
        if self.restarts < 0:
            raise EmulatorError(f"restarts must be zero or more, found {self.restarts}")
        if (
            isinstance(self.seed, bool)
            or not isinstance(self.seed, int)
            or not 0 <= self.seed <= SEED_MAX
        ):
            raise EmulatorError(
                f"seed must be an integer in [0, {SEED_MAX}] (2**32 - 1), found {self.seed!r}"
            )

    def as_json(self) -> dict[str, Any]:
        """The settings as JSON-able data."""
        return {
            name: list(value) if isinstance(value, tuple) else value
            for name, value in asdict(self).items()
        }


def library_versions() -> dict[str, str]:
    """The installed scikit-learn and joblib versions, which a saved emulator must match."""
    return {"scikit-learn": sklearn.__version__, "joblib": joblib.__version__}


def make_kernel(dimensions: int, settings: FitSettings) -> Any:
    """``ConstantKernel x Matern(nu=2.5, ARD) + WhiteKernel`` at the declared starts and bounds."""
    signal = ConstantKernel(settings.constant_initial, settings.constant_bounds) * Matern(
        np.full(dimensions, settings.length_scale_initial), settings.length_scale_bounds, nu=2.5
    )
    return signal + WhiteKernel(settings.nugget_initial, settings.nugget_bounds)


@dataclass(frozen=True)
class ColumnFit:
    """What fitting one column gives (plain values, so a worker process can return it).

    Attributes:
        model: The fitted regressor (on standardised y).
        y_mean: The training mean of the column's finite values.
        y_sd: Their population standard deviation.
        n_fit: The training rows it was fitted on.
        convergence_warnings: scikit-learn's ``ConvergenceWarning``s during the fit: an
            optimiser run that did not converge, or a fitted hyperparameter close to a bound (a
            length scale at its upper bound, an inert input, is benign; reported, not judged).
        seconds: The fit's wall time.
    """

    model: Any = field(repr=False)
    y_mean: float
    y_sd: float
    n_fit: int
    convergence_warnings: int
    seconds: float


def fit_column(X: np.ndarray, y: np.ndarray, v: np.ndarray, settings: FitSettings) -> ColumnFit:
    """Fit one column's Gaussian process on its finite rows (see the module docstring).

    Args:
        X: The inputs of the rows where the column is finite.
        y: The column's values there.
        v: Their noise variances (output units squared).
        settings: The declared settings.

    Raises:
        EmulatorError: If the values do not vary (the caller screens such a column first).
    """
    start = time.perf_counter()
    y_mean, y_sd = float(np.mean(y)), float(np.std(y))
    if not y_sd > 0:
        raise EmulatorError("a column whose values do not vary cannot be fitted")
    model = GaussianProcessRegressor(
        make_kernel(X.shape[1], settings),
        alpha=np.asarray(v, dtype=np.float64) / y_sd**2,
        n_restarts_optimizer=settings.restarts,
        random_state=settings.seed,
        normalize_y=False,
    )
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", ConvergenceWarning)
        model.fit(np.asarray(X, dtype=np.float64), (np.asarray(y) - y_mean) / y_sd)
    count = 0
    for warning in caught:
        if issubclass(warning.category, ConvergenceWarning):
            count += 1
        else:  # every other warning is the caller's to see, as if it had not been caught
            warnings.warn_explicit(
                warning.message, warning.category, warning.filename, warning.lineno
            )
    return ColumnFit(model, y_mean, y_sd, int(len(y)), count, time.perf_counter() - start)


_THREAD_LIMITS: Any = None
"""A worker process's BLAS and OpenMP thread limit (kept referenced for the process's life)."""


def _limit_threads(threads: int) -> None:
    """A Pool initializer: limit this worker's BLAS and OpenMP threads to ``threads``, so
    ``workers`` processes do not each start a thread per core."""
    global _THREAD_LIMITS
    _THREAD_LIMITS = threadpool_limits(limits=threads)


def _fit_task(task: tuple[np.ndarray, np.ndarray, np.ndarray, FitSettings]) -> ColumnFit:
    """A worker's task: :func:`fit_column` on plain arrays."""
    return fit_column(*task)


@dataclass(frozen=True)
class VarianceCalibration:
    """One column's variance scale and how it was fitted (see the module docstring).

    Attributes:
        scale: ``lambda_k``, the factor on the latent and nugget variances.
        flag: :data:`SOLVED`, :data:`LOWER`, :data:`UPPER` or :data:`TOO_FEW_ROWS`.
        set: The calibration set's name.
        finite_rows: The calibration runs finite in the column (one row each).
        rows: The training rows (indices into the training record's ``runs``) whose LORO terms
            entered the mean, one per calibration run.
        dropped: The calibration rows left out of the mean for want of a usable variance (``s^2``
            at or below :data:`S2_FLOOR` of the prior and V a floored value).
        f_at_1: ``mean e^2 / (s^2 + V)``, the uncalibrated ratio (1 for a calibrated GP), or None
            when no row entered the mean.
        reason: Why the scale was not fitted (:data:`TOO_FEW_ROWS`), else None.
    """

    scale: float
    flag: str
    set: str
    finite_rows: int
    rows: tuple[int, ...]
    dropped: tuple[int, ...]
    f_at_1: float | None
    reason: str | None = None

    def as_json(self) -> dict[str, Any]:
        """The record's ``calibration`` entry (JSON-able)."""
        return {
            "lambda": self.scale,
            "flag": self.flag,
            "set": self.set,
            "finite_rows": self.finite_rows,
            "rows": list(self.rows),
            "dropped": list(self.dropped),
            "f_at_1": self.f_at_1,
            "reason": self.reason,
        }

    @classmethod
    def from_json(cls, entry: Mapping[str, Any]) -> VarianceCalibration:
        """The calibration of a record's ``calibration`` entry."""
        f_at_1 = entry["f_at_1"]
        return cls(
            scale=float(entry["lambda"]),
            flag=str(entry["flag"]),
            set=str(entry["set"]),
            finite_rows=int(entry["finite_rows"]),
            rows=tuple(int(row) for row in entry["rows"]),
            dropped=tuple(int(row) for row in entry["dropped"]),
            f_at_1=None if f_at_1 is None else float(f_at_1),
            reason=None if entry["reason"] is None else str(entry["reason"]),
        )


def leave_one_run_out(
    model: Any, blocks: Sequence[Sequence[int]]
) -> list[tuple[np.ndarray, np.ndarray]]:
    """The closed-form leave-one-run-out residuals and latent-plus-nugget variances of a fitted
    regressor, in standardised units, for each block of training rows.

    With ``K`` the regressor's training matrix (latent kernel, white noise and the per-row noise
    ``n_i``, its ``alpha`` argument), ``a = K^-1 y`` its ``alpha_`` and ``G`` a block (the rows of
    one run), the residuals of ``y_G`` predicted from every other row are ``e_G = ([K^-1]_GG)^-1
    a_G`` and their predictive covariance is ``C_G = ([K^-1]_GG)^-1``, which holds each row's
    ``n_i``; ``s_i^2 = [C_G]_ii - n_i`` is the latent-plus-nugget part.

    Args:
        model: A fitted ``GaussianProcessRegressor`` (``L_``, ``alpha_`` and ``alpha`` read).
        blocks: Each block's row indices into the regressor's training rows, disjoint.

    Returns:
        Per block, ``(e, s2)`` over its rows in the order given (``s2`` not floored).
    """
    n = model.alpha_.shape[0]
    noise = np.broadcast_to(np.asarray(model.alpha, dtype=np.float64), (n,))
    blocks = [np.asarray(block, dtype=np.intp) for block in blocks]
    if not blocks:
        return []
    needed = np.unique(np.concatenate(blocks))
    unit = np.zeros((n, needed.size))
    unit[needed, np.arange(needed.size)] = 1.0
    inverse_columns = cho_solve((model.L_, True), unit, check_finite=False)
    position = np.full(n, -1, dtype=np.intp)
    position[needed] = np.arange(needed.size)
    result = []
    for block in blocks:
        inverse_block = inverse_columns[np.ix_(block, position[block])]
        covariance = np.linalg.inv(0.5 * (inverse_block + inverse_block.T))
        residual = covariance @ model.alpha_[block]
        result.append((residual, np.diag(covariance) - noise[block]))
    return result


def fit_variance_scale(
    e: np.ndarray, s2: np.ndarray, V: np.ndarray, prior_variance: float
) -> tuple[float, str, float | None, np.ndarray]:
    """The variance scale of one column from its calibration rows (see the module docstring).

    A row with ``s2 <= S2_FLOOR x prior_variance`` and ``V <= FLOORED_V_MULTIPLE x
    VARIANCE_FLOOR`` is dropped; every other row's ``s2`` is floored at 0. With fewer than
    :data:`CALIBRATION_MIN_ROWS` rows given, or none left, the scale is 1 (:data:`TOO_FEW_ROWS`).
    Otherwise ``f(lambda) = mean e^2 / (lambda s2 + V)``, decreasing in ``lambda``: the scale is
    :data:`LAMBDA_MIN` (:data:`LOWER`) when ``f(LAMBDA_MIN) <= 1``, :data:`LAMBDA_MAX`
    (:data:`UPPER`) when ``f(LAMBDA_MAX) >= 1``, else the root of ``f = 1`` (:data:`SOLVED`,
    bracketed in ``log lambda``).

    Args:
        e: The LORO residuals, output units, one per calibration run.
        s2: Their latent-plus-nugget variances, output units squared.
        V: Their counting variances, output units squared.
        prior_variance: The column's latent prior variance, output units squared.

    Returns:
        The scale, its flag, ``f(1)`` (None when no row is kept) and the mask of rows kept.
    """
    e, s2, V = (np.asarray(a, dtype=np.float64) for a in (e, s2, V))
    dropped = (s2 <= S2_FLOOR * prior_variance) & (V <= FLOORED_V_MULTIPLE * VARIANCE_FLOOR)
    kept = ~dropped
    e, s2, V = e[kept], np.maximum(s2[kept], 0.0), V[kept]

    def f(scale: float) -> float:
        return float(np.mean(e**2 / (scale * s2 + V)))

    f_at_1 = f(1.0) if e.size else None
    if kept.size < CALIBRATION_MIN_ROWS or not e.size:
        return 1.0, TOO_FEW_ROWS, f_at_1, kept
    if f(LAMBDA_MIN) <= 1.0:
        return LAMBDA_MIN, LOWER, f_at_1, kept
    if f(LAMBDA_MAX) >= 1.0:
        return LAMBDA_MAX, UPPER, f_at_1, kept
    root = brentq(
        lambda t: f(float(np.exp(t))) - 1.0,
        float(np.log(LAMBDA_MIN)),
        float(np.log(LAMBDA_MAX)),
        xtol=1e-12,
    )
    return float(np.exp(root)), SOLVED, f_at_1, kept


def _calibration_rows(data: TrainingData, calibrate_set: str) -> list[int]:
    """The calibration set's rows, one per run: each run's first row by row id in the set (row ids
    of one set share their prefix and differ in a zero-padded index, so a longer id is later)."""
    first: dict[str, int] = {}
    for index, run in enumerate(data.runs):
        if run.set != calibrate_set:
            continue
        held = first.get(run.key)
        order = (len(run.row_id), run.row_id)
        if held is None or order < (len(data.runs[held].row_id), data.runs[held].row_id):
            first[run.key] = index
    return sorted(first.values())


def calibrate_column(
    model: Any,
    data: TrainingData,
    index: int,
    y_sd: float,
    calibrate_set: str,
    rows: Sequence[int],
) -> VarianceCalibration:
    """The variance calibration of column ``index`` of ``data`` on its fitted regressor.

    Args:
        model: The column's fitted regressor (trained on the column's finite rows, in order).
        data: The training data.
        index: The column's index in ``data``.
        y_sd: The column's standardisation.
        calibrate_set: The calibration set's name.
        rows: The calibration rows (:func:`_calibration_rows`).
    """
    finite = np.flatnonzero(np.isfinite(data.Y[:, index]))
    calibration = [row for row in rows if np.isfinite(data.Y[row, index])]
    if len(calibration) < CALIBRATION_MIN_ROWS:
        return VarianceCalibration(
            1.0,
            TOO_FEW_ROWS,
            calibrate_set,
            len(calibration),
            (),
            (),
            None,
            f"{len(calibration)} calibration run(s) with a value, fewer than "
            f"{CALIBRATION_MIN_ROWS}; the scale stays 1",
        )
    position = np.full(data.Y.shape[0], -1, dtype=np.intp)
    position[finite] = np.arange(finite.size)
    members: dict[str, list[int]] = {}
    for row in finite:
        members.setdefault(data.runs[row].key, []).append(int(position[row]))
    blocks = [members[data.runs[row].key] for row in calibration]
    terms = leave_one_run_out(model, blocks)
    e = np.empty(len(calibration))
    s2 = np.empty(len(calibration))
    for k, (row, block, (residual, variance)) in enumerate(
        zip(calibration, blocks, terms, strict=True)
    ):
        at = block.index(int(position[row]))
        e[k] = y_sd * residual[at]
        s2[k] = y_sd**2 * variance[at]
    V = data.V[calibration, index]
    prior = float(model.kernel_.k1.k1.constant_value) * y_sd**2
    scale, flag, f_at_1, kept = fit_variance_scale(e, s2, V, prior)
    used = tuple(row for row, keep in zip(calibration, kept, strict=True) if keep)
    reason = None
    if flag == TOO_FEW_ROWS:
        reason = (
            f"every one of the {len(calibration)} calibration run(s) was dropped for want of a "
            "usable variance; the scale stays 1"
        )
    return VarianceCalibration(
        scale,
        flag,
        calibrate_set,
        len(calibration),
        used,
        tuple(row for row, keep in zip(calibration, kept, strict=True) if not keep),
        f_at_1,
        reason,
    )


@dataclass(frozen=True)
class ColumnModel:
    """One supported column's fitted Gaussian process.

    Attributes:
        column: The column.
        model: The fitted regressor (on standardised y).
        y_mean: The training mean subtracted.
        y_sd: The training standard deviation divided by.
        n_fit: The training rows it was fitted on.
        convergence_warnings: scikit-learn's ``ConvergenceWarning``s during the fit: an
            optimiser run that did not converge, or a fitted hyperparameter close to a bound (a
            length scale at its upper bound, an inert input, is benign; reported, not judged).
        calibration: The variance calibration, whose scale multiplies :meth:`latent`'s variance
            and :attr:`nugget`.
    """

    column: TargetColumn
    model: Any = field(repr=False, compare=False)
    y_mean: float
    y_sd: float
    n_fit: int
    convergence_warnings: int
    calibration: VarianceCalibration

    @property
    def scale(self) -> float:
        """The variance scale ``lambda_k`` (:attr:`calibration`'s)."""
        return self.calibration.scale

    @property
    def signal(self) -> Any:
        """The fitted latent kernel (the constant times the Matern), without the white noise.

        Its prior variance is the fitted one, not multiplied by the variance scale: it is read
        only to size a numerical jitter (:mod:`mimic_bench.sensitivity`), never as a reported
        variance, which goes through :meth:`latent` or :attr:`nugget`."""
        return self.model.kernel_.k1

    @property
    def raw_nugget(self) -> float:
        """The fitted white-noise variance in output units squared, unscaled (the record's
        ``nugget``)."""
        return float(self.model.kernel_.k2.noise_level) * self.y_sd**2

    @property
    def nugget(self) -> float:
        """The nugget variance in output units squared: the fitted one times the variance scale
        (the record's ``calibrated_nugget``)."""
        return self.scale * self.raw_nugget

    def hyperparameters(self) -> dict[str, Any]:
        """The fitted hyperparameters (standardised), with the log marginal likelihood."""
        kernel = self.model.kernel_
        return {
            "constant": float(kernel.k1.k1.constant_value),
            "length_scales": [float(x) for x in np.atleast_1d(kernel.k1.k2.length_scale)],
            "nugget_standardised": float(kernel.k2.noise_level),
            "log_marginal_likelihood": float(self.model.log_marginal_likelihood_value_),
            "convergence_warnings": self.convergence_warnings,
        }

    def latent(self, points: np.ndarray, *, covariance: bool) -> tuple[np.ndarray, np.ndarray]:
        """The latent posterior mean and variance (or covariance) in standardised units, the
        variance (or covariance) multiplied by the variance scale; the mean is the fit's."""
        model = self.model
        cross = self.signal(points, model.X_train_)
        mean = cross @ model.alpha_
        solved = solve_triangular(model.L_, cross.T, lower=True, check_finite=False)
        if covariance:
            prior = self.signal(points)
            result = prior - solved.T @ solved
            return mean, self.scale * (0.5 * (result + result.T))
        variance = self.signal.diag(points) - np.einsum("ij,ij->j", solved, solved)
        return mean, self.scale * np.maximum(variance, 0.0)


@dataclass(frozen=True)
class Prediction:
    """What :meth:`MultiEmulator.predict` returns, in output units.

    Attributes:
        columns: The columns predicted, in order.
        mean: The posterior mean, shape (points, columns).
        var_emu: The latent variance (without the nugget) times the column's variance scale, the
            same shape.
        nugget: The nugget variance per column, the fitted nugget times the column's variance
            scale, shape (columns,).
    """

    columns: tuple[TargetColumn, ...]
    mean: np.ndarray = field(repr=False)
    var_emu: np.ndarray = field(repr=False)
    nugget: np.ndarray = field(repr=False)


@dataclass(frozen=True)
class MultiEmulator:
    """A fitted multi-output emulator (see the module docstring).

    Attributes:
        inputs: The input names, in ``X``'s column order.
        columns: Every column of the training data.
        models: The supported columns' fitted models, in column order.
        unsupported: The unsupported columns with their reasons.
        floored: The variances floored per column (of :attr:`columns`).
        settings: The fit settings.
        training: The training identity, sets, run keys and exclusions (JSON-able).
        reducer_set_identity: The reducer-set identity of the training runs.
        workers: The processes it was fitted in (recorded beside the settings: a fit in several
            processes may round differently from one in one process, so two fits of the same data
            can have two ids).
        identity: The emulator id once saved or loaded, else None.
    """

    inputs: tuple[str, ...]
    columns: tuple[TargetColumn, ...]
    models: tuple[ColumnModel, ...] = field(repr=False)
    unsupported: tuple[Unsupported, ...]
    floored: tuple[int, ...]
    settings: FitSettings
    training: Mapping[str, Any] = field(repr=False)
    reducer_set_identity: str
    workers: int = 1
    identity: str | None = None

    @property
    def supported(self) -> tuple[tuple[str, str], ...]:
        """The supported columns' ``(statistic, label)``, in column order."""
        return tuple(column_id(model.column) for model in self.models)

    def model(self, column: tuple[str, str]) -> ColumnModel:
        """The fitted model of a supported column.

        Raises:
            EmulatorError: If the column is not supported.
        """
        for model in self.models:
            if column_id(model.column) == tuple(column):
                return model
        raise EmulatorError(f"column {tuple(column)} is not a supported column of the emulator")

    def full_inputs(
        self, points: Any, conditioned: Mapping[str, float] | None = None
    ) -> np.ndarray:
        """``points`` (one column per input not in ``conditioned``, in input order) with each
        conditioned input inserted at its value.

        Raises:
            EmulatorError: If a conditioned name is not an input, a value is not finite, or the
                points do not have one column per free input.
        """
        conditioned = dict(conditioned or {})
        unknown = sorted(set(conditioned) - set(self.inputs))
        if unknown:
            raise EmulatorError(f"conditioned input(s) {unknown} are not inputs {self.inputs}")
        free = [name for name in self.inputs if name not in conditioned]
        array = np.asarray(points, dtype=np.float64)
        if array.ndim != 2 or array.shape[1] != len(free):
            raise EmulatorError(
                f"points of shape {array.shape}: expected (n, {len(free)}), one column per free "
                f"input {free}"
            )
        values = [conditioned[name] for name in conditioned]
        if not (np.all(np.isfinite(array)) and np.all(np.isfinite(values))):
            raise EmulatorError("points and conditioned values must be finite")
        full = np.empty((array.shape[0], len(self.inputs)))
        free_index = 0
        for index, name in enumerate(self.inputs):
            if name in conditioned:
                full[:, index] = float(conditioned[name])
            else:
                full[:, index] = array[:, free_index]
                free_index += 1
        return full

    def predict(
        self,
        points: Any,
        conditioned: Mapping[str, float] | None = None,
        columns: Sequence[tuple[str, str]] | None = None,
    ) -> Prediction:
        """The mean, the latent variance ``var_emu`` and the nugget of each supported column (or
        of ``columns``) at ``points``, in output units, the variances multiplied by each column's
        variance scale (see the module docstring)."""
        full = self.full_inputs(points, conditioned)
        models = self.models if columns is None else tuple(self.model(c) for c in columns)
        mean = np.empty((full.shape[0], len(models)))
        var_emu = np.empty_like(mean)
        for index, model in enumerate(models):
            for start in range(0, full.shape[0], PREDICT_CHUNK):
                chunk = slice(start, start + PREDICT_CHUNK)
                latent_mean, latent_var = model.latent(full[chunk], covariance=False)
                mean[chunk, index] = model.y_mean + model.y_sd * latent_mean
                var_emu[chunk, index] = model.y_sd**2 * latent_var
        nugget = np.array([model.nugget for model in models])
        return Prediction(tuple(model.column for model in models), mean, var_emu, nugget)

    def latent_covariance(
        self,
        points: Any,
        column: tuple[str, str],
        conditioned: Mapping[str, float] | None = None,
    ) -> np.ndarray:
        """The joint posterior covariance of one column's latent function at ``points``, in
        output units squared (no white-noise term), symmetrised and multiplied by the column's
        variance scale; its diagonal is ``var_emu``."""
        model = self.model(column)
        _, covariance = model.latent(self.full_inputs(points, conditioned), covariance=True)
        return model.y_sd**2 * covariance


def _training_record(data: TrainingData) -> dict[str, Any]:
    """What an emulator records of its training data (JSON-able): ``options`` (the non-default
    :class:`~mimic_bench.training.TrainingOptions`) only when one is not default, and
    ``count_floored`` (each column whose values ``floor_empty`` floored, with how many) only when
    one was."""
    record = {
        "identity": data.identity,
        "sets": list(data.sets),
        "runs": [{"key": r.key, "set": r.set, "row_id": r.row_id} for r in data.runs],
        "keys": list(data.keys),
        "excluded": [
            {"set": e.set, "row_id": e.row_id, "keys": list(e.keys), "reason": e.reason}
            for e in data.excluded
        ],
        "code": dict(data.code),
    }
    if data.options.non_default():
        record["options"] = data.options.non_default()
    # count_floored is empty for data not read by training_data: nothing was floored.
    floored = [
        {"statistic": column.statistic, "label": column.label, "count": count}
        for column, count in zip(data.columns, data.count_floored, strict=False)
        if count
    ]
    if floored:
        record["count_floored"] = floored
    return record


def check_calibrate_set(data: TrainingData, calibrate_set: str | None) -> str:
    """The calibration set's name: ``calibrate_set``, or the newest training set when None.

    Raises:
        EmulatorError: If ``calibrate_set`` is not one of the training sets.
    """
    if calibrate_set is None:
        return data.sets[-1]
    if calibrate_set not in data.sets:
        raise EmulatorError(
            f"--calibrate-set {calibrate_set!r} is not one of the training sets "
            f"{list(data.sets)}; name one of them (the default is the last, {data.sets[-1]!r})"
        )
    return calibrate_set


def fit_emulator(
    data: TrainingData,
    settings: FitSettings,
    workers: int = 1,
    report: Callable[[str], None] | None = None,
    calibrate_set: str | None = None,
) -> MultiEmulator:
    """Fit one Gaussian process per supported column of ``data``, then each column's variance
    scale on the calibration set (see the module docstring).

    Args:
        data: The training data (:func:`mimic_bench.training.training_data`).
        settings: The fit settings.
        workers: Processes to fit columns in at once; 1 fits in this process.
        report: Where each column's fit time goes, or None.
        calibrate_set: The training set whose runs fit the variance scales; None for the newest
            (``data.sets[-1]``).

    Raises:
        EmulatorError: If ``workers`` is not a positive integer, ``calibrate_set`` is not one of
            the training sets, or no column is supported.
    """
    if isinstance(workers, bool) or not isinstance(workers, int) or workers < 1:
        raise EmulatorError(f"workers must be a positive integer, found {workers!r}")
    calibrate_set = check_calibrate_set(data, calibrate_set)
    if data.runs and len(data.runs) != data.X.shape[0]:
        raise EmulatorError(
            f"training data of {data.X.shape[0]} rows records {len(data.runs)} runs"
        )
    indices = [index for index, supported in enumerate(data.supported) if supported]
    if not indices:
        raise EmulatorError(
            f"no column of the training data is supported ({len(data.unsupported)} unsupported)"
        )
    tasks = []
    for index in indices:
        rows = np.isfinite(data.Y[:, index])
        tasks.append((data.X[rows], data.Y[rows, index], data.V[rows, index], settings))
    if workers == 1 or len(tasks) == 1:
        fits = [_fit_task(task) for task in tasks]
    else:
        # A spawn-context Pool, not ProcessPoolExecutor: the executor probes
        # sysconf(SC_SEM_NSEMS_MAX), which some sandboxes deny, and spawn avoids forking a
        # process that holds threads. Each worker's BLAS and OpenMP threads are limited to its
        # share of the cores (threadpoolctl, a dependency of scikit-learn).
        processes = min(workers, len(tasks))
        threads = max(1, (os.cpu_count() or 1) // workers)
        context = multiprocessing.get_context("spawn")
        with context.Pool(processes, initializer=_limit_threads, initargs=(threads,)) as pool:
            fits = pool.map(_fit_task, tasks, chunksize=1)
    models = []
    rows = _calibration_rows(data, calibrate_set)
    for index, fit in zip(indices, fits, strict=True):
        column = data.columns[index]
        if report is not None:
            report(
                f"  fitted {column.statistic} {column.label} on {fit.n_fit} runs in "
                f"{fit.seconds:.1f} s"
            )
        calibration = calibrate_column(fit.model, data, index, fit.y_sd, calibrate_set, rows)
        models.append(
            ColumnModel(
                column,
                fit.model,
                fit.y_mean,
                fit.y_sd,
                fit.n_fit,
                fit.convergence_warnings,
                calibration,
            )
        )
    return MultiEmulator(
        inputs=tuple(data.inputs),
        columns=tuple(data.columns),
        models=tuple(models),
        unsupported=tuple(data.unsupported),
        floored=tuple(data.floored),
        settings=settings,
        training=_training_record(data),
        reducer_set_identity=data.reducer_set_identity,
        workers=workers,
    )


def _column_json(column: TargetColumn) -> dict[str, Any]:
    return {
        "label": column.label,
        "statistic": column.statistic,
        "group": column.group,
        "centre": column.centre,
        "snapshot": column.snapshot,
    }


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _document(emulator: MultiEmulator, files: Sequence[tuple[str, str]]) -> dict[str, Any]:
    """``emulator.json``'s content, given each model's file name and SHA-256."""
    models = []
    for model, (name, digest) in zip(emulator.models, files, strict=True):
        models.append(
            {
                "statistic": model.column.statistic,
                "label": model.column.label,
                "file": name,
                "sha256": digest,
                "n_fit": model.n_fit,
                "y_mean": model.y_mean,
                "y_sd": model.y_sd,
                "nugget": model.raw_nugget,
                "calibrated_nugget": model.nugget,
                "calibration": model.calibration.as_json(),
                "hyperparameters": model.hyperparameters(),
            }
        )
    return {
        "format_version": FORMAT_VERSION,
        "libraries": library_versions(),
        "inputs": list(emulator.inputs),
        "columns": [_column_json(column) for column in emulator.columns],
        "supported": [list(name) for name in emulator.supported],
        "unsupported": [
            {
                "statistic": entry.column.statistic,
                "label": entry.column.label,
                "reason": entry.reason,
                "finite_fraction": entry.finite_fraction,
            }
            for entry in emulator.unsupported
        ],
        "floored": list(emulator.floored),
        "models": models,
        "settings": {**emulator.settings.as_json(), "workers": emulator.workers},
        "training": dict(emulator.training),
        "reducer_set_identity": emulator.reducer_set_identity,
    }


def _json_bytes(document: Mapping[str, Any]) -> bytes:
    return (json.dumps(document, indent=2, sort_keys=True, allow_nan=False) + "\n").encode()


def save_emulator(
    emulator: MultiEmulator, store: Path, report: Callable[[str], None] | None = None
) -> str:
    """Write ``emulator`` to ``<store>/emulators/<id>/`` and return its id (the caller holds the
    store lock).

    The files are written to a hidden temporary directory (``.tmp-<pid>-<random>``), which is then
    renamed to the id, so a visible emulator directory always holds its :data:`ENVIRONMENT_JSON`
    sidecar. An emulator already stored under the same id (the same fit, byte for byte) is kept,
    after :func:`load_emulator` verifies it, and the new copy (its sidecar too) discarded, so the
    first fit's environment record stands. A save killed before its rename (SIGKILL, a crash)
    leaves its temporary directory behind; since the caller holds the store lock, no other save is
    running, so each leftover ``.tmp-*`` directory found is reported through ``report`` (the path,
    and that it may be removed by hand) and never deleted by the instrument.

    Raises:
        EmulatorError: If an emulator stored under the same id fails verification.
    """
    directory = Path(store) / EMULATORS
    directory.mkdir(parents=True, exist_ok=True)
    if report is not None:
        for leftover in sorted(directory.glob(".tmp-*")):
            report(
                f"leftover temporary directory {leftover} from an interrupted save (not removed; "
                "no save is running while the store is locked, so it may be removed by hand)"
            )
    temporary = directory / f".tmp-{os.getpid()}-{uuid.uuid4().hex}"
    temporary.mkdir()
    try:
        files = []
        for number, model in enumerate(emulator.models):
            buffer = io.BytesIO()
            joblib.dump(model.model, buffer)
            data = buffer.getvalue()
            name = f"model-{number:04d}.joblib"
            (temporary / name).write_bytes(data)
            files.append((name, _sha256(data)))
        text = _json_bytes(_document(emulator, files))
        (temporary / EMULATOR_JSON).write_bytes(text)
        # Provenance beside the record, not in it, so the id does not depend on the machine.
        (temporary / ENVIRONMENT_JSON).write_bytes(_json_bytes(environment()))
        identity = _sha256(text)
        target = directory / identity
        if target.exists():
            load_emulator(store, identity)
            return identity
        os.replace(temporary, target)
        return identity
    finally:
        if temporary.exists():
            shutil.rmtree(temporary)


def _file_sha256(path: Path) -> str:
    """The SHA-256 of a file, read in :data:`HASH_CHUNK_BYTES` chunks."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(HASH_CHUNK_BYTES), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_emulator(store: Path, identity: str) -> MultiEmulator:
    """Load and verify the emulator ``<store>/emulators/<identity>/`` (see the module docstring).

    Raises:
        EmulatorError: If ``identity`` is not a SHA-256, no such emulator is stored, the SHA-256 of
            its ``emulator.json`` differs from the id or the directory's name, the installed
            scikit-learn or joblib differ from the recorded versions, a model file's name or
            SHA-256 differs from the recorded one (before anything is unpickled, or as it is read
            to be unpickled), or a model is not a fitted regressor.
    """
    if not isinstance(identity, str) or EMULATOR_ID.fullmatch(identity) is None:
        raise EmulatorError(f"emulator id {identity!r} is not a lower-case SHA-256")
    parent = Path(store) / EMULATORS
    directory = parent / identity
    if not directory.is_dir() or identity not in os.listdir(parent):
        raise EmulatorError(f"{directory}: no emulator {identity} is stored")
    path = directory / EMULATOR_JSON
    try:
        text = path.read_bytes()
    except OSError as exc:
        raise EmulatorError(f"{path}: unreadable ({exc.strerror})") from exc
    digest = _sha256(text)
    if digest != identity or digest != directory.name:
        raise EmulatorError(
            f"{path}: its SHA-256 is {digest}, not the emulator id {identity} and directory "
            f"{directory.name}; the emulator's record has been altered, so it is refused"
        )
    try:
        document = json.loads(text)
    except ValueError as exc:
        raise EmulatorError(f"{path}: not an emulator record ({exc})") from exc
    version = document.get("format_version") if isinstance(document, dict) else None
    if version != FORMAT_VERSION:
        raise EmulatorError(
            f"{path}: record format version {version!r}, but this instrument reads version "
            f"{FORMAT_VERSION}, so it is refused (refit the emulator with this instrument)"
        )
    try:
        recorded = dict(document["libraries"])
        entries = list(document["models"])
    except (KeyError, TypeError, ValueError) as exc:
        raise EmulatorError(f"{path}: not an emulator record ({exc})") from exc
    installed = library_versions()
    if recorded != installed:
        raise EmulatorError(
            f"{path}: saved with {recorded}, but {installed} is installed; a pickled model is "
            "only loaded by the library versions that wrote it, so it is refused"
        )
    files = []
    for entry in entries:
        name = entry.get("file") if isinstance(entry, dict) else None
        if not isinstance(name, str) or MODEL_FILE.fullmatch(name) is None:
            raise EmulatorError(f"{path}: model file name {name!r} is not allowed")
        model_path = directory / name
        try:
            found = _file_sha256(model_path)
        except OSError as exc:
            raise EmulatorError(f"{model_path}: unreadable ({exc.strerror})") from exc
        if found != entry.get("sha256"):
            raise EmulatorError(
                f"{model_path}: its SHA-256 is {found}, the record says {entry.get('sha256')}; "
                "the model file has been altered, so it is refused"
            )
        files.append(model_path)
    return _from_document(document, files, identity, path)


def _unpickle(model_path: Path, sha256: str) -> Any:
    """Read one verified model file, check its bytes' SHA-256 again and unpickle them; the bytes
    are released when this returns."""
    try:
        data = model_path.read_bytes()
    except OSError as exc:
        raise EmulatorError(f"{model_path}: unreadable ({exc.strerror})") from exc
    if _sha256(data) != sha256:
        raise EmulatorError(
            f"{model_path}: changed after it was verified (its SHA-256 is now {_sha256(data)}), "
            "so it is refused"
        )
    return joblib.load(io.BytesIO(data))


def _from_document(
    document: Mapping[str, Any], files: Sequence[Path], identity: str, path: Path
) -> MultiEmulator:
    """Rebuild an emulator from its verified record, unpickling its model files one at a time."""
    try:
        columns = tuple(TargetColumn(**entry) for entry in document["columns"])
        by_id = {column_id(column): column for column in columns}
        models = []
        for entry, model_path in zip(document["models"], files, strict=True):
            model = _unpickle(model_path, entry["sha256"])
            if not isinstance(model, GaussianProcessRegressor) or not hasattr(model, "L_"):
                raise EmulatorError(f"{path}: {entry['file']} is not a fitted regressor")
            models.append(
                ColumnModel(
                    by_id[(entry["statistic"], entry["label"])],
                    model,
                    float(entry["y_mean"]),
                    float(entry["y_sd"]),
                    int(entry["n_fit"]),
                    int(entry["hyperparameters"]["convergence_warnings"]),
                    VarianceCalibration.from_json(entry["calibration"]),
                )
            )
        unsupported = tuple(
            Unsupported(by_id[(e["statistic"], e["label"])], e["reason"], e["finite_fraction"])
            for e in document["unsupported"]
        )
        settings = {
            name: tuple(value) if isinstance(value, list) else value
            for name, value in document["settings"].items()
        }
        workers = settings.pop("workers")
        return MultiEmulator(
            inputs=tuple(document["inputs"]),
            columns=columns,
            models=tuple(models),
            unsupported=unsupported,
            floored=tuple(document["floored"]),
            settings=FitSettings(**settings),
            training=document["training"],
            reducer_set_identity=document["reducer_set_identity"],
            workers=int(workers),
            identity=identity,
        )
    except EmulatorError:
        raise
    except (KeyError, TypeError, ValueError) as exc:
        raise EmulatorError(f"{path}: not an emulator record ({exc!r})") from exc


class _Interrupted(Exception):
    """SIGINT or SIGTERM while ``emulate`` waits for the store lock."""


def _lock_holder(store: Path) -> str:
    """The text of the store's lock file on one line (host, PID, start time), or why not."""
    try:
        return Path(store, LOCK_NAME).read_text().strip().replace("\n", ", ")
    except OSError as exc:
        return f"lock file unreadable: {exc.strerror}"


def save_when_unlocked(
    emulator: MultiEmulator, store: Path, report: Callable[[str], None]
) -> tuple[str, str | None]:
    """Save ``emulator`` while holding the store lock, waiting for the lock while another command
    holds it (see the module docstring).

    Returns:
        The emulator id, and the name of a SIGINT or SIGTERM that arrived while it held the lock
        and saved (the save finished; the caller reports it), or None.

    Raises:
        _Interrupted: If SIGINT or SIGTERM arrives while waiting (the emulator is not saved).
    """
    state = {"waiting": False, "signal": None}

    def interrupt(signum: int, frame: Any) -> None:
        state["signal"] = signal.Signals(signum).name
        if state["waiting"]:
            raise _Interrupted(state["signal"])

    previous: dict[int, Any] = {}
    if threading.current_thread() is threading.main_thread():
        for signum in (signal.SIGINT, signal.SIGTERM):
            previous[signum] = signal.signal(signum, interrupt)
    try:
        reported_at = None
        while True:
            try:
                lock = StoreLock(store).__enter__()
            except StoreLockedError:
                now = time.monotonic()
                if reported_at is None or now - reported_at >= LOCK_REPORT_S:
                    report(
                        f"waiting for the store lock {Path(store) / LOCK_NAME} "
                        f"({_lock_holder(store)}) to save the fitted emulator; polling every "
                        f"{LOCK_POLL_S:g} s. If that process is gone (a crash or SIGKILL leaves a "
                        "stale lock, which the instrument never removes), remove the lock by hand"
                    )
                    reported_at = now
                state["waiting"] = True
                try:
                    if state["signal"] is not None:
                        raise _Interrupted(state["signal"])
                    _sleep(LOCK_POLL_S)
                finally:
                    state["waiting"] = False
                continue
            try:
                identity = save_emulator(emulator, store, report)
            finally:
                lock.__exit__(None, None, None)
            return identity, state["signal"]
    finally:
        for signum, handler in previous.items():
            signal.signal(signum, handler)


def emulate_command(
    spec_path: Path,
    repo_root: Path,
    sets: Sequence[str],
    *,
    restarts: int = 1,
    seed: int = 0,
    workers: int = 1,
    calibrate_set: str | None = None,
    min_finite_fraction: float = MIN_FINITE_FRACTION,
    floor_empty: bool = False,
    report: Callable[[str], None] = print,
) -> int:
    """Run ``emulate``: read the training data under the store lock, fit with it released, save
    under the lock (waiting for it if another command took it during the fit), and print the id,
    the supported and unsupported columns and, per statistic, the variance scales' median, range
    and flag counts. ``calibrate_set`` names the training set the scales are fitted on (None: the
    last of ``sets``); one that is not among ``sets`` is refused once the training data is read,
    before any column is fitted. ``min_finite_fraction`` is the fraction of the training rows in
    which a column must be finite to be supported (:class:`~mimic_bench.training.TrainingOptions`);
    a value other than the default is part of the training identity and is recorded, as is
    ``floor_empty`` set (empty bins trained as count-floored upper bounds). It prints, for each
    column finite in fewer than all the training rows, its finite fraction before flooring and the
    minimum and median count of objects behind it over the rows, and with ``floor_empty`` the rule
    and each column it floored.

    Returns:
        0 when the emulator is fitted and saved; 2 when SIGINT or SIGTERM ends the wait for the
        lock (the fitted emulator is not saved) or arrives during the save (which finishes; the
        emulator is saved).

    Raises:
        CalibrationSpecError, MetadataError, ExtensionError: If the spec is refused.
        SobolDesignError, TrainingError: If a set or the training data is refused, or
            ``min_finite_fraction`` is not a number in (0, 1].
        EmulatorError: If the settings are refused, ``calibrate_set`` is not a training set or
            no column is supported.
        StoreLockedError: If the store is locked when the training data is read.
    """
    settings = FitSettings(restarts=restarts, seed=seed)
    options = TrainingOptions(min_finite_fraction=min_finite_fraction, floor_empty=floor_empty)
    if isinstance(workers, bool) or not isinstance(workers, int) or workers < 1:
        raise EmulatorError(f"--workers: must be a positive integer, found {workers!r}")
    spec = load_calibration_spec(Path(spec_path), Path(repo_root))
    store = spec.store
    if not store.is_dir():
        raise TrainingError(f"{store}: the spec's run store does not exist")
    with StoreLock(store):
        data = training_data(spec, store, sets, options=options, read_counts=True)
    calibrate_set = check_calibrate_set(data, calibrate_set)
    report(
        f"training: sets {list(data.sets)}, {len(data.runs)} rows from {len(data.keys)} runs, "
        f"{len(data.excluded)} rows excluded, {len(data.inputs)} inputs, "
        f"{len(data.columns)} columns, reducer set {data.reducer_set_identity[:12]}, "
        f"training identity {data.identity[:12]}, minimum finite fraction "
        f"{options.min_finite_fraction}"
    )
    for entry in data.excluded:
        report(f"  excluded {entry.set} {entry.row_id}: {entry.reason}")
    for column, count in zip(data.columns, data.floored, strict=True):
        if count:
            report(f"  {column.statistic} {column.label}: {count} variance(s) floored")
    if options.floor_empty:
        report(
            "empty bins trained as count-floored upper bounds: log10(1 / (volume x width)), the "
            "variance of one object"
        )
        for column, count in zip(data.columns, data.count_floored, strict=True):
            if count:
                report(f"  {column.statistic} {column.label}: {count} empty value(s) floored")
    sparse = [
        (column, counts)
        for column, counts in zip(data.columns, data.counts, strict=True)
        if counts[0] < 1
    ]
    if sparse:
        report(f"columns finite in fewer than all training rows, before flooring ({len(sparse)}):")
    rows = len(data.runs)
    for column, (fraction, minimum, median) in sparse:
        counted = (
            "no count recorded"
            if math.isnan(minimum)
            else f"count minimum {minimum:g}, median {median:g}"
        )
        # The rows beside the rounded fraction, so a column missing one value never reads as 1.
        report(
            f"  {column.statistic} {column.label}: finite fraction {fraction:.3g} "
            f"({round(fraction * rows)} of {rows} rows); {counted}"
        )
    start = time.perf_counter()
    emulator = fit_emulator(data, settings, workers, report, calibrate_set)
    seconds = time.perf_counter() - start
    try:
        identity, late_signal = save_when_unlocked(emulator, store, report)
    except _Interrupted as exc:
        print(
            f"error: interrupted ({exc}) while waiting for the store lock; the fitted emulator "
            "was not saved",
            file=sys.stderr,
        )
        return EXIT_ERROR
    report(f"emulator {identity} ({len(emulator.models)} columns fitted in {seconds:.1f} s)")
    if late_signal is not None:
        print(
            f"error: interrupted ({late_signal}) while saving; the save finished and emulator "
            f"{identity} was saved",
            file=sys.stderr,
        )
        return EXIT_ERROR
    report(f"supported columns ({len(emulator.models)}):")
    for model in emulator.models:
        report(f"  {model.column.statistic} {model.column.label}")
    report(f"unsupported columns ({len(emulator.unsupported)}):")
    for entry in emulator.unsupported:
        report(
            f"  {entry.column.statistic} {entry.column.label}: {entry.reason} "
            f"(finite in {entry.finite_fraction:.3f} of the training rows)"
        )
    report_variance_scales(emulator, calibrate_set, report)
    return EXIT_OK


def report_variance_scales(
    emulator: MultiEmulator, calibrate_set: str, report: Callable[[str], None]
) -> None:
    """Report, per statistic, the median and range of its columns' variance scales and the count
    of each calibration flag."""
    report(
        f"variance scales (fitted on set {calibrate_set!r}; they multiply the latent and nugget "
        "variances):"
    )
    by_statistic: dict[str, list[ColumnModel]] = {}
    for model in emulator.models:
        by_statistic.setdefault(model.column.statistic, []).append(model)
    for statistic, models in by_statistic.items():
        scales = np.array([model.scale for model in models])
        counts = ", ".join(
            f"{flag} {sum(model.calibration.flag == flag for model in models)}"
            for flag in CALIBRATION_FLAGS
        )
        report(
            f"  {statistic}: median {np.median(scales):.4g}, range [{scales.min():.4g}, "
            f"{scales.max():.4g}] over {len(models)} column(s); {counts}"
        )
