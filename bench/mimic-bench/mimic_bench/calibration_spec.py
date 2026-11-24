"""Load and validate a calibration spec.

A calibration spec declares what one calibration of a model against observations holds fixed and
what it varies: the model package and simulation, the run-file template, the box of tree files run,
the SubSteps choice, the searched parameters (read from the package's parameter ranges, with
optional overrides), an inert control coordinate, the run-file switches held fixed, the statistics
each run is reduced to and the observation each is compared with, the design sets and the run
store. Nothing in this module names a model, a parameter, a property or a paper; the spec is the
only place they appear.

The spec is a YAML mapping with these top-level keys, all required but ``substeps`` and
``switches``::

    model: <package name under models/>
    simulation: <package name under simulations/>
    template: <run-file template, relative to the repository root>
    box: {first_file: <int>, last_file: <int>}
    substeps: {fixed: <int >= 1>}  |  {range: [<low>, <high>], scale: log}
    parameters: {from_metadata: true, overrides: [{name, range?, scale?}, ...]}
    inert_control: {name, range: [<low>, <high>], scale}
    switches: {<modules.parameters key>: <the template's value>, ...}
    statistics: [{name, kind, snapshots, bins?, property?, x_property?, y_property?,
                  min_count?, observation}, ...]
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

Everything the loader computes comes from the repository's own metadata, never from constants
here: the volume from ``simulations/<sim>/simulation_info.yaml`` (``BoxSize^3 x n_files /
total_files`` in (Mpc/h)^3), each snapshot's redshift (``1/a - 1``) from the scale-factor list
that file names, the searched and held parameters from ``models/<model>/parameter_ranges.yaml``
(:func:`mimic_bench.metadata.read_parameter_ranges`), and each observation from
``observations/<table>.csv`` and its sidecar, read with ``mimic_observations.read_table``.

Each observation's conversions are checked in two layers, in this order:

1. the sidecar check: a conversion whose ``h_power`` differs from the column's numeric sidecar
   ``h_power``, or ``function: none`` on a column whose sidecar ``h_power`` is a non-zero number,
   is refused;
2. the witnesses: for every converted column, one table cell with its expected converted value,
   which the loader recomputes at the simulation's ``hubble_h`` and refuses unless it agrees to
   :data:`WITNESS_TOLERANCE` (absolute for a log function, relative for a linear one).

A mass function's bin edges are checked against its table's bin centres (sorted ascending): the
inner edges are the midpoints of adjacent centres, the outer edges mirror the nearest centre by
half its gap, and each bin holds exactly one centre, all to :data:`BIN_TOLERANCE` in the table's
own coordinates. Because every conversion is an affine and increasing map, the same holds after
it.

The loader is strict where the format leaves room, so nothing is accepted silently:

* each kind takes exactly its own statistic keys (a mass function ``property``, ``bins``; a binned
  median ``x_property``, ``y_property``, ``bins``, ``min_count``; a density ``property``), and a
  mass function or binned median exactly one snapshot;
* an observation names ``x`` and ``y`` (a density only ``y``: its rows are matched by redshift,
  through ``matches``, which only a density takes), ``err_low`` and ``err_high`` together or not
  at all, and a conversion for exactly the columns it names;
* ``function: none`` takes only a ``note``; ``convert_density`` takes no IMF shift; ``table_h`` is
  required when the sidecar does not state one; a witness of a ``none`` column, or a second
  witness of one column, is refused;
* an override replaces a searched parameter's range, scale or both (never neither) and must leave
  the template default inside a valid range; a switch may not also have a declared range; the
  simulation's box size must be in Mpc/h.

YAML scalars resolve by the YAML 1.2 core schema, and a repeated or non-scalar key is refused, by
the bench's strict loader (:class:`mimic_bench.spec._CoreSchemaLoader`).

Every problem raises :class:`CalibrationSpecError`, a ``ValueError`` whose message starts with the
spec file and names the dotted key at fault (for example ``statistics[0].observation.conversion.x
.h_power``).

Usage:
    spec = load_calibration_spec(Path("specs/x.yaml"), repo_root=Path("."))
    spec.box.volume, [statistic.snapshots for statistic in spec.statistics]
"""

from __future__ import annotations

import dataclasses
import importlib.util
import math
import sys
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any, Sequence

import numpy as np
import yaml
from mimic_bench.metadata import MetadataError, ParameterRange, read_parameter_ranges
from mimic_bench.spec import SCALES, SpecError, _CoreSchemaLoader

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
    "statistics",
    "design",
    "store",
)
"""The spec's top-level keys, all required but :data:`OPTIONAL_TOP_LEVEL_KEYS`."""

OPTIONAL_TOP_LEVEL_KEYS = ("substeps", "switches")
"""The top-level keys a spec may leave out; each one left out holds its keys at the template's
values (listed in :attr:`CalibrationSpec.held_fixed`)."""

SUBSTEPS_KEY = "SubSteps"
"""The run-file key holding the substep count, held at the template's value without ``substeps``."""

HELD_NO_SUBSTEPS = "the spec has no substeps"
HELD_SWITCH = "a switch"
HELD_BY_RANGES = "held by the parameter ranges"
HELD_NOT_RANGED = "not in the parameter ranges (the spec has no switches)"
"""Why a :class:`HeldValue` is held."""

KINDS = ("mass_function", "binned_median", "density")
"""The statistic kinds a spec may declare."""

STATISTIC_KEYS = {
    "mass_function": ("name", "kind", "snapshots", "property", "bins", "observation"),
    "binned_median": (
        "name",
        "kind",
        "snapshots",
        "x_property",
        "y_property",
        "bins",
        "min_count",
        "observation",
    ),
    "density": ("name", "kind", "snapshots", "property", "observation"),
}
"""For each kind, the statistic's keys, all required; any other key is refused."""

ROLES = ("x", "y", "err", "err_low", "err_high")
"""The observation keys that name a table column the statistic compares with."""

CONVERSION_FUNCTIONS = ("convert_log_mass", "convert_density", "convert_log_density", "none")
"""The conversions an observation column may declare (``none`` leaves it as the table has it)."""

LOG_FUNCTIONS = ("convert_log_mass", "convert_log_density")
"""The conversions of a log10 column; their witnesses agree to an absolute tolerance."""

WITNESS_TOLERANCE = 1e-6
"""A witness agrees to this: absolute for a log function, relative for a linear one."""

BIN_TOLERANCE = 1e-9
"""Bin edges agree with the table's centres to this, in the table's own coordinates."""

LABEL_TOLERANCE = 1e-9
"""A row belongs to a labelled sample when its label column equals the label to this."""

REDSHIFT_COLUMNS = ("z_min", "z_max")
"""The columns holding a density table row's own redshift interval."""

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
class Conversion:
    """How one observation column is brought to the simulation's h and IMF.

    Attributes:
        role: The observation key naming the column (``x``, ``y``, ``err``, ...).
        column: The table column.
        function: One of :data:`CONVERSION_FUNCTIONS`.
        h_power: The column's power of h, or None for ``none``.
        table_h: The h the table's values assume (declared, or the sidecar's), or None for
            ``none``.
        imf_shift_dex: The IMF shift in dex (0 unless declared), or None for ``none``.
        note: Why the column is not converted (required for ``none``), or None.
    """

    role: str
    column: str
    function: str
    h_power: float | None
    table_h: float | None
    imf_shift_dex: float | None
    note: str | None


@dataclass(frozen=True)
class Witness:
    """One table cell whose converted value the loader recomputed and checked.

    Attributes:
        row: The 0-based data row of the table.
        column: The table column.
        expected: The converted value the spec declares.
        actual: The value the declared conversion gives at the simulation's ``hubble_h``.
    """

    row: int
    column: str
    expected: float
    actual: float


@dataclass(frozen=True)
class Match:
    """The table rows a density snapshot is compared with.

    Attributes:
        snapshot: The snapshot.
        rows: The 0-based data rows of the table.
        window: ``(z_low, z_high)`` when the match is an explicit exception holding both the rows'
            intervals and the snapshot's redshift, else None (each row's interval holds the
            snapshot's redshift).
    """

    snapshot: int
    rows: tuple[int, ...]
    window: tuple[float, float] | None


@dataclass(frozen=True)
class Observation:
    """The observation a statistic is compared with, and how its columns are converted.

    Attributes:
        table: The table's stem in ``observations/``.
        x, y, err, err_low, err_high: The table columns of each role, or None when unused.
        label_column: The column selecting one sample of a table holding several, or None.
        label: The value selecting it, or None.
        rows: The 0-based data rows the statistic uses (all rows when no label is given).
        comparison_window: ``(z_low, z_high)``: the redshifts a snapshot may be compared at.
        matches: For a density, one match per snapshot, in snapshot order; empty otherwise.
        conversions: One conversion per column used, in :data:`ROLES` order.
        witnesses: One witness per converted column, in spec order.
    """

    table: str
    x: str | None
    y: str
    err: str | None
    err_low: str | None
    err_high: str | None
    label_column: str | None
    label: float | None
    rows: tuple[int, ...]
    comparison_window: tuple[float, float]
    matches: tuple[Match, ...]
    conversions: tuple[Conversion, ...]
    witnesses: tuple[Witness, ...]

    def conversion(self, role: str) -> Conversion:
        """The conversion of the column with ``role``.

        Raises:
            KeyError: If the observation uses no column with that role.
        """
        for conversion in self.conversions:
            if conversion.role == role:
                return conversion
        raise KeyError(role)


@dataclass(frozen=True)
class Statistic:
    """One statistic each run is reduced to, and the observation it is compared with.

    Attributes:
        name: Unique within the spec.
        kind: One of :data:`KINDS`.
        snapshots: The snapshots it is computed at, in spec order.
        redshifts: Each snapshot's redshift, ``1/a - 1`` from the simulation's scale factors.
        property: The galaxy field of a mass function or density, else None.
        x_property, y_property: The galaxy fields of a binned median, else None.
        edges: The bin edges in the table's own (unconverted) coordinates, or None for a density.
        min_count: A binned median's minimum count per bin, else None.
        observation: The observation it is compared with.
    """

    name: str
    kind: str
    snapshots: tuple[int, ...]
    redshifts: tuple[float, ...]
    property: str | None
    x_property: str | None
    y_property: str | None
    edges: tuple[float, ...] | None
    min_count: int | None
    observation: Observation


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


@dataclass(frozen=True)
class _SimulationInfo:
    """What the loader reads from a simulation package's metadata."""

    first_file: int
    last_file: int
    box_size: float
    hubble_h: float
    scale_factors: tuple[float, ...]
    info_path: Path
    a_list_path: Path


def load_calibration_spec(path: Path, repo_root: Path) -> CalibrationSpec:
    """Read and validate a calibration spec against a Mimic repository.

    Args:
        path: The spec file.
        repo_root: The Mimic repository root; the template, the model and simulation packages and
            the observation tables (``<repo_root>/observations``) are read from it.

    Returns:
        The validated spec.

    Raises:
        CalibrationSpecError: On any refusal described in the module docstring; the message
            starts with ``path`` and names the dotted key at fault.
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
        raw = yaml.load(data.decode("utf-8"), Loader=_CoreSchemaLoader)  # a SafeLoader subclass
    except (UnicodeDecodeError, yaml.YAMLError, SpecError) as exc:
        raise CalibrationSpecError(f"{path}: not a valid calibration spec ({exc})") from exc
    try:
        return _parse(raw, path, repo_root)
    except _Refusal as exc:
        raise CalibrationSpecError(f"{path}: {exc}") from exc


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


def _contains(window: tuple[float, float], value: float) -> bool:
    """True when the closed interval ``window`` holds ``value``."""
    return window[0] <= value <= window[1]


def _read_yaml(path: Path, what: str, key: str) -> Any:
    """Read one repository YAML file with the strict loader, refusing under ``key``."""
    try:
        text = path.read_bytes().decode("utf-8")
        return yaml.load(text, Loader=_CoreSchemaLoader)  # a SafeLoader subclass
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


def _read_template(raw: Any, repo_root: Path, model: str, simulation: str) -> tuple[Path, dict]:
    """Resolve the template, check its model and simulation, and return it with its parameters."""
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
    return template, parameters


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
    )


def _read_table(stem: str, repo_root: Path, path: str) -> tuple[dict, dict]:
    """Read one observation table with ``mimic_observations.read_table``."""
    directory = repo_root / "observations"
    try:
        return _observations().read_table(stem, directory=directory)
    except (OSError, ValueError, yaml.YAMLError) as exc:
        raise _Refusal(f"{path}: cannot read table {stem!r} from {directory} ({exc})") from exc


# Sections.


def _parse_box(raw: Any, simulation: _SimulationInfo) -> Box:
    """Validate ``box`` against the simulation's file range and compute its volume."""
    raw = _mapping(raw, "box")
    _check_keys(raw, "box", ("first_file", "last_file"))
    first = _integer(raw["first_file"], "box.first_file", minimum=0)
    last = _integer(raw["last_file"], "box.last_file", minimum=0)
    if not simulation.first_file <= first <= last <= simulation.last_file:
        raise _Refusal(
            f"box: files {first}-{last} must satisfy {simulation.first_file} <= first_file <= "
            f"last_file <= {simulation.last_file} ({simulation.info_path} input block)"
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


# Statistics and observations.


def _snapshots(
    raw: Any, path: str, kind: str, simulation: _SimulationInfo
) -> tuple[tuple[int, ...], tuple[float, ...]]:
    """Validate a statistic's snapshots and return them with their redshifts."""
    values = _list(raw, path)
    if kind in ("mass_function", "binned_median") and len(values) != 1:
        raise _Refusal(f"{path}: a {kind} takes exactly one snapshot, found {values!r}")
    count = len(simulation.scale_factors)
    snapshots = []
    for index, value in enumerate(values):
        snapshot = _integer(value, f"{path}[{index}]", minimum=0)
        if snapshot >= count:
            raise _Refusal(
                f"{path}[{index}]: snapshot {snapshot} is beyond {simulation.a_list_path}, which "
                f"lists {count} scale factors"
            )
        if snapshot in snapshots:
            raise _Refusal(f"{path}[{index}]: snapshot {snapshot} is repeated")
        snapshots.append(snapshot)
    redshifts = tuple(1.0 / simulation.scale_factors[s] - 1.0 for s in snapshots)
    return tuple(snapshots), redshifts


def _column(columns: dict, meta: dict, name: Any, path: str, table: str) -> str:
    """Return a named number column of the table."""
    name = _text(name, path)
    if name not in columns:
        raise _Refusal(f"{path}: table {table!r} has no column {name!r}")
    entry = next(entry for entry in meta["columns"] if entry["name"] == name)
    if entry["kind"] != "number":
        raise _Refusal(f"{path}: column {name!r} of table {table!r} is not a number column")
    return name


def _parse_conversion(
    raw: Any, path: str, role: str, column: str, meta: dict, table: str
) -> Conversion:
    """Validate one column's conversion and apply the sidecar check (the first layer)."""
    raw = _mapping(raw, path)
    if "function" not in raw:
        raise _Refusal(f"{_join(path, 'function')}: required key is missing")
    function = raw["function"]
    if function not in CONVERSION_FUNCTIONS:
        raise _Refusal(
            f"{path}.function: must be one of {', '.join(CONVERSION_FUNCTIONS)}, found {function!r}"
        )
    sidecar_h_power = next(e["h_power"] for e in meta["columns"] if e["name"] == column)
    numeric_sidecar = _is_number(sidecar_h_power)

    if function == "none":
        _check_keys(raw, path, ("function", "note"))
        note = _one_line(raw["note"], f"{path}.note")
        if numeric_sidecar and sidecar_h_power != 0:
            raise _Refusal(
                f"{path}.function: none, but table {table!r} column {column!r} has sidecar "
                f"h_power {sidecar_h_power!r}, so it must be converted"
            )
        return Conversion(role, column, function, None, None, None, note)

    _check_keys(raw, path, ("function", "h_power"), ("table_h", "imf_shift_dex", "note"))
    h_power = _number(raw["h_power"], f"{path}.h_power")
    if numeric_sidecar and h_power != float(sidecar_h_power):
        raise _Refusal(
            f"{path}.h_power: {h_power!r} contradicts table {table!r} column {column!r}, whose "
            f"sidecar h_power is {sidecar_h_power!r}"
        )
    if "table_h" in raw:
        table_h = _number(raw["table_h"], f"{path}.table_h")
        if table_h <= 0:
            raise _Refusal(f"{path}.table_h: must be positive, found {table_h!r}")
    elif _is_number(meta["table_h"]):
        table_h = float(meta["table_h"])
    else:
        raise _Refusal(
            f"{path}.table_h: required, since table {table!r}'s sidecar table_h is "
            f"{meta['table_h']!r}"
        )
    imf_shift_dex = _number(raw.get("imf_shift_dex", 0.0), f"{path}.imf_shift_dex")
    if function == "convert_density" and imf_shift_dex != 0.0:
        raise _Refusal(f"{path}.imf_shift_dex: convert_density applies no IMF shift")
    note = _one_line(raw["note"], f"{path}.note") if "note" in raw else None
    return Conversion(role, column, function, h_power, table_h, imf_shift_dex, note)


def _apply(conversion: Conversion, value: float, hubble_h: float) -> float:
    """Apply a declared conversion to one value at the simulation's ``hubble_h``."""
    module = _observations()
    if conversion.function == "convert_density":
        result = module.convert_density(value, conversion.h_power, hubble_h, conversion.table_h)
    else:
        function = getattr(module, conversion.function)
        result = function(
            value, conversion.h_power, hubble_h, conversion.table_h, conversion.imf_shift_dex
        )
    return float(result)


def _parse_witnesses(
    raw: Any,
    path: str,
    conversions: tuple[Conversion, ...],
    columns: dict,
    rows: tuple[int, ...],
    hubble_h: float,
) -> tuple[Witness, ...]:
    """Check one witness per converted column (the second layer)."""
    converted = {c.column: c for c in conversions if c.function != "none"}
    entries = _list(raw, path, non_empty=False) if raw is not None else []
    witnesses: list[Witness] = []
    for index, entry in enumerate(entries):
        where = f"{path}[{index}]"
        entry = _mapping(entry, where)
        _check_keys(entry, where, ("row", "column", "expected"))
        column = _text(entry["column"], f"{where}.column")
        if column not in converted:
            raise _Refusal(
                f"{where}.column: {column!r} is not a converted column of this observation "
                f"(converted: {', '.join(converted) or 'none'})"
            )
        if any(witness.column == column for witness in witnesses):
            raise _Refusal(f"{where}.column: {column!r} already has a witness")
        row = _integer(entry["row"], f"{where}.row", minimum=0)
        if row not in rows:
            raise _Refusal(f"{where}.row: row {row} is not one of the rows the statistic uses")
        cell = float(columns[column][row])
        if not math.isfinite(cell):
            raise _Refusal(f"{where}.row: column {column!r} row {row} is empty")
        expected = _number(entry["expected"], f"{where}.expected")
        conversion = converted[column]
        actual = _apply(conversion, cell, hubble_h)
        error = abs(actual - expected)
        if conversion.function in LOG_FUNCTIONS:
            agrees, kind = error <= WITNESS_TOLERANCE, "absolute"
        else:
            agrees, kind = error <= WITNESS_TOLERANCE * abs(expected), "relative"
        if not agrees:
            raise _Refusal(
                f"{where}.expected: {conversion.function} of {column!r} row {row} ({cell!r}) at "
                f"hubble_h {hubble_h!r} gives {actual!r}, not {expected!r} (to {kind} "
                f"{WITNESS_TOLERANCE:g})"
            )
        witnesses.append(Witness(row, column, expected, actual))
    missing = [column for column in converted if all(w.column != column for w in witnesses)]
    if missing:
        raise _Refusal(f"{path}: converted column(s) {', '.join(missing)} have no witness")
    return tuple(witnesses)


def _select_rows(raw: dict, path: str, columns: dict, meta: dict, table: str):
    """The rows selected by ``label_column``/``label`` (all rows when neither is given)."""
    n_rows = len(next(iter(columns.values())))
    has_column, has_label = "label_column" in raw, "label" in raw
    if has_column != has_label:
        raise _Refusal(f"{path}: label_column and label are given together or not at all")
    if not has_column:
        return None, None, tuple(range(n_rows))
    label_column = _column(columns, meta, raw["label_column"], f"{path}.label_column", table)
    label = _number(raw["label"], f"{path}.label")
    rows = tuple(
        int(row) for row in np.flatnonzero(np.abs(columns[label_column] - label) <= LABEL_TOLERANCE)
    )
    if not rows:
        raise _Refusal(f"{path}.label: no row of table {table!r} has {label_column} = {label!r}")
    return label_column, label, rows


def _parse_matches(
    raw: Any,
    path: str,
    snapshots: tuple[int, ...],
    redshifts: tuple[float, ...],
    columns: dict,
    rows: tuple[int, ...],
    table: str,
) -> tuple[Match, ...]:
    """Validate a density's matches: one per snapshot, each row's interval checked."""
    for name in REDSHIFT_COLUMNS:
        if name not in columns:
            raise _Refusal(f"{path}: table {table!r} has no column {name!r} for matching")
    z_of = dict(zip(snapshots, redshifts, strict=True))
    by_snapshot: dict[int, Match] = {}
    for index, entry in enumerate(_list(raw, path)):
        where = f"{path}[{index}]"
        entry = _mapping(entry, where)
        _check_keys(entry, where, ("snapshot", "rows"), ("window",))
        snapshot = _integer(entry["snapshot"], f"{where}.snapshot", minimum=0)
        if snapshot not in z_of:
            raise _Refusal(f"{where}.snapshot: {snapshot} is not one of the statistic's snapshots")
        if snapshot in by_snapshot:
            raise _Refusal(f"{where}.snapshot: {snapshot} is matched twice")
        z = z_of[snapshot]
        window = _pair(entry["window"], f"{where}.window") if "window" in entry else None
        if window is not None and not _contains(window, z):
            raise _Refusal(
                f"{where}.window: [{window[0]!r}, {window[1]!r}] does not hold snapshot "
                f"{snapshot}'s redshift {z!r}"
            )
        listed: list[int] = []
        for position, value in enumerate(_list(entry["rows"], f"{where}.rows")):
            at = f"{where}.rows[{position}]"
            row = _integer(value, at, minimum=0)
            if row not in rows:
                raise _Refusal(f"{at}: row {row} is not one of the rows the statistic uses")
            if row in listed:
                raise _Refusal(f"{at}: row {row} is repeated")
            interval = (float(columns["z_min"][row]), float(columns["z_max"][row]))
            if window is None and not _contains(interval, z):
                raise _Refusal(
                    f"{at}: row {row}'s interval [{interval[0]!r}, {interval[1]!r}] does not "
                    f"hold snapshot {snapshot}'s redshift {z!r}"
                )
            if window is not None and not (window[0] <= interval[0] and interval[1] <= window[1]):
                raise _Refusal(
                    f"{at}: row {row}'s interval [{interval[0]!r}, {interval[1]!r}] does not lie "
                    f"inside the match's window [{window[0]!r}, {window[1]!r}]"
                )
            listed.append(row)
        by_snapshot[snapshot] = Match(snapshot, tuple(listed), window)
    unmatched = [snapshot for snapshot in snapshots if snapshot not in by_snapshot]
    if unmatched:
        raise _Refusal(f"{path}: snapshot(s) {', '.join(map(str, unmatched))} have no match")
    return tuple(by_snapshot[snapshot] for snapshot in snapshots)


def _parse_observation(
    raw: Any,
    path: str,
    kind: str,
    snapshots: tuple[int, ...],
    redshifts: tuple[float, ...],
    repo_root: Path,
    hubble_h: float,
) -> tuple[Observation, dict]:
    """Validate a statistic's observation; return it with the table's columns."""
    raw = _mapping(raw, path)
    roles = ("x", "y") if kind != "density" else ("y",)
    optional = ["err", "err_low", "err_high", "label_column", "label", "witnesses"]
    optional += ["matches"] if kind == "density" else []
    _check_keys(raw, path, ("table", *roles, "comparison_window", "conversion"), optional)
    table = _text(raw["table"], f"{path}.table")
    columns, meta = _read_table(table, repo_root, f"{path}.table")

    named = {
        role: _column(columns, meta, raw[role], f"{path}.{role}", table)
        for role in ROLES
        if role in raw
    }
    if ("err_low" in named) != ("err_high" in named):
        raise _Refusal(f"{path}: err_low and err_high are given together or not at all")
    label_column, label, rows = _select_rows(raw, path, columns, meta, table)

    window = _pair(raw["comparison_window"], f"{path}.comparison_window")
    for snapshot, z in zip(snapshots, redshifts, strict=True):
        if not _contains(window, z):
            raise _Refusal(
                f"{path}.comparison_window: snapshot {snapshot} (z = {z!r}) lies outside "
                f"[{window[0]!r}, {window[1]!r}]"
            )
    matches: tuple[Match, ...] = ()
    if kind == "density":
        if "matches" not in raw:
            raise _Refusal(f"{path}.matches: required key is missing")
        matches = _parse_matches(
            raw["matches"], f"{path}.matches", snapshots, redshifts, columns, rows, table
        )

    conversion_raw = _mapping(raw["conversion"], f"{path}.conversion")
    _check_keys(conversion_raw, f"{path}.conversion", tuple(named))
    conversions = tuple(
        _parse_conversion(
            conversion_raw[role], f"{path}.conversion.{role}", role, named[role], meta, table
        )
        for role in ROLES
        if role in named
    )
    witnesses = _parse_witnesses(
        raw.get("witnesses"), f"{path}.witnesses", conversions, columns, rows, hubble_h
    )
    observation = Observation(
        table=table,
        x=named.get("x"),
        y=named["y"],
        err=named.get("err"),
        err_low=named.get("err_low"),
        err_high=named.get("err_high"),
        label_column=label_column,
        label=label,
        rows=rows,
        comparison_window=window,
        matches=matches,
        conversions=conversions,
        witnesses=witnesses,
    )
    return observation, columns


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


def _check_bins_against_centres(edges: tuple[float, ...], centres: np.ndarray, path: str) -> None:
    """Refuse edges that are not the midpoints and mirrored ends of the table's centres."""
    centres = np.sort(centres)
    if centres.size < 2 or not np.all(np.diff(centres) > 0):
        raise _Refusal(
            f"{path}: the table's bin centres must be at least two distinct values, found "
            f"{centres.tolist()!r}"
        )
    if len(edges) != centres.size + 1:
        raise _Refusal(
            f"{path}: {len(edges)} edges for {centres.size} table bins; one edge per bin "
            f"boundary ({centres.size + 1}) is needed"
        )
    expected = [centres[0] - 0.5 * (centres[1] - centres[0])]
    expected += [0.5 * (centres[i] + centres[i + 1]) for i in range(centres.size - 1)]
    expected += [centres[-1] + 0.5 * (centres[-1] - centres[-2])]
    for index, (edge, want) in enumerate(zip(edges, expected, strict=True)):
        if abs(edge - want) > BIN_TOLERANCE:
            what = (
                "the mirror of the first centre"
                if index == 0
                else (
                    "the mirror of the last centre"
                    if index == len(edges) - 1
                    else f"the midpoint of centres {centres[index - 1]!r} and {centres[index]!r}"
                )
            )
            raise _Refusal(
                f"{path}[{index}]: {edge!r} is not {what} ({float(want)!r}, to {BIN_TOLERANCE:g})"
            )
    for index in range(len(edges) - 1):
        inside = int(np.count_nonzero((centres >= edges[index]) & (centres < edges[index + 1])))
        if inside != 1:
            raise _Refusal(
                f"{path}[{index}]: bin [{edges[index]!r}, {edges[index + 1]!r}) holds {inside} "
                f"table centres, not one"
            )


def _parse_statistic(
    raw: Any, index: int, simulation: _SimulationInfo, repo_root: Path
) -> Statistic:
    """Validate one statistic and its observation."""
    path = f"statistics[{index}]"
    raw = _mapping(raw, path)
    kind = raw.get("kind")
    if kind not in KINDS:
        raise _Refusal(f"{path}.kind: must be one of {', '.join(KINDS)}, found {kind!r}")
    _check_keys(raw, path, STATISTIC_KEYS[kind])
    name = _text(raw["name"], f"{path}.name")
    snapshots, redshifts = _snapshots(raw["snapshots"], f"{path}.snapshots", kind, simulation)

    observation, columns = _parse_observation(
        raw["observation"],
        f"{path}.observation",
        kind,
        snapshots,
        redshifts,
        repo_root,
        simulation.hubble_h,
    )
    edges = None
    if kind != "density":
        edges = _parse_edges(raw["bins"], f"{path}.bins")
    if kind == "mass_function":
        centres = columns[observation.x][list(observation.rows)]
        _check_bins_against_centres(edges, centres, f"{path}.bins.edges")
    min_count = None
    if kind == "binned_median":
        min_count = _integer(raw["min_count"], f"{path}.min_count", minimum=1)
    return Statistic(
        name=name,
        kind=kind,
        snapshots=snapshots,
        redshifts=redshifts,
        property=_text(raw["property"], f"{path}.property") if "property" in raw else None,
        x_property=_text(raw["x_property"], f"{path}.x_property") if "x_property" in raw else None,
        y_property=_text(raw["y_property"], f"{path}.y_property") if "y_property" in raw else None,
        edges=edges,
        min_count=min_count,
        observation=observation,
    )


def _parse(raw: Any, source: Path, repo_root: Path) -> CalibrationSpec:
    """Validate a parsed spec against the repository."""
    raw = _mapping(raw, "the spec")
    required = tuple(key for key in TOP_LEVEL_KEYS if key not in OPTIONAL_TOP_LEVEL_KEYS)
    _check_keys(raw, "", required, OPTIONAL_TOP_LEVEL_KEYS)
    model = _text(raw["model"], "model")
    simulation_name = _text(raw["simulation"], "simulation")
    template, template_parameters = _read_template(
        raw["template"], repo_root, model, simulation_name
    )
    simulation = _read_simulation(repo_root, simulation_name)
    box = _parse_box(raw["box"], simulation)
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
        statistic = _parse_statistic(entry, index, simulation, repo_root)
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
    )
