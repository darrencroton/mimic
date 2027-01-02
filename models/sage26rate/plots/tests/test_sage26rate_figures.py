#!/usr/bin/env python3
"""
sage26rate figures: sage26's, apart from the modules in models/sage26rate/plots/figures/
(models/sage26rate/plots/figures.yaml).

Validates: the plotting engine loads the package with sage26's registry, the same figures in the
           same order; every field a figure requires or reads is an output property that
           sage26rate declares, since the engine skips a figure whose field is absent; the modules
           in this package's figures/ are the five named here and are the ones used; each passes
           the generic cases of tests/framework/plot_checks.py (it renders with data, and the
           registry names the fields it reads) and sage26's own cases of what it plots: the
           derivation rows of three, the run's MShockMsun in rcool_to_rvir_above_mshock and the
           formula of ejection_efficiency_vs_vvir; and the x label of sfr_vs_halo_accretion_rate
           is this package's
Tolerance: plotted points of the derivation rows to a relative 1e-5 (float32 input), the
           ejection efficiency to a relative 1e-9; every other comparison is exact

The synthetic catalogue, the derivation rows and the cases of the kept modules are imported from
models/sage26/plots/tests/, which also tests the other figures. It needs no Mimic run.

Run: mimic_venv/bin/python models/sage26rate/plots/tests/test_sage26rate_figures.py
"""

import sys
from pathlib import Path

PLOTS_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = PLOTS_DIR.parents[2]
sys.path.insert(0, str(REPO_ROOT / "tests"))
sys.path.insert(0, str(REPO_ROOT / "plot" / "mimic-plot"))
sys.path.insert(0, str(REPO_ROOT / "models" / "sage26" / "plots" / "tests"))

import sage26_plot_fixtures as fixtures
import test_sage26_figures as parent_cases
from framework import plot_checks
from framework.plot_derivations import derivation_cases
from sage26_plot_derivations import DERIVATIONS, INTEGER_FIELDS

KEPT = [
    "cooling_rate_vs_mvir",
    "ejection_efficiency_vs_vvir",
    "mass_loading_vs_vvir",
    "rcool_to_rvir_above_mshock",
    "sfr_vs_halo_accretion_rate",
]


def engine_with_figures_of(model):
    """Return the plotting engine after it has loaded a model package's figure registry."""
    engine = plot_checks.load_engine()
    engine.configure_figure_package({"ModelPath": f"models/{model}"}, None)
    return engine


PARENT = engine_with_figures_of("sage26")
RATE = engine_with_figures_of("sage26rate")
# Loaded last: the harness looks its figure modules up in sys.modules
HARNESS = plot_checks.PlotHarness("sage26rate", fixtures, model_gid=True)
parent_cases.HARNESS = HARNESS  # sage26's cases then call this package's figures


def test_registry_is_the_one_of_sage26():
    """The engine registers sage26's snapshot and evolution figures, in the same order."""
    assert PARENT.SNAPSHOT_PLOTS and PARENT.EVOLUTION_PLOTS, "sage26 registers no figures"
    assert RATE.SNAPSHOT_PLOTS == PARENT.SNAPSHOT_PLOTS, f"snapshot: {RATE.SNAPSHOT_PLOTS}"
    assert RATE.EVOLUTION_PLOTS == PARENT.EVOLUTION_PLOTS, f"evolution: {RATE.EVOLUTION_PLOTS}"


def test_every_field_the_figures_name_is_an_output_property_of_sage26rate():
    """A field sage26rate does not write would make the engine skip the figure."""
    declared = set(
        plot_checks.output_property_declarations(
            plot_checks.package_property_files("sage26rate", fixtures.HALO_PROPERTIES)
        )
    )
    for table in (RATE.PLOT_REQUIREMENTS, RATE.EVOLUTION_PLOT_FIELDS):
        for name, fields in table.items():
            missing = sorted(set(fields) - declared)
            assert not missing, f"{name}: not output properties of sage26rate: {missing}"


def test_modules_kept_here_are_the_ones_used():
    """figures/ holds exactly the modules of KEPT, each is the one used, and its label is drawn."""
    present = sorted(path.stem for path in (PLOTS_DIR / "figures").glob("*.py"))
    assert present == KEPT, f"modules in figures/: {present}"
    for name in KEPT:
        used = Path(HARNESS.figure_module(name).__file__)
        assert used.parent == PLOTS_DIR / "figures", f"{name}: drawn by {used}"
    label = HARNESS.render("sfr_vs_halo_accretion_rate").fig.axes[0].get_xlabel()
    assert label == (
        "$\\log_{10}$ cooling + cold-stream supply rate\n"
        r"(less what the radio mode offsets) $(M_{\odot}\ \mathrm{yr}^{-1})$"
    ), label


def main():
    """Run this file's cases, and the generic and sage26's cases of the modules kept here."""
    cases = [
        test_registry_is_the_one_of_sage26,
        test_every_field_the_figures_name_is_an_output_property_of_sage26rate,
        test_modules_kept_here_are_the_ones_used,
        parent_cases.test_run_parameters__rcool_title_and_selection_use_the_runs_mshock_msun,
        parent_cases.test_unit__ejection_efficiency,
    ]
    cases += [c for c in HARNESS.registry_cases() if c.__name__.split("__")[1] in KEPT]
    rows = [row for row in DERIVATIONS if row.figure in KEPT]
    cases += derivation_cases(HARNESS, rows, INTEGER_FIELDS)
    return HARNESS.run(cases, "sage26rate figures (test_sage26rate_figures.py)")


if __name__ == "__main__":
    sys.exit(main())
