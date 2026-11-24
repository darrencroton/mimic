"""The statistic reducers: pure functions from galaxy arrays to the numbers a run is reduced to.

Each function takes arrays and returns arrays; none reads a file. :mod:`mimic_bench.reduction`
reads a run's output, converts its units and calls these.

Units. Every value these functions take and return is h-free:

* model masses are in Msun, binned as log10(Msun) (:data:`LOG_MASS_UNITS`);
* star-formation rates are in Msun/yr;
* volumes are comoving Mpc^3 (:data:`VOLUME_UNITS`): a spec's volume in (Mpc/h)^3 divided by
  h^3 at the simulation's ``hubble_h`` (:func:`physical_volume`). The volume is comoving, so no
  (1+z)^3 factor is ever applied;
* a mass function is therefore in comoving Mpc^-3 dex^-1 (:data:`MASS_FUNCTION_UNITS`), a mass
  density in Msun Mpc^-3 and a rate density in Msun yr^-1 Mpc^-3 (:data:`DENSITY_UNITS`).

An observation is brought to the same units by the conversion its spec declares (a number density
per (Mpc/h)^3 times h^3 is per comoving Mpc^3); a ``none`` conversion's note says what is not
converted. The reductions store these unit texts beside their arrays.

Galaxy selection, the same for every kind: every galaxy of the snapshot is passed in, central,
satellite and orphan alike. :func:`mass_function` counts the galaxies with a positive mass and
reports how many had zero mass; :func:`density` sums every galaxy's value, zeros included, and
:func:`sums` gives that raw sum with the sum of the squares (the Poisson variance of a sum of
galaxy contributions, free of the volume);
:func:`binned_median` uses the galaxies with both properties positive (a zero becomes NaN through
:func:`log10_or_nan`), gives the median and the 16th and 84th percentiles of log y of exactly that
set per bin, and reports how many it dropped, per bin of x when x is positive and in one total
when it is not. A negative or non-finite value is refused by every kind
(:class:`ReductionError`).

Bins are ``[e_i, e_{i+1})``, the last closed on the right, as ``mimic_observations.binned_median``
bins; a value outside ``[e_0, e_n]`` is in no bin.

Usage:
    volume = physical_volume(spec_volume_h, hubble_h)
    counts, phi, n_zero = mass_function(masses_msun, model_edges, volume)
    result = binned_median(log10_or_nan(x), log10_or_nan(y), model_edges, min_count=5)
    rho = density(rates_msun_per_yr, volume)
    total, total_sq = sums(rates_msun_per_yr)
"""

from __future__ import annotations

from typing import NamedTuple

import numpy as np
from mimic_bench.calibration_spec import _observations

LOG_MASS_UNITS = "log10(Msun)"
"""The units of a binned model mass: log10 of h-free solar masses."""

VOLUME_UNITS = "Mpc^3 (comoving, h-free)"
"""The units of every volume the reducers divide by."""

MASS_FUNCTION_UNITS = "Mpc^-3 dex^-1 (comoving, h-free)"
"""The units of a mass function's ``phi``."""

DENSITY_UNITS = {
    "Msun": "Msun Mpc^-3 (comoving, h-free)",
    "Msun/yr": "Msun yr^-1 Mpc^-3 (comoving, h-free)",
}
"""The units of a density, by the h-free units of the summed quantity."""

MEDIAN_N_BOOT = 2
"""The bootstrap size passed to ``mimic_observations.binned_median``: its minimum, since the
model side ignores the scatter."""

MEDIAN_SEED = 0
"""The fixed seed passed to ``mimic_observations.binned_median``."""


class ReductionError(ValueError):
    """Galaxy values or a run output that cannot be reduced as the statistic declares."""


PERCENTILES = (16.0, 84.0)
"""The percentiles of log y :func:`binned_median` gives beside the median: the bounds of the
central 68% of a bin's values, the scatter a noise model reads."""


class MedianResult(NamedTuple):
    """A binned median, its scatter and the galaxies it dropped.

    Attributes:
        median: The median of y per bin (NaN where ``count < min_count``).
        count: The galaxies per bin with both properties positive.
        dropped: Per bin of x, the galaxies with x positive and y zero.
        dropped_no_x: The galaxies with x zero (whatever their y), in no bin.
        p16: The 16th percentile of y per bin, of the same values as the median and in the same
            space (NaN where ``count < min_count``).
        p84: The 84th percentile of y per bin, likewise.
    """

    median: np.ndarray
    count: np.ndarray
    dropped: np.ndarray
    dropped_no_x: int
    p16: np.ndarray
    p84: np.ndarray


def _checked(values: np.ndarray, what: str) -> np.ndarray:
    """Return ``values`` as float64, refusing a negative or non-finite entry."""
    array = np.asarray(values, dtype=np.float64)
    if array.ndim != 1:
        raise ReductionError(f"{what}: expected a one-dimensional array, got shape {array.shape}")
    bad = int(np.count_nonzero(~np.isfinite(array)))
    if bad:
        raise ReductionError(f"{what}: {bad} value(s) are not finite")
    negative = int(np.count_nonzero(array < 0))
    if negative:
        raise ReductionError(f"{what}: {negative} value(s) are negative")
    return array


def _checked_edges(edges: np.ndarray) -> np.ndarray:
    """Return bin edges as float64, refusing fewer than two, non-finite or non-increasing ones."""
    array = np.asarray(edges, dtype=np.float64)
    if array.ndim != 1 or array.size < 2:
        raise ReductionError("bin edges must be one-dimensional with at least 2 entries")
    if not np.all(np.isfinite(array)) or not np.all(np.diff(array) > 0):
        raise ReductionError("bin edges must be finite and strictly increasing")
    return array


def _checked_volume(volume_phys: float) -> float:
    """Return a volume as a float, refusing one that is not finite and positive."""
    volume = float(volume_phys)
    if not (np.isfinite(volume) and volume > 0):
        raise ReductionError(f"volume must be finite and positive, got {volume_phys!r}")
    return volume


def _bin_index(values: np.ndarray, edges: np.ndarray) -> np.ndarray:
    """The bin of each value (``[e_i, e_{i+1})``, the last closed), or -1 when outside them all."""
    index = np.searchsorted(edges, values, side="right") - 1
    index[values == edges[-1]] = edges.size - 2
    index[~np.isfinite(values) | (values < edges[0]) | (values > edges[-1])] = -1
    return index


def physical_volume(volume_h: float, hubble_h: float) -> float:
    """Convert a comoving volume in (Mpc/h)^3 to h-free comoving Mpc^3: ``volume_h / h^3``."""
    volume = _checked_volume(volume_h)
    h = float(hubble_h)
    if not (np.isfinite(h) and h > 0):
        raise ReductionError(f"hubble_h must be finite and positive, got {hubble_h!r}")
    return volume / h**3


def log10_or_nan(values: np.ndarray) -> np.ndarray:
    """log10 of each value, NaN for a zero; a negative or non-finite value is refused.

    Raises:
        ReductionError: If a value is negative or not finite.
    """
    array = _checked(values, "log10_or_nan")
    result = np.full(array.shape, np.nan)
    positive = array > 0
    result[positive] = np.log10(array[positive])
    return result


def mass_function(
    mass: np.ndarray, edges_log: np.ndarray, volume_phys: float
) -> tuple[np.ndarray, np.ndarray, int]:
    """Count galaxies per bin of log10 mass and divide by volume and bin width.

    Args:
        mass: Linear h-free masses (Msun) of every galaxy of the snapshot.
        edges_log: Bin edges in log10(Msun), strictly increasing.
        volume_phys: The comoving h-free volume (Mpc^3).

    Returns:
        ``(counts, phi, n_zero)``: galaxies with positive mass per bin; ``counts / (volume_phys
        x bin width)`` in Mpc^-3 dex^-1; and the number of galaxies with zero mass, excluded.

    Raises:
        ReductionError: For a negative or non-finite mass, bad edges or a bad volume.
    """
    masses = _checked(mass, "mass_function: mass")
    edges = _checked_edges(edges_log)
    volume = _checked_volume(volume_phys)
    positive = masses > 0
    n_zero = int(masses.size - np.count_nonzero(positive))
    index = _bin_index(np.log10(masses[positive]), edges)
    counts = np.bincount(index[index >= 0], minlength=edges.size - 1).astype(np.int64)
    phi = counts / (volume * np.diff(edges))
    return counts, phi, n_zero


def binned_median(
    log_x: np.ndarray, log_y: np.ndarray, edges: np.ndarray, min_count: int
) -> MedianResult:
    """The median of log y in bins of log x, through ``mimic_observations.binned_median``, with
    the 16th and 84th percentiles of log y.

    The arrays are :func:`log10_or_nan` of h-free values, so NaN marks a zero. The observations
    reader drops each pair with a NaN; this function counts what it drops: per bin of x when x is
    valid (y zero), and in one total when x is NaN (x zero). A drop whose x is outside the edges
    is in no bin, as a kept galaxy there would be. The reader is called with its minimum
    ``n_boot`` of :data:`MEDIAN_N_BOOT` and the fixed :data:`MEDIAN_SEED`; its scatter is ignored.

    The reader gives no percentiles, so they are computed here (``numpy.percentile``, its default
    linear interpolation, at :data:`PERCENTILES`) on exactly the per-bin set the median uses: the
    pairs with neither value NaN, binned as the reader bins (``[e_i, e_{i+1})``, the last closed),
    and NaN where the bin's count is below ``min_count``. Each bin's set is checked to hold the
    reader's count, so the two can never describe different galaxies.

    Args:
        log_x: log10 of the binned property per galaxy (NaN where it is zero).
        log_y: log10 of the property whose median is taken (NaN where it is zero).
        edges: Bin edges in log x, strictly increasing.
        min_count: The fewest galaxies a bin needs for a median (NaN below it).

    Returns:
        The :class:`MedianResult`.

    Raises:
        ReductionError: For an infinite value (a zero not passed through :func:`log10_or_nan`),
            arrays of different shapes, bad edges or a bad ``min_count``; or, as an internal
            fault, a bin whose percentile set does not hold the reader's count.
    """
    x = np.asarray(log_x, dtype=np.float64)
    y = np.asarray(log_y, dtype=np.float64)
    if x.ndim != 1 or x.shape != y.shape:
        raise ReductionError("binned_median: x and y must be one-dimensional and of one length")
    infinite = int(np.count_nonzero(np.isinf(x) | np.isinf(y)))
    if infinite:
        raise ReductionError(
            f"binned_median: {infinite} value(s) are infinite (a zero must reach the median as "
            "NaN, through log10_or_nan)"
        )
    bins = _checked_edges(edges)
    try:
        _, median, _, count = _observations().binned_median(
            x, y, bins, min_count, MEDIAN_N_BOOT, MEDIAN_SEED
        )
    except ValueError as exc:
        raise ReductionError(f"binned_median: {exc}") from exc
    p16, p84 = _percentiles(x, y, bins, count, min_count)
    no_x = np.isnan(x)
    y_dropped = ~no_x & np.isnan(y)
    index = _bin_index(x[y_dropped], bins)
    dropped = np.bincount(index[index >= 0], minlength=bins.size - 1).astype(np.int64)
    return MedianResult(median, count, dropped, int(np.count_nonzero(no_x)), p16, p84)


def _percentiles(
    x: np.ndarray, y: np.ndarray, bins: np.ndarray, count: np.ndarray, min_count: int
) -> tuple[np.ndarray, np.ndarray]:
    """The :data:`PERCENTILES` of y per bin over the pairs with neither value NaN (NaN below
    ``min_count``), each bin's set checked against the reader's ``count``."""
    kept = ~(np.isnan(x) | np.isnan(y))
    index = _bin_index(x[kept], bins)
    values = y[kept]
    low = np.full(bins.size - 1, np.nan)
    high = np.full(bins.size - 1, np.nan)
    for i in range(bins.size - 1):
        in_bin = values[index == i]
        if in_bin.size != int(count[i]):
            raise ReductionError(
                f"binned_median: bin {i} holds {in_bin.size} pairs for its percentiles but "
                f"{int(count[i])} for its median (an internal fault)"
            )
        if in_bin.size >= min_count:
            low[i], high[i] = np.percentile(in_bin, PERCENTILES)
    return low, high


def density(values: np.ndarray, volume_phys: float) -> float:
    """The sum of every galaxy's value, zeros included, over the comoving h-free volume.

    Args:
        values: Linear h-free values (Msun or Msun/yr) of every galaxy of the snapshot.
        volume_phys: The comoving h-free volume (Mpc^3).

    Returns:
        ``sum(values) / volume_phys``.

    Raises:
        ReductionError: For a negative or non-finite value or a bad volume.
    """
    array = _checked(values, "density: values")
    return float(np.sum(array) / _checked_volume(volume_phys))


def sums(values: np.ndarray) -> tuple[float, float]:
    """The sum of every galaxy's value, zeros included, and the sum of their squares.

    Both are h-free and free of the volume: ``sum(x_i)`` in the values' units (Msun or Msun/yr)
    and ``sum(x_i^2)`` in those units squared. Their ratio ``sum(x_i^2) / sum(x_i)^2`` is the
    relative Poisson variance of the sum of galaxy contributions, which the volume cancels from.

    Args:
        values: Linear h-free values of every galaxy of the snapshot.

    Returns:
        ``(sum(values), sum(values**2))``, both 0.0 for no galaxies.

    Raises:
        ReductionError: For a negative or non-finite value.
    """
    array = _checked(values, "sums: values")
    return float(np.sum(array)), float(np.sum(array * array))
