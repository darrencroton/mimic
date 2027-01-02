#!/usr/bin/env python3
"""
sage16rate figures, which are sage16's (models/sage16rate/plots/figures.yaml).

Validates: the plotting engine loads the package with sage16's registry, the same figures in the
           same order; and every field a figure requires or reads is an output property that
           sage16rate declares, since the engine skips a figure whose field is absent
Tolerance: none; every comparison is exact

The figures themselves are tested in models/sage16/plots/tests/. It needs no Mimic run.

Run: mimic_venv/bin/python models/sage16rate/plots/tests/test_sage16rate_figures.py
"""

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "tests"))
sys.path.insert(0, str(REPO_ROOT / "plot" / "mimic-plot"))

from framework import plot_checks, run_test_suite

HALO_PROPERTIES = REPO_ROOT / "simulations" / "mini-millennium" / "halo_properties.yaml"


def engine_with_figures_of(model):
    """Return the plotting engine after it has loaded a model package's figure registry."""
    engine = plot_checks.load_engine()
    engine.configure_figure_package({"ModelPath": f"models/{model}"}, None)
    return engine


def test_registry_is_the_one_of_sage16():
    """The engine registers sage16's snapshot and evolution figures, in the same order."""
    parent, rate = engine_with_figures_of("sage16"), engine_with_figures_of("sage16rate")
    assert parent.SNAPSHOT_PLOTS and parent.EVOLUTION_PLOTS, "sage16 registers no figures"
    assert rate.SNAPSHOT_PLOTS == parent.SNAPSHOT_PLOTS, f"snapshot: {rate.SNAPSHOT_PLOTS}"
    assert rate.EVOLUTION_PLOTS == parent.EVOLUTION_PLOTS, f"evolution: {rate.EVOLUTION_PLOTS}"


def test_every_field_the_figures_name_is_an_output_property_of_sage16rate():
    """A field sage16rate does not write would make the engine skip the figure."""
    engine = engine_with_figures_of("sage16rate")
    declared = set(
        plot_checks.output_property_declarations(
            plot_checks.package_property_files("sage16rate", HALO_PROPERTIES)
        )
    )
    for table in (engine.PLOT_REQUIREMENTS, engine.EVOLUTION_PLOT_FIELDS):
        for name, fields in table.items():
            missing = sorted(set(fields) - declared)
            assert not missing, f"{name}: not output properties of sage16rate: {missing}"


def main():
    """Run this file's tests via the shared framework runner."""
    return run_test_suite(
        [
            test_registry_is_the_one_of_sage16,
            test_every_field_the_figures_name_is_an_output_property_of_sage16rate,
        ],
        "sage16rate figures (test_sage16rate_figures.py)",
    )


if __name__ == "__main__":
    sys.exit(main())
