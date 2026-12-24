#!/usr/bin/env python3

"""
Mimic SHAM Stellar Mass Function Plot

The stellar mass function of the SHAM sample (ShamGhost == 0) against the configured double
Schechter target, with the Baldry et al. (2008) z < 0.05 band for context. The target line is
built from the sham_match_stellar_mass parameters in params["EnabledModules"]["parameters"] and
converted to the simulation's h exactly as the module converts them (ShamTargetLogMstar by
2 log10(h_obs / h), ShamTargetPhi1 and ShamTargetPhi2 by (h / h_obs)^3), so the matched
population should track the line wherever it is assigned. The dotted vertical line marks
ShamTargetLogMassFloor, where the target ends. A run whose target is a table
(ShamStellarMassTargetTable) is drawn without either line, and the legend says so.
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
from matplotlib.ticker import MultipleLocator
from output_utils import (
    calculate_mass_function,
    check_field_has_values,
    check_required_fields,
    get_profile_axes,
    read_module_parameters,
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
BALDRY_TABLE_H = 0.7  # The h of the Baldry et al. (2008) table (H0 = 70)

# The sham_match_stellar_mass parameters that define a Schechter target.
TARGET_PARAMETER_NAMES = (
    "ShamTargetLogMstar",
    "ShamTargetPhi1",
    "ShamTargetAlpha1",
    "ShamTargetPhi2",
    "ShamTargetAlpha2",
    "ShamTargetHubble",
    "ShamTargetLogMassFloor",
)

# The parameter that names a table to use as the target instead.
TARGET_TABLE_NAME = "ShamStellarMassTargetTable"


def target_mass_function(log_mass, target, hubble_sim):
    """
    Evaluate the double Schechter target per dex at the simulation's h.

    The conversion is the one sham_mass_function_schechter() applies: the Schechter mass moves
    to log10 Ms + 2 log10(h_obs / h_sim) (physical Msun at h_sim) and both normalisations
    scale by (h_sim / h_obs)^3 (Mpc^-3 at h_sim), the units of calculate_mass_function().

    Args:
        log_mass: Array of log10(M*/Msun) at h_sim
        target: Dict from read_module_parameters(params, TARGET_PARAMETER_NAMES)
        hubble_sim: The simulation's h

    Returns:
        Number density per dex in Mpc^-3 dex^-1
    """
    h_obs = target["ShamTargetHubble"]
    h_ratio = hubble_sim / h_obs
    log_ms = target["ShamTargetLogMstar"] + 2.0 * np.log10(h_obs / hubble_sim)
    x = 10.0 ** (np.asarray(log_mass, dtype=np.float64) - log_ms)
    phi1 = target["ShamTargetPhi1"] * h_ratio**3
    phi2 = target["ShamTargetPhi2"] * h_ratio**3
    return (
        np.log(10.0)
        * np.exp(-x)
        * (
            phi1 * x ** (target["ShamTargetAlpha1"] + 1.0)
            + phi2 * x ** (target["ShamTargetAlpha2"] + 1.0)
        )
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

    module_parameters = (params.get("EnabledModules") or {}).get("parameters") or {}
    has_table = TARGET_TABLE_NAME in module_parameters
    target, missing = read_module_parameters(params, TARGET_PARAMETER_NAMES)
    if missing and not has_table:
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

    # Calculate mass function
    xaxis, smf = calculate_mass_function(
        mass, volume, hubble_h, BINWIDTH_DEX, mass_min, STELLAR_MASS_MAX
    )

    # Print debugging info
    if verbose:
        print(f"  mi={mass_min}, ma={STELLAR_MASS_MAX}")
        print(f"  members={len(w)}, min mass={min(mass)}, max mass={max(mass)}")
        print(f"  volume={volume}, hubble_h={hubble_h}")

    # Target double Schechter on the same h conversion as the module, or a note that the run's
    # target is a table, which is not drawn.
    if has_table:
        ax.plot([], [], " ", label="Target: a table (not drawn)")
    else:
        log_grid = np.linspace(mass_min, STELLAR_MASS_MAX, 400)
        ax.plot(
            log_grid,
            target_mass_function(log_grid, target, hubble_h),
            "-",
            color="#c44e52",
            lw=2,
            label="Target (double Schechter)",
        )
        ax.axvline(
            target["ShamTargetLogMassFloor"],
            color="0.5",
            ls=":",
            lw=1.5,
            clip_on=False,
            label="mass floor",
        )

    # Empty bins have nothing to show on the log axis: leave gaps rather than bridging them. A line
    # needs two points, so a populated bin between two empty ones gets a marker.
    populated = smf > 0.0
    beside = np.pad(populated, 1)
    isolated = populated & ~beside[:-2] & ~beside[2:]
    ax.plot(
        xaxis,
        np.where(populated, smf, np.nan),
        "k-",
        marker="o" if isolated.any() else None,
        markevery=isolated,
        label="Model (" + SAMPLE_LABEL + ")",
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
    setup_legend(ax, loc="lower left")

    # Save and close the figure
    plot_path = save_and_close_figure(
        fig, output_dir, "StellarMassFunction", output_format, verbose
    )
    return plot_path, None
