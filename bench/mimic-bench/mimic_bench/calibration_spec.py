"""Load and validate a calibration spec.

A calibration spec declares what one calibration of a model against observations holds fixed and
what it varies: the model package and simulation, the run-file template, the box of tree files run,
the SubSteps choice, the searched parameters (read from the package's parameter ranges, with
optional overrides), an inert control coordinate, the run-file switches held fixed, the extension
files whose components it uses, the statistics each run is reduced to and the target each is
compared with, the design sets and the run store. Nothing in this module names a model, a
parameter, a property, a paper, a statistic kind or a target kind; the spec is the only place they
appear.

The spec is a YAML mapping with these top-level keys, all required but ``substeps``, ``switches``
and ``extensions``::

    model: <package name under models/>
    simulation: <package name under simulations/>
    template: <run-file template, relative to the repository root>
    box: {first_file: <int>, last_file: <int>}
    substeps: {fixed: <int >= 1>}  |  {range: [<low>, <high>], scale: log}
    parameters: {from_metadata: true, overrides: [{name, range?, scale?}, ...]}
    inert_control: {name, range: [<low>, <high>], scale}
    switches: {<modules.parameters key>: <the template's value>, ...}
    extensions: [<extension file, relative to the repository root>, ...]
    statistics: [{name, kind, target?, held_back?, select?, <the kind's own keys>}, ...]
    design: {seed: <int >= 0>, sets: [{name, size}, ...]}
    store: <path, absolute or relative to the spec file>

``substeps`` and ``switches`` are optional, for packages without them:

* without ``substeps``, ``SubSteps`` is held at the template's value: the template must carry it
  as a positive integer written in ASCII digits, as the run file keeps its text
  (:func:`is_held_substeps_text` on the template read with ``BaseLoader``, the rule
  :mod:`mimic_bench.runfile` applies too; otherwise the spec is refused under ``substeps``), every
  run file keeps it and the design has no SubSteps column;
* with ``switches``, every template ``modules.parameters`` key must be a parameter-ranges entry or
  a switch (a key that is neither is refused); without it, every template key the parameter
  ranges do not list is held at the template's value.

Either way :attr:`CalibrationSpec.held_fixed` lists every run-file key held at the template's value
(``SubSteps`` when it is, then each ``modules.parameters`` key that is not searched, in template
order), with the value and why it is held, so nothing is held silently.

Statistics and targets are components. Each load builds its own registry
(:class:`mimic_bench.extensions.Registry`): the built-in components
(:mod:`mimic_bench.builtin_components`), then each file ``extensions`` lists, in order
(:func:`mimic_bench.extensions.load_extension_file`; a refused file raises
:class:`~mimic_bench.extensions.ExtensionError` naming the spec, ``extensions[i]`` and the file).
The loader reads a statistic's common keys (:data:`COMMON_STATISTIC_KEYS`:
``name``, unique; ``kind``, a registered statistic kind; ``target``, optional; ``held_back``,
optional, ``true`` or ``false``, false by default; ``select``, optional, the galaxies the statistic
is reduced over, parsed by :func:`_parse_selection`) and hands every other key to the kind's
``parse``, which validates them through a context whose refusals name the spec file and dotted
key; the kind's answers are checked against its contract
(:class:`~mimic_bench.extensions.StatisticKind`). The ``target`` block's ``kind`` names a
registered target kind (the registry's default kind when omitted), which parses the rest of the
block, driven by the statistic's :class:`~mimic_bench.extensions.TargetNeeds`. A statistic without
a target is reduced with its edges declared in model coordinates. A statistic's columns must have
distinct labels (:func:`mimic_bench.component_contracts.target_columns`). A ``held_back`` statistic
is reduced, emulated and analysed like any other, but kept out of every fit: a fit definition
(:mod:`mimic_bench.fit_definition`) refuses it, so it stays an independent check of a calibration.
A target kind's ``parse`` resolves a target function the spec's registry holds through its
context's ``target_function`` (:class:`~mimic_bench.component_contracts.TargetParseContext`).

Everything the loader computes comes from the repository's own metadata, never from constants
here: the volume from ``simulations/<sim>/simulation_info.yaml`` (``BoxSize^3 x n_files /
total_files`` in (Mpc/h)^3), each snapshot's redshift (``1/a - 1``) from the scale-factor list
that file names, the searched and held parameters from ``models/<model>/parameter_ranges.yaml``
(:func:`mimic_bench.metadata.read_parameter_ranges`), and each table from ``observations/``.

The loader is strict where the format leaves room, so nothing is accepted silently: an override
replaces a searched parameter's range, scale or both (never neither) and must leave the template
default inside a valid range; a switch may not also have a declared range; the simulation's box
size must be in Mpc/h; each kind and target kind refuses what its own documentation lists.

The box must lie within the simulation's file range (``simulation_info.yaml``'s
``input.first_file`` to ``input.last_file``). When the runs' tree type (``input.tree_type`` of the
template's ``input`` block merged over ``simulation_info.yaml``'s, the block the run files resolve
to; compared case-insensitively) is :data:`~mimic_bench.capture.HORIZONTAL_TREE_TYPE`, whose reader
derives its file set from the scale-factor list and ignores the file range, the box must be the
simulation's whole file range: a partial box would compute a volume that is a fraction of what the
runs read.

YAML scalars resolve by the YAML 1.2 core schema, and a repeated or non-scalar key is refused, by
the bench's strict loader (:class:`mimic_bench.yaml_loading.CoreSchemaLoader`).

A loaded spec's box can be replaced in memory (:func:`with_box`), validated (the whole-range rule
above included) and its volume computed as the spec's own box is; the ``confirm`` command runs a
benchmark's best point so on another box.

Every problem raises :class:`CalibrationSpecError`, a ``ValueError`` whose message starts with the
spec file and names the dotted key at fault (for example ``statistics[0].target.conversion.x
.h_power``), or, for an extension file or a component breaking its contract,
:class:`~mimic_bench.extensions.ExtensionError`, which also starts with the spec file.

Usage:
    spec = load_calibration_spec(Path("specs/x.yaml"), repo_root=Path("."))
    spec.box.volume, [statistic.snapshots for statistic in spec.statistics]
    spec.registry.statistic_kind(spec.statistics[0].kind)
    whole = with_box(spec, 0, 511)  # the same spec on another box (a confirmation run)
"""

from __future__ import annotations

import dataclasses
import importlib.util
import json
import math
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Any, Callable, NoReturn, Sequence

import yaml
from mimic_bench.capture import HORIZONTAL_TREE_TYPE
from mimic_bench.component_contracts import CoordinateContext, target_columns
from mimic_bench.extensions import (
    STATISTIC_KIND,
    TARGET_FUNCTION,
    TARGET_KIND,
    ExtensionError,
    Registry,
    TargetNeeds,
    is_strictly_increasing,
    load_extension_file,
    resolve_extension_path,
)
from mimic_bench.metadata import MetadataError, ParameterRange, read_parameter_ranges
from mimic_bench.yaml_loading import SCALES, CoreSchemaLoader, SpecError

OBSERVATIONS_MODULE = Path(__file__).resolve().parents[3] / "observations" / "mimic_observations.py"
"""The repository's observations reader, imported from where it lives (never copied)."""

TOP_LEVEL_KEYS = (
    "model",
    "simulation",
    "template",
    "box",
    "substeps",
    "parameters",
    "inert_control",
    "switches",
    "extensions",
    "statistics",
    "design",
    "store",
)
"""The spec's top-level keys, all required but :data:`OPTIONAL_TOP_LEVEL_KEYS`."""

OPTIONAL_TOP_LEVEL_KEYS = ("substeps", "switches", "extensions")
"""The top-level keys a spec may leave out: ``substeps`` and ``switches``, each of which holds its
keys at the template's values when left out (listed in :attr:`CalibrationSpec.held_fixed`), and
``extensions``."""

SUBSTEPS_KEY = "SubSteps"
"""The run-file key holding the substep count, held at the template's value without ``substeps``."""

HELD_NO_SUBSTEPS = "the spec has no substeps"
HELD_SWITCH = "a switch"
HELD_BY_RANGES = "held by the parameter ranges"
HELD_NOT_RANGED = "not in the parameter ranges (the spec has no switches)"
"""Why a :class:`HeldValue` is held."""

COMMON_STATISTIC_KEYS = ("name", "kind", "target", "held_back", "select")
"""The keys of a ``statistics`` entry the loader reads itself; a statistic kind's ``parse`` sees
every other key. The loader owns this list (it is not hashed into the reducer-set identity), so a
common key added later never re-keys a stored reduction."""

VOLUME_UNITS = "Mpc/h"
"""The box-size units the volume is computed in; the volume is in this unit cubed."""


class CalibrationSpecError(ValueError):
    """A calibration spec that is malformed or disagrees with the repository it is read against."""


class _Refusal(ValueError):
    """A refusal raised while parsing; its message starts with the dotted key at fault."""


@dataclass(frozen=True)
class Box:
    """The run's tree files and the comoving volume they cover.

    Attributes:
        first_file: The first tree file run.
        last_file: The last tree file run.
        n_files: ``last_file - first_file + 1``.
        total_files: The number of tree files of the whole simulation box.
        box_size: The simulation's box side, in Mpc/h.
        volume: ``box_size^3 x n_files / total_files``, in (Mpc/h)^3.
    """

    first_file: int
    last_file: int
    n_files: int
    total_files: int
    box_size: float
    volume: float


@dataclass(frozen=True)
class Substeps:
    """The SubSteps choice: one fixed value, or a range sampled on a log scale.

    Attributes:
        fixed: The value every run uses, or None when it is a range.
        range: ``(low, high)``, integers with ``1 <= low < high``, or None when it is fixed.
        scale: ``"log"`` for a range, None when it is fixed.
    """

    fixed: int | None
    range: tuple[int, int] | None
    scale: str | None


@dataclass(frozen=True)
class Override:
    """A spec's change to one searched parameter's declared range or scale.

    Attributes:
        name: The parameter.
        range: The replacement ``(low, high)``, or None when the range is kept.
        scale: The replacement scale, or None when the scale is kept.
    """

    name: str
    range: tuple[float, float] | None
    scale: str | None


@dataclass(frozen=True)
class Parameters:
    """The searched and held parameters, from the package metadata with the spec's overrides.

    Attributes:
        searched: The searched parameters in metadata order, each with its overrides applied.
        held: The parameters held at the template's default, in metadata order.
        overrides: The overrides as the spec declares them, in spec order.
    """

    searched: tuple[ParameterRange, ...]
    held: tuple[ParameterRange, ...]
    overrides: tuple[Override, ...]


@dataclass(frozen=True)
class InertControl:
    """A design coordinate that reaches no run file, so the emulator can be checked against it.

    Attributes:
        name: Its name, which is not a parameter of the template.
        range: ``(low, high)``.
        scale: ``"log"`` or ``"linear"``.
    """

    name: str
    range: tuple[float, float]
    scale: str


@dataclass(frozen=True)
class Switch:
    """A run-file parameter held fixed at the template's value.

    Attributes:
        name: The key under the template's ``modules.parameters``.
        value: The value as the spec writes it (equal to the template's).
    """

    name: str
    value: Any


@dataclass(frozen=True)
class HeldValue:
    """A run-file key every run of the spec holds at the template's value.

    Attributes:
        key: The dotted run-file key: ``SubSteps`` or ``modules.parameters.<name>``.
        value: The template's value: for ``SubSteps``, the integer of its written text (as
            ``BaseLoader`` reads it, the text every run file keeps); for a
            ``modules.parameters`` key, the value as the spec's YAML loader reads it.
        reason: Why it is held: :data:`HELD_NO_SUBSTEPS`, :data:`HELD_SWITCH`,
            :data:`HELD_BY_RANGES` or :data:`HELD_NOT_RANGED`.
    """

    key: str
    value: Any
    reason: str


@dataclass(frozen=True)
class Statistic:
    """One statistic each run is reduced to, and the target it is compared with.

    The spec keeps only what is common to every kind; the rest is the kind's definition, read
    through the kind (``spec.registry.statistic_kind(statistic.kind)``).

    Attributes:
        name: Unique within the spec.
        kind: The registered statistic kind's name.
        definition: The kind's parsed definition of the entry (its ``parse``).
        snapshots: The snapshots it is computed at (the kind's ``snapshots``), in spec order.
        redshifts: Each snapshot's redshift, ``1/a - 1`` from the simulation's scale factors.
        edges: The bin edges as declared (the kind's ``declared_edges``): in the target's own
            coordinates, or in model coordinates for a statistic without a target; None for an
            unbinned statistic.
        needs: The kind's :class:`~mimic_bench.extensions.TargetNeeds`.
        target_kind: The registered target kind's name, or None for a statistic without a target.
        target: The target kind's parsed target, or None.
        held_back: True when the statistic is kept out of every fit (the spec's ``held_back``).
        selection: The clauses a galaxy must all satisfy to enter the reduction (the spec's
            ``select``, in canonical form: see :func:`_parse_selection`), or None to reduce every
            galaxy of the snapshot.
    """

    name: str
    kind: str
    definition: Any
    snapshots: tuple[int, ...]
    redshifts: tuple[float, ...]
    edges: tuple[float, ...] | None
    needs: TargetNeeds
    target_kind: str | None
    target: Any
    held_back: bool = False
    selection: tuple[dict[str, Any], ...] | None = None


@dataclass(frozen=True)
class DesignSet:
    """One named design set and its number of rows."""

    name: str
    size: int


@dataclass(frozen=True)
class Design:
    """The design's seed and its sets, in spec order."""

    seed: int
    sets: tuple[DesignSet, ...]


@dataclass(frozen=True)
class CalibrationSpec:
    """A validated calibration spec.

    Attributes:
        source: The spec file.
        repo_root: The Mimic repository root it was loaded against.
        model: The model package's name.
        simulation: The simulation package's name.
        template: The run-file template, resolved against ``repo_root``.
        hubble_h: The simulation's ``hubble_h``, at which every witness was checked.
        box: The tree files run and the volume they cover.
        substeps: The SubSteps choice, or None when the spec has no ``substeps`` (``SubSteps`` is
            then held at the template's value).
        parameters: The searched and held parameters.
        inert_control: The inert design coordinate.
        switches: The run-file parameters the spec declares held fixed, in spec order (empty
            when the spec has no ``switches``).
        held_fixed: Every run-file key held at the template's value (see the module docstring).
        statistics: The statistics, in spec order.
        design: The design seed and sets.
        store: The run store's directory (resolved).
        snapshot_redshifts: ``(snapshot, redshift)`` for every snapshot any statistic uses,
            sorted by snapshot.
        extensions: The extension files the spec loaded, in spec order, each as its path
            relative to the resolved repository root.
        extension_hashes: ``(path, sha256)`` for each extension file, in spec order: the SHA-256
            of the bytes it executed.
        registry: The components this load may use: the built-ins, then the extension files'.
            Every later step resolves a statistic's kind and target kind through it.
    """

    source: Path
    repo_root: Path
    model: str
    simulation: str
    template: Path
    hubble_h: float
    box: Box
    substeps: Substeps | None
    parameters: Parameters
    inert_control: InertControl
    switches: tuple[Switch, ...]
    held_fixed: tuple[HeldValue, ...]
    statistics: tuple[Statistic, ...]
    design: Design
    store: Path
    snapshot_redshifts: tuple[tuple[int, float], ...]
    extensions: tuple[str, ...]
    extension_hashes: tuple[tuple[str, str], ...]
    registry: Registry = field(compare=False, repr=False)


@dataclass(frozen=True)
class _SimulationInfo:
    """What the loader reads from a simulation package's metadata.

    ``tree_type`` is ``input.tree_type`` as ``simulation_info.yaml`` gives it (None when absent);
    the runs' tree type is the template's, when its ``input`` block gives one, over it
    (:func:`_tree_type`).
    """

    first_file: int
    last_file: int
    box_size: float
    hubble_h: float
    scale_factors: tuple[float, ...]
    info_path: Path
    a_list_path: Path
    tree_type: Any = None


STORE_ENV = "MIMIC_BENCH_STORE"
"""The environment variable that names the run store in place of the spec's ``store`` (ignored
when empty); the top-level ``--store`` flag of ``mimic-bench.py`` sets it for the command."""


def load_calibration_spec(path: Path, repo_root: Path) -> CalibrationSpec:
    """Read and validate a calibration spec against a Mimic repository.

    Args:
        path: The spec file.
        repo_root: The Mimic repository root; the template, the model and simulation packages and
            the observation tables (``<repo_root>/observations``) are read from it.

    Returns:
        The validated spec. When the environment variable :data:`STORE_ENV` is set and not empty,
        its ``store`` is that path (relative to the working directory, not the spec file); the
        spec file and so its bytes are untouched.

    Raises:
        CalibrationSpecError: On any refusal described in the module docstring; the message
            starts with ``path`` and names the dotted key at fault.
        ExtensionError: If an extension file is refused (naming ``extensions[i]`` and the file),
            or a component's code raises or breaks its contract while the spec is loaded (naming
            the statistic and the file that registered the component); the message starts with
            ``path``.
    """
    path = Path(path)
    repo_root = Path(repo_root)
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise CalibrationSpecError(
            f"{path}: cannot read calibration spec ({exc.strerror})"
        ) from exc
    try:
        raw = yaml.load(data.decode("utf-8"), Loader=CoreSchemaLoader)  # a SafeLoader subclass
    except (UnicodeDecodeError, yaml.YAMLError, SpecError) as exc:
        raise CalibrationSpecError(f"{path}: not a valid calibration spec ({exc})") from exc
    from mimic_bench.builtin_components import register_builtins  # here, so no import loop

    try:
        spec = _parse(raw, path, repo_root, register_builtins)
    except _Refusal as exc:
        raise CalibrationSpecError(f"{path}: {exc}") from exc
    override = os.environ.get(STORE_ENV)
    if override:
        spec = dataclasses.replace(spec, store=Path(override).resolve())
    return spec


def with_box(spec: CalibrationSpec, first_file: Any, last_file: Any) -> CalibrationSpec:
    """A loaded spec with its box replaced by tree files ``first_file`` to ``last_file``.

    Everything else is the spec's own. The new box is validated against the simulation's file
    range and the runs' tree type, and its volume computed from the simulation's metadata, exactly
    as a spec's ``box`` is (re-read from ``<repo_root>/simulations/<sim>/simulation_info.yaml``
    and the template), so the run file's
    ``input`` block, the run key (which hashes the first and last file) and the reducer-set
    identity (whose definition records the volume) all follow the new box. The spec's
    ``source`` is unchanged: the result is a spec built in memory, not a file.

    Raises:
        CalibrationSpecError: If either file is not a non-negative integer, the box is not
            within the simulation's files (``first_file <= last_file`` inside its
            ``input.first_file`` to ``input.last_file``), or the runs' tree type is
            :data:`~mimic_bench.capture.HORIZONTAL_TREE_TYPE` and the box is not the whole file
            range (the template and the simulation's metadata re-read for its tree type), naming
            the spec and the simulation's metadata.
    """
    try:
        simulation = _read_simulation(Path(spec.repo_root), spec.simulation)
        content = _read_yaml(Path(spec.template), "run-file template", "template")
        box = _parse_box(
            {"first_file": first_file, "last_file": last_file},
            simulation,
            _tree_type(content, simulation),
        )
    except _Refusal as exc:
        raise CalibrationSpecError(f"{spec.source}: overriding the box: {exc}") from exc
    return dataclasses.replace(spec, box=box)


# Scalar helpers. Each raises _Refusal naming the dotted key.


def _join(path: str, key: Any) -> str:
    """Join a dotted path and a key."""
    return f"{path}.{key}" if path else str(key)


def _mapping(value: Any, path: str) -> dict:
    """Return ``value`` if it is a mapping."""
    if not isinstance(value, dict):
        raise _Refusal(f"{path}: expected a mapping, found {value!r}")
    return value


def _list(value: Any, path: str, *, non_empty: bool = True) -> list:
    """Return ``value`` if it is a list (non-empty when asked)."""
    if not isinstance(value, list):
        raise _Refusal(f"{path}: expected a list, found {value!r}")
    if non_empty and not value:
        raise _Refusal(f"{path}: must not be empty")
    return value


def _check_keys(
    mapping: dict, path: str, required: Sequence[str], optional: Sequence[str] = ()
) -> None:
    """Refuse a key that is not allowed, then a required key that is absent."""
    allowed = (*required, *optional)
    for key in mapping:
        if key not in allowed:
            raise _Refusal(f"{_join(path, key)}: unknown key (allowed here: {', '.join(allowed)})")
    for key in required:
        if key not in mapping:
            raise _Refusal(f"{_join(path, key)}: required key is missing")


def _text(value: Any, path: str) -> str:
    """Return a non-empty string."""
    if not isinstance(value, str) or not value.strip():
        raise _Refusal(f"{path}: expected a non-empty string, found {value!r}")
    return value


def _is_number(value: Any) -> bool:
    """True for a finite int or float; a boolean is not a number."""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _number(value: Any, path: str) -> float:
    """Return a finite number (not a boolean) as a float."""
    if not _is_number(value):
        raise _Refusal(f"{path}: expected a finite number, found {value!r}")
    return float(value)


def _integer(value: Any, path: str, *, minimum: int) -> int:
    """Return an integer (not a boolean, not a float) of at least ``minimum``."""
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise _Refusal(f"{path}: must be an integer of at least {minimum}, found {value!r}")
    return value


def _pair(value: Any, path: str) -> tuple[float, float]:
    """Return ``[low, high]`` as two finite numbers with ``low < high``."""
    if not (isinstance(value, list) and len(value) == 2 and all(map(_is_number, value))):
        raise _Refusal(f"{path}: expected [low, high], two finite numbers, found {value!r}")
    low, high = float(value[0]), float(value[1])
    if low >= high:
        raise _Refusal(f"{path}: low ({low!r}) must be below high ({high!r})")
    return low, high


def _scale(value: Any, path: str) -> str:
    """Return a sampling scale."""
    if value not in SCALES:
        raise _Refusal(f"{path}: must be one of {', '.join(SCALES)}, found {value!r}")
    return value


def _check_range(bounds: tuple[float, float], scale: str, path: str) -> None:
    """Refuse a log scale whose range is not positive."""
    if scale == "log" and bounds[0] <= 0.0:
        raise _Refusal(f"{path}: a log scale needs low > 0, found {bounds[0]!r}")


def _one_line(value: Any, path: str) -> str:
    """Return a non-empty, single-line string."""
    text = _text(value, path)
    if "\n" in text.strip():
        raise _Refusal(f"{path}: must be one line, found {value!r}")
    return text.strip()


def _read_yaml(path: Path, what: str, key: str) -> Any:
    """Read one repository YAML file with the strict loader, refusing under ``key``."""
    try:
        text = path.read_bytes().decode("utf-8")
        return yaml.load(text, Loader=CoreSchemaLoader)  # a SafeLoader subclass
    except OSError as exc:
        raise _Refusal(f"{key}: cannot read {what} {path} ({exc.strerror})") from exc
    except (UnicodeDecodeError, yaml.YAMLError, SpecError) as exc:
        raise _Refusal(f"{key}: {what} {path} is not valid YAML ({exc})") from exc


def _dig(node: Any, keys: Sequence[str]) -> Any:
    """``node[k0][k1]...``, or None when any level is missing or not a mapping."""
    for key in keys:
        if not isinstance(node, dict) or key not in node:
            return None
        node = node[key]
    return node


_OBSERVATIONS: ModuleType | None = None


def _observations() -> ModuleType:
    """The repository's ``mimic_observations``, imported once from :data:`OBSERVATIONS_MODULE`."""
    global _OBSERVATIONS
    if _OBSERVATIONS is None:
        module = sys.modules.get("mimic_observations")
        if module is None:
            spec = importlib.util.spec_from_file_location("mimic_observations", OBSERVATIONS_MODULE)
            module = importlib.util.module_from_spec(spec)
            sys.modules["mimic_observations"] = module
            spec.loader.exec_module(module)
        _OBSERVATIONS = module
    return _OBSERVATIONS


# The repository side: template, simulation metadata and tables.


def _read_template(
    raw: Any, repo_root: Path, model: str, simulation: str
) -> tuple[Path, dict, dict]:
    """Resolve the template, check its model and simulation, and return it with its parameters
    and its whole content (as the strict loader reads it)."""
    text = _text(raw, "template")
    if Path(text).is_absolute():
        raise _Refusal(f"template: must be relative to the repository root, found {text!r}")
    template = repo_root / text
    content = _read_yaml(template, "run-file template", "template")
    for key, expected in (("model", model), ("simulation", simulation)):
        found = _dig(content, (key, "name"))
        if found != expected:
            raise _Refusal(
                f"template: {template} has {key}.name {found!r}, but the spec's {key} is "
                f"{expected!r}"
            )
    parameters = _dig(content, ("modules", "parameters"))
    if not isinstance(parameters, dict):
        raise _Refusal(f"template: {template} has no modules.parameters mapping")
    return template, parameters, content


def _tree_type(template_content: Any, simulation: _SimulationInfo) -> Any:
    """The runs' ``input.tree_type``: the template's ``input`` block merged over the simulation's
    (the template's value when it gives one, else ``simulation_info.yaml``'s; None when neither
    does), as the run files resolve it."""
    template_input = _dig(template_content, ("input",))
    if isinstance(template_input, dict) and "tree_type" in template_input:
        return template_input["tree_type"]
    return simulation.tree_type


def _read_simulation(repo_root: Path, simulation: str) -> _SimulationInfo:
    """Read the simulation's file range, box size, h and scale factors from its metadata."""
    info_path = repo_root / "simulations" / simulation / "simulation_info.yaml"
    info = _read_yaml(info_path, "simulation metadata", "simulation")

    def field(keys: Sequence[str], check, what: str) -> Any:
        value = _dig(info, keys)
        if not check(value):
            raise _Refusal(
                f"simulation: {info_path} gives {'.'.join(keys)} as {value!r}, not {what}"
            )
        return value

    def is_int(value: Any) -> bool:
        return isinstance(value, int) and not isinstance(value, bool) and value >= 0

    def is_positive(value: Any) -> bool:
        return _is_number(value) and value > 0

    first_file = field(("input", "first_file"), is_int, "a non-negative integer")
    last_file = field(("input", "last_file"), is_int, "a non-negative integer")
    if last_file < first_file:
        raise _Refusal(f"simulation: {info_path} has input.last_file below input.first_file")
    box_size = field(("simulation", "box_size", "value"), is_positive, "a positive number")
    field(("simulation", "box_size", "units"), lambda value: value == VOLUME_UNITS, VOLUME_UNITS)
    hubble_h = field(("simulation", "cosmology", "hubble_h"), is_positive, "a positive number")
    a_list = field(
        ("input", "snapshot_list_file"),
        lambda value: isinstance(value, str) and bool(value.strip()),
        "a path",
    )
    a_list_path = repo_root / a_list
    try:
        lines = a_list_path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as exc:
        raise _Refusal(
            f"simulation: cannot read the scale-factor list {a_list_path} ({exc})"
        ) from exc
    scale_factors = []
    for number, line in enumerate(lines, start=1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        try:
            value = float(line)
        except ValueError:
            value = math.nan
        if not (math.isfinite(value) and value > 0):
            raise _Refusal(
                f"simulation: {a_list_path} line {number}: {line!r} is not a positive scale factor"
            )
        scale_factors.append(value)
    if not scale_factors:
        raise _Refusal(f"simulation: {a_list_path} lists no scale factors")
    return _SimulationInfo(
        first_file=first_file,
        last_file=last_file,
        box_size=float(box_size),
        hubble_h=float(hubble_h),
        scale_factors=tuple(scale_factors),
        info_path=info_path,
        a_list_path=a_list_path,
        tree_type=_dig(info, ("input", "tree_type")),
    )


# Sections.


def _parse_box(raw: Any, simulation: _SimulationInfo, tree_type: Any) -> Box:
    """Validate ``box`` against the simulation's file range and compute its volume.

    ``tree_type`` is the runs' tree type (:func:`_tree_type`): for
    :data:`~mimic_bench.capture.HORIZONTAL_TREE_TYPE` (compared case-insensitively), whose reader
    reads every snapshot file of the scale-factor list whatever the file range, the box must be
    the simulation's whole file range.
    """
    raw = _mapping(raw, "box")
    _check_keys(raw, "box", ("first_file", "last_file"))
    first = _integer(raw["first_file"], "box.first_file", minimum=0)
    last = _integer(raw["last_file"], "box.last_file", minimum=0)
    if not simulation.first_file <= first <= last <= simulation.last_file:
        raise _Refusal(
            f"box: files {first}-{last} must satisfy {simulation.first_file} <= first_file <= "
            f"last_file <= {simulation.last_file} ({simulation.info_path} input block)"
        )
    whole = (simulation.first_file, simulation.last_file)
    if (
        isinstance(tree_type, str)
        and tree_type.lower() == HORIZONTAL_TREE_TYPE
        and (first, last) != whole
    ):
        raise _Refusal(
            f"box: files {first}-{last} are not the simulation's whole file range "
            f"{whole[0]}-{whole[1]} ({simulation.info_path} input block); the runs' tree type "
            f"{tree_type!r} reads every snapshot file of the scale-factor list whatever the file "
            "range, so a partial box would give a volume that is not the one the runs read"
        )
    n_files = last - first + 1
    total_files = simulation.last_file - simulation.first_file + 1
    volume = simulation.box_size**3 * n_files / total_files
    return Box(first, last, n_files, total_files, simulation.box_size, volume)


def _parse_substeps(raw: Any) -> Substeps:
    """Validate ``substeps``: ``{fixed: n}`` or ``{range: [low, high], scale: log}``."""
    raw = _mapping(raw, "substeps")
    if "fixed" in raw:
        _check_keys(raw, "substeps", ("fixed",))
        return Substeps(_integer(raw["fixed"], "substeps.fixed", minimum=1), None, None)
    _check_keys(raw, "substeps", ("range", "scale"))
    bounds = raw["range"]
    if not (
        isinstance(bounds, list)
        and len(bounds) == 2
        and all(isinstance(v, int) and not isinstance(v, bool) for v in bounds)
    ):
        raise _Refusal(f"substeps.range: expected [low, high], two integers, found {bounds!r}")
    low, high = bounds
    if not 1 <= low < high:
        raise _Refusal(f"substeps.range: must satisfy 1 <= low < high, found {bounds!r}")
    if raw["scale"] != "log":
        raise _Refusal(f"substeps.scale: must be log, found {raw['scale']!r}")
    return Substeps(None, (low, high), "log")


def _parse_parameters(raw: Any, repo_root: Path, model: str, template: Path) -> Parameters:
    """Read the package's parameter ranges and apply the spec's overrides to searched ones."""
    raw = _mapping(raw, "parameters")
    _check_keys(raw, "parameters", ("from_metadata", "overrides"))
    if raw["from_metadata"] is not True:
        raise _Refusal(f"parameters.from_metadata: must be true, found {raw['from_metadata']!r}")
    try:
        records = read_parameter_ranges(repo_root / "models" / model, template)
    except MetadataError as exc:
        raise _Refusal(f"parameters.from_metadata: {exc}") from exc
    by_name = {record.name: record for record in records}

    overrides: list[Override] = []
    replaced: dict[str, ParameterRange] = {}
    for index, entry in enumerate(_list(raw["overrides"], "parameters.overrides", non_empty=False)):
        path = f"parameters.overrides[{index}]"
        entry = _mapping(entry, path)
        _check_keys(entry, path, ("name",), ("range", "scale"))
        name = _text(entry["name"], f"{path}.name")
        record = by_name.get(name)
        if record is None:
            raise _Refusal(f"{path}.name: {name!r} is not in the package's parameter ranges")
        if not record.searched:
            raise _Refusal(
                f"{path}.name: {name!r} is held, not searched, so it has no range to override"
            )
        if name in replaced:
            raise _Refusal(f"{path}.name: {name!r} is overridden twice")
        if "range" not in entry and "scale" not in entry:
            raise _Refusal(f"{path}: an override must replace the range, the scale or both")
        bounds = _pair(entry["range"], f"{path}.range") if "range" in entry else None
        scale = _scale(entry["scale"], f"{path}.scale") if "scale" in entry else None
        new_range = bounds if bounds is not None else record.range
        new_scale = scale if scale is not None else record.scale
        _check_range(new_range, new_scale, f"{path}.range" if bounds else f"{path}.scale")
        if not new_range[0] <= record.default <= new_range[1]:
            raise _Refusal(
                f"{path}.range: the template default {record.default!r} lies outside "
                f"[{new_range[0]!r}, {new_range[1]!r}]"
            )
        replaced[name] = dataclasses.replace(record, range=new_range, scale=new_scale)
        overrides.append(Override(name, bounds, scale))

    searched = tuple(replaced.get(r.name, r) for r in records if r.searched)
    held = tuple(record for record in records if not record.searched)
    return Parameters(searched, held, tuple(overrides))


def _parse_inert(raw: Any, template_parameters: dict) -> InertControl:
    """Validate ``inert_control``; its name must not be a template parameter."""
    raw = _mapping(raw, "inert_control")
    _check_keys(raw, "inert_control", ("name", "range", "scale"))
    name = _text(raw["name"], "inert_control.name")
    if name in template_parameters:
        raise _Refusal(
            f"inert_control.name: {name!r} is a parameter of the template, so it is not inert"
        )
    bounds = _pair(raw["range"], "inert_control.range")
    scale = _scale(raw["scale"], "inert_control.scale")
    _check_range(bounds, scale, "inert_control.range")
    return InertControl(name, bounds, scale)


def _as_number(value: Any) -> float | None:
    """The value as a float when it is a number or text that parses as one, else None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            return None
    return None


def _as_text(value: Any) -> str:
    """The value as YAML would write it (booleans lower case)."""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def is_held_substeps_text(value: Any) -> bool:
    """Whether a template's ``SubSteps``, as ``BaseLoader`` reads it (its written text), can be
    held: a positive integer written in ASCII digits. The one rule the loader and
    :mod:`mimic_bench.runfile` both apply, so a template refused by one is refused by the other
    (``+10`` or ``0x0A``, which the core schema would read as 10, are refused; a quoted ``"10"``
    is accepted, its text being ``10``)."""
    return isinstance(value, str) and value.isascii() and value.isdigit() and int(value) >= 1


def _held_substeps(template: Path) -> HeldValue:
    """``SubSteps`` held at the template's value, for a spec without ``substeps``.

    The template is read again with ``BaseLoader``, as the run-file builder reads it, and its
    ``SubSteps`` text must pass :func:`is_held_substeps_text`; the value listed is its integer.

    Raises:
        _Refusal: Under ``substeps``, when the template has no ``SubSteps`` or its text does not
            pass :func:`is_held_substeps_text`.
    """
    try:
        content = yaml.load(template.read_bytes().decode("utf-8"), Loader=yaml.BaseLoader)
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        raise _Refusal(
            f"substeps: cannot read {template} as the run files read it ({exc})"
        ) from exc
    if not isinstance(content, dict) or SUBSTEPS_KEY not in content:
        raise _Refusal(
            f"substeps: the spec has none, so {SUBSTEPS_KEY} is held at the template's value, "
            f"but {template} has no {SUBSTEPS_KEY}"
        )
    value = content[SUBSTEPS_KEY]
    if not is_held_substeps_text(value):
        raise _Refusal(
            f"substeps: the spec has none, so {SUBSTEPS_KEY} is held at the template's value, "
            f"but {template} gives {SUBSTEPS_KEY} {value!r}, not an integer of at least 1 "
            "written in ASCII digits"
        )
    return HeldValue(SUBSTEPS_KEY, int(value), HELD_NO_SUBSTEPS)


def _held_parameters(
    template_parameters: dict, parameters: Parameters, switches: tuple[Switch, ...] | None
) -> tuple[HeldValue, ...]:
    """Each template ``modules.parameters`` key that is not searched, in template order, at the
    template's value: a switch, held by the parameter ranges, or (with no ``switches`` in the
    spec) not in the parameter ranges."""
    searched = {record.name for record in parameters.searched}
    held = {record.name for record in parameters.held}
    switched = {switch.name for switch in switches or ()}
    found = []
    for name, value in template_parameters.items():
        if name in searched:
            continue
        if name in held:
            reason = HELD_BY_RANGES
        elif name in switched:
            reason = HELD_SWITCH
        else:  # only reachable without switches: _parse_switches refuses it otherwise
            reason = HELD_NOT_RANGED
        found.append(HeldValue(f"modules.parameters.{name}", value, reason))
    return tuple(found)


def _parse_switches(
    raw: Any, template_parameters: dict, parameters: Parameters, template: Path
) -> tuple[Switch, ...]:
    """Validate ``switches``, and refuse a template parameter neither ranged nor switched."""
    raw = _mapping(raw, "switches")
    ranged = {record.name for record in (*parameters.searched, *parameters.held)}
    switches = []
    for name, value in raw.items():
        path = _join("switches", name)
        if name not in template_parameters:
            raise _Refusal(f"{path}: {template} has no modules.parameters.{name}")
        if name in ranged:
            raise _Refusal(f"{path}: {name} has a declared range, so it cannot also be a switch")
        expected = template_parameters[name]
        left, right = _as_number(value), _as_number(expected)
        same = (
            left == right
            if left is not None and right is not None
            else (_as_text(value) == _as_text(expected))
        )
        if not same:
            raise _Refusal(f"{path}: {value!r} differs from the template's value {expected!r}")
        switches.append(Switch(name, value))
    unaccounted = [name for name in template_parameters if name not in ranged and name not in raw]
    if unaccounted:
        raise _Refusal(
            f"switches: template parameter(s) {', '.join(map(str, unaccounted))} have neither a "
            f"declared range nor a switch; declare each, so no parameter is held silently"
        )
    return tuple(switches)


def _parse_design(raw: Any) -> Design:
    """Validate ``design``: a seed and uniquely named sets."""
    raw = _mapping(raw, "design")
    _check_keys(raw, "design", ("seed", "sets"))
    seed = _integer(raw["seed"], "design.seed", minimum=0)
    sets = []
    for index, entry in enumerate(_list(raw["sets"], "design.sets")):
        path = f"design.sets[{index}]"
        entry = _mapping(entry, path)
        _check_keys(entry, path, ("name", "size"))
        name = _text(entry["name"], f"{path}.name")
        if any(existing.name == name for existing in sets):
            raise _Refusal(f"{path}.name: {name!r} is repeated")
        sets.append(DesignSet(name, _integer(entry["size"], f"{path}.size", minimum=1)))
    return Design(seed, tuple(sets))


def _parse_store(raw: Any, source: Path) -> Path:
    """Resolve ``store`` (absolute, or relative to the spec file)."""
    path = Path(_text(raw, "store"))
    return path if path.is_absolute() else (source.parent / path).resolve()


# Statistics, their kinds and their targets.


def _sub(path: str, key: str) -> str:
    """The dotted key ``key`` below ``path`` (``path`` itself for an empty key)."""
    return _join(path, key) if key else path


class _EntryContext:
    """The :class:`~mimic_bench.extensions.ParseContext` a statistic kind's ``parse`` receives.

    Every refusal raises :class:`CalibrationSpecError` naming the spec file and the dotted key.
    """

    shown_keys: tuple[str, ...] = COMMON_STATISTIC_KEYS
    """The keys the core reads at the entry's top level, listed with an unknown key's refusal."""

    def __init__(self, source: Path, path: str, kind: str, simulation: _SimulationInfo) -> None:
        self.source = source
        self.path = path
        self.kind = kind
        self.edges_key: str | None = None
        self._simulation = simulation

    def refuse(self, key: str, message: str) -> NoReturn:
        raise CalibrationSpecError(f"{self.source}: {_sub(self.path, key)}: {message}")

    def _call(self, helper, *arguments, **keywords):
        """Call one of the loader's helpers, its refusal raised as :class:`CalibrationSpecError`."""
        try:
            return helper(*arguments, **keywords)
        except _Refusal as exc:
            raise CalibrationSpecError(f"{self.source}: {exc}") from exc

    def check_keys(
        self,
        entry: dict,
        required: Sequence[str],
        optional: Sequence[str] = (),
        *,
        key: str = "",
    ) -> None:
        path = _sub(self.path, key)
        allowed = (*required, *optional)
        shown = (*(self.shown_keys if not key else ()), *allowed)
        for name in entry:
            if name not in allowed:
                self.refuse(_join(key, name), f"unknown key (allowed here: {', '.join(shown)})")
        for name in required:
            if name not in entry:
                raise CalibrationSpecError(
                    f"{self.source}: {_join(path, name)}: required key is missing"
                )

    def mapping(self, value: Any, key: str) -> dict:
        return self._call(_mapping, value, _sub(self.path, key))

    def sequence(self, value: Any, key: str, *, non_empty: bool = True) -> list:
        return self._call(_list, value, _sub(self.path, key), non_empty=non_empty)

    def text(self, value: Any, key: str) -> str:
        return self._call(_text, value, _sub(self.path, key))

    def number(self, value: Any, key: str) -> float:
        return self._call(_number, value, _sub(self.path, key))

    def integer(self, value: Any, key: str, *, minimum: int) -> int:
        return self._call(_integer, value, _sub(self.path, key), minimum=minimum)

    def pair(self, value: Any, key: str) -> tuple[float, float]:
        return self._call(_pair, value, _sub(self.path, key))

    def one_line(self, value: Any, key: str) -> str:
        return self._call(_one_line, value, _sub(self.path, key))

    def snapshots(self, value: Any, key: str, *, count: int | None = None) -> tuple[int, ...]:
        return self._call(
            _snapshots, value, _sub(self.path, key), self.kind, count, self._simulation
        )

    def edges(self, value: Any, key: str) -> tuple[float, ...]:
        path = _sub(self.path, key)
        edges = self._call(_parse_edges, value, path)
        self.edges_key = f"{path}.edges"
        return edges


class _TargetContext(_EntryContext):
    """The :class:`~mimic_bench.component_contracts.TargetParseContext` a target kind's ``parse``
    receives: keys relative to the ``target`` block."""

    shown_keys = ("kind",)

    def __init__(
        self,
        source: Path,
        statistic: _EntryContext,
        simulation: _SimulationInfo,
        repo_root: Path,
        snapshots: tuple[int, ...],
        redshifts: tuple[float, ...],
        declared_edges: tuple[float, ...] | None,
        registry: Registry,
    ) -> None:
        super().__init__(source, f"{statistic.path}.target", statistic.kind, simulation)
        self._registry = registry
        self.statistic_path = statistic.path
        self.repo_root = repo_root
        self.hubble_h = simulation.hubble_h
        self.statistic_snapshots = snapshots
        self.statistic_redshifts = redshifts
        self.declared_edges = declared_edges
        self._edges_key = statistic.edges_key or f"{statistic.path} (its declared edges)"

    def refuse_edges(self, index: int | None, message: str) -> NoReturn:
        key = self._edges_key if index is None else f"{self._edges_key}[{index}]"
        raise CalibrationSpecError(f"{self.source}: {key}: {message}")

    def target_function(self, value: Any, key: str) -> tuple[str, Callable[..., Any]]:
        name = self.text(value, key)
        names = self._registry.names(TARGET_FUNCTION)
        if name not in names:
            self.refuse(
                key,
                f"no target function {name!r} is registered for this spec (registered: "
                f"{', '.join(names) or 'none'}); an extension file the spec lists registers one",
            )
        return name, self._registry.target_function(name)


def _snapshots(
    raw: Any, path: str, kind: str, count: int | None, simulation: _SimulationInfo
) -> tuple[int, ...]:
    """Validate a statistic's snapshots (exactly ``count`` of them when given)."""
    values = _list(raw, path)
    if count is not None and len(values) != count:
        what = "exactly one snapshot" if count == 1 else f"exactly {count} snapshots"
        raise _Refusal(f"{path}: a {kind} takes {what}, found {values!r}")
    total = len(simulation.scale_factors)
    snapshots = []
    for index, value in enumerate(values):
        snapshot = _integer(value, f"{path}[{index}]", minimum=0)
        if snapshot >= total:
            raise _Refusal(
                f"{path}[{index}]: snapshot {snapshot} is beyond {simulation.a_list_path}, which "
                f"lists {total} scale factors"
            )
        if snapshot in snapshots:
            raise _Refusal(f"{path}[{index}]: snapshot {snapshot} is repeated")
        snapshots.append(snapshot)
    return tuple(snapshots)


def _parse_edges(raw: Any, path: str) -> tuple[float, ...]:
    """Validate ``bins``: ``{edges: [...]}``, strictly increasing finite numbers."""
    raw = _mapping(raw, path)
    _check_keys(raw, path, ("edges",))
    values = _list(raw["edges"], f"{path}.edges")
    if len(values) < 2:
        raise _Refusal(f"{path}.edges: needs at least two edges, found {values!r}")
    edges = tuple(_number(value, f"{path}.edges[{i}]") for i, value in enumerate(values))
    for index in range(1, len(edges)):
        if edges[index] <= edges[index - 1]:
            raise _Refusal(
                f"{path}.edges[{index}]: {edges[index]!r} does not exceed the edge before it "
                f"({edges[index - 1]!r}); edges must be strictly increasing"
            )
    return edges


def _component(where: str, method: str, call: Callable[[], Any]) -> Any:
    """Call a component's method while the spec is loaded.

    A :class:`CalibrationSpecError` (a refusal through the context), ``KeyboardInterrupt`` and
    ``MemoryError`` pass through unchanged; any other exception (``SystemExit`` included, as the
    extension loader treats it) is refused as an :class:`~mimic_bench.extensions.ExtensionError`
    naming ``where`` (the spec, the statistic and the component with the file that registered
    it), the method and the exception's type.
    """
    try:
        return call()
    except (CalibrationSpecError, KeyboardInterrupt, MemoryError):
        raise
    except BaseException as exc:
        raise ExtensionError(f"{where}: {method} raised {type(exc).__name__}: {exc}") from exc


def _kind_answers(
    kind: Any, definition: Any, simulation: _SimulationInfo, where: str
) -> tuple[tuple[int, ...], tuple[float, ...] | None, TargetNeeds]:
    """The kind's snapshots, declared edges and needs, each checked against the contract.

    Args:
        where: The spec file, the statistic's dotted key and the kind with its source.

    Raises:
        ExtensionError: Naming ``where``, if a method raises or an answer breaks the contract of
            :class:`~mimic_bench.extensions.StatisticKind`.
    """

    def broken(message: str) -> NoReturn:
        raise ExtensionError(f"{where}: {message}")

    snapshots = _component(where, "snapshots()", lambda: kind.snapshots(definition))
    total = len(simulation.scale_factors)
    if (
        not isinstance(snapshots, (tuple, list))
        or not snapshots
        or not all(isinstance(s, int) and not isinstance(s, bool) for s in snapshots)
        or not all(0 <= s < total for s in snapshots)
        or len(set(snapshots)) != len(snapshots)
    ):
        broken(f"snapshots() gave {snapshots!r}, not distinct snapshots of the simulation")
    for method in ("properties", "raw_units"):
        values = _component(where, f"{method}()", lambda m=method: getattr(kind, m)(definition))
        if not isinstance(values, (tuple, list)) or not all(
            isinstance(v, str) and v.strip() for v in values
        ):
            broken(f"{method}() gave {values!r}, not a tuple of non-empty strings")
        if method == "properties" and not values:
            broken("properties() names no property")
    edges = _component(where, "declared_edges()", lambda: kind.declared_edges(definition))
    if edges is not None:
        if not is_strictly_increasing(edges):
            broken(f"declared_edges() gave {edges!r}, not strictly increasing finite numbers")
        edges = tuple(float(edge) for edge in edges)
    needs = _component(where, "target_needs()", lambda: kind.target_needs(definition))
    if not isinstance(needs, TargetNeeds):
        broken(f"target_needs() gave {needs!r}, not a TargetNeeds")
    if (needs.layout == "bins") != (edges is not None):
        broken(
            f"target_needs() gives the layout {needs.layout!r} but declared_edges() gives "
            f"{'no edges' if edges is None else 'edges'}; a bins layout, and only it, has edges"
        )
    identity = _component(where, "identity()", lambda: kind.identity(definition))
    try:
        json.dumps(identity, sort_keys=True, allow_nan=False)
    except (TypeError, ValueError) as exc:
        broken(f"identity() is not canonical JSON-able data ({exc})")
    return tuple(snapshots), edges, needs


def _parse_target(
    raw: Any,
    context: _EntryContext,
    registry: Registry,
    needs: TargetNeeds,
    definition: Any,
    target_context: _TargetContext,
) -> tuple[str, Any]:
    """Resolve a statistic's ``target`` block's kind, parse the block through it, and, for a
    binned statistic, convert its declared edges once through the kind's ``model_coordinate``, so
    a faulty or contract-breaking target kind is refused before anything is run or hashed.

    Raises:
        ExtensionError: Naming the spec, the statistic and the target kind's source, if its
            ``parse`` or ``model_coordinate`` raises, or the model edges are not as many finite,
            strictly increasing values as were declared.
    """
    path = f"{context.path}.target"
    entry = _mapping(raw, path)
    if "kind" in entry:
        name = entry["kind"]
        names = registry.names(TARGET_KIND)
        if not isinstance(name, str) or name not in names:
            raise _Refusal(f"{path}.kind: must be one of {', '.join(names)}, found {name!r}")
        component = registry.target_kind(name)
    else:
        component = registry.default_target_kind()
        if component is None:
            raise _Refusal(f"{path}.kind: required, since no registered target kind is the default")
    body = {key: value for key, value in entry.items() if key != "kind"}
    source = registry.entry(TARGET_KIND, component.name).source
    where = f"{target_context.source}: {path}: target kind {component.name!r} ({source})"
    target = _component(
        where, "parse()", lambda: component.parse(body, needs, definition, target_context)
    )
    edges = target_context.declared_edges
    if edges is not None:
        coordinates = CoordinateContext(target_context.hubble_h)
        model = _component(
            where,
            "model_coordinate()",
            lambda: component.model_coordinate(target, edges, coordinates),
        )
        try:
            values = [float(value) for value in model]
        except (TypeError, ValueError):
            values = None
        if values is None or len(values) != len(edges) or not is_strictly_increasing(values):
            raise ExtensionError(
                f"{where}: model_coordinate() gave {model!r} for the declared edges "
                f"{list(edges)!r}; it must give as many finite, strictly increasing edges"
            )
    return component.name, target


SELECTION_SUBJECTS = ("property", "ratio")
SELECTION_COMPARATORS = ("in", "above", "below")
"""The keys of a ``select`` clause: exactly one subject and exactly one comparator."""


def _parse_selection(raw: Any, path: str) -> tuple[dict[str, Any], ...]:
    """A statistic's ``select``: a non-empty list of clauses, all of which a galaxy must satisfy.

    A clause is ``{property: P, in: [v, ...]}`` (distinct finite numbers), ``{property: P, above:
    x}`` or ``{property: P, below: x}`` (strict, finite ``x``), or ``{ratio: [P, Q], above: x}`` or
    ``{ratio: [P, Q], below: x}`` (two distinct names: P over Q in converted units). The canonical
    form holds every number as a float and the ``in`` values sorted, so a reordered list is the
    same selection.

    Raises:
        _Refusal: Naming ``<path>[j].<key>`` for a clause outside the grammar, or ``path`` for an
            empty or non-list ``select``.
    """
    clauses = []
    for index, clause in enumerate(_list(raw, path)):
        where = f"{path}[{index}]"
        clause = _mapping(clause, where)
        _check_keys(clause, where, (), (*SELECTION_SUBJECTS, *SELECTION_COMPARATORS))
        for keys in (SELECTION_SUBJECTS, SELECTION_COMPARATORS):
            present = [key for key in keys if key in clause]
            if len(present) != 1:
                key = present[-1] if present else keys[0]
                raise _Refusal(f"{where}.{key}: give exactly one of {', '.join(keys)}")
        if "property" in clause:
            canonical: dict[str, Any] = {"property": _text(clause["property"], f"{where}.property")}
        else:
            names = _list(clause["ratio"], f"{where}.ratio")
            names = tuple(_text(name, f"{where}.ratio[{i}]") for i, name in enumerate(names))
            if len(names) != 2 or names[0] == names[1]:
                raise _Refusal(f"{where}.ratio: must be two distinct property names [P, Q]")
            canonical = {"ratio": names}
        if "in" in clause:
            if "ratio" in canonical:
                raise _Refusal(f"{where}.in: a ratio takes above or below")
            values = _list(clause["in"], f"{where}.in")
            values = [_number(value, f"{where}.in[{i}]") for i, value in enumerate(values)]
            if len(set(values)) != len(values):
                raise _Refusal(f"{where}.in: values must be distinct, found {values!r}")
            canonical["in"] = tuple(sorted(values))
        else:
            comparator = "above" if "above" in clause else "below"
            canonical[comparator] = _number(clause[comparator], f"{where}.{comparator}")
        clauses.append(canonical)
    return tuple(clauses)


def _parse_statistic(
    raw: Any,
    index: int,
    simulation: _SimulationInfo,
    repo_root: Path,
    source: Path,
    registry: Registry,
) -> Statistic:
    """Validate one statistic through its kind, then its target through the target's kind."""
    path = f"statistics[{index}]"
    raw = _mapping(raw, path)
    kind_name = raw.get("kind")
    names = registry.names(STATISTIC_KIND)
    if not isinstance(kind_name, str) or kind_name not in names:
        raise _Refusal(f"{path}.kind: must be one of {', '.join(names)}, found {kind_name!r}")
    if "name" not in raw:
        raise _Refusal(f"{path}.name: required key is missing")
    name = _text(raw["name"], f"{path}.name")
    kind = registry.statistic_kind(kind_name)
    context = _EntryContext(source, path, kind_name, simulation)
    entry = {key: value for key, value in raw.items() if key not in COMMON_STATISTIC_KEYS}
    origin = registry.entry(STATISTIC_KIND, kind_name).source
    where = f"{source}: {path}: statistic kind {kind_name!r} ({origin})"
    definition = _component(where, "parse()", lambda: kind.parse(entry, context))
    snapshots, edges, needs = _kind_answers(kind, definition, simulation, where)
    redshifts = tuple(1.0 / simulation.scale_factors[s] - 1.0 for s in snapshots)
    held_back = raw.get("held_back", False)
    if not isinstance(held_back, bool):
        raise _Refusal(f"{path}.held_back: must be true or false, found {held_back!r}")
    selection = _parse_selection(raw["select"], f"{path}.select") if "select" in raw else None
    target_kind, target = None, None
    if "target" in raw:
        target_context = _TargetContext(
            source, context, simulation, repo_root, snapshots, redshifts, edges, registry
        )
        target_kind, target = _parse_target(
            raw["target"], context, registry, needs, definition, target_context
        )
    statistic = Statistic(
        name=name,
        kind=kind_name,
        definition=definition,
        snapshots=snapshots,
        redshifts=redshifts,
        edges=edges,
        needs=needs,
        target_kind=target_kind,
        target=target,
        held_back=held_back,
        selection=selection,
    )
    try:
        target_columns(statistic)
    except ExtensionError as exc:
        raise _Refusal(f"{path}: {exc}") from exc
    return statistic


def _load_extensions(
    raw: Any, registry: Registry, repo_root: Path, source: Path
) -> tuple[tuple[str, ...], tuple[tuple[str, str], ...]]:
    """Load the spec's extension files into ``registry``, in spec order.

    Returns:
        Each file's path relative to the resolved repository root, and ``(path, sha256)`` for
        each, in spec order.

    Raises:
        ExtensionError: Naming the spec file, ``extensions[i]`` and the extension file, if a file
            is refused (see :func:`mimic_bench.extensions.load_extension_file`) or listed twice.
    """
    root = Path(repo_root).resolve()
    hashes: dict[str, str] = {}
    for index, relative in enumerate(_list(raw, "extensions", non_empty=False)):
        where = f"{source}: extensions[{index}]"
        try:
            resolved = resolve_extension_path(repo_root, relative)
            if resolved.relative_to(root).as_posix() in hashes:
                raise ExtensionError(f"{relative}: is listed twice")
            file, digest = load_extension_file(registry, repo_root, relative)
        except ExtensionError as exc:
            raise ExtensionError(f"{where}: {exc}") from exc
        hashes[file] = digest
    return tuple(hashes), tuple(hashes.items())


def _parse(
    raw: Any, source: Path, repo_root: Path, register_builtins: Callable[[Registry], None]
) -> CalibrationSpec:
    """Validate a parsed spec against the repository, with a registry of the built-in components
    (``register_builtins``) and the spec's extension files."""
    raw = _mapping(raw, "the spec")
    required = tuple(key for key in TOP_LEVEL_KEYS if key not in OPTIONAL_TOP_LEVEL_KEYS)
    _check_keys(raw, "", required, OPTIONAL_TOP_LEVEL_KEYS)
    registry = Registry()
    register_builtins(registry)
    extensions, extension_hashes = (), ()
    if "extensions" in raw:  # present, even as null, it must be a list
        extensions, extension_hashes = _load_extensions(
            raw["extensions"], registry, repo_root, source
        )
    model = _text(raw["model"], "model")
    simulation_name = _text(raw["simulation"], "simulation")
    template, template_parameters, template_content = _read_template(
        raw["template"], repo_root, model, simulation_name
    )
    simulation = _read_simulation(repo_root, simulation_name)
    box = _parse_box(raw["box"], simulation, _tree_type(template_content, simulation))
    held_fixed: list[HeldValue] = []
    substeps = None
    if "substeps" in raw:
        substeps = _parse_substeps(raw["substeps"])
    else:
        held_fixed.append(_held_substeps(template))
    parameters = _parse_parameters(raw["parameters"], repo_root, model, template)
    inert = _parse_inert(raw["inert_control"], template_parameters)
    switches = None
    if "switches" in raw:
        switches = _parse_switches(raw["switches"], template_parameters, parameters, template)
    held_fixed += _held_parameters(template_parameters, parameters, switches)

    statistics: list[Statistic] = []
    for index, entry in enumerate(_list(raw["statistics"], "statistics")):
        statistic = _parse_statistic(entry, index, simulation, repo_root, source, registry)
        if any(existing.name == statistic.name for existing in statistics):
            raise _Refusal(f"statistics[{index}].name: {statistic.name!r} is repeated")
        statistics.append(statistic)

    redshift_of = {
        snapshot: z
        for statistic in statistics
        for snapshot, z in zip(statistic.snapshots, statistic.redshifts, strict=True)
    }
    return CalibrationSpec(
        source=source,
        repo_root=repo_root,
        model=model,
        simulation=simulation_name,
        template=template,
        hubble_h=simulation.hubble_h,
        box=box,
        substeps=substeps,
        parameters=parameters,
        inert_control=inert,
        switches=switches or (),
        held_fixed=tuple(held_fixed),
        statistics=tuple(statistics),
        design=_parse_design(raw["design"]),
        store=_parse_store(raw["store"], source),
        snapshot_redshifts=tuple(sorted(redshift_of.items())),
        extensions=extensions,
        extension_hashes=extension_hashes,
        registry=registry,
    )
