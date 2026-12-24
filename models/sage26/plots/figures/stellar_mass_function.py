#!/usr/bin/env python3

"""
Mimic Stellar Mass Function Plot

This module generates a stellar mass function plot from Mimic galaxy data.
Requires: StellarMass property (from galaxy physics modules)

The passive and star-forming curves split galaxies at a specific star formation rate of
10^SSFR_CUT yr^-1; they are drawn only when StarFormationRate is available.
"""

import sys
from pathlib import Path

import numpy as np
from figures import AXIS_LABEL_SIZE, get_mass_function_labels, get_stellar_mass_label, setup_legend
from matplotlib.ticker import MultipleLocator
from output_utils import (
    calculate_mass_function,
    check_field_has_values,
    check_required_fields,
    get_profile_axes,
    save_and_close_figure,
    setup_figure,
    validate_filtered_data,
)

# The observational tables live in the repository's observations/ directory, four levels above
# models/<model>/plots/figures/. Finding it from this file's path means a model package outside
# the repository (ModelPath) does not find it: the import then fails.
sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "observations"))

from mimic_observations import convert_density, convert_log_mass, read_table  # noqa: E402

# Physical limits for stellar mass functions
STELLAR_MASS_MAX = 13.0  # log10(Msun) - maximum stellar mass
BINWIDTH_DEX = 0.1  # Standard bin width in dex
PLOT_XLIM = (8.0, 12.5)  # Plot x-axis limits
PLOT_YLIM = (1.0e-6, 1.0e-1)  # Plot y-axis limits
SSFR_CUT = -11.0  # log10(sSFR/yr^-1) cut: passive below, star-forming at or above
BALDRY_TABLE_H = 0.7  # The h of the Baldry et al. (2008) table (H0 = 70)
BALDRY_SALPETER_SHIFT_DEX = 0.26  # Kroupa/Chabrier to Salpeter (Mutch, Poole & Croton 2013)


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
    Create a stellar mass function plot.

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
    # Extract necessary metadata
    hubble_h = metadata["hubble_h"]

    mass_min, mass_max, y_min, y_max = get_profile_axes(
        params, "stellar_mass_function", PLOT_XLIM, PLOT_YLIM, log_y=True
    )

    # Get WhichIMF from the parameters if available
    whichimf = 1  # Default to Chabrier
    if params and "WhichIMF" in params:
        whichimf = int(params["WhichIMF"])

    # Check for required and optional fields
    success, optional, msg = check_required_fields(
        galaxies,
        required_fields=["StellarMass"],
        optional_fields=["StarFormationRate"],
        plot_name="Stellar Mass Function",
    )

    if not success:
        return None, f"Required fields missing: {msg}"

    # Field-level validation: Check if StellarMass has any non-zero values
    has_values, count, msg = check_field_has_values(
        galaxies.StellarMass, "StellarMass", threshold=0.0
    )
    if not has_values:
        return None, f"Field validation failed: {msg}"

    # Select all galaxies with valid stellar mass
    w = np.where(galaxies.StellarMass > 0.0)[0]

    # Filter-level validation: Check if filtering produced results
    is_valid, skip_msg = validate_filtered_data(w, "Stellar Mass Function", verbose)
    if not is_valid:
        return None, skip_msg

    # NOW create the figure (only if validation passed)
    fig, ax = setup_figure()

    mass = np.log10(galaxies.StellarMass[w] * 1.0e10 / hubble_h)

    # Check if we have SFR for the passive/star-forming split
    has_sfr = optional.get("StarFormationRate", False)

    # Calculate specific SFR for the passive/star-forming split (if SFR properties available)
    if has_sfr:
        sfr = galaxies.StarFormationRate[w]
        stellar_mass = galaxies.StellarMass[w] * 1.0e10 / hubble_h
        ssfr = sfr / stellar_mass

    # Calculate mass function
    xaxis, smf = calculate_mass_function(
        mass, volume, hubble_h, BINWIDTH_DEX, mass_min, STELLAR_MASS_MAX
    )

    # Print debugging info
    if verbose:
        print(f"  mi={mass_min}, ma={STELLAR_MASS_MAX}")
        print(f"  min mass={min(mass)}, max mass={max(mass)}")
        print(f"  volume={volume}, hubble_h={hubble_h}")
        print(f"  whichimf={whichimf}")
        print(f"  has_sfr={has_sfr}")

    # Plot stellar mass function
    ax.plot(xaxis, smf, "k-", label="Model - All", gid="model")

    # Add the passive/star-forming split if SFR properties are available
    if has_sfr:
        # Passive galaxies, sSFR below the cut
        w_red = np.where(ssfr < 10.0**SSFR_CUT)[0]
        mass_red = mass[w_red]
        _, smf_red = calculate_mass_function(
            mass_red, volume, hubble_h, BINWIDTH_DEX, mass_min, STELLAR_MASS_MAX
        )

        # Star-forming galaxies, sSFR at or above the cut
        w_blue = np.where(ssfr >= 10.0**SSFR_CUT)[0]
        mass_blue = mass[w_blue]
        _, smf_blue = calculate_mass_function(
            mass_blue, volume, hubble_h, BINWIDTH_DEX, mass_min, STELLAR_MASS_MAX
        )

        # Plot the passive and star-forming populations
        ax.plot(xaxis, smf_red, "r:", lw=2, label="Model - Passive", gid="model")
        ax.plot(xaxis, smf_blue, "b:", lw=2, label="Model - Star-forming", gid="model")

    # Baldry, Glazebrook & Driver (2008), MNRAS 388, 945: the field stellar mass function at
    # 0.0033 < z < 0.05, from the authors' data file. The band runs from phi_min to phi_max, the
    # range over the stellar mass estimates (phi_max renormalised by 1.13 to z < 0.1), the band
    # SAGE drew. Each galaxy's log M is the mean of its Kroupa and Chabrier estimates, and every
    # value assumes H0 = 70 (table_h 0.7): the conversions take them to the run's h.
    baldry_table, _ = read_table("baldry2008_smf")
    baldry_log_mass, baldry_phi_min, baldry_phi_max = (
        baldry_table[name].astype(np.float32) for name in ("log10_mass", "phi_min", "phi_max")
    )

    # Chabrier (WhichIMF 1): no IMF shift. Salpeter (WhichIMF 0): +0.26 dex, the
    # Kroupa/Chabrier-to-Salpeter shift of Mutch, Poole & Croton (2013).
    imf_shift_dex = BALDRY_SALPETER_SHIFT_DEX if whichimf == 0 else 0.0
    # An invalid hubble_h raises ValueError.
    baldry_xval = convert_log_mass(
        baldry_log_mass, -2, hubble_h, table_h=BALDRY_TABLE_H, imf_shift_dex=imf_shift_dex
    )
    baldry_yvalU = convert_density(baldry_phi_max, 3, hubble_h, table_h=BALDRY_TABLE_H)
    baldry_yvalL = convert_density(baldry_phi_min, 3, hubble_h, table_h=BALDRY_TABLE_H)

    # Plot observational data with uncertainty band
    ax.fill_between(baldry_xval, baldry_yvalU, baldry_yvalL, facecolor="purple", alpha=0.25)

    # Add a legend entry for Baldry data
    ax.plot([], [], color="purple", alpha=0.3, lw=8, label="Baldry et al. 2008 (z<0.05)")

    # Customize the plot
    ax.set_yscale("log")
    ax.set_xlim(mass_min, mass_max)
    ax.set_ylim(y_min, y_max)
    ax.xaxis.set_minor_locator(MultipleLocator(BINWIDTH_DEX))

    # Set labels with larger font sizes
    ax.set_ylabel(get_mass_function_labels(), fontsize=AXIS_LABEL_SIZE)
    ax.set_xlabel(get_stellar_mass_label(), fontsize=AXIS_LABEL_SIZE)

    # Add consistently styled legend
    setup_legend(ax, loc="lower left")

    # Save and close the figure
    plot_path = save_and_close_figure(
        fig, output_dir, "StellarMassFunction", output_format, verbose
    )
    return plot_path, None
