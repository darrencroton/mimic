#!/usr/bin/env python3

"""
Mimic SHAM Black Hole Mass Function Plot

The mass function of the matched black holes (BlackHoleMassStatus == 1) against the run's target.
matched_mass_function.py evaluates the target as sham_match_black_hole_mass does: a double
Schechter function from ShamBlackHoleTargetLogMassFloor, marked by a dotted line, or the table of
ShamBlackHoleMassTargetTable over its own masses at the redshift the module reads it at. A table
that cannot be read is named in the legend. A run without assigned black holes skips the figure.
Requires: BlackHoleMass and BlackHoleMassStatus.
"""

import numpy as np
from figures import (
    AXIS_LABEL_SIZE,
    get_black_hole_mass_label,
    get_mass_function_labels,
    setup_legend,
)
from figures.matched_mass_function import (
    BINWIDTH_DEX,
    BLACK_HOLE_MASS,
    draw_model,
    draw_target,
    read_target,
)
from matplotlib.ticker import MultipleLocator
from output_utils import (
    check_required_fields,
    get_profile_axes,
    save_and_close_figure,
    setup_figure,
    validate_filtered_data,
)

PLOT_XLIM = (5.5, 10.5)  # log10(M_BH/Msun) at the simulation's h
PLOT_YLIM = (1.0e-8, 1.0e-1)  # comoving Mpc^-3 dex^-1 at the simulation's h

# SHAM_STATUS_ASSIGNED, the status of a row that was given a mass
ASSIGNED = 1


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
    Create a black hole mass function plot.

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
    hubble_h = metadata["hubble_h"]

    mass_min, mass_max, y_min, y_max = get_profile_axes(
        params, "black_hole_mass_function", PLOT_XLIM, PLOT_YLIM, log_y=True
    )

    success, _, msg = check_required_fields(
        galaxies,
        required_fields=["BlackHoleMass", "BlackHoleMassStatus"],
        plot_name="SHAM Black Hole Mass Function",
    )
    if not success:
        return None, f"Required fields missing: {msg}"

    w = np.where((galaxies.BlackHoleMassStatus == ASSIGNED) & (galaxies.BlackHoleMass > 0.0))[0]
    is_valid, skip_msg = validate_filtered_data(w, "SHAM Black Hole Mass Function", verbose)
    if not is_valid:
        return None, (
            f"{skip_msg}: no row has BlackHoleMassStatus = 1 and BlackHoleMass > 0; "
            "check that the run lists sham_match_black_hole_mass and that it assigned a mass"
        )

    target, missing = read_target(params, BLACK_HOLE_MASS, hubble_h, metadata.get("redshift"))
    if missing:
        return None, f"Target parameters missing from modules.parameters: {', '.join(missing)}"

    fig, ax = setup_figure()
    mass = np.log10(galaxies.BlackHoleMass[w] * 1.0e10 / hubble_h)

    draw_target(ax, target)
    draw_model(
        ax,
        mass,
        volume,
        hubble_h,
        mass_min,
        mass_max,
        "Model (BlackHoleMassStatus = 1)",
        verbose,
    )

    ax.set_yscale("log")
    ax.set_xlim(mass_min, mass_max)
    ax.set_ylim(y_min, y_max)
    ax.xaxis.set_minor_locator(MultipleLocator(BINWIDTH_DEX))
    ax.set_ylabel(get_mass_function_labels(), fontsize=AXIS_LABEL_SIZE)
    ax.set_xlabel(get_black_hole_mass_label(), fontsize=AXIS_LABEL_SIZE)
    setup_legend(ax, loc="lower left")

    plot_path = save_and_close_figure(
        fig, output_dir, "BlackHoleMassFunction", output_format, verbose
    )
    return plot_path, None
