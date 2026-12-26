#!/usr/bin/env python3
"""
sham_match_stellar_mass - Integration Test

Validates: the module through the executable, on the committed micro-Uchuu horizontal fixture (three
small forests over six snapshots, box 100 Mpc/h, h = 0.6774; at most six halos in a snapshot)

Every expected rank, status and mass is calculated here, from the halo properties in the run's own
output and from the definitions of the matching as the package's headers state them (sham_random.h,
sham_rank_property.h, sham_mass_function.h, sham_scatter.h). None of it calls or copies the
package's code: masses come from quadrature and root finding, and the deconvolution is written with
matrices. The tables are made up.

Test cases:
  - test_every_row_follows_the_definitions: rank, status and mass of every row of every run of RUNS
  - test_log_lines: the setup, floor and audit lines of the same runs
  - test_shipped_run_file: the run file as shipped gives the reference masses of zero scatter
  - test_shipped_coefficients_are_published: the run file's target is the published function
  - test_repeat_and_seed: a repeated run is identical, and a new seed changes the scatter alone
  - test_refused_runs: a run refused at startup reads no snapshot and writes no file
  - test_run_without_a_floor: a run that fails at its first matched halo

Every case but test_shipped_coefficients_are_published, which only reads the run file, is not
applicable (NA) under another simulation than the fixture's.
"""

import functools
import math
import shutil
import sys
import tempfile
from pathlib import Path

import h5py
import numpy as np
import yaml
from scipy.optimize import brentq
from scipy.special import ndtr

REPO_ROOT = Path(__file__).resolve().parents[5]
sys.path.insert(0, str(REPO_ROOT / "tests"))

from framework import (  # noqa: E402
    MIMIC_EXE,
    TestNotApplicable,
    TestSkipped,
    check_no_memory_leaks,
    compiled_model,
    compiled_simulation,
    run_mimic,
    run_test_suite,
)

PACKAGE_SIMULATION = "micro-uchuu-ascii-horizontal"
RUN_FILE = REPO_ROOT / "models" / "sham" / "input" / f"sham_{PACKAGE_SIMULATION}.yaml"
FIXTURE = REPO_ROOT / "simulations" / PACKAGE_SIMULATION / "_tests"
SIMULATION = yaml.safe_load((FIXTURE / "input" / "test_simulation.yaml").read_text())["simulation"]

HUBBLE = SIMULATION["cosmology"]["hubble_h"]
VOLUME = (SIMULATION["box_size"]["value"] / HUBBLE) ** 3  # [Mpc^3]
REDSHIFTS = 1.0 / np.loadtxt(FIXTURE / "data" / "worked_ascii" / "worked_ascii.a_list") - 1.0

#: Largest difference in log10 mass [dex]: what the engine promises, plus a float's rounding.
MASS_TOLERANCE = 1.0e-5 + 1.0e-7

#: Reference masses of ranks 0 to 5 [1e10 Msun/h], and how many rows are assigned at each snapshot,
#: for the target and floor of the shipped run file with model.seed_all_subhalos on.
EARLIER_MASSES = (
    30.581985473632812,
    27.083635330200195,
    25.462560653686523,
    24.397016525268555,
    23.60238265991211,
    22.968687057495117,
)
EARLIER_ASSIGNED = (0, 1, 1, 1, 6, 4)
EARLIER_TOLERANCE = 1.0e-4  # [dex], the accuracy of the reference masses

TEMP_DIR = None

# ---------------------------------------------------------------------------
# The runs
# ---------------------------------------------------------------------------

#: The published double Schechter function of the shipped run file.
SCHECHTER = {
    "ShamTargetLogMstar": 10.66,
    "ShamTargetPhi1": 3.96e-3,
    "ShamTargetAlpha1": -0.35,
    "ShamTargetPhi2": 0.79e-3,
    "ShamTargetAlpha2": -1.47,
    "ShamTargetHubble": 0.7,
    "ShamTargetLogMassFloor": 8.0,
    "ShamTargetRedshiftMax": 0.2,
}

#: Tables by name: h, powers of h in mass and density, log10(M / Msun), and by redshift
#: log10(phi / (Mpc^-3 dex^-1)), masses and densities at the table's h.
TABLES = {
    # Steep and changing with redshift, with more objects than the fixture has halos.
    "evolving": (
        0.7,
        -2.0,
        3.0,
        (9.0, 10.0, 10.8, 11.4, 12.0),
        {0.0: (-1.9, -2.3, -2.9, -4.1, -7.5), 0.2: (-2.1, -2.6, -3.5, -5.0, -8.6)},
    ),
    # Some 3 objects in the fixture's volume, so that a fourth halo is beyond it.
    "sparse": (0.7, -2.0, 3.0, (10.0, 12.0), {0.1: (-6.2, -6.4), 0.3: (-6.3, -6.3)}),
}

SHARED = {
    "ShamHistoryMinParticles": 20,
    "ShamMajorMergerRatio": 0.25,
    "ShamSeed": 42,
    "ShamPersistentScatter": 0,
    "ShamMinVpeak": 80,
}


def _parameters(rank_property, scatter, target, **others):
    """The module parameters of a run; ``target`` is None for SCHECHTER, or (table, redshift)."""
    parameters = dict(SHARED)
    parameters["ShamStellarMassProperty"] = rank_property
    parameters["ShamStellarMassScatter"] = scatter
    if target is None:
        parameters.update(SCHECHTER)
    else:
        parameters["ShamStellarMassTargetTable"] = target[0]
        parameters["ShamStellarMassTargetRedshift"] = target[1]
    parameters.update(others)
    return parameters


#: What the core logs when it opens the run's input and when it has loaded a snapshot of it.
OPENED_LINES = ("Opened horizontal run", "Loaded snapshot")

#: 1000 particles leave the smallest halo unresolved, and with it a rank property can be.
RUNS = {
    "schechter": _parameters("vpeak", 0, None),
    "schechter_scatter": _parameters("vpeak", 0.2, None),
    "mpeak": _parameters("mpeak", 0, None),
    "vmax": _parameters("vmax", 0, None),
    "mvir": _parameters("mvir", 0, None),
    "table_fixed": _parameters(
        "valpha", 0, ("sparse", 0.15), ShamStellarMassAlpha=0.5, ShamMinVpeak=194.5
    ),
    "table_snapshot": _parameters("vpeak", 0, ("evolving", "snapshot")),
    "table_scatter": _parameters("mpeak", 0.15, ("evolving", "snapshot")),
    "epoch": _parameters(
        "mass_at_epoch",
        0.3,
        ("evolving", "snapshot"),
        ShamStellarMassEpoch=0.05,
        ShamHistoryMinParticles=1000,
        ShamPersistentScatter=1,
    ),
    # No halo but one has had a major merger, so nearly every rank is a tie.
    "merger": _parameters("major_merger_mass", 0, None, ShamHistoryMinParticles=1000),
    # No halo of the fixture doubles its mass, so this property is unresolved in every row.
    "formation": _parameters("formation_redshift", 0.1, None, ShamPersistentScatter=1),
}

#: Output snapshots, where they are not all six: an epoch may not come after one.
OUTPUT_SNAPSHOTS = {"epoch": [3, 4, 5]}


def _write_table(name):
    """Write a table of TABLES to the temporary directory, once, and return its path."""
    path = TEMP_DIR / f"{name}.txt"
    if not path.exists():
        hubble, mass_power, phi_power, masses, functions = TABLES[name]
        lines = [
            f"# source: {name}, made up for this test",
            f"# h: {hubble}",
            f"# mass_h_power: {mass_power}",
            f"# phi_h_power: {phi_power}",
        ]
        for redshift, densities in functions.items():
            lines += [f"{redshift} {m} {phi}" for m, phi in zip(masses, densities, strict=True)]
        path.write_text("\n".join(lines) + "\n")
    return str(path)


def _execute(
    name, parameters, snapshots=None, pre_timestep=None, post_snapshot=("sham_match_stellar_mass",)
):
    """Run a pipeline on the fixture; return (returncode, log, output directory).

    ``parameters`` None runs the shipped file with only its output directory changed.
    ``post_snapshot`` names the matching modules, in their order; it may be empty.
    """
    if compiled_model() != "sham":
        raise TestSkipped(f"selected model is {compiled_model()!r}, not sham")
    if compiled_simulation() != PACKAGE_SIMULATION:
        raise TestNotApplicable(
            f"selected package is {compiled_simulation()}; the fixture is {PACKAGE_SIMULATION}'s"
        )
    if not MIMIC_EXE.exists():
        raise TestSkipped("Mimic not built")

    config = yaml.safe_load(RUN_FILE.read_text())
    output_dir = TEMP_DIR / name
    output_dir.mkdir()
    config["output"]["output_directory"] = str(output_dir)
    if parameters is not None:
        parameters = dict(parameters)
        for key, value in list(parameters.items()):
            if key.endswith("TargetTable") and value in TABLES:
                parameters[key] = _write_table(value)
        if pre_timestep is None:
            pre_timestep = ["sham_halo_history", "sham_retire_orphans"]
        config["model"]["seed_all_subhalos"] = True
        config["output"]["snapshot_list"] = snapshots or list(range(len(REDSHIFTS)))
        config["modules"] = {
            "pre_timestep": [{module: "process_full_halo"} for module in pre_timestep],
            "parameters": parameters,
        }
        if post_snapshot:
            config["modules"]["post_snapshot"] = [{m: "process_snapshot"} for m in post_snapshot]
    run_file = TEMP_DIR / f"{name}.yaml"
    run_file.write_text(yaml.safe_dump(config, sort_keys=False))
    returncode, stdout, stderr = run_mimic(run_file)
    return returncode, stdout + stderr, output_dir


def _read(name, execution, snapshots=None):
    """Check that a run completed; return ({snapshot: Galaxies rows}, log lines of the module)."""
    returncode, log, output_dir = execution
    assert returncode == 0, f"{name}: the run failed (rc={returncode}):\n{log}"
    assert check_no_memory_leaks(log), f"{name}: the run leaked memory"
    rows = {}
    for path in sorted(output_dir.glob("sham_*.hdf5")):
        with h5py.File(path, "r") as handle:
            for group in (key for key in handle if key.startswith("Snap")):
                rows[int(group[4:])] = handle[group]["Galaxies"][()]
    assert sorted(rows) == (snapshots or list(range(len(REDSHIFTS)))), f"{name}: {sorted(rows)}"
    prefixes = ("SHAM setup ", "SHAM floor ", "SHAM audit ")
    return rows, [line for line in log.splitlines() if line.startswith(prefixes)]


def _run(name, parameters, snapshots=None):
    """Run to completion; return what _read() does."""
    return _read(name, _execute(name, parameters, snapshots), snapshots)


@functools.lru_cache(maxsize=None)
def _shared_execution(name):
    """The _execute() of one run of RUNS, made once whether or not it completes."""
    return _execute(name, RUNS[name], OUTPUT_SNAPSHOTS.get(name))


@functools.lru_cache(maxsize=None)
def _shared_run(name):
    """What _read() gives for one run of RUNS, used by every test that reads it."""
    return _read(name, _shared_execution(name), OUTPUT_SNAPSHOTS.get(name))


# ---------------------------------------------------------------------------
# Hashes and random numbers
# ---------------------------------------------------------------------------

WORD = (1 << 64) - 1
PERSISTENT = WORD


def mix(x):
    """The splitmix64 finaliser of Steele, Lea and Flood (2014)."""
    x = (x + 0x9E3779B97F4A7C15) & WORD
    x = ((x ^ (x >> 30)) * 0xBF58476D1CE4E5B9) & WORD
    x = ((x ^ (x >> 27)) * 0x94D049BB133111EB) & WORD
    return x ^ (x >> 31)


def hash_name(text):
    """Hash of a name, byte by byte."""
    value = 0
    for byte in text.encode("ascii"):
        value = mix(value ^ byte)
    return value


def tie_hash(seed, rank_property, parameter, galaxy_id):
    """Signed hash that orders rows with equal values, ascending."""
    key = mix(mix(mix(seed) ^ hash_name(rank_property)) ^ parameter)
    value = mix(key ^ galaxy_id)
    return value - (1 << 64) if value >> 63 else value


def gaussian(seed, stream, snapshot, galaxy_id):
    """Standard Gaussian of a row in a named stream (Box and Muller 1958)."""
    key = mix(mix(mix(mix(seed) ^ hash_name(stream)) ^ snapshot) ^ galaxy_id)
    u0, u1 = (((mix(key ^ mix(i)) >> 12) + 0.5) * 2.0**-52 for i in (0, 1))
    return math.sqrt(-2.0 * math.log(u0)) * math.cos(2.0 * math.pi * u1)


# ---------------------------------------------------------------------------
# Rank properties
# ---------------------------------------------------------------------------


def formation_redshift(history):
    """Redshift at which a mass history first reached half its last value; None if unresolved."""
    seen = [(s, float(mass)) for s, mass in enumerate(history) if mass != -1.0]
    if not seen:
        return None
    half = seen[-1][1] / 2.0
    if half <= 0.0 or seen[0][1] > half:
        return None
    after = next(i for i, (_, mass) in enumerate(seen) if mass >= half)
    if seen[after][1] == half:
        return REDSHIFTS[seen[after][0]]
    (s_b, m_b), (s_a, m_a) = seen[after - 1], seen[after]
    if m_b <= 0.0:
        return None
    fraction = math.log(half / m_b) / math.log(m_a / m_b)
    return REDSHIFTS[s_b] + fraction * (REDSHIFTS[s_a] - REDSHIFTS[s_b])


def epoch_snapshot(parameters):
    """The snapshot nearest in redshift to the run file's epoch, the earlier of two."""
    return int(np.argmin(np.abs(REDSHIFTS - parameters["ShamStellarMassEpoch"])))


def rank_value(row, snapshot, parameters):
    """A row's rank property, or None if it is unresolved."""
    name = parameters["ShamStellarMassProperty"]
    direct = {"vpeak": "ShamVpeak", "mpeak": "ShamMpeak", "vmax": "Vmax", "mvir": "Mvir"}
    if name in direct:
        return float(row[direct[name]])
    if name == "valpha":
        vmax, vvir = float(row["ShamVmaxAtMpeak"]), float(row["ShamVvirAtMpeak"])
        alpha = parameters["ShamStellarMassAlpha"]
        return vvir * math.pow(vmax / vvir, alpha) if vmax > 0 and vvir > 0 else None
    resolved_at = int(row["ShamSnapResolved"])
    if name == "major_merger_mass":
        return float(row["ShamMajorMergerMass"]) if resolved_at >= 0 else None
    history = row["ShamMpeakHistory"]
    if name == "mass_at_epoch":
        epoch = epoch_snapshot(parameters)
        if not 0 <= resolved_at <= epoch:
            return None
        return float([mass for mass in history[: epoch + 1] if mass != -1.0][-1])
    assert name == "formation_redshift", name
    return formation_redshift(history[: snapshot + 1])


def tie_parameter(parameters):
    """The bits that tell two uses of one property apart."""
    if "ShamStellarMassAlpha" in parameters:
        # + 0.0 because -0 and 0 are one parameter
        return int(np.float64(parameters["ShamStellarMassAlpha"] + 0.0).view(np.uint64))
    return epoch_snapshot(parameters) if "ShamStellarMassEpoch" in parameters else 0


# ---------------------------------------------------------------------------
# Mass functions, in log10 M [Msun] and per dex, at the simulation's h
# ---------------------------------------------------------------------------

GAUSS_X, GAUSS_W = np.polynomial.legendre.leggauss(20)


class SmoothFunction:
    """A mass function given by a formula between break points, integrated by quadrature."""

    def __init__(self, phi, breaks):
        self.phi, self.breaks = phi, np.asarray(breaks)
        self.low, self.high = self.breaks[0], self.breaks[-1]
        parts = [self._panel(a, b) for a, b in zip(self.breaks[:-1], self.breaks[1:], strict=True)]
        self.above_break = np.append(np.cumsum(parts[::-1])[::-1], 0.0)
        self.total = self.above_break[0]

    def _panel(self, low, high):
        half = 0.5 * (high - low)
        return half * float(GAUSS_W @ self.phi(low + half * (1.0 + GAUSS_X)))

    def between(self, low, high):
        inside = self.breaks[(self.breaks > low) & (self.breaks < high)]
        edges = np.concatenate(([low], inside, [high]))
        return sum(self._panel(a, b) for a, b in zip(edges[:-1], edges[1:], strict=True))

    def inverse(self, density):
        """log10 M at which the density above it is the one given; None beyond the total."""
        if density > self.total * (1.0 + 1.0e-9):
            return None
        if density >= self.total:
            return float(self.low)
        i = int(np.nonzero(self.above_break >= density)[0][-1])
        top = self.breaks[i + 1]
        return brentq(
            lambda m: self.above_break[i + 1] + self._panel(m, top) - density,
            self.breaks[i],
            top,
            xtol=1.0e-13,
        )

    def scattered(self, offset):
        """The mass after scatter: without scatter, the offset mass itself."""
        return offset

    unscattered = scattered


def schechter_function():
    """The double Schechter function of SCHECHTER."""
    ratio = HUBBLE / SCHECHTER["ShamTargetHubble"]
    log_mstar = SCHECHTER["ShamTargetLogMstar"] - 2.0 * math.log10(ratio)
    terms = [
        (SCHECHTER[f"ShamTargetPhi{i}"] * ratio**3, SCHECHTER[f"ShamTargetAlpha{i}"] + 1.0)
        for i in (1, 2)
    ]

    def phi(log_mass):
        x = 10.0 ** (log_mass - log_mstar)
        return math.log(10.0) * np.exp(-x) * sum(norm * x**power for norm, power in terms)

    high = log_mstar + math.log10(120.0)
    return SmoothFunction(phi, np.linspace(SCHECHTER["ShamTargetLogMassFloor"], high, 1001))


def table_function(name, redshift):
    """A table of TABLES at one redshift between its first and last."""
    hubble_ref, mass_power, phi_power, masses, functions = TABLES[name]
    shift = math.log10(HUBBLE / hubble_ref)
    nodes = np.array(masses) + mass_power * shift
    log_phi = [
        np.interp(redshift, list(functions), [f[i] for f in functions.values()]) + phi_power * shift
        for i in range(len(masses))
    ]
    fine = np.unique(
        np.concatenate([np.linspace(a, b, 101) for a, b in zip(nodes[:-1], nodes[1:], strict=True)])
    )
    return SmoothFunction(lambda m: 10.0 ** np.interp(m, nodes, log_phi), fine)


class Deconvolved:
    """The intrinsic mass function whose scattered masses follow a target (Richardson-Lucy)."""

    def __init__(self, target, sigma):
        span = target.high - target.low
        cells = math.ceil(span / min(0.0125, sigma / 10.0) - 1.0e-9)
        self.edges = target.low + span * np.arange(cells + 1) / cells
        self.width = width = span / cells
        mean = (
            np.array(
                [target.between(a, b) for a, b in zip(self.edges[:-1], self.edges[1:], strict=True)]
            )
            / width
        )

        # An object starts anywhere in its cell, so its chance to land a distance away is a second
        # difference of the integral of the normal integral. That is written as max(x, 0) plus a
        # tail, whose first part differs only at distance 0: the tail alone keeps its digits.
        def tail(x):
            z = np.abs(x) / sigma
            return sigma * (np.exp(-0.5 * z * z) / math.sqrt(2.0 * math.pi) - z * ndtr(-z))

        distance = np.abs(np.subtract.outer(np.arange(cells), np.arange(cells))) * width
        self.kernel = (tail(distance + width) - 2 * tail(distance) + tail(distance - width)) / width
        self.kernel += np.eye(cells)
        kept = self.kernel.sum(axis=0)
        psi = mean.copy()
        for _ in range(200):
            psi *= (self.kernel.T @ (mean / (self.kernel @ psi))) / kept
        self.psi, self.low = psi, float(target.low)
        self.above_edge = np.append(np.cumsum(psi[::-1])[::-1], 0.0) * width
        self.total = self.above_edge[0]

        self.reconvolved = self.kernel @ psi
        # For the correction of offset masses: S_j, and the change of K psi across each cell.
        self.target = target
        self.held = np.append(np.cumsum(self.reconvolved[::-1])[::-1], 0.0) * width
        change = np.gradient(self.reconvolved) if cells > 1 else np.zeros(1)
        self.change = np.clip(change, -2 * self.reconvolved, 2 * self.reconvolved)
        centres = 0.5 * (self.edges[1:] + self.edges[:-1])
        objects = VOLUME * np.array([target.between(edge, target.high) for edge in self.edges[:-1]])
        margin = 2.0 * sigma + 1.0e-9
        used = (
            (centres - target.low > margin)
            & (target.high - centres > margin)
            & (objects >= 1.0 - 1.0e-9)
        )
        error = np.abs(np.log10(self.reconvolved[used] / mean[used]))
        self.reconvolution = float(error.max()) if used.any() else None

    def inverse(self, density):
        """As SmoothFunction.inverse()."""
        if density > self.total * (1.0 + 1.0e-9):
            return None
        if density >= self.total:
            return self.low
        i = int(np.nonzero(self.above_edge >= density)[0][-1])
        return float(self.edges[i + 1] - (density - self.above_edge[i + 1]) / self.psi[i])

    def scattered(self, offset):
        """The mass after scatter of an offset mass: corrected within the target's range."""
        if not self.low < offset < self.edges[-1]:
            return offset
        j = min(int(np.searchsorted(self.edges, offset, side="right")) - 1, len(self.psi) - 1)
        t = (offset - self.edges[j]) / self.width
        inside = self.width * (1 - t) * (self.reconvolved[j] + self.change[j] * t / 2)
        return self.target.inverse(min(self.held[j + 1] + inside, self.target.total))

    def unscattered(self, mass):
        """The offset mass that scattered() takes to a mass."""
        high = float(self.edges[-1])
        if not self.low <= mass < high:
            return mass
        if self.scattered(self.low) >= mass:
            return self.low
        return brentq(
            lambda x: self.scattered(x) - mass if x < high else high - mass,
            self.low,
            high,
            xtol=1.0e-12,
        )

    def leakage(self, lowest):
        """Mass above which leaving out everything below ``lowest`` changes little."""
        share = np.clip((self.edges[1:] - lowest) / self.width, 0.0, 1.0)
        holds = self.kernel @ (self.psi * share) > 0.95 * self.reconvolved
        failing = np.nonzero(~holds)[0]
        first = failing[-1] + 1 if len(failing) else 0
        return self.scattered(float(self.edges[first])) if first < len(holds) else None


@functools.lru_cache(maxsize=None)
def target_function(table, redshift, sigma):
    """The function masses are assigned from: the target itself without scatter."""
    target = schechter_function() if table is None else table_function(table, redshift)
    return target if sigma == 0 else Deconvolved(target, sigma)


# ---------------------------------------------------------------------------
# The expected matching
# ---------------------------------------------------------------------------


def assigned_from(snapshot, parameters):
    """The function a snapshot's masses are assigned from."""
    table = parameters.get("ShamStellarMassTargetTable")
    redshift = parameters.get("ShamStellarMassTargetRedshift")
    if redshift == "snapshot":
        redshift = float(REDSHIFTS[snapshot])
    return target_function(table, redshift, parameters["ShamStellarMassScatter"])


def expected_matching(rows, snapshot, parameters):
    """Status and log10 M of every row, and what the audit line says of the snapshot."""
    seed, name = parameters["ShamSeed"], parameters["ShamStellarMassProperty"]
    sigma = parameters["ShamStellarMassScatter"]
    function = assigned_from(snapshot, parameters)

    ids = [int(i) for i in rows["UniqueGalaxyID"]]
    catalogue = [i for i, v in enumerate(rows["ShamVpeak"]) if v >= parameters["ShamMinVpeak"]]
    values = {i: rank_value(rows[i], snapshot, parameters) for i in catalogue}
    resolved = [i for i in catalogue if values[i] is not None]
    bits = tie_parameter(parameters)
    order = sorted(
        catalogue,
        key=lambda i: (
            values[i] is None,
            0.0 if values[i] is None else -float(np.float32(values[i])),
            tie_hash(seed, name, bits, ids[i]),
        ),
    )

    status, log_mass = [0] * len(rows), [None] * len(rows)
    stream_snapshot = PERSISTENT if parameters["ShamPersistentScatter"] else snapshot
    for rank, i in enumerate(order):
        mass = function.inverse((rank + 0.5) / VOLUME)
        if values[i] is None:
            status[i] = -1
        elif mass is None:
            status[i] = -2
        else:
            status[i] = 1
            deviate = gaussian(seed, "stellar_mass.scatter", stream_snapshot, ids[i])
            log_mass[i] = function.scattered(mass + sigma * deviate)

    assignable = min(len(resolved) / VOLUME, function.total)
    leakage = None
    if resolved and function.inverse(0.5 / VOLUME) is not None:
        lowest = function.inverse(assignable)
        leakage = lowest if sigma == 0 else function.leakage(lowest)
    audit = {
        "candidates": len(catalogue),
        "resolved": len(resolved),
        "assigned": status.count(1),
        "unresolved": status.count(-1),
        "beyond": status.count(-2),
        "assignable_density": assignable,
        "reconvolution_dex": None if sigma == 0 else function.reconvolution,
        "leakage_log_mass": leakage,
    }
    return status, log_mass, audit


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def test_every_row_follows_the_definitions():
    """
    Test the status, the mass and the flag of every row of every run of RUNS.

    Expected: the status and ShamGhost equal, and log10 M within MASS_TOLERANCE, of what this file
              calculates for the row's rank; without scatter the mass shows the rank.
    Validates: the eight rank properties, ties between FoF groups, both kinds of target, a table at
               the snapshot's and at a fixed redshift, scatter drawn at each snapshot and
               persistent, and all statuses.
    """
    seen, tied_groups = set(), 0
    for name, parameters in RUNS.items():
        for snapshot, rows in _shared_run(name)[0].items():
            status, log_mass, _ = expected_matching(rows, snapshot, parameters)
            for row, want, want_mass in zip(rows, status, log_mass, strict=True):
                where = f"{name}, snapshot {snapshot}, ID {row['UniqueGalaxyID']}"
                assert (
                    row["StellarMassStatus"] == want
                ), f"{where}: status {row['StellarMassStatus']}, expected {want}"
                assert row["ShamGhost"] == (0 if want == 1 else 1), f"{where}: {row['ShamGhost']}"
                if want != 1:
                    assert row["StellarMass"] == 0.0, f"{where}: mass {row['StellarMass']}"
                    continue
                found = math.log10(float(row["StellarMass"]) * 1.0e10 / HUBBLE)
                assert (
                    abs(found - want_mass) <= MASS_TOLERANCE
                ), f"{where}: log10 M {found:.8f}, expected {want_mass:.8f}"
            seen.update((parameters["ShamStellarMassProperty"], s) for s in status)
            if name == "merger":
                tied = rows[(rows["StellarMassStatus"] == 1) & (rows["ShamMajorMergerMass"] == 0)]
                tied_groups = max(tied_groups, len(set(tied["UniqueCentralGalaxyID"])))
    assert {s for _, s in seen} == {1, 0, -1, -2}, f"not every status was tested: {seen}"
    for rank_property in ("mass_at_epoch", "major_merger_mass"):
        assert {(rank_property, 1), (rank_property, -1)} <= seen, f"{rank_property}: {seen}"
    assert tied_groups >= 3, f"rows of {tied_groups} FoF groups were assigned at one equal value"


def _fields(line):
    """The keys and values of a log line; source= is last and may hold spaces."""
    head, _, source = line.partition(" source=")
    pairs = [item.split("=", 1) for item in head.split(" ")[2:]]
    if source:
        pairs.append(("source", source))
    fields = dict(pairs)
    assert len(fields) == len(pairs), f"a key is given twice: {line!r}"
    return fields


def _assert_fields(where, fields, expected):
    """Compare the keys in order, words and counts exactly, and numbers to 1e-5."""
    assert list(fields) == list(expected), f"{where}: keys {list(fields)}"
    for key, want in expected.items():
        if want is None or fields[key] == "unavailable":
            assert (
                want is None and fields[key] == "unavailable"
            ), f"{where}: {key}={fields[key]}, expected {want!r}"
        elif isinstance(want, float):
            assert abs(float(fields[key]) - want) <= 1.0e-5 * max(
                abs(want), 1.0e-9
            ), f"{where}: {key}={fields[key]}, expected {want!r}"
        else:
            assert fields[key] == str(want), f"{where}: {key}={fields[key]}, expected {want}"


def assert_setup_line(where, line, parameters, quantity="stellar_mass"):
    """The setup line of a module, from its parameters under the stellar module's names."""
    table = parameters.get("ShamStellarMassTargetTable")
    has_epoch = "ShamStellarMassEpoch" in parameters
    epoch = epoch_snapshot(parameters) if has_epoch else None
    rho_s = parameters.get("ShamStellarMassRhoS")
    assert line.startswith("SHAM setup "), f"{where}: {line}"
    _assert_fields(
        f"{where}, setup",
        _fields(line),
        {
            "quantity": quantity,
            "property": parameters["ShamStellarMassProperty"],
            "alpha": parameters.get("ShamStellarMassAlpha"),
            "epoch_snapshot": epoch,
            "epoch_redshift": float(REDSHIFTS[epoch]) if has_epoch else None,
            "scatter": float(parameters["ShamStellarMassScatter"]),
            "rho_s": None if rho_s is None else float(rho_s),
            "target": "schechter" if table is None else "table",
            "source": f"{table}, made up for this test" if table else None,
        },
    )


def assert_snapshot_lines(
    where, floor, audit, galaxies, snapshot, parameters, quantity="stellar_mass"
):
    """The floor and audit lines of a snapshot, against its rows; returns the audit's fields.

    A coupling changes which rows are assigned and never how many, so the expected counts are those
    of the order before it.
    """
    assert floor.startswith("SHAM floor ") and audit.startswith("SHAM audit "), where
    expected = expected_matching(galaxies, snapshot, parameters)[2]
    _assert_fields(
        f"{where}, floor",
        _fields(floor),
        {
            "quantity": quantity,
            "snapshot": snapshot,
            "vpeak": float(parameters["ShamMinVpeak"]),
            "kind": "fixed",
            "bin_total": None,
            "bin_good": None,
            "rows": len(galaxies),
            "candidates": expected["candidates"],
            "density": expected["candidates"] / VOLUME,
        },
    )
    _assert_fields(
        f"{where}, audit",
        _fields(audit),
        {
            "quantity": quantity,
            "snapshot": snapshot,
            "z": float(REDSHIFTS[snapshot]),
            **expected,
        },
    )
    return expected


def test_log_lines():
    """
    Test every log line of every run of RUNS, field by field.

    Expected: one setup line, then a floor and an audit line for each output snapshot in order, with
              the values this file calculates, and "unavailable" for what does not exist.
    Validates: the lines describe the output that was written.
    """
    for name, parameters in RUNS.items():
        rows, lines = _shared_run(name)
        assert len(lines) == 1 + 2 * len(rows), f"{name}: {len(lines)} lines"
        assert_setup_line(name, lines[0], parameters)
        for i, (snapshot, galaxies) in enumerate(sorted(rows.items())):
            floor, audit = lines[1 + 2 * i : 3 + 2 * i]
            where = f"{name}, snapshot {snapshot}"
            assert_snapshot_lines(where, floor, audit, galaxies, snapshot, parameters)


def test_shipped_run_file():
    """
    Test the shipped run file with nothing changed but its output directory.

    Expected: each snapshot assigns EARLIER_ASSIGNED rows, and the row of each rank in ShamVpeak has
              its mass of EARLIER_MASSES within EARLIER_TOLERANCE.
    Validates: the shipped pipeline and parameters: zero scatter, a fixed floor and the Schechter
               target.
    """
    rows = _run("shipped", None)[0]
    for snapshot, assigned in enumerate(EARLIER_ASSIGNED):
        galaxies = rows[snapshot][rows[snapshot]["StellarMassStatus"] == 1]
        assert len(galaxies) == assigned, f"snapshot {snapshot}: {len(galaxies)} assigned"
        masses = galaxies["StellarMass"][np.argsort(-galaxies["ShamVpeak"])]
        for rank, (mass, earlier) in enumerate(zip(masses, EARLIER_MASSES, strict=False)):
            difference = abs(math.log10(float(mass) / earlier))
            assert (
                difference <= EARLIER_TOLERANCE
            ), f"snapshot {snapshot}, rank {rank}: {mass} is {difference:.2e} dex from {earlier}"


def test_shipped_coefficients_are_published():
    """
    Test the Schechter target of the shipped run file against Baldry et al. (2012).

    Expected: the six values the paper gives for the GAMA z < 0.06 double Schechter function, at
              h = 0.7, which the run file states in ShamTargetHubble.
    Validates: the published numbers the run file's science rests on are not changed unnoticed.
    """
    published = {
        "ShamTargetLogMstar": 10.66,
        "ShamTargetPhi1": 3.96e-3,
        "ShamTargetAlpha1": -0.35,
        "ShamTargetPhi2": 0.79e-3,
        "ShamTargetAlpha2": -1.47,
        "ShamTargetHubble": 0.7,
    }
    shipped = yaml.safe_load(RUN_FILE.read_text())["modules"]["parameters"]
    for name, value in published.items():
        assert float(shipped[name]) == value, f"{name} is {shipped[name]}, published {value}"


def test_repeat_and_seed():
    """
    Test that a run repeats, and what its seed decides.

    Expected: the same run file gives the same bytes in every field and the same log lines; another
              ShamSeed changes every scattered mass and no other field.
    Validates: every random number comes from the seed and the row, and an always resolved property
               keeps its statuses.
    """
    parameters = RUNS["schechter_scatter"]
    first, first_lines = _shared_run("schechter_scatter")
    again, again_lines = _run("repeated", parameters)
    other, _ = _run("reseeded", {**parameters, "ShamSeed": 43})
    assert first_lines == again_lines, "the log lines of the repeated run differ"
    changed = 0
    for snapshot, rows in first.items():
        for field in rows.dtype.names:
            where = f"snapshot {snapshot}, {field}"
            assert rows[field].tobytes() == again[snapshot][field].tobytes(), f"{where}: repeat"
            if field != "StellarMass":
                assert rows[field].tobytes() == other[snapshot][field].tobytes(), f"{where}: seed"
        # Two independent draws of width 0.2 dex round to one float with probability at most
        # log10(1 + 2^-23) / (0.2 sqrt(2 pi)) = 1.03e-7, so all 13 masses, over the snapshots,
        # differ with probability above 0.999998.
        assigned = rows["StellarMassStatus"] == 1
        differs = rows["StellarMass"] != other[snapshot]["StellarMass"]
        assert np.array_equal(differs, assigned), f"snapshot {snapshot}: {differs} for {assigned}"
        changed += int(differs.sum())
    assert changed == sum(EARLIER_ASSIGNED), f"{changed} masses changed"


def test_refused_runs():
    """
    Test that a run the module refuses stops at startup, before anything is read or written.

    Expected: a non-zero exit, the reason in the log, neither of the lines of OPENED_LINES, and no
              HDF5 file of any name. The same lines are in the log of a run that completes.
    Validates: the module's return code from init() reaches the exit status. Every refusal is tested
               in test_unit_sham_match_stellar_mass.c.
    """
    returncode, log, output_dir = _shared_execution("schechter")
    assert returncode == 0, f"the accepted run failed (rc={returncode}):\n{log}"
    for line in OPENED_LINES:
        assert line in log, f"a run that completes does not log {line!r}:\n{log}"
    assert (output_dir / "sham.hdf5").exists(), "a run that completes writes its master file"

    without_history = {
        k: v
        for k, v in RUNS["schechter"].items()
        if k not in ("ShamHistoryMinParticles", "ShamMajorMergerRatio")
    }
    cases = {
        "no_history": (without_history, [], "SHAM pipeline order: sham_halo_history must be"),
        "redshift": (
            {**RUNS["schechter"], "ShamTargetRedshiftMax": 0.1},
            None,
            "above ShamTargetRedshiftMax = 0.1",
        ),
    }
    for name, (parameters, pre_timestep, message) in cases.items():
        returncode, log, output_dir = _execute(name, parameters, pre_timestep=pre_timestep)
        assert returncode != 0, f"{name}: the run completed"
        assert message in log, f"{name}: the log does not hold {message!r}:\n{log}"
        for line in OPENED_LINES:
            assert line not in log, f"{name}: the refused run logged {line!r}:\n{log}"
        written = sorted(output_dir.rglob("*.hdf5"))
        assert not written, f"{name}: the refused run wrote {written}"


def test_run_without_a_floor():
    """
    Test a run that starts, and whose floor cannot be found at snapshot 1, the first with a halo.

    Expected: a non-zero exit, the reason in the log after the run was opened, and no galaxy written.
    Validates: the module's return code from a snapshot reaches the exit status.
    """
    parameters = {k: v for k, v in RUNS["schechter"].items() if k != "ShamMinVpeak"}
    parameters.update(ShamCompletenessFraction=0.9, ShamMinParticles=100)
    returncode, log, output_dir = _execute("no_floor", parameters)
    assert returncode != 0, "the run completed"
    message = "snapshot 1 has 1 rows but no bin of ShamVpeak"
    assert message in log, f"the log does not hold {message!r}:\n{log}"
    for line in OPENED_LINES:
        assert line in log[: log.index(message)], f"{line!r} is not logged before the failure"
    for path in output_dir.rglob("*.hdf5"):
        with h5py.File(path, "r") as handle:
            for group in (key for key in handle if key.startswith("Snap")):
                assert not len(handle[group]["Galaxies"]), f"rows in {path}"


def main():
    """Run every test in one temporary directory, with a subdirectory per run."""
    global TEMP_DIR
    TEMP_DIR = Path(tempfile.mkdtemp(prefix="mimic_sham_match_"))
    try:
        return run_test_suite(
            [
                test_every_row_follows_the_definitions,
                test_log_lines,
                test_shipped_run_file,
                test_shipped_coefficients_are_published,
                test_repeat_and_seed,
                test_refused_runs,
                test_run_without_a_floor,
            ],
            "sham_match_stellar_mass (test_integration_sham_match_stellar_mass.py)",
        )
    finally:
        shutil.rmtree(TEMP_DIR, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
