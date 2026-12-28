#!/usr/bin/env python3

"""
SAGE26 Quenched Central and Satellite Counts Plot

The average number of quenched central galaxies and of quenched satellite galaxies (orphans
included) over the snapshots in each of the fifteen redshift bins of ``Z_BINS``, as pairs of bars,
the centrals in a solid colour and the satellites lighter. The legend names the two populations; the
colour of a pair follows its redshift bin, which the horizontal axis labels.

Requires: StellarMass, SfrDisk, SfrBulge, Type

Fields read (units): StellarMass (1e10 Msun/h, converted to Msun: x 1e10 / hubble_h), SfrDisk and SfrBulge (Msun/yr; the rate is their sum) and Type (0 central, 1 or more
satellite). A galaxy is quenched when its specific star formation rate is below 10^sSFRcut per year,
sSFRcut = -11.0. A galaxy with no stellar mass has a specific rate of infinity or NaN and is never
quenched.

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

# log10 of the specific star formation rate [1/yr] dividing quiescent from star-forming galaxies
SSFR_CUT = -11.0


def count_quenched(types, sfr_total, stellar_mass):
    """
    Return the numbers of quenched central and quenched satellite galaxies.

    A galaxy is quenched when `sfr_total / stellar_mass < 10.0**SSFR_CUT`, the stellar mass in Msun.
    The centrals counted are `np.sum((types == 0) & quenched)` and the satellites `np.sum((types >=
    1) & quenched)`: orphans (Type 2) are counted as satellites.
    """
    with np.errstate(divide="ignore", invalid="ignore"):
        sfr_per_mass = sfr_total / stellar_mass
    quenched = sfr_per_mass < 10.0**SSFR_CUT
    return np.sum((types == 0) & quenched), np.sum((types >= 1) & quenched)


def plot(snapshots, params, output_dir="plots", output_format=".png", verbose=False):
    """
    Create the quenched central and satellite counts plot.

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
        return None, "No snapshot data available for the quenched counts plot"
    first_snap = next(iter(snapshots.values()))

    success, _, msg = check_required_fields(
        first_snap[0],
        required_fields=["StellarMass", "SfrDisk", "SfrBulge", "Type"],
        plot_name="Quenched Central Satellite Counts",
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

        quenched_central_counts = []
        quenched_satellite_counts = []
        for snap in snap_indices:
            galaxies, _volume, metadata = snapshots[snap]
            hubble_h = metadata["hubble_h"]
            sfr_total = galaxies.SfrDisk + galaxies.SfrBulge
            stellar_mass = galaxies.StellarMass * 1.0e10 / hubble_h
            n_central, n_satellite = count_quenched(galaxies.Type, sfr_total, stellar_mass)
            quenched_central_counts.append(n_central)
            quenched_satellite_counts.append(n_satellite)

        central_mean = np.mean(quenched_central_counts)
        satellite_mean = np.mean(quenched_satellite_counts)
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
        "quenched_central_satellite_counts",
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
    ax.set_ylabel("Average number quenched per snapshot", fontsize=AXIS_LABEL_SIZE)
    # The bars carry the colour of their redshift bin, so the legend uses neutral patches
    setup_legend(
        ax,
        loc="upper right",
        handles=[
            Patch(facecolor="0.3", label="Quenched centrals"),
            Patch(facecolor="0.3", alpha=0.5, label="Quenched satellites (orphans included)"),
        ],
    )

    fig.tight_layout()
    plot_path = save_and_close_figure(
        fig, output_dir, "QuenchedCentralSatelliteCounts", output_format, verbose
    )
    return plot_path, None
