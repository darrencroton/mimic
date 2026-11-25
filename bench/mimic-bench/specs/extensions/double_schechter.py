"""An extension file: the target function ``double_schechter``, a double Schechter stellar mass
function, for an ``analytic`` target of a ``mass_function`` statistic.

A spec lists this file under ``extensions`` and names the function in a statistic's target::

    target:
      kind: analytic
      function: double_schechter
      params: {log_mstar: <log10 Ms>, phi1: <phi1>, alpha1: <alpha1>, phi2: <phi2>,
               alpha2: <alpha2>, h_obs: <the published fit's h>, h_sim: <the simulation's h>}
      label: <what the function is>
      note: <where its coefficients come from>

The published form (``models/sham/README.md``, *Target and Conventions*) is::

    Phi(M) dM = exp(-M/Ms) [phi1 (M/Ms)^alpha1 + phi2 (M/Ms)^alpha2] dM/Ms

with ``Ms`` in physical Msun and ``phi1``, ``phi2`` in physical Mpc^-3, both stated at the
published fit's ``h_obs``. Observed stellar masses scale as h^-2 and number densities as h^3, so
the function first converts the coefficients to the simulation's ``h_sim``, as that README states
and the sham module does (:func:`at_simulation_h`)::

    log10 Ms_sim = log_mstar + 2 log10(h_obs / h_sim)
    phi_i_sim    = phi_i (h_sim / h_obs)^3

Both h values are parameters of the target, so the h convention is written in the spec and
recorded in the target's provenance, never assumed here.

Units. The function is called with the statistic's model-space bin centres, which for a
``mass_function`` are log10 of the stellar mass in h-free Msun
(``mimic_bench.reducers.LOG_MASS_UNITS``, ``log10(Msun)``), and returns, per centre, log10 of the
mass function per dex in comoving h-free Mpc^-3 dex^-1
(``mimic_bench.reducers.MASS_FUNCTION_UNITS``), the statistic's output space (log10 phi). The
reducers' units carry no h: a model mass in Mimic's 1e10 Msun/h is divided by the simulation's h,
and a volume in (Mpc/h)^3 is divided by h^3. The coefficients converted to ``h_sim`` are in
exactly those units (Msun and Mpc^-3 at the simulation's h), so no further conversion is applied.
Per dex, with ``x = M / Ms_sim``::

    phi(log10 M) = ln(10) exp(-x) [phi1_sim x^(alpha1 + 1) + phi2_sim x^(alpha2 + 1)]

The function is pure. It serves binned statistics only: ``centres`` None (a statistic with
snapshot columns) is refused, as are a non-positive h or normalisation.
"""

from __future__ import annotations

import math

import numpy as np

FUNCTION_NAME = "double_schechter"
"""The target function's registered name."""


def at_simulation_h(
    log_mstar: float, phi1: float, phi2: float, h_obs: float, h_sim: float
) -> tuple[float, float, float]:
    """The published ``log10 Ms``, ``phi1`` and ``phi2`` converted from ``h_obs`` to ``h_sim``.

    Returns:
        ``(log10 Ms_sim, phi1_sim, phi2_sim)``: ``log_mstar + 2 log10(h_obs / h_sim)`` and each
        ``phi_i (h_sim / h_obs)^3``.

    Raises:
        ValueError: If an h or a normalisation is not a positive finite number.
    """
    for name, value in (("h_obs", h_obs), ("h_sim", h_sim), ("phi1", phi1), ("phi2", phi2)):
        if not (math.isfinite(value) and value > 0.0):
            raise ValueError(f"double_schechter: {name} must be positive and finite, not {value!r}")
    ratio = h_sim / h_obs
    return log_mstar + 2.0 * math.log10(h_obs / h_sim), phi1 * ratio**3, phi2 * ratio**3


def double_schechter(
    centres,
    snapshots,
    redshifts,
    *,
    log_mstar: float,
    phi1: float,
    alpha1: float,
    phi2: float,
    alpha2: float,
    h_obs: float,
    h_sim: float,
) -> np.ndarray:
    """log10 of the double Schechter mass function per dex at each bin centre (see the module
    docstring for the form, the h conversion and the units).

    Args:
        centres: The statistic's model-space bin centres, log10 of h-free Msun.
        snapshots: The statistic's snapshots (unused: the function has no redshift dependence).
        redshifts: Their redshifts (unused).
        log_mstar, phi1, alpha1, phi2, alpha2: The published coefficients, at ``h_obs``.
        h_obs: The h the published coefficients are stated at.
        h_sim: The simulation's h, to which they are converted.

    Returns:
        One log10 phi per centre, in comoving h-free Mpc^-3 dex^-1.

    Raises:
        ValueError: If ``centres`` is None (snapshot columns), or an h or a normalisation is not
            a positive finite number.
    """
    if centres is None:
        raise ValueError("double_schechter: serves binned statistics only (centres is None)")
    log_ms, phi1_sim, phi2_sim = at_simulation_h(log_mstar, phi1, phi2, h_obs, h_sim)
    x = 10.0 ** (np.asarray(centres, dtype=np.float64) - log_ms)
    with np.errstate(divide="ignore", over="ignore", under="ignore"):
        phi = (
            math.log(10.0)
            * np.exp(-x)
            * (phi1_sim * x ** (alpha1 + 1.0) + phi2_sim * x ** (alpha2 + 1.0))
        )
        return np.log10(phi)


def register(registry) -> None:
    """Register the target function :func:`double_schechter`."""
    registry.register_target_function(FUNCTION_NAME, double_schechter)
