"""An extension file outside ``mimic_bench``: the observation- and training-side components of the
outside kind ``fraction_above`` (registered by ``fraction_above.py``).

The file-split rule keeps a file that registers a statistic kind free of anything else, so a
change here never re-keys a stored reduction; a spec lists this file after ``fraction_above.py``.
It registers the target function ``constant_fraction``, which an ``analytic`` target names::

    target:
      kind: analytic
      function: constant_fraction
      params: {value: <the fraction>}
      label: <what the constant is>
      note: <where it comes from>

``constant_fraction(centres, snapshots, redshifts, value)`` returns ``value`` at every column of
the statistic: one per bin when ``centres`` is given, else one per snapshot. A fraction is linear,
the output space of ``fraction_above``.

It also registers the kind's column transform (the training side): per snapshot column, ``y`` is
the fraction ``f = above / n`` of the galaxies above the threshold (NaN when the run has no
galaxies there), in the output space "fraction" (linear, dimensionless), and its noise variance is
the binomial ``f (1 - f) / N``, N the galaxies counted, floored at 1. At f = 0 or 1 that variance
is zero, which the core floors (``mimic_bench.training.VARIANCE_FLOOR``) and counts.
"""

from __future__ import annotations

import numpy as np
from mimic_bench.component_contracts import column_of, stored_floats

FUNCTION_NAME = "constant_fraction"
"""The target function's registered name."""

KIND_NAME = "fraction_above"
"""The statistic kind the column transform serves (its registration key)."""


def constant_fraction(centres, snapshots, redshifts, value):
    """``value`` at every column: one per centre, or one per snapshot when ``centres`` is None."""
    count = len(snapshots) if centres is None else len(centres)
    return np.full(count, float(value))


class FractionAboveColumns:
    """The fraction above the threshold and its binomial variance per snapshot column."""

    def columns(self, definition, reduction, target_columns):
        count = len(target_columns)
        n = stored_floats(reduction["n"], count)
        above = stored_floats(reduction["above"], count)
        fraction = np.full(count, np.nan)
        fraction[n > 0] = above[n > 0] / n[n > 0]
        variance = fraction * (1.0 - fraction) / np.maximum(n, 1.0)
        return [
            column_of(column, y, var)
            for column, y, var in zip(target_columns, fraction, variance, strict=True)
        ]


def register(registry) -> None:
    """Register the target function ``constant_fraction`` and the kind's column transform."""
    registry.register_target_function(FUNCTION_NAME, constant_fraction)
    registry.register_column_transform(KIND_NAME, FractionAboveColumns())
