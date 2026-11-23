"""Reduce one finished run to a calibration spec's statistics, and name the reducer set.

:func:`reduce_run` reads a run's HDF5 output with Mimic's own ``hdf5_reader`` and
``output_schema`` (imported by :func:`mimic_bench.statistics.load_mimic_helpers` from the
``repo_root`` the spec was loaded against), brings each property to h-free units, and calls the
pure reducers of :mod:`mimic_bench.reducers` for every statistic in spec order. The units are
those :mod:`mimic_bench.reducers` states; each statistic's result carries them.

Units. Each property's unit label is read from the run's ``metadata/output_schema.json``. The four
mass labels (:data:`MASS_LABELS`) go through Mimic's ``mass_to_msun`` at the run's own
``Hubble_h``; ``Msun/yr`` (:data:`RATE_LABEL`) is taken as already h-free; any other label is
refused. Every galaxy of the snapshot is passed to the reducers, whatever its type.

Coordinates. A statistic's bin edges are declared in its observation table's coordinates; they are
converted into model coordinates with the statistic's ``x`` conversion at the simulation's
``hubble_h`` (the spec's, at which its witnesses were checked), and the volume is the spec's
(Mpc/h)^3 volume divided by that ``hubble_h`` cubed. Both therefore depend on the spec alone and
are computable before any run. The run must agree with the spec: its ``Hubble_h`` and ``BoxSize``
to a relative :data:`RUN_TOLERANCE` (an HDF5 attribute may be a float32 round trip) and its first
and last tree file exactly, since the volume assumes them.

Identity. The reducer set is named by :func:`reducer_set_identity`: the SHA-256 of a canonical
JSON holding the model-side definition (:func:`reducer_set_definition`: each statistic's name,
kind, properties, snapshots, converted edges and ``min_count``, and the volume with the box size,
``hubble_h``, ``n_files`` and ``total_files`` it came from) and the SHA-256 of each code file the
reduction runs (:data:`CODE_FILES` and Mimic's two helpers). Observation-side fields (the ``y`` and
error conversions, windows, matches, witnesses, notes) are not in it, so changing them never
invalidates a stored reduction; a code edit to any listed file does.

Every problem raises :class:`mimic_bench.reducers.ReductionError`, naming the output and the
statistic or key at fault.

Usage:
    run = read_run_info(output_dir / "model.hdf5")
    reduction = reduce_run(spec, output_dir, run)
    (store / f"{reduction.identity}.json").write_text(reduction_json(reduction))
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import h5py
import mimic_bench.statistics as statistics
import numpy as np
from mimic_bench import reducers
from mimic_bench.calibration_spec import (
    LOG_FUNCTIONS,
    OBSERVATIONS_MODULE,
    CalibrationSpec,
    Statistic,
    _observations,
)
from mimic_bench.provenance import sha256_bytes
from mimic_bench.reducers import (
    DENSITY_UNITS,
    MASS_FUNCTION_UNITS,
    VOLUME_UNITS,
    ReductionError,
    binned_median,
    density,
    log10_or_nan,
    mass_function,
    physical_volume,
)
from mimic_bench.statistics import MimicHelpers, StatisticError, load_mimic_helpers, property_unit

MASS_LABELS = ("Msun", "Msun/h", "1e10 Msun", "1e10 Msun/h")
"""The schema unit labels converted to h-free Msun by Mimic's ``mass_to_msun``."""

RATE_LABEL = "Msun/yr"
"""The schema unit label taken as already h-free."""

RUN_TOLERANCE = 1e-6
"""The relative tolerance between the run's ``Hubble_h`` or ``BoxSize`` and the spec's."""

CODE_FILES = {
    "reducers.py": Path(reducers.__file__).resolve(),
    "reduction.py": Path(__file__).resolve(),
    "statistics.py": Path(statistics.__file__).resolve(),
    "mimic_observations.py": OBSERVATIONS_MODULE,
}
"""The bench's code files whose bytes the reducer-set identity hashes, by name."""

_SNAPSHOT_GROUP = re.compile(r"Snap(\d+)")


@dataclass(frozen=True)
class RunInfo:
    """What a finished run recorded about itself, as its master file's ``RunProperties`` hold it.

    Attributes:
        master_name: The master HDF5 file's name inside the output directory.
        hubble_h: ``RunProperties`` ``Hubble_h``.
        box_size: ``RunProperties`` ``BoxSize``, in Mpc/h.
        first_file: ``RunProperties`` ``FirstFile``.
        last_file: ``RunProperties`` ``LastFile``.
        snapshots: The snapshots the run wrote (the master file's ``SnapNNN`` groups), sorted.
    """

    master_name: str
    hubble_h: float
    box_size: float
    first_file: int
    last_file: int
    snapshots: tuple[int, ...]


@dataclass(frozen=True)
class Reduction:
    """One run reduced to a reducer set.

    Attributes:
        identity: The reducer set's identity (:func:`reducer_set_identity`).
        definition: The model-side definition the identity hashes.
        code: The SHA-256 of each code file the identity hashes, by name.
        run: The run's ``Hubble_h``, ``BoxSize``, first and last file.
        statistics: Per statistic name, in spec order, its arrays, counts and units.
    """

    identity: str
    definition: dict[str, Any]
    code: dict[str, str]
    run: dict[str, Any]
    statistics: dict[str, dict[str, Any]]


def read_run_info(master_file: Path) -> RunInfo:
    """Read a run's :class:`RunInfo` from its master HDF5 file.

    Raises:
        ReductionError: If the file, its ``RunProperties`` or one of the attributes is unreadable.
    """
    master_file = Path(master_file)
    try:
        with h5py.File(master_file, "r") as handle:
            attributes = handle["RunProperties"].attrs
            values = {
                name: _scalar(attributes[name])
                for name in ("Hubble_h", "BoxSize", "FirstFile", "LastFile")
            }
            snapshots = sorted(
                int(match.group(1))
                for match in map(_SNAPSHOT_GROUP.fullmatch, handle.keys())
                if match
            )
    except (OSError, KeyError, TypeError, ValueError) as exc:
        raise ReductionError(f"{master_file}: cannot read RunProperties ({exc})") from exc
    return RunInfo(
        master_name=master_file.name,
        hubble_h=float(values["Hubble_h"]),
        box_size=float(values["BoxSize"]),
        first_file=int(values["FirstFile"]),
        last_file=int(values["LastFile"]),
        snapshots=tuple(snapshots),
    )


def _scalar(value: Any) -> Any:
    """An HDF5 attribute as a Python scalar (a one-element array unwrapped)."""
    if isinstance(value, np.ndarray):
        if value.size != 1:
            raise ValueError(f"expected one value, found {value.size}")
        value = value.reshape(-1)[0]
    return value.item() if isinstance(value, np.generic) else value


def model_edges(statistic: Statistic, hubble_h: float) -> tuple[float, ...] | None:
    """A statistic's bin edges in model coordinates, or None for a statistic without bins.

    The declared (table-coordinate) edges go through the statistic's ``x`` conversion at
    ``hubble_h``; a ``none`` conversion leaves them as declared.

    Raises:
        ReductionError: If the ``x`` conversion is not a log10 conversion or ``none`` (the edges
            are log10 values).
    """
    if statistic.edges is None:
        return None
    conversion = statistic.observation.conversion("x")
    edges = np.asarray(statistic.edges, dtype=np.float64)
    if conversion.function == "none":
        return tuple(float(edge) for edge in edges)
    if conversion.function not in LOG_FUNCTIONS:
        raise ReductionError(
            f"statistic {statistic.name!r}: x conversion {conversion.function} is not a log10 "
            "conversion, so it cannot convert log10 bin edges"
        )
    function = getattr(_observations(), conversion.function)
    converted = function(
        edges, conversion.h_power, hubble_h, conversion.table_h, conversion.imf_shift_dex
    )
    return tuple(float(edge) for edge in converted)


def reducer_set_definition(spec: CalibrationSpec) -> dict[str, Any]:
    """The model-side definition of a spec's reducer set, which its identity hashes.

    It holds the statistics in spec order (name, kind, properties, snapshots, edges in model
    coordinates at the simulation's ``hubble_h``, ``min_count``) and the volume the reducers divide
    by, with the box size, ``hubble_h``, ``n_files`` and ``total_files`` it is computed from. It
    holds nothing of the observation side.
    """
    box = spec.box
    return {
        "statistics": [
            {
                "name": statistic.name,
                "kind": statistic.kind,
                "property": statistic.property,
                "x_property": statistic.x_property,
                "y_property": statistic.y_property,
                "snapshots": list(statistic.snapshots),
                "edges": _list_or_none(model_edges(statistic, spec.hubble_h)),
                "min_count": statistic.min_count,
            }
            for statistic in spec.statistics
        ],
        "volume": {
            "value": physical_volume(box.volume, spec.hubble_h),
            "units": VOLUME_UNITS,
            "box_size": box.box_size,
            "hubble_h": spec.hubble_h,
            "n_files": box.n_files,
            "total_files": box.total_files,
        },
    }


def _list_or_none(values: tuple[float, ...] | None) -> list[float] | None:
    return None if values is None else list(values)


def code_sha256(helpers: MimicHelpers) -> dict[str, str]:
    """The SHA-256 of each code file the reduction runs: :data:`CODE_FILES` and Mimic's helpers."""
    digests = {}
    for name, path in CODE_FILES.items():
        try:
            digests[name] = sha256_bytes(Path(path).read_bytes())
        except OSError as exc:
            raise ReductionError(f"{path}: cannot read code file ({exc.strerror})") from exc
    for name, digest in sorted(helpers.sha256.items()):
        digests[f"mimic:{name}.py"] = digest
    return digests


def _canonical(document: Any) -> str:
    """The canonical JSON of a document: sorted keys, no whitespace, floats as ``repr``."""
    return json.dumps(document, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _identity(definition: dict[str, Any], code: dict[str, str]) -> str:
    """The SHA-256 of the canonical JSON of a definition and its code files' SHA-256s."""
    document = {"definition": definition, "code": code}
    return sha256_bytes(_canonical(document).encode("utf-8"))


def reducer_set_identity(spec: CalibrationSpec, helpers: MimicHelpers) -> str:
    """The reducer set's identity: the SHA-256 of its definition and its code files' SHA-256s.

    It depends on the spec and the code alone, so it is known before any run.
    """
    return _identity(reducer_set_definition(spec), code_sha256(helpers))


def _check_run(spec: CalibrationSpec, run: RunInfo, where: Path) -> None:
    """Refuse a run whose h, box size or tree files differ from the spec's."""
    for name, found, wanted in (
        ("Hubble_h", run.hubble_h, spec.hubble_h),
        ("BoxSize", run.box_size, spec.box.box_size),
    ):
        if not math.isclose(found, wanted, rel_tol=RUN_TOLERANCE, abs_tol=0.0):
            raise ReductionError(
                f"{where}: RunProperties {name} is {found!r}, the spec's simulation has "
                f"{wanted!r} (relative tolerance {RUN_TOLERANCE})"
            )
    for name, found, wanted in (
        ("FirstFile", run.first_file, spec.box.first_file),
        ("LastFile", run.last_file, spec.box.last_file),
    ):
        if found != wanted:
            raise ReductionError(
                f"{where}: RunProperties {name} is {found!r}, the spec's box has {wanted!r}"
            )


def _fields(statistic: Statistic) -> tuple[str, ...]:
    """The galaxy properties a statistic reads."""
    if statistic.kind == "binned_median":
        return (statistic.x_property, statistic.y_property)
    return (statistic.property,)


def _read_snapshots(
    spec: CalibrationSpec, helpers: MimicHelpers, master: Path, run: RunInfo
) -> dict[int, np.ndarray]:
    """Read every snapshot the statistics use, with the union of their properties."""
    wanted: dict[int, set[str]] = {}
    for statistic in spec.statistics:
        for snapshot in statistic.snapshots:
            wanted.setdefault(snapshot, set()).update(_fields(statistic))
    catalogues = {}
    for snapshot, names in sorted(wanted.items()):
        if snapshot not in run.snapshots:
            raise ReductionError(
                f"{master}: the run wrote snapshots {list(run.snapshots)}, not {snapshot}"
            )
        fields = sorted(names)
        galaxies = helpers.hdf5_reader.read_hdf5_snapshot(str(master), snapshot, fields=fields)
        if galaxies is None:
            raise ReductionError(f"{master}: snapshot {snapshot} could not be read")
        missing = [name for name in fields if name not in (galaxies.dtype.names or ())]
        if missing:
            raise ReductionError(f"{master}: snapshot {snapshot} has no field(s) {missing}")
        catalogues[snapshot] = galaxies
    return catalogues


def _h_free(
    values: np.ndarray, label: str, run: RunInfo, helpers: MimicHelpers, where: str
) -> tuple[np.ndarray, str]:
    """A property's values in h-free units, and those units (``Msun`` or ``Msun/yr``)."""
    values = np.asarray(values, dtype=np.float64)
    if label in MASS_LABELS:
        return np.asarray(helpers.output_schema.mass_to_msun(values, label, run.hubble_h)), "Msun"
    if label == RATE_LABEL:
        return values, RATE_LABEL
    raise ReductionError(
        f"{where}: unit label {label!r} is not supported (a mass label {list(MASS_LABELS)} or "
        f"{RATE_LABEL!r})"
    )


def reduce_run(spec: CalibrationSpec, output_dir: Path, run_info: RunInfo) -> Reduction:
    """Reduce one finished run to every statistic of a calibration spec.

    Args:
        spec: The loaded calibration spec; its ``repo_root`` is the Mimic root the helpers are
            imported from.
        output_dir: The run's output directory (holding the master file and ``metadata/``).
        run_info: What the run recorded about itself (:func:`read_run_info`).

    Returns:
        The :class:`Reduction`: per statistic, a mass function's ``edges``, ``counts``, ``phi``
        and ``n_zero``; a binned median's ``edges``, ``median``, ``count``, ``dropped`` and
        ``dropped_no_x``; a density's ``density`` per snapshot; each with ``n_galaxies``, the
        schema unit labels read and the units of its values.

    Raises:
        ReductionError: If the run disagrees with the spec, a snapshot or field is missing, a unit
            label is unsupported, a value is negative or not finite, or a helper fails to load.
    """
    output_dir = Path(output_dir)
    _check_run(spec, run_info, output_dir)
    try:
        helpers = load_mimic_helpers(spec.repo_root)
    except StatisticError as exc:
        raise ReductionError(str(exc)) from exc
    definition = reducer_set_definition(spec)
    code = code_sha256(helpers)
    identity = _identity(definition, code)
    volume = definition["volume"]["value"]
    master = output_dir / run_info.master_name
    catalogues = _read_snapshots(spec, helpers, master, run_info)

    def values(statistic: Statistic, name: str, snapshot: int) -> tuple[np.ndarray, str, str]:
        where = f"{name} at snapshot {snapshot}"
        try:
            label = property_unit(output_dir, name)
        except StatisticError as exc:
            raise ReductionError(f"{where}: {exc}") from exc
        converted, units = _h_free(catalogues[snapshot][name], label, run_info, helpers, where)
        return converted, units, label

    results: dict[str, dict[str, Any]] = {}
    for statistic, entry in zip(spec.statistics, definition["statistics"], strict=True):
        where = f"{output_dir}: statistic {statistic.name!r}"
        try:
            if statistic.kind == "mass_function":
                snapshot = statistic.snapshots[0]
                mass, units, label = values(statistic, statistic.property, snapshot)
                counts, phi, n_zero = mass_function(mass, entry["edges"], volume)
                results[statistic.name] = {
                    "kind": statistic.kind,
                    "snapshot": snapshot,
                    "property": statistic.property,
                    "unit_label": label,
                    "n_galaxies": int(mass.size),
                    "edges": np.asarray(entry["edges"]),
                    "counts": counts,
                    "phi": phi,
                    "n_zero": n_zero,
                    "units": {"edges": f"log10({units})", "phi": MASS_FUNCTION_UNITS},
                }
            elif statistic.kind == "binned_median":
                snapshot = statistic.snapshots[0]
                x, x_units, x_label = values(statistic, statistic.x_property, snapshot)
                y, y_units, y_label = values(statistic, statistic.y_property, snapshot)
                median = binned_median(
                    log10_or_nan(x), log10_or_nan(y), entry["edges"], statistic.min_count
                )
                results[statistic.name] = {
                    "kind": statistic.kind,
                    "snapshot": snapshot,
                    "x_property": statistic.x_property,
                    "y_property": statistic.y_property,
                    "unit_labels": {"x": x_label, "y": y_label},
                    "n_galaxies": int(x.size),
                    "edges": np.asarray(entry["edges"]),
                    "min_count": statistic.min_count,
                    "median": median.median,
                    "count": median.count,
                    "dropped": median.dropped,
                    "dropped_no_x": median.dropped_no_x,
                    "units": {"edges": f"log10({x_units})", "median": f"log10({y_units})"},
                }
            else:
                rows = [values(statistic, statistic.property, s) for s in statistic.snapshots]
                units = {row[1] for row in rows}
                results[statistic.name] = {
                    "kind": statistic.kind,
                    "snapshots": list(statistic.snapshots),
                    "property": statistic.property,
                    "unit_label": rows[0][2],
                    "n_galaxies": np.array([row[0].size for row in rows], dtype=np.int64),
                    "density": np.array([density(row[0], volume) for row in rows]),
                    "units": {"density": DENSITY_UNITS[units.pop()]},
                }
        except ReductionError as exc:
            raise ReductionError(f"{where}: {exc}") from exc
    run = {
        "hubble_h": run_info.hubble_h,
        "box_size": run_info.box_size,
        "first_file": run_info.first_file,
        "last_file": run_info.last_file,
    }
    return Reduction(identity, definition, code, run, results)


def _jsonable(value: Any) -> Any:
    """A value as plain JSON types, every NaN as None."""
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, np.ndarray)):
        return [_jsonable(item) for item in (value.tolist() if hasattr(value, "tolist") else value)]
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, float) and math.isnan(value):
        return None
    return value


def reduction_json(reduction: Reduction) -> str:
    """A reduction as JSON text, NaN written as ``null``.

    Raises:
        ValueError: If a value is infinite (JSON has no infinity; the reducers never produce one).
    """
    document = {
        "identity": reduction.identity,
        "definition": reduction.definition,
        "code": reduction.code,
        "run": reduction.run,
        "statistics": reduction.statistics,
    }
    return json.dumps(_jsonable(document), indent=2, allow_nan=False) + "\n"
