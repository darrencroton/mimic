#!/usr/bin/env python

"""
Mimic Quiescent Fraction Plot

This module generates a plot showing the fraction of quiescent galaxies as a function of stellar mass.
"""

import numpy as np
from figures import AXIS_LABEL_SIZE, get_stellar_mass_label, setup_legend
from matplotlib.ticker import MultipleLocator
from output_utils import (
    check_required_fields,
    get_profile_axes,
    make_bin_edges,
    save_and_close_figure,
    setup_figure,
    validate_filtered_data,
)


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
    Create a quiescent fraction vs. stellar mass plot.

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
            - skip_message (str or None): Reason for skipping if validation failed
    """
    # Check required and optional fields
    success, optional, msg = check_required_fields(
        galaxies,
        required_fields=["StellarMass", "StarFormationRate"],
        optional_fields=["CentralMvir"],
        plot_name="Quiescent Fraction",
    )

    if not success:
        return None, f"Required fields missing: {msg}"

    # Extract necessary metadata
    hubble_h = metadata["hubble_h"]

    x_min, x_max, y_min, y_max = get_profile_axes(
        params, "quiescent_fraction", (9.5, 12.0), (0.0, 1.05)
    )

    # Define the sSFR cutoff for quiescent galaxies (same as in original code)
    sSFRcut = -11.0  # Log10 of specific SFR in yr^-1

    # Define the central halo mass (CentralMvir) threshold, log10 Msun, that splits satellites
    # into those in lower-mass and those in higher-mass halos
    groupscale = 13.0

    # Filter for galaxies with non-zero stellar mass
    w = np.where(galaxies.StellarMass > 0.0)[0]

    # Check if we have any galaxies to plot
    is_valid, skip_msg = validate_filtered_data(w, "Plot", verbose)
    if not is_valid:
        return None, skip_msg

    # NOW create the figure (only if validation passed)
    fig, ax = setup_figure()

    # Calculate required quantities for all selected galaxies - safely handle zeros
    StellarMass = np.log10(galaxies.StellarMass[w] * 1.0e10 / hubble_h)

    # Safely handle CentralMvir values (avoid log10 of zero/negative)
    if optional.get("CentralMvir", False):
        valid_mvir = galaxies.CentralMvir[w] > 0
        CentralMvir = np.full(len(w), np.nan)  # Initialize with NaN
        CentralMvir[valid_mvir] = np.log10(galaxies.CentralMvir[w][valid_mvir] * 1.0e10 / hubble_h)
    else:
        CentralMvir = np.full(len(w), np.nan)

    Type = galaxies.Type[w]

    # Safely calculate sSFR (avoid division by zero)
    sSFR = np.zeros(len(w))
    stellar_mass_phys = galaxies.StellarMass[w] * 1.0e10 / hubble_h
    nonzero_mass = stellar_mass_phys > 0

    if np.any(nonzero_mass):
        sfr = galaxies.StarFormationRate[w][nonzero_mass]
        sSFR[nonzero_mass] = sfr / stellar_mass_phys[nonzero_mass]

    # Bin over the same range as the display axis so a profile override reaches
    # the plotted lines, not just the canvas.
    min_range = x_min
    max_range = x_max
    interval = 0.1
    mass_bins = make_bin_edges(min_range, max_range, interval)
    nbins = len(mass_bins) - 1

    # Arrays to store results
    mass = []  # Bin centers
    fraction = []  # All galaxies
    central_fraction = []  # Central galaxies
    satellite_fraction = []  # Satellite galaxies
    satellite_fraction_lo = []  # Quiescent, CentralMvir < groupscale, of all satellites
    satellite_fraction_hi = []  # Quiescent, CentralMvir >= groupscale, of all satellites

    # Calculate fractions for each mass bin
    for i in range(nbins):
        # All galaxies in this mass bin
        this_bin_mask = (StellarMass >= mass_bins[i]) & (StellarMass < mass_bins[i + 1])
        this_bin_count = np.sum(this_bin_mask)

        if this_bin_count > 0:
            # Quiescent galaxies in this mass bin
            quiescent_mask = this_bin_mask & (sSFR < 10.0**sSFRcut)
            quiescent_count = np.sum(quiescent_mask)

            # Calculate fraction
            fraction.append(quiescent_count / this_bin_count)
        else:
            fraction.append(0.0)

        # Central galaxies in this mass bin
        central_bin_mask = this_bin_mask & (Type == 0)
        central_bin_count = np.sum(central_bin_mask)

        if central_bin_count > 0:
            # Quiescent central galaxies
            quiescent_central_mask = central_bin_mask & (sSFR < 10.0**sSFRcut)
            quiescent_central_count = np.sum(quiescent_central_mask)

            # Calculate fraction
            central_fraction.append(quiescent_central_count / central_bin_count)
        else:
            central_fraction.append(0.0)

        # Satellite galaxies in this mass bin
        satellite_bin_mask = this_bin_mask & (Type > 0)
        satellite_bin_count = np.sum(satellite_bin_mask)

        if satellite_bin_count > 0:
            # Quiescent satellite galaxies
            quiescent_satellite_mask = satellite_bin_mask & (sSFR < 10.0**sSFRcut)
            quiescent_satellite_count = np.sum(quiescent_satellite_mask)

            # Calculate fraction
            satellite_fraction.append(quiescent_satellite_count / satellite_bin_count)

            # For satellites, the original code used the count of ALL satellites as denominator
            # for both the satellite fraction and the lo/hi satellite fractions

            # Low-mass halo satellites
            low_mass_mask = satellite_bin_mask & (CentralMvir < groupscale)
            quiescent_low_mass_mask = low_mass_mask & (sSFR < 10.0**sSFRcut)
            quiescent_low_mass_count = np.sum(quiescent_low_mass_mask)

            # We use satellite_bin_count as the denominator (all satellites in this mass bin)
            # to ensure low + high fractions add up to the total satellite fraction
            satellite_fraction_lo.append(
                quiescent_low_mass_count / satellite_bin_count if satellite_bin_count > 0 else 0.0
            )

            # High-mass halo satellites
            high_mass_mask = satellite_bin_mask & (CentralMvir >= groupscale)
            quiescent_high_mass_mask = high_mass_mask & (sSFR < 10.0**sSFRcut)
            quiescent_high_mass_count = np.sum(quiescent_high_mass_mask)

            # Same denominator as above for consistency
            satellite_fraction_hi.append(
                quiescent_high_mass_count / satellite_bin_count if satellite_bin_count > 0 else 0.0
            )
        else:
            satellite_fraction.append(0.0)
            satellite_fraction_lo.append(0.0)
            satellite_fraction_hi.append(0.0)

        # Store the mass bin center
        mass.append((mass_bins[i] + mass_bins[i + 1]) / 2.0)

    # Convert to numpy arrays
    mass = np.array(mass)
    fraction = np.array(fraction)
    central_fraction = np.array(central_fraction)
    satellite_fraction = np.array(satellite_fraction)
    satellite_fraction_lo = np.array(satellite_fraction_lo)
    satellite_fraction_hi = np.array(satellite_fraction_hi)

    # Print some debug information if verbose mode is enabled
    if verbose:
        print(f"Quiescent Fraction plot debug:")
        print(f"  Total number of galaxies: {len(w)}")
        print(f"  Number of mass bins: {nbins}")
        print(f"  Stellar mass range: {min(StellarMass):.2f} to {max(StellarMass):.2f}")

    # Plot the fractions
    # All galaxies
    mask = fraction > 0
    if np.any(mask):
        ax.plot(mass[mask], fraction[mask], "k-", label="All", gid="model")

    # Central galaxies
    mask = central_fraction > 0
    if np.any(mask):
        ax.plot(mass[mask], central_fraction[mask], "b-", label="Centrals", gid="model")

    # Satellite galaxies
    mask = satellite_fraction > 0
    if np.any(mask):
        ax.plot(mass[mask], satellite_fraction[mask], "r-", label="Satellites", gid="model")

    # Quiescent satellites in halos below the group scale, as a share of ALL satellites in the bin
    mask = satellite_fraction_lo > 0
    if np.any(mask):
        ax.plot(
            mass[mask],
            satellite_fraction_lo[mask],
            "r--",
            label=r"Satellites in $M_{\rm vir} < 10^{13}\,M_\odot$ halos (of all satellites)",
            linewidth=0.8,
            gid="model",
        )

    # Quiescent satellites in halos at or above the group scale, as a share of ALL satellites in
    # the bin; this curve and the one above sum to the all-satellites curve
    mask = satellite_fraction_hi > 0
    if np.any(mask):
        ax.plot(
            mass[mask],
            satellite_fraction_hi[mask],
            "r-",
            label=r"Satellites in $M_{\rm vir} \geq 10^{13}\,M_\odot$ halos (of all satellites)",
            linewidth=0.8,
            dashes=[8, 3],
            gid="model",
        )

    # Customize the plot
    ax.set_xlabel(get_stellar_mass_label(), fontsize=AXIS_LABEL_SIZE)
    ax.set_ylabel(r"Quiescent Fraction", fontsize=AXIS_LABEL_SIZE)

    # Set the x and y axis minor ticks
    ax.xaxis.set_minor_locator(MultipleLocator(0.1))
    ax.yaxis.set_minor_locator(MultipleLocator(0.05))

    # Set axis limits - matching the original plot
    ax.set_xlim(x_min, x_max)
    ax.set_ylim(y_min, y_max)

    # Add consistently styled legend
    setup_legend(ax, loc="upper left")

    # Save and close the figure
    plot_path = save_and_close_figure(fig, output_dir, "QuiescentFraction", output_format, verbose)
    return plot_path, None
