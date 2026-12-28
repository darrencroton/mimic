#!/usr/bin/env python3

"""
Mimic Metallicity Plot

This module generates a plot showing the gas-phase metallicity vs. stellar mass for Mimic galaxy data.
"""

import random

import numpy as np
from figures import AXIS_LABEL_SIZE, get_stellar_mass_label, setup_legend
from matplotlib.ticker import MultipleLocator
from output_utils import (
    check_field_has_values,
    check_required_fields,
    get_profile_axes,
    save_and_close_figure,
    select_scatter_sample,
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
    Create a metallicity vs. stellar mass plot.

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
    # Check for required fields
    success, optional, msg = check_required_fields(
        galaxies,
        required_fields=["ColdGas", "MetalsColdGas", "StellarMass"],
        plot_name="Metallicity",
    )

    if not success:
        return None, f"Required fields missing: {msg}"

    # Field-level validation: Check if MetalsColdGas has any non-zero values
    # This catches the case where metal enrichment hasn't occurred yet
    has_metals, count, msg = check_field_has_values(
        galaxies.MetalsColdGas, "MetalsColdGas", threshold=0.0
    )
    if not has_metals:
        return None, f"Field validation failed: {msg}"

    # Field-level validation: Check if ColdGas has any non-zero values
    has_gas, count, msg = check_field_has_values(galaxies.ColdGas, "ColdGas", threshold=0.0)
    if not has_gas:
        return None, f"Field validation failed: {msg}"

    # Field-level validation: Check if StellarMass has any non-zero values.
    # threshold=0.0 (not a resolution-tied literal) since the real mass floor is the
    # profile's x_min, applied below.
    has_mass, count, msg = check_field_has_values(
        galaxies.StellarMass, "StellarMass", threshold=0.0
    )
    if not has_mass:
        return None, f"Field validation failed: {msg}"

    # Set random seed for reproducibility when sampling points
    random.seed(2222)

    # Extract necessary metadata
    hubble_h = metadata["hubble_h"]

    x_min, x_max, y_min, y_max = get_profile_axes(params, "metallicity", (8.0, 12.0), (8.0, 9.5))

    # Get WhichIMF from parameters
    whichimf = 1  # Default to Chabrier
    if "WhichIMF" in params:
        whichimf = int(params["WhichIMF"])

    # Maximum number of points to plot (for better performance and readability)
    dilute = 7500

    # First filter for valid mass values - avoid division by zero. Index into
    # the reduced candidate set from here on, not the full galaxy population.
    valid_mass = (
        (galaxies.Type == 0)
        & (galaxies.StellarMass > 0.0)
        & (galaxies.ColdGas > 0.0)
        & (galaxies.MetalsColdGas > 0.0)
    )
    candidates = np.where(valid_mass)[0]
    cold_gas = galaxies.ColdGas[candidates]
    stellar = galaxies.StellarMass[candidates]
    metals = galaxies.MetalsColdGas[candidates]

    gas_fraction = cold_gas / (stellar + cold_gas)
    log_stellar_mass = np.log10(stellar * 1.0e10 / hubble_h)

    # Floor at the display axis's x_min, not an absolute-mass literal, so a
    # profile override reaches the plotted points, not just the canvas.
    keep_mask = (gas_fraction > 0.1) & (log_stellar_mass >= x_min)
    stellar_mass = log_stellar_mass[keep_mask]
    # Metallicity in units of solar (Z_solar = 0.02), computed for every
    # candidate before restricting to the display box and diluting -- it must
    # be known to tell which points are actually inside the box.
    metallicity = np.log10((metals[keep_mask] / cold_gas[keep_mask]) / 0.02) + 9.0

    # Filter-level validation: Check if filtering produced results
    is_valid, skip_msg = validate_filtered_data(stellar_mass, "Metallicity", verbose)
    if not is_valid:
        return None, skip_msg

    # Restrict to the display box before diluting, so the dilution budget is
    # spent on points that will actually be visible.
    keep = select_scatter_sample(stellar_mass, metallicity, x_min, x_max, y_min, y_max, dilute)
    stellar_mass = stellar_mass[keep]
    metallicity = metallicity[keep]

    is_valid, skip_msg = validate_filtered_data(stellar_mass, "Metallicity", verbose)
    if not is_valid:
        return None, skip_msg

    # NOW create the figure (only if validation passed)
    fig, ax = setup_figure()

    # Print some debug information if verbose mode is enabled
    if verbose:
        print(f"Metallicity plot debug:")
        print(f"  Number of galaxies plotted: {len(stellar_mass)}")
        print(f"  Stellar mass range: {min(stellar_mass):.2f} to {max(stellar_mass):.2f}")
        print(f"  Metallicity range: {min(metallicity):.3f} to {max(metallicity):.3f}")
        print(f"  WhichIMF: {whichimf}")

    # Plot the galaxy data
    ax.scatter(
        stellar_mass,
        metallicity,
        marker="o",
        s=1,
        c="k",
        alpha=0.5,
        label="Model galaxies",
        gid="model",
    )

    # Add Tremonti et al. 2003 observational relation
    # Relation: 12 + log(O/H) = -1.492 + 1.847*log(M*) - 0.08026*log(M*)^2
    # Original relation is for Kroupa IMF, need to convert
    # Span 1 dex beyond the display axis so the curve still covers it after the
    # IMF shift.
    mass_range = np.arange(x_min - 1.0, x_max + 1.0, 0.1)
    tremonti_Z = -1.492 + 1.847 * mass_range - 0.08026 * mass_range * mass_range

    if whichimf == 0:
        # Convert from Kroupa IMF to Salpeter IMF (+0.176 dex)
        adjusted_mass = np.log10((10**mass_range) * 1.5)
        ax.plot(adjusted_mass, tremonti_Z, "b-", lw=2.0, label="Tremonti et al. 2003")
    elif whichimf == 1:
        # Convert from Kroupa IMF to Chabrier IMF (+0.176 dex, then -0.26 dex)
        adjusted_mass = np.log10((10**mass_range) * 1.5 / 1.8)
        ax.plot(adjusted_mass, tremonti_Z, "b-", lw=2.0, label="Tremonti et al. 2003")

    # Customize the plot
    ax.set_xlabel(get_stellar_mass_label(), fontsize=AXIS_LABEL_SIZE)
    ax.set_ylabel(r"12 + log$_{10}$[O/H]", fontsize=AXIS_LABEL_SIZE)

    # Set the x and y axis minor ticks
    ax.xaxis.set_minor_locator(MultipleLocator(0.5))
    ax.yaxis.set_minor_locator(MultipleLocator(0.1))

    # Set axis limits - matching the original plot
    ax.set_xlim(x_min, x_max)
    ax.set_ylim(y_min, y_max)

    # Add consistently styled legend
    setup_legend(ax, loc="lower right")

    # Save and close the figure
    plot_path = save_and_close_figure(fig, output_dir, "Metallicity", output_format, verbose)
    return plot_path, None
