"""An extension file outside ``mimic_bench``: the target function ``constant_fraction``, which an
``analytic`` target names::

    target:
      kind: analytic
      function: constant_fraction
      params: {value: <the fraction>}
      label: <what the constant is>
      note: <where it comes from>

``constant_fraction(centres, snapshots, redshifts, value)`` returns ``value`` at every column of
the statistic: one per bin when ``centres`` is given, else one per snapshot.
"""

import numpy as np

FUNCTION_NAME = "constant_fraction"
"""The target function's registered name."""


def constant_fraction(centres, snapshots, redshifts, value):
    """``value`` at every column: one per centre, or one per snapshot when ``centres`` is None."""
    count = len(snapshots) if centres is None else len(centres)
    return np.full(count, float(value))


def register(registry) -> None:
    """Register the target function ``constant_fraction``."""
    registry.register_target_function(FUNCTION_NAME, constant_fraction)
