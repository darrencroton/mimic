#!/usr/bin/env python3

"""
SAGE26 Specific Star Formation Rate Density Plot

The density of galaxies in specific star formation rate against stellar mass, as smoothed filled
contours of the quiescent (red) and star-forming (blue) populations either side of the specific star
formation rate cut at -11 yr^-1. The legend names the two populations and the cut.

Requires: StellarMass, SfrDisk, SfrBulge

Fields read (units): StellarMass (1e10 Msun/h, converted to Msun: x 1e10 / hubble_h), SfrDisk and
SfrBulge (Msun/yr; the rate is their sum). A galaxy with no stellar mass is not selected, and one
with no star formation has no logarithm and is not drawn.

Sampling: of the galaxies with a stellar mass, at most DILUTE are drawn, a seeded random sample
(figures._sampling) of those galaxies taken with the figure's own random.Random(2222); a run with
fewer is not sampled.
"""

import random
import warnings

import numpy as np
from figures import AXIS_LABEL_SIZE, setup_legend
from figures._sampling import draw_sample
from matplotlib.patches import Patch
from matplotlib.ticker import MultipleLocator
from output_utils import (
    check_required_fields,
    get_profile_axes,
    save_and_close_figure,
    setup_figure,
)

# Number of galaxies drawn at most
DILUTE = 100000

# Specific star formation rate dividing quiescent from star-forming galaxies, in yr^-1
SSFR_CUT = -11.0

# Grid of the density calculation
X_BINS = np.linspace(8.0, 12.2, 100)
Y_BINS = np.linspace(-13, -8, 100)


def log_specific_sfr(sfr_disk, sfr_bulge, stellar_mass):
    """
    Return log10 of the specific star formation rate, log10((SfrDisk + SfrBulge) / StellarMass).

    A galaxy with no star formation has -inf, and one with no stellar mass +inf or NaN; neither is
    finite.
    """
    starformationrate = sfr_disk + sfr_bulge
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.log10(starformationrate / stellar_mass)


def smoothed_histogram(x, y, clip_above=None, clip_below=None):
    """
    Return the smoothed 2-D histogram of a population and the bin centres of its grid.

    np.histogram2d on X_BINS and Y_BINS, transposed, smoothed with a Gaussian filter of sigma 1.5,
    then zeroed in the rows whose centre lies above ``clip_above`` or below ``clip_below``.

    Returns:
        (H_smooth, x_centers, y_centers)
    """
    from scipy.ndimage import gaussian_filter

    H, xedges, yedges = np.histogram2d(x, y, bins=[X_BINS, Y_BINS])
    H = H.T  # Transpose for correct orientation

    H_smooth = gaussian_filter(H, sigma=1.5)

    y_centers = (yedges[:-1] + yedges[1:]) / 2
    if clip_above is not None:
        mask_2d = y_centers[:, np.newaxis] <= clip_above
        H_smooth = H_smooth * mask_2d
    if clip_below is not None:
        mask_2d = y_centers[:, np.newaxis] >= clip_below
        H_smooth = H_smooth * mask_2d
    x_centers = (xedges[:-1] + xedges[1:]) / 2
    return H_smooth, x_centers, y_centers


def sigma_levels(H_smooth):
    """
    Return the (3 sigma, 2 sigma, 1 sigma) contour levels of a smoothed histogram, or None.

    The non-zero cells are sorted from the highest and their cumulative sum normalised to 1; each
    level is the first cell value at which the cumulative fraction reaches 0.997, 0.95 and 0.68 (the
    lowest non-zero value if it never does). None where every cell is zero.
    """
    sorted_H = np.sort(H_smooth.flatten())[::-1]
    sorted_H = sorted_H[sorted_H > 0]  # Remove zeros
    if len(sorted_H) == 0:
        return None

    cumsum = np.cumsum(sorted_H)
    cumsum = cumsum / cumsum[-1]

    level_3sigma = (
        sorted_H[np.where(cumsum >= 0.997)[0][0]] if np.any(cumsum >= 0.997) else sorted_H[-1]
    )
    level_2sigma = (
        sorted_H[np.where(cumsum >= 0.95)[0][0]] if np.any(cumsum >= 0.95) else sorted_H[-1]
    )
    level_1sigma = (
        sorted_H[np.where(cumsum >= 0.68)[0][0]] if np.any(cumsum >= 0.68) else sorted_H[-1]
    )
    return [level_3sigma, level_2sigma, level_1sigma]


def plot_density_contours(ax, x, y, color, clip_above=None, clip_below=None):
    """
    Plot filled contours with 1, 2 and 3 sigma levels.

    A population of fewer than 10 galaxies, or of an all-zero histogram, draws nothing.

    Returns:
        True if the contours were drawn, False otherwise.
    """
    if len(x) < 10:
        return False

    H_smooth, x_centers, y_centers = smoothed_histogram(x, y, clip_above, clip_below)
    levels = sigma_levels(H_smooth)
    if levels is None:
        return False
    alphas = [0.3, 0.5, 0.7]

    for i, (level, alpha) in enumerate(zip(levels, alphas, strict=False)):
        upper = levels[i + 1] if i + 1 < len(levels) else H_smooth.max()
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            filled = ax.contourf(
                x_centers,
                y_centers,
                H_smooth,
                levels=[level, upper],
                colors=[color],
                alpha=alpha,
            )
        filled.set_gid("model")

    # Add contour lines
    lines = ax.contour(
        x_centers, y_centers, H_smooth, levels=levels, colors=color, linewidths=1.0, alpha=0.8
    )
    lines.set_gid("model")
    return True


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
    Create the specific star formation rate density plot.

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
        required_fields=["StellarMass", "SfrDisk", "SfrBulge"],
        plot_name="Specific Star Formation Rate",
    )
    if not success:
        return None, f"Required fields missing: {msg}"

    hubble_h = metadata["hubble_h"]
    rng = random.Random(2222)
    x_min, x_max, y_min, y_max = get_profile_axes(
        params, "specific_star_formation_rate", (8.0, 12.2), (-13.0, -8.0)
    )

    stellar_mass = galaxies.StellarMass * 1.0e10 / hubble_h
    sfr_disk = galaxies.SfrDisk
    sfr_bulge = galaxies.SfrBulge

    # The sample is taken from the galaxies with a stellar mass, and indexes the full arrays
    w2 = np.where(stellar_mass > 0.0)[0]
    w2 = draw_sample(w2, rng, DILUTE)
    mass = np.log10(stellar_mass[w2])
    sSFR = log_specific_sfr(sfr_disk[w2], sfr_bulge[w2], stellar_mass[w2])

    # Separate populations; a galaxy with no star formation has no finite sSFR and is not drawn
    finite = np.isfinite(sSFR)
    sf_mask = finite & (sSFR > SSFR_CUT)  # Star-forming
    q_mask = finite & (sSFR <= SSFR_CUT)  # Quiescent
    mass_sf = mass[sf_mask]
    sSFR_sf = sSFR[sf_mask]
    mass_q = mass[q_mask]
    sSFR_q = sSFR[q_mask]

    if verbose:
        print("Specific Star Formation Rate plot debug:")
        print(f"  Number of galaxies drawn: {len(w2)}")
        print(f"  Quiescent: {len(mass_q)}, star-forming: {len(mass_sf)}")

    fig, ax = setup_figure(figsize=(10, 8))

    # Quiescent population (red), clipped above the cut; star-forming (blue), clipped below it. A
    # filled contour has no legend entry of its own, so each drawn population gets a patch.
    handles = []
    populations = [
        ("Quiescent", "firebrick", mass_q, sSFR_q, {"clip_above": SSFR_CUT}),
        ("Star-forming", "dodgerblue", mass_sf, sSFR_sf, {"clip_below": SSFR_CUT}),
    ]
    for name, color, x, y, clip in populations:
        if plot_density_contours(ax, x, y, color, **clip):
            handles.append(Patch(facecolor=color, edgecolor=color, alpha=0.6, label=name))

    # The specific star formation rate cut line
    cut_line = ax.axhline(
        y=SSFR_CUT,
        color="k",
        linestyle="--",
        linewidth=2,
        label=f"sSFR cut = {SSFR_CUT}",
        zorder=10,
    )
    handles.append(cut_line)

    ax.set_ylabel(r"$\log_{10} \mathrm{sSFR}\ (\mathrm{yr^{-1}})$", fontsize=AXIS_LABEL_SIZE)
    ax.set_xlabel(r"$\log_{10} M_{\mathrm{stars}}\ (M_{\odot})$", fontsize=AXIS_LABEL_SIZE)

    ax.xaxis.set_minor_locator(MultipleLocator(0.1))
    ax.yaxis.set_minor_locator(MultipleLocator(0.25))
    ax.set_xlim(x_min, x_max)
    ax.set_ylim(y_min, y_max)

    setup_legend(ax, loc="upper right", handles=handles)

    plot_path = save_and_close_figure(
        fig, output_dir, "specific_star_formation_rate", output_format, verbose
    )
    return plot_path, None
