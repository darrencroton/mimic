"""An extension file: the column transform of the statistic kind ``selection_fraction`` (registered
by ``selection_fraction.py``, which a spec lists before this file).

Per column (a bin, or a snapshot), ``y`` is the fraction ``f = satisfying / n`` of the galaxies
counted that satisfy the clauses, linear and dimensionless (the kind's output space), and its noise
variance is the binomial ``f (1 - f) / n``. A column with ``n = 0`` has no value (NaN). At f = 0 or
1 the variance is zero, which the core floors (``mimic_bench.training.VARIANCE_FLOOR``) and counts.

The file-split rule keeps this file apart from the kind's: it enters the training identity, not the
reducer-set identity, so a change to the variance formula never re-keys a stored reduction.
"""

from __future__ import annotations

import numpy as np
from mimic_bench.component_contracts import column_of, stored_floats

KIND_NAME = "selection_fraction"
"""The statistic kind the transform serves, its registration key."""


class SelectionFractionColumns:
    """The fraction satisfying the clauses and its binomial variance, per column."""

    # The reduction is read back from JSON: arrays are lists, which stored_floats reads.
    def columns(self, definition, reduction, target_columns):
        count = len(target_columns)
        n = stored_floats(reduction["n"], count)
        satisfying = stored_floats(reduction["satisfying"], count)
        with np.errstate(invalid="ignore", divide="ignore"):
            fraction = np.where(n > 0, satisfying / n, np.nan)
            variance = fraction * (1.0 - fraction) / n
        # One column per target column, in order, each with only y and variance attached.
        return [
            column_of(column, y, var)
            for column, y, var in zip(target_columns, fraction, variance, strict=True)
        ]


def register(registry) -> None:
    """Register the column transform of ``selection_fraction``."""
    registry.register_column_transform(KIND_NAME, SelectionFractionColumns())
