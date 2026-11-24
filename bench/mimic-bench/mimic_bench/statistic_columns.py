"""The built-in column transforms: a run's stored reduction as training values and noise variances.

Each is a column transform (:class:`mimic_bench.component_contracts.ColumnTransform`) registered by
:func:`register` under the name of the built-in statistic kind it serves
(:mod:`mimic_bench.statistic_kinds`), which :mod:`mimic_bench.builtin_components` calls for every
spec load. This file is not hashed into the reducer-set identity, so a change to a variance formula
never forces a new Mimic run; it is hashed into the training identity (:mod:`mimic_bench.training`).

The transforms, per column (``LOG10E`` is log10(e) = 0.4342944819032518):

* the mass function: ``y = log10 phi`` where the bin's count is at least 1, else NaN; ``variance =
  LOG10E^2 / count``, the count floored at 1 (the Poisson variance of log10 of a count, as the
  bench's noise model gives it);
* the binned median: ``y`` = the stored median (already log10) where the bin's count is at least
  the statistic's ``min_count``, else NaN; ``variance = (MEDIAN_EFFICIENCY (p84 - p16) / 2)^2 /
  count``, the asymptotic variance of a median, the half-width of the central 68% (the stored 16th
  and 84th percentiles, in the same log10 space) standing for the scatter, NaN where ``y`` is;
* the density: ``y = log10 density`` where the stored raw sum is positive, else NaN; ``variance =
  LOG10E^2 sum_sq / sum^2``, the Poisson variance of a sum of galaxy contributions carried into
  log10 (the ratio is free of the volume), NaN where ``y`` is.

The core (:mod:`mimic_bench.training`) floors every variance and counts what it floored.

Usage:
    register(registry)  # through mimic_bench.builtin_components
"""

from __future__ import annotations

import math
from typing import Any, Mapping

import numpy as np
from mimic_bench.component_contracts import Column, TargetColumn, column_of, stored_floats
from mimic_bench.extensions import Registry

LOG10E = math.log10(math.e)
"""log10(e): d(log10 x)/dx = LOG10E / x."""

MEDIAN_EFFICIENCY = 1.2533
"""sqrt(pi / 2) to four places: the standard error of a median is this times the scatter over
sqrt(count) for a normal distribution (as the n03 probe used it)."""


def _columns(
    target_columns: tuple[TargetColumn, ...], y: np.ndarray, variance: np.ndarray
) -> list[Column]:
    """The target columns with ``y`` and ``variance`` attached, one each."""
    return [
        column_of(column, value, var)
        for column, value, var in zip(target_columns, y, variance, strict=True)
    ]


class MassFunctionColumns:
    """log10 phi and its Poisson variance per bin (see the module docstring)."""

    def columns(
        self, definition: Any, reduction: Mapping[str, Any], target_columns: tuple
    ) -> list[Column]:
        count = len(target_columns)
        counts = stored_floats(reduction["counts"], count)
        phi = stored_floats(reduction["phi"], count)
        y = np.full(count, np.nan)
        present = (counts >= 1) & (phi > 0)
        y[present] = np.log10(phi[present])
        variance = LOG10E**2 / np.maximum(counts, 1.0)
        return _columns(target_columns, y, variance)


class BinnedMedianColumns:
    """The median and its asymptotic variance per bin (see the module docstring)."""

    def columns(
        self, definition: Any, reduction: Mapping[str, Any], target_columns: tuple
    ) -> list[Column]:
        count = len(target_columns)
        median = stored_floats(reduction["median"], count)
        p16 = stored_floats(reduction["p16"], count)
        p84 = stored_floats(reduction["p84"], count)
        counts = stored_floats(reduction["count"], count)
        enough = counts >= definition.min_count
        y = np.where(enough, median, np.nan)
        variance = np.full(count, np.nan)
        variance[enough] = (MEDIAN_EFFICIENCY * (p84[enough] - p16[enough]) / 2.0) ** 2 / counts[
            enough
        ]
        return _columns(target_columns, y, variance)


class DensityColumns:
    """log10 density and the Poisson variance of a sum per snapshot (see the module docstring)."""

    def columns(
        self, definition: Any, reduction: Mapping[str, Any], target_columns: tuple
    ) -> list[Column]:
        count = len(target_columns)
        density = stored_floats(reduction["density"], count)
        total = stored_floats(reduction["sum"], count)
        total_sq = stored_floats(reduction["sum_sq"], count)
        positive = total > 0
        y = np.full(count, np.nan)
        variance = np.full(count, np.nan)
        y[positive] = np.log10(density[positive])
        variance[positive] = LOG10E**2 * total_sq[positive] / total[positive] ** 2
        return _columns(target_columns, y, variance)


TRANSFORMS = {
    "mass_function": MassFunctionColumns(),
    "binned_median": BinnedMedianColumns(),
    "density": DensityColumns(),
}
"""The built-in column transforms, by the statistic kind each serves (its registration key)."""


def register(registry: Registry) -> None:
    """Register the built-in column transforms."""
    for kind, transform in TRANSFORMS.items():
        registry.register_column_transform(kind, transform)
