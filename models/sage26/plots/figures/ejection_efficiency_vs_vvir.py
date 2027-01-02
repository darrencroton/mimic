#!/usr/bin/env python3

"""
SAGE26 Ejection Efficiency Against Virial Velocity Plot

The ejection efficiency estimated from the mass loading (ejection rate over star formation rate) of
galaxies with star formation, mass loading and a halo against the virial velocity, drawn as its
log10, with the median and one standard deviation of each virial-velocity bin.

The quantity is an estimate, not the ejected mass the model committed. It is reconstructed from the
output's MassLoading, the run's FeedbackReheatingEpsilon and FeedbackEjectionEfficiency and a fixed
supernova velocity of 501 km/s, by the energy balance of ``ejection_efficiency``. The model itself
uses the run's EnergySN and EtaSN, caps the FIRE coupling separately and caps the ejection at the
available gas, so the estimate can differ from the mass the model ejected.

With FFBMaxMassLoading set, MassLoading is a burst's limited loading, while the supernova energy of
the model does not depend on it, so where the limit binds the energy inferred here can be too small.
The ceiling of 2 on the energy coupling and the limit of the gas available, which the estimate
leaves out, can work the other way, so the estimated efficiency of such a burst can be too low or
too high.

Requires: SfrDisk, SfrBulge, MassLoading, Vvir, Mvir

Fields read (units): SfrDisk and SfrBulge (Msun/yr; the rate is their sum), MassLoading
(dimensionless), Vvir (km/s) and Mvir (1e10 Msun/h, converted to Msun: x 1e10 / hubble_h, only to
select). A galaxy whose estimated ejected mass is zero has no logarithm and is left out of the
sample, the scatter and the median alike.

Run parameters: the disk reheating and halo ejection efficiencies are the run's
FeedbackReheatingEpsilon and FeedbackEjectionEfficiency (modules.parameters); the model's defaults,
2.9 and 0.3, are the fallback, with a warning, for a run that does not give them.

Sampling: at most DILUTE galaxies are drawn, a seeded random sample (figures._sampling) taken with
the figure's own random.Random(2222). With no galaxy selected the figure draws empty axes; it skips
only for a missing field.
"""

import random

import numpy as np
from figures import AXIS_LABEL_SIZE, setup_legend
from figures._binning import binned_median_and_std
from figures._run_parameters import module_parameter
from figures._sampling import draw_sample
from output_utils import (
    check_required_fields,
    save_and_close_figure,
    setup_figure,
)

# Number of galaxies drawn at most
DILUTE = 100000

# Constants of the feedback model; the two efficiencies are the fallbacks when the run does not
# give FeedbackReheatingEpsilon and FeedbackEjectionEfficiency
EPSILON_DISK = 2.9
EPSILON_HALO = 0.3
V_SN = 501.0  # km/s, characteristic supernova velocity

# Bin edges of the median line: np.arange(1.0, 3.0, 0.1)
BIN_EDGES = np.arange(1.0, 3.0, 0.1)


def ejection_efficiency(
    mass_loading, sfr_disk, sfr_bulge, vvir, epsilon_disk=EPSILON_DISK, epsilon_halo=EPSILON_HALO
):
    """
    Return the ejection efficiency of each galaxy (the ejection rate over the star formation rate).

    With sfr = SfrDisk + SfrBulge and reheat = MassLoading * sfr, the feedback energy is E_fb = 0.5
    * epsilon_halo * (MassLoading / epsilon_disk) * sfr * 501^2 and the lifting energy is E_lift =
    0.5 * reheat * Vvir^2; the ejection rate is max(0, (E_fb - E_lift) / (0.5 * Vvir^2)) and the
    efficiency is that over sfr.
    """
    sfr = sfr_disk + sfr_bulge
    reheat = mass_loading * sfr

    # Extract the pure scaling factor 'f' from eta_reheat (MassLoading)
    f_factor = mass_loading / epsilon_disk

    # Eq. 4: Feedback Energy (using f_factor, not MassLoading)
    E_fb = 0.5 * epsilon_halo * f_factor * sfr * (V_SN**2)

    # Eq. 5: Lifting Energy (using the full MassLoading / eta_reheat)
    E_lift = 0.5 * reheat * (vvir**2)

    # Eq. 6: Ejected mass
    eject = (E_fb - E_lift) / (0.5 * vvir**2)

    # Enforce the condition that ejection cannot be negative
    eject = np.maximum(0.0, eject)

    return eject / sfr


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
    Create the ejection efficiency against virial velocity plot.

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
            - skip_message (str or None): Reason for skipping if a field is missing
    """
    success, _, msg = check_required_fields(
        galaxies,
        required_fields=["SfrDisk", "SfrBulge", "MassLoading", "Vvir", "Mvir"],
        plot_name="Ejection Efficiency Vs Vvir",
    )
    if not success:
        return None, f"Required fields missing: {msg}"

    hubble_h = metadata["hubble_h"]
    rng = random.Random(2222)
    epsilon_disk = module_parameter(params, "FeedbackReheatingEpsilon", EPSILON_DISK)
    epsilon_halo = module_parameter(params, "FeedbackEjectionEfficiency", EPSILON_HALO)

    Mvir = galaxies.Mvir * 1.0e10 / hubble_h

    w = np.where(
        (galaxies.SfrDisk + galaxies.SfrBulge > 0.0)
        & (galaxies.MassLoading > 0.0)
        & (galaxies.Vvir > 0.0)
        & (Mvir > 0.0)
    )[0]
    # Only a positive estimate has a logarithm; the sample is drawn from those galaxies
    estimate = ejection_efficiency(
        galaxies.MassLoading[w],
        galaxies.SfrDisk[w],
        galaxies.SfrBulge[w],
        galaxies.Vvir[w],
        epsilon_disk,
        epsilon_halo,
    )
    w = draw_sample(w[estimate > 0.0], rng, DILUTE)

    if verbose:
        print("Ejection Efficiency Vs Vvir plot debug:")
        print(f"  Number of galaxies plotted: {len(w)}")

    fig, ax = setup_figure()

    if len(w) > 0:
        ejection = ejection_efficiency(
            galaxies.MassLoading[w],
            galaxies.SfrDisk[w],
            galaxies.SfrBulge[w],
            galaxies.Vvir[w],
            epsilon_disk,
            epsilon_halo,
        )
        log_efficiency = np.log10(ejection)
        log_vvir = np.log10(galaxies.Vvir[w])
        ax.scatter(log_vvir, log_efficiency, s=2, alpha=0.5, rasterized=True, gid="model")

        # Median line and 1-sigma shading
        bin_centers = 0.5 * (BIN_EDGES[:-1] + BIN_EDGES[1:])
        medians, stds = binned_median_and_std(log_vvir, log_efficiency, BIN_EDGES)
        ax.fill_between(
            bin_centers,
            np.array(medians) - np.array(stds),
            np.array(medians) + np.array(stds),
            alpha=0.2,
            rasterized=True,
            gid="model",
        )
        ax.plot(bin_centers, medians, color="k", lw=2, label="Median ± 1σ", gid="model")

    ax.set_xlabel(r"$\log_{10} V_{\rm vir}\ (\mathrm{km/s})$", fontsize=AXIS_LABEL_SIZE)
    ax.set_ylabel(
        "$\\log_{10}$ ejection efficiency\n(estimated from mass loading)", fontsize=AXIS_LABEL_SIZE
    )
    if ax.get_legend_handles_labels()[0]:
        setup_legend(ax, loc="upper right")

    plot_path = save_and_close_figure(
        fig, output_dir, "ejection_efficiency_vs_vvir", output_format, verbose
    )
    return plot_path, None
