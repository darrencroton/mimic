#!/usr/bin/env python3

"""
SAGE26 Disk Radius Against Virial Radius Plot

The effective disk radius against the virial radius of galaxies with a stellar mass between 10^9.3
and 10^11.3 Msun (the stellar mass only selects), with the median and one standard deviation of
each virial-radius bin and the Somerville et al. (2018) stellar-to-halo size ratio.

Requires: DiskScaleRadius, StellarMass, Rvir

Fields read (units): DiskScaleRadius (Mpc/h), StellarMass (1e10 Msun/h, converted to Msun: x 1e10
/ hubble_h) and Rvir (Mpc/h). Both radii are drawn in kpc/h. The Somerville et al. (2018) overlay is
held inline as OBS_SOMERVILLE18.

Sampling: at most DILUTE galaxies are drawn, a seeded random sample (figures._sampling) taken with
the figure's own random.Random(2222). With no galaxy selected the figure draws empty axes; it skips
only for a missing field.
"""

import random

import numpy as np
from figures import AXIS_LABEL_SIZE, setup_legend
from figures._binning import binned_median_and_std
from figures._sampling import draw_sample
from matplotlib.ticker import LogLocator, NullFormatter, ScalarFormatter
from output_utils import (
    check_required_fields,
    get_profile_axes,
    save_and_close_figure,
    setup_figure,
)

# Number of galaxies drawn at most
DILUTE = 100000

# Somerville et al. (2018), GAMA at z = 0.1: the stellar-to-halo size ratio SRHR (the stellar scale
# radius over the halo radius) in eight stellar mass bins. Columns: log10(Mstar / Msun), SRHR; the
# figure draws the SRHR column.
OBS_SOMERVILLE18 = np.array(
    [
        [9.25168, 0.0183622],
        [9.55369, 0.0169048],
        [9.85570, 0.0163679],
        [10.1633, 0.0164830],
        [10.4541, 0.0156776],
        [10.7673, 0.0163295],
        [11.0470, 0.0176335],
        [11.3434, 0.0169815],
    ]
)

# Window of log10(Mstar / Msun) of the galaxies drawn, the range of the Somerville et al. bins
STELLAR_MASS_MIN = 9.3
STELLAR_MASS_MAX = 11.3

# Number of bin edges of the median line: np.logspace(..., 50)
N_BIN_EDGES = 50


def effective_disk_radius(disk_scale_radius):
    """
    Return the effective disk radius in kpc/h from the disk scale length in Mpc/h.

    The scale length is multiplied by 1.0e3 (Mpc/h to kpc/h) and by 1.68 (r_e = 1.68 r_d for a pure
    exponential disk).
    """
    disk_radius = disk_scale_radius * 1.0e3  # Convert to kpc/h
    disk_radius = disk_radius * 1.68  # Scale length -> effective radius
    return disk_radius


def virial_radius_kpc(rvir):
    """
    Return the virial radius in kpc/h from Mpc/h.
    """
    return rvir * 1.0e3


def plot(
    galaxies,
    volume,
    metadata,
    params,
    output_dir="plots",
    output_format=".png",
    verbose=False,
):
    """
    Create the disk radius against virial radius plot.

    Args:
        galaxies: Galaxy data as a numpy recarray
        volume: Simulation volume in (Mpc/h)^3
        metadata: Dictionary with additional metadata
        params: Dictionary with Mimic parameters
        output_dir: Output directory for the plot
        output_format: File format for the output
        verbose: Whether to print verbose output

    Returns:
        Tuple of (plot_path, skip_message):
            - plot_path (str or None): Path to saved plot file if successful
            - skip_message (str or None): Reason for skipping if a field is missing
    """
    success, _, msg = check_required_fields(
        galaxies,
        required_fields=["DiskScaleRadius", "StellarMass", "Rvir"],
        plot_name="Disk Radius Vs Stellar Mass",
    )
    if not success:
        return None, f"Required fields missing: {msg}"

    hubble_h = metadata["hubble_h"]
    rng = random.Random(2222)
    # Only the y window is set; the x window is the data's
    _, _, y_min, y_max = get_profile_axes(
        params, "disk_radius_vs_stellar_mass", (None, None), (10**-2, 10**2)
    )

    DiskRadius = effective_disk_radius(galaxies.DiskScaleRadius)
    StellarMass = galaxies.StellarMass * 1.0e10 / hubble_h  # Convert to solar masses
    Rvir = virial_radius_kpc(galaxies.Rvir)

    # A galaxy with no stellar mass has log10 = -inf, which the mass window leaves out.
    with np.errstate(divide="ignore", invalid="ignore"):
        log_stellar_mass = np.log10(StellarMass)
    w = np.where(
        (Rvir > 0.0)
        & (DiskRadius > 0.0)
        & (log_stellar_mass > STELLAR_MASS_MIN)
        & (log_stellar_mass < STELLAR_MASS_MAX)
    )[0]
    w = draw_sample(w, rng, DILUTE)

    if verbose:
        print("Disk Radius Vs Stellar Mass plot debug:")
        print(f"  Number of galaxies plotted: {len(w)}")

    fig, ax = setup_figure()

    if len(w) > 0:
        ax.scatter(Rvir[w], DiskRadius[w], s=2, alpha=0.5, rasterized=True, gid="model")

        # Median line and 1-sigma shading
        bin_edges = np.logspace(np.log10(Rvir[w].min()), np.log10(Rvir[w].max()), N_BIN_EDGES)
        bin_centers = 0.5 * (bin_edges[:-1] + bin_edges[1:])
        medians, stds = binned_median_and_std(Rvir[w], DiskRadius[w], bin_edges)
        ax.fill_between(
            bin_centers,
            np.array(medians) - np.array(stds),
            np.array(medians) + np.array(stds),
            alpha=0.2,
            rasterized=True,
            gid="model",
        )
        ax.plot(
            bin_centers,
            medians,
            color="k",
            lw=2,
            label="Median ± 1σ",
            gid="model",
        )

        # Somerville et al. (2018). Both radii are kpc/h, so the ratio carries no h and needs no
        # correction.
        re_over_rvir = OBS_SOMERVILLE18[:, 1]
        rvir_ref = np.array([Rvir[w].min(), Rvir[w].max()])
        ax.fill_between(
            rvir_ref,
            re_over_rvir.min() * rvir_ref,
            re_over_rvir.max() * rvir_ref,
            color="firebrick",
            alpha=0.25,
            zorder=5,
            label="Somerville+18 SRHR",
        )
        ax.plot(
            rvir_ref,
            np.median(re_over_rvir) * rvir_ref,
            "--",
            color="firebrick",
            lw=2,
            zorder=6,
        )

    ax.set_xlabel(r"$R_{\rm vir}\ (\mathrm{kpc}/h)$", fontsize=AXIS_LABEL_SIZE)
    ax.set_ylabel(r"$R_{\rm e,disk}\ (\mathrm{kpc}/h)$", fontsize=AXIS_LABEL_SIZE)
    ax.set_ylim(y_min, y_max)
    ax.set_xscale("log")
    ax.set_yscale("log")
    # Label the virial-radius axis at 1, 2 and 5 times each power of ten
    ax.xaxis.set_major_locator(LogLocator(base=10, subs=(1.0, 2.0, 5.0)))
    ax.xaxis.set_major_formatter(ScalarFormatter())
    ax.xaxis.set_minor_formatter(NullFormatter())
    # The legend sits at lower right, where the galaxies are fewest, and names the stellar-mass
    # selection that applies to the galaxies and to the Somerville et al. bins
    legend = setup_legend(ax, loc="lower right", frameon=False)
    legend.set_title(
        rf"${STELLAR_MASS_MIN:g} < \log_{{10}} M_{{*}}\ [M_{{\odot}}] < {STELLAR_MASS_MAX:g}$"
    )

    plot_path = save_and_close_figure(
        fig, output_dir, "disk_radius_vs_stellar_mass", output_format, verbose
    )
    return plot_path, None
