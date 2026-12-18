#!/usr/bin/env python3

"""
SAGE26 Central and Satellite Counts Plot

The average number of central galaxies and of satellite galaxies (orphans included) over the
snapshots in each of the fifteen redshift bins of ``Z_BINS``, as pairs of bars, the centrals in a
solid colour and the satellites lighter. The legend names the two populations; the colour of a pair
follows its redshift bin, which the horizontal axis labels.

Requires: Type

Fields read (units): Type (0 central, 1 satellite, 2 orphan; a Type of 1 or more is a satellite).

Snapshots: those with a redshift in each bin of ``Z_BINS``, chosen through ``snapshots_in_z_range``;
snapshot 63 (z = 0) falls in none. The bar of a bin with no snapshot is not drawn, and a bin may
hold a single snapshot.
"""

import matplotlib.pyplot as plt
import numpy as np
from figures import AXIS_LABEL_SIZE, setup_legend
from figures._snapshot_selection import Z_BINS, snapshots_in_z_range
from matplotlib.patches import Patch
from output_utils import (
    check_required_fields,
    get_profile_axes,
    save_and_close_figure,
    setup_figure,
)


def count_centrals_and_satellites(types):
    """
    Return the numbers of central and satellite galaxies.

    The centrals are `np.sum(types == 0)` and the satellites `np.sum(types >= 1)`: orphans (Type 2)
    are counted as satellites.
    """
    return np.sum(types == 0), np.sum(types >= 1)


def plot(snapshots, params, output_dir="plots", output_format=".png", verbose=False):
    """
    Create the central and satellite counts plot.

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
        return None, "No snapshot data available for the central and satellite counts plot"
    first_snap = next(iter(snapshots.values()))

    success, _, msg = check_required_fields(
        first_snap[0], required_fields=["Type"], plot_name="Central Satellite Counts"
    )
    if not success:
        return None, f"Required fields missing: {msg}"

    # Cividis
    colors = plt.cm.cividis(np.linspace(0.1, 0.9, len(Z_BINS)))

    fig, ax = setup_figure(figsize=(10, 7))

    for i, (z_min, z_max) in enumerate(Z_BINS):
        snap_indices = snapshots_in_z_range(snapshots, z_min, z_max)
        if len(snap_indices) == 0:
            continue

        central_counts = []
        satellite_counts = []
        for snap in snap_indices:
            n_central, n_satellite = count_centrals_and_satellites(snapshots[snap][0].Type)
            central_counts.append(n_central)
            satellite_counts.append(n_satellite)

        central_mean = np.mean(central_counts)
        satellite_mean = np.mean(satellite_counts)
        ax.bar(
            i - 0.15,
            central_mean,
            width=0.3,
            color=colors[i],
            gid="model",
        )
        ax.bar(
            i + 0.15,
            satellite_mean,
            width=0.3,
            color=colors[i],
            alpha=0.5,
            gid="model",
        )

    # The upper limit is 1.1 times the autoscaled top
    x_min, x_max, y_min, y_max = get_profile_axes(
        params,
        "central_satellite_counts",
        (-0.5, len(Z_BINS) - 0.5),
        (0, 1.1 * max(ax.get_ylim())),
    )
    ax.set_xlim(x_min, x_max)
    ax.set_ylim(y_min, y_max)
    ax.set_xticks(range(len(Z_BINS)))
    ax.set_xticklabels(
        [f"{z_min:.1f}-{z_max:.1f}" for z_min, z_max in Z_BINS], rotation=45, ha="right"
    )
    ax.set_xlabel("Redshift bin", fontsize=AXIS_LABEL_SIZE)
    ax.set_ylabel("Average number per snapshot", fontsize=AXIS_LABEL_SIZE)
    # The bars carry the colour of their redshift bin, so the legend uses neutral patches
    setup_legend(
        ax,
        loc="upper right",
        handles=[
            Patch(facecolor="0.3", label="Centrals"),
            Patch(facecolor="0.3", alpha=0.5, label="Satellites (orphans included)"),
        ],
    )

    fig.tight_layout()
    plot_path = save_and_close_figure(
        fig, output_dir, "CentralSatelliteCounts", output_format, verbose
    )
    return plot_path, None
