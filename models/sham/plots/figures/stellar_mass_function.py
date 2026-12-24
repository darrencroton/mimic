#!/usr/bin/env python3

"""
Mimic SHAM Stellar Mass Function Plot

The stellar mass function of the SHAM sample (ShamGhost == 0) against the run's target, with
the Baldry et al. (2008) z < 0.05 band for context. matched_mass_function.py evaluates the target
as sham_match_stellar_mass does: a double Schechter function from ShamTargetLogMassFloor, marked
by a dotted line, or the table of ShamStellarMassTargetTable over its own masses at the redshift
the module reads it at. A table that cannot be read is named in the legend.
Requires: StellarMass and ShamGhost.
"""

import sys
from pathlib import Path

import numpy as np
from figures import (
    AXIS_LABEL_SIZE,
    SAMPLE_LABEL,
    get_mass_function_labels,
    get_stellar_mass_label,
    setup_legend,
)
from figures.matched_mass_function import (
    BINWIDTH_DEX,
    STELLAR_MASS,
    draw_model,
    draw_target,
    read_target,
)
from matplotlib.ticker import MultipleLocator
from output_utils import (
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
PLOT_XLIM = (7.5, 12.5)  # Plot x-axis limits; below the shipped mass floor so it shows
PLOT_YLIM = (1.0e-6, 1.0e-1)  # Plot y-axis limits
BALDRY_TABLE_H = 0.7  # The h of the Baldry et al. (2008) table (H0 = 70)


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

    target, missing = read_target(params, STELLAR_MASS, hubble_h, metadata.get("redshift"))
    if missing:
        return None, f"Target parameters missing from modules.parameters: {', '.join(missing)}"

    success, _, msg = check_required_fields(
        galaxies,
        required_fields=["StellarMass", "ShamGhost"],
        plot_name="SHAM Stellar Mass Function",
    )
    if not success:
        return None, f"Required fields missing: {msg}"

    # Field-level validation: Check if StellarMass has any non-zero values
    has_values, count, msg = check_field_has_values(
        galaxies.StellarMass, "StellarMass", threshold=0.0
    )
    if not has_values:
        return None, f"Field validation failed: {msg}"

    # The sample: ranked members only (ShamGhost == 0), which carry a positive stellar mass.
    w = np.where((galaxies.ShamGhost == 0) & (galaxies.StellarMass > 0.0))[0]

    # Filter-level validation: Check if filtering produced results
    is_valid, skip_msg = validate_filtered_data(w, "SHAM Stellar Mass Function", verbose)
    if not is_valid:
        return None, skip_msg

    # NOW create the figure (only if validation passed)
    fig, ax = setup_figure()

    mass = np.log10(galaxies.StellarMass[w] * 1.0e10 / hubble_h)

    draw_target(ax, target)
    draw_model(
        ax,
        mass,
        volume,
        hubble_h,
        mass_min,
        STELLAR_MASS_MAX,
        "Model (" + SAMPLE_LABEL + ")",
        verbose,
    )

    # Baldry, Glazebrook & Driver (2008), MNRAS 388, 945: the field stellar mass function at
    # 0.0033 < z < 0.05, from the authors' data file. The band runs from phi_min to phi_max, the
    # range over the stellar mass estimates (phi_max renormalised by 1.13 to z < 0.1). The masses
    # are the mean of Kroupa and Chabrier estimates, compared with the Chabrier target with no IMF
    # shift, and every value assumes H0 = 70 (table_h 0.7): the conversions take them to the
    # run's h.
    baldry_table, _ = read_table("baldry2008_smf")
    baldry_log_mass, baldry_phi_min, baldry_phi_max = (
        baldry_table[name].astype(np.float32) for name in ("log10_mass", "phi_min", "phi_max")
    )
    baldry_xval = convert_log_mass(baldry_log_mass, -2, hubble_h, table_h=BALDRY_TABLE_H)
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
    setup_legend(ax, loc=(0.13, 0.02))  # right of the mass floor line at 8.0

    # Save and close the figure
    plot_path = save_and_close_figure(
        fig, output_dir, "StellarMassFunction", output_format, verbose
    )
    return plot_path, None
