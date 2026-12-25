#!/usr/bin/env python3

"""
Mimic Velocity Distribution Plot

This module generates a plot showing the distribution of the line-of-sight and x, y and z
components of galaxy peculiar velocities, each divided by H0 = 100 h km/s/Mpc so that the axis is a
distance in Mpc.
"""

import numpy as np
from figures import AXIS_LABEL_SIZE, setup_legend
from matplotlib.ticker import MultipleLocator
from output_utils import (
    check_required_fields,
    get_profile_axes,
    make_bin_edges,
    save_and_close_figure,
    setup_figure,
)

# Width asked of a bin [Mpc]; make_bin_edges() fits whole bins into the axis
BIN_WIDTH_MPC = 0.5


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
    Create a velocity distribution plot.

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
    del volume

    success, _, msg = check_required_fields(
        galaxies, required_fields=["Pos", "Vel"], plot_name="Velocity Distribution"
    )

    if not success:
        return None, f"Required fields missing: {msg}"

    hubble_h = metadata["hubble_h"]

    # Set up histogram binning
    x_min, x_max, y_min, y_max = get_profile_axes(
        params, "velocity_distribution", (-40.0, 40.0), (1e-5, 0.5), log_y=True
    )
    edges = make_bin_edges(x_min, x_max, BIN_WIDTH_MPC)
    bin_width = edges[1] - edges[0]
    bin_centers = 0.5 * (edges[:-1] + edges[1:])

    pos_x = galaxies.Pos[:, 0] / hubble_h  # Convert to Mpc
    pos_y = galaxies.Pos[:, 1] / hubble_h
    pos_z = galaxies.Pos[:, 2] / hubble_h

    vel_x = galaxies.Vel[:, 0]  # km/s
    vel_y = galaxies.Vel[:, 1]
    vel_z = galaxies.Vel[:, 2]

    # Calculate line-of-sight distance and velocity
    # For line-of-sight, we use the position vector from the origin
    dist_los = np.sqrt(pos_x**2 + pos_y**2 + pos_z**2)

    # Skip galaxies with zero distance (to avoid division by zero)
    valid_galaxies = dist_los > 0.0

    if not np.any(valid_galaxies):
        msg = "No galaxies found with valid positions"
        return None, msg

    fig, ax = setup_figure()

    # Get line-of-sight velocity: v·r/|r| (projection of velocity onto position)
    pos_x = pos_x[valid_galaxies]
    pos_y = pos_y[valid_galaxies]
    pos_z = pos_z[valid_galaxies]
    vel_x = vel_x[valid_galaxies]
    vel_y = vel_y[valid_galaxies]
    vel_z = vel_z[valid_galaxies]
    dist_los = dist_los[valid_galaxies]

    # Line-of-sight velocity
    vel_los = (pos_x * vel_x + pos_y * vel_y + pos_z * vel_z) / dist_los

    tot_gals = len(pos_x)

    if verbose:
        print(f"  Number of galaxies: {tot_gals}")
        print(f"  Line-of-sight velocity range: {min(vel_los):.2f} to {max(vel_los):.2f} km/s")
        print(f"  X velocity range: {min(vel_x):.2f} to {max(vel_x):.2f} km/s")

    # Create histograms for each velocity component
    # Line-of-sight velocity
    counts_los, _ = np.histogram(vel_los / (hubble_h * 100.0), bins=edges)
    ax.plot(
        bin_centers,
        counts_los / bin_width / tot_gals,
        "k-",
        lw=2,
        label="line-of-sight",
    )

    # X velocity component
    counts_x, _ = np.histogram(vel_x / (hubble_h * 100.0), bins=edges)
    ax.plot(bin_centers, counts_x / bin_width / tot_gals, "r-", lw=1.5, label="x-velocity")

    # Y velocity component
    counts_y, _ = np.histogram(vel_y / (hubble_h * 100.0), bins=edges)
    ax.plot(bin_centers, counts_y / bin_width / tot_gals, "g-", lw=1.5, label="y-velocity")

    # Z velocity component
    counts_z, _ = np.histogram(vel_z / (hubble_h * 100.0), bins=edges)
    ax.plot(bin_centers, counts_z / bin_width / tot_gals, "b-", lw=1.5, label="z-velocity")

    ax.set_yscale("log")

    ax.set_xlabel(r"Velocity / H$_0$ [Mpc]", fontsize=AXIS_LABEL_SIZE)
    ax.set_ylabel(r"Probability density [Mpc$^{-1}$]", fontsize=AXIS_LABEL_SIZE)

    ax.xaxis.set_minor_locator(MultipleLocator(5))

    ax.set_xlim(x_min, x_max)
    ax.set_ylim(y_min, y_max)

    setup_legend(ax, loc="upper left")

    plot_path = save_and_close_figure(
        fig, output_dir, "VelocityDistribution", output_format, verbose
    )
    return plot_path, None
