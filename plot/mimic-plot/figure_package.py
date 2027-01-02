"""Import a model package's figures (``models/<model>/plots/figures/``) as the package ``figures``.

A package whose figures extend another package's says so in ``plots/figures.yaml``, whose one key
names that package::

    extends: sage26

The registry and the helpers (``figures/__init__.py``) are then the named package's, and a module
in the declaring package's own ``plots/figures/`` replaces the named package's module of the same
name. The package named must hold its own figures: one level only.
"""

import importlib.util
import sys
from pathlib import Path

import yaml


def extended_plots_dir(plots_dir):
    """Return the plots directory that ``plots_dir/figures.yaml`` extends, None without that file.

    Raises:
        RuntimeError: the file is not one ``extends`` key naming another package that has figures
            of its own, or the declaring package keeps a registry of its own; the message names
            the file and the key.
    """
    declaration = plots_dir / "figures.yaml"
    if not declaration.exists():
        return None

    with open(declaration) as handle:
        entries = yaml.safe_load(handle)
    if not isinstance(entries, dict) or not isinstance(entries.get("extends"), str):
        raise RuntimeError(f"{declaration}: 'extends' must name a model package")
    unknown = sorted(str(key) for key in entries if key != "extends")
    if unknown:
        raise RuntimeError(f"{declaration}: unknown key(s): {', '.join(unknown)}")

    name = entries["extends"]
    if name in ("", ".", "..") or Path(name).name != name:  # a path would reach outside models/
        raise RuntimeError(f"{declaration}: 'extends: {name}' is not the name of a model package")
    parent = (plots_dir.parents[1] / name / "plots").resolve()
    if parent == plots_dir:
        raise RuntimeError(f"{declaration}: 'extends: {name}' names the package itself")
    if (parent / "figures.yaml").exists():
        raise RuntimeError(f"{declaration}: 'extends: {name}' names a package that extends another")
    if not (parent / "figures" / "__init__.py").is_file():
        raise RuntimeError(f"{declaration}: 'extends: {name}' names no package with figures")
    if (plots_dir / "figures" / "__init__.py").exists():
        raise RuntimeError(
            f"{declaration}: 'extends: {name}' takes that package's registry, so "
            "figures/__init__.py beside this file would be ignored"
        )
    return parent


def load_figure_package(plots_dir):
    """Import the figures of a model package's ``plots/`` directory as ``figures``; return them.

    Replaces any package imported as ``figures`` before. Figure modules reach the registry and its
    helpers with ``from figures import ...``.
    """
    plots_dir = Path(plots_dir).resolve()
    parent = extended_plots_dir(plots_dir)
    search = [plots_dir / "figures"]
    if parent is not None:
        search.append(parent / "figures")
    registry = search[-1] / "__init__.py"
    if not registry.is_file():
        raise RuntimeError(f"Figure registry not found: {registry}")

    for name in [m for m in sys.modules if m == "figures" or m.startswith("figures.")]:
        del sys.modules[name]
    spec = importlib.util.spec_from_file_location(
        "figures", registry, submodule_search_locations=[str(path) for path in search]
    )
    figures = importlib.util.module_from_spec(spec)
    sys.modules["figures"] = figures  # before it runs: its figure modules import from it
    spec.loader.exec_module(figures)
    return figures
