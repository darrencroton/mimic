"""Mimic's own reader and unit conversion, imported from the checkout, and a run's unit labels.

:func:`load_mimic_helpers` reads Mimic's ``hdf5_reader`` and ``output_schema`` from
``<mimic-root>/plot/mimic-plot``, hashes those bytes and executes them, so the recorded SHA-256 is
that of the code that ran and nothing is written in the checkout; neither the reader nor the
conversion is reimplemented. :func:`property_unit` gives the unit label a finished run's
``metadata/output_schema.json`` records for a galaxy property. The reduction
(:mod:`mimic_bench.reduction`) reads runs and converts units through both.

Usage:
    helpers = load_mimic_helpers(mimic_root)
    unit = property_unit(output_directory, "Prop")
"""

from __future__ import annotations

import importlib.util
import json
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType

from mimic_bench.provenance import sha256_bytes

HELPER_DIRECTORY = Path("plot") / "mimic-plot"
"""Where Mimic keeps its plotting helpers, relative to the Mimic root."""

HELPER_MODULES = ("hdf5_reader", "output_schema")
"""The helper modules imported from :data:`HELPER_DIRECTORY`."""

SCHEMA_PATH = Path("metadata") / "output_schema.json"
"""A run's output schema, relative to its output directory."""


class StatisticError(ValueError):
    """A run whose galaxies cannot be read, or a property that cannot be converted."""


@dataclass(frozen=True)
class MimicHelpers:
    """Mimic's own reader and unit conversion, and the files they were imported from.

    Attributes:
        hdf5_reader: The imported ``hdf5_reader`` module.
        output_schema: The imported ``output_schema`` module.
        paths: The source file of each helper module, by module name.
        sha256: The SHA-256 of the bytes each module was executed from, by module name.
    """

    hdf5_reader: ModuleType
    output_schema: ModuleType
    paths: dict[str, Path]
    sha256: dict[str, str]


def helper_paths(mimic_root: Path) -> dict[str, Path]:
    """Return the source file of each helper module in a Mimic checkout."""
    directory = Path(mimic_root) / HELPER_DIRECTORY
    return {name: directory / f"{name}.py" for name in HELPER_MODULES}


def load_mimic_helpers(mimic_root: Path) -> MimicHelpers:
    """Import Mimic's ``hdf5_reader`` and ``output_schema`` from a checkout, writing nothing.

    Each file is read once, hashed, compiled and executed as a module under a private name, so
    ``sys.path`` is left alone and no bytecode is written.

    Args:
        mimic_root: The Mimic checkout.

    Returns:
        The two modules and their source files.

    Raises:
        StatisticError: If a helper file is missing or fails to import.
    """
    paths = helper_paths(mimic_root)
    modules = {}
    digests = {}
    for name, path in paths.items():
        try:
            data = path.read_bytes()
        except OSError as exc:
            raise StatisticError(
                f"{path}: Mimic helper module not readable ({exc.strerror})"
            ) from exc
        spec = importlib.util.spec_from_loader(f"_mimic_bench_mimic_{name}", None, origin=str(path))
        module = importlib.util.module_from_spec(spec)
        module.__file__ = str(path)
        try:
            exec(compile(data, str(path), "exec"), module.__dict__)
        except Exception as exc:  # an import of foreign code may fail in any way
            raise StatisticError(f"{path}: Mimic helper module failed to import ({exc})") from exc
        modules[name] = module
        digests[name] = sha256_bytes(data)
    return MimicHelpers(modules["hdf5_reader"], modules["output_schema"], paths, digests)


def property_unit(output_directory: Path, property_name: str) -> str:
    """Return the unit label a run's output schema gives a galaxy property.

    Args:
        output_directory: The run's output directory.
        property_name: The galaxy property.

    Returns:
        The schema's ``units`` text for the property.

    Raises:
        StatisticError: If the schema is unreadable or does not list the property.
    """
    path = Path(output_directory) / SCHEMA_PATH
    try:
        schema = json.loads(path.read_text())
    except (OSError, ValueError) as exc:
        raise StatisticError(f"{path}: cannot read the run's output schema ({exc})") from exc
    for field in schema.get("fields", []):
        if field.get("name") == property_name:
            return str(field.get("units", ""))
    raise StatisticError(f"{path}: the output schema has no property {property_name!r}")
