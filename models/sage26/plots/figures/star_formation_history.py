#!/usr/bin/env python

"""
SAGE26 Star Formation History Plot

The package's own figure of its star-formation history arrays: the mean star formation, net of
recycling, of the galaxies at the plotted snapshot in four bins of stellar mass, against the age of
the universe. SAGE26 v1.0.1's plotting scripts draw no history array.

Requires: StellarMass, SFHMassDisk, SFHMassBulge

Fields read (units): StellarMass (1e10 Msun/h, converted to Msun as SAGE26 converts it: x 1e10 /
hubble_h) selects the galaxies of each stellar-mass bin, log10(M_* / Msun) in [9.5, 10), [10, 10.5),
[10.5, 11) and [11, 11.5), whatever their ``Type`` (a satellite's or orphan's history is its own).
SFHMassDisk and SFHMassBulge (1e10 Msun/h each, one element per snapshot of the run's
scale-factor list) hold the stellar mass formed in each snapshot interval, net of the recycled
fraction: ``(1 - RecycleFraction)`` times the stars formed, with a merged satellite's whole history
carried in. The figure draws that quantity as it is and never divides it back to a gross rate, so it
is star formation net of recycling, not the SFR. The cosmology (Omega, OmegaLambda, Hubble_h) and
the scale-factor list (FileWithSnapList) are the run's, from the engine's parameters; the
plotted snapshot's redshift is its metadata["redshift"].

Bins: bin s (s >= 1) is the interval from snapshot s - 1 to s. Its point is the mean over the
stellar-mass bin of (SFHMassDisk[s] + SFHMassBulge[s]) x 1e10 / hubble_h, divided by (t_s -
t_(s-1)) x 1e9 and so in Msun/yr, at the interval's midpoint in cosmic age, t_s being the age of the
universe at the scale factor of snapshot s. A curve runs from s = 1 to the plotted snapshot (bin 0
has no interval); a bin whose mean is 0 is drawn as 0, which the symmetric logarithmic axis can
show. A stellar-mass bin holding fewer than 10 galaxies is not drawn.

Limitation: bin s is the interval from snapshot s - 1 to s only where a galaxy's progenitor sits at
snapshot s - 1. Where a halo's first progenitor lies more than one snapshot back (26,210 of the
1,444,004 haloes with a first progenitor in the mini-Millennium trees, 1.8 percent, all two
snapshots back), the stars of that step all fall in its last bin, so that bin's rate is overstated.

Differences from SAGE26: none to follow, SAGE26 v1.0.1's plotting scripts draw no history array.
"""

import numpy as np
from figures import AXIS_LABEL_SIZE
from figures._run_parameters import cosmology
from figures.star_formation_efficiency import z_to_age_gyr
from output_utils import (
    check_required_fields,
    save_and_close_figure,
    setup_figure,
)
from snapshot_redshift_mapper import read_expansion_factors

# Edges of the stellar-mass bins, log10(M_* / Msun): a galaxy is in a bin from its lower edge up to,
# not including, its upper edge
MASS_BIN_EDGES = (9.5, 10.0, 10.5, 11.0, 11.5)

# A stellar-mass bin holding fewer galaxies than this is not drawn
MIN_GALAXIES = 10

# The symmetric logarithmic axis is linear up to this rate (Msun/yr), so that a rate of 0 is drawn
LINEAR_THRESHOLD = 0.01

# Axis windows: age of the universe (Gyr) and star formation net of recycling (Msun/yr)
X_WINDOW = (0.0, 14.0)
Y_WINDOW = (0.0, 1000.0)

# One colour per stellar-mass bin, in the order of MASS_BIN_EDGES
COLOURS = ("tab:blue", "tab:green", "tab:orange", "tab:red")


def nearest_snapshot(scale_factors, redshift):
    """
    Return the index of the entry of the scale-factor list nearest 1 / (1 + redshift).

    On a tie the lower snapshot number is returned (``np.argmin`` returns the first minimum).
    """
    target = 1.0 / (1.0 + redshift)
    return int(np.argmin(np.abs(np.asarray(scale_factors) - target)))


def mass_bin_members(stellar_mass_msun, low, high):
    """
    Return the indices of the galaxies with ``low <= log10(stellar_mass_msun) < high``.

    A galaxy without stellar mass is in no bin.
    """
    members = np.zeros(len(stellar_mass_msun), dtype=bool)
    positive = stellar_mass_msun > 0
    log_mass = np.log10(stellar_mass_msun[positive])
    members[positive] = (log_mass >= low) & (log_mass < high)
    return np.where(members)[0]


def formation_points(disk, bulge, ages_gyr, hubble_h):
    """
    Return the (x, rate) arrays of the mean star formation of the galaxies whose histories are given.

    Args:
        disk: SFHMassDisk of the galaxies, (n, width) in 1e10 Msun/h.
        bulge: SFHMassBulge of the galaxies, the same shape.
        ages_gyr: Age of the universe in Gyr at snapshots 0 to S, S + 1 values.
        hubble_h: The output's Hubble parameter, which converts 1e10 Msun/h to Msun.

    Returns:
        Bins s = 1 to S: x is the midpoint of the interval from snapshot s - 1 to s, (t_(s-1) +
        t_s) / 2, and rate the mean over the galaxies of (disk[s] + bulge[s]) x 1e10 / hubble_h
        divided by (t_s - t_(s-1)) x 1e9, in Msun/yr.
    """
    last = len(ages_gyr)
    mean_mass_msun = (
        disk[:, 1:last].astype(np.float64) + bulge[:, 1:last].astype(np.float64)
    ).mean(axis=0) * (1.0e10 / hubble_h)
    interval_yr = np.diff(ages_gyr) * 1.0e9
    midpoints = 0.5 * (ages_gyr[:-1] + ages_gyr[1:])
    return midpoints, mean_mass_msun / interval_yr


def mass_bin_label(low, high):
    """Return the legend label of the stellar-mass bin ``low`` <= log10(M_* / Msun) < ``high``."""
    return rf"${low:g} \leq \log_{{10}} M_{{*}} < {high:g}$"


def plot(
    galaxies, volume, metadata, params, output_dir="plots", output_format=".png", verbose=False
):
    """
    Create the star formation history plot.

    Args:
        galaxies: Structured array of galaxy data at the plotted snapshot
        volume: Simulation volume (unused: the figure is a mean per galaxy)
        metadata: Dictionary with hubble_h and the snapshot's redshift
        params: Dictionary with Mimic parameters (Omega, OmegaLambda, Hubble_h and
            FileWithSnapList are read)
        output_dir: Output directory for the plot
        output_format: File format for the output
        verbose: Whether to print verbose output

    Returns:
        Tuple of (plot_path, skip_message):
            - plot_path (str or None): Path to saved plot file if successful
            - skip_message (str or None): Reason for skipping if a field or a run parameter is
              missing, the history arrays' width differs from the scale-factor list's, or no
              stellar-mass bin holds enough galaxies
    """
    success, _, msg = check_required_fields(
        galaxies,
        required_fields=["StellarMass", "SFHMassDisk", "SFHMassBulge"],
        plot_name="Star Formation History",
    )
    if not success:
        return None, f"Required fields missing: {msg}"

    cosmo = cosmology(params)
    if cosmo is None:
        return None, "Run parameters Omega, OmegaLambda and Hubble_h are missing or zero"
    omega_m, omega_l, run_hubble_h = cosmo

    a_list_file = params.get("FileWithSnapList")
    if not a_list_file:
        return None, "Run parameter FileWithSnapList (the scale-factor list) is missing"
    try:
        scale_factors = read_expansion_factors(a_list_file)
    except (OSError, ValueError) as exc:
        return None, f"The scale-factor list could not be read: {exc}"

    width = galaxies.SFHMassDisk.shape[1] if galaxies.SFHMassDisk.ndim == 2 else 0
    if width != len(scale_factors):
        return None, (
            f"The history arrays hold {width} snapshots but the scale-factor list "
            f"{a_list_file} holds {len(scale_factors)}"
        )

    redshift = metadata["redshift"]
    last_snapshot = nearest_snapshot(scale_factors, redshift)
    ages_gyr = np.array(
        [z_to_age_gyr(1.0 / a - 1.0, omega_m, omega_l, run_hubble_h) for a in scale_factors]
    )[: last_snapshot + 1]

    hubble_h = metadata["hubble_h"]
    stellar_mass_msun = galaxies.StellarMass * 1.0e10 / hubble_h

    curves = []
    for colour, low, high in zip(COLOURS, MASS_BIN_EDGES[:-1], MASS_BIN_EDGES[1:], strict=True):
        members = mass_bin_members(stellar_mass_msun, low, high)
        if verbose:
            print(
                f"Star Formation History: {len(members)} galaxies with {low:g} <= log M* < {high:g}"
            )
        if len(members) < MIN_GALAXIES or last_snapshot < 1:
            continue
        x, rate = formation_points(
            galaxies.SFHMassDisk[members], galaxies.SFHMassBulge[members], ages_gyr, hubble_h
        )
        curves.append((colour, mass_bin_label(low, high), x, rate))

    if not curves:
        return None, (
            f"No stellar-mass bin holds at least {MIN_GALAXIES} galaxies at snapshot "
            f"{last_snapshot} (z = {redshift:.2f})"
        )

    fig, ax = setup_figure(figsize=(8, 6))
    for colour, label, x, rate in curves:
        ax.plot(x, rate, color=colour, lw=2, label=label, gid="model")

    ax.set_yscale("symlog", linthresh=LINEAR_THRESHOLD)
    ax.set_xlim(*X_WINDOW)
    ax.set_ylim(*Y_WINDOW)
    ax.set_xlabel(r"Age of the universe (Gyr)", fontsize=AXIS_LABEL_SIZE)
    ax.set_ylabel(
        r"Mean star formation net of recycling (M$_{\odot}$ yr$^{-1}$)", fontsize=AXIS_LABEL_SIZE
    )
    ax.legend(loc="upper right", frameon=False, title=f"z = {redshift:.2f}")

    plot_path = save_and_close_figure(
        fig, output_dir, "star_formation_history", output_format, verbose
    )
    return plot_path, None
