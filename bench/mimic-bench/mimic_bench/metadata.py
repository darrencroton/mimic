"""Read a model package's parameter ranges against its run-file template.

A model package may declare, in ``<package>/parameter_ranges.yaml``, the range and sampling
scale of each run-file parameter the bench may vary, and whether it is searched. The file is a
mapping with one key, ``parameters``, a list of entries, each holding exactly these keys in this
order (:data:`ENTRY_KEYS`)::

    parameters:
      - name: <a key under the template's modules.parameters>
        description: <one line saying what the parameter does>
        range: [<low>, <high>]
        scale: log | linear
        searched: true | false
        reason: <why it is searched, or why it is held>

Defaults are not repeated in the file: each comes from the template's ``modules.parameters``, so
the run file stays the one place a default is written. Both files are read with the bench's
strict YAML loader (the YAML 1.2 core schema, refusing a repeated or non-scalar key).

Every problem raises :class:`MetadataError`, whose message starts with the ranges file and names
the offending entry and key (for example ``parameters[2] (Name).range``). The reader refuses:

* a missing or unreadable file, or one that is not YAML;
* a top-level key other than ``parameters``;
* an entry with a missing or an extra key, or its keys out of the order above;
* a ``name`` the template does not carry under ``modules.parameters``, or a template value there
  that is not a number;
* a ``range`` that is not a list of exactly two finite numbers (a boolean is not a number);
  a ``scale`` other than ``log`` or ``linear``; ``low >= high``; a log scale with ``low <= 0``;
  a template default outside the closed range (a default equal to a bound is inside);
* a ``searched`` that is not a boolean; an empty ``description`` or ``reason``;
* the same name twice.

:func:`read_parameter_modules` reads which modules declare each parameter, from the package's
``modules/*/module_info.yaml`` (``module.name`` and ``module.dependencies.parameters``); the report
groups the sensitivity matrix by it.

Usage:
    records = read_parameter_ranges(Path("models/<model>"), Path("models/<model>/input/x.yaml"))
    searched = [record.name for record in records if record.searched]
    modules = read_parameter_modules(Path("models/<model>"))  # {parameter: (module names)}
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from mimic_bench.yaml_loading import SCALES, CoreSchemaLoader, SpecError

RANGES_FILENAME = "parameter_ranges.yaml"
"""The file, in a model package's directory, that declares the parameter ranges."""

ENTRY_KEYS = ("name", "description", "range", "scale", "searched", "reason")
"""The keys of one entry, in the order the file must write them."""

TEMPLATE_PARAMETERS_PATH = ("modules", "parameters")
"""Where a run-file template keeps the model's parameters and their defaults."""


class MetadataError(ValueError):
    """A parameter-ranges file that is missing, malformed, or disagrees with its template."""


@dataclass(frozen=True)
class ParameterRange:
    """One declared parameter: its range and scale, and the template's default.

    Attributes:
        name: The key under the template's ``modules.parameters``.
        description: One line saying what the parameter does.
        default: The template's value, inside ``range``.
        range: ``(low, high)``, with ``low < high`` (and ``low > 0`` on a log scale).
        scale: ``"log"`` (sampled uniformly in log10 of the value) or ``"linear"``.
        searched: True when the bench varies the parameter; False when it is held at ``default``.
        reason: Why the parameter is searched, or why it is held.
    """

    name: str
    description: str
    default: float
    range: tuple[float, float]
    scale: str
    searched: bool
    reason: str


def _is_number(value: Any) -> bool:
    """True for a finite int or float; a boolean is not a number."""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _load_yaml(path: Path, what: str) -> Any:
    """Read and parse one YAML file with the strict loader.

    Raises:
        MetadataError: If the file is missing or unreadable, or is not valid YAML; the message
            starts with ``path``.
    """
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise MetadataError(f"{path}: cannot read {what} ({exc.strerror})") from exc
    try:
        return yaml.load(data.decode("utf-8"), Loader=CoreSchemaLoader)  # a SafeLoader subclass
    except (UnicodeDecodeError, yaml.YAMLError, SpecError) as exc:
        raise MetadataError(f"{path}: not valid YAML ({exc})") from exc


def _template_parameters(template_path: Path) -> dict[str, Any]:
    """The template's ``modules.parameters`` mapping.

    Raises:
        MetadataError: If the template cannot be read or carries no such mapping.
    """
    node = _load_yaml(template_path, "run-file template")
    for key in TEMPLATE_PARAMETERS_PATH:
        if not isinstance(node, dict) or not isinstance(node.get(key), dict):
            raise MetadataError(
                f"{template_path}: run-file template has no "
                f"{'.'.join(TEMPLATE_PARAMETERS_PATH)} mapping"
            )
        node = node[key]
    return node


def _check_keys(entry: dict, where: str) -> None:
    """Refuse an entry whose keys are not exactly :data:`ENTRY_KEYS`, in that order."""
    keys = list(entry)
    missing = [key for key in ENTRY_KEYS if key not in entry]
    if missing:
        raise MetadataError(f"{where}: missing key(s) {', '.join(missing)}")
    extra = [str(key) for key in keys if key not in ENTRY_KEYS]
    if extra:
        raise MetadataError(
            f"{where}: unknown key(s) {', '.join(extra)}; an entry holds {', '.join(ENTRY_KEYS)}"
        )
    if tuple(keys) != ENTRY_KEYS:
        raise MetadataError(
            f"{where}: keys out of order ({', '.join(keys)}); write {', '.join(ENTRY_KEYS)}"
        )


def _text(entry: dict, key: str, where: str) -> str:
    """The entry's ``key`` as a non-empty string."""
    value = entry[key]
    if not isinstance(value, str) or not value.strip():
        raise MetadataError(f"{where}.{key}: must be non-empty text, not {value!r}")
    return value


def _parse_entry(
    entry: Any, index: int, ranges_path: Path, template_path: Path, defaults: dict[str, Any]
) -> ParameterRange:
    """Validate one entry against the template and build its record.

    Raises:
        MetadataError: On any refusal listed in the module docstring but the repeated name, which
            the caller checks.
    """
    where = f"{ranges_path}: parameters[{index}]"
    if not isinstance(entry, dict):
        raise MetadataError(f"{where}: an entry must be a mapping, not {entry!r}")
    _check_keys(entry, where)

    name = entry["name"]
    if not isinstance(name, str) or not name.strip():
        raise MetadataError(f"{where}.name: must be non-empty text, not {name!r}")
    where = f"{where} ({name})"
    if name not in defaults:
        raise MetadataError(
            f"{where}.name: {template_path} has no {'.'.join(TEMPLATE_PARAMETERS_PATH)}.{name}"
        )
    default = defaults[name]
    if not _is_number(default):
        raise MetadataError(
            f"{where}.name: {template_path} gives "
            f"{'.'.join(TEMPLATE_PARAMETERS_PATH)}.{name} as {default!r}, not a number"
        )

    description = _text(entry, "description", where)

    bounds = entry["range"]
    if not (isinstance(bounds, list) and len(bounds) == 2 and all(map(_is_number, bounds))):
        raise MetadataError(
            f"{where}.range: must be a list of exactly two finite numbers [low, high], "
            f"not {bounds!r}"
        )
    low, high = float(bounds[0]), float(bounds[1])

    scale = entry["scale"]
    if scale not in SCALES:
        raise MetadataError(f"{where}.scale: must be one of {', '.join(SCALES)}, not {scale!r}")
    if low >= high:
        raise MetadataError(f"{where}.range: low ({low!r}) must be below high ({high!r})")
    if scale == "log" and low <= 0.0:
        raise MetadataError(f"{where}.range: a log scale needs low > 0, not {low!r}")
    if not low <= default <= high:
        raise MetadataError(
            f"{where}.range: the template default {default!r} ({template_path}) lies outside "
            f"[{low!r}, {high!r}]"
        )

    searched = entry["searched"]
    if not isinstance(searched, bool):
        raise MetadataError(f"{where}.searched: must be true or false, not {searched!r}")

    reason = _text(entry, "reason", where)

    return ParameterRange(
        name=name,
        description=description,
        default=float(default),
        range=(low, high),
        scale=scale,
        searched=searched,
        reason=reason,
    )


def read_parameter_ranges(package_dir: Path, template_path: Path) -> list[ParameterRange]:
    """Read a package's parameter ranges and check them against a run-file template.

    Args:
        package_dir: The model package's directory, which holds :data:`RANGES_FILENAME`.
        template_path: The run-file template whose ``modules.parameters`` give the defaults.

    Returns:
        One record per entry, in file order.

    Raises:
        MetadataError: On any refusal listed in the module docstring; the message starts with
            the ranges file (or the template, when that cannot be read) and names the entry.
    """
    ranges_path = Path(package_dir) / RANGES_FILENAME
    template_path = Path(template_path)
    raw = _load_yaml(ranges_path, "parameter ranges")
    if not isinstance(raw, dict):
        raise MetadataError(
            f"{ranges_path}: must be a mapping with the one key parameters, not {raw!r}"
        )
    unknown = [str(key) for key in raw if key != "parameters"]
    if unknown:
        raise MetadataError(
            f"{ranges_path}: unknown top-level key(s) {', '.join(unknown)}; "
            f"the only key is parameters"
        )
    entries = raw.get("parameters")
    if not isinstance(entries, list):
        raise MetadataError(
            f"{ranges_path}: parameters: must be a list of entries, not {entries!r}"
        )

    defaults = _template_parameters(template_path)
    records: list[ParameterRange] = []
    first_index: dict[str, int] = {}
    for index, entry in enumerate(entries):
        record = _parse_entry(entry, index, ranges_path, template_path, defaults)
        if record.name in first_index:
            raise MetadataError(
                f"{ranges_path}: parameters[{index}] ({record.name}).name: repeats "
                f"parameters[{first_index[record.name]}]"
            )
        first_index[record.name] = index
        records.append(record)
    return records


def read_parameter_modules(package_dir: Path) -> dict[str, tuple[str, ...]]:
    """Which modules declare each parameter, from ``<package_dir>/modules/*/module_info.yaml``.

    A module with no ``module.dependencies.parameters`` list contributes nothing; a package with
    no ``modules/`` directory gives ``{}``.

    Args:
        package_dir: The model package's directory.

    Returns:
        Each declared parameter's name and the sorted names of the modules declaring it.

    Raises:
        MetadataError: If a ``module_info.yaml`` is not YAML or has no ``module.name``; the message
            starts with the file.
    """
    declared: dict[str, set[str]] = {}
    for path in sorted((Path(package_dir) / "modules").glob("*/module_info.yaml")):
        raw = _load_yaml(path, "module info")
        module = raw.get("module") if isinstance(raw, dict) else None
        name = module.get("name") if isinstance(module, dict) else None
        if not isinstance(name, str) or not name:
            raise MetadataError(f"{path}: module.name: must be non-empty text, not {name!r}")
        dependencies = module.get("dependencies")
        parameters = dependencies.get("parameters") if isinstance(dependencies, dict) else None
        for parameter in parameters if isinstance(parameters, list) else ():
            declared.setdefault(str(parameter), set()).add(name)
    return {parameter: tuple(sorted(names)) for parameter, names in declared.items()}
