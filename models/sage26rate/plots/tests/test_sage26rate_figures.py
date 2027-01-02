#!/usr/bin/env python3
"""
sage26rate figures: sage26's, apart from the modules in models/sage26rate/plots/figures/
(models/sage26rate/plots/figures.yaml).

Validates: the plotting engine loads the package with sage26's registry, the same figures in the
           same order; every field a figure requires or reads is an output property that
           sage26rate declares, since the engine skips a figure whose field is absent; each module
           this package keeps is the one used, and passes the generic cases of
           tests/framework/plot_checks.py (it renders with data, and the registry names the
           fields it reads); and the x label of sfr_vs_halo_accretion_rate is this package's
Tolerance: none; every comparison is exact

The other figures are tested in models/sage26/plots/tests/, whose synthetic catalogue this file
uses. It needs no Mimic run.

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
from framework import plot_checks

KEPT = sorted(path.stem for path in (PLOTS_DIR / "figures").glob("*.py"))


def engine_with_figures_of(model):
    """Return the plotting engine after it has loaded a model package's figure registry."""
    engine = plot_checks.load_engine()
    engine.configure_figure_package({"ModelPath": f"models/{model}"}, None)
    return engine


PARENT = engine_with_figures_of("sage26")
RATE = engine_with_figures_of("sage26rate")
# Loaded last: the harness looks its figure modules up in sys.modules
HARNESS = plot_checks.PlotHarness("sage26rate", fixtures, model_gid=True)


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
    """Each module in this package's figures/ is the registered one, and its label is drawn."""
    for name in KEPT:
        used = Path(HARNESS.figure_module(name).__file__)
        assert used.parent == PLOTS_DIR / "figures", f"{name}: drawn by {used}"
    label = HARNESS.render("sfr_vs_halo_accretion_rate").fig.axes[0].get_xlabel()
    assert label == (
        "$\\log_{10}$ cooling + cold-stream supply rate\n"
        r"(less what the radio mode offsets) $(M_{\odot}\ \mathrm{yr}^{-1})$"
    ), label


def main():
    """Run this file's cases and the generic cases of the modules kept here."""
    cases = [
        test_registry_is_the_one_of_sage26,
        test_every_field_the_figures_name_is_an_output_property_of_sage26rate,
        test_modules_kept_here_are_the_ones_used,
    ]
    cases += [c for c in HARNESS.registry_cases() if c.__name__.split("__")[1] in KEPT]
    return HARNESS.run(cases, "sage26rate figures (test_sage26rate_figures.py)")


if __name__ == "__main__":
    sys.exit(main())
