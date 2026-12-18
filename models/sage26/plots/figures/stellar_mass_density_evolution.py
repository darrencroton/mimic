#!/usr/bin/env python3

"""
Mimic Stellar Mass Density Evolution Plot

This module generates a plot of the stellar mass density evolution from Mimic galaxy data.
"""

import sys
from pathlib import Path

import numpy as np
from figures import AXIS_LABEL_SIZE, get_redshift_label, setup_legend
from matplotlib.ticker import MultipleLocator
from output_utils import (
    check_field_has_values_any_snapshot,
    check_required_fields,
    get_profile_axes,
    save_and_close_figure,
    setup_figure,
)

# The observational tables live in the repository's observations/ directory, four levels above
# models/<model>/plots/figures/. Finding it from this file's path means a model package outside
# the repository (ModelPath) does not find it: the import then fails.
sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "observations"))

from mimic_observations import convert_log_density, read_table  # noqa: E402

SMD_TABLE_H = 0.7  # The h of the Marchesini et al. (2009) compilation (H0 = 70)
SMD_CHABRIER_SHIFT_DEX = -0.0492  # pseudo-Kroupa to Chabrier: log10(1 / 1.12), four decimals
SMD_SALPETER_SHIFT_DEX = float(np.log10(1.6))  # pseudo-Kroupa to Salpeter: times 1.6


def plot(snapshots, params, output_dir="plots", output_format=".png", verbose=False):
    """
    Create a stellar mass density evolution plot.

    Args:
        snapshots: Dictionary mapping snapshot numbers to tuples of (galaxies, volume, metadata)
        params: Dictionary with Mimic parameters
        output_dir: Output directory for the plot
        output_format: File format for the output
        verbose: Whether to print verbose output

    Returns:
        Tuple of (plot_path, skip_message):
            - plot_path (str or None): Path to saved plot file if successful
            - skip_message (str or None): Reason for skipping if validation failed
    """
    # Check if we have any snapshots
    if len(snapshots) == 0:
        return None, "No snapshot data available for stellar mass density evolution plot"
    # Check required fields using first snapshot
    first_snap = next(iter(snapshots.values()))
    galaxies_sample = first_snap[0]

    success, optional, msg = check_required_fields(
        galaxies_sample, required_fields=["StellarMass"], plot_name="Stellar Mass Density Evolution"
    )

    if not success:
        return None, f"Required fields missing: {msg}"

    # Field-level validation: Check if StellarMass has any non-zero values in any snapshot
    # (not just the first - an early epoch may legitimately predate star formation)
    has_stellar_mass, msg = check_field_has_values_any_snapshot(
        snapshots, "StellarMass", threshold=0.0
    )
    if not has_stellar_mass:
        return None, f"Field validation failed: {msg}"

    # Determine IMF type from params
    whichimf = 1  # Default to Chabrier
    if "WhichIMF" in params:
        whichimf = int(params["WhichIMF"])

    x_min, x_max, y_min, y_max = get_profile_axes(
        params, "stellar_mass_density_evolution", (0.0, 8.0), (6.5, 9.0)
    )

    # The stellar mass density compilation of Marchesini et al. (2009), table 7: log10 rho_star
    # in Msun Mpc^-3 at H0 = 70 (h power 1, table_h 0.7), in their pseudo-Kroupa IMF (Salpeter
    # divided by 1.6). Columns: (z_min, z_max, log10_rho, err_minus, err_plus), one block of rows
    # per survey.
    smd_table, _ = read_table("smd_marchesini2009_compilation")
    surveys = smd_table["survey"]
    obs = []
    for survey in dict.fromkeys(surveys.tolist()):  # surveys in the table's order
        rows = surveys == survey
        obs.append(
            {
                name: smd_table[name][rows].astype(np.float32)
                for name in ("z_min", "z_max", "log10_rho", "err_minus", "err_plus")
            }
        )

    # Calculate stellar mass density for each snapshot BEFORE creating figure
    smd = []
    redshifts = []

    for galaxies, volume, metadata in snapshots.values():
        # Get the redshift for this snapshot
        redshift = metadata.get("redshift", 0.0)
        redshifts.append(redshift)

        # Extract hubble_h from metadata
        hubble_h = metadata["hubble_h"]

        # Skip if volume is zero (no valid data)
        if volume == 0:
            smd.append(0.0)
            continue

        # Select galaxies with reasonable stellar masses
        w = np.where(
            (galaxies.StellarMass / hubble_h > 0.01) & (galaxies.StellarMass / hubble_h < 1000.0)
        )[0]

        if len(w) > 0:
            # Sum stellar masses and normalize by volume
            # Need to convert to solar masses and account for volume units
            stellar_mass_sum = np.sum(galaxies.StellarMass[w]) * 1.0e10 / hubble_h
            density = stellar_mass_sum / (volume / hubble_h**3)
            smd.append(np.log10(density))
        else:
            smd.append(0.0)

    # Convert to numpy arrays
    redshifts = np.array(redshifts)
    smd = np.array(smd)

    # Sort by redshift
    sort_idx = np.argsort(redshifts)
    redshifts = redshifts[sort_idx]
    smd = smd[sort_idx]

    # Debug information
    if verbose:
        print(f"  Number of snapshots: {len(snapshots)}")
        print(f"  Redshifts available: {redshifts}")
        print(f"  Stellar Mass Density values: {smd}")

    # Check if we have any nonzero stellar mass density values
    nonzero = np.where(smd > 0.0)[0]
    if len(nonzero) == 0:
        return None, "No nonzero stellar mass density values found across all snapshots"

    if verbose:
        print(f"  Plotting {len(nonzero)} nonzero Stellar Mass Density points")

    # NOW create the figure (only after all validation passed)
    fig, ax = setup_figure()

    # Plot all observations, converted to the run's h (h power 1, table_h 0.7) and the model's
    # IMF with the paper's own factors: for Chabrier (WhichIMF 1) -0.0492 dex, log10(1 / 1.12) to
    # four decimals (Chabrier masses times 1.12 give pseudo-Kroupa, the paper's section 7), the
    # shift the bench spec's smd target declares; for Salpeter (WhichIMF 0) times 1.6, undoing
    # the paper's division (its table 7 note). Any other WhichIMF draws no observations.
    obs_hubble_h = first_snap[2]["hubble_h"]
    imf_shift_dex = {0: SMD_SALPETER_SHIFT_DEX, 1: SMD_CHABRIER_SHIFT_DEX}.get(whichimf)
    if imf_shift_dex is not None:
        for o in obs:
            xval = ((o["z_max"] - o["z_min"]) / 2.0) + o["z_min"]
            ax.errorbar(
                xval,
                convert_log_density(
                    o["log10_rho"],
                    1,
                    obs_hubble_h,
                    table_h=SMD_TABLE_H,
                    imf_shift_dex=imf_shift_dex,
                ),
                xerr=(xval - o["z_min"], o["z_max"] - xval),
                yerr=(o["err_minus"], o["err_plus"]),
                alpha=0.3,
                lw=1.0,
                marker="o",
                ls="none",
            )

    # Add a line for the legend
    ax.plot([], [], color="k", alpha=0.3, marker="o", ls="none", label="Observational data")

    # Plot the model results (nonzero was already validated above)
    ax.plot(redshifts[nonzero], smd[nonzero], "k-", lw=3.0, label="Model", gid="model")

    # Customize the plot
    ax.set_ylabel(r"log$_{10}$ $\rho_{*}$ [M$_{\odot}$ Mpc$^{-3}$]", fontsize=AXIS_LABEL_SIZE)
    ax.set_xlabel(get_redshift_label(), fontsize=AXIS_LABEL_SIZE)

    ax.xaxis.set_minor_locator(MultipleLocator(0.5))
    ax.yaxis.set_minor_locator(MultipleLocator(0.1))

    ax.set_xlim(x_min, x_max)
    ax.set_ylim(y_min, y_max)

    # Add consistently styled legend
    setup_legend(ax, loc="upper right")

    # Save and close the figure
    plot_path = save_and_close_figure(
        fig, output_dir, "Stellar_Mass_Density_Evolution", output_format, verbose
    )
    return plot_path, None
