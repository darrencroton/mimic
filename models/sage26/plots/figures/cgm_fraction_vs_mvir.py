#!/usr/bin/env python3

"""
SAGE26 CGM Fraction Against Halo Mass Plot

The circumgalactic-medium (CGM) fraction of central galaxies against halo mass: the CGM gas mass
over the halo's baryon budget, the cosmic baryon fraction times the virial mass, drawn as its
log10. A fraction of 1 (0 on the axis) is a CGM holding every baryon the halo could have. The title
names the selection (centrals) and the baryon fraction used.

Requires: CGMgas, Mvir, Type

Fields read (units): CGMgas and Mvir (1e10 Msun/h, converted to Msun: x 1e10 / hubble_h; the ratio
carries no h) and Type (0 central; only centrals are drawn). A central with no CGM gas or no halo
mass has no logarithm and is not drawn.

Run parameter: the baryon fraction is the run's GlobalBaryonFraction (modules.parameters); 0.17,
the model's default, is used, with a warning, only when the run does not give it.

Skip: the figure is skipped, with a message, when no central has CGM gas and a halo mass.
"""

import numpy as np
from figures import AXIS_LABEL_SIZE
from figures._run_parameters import module_parameter
from output_utils import (
    check_required_fields,
    get_profile_axes,
    save_and_close_figure,
    setup_figure,
    validate_filtered_data,
)

# Cosmic baryon fraction used when the run does not give GlobalBaryonFraction
BARYON_FRACTION = 0.17


def cgm_fraction(cgm_gas, mvir, baryon_fraction):
    """
    Return the CGM fraction: the CGM gas mass over the baryon budget, baryon_fraction * mvir.

    ``cgm_gas`` and ``mvir`` are in the same unit, so the fraction is dimensionless.
    """
    return cgm_gas / (baryon_fraction * mvir)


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
    Create the CGM fraction against halo mass plot.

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
              has CGM gas
    """
    success, _, msg = check_required_fields(
        galaxies,
        required_fields=["CGMgas", "Mvir", "Type"],
        plot_name="CGM Fraction Vs Mvir",
    )
    if not success:
        return None, f"Required fields missing: {msg}"

    hubble_h = metadata["hubble_h"]
    baryon_fraction = module_parameter(params, "GlobalBaryonFraction", BARYON_FRACTION)
    # The axes autoscale to the data unless the profile sets a window
    x_min, x_max, y_min, y_max = get_profile_axes(
        params, "cgm_fraction_vs_mvir", (None, None), (None, None)
    )

    w = np.where((galaxies.Type == 0) & (galaxies.CGMgas > 0.0) & (galaxies.Mvir > 0.0))[0]
    is_valid, skip_msg = validate_filtered_data(w, "CGM Fraction Vs Mvir", verbose)
    if not is_valid:
        return None, skip_msg

    cgm_gas = galaxies.CGMgas[w] * 1.0e10 / hubble_h
    mvir = galaxies.Mvir[w] * 1.0e10 / hubble_h
    log_fraction = np.log10(cgm_fraction(cgm_gas, mvir, baryon_fraction))
    log_mvir = np.log10(mvir)

    if verbose:
        print("CGM Fraction Vs Mvir plot debug:")
        print(f"  Number of centrals plotted: {len(w)}")
        print(f"  Baryon fraction: {baryon_fraction:g}")

    fig, ax = setup_figure()

    ax.scatter(log_mvir, log_fraction, s=2, alpha=0.5, rasterized=True, gid="model")

    ax.set_xlabel(r"$\log_{10} M_{\rm vir}\ (M_{\odot})$", fontsize=AXIS_LABEL_SIZE)
    ax.set_ylabel(
        r"$\log_{10}\,[M_{\rm CGM}\,/\,(f_{\rm b} M_{\rm vir})]$", fontsize=AXIS_LABEL_SIZE
    )
    ax.set_title(rf"Centrals — $f_{{\rm b}}$ = {baryon_fraction:g}", fontsize=AXIS_LABEL_SIZE)
    ax.set_xlim(x_min, x_max)
    ax.set_ylim(y_min, y_max)

    plot_path = save_and_close_figure(
        fig, output_dir, "cgm_fraction_vs_mvir", output_format, verbose
    )
    return plot_path, None
