#!/usr/bin/env python3

"""
What the mass function figures of the matched quantities share: the target and the model line.

The target is evaluated here and nowhere else, as the matching module builds it
(shared/sham_mass_function.c and shared/sham_target_table.c, parameters read by
shared/sham_matching.c):

- A double Schechter target is converted once to the simulation's h (log10 Ms by
  2 log10(h_obs / h), phi1 and phi2 by (h / h_obs)^3) and runs from the floor to 120 Ms.
- A table target is read at the output's own redshift, or at the fixed one of
  <quantity>TargetRedshift. log10 phi is linear in z at fixed mass between two redshifts and
  linear in log10 M between two masses; a value X given at h_ref with power p of h is
  X (h / h_ref)^p at the simulation's h. It runs over the table's own masses.

Densities are per comoving Mpc^3 and per dex at the simulation's h, with no factor of 1+z, the
units of output_utils.calculate_mass_function(). A table's path is taken from the directory the
plotter runs in, as Mimic takes it from the directory it was started in.
"""

import sys
import textwrap
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from output_utils import make_bin_edges, read_module_parameters

# The repository's observations/ directory, found from this file's path
sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "observations"))

from mimic_observations import convert_log_density, convert_log_mass  # noqa: E402

# Width asked of a mass function bin [dex]; make_bin_edges() fits whole bins into the range
BINWIDTH_DEX = 0.1

# A Schechter function ends at this many times its characteristic mass
# (SHAM_SCHECHTER_MAX_MASS_RATIO).
SCHECHTER_MAX_MASS_RATIO = 120.0

# Points of a drawn target line
TARGET_POINTS = 1000

# The value of <quantity>TargetRedshift that reads a table at each output's own redshift
REDSHIFT_OF_SNAPSHOT = "snapshot"

# Allowed table log10 phi [Mpc^-3 dex^-1], both ends included, before h conversion
# (SHAM_TABLE_MIN_LOG_PHI and SHAM_TABLE_MAX_LOG_PHI)
MIN_LOG_PHI = -12.0
MAX_LOG_PHI = 2.0

SCHECHTER_NAMES = ("LogMstar", "Phi1", "Alpha1", "Phi2", "Alpha2", "Hubble", "LogMassFloor")

TARGET_COLOUR = "#c44e52"

# Characters of a path that fit on one line of the legend
PATH_WIDTH = 56


@dataclass(frozen=True)
class MatchedQuantity:
    """The parameter prefixes of one matched quantity."""

    prefix: str  # of <prefix>TargetTable and <prefix>TargetRedshift
    schechter_prefix: str  # of the Schechter parameters

    @property
    def table_name(self):
        return f"{self.prefix}TargetTable"

    @property
    def redshift_name(self):
        return f"{self.prefix}TargetRedshift"


STELLAR_MASS = MatchedQuantity("ShamStellarMass", "ShamTarget")
BLACK_HOLE_MASS = MatchedQuantity("ShamBlackHoleMass", "ShamBlackHoleTarget")


@dataclass
class Target:
    """A target line, or the words that say why there is none."""

    label: str
    log_mass: np.ndarray = None  # log10(M / Msun) at the simulation's h; None for no line
    phi: np.ndarray = None  # Mpc^-3 dex^-1
    floor: float = None  # lowest log10(M / Msun) of a Schechter target, at the simulation's h


def schechter_mass_function(log_mass, values, hubble_sim):
    """
    Evaluate a double Schechter target per dex at the simulation's h.

    Args:
        log_mass: Array of log10(M/Msun) at h_sim
        values: Dict keyed by SCHECHTER_NAMES
        hubble_sim: The simulation's h

    Returns:
        Number density in comoving Mpc^-3 dex^-1 at each given mass; the caller chooses the range
    """
    h_obs = values["Hubble"]
    h_ratio = hubble_sim / h_obs
    ln_ratio = np.log(10.0) * (
        np.asarray(log_mass, dtype=np.float64) - schechter_log_mstar(values, hubble_sim)
    )
    ratio = np.exp(ln_ratio)
    phi = np.zeros_like(ln_ratio)
    # As schechter_phi() does: a term without a density is left out, and the others are one
    # exponential each, since a steep power alone can overflow.
    for normalisation, alpha in (("Phi1", "Alpha1"), ("Phi2", "Alpha2")):
        if values[normalisation] > 0.0:
            ln_phi = np.log(values[normalisation]) + 3.0 * np.log(h_ratio)
            phi += np.exp(ln_phi + (values[alpha] + 1.0) * ln_ratio - ratio)
    return np.log(10.0) * phi


def schechter_log_mstar(values, hubble_sim):
    """log10 Ms [Msun] at the simulation's h."""
    return values["LogMstar"] + 2.0 * np.log10(values["Hubble"] / hubble_sim)


def read_table(path):
    """
    Read a target table file (sham_target_table.h states its form).

    Args:
        path: The path as the run file gives it

    Returns:
        (header, redshifts, log_masses, log_phi): header maps "source" to its words and "h",
        "mass_h_power" and "phi_h_power" to numbers; log_phi has one row per redshift and one
        column per mass

    Raises:
        OSError: the file cannot be opened
        ValueError: it is not a table
    """
    keys = ("source", "h", "mass_h_power", "phi_h_power")
    header = {}
    rows = []
    with open(path, "r", encoding="utf-8") as stream:
        for line in stream:
            line = line.rstrip("\r\n")
            if line.startswith("#"):
                for key in keys:
                    if line.startswith(f"# {key}:"):
                        if key in header:
                            raise ValueError(f"{path}: '# {key}:' is given twice")
                        value = line.split(":", 1)[1].strip()
                        header[key] = value if key == "source" else float(value)
            elif line.strip():
                z, log_mass, log_phi = (float(word) for word in line.split())
                rows.append((z, log_mass, log_phi))

    if len(header) != len(keys) or not header["source"] or not rows:
        raise ValueError(f"{path}: a header line or the rows are missing")
    numbers = [header[key] for key in keys[1:]]
    if not (np.all(np.isfinite(numbers)) and np.all(np.isfinite(rows)) and header["h"] > 0.0):
        raise ValueError(f"{path}: a value is not finite, or h is not positive")
    if not all(MIN_LOG_PHI <= row[2] <= MAX_LOG_PHI for row in rows):
        raise ValueError(f"{path}: a log10 phi is outside [{MIN_LOG_PHI}, {MAX_LOG_PHI}]")
    rows.sort()
    redshifts = np.unique([row[0] for row in rows])
    log_masses = np.unique([row[1] for row in rows])
    # Counted before the grid is built, which for a malformed file grows as the square of it
    if len(rows) != len(redshifts) * len(log_masses) or len(log_masses) < 2:
        raise ValueError(f"{path}: the rows are not a grid of redshifts and masses")
    if [row[:2] for row in rows] != [(z, m) for z in redshifts for m in log_masses]:
        raise ValueError(f"{path}: the rows are not a grid of redshifts and masses")
    log_phi = np.array([row[2] for row in rows]).reshape(len(redshifts), len(log_masses))
    return header, redshifts, log_masses, log_phi


def _schechter_target(values, hubble_sim):
    floor = values["LogMassFloor"]
    top = schechter_log_mstar(values, hubble_sim) + np.log10(SCHECHTER_MAX_MASS_RATIO)
    log_mass = np.linspace(floor, top, TARGET_POINTS)
    return Target(
        "Target (double Schechter)",
        log_mass,
        schechter_mass_function(log_mass, values, hubble_sim),
        floor,
    )


def _table_target(path, redshift_text, hubble_sim, redshift):
    if str(redshift_text) == REDSHIFT_OF_SNAPSHOT:
        z = redshift
    else:
        try:
            z = float(redshift_text)
        except (TypeError, ValueError):
            z = None
    if z is None:
        return Target("Target table: no redshift to read it at")

    # YAML has already turned an unquoted number into a value that may name another file than
    # the text Mimic read (2026.10 becomes 2026.1), so only a string is opened.
    if not isinstance(path, str):
        return Target(
            f"Target table not opened: {path!r} is not a name.\n"
            "Quote a name that reads as a number\nin the run file."
        )
    try:
        header, redshifts, log_masses, log_phi = read_table(path)
    except (OSError, ValueError):
        # Escaped, or matplotlib typesets what lies between two dollar signs as maths
        shown = textwrap.fill(path, PATH_WIDTH).replace("$", r"\$")
        return Target("Target table not read:\n" + shown)
    if not redshifts[0] <= z <= redshifts[-1]:
        return Target(f"Target table has no z = {z:.3g}")

    nodes = convert_log_mass(log_masses, header["mass_h_power"], hubble_sim, table_h=header["h"])
    at_z = [np.interp(z, redshifts, log_phi[:, m]) for m in range(len(log_masses))]
    at_z = convert_log_density(at_z, header["phi_h_power"], hubble_sim, table_h=header["h"])
    log_mass = np.union1d(np.linspace(nodes[0], nodes[-1], TARGET_POINTS), nodes)
    return Target(
        f"Target (table at z = {z:.3f})", log_mass, 10.0 ** np.interp(log_mass, nodes, at_z)
    )


def read_target(params, quantity, hubble_sim, redshift):
    """
    The target of a matched quantity, from the run's modules.parameters.

    Args:
        params: Mimic params dict
        quantity: A MatchedQuantity
        hubble_sim: The simulation's h
        redshift: The output's redshift, or None if unknown

    Returns:
        (target, missing): a Target and an empty list, or None and the names of the Schechter
        parameters that a run without a table lacks
    """
    module_parameters = (params.get("EnabledModules") or {}).get("parameters") or {}
    if quantity.table_name in module_parameters:
        return (
            _table_target(
                module_parameters[quantity.table_name],
                module_parameters.get(quantity.redshift_name),
                hubble_sim,
                redshift,
            ),
            [],
        )
    names = [quantity.schechter_prefix + name for name in SCHECHTER_NAMES]
    values, missing = read_module_parameters(params, names)
    if missing:
        return None, missing
    prefix_length = len(quantity.schechter_prefix)
    values = {name[prefix_length:]: value for name, value in values.items()}
    return _schechter_target(values, hubble_sim), []


def draw_target(ax, target):
    """Draw the target line and, for a Schechter target, its floor; or name why there is none."""
    if target.log_mass is None:
        ax.plot([], [], " ", label=target.label)
        return
    ax.plot(target.log_mass, target.phi, "-", color=TARGET_COLOUR, lw=2, label=target.label)
    if target.floor is not None:
        ax.axvline(target.floor, color="0.5", ls=":", lw=1.5, label="mass floor")


def draw_model(ax, log_mass, volume, hubble_h, x_min, x_max, label, verbose=False):
    """
    Draw the mass function of a sample of log10(M/Msun), binned over the displayed range.

    The bins fill x_min to x_max exactly, so their width is BINWIDTH_DEX only to the nearest
    whole number of bins, and each density is divided by the true width. Empty bins have nothing
    to show on the log axis: they are left as gaps, not bridged. A line needs two points, so a
    populated bin between two empty ones gets a marker.
    """
    edges = make_bin_edges(x_min, x_max, BINWIDTH_DEX)
    counts, _ = np.histogram(log_mass, bins=edges)
    width = (x_max - x_min) / len(counts)
    xaxis = edges[:-1] + 0.5 * width
    # volume is (Mpc/h)^3; phi is per Mpc^3 and per dex
    phi = counts / volume * hubble_h**3 / width
    if verbose:
        print(f"  plotted log10(M/Msun): {x_min} to {x_max}")
        print(f"  members={len(log_mass)}, log10(M/Msun): {min(log_mass)} to {max(log_mass)}")
        print(f"  volume={volume} (Mpc/h)^3, h={hubble_h}")
    populated = phi > 0.0
    beside = np.pad(populated, 1)
    isolated = populated & ~beside[:-2] & ~beside[2:]
    ax.plot(
        xaxis,
        np.where(populated, phi, np.nan),
        "k-",
        marker="o" if isolated.any() else None,
        markevery=isolated,
        label=label,
    )
