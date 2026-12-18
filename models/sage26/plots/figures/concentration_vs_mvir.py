#!/usr/bin/env python3

"""
SAGE26 Concentration Against Halo Mass Plot

The halo concentration against halo mass of galaxies with a stellar mass above 1e8 Msun, in two
panels side by side, centrals on the left and satellites (orphans included) on the right, with the
points coloured by stellar mass on a shared scale.

Requires: Concentration, Mvir, StellarMass, Type

Fields read (units): Concentration (dimensionless), Mvir and StellarMass (1e10 Msun/h, converted to
Msun: x 1e10 / hubble_h) and Type (0 central, above 0 satellite or orphan). The redshift in the
titles is metadata["redshift"].

Sampling: each panel draws at most DILUTE galaxies, a seeded random sample (figures._sampling) taken
with the figure's own random.Random(2222), centrals first and then satellites, then sorted.
"""

import random

import matplotlib.pyplot as plt
import numpy as np
from figures import AXIS_LABEL_SIZE, setup_plot_fonts
from figures._sampling import draw_sample
from output_utils import (
    check_required_fields,
    get_profile_axes,
    save_and_close_figure,
)

# Number of galaxies drawn at most per panel
DILUTE = 100000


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
    Create the concentration against halo mass plot.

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
        required_fields=["Concentration", "Mvir", "StellarMass", "Type"],
        plot_name="Concentration Vs Mvir",
    )
    if not success:
        return None, f"Required fields missing: {msg}"

    hubble_h = metadata["hubble_h"]
    redshift = metadata["redshift"]
    rng = random.Random(2222)
    x_min, x_max, y_min, y_max = get_profile_axes(
        params, "concentration_vs_mvir", (9.5, 15.0), (0.0, 40.0)
    )

    mvir = galaxies.Mvir * 1.0e10 / hubble_h
    stellar_mass = galaxies.StellarMass * 1.0e10 / hubble_h
    concentration = galaxies.Concentration
    galaxy_type = galaxies.Type

    base = np.where((concentration > 0) & (mvir > 0) & (stellar_mass > 1.0e8))[0]
    w_cen = np.intersect1d(base, np.where(galaxy_type == 0)[0])
    w_sat = np.intersect1d(base, np.where(galaxy_type > 0)[0])

    # Shared colour limits. With no galaxy there is no scale.
    if len(base) > 0:
        vmin = np.log10(stellar_mass[base]).min()
        vmax = np.log10(stellar_mass[base]).max()
    else:
        vmin = vmax = None

    if verbose:
        print("Concentration Vs Mvir plot debug:")
        print(f"  Centrals: {len(w_cen)}, satellites: {len(w_sat)}")

    fig, (ax_cen, ax_sat) = plt.subplots(1, 2, figsize=(16, 7), sharey=True)
    setup_plot_fonts(ax_cen)
    setup_plot_fonts(ax_sat)

    # Centrals then satellites, from one random stream
    sc = None
    for ax, w, title in [(ax_cen, w_cen, "Centrals"), (ax_sat, w_sat, "Satellites")]:
        sel = np.sort(draw_sample(w, rng, DILUTE))
        sc = ax.scatter(
            np.log10(mvir[sel]),
            concentration[sel],
            c=np.log10(stellar_mass[sel]),
            s=3,
            alpha=0.4,
            cmap="viridis",
            vmin=vmin,
            vmax=vmax,
            rasterized=True,
            gid="model",
        )
        ax.set_xlabel(r"$\log_{10} M_{\rm vir}\ [M_{\odot}]$", fontsize=AXIS_LABEL_SIZE)
        ax.set_title(f"{title} — z = {redshift:.2f}", fontsize=AXIS_LABEL_SIZE)
        ax.set_xlim(x_min, x_max)
        ax.set_ylim(y_min, y_max)

    ax_cen.set_ylabel(r"Concentration $c$", fontsize=AXIS_LABEL_SIZE)

    # The colour bar of the satellite panel
    cbar = fig.colorbar(sc, ax=ax_sat, pad=0.02)
    cbar.set_label(r"$\log_{10} M_{\star}\ [M_{\odot}]$", fontsize=AXIS_LABEL_SIZE)
    cbar.solids.set_alpha(1.0)

    plot_path = save_and_close_figure(
        fig, output_dir, "concentration_vs_mvir", output_format, verbose
    )
    return plot_path, None
