#!/usr/bin/env python3

"""
SAGE26 Metallicity Evolution Plot

The mean of log10 of the stellar metallicity of galaxies, in units of the solar metallicity,
against stellar mass, in the fifteen redshift bins of ``Z_BINS``, with the standard error of the
mean over the snapshots of a bin as a shaded band. The stellar metallicity is the metal mass in the
stars over the stellar mass, and the solar metallicity is 0.02, the value the z = 0 metallicity
figure normalises the cold-gas metallicity by.

Requires: StellarMass, MetalsStellarMass

Fields read (units): StellarMass and MetalsStellarMass (1e10 Msun/h each, converted to Msun: x 1e10
/ hubble_h); the metallicity is their ratio, in which the unit and h cancel. A galaxy with no stellar mass or no stellar metals has no logarithm and is not drawn.

Snapshots: those with a redshift in each bin of ``Z_BINS``, chosen through ``snapshots_in_z_range``;
snapshot 63 (z = 0) falls in none. A bin with no written snapshot draws nothing, and a bin of a
single snapshot has a standard error of zero. The axes autoscale to the data.
"""

import matplotlib.pyplot as plt
import numpy as np
from figures import AXIS_LABEL_SIZE
from figures._binning import binned_mean_and_std, mean_and_error
from figures._snapshot_selection import Z_BINS, snapshots_in_z_range
from matplotlib.ticker import MultipleLocator
from output_utils import check_required_fields, save_and_close_figure, setup_figure

# Solar metallicity (mass fraction of metals), as the z = 0 metallicity figure takes it
SOLAR_METALLICITY = 0.02


def mass_bins():
    """
    Return the stellar-mass bin edges, the same for every redshift bin.

    The edges are `np.arange(7.2, 12.5, 0.1)`.
    """
    return np.arange(7.2, 12.5, 0.1)


def select_with_metals(stellar_mass, metals):
    """
    Return the indices of galaxies with positive stellar mass and positive stellar metal mass.

    The selection is `np.where((stellar_mass > 0.0) & (metals > 0.0))[0]`.
    """
    return np.where((stellar_mass > 0.0) & (metals > 0.0))[0]


def stellar_metallicity(metals, stellar_mass):
    """
    Return the stellar metallicity in solar units: the metal mass over the stellar mass, over 0.02.

    ``metals`` and ``stellar_mass`` are in the same unit, so the ratio carries no h.
    """
    return metals / stellar_mass / SOLAR_METALLICITY


def plot(snapshots, params, output_dir="plots", output_format=".png", verbose=False):
    """
    Create the metallicity evolution plot.

    Args:
        snapshots: Dictionary mapping snapshot numbers to tuples of (galaxies, volume, metadata)
        params: Dictionary with Mimic parameters
        output_dir: Output directory for the plot
        output_format: File format for the output
        verbose: Whether to print verbose output

    Returns:
        Tuple of (plot_path, skip_message):
            - plot_path (str or None): Path to saved plot file if successful
            - skip_message (str or None): Reason for skipping if a field is missing
    """
    if len(snapshots) == 0:
        return None, "No snapshot data available for the metallicity evolution plot"
    first_snap = next(iter(snapshots.values()))

    success, _, msg = check_required_fields(
        first_snap[0],
        required_fields=["StellarMass", "MetalsStellarMass"],
        plot_name="Metallicity Evolution",
    )
    if not success:
        return None, f"Required fields missing: {msg}"

    # Viridis
    colors = plt.cm.viridis(np.linspace(0.1, 0.9, len(Z_BINS)))
    bins = mass_bins()
    mass_centers = bins[:-1] + 0.05

    fig, ax = setup_figure(figsize=(10, 7))

    for i, (z_min, z_max) in enumerate(Z_BINS):
        snap_indices = snapshots_in_z_range(snapshots, z_min, z_max)
        if len(snap_indices) == 0:
            continue

        metallicity_snapshots = []
        for snap in snap_indices:
            galaxies, _volume, metadata = snapshots[snap]
            hubble_h = metadata["hubble_h"]
            stellar_mass = galaxies.StellarMass * 1.0e10 / hubble_h
            metals = galaxies.MetalsStellarMass * 1.0e10 / hubble_h
            w = select_with_metals(stellar_mass, metals)
            if len(w) > 0:
                masses = np.log10(stellar_mass[w])
                metallicities = np.log10(stellar_metallicity(metals[w], stellar_mass[w]))
                metallicity_snapshots.append(binned_mean_and_std(masses, metallicities, bins))

        if len(metallicity_snapshots) == 0:
            continue

        metallicity_mean, metallicity_err, valid = mean_and_error(
            np.array([x[0] for x in metallicity_snapshots])
        )
        if not np.any(valid):
            continue

        label = f"{z_min:.1f} < z < {z_max:.1f}"
        ax.plot(
            mass_centers[valid],
            metallicity_mean[valid],
            color=colors[i],
            linewidth=2,
            label=label,
            gid="model",
        )
        ax.fill_between(
            mass_centers[valid],
            metallicity_mean[valid] - metallicity_err[valid],
            metallicity_mean[valid] + metallicity_err[valid],
            color=colors[i],
            alpha=0.3,
            gid="model",
        )

    ax.set_xlabel(r"$\log_{10} M_* [M_\odot]$", fontsize=AXIS_LABEL_SIZE)
    ax.set_ylabel(r"$\log_{10}\,(Z_{*}/Z_{\odot})$, $Z_{\odot} = 0.02$", fontsize=AXIS_LABEL_SIZE)
    ax.xaxis.set_minor_locator(MultipleLocator(0.1))
    if ax.get_legend_handles_labels()[0]:
        ax.legend(loc="upper left", frameon=False)

    fig.tight_layout()
    plot_path = save_and_close_figure(
        fig, output_dir, "MetallicityEvolution", output_format, verbose
    )
    return plot_path, None
