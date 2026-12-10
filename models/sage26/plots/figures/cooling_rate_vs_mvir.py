#!/usr/bin/env python

"""
SAGE26 Cooling Rate Against Halo Mass Plot

The cooling rate of central galaxies against halo mass, on a logarithmic axis, the
circumgalactic-medium regime in blue and the hot regime in red; a central of any other regime is
drawn coloured by virial temperature, with a colour bar, only where there is one. The legend is
titled "Centrals".

Requires: CoolingRate, Mvir, Rvir, Regime, Vvir, Type

Fields read (units): CoolingRate (the mass the galaxy cooled onto its cold gas over its last
substep, per unit time, in Msun/Gyr over h as models/sage26/model_properties.yaml declares it: the
true rate in Msun/Gyr is the stored value times hubble_h; the figure draws that product, in
Msun/Gyr), Mvir (1e10 Msun/h, converted to Msun: x 1e10 / hubble_h), Rvir (Mpc/h, only to select),
Type (0 central; only centrals are drawn), Regime (0 circumgalactic medium, 1 hot) and Vvir (km/s;
the virial temperature is 35.9 Vvir^2 K). Regime is set each snapshot for a central; a satellite or
an orphan keeps the value it had at its last snapshot as a central, which describes its halo at
infall, not the halo its point stands at, and a galaxy that was never a central keeps -1, the
property's init_value (models/sage26/model_properties.yaml).

Skip: the figure is skipped, with a message, when no central has a positive cooling rate, halo
mass and virial radius.
"""

import numpy as np
from figures import AXIS_LABEL_SIZE, setup_legend
from matplotlib.colors import LogNorm
from output_utils import (
    check_required_fields,
    save_and_close_figure,
    setup_figure,
    validate_filtered_data,
)


def virial_temperature(vvir):
    """
    Return the virial temperature in Kelvin of each halo, 35.9 times the virial velocity squared.
    """
    return 35.9 * vvir**2


def cooling_rate_msun_per_gyr(cooling_rate, hubble_h):
    """
    Return the cooling rate in Msun/Gyr from the stored CoolingRate, which is Msun/Gyr over h.
    """
    return cooling_rate * hubble_h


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
    Create the cooling rate against halo mass plot.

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
            - skip_message (str or None): Reason for skipping if a field is missing or no central
              is selected
    """
    success, _, msg = check_required_fields(
        galaxies,
        required_fields=["CoolingRate", "Mvir", "Rvir", "Regime", "Vvir", "Type"],
        plot_name="Cooling Rate Vs Mvir",
    )
    if not success:
        return None, f"Required fields missing: {msg}"

    hubble_h = metadata["hubble_h"]

    cooling_rate = cooling_rate_msun_per_gyr(galaxies.CoolingRate, hubble_h)
    Mvir = galaxies.Mvir * 1.0e10 / hubble_h  # Convert to solar masses
    Rvir = galaxies.Rvir
    Regime = galaxies.Regime
    Tvir = virial_temperature(galaxies.Vvir)

    # Only a central's Regime describes the halo its point stands at (see the module docstring)
    w = np.where((galaxies.Type == 0) & (Mvir > 0.0) & (cooling_rate > 0.0) & (Rvir > 0.0))[0]
    is_valid, skip_msg = validate_filtered_data(w, "Cooling Rate Vs Mvir", verbose)
    if not is_valid:
        return None, skip_msg
    with np.errstate(divide="ignore", invalid="ignore"):
        log_Mvir = np.log10(Mvir)[w]
    cooling_rate = cooling_rate[w]
    Regime = Regime[w]
    Tvir = Tvir[w]

    cgm = Regime == 0
    hot = Regime == 1
    unclassified = ~(cgm | hot)

    if verbose:
        print("Cooling Rate Vs Mvir plot debug:")
        print(f"  Number of galaxies plotted: {len(w)}")
        print(
            f"  CGM regime: {int(np.count_nonzero(cgm))}, hot regime: "
            f"{int(np.count_nonzero(hot))}, unclassified: {int(np.count_nonzero(unclassified))}"
        )

    fig, ax = setup_figure()

    # A regime with no galaxy draws nothing; the colour bar exists only with the unclassified
    # galaxies.
    if np.any(cgm):
        ax.scatter(
            log_Mvir[cgm],
            cooling_rate[cgm],
            s=2,
            alpha=0.5,
            color="tab:blue",
            label="CGM regime",
            rasterized=True,
            gid="model",
        )
    if np.any(hot):
        ax.scatter(
            log_Mvir[hot],
            cooling_rate[hot],
            s=2,
            alpha=0.5,
            color="tab:red",
            label="Hot regime",
            rasterized=True,
            gid="model",
        )
    if np.any(unclassified):
        temperature_points = ax.scatter(
            log_Mvir[unclassified],
            cooling_rate[unclassified],
            s=2,
            alpha=0.5,
            c=Tvir[unclassified],
            cmap="viridis",
            norm=LogNorm(),
            label="Unclassified",
            rasterized=True,
            gid="model",
        )
        colorbar = fig.colorbar(temperature_points, ax=ax, pad=0.02)
        colorbar.set_label(r"$T_{\rm vir}$ (K)", fontsize=AXIS_LABEL_SIZE)
    ax.set_yscale("log")

    ax.set_xlabel(r"$\log_{10} M_{\rm vir}\ (M_{\odot})$", fontsize=AXIS_LABEL_SIZE)
    ax.set_ylabel(
        r"$\mathrm{Cooling\ rate}\ (M_{\odot}\ \mathrm{Gyr}^{-1})$", fontsize=AXIS_LABEL_SIZE
    )
    setup_legend(ax, loc="lower right", frameon=False).set_title("Centrals")

    plot_path = save_and_close_figure(
        fig, output_dir, "cooling_rate_vs_mvir", output_format, verbose
    )
    return plot_path, None
