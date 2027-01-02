#!/usr/bin/env python3
"""Unit tests for loading a model package's figures, its own or those of a package it extends."""

import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
MIMIC_PLOT_DIR = HERE.parent
REPO_ROOT = HERE.parent.parent.parent
sys.path.insert(0, str(MIMIC_PLOT_DIR))
sys.path.insert(0, str(REPO_ROOT / "tests"))

from figure_package import load_figure_package
from framework import run_test_suite


def write_package(models_dir, name, modules, registry=False, declaration=None):
    """Write a model package whose figure modules say who owns them; return its plots directory.

    The registry imports the modules and a figure module imports a helper from the registry, as
    the shipped packages do.
    """
    plots_dir = models_dir / name / "plots"
    plots_dir.mkdir(parents=True)
    if modules or registry:
        (plots_dir / "figures").mkdir()
    for module in modules:
        (plots_dir / "figures" / f"{module}.py").write_text(
            f"from figures import HELPER\nDRAWN_BY = ('{name}', HELPER)\n"
        )
    if registry:
        (plots_dir / "figures" / "__init__.py").write_text(
            f"HELPER = '{name}'\n" + "".join(f"from . import {module}\n" for module in modules)
        )
    if declaration is not None:
        (plots_dir / "figures.yaml").write_text(declaration)
    return plots_dir


def test_package_without_the_file_loads_its_own_figures():
    """Without figures.yaml the registry and every module are the package's, also on a reload."""
    with tempfile.TemporaryDirectory(prefix="mimic_figures_") as tmp:
        for name in ("first", "second"):
            plots_dir = write_package(Path(tmp), name, ["mass"], registry=True)
            figures = load_figure_package(plots_dir)
            assert figures is sys.modules["figures"], f"{name}: not registered as figures"
            assert figures.mass.DRAWN_BY == (name, name), f"{name}: {figures.mass.DRAWN_BY}"


def test_extending_package_overrides_the_modules_it_keeps():
    """The registry and the other modules are the parent's; a kept module replaces its namesake."""
    with tempfile.TemporaryDirectory(prefix="mimic_figures_") as tmp:
        write_package(Path(tmp), "parent", ["mass", "spin"], registry=True)
        child = write_package(Path(tmp), "child", ["mass"], declaration="extends: parent\n")
        bare = write_package(Path(tmp), "bare", [], declaration="extends: parent\n")
        for plots_dir, mass_owner in ((child, "child"), (bare, "parent")):
            figures = load_figure_package(plots_dir)
            assert figures.mass.DRAWN_BY == (mass_owner, "parent"), figures.mass.DRAWN_BY
            assert figures.spin.DRAWN_BY == ("parent", "parent"), figures.spin.DRAWN_BY


def test_invalid_declaration_is_refused_naming_the_file_and_the_key():
    """Each invalid figures.yaml raises an error that names the file, the key and the fault."""
    ignored = "'extends: parent' takes that package's registry, so figures/__init__.py beside"
    rows = [
        # (figures.yaml, whether the package keeps a registry, the message after the file's name)
        ("", False, "'extends' must name a model package"),
        ("extends:\n", False, "'extends' must name a model package"),
        ("extends: parent\nprofiles: parent\n", False, "unknown key(s): profiles"),
        ("extends: ../parent\n", False, "'extends: ../parent' is not the name of a model package"),
        ("extends: /\n", False, "'extends: /' is not the name of a model package"),
        ("extends: ''\n", False, "'extends: ' is not the name of a model package"),
        ("extends: child\n", False, "'extends: child' names the package itself"),
        ("extends: absent\n", False, "'extends: absent' names no package with figures"),
        ("extends: chained\n", False, "'extends: chained' names a package that extends another"),
        ("extends: parent\n", True, f"{ignored} this file would be ignored"),
    ]
    for declaration, registry, fault in rows:
        with tempfile.TemporaryDirectory(prefix="mimic_figures_") as tmp:
            write_package(Path(tmp), "parent", ["mass"], registry=True)
            write_package(Path(tmp), "chained", [], declaration="extends: parent\n")
            child = write_package(Path(tmp), "child", [], declaration=declaration)
            if registry:
                (child / "figures").mkdir()
                (child / "figures" / "__init__.py").write_text("")
            try:
                load_figure_package(child)
            except RuntimeError as exc:
                message = str(exc)
            else:
                raise AssertionError(f"{declaration!r} was accepted")
            expected = f"{child.resolve() / 'figures.yaml'}: {fault}"
            assert message == expected, f"{declaration!r}: {message}"


def main():
    """Run this file's tests via the shared framework runner."""
    return run_test_suite(
        [
            test_package_without_the_file_loads_its_own_figures,
            test_extending_package_overrides_the_modules_it_keeps,
            test_invalid_declaration_is_refused_naming_the_file_and_the_key,
        ],
        "Figure Package Loading (test_figure_package.py)",
    )


if __name__ == "__main__":
    sys.exit(main())
