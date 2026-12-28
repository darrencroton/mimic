#!/usr/bin/env python3

"""
SAGE26 Cooling Radius over Virial Radius Plot, Haloes above the Shock Mass

The distribution of the cooling radius over the virial radius of haloes above the shock mass at
the snapshots nearest z = 0, 2 and 6, each curve a normalised step histogram. The legend gives each
snapshot's redshift, the number N of haloes above the shock mass and f_>1, the fraction of them with
rcool / Rvir above 1 (the dashed vertical line). The axes leave room above the histograms for the
legend.

Requires: Mvir, RcoolToRvir

Fields read (units): Mvir (1e10 Msun/h, converted to Msun: x 1e10 / hubble_h) and RcoolToRvir
(rcool / Rvir of the hot gas, dimensionless; negative, and excluded, where the galaxy has none or is
of Regime 0 with a CGM that cools). Every galaxy row of the snapshot is read, with no Type cut.

Snapshots: the written snapshot nearest z = 0, 2 and 6, chosen through ``nearest_snapshot``.

Run parameter: the shock mass is the run's MShockMsun (modules.parameters); 6e11 Msun is the
fallback, with a warning, for a run that does not give it.

Snapshots: the nearest snapshot is searched among the written snapshots only, and a target whose
nearest written snapshot an earlier target already drew is not drawn again (a sparse snapshot_list
maps several targets to one snapshot). The fraction at or above 1 is printed with --verbose; only
the strict fraction is in each legend entry.
"""

import matplotlib.pyplot as plt
import numpy as np
from figures import AXIS_LABEL_SIZE
from figures._run_parameters import module_parameter
from figures._snapshot_selection import nearest_snapshot
from output_utils import (
    check_required_fields,
    save_and_close_figure,
    setup_figure,
)

# Mshock = 6e11 Msun, physical: the fallback when the run does not give MShockMsun
MSHOCK_MSUN = 6.0e11

# Target redshifts
TARGET_REDSHIFTS = [0.0, 2.0, 6.0]

# Histogram bins
RATIO_BINS = np.arange(0.0, 2.2, 0.05)


def select_above_mshock(mvir_msun, rcool_ratio, mshock_msun=MSHOCK_MSUN):
    """
    Return the mask of haloes above the shock mass with a defined cooling radius.

    The mask is `(Mvir > Mshock_Msun) & (rcool_ratio >= 0.0)`, with Mvir and the shock mass in Msun.
    """
    return (mvir_msun > mshock_msun) & (rcool_ratio >= 0.0)


def shock_mass_text(mshock_msun):
    """
    Return the shock mass as the title writes it, mantissa times a power of ten.

    6e11 is written `6\times10^{11}`.
    """
    exponent = int(np.floor(np.log10(mshock_msun)))
    return rf"{mshock_msun / 10.0**exponent:g}\times10^{{{exponent}}}"


def strict_fraction(rcool_ratio):
    """
    Return the fraction of selected haloes with rcool / Rvir above 1.

    The fraction is `np.mean(rcool_ratio > 1.0)` over the selected haloes.
    """
    return np.mean(rcool_ratio > 1.0)


def at_least_one_fraction(rcool_ratio):
    """
    Return the fraction of selected haloes with rcool / Rvir at or above 1.

    The fraction is `np.mean(rcool_ratio >= 1.0)` over the selected haloes (logged only).
    """
    return np.mean(rcool_ratio >= 1.0)


def clip_to_bins(rcool_ratio):
    """
    Return the ratios clipped to the ends of the histogram bins.

    The ratios are `np.clip(rcool_ratio, RATIO_BINS[0], RATIO_BINS[-1])`.
    """
    return np.clip(rcool_ratio, RATIO_BINS[0], RATIO_BINS[-1])


def plot(snapshots, params, output_dir="plots", output_format=".png", verbose=False):
    """
    Create the cooling radius over virial radius distribution plot.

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
        return None, "No snapshot data available for the rcool/Rvir plot"
    first_snap = next(iter(snapshots.values()))

    success, _, msg = check_required_fields(
        first_snap[0],
        required_fields=["Mvir", "RcoolToRvir"],
        plot_name="Rcool to Rvir above Mshock",
    )
    if not success:
        return None, f"Required fields missing: {msg}"

    mshock_msun = module_parameter(params, "MShockMsun", MSHOCK_MSUN)

    # The axes autoscale to the data, with headroom for the legend below
    colors = plt.cm.viridis(np.linspace(0.15, 0.85, len(TARGET_REDSHIFTS)))

    fig, ax = setup_figure()

    if verbose:
        print(f"  Mshock = {mshock_msun:.2e} Msun (De Lucia & Blaizot 2006 eq. 38)")
        print(
            f"  {'z':>6} {'snap':>5} {'N(Mvir>Mshock)':>15} "
            f"{'f(rcool>Rvir)':>14} {'f(rcool>=Rvir)':>15}"
        )

    drawn = set()
    for k, target_z in enumerate(TARGET_REDSHIFTS):
        snap = nearest_snapshot(snapshots, target_z)
        if snap in drawn:
            continue
        drawn.add(snap)
        galaxies, _volume, metadata = snapshots[snap]
        if len(galaxies) == 0:
            continue
        z_here = metadata["redshift"]
        hubble_h = metadata["hubble_h"]

        mvir = galaxies.Mvir * 1.0e10 / hubble_h
        rcool_ratio = galaxies.RcoolToRvir
        sel = select_above_mshock(mvir, rcool_ratio, mshock_msun)
        n_selected = int(np.sum(sel))
        if n_selected == 0:
            if verbose:
                print(f"  {z_here:>6.2f} {snap:>5} {0:>15} {'--':>14} {'--':>15}")
            continue

        f_strict = strict_fraction(rcool_ratio[sel])
        if verbose:
            f_geq = at_least_one_fraction(rcool_ratio[sel])
            print(f"  {z_here:>6.2f} {snap:>5} {n_selected:>15} {f_strict:>14.3f} {f_geq:>15.3f}")

        _, _, patches = ax.hist(
            clip_to_bins(rcool_ratio[sel]),
            bins=RATIO_BINS,
            histtype="step",
            lw=2,
            density=True,
            color=colors[k],
            label=f"z = {z_here:.1f}  (N={n_selected}, f$_{{>1}}$={f_strict:.2f})",
        )
        for patch in patches:
            patch.set_gid("model")

    ax.axvline(1.0, color="k", ls="--", lw=1, alpha=0.7)
    ax.set_xlabel(r"$r_{\rm cool}\,/\,R_{\rm vir}$", fontsize=AXIS_LABEL_SIZE)
    ax.set_ylabel("PDF", fontsize=AXIS_LABEL_SIZE)
    ax.set_title(
        rf"$M_{{\rm vir}} > M_{{\rm shock}}\ ({shock_mass_text(mshock_msun)}\,M_\odot)$ haloes"
    )
    if ax.get_legend_handles_labels()[0]:
        ax.set_ylim(top=1.4 * ax.get_ylim()[1])
        ax.legend(loc="upper left", frameon=False)

    fig.tight_layout()
    plot_path = save_and_close_figure(
        fig, output_dir, "RcoolToRvir_above_Mshock", output_format, verbose
    )
    return plot_path, None
