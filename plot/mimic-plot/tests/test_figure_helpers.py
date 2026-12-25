#!/usr/bin/env python3
"""Unit tests for the physics helpers inside the hod and sham figure packages.

Covers: the HOD occupation law() (and its mean_lambda and mean_ncen parts), host_lookup(),
the unmatched-satellite count of realised_occupation(),
nfw_enclosed_fraction(), the target line of the SHAM stellar and black hole mass functions (a
double Schechter function converted to the simulation's h from its floor, a table read with its
h conversion at the output's or a fixed redshift, and what is said when there is no line), the
skip without black holes, that the model's bins fill the displayed range, what a
malformed table gives, and that the stellar figure's model shows in every populated bin.
Needs no Mimic output.
"""

import contextlib
import importlib
import math
import sys
import tempfile
from pathlib import Path
from unittest import mock

import matplotlib.pyplot as plt
import numpy as np
import yaml

HERE = Path(__file__).resolve().parent
MIMIC_PLOT_DIR = HERE.parent
REPO_ROOT = HERE.parent.parent.parent
sys.path.insert(0, str(MIMIC_PLOT_DIR))
sys.path.insert(0, str(REPO_ROOT / "tests"))

from framework import run_test_suite


def load_figure_package(model):
    """Import models/<model>/plots/figures as `figures`, replacing any earlier package."""
    for name in [m for m in sys.modules if m == "figures" or m.startswith("figures.")]:
        del sys.modules[name]
    plots_dir = str(REPO_ROOT / "models" / model / "plots")
    sys.path.insert(0, plots_dir)
    try:
        return importlib.import_module("figures")
    finally:
        sys.path.remove(plots_dir)


HOD = load_figure_package("hod")
HOD_OCCUPATION = HOD.hod_occupation
HOD_PROFILE = HOD.hod_satellite_profile
SHAM = load_figure_package("sham")
SHAM_SMF = SHAM.stellar_mass_function
SHAM_BHMF = SHAM.black_hole_mass_function
SHAM_TARGET = SHAM.matched_mass_function

OCCUPATION = {
    "HODLogMmin": 12.0,
    "HODSigmaLogM": 0.3,
    "HODLogM0": 11.0,
    "HODLogM1": 13.0,
    "HODAlpha": 1.0,
}


def test_satellite_mean_is_zero_at_and_below_m0():
    """lambda = 0 for M <= 10^HODLogM0, so the satellite mean and variance vanish there."""
    log_m = np.array([8.0, 10.99, 11.0])
    assert HOD_OCCUPATION.mean_lambda(log_m, OCCUPATION).tolist() == [0.0, 0.0, 0.0]
    mean, variance = HOD_OCCUPATION.law(log_m, OCCUPATION)["sat"]
    assert mean.tolist() == [0.0, 0.0, 0.0] and variance.tolist() == [0.0, 0.0, 0.0]


def test_alpha_zero_gives_unit_lambda_above_m0_only():
    """With HODAlpha = 0 the satellite mean is 1 above the cutoff and 0 at or below it."""
    flat = dict(OCCUPATION, HODAlpha=0.0)
    lam = HOD_OCCUPATION.mean_lambda(np.array([10.0, 11.0, 11.0001, 13.0, 15.0]), flat)
    assert lam.tolist() == [0.0, 0.0, 1.0, 1.0, 1.0]


def test_law_reproduces_the_zheng_form():
    """<Ncen>, lambda and the three means follow Zheng, Coil & Zehavi (2007) at known masses."""
    par = dict(OCCUPATION, HODAlpha=1.5)
    log_m = np.array([12.0, 13.0])
    p = HOD_OCCUPATION.mean_ncen(log_m, par)
    assert p[0] == 0.5, "<Ncen> = 1/2 at M = Mmin"
    assert np.isclose(p[1], 0.5 * (1.0 + math.erf(1.0 / 0.3)), rtol=1e-14)
    lam = ((10.0**13 - 10.0**11) / 10.0**13) ** 1.5
    assert np.isclose(HOD_OCCUPATION.mean_lambda(log_m, par)[1], lam, rtol=1e-12)
    law = HOD_OCCUPATION.law(log_m, par)
    assert np.allclose(law["cen"][0], p)
    assert np.isclose(law["sat"][0][1], p[1] * lam, rtol=1e-12)
    assert np.isclose(law["tot"][0][1], p[1] * (1.0 + lam), rtol=1e-12)


def test_law_variances_match_exact_enumeration():
    """Per-host variances equal the exact moments of Ncen ~ Bernoulli(p), Nsat ~ Poisson(lam)."""
    log_m = np.array([11.5, 12.0, 12.4, 13.2])
    law = HOD_OCCUPATION.law(log_m, OCCUPATION)
    p = HOD_OCCUPATION.mean_ncen(log_m, OCCUPATION)
    lam = HOD_OCCUPATION.mean_lambda(log_m, OCCUPATION)
    for i in range(len(log_m)):
        pmf = [math.exp(-lam[i]) * lam[i] ** n / math.factorial(n) for n in range(120)]
        moments = {key: [0.0, 0.0] for key in ("sat", "tot")}
        for present, weight in ((1, p[i]), (0, 1.0 - p[i])):
            for n, mass in enumerate(pmf):
                nsat = present * n
                for key, value in (("sat", nsat), ("tot", present * (1 + n))):
                    moments[key][0] += weight * mass * value
                    moments[key][1] += weight * mass * value**2
        for key, (first, second) in moments.items():
            assert np.isclose(law[key][0][i], first, rtol=1e-10, atol=1e-14), (key, i)
            assert np.isclose(law[key][1][i], second - first**2, rtol=1e-9, atol=1e-14), (key, i)
    assert np.allclose(law["cen"][1], p * (1.0 - p))


def make_halos(rows):
    """Build a halo recarray from (Type, HODGhost, UniqueGalaxyID, UniqueCentralGalaxyID) rows."""
    dtype = [
        ("Type", np.int32),
        ("HODGhost", np.int32),
        ("UniqueGalaxyID", np.int64),
        ("UniqueCentralGalaxyID", np.int64),
    ]
    return np.array(rows, dtype=dtype).view(np.recarray)


def test_host_lookup_maps_each_satellite_to_its_host_row():
    """Satellites resolve to the row of the Type 0 row carrying their central ID, in any order."""
    halos = make_halos(
        [
            (0, 0, 300, 300),  # 0 host, IDs deliberately out of order
            (0, 1, 100, 100),  # 1 host drawn absent
            (2, 0, -5, 100),  # 2 satellite of row 1
            (1, 0, 7, 7),  # 3 Type 1 row: neither host nor satellite
            (2, 0, -6, 300),  # 4 satellite of row 0
            (2, 1, -7, 300),  # 5 scaffold satellite: not in the sample
            (2, 0, -8, 999),  # 6 satellite whose host is absent
            (0, 0, 200, 200),  # 7 host
            (2, 0, -9, 200),  # 8 satellite of row 7
        ]
    )
    host_rows, sat_rows, sat_host = HOD.host_lookup(halos)
    assert sorted(host_rows.tolist()) == [0, 1, 7]
    assert sat_rows.tolist() == [2, 4, 8], "Only sample satellites with a found host remain"
    assert sat_host.tolist() == [1, 0, 7]


def test_host_lookup_with_no_hosts_or_no_satellites_is_empty():
    """Either population empty gives empty satellite arrays, never an indexing error."""
    only_hosts = make_halos([(0, 0, 1, 1), (0, 0, 2, 2)])
    hosts, sats, sat_host = HOD.host_lookup(only_hosts)
    assert hosts.tolist() == [0, 1] and len(sats) == 0 and len(sat_host) == 0
    only_sats = make_halos([(2, 0, -1, 9)])
    hosts, sats, sat_host = HOD.host_lookup(only_sats)
    assert len(hosts) == 0 and len(sats) == 0 and len(sat_host) == 0


def test_realised_occupation_counts_satellites_whose_host_is_missing():
    """Satellites with no Type 0 host are counted as unmatched and enter no host's occupation."""
    dtype = [
        ("Type", np.int32),
        ("Mvir", np.float32),
        ("HODGhost", np.int32),
        ("UniqueGalaxyID", np.int64),
        ("UniqueCentralGalaxyID", np.int64),
    ]
    halos = np.array(
        [
            (0, 100.0, 0, 1, 1),  # host of 1e12 Msun/h with its central
            (2, 0.0, 0, -1, 1),  # satellite of that host
            (2, 0.0, 0, -2, 999),  # satellite whose host is not in the data
        ],
        dtype=dtype,
    ).view(np.recarray)
    edges = np.array([11.5, 12.5])
    occ = HOD_OCCUPATION.realised_occupation(halos, edges, OCCUPATION)
    assert occ["unmatched"] == 1
    assert occ["hosts"].tolist() == [1]
    assert occ["cen"][0] == 1.0 and occ["sat"][0] == 1.0 and occ["tot"][0] == 2.0


def test_nfw_enclosed_fraction_is_continuous_across_the_series_switch():
    """The series branch (c < 0.1) and the closed form (c >= 0.1) agree where they meet."""
    switch = HOD_PROFILE.NFW_SERIES_LIMIT
    x = np.linspace(0.0, 1.0, 41)
    below = HOD_PROFILE.nfw_enclosed_fraction(x, np.nextafter(switch, 0.0))
    above = HOD_PROFILE.nfw_enclosed_fraction(x, switch)
    assert np.allclose(below, above, rtol=0.0, atol=1e-12), np.abs(below - above).max()
    # Each branch also meets the textbook closed form away from the switch.
    for c in (0.05, 0.5, 5.0, 50.0):
        reference = (np.log1p(c * x) - c * x / (1.0 + c * x)) / (np.log1p(c) - c / (1.0 + c))
        got = HOD_PROFILE.nfw_enclosed_fraction(x, c)
        assert np.allclose(got, reference, rtol=1e-8, atol=1e-10), c


def test_nfw_enclosed_fraction_limits_and_monotonicity():
    """0 at the centre, 1 at the virial radius, monotone, and finite for tiny concentrations."""
    x = np.linspace(0.0, 1.0, 201)
    for c in (1e-8, 1e-3, 0.09, 0.1, 1.0, 10.0, 300.0):
        f = HOD_PROFILE.nfw_enclosed_fraction(x, c)
        assert np.all(np.isfinite(f)), c
        assert f[0] == 0.0 and np.isclose(f[-1], 1.0, rtol=1e-12), c
        assert np.all(np.diff(f) >= 0.0), c
    assert np.allclose(HOD_PROFILE.nfw_enclosed_fraction(x, 1e-8), x**2, atol=1e-7)


TARGET = {
    "ShamTargetLogMstar": 10.66,
    "ShamTargetPhi1": 3.96e-3,
    "ShamTargetAlpha1": -0.35,
    "ShamTargetPhi2": 0.79e-3,
    "ShamTargetAlpha2": -1.47,
    "ShamTargetHubble": 0.7,
    "ShamTargetLogMassFloor": 8.0,
}


def schechter(log_mass, log_ms, phi1, phi2):
    """Double Schechter per dex with the target's slopes, from converted parameters."""
    x = 10.0 ** (np.asarray(log_mass) - log_ms)
    slopes = (TARGET["ShamTargetAlpha1"] + 1.0, TARGET["ShamTargetAlpha2"] + 1.0)
    return np.log(10.0) * np.exp(-x) * (phi1 * x ** slopes[0] + phi2 * x ** slopes[1])


def unprefixed(target):
    """The Schechter values of a ShamTarget* dict, keyed as the figures' helper reads them."""
    return {name[len("ShamTarget") :]: value for name, value in target.items()}


def test_target_mass_function_converts_to_the_simulation_h():
    """The h conversion gives the converted parameters worked out for two simulations.

    The first row is the worked example of the package README, micro-Uchuu's h. The second is the
    same calculation at the Millennium simulations' h, which the README does not quote.
    """
    log_mass = np.linspace(8.0, 12.0, 9)
    worked = (
        (0.6774, 10.68851, 3.58870e-3, 7.15927e-4),
        (0.73, 10.62355, 4.49127e-3, 8.95987e-4),
    )
    for h_sim, log_ms, phi1, phi2 in worked:
        got = SHAM_TARGET.schechter_mass_function(log_mass, unprefixed(TARGET), h_sim)
        expected = schechter(log_mass, log_ms, phi1, phi2)
        # The log masses are quoted to five decimals and the densities to six figures, which bounds
        # the agreement.
        assert np.allclose(got, expected, rtol=3e-4, atol=0.0), (h_sim, got / expected)


def test_target_mass_function_is_unconverted_at_the_published_h():
    """At h_sim = ShamTargetHubble the published parameters apply unchanged."""
    log_mass = np.linspace(8.0, 12.0, 9)
    got = SHAM_TARGET.schechter_mass_function(
        log_mass, unprefixed(TARGET), TARGET["ShamTargetHubble"]
    )
    expected = schechter(log_mass, 10.66, 3.96e-3, 0.79e-3)
    assert np.allclose(got, expected, rtol=1e-12, atol=0.0)


def stellar_mass_function_model(log_mass):
    """The model line that the SHAM figure draws for galaxies of these log10 masses [Msun].

    Returns (its x, its y, its marker, whether a black pixel is within 2 pixels of each point).
    """
    hubble_h = 0.7
    sample = np.rec.fromarrays(
        [
            np.array(10.0 ** (np.asarray(log_mass) - 10.0) * hubble_h, dtype=np.float32),
            np.zeros(len(log_mass), dtype=np.int32),
        ],
        names=["StellarMass", "ShamGhost"],
    )
    drawn = []

    def keep_model(fig, *_args, **_kwargs):
        axes = fig.axes[0]
        (line,) = [ln for ln in axes.lines if ln.get_label().startswith("Model (")]
        fig.canvas.draw()
        black = (np.asarray(fig.canvas.buffer_rgba())[..., :3] < 60).all(axis=2)
        seen = []
        for x, y in line.get_xydata():
            column, row = axes.transData.transform((x, y))
            if not np.isfinite(row):
                seen.append(False)
                continue
            row, column = int(black.shape[0] - row), int(column)
            seen.append(bool(black[row - 2 : row + 3, column - 2 : column + 3].any()))
        drawn.append((*line.get_data(), line.get_marker(), np.array(seen)))
        plt.close(fig)
        return "not saved"

    # A table target, so that no target line can be taken for the model.
    table = {"ShamStellarMassTargetTable": "a/table.txt", "ShamStellarMassTargetRedshift": "0"}
    params = {"EnabledModules": {"parameters": table}}
    with mock.patch.object(SHAM_SMF, "save_and_close_figure", keep_model):
        _, skipped = SHAM_SMF.plot(sample, 1.0e4, {"hubble_h": hubble_h}, params)
    assert skipped is None, skipped
    return drawn[0]


def test_stellar_mass_function_shows_separated_bins():
    """A populated bin between empty ones is seen, and the gaps beside it stay empty."""
    # One galaxy in each of two bins alone, and two in neighbouring bins.
    log_mass = [9.55, 10.25, 11.05, 11.15]
    x, y, marker, seen = stellar_mass_function_model(log_mass)
    populated = np.isfinite(y)
    assert np.allclose(x[populated], log_mass), x[populated]
    assert np.allclose(y[populated], 0.7**3 / 1.0e4 / 0.1), y[populated]
    assert seen[populated].all(), (x[populated], seen[populated])
    assert marker == "o", marker


def test_stellar_mass_function_draws_a_continuous_model_as_a_line():
    """Without a populated bin on its own the model is a line with no marker, seen in every bin."""
    x, y, marker, seen = stellar_mass_function_model(np.arange(9.05, 11.0, 0.1))
    populated = np.isfinite(y)
    assert populated.sum() == 20 and np.ptp(np.flatnonzero(populated)) == 19, x[populated]
    assert seen[populated].all(), (x[populated], seen[populated])
    assert marker == "None", marker


def stellar_mass_function_legend(parameters):
    """The legend labels of the SHAM stellar mass function of a small sample, and its skip message."""
    sample = np.rec.fromarrays(
        [np.logspace(-1.0, 1.0, 50, dtype=np.float32), np.zeros(50, dtype=np.int32)],
        names=["StellarMass", "ShamGhost"],
    )
    labels = []

    def keep_labels(fig, *_args, **_kwargs):
        labels.extend(text.get_text() for text in fig.axes[0].get_legend().get_texts())
        plt.close(fig)
        return "not saved"

    params = {"EnabledModules": {"parameters": parameters}}
    with mock.patch.object(SHAM_SMF, "save_and_close_figure", keep_labels):
        _, skipped = SHAM_SMF.plot(sample, 1.0e6, {"hubble_h": 0.7}, params)
    return labels, skipped


def test_stellar_mass_function_draws_a_schechter_target_and_names_an_unread_table():
    """The target line and its floor are drawn from the parameters; an unread table is named."""
    drawn, skipped = stellar_mass_function_legend(TARGET)
    assert skipped is None and {"Target (double Schechter)", "mass floor"} <= set(drawn), drawn
    table = {"ShamStellarMassTargetTable": "a/table.txt", "ShamStellarMassTargetRedshift": "0"}
    named, skipped = stellar_mass_function_legend(table)
    assert skipped is None and "Target table not read:\na/table.txt" in named, (named, skipped)
    assert not {"Target (double Schechter)", "mass floor"} & set(named), named
    labels, skipped = stellar_mass_function_legend({})
    assert not labels and "ShamTargetLogMstar" in skipped, (labels, skipped)


# A made-up table: two redshifts and two masses, given at h = 0.5 with masses going as h^-2 and
# densities as h^3.
TABLE_TEXT = """# source: made up for this test
# h: 0.5
# mass_h_power: -2
# phi_h_power: 3
# z  log10 M  log10 phi
1.0 10.0 -7.0
0.0  9.0 -2.0
0.0 10.0 -3.0
1.0  9.0 -4.0
"""
TABLE_H_SIM = 1.0  # so that masses move by -2 log10 2 and densities by 3 log10 2


def matched_figure(figure, parameters, redshift, log_mass=None, axes=None):
    """The target line (x, log10 y), the model line (x, y) and the legend of a mass function
    figure of galaxies of these log10 masses [Msun], without saving it."""
    if figure is SHAM_SMF:
        names, flag = ["StellarMass", "ShamGhost"], 0
    else:
        names, flag = ["BlackHoleMass", "BlackHoleMassStatus"], 1
    if log_mass is None:
        log_mass = np.linspace(9.0, 11.0, 20)
    mass = 10.0 ** (np.asarray(log_mass) - 10.0) * TABLE_H_SIM
    sample = np.rec.fromarrays(
        [mass.astype(np.float32), np.full(len(mass), flag, dtype=np.int32)], names=names
    )
    seen = {}

    def keep(fig, *_args, **_kwargs):
        fig.canvas.draw()  # a label that cannot be typeset raises here, as on saving
        axes = fig.axes[0]
        seen["legend"] = [text.get_text() for text in axes.get_legend().get_texts()]
        for line in axes.lines:
            if line.get_label().startswith("Target") and len(line.get_xdata()) > 0:
                x, y = line.get_data()
                seen["line"] = (np.asarray(x), np.log10(y))
            if line.get_label().startswith("Model ("):
                seen["model"] = tuple(np.asarray(v) for v in line.get_data())
        plt.close(fig)
        return "not saved"

    params = {"EnabledModules": {"parameters": parameters}}
    if axes:
        key = figure.__name__.rsplit(".", 1)[-1]
        params["PlotProfile"] = {"axes": {key: axes}}
    metadata = {"hubble_h": TABLE_H_SIM, "redshift": redshift}
    with mock.patch.object(figure, "save_and_close_figure", keep):
        _, skipped = figure.plot(sample, 1.0e6, metadata, params)
    assert skipped is None, skipped
    return seen


def test_table_target_is_read_at_the_output_or_a_fixed_redshift():
    """Values worked out by hand from a made-up table, at two redshifts and between them."""
    log2 = math.log10(2.0)
    # table log10 M = 9, 9.5 and 10, and log10 phi there at z = 0, 0.25 and 1
    log_mass = np.array([9.0, 9.5, 10.0]) - 2.0 * log2
    expected = {0.0: [-2.0, -2.5, -3.0], 0.25: [-2.5, -3.25, -4.0], 1.0: [-4.0, -5.5, -7.0]}
    with tempfile.TemporaryDirectory() as directory:
        path = str(Path(directory) / "table.txt")
        Path(path).write_text(TABLE_TEXT)
        for figure, prefix in ((SHAM_SMF, "ShamStellarMass"), (SHAM_BHMF, "ShamBlackHoleMass")):
            for output_z, given, read_at in (
                (0.0, "snapshot", 0.0),
                (0.25, "snapshot", 0.25),
                (1.0, "snapshot", 1.0),
                (1.0, 0.25, 0.25),
            ):
                parameters = {
                    f"{prefix}TargetTable": path,
                    f"{prefix}TargetRedshift": given,
                }
                seen = matched_figure(figure, parameters, output_z)
                case = (prefix, given, output_z, seen["legend"])
                x, log_phi = seen["line"]
                assert np.allclose([x[0], x[-1]], [log_mass[0], log_mass[-1]]), (case, x[0], x[-1])
                got = np.interp(log_mass, x, log_phi)
                want = np.array(expected[read_at]) + 3.0 * log2
                assert np.allclose(got, want, rtol=0.0, atol=1e-9), (case, got, want)
                assert f"Target (table at z = {read_at:.3f})" in seen["legend"], case
                assert "mass floor" not in seen["legend"], case


def test_table_target_without_a_mass_function_draws_no_line():
    """A redshift outside the table, or a file that is no table, leaves the line out and says so."""
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "table.txt"
        path.write_text(TABLE_TEXT)
        parameters = {
            "ShamStellarMassTargetTable": str(path),
            "ShamStellarMassTargetRedshift": "snapshot",
        }
        seen = matched_figure(SHAM_SMF, parameters, 2.0)
        assert "line" not in seen and "Target table has no z = 2" in seen["legend"], seen
        path.write_text("not a table\n")
        seen = matched_figure(SHAM_SMF, parameters, 0.0)
        assert "line" not in seen, seen["legend"]
        # The path is wrapped to fit the figure
        named = [text.replace("\n", "") for text in seen["legend"]]
        assert f"Target table not read:{path}" in named, seen["legend"]


def test_unread_table_path_with_dollar_signs_is_shown_as_it_is():
    """Text between two dollar signs is maths to matplotlib: here it would raise, or be typeset."""
    for path in ("no_such/a$x_$b.txt", "no_such/$x$.txt", r"no_such/\$a$b$.txt"):
        for figure, prefix in ((SHAM_SMF, "ShamStellarMass"), (SHAM_BHMF, "ShamBlackHoleMass")):
            parameters = {f"{prefix}TargetTable": path, f"{prefix}TargetRedshift": "snapshot"}
            legend = matched_figure(figure, parameters, 0.0)["legend"]
            (entry,) = [label for label in legend if label.startswith("Target")]
            # With no unescaped dollar sign matplotlib draws the text, each \$ as a dollar sign
            assert "$" not in entry.replace(r"\$", ""), (prefix, path, entry)
            shown = entry.replace(r"\$", "$")
            assert shown == f"Target table not read:\n{path}", (prefix, path, entry)


def test_schechter_target_runs_from_the_floor_in_both_figures():
    """The drawn line starts at the floor and follows the formula at the simulation's h."""
    for figure, prefix in ((SHAM_SMF, "ShamTarget"), (SHAM_BHMF, "ShamBlackHoleTarget")):
        parameters = {prefix + name: value for name, value in unprefixed(TARGET).items()}
        seen = matched_figure(figure, parameters, 0.0)
        x, log_phi = seen["line"]
        case = (prefix, x[0], x[-1], seen["legend"])
        assert x[0] == TARGET["ShamTargetLogMassFloor"], case
        # log10 Ms = 10.66 + 2 log10(0.7 / 1.0) and phi scales by (1.0 / 0.7)^3
        log_ms = 10.66 + 2.0 * math.log10(0.7)
        want = np.log10(schechter(x, log_ms, 3.96e-3 / 0.7**3, 0.79e-3 / 0.7**3))
        assert np.allclose(log_phi, want, rtol=0.0, atol=1e-9), prefix
        assert math.isclose(x[-1], log_ms + math.log10(120.0)), case
        assert {"Target (double Schechter)", "mass floor"} <= set(seen["legend"]), case


def test_model_bins_fill_the_displayed_range_and_use_their_true_width():
    """With an extended xmax and a decimal xmin, every row in the range is counted once."""
    # Rows below, inside and above the default ranges; the last is outside the displayed one
    log_mass = [8.95, 10.02, 10.03, 13.5, 14.0, 14.5]
    volume = 1.0e6
    for figure, prefix in ((SHAM_SMF, "ShamTarget"), (SHAM_BHMF, "ShamBlackHoleTarget")):
        parameters = {prefix + name: value for name, value in unprefixed(TARGET).items()}
        axes = {"xmin": 8.9, "xmax": 14.05}
        x, phi = matched_figure(figure, parameters, 0.0, log_mass, axes)["model"]
        width = (14.05 - 8.9) / 52  # 52 whole bins of nearly 0.1 dex
        assert len(x) == 52 and np.allclose(np.diff(x), width, rtol=0.0, atol=1e-9), np.diff(x)
        assert math.isclose(x[0], 8.9 + width / 2), x[0]
        populated = np.isfinite(phi)
        # one row near 8.95, two near 10.02, one at 13.5 and one at 14.0
        counts = phi[populated] * width * volume / TABLE_H_SIM**3
        assert np.allclose(counts, [1, 2, 1, 1], rtol=1e-9), (prefix, x[populated], counts)


def test_table_named_by_an_unquoted_number_is_not_opened():
    """YAML reads an unquoted 2026.10 as 2026.1, which names another table than Mimic opens."""
    with tempfile.TemporaryDirectory() as directory, contextlib.chdir(directory):
        Path("2026.10").write_text(TABLE_TEXT)
        # A table that differs: one dex higher at its point z = 0, log10 M = 9
        Path("2026.1").write_text(TABLE_TEXT.replace("0.0  9.0 -2.0", "0.0  9.0 -1.0"))
        run = "ShamStellarMassTargetTable: {}\nShamStellarMassTargetRedshift: snapshot\n"

        unquoted = matched_figure(SHAM_SMF, yaml.safe_load(run.format("2026.10")), 0.0)
        assert "line" not in unquoted and "model" in unquoted, unquoted["legend"]
        (entry,) = [label for label in unquoted["legend"] if label.startswith("Target")]
        assert "2026.1 is not a name" in entry and "Quote" in entry, entry

        quoted = matched_figure(SHAM_SMF, yaml.safe_load(run.format('"2026.10"')), 0.0)
        _, log_phi = quoted["line"]
        assert math.isclose(log_phi[0], -2.0 + 3.0 * math.log10(2.0)), log_phi[0]


def test_a_malformed_table_is_named_and_the_model_still_drawn():
    """What Mimic refuses in a table, changed after the run, leaves the line out."""
    source = "# source: made up for this test\n"
    broken = {
        "no source": TABLE_TEXT.replace(source, ""),
        "blank source": TABLE_TEXT.replace(source, "# source:\n"),
        "no h": TABLE_TEXT.replace("# h: 0.5\n", ""),
        "repeated h": TABLE_TEXT.replace("# h: 0.5\n", "# h: 0.5\n# h: 0.5\n"),
        "h zero": TABLE_TEXT.replace("# h: 0.5", "# h: 0"),
        "h infinite": TABLE_TEXT.replace("# h: 0.5", "# h: inf"),
        "power not finite": TABLE_TEXT.replace("# phi_h_power: 3", "# phi_h_power: nan"),
        "value not finite": TABLE_TEXT.replace("-7.0", "nan"),
        "rows off the grid": TABLE_TEXT + "0.5 11.0 -5.0\n",
    }
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "table.txt"
        parameters = {
            "ShamStellarMassTargetTable": str(path),
            "ShamStellarMassTargetRedshift": "snapshot",
        }
        for fault, text in broken.items():
            path.write_text(text)
            seen = matched_figure(SHAM_SMF, parameters, 0.0)
            assert "line" not in seen and "model" in seen, (fault, seen["legend"])
            named = [label.replace("\n", "") for label in seen["legend"]]
            assert f"Target table not read:{path}" in named, (fault, named)


def test_table_log_phi_limits_are_those_of_the_module():
    """log10 phi as the file writes it, before the h conversion: -12 to 2 is read, else not."""
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "table.txt"
        parameters = {
            "ShamStellarMassTargetTable": str(path),
            "ShamStellarMassTargetRedshift": "snapshot",
        }
        # -7.0 is the file's row at z = 1, log10 M = 10
        for value, read in (("-12", True), ("2", True), ("-12.001", False), ("2.001", False)):
            path.write_text(TABLE_TEXT.replace("-7.0", value))
            seen = matched_figure(SHAM_SMF, parameters, 0.0)
            assert ("line" in seen) == read, (value, seen["legend"])
            named = [label.replace("\n", "") for label in seen["legend"]]
            assert (f"Target table not read:{path}" in named) != read, (value, named)


def test_schechter_term_without_a_density_does_not_overflow():
    """phi2 = 0 with a steep alpha2, which the module accepts, leaves the first term alone."""
    values = unprefixed(dict(TARGET, ShamTargetPhi2=0.0, ShamTargetAlpha2=-200.5))
    log_mass = np.linspace(8.0, 12.0, 9)
    got = SHAM_TARGET.schechter_mass_function(log_mass, values, 0.7)
    want = schechter(log_mass, 10.66, 3.96e-3, 0.0)
    assert np.all(np.isfinite(got)) and np.allclose(got, want, rtol=1e-12, atol=0.0), got


def test_black_hole_mass_function_skips_without_assigned_black_holes():
    """A run that assigned no black hole mass, its module listed or not, skips the figure with a
    reason; a run with assigned rows draws it."""
    parameters = {"ShamBlackHoleTarget" + name: v for name, v in unprefixed(TARGET).items()}
    listed = {
        "EnabledModules": {
            "post_snapshot": [{"sham_match_black_hole_mass": "process_snapshot"}],
            "parameters": parameters,
        }
    }
    cases = (
        # What a run without the module writes, which has none of its parameters either
        ("not listed", {}, 0.0, [-3] * 5),
        # Positive masses, so that the status alone decides
        ("not listed, positive masses", {}, 1.0, [-3] * 5),
        ("listed, positive masses", listed, 1.0, [0, -1, -2, 0, -2]),
    )
    for case, params, mass, statuses in cases:
        sample = np.rec.fromarrays(
            [np.full(5, mass, dtype=np.float32), np.array(statuses, dtype=np.int32)],
            names=["BlackHoleMass", "BlackHoleMassStatus"],
        )
        with mock.patch.object(SHAM_BHMF, "save_and_close_figure") as save:
            path, skipped = SHAM_BHMF.plot(sample, 1.0e6, {"hubble_h": 0.7}, params)
        assert path is None and not save.called, (case, path)
        assert "sham_match_black_hole_mass" in skipped, (case, skipped)
    assert "model" in matched_figure(SHAM_BHMF, parameters, 0.0), "assigned rows are not drawn"


def main():
    """Run this file's tests via the shared framework runner."""
    return run_test_suite(
        [
            test_satellite_mean_is_zero_at_and_below_m0,
            test_alpha_zero_gives_unit_lambda_above_m0_only,
            test_law_reproduces_the_zheng_form,
            test_law_variances_match_exact_enumeration,
            test_host_lookup_maps_each_satellite_to_its_host_row,
            test_host_lookup_with_no_hosts_or_no_satellites_is_empty,
            test_realised_occupation_counts_satellites_whose_host_is_missing,
            test_nfw_enclosed_fraction_is_continuous_across_the_series_switch,
            test_nfw_enclosed_fraction_limits_and_monotonicity,
            test_target_mass_function_converts_to_the_simulation_h,
            test_target_mass_function_is_unconverted_at_the_published_h,
            test_stellar_mass_function_shows_separated_bins,
            test_stellar_mass_function_draws_a_continuous_model_as_a_line,
            test_stellar_mass_function_draws_a_schechter_target_and_names_an_unread_table,
            test_table_target_is_read_at_the_output_or_a_fixed_redshift,
            test_table_target_without_a_mass_function_draws_no_line,
            test_unread_table_path_with_dollar_signs_is_shown_as_it_is,
            test_schechter_target_runs_from_the_floor_in_both_figures,
            test_model_bins_fill_the_displayed_range_and_use_their_true_width,
            test_table_named_by_an_unquoted_number_is_not_opened,
            test_a_malformed_table_is_named_and_the_model_still_drawn,
            test_table_log_phi_limits_are_those_of_the_module,
            test_schechter_term_without_a_density_does_not_overflow,
            test_black_hole_mass_function_skips_without_assigned_black_holes,
        ],
        "Figure package helpers (test_figure_helpers.py)",
    )


if __name__ == "__main__":
    sys.exit(main())
